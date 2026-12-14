"""Hacker News adapter: parsing only (fixtures are made up, in the live API's shape)."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from collector.sources.hn import (
    HackerNews,
    company_from_first_line,
    parse_comments,
    pick_threads,
)

FIXTURES = Path(__file__).parent / "fixtures"


def load(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def test_parse_keeps_top_level_posts_only():
    jobs = parse_comments(load("hn_comments.json"), 9000002)
    assert [j.source_id for j in jobs] == ["9100001", "9100004"]  # reply and deleted post dropped


def test_parsed_fields():
    job = parse_comments(load("hn_comments.json"), 9000002)[0]
    assert job.source == "hn" and job.seen_key == "hn:9100001"
    assert job.url == "https://news.ycombinator.com/item?id=9100001"
    assert job.title is None and job.free_text is True
    assert job.company == "Acme Robotics"
    assert job.posted_at == datetime(2026, 12, 13, 19, 51, 3, tzinfo=timezone.utc)
    assert "REMOTE (Worldwide)" in job.description
    assert "jobs@example.com" in job.description          # entity decoded
    assert "& mention HN" in job.description
    assert "<p>" not in job.description


def test_company_needs_a_pipe_in_the_first_line():
    assert company_from_first_line("We are hiring a backend developer") is None
    assert company_from_first_line("Foo Inc | Dev | Remote\nmore") == "Foo Inc"


def test_entities_in_links_are_decoded():
    job = parse_comments(load("hn_comments.json"), 9000002)[1]
    assert "https://example.org/careers" in job.description


def test_pick_newest_hiring_thread_only_mid_month():
    since = datetime(2026, 12, 12, tzinfo=timezone.utc)  # newest thread started before this
    assert pick_threads(load("hn_stories.json"), since) == [9000002]


def test_pick_previous_thread_too_early_in_month():
    since = datetime(2026, 11, 30, tzinfo=timezone.utc)  # newest thread started inside the window
    assert pick_threads(load("hn_stories.json"), since) == [9000002, 8000002]


def test_interval_is_faster_in_first_week():
    hn = HackerNews()
    assert hn.interval_minutes(datetime(2026, 12, 3, tzinfo=timezone.utc), 60) == 15
    assert hn.interval_minutes(datetime(2026, 12, 14, tzinfo=timezone.utc), 60) == 60
