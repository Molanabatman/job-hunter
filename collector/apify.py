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

The token goes only in the Authorization header. Nothing here logs inputs, items or URLs.
"""

from __future__ import annotations

import logging
import math
import os
import threading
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

_budget_lock = threading.RLock()   # budget check and reservation happen together
_reserved_usd = 0.0                # charge caps of runs under way in this process
_slots = threading.BoundedSemaphore(MAX_CONCURRENT_RUNS)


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


def month_days(today: date) -> list[date]:
    first = today.replace(day=1)
    return [first + timedelta(days=n) for n in range((today - first).days + 1)]


def month_spend(store: Any, today: date) -> float:
    """Dollars recorded under apify:* keys this UTC month."""
    rows = store.usage(month_days(today), "apify:")
    return sum(float(v) for (_day, key), v in rows.items() if str(key).startswith("apify:"))


def monthly_cap(settings: dict[str, Any]) -> float:
    try:
        cap = float(settings.get("apify_monthly_cap_usd", DEFAULT_CAP_USD))
    except (TypeError, ValueError):
        cap = DEFAULT_CAP_USD
    return cap if math.isfinite(cap) and cap > 0 else 0.0


def _reserve(amount: float) -> None:
    global _reserved_usd
    with _budget_lock:
        _reserved_usd += amount


def _release(amount: float) -> None:
    global _reserved_usd
    with _budget_lock:
        _reserved_usd = max(0.0, _reserved_usd - amount)


class Apify:
    """Runs actors for one source within one collector run (one FetchContext)."""

    def __init__(self, ctx: FetchContext, source_id: str, token: str | None = None) -> None:
        self.ctx = ctx
        self.source_id = source_id
        self.store = ctx.state.get("store")
        token = (token if token is not None else os.environ.get("APIFY_TOKEN", "")).strip()
        if not token:
            raise MissingSetting("APIFY_TOKEN is not set (put it in .env locally, or in GitHub secrets)")
        self._headers = {"Authorization": f"Bearer {token}"}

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
        cap = monthly_cap(settings)
        spent = month_spend(self.store, self.ctx.now.date()) if self.store is not None else 0.0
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
            reserved = _reserved_usd
        return min(cap - spent - reserved, account_left)

    def _record(self, cost: float) -> None:
        if self.store is None or cost <= 0:
            return
        try:
            self.store.add_usage(self.ctx.now.date(), f"apify:{self.source_id}", round(cost, 6))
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
            with _budget_lock:
                charge = round(min(max_charge_usd, self.budget_left()), 4)
                if charge < MIN_RUN_BUDGET_USD:
                    raise BudgetReached("Apify budget for this month is used up")
                _reserve(charge)
            try:
                return self._run(actor, run_input, charge, timeout_seconds, memory_mb, max_items)
            finally:
                _release(charge)
        finally:
            _slots.release()

    def _run(self, actor: str, run_input: dict[str, Any], charge: float, timeout_seconds: int,
             memory_mb: int, max_items: int) -> RunResult:
        timeout_seconds = max(10, min(int(timeout_seconds), int(self.ctx.remaining()) - 5))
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
            cost = self._final_cost(run_id, run, charge)
            self._record(cost)
        status = str(run["status"])
        log.info("apify: source=%s status=%s items=%d cost_usd=%.4f", self.source_id, status, len(items), cost)
        if status == "FAILED" or (status != "SUCCEEDED" and not items):
            raise RunFailed(status)
        return RunResult(items, cost, status)

    def _final_cost(self, run_id: str, run: dict[str, Any], charge: float) -> float:
        """The run's cost: the larger of the two readings; the charge cap if none can be read
        or the run did not finish (so the budget never counts too little)."""
        readings = [run.get("usageTotalUsd")]
        if run.get("status") in TERMINAL:
            try:
                readings.append(self._request("GET", f"/actor-runs/{run_id}", timeout=15)["data"].get("usageTotalUsd"))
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
