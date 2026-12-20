"""Reddit lead sources: the config, reader inputs, parsing, the shared watcher cap on Apify
account 2, failures. Rows are made up, in the shape the readers' READMEs describe (to be
confirmed by the first live test). No network: httpx.MockTransport."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone

import httpx
import pytest

import collector.sources.reddit_leads as reddit_leads
from collector.apify import RunFailed, month_spend
from collector.pipeline.store import MemoryStore
from collector.sources.base import FetchContext
from collector.sources.reddit_leads import (
    RedditHiring, RedditPhrases, feed_inputs, load_config, parse_rows, search_inputs,
)
from collector.sources.registry import all_sources

NOW = datetime(2026, 12, 20, 10, 0, tzinfo=timezone.utc)
POSTED = NOW - timedelta(minutes=12)
PLACES = {"videoeditingjobs": {"route_forced": "reply_on_post", "require_any": ["ai video"]},
          "devjobs": {"route_default": "direct_message"}}


def row(**changes):
    base = {
        "id": "abc123", "name": "t3_abc123", "title": "[Hiring] Shopify developer for a small shop",
        "selftext": "Fix our theme, budget $300. DM me.", "author": "made_up_poster", "subreddit": "devjobs",
        "created_utc": POSTED.timestamp(), "permalink": "/r/devjobs/comments/abc123/hiring/",
        "num_comments": 2, "stickied": False, "over_18": False, "link_flair_text": "Hiring",
    }
    base.update(changes)
    return {k: v for k, v in base.items() if v is not None}


# ---- config and inputs ----

def test_the_shipped_config():
    config = load_config()
    assert (config["account"], config["watcher"], config["monthly_cap_usd"]) == (2, "reddit_leads", 4.0)
    assert config["feed_actor"] == "red_crawler/reddit-content-fetcher"
    assert config["search_actor"] == "red_crawler/reddit-search"
    assert config["max_charge_usd"] <= 0.02
    assert config["fast"]["subreddits"] and config["slow"]["subreddits"]
    assert not set(config["fast"]["subreddits"]) & set(config["slow"]["subreddits"])
    assert len(config["phrases"]["queries"]) == 6
    every = {s.lower() for s in config["fast"]["subreddits"] + config["slow"]["subreddits"]}
    assert set(config["places"]) <= every
    for rule in config["places"].values():
        assert set(rule) <= {"route_default", "route_forced", "require_any"}


def test_feed_inputs():
    config = {"combine_subreddits": True, "fast": {"limit": 60, "subreddits": ["a_one", "b_two"]},
              "slow": {"limit": 80, "subreddits": []}}
    assert feed_inputs(config, "fast") == [
        {"endpoint": "subreddit_posts", "subreddit": "a_one+b_two", "sort": "new", "limit": 60}]
    assert feed_inputs(config, "slow") == []
    config["combine_subreddits"] = False
    assert [i["subreddit"] for i in feed_inputs(config, "fast")] == ["a_one", "b_two"]


def test_search_inputs():
    config = {"phrases": {"limit": 100, "time_filter": "day", "queries": ['"hire a developer"']}}
    assert search_inputs(config) == [{"search_type": "posts", "search_query": '"hire a developer"',
                                      "search_sort": "new", "search_time_filter": "day", "search_limit": 100}]


# ---- parsing ----

def test_parsed_fields():
    job = parse_rows([row()], "reddit_hiring", PLACES)[0]
    assert job.source == "reddit_hiring" and job.source_id == "abc123"
    assert job.url == "https://www.reddit.com/r/devjobs/comments/abc123/"
    assert job.title == "[Hiring] Shopify developer for a small shop"
    assert job.description == "Fix our theme, budget $300. DM me."
    assert job.posted_at == POSTED
    assert job.extra == {"place": "r/devjobs", "replies": 2, "route_default": "direct_message"}
    assert "made_up_poster" not in repr(job)                  # the author is never kept


def test_place_rules_match_any_case():
    job = parse_rows([row(subreddit="VideoEditingJobs")], "reddit_hiring", PLACES)[0]
    assert job.extra["route_forced"] == "reply_on_post" and job.extra["require_any"] == ["ai video"]
    assert job.extra["place"] == "r/VideoEditingJobs"


@pytest.mark.parametrize("changes", [
    {"stickied": True},
    {"over_18": "true"},
    {"link_flair_text": "For Hire"},
    {"link_flair_text": "Offering"},
    {"selftext": "[removed]"},
    {"selftext": "[deleted]"},
    {"removed_by_category": "moderator"},
    {"id": None, "name": None},
    {"id": "NOT-AN-ID", "name": None},
    {"title": "   "},
    {"subreddit": None},
])
def test_rows_that_are_skipped(changes):
    assert parse_rows([row(**changes)], "reddit_hiring", PLACES) == []


def test_odd_rows():
    rows = [row(id=None, name="t3_zz9", title="Need a dev &amp; designer", created_utc=str(POSTED.timestamp()),
                num_comments=True, subreddit="r/devjobs"), "not a dict"]
    jobs = parse_rows(rows, "reddit_phrases", {})
    assert len(jobs) == 1
    job = jobs[0]
    assert job.source_id == "zz9" and job.title == "Need a dev & designer"
    assert job.posted_at is not None and "replies" not in job.extra


# ---- fetching ----

class FakeApify:
    """Answers the Apify endpoints. rows maps a run's subreddit or search query to its rows;
    fail lists the ones whose run ends FAILED."""

    def __init__(self, rows=None, fail=(), cost=0.0006):
        self.rows, self.fail, self.cost = rows or {}, set(fail), cost
        self.started: list[dict] = []
        self.keys: dict[str, str] = {}

    def _run(self, n: str):
        status = "FAILED" if self.keys[n] in self.fail else "SUCCEEDED"
        return {"id": f"run-{n}", "status": status, "defaultDatasetId": f"ds-{n}", "usageTotalUsd": self.cost}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        assert request.headers["Authorization"] == "Bearer test-token"
        if path == "/v2/users/me/limits":
            return httpx.Response(200, json={"data": {"limits": {"maxMonthlyUsageUsd": 5.0},
                                                      "current": {"monthlyUsageUsd": 0.0}}})
        if request.method == "POST" and path.endswith("/runs"):
            run_input = json.loads(request.content)
            n = str(len(self.started))
            self.keys[n] = run_input.get("subreddit") or run_input.get("search_query")
            self.started.append({"path": path, "params": dict(request.url.params), "input": run_input})
            return httpx.Response(201, json={"data": self._run(n)})
        if path.startswith("/v2/actor-runs/run-"):
            return httpx.Response(200, json={"data": self._run(path.rsplit("run-", 1)[1])})
        if path.startswith("/v2/datasets/ds-"):
            n = path.split("/")[3].removeprefix("ds-")
            return httpx.Response(200, json=self.rows.get(self.keys[n], []))
        return httpx.Response(404)


def ctx_for(fake: FakeApify, store: MemoryStore) -> FetchContext:
    client = httpx.Client(transport=httpx.MockTransport(fake))
    return FetchContext(client, NOW, NOW - timedelta(hours=6), None, 200.0, state={"store": store})


@pytest.fixture(autouse=True)
def token(monkeypatch):
    monkeypatch.delenv("APIFY_TOKEN", raising=False)
    monkeypatch.setenv("APIFY_TOKEN2", "test-token")


@pytest.fixture
def small_config(monkeypatch):
    config = load_config()
    config["fast"]["subreddits"] = ["devjobs", "VideoEditingJobs"]
    config["phrases"]["queries"] = ['"hire a developer"', '"paid project" app']
    config["places"] = PLACES
    monkeypatch.setattr(reddit_leads, "load_config", lambda path=None: config)
    return config


def test_the_hiring_feed_is_one_run_per_subreddit_on_account_two(small_config):
    # The reader refuses "a+b" names since 20 Dec 2026, so the shipped config reads each one alone.
    assert small_config["combine_subreddits"] is False
    store = MemoryStore()
    fake = FakeApify({"devjobs": [row()], "VideoEditingJobs": [row(id="def456", subreddit="VideoEditingJobs")]})
    jobs = RedditHiring().fetch(ctx_for(fake, store))
    assert len(fake.started) == 2
    assert all(s["path"] == "/v2/acts/red_crawler~reddit-content-fetcher/runs" for s in fake.started)
    assert sorted(s["input"]["subreddit"] for s in fake.started) == ["VideoEditingJobs", "devjobs"]
    assert all(s["input"] == {"endpoint": "subreddit_posts", "subreddit": s["input"]["subreddit"], "sort": "new",
                              "limit": small_config["fast"]["limit"]} for s in fake.started)
    assert all(float(s["params"]["maxTotalChargeUsd"]) <= 0.02 for s in fake.started)
    assert sorted(j.source_id for j in jobs) == ["abc123", "def456"]
    assert month_spend(store, NOW.date(), "apify2:", "apify2:reddit_leads") == pytest.approx(0.0012)
    assert month_spend(store, NOW.date()) == 0                                  # nothing on account 1


def test_phrase_search_runs_once_per_query_and_merges_posts(small_config):
    store = MemoryStore()
    fake = FakeApify({'"hire a developer"': [row()], '"paid project" app': [row(), row(id="xyz789")]})
    jobs = RedditPhrases().fetch(ctx_for(fake, store))
    assert [s["input"]["search_query"] for s in fake.started] == ['"hire a developer"', '"paid project" app']
    assert all(s["path"] == "/v2/acts/red_crawler~reddit-search/runs" for s in fake.started)
    assert sorted(j.source_id for j in jobs) == ["abc123", "xyz789"]
    assert all(j.source == "reddit_phrases" for j in jobs)


def test_one_failed_search_keeps_the_others(small_config, caplog):
    fake = FakeApify({'"paid project" app': [row()]}, fail={'"hire a developer"'})
    jobs = RedditPhrases().fetch(ctx_for(fake, MemoryStore()))
    assert len(jobs) == 1
    assert "a reader run failed: RunFailed" in caplog.text


def test_every_run_failing_raises(small_config):
    fake = FakeApify(fail={'"hire a developer"', '"paid project" app'})
    with pytest.raises(RunFailed):
        RedditPhrases().fetch(ctx_for(fake, MemoryStore()))


def test_the_watcher_cap_stops_runs_without_an_error(small_config, caplog):
    caplog.set_level(logging.INFO)
    store = MemoryStore()
    store.add_usage(NOW.date(), "apify2:reddit_leads", small_config["monthly_cap_usd"])
    fake = FakeApify({'"hire a developer"': [row()]})
    assert RedditPhrases().fetch(ctx_for(fake, store)) == []
    assert fake.started == []
    assert "monthly Apify cap reached" in caplog.text


def test_post_text_never_reaches_the_log(small_config, caplog):
    caplog.set_level(logging.DEBUG)
    fake = FakeApify({"devjobs+VideoEditingJobs": [row(title="Zebra storefront rebuild", selftext="Quokka Ltd")]})
    RedditHiring().fetch(ctx_for(fake, MemoryStore()))
    assert "Zebra" not in caplog.text and "Quokka" not in caplog.text and "made_up_poster" not in caplog.text


def test_registered_switched_off():
    sources = all_sources()
    for sid, minutes in (("reddit_hiring", 30), ("reddit_hiring_slow", 180), ("reddit_phrases", 120)):
        s = sources[sid]
        assert s.kind == "leads" and s.default_enabled is False and s.default_interval_minutes == minutes
