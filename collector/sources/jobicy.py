"""Jobicy (jobicy.com): remote jobs from its public JSON API, one request per run.

Endpoint: https://jobicy.com/api/v2/remote-jobs with count and industry. This is
the legacy endpoint; the response says to move to the unified
https://jobicy.com/api/jobs and points at https://jobi.cy/apidocs. The legacy one
still answered on 14 Dec 2026, so this adapter stays on it (change API below if
it is switched off; the unified endpoint's shape was not checked).

We ask for the "engineering" industry (the response's X-Jobicy-Deprecated-Industry
header said the old slug "dev" is replaced by "engineering"), which is software
engineering plus QA and testing, and count=100. About 50 such jobs appear a day,
so one request reaches back more than a day. The response is not paged here:
hasMore/nextCursor are ignored on purpose.

Fields (checked against the live API on 14 Dec 2026): id (int), url, jobTitle,
companyName (may hold entities such as &#038;), jobGeo (free text such as "USA",
"Anywhere", "Canada,  USA" with double spaces), jobType (list), jobLevel, jobIndustry
(list), jobDescription (HTML), jobExcerpt, pubDate (ISO 8601, UTC offset).
Salary fields are missing on jobs without a salary.

Usage rules the response itself states (friendlyNotice, 14 Dec 2026): "Please
ensure Jobicy is clearly credited with a direct link to the source, and all
application buttons redirect to the original job URL provided in this feed."
That is why url is the Jobicy page and apply_url stays None. Responses are cached
by Cloudflare for 30 seconds (CDN-Cache-Control); one run per hour is gentle. On
14 Dec 2026 the newest job was about six hours old (header X-Jobicy-Data-Age: 354),
so the feed can trail the site. The docs page itself could not be read from this
machine (Cloudflare challenge), so any stricter polling rule there is unconfirmed.
"""

from __future__ import annotations

import html
import re
from typing import Any

from collector.sources.base import FetchContext, RawJob, Source
from collector.text import html_to_text, parse_time

API = "https://jobicy.com/api/v2/remote-jobs"
PARAMS = {"count": 100, "industry": "engineering"}


def clean(value: Any) -> str | None:
    """A short text field with entities decoded and whitespace tidied; None if empty."""
    if not isinstance(value, str):
        return None
    text = re.sub(r"\s+", " ", html.unescape(value)).strip()
    return text or None


def geo_text(value: Any) -> str | None:
    """jobGeo as a tidy ", "-joined list ("Canada,  USA" becomes "Canada, USA")."""
    if isinstance(value, str):
        value = value.split(",")
    parts = [p for p in (clean(v) for v in value or []) if p]
    return ", ".join(parts) if parts else None


def join_list(values: Any) -> str | None:
    if isinstance(values, str):
        values = [values]
    parts = [p for p in (clean(v) for v in values or []) if p]
    return ", ".join(parts) if parts else None


def parse_jobs(payload: Any) -> list[RawJob]:
    """RawJobs from the response. Every job is kept."""
    if not isinstance(payload, dict):
        return []
    jobs: list[RawJob] = []
    for item in payload.get("jobs") or []:
        if not isinstance(item, dict) or item.get("id") in (None, ""):
            continue
        job_id = str(item["id"])
        url = clean(item.get("url"))
        if not url and clean(item.get("jobSlug")):
            url = f"https://jobicy.com/jobs/{clean(item['jobSlug'])}"
        if not url:
            continue
        extra: dict[str, Any] = {}
        if clean(item.get("jobLevel")):
            extra["level"] = clean(item["jobLevel"])
        if item.get("jobIndustry"):
            extra["industry"] = item["jobIndustry"]
        jobs.append(
            RawJob(
                source="jobicy",
                source_id=job_id,
                url=url,
                title=clean(item.get("jobTitle")),
                company=clean(item.get("companyName")),
                location=geo_text(item.get("jobGeo")),
                description=html_to_text(item.get("jobDescription")) or html_to_text(item.get("jobExcerpt")),
                posted_at=parse_time(item.get("pubDate")),
                apply_url=None,
                is_remote=True,
                employment_type=join_list(item.get("jobType")),
                extra=extra,
            )
        )
    return jobs


class Jobicy(Source):
    id = "jobicy"
    default_interval_minutes = 60
    gives_post_time = True

    def fetch(self, ctx: FetchContext) -> list[RawJob]:
        return parse_jobs(ctx.get_json(API, params=dict(PARAMS)))


SOURCES = [Jobicy]
