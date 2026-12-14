"""Himalayas (himalayas.app): remote jobs from its public JSON feed.

Feed: https://himalayas.app/jobs/api. It gives at most 20 jobs per request (the
documented maximum), ordered by most recently updated, and pages with an opaque
cursor: pass the response's nextCursor back as ?cursor=. (limit/offset paging
still works but is deprecated.) We read pages until the oldest job on a page is
older than ctx.since, up to MAX_PAGES. Responses are cached on their side for up
to two hours, so polling faster than that gains nothing.

Fields (checked against the live API on 14 Dec 2026): title, companyName,
employmentType, locationRestrictions (list of countries/regions; empty means
worldwide), description (HTML), excerpt, pubDate (Unix seconds), guid (job page
URL, no tracking) and applicationLink (the same page with ?utm_source=api).
There is no separate numeric job ID, so guid is the stable ID.

pubDate is "when the job was last updated" (their docs), not a first-posted time:
an old job that is edited reappears as fresh. The pipeline's seen-key check stops
it being stored twice.

Terms (docs page, 14 Dec 2026): every Apply action must use applicationLink, so
the job URL is applicationLink and apply_url stays None (the feed has no
employer link); show a link back to himalayas.app and say the data comes from
Himalayas; do not pass the jobs on to other job boards or aggregators.
"""

from __future__ import annotations

import html
import re
from datetime import datetime
from typing import Any

from collector.sources.base import FetchContext, RawJob, Source
from collector.text import html_to_text, parse_time

API = "https://himalayas.app/jobs/api"
PAGE_SIZE = 20   # the documented maximum
MAX_PAGES = 5
WORLDWIDE = "Worldwide"


def clean(value: Any) -> str | None:
    """A short text field with entities decoded and whitespace tidied; None if empty."""
    if not isinstance(value, str):
        return None
    text = re.sub(r"\s+", " ", html.unescape(value)).strip()
    return text or None


def location_text(restrictions: Any) -> str:
    """Countries/regions the job is limited to, joined with ", "; "Worldwide" if none."""
    if isinstance(restrictions, str):
        restrictions = [restrictions]
    names = [n for n in (clean(r) for r in restrictions or []) if n]
    return ", ".join(names) if names else WORLDWIDE


def job_key(item: dict[str, Any]) -> str | None:
    """The guid; failing that, the application link without its query string."""
    guid = clean(item.get("guid"))
    if guid:
        return guid
    link = clean(item.get("applicationLink"))
    return link.split("?", 1)[0] if link else None


def parse_jobs(payload: Any) -> list[RawJob]:
    """RawJobs from one page of the feed. Every job is kept."""
    if not isinstance(payload, dict):
        return []
    jobs: list[RawJob] = []
    for item in payload.get("jobs") or []:
        if not isinstance(item, dict):
            continue
        key = job_key(item)
        if not key:
            continue
        url = clean(item.get("applicationLink")) or key
        description = html_to_text(item.get("description")) or html_to_text(item.get("excerpt"))
        extra: dict[str, Any] = {}
        for name in ("seniority", "parentCategories", "categories"):
            if item.get(name):
                extra[name] = item[name]
        jobs.append(
            RawJob(
                source="himalayas",
                source_id=key,
                url=url,
                title=clean(item.get("title")),
                company=clean(item.get("companyName")),
                location=location_text(item.get("locationRestrictions")),
                description=description,
                posted_at=parse_time(item.get("pubDate")),
                apply_url=None,
                is_remote=True,
                employment_type=clean(item.get("employmentType")),
                extra=extra,
            )
        )
    return jobs


def next_cursor(payload: Any) -> str | None:
    cursor = payload.get("nextCursor") if isinstance(payload, dict) else None
    return cursor if isinstance(cursor, str) and cursor else None


def older_than(jobs: list[RawJob], since: datetime) -> bool:
    """True when the oldest dated job on a page is older than since."""
    times = [j.posted_at for j in jobs if j.posted_at is not None]
    return bool(times) and min(times) < since


class Himalayas(Source):
    id = "himalayas"
    default_interval_minutes = 30
    gives_post_time = True

    def fetch(self, ctx: FetchContext) -> list[RawJob]:
        jobs: list[RawJob] = []
        seen: set[str] = set()
        cursor: str | None = None
        for _ in range(MAX_PAGES):
            params: dict[str, Any] = {"limit": PAGE_SIZE}
            if cursor:
                params["cursor"] = cursor
            payload = ctx.get_json(API, params=params)
            page = parse_jobs(payload)
            for job in page:
                if job.source_id not in seen:
                    seen.add(job.source_id)
                    jobs.append(job)
            cursor = next_cursor(payload)
            if not page or not cursor or older_than(page, ctx.since):
                break
        return jobs


SOURCES = [Himalayas]
