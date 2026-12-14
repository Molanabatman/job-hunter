"""Remotive adapter: parsing only (the fixture is made up, in the live API's shape)."""

from __future__ import annotations

import pytest

import json
from datetime import datetime, timezone
from pathlib import Path

from collector.sources.registry import all_sources
from collector.sources.remotive import Remotive, parse_jobs

FIXTURES = Path(__file__).parent / "fixtures"


def load(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def jobs():
    return parse_jobs(load("remotive.json"))


def test_all_jobs_are_returned_unfiltered():
    assert [j.source_id for j in jobs()] == ["9900001", "9900002", "9900003", "9900004"]


def test_parsed_fields():
    job = jobs()[0]
    assert job.source == "remotive" and job.seen_key == "remotive:9900001"
    assert job.url == "https://remotive.com/remote-jobs/software-dev/senior-python-engineer-9900001"
    assert job.apply_url is None
    assert job.title == "Senior Python Engineer"
    assert job.company == "Brightfern Systems"  # trailing space removed
    assert job.location == "Worldwide"
    assert job.posted_at == datetime(2026, 12, 11, 20, 18, 13, tzinfo=timezone.utc)
    assert job.is_remote is True
    assert job.employment_type == "full_time"
    assert job.free_text is False and job.details_needed is False
    assert job.extra["category"] == "Software Development"
    assert job.extra["salary"] == "$140k - $170k"
    assert job.extra["tags"][0] == "python"


def test_description_is_plain_text_with_entities_decoded():
    text = jobs()[0].description
    assert "<" not in text
    assert "&amp;" not in text
    assert "routing software for small fleets & depots." in text
    assert "- Postgres & Redis" in text
    assert "careers@example.com" in text


def test_style_blocks_and_nbsp_are_cleaned():
    text = jobs()[2].description
    assert "color" not in text
    assert "robot fleets." in text
    assert "Shifts & weekends may apply." in text


def test_region_limits_are_kept_in_location():
    assert [j.location for j in jobs()] == [
        "Worldwide",
        "Europe, EMEA, Germany, European timezones",
        None,  # the source stated nothing
        "Americas, LATAM, Canada, USA timezones",
    ]


def test_missing_fields_become_none():
    job = jobs()[2]
    assert job.posted_at is None            # null publication_date
    assert job.employment_type is None      # empty job_type
    assert job.location is None
    assert job.extra["tags"] == []


def test_job_types_are_kept_raw():
    assert [j.employment_type for j in jobs()] == ["full_time", "contract", None, "part_time"]


def test_empty_salary_is_none():
    assert jobs()[1].extra["salary"] is None


def test_unreadable_date_is_none():
    item = dict(load("remotive.json")["jobs"][0])
    item["publication_date"] = "yesterday"
    assert parse_jobs({"jobs": [item]})[0].posted_at is None


def test_non_jobs_are_ignored_and_a_bad_payload_raises():
    for bad in ([], {"jobs": None}, {"0-legal-notice": "hi"}):
        with pytest.raises(ValueError):
            parse_jobs(bad)  # must show as a failed run, not "0 jobs"
    assert parse_jobs({"jobs": [None, "x", {"id": 1}, {"title": "No id", "url": "u"}, {"id": 2, "title": "No link"}]}) == []


def test_source_settings_and_registration():
    assert Remotive.id == "remotive"
    assert Remotive.default_interval_minutes == 360
    assert Remotive.gives_post_time is True
    assert isinstance(all_sources()["remotive"], Remotive)
