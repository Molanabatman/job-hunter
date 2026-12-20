"""Freelancer.com leads (M16): the hard filter, the saved text and the source. Projects are made
up in the shape of the live API answer of 20 Dec 2026."""

from __future__ import annotations

import copy
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from collector.sources.base import FetchContext
from collector.sources.freelancer import API, Freelancer, budget_line, load_config, parse_projects
from collector.sources.registry import all_sources

NOW = datetime(2026, 12, 20, 10, 0, tzinfo=timezone.utc)
CONFIG = load_config()

SOFT = {"name": "Websites, IT & Software"}
DESIGN = {"name": "Design, Media & Architecture"}


def project(pid=101, minutes_ago=10, **changes):
    p = {
        "id": pid, "title": "Booking website for a small studio", "seo_url": f"php/Booking-website-{pid}",
        "description": "We need a booking website with card payments for our studio. Made-up text.",
        "preview_description": "We need a booking website", "type": "fixed",
        "budget": {"minimum": 250.0, "maximum": 750.0},
        "currency": {"code": "USD", "sign": "$", "exchange_rate": 1.0},
        "bid_stats": {"bid_count": 4, "bid_avg": 400.0},
        "jobs": [{"name": "PHP", "category": SOFT}, {"name": "Website Design", "category": SOFT},
                 {"name": "Graphic Design", "category": DESIGN}],
        "language": "en", "local": False, "status": "active", "frontend_project_status": "open",
        "deleted": False, "hireme": False, "upgrades": {"featured": False, "nonpublic": False, "pf_only": False},
        "time_submitted": int((NOW - timedelta(minutes=minutes_ago)).timestamp()),
        "owner_id": None, "owner_info": None,
    }
    p.update(changes)
    return p


def answer(*projects):
    return {"status": "success", "result": {"projects": list(projects), "users": {}, "total_count": len(projects)}}


def parse(*projects):
    return parse_projects(answer(*projects), CONFIG, NOW)


def test_a_good_project_becomes_a_lead():
    (job,), dropped = parse(project())
    assert dropped == {}
    assert job.source == "freelancer" and job.source_id == "101"
    assert job.url == "https://www.freelancer.com/projects/php/Booking-website-101"
    assert job.description.startswith("Budget: $250 - $750 USD, fixed price\nSkills: PHP, Website Design, Graphic Design\n\n")
    assert job.extra == {"place": "Freelancer.com", "route_forced": "free_bid", "quote_expected": True, "replies": 4}
    assert job.posted_at == NOW - timedelta(minutes=10)


@pytest.mark.parametrize("changes, reason", [
    ({"minutes_ago": 31}, "old"),
    ({"bid_stats": {"bid_count": 21}}, "bids"),
    ({"currency": {"code": "INR", "sign": "₹", "exchange_rate": 0.012}, "budget": {"minimum": 1500.0, "maximum": 12500.0}}, "currency"),
    ({"budget": {"minimum": 30.0, "maximum": 249.0}}, "budget"),
    ({"type": "hourly", "budget": {"minimum": 8.0, "maximum": 15.0}}, "budget"),
    ({"language": "id"}, "language"),
    ({"local": True}, "closed"),
    ({"upgrades": {"pf_only": True}}, "closed"),
    ({"hireme": True}, "closed"),
    ({"frontend_project_status": "frozen"}, "closed"),
    ({"jobs": [{"name": "Logo Design", "category": DESIGN}, {"name": "Adobe Illustrator", "category": SOFT},
               {"name": "Digital Marketing", "category": SOFT}]}, "not_software"),
    ({"jobs": [{"name": "SEO", "category": SOFT}, {"name": "YouTube", "category": SOFT},
               {"name": "Video Editing", "category": DESIGN}, {"name": "Voice Over", "category": DESIGN}]}, "not_software"),
])
def test_the_hard_filter(changes, reason):
    minutes = changes.pop("minutes_ago", 10)
    jobs, dropped = parse(project(minutes_ago=minutes, **changes))
    assert jobs == [] and dropped == {reason: 1}


def test_euro_budgets_use_the_api_rate_and_hourly_has_its_own_floor():
    euro = project(currency={"code": "EUR", "sign": "€", "exchange_rate": 1.08}, budget={"minimum": 30.0, "maximum": 240.0})
    hourly = project(pid=102, type="hourly", budget={"minimum": 15.0, "maximum": 25.0})
    jobs, dropped = parse(euro, hourly)
    assert [j.source_id for j in jobs] == ["101", "102"] and dropped == {}
    assert jobs[1].description.startswith("Budget: $15 - $25 USD an hour, hourly")


def test_one_software_skill_counts_only_when_it_is_most_of_the_list():
    assert parse(project(jobs=[{"name": "WordPress", "category": SOFT}]))[0]
    assert not parse(project(jobs=[{"name": "WordPress", "category": SOFT}, {"name": "Logo Design", "category": DESIGN},
                                   {"name": "Branding", "category": DESIGN}]))[0]


def test_a_full_time_project_is_marked_as_a_staff_role():
    (job,), _ = parse(project(upgrades={"fulltime": True}))
    assert job.extra["job_type"] == "Full Time"


def test_budget_line():
    assert budget_line(project()) == ("$250 - $750 USD, fixed price", 750.0)
    assert budget_line(project(budget={"minimum": 500.0, "maximum": None})) == ("$500 USD, fixed price", 500.0)
    assert budget_line(project(budget={})) == (None, None)


def test_unreadable_projects_and_answers():
    jobs, dropped = parse({"id": "x"}, project())
    assert len(jobs) == 1 and dropped == {"unreadable": 1}
    with pytest.raises(ValueError):
        parse_projects({"status": "error"}, CONFIG, NOW)
    with pytest.raises(ValueError):
        parse_projects({"status": "success", "result": {}}, CONFIG, NOW)


def test_the_source_makes_one_call_for_the_newest_projects(caplog):
    calls = []

    def api(request: httpx.Request) -> httpx.Response:
        calls.append(request.url)
        return httpx.Response(200, json=answer(project(), project(pid=102, minutes_ago=90)))

    ctx = FetchContext(httpx.Client(transport=httpx.MockTransport(api)), NOW, NOW - timedelta(minutes=20), None, 30)
    with caplog.at_level("INFO"):
        jobs = Freelancer().fetch(ctx)
    assert [j.source_id for j in jobs] == ["101"] and len(calls) == 1
    url = calls[0]
    assert str(url).startswith(API) and url.params["sort_field"] == "time_submitted" and url.params["limit"] == "100"
    assert "freelancer: kept=1 dropped[old=1]" in caplog.text and "Booking" not in caplog.text


def test_the_source_is_registered_as_a_free_lead_source():
    src = all_sources()["freelancer"]
    assert src.kind == "leads" and src.default_enabled is True and src.default_interval_minutes == 5


def test_nothing_about_the_client_is_kept():
    p = project(owner_info={"name": "Made Up Client"}, users={"1": {"username": "madeupclient"}})
    (job,), _ = parse(copy.deepcopy(p))
    text = repr(job)
    assert "Made Up Client" not in text and "madeupclient" not in text
