"""Glassdoor adapter (JobSpy): mapping, the search plan and failure handling.

No network: scrape_jobs is replaced by a fake that returns tables built from
fixtures/glassdoor.json. That file is trimmed from real JobSpy 1.5.0 answers of 14 Dec 2026
(same ids, links, place spelling and tags), with every company, address and text made up and
only example addresses in it. Keys left out of a row are missing cells.
"""

from __future__ import annotations

import json
import logging
import re
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import pytest
from jobspy.model import JobPost

from collector.log import describe_error
from collector.sources import glassdoor, indeed
from collector.sources.base import FetchContext, SourceTimeout
from collector.sources.glassdoor import (
    Glassdoor,
    GlassdoorSearchError,
    estimated_requests,
    hours_old,
    keyword_query,
    load_config,
    parse_rows,
    search_plan,
)
from collector.sources.indeed import Indeed
from collector.sources.registry import all_sources

FIXTURES = Path(__file__).parent / "fixtures"
COLUMNS = list(JobPost.model_fields)  # what JobSpy's table has, in order
NOW = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)
FIXTURE = json.loads((FIXTURES / "glassdoor.json").read_text(encoding="utf-8"))
BLOCKED = {"glassdoor": "response status code 429 (blocked: use a proxy)"}
UNSUPPORTED = {"glassdoor": ["country_indeed pakistan isn't supported, skipping it"]}
DETAILS_FAILED = {"glassdoor": ["job details: response status code 403 (blocked: use a proxy)"]}

# The three searches of config/glassdoor.yaml, by what JobSpy is asked: (site, remote).
PK, US, UK = ("usa", False), ("usa", True), ("uk", True)


def frame(rows, errors=None, warnings=None):
    """A table like scrape_jobs returns: every JobSpy column, dates as date objects, NaN for gaps."""
    fixed = [
        dict(r, date_posted=date.fromisoformat(r["date_posted"])) if isinstance(r.get("date_posted"), str) else r
        for r in rows
    ]
    table = pd.DataFrame(fixed, columns=COLUMNS)
    table.attrs = {"errors": errors or {}, "warnings": warnings or {}}
    return table


def fixture_frames():
    return {PK: frame(FIXTURE["pk"]), US: frame(FIXTURE["us_remote"]), UK: frame(FIXTURE["uk_remote"])}


class FakeJobSpy:
    """Stands in for scrape_jobs: one answer per (site, remote); an Exception is raised."""

    def __init__(self, answers):
        self.answers = answers
        self.calls = []

    def __call__(self, **kwargs):
        self.calls.append(kwargs)
        answer = self.answers[(kwargs["country_indeed"], kwargs["is_remote"])]
        if isinstance(answer, Exception):
            raise answer
        return answer


@pytest.fixture
def jobspy(monkeypatch):
    fake = FakeJobSpy(fixture_frames())
    monkeypatch.setattr(glassdoor, "scrape_jobs", fake)
    return fake


def make_ctx(gap=timedelta(minutes=45), timeout=120.0):
    return FetchContext(None, NOW, NOW - gap, None, timeout)  # no HTTP client: this source makes no ctx.get calls


def pk_jobs():
    return parse_rows(frame(FIXTURE["pk"]))


def answers_all(answer):
    return {PK: answer, US: answer, UK: answer}


# ---- config and the search plan -------------------------------------------------------------


def test_keyword_query_quotes_phrases_only():
    assert keyword_query(["developer", "software engineer", "python"]) == 'developer OR "software engineer" OR python'
    assert keyword_query([" react ", "", "machine learning"]) == 'react OR "machine learning"'


def test_config_file_gives_three_searches():
    config = load_config()
    plan = search_plan(config)
    assert [(s.id, s.country, s.location, s.remote) for s in plan] == [
        ("pk", "usa", "Pakistan", False),   # JobSpy has no Glassdoor site for Pakistan: glassdoor.com + the place
        ("us_remote", "usa", None, True),
        ("uk_remote", "uk", None, True),
    ]
    assert all(s.results_wanted == 100 for s in plan)  # one search page
    # The two remote searches use the default list; Pakistan has a longer list of its own.
    assert plan[1].query == plan[2].query == keyword_query(config["roles"])
    pk_roles = next(s for s in config["searches"] if s["id"] == "pk")["roles"]
    assert plan[0].query == keyword_query(pk_roles)
    assert set(config["roles"]) < set(pk_roles)
    assert " OR " in plan[0].query and '"software engineer"' in plan[0].query


def test_roles_are_plain_public_words():
    config = load_config()
    lists = [config["roles"]] + [s["roles"] for s in config["searches"] if "roles" in s]
    for roles in lists:
        for role in roles:
            assert isinstance(role, str) and role == role.strip().lower() and '"' not in role and "@" not in role


def test_window_range_follows_the_config():
    config = load_config()
    assert (config["min_hours"], config["max_hours"]) == (1, 48)
    assert hours_old(NOW, NOW - timedelta(minutes=20), config) == 1
    assert hours_old(NOW, NOW - timedelta(hours=30), config) == 30
    assert hours_old(NOW, NOW - timedelta(days=5), config) == 48


def test_config_without_roles_or_searches_is_rejected(tmp_path):
    path = tmp_path / "glassdoor.yaml"
    path.write_text("searches: [{id: a, country: usa}]\n", encoding="utf-8")
    with pytest.raises(ValueError):
        load_config(path)
    path.write_text("roles: [developer]\n", encoding="utf-8")
    with pytest.raises(ValueError):
        load_config(path)


def test_estimated_requests_counts_place_search_and_texts():
    pk = search_plan(load_config())[0]
    remote = search_plan(load_config())[1]
    assert estimated_requests(pk, 0, False) == 2        # place lookup + search page
    assert estimated_requests(remote, 0, False) == 1    # no place
    assert estimated_requests(pk, 56, True) == 2 + 3    # 56 jobs: texts 25 at a time
    assert estimated_requests(pk, 25, True) == 2 + 1
    assert estimated_requests(pk, 26, True) == 2 + 2
    assert estimated_requests(pk, 56, False) == 2       # texts switched off
    assert estimated_requests(pk, 0, True) == 2         # nothing found: no text request


# ---- the run: calls and their parameters ----------------------------------------------------


@pytest.mark.parametrize(
    "gap, expected_hours",
    [(timedelta(hours=1), 1), (timedelta(hours=30), 30), (timedelta(days=5), 48)],
)
def test_each_search_is_one_call_with_the_window(jobspy, gap, expected_hours):
    ctx = make_ctx(gap)
    Glassdoor().fetch(ctx)
    plan = search_plan(load_config())
    common = {
        "site_name": "glassdoor",
        "hours_old": expected_hours,
        "results_wanted": 100,
        "fetch_description": True,
        "description_format": "html",
        "verbose": None,
    }
    assert jobspy.calls == [
        {**common, "search_term": plan[0].query, "country_indeed": "usa", "location": "Pakistan", "is_remote": False},
        {**common, "search_term": plan[1].query, "country_indeed": "usa", "location": None, "is_remote": True},
        {**common, "search_term": plan[2].query, "country_indeed": "uk", "location": None, "is_remote": True},
    ]


def test_requests_are_counted_per_place_search_and_text_batch(jobspy):
    ctx = make_ctx()
    Glassdoor().fetch(ctx)
    # pk: place + page + one batch of texts (4 jobs); US remote: page + texts; UK remote: page + texts.
    assert ctx.requests == 3 + 2 + 2


def test_without_job_texts_a_search_is_only_the_place_and_the_page(jobspy, monkeypatch):
    config = dict(load_config(), fetch_description=False)
    monkeypatch.setattr(glassdoor, "load_config", lambda: config)
    ctx = make_ctx()
    Glassdoor().fetch(ctx)
    assert all(call["fetch_description"] is False for call in jobspy.calls)
    assert ctx.requests == 2 + 1 + 1


def test_fetch_returns_every_job_once_across_searches(jobspy):
    jobs = Glassdoor().fetch(make_ctx())
    # 8 rows in the three tables; the Springfield job came back from both remote searches.
    assert [j.source_id for j in jobs] == [
        "1010000000001", "1010000000002", "1010000000003", "1010000000004",
        "1010000000011", "1010000000012", "1010000000021",
    ]
    assert [j.extra["search"] for j in jobs] == ["pk"] * 4 + ["us_remote"] * 2 + ["uk_remote"]
    assert all(j.source == "glassdoor" for j in jobs)


def test_date_only_post_times_are_no_older_than_the_asked_window(jobspy):
    # A 45-minute gap asks for the last hour: a job dated today (midnight UTC, 12 hours ago)
    # is new to us, so it gets the window start instead.
    jobs = Glassdoor().fetch(make_ctx(gap=timedelta(minutes=45)))
    floor = NOW - timedelta(hours=1)
    assert jobs and all(j.posted_at is None or j.posted_at >= floor for j in jobs)
    assert any(j.posted_at == floor for j in jobs)


def test_a_wide_window_keeps_the_dates(jobspy):
    jobs = {j.source_id: j for j in Glassdoor().fetch(make_ctx(gap=timedelta(days=5)))}  # 48 hours
    assert jobs["1010000000003"].posted_at == datetime(2026, 12, 13, tzinfo=timezone.utc)
    assert jobs["1010000000001"].posted_at == datetime(2026, 12, 14, tzinfo=timezone.utc)


def test_a_job_seen_twice_keeps_the_first_copy_and_gains_the_remote_flag(monkeypatch):
    first = dict(FIXTURE["pk"][0])                       # an on-site row ...
    second = dict(first, is_remote=True)                 # ... that a remote search tagged remote
    answers = {PK: frame([first]), US: frame([second]), UK: frame([])}
    monkeypatch.setattr(glassdoor, "scrape_jobs", FakeJobSpy(answers))
    jobs = Glassdoor().fetch(make_ctx())
    assert len(jobs) == 1
    assert jobs[0].extra["search"] == "pk"
    assert jobs[0].is_remote is True


# ---- mapping a row --------------------------------------------------------------------------


def test_mapped_fields_of_a_pakistan_row():
    job = pk_jobs()[0]
    assert job.source == "glassdoor" and job.seen_key == "glassdoor:1010000000001"
    assert job.url == "https://www.glassdoor.com/job-listing/j?jl=1010000000001"
    assert job.title == "Junior AI Engineer (Computer Vision & Agentic AI)"
    assert job.company == "Acme Vision Labs"
    assert job.location == "Karāchi, Pakistan"
    assert job.posted_at == datetime(2026, 12, 14, tzinfo=timezone.utc)
    assert job.employment_type == "Full-time"
    assert job.apply_url is None            # Glassdoor gives no employer link
    assert job.is_remote is None            # on-site search, no remote tag: unknown
    assert job.free_text is False and job.details_needed is False
    assert job.extra == {}                   # no search was given to parse_rows


def test_the_companys_website_is_not_an_apply_link():
    # The fixture row has company_url_direct (the company's site); it is not where to apply.
    assert pk_jobs()[0].apply_url is None


def test_description_is_plain_text_and_keeps_the_apply_address():
    text = pk_jobs()[0].description
    assert "<" not in text and "&amp;" not in text
    assert "Build & fine-tune vision models for detection & OCR." in text
    assert "\n- Prepare and annotate image datasets." in text
    assert "How to Apply: Send your updated CV to careers@example.com" in text


def test_description_with_line_breaks_only():
    text = pk_jobs()[1].description
    assert "Stack: Next.js, TypeScript, Node.js" in text and "Experience: 1-2 years" in text
    assert "<" not in text


def test_a_hidden_mailto_address_is_kept():
    us = parse_rows(frame(FIXTURE["us_remote"]))
    assert "(jobs@example.org)" in us[0].description
    assert "- 2+ years with Python\n- Experience with \"MLOps\"" in us[0].description


def test_employment_types_use_readable_names():
    jobs = pk_jobs()
    assert [j.employment_type for j in jobs] == ["Full-time", "Full-time, Part-time", "Contract", None]


def test_missing_cells_become_none_not_the_text_nan():
    job = pk_jobs()[2]  # no text, as when the text request had nothing for a job
    assert job.description == ""
    assert job.employment_type == "Contract"
    job = pk_jobs()[3]  # no job type
    assert job.employment_type is None
    for each in pk_jobs():
        for value in (each.title, each.location, each.url, each.source_id, each.company):
            assert "nan" not in value.lower() and "none" not in value.lower()


def test_remote_rows_without_a_place_have_no_location():
    jobs = parse_rows(frame(FIXTURE["us_remote"]))
    assert jobs[0].location is None          # Glassdoor calls the place "Remote": JobSpy leaves it out
    assert jobs[1].location == "Springfield, IL, USA"


def test_uk_rows_keep_their_site_link():
    job = parse_rows(frame(FIXTURE["uk_remote"]))[0]
    assert job.url == "https://www.glassdoor.co.uk/job-listing/j?jl=1010000000021"
    assert job.location == "London, England, UK"


def test_remote_flag_follows_the_search_and_the_row():
    assert [j.is_remote for j in pk_jobs()] == [None, None, None, None]
    # The same rows found by a remote search are remote.
    remote_search = indeed.Search("us_remote", "usa", None, True, "q", 100)
    assert [j.is_remote for j in parse_rows(frame(FIXTURE["pk"]), remote_search)] == [True] * 4
    # An on-site search still passes on a row Glassdoor tagged remote.
    tagged = dict(FIXTURE["pk"][0], is_remote=True)
    assert parse_rows(frame([tagged]))[0].is_remote is True
    assert [j.is_remote for j in parse_rows(frame(FIXTURE["us_remote"]))] == [True, True]


def test_pandas_na_and_nat_cells_are_missing_too():
    row = dict(FIXTURE["pk"][0], company=pd.NA, date_posted=pd.NaT, job_type=float("nan"), location=None)
    table = pd.DataFrame([row], columns=COLUMNS)
    job = parse_rows(table)[0]
    assert (job.company, job.posted_at, job.employment_type, job.location) == (None, None, None, None)


def test_a_row_without_key_title_or_link_is_skipped():
    rows = [
        dict(FIXTURE["pk"][0], id="gd-1010000000009", title="   "),
        dict(FIXTURE["pk"][0], id="gd-1010000000008", job_url=None),
        dict(FIXTURE["pk"][0], id=None, job_url="https://www.glassdoor.com/job-listing/j"),
        dict(FIXTURE["pk"][0], id="gd-1010000000007"),
    ]
    assert [j.source_id for j in parse_rows(frame(rows))] == ["1010000000007"]


def test_the_job_key_falls_back_to_the_link_and_keeps_an_id_without_prefix():
    link_only = dict(FIXTURE["pk"][0], id=None, job_url="https://www.glassdoor.com/job-listing/j?jl=1010000000555")
    bare = dict(FIXTURE["pk"][0], id="1010000000666", job_url="https://www.glassdoor.com/job-listing/j?jl=1010000000666")
    assert [j.source_id for j in parse_rows(frame([link_only, bare]))] == ["1010000000555", "1010000000666"]


def test_rows_in_one_table_with_the_same_key_come_back_once():
    rows = [FIXTURE["pk"][0], dict(FIXTURE["pk"][0], title="Different Title")]
    jobs = parse_rows(frame(rows))
    assert len(jobs) == 1 and jobs[0].title == "Junior AI Engineer (Computer Vision & Agentic AI)"


def test_empty_table_gives_no_jobs():
    assert parse_rows(frame([])) == []
    assert parse_rows(None) == []


# ---- failures -------------------------------------------------------------------------------


def test_a_refused_search_is_a_failure_not_zero_jobs(monkeypatch):
    # JobSpy does not raise on a block: it returns an empty table and records the error in attrs.
    monkeypatch.setattr(glassdoor, "scrape_jobs", FakeJobSpy(answers_all(frame([], errors=BLOCKED))))
    with pytest.raises(GlassdoorSearchError) as caught:
        Glassdoor().fetch(make_ctx())
    assert caught.value.status_code == 429
    assert describe_error(caught.value) == "GlassdoorSearchError status=429"
    assert str(caught.value) == ""


def test_a_place_that_was_not_found_is_a_failure(monkeypatch):
    broken = frame([], errors={"glassdoor": "location 'Nowhere' not found"})
    monkeypatch.setattr(glassdoor, "scrape_jobs", FakeJobSpy(answers_all(broken)))
    with pytest.raises(GlassdoorSearchError) as caught:
        Glassdoor().fetch(make_ctx())
    assert caught.value.status_code is None
    assert describe_error(caught.value) == "GlassdoorSearchError"


def test_a_search_that_never_ran_is_a_failure(monkeypatch):
    # An unsupported site: JobSpy only warns and returns an empty table (seen live for Pakistan).
    skipped = frame([], warnings=UNSUPPORTED)
    monkeypatch.setattr(glassdoor, "scrape_jobs", FakeJobSpy(answers_all(skipped)))
    with pytest.raises(GlassdoorSearchError):
        Glassdoor().fetch(make_ctx())


def test_rows_that_cannot_be_read_are_a_failure(monkeypatch):
    # Rows came back, but every one lacks a title: Glassdoor or JobSpy changed its answer.
    unreadable = frame([dict(r, title=None) for r in FIXTURE["pk"]])
    monkeypatch.setattr(glassdoor, "scrape_jobs", FakeJobSpy(answers_all(unreadable)))
    with pytest.raises(GlassdoorSearchError):
        Glassdoor().fetch(make_ctx())


def test_a_failed_text_request_is_a_failure_so_the_jobs_are_not_recorded_without_text(monkeypatch):
    # JobSpy only warns ("job details: ...") and returns the rows without their texts.
    no_text = frame([{k: v for k, v in r.items() if k != "description"} for r in FIXTURE["pk"]], warnings=DETAILS_FAILED)
    monkeypatch.setattr(glassdoor, "scrape_jobs", FakeJobSpy(answers_all(no_text)))
    with pytest.raises(GlassdoorSearchError) as caught:
        Glassdoor().fetch(make_ctx())
    assert caught.value.status_code == 403


def test_a_warning_with_all_the_texts_present_is_not_a_failure(monkeypatch):
    answers = fixture_frames()
    answers[US] = frame(FIXTURE["us_remote"], warnings={"glassdoor": ["something minor"]})
    monkeypatch.setattr(glassdoor, "scrape_jobs", FakeJobSpy(answers))
    assert len(Glassdoor().fetch(make_ctx())) == 7


def test_missing_texts_without_a_warning_are_not_a_failure(monkeypatch):
    # The fixture's third Pakistan row has no text and JobSpy said nothing: keep it as it is.
    monkeypatch.setattr(glassdoor, "scrape_jobs", FakeJobSpy(fixture_frames()))
    jobs = {j.source_id: j for j in Glassdoor().fetch(make_ctx())}
    assert jobs["1010000000003"].description == ""


def test_texts_are_not_required_when_not_asked_for(monkeypatch):
    config = dict(load_config(), fetch_description=False)
    monkeypatch.setattr(glassdoor, "load_config", lambda: config)
    no_text = frame([{k: v for k, v in r.items() if k != "description"} for r in FIXTURE["pk"]], warnings=DETAILS_FAILED)
    answers = fixture_frames()
    answers[PK] = no_text
    monkeypatch.setattr(glassdoor, "scrape_jobs", FakeJobSpy(answers))
    assert len(Glassdoor().fetch(make_ctx())) == 7


def test_every_search_failing_raises_the_first_error(monkeypatch):
    boom = FakeJobSpy({PK: ValueError("a private title"), US: KeyError("x"), UK: KeyError("y")})
    monkeypatch.setattr(glassdoor, "scrape_jobs", boom)
    ctx = make_ctx()
    with pytest.raises(ValueError):
        Glassdoor().fetch(ctx)
    assert len(boom.calls) == 3  # the others were still tried
    assert ctx.requests == 2 + 1 + 1


def test_some_searches_failing_returns_the_rest_and_counts_the_failure(monkeypatch, caplog):
    answers = fixture_frames()
    answers[PK] = frame([], errors=BLOCKED)
    monkeypatch.setattr(glassdoor, "scrape_jobs", FakeJobSpy(answers))
    caplog.set_level(logging.INFO, logger="collector.glassdoor")
    jobs = Glassdoor().fetch(make_ctx())
    assert [j.source_id for j in jobs] == ["1010000000011", "1010000000012", "1010000000021"]
    assert [r.getMessage() for r in caplog.records] == [
        "glassdoor: searches=3 failed=1 skipped=0 window_hours=1 unique=3",
        "glassdoor: 1 of 3 searches failed: GlassdoorSearchError status=429",
    ]


def test_an_exception_in_one_search_does_not_stop_the_next(monkeypatch):
    answers = fixture_frames()
    answers[PK] = RuntimeError("boom")
    monkeypatch.setattr(glassdoor, "scrape_jobs", FakeJobSpy(answers))
    assert len(Glassdoor().fetch(make_ctx())) == 3


def test_a_quiet_window_is_not_a_failure(monkeypatch, caplog):
    monkeypatch.setattr(glassdoor, "scrape_jobs", FakeJobSpy(answers_all(frame([]))))
    caplog.set_level(logging.INFO, logger="collector.glassdoor")
    ctx = make_ctx()
    assert Glassdoor().fetch(ctx) == []
    assert [r.getMessage() for r in caplog.records] == [
        "glassdoor: searches=3 failed=0 skipped=0 window_hours=1 unique=0"
    ]
    assert ctx.requests == 2 + 1 + 1  # no jobs, so no text requests


def test_searches_left_are_skipped_when_time_is_short(monkeypatch):
    fake = FakeJobSpy(fixture_frames())
    ctx = make_ctx()

    def slow(**kwargs):
        ctx.deadline = time.monotonic() + 5  # the first search used up the budget
        return fake(**kwargs)

    monkeypatch.setattr(glassdoor, "scrape_jobs", slow)
    jobs = Glassdoor().fetch(ctx)
    assert len(fake.calls) == 1
    assert [j.source_id for j in jobs] == ["1010000000001", "1010000000002", "1010000000003", "1010000000004"]


def test_no_time_at_all_before_the_first_search_is_a_timeout(jobspy):
    ctx = make_ctx()
    ctx.deadline = time.monotonic() - 1
    with pytest.raises(SourceTimeout):
        Glassdoor().fetch(ctx)
    assert jobspy.calls == [] and ctx.requests == 0


def test_the_first_search_still_runs_when_time_is_short_but_not_over(jobspy):
    ctx = make_ctx()
    ctx.deadline = time.monotonic() + 5  # less than min_seconds_left, but not over
    jobs = Glassdoor().fetch(ctx)
    assert len(jobspy.calls) == 1 and len(jobs) == 4


# ---- logging --------------------------------------------------------------------------------


def test_the_run_log_has_counts_only(jobspy, caplog):
    caplog.set_level(logging.DEBUG)
    Glassdoor().fetch(make_ctx())
    text = caplog.text
    assert "glassdoor: searches=3 failed=0 skipped=0 window_hours=1 unique=7" in text
    for private in ("Acme", "Tidepool", "Quillfeather", "Northwind", "Harwell", "Developer", "Engineer", "example.", "@"):
        assert private not in text


def test_jobspys_own_glassdoor_logs_are_counted_but_never_passed_on():
    class Printer(logging.Handler):  # stands in for the run log's handler on the root logger
        def __init__(self):
            super().__init__(level=logging.NOTSET)
            self.lines = []

        def emit(self, record):
            self.lines.append(record.getMessage())

    glassdoor.silence_glassdoor()
    root = logging.getLogger()
    printer = Printer()
    root.addHandler(printer)
    try:
        mine = glassdoor._counter.warnings, glassdoor._counter.errors
        indeeds = indeed._counter.warnings, indeed._counter.errors
        logging.getLogger("jobspy.glassdoor").warning("skipping job: a private title and company")
        logging.getLogger("jobspy.glassdoor").error("API error: a private search term")
        logging.getLogger("jobspy.glassdoor").info("search page: 1")
    finally:
        root.removeHandler(printer)
    assert printer.lines == []
    assert (glassdoor._counter.warnings, glassdoor._counter.errors) == (mine[0] + 1, mine[1] + 1)
    # Indeed's own counter does not see Glassdoor's warnings: a quiet Indeed search stays quiet.
    assert (indeed._counter.warnings, indeed._counter.errors) == indeeds


def test_glassdoor_warnings_do_not_make_a_quiet_indeed_search_look_failed(monkeypatch):
    indeed.silence_jobspy()
    glassdoor.silence_glassdoor()

    def noisy_empty_search(**kwargs):
        logging.getLogger("jobspy.glassdoor").warning("skipping job: a private title")  # another source, same moment
        empty = pd.DataFrame([], columns=COLUMNS)
        empty.attrs = {"errors": {}, "warnings": {}}
        return empty

    monkeypatch.setattr(indeed, "scrape_jobs", noisy_empty_search)
    search = indeed.Search("pk", "pakistan", "Pakistan", False, "q", 100)
    assert indeed.run_search(search, 1) == []  # no IndeedSearchError


# ---- the source itself ----------------------------------------------------------------------


def test_fixture_columns_are_all_jobspy_columns():
    for rows in FIXTURE.values():
        for row in rows:
            assert set(row) <= set(COLUMNS)


def test_fixture_has_no_personal_data():
    text = json.dumps(FIXTURE)
    for address in re.findall(r"[\w.+-]+@[\w.-]+", text):
        assert address.endswith(("@example.com", "@example.org"))
    assert "+92" not in text and "whatsapp" not in text.lower()


def test_source_settings_and_registration():
    assert Glassdoor.id == "glassdoor"
    assert Glassdoor.default_interval_minutes == 60
    assert Glassdoor.default_enabled is False   # a trial: its sources row starts switched off
    assert Glassdoor.gives_post_time is True
    assert Glassdoor.timeout_seconds == 120
    assert Glassdoor.free_text is False
    assert isinstance(all_sources()["glassdoor"], Glassdoor)
    assert Indeed.default_enabled is True       # the new attribute leaves the others alone
