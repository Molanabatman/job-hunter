"""Workable board client: parsing and slug finding (fixture is made up, in the live
widget API's shape). No network: list_jobs runs against an httpx mock transport."""

from __future__ import annotations

import copy
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest

from collector.sources.base import BoardClient, FetchContext
from collector.sources.boards import workable
from collector.sources.boards.workable import (
    CLIENT,
    WorkableClient,
    board_slugs_in,
    build_description,
    fill_description,
    parse_jobs,
    place_country,
    place_text,
    row_workplace,
)

FIXTURES = Path(__file__).parent / "fixtures"
SLUG = "larkspur-analytics"
REMOTE_ID = "3F2A9C71B0"
OFFICE_ID = "A81C44D2E9"
NEW_YORK_ID = "5D07E3B8C2"
PAKISTAN_ID = "C94B1E0F67"
SPAIN_ID = "7E6F2A9D14"


def load():
    return json.loads((FIXTURES / "workable_list.json").read_text(encoding="utf-8"))


def parsed(company="Larkspur Analytics Ltd"):
    return parse_jobs(load(), SLUG, company)


def filled(company="Larkspur Analytics Ltd"):
    """Parsed jobs with descriptions filled in, as the pipeline sees them after details."""
    return [fill_description(j) for j in parsed(company)]


def by_id(jobs):
    return {j.extra["job_id"]: j for j in jobs}


def row(job_id):
    return copy.deepcopy(next(j for j in load()["jobs"] if j["shortcode"] == job_id))


def one(item, company=None):
    jobs = parse_jobs({"name": "Larkspur Analytics", "description": None, "jobs": [item]}, SLUG, company)
    assert len(jobs) == 1
    return jobs[0]


def make_ctx(handler):
    now = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)
    client = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True)
    return FetchContext(client, now, now - timedelta(hours=48), None, 30.0)


# ---- parsing ---------------------------------------------------------------


def test_client_is_exported_and_follows_the_interface():
    assert CLIENT is WorkableClient and issubclass(CLIENT, BoardClient)
    assert CLIENT.ats == "workable"
    assert workable.CLIENT is CLIENT


def test_every_job_becomes_a_raw_job():
    jobs = parsed()
    assert [j.title for j in jobs] == [
        "Senior Python Engineer - Remote (EMEA)",
        "Office Coordinator",
        "Customer Success Associate",
        "Data Analyst",
        "Seasonal Field Technician",
    ]
    assert len({j.seen_key for j in jobs}) == 5
    assert all(j.source == "ats" and j.free_text is False and j.details_needed is True for j in jobs)


def test_list_defers_description_conversion():
    for job in parsed():
        assert job.description == "" and job.details_needed is True
        rows = job.extra["html_rows"]           # kept for fill_description, no request needed
        assert rows and all(set(r) <= {"description", "requirements", "benefits"} for r in rows)
        assert all(isinstance(v, str) for r in rows for v in r.values())


def test_fill_description_gives_the_same_text_as_converting_in_the_list():
    for item in load()["jobs"]:
        job = by_id(filled())[item["shortcode"]]
        assert job.description == build_description(item)      # what the list call used to set
        assert job.description and job.details_needed is False
        assert set(job.extra) == {"ats", "slug", "job_id", "country", "workplace"}


def test_job_details_makes_no_request():
    job = parsed()[0]
    assert WorkableClient().job_details(None, job) == fill_description(job)   # no context to call with
    ctx = make_ctx(lambda request: pytest.fail("job_details made a request"))
    assert WorkableClient().job_details(ctx, job).description and ctx.requests == 0


def test_fill_description_twice_is_harmless():
    job = fill_description(parsed()[0])
    again = WorkableClient().job_details(None, job)
    assert again == job and again.description and again.details_needed is False


def test_merged_rows_keep_only_their_html_and_the_first_text_wins():
    first = row(REMOTE_ID)
    first["description"] = "<p> </p>"                          # HTML without text
    second = row(REMOTE_ID)
    second.update({"description": "<p>Second</p>", "requirements": "<ul><li>SQL</li></ul>", "benefits": 5})
    third = copy.deepcopy(second)                               # the same HTML again: kept once
    fourth = row(REMOTE_ID)
    fourth["description"] = None                                # no HTML at all: nothing kept
    job = parse_jobs({"jobs": [first, second, third, fourth]}, SLUG, None)[0]
    assert job.extra["html_rows"] == [
        {"description": "<p> </p>"},
        {"description": "<p>Second</p>", "requirements": "<ul><li>SQL</li></ul>"},
    ]
    assert fill_description(job).description == "Second\n\n- SQL"   # the first row with text


def test_remote_job_fields():
    job = by_id(filled())[REMOTE_ID]
    assert job.source_id == f"workable:{SLUG}:{REMOTE_ID}"
    assert job.seen_key == f"ats:workable:{SLUG}:{REMOTE_ID}"
    assert job.extra == {"ats": "workable", "slug": SLUG, "job_id": REMOTE_ID, "country": "PT", "workplace": "remote"}
    assert job.url == "https://apply.workable.com/j/3F2A9C71B0"
    assert job.apply_url == "https://apply.workable.com/j/3F2A9C71B0/apply"
    assert job.company == "Larkspur Analytics Ltd"            # the caller's name wins
    assert job.location == "Portugal"                          # hidden location: the country still shows
    assert job.is_remote is True
    assert job.employment_type == "Full-time"
    assert job.posted_at == datetime(2026, 12, 20, tzinfo=timezone.utc)   # published_on, not created_at
    assert job.posted_at.tzinfo is not None


def test_description_is_plain_text_with_every_part_in_order():
    text = by_id(filled())[REMOTE_ID].description
    order = [
        "About Larkspur Analytics",
        "small farms & growers' co-ops",                       # entities decoded
        "What you'll do",
        "- Design and ship API endpoints",
        "- Keep the nightly import fast and reliable",          # &nbsp; became a space
        "Requirements",
        "- 5+ years of Python",
        "Benefits",
        "Fully remote within EMEA.",
    ]
    positions = [text.index(piece) for piece in order]
    assert positions == sorted(positions)
    assert "<" not in text and "&amp;" not in text and "&nbsp;" not in text and "\xa0" not in text
    assert "jobs@example.com" in text                          # the mailto target is kept
    assert not text.startswith("\n") and "\n\n\n" not in text


def test_office_or_hybrid_job_is_unsure_not_false():
    job = by_id(filled())[OFFICE_ID]
    # telecommuting=false covers hybrid AND on-site jobs, so neither is claimed
    assert job.is_remote is None
    assert job.extra["workplace"] is None
    assert job.extra["country"] == "GR"
    assert job.location == "Athens, Attica, Greece"
    assert job.employment_type == "Contract"
    # republished job: the board's "Posted" date, not the much older created_at
    assert job.posted_at == datetime(2026, 12, 8, tzinfo=timezone.utc)
    assert job.description == "You keep our Athens office running: visitors, supplies and the weekly team lunch."


def test_repeated_location_parts_are_dropped():
    job = by_id(parsed())[NEW_YORK_ID]
    assert job.location == "New York, United States"           # city and region are both "New York"
    assert job.extra["country"] == "US"
    assert job.employment_type == "Part-time"


def test_empty_employment_type_and_country_only_location():
    job = by_id(parsed())[PAKISTAN_ID]
    assert job.employment_type is None                         # "" on the board
    assert job.location == "Pakistan"
    assert job.extra["country"] == "PK"
    assert job.extra["workplace"] == "remote" and job.is_remote is True


def test_two_locations_in_one_country():
    job = by_id(parsed())[SPAIN_ID]
    assert job.location == "Madrid, Community of Madrid, Spain, Barcelona, Catalonia, Spain"
    assert job.extra["country"] == "ES"
    assert job.employment_type == "Temporary"


def test_locations_in_several_countries_give_no_country():
    item = row(SPAIN_ID)
    item["locations"][1].update({"country": "Portugal", "countryCode": "PT", "city": "Lisbon", "region": "Lisbon"})
    job = one(item)
    assert job.extra["country"] is None
    assert job.location == "Madrid, Community of Madrid, Spain, Lisbon, Portugal"


def test_a_location_without_a_code_makes_the_country_unknown():
    item = row(SPAIN_ID)
    del item["locations"][1]["countryCode"]
    assert one(item).extra["country"] is None


@pytest.mark.parametrize(
    "code, expected",
    [("PT", "PT"), ("pt", "PT"), (" gb ", "GB"), ("", None), (None, None), ("PRT", None), ("P1", None), (7, None)],
)
def test_place_country(code, expected):
    assert place_country({"countryCode": code}) == expected


def test_place_text_tolerates_blanks_and_odd_values():
    assert place_text({"city": "Singapore", "region": "Singapore", "country": "Singapore"}) == "Singapore"
    assert place_text({"city": " Paris ", "region": None, "country": "France"}) == "Paris, France"
    assert place_text({"city": 5, "region": "", "country": None}) == ""
    assert place_text({}) == ""


@pytest.mark.parametrize(
    "fields, workplace",
    [
        ({"telecommuting": True}, "remote"),
        ({"telecommuting": False}, None),
        ({"telecommuting": "yes"}, None),                       # not a real bool: unsure
        ({}, None),
        ({"workplace": "hybrid", "telecommuting": False}, "hybrid"),   # a workplace key wins
        ({"workplace": "on_site", "telecommuting": False}, "onsite"),
        ({"workplace": "On-Site"}, "onsite"),
        ({"workplace": "remote", "telecommuting": False}, "remote"),
        ({"workplace": "unspecified", "telecommuting": True}, "remote"),  # unknown value: fall back
    ],
)
def test_row_workplace(fields, workplace):
    assert row_workplace(fields) == workplace


@pytest.mark.parametrize(
    "workplace, is_remote",
    [("hybrid", None), ("on_site", False), ("remote", True)],
)
def test_a_workplace_key_sets_is_remote(workplace, is_remote):
    item = row(OFFICE_ID)
    item["workplace"] = workplace
    job = one(item)
    assert job.is_remote is is_remote
    assert job.extra["workplace"] == {"on_site": "onsite"}.get(workplace, workplace)


def test_rows_sharing_a_shortcode_become_one_job():
    first = row(REMOTE_ID)
    second = copy.deepcopy(first)
    second["locations"] = [{"country": "Germany", "countryCode": "DE", "city": "Berlin", "region": "Berlin", "hidden": False}]
    jobs = parse_jobs({"name": "X", "jobs": [first, row(OFFICE_ID), second]}, SLUG, None)
    assert [j.extra["job_id"] for j in jobs] == [REMOTE_ID, OFFICE_ID]   # first-seen order kept
    job = jobs[0]
    assert job.location == "Portugal, Berlin, Germany"
    assert job.extra["country"] is None                         # two countries
    assert job.extra["workplace"] == "remote" and job.is_remote is True


def test_repeated_rows_that_disagree_on_remote_are_unsure():
    first = row(REMOTE_ID)
    second = copy.deepcopy(first)
    second["telecommuting"] = False
    job = parse_jobs({"jobs": [first, second]}, SLUG, None)[0]
    assert job.is_remote is None and job.extra["workplace"] is None
    assert job.location == "Portugal" and job.extra["country"] == "PT"


def test_company_falls_back_to_the_board_name_then_the_slug():
    assert {j.company for j in parse_jobs(load(), SLUG, None)} == {"Larkspur Analytics"}
    assert {j.company for j in parse_jobs(load(), SLUG, "")} == {"Larkspur Analytics"}
    nameless = load()
    nameless["name"] = None
    assert {j.company for j in parse_jobs(nameless, SLUG, None)} == {SLUG}
    del nameless["name"]
    assert {j.company for j in parse_jobs(nameless, SLUG, None)} == {SLUG}


def test_flat_location_fields_are_used_when_the_list_is_missing():
    item = row(OFFICE_ID)
    del item["locations"]
    job = one(item)
    assert job.location == "Athens, Attica, Greece"
    assert job.extra["country"] is None                         # a country name alone is not turned into a code
    item = row(OFFICE_ID)
    item["locations"] = ["junk", None]
    assert one(item).location == "Athens, Attica, Greece"


def test_odd_and_missing_fields_are_tolerated():
    item = row(PAKISTAN_ID)
    item.update({
        "published_on": None, "url": "", "shortlink": None, "application_url": None,
        "employment_type": None, "telecommuting": None, "description": None,
        "city": None, "state": None, "country": None, "locations": [],
    })
    job = one(item)
    assert job.posted_at == datetime(2026, 12, 14, tzinfo=timezone.utc)   # created_at as the fallback
    assert job.url == f"https://apply.workable.com/{SLUG}/j/{PAKISTAN_ID}/"
    assert job.apply_url is None and job.employment_type is None
    assert job.is_remote is None and job.extra["workplace"] is None
    assert job.location is None and job.extra["country"] is None
    assert job.extra["html_rows"] == [] and fill_description(job).description == ""
    item["created_at"] = "not a date"
    assert one(item).posted_at is None
    item["shortlink"] = "https://apply.workable.com/j/C94B1E0F67"
    assert one(item).url == "https://apply.workable.com/j/C94B1E0F67"


def test_extra_requirements_and_benefits_keys_are_read_without_repeats():
    item = {"description": "<p>Intro</p>", "requirements": "<ul><li>SQL</li></ul>", "benefits": "<p>Intro</p>"}
    assert build_description(item) == "Intro\n\n- SQL"
    assert build_description({"description": 5}) == ""


def test_rows_without_shortcode_or_title_are_skipped():
    no_code = row(REMOTE_ID)
    del no_code["shortcode"]
    no_title = row(OFFICE_ID)
    no_title["title"] = "  "
    numeric_code = row(NEW_YORK_ID)
    numeric_code["shortcode"] = 12345
    jobs = parse_jobs({"jobs": [no_code, no_title, numeric_code, "junk", None, row(SPAIN_ID)]}, SLUG, None)
    assert [j.extra["job_id"] for j in jobs] == [SPAIN_ID]


def test_empty_board_is_an_empty_list():
    assert parse_jobs({"name": "Larkspur Analytics", "description": None, "jobs": []}, SLUG, None) == []


@pytest.mark.parametrize(
    "payload",
    [[], None, "Not Found", {"name": "Larkspur Analytics"}, {"jobs": None}, {"jobs": {"a": 1}}, {"results": []}],
)
def test_unexpected_answers_raise(payload):
    with pytest.raises(ValueError):
        parse_jobs(payload, SLUG, None)


# ---- fetching (mock transport, no network) ---------------------------------


def test_list_jobs_makes_one_request_to_the_widget_api():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=load())

    ctx = make_ctx(handler)
    jobs = WorkableClient().list_jobs(ctx, SLUG, None)
    assert len(jobs) == 5
    assert ctx.requests == 1 and len(seen) == 1
    assert seen[0].method == "GET"
    assert str(seen[0].url) == f"https://apply.workable.com/api/v1/widget/accounts/{SLUG}?details=true"
    assert all(j.details_needed is True and j.description == "" for j in jobs)
    assert all(WorkableClient().job_details(ctx, j).description for j in jobs)
    assert ctx.requests == 1                                    # the descriptions needed no request
    assert {j.company for j in jobs} == {"Larkspur Analytics"}


def test_list_jobs_unknown_board_404_propagates():
    ctx = make_ctx(lambda request: httpx.Response(404, text="Not Found"))
    with pytest.raises(httpx.HTTPStatusError) as caught:
        WorkableClient().list_jobs(ctx, "no-such-board", None)
    assert caught.value.response.status_code == 404
    assert ctx.requests == 1 and ctx.throttle is None


def test_list_jobs_429_is_recorded_as_a_throttle():
    ctx = make_ctx(lambda request: httpx.Response(429, text="Too Many Requests"))
    with pytest.raises(httpx.HTTPStatusError):
        WorkableClient().list_jobs(ctx, SLUG, None)
    assert ctx.throttle is not None and ctx.requests == 1


def test_list_jobs_empty_board():
    ctx = make_ctx(lambda request: httpx.Response(200, json={"name": "Larkspur Analytics", "description": None, "jobs": []}))
    assert WorkableClient().list_jobs(ctx, SLUG, None) == []
    assert ctx.requests == 1


def test_list_jobs_changed_answer_raises():
    ctx = make_ctx(lambda request: httpx.Response(200, json={"results": [], "total": 0}))
    with pytest.raises(ValueError):
        WorkableClient().list_jobs(ctx, SLUG, None)


# ---- board_slugs_in --------------------------------------------------------


@pytest.mark.parametrize(
    "text, expected",
    [
        ("Apply at https://apply.workable.com/acme-corp/", {"acme-corp"}),
        ("https://apply.workable.com/acme-corp/j/3F2A9C71B0/apply", {"acme-corp"}),
        ("see apply.workable.com/Acme and more", {"acme"}),                    # lower-cased, no scheme
        ("APPLY.WORKABLE.COM/ACME", {"acme"}),
        ("https://acme.workable.com", {"acme"}),                               # the old board address
        ("https://acme-labs.workable.com/jobs/123456", {"acme-labs"}),
        ("Our board: acme.workable.com.", {"acme"}),                           # a full stop ends the sentence
        ("https://apply.workable.com/api/v1/widget/accounts/acme?details=true", {"acme"}),
        ("https://apply.workable.com/api/v1/accounts/acme", {"acme"}),
        ("https://apply.workable.com/api/v3/accounts/acme/jobs", {"acme"}),
        ("https://www.workable.com/api/accounts/acme?details=true", {"acme"}),
        ("https://apply.workable.com/careers", {"careers"}),                   # Workable's own board
        ("(https://apply.workable.com/acme).", {"acme"}),
        ("<a href=\"https://apply.workable.com/acme/?utm=x&amp;y=2\">jobs</a>", {"acme"}),
        ("apply.workable.com/acme-, apply.workable.com/b2b", {"acme", "b2b"}),  # trailing dash is not part of a slug
        ("https://apply.workable.com/one/ and https://two.workable.com and apply.workable.com/one",
         {"one", "two"}),
    ],
)
def test_slugs_found_in_links(text, expected):
    assert board_slugs_in(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "",
        "We hire through Workable, see workable.com for details",
        "https://www.workable.com/careers",
        "https://www.workable.com/",
        "https://apply.workable.com/",
        "https://apply.workable.com/j/3F2A9C71B0",               # a job short link names no board
        "https://apply.workable.com/api/v1/widget/accounts/",
        "https://apply.workable.com/api",
        "https://jobs.workable.com/view/abc123/remote-engineer",  # Workable's job search site
        "https://resources.workable.com/job-descriptions",
        "https://help.workable.com/hc/en-us",
        "https://apply.workable.com/acme_corp",                   # underscore: not a slug
        "https://evil-apply.workable.com.example/acme",
        "https://apply.workable.com.evil.example/acme",
        "https://acme.workable.com.evil.example/",
        "https://x.acme.workable.com",                            # nested subdomain
        "mail it to the @acme.workable.com inbox",                # after an "@": mail, not a board
        "https://boards.greenhouse.io/acme and https://jobs.lever.co/acme",
        "apply workable com acme",
        "https://apply.workable.com/a",                           # too short
    ],
)
def test_no_slug_when_there_is_no_board_link(text):
    assert board_slugs_in(text) == set()


def test_none_like_text_is_safe():
    assert board_slugs_in(None) == set()          # type: ignore[arg-type]
    assert WorkableClient().board_slugs_in("apply.workable.com/acme") == {"acme"}
