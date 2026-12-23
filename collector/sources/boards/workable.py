"""Workable company boards through the public job widget API.

One request per board:
GET https://apply.workable.com/api/v1/widget/accounts/{slug}?details=true
returns {"name", "description", "jobs": [...]} with every published job and
its whole description, so no per-job request is needed. Converting every
description is slow on big boards, so the list keeps the HTML
(details_needed=True) and job_details converts it, only for jobs that pass
the title rule, with no request.

Checked against the live API on 22 Dec 2026. Eleven requests to Workable,
about 5 seconds apart: the widget for six boards (153 jobs; one board
empty), two unknown slugs and one mixed-case slug, then one v3 list and one
job page. No 429 was seen at that pace.
- The answer has name (the company's own name for the board), description
  (board intro HTML, or null) and jobs. A job has title, shortcode (the public
  job ID, 10 upper-case hex characters), code (internal reference, "" or
  null), employment_type ("Full-time", "Contract", "Temporary", "Part-time"
  or ""), telecommuting (bool), department, function, industry, education,
  experience, url and shortlink (both https://apply.workable.com/j/{shortcode}),
  application_url (that plus /apply), published_on and created_at (dates
  only, "YYYY-MM-DD"), country (a name), city, state, locations
  [{country, countryCode, city, region, hidden}] and description (HTML).
- description already holds the whole posting: it runs on through what the
  job page shows as its Requirements and Benefits sections. No separate
  requirements or benefits keys were seen; they are read too if they appear.
- telecommuting is the only workplace signal. It is true for remote jobs and
  false for BOTH hybrid and on-site ones: the v3 list (POST
  /api/v3/accounts/{slug}/jobs) said workplace "hybrid" for one false job and
  "on_site" for another on the same board. So true gives workplace "remote"
  and is_remote True; false gives workplace None and is_remote None. The v3
  list is not used: it has no description and FetchContext only offers GET.
  If a workplace key ever appears in the widget, it wins over telecommuting.
- published_on is what the job page shows as "Posted". It is a date, so
  posted_at is midnight UTC of that day. It can be far later than created_at
  (one job: created 2025-04-22, published 2026-12-08), so a republished job
  reads as new; the widget has nothing older that marks first publication.
  created_at is used only when published_on is missing, because a job is
  often created days before it is published.
- A location with hidden=true still shows its country on the job page
  ("France (Remote)"); only the city is blank. Hidden locations are kept.
- Every job seen had one locations entry and no shortcode came twice. Another
  open scraper reports jobs repeated once per location, so rows sharing a
  shortcode are merged into one job here.
- No paging: the whole board comes in one answer (136 jobs: 768 KB, 125 KB
  gzipped, 1.5 s) and there is no page token, so there is nothing to follow.
  The cap is therefore one request per board.
- An unknown slug answers 404 with the text "Not Found"; an empty board
  answers 200 with {"name": ..., "description": null, "jobs": []}.
- Slugs are lower-case and case-sensitive (HuggingFace 404, huggingface 200;
  all 4754 slugs in the open kalil0321/ats-scrapers list match [a-z0-9-]).
  board_slugs_in returns them lower-case; list_jobs uses the slug as given.
"""

from __future__ import annotations

import dataclasses
import re
from typing import Any
from urllib.parse import quote

from collector.sources.base import BoardClient, FetchContext, RawJob
from collector.text import html_to_text, parse_time

WIDGET_URL = "https://apply.workable.com/api/v1/widget/accounts/{slug}"
JOBS_HOST = "https://apply.workable.com"

# Board links in free text. The host must not be glued to a longer name
# (nor follow an "@": no e-mail addresses), and the slug must end the path part.
_SLUG = r"([A-Za-z0-9][A-Za-z0-9-]*)"
_PATH_LINK = re.compile(
    r"(?<![A-Za-z0-9.@-])"
    r"(?:apply\.workable\.com/(?:api/v\d+/(?:widget/)?accounts/)?"
    r"|(?:www\.)?workable\.com/api/accounts/)"
    + _SLUG + r"(?![A-Za-z0-9_-])",
    re.IGNORECASE,
)
# The old board address, {slug}.workable.com. A dot after it may end a
# sentence, but must not start a longer host (acme.workable.com.evil.example).
_SUBDOMAIN_LINK = re.compile(
    r"(?<![A-Za-z0-9.@-])([A-Za-z0-9][A-Za-z0-9-]{0,62})\.workable\.com"
    r"(?![A-Za-z0-9-]|\.[A-Za-z0-9])",
    re.IGNORECASE,
)
# First path words and subdomains that are Workable's own pages, not boards.
# ("careers" is left out on purpose: it is Workable's own company board.)
_NOT_SLUGS = {
    "api", "j", "jobs", "widget", "accounts", "embed", "static", "assets", "cdn",
    "login", "signin", "sign-in", "signup", "oauth", "privacy", "terms", "sitemap",
    "www", "apply", "app", "help", "resources", "blog", "status", "developers",
    "marketplace", "id", "my", "mail", "email", "support", "docs", "workable",
    "slug", "company", "companyname", "company-name", "yourcompany", "your-company",
}
_COUNTRY_CODE = re.compile(r"[A-Z]{2}")
_HTML_KEYS = ("description", "requirements", "benefits")
_HTML_ROWS = "html_rows"  # extra key: each row's HTML fields, until fill_description
_WORKPLACE_KINDS = {"remote", "hybrid", "onsite"}
_REMOTE_BY_WORKPLACE: dict[str | None, bool] = {"remote": True, "onsite": False}  # hybrid, None: unsure


def board_slugs_in(text: str) -> set[str]:
    """Workable board slugs named by links inside free text, lower-case (the
    widget API is case-sensitive and every known slug is lower-case)."""
    slugs: set[str] = set()
    for pattern in (_PATH_LINK, _SUBDOMAIN_LINK):
        for match in pattern.finditer(text or ""):
            slug = match.group(1).rstrip("-").lower()
            if len(slug) >= 2 and slug not in _NOT_SLUGS:
                slugs.add(slug)
    return slugs


def _clean(value: Any) -> str:
    return " ".join(value.split()) if isinstance(value, str) else ""


def _places(item: dict[str, Any]) -> list[dict[str, Any]]:
    """The job's location entries. The flat city/state/country fields repeat
    the first entry and are used only when the locations list is missing."""
    places = item.get("locations")
    if isinstance(places, list):
        found = [p for p in places if isinstance(p, dict)]
        if found:
            return found
    return [{"city": item.get("city"), "region": item.get("state"), "country": item.get("country")}]


def place_text(place: dict[str, Any]) -> str:
    """"City, Region, Country" without blanks or repeats ("New York, New York,
    United States" becomes "New York, United States")."""
    parts: list[str] = []
    for value in (place.get("city"), place.get("region"), place.get("country")):
        value = _clean(value)
        if value and value.lower() not in {p.lower() for p in parts}:
            parts.append(value)
    return ", ".join(parts)


def place_country(place: dict[str, Any]) -> str | None:
    code = _clean(place.get("countryCode")).upper()
    return code if _COUNTRY_CODE.fullmatch(code) else None


def row_workplace(item: dict[str, Any]) -> str | None:
    """"remote", "hybrid", "onsite" or None, from structured fields only."""
    raw = item.get("workplace")
    if isinstance(raw, str):
        kind = re.sub(r"[^a-z]", "", raw.lower())  # "on_site" -> "onsite"
        if kind in _WORKPLACE_KINDS:
            return kind
    if item.get("telecommuting") is True:
        return "remote"
    return None  # false means hybrid or on-site: the widget does not say which


def build_description(item: dict[str, Any]) -> str:
    parts: list[str] = []
    for key in _HTML_KEYS:
        value = item.get(key)
        text = html_to_text(value) if isinstance(value, str) else ""
        if text and text not in parts:
            parts.append(text)
    return "\n\n".join(parts)


def _first(rows: list[dict[str, Any]], key: str) -> str:
    for row in rows:
        value = _clean(row.get(key))
        if value:
            return value
    return ""


def _build_job(rows: list[dict[str, Any]], shortcode: str, slug: str, company: str) -> RawJob:
    """One RawJob from every row that carries this shortcode (normally one)."""
    places = [place for row in rows for place in _places(row)]
    texts: list[str] = []
    for place in places:
        text = place_text(place)
        if text and text.lower() not in {t.lower() for t in texts}:
            texts.append(text)
    codes = {place_country(place) for place in places}
    country = codes.pop() if len(codes) == 1 else None  # one country, stated on every entry

    kinds = {row_workplace(row) for row in rows}
    workplace = kinds.pop() if len(kinds) == 1 else None  # rows that disagree: unsure
    # Converting every description is slow on big boards, so only the HTML fields
    # are kept here; fill_description converts them for jobs that pass the title rule.
    html_rows: list[dict[str, str]] = []
    for row in rows:
        fields = {key: row[key] for key in _HTML_KEYS if isinstance(row.get(key), str)}
        if fields and fields not in html_rows:
            html_rows.append(fields)
    first = rows[0]
    posted_at = parse_time(_clean(first.get("published_on"))) or parse_time(_clean(first.get("created_at")))
    url = (_clean(first.get("url")) or _clean(first.get("shortlink"))
           or f"{JOBS_HOST}/{quote(slug, safe='')}/j/{quote(shortcode, safe='')}/")
    return RawJob(
        source="ats",
        source_id=f"workable:{slug}:{shortcode}",
        url=url,
        title=_clean(first.get("title")),
        company=company,
        location=", ".join(texts) or None,
        description="",
        posted_at=posted_at,
        apply_url=_first(rows, "application_url") or None,
        is_remote=_REMOTE_BY_WORKPLACE.get(workplace),
        employment_type=_first(rows, "employment_type") or None,
        free_text=False,
        details_needed=True,
        extra={"ats": "workable", "slug": slug, "job_id": shortcode,
               "country": country, "workplace": workplace, _HTML_ROWS: html_rows},
    )


def fill_description(job: RawJob) -> RawJob:
    """Convert the kept HTML (no network): the first row that gives any text
    wins, as one job's rows normally repeat the same posting. A job with no kept
    HTML keeps its description."""
    if _HTML_ROWS not in job.extra:
        return dataclasses.replace(job, details_needed=False)
    rows = job.extra[_HTML_ROWS]
    rows = [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []
    text = next((t for t in (build_description(row) for row in rows) if t), "")
    extra = {k: v for k, v in job.extra.items() if k != _HTML_ROWS}
    return dataclasses.replace(job, description=text, details_needed=False, extra=extra)


def parse_jobs(payload: Any, slug: str, company: str | None) -> list[RawJob]:
    """RawJobs from one widget answer. Raises ValueError when the answer is not
    an object with a jobs list. Rows without a shortcode or title are skipped;
    rows that share a shortcode become one job."""
    if not isinstance(payload, dict) or not isinstance(payload.get("jobs"), list):
        raise ValueError("unexpected Workable widget answer")
    owner = company or _clean(payload.get("name")) or slug
    groups: dict[str, list[dict[str, Any]]] = {}
    for item in payload["jobs"]:
        if not isinstance(item, dict):
            continue
        shortcode = _clean(item.get("shortcode"))
        if not shortcode or not _clean(item.get("title")):
            continue  # cannot be keyed or shown
        groups.setdefault(shortcode, []).append(item)
    return [_build_job(rows, shortcode, slug, owner) for shortcode, rows in groups.items()]


class WorkableClient(BoardClient):
    ats = "workable"
    # Workable limits callers by count, not by speed. In the pilot of 22 Dec 2026 it answered
    # about 40 boards after 5 quiet minutes and then "too many requests" (55 of 64 rounds),
    # and the same at one request every 1.5 seconds: about 40 answers, refilled at about 8 a
    # minute. So a run asks 30 boards at most, one at a time.
    at_once = 1
    gap_seconds = 1.0
    max_per_run = 30

    def list_jobs(self, ctx: FetchContext, slug: str, company: str | None) -> list[RawJob]:
        payload = ctx.get_json(WIDGET_URL.format(slug=quote(slug, safe="")), params={"details": "true"})
        return parse_jobs(payload, slug, company)

    def job_details(self, ctx: FetchContext, job: RawJob) -> RawJob:
        return fill_description(job)

    def board_slugs_in(self, text: str) -> set[str]:
        return board_slugs_in(text)


CLIENT = WorkableClient
