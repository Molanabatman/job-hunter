"""LinkedIn posts as a source of project leads (SCOPE.md sections 3 and 4, M16), through Apify.

Read only and logged out: the reader (harvestapi/linkedin-post-search) runs on Apify's servers
with no LinkedIn account of the owner's. Nothing is posted, liked or commented. It searches the
owner's chosen "buyer" phrases (config/linkedin_posts.yaml), newest first, for posts since the
last good run, and reads only the post id, text, time and comment count. The author block, the
share link and any reactions or comments are never read or kept. The lead's link is built from
the post id alone (https://www.linkedin.com/feed/update/urn:li:activity:<id>/), so the poster's
profile handle in the reader's own link is not kept either.

Fields (the actor's README and input schema, read through the Apify API on 20 Dec 2026):
  type        "post" (reactions and comments, if ever switched on, come as other types: skipped)
  id          the activity id, digits
  content     the post text
  postedAt    {timestamp (ms), date (ISO)}; the activity id also holds the time (id >> 22 = ms)
  engagement  {comments: n, ...}

Costs (Free plan, 20 Dec 2026): $0.002 a post returned, $0.00005 a run start, $0.001 for a search
that finds nothing. The smallest charge cap Apify accepts for this actor is $0.01. Hard caps:
$0.03 a run, a daily cap (about 75 posts) and a monthly cap of its own, on the live account.
Starts switched off: the owner switches it on after the phrase test (scripts/linkedin_phrases.py)
and approving the cost. With no phrases in the config it does nothing.

Logs carry counts only.
"""

from __future__ import annotations

import html
import logging
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import yaml

from collector.apify import ACCOUNTS, Apify, BudgetReached
from collector.sources.base import FetchContext, RawJob, Source
from collector.text import parse_time

log = logging.getLogger("collector.linkedin_posts")

CONFIG = Path(__file__).resolve().parents[2] / "config" / "linkedin_posts.yaml"
POST_URL = "https://www.linkedin.com/feed/update/urn:li:activity:{}/"
MIN_CHARGE_USD = 0.01          # the actor refuses a smaller charge cap
MAX_PHRASES_PER_QUERY = 6      # LinkedIn search allows 5 OR operators
MAX_QUERY_CHARS = 500
MAX_LOOK_BACK = timedelta(hours=24)
POSTED_LIMITS = ("1h", "24h", "week", "month")

_ID = re.compile(r"^\d{10,25}$")
_PHRASE_BAD = re.compile(r'["()]')


def _clean_phrase(value: Any) -> str:
    text = _PHRASE_BAD.sub(" ", str(value or ""))
    return " ".join(text.split())[:120]


def _phrases(values: Any) -> list[str]:
    out: list[str] = []
    for v in values or []:
        p = _clean_phrase(v)
        if p and p.lower() not in {o.lower() for o in out}:
            out.append(p)
    return out


def _account(value: Any, default: int) -> int:
    account = int(value if value is not None else default)
    if account not in ACCOUNTS:
        raise ValueError("linkedin_posts.yaml: account must be 1, 2 or 3")
    return account


def load_config(path: Path | None = None) -> dict[str, Any]:
    raw = yaml.safe_load((path or CONFIG).read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("linkedin_posts.yaml is not a mapping")
    test = raw.get("test") if isinstance(raw.get("test"), dict) else {}
    posted_limit = str(test.get("posted_limit") or "24h")
    if posted_limit not in POSTED_LIMITS:
        raise ValueError("linkedin_posts.yaml: test.posted_limit must be one of " + ", ".join(POSTED_LIMITS))
    config = {
        "account": _account(raw.get("account"), 1),
        "watcher": str(raw.get("watcher") or "linkedin_posts"),
        "monthly_cap_usd": float(raw.get("monthly_cap_usd", 4.5)),
        "daily_cap_usd": float(raw.get("daily_cap_usd", 0.15)),
        "actor": str(raw.get("actor") or "").strip(),
        "max_charge_usd": float(raw.get("max_charge_usd", 0.03)),
        "memory_mb": int(raw.get("memory_mb", 1024)),
        "run_timeout_seconds": int(raw.get("run_timeout_seconds", 90)),
        "max_posts": max(1, min(50, int(raw.get("max_posts", 10)))),
        "lag_minutes": max(0, min(120, int(raw.get("lag_minutes", 10)))),
        "phrases": _phrases(raw.get("phrases")),
        "place": str(raw.get("place") or "LinkedIn"),
        "route_default": str(raw.get("route_default") or "reply_on_post"),
        "test": {
            "account": _account(test.get("account"), 3),
            "max_posts": max(1, min(50, int(test.get("max_posts", 12)))),
            "posted_limit": posted_limit,
            "candidates": _phrases(test.get("candidates")),
        },
    }
    if not config["actor"]:
        raise ValueError("linkedin_posts.yaml needs an actor")
    if config["max_charge_usd"] < MIN_CHARGE_USD:
        raise ValueError("linkedin_posts.yaml: max_charge_usd is below the actor's smallest cap")
    return config


def build_queries(phrases: list[str]) -> list[str]:
    """The phrases, quoted and joined with OR, in as few searches as LinkedIn allows."""
    queries: list[str] = []
    current: list[str] = []
    for phrase in phrases:
        quoted = f'"{phrase}"'
        candidate = current + [quoted]
        if current and (len(candidate) > MAX_PHRASES_PER_QUERY
                        or len(" OR ".join(candidate)) > MAX_QUERY_CHARS):
            queries.append(" OR ".join(current))
            candidate = [quoted]
        current = candidate
    if current:
        queries.append(" OR ".join(current))
    return queries


def iso_utc(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def run_input(queries: list[str], max_posts: int, *, posted_limit_date: datetime | None = None,
              posted_limit: str | None = None) -> dict[str, Any]:
    """Posts only: no profiles beyond the short default, no reactions, no comments."""
    data: dict[str, Any] = {
        "searchQueries": list(queries),
        "maxPosts": max_posts,
        "sortBy": "date",
        "profileScraperMode": "short",
        "scrapeReactions": False,
        "scrapeComments": False,
    }
    if posted_limit_date is not None:
        data["postedLimitDate"] = iso_utc(posted_limit_date)
    elif posted_limit:
        data["postedLimit"] = posted_limit
    return data


def post_time(item: dict[str, Any], post_id: str) -> datetime | None:
    posted = item.get("postedAt")
    if isinstance(posted, dict):
        stamp = posted.get("timestamp")
        if isinstance(stamp, (int, float)) and not isinstance(stamp, bool) and stamp > 0:
            try:
                return datetime.fromtimestamp(stamp / 1000, tz=timezone.utc).replace(microsecond=0)
            except (OverflowError, OSError, ValueError):
                pass
        when = parse_time(posted.get("date"))
        if when is not None:
            return when
    try:   # LinkedIn activity ids carry the time: the top 41 bits are milliseconds since 1970
        return datetime.fromtimestamp((int(post_id) >> 22) / 1000, tz=timezone.utc).replace(microsecond=0)
    except (OverflowError, OSError, ValueError):
        return None


def parse_items(items: list[dict[str, Any]], source: str, config: dict[str, Any],
                cutoff: datetime | None = None) -> list[RawJob]:
    """RawJobs for project leads. The author, share link, reactions and comments are never read."""
    jobs: list[RawJob] = []
    seen: set[str] = set()
    for item in items:
        if not isinstance(item, dict) or item.get("type") != "post":
            continue
        post_id = item.get("id")
        text = item.get("content")
        if isinstance(post_id, int) and not isinstance(post_id, bool):
            post_id = str(post_id)
        if not isinstance(post_id, str) or not _ID.match(post_id) or post_id in seen:
            continue
        if not isinstance(text, str) or not html.unescape(text).strip():
            continue
        posted_at = post_time(item, post_id)
        if cutoff is not None and posted_at is not None and posted_at < cutoff:
            continue
        seen.add(post_id)
        extra: dict[str, Any] = {"place": config["place"], "route_default": config["route_default"]}
        engagement = item.get("engagement")
        replies = engagement.get("comments") if isinstance(engagement, dict) else None
        if isinstance(replies, int) and not isinstance(replies, bool) and replies >= 0:
            extra["replies"] = replies
        jobs.append(RawJob(
            source=source,
            source_id=post_id,
            url=POST_URL.format(post_id),
            title="",
            company=None,
            location=None,
            description=html.unescape(text).strip(),
            posted_at=posted_at,
            free_text=True,
            extra=extra,
        ))
    return jobs


def spent_today(store: Any, day: date, key: str) -> float:
    if store is None:
        return 0.0
    prefix = key.split(":", 1)[0] + ":"
    rows = store.usage([day], prefix)
    return sum(float(v) for (_day, k), v in rows.items() if k == key)


def run_charge(config: dict[str, Any], today_spent: float) -> float:
    """This run's charge cap: the per-run cap, or what the daily cap has left if that is less."""
    return round(min(config["max_charge_usd"], config["daily_cap_usd"] - today_spent), 4)


class LinkedInPosts(Source):
    id = "linkedin_posts"
    kind = "leads"
    default_interval_minutes = 30     # an empty search costs $0.001: fewer, fuller runs
    gives_post_time = True
    free_text = True
    default_enabled = False            # paid: switched on after the phrase test and the owner's approval
    timeout_seconds = 150.0

    def fetch(self, ctx: FetchContext) -> list[RawJob]:
        config = load_config()
        queries = build_queries(config["phrases"])
        if not queries:
            log.info("%s: no phrases set, run not started", self.id)
            return []
        key = ACCOUNTS[config["account"]][1] + config["watcher"]
        charge = run_charge(config, spent_today(ctx.state.get("store"), ctx.now.date(), key))
        if charge < MIN_CHARGE_USD:
            log.info("%s: daily Apify cap reached, run not started", self.id)
            return []
        since = max(ctx.since, ctx.now - MAX_LOOK_BACK) - timedelta(minutes=config["lag_minutes"])
        per_query = max(1, config["max_posts"] // len(queries))
        apify = Apify(ctx, config["watcher"], account=config["account"],
                      watcher_cap_usd=config["monthly_cap_usd"])
        try:
            result = apify.run(
                config["actor"], run_input(queries, per_query, posted_limit_date=since),
                max_charge_usd=charge, timeout_seconds=config["run_timeout_seconds"],
                memory_mb=config["memory_mb"], max_items=per_query * len(queries))
        except BudgetReached:
            log.info("%s: monthly Apify cap reached, run not started", self.id)
            return []
        jobs = parse_items(result.items, self.id, config, cutoff=since)
        log.info("linkedin_posts: queries=%d items=%d posts=%d", len(queries), len(result.items), len(jobs))
        return jobs


SOURCES = [LinkedInPosts]
