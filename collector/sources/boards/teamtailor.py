"""Teamtailor company boards through each career site's public RSS feed.

One request per board: GET https://{slug}.teamtailor.com/jobs.rss?per_page=1000
returns the board's open jobs with the full description in each item, so no
per-job request is needed. Converting every description is slow on big boards,
so the list keeps the HTML (details_needed=True) and job_details converts it,
only for jobs that pass the title rule, with no request.

Checked against the live feeds on 22 Dec 2026 (12 requests, 6 boards):
- Shape: <rss version="2.0" xmlns:tt="https://teamtailor.com/locations">, one
  <channel> with title (the career site's name, in practice the company),
  description and link, then one <item> per job.
- Item elements, plain: title, description (the whole ad as escaped HTML),
  pubDate (RFC 2822 with the company's local offset), link (the public job page:
  .../jobs/<number>-<title words>, on the company's own careers domain when it has
  one), remoteStatus, guid (a UUID, no isPermaLink attribute). Some boards add
  company_name and company_uuid.
- Item elements in the tt namespace: tt:locations holding 0 to 5 tt:location,
  each with tt:name, tt:address, tt:zip, tt:city, tt:country; then tt:department,
  tt:role and, on some boards only, tt:division. tt:name is often empty.
  tt:country is an English country NAME ("United States", "South Korea"), never
  a code, hence the small name table below.
- remoteStatus takes "fully", "hybrid", "onsite" or "none". Both "none" and
  "onsite" occur on the same boards, so "none" means "not set", not on-site.
  Teamtailor's API also knows "temporary" (temporarily remote); it was not seen
  in the feeds and is treated as not set.
- No employment type and no apply link in the feed: both stay None.
- Items come newest first. By default the feed holds the first 100 jobs (the
  Teamtailor help page says so, and a 150-job board gave exactly 100). "page" is
  ignored; "per_page" and "offset" work: per_page=1000 gave all 150 in one 670 KB
  answer, offset=100 gave the last 50. The server's upper limit for per_page was
  not reachable with the boards tried (none had more than 150 jobs). On a board
  with more than PER_PAGE jobs only the newest PER_PAGE come back.
- An unknown or departed slug answers 404 with Teamtailor's HTML error page. An
  empty list answers 200 with the channel and no items.
- Regions: boards hosted in North America live only on {slug}.na.teamtailor.com.
  The main host answers 404 for them, the .na host answers 404 for EU boards, and
  neither redirects. Such a board is written here as the slug "acme.na". A board
  with its own careers domain still answered 200 on {slug}.teamtailor.com (no
  redirect), with its job links on the custom domain.
- No rate-limit headers. Customer boards send max-age=5; Teamtailor's own
  board came out of a CDN copy several hours old.
"""

from __future__ import annotations

import dataclasses
import re
from typing import Any

from defusedxml import ElementTree as ET

from collector.geo import country_to_code  # noqa: F401  (also imported from here by tests)
from collector.sources.base import BoardClient, FetchContext, RawJob
from collector.text import html_to_text, parse_time

PER_PAGE = 1000
FEED_HEADERS = {"Accept": "application/rss+xml, application/xml;q=0.9, */*;q=0.5"}
TT = "{https://teamtailor.com/locations}"

# A slug is one DNS label, optionally followed by ".na" for the North America region.
_LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
_SLUG_FORM = re.compile(rf"({_LABEL})(?:\.(na))?")
# Board links in free text: {slug}.teamtailor.com or {slug}.na.teamtailor.com. The
# slug must start the host (not glued to a longer name or an email address) and the
# host must end at .com (so teamtailor-mail.com and teamtailor.com.evil.example fail).
_BOARD_LINK = re.compile(
    rf"(?<![A-Za-z0-9.@-])({_LABEL})(?:\.(na))?\.teamtailor\.com(?![A-Za-z0-9-])(?!\.[A-Za-z0-9])",
    re.IGNORECASE,
)
# Teamtailor's own service hosts, regions and placeholders: not company boards.
_NOT_SLUGS = {
    "www", "api", "app", "apps", "docs", "developer", "developers", "support", "help",
    "partner", "partners", "status", "blog", "academy", "cdn", "assets", "static",
    "images", "media", "mail", "email", "auth", "login", "sso", "scim", "marketplace",
    "na", "eu", "demo", "demo-enterprise",
    "slug", "company", "companyname", "company-name", "yourcompany", "your-company", "example",
}
_JOB_NUMBER = re.compile(r"/jobs/(\d+)(?=[-/?#]|$)")
_PLACE_PARTS = re.compile(r"\s*(?:[,;/|()\u2013\u2014]|\s-\s)\s*")  # "Oslo, Norway", "Remote - Norway"
_REMOTE_WORD = re.compile(r"(?<!non-)(?<!non )\bremote\b", re.IGNORECASE)
_WORKPLACE = {"fully": "remote", "remote": "remote", "fullyremote": "remote", "hybrid": "hybrid", "onsite": "onsite"}

def board_slugs_in(text: str) -> set[str]:
    """Teamtailor board slugs named by links inside free text, lower-cased (host
    names ignore case). A North America board comes back as "acme.na". Boards on a
    company's own careers domain cannot be recognised."""
    slugs: set[str] = set()
    for match in _BOARD_LINK.finditer(text or ""):
        label, region = match.group(1).lower(), match.group(2)
        if label not in _NOT_SLUGS:
            slugs.add(f"{label}.{region.lower()}" if region else label)
    return slugs


def board_host(slug: str) -> str:
    """The feed host for a slug. Raises ValueError for anything that is not a plain
    slug, so a slug from free text can never point the request at another host."""
    match = _SLUG_FORM.fullmatch(slug.strip().lower()) if isinstance(slug, str) else None
    if match is None:
        raise ValueError("not a Teamtailor board slug")
    label, region = match.groups()
    return f"{label}.{region}.teamtailor.com" if region else f"{label}.teamtailor.com"


def _clean(value: Any) -> str:
    return " ".join(value.split()) if isinstance(value, str) else ""


def job_id_of(guid: Any, link: str) -> str | None:
    """The guid (a UUID in the live feeds). Should a guid ever be a URL, or be
    missing, the job number from the URL or the job link stands in."""
    guid = _clean(guid)
    if guid and not guid.lower().startswith(("http://", "https://")):
        return guid
    for url in (guid, link):
        found = _JOB_NUMBER.search(url)
        if found:
            return found.group(1)
    return None


def workplace_of(status: Any) -> str | None:
    """remoteStatus -> "remote" | "hybrid" | "onsite"; None when not set ("none",
    "temporary", missing or unknown)."""
    return _WORKPLACE.get(re.sub(r"[^a-z]", "", _clean(status).lower()))


def remote_flag(workplace: str | None, location: str | None) -> bool | None:
    """True for remote, False for on-site, None for hybrid. When the status is not
    set, a location that says "remote" counts; otherwise None."""
    if workplace == "remote":
        return True
    if workplace == "onsite":
        return False
    if workplace is None and location and _REMOTE_WORD.search(location):
        return True
    return None


def _locations(item: Any) -> list[Any]:
    return item.findall(f"{TT}locations/{TT}location")


def location_text(locations: list[Any]) -> str | None:
    """Each location as its name (or city when the name is empty) plus its country
    unless the name already ends in it or holds it as a separate part ("Oslo,
    Norway", "Remote (Norway)", "Remote within Norway"; "Mexico City" still gets
    ", Mexico"), joined with ", ". Street addresses and zips are left out."""
    parts: list[str] = []
    for loc in locations:
        place = _clean(loc.findtext(f"{TT}name")) or _clean(loc.findtext(f"{TT}city"))
        country = _clean(loc.findtext(f"{TT}country"))
        named = country.casefold() in {p.casefold() for p in _PLACE_PARTS.split(place)} or (
            place.casefold().endswith(" " + country.casefold())  # "Remote within United States"
        )
        text = ", ".join(p for p in (place, "" if named else country) if p)
        if text and text.lower() not in {p.lower() for p in parts}:
            parts.append(text)
    return ", ".join(parts) or None


def country_of(locations: list[Any]) -> str | None:
    """The job's country code when every location with a country names the same
    known one. Several countries, or a name not in the table, give None."""
    codes: set[str] = set()
    for loc in locations:
        name = _clean(loc.findtext(f"{TT}country"))
        if not name:
            continue
        code = country_to_code(name)
        if code is None:
            return None
        codes.add(code)
    return codes.pop() if len(codes) == 1 else None


def parse_feed(payload: Any, slug: str, company: str | None) -> list[RawJob]:
    """RawJobs from one board's feed. Raises ValueError when the payload is not an
    RSS feed (an HTML error page, JSON, empty). Items without a title, an id or a
    job link are skipped."""
    if not isinstance(payload, (str, bytes)) or not payload.strip():
        raise ValueError("unexpected Teamtailor answer: empty")
    try:
        root = ET.fromstring(payload)  # entity tricks raise DefusedXmlException, a ValueError
    except ET.ParseError as exc:
        raise ValueError("unexpected Teamtailor answer: not XML") from exc
    channel = root.find("channel") if root.tag == "rss" else None
    if channel is None:
        raise ValueError("unexpected Teamtailor answer: not an RSS feed")
    feed_company = _clean(channel.findtext("title"))
    jobs: list[RawJob] = []
    seen: set[str] = set()
    for item in channel.findall("item"):
        title = _clean(item.findtext("title"))
        link = _clean(item.findtext("link"))
        job_id = job_id_of(item.findtext("guid"), link)
        if not title or not job_id or job_id in seen or not link.lower().startswith(("https://", "http://")):
            continue
        seen.add(job_id)
        locations = _locations(item)
        location = location_text(locations)
        workplace = workplace_of(item.findtext("remoteStatus"))
        jobs.append(
            RawJob(
                source="ats",
                source_id=f"teamtailor:{slug}:{job_id}",
                url=link,
                title=title,
                company=company or _clean(item.findtext("company_name")) or feed_company or slug,
                location=location,
                # Converting every description is slow on big boards, so the HTML is
                # kept; fill_description converts it for jobs that pass the title rule.
                description="",
                posted_at=parse_time(_clean(item.findtext("pubDate"))),
                apply_url=None,         # the feed has no apply link
                is_remote=remote_flag(workplace, location),
                employment_type=None,   # the feed has no employment type
                free_text=False,
                details_needed=True,
                extra={
                    "ats": "teamtailor", "slug": slug, "job_id": job_id,
                    "country": country_of(locations), "workplace": workplace,
                    "html": item.findtext("description") or "",
                },
            )
        )
    return jobs


def fill_description(job: RawJob) -> RawJob:
    """Convert the kept HTML (no network). A job with no kept HTML keeps its description."""
    if "html" not in job.extra:
        return dataclasses.replace(job, details_needed=False)
    text = html_to_text(job.extra["html"])
    extra = {k: v for k, v in job.extra.items() if k != "html"}
    return dataclasses.replace(job, description=text, details_needed=False, extra=extra)


class TeamtailorClient(BoardClient):
    ats = "teamtailor"

    def list_jobs(self, ctx: FetchContext, slug: str, company: str | None) -> list[RawJob]:
        url = f"https://{board_host(slug)}/jobs.rss"
        response = ctx.get(url, params={"per_page": PER_PAGE}, headers=FEED_HEADERS)
        return parse_feed(response.content, slug, company)  # bytes: the XML declaration sets the encoding

    def job_details(self, ctx: FetchContext, job: RawJob) -> RawJob:
        return fill_description(job)

    def board_slugs_in(self, text: str) -> set[str]:
        return board_slugs_in(text)


CLIENT = TeamtailorClient
