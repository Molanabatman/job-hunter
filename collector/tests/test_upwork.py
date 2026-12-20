"""The Upwork watcher: config, run input (only the listed fields), the hard filter, parsing
(no client identity kept), the watcher cap on Apify account 3. Items are made up. No network."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from collector.apify import month_spend
from collector.pipeline.leads import LeadConfig, LeadVerdict, assess, LeadCandidate
from collector.pipeline.store import MemoryStore
from collector.sources.base import FetchContext
from collector.sources.registry import all_sources
from collector.sources.upwork import Upwork, budget, load_config, parse_items, run_input, why_not

NOW = datetime(2026, 12, 21, 10, 0, tzinfo=timezone.utc)
POSTED = NOW - timedelta(minutes=12)
CONFIG = load_config()


def item(**changes):
    base = {
        "id": "022000000000000000001", "title": "Booking page for a yoga studio",
        "url": "https://www.upwork.com/jobs/~022000000000000000001?source=feed",
        "description": "<p>We run Lotus Example Studio and need online booking with Stripe.</p>",
        "date_posted": POSTED.isoformat().replace("+00:00", "Z"), "created_at": NOW.isoformat(),
        "price_type": "Fixed-price", "price": 800, "price_min": None, "price_max": None,
        "skills": "WordPress, Stripe", "category_name": "Web, Mobile & Software Dev",
        "subcategory_name": "Web Development", "buyer_payment_verified": True, "hires": 4,
        "total_spent": 5230.5, "client_total_applicants": 3, "qual_countries": None,
        # Never asked for, and never kept if sent anyway:
        "client_location": "Narnia", "buyer_city": "Quokkaville", "ai_named_entities": "Zebra Person",
    }
    base.update(changes)
    return base


# ---- config and input ----

def test_the_shipped_config():
    c = CONFIG
    assert (c["account"], c["watcher"], c["monthly_cap_usd"]) == (3, "upwork", 2.0)
    assert c["actor"] == "hyperbach/upwork-scraper-ai" and c["max_charge_usd"] == 0.03
    assert c["client_id"] != c["test_client_id"]
    assert [s["name"] for s in c["searches"]] == ["software"]
    f = c["searches"][0]["filters"]
    assert f["buyer_payment_verified"] is True and f["hires"] == ">=1" and f["job_score"] == ">=65"
    for private in ("client_location", "buyer_city", "ai_named_entities", "company_size", "industry"):
        assert private not in c["fields"]
    assert c["lane"]["search_daily_max"] * 31 <= 1000          # inside Tavily's free month


def test_run_input_asks_for_new_posts_and_listed_fields_only():
    s = CONFIG["searches"][0]
    data = run_input(CONFIG, s)
    assert data["notifications_only"] is True and data["clientId"] == "jobhunter-live"
    assert data["fields"] == CONFIG["fields"] and data["limit"] == 30 and data["whats_new"] is False
    assert data["category_name"] == "Web, Mobile & Software Dev" and "estimate" not in data
    test = run_input(CONFIG, s, client_id=CONFIG["test_client_id"], estimate_poll_minutes=30)
    assert test["clientId"] == "jobhunter-test" and test["estimate"] is True and test["estimate_poll_minutes"] == 30


def test_bad_configs(tmp_path):
    p = tmp_path / "u.yaml"
    for text in ("searches: []\nactor: a/b\n", "actor: a/b\naccount: 9\nsearches: [{name: x, filters: {a: 1}}]\n",
                 "actor: a/b\nsearches: [{name: 'Bad Name', filters: {a: 1}}]\n"):
        p.write_text(text, encoding="utf-8")
        with pytest.raises(ValueError):
            load_config(p)


# ---- budget and the hard filter ----

def test_budget_lines():
    assert budget(item()) == ("$800, fixed price", "fixed", 800.0)
    assert budget(item(price_type="Hourly", price=None, price_min=15, price_max=35)) == ("$15 - $35 an hour, hourly", "hourly", 35.0)
    assert budget(item(price_type="Hourly", price=None, price_min=25, price_max=None)) == ("$25 an hour, hourly", "hourly", 25.0)
    assert budget(item(price_type="Hourly", price=None)) == (None, "hourly", None)
    assert budget(item(price=None)) == (None, "fixed", None)


@pytest.mark.parametrize("changes, reason", [
    ({"date_posted": (NOW - timedelta(hours=7)).isoformat()}, "old"),
    ({"date_posted": None}, "old"),
    ({"buyer_payment_verified": False}, "not_verified"),
    ({"buyer_payment_verified": None}, "not_verified"),
    ({"hires": 0}, "never_hired"),
    ({"hires": None}, "never_hired"),
    ({"price": 100}, "budget"),
    ({"price_type": "Hourly", "price": None, "price_min": 5, "price_max": 10}, "budget"),
    ({"qual_countries": ["United States", "Canada"]}, "location"),
    ({"qual_countries": "India"}, "location"),
    ({"client_total_applicants": 150}, "applicants"),
])
def test_hard_filter(changes, reason):
    assert why_not(item(**changes), CONFIG, NOW) == reason


def test_hard_filter_passes():
    assert why_not(item(), CONFIG, NOW) is None
    assert why_not(item(price=None), CONFIG, NOW) is None                     # no budget stated: the AI check decides
    assert why_not(item(qual_countries=["Pakistan", "India"]), CONFIG, NOW) is None


# ---- parsing ----

def test_parsed_lead_and_privacy():
    jobs, dropped = parse_items([item()], "upwork", CONFIG, NOW)
    assert dropped == {}
    job = jobs[0]
    assert job.source_id == "022000000000000000001"
    assert job.url == "https://www.upwork.com/jobs/~022000000000000000001"
    assert job.title == "Booking page for a yoga studio" and job.free_text is False
    assert job.description.splitlines()[:3] == [
        "Budget: $800, fixed price", "Skills: WordPress, Stripe",
        "Client: payment verified, 4 hires before, about $5,200 spent on Upwork"]
    assert job.description.endswith("need online booking with Stripe.")
    assert job.extra == {"place": "Upwork", "route_forced": "bid_only", "score_route": "outside_contact",
                         "lane": "upwork", "quote_expected": False, "replies": 3}
    blob = repr(job)
    for secret in ("Narnia", "Quokkaville", "Zebra"):
        assert secret not in blob


def test_unreadable_and_duplicate_items():
    jobs, dropped = parse_items(
        ["x", item(id="abc"), item(url="https://evil.example.com/jobs/1"), item(title=" "), item(description=None),
         item(), item(), item(id="~022000000000000000002", url="https://www.upwork.com/jobs/~022000000000000000002",
                              hires=0)], "upwork", CONFIG, NOW)
    assert [j.source_id for j in jobs] == ["022000000000000000001"]
    assert dropped == {"unreadable": 5, "never_hired": 1}


def test_upwork_leads_are_scored_as_if_a_route_is_found_but_saved_bid_only():
    jobs, _ = parse_items([item()], "upwork", CONFIG, NOW)
    v = LeadVerdict(is_client=True, staff_role=False, work_kind="website", summary="Booking", budget_text="$800",
                    budget_max=800, currency="USD", budget_type="fixed", deadline_text=None, location_limit=None,
                    open_to_pakistan=True, route_asked="none", contact_email=None, contact_link=None,
                    scam_signs=False, copy_paste=False, vague=False, model="test")
    cfg = LeadConfig.load()
    reason, row = assess(LeadCandidate("upwork", jobs[0], "Booking page for a yoga studio", "fp", v), NOW, cfg)
    assert reason is None and row["route"] == "bid_only"
    plain = dict(jobs[0].extra)
    plain.pop("score_route")
    jobs[0].extra = plain
    _, penalised = assess(LeadCandidate("upwork", jobs[0], "Booking page for a yoga studio", "fp", v), NOW, cfg)
    assert row["score"] - penalised["score"] == 30


# ---- fetching ----

class FakeApify:
    def __init__(self, items=None, cost=0.004):
        self.items, self.cost = items or [], cost
        self.started: list[dict] = []

    def _run(self):
        return {"id": "run-0", "status": "SUCCEEDED", "defaultDatasetId": "ds-0", "usageTotalUsd": self.cost}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        assert request.headers["Authorization"] == "Bearer test-token-3"
        if path == "/v2/users/me/limits":
            return httpx.Response(200, json={"data": {"limits": {"maxMonthlyUsageUsd": 5.0},
                                                      "current": {"monthlyUsageUsd": 0.0}}})
        if request.method == "POST" and path.endswith("/runs"):
            self.started.append({"path": path, "params": dict(request.url.params), "input": json.loads(request.content)})
            return httpx.Response(201, json={"data": self._run()})
        if path.startswith("/v2/actor-runs/run-"):
            return httpx.Response(200, json={"data": self._run()})
        if path.startswith("/v2/datasets/ds-"):
            return httpx.Response(200, json=self.items)
        return httpx.Response(404)


def ctx_for(fake, store):
    client = httpx.Client(transport=httpx.MockTransport(fake))
    return FetchContext(client, NOW, NOW - timedelta(minutes=30), None, 200.0, state={"store": store})


@pytest.fixture(autouse=True)
def token(monkeypatch):
    for name in ("APIFY_TOKEN", "APIFY_TOKEN2"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("APIFY_TOKEN3", "test-token-3")


def test_fetch_end_to_end_on_account_three(caplog):
    caplog.set_level(logging.DEBUG)
    store = MemoryStore()
    fake = FakeApify([item(), item(id="022000000000000000009", url="https://www.upwork.com/jobs/~022000000000000000009",
                                   buyer_payment_verified=False)])
    jobs = Upwork().fetch(ctx_for(fake, store))
    assert len(fake.started) == 1
    s = fake.started[0]
    assert s["path"] == "/v2/acts/hyperbach~upwork-scraper-ai/runs"
    assert s["input"] == run_input(CONFIG, CONFIG["searches"][0])
    assert float(s["params"]["maxTotalChargeUsd"]) == pytest.approx(0.03)
    assert [j.source_id for j in jobs] == ["022000000000000000001"]
    assert month_spend(store, NOW.date(), "apify3:", "apify3:upwork") == pytest.approx(0.004)
    assert "upwork: searches=1 items=2 kept=1 dropped[not_verified=1]" in caplog.text
    for secret in ("Lotus", "yoga", "Narnia"):
        assert secret not in caplog.text


def test_monthly_cap_stops_the_watcher(caplog):
    caplog.set_level(logging.INFO)
    store = MemoryStore()
    store.add_usage(NOW.date() - timedelta(days=2), "apify3:upwork", 2.0)
    fake = FakeApify([item()])
    assert Upwork().fetch(ctx_for(fake, store)) == []
    assert fake.started == [] and "monthly Apify cap reached" in caplog.text


def test_source_attributes_and_registry():
    s = all_sources()["upwork"]
    assert s.kind == "leads" and s.default_enabled is False and s.default_interval_minutes == 30
    assert s.free_text is False and s.gives_post_time is True


# ---- the owner's scripts: the estimate and the two-day read ----

def _script(name):
    import importlib.util
    from pathlib import Path

    path = Path(__file__).resolve().parents[2] / "scripts" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"{name}_script", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def keep_upwork_config(monkeypatch):
    import collector.sources.upwork as upwork_module

    monkeypatch.setattr(upwork_module, "load_config", upwork_module.load_config)   # restored after the test
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)


def test_estimate_script_runs_nothing_without_go(capsys):
    script = _script("upwork_estimate")
    assert script.main([]) == 0
    out = capsys.readouterr().out
    assert "Nothing was run" in out and "account 3" in out and "$0.0013" in out


def test_estimate_script_measures_on_the_test_client_id(capsys, monkeypatch, tmp_path):
    from types import SimpleNamespace

    script = _script("upwork_estimate")
    fake = FakeApify([{"volume": {"per_day": 41}, "band": "too_broad"}], cost=0.0013)
    real_client = httpx.Client
    monkeypatch.setattr(script, "httpx", SimpleNamespace(Client=lambda: real_client(transport=httpx.MockTransport(fake))))
    monkeypatch.setattr(script, "load_dotenv", lambda: None)
    monkeypatch.setattr(script, "ROOT", tmp_path)
    assert script.main(["--go"]) == 0
    assert len(fake.started) == 1
    s = fake.started[0]["input"]
    assert s["estimate"] is True and s["estimate_poll_minutes"] == 30 and s["clientId"] == "jobhunter-test"
    assert float(fake.started[0]["params"]["maxTotalChargeUsd"]) == pytest.approx(0.01)
    saved = list((tmp_path / "private" / "upwork_read").glob("estimate_software_*.json"))
    assert len(saved) == 1 and json.loads(saved[0].read_text(encoding="utf-8"))["band"] == "too_broad"
    assert "cost $0.0013" in capsys.readouterr().out


def test_read_script_plan_and_config(capsys, keep_upwork_config):
    script = _script("upwork_read")
    script.one_pass = lambda *a, **k: pytest.fail("must not run")
    assert script.main(["--hours", "48"]) == 0
    out = capsys.readouterr().out
    assert "96 pass(es)" in out and "Nothing was run" in out and "$0.13" in out
    c = script.read_config(0.3)
    assert c["client_id"] == "jobhunter-test" and c["watcher"] == "upwork_read" and c["monthly_cap_usd"] == 0.3


def test_read_script_one_pass_saves_only_to_private(capsys, monkeypatch, tmp_path, keep_upwork_config):
    import collector.pipeline.run as run_module
    from collector.main import build_pipeline

    script = _script("upwork_read")
    out_dir = tmp_path / "private" / "upwork_read"
    for name, value in (("OUT", out_dir), ("LEADS", out_dir / "leads.jsonl"), ("PASSES", out_dir / "passes.jsonl"),
                        ("USAGE", out_dir / "usage.json")):
        monkeypatch.setattr(script, name, value)
    monkeypatch.setattr(script, "load_dotenv", lambda: None)
    fake = FakeApify([item(date_posted=datetime.now(timezone.utc).isoformat())])
    monkeypatch.setattr(run_module, "new_http_client", lambda: httpx.Client(transport=httpx.MockTransport(fake)))
    monkeypatch.setattr(script, "build_pipeline",
                        lambda store, sources, **k: build_pipeline(store, sources, use_model=False, alerts=False))
    assert script.main(["--go"]) == 0
    assert len(fake.started) == 1 and fake.started[0]["input"]["clientId"] == "jobhunter-test"
    usage = json.loads((out_dir / "usage.json").read_text(encoding="utf-8"))
    assert [(u["key"], u["amount"]) for u in usage if u["key"].startswith("apify")] == [("apify3:upwork_read", 0.004)]
    passes = [json.loads(line) for line in (out_dir / "passes.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(passes) == 1 and passes[0]["fetched"] == 1 and passes[0]["spend"] == pytest.approx(0.004)
    assert "posts 1" in capsys.readouterr().out
    # A second run stops at the read's cap without starting the actor.
    assert script.main(["--go", "--cap", "0.006"]) == 0
    assert len(fake.started) == 1 and "cap of $0.01 is reached" in capsys.readouterr().out


def test_read_report(capsys, monkeypatch, tmp_path):
    script = _script("upwork_read")
    out_dir = tmp_path
    for name, value in (("LEADS", out_dir / "leads.jsonl"), ("PASSES", out_dir / "passes.jsonl"),
                        ("USAGE", out_dir / "usage.json"), ("DRAFTS", out_dir / "drafts.jsonl")):
        monkeypatch.setattr(script, name, value)
    assert script.main(["--report"]) == 1
    day1, day2 = "2026-12-21T10:00:00+00:00", "2026-12-23T10:00:00+00:00"
    (out_dir / "passes.jsonl").write_text("\n".join(json.dumps(p) for p in (
        {"at": day1, "fetched": 60, "leads": 3, "rejected": {"old": 2}, "error": None, "lane": {}, "spend": 0.05},
        {"at": day2, "fetched": 40, "leads": 2, "rejected": {}, "error": None, "lane": {}, "spend": 0.1})), encoding="utf-8")
    (out_dir / "usage.json").write_text(json.dumps([{"day": "2026-12-21", "key": "apify3:upwork_read", "amount": 0.1}]),
                                        encoding="utf-8")
    leads = [
        {"title": "Booking page", "score": 72, "url": "https://www.upwork.com/jobs/~1", "lane_result": "named_business",
         "route": "outside_contact", "business_name": "Example Studio", "business_url": "https://studio.example.com/",
         "route_detail": "hello@studio.example.com",
         "draft": {"subject": "Online booking", "seen_line": "I saw your post about online booking.",
                   "first_lines": ["One", "Two"], "parts": [{"source": "post", "text": "Plan."}]}},
        {"title": "Shop fix", "score": 64, "url": "https://www.upwork.com/jobs/~2", "lane_result": "bid_only",
         "route": "bid_only"},
    ]
    (out_dir / "leads.jsonl").write_text("\n".join(json.dumps(lead) for lead in leads), encoding="utf-8")
    # A draft made later (--redraft) is merged into its lead by the post's link.
    later = {"subject": "Shop checkout", "first_lines": ["A"], "parts": []}
    (out_dir / "drafts.jsonl").write_text(json.dumps({"url": "https://www.upwork.com/jobs/~2", "draft": later}),
                                          encoding="utf-8")
    assert [lead.get("draft") for lead in script.read_leads()][1] == later
    assert script.main(["--report"]) == 0
    out = capsys.readouterr().out
    assert "2 passes over 2.0 days: 100 posts, 2 leads, spend $0.1000." in out
    assert "about $1.50 a month (cap $2.00): fits" in out
    assert "Lane results: bid_only 1, named_business 1" in out
    assert "Named business (1)" in out and "contact: hello@studio.example.com" in out
    assert "subject: Online booking" in out and "opens: I saw your post about online booking." in out
    assert "Drafts (2; outside contact first)" in out and "subject: Shop checkout" in out


def test_redraft_needs_saved_leads_and_a_model(capsys, monkeypatch, tmp_path):
    from collector.main import build_pipeline

    script = _script("upwork_read")
    monkeypatch.setattr(script, "LEADS", tmp_path / "leads.jsonl")
    monkeypatch.setattr(script, "DRAFTS", tmp_path / "drafts.jsonl")
    monkeypatch.setattr(script, "USAGE", tmp_path / "usage.json")
    monkeypatch.setattr(script, "load_dotenv", lambda: None)
    assert script.main(["--redraft", "3"]) == 0
    assert "No saved lead needs a draft." in capsys.readouterr().out
    (tmp_path / "leads.jsonl").write_text(json.dumps({"url": "https://www.upwork.com/jobs/~3", "title": "T", "score": 70}),
                                          encoding="utf-8")
    monkeypatch.setattr(script, "build_pipeline",
                        lambda store, sources, **k: build_pipeline(store, sources, use_model=False, alerts=False))
    assert script.main(["--redraft", "3"]) == 2
    assert "drafts need one" in capsys.readouterr().out
