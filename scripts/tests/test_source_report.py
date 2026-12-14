"""Tests for scripts/source_report.py. All rows here are made up; nothing touches the network."""

from __future__ import annotations

import importlib.util
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from collector.db import SupabaseError

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("source_report", ROOT / "scripts" / "source_report.py")
sr = importlib.util.module_from_spec(spec)
sys.modules["source_report"] = sr  # dataclasses look their module up here
spec.loader.exec_module(sr)

NOW = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)


def stats(fetched=0, written=0, requests=0, deferred=0, error=None, **more):
    """One source's entry in runs.stats, shaped like collector.pipeline.run.SourceStats."""
    return {"fetched": fetched, "new": 0, "fresh": 0, "matched": 0, "duplicates": 0, "written": written,
            "unclassified": 0, "drafted": 0, "deferred": deferred, "requests": requests, "seconds": 1.0,
            "baseline": False, "error": error, "rejected": {}, **more}


def run(run_id, **sources):
    return {"id": run_id, "started_at": "2026-12-14T10:00:00+00:00",
            "stats": {"sources": sources, "totals": {"sources": len(sources)}}}


RUNS = [
    run(1, linkedin=stats(10, 2, 9, deferred=3), indeed=stats(40, 5, 3), hn=stats(2, 1, 2)),
    run(2, linkedin=stats(0, 0, 4, error="HTTPStatusError status=429"), indeed=stats(35, 4, 3)),
    run(3, linkedin=stats(8, 1, 9, deferred=1), indeed=stats(0, 0, 1, error="IndeedSearchError status=403")),
    run(4, linkedin=stats(0, 0, 4, error="HTTPStatusError status=429")),
]


def test_counts_runs_failures_and_success_rate_per_source():
    totals, unfinished = sr.aggregate(RUNS)
    assert unfinished == 0
    li = totals["linkedin"]
    assert (li.attempted, li.failed, li.succeeded) == (4, 2, 2)
    assert li.success_rate == 0.5
    assert (li.fetched, li.written, li.requests, li.deferred) == (18, 3, 26, 4)
    indeed = totals["indeed"]
    assert (indeed.attempted, indeed.failed) == (3, 1)
    assert indeed.success_rate == pytest.approx(2 / 3)
    assert (indeed.fetched, indeed.written, indeed.requests) == (75, 9, 7)
    hn = totals["hn"]
    assert (hn.attempted, hn.failed, hn.success_rate) == (1, 0, 1.0)
    assert set(totals) == {"linkedin", "indeed", "hn"}


def test_failures_are_tallied_by_kind():
    totals, _ = sr.aggregate(RUNS)
    assert dict(totals["linkedin"].errors) == {"HTTPStatusError status=429": 2}
    assert dict(totals["indeed"].errors) == {"IndeedSearchError status=403": 1}
    assert not totals["hn"].errors


def test_the_sources_filter_keeps_only_those_sources():
    totals, _ = sr.aggregate(RUNS, {"indeed"})
    assert set(totals) == {"indeed"}
    assert totals["indeed"].attempted == 3


def test_runs_without_stats_are_counted_apart_and_add_no_attempts():
    runs = [{"id": 5, "stats": None}, {"id": 6}, {"id": 7, "stats": {}}, {"id": 8, "stats": {"sources": "bad"}},
            run(9, hn=stats(1, 1, 1))]
    totals, unfinished = sr.aggregate(runs)
    assert unfinished == 4
    assert totals["hn"].attempted == 1 and set(totals) == {"hn"}


def test_odd_values_in_stats_do_not_break_the_count():
    odd = run(1, hn={"fetched": None, "written": "3", "requests": True, "deferred": 2.0, "error": ""},
              wwr="not a dict", ats={})
    totals, _ = sr.aggregate([odd])
    hn = totals["hn"]
    assert (hn.attempted, hn.failed, hn.fetched, hn.written, hn.requests, hn.deferred) == (1, 0, 0, 0, 0, 2)
    assert totals["ats"].attempted == 1       # an empty entry still means the source ran
    assert "wwr" not in totals                # a non-dict entry is not a source's stats


def test_a_source_with_no_runs_has_no_rate():
    assert sr.SourceTotals().success_rate is None


def test_report_text_lists_each_source_with_its_numbers():
    totals, unfinished = sr.aggregate(RUNS)
    text = sr.render(totals, unfinished, days=3, since=NOW - timedelta(days=3), run_count=4,
                     switches={"linkedin": True, "indeed": True, "hn": False})
    lines = text.splitlines()
    assert lines[0] == "Source report: last 3 days (since 2026-12-11 12:00 UTC), 4 collector runs"
    table = {line.split()[0]: line.split() for line in lines[3:6]}
    assert lines[2].split() == ["source", "state", "runs", "failed", "success", "fetched", "written", "requests", "deferred"]
    assert table["hn"] == ["hn", "off", "1", "0", "100.0%", "2", "1", "2", "-"]
    assert table["indeed"] == ["indeed", "on", "3", "1", "66.7%", "75", "9", "7", "-"]
    assert table["linkedin"] == ["linkedin", "on", "4", "2", "50.0%", "18", "3", "26", "4"]
    assert "Failures by kind:" in text
    assert "  linkedin: HTTPStatusError status=429 x2" in text
    assert "  indeed: IndeedSearchError status=403 x1" in text


def test_report_shows_requested_sources_that_never_ran():
    totals, _ = sr.aggregate(RUNS, {"glassdoor", "hn"})
    text = sr.render(totals, 0, days=1, since=NOW - timedelta(days=1), run_count=4,
                     switches={"glassdoor": False, "hn": True}, only={"glassdoor", "hn"})
    assert text.splitlines()[0].startswith("Source report: last 1 day (")
    rows = {line.split()[0]: line.split() for line in text.splitlines()[3:]}
    assert rows["glassdoor"] == ["glassdoor", "off", "0", "0", "-", "0", "0", "0", "-"]
    assert rows["hn"][2:5] == ["1", "0", "100.0%"]
    assert "Failures by kind" not in text


def test_report_with_no_runs_says_so_and_notes_unfinished_runs():
    text = sr.render({}, 2, days=3, since=NOW - timedelta(days=3), run_count=2)
    assert "2 collector runs, 2 without stats" in text
    assert "No source runs in this window." in text


def test_report_has_counts_and_source_names_only():
    totals, unfinished = sr.aggregate(RUNS)
    text = sr.render(totals, unfinished, days=3, since=NOW - timedelta(days=3), run_count=4)
    assert "@" not in text
    assert "state" in text  # no switches known: the column is there, with dashes
    assert all(line.split()[1] == "-" for line in text.splitlines()[3:6])


class FakeDb:
    """Stands in for Supabase: serves rows of one table in pages, and records the queries."""

    def __init__(self, runs, sources=None):
        self.runs, self.sources, self.queries, self.closed = runs, sources or [], [], False

    def select(self, table, params=None):
        self.queries.append((table, dict(params or {})))
        if table == "sources":
            return self.sources
        start, size = int(params["offset"]), int(params["limit"])
        return self.runs[start:start + size]

    def close(self):
        self.closed = True


def test_fetch_runs_reads_every_page_since_the_cutoff(monkeypatch):
    monkeypatch.setattr(sr, "PAGE", 2)
    db = FakeDb([{"id": n} for n in range(5)])
    rows = sr.fetch_runs(db, NOW - timedelta(days=3))
    assert [r["id"] for r in rows] == [0, 1, 2, 3, 4]
    assert [q[1]["offset"] for q in db.queries] == ["0", "2", "4"]
    first = db.queries[0][1]
    assert first["started_at"] == "gte.2026-12-11T12:00:00Z"
    assert first["order"] == "id.asc" and first["select"] == "id,started_at,stats"


def test_fetch_runs_stops_after_a_full_last_page(monkeypatch):
    monkeypatch.setattr(sr, "PAGE", 2)
    db = FakeDb([{"id": n} for n in range(4)])
    assert len(sr.fetch_runs(db, NOW)) == 4
    assert len(db.queries) == 3  # a full page ends with one more, empty, request


def test_main_prints_the_report_and_closes_the_connection(monkeypatch, capsys):
    db = FakeDb(RUNS, sources=[{"id": "linkedin", "enabled": True}, {"id": "indeed", "enabled": False}])
    monkeypatch.setattr(sr.Supabase, "from_env", classmethod(lambda cls: db))
    monkeypatch.setattr(sr, "load_dotenv", lambda: None)
    assert sr.main(["--days", "2", "--sources", "linkedin, indeed"]) == 0
    out = capsys.readouterr().out
    assert "last 2 days" in out
    assert "linkedin" in out and "indeed" in out and "hn " not in out
    assert db.closed
    assert [q[0] for q in db.queries] == ["runs", "sources"]


def test_main_reports_a_missing_setting_by_name_only(monkeypatch, capsys):
    def missing(cls):
        raise sr.MissingSetting("SUPABASE_URL is not set (put it in .env locally, or in GitHub secrets)")

    monkeypatch.setattr(sr.Supabase, "from_env", classmethod(missing))
    monkeypatch.setattr(sr, "load_dotenv", lambda: None)
    assert sr.main([]) == 2
    assert "SUPABASE_URL is not set" in capsys.readouterr().out


def test_main_hides_the_text_of_a_database_error(monkeypatch, capsys):
    class Broken(FakeDb):
        def select(self, table, params=None):
            raise SupabaseError(401, "a-private-code")

    db = Broken([])
    monkeypatch.setattr(sr.Supabase, "from_env", classmethod(lambda cls: db))
    monkeypatch.setattr(sr, "load_dotenv", lambda: None)
    assert sr.main([]) == 1
    out = capsys.readouterr().out
    assert out.strip() == "could not read the runs table: SupabaseError status=401"
    assert db.closed


def test_main_works_without_the_switches_when_the_sources_table_cannot_be_read(monkeypatch, capsys):
    class NoSources(FakeDb):
        def select(self, table, params=None):
            if table == "sources":
                raise SupabaseError(500, None)
            return super().select(table, params)

    db = NoSources(RUNS)
    monkeypatch.setattr(sr.Supabase, "from_env", classmethod(lambda cls: db))
    monkeypatch.setattr(sr, "load_dotenv", lambda: None)
    assert sr.main([]) == 0
    assert "linkedin" in capsys.readouterr().out


def test_days_must_be_above_zero(capsys):
    with pytest.raises(SystemExit):
        sr.main(["--days", "0"])
