"""Arbeitnow (arbeitnow.com): a job board that mixes remote and on-site jobs,
mostly in Germany, from its free public JSON API.

Feed: https://www.arbeitnow.com/api/job-board-api. Up to 300 jobs per page, newest
first by created_at (roughly: a few neighbours can be out of order), refreshed
hourly on their side. Page 1 alone reaches back about two days, so one request is
normal; we read further pages (?page=N, following links.next) only while the oldest
job on a page is still newer than ctx.since, up to MAX_PAGES. A response is large
(about 2.5 MB), so the interval is one hour.

Fields (checked against the live API on 14 Dec 2026): slug (stable ID, ends in a
number), title, company_name, location (free text, often a city, "Remote job" or
empty), description (HTML), remote (bool), job_types (list of raw contract/level
labels in German or English), tags (list of categories), created_at (Unix
seconds), url.

Every job is returned, remote or not: the remote flag becomes is_remote and the
pipeline filters. About a quarter of descriptions come as escaped HTML text
("&lt;p&gt;...", copied from an employer's board) followed by a real HTML footer;
description_text() unescapes those first so no tags are left in the text.

Terms (the API's own meta.terms, 14 Dec 2026): "a free public API for jobs, please
do not abuse. I would appreciate linking back to the site." Commercial use needs
a deal with them. The response header X-RateLimit-Limit was 50.
"""

from __future__ import annotations

import html
import re
from datetime import datetime
from typing import Any

from collector.sources.base import FetchContext, RawJob, Source
from collector.text import html_to_text, parse_time

API = "https://www.arbeitnow.com/api/job-board-api"
MAX_PAGES = 5

# An escaped opening or closing tag: &lt;p&gt;, &lt;div class=&quot;x&quot;&gt;, &lt;/li&gt; ...
_ESCAPED_TAG = re.compile(r"&lt;/?(?:p|div|br|h[1-6]|ul|ol|li|strong|b|em|i|span|a|table)\b", re.IGNORECASE)


def clean(value: Any) -> str | None:
    """A short text field with entities decoded and whitespace tidied; None if empty."""
    if not isinstance(value, str):
        return None
    text = re.sub(r"\s+", " ", html.unescape(value)).strip()
    return text or None


def description_text(markup: Any) -> str:
    """Plain text from a description that may carry escaped HTML."""
    if not isinstance(markup, str):
        return ""
    if _ESCAPED_TAG.search(markup):
        markup = html.unescape(markup)
    return html_to_text(markup)


def join_list(values: Any) -> str | None:
    if isinstance(values, str):
        values = [values]
    parts = [p for p in (clean(v) for v in values or []) if p]
    return ", ".join(parts) if parts else None


def parse_jobs(payload: Any) -> list[RawJob]:
    """RawJobs from one page of the feed. Every job is kept."""
    if not isinstance(payload, dict):
        return []
    jobs: list[RawJob] = []
    for item in payload.get("data") or []:
        if not isinstance(item, dict):
            continue
        slug = clean(item.get("slug"))
        url = clean(item.get("url"))
        if not slug or not url:
            continue
        remote = item.get("remote")
        extra: dict[str, Any] = {}
        if item.get("tags"):
            extra["tags"] = item["tags"]
        jobs.append(
            RawJob(
                source="arbeitnow",
                source_id=slug,
                url=url,
                title=clean(item.get("title")),
                company=clean(item.get("company_name")),
                location=clean(item.get("location")),
                description=description_text(item.get("description")),
                posted_at=parse_time(item.get("created_at")),
                apply_url=None,
                # The flag is sometimes False for "Home Office" jobs, so only True is trusted;
                # otherwise the place rule reads the location text.
                is_remote=True if remote is True else None,
                employment_type=join_list(item.get("job_types")),
                extra=extra,
            )
        )
    return jobs


def has_next_page(payload: Any) -> bool:
    links = payload.get("links") if isinstance(payload, dict) else None
    return bool(isinstance(links, dict) and links.get("next"))


def older_than(jobs: list[RawJob], since: datetime) -> bool:
    """True when the oldest dated job on a page is older than since. The feed is
    only roughly ordered, so the minimum is used rather than the last item."""
    times = [j.posted_at for j in jobs if j.posted_at is not None]
    return bool(times) and min(times) < since


class Arbeitnow(Source):
    id = "arbeitnow"
    default_interval_minutes = 60
    gives_post_time = True

    def fetch(self, ctx: FetchContext) -> list[RawJob]:
        jobs: list[RawJob] = []
        seen: set[str] = set()
        for page_number in range(1, MAX_PAGES + 1):
            payload = ctx.get_json(API, params={"page": page_number} if page_number > 1 else None)
            page = parse_jobs(payload)
            for job in page:
                if job.source_id not in seen:
                    seen.add(job.source_id)
                    jobs.append(job)
            if not page or not has_next_page(payload) or older_than(page, ctx.since):
                break
        return jobs


SOURCES = [Arbeitnow]
