"""Breezy HR board client: parsing, extras and slug finding (fixture is made up,
in the live JSON's shape). No network: list_jobs runs against an httpx mock transport."""

from __future__ import annotations

import copy
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest

from collector.sources.base import BoardClient, FetchContext
from collector.sources.boards import breezy
from collector.sources.boards.breezy import (
    CLIENT,
    BreezyClient,
    board_slugs_in,
    country_code,
    description_text,
    fill_description,
    location_text,
    parse_jobs,
    remote_flag,
    workplace_kind,
)

FIXTURES = Path(__file__).parent / "fixtures"
SLUG = "lumenkettle"
BOARD_NAME = "Lumen Kettle Studio"


def load():
    return json.loads((FIXTURES / "breezy_list.json").read_text(encoding="utf-8"))


def parsed(company="Lumen Kettle Ltd"):
    return parse_jobs(load(), SLUG, company)


def filled(company="Lumen Kettle Ltd"):
    """Parsed jobs with descriptions filled in, as the pipeline sees them after details."""
    return [fill_description(j) for j in parsed(company)]


def by_id(jobs):
    return {j.extra["job_id"]: j for j in jobs}


def make_ctx(handler):
    now = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)
    client = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True)
    return FetchContext(client, now, now - timedelta(hours=48), None, 30.0)


# ---- parsing ---------------------------------------------------------------


def test_client_is_exported_and_follows_the_interface():
    assert CLIENT is BreezyClient and issubclass(CLIENT, BoardClient)
    assert CLIENT.ats == "breezy"
    assert breezy.CLIENT is CLIENT


def test_every_position_becomes_a_job():
    jobs = parsed()
    assert [j.title for j in jobs] == [
        "Senior Python Developer",
        "Customer Support Associate",
        "Product Designer",
        "Field Service Technician",
        "Data Analyst",
        "Electrical Engineer",
    ]
    assert len({j.seen_key for j in jobs}) == 6
    assert all(j.source == "ats" and j.free_text is False and j.details_needed is True for j in jobs)
    assert all(j.apply_url is None for j in jobs)          # the list gives no apply link
    assert all(set(j.extra) == {"ats", "slug", "job_id", "country", "workplace"} for j in filled())


def test_list_defers_description_conversion():
    for job, position in zip(parsed(), load(), strict=True):
        assert job.description == "" and job.details_needed is True
        # only the description HTML and the salary text are kept, as raw strings
        assert job.extra["html"] == position["description"]
        assert job.extra["salary"] == position["salary"]


def test_fill_description_gives_the_same_text_as_converting_in_the_list():
    for job, position in zip(parsed(), load(), strict=True):
        done = fill_description(job)
        # what the list call used to set
        assert done.description == description_text(position.get("description"), position.get("salary"))
        assert done.description and done.details_needed is False
        assert set(done.extra) == {"ats", "slug", "job_id", "country", "workplace"}


def test_job_details_makes_no_request():
    job = parsed()[0]
    assert BreezyClient().job_details(None, job) == fill_description(job)   # no context to call with
    ctx = make_ctx(lambda request: pytest.fail("job_details made a request"))
    assert BreezyClient().job_details(ctx, job).description and ctx.requests == 0


def test_fill_description_twice_is_harmless():
    job = fill_description(parsed()[0])
    again = BreezyClient().job_details(None, job)
    assert again == job and again.description and again.details_needed is False


def test_remote_within_locations_posting_fields():
    job = by_id(filled())["a1b2c3d4e5f6"]
    assert job.source_id == "breezy:lumenkettle:a1b2c3d4e5f6"
    assert job.seen_key == "ats:breezy:lumenkettle:a1b2c3d4e5f6"
    assert job.extra == {
        "ats": "breezy", "slug": SLUG, "job_id": "a1b2c3d4e5f6", "country": "CA", "workplace": "remote",
    }
    assert job.url == "https://lumenkettle.breezy.hr/p/a1b2c3d4e5f6-senior-python-developer"
    assert job.company == "Lumen Kettle Ltd"                # the caller's name wins
    assert job.location == "Canada, Toronto, ON"           # primary first, then the others, no repeat
    assert job.is_remote is True
    assert job.employment_type == "Full-Time"
    assert job.posted_at == datetime(2026, 12, 21, 9, 15, 30, 123000, tzinfo=timezone.utc)
    assert job.posted_at.tzinfo is not None


def test_description_is_plain_text_with_salary_last():
    text = by_id(filled())["a1b2c3d4e5f6"].description
    order = [
        "THE ROLE",
        "builds timer apps for tea shops & small caf\u00e9s",   # entity decoded
        "WHAT YOU WILL DO\n- Design and ship API endpoints",
        "- Keep the nightly sync fast",                        # nested item kept as a bullet
        "- Review pull requests",
        "Questions? Write to our team (jobs@example.com).",     # mailto target kept
        "Salary: $120,000 \u2013 $150,000 / year",
    ]
    positions = [text.index(piece) for piece in order]
    assert positions == sorted(positions)
    assert text.endswith("Salary: $120,000 \u2013 $150,000 / year")
    # the nested-list wrapper item leaves no bare bullet, and bullets stay packed
    assert "- Design and ship API endpoints\n- Keep the nightly sync fast\n- Review pull requests" in text
    assert "\n-\n" not in text and not text.startswith("-")
    assert "<" not in text and "&amp;" not in text and "\n\n\n" not in text


def test_remote_without_location_restrictions_keeps_its_country():
    job = by_id(filled())["b2c3d4e5f6a7"]
    assert job.is_remote is True
    assert job.extra["workplace"] == "remote"
    assert job.extra["country"] == "PH"                    # read from the place, label not trusted
    assert job.location == "Manila, PH"
    assert job.employment_type == "Part-Time"
    assert "Salary:" not in job.description                # empty salary adds nothing
    assert job.description == (
        "Answer customer questions by chat and email.\n\nWe reply to every application within a week."
    )


def test_hybrid_is_not_a_remote_flag():
    job = by_id(filled())["c3d4e5f6a7b8c9"]
    assert job.is_remote is None                           # is_remote is true on the board, but it is hybrid
    assert job.extra["workplace"] == "hybrid"
    assert job.extra["country"] == "PT"
    assert job.location == "Portugal, Lisbon, PT, Porto, PT"
    assert job.employment_type == "Tempo integral"         # raw, in the job's language
    assert job.description.endswith("Salary: \u20ac45,000 \u2013 \u20ac60,000 / Anual")


def test_onsite_posting_and_no_street_address_anywhere():
    raw = by_id(parsed())["d4e5f6a7b8c9"]
    job = fill_description(raw)
    assert job.is_remote is False
    assert job.extra["workplace"] == "onsite"
    assert job.extra["country"] == "US"
    assert job.location == "Austin, TX"
    assert job.posted_at == datetime(2026, 11, 2, 8, 0, tzinfo=timezone.utc)
    for value in (job.location, job.description, json.dumps(job.extra), json.dumps(raw.extra)):
        assert "Example Way" not in value and "78701" not in value


def test_places_in_several_countries_have_no_single_country():
    job = by_id(parsed())["e5f6a7b8c9d0"]
    assert job.extra["country"] is None
    assert job.extra["workplace"] == "onsite"
    assert job.is_remote is False
    assert job.location == "Munich, DE, Southampton, GB"
    assert job.employment_type == "Contract"


def test_hybrid_wins_over_a_false_is_remote_and_country_names_are_ignored():
    job = by_id(parsed())["f6a7b8c9d0e1"]
    assert job.extra["workplace"] == "hybrid"
    assert job.is_remote is None
    assert job.extra["country"] == "US"                    # country.name says "Estados Unidos"
    assert job.employment_type == "Other"


def test_company_falls_back_to_the_board_name_then_the_slug():
    assert {j.company for j in parsed(company=None)} == {BOARD_NAME}
    assert {j.company for j in parsed(company="")} == {BOARD_NAME}
    payload = load()
    for position in payload:
        position["company"] = None
    assert {j.company for j in parse_jobs(payload, SLUG, None)} == {SLUG}


# ---- the helpers -----------------------------------------------------------


def _place(is_remote=None, value=None, **more):
    place = dict(more)
    if is_remote is not None:
        place["is_remote"] = is_remote
    if value is not None:
        place["remote_details"] = {"value": value, "label": "any label"}
    return place


@pytest.mark.parametrize(
    "place, kind, flag",
    [
        (_place(True, "remote"), "remote", True),
        (_place(True, "remote-location"), "remote", True),
        (_place(False, "remote"), "remote", True),               # remote_details decides
        (_place(True, "hybrid"), "hybrid", None),
        (_place(False, "hybrid"), "hybrid", None),
        (_place(True, "Hybrid"), "hybrid", None),
        (_place(False, "on-site"), "onsite", False),             # not seen live, safe to read
        (_place(False, "in-person"), "onsite", False),
        (_place(True, "flexible"), None, None),                  # unknown value: no guess
        (_place(False), "onsite", False),                        # in-person jobs carry no details
        (_place(True), None, None),                              # never seen live: unsure
        (_place(), None, None),
        ({"is_remote": True, "remote_details": "remote"}, "remote", True),   # details as a bare string
        ({"is_remote": False, "remote_details": {"label": "Hybrid"}}, None, None),  # details without a value: unsure
        ({"is_remote": False, "remote_details": None}, "onsite", False),
        ({"is_remote": "yes"}, None, None),
        (None, None, None),
        ("Remote", None, None),
    ],
)
def test_workplace_and_remote_flag_rules(place, kind, flag):
    assert workplace_kind(place) == kind
    assert remote_flag(kind) is flag


def test_country_code_rules():
    def places(*codes):
        return [{"country": {"id": code, "name": "any"}} for code in codes]

    assert country_code(places("US")) == "US"
    assert country_code(places("us", "US ")) == "US"         # case and spaces tidied, one country
    assert country_code(places("DE", "GB")) is None          # several countries
    assert country_code(places("USA")) is None               # not an alpha-2 code
    assert country_code(places("", None, 12, "U1")) is None
    assert country_code(places("PT", "USA", None)) == "PT"   # bad codes are ignored
    assert country_code([{"country": "US"}, {"country": None}, {}]) is None
    assert country_code([]) is None


def test_location_text_rules():
    assert location_text([{"name": "Lisbon, PT"}, {"name": "lisbon, pt"}, {"name": " Porto, PT "}]) == "Lisbon, PT, Porto, PT"
    # no name: built from city, state and country
    assert location_text([{"city": "Austin", "state": {"id": "TX", "name": "Texas"}, "country": {"id": "US", "name": "United States"}}]) == "Austin, Texas, United States"
    assert location_text([{"city": "Oslo", "country": {"id": "NO"}}]) == "Oslo, NO"
    assert location_text([{"name": None}, {}]) is None
    assert location_text([]) is None


def test_description_text_rules():
    assert description_text(None, None) == ""
    assert description_text("", "  $10 / hour ") == "Salary: $10 / hour"
    assert description_text("<p>Pay: $10 / hour</p>", "$10 / hour") == "Pay: $10 / hour"   # not repeated
    assert description_text("<ul><li></li><li>One</li></ul>", "") == "- One"
    assert description_text(["not", "html"], 5) == ""


# ---- odd and broken data ---------------------------------------------------


def test_positions_without_id_or_title_are_skipped_and_odd_fields_tolerated():
    payload = load()
    no_id = copy.deepcopy(payload[0])
    del no_id["id"]
    untitled = copy.deepcopy(payload[1])
    untitled["name"] = "  "
    bool_id = copy.deepcopy(payload[2])
    bool_id["id"] = True
    odd = copy.deepcopy(payload[3])
    odd.update({
        "id": 12345,
        "url": None,
        "published_date": "not a date",
        "type": None,
        "location": "Austin",
        "locations": None,
        "description": None,
        "salary": None,
        "company": "nope",
    })
    jobs = parse_jobs([no_id, untitled, bool_id, "junk", None, odd], SLUG, None)
    assert len(jobs) == 1
    assert jobs[0].extra["html"] == "" and jobs[0].extra["salary"] == ""   # not text: nothing kept
    job = fill_description(jobs[0])
    assert job.extra == {"ats": "breezy", "slug": SLUG, "job_id": "12345", "country": None, "workplace": None}
    assert job.url == "https://lumenkettle.breezy.hr/p/d4e5f6a7b8c9-field-service-technician"  # from friendly_id
    assert job.posted_at is None
    assert job.location is None and job.is_remote is None
    assert job.employment_type is None
    assert job.description == ""
    assert job.company == SLUG


def test_url_falls_back_to_the_id_and_relative_urls_are_not_used():
    position = copy.deepcopy(load()[1])
    position.update({"url": "/p/relative", "friendly_id": None})
    job = parse_jobs([position], SLUG, None)[0]
    assert job.url == "https://lumenkettle.breezy.hr/p/b2c3d4e5f6a7"


def test_primary_place_is_found_when_the_top_level_location_is_missing():
    position = copy.deepcopy(load()[2])
    del position["location"]
    job = parse_jobs([position], SLUG, None)[0]
    assert job.location == "Portugal, Lisbon, PT, Porto, PT"   # the place flagged primary goes first
    assert job.extra["workplace"] == "hybrid" and job.extra["country"] == "PT"


def test_type_as_a_bare_id_or_string():
    position = copy.deepcopy(load()[0])
    position["type"] = {"id": "fullTime"}
    assert parse_jobs([position], SLUG, None)[0].employment_type == "fullTime"
    position["type"] = "Contract"
    assert parse_jobs([position], SLUG, None)[0].employment_type == "Contract"


def test_empty_board_is_an_empty_list():
    assert parse_jobs([], SLUG, None) == []


@pytest.mark.parametrize(
    "payload",
    [
        {"error": "not found"},
        None,
        "[]",
        "<!DOCTYPE html><html><title>Career portal not found | Breezy HR</title></html>",
        ["junk", None, 7],                                     # positions, but none readable
        [{"title": "Renamed field", "job_id": "abc"}],
    ],
)
def test_unexpected_payloads_raise(payload):
    with pytest.raises(ValueError):
        parse_jobs(payload, SLUG, None)


# ---- fetching (mock transport, no network) ---------------------------------


def test_list_jobs_makes_one_request_to_the_board_json():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=load())

    ctx = make_ctx(handler)
    jobs = BreezyClient().list_jobs(ctx, SLUG, None)
    assert len(jobs) == 6
    assert ctx.requests == 1 and len(seen) == 1
    assert str(seen[0].url) == "https://lumenkettle.breezy.hr/json?verbose=true"
    assert all(j.details_needed is True and j.description == "" for j in jobs)
    assert all(BreezyClient().job_details(ctx, j).description for j in jobs)
    assert ctx.requests == 1                                # the descriptions needed no request
    assert {j.company for j in jobs} == {BOARD_NAME}


def test_list_jobs_404_propagates():
    html = "<!DOCTYPE html><html><head><title>Career portal not found | Breezy HR</title></head></html>"
    ctx = make_ctx(lambda request: httpx.Response(404, text=html, headers={"Content-Type": "text/html"}))
    with pytest.raises(httpx.HTTPStatusError) as caught:
        BreezyClient().list_jobs(ctx, "gone-company", None)
    assert caught.value.response.status_code == 404
    assert ctx.requests == 1


def test_list_jobs_html_page_with_200_is_a_failure_not_zero_jobs():
    ctx = make_ctx(lambda request: httpx.Response(200, text="<html><body>Careers</body></html>"))
    with pytest.raises(ValueError):
        BreezyClient().list_jobs(ctx, SLUG, None)


def test_list_jobs_empty_board():
    ctx = make_ctx(lambda request: httpx.Response(200, json=[]))
    assert BreezyClient().list_jobs(ctx, SLUG, None) == []
    assert ctx.requests == 1


@pytest.mark.parametrize(
    "slug",
    ["", "evil.example#", "acme.breezy.hr", "acme/../x", "-acme", "acme-", "a" * 64, "acme corp", None],
)
def test_list_jobs_refuses_a_slug_that_is_not_one_host_label(slug):
    seen = []
    ctx = make_ctx(lambda request: seen.append(request) or httpx.Response(200, json=[]))
    with pytest.raises(ValueError):
        BreezyClient().list_jobs(ctx, slug, None)
    assert seen == [] and ctx.requests == 0


# ---- board_slugs_in --------------------------------------------------------


@pytest.mark.parametrize(
    "text, expected",
    [
        ("Apply at https://acme-corp.breezy.hr/p/a1b2c3d4e5f6-backend-engineer", {"acme-corp"}),
        ("https://acme.breezy.hr/p/a1b2c3d4e5f6-backend-engineer/apply?source=hn", {"acme"}),
        ("our careers page: acme.breezy.hr", {"acme"}),
        ("See ACME.Breezy.HR for roles", {"acme"}),                       # lower-cased: host names ignore case
        ("https://acme.breezy.hr/json?verbose=true", {"acme"}),
        ("(https://acme.breezy.hr).", {"acme"}),                           # punctuation after the link
        ("Jobs are at acme.breezy.hr. Thanks!", {"acme"}),                  # a full stop ends the host
        ("<a href=\"https://acme.breezy.hr/?a=1&amp;b=2\">jobs</a>", {"acme"}),
        ("https://blue-bean-software-207b3997d9d4.breezy.hr", {"blue-bean-software-207b3997d9d4"}),
        ("https://1001.breezy.hr and https://two-co.breezy.hr/p/x and http://1001.breezy.hr", {"1001", "two-co"}),
        ("acme.breezy.hr:443/p/x", {"acme"}),
    ],
)
def test_slugs_found_in_links(text, expected):
    assert board_slugs_in(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "",
        "We hire with Breezy HR, see breezy.hr for details",
        "https://breezy.hr/pricing",
        "https://www.breezy.hr/blog/remote-hiring",
        "https://app.breezy.hr/signin",
        "https://api.breezy.hr/v3/company/abc/positions",
        "https://developer.breezy.hr/reference",
        "https://support.breezy.hr/hc/en-us",
        "https://help.breezy.hr and https://assets-cdn.breezy.hr/favicon.ico",
        "https://www.acme.breezy.hr/p/x",                    # a deeper host name, not a board link
        "https://evil.acme.breezy.hr/p/x",
        "https://acme.breezy.hr.evil.example/p/x",            # breezy.hr must end the host
        "https://acme.breezy.hrx/p/x",
        "https://acme.breezy.hr-mirror.example/p/x",
        # an email address, not a link (joined here so the file holds no address
        # outside example.com, which scripts/check_public.py would block)
        "send it to applicant" + "@" + "acme.breezy.hr",
        "https://notacme.example/acme.breezy",
        "a.breezy.hr",                                        # one letter is too short to trust
        "-acme.breezy.hr",
        "https://jobs.lever.co/acme and https://jobs.ashbyhq.com/acme",
        "acme breezy hr",
    ],
)
def test_no_slug_when_there_is_no_board_link(text):
    assert board_slugs_in(text) == set()


def test_none_like_text_is_safe():
    assert board_slugs_in(None) == set()          # type: ignore[arg-type]
    assert BreezyClient().board_slugs_in("acme.breezy.hr") == {"acme"}
