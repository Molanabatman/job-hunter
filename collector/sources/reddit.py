"""Reddit hiring posts, through an Apify actor. A paid source, under the monthly Apify budget cap.

The actor is red_crawler/reddit-content-fetcher (free to use: only Apify's compute is billed).
One actor run per subreddit in config/reddit.yaml, a few at a time (collector/apify.py caps the
runs under way and does the budget check, the run and the cost record). A subreddit that fails
does not lose the others; the source fails only when every subreddit failed. When the month's
budget is used up, the posts already fetched are returned and the rest are skipped, without error.

NOT CONFIRMED BY A REAL RUN: the row fields below come from the actor's README. Parsing is
defensive: it accepts the alternatives and skips a row it cannot use.
  id / name        the post id ("abc123"), or name "t3_abc123"
  title, selftext  the title and the body (Reddit escapes & < > in them)
  created_utc      unix seconds (a float)
  permalink        a full URL or a "/r/..." path; made into https://www.reddit.com/...
  stickied         true for a pinned post (the subreddit's rules): skipped
  link_flair_text  the post's tag, when it has one
Check this against the first real run (the owner starts it) and fix the names here if they differ.

Only hiring posts are kept (SPEC.md section 3): the title has a hiring tag ("[Hiring]", "(HIRING)",
or starts with "Hiring"), or the flair says hiring but not "for hire". "[For Hire]" posts (people
offering their work) are dropped, and so are posts a moderator or the author removed.

Posts are free text: no title, no company. The pipeline's free-text rule needs a role word and a
hiring phrase in the body, so the title goes at the top of the description. This module logs
counts and subreddit names only. Paid sources start switched off (default_enabled = False).
"""

from __future__ import annotations

import html
import logging
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import yaml

from collector.apify import MAX_CONCURRENT_RUNS, Apify, BudgetReached
from collector.log import describe_error
from collector.sources.base import FetchContext, RawJob, Source
from collector.text import parse_time

log = logging.getLogger("collector.reddit")

CONFIG = Path(__file__).resolve().parents[2] / "config" / "reddit.yaml"
REDDIT = "https://www.reddit.com"

_HIRING_TAG = re.compile(r"[\[\(\{]\s*hiring\b|^\W*hiring\b", re.IGNORECASE)
_FOR_HIRE_TAG = re.compile(r"[\[\(\{]\s*for[\s-]+hire\b", re.IGNORECASE)
_SUBREDDIT = re.compile(r"^[A-Za-z0-9_]{2,21}$")
_REMOVED = {"[removed]", "[deleted]"}


# ---- config ---------------------------------------------------------------------------------


def load_config(path: Path | None = None) -> dict[str, Any]:
    config = yaml.safe_load((path or CONFIG).read_text(encoding="utf-8"))
    if not isinstance(config, dict):
        raise ValueError("reddit.yaml is not a mapping")
    actor = str(config.get("actor") or "").strip()
    names = [re.sub(r"^/?r/", "", str(s).strip()) for s in (config.get("subreddits") or [])]
    subreddits = list(dict.fromkeys(n for n in names if _SUBREDDIT.match(n)))  # in order, no repeats
    if not actor:
        raise ValueError("reddit.yaml has no actor")
    if not subreddits:
        raise ValueError("reddit.yaml has no subreddits")
    return {
        "actor": actor,
        "subreddits": subreddits,
        "limit": max(1, int(config.get("limit", 25))),
        "max_charge_usd": float(config.get("max_charge_usd", 0.01)),
        "memory_mb": int(config.get("memory_mb", 512)),
        "run_timeout_seconds": int(config.get("run_timeout_seconds", 90)),
    }


def actor_input(config: dict[str, Any], subreddit: str) -> dict[str, Any]:
    return {"endpoint": "subreddit_posts", "subreddit": subreddit, "sort": "new", "limit": config["limit"]}


# ---- rows to RawJobs ------------------------------------------------------------------------


def _text(value: Any) -> str:
    """A stripped string for a string or a number; "" for anything else."""
    if isinstance(value, bool):
        return ""
    if isinstance(value, (str, int)):
        return str(value).strip()
    return ""


def _flag(value: Any) -> bool:
    return value is True or (isinstance(value, str) and value.strip().lower() == "true")


def is_hiring_post(title: str, flair: str | None) -> bool:
    """A hiring post: a hiring tag in the title, or a flair that says hiring. Never a "for hire" post."""
    flair = (flair or "").lower()
    if _FOR_HIRE_TAG.search(title) or "for hire" in flair:
        return False
    return bool(_HIRING_TAG.search(title)) or "hiring" in flair


def _post_id(row: dict[str, Any]) -> str:
    post_id = _text(row.get("id")) or _text(row.get("name"))
    return post_id[3:] if post_id.startswith("t3_") else post_id


def _permalink(row: dict[str, Any], post_id: str, subreddit: str | None) -> str:
    link = _text(row.get("permalink"))
    if link.lower().startswith(("https://", "http://")):
        return link
    if link.startswith("/"):
        return REDDIT + link
    if subreddit:
        return f"{REDDIT}/r/{subreddit}/comments/{post_id}/"
    return f"{REDDIT}/comments/{post_id}/"


def _created(value: Any) -> Any:
    """created_utc as a number when it is one (a float, or text like "1765700000.0")."""
    if isinstance(value, bool):
        return None
    if isinstance(value, str):
        try:
            return float(value)
        except ValueError:
            return value  # maybe an ISO date: parse_time decides
    return value


def parse_posts(rows: list[dict[str, Any]], subreddit: str | None = None) -> list[RawJob]:
    """RawJobs from the actor's rows for one subreddit (or from any, when subreddit is None).
    Only hiring posts are kept. Pinned and removed posts, and rows without an id or a title, are skipped."""
    jobs: list[RawJob] = []
    for row in rows:
        if not isinstance(row, dict) or _flag(row.get("stickied")):
            continue
        post_id = _post_id(row)
        title = html.unescape(_text(row.get("title")))
        flair = row.get("link_flair_text")
        if not post_id or not title or not is_hiring_post(title, flair if isinstance(flair, str) else None):
            continue
        body = html.unescape(_text(row.get("selftext")))
        if body in _REMOVED:
            continue
        board = _text(row.get("subreddit")).removeprefix("r/") or subreddit
        jobs.append(
            RawJob(
                source="reddit",
                source_id=post_id,
                url=_permalink(row, post_id, board),
                title=None,
                company=None,
                location=None,
                description=f"{title}\n\n{body}" if body else title,
                posted_at=parse_time(_created(row.get("created_utc"))),
                free_text=True,
                extra={"subreddit": board} if board else {},
            )
        )
    return jobs


# ---- the source -----------------------------------------------------------------------------


def _run_one(apify: Apify, config: dict[str, Any], subreddit: str) -> tuple[list[dict[str, Any]], Exception | None]:
    """One actor run: (rows, None), or ([], the error). Never raises, so one subreddit cannot stop the others."""
    try:
        result = apify.run(
            config["actor"],
            actor_input(config, subreddit),
            max_charge_usd=config["max_charge_usd"],
            timeout_seconds=config["run_timeout_seconds"],
            memory_mb=config["memory_mb"],
            max_items=config["limit"],
        )
        return result.items, None
    except Exception as exc:
        return [], exc


class Reddit(Source):
    id = "reddit"
    default_interval_minutes = 360
    default_enabled = False  # paid: switched on by the owner after the first test run
    gives_post_time = True
    timeout_seconds = 240.0
    free_text = True

    def fetch(self, ctx: FetchContext) -> list[RawJob]:
        """One actor run per subreddit, a few at a time. A subreddit that fails is logged and skipped;
        if every subreddit failed, the first error is raised, so the run records the source as failed.
        A missing APIFY_TOKEN (MissingSetting) propagates. When the budget is used up the posts
        already fetched are returned, without error."""
        config = load_config()
        subreddits = config["subreddits"]
        apify = Apify(ctx, self.id)
        with ThreadPoolExecutor(max_workers=min(len(subreddits), MAX_CONCURRENT_RUNS)) as pool:
            futures = [pool.submit(_run_one, apify, config, name) for name in subreddits]
            outcomes = [future.result() for future in futures]  # in the order of the config

        found: dict[str, RawJob] = {}
        rows = ok = failed = over_budget = 0
        first_error: Exception | None = None
        for name, (items, error) in zip(subreddits, outcomes):
            if error is None:
                ok += 1
                rows += len(items)
                for job in parse_posts(items, name):
                    found.setdefault(job.source_id, job)
            elif isinstance(error, BudgetReached):
                over_budget += 1
            else:
                failed += 1
                first_error = first_error or error
                log.warning("reddit: subreddit %s failed: %s", name, describe_error(error))
        if over_budget:
            log.info("reddit: monthly Apify budget reached, %d of %d subreddits not run", over_budget, len(subreddits))
        log.info("reddit: subreddits=%d ok=%d failed=%d rows=%d hiring_posts=%d",
                 len(subreddits), ok, failed, rows, len(found))
        if failed and not ok and not over_budget and first_error is not None:
            raise first_error
        return list(found.values())


SOURCES = [Reddit]
