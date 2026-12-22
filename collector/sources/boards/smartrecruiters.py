"""SmartRecruiters company boards through the public Posting API (no key needed).

list_jobs: GET https://api.smartrecruiters.com/v1/companies/{slug}/postings with
limit=100 (the maximum), offset, and releasedAfter set to the start of the
wanted window, so the server returns only recent postings. The list has no
description: job_details makes one GET of .../postings/{id} per job, only for
jobs that passed the title rule (details_needed=True).

Checked against the live API on 22 Dec 2026 (12 API requests: BoschGroup,
ServiceNow, visa, 10pearls, an unknown identifier; plus one public job page):
- List answer: {"offset", "limit", "totalFound", "content": [...]}. A posting
  has id (a string of 15 digits), uuid, name (the title),
  jobAdId, defaultJobAd, refNumber, company {identifier, name}, releasedDate
  (ISO 8601, UTC, milliseconds), location {city, region, country, address,
  postalCode, remote, hybrid, hybridDescription, latitude, longitude,
  fullLocation}, industry, department, function, typeOfEmployment {id, label}
  (e.g. {"permanent", "Full-time"}), experienceLevel, customField, visibility,
  ref (the API URL of the detail) and language. No URL of the public page.
- location.country is an ISO 3166 alpha-2 code in LOWER case ("br", "pt").
  remote and hybrid are booleans on every posting seen; both false means
  on-site (Bosch, 198 postings: 150 both false, 45 hybrid, 3 remote). A remote
  posting still names a city and country (the hiring location, e.g. "Lisboa,
  Portugal"), which is usually where the worker must live.
- fullLocation is live but missing from the docs, and can hold an empty part
  ("Milan, , Italy"); the city often repeats as the region ("Lisboa, Lisboa,
  Portugal"). Empty parts and repeats are dropped here.
- Order: newest releasedDate first (checked on 200 postings over two pages).
  There is no sort parameter. releasedAfter ("2026-12-22T10:00:00.000Z") filters
  exactly: it returned the same 56 postings, in the same order, as the
  unfiltered first page held after that time, and totalFound counts only
  matching postings. Offset paging under the filter gave no repeats across pages.
- Sizes: BoschGroup has 4962 open postings, but 198 released in 48 hours, so a
  poll takes 2 requests instead of 50.
- Identifiers are case-insensitive on the API ("boschgroup" answers like
  "BoschGroup", and company.identifier gives the canonical case). Links keep
  the case they were written in.
- An unknown identifier answers 200 {"offset": 0, "limit": n, "totalFound": 0,
  "content": []}, exactly like a company with no open postings ("visa",
  "10pearls" today). So a wrong or departed slug never fails: it only ever
  returns zero jobs.
- Detail: the list fields plus jobId, postingUrl
  (https://jobs.smartrecruiters.com/{identifier}/{id}-{title-words}), applyUrl
  (postingUrl + "?oga=true"), referralUrl, active, creator {name, avatarUrl}
  (a recruiter's name: never copied anywhere), and jobAd.sections with
  companyDescription, jobDescription, qualifications and additionalInformation,
  each {title, text}; text is HTML, titles are in the ad's language. A posting
  id of another company answers 400 ILLEGAL_ARGUMENT; errors raise in ctx.get.
- The short page https://jobs.smartrecruiters.com/{identifier}/{id} answers 200
  without a redirect, so it is the job's url from the list.
- No rate-limit headers were sent and no limit was hit (requests 2 s apart).

The window: releasedAfter is always now minus 48 hours (the window the "ats"
source keeps). ctx.since is not used: it follows the whole "ats" source's last
run, not this board's last poll, so it says nothing about this board. Older
jobs are dropped by the caller anyway, and the seen filter removes repeats.

Paging stops at the first of: a short page, offset reaching totalFound, a page
whose oldest posting is already outside the window (only possible if the server
ever ignores releasedAfter; the newest-first order means later pages are older
still), or MAX_PAGES. The cap loses the oldest postings of the window when a
company releases more than MAX_PAGES * 100 in it; earlier polls inside the 48
hours will usually have caught them. A posting closed while paging can shift one
posting past a page boundary; the next poll picks it up. Repeats caused by new
postings arriving while paging are dropped by id.
"""

from __future__ import annotations

import dataclasses
import re
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import quote

from collector.sources.base import BoardClient, FetchContext, RawJob
from collector.text import html_to_text, parse_time

API = "https://api.smartrecruiters.com/v1/companies"
JOBS_HOST = "https://jobs.smartrecruiters.com"
PAGE_SIZE = 100          # the API's maximum
MAX_PAGES = 5            # at most 500 postings of the window per board per poll
WINDOW = timedelta(hours=48)

# The jobAd sections in the order the public job page shows them. Sections not
# listed here (none seen live) follow in name order, so no text is lost.
SECTION_ORDER = ("companyDescription", "jobDescription", "qualifications", "additionalInformation")

# Board links in free text. Identifiers seen in an open list of 11,872 companies
# use only letters, digits and dashes. Host names must not be glued to a longer
# name, and the path part right after the host decides which kind of link it is.
_SLUG = r"([A-Za-z0-9][A-Za-z0-9_-]*)"
_BOARD_LINK = re.compile(
    r"(?<![A-Za-z0-9.-])(?:"
    r"jobs\.smartrecruiters\.com/(?:oneclick-ui|external-referrals)/company/" + _SLUG
    + r"|(?:jobs|careers)\.smartrecruiters\.com/" + _SLUG
    + r"|api\.smartrecruiters\.com/v1/companies/" + _SLUG
    + r")",
    re.IGNORECASE,
)
# First path words that are pages or placeholders, not companies. ("company",
# "jobs" and "search" are left out on purpose: they are real identifiers.)
_NOT_SLUGS = {
    "oneclick-ui", "external-referrals", "sr-jobs", "ni", "api", "v1", "static",
    "assets", "embed", "widget", "widgets", "yourcompany", "your-company", "companyname", "company-name", "slug",
    "companyidentifier", "company-identifier",
}
_MAX_SLUG = 100
_COUNTRY = re.compile(r"^[A-Za-z]{2}$")


def board_slugs_in_text(text: str) -> set[str]:
    """SmartRecruiters company identifiers named by links inside free text, case kept."""
    found: set[str] = set()
    for match in _BOARD_LINK.finditer(text or ""):
        slug = next(g for g in match.groups() if g).rstrip("-_")
        if 2 <= len(slug) <= _MAX_SLUG and slug.lower() not in _NOT_SLUGS:
            found.add(slug)
    return found


def _clean(value: Any) -> str:
    return " ".join(value.split()) if isinstance(value, str) else ""


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _id(value: Any) -> str:
    """The posting id as text (a numeric string live; an int is accepted too)."""
    if isinstance(value, bool):
        return ""
    if isinstance(value, int):
        return str(value)
    return _clean(value)


def country_code(location: dict[str, Any]) -> str | None:
    """location.country as an upper-case ISO 3166 alpha-2 code, or None."""
    code = _clean(location.get("country"))
    return code.upper() if _COUNTRY.match(code) else None


def workplace_of(location: dict[str, Any]) -> str | None:
    """"remote", "hybrid" or "onsite" from the remote/hybrid booleans; None when
    they are missing, not booleans, or contradict each other."""
    remote, hybrid = location.get("remote"), location.get("hybrid")
    remote = remote if isinstance(remote, bool) else None
    hybrid = hybrid if isinstance(hybrid, bool) else None
    if remote is True and hybrid is not True:
        return "remote"
    if hybrid is True and remote is not True:
        return "hybrid"
    if remote is False and hybrid is False:
        return "onsite"
    return None


def remote_flag(workplace: str | None) -> bool | None:
    """True for remote, False for on-site, None for hybrid or unknown."""
    return {"remote": True, "onsite": False}.get(workplace or "")


def _join(pieces: list[Any]) -> str:
    parts: list[str] = []
    for piece in pieces:
        piece = _clean(piece)
        if piece and piece.lower() not in {p.lower() for p in parts}:
            parts.append(piece)
    return ", ".join(parts)


def _place(location: dict[str, Any]) -> str:
    """fullLocation, else city, region and country code; empty parts and repeats dropped."""
    full = location.get("fullLocation")
    from_full = _join(full.split(",")) if isinstance(full, str) else ""
    return from_full or _join([location.get("city"), location.get("region"), country_code(location)])


def location_text(location: dict[str, Any], workplace: str | None) -> str | None:
    """Readable location: "Remote - Lisboa, Portugal", "Hybrid - Berlin, Germany",
    "Springfield, IL, United States". Street address and postal code are left out."""
    place = _place(location)
    label = {"remote": "Remote", "hybrid": "Hybrid"}.get(workplace or "")
    if label:
        return f"{label} - {place}" if place else label
    return place or None


def employment_type_of(item: dict[str, Any]) -> str | None:
    kind = _dict(item.get("typeOfEmployment"))
    return _clean(kind.get("label")) or _clean(kind.get("id")) or None


def check_page(payload: Any) -> list[Any]:
    """The postings of one list page. Raises ValueError when the answer does not
    have the list shape (error objects and changed APIs fail loudly)."""
    if not isinstance(payload, dict) or not isinstance(payload.get("content"), list):
        raise ValueError("unexpected SmartRecruiters list answer")
    total = payload.get("totalFound")
    if total is not None and (isinstance(total, bool) or not isinstance(total, int)):
        raise ValueError("unexpected SmartRecruiters totalFound")
    return payload["content"]


def parse_posting(item: Any, slug: str, company: str | None) -> RawJob | None:
    """One list posting as a RawJob; None when it cannot be keyed or shown."""
    if not isinstance(item, dict):
        return None
    job_id = _id(item.get("id"))
    title = _clean(item.get("name"))
    if not job_id or not title:
        return None
    board = _dict(item.get("company"))
    identifier = _clean(board.get("identifier")) or slug
    location = _dict(item.get("location"))
    workplace = workplace_of(location)
    return RawJob(
        source="ats",
        source_id=f"smartrecruiters:{slug}:{job_id}",
        url=f"{JOBS_HOST}/{quote(identifier, safe='')}/{quote(job_id, safe='')}",
        title=title,
        company=company or _clean(board.get("name")) or slug,
        location=location_text(location, workplace),
        description="",
        posted_at=parse_time(item.get("releasedDate")),
        apply_url=None,  # only the detail has it
        is_remote=remote_flag(workplace),
        employment_type=employment_type_of(item),
        free_text=False,
        details_needed=True,
        extra={
            "ats": "smartrecruiters", "slug": slug, "job_id": job_id,
            "country": country_code(location), "workplace": workplace,
        },
    )


def parse_postings(payload: Any, slug: str, company: str | None) -> list[RawJob]:
    """RawJobs from one list page. Malformed postings are skipped."""
    jobs = (parse_posting(item, slug, company) for item in check_page(payload))
    return [job for job in jobs if job is not None]


def released_after(ctx: FetchContext) -> datetime:
    """Start of the window: now minus WINDOW, in UTC. ctx.since is ignored (see the docstring)."""
    now = ctx.now if ctx.now.tzinfo else ctx.now.replace(tzinfo=timezone.utc)
    return (now - WINDOW).astimezone(timezone.utc)


def api_time(moment: datetime) -> str:
    """The time format the API documents and accepts: 2026-12-22T10:00:00.000Z."""
    moment = moment.astimezone(timezone.utc)
    return moment.strftime("%Y-%m-%dT%H:%M:%S") + f".{moment.microsecond // 1000:03d}Z"


def more_pages(payload: dict[str, Any], offset: int, since: datetime) -> bool:
    """Whether the page after this one can hold postings of the window."""
    content = payload["content"]
    if len(content) < PAGE_SIZE:
        return False
    total = payload.get("totalFound")
    if isinstance(total, int) and offset + len(content) >= total:
        return False
    times = [parse_time(i.get("releasedDate")) for i in content if isinstance(i, dict)]
    times = [t for t in times if t is not None]
    if times and min(times) < since:
        return False  # newest first: every later page is older still
    return True


def build_description(sections: dict[str, Any]) -> str:
    """Each jobAd section with text, as plain text under its own title."""
    names = [n for n in SECTION_ORDER if n in sections]
    names += sorted(n for n in sections if n not in SECTION_ORDER and isinstance(n, str))
    parts: list[str] = []
    for name in names:
        section = _dict(sections.get(name))
        text = html_to_text(section.get("text")) if isinstance(section.get("text"), str) else ""
        if not text:
            continue
        title = html_to_text(section.get("title")) if isinstance(section.get("title"), str) else ""
        parts.append(f"{title}\n{text}" if title else text)
    return "\n\n".join(parts)


def _web_url(value: Any) -> str | None:
    value = _clean(value)
    return value if value.lower().startswith(("https://", "http://")) else None


def apply_job_details(job: RawJob, payload: Any) -> RawJob:
    """The job with its description and apply link filled in from one posting's
    detail. Raises ValueError when the detail does not have the posting shape.
    Only the job ad text and the apply link are taken: never the creator."""
    if not isinstance(payload, dict) or not isinstance(payload.get("jobAd"), dict):
        raise ValueError("unexpected SmartRecruiters posting answer")
    sections = payload["jobAd"].get("sections")
    if sections is not None and not isinstance(sections, dict):
        raise ValueError("unexpected SmartRecruiters jobAd sections")
    return dataclasses.replace(
        job,
        description=build_description(sections or {}),
        apply_url=_web_url(payload.get("applyUrl")) or job.apply_url,
        posted_at=job.posted_at or parse_time(payload.get("releasedDate")),
        details_needed=False,
    )


class SmartRecruitersClient(BoardClient):
    ats = "smartrecruiters"
    lists_recent_only = True   # releasedAfter: the list holds the last 48 hours only

    def list_jobs(self, ctx: FetchContext, slug: str, company: str | None) -> list[RawJob]:
        since = released_after(ctx)
        url = f"{API}/{quote(slug, safe='')}/postings"
        jobs: list[RawJob] = []
        seen: set[str] = set()
        for page in range(MAX_PAGES):
            offset = page * PAGE_SIZE
            payload = ctx.get_json(
                url, params={"limit": PAGE_SIZE, "offset": offset, "releasedAfter": api_time(since)}
            )
            for job in parse_postings(payload, slug, company):
                if job.source_id not in seen:
                    seen.add(job.source_id)
                    jobs.append(job)
            if not more_pages(payload, offset, since):
                break
        return jobs

    def job_details(self, ctx: FetchContext, job: RawJob) -> RawJob:
        slug = quote(str(job.extra["slug"]), safe="")
        job_id = quote(str(job.extra["job_id"]), safe="")
        return apply_job_details(job, ctx.get_json(f"{API}/{slug}/postings/{job_id}"))

    def board_slugs_in(self, text: str) -> set[str]:
        return board_slugs_in_text(text)


CLIENT = SmartRecruitersClient
