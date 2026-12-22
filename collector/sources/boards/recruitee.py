"""Recruitee company boards through the public Careers Site API.

One request per board: GET https://{slug}.recruitee.com/api/offers/ returns
{"offers": [...]}, every published offer with its description and requirements
already in it, so no per-job request is ever needed. Converting every
description is slow on big boards, so the list keeps the HTML
(details_needed=True) and job_details converts it, only for jobs that pass the
title rule, with no request.

Checked against the live API on 22 Dec 2026 (six boards of 0 to 24 offers, 56 in
all, plus one unknown slug; 8 API requests):
- The answer has one key, "offers". An offer has id (int), guid, slug, title,
  company_name, status ("published"), description and requirements (HTML, two
  separate fields; requirements may be ""), careers_url and careers_apply_url,
  published_at / created_at / updated_at, location, city, state_name, country,
  country_code, locations [{name, city, state, country, country_code, ...}],
  remote / hybrid / on_site (booleans), employment_type_code ("fulltime_permanent",
  "contract", "parttime_fixed_term", ...), department, tags, salary {min, max,
  period, currency}, open_questions, translations and mailbox_email.
- Times read "2026-12-15 10:26:39 UTC", which is not ISO 8601, so the " UTC"
  ending is rewritten before parse_time. published_at is the only publication
  time; there is no separate first-publication field (on one board it was weeks
  after created_at, so a re-published offer may show its newer date).
- careers_url / careers_apply_url point at the company's own careers domain when
  it has one (careers.<company>.com/o/<offer-slug>), else at
  {slug}.recruitee.com/o/<offer-slug>. The API itself never redirects there.
- location is one display string: "City, State, Country" of the first location,
  or "Remote job" when remote is set. The country of a remote offer lives only in
  country_code and locations. locations lists every place; city, country and
  country_code at the top repeat only the first. A remote offer open in several
  countries lists each of them (one board listed 27), so extra["country"] is set
  only when every structured country code agrees, and is None otherwise. No field
  says whether a remote offer's single country is a hiring limit or just the
  office the offer is filed under.
- The three workplace flags are not exclusive: remote+hybrid and hybrid+on_site
  were both seen, and all three false is allowed. One flag set gives that
  workplace; none or several give workplace None and is_remote None.
- tags can hold recruiters' first names; open_questions and mailbox_email are the
  board's own. None of them is copied.
- An unknown slug answers 404 with {"error": "Not Found"}; an empty board answers
  200 with {"offers": []}. There is no paging: limit and page are ignored and the
  whole board comes back (the docs list only department and tag filters). No
  rate-limit headers were sent; answers came gzipped in under a second.
- Slugs are subdomains (DNS labels: letters, digits, hyphens; the open list of
  ~3400 boards is all lower case). Host names ignore case, so links are read
  lower-cased. A slug that is not a plain label is refused before any request,
  since it becomes part of the host name.
"""

from __future__ import annotations

import dataclasses
import re
import unicodedata
from typing import Any
from urllib.parse import quote

from collector.sources.base import BoardClient, FetchContext, RawJob
from collector.text import html_to_text, parse_time

OFFERS_URL = "https://{slug}.recruitee.com/api/offers/"
BOARD_URL = "https://{slug}.recruitee.com"

_LABEL = r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
_VALID_SLUG = re.compile(_LABEL)
# {slug}.recruitee.com in free text. The slug must not be glued to a longer host
# name (www.acme.recruitee.com is not a board), and the host must end at
# ".com" (acme.recruitee.com.evil.example and acme.recruitee.company do not count).
_BOARD_LINK = re.compile(
    r"(?<![A-Za-z0-9.-])(" + _LABEL + r")\.recruitee\.com(?![A-Za-z0-9-]|\.[A-Za-z0-9])",
    re.IGNORECASE,
)
# Recruitee's own service hosts and documentation placeholders, not company boards.
_NOT_SLUGS = {
    "www", "api", "app", "apps", "docs", "support", "help", "blog", "status",
    "careers", "jobs", "recruitee", "mail", "email", "cdn", "static", "assets",
    "developer", "developers", "partners", "marketplace", "academy", "community",
    "login", "auth", "sso", "demo", "info", "news", "press", "feedback", "integrations",
    "company", "companyname", "company-name", "yourcompany", "your-company",
    "mycompany", "my-company", "slug", "subdomain", "example",
}
MAX_LOCATIONS = 12     # entries of an offer's "locations" list that are read
_COUNTRY_CODE = re.compile(r"[A-Za-z]{2}")
_FLAGS = (("remote", "remote"), ("hybrid", "hybrid"), ("on_site", "onsite"))
# extra keys holding the offer's HTML until fill_description, and the offer field each comes from.
_HTML_KEYS = (("html", "description"), ("requirements_html", "requirements"))


def board_slugs_in(text: str) -> set[str]:
    """Recruitee board slugs named by {slug}.recruitee.com links in free text,
    lower-cased. Boards on a company's own careers domain cannot be recognised."""
    found: set[str] = set()
    for match in _BOARD_LINK.finditer(text or ""):
        slug = match.group(1).lower()
        if slug not in _NOT_SLUGS:
            found.add(slug)
    return found


def _clean(value: Any) -> str:
    return " ".join(value.split()) if isinstance(value, str) else ""


def _link(value: Any) -> str:
    value = _clean(value)
    return value if value.lower().startswith(("https://", "http://")) else ""


def _fold(text: str) -> str:
    """Lower case without accents, for comparing place names ("İstanbul" = "Istanbul")."""
    decomposed = unicodedata.normalize("NFKD", text)
    return " ".join("".join(ch for ch in decomposed if not unicodedata.combining(ch)).casefold().split())


def _names(text: str, place: str) -> bool:
    """True when text names place as whole words."""
    place = _fold(place)
    return bool(place) and re.search(r"(?<!\w)" + re.escape(place) + r"(?!\w)", _fold(text)) is not None


def parse_recruitee_time(value: Any):
    """A UTC datetime from Recruitee's "YYYY-MM-DD HH:MM:SS UTC" (ISO also accepted)."""
    if isinstance(value, str):
        raw = value.strip()
        if raw[-4:].upper() == " UTC":
            raw = raw[:-4].rstrip() + "+00:00"
        return parse_time(raw)
    return parse_time(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def build_description(offer: dict[str, Any]) -> str:
    """The description, then the requirements (a separate field), as plain text."""
    parts = []
    for key in ("description", "requirements"):
        value = offer.get(key)
        parts.append(html_to_text(value) if isinstance(value, str) else "")
    return "\n\n".join(p for p in parts if p)


def build_location(offer: dict[str, Any]) -> str | None:
    """The board's location text, then each entry of locations it does not
    already name ("City, Country"), so every place and region limit survives."""
    parts: list[str] = []
    top = _clean(offer.get("location"))
    if top:
        parts.append(top)
    entries = offer.get("locations")
    listed = [entry for entry in (entries if isinstance(entries, list) else []) if isinstance(entry, dict)]
    # A few boards list thousands of places on every offer; comparing each with all the
    # ones before it took minutes on one such board (22 Dec 2026). The first ones are enough.
    for entry in listed[:MAX_LOCATIONS]:
        name, city, country = (_clean(entry.get(k)) for k in ("name", "city", "country"))
        label = name or city or country
        if not label:
            continue
        so_far = ", ".join(parts)
        places = [p for p in (name, city) if p] or [country]
        if any(_names(so_far, p) for p in places) and (not country or _names(so_far, country)):
            continue  # e.g. "Mexico City" after "Mexico, Ciudad de México, Mexico"
        if country and not _names(label, country):
            label = f"{label}, {country}"
        parts.append(label)
    if not parts:  # no display text and no entries: the top-level place fields
        for key in ("city", "state_name", "country"):
            value = _clean(offer.get(key))
            if value and not any(_names(p, value) for p in parts):
                parts.append(value)
    return ", ".join(parts) or None


def country_code(offer: dict[str, Any]) -> str | None:
    """The ISO alpha-2 code when every structured country code of the offer
    agrees; None when there is none or when they name several countries."""
    entries = offer.get("locations")
    values = [offer.get("country_code")]
    values += [e.get("country_code") for e in (entries if isinstance(entries, list) else []) if isinstance(e, dict)]
    codes = {v.strip().upper() for v in values if isinstance(v, str) and _COUNTRY_CODE.fullmatch(v.strip())}
    return codes.pop() if len(codes) == 1 else None


def workplace(offer: dict[str, Any]) -> str | None:
    """"remote", "hybrid" or "onsite" when exactly one flag is true; None when
    none or several are."""
    set_flags = [name for key, name in _FLAGS if offer.get(key) is True]
    return set_flags[0] if len(set_flags) == 1 else None


def remote_flag(kind: str | None) -> bool | None:
    if kind == "remote":
        return True
    if kind == "onsite":
        return False
    return None  # hybrid, mixed or unknown


def _job_id(value: Any) -> str:
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        return ""
    return str(value).strip()


def parse_jobs(payload: Any, slug: str, company: str | None) -> list[RawJob]:
    """Turn the offers list into RawJobs. Raises ValueError when the answer is
    not {"offers": [...]}. Offers without an id or title, or with a status other
    than "published", are skipped."""
    if not isinstance(payload, dict) or not isinstance(payload.get("offers"), list):
        raise ValueError("unexpected Recruitee answer: no offers list")
    board = BOARD_URL.format(slug=slug.lower())
    jobs: list[RawJob] = []
    for offer in payload["offers"]:
        if not isinstance(offer, dict):
            continue
        job_id = _job_id(offer.get("id"))
        title = _clean(offer.get("title"))
        if not job_id or not title:
            continue  # cannot be keyed or shown
        status = offer.get("status")
        if isinstance(status, str) and status.strip() and status.strip().lower() != "published":
            continue
        offer_slug = _clean(offer.get("slug"))
        url = _link(offer.get("careers_url")) or (
            f"{board}/o/{quote(offer_slug, safe='')}" if offer_slug else f"{board}/"
        )
        kind = workplace(offer)
        # Converting every description is slow on big boards, so only the HTML is
        # kept here; fill_description converts it for jobs that pass the title rule.
        html = {key: offer[field] if isinstance(offer.get(field), str) else "" for key, field in _HTML_KEYS}
        jobs.append(
            RawJob(
                source="ats",
                source_id=f"recruitee:{slug}:{job_id}",
                url=url,
                title=title,
                company=company or _clean(offer.get("company_name")) or slug,
                location=build_location(offer),
                description="",
                posted_at=parse_recruitee_time(offer.get("published_at")),
                apply_url=_link(offer.get("careers_apply_url")) or None,
                is_remote=remote_flag(kind),
                employment_type=_clean(offer.get("employment_type_code")) or None,
                free_text=False,
                details_needed=True,
                extra={
                    "ats": "recruitee", "slug": slug, "job_id": job_id,
                    "country": country_code(offer), "workplace": kind, **html,
                },
            )
        )
    return jobs


def fill_description(job: RawJob) -> RawJob:
    """Convert the kept HTML (no network). A job with no kept HTML keeps its description."""
    if not any(key in job.extra for key, _ in _HTML_KEYS):
        return dataclasses.replace(job, details_needed=False)
    text = build_description({field: job.extra.get(key) for key, field in _HTML_KEYS})
    extra = {k: v for k, v in job.extra.items() if k not in dict(_HTML_KEYS)}
    return dataclasses.replace(job, description=text, details_needed=False, extra=extra)


class RecruiteeClient(BoardClient):
    ats = "recruitee"

    def list_jobs(self, ctx: FetchContext, slug: str, company: str | None) -> list[RawJob]:
        if not isinstance(slug, str) or not _VALID_SLUG.fullmatch(slug):
            raise ValueError("not a Recruitee board slug")
        payload = ctx.get_json(OFFERS_URL.format(slug=slug.lower()))
        return parse_jobs(payload, slug, company)

    def job_details(self, ctx: FetchContext, job: RawJob) -> RawJob:
        return fill_description(job)

    def board_slugs_in(self, text: str) -> set[str]:
        return board_slugs_in(text)


CLIENT = RecruiteeClient
