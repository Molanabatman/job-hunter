"""The source adapter interface. Every source in this folder follows it.

A source module defines one or more Source subclasses and lists them in a
module-level SOURCES list. registry.py finds them automatically, so adding a
source never means editing a shared file.

Rules for adapters:
- Make HTTP requests only through the FetchContext (ctx.get, ctx.get_json,
  ctx.get_text). It applies the source's deadline, a User-Agent and timeouts,
  and counts requests.
- Keep parsing separate from fetching: a pure parse function turns a payload
  into RawJobs, so tests run on saved fixtures without the network.
- Return every post from the list, matched or not. The pipeline removes
  duplicates, applies freshness and rules. Do not filter by keyword here,
  except where a source's own search parameters do it (LinkedIn, Indeed).
- Never log post content, names or addresses. Log counts only (see collector/log.py).
- Times are UTC-aware datetimes (use collector.text.parse_time).
"""

from __future__ import annotations

import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, ClassVar

import httpx

DEFAULT_USER_AGENT = "job-hunter/0.1 (personal job search; low volume)"
PER_REQUEST_TIMEOUT = 20.0


class SourceTimeout(Exception):
    """The source used up its time budget for this run."""


class ResponseTooLarge(Exception):
    """A response body went past the caller's size limit and was not read to its end."""


THROTTLE_STATUSES = frozenset({429, 999})


@dataclass
class RawJob:
    """One post as a source returned it, before any filtering."""

    source: str                       # the Source.id, e.g. "hn"
    source_id: str                    # stable ID within the source
    url: str                          # link to the post
    title: str | None                 # None for free-text posts (HN, X, Reddit)
    company: str | None
    location: str | None              # as the source states it
    description: str                  # plain text, HTML removed ("" until details are fetched)
    posted_at: datetime | None        # UTC; None if the source gives no post time
    apply_url: str | None = None      # the company's own apply link, when known
    is_remote: bool | None = None     # the source's own remote flag, if it has one
    employment_type: str | None = None  # the source's own type tag, if any (raw text)
    free_text: bool = False           # True when there is no real title (HN, X, Reddit)
    details_needed: bool = False      # True when description must come from fetch_details()
    extra: dict[str, Any] = field(default_factory=dict)  # source-specific; never logged

    @property
    def seen_key(self) -> str:
        return f"{self.source}:{self.source_id}"


class FetchContext:
    """What a source gets for one run: the time window, and an HTTP client
    bound to the source's deadline."""

    def __init__(
        self,
        client: httpx.Client,
        now: datetime,
        since: datetime,
        last_ok_at: datetime | None,
        timeout_seconds: float,
        state: dict[str, Any] | None = None,
    ) -> None:
        self.client = client
        self.now = now                  # run start, UTC
        self.since = since              # fetch posts newer than this, UTC
        self.last_ok_at = last_ok_at    # last good run of this source, or None
        self.deadline = time.monotonic() + timeout_seconds
        self.requests = 0               # HTTP requests made, for health stats
        self.throttle: httpx.HTTPStatusError | None = None
        self.state = state if state is not None else {}  # extra handles (e.g. the store)
        # Set by a source that reads many unknown sites (company boards): a body past this
        # many bytes (after decompression) is dropped with ResponseTooLarge. None: no limit.
        self.max_response_bytes: int | None = None

    def remaining(self) -> float:
        return self.deadline - time.monotonic()

    def check_deadline(self) -> None:
        if self.remaining() <= 0:
            raise SourceTimeout()

    def get(
        self,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        timeout: float = PER_REQUEST_TIMEOUT,
    ) -> httpx.Response:
        """GET with the deadline applied. Raises httpx.HTTPStatusError on 4xx/5xx."""
        self.check_deadline()
        self.requests += 1
        timeout = max(1.0, min(timeout, self.remaining()))
        if self.max_response_bytes is not None:
            return self._get_limited(url, params, headers, timeout, self.max_response_bytes)
        response = self.client.get(url, params=params, headers=headers, timeout=timeout)
        self._raise_for_status(response)
        return response

    def _raise_for_status(self, response: httpx.Response) -> None:
        try:
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            if response.status_code in THROTTLE_STATUSES:
                self.throttle = exc
            raise

    def _get_limited(self, url: str, params: Any, headers: Any, timeout: float, limit: int) -> httpx.Response:
        """GET that reads the body piece by piece: it stops at the size limit and at the
        source's deadline (the per-request timeout alone does not bound a body that keeps
        coming). The response it returns behaves like any other."""
        with self.client.stream("GET", url, params=params, headers=headers, timeout=timeout) as response:
            if response.is_error:
                response.read()
            self._raise_for_status(response)
            declared = response.headers.get("content-length", "")
            if declared.isdigit() and int(declared) > limit:
                raise ResponseTooLarge()
            size = 0
            chunks: list[bytes] = []
            for chunk in response.iter_bytes():
                size += len(chunk)
                if size > limit:
                    raise ResponseTooLarge()
                self.check_deadline()
                chunks.append(chunk)
            # The pieces are already decompressed, so the headers that describe the wire form go.
            kept = [(k, v) for k, v in response.headers.multi_items()
                    if k.lower() not in ("content-encoding", "content-length", "transfer-encoding")]
            return httpx.Response(response.status_code, headers=kept, content=b"".join(chunks),
                                  request=response.request)

    def get_json(self, url: str, **kwargs) -> Any:
        return self.get(url, **kwargs).json()

    def get_text(self, url: str, **kwargs) -> str:
        return self.get(url, **kwargs).text


def new_http_client() -> httpx.Client:
    return httpx.Client(
        headers={"User-Agent": DEFAULT_USER_AGENT, "Accept": "application/json, */*;q=0.5"},
        follow_redirects=True,
        http2=False,
    )


class Source(ABC):
    """A job source. Subclasses set the class attributes and implement fetch()."""

    id: ClassVar[str]                        # matches sources.id in the database
    default_interval_minutes: ClassVar[int]  # used when the sources row is first created
    gives_post_time: ClassVar[bool] = True   # False: the first run only records what exists
    timeout_seconds: ClassVar[float] = 60.0  # this source's whole budget per run
    free_text: ClassVar[bool] = False        # True when posts have no real title (HN, X, Reddit)
    default_enabled: ClassVar[bool] = True   # False: the sources row starts switched off (trials, paid)
    kind: ClassVar[str] = "jobs"             # "leads": project leads (collector/pipeline/leads.py), not jobs
    requires_setting: ClassVar[str | None] = None  # runs only while this boolean setting is true
    back_off_when_throttled: ClassVar[bool] = False
    runs_on: ClassVar[str] = "cloud"         # "home": only the home worker runs it (collector/home.py)
    details_budget_seconds: ClassVar[float | None] = None   # time for fetch_details in one run; None: the default
    first_cooldown_minutes: ClassVar[int | None] = None     # wait after the first refusal; None: the default
    max_cooldown_minutes: ClassVar[int | None] = None       # the longest wait after repeated refusals

    def interval_minutes(self, now: datetime, configured: int) -> int:
        """How long to wait between runs. Override for schedules that vary."""
        return configured

    def ready(self, settings: dict[str, Any], now: datetime) -> bool:
        """A last check before a due source runs, on the settings table. Override
        for a source that only fills in for another one (the LinkedIn fallback)."""
        return True

    @abstractmethod
    def fetch(self, ctx: FetchContext) -> list[RawJob]:
        """Fetch the newest posts (at least those newer than ctx.since)."""

    def fetch_details(self, ctx: FetchContext, job: RawJob) -> RawJob:
        """Fill in job.description for a job with details_needed=True.
        Called only for new jobs that passed the title rule."""
        return job


class BoardClient(ABC):
    """One company-board system (Greenhouse, Lever, Ashby). Clients live in
    collector/sources/boards/<ats>.py and expose CLIENT = <their class>.
    The "ats" source (collector/sources/ats.py) picks which boards to poll.

    Jobs from boards use source="ats", source_id=f"{ats}:{slug}:{job_id}",
    and extra={"ats": ats, "slug": slug, "job_id": job_id}.
    """

    ats: ClassVar[str]  # "greenhouse" | "lever" | "ashby" | ...
    # True when list_jobs asks the board for recent postings only, so an empty answer
    # says "nothing new", not "no jobs": such a board is never left for a day or two.
    lists_recent_only: ClassVar[bool] = False
    # How this system is asked: requests at once, and the least time between two request
    # starts. None means the source's own defaults. Set for a system that limits callers tightly.
    at_once: ClassVar[int | None] = None
    gap_seconds: ClassVar[float | None] = None
    # The most boards of this system one run asks. Such a system gets its own queue of due
    # boards, so its backlog never takes the other systems' places. None: no limit of its own.
    max_per_run: ClassVar[int | None] = None

    @abstractmethod
    def list_jobs(self, ctx: FetchContext, slug: str, company: str | None) -> list[RawJob]:
        """Every open job on one company's board: one request where possible."""

    def job_details(self, ctx: FetchContext, job: RawJob) -> RawJob:
        """Fill in the description when the list had none (details_needed=True)."""
        return job

    @abstractmethod
    def board_slugs_in(self, text: str) -> set[str]:
        """Board slugs of this system found in links inside text (for auto-grow)."""
