"""Breezy HR company boards through the public careers-portal JSON.

One request per board: GET https://{slug}.breezy.hr/json?verbose=true returns
every published position as a JSON list. verbose=true adds each position's
description (HTML), so no per-job request is needed. Converting every
description is slow on big boards, so the list keeps the HTML and the salary
text (details_needed=True) and job_details converts them, only for jobs that
pass the title rule, with no request.

Checked against the live service on 22 Dec 2026 (six requests: three boards
with jobs, 148 positions in all; one empty board; one closed board; one
made-up slug):
- A position has id (12 or 14 hex characters), friendly_id ("{id}-{title
  words}"), name (the title), url (https://{slug}.breezy.hr/p/{friendly_id}),
  published_date (ISO 8601 in UTC with milliseconds and "Z"), type {id, name},
  location, locations, department ("" or null when unset), salary (free text
  such as "€57,000 – €100,000 / year", or ""), company {name, logo_url,
  friendly_id, isMultipleLocationsEnabled} and, with verbose=true, description.
  There is no apply link: candidates apply on the job page itself.
- location is the primary place: {id, name ("Austin, TX", "Munich, DE",
  "Portugal"), country {id, name}, state {id, name}, city, primary, is_remote,
  remote_details {value, label}, and sometimes streetAddress, job_id,
  isOtherSelected}. country.id is an ISO 3166 alpha-2 code in upper case.
  locations lists every place of the job, the primary one included (not always
  first). On every job seen, all places carried the same remote fields.
- remote_details.value was "remote" (label "Fully remote, no location
  restrictions"), "remote-location" ("Fully remote, within chosen location(s)")
  or "hybrid". It is missing on in-person jobs, which have is_remote false.
  is_remote is true for hybrid jobs too, and one hybrid job had is_remote
  false, so remote_details decides and is_remote counts only when it is absent.
  is_remote true with no remote_details was never seen; it is read as unsure.
- "No location restrictions" is not reliable on its own: one such job named its
  single country five times in its text, and another board posts the same
  remote role once per country. So extra["country"] comes from the places for
  every kind of workplace. A job whose places span several countries has no
  single country (None).
- Names follow the job's language: type.name ("Tempo integral"), country.name
  ("Estados Unidos") and remote_details.label can be Portuguese, so country and
  workplace are read only from ids and values. type.name is kept as the raw
  employment type.
- An unknown or closed board answers 404 with an HTML page ("Career portal not
  found"); an empty board answers 200 with []. There is no paging: a
  122-position board came back whole (145 kB, brotli). No rate-limit headers
  and no bot check at this volume.
- Descriptions come from a rich-text editor that wraps each nested list in an
  <li> of its own. That item has no text, which would leave a bare "-" line;
  those lines are dropped.
"""

from __future__ import annotations

import dataclasses
import re
from typing import Any

from collector.sources.base import BoardClient, FetchContext, RawJob
from collector.text import html_to_text, parse_time

BOARD_URL = "https://{slug}.breezy.hr/json"
JOB_URL = "https://{slug}.breezy.hr/p/{job}"

# A board slug is the one host label in front of breezy.hr.
_LABEL = r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
_VALID_SLUG = re.compile(_LABEL)
# The label must not be glued to a longer name or be part of an email address,
# and "breezy.hr" must end the host name (a sentence's full stop may follow).
_BOARD_LINK = re.compile(
    r"(?<![A-Za-z0-9._@-])(" + _LABEL + r")\.breezy\.hr(?![A-Za-z0-9-]|\.[A-Za-z0-9])",
    re.IGNORECASE,
)
# Breezy's own service and marketing hosts, never a company board.
_NOT_SLUGS = {
    "www", "app", "api", "developer", "developers", "support", "help", "blog",
    "assets", "assets-cdn", "attachments-cdn", "cdn", "static", "status", "mail",
    "email", "marketing", "docs", "community", "academy", "partners", "auth",
    "login", "sso", "admin", "dashboard", "my", "go", "info", "careers", "jobs",
}

_REMOTE_VALUES = {"remote", "remotelocation"}  # punctuation removed: "remote-location"
_HYBRID_VALUES = {"hybrid"}
_ONSITE_VALUES = {"onsite", "inperson", "inoffice", "notremote"}

_BARE_BULLET = re.compile(r"^-[ ]*(?:\n|$)", re.MULTILINE)
_BLANKS_BEFORE_BULLET = re.compile(r"\n{2,}(?=- )")
_COUNTRY_CODE = re.compile(r"[A-Za-z]{2}")
_RAW_KEYS = ("html", "salary")  # extra keys holding the raw text until fill_description


def board_slugs_in(text: str) -> set[str]:
    """Breezy board slugs named by {slug}.breezy.hr links inside free text.
    Host names ignore case, so slugs come back in lower case."""
    slugs: set[str] = set()
    for match in _BOARD_LINK.finditer(text or ""):
        slug = match.group(1).lower()
        if len(slug) >= 2 and slug not in _NOT_SLUGS:
            slugs.add(slug)
    return slugs


def _clean(value: Any) -> str:
    return " ".join(value.split()) if isinstance(value, str) else ""


def _places(position: dict[str, Any]) -> list[dict[str, Any]]:
    """The primary place first, then the other places in board order."""
    places: list[dict[str, Any]] = []
    primary = position.get("location")
    if isinstance(primary, dict):
        places.append(primary)
    others = position.get("locations")
    for place in others if isinstance(others, list) else []:
        if isinstance(place, dict) and place is not primary:
            places.append(place)
    if not isinstance(primary, dict):
        # No top-level location: the place flagged primary goes first.
        places.sort(key=lambda place: place.get("primary") is not True)
    return places


def _name_part(value: Any) -> str:
    if isinstance(value, dict):
        return _clean(value.get("name")) or _clean(value.get("id"))
    return _clean(value)


def _place_name(place: dict[str, Any]) -> str:
    name = _clean(place.get("name"))
    if name:
        return name
    parts = [_clean(place.get("city")), _name_part(place.get("state")), _name_part(place.get("country"))]
    return ", ".join(p for p in parts if p)


def location_text(places: list[dict[str, Any]]) -> str | None:
    """Every place name, primary first, no repeats (case ignored)."""
    names: list[str] = []
    for place in places:
        name = _place_name(place)
        if name and name.lower() not in {n.lower() for n in names}:
            names.append(name)
    return ", ".join(names) or None


def country_code(places: list[dict[str, Any]]) -> str | None:
    """The ISO alpha-2 code shared by every place that states one; None when no
    place states one or the places span several countries."""
    codes: set[str] = set()
    for place in places:
        country = place.get("country")
        code = country.get("id") if isinstance(country, dict) else None
        if isinstance(code, str) and _COUNTRY_CODE.fullmatch(code.strip()):
            codes.add(code.strip().upper())
    return codes.pop() if len(codes) == 1 else None


def workplace_kind(place: dict[str, Any] | None) -> str | None:
    """"remote", "hybrid" or "onsite" from the primary place's remote fields;
    None when they do not say."""
    if not isinstance(place, dict):
        return None
    details = place.get("remote_details")
    if details is not None:
        value = details.get("value") if isinstance(details, dict) else details
        kind = re.sub(r"[^a-z]", "", value.lower()) if isinstance(value, str) else ""
        if kind in _REMOTE_VALUES:
            return "remote"
        if kind in _HYBRID_VALUES:
            return "hybrid"
        if kind in _ONSITE_VALUES:
            return "onsite"
        return None  # details we cannot read, or a value not seen live: do not guess
    if place.get("is_remote") is False:
        return "onsite"  # in-person jobs carry is_remote false and no remote_details
    return None  # is_remote true without details (hybrid jobs set it too), or missing


def remote_flag(workplace: str | None) -> bool | None:
    if workplace == "remote":
        return True
    if workplace == "onsite":
        return False
    return None  # hybrid or unknown


def employment_text(kind: Any) -> str | None:
    if isinstance(kind, dict):
        return _clean(kind.get("name")) or _clean(kind.get("id")) or None
    return _clean(kind) or None


def description_text(markup: Any, salary: Any) -> str:
    """The description as plain text, with bare bullets dropped and bullets
    packed, then the salary line when the board gives one."""
    text = html_to_text(markup if isinstance(markup, str) else "")
    text = _BLANKS_BEFORE_BULLET.sub("\n", _BARE_BULLET.sub("", text))
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    pay = _clean(salary)
    if pay and pay not in text:
        text = f"{text}\n\nSalary: {pay}" if text else f"Salary: {pay}"
    return text


def _job_url(position: dict[str, Any], slug: str, job_id: str) -> str:
    url = _clean(position.get("url"))
    if url.lower().startswith(("https://", "http://")):
        return url
    return JOB_URL.format(slug=slug, job=_clean(position.get("friendly_id")) or job_id)


def parse_jobs(payload: Any, slug: str, company: str | None) -> list[RawJob]:
    """Turn one board's JSON list into RawJobs. Positions without an id or title
    are skipped. Raises ValueError when the answer is not a list, or when it
    lists positions but none of them can be read (the format has changed)."""
    if not isinstance(payload, list):
        raise ValueError("unexpected Breezy answer: not a list")
    jobs: list[RawJob] = []
    for position in payload:
        if not isinstance(position, dict):
            continue
        raw_id = position.get("id")
        if isinstance(raw_id, str):
            job_id = _clean(raw_id)
        elif isinstance(raw_id, int) and not isinstance(raw_id, bool):
            job_id = str(raw_id)
        else:
            job_id = ""
        title = _clean(position.get("name"))
        if not job_id or not title:
            continue  # cannot be keyed or shown
        places = _places(position)
        workplace = workplace_kind(places[0] if places else None)
        board = position.get("company")
        board_name = _clean(board.get("name")) if isinstance(board, dict) else ""
        markup, salary = position.get("description"), position.get("salary")
        jobs.append(
            RawJob(
                source="ats",
                source_id=f"breezy:{slug}:{job_id}",
                url=_job_url(position, slug, job_id),
                title=title,
                company=company or board_name or slug,
                location=location_text(places),
                # Converting every description is slow on big boards, so the HTML and
                # the salary text are kept; fill_description converts them for jobs
                # that pass the title rule.
                description="",
                posted_at=parse_time(position.get("published_date")),
                apply_url=None,  # the list gives no apply link
                is_remote=remote_flag(workplace),
                employment_type=employment_text(position.get("type")),
                free_text=False,
                details_needed=True,
                extra={
                    "ats": "breezy",
                    "slug": slug,
                    "job_id": job_id,
                    "country": country_code(places),
                    "workplace": workplace,
                    "html": markup if isinstance(markup, str) else "",
                    "salary": salary if isinstance(salary, str) else "",
                },
            )
        )
    if payload and not jobs:
        raise ValueError("unexpected Breezy answer: no readable position")
    return jobs


def fill_description(job: RawJob) -> RawJob:
    """Convert the kept HTML and salary text (no network). A job with nothing
    kept keeps its description."""
    if not any(key in job.extra for key in _RAW_KEYS):
        return dataclasses.replace(job, details_needed=False)
    text = description_text(job.extra.get("html"), job.extra.get("salary"))
    extra = {k: v for k, v in job.extra.items() if k not in _RAW_KEYS}
    return dataclasses.replace(job, description=text, details_needed=False, extra=extra)


class BreezyClient(BoardClient):
    ats = "breezy"

    def list_jobs(self, ctx: FetchContext, slug: str, company: str | None) -> list[RawJob]:
        # The slug becomes a host name: anything but one DNS label could point
        # the request at another host, so it is refused before any request.
        if not isinstance(slug, str) or not _VALID_SLUG.fullmatch(slug):
            raise ValueError("not a Breezy board slug")
        payload = ctx.get_json(BOARD_URL.format(slug=slug), params={"verbose": "true"})
        return parse_jobs(payload, slug, company)

    def job_details(self, ctx: FetchContext, job: RawJob) -> RawJob:
        return fill_description(job)

    def board_slugs_in(self, text: str) -> set[str]:
        return board_slugs_in(text)


CLIENT = BreezyClient
