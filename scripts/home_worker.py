"""Set up the home worker in Windows Task Scheduler (SCOPE.md section 3, M18).

    .venv/Scripts/python scripts/home_worker.py install --pilot   # rounds that save nothing to the database
    .venv/Scripts/python scripts/home_worker.py install           # rounds that save to the database (after the release)
    .venv/Scripts/python scripts/home_worker.py status            # is the task there, when it last ran, the last rounds
    .venv/Scripts/python scripts/home_worker.py remove            # stop it for good

The task starts one round (python -m collector.home) about every 12 minutes while you are
logged on. It needs no administrator rights and stores no password. Windows runs it in the
background with no window. It restarts by itself: after a restart, a log-on or a wake from
sleep, the round that was missed starts as soon as the laptop is back and has a network.

It does not wake the laptop and does not keep it awake. A closed lid usually puts the laptop
to sleep, and the worker then pauses until it wakes. To keep it running with the lid closed:
Control Panel, Power Options, "Choose what closing the lid does", "When I close the lid:
Do nothing" for "Plugged in".

"install" on a task that is already there replaces it, so it also switches between pilot and
live mode. Each round holds a lock, so a slow round and the next start never overlap.
"""

from __future__ import annotations

import argparse
import getpass
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

TASK_NAME = "JobHunter home worker"
DEFAULT_MINUTES = 12
MIN_MINUTES = 10          # the worker's own rule: no round more often than this
DATA = ROOT / "private" / "home_worker"


def python_windowless() -> Path:
    """pythonw.exe of this repo's own environment: Python with no console window."""
    exe = ROOT / ".venv" / "Scripts" / "pythonw.exe"
    if not exe.exists():
        raise SystemExit(f"Not found: {exe}. Create the environment first (README, 'Local setup').")
    return exe


def task_xml(*, python: Path, workdir: Path, pilot: bool, minutes: int, user: str, start: datetime) -> str:
    """The task definition. Kept as plain text so the test can read every setting."""
    arguments = "-m collector.home" + (" --pilot" if pilot else "")
    mode = "pilot: nothing is saved to the database" if pilot else "live: jobs are saved to the database"
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.3" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Description>Job Hunter: reads LinkedIn's public job search from this PC, logged out and slowly ({mode}). Remove with: python scripts/home_worker.py remove</Description>
  </RegistrationInfo>
  <Triggers>
    <TimeTrigger>
      <StartBoundary>{start:%Y-%m-%dT%H:%M:%S}</StartBoundary>
      <Enabled>true</Enabled>
      <RandomDelay>PT1M</RandomDelay>
      <Repetition>
        <Interval>PT{minutes}M</Interval>
        <StopAtDurationEnd>false</StopAtDurationEnd>
      </Repetition>
    </TimeTrigger>
  </Triggers>
  <Principals>
    <Principal id="Author">
      <UserId>{escape(user)}</UserId>
      <LogonType>InteractiveToken</LogonType>
      <RunLevel>LeastPrivilege</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <AllowHardTerminate>true</AllowHardTerminate>
    <StartWhenAvailable>true</StartWhenAvailable>
    <RunOnlyIfNetworkAvailable>true</RunOnlyIfNetworkAvailable>
    <IdleSettings>
      <StopOnIdleEnd>false</StopOnIdleEnd>
      <RestartOnIdle>false</RestartOnIdle>
    </IdleSettings>
    <AllowStartOnDemand>true</AllowStartOnDemand>
    <Enabled>true</Enabled>
    <Hidden>false</Hidden>
    <RunOnlyIfIdle>false</RunOnlyIfIdle>
    <WakeToRun>false</WakeToRun>
    <ExecutionTimeLimit>PT25M</ExecutionTimeLimit>
    <Priority>7</Priority>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>{escape(str(python))}</Command>
      <Arguments>{arguments}</Arguments>
      <WorkingDirectory>{escape(str(workdir))}</WorkingDirectory>
    </Exec>
  </Actions>
</Task>
"""


def current_user() -> str:
    domain = os.environ.get("USERDOMAIN", "").strip()
    name = os.environ.get("USERNAME", "").strip() or getpass.getuser()
    return f"{domain}\\{name}" if domain else name


def schtasks(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["schtasks", *args], capture_output=True, text=True, errors="replace")


def install(pilot: bool, minutes: int) -> int:
    if minutes < MIN_MINUTES:
        print(f"The shortest allowed gap is {MIN_MINUTES} minutes.")
        return 2
    DATA.mkdir(parents=True, exist_ok=True)
    definition = DATA / "task.xml"   # under private/: it names this PC's user and folders
    start = datetime.now().replace(second=0, microsecond=0)
    definition.write_text(
        task_xml(python=python_windowless(), workdir=ROOT, pilot=pilot, minutes=minutes,
                 user=current_user(), start=start),
        encoding="utf-16",
    )
    done = schtasks("/Create", "/TN", TASK_NAME, "/XML", str(definition), "/F")
    if done.returncode != 0:
        print("Task Scheduler refused the task:")
        print((done.stderr or done.stdout).strip())
        return 1
    print(f"Installed '{TASK_NAME}': a round about every {minutes} minutes, "
          f"{'pilot mode (nothing saved to the database)' if pilot else 'live mode'}.")
    print("Check on it with: .venv/Scripts/python scripts/home_worker.py status")
    return 0


def remove() -> int:
    done = schtasks("/Delete", "/TN", TASK_NAME, "/F")
    if done.returncode != 0:
        print("Nothing removed:", (done.stderr or done.stdout).strip())
        return 1
    print(f"Removed '{TASK_NAME}'. The files in private/home_worker/ stay.")
    return 0


def status() -> int:
    done = schtasks("/Query", "/TN", TASK_NAME, "/V", "/FO", "LIST")
    if done.returncode != 0:
        print(f"'{TASK_NAME}' is not installed.")
    else:
        wanted = ("Status:", "Last Run Time:", "Last Result:", "Next Run Time:", "Task To Run:", "Repeat: Every:")
        for line in done.stdout.splitlines():
            if line.strip().startswith(wanted):
                print(line.strip())
    from collector.home import read_rounds

    rounds = read_rounds(DATA / "rounds.jsonl")
    print(f"\nRounds logged: {len(rounds)}. The last 5:")
    for r in rounds[-5:]:
        if r.get("ran"):
            print(f"  {r.get('at')}  {r.get('mode')}  searches {r.get('searches_ok')}/{r.get('searches')}  "
                  f"job pages {r.get('details_ok')}/{r.get('details')}  refused {r.get('blocked') or 'no'}  "
                  f"saved {r.get('written')}  waiting {r.get('waiting')}")
        else:
            print(f"  {r.get('at')}  {r.get('mode')}  skipped ({r.get('reason')})")
    print("The full picture: .venv/Scripts/python -m collector.home --report")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="The home worker's Task Scheduler entry.")
    commands = parser.add_subparsers(dest="command", required=True)
    add = commands.add_parser("install", help="create or replace the task")
    add.add_argument("--pilot", action="store_true", help="rounds save nothing to the database")
    add.add_argument("--minutes", type=int, default=DEFAULT_MINUTES, help="minutes between rounds (10 or more)")
    commands.add_parser("status", help="show the task and the last rounds")
    commands.add_parser("remove", help="delete the task")
    args = parser.parse_args(argv)
    if sys.platform != "win32":
        print("This script sets up Windows Task Scheduler; run it on the Windows PC.")
        return 2
    if args.command == "install":
        return install(args.pilot, args.minutes)
    if args.command == "remove":
        return remove()
    return status()


if __name__ == "__main__":
    sys.exit(main())
