"""The home worker's runner (collector/home.py) and its local store: one round end to end on a
fake source, the round lock, the round log, the heartbeat and the report. No network."""

from __future__ import annotations

import io
import json
import os
import time
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from collector import home
from collector.home import RoundLock, heartbeat, read_rounds, report, round_record, run_round, summarise
from collector.pipeline.local_store import LocalStore
from collector.pipeline.run import Pipeline, _cooldown_until, run_collector
from collector.pipeline.store import MemoryStore
from collector.sources.base import RawJob, Source

NOW = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)


def job(sid: str, title: str = "Backend Engineer", minutes_old: int = 20, base: datetime = NOW) -> RawJob:
    return RawJob(source="linkedin", source_id=sid, url=f"https://example.com/jobs/{sid}", title=title,
                  company="Orchard Lane", location="Lahore, Pakistan", description="Build APIs.",
                  posted_at=base - timedelta(minutes=minutes_old), is_remote=True)


class FakeHome(Source):
    """A home source that returns fixed jobs and reports request counts like the real one."""
    id = "linkedin_home"
    runs_on = "home"
    default_interval_minutes = 10
    back_off_when_throttled = True
    first_cooldown_minutes = 12
    max_cooldown_minutes = 180

    def __init__(self, jobs, refuse: bool = False) -> None:
        self.jobs, self.refuse, self.finished = jobs, refuse, 0

    def fetch(self, ctx):
        if self.refuse:
            ctx.get("https://example.com/search")
        return list(self.jobs)

    def finish(self, now=None):
        self.finished += 1
        return {"searches": 3, "searches_ok": 2 if self.refuse else 3, "details": 2, "details_ok": 2,
                "cards": len(self.jobs), "blocked": 429 if self.refuse else None,
                "blocked_at": "search" if self.refuse else None, "newest_minutes": 7, "waiting": 1}


def refusing_client() -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(429)))


@pytest.fixture
def no_real_http(monkeypatch):
    """run_collector builds its own client: make sure a test never reaches the network."""
    monkeypatch.setattr("collector.pipeline.run.new_http_client", refusing_client)


# ---- one round --------------------------------------------------------------


def test_a_pilot_round_saves_to_the_local_file_and_logs_one_line_of_counts(tmp_path, no_real_http):
    source = FakeHome([job("1"), job("2", "Kotlin Developer")])
    code = run_round(pilot=True, data=tmp_path, sources={source.id: source}, now=NOW, pipeline=Pipeline())
    assert code == 0 and source.finished == 1

    rounds = read_rounds(tmp_path / "rounds.jsonl")
    assert len(rounds) == 1
    record = rounds[0]
    assert record["mode"] == "pilot" and record["ran"] is True and record["source"] == "linkedin_home"
    assert record["written"] == 2 and record["searches"] == 3 and record["newest_minutes"] == 7
    assert "title" not in json.dumps(record) and "Orchard" not in json.dumps(record)   # counts only

    store = LocalStore(tmp_path / "pilot_store.json")                # a new process reads it back
    assert [j["source_id"] for j in store.jobs] == ["1", "2"]
    assert store.jobs[0]["posted_at"] == NOW - timedelta(minutes=20)
    assert store.sources["linkedin_home"]["last_ok_at"] == NOW
    assert store.settings()["home_worker"]["last"] == "ok"

    # The next round, in a new process, remembers what was seen.
    again = FakeHome([job("1"), job("2", "Kotlin Developer"), job("3", "Python Developer")])
    later = NOW + timedelta(minutes=12)
    assert run_round(pilot=True, data=tmp_path, sources={again.id: again}, now=later, pipeline=Pipeline()) == 0
    assert read_rounds(tmp_path / "rounds.jsonl")[1]["written"] == 1
    assert len(LocalStore(tmp_path / "pilot_store.json").jobs) == 3


def test_a_refused_round_is_not_an_error_and_the_next_start_waits(tmp_path, no_real_http):
    source = FakeHome([job("1")], refuse=True)
    assert run_round(pilot=True, data=tmp_path, sources={source.id: source}, now=NOW, pipeline=Pipeline()) == 0
    first = read_rounds(tmp_path / "rounds.jsonl")[0]
    assert first["ran"] is True and first["blocked"] == 429 and first["error"].endswith("status=429")

    quiet = FakeHome([job("1")])
    soon = NOW + timedelta(minutes=5)
    assert run_round(pilot=True, data=tmp_path, sources={quiet.id: quiet}, now=soon, pipeline=Pipeline()) == 0
    second = read_rounds(tmp_path / "rounds.jsonl")[1]
    assert second["ran"] is False and second["reason"] == "cooldown"
    beat = LocalStore(tmp_path / "pilot_store.json").settings()["home_worker"]
    assert beat["last"] == "cooldown" and beat["refused_24h"] == 1 and beat["rounds_24h"] == 1


def test_a_round_that_crashes_returns_an_error_code_and_still_logs_the_round(tmp_path, no_real_http):
    class Broken:
        def __getattr__(self, name):
            raise RuntimeError("boom")

    source = FakeHome([job("1")])
    code = run_round(pilot=True, data=tmp_path, sources={source.id: source}, store=Broken(), now=NOW,
                     pipeline=Pipeline())
    assert code == 1
    assert read_rounds(tmp_path / "rounds.jsonl")[0]["ran"] is False


def test_no_home_sources_is_an_error(tmp_path):
    assert run_round(pilot=True, data=tmp_path, sources={}, now=NOW) == 1


def test_skip_reasons():
    stats_missing = None
    off = round_record(NOW, "live", "x", stats_missing, {}, {"enabled": False}, 0.1)
    cool = round_record(NOW, "live", "x", stats_missing, {}, {"cooldown_until": (NOW + timedelta(minutes=3)).isoformat()}, 0.1)
    idle = round_record(NOW, "live", "x", stats_missing, {}, {"cooldown_until": (NOW - timedelta(minutes=3)).isoformat()}, 0.1)
    assert (off["reason"], cool["reason"], idle["reason"]) == ("off", "cooldown", "not_due")


# ---- the lock ---------------------------------------------------------------


def test_two_rounds_never_overlap_and_a_dead_lock_is_cleared(tmp_path):
    path = tmp_path / "round.lock"
    with RoundLock(path) as first:
        assert first.held and path.exists()
        with RoundLock(path) as second:
            assert not second.held
        assert path.exists()                      # the loser never removes the winner's lock
    assert not path.exists()

    path.write_text("4242", encoding="utf-8")     # left behind by a round that died long ago
    old = time.time() - home.LOCK_STALE.total_seconds() - 60
    os.utime(path, (old, old))
    with RoundLock(path) as third:
        assert third.held
    assert not path.exists()


# ---- the heartbeat and the report -------------------------------------------


def line(minutes: int, **kw) -> dict:
    base = {"at": (NOW + timedelta(minutes=minutes)).isoformat(timespec="seconds"), "mode": "pilot",
            "source": "linkedin_home", "ran": True, "searches": 3, "searches_ok": 3, "details": 5,
            "details_ok": 5, "cards": 80, "blocked": None, "blocked_at": None, "newest_minutes": 6,
            "new": 20, "matched": 5, "written": 3, "deferred": 0, "waiting": 0}
    return {**base, **kw}


def test_heartbeat_counts_the_last_day_only():
    history = [line(-60 * 30), line(-60, blocked=429, blocked_at="search", searches_ok=1)]
    beat = heartbeat([line(0)], NOW, history)
    assert beat["seen_at"] == NOW.isoformat(timespec="seconds") and beat["last"] == "ok"
    assert beat["rounds_24h"] == 2 and beat["requests_24h"] == 16 and beat["refused_24h"] == 1
    assert beat["written_24h"] == 6
    assert beat["ok_at"] == NOW.isoformat(timespec="seconds")


def test_heartbeat_names_the_last_good_round_for_the_cloud_fallback():
    refused = dict(blocked=429, blocked_at="search", searches_ok=0)
    beat = heartbeat([line(0, **refused)], NOW, [line(-90), line(-30, **refused)])
    assert beat["last"] == "refused"
    assert beat["ok_at"] == (NOW - timedelta(minutes=90)).isoformat(timespec="seconds")
    # No good round within a day: nothing to name, so the fallback may run.
    assert heartbeat([line(0, **refused)], NOW, [line(-60 * 30)])["ok_at"] is None
    assert heartbeat([{"at": NOW.isoformat(), "ran": False, "reason": "cooldown"}], NOW, [])["ok_at"] is None


def test_the_summary_measures_refusals_recovery_and_sleep_gaps():
    rounds = [
        line(0),
        line(12, blocked=429, blocked_at="job page", details=2, details_ok=1),
        {"at": (NOW + timedelta(minutes=24)).isoformat(), "ran": False, "reason": "cooldown"},
        line(36),
        line(36 + 400),                           # the laptop slept for hours
        line(36 + 412, blocked=999, blocked_at="search", searches=1, searches_ok=0, details=0, details_ok=0),
        line(36 + 424, blocked=429, blocked_at="search", searches=1, searches_ok=0, details=0, details_ok=0),
        line(36 + 448),
    ]
    s = summarise(rounds)
    assert s["rounds"] == 8 and s["ran"] == 7 and s["skipped"] == {"cooldown": 1}
    assert s["requests"] == 8 * 4 + 5 + 1 + 1 and s["refused"] == 3
    assert s["refused_at"] == {"search": 2, "job page": 1}
    assert s["recover_median"] == 24 and s["recover_max"] == 36   # 12->36, 448->484 (36), 460->484 (24)
    assert s["gaps"] == 1 and s["gap_longest"] == 400
    assert s["written"] == 21 and s["newest_median"] == 6


def test_the_summary_counts_card_saves_and_the_cards_of_each_search(tmp_path):
    rounds = [
        line(0, card_only=3, by_search={"pk": 40, "abroad": 60}),
        line(20, card_only=1, by_search={"pk": 20}),
        line(40),                                 # a round written before these counts existed
    ]
    s = summarise(rounds)
    assert s["card_only"] == 4 and s["by_search"] == {"pk": (2, 60), "abroad": (1, 60)}
    path = tmp_path / "rounds.jsonl"
    path.write_text("\n".join(json.dumps(r) for r in rounds), encoding="utf-8")
    out = io.StringIO()
    report(tmp_path, hours=None, out=out)
    text = out.getvalue()
    assert "4 passed on without their page" in text
    assert "search pk: answered 2 times, 30 job cards a time" in text
    assert "search abroad: answered 1 times, 60 job cards a time" in text


def test_report_prints_counts_and_the_saved_jobs(tmp_path, no_real_http):
    at = datetime.now(timezone.utc) - timedelta(minutes=30)
    source = FakeHome([job("1", base=at), job("2", "Kotlin Developer", base=at)])
    run_round(pilot=True, data=tmp_path, sources={source.id: source}, now=at, pipeline=Pipeline())
    out = io.StringIO()
    assert report(tmp_path, hours=None, out=out) == 0
    text = out.getvalue()
    assert "Requests: 5, refused: 0 (0.0%; target under 20%: met)" in text
    assert "Saved in the pilot: 2 jobs" in text and "Kotlin Developer" in text

    empty = io.StringIO()
    assert report(tmp_path / "nothing", hours=None, out=empty) == 0 and "No rounds yet" in empty.getvalue()
    old = io.StringIO()
    report(tmp_path, hours=0.1, out=old)
    assert "No rounds yet" in old.getvalue()      # the round is outside the last 6 minutes


def test_a_cut_off_line_in_the_round_log_is_skipped(tmp_path):
    path = tmp_path / "rounds.jsonl"
    path.write_text(json.dumps(line(0)) + "\n{\"at\": \"2026-12-14T1", encoding="utf-8")
    assert len(read_rounds(path)) == 1


# ---- the local store --------------------------------------------------------


def test_local_store_round_trips_times_usage_and_seen_keys(tmp_path):
    path = tmp_path / "store.json"
    store = LocalStore(path)
    store.ensure_sources({"a": 10})
    store.update_source("a", {"last_ok_at": NOW, "cooldown_until": None})
    store.mark_seen(["linkedin:1", "fp:abc"])
    store.insert_jobs([{"source": "linkedin", "source_id": "1", "fingerprint": "abc", "title": "T",
                        "posted_at": NOW, "tags": ["remote"]}])
    store.add_usage(NOW.date(), "llm:gemini", 2)
    store.set_setting("home_worker", {"seen_at": "x"})
    store.save()

    back = LocalStore(path)
    assert back.sources["a"]["last_ok_at"] == NOW and back.seen == {"linkedin:1", "fp:abc"}
    assert back.jobs[0]["posted_at"] == NOW and back.jobs[0]["tags"] == ["remote"]
    assert back.usage([NOW.date()], "llm:") == {(NOW.date().isoformat(), "llm:gemini"): 2.0}
    assert back.settings()["home_worker"] == {"seen_at": "x"}
    assert back.filter_unseen(["linkedin:1", "linkedin:2"]) == {"linkedin:2"}


def test_a_damaged_local_store_is_set_aside_not_lost(tmp_path):
    path = tmp_path / "store.json"
    path.write_text("{broken", encoding="utf-8")
    store = LocalStore(path)
    assert store.jobs == [] and not path.exists()
    assert (tmp_path / "store.json.bad").read_text(encoding="utf-8") == "{broken"


# ---- the run-loop hooks the worker relies on --------------------------------


def test_a_source_can_set_its_own_cooldown_limits():
    response = httpx.Response(429)
    source = FakeHome([])
    assert _cooldown_until(NOW, {}, response, source) == NOW + timedelta(minutes=12)
    cooling = {"cooldown_until": NOW, "fail_streak": 3}
    assert _cooldown_until(NOW, cooling, response, source) == NOW + timedelta(minutes=96)
    assert _cooldown_until(NOW, {**cooling, "fail_streak": 9}, response, source) == NOW + timedelta(minutes=180)
    assert _cooldown_until(NOW, {}, response) == NOW + timedelta(minutes=30)            # the default
    assert _cooldown_until(NOW, {**cooling, "fail_streak": 9}, response) == NOW + timedelta(hours=6)


def test_a_gated_source_runs_only_when_its_setting_is_on_and_it_says_ready():
    class Fallback(Source):
        id = "fallback"
        default_interval_minutes = 30
        requires_setting = "fallback_on"
        is_ready = True

        def fetch(self, ctx):
            return [job("9")]

        def ready(self, settings, now):
            return self.is_ready

    source = Fallback()

    def due(store):
        with httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200))) as client:
            return run_collector(store, {"fallback": source}, "manual", now=NOW, client=client)["totals"]["sources"]

    assert due(MemoryStore({"fallback_on": False})) == 0
    source.is_ready = False
    assert due(MemoryStore({"fallback_on": True})) == 0
    source.is_ready = True
    assert due(MemoryStore({"fallback_on": True})) == 1
