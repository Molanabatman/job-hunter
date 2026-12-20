"""Himalayas adapter: parsing and paging (fixtures are made up, in the live API's shape)."""

from __future__ import annotations

import copy
import json
from datetime import datetime, timezone
from pathlib import Path

from collector.sources.himalayas import (
    MAX_PAGES,
    Himalayas,
    has_more,
    location_text,
    parse_jobs,
)

FIXTURES = Path(__file__).parent / "fixtures"


def load(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


class FakeCtx:
    """Stands in for FetchContext: hands out the given pages in order."""

    def __init__(self, pages, since):
        self.pages = list(pages)
        self.since = since
        self.calls = []

    def get_json(self, url, **kwargs):
        self.calls.append((url, kwargs.get("params")))
        return self.pages[len(self.calls) - 1]  # IndexError here means too many requests


def page_of(n, pub_date, *, offset, total):
    """A one-job page made from the fixture's first job."""
    job = copy.deepcopy(load("himalayas.json")["jobs"][0])
    job["guid"] = f"https://himalayas.app/companies/brightloop-systems/jobs/job-{n}"
    job["applicationLink"] = job["guid"] + "?utm_source=api"
    job["pubDate"] = pub_date
    return {"jobs": [job], "offset": offset, "limit": 20, "totalCount": total}


def test_parse_keeps_every_job():
    jobs = parse_jobs(load("himalayas.json"))
    assert len(jobs) == 4
    assert [j.company for j in jobs] == [
        "Brightloop Systems", "Quill & Anvil Software", "Tidepool Analytics", "Marigold Mobile",
    ]


def test_parsed_fields():
    job = parse_jobs(load("himalayas.json"))[0]
    assert job.source == "himalayas"
    assert job.source_id == "https://himalayas.app/companies/brightloop-systems/jobs/senior-backend-engineer-python-4821907365"
    assert job.seen_key == "himalayas:" + job.source_id
    assert job.url == job.source_id + "?utm_source=api"       # applicationLink, as the API terms ask
    assert job.apply_url is None                               # the feed has no employer link
    assert job.title == "Senior Backend Engineer (Python)"
    assert job.company == "Brightloop Systems"
    assert job.employment_type == "Full Time"
    assert job.is_remote is True
    assert job.free_text is False and job.details_needed is False
    assert job.posted_at == datetime(2026, 12, 14, 9, 13, 47, tzinfo=timezone.utc)
    assert job.extra["seniority"] == ["Senior"]


def test_empty_restrictions_mean_worldwide():
    jobs = parse_jobs(load("himalayas.json"))
    assert jobs[0].location == "Worldwide"
    assert location_text(None) == "Worldwide"
    assert location_text(["", "  "]) == "Worldwide"


def test_region_limits_are_kept_in_location():
    jobs = parse_jobs(load("himalayas.json"))
    assert jobs[1].location == "Germany, Austria, Switzerland"
    assert jobs[2].location == "United States"
    assert jobs[3].location == "Canada, United Kingdom"


def test_description_is_plain_text():
    job = parse_jobs(load("himalayas.json"))[0]
    assert "Design and ship services in Python & PostgreSQL" in job.description  # entity decoded
    assert "jobs@example.com" in job.description                                  # mailto kept
    assert "<" not in job.description and "&amp;" not in job.description
    assert "\n" in job.description                                                # blocks became lines
    assert "Compensation is > market average." in parse_jobs(load("himalayas.json"))[1].description


def test_ampersands_in_names_and_titles_survive():
    job = parse_jobs(load("himalayas.json"))[1]
    assert job.title == "Platform Engineer, R&D Tools"
    assert job.company == "Quill & Anvil Software"


def test_missing_fields_are_tolerated():
    job = parse_jobs(load("himalayas.json"))[2]
    assert job.posted_at is None                                       # pubDate null
    assert job.url == job.source_id                                    # applicationLink empty: the guid
    assert job.description == "Move data between our warehouse and our product, reliably and quickly."  # excerpt
    assert job.employment_type == "Part Time"
    assert job.extra == {}


def test_job_without_any_id_is_skipped():
    payload = {"jobs": [{"title": "x", "guid": "", "applicationLink": ""}, "junk", {"guid": "https://himalayas.app/a/b"}]}
    assert [j.source_id for j in parse_jobs(payload)] == ["https://himalayas.app/a/b"]
    assert parse_jobs(None) == [] and parse_jobs({}) == []


def test_pagination_metadata():
    assert has_more({"offset": 20, "limit": 20, "totalCount": 42})
    assert not has_more({"offset": 40, "limit": 20, "totalCount": 42})
    assert not has_more({})


def test_class_attributes():
    assert Himalayas.id == "himalayas"
    assert Himalayas.default_interval_minutes == 60
    assert Himalayas.gives_post_time is True


def test_fetch_keeps_paging_past_old_outliers_and_one_old_page():
    since = datetime(2026, 12, 13, 9, 0, tzinfo=timezone.utc)
    recent = 1797239627
    pages = [
        {**load("himalayas.json"), "offset": 0, "limit": 20, "totalCount": 200},
        page_of(2, recent - 259_200, offset=20, total=200),
        page_of(3, recent, offset=40, total=200),
        page_of(4, recent - 259_200, offset=60, total=200),
        page_of(5, recent - 259_200, offset=80, total=200),
    ]
    ctx = FakeCtx(pages, since=since)
    jobs = Himalayas().fetch(ctx)
    assert len(jobs) == 8
    assert len(ctx.calls) == 5
    assert ctx.calls[0] == ("https://himalayas.app/jobs/api/search", {"country": "PK", "sort": "recent", "page": 1})


def test_fetch_follows_page_numbers_while_pages_are_new():
    since = datetime(2026, 12, 1, tzinfo=timezone.utc)
    page1 = {**load("himalayas.json"), "offset": 0, "limit": 20, "totalCount": 21}
    page2 = page_of(2, 1797239627, offset=20, total=21)
    ctx = FakeCtx([page1, page2], since=since)
    jobs = Himalayas().fetch(ctx)
    assert len(ctx.calls) == 2
    assert ctx.calls[1][1] == {"country": "PK", "sort": "recent", "page": 2}
    assert len(jobs) == 5


def test_fetch_never_exceeds_the_page_cap():
    now_ts = 1797239627
    pages = [page_of(n, now_ts - n, offset=20 * n, total=1000) for n in range(MAX_PAGES + 3)]
    ctx = FakeCtx(pages, since=datetime(2026, 12, 1, tzinfo=timezone.utc))
    jobs = Himalayas().fetch(ctx)
    assert len(ctx.calls) == len(jobs) == MAX_PAGES
    assert ctx.calls[-1][1]["page"] == MAX_PAGES


def test_fetch_drops_repeats_across_pages():
    now_ts = 1797239627
    pages = [page_of(1, now_ts, offset=0, total=21), page_of(1, now_ts, offset=20, total=21)]
    ctx = FakeCtx(pages, since=datetime(2026, 12, 1, tzinfo=timezone.utc))
    assert len(Himalayas().fetch(ctx)) == 1
