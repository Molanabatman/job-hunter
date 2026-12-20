"""The Upwork watcher (SCOPE.md section 4, "The Upwork lane"; M17), through Apify.

Read only, with no Upwork account: hyperbach/upwork-scraper-ai serves its own index of public
Upwork posts (about 3 minutes behind Upwork). "notifications_only" returns only the posts new
since the last run of the same search, so each post is paid for once. Only the fields listed
in config/upwork.yaml are asked for: the post, its budget, skills, the applicant count and the
client facts Upwork prints on the post (payment verified, hires, total spent, allowed
countries). Client location, city, company size and the actor's AI "named entities" are never
read. Who the client is comes only from what the post itself says (the lead check).

The hard filter runs before the AI check: payment verified, has hired before, a budget floor,
open to Pakistan, not too old, not swamped with applicants. Every Upwork lead starts as "bid
only"; the lane (collector/pipeline/upwork_lane.py) then looks for an open route. Its score is
worked out as if a route will be found, so "bid only" ranks Upwork leads among themselves.

Costs (Free plan, 20 Dec 2026): $0.0009 a post, $0.0004 a run start. Hard cap: $2 a month on
the third Apify account (watcher "upwork"), $0.03 a run. Starts switched off: the owner
switches it on after approving the cost. Logs carry counts only.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import yaml

from collector.apify import ACCOUNTS, Apify, BudgetReached
from collector.sources.base import FetchContext, RawJob, Source
from collector.text import html_to_text, parse_time

log = logging.getLogger("collector.upwork")

CONFIG = Path(__file__).resolve().parents[2] / "config" / "upwork.yaml"
JOB_PREFIX = "https://www.upwork.com/jobs/"
_ID = re.compile(r"^[0-9]{6,30}$")
_NAME = re.compile(r"^[a-z0-9_]{1,40}$")


def load_config(path: Path | None = None) -> dict[str, Any]:
    raw = yaml.safe_load((path or CONFIG).read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("upwork.yaml is not a mapping")
    account = int(raw.get("account", 3))
    if account not in ACCOUNTS:
        raise ValueError("upwork.yaml: account must be 1, 2 or 3")
    searches = []
    for s in raw.get("searches") or []:
        if not isinstance(s, dict) or not isinstance(s.get("filters"), dict) or not s["filters"]:
            continue
        name = str(s.get("name") or "")
        if not _NAME.match(name):
            raise ValueError("upwork.yaml: each search needs a short lower-case name")
        if s.get("enabled", True):
            searches.append({"name": name, "filters": dict(s["filters"])})
    filt = raw.get("filter") if isinstance(raw.get("filter"), dict) else {}
    lane = raw.get("lane") if isinstance(raw.get("lane"), dict) else {}
    config = {
        "account": account,
        "watcher": str(raw.get("watcher") or "upwork"),
        "monthly_cap_usd": float(raw.get("monthly_cap_usd", 2.0)),
        "actor": str(raw.get("actor") or "").strip(),
        "client_id": str(raw.get("client_id") or "jobhunter-live"),
        "test_client_id": str(raw.get("test_client_id") or "jobhunter-test"),
        "max_charge_usd": float(raw.get("max_charge_usd", 0.03)),
        "memory_mb": int(raw.get("memory_mb", 1024)),
        "run_timeout_seconds": int(raw.get("run_timeout_seconds", 120)),
        "limit": max(1, min(200, int(raw.get("limit", 30)))),
        "searches": searches,
        "fields": [str(f) for f in raw.get("fields") or [] if str(f)],
        "max_age_hours": float(filt.get("max_age_hours", 6)),
        "min_hires": int(filt.get("min_hires", 1)),
        "min_fixed_usd": float(filt.get("min_fixed_usd", 150)),
        "min_hourly_usd": float(filt.get("min_hourly_usd", 15)),
        "max_applicants": int(filt.get("max_applicants", 100)),
        "place": str(raw.get("place") or "Upwork"),
        "lane": {
            "min_score": int(lane.get("min_score", 50)),
            "search_min_score": int(lane.get("search_min_score", 60)),
            "max_leads_per_run": int(lane.get("max_leads_per_run", 5)),
            "budget_seconds": float(lane.get("budget_seconds", 60)),
            "search_daily_max": int(lane.get("search_daily_max", 30)),
            "open_places": [str(h).lower() for h in lane.get("open_places") or []],
            "not_business_sites": [str(h).lower() for h in lane.get("not_business_sites") or []],
        },
    }
    if not config["actor"]:
        raise ValueError("upwork.yaml needs an actor")
    if not searches:
        raise ValueError("upwork.yaml needs at least one search")
    if "id" not in config["fields"]:
        config["fields"].insert(0, "id")
    return config


def run_input(config: dict[str, Any], search: dict[str, Any], *, client_id: str | None = None,
              estimate_poll_minutes: int | None = None) -> dict[str, Any]:
    """The actor input for one search: new posts since the last run of this search only."""
    data = dict(search["filters"])
    data.update({
        "notifications_only": True,
        "limit": config["limit"],
        "fields": list(config["fields"]),
        "clientId": client_id or config["client_id"],
        "whats_new": False,
    })
    if estimate_poll_minutes is not None:      # measure the search instead of running it (one row)
        data.update({"estimate": True, "estimate_poll_minutes": estimate_poll_minutes})
    return data


def _num(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _money(value: float) -> str:
    return f"${value:,.0f}" if value >= 10 else f"${value:,.2f}"


def budget(item: dict[str, Any]) -> tuple[str | None, str | None, float | None]:
    """(budget line, "fixed" or "hourly", the top in dollars)."""
    kind = str(item.get("price_type") or "").lower()
    if kind.startswith("fixed"):
        price = _num(item.get("price"))
        if price and price > 0:
            return f"{_money(price)}, fixed price", "fixed", price
        return None, "fixed", None
    if kind.startswith("hourly"):
        low, high = _num(item.get("price_min")), _num(item.get("price_max"))
        if high and high > 0:
            text = f"{_money(low)} - {_money(high)} an hour" if low and low > 0 and low != high else f"{_money(high)} an hour"
            return f"{text}, hourly", "hourly", high
        if low and low > 0:
            return f"{_money(low)} an hour, hourly", "hourly", low
        return None, "hourly", None
    return None, None, None


def client_line(item: dict[str, Any]) -> str:
    parts = ["payment verified" if item.get("buyer_payment_verified") is True else "payment not verified"]
    hires = _num(item.get("hires"))
    if hires is not None:
        parts.append(f"{int(hires)} hire{'s' if hires != 1 else ''} before")
    spent = _num(item.get("total_spent"))
    if spent:
        parts.append(f"about {_money(round(spent, -2) if spent >= 1000 else spent)} spent on Upwork")
    return ", ".join(parts)


def _countries(value: Any) -> list[str]:
    if isinstance(value, str):
        return [c.strip() for c in value.split(",") if c.strip()]
    if isinstance(value, list):
        return [str(c).strip() for c in value if isinstance(c, str) and c.strip()]
    return []


def why_not(item: dict[str, Any], config: dict[str, Any], now: datetime) -> str | None:
    """A short reason code when the post fails the hard filter."""
    posted = parse_time(item.get("date_posted"))
    if posted is None or now - posted > timedelta(hours=config["max_age_hours"]):
        return "old"
    if item.get("buyer_payment_verified") is not True:
        return "not_verified"
    hires = _num(item.get("hires"))
    if hires is None or hires < config["min_hires"]:
        return "never_hired"
    _text, kind, top = budget(item)
    if top is not None and ((kind == "fixed" and top < config["min_fixed_usd"])
                            or (kind == "hourly" and top < config["min_hourly_usd"])):
        return "budget"
    countries = _countries(item.get("qual_countries"))
    if countries and not any("pakistan" in c.lower() for c in countries):
        return "location"
    applicants = _num(item.get("client_total_applicants"))
    if applicants is not None and applicants > config["max_applicants"]:
        return "applicants"
    return None


def parse_items(items: list[dict[str, Any]], source: str, config: dict[str, Any],
                now: datetime) -> tuple[list[RawJob], dict[str, int]]:
    jobs: list[RawJob] = []
    dropped: dict[str, int] = {}
    seen: set[str] = set()
    for item in items:
        if not isinstance(item, dict):
            continue
        job_id = str(item.get("id") or "").lstrip("~")
        url = item.get("url")
        title = item.get("title")
        text = html_to_text(item.get("description")) if isinstance(item.get("description"), str) else ""
        if (not _ID.match(job_id) or job_id in seen or not isinstance(url, str) or not url.startswith(JOB_PREFIX)
                or not isinstance(title, str) or not title.strip() or not text.strip()):
            dropped["unreadable"] = dropped.get("unreadable", 0) + 1
            continue
        reason = why_not(item, config, now)
        if reason:
            dropped[reason] = dropped.get(reason, 0) + 1
            continue
        seen.add(job_id)
        line, _kind, _top = budget(item)
        head = []
        if line:
            head.append(f"Budget: {line}")
        skills = item.get("skills")
        if isinstance(skills, str) and skills.strip():
            head.append(f"Skills: {skills.strip()[:300]}")
        head.append(f"Client: {client_line(item)}")
        extra: dict[str, Any] = {
            "place": config["place"],
            "route_forced": "bid_only",          # the lane looks for an open route after saving
            "score_route": "outside_contact",    # scored as if one is found
            "lane": "upwork",
            "quote_expected": False,
        }
        applicants = _num(item.get("client_total_applicants"))
        if applicants is not None and applicants >= 0:
            extra["replies"] = int(applicants)
        jobs.append(RawJob(
            source=source,
            source_id=job_id,
            url=url.split("?", 1)[0].split("#", 1)[0],
            title=title.strip()[:200],
            company=None,
            location=None,
            description="\n".join(head) + "\n\n" + text.strip(),
            posted_at=parse_time(item.get("date_posted")),
            extra=extra,
        ))
    return jobs, dropped


class Upwork(Source):
    id = "upwork"
    kind = "leads"
    default_interval_minutes = 30
    gives_post_time = True
    default_enabled = False            # paid: switched on by the owner
    timeout_seconds = 200.0

    def fetch(self, ctx: FetchContext) -> list[RawJob]:
        config = load_config()
        apify = Apify(ctx, config["watcher"], account=config["account"],
                      watcher_cap_usd=config["monthly_cap_usd"])
        items: list[dict[str, Any]] = []
        for search in config["searches"]:
            try:
                result = apify.run(
                    config["actor"], run_input(config, search), max_charge_usd=config["max_charge_usd"],
                    timeout_seconds=config["run_timeout_seconds"], memory_mb=config["memory_mb"],
                    max_items=config["limit"])
            except BudgetReached:
                log.info("%s: monthly Apify cap reached, run not started", self.id)
                break
            items += result.items
        jobs, dropped = parse_items(items, self.id, config, ctx.now)
        log.info("upwork: searches=%d items=%d kept=%d dropped[%s]", len(config["searches"]), len(items),
                 len(jobs), " ".join(f"{k}={v}" for k, v in sorted(dropped.items())))
        return jobs


SOURCES = [Upwork]
