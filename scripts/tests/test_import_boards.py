"""Tests for scripts/import_boards.py. The list text here is made up; nothing touches the network."""

from __future__ import annotations

import importlib.util
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from collector.pipeline.local_store import LocalStore

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("import_boards", ROOT / "scripts" / "import_boards.py")
ib = importlib.util.module_from_spec(spec)
sys.modules["import_boards"] = ib
spec.loader.exec_module(ib)

NOW = datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc)


def test_every_system_with_a_client_can_be_imported():
    from collector.sources.boards import all_clients

    assert set(ib.SYSTEMS) == set(all_clients())


@pytest.mark.parametrize("system, slug, url, expected", [
    ("greenhouse", "AcmeLabs", "", "acmelabs"),                    # the API ignores case; one spelling only
    ("workable", " Acme-Labs ", "", "acme-labs"),
    ("smartrecruiters", "AcmeLabs", "", "AcmeLabs"),              # kept as given
    ("ashby", "Acme", "", "Acme"),
    ("ashby", "acme%20labs", "", "acme labs"),                     # the list's spelling of a space
    ("ashby", "acme  labs", "", None),
    ("ashby", "acme%2Flabs", "", None),                            # never a path separator
    ("lever", "acme", "https://jobs.lever.co/acme", "acme"),
    ("lever", "acme", "https://jobs.eu.lever.co/acme", None),      # the EU instance is not read
    ("recruitee", "Acme", "", "acme"),
    ("recruitee", "jobs.example.com", "", None),                   # a company's own domain is not a slug
    ("teamtailor", "https://careers.example.com", "", None),
    ("breezy", "acme_labs", "", None),                             # not a host label
    ("breezy", "-acme", "", None),
    ("greenhouse", "acme/../other", "", None),
    ("greenhouse", "acme..labs", "", None),
    ("greenhouse", "", "", None),
    ("greenhouse", "a" * 101, "", None),
    ("unknown", "acme", "", None),
])
def test_slugs_are_cleaned_or_refused(system, slug, url, expected):
    assert ib.clean_slug(system, slug, url) == expected


def test_a_list_becomes_rows_without_repeats_or_bad_slugs():
    text = (
        "name,slug,url\n"
        '"Acme, Inc.",Acme,https://job-boards.greenhouse.io/Acme\n'
        "Acme again,acme,https://job-boards.greenhouse.io/acme\n"
        "  Spaced   Name  ,spaced,https://job-boards.greenhouse.io/spaced\n"
        "Bad,bad slug,https://example.com\n"
        ",noname,https://job-boards.greenhouse.io/noname\n"
    )
    rows, left_out = ib.read_list("greenhouse", text)
    assert rows == [
        {"ats": "greenhouse", "slug": "acme", "company": "Acme, Inc.", "added_by": "list"},
        {"ats": "greenhouse", "slug": "spaced", "company": "Spaced Name", "added_by": "list"},
        {"ats": "greenhouse", "slug": "noname", "company": None, "added_by": "list"},
    ]
    assert left_out == {"repeat": 1, "unusable": 1}


def test_a_file_that_is_not_the_list_is_refused():
    with pytest.raises(ValueError):
        ib.read_list("greenhouse", "<html>Not found</html>")
    with pytest.raises(ValueError):
        ib.read_list("greenhouse", "")


def test_boards_already_in_the_table_are_left_out_whatever_their_case():
    rows = [{"ats": "ashby", "slug": s, "company": None, "added_by": "list"} for s in ("Acme", "beta", "gamma")]
    known = {("ashby", "acme"), ("greenhouse", "beta")}
    assert [r["slug"] for r in ib.new_rows(rows, known, None)] == ["beta", "gamma"]
    assert [r["slug"] for r in ib.new_rows(rows, known, 1)] == ["beta"]


def test_first_polls_are_spread_over_the_hours_given():
    rows = [{"ats": "ashby", "slug": f"b{i}", "company": None, "added_by": "list"} for i in range(4)]
    picks = iter([0.0, 0.25, 0.5, 1.0])
    out = ib.spread(rows, NOW, 6, pick=lambda: next(picks))
    assert [r["next_poll_at"] - NOW for r in out] == [timedelta(hours=h) for h in (0, 1.5, 3, 6)]
    assert "next_poll_at" not in rows[0]                           # the input is not changed


def fake_download(lists):
    def download(client, system):
        if system not in lists:
            raise ValueError("no such list")
        return lists[system]
    return download


def test_a_local_import_adds_new_boards_once_and_keeps_old_ones(monkeypatch, tmp_path, capsys):
    path = tmp_path / "store.json"
    store = LocalStore(path)
    store.add_boards([{"ats": "greenhouse", "slug": "acme", "company": "Hand Picked", "added_by": "seed"}])
    store.save()
    monkeypatch.setattr(ib, "download", fake_download({
        "greenhouse": "name,slug,url\nAcme,acme,\nBeta,beta,\n",
        "ashby": "name,slug,url\nGamma,Gamma,\n",
    }))
    assert ib.main(["--local", str(path), "--systems", "greenhouse,ashby"]) == 0
    assert "added: 2 boards" in capsys.readouterr().out
    boards = LocalStore(path).boards
    assert set(boards) == {("greenhouse", "acme"), ("greenhouse", "beta"), ("ashby", "Gamma")}
    assert boards[("greenhouse", "acme")]["company"] == "Hand Picked" and boards[("greenhouse", "acme")]["added_by"] == "seed"
    assert boards[("ashby", "Gamma")]["added_by"] == "list" and boards[("ashby", "Gamma")]["next_poll_at"] is not None
    # A second import finds nothing new.
    assert ib.main(["--local", str(path), "--systems", "greenhouse,ashby"]) == 0
    assert "added: 0 boards" in capsys.readouterr().out


def test_a_dry_run_writes_nothing_and_a_missing_list_is_reported(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(ib, "download", fake_download({"greenhouse": "name,slug,url\nAcme,acme,\n"}))
    assert ib.main(["--dry-run", "--systems", "greenhouse,lever"]) == 1
    out = capsys.readouterr().out
    assert "greenhouse: in the list 1; new 1" in out and "lever: could not read the list (ValueError)" in out
    assert "would add: 1 boards" in out
    assert list(tmp_path.iterdir()) == []


def test_an_unknown_system_is_refused_before_any_download(monkeypatch, capsys):
    monkeypatch.setattr(ib, "download", lambda *a: pytest.fail("no download expected"))
    assert ib.main(["--dry-run", "--systems", "greenhouse,nosuch"]) == 2
    assert "nosuch" in capsys.readouterr().out
