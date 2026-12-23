"""Company boards: the "ats" source.

It reads the public job boards of companies on eight board systems, through the
clients in collector/sources/boards/. The board list lives in the ats_boards table
(ctx.state["store"]) and can hold tens of thousands of boards, so:

- **Each board has its own next poll time**, set by what it has shown so far
  (next_poll_minutes): a board that gave a saved job is read every few minutes, a
  board with fitting titles every few hours, a board with none once a day. A system
  that lists only its recent postings is read at least every six hours.
- **A run polls the boards that are due**, oldest first, several at a time. Each board
  system gets a few requests at once and a steady pace, never a burst.
- **A system that answers "too many requests" is left alone** for the rest of the run,
  and its waiting boards are tried again half an hour later.
- **A board that is gone** (404 or 410) three polls in a row, hours apart, is switched
  off. Any other failure only makes the board wait longer: it is never switched off
  for it. When most of one system's boards fail in the same run, that is the system
  having a bad moment (or changing its API), not the boards: no board is blamed.
- **Only fitting, fresh jobs leave this source**: jobs older than 48 hours and jobs
  whose title fails the title rule are dropped here, board by board, so a run never
  holds a hundred thousand postings in memory and the seen table stays small.

Logs hold counts and system names only.
"""

from __future__ import annotations

import copy
import logging
import queue
import random
import threading
import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Callable

from collector.log import describe_error
from collector.sources.base import FetchContext, RawJob, Source, SourceTimeout
from collector.sources.boards import all_clients
from collector.text import parse_time

log = logging.getLogger("collector.ats")

BOARDS_PER_RUN = 600          # the most boards one run takes on; time usually ends it earlier
PER_SYSTEM = 3                # requests at once to one board system (a client may set its own)
SYSTEM_GAP_SECONDS = 0.25     # at least this long between two request starts to one system
GONE_LIMIT = 3                # "gone" answers in a row before a board is switched off
FRESH = timedelta(hours=48)
MIN_SECONDS_LEFT = 8.0
OUTAGE_SHARE = 0.8            # this share of a system's polls failing in one run is an outage,
OUTAGE_MIN = 5                # when at least this many were tried
GONE_STATUSES = frozenset({404, 410})

# Minutes until a board's next poll, by what it has shown.
POLL_HOT = 15                 # gave a saved job in the last HOT_DAYS
POLL_ACTIVE = 45              # gave a saved job, or posted a fitting job, lately
POLL_QUIET = 6 * 60           # has fitting titles open, none of them new
POLL_UNFIT = 24 * 60          # has jobs, none with a fitting title
POLL_EMPTY = 48 * 60          # no jobs at all
POLL_RECENT_ONLY = 24 * 60    # the longest wait for a system that lists only recent postings (its
                              # window is 48 hours, so a daily poll misses nothing)
HOT_DAYS = 3
MATCH_DAYS = 30
FRESH_DAYS = 7
THROTTLED_WAIT = 30           # a system said "too many requests": its boards wait this long
OUTAGE_WAIT = 60
ERROR_WAIT = 30               # doubled for each failure in a row,
ERROR_WAIT_MAX = 24 * 60      # up to a day
GONE_WAITS = (60, 6 * 60, 24 * 60)   # a gone board is asked again after 1, 6 and 24 hours
MAX_BOARD_BYTES = 40_000_000           # one answer of a board; a bigger one is dropped (one board sent 90 MB)
STUCK_GRACE_SECONDS = 5.0            # past the source's deadline, before an unended poll is given up
STUCK_WAIT = 24 * 60                 # minutes a board waits after a poll that never ended
STUCK_ERROR = "Stuck: the poll did not end within the run"


def _when(value: Any) -> datetime | None:
    return value if isinstance(value, datetime) else parse_time(value) if value else None


def next_poll_minutes(*, jobs_open: int, relevant_open: int, last_fresh_at: datetime | None,
                      last_match_at: datetime | None, now: datetime) -> int:
    """How long a board that just answered waits for its next poll."""
    def within(moment: datetime | None, days: int) -> bool:
        return moment is not None and now - moment <= timedelta(days=days)

    if within(last_match_at, HOT_DAYS):
        return POLL_HOT
    if within(last_match_at, MATCH_DAYS) or within(last_fresh_at, FRESH_DAYS):
        return POLL_ACTIVE
    if relevant_open > 0:
        return POLL_QUIET
    return POLL_UNFIT if jobs_open > 0 else POLL_EMPTY


def failure_wait_minutes(streak: int) -> int:
    """The wait after a failure that is not "gone": 30 minutes, doubling, up to a day."""
    return min(ERROR_WAIT * 2 ** max(0, min(streak, 8) - 1), ERROR_WAIT_MAX)


class _Pace:
    """How one board system is asked: a few requests at once, started a short gap apart."""

    def __init__(self, at_once: int, gap: float) -> None:
        self.at_once = max(1, at_once)
        self.gap = gap
        self.lock = threading.Lock()
        self.next_start = 0.0
        self.stopped = threading.Event()   # set when the system says "too many requests"

    def wait_turn(self) -> None:
        with self.lock:
            now = time.monotonic()
            start = max(now, self.next_start)
            self.next_start = start + self.gap
        if start > now:
            time.sleep(start - now)


@dataclass
class _Result:
    board: dict[str, Any]
    outcome: str                       # ok | gone | error | throttled | waiting | late | stuck
    jobs: list[RawJob] = field(default_factory=list)   # fresh and fitting
    jobs_open: int = 0
    relevant_open: int = 0
    requests: int = 0
    error: str | None = None           # error class and status, never text from the board


class CompanyBoards(Source):
    id = "ats"
    default_interval_minutes = 5
    gives_post_time = True
    timeout_seconds = 150.0
    details_budget_seconds = 90.0

    def __init__(self) -> None:
        self.clients = all_clients()
        # The title rule, set by collector.main. None keeps every title (tests, tools).
        self.relevant: Callable[[RawJob], bool] | None = None
        self.jitter: Callable[[], float] = lambda: random.uniform(0.9, 1.1)
        self.boards_per_run = BOARDS_PER_RUN
        self.per_system = PER_SYSTEM
        self.system_gap = SYSTEM_GAP_SECONDS
        self.stuck_grace = STUCK_GRACE_SECONDS
        self.last_counts: Counter[str] = Counter()   # the last run's counts, for tools and tests

    # ---- one board ----

    def _poll(self, ctx: FetchContext, board: dict[str, Any], pace: _Pace) -> _Result:
        try:
            return self._poll_board(ctx, board, pace)
        except Exception as exc:  # e.g. the title rule failing on an odd posting
            return _Result(board, "error", error=describe_error(exc))

    def _poll_board(self, ctx: FetchContext, board: dict[str, Any], pace: _Pace) -> _Result:
        client = self.clients[board["ats"]]
        if pace.stopped.is_set():
            return _Result(board, "waiting")
        if ctx.remaining() < MIN_SECONDS_LEFT:
            return _Result(board, "late")
        pace.wait_turn()
        if ctx.remaining() < MIN_SECONDS_LEFT:        # a slow system's turn can come late
            return _Result(board, "late")
        # Its own counters: several boards are read at once, and one system's
        # "too many requests" must not look like the whole source's.
        own = copy.copy(ctx)
        own.requests, own.throttle = 0, None
        own.max_response_bytes = MAX_BOARD_BYTES
        try:
            found = client.list_jobs(own, board["slug"], board.get("company"))
        except SourceTimeout:
            return _Result(board, "late", requests=own.requests)
        except Exception as exc:  # one bad board never stops the others
            error = describe_error(exc)
            status = getattr(getattr(exc, "response", None), "status_code", None)
            if own.throttle is not None:
                pace.stopped.set()
                return _Result(board, "throttled", requests=own.requests, error=error)
            outcome = "gone" if status in GONE_STATUSES else "error"
            return _Result(board, outcome, requests=own.requests, error=error)
        relevant = [job for job in found if self.relevant(job)] if self.relevant else list(found)
        cutoff = ctx.now - FRESH
        fresh = [job for job in relevant if job.posted_at is None or job.posted_at >= cutoff]
        return _Result(board, "ok", jobs=fresh, jobs_open=len(found), relevant_open=len(relevant),
                       requests=own.requests)

    # ---- what a poll's result does to the board's row ----

    def _after(self, minutes: float, now: datetime) -> datetime:
        return now + timedelta(minutes=minutes * self.jitter())

    def _update(self, result: _Result, now: datetime, outage: bool) -> dict[str, Any] | None:
        board = result.board
        key = {"ats": board["ats"], "slug": board["slug"]}
        if result.outcome == "late":
            return None                               # still due: first in line next run
        if result.outcome in ("waiting", "throttled"):
            return {**key, "next_poll_at": self._after(THROTTLED_WAIT, now)}
        if result.outcome == "ok":
            fresh_at = now if result.jobs else _when(board.get("last_fresh_at"))
            minutes = next_poll_minutes(
                jobs_open=result.jobs_open, relevant_open=result.relevant_open, last_fresh_at=fresh_at,
                last_match_at=_when(board.get("last_match_at")), now=now)
            if self.clients[board["ats"]].lists_recent_only:
                minutes = min(minutes, POLL_RECENT_ONLY)   # "nothing new" is not "nothing there"
            row = {**key, "last_polled_at": now, "next_poll_at": self._after(minutes, now), "fail_streak": 0,
                   "jobs_open": result.jobs_open, "relevant_open": result.relevant_open, "last_error": None}
            if result.jobs:
                row["last_fresh_at"] = now
            return row
        if result.outcome == "stuck":
            # Its poll never ended (an answer without end, a posting that takes minutes to
            # read). Polled first again next run, it would stop every run: it waits a day.
            return {**key, "last_polled_at": now, "next_poll_at": self._after(STUCK_WAIT, now),
                    "fail_streak": int(board.get("fail_streak") or 0) + 1, "last_error": STUCK_ERROR}
        if outage:   # the system's trouble, not this board's
            return {**key, "last_polled_at": now, "next_poll_at": self._after(OUTAGE_WAIT, now),
                    "last_error": result.error}
        streak = int(board.get("fail_streak") or 0) + 1
        row = {**key, "last_polled_at": now, "fail_streak": streak, "last_error": result.error}
        if result.outcome == "gone":
            row["enabled"] = streak < GONE_LIMIT
            row["next_poll_at"] = self._after(GONE_WAITS[min(streak, len(GONE_WAITS)) - 1], now)
        else:
            row["next_poll_at"] = self._after(failure_wait_minutes(streak), now)
        return row

    # ---- the run ----

    def fetch(self, ctx: FetchContext) -> list[RawJob]:
        store = ctx.state["store"]
        boards = self._due(store, ctx.now)
        paces = {ats: self._pace(ats) for ats in {b["ats"] for b in boards}}
        results: list[_Result] = []
        try:
            results = self._poll_all(ctx, boards, paces)
        finally:
            jobs = self._record(store, ctx, results, len(boards))
        return jobs

    def _due(self, store, now: datetime) -> list[dict[str, Any]]:
        """The boards this run takes on, the longest overdue first. A system with its own
        limit (max_per_run) is asked for separately, so the boards it cannot get to never
        fill the places of the other systems."""
        limits = {ats: int(client.max_per_run) for ats, client in sorted(self.clients.items())
                  if getattr(client, "max_per_run", None)}
        boards: list[dict[str, Any]] = []
        for ats, limit in limits.items():
            boards += store.boards_due(min(limit, self.boards_per_run), now, only=[ats])
        room = self.boards_per_run - len(boards)
        if room > 0:
            boards += store.boards_due(room, now, skip=sorted(limits))
        return [b for b in boards if b["ats"] in self.clients]

    def _pace(self, ats: str) -> _Pace:
        client = self.clients[ats]
        gap = getattr(client, "gap_seconds", None)
        return _Pace(getattr(client, "at_once", None) or self.per_system, self.system_gap if gap is None else gap)

    def _poll_all(self, ctx: FetchContext, boards: list[dict[str, Any]], paces: dict[str, _Pace]) -> list[_Result]:
        """Poll the boards, each system on its own few threads, and wait no longer than the
        source's own time.

        A system has its own threads so that a slow one (one request at a time, seconds
        apart) never keeps the others waiting. One board must never hold up a run: a poll
        that has not ended a few seconds after the deadline is given up and its board is
        "stuck". The threads are daemon threads: one that is still busy cannot keep the
        collector from ending."""
        if not boards:
            return []
        results: list[_Result | None] = [None] * len(boards)
        started: set[int] = set()
        queues: dict[str, queue.SimpleQueue[int]] = {}
        for i, board in enumerate(boards):               # each system keeps the order it was given
            queues.setdefault(board["ats"], queue.SimpleQueue()).put(i)
        lock = threading.Lock()
        all_done = threading.Event()
        over = threading.Event()
        left = [len(boards)]

        def work(todo: "queue.SimpleQueue[int]", pace: _Pace) -> None:
            while not over.is_set():
                try:
                    i = todo.get_nowait()
                except queue.Empty:
                    return
                with lock:
                    started.add(i)
                result = self._poll(ctx, boards[i], pace)
                with lock:
                    results[i] = result
                    left[0] -= 1
                    if left[0] == 0:
                        all_done.set()

        for ats, todo in queues.items():
            for n in range(min(paces[ats].at_once, todo.qsize())):
                threading.Thread(target=work, args=(todo, paces[ats]), name=f"board_{ats}_{n}", daemon=True).start()
        all_done.wait(timeout=max(0.0, ctx.remaining()) + self.stuck_grace)
        over.set()
        with lock:
            return [results[i] or _Result(board, "stuck" if i in started else "late")
                    for i, board in enumerate(boards)]

    def _record(self, store, ctx: FetchContext, results: list[_Result], due: int) -> list[RawJob]:
        tried: Counter[str] = Counter()
        failed: Counter[str] = Counter()
        for r in results:
            if r.outcome in ("ok", "gone", "error"):
                tried[r.board["ats"]] += 1
                failed[r.board["ats"]] += r.outcome != "ok"
        outages = {ats for ats, n in tried.items() if n >= OUTAGE_MIN and failed[ats] / n >= OUTAGE_SHARE}
        updates, jobs = [], []
        counts: Counter[str] = Counter(due=due)
        for r in results:
            ctx.requests += r.requests
            counts[r.outcome] += 1
            counts["listed"] += r.jobs_open
            counts["fitting"] += r.relevant_open
            jobs.extend(r.jobs)
            row = self._update(r, ctx.now, r.board["ats"] in outages)
            if row is not None:
                updates.append(row)
                counts["switched_off"] += row.get("enabled") is False
        if updates:
            store.update_boards(updates)
        counts["kept"] = len(jobs)
        self.last_counts = counts
        log.info("ats: due=%d ok=%d gone=%d error=%d throttled=%d waiting=%d late=%d stuck=%d switched_off=%d "
                 "listed=%d fitting=%d kept=%d", *(counts[k] for k in (
                     "due", "ok", "gone", "error", "throttled", "waiting", "late", "stuck", "switched_off",
                     "listed", "fitting", "kept")))
        if counts["stuck"]:
            log.warning("ats: %d board poll(s) did not end in time: given up, their boards wait a day", counts["stuck"])
        for ats in sorted(outages):
            log.warning("ats: system=%s failed %d of %d polls in this run: treated as an outage, no board blamed",
                        ats, failed[ats], tried[ats])
        for ats in sorted({r.board["ats"] for r in results if r.outcome == "throttled"}):
            log.warning("ats: system=%s answered too many requests: its boards wait %d minutes", ats, THROTTLED_WAIT)
        return jobs

    def fetch_details(self, ctx: FetchContext, job: RawJob) -> RawJob:
        return self.clients[job.extra["ats"]].job_details(ctx, job)

    def board_links(self, text: str) -> set[tuple[str, str]]:
        """(ats, slug) for every board linked in text: feeds the auto-grow step."""
        found: set[tuple[str, str]] = set()
        for ats, client in self.clients.items():
            found.update((ats, slug) for slug in client.board_slugs_in(text or ""))
        return found


SOURCES = [CompanyBoards]


def auto_grow(store, boards: CompanyBoards, jobs: list[RawJob], now: datetime | None = None) -> int:
    """Add the company boards that matched jobs link to. Returns how many were added."""
    candidates: set[tuple[str, str]] = set()
    for job in jobs:
        for text in (job.url, job.apply_url or "", job.description):
            candidates |= boards.board_links(text)
    if not candidates:
        return 0
    known = {(ats, slug.lower()) for ats, slug in store.board_slugs()}
    new_rows, added = [], set()
    for ats, slug in sorted(candidates):
        if (ats, slug.lower()) in known or (ats, slug.lower()) in added:
            continue
        added.add((ats, slug.lower()))
        new_rows.append({"ats": ats, "slug": slug, "company": None, "added_by": "auto"})
    store.add_boards(new_rows)
    return len(new_rows)


def mark_matched(store, jobs: list[RawJob], now: datetime) -> int:
    """Note on each board that one of its jobs was just saved, and read it again soon:
    a company that posted one fitting job often posts the next one within days."""
    keys = sorted({(job.extra["ats"], job.extra["slug"]) for job in jobs
                   if job.source == "ats" and job.extra.get("ats") and job.extra.get("slug")})
    if keys:
        store.update_boards([{"ats": ats, "slug": slug, "last_match_at": now,
                              "next_poll_at": now + timedelta(minutes=POLL_HOT)} for ats, slug in keys])
    return len(keys)
