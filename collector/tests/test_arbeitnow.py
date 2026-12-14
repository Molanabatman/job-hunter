"""Arbeitnow adapter: parsing and paging (fixtures are made up, in the live API's shape)."""

from __future__ import annotations

import copy
import json
from datetime import datetime, timezone
from pathlib import Path

from collector.sources.arbeitnow import (
    API,
    MAX_PAGES,
    Arbeitnow,
    description_text,
    has_next_page,
    parse_jobs,
)

FIXTURES = Path(__file__).parent / "fixtures"


def load(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


class FakeCtx:
    """Stands in for FetchContext: hands out the given pages in order."""

    def __init__(self, pages, since):
        self.pages = list(pages)
        self.since = since
        self.calls = []

    def get_json(self, url, **kwargs):
        self.calls.append((url, kwargs.get("params")))
        return self.pages[len(self.calls) - 1]  # IndexError here means too many requests


def last_page():
    """A final page: one new job and no next link."""
    payload = load("arbeitnow.json")
    payload["data"] = payload["data"][:1]
    payload["data"][0]["slug"] += "-p2"
    payload["links"]["next"] = None
    return payload


def test_parse_keeps_every_job_remote_or_not():
    jobs = parse_jobs(load("arbeitnow.json"))
    assert [j.source_id for j in jobs] == [
        "senior-java-entwickler-hamburg-481516",
        "staff-platform-engineer-lumenpath-162342",
        "datenanalyst-reporting-bi-muenchen-907253",
        "site-reliability-engineer-ravenscar-735190",
    ]


def test_parsed_fields():
    job = parse_jobs(load("arbeitnow.json"))[0]
    assert job.source == "arbeitnow" and job.seen_key == "arbeitnow:senior-java-entwickler-hamburg-481516"
    assert job.url == "https://www.arbeitnow.com/jobs/companies/elbtal-software-gmbh/senior-java-entwickler-hamburg-481516"
    assert job.apply_url is None
    assert job.title == "Senior Java-Entwickler (m/w/d)"
    assert job.company == "Elbtal Software GmbH"
    assert job.location == "Hamburg"
    assert job.employment_type == "Unbefristeter arbeitsvertrag, berufserfahren"
    assert job.posted_at == datetime(2026, 12, 14, 7, 30, 41, tzinfo=timezone.utc)
    assert job.free_text is False and job.details_needed is False
    assert job.extra == {"tags": ["Software Development"]}


def test_remote_flag_becomes_is_remote():
    jobs = parse_jobs(load("arbeitnow.json"))
    assert [j.is_remote for j in jobs] == [None, True, None, True]  # False is not trusted


def test_missing_remote_flag_is_unknown():
    payload = load("arbeitnow.json")
    del payload["data"][0]["remote"]
    assert parse_jobs(payload)[0].is_remote is None


def test_location_text_is_kept_as_stated():
    jobs = parse_jobs(load("arbeitnow.json"))
    assert [j.location for j in jobs] == ["Hamburg", "Remote job", None, "Home Office (United Kingdom)"]


def test_empty_job_types_give_no_employment_type():
    jobs = parse_jobs(load("arbeitnow.json"))
    assert jobs[2].employment_type is None
    assert jobs[1].employment_type == "Experienced, fulltime permanent"


def test_plain_html_description():
    job = parse_jobs(load("arbeitnow.json"))[0]
    assert "Entwicklung mit Java & Spring Boot" in job.description
    assert "karriere@example.com" in job.description
    assert "<" not in job.description and "&amp;" not in job.description


def test_escaped_html_description_is_unwrapped():
    job = parse_jobs(load("arbeitnow.json"))[1]
    assert "About Lumenpath:" in job.description
    assert "Terraform & Kubernetes" in job.description
    assert "We are hiring across Europe." in job.description         # &nbsp; became a space
    assert "<" not in job.description and "&lt;" not in job.description
    assert "&nbsp;" not in job.description and "&amp;" not in job.description
    assert "\n- On-call rotation" in job.description                  # list items survived


def test_literal_less_than_in_normal_html_is_not_unwrapped():
    text = description_text("<p>Compare a &lt;&gt; b and x &lt; y</p>")
    assert text == "Compare a <> b and x < y"


def test_title_with_dash_and_ampersand():
    assert parse_jobs(load("arbeitnow.json"))[2].title == "Data Analyst (m/w/d) – Reporting & BI"


def test_junk_payloads():
    assert parse_jobs(None) == [] and parse_jobs({}) == [] and parse_jobs({"data": ["x", {}]}) == []


def test_has_next_page():
    assert has_next_page(load("arbeitnow.json")) is True
    assert has_next_page(last_page()) is False
    assert has_next_page({}) is False


def test_class_attributes():
    assert Arbeitnow.id == "arbeitnow"
    assert Arbeitnow.default_interval_minutes == 60
    assert Arbeitnow.gives_post_time is True


def test_fetch_makes_one_request_when_the_page_reaches_past_since():
    # The fixture's oldest job is four days older than its newest; since is one day back.
    ctx = FakeCtx([load("arbeitnow.json")], since=datetime(2026, 12, 13, 7, 0, tzinfo=timezone.utc))
    jobs = Arbeitnow().fetch(ctx)
    assert len(jobs) == 4
    assert ctx.calls == [(API, None)]


def test_fetch_judges_the_page_by_its_oldest_job_not_its_last():
    payload = load("arbeitnow.json")
    payload["data"].reverse()                                         # oldest first this time
    ctx = FakeCtx([payload], since=datetime(2026, 12, 13, 7, 0, tzinfo=timezone.utc))
    assert len(Arbeitnow().fetch(ctx)) == 4
    assert len(ctx.calls) == 1


def test_fetch_reads_next_page_while_jobs_are_new():
    ctx = FakeCtx([load("arbeitnow.json"), last_page()], since=datetime(2026, 12, 1, tzinfo=timezone.utc))
    jobs = Arbeitnow().fetch(ctx)
    assert len(jobs) == 5
    assert ctx.calls[1] == (API, {"page": 2})                         # then no next link: done
    assert len(ctx.calls) == 2


def test_fetch_never_exceeds_the_page_cap():
    pages = []
    for n in range(MAX_PAGES + 3):
        payload = copy.deepcopy(load("arbeitnow.json"))
        payload["data"] = payload["data"][:1]
        payload["data"][0]["slug"] += f"-{n}"
        pages.append(payload)                                         # every page links to a next one
    ctx = FakeCtx(pages, since=datetime(2026, 12, 1, tzinfo=timezone.utc))
    jobs = Arbeitnow().fetch(ctx)
    assert len(ctx.calls) == MAX_PAGES == 5
    assert len(jobs) == 5
