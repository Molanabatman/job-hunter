"""Ashby board client: parsing and slug finding only (the fixture is made up, in the live API's shape)."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from collector.sources.base import BoardClient, RawJob
from collector.sources.boards.ashby import (
    CLIENT,
    AshbyClient,
    country_of,
    fill_description,
    parse_jobs,
    remote_flag,
    workplace_of,
)

FIXTURES = Path(__file__).parent / "fixtures"
SLUG = "northwind-robotics"
ID1 = "11111111-aaaa-4bbb-8ccc-000000000001"
ID2 = "11111111-aaaa-4bbb-8ccc-000000000002"
ID3 = "11111111-aaaa-4bbb-8ccc-000000000003"
ID5 = "11111111-aaaa-4bbb-8ccc-000000000005"
FIVE_KEYS = ["ats", "slug", "job_id", "country", "workplace"]


def load(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def parsed(company=None):
    """Parsed jobs with descriptions filled in, as the pipeline sees them after details."""
    return {j.extra["job_id"]: fill_description(j) for j in parse_jobs(load("ashby_list.json"), SLUG, company)}


def test_list_defers_description_conversion():
    job = parse_jobs(load("ashby_list.json"), SLUG, None)[0]
    assert job.description == "" and job.details_needed is True
    assert job.extra["html"]  # kept for fill_description, no request needed
    filled = AshbyClient().job_details(None, job)
    assert filled.description and filled.details_needed is False
    assert "html" not in filled.extra and "plain" not in filled.extra
    assert list(filled.extra) == FIVE_KEYS                  # country and workplace survive
    assert filled.extra == {k: job.extra[k] for k in FIVE_KEYS}


class FakeCtx:
    """Records the URLs asked for; only get_json is used by the client."""

    def __init__(self, payload):
        self.payload = payload
        self.urls: list[str] = []

    def get_json(self, url, **kwargs):
        self.urls.append(url)
        return self.payload


def test_client_is_exported():
    assert CLIENT is AshbyClient
    assert issubclass(CLIENT, BoardClient) and CLIENT.ats == "ashby"


def test_unlisted_job_is_skipped():
    jobs = parsed()
    assert list(jobs) == [ID1, ID2, ID3, ID5]  # the isListed=false job is not returned


def test_first_job_fields():
    job = parsed("Northwind Robotics")[ID1]
    assert job.source == "ats" and job.seen_key == f"ats:ashby:{SLUG}:{ID1}"
    assert job.extra == {"ats": "ashby", "slug": SLUG, "job_id": ID1, "country": None, "workplace": "remote"}
    assert job.url == f"https://jobs.ashbyhq.com/{SLUG}/{ID1}"
    assert job.apply_url == f"https://jobs.ashbyhq.com/{SLUG}/{ID1}/application"
    assert job.title == "Senior Backend Engineer"
    assert job.company == "Northwind Robotics"
    assert job.is_remote is True
    assert job.employment_type == "FullTime"
    assert job.posted_at == datetime(2026, 12, 13, 9, 15, 42, 118000, tzinfo=timezone.utc)
    assert job.free_text is False and job.details_needed is False


def test_location_keeps_region_limits():
    job = parsed()[ID1]
    # primary text, secondary locations, then the address country the text lacks
    assert job.location == "Remote - US, United States, Canada, Germany"


def test_location_adds_country_when_text_lacks_it():
    assert parsed()[ID2].location == "San Francisco, United States"


def test_location_does_not_repeat_country_and_trims():
    assert parsed()[ID3].location == "Berlin, Germany"


def test_description_comes_from_html_as_plain_text():
    text = parsed()[ID1].description
    assert "<" not in text and "&amp;" not in text
    assert "Hi & welcome!" in text
    assert "Design APIs in Python & Go" in text
    assert "Design APIs in Python & Go\n" in text      # block tags became line breaks
    assert "name@example.com" in text                  # mailto target kept
    assert "What you'll do" in text


def test_description_falls_back_to_plain_when_html_is_empty():
    assert parsed()[ID3].description == "Install and service robots at customer sites."


def test_hybrid_is_not_remote_even_though_the_api_flag_says_so():
    raw = load("ashby_list.json")["jobs"][1]
    assert raw["isRemote"] is True and raw["workplaceType"] == "Hybrid"
    assert parsed()[ID2].is_remote is False


def test_missing_fields_become_none():
    job = parsed()[ID3]
    assert job.posted_at is None
    assert job.is_remote is None
    assert job.apply_url is None
    assert job.employment_type == "Contract"
    assert job.url == f"https://jobs.ashbyhq.com/{SLUG}/{ID3}"


def test_company_defaults_to_the_slug():
    assert parsed()[ID1].company == SLUG


def test_remote_flag_rules():
    assert remote_flag({"workplaceType": "Remote", "isRemote": True}) is True
    assert remote_flag({"workplaceType": "OnSite", "isRemote": False}) is False
    assert remote_flag({"workplaceType": "Hybrid", "isRemote": True}) is False
    assert remote_flag({"workplaceType": None, "isRemote": True}) is True    # no workplace type: use the flag
    assert remote_flag({"workplaceType": None, "isRemote": None}) is None
    assert remote_flag({}) is None


def test_country_and_workplace_of_each_fixture_job():
    found = {job_id: (job.extra["country"], job.extra["workplace"]) for job_id, job in parsed().items()}
    assert found == {
        ID1: (None, "remote"),   # United States, Canada and Germany
        ID2: ("US", "hybrid"),   # one location; isRemote is true here but workplace stays hybrid
        ID3: ("DE", None),       # one location; no workplaceType
        ID5: ("CA", "onsite"),   # two locations, both in Canada
    }
    assert parsed()[ID5].is_remote is False


def place(location, country=None, address=None):
    """One location as the API gives it; no country and no address means no address key."""
    if country is not None:
        address = {"postalAddress": {"addressCountry": country}}
    return {"location": location} if address is None else {"location": location, "address": address}


def job_at(main, *secondary):
    return {"location": main["location"], "address": main.get("address"), "secondaryLocations": list(secondary)}


@pytest.mark.parametrize(
    "job, expected",
    [
        (job_at(place("Remote - US", "United States")), "US"),
        (job_at(place("London", "United Kingdom"), place("Manchester", "UK")), "GB"),   # two names, one country
        (job_at(place("Seoul", "South Korea")), "KR"),
        (job_at(place("Remote - US", "United States"), place("Canada", "Canada")), None),
        (job_at(place("NAMER and LatAm"), place("United States", "United States")), None),   # a place with no country
        (job_at(place("United States", "United States"), place("Eastern US")), None),
        (job_at(place("EMEA")), None),
        (job_at(place("EMEA", address={})), None),
        (job_at(place("Europe", "European Union")), None),          # not a country in the table
        (job_at(place("Atlantis", "Atlantis")), None),              # unknown name: no guessing
        (job_at(place("", None), place("Berlin", "Germany")), "DE"),   # an empty main entry names nothing
        ({}, None),
        ({"location": "Berlin", "address": {"postalAddress": None}, "secondaryLocations": None}, None),
        ({"location": "Berlin", "address": {"postalAddress": {"addressCountry": "Germany"}},
          "secondaryLocations": ["junk", None]}, "DE"),
    ],
)
def test_country_of(job, expected):
    assert country_of(job) == expected


@pytest.mark.parametrize(
    "value, expected",
    [
        ("Remote", "remote"),
        ("Hybrid", "hybrid"),
        ("OnSite", "onsite"),
        ("On-Site", "onsite"),
        ("ONSITE", "onsite"),
        (None, None),
        ("", None),
        ("Flexible", None),
        (True, None),
    ],
)
def test_workplace_of(value, expected):
    assert workplace_of({"workplaceType": value, "isRemote": True}) == expected
    assert workplace_of({}) is None


def test_entries_without_id_or_title_are_skipped():
    payload = {"jobs": [{"title": "No id"}, {"id": "x1"}, {"id": "x2", "title": "Ok"}]}
    assert [j.extra["job_id"] for j in parse_jobs(payload, "acme", None)] == ["x2"]


def test_empty_board_is_fine_and_a_wrong_shape_raises():
    assert parse_jobs({"apiVersion": "1", "jobs": []}, "acme", None) == []
    with pytest.raises(ValueError):
        parse_jobs({"error": "nope"}, "acme", None)
    with pytest.raises(ValueError):
        parse_jobs([], "acme", None)


def test_list_jobs_makes_one_request_keyed_on_the_slug():
    ctx = FakeCtx(load("ashby_list.json"))
    jobs = AshbyClient().list_jobs(ctx, "Northwind Robotics", None)
    assert ctx.urls == ["https://api.ashbyhq.com/posting-api/job-board/Northwind%20Robotics"]
    assert len(jobs) == 4
    assert jobs[0].source_id == f"ashby:Northwind Robotics:{ID1}"
    assert jobs[0].company == "Northwind Robotics"


# --- board_slugs_in ----------------------------------------------------------

def slugs(text):
    return AshbyClient().board_slugs_in(text)


def test_slug_from_job_and_board_links():
    assert slugs("Apply: https://jobs.ashbyhq.com/northwind-robotics/11111111-aaaa-4bbb-8ccc-000000000001") == {"northwind-robotics"}
    assert slugs("http://jobs.ashbyhq.com/northwind-robotics") == {"northwind-robotics"}
    assert slugs("jobs.ashbyhq.com/northwind-robotics?utm_source=hn#roles") == {"northwind-robotics"}
    assert slugs("see (https://jobs.ashbyhq.com/delta/application).") == {"delta"}
    assert slugs("[apply](https://jobs.ashbyhq.com/epsilon)") == {"epsilon"}


def test_slug_keeps_case_dots_and_hyphens():
    assert slugs("https://jobs.ashbyhq.com/MixedCase") == {"MixedCase"}
    assert slugs("https://jobs.ashbyhq.com/Acme.Labs/abc") == {"Acme.Labs"}
    assert slugs("https://jobs.ashbyhq.com/some-co-2") == {"some-co-2"}
    assert slugs("HTTPS://JOBS.ASHBYHQ.COM/Foo") == {"Foo"}


def test_slug_decodes_encoded_space():
    assert slugs("https://jobs.ashbyhq.com/Acme%20Corp/abc-123") == {"Acme Corp"}


def test_slug_loses_a_sentence_ending_dot():
    assert slugs("Our board is at jobs.ashbyhq.com/gamma. Come join us.") == {"gamma"}


def test_slug_from_posting_api_url():
    assert slugs("curl https://api.ashbyhq.com/posting-api/job-board/Beta-Co?includeCompensation=true") == {"Beta-Co"}
    assert slugs("https://api.ashbyhq.com/posting-api/job-board/Beta%20Co") == {"Beta Co"}


def test_several_links_in_one_text():
    text = (
        "Roles: https://jobs.ashbyhq.com/one/aaa and https://jobs.ashbyhq.com/two\n"
        "API: https://api.ashbyhq.com/posting-api/job-board/three and again jobs.ashbyhq.com/one"
    )
    assert slugs(text) == {"one", "two", "three"}


@pytest.mark.parametrize(
    "text",
    [
        "",
        "We are hiring, see our careers page",
        "https://boards.greenhouse.io/acme and https://jobs.lever.co/acme",
        "https://ashbyhq.com/pricing",
        "https://www.ashbyhq.com/careers",
        "https://jobs.ashbyhq.com/",
        "https://jobs.ashbyhq.com/api/non-user-graphql",
        "https://jobs.ashbyhq.com/embed",
        "https://jobs.ashbyhq.com/_next/static/chunk.js",
        "https://api.ashbyhq.com/posting-api/job-board/",
        "https://api.ashbyhq.com/other/endpoint",
        "https://notjobs.ashbyhq.com/acme",
        "https://jobs.ashbyhq.com.evil.example/acme",
        "jobs ashbyhq com acme",
    ],
)
def test_text_without_a_board_link_gives_nothing(text):
    assert slugs(text) == set()


def test_filling_a_job_twice_keeps_its_description():
    job = RawJob(source="ats", source_id="ashby:acme:1", url="https://example.com/1", title="Engineer",
                 company="Acme", location=None, description="", posted_at=None, details_needed=True,
                 extra={"ats": "ashby", "slug": "acme", "job_id": "1", "country": None, "workplace": None,
                        "html": "<p>Build things.</p>", "plain": ""})
    once = fill_description(job)
    twice = fill_description(once)
    assert once.description == "Build things." and twice == once
