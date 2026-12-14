"""X adapter: parsing, the actor input, the budget stop. Fixtures are made up, in the shape the
actor's README describes (not yet confirmed by a real run). No network: httpx.MockTransport."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from collector.apify import RunFailed, month_spend
from collector.config import MissingSetting
from collector.pipeline.store import MemoryStore
from collector.sources.base import FetchContext
from collector.sources.registry import all_sources
from collector.sources.x import X, actor_input, load_config, parse_tweets

NOW = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)
SINCE = NOW - timedelta(hours=6)

HIRING_TEXT = "We're hiring a backend developer (Python). Remote, contract. Send your CV to jobs@example.com"


def tweet(**changes):
    base = {
        "id": "1900000000000000001",
        "text": HIRING_TEXT,
        "url": "https://x.com/acme_dev/status/1900000000000000001",
        "createdAt": "Mon Dec 14 09:30:00 +0000 2026",
        "authorUsername": "acme_dev",
        "isRetweet": False,
        "isReply": False,
    }
    base.update(changes)
    return {k: v for k, v in base.items() if v is not None}


# ---- parsing ----

def test_parsed_fields():
    job = parse_tweets([tweet()])[0]
    assert job.source == "x" and job.seen_key == "x:1900000000000000001"
    assert job.url == "https://x.com/acme_dev/status/1900000000000000001"
    assert job.title is None and job.company is None and job.location is None
    assert job.free_text is True
    assert job.description == HIRING_TEXT                      # the address stays in the text
    assert job.posted_at == datetime(2026, 12, 14, 9, 30, tzinfo=timezone.utc)
    assert job.extra == {"author": "acme_dev"}


def test_twitter_time_format_and_iso_both_parse():
    old = parse_tweets([tweet(createdAt="Tue Jun 02 20:12:29 +0000 2009")])[0]
    assert old.posted_at == datetime(2009, 6, 2, 20, 12, 29, tzinfo=timezone.utc)
    iso = parse_tweets([tweet(createdAt="2026-12-14T09:30:00.000Z")])[0]
    assert iso.posted_at == datetime(2026, 12, 14, 9, 30, tzinfo=timezone.utc)
    offset = parse_tweets([tweet(createdAt="Mon Dec 14 14:30:00 +0500 2026")])[0]
    assert offset.posted_at == datetime(2026, 12, 14, 9, 30, tzinfo=timezone.utc)  # always UTC


def test_unreadable_or_missing_time_gives_none():
    assert parse_tweets([tweet(createdAt="last Tuesday")])[0].posted_at is None
    assert parse_tweets([tweet(createdAt=None)])[0].posted_at is None


def test_alternative_field_names():
    job = parse_tweets([{
        "id": 1900000000000000002,                      # a number, not a string
        "fullText": "Now hiring a React developer. Remote.",
        "tweetUrl": "https://x.com/west_labs/status/1900000000000000002",
        "author": {"userName": "west_labs"},
    }])[0]
    assert job.source_id == "1900000000000000002"
    assert job.description == "Now hiring a React developer. Remote."
    assert job.url == "https://x.com/west_labs/status/1900000000000000002"
    assert job.extra == {"author": "west_labs"}
    assert job.posted_at is None

    other = parse_tweets([tweet(url=None, twitterUrl="https://twitter.com/a_b/status/1900000000000000001",
                                authorUsername=None, author={"username": "a_b"})])[0]
    assert other.url == "https://twitter.com/a_b/status/1900000000000000001"
    assert other.extra == {"author": "a_b"}


def test_the_link_is_built_from_the_id_when_missing():
    assert parse_tweets([tweet(url=None)])[0].url == "https://x.com/acme_dev/status/1900000000000000001"
    no_author = parse_tweets([tweet(url=None, authorUsername=None)])[0]
    assert no_author.url == "https://x.com/i/web/status/1900000000000000001"
    assert no_author.extra == {}
    junk = parse_tweets([tweet(url="not a link", authorUsername="../evil path")])[0]
    assert junk.url == "https://x.com/i/web/status/1900000000000000001"      # not a handle: not used


def test_retweets_and_unusable_items_are_skipped():
    items = [
        tweet(id="1", isRetweet=True),
        tweet(id="2", isRetweet="true"),
        tweet(id="3", text="RT @someone_else: We're hiring a Python developer"),
        tweet(id=None),
        tweet(id="5", text=None),
        tweet(id="6", text="   "),
        "not a dict",
        tweet(id="7", isReply=True),          # replies are not dropped here: the search already leaves them out
        tweet(id="8", isRetweet=False),
    ]
    assert [j.source_id for j in parse_tweets(items)] == ["7", "8"]


def test_a_tweet_found_twice_comes_back_once():
    jobs = parse_tweets([tweet(), tweet(text="changed"), tweet(id="1900000000000000009")])
    assert [j.source_id for j in jobs] == ["1900000000000000001", "1900000000000000009"]
    assert jobs[0].description == HIRING_TEXT                  # the first copy is kept


def test_escaped_characters_are_decoded():
    job = parse_tweets([tweet(text="Hiring: R&amp;D engineer &lt;remote&gt; &amp; AI")])[0]
    assert job.description == "Hiring: R&D engineer <remote> & AI"


# ---- config ----

def test_the_shipped_config():
    config = load_config()
    assert config["actor"] == "xquik/x-tweet-scraper"
    assert config["max_items"] == 50 and config["max_charge_usd"] == 0.03
    assert config["memory_mb"] == 256 and config["run_timeout_seconds"] == 150
    remote, pakistan = config["queries"]
    for query in config["queries"]:
        assert "\n" not in query and '"we\'re hiring"' in query and '"backend developer"' in query
        assert query.endswith("-filter:retweets -filter:replies lang:en")
    assert " remote " in remote and "Pakistan" not in remote
    assert "(Pakistan OR Karachi OR Lahore OR Islamabad)" in pakistan and "remote" not in pakistan


def test_a_config_without_queries_is_refused(tmp_path):
    path = tmp_path / "x.yaml"
    path.write_text("actor: someone/some-actor\nqueries: []\n", encoding="utf-8")
    with pytest.raises(ValueError):
        load_config(path)
    path.write_text("queries: ['a']\n", encoding="utf-8")
    with pytest.raises(ValueError):
        load_config(path)


# ---- the source, with Apify faked ----

class FakeApify:
    """Answers the Apify endpoints the client uses and records the run it was asked to start."""

    def __init__(self, items=None, *, final="SUCCEEDED", cost=0.012):
        self.items = items if items is not None else []
        self.final, self.cost = final, cost
        self.started: dict | None = None
        self.item_params: dict | None = None
        self.paths: list[str] = []

    def _run(self):
        return {"id": "run1", "status": self.final, "defaultDatasetId": "ds1", "usageTotalUsd": self.cost}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        self.paths.append(path)
        assert request.headers["Authorization"] == "Bearer test-token"
        if path == "/v2/users/me/limits":
            return httpx.Response(200, json={"data": {"limits": {"maxMonthlyUsageUsd": 5.0},
                                                      "current": {"monthlyUsageUsd": 0.0}}})
        if request.method == "POST" and path.endswith("/runs"):
            self.started = {"path": path, "params": dict(request.url.params), "input": json.loads(request.content)}
            return httpx.Response(201, json={"data": self._run()})
        if path == "/v2/actor-runs/run1":
            return httpx.Response(200, json={"data": self._run()})
        if path == "/v2/datasets/ds1/items":
            self.item_params = dict(request.url.params)
            return httpx.Response(200, json=self.items)
        return httpx.Response(404)


def ctx_for(fake: FakeApify, store: MemoryStore) -> FetchContext:
    client = httpx.Client(transport=httpx.MockTransport(fake))
    return FetchContext(client, NOW, SINCE, None, 200.0, state={"store": store})


@pytest.fixture(autouse=True)
def token(monkeypatch):
    monkeypatch.setenv("APIFY_TOKEN", "test-token")


def test_one_run_with_the_configured_input():
    fake, store = FakeApify([tweet(), tweet(id="2", isRetweet=True)]), MemoryStore()
    jobs = X().fetch(ctx_for(fake, store))
    assert [j.source_id for j in jobs] == ["1900000000000000001"]
    assert sum(1 for p in fake.paths if p.endswith("/runs")) == 1          # one actor run, not one per query

    config = load_config()
    assert fake.started["path"] == "/v2/acts/xquik~x-tweet-scraper/runs"
    assert fake.started["input"] == {
        "searchTerms": config["queries"],
        "queryType": "Latest",
        "maxItems": 50,
        "since_time": str(int(SINCE.timestamp())),
        "outputPreset": "flat",
    }
    assert isinstance(fake.started["input"]["since_time"], str)  # the actor's schema says string
    assert fake.started["params"] == {"maxTotalChargeUsd": "0.0300", "timeout": "150", "memory": "256"}
    assert fake.item_params["limit"] == "50"


def test_actor_input_uses_the_window_start():
    ctx = ctx_for(FakeApify(), MemoryStore())
    config = {"queries": ["q1", "q2"], "max_items": 7}
    assert actor_input(config, ctx)["since_time"] == str(int(SINCE.timestamp()))
    assert actor_input(config, ctx)["searchTerms"] == ["q1", "q2"] and actor_input(config, ctx)["maxItems"] == 7


def test_the_runs_cost_is_recorded_under_x():
    store = MemoryStore()
    X().fetch(ctx_for(FakeApify([tweet()], cost=0.012), store))
    assert store.usage([NOW.date()], "apify:") == {(NOW.date().isoformat(), "apify:x"): pytest.approx(0.012)}
    assert month_spend(store, NOW.date()) == pytest.approx(0.012)


def test_budget_reached_gives_nothing_and_one_log_line(caplog):
    store = MemoryStore(settings={"apify_monthly_cap_usd": 1})
    store.add_usage(NOW.date() - timedelta(days=2), "apify:reddit", 0.999)
    fake = FakeApify([tweet()])
    with caplog.at_level(logging.INFO, logger="collector"):
        assert X().fetch(ctx_for(fake, store)) == []
    assert fake.started is None                                           # no run was started
    assert [r.name for r in caplog.records].count("collector.x") == 1
    assert "budget" in caplog.text


def test_a_failed_run_is_an_error_not_an_empty_result():
    with pytest.raises(RunFailed):
        X().fetch(ctx_for(FakeApify(final="FAILED"), MemoryStore()))


def test_no_token_is_a_missing_setting(monkeypatch):
    monkeypatch.delenv("APIFY_TOKEN", raising=False)
    with pytest.raises(MissingSetting):
        X().fetch(ctx_for(FakeApify([tweet()]), MemoryStore()))


def test_nothing_from_a_tweet_reaches_the_log(caplog):
    with caplog.at_level(logging.DEBUG, logger="collector"):
        X().fetch(ctx_for(FakeApify([tweet()]), MemoryStore()))
    assert "collector.x" in {r.name for r in caplog.records}
    for private in ("acme_dev", "backend developer", "example.com", "x.com", "1900000000000000001", "@"):
        assert private not in caplog.text


def test_source_settings_and_registry():
    source = all_sources()["x"]
    assert isinstance(source, X)
    assert source.id == "x" and source.default_enabled is False and source.free_text is True
    assert source.default_interval_minutes == 360 and source.timeout_seconds == 200
