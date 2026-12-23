"""The company boards source: which boards a run polls, what each answer does to the
board's next poll time, failures, a throttling system, outages, and the title rule.
All boards and jobs are made up; no network."""

from __future__ import annotations

import threading
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from collector.pipeline.store import MemoryStore
from collector.sources import ats
from collector.sources.ats import (
    CompanyBoards, failure_wait_minutes, mark_matched, next_poll_minutes,
)
from collector.sources.base import BoardClient, FetchContext, RawJob, SourceTimeout

NOW = datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc)


def job(system: str, slug: str, n: int, title="Backend Engineer", hours_old: float | None = 2.0) -> RawJob:
    return RawJob(
        source="ats", source_id=f"{system}:{slug}:{n}", url=f"https://example.com/{slug}/{n}", title=title,
        company=slug, location="Remote", description="",
        posted_at=None if hours_old is None else NOW - timedelta(hours=hours_old),
        extra={"ats": system, "slug": slug, "job_id": str(n)},
    )


def http_error(status: int) -> httpx.HTTPStatusError:
    request = httpx.Request("GET", "https://example.com/board")
    return httpx.HTTPStatusError(str(status), request=request, response=httpx.Response(status, request=request))


class Fake(BoardClient):
    """A board system whose boards answer from a table: a list of jobs, or an error to raise."""

    def __init__(self, system: str, answers: dict | None = None, default=()):
        self.ats = system
        self.answers = answers or {}
        self.default = default
        self.calls: list[str] = []
        self.lock = threading.Lock()

    def list_jobs(self, ctx, slug, company):
        with self.lock:
            self.calls.append(slug)
        ctx.requests += 1
        answer = self.answers.get(slug, self.default)
        if isinstance(answer, Exception):
            if isinstance(answer, httpx.HTTPStatusError) and answer.response.status_code == 429:
                ctx.throttle = answer          # as FetchContext.get does
            raise answer
        return list(answer)

    def board_slugs_in(self, text):
        return set()


def source(*clients: Fake) -> CompanyBoards:
    src = CompanyBoards()
    src.clients = {c.ats: c for c in clients}
    src.jitter = lambda: 1.0
    src.system_gap = 0.0
    return src


def boards(store: MemoryStore, system: str, *slugs: str, **fields) -> None:
    store.add_boards([{"ats": system, "slug": s, "company": None, "added_by": "list", **fields} for s in slugs])


def fetch(src: CompanyBoards, store: MemoryStore, now: datetime = NOW, seconds: float = 60.0):
    ctx = FetchContext(httpx.Client(), now, now - timedelta(hours=1), None, seconds, state={"store": store})
    return src.fetch(ctx), ctx


def minutes_until_next(store: MemoryStore, system: str, slug: str, now: datetime = NOW) -> float:
    return (store.boards[(system, slug)]["next_poll_at"] - now).total_seconds() / 60


# ---- the schedule ------------------------------------------------------------


def days(n: float) -> datetime:
    return NOW - timedelta(days=n)


@pytest.mark.parametrize("state, minutes", [
    (dict(jobs_open=40, relevant_open=3, last_fresh_at=days(1), last_match_at=days(2)), ats.POLL_HOT),
    (dict(jobs_open=40, relevant_open=3, last_fresh_at=None, last_match_at=days(20)), ats.POLL_ACTIVE),
    (dict(jobs_open=40, relevant_open=3, last_fresh_at=days(6), last_match_at=None), ats.POLL_ACTIVE),
    (dict(jobs_open=40, relevant_open=3, last_fresh_at=days(8), last_match_at=days(31)), ats.POLL_QUIET),
    (dict(jobs_open=40, relevant_open=0, last_fresh_at=None, last_match_at=None), ats.POLL_UNFIT),
    (dict(jobs_open=0, relevant_open=0, last_fresh_at=None, last_match_at=None), ats.POLL_EMPTY),
])
def test_a_board_is_read_as_often_as_it_has_earned(state, minutes):
    assert next_poll_minutes(now=NOW, **state) == minutes


def test_failures_wait_longer_each_time_up_to_a_day():
    assert [failure_wait_minutes(n) for n in (1, 2, 3, 4)] == [30, 60, 120, 240]
    assert failure_wait_minutes(7) == failure_wait_minutes(50) == 24 * 60


# ---- a normal run ------------------------------------------------------------


def test_only_due_boards_are_polled_the_longest_overdue_first():
    store = MemoryStore()
    boards(store, "alpha", "late", next_poll_at=NOW - timedelta(hours=5))
    boards(store, "alpha", "just", next_poll_at=NOW - timedelta(minutes=1))
    boards(store, "alpha", "new")                                # never polled: due at once
    boards(store, "alpha", "later", next_poll_at=NOW + timedelta(minutes=10))
    boards(store, "alpha", "off", enabled=False)
    client = Fake("alpha")
    src = source(client)
    src.per_system = 1                                            # one at a time, to see the order
    fetch(src, store)
    assert client.calls == ["new", "late", "just"]


def test_a_run_takes_no_more_boards_than_its_limit():
    store = MemoryStore()
    boards(store, "alpha", *(f"b{i}" for i in range(10)))
    client = Fake("alpha")
    src = source(client)
    src.boards_per_run = 4
    fetch(src, store)
    assert len(client.calls) == 4


def test_only_fresh_jobs_with_a_fitting_title_leave_the_source():
    store = MemoryStore()
    boards(store, "alpha", "acme")
    client = Fake("alpha", {"acme": [
        job("alpha", "acme", 1),                                   # kept
        job("alpha", "acme", 2, hours_old=300),                    # fitting title, too old
        job("alpha", "acme", 3, title="Head Chef"),                # fresh, title does not fit
        job("alpha", "acme", 4, title="Head Chef", hours_old=300),
        job("alpha", "acme", 5, hours_old=None),                   # no post time: kept
    ]})
    src = source(client)
    src.relevant = lambda j: "Engineer" in j.title
    jobs, ctx = fetch(src, store)
    assert sorted(j.source_id for j in jobs) == ["alpha:acme:1", "alpha:acme:5"]
    board = store.boards[("alpha", "acme")]
    assert (board["jobs_open"], board["relevant_open"]) == (5, 3)
    assert board["last_polled_at"] == NOW and board["last_fresh_at"] == NOW and board["fail_streak"] == 0
    assert minutes_until_next(store, "alpha", "acme") == ats.POLL_ACTIVE
    assert ctx.requests == 1


def test_the_next_poll_follows_what_the_board_showed():
    store = MemoryStore()
    boards(store, "alpha", "hot", last_match_at=NOW - timedelta(days=1))
    boards(store, "alpha", "quiet", "unfit", "empty")
    client = Fake("alpha", {
        "hot": [job("alpha", "hot", 1, hours_old=300)],
        "quiet": [job("alpha", "quiet", 1, hours_old=300)],
        "unfit": [job("alpha", "unfit", 1, title="Head Chef")],
        "empty": [],
    })
    src = source(client)
    src.relevant = lambda j: "Engineer" in j.title
    jobs, _ = fetch(src, store)
    assert jobs == []
    assert {slug: minutes_until_next(store, "alpha", slug) for slug in ("hot", "quiet", "unfit", "empty")} == {
        "hot": ats.POLL_HOT, "quiet": ats.POLL_QUIET, "unfit": ats.POLL_UNFIT, "empty": ats.POLL_EMPTY}
    assert "last_fresh_at" not in store.boards[("alpha", "quiet")]


def test_the_wait_is_spread_a_little_so_boards_do_not_all_come_due_together():
    store = MemoryStore()
    boards(store, "alpha", "acme")
    src = source(Fake("alpha"))
    src.jitter = lambda: 1.1
    fetch(src, store)
    assert minutes_until_next(store, "alpha", "acme") == pytest.approx(ats.POLL_EMPTY * 1.1)


def test_a_saved_job_marks_its_board_for_a_quick_return():
    store = MemoryStore()
    boards(store, "alpha", "acme", "other", next_poll_at=NOW + timedelta(hours=20))
    saved = [job("alpha", "acme", 1), job("alpha", "acme", 2),
             RawJob(source="hn", source_id="1", url="https://example.com/1", title=None, company=None,
                    location=None, description="", posted_at=NOW)]
    assert mark_matched(store, saved, NOW) == 1
    board = store.boards[("alpha", "acme")]
    assert board["last_match_at"] == NOW and minutes_until_next(store, "alpha", "acme") == ats.POLL_HOT
    assert "last_match_at" not in store.boards[("alpha", "other")]


# ---- failures ----------------------------------------------------------------


def test_a_gone_board_is_asked_again_hours_apart_and_then_switched_off():
    store = MemoryStore()
    boards(store, "alpha", "gone")
    boards(store, "alpha", *(f"fine{i}" for i in range(6)))       # so one failure is not an outage
    src = source(Fake("alpha", {"gone": http_error(404)}))
    now = NOW
    waits = []
    for streak in (1, 2, 3):
        fetch(src, store, now)
        board = store.boards[("alpha", "gone")]
        assert board["fail_streak"] == streak and board["last_error"] == "HTTPStatusError status=404"
        waits.append(round(minutes_until_next(store, "alpha", "gone", now)))
        now = board["next_poll_at"] + timedelta(minutes=1)
        for i in range(6):                                         # the others are due again too
            store.boards[("alpha", f"fine{i}")]["next_poll_at"] = now
    assert waits == [60, 360, 1440]
    assert store.boards[("alpha", "gone")]["enabled"] is False
    assert all(store.boards[("alpha", f"fine{i}")]["enabled"] for i in range(6))


def test_a_gone_board_is_not_polled_again_before_its_wait_is_over():
    store = MemoryStore()
    boards(store, "alpha", "gone")
    boards(store, "alpha", *(f"fine{i}" for i in range(6)))
    client = Fake("alpha", {"gone": http_error(410)})
    src = source(client)
    fetch(src, store)
    fetch(src, store, NOW + timedelta(minutes=5))
    assert client.calls.count("gone") == 1


def test_other_failures_never_switch_a_board_off():
    store = MemoryStore()
    boards(store, "alpha", "odd")
    boards(store, "alpha", *(f"fine{i}" for i in range(6)))
    src = source(Fake("alpha", {"odd": ValueError("unexpected answer")}))
    now = polled = NOW
    for _ in range(12):
        fetch(src, store, now)
        polled = now
        now = store.boards[("alpha", "odd")]["next_poll_at"] + timedelta(minutes=1)
        for i in range(6):
            store.boards[("alpha", f"fine{i}")]["next_poll_at"] = now
    board = store.boards[("alpha", "odd")]
    assert board["fail_streak"] == 12 and board.get("enabled", True) is True
    assert board["last_error"] == "ValueError"                     # the class only, never the text
    assert minutes_until_next(store, "alpha", "odd", polled) == 24 * 60


def test_a_good_answer_clears_the_failures():
    store = MemoryStore()
    boards(store, "alpha", "acme", fail_streak=2, last_error="HTTPStatusError status=503")
    fetch(source(Fake("alpha")), store)
    board = store.boards[("alpha", "acme")]
    assert board["fail_streak"] == 0 and board["last_error"] is None


def test_when_most_of_a_system_fails_no_board_is_blamed():
    store = MemoryStore()
    slugs = [f"b{i}" for i in range(10)]
    boards(store, "alpha", *slugs, fail_streak=2)                 # one more strike would switch them off
    boards(store, "beta", "fine")
    broken = Fake("alpha", default=http_error(404))
    src = source(broken, Fake("beta"))
    fetch(src, store)
    for slug in slugs:
        board = store.boards[("alpha", slug)]
        assert board["fail_streak"] == 2 and board.get("enabled", True) is True
        assert minutes_until_next(store, "alpha", slug) == ats.OUTAGE_WAIT
    assert store.boards[("beta", "fine")]["fail_streak"] == 0


def test_a_few_failures_among_many_are_the_boards_own():
    store = MemoryStore()
    boards(store, "alpha", "gone1", "gone2", *(f"fine{i}" for i in range(8)))
    src = source(Fake("alpha", {"gone1": http_error(404), "gone2": http_error(404)}))
    fetch(src, store)
    assert store.boards[("alpha", "gone1")]["fail_streak"] == 1


def test_a_system_that_says_too_many_requests_is_left_alone_for_the_run():
    store = MemoryStore()
    boards(store, "alpha", *(f"a{i}" for i in range(20)), fail_streak=1)
    boards(store, "beta", "b1", "b2")
    busy = Fake("alpha", default=http_error(429))
    other = Fake("beta", default=[job("beta", "x", 1)])
    src = source(busy, other)
    src.per_system = 1
    jobs, _ = fetch(src, store)
    assert len(busy.calls) == 1                                    # the first refusal ends it
    assert len(other.calls) == 2 and len(jobs) == 2                # the other system carries on
    for i in range(20):
        board = store.boards[("alpha", f"a{i}")]
        assert board["fail_streak"] == 1 and board.get("enabled", True) is True     # no strike
        assert minutes_until_next(store, "alpha", f"a{i}") == ats.THROTTLED_WAIT
        assert "last_polled_at" not in board
    assert src.last_counts["throttled"] == 1 and src.last_counts["waiting"] == 19


def test_boards_the_run_had_no_time_for_stay_first_in_line():
    store = MemoryStore()
    boards(store, "alpha", "a", "b")
    client = Fake("alpha")
    src = source(client)
    fetch(src, store, seconds=ats.MIN_SECONDS_LEFT - 1)            # the run is already out of time
    assert client.calls == []
    assert all("next_poll_at" not in b for b in store.boards.values())
    assert src.last_counts["late"] == 2


def test_a_board_that_runs_out_of_time_is_not_a_failure():
    store = MemoryStore()
    boards(store, "alpha", "slow")
    fetch(source(Fake("alpha", {"slow": SourceTimeout()})), store)
    assert "fail_streak" not in store.boards[("alpha", "slow")] or store.boards[("alpha", "slow")]["fail_streak"] == 0
    assert "next_poll_at" not in store.boards[("alpha", "slow")]


def test_a_title_rule_that_breaks_costs_one_board_not_the_run():
    store = MemoryStore()
    boards(store, "alpha", "odd", "fine")
    boards(store, "alpha", *(f"ok{i}" for i in range(6)))
    client = Fake("alpha", {"odd": [job("alpha", "odd", 1, title="Boom")]}, default=[job("alpha", "fine", 1)])
    src = source(client)

    def relevant(j):
        if j.title == "Boom":
            raise RuntimeError("rule failed")
        return True

    src.relevant = relevant
    jobs, _ = fetch(src, store)
    assert len(jobs) == 7
    assert store.boards[("alpha", "odd")]["last_error"] == "RuntimeError"


def test_boards_of_a_system_without_a_client_are_ignored():
    store = MemoryStore()
    boards(store, "unknown", "x")
    boards(store, "alpha", "a")
    client = Fake("alpha")
    fetch(source(client), store)
    assert client.calls == ["a"] and "next_poll_at" not in store.boards[("unknown", "x")]


def test_the_log_line_holds_counts_only(caplog):
    store = MemoryStore()
    boards(store, "alpha", "acme-secret-name")
    with caplog.at_level("INFO", logger="collector.ats"):
        fetch(source(Fake("alpha", {"acme-secret-name": [job("alpha", "acme-secret-name", 1)]})), store)
    assert "due=1 ok=1" in caplog.text and "kept=1" in caplog.text
    assert "acme-secret-name" not in caplog.text and "Backend" not in caplog.text


def test_each_system_is_paced_and_never_gets_more_than_its_share_at_once():
    store = MemoryStore()
    boards(store, "alpha", *(f"a{i}" for i in range(12)))
    active = peak = 0
    lock = threading.Lock()
    release = threading.Event()

    class Slow(Fake):
        def list_jobs(self, ctx, slug, company):
            nonlocal active, peak
            with lock:
                active += 1
                peak = max(peak, active)
            release.wait(0.05)
            with lock:
                active -= 1
            return []

    src = source(Slow("alpha"))
    fetch(src, store)
    assert 1 <= peak <= ats.PER_SYSTEM


def test_a_system_that_lists_only_recent_postings_is_never_left_for_days():
    store = MemoryStore()
    boards(store, "alpha", "quiet")
    boards(store, "recent", "quiet", "busy")
    windowed = Fake("recent", {"busy": [job("recent", "busy", 1)]})
    windowed.lists_recent_only = True
    fetch(source(Fake("alpha"), windowed), store)
    assert minutes_until_next(store, "alpha", "quiet") == ats.POLL_EMPTY
    assert minutes_until_next(store, "recent", "quiet") == ats.POLL_RECENT_ONLY
    assert minutes_until_next(store, "recent", "busy") == ats.POLL_ACTIVE      # a shorter wait is kept


def test_a_slow_system_does_not_keep_the_others_waiting():
    """A system asked one board at a time, seconds apart, has its own thread: the other
    systems' boards are all read meanwhile."""
    store = MemoryStore()
    boards(store, "slow", *(f"s{i}" for i in range(4)))
    boards(store, "quick", *(f"q{i}" for i in range(30)))
    slow = Fake("slow", default=[job("slow", "x", 1)])
    slow.at_once, slow.gap_seconds = 1, 0.15
    quick = Fake("quick")
    seen_by_quick: list[int] = []
    original = quick.list_jobs

    def watching(ctx, slug, company):
        seen_by_quick.append(len(slow.calls))
        return original(ctx, slug, company)

    quick.list_jobs = watching
    src = source(slow, quick)
    started = ats.time.monotonic()
    jobs, _ = fetch(src, store)
    took = ats.time.monotonic() - started
    assert len(slow.calls) == 4 and len(quick.calls) == 30 and len(jobs) == 4
    assert took >= 0.4                                   # three gaps of 0.15 s between the slow system's four boards
    assert max(seen_by_quick) < 4                        # the quick system was done before the slow one


def test_a_client_can_set_its_own_pace():
    src = CompanyBoards()
    workable = src._pace("workable")
    assert (workable.at_once, workable.gap) == (1, 1.0) and src.clients["workable"].max_per_run == 30
    greenhouse = src._pace("greenhouse")
    assert (greenhouse.at_once, greenhouse.gap) == (ats.PER_SYSTEM, ats.SYSTEM_GAP_SECONDS)


# ---- a board whose poll never ends -------------------------------------------


class Hanging(Fake):
    """Like Fake, but the board named "poison" never answers until the test lets it go."""

    def __init__(self, system: str, **kw):
        super().__init__(system, **kw)
        self.release = threading.Event()

    def list_jobs(self, ctx, slug, company):
        if slug == "poison":
            with self.lock:
                self.calls.append(slug)
            self.release.wait(10)
            return []
        return super().list_jobs(ctx, slug, company)


def test_a_poll_that_never_ends_is_given_up_and_its_board_waits_a_day(monkeypatch):
    monkeypatch.setattr(ats, "MIN_SECONDS_LEFT", 0.0)
    store = MemoryStore()
    boards(store, "alpha", "poison", next_poll_at=NOW - timedelta(hours=9))      # first in line
    boards(store, "alpha", "one", "two", "three", next_poll_at=NOW - timedelta(hours=1))
    client = Hanging("alpha", default=[job("alpha", "x", 1)])
    src = source(client)
    src.stuck_grace = 0.2
    try:
        started = ats.time.monotonic()
        jobs, _ = fetch(src, store, seconds=1.0)
        assert ats.time.monotonic() - started < 4.0                      # the run was not held up
        assert len(jobs) == 3 and src.last_counts["ok"] == 3 and src.last_counts["stuck"] == 1
        poison = store.boards[("alpha", "poison")]
        assert minutes_until_next(store, "alpha", "poison") == ats.STUCK_WAIT
        assert poison["fail_streak"] == 1 and poison["last_error"] == ats.STUCK_ERROR
        assert poison.get("enabled", True) is not False                  # never switched off for it
        # The next run does not ask the poisoned board first again.
        client.calls.clear()
        fetch(src, store, now=NOW + timedelta(minutes=5), seconds=1.0)
        assert "poison" not in client.calls
    finally:
        client.release.set()


def test_boards_not_started_when_time_runs_out_stay_due(monkeypatch):
    monkeypatch.setattr(ats, "MIN_SECONDS_LEFT", 0.0)
    store = MemoryStore()
    boards(store, "alpha", "poison", next_poll_at=NOW - timedelta(hours=9))
    boards(store, "alpha", "after", next_poll_at=NOW - timedelta(hours=1))
    client = Hanging("alpha", default=[job("alpha", "x", 1)])
    src = source(client)
    src.per_system, src.stuck_grace = 1, 0.1                             # one thread: "after" never starts
    try:
        fetch(src, store, seconds=0.5)
        assert src.last_counts["stuck"] == 1 and src.last_counts["late"] == 1
        assert store.boards[("alpha", "after")]["next_poll_at"] == NOW - timedelta(hours=1)   # untouched
    finally:
        client.release.set()


def test_a_system_with_its_own_limit_never_takes_the_other_systems_places():
    store = MemoryStore()
    boards(store, "tight", *(f"t{i:02d}" for i in range(40)), next_poll_at=NOW - timedelta(days=2))   # a long backlog
    boards(store, "open", *(f"o{i:02d}" for i in range(20)), next_poll_at=NOW - timedelta(minutes=5))
    tight, open_ = Fake("tight"), Fake("open")
    tight.max_per_run = 5
    src = source(tight, open_)
    src.boards_per_run = 12
    fetch(src, store)
    assert len(tight.calls) == 5 and len(open_.calls) == 7        # 5 of its own, the other 7 places stay free
    assert src.last_counts["due"] == 12
    # The boards it could not get to are untouched: still due, the longest overdue first next run.
    untouched = [b for (system, _), b in store.boards.items() if system == "tight" and "last_polled_at" not in b]
    assert len(untouched) == 35 and all(b["next_poll_at"] == NOW - timedelta(days=2) for b in untouched)


def test_the_store_lists_due_boards_of_chosen_systems():
    store = MemoryStore()
    boards(store, "alpha", "a1", "a2")
    boards(store, "beta", "b1")
    names = lambda rows: sorted(b["slug"] for b in rows)
    assert names(store.boards_due(10, NOW)) == ["a1", "a2", "b1"]
    assert names(store.boards_due(10, NOW, only=["beta"])) == ["b1"]
    assert names(store.boards_due(10, NOW, skip=["beta"])) == ["a1", "a2"]
    assert names(store.boards_due(1, NOW, only=["alpha"])) in (["a1"], ["a2"])
    assert names(store.boards_due(10, NOW, skip=[])) == ["a1", "a2", "b1"]
