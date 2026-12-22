"""Greenhouse company boards through the public Job Board API (no key needed).

list_jobs: one GET of /v1/boards/{slug}/jobs, without content=true. The list is
small enough to poll often; descriptions come later, per job, from
/v1/boards/{slug}/jobs/{id} (job_details), only for jobs that passed the title rule.

Checked against the live API on 14 Dec 2026 (boards gitlab, vercel, cloudflare,
stripe, datadog):
- List: {"jobs": [...], "meta": {"total": n}}. Each job has id (int), title,
  absolute_url, location {"name": "..."}, updated_at, first_published,
  company_name, requisition_id, internal_job_id, language, metadata, ... .
  Some boards add "education" / "employment", which are application-form flags
  ("employment_required"), not an employment type, so employment_type stays None.
- Times are ISO 8601 with an offset. first_published was present on every job
  of all five boards. updated_at is bumped by later edits (on gitlab 142 of 229
  jobs were updated more than 7 days after first publication), so first_published
  is used for posted_at and updated_at only as the fallback.
- location.name is raw text: "Remote - Germany", "Remote, Canada; Remote, Poland",
  "Dublin or Germany (Berlin or Remote)". Several locations come joined by "; "
  already, and region limits are kept as given.
- Detail: the same keys plus content, departments and offices. content is HTML that
  is entity-escaped once ("&lt;p&gt;...") and must be unescaped before html_to_text.
- absolute_url may be on the company's own domain (stripe.com), not Greenhouse.
- Slugs are case-insensitive on the API. Unknown board or closed job: HTTP 404.
- No rate-limit headers or documented limits were seen.

Checked again on 23 Dec 2026 for a structured country and workplace (board gitlab:
the list, 232 jobs, and two details; cloudflare's /offices list; 4 requests):
- The list has neither. location is {"name": text} only, and metadata holds the
  board's own custom fields. So extra["country"] and extra["workplace"] are None.
- The detail's offices do not help either. An office is the company's own unit:
  a free-text name and an optional free-text location ("Austin, TX, United
  States"; null on 47 of 85 offices; a region office "EMEA" was pinned to one
  city), and a job open in three countries listed one office. apply_job_details
  leaves both None. Region limits stay in location.name, for the rules.
"""

from __future__ import annotations

import dataclasses
import html
import re
from typing import Any
from urllib.parse import quote

from collector.sources.base import BoardClient, FetchContext, RawJob
from collector.text import html_to_text, parse_time

API = "https://boards-api.greenhouse.io/v1/boards"

# Board hosts: boards / job-boards (US and .eu) for the public pages, boards-api for the API.
_HOST = r"(?<![\w.-])(?:boards|job-boards|boards-api)(?:\.eu)?\.greenhouse\.io(?![\w.-])"
_LINK = re.compile(_HOST + r"(?P<rest>[^\s\"'<>\\]*)", re.IGNORECASE)
_API_PATH = re.compile(r"^/v1/boards/(?P<slug>[A-Za-z0-9_-]+)")
_PAGE_PATH = re.compile(r"^/(?P<slug>[A-Za-z0-9_-]+)")
_FOR_PARAM = re.compile(r"[?&;]for=(?P<slug>[A-Za-z0-9_-]+)", re.IGNORECASE)
_SLUG = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
# First path words on boards.greenhouse.io that are not company boards.
_NOT_SLUGS = {
    "embed", "v1", "v2", "jobs", "job_board", "job_app", "api", "assets", "static",
    "favicon.ico", "robots.txt", "sitemap.xml", "login", "sign_in", "users", "careers",
}
_ESCAPED_TAG = re.compile(r"&(?:amp;)?lt;")
_REMOTE = re.compile(r"(?<!non-)(?<!non )(?<!not )\bremote\b", re.IGNORECASE)


def board_slugs_in_text(text: str) -> set[str]:
    """Slugs of Greenhouse boards linked inside text, lowercased."""
    slugs: set[str] = set()
    for match in _LINK.finditer(text or ""):
        rest = match.group("rest")
        slug: str | None = None
        if match.group(0).lower().startswith("boards-api"):
            found = _API_PATH.match(rest)
            slug = found.group("slug") if found else None
        elif rest.lower().startswith("/embed"):
            found = _FOR_PARAM.search(rest)
            slug = found.group("slug") if found else None
        else:
            found = _PAGE_PATH.match(rest)
            slug = found.group("slug") if found else None
        if slug:
            slug = slug.lower()
            if slug not in _NOT_SLUGS and _SLUG.match(slug):
                slugs.add(slug)
    return slugs


def posted_at_of(item: dict[str, Any]):
    """first_published (closest to the real posting time), else updated_at."""
    return parse_time(item.get("first_published")) or parse_time(item.get("updated_at"))


def is_remote_text(location: str | None) -> bool | None:
    """True when the location text clearly says remote; None means "do not know"."""
    return True if location and _REMOTE.search(location) else None


def description_from_content(content: str | None) -> str:
    """Plain text from a job's content field, which holds entity-escaped HTML."""
    if not content:
        return ""
    for _ in range(2):  # escaped once; a second pass only for the rare double-escaped board
        if "<" in content or not _ESCAPED_TAG.search(content):
            break
        content = html.unescape(content)
    return html_to_text(content)


def parse_job_list(payload: dict[str, Any], slug: str, company: str | None) -> list[RawJob]:
    jobs: list[RawJob] = []
    for item in payload.get("jobs") or []:
        job_id = item.get("id")
        title = (item.get("title") or "").strip()
        if job_id is None or not title:
            continue
        job_id = str(job_id)
        url = item.get("absolute_url") or f"https://job-boards.greenhouse.io/{slug}/jobs/{job_id}"
        location = ((item.get("location") or {}).get("name") or "").strip() or None
        jobs.append(
            RawJob(
                source="ats",
                source_id=f"greenhouse:{slug}:{job_id}",
                url=url,
                title=title,
                company=company or (item.get("company_name") or "").strip() or slug,
                location=location,
                description="",
                posted_at=posted_at_of(item),
                apply_url=url,
                is_remote=is_remote_text(location),
                employment_type=None,
                free_text=False,
                details_needed=True,
                # Greenhouse has no structured country or workplace (see above).
                extra={"ats": "greenhouse", "slug": slug, "job_id": job_id, "country": None, "workplace": None},
            )
        )
    return jobs


def apply_job_details(job: RawJob, payload: dict[str, Any]) -> RawJob:
    """The job with its description filled in from one job's detail payload."""
    return dataclasses.replace(
        job,
        description=description_from_content(payload.get("content")),
        posted_at=job.posted_at or posted_at_of(payload),
        details_needed=False,
    )


class GreenhouseClient(BoardClient):
    ats = "greenhouse"

    def list_jobs(self, ctx: FetchContext, slug: str, company: str | None) -> list[RawJob]:
        payload = ctx.get_json(f"{API}/{quote(slug, safe='')}/jobs")
        return parse_job_list(payload, slug, company)

    def job_details(self, ctx: FetchContext, job: RawJob) -> RawJob:
        slug = quote(str(job.extra["slug"]), safe="")
        job_id = quote(str(job.extra["job_id"]), safe="")
        payload = ctx.get_json(f"{API}/{slug}/jobs/{job_id}")
        return apply_job_details(job, payload)

    def board_slugs_in(self, text: str) -> set[str]:
        return board_slugs_in_text(text)


CLIENT = GreenhouseClient
