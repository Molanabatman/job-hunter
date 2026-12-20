"""Freelancer.com as a source of project leads (SCOPE.md section 4, M16).

Freelancer.com's official API answers without login: GET /api/projects/0.1/projects/active/
with sort_field=time_submitted returns the newest active projects, 100 a call (checked 20 Dec
2026: 200 OK, 200 requests a minute and 1,000 an hour; the 100 newest covered about 3 hours).
Each project has an id, title, full description, seo_url, type (fixed or hourly), budget
(minimum, maximum), currency (code and rate to the US dollar), bid count, skills with their
categories, language, local flag and upgrades. The API returns nothing about the client
without login, and nothing about the client is read here.

The free plan has 6 bids a month, so a hard filter keeps only projects worth one
(config/freelancer.yaml): a hard currency, a budget top of $250 (fixed) or $20 an hour,
posted under 30 minutes ago, at most 20 bids, English, two software skills (the API files some
design and marketing skills under software: those do not count), not local, and open to a new
account. The AI lead check does the rest.

The API terms (freelancer.com/about/apiterms) allow personal use within the rate limit; the
data stays private and is not passed on. One call every 5 minutes is 12 an hour.
Logs carry counts only.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import yaml

from collector.sources.base import FetchContext, RawJob, Source
from collector.text import html_to_text, parse_time

log = logging.getLogger("collector.freelancer")

API = "https://www.freelancer.com/api/projects/0.1/projects/active/"
SITE = "https://www.freelancer.com/projects/"
PLACE = "Freelancer.com"
CONFIG = Path(__file__).resolve().parents[2] / "config" / "freelancer.yaml"


def load_config(path: Path | None = None) -> dict[str, Any]:
    raw = yaml.safe_load((path or CONFIG).read_text(encoding="utf-8")) or {}
    return {
        "limit": max(1, min(100, int(raw.get("limit", 100)))),
        "max_age_minutes": int(raw.get("max_age_minutes", 30)),
        "max_bids": int(raw.get("max_bids", 20)),
        "min_budget_usd": float(raw.get("min_budget_usd", 250)),
        "min_hourly_usd": float(raw.get("min_hourly_usd", 20)),
        "currencies": {str(c).upper() for c in raw.get("currencies") or []},
        "languages": {str(c).lower() for c in raw.get("languages") or []},
        "categories": {str(c) for c in raw.get("categories") or []},
        "ignore_skills": {str(c).lower() for c in raw.get("ignore_skills") or []},
        "skip_upgrades": {str(c) for c in raw.get("skip_upgrades") or []},
    }


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _money(amount: float) -> str:
    return f"{amount:,.0f}" if amount == int(amount) else f"{amount:,.2f}"


def budget_line(project: dict[str, Any]) -> tuple[str | None, float | None]:
    """("$250 - $750 USD, fixed price", top in US dollars), from the project's own budget."""
    budget = project.get("budget") or {}
    currency = project.get("currency") or {}
    low, high = _number(budget.get("minimum")), _number(budget.get("maximum"))
    rate = _number(currency.get("exchange_rate"))
    code = str(currency.get("code") or "").upper()
    sign = str(currency.get("sign") or "")
    top = high if high is not None else low
    if top is None or not code:
        return None, None
    hourly = project.get("type") == "hourly"
    amounts = f"{sign}{_money(low)} - {sign}{_money(high)}" if low is not None and high is not None and high != low \
        else f"{sign}{_money(top)}"
    text = f"{amounts} {code}{' an hour' if hourly else ''}, {'hourly' if hourly else 'fixed price'}"
    return text, (top * rate if rate else None)


def _software(project: dict[str, Any], config: dict[str, Any]) -> bool:
    """At least two software skills, or one that is half the project's skills."""
    skills = [j for j in project.get("jobs") or [] if isinstance(j, dict)]
    soft = [j for j in skills if ((j.get("category") or {}).get("name") in config["categories"]
                                  and str(j.get("name") or "").lower() not in config["ignore_skills"])]
    return len(soft) >= 2 or (len(soft) == 1 and len(skills) <= 2)


def _why_not(project: dict[str, Any], config: dict[str, Any], now: datetime) -> str | None:
    """The reason a project fails the hard filter, or None when it passes."""
    if project.get("status") not in (None, "active") or project.get("deleted") or project.get("hireme"):
        return "closed"
    if project.get("frontend_project_status") not in (None, "open"):
        return "closed"
    posted = parse_time(project.get("time_submitted"))
    if posted is None or now - posted > timedelta(minutes=config["max_age_minutes"]):
        return "old"
    upgrades = project.get("upgrades") or {}
    if project.get("local") or any(upgrades.get(u) for u in config["skip_upgrades"]):
        return "closed"
    if config["languages"] and str(project.get("language") or "").lower() not in config["languages"]:
        return "language"
    if config["categories"] and not _software(project, config):
        return "not_software"
    if str((project.get("currency") or {}).get("code") or "").upper() not in config["currencies"]:
        return "currency"
    _text, top_usd = budget_line(project)
    floor = config["min_hourly_usd"] if project.get("type") == "hourly" else config["min_budget_usd"]
    if top_usd is None or top_usd < floor:
        return "budget"
    bids = (project.get("bid_stats") or {}).get("bid_count")
    if not isinstance(bids, int) or bids > config["max_bids"]:
        return "bids"
    return None


def parse_projects(data: Any, config: dict[str, Any], now: datetime) -> tuple[list[RawJob], dict[str, int]]:
    """(leads that pass the hard filter, counts of the others by reason). Raises ValueError
    on a payload that is not the API's answer."""
    if not isinstance(data, dict) or data.get("status") != "success":
        raise ValueError("freelancer.com answer is not a success")
    projects = (data.get("result") or {}).get("projects")
    if not isinstance(projects, list):
        raise ValueError("freelancer.com answer has no projects")
    jobs: list[RawJob] = []
    dropped: dict[str, int] = {}
    for p in projects:
        if not isinstance(p, dict) or not isinstance(p.get("id"), int) or not p.get("title") or not p.get("seo_url"):
            dropped["unreadable"] = dropped.get("unreadable", 0) + 1
            continue
        why = _why_not(p, config, now)
        if why:
            dropped[why] = dropped.get(why, 0) + 1
            continue
        budget, _usd = budget_line(p)
        skills = [str(j.get("name")) for j in p.get("jobs") or [] if isinstance(j, dict) and j.get("name")]
        head = [f"Budget: {budget}"] if budget else []
        if skills:
            head.append("Skills: " + ", ".join(skills[:12]))
        body = html_to_text(str(p.get("description") or p.get("preview_description") or ""))
        extra: dict[str, Any] = {"place": PLACE, "route_forced": "free_bid", "quote_expected": True,
                                 "replies": (p.get("bid_stats") or {}).get("bid_count")}
        if (p.get("upgrades") or {}).get("fulltime"):
            extra["job_type"] = "Full Time"
        jobs.append(RawJob(
            source="freelancer",
            source_id=str(p["id"]),
            url=SITE + str(p["seo_url"]).lstrip("/"),
            title=" ".join(str(p["title"]).split()),
            company=None,
            location=None,
            description="\n".join(head) + ("\n\n" if head else "") + body,
            posted_at=parse_time(p.get("time_submitted")),
            extra=extra,
        ))
    return jobs, dropped


class Freelancer(Source):
    id = "freelancer"
    kind = "leads"
    default_interval_minutes = 5
    gives_post_time = True
    timeout_seconds = 45.0

    def fetch(self, ctx: FetchContext) -> list[RawJob]:
        config = load_config()
        data = ctx.get_json(API, params={
            "limit": config["limit"], "sort_field": "time_submitted", "job_details": "true",
            "full_description": "true",
        })
        jobs, dropped = parse_projects(data, config, ctx.now)
        log.info("freelancer: kept=%d dropped[%s]", len(jobs),
                 " ".join(f"{k}={v}" for k, v in sorted(dropped.items())))
        return jobs


SOURCES = [Freelancer]
