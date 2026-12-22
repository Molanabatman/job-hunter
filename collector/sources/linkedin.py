"""LinkedIn, logged out: the two "guest" endpoints, very few requests per run.

Logged out only. No login, no cookies, no proxies, no CAPTCHA handling, no
retries and no sleeps. The only header sent is the project's default client
(User-Agent job-hunter/..., which LinkedIn's search accepted on 14 Dec 2026).

Checked against the live service on 14 Dec 2026 (2 requests, then stopped on a 429):

* Search: GET https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search
  with keywords, location, f_TPR=r<seconds> (posted within), f_WT=2 (remote only),
  sortBy=DD (newest first) and start=0 answered 200 with an HTML fragment: a
  "<!DOCTYPE html>" line, then one <li> per job. One page held 10 jobs (not 25).
  Each card is <div data-entity-urn="urn:li:jobPosting:ID"> with the title in
  h3.base-search-card__title, the company in h4.base-search-card__subtitle, the
  place in span.job-search-card__location and a <time datetime="YYYY-MM-DD"> whose
  text is a relative age ("15 hours ago"). Links go to country sub-domains
  (cl.linkedin.com ...) with tracking parameters, so the canonical form
  https://www.linkedin.com/jobs/view/ID is built from the id. A query of
  python OR kotlin OR "node.js" with the remote filter returned 10 jobs, which
  fits OR being honoured (matching all three words plus a literal "OR" would be
  near empty).
* Job detail: GET https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/ID
  answered 429 with a small HTML page that runs a JavaScript challenge, on the
  first and only try, seconds after the search. That is the throttle this module
  must not fight, so development stopped there. parse_detail() is therefore
  written from the page layout scrapers have long relied on, NOT verified live:
  div.show-more-less-html__markup (the description), ul.description__job-criteria-list
  (subheader "Employment type" and its value) and <code id="applyUrl"> holding
  an externalApply link whose url= parameter is the employer's own page. The
  fixtures for it are made up in that layout. The first real detail page may
  show a difference: a page without the description raises ValueError, which the
  pipeline logs as a rejected job (details_ValueError).
* Not seen live on the guest endpoint: the exact body of an empty result. It is
  assumed to be blank (nothing but a doctype and whitespace). Anything else that
  has no job cards raises ValueError instead of being read as "no jobs", so a
  login wall, a challenge page or new markup shows up as a failed run.
* The public search page (https://www.linkedin.com/jobs/search, used by the home
  worker, collector/sources/linkedin_home.py), checked live on 22 Dec 2026 from a
  home connection: the same job cards and class names, up to 60 on a page, and
  f_TPR is honoured. An empty result is a full page (status 200) whose message
  sits in elements with "no-results..." classes; parse_search reads that as "no
  jobs". A job page asked through the guest endpoint parsed with parse_detail.

Request plan per run (config/linkedin.yaml): one page for each of 4 keyword
groups in each of 2 places (worldwide remote, Pakistan) = 8 searches, newest
first, never any paging. Any non-200 raises at once and the run stops. The
window is max(2 hours, time since ctx.since), at most 48 hours. A job found by
two searches comes back once.

Job pages are fetched only by fetch_details(), for jobs that survived the title
rule. On 429 or 999 the job is deferred (SourceTimeout: tried again next run) and
the rest of this run's jobs are deferred without another request.

Times: "N minutes/hours ago" is turned into a UTC time from the run start. For a
day or more the card's own date is used when there is one, because "1 day ago"
could mean anything from 24 to 48 hours. Relative text is rounded down by
LinkedIn, so a time computed from it can be up to one unit too recent.
"""

from __future__ import annotations

import dataclasses
import html
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx
import yaml

from collector.log import describe_error
from collector.sources.base import FetchContext, RawJob, Source, SourceTimeout
from collector.text import html_to_text, parse_time

log = logging.getLogger("collector.linkedin")

SEARCH_URL = "https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search"
DETAIL_URL = "https://www.linkedin.com/jobs-guest/jobs/api/jobPosting"
JOB_URL = "https://www.linkedin.com/jobs/view"
CONFIG = Path(__file__).resolve().parents[2] / "config" / "linkedin.yaml"


_URN = re.compile(r"urn:li:jobPosting:(\d+)")
_AGE = re.compile(
    r"^\s*(?:reposted\s+)?(\d+)\s*(second|minute|hour|day|week|month|year)s?\s+ago\s*$", re.IGNORECASE
)
_UNIT_SECONDS = {
    "second": 1, "minute": 60, "hour": 3600, "day": 86_400,
    "week": 7 * 86_400, "month": 30 * 86_400, "year": 365 * 86_400,
}
_DAY_OR_MORE = ("day", "week", "month", "year")
# What an empty result is assumed to be: a doctype, comments and bare wrapper tags.
_BLANK_NOISE = re.compile(r"<!doctype[^>]*>|<!--.*?-->|</?(?:html|head|body|meta)\b[^>]*>", re.IGNORECASE | re.DOTALL)


# ---- the search plan --------------------------------------------------------


@dataclass(frozen=True)
class Search:
    name: str
    keywords: str
    location: str
    remote_only: bool


def load_config(path: Path | None = None) -> dict[str, Any]:
    config = yaml.safe_load((path or CONFIG).read_text(encoding="utf-8"))
    if not isinstance(config, dict):
        raise ValueError("linkedin.yaml is not a mapping")
    for key in ("locations", "keyword_groups"):
        if not config.get(key):
            raise ValueError(f"linkedin.yaml has no {key}")
    return config


def search_plan(config: dict[str, Any]) -> list[Search]:
    """One search per keyword group in each place: remote places first."""
    return [
        Search(
            name=f"{place['name']}/{group['name']}",
            keywords=group["keywords"],
            location=place["location"],
            remote_only=bool(place.get("remote_only")),
        )
        for place in config["locations"]
        for group in config["keyword_groups"]
    ]


def window_seconds(now: datetime, since: datetime, config: dict[str, Any]) -> int:
    """The f_TPR value: cover the gap since the last good run, but at least the
    minimum and at most the maximum window."""
    low = int(float(config.get("min_window_hours", 2)) * 3600)
    high = int(float(config.get("max_window_hours", 48)) * 3600)
    gap = int((now - since).total_seconds())
    return max(low, min(gap, high))


def search_params(search: Search, seconds: int) -> dict[str, str]:
    params = {
        "keywords": search.keywords,
        "location": search.location,
        "f_TPR": f"r{seconds}",
        "sortBy": "DD",
        "start": "0",
    }
    if search.remote_only:
        params["f_WT"] = "2"
    return params


# ---- search page ------------------------------------------------------------


def relative_age(text: str | None) -> tuple[int, str] | None:
    """(count, unit) from "3 hours ago", or None if the text is not that
    (other languages, "Just now", empty)."""
    match = _AGE.match(text or "")
    return (int(match.group(1)), match.group(2).lower()) if match else None


def posted_time(listed: str | None, date_attr: str | None, now: datetime) -> datetime | None:
    """UTC post time from the card's relative text and its date attribute."""
    age = relative_age(listed)
    date = parse_time(date_attr)
    if age is None:
        return date
    count, unit = age
    if unit in _DAY_OR_MORE and date is not None:
        return date
    return now - timedelta(seconds=count * _UNIT_SECONDS[unit])


def _tidy(text: str) -> str:
    return " ".join(text.split())


class _CardParser(HTMLParser):
    """Collects one dict per job card. A card starts at the element carrying
    data-entity-urn and runs until the next one."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.cards: list[dict[str, str]] = []
        self.no_results = False   # the public search page's own "no match" block was seen
        self._card: dict[str, str] | None = None
        self._field: str | None = None
        self._tag = ""
        self._depth = 0
        self._text: list[str] = []

    def _begin(self, name: str, tag: str) -> None:
        self._field, self._tag, self._depth, self._text = name, tag, 1, []

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        urn = _URN.search(attributes.get("data-entity-urn") or "")
        if urn:
            self._card = {"id": urn.group(1)}
            self.cards.append(self._card)
            self._field = None
            return
        classes = (attributes.get("class") or "").split()
        if any(name.startswith("no-results") for name in classes):
            self.no_results = True
        if self._card is None:
            return
        if self._field is not None:
            if tag == self._tag:
                self._depth += 1
            return
        if tag == "h3" and "base-search-card__title" in classes:
            self._begin("title", tag)
        elif tag == "h4" and "base-search-card__subtitle" in classes:
            self._begin("company", tag)
        elif tag == "span" and "job-search-card__location" in classes:
            self._begin("location", tag)
        elif tag == "span" and "sr-only" in classes:
            self._begin("link_title", tag)
        elif tag == "time":
            self._card["date"] = attributes.get("datetime") or ""
            self._begin("listed", tag)

    def handle_data(self, data):
        if self._field is not None:
            self._text.append(data)

    def handle_endtag(self, tag):
        if self._field is None or tag != self._tag:
            return
        self._depth -= 1
        if self._depth == 0 and self._card is not None:
            self._card.setdefault(self._field, _tidy("".join(self._text)))
            self._field = None


def _is_blank_page(markup: str) -> bool:
    return not _BLANK_NOISE.sub("", markup).strip()


def _card_job(card: dict[str, str], now: datetime, remote: bool | None) -> RawJob | None:
    title = card.get("title") or card.get("link_title")
    if not title:
        return None
    job_id = card["id"]
    return RawJob(
        source="linkedin",
        source_id=job_id,
        url=f"{JOB_URL}/{job_id}",
        title=title,
        company=card.get("company") or None,
        location=card.get("location") or None,
        description="",
        posted_at=posted_time(card.get("listed"), card.get("date"), now),
        is_remote=remote,
        details_needed=True,
    )


def parse_search(markup: str, *, now: datetime, remote: bool | None = None) -> list[RawJob]:
    """RawJobs from one search page. `remote` is the flag to give every job
    (True for the remote-only searches, None otherwise). A page with no job
    cards is an empty result only when it is blank; anything else raises."""
    if not isinstance(markup, str):
        raise ValueError("unrecognised LinkedIn search page")
    parser = _CardParser()
    parser.feed(markup)
    parser.close()
    jobs = [job for card in parser.cards if (job := _card_job(card, now, remote))]
    if parser.cards and not jobs:
        raise ValueError("unrecognised LinkedIn search page: cards without titles")
    if not parser.cards and not (parser.no_results or _is_blank_page(markup)):
        raise ValueError("unrecognised LinkedIn search page: no job cards")
    return jobs


# ---- job page ---------------------------------------------------------------


@dataclass
class Detail:
    description: str
    employment_type: str | None
    apply_url: str | None


class _InnerHtml(HTMLParser):
    """The markup between the start and end tag of the first element that has a
    given class (nested tags of the same name are counted)."""

    def __init__(self, markup: str, class_name: str) -> None:
        super().__init__(convert_charrefs=True)
        self._markup = markup
        self._class = class_name
        self._starts = [0]
        for line in markup.split("\n"):
            self._starts.append(self._starts[-1] + len(line) + 1)
        self._tag = ""
        self._depth = 0
        self._begin_at = 0
        self.inner: str | None = None

    def _here(self) -> int:
        line, column = self.getpos()
        return self._starts[line - 1] + column

    def handle_starttag(self, tag, attrs):
        if self.inner is not None:
            return
        if self._depth:
            if tag == self._tag:
                self._depth += 1
        elif self._class in (dict(attrs).get("class") or "").split():
            self._tag, self._depth = tag, 1
            self._begin_at = self._here() + len(self.get_starttag_text() or "")

    def handle_endtag(self, tag):
        if self.inner is not None or not self._depth or tag != self._tag:
            return
        self._depth -= 1
        if self._depth == 0:
            self.inner = self._markup[self._begin_at:self._here()]


def _inner_html(markup: str, class_name: str) -> str | None:
    parser = _InnerHtml(markup, class_name)
    parser.feed(markup)
    parser.close()
    return parser.inner


class _CriteriaParser(HTMLParser):
    """The job criteria list: pairs of a subheader and its value."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.criteria: dict[str, str] = {}
        self._field: str | None = None
        self._tag = ""
        self._text: list[str] = []
        self._subheader = ""

    def handle_starttag(self, tag, attrs):
        if self._field is not None:
            return
        classes = (dict(attrs).get("class") or "").split()
        if "description__job-criteria-subheader" in classes:
            self._field, self._tag, self._text = "subheader", tag, []
        elif "description__job-criteria-text" in classes:
            self._field, self._tag, self._text = "value", tag, []

    def handle_data(self, data):
        if self._field is not None:
            self._text.append(data)

    def handle_endtag(self, tag):
        if self._field is None or tag != self._tag:
            return
        text = _tidy("".join(self._text))
        if self._field == "subheader":
            self._subheader = text.lower()
        elif self._subheader and text:
            self.criteria.setdefault(self._subheader, text)
        self._field = None


class _ApplyParser(HTMLParser):
    """The text (a comment, in practice) inside <code id="applyUrl">."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.text = ""
        self._inside = False

    def handle_starttag(self, tag, attrs):
        if tag == "code" and dict(attrs).get("id") == "applyUrl":
            self._inside = True

    def handle_endtag(self, tag):
        if tag == "code":
            self._inside = False

    def handle_comment(self, data):
        if self._inside:
            self.text += data

    def handle_data(self, data):
        if self._inside:
            self.text += data


def _is_linkedin(host: str | None) -> bool:
    host = (host or "").lower()
    return host == "linkedin.com" or host.endswith(".linkedin.com")


def _http_url(value: str | None) -> str | None:
    parsed = urlparse(value or "")
    return value if parsed.scheme in ("http", "https") and parsed.hostname else None


def external_apply_url(text: str) -> str | None:
    """The employer's own apply page from the applyUrl block, or None (for
    Easy Apply and anything that leads back to LinkedIn)."""
    match = re.search(r"https?://[^\s\"'<>]+", text)
    if not match:
        return None
    link = html.unescape(match.group(0))
    if not _is_linkedin(urlparse(link).hostname):
        return _http_url(link)
    target = _http_url((parse_qs(urlparse(link).query).get("url") or [None])[0])
    return target if target and not _is_linkedin(urlparse(target).hostname) else None


def parse_detail(markup: str) -> Detail:
    """Description, employment type and off-site apply link from a job page.
    Raises ValueError when there is no description."""
    inner = _inner_html(markup, "show-more-less-html__markup") if isinstance(markup, str) else None
    description = html_to_text(inner)
    if not description:
        raise ValueError("unrecognised LinkedIn job page: no description")
    criteria = _CriteriaParser()
    criteria.feed(markup)
    criteria.close()
    apply = _ApplyParser()
    apply.feed(markup)
    apply.close()
    return Detail(
        description=description,
        employment_type=criteria.criteria.get("employment type"),
        apply_url=external_apply_url(apply.text),
    )


# ---- the source -------------------------------------------------------------


def _merge(found: dict[str, RawJob], job: RawJob) -> None:
    """Keep the first copy of a job; a remote flag from any search sticks."""
    old = found.get(job.source_id)
    if old is None:
        found[job.source_id] = job
    elif job.is_remote and not old.is_remote:
        found[job.source_id] = dataclasses.replace(old, is_remote=True)


class LinkedIn(Source):
    id = "linkedin"
    default_interval_minutes = 5
    back_off_when_throttled = True
    gives_post_time = True
    timeout_seconds = 60.0

    def fetch(self, ctx: FetchContext) -> list[RawJob]:
        config = load_config()
        seconds = window_seconds(ctx.now, ctx.since, config)
        found: dict[str, RawJob] = {}
        searches = cards = 0
        for search in search_plan(config):
            try:
                markup = ctx.get_text(SEARCH_URL, params=search_params(search, seconds))
            except httpx.HTTPStatusError:
                if found and ctx.throttle is not None:
                    break  # keep completed search results and let the scheduler record throttling
                raise
            page = parse_search(markup, now=ctx.now, remote=True if search.remote_only else None)
            searches += 1
            cards += len(page)
            for job in page:
                _merge(found, job)
        log.info("linkedin: searches=%d cards=%d unique=%d window_hours=%.1f",
                 searches, cards, len(found), seconds / 3600)
        return list(found.values())

    def fetch_details(self, ctx: FetchContext, job: RawJob) -> RawJob:
        if ctx.throttle:
            raise SourceTimeout()  # job pages are being refused: no more requests this run
        try:
            markup = ctx.get_text(f"{DETAIL_URL}/{job.source_id}")
        except httpx.HTTPStatusError as exc:
            if ctx.throttle is None:
                raise
            log.warning("job pages refused (%s): the rest wait for the next run", describe_error(exc))
            raise SourceTimeout() from exc  # the pipeline retries this job next run
        detail = parse_detail(markup)
        return dataclasses.replace(
            job,
            description=detail.description,
            employment_type=detail.employment_type or job.employment_type,
            apply_url=detail.apply_url or job.apply_url,
            details_needed=False,
        )


SOURCES = [LinkedIn]
