"""Apify actor runs for the paid sources, under the monthly budget cap.

SPEC.md section 3, "Paid sources and the Apify budget":
- The setting `apify_monthly_cap_usd` (default $5, what Apify's free plan renews each
  month) caps the month's spend.
- What each run cost is recorded in `usage` as `apify:<source>` (dollars, per UTC day).
  When the month's total reaches the cap, paid sources stop until the next month.

How one run goes (Apify API v2, read on 14 Dec 2026):
1. POST /v2/acts/{actor}/runs?maxTotalChargeUsd=..&timeout=..&memory=.. with the input as
   JSON. maxTotalChargeUsd caps the run's whole cost: Apify stops the run there and never
   charges more. (The run-sync endpoint returns the items only: no run id and no cost.)
2. GET /v2/actor-runs/{id}?waitForFinish=<=60, repeated until the status is final.
3. GET /v2/datasets/{defaultDatasetId}/items?clean=true for the results.
4. GET the run again for `usageTotalUsd` (the figures settle a few seconds after the end).
   If no cost can be read, the run's charge cap is recorded instead (never too little).

Before each run the budget left is: the cap, minus the higher of (this month's recorded
spend, the account's own usage this billing cycle from GET /v2/users/me/limits), minus what
runs already under way in this process may still spend. The account figure also counts runs
made outside the collector. At most MAX_CONCURRENT_RUNS runs go at once (the free plan
allows 5).

Three accounts (SCOPE.md section 3, "Apify free credit, by account"). Each has its own token,
its own usage keys and its own cap:
  account 1  APIFY_TOKEN   keys apify:<watcher>   cap: setting apify_monthly_cap_usd (default $5)
  account 2  APIFY_TOKEN2  keys apify2:<watcher>  cap: setting apify2_monthly_cap_usd (default $5)
  account 3  APIFY_TOKEN3  keys apify3:<watcher>  cap: setting apify3_monthly_cap_usd (default $5)
A watcher (one paid reader, which may be several sources) can also have a hard monthly cap
of its own, from its config file: it stops for the month when its recorded spend reaches it.

The token goes only in the Authorization header. Nothing here logs inputs, items or URLs.
"""

from __future__ import annotations

import logging
import math
import os
import threading
import time
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from collector.config import MissingSetting
from collector.log import describe_error
from collector.sources.base import FetchContext, SourceTimeout

log = logging.getLogger("collector.apify")

API = "https://api.apify.com/v2"
TERMINAL = {"SUCCEEDED", "FAILED", "TIMED-OUT", "ABORTED"}
DEFAULT_CAP_USD = 5.0
MIN_RUN_BUDGET_USD = 0.005     # do not start a run with less than this left
MAX_CONCURRENT_RUNS = 4
MAX_WAIT_SECONDS = 60          # Apify's ceiling for waitForFinish
START_GAP_SECONDS = 1.2        # between run starts on one account (some actors allow about 1 a second)
SETTLE_SECONDS = 3.0           # a finished run's cost settles about 2 s after it ends (measured 20 Dec)

ACCOUNTS: dict[int, tuple[str, str, str]] = {   # account -> (token env, usage key prefix, cap setting)
    1: ("APIFY_TOKEN", "apify:", "apify_monthly_cap_usd"),
    2: ("APIFY_TOKEN2", "apify2:", "apify2_monthly_cap_usd"),
    3: ("APIFY_TOKEN3", "apify3:", "apify3_monthly_cap_usd"),
}

_budget_lock = threading.RLock()   # budget check and reservation happen together
_reserved: dict[tuple[int, str | None], float] = {}   # charge caps of runs under way: (account, None) and (account, watcher)
_slots = threading.BoundedSemaphore(MAX_CONCURRENT_RUNS)
_start_lock = threading.Lock()
_last_start: dict[int, float] = {}   # account -> monotonic time of its last run start


class ApifyError(Exception):
    """An Apify run could not give results. The message never holds input or output."""


class BudgetReached(ApifyError):
    """The month's Apify spend has reached the cap: paid sources wait for next month."""


class RunFailed(ApifyError):
    def __init__(self, run_status: str) -> None:
        super().__init__(f"Apify run ended {run_status}")
        self.run_status = run_status


@dataclass
class RunResult:
    items: list[dict[str, Any]]
    cost_usd: float
    status: str


def event_prices(run: dict[str, Any]) -> tuple[dict[str, float], str | None]:
    """A pay-per-event actor's prices from its run ({event: dollars}, the primary event). A tiered
    price counts at its highest tier (the Free plan's), so the cost is never read too low."""
    events = (((run.get("pricingInfo") or {}).get("pricingPerEvent") or {}).get("actorChargeEvents")) or {}
    prices: dict[str, float] = {}
    primary = None
    for name, event in events.items() if isinstance(events, dict) else ():
        if not isinstance(event, dict):
            continue
        found = [event.get("eventPriceUsd")]
        tiers = event.get("eventTieredPricingUsd")
        if isinstance(tiers, dict):
            found += [t.get("tieredEventPriceUsd") for t in tiers.values() if isinstance(t, dict)]
        known = [float(p) for p in found if isinstance(p, (int, float)) and math.isfinite(p) and p >= 0]
        if known:
            prices[str(name)] = max(known)
            if event.get("isPrimaryEvent") is True:
                primary = str(name)
    return prices, primary


def event_cost(run: dict[str, Any], n_items: int) -> float | None:
    """The cost the run's charged events add up to, and at least one primary event per item
    returned plus the start (Apify fills in a run's charges a few seconds after it ends)."""
    prices, primary = event_prices(run)
    if not prices:
        return None
    counts = run.get("chargedEventCounts") or {}
    total = sum(prices.get(str(k), 0.0) * float(v) for k, v in counts.items()
                if isinstance(v, (int, float)) and not isinstance(v, bool)) if isinstance(counts, dict) else 0.0
    if primary is not None:
        total = max(total, n_items * prices[primary] + prices.get("apify-actor-start", 0.0))
    return total


def month_days(today: date) -> list[date]:
    first = today.replace(day=1)
    return [first + timedelta(days=n) for n in range((today - first).days + 1)]


def month_spend(store: Any, today: date, prefix: str = "apify:", key: str | None = None) -> float:
    """Dollars recorded this UTC month under keys with this prefix (one account), or under one key."""
    rows = store.usage(month_days(today), prefix)
    return sum(float(v) for (_day, k), v in rows.items()
               if (k == key if key is not None else str(k).startswith(prefix)))


def monthly_cap(settings: dict[str, Any], setting: str = "apify_monthly_cap_usd") -> float:
    try:
        cap = float(settings.get(setting, DEFAULT_CAP_USD))
    except (TypeError, ValueError):
        cap = DEFAULT_CAP_USD
    return cap if math.isfinite(cap) and cap > 0 else 0.0


def _reserve(keys: list[tuple[int, str | None]], amount: float) -> None:
    with _budget_lock:
        for k in keys:
            _reserved[k] = _reserved.get(k, 0.0) + amount


def _release(keys: list[tuple[int, str | None]], amount: float) -> None:
    with _budget_lock:
        for k in keys:
            _reserved[k] = max(0.0, _reserved.get(k, 0.0) - amount)


class Apify:
    """Runs actors for one watcher (a source, or a group of sources that share a cap) within
    one collector run (one FetchContext), on one of the Apify accounts."""

    def __init__(self, ctx: FetchContext, source_id: str, token: str | None = None, *,
                 account: int = 1, watcher_cap_usd: float | None = None) -> None:
        if account not in ACCOUNTS:
            raise ValueError("unknown Apify account")
        self.ctx = ctx
        self.source_id = source_id      # the watcher: its spend is recorded as <prefix><source_id>
        self.account = account
        self.token_env, self.prefix, self.cap_setting = ACCOUNTS[account]
        self.watcher_cap_usd = watcher_cap_usd
        self.store = ctx.state.get("store")
        token = (token if token is not None else os.environ.get(self.token_env, "")).strip()
        if not token:
            raise MissingSetting(f"{self.token_env} is not set (put it in .env locally, or in GitHub secrets)")
        self._headers = {"Authorization": f"Bearer {token}"}

    @property
    def usage_key(self) -> str:
        return f"{self.prefix}{self.source_id}"

    # ---- HTTP ----

    def _request(self, method: str, path: str, *, params: dict[str, Any] | None = None,
                 json: Any = None, timeout: float = 30.0) -> Any:
        self.ctx.check_deadline()
        self.ctx.requests += 1
        response = self.ctx.client.request(
            method, API + path, params=params, json=json, headers=self._headers,
            timeout=max(1.0, min(timeout, self.ctx.remaining())),
        )
        response.raise_for_status()
        return response.json()

    # ---- budget ----

    def budget_left(self) -> float:
        settings = self.store.settings() if self.store is not None else {}
        cap = monthly_cap(settings, self.cap_setting)
        today = self.ctx.now.date()
        spent = month_spend(self.store, today, self.prefix) if self.store is not None else 0.0
        account_left = math.inf
        try:
            limits = (self._request("GET", "/users/me/limits") or {}).get("data") or {}
            used = float((limits.get("current") or {}).get("monthlyUsageUsd") or 0.0)
            spent = max(spent, used)
            plan_max = (limits.get("limits") or {}).get("maxMonthlyUsageUsd")
            if plan_max is not None:
                account_left = float(plan_max) - used
        except SourceTimeout:
            raise
        except Exception as exc:  # the cap still applies with our own records
            log.warning("apify: account usage not readable: %s", describe_error(exc))
        with _budget_lock:
            reserved = _reserved.get((self.account, None), 0.0)
            watcher_reserved = _reserved.get((self.account, self.source_id), 0.0)
        left = min(cap - spent - reserved, account_left)
        if self.watcher_cap_usd is not None:
            watcher_spent = (month_spend(self.store, today, self.prefix, self.usage_key)
                             if self.store is not None else 0.0)
            left = min(left, float(self.watcher_cap_usd) - watcher_spent - watcher_reserved)
        return left

    def _record(self, cost: float) -> None:
        if self.store is None or cost <= 0:
            return
        try:
            self.store.add_usage(self.ctx.now.date(), self.usage_key, round(cost, 6))
        except Exception as exc:
            log.error("apify: could not record the cost of a run: %s", describe_error(exc))

    # ---- runs ----

    def run(self, actor: str, run_input: dict[str, Any], *, max_charge_usd: float,
            timeout_seconds: int, memory_mb: int, max_items: int) -> RunResult:
        """Run one actor and return its dataset items. Raises BudgetReached when the month's
        budget is used up, RunFailed when the run gave nothing, SourceTimeout at the deadline."""
        if not _slots.acquire(timeout=max(0.0, self.ctx.remaining())):
            raise SourceTimeout()
        try:
            keys = [(self.account, None), (self.account, self.source_id)]
            with _budget_lock:
                charge = round(min(max_charge_usd, self.budget_left()), 4)
                if charge < MIN_RUN_BUDGET_USD:
                    raise BudgetReached("Apify budget for this month is used up")
                _reserve(keys, charge)
            try:
                return self._run(actor, run_input, charge, timeout_seconds, memory_mb, max_items)
            finally:
                _release(keys, charge)
        finally:
            _slots.release()

    def _wait_for_start_slot(self) -> None:
        with _start_lock:
            wait = _last_start.get(self.account, -math.inf) + START_GAP_SECONDS - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            _last_start[self.account] = time.monotonic()

    def _run(self, actor: str, run_input: dict[str, Any], charge: float, timeout_seconds: int,
             memory_mb: int, max_items: int) -> RunResult:
        timeout_seconds = max(10, min(int(timeout_seconds), int(self.ctx.remaining()) - 5))
        self._wait_for_start_slot()
        run = self._request(
            "POST", f"/acts/{actor.replace('/', '~')}/runs",
            params={"maxTotalChargeUsd": f"{charge:.4f}", "timeout": timeout_seconds, "memory": memory_mb},
            json=run_input,
        )["data"]
        run_id = run["id"]
        items: list[dict[str, Any]] = []
        try:
            while run.get("status") not in TERMINAL:
                if self.ctx.remaining() < 8:
                    self._abort(run_id)
                    raise SourceTimeout()
                wait = int(min(MAX_WAIT_SECONDS, self.ctx.remaining() - 6))
                run = self._request("GET", f"/actor-runs/{run_id}", params={"waitForFinish": wait},
                                    timeout=wait + 15)["data"]
            if run["status"] != "FAILED" and run.get("defaultDatasetId"):
                got = self._request("GET", f"/datasets/{run['defaultDatasetId']}/items",
                                    params={"clean": "true", "format": "json", "limit": max_items})
                items = [i for i in got if isinstance(i, dict)] if isinstance(got, list) else []
        finally:
            cost = self._final_cost(run_id, run, charge, len(items))
            self._record(cost)
        status = str(run["status"])
        log.info("apify: source=%s account=%d status=%s items=%d cost_usd=%.4f",
                 self.source_id, self.account, status, len(items), cost)
        if status == "FAILED" or (status != "SUCCEEDED" and not items):
            raise RunFailed(status)
        return RunResult(items, cost, status)

    def _final_cost(self, run_id: str, run: dict[str, Any], charge: float, n_items: int = 0) -> float:
        """The run's cost: the largest of its readings (usage, and its charged events at their
        prices, at least one primary event per item returned); the charge cap if none can be read
        or the run did not finish. Apify fills in a run's charges a few seconds after it ends,
        so a single early reading would count too little."""
        readings = [run.get("usageTotalUsd"), event_cost(run, n_items)]
        if run.get("status") in TERMINAL:
            if self.ctx.remaining() > SETTLE_SECONDS + 20:
                time.sleep(SETTLE_SECONDS)
            try:
                again = self._request("GET", f"/actor-runs/{run_id}", timeout=15)["data"]
                readings += [again.get("usageTotalUsd"), event_cost(again, n_items)]
            except Exception as exc:
                log.warning("apify: run cost not readable: %s", describe_error(exc))
        known = [float(r) for r in readings if isinstance(r, (int, float)) and math.isfinite(r)]
        if not known or run.get("status") not in TERMINAL:
            return charge
        return max(known)

    def _abort(self, run_id: str) -> None:
        """Stop a run we can no longer wait for (its own timeout stops it anyway)."""
        try:
            self.ctx.requests += 1
            self.ctx.client.request("POST", f"{API}/actor-runs/{run_id}/abort", headers=self._headers, timeout=5)
        except Exception as exc:
            log.warning("apify: abort failed: %s", describe_error(exc))
