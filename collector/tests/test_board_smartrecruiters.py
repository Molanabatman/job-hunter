"""SmartRecruiters board client: parsing, paging and slug finding. Fixtures are
made up, in the live API's shape. No network: requests go to an httpx mock transport."""

from __future__ import annotations

import copy
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest

from collector.sources.base import BoardClient, FetchContext
from collector.sources.boards import smartrecruiters
from collector.sources.boards.smartrecruiters import (
    CLIENT,
    MAX_PAGES,
    PAGE_SIZE,
    SmartRecruitersClient,
    api_time,
    apply_job_details,
    board_slugs_in_text,
    build_description,
    country_code,
    location_text,
    parse_postings,
    released_after,
    remote_flag,
    workplace_of,
)

FIXTURES = Path(__file__).parent / "fixtures"
UTC = timezone.utc
SLUG = "exampleworks"          # as the board row holds it; the API answers with "ExampleWorks"
NOW = datetime(2026, 12, 22, 19, 0, tzinfo=UTC)
API_LIST = "https://api.smartrecruiters.com/v1/companies/exampleworks/postings"


def load(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def parsed(company=None):
    return parse_postings(load("smartrecruiters_list.json"), SLUG, company)


def by_id(company=None):
    return {j.extra["job_id"]: j for j in parsed(company)}


def make_ctx(handler, since=None, now=NOW):
    client = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True)
    return FetchContext(client, now, since or now - timedelta(hours=48), None, 30.0)


def posting(n, released):
    """A minimal list posting in the live shape."""
    return {
        "id": str(744000800000000 + n),
        "name": f"Engineer {n}",
        "company": {"identifier": "ExampleWorks", "name": "Example Works Group"},
        "releasedDate": api_time(released),
        "location": {"city": "Lisboa", "country": "pt", "remote": True, "hybrid": False,
                     "fullLocation": "Lisboa, Portugal"},
    }


def page(items, total, offset=0):
    return {"offset": offset, "limit": PAGE_SIZE, "totalFound": total, "content": items}


def board(count, newest=NOW - timedelta(minutes=1), step=timedelta(minutes=5)):
    """count postings, newest first, step apart."""
    return [posting(n, newest - n * step) for n in range(count)]


class PagedServer:
    """Answers list requests from a newest-first board; honours releasedAfter
    unless told not to. Records every request."""

    def __init__(self, postings, honour_filter=True):
        self.postings = postings
        self.honour_filter = honour_filter
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        params = request.url.params
        items = self.postings
        if self.honour_filter and "releasedAfter" in params:
            cut = params["releasedAfter"]
            items = [p for p in items if p["releasedDate"] > cut]
        offset, limit = int(params["offset"]), int(params["limit"])
        return httpx.Response(200, json=page(items[offset:offset + limit], len(items), offset))

    @property
    def offsets(self):
        return [int(r.url.params["offset"]) for r in self.requests]


# ---- the client object -----------------------------------------------------


def test_client_is_exported_for_discovery():
    # all_clients() picks up any boards module without a leading "_" that has CLIENT.
    assert CLIENT is SmartRecruitersClient and issubclass(CLIENT, BoardClient)
    assert CLIENT.ats == "smartrecruiters"
    assert smartrecruiters.CLIENT is CLIENT
    assert not smartrecruiters.__name__.rsplit(".", 1)[-1].startswith("_")
    assert isinstance(CLIENT(), BoardClient)


# ---- list parsing ----------------------------------------------------------


def test_every_posting_becomes_a_job_in_order():
    assert [j.extra["job_id"] for j in parsed()] == [f"74400090000000{n}" for n in range(1, 7)]


def test_remote_posting_fields():
    job = by_id()["744000900000001"]
    assert job.source == "ats"
    assert job.source_id == "smartrecruiters:exampleworks:744000900000001"
    assert job.seen_key == "ats:smartrecruiters:exampleworks:744000900000001"
    assert job.url == "https://jobs.smartrecruiters.com/ExampleWorks/744000900000001"  # canonical case
    assert job.title == "Remote | Backend Engineer (Python)"       # trailing space trimmed
    assert job.company == "Example Works Group"                    # the board's own name
    assert job.location == "Remote - Lisboa, Portugal"             # repeated region dropped
    assert job.description == "" and job.details_needed is True
    assert job.posted_at == datetime(2026, 12, 22, 18, 32, 12, 195000, tzinfo=UTC)
    assert job.posted_at.utcoffset() == timedelta(0)
    assert job.apply_url is None                                   # only the detail has it
    assert job.is_remote is True
    assert job.employment_type == "Full-time"
    assert job.free_text is False
    assert job.extra == {
        "ats": "smartrecruiters", "slug": SLUG, "job_id": "744000900000001",
        "country": "PT", "workplace": "remote",
    }


def test_hybrid_posting():
    job = by_id()["744000900000002"]
    assert job.location == "Hybrid - Berlin, Germany"
    assert job.is_remote is None
    assert job.extra["workplace"] == "hybrid" and job.extra["country"] == "DE"
    assert job.employment_type == "Part-time"
    assert "Two days" not in job.location                          # hybridDescription not used


def test_onsite_posting():
    job = by_id()["744000900000003"]
    assert job.location == "Springfield, IL, United States"
    assert "Example Street" not in job.location and "00000" not in job.location
    assert job.is_remote is False
    assert job.extra["workplace"] == "onsite" and job.extra["country"] == "US"
    assert job.employment_type == "Intern"
    assert job.posted_at == datetime(2026, 12, 21, 23, 59, 59, 999000, tzinfo=UTC)


def test_empty_part_of_full_location_is_dropped():
    job = by_id()["744000900000004"]
    assert job.location == "Remote - Milan, Italy"                 # live "Milan, , Italy"
    assert job.extra["country"] == "IT" and job.is_remote is True
    assert job.employment_type is None                             # no typeOfEmployment


def test_unknown_workplace_without_full_location():
    job = by_id()["744000900000005"]
    assert job.location == "Toronto, ON, CA"                       # built from the parts
    assert job.is_remote is None and job.extra["workplace"] is None
    assert job.extra["country"] == "CA"
    assert job.employment_type == "contract"                       # the id when there is no label


def test_odd_fields_are_tolerated():
    job = by_id()["744000900000006"]
    assert job.company == SLUG                                     # no company object: the slug
    assert job.url == "https://jobs.smartrecruiters.com/exampleworks/744000900000006"
    assert job.posted_at is None                                   # no releasedDate
    assert job.location is None                                    # " , , ", empty city, bad country
    assert job.extra["country"] is None                            # "Global" is not a code
    assert job.extra["workplace"] is None and job.is_remote is None  # remote and hybrid both true
    assert job.employment_type is None                             # blank label and id


def test_company_argument_wins_then_board_name_then_slug():
    assert {j.company for j in parsed("Example Works")} == {"Example Works"}
    assert by_id("")["744000900000001"].company == "Example Works Group"
    assert by_id(None)["744000900000006"].company == SLUG


def test_malformed_postings_are_skipped_quietly():
    payload = load("smartrecruiters_list.json")
    good = copy.deepcopy(payload["content"][0])
    no_id = copy.deepcopy(good)
    del no_id["id"]
    blank_title = dict(good, id="1", name="   ")
    bool_id = dict(good, id=True)
    numeric_id = dict(good, id=744000900000099, location="nowhere", company=[], typeOfEmployment="x")
    payload["content"] = [no_id, "junk", None, blank_title, bool_id, numeric_id, good]
    jobs = parse_postings(payload, SLUG, None)
    assert [j.extra["job_id"] for j in jobs] == ["744000900000099", "744000900000001"]
    odd = jobs[0]
    assert odd.location is None and odd.extra["workplace"] is None and odd.extra["country"] is None
    assert odd.company == SLUG and odd.employment_type is None


def test_empty_board_is_an_empty_list():
    assert parse_postings({"offset": 0, "limit": 100, "totalFound": 0, "content": []}, SLUG, None) == []


@pytest.mark.parametrize(
    "payload",
    [
        None,
        [],
        "{}",
        {},
        {"content": None},
        {"content": {"id": "1"}},
        {"totalFound": 3, "content": "nope"},
        {"totalFound": "3", "content": []},
        {"totalFound": True, "content": []},
        {"id": "x", "httpCode": 400, "code": "ILLEGAL_ARGUMENT", "message": "..."},
    ],
)
def test_unexpected_list_shapes_raise(payload):
    with pytest.raises(ValueError):
        parse_postings(payload, SLUG, None)


@pytest.mark.parametrize(
    "location, workplace, remote",
    [
        ({"remote": True, "hybrid": False}, "remote", True),
        ({"remote": True}, "remote", True),                  # hybrid missing
        ({"remote": False, "hybrid": True}, "hybrid", None),
        ({"hybrid": True}, "hybrid", None),
        ({"remote": False, "hybrid": False}, "onsite", False),
        ({"remote": False}, None, None),                     # could be hybrid: do not guess
        ({"remote": True, "hybrid": True}, None, None),      # contradiction
        ({"remote": "true", "hybrid": "false"}, None, None),  # not booleans
        ({}, None, None),
    ],
)
def test_workplace_and_remote_flag(location, workplace, remote):
    assert workplace_of(location) == workplace
    assert remote_flag(workplace_of(location)) is remote


@pytest.mark.parametrize(
    "value, expected",
    [("pt", "PT"), ("US", "US"), (" de ", "DE"), ("", None), (None, None),
     ("Global", None), ("usa", None), ("1a", None), (7, None)],
)
def test_country_code(value, expected):
    assert country_code({"country": value}) == expected


def test_location_text_variants():
    assert location_text({"fullLocation": "Lisboa, Lisboa, Portugal"}, "onsite") == "Lisboa, Portugal"
    assert location_text({}, "remote") == "Remote"
    assert location_text({}, "hybrid") == "Hybrid"
    assert location_text({}, None) is None
    assert location_text({"city": "Oslo", "country": "no"}, "remote") == "Remote - Oslo, NO"
    assert location_text({"fullLocation": None, "city": " Oslo ", "region": "oslo"}, None) == "Oslo"


# ---- the window and paging (mock transport) --------------------------------


def test_one_request_with_the_window_filter():
    server = PagedServer(board(6))
    ctx = make_ctx(server)
    jobs = SmartRecruitersClient().list_jobs(ctx, SLUG, None)
    assert len(jobs) == 6 and ctx.requests == 1
    request = server.requests[0]
    assert str(request.url).split("?")[0] == API_LIST
    assert dict(request.url.params) == {
        "limit": "100", "offset": "0", "releasedAfter": "2026-12-20T19:00:00.000Z",
    }


def test_the_window_is_always_48_hours_and_ignores_since():
    # ctx.since follows the whole source's last run, not this board's last poll,
    # so it is not used: the window is always the last 48 hours.
    recent = make_ctx(lambda r: None, since=NOW - timedelta(minutes=10))
    assert released_after(recent) == NOW - timedelta(hours=48)
    longer = make_ctx(lambda r: None, since=NOW - timedelta(hours=72))
    assert released_after(longer) == NOW - timedelta(hours=48)
    assert released_after(longer).tzinfo == UTC


def test_the_window_is_in_utc():
    plus_five = timezone(timedelta(hours=5))
    ctx = make_ctx(lambda r: None, now=NOW.astimezone(plus_five))
    start = released_after(ctx)
    assert start == NOW - timedelta(hours=48) and start.utcoffset() == timedelta(0)
    naive = make_ctx(lambda r: None, since=datetime(2026, 12, 1), now=NOW.replace(tzinfo=None))
    assert released_after(naive) == NOW - timedelta(hours=48)   # a naive time is read as UTC


def test_an_old_since_does_not_widen_the_request():
    server = PagedServer(board(6))
    ctx = make_ctx(server, since=NOW - timedelta(days=5))
    SmartRecruitersClient().list_jobs(ctx, SLUG, None)
    assert server.requests[0].url.params["releasedAfter"] == "2026-12-20T19:00:00.000Z"


def test_api_time_format():
    assert api_time(datetime(2026, 12, 22, 10, 0, tzinfo=UTC)) == "2026-12-22T10:00:00.000Z"
    moment = datetime(2026, 12, 22, 15, 4, 5, 678901, tzinfo=timezone(timedelta(hours=5)))
    assert api_time(moment) == "2026-12-22T10:04:05.678Z"


def test_pages_until_total_found_is_reached():
    server = PagedServer(board(230))                 # all inside the window
    ctx = make_ctx(server)
    jobs = SmartRecruitersClient().list_jobs(ctx, SLUG, None)
    assert server.offsets == [0, 100, 200] and ctx.requests == 3
    assert len(jobs) == 230 and len({j.source_id for j in jobs}) == 230


def test_exact_multiple_of_the_page_size_stops_on_total_found():
    server = PagedServer(board(200))
    SmartRecruitersClient().list_jobs(make_ctx(server), SLUG, None)
    assert server.offsets == [0, 100]                # no empty third request


def test_server_filter_keeps_old_postings_out():
    fresh = board(150, step=timedelta(minutes=10))   # 25 hours
    old = [posting(1000 + n, NOW - timedelta(days=3, minutes=n)) for n in range(300)]
    server = PagedServer(fresh + old)
    jobs = SmartRecruitersClient().list_jobs(make_ctx(server), SLUG, None)
    assert len(jobs) == 150 and server.offsets == [0, 100]


def test_stops_after_a_page_that_reaches_past_the_window_when_the_filter_is_ignored():
    # 4962 postings, newest first, one every 30 minutes: the first page already
    # reaches 50 hours back, so nothing on later pages can be in the window.
    server = PagedServer(board(4962, step=timedelta(minutes=30)), honour_filter=False)
    ctx = make_ctx(server)
    jobs = SmartRecruitersClient().list_jobs(ctx, SLUG, None)
    assert server.offsets == [0] and ctx.requests == 1
    assert len(jobs) == 100                          # the page is returned whole; the caller filters


def test_keeps_paging_while_pages_are_inside_the_window_even_if_the_filter_is_ignored():
    server = PagedServer(board(400, step=timedelta(minutes=6)), honour_filter=False)  # 40 hours
    SmartRecruitersClient().list_jobs(make_ctx(server), SLUG, None)
    assert server.offsets == [0, 100, 200, 300]


def test_page_cap():
    server = PagedServer(board(5000, step=timedelta(seconds=10)))   # 5000 inside 14 hours
    ctx = make_ctx(server)
    jobs = SmartRecruitersClient().list_jobs(ctx, SLUG, None)
    assert ctx.requests == MAX_PAGES == 5
    assert server.offsets == [0, 100, 200, 300, 400]
    assert len(jobs) == MAX_PAGES * PAGE_SIZE        # the newest 500 of the window


def test_short_page_stops_even_if_total_found_says_more():
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200, json=page(board(40), 9999))

    SmartRecruitersClient().list_jobs(make_ctx(handler), SLUG, None)
    assert len(calls) == 1


def test_missing_total_found_pages_by_page_length():
    postings = board(150)

    def handler(request):
        offset = int(request.url.params["offset"])
        return httpx.Response(200, json={"offset": offset, "limit": 100,
                                         "content": postings[offset:offset + 100]})

    ctx = make_ctx(handler)
    assert len(SmartRecruitersClient().list_jobs(ctx, SLUG, None)) == 150
    assert ctx.requests == 2


def test_repeats_across_pages_are_dropped():
    # A posting released while paging pushes the last one of page 1 onto page 2.
    first = board(100)
    second = [first[-1]] + [posting(500 + n, NOW - timedelta(hours=10, minutes=n)) for n in range(20)]

    def handler(request):
        offset = int(request.url.params["offset"])
        return httpx.Response(200, json=page(first if offset == 0 else second, 121, offset))

    jobs = SmartRecruitersClient().list_jobs(make_ctx(handler), SLUG, None)
    assert len(jobs) == 120 and len({j.source_id for j in jobs}) == 120


def test_empty_or_unknown_company_is_zero_jobs_in_one_request():
    ctx = make_ctx(lambda r: httpx.Response(200, json={"offset": 0, "limit": 100, "totalFound": 0, "content": []}))
    assert SmartRecruitersClient().list_jobs(ctx, "zz-no-such-company", None) == []
    assert ctx.requests == 1


def test_list_http_error_propagates():
    ctx = make_ctx(lambda r: httpx.Response(404, json={"message": "not found"}))
    with pytest.raises(httpx.HTTPStatusError) as caught:
        SmartRecruitersClient().list_jobs(ctx, SLUG, None)
    assert caught.value.response.status_code == 404
    assert ctx.requests == 1


def test_list_bad_shape_on_a_later_page_raises():
    def handler(request):
        if request.url.params["offset"] == "0":
            return httpx.Response(200, json=page(board(100), 150))
        return httpx.Response(200, json={"unexpected": True})

    with pytest.raises(ValueError):
        SmartRecruitersClient().list_jobs(make_ctx(handler), SLUG, None)


def test_slug_is_quoted_in_the_path():
    server = PagedServer([])
    SmartRecruitersClient().list_jobs(make_ctx(server), "odd/slug", None)
    assert server.requests[0].url.raw_path.startswith(b"/v1/companies/odd%2Fslug/postings?")


# ---- details ---------------------------------------------------------------


def test_job_details_makes_one_request_and_fills_the_description():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json=load("smartrecruiters_job.json"))

    job = by_id()["744000900000001"]
    ctx = make_ctx(handler)
    done = SmartRecruitersClient().job_details(ctx, job)
    assert ctx.requests == 1
    assert str(seen[0].url) == f"{API_LIST}/744000900000001"
    assert done.details_needed is False
    assert done.apply_url == (
        "https://jobs.smartrecruiters.com/ExampleWorks/744000900000001-remote-backend-engineer-python-?oga=true"
    )
    # everything else is unchanged
    assert (done.seen_key, done.url, done.title, done.location, done.posted_at, done.extra) == (
        job.seen_key, job.url, job.title, job.location, job.posted_at, job.extra,
    )
    assert job.description == "" and job.details_needed is True   # the input is not changed


def test_description_has_every_section_in_page_order():
    text = apply_job_details(by_id()["744000900000001"], load("smartrecruiters_job.json")).description
    order = [
        "Company Description",
        "route-planning software for small delivery firms & co-ops.",   # entity decoded
        "Job Description",
        "- Design and ship the booking API;",
        "- Keep the nightly import fast and reliable;",                 # &#xa0; becomes a space
        "Qualifications",
        "- You must live in Portugal.",                                 # the region limit survives
        "Additional Information",
        "What we offer:",
        "Fully remote work within Portugal",
    ]
    positions = [text.index(piece) for piece in order]
    assert positions == sorted(positions)
    assert "Job Description\n- Design and ship the booking API;" in text
    assert "jobs@example.com" in text                                   # mailto target kept
    assert "<" not in text and "&amp;" not in text and "\xa0" not in text and "\n\n\n" not in text


def test_the_creator_is_never_copied():
    done = apply_job_details(by_id()["744000900000001"], load("smartrecruiters_job.json"))
    everything = json.dumps([done.description, done.location, done.company, done.url,
                             done.apply_url, done.extra, done.employment_type])
    assert "Robin" not in everything and "Placeholder" not in everything and "avatar" not in everything


def test_unknown_sections_follow_and_empty_ones_are_skipped():
    sections = {
        "videos": {"title": "Videos", "urls": ["https://example.com/v"]},   # no text: skipped
        "zExtra": {"title": "Extra", "text": "<p>Later</p>"},
        "aExtra": {"text": "<p>Untitled</p>"},
        "qualifications": {"title": "Qualifications", "text": "<p>Python</p>"},
        "jobDescription": {"title": "Job Description", "text": "  "},      # empty: no heading either
        "companyDescription": None,
    }
    assert build_description(sections) == "Qualifications\nPython\n\nUntitled\n\nExtra\nLater"
    assert build_description({}) == ""


def test_details_fill_a_missing_time_and_keep_a_missing_apply_link_empty():
    job = by_id()["744000900000006"]
    done = apply_job_details(job, {"releasedDate": "2026-12-20T07:00:00.000Z",
                                   "applyUrl": "javascript:alert(1)", "jobAd": {"sections": {}}})
    assert done.posted_at == datetime(2026, 12, 20, 7, 0, tzinfo=UTC)
    assert done.apply_url is None and done.description == "" and done.details_needed is False


def test_details_without_sections_give_an_empty_description():
    done = apply_job_details(by_id()["744000900000001"], {"jobAd": {}})
    assert done.description == "" and done.details_needed is False


@pytest.mark.parametrize(
    "payload",
    [None, [], "x", {}, {"jobAd": None}, {"jobAd": "text"}, {"jobAd": {"sections": []}},
     {"httpCode": 400, "code": "ILLEGAL_ARGUMENT", "message": "..."}],
)
def test_unexpected_detail_shapes_raise(payload):
    with pytest.raises(ValueError):
        apply_job_details(by_id()["744000900000001"], payload)


def test_details_http_error_propagates():
    ctx = make_ctx(lambda r: httpx.Response(404, json={"message": "gone"}))
    with pytest.raises(httpx.HTTPStatusError) as caught:
        SmartRecruitersClient().job_details(ctx, by_id()["744000900000001"])
    assert caught.value.response.status_code == 404


# ---- board_slugs_in --------------------------------------------------------


@pytest.mark.parametrize(
    "text, expected",
    [
        ("Apply: https://jobs.smartrecruiters.com/ExampleWorks/744000900000001-backend-engineer", {"ExampleWorks"}),
        ("https://jobs.smartrecruiters.com/ExampleWorks/744000900000001-x?trid=abc&amp;oga=true", {"ExampleWorks"}),
        ("https://jobs.smartrecruiters.com/ExampleWorks/744000900000001", {"ExampleWorks"}),
        ("https://careers.smartrecruiters.com/ExampleWorks", {"ExampleWorks"}),
        ("https://careers.smartrecruiters.com/ExampleWorks/", {"ExampleWorks"}),
        ("careers.smartrecruiters.com/example-works/engineering", {"example-works"}),
        ("https://api.smartrecruiters.com/v1/companies/ExampleWorks/postings?limit=100", {"ExampleWorks"}),
        ("https://api.smartrecruiters.com/v1/companies/ExampleWorks/postings/744000900000001", {"ExampleWorks"}),
        ("https://jobs.smartrecruiters.com/oneclick-ui/company/ExampleWorks/publication/0b6f3c1e-7a2d?dcr_ci=ExampleWorks",
         {"ExampleWorks"}),
        ("https://jobs.smartrecruiters.com/external-referrals/company/ExampleWorks/publication/0b6f3c1e",
         {"ExampleWorks"}),
        ("JOBS.SMARTRECRUITERS.COM/ExampleWorks/1", {"ExampleWorks"}),     # case kept
        ("(see https://careers.smartrecruiters.com/acme-labs).", {"acme-labs"}),
        ("careers.smartrecruiters.com/acme-, then more", {"acme"}),         # trailing dash dropped
        ('<a href="https://jobs.smartrecruiters.com/Acme1/744000900000001">Apply</a>', {"Acme1"}),
        ("[jobs](https://careers.smartrecruiters.com/10examples), thanks", {"10examples"}),
        ("https://careers.smartrecruiters.com/jobs", {"jobs"}),            # a real identifier
        ("https://jobs.smartrecruiters.com/one/1 and careers.smartrecruiters.com/two\n"
         "https://api.smartrecruiters.com/v1/companies/one/postings", {"one", "two"}),
    ],
)
def test_board_slugs_found_in_links(text, expected):
    assert board_slugs_in_text(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "",
        "We hire through SmartRecruiters, see smartrecruiters.com",
        "https://www.smartrecruiters.com/ExampleWorks",
        "https://www.smartrecruiters.com/resources/",
        "https://jobs.smartrecruiters.com/",
        "https://careers.smartrecruiters.com/",
        "https://jobs.smartrecruiters.com/oneclick-ui/",
        "https://jobs.smartrecruiters.com/oneclick-ui/company/",
        "https://jobs.smartrecruiters.com/external-referrals/company/",
        "https://jobs.smartrecruiters.com/sr-jobs/search?keyword=python",
        "https://jobs.smartrecruiters.com/static/app.js",
        "https://api.smartrecruiters.com/v1/companies/",
        "https://api.smartrecruiters.com/v1/",
        "https://api.smartrecruiters.com/postings",
        "https://careers.smartrecruiters.com/{companyIdentifier}",
        "https://careers.smartrecruiters.com/<slug>",
        "https://careers.smartrecruiters.com/YourCompany",
        "https://careers.smartrecruiters.com/a",                          # too short to be a company
        "https://evil-jobs.smartrecruiters.com/acme",
        "https://my.careers.smartrecruiters.com/acme",
        "https://jobs.smartrecruiters.com.evil.example/acme",
        "https://jobs.smartrecruiters.co/acme",
        "https://jobs.lever.co/acme and https://boards.greenhouse.io/acme and https://jobs.ashbyhq.com/acme",
        "jobs smartrecruiters com acme",
    ],
)
def test_no_slug_when_there_is_no_board_link(text):
    assert board_slugs_in_text(text) == set()


def test_board_slugs_in_on_the_client_and_none_text():
    assert SmartRecruitersClient().board_slugs_in("careers.smartrecruiters.com/acme") == {"acme"}
    assert board_slugs_in_text(None) == set()     # type: ignore[arg-type]


def test_module_has_no_logging():
    source = Path(smartrecruiters.__file__).read_text(encoding="utf-8")
    assert "logging" not in source and "print(" not in source
