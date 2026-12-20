"""First-message drafts and the research step (M15): the draft checks, the model call, the
step after each run, and the new lead fields (business name and site, reply instruction).
Every post, business and project here is made up."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from collector.pipeline.lead_drafts import (
    MAX_TRIES, DraftInput, DraftRejected, LeadResearch, check_draft, draft_message, write_draft,
)
from collector.pipeline.leads import (
    LeadCandidate, LeadConfig, LeadPipeline, alert_text, assess, business_url_in_text, clean_instruction,
    lead_fingerprint, lead_title, name_in_text, to_lead_verdict,
)
from collector.pipeline.llm import LLMConfig, ModelChain, ProviderConfig
from collector.pipeline.store import MemoryStore
from collector.projects import OwnerProject
from collector.sources.base import RawJob

NOW = datetime(2026, 12, 20, 10, 0, tzinfo=timezone.utc)
ENV = {"GEMINI_API_KEY": "test-gemini", "OPENROUTER_API_KEY": "test-or"}
CONFIG = LeadConfig.load()
SITE = "https://studio.example.com/"

PROJECT = OwnerProject(
    id="studio-booking", title="Booking website for a small fitness studio",
    link="https://portfolio.example.com/studio-booking", kinds=("website", "fullstack"),
    stack=("Next.js", "Stripe", "PostgreSQL"),
    built="Class timetable, online booking and card payments, with reminder emails.",
    price_min_usd=500, price_max_usd=1200, delivery_min_days=7, delivery_max_days=14,
)

LEAD = {
    "id": "lead-1", "source": "forum_a", "title": "Need a booking page for my yoga studio",
    "body": "Our studio has 3 rooms and 120 members. We want online booking with Stripe. "
            "Our site is https://studio.example.com",
    "place": "Example Forum", "summary": "Online booking with payments for a yoga studio.",
    "work_kind": "website", "budget_text": "$800", "deadline_text": None, "route": "reply_on_post",
    "score": 80, "business_name": None, "business_url": None, "quote_expected": False,
    "brief": None, "draft_tries": 0,
}

GOOD = {
    "first_lines": [
        "Booking for 3 rooms and 120 members is where double bookings start, so room limits belong in the booking step.",
        "Do you want members to pay per class through Stripe, or buy class packs first?",
    ],
    "project_id": "studio-booking",
    "project_line": "I built a booking website for a small fitness studio with a class timetable, "
                    "online booking and Stripe card payments.",
    "plan": ["Map your rooms and class times into one schedule",
             "Add booking with Stripe checkout and reminder emails",
             "Test it with a few members before launch"],
    "question": None,
    "quote": None,
}

BRIEF_ANSWER = {"sells": {"text": "Yoga classes and memberships", "page": "1"}, "customers": None, "problems": []}


def given(lead=None, projects=(PROJECT,), brief=None) -> DraftInput:
    return DraftInput({**LEAD, **(lead or {})}, list(projects), brief)


def check(changes=None, **lead) -> dict:
    return check_draft({**GOOD, **(changes or {})}, given(lead), "gemini:test", NOW)


# ---- the checks ----

def test_a_good_draft_is_saved_with_source_tags():
    draft = check()
    assert draft["first_lines"] == GOOD["first_lines"] and draft["first_line_source"] == "post"
    assert draft["project_id"] == "studio-booking" and draft["model"] == "gemini:test"
    assert [p["source"] for p in draft["parts"]] == ["project:studio-booking", "post"]
    assert draft["parts"][0]["text"].endswith(" https://portfolio.example.com/studio-booking")
    assert draft["parts"][1]["text"].startswith("How I'd do it: 1) Map your rooms")
    assert 35 <= draft["words"] <= 110 and draft["made_at"] == NOW.isoformat()


@pytest.mark.parametrize("source", ["freelancer", "peopleperhour"])
def test_marketplace_drafts_carry_no_link(source):
    draft = check(source=source)
    assert draft["no_link"] is True
    assert "portfolio.example.com" not in draft_message(draft)
    assert draft["parts"][0]["text"].endswith("Stripe card payments.")
    assert check()["no_link"] is False


def test_the_message_uses_the_first_line_the_owner_picks():
    draft = check()
    second = draft_message(draft, 1)
    assert second.startswith(GOOD["first_lines"][1]) and "\n\nI built a booking website" in second
    assert draft_message(draft).startswith(GOOD["first_lines"][0])


LINE = GOOD["first_lines"][0]


@pytest.mark.parametrize("changes, reason", [
    ({"first_lines": ["Hi there, " + LINE, GOOD["first_lines"][1]]}, "greeting"),
    ({"first_lines": [LINE, LINE]}, "first_lines_same"),
    ({"first_lines": [LINE, "Looking for a booking page with Stripe? That fits 3 rooms well."]}, "stock_opener"),
    ({"first_lines": ["I can help with booking for 3 rooms and 120 members.", LINE]}, "stock_opener"),
    ({"first_lines": [LINE]}, "first_lines_missing"),
    ({"first_lines": [LINE.replace("120", "150"), GOOD["first_lines"][1]]}, "first_line_number"),
    ({"first_lines": ["I have 6 years of experience with booking sites.", GOOD["first_lines"][1]]}, "first_line_banned"),
    ({"project_id": "another-project"}, "unknown_project"),
    ({"project_line": "I built booking for 40 studios with Next.js."}, "project_number"),
    ({"project_line": "As an expert, I built a booking site with Stripe."}, "project_line_banned"),
    ({"project_line": None}, "project_line_missing"),
    ({"plan": ["Map rooms", "Email me at someone@example.com"]}, "plan_contact"),
    ({"plan": ["Ship the booking page in 2 days", "Test with members"]}, "plan_number"),
    ({"plan": ["Map your rooms and class times"]}, "plan_short"),
    ({"plan": None, "question": None}, "plan_missing"),
    ({"plan": None, "question": "Is the schedule on https://studio.example.com/classes current?"}, "question_contact"),
    ({"first_lines": ["Booking for 3 rooms.", "Stripe or packs?"], "project_id": None, "project_line": None,
      "plan": None, "question": "Which rooms first?"}, "length"),
    ({"plan": ["I hope to map your rooms", "Add booking", "Test"]}, "plan_banned"),
    ({"first_lines": ["A Django back end would handle 120 members easily.", GOOD["first_lines"][1]]}, "first_line_tool"),
    ({"project_line": "I built a booking website for a fitness studio in React and Stripe."}, "project_tool"),
    ({"plan": ["Map your rooms and class times", "Build the booking flow in Laravel"]}, "plan_tool"),
])
def test_a_draft_that_fails_a_check_is_refused(changes, reason):
    with pytest.raises(DraftRejected) as err:
        check(changes)
    assert str(err.value) == reason


def test_a_draft_over_110_words_is_refused():
    first = ("Booking for 3 rooms and 120 members is where double bookings start, so room limits and waiting "
             "lists belong in the booking step itself, not in a spreadsheet.")     # 28 words
    long_step = "Set up " + " ".join(["each"] * 15) + " room"                       # 18 words
    with pytest.raises(DraftRejected, match="^length$"):
        check({"first_lines": [first, GOOD["first_lines"][1]], "plan": [long_step] * 3,
               "quote": "About $600, 7 days."}, quote_expected=True)


def test_tools_from_the_post_or_the_chosen_project_may_be_named():
    draft = check({"plan": ["Map your rooms and class times", "Add Stripe checkout with PostgreSQL storage"]})
    assert "PostgreSQL" in draft["parts"][1]["text"]           # in the project's stack, not in the post
    with pytest.raises(DraftRejected, match="plan_tool"):     # without a project, only the post's tools
        check({"project_id": None, "project_line": None,
               "plan": ["Map your rooms and class times", "Add Stripe checkout with PostgreSQL storage"]})


def test_a_tool_name_with_digits_is_not_a_number():
    flow = OwnerProject(**{**PROJECT.__dict__, "id": "order-sync", "stack": ("n8n", "Stripe"),
                           "title": "Order flow for a studio shop"})
    draft = check_draft({**GOOD, "project_id": "order-sync",
                         "project_line": "I built an n8n order flow for a studio shop with Stripe card payments."},
                        DraftInput(LEAD, [flow], None), "gemini:test", NOW)
    assert "n8n" in draft["parts"][0]["text"]


def test_numbers_must_match_whole_numbers_in_the_post():
    with pytest.raises(DraftRejected, match="plan_number"):
        check({"plan": ["Ship the booking page in 12 days", "Test with members"]})     # "12" is not "120"
    draft = check({"plan": ["Make booking fast for 1200 monthly visits", "Test with members"]},
                  body=LEAD["body"] + " We get 1,200 visits a month.")
    assert draft["parts"][1]["text"].startswith("How I'd do it: 1) Make booking fast for 1200")


def test_a_draft_without_a_project_is_allowed():
    draft = check({"project_id": None, "project_line": None})
    assert draft["project_id"] is None and [p["source"] for p in draft["parts"]] == ["post"]


def test_a_quote_inside_the_project_ranges_is_kept_where_the_place_expects_one():
    draft = check({"quote": "About $600 to $900, 7 to 10 days."}, quote_expected=True)
    assert draft["parts"][-1] == {"text": "About $600 to $900, 7 to 10 days.", "source": "project:studio-booking:price"}


def test_a_quote_is_dropped_where_the_place_does_not_expect_one():
    draft = check({"quote": "About $600 to $900, 7 to 10 days."})
    assert all("price" not in p["source"] for p in draft["parts"])


@pytest.mark.parametrize("quote", ["About $2000, 7 days.", "About $600, 30 days.", "About $100."])
def test_a_quote_outside_the_project_ranges_is_refused(quote):
    with pytest.raises(DraftRejected, match="quote_outside_range"):
        check({"quote": quote}, quote_expected=True)


def test_numbers_from_the_brief_may_open_the_draft():
    brief = {"lines": [{"label": "Mobile scores", "text": "speed 38/100", "url": "https://pagespeed.example.com"}]}
    first = ["Your booking page scores 38 on mobile speed, which hurts when 120 members book from phones.",
             GOOD["first_lines"][1]]
    draft = check_draft({**GOOD, "first_lines": first}, given(brief=brief), "gemini:test", NOW)
    assert draft["first_lines"][0] == first[0]


# ---- the model call ----

class DraftModel:
    """Gemini and OpenRouter stand-ins. A brief request (pages) gets BRIEF_ANSWER; a draft
    request gets the answer set for that provider: a dict, or "garble" for broken JSON."""

    def __init__(self, gemini=GOOD, openrouter=GOOD):
        self.answers = {"gemini": gemini, "openrouter": openrouter}
        self.calls: list[tuple[str, str]] = []          # (provider, "brief" or "draft")

    def __call__(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if "googleapis" in request.url.host:
            name, user = "gemini", body["contents"][0]["parts"][0]["text"]
        else:
            name, user = "openrouter", body["messages"][1]["content"]
        kind = "brief" if "pages" in json.loads(user) else "draft"
        self.calls.append((name, kind))
        answer = BRIEF_ANSWER if kind == "brief" else self.answers[name]
        text = "not json at all" if answer == "garble" else json.dumps(answer)
        if name == "gemini":
            return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": text}]}}]})
        return httpx.Response(200, json={"choices": [{"message": {"content": text}}]})

    def drafts_asked(self) -> int:
        return sum(1 for _n, kind in self.calls if kind == "draft")


def chain(model: DraftModel, store: MemoryStore) -> ModelChain:
    config = LLMConfig([
        ProviderConfig("gemini", "gemini", "flash-lite-test", "GEMINI_API_KEY", daily_requests=100),
        ProviderConfig("openrouter", "openai", "free-test", "OPENROUTER_API_KEY",
                       url="https://openrouter.example.com/v1/chat/completions", daily_requests=100),
    ])
    return ModelChain(config, store, now=NOW, client=httpx.Client(transport=httpx.MockTransport(model)), env=ENV)


def test_a_refused_draft_goes_to_the_next_provider_without_parking_the_first():
    store = MemoryStore()
    bad = {**GOOD, "first_lines": ["Hello! " + LINE, GOOD["first_lines"][1]]}
    c = chain(DraftModel(gemini=bad), store)
    draft, reasons = write_draft(c, given(), NOW)
    assert draft is not None and draft["model"].startswith("openrouter") and reasons == ["greeting"]
    assert "gemini" not in c.parked


def test_no_usable_answer_gives_no_draft_and_the_reasons():
    store = MemoryStore()
    draft, reasons = write_draft(chain(DraftModel(gemini="garble", openrouter={**GOOD, "plan": None}), store),
                                 given(), NOW)
    assert draft is None and reasons == ["not_json", "plan_missing"]


def test_the_model_never_sees_the_owners_prices_as_claims_or_other_leads():
    store = MemoryStore()
    seen: list[dict] = []

    def capture(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(json.loads(request.content)["contents"][0]["parts"][0]["text"]))
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": json.dumps(GOOD)}]}}]})

    config = LLMConfig([ProviderConfig("gemini", "gemini", "flash-lite-test", "GEMINI_API_KEY", daily_requests=100)])
    c = ModelChain(config, store, now=NOW, client=httpx.Client(transport=httpx.MockTransport(capture)), env=ENV)
    write_draft(c, given({"body": "y" * 5000}), NOW)
    sent = seen[0]
    assert set(sent) == {"post", "reply_by", "quote_expected", "outside_contact", "brief", "projects"}
    assert sent["outside_contact"] is False
    assert len(sent["post"]["text"]) == 2500
    assert sent["projects"][0]["id"] == "studio-booking" and sent["projects"][0]["price_usd"] == [500, 1200]


# ---- the step after each run ----

HOME = """<html><head><title>Lotus Studio</title><script src="/_next/static/app.js"></script></head>
<body><h1>Yoga classes</h1><a href="/contact">Contact</a><a href="/about">About us</a></body></html>"""
CONTACT = """<html><body><h1>Contact</h1><a href="mailto:info@studio.example.com">Email us</a>
<form><input type="email"><textarea></textarea></form></body></html>"""


class Site:
    def __init__(self):
        self.requests: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request.url.path)
        pages = {"/": HOME, "/contact": CONTACT, "/about": "<html><body><h1>About</h1></body></html>"}
        if request.url.path in pages:
            return httpx.Response(200, html=pages[request.url.path])
        return httpx.Response(404)


def public(host, _port):
    return [(2, 1, 6, "", ("93.184.216.34", 0))]


def research_setup(model: DraftModel | None = None, projects=(PROJECT,), settings=None, leads=(LEAD,)):
    store = MemoryStore(settings=settings or {})
    store.clock = lambda: NOW
    store.projects = [p.row() for p in projects]
    rows = [{k: v for k, v in {**lead, "source_id": lead["id"], "posted_at": NOW.isoformat()}.items()
             if k not in ("id", "brief", "draft_tries")} for lead in leads]
    store.insert_leads(rows)
    site = Site()
    model = model or DraftModel()
    research = LeadResearch(store, chain(model, store), client=httpx.Client(transport=httpx.MockTransport(site)),
                            resolve=public, pagespeed_key="")
    return store, research, site, model


def test_a_good_lead_gets_a_brief_and_a_draft():
    store, research, site, model = research_setup(leads=[{**LEAD, "business_url": SITE}])
    drafted = research.run(NOW)
    lead = store.leads[0]
    assert drafted == {lead["id"]}
    assert lead["draft"]["project_id"] == "studio-booking" and lead["draft_at"] == NOW and lead["draft_tries"] == 1
    brief = lead["brief"]
    assert brief["contact"] == {"kind": "email", "value": "info@studio.example.com", "url": "https://studio.example.com/contact"}
    labels = [line["label"] for line in brief["lines"]]
    assert labels == ["Sells", "Built with", "Contact"]
    assert store.briefs["studio.example.com"] is brief
    assert site.requests[0] == "/robots.txt" and len(site.requests) <= 6


def test_two_leads_from_one_site_read_it_once():
    second = {**LEAD, "id": "lead-b", "title": "Members app for a yoga studio", "business_url": SITE}
    store, research, site, _model = research_setup(leads=[{**LEAD, "business_url": SITE}, second])
    assert len(research.run(NOW)) == 2
    assert site.requests.count("/") == 1
    assert store.leads[0]["brief"] == store.leads[1]["brief"]


def test_leads_below_the_draft_score_or_older_than_a_day_are_left_alone():
    store, research, _site, model = research_setup(settings={"lead_draft_min_score": 90})
    assert research.run(NOW) == set() and model.calls == []
    store, research, _site, model = research_setup()
    store.leads[0]["first_seen_at"] = NOW - timedelta(hours=25)
    assert research.run(NOW) == set() and model.calls == []


def test_a_refused_draft_is_tried_three_times_at_most():
    bad = {**GOOD, "plan": None}
    store, research, _site, model = research_setup(DraftModel(gemini=bad, openrouter=bad))
    for _ in range(MAX_TRIES + 2):
        assert research.run(NOW) == set()
    assert store.leads[0]["draft_tries"] == MAX_TRIES and store.leads[0].get("draft") is None
    assert model.drafts_asked() == MAX_TRIES * 2


def test_without_projects_the_brief_is_kept_and_the_draft_waits():
    store, research, site, model = research_setup(projects=(), leads=[{**LEAD, "business_url": SITE}])
    assert research.run(NOW) == set()
    lead = store.leads[0]
    assert lead["brief"]["host"] == "studio.example.com" and lead.get("draft") is None
    assert lead["draft_tries"] == 0 if "draft_tries" in lead else True
    assert model.drafts_asked() == 0
    reads = len(site.requests)
    store.projects = [PROJECT.row()]                     # the owner loads the file
    assert research.run(NOW) == {lead["id"]}
    assert len(site.requests) == reads                   # the saved brief is used again


def test_without_a_model_nothing_runs():
    store = MemoryStore()
    assert LeadResearch(store, None).run(NOW) == set()


def test_a_store_without_the_new_tables_skips_research(caplog):
    class OldStore(MemoryStore):
        def leads_needing_draft(self, *a, **k):
            raise httpx.HTTPStatusError("missing", request=httpx.Request("GET", "https://db.example.com"),
                                        response=httpx.Response(404))

    store = OldStore()
    with caplog.at_level(logging.WARNING):
        assert LeadResearch(store, chain(DraftModel(), store)).run(NOW) == set()
    assert "lead research skipped" in caplog.text


def test_research_logs_counts_only(caplog):
    _store, research, _site, _model = research_setup(leads=[{**LEAD, "business_url": SITE}])
    with caplog.at_level(logging.DEBUG):
        research.run(NOW)
    # The collector's own lines (the run silences httpx's request lines: collector/log.py).
    text = "\n".join(r.getMessage() for r in caplog.records if r.name.startswith("collector"))
    assert "lead research: leads=1 briefs=1 drafts=1" in text
    for private in ("yoga", "studio.example.com", "info@", "Booking website", "portfolio.example.com", "Stripe"):
        assert private not in text


# ---- the pipeline hook and the alert ----

class FakeResearch:
    def __init__(self, drafted=(), fail=False):
        self.drafted, self.fail = set(drafted), fail

    def run(self, now):
        if self.fail:
            raise RuntimeError("boom")
        return self.drafted


def test_alerts_say_which_leads_have_a_draft():
    pipeline = LeadPipeline(MemoryStore(), None, CONFIG, None, FakeResearch({"lead-1"}))
    pipeline.new_leads = [{"id": "lead-1"}, {"id": "lead-2"}]
    pipeline.after_writes(NOW)
    assert [lead["has_draft"] for lead in pipeline.new_leads] == [True, False]
    lead = {**LEAD, "score": 80, "has_draft": True}
    assert alert_text(lead).endswith("\nDraft ready on the Projects page.")
    assert "Draft ready" not in alert_text({**lead, "has_draft": False})


def test_a_research_failure_never_stops_the_alerts(caplog):
    pipeline = LeadPipeline(MemoryStore(), None, CONFIG, None, FakeResearch(fail=True))
    pipeline.new_leads = [{"id": "lead-1"}]
    with caplog.at_level(logging.WARNING):
        assert pipeline.after_writes(NOW) == {}
    assert pipeline.new_leads[0]["has_draft"] is False and "lead research failed" in caplog.text


# ---- the new lead fields ----

POST = ("We run Lotus Yoga Studio in a small town and need online booking. "
        "Our site: https://lotusyoga.example.com. Apply at https://www.upwork.com/jobs/example")


def test_the_business_name_must_be_in_the_post():
    assert name_in_text("lotus yoga studio", POST) == "lotus yoga studio"
    assert name_in_text("Sunrise Bakery", POST) is None
    assert name_in_text("info@lotusyoga.example.com", POST) is None
    assert name_in_text("L", POST) is None


def test_the_business_site_must_be_in_the_post_and_not_a_platform():
    hosts = CONFIG.not_business_hosts
    assert "upwork.com" in hosts and "forms.gle" in hosts
    assert business_url_in_text("https://lotusyoga.example.com", POST, hosts) == "https://lotusyoga.example.com"
    assert business_url_in_text("https://www.upwork.com/jobs/example", POST, hosts) is None
    assert business_url_in_text("https://other.example.com", POST, hosts) is None


def test_a_reply_instruction_is_kept_short_and_without_contacts():
    assert clean_instruction("Start your reply with the word pineapple") == "Start your reply with the word pineapple"
    assert clean_instruction("Email your answer to jobs@example.com") is None
    assert clean_instruction("Send it via https://forms.example.com") is None
    assert len(clean_instruction(" ".join(["word"] * 40)).split()) == 25


def test_the_verdict_and_the_saved_row_carry_the_new_fields():
    answer = {"is_client": True, "staff_role": False, "work_kind": "website", "summary": "Online booking for a studio.",
              "route_asked": "none", "business_name": "Lotus Yoga Studio", "business_url": "https://lotusyoga.example.com",
              "reply_instruction": "Mention your favourite pose"}
    v = to_lead_verdict(answer, POST, "gemini:test", CONFIG.work_kinds, CONFIG.not_business_hosts)
    assert (v.business_name, v.business_url, v.reply_instruction) == (
        "Lotus Yoga Studio", "https://lotusyoga.example.com", "Mention your favourite pose")
    job = RawJob(source="market_a", source_id="9", url="https://market.example.com/p/9", title="Booking site",
                 company=None, location=None, description=POST, posted_at=NOW - timedelta(minutes=10),
                 extra={"place": "Example Market", "quote_expected": True})
    title = lead_title(job)
    cand = LeadCandidate(job.source, job, title, lead_fingerprint(title, job.description))
    cand.verdict = v
    _reason, row = assess(cand, NOW, CONFIG)
    assert row["business_name"] == "Lotus Yoga Studio" and row["quote_expected"] is True
    assert row["reply_instruction"] == "Mention your favourite pose"
    job.extra["quote_expected"] = "yes"                     # only a real True counts
    assert assess(cand, NOW, CONFIG)[1]["quote_expected"] is False


# ---- M17: outside-contact drafts (the Upwork lane) ----

OUTSIDE = {**GOOD, "seen_line": "I saw your post about online booking for your studio.",
           "subject": "Online booking for your studio"}


def test_an_outside_contact_draft_says_it_saw_the_post_and_has_a_subject():
    draft = check(OUTSIDE, route="outside_contact", route_detail="info@studio.example.com")
    assert draft["seen_line"] == OUTSIDE["seen_line"] and draft["subject"] == OUTSIDE["subject"]
    assert draft["no_link"] is False
    message = draft_message(draft, 1)
    assert message.startswith(OUTSIDE["seen_line"] + " " + GOOD["first_lines"][1])
    assert "https://portfolio.example.com/studio-booking" in message
    assert "subject" not in check()           # other routes have no subject or seen line


@pytest.mark.parametrize("changes, reason", [
    ({"seen_line": None}, "seen_line_missing"),
    ({"seen_line": "Booking is the hard part of a studio site."}, "seen_line_unclear"),
    ({"seen_line": "I saw your post about booking for 40 rooms."}, "seen_line_number"),
    ({"seen_line": "I saw your post about a React booking app."}, "seen_line_tool"),
    ({"subject": None}, "subject_missing"),
    ({"subject": "Re: your booking page"}, "subject_fake_reply"),
    ({"subject": "Booking for 12 studios"}, "subject_number"),
    ({"subject": "Your booking page, built in a way that will make every member of the studio happy"}, "subject_long"),
])
def test_outside_contact_checks(changes, reason):
    with pytest.raises(DraftRejected) as caught:
        check({**OUTSIDE, **changes}, route="outside_contact")
    assert str(caught.value) == reason


def test_a_bid_only_draft_carries_no_link():
    draft = check(route="bid_only")
    assert draft["no_link"] is True and "portfolio.example.com" not in draft_message(draft)
