#!/usr/bin/env python
#
# Cross-platform (Windows) support: shutdown-signal routing, the Windows Python
# floor, the Unix-socket report transport guard, and log handler construction.
# The last two classes run only on Windows and exercise the real thing: a UDP
# endpoint surviving an ICMP "port unreachable", and a live hblink.py stopping
# cleanly on Ctrl+Break.
#
# Run from the repo root:   venv/bin/python -m unittest discover -s tests
#                  Windows: venv\Scripts\python -m unittest discover -s tests

import asyncio
import logging
import os
import re
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest import mock

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, _ROOT)

import config
import hblink
import log

_EXPECTED_SIGNALS = [signal.SIGINT, signal.SIGTERM] + (
    [signal.SIGBREAK] if hasattr(signal, 'SIGBREAK') else [])


class _UnixLoop:
    def __init__(self):
        self.registered = []

    def add_signal_handler(self, sig, callback, *args):
        self.registered.append((sig, callback, args))


class _WindowsLoop:
    def __init__(self):
        self.scheduled = []

    def add_signal_handler(self, sig, callback, *args):
        raise NotImplementedError

    def call_soon_threadsafe(self, callback, *args):
        self.scheduled.append((callback, args))


class InstallShutdownHandlersTest(unittest.TestCase):
    def test_unix_loop_uses_add_signal_handler(self):
        loop, callback = _UnixLoop(), mock.Mock()
        with mock.patch('hblink.signal.signal') as plain:
            hblink.install_shutdown_handlers(loop, callback)
        self.assertEqual([r[0] for r in loop.registered], _EXPECTED_SIGNALS)
        self.assertTrue(all(r[1] is callback and r[2] == (r[0],) for r in loop.registered))
        plain.assert_not_called()

    def test_windows_loop_falls_back_to_signal_signal(self):
        loop, callback = _WindowsLoop(), mock.Mock()
        with mock.patch('hblink.signal.signal') as plain:
            hblink.install_shutdown_handlers(loop, callback)
        self.assertEqual([c.args[0] for c in plain.call_args_list], _EXPECTED_SIGNALS)
        # Each handler hands its own signal to the loop thread-safely; the
        # callback itself must not run on the signal handler's stack.
        for c in plain.call_args_list:
            c.args[1](c.args[0], None)
        callback.assert_not_called()
        self.assertEqual(loop.scheduled, [(callback, (s,)) for s in _EXPECTED_SIGNALS])


class CheckPlatformTest(unittest.TestCase):
    def _check(self, platform, version):
        stub = SimpleNamespace(platform=platform, version_info=version, exit=sys.exit)
        with mock.patch('hblink.sys', stub):
            hblink.check_platform()

    def test_old_windows_python_is_refused(self):
        with self.assertRaises(SystemExit) as cm:
            self._check('win32', (3, 11, 9))
        self.assertIn('requires Python 3.12', str(cm.exception))

    def test_supported_windows_python_starts(self):
        self._check('win32', (3, 12, 0))

    def test_old_python_on_linux_is_not_refused(self):
        self._check('linux', (3, 8, 10))


class ReportTransportTest(unittest.TestCase):
    _NO_UNIX = SimpleNamespace()   # an asyncio with no start_unix_server

    def test_unix_transport_refused_without_unix_sockets(self):
        with mock.patch('config.asyncio', self._NO_UNIX):
            with self.assertRaises(SystemExit) as cm:
                config._validate_report_transport({'REPORT': True, 'REPORT_TRANSPORT': 'unix'})
        self.assertIn('REPORT_TRANSPORT: tcp', str(cm.exception))

    def test_tcp_transport_allowed_without_unix_sockets(self):
        with mock.patch('config.asyncio', self._NO_UNIX):
            config._validate_report_transport({'REPORT': True, 'REPORT_TRANSPORT': 'tcp'})

    def test_unix_transport_ignored_when_reporting_is_off(self):
        with mock.patch('config.asyncio', self._NO_UNIX):
            config._validate_report_transport({'REPORT': False, 'REPORT_TRANSPORT': 'unix'})


class ConfigLoggingTest(unittest.TestCase):
    def setUp(self):
        root = logging.getLogger()
        self._saved = (root.handlers[:], root.level)
        self._tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        root = logging.getLogger()
        for h in root.handlers:
            if h not in self._saved[0]:
                h.close()
        root.handlers[:] = self._saved[0]
        root.setLevel(self._saved[1])
        self._tmp.cleanup()

    def _logger_cfg(self, handlers, log_file):
        return {'LOG_FILE': log_file, 'LOG_HANDLERS': handlers,
                'LOG_LEVEL': 'INFO', 'LOG_NAME': 'HBlink'}

    def test_console_only_never_opens_log_file(self):
        missing = os.path.join(self._tmp.name, 'no-such-dir', 'hblink.log')
        log.config_logging(self._logger_cfg('null', missing))
        self.assertFalse(os.path.exists(os.path.dirname(missing)))

    def test_file_handler_still_writes_log_file(self):
        path = os.path.join(self._tmp.name, 'hblink.log')
        log.config_logging(self._logger_cfg('null,file-timed', path)).info('hello')
        for h in logging.getLogger().handlers:
            h.flush()
        with open(path) as f:
            self.assertIn('hello', f.read())

    def test_unknown_handler_is_still_rejected(self):
        with self.assertRaises(ValueError):
            log.config_logging(self._logger_cfg('consol', os.devnull))


@unittest.skipUnless(sys.platform == 'win32', 'Windows Proactor event loop behavior')
class WindowsUdpUnreachableTest(unittest.TestCase):
    '''One packet to a closed port makes Windows report WSAECONNRESET on the
    socket's next receive. The endpoint must keep receiving afterwards.'''

    def test_endpoint_keeps_receiving_after_port_unreachable(self):
        async def scenario():
            loop = asyncio.get_running_loop()
            received = loop.create_future()

            class Proto(asyncio.DatagramProtocol):
                def datagram_received(self, data, addr):
                    if not received.done():
                        received.set_result(data)

            transport, _ = await loop.create_datagram_endpoint(Proto, local_addr=('127.0.0.1', 0))
            try:
                closed = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                closed.bind(('127.0.0.1', 0))
                closed_addr = closed.getsockname()
                closed.close()
                transport.sendto(b'ping', closed_addr)
                await asyncio.sleep(0.3)   # let the ICMP unreachable arrive

                with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:
                    sender.sendto(b'still here', transport.get_extra_info('sockname'))
                return await asyncio.wait_for(received, 2)
            finally:
                transport.close()

        self.assertEqual(asyncio.run(scenario()), b'still here')


@unittest.skipUnless(sys.platform == 'win32', 'Windows console control events')
class WindowsLiveShutdownTest(unittest.TestCase):
    '''Start hblink.py for real and stop it with Ctrl+Break, as a service
    wrapper or console user would.'''

    def test_ctrl_break_deregisters_and_exits_cleanly(self):
        with open(os.path.join(_HERE, 'harness.cfg')) as f:
            cfg = f.read()
        # Bind to loopback only (no firewall prompt) and log shutdown to stdout.
        cfg = cfg.replace('IP: 0.0.0.0', 'IP: 127.0.0.1')
        cfg = re.sub(r'LOG_HANDLERS: .*', 'LOG_HANDLERS: console', cfg)
        cfg = re.sub(r'LOG_LEVEL: .*', 'LOG_LEVEL: INFO', cfg)
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = os.path.join(tmp, 'hblink.cfg')
            with open(cfg_path, 'w') as f:
                f.write(cfg)
            proc = subprocess.Popen(
                [sys.executable, 'hblink.py', '-c', cfg_path], cwd=_ROOT,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)
            try:
                deadline = time.time() + 15
                started = b''
                while b'SYSTEM STARTING' not in started and time.time() < deadline:
                    line = proc.stdout.readline()
                    if not line:
                        break
                    started += line
                self.assertIn(b'SYSTEM STARTING', started, started.decode(errors='replace'))
                time.sleep(0.5)   # let the UDP endpoints bind
                proc.send_signal(signal.CTRL_BREAK_EVENT)
                out, _ = proc.communicate(timeout=10)
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.communicate()
        out = (started + out).decode(errors='replace')
        self.assertEqual(proc.returncode, 0, out)
        self.assertIn('TERMINATING WITH SIGNAL %d' % signal.SIGBREAK, out)
        self.assertIn('ALL SYSTEM HANDLERS EXECUTED - STOPPING', out)
        self.assertNotIn('Traceback', out)


if __name__ == '__main__':
    unittest.main()
