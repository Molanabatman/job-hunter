"""Indeed, through JobSpy (the python-jobspy package, pinned in requirements.txt).

Checked live on 14 Dec 2026 with python-jobspy 1.5.0 (6 calls in all, none refused).
JobSpy's Indeed scraper posts one GraphQL query to apis.indeed.com (the Indeed phone
app's endpoint, with the key JobSpy ships): no login, no cookies, no proxy. One page holds
up to 100 jobs, descriptions included, so one search is one request and no job page is
fetched. Each call took under 5 seconds. JobSpy asked for exactly one page in each of the
three searches of the dry run (27, 41 and 2 jobs came back).

What the search term can do (checked): OR works, and so does Indeed's title: field with
parentheses and quoted phrases. A plain "a OR b OR c" also matches words in the job text
(5 of 30 Pakistan results were kept by config/rules.yaml); title:(a OR "b c" OR d) matched
titles only (22 of 30 kept, 8 more dropped only as too senior). A 650-character term was
accepted. The word list is in config/indeed.yaml. hours_old is honoured to the hour: a
1-hour window on the US remote search returned 1 job, a 48-hour window 41.

The result is a pandas table, one row per job. Columns used: id ("in-<key>", the key
is in the link as jk=), job_url (the Indeed page), job_url_direct (the employer's own
apply link; JobSpy leaves it empty when it would point back to Indeed: 2 of 30 Pakistan
rows had one, 30 of 41 US remote rows), title, company, location (text composed by
JobSpy: "Lahore, PPB, Pakistan", "Remote, USA", sometimes just "Pakistan" or "USA"; the
state is Indeed's own code), date_posted (a date, no time of day), job_type ("fulltime",
or several joined by ", "), is_remote (Indeed's own remote tag; False means no tag, not
"on site"), description (HTML when asked for, which is what we ask for) and emails (the
addresses found in the description, which html_to_text keeps anyway). Missing cells are
NaN, which _records() turns into None.

Where this differs from what was expected:
* JobSpy does not raise when Indeed refuses a request (403, 429) or answers with an
  error. It logs the problem and returns an EMPTY table, with the message in
  table.attrs["errors"]. Left alone, a block would look like "0 new jobs", so run_search
  turns it into IndeedSearchError. Rows that come back but cannot be read are a failure too.
* JobSpy keeps no time of day: date_posted is a date. Indeed returns only jobs from the
  last `hours_old` hours, so posted_at is the later of midnight UTC of that date and the
  start of the asked window. Midnight alone would make a job up to a day too old, which
  would sink it in "newest first" and could push it past the 48-hour rule.

Failures: if every search that ran failed, the first error is raised, so the run records
the source as failed. If at least one search worked, its jobs are returned and the failed
ones are counted in the log. Searches are skipped when little of the time budget is left.

Logging: JobSpy's loggers ("jobspy" and its children, "jobspy.indeed" here) can log
the text of an error and, for a job it could not read, that job's own data. They are cut
off from the run log (propagate off) and only counted. This module logs counts.
JobSpy is imported on first use: it brings pandas, pydantic and curl_cffi, which no
other source needs.
"""

from __future__ import annotations

import logging
import math
import re
import threading
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import yaml

from collector.log import describe_error
from collector.sources.base import FetchContext, RawJob, Source, SourceTimeout
from collector.text import html_to_text, parse_time

log = logging.getLogger("collector.indeed")

CONFIG = Path(__file__).resolve().parents[2] / "config" / "indeed.yaml"

JOBSPY_LOGGER = "jobspy"  # its children are "jobspy.indeed", "jobspy.linkedin", ...

JOB_TYPES = {
    "fulltime": "Full-time",
    "parttime": "Part-time",
    "contract": "Contract",
    "temporary": "Temporary",
    "internship": "Internship",
    "perdiem": "Per diem",
    "volunteer": "Volunteer",
    "other": "Other",
}


class IndeedSearchError(Exception):
    """One search failed: Indeed refused it, or its answer could not be read.
    status_code is the HTTP status when JobSpy reported one (describe_error shows it)."""

    def __init__(self, status_code: int | None = None) -> None:
        super().__init__()  # no message on purpose: nothing from Indeed ends up in a log
        self.status_code = status_code


# ---- JobSpy's own logging -------------------------------------------------------------------


class _Counter(logging.Handler):
    """Counts what JobSpy logs at WARNING and above, and keeps none of the text.

    JobSpy logs the error text of a failed request and, for a job it could not read, a
    message that can hold the job's own data. Neither belongs in a public run log, so
    nothing it logs is passed on: it is only counted."""

    def __init__(self) -> None:
        super().__init__(level=logging.WARNING)
        self.warnings = 0
        self.errors = 0
        self._count_lock = threading.Lock()

    def emit(self, record: logging.LogRecord) -> None:
        with self._count_lock:
            if record.levelno >= logging.ERROR:
                self.errors += 1
            else:
                self.warnings += 1


_counter = _Counter()


def silence_jobspy() -> None:
    """Keep JobSpy's loggers out of the run log. Safe to call again."""
    logger = logging.getLogger(JOBSPY_LOGGER)
    logger.setLevel(logging.WARNING)
    logger.propagate = False  # nothing goes on to the root handler, which prints the run log
    if _counter not in logger.handlers:
        logger.addHandler(_counter)


def scrape_jobs(**kwargs: Any) -> Any:
    """JobSpy's scrape_jobs, imported on first use: it pulls in pandas, pydantic and
    curl_cffi, which no other source needs. Tests replace this function."""
    from jobspy import scrape_jobs as jobspy_scrape_jobs

    return jobspy_scrape_jobs(**kwargs)


# ---- config and the search plan -------------------------------------------------------------


@dataclass(frozen=True)
class Search:
    id: str
    country: str
    location: str | None
    remote: bool
    query: str
    results_wanted: int


def load_config(path: Path | None = None) -> dict[str, Any]:
    config = yaml.safe_load((path or CONFIG).read_text(encoding="utf-8"))
    if not isinstance(config, dict):
        raise ValueError("indeed.yaml is not a mapping")
    for key in ("roles", "searches"):
        if not config.get(key):
            raise ValueError(f"indeed.yaml has no {key}")
    return config


def title_query(roles: list[str]) -> str:
    """Indeed's title search for any of the roles: title:(a OR "b c" OR d). A phrase
    is quoted. Indeed reads OR and the title: field in the search term (checked live)."""
    words = [str(role).strip() for role in roles if str(role).strip()]
    quoted = [f'"{w}"' if " " in w else w for w in words]
    return "title:(" + " OR ".join(quoted) + ")"


def search_plan(config: dict[str, Any]) -> list[Search]:
    query = title_query(config["roles"])
    default_wanted = int(config.get("results_wanted", 100))
    plan = []
    for item in config["searches"]:
        plan.append(
            Search(
                id=str(item["id"]),
                country=str(item["country"]),
                location=(str(item["location"]).strip() or None) if item.get("location") else None,
                remote=bool(item.get("remote")),
                query=query,
                results_wanted=int(item.get("results_wanted", default_wanted)),
            )
        )
    return plan


def hours_old(now: datetime, since: datetime, config: dict[str, Any]) -> int:
    """Hours back to ask for: the gap since the window start, rounded up, kept in range."""
    low = max(1, int(config.get("min_hours", 1)))
    high = max(low, int(config.get("max_hours", 48)))
    hours = math.ceil((now - since).total_seconds() / 3600)
    return max(low, min(hours, high))


# ---- rows to RawJobs ------------------------------------------------------------------------


def _text(value: Any) -> str | None:
    """Stripped text, or None when the cell is empty, missing (NaN/None) or not text."""
    if not isinstance(value, str):
        return None
    value = value.strip()
    return value or None


def _records(frame: Any) -> list[dict[str, Any]]:
    """The frame's rows as dicts, with every missing cell (NaN, NA, NaT) turned into None."""
    if frame is None or len(frame) == 0:
        return []
    cleaned = frame.astype(object).where(frame.notna(), None)
    return cleaned.to_dict("records")


def _flag(value: Any) -> bool:
    """True for a true yes/no cell (Python or numpy bool); missing cells are already None."""
    return value is not None and not isinstance(value, str) and bool(value)


def _posted_at(value: Any) -> datetime | None:
    """JobSpy gives a calendar date (UTC), no time of day: use midnight UTC."""
    if isinstance(value, datetime):  # also pandas Timestamp
        return parse_time(value)
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day, tzinfo=timezone.utc)
    try:
        return parse_time(value)  # text such as "2026-12-14" or an ISO timestamp
    except (OverflowError, OSError, ValueError):
        return None


def _is_indeed_host(url: str) -> bool:
    host = (urlsplit(url).hostname or "").lower()
    return host == "indeed.com" or host.endswith(".indeed.com")


def _job_key(row: dict[str, Any], url: str) -> str | None:
    """Indeed's own job key: JobSpy's id is "in-<key>", the page link has jk=<key>."""
    ident = _text(row.get("id"))
    if ident:
        return ident[3:] if ident.startswith("in-") else ident
    keys = parse_qs(urlsplit(url).query).get("jk")
    return keys[0] if keys else None


def _employment(value: Any) -> str | None:
    """JobSpy joins the job's types as "parttime, fulltime"; give them readable names."""
    text = _text(value)
    if not text:
        return None
    parts = [p.strip() for p in text.split(",") if p.strip()]
    return ", ".join(JOB_TYPES.get(p.lower(), p) for p in parts) or None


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
        apply_url = _text(row.get("job_url_direct"))
        if apply_url and _is_indeed_host(apply_url):
            apply_url = None  # a link back to Indeed is not the employer's link
        job = RawJob(
            source="indeed",
            source_id=key,
            url=url,
            apply_url=apply_url,
            title=title,
            company=_text(row.get("company")),
            location=_text(row.get("location")),
            description=html_to_text(_text(row.get("description"))),
            posted_at=_posted_at(row.get("date_posted")),
            # Indeed tags a job remote or says nothing: no tag is "unknown", not "on site".
            is_remote=True if (remote_search or _flag(row.get("is_remote"))) else None,
            employment_type=_employment(row.get("job_type")),
            extra={"search": search.id} if search else {},
        )
        _merge(found, job)
    return list(found.values())


def _merge(found: dict[str, RawJob], job: RawJob) -> None:
    """Keep the first copy of a job; take the employer's link and the remote flag from a later one."""
    old = found.get(job.source_id)
    if old is None:
        found[job.source_id] = job
        return
    if not old.apply_url and job.apply_url:
        old.apply_url = job.apply_url
    if job.is_remote and not old.is_remote:
        old.is_remote = True


# ---- running a search -----------------------------------------------------------------------

_STATUS = re.compile(r"status code (\d{3})")


def run_search(search: Search, hours: int) -> list[RawJob]:
    """One JobSpy call (one request to Indeed). Raises IndeedSearchError when the search failed.

    JobSpy does not raise when Indeed refuses a request or answers with an error: it logs
    the error, returns an empty table and puts the message in table.attrs["errors"]. That
    must show as a failure, never as "0 jobs"."""
    silence_jobspy()
    skipped_before = _counter.warnings
    frame = scrape_jobs(
        site_name="indeed",
        search_term=search.query,
        location=search.location,
        country_indeed=search.country,
        is_remote=search.remote,
        hours_old=hours,
        results_wanted=search.results_wanted,
        description_format="html",  # our own html_to_text makes the plain text (keeps mailto: addresses)
        verbose=None,               # leave the logger levels to silence_jobspy()
    )
    errors = (getattr(frame, "attrs", None) or {}).get("errors") or {}
    if errors:
        message = " ".join(str(v) for v in errors.values())
        match = _STATUS.search(message)
        raise IndeedSearchError(int(match.group(1)) if match else None)
    jobs = parse_rows(frame, search)
    rows = 0 if frame is None else len(frame)
    if not jobs and (rows or _counter.warnings > skipped_before):
        # Rows came back (or JobSpy skipped some) but none could be read: Indeed's answer changed.
        raise IndeedSearchError()
    return jobs


class Indeed(Source):
    id = "indeed"
    default_interval_minutes = 30
    gives_post_time = True
    timeout_seconds = 120.0

    def fetch(self, ctx: FetchContext) -> list[RawJob]:
        """Every search in config/indeed.yaml, one JobSpy call each.

        A search that fails does not stop the others. If every search that ran failed, the
        first error is raised, so the run records the source as failed. If at least one
        search worked, its jobs are returned and the failures are only counted in the log."""
        config = load_config()
        hours = hours_old(ctx.now, ctx.since, config)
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
            ctx.requests += 1
            try:
                jobs = run_search(search, hours)
            except Exception as exc:  # JobSpy can raise anything; one search never stops the others
                failed += 1
                first_error = first_error or exc
                failures.append(describe_error(exc))
                continue
            for job in jobs:
                _merge(found, job)
        # Date-only post times: no earlier than the window Indeed was asked for.
        floor = ctx.now - timedelta(hours=hours)
        for job in found.values():
            if job.posted_at is not None and job.posted_at < floor:
                job.posted_at = floor
        log.info(
            "indeed: searches=%d failed=%d skipped=%d window_hours=%d unique=%d",
            ran, failed, skipped, hours, len(found),
        )
        if failed:
            log.warning("indeed: %d of %d searches failed: %s", failed, ran, "; ".join(failures))
        if failed and failed == ran and first_error is not None:
            raise first_error
        return list(found.values())


SOURCES = [Indeed]
