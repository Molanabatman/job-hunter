"""LinkedIn adapter: parsing, the request plan and error handling. No network:
every request goes to an httpx mock transport.

linkedin_search.html is anonymised and trimmed from a real guest search response
(14 Dec 2026), with made-up companies and ids; a few cards were edited to cover
other relative times. linkedin_search_empty.html and the two job pages are made
up: an empty result is assumed to be blank, and the job-page layout is the
known one, not verified live (the live detail request was throttled).
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs

import httpx
import pytest

from collector.sources import linkedin
from collector.sources.base import FetchContext, SourceTimeout, new_http_client
from collector.sources.linkedin import (
    LinkedIn,
    external_apply_url,
    load_config,
    parse_detail,
    parse_search,
    posted_time,
    relative_age,
    search_plan,
    window_seconds,
)
from collector.sources.registry import all_sources

FIXTURES = Path(__file__).parent / "fixtures"
NOW = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)
SEARCH_PATH = "/jobs-guest/jobs/api/seeMoreJobPostings/search"
DETAIL_PATH = "/jobs-guest/jobs/api/jobPosting/"


def fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def make_ctx(handler, since: timedelta = timedelta(hours=1), state=None) -> FetchContext:
    client = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True)
    return FetchContext(client, NOW, NOW - since, None, 60.0, state=state)


class Recorder:
    """A mock LinkedIn: records every request and answers searches and job pages."""

    def __init__(self, search=None, detail=None, status=200, detail_status=200):
        self.search_page = fixture("linkedin_search.html") if search is None else search
        self.detail_page = fixture("linkedin_job.html") if detail is None else detail
        self.status = status
        self.detail_status = detail_status
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.url.path == SEARCH_PATH:
            return httpx.Response(self.status, text=self.search_page if self.status == 200 else "throttled")
        assert request.url.path.startswith(DETAIL_PATH), request.url
        return httpx.Response(self.detail_status, text=self.detail_page if self.detail_status == 200 else "throttled")

    @property
    def searches(self):
        return [r for r in self.requests if r.url.path == SEARCH_PATH]

    @property
    def details(self):
        return [r for r in self.requests if r.url.path.startswith(DETAIL_PATH)]


def params_of(request: httpx.Request) -> dict[str, str]:
    return {k: v[0] for k, v in parse_qs(request.url.query.decode()).items()}


# ---- the search page --------------------------------------------------------


def cards(remote=None):
    return parse_search(fixture("linkedin_search.html"), now=NOW, remote=remote)


def test_every_card_becomes_a_job():
    jobs = cards()
    assert [j.source_id for j in jobs] == [f"44000000{n:02d}" for n in range(1, 7)]
    assert all(j.source == "linkedin" and j.seen_key == f"linkedin:{j.source_id}" for j in jobs)


def test_parsed_fields_and_canonical_url():
    job = cards()[1]
    assert job.url == "https://www.linkedin.com/jobs/view/4400000002"  # no sub-domain, no tracking
    assert job.title == "Backend Engineer"
    assert job.company == "Acme Analytics"
    assert job.location == "Minneapolis, MN"
    assert job.description == ""
    assert job.details_needed is True
    assert job.free_text is False and job.apply_url is None and job.employment_type is None


def test_titles_companies_and_locations_are_decoded_and_tidy():
    jobs = cards()
    assert [j.title for j in jobs] == [
        "AI Engineer (Remote)",
        "Backend Engineer",
        "Senior Software Engineer, Platform & Data",  # &amp; decoded
        "Python Data Engineer - Hong Kong",
        "Forward Deployed Engineer (Python + AI) - Remote",
        "Kotlin Developer",
    ]
    assert jobs[3].company == "Tidepool Staffing"  # a company without a link still reads
    assert jobs[4].location == "Bogotá, D.C., Colombia"  # character reference decoded


def test_posted_at_from_relative_text():
    jobs = cards()
    assert jobs[0].posted_at == datetime(2026, 12, 14, 11, 25, tzinfo=timezone.utc)   # 35 minutes ago
    assert jobs[1].posted_at == datetime(2026, 12, 14, 8, 0, tzinfo=timezone.utc)     # 4 hours ago
    assert jobs[2].posted_at == datetime(2026, 12, 13, 21, 0, tzinfo=timezone.utc)    # 15 hours ago


def test_posted_at_from_the_date_for_days_and_for_unreadable_text():
    jobs = cards()
    assert jobs[3].posted_at == datetime(2026, 12, 13, tzinfo=timezone.utc)  # "1 day ago": the date
    assert jobs[4].posted_at == datetime(2026, 11, 30, tzinfo=timezone.utc)   # "2 weeks ago": the date
    assert jobs[5].posted_at == datetime(2026, 12, 14, tzinfo=timezone.utc)   # French text: the date
    assert all(j.posted_at.tzinfo is not None for j in jobs)


def test_relative_age_reads_english_units_only():
    assert relative_age("35 minutes ago") == (35, "minute")
    assert relative_age("1 hour ago") == (1, "hour")
    assert relative_age("  Reposted 3 days ago ") == (3, "day")
    assert relative_age("2 WEEKS AGO") == (2, "week")
    assert relative_age("1 month ago") == (1, "month")
    for text in ("", None, "Just now", "il y a 3 heures", "3 hours", "yesterday"):
        assert relative_age(text) is None


def test_posted_time_prefers_precise_relative_text_and_falls_back_to_the_date():
    assert posted_time("3 hours ago", "2026-12-14", NOW) == NOW - timedelta(hours=3)
    assert posted_time("3 hours ago", "", NOW) == NOW - timedelta(hours=3)
    assert posted_time("3 days ago", "", NOW) == NOW - timedelta(days=3)  # no date: use the text
    assert posted_time("3 days ago", "2026-12-11", NOW) == datetime(2026, 12, 11, tzinfo=timezone.utc)
    assert posted_time("", "2026-12-14", NOW) == datetime(2026, 12, 14, tzinfo=timezone.utc)
    assert posted_time("", "", NOW) is None
    assert posted_time(None, "not a date", NOW) is None


def test_remote_flag_is_what_the_search_says():
    assert all(j.is_remote is True for j in cards(remote=True))
    assert all(j.is_remote is None for j in cards())  # never False: a non-remote search proves nothing


def test_a_real_looking_page_with_a_card_missing_its_title_keeps_the_others():
    page = fixture("linkedin_search.html").replace("Kotlin Developer", "")
    jobs = parse_search(page, now=NOW)
    assert [j.source_id for j in jobs] == [f"44000000{n:02d}" for n in range(1, 6)]


# ---- empty and unrecognisable pages ----------------------------------------


def test_a_blank_page_is_an_empty_result():
    assert parse_search(fixture("linkedin_search_empty.html"), now=NOW) == []
    assert parse_search("", now=NOW) == []
    assert parse_search("<!DOCTYPE html>\n<!-- nothing -->\n", now=NOW) == []


@pytest.mark.parametrize(
    "page",
    [
        "<html><head><meta http-equiv='refresh' content='1;url=https://example.com'>"
        "<script>var x = 1;</script></head></html>",                      # a challenge page
        "<html><body><form action='/login'><input name='session_key'></form></body></html>",  # a login wall
        "<ul><li><div class='job'><h3>Some title</h3></div></li></ul>",   # markup we do not know
        "No matching jobs found.",                                         # unexpected text
        "<li><div data-entity-urn='urn:li:jobPosting:1'></div></li>",      # cards, but no titles
    ],
)
def test_unrecognisable_markup_raises(page):
    with pytest.raises(ValueError):
        parse_search(page, now=NOW)


def test_a_non_text_payload_raises():
    with pytest.raises(ValueError):
        parse_search(None, now=NOW)  # type: ignore[arg-type]


# ---- the request plan -------------------------------------------------------


def test_config_describes_four_groups_in_two_places():
    config = load_config()
    plan = search_plan(config)
    assert len(plan) == 8
    assert [(p.location, p.remote_only) for p in plan] == [("Worldwide", True)] * 4 + [("Pakistan", False)] * 4
    assert len({p.keywords for p in plan}) == 4
    assert all(" OR " in p.keywords for p in plan)
    assert (config["min_window_hours"], config["max_window_hours"]) == (2, 48)


def test_a_run_makes_exactly_the_configured_searches_one_page_each():
    rec = Recorder()
    LinkedIn().fetch(make_ctx(rec))
    assert len(rec.searches) == 8 and len(rec.details) == 0
    assert {r.method for r in rec.requests} == {"GET"}
    assert all(params_of(r)["start"] == "0" for r in rec.searches)  # never a second page
    assert all(params_of(r)["sortBy"] == "DD" for r in rec.searches)
    plan = search_plan(load_config())
    assert [params_of(r)["keywords"] for r in rec.searches] == [p.keywords for p in plan]
    assert [params_of(r)["location"] for r in rec.searches] == [p.location for p in plan]


def test_the_remote_filter_is_sent_for_worldwide_searches_only():
    rec = Recorder()
    LinkedIn().fetch(make_ctx(rec))
    worldwide = [params_of(r) for r in rec.searches if params_of(r)["location"] == "Worldwide"]
    pakistan = [params_of(r) for r in rec.searches if params_of(r)["location"] == "Pakistan"]
    assert len(worldwide) == len(pakistan) == 4
    assert all(p["f_WT"] == "2" for p in worldwide)
    assert all("f_WT" not in p for p in pakistan)


@pytest.mark.parametrize(
    "gap, expected",
    [
        (timedelta(hours=1), 2 * 3600),      # short gap: at least 2 hours
        (timedelta(hours=30), 30 * 3600),    # the gap itself
        (timedelta(days=5), 48 * 3600),      # long gap: capped at 48 hours
        (timedelta(hours=2), 2 * 3600),
        (timedelta(0), 2 * 3600),
    ],
)
def test_time_window_follows_the_gap(gap, expected):
    rec = Recorder()
    LinkedIn().fetch(make_ctx(rec, since=gap))
    assert {params_of(r)["f_TPR"] for r in rec.searches} == {f"r{expected}"}
    assert window_seconds(NOW, NOW - gap, load_config()) == expected


def test_fetch_sends_no_cookie_and_keeps_the_project_user_agent():
    rec = Recorder()
    default = new_http_client()  # the project's real default headers, but no network
    client = httpx.Client(headers=default.headers, transport=httpx.MockTransport(rec), follow_redirects=True)
    default.close()
    ctx = FetchContext(client, NOW, NOW - timedelta(hours=1), None, 60.0)
    LinkedIn().fetch(ctx)
    assert len(rec.searches) == 8
    for request in rec.requests:
        assert "cookie" not in request.headers and "authorization" not in request.headers
        assert request.headers["user-agent"].startswith("job-hunter/")
        assert request.url.host == "www.linkedin.com" and request.url.scheme == "https"
    assert ctx.requests == 8  # counted by the context


# ---- results across searches ------------------------------------------------


def test_the_same_job_in_every_search_comes_back_once():
    rec = Recorder()
    jobs = LinkedIn().fetch(make_ctx(rec))
    assert len(rec.searches) == 8
    assert sorted(j.source_id for j in jobs) == [f"44000000{n:02d}" for n in range(1, 7)]


def test_a_remote_flag_from_any_search_sticks():
    page_a, page_b = fixture("linkedin_search.html"), fixture("linkedin_search.html")

    def handler(request):  # first search is "worldwide remote", the rest are not remote
        first = params_of(request).get("f_WT") == "2" and params_of(request)["keywords"].startswith('"AI engineer"')
        return httpx.Response(200, text=page_a if first else page_b)

    jobs = LinkedIn().fetch(make_ctx(handler))
    assert all(j.is_remote is True for j in jobs)  # the Pakistan searches did not undo it


def test_merge_keeps_the_first_copy_and_lets_a_remote_flag_stick_in_either_order():
    plain, remote = cards()[0], cards(remote=True)[0]
    found: dict = {}
    linkedin._merge(found, plain)
    linkedin._merge(found, remote)
    assert found[plain.source_id].is_remote is True
    found = {}
    linkedin._merge(found, remote)
    linkedin._merge(found, plain)
    assert found[plain.source_id].is_remote is True and len(found) == 1


def test_jobs_found_only_in_a_non_remote_search_have_no_remote_flag():
    def handler(request):
        empty = params_of(request).get("location") == "Worldwide"
        return httpx.Response(200, text="<!DOCTYPE html>\n" if empty else fixture("linkedin_search.html"))

    jobs = LinkedIn().fetch(make_ctx(handler))
    assert len(jobs) == 6 and all(j.is_remote is None for j in jobs)


def test_empty_results_everywhere_give_an_empty_list():
    jobs = LinkedIn().fetch(make_ctx(Recorder(search=fixture("linkedin_search_empty.html"))))
    assert jobs == []


# ---- errors -----------------------------------------------------------------


@pytest.mark.parametrize("status", [429, 999, 403, 500])
def test_a_refused_search_raises_and_stops_at_once(status):
    rec = Recorder(status=status)
    with pytest.raises(httpx.HTTPStatusError) as caught:
        LinkedIn().fetch(make_ctx(rec))
    assert caught.value.response.status_code == status
    assert len(rec.requests) == 1  # no retries, no more searches


def test_a_refusal_midway_stops_searches_and_keeps_earlier_results():
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200 if len(calls) < 3 else 429, text=fixture("linkedin_search.html"))

    ctx = make_ctx(handler)
    assert LinkedIn().fetch(ctx)
    assert ctx.throttle.response.status_code == 429
    assert len(calls) == 3


def test_unrecognisable_markup_in_a_search_fails_the_run():
    rec = Recorder(search="<html><body><form><input name='session_key'></form></body></html>")
    with pytest.raises(ValueError):
        LinkedIn().fetch(make_ctx(rec))
    assert len(rec.requests) == 1


def test_a_200_challenge_page_is_not_read_as_no_jobs():
    challenge = "<html><head><meta http-equiv='refresh' content='1;url=https://www.linkedin.com'><script>x()</script></head></html>"
    with pytest.raises(ValueError):
        LinkedIn().fetch(make_ctx(Recorder(search=challenge)))


# ---- job pages --------------------------------------------------------------


def test_detail_fills_description_type_and_external_apply_link():
    detail = parse_detail(fixture("linkedin_job.html"))
    assert detail.employment_type == "Full-time"
    assert detail.apply_url == "https://careers.example.com/jobs/backend-engineer?src=li"
    text = detail.description
    assert "<" not in text and "&amp;" not in text and "&nbsp;" not in text
    assert "We build data pipelines & the APIs on top of them." in text
    assert "- Design services in Python & Postgres" in text
    assert "under 200 ms" in text
    assert "careers@example.com" in text
    assert "Remote within the US." in text                    # a nested <div> does not cut the text short
    assert "Show more" not in text and "Show less" not in text  # the buttons are outside the markup block
    assert "Full-time" not in text and "Mid-Senior" not in text  # the criteria list is not description


def test_detail_without_employment_type_or_external_link():
    detail = parse_detail(fixture("linkedin_job_easy_apply.html"))
    assert detail.description == "We are looking for a Kotlin developer for our Android team in Lahore."
    assert detail.employment_type is None
    assert detail.apply_url is None  # the apply link only leads back to LinkedIn


def test_detail_without_a_description_raises():
    with pytest.raises(ValueError):
        parse_detail("<html><body><h2>Sign in to see this job</h2></body></html>")
    with pytest.raises(ValueError):
        parse_detail('<div class="show-more-less-html__markup">  </div>')
    with pytest.raises(ValueError):
        parse_detail(None)  # type: ignore[arg-type]


def test_description_is_found_when_the_markup_sits_on_one_line():
    page = '<div class="x"><div class="show-more-less-html__markup a">One<br>Two <b>three</b></div></div><p>other</p>'
    assert parse_detail(page).description == "One\nTwo three"


def test_external_apply_url_variants():
    wrapped = "https://www.linkedin.com/jobs/view/externalApply/1?url=https%3A%2F%2Fjobs.example.org%2Fa%2Fb&urlHash=x"
    assert external_apply_url(f'"{wrapped}"') == "https://jobs.example.org/a/b"
    assert external_apply_url("https://boards.example.com/apply/1") == "https://boards.example.com/apply/1"  # direct link
    assert external_apply_url("https://www.linkedin.com/jobs/view/externalApply/1?urlHash=x") is None
    assert external_apply_url("https://www.linkedin.com/jobs/view/externalApply/1?url=https%3A%2F%2Fwww.linkedin.com%2Fjobs") is None
    assert external_apply_url("https://www.linkedin.com/jobs/view/externalApply/1?url=javascript%3Aalert(1)") is None
    assert external_apply_url("") is None


def test_fetch_details_returns_a_completed_copy():
    rec = Recorder()
    job = cards()[1]
    done = LinkedIn().fetch_details(make_ctx(rec), job)
    assert [r.url.path for r in rec.requests] == [DETAIL_PATH + "4400000002"]
    assert done is not job and job.details_needed is True and job.description == ""  # the original is untouched
    assert done.details_needed is False
    assert "We build data pipelines" in done.description
    assert done.employment_type == "Full-time"
    assert done.apply_url == "https://careers.example.com/jobs/backend-engineer?src=li"
    assert (done.source_id, done.url, done.title, done.company, done.location, done.posted_at) == (
        job.source_id, job.url, job.title, job.company, job.location, job.posted_at,
    )


def test_fetch_details_keeps_what_the_job_had_when_the_page_has_nothing_new():
    job = cards()[5]
    done = LinkedIn().fetch_details(make_ctx(Recorder(detail=fixture("linkedin_job_easy_apply.html"))), job)
    assert done.employment_type is None and done.apply_url is None
    assert done.description.startswith("We are looking for a Kotlin developer")


def test_details_throttled_defers_this_job_and_every_later_one_without_requests():
    rec = Recorder(detail_status=429)
    ctx = make_ctx(rec)
    jobs = cards()
    with pytest.raises(SourceTimeout):  # the pipeline retries a deferred job next run
        LinkedIn().fetch_details(ctx, jobs[0])
    with pytest.raises(SourceTimeout):
        LinkedIn().fetch_details(ctx, jobs[1])
    with pytest.raises(SourceTimeout):
        LinkedIn().fetch_details(ctx, jobs[2])
    assert len(rec.details) == 1  # one refused request, then nothing more


def test_details_999_is_also_a_throttle():
    rec = Recorder(detail_status=999)
    with pytest.raises(SourceTimeout):
        LinkedIn().fetch_details(make_ctx(rec), cards()[0])
    assert len(rec.details) == 1


def test_details_other_errors_raise_for_that_job_only():
    rec = Recorder(detail_status=404)
    ctx = make_ctx(rec)
    with pytest.raises(httpx.HTTPStatusError):
        LinkedIn().fetch_details(ctx, cards()[0])
    rec.detail_status = 200
    assert LinkedIn().fetch_details(ctx, cards()[1]).details_needed is False  # the next job is still tried


def test_details_page_without_a_description_raises_value_error():
    rec = Recorder(detail="<html><body>Sign in</body></html>")
    with pytest.raises(ValueError):
        LinkedIn().fetch_details(make_ctx(rec), cards()[0])


# ---- the source -------------------------------------------------------------


def test_source_settings_and_registration():
    assert LinkedIn.id == "linkedin"
    assert LinkedIn.default_interval_minutes == 5
    assert LinkedIn.gives_post_time is True
    assert LinkedIn.free_text is False
    assert 30 <= LinkedIn.timeout_seconds <= 90
    assert isinstance(all_sources()["linkedin"], LinkedIn)
    assert linkedin.SOURCES == [LinkedIn]


def test_config_file_is_public_safe():
    text = (Path(__file__).parents[2] / "config" / "linkedin.yaml").read_text(encoding="utf-8")
    assert "@" not in text and not re.search(r"\d{7,}", text)
