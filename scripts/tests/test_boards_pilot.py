"""Tests for scripts/boards_pilot.py. Boards and jobs are made up; nothing touches the network."""

from __future__ import annotations

import importlib.util
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from collector.pipeline.rules import Rules
from collector.pipeline.run import Pipeline
from collector.pipeline.store import MemoryStore
from collector.sources.ats import CompanyBoards, mark_matched
from collector.sources.base import BoardClient, RawJob

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("boards_pilot", ROOT / "scripts" / "boards_pilot.py")
bp = importlib.util.module_from_spec(spec)
sys.modules["boards_pilot"] = bp
spec.loader.exec_module(bp)

NOW = datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc)


class Fake(BoardClient):
    ats = "alpha"

    def list_jobs(self, ctx, slug, company):
        def job(n, title, hours):
            return RawJob(source="ats", source_id=f"alpha:{slug}:{n}", url=f"https://example.com/{slug}/{n}",
                          title=title, company=slug, location="Remote, worldwide", description="Build APIs in Python.",
                          posted_at=NOW - timedelta(hours=hours), is_remote=True,
                          extra={"ats": "alpha", "slug": slug, "job_id": str(n)})
        return [job(1, "Backend Developer", 3), job(2, "Backend Developer", 400), job(3, "Head Chef", 3)]

    def board_slugs_in(self, text):
        return set()


def test_a_round_runs_the_real_rules_and_records_counts_only():
    store = MemoryStore()
    store.add_boards([{"ats": "alpha", "slug": "acme", "company": None, "added_by": "list"}])
    rules = Rules.load([])
    source = CompanyBoards()
    source.clients = {"alpha": Fake()}
    source.relevant = rules.fits_title
    pipeline = Pipeline(prefilter=rules.prefilter, postfilter=rules.postfilter,
                        after_write=lambda jobs: mark_matched(store, jobs, NOW))
    record = bp.one_round(store, source, pipeline, NOW)
    assert record["boards"]["ok"] == 1 and record["boards"]["listed"] == 3
    assert record["boards"]["fitting"] == 2 and record["boards"]["kept"] == 1
    assert record["written"] == 1 and "failed" not in record
    assert "acme" not in str(record) and "Backend" not in str(record)
    assert store.boards[("alpha", "acme")]["last_match_at"] == NOW   # a saved job brings the board back soon


def test_the_board_summary_counts_each_system():
    hour = timedelta(hours=1)
    boards = [
        {"ats": "alpha", "slug": "a", "last_polled_at": NOW, "jobs_open": 9, "relevant_open": 2,
         "last_fresh_at": NOW, "last_match_at": NOW, "next_poll_at": NOW - hour},
        {"ats": "alpha", "slug": "b", "last_polled_at": NOW, "jobs_open": 0, "relevant_open": 0, "next_poll_at": NOW + hour},
        {"ats": "alpha", "slug": "c"},
        {"ats": "alpha", "slug": "d", "last_polled_at": NOW, "fail_streak": 3, "enabled": False,
         "last_error": "HTTPStatusError status=404"},
        {"ats": "beta", "slug": "e", "last_polled_at": NOW, "jobs_open": 4, "relevant_open": 0},
    ]
    summary = bp.board_summary(boards, NOW)
    assert summary["alpha"] == {
        "boards": 4, "switched_off": 1, "read_ok": 2, "empty": 1, "with_fitting_titles": 1,
        "fresh_fitting_job_seen": 1, "gave_a_saved_job": 1, "due_now": 1, "not_read_yet": 1,
        "failing": 1, "error:HTTPStatusError status=404": 1,
    }
    assert summary["beta"]["read_ok"] == 1 and summary["beta"]["with_fitting_titles"] == 0


def test_the_steady_load_adds_up_each_boards_own_pace():
    boards = [
        {"ats": "alpha", "slug": "hot", "last_polled_at": NOW, "jobs_open": 9, "relevant_open": 2, "last_match_at": NOW},
        {"ats": "alpha", "slug": "empty", "last_polled_at": NOW, "jobs_open": 0, "relevant_open": 0},
        {"ats": "alpha", "slug": "unread"},
        {"ats": "alpha", "slug": "off", "last_polled_at": NOW, "enabled": False},
    ]
    assert bp.polls_a_day(boards, NOW) == round(24 * 60 / 15 + 0.5)   # 96 for the hot board, half a poll for the empty one
