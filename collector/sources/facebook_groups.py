"""Facebook groups as a source of project leads (SCOPE.md sections 3 to 5), through Apify.

Read only: the reader (monkey.d.scraping/facebook-groups-scraper) runs on Apify's servers, reads
three public groups (config/facebook_groups.yaml) and never uses the owner's Facebook account.
Nothing is posted. Only the post id, link, text, time, group and comment count are read: author
names and ids, comments, shared-post authors and images are never read or kept, and sale
listings are skipped. Posts have no title, so the lead pipeline makes one from the text.

Costs (Free-plan prices, 20 Dec 2026): $0.00069 a post, $0.0005 a group read, $0.0005 a post
checked and skipped. About $0.03 a run, 4 runs a day, about $3 a month, under a $3 hard cap on
Apify account 3 (watcher "facebook_groups"). It starts switched off, like every paid source:
the owner switches it on after approving the cost.

Logs carry counts only.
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

log = logging.getLogger("collector.facebook_groups")

CONFIG = Path(__file__).resolve().parents[2] / "config" / "facebook_groups.yaml"
GROUP_PREFIX = "https://www.facebook.com/groups/"

_GROUP_URL = re.compile(r"^https://www\.facebook\.com/groups/[A-Za-z0-9._-]+/?$")
_GROUP_KEY = re.compile(r"^https://www\.facebook\.com/groups/([A-Za-z0-9._-]+)")
_ID_BAD = re.compile(r"[^A-Za-z0-9_:-]")


def load_config(path: Path | None = None) -> dict[str, Any]:
    raw = yaml.safe_load((path or CONFIG).read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("facebook_groups.yaml is not a mapping")
    account = int(raw.get("account", 3))
    if account not in (1, 2, 3):
        raise ValueError("facebook_groups.yaml: account must be 1, 2 or 3")
    groups = []
    for g in raw.get("groups") or []:
        url = str((g or {}).get("url") or "").strip() if isinstance(g, dict) else ""
        if _GROUP_URL.match(url):
            place = str(g.get("place") or "").strip() or "Facebook group"
            groups.append({"url": url, "place": place})
    config = {
        "account": account,
        "watcher": str(raw.get("watcher") or "facebook_groups"),
        "monthly_cap_usd": float(raw.get("monthly_cap_usd", 3.0)),
        "actor": str(raw.get("actor") or "").strip(),
        "max_charge_usd": float(raw.get("max_charge_usd", 0.06)),
        "memory_mb": int(raw.get("memory_mb", 512)),
        "run_timeout_seconds": int(raw.get("run_timeout_seconds", 150)),
        "max_posts_per_group": max(1, min(100, int(raw.get("max_posts_per_group", 30)))),
        "only_new_posts": bool(raw.get("only_new_posts", True)),
        "newer_than": str(raw.get("newer_than") or "1 day"),
        "route_default": str(raw.get("route_default") or "reply_on_post"),
        "groups": groups,
    }
    if not config["actor"]:
        raise ValueError("facebook_groups.yaml needs an actor")
    if not groups:
        raise ValueError("facebook_groups.yaml needs at least one valid group url")
    return config


def run_input(config: dict[str, Any]) -> dict[str, Any]:
    return {
        "startUrls": [{"url": g["url"]} for g in config["groups"]],
        "maxPostsPerGroup": config["max_posts_per_group"],
        "sortBy": "newest",
        "onlyNewPosts": config["only_new_posts"],
        "onlyPostsNewerThan": config["newer_than"],
    }


def _group_key(url: Any) -> str | None:
    m = _GROUP_KEY.match(url) if isinstance(url, str) else None
    return m.group(1).lower() if m else None


def _place(row: dict[str, Any], config: dict[str, Any]) -> str:
    places = {}
    for g in config["groups"]:
        key = _group_key(g["url"])
        if key:
            places[key] = g["place"]
    for field in ("groupUrl", "postUrl"):
        key = _group_key(row.get(field))
        if key in places:
            return places[key]
    gid = row.get("groupId")
    if isinstance(gid, (str, int)) and not isinstance(gid, bool) and str(gid).lower() in places:
        return places[str(gid).lower()]
    return "Facebook group"


def parse_rows(rows: list[dict[str, Any]], source: str, config: dict[str, Any]) -> list[RawJob]:
    """RawJobs for project leads. No author, commenter or image data is ever read."""
    jobs: list[RawJob] = []
    for row in rows:
        if not isinstance(row, dict) or row.get("listing"):
            continue
        post_id = row.get("postId")
        text = row.get("text")
        post_url = row.get("postUrl")
        if isinstance(post_id, bool) or not isinstance(post_id, (str, int)):
            continue
        if not isinstance(text, str) or not isinstance(post_url, str):
            continue
        source_id = _ID_BAD.sub("", str(post_id))[:80]
        body = html.unescape(text).strip()
        if not source_id or not body or not post_url.startswith(GROUP_PREFIX):
            continue
        extra: dict[str, Any] = {"place": _place(row, config), "route_default": config["route_default"]}
        replies = row.get("commentCount")
        if isinstance(replies, int) and not isinstance(replies, bool) and replies >= 0:
            extra["replies"] = replies
        jobs.append(RawJob(
            source=source,
            source_id=source_id,
            url=post_url.split("?", 1)[0].split("#", 1)[0],
            title="",
            company=None,
            location=None,
            description=body,
            posted_at=parse_time(row.get("date")),
            free_text=True,
            extra=extra,
        ))
    return jobs


class FacebookGroups(Source):
    id = "facebook_groups"
    kind = "leads"
    default_interval_minutes = 360     # 4 times a day
    gives_post_time = True
    free_text = True
    default_enabled = False            # paid: switched on after the owner approves the cost
    timeout_seconds = 200.0

    def fetch(self, ctx: FetchContext) -> list[RawJob]:
        config = load_config()
        apify = Apify(ctx, config["watcher"], account=config["account"],
                      watcher_cap_usd=config["monthly_cap_usd"])
        try:
            result = apify.run(
                config["actor"], run_input(config), max_charge_usd=config["max_charge_usd"],
                timeout_seconds=config["run_timeout_seconds"], memory_mb=config["memory_mb"],
                max_items=config["max_posts_per_group"] * len(config["groups"]))
        except BudgetReached:
            log.info("%s: monthly Apify cap reached, run not started", self.id)
            return []
        jobs = parse_rows(result.items, self.id, config)
        log.info("facebook_groups: rows=%d posts=%d", len(result.items), len(jobs))
        return jobs


SOURCES = [FacebookGroups]
