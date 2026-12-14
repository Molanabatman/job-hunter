"""Jobicy adapter: parsing and the single request (fixtures are made up, in the live API's shape)."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from collector.sources.jobicy import API, PARAMS, Jobicy, geo_text, parse_jobs

FIXTURES = Path(__file__).parent / "fixtures"


def load(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


class FakeCtx:
    """Stands in for FetchContext: returns one payload and records the request."""

    def __init__(self, payload):
        self.payload = payload
        self.since = datetime(2026, 12, 12, tzinfo=timezone.utc)
        self.calls = []

    def get_json(self, url, **kwargs):
        self.calls.append((url, kwargs.get("params")))
        return self.payload


def test_parse_keeps_every_job():
    jobs = parse_jobs(load("jobicy.json"))
    assert [j.source_id for j in jobs] == ["910001", "910002", "910003", "910004"]


def test_parsed_fields():
    job = parse_jobs(load("jobicy.json"))[0]
    assert job.source == "jobicy" and job.seen_key == "jobicy:910001"
    assert job.url == "https://jobicy.com/jobs/910001-staff-python-engineer"
    assert job.apply_url is None                                       # the feed has only the Jobicy page
    assert job.title == "Staff Python Engineer"
    assert job.company == "Copperfield Data"
    assert job.location == "USA"
    assert job.employment_type == "Full-Time"
    assert job.is_remote is True
    assert job.free_text is False and job.details_needed is False
    assert job.posted_at == datetime(2026, 12, 14, 3, 23, 27, tzinfo=timezone.utc)
    assert job.extra == {"level": "Director", "industry": ["Software Engineering"]}


def test_description_is_plain_text():
    job = parse_jobs(load("jobicy.json"))[0]
    assert "Python, Airflow & dbt" in job.description                  # entity decoded
    assert "people@example.com" in job.description                     # mailto kept
    assert "<" not in job.description and "&amp;" not in job.description
    assert not job.description.startswith("\n")                        # leading blank lines trimmed
    assert "\n- Mentor four engineers" in job.description


def test_entities_in_company_and_text():
    job = parse_jobs(load("jobicy.json"))[1]
    assert job.company == "Fable & Finch Labs"                         # &#038; decoded
    assert job.title == "QA Automation Engineer (Test & Release)"
    assert "failures <1% per week" in job.description                  # &lt; decoded


def test_geo_text_goes_into_location():
    jobs = parse_jobs(load("jobicy.json"))
    assert jobs[1].location == "Canada, USA"                           # double space tidied
    assert jobs[2].location == "Anywhere"
    assert geo_text("Argentina,  Canada,  UK") == "Argentina, Canada, UK"
    assert geo_text("") is None and geo_text(None) is None
    assert geo_text(["Spain", " Poland "]) == "Spain, Poland"


def test_multiple_job_types_are_joined():
    assert parse_jobs(load("jobicy.json"))[1].employment_type == "Contract, Part-Time"


def test_missing_fields_are_tolerated():
    job = parse_jobs(load("jobicy.json"))[3]
    assert job.location is None                                        # no jobGeo key
    assert job.posted_at is None                                       # empty pubDate
    assert job.description == "Write firmware for low-power sensors."  # excerpt when no description
    assert job.is_remote is True


def test_url_is_built_from_the_slug_when_missing():
    payload = {"jobs": [{"id": 5, "jobSlug": "5-some-job", "jobTitle": "x"}]}
    assert parse_jobs(payload)[0].url == "https://jobicy.com/jobs/5-some-job"


def test_junk_payloads():
    assert parse_jobs(None) == [] and parse_jobs({}) == []
    assert parse_jobs({"jobs": ["x", {"jobTitle": "no id"}, {"id": 1}]}) == []


def test_class_attributes():
    assert Jobicy.id == "jobicy"
    assert Jobicy.default_interval_minutes == 60
    assert Jobicy.gives_post_time is True


def test_fetch_makes_one_request_with_the_tech_filter():
    ctx = FakeCtx(load("jobicy.json"))
    jobs = Jobicy().fetch(ctx)
    assert len(jobs) == 4
    assert ctx.calls == [(API, PARAMS)]
    assert PARAMS["industry"] == "engineering" and 1 <= PARAMS["count"] <= 100
