#!/usr/bin/env python
#
# Tests for the wildcard talkgroup ('TGID': ALL in BRIDGES, ALL in OBP_BRIDGES):
# a wildcard source member matches every talkgroup on its system and timeslot
# that no explicit rule claims, and a wildcard target member passes the caller's
# talkgroup through unchanged. Drives real routers through the frame harness.
#
# Run from the repo root:   venv/bin/python -m unittest discover -s tests

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from harness import World
import bridge
from const import ALL
from dmr_utils3.utils import bytes_3

PEER = b'\x00\x00\x00\x01'
SUB = bytes_3(3120001)


def _m(system, ts, tgid):
    return {'SYSTEM': system, 'TS': ts, 'TGID': tgid, 'ACTIVE': True,
            'TIMEOUT': 0, 'TO_TYPE': 'NONE', 'ON': [], 'OFF': [], 'RESET': []}


def _dst(pkt):
    return int.from_bytes(pkt[8:11], 'big')


def _slot(pkt):
    return 2 if pkt[15] & 0x80 else 1


class WildcardRoutingTest(unittest.TestCase):

    def _call(self, world, src, slot, tgid, stream=b'\x00\x00\x00\x01'):
        world.drain()
        world.feed_group_header(src, rf_src=SUB, dst=bytes_3(tgid), peer=PEER,
                                slot=slot, stream_id=stream)
        return world.drain()

    def test_all_on_both_sides_passes_every_talkgroup_through(self):
        w = World({'TRUNK': [_m('OBP-1', 1, ALL), _m('REPEATER-1', 2, ALL)]})

        out = self._call(w, 'OBP-1', 1, 91)
        self.assertEqual([(n, _dst(p), _slot(p)) for n, p in out], [('REPEATER-1', 91, 2)])

        w.clock.tick(10)
        out = self._call(w, 'REPEATER-1', 2, 3100, stream=b'\x00\x00\x00\x02')
        self.assertEqual([(n, _dst(p), _slot(p)) for n, p in out], [('OBP-1', 3100, 1)])

    def test_wildcard_source_only_matches_its_timeslot(self):
        w = World({'TRUNK': [_m('OBP-1', 1, ALL), _m('REPEATER-1', 2, ALL)]})
        self.assertEqual(self._call(w, 'REPEATER-1', 1, 91), [])

    def test_fixed_member_with_wildcard_peer(self):
        # Everything from the OpenBridge lands on one talkgroup; that talkgroup
        # comes back out under its own number; other talkgroups have no route.
        w = World({'UP': [_m('REPEATER-1', 2, 310997), _m('OBP-1', 1, ALL)]})

        out = self._call(w, 'OBP-1', 1, 91)
        self.assertEqual([(n, _dst(p)) for n, p in out], [('REPEATER-1', 310997)])

        w.clock.tick(10)
        out = self._call(w, 'REPEATER-1', 2, 310997, stream=b'\x00\x00\x00\x02')
        self.assertEqual([(n, _dst(p)) for n, p in out], [('OBP-1', 310997)])

        w.clock.tick(10)
        self.assertEqual(self._call(w, 'REPEATER-1', 2, 91, stream=b'\x00\x00\x00\x03'), [])

    def test_explicit_rule_wins_over_wildcard(self):
        w = World({
            'CATCHALL': [_m('OBP-1', 1, ALL), _m('SERVER-1', 1, ALL)],
            'TG9':      [_m('OBP-1', 1, 9),   _m('SERVER-2', 1, 9)],
        })
        out = self._call(w, 'OBP-1', 1, 9)
        self.assertEqual([n for n, _ in out], ['SERVER-2'])

        out = self._call(w, 'OBP-1', 1, 8, stream=b'\x00\x00\x00\x02')
        self.assertEqual([(n, _dst(p)) for n, p in out], [('SERVER-1', 8)])

    def test_wildcard_target_rewrites_link_control(self):
        # The voice header's full LC must carry the passed-through talkgroup too.
        w = World({'TRUNK': [_m('REPEATER-1', 2, 3100), _m('OBP-1', 1, ALL)]})
        out = self._call(w, 'REPEATER-1', 2, 3100)
        self.assertEqual(len(out), 1)
        status = bridge.systems['OBP-1'].STATUS[b'\x00\x00\x00\x01']
        _src_lc = bridge.systems['REPEATER-1'].STATUS[2]['RX_LC']
        _h_lc, _, _ = bridge.gen_lcs(_src_lc[0:3] + bytes_3(3100) + SUB)
        self.assertEqual(status['H_LC'], _h_lc)


class WildcardRulesTest(unittest.TestCase):

    def setUp(self):
        bridge.CONFIG = {'SYSTEMS': {'A': {'MODE': 'SERVER'}, 'OBP': {'MODE': 'OPENBRIDGE'}}}

    def test_string_all_any_case_becomes_wildcard(self):
        rules = bridge.make_bridges({'B': [_m('A', 2, 'all')]})
        self.assertIs(rules['B'][0]['TGID'], ALL)

    def test_other_string_is_rejected(self):
        with self.assertRaises(SystemExit):
            bridge.make_bridges({'B': [_m('A', 2, '3100')]})

    def test_obp_bridges_accepts_all(self):
        rules = bridge.make_bridges(bridge.expand_obp_bridges({'B': [_m('A', 2, 3100)]}, {'OBP': {'B': ALL}}))
        self.assertIs(rules['B'][1]['TGID'], ALL)

    def test_report_shows_all(self):
        rules = bridge.make_bridges({'B': [_m('A', 2, ALL), _m('A', 1, 9)]})
        self.assertEqual([m['TGID'] for m in bridge.json_bridges(rules)['B']], ['ALL', 9])


if __name__ == '__main__':
    unittest.main()
