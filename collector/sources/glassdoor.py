"""Glassdoor, through JobSpy (the python-jobspy package, pinned in requirements.txt). A trial source.

Checked live on 14 Dec 2026 with python-jobspy 1.5.0, from a home connection in Pakistan (22
searches over one afternoon, none refused; GitHub's servers were not tried). JobSpy's Glassdoor
scraper talks to the site's own GraphQL endpoint (/graph): no login, no cookies, no proxy. One
search page holds up to 100 jobs, and each search took 1 to 5 seconds (8 with the job texts).

What was found:
* JobSpy has no Glassdoor site for Pakistan. country_indeed="pakistan" is skipped with a WARNING:
  an empty table, no error (table.attrs["warnings"] holds the message). Searching glassdoor.com
  (country "usa") with the place "Pakistan" works: every job came back located in Pakistan
  ("Karachi, Pakistan" with Glassdoor's own spelling of the city, or just "Pakistan").
* Remote jobs: is_remote=True asks Glassdoor for its remote filter. The US site returned 56 to 100
  jobs in 48 hours (about half pass the title rule), the UK site 13 to 29. Their place is
  "City, ST, USA" or nothing at all (None) when Glassdoor calls the place "Remote". Every row of a
  remote search is flagged remote.
* The keyword is not a title search. OR works, so do quoted phrases (developer OR "software
  engineer"), but Glassdoor also matches words in the job text: a 52-word list gave 100 Pakistan
  jobs of which 27 pass the title rule, a 15-word list 88 jobs and 44 passing. config/glassdoor.yaml
  keeps the lists short for that reason.
* Dates are whole days. date_posted is today minus Glassdoor's "age in days", a date without a
  time of day. hours_old only picks days (fromAge = hours / 24, rounded up): 1 to 24 hours gives
  the jobs of the last day, 25 to 48 hours the last two. So a run sees all of today's jobs again
  each hour and the pipeline's duplicate check drops the ones already seen.
* A search without fetch_description lists only title, company, place, type and date. With it,
  JobSpy asks for the texts: one more request for every 25 jobs. With the texts, 9 of 56 Pakistan
  jobs held an apply address (the "emails" column; they are in the text too, which html_to_text
  keeps). Text is HTML, as asked for; the tags used are p, ul, li, b, i, br and div.
* There is no employer apply link: job_url_direct was empty in 56 of 56 rows. job_url is
  https://www.glassdoor.com/job-listing/j?jl=<id> (a Glassdoor page; its host follows the site),
  and the id column is "gd-<id>". company_url_direct is the company's website, not an apply link,
  so it is not used.
* job_type is "fulltime", or several joined by ", " ("fulltime, contract"); a few rows had none.
  company was set in every row seen.
* Requests per search: one to find the place (searches with a location), one search page, and
  with the texts one more per 25 jobs: about 2 to 5. The count in the run log is that estimate:
  JobSpy does not report its own.

Where this differs from what was expected:
* JobSpy does not raise when Glassdoor refuses a request (403, 429) or the place is not found. It
  logs the problem and returns an EMPTY table, with the message in table.attrs["errors"]. Left
  alone, a block would look like "0 new jobs", so run_search turns it into GlassdoorSearchError.
  So is a table with no rows and a warning (a search that never ran), and rows that come back but
  cannot be read. A failed text request is only a warning ("job details: ...") and the jobs come
  back without text: that is a failure too, because the pipeline would record them as seen.

Failures: if every search that ran failed, the first error is raised, so the run records the
source as failed. If at least one worked, its jobs are returned and the failed ones are counted in
the log. Searches are skipped when little of the time budget is left.

Logging: JobSpy's Glassdoor logger ("jobspy.glassdoor") can log the text of an error and, for a job
it could not read, that job's own data. It is cut off from the run log (propagate off) and only
counted, by its own counter, so that a warning here never makes a quiet Indeed search look failed.
This module logs counts. JobSpy is imported on first use (see indeed.scrape_jobs).
"""

from __future__ import annotations

import logging
import math
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import yaml

from collector.log import describe_error
from collector.sources.base import FetchContext, RawJob, Source, SourceTimeout
from collector.sources.indeed import (
    _STATUS,
    Search,
    _Counter,
    _employment,
    _flag,
    _posted_at,
    _records,
    _text,
    hours_old,
    scrape_jobs,
    silence_jobspy,
)
from collector.text import html_to_text

log = logging.getLogger("collector.glassdoor")

CONFIG = Path(__file__).resolve().parents[2] / "config" / "glassdoor.yaml"

JOBSPY_GLASSDOOR_LOGGER = "jobspy.glassdoor"
DETAILS_PER_REQUEST = 25  # JobSpy asks for the job texts 25 at a time


class GlassdoorSearchError(Exception):
    """One search failed: Glassdoor refused it, the place was not found or its answer could not
    be read. status_code is the HTTP status when JobSpy reported one (describe_error shows it)."""

    def __init__(self, status_code: int | None = None) -> None:
        super().__init__()  # no message on purpose: nothing from Glassdoor ends up in a log
        self.status_code = status_code


# ---- JobSpy's own logging -------------------------------------------------------------------

_counter = _Counter()  # this source's own: Indeed's counter must not see Glassdoor's warnings


def silence_glassdoor() -> None:
    """Keep JobSpy's Glassdoor logger out of the run log, and count it. Safe to call again."""
    silence_jobspy()  # the parent "jobspy" logger: no propagation to the root handler
    logger = logging.getLogger(JOBSPY_GLASSDOOR_LOGGER)
    logger.setLevel(logging.WARNING)
    logger.propagate = False  # not even up to "jobspy": Indeed's counter must not count these
    if _counter not in logger.handlers:
        logger.addHandler(_counter)


# ---- config and the search plan -------------------------------------------------------------


def load_config(path: Path | None = None) -> dict[str, Any]:
    config = yaml.safe_load((path or CONFIG).read_text(encoding="utf-8"))
    if not isinstance(config, dict):
        raise ValueError("glassdoor.yaml is not a mapping")
    for key in ("roles", "searches"):
        if not config.get(key):
            raise ValueError(f"glassdoor.yaml has no {key}")
    return config


def keyword_query(roles: list[str]) -> str:
    """Glassdoor's keyword for any of the roles: developer OR "software engineer" OR python.
    A phrase is quoted. Glassdoor reads OR and quoted phrases (checked live)."""
    words = [str(role).strip() for role in roles if str(role).strip()]
    quoted = [f'"{w}"' if " " in w else w for w in words]
    return " OR ".join(quoted)


def search_plan(config: dict[str, Any]) -> list[Search]:
    default_wanted = int(config.get("results_wanted", 100))
    plan = []
    for item in config["searches"]:
        plan.append(
            Search(
                id=str(item["id"]),
                country=str(item["country"]),
                location=(str(item["location"]).strip() or None) if item.get("location") else None,
                remote=bool(item.get("remote")),
                query=keyword_query(item.get("roles") or config["roles"]),
                results_wanted=int(item.get("results_wanted", default_wanted)),
            )
        )
    return plan


# ---- rows to RawJobs ------------------------------------------------------------------------


def _job_key(row: dict[str, Any], url: str) -> str | None:
    """Glassdoor's listing id: JobSpy's id is "gd-<id>", the page link has jl=<id>."""
    ident = _text(row.get("id"))
    if ident:
        return ident[3:] if ident.startswith("gd-") else ident
    keys = parse_qs(urlsplit(url).query).get("jl")
    return keys[0] if keys else None


def parse_rows(frame: Any, search: Search | None = None) -> list[RawJob]:
    """RawJobs from a JobSpy result. Rows that are not a job (no key, title or link) are
    skipped. Several rows with the same key come back once."""
    remote_search = bool(search and search.remote)
    found: dict[str, RawJob] = {}
    for row in _records(frame):
        url = _text(row.get("job_url"))
        title = _text(row.get("title"))
        key = _job_key(row, url) if url else None
        if not (url and title and key):
            continue
        job = RawJob(
            source="glassdoor",
            source_id=key,
            url=url,
            apply_url=None,  # Glassdoor gives no employer link (job_url_direct was empty in every row seen)
            title=title,
            company=_text(row.get("company")),
            location=_text(row.get("location")),
            description=html_to_text(_text(row.get("description"))),
            posted_at=_posted_at(row.get("date_posted")),
            # Glassdoor tags a job remote or says nothing: no tag is "unknown", not "on site".
            is_remote=True if (remote_search or _flag(row.get("is_remote"))) else None,
            employment_type=_employment(row.get("job_type")),
            extra={"search": search.id} if search else {},
        )
        found.setdefault(key, job)
    return list(found.values())


def _merge(found: dict[str, RawJob], job: RawJob) -> None:
    """Keep the first copy of a job; take the remote flag from a later one."""
    old = found.get(job.source_id)
    if old is None:
        found[job.source_id] = job
    elif job.is_remote and not old.is_remote:
        old.is_remote = True


# ---- running a search -----------------------------------------------------------------------


def _warning_text(frame: Any) -> str:
    warnings = (getattr(frame, "attrs", None) or {}).get("warnings") or {}
    parts: list[str] = []
    for value in warnings.values():
        if isinstance(value, (list, tuple)):
            parts.extend(str(v) for v in value)
        else:
            parts.append(str(value))
    return " ".join(parts)


def _status_in(text: str) -> int | None:
    match = _STATUS.search(text)
    return int(match.group(1)) if match else None


def estimated_requests(search: Search, rows: int, fetch_description: bool) -> int:
    """Requests JobSpy made for one search: the place lookup, the search page and the job texts."""
    texts = math.ceil(rows / DETAILS_PER_REQUEST) if fetch_description and rows else 0
    return (1 if search.location else 0) + 1 + texts


def run_search(search: Search, hours: int, fetch_description: bool = True) -> tuple[list[RawJob], int]:
    """One JobSpy call: (jobs, estimated requests made). Raises GlassdoorSearchError when the
    search failed.

    JobSpy does not raise when Glassdoor refuses a request or the place is not found: it logs the
    error, returns an empty table and puts the message in table.attrs["errors"]. That must show
    as a failure, never as "0 jobs"."""
    silence_glassdoor()
    skipped_before = _counter.warnings
    frame = scrape_jobs(
        site_name="glassdoor",
        search_term=search.query,
        location=search.location,
        country_indeed=search.country,
        is_remote=search.remote,
        hours_old=hours,
        results_wanted=search.results_wanted,
        fetch_description=fetch_description,
        description_format="html",  # our own html_to_text makes the plain text (keeps addresses)
        verbose=None,               # leave the logger levels to silence_glassdoor()
    )
    errors = (getattr(frame, "attrs", None) or {}).get("errors") or {}
    if errors:
        raise GlassdoorSearchError(_status_in(" ".join(str(v) for v in errors.values())))
    rows = 0 if frame is None else len(frame)
    warning = _warning_text(frame)
    if rows == 0 and warning:
        raise GlassdoorSearchError(_status_in(warning))  # the search never ran (e.g. an unsupported site)
    jobs = parse_rows(frame, search)
    if not jobs and (rows or _counter.warnings > skipped_before):
        # Rows came back (or JobSpy skipped some) but none could be read: Glassdoor's answer changed.
        raise GlassdoorSearchError()
    if fetch_description and warning and any(not j.description for j in jobs):
        # The text request failed: these jobs would be recorded as seen without their text.
        raise GlassdoorSearchError(_status_in(warning))
    return jobs, estimated_requests(search, rows, fetch_description)


class Glassdoor(Source):
    id = "glassdoor"
    default_interval_minutes = 60
    default_enabled = False  # a trial: the sources row starts switched off
    gives_post_time = True
    timeout_seconds = 120.0

    def fetch(self, ctx: FetchContext) -> list[RawJob]:
        """Every search in config/glassdoor.yaml, one JobSpy call each.

        A search that fails does not stop the others. If every search that ran failed, the
        first error is raised, so the run records the source as failed. If at least one
        search worked, its jobs are returned and the failures are only counted in the log."""
        config = load_config()
        hours = hours_old(ctx.now, ctx.since, config)
        fetch_description = bool(config.get("fetch_description", True))
        min_left = float(config.get("min_seconds_left", 30))
        found: dict[str, RawJob] = {}
        ran = failed = skipped = 0
        first_error: Exception | None = None
        failures: list[str] = []
        plan = search_plan(config)
        for position, search in enumerate(plan):
            if ran and ctx.remaining() < min_left:
                skipped = len(plan) - position
                break
            try:
                ctx.check_deadline()
            except SourceTimeout:
                if not ran:
                    raise
                skipped = len(plan) - position
                break
            ran += 1
            base = estimated_requests(search, 0, False)  # the place lookup and the search page
            ctx.requests += base
            try:
                jobs, made = run_search(search, hours, fetch_description)
            except Exception as exc:  # JobSpy can raise anything; one search never stops the others
                failed += 1
                first_error = first_error or exc
                failures.append(describe_error(exc))
                continue
            ctx.requests += made - base  # the job texts
            for job in jobs:
                _merge(found, job)
        # Date-only post times: no earlier than the window Glassdoor was asked for. A job first
        # seen now was listed since the last run; midnight UTC of its day would make it look older.
        floor = ctx.now - timedelta(hours=hours)
        for job in found.values():
            if job.posted_at is not None and job.posted_at < floor:
                job.posted_at = floor
        log.info(
            "glassdoor: searches=%d failed=%d skipped=%d window_hours=%d unique=%d",
            ran, failed, skipped, hours, len(found),
        )
        if failed:
            log.warning("glassdoor: %d of %d searches failed: %s", failed, ran, "; ".join(failures))
        if failed and failed == ran and first_error is not None:
            raise first_error
        return list(found.values())


SOURCES = [Glassdoor]
