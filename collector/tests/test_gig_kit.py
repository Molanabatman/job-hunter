"""The gig kit (M15): checks on every answer, the choice of gigs, and the written kit.
All projects are made up (portfolio.example.com)."""

from __future__ import annotations

import copy
import importlib.util
import json
from datetime import datetime, timezone
from pathlib import Path

import pytest
import yaml

from collector.gig_kit import (
    Facts, KitRejected, _text, check_gig, check_profile, pick_kinds, render, write_gig, write_profile,
)
from collector.projects import OwnerProject

NOW = datetime(2026, 12, 20, 10, 0, tzinfo=timezone.utc)
ROOT = Path(__file__).resolve().parents[2]

SHOP = OwnerProject(
    id="studio-booking", title="Booking website for a small fitness studio",
    link="https://portfolio.example.com/studio-booking", kinds=("website", "fullstack"),
    stack=("Next.js", "Stripe", "PostgreSQL"),
    built="Class timetable, online booking and card payments, with reminder emails and an admin page.",
    price_min_usd=500, price_max_usd=1200, delivery_min_days=7, delivery_max_days=14,
)
FLOW = OwnerProject(
    id="order-sync", title="n8n flow that copies shop orders into a spreadsheet",
    link="https://portfolio.example.com/order-sync", kinds=("automation",),
    stack=("n8n", "Google Sheets", "Shopify"),
    built="New orders land in a shared sheet within a minute, and a daily summary email goes to the team.",
    price_min_usd=150, price_max_usd=400, delivery_min_days=2, delivery_max_days=5,
)
FACTS = Facts([SHOP])

DESCRIPTION = (
    "You get a booking website that lets your clients see the timetable, book a class and pay by card "
    "in one place. I build it with Next.js, Stripe and PostgreSQL, so payments and bookings stay in step.\n\n"
    "We start with a short call about your classes, rooms and prices. I then build the timetable, the "
    "booking flow and an admin page where you change classes without help. You test each part before "
    "it goes live.\n\n"
    "Before this I built a booking website for a small fitness studio with a class timetable, online "
    "booking, card payments, reminder emails and an admin page for the owner."
)
GIG = {
    "title": "I will build a booking website with online payments for your studio",
    "catalog_title": "You will get a booking website with card payments",
    "keywords": ["booking website", "class booking", "stripe payments", "nextjs website", "studio website"],
    "description": DESCRIPTION,
    "packages": [
        {"name": "Basic", "summary": "Timetable and booking for one class type", "price_usd": 500, "delivery_days": 7, "revisions": 1},
        {"name": "Standard", "summary": "Booking with Stripe card payments", "price_usd": 800, "delivery_days": 10, "revisions": 2},
        {"name": "Premium", "summary": "Payments, reminder emails and an admin page", "price_usd": 1200, "delivery_days": 14, "revisions": 3},
    ],
    "faq": [
        {"q": "Can I change the timetable myself?", "a": "Yes. The admin page lets you add, move and cancel classes."},
        {"q": "Which payment provider do you use?", "a": "Stripe, so clients pay by card when they book."},
        {"q": "How long does the Premium package take?", "a": "Up to 14 days, with time for 3 rounds of changes."},
    ],
}
PROFILE = {
    "upwork_title": "Booking websites and order automation with n8n",
    "upwork_overview": (
        "I build booking websites and small automations that save owners time.\n\n"
        "For a small fitness studio I built a booking website with a class timetable, online booking, card "
        "payments through Stripe, reminder emails and an admin page. It runs on Next.js and PostgreSQL.\n\n"
        "For a shop I built an n8n flow that copies new orders into a shared sheet within a minute and sends "
        "the team a daily summary email.\n\n"
        "A project starts with a short call about what you need. I share progress as I go, you test each part, "
        "and nothing goes live until you are happy with it. Tell me what slows your business down and I will "
        "suggest the smallest useful first step."
    ),
    "linkedin_services": ["Web Development", "Booking Websites", "Workflow Automation"],
    "linkedin_description": "Booking websites with card payments, and n8n flows that move shop orders into a sheet.",
}


def gig(**changes):
    answer = copy.deepcopy(GIG)
    answer.update(changes)
    return answer


def test_a_good_gig_passes():
    g = check_gig(gig(), "website", FACTS)
    assert [p["price_usd"] for p in g["packages"]] == [500, 800, 1200]
    assert g["portfolio"] == [{"title": SHOP.title, "link": SHOP.link}]
    assert g["description"].count("\n\n") == 2


def package(n, **changes):
    packages = copy.deepcopy(GIG["packages"])
    packages[n].update(changes)
    return packages


@pytest.mark.parametrize("changes, reason", [
    ({"title": "Build a booking website with online payments"}, "title_form"),
    ({"catalog_title": "A booking website with card payments"}, "catalog_title_form"),
    ({"packages": package(2, price_usd=2000)}, "price_outside_range"),
    ({"packages": package(0, delivery_days=3)}, "delivery_outside_range"),
    ({"packages": package(1, price_usd=500)}, "prices_not_rising"),
    ({"packages": package(0, revisions=9)}, "revisions_outside_range"),
    ({"packages": package(0, price_usd="500")}, "price_not_number"),
    ({"packages": GIG["packages"][:2]}, "packages_missing"),
    ({"keywords": ["booking"]}, "keywords_missing"),
    ({"description": DESCRIPTION + " I have 5 years of experience."}, "description_banned"),
    ({"description": DESCRIPTION + " See shop.example.com for more."}, "description_contact"),
    ({"description": DESCRIPTION + " Write to me at someone@example.com."}, "description_contact"),
    ({"description": DESCRIPTION + " I also build with Laravel."}, "description_tool"),
    ({"description": DESCRIPTION + " Over 40 studios use my sites."}, "description_number"),
    ({"description": "Too short to be a real description."}, "description_length"),
    ({"faq": GIG["faq"][:2]}, "faq_missing"),
    ({"faq": GIG["faq"][:2] + [{"q": "Are you top-rated?", "a": "Yes, top-rated on many sites."}]}, "faq_q_banned"),
])
def test_a_gig_that_fails_a_check_is_refused(changes, reason):
    with pytest.raises(KitRejected) as err:
        check_gig(gig(**changes), "website", FACTS)
    assert str(err.value) == reason


def test_tool_names_with_digits_are_not_numbers():
    facts = Facts([FLOW])
    assert _text("An n8n flow for orders, ready in 2 days", "x", facts, max_words=20)
    with pytest.raises(KitRejected, match="x_number"):
        _text("An n8n flow for 8 shops", "x", facts, max_words=20)


def test_tool_names_that_look_like_addresses_are_not_links():
    facts = Facts([OwnerProject(**{**FLOW.__dict__, "stack": ("Make.com", ".NET")})])
    assert _text("Flows in Make.com and pages in asp.net", "x", facts, max_words=20)
    with pytest.raises(KitRejected, match="x_contact"):
        _text("Flows in Make.com, see flows.example.com", "x", facts, max_words=20)


def test_a_good_profile_passes_and_a_bad_one_is_refused():
    facts = Facts([SHOP, FLOW])
    assert check_profile(copy.deepcopy(PROFILE), facts)["linkedin_services"] == PROFILE["linkedin_services"]
    with pytest.raises(KitRejected, match="upwork_title_length"):
        check_profile({**PROFILE, "upwork_title": "x" * 71}, facts)
    with pytest.raises(KitRejected, match="linkedin_description_tool"):
        check_profile({**PROFILE, "linkedin_description": "Booking websites built with React and Django."}, facts)
    with pytest.raises(KitRejected, match="upwork_overview_banned"):
        check_profile({**PROFILE, "upwork_overview": PROFILE["upwork_overview"] + " I guarantee results."}, facts)


def test_gig_kinds_follow_the_leads_then_the_projects_file():
    projects = [SHOP, FLOW]
    assert pick_kinds(projects) == ["automation", "fullstack", "website"]               # one project each: by name
    assert pick_kinds(projects, {"automation": 30, "website": 5, "seo": 99}) == ["automation", "website", "fullstack"]
    assert pick_kinds(projects, wanted=["seo", "fullstack"]) == ["fullstack"]          # no SEO project: no SEO gig
    many = [OwnerProject(**{**SHOP.__dict__, "id": k, "kinds": (k,)})
            for k in ("website", "frontend", "backend", "mobile_app", "seo", "other")]
    assert len(pick_kinds(many)) == 4 and "other" not in pick_kinds(many)


class FakeChain:
    """Answers each call with the next item: a dict, or "garble" for broken JSON."""

    def __init__(self, answers):
        self.answers = list(answers)
        self.users: list[dict] = []
        self.bad = 0

    def available(self, tried):
        return bool(self.answers) and len(tried) < 2

    def complete(self, system, user, exclude=frozenset()):
        self.users.append(json.loads(user))
        answer = self.answers.pop(0)
        provider = type("P", (), {"name": f"p{len(exclude)}", "label": "fake:test"})()
        return ("not json" if answer == "garble" else json.dumps(answer)), provider

    def report_bad_answer(self, provider):
        self.bad += 1


def test_write_gig_sends_only_the_kinds_projects_and_their_ranges():
    chain = FakeChain([gig()])
    result, reasons = write_gig(chain, "website", [SHOP, FLOW])
    assert result is not None and reasons == []
    sent = chain.users[0]
    assert [p["title"] for p in sent["projects"]] == [SHOP.title]
    assert sent["price_usd"] == [500, 1200] and sent["delivery_days"] == [7, 14]
    assert "link" not in sent["projects"][0]                    # links are added from the file, not by the model


def test_a_refused_answer_goes_to_the_next_provider():
    chain = FakeChain(["garble", gig()])
    result, reasons = write_gig(chain, "website", [SHOP])
    assert result is not None and reasons == ["not_json"] and chain.bad == 1
    chain = FakeChain([gig(title="Bad"), gig(title="Also bad")])
    assert write_gig(chain, "website", [SHOP]) == (None, ["title_form", "title_form"])


def test_the_kit_renders_every_part_and_says_what_failed():
    g = check_gig(gig(), "website", FACTS)
    profile = (check_profile(copy.deepcopy(PROFILE), Facts([SHOP, FLOW])), [])
    text = render([("website", g, []), ("automation", None, ["description_tool"])], profile, "chosen by you", NOW)
    assert "## Gig 1: Website" in text and "| Premium | Payments, reminder emails and an admin page | $1200 | 14 days | 3 |" in text
    assert "## Gig 2: Automation" in text and "reasons: description_tool" in text
    assert "## Upwork profile" in text and "## LinkedIn Service Page" in text
    assert "- Booking website for a small fitness studio: https://portfolio.example.com/studio-booking" in text
    assert "Read every line before you post it." in text


# ---- the script ----

@pytest.fixture
def script(monkeypatch):
    spec = importlib.util.spec_from_file_location("gig_kit_script", ROOT / "scripts" / "gig_kit.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "load_dotenv", lambda *a, **k: None)
    return module


def projects_file(tmp_path, approved):
    rows = [{"id": p.id, "title": p.title, "link": p.link, "kinds": list(p.kinds), "stack": list(p.stack),
             "built": p.built, "price_usd": [p.price_min_usd, p.price_max_usd],
             "delivery_days": [p.delivery_min_days, p.delivery_max_days]} for p in (SHOP, FLOW)]
    path = tmp_path / "projects.yaml"
    path.write_text(yaml.safe_dump({"approved": approved, "projects": rows}), encoding="utf-8")
    return path


def test_the_script_refuses_an_unapproved_file(script, tmp_path, capsys):
    out = tmp_path / "kit.md"
    assert script.main(["--file", str(projects_file(tmp_path, False)), "--out", str(out)]) == 1
    assert not out.exists() and "approved: true" in capsys.readouterr().out


def test_the_script_never_writes_the_kit_into_the_public_repo(script, tmp_path, capsys):
    assert script.main(["--file", str(projects_file(tmp_path, True)), "--out", str(ROOT / "gig_kit.md")]) == 1
    assert not (ROOT / "gig_kit.md").exists() and "private/" in capsys.readouterr().out


def test_the_script_writes_the_kit_and_prints_counts_only(script, tmp_path, capsys, monkeypatch):
    import collector.pipeline.llm as llm

    chain = FakeChain([gig(), gig(), PROFILE])
    chain.close = lambda: None
    monkeypatch.setattr(llm, "ModelChain", lambda *a, **k: chain)
    monkeypatch.setattr(llm.LLMConfig, "load", classmethod(lambda cls: None))
    out = tmp_path / "kit.md"
    assert script.main(["--file", str(projects_file(tmp_path, True)), "--out", str(out), "--kinds", "website,fullstack"]) == 0
    printed = capsys.readouterr().out
    assert "gig website: ok" in printed and "profile: ok" in printed and "(2 of 2 gigs)" in printed
    assert "booking" not in printed.lower() and "example.com" not in printed
    assert "## Gig 2: Full stack web app" in out.read_text(encoding="utf-8")
