"""jobs.wordpress.net as a lead source: the feed, the listing sidebar and the details step.
The fixtures are made up, in the live pages' shape. No network: httpx.MockTransport."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest

from collector.pipeline.leads import LeadConfig, LeadRules
from collector.sources.base import FetchContext
from collector.sources.registry import all_sources
from collector.sources.wordpress_jobs import FEED_URL, WordPressJobs, parse_feed, parse_listing

FIXTURES = Path(__file__).parent / "fixtures"
NOW = datetime(2026, 12, 20, 10, 0, tzinfo=timezone.utc)


def feed() -> str:
    return (FIXTURES / "wordpress_feed.xml").read_text(encoding="utf-8")


def listing() -> str:
    return (FIXTURES / "wordpress_listing.html").read_text(encoding="utf-8")


def ctx_serving(pages: dict[str, str]) -> tuple[FetchContext, list[str]]:
    asked: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        asked.append(str(request.url))
        page = pages.get(str(request.url))
        return httpx.Response(200, text=page) if page is not None else httpx.Response(404)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    return FetchContext(client, NOW, NOW - timedelta(hours=6), None, 60.0), asked


def test_the_feed_gives_every_valid_listing():
    jobs = parse_feed(feed())
    assert [j.source_id for j in jobs] == ["4101", "4099"]       # bad link, no title, no id: skipped
    first = jobs[0]
    assert first.source == "wordpress_jobs" and first.seen_key == "wordpress_jobs:4101"
    assert first.title == "WooCommerce checkout fix & speed-up"
    assert first.url == "https://jobs.wordpress.net/job/woocommerce-checkout-fix-speed-up/"
    assert first.posted_at == datetime(2026, 12, 20, 8, 15, tzinfo=timezone.utc)
    assert "checkout fails on mobile" in first.description and "<p>" not in first.description
    assert first.details_needed is True
    assert first.extra == {"place": "jobs.wordpress.net", "route_default": "email_or_form"}
    assert jobs[1].description == "A small club needs a membership site."   # description when no content


@pytest.mark.parametrize("payload", ["not xml", "<rss><nothing/></rss>"])
def test_a_wrong_payload_is_an_error(payload):
    with pytest.raises(ValueError):
        parse_feed(payload)


def test_an_xml_bomb_is_refused():
    bomb = '<?xml version="1.0"?><!DOCTYPE r [<!ENTITY a "aaaa">]><rss><channel>&a;</channel></rss>'
    with pytest.raises(ValueError):
        parse_feed(bomb)


def test_the_sidebar():
    assert parse_listing(listing()) == {
        "apply_route": "shop-jobs@example.com",
        "company": "Example Shop & Co",
        "job type": "Project",
        "budget": "$500 – $900 USD",
    }


def test_an_apply_link_and_no_sidebar():
    page = listing().replace("mailto:shop-jobs@example.com?subject=Application", "https://shop.example.com/apply")
    assert parse_listing(page)["apply_route"] == "https://shop.example.com/apply"
    odd = listing().replace("mailto:shop-jobs@example.com?subject=Application", "javascript:void(0)")
    assert "apply_route" not in parse_listing(odd)
    assert parse_listing("<html><body>No sidebar</body></html>") == {}


def test_fetch_and_details():
    page_url = "https://jobs.wordpress.net/job/woocommerce-checkout-fix-speed-up/"
    ctx, asked = ctx_serving({FEED_URL: feed(), page_url: listing()})
    source = WordPressJobs()
    jobs = source.fetch(ctx)
    job = source.fetch_details(ctx, jobs[0])
    assert asked == [FEED_URL, page_url]
    assert job.description.startswith("Company: Example Shop & Co\nJob type: Project\nBudget: $500 – $900 USD\n\n")
    assert job.company == "Example Shop & Co"
    assert job.extra["apply_route"] == "shop-jobs@example.com" and job.extra["job_type"] == "Project"
    assert job.details_needed is False


def test_a_full_time_listing_is_dropped_as_a_staff_role():
    page_url = "https://jobs.wordpress.net/job/woocommerce-checkout-fix-speed-up/"
    ctx, _ = ctx_serving({FEED_URL: feed(), page_url: listing().replace(">Project<", ">Full Time<")})
    source = WordPressJobs()
    job = source.fetch_details(ctx, source.fetch(ctx)[0])
    assert LeadRules(LeadConfig.load()).postfilter(job, job.title) == "staff_role"


def test_registered_as_a_lead_source():
    source = all_sources()["wordpress_jobs"]
    assert source.kind == "leads" and source.default_enabled is True and source.gives_post_time
