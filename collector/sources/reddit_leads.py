"""Reddit as a source of project leads (SCOPE.md sections 3 to 5), through Apify's free readers.

Read only: the readers run on Apify's servers and use no Reddit account. Nothing is posted.
Three sources share one watcher with a hard monthly cap (config/reddit_leads.yaml):
- reddit_hiring: the busiest hiring subreddits, newest posts, every 30 minutes;
- reddit_hiring_slow: the quieter hiring subreddits, every 3 hours;
- reddit_phrases: Reddit-wide search for six client phrases, newest posts of the last day,
  every 2 hours.
They run on the second Apify account (SCOPE.md section 3) and start switched off, like every
paid source: the owner switches them on after approving the cost.

Feeds use red_crawler/reddit-content-fetcher (endpoint subreddit_posts, sort new). Several
subreddits go in one run as "a+b+c" when combine_subreddits is on. Search uses
red_crawler/reddit-search (search_type posts, sort new, a time filter). Both readers are free:
only Apify's compute is billed.

Rows look like Reddit's own post data: id or name ("t3_..."), title, selftext, created_utc,
permalink, subreddit, link_flair_text, num_comments, stickied, over_18. Pinned, removed, adult
and "for hire" posts are skipped here; the lead rules and the AI lead check do the rest. The
author is never read. Links are made canonical (https://www.reddit.com/r/<sub>/comments/<id>/)
so the same post from a feed and a search is recognised as one.

Logs carry counts and source names only.
"""

from __future__ import annotations

import html
import logging
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, ClassVar

import yaml

from collector.apify import MAX_CONCURRENT_RUNS, Apify, BudgetReached
from collector.log import describe_error
from collector.sources.base import FetchContext, RawJob, Source
from collector.text import parse_time

log = logging.getLogger("collector.reddit_leads")

CONFIG = Path(__file__).resolve().parents[2] / "config" / "reddit_leads.yaml"
REDDIT = "https://www.reddit.com"

_SUBREDDIT = re.compile(r"^[A-Za-z0-9_]{2,21}$")
_POST_ID = re.compile(r"^[a-z0-9]{3,12}$")
_FOR_HIRE = re.compile(r"for[\s-]*hire|offering|available", re.IGNORECASE)
_REMOVED = {"[removed]", "[deleted]"}


# ---- config ---------------------------------------------------------------------------------


def _subs(raw: Any) -> list[str]:
    names = [re.sub(r"^/?r/", "", str(s).strip()) for s in (raw or [])]
    return list(dict.fromkeys(n for n in names if _SUBREDDIT.match(n)))


def load_config(path: Path | None = None) -> dict[str, Any]:
    raw = yaml.safe_load((path or CONFIG).read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("reddit_leads.yaml is not a mapping")
    fast, slow, phrases = raw.get("fast") or {}, raw.get("slow") or {}, raw.get("phrases") or {}
    config = {
        "account": int(raw.get("account", 2)),
        "watcher": str(raw.get("watcher") or "reddit_leads"),
        "monthly_cap_usd": float(raw.get("monthly_cap_usd", 4.0)),
        "feed_actor": str(raw.get("feed_actor") or "").strip(),
        "search_actor": str(raw.get("search_actor") or "").strip(),
        "max_charge_usd": float(raw.get("max_charge_usd", 0.02)),
        "memory_mb": int(raw.get("memory_mb", 512)),
        "run_timeout_seconds": int(raw.get("run_timeout_seconds", 90)),
        "combine_subreddits": bool(raw.get("combine_subreddits", True)),
        "fast": {"limit": max(1, min(500, int(fast.get("limit", 60)))), "subreddits": _subs(fast.get("subreddits"))},
        "slow": {"limit": max(1, min(500, int(slow.get("limit", 80)))), "subreddits": _subs(slow.get("subreddits"))},
        "phrases": {
            "limit": max(1, min(250, int(phrases.get("limit", 100)))),
            "time_filter": phrases.get("time_filter") if phrases.get("time_filter") in ("hour", "day", "week") else "day",
            "queries": [str(q).strip() for q in (phrases.get("queries") or []) if str(q).strip()],
        },
        "places": {str(k).lower(): dict(v or {}) for k, v in (raw.get("places") or {}).items()},
    }
    if not config["feed_actor"] or not config["search_actor"]:
        raise ValueError("reddit_leads.yaml needs feed_actor and search_actor")
    return config


def feed_inputs(config: dict[str, Any], group: str) -> list[dict[str, Any]]:
    """The reader inputs for one feed group: one run for all its subreddits, or one each."""
    spec = config[group]
    subs = spec["subreddits"]
    if not subs:
        return []
    names = ["+".join(subs)] if config["combine_subreddits"] else subs
    return [{"endpoint": "subreddit_posts", "subreddit": n, "sort": "new", "limit": spec["limit"]} for n in names]


def search_inputs(config: dict[str, Any]) -> list[dict[str, Any]]:
    spec = config["phrases"]
    return [{"search_type": "posts", "search_query": q, "search_sort": "new",
             "search_time_filter": spec["time_filter"], "search_limit": spec["limit"]} for q in spec["queries"]]


# ---- rows to RawJobs ------------------------------------------------------------------------


def _text(value: Any) -> str:
    if isinstance(value, bool):
        return ""
    if isinstance(value, (str, int)):
        return str(value).strip()
    return ""


def _flag(value: Any) -> bool:
    return value is True or (isinstance(value, str) and value.strip().lower() == "true")


def _count(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    try:
        n = int(value)
    except (TypeError, ValueError):
        return None
    return n if n >= 0 else None


def _created(value: Any) -> Any:
    if isinstance(value, bool):
        return None
    if isinstance(value, str):
        try:
            return float(value)
        except ValueError:
            return value
    return value


def parse_rows(rows: list[dict[str, Any]], source: str, places: dict[str, dict[str, Any]]) -> list[RawJob]:
    """RawJobs for project leads. Skips pinned, removed, adult and "for hire" posts, and rows
    without an id, a title or a subreddit."""
    jobs: list[RawJob] = []
    for row in rows:
        if not isinstance(row, dict) or _flag(row.get("stickied")) or _flag(row.get("over_18")):
            continue
        post_id = _text(row.get("id")) or _text(row.get("name"))
        post_id = post_id[3:] if post_id.startswith("t3_") else post_id
        title = " ".join(html.unescape(_text(row.get("title"))).split())
        sub = _text(row.get("subreddit")).removeprefix("r/")
        if not _POST_ID.match(post_id) or not title or not _SUBREDDIT.match(sub):
            continue
        flair = row.get("link_flair_text")
        if isinstance(flair, str) and _FOR_HIRE.search(flair):
            continue
        body = html.unescape(_text(row.get("selftext")))
        if body in _REMOVED or _text(row.get("removed_by_category")):
            continue
        extra: dict[str, Any] = {"place": f"r/{sub}"}
        replies = _count(row.get("num_comments"))
        if replies is not None:
            extra["replies"] = replies
        rule = places.get(sub.lower(), {})
        for key in ("route_default", "route_forced", "require_any"):
            if rule.get(key):
                extra[key] = rule[key]
        jobs.append(RawJob(
            source=source,
            source_id=post_id,
            url=f"{REDDIT}/r/{sub}/comments/{post_id}/",
            title=title,
            company=None,
            location=None,
            description=body,
            posted_at=parse_time(_created(row.get("created_utc"))),
            extra=extra,
        ))
    return jobs


# ---- the sources ----------------------------------------------------------------------------


def _run_one(apify: Apify, actor: str, run_input: dict[str, Any], config: dict[str, Any],
             max_items: int) -> tuple[list[dict[str, Any]], Exception | None]:
    try:
        result = apify.run(actor, run_input, max_charge_usd=config["max_charge_usd"],
                           timeout_seconds=config["run_timeout_seconds"], memory_mb=config["memory_mb"],
                           max_items=max_items)
        return result.items, None
    except Exception as exc:
        return [], exc


class _RedditLeads(Source):
    kind = "leads"
    gives_post_time = True
    default_enabled = False      # paid (free credit): switched on after the owner approves the cost
    timeout_seconds = 200.0
    group: ClassVar[str]

    def _inputs(self, config: dict[str, Any]) -> tuple[str, list[dict[str, Any]], int]:
        if self.group == "phrases":
            return config["search_actor"], search_inputs(config), config["phrases"]["limit"]
        return config["feed_actor"], feed_inputs(config, self.group), config[self.group]["limit"]

    def fetch(self, ctx: FetchContext) -> list[RawJob]:
        """One reader run per input, a few at a time. A run that fails is logged and skipped; when
        every run failed, the first error is raised so the source shows as failed. When the
        watcher's monthly cap is reached, the posts already read are returned without error."""
        config = load_config()
        actor, inputs, limit = self._inputs(config)
        if not inputs:
            return []
        apify = Apify(ctx, config["watcher"], account=config["account"],
                      watcher_cap_usd=config["monthly_cap_usd"])
        with ThreadPoolExecutor(max_workers=min(len(inputs), MAX_CONCURRENT_RUNS)) as pool:
            outcomes = list(pool.map(lambda i: _run_one(apify, actor, i, config, limit), inputs))
        found: dict[str, RawJob] = {}
        rows = ok = failed = over_cap = 0
        first_error: Exception | None = None
        for items, error in outcomes:
            if error is None:
                ok += 1
                rows += len(items)
                for job in parse_rows(items, self.id, config["places"]):
                    found.setdefault(job.source_id, job)
            elif isinstance(error, BudgetReached):
                over_cap += 1
            else:
                failed += 1
                first_error = first_error or error
                log.warning("%s: a reader run failed: %s", self.id, describe_error(error))
        if over_cap:
            log.info("%s: monthly Apify cap reached, %d of %d runs not started", self.id, over_cap, len(inputs))
        log.info("%s: runs=%d ok=%d failed=%d rows=%d posts=%d", self.id, len(inputs), ok, failed, rows, len(found))
        if failed and not ok and not over_cap and first_error is not None:
            raise first_error
        return list(found.values())


class RedditHiring(_RedditLeads):
    id = "reddit_hiring"
    default_interval_minutes = 30
    group = "fast"


class RedditHiringSlow(_RedditLeads):
    id = "reddit_hiring_slow"
    default_interval_minutes = 180
    group = "slow"


class RedditPhrases(_RedditLeads):
    id = "reddit_phrases"
    default_interval_minutes = 120
    group = "phrases"


SOURCES = [RedditHiring, RedditHiringSlow, RedditPhrases]
