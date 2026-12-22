"""Ashby company boards through the public Job Posting API.

One request per board: GET https://api.ashbyhq.com/posting-api/job-board/{slug}
returns {"apiVersion": "1", "jobs": [...]}. Every job already carries its
description (descriptionHtml and descriptionPlain), so no per-job requests are
needed. The HTML is kept in extra and converted by fill_description (job_details,
no request) only for jobs that pass the title rule (details_needed=True until
then). The optional includeCompensation parameter is off by default and is left
out, so the payload stays as small as it gets.

Checked against the live API on 14 Dec 2026 (five boards, 1354 jobs). Job keys:
id, title, department, team, employmentType, location, secondaryLocations
(each {location, address}), publishedAt (ISO, "last published"), isListed,
isRemote, workplaceType, address.postalAddress.{addressCountry, ...}, jobUrl,
applyUrl, descriptionHtml, descriptionPlain.

isRemote is true for Remote AND Hybrid jobs (the API docs say so, and the live
data agrees), so workplaceType decides first: Remote is True, Hybrid and OnSite
are False. Only when workplaceType is missing does isRemote count (some boards
leave both empty, then the result is None).

Checked again on 23 Dec 2026 for country and workplace (two boards, 28 and 229
jobs; 2 requests):
- workplaceType was "Remote", "Hybrid", "OnSite" or null (18 of 229 on one
  board). It alone gives extra["workplace"]: isRemote cannot tell Remote from
  Hybrid, so a null workplaceType gives None.
- Countries are English names in address.postalAddress.addressCountry, on the
  job and on each secondaryLocations entry; the main location's own text is not
  a country field. Names seen: United States, Canada, United Kingdom, Germany,
  Netherlands, France, Spain, Italy, Portugal, Poland, Switzerland, Denmark,
  Sweden, Ireland, Israel, India, Singapore, Japan, South Korea, Australia,
  Mexico, Brazil, and "European Union" (not a country).
- 71 of 257 jobs named several countries. Some locations have no address at all
  ("EMEA", "NAMER and LatAm"), also next to a located one ("NAMER and LatAm"
  plus "United States"). So extra["country"] is set only when every location has
  an address country, every name is in teamtailor's country table (all seen
  were, except "European Union"), and all name the same one.
"""

from __future__ import annotations

import dataclasses
import re
from typing import Any
from urllib.parse import quote, unquote

from collector.sources.base import BoardClient, FetchContext, RawJob
from collector.geo import country_to_code
from collector.text import html_to_text, parse_time

API = "https://api.ashbyhq.com/posting-api/job-board"
JOBS_HOST = "https://jobs.ashbyhq.com"

_SLUG = r"((?:[A-Za-z0-9._~-]|%[0-9A-Fa-f]{2})+)"
_BOARD_LINK = re.compile(
    r"(?<![A-Za-z0-9.-])(?:jobs\.ashbyhq\.com/" + _SLUG
    + r"|api\.ashbyhq\.com/posting-api/job-board/" + _SLUG + ")",
    re.IGNORECASE,
)
# First path words on jobs.ashbyhq.com that are not company boards.
_NOT_SLUGS = {
    "api", "embed", "static", "assets", "_next", "login", "signin", "sign-in",
    "privacy", "terms", "posting-api", "job-board", "favicon.ico", "robots.txt",
}
_MAX_SLUG = 100


def board_slugs_in_text(text: str) -> set[str]:
    """Slugs from Ashby board links in free text. The slug is kept as in the URL
    path (case kept, %20 decoded to a space), since the API is keyed on it."""
    found: set[str] = set()
    for match in _BOARD_LINK.finditer(text or ""):
        raw = (match.group(1) or match.group(2)).rstrip(".-")  # a dot ends a sentence, not a slug
        slug = unquote(raw)
        if not slug or len(slug) > _MAX_SLUG or slug[0] in "._~":
            continue
        if slug.lower() in _NOT_SLUGS or any(ch in slug for ch in "/\\\x00\t\r\n"):
            continue
        found.add(slug)
    return found


def _clean(value: Any) -> str:
    return " ".join(value.split()) if isinstance(value, str) else ""


def _country(address: Any) -> str:
    if not isinstance(address, dict):
        return ""
    postal = address.get("postalAddress")
    return _clean(postal.get("addressCountry")) if isinstance(postal, dict) else ""


def build_location(job: dict[str, Any]) -> str | None:
    """The job's location text, then each secondary location, then the country
    of each address when the location text does not already name it. Region
    limits ("Remote - US", "Germany") are the point, so nothing is dropped
    except repeats."""
    entries = [(job.get("location"), job.get("address"))]
    for secondary in job.get("secondaryLocations") or []:
        if isinstance(secondary, dict):
            entries.append((secondary.get("location"), secondary.get("address")))
    parts: list[str] = []
    seen: set[str] = set()

    def add(text: str) -> None:
        if text and text.lower() not in seen:
            seen.add(text.lower())
            parts.append(text)

    for location, address in entries:
        text = _clean(location)
        country = _country(address)
        add(text)
        if country and country.lower() not in text.lower():
            add(country)
    return ", ".join(parts) or None


def country_of(job: dict[str, Any]) -> str | None:
    """The ISO alpha-2 code when every location (the main one and each secondary
    one) has an address country, all are known names and all are the same. A
    location without one ("EMEA"), an unknown name or several countries: None."""
    entries = [(job.get("location"), job.get("address"))]
    secondary = job.get("secondaryLocations")
    for entry in secondary if isinstance(secondary, list) else []:
        if isinstance(entry, dict):
            entries.append((entry.get("location"), entry.get("address")))
    codes: set[str] = set()
    for location, address in entries:
        name = _country(address)
        if not name:
            if _clean(location):
                return None  # a place with no country: cannot say all agree
            continue         # an empty entry names nothing
        code = country_to_code(name)
        if code is None:
            return None
        codes.add(code)
    return codes.pop() if len(codes) == 1 else None


def workplace_of(job: dict[str, Any]) -> str | None:
    """workplaceType -> "remote" | "hybrid" | "onsite"; None when it is missing or
    unknown (isRemote is not used: it is also true for Hybrid)."""
    value = job.get("workplaceType")
    kind = re.sub(r"[^a-z]", "", value.lower()) if isinstance(value, str) else ""
    return kind if kind in ("remote", "hybrid", "onsite") else None


def remote_flag(job: dict[str, Any]) -> bool | None:
    workplace = job.get("workplaceType")
    if isinstance(workplace, str):
        kind = workplace.strip().lower().replace("-", "").replace("_", "")
        if kind == "remote":
            return True
        if kind in ("hybrid", "onsite"):
            return False
    flag = job.get("isRemote")
    return flag if isinstance(flag, bool) else None


def parse_jobs(payload: Any, slug: str, company: str | None) -> list[RawJob]:
    """RawJobs from one board's payload. Jobs marked isListed=false (reachable
    only by direct link) and entries without an id or title are skipped."""
    if not isinstance(payload, dict) or not isinstance(payload.get("jobs"), list):
        raise ValueError("unexpected Ashby board payload")
    jobs: list[RawJob] = []
    for item in payload["jobs"]:
        if not isinstance(item, dict) or item.get("isListed") is False:
            continue
        job_id = item.get("id")
        title = _clean(item.get("title"))
        if not job_id or not title:
            continue
        job_id = str(job_id)
        employment = _clean(item.get("employmentType")) or None
        jobs.append(
            RawJob(
                source="ats",
                source_id=f"ashby:{slug}:{job_id}",
                url=item.get("jobUrl") or f"{JOBS_HOST}/{quote(slug, safe='')}/{job_id}",
                title=title,
                company=company or slug,
                location=build_location(item),
                # Converting every description is slow on big boards (900+ jobs), so the
                # HTML is kept and converted in job_details, only for jobs that pass the
                # title rule. No extra request is made.
                description="",
                posted_at=parse_time(item.get("publishedAt")),
                apply_url=item.get("applyUrl") or None,
                is_remote=remote_flag(item),
                employment_type=employment,
                free_text=False,
                details_needed=True,
                extra={
                    "ats": "ashby", "slug": slug, "job_id": job_id,
                    "country": country_of(item), "workplace": workplace_of(item),
                    "html": item.get("descriptionHtml") or "",
                    "plain": item.get("descriptionPlain") or "",
                },
            )
        )
    return jobs


def fill_description(job: RawJob) -> RawJob:
    """Convert the kept description HTML (no network). A job without it (already
    filled) keeps the description it has."""
    if "html" in job.extra or "plain" in job.extra:
        text = html_to_text(job.extra.get("html")) or html_to_text(job.extra.get("plain"))
    else:
        text = job.description
    extra = {k: v for k, v in job.extra.items() if k not in ("html", "plain")}
    return dataclasses.replace(job, description=text, details_needed=False, extra=extra)


class AshbyClient(BoardClient):
    ats = "ashby"

    def list_jobs(self, ctx: FetchContext, slug: str, company: str | None) -> list[RawJob]:
        payload = ctx.get_json(f"{API}/{quote(slug, safe='')}")
        return parse_jobs(payload, slug, company)

    def job_details(self, ctx: FetchContext, job: RawJob) -> RawJob:
        return fill_description(job)

    def board_slugs_in(self, text: str) -> set[str]:
        return board_slugs_in_text(text)


CLIENT = AshbyClient
