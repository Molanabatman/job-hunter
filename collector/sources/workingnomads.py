"""Working Nomads, through its public JSON endpoint (linked as "API" in the site footer).

One request per run: GET https://www.workingnomads.com/api/exposed_jobs/ returns a
plain JSON list, no paging, no parameters, no login. Checked against the live
endpoint on 14 Dec 2026: 37 jobs (mostly a few sponsor companies), the newest 3.9
days old. It is a small subset of the board, not the whole site.

Each item has exactly these keys, all strings:
  url           "https://www.workingnomads.com/job/go/<id>/", a link that forwards to
                the employer's apply page; the only link the endpoint gives
  title, company_name, category_name ("Development", "Administration", ...)
  tags          comma-separated ("python,django,sql")
  location      free text: "Global", "USA only", "Time zone: CET (+/- 3 hours)", ...
  description   HTML
  pub_date      ISO 8601 with offset, e.g. "2026-12-10T08:12:10-05:00"
There is no job-type, salary or separate apply-link field. The whole board is remote.

No terms for the endpoint were found on the site (the terms page says nothing about
the API or about automated access; robots.txt allows everything).
"""

from __future__ import annotations

import re
from typing import Any

from collector.sources.base import FetchContext, RawJob, Source
from collector.text import html_to_text, parse_time

URL = "https://www.workingnomads.com/api/exposed_jobs/"
_JOB_ID = re.compile(r"/job/go/(\d+)")


def _clean(value: Any) -> str | None:
    text = " ".join(str(value).split()) if value is not None else ""
    return text or None


def parse_jobs(payload: Any) -> list[RawJob]:
    if not isinstance(payload, list):
        raise ValueError("Working Nomads: expected a JSON list")
    jobs: list[RawJob] = []
    for entry in payload:
        if not isinstance(entry, dict):
            continue
        url = _clean(entry.get("url"))
        title = _clean(entry.get("title"))
        if not url or not title:
            continue
        match = _JOB_ID.search(url)
        tags = [t.strip() for t in str(entry.get("tags") or "").split(",") if t.strip()]
        extra: dict[str, Any] = {}
        if _clean(entry.get("category_name")):
            extra["category"] = _clean(entry.get("category_name"))
        if tags:
            extra["tags"] = tags
        jobs.append(
            RawJob(
                source="workingnomads",
                source_id=match.group(1) if match else url,
                url=url,
                title=title,
                company=_clean(entry.get("company_name")),
                location=_clean(entry.get("location")),
                description=html_to_text(entry.get("description")),
                posted_at=parse_time(entry.get("pub_date")),
                apply_url=None,
                is_remote=True,
                employment_type=None,
                extra=extra,
            )
        )
    return jobs


class WorkingNomads(Source):
    id = "workingnomads"
    default_interval_minutes = 60
    default_enabled = False  # dropped in phase 2: few saved jobs (SCOPE.md, M13)
    gives_post_time = True

    def fetch(self, ctx: FetchContext) -> list[RawJob]:
        return parse_jobs(ctx.get_json(URL))


SOURCES = [WorkingNomads]
