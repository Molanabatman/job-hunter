"""X (Twitter), through an Apify actor. A paid source, under the monthly Apify budget cap.

One actor run per collector run (collector/apify.py does the budget check, the run and the cost
record). The actor is xquik/x-tweet-scraper. It gets every search string in config/x.yaml as
searchTerms, asks for the latest tweets newer than ctx.since, and returns at most max_items tweets.

NOT CONFIRMED BY A REAL RUN: the item fields below come from the actor's README. Parsing is
defensive: it accepts the alternative names listed there and skips an item it cannot use.
  id              the tweet id, a string
  text            the full text (also fullText)
  url             a link to the tweet (also tweetUrl, twitterUrl); built from the id when missing
  createdAt       "Tue Jun 02 20:12:29 +0000 2009", or ISO 8601 (collector.text.parse_time reads both)
  authorUsername  the author's handle (also author.username, author.userName)
  isRetweet       true for a retweet: skipped
Check this against the first real run (the owner starts it) and fix the names here if they differ.

Tweets are free text: no title, no company. The pipeline's free-text rule needs a role word and a
hiring phrase in the body. The author's handle is kept in `extra` only; it is never logged.
This module logs counts only. Paid sources start switched off (default_enabled = False).
"""

from __future__ import annotations

import html
import logging
import re
from pathlib import Path
from typing import Any

import yaml

from collector.apify import Apify, BudgetReached
from collector.sources.base import FetchContext, RawJob, Source
from collector.text import parse_time

log = logging.getLogger("collector.x")

CONFIG = Path(__file__).resolve().parents[2] / "config" / "x.yaml"

_HANDLE = re.compile(r"^[A-Za-z0-9_]{1,15}$")
_RETWEET_PREFIX = re.compile(r"^\s*RT @")


# ---- config ---------------------------------------------------------------------------------


def load_config(path: Path | None = None) -> dict[str, Any]:
    config = yaml.safe_load((path or CONFIG).read_text(encoding="utf-8"))
    if not isinstance(config, dict):
        raise ValueError("x.yaml is not a mapping")
    actor = str(config.get("actor") or "").strip()
    queries = [str(q).strip() for q in (config.get("queries") or []) if str(q).strip()]
    if not actor:
        raise ValueError("x.yaml has no actor")
    if not queries:
        raise ValueError("x.yaml has no queries")
    return {
        "actor": actor,
        "queries": queries,
        "max_items": max(1, int(config.get("max_items", 50))),
        "max_charge_usd": float(config.get("max_charge_usd", 0.03)),
        "memory_mb": int(config.get("memory_mb", 256)),
        "run_timeout_seconds": int(config.get("run_timeout_seconds", 150)),
    }


def actor_input(config: dict[str, Any], ctx: FetchContext) -> dict[str, Any]:
    """The actor's input: every query in one run, newest tweets since the window start."""
    return {
        "searchTerms": list(config["queries"]),
        "queryType": "Latest",
        "maxItems": config["max_items"],
        # The actor's schema types since_time as a string (unix seconds): a number is refused
        # with HTTP 400 before the run starts (seen on the first live run, 14 Dec 2026).
        "since_time": str(int(ctx.since.timestamp())),
        "outputPreset": "flat",
    }


# ---- items to RawJobs -----------------------------------------------------------------------


def _text(value: Any) -> str:
    """A stripped string for a string or a number; "" for anything else."""
    if isinstance(value, bool):
        return ""
    if isinstance(value, (str, int)):
        return str(value).strip()
    return ""


def _pick(item: dict[str, Any], *keys: str) -> str:
    for key in keys:
        value = _text(item.get(key))
        if value:
            return value
    return ""


def _flag(value: Any) -> bool:
    return value is True or (isinstance(value, str) and value.strip().lower() == "true")


def _author(item: dict[str, Any]) -> str | None:
    """The author's handle, without "@", or None when it is missing or not a handle."""
    name = _pick(item, "authorUsername", "authorUserName")
    if not name:
        author = item.get("author")
        if isinstance(author, dict):
            name = _pick(author, "username", "userName", "screen_name")
        else:
            name = _text(author)
    name = name.lstrip("@")
    return name if _HANDLE.match(name) else None


def _tweet_url(item: dict[str, Any], tweet_id: str, author: str | None) -> str:
    url = _pick(item, "url", "tweetUrl", "twitterUrl")
    if url.lower().startswith(("https://", "http://")):
        return url
    return f"https://x.com/{author or 'i/web'}/status/{tweet_id}"


def parse_tweets(items: list[dict[str, Any]]) -> list[RawJob]:
    """RawJobs from the actor's items. Retweets and items without an id or text are skipped.
    A tweet that two searches both found comes back once."""
    found: dict[str, RawJob] = {}
    for item in items:
        if not isinstance(item, dict) or _flag(item.get("isRetweet")):
            continue
        tweet_id = _text(item.get("id"))
        text = html.unescape(_pick(item, "text", "fullText"))  # the API escapes & < >
        if not tweet_id or not text or _RETWEET_PREFIX.match(text) or tweet_id in found:
            continue
        author = _author(item)
        found[tweet_id] = RawJob(
            source="x",
            source_id=tweet_id,
            url=_tweet_url(item, tweet_id, author),
            title=None,
            company=None,
            location=None,
            description=text,
            posted_at=parse_time(item.get("createdAt")),
            free_text=True,
            extra={"author": author} if author else {},
        )
    return list(found.values())


# ---- the source -----------------------------------------------------------------------------


class X(Source):
    id = "x"
    default_interval_minutes = 360
    default_enabled = False  # paid: switched on by the owner after the first test run
    gives_post_time = True
    timeout_seconds = 200.0
    free_text = True

    def fetch(self, ctx: FetchContext) -> list[RawJob]:
        """One Apify run for all the searches. Returns [] when the month's budget is used up.
        A missing APIFY_TOKEN (MissingSetting), a failed run (RunFailed) and a timeout propagate:
        the run records the source as failed."""
        config = load_config()
        apify = Apify(ctx, self.id)
        try:
            result = apify.run(
                config["actor"],
                actor_input(config, ctx),
                max_charge_usd=config["max_charge_usd"],
                timeout_seconds=config["run_timeout_seconds"],
                memory_mb=config["memory_mb"],
                max_items=config["max_items"],
            )
        except BudgetReached:
            log.info("x: monthly Apify budget reached, no run")
            return []
        jobs = parse_tweets(result.items)
        log.info("x: queries=%d items=%d tweets=%d", len(config["queries"]), len(result.items), len(jobs))
        return jobs


SOURCES = [X]
