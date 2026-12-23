"""LinkedIn from the owner's own laptop: the home worker's source (SCOPE.md section 3, M18).

LinkedIn refuses GitHub's servers (HTTP 429 on nine runs in ten) but answers a slow,
logged-out reader on a home connection. This source is that reader. It never runs in the
cloud collector (runs_on = "home"); collector/home.py runs it, started by Windows Task
Scheduler every few minutes.

The rules it keeps (CLAUDE.md, "LinkedIn"):
- Logged out only: no login, no cookies, no proxies, no challenge handling. The only
  client name sent is the project's own (User-Agent job-hunter/...).
- A random 12 to 20 seconds between any two requests (Pacer).
- The round stops at the first refusal: HTTP 429 or 999, or a redirect to a sign-in wall.
  The run loop then keeps this source off for a while, longer after each refusal in a row.
- No retries. A page that is neither a result list nor LinkedIn's own "no match" page is
  an error (parse_search raises), never "0 jobs".

Checked live on 22 Dec 2026 from a home connection, 6 requests 13 to 17 seconds apart:
- GET https://www.linkedin.com/jobs/search with keywords, location, f_WT=2 (remote),
  f_TPR=r<seconds> and sortBy=DD answered 200 with the same job cards as the guest
  endpoint (collector/sources/linkedin.py parses both), 21, 60 and 16 cards. Every card
  was inside the asked window; the newest was 3 minutes old.
- A keyword that matches nothing is ignored: the page showed the place's newest jobs. So
  nothing here trusts the keywords: the pipeline's title rule decides.
- A window with no jobs answered 200 with a full page and a "no-results" block.
- GET .../jobs-guest/jobs/api/jobPosting/<id> answered 200 and parsed (description,
  employment type). The public job page (/jobs/view/<id>) answered 429 on its one try,
  so job pages are read through the guest endpoint.

One round (config/linkedin_home.yaml):
1. The "always" searches, then the next rotate_per_round "rotate" searches. One page each.
2. Jobs that wait from earlier rounds (the backlog) join the list.
3. The pipeline drops jobs it has seen and applies the title rule; for each survivor it
   calls fetch_details(), best search first, newest first. At most max_details_per_round
   job pages are read. The rest go to the backlog, and so does every job whose page was
   refused, so a found job is not lost when LinkedIn says "slow down".
4. One employer often posts the same job once per city (seven copies of one post were seen
   in the first live round). Within a round, a job with the same company and title as one
   just read takes that page's text instead of a request of its own.
5. Job pages are the scarce thing: the pilot measured about 10 answered requests an hour
   from a home connection. So a job of a search marked save_from_card (the searches in
   Pakistan, where the search card alone says the job can be applied for) is not lost when
   no page can be had: after card_wait_minutes it is passed on as its card, with no post
   text and extra["card_only"] set. Jobs of the other searches wait, and are dropped when
   they have waited too long: without the post nothing says who may apply.

The backlog and the round counter live in one small file on this machine
(private/home_worker/state.json, never committed): titles and companies of public job
posts, no personal data.
"""

from __future__ import annotations

import dataclasses
import json
import logging
import re
import random
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

import httpx
import yaml

from collector.log import describe_error
from collector.pipeline.normalise import norm_company, norm_title
from collector.sources.base import FetchContext, RawJob, Source, SourceTimeout
from collector.sources.linkedin import DETAIL_URL, JOB_URL, Detail, parse_detail, parse_search
from collector.text import parse_time

log = logging.getLogger("collector.linkedin_home")

ROOT = Path(__file__).resolve().parents[2]
SEARCH_URL = "https://www.linkedin.com/jobs/search"
CONFIG = ROOT / "config" / "linkedin_home.yaml"
STATE_FILE = ROOT / "private" / "home_worker" / "state.json"

# What kind of answer is wanted, and English for the "3 minutes ago" text the parser reads.
PAGE_HEADERS = {"Accept": "text/html,*/*;q=0.5", "Accept-Language": "en"}
# Paths LinkedIn sends a logged-out reader to when it wants a sign-in instead.
WALL_PATHS = ("/authwall", "/login", "/checkpoint", "/uas/", "/signup")
MIN_PACE_SECONDS = 12.0
MAX_WINDOW_HOURS = 48.0
DEADLINE_MARGIN_SECONDS = 25.0   # a request is not started with less than this left


# ---- the plan ---------------------------------------------------------------


@dataclass(frozen=True)
class HomeSearch:
    name: str
    location: str
    remote_only: bool
    keywords: str
    window_hours: float
    priority: int
    save_from_card: bool = False   # its jobs are worth showing without their page


def _search(row: Any) -> HomeSearch:
    if not isinstance(row, dict) or not row.get("name") or not row.get("location"):
        raise ValueError("linkedin_home.yaml: a search needs a name and a location")
    return HomeSearch(
        name=str(row["name"]),
        location=str(row["location"]),
        remote_only=bool(row.get("remote_only")),
        keywords=str(row.get("keywords") or ""),
        window_hours=float(row.get("window_hours") or 2),
        priority=int(row.get("priority") or 3),
        save_from_card=bool(row.get("save_from_card")),
    )


@dataclass(frozen=True)
class HomeConfig:
    pace: tuple[float, float]
    max_details: int
    card_wait: timedelta
    backlog_max_age: timedelta
    backlog_max: int
    rotate_per_round: int
    always: tuple[HomeSearch, ...]
    rotate: tuple[HomeSearch, ...]


def load_config(path: Path | None = None) -> HomeConfig:
    raw = yaml.safe_load((path or CONFIG).read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("linkedin_home.yaml is not a mapping")
    pace = raw.get("pace_seconds") or [12, 20]
    if not (isinstance(pace, list) and len(pace) == 2):
        raise ValueError("linkedin_home.yaml: pace_seconds is a pair, e.g. [12, 20]")
    low, high = float(pace[0]), float(pace[1])
    if low < MIN_PACE_SECONDS or high < low:
        raise ValueError("linkedin_home.yaml: pace_seconds must be at least 12 and in order")
    always = tuple(_search(r) for r in raw.get("always") or [])
    rotate = tuple(_search(r) for r in raw.get("rotate") or [])
    if not always and not rotate:
        raise ValueError("linkedin_home.yaml has no searches")
    return HomeConfig(
        pace=(low, high),
        max_details=max(0, int(raw.get("max_details_per_round", 8))),
        card_wait=timedelta(minutes=max(0.0, float(raw.get("card_wait_minutes", 15)))),
        backlog_max_age=timedelta(hours=float(raw.get("backlog_max_age_hours", 12))),
        backlog_max=max(0, int(raw.get("backlog_max", 80))),
        rotate_per_round=max(0, int(raw.get("rotate_per_round", 2))),
        always=always,
        rotate=rotate,
    )


def round_searches(config: HomeConfig, round_number: int) -> list[HomeSearch]:
    """This round's searches: every "always" one, then the next few "rotate" ones."""
    searches = list(config.always)
    if config.rotate and config.rotate_per_round:
        count = min(config.rotate_per_round, len(config.rotate))
        start = (round_number * count) % len(config.rotate)
        searches += [config.rotate[(start + i) % len(config.rotate)] for i in range(count)]
    return searches


def search_params(search: HomeSearch, now: datetime, since: datetime) -> dict[str, str]:
    """The search's own window, widened to cover the time since the last good round
    (the laptop was asleep), at most 48 hours."""
    gap_hours = (now - since).total_seconds() / 3600
    hours = min(max(search.window_hours, gap_hours), MAX_WINDOW_HOURS)
    params = {
        "keywords": search.keywords,
        "location": search.location,
        "f_TPR": f"r{int(hours * 3600)}",
        "sortBy": "DD",
    }
    if search.remote_only:
        params["f_WT"] = "2"
    return params


# ---- pacing -----------------------------------------------------------------


class Pacer:
    """Keeps a random gap between any two requests of one round."""

    def __init__(
        self,
        low: float,
        high: float,
        *,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        pick: Callable[[float, float], float] = random.uniform,
    ) -> None:
        self.low, self.high = low, high
        self._sleep, self._clock, self._pick = sleep, clock, pick
        self._last: float | None = None   # when the last request ended

    def wait(self, ctx: FetchContext) -> None:
        """Sleep until the next request may start. Raises SourceTimeout, without sleeping,
        when the wait and the request would not fit in the time this round has left."""
        delay = 0.0
        if self._last is not None:
            delay = max(0.0, self._pick(self.low, self.high) - (self._clock() - self._last))
        if ctx.remaining() < delay + DEADLINE_MARGIN_SECONDS:
            raise SourceTimeout()
        if delay:
            self._sleep(delay)

    def done(self) -> None:
        self._last = self._clock()


# ---- the backlog ------------------------------------------------------------


@dataclass
class Waiting:
    """A job found by a search whose own page has not been read yet."""
    job_id: str
    title: str
    company: str | None
    location: str | None
    posted_at: datetime | None
    is_remote: bool | None
    priority: int
    since: datetime          # when it first had to wait
    card_ok: bool = False    # found by a save_from_card search

    def to_job(self) -> RawJob:
        return RawJob(
            source="linkedin", source_id=self.job_id, url=f"{JOB_URL}/{self.job_id}", title=self.title,
            company=self.company, location=self.location, description="", posted_at=self.posted_at,
            is_remote=self.is_remote, details_needed=True,
        )


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


@dataclass
class HomeState:
    """The round counter and the backlog, kept in one JSON file on this machine."""
    round_number: int = 0
    waiting: dict[str, Waiting] = field(default_factory=dict)

    @classmethod
    def load(cls, path: Path) -> "HomeState":
        """A missing or damaged file is an empty state: the worker must never stop on it."""
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            state = cls(round_number=int(raw.get("round_number") or 0))
            for row in raw.get("waiting") or []:
                since = parse_time(row.get("since"))
                if not row.get("job_id") or not row.get("title") or since is None:
                    continue
                state.waiting[str(row["job_id"])] = Waiting(
                    job_id=str(row["job_id"]), title=str(row["title"]), company=row.get("company"),
                    location=row.get("location"), posted_at=parse_time(row.get("posted_at")),
                    is_remote=row.get("is_remote"), priority=int(row.get("priority") or 3), since=since,
                    card_ok=bool(row.get("card_ok")),
                )
            return state
        except (OSError, ValueError, TypeError, AttributeError):
            return cls()

    def save(self, path: Path) -> None:
        rows = [{**dataclasses.asdict(w), "posted_at": _iso(w.posted_at), "since": _iso(w.since)}
                for w in self.waiting.values()]
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"round_number": self.round_number, "waiting": rows}, indent=1),
                       encoding="utf-8")
        tmp.replace(path)

    def prune(self, now: datetime, max_age: timedelta, limit: int) -> None:
        """Drop jobs that waited too long; keep at most `limit`, best search and newest first."""
        kept = [w for w in self.waiting.values() if now - w.since <= max_age]
        kept.sort(key=lambda w: (w.priority, -(w.posted_at or w.since).timestamp()))
        self.waiting = {w.job_id: w for w in kept[:limit]}


# ---- the source -------------------------------------------------------------


# Job pages are the scarce thing here: LinkedIn allows this connection only a few requests
# an hour. A "Senior ..." title can only pass with its page (the rules keep it when the post
# asks for few years), and it rarely does, so such jobs get their page after all the others.
_SENIOR_TITLE = re.compile(
    r"\b(?:senior|sr|staff|principal|lead|head|director|manager|architect|vp|chief)\b", re.IGNORECASE)
SENIOR_LAST = 10


def _rank(priority: int, title: str | None) -> int:
    """The order job pages are read in: the search's priority, senior titles after the rest."""
    if priority < SENIOR_LAST and _SENIOR_TITLE.search(title or ""):
        return priority + SENIOR_LAST
    return priority


def _blocked(response: httpx.Response) -> httpx.HTTPStatusError:
    return httpx.HTTPStatusError("sign-in wall", request=response.request, response=response)


def _is_wall(response: httpx.Response) -> bool:
    """True when the answer is LinkedIn's sign-in wall, reached directly or by a redirect."""
    paths = [response.url.path] + [r.headers.get("location", "") for r in response.history]
    if response.is_redirect:
        paths.append(response.headers.get("location", ""))
    return any(mark in path for path in paths for mark in WALL_PATHS)


class LinkedInHome(Source):
    id = "linkedin_home"
    runs_on = "home"
    default_interval_minutes = 10        # Task Scheduler starts a round about every 20 minutes
    back_off_when_throttled = True
    gives_post_time = True
    timeout_seconds = 200.0              # the searches of one round, paced
    details_budget_seconds = 300.0       # the job pages of one round, paced
    first_cooldown_minutes = 12          # a refusal clears in about a minute; skip one round
    max_cooldown_minutes = 180

    def __init__(
        self,
        config: HomeConfig | None = None,
        *,
        state_file: Path | None = None,
        pacer: Pacer | None = None,
    ) -> None:
        self._config = config
        self._pacer = pacer
        self.state_file = state_file or STATE_FILE
        self.state = HomeState()
        self.metrics: dict[str, Any] = {}
        self._priority: dict[str, int] = {}
        self._card_ok: set[str] = set()
        self._pages: dict[tuple[str, str], Detail] = {}

    # -- one round --

    def _begin(self, now: datetime) -> HomeConfig:
        config = self._config or load_config()
        if self._pacer is None:
            self._pacer = Pacer(*config.pace)
        self.config = config
        self.state = HomeState.load(self.state_file)
        self.state.prune(now, config.backlog_max_age, config.backlog_max)
        self.metrics = {"searches": 0, "searches_ok": 0, "details": 0, "details_ok": 0, "cards": 0,
                        "blocked": None, "blocked_at": None, "newest_minutes": None, "waiting": 0,
                        "details_shared": 0, "card_only": 0, "by_search": {}}
        self._priority = {}
        self._card_ok = set()
        self._pages = {}
        return config

    def _refused(self, where: str, exc: httpx.HTTPStatusError) -> None:
        self.metrics["blocked"] = exc.response.status_code
        self.metrics["blocked_at"] = where
        log.warning("linkedin_home: refused at %s (%s): this round stops here", where, describe_error(exc))

    def _get(self, ctx: FetchContext, url: str, params: dict[str, str] | None = None) -> str:
        """One paced request. A sign-in wall counts as a refusal, like a 429."""
        assert self._pacer is not None
        self._pacer.wait(ctx)
        try:
            response = ctx.get(url, params=params, headers=PAGE_HEADERS)
        finally:
            self._pacer.done()
        if _is_wall(response):
            ctx.throttle = _blocked(response)
            raise ctx.throttle
        return response.text

    def fetch(self, ctx: FetchContext) -> list[RawJob]:
        config = self._begin(ctx.now)
        searches = round_searches(config, self.state.round_number)
        self.state.round_number += 1
        found: dict[str, RawJob] = {}
        newest: datetime | None = None
        for search in searches:
            try:
                self.metrics["searches"] += 1
                markup = self._get(ctx, SEARCH_URL, search_params(search, ctx.now, ctx.since))
            except SourceTimeout:
                self.metrics["searches"] -= 1
                break   # out of time: keep what the round has
            except httpx.HTTPStatusError as exc:
                if ctx.throttle is None:
                    raise
                self._refused("search", exc)
                if found or self.state.waiting:
                    break   # keep what the round has; the run loop records the refusal
                raise
            page = parse_search(markup, now=ctx.now, remote=True if search.remote_only else None)
            self.metrics["searches_ok"] += 1
            self.metrics["cards"] += len(page)
            self.metrics["by_search"][search.name] = len(page)   # the search's name from the config, and a count
            for job in page:
                self._priority[job.source_id] = min(_rank(search.priority, job.title),
                                                    self._priority.get(job.source_id, 99))
                if search.save_from_card:
                    self._card_ok.add(job.source_id)
                old = found.get(job.source_id)
                if old is None:
                    found[job.source_id] = job
                elif job.is_remote and not old.is_remote:
                    found[job.source_id] = dataclasses.replace(old, is_remote=True)
                if job.posted_at and (newest is None or job.posted_at > newest):
                    newest = job.posted_at
        if newest is not None:
            self.metrics["newest_minutes"] = max(0, int((ctx.now - newest).total_seconds() // 60))
        for waiting in self.state.waiting.values():
            if waiting.card_ok:
                self._card_ok.add(waiting.job_id)
            if waiting.job_id not in found:
                found[waiting.job_id] = waiting.to_job()
                self._priority[waiting.job_id] = _rank(waiting.priority, waiting.title)
        jobs = sorted(found.values(), key=lambda j: (
            self._priority.get(j.source_id, 99), -(j.posted_at or ctx.now).timestamp()))
        log.info("linkedin_home: searches=%d ok=%d cards=%d unique=%d waiting=%d",
                 self.metrics["searches"], self.metrics["searches_ok"], self.metrics["cards"],
                 len(jobs), len(self.state.waiting))
        return jobs

    def _wait(self, ctx: FetchContext, job: RawJob) -> SourceTimeout:
        """Put a job in the backlog; returns the signal that makes the pipeline retry it."""
        if job.title and job.source_id not in self.state.waiting:
            self.state.waiting[job.source_id] = Waiting(
                job_id=job.source_id, title=job.title, company=job.company, location=job.location,
                posted_at=job.posted_at, is_remote=job.is_remote,
                priority=self._priority.get(job.source_id, 3), since=ctx.now,
                card_ok=job.source_id in self._card_ok,
            )
        return SourceTimeout()

    def _without_page(self, ctx: FetchContext, job: RawJob) -> RawJob:
        """No page for this job in this round. A job that may be saved from its card, and has
        waited long enough for a page, is passed on as it is; any other job waits (raises)."""
        waited = self.state.waiting.get(job.source_id)
        if (job.source_id in self._card_ok and waited is not None
                and ctx.now - waited.since >= self.config.card_wait):
            del self.state.waiting[job.source_id]
            self.metrics["card_only"] += 1
            return dataclasses.replace(job, details_needed=False, extra={**job.extra, "card_only": True})
        raise self._wait(ctx, job)

    @staticmethod
    def _same_post(job: RawJob) -> tuple[str, str] | None:
        """Company and title, normalised: one employer often posts the same job once per city."""
        company, title = norm_company(job.company), norm_title(job.title)
        return (company, title) if company and title else None

    def _filled(self, job: RawJob, detail: Detail) -> RawJob:
        return dataclasses.replace(
            job,
            description=detail.description,
            employment_type=detail.employment_type or job.employment_type,
            apply_url=detail.apply_url or job.apply_url,
            details_needed=False,
        )

    def fetch_details(self, ctx: FetchContext, job: RawJob) -> RawJob:
        same = self._same_post(job)
        if same in self._pages:
            # The same post in another city, read a moment ago: no second request for it.
            self.state.waiting.pop(job.source_id, None)
            self.metrics["details_shared"] += 1
            return self._filled(job, self._pages[same])
        if ctx.throttle or self.metrics.get("details", 0) >= self.config.max_details:
            return self._without_page(ctx, job)
        try:
            self.metrics["details"] += 1
            markup = self._get(ctx, f"{DETAIL_URL}/{job.source_id}")
        except SourceTimeout:
            self.metrics["details"] -= 1
            return self._without_page(ctx, job)
        except httpx.HTTPStatusError as exc:
            if ctx.throttle is None:
                self.state.waiting.pop(job.source_id, None)   # gone (404) or broken: do not retry
                raise
            self._refused("job page", exc)
            return self._without_page(ctx, job)
        self.state.waiting.pop(job.source_id, None)
        detail = parse_detail(markup)   # ValueError: the pipeline counts it and moves on
        self.metrics["details_ok"] += 1
        if same:
            self._pages[same] = detail
        return self._filled(job, detail)

    def finish(self, now: datetime | None = None) -> dict[str, Any]:
        """After the run: save the backlog and return this round's request counts."""
        now = now or datetime.now(timezone.utc)
        config = getattr(self, "config", None)
        if config is not None:
            self.state.prune(now, config.backlog_max_age, config.backlog_max)
            self.state.save(self.state_file)
        self.metrics["waiting"] = len(self.state.waiting)
        return dict(self.metrics)


SOURCES = [LinkedInHome]
