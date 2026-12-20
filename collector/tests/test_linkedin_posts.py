"""LinkedIn posts lead source: config, queries, run input, parsing (author data never kept),
the daily and monthly caps. Items are made up. No network: httpx.MockTransport."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone

import httpx
import pytest

import collector.sources.linkedin_posts as lp
from collector.apify import month_spend
from collector.pipeline.store import MemoryStore
from collector.sources.base import FetchContext
from collector.sources.linkedin_posts import (
    LinkedInPosts, build_queries, load_config, parse_items, post_time, run_charge, run_input, spent_today)
from collector.sources.registry import all_sources

NOW = datetime(2026, 12, 20, 10, 0, tzinfo=timezone.utc)
POSTED = NOW - timedelta(minutes=20)
POST_ID = str(int(POSTED.timestamp() * 1000) << 22 | 12345)
CONFIG = {"place": "LinkedIn", "route_default": "reply_on_post"}


def item(**changes):
    base = {
        "type": "post", "id": POST_ID,
        "linkedinUrl": f"https://www.linkedin.com/posts/zebra-quokkason_web-activity-{POST_ID}-AbCd",
        "content": "Looking for a web developer to build a booking site for our small clinic.",
        "author": {"publicIdentifier": "zebra-quokkason", "name": "Zebra Quokkason",
                   "linkedinUrl": "https://www.linkedin.com/in/zebra-quokkason", "info": "Owner at Wombat Clinic"},
        "postedAt": {"timestamp": int(POSTED.timestamp() * 1000), "date": POSTED.isoformat()},
        "socialContent": {"shareUrl": "https://www.linkedin.com/posts/zebra?rcm=SECRETTRACK"},
        "engagement": {"likes": 3, "comments": 4, "shares": 0},
        "comments": [{"author": {"name": "Platypus Commenter"}, "text": "Platypus here"}],
    }
    base.update(changes)
    return base


# ---- config, queries and input ----

def test_the_shipped_config():
    c = load_config()
    assert (c["account"], c["watcher"], c["monthly_cap_usd"], c["daily_cap_usd"]) == (1, "linkedin_posts", 4.5, 0.15)
    assert c["actor"] == "harvestapi/linkedin-post-search"
    assert c["max_charge_usd"] == 0.03 and c["max_posts"] == 10 and c["lag_minutes"] == 10
    assert len(c["phrases"]) == 6 and len(build_queries(c["phrases"])) == 1   # one search a run
    assert c["test"]["account"] == 3 and c["test"]["posted_limit"] == "24h"
    assert 6 <= len(c["test"]["candidates"]) <= 8
    assert c["place"] == "LinkedIn" and c["route_default"] == "reply_on_post"


def test_config_cleaning_and_errors(tmp_path):
    p = tmp_path / "c.yaml"
    p.write_text('actor: a/b\nmax_posts: 900\nphrases: [\'need "a" dev\', "Need A Dev", "", "  build   me (now) "]\n',
                 encoding="utf-8")
    c = load_config(p)
    assert c["phrases"] == ["need a dev", "build me now"] and c["max_posts"] == 50
    for bad in ("phrases: []\n", "actor: a/b\naccount: 7\n", "actor: a/b\nmax_charge_usd: 0.005\n",
                "actor: a/b\ntest: {posted_limit: forever}\n"):
        p.write_text(bad, encoding="utf-8")
        with pytest.raises(ValueError):
            load_config(p)


def test_queries_join_six_phrases_at_most():
    phrases = [f"phrase {n}" for n in range(8)]
    queries = build_queries(phrases)
    assert queries == [" OR ".join(f'"phrase {n}"' for n in range(6)), '"phrase 6" OR "phrase 7"']
    assert build_queries([]) == []
    long = ["x" * 110 for _ in range(6)]
    assert all(len(q) <= 500 for q in build_queries(long)) and len(build_queries(long)) == 2


def test_run_input_shape():
    since = datetime(2026, 12, 20, 9, 30, tzinfo=timezone.utc)
    assert run_input(['"a b"'], 5, posted_limit_date=since) == {
        "searchQueries": ['"a b"'], "maxPosts": 5, "sortBy": "date", "profileScraperMode": "short",
        "scrapeReactions": False, "scrapeComments": False, "postedLimitDate": "2026-12-20T09:30:00.000Z"}
    test_input = run_input(['"a b"'], 12, posted_limit="24h")
    assert test_input["postedLimit"] == "24h" and "postedLimitDate" not in test_input


# ---- parsing ----

def test_parsed_fields_and_privacy():
    job = parse_items([item()], "linkedin_posts", CONFIG)[0]
    assert job.source == "linkedin_posts" and job.source_id == POST_ID
    assert job.url == f"https://www.linkedin.com/feed/update/urn:li:activity:{POST_ID}/"
    assert job.title == "" and job.free_text is True and job.company is None
    assert job.description.startswith("Looking for a web developer")
    assert job.posted_at == POSTED.replace(microsecond=0)
    assert job.extra == {"place": "LinkedIn", "route_default": "reply_on_post", "replies": 4}
    blob = repr(job)
    for secret in ("zebra", "Zebra", "Quokkason", "Wombat", "Platypus", "SECRETTRACK"):
        assert secret not in blob


def test_post_time_fallbacks():
    assert post_time({"postedAt": {"date": "2026-12-20T09:40:00Z"}}, POST_ID) == POSTED
    assert post_time({}, POST_ID) == POSTED.replace(microsecond=0)        # from the activity id
    assert post_time({"postedAt": {"timestamp": True}}, POST_ID) == POSTED.replace(microsecond=0)


@pytest.mark.parametrize("changes", [
    {"type": "reaction"}, {"type": None}, {"id": None}, {"id": "abc"}, {"id": "123"},
    {"content": None}, {"content": "  "}, {"id": True},
])
def test_items_that_are_skipped(changes):
    assert parse_items([item(**changes)], "linkedin_posts", CONFIG) == []


def test_odd_items_duplicates_and_cutoff():
    old_id = str(int((NOW - timedelta(hours=3)).timestamp() * 1000) << 22)
    jobs = parse_items(
        ["nope", item(engagement={"comments": True}, content="Need dev &amp; designer"),
         item(), item(id=int(old_id), postedAt=None)],
        "linkedin_posts", CONFIG, cutoff=NOW - timedelta(hours=1))
    assert [j.source_id for j in jobs] == [POST_ID]
    assert jobs[0].description == "Need dev & designer" and "replies" not in jobs[0].extra
    assert parse_items([item(id=int(old_id), postedAt=None)], "linkedin_posts", CONFIG)[0].source_id == old_id


# ---- caps ----

def test_daily_cap_maths():
    store = MemoryStore()
    store.add_usage(NOW.date(), "apify:linkedin_posts", 0.10)
    store.add_usage(NOW.date(), "apify:other", 1.0)
    store.add_usage(NOW.date() - timedelta(days=1), "apify:linkedin_posts", 2.0)
    store.add_usage(NOW.date(), "apify3:linkedin_posts", 3.0)
    assert spent_today(store, NOW.date(), "apify:linkedin_posts") == pytest.approx(0.10)
    assert spent_today(None, NOW.date(), "apify:linkedin_posts") == 0.0
    c = {"max_charge_usd": 0.03, "daily_cap_usd": 0.15}
    assert run_charge(c, 0.0) == 0.03 and run_charge(c, 0.13) == 0.02 and run_charge(c, 0.149) == 0.001


# ---- fetching ----

class FakeApify:
    def __init__(self, items=None, cost=0.012):
        self.items, self.cost = items or [], cost
        self.started: list[dict] = []

    def _run(self):
        return {"id": "run-0", "status": "SUCCEEDED", "defaultDatasetId": "ds-0", "usageTotalUsd": self.cost}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        assert request.headers["Authorization"] == "Bearer test-token-1"
        if path == "/v2/users/me/limits":
            return httpx.Response(200, json={"data": {"limits": {"maxMonthlyUsageUsd": 5.0},
                                                      "current": {"monthlyUsageUsd": 0.0}}})
        if request.method == "POST" and path.endswith("/runs"):
            self.started.append({"path": path, "params": dict(request.url.params),
                                 "input": json.loads(request.content)})
            return httpx.Response(201, json={"data": self._run()})
        if path.startswith("/v2/actor-runs/run-"):
            return httpx.Response(200, json={"data": self._run()})
        if path.startswith("/v2/datasets/ds-"):
            return httpx.Response(200, json=self.items)
        return httpx.Response(404)


def ctx_for(fake, store, since=NOW - timedelta(minutes=15)):
    client = httpx.Client(transport=httpx.MockTransport(fake))
    return FetchContext(client, NOW, since, None, 150.0, state={"store": store})


@pytest.fixture(autouse=True)
def token(monkeypatch):
    for name in ("APIFY_TOKEN2", "APIFY_TOKEN3"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("APIFY_TOKEN", "test-token-1")


@pytest.fixture
def phrases(monkeypatch):
    original = lp.load_config

    def with_phrases(path=None):
        c = original(path)
        c["phrases"] = [f"phrase {n}" for n in range(8)]
        return c

    monkeypatch.setattr(lp, "load_config", with_phrases)


def test_no_phrases_no_run(caplog, monkeypatch):
    caplog.set_level(logging.INFO)
    original = lp.load_config
    monkeypatch.setattr(lp, "load_config", lambda path=None: {**original(path), "phrases": []})
    fake = FakeApify([item()])
    assert LinkedInPosts().fetch(ctx_for(fake, MemoryStore())) == []
    assert fake.started == [] and "no phrases set" in caplog.text


def test_fetch_end_to_end_on_the_live_account(phrases):
    store = MemoryStore()
    fake = FakeApify([item(), item(type="comment")])
    jobs = LinkedInPosts().fetch(ctx_for(fake, store))
    assert len(fake.started) == 1
    s = fake.started[0]
    assert s["path"] == "/v2/acts/harvestapi~linkedin-post-search/runs"
    assert len(s["input"]["searchQueries"]) == 2 and s["input"]["maxPosts"] == 5
    assert s["input"]["postedLimitDate"] == "2026-12-20T09:35:00.000Z"     # since minus the 10-minute lag
    assert s["input"]["scrapeComments"] is False and s["input"]["scrapeReactions"] is False
    assert float(s["params"]["maxTotalChargeUsd"]) == pytest.approx(0.03)
    assert [j.source_id for j in jobs] == [POST_ID]
    assert month_spend(store, NOW.date(), "apify:", "apify:linkedin_posts") == pytest.approx(0.012)
    assert month_spend(store, NOW.date(), "apify3:") == 0


def test_look_back_is_at_most_a_day(phrases):
    fake = FakeApify()
    LinkedInPosts().fetch(ctx_for(fake, MemoryStore(), since=NOW - timedelta(days=9)))
    assert fake.started[0]["input"]["postedLimitDate"] == "2026-12-19T09:50:00.000Z"


def test_daily_cap_lowers_then_stops_runs(phrases, caplog):
    caplog.set_level(logging.INFO)
    store = MemoryStore()
    store.add_usage(NOW.date(), "apify:linkedin_posts", 0.13)
    fake = FakeApify()
    LinkedInPosts().fetch(ctx_for(fake, store))
    assert float(fake.started[0]["params"]["maxTotalChargeUsd"]) == pytest.approx(0.02)
    store.add_usage(NOW.date(), "apify:linkedin_posts", 0.015)
    fake2 = FakeApify()
    assert LinkedInPosts().fetch(ctx_for(fake2, store)) == []
    assert fake2.started == [] and "daily Apify cap reached" in caplog.text


def test_monthly_cap_stops_runs(phrases, caplog):
    caplog.set_level(logging.INFO)
    store = MemoryStore()
    store.add_usage(NOW.date() - timedelta(days=3), "apify:linkedin_posts", 4.5)
    fake = FakeApify()
    assert LinkedInPosts().fetch(ctx_for(fake, store)) == []
    assert fake.started == [] and "monthly Apify cap reached" in caplog.text


def test_post_text_never_reaches_the_log(phrases, caplog):
    caplog.set_level(logging.DEBUG)
    LinkedInPosts().fetch(ctx_for(FakeApify([item(content="Narwhal storefront rebuild")]), MemoryStore()))
    for secret in ("Narwhal", "Zebra", "Quokkason", "Platypus", "phrase 1"):
        assert secret not in caplog.text


def test_source_attributes_and_registry():
    s = all_sources()["linkedin_posts"]
    assert s.kind == "leads" and s.default_enabled is False and s.default_interval_minutes == 30
    assert s.free_text is True and s.gives_post_time is True


# ---- the phrase test script ----

def _script():
    import importlib.util
    from pathlib import Path

    path = Path(__file__).resolve().parents[2] / "scripts" / "linkedin_phrases.py"
    spec = importlib.util.spec_from_file_location("linkedin_phrases_script", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_phrase_script_runs_nothing_without_go(capsys, monkeypatch):
    script = _script()
    monkeypatch.setattr(script, "run_collector", lambda *a, **k: pytest.fail("must not run"))
    assert script.main([]) == 0
    out = capsys.readouterr().out
    assert "Nothing was run" in out and "account 3" in out and "$0.19" in out


def test_phrase_script_one_phrase_on_account_three(capsys, monkeypatch):
    import collector.pipeline.run as run_module
    from collector.main import build_pipeline

    script = _script()
    monkeypatch.setenv("APIFY_TOKEN3", "test-token-1")      # FakeApify checks this value
    monkeypatch.setattr(script, "load_dotenv", lambda: None)
    fake = FakeApify([item()])
    monkeypatch.setattr(run_module, "new_http_client", lambda: httpx.Client(transport=httpx.MockTransport(fake)))
    monkeypatch.setattr(script, "build_pipeline",
                        lambda store, sources, **k: build_pipeline(store, sources, use_model=False, alerts=False))
    assert script.main(["--go", "--only", "2"]) == 0
    assert len(fake.started) == 1
    s = fake.started[0]
    assert s["input"]["searchQueries"] == ['"looking for a freelance developer"']
    assert s["input"]["postedLimit"] == "24h" and s["input"]["maxPosts"] == 12
    assert float(s["params"]["maxTotalChargeUsd"]) == pytest.approx(0.03)
    out = capsys.readouterr().out
    assert "[2] looking for a freelance developer" in out and "posts 1" in out and "Total Apify cost: $0.0120" in out
