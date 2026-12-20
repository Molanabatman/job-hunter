"""Remote OK: one JSON array from their public API.

Checked against the live API on 14 Dec 2026: GET https://remoteok.com/api returns
an array. The first element is not a job: it is {"last_updated": ..., "legal": ...}
(the terms notice), so anything without a job id and a position is skipped. The
other ~100 elements are the newest jobs, newest first, each with: id (string),
slug, epoch (int, seconds), date (ISO 8601 with +00:00), company, position, tags
(list), description (HTML), location (text, often "US Only" / "UK Only" /
"Europe" / "Worldwide", sometimes empty), url, apply_url, salary_min, salary_max,
logo, company_logo, and sometimes original / verified.

Every Remote OK job is remote. `location` states a region limit when there is
one; it is kept as given. apply_url in the feed is Remote OK's own page (the same
as url), not the employer's link, so apply_url stays None.

Terms (the "legal" element): link back to the Remote OK URL, with follow and
without nofollow, and mention Remote OK as a source, or API access is suspended.
Every RawJob here carries source="remoteok" and url = the Remote OK job page, so
anything that shows these jobs can link back and credit them.

No pagination: one request per run. Interval: 30 minutes.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from urllib.parse import urlparse

from collector.sources.base import FetchContext, RawJob, Source
from collector.text import html_to_text, parse_time

API = "https://remoteok.com/api"
SITE = "https://remoteok.com"


def _clean(value: Any) -> str | None:
    """Stripped text, or None when the field is missing, empty or not text."""
    if not isinstance(value, str):
        return None
    value = value.strip()
    return value or None


def _time(value: Any) -> datetime | None:
    try:
        return parse_time(value)
    except (OverflowError, OSError, ValueError):
        return None  # an absurd number: treat as "no post time"


def _employer_link(value: Any) -> str | None:
    """The apply link, unless it only points back to Remote OK itself."""
    link = _clean(value)
    if not link:
        return None
    host = (urlparse(link).hostname or "").lower()
    if host == "remoteok.com" or host.endswith(".remoteok.com") or host.endswith("remoteok.io"):
        return None
    return link


def parse_jobs(payload: Any) -> list[RawJob]:
    """RawJobs from the API array. Skips the legal notice and anything that is
    not a job."""
    if not isinstance(payload, list):
        raise ValueError("unexpected Remote OK payload")  # a broken feed must show as a failure
    jobs: list[RawJob] = []
    for item in payload:
        if not isinstance(item, dict):
            continue
        job_id = item.get("id")
        title = _clean(item.get("position"))
        if job_id in (None, "") or not title:
            continue  # the legal notice, or a broken entry
        slug = _clean(item.get("slug"))
        url = _clean(item.get("url")) or (f"{SITE}/remote-jobs/{slug}" if slug else None)
        if not url:
            continue
        tags = item.get("tags")
        jobs.append(
            RawJob(
                source="remoteok",
                source_id=str(job_id),
                url=url,
                apply_url=_employer_link(item.get("apply_url")),
                title=title,
                company=_clean(item.get("company")),
                location=_clean(item.get("location")),
                description=html_to_text(item.get("description")),
                posted_at=_time(item.get("epoch") or item.get("date")),
                is_remote=True,
                employment_type=None,
                extra={"tags": [t for t in tags if isinstance(t, str)]} if isinstance(tags, list) else {},
            )
        )
    return jobs


class RemoteOK(Source):
    id = "remoteok"
    default_interval_minutes = 30
    default_enabled = False  # dropped in phase 2: few saved jobs (SCOPE.md, M13)
    gives_post_time = True

    def fetch(self, ctx: FetchContext) -> list[RawJob]:
        return parse_jobs(ctx.get_json(API))


SOURCES = [RemoteOK]
