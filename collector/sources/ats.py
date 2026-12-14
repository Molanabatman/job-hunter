"""Company boards (Greenhouse, Lever, Ashby): the "ats" source.

Each run polls the enabled boards that have waited longest, up to
BOARDS_PER_RUN, using the clients in collector/sources/boards/. Jobs older than
48 hours are dropped right here, board by board, so a run does not hold
thousands of old postings in memory. A board that fails FAIL_LIMIT times in a
row (for example an EU-hosted board, which 404s on the main API) is disabled.

The board list lives in the ats_boards table (ctx.state["store"]).
"""

from __future__ import annotations

from datetime import datetime, timedelta

from collector.log import describe_error
from collector.sources.base import FetchContext, RawJob, Source, SourceTimeout
from collector.sources.boards import all_clients

BOARDS_PER_RUN = 60
FAIL_LIMIT = 3
FRESH = timedelta(hours=48)
MIN_SECONDS_LEFT = 8.0


class CompanyBoards(Source):
    id = "ats"
    default_interval_minutes = 5
    gives_post_time = True
    timeout_seconds = 150.0

    def __init__(self) -> None:
        self.clients = all_clients()

    def fetch(self, ctx: FetchContext) -> list[RawJob]:
        store = ctx.state["store"]
        boards = store.boards_due(BOARDS_PER_RUN)
        jobs: list[RawJob] = []
        updates: list[dict] = []
        polled = failed = 0
        try:
            for board in boards:
                if ctx.remaining() < MIN_SECONDS_LEFT:
                    break
                client = self.clients.get(board["ats"])
                if client is None:
                    continue
                key = {"ats": board["ats"], "slug": board["slug"], "last_polled_at": ctx.now}
                try:
                    found = client.list_jobs(ctx, board["slug"], board.get("company"))
                except SourceTimeout:
                    break
                except Exception as exc:  # one bad board never stops the others
                    failed += 1
                    streak = int(board.get("fail_streak") or 0) + 1
                    updates.append({**key, "fail_streak": streak, "enabled": streak < FAIL_LIMIT})
                    ctx.state.setdefault("board_errors", []).append(describe_error(exc))
                    continue
                polled += 1
                updates.append({**key, "fail_streak": 0})
                cutoff = ctx.now - FRESH
                jobs.extend(j for j in found if j.posted_at is None or j.posted_at >= cutoff)
        finally:
            if updates:
                store.update_boards(updates)
            ctx.state["boards_polled"] = polled
            ctx.state["boards_failed"] = failed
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
