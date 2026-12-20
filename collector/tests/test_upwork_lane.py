"""The Upwork lane (M17): web search, the route finder, one message per business, and the pipeline
step before drafts and alerts. Every post, business and site here is made up. No network."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from collector.pipeline.leads import LeadConfig, LeadPipeline
from collector.pipeline.store import MemoryStore
from collector.pipeline.upwork_lane import UpworkLane, distinctive_phrase, phrase_found, post_text, route_of
from collector.sources.upwork import load_config
from collector.web_search import USAGE_KEY, WebSearch

NOW = datetime(2026, 12, 21, 10, 0, tzinfo=timezone.utc)
LANE = load_config()["lane"]
NOT_BUSINESS = LeadConfig.load().not_business_hosts

BODY = ("Budget: $800, fixed price\nSkills: WordPress\nClient: payment verified, 4 hires before\n\n"
        "We run Lotus Example Studio. Our members keep double booking the same evening yoga class slots every week. "
        "We need online booking with card payments.")
PHRASE = "Our members keep double booking the same evening yoga class slots every"

HOME = "<html><head><title>Lotus Example Studio</title></head><body><h1>Yoga in the city</h1><a href='/contact'>Contact</a></body></html>"
OTHER_HOME = "<html><head><title>Totally Different Bakery</title></head><body><h1>Bread</h1><a href='/contact'>Contact</a></body></html>"
CONTACT = "<html><body><h1>Contact</h1><a href='mailto:info@lotus.example.com'>Email</a><a href='mailto:zebra.person@lotus.example.com'>Zebra</a></body></html>"


def public(host, _port):
    return [(2, 1, 6, "", ("93.184.216.34", 0))]


class Web:
    """Tavily and the made-up business sites."""

    def __init__(self, results=None, status=200):
        self.results = results if results is not None else {}
        self.status = status
        self.searches: list[dict] = []
        self.pages: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        host, path = request.url.host, request.url.path
        if host == "api.tavily.com":
            assert request.headers["Authorization"] == "Bearer tvly-test"
            body = json.loads(request.content)
            self.searches.append(body)
            if self.status != 200:
                return httpx.Response(self.status, json={"detail": {"error": "no"}})
            kind = "exact" if body.get("exact_match") else "site"
            return httpx.Response(200, json={"query": body["query"], "results": self.results.get(kind, [])})
        self.pages.append(f"{host}{path}")
        if path == "/robots.txt":
            return httpx.Response(404)
        site = {"lotus.example.com": {"/": HOME, "/contact": CONTACT},
                "bakery.example.net": {"/": OTHER_HOME, "/contact": CONTACT}}.get(host.removeprefix("www."), {})
        return httpx.Response(200, html=site[path]) if path in site else httpx.Response(404)


def lead(**changes):
    base = {"source": "upwork", "source_id": "u1", "fingerprint": "fp1", "url": "https://www.upwork.com/jobs/~021",
            "place": "Upwork", "title": "Booking for a yoga studio", "body": BODY, "posted_at": NOW.isoformat(),
            "summary": "Online booking for a yoga studio.", "work_kind": "website", "route": "bid_only",
            "route_detail": None, "score": 75, "flags": [], "business_name": None, "business_url": None}
    base.update(changes)
    return base


def setup(leads, web=None, *, key=True, store=None):
    store = store or MemoryStore()
    store.clock = lambda: NOW
    store.insert_leads(leads)
    web = web or Web()
    search = WebSearch(store, "tvly-test", daily_max=LANE["search_daily_max"]) if key else None
    lane = UpworkLane(store, None, search, LANE, not_business_hosts=NOT_BUSINESS,
                      client=httpx.Client(transport=httpx.MockTransport(web)), resolve=public, pagespeed_key="")
    return store, lane, web


def site_result(url, title):
    return {"site": [{"url": url, "title": title, "content": "..."}]}


# ---- helpers ----

def test_post_text_and_phrase():
    assert post_text(BODY).startswith("We run Lotus Example Studio.")
    assert distinctive_phrase(BODY) == PHRASE
    assert distinctive_phrase("Short one. Also short.") is None
    assert phrase_found(PHRASE, "hello " + PHRASE.lower() + " slots")
    assert not phrase_found(PHRASE, "a different text about yoga")


def test_route_of():
    assert route_of({"kind": "email", "value": "info@x.example.com", "url": "https://x.example.com/contact"}) == "info@x.example.com"
    assert route_of({"kind": "form", "value": "Contact form", "url": "https://x.example.com/contact"}) == "https://x.example.com/contact"
    assert route_of(None) is None and route_of({"kind": "phone", "value": "1"}) is None


# ---- web search ----

def test_no_key_means_no_search(monkeypatch):
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)
    assert WebSearch.from_env(MemoryStore()) is None
    monkeypatch.setenv("TAVILY_API_KEY", "tvly-test")
    assert WebSearch.from_env(MemoryStore(), daily_max=3).daily_max == 3


def test_search_request_usage_and_daily_cap():
    store = MemoryStore()
    web = Web({"exact": [{"url": "https://www.reddit.com/r/x/comments/1/", "title": "t", "content": "c"}]})
    client = httpx.Client(transport=httpx.MockTransport(web))
    search = WebSearch(store, "tvly-test", daily_max=2)
    got = search.search(client, '"some phrase"', now=NOW, exact=True, exclude_domains=["upwork.com"])
    assert [r.url for r in got] == ["https://www.reddit.com/r/x/comments/1/"]
    assert web.searches[0] == {"query": '"some phrase"', "search_depth": "basic", "max_results": 5, "include_answer": False,
                               "include_raw_content": False, "exact_match": True, "exclude_domains": ["upwork.com"]}
    search.search(client, "q2", now=NOW)
    assert search.search(client, "q3", now=NOW) == [] and len(web.searches) == 2     # the daily cap
    assert store.usage([NOW.date()], USAGE_KEY) == {(NOW.date().isoformat(), USAGE_KEY): 2} or \
        sum(store.usage([NOW.date()], USAGE_KEY).values()) == 2


@pytest.mark.parametrize("status", [401, 429, 432, 433])
def test_a_bad_key_or_used_up_plan_stops_searching(status, caplog):
    caplog.set_level(logging.DEBUG)
    web = Web(status=status)
    search = WebSearch(MemoryStore(), "tvly-test", daily_max=30)
    client = httpx.Client(transport=httpx.MockTransport(web))
    assert search.search(client, "secret platypus query", now=NOW) == []
    assert search.stopped is True and search.search(client, "again", now=NOW) == [] and len(web.searches) == 1
    assert "platypus" not in caplog.text and f"HTTP {status}" in caplog.text


# ---- the lane ----

def test_a_site_in_the_post_gives_its_role_address():
    store, lane, web = setup([lead(business_url="https://lotus.example.com/")], key=False)
    routed = lane.run(NOW)
    saved = store.leads[0]
    assert routed[saved["id"]]["result"] == "named_business"
    assert (saved["route"], saved["route_detail"], saved["contact_key"]) == ("outside_contact", "info@lotus.example.com", "lotus.example.com")
    assert saved["business_url"] == "https://lotus.example.com/" and saved["brief"]["host"] == "lotus.example.com"
    assert "zebra" not in json.dumps(saved["brief"]).lower()              # a person's address is never kept
    assert [e["event"] for e in store.lead_events] == ["found", "routed"]
    assert web.searches == []


def test_a_named_business_is_found_by_search_and_checked_on_its_home_page():
    web = Web(site_result("https://www.lotus.example.com/about?x=1", "Lotus Example Studio - Yoga"))
    store, lane, _ = setup([lead(business_name="Lotus Example Studio")], web)
    lane.run(NOW)
    saved = store.leads[0]
    assert saved["lane_result"] == "named_business" and saved["route_detail"] == "info@lotus.example.com"
    assert saved["business_url"] == "https://www.lotus.example.com/"
    assert web.searches[0]["query"] == '"Lotus Example Studio" official website'
    assert "upwork.com" in web.searches[0]["exclude_domains"] and "reddit.com" in web.searches[0]["exclude_domains"]


def test_a_found_site_that_does_not_show_the_name_is_not_used():
    web = Web({**site_result("https://bakery.example.net/", "Lotus Example Studio"), "exact": []})
    store, lane, _ = setup([lead(business_name="Lotus Example Studio")], web)
    lane.run(NOW)
    saved = store.leads[0]
    assert saved["lane_result"] == "bid_only" and saved["route"] == "bid_only"
    assert "bakery.example.net" not in store.briefs
    assert [bool(s.get("exact_match")) for s in web.searches] == [False, True]   # then the same-request search


def test_directory_and_social_results_are_never_the_business_site():
    web = Web({"site": [{"url": "https://www.yelp.com/biz/lotus", "title": "Lotus Example Studio", "content": ""},
                        {"url": "https://www.facebook.com/lotus", "title": "Lotus Example Studio", "content": ""}]})
    store, lane, _ = setup([lead(business_name="Lotus Example Studio")], web)
    lane.run(NOW)
    assert store.leads[0]["lane_result"] == "bid_only" and web.pages == []


def test_a_business_already_contacted_is_not_routed_again():
    store = MemoryStore()
    store.leads.append({"id": "old", "source": "upwork", "source_id": "u0", "contact_key": "lotus.example.com", "status": "replied",
                        "score": 80, "first_seen_at": NOW - timedelta(days=3)})
    store, lane, web = setup([lead(business_url="https://lotus.example.com/")], store=store, key=False)
    lane.run(NOW)
    saved = store.leads[-1]
    assert (saved["lane_result"], saved["route"], saved["contact_key"]) == ("business_contacted", "bid_only", "lotus.example.com")
    assert web.pages == []


def test_a_copy_already_held_from_an_open_place_is_the_same_request():
    store, lane, web = setup([lead()], key=False)
    store.leads[0]["other_urls"] = ["https://www.reddit.com/r/forhire/comments/abc/booking/"]
    lane.run(NOW)
    saved = store.leads[0]
    assert (saved["lane_result"], saved["route"]) == ("same_request", "outside_contact")
    assert saved["route_detail"] == "https://www.reddit.com/r/forhire/comments/abc/booking/"


def test_the_same_request_found_by_an_exact_search_on_an_open_place():
    hit = {"url": "https://www.reddit.com/r/forhire/comments/xyz/", "title": "[Hiring] booking", "content": "... " + PHRASE + " slots ..."}
    mirror = {"url": "https://jobs-mirror.example.com/upwork-job-1", "title": "Upwork job", "content": PHRASE}
    elsewhere = {"url": "https://randomblog.example.org/p", "title": "Blog", "content": PHRASE}
    web = Web({"exact": [mirror, elsewhere, hit]})
    store, lane, _ = setup([lead()], web)
    lane.run(NOW)
    saved = store.leads[0]
    assert saved["lane_result"] == "same_request" and saved["route_detail"] == hit["url"]
    assert web.searches[0]["query"] == f'"{PHRASE}"' and web.searches[0]["exact_match"] is True


def test_without_a_route_the_lead_stays_bid_only():
    store, lane, web = setup([lead(business_name="Lotus Example Studio")], key=False)
    lane.run(NOW)
    assert store.leads[0]["lane_result"] == "bid_only" and web.pages == [] and web.searches == []


def test_low_scores_get_no_lookups_and_middle_scores_no_searches():
    web = Web(site_result("https://lotus.example.com/", "Lotus Example Studio"))
    store, lane, _ = setup([lead(score=40, business_url="https://lotus.example.com/"),
                            lead(source_id="u2", fingerprint="fp2", score=55, business_name="Lotus Example Studio")], web)
    lane.run(NOW)
    assert [x["lane_result"] for x in store.leads] == ["bid_only", "bid_only"]
    assert web.searches == [] and web.pages == []


def test_old_or_handled_leads_are_left_alone():
    store, lane, _ = setup([lead()], key=False)
    store.leads[0]["first_seen_at"] = NOW - timedelta(hours=13)
    assert lane.run(NOW) == {}
    store.leads[0]["first_seen_at"] = NOW
    store.leads[0]["status"] = "skipped"
    assert lane.run(NOW) == {}


def test_the_lane_logs_counts_only(caplog):
    caplog.set_level(logging.DEBUG)
    store, lane, _ = setup([lead(business_url="https://lotus.example.com/")], key=False)
    lane.run(NOW)
    ours = "\n".join(r.getMessage() for r in caplog.records if r.name.startswith("collector"))
    assert "upwork lane: leads=1 routed=1 searches=0 results[named_business=1]" in ours
    for secret in ("Lotus", "lotus.example.com", "info@", "yoga"):
        assert secret not in ours


def test_a_store_without_the_lane_columns_skips_the_lane(caplog):
    class OldStore(MemoryStore):
        def leads_for_lane(self, *a, **k):
            raise RuntimeError("column leads.lane_at does not exist")

    _store, lane, _ = setup([lead()], store=OldStore(), key=False)
    assert lane.run(NOW) == {}
    assert "upwork lane skipped" in caplog.text


# ---- the pipeline step ----

class FakeAlerts:
    def __init__(self):
        self.sent: list[dict] = []

    def send(self, leads, now, config):
        self.sent = [dict(x) for x in leads if x["route"] != "bid_only"]
        return {}

    def daily_summary(self, now):
        return False


def test_the_lane_runs_before_alerts_and_updates_this_runs_leads():
    store, lane, _ = setup([lead(business_url="https://lotus.example.com/"),
                            lead(source_id="u2", fingerprint="fp2")], key=False)
    alerts = FakeAlerts()
    pipeline = LeadPipeline(store, None, LeadConfig.load(), alerts, None, lane)
    pipeline.new_leads = [dict(x) for x in store.leads]
    pipeline.after_writes(NOW)
    assert [(x["source_id"], x["route"], x["route_detail"]) for x in alerts.sent] == [
        ("u1", "outside_contact", "info@lotus.example.com")]
