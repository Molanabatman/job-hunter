"""Recruitee board client: parsing and slug finding (fixture is made up, in the live API's shape).
No network: list_jobs runs against an httpx mock transport."""

from __future__ import annotations

import copy
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest

from collector.sources.base import BoardClient, FetchContext
from collector.sources.boards import recruitee
from collector.sources.boards.recruitee import (
    CLIENT,
    RecruiteeClient,
    board_slugs_in,
    build_description,
    build_location,
    country_code,
    fill_description,
    parse_jobs,
    parse_recruitee_time,
    remote_flag,
    workplace,
)

FIXTURES = Path(__file__).parent / "fixtures"
SLUG = "orchardlane"


def load():
    return json.loads((FIXTURES / "recruitee_list.json").read_text(encoding="utf-8"))


def parsed(company="Orchard Lane"):
    return parse_jobs(load(), SLUG, company)


def filled(company="Orchard Lane"):
    """Parsed jobs with descriptions filled in, as the pipeline sees them after details."""
    return [fill_description(j) for j in parsed(company)]


def by_id(jobs):
    return {j.extra["job_id"]: j for j in jobs}


def offer(**fields):
    """One fixture offer with some fields replaced."""
    item = copy.deepcopy(load()["offers"][0])
    item.update(fields)
    return item


def make_ctx(handler):
    now = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)
    client = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True)
    return FetchContext(client, now, now - timedelta(hours=48), None, 30.0)


# ---- parsing ---------------------------------------------------------------


def test_client_is_exported_and_follows_the_interface():
    assert CLIENT is RecruiteeClient and issubclass(CLIENT, BoardClient)
    assert CLIENT.ats == "recruitee"
    assert recruitee.CLIENT is CLIENT


def test_every_offer_becomes_a_job():
    jobs = parsed()
    assert [j.title for j in jobs] == [
        "Senior Backend Engineer (Python)",
        "Customer Support Specialist",
        "Product Designer",
        "Field Operations Coordinator",
        "Growth Marketing Manager",
        "Data Analyst Intern",                  # spaces in the title tidied
    ]
    assert len({j.seen_key for j in jobs}) == 6


def test_list_defers_description_conversion():
    for job, item in zip(parsed(), load()["offers"], strict=True):
        assert job.description == "" and job.details_needed is True
        # only the two HTML fields are kept for fill_description, as raw strings
        assert job.extra["html"] == item["description"]
        assert job.extra["requirements_html"] == (item.get("requirements") or "")


def test_fill_description_gives_the_same_text_as_converting_in_the_list():
    for job, item in zip(parsed(), load()["offers"], strict=True):
        done = fill_description(job)
        assert done.description == build_description(item)       # what the list call used to set
        assert done.description and done.details_needed is False
        assert set(done.extra) == {"ats", "slug", "job_id", "country", "workplace"}


def test_job_details_makes_no_request():
    job = parsed()[0]
    assert RecruiteeClient().job_details(None, job) == fill_description(job)   # no context to call with
    ctx = make_ctx(lambda request: pytest.fail("job_details made a request"))
    assert RecruiteeClient().job_details(ctx, job).description and ctx.requests == 0


def test_fill_description_twice_is_harmless():
    job = fill_description(parsed()[0])
    again = RecruiteeClient().job_details(None, job)
    assert again == job and again.description and again.details_needed is False


def test_remote_offer_fields():
    job = by_id(filled())["4100001"]
    assert job.source == "ats"
    assert job.source_id == "recruitee:orchardlane:4100001"
    assert job.seen_key == "ats:recruitee:orchardlane:4100001"
    assert job.extra == {
        "ats": "recruitee", "slug": SLUG, "job_id": "4100001", "country": "DE", "workplace": "remote",
    }
    # the board's own page, on the company's careers domain
    assert job.url == "https://careers.orchardlane.example/o/senior-backend-engineer-python"
    assert job.apply_url == job.url + "/c/new"
    assert job.company == "Orchard Lane"
    assert job.location == "Remote job, Berlin, Germany"   # the country of a remote job survives
    assert job.is_remote is True
    assert job.employment_type == "fulltime_permanent"
    assert job.posted_at == datetime(2026, 12, 13, 9, 15, 30, tzinfo=timezone.utc)   # published_at, not created_at
    assert job.posted_at.tzinfo is not None
    assert job.free_text is False and job.details_needed is False


def test_description_is_plain_text_with_the_requirements_after_it():
    text = by_id(filled())["4100001"].description
    order = [
        "About Orchard Lane Software",
        "scheduling tools for community orchards & farm co-ops",   # entity decoded
        "What you\u2019ll do",
        "- Design and ship API endpoints",
        "- Keep the nightly sync fast & reliable",
        "Write to us (jobs@example.com)",                            # mailto target kept
        "- 5+ years of Python",                                      # requirements come last
        "- Comfortable working across time zones (UTC+1 to UTC+3)",  # &nbsp; is a plain space
    ]
    positions = [text.index(piece) for piece in order]
    assert positions == sorted(positions)
    assert "<" not in text and "&nbsp;" not in text and "&amp;" not in text and "\xa0" not in text
    assert "\n\n\n" not in text
    assert text.count("About Orchard Lane Software") == 1        # translations are not read twice


def test_empty_or_missing_requirements_add_nothing():
    jobs = by_id(filled())
    assert jobs["4100002"].description == (
        "Help orchard owners get the most out of their bookings.\n\nThis is a fully remote role."
    )
    assert jobs["4100006"].description == "Turn booking data into weekly reports."   # requirements null
    assert build_description({}) == ""
    assert build_description({"description": 7, "requirements": ["<p>x</p>"]}) == ""
    assert build_description({"description": "", "requirements": "<p>Only this</p>"}) == "Only this"


def test_remote_offer_open_in_several_countries_has_no_single_country():
    job = by_id(parsed())["4100002"]
    assert job.is_remote is True
    assert job.extra["workplace"] == "remote"
    assert job.extra["country"] is None          # PT, ES and AE: the top-level "PT" is only the first
    assert job.location == "Remote job, Portugal, Spain, Dubai, United Arab Emirates"
    assert job.posted_at == datetime(2026, 12, 12, 9, 30, tzinfo=timezone.utc)   # ISO also accepted
    assert job.url == "https://orchardlane.recruitee.com/o/customer-support-specialist"


def test_hybrid_offer_in_two_cities_of_one_country():
    job = by_id(filled())["4100003"]
    assert job.is_remote is None                 # hybrid: unsure
    assert job.extra["workplace"] == "hybrid"
    assert job.extra["country"] == "NL"          # "NL" and "nl" agree
    assert job.location == "Amsterdam, Noord-Holland, Netherlands, Utrecht, Netherlands"
    assert job.employment_type == "parttime_fixed_term"
    assert job.description == "Shape how growers plan their season.\n\nA portfolio of shipped work."


def test_onsite_offer_and_accented_place_names_are_not_repeated():
    job = by_id(filled())["4100004"]
    assert job.is_remote is False
    assert job.extra["workplace"] == "onsite"
    assert job.extra["country"] == "TR"
    assert job.location == "İstanbul, İstanbul, Türkiye"   # "Istanbul" entry is the same place
    assert job.employment_type == "contract"
    assert job.description.endswith("- A driving licence")


def test_remote_and_hybrid_together_is_unsure():
    job = by_id(parsed())["4100005"]
    assert job.extra["workplace"] is None
    assert job.is_remote is None
    assert job.extra["country"] == "PL"
    assert job.location == "Remote job, Poland, Remote"       # entry already names its country


def test_no_flags_no_links_no_time_no_type():
    job = by_id(parsed())["4100006"]
    assert job.extra["workplace"] is None and job.is_remote is None
    assert job.url == "https://orchardlane.recruitee.com/o/data-analyst-intern"   # built from the offer slug
    assert job.apply_url is None
    assert job.posted_at is None
    assert job.employment_type is None
    assert job.location == "Mexico, Ciudad de México, Mexico"   # "Mexico City" (city "Mexico") already named
    assert job.extra["country"] == "MX"


def test_company_falls_back_to_the_board_name_then_the_slug():
    assert {j.company for j in parsed(company=None)} == {"Orchard Lane Software"}
    assert {j.company for j in parsed(company="")} == {"Orchard Lane Software"}
    nameless = [offer(company_name=None), offer(id=2, company_name="  ")]
    assert {j.company for j in parse_jobs({"offers": nameless}, SLUG, None)} == {SLUG}


def test_internal_fields_are_never_copied():
    for job in parsed() + filled():                                  # before and after the details step
        everything = " ".join(
            str(v) for v in (job.url, job.title, job.company, job.location, job.description,
                             job.apply_url, job.employment_type, job.extra)
        )
        assert "Mira" not in everything and "Tomek" not in everything   # tags hold recruiter names
        assert "orchardlane.example.com" not in everything              # mailbox_email
        assert "Which orchard tool" not in everything                   # open_questions
        kept = {"html", "requirements_html"} if job.details_needed else set()
        assert set(job.extra) == {"ats", "slug", "job_id", "country", "workplace"} | kept


@pytest.mark.parametrize(
    "flags, expected",
    [
        ({"remote": True, "hybrid": False, "on_site": False}, "remote"),
        ({"remote": False, "hybrid": True, "on_site": False}, "hybrid"),
        ({"remote": False, "hybrid": False, "on_site": True}, "onsite"),
        ({"remote": False, "hybrid": False, "on_site": False}, None),
        ({"remote": True, "hybrid": True, "on_site": False}, None),       # seen live
        ({"remote": False, "hybrid": True, "on_site": True}, None),       # seen live
        ({"remote": True, "hybrid": True, "on_site": True}, None),
        ({}, None),
        ({"remote": "true", "hybrid": 1, "on_site": None}, None),         # only real booleans count
    ],
)
def test_workplace_rules(flags, expected):
    assert workplace(flags) == expected
    assert remote_flag(expected) is {"remote": True, "onsite": False}.get(expected)


def test_remote_flag_rules():
    assert remote_flag("remote") is True
    assert remote_flag("onsite") is False
    assert remote_flag("hybrid") is None
    assert remote_flag(None) is None


@pytest.mark.parametrize(
    "item, expected",
    [
        ({"country_code": "DE", "locations": [{"country_code": "DE"}]}, "DE"),
        ({"country_code": "de"}, "DE"),
        ({"country_code": None, "locations": [{"country_code": "PL"}]}, "PL"),
        ({"country_code": "PT", "locations": [{"country_code": "PT"}, {"country_code": "ES"}]}, None),
        ({"country_code": "DEU"}, None),                                  # not alpha-2
        ({"country_code": " gb ", "locations": [{"country_code": ""}, None, "x"]}, "GB"),
        ({"country_code": 49, "locations": "DE"}, None),
        ({}, None),
    ],
)
def test_country_code_rules(item, expected):
    assert country_code(item) == expected


def test_location_rules_and_odd_data():
    # no display text and no entries: the top-level place fields
    assert build_location({"city": "Lisbon", "state_name": "Lisboa", "country": "Portugal"}) == "Lisbon, Lisboa, Portugal"
    assert build_location({"city": "Oslo", "country": "Oslo"}) == "Oslo"
    # entries with only a country, odd entries and a non-list are tolerated
    assert build_location({"location": "Remote job", "locations": [{"country": "Chile"}, None, 5, {}]}) == "Remote job, Chile"
    assert build_location({"location": "Remote job", "locations": "Chile"}) == "Remote job"
    assert build_location({"location": None, "locations": [{"name": "York", "country": "United Kingdom"}]}) == "York, United Kingdom"
    # a whole-word match only: York is not New York
    assert build_location({"location": "New York, NY, United States",
                           "locations": [{"name": "York", "city": "York", "country": "United Kingdom"}]}) == (
        "New York, NY, United States, York, United Kingdom")
    # the same city in another country is a different place
    assert build_location({"location": "London, England, United Kingdom",
                           "locations": [{"name": "London", "city": "London", "country": "Canada"}]}) == (
        "London, England, United Kingdom, London, Canada")
    assert build_location({}) is None


@pytest.mark.parametrize(
    "value, expected",
    [
        ("2026-12-15 10:26:39 UTC", datetime(2026, 12, 15, 10, 26, 39, tzinfo=timezone.utc)),
        ("2026-12-15 10:26:39 utc", datetime(2026, 12, 15, 10, 26, 39, tzinfo=timezone.utc)),
        ("2026-12-15T10:26:39Z", datetime(2026, 12, 15, 10, 26, 39, tzinfo=timezone.utc)),
        ("2026-12-15T12:26:39+02:00", datetime(2026, 12, 15, 10, 26, 39, tzinfo=timezone.utc)),
        (None, None),
        ("", None),
        ("not a time", None),
        (True, None),
        ({"at": "2026-12-15"}, None),
    ],
)
def test_time_parsing(value, expected):
    assert parse_recruitee_time(value) == expected


def test_malformed_offers_are_skipped_and_odd_fields_tolerated():
    odd = offer(
        id="4100099", title="Odd Offer", careers_url="careers.orchardlane.example/o/odd", careers_apply_url=17,
        slug=None, location=None, locations=None, city=None, state_name=None, country=None, country_code=None,
        remote=None, hybrid=None, on_site=None, published_at="soon", employment_type_code=["x"],
        description=None, requirements=None, company_name=None,
    )
    payload = {
        "offers": [
            offer(id=None),                     # no id
            offer(id=True),                     # a boolean is not an id
            offer(id={"n": 1}),
            offer(id="  "),
            offer(title=" "),                   # no title
            offer(title=None),
            offer(status="closed"),             # not published
            "junk",
            None,
            odd,
        ]
    }
    jobs = parse_jobs(payload, SLUG, None)
    assert len(jobs) == 1
    job = fill_description(jobs[0])
    assert job.source_id == "recruitee:orchardlane:4100099"
    assert job.url == "https://orchardlane.recruitee.com/"   # not a link, no offer slug: the board page
    assert job.apply_url is None
    assert job.location is None and job.posted_at is None and job.employment_type is None
    assert job.is_remote is None and job.description == ""
    assert job.company == SLUG
    assert job.extra == {"ats": "recruitee", "slug": SLUG, "job_id": "4100099", "country": None, "workplace": None}


def test_status_published_in_any_case_or_missing_is_kept():
    jobs = parse_jobs({"offers": [offer(id=1, status="Published"), offer(id=2, status=None), offer(id=3, status="")]}, SLUG, None)
    assert [j.extra["job_id"] for j in jobs] == ["1", "2", "3"]


def test_empty_board_is_an_empty_list():
    assert parse_jobs({"offers": []}, SLUG, None) == []


@pytest.mark.parametrize(
    "payload",
    [{"error": "Not Found"}, [], None, "{}", {"offers": None}, {"offers": {}}, {"jobs": []}],
)
def test_error_shaped_answers_raise(payload):
    with pytest.raises(ValueError):
        parse_jobs(payload, SLUG, None)


# ---- fetching (mock transport, no network) ---------------------------------


def test_list_jobs_makes_one_request_to_the_offers_api():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=load())

    ctx = make_ctx(handler)
    jobs = RecruiteeClient().list_jobs(ctx, SLUG, "Orchard Lane")
    assert len(jobs) == 6
    assert ctx.requests == 1 and len(seen) == 1
    assert str(seen[0].url) == "https://orchardlane.recruitee.com/api/offers/"
    assert all(j.details_needed is True and j.description == "" for j in jobs)
    assert all(RecruiteeClient().job_details(ctx, j).description for j in jobs)
    assert ctx.requests == 1                                    # the descriptions needed no request
    assert {j.company for j in jobs} == {"Orchard Lane"}


def test_list_jobs_reads_the_host_in_lower_case():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"offers": []})

    assert RecruiteeClient().list_jobs(make_ctx(handler), "OrchardLane", None) == []
    assert seen[0].url.host == "orchardlane.recruitee.com"


def test_list_jobs_404_propagates():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(404, json={"error": "Not Found"})

    ctx = make_ctx(handler)
    with pytest.raises(httpx.HTTPStatusError) as caught:
        RecruiteeClient().list_jobs(ctx, "no-such-board", None)
    assert caught.value.response.status_code == 404
    assert ctx.requests == 1 and len(seen) == 1


def test_list_jobs_empty_board():
    ctx = make_ctx(lambda request: httpx.Response(200, json={"offers": []}))
    assert RecruiteeClient().list_jobs(ctx, SLUG, None) == []
    assert ctx.requests == 1


@pytest.mark.parametrize(
    "slug",
    ["", "evil.example#", "acme.recruitee.com", "acme/x", "-acme", "acme-", "ac me", "a" * 64, None],
)
def test_list_jobs_refuses_a_slug_that_is_not_a_host_label(slug):
    seen = []
    ctx = make_ctx(lambda request: seen.append(request) or httpx.Response(200, json={"offers": []}))
    with pytest.raises(ValueError):
        RecruiteeClient().list_jobs(ctx, slug, None)
    assert seen == [] and ctx.requests == 0


# ---- board_slugs_in --------------------------------------------------------


@pytest.mark.parametrize(
    "text, expected",
    [
        ("Apply at https://acme.recruitee.com/o/senior-backend-engineer", {"acme"}),
        ("https://acme-labs.recruitee.com/o/designer/c/new?source=hn", {"acme-labs"}),
        ("see acme.recruitee.com for open roles", {"acme"}),              # no scheme
        ("HTTPS://ACME.RECRUITEE.COM/", {"acme"}),                        # lower-cased
        ("https://acme.recruitee.com/api/offers/", {"acme"}),
        ("(https://acme.recruitee.com).", {"acme"}),                      # punctuation after the link
        ("We're hiring: acme.recruitee.com.", {"acme"}),                  # a full stop ends the sentence
        ("<a href=\"https://acme.recruitee.com/o/x?a=1&amp;b=2\">jobs</a>", {"acme"}),
        ("https://acme.recruitee.com:443/o/x", {"acme"}),
        ("acme.recruitee.com and https://beta9.recruitee.com/o/x and acme.recruitee.com/o/y", {"acme", "beta9"}),
        ("acme.recruitee.com\nAcme.Recruitee.com", {"acme"}),
        ("https://hiring.recruitee.com/o/x", {"hiring"}),                 # a real board's slug
    ],
)
def test_slugs_found_in_links(text, expected):
    assert board_slugs_in(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "",
        "We use Recruitee for hiring, see recruitee.com for details",
        "https://recruitee.com/pricing",
        "https://www.recruitee.com/blog",
        "https://app.recruitee.com/#/offers",
        "https://api.recruitee.com/c/12345/offers",
        "https://docs.recruitee.com/reference/offers",
        "https://support.recruitee.com/en/articles/1",
        "https://help.recruitee.com and https://blog.recruitee.com",
        "https://yourcompany.recruitee.com/api/offers/",                   # docs placeholder
        "https://www.acme.recruitee.com/o/x",                              # not a board host
        "https://acme.recruitee.com.evil.example/o/x",                     # host continues
        "https://acme.recruitee.company/o/x",
        "https://evilrecruitee.com/acme",
        "https://acme-.recruitee.com/o/x",                                 # not a valid label
        "https://careers.acme.example/o/backend-engineer",                 # custom domain: not recognisable
        "https://boards.greenhouse.io/acme and https://jobs.lever.co/acme and https://jobs.ashbyhq.com/acme",
        "acme recruitee com",
    ],
)
def test_no_slug_when_there_is_no_board_link(text):
    assert board_slugs_in(text) == set()


def test_none_like_text_is_safe():
    assert board_slugs_in(None) == set()          # type: ignore[arg-type]
    assert RecruiteeClient().board_slugs_in("acme.recruitee.com") == {"acme"}


def test_an_offer_with_thousands_of_places_is_read_quickly():
    """One live board listed thousands of places on every offer and took minutes to read."""
    import time

    places = [{"name": f"Town {n}", "city": f"Town {n}", "country": "United Kingdom"} for n in range(4000)]
    offers = [{"location": "Remote job", "locations": places} for _ in range(40)]
    started = time.monotonic()
    texts = [recruitee.build_location(offer) for offer in offers]
    assert time.monotonic() - started < 2.0
    assert texts[0].startswith("Remote job, Town 0, United Kingdom, Town 1")
    assert texts[0].count("Town") == recruitee.MAX_LOCATIONS
