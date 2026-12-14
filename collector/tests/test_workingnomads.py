"""Working Nomads adapter: parsing and fetch wiring (the fixture is made up, in the live endpoint's shape)."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from collector.sources.workingnomads import URL, WorkingNomads, parse_jobs

FIXTURES = Path(__file__).parent / "fixtures"


def load():
    return json.loads((FIXTURES / "workingnomads.json").read_text(encoding="utf-8"))


def test_parse_returns_every_item():
    jobs = parse_jobs(load())
    assert [j.source_id for j in jobs] == ["9000101", "9000102", "9000103", "9000104"]


def test_parsed_fields():
    job = parse_jobs(load())[0]
    assert job.source == "workingnomads" and job.seen_key == "workingnomads:9000101"
    assert job.url == "https://www.workingnomads.com/job/go/9000101/"
    assert job.apply_url is None
    assert job.title == "Senior Backend Developer (Python)"
    assert job.company == "Tidewater Systems"
    assert job.location == "Time zone: CET (+/- 3 hours)"
    assert job.is_remote is True
    assert job.employment_type is None
    assert job.free_text is False and job.details_needed is False
    assert job.extra == {"category": "Development", "tags": ["python", "django", "sql", "docker", "aws"]}


def test_time_is_converted_to_utc():
    job = parse_jobs(load())[0]
    assert job.posted_at == datetime(2026, 12, 13, 14, 41, 7, tzinfo=timezone.utc)  # 09:41 at -05:00


def test_description_is_plain_text():
    desc = parse_jobs(load())[0].description
    assert "senior backend developer to join a fully remote team." in desc
    assert "- Build and run Django services on AWS" in desc
    assert "<" not in desc


def test_entities_links_and_mailto_in_description():
    job = parse_jobs(load())[1]
    assert job.title == "Platform Engineer (Cloud & Security)"
    assert job.location == "USA only"
    assert "Hollowpine Labs & partners need a platform engineer for 12 months." in job.description
    assert "jobs@example.com" in job.description
    assert "£60–£75 per hour." in job.description
    assert "&amp;" not in job.description and "&nbsp;" not in job.description


def test_missing_values_become_none():
    job = parse_jobs(load())[3]
    assert job.company is None and job.location is None   # empty strings
    assert job.posted_at is None                          # null pub_date
    assert job.title == "Frontend Developer"
    assert job.extra == {"category": "Development"}       # no tags


def test_item_without_url_or_title_is_skipped():
    payload = load() + [{"title": "No link", "pub_date": None}, {"url": "https://www.workingnomads.com/job/go/1/"}, "junk"]
    assert len(parse_jobs(payload)) == 4


def test_unknown_url_shape_falls_back_to_the_url_as_id():
    job = parse_jobs([{"url": "https://www.workingnomads.com/jobs/some-slug", "title": "Dev"}])[0]
    assert job.source_id == "https://www.workingnomads.com/jobs/some-slug"


def test_unexpected_payload_shape_is_an_error():
    with pytest.raises(ValueError):
        parse_jobs({"detail": "Not found"})


class FakeContext:
    def __init__(self, payload) -> None:
        self.payload = payload
        self.calls: list[str] = []

    def get_json(self, url: str, **kwargs):
        self.calls.append(url)
        return self.payload


def test_fetch_makes_one_request():
    ctx = FakeContext(load())
    jobs = WorkingNomads().fetch(ctx)
    assert ctx.calls == [URL]
    assert len(jobs) == 4


def test_source_settings():
    source = WorkingNomads()
    assert source.id == "workingnomads"
    assert source.default_interval_minutes == 60
    assert source.gives_post_time is True
