"""Project leads: the lead rules, the checks on the AI answer, routes, the score, screening,
saving, cross-posts, phone alerts and the daily summary. The model and ntfy are mock
transports; no network. Every post is made up."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from collector.alerts import Ntfy
from collector.pipeline.leads import (
    LEAD_PROMPT, LeadAlerts, LeadCandidate, LeadChecker, LeadConfig, LeadPipeline, LeadRules,
    alert_text, assess, clean_summary, karachi_date, karachi_day_start, lead_fingerprint, lead_title,
    link_in_text, pick_route, score_lead, to_lead_verdict, to_usd,
)
from collector.pipeline.llm import LLMConfig, ModelChain, ProviderConfig
from collector.pipeline.run import Pipeline, run_collector
from collector.pipeline.store import MemoryStore
from collector.sources.base import FetchContext, RawJob, Source, SourceTimeout

NOW = datetime(2026, 12, 20, 10, 0, tzinfo=timezone.utc)      # 15:00 in Karachi
ENV = {"GEMINI_API_KEY": "test-gemini", "OPENROUTER_API_KEY": "test-or"}
TOPIC = "made-up-topic-for-tests"
DASH = "https://dash.example.com"
CONFIG = LeadConfig.load()

CLIENT = {
    "is_client": True, "staff_role": False, "work_kind": "website",
    "summary": "A booking website with online payments for a small studio.",
    "budget_text": None, "budget_max": None, "currency": None, "budget_type": None,
    "deadline_text": None, "location_limit": None, "open_to_pakistan": None, "route_asked": "none",
    "contact_email": None, "contact_link": None, "scam_signs": False, "copy_paste": False, "vague": False,
}


# ---- helpers ----

def post(sid="1", title="Need a booking website for my studio", body=None, minutes_ago=20,
         source="forum_a", **extra) -> RawJob:
    return RawJob(source=source, source_id=sid, url=f"https://forum.example.com/t/{source}-{sid}",
                  title=title, company=None, location=None,
                  description=body if body is not None else f"We want online booking and payments. Post {sid}.",
                  posted_at=NOW - timedelta(minutes=minutes_ago), extra={"place": "Example Forum", **extra})


def verdict(post_text="", **changes):
    return to_lead_verdict({**CLIENT, **changes}, post_text, "gemini:test", CONFIG.work_kinds)


def cand(job: RawJob, **changes) -> LeadCandidate:
    title = lead_title(job)
    c = LeadCandidate(job.source, job, title, lead_fingerprint(title, job.description))
    c.verdict = verdict(f"{title}\n{job.description}", **changes)
    return c


class FakeModel:
    """Gemini and OpenRouter stand-ins. by_title maps a post title to answer changes; a
    provider listed in `fail` answers with an error, one in `garble` with broken JSON."""

    def __init__(self, by_title=None, fail=(), garble=()):
        self.by_title = by_title or {}
        self.fail, self.garble = set(fail), set(garble)
        self.calls: list[tuple[str, list[dict]]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if "googleapis" in request.url.host:
            name, user = "gemini", body["contents"][0]["parts"][0]["text"]
        else:
            name, user = "openrouter", body["messages"][1]["content"]
        posts = json.loads(user)["posts"]
        self.calls.append((name, posts))
        if name in self.fail:
            return httpx.Response(500)
        if name in self.garble:
            text = "not json at all"
        else:
            text = json.dumps({"posts": [{"id": p["id"], **CLIENT, **self.by_title.get(p["title"], {})}
                                         for p in posts]})
        if name == "gemini":
            return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": text}]}}]})
        return httpx.Response(200, json={"choices": [{"message": {"content": text}}]})

    def posts_sent(self) -> int:
        return sum(len(p) for _n, p in self.calls)


def chain(model: FakeModel, store: MemoryStore, env=ENV) -> ModelChain:
    config = LLMConfig([
        ProviderConfig("gemini", "gemini", "flash-lite-test", "GEMINI_API_KEY", daily_requests=100),
        ProviderConfig("openrouter", "openai", "free-test", "OPENROUTER_API_KEY",
                       url="https://openrouter.example.com/v1/chat/completions", daily_requests=100),
    ])
    return ModelChain(config, store, now=NOW, client=httpx.Client(transport=httpx.MockTransport(model)), env=env)


class Phone:
    """An ntfy stand-in that records what it was sent."""

    def __init__(self, status=200):
        self.status = status
        self.sent: list[dict] = []
        self.client = httpx.Client(transport=httpx.MockTransport(self))

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.sent.append(json.loads(request.content))
        return httpx.Response(self.status, json={})


class LeadSource(Source):
    kind = "leads"
    default_interval_minutes = 30

    def __init__(self, sid: str, posts: list[RawJob], details=None):
        self.id = sid
        self.posts = posts
        self.details = details
        self.detail_calls = 0

    def fetch(self, ctx: FetchContext) -> list[RawJob]:
        return [RawJob(**{**p.__dict__, "extra": dict(p.extra)}) for p in self.posts]

    def fetch_details(self, ctx: FetchContext, job: RawJob) -> RawJob:
        self.detail_calls += 1
        return self.details(job)


def setup(model: FakeModel | None = None, settings=None, phone: Phone | None = None):
    store = MemoryStore(settings=settings or {})
    store.clock = lambda: NOW
    checker = LeadChecker(chain(model, store), CONFIG) if model else None
    alerts = LeadAlerts(store, Ntfy(TOPIC), DASH, client=phone.client) if phone else None
    return store, LeadPipeline(store, checker, CONFIG, alerts)


def run(store, leads, *sources, now=NOW):
    return run_collector(store, {s.id: s for s in sources}, "manual", now=now, only={s.id for s in sources},
                         pipeline=Pipeline(leads=leads),
                         client=httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(404))))


# ---- config, keys, rules ----

def test_the_config_file_loads():
    assert CONFIG.max_age_hours >= CONFIG.alert_max_age_hours > 0
    assert CONFIG.seller_titles and CONFIG.score["base"] > 0
    assert set(CONFIG.work_kinds) >= {"website", "automation", "ai_video", "other"}
    assert "none" not in CONFIG.work_kinds
    assert CONFIG.currency_to_usd["USD"] == 1.0


def test_the_prompt_lists_every_field_the_code_reads():
    for key in CLIENT:
        assert f'"{key}"' in LEAD_PROMPT


def test_a_cross_post_has_the_same_fingerprint():
    a = lead_fingerprint("[Hiring] Need a Shopify developer", "Fix our  checkout page.\n Budget $300")
    b = lead_fingerprint("need a shopify DEVELOPER (paid)", "fix our checkout page. budget $300")
    assert a == b and len(a) == 20
    assert a != lead_fingerprint("Need a Shopify developer", "Build a new theme.")


def test_lead_title():
    assert lead_title(post(title="  Need   a site ")) == "Need a site"
    assert lead_title(post(title=None, body="\n## Looking for an n8n expert\nDetails")) == "Looking for an n8n expert"
    assert lead_title(post(title=None, body="")) == "(untitled post)"


@pytest.mark.parametrize("title", [
    "[For Hire] React developer, 5 years",
    "For hire: Shopify expert",
    "Available for work - full stack dev",
    "Open to new projects!",
    "(Offering) WordPress fixes",
    "I'm looking for work as a designer",
    "Hire me for your next app",
    "[Task Completed] Logo for a cafe",
])
def test_seller_titles_are_dropped(title):
    assert LeadRules(CONFIG).prefilter(post(title=title), title) == "seller"


@pytest.mark.parametrize("title", [
    "[Hiring] React developer for a dashboard",
    "Looking for a developer to build an app",
    "Need someone available this weekend for a WordPress fix",
])
def test_client_titles_are_kept(title):
    assert LeadRules(CONFIG).prefilter(post(title=title), title) is None


def test_require_any_keeps_only_posts_with_those_words():
    rules = LeadRules(CONFIG)
    need = ["ai video", "runway"]
    kept = post(title="Editor wanted", body="Make an AI video ad for us", require_any=need)
    dropped = post(title="Editor wanted", body="Cut our wedding footage", require_any=need)
    partial = post(title="Editor wanted", body="Our runways are long", require_any=need)   # not a whole word
    assert rules.prefilter(kept, "Editor wanted") is None
    assert rules.prefilter(dropped, "Editor wanted") == "off_topic"
    assert rules.prefilter(partial, "Editor wanted") == "off_topic"


@pytest.mark.parametrize("job_type, reason", [("Full Time", "staff_role"), ("full-time", "staff_role"),
                                              ("Project", None), ("Part Time", None), (None, None)])
def test_a_full_time_listing_is_a_staff_role(job_type, reason):
    job = post(job_type=job_type) if job_type else post()
    assert LeadRules(CONFIG).postfilter(job, job.title) == reason


# ---- checking the AI answer ----

def test_an_answer_without_is_client_is_unusable():
    assert to_lead_verdict({**CLIENT, "is_client": None}, "", "m", CONFIG.work_kinds) is None
    assert to_lead_verdict({**CLIENT, "is_client": "maybe"}, "", "m", CONFIG.work_kinds) is None
    assert to_lead_verdict({**CLIENT, "is_client": "true"}, "", "m", CONFIG.work_kinds).is_client is True


def test_a_budget_the_post_does_not_contain_is_dropped():
    v = verdict("Need a site, budget is flexible", budget_text="$500", budget_max=500, currency="usd",
                budget_type="fixed")
    assert (v.budget_text, v.budget_max, v.currency, v.budget_type) == (None, None, None, None)


def test_a_budget_in_the_post_is_kept():
    v = verdict("Budget: $1,200 - 1,500 for the whole build", budget_text="$1,200 - 1,500", budget_max="1,500",
                currency="usd", budget_type="fixed")
    assert (v.budget_text, v.budget_max, v.currency, v.budget_type) == ("$1,200 - 1,500", 1500.0, "USD", "fixed")
    assert verdict("pay 40/hr", budget_text="40/hr", budget_max=40, currency="USD",
                   budget_type="weekly").budget_type is None


def test_contacts_must_be_in_the_post():
    text = "Email jobs@studio.example.com or apply at https://studio.example.com/apply"
    v = verdict(text, contact_email="jobs@studio.example.com", contact_link="https://studio.example.com/apply")
    assert v.contact_email == "jobs@studio.example.com" and v.contact_link == "https://studio.example.com/apply"
    v = verdict(text, contact_email="owner@studio.example.com", contact_link="https://studio.example.com/form")
    assert v.contact_email is None and v.contact_link is None


@pytest.mark.parametrize("link, ok", [
    ("https://a.example.com/x", True), ("<https://a.example.com/x>", True),
    ("javascript:alert(1)", False), ("a.example.com/x", False), (None, False),
])
def test_link_in_text(link, ok):
    assert (link_in_text(link, "go to https://a.example.com/x now") is not None) == ok


def test_summaries_hold_no_contacts_and_stay_short():
    assert clean_summary("Email me at a@example.com") is None
    assert clean_summary("See https://example.com for details") is None
    long = clean_summary(" ".join(f"word{n}" for n in range(40)))
    assert long.endswith("…") and len(long.split()) == 25


@pytest.mark.parametrize("given, kept", [("Mobile App", "mobile_app"), ("crm-erp", "crm_erp"),
                                         ("blockchain", "other"), ("none", "none"), (None, "other")])
def test_work_kinds_are_normalised(given, kept):
    assert verdict(work_kind=given).work_kind == kept


def test_an_unknown_route_asked_is_none():
    assert verdict(route_asked="carrier pigeon").route_asked == "none"


# ---- routes, money, score ----

@pytest.mark.parametrize("extra, changes, route", [
    ({"route_forced": "reply_on_post", "apply_route": "https://x.example.com"}, {"route_asked": "email"},
     ("reply_on_post", None)),
    ({"apply_route": "apply@x.example.com"}, {"contact_email": "jobs@x.example.com"},
     ("email_or_form", "apply@x.example.com")),
    ({}, {"contact_email": "jobs@x.example.com", "route_asked": "dm"}, ("email_or_form", "jobs@x.example.com")),
    ({}, {"contact_link": "https://x.example.com/form"}, ("email_or_form", "https://x.example.com/form")),
    ({}, {"route_asked": "form"}, ("email_or_form", None)),
    ({}, {"route_asked": "dm"}, ("direct_message", None)),
    ({"route_default": "direct_message"}, {"route_asked": "comment"}, ("reply_on_post", None)),
    ({"route_default": "direct_message"}, {}, ("direct_message", None)),
    ({"route_default": "made_up"}, {}, ("reply_on_post", None)),
])
def test_route_order(extra, changes, route):
    text = "write to jobs@x.example.com or use https://x.example.com/form"
    assert pick_route(verdict(text, **changes), post(**extra)) == route


def test_to_usd():
    assert to_usd(20000, "INR", CONFIG.currency_to_usd) == 230.0
    assert to_usd(100, "XYZ", CONFIG.currency_to_usd) is None
    assert to_usd(None, "USD", CONFIG.currency_to_usd) is None


def test_the_score():
    v = verdict("budget $1200", budget_text="$1200", budget_max=1200, currency="USD", budget_type="fixed")
    # base 45, website 10, fixed $1,000 or more 20, email or form 6, no replies 5, under 30 minutes 10
    assert score_lead(v, route="email_or_form", budget_usd=1200, replies=0, age_minutes=20, config=CONFIG) == 96
    weak = verdict("", vague=True, copy_paste=True, location_limit="EST overlap")
    # 45 + 10 - 30 (bid only) - 8 (12 replies) - 10 (over a day old) - 15 - 20 - 5
    assert score_lead(weak, route="bid_only", budget_usd=None, replies=12, age_minutes=2000, config=CONFIG) == 0
    v = verdict("pay $20/hr", budget_text="$20/hr", budget_max=20, currency="USD", budget_type="hourly")
    assert score_lead(v, route="reply_on_post", budget_usd=20, replies=None, age_minutes=60, config=CONFIG) == 66


def test_the_score_stays_within_0_and_100():
    config = LeadConfig(score={"base": 400}, work_kinds=CONFIG.work_kinds)
    assert score_lead(verdict(), route="email_or_form", budget_usd=None, replies=None, age_minutes=1,
                      config=config) == 100


@pytest.mark.parametrize("changes, reason", [
    ({"is_client": False}, "not_client"),
    ({"staff_role": True}, "staff_role"),
    ({"work_kind": "none"}, "not_software"),
    ({"scam_signs": True}, "scam_signs"),
    ({"open_to_pakistan": False, "location_limit": "US only"}, "location_limit"),
])
def test_dropped_after_the_check(changes, reason):
    assert assess(cand(post(), **changes), NOW, CONFIG)[0] == reason


def test_the_saved_row():
    job = post(body="x" * 9000, replies=True, route_default="direct_message")
    job.posted_at = NOW + timedelta(minutes=5)              # a clock ahead of ours
    reason, row = assess(cand(job, open_to_pakistan=None, location_limit="EST overlap", vague=True), NOW, CONFIG)
    assert reason is None
    assert len(row["body"]) == 8000 and row["posted_at"] == NOW.isoformat()
    assert row["replies"] is None                           # True is not a count
    assert row["route"] == "direct_message" and row["route_detail"] is None
    assert row["flags"] == ["vague", "location_limit"] and row["location_limit"] == "EST overlap"
    assert row["place"] == "Example Forum" and row["classified_by"] == "gemini:test"
    assert set(row) >= {"source", "source_id", "fingerprint", "url", "title", "summary", "work_kind", "score"}


# ---- the checker ----

def test_the_checker_sends_batches_of_ten_and_cuts_long_posts():
    store = MemoryStore()
    model = FakeModel()
    checker = LeadChecker(chain(model, store), CONFIG)
    cands = [LeadCandidate("forum_a", post(str(n), title=f"Need site {n}", body="y" * 5000), f"Need site {n}", f"fp{n}")
             for n in range(23)]
    checker.check(cands)
    assert [len(p) for _n, p in model.calls] == [10, 10, 3]
    assert all(len(p["text"]) == CONFIG.post_chars for _n, posts in model.calls for p in posts)
    assert all(c.verdict is not None for c in cands)
    assert (checker.stats.checked, checker.stats.unchecked) == (23, 0)


def test_a_broken_answer_goes_to_the_next_provider():
    store = MemoryStore()
    model = FakeModel(garble={"gemini"})
    checker = LeadChecker(chain(model, store), CONFIG)
    cands = [LeadCandidate("forum_a", post(), "Need a booking website for my studio", "fp1")]
    checker.check(cands)
    assert [n for n, _p in model.calls] == ["gemini", "openrouter"]
    assert cands[0].verdict.model == "openrouter:free-test"
    assert checker.stats.bad_answers == 1


def test_no_provider_leaves_posts_unchecked():
    store = MemoryStore()
    model = FakeModel(fail={"gemini", "openrouter"})
    checker = LeadChecker(chain(model, store), CONFIG)
    cands = [LeadCandidate("forum_a", post(), "t", "fp1")]
    checker.check(cands)
    assert cands[0].verdict is None and checker.stats.unchecked == 1


# ---- the pipeline, through run_collector ----

def test_a_run_saves_client_requests_only():
    model = FakeModel(by_title={"Selling my course on SEO": {"is_client": False}})
    store, leads = setup(model)
    source = LeadSource("forum_a", [
        post("1"),
        post("2", title="[For Hire] Python developer"),
        post("3", title="Old request", minutes_ago=60 * 50),
        post("4", title="Selling my course on SEO"),
    ])
    result = run(store, leads, source)
    stats = result["sources"]["forum_a"]
    assert (stats["fetched"], stats["new"], stats["fresh"], stats["matched"], stats["written"]) == (4, 4, 3, 2, 1)
    assert stats["rejected"] == {"seller": 1, "not_client": 1}
    assert result["totals"]["leads"] == 1 and result["totals"]["written"] == 0
    lead = store.leads[0]
    assert lead["source_id"] == "1" and lead["status"] == "new" and lead["route"] == "reply_on_post"
    assert [e["event"] for e in store.lead_events] == ["found"]
    assert {"forum_a:1", "forum_a:2", "forum_a:3", "forum_a:4"} <= store.seen
    assert model.posts_sent() == 2                     # the seller and the old post never reach the model


def test_a_seen_post_is_not_checked_again():
    model = FakeModel()
    store, leads = setup(model)
    source = LeadSource("forum_a", [post("1")])
    run(store, leads, source)
    _store, leads2 = None, LeadPipeline(store, LeadChecker(chain(model, store), CONFIG), CONFIG)
    result = run(store, leads2, source, now=NOW + timedelta(minutes=31))
    assert result["sources"]["forum_a"]["new"] == 0
    assert model.posts_sent() == 1 and len(store.leads) == 1


def test_a_post_without_a_model_answer_waits_for_the_next_run():
    store, leads = setup(model=None)
    source = LeadSource("forum_a", [post("1")])
    result = run(store, leads, source)
    assert result["sources"]["forum_a"]["unclassified"] == 1
    assert result["totals"]["leads_unchecked"] == 1 and result["totals"]["unclassified"] == 0
    assert store.leads == [] and "forum_a:1" not in store.seen
    model = FakeModel()
    leads2 = LeadPipeline(store, LeadChecker(chain(model, store), CONFIG), CONFIG)
    run(store, leads2, source, now=NOW + timedelta(minutes=31))
    assert len(store.leads) == 1 and "forum_a:1" in store.seen


def test_a_cross_post_in_the_same_run_is_checked_once_and_linked():
    model = FakeModel()
    store, leads = setup(model)
    a = LeadSource("forum_a", [post("1", source="forum_a")])
    b = LeadSource("forum_b", [post("1", title="[Hiring] Need a booking website for my studio",
                                    body="We want online booking and payments. Post 1.", source="forum_b")])
    result = run(store, leads, a, b)
    assert model.posts_sent() == 1 and len(store.leads) == 1
    kept = store.leads[0]
    other = b.posts[0].url if kept["source"] == "forum_a" else a.posts[0].url
    assert kept["other_urls"] == [other]
    assert result["sources"]["forum_a"]["duplicates"] + result["sources"]["forum_b"]["duplicates"] == 1


def test_a_cross_post_in_a_later_run_is_linked_without_a_model_call():
    model = FakeModel()
    store, leads = setup(model)
    run(store, leads, LeadSource("forum_a", [post("1", source="forum_a")]))
    leads2 = LeadPipeline(store, LeadChecker(chain(model, store), CONFIG), CONFIG)
    copy = post("9", source="forum_b")
    copy.description = "We want online booking and payments. Post 1."
    result = run(store, leads2, LeadSource("forum_b", [copy]), now=NOW + timedelta(minutes=31))
    assert model.posts_sent() == 1 and len(store.leads) == 1
    assert store.leads[0]["other_urls"] == [copy.url]
    assert result["sources"]["forum_b"]["duplicates"] == 1 and "forum_b:9" in store.seen


def test_details_are_read_for_survivors_only():
    def details(job):
        job.description = "Budget $800. " + job.description
        job.extra["apply_route"] = "apply@studio.example.com"
        return job

    model = FakeModel()
    store, leads = setup(model)
    source = LeadSource("forum_a", [post("1"), post("2", title="For hire: designer")], details=details)
    for p in source.posts:
        p.details_needed = True
    run(store, leads, source)
    assert source.detail_calls == 1
    assert store.leads[0]["route"] == "email_or_form"
    assert store.leads[0]["route_detail"] == "apply@studio.example.com"


def test_a_details_timeout_defers_the_post():
    def details(job):
        raise SourceTimeout()

    store, leads = setup(FakeModel())
    source = LeadSource("forum_a", [post("1")], details=details)
    source.posts[0].details_needed = True
    result = run(store, leads, source)
    assert result["sources"]["forum_a"]["deferred"] == 1
    assert store.leads == [] and "forum_a:1" not in store.seen


def test_lead_text_never_reaches_the_log(caplog):
    caplog.set_level(logging.DEBUG)
    phone = Phone()
    model = FakeModel(by_title={"Unique title Zebra": {
        "contact_email": "zed@shop.example.com", "budget_text": "$2000", "budget_max": 2000,
        "currency": "USD", "budget_type": "fixed", "summary": "Rebuild the Quokka storefront."}})
    store, leads = setup(model, phone=phone)
    run(store, leads, LeadSource("forum_a", [post("1", title="Unique title Zebra",
                                                  body="Mail zed@shop.example.com, budget $2000, Quokka Ltd")]))
    assert phone.sent                                  # an alert went out, and still:
    text = caplog.text
    for secret in ("Zebra", "zed@", "Quokka", "forum.example.com", TOPIC, "$2000"):
        assert secret not in text


# ---- alerts ----

def test_a_strong_fresh_lead_is_alerted_once():
    phone = Phone()
    model = FakeModel(by_title={"Need a booking website for my studio": {
        "contact_email": "jobs@studio.example.com", "budget_text": "$1500", "budget_max": 1500,
        "currency": "USD", "budget_type": "fixed"}})
    store, leads = setup(model, phone=phone)
    body = "Budget $1500. Email jobs@studio.example.com"
    result = run(store, leads, LeadSource("forum_a", [post("1", body=body)]))
    assert result["totals"]["alerted"] == 1 and result["sources"]["forum_a"]["alerted"] == 1
    sent = phone.sent[0]
    assert sent["topic"] == TOPIC and sent["title"] == "Need a booking website for my studio"
    assert sent["click"] == f"{DASH}/projects" and sent["tags"] == ["briefcase"]
    assert sent["message"].startswith("Example Forum · Website · $1500 · score ")
    assert sent["message"].endswith("Reply by: email or form the poster gave")
    assert store.leads[0]["alerted_at"] == NOW
    assert [e["event"] for e in store.lead_events] == ["found", "alerted"]


@pytest.mark.parametrize("minutes_ago, changes, route_forced", [
    (20, {"vague": True}, None),                     # score under 70
    (20, {}, "bid_only"),                            # never a bid-only lead
    (60 * 7, {}, None),                              # older than 6 hours
])
def test_no_alert(minutes_ago, changes, route_forced):
    phone = Phone()
    model = FakeModel(by_title={"Need a booking website for my studio": changes})
    store, leads = setup(model, settings={"lead_alert_min_score": 70}, phone=phone)
    extra = {"route_forced": route_forced} if route_forced else {}
    run(store, leads, LeadSource("forum_a", [post("1", minutes_ago=minutes_ago, **extra)]))
    assert len(store.leads) == 1 and phone.sent == []


def test_the_daily_cap_counts_alerts_already_sent_today():
    phone = Phone()
    good = {"budget_text": "$2000", "budget_max": 2000, "currency": "USD", "budget_type": "fixed"}
    titles = [f"Need site number {n}" for n in range(3)]
    model = FakeModel(by_title={t: good for t in titles})
    store, leads = setup(model, settings={"lead_alerts_daily_max": 2}, phone=phone)
    store.lead_events.append({"lead_id": "old", "source": "forum_a", "event": "alerted", "at": NOW - timedelta(hours=1)})
    store.lead_events.append({"lead_id": "older", "source": "forum_a", "event": "alerted",
                              "at": karachi_day_start(NOW) - timedelta(minutes=1)})     # yesterday in Karachi
    posts = [post(str(n), title=t, body=f"Budget $2000 for job {n}", minutes_ago=10 + n) for n, t in enumerate(titles)]
    result = run(store, leads, LeadSource("forum_a", posts))
    assert result["totals"]["alerted"] == 1 and len(phone.sent) == 1
    assert phone.sent[0]["title"] == "Need site number 0"          # the freshest of equal scores


def test_a_refused_alert_is_not_marked(caplog):
    phone = Phone(status=500)
    model = FakeModel(by_title={"Need a booking website for my studio": {
        "budget_text": "$2000", "budget_max": 2000, "currency": "USD", "budget_type": "fixed"}})
    store, leads = setup(model, phone=phone)
    result = run(store, leads, LeadSource("forum_a", [post("1", body="Budget $2000")]))
    assert len(phone.sent) == 1 and result["totals"]["alerted"] == 0
    assert store.leads[0]["alerted_at"] is None
    assert "AlertError status=500" in caplog.text


def test_alerts_are_off_without_a_topic(caplog):
    caplog.set_level(logging.INFO)
    store = MemoryStore()
    alerts = LeadAlerts(store, None, DASH)
    assert alerts.send([{"score": 99}], NOW, CONFIG) == {}
    assert alerts.daily_summary(NOW) is False
    assert "alerts: off" in caplog.text


def test_the_daily_summary_goes_once_a_day_after_its_hour():
    phone = Phone()
    store = MemoryStore(settings={"lead_summary_hour": 21})
    alerts = LeadAlerts(store, Ntfy(TOPIC), DASH, client=phone.client)
    evening = datetime(2026, 12, 20, 16, 30, tzinfo=timezone.utc)           # 21:30 in Karachi
    store.clock = lambda: evening - timedelta(hours=2)
    store.insert_leads([{"source": "forum_a", "source_id": "1", "fingerprint": "f1", "url": "https://x.example.com/1",
                         "title": "Need an n8n flow", "place": "Example Forum", "score": 81,
                         "posted_at": evening.isoformat()}])
    store.mark_lead_alerted("lead-1")
    assert alerts.daily_summary(evening - timedelta(hours=1)) is False      # 20:30: too early
    assert alerts.daily_summary(evening) is True
    assert alerts.daily_summary(evening + timedelta(minutes=30)) is False   # already sent today
    sent = phone.sent[0]
    assert sent["title"] == "Projects today: 1 new, 1 alerted"
    assert sent["message"] == "Waiting on the Projects page: 1.\n- Need an n8n flow (Example Forum, score 81)"
    assert alerts.daily_summary(evening + timedelta(days=1)) is True        # the next day
    assert len(phone.sent) == 2


def test_karachi_days():
    late = datetime(2026, 12, 20, 20, 0, tzinfo=timezone.utc)               # 01:00 on the 21st in Karachi
    assert karachi_date(late).isoformat() == "2026-12-21"
    assert karachi_day_start(late) == datetime(2026, 12, 20, 19, 0, tzinfo=timezone.utc)
    assert karachi_day_start(NOW) == datetime(2026, 12, 19, 19, 0, tzinfo=timezone.utc)


def test_alert_text_without_budget_or_summary():
    text = alert_text({"place": "r/example", "work_kind": "automation", "score": 77, "route": "direct_message"})
    assert text == "r/example · Automation · no budget stated · score 77\nReply by: direct message"
