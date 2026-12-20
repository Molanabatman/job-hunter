"""PeoplePerHour as a lead source: the feed, the job page budget and the details step.
The fixtures are made up, in the live pages' shape. No network: httpx.MockTransport."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest

from collector.sources.base import FetchContext
from collector.sources.pph_leads import FEED_URL, PeoplePerHour, parse_feed, parse_listing
from collector.sources.registry import all_sources

FIXTURES = Path(__file__).parent / "fixtures"
NOW = datetime(2026, 12, 20, 14, 0, tzinfo=timezone.utc)
FIRST_URL = "https://www.peopleperhour.com/freelance-jobs/technology-programming/flask-api-admin-page-9000001"
BUYER = "Quentin Madeupname"
BUYER_ORG = "Zebra Widgets Testco"


def read(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def ctx_serving(pages: dict[str, str]) -> tuple[FetchContext, list[str]]:
    asked: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        asked.append(str(request.url))
        page = pages.get(str(request.url))
        return httpx.Response(200, text=page) if page is not None else httpx.Response(404)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    return FetchContext(client, NOW, NOW - timedelta(hours=6), None, 60.0), asked


def test_the_feed_gives_every_valid_job():
    jobs = parse_feed(read("pph_feed.xml"))
    assert [j.source_id for j in jobs] == ["9000001", "9000002", "9000004"]  # elsewhere link skipped
    first = jobs[0]
    assert first.source == "peopleperhour" and first.seen_key == "peopleperhour:9000001"
    assert first.url == FIRST_URL
    assert first.title == "Build a small Flask API & admin page"
    assert first.posted_at == datetime(2026, 12, 20, 13, 1, 38, tzinfo=timezone.utc)
    assert first.description.startswith("We need a small Flask API") and "\nPython and SQLite" in first.description
    assert first.details_needed is True
    assert first.extra == {"place": "PeoplePerHour", "route_forced": "free_bid", "quote_expected": True}
    assert jobs[2].url.endswith("odd-guid-job-9000004")   # id taken from the link


@pytest.mark.parametrize("payload", ["not xml", "<rss><nothing/></rss>"])
def test_a_wrong_payload_is_an_error(payload):
    with pytest.raises(ValueError):
        parse_feed(payload)


def test_the_fixed_price_page():
    assert parse_listing(read("pph_listing.html")) == {
        "price_type": "fixed", "price": "£125 (approx. $160)", "proposals": 31,
    }


def test_the_hourly_page():
    assert parse_listing(read("pph_listing_hourly.html")) == {"price_type": "hourly", "price": "$25/hr"}


def test_a_page_without_the_block():
    assert parse_listing("<html><body>Nothing here</body></html>") == {}


def test_details_put_the_budget_first_and_set_replies():
    ctx, asked = ctx_serving({FEED_URL: read("pph_feed.xml"), FIRST_URL: read("pph_listing.html")})
    source = PeoplePerHour()
    job = source.fetch_details(ctx, source.fetch(ctx)[0])
    assert asked == [FEED_URL, FIRST_URL]
    assert job.description.startswith("Budget: £125 (approx. $160), fixed price\n\nWe need a small Flask API")
    assert job.extra["replies"] == 31
    assert job.details_needed is False


def test_hourly_details_and_no_proposals():
    ctx, _ = ctx_serving({FEED_URL: read("pph_feed.xml"), FIRST_URL: read("pph_listing_hourly.html")})
    source = PeoplePerHour()
    job = source.fetch_details(ctx, source.fetch(ctx)[0])
    assert job.description.startswith("Budget: $25/hr, hourly\n\n")
    assert "replies" not in job.extra


def test_the_buyer_is_never_kept():
    ctx, _ = ctx_serving({FEED_URL: read("pph_feed.xml"), FIRST_URL: read("pph_listing.html")})
    source = PeoplePerHour()
    job = source.fetch_details(ctx, source.fetch(ctx)[0])
    assert BUYER in read("pph_listing.html") and BUYER_ORG in read("pph_listing.html")
    blob = " ".join([job.title or "", job.description, str(job.extra), str(job.company)])
    assert BUYER not in blob and BUYER_ORG not in blob and job.company is None


def test_class_attributes_and_registry():
    assert PeoplePerHour.kind == "leads" and PeoplePerHour.default_enabled is True
    assert PeoplePerHour.default_interval_minutes == 15 and PeoplePerHour.gives_post_time
    source = all_sources()["peopleperhour"]
    assert source.kind == "leads"
