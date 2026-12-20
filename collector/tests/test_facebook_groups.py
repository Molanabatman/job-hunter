"""Facebook groups lead source: config, run input, parsing (author and comment data never kept),
the watcher cap on Apify account 3. Rows are made up. No network: httpx.MockTransport."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone

import httpx
import pytest

import collector.sources.facebook_groups as fg
from collector.apify import month_spend
from collector.pipeline.store import MemoryStore
from collector.sources.base import FetchContext
from collector.sources.facebook_groups import FacebookGroups, load_config, parse_rows, run_input
from collector.sources.registry import all_sources

NOW = datetime(2026, 12, 20, 10, 0, tzinfo=timezone.utc)
POSTED = NOW - timedelta(minutes=20)
G1 = "https://www.facebook.com/groups/freelancersfrompak/"
G2 = "https://www.facebook.com/groups/926737556348507/"
CONFIG = {"route_default": "reply_on_post", "max_posts_per_group": 30, "only_new_posts": True,
          "newer_than": "1 day",
          "groups": [{"url": G1, "place": "Facebook: Group One"}, {"url": G2, "place": "Facebook: Group Two"}]}


def row(**changes):
    base = {
        "postId": "1111222233334444", "postUrl": G1 + "posts/1111222233334444/?ref=feed",
        "text": "Need a Shopify developer for a small shop. Details at https://example.com/brief",
        "date": POSTED.isoformat().replace("+00:00", "Z"), "authorName": "Zebra Quokkason",
        "authorId": "5550001", "authorUrl": "https://www.facebook.com/people/zq/5550001/",
        "groupName": "Group One", "groupId": "freelancersfrompak", "groupUrl": G1,
        "commentCount": 7, "reactionCount": 3, "imageUrls": ["https://example.com/i.jpg"],
        "sharedPost": None, "listing": None,
        "topComments": [{"authorName": "Wombat Commenter", "text": "Wombat says hi"}],
    }
    base.update(changes)
    return base


# ---- config and input ----

def test_the_shipped_config():
    c = load_config()
    assert (c["account"], c["watcher"], c["monthly_cap_usd"]) == (3, "facebook_groups", 3.0)
    assert c["actor"] == "monkey.d.scraping/facebook-groups-scraper"
    assert c["max_charge_usd"] == 0.06 and c["max_posts_per_group"] == 30
    assert c["only_new_posts"] is True and c["newer_than"] == "1 day"
    assert len(c["groups"]) == 3 and c["route_default"] == "reply_on_post"
    assert all(g["place"].startswith("Facebook: ") for g in c["groups"])


def test_bad_group_urls_dropped_and_errors(tmp_path):
    p = tmp_path / "c.yaml"
    p.write_text("actor: a/b\nmax_posts_per_group: 900\ngroups:\n"
                 "  - {url: 'https://www.facebook.com/groups/okgroup/', place: P}\n"
                 "  - {url: 'https://evil.example.com/groups/x/', place: Q}\n"
                 "  - {url: 'https://www.facebook.com/groups/a/b/', place: R}\n", encoding="utf-8")
    c = load_config(p)
    assert [g["url"] for g in c["groups"]] == ["https://www.facebook.com/groups/okgroup/"]
    assert c["max_posts_per_group"] == 100
    p.write_text("actor: a/b\ngroups: []\n", encoding="utf-8")
    with pytest.raises(ValueError):
        load_config(p)
    p.write_text("groups:\n  - {url: 'https://www.facebook.com/groups/okgroup/'}\n", encoding="utf-8")
    with pytest.raises(ValueError):
        load_config(p)


def test_run_input_shape():
    assert run_input(CONFIG) == {
        "startUrls": [{"url": G1}, {"url": G2}], "maxPostsPerGroup": 30, "sortBy": "newest",
        "onlyNewPosts": True, "onlyPostsNewerThan": "1 day"}


# ---- parsing ----

def test_parsed_fields_and_privacy():
    job = parse_rows([row()], "facebook_groups", CONFIG)[0]
    assert job.source == "facebook_groups" and job.source_id == "1111222233334444"
    assert job.url == G1 + "posts/1111222233334444/"
    assert job.title == "" and job.free_text is True
    assert job.description.startswith("Need a Shopify developer")
    assert job.posted_at == POSTED.replace(microsecond=0)
    assert job.extra == {"place": "Facebook: Group One", "route_default": "reply_on_post", "replies": 7}
    blob = repr(job)
    for secret in ("Zebra", "Quokkason", "5550001", "Wombat", "i.jpg"):
        assert secret not in blob


def test_place_matched_by_group():
    job = parse_rows([row(postUrl=G2 + "posts/9/", groupUrl=G2, groupId="926737556348507")],
                     "facebook_groups", CONFIG)[0]
    assert job.extra["place"] == "Facebook: Group Two"
    other = parse_rows([row(postUrl="https://www.facebook.com/groups/zzz/posts/9/", groupUrl=None, groupId="zzz")],
                       "facebook_groups", CONFIG)[0]
    assert other.extra["place"] == "Facebook group"


@pytest.mark.parametrize("changes", [
    {"listing": {"title": "Used bike", "price": "5"}},
    {"text": None}, {"text": "   "}, {"postId": None}, {"postId": "!!!"},
    {"postUrl": "https://example.com/posts/1/"}, {"postUrl": None},
])
def test_rows_that_are_skipped(changes):
    assert parse_rows([row(**changes)], "facebook_groups", CONFIG) == []


def test_odd_rows():
    jobs = parse_rows(["nope", row(commentCount=True, date=None, text="Need dev &amp; designer"),
                       row(postId=42, commentCount=-1)], "facebook_groups", CONFIG)
    assert len(jobs) == 2
    assert "replies" not in jobs[0].extra and jobs[0].posted_at is None
    assert jobs[0].description == "Need dev & designer"
    assert jobs[1].source_id == "42" and "replies" not in jobs[1].extra


# ---- fetching ----

class FakeApify:
    def __init__(self, rows=None, cost=0.03):
        self.rows, self.cost = rows or [], cost
        self.started: list[dict] = []

    def _run(self):
        return {"id": "run-0", "status": "SUCCEEDED", "defaultDatasetId": "ds-0", "usageTotalUsd": self.cost}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        assert request.headers["Authorization"] == "Bearer test-token-3"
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
            return httpx.Response(200, json=self.rows)
        return httpx.Response(404)


def ctx_for(fake, store):
    client = httpx.Client(transport=httpx.MockTransport(fake))
    return FetchContext(client, NOW, NOW - timedelta(hours=6), None, 200.0, state={"store": store})


@pytest.fixture(autouse=True)
def token(monkeypatch):
    for name in ("APIFY_TOKEN", "APIFY_TOKEN2"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("APIFY_TOKEN3", "test-token-3")


def test_fetch_end_to_end_on_account_three():
    store = MemoryStore()
    fake = FakeApify([row(), row(postId="2222", postUrl=G2 + "posts/2222/", groupUrl=G2), row(listing={"a": 1})])
    jobs = FacebookGroups().fetch(ctx_for(fake, store))
    assert len(fake.started) == 1
    s = fake.started[0]
    assert s["path"] == "/v2/acts/monkey.d.scraping~facebook-groups-scraper/runs"
    assert s["input"] == run_input(load_config())
    assert float(s["params"]["maxTotalChargeUsd"]) <= 0.06
    assert sorted(j.source_id for j in jobs) == ["1111222233334444", "2222"]
    assert month_spend(store, NOW.date(), "apify3:", "apify3:facebook_groups") == pytest.approx(0.03)
    assert month_spend(store, NOW.date()) == 0 and month_spend(store, NOW.date(), "apify2:") == 0


def test_budget_reached_returns_nothing(caplog):
    caplog.set_level(logging.INFO)
    store = MemoryStore()
    store.add_usage(NOW.date(), "apify3:facebook_groups", 3.0)
    fake = FakeApify([row()])
    assert FacebookGroups().fetch(ctx_for(fake, store)) == []
    assert fake.started == []
    assert "monthly Apify cap reached" in caplog.text


def test_post_text_never_reaches_the_log(caplog):
    caplog.set_level(logging.DEBUG)
    FacebookGroups().fetch(ctx_for(FakeApify([row(text="Platypus storefront")]), MemoryStore()))
    assert "Platypus" not in caplog.text and "Zebra" not in caplog.text and "Wombat" not in caplog.text


def test_source_attributes_and_registry():
    s = all_sources()["facebook_groups"]
    assert s is not None
    assert s.kind == "leads" and s.default_enabled is False and s.default_interval_minutes == 360
    assert s.free_text is True and s.gives_post_time is True
