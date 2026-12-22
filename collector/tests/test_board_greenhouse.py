"""Greenhouse board client: parsing and URL building only (fixtures are made up,
in the live API's shape, with the same escaping)."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from collector.sources.base import BoardClient
from collector.sources.boards import greenhouse
from collector.sources.boards.greenhouse import (
    CLIENT,
    GreenhouseClient,
    apply_job_details,
    description_from_content,
    is_remote_text,
    parse_job_list,
)

FIXTURES = Path(__file__).parent / "fixtures"
UTC = timezone.utc


def load(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def jobs_by_id(company=None):
    jobs = parse_job_list(load("greenhouse_list.json"), "quillfeather", company)
    return {j.extra["job_id"]: j for j in jobs}


class FakeContext:
    """Stands in for FetchContext: records the calls, returns canned JSON."""

    def __init__(self, payload):
        self.payload = payload
        self.calls = []

    def get_json(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return self.payload


# --- the client object ----------------------------------------------------------

def test_client_is_exported_for_discovery():
    assert CLIENT is GreenhouseClient
    assert issubclass(CLIENT, BoardClient)
    assert CLIENT.ats == "greenhouse"


# --- list ------------------------------------------------------------------------

def test_list_keeps_every_job():
    jobs = parse_job_list(load("greenhouse_list.json"), "quillfeather", None)
    assert [j.extra["job_id"] for j in jobs] == ["4100001001", "4100001002", "4100001003", "4100001004"]


def test_list_job_fields():
    job = jobs_by_id()["4100001001"]
    assert job.source == "ats"
    assert job.source_id == "greenhouse:quillfeather:4100001001"
    assert job.seen_key == "ats:greenhouse:quillfeather:4100001001"
    assert job.extra == {
        "ats": "greenhouse", "slug": "quillfeather", "job_id": "4100001001", "country": None, "workplace": None,
    }
    assert job.url == "https://job-boards.greenhouse.io/quillfeather/jobs/4100001001"
    assert job.apply_url == job.url
    assert job.title == "Senior Backend Engineer (Python)"
    assert job.location == "Remote - US"
    assert job.is_remote is True
    assert job.employment_type is None          # the API has no type; "employment" is a form flag
    assert job.free_text is False
    assert job.description == "" and job.details_needed is True


def test_posted_at_prefers_first_published_over_updated_at():
    job = jobs_by_id()["4100001001"]  # first_published 13 Dec 09:15 -05:00, updated_at the next day
    assert job.posted_at == datetime(2026, 12, 13, 14, 15, tzinfo=UTC)
    assert job.posted_at.utcoffset().total_seconds() == 0


def test_posted_at_falls_back_to_updated_at():
    job = jobs_by_id()["4100001003"]  # no first_published key at all
    assert job.posted_at == datetime(2026, 12, 10, 17, 30, tzinfo=UTC)


def test_posted_at_none_when_no_time_is_given():
    assert jobs_by_id()["4100001004"].posted_at is None  # both times null


def test_company_comes_from_argument_then_board_then_slug():
    assert jobs_by_id()["4100001001"].company == "Quillfeather Systems"    # company_name in the API
    assert jobs_by_id("Quillfeather")["4100001001"].company == "Quillfeather"  # argument wins
    assert jobs_by_id()["4100001004"].company == "quillfeather"            # no company_name: the slug
    assert jobs_by_id("")["4100001004"].company == "quillfeather"          # empty argument counts as none


def test_several_locations_are_kept_raw_with_region_limits():
    job = jobs_by_id()["4100001002"]
    assert job.location == "London, United Kingdom; Remote, Ireland; Remote (EMEA)"
    assert job.is_remote is True
    assert job.posted_at == datetime(2026, 11, 2, 10, 0, tzinfo=UTC)


def test_company_domain_url_is_kept_and_hybrid_is_not_remote():
    job = jobs_by_id()["4100001003"]
    assert job.url == "https://careers.example.com/open-roles?gh_jid=4100001003"
    assert job.location == "Hybrid - Berlin"
    assert job.is_remote is None


def test_missing_location_is_none():
    job = jobs_by_id()["4100001004"]
    assert job.location is None and job.is_remote is None


def test_country_and_workplace_are_never_read_from_location_text():
    # "Remote - US" (one country), "London, United Kingdom; Remote, Ireland; ..." (several),
    # "Hybrid - Berlin" and no location at all: the API has no structured field for either.
    for job in jobs_by_id().values():
        assert list(job.extra) == ["ats", "slug", "job_id", "country", "workplace"]
        assert job.extra["country"] is None and job.extra["workplace"] is None


def test_unknown_list_fields_do_not_set_country_or_workplace():
    payload = {"jobs": [{"id": 9, "title": "Tester", "location": {"name": "Remote - US"},
                         "country": "US", "workplace_type": "remote", "offices": [{"location": "United States"}]}]}
    job = parse_job_list(payload, "acme", None)[0]
    assert job.extra["country"] is None and job.extra["workplace"] is None


def test_missing_url_falls_back_to_the_public_board_page():
    payload = {"jobs": [{"id": 77, "title": "Tester"}]}
    job = parse_job_list(payload, "acme", None)[0]
    assert job.url == "https://job-boards.greenhouse.io/acme/jobs/77"
    assert job.apply_url == job.url


def test_odd_payloads_give_no_jobs():
    assert parse_job_list({}, "acme", None) == []
    assert parse_job_list({"jobs": None}, "acme", None) == []
    assert parse_job_list({"jobs": [{"title": "No id"}, {"id": 5, "title": "  "}]}, "acme", None) == []


@pytest.mark.parametrize(
    "location, expected",
    [
        ("Remote", True),
        ("Remote - US", True),
        ("Remote (EMEA)", True),
        ("Remote Ireland; Remote, France", True),
        ("Dublin or Germany (Berlin or Remote)", True),
        ("US-SF, US-West-Remote", True),
        ("REMOTE, Canada", True),
        ("Hybrid - London", None),
        ("San Francisco, CA", None),
        ("Non-remote, Berlin", None),
        ("Not remote", None),
        ("Remotely hosted office", None),
        ("", None),
        (None, None),
    ],
)
def test_is_remote_text(location, expected):
    assert is_remote_text(location) is expected


# --- details ---------------------------------------------------------------------

def test_description_is_unescaped_then_turned_into_text():
    text = description_from_content(load("greenhouse_job.json")["content"])
    assert "<p" not in text and "<div" not in text and "<li" not in text and "<a " not in text
    assert "&lt;" not in text and "&amp;" not in text and "&quot;" not in text and "&#39;" not in text
    assert "About the role" in text
    assert "We're a team that values R&D" in text            # &#39; and &amp;amp; decoded once
    assert "Python & PostgreSQL." in text
    assert "open to people living in the US only" in text   # the region limit is in the text
    assert "- Design and ship APIs used by clinics every day" in text
    assert "2 < 3" in text                                   # escaped less-than survives as text
    assert "talent@example.com" in text                      # mailto target kept
    assert "\xa0" not in text and "\n\n\n" not in text


def test_description_accepts_unescaped_html_and_plain_text():
    assert description_from_content("<p>Hello &amp; welcome</p><p>Two</p>") == "Hello & welcome\n\nTwo"
    assert description_from_content("Just words") == "Just words"
    assert description_from_content("") == "" and description_from_content(None) == ""


def test_description_handles_double_escaped_html():
    assert description_from_content("&amp;lt;p&amp;gt;Hi&amp;lt;/p&amp;gt;") == "Hi"


def test_apply_job_details_fills_description_and_clears_flag():
    job = jobs_by_id()["4100001001"]
    done = apply_job_details(job, load("greenhouse_job.json"))
    assert done.details_needed is False
    assert "Python & PostgreSQL" in done.description
    assert done.seen_key == job.seen_key and done.url == job.url and done.title == job.title
    assert done.posted_at == job.posted_at
    assert job.description == "" and job.details_needed is True   # the input is not changed


def test_apply_job_details_keeps_five_extra_keys_and_ignores_offices():
    # The detail's offices are free text (here "United States"); they never set a country.
    detail = load("greenhouse_job.json")
    assert detail["offices"][0]["location"] == "United States"
    done = apply_job_details(jobs_by_id()["4100001001"], detail)
    assert done.extra == {
        "ats": "greenhouse", "slug": "quillfeather", "job_id": "4100001001", "country": None, "workplace": None,
    }
    several = dict(detail, offices=[{"name": "Ireland", "location": None}, {"name": "EMEA", "location": "Dubai"}])
    assert apply_job_details(jobs_by_id()["4100001002"], several).extra["country"] is None


def test_apply_job_details_fills_a_missing_time_from_the_detail():
    job = jobs_by_id()["4100001004"]
    assert job.posted_at is None
    done = apply_job_details(job, {"content": "Hi", "first_published": "2026-12-01T00:00:00Z"})
    assert done.posted_at == datetime(2026, 12, 1, tzinfo=UTC)
    assert done.description == "Hi"


def test_apply_job_details_without_content():
    done = apply_job_details(jobs_by_id()["4100001001"], {"id": 4100001001})
    assert done.description == "" and done.details_needed is False


# --- requests (one each, no content=true) -----------------------------------------

def test_list_jobs_makes_one_plain_request():
    ctx = FakeContext(load("greenhouse_list.json"))
    jobs = GreenhouseClient().list_jobs(ctx, "quillfeather", None)
    assert len(jobs) == 4
    assert ctx.calls == [("https://boards-api.greenhouse.io/v1/boards/quillfeather/jobs", {})]


def test_job_details_makes_one_request_for_that_job():
    job = jobs_by_id()["4100001001"]
    ctx = FakeContext(load("greenhouse_job.json"))
    done = GreenhouseClient().job_details(ctx, job)
    assert ctx.calls == [("https://boards-api.greenhouse.io/v1/boards/quillfeather/jobs/4100001001", {})]
    assert done.details_needed is False and "APIs" in done.description


# --- board_slugs_in --------------------------------------------------------------

def slugs(text):
    return GreenhouseClient().board_slugs_in(text)


@pytest.mark.parametrize(
    "text",
    [
        "https://boards.greenhouse.io/acme",
        "https://boards.greenhouse.io/acme/",
        "https://boards.greenhouse.io/acme/jobs/4100001001",
        "https://boards.greenhouse.io/acme/jobs/4100001001?gh_src=abc123",
        "https://job-boards.greenhouse.io/acme",
        "https://job-boards.greenhouse.io/acme/jobs/55",
        "https://job-boards.eu.greenhouse.io/acme",
        "https://job-boards.eu.greenhouse.io/acme/jobs/55",
        "https://boards.eu.greenhouse.io/acme",
        "https://boards-api.greenhouse.io/v1/boards/acme/jobs",
        "https://boards-api.greenhouse.io/v1/boards/acme",
        "https://boards.greenhouse.io/embed/job_board?for=acme",
        "https://boards.greenhouse.io/embed/job_app?for=acme&token=123",
        "https://boards.greenhouse.io/embed/job_app?token=123&for=acme",
        "https://boards.greenhouse.io/embed/job_board/js?for=acme",
        "https://job-boards.greenhouse.io/embed/job_board?for=acme",
        "https://job-boards.eu.greenhouse.io/embed/job_app?for=acme",
        "boards.greenhouse.io/acme",
        "HTTPS://BOARDS.GREENHOUSE.IO/ACME",
        "https://boards.greenhouse.io/Acme",
        '<a href="https://boards.greenhouse.io/acme/jobs/1">Apply</a>',
        '<a href="https://boards.greenhouse.io/embed/job_app?token=1&amp;for=acme">Apply</a>',
        "Apply here (https://boards.greenhouse.io/acme).",
        "Apply: [link](https://boards.greenhouse.io/acme/jobs/1), thanks",
    ],
)
def test_board_slugs_in_finds_the_slug(text):
    assert slugs(text) == {"acme"}


def test_board_slugs_in_is_lowercased_and_collects_several():
    text = (
        "Roles at https://boards.greenhouse.io/Acme-Labs and "
        "https://job-boards.eu.greenhouse.io/other_co/jobs/9, also "
        "https://boards.greenhouse.io/embed/job_board?for=ThirdOne"
    )
    assert slugs(text) == {"acme-labs", "other_co", "thirdone"}


def test_board_slugs_in_never_returns_path_words():
    text = (
        "https://boards.greenhouse.io/embed/job_board "
        "https://boards.greenhouse.io/embed/job_app?token=123 "
        "https://boards.greenhouse.io/embed "
        "https://boards.greenhouse.io/ "
        "https://boards-api.greenhouse.io/v1/boards/ "
        "https://boards-api.greenhouse.io/v1 "
        "https://boards.greenhouse.io/jobs"
    )
    assert slugs(text) == set()
    assert "embed" not in slugs("https://boards.greenhouse.io/embed/job_board?for=acme")


@pytest.mark.parametrize(
    "text",
    [
        "",
        "no links here, just words about Greenhouse",
        "https://jobs.lever.co/acme",
        "https://jobs.ashbyhq.com/acme",
        "https://www.greenhouse.io/acme",
        "https://app.greenhouse.io/acme",
        "https://notboards.greenhouse.io/acme",
        "https://boards.greenhouse.io.example.com/acme",
        "https://example.com/boards.greenhouse.io-clone",
        "https://boards.greenhouse.iox/acme",
    ],
)
def test_board_slugs_in_ignores_other_text(text):
    assert slugs(text) == set()


def test_module_has_no_stray_logging():
    source = Path(greenhouse.__file__).read_text(encoding="utf-8")
    assert "logging" not in source and "print(" not in source
