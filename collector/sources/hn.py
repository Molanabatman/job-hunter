"""Hacker News "Ask HN: Who is hiring?" through the Algolia API.

Fetches the top-level comments of the newest hiring thread that are newer than
ctx.since. In the first days of a month the previous thread is read too, since
it can still get posts. Posts are free text: no title.

Interval: 15 minutes in the first week of a month, then the configured one (hourly).
Checked against the live API on 14 Dec 2026: story hits carry objectID, title,
created_at_i; comment hits carry objectID, parent_id, story_id, created_at_i and
comment_text (HTML).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from collector.sources.base import FetchContext, RawJob, Source
from collector.text import html_to_text, parse_time

ALGOLIA = "https://hn.algolia.com/api/v1/search_by_date"
THREAD_PREFIX = "ask hn: who is hiring?"
MAX_PAGES = 5


def pick_threads(stories: dict[str, Any], since: datetime) -> list[int]:
    """IDs of the hiring threads to read: the newest, plus the one before it
    if the newest started inside the time window."""
    threads = sorted(
        (h for h in stories.get("hits", []) if (h.get("title") or "").lower().startswith(THREAD_PREFIX)),
        key=lambda h: h.get("created_at_i") or 0,
        reverse=True,
    )
    if not threads:
        return []
    picked = [int(threads[0]["objectID"])]
    if len(threads) > 1 and (threads[0].get("created_at_i") or 0) > since.timestamp():
        picked.append(int(threads[1]["objectID"]))
    return picked


def company_from_first_line(text: str) -> str | None:
    """HN convention: "Company | Role | Location | ...". Returns the first part."""
    first_line = text.split("\n", 1)[0]
    if "|" not in first_line:
        return None
    company = first_line.split("|", 1)[0].strip(" -–—*:")
    return company if 0 < len(company) <= 80 else None


def parse_comments(payload: dict[str, Any], thread_id: int) -> list[RawJob]:
    jobs: list[RawJob] = []
    for hit in payload.get("hits", []):
        if hit.get("parent_id") != thread_id or not hit.get("comment_text"):
            continue  # a reply, or a deleted post
        text = html_to_text(hit["comment_text"])
        if not text:
            continue
        item_id = str(hit["objectID"])
        jobs.append(
            RawJob(
                source="hn",
                source_id=item_id,
                url=f"https://news.ycombinator.com/item?id={item_id}",
                title=None,
                company=company_from_first_line(text),
                location=None,
                description=text,
                posted_at=parse_time(hit.get("created_at_i") or hit.get("created_at")),
                free_text=True,
            )
        )
    return jobs


class HackerNews(Source):
    id = "hn"
    default_interval_minutes = 60
    gives_post_time = True
    timeout_seconds = 45.0
    free_text = True

    def interval_minutes(self, now: datetime, configured: int) -> int:
        return min(15, configured) if now.day <= 7 else configured

    def fetch(self, ctx: FetchContext) -> list[RawJob]:
        stories = ctx.get_json(ALGOLIA, params={"tags": "story,author_whoishiring", "hitsPerPage": 10})
        jobs: list[RawJob] = []
        for thread_id in pick_threads(stories, ctx.since):
            for page in range(MAX_PAGES):
                payload = ctx.get_json(
                    ALGOLIA,
                    params={
                        "tags": f"comment,story_{thread_id}",
                        "numericFilters": f"created_at_i>{int(ctx.since.timestamp())}",
                        "hitsPerPage": 1000,
                        "page": page,
                    },
                )
                jobs.extend(parse_comments(payload, thread_id))
                if page + 1 >= int(payload.get("nbPages") or 1):
                    break
        return jobs


SOURCES = [HackerNews]
