"""Remote OK adapter: parsing only (the fixture is made up, in the live API's shape)."""

from __future__ import annotations

import pytest

import json
from datetime import datetime, timezone
from pathlib import Path

from collector.sources.registry import all_sources
from collector.sources.remoteok import RemoteOK, parse_jobs

FIXTURES = Path(__file__).parent / "fixtures"


def load(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def jobs():
    return parse_jobs(load("remoteok.json"))


def test_legal_notice_is_skipped():
    payload = load("remoteok.json")
    assert "legal" in payload[0]
    parsed = parse_jobs(payload)
    assert len(parsed) == 4
    assert [j.source_id for j in parsed] == ["9100001", "9100002", "9100003", "9100004"]


def test_parsed_fields():
    job = jobs()[0]
    assert job.source == "remoteok" and job.seen_key == "remoteok:9100001"
    assert job.url == "https://remoteOK.com/remote-jobs/remote-senior-backend-engineer-brightfern-systems-9100001"
    assert job.title == "Senior Backend Engineer (Python & Go)"
    assert job.company == "Brightfern Systems"
    assert job.location == "US Only"
    assert job.posted_at == datetime(2026, 12, 13, 1, 40, 16, tzinfo=timezone.utc)
    assert job.is_remote is True
    assert job.employment_type is None
    assert job.free_text is False and job.details_needed is False
    assert job.extra["tags"][0] == "programming"


def test_description_is_plain_text_with_entities_decoded():
    text = jobs()[0].description
    assert "<" not in text  # no tags left
    assert "&amp;" not in text and "&gt;" not in text and "&nbsp;" not in text
    assert "handle > 10k requests per second & keep them boring." in text
    assert "- Postgres & Redis" in text
    assert "careers@example.com" in text
    assert "timezone between UTC-3" in text


def test_apply_url_is_only_kept_when_it_is_not_remote_ok_itself():
    parsed = jobs()
    assert parsed[0].apply_url is None  # the feed's apply_url is Remote OK's own page
    assert parsed[2].apply_url == "https://tidepool.example.com/jobs/data-engineer"


def test_location_keeps_region_limits_and_empty_becomes_none():
    assert [j.location for j in jobs()] == ["US Only", None, "Europe", "New York, NY or Remote"]


def test_missing_post_time_is_none():
    last = jobs()[3]
    assert last.posted_at is None
    assert last.description == ""
    assert last.extra["tags"] == []


def test_date_is_used_when_epoch_is_missing():
    item = dict(load("remoteok.json")[1])
    del item["epoch"]
    assert parse_jobs([item])[0].posted_at == datetime(2026, 12, 13, 1, 40, 16, tzinfo=timezone.utc)


def test_absurd_epoch_does_not_break_the_run():
    item = dict(load("remoteok.json")[1])
    item["epoch"] = 10**30
    assert parse_jobs([item])[0].posted_at is None


def test_non_jobs_are_ignored_and_a_bad_payload_raises():
    with pytest.raises(ValueError):
        parse_jobs({"error": "nope"})  # must show as a failed run, not "0 jobs"
    assert parse_jobs([]) == []
    assert parse_jobs([None, "x", {"id": "1"}, {"position": "No id"}, {"id": "2", "position": "No link"}]) == []


def test_url_falls_back_to_the_slug():
    item = {"id": "5", "slug": "remote-dev-example-5", "position": "Dev"}
    assert parse_jobs([item])[0].url == "https://remoteok.com/remote-jobs/remote-dev-example-5"


def test_source_settings_and_registration():
    assert RemoteOK.id == "remoteok"
    assert RemoteOK.default_interval_minutes == 30
    assert RemoteOK.gives_post_time is True
    assert isinstance(all_sources()["remoteok"], RemoteOK)
