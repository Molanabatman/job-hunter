"""The pipeline core: duplicates, freshness, baseline, failure isolation,
cross-source duplicates, details, scheduling and the company-board source.
All data is made up; no network."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import time
import httpx
import pytest

from collector.pipeline.normalise import fingerprint, is_fresh, norm_company, norm_title, provisional_title
from collector.pipeline.run import Decision, Pipeline, is_due, run_collector, window_start
from collector.pipeline.store import MemoryStore
from collector.sources.ats import CompanyBoards, auto_grow
from collector.sources.base import BoardClient, RawJob, Source, SourceTimeout
from collector.sources.hn import HackerNews

NOW = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)


def job(source="a", sid="1", title="Backend Engineer", company="Acme", hours_old=1.0, **kw) -> RawJob:
    return RawJob(
        source=source, source_id=sid, url=f"https://example.com/{source}/{sid}", title=title,
        company=company, location=kw.pop("location", "Remote"),
        description=kw.pop("description", "Build APIs."),
        posted_at=None if hours_old is None else NOW - timedelta(hours=hours_old),
        is_remote=kw.pop("is_remote", True), **kw,
    )


class ListSource(Source):
    default_interval_minutes = 30

    def __init__(self, sid, jobs, gives_post_time=True, fail=None):
        self.id = sid
        self.jobs = jobs
        self.gives_post_time = gives_post_time
        self.fail = fail
        self.detail_calls = 0

    def fetch(self, ctx):
        if self.fail:
            raise self.fail
        return list(self.jobs)

    def fetch_details(self, ctx, job):
        self.detail_calls += 1
        return RawJob(**{**job.__dict__, "description": "Full text.", "details_needed": False})


def run(store, *sources, now=NOW, pipeline=None, only=None):
    return run_collector(store, {s.id: s for s in sources}, "manual", now=now, pipeline=pipeline,
                         only=only, client=httpx.Client())


def test_second_run_adds_no_repeats():
    store = MemoryStore()
    src = ListSource("a", [job(sid="1"), job(sid="2", title="Frontend Engineer")])
    first = run(store, src)
    assert first["sources"]["a"]["written"] == 2
    second = run(store, src, now=NOW + timedelta(minutes=31))
    assert second["sources"]["a"]["new"] == 0 and second["sources"]["a"]["written"] == 0
    assert len(store.jobs) == 2


def test_old_posts_are_not_written_but_are_remembered():
    store = MemoryStore()
    src = ListSource("a", [job(sid="1", hours_old=49), job(sid="2", hours_old=47, title="Dev")])
    stats = run(store, src)["sources"]["a"]
    assert (stats["fresh"], stats["written"]) == (1, 1)
    assert "a:1" in store.seen


def test_first_run_of_a_source_without_post_times_shows_nothing():
    store = MemoryStore()
    src = ListSource("b", [job(source="b", sid="1", hours_old=None)], gives_post_time=False)
    stats = run(store, src)["sources"]["b"]
    assert stats["baseline"] and stats["written"] == 0
    src.jobs.append(job(source="b", sid="2", hours_old=None, title="Dev"))
    stats = run(store, src, now=NOW + timedelta(minutes=31))["sources"]["b"]
    assert stats["new"] == 1 and stats["written"] == 1


def test_a_failing_source_does_not_stop_the_others():
    store = MemoryStore()
    bad = ListSource("bad", [], fail=httpx.ConnectError("boom"))
    good = ListSource("good", [job(source="good")])
    result = run(store, bad, good)
    assert result["sources"]["good"]["written"] == 1
    assert result["sources"]["bad"]["error"] == "ConnectError"
    assert store.sources["bad"]["fail_streak"] == 1 and store.sources["bad"]["last_ok_at"] is None
    assert store.sources["good"]["last_ok_at"] == NOW
    assert result["totals"]["failed"] == 1


def test_throttle_cooldown_survives_runs_and_preserves_last_success():
    class ThrottledSource(ListSource):
        back_off_when_throttled = True

        def fetch(self, ctx):
            ctx.get("https://example.com/jobs")
            return self.jobs

    store = MemoryStore()
    source = ThrottledSource("a", [job()])
    run(store, ListSource("a", []), now=NOW - timedelta(hours=1))
    responses = iter([
        httpx.Response(429, headers={"Retry-After": "2400"}),
        httpx.Response(429, headers={"Retry-After": "Mon, 14 Dec 2026 15:00:00 GMT"}),
        httpx.Response(200),
    ])
    with httpx.Client(transport=httpx.MockTransport(lambda _: next(responses))) as client:
        def poll(now, only=None):
            return run_collector(store, {"a": source}, "manual", now=now, only=only, client=client)

        assert poll(NOW)["totals"]["failed"] == 1
        assert store.sources["a"]["last_ok_at"] == NOW - timedelta(hours=1)
        assert store.sources["a"]["cooldown_until"] == NOW + timedelta(minutes=40)
        assert poll(NOW + timedelta(minutes=39), {"a"})["totals"]["sources"] == 0
        assert poll(NOW + timedelta(minutes=40))["totals"]["failed"] == 1
        assert store.sources["a"]["cooldown_until"] == NOW + timedelta(hours=3)
        assert poll(NOW + timedelta(hours=3))["totals"]["written"] == 1
        assert store.sources["a"]["cooldown_until"] is None
        assert store.sources["a"]["fail_streak"] == 0


def test_same_job_on_two_sources_is_written_once_and_the_company_link_is_kept():
    store = MemoryStore()
    a = ListSource("a", [job(source="a", sid="1", title="Backend Engineer (Remote)", company="Acme Inc.")])
    run(store, a)
    b = ListSource("b", [job(source="b", sid="9", title="Backend Engineer", company="ACME",
                             apply_url="https://acme.example/apply")])
    stats = run(store, b, now=NOW + timedelta(minutes=5))["sources"]["b"]
    assert stats["duplicates"] == 1 and stats["written"] == 0
    assert len(store.jobs) == 1 and store.jobs[0]["apply_url"] == "https://acme.example/apply"


def test_duplicates_inside_one_batch_are_written_once():
    store = MemoryStore()
    src = ListSource("a", [job(sid="1"), job(sid="2")])  # same company, title, place
    stats = run(store, src)["sources"]["a"]
    assert stats["written"] == 1 and stats["duplicates"] == 1


def test_details_are_fetched_only_for_jobs_that_pass_the_prefilter():
    store = MemoryStore()
    src = ListSource("a", [job(sid="1", details_needed=True, description=""),
                           job(sid="2", title="Sales Rep", details_needed=True, description="")])
    pipeline = Pipeline(prefilter=lambda j, t: Decision("Sales" not in t, "title"))
    stats = run(store, src, pipeline=pipeline)["sources"]["a"]
    assert src.detail_calls == 1
    assert stats["rejected"] == {"title": 1} and stats["written"] == 1
    assert store.jobs[0]["description"] == "Full text."


def test_jobs_whose_details_ran_out_of_time_are_retried_next_run():
    class SlowDetails(ListSource):
        def fetch_details(self, ctx, job):
            raise SourceTimeout()

    store = MemoryStore()
    src = SlowDetails("a", [job(sid="1", details_needed=True, description="")])
    run(store, src)
    assert "a:1" not in store.seen and not store.jobs


def test_postfilter_updates_reach_the_row():
    store = MemoryStore()
    pipeline = Pipeline(postfilter=lambda j, t: Decision(True, updates={"track": "backend", "tier": 2}))
    run(store, ListSource("a", [job()]), pipeline=pipeline)
    assert store.jobs[0]["track"] == "backend" and store.jobs[0]["tier"] == 2


def test_only_due_sources_run():
    store = MemoryStore()
    src = ListSource("a", [job()])
    run(store, src)
    assert run(store, src, now=NOW + timedelta(minutes=10))["totals"]["sources"] == 0
    assert run(store, src, now=NOW + timedelta(minutes=29, seconds=30))["totals"]["sources"] == 1


def test_only_flag_runs_a_source_that_is_not_due():
    store = MemoryStore()
    src = ListSource("a", [job()])
    run(store, src)
    assert run(store, src, now=NOW + timedelta(minutes=1), only={"a"})["totals"]["sources"] == 1


def test_a_source_that_starts_off_is_created_switched_off_and_does_not_run():
    store = MemoryStore()
    trial = ListSource("trial", [job(source="trial")])
    trial.default_enabled = False
    assert run(store, trial)["totals"]["sources"] == 0
    assert store.load_sources()["trial"]["enabled"] is False
    # --only still runs it, for a manual test.
    assert run(store, trial, only={"trial"})["totals"]["sources"] == 1
    # The owner's switch wins once the row exists.
    store.update_source("trial", {"enabled": True})
    store.ensure_sources({"trial": 30}, {"trial"})
    assert store.load_sources()["trial"]["enabled"] is True


def test_hn_runs_every_15_minutes_in_the_first_week():
    row = {"enabled": True, "interval_minutes": 60, "last_run_at": datetime(2026, 12, 3, 10, 0, tzinfo=timezone.utc)}
    assert is_due(HackerNews(), row, datetime(2026, 12, 3, 10, 15, tzinfo=timezone.utc))
    row["last_run_at"] = datetime(2026, 12, 14, 10, 0, tzinfo=timezone.utc)
    assert not is_due(HackerNews(), row, datetime(2026, 12, 14, 10, 15, tzinfo=timezone.utc))


def test_window_covers_the_gap_since_the_last_good_run_up_to_48_hours():
    assert window_start({}, NOW) == NOW - timedelta(hours=48)
    assert window_start({"last_ok_at": NOW - timedelta(hours=3)}, NOW) == NOW - timedelta(hours=3, minutes=15)
    assert window_start({"last_ok_at": NOW - timedelta(days=5)}, NOW) == NOW - timedelta(hours=48)


def test_normalising():
    assert norm_company("Acme, Inc.") == norm_company("ACME") == "acme"
    assert norm_title("Backend Engineer (Remote)") == norm_title("Backend Engineer - Remote, US") == "backend engineer"
    assert fingerprint(job(company=None)) != fingerprint(job(company=None, source="b"))
    assert is_fresh(job(hours_old=-5), NOW)  # a future date counts as now
    free = job(title=None, description="\n  Acme | Senior Dev | Remote\nmore")
    assert provisional_title(free) == "Acme | Senior Dev | Remote"


# ---- company boards (the source itself is tested in test_ats.py) ----

class FakeBoards(BoardClient):
    ats = "greenhouse"

    def list_jobs(self, ctx, slug, company):
        return [job(source="ats", sid=f"greenhouse:{slug}:1", company=company or slug, hours_old=2),
                job(source="ats", sid=f"greenhouse:{slug}:2", company=company or slug, hours_old=300,
                    title="Old Role")]

    def board_slugs_in(self, text):
        return {m.split("/")[0] for m in text.split("boards.greenhouse.io/")[1:]}


def boards_source(client):
    src = CompanyBoards()
    src.clients = {"greenhouse": client}
    return src


def test_board_jobs_go_through_the_pipeline_and_old_ones_never_leave_the_source():
    store = MemoryStore()
    store.add_boards([{"ats": "greenhouse", "slug": s, "company": None, "added_by": "seed"} for s in ("one", "two")])
    stats = run(store, boards_source(FakeBoards()))["sources"]["ats"]
    assert stats["fetched"] == 2 and stats["written"] == 2  # the 300-hour-old jobs never left the source
    assert all(b["last_polled_at"] == NOW for b in store.boards.values())


def test_auto_grow_adds_linked_boards_once():
    store = MemoryStore()
    store.add_boards([{"ats": "greenhouse", "slug": "known", "company": None, "added_by": "seed"}])
    src = boards_source(FakeBoards())
    jobs = [job(description="Apply at https://boards.greenhouse.io/newco/jobs/1 or boards.greenhouse.io/known")]
    assert auto_grow(store, src, jobs) == 1
    assert store.boards[("greenhouse", "newco")]["added_by"] == "auto"
    assert auto_grow(store, src, jobs) == 0


@pytest.mark.parametrize("hours", [0.5, 47.9])
def test_fresh_edges(hours):
    assert is_fresh(job(hours_old=hours), NOW)


# ---- a source whose fetch never ends ----

def test_a_source_that_never_ends_is_given_up_and_the_others_are_saved(monkeypatch):
    import threading

    from collector.pipeline import run as run_module

    release = threading.Event()

    class Hanging(ListSource):
        timeout_seconds = 0.3

        def fetch(self, ctx):
            release.wait(10)        # e.g. an answer that never ends
            return []

    monkeypatch.setattr(run_module, "STUCK_GRACE_SECONDS", 0.2)
    store = MemoryStore()
    stuck = Hanging("stuck", [])
    good = ListSource("good", [job(source="good")])
    try:
        started = time.monotonic()
        result = run(store, stuck, good)
        assert time.monotonic() - started < 5.0                      # the run was not held up
    finally:
        release.set()
    assert result["sources"]["good"]["written"] == 1 and store.sources["good"]["last_ok_at"] == NOW
    assert result["sources"]["stuck"]["error"] == "SourceStuck"
    assert store.sources["stuck"]["fail_streak"] == 1 and store.sources["stuck"]["last_error"] == "SourceStuck"
    assert result["totals"]["failed"] == 1


def test_a_source_left_without_a_thread_stays_due_and_is_not_blamed(monkeypatch):
    import threading

    from collector.pipeline import run as run_module

    release = threading.Event()

    class Hanging(ListSource):
        timeout_seconds = 0.3

        def fetch(self, ctx):
            release.wait(10)
            return []

    monkeypatch.setattr(run_module, "STUCK_GRACE_SECONDS", 0.2)
    monkeypatch.setattr(run_module, "FETCH_THREADS", 1)
    store = MemoryStore()
    waiting = ListSource("waiting", [job(source="waiting")])
    waiting.timeout_seconds = 0.3
    try:
        result = run(store, Hanging("stuck", []), waiting)
    finally:
        release.set()
    assert result["sources"]["waiting"]["error"] == "SourceNotStarted"
    assert store.sources["waiting"]["fail_streak"] == 0 and store.sources["waiting"]["last_run_at"] is None
    assert store.sources["stuck"]["fail_streak"] == 1
