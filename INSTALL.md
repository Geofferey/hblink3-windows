# Installing HBlink3

## Prerequisites

- Python **3.8** or newer on Linux; **3.12** or newer on Windows
- Linux or Windows. HBlink3 is developed and run mainly on Linux. On Windows, follow
  the commands in [Running on Windows](#running-on-windows) where they differ.
- Install and run as the **same user account**

## 1. Clone and create a virtual environment

```bash
git clone https://github.com/n0mjs710/hblink3.git
cd hblink3
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

The optional web [dashboard](dashboard/) can share this same virtualenv — it only
adds FastAPI and Uvicorn on top of the core. To include it:

```bash
pip install -r dashboard/requirements.txt   # or:  pip install -e ".[dashboard]"
```

## 2. Configure

Copy the sample config (the live name is git-ignored, so updates won't overwrite your edits):

```bash
cp hblink-SAMPLE.cfg hblink.cfg
```

Edit `hblink.cfg`:

- **[GLOBAL]** — ping timing and the default access-control lists.
- **[REPORTS]** — enable the TCP feed for a dashboard (listen port and allowed client IPs).
- **[LOGGER]** — log file, handlers, and level.
- **[ALIASES]** — optional download of repeater/subscriber ID files from radioid.net.
- **System stanzas** — one per connection. Set `MODE` to:
  - `SERVER` — accept incoming repeaters/hotspots (formerly `MASTER`)
  - `OUTBOUND` — connect outward to another server (formerly `PEER`/`CLIENT`)
  - `OPENBRIDGE` — link to Brandmeister / DMR+ (IPSC2)

  Duplicate a stanza for each system; the stanza name (e.g. `[SERVER-1]`) must be unique.

If you are running `bridge.py`, also create the rules file:

```bash
cp rules_SAMPLE.py rules.py
```

`rules.py` defines:

- **`BRIDGES`** — each conference bridge and the system / timeslot / talkgroup that belongs to it, with optional ON/OFF/RESET trigger talkgroups and timeouts.
- **`OBP_BRIDGES`** — OpenBridge (`OPENBRIDGE`) systems only: a per-OBP `{bridge: TGID}` table (not inline `BRIDGES` members). See [CONFIGURING.md](CONFIGURING.md#obp_bridges).
- **`UNIT`** — the systems permitted to exchange private (unit) calls.

Every system named in `rules.py` must exist and be enabled in `hblink.cfg`. **Upgrading from an older HBlink3?** OpenBridge members used to live inline in `BRIDGES`; convert your file with `python tools/migrate_obp_rules.py` (see [CONFIGURING.md](CONFIGURING.md#obp_bridges)).

## 3. Run

```bash
source venv/bin/activate
python bridge.py -c hblink.cfg -r rules.py     # conference-bridge router (main app)
# or
python hblink.py -c hblink.cfg                 # protocol core, standalone server/outbound
```

`-c` / `-r` default to `hblink.cfg` and `rules.py` in the program directory. `-l LEVEL` overrides the configured log level.

## 4. Run as a service (systemd)

A sample unit, `hblink3.service`, is provided (it targets `bridge.py`):

```bash
sudo cp hblink3.service /etc/systemd/system/
sudoedit /etc/systemd/system/hblink3.service   # set User/Group and the install paths
sudo systemctl daemon-reload
sudo systemctl enable --now hblink3
journalctl -u hblink3 -f                        # follow the log
```

## Updating

```bash
git pull
source venv/bin/activate
pip install -r requirements.txt    # in case dependencies changed
sudo systemctl restart hblink3
```

`hblink.cfg` and `rules.py` are git-ignored and are not touched by `git pull`.

## Running on Windows

HBlink3 runs natively on Windows 10 and 11 with Python **3.12 or newer**, installed
from python.org or the Python install manager. It refuses to start on an older Windows
Python. Those versions stop receiving on a UDP system, with no error, after a single
packet goes to a peer that is down.

The launcher script `hblink.ps1` handles the virtualenv for you. In PowerShell:

```powershell
git clone https://github.com/n0mjs710/hblink3.git
cd hblink3
Copy-Item hblink-SAMPLE.cfg hblink.cfg     # then edit it
Copy-Item rules_SAMPLE.py rules.py         # then edit it
.\hblink.ps1
```

On its first run, `hblink.ps1` finds Python 3.12 or newer, creates `venv\`, installs
`requirements.txt` and starts `bridge.py`. On later runs it reinstalls the
requirements only when `requirements.txt` has changed, e.g. after a `git pull`.
Its options:

| Option | Effect |
|---|---|
| `-Config <file>` | Configuration file. Default: `hblink.cfg` in the HBlink3 directory. |
| `-Rules <file>` | Rules file. Default: `rules.py` in the HBlink3 directory. |
| `-LogLevel <level>` | Overrides `LOG_LEVEL`. |
| `-Standalone` | Run `hblink.py` instead of `bridge.py`; no rules file. |
| `-SetupOnly` | Create or update the virtualenv, then exit without starting. |
| `-Python <exe>` | Python used to create the virtualenv. Default: the newest 3.12+ found. |

`Get-Help .\hblink.ps1 -Detailed` shows the same. Relative paths are taken from the
current directory. The script exits with HBlink3's own exit code.

If PowerShell refuses to run scripts on the machine, start it with
`powershell -ExecutionPolicy Bypass -File .\hblink.ps1`. You can also skip the
script and run `venv\Scripts\python bridge.py -c hblink.cfg -r rules.py`, after
setting up `venv\` yourself as in step 1.

Before the first run, check these settings in `hblink.cfg`:

- **`LOG_FILE`**: the sample's `/tmp/hblink.log` is a Linux path. Use a relative
  name such as `hblink.log`, which HBlink3 writes in its own directory, or a full
  Windows path. The file is only opened when `LOG_HANDLERS` includes `file` or
  `file-timed`.
- **`LOG_HANDLERS`**: Windows has no local syslog, so use `console-timed`,
  `file-timed`, or both. Don't use `syslog`.
- **`REPORT_TRANSPORT`**: must be `tcp`, the default. Windows has no Unix-domain
  sockets, and HBlink3 stops at startup if this is set to `unix`.

**Stopping.** Press Ctrl+C in the console. HBlink3 de-registers from every system
and exits, the same as on SIGTERM under Linux. Closing the console window does the
same. When running Python directly, Ctrl+Break works as well. Under `hblink.ps1`
use Ctrl+C: in PowerShell, Ctrl+Break also stops HBlink3 cleanly but then opens
PowerShell's debugger prompt.

**Windows Firewall.** Allow inbound UDP on each system's `PORT`, and TCP on
`REPORT_PORT` if the dashboard runs on another machine. From an elevated
PowerShell, for example:

```powershell
New-NetFirewallRule -DisplayName "HBlink3" -Direction Inbound -Protocol UDP -LocalPort 54000,62031 -Action Allow
```

**Running as a service.** The systemd unit doesn't apply on Windows. Use a service
wrapper such as [NSSM](https://nssm.cc/), which stops a console program with
Ctrl+C, so HBlink3 still de-registers cleanly. Run `.\hblink.ps1 -SetupOnly` once
first, so the virtualenv exists before the service starts. Then, from an elevated
prompt, with `C:\hblink3` as the install directory:

```powershell
nssm install hblink3 powershell.exe -NoProfile -ExecutionPolicy Bypass -File C:\hblink3\hblink.ps1
nssm set hblink3 AppDirectory C:\hblink3
nssm set hblink3 AppStdout C:\hblink3\service.log
nssm set hblink3 AppStderr C:\hblink3\service.log
nssm start hblink3
```

**Dashboard.** The [dashboard](dashboard/) runs on Windows as well. Keep its
`HBLINK_TRANSPORT` at `'tcp'`.

## Notes

- Legacy, unmaintained code lives in [`archive/`](archive/) and is excluded from packaging. It includes the Twisted-era voice utilities (`playback.py`, `play_ambe.py`, `mk_voice.py`, `voice_lib.py`), the old opcode reporting constants (`reporting_const.py`), and `bridge_all.py` (a forward-everything proxy that was never ported to the asyncio core). None of it runs against the current core.
