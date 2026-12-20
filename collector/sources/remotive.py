"""Remotive: one JSON object from their public API.

Checked against the live API on 14 Dec 2026: GET https://remotive.com/api/remote-jobs
returns {"00-warning", "0-legal-notice", "job-count", "total-job-count", "jobs": [...]}.
Each job has: id (int), url, title, company_name (sometimes with a trailing space),
company_logo, category, tags (list), job_type ("full_time", "contract",
"part_time", "freelance", "internship"; optional), publication_date (ISO 8601 with
no time zone, e.g. "2026-12-11T20:18:13"), candidate_required_location (the region
limit: "Worldwide", "USA", "Europe, EMEA, Germany, European timezones", ...),
salary (free text, often empty), description (HTML), and sometimes company_logo_url.

The whole board is remote, so is_remote is True. The region limit goes into
`location`. The feed has no separate employer apply link, so apply_url is None.

One request per run, no parameters. Remotive's own docs and notice ask for few
requests ("a couple of times a day, max. 4 times a day"; more than 2 per minute is
blocked) and delay the feed by 24 hours on purpose, so the interval is 6 hours.
Observed on 14 Dec 2026: the answer was a cached snapshot (last-modified about a
day old) holding only 12 jobs, and a `category` parameter changed nothing, so no
parameters are sent.

Terms: link back to the URL found on Remotive and mention Remotive as a source;
do not pass Remotive jobs on to third-party job sites. Every RawJob carries
source="remotive" and url = the Remotive job page.

Times: publication_date has no zone; it is read as UTC (not confirmed by Remotive).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from collector.sources.base import FetchContext, RawJob, Source
from collector.text import html_to_text, parse_time

API = "https://remotive.com/api/remote-jobs"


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
        return None


def parse_jobs(payload: Any) -> list[RawJob]:
    """RawJobs from the API object. Anything that is not a job is skipped."""
    items = payload.get("jobs") if isinstance(payload, dict) else None
    if not isinstance(items, list):
        raise ValueError("unexpected Remotive payload")  # a broken feed must show as a failure
    jobs: list[RawJob] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        job_id = item.get("id")
        title = _clean(item.get("title"))
        url = _clean(item.get("url"))
        if job_id in (None, "") or not title or not url:
            continue
        tags = item.get("tags")
        jobs.append(
            RawJob(
                source="remotive",
                source_id=str(job_id),
                url=url,
                apply_url=None,
                title=title,
                company=_clean(item.get("company_name")),
                location=_clean(item.get("candidate_required_location")),
                description=html_to_text(item.get("description")),
                posted_at=_time(item.get("publication_date")),
                is_remote=True,
                employment_type=_clean(item.get("job_type")),
                extra={
                    "category": _clean(item.get("category")),
                    "salary": _clean(item.get("salary")),
                    "tags": [t for t in tags if isinstance(t, str)] if isinstance(tags, list) else [],
                },
            )
        )
    return jobs


class Remotive(Source):
    id = "remotive"
    default_interval_minutes = 360
    default_enabled = False  # dropped in phase 2: few saved jobs (SCOPE.md, M13)
    gives_post_time = True

    def fetch(self, ctx: FetchContext) -> list[RawJob]:
        return parse_jobs(ctx.get_json(API))


SOURCES = [Remotive]
