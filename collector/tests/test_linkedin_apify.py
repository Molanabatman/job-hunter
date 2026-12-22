"""LinkedIn through Apify: parsing the actor's items, the input it is sent, the window, the
budget stop and the Settings gate. No network: Apify is an httpx.MockTransport. Every company,
person and address here is made up.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from collector.apify import RunFailed
from collector.config import MissingSetting
from collector.pipeline.rules import Rules
from collector.pipeline.run import run_collector
from collector.pipeline.store import MemoryStore
from collector.sources import linkedin_apify
from collector.sources.base import FetchContext
from collector.sources.linkedin import load_config as load_search_config
from collector.sources.linkedin import search_plan
from collector.sources.linkedin_apify import (
    LinkedInApify,
    actor_input,
    load_config,
    parse_items,
    search_address,
)
from collector.sources.registry import all_sources

NOW = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def token(monkeypatch):
    monkeypatch.setenv("APIFY_TOKEN", "test-token")


def item(job_id="4100000001", title="Backend Engineer", **extra):
    """One dataset item, shaped like the actor's documented output (made-up values)."""
    base = {
        "job_id": job_id,
        "job_url": f"https://www.linkedin.com/jobs/view/{job_id}",
        "job_title": title,
        "company_name": "Acme",
        "location": "Remote",
        "time_posted": "2 hours ago",
        "posted_date": "2026-12-14",
        "job_description": "Build APIs in Python.\nWrite to jobs@example.com to apply.",
        "employment_type": "Full-time",
        "job_poster_name": "Pat Example",
    }
    base.update(extra)
    return base


class FakeActor:
    """Answers the Apify endpoints one actor run uses, and records what it was sent."""

    def __init__(self, *item_sets, final="SUCCEEDED", cost=0.0031):
        self.item_sets = list(item_sets) or [[]]
        self.final, self.cost = final, cost
        self.started: list[dict] = []     # {"params": ..., "input": ...} for each run started
        self.paths: list[str] = []
        self.dataset_limits: list[str] = []

    def _run(self, n: int, status: str) -> dict:
        return {"id": f"run{n}", "status": status, "defaultDatasetId": f"ds{n}", "usageTotalUsd": self.cost}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path, params = request.url.path, dict(request.url.params)
        self.paths.append(path)
        assert request.headers["Authorization"] == "Bearer test-token"
        if path == "/v2/users/me/limits":
            return httpx.Response(200, json={"data": {"limits": {"maxMonthlyUsageUsd": 5.0},
                                                      "current": {"monthlyUsageUsd": 0.0}}})
        if request.method == "POST" and path.endswith("/runs"):
            self.started.append({"path": path, "params": params, "input": json.loads(request.content)})
            return httpx.Response(201, json={"data": self._run(len(self.started), "RUNNING")})
        if path.startswith("/v2/actor-runs/run"):
            return httpx.Response(200, json={"data": self._run(int(path.rsplit("run", 1)[1]), self.final)})
        if path.startswith("/v2/datasets/ds"):
            n = int(path.split("/")[3].removeprefix("ds"))
            self.dataset_limits.append(params.get("limit", ""))
            return httpx.Response(200, json=self.item_sets[min(n, len(self.item_sets)) - 1])
        return httpx.Response(404)


def make_ctx(fake, store=None, *, since=timedelta(hours=1), timeout=240.0) -> FetchContext:
    client = httpx.Client(transport=httpx.MockTransport(fake))
    state = {"store": store if store is not None else MemoryStore()}
    return FetchContext(client, NOW, NOW - since, None, timeout, state=state)


def queries(url: str) -> dict[str, str]:
    return {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}


# ---- parsing --------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def one_run_by_default(monkeypatch):
    """Most tests check the one-run path; the split test switches splitting back on."""
    monkeypatch.setattr(linkedin_apify, "load_config", lambda: {**load_config(), "split_remote_runs": False})


def test_an_item_becomes_a_raw_job():
    (job,) = parse_items([item()], now=NOW)
    assert job.source == "linkedin_apify" and job.source_id == "4100000001"
    assert job.url == "https://www.linkedin.com/jobs/view/4100000001/"
    assert (job.title, job.company, job.location) == ("Backend Engineer", "Acme", "Remote")
    assert job.description.startswith("Build APIs in Python.")
    assert job.employment_type == "Full-time"
    assert job.posted_at == NOW - timedelta(hours=2)
    assert job.is_remote is True            # the location explicitly says remote
    assert job.details_needed is False and job.free_text is False and job.apply_url is None


def test_a_day_old_post_uses_the_listed_date():
    (job,) = parse_items([item(time_posted="3 days ago", posted_date="2026-12-11")], now=NOW)
    assert job.posted_at == datetime(2026, 12, 11, tzinfo=timezone.utc)


def test_missing_fields_are_none_and_the_text_falls_back_to_the_html():
    bare = {"job_id": "4100000002", "job_title": "Python Developer"}
    html_only = item("4100000003", job_description=None,
                     job_description_raw_html="<div><p>Build things.</p><p>Ship them.</p></div>")
    bare_job, html_job = parse_items([bare, html_only], now=NOW)
    assert (bare_job.company, bare_job.location, bare_job.employment_type, bare_job.posted_at) == (None,) * 4
    assert bare_job.description == ""
    assert "Build things." in html_job.description and "<p>" not in html_job.description


def test_items_without_an_id_or_a_title_are_skipped():
    items = [
        item(job_id=None, job_url=None),                  # no id anywhere
        item("4100000004", job_title=None),               # no title
        item("4100000005", job_title="  "),
        item(job_id="not-a-number", job_url=None),
        "garbage",
        None,
        item("4100000006", title="Frontend Developer"),
    ]
    jobs = parse_items(items, now=NOW)
    assert [j.source_id for j in jobs] == ["4100000006"]


def test_the_id_can_come_from_the_link_or_be_a_number():
    from_link = item(job_id=None, job_url="https://www.linkedin.com/jobs/view/python-developer-at-acme-4100000007?x=1")
    number = item(job_id=4100000008)
    assert [j.source_id for j in parse_items([from_link, number], now=NOW)] == ["4100000007", "4100000008"]


def test_work_arrangement_uses_listing_evidence_and_preserves_uncertainty():
    unknown, hybrid, remote = parse_items([
        item("4100000010", search_url="https://www.linkedin.com/jobs/search-results/?f_WT=2", location="Berlin"),
        item("4100000011", location="Remote", job_description="This position is hybrid."),
        item("4100000012", location="London", job_description="Work arrangement: Fully remote",
             application_url="https://careers.example.com/12"),
    ], now=NOW)
    assert [j.is_remote for j in (unknown, hybrid, remote)] == [None, False, True]
    rules = Rules.load()
    assert rules.postfilter(unknown, unknown.title).updates["tags"] == ["work_arrangement_unclear"]
    assert not rules.postfilter(hybrid, hybrid.title).keep
    assert "remote_evidence" in rules.postfilter(remote, remote.title).updates["tags"]
    assert remote.apply_url == "https://careers.example.com/12"


# ---- the config and the input ---------------------------------------------------------


def test_config_matches_the_planned_values():
    config = load_config()
    assert config["actor"] == "worldunboxer/rapid-linkedin-scraper"
    assert (config["jobs_per_url"], config["max_items"], config["max_charge_usd"]) == (10, 12, 0.03)
    assert (config["memory_mb"], config["run_timeout_seconds"]) == (512, 180)
    assert config["split_remote_runs"] is True


def test_the_actor_never_gets_less_than_its_minimum():
    sent = actor_input(["u"], {"jobs_per_url": 3, "max_items": 5})
    assert (sent["jobs_per_url"], sent["jobs_entries"]) == (10, 10)


def test_one_run_is_sent_with_every_search_as_a_url():
    fake = FakeActor([item()])
    LinkedInApify().fetch(make_ctx(fake))
    (run,) = fake.started
    assert run["path"] == "/v2/acts/worldunboxer~rapid-linkedin-scraper/runs"
    assert run["params"] == {"maxTotalChargeUsd": "0.0300", "timeout": "180", "memory": "512"}
    sent = run["input"]
    assert set(sent) == {"search_urls", "jobs_per_url", "jobs_entries", "include_job_details",
                         "include_full_company_details", "include_contact_details"}
    assert (sent["jobs_per_url"], sent["jobs_entries"], sent["include_job_details"]) == (10, 12, True)
    assert sent["include_full_company_details"] is False and sent["include_contact_details"] is False
    assert fake.dataset_limits == ["12"]

    plan = search_plan(load_search_config())
    assert len(sent["search_urls"]) == len(plan) == 8
    for url, search in zip(sent["search_urls"], plan):
        assert isinstance(url, str)
        assert url.startswith("https://www.linkedin.com/jobs/search-results/?")
        query = queries(url)
        assert query["location"] == search.location
        assert search.keywords in query["keywords"]
        assert ('AND ("remote"' in query["keywords"]) is search.remote_only
        assert set(query) == {"keywords", "location", "f_TPR"}
        assert query["f_TPR"] == "r7200"


def test_the_window_follows_the_time_since_the_last_good_run():
    def f_tpr_for(since: timedelta) -> set[str]:
        fake = FakeActor([])
        LinkedInApify().fetch(make_ctx(fake, since=since))
        return {queries(u)["f_TPR"] for u in fake.started[0]["input"]["search_urls"]}

    assert f_tpr_for(timedelta(minutes=30)) == {"r7200"}      # never less than 2 hours
    assert f_tpr_for(timedelta(hours=6)) == {"r21600"}        # covers the gap
    assert f_tpr_for(timedelta(hours=200)) == {"r172800"}     # never more than 48 hours


def test_search_address_uses_the_configured_page():
    search = search_plan(load_search_config())[0]
    url = search_address({"search_url": "https://www.linkedin.com/jobs/search"}, search, 7200)
    assert url.startswith("https://www.linkedin.com/jobs/search?keywords=%28%22")
    assert "+" not in url


# ---- the source -----------------------------------------------------------------------


def test_fetch_returns_the_jobs_and_records_the_cost():
    store = MemoryStore()
    fake = FakeActor([item("4100000001"), item("4100000002", title="Python Developer"), item("4100000001")])
    jobs = LinkedInApify().fetch(make_ctx(fake, store))
    assert [j.source_id for j in jobs] == ["4100000001", "4100000002"]    # a job found twice comes back once
    assert store.usage([NOW.date()], "apify:") == {(NOW.date().isoformat(), "apify:linkedin_apify"): pytest.approx(0.0031)}


def test_a_failed_run_fails_the_source():
    with pytest.raises(RunFailed):
        LinkedInApify().fetch(make_ctx(FakeActor([item()], final="FAILED")))


def test_no_token_is_a_missing_setting(monkeypatch):
    monkeypatch.delenv("APIFY_TOKEN", raising=False)
    fake = FakeActor([item()])
    with pytest.raises(MissingSetting):
        LinkedInApify().fetch(make_ctx(fake))
    assert fake.started == []


def test_the_budget_stop_returns_nothing_and_logs_one_line(caplog):
    store = MemoryStore(settings={"apify_monthly_cap_usd": 1})
    store.add_usage(NOW.date() - timedelta(days=3), "apify:reddit", 0.999)
    fake = FakeActor([item()])
    with caplog.at_level(logging.INFO, logger="collector"):
        assert LinkedInApify().fetch(make_ctx(fake, store)) == []
    assert fake.started == []                                  # no run, so nothing was spent
    lines = [r.getMessage() for r in caplog.records if r.name == "collector.linkedin_apify"]
    assert len(lines) == 1 and "budget" in lines[0]


def test_the_log_holds_counts_only(caplog):
    with caplog.at_level(logging.DEBUG, logger="collector"):
        LinkedInApify().fetch(make_ctx(FakeActor([item(), item("4100000002", title="Rust Developer")])))
    text = caplog.text
    assert "linkedin_apify: searches=8 runs=1 items=2 unique=2 window_hours=2.0" in text
    for private in ("Acme", "Backend Engineer", "Rust Developer", "example.com", "Pat Example", "linkedin.com/jobs"):
        assert private not in text


def test_split_runs_keep_pakistan_coverage_and_do_not_infer_remote_from_the_search(monkeypatch):
    monkeypatch.setattr(linkedin_apify, "load_config", lambda: {**load_config(), "split_remote_runs": True})
    store = MemoryStore()
    store.jobs.append({"source": "linkedin_apify", "source_id": "4100000004", "first_seen_at": NOW})
    fake = FakeActor(
        [item("4100000001", location="Berlin"), item("4100000002"), item("4100000004")],
        [item("4100000002"), item("4100000003", title="Python Developer", location="Lahore, Pakistan")],
    )
    jobs = {j.source_id: j for j in LinkedInApify().fetch(make_ctx(fake, store))}
    assert len(fake.started) == 2
    first, second = (run["input"]["search_urls"] for run in fake.started)
    assert len(first) == len(second) == 4
    assert all(queries(u)["location"] == "Worldwide" for u in first)
    assert all(queries(u)["location"] == "Pakistan" for u in second)
    assert fake.started[0]["input"]["exclude_job_ids"] == ["4100000004"]
    assert fake.started[1]["input"]["exclude_job_ids"] == ["4100000001", "4100000002", "4100000004"]
    assert {sid: j.is_remote for sid, j in jobs.items()} == {"4100000001": None, "4100000002": True, "4100000003": None}
    assert jobs["4100000001"].extra["work_arrangement_unclear"]
    assert not jobs["4100000003"].extra["work_arrangement_unclear"]


def test_the_source_is_registered_and_gated_by_its_setting():
    source = all_sources()["linkedin_apify"]
    assert isinstance(source, LinkedInApify)
    assert source.requires_setting == "linkedin_apify_fallback"
    assert (source.default_enabled, source.default_interval_minutes, source.timeout_seconds) == (True, 120, 240)


def test_it_does_not_run_while_the_fallback_setting_is_off():
    fake = FakeActor([item()])
    client = httpx.Client(transport=httpx.MockTransport(fake))
    off = MemoryStore(settings={"linkedin_apify_fallback": False})
    summary = run_collector(off, {"linkedin_apify": LinkedInApify()}, "manual", now=NOW, client=client)
    assert summary["totals"]["sources"] == 0
    assert fake.paths == []                                    # not one request to Apify

    on = MemoryStore(settings={"linkedin_apify_fallback": True})
    summary = run_collector(on, {"linkedin_apify": LinkedInApify()}, "manual", now=NOW, client=client)
    assert summary["totals"]["sources"] == 1 and summary["totals"]["failed"] == 0
    assert len(fake.started) == 1


def test_it_waits_while_the_home_worker_is_doing_the_job():
    """With the switch on, the fallback runs only after two hours without a good home round."""
    def sources_run(beat):
        fake = FakeActor([item()])
        client = httpx.Client(transport=httpx.MockTransport(fake))
        store = MemoryStore(settings={"linkedin_apify_fallback": True, "home_worker": beat})
        summary = run_collector(store, {"linkedin_apify": LinkedInApify()}, "manual", now=NOW, client=client)
        return summary["totals"]["sources"], len(fake.started)

    ago = lambda minutes: (NOW - timedelta(minutes=minutes)).isoformat(timespec="seconds")
    assert sources_run({"seen_at": ago(5), "ok_at": ago(5)}) == (0, 0)        # worker fine: no Apify run
    assert sources_run({"seen_at": ago(119), "ok_at": ago(119)}) == (0, 0)
    assert sources_run({"seen_at": ago(121), "ok_at": ago(121)}) == (1, 1)    # laptop off for two hours
    assert sources_run({"seen_at": ago(5), "ok_at": ago(180)}) == (1, 1)      # awake, but refused for hours
    assert sources_run({"seen_at": ago(5), "ok_at": None}) == (1, 1)          # no good round in a day
    assert sources_run("damaged") == (1, 1)                                    # unreadable: the switch decides
