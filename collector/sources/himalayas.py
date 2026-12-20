"""Himalayas (himalayas.app): remote jobs from its public JSON feed.

Search: https://himalayas.app/jobs/api/search. The country filter includes
worldwide roles and roles open to Pakistan. Recent results are paged by number
and cached for up to an hour. Re-read that hour to cover changes that were still
in the API cache at the last poll.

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
import logging
import re
from datetime import datetime, timedelta
from typing import Any

from collector.sources.base import FetchContext, RawJob, Source
from collector.text import html_to_text, parse_time

log = logging.getLogger(__name__)
API = "https://himalayas.app/jobs/api/search"
COUNTRY = "PK"
CACHE_MINUTES = 60
MAX_PAGES = 10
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


def has_more(payload: dict[str, Any]) -> bool:
    offset, limit, total = (payload.get(key) for key in ("offset", "limit", "totalCount"))
    return all(type(value) is int for value in (offset, limit, total)) and limit > 0 and offset + limit < total


def page_is_old(jobs: list[RawJob], since: datetime) -> bool:
    """Search results can mix old and new pubDate values on one page."""
    times = [j.posted_at for j in jobs if j.posted_at is not None]
    return bool(times) and max(times) < since


class Himalayas(Source):
    id = "himalayas"
    default_interval_minutes = CACHE_MINUTES
    gives_post_time = True

    def fetch(self, ctx: FetchContext) -> list[RawJob]:
        jobs: list[RawJob] = []
        seen: set[str] = set()
        since = ctx.since - timedelta(minutes=CACHE_MINUTES)
        old_pages = 0
        for number in range(1, MAX_PAGES + 1):
            params = {"country": COUNTRY, "sort": "recent", "page": number}
            payload = ctx.get_json(API, params=params)
            page = parse_jobs(payload)
            for job in page:
                if job.source_id not in seen:
                    seen.add(job.source_id)
                    jobs.append(job)
            if not page or not has_more(payload):
                break
            # Search rank is not strictly sorted by pubDate. Keep going past an
            # old outlier or a single old page, within the source request budget.
            old_pages = old_pages + 1 if page_is_old(page, since) else 0
            if old_pages >= 2:
                break
        else:
            log.warning("Himalayas reached the %s-page limit before the start of its collection window", MAX_PAGES)
        return jobs


SOURCES = [Himalayas]
