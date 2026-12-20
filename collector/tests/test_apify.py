"""The Apify client: budget cap, cost records, run flow. No network: httpx.MockTransport."""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone

import httpx
import pytest

from collector.apify import Apify, BudgetReached, RunFailed, month_spend, monthly_cap
from collector.config import MissingSetting
from collector.pipeline.run import run_collector
from collector.pipeline.store import MemoryStore
from collector.sources.base import FetchContext, RawJob, Source, SourceTimeout

NOW = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)


class FakeApify:
    """Answers the Apify endpoints the client uses, and records the calls."""

    def __init__(self, *, used=0.0, plan_max=5.0, final="SUCCEEDED", cost=0.004, items=2,
                 polls_until_done=1, cost_readable=True):
        self.used, self.plan_max = used, plan_max
        self.final, self.cost, self.n_items = final, cost, items
        self.polls_left = polls_until_done
        self.cost_readable = cost_readable
        self.calls: list[tuple[str, str, dict]] = []
        self.started_with: dict | None = None
        self.aborted = False

    def _run(self, status):
        run = {"id": "run1", "status": status, "defaultDatasetId": "ds1"}
        if self.cost_readable and status in {"SUCCEEDED", "FAILED", "TIMED-OUT", "ABORTED"}:
            run["usageTotalUsd"] = self.cost
        return run

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path, params = request.url.path, dict(request.url.params)
        self.calls.append((request.method, path, params))
        assert request.headers["Authorization"] == "Bearer test-token"
        if path == "/v2/users/me/limits":
            return httpx.Response(200, json={"data": {"limits": {"maxMonthlyUsageUsd": self.plan_max},
                                                      "current": {"monthlyUsageUsd": self.used}}})
        if request.method == "POST" and path.endswith("/runs"):
            self.started_with = {"params": params, "input": json.loads(request.content)}
            return httpx.Response(201, json={"data": self._run("RUNNING")})
        if request.method == "POST" and path.endswith("/abort"):
            self.aborted = True
            return httpx.Response(200, json={"data": self._run("ABORTED")})
        if path == "/v2/actor-runs/run1":
            if self.polls_left > 0:
                self.polls_left -= 1
                status = self.final if self.polls_left == 0 else "RUNNING"
            else:
                status = self.final
            return httpx.Response(200, json={"data": self._run(status)})
        if path == "/v2/datasets/ds1/items":
            return httpx.Response(200, json=[{"id": str(n)} for n in range(self.n_items)])
        return httpx.Response(404)


def ctx_for(fake: FakeApify, store: MemoryStore, timeout: float = 120.0) -> FetchContext:
    client = httpx.Client(transport=httpx.MockTransport(fake))
    return FetchContext(client, NOW, NOW - timedelta(hours=6), None, timeout, state={"store": store})


def run_once(apify: Apify, **kw):
    args = {"max_charge_usd": 0.03, "timeout_seconds": 120, "memory_mb": 256, "max_items": 50}
    args.update(kw)
    return apify.run("someone/some-actor", {"searchTerms": ["x"]}, **args)


def test_a_run_returns_items_and_records_its_cost():
    store = MemoryStore()
    fake = FakeApify(cost=0.0042)
    result = run_once(Apify(ctx_for(fake, store), "x", token="test-token"))
    assert len(result.items) == 2 and result.status == "SUCCEEDED"
    assert result.cost_usd == pytest.approx(0.0042)
    assert month_spend(store, NOW.date()) == pytest.approx(0.0042)
    assert store.usage([NOW.date()], "apify:") == {(NOW.date().isoformat(), "apify:x"): pytest.approx(0.0042)}
    assert fake.started_with["params"]["maxTotalChargeUsd"] == "0.0300"
    assert fake.started_with["params"]["memory"] == "256"
    assert fake.calls[1][1] == "/v2/acts/someone~some-actor/runs"


def test_no_run_starts_when_the_month_cap_is_reached():
    store = MemoryStore(settings={"apify_monthly_cap_usd": 1})
    store.add_usage(NOW.date() - timedelta(days=3), "apify:reddit", 0.998)
    fake = FakeApify()
    with pytest.raises(BudgetReached):
        run_once(Apify(ctx_for(fake, store), "x", token="test-token"))
    assert fake.started_with is None


def test_last_months_spend_does_not_count():
    store = MemoryStore(settings={"apify_monthly_cap_usd": 1})
    store.add_usage(date(2026, 11, 30), "apify:x", 5.0)
    assert month_spend(store, NOW.date()) == 0


def test_the_accounts_own_usage_counts_when_it_is_higher():
    store = MemoryStore()  # cap $5, nothing recorded by us
    fake = FakeApify(used=4.99, plan_max=5.0)
    run_once(Apify(ctx_for(fake, store), "x", token="test-token"))
    assert fake.started_with["params"]["maxTotalChargeUsd"] == "0.0100"


def test_an_account_at_its_plan_limit_starts_nothing():
    store = MemoryStore(settings={"apify_monthly_cap_usd": 30})
    fake = FakeApify(used=5.0, plan_max=5.0)
    with pytest.raises(BudgetReached):
        run_once(Apify(ctx_for(fake, store), "x", token="test-token"))
    assert fake.started_with is None


def test_a_failed_run_still_records_its_cost():
    store = MemoryStore()
    fake = FakeApify(final="FAILED", cost=0.001)
    with pytest.raises(RunFailed):
        run_once(Apify(ctx_for(fake, store), "x", token="test-token"))
    assert month_spend(store, NOW.date()) == pytest.approx(0.001)


def test_an_unreadable_cost_is_recorded_as_the_runs_cap():
    store = MemoryStore()
    fake = FakeApify(cost_readable=False)
    run_once(Apify(ctx_for(fake, store), "x", token="test-token"), max_charge_usd=0.02)
    assert month_spend(store, NOW.date()) == pytest.approx(0.02)


def test_a_run_past_the_deadline_is_aborted_and_counted_at_its_cap():
    store = MemoryStore()
    fake = FakeApify(polls_until_done=10**6)
    with pytest.raises(SourceTimeout):
        run_once(Apify(ctx_for(fake, store, timeout=7.0), "x", token="test-token"), max_charge_usd=0.02)
    assert fake.aborted
    assert month_spend(store, NOW.date()) == pytest.approx(0.02)


def test_no_token_is_a_missing_setting(monkeypatch):
    monkeypatch.delenv("APIFY_TOKEN", raising=False)
    with pytest.raises(MissingSetting):
        Apify(ctx_for(FakeApify(), MemoryStore()), "x")


@pytest.mark.parametrize("settings, cap", [
    ({}, 5.0),                                  # default: the free plan's monthly credit
    ({"apify_monthly_cap_usd": "12.5"}, 12.5),
    ({"apify_monthly_cap_usd": "x"}, 5.0),      # unreadable: the default
    ({"apify_monthly_cap_usd": None}, 5.0),
    ({"apify_monthly_cap_usd": -1}, 0.0),       # nothing below zero
    ({"apify_monthly_cap_usd": 0}, 0.0),        # 0 switches paid sources off
])
def test_monthly_cap_setting(settings, cap):
    assert monthly_cap(settings) == cap


# ---- the setting gate (LinkedIn Apify fallback) ----

class GatedSource(Source):
    id = "gated"
    default_interval_minutes = 120
    requires_setting = "linkedin_apify_fallback"

    def __init__(self):
        self.calls = 0

    def fetch(self, ctx):
        self.calls += 1
        return [RawJob(source="gated", source_id="1", url="https://example.com/1", title="Backend Engineer",
                       company="Acme", location="Remote", description="Build APIs.",
                       posted_at=NOW - timedelta(hours=1), is_remote=True)]


def test_a_gated_source_runs_only_while_its_setting_is_on():
    src = GatedSource()
    off = MemoryStore(settings={"linkedin_apify_fallback": False})
    assert run_collector(off, {"gated": src}, "manual", now=NOW, client=httpx.Client())["totals"]["sources"] == 0
    on = MemoryStore(settings={"linkedin_apify_fallback": True})
    assert run_collector(on, {"gated": src}, "manual", now=NOW, client=httpx.Client())["totals"]["sources"] == 1
    assert src.calls == 1


# ---- three accounts, watcher caps, the start gap (SCOPE.md section 3) ----

def test_account_two_uses_its_own_token_and_key(monkeypatch):
    monkeypatch.delenv("APIFY_TOKEN", raising=False)
    monkeypatch.setenv("APIFY_TOKEN2", "test-token")
    store = MemoryStore()
    fake = FakeApify(cost=0.003)
    apify = Apify(ctx_for(fake, store), "watch", account=2)
    assert apify.usage_key == "apify2:watch"
    run_once(apify)
    assert store.usage([NOW.date()], "apify2:") == {(NOW.date().isoformat(), "apify2:watch"): pytest.approx(0.003)}
    assert month_spend(store, NOW.date()) == 0                          # account 1 is untouched
    assert month_spend(store, NOW.date(), "apify2:") == pytest.approx(0.003)


def test_a_missing_account_token_names_its_variable(monkeypatch):
    monkeypatch.delenv("APIFY_TOKEN3", raising=False)
    with pytest.raises(MissingSetting, match="APIFY_TOKEN3"):
        Apify(ctx_for(FakeApify(), MemoryStore()), "x", account=3)


def test_an_unknown_account_is_refused():
    with pytest.raises(ValueError):
        Apify(ctx_for(FakeApify(), MemoryStore()), "x", token="test-token", account=4)


def test_each_account_has_its_own_cap():
    store = MemoryStore(settings={"apify_monthly_cap_usd": 1, "apify2_monthly_cap_usd": 1})
    store.add_usage(NOW.date(), "apify:linkedin", 1.0)                  # account 1 is full
    fake = FakeApify()
    run_once(Apify(ctx_for(fake, store), "watch", token="test-token", account=2))
    assert fake.started_with is not None
    with pytest.raises(BudgetReached):
        run_once(Apify(ctx_for(FakeApify(), store), "other", token="test-token", account=1))


def test_a_watcher_cap_stops_that_watcher_only():
    store = MemoryStore(settings={"apify2_monthly_cap_usd": 5})
    store.add_usage(NOW.date(), "apify2:watch", 3.996)
    with pytest.raises(BudgetReached):
        run_once(Apify(ctx_for(FakeApify(), store), "watch", token="test-token", account=2, watcher_cap_usd=4.0))
    fake = FakeApify()
    run_once(Apify(ctx_for(fake, store), "another", token="test-token", account=2, watcher_cap_usd=4.0))
    assert fake.started_with is not None


def test_a_watcher_cap_limits_the_runs_charge():
    store = MemoryStore(settings={"apify2_monthly_cap_usd": 5})
    store.add_usage(NOW.date(), "apify2:watch", 3.99)
    fake = FakeApify()
    run_once(Apify(ctx_for(fake, store), "watch", token="test-token", account=2, watcher_cap_usd=4.0),
             max_charge_usd=0.03)
    assert fake.started_with["params"]["maxTotalChargeUsd"] == "0.0100"


def test_run_starts_on_one_account_are_spaced(monkeypatch):
    import time as time_module

    import collector.apify as apify_module

    monkeypatch.setattr(apify_module, "START_GAP_SECONDS", 0.2)
    store = MemoryStore()
    apify = Apify(ctx_for(FakeApify(), store), "x", token="test-token")
    started = time_module.monotonic()
    run_once(apify)
    run_once(Apify(ctx_for(FakeApify(), store), "x", token="test-token"))
    assert time_module.monotonic() - started >= 0.2


# ---- pay-per-event costs read early (Apify fills in a run's charges seconds after it ends) ----

PRICING = {"pricingModel": "PAY_PER_EVENT", "pricingPerEvent": {"actorChargeEvents": {
    "post": {"eventPriceUsd": 0.002, "isPrimaryEvent": True},
    "no-result": {"eventPriceUsd": 0.001},
    "apify-actor-start": {"eventPriceUsd": 0.00005, "isOneTimeEvent": True},
    "apify-default-dataset-item": {"eventTieredPricingUsd": {"FREE": {"tieredEventPriceUsd": 0.0009},
                                                             "GOLD": {"tieredEventPriceUsd": 0.00045}}},
}}}


def test_event_cost_from_charged_events_and_items():
    from collector.apify import event_cost, event_prices

    prices, primary = event_prices({"pricingInfo": PRICING})
    assert primary == "post" and prices["apify-default-dataset-item"] == 0.0009      # the highest tier
    run = {"pricingInfo": PRICING, "chargedEventCounts": {"post": 12, "apify-actor-start": 1}}
    assert event_cost(run, 12) == pytest.approx(0.02405)
    empty = {"pricingInfo": PRICING, "chargedEventCounts": {"no-result": 1, "apify-actor-start": 1}}
    assert event_cost(empty, 0) == pytest.approx(0.00105)
    lagging = {"pricingInfo": PRICING, "chargedEventCounts": {"apify-actor-start": 1}}   # posts not counted yet
    assert event_cost(lagging, 12) == pytest.approx(0.02405)
    assert event_cost({"usageTotalUsd": 0.1}, 3) is None


def test_an_early_low_usage_reading_is_not_recorded(monkeypatch):
    store = MemoryStore()
    fake = FakeApify(cost=0.0001, items=12)
    original = fake._run

    def with_pricing(status):
        run = original(status)
        run.update(pricingInfo=PRICING, chargedEventCounts={"apify-actor-start": 1})
        return run

    fake._run = with_pricing
    result = run_once(Apify(ctx_for(fake, store), "x", token="test-token"))
    assert result.cost_usd == pytest.approx(12 * 0.002 + 0.00005)
    assert month_spend(store, NOW.date()) == pytest.approx(0.02405)
