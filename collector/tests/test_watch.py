"""Health alerts: which troubles are found, when they are reported, and that nothing
private is in the message. ntfy is a fake; no network."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from collector.alerts import AlertError
from collector.pipeline.store import MemoryStore
from collector.watch import (ALERTS_KEY, HealthWatch, Problem, database_problems, due, job_problems, message,
                             source_problems, worker_problems)

NOW = datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc)


def ago(**kw) -> str:
    return (NOW - timedelta(**kw)).isoformat()


def row(**kw) -> dict:
    base = {"enabled": True, "interval_minutes": 30, "last_run_at": ago(minutes=10), "last_ok_at": ago(minutes=10),
            "last_count": 12, "fail_streak": 0, "last_error": None, "last_nonempty_at": ago(minutes=10)}
    base.update(kw)
    return base


class FakeNtfy:
    def __init__(self, fail: bool = False) -> None:
        self.sent: list[dict] = []
        self.fail = fail

    def publish(self, client, title, message, *, click=None, tags=None, priority=3):
        if self.fail:
            raise AlertError("ntfy refused the alert", status_code=429)
        self.sent.append({"title": title, "message": message, "click": click, "priority": priority})


def keys(problems: list[Problem]) -> list[str]:
    return [p.key for p in problems]


# ---- what counts as trouble ----

def test_a_healthy_source_is_no_problem():
    assert source_problems({"indeed": row()}, NOW) == []


def test_a_source_failing_for_hours_is_reported_with_its_error_type():
    rows = {"indeed": row(fail_streak=5, last_ok_at=ago(hours=5), last_error="HTTPStatusError status=403")}
    [p] = source_problems(rows, NOW)
    assert p.key == "failing:indeed" and p.text == "indeed has been failing for 5 hours (HTTPStatusError status=403)."


def test_a_short_or_fresh_failure_is_not_reported():
    assert source_problems({"a": row(fail_streak=2, last_ok_at=ago(hours=5))}, NOW) == []       # two misses
    assert source_problems({"a": row(fail_streak=4, last_ok_at=ago(minutes=90))}, NOW) == []    # under 2 hours


def test_a_source_that_never_worked_is_reported_from_its_first_run():
    rows = {"new": row(fail_streak=3, last_ok_at=None, last_run_at=ago(days=4), last_nonempty_at=None)}
    assert source_problems(rows, NOW)[0].text == "new has been failing for 4 days."


def test_a_disabled_source_is_never_reported():
    assert source_problems({"a": row(enabled=False, fail_streak=9, last_ok_at=ago(days=3))}, NOW) == []


def test_a_source_that_runs_but_finds_nothing_for_a_day_is_reported():
    rows = {"hn": row(last_count=0, last_nonempty_at=ago(hours=30))}
    [p] = source_problems(rows, NOW)
    assert p.key == "silent:hn" and "found nothing for 30 hours" in p.text


def test_finding_nothing_is_normal_for_a_while_and_for_a_source_that_never_found_anything():
    assert source_problems({"a": row(last_count=0, last_nonempty_at=ago(hours=20))}, NOW) == []
    assert source_problems({"a": row(last_count=0, last_nonempty_at=None)}, NOW) == []
    # a slow source (every 3 hours) gets 30 of its own intervals before it counts as silent
    slow = row(interval_minutes=180, last_count=0, last_nonempty_at=ago(hours=60))
    assert source_problems({"a": slow}, NOW) == []
    assert keys(source_problems({"a": {**slow, "last_nonempty_at": ago(hours=100)}}, NOW)) == ["silent:a"]


def test_a_source_that_is_not_being_run_is_not_called_silent():
    # e.g. the paid LinkedIn fallback while the home worker is alive
    assert source_problems({"a": row(last_count=0, last_ok_at=ago(hours=9), last_nonempty_at=ago(days=2))}, NOW) == []
    daily = row(interval_minutes=1440, last_count=0, last_ok_at=ago(hours=20), last_nonempty_at=ago(days=40))
    assert keys(source_problems({"a": daily}, NOW)) == ["silent:a"]


def test_the_home_worker_silent_or_refused():
    assert worker_problems(None, NOW) == [] and worker_problems("x", NOW) == []
    assert worker_problems({"seen_at": ago(minutes=20), "ok_at": ago(minutes=20)}, NOW) == []
    assert keys(worker_problems({"seen_at": ago(hours=7), "ok_at": ago(hours=7)}, NOW)) == ["worker:silent"]
    assert keys(worker_problems({"seen_at": ago(minutes=5), "ok_at": ago(hours=8)}, NOW)) == ["worker:refused"]
    assert worker_problems({"seen_at": ago(minutes=5), "ok_at": None}, NOW) == []
    assert worker_problems({"seen_at": ago(days=4), "ok_at": ago(days=4)}, NOW) == []     # switched off on purpose
    assert worker_problems({"seen_at": "not a time"}, NOW) == []


def test_no_job_saved_for_half_a_day():
    assert job_problems(None, NOW) == [] and job_problems(ago(hours=3), NOW) == []
    assert job_problems(ago(hours=13), NOW)[0].text == "No new job has been saved for 13 hours."
    assert job_problems(NOW - timedelta(days=3), NOW)[0].text == "No new job has been saved for 3 days."


# ---- when a problem is reported ----

def test_a_problem_is_reported_once_then_again_after_three_days_and_forgotten_when_gone():
    a, b = Problem("failing:a", "a"), Problem("silent:b", "b")
    send, record = due([a, b], None, NOW)
    assert send == [a, b] and set(record) == {"failing:a", "silent:b"}
    later = NOW + timedelta(hours=5)
    send, record2 = due([a, b], record, later)
    assert send == [] and record2 == record
    send, record3 = due([a], record, NOW + timedelta(days=3))
    assert send == [a] and set(record3) == {"failing:a"}                 # b went away
    send, _ = due([a, b], record3, NOW + timedelta(days=3, hours=1))
    assert send == [b]                                                   # b is back: reported again
    assert due([a], "damaged", NOW)[0] == [a]


def test_a_long_list_is_cut():
    text = message([Problem(f"failing:s{i}", f"s{i} has been failing for 3 hours.") for i in range(11)])
    assert text.count("\n") == 8 and text.endswith("And 3 more: see the Health page.")


# ---- the whole check ----

def store_with(**sources) -> MemoryStore:
    store = MemoryStore()
    store.sources = {sid: {"id": sid, **r} for sid, r in sources.items()}
    return store


def test_one_message_names_the_new_problems_and_is_not_repeated():
    store = store_with(indeed=row(fail_streak=4, last_ok_at=ago(hours=3), last_error="ReadTimeout"),
                       hn=row(last_count=0, last_nonempty_at=ago(hours=40)), ok=row())
    store.insert_jobs([{"source": "ok", "source_id": "1", "first_seen_at": NOW - timedelta(hours=1)}])
    ntfy = FakeNtfy()
    watch = HealthWatch(store, ntfy, "https://dash.example.com/")
    assert watch.check(NOW) == 2
    [sent] = ntfy.sent
    assert sent["title"] == "Job Hunter needs a look" and sent["click"] == "https://dash.example.com/health"
    assert sent["message"].splitlines() == [
        "hn runs without error but has found nothing for 40 hours. Its feed or page may have changed.",
        "indeed has been failing for 3 hours (ReadTimeout).",
    ]
    assert set(store.settings()[ALERTS_KEY]) == {"failing:indeed", "silent:hn"}
    assert watch.check(NOW + timedelta(minutes=5)) == 0 and len(ntfy.sent) == 1
    store.sources["indeed"].update(fail_streak=0, last_ok_at=(NOW + timedelta(minutes=9)).isoformat())
    assert watch.check(NOW + timedelta(minutes=10)) == 0
    assert set(store.settings()[ALERTS_KEY]) == {"silent:hn"}             # the mended source is forgotten


def test_a_quiet_system_sends_and_writes_nothing():
    store = store_with(ok=row())
    ntfy = FakeNtfy()
    assert HealthWatch(store, ntfy).check(NOW) == 0
    assert ntfy.sent == [] and ALERTS_KEY not in store.settings()


def test_an_alert_that_was_not_sent_is_tried_again():
    store = store_with(indeed=row(fail_streak=4, last_ok_at=ago(hours=3)))
    assert HealthWatch(store, FakeNtfy(fail=True)).check(NOW) == 0
    assert ALERTS_KEY not in store.settings()
    ntfy = FakeNtfy()
    assert HealthWatch(store, ntfy).check(NOW + timedelta(minutes=5)) == 1 and len(ntfy.sent) == 1


def test_no_phone_set_up_or_a_broken_store_never_fails_the_run():
    store = store_with(indeed=row(fail_streak=4, last_ok_at=ago(hours=3)))
    assert HealthWatch(store, None).check(NOW) == 0

    class Broken(MemoryStore):
        def load_sources(self):
            raise RuntimeError("down")

    assert HealthWatch(Broken(), FakeNtfy()).check(NOW) == 0


def test_no_job_for_half_a_day_and_a_silent_worker_are_in_the_message():
    store = store_with(ok=row())
    store.insert_jobs([{"source": "ok", "source_id": "1", "first_seen_at": NOW - timedelta(hours=14)}])
    store.set_setting("home_worker", {"seen_at": ago(hours=8), "ok_at": ago(hours=8)})
    ntfy = FakeNtfy()
    assert HealthWatch(store, ntfy).check(NOW) == 2
    assert ntfy.sent[0]["message"].splitlines() == [
        "The home LinkedIn worker has been silent for 8 hours. Is the laptop on?",
        "No new job has been saved for 14 hours.",
    ]


def test_a_database_near_its_limit_is_reported():
    assert database_problems(None) == [] and database_problems(399) == [] and database_problems(True) == []
    assert database_problems(412)[0].text == "The database is at 412 MB of its 500 MB free limit."


def test_a_missing_size_function_does_not_switch_the_other_checks_off():
    class NoFunction(MemoryStore):
        def database_mb(self):
            raise RuntimeError("function not found")

    store = NoFunction()
    store.sources = {"indeed": {"id": "indeed", **row(fail_streak=4, last_ok_at=ago(hours=3))}}
    ntfy = FakeNtfy()
    assert HealthWatch(store, ntfy).check(NOW) == 1

    class Full(MemoryStore):
        def database_mb(self):
            return 455

    ntfy = FakeNtfy()
    assert HealthWatch(Full(), ntfy).check(NOW) == 1
    assert ntfy.sent[0]["message"] == "The database is at 455 MB of its 500 MB free limit."
