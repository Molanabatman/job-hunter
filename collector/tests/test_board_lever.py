"""Lever board client: parsing and slug finding (fixture is made up, in the live API's shape).
No network: list_jobs runs against an httpx mock transport."""

from __future__ import annotations

import copy
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest

from collector.sources.base import BoardClient, FetchContext, RawJob
from collector.sources.boards import lever
from collector.sources.boards.lever import (
    CLIENT,
    RAW_KEYS,
    LeverClient,
    board_slugs_in,
    build_description,
    country_of,
    fill_description,
    location_text,
    parse_jobs,
    remote_flag,
    workplace_of,
)

FIXTURES = Path(__file__).parent / "fixtures"
SLUG = "orchardlane"
ID1 = "6f1d2a84-0b3c-4c53-9a77-1e5d0c9b7a01"
ID2 = "0a9b8c77-52de-4e1f-8f3a-77d2b6c4e002"
ID3 = "c3e5f6a1-9d40-4b2e-a1c8-5b0e7d3f9003"
ID4 = "d4f7a8b2-6e51-4c3d-b2d9-6c1f8e4a0004"
ID5 = "e5a8b9c3-7f62-4d4e-83ea-7d2a9f5b1005"
FIVE_KEYS = ["ats", "slug", "job_id", "country", "workplace"]


def load():
    return json.loads((FIXTURES / "lever_list.json").read_text(encoding="utf-8"))


def listed(company="Orchard Lane Software"):
    """Jobs as list_jobs gives them: no description yet."""
    return parse_jobs(load(), SLUG, company)


def parsed(company="Orchard Lane Software"):
    """Jobs with descriptions filled in, as the pipeline sees them after details."""
    return [fill_description(j) for j in listed(company)]


def by_id(jobs):
    return {j.extra["job_id"]: j for j in jobs}


def make_ctx(handler):
    now = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)
    client = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True)
    return FetchContext(client, now, now - timedelta(hours=48), None, 30.0)


# ---- parsing ---------------------------------------------------------------


def test_client_is_exported_and_follows_the_interface():
    assert CLIENT is LeverClient and issubclass(CLIENT, BoardClient)
    assert CLIENT.ats == "lever"
    assert lever.CLIENT is CLIENT


def test_every_posting_becomes_a_job():
    jobs = parsed()
    assert [j.title for j in jobs] == [
        "Senior Backend Engineer (Python)",
        "Field Operations Coordinator",
        "Customer Support Specialist",
        "Software Engineering Intern",
        "Partner Manager",
    ]
    assert len({j.seen_key for j in jobs}) == 5


def test_remote_posting_fields():
    job = by_id(parsed())["6f1d2a84-0b3c-4c53-9a77-1e5d0c9b7a01"]
    assert job.source == "ats"
    assert job.source_id == "lever:orchardlane:6f1d2a84-0b3c-4c53-9a77-1e5d0c9b7a01"
    assert job.seen_key == "ats:lever:orchardlane:6f1d2a84-0b3c-4c53-9a77-1e5d0c9b7a01"
    assert job.extra == {
        "ats": "lever", "slug": SLUG, "job_id": "6f1d2a84-0b3c-4c53-9a77-1e5d0c9b7a01",
        "country": "US", "workplace": "remote",
    }
    assert job.url == "https://jobs.lever.co/orchardlane/6f1d2a84-0b3c-4c53-9a77-1e5d0c9b7a01"
    assert job.apply_url == job.url + "/apply"
    assert job.company == "Orchard Lane Software"
    assert job.location == "Remote - US"          # the region limit survives
    assert job.is_remote is True
    assert job.employment_type == "Full-time"
    assert job.posted_at == datetime(2026, 12, 13, 9, 15, 30, 123000, tzinfo=timezone.utc)
    assert job.free_text is False and job.details_needed is False


def test_description_has_every_part_in_order():
    text = by_id(parsed())["6f1d2a84-0b3c-4c53-9a77-1e5d0c9b7a01"].description
    order = [
        "About Orchard Lane Software",
        "builds scheduling tools for community orchards & farm co-ops",  # entity decoded
        "You will own the booking API",
        "What you’ll do:",
        "- Design and ship API endpoints",
        "- Keep the nightly sync fast & reliable",
        "What we’re looking for:",
        "- 5+ years of Python",
        "open to candidates located in the United States only",
        "The base pay range for this role is $140,000-$175,000 per year.",
    ]
    positions = [text.index(piece) for piece in order]
    assert positions == sorted(positions)
    # the heading sits on the line above its first item
    assert "What you’ll do:\n- Design and ship API endpoints" in text
    assert "<" not in text and "&nbsp;" not in text and "&amp;" not in text
    assert "name@example.com" in text             # address from a mailto link is kept


def test_intro_is_not_repeated_from_its_parts():
    text = by_id(parsed())["6f1d2a84-0b3c-4c53-9a77-1e5d0c9b7a01"].description
    assert text.count("About Orchard Lane Software") == 1
    assert text.count("You will own the booking API") == 1


def test_onsite_multi_location_posting():
    job = by_id(parsed())["0a9b8c77-52de-4e1f-8f3a-77d2b6c4e002"]
    assert job.is_remote is False                 # workplaceType "onsite"
    assert job.location == "Berlin, München, Amsterdam"   # location + allLocations, no repeat of Berlin
    assert job.employment_type is None            # no commitment key
    assert job.posted_at == datetime(2026, 11, 2, 14, 0, tzinfo=timezone.utc)
    assert job.apply_url == job.url + "/apply"
    assert "You coordinate orchard visits" in job.description
    assert job.description.endswith("report to the field lead.")   # empty lists/additional add nothing
    assert "\n\n\n" not in job.description


def test_remote_location_text_counts_when_workplace_type_is_unspecified():
    job = by_id(parsed())["c3e5f6a1-9d40-4b2e-a1c8-5b0e7d3f9003"]
    assert job.location == "Remote (Canada), Remote (US East)"
    assert job.is_remote is True
    assert job.apply_url is None                  # applyUrl absent
    assert job.employment_type == "Contract"
    assert "- Clear writing" in job.description
    assert job.description.endswith("We review applications as they arrive.")


def test_hybrid_is_not_a_remote_flag():
    job = by_id(parsed())["d4f7a8b2-6e51-4c3d-b2d9-6c1f8e4a0004"]
    assert job.is_remote is None
    assert job.location == "Austin, TX"
    assert job.employment_type == "Internship"
    # <li><div>...</div></li> items keep their bullet on the same line; the empty item is dropped
    assert "What you\u2019ll do:\n- Pair with an experienced engineer on real tickets\n- Present your work at the end" in job.description


def test_company_falls_back_to_the_slug():
    assert {j.company for j in parsed(company=None)} == {SLUG}
    assert {j.company for j in parsed(company="")} == {SLUG}
    assert {j.company for j in parsed(company="Some Name")} == {"Some Name"}


def test_remote_flag_rules():
    assert remote_flag("remote", "Berlin") is True
    assert remote_flag("onsite", "Berlin") is False
    assert remote_flag("on-site", "Berlin") is False          # the docs' spelling
    assert remote_flag("hybrid", "Berlin") is None
    assert remote_flag("unspecified", "Berlin") is None
    assert remote_flag(None, None) is None
    assert remote_flag("unspecified", "Remote - US") is True
    assert remote_flag(None, "Anywhere (remote)") is True
    assert remote_flag("hybrid", "Non-remote, Berlin") is None
    assert remote_flag("unspecified", "Remotely-located office") is None   # not the word "remote"


def test_location_text_dedupes_and_tolerates_bad_data():
    assert location_text({"location": "Remote - US", "allLocations": ["Remote - US", "remote - us"]}) == "Remote - US"
    assert location_text({"allLocations": ["Oslo", " Bergen "]}) == "Oslo, Bergen"
    assert location_text({"location": "Oslo", "allLocations": "Oslo"}) == "Oslo"
    assert location_text({"location": None, "allLocations": [None, 7, ""]}) is None
    assert location_text({}) is None


def test_html_missing_falls_back_to_plain_text_fields():
    posting = {
        "descriptionPlain": "Plain intro here",
        "additionalPlain": "Plain closing",
        "salaryDescriptionPlain": "Pay: 10\n",
        "lists": None,
    }
    assert build_description(posting) == "Plain intro here\n\nPlain closing\n\nPay: 10"
    assert build_description({}) == ""


def test_postings_without_id_or_title_are_skipped_and_odd_fields_tolerated():
    payload = load()
    broken = copy.deepcopy(payload[0])
    del broken["id"]
    untitled = copy.deepcopy(payload[1])
    untitled["text"] = " "
    odd = copy.deepcopy(payload[3])
    odd.update({"createdAt": None, "categories": "nope", "hostedUrl": None, "lists": [None, {"text": "Only heading"}]})
    jobs = parse_jobs([broken, untitled, "junk", odd], SLUG, None)
    assert len(jobs) == 1
    job = fill_description(jobs[0])
    assert job.posted_at is None and job.location is None and job.employment_type is None
    assert job.url == "https://jobs.lever.co/orchardlane/" + odd["id"]   # built when hostedUrl is missing
    assert "Only heading" in job.description
    assert job.description == build_description(odd)


def test_empty_board_is_an_empty_list():
    assert parse_jobs([], SLUG, None) == []


@pytest.mark.parametrize("payload", [{"ok": False, "error": "Document not found"}, None, "[]"])
def test_error_shaped_answers_raise(payload):
    with pytest.raises(ValueError):
        parse_jobs(payload, SLUG, None)


# ---- fetching (mock transport, no network) ---------------------------------


def test_list_jobs_makes_one_request_to_the_postings_api():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=load())

    ctx = make_ctx(handler)
    jobs = LeverClient().list_jobs(ctx, SLUG, "Orchard Lane Software")
    assert len(jobs) == 5
    assert ctx.requests == 1 and len(seen) == 1
    assert str(seen[0].url) == "https://api.lever.co/v0/postings/orchardlane?mode=json"
    assert all(j.details_needed is True and j.description == "" for j in jobs)   # built later, no request


def test_list_jobs_404_propagates_without_trying_the_eu_host():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(404, json={"ok": False, "error": "Document not found"})

    ctx = make_ctx(handler)
    with pytest.raises(httpx.HTTPStatusError) as caught:
        LeverClient().list_jobs(ctx, "eu-only-company", None)
    assert caught.value.response.status_code == 404
    assert ctx.requests == 1
    assert [r.url.host for r in seen] == ["api.lever.co"]


def test_list_jobs_empty_board():
    ctx = make_ctx(lambda request: httpx.Response(200, json=[]))
    assert LeverClient().list_jobs(ctx, SLUG, None) == []
    assert ctx.requests == 1


def test_job_details_fills_the_description_without_a_request():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(500)

    ctx = make_ctx(handler)
    raw = load()
    for job, posting in zip(listed(), raw):
        done = LeverClient().job_details(ctx, job)
        assert done.description == build_description(posting)   # the same text the list used to carry
        assert done.details_needed is False
        assert list(done.extra) == FIVE_KEYS
    assert ctx.requests == 0 and seen == []


# ---- lazy description ------------------------------------------------------


def test_list_keeps_only_the_raw_description_strings():
    job = by_id(listed())[ID1]
    assert job.description == "" and job.details_needed is True
    assert list(job.extra) == FIVE_KEYS + list(RAW_KEYS)
    posting = load()[0]
    assert job.extra["raw_description"] == posting["description"]
    assert job.extra["raw_description_plain"] == posting["descriptionPlain"]
    assert job.extra["raw_additional"] == posting["additional"]
    assert job.extra["raw_salary_plain"] == posting["salaryDescriptionPlain"]
    assert job.extra["raw_lists"] == [{"text": s["text"], "content": s["content"]} for s in posting["lists"]]
    raw_values = [job.extra[k] for k in RAW_KEYS if k != "raw_lists"]
    assert all(isinstance(v, str) for v in raw_values)   # strings only, never the whole posting
    assert all(isinstance(v, str) for s in job.extra["raw_lists"] for v in s.values())


def test_fill_description_gives_the_old_text_and_five_extra_keys():
    raw = load()
    jobs = listed()
    filled = [fill_description(j) for j in jobs]
    for job, done, posting in zip(jobs, filled, raw):
        assert done.description == build_description(posting) and done.description
        assert done.details_needed is False
        assert list(done.extra) == FIVE_KEYS
        assert done.extra == {k: job.extra[k] for k in FIVE_KEYS}
        assert done.seen_key == job.seen_key and done.location == job.location and done.is_remote == job.is_remote
        assert job.description == "" and job.details_needed is True    # the input is not changed
        assert set(RAW_KEYS) <= set(job.extra)


def test_fill_description_is_harmless_without_raw_keys():
    done = fill_description(by_id(listed())[ID1])
    again = fill_description(done)
    assert again.description == done.description and again.extra == done.extra
    assert again.details_needed is False
    bare = RawJob(source="ats", source_id="lever:acme:x1", url="https://jobs.lever.co/acme/x1", title="T",
                  company="acme", location=None, description="Kept text", posted_at=None,
                  details_needed=True, extra={"ats": "lever", "slug": "acme", "job_id": "x1"})
    out = fill_description(bare)
    assert out.description == "Kept text" and out.details_needed is False
    assert out.extra == {"ats": "lever", "slug": "acme", "job_id": "x1"}


def test_odd_raw_fields_build_what_the_posting_would_have():
    posting = {"id": "x1", "text": "T", "description": 5, "descriptionPlain": "Plain intro",
               "lists": "not a list", "additional": None, "additionalPlain": ["x"]}
    job = parse_jobs([posting], SLUG, None)[0]
    assert job.extra["raw_lists"] == [] and job.extra["raw_description"] == ""
    assert fill_description(job).description == build_description(posting) == "Plain intro"


# ---- country and workplace -------------------------------------------------


def test_country_and_workplace_of_each_fixture_posting():
    jobs = by_id(parsed())
    found = {job_id: (job.extra["country"], job.extra["workplace"]) for job_id, job in jobs.items()}
    assert found == {
        ID1: ("US", "remote"),   # one location, country US
        ID2: (None, "onsite"),   # Berlin, München, Amsterdam: one code cannot cover them all
        ID3: (None, None),       # two locations; workplaceType "unspecified"
        ID4: ("US", "hybrid"),   # one location
        ID5: (None, "hybrid"),   # country null on the board
    }


@pytest.mark.parametrize(
    "posting, locations, expected",
    [
        ({"country": "US"}, ["Remote - US"], "US"),
        ({"country": "gb"}, ["London"], "GB"),
        ({"country": " DE "}, [], "DE"),                        # no location text: the field alone
        ({"country": "US"}, ["Anywhere", "Global Remote"], None),   # several locations
        ({"country": "GB"}, ["London", "Paris"], None),
        ({"country": None}, ["Germany"], None),
        ({}, ["Oslo"], None),
        ({"country": ""}, ["Oslo"], None),
        ({"country": "USA"}, ["Oslo"], None),                   # not an alpha-2 code
        ({"country": "U"}, ["Oslo"], None),
        ({"country": "1A"}, ["Oslo"], None),
        ({"country": 7}, ["Oslo"], None),
    ],
)
def test_country_of(posting, locations, expected):
    assert country_of(posting, locations) == expected


def test_country_counts_locations_after_removing_repeats():
    posting = copy.deepcopy(load()[0])
    posting["categories"]["allLocations"] = ["Remote - US", "remote - us"]
    assert parse_jobs([posting], SLUG, None)[0].extra["country"] == "US"
    posting["categories"]["allLocations"] = ["Remote - US", "Toronto"]
    assert parse_jobs([posting], SLUG, None)[0].extra["country"] is None


@pytest.mark.parametrize(
    "value, expected",
    [
        ("remote", "remote"),
        ("hybrid", "hybrid"),
        ("onsite", "onsite"),
        ("on-site", "onsite"),           # the docs' spelling
        ("Remote", "remote"),
        ("unspecified", None),
        ("flexible", None),
        ("", None),
        (None, None),
        (3, None),
    ],
)
def test_workplace_of(value, expected):
    assert workplace_of(value) == expected


# ---- board_slugs_in --------------------------------------------------------


@pytest.mark.parametrize(
    "text, expected",
    [
        ("Apply at https://jobs.lever.co/acme-corp/6f1d2a84-0b3c-4c53-9a77-1e5d0c9b7a01", {"acme-corp"}),
        ("https://jobs.lever.co/acme-corp/6f1d2a84-0b3c-4c53-9a77-1e5d0c9b7a01/apply?lever-source=hn", {"acme-corp"}),
        ("see jobs.lever.co/Acme and more", {"Acme"}),                          # lower-cased, no scheme
        ("JOBS.LEVER.CO/Acme", {"Acme"}),
        ("https://jobs.eu.lever.co/berlinco/abc-123", {"berlinco"}),
        ("https://api.lever.co/v0/postings/acme?mode=json", {"acme"}),
        ("https://api.lever.co/v0/postings/acme/6f1d2a84-0b3c-4c53-9a77-1e5d0c9b7a01", {"acme"}),
        ("https://api.eu.lever.co/v0/postings/berlinco?mode=json", {"berlinco"}),
        ("(https://jobs.lever.co/acme).", {"acme"}),                            # punctuation after the link
        ("<a href=\"https://jobs.lever.co/acme?x=1&amp;y=2\">jobs</a>", {"acme"}),
        ("jobs.lever.co/a_b-c9, jobs.lever.co/acme-.", {"a_b-c9", "acme"}),     # trailing dash is not part of a slug
        ("https://jobs.lever.co/one/x and https://jobs.lever.co/two and jobs.lever.co/one", {"one", "two"}),
        ("jobs.lever.co/acme\njobs.eu.lever.co/acme", {"acme"}),
    ],
)
def test_slugs_found_in_links(text, expected):
    assert board_slugs_in(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "",
        "We use Lever for hiring, see lever.co for details",
        "https://www.lever.co/careers",
        "https://hire.lever.co/acme/jobs",                  # recruiter side, not a board
        "https://api.lever.co/v0/postings",                 # no slug: never "postings" or "v0"
        "https://api.lever.co/v0/postings/",
        "https://api.lever.co/v0/apply/acme",
        "https://jobs.lever.co/",
        "https://jobs.lever.co/apply",
        "https://jobs.lever.co/ and https://jobs.lever.co/<slug>",
        "https://evil-jobs.lever.co/acme",                  # host glued to a longer name
        "https://jobs.lever.co.evil.example/acme",
        "https://boards.greenhouse.io/acme and https://jobs.ashbyhq.com/acme",
        "jobs lever co acme",
    ],
)
def test_no_slug_when_there_is_no_board_link(text):
    assert board_slugs_in(text) == set()


def test_none_like_text_is_safe():
    assert board_slugs_in(None) == set()          # type: ignore[arg-type]
    assert LeverClient().board_slugs_in("jobs.lever.co/acme") == {"acme"}
