"""Tests for scripts/home_worker.py. Nothing here touches Task Scheduler: schtasks is replaced."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("home_worker", ROOT / "scripts" / "home_worker.py")
hw = importlib.util.module_from_spec(spec)
sys.modules["home_worker"] = hw
spec.loader.exec_module(hw)

NS = {"t": "http://schemas.microsoft.com/windows/2004/02/mit/task"}
START = datetime(2026, 12, 22, 9, 30)


def definition(**changes) -> ET.Element:
    options = {"python": Path(r"C:\Work & Play\repo\.venv\Scripts\pythonw.exe"), "workdir": Path(r"C:\Work & Play\repo"),
               "pilot": True, "minutes": 12, "user": r"PC\someone", "start": START, **changes}
    text = hw.task_xml(**options)
    # The file is written as UTF-16; the parser wants the declaration to match the bytes it gets.
    return ET.fromstring(text.encode("utf-16"))


def text(root: ET.Element, path: str) -> str:
    found = root.find(path, NS)
    assert found is not None, path
    return found.text or ""


def test_the_task_runs_one_round_with_no_window_from_the_repo_folder():
    root = definition()
    assert text(root, "t:Actions/t:Exec/t:Command") == r"C:\Work & Play\repo\.venv\Scripts\pythonw.exe"
    assert text(root, "t:Actions/t:Exec/t:Arguments") == "-m collector.home --pilot"
    assert text(root, "t:Actions/t:Exec/t:WorkingDirectory") == r"C:\Work & Play\repo"


def test_live_mode_drops_the_pilot_flag():
    assert text(definition(pilot=False), "t:Actions/t:Exec/t:Arguments") == "-m collector.home"


def test_it_repeats_for_ever_at_the_chosen_gap():
    root = definition(minutes=15)
    trigger = "t:Triggers/t:TimeTrigger"
    assert text(root, f"{trigger}/t:Repetition/t:Interval") == "PT15M"
    assert text(root, f"{trigger}/t:Repetition/t:StopAtDurationEnd") == "false"
    assert root.find(f"{trigger}/t:Repetition/t:Duration", NS) is None   # no end
    assert text(root, f"{trigger}/t:StartBoundary") == "2026-12-22T09:30:00"


def test_it_needs_no_admin_rights_and_no_stored_password():
    root = definition()
    assert text(root, "t:Principals/t:Principal/t:LogonType") == "InteractiveToken"
    assert text(root, "t:Principals/t:Principal/t:RunLevel") == "LeastPrivilege"
    assert text(root, "t:Principals/t:Principal/t:UserId") == r"PC\someone"


def test_it_catches_up_after_sleep_never_overlaps_and_never_wakes_the_pc():
    settings = "t:Settings"
    root = definition()
    assert text(root, f"{settings}/t:StartWhenAvailable") == "true"
    assert text(root, f"{settings}/t:MultipleInstancesPolicy") == "IgnoreNew"
    assert text(root, f"{settings}/t:WakeToRun") == "false"
    assert text(root, f"{settings}/t:RunOnlyIfNetworkAvailable") == "true"
    assert text(root, f"{settings}/t:DisallowStartIfOnBatteries") == "false"
    assert text(root, f"{settings}/t:StopIfGoingOnBatteries") == "false"
    assert text(root, f"{settings}/t:ExecutionTimeLimit") == "PT25M"   # a stuck round is ended


def test_install_refuses_a_gap_under_ten_minutes(monkeypatch, capsys):
    called = []
    monkeypatch.setattr(hw, "schtasks", lambda *args: called.append(args))
    assert hw.install(pilot=True, minutes=9) == 2
    assert called == []
    assert "10 minutes" in capsys.readouterr().out


def fake_schtasks(calls, returncode=0, stderr=""):
    def run(*args):
        calls.append(args)
        return subprocess.CompletedProcess(args, returncode, stdout="", stderr=stderr)
    return run


@pytest.fixture
def sandbox(monkeypatch, tmp_path):
    """Point the script at a temp folder so no test writes into private/."""
    monkeypatch.setattr(hw, "DATA", tmp_path / "home_worker")
    monkeypatch.setattr(hw, "python_windowless", lambda: tmp_path / "pythonw.exe")
    monkeypatch.setattr(hw, "current_user", lambda: r"PC\someone")
    return tmp_path


def test_install_writes_the_definition_and_hands_it_to_task_scheduler(monkeypatch, sandbox):
    calls = []
    monkeypatch.setattr(hw, "schtasks", fake_schtasks(calls))
    assert hw.install(pilot=True, minutes=12) == 0
    written = sandbox / "home_worker" / "task.xml"
    assert calls == [("/Create", "/TN", hw.TASK_NAME, "/XML", str(written), "/F")]
    root = ET.fromstring(written.read_bytes())
    assert text(root, "t:Actions/t:Exec/t:Arguments") == "-m collector.home --pilot"


def test_install_reports_a_refusal(monkeypatch, sandbox, capsys):
    monkeypatch.setattr(hw, "schtasks", fake_schtasks([], returncode=1, stderr="Access is denied."))
    assert hw.install(pilot=False, minutes=12) == 1
    assert "Access is denied." in capsys.readouterr().out


def test_remove_deletes_only_this_task(monkeypatch):
    calls = []
    monkeypatch.setattr(hw, "schtasks", fake_schtasks(calls))
    assert hw.remove() == 0
    assert calls == [("/Delete", "/TN", hw.TASK_NAME, "/F")]


def test_other_systems_are_told_it_is_windows_only(monkeypatch, capsys):
    monkeypatch.setattr(hw.sys, "platform", "linux")
    assert hw.main(["status"]) == 2
    assert "Windows" in capsys.readouterr().out
