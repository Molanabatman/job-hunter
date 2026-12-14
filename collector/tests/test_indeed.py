"""Indeed adapter (JobSpy): mapping, the search plan and failure handling.

No network: scrape_jobs is replaced by a fake that returns tables built from
fixtures/indeed.json. That file is made up, in the shape JobSpy 1.5.0 returns
(one JobPost column set per row; keys left out are missing cells).
"""

from __future__ import annotations

import json
import logging
import subprocess
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import pytest
from jobspy.model import JobPost

from collector.log import describe_error
from collector.sources import indeed
from collector.sources.base import FetchContext, SourceTimeout
from collector.sources.indeed import (
    Indeed,
    IndeedSearchError,
    hours_old,
    load_config,
    parse_rows,
    search_plan,
    title_query,
)
from collector.sources.registry import all_sources

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = Path(__file__).parent / "fixtures"
COLUMNS = list(JobPost.model_fields)  # what JobSpy's table has, in order
NOW = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)
FIXTURE = json.loads((FIXTURES / "indeed.json").read_text(encoding="utf-8"))
BLOCKED = {"indeed": "response status code 429 (blocked: use a proxy)"}


def frame(rows, errors=None):
    """A table like scrape_jobs returns: every JobSpy column, dates as date objects, NaN for gaps."""
    fixed = [
        dict(r, date_posted=date.fromisoformat(r["date_posted"])) if isinstance(r.get("date_posted"), str) else r
        for r in rows
    ]
    table = pd.DataFrame(fixed, columns=COLUMNS)
    table.attrs = {"errors": errors or {}, "warnings": {}}
    return table


def fixture_frames():
    return {
        "pakistan": frame(FIXTURE["pk"]),
        "usa": frame(FIXTURE["us_remote"]),
        "uk": frame(FIXTURE["uk_remote"]),
    }


class FakeJobSpy:
    """Stands in for scrape_jobs: one answer per country; an Exception is raised."""

    def __init__(self, answers):
        self.answers = answers
        self.calls = []

    def __call__(self, **kwargs):
        self.calls.append(kwargs)
        answer = self.answers[kwargs["country_indeed"]]
        if isinstance(answer, Exception):
            raise answer
        return answer


@pytest.fixture
def jobspy(monkeypatch):
    fake = FakeJobSpy(fixture_frames())
    monkeypatch.setattr(indeed, "scrape_jobs", fake)
    return fake


def make_ctx(gap=timedelta(minutes=45), timeout=120.0):
    return FetchContext(None, NOW, NOW - gap, None, timeout)  # no HTTP client: this source makes no ctx.get calls


def by_id(jobs):
    return {j.source_id: j for j in jobs}


def pk_jobs():
    return parse_rows(frame(FIXTURE["pk"]))


# ---- config and the search plan -------------------------------------------------------------


def test_title_query_quotes_phrases_only():
    assert title_query(["software", "full stack", "node.js"]) == 'title:(software OR "full stack" OR node.js)'
    assert title_query([" python ", "", "machine learning"]) == 'title:(python OR "machine learning")'


def test_config_file_gives_three_searches_with_one_title_query():
    config = load_config()
    plan = search_plan(config)
    assert [(s.id, s.country, s.location, s.remote) for s in plan] == [
        ("pk", "pakistan", "Pakistan", False),
        ("us_remote", "usa", None, True),
        ("uk_remote", "uk", None, True),
    ]
    query = plan[0].query
    assert query == plan[1].query == plan[2].query
    assert query.startswith("title:(") and query.endswith(")") and " OR " in query
    for role in config["roles"]:
        assert (f'"{role}"' if " " in role else role) in query
    assert all(s.results_wanted == 100 for s in plan)  # one page of 100 is the same single request


def test_roles_are_plain_public_words():
    for role in load_config()["roles"]:
        assert isinstance(role, str) and role == role.strip().lower() and '"' not in role and "@" not in role


@pytest.mark.parametrize(
    "gap, expected",
    [
        (timedelta(minutes=20), 1),     # never below the minimum
        (timedelta(hours=1), 1),
        (timedelta(minutes=61), 2),     # rounded up
        (timedelta(hours=30), 30),
        (timedelta(days=5), 48),        # never above the maximum
        (timedelta(0), 1),
    ],
)
def test_hours_old_rounds_up_and_stays_in_range(gap, expected):
    assert hours_old(NOW, NOW - gap, load_config()) == expected


def test_hours_old_follows_the_config_range():
    config = {"min_hours": 3, "max_hours": 24}
    assert hours_old(NOW, NOW - timedelta(hours=1), config) == 3
    assert hours_old(NOW, NOW - timedelta(days=2), config) == 24


def test_config_without_roles_or_searches_is_rejected(tmp_path):
    path = tmp_path / "indeed.yaml"
    path.write_text("searches: [{id: a, country: usa}]\n", encoding="utf-8")
    with pytest.raises(ValueError):
        load_config(path)


# ---- the run: calls and their parameters ----------------------------------------------------


@pytest.mark.parametrize(
    "gap, expected_hours",
    [(timedelta(hours=1), 1), (timedelta(hours=30), 30), (timedelta(days=5), 48)],
)
def test_each_search_is_one_call_with_the_window(jobspy, gap, expected_hours):
    ctx = make_ctx(gap)
    Indeed().fetch(ctx)
    query = title_query(load_config()["roles"])
    common = {
        "site_name": "indeed",
        "search_term": query,
        "hours_old": expected_hours,
        "results_wanted": 100,
        "description_format": "html",
        "verbose": None,
    }
    assert jobspy.calls == [
        {**common, "country_indeed": "pakistan", "location": "Pakistan", "is_remote": False},
        {**common, "country_indeed": "usa", "location": None, "is_remote": True},
        {**common, "country_indeed": "uk", "location": None, "is_remote": True},
    ]
    assert ctx.requests == 3


def test_fetch_returns_every_job_once_across_searches(jobspy):
    jobs = Indeed().fetch(make_ctx())
    # 7 rows in the three tables; the Tidepool job came back from both remote searches.
    assert [j.source_id for j in jobs] == [
        "a1b2c3d4e5f60001", "a1b2c3d4e5f60002", "a1b2c3d4e5f60003",
        "b2c3d4e5f6a70001", "b2c3d4e5f6a70002", "c3d4e5f6a7b80001",
    ]
    assert [j.extra["search"] for j in jobs] == ["pk", "pk", "pk", "us_remote", "us_remote", "uk_remote"]
    assert all(j.source == "indeed" for j in jobs)


def test_date_only_post_times_are_no_older_than_the_asked_window(jobspy):
    # A 45-minute gap asks Indeed for the last hour: a job dated today (midnight UTC,
    # 12 hours ago) was indexed within that hour, so it gets the window start instead.
    jobs = Indeed().fetch(make_ctx(gap=timedelta(minutes=45)))
    floor = NOW - timedelta(hours=1)
    assert jobs and all(j.posted_at is None or j.posted_at >= floor for j in jobs)
    assert any(j.posted_at == floor for j in jobs)


def test_a_job_seen_twice_keeps_the_first_copy_and_gains_the_employer_link_and_remote_flag(monkeypatch):
    first = dict(FIXTURE["pk"][0])
    second = dict(first, is_remote=True, job_url_direct="https://apply.example.com/job-1")
    answers = {"pakistan": frame([first]), "usa": frame([second]), "uk": frame([])}
    monkeypatch.setattr(indeed, "scrape_jobs", FakeJobSpy(answers))
    jobs = Indeed().fetch(make_ctx())
    assert len(jobs) == 1
    assert jobs[0].extra["search"] == "pk"
    assert jobs[0].apply_url == "https://apply.example.com/job-1"
    assert jobs[0].is_remote is True


# ---- mapping a row --------------------------------------------------------------------------


def test_mapped_fields_of_a_pakistan_row():
    job = pk_jobs()[0]
    assert job.source == "indeed" and job.seen_key == "indeed:a1b2c3d4e5f60001"
    assert job.url == "https://pk.indeed.com/viewjob?jk=a1b2c3d4e5f60001"
    assert job.title == "Full Stack Developer (React & Node.js)"
    assert job.company == "Acme Analytics"
    assert job.location == "Lahore Johar Town, PPB, Pakistan"
    assert job.posted_at == datetime(2026, 12, 14, tzinfo=timezone.utc)
    assert job.employment_type == "Part-time, Full-time"
    assert job.apply_url is None
    assert job.is_remote is None            # on-site search, Indeed did not tag it remote: unknown
    assert job.free_text is False and job.details_needed is False
    assert job.extra == {}                   # no search was given to parse_rows


def test_description_is_plain_text():
    text = pk_jobs()[0].description
    assert "<" not in text and "&amp;" not in text and "&gt;" not in text and "&ndash;" not in text
    assert "Full Stack Developer (React & Node.js)" in text
    assert "PKR 150,000 – 190,000 per month" in text
    assert "\n- Build features in React & Node.js\n- Review pull requests\n- Handle > 10k requests a day" in text
    assert "Send your CV to careers@example.com." in text


def test_a_hidden_mailto_address_is_kept():
    assert "(jobs@example.com)" in pk_jobs()[1].description


def test_description_with_line_breaks_only():
    job = parse_rows(frame(FIXTURE["us_remote"]))[0]
    assert job.description.startswith("What you will do:\n\nBuild and monitor pricing models.")
    assert "- 2+ years with Python\n- Experience with \"MLOps\"" in job.description


def test_apply_url_is_the_employers_and_never_an_indeed_link():
    jobs = pk_jobs()
    assert jobs[1].apply_url == "https://careers.quillfeather.example.com/apply?job=2830"
    assert jobs[2].apply_url is None  # the row's direct link points back to Indeed
    us = parse_rows(frame(FIXTURE["us_remote"]))
    assert us[0].apply_url == "https://jobs.example.com/tidepool/41614"
    assert us[1].apply_url is None


def test_missing_cells_become_none_not_the_text_nan():
    job = pk_jobs()[2]  # a row with almost nothing but id, link, title, place and date
    assert job.company is None
    assert job.description == ""
    assert job.employment_type is None
    assert job.apply_url is None
    assert job.location == "Pakistan"
    for value in (job.title, job.location, job.url, job.source_id):
        assert "nan" not in value.lower() and "none" not in value.lower()


def test_pandas_na_and_nat_cells_are_missing_too():
    row = dict(FIXTURE["pk"][0], company=pd.NA, date_posted=pd.NaT, job_type=float("nan"), location=None)
    table = pd.DataFrame([row], columns=COLUMNS)
    job = parse_rows(table)[0]
    assert (job.company, job.posted_at, job.employment_type, job.location) == (None, None, None, None)


def test_a_row_without_key_title_or_link_is_skipped():
    rows = [
        dict(FIXTURE["pk"][0], id="in-a1b2c3d4e5f60009", title="   "),
        dict(FIXTURE["pk"][0], id="in-a1b2c3d4e5f60008", job_url=None),
        dict(FIXTURE["pk"][0], id=None, job_url="https://pk.indeed.com/viewjob"),
        dict(FIXTURE["pk"][0], id="in-a1b2c3d4e5f60007"),
    ]
    assert [j.source_id for j in parse_rows(frame(rows))] == ["a1b2c3d4e5f60007"]


def test_the_job_key_falls_back_to_the_link_and_keeps_an_id_without_prefix():
    link_only = dict(FIXTURE["pk"][0], id=None, job_url="https://pk.indeed.com/viewjob?jk=ffff000011112222")
    bare = dict(FIXTURE["pk"][0], id="abc123", job_url="https://pk.indeed.com/viewjob?jk=abc123")
    assert [j.source_id for j in parse_rows(frame([link_only, bare]))] == ["ffff000011112222", "abc123"]


def test_posted_time_is_midnight_utc_of_the_date():
    from collector.sources.indeed import _posted_at

    midnight = datetime(2026, 12, 14, tzinfo=timezone.utc)
    assert _posted_at(date(2026, 12, 14)) == midnight
    assert _posted_at("2026-12-14") == midnight
    assert _posted_at("2026-12-14T00:00:00.000") == midnight
    assert _posted_at(pd.Timestamp("2026-12-14 08:30")) == datetime(2026, 12, 14, 8, 30, tzinfo=timezone.utc)
    assert _posted_at("yesterday") is None
    assert _posted_at(None) is None


def test_remote_flag_follows_the_search_and_the_row():
    on_site = pk_jobs()
    assert [j.is_remote for j in on_site] == [None, None, None]
    # The same rows found by a remote search are remote.
    remote_search = indeed.Search("us_remote", "usa", None, True, "q", 100)
    assert [j.is_remote for j in parse_rows(frame(FIXTURE["pk"]), remote_search)] == [True, True, True]
    # An on-site search still passes on a row Indeed tagged remote.
    tagged = dict(FIXTURE["pk"][0], is_remote=True)
    assert parse_rows(frame([tagged]))[0].is_remote is True
    assert parse_rows(frame(FIXTURE["us_remote"]))[0].is_remote is True


def test_employment_type_uses_readable_names():
    from collector.sources.indeed import _employment

    assert _employment("fulltime") == "Full-time"
    assert _employment("parttime, fulltime, contract, internship") == "Part-time, Full-time, Contract, Internship"
    assert _employment("perdiem") == "Per diem"
    assert _employment("something_new") == "something_new"
    assert _employment("") is None and _employment(None) is None


def test_rows_in_one_table_with_the_same_key_come_back_once():
    rows = [FIXTURE["pk"][0], dict(FIXTURE["pk"][0], title="Different Title")]
    jobs = parse_rows(frame(rows))
    assert len(jobs) == 1 and jobs[0].title == "Full Stack Developer (React & Node.js)"


def test_empty_table_gives_no_jobs():
    assert parse_rows(frame([])) == []
    assert parse_rows(None) == []


# ---- failures -------------------------------------------------------------------------------


def test_a_refused_search_is_a_failure_not_zero_jobs(monkeypatch):
    # JobSpy does not raise on a block: it returns an empty table and records the error in attrs.
    blocked = frame([], errors=BLOCKED)
    monkeypatch.setattr(indeed, "scrape_jobs", FakeJobSpy({"pakistan": blocked, "usa": blocked, "uk": blocked}))
    with pytest.raises(IndeedSearchError) as caught:
        Indeed().fetch(make_ctx())
    assert caught.value.status_code == 429
    assert describe_error(caught.value) == "IndeedSearchError status=429"
    assert str(caught.value) == ""


def test_an_error_without_a_status_is_still_a_failure(monkeypatch):
    broken = frame([], errors={"indeed": "API error: [...]"})
    monkeypatch.setattr(indeed, "scrape_jobs", FakeJobSpy({"pakistan": broken, "usa": broken, "uk": broken}))
    with pytest.raises(IndeedSearchError) as caught:
        Indeed().fetch(make_ctx())
    assert caught.value.status_code is None
    assert describe_error(caught.value) == "IndeedSearchError"


def test_rows_that_cannot_be_read_are_a_failure(monkeypatch):
    # Rows came back, but every one lacks a title: Indeed or JobSpy changed its answer.
    unreadable = frame([dict(r, title=None) for r in FIXTURE["pk"]])
    monkeypatch.setattr(indeed, "scrape_jobs", FakeJobSpy({"pakistan": unreadable, "usa": unreadable, "uk": unreadable}))
    with pytest.raises(IndeedSearchError):
        Indeed().fetch(make_ctx())


def test_every_search_failing_raises_the_first_error(monkeypatch):
    boom = FakeJobSpy({"pakistan": ValueError("a private title"), "usa": KeyError("x"), "uk": KeyError("y")})
    monkeypatch.setattr(indeed, "scrape_jobs", boom)
    ctx = make_ctx()
    with pytest.raises(ValueError):
        Indeed().fetch(ctx)
    assert len(boom.calls) == 3 and ctx.requests == 3  # the others were still tried


def test_some_searches_failing_returns_the_rest_and_counts_the_failure(monkeypatch, caplog):
    answers = fixture_frames()
    answers["pakistan"] = frame([], errors=BLOCKED)
    monkeypatch.setattr(indeed, "scrape_jobs", FakeJobSpy(answers))
    caplog.set_level(logging.INFO, logger="collector.indeed")
    jobs = Indeed().fetch(make_ctx())
    assert [j.source_id for j in jobs] == [
        "b2c3d4e5f6a70001", "b2c3d4e5f6a70002", "c3d4e5f6a7b80001",
    ]
    lines = [r.getMessage() for r in caplog.records]
    assert lines == [
        "indeed: searches=3 failed=1 skipped=0 window_hours=1 unique=3",
        "indeed: 1 of 3 searches failed: IndeedSearchError status=429",
    ]


def test_an_exception_in_one_search_does_not_stop_the_next(monkeypatch):
    answers = fixture_frames()
    answers["pakistan"] = RuntimeError("boom")
    monkeypatch.setattr(indeed, "scrape_jobs", FakeJobSpy(answers))
    assert len(Indeed().fetch(make_ctx())) == 3


def test_a_quiet_hour_is_not_a_failure(monkeypatch, caplog):
    empty = frame([])
    monkeypatch.setattr(indeed, "scrape_jobs", FakeJobSpy({"pakistan": empty, "usa": empty, "uk": empty}))
    caplog.set_level(logging.INFO, logger="collector.indeed")
    assert Indeed().fetch(make_ctx()) == []
    assert [r.getMessage() for r in caplog.records] == [
        "indeed: searches=3 failed=0 skipped=0 window_hours=1 unique=0"
    ]


def test_searches_left_are_skipped_when_time_is_short(monkeypatch):
    fake = FakeJobSpy(fixture_frames())
    ctx = make_ctx()

    def slow(**kwargs):
        ctx.deadline = time.monotonic() + 5  # the first search used up the budget
        return fake(**kwargs)

    monkeypatch.setattr(indeed, "scrape_jobs", slow)
    jobs = Indeed().fetch(ctx)
    assert len(fake.calls) == 1 and ctx.requests == 1
    assert [j.source_id for j in jobs] == ["a1b2c3d4e5f60001", "a1b2c3d4e5f60002", "a1b2c3d4e5f60003"]


def test_no_time_at_all_before_the_first_search_is_a_timeout(jobspy):
    ctx = make_ctx()
    ctx.deadline = time.monotonic() - 1
    with pytest.raises(SourceTimeout):
        Indeed().fetch(ctx)
    assert jobspy.calls == [] and ctx.requests == 0


def test_the_deadline_is_checked_before_each_search_but_the_first_still_runs_when_time_is_short(jobspy):
    ctx = make_ctx()
    ctx.deadline = time.monotonic() + 5  # less than min_seconds_left, but not over
    jobs = Indeed().fetch(ctx)
    assert len(jobspy.calls) == 1 and len(jobs) == 3


# ---- logging --------------------------------------------------------------------------------


def test_the_run_log_has_counts_only(jobspy, caplog):
    caplog.set_level(logging.DEBUG)
    Indeed().fetch(make_ctx())
    text = caplog.text
    assert "indeed: searches=3 failed=0 skipped=0 window_hours=1 unique=6" in text
    for private in ("Acme", "Quillfeather", "Tidepool", "Brightfern", "Developer", "Engineer", "example.com", "@"):
        assert private not in text


def test_jobspys_own_logs_are_counted_but_never_passed_on():
    class Printer(logging.Handler):  # stands in for the run log's handler on the root logger
        def __init__(self):
            super().__init__(level=logging.NOTSET)
            self.lines = []

        def emit(self, record):
            self.lines.append(record.getMessage())

    indeed.silence_jobspy()
    root = logging.getLogger()
    printer = Printer()
    root.addHandler(printer)
    try:
        before = indeed._counter.warnings, indeed._counter.errors
        logging.getLogger("jobspy.indeed").warning("skipping job: a private title and company")
        logging.getLogger("jobspy.indeed").error("API error: a private search term")
        logging.getLogger("jobspy.indeed").info("search page: 1")
        logging.getLogger("jobspy").warning("a private url")
    finally:
        root.removeHandler(printer)
    assert printer.lines == []
    assert (indeed._counter.warnings, indeed._counter.errors) == (before[0] + 2, before[1] + 1)


def test_jobspy_and_pandas_are_not_imported_until_a_search_runs():
    code = (
        "import sys\n"
        "from collector.sources.registry import all_sources\n"
        "all_sources()\n"
        "bad = [m for m in ('jobspy', 'pandas', 'curl_cffi') if m in sys.modules]\n"
        "sys.exit(1 if bad else 0)\n"
    )
    result = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, timeout=120)
    assert result.returncode == 0, "jobspy, pandas or curl_cffi was imported when the sources were loaded"


# ---- the source itself ----------------------------------------------------------------------


def test_fixture_columns_are_all_jobspy_columns():
    for rows in FIXTURE.values():
        for row in rows:
            assert set(row) <= set(COLUMNS)


def test_source_settings_and_registration():
    assert Indeed.id == "indeed"
    assert Indeed.default_interval_minutes == 30
    assert Indeed.gives_post_time is True
    assert Indeed.timeout_seconds == 120
    assert Indeed.free_text is False
    assert isinstance(all_sources()["indeed"], Indeed)
