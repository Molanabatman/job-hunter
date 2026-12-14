"""We Work Remotely adapter: parsing and fetch wiring (the fixture is made up, in the live feed's shape)."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest
from defusedxml.common import DefusedXmlException

from collector.sources.wwr import (
    FEEDS,
    WeWorkRemotely,
    build_location,
    clean_countries,
    parse_feed,
    split_title,
)

FIXTURES = Path(__file__).parent / "fixtures"


def load() -> str:
    return (FIXTURES / "wwr.xml").read_text(encoding="utf-8")


def jobs_by_slug():
    return {j.source_id.rsplit("/", 1)[-1]: j for j in parse_feed(load())}


def test_parse_returns_every_item():
    jobs = parse_feed(load())
    assert [j.source_id.rsplit("/", 1)[-1] for j in jobs] == [
        "brightwave-labs-senior-full-stack-engineer",
        "northwind-cloudworks-devops-engineer-kubernetes",
        "fjord-pine-software-back-end-developer-go-r-d",
        "remote-contractor-wanted-front-end",
    ]


def test_parsed_fields():
    job = jobs_by_slug()["brightwave-labs-senior-full-stack-engineer"]
    assert job.source == "wwr"
    assert job.seen_key == "wwr:https://weworkremotely.com/remote-jobs/brightwave-labs-senior-full-stack-engineer"
    assert job.url == job.source_id            # the clean job page, not the link with utm tags
    assert "utm_" not in job.url
    assert job.title == "Senior Full-Stack Engineer"
    assert job.company == "Brightwave Labs"
    assert job.location == "Anywhere in the World"
    assert job.posted_at == datetime(2026, 12, 13, 18, 30, 48, tzinfo=timezone.utc)
    assert job.employment_type == "Full-Time"
    assert job.is_remote is True
    assert job.apply_url is None               # applying goes through weworkremotely.com
    assert job.free_text is False and job.details_needed is False
    assert job.extra["category"] == "Full-Stack Programming"


def test_description_is_plain_text():
    desc = jobs_by_slug()["brightwave-labs-senior-full-stack-engineer"].description
    assert "Headquarters: Lisbon, Portugal" in desc
    assert "Build features across our React front end" in desc
    assert "<" not in desc and "&lt;" not in desc


def test_title_splits_at_the_first_colon_only():
    job = jobs_by_slug()["northwind-cloudworks-devops-engineer-kubernetes"]
    assert job.company == "Northwind Cloudworks"
    assert job.title == "DevOps Engineer: Kubernetes"
    assert job.employment_type == "Contract"


def test_country_and_state_limits_go_into_location():
    job = jobs_by_slug()["northwind-cloudworks-devops-engineer-kubernetes"]
    assert job.location == "Anywhere in the World (United States of America, Canada, Mexico, Texas)"
    assert "\U0001F1FA" not in job.location    # flag emoji removed


def test_region_limit_is_kept_as_stated():
    jobs = jobs_by_slug()
    assert jobs["fjord-pine-software-back-end-developer-go-r-d"].location == "Europe Only"
    assert jobs["remote-contractor-wanted-front-end"].location == "USA Only"


def test_entities_and_mailto_survive():
    job = jobs_by_slug()["fjord-pine-software-back-end-developer-go-r-d"]
    assert job.title == "Back-End Developer (Go) – R&D"
    assert job.company == "Fjord & Pine Software"
    assert "Fjord & Pine Software makes tools for marine research teams." in job.description
    assert "€70k–€90k" in job.description
    assert "people@example.com" in job.description
    assert "&amp;" not in job.description and "&nbsp;" not in job.description


def test_missing_type_company_and_date():
    jobs = jobs_by_slug()
    assert jobs["fjord-pine-software-back-end-developer-go-r-d"].employment_type is None
    odd = jobs["remote-contractor-wanted-front-end"]
    assert odd.company is None                  # no "Company: " prefix
    assert odd.title == "Front-end contractor wanted"
    assert odd.posted_at is None                # empty pubDate
    assert odd.is_remote is True


def test_split_title():
    assert split_title("Acme: Backend Developer") == ("Acme", "Backend Developer")
    assert split_title("Acme:  Backend Developer ") == ("Acme", "Backend Developer")
    assert split_title("Acme: Dev: Python") == ("Acme", "Dev: Python")
    assert split_title("Backend Developer") == (None, "Backend Developer")
    assert split_title("Acme:Backend") == (None, "Acme:Backend")


def test_clean_countries():
    assert clean_countries("\U0001F1FA\U0001F1F8 United States of America") == "United States of America"
    assert clean_countries(
        "\U0001F1E7\U0001F1E6 Bosnia and Herzegovina, \U0001F1EB\U0001F1EE Finland, and \U0001F1F5\U0001F1F1 Poland"
    ) == "Bosnia and Herzegovina, Finland, Poland"
    assert clean_countries(
        "\U0001F1EC\U0001F1E7 United Kingdom, \U0001F1F8\U0001F1EC Singapore, and \U0001F1FA\U0001F1F8 United States"
    ) == "United Kingdom, Singapore, United States"
    assert clean_countries("Germany,  France") == "Germany, France"   # no flags: text kept


def test_build_location():
    assert build_location("USA Only", "", "") == "USA Only"
    assert build_location("Anywhere in the World", "", "California") == "Anywhere in the World (California)"
    assert build_location("", "", "") is None
    assert build_location("", "\U0001F1E8\U0001F1E6 Canada", "") == "Canada"


def test_xml_with_entity_tricks_is_refused():
    bomb = '<?xml version="1.0"?><!DOCTYPE rss [<!ENTITY a "aaaa">]><rss><channel><item><title>&a;</title></item></channel></rss>'
    with pytest.raises(DefusedXmlException):
        parse_feed(bomb)


class FakeContext:
    def __init__(self, text: str) -> None:
        self.text = text
        self.calls: list[tuple[str, dict]] = []

    def get_text(self, url: str, **kwargs) -> str:
        self.calls.append((url, kwargs))
        return self.text


def test_fetch_makes_one_request_per_feed_and_dedupes():
    ctx = FakeContext(load())  # both feeds return the same four posts
    jobs = WeWorkRemotely().fetch(ctx)
    assert [url for url, _ in ctx.calls] == FEEDS and len(FEEDS) == 2
    assert all("rss" in kwargs["headers"]["Accept"] for _, kwargs in ctx.calls)
    assert len(jobs) == 4


def test_source_settings():
    source = WeWorkRemotely()
    assert source.id == "wwr"
    assert source.default_interval_minutes == 30
    assert source.gives_post_time is True
