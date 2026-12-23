"""The home LinkedIn worker's source: the plan, the pacing, stopping at the first refusal and
the backlog. No network and no real waiting: requests go to an httpx mock transport and the
pacer gets a fake clock.

linkedin_search.html is the anonymised guest search page (the public search page carries the
same job cards, checked live on 22 Dec 2026). linkedin_public_empty.html is made up in the
layout of the public page's real "no match" answer.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest

from collector.pipeline.rules import Rules
from collector.pipeline.run import Pipeline, run_collector
from collector.pipeline.store import MemoryStore
from collector.sources import linkedin_home
from collector.sources.base import DEFAULT_USER_AGENT, FetchContext, RawJob, SourceTimeout, new_http_client
from collector.sources.linkedin import parse_search
from collector.sources.linkedin_home import (
    HomeConfig,
    HomeSearch,
    HomeState,
    LinkedInHome,
    Pacer,
    Waiting,
    load_config,
    round_searches,
    search_params,
)
from collector.sources.registry import all_sources, cloud_sources, home_sources

FIXTURES = Path(__file__).parent / "fixtures"
NOW = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)
SEARCH_PATH = "/jobs/search"
DETAIL_PATH = "/jobs-guest/jobs/api/jobPosting/"
ALL_IDS = [f"440000000{n}" for n in range(1, 7)]


def fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def search(name="pk", priority=1, **kw) -> HomeSearch:
    return HomeSearch(name=name, location=kw.pop("location", "Pakistan"), remote_only=kw.pop("remote_only", True),
                      keywords=kw.pop("keywords", ""), window_hours=kw.pop("window_hours", 2), priority=priority,
                      save_from_card=kw.pop("save_from_card", False))


def config(always=None, rotate=(), **kw) -> HomeConfig:
    return HomeConfig(
        pace=(12.0, 20.0), max_details=kw.pop("max_details", 8),
        card_wait=timedelta(minutes=kw.pop("card_wait_minutes", 15)),
        backlog_max_age=timedelta(hours=kw.pop("max_age_hours", 12)), backlog_max=kw.pop("backlog_max", 80),
        rotate_per_round=kw.pop("rotate_per_round", 2),
        always=tuple([search()] if always is None else always), rotate=tuple(rotate),
    )


class FakeTime:
    """A clock that only moves when the pacer sleeps."""

    def __init__(self) -> None:
        self.now = 0.0
        self.slept: list[float] = []

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds

    def clock(self) -> float:
        return self.now


class Site:
    """A mock LinkedIn: records requests; answers per path can be set per call."""

    def __init__(self, search_status=(), detail_status=(), search_page=None, redirect=None):
        self.search_page = fixture("linkedin_search.html") if search_page is None else search_page
        self.detail_page = fixture("linkedin_job.html")
        self.search_status = list(search_status)   # one per search, then 200
        self.detail_status = list(detail_status)   # one per job page, then 200
        self.redirect = redirect
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        if path == SEARCH_PATH:
            if self.redirect:
                return httpx.Response(302, headers={"Location": self.redirect})
            status = self.search_status.pop(0) if self.search_status else 200
            return httpx.Response(status, text=self.search_page if status == 200 else "slow down")
        if path.startswith(DETAIL_PATH):
            status = self.detail_status.pop(0) if self.detail_status else 200
            return httpx.Response(status, text=self.detail_page if status == 200 else "slow down")
        return httpx.Response(200, text="<html><body><h1>Sign in</h1></body></html>")

    @property
    def searches(self):
        return [r for r in self.requests if r.url.path == SEARCH_PATH]

    @property
    def details(self):
        return [r for r in self.requests if r.url.path.startswith(DETAIL_PATH)]


def make(tmp_path, site, cfg=None, timeout=200.0, since=timedelta(hours=1)):
    clock = FakeTime()
    source = LinkedInHome(cfg or config(), state_file=tmp_path / "state.json",
                          pacer=Pacer(12, 20, sleep=clock.sleep, clock=clock.clock, pick=lambda low, high: 15.0))
    client = httpx.Client(transport=httpx.MockTransport(site), follow_redirects=True,
                          headers={"User-Agent": DEFAULT_USER_AGENT})
    ctx = FetchContext(client, NOW, NOW - since, None, timeout)
    return source, ctx, clock


# ---- the plan ---------------------------------------------------------------


def test_the_shipped_config_loads_and_keeps_the_slow_pace():
    cfg = load_config()
    assert cfg.pace[0] >= 12 and cfg.pace[1] >= cfg.pace[0]
    assert cfg.always and cfg.always[0].location == "Pakistan" and cfg.always[0].remote_only
    names = [s.name for s in cfg.always + cfg.rotate]
    assert len(names) == len(set(names))


def test_the_shipped_plan_stays_inside_what_linkedin_answers():
    """The pilot measured about 10 answered requests an hour. Three rounds an hour (the task's
    20 minutes) of the searches and the job pages must stay near that."""
    cfg = load_config()
    a_round = len(round_searches(cfg, 0)) + cfg.max_details
    assert a_round * 3 <= 12


def test_only_searches_in_pakistan_may_save_a_job_from_its_card():
    """Elsewhere the card does not say who may apply: such a job needs its page."""
    cfg = load_config()
    marked = [s for s in cfg.always + cfg.rotate if s.save_from_card]
    assert marked and all(s.location == "Pakistan" for s in marked)
    assert cfg.always[0].save_from_card and cfg.card_wait >= timedelta(minutes=10)


@pytest.mark.parametrize("text", [
    "pace_seconds: [5, 20]\nalways: [{name: a, location: Pakistan}]",     # faster than the rule allows
    "pace_seconds: [20, 12]\nalways: [{name: a, location: Pakistan}]",
    "pace_seconds: [12, 20]",                                              # no searches
    "pace_seconds: [12, 20]\nalways: [{name: a}]",                         # a search without a place
    "- not a mapping",
])
def test_a_bad_config_is_refused(tmp_path, text):
    path = tmp_path / "linkedin_home.yaml"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(ValueError):
        load_config(path)


def test_each_round_runs_the_always_searches_and_the_next_rotating_ones():
    rotate = [search(n, 3) for n in "abcde"]
    cfg = config(rotate=rotate)
    rounds = [[s.name for s in round_searches(cfg, n)] for n in range(5)]
    assert rounds == [["pk", "a", "b"], ["pk", "c", "d"], ["pk", "e", "a"], ["pk", "b", "c"], ["pk", "d", "e"]]
    assert [s.name for s in round_searches(config(rotate=rotate, rotate_per_round=0), 3)] == ["pk"]
    assert [s.name for s in round_searches(config(rotate=rotate[:1], rotate_per_round=4), 3)] == ["pk", "a"]


def test_search_window_covers_the_time_the_laptop_was_asleep_up_to_48_hours():
    s = search(window_hours=2, keywords='"AI engineer" OR n8n')
    assert search_params(s, NOW, NOW - timedelta(minutes=20)) == {
        "keywords": '"AI engineer" OR n8n', "location": "Pakistan", "f_TPR": "r7200", "sortBy": "DD", "f_WT": "2"}
    assert search_params(s, NOW, NOW - timedelta(hours=9))["f_TPR"] == f"r{9 * 3600}"
    assert search_params(s, NOW, NOW - timedelta(days=9))["f_TPR"] == f"r{48 * 3600}"
    assert "f_WT" not in search_params(search(remote_only=False), NOW, NOW)


# ---- pacing -----------------------------------------------------------------


def test_the_pacer_keeps_the_gap_between_requests(tmp_path):
    _, ctx, clock = make(tmp_path, Site())
    pacer = Pacer(12, 20, sleep=clock.sleep, clock=clock.clock, pick=lambda low, high: 15.0)
    pacer.wait(ctx)
    assert clock.slept == []            # nothing before the first request
    pacer.done()
    clock.now += 4                      # 4 seconds of other work
    pacer.wait(ctx)
    assert clock.slept == [11.0]        # the rest of the 15


def test_the_pacer_never_starts_a_wait_that_does_not_fit(tmp_path):
    _, ctx, clock = make(tmp_path, Site(), timeout=30.0)
    pacer = Pacer(12, 20, sleep=clock.sleep, clock=clock.clock, pick=lambda low, high: 15.0)
    pacer.done()
    with pytest.raises(SourceTimeout):
        pacer.wait(ctx)                 # 15 s of waiting plus a request needs more than 30 s
    assert clock.slept == []


# ---- a round's searches -----------------------------------------------------


def test_fetch_reads_the_public_search_page_slowly_and_logged_out(tmp_path):
    site = Site()
    cfg = config(always=[search("pk", 1)], rotate=[search("ai", 3, location="Worldwide", keywords="ai")],
                 rotate_per_round=1)
    source, ctx, clock = make(tmp_path, site, cfg)
    jobs = source.fetch(ctx)

    assert [r.url.path for r in site.requests] == [SEARCH_PATH, SEARCH_PATH]
    assert clock.slept == [15.0]                                   # one wait, between the two
    for request in site.requests:
        assert request.url.host == "www.linkedin.com"
        assert request.headers["user-agent"] == DEFAULT_USER_AGENT  # the honest client name
        assert "cookie" not in request.headers and "authorization" not in request.headers
        assert request.headers["accept-language"] == "en"
    assert site.requests[0].url.params["location"] == "Pakistan"
    assert site.requests[0].url.params["f_WT"] == "2"
    assert site.requests[1].url.params["keywords"] == "ai"

    assert sorted(j.source_id for j in jobs) == ALL_IDS
    assert {j.source for j in jobs} == {"linkedin"}                # shared with the cloud LinkedIn source
    assert all(j.details_needed and j.is_remote for j in jobs)
    assert source.metrics["searches"] == 2 and source.metrics["searches_ok"] == 2
    assert source.metrics["cards"] == 12 and source.metrics["blocked"] is None
    assert source.metrics["newest_minutes"] is not None


def test_the_default_client_sends_no_cookies():
    with new_http_client() as client:
        assert not client.cookies and "cookie" not in {k.lower() for k in client.headers}


def test_jobs_come_back_best_search_first_then_newest(tmp_path):
    site = Site()
    source, ctx, _ = make(tmp_path, site, config(always=[search("pk", 2)]))
    source.state_file.write_text(json.dumps({"round_number": 4, "waiting": [
        {"job_id": "9", "title": "Kotlin Developer", "company": "Larkfield", "location": "Lahore", "priority": 1,
         "posted_at": (NOW - timedelta(hours=3)).isoformat(), "is_remote": True, "since": (NOW - timedelta(hours=1)).isoformat()},
    ]}), encoding="utf-8")
    jobs = source.fetch(ctx)
    assert jobs[0].source_id == "9"                               # the waiting job came from a better search
    from collector.sources.linkedin_home import _rank

    senior = [_rank(2, j.title) > 2 for j in jobs[1:]]
    assert senior == sorted(senior) and any(senior) and not all(senior)   # senior titles come after the rest
    for group in (False, True):                                           # and each group is newest first
        times = [j.posted_at for j, s in zip(jobs[1:], senior) if s is group]
        assert times == sorted(times, reverse=True)
    assert source.state.round_number == 5


def test_an_empty_result_is_no_jobs_but_an_unknown_page_is_an_error(tmp_path):
    source, ctx, _ = make(tmp_path, Site(search_page=fixture("linkedin_public_empty.html")))
    assert source.fetch(ctx) == []
    assert source.metrics["searches_ok"] == 1

    assert parse_search(fixture("linkedin_public_empty.html"), now=NOW) == []
    source, ctx, _ = make(tmp_path, Site(search_page="<html><body><h1>Something new</h1></body></html>"))
    with pytest.raises(ValueError):
        source.fetch(ctx)


def test_the_round_stops_at_the_first_refused_search_and_keeps_what_it_has(tmp_path):
    site = Site(search_status=[200, 429])
    cfg = config(always=[search("a"), search("b"), search("c")])
    source, ctx, _ = make(tmp_path, site, cfg)
    jobs = source.fetch(ctx)
    assert len(site.searches) == 2                                 # the third search is never sent
    assert len(jobs) == 6 and ctx.throttle is not None
    assert source.metrics["blocked"] == 429 and source.metrics["blocked_at"] == "search"
    with pytest.raises(SourceTimeout):                             # and no job page is asked for
        source.fetch_details(ctx, jobs[0])
    assert site.details == []


@pytest.mark.parametrize("status", [429, 999])
def test_a_refusal_with_nothing_found_fails_the_round(tmp_path, status):
    site = Site(search_status=[status])
    source, ctx, _ = make(tmp_path, site, config(always=[search("a"), search("b")]))
    with pytest.raises(httpx.HTTPStatusError):
        source.fetch(ctx)
    assert len(site.requests) == 1 and ctx.throttle is not None


def test_a_sign_in_wall_counts_as_a_refusal(tmp_path):
    site = Site(redirect="https://www.linkedin.com/authwall?trk=x")
    source, ctx, _ = make(tmp_path, site, config(always=[search("a"), search("b")]))
    with pytest.raises(httpx.HTTPStatusError):
        source.fetch(ctx)
    assert len(site.searches) == 1 and ctx.throttle is not None
    assert source.metrics["blocked_at"] == "search"


def test_another_http_error_is_a_plain_failure_without_backing_off(tmp_path):
    source, ctx, _ = make(tmp_path, Site(search_status=[500]))
    with pytest.raises(httpx.HTTPStatusError):
        source.fetch(ctx)
    assert ctx.throttle is None and source.metrics["blocked"] is None


# ---- job pages and the backlog ----------------------------------------------


def test_job_pages_are_read_one_at_a_time_up_to_the_round_limit(tmp_path):
    site = Site()
    source, ctx, clock = make(tmp_path, site, config(max_details=2), timeout=400.0)
    jobs = source.fetch(ctx)
    read, waiting = [], []
    for job in jobs:
        try:
            read.append(source.fetch_details(ctx, job))
        except SourceTimeout:
            waiting.append(job.source_id)
    assert len(site.details) == 2 and len(read) == 2
    assert all(j.description and not j.details_needed for j in read)
    assert clock.slept == [15.0, 15.0]                             # search, wait, page, wait, page
    assert sorted(source.state.waiting) == sorted(waiting) and len(waiting) == 4
    metrics = source.finish(NOW)
    assert metrics["details"] == 2 and metrics["details_ok"] == 2 and metrics["waiting"] == 4
    assert len(json.loads(source.state_file.read_text(encoding="utf-8"))["waiting"]) == 4


def test_the_same_post_in_another_city_shares_one_page_read(tmp_path):
    site = Site()
    source, ctx, _ = make(tmp_path, site, config(max_details=1), timeout=400.0)
    first = source.fetch(ctx)[0]
    twin = RawJob(source="linkedin", source_id="77", url="https://example.com/77", title=first.title + " ",
                  company=(first.company or "").upper(), location="Karachi", description="", posted_at=NOW,
                  is_remote=True, details_needed=True)
    other = RawJob(source="linkedin", source_id="78", url="https://example.com/78", title="Another Role",
                   company=first.company, location="Karachi", description="", posted_at=NOW, details_needed=True)
    read = source.fetch_details(ctx, first)
    copy = source.fetch_details(ctx, twin)                         # over the limit, but needs no request
    assert copy.description == read.description and copy.source_id == "77" and copy.location == "Karachi"
    assert len(site.details) == 1 and source.metrics["details_shared"] == 1
    with pytest.raises(SourceTimeout):
        source.fetch_details(ctx, other)                           # a different job still waits its turn


def test_a_refused_job_page_ends_the_round_and_the_job_waits(tmp_path):
    site = Site(detail_status=[200, 429])
    source, ctx, _ = make(tmp_path, site, timeout=400.0)
    jobs = source.fetch(ctx)
    source.fetch_details(ctx, jobs[0])
    for job in jobs[1:]:
        with pytest.raises(SourceTimeout):
            source.fetch_details(ctx, job)
    assert len(site.details) == 2                                  # nothing after the refusal
    assert source.metrics["blocked"] == 429 and source.metrics["blocked_at"] == "job page"
    assert sorted(source.state.waiting) == sorted(j.source_id for j in jobs[1:])


def test_a_job_that_is_gone_is_not_kept_waiting(tmp_path):
    site = Site(detail_status=[404])
    source, ctx, _ = make(tmp_path, site, timeout=400.0)
    jobs = source.fetch(ctx)
    source.state.waiting[jobs[0].source_id] = Waiting(jobs[0].source_id, "x", None, None, None, True, 1, NOW)
    with pytest.raises(httpx.HTTPStatusError):
        source.fetch_details(ctx, jobs[0])
    assert jobs[0].source_id not in source.state.waiting and ctx.throttle is None


def test_waiting_jobs_come_back_next_round_even_when_no_search_shows_them(tmp_path):
    site = Site()
    source, ctx, _ = make(tmp_path, site, config(max_details=0), timeout=400.0)
    for job in source.fetch(ctx):
        with pytest.raises(SourceTimeout):
            source.fetch_details(ctx, job)
    source.finish(NOW)

    empty = Site(search_page=fixture("linkedin_public_empty.html"))
    again, ctx2, _ = make(tmp_path, empty, config(max_details=8), timeout=400.0)
    jobs = again.fetch(ctx2)
    assert sorted(j.source_id for j in jobs) == ALL_IDS
    done = again.fetch_details(ctx2, jobs[0])
    assert done.description and jobs[0].source_id not in again.state.waiting


# ---- saved from the card when no page can be had -----------------------------


def card_config(**kw) -> HomeConfig:
    return config(always=[search(save_from_card=True)], **kw)


def test_a_job_with_no_page_waits_first_then_is_passed_on_as_its_card(tmp_path):
    site = Site()
    source, ctx, _ = make(tmp_path, site, card_config(max_details=0), timeout=400.0)
    for job in source.fetch(ctx):
        with pytest.raises(SourceTimeout):                         # first sight: a page may still come
            source.fetch_details(ctx, job)
    source.finish(NOW)
    assert all(row["card_ok"] for row in json.loads(source.state_file.read_text(encoding="utf-8"))["waiting"])

    soon, ctx2, _ = make(tmp_path, site, card_config(max_details=0), timeout=400.0)
    ctx2.now = NOW + timedelta(minutes=10)                         # not long enough yet
    job = soon.fetch(ctx2)[0]
    with pytest.raises(SourceTimeout):
        soon.fetch_details(ctx2, job)
    soon.finish(ctx2.now)

    later, ctx3, _ = make(tmp_path, site, card_config(max_details=0), timeout=400.0)
    ctx3.now = NOW + timedelta(minutes=20)
    jobs = later.fetch(ctx3)
    passed = [later.fetch_details(ctx3, job) for job in jobs]
    assert len(passed) == 6 and len(site.details) == 0             # no request was made for them
    assert all(j.extra["card_only"] and not j.details_needed and j.description == "" for j in passed)
    assert all(j.title and j.url for j in passed)
    assert later.state.waiting == {} and later.finish(ctx3.now)["card_only"] == 6


def test_a_page_is_still_read_when_one_can_be_had(tmp_path):
    site = Site()
    source, ctx, _ = make(tmp_path, site, card_config(max_details=0), timeout=400.0)
    for job in source.fetch(ctx):
        with pytest.raises(SourceTimeout):
            source.fetch_details(ctx, job)
    source.finish(NOW)

    later, ctx2, _ = make(tmp_path, site, card_config(max_details=2), timeout=400.0)
    ctx2.now = NOW + timedelta(minutes=20)
    done = [later.fetch_details(ctx2, job) for job in later.fetch(ctx2)]
    assert [bool(j.description) for j in done] == [True, True, False, False, False, False]
    assert ["card_only" in j.extra for j in done] == [False, False, True, True, True, True]
    assert len(site.details) == 2 and later.metrics["card_only"] == 4


def test_a_refused_job_page_does_not_lose_the_jobs_that_waited(tmp_path):
    site = Site()
    source, ctx, _ = make(tmp_path, site, card_config(max_details=0), timeout=400.0)
    for job in source.fetch(ctx):
        with pytest.raises(SourceTimeout):
            source.fetch_details(ctx, job)
    source.finish(NOW)

    site.detail_status = [429]
    later, ctx2, _ = make(tmp_path, site, card_config(max_details=8), timeout=400.0)
    ctx2.now = NOW + timedelta(minutes=20)
    done = [later.fetch_details(ctx2, job) for job in later.fetch(ctx2)]
    assert len(site.details) == 1                                  # the round stopped at the refusal
    assert later.metrics["blocked"] == 429 and all(j.extra.get("card_only") for j in done)


def test_a_job_of_a_plain_search_is_never_passed_on_without_its_page(tmp_path):
    site = Site()
    source, ctx, _ = make(tmp_path, site, config(max_details=0), timeout=400.0)
    for job in source.fetch(ctx):
        with pytest.raises(SourceTimeout):
            source.fetch_details(ctx, job)
    source.finish(NOW)

    later, ctx2, _ = make(tmp_path, site, config(max_details=0), timeout=400.0)
    ctx2.now = NOW + timedelta(hours=3)
    for job in later.fetch(ctx2):
        with pytest.raises(SourceTimeout):
            later.fetch_details(ctx2, job)
    assert len(later.state.waiting) == 6 and later.metrics["card_only"] == 0


def test_the_round_counts_the_cards_each_search_showed(tmp_path):
    """So the report can tell a search that finds little from one LinkedIn answers with everything."""
    site = Site()
    two = config(always=[search("pk", 1), search("abroad", 2, location="Worldwide")])
    source, ctx, _ = make(tmp_path, site, two, timeout=400.0)
    source.fetch(ctx)
    assert source.finish(NOW)["by_search"] == {"pk": 6, "abroad": 6}


def test_a_job_found_by_two_searches_takes_the_card_mark_of_either(tmp_path):
    site = Site()
    both = config(always=[search("abroad", 2, location="Worldwide"), search("pk", 1, save_from_card=True)],
                  max_details=0)
    source, ctx, _ = make(tmp_path, site, both, timeout=400.0)
    for job in source.fetch(ctx):
        with pytest.raises(SourceTimeout):
            source.fetch_details(ctx, job)
    assert all(w.card_ok for w in source.state.waiting.values())


def test_an_older_state_file_without_the_card_mark_still_loads(tmp_path):
    path = tmp_path / "state.json"
    path.write_text(json.dumps({"round_number": 4, "waiting": [
        {"job_id": "1", "title": "Backend Developer", "priority": 2, "since": NOW.isoformat()}]}), encoding="utf-8")
    state = HomeState.load(path)
    assert state.round_number == 4 and state.waiting["1"].card_ok is False


def test_the_backlog_drops_old_jobs_and_keeps_the_best_when_full():
    state = HomeState()
    for n, (priority, hours) in enumerate([(3, 1), (1, 20), (1, 2), (2, 1), (3, 3)]):
        state.waiting[str(n)] = Waiting(str(n), "t", None, None, NOW - timedelta(hours=hours), True, priority,
                                        NOW - timedelta(hours=hours))
    state.prune(NOW, timedelta(hours=12), 3)
    assert list(state.waiting) == ["2", "3", "0"]                  # "1" waited too long; "4" did not fit


def test_a_damaged_state_file_is_an_empty_state(tmp_path):
    path = tmp_path / "state.json"
    path.write_text("{not json", encoding="utf-8")
    assert HomeState.load(path).waiting == {} and HomeState.load(tmp_path / "missing.json").round_number == 0
    path.write_text(json.dumps({"round_number": "x", "waiting": [{"job_id": "1"}, "odd"]}), encoding="utf-8")
    assert HomeState.load(path).waiting == {}


# ---- in the run loop --------------------------------------------------------


def test_it_is_a_home_source_and_the_cloud_collector_never_runs_it():
    assert isinstance(all_sources()["linkedin_home"], LinkedInHome)
    assert "linkedin_home" in home_sources() and "linkedin_home" not in cloud_sources()
    assert "linkedin" in cloud_sources() and all(s.runs_on == "home" for s in home_sources().values())
    assert linkedin_home.SOURCES == [LinkedInHome]


def run_round(store, source, client, now):
    return run_collector(store, {source.id: source}, "home", now=now, client=client)


def test_a_round_through_the_pipeline_saves_jobs_once_and_retries_the_ones_that_waited(tmp_path):
    store = MemoryStore()
    site = Site()
    clock = FakeTime()

    def worker(max_details):
        return LinkedInHome(config(max_details=max_details), state_file=tmp_path / "state.json",
                            pacer=Pacer(12, 20, sleep=clock.sleep, clock=clock.clock, pick=lambda a, b: 15.0))

    with httpx.Client(transport=httpx.MockTransport(site), follow_redirects=True) as client:
        first = worker(2)
        result = run_round(store, first, client, NOW)
        first.finish(NOW)
        stats = result["sources"]["linkedin_home"]
        fresh = stats["fresh"]
        assert stats["fetched"] == 6 and fresh >= 4                # one fixture job is weeks old
        assert stats["written"] == 2 and stats["deferred"] == fresh - 2
        assert {j["source"] for j in store.jobs} == {"linkedin"}
        assert store.sources["linkedin_home"]["last_ok_at"] == NOW

        second = worker(8)
        later = NOW + timedelta(minutes=12)
        result = run_round(store, second, client, later)
        second.finish(later)
        stats = result["sources"]["linkedin_home"]
        assert stats["written"] == fresh - 2 and stats["deferred"] == 0
        assert len(store.jobs) == fresh and len({j["source_id"] for j in store.jobs}) == fresh
        assert second.state.waiting == {}

        third = worker(8)
        result = run_round(store, third, client, later + timedelta(minutes=12))
        assert result["sources"]["linkedin_home"]["written"] == 0  # nothing is saved twice
        assert len(site.details) == fresh                          # and no job page is read twice


def test_through_the_pipeline_a_job_with_no_page_is_saved_from_its_card_and_marked(tmp_path):
    store = MemoryStore()
    site = Site()
    clock = FakeTime()

    def worker():
        return LinkedInHome(card_config(max_details=0), state_file=tmp_path / "state.json",
                            pacer=Pacer(12, 20, sleep=clock.sleep, clock=clock.clock, pick=lambda a, b: 15.0))

    rules = Rules.load()
    pipeline = Pipeline(prefilter=rules.prefilter, postfilter=rules.postfilter)

    def a_round(source, now):
        stats = run_collector(store, {source.id: source}, "home", now=now, client=client,
                              pipeline=pipeline)["sources"]["linkedin_home"]
        source.finish(now)
        return stats

    with httpx.Client(transport=httpx.MockTransport(site), follow_redirects=True) as client:
        first = worker()
        stats = a_round(first, NOW)
        waiting = stats["deferred"]
        assert waiting >= 2 and stats["written"] == 0 and store.jobs == []
        assert len(first.state.waiting) == waiting                 # only jobs that passed the title rule wait

        later = NOW + timedelta(minutes=20)
        second = worker()
        stats = a_round(second, later)
        assert stats["deferred"] == 0 and len(site.details) == 0 and second.state.waiting == {}
        assert 1 <= stats["written"] <= waiting                    # a senior title has no years to show: dropped
        assert all("card_only" in j["tags"] and not j.get("description") and j["tier"] for j in store.jobs)

        assert a_round(worker(), later + timedelta(minutes=20))["written"] == 0   # nothing is saved twice


def test_a_refusal_keeps_the_worker_off_for_one_round_then_longer(tmp_path):
    store = MemoryStore()
    site = Site(search_status=[429, 429, 200])
    clock = FakeTime()

    def worker():
        return LinkedInHome(config(), state_file=tmp_path / "state.json",
                            pacer=Pacer(12, 20, sleep=clock.sleep, clock=clock.clock, pick=lambda a, b: 15.0))

    with httpx.Client(transport=httpx.MockTransport(site), follow_redirects=True) as client:
        assert run_round(store, worker(), client, NOW)["totals"]["failed"] == 1
        row = store.sources["linkedin_home"]
        assert row["cooldown_until"] == NOW + timedelta(minutes=12)

        assert run_round(store, worker(), client, NOW + timedelta(minutes=10))["totals"]["sources"] == 0
        assert len(site.searches) == 1                             # still cooling down: no request at all

        at = NOW + timedelta(minutes=12)
        assert run_round(store, worker(), client, at)["totals"]["failed"] == 1
        assert store.sources["linkedin_home"]["cooldown_until"] == at + timedelta(minutes=24)

        at += timedelta(minutes=24)
        assert run_round(store, worker(), client, at)["totals"]["failed"] == 0
        assert store.sources["linkedin_home"]["cooldown_until"] is None
        assert store.sources["linkedin_home"]["fail_streak"] == 0


def test_senior_titles_get_their_job_page_after_all_the_others():
    from collector.sources.linkedin_home import SENIOR_LAST, _rank

    assert _rank(1, "Backend Developer") == 1 and _rank(3, None) == 3
    for title in ("Senior Backend Developer", "Sr. ML Engineer", "Staff Engineer", "Engineering Manager", "Lead Developer"):
        assert _rank(1, title) == 1 + SENIOR_LAST
    assert _rank(1, "Leading-edge Developer") == 1                      # whole words only
    assert _rank(_rank(2, "Senior Developer"), "Senior Developer") == 2 + SENIOR_LAST   # never added twice
    # a senior job from the best search still waits behind a plain job from the last one
    assert _rank(1, "Senior AI Engineer") > _rank(3, "AI Engineer")
