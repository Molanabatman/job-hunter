"""Lever company boards through the public Postings API.

One request per board: GET https://api.lever.co/v0/postings/{slug}?mode=json
returns every open posting as a JSON list, with the full description already in
it, so no per-job request is ever needed. Converting every description is slow on
big boards, so the list keeps the raw description strings in extra and
fill_description (job_details) turns them into text, with no request, only for
jobs that pass the title rule (details_needed=True until then).

Checked against the live API on 14 Dec 2026:
- A posting has id, text (title), hostedUrl, applyUrl, createdAt (epoch
  milliseconds), workplaceType, country, categories {location, allLocations,
  commitment, team, department}, description / descriptionPlain (intro and body
  together), lists [{text, content}] (content is bare <li> items), additional /
  additionalPlain, and often salaryRange / salaryDescription.
- categories.allLocations repeats categories.location as its first entry and
  adds the others. Region limits such as "Remote - US" live in these strings.
- workplaceType is "remote", "hybrid", "onsite" or "unspecified". (The public
  docs say "on-site"; the live data says "onsite". Both are accepted.)
- Slugs are case-sensitive: an upper-case spelling of a lower-case slug is a 404.
- An unknown slug answers 404 with {"ok": false, ...}; an emptied board answers
  200 with []. There is no paging unless skip/limit are sent: the whole board
  comes back at once (a 300-posting board is about 6 MB, 0.3 MB gzipped, which
  httpx negotiates by itself).
- Lever also runs an EU instance (api.eu.lever.co, links on jobs.eu.lever.co).
  A board there answers 404 on the main host. list_jobs does NOT retry the EU
  host (that would double the requests); the 404 propagates to the caller.

Checked again on 23 Dec 2026 for country and workplace (two boards, 17 and 118
postings; 2 requests):
- workplaceType was "remote", "hybrid" or "onsite" on every posting. It gives
  extra["workplace"] ("on-site" counts as "onsite"); "unspecified", a missing
  value or anything else gives None.
- country is one upper-case ISO code per posting (or null: 4 of 118, among them
  a posting whose only location was a country name). There is no country per
  location: categories.location and allLocations are plain text.
- That one code belongs to the main location only. Postings with several
  locations in several countries ("London" and "Paris") and a worldwide one
  ("Anywhere", "Global Remote") still had a single code, so extra["country"] is
  set only when the posting has at most one location, and is None otherwise.
- Even a single location can be a whole region with one code: "Europe, Middle
  East, Africa, Asia Pacific" came with AT, "Europe and Canada" with GB. The code
  says where Lever files the posting, not always who may apply.
"""

from __future__ import annotations

import dataclasses
import re
from typing import Any
from urllib.parse import quote

from collector.sources.base import BoardClient, FetchContext, RawJob
from collector.text import html_to_text, parse_time

POSTINGS_URL = "https://api.lever.co/v0/postings/{slug}"

# The posting fields the description is built from, and the extra keys that hold
# them (as strings) between list_jobs and fill_description.
_RAW_TEXT = {
    "description": "raw_description",
    "descriptionPlain": "raw_description_plain",
    "additional": "raw_additional",
    "additionalPlain": "raw_additional_plain",
    "salaryDescription": "raw_salary",
    "salaryDescriptionPlain": "raw_salary_plain",
}
_RAW_LISTS = "raw_lists"
RAW_KEYS = (*_RAW_TEXT.values(), _RAW_LISTS)
_WORKPLACES = {"remote": "remote", "hybrid": "hybrid", "onsite": "onsite"}
_COUNTRY_CODE = re.compile(r"[A-Za-z]{2}")

# Board links in free text: the hosted board (main and EU) and the API itself.
# The host must not be glued to a longer name, and a slug is whatever follows
# the one fixed path part, so "v0" and "postings" are never taken for a slug.
_SLUG = r"([A-Za-z0-9][A-Za-z0-9_-]*)"
_BOARD_LINK = re.compile(
    r"(?<![A-Za-z0-9.-])"
    r"(?:jobs(?:\.eu)?\.lever\.co/|api(?:\.eu)?\.lever\.co/v0/postings/)" + _SLUG,
    re.IGNORECASE,
)
# First path words that are pages or placeholders, not companies.
_NOT_SLUGS = {
    "v0", "v1", "postings", "apply", "api", "jobs", "search", "embed", "static",
    "assets", "login", "careers", "privacy", "terms", "about",
    "company", "companyname", "company-name", "yourcompany", "your-company", "slug",
}
_REMOTE_WORD = re.compile(r"(?<!non-)(?<!non )\bremote\b", re.IGNORECASE)
# Lever list items often wrap their text in <p> or <div>; html_to_text would put
# the bullet on a line of its own. Drop that wrapper so "- text" stays together.
_LI_OPEN = re.compile(r"(<li\b[^>]*>)(?:\s*<(?:p|div)\b[^>]*>)+", re.IGNORECASE)
_LI_CLOSE = re.compile(r"(?:</(?:p|div)>\s*)+(</li>)", re.IGNORECASE)
_EMPTY_LI = re.compile(r"<li\b[^>]*>\s*</li>", re.IGNORECASE)
_EMPTY_BULLET = re.compile(r"^-[ ]*(?:\n|$)", re.MULTILINE)
_BLANKS_BEFORE_BULLET = re.compile(r"\n{2,}(?=- )")


def board_slugs_in(text: str) -> set[str]:
    """Lever board slugs named by links inside free text. Case is kept: the
    postings API is case-sensitive (checked live: OUTREACH 404, outreach 200)."""
    slugs: set[str] = set()
    for match in _BOARD_LINK.finditer(text or ""):
        slug = match.group(1).rstrip("-_")
        if len(slug) >= 2 and slug.lower() not in _NOT_SLUGS:
            slugs.add(slug)
    return slugs


def _clean(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _html_text(markup: str) -> str:
    """html_to_text, with each bullet on the line of its text, bullets packed, empty ones dropped."""
    markup = _LI_CLOSE.sub(r"\1", _LI_OPEN.sub(r"\1", _EMPTY_LI.sub("", markup)))
    text = _EMPTY_BULLET.sub("", html_to_text(markup))
    text = _BLANKS_BEFORE_BULLET.sub("\n", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _text(markup: Any, plain: Any) -> str:
    """Plain text of an HTML field, falling back to its Plain twin."""
    if isinstance(markup, str) and markup.strip():
        return _html_text(markup)
    if isinstance(plain, str):
        return plain.replace("\xa0", " ").strip()
    return ""


def build_description(posting: dict[str, Any]) -> str:
    """The whole posting as plain text: intro and body, each list section under
    its heading, the closing "additional" text, and the pay note."""
    parts = [_text(posting.get("description"), posting.get("descriptionPlain"))]
    for section in posting.get("lists") or []:
        if not isinstance(section, dict):
            continue
        heading = _html_text(_clean(section.get("text")))
        items = _html_text(_clean(section.get("content")))
        parts.append("\n".join(p for p in (heading, items) if p))
    parts.append(_text(posting.get("additional"), posting.get("additionalPlain")))
    parts.append(_text(posting.get("salaryDescription"), posting.get("salaryDescriptionPlain")))
    return "\n\n".join(p for p in parts if p)


def _str(value: Any) -> str:
    return value if isinstance(value, str) else ""


def raw_parts(posting: dict[str, Any]) -> dict[str, Any]:
    """The strings build_description reads, under the RAW_KEYS names: kept in
    extra so the text can be built later without the rest of the posting."""
    parts: dict[str, Any] = {key: _str(posting.get(field)) for field, key in _RAW_TEXT.items()}
    sections = posting.get("lists")
    parts[_RAW_LISTS] = [
        {"text": _str(s.get("text")), "content": _str(s.get("content"))}
        for s in (sections if isinstance(sections, list) else [])
        if isinstance(s, dict)
    ]
    return parts


def _location_list(categories: dict[str, Any]) -> list[str]:
    extra = categories.get("allLocations")
    if isinstance(extra, str):
        extra = [extra]
    parts: list[str] = []
    for value in [categories.get("location"), *(extra or [])]:
        value = _clean(value)
        if value and value.lower() not in {p.lower() for p in parts}:
            parts.append(value)
    return parts


def location_text(categories: dict[str, Any]) -> str | None:
    """categories.location plus every categories.allLocations entry, raw, no repeats."""
    return ", ".join(_location_list(categories)) or None


def country_of(posting: dict[str, Any], locations: list[str]) -> str | None:
    """The posting's ISO alpha-2 country when it has at most one location. Lever
    gives one code per posting, for its main location only, so with several
    locations it cannot say whether they all agree: None."""
    if len(locations) > 1:
        return None
    value = _clean(posting.get("country"))
    return value.upper() if _COUNTRY_CODE.fullmatch(value) else None


def workplace_of(workplace_type: Any) -> str | None:
    """workplaceType -> "remote" | "hybrid" | "onsite"; None for "unspecified",
    a missing value or anything unknown."""
    return _WORKPLACES.get(re.sub(r"[^a-z]", "", _clean(workplace_type).lower()))


def remote_flag(workplace_type: Any, location: str | None) -> bool | None:
    """True for a remote posting, False for an on-site one, None when unsure
    (hybrid, unspecified, or no signal)."""
    kind = re.sub(r"[^a-z]", "", _clean(workplace_type).lower())  # "on-site" -> "onsite"
    if kind == "remote" or (location and _REMOTE_WORD.search(location)):
        return True
    if kind == "onsite":
        return False
    return None


def parse_jobs(payload: Any, slug: str, company: str | None) -> list[RawJob]:
    """Turn the Postings API list into RawJobs. Raises ValueError when the
    answer is not a list (the API's error answers are objects)."""
    if not isinstance(payload, list):
        raise ValueError("unexpected Lever answer: not a list")
    jobs: list[RawJob] = []
    for posting in payload:
        if not isinstance(posting, dict):
            continue
        posting_id = _clean(posting.get("id"))
        title = _clean(posting.get("text"))
        if not posting_id or not title:
            continue  # cannot be keyed or shown
        categories = posting.get("categories")
        categories = categories if isinstance(categories, dict) else {}
        locations = _location_list(categories)
        location = ", ".join(locations) or None
        jobs.append(
            RawJob(
                source="ats",
                source_id=f"lever:{slug}:{posting_id}",
                url=_clean(posting.get("hostedUrl")) or f"https://jobs.lever.co/{slug}/{posting_id}",
                title=title,
                company=company or slug,
                location=location,
                description="",  # built by fill_description, only for jobs that pass the title rule
                posted_at=parse_time(posting.get("createdAt")),
                apply_url=_clean(posting.get("applyUrl")) or None,
                is_remote=remote_flag(posting.get("workplaceType"), location),
                employment_type=_clean(categories.get("commitment")) or None,
                free_text=False,
                details_needed=True,
                extra={
                    "ats": "lever", "slug": slug, "job_id": posting_id,
                    "country": country_of(posting, locations),
                    "workplace": workplace_of(posting.get("workplaceType")),
                    **raw_parts(posting),
                },
            )
        )
    return jobs


def fill_description(job: RawJob) -> RawJob:
    """Build the description from the kept raw strings (no network) and drop
    them from extra. A job without them keeps the description it has."""
    if any(key in job.extra for key in RAW_KEYS):
        posting = {field: job.extra.get(key) for field, key in _RAW_TEXT.items()}
        posting["lists"] = job.extra.get(_RAW_LISTS)
        text = build_description(posting)
    else:
        text = job.description
    extra = {k: v for k, v in job.extra.items() if k not in RAW_KEYS}
    return dataclasses.replace(job, description=text, details_needed=False, extra=extra)


class LeverClient(BoardClient):
    ats = "lever"

    def list_jobs(self, ctx: FetchContext, slug: str, company: str | None) -> list[RawJob]:
        payload = ctx.get_json(POSTINGS_URL.format(slug=quote(slug, safe="")), params={"mode": "json"})
        return parse_jobs(payload, slug, company)

    def job_details(self, ctx: FetchContext, job: RawJob) -> RawJob:
        return fill_description(job)

    def board_slugs_in(self, text: str) -> set[str]:
        return board_slugs_in(text)


CLIENT = LeverClient
