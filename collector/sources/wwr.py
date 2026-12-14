"""We Work Remotely, through its public RSS feeds.

Two requests per run (checked against the live feeds on 14 Dec 2026):
- remote-jobs.rss: the first 10 items of each category, 100 items, ~1 MB.
- categories/remote-full-stack-programming-jobs.rss: every full-stack item, ~430
  items, ~4 MB. The all-jobs feed shows only 2 non-pinned full-stack items, and
  full-stack held 21 of the 36 tech posts of the last 48 hours, so it needs its own feed.
Back-end, front-end and devops come out of the all-jobs feed: each category feed
starts with a few pinned (older) items and then runs newest first, and the all-jobs
feed is the first 10 of each. At a 30-minute interval the 9 newest per category is
enough. Not used: categories/remote-programming-jobs.rss is stale (newest item
19 Nov 2026).

Item shape: title "Company: Job title", region ("Anywhere in the World", "USA Only"
...), country and state (optional narrower limits, usually empty), skills, category,
type ("Full-Time", "Contract", sometimes missing), description (escaped HTML),
pubDate and expires_at (RFC 2822), guid (clean job URL), link (same URL with utm tags).
The feeds are not sorted by date. All jobs are remote.

Terms (weworkremotely.com/remote-job-rss-feed): "Anyone can use the feed, all we ask
is that you attribute the links back to We Work Remotely." So url is the weworkremotely.com
job page, and apply_url stays None: their API terms ask that applying is routed through
weworkremotely.com. The "URL:" line inside a description is the company homepage, not an
apply link.
"""

from __future__ import annotations

import re
from typing import Any

from defusedxml import ElementTree as ET

from collector.sources.base import FetchContext, RawJob, Source
from collector.text import html_to_text, parse_time

ALL_FEED = "https://weworkremotely.com/remote-jobs.rss"
FULL_STACK_FEED = "https://weworkremotely.com/categories/remote-full-stack-programming-jobs.rss"
FEEDS = [ALL_FEED, FULL_STACK_FEED]
FEED_HEADERS = {"Accept": "application/rss+xml, application/xml;q=0.9, */*;q=0.5"}

_FLAG = re.compile("[\U0001F1E6-\U0001F1FF]{2}")  # regional-indicator pairs: country flag emoji
_LIST_AND = re.compile(r",?\s+and$")


def split_title(raw: str) -> tuple[str | None, str]:
    """"Company: Job title" -> (company, title). Splits at the first ": ", so a colon
    inside the job title stays in the title. No ": " means no company."""
    raw = " ".join(raw.split())
    if ": " in raw:
        company, title = raw.split(": ", 1)
        if company.strip() and title.strip():
            return company.strip(), title.strip()
    return None, raw


def clean_countries(text: str) -> str:
    """"🇺🇸 United States of America, 🇨🇦 Canada, and 🇲🇽 Mexico" -> "United States of America, Canada, Mexico"."""
    if not _FLAG.search(text):
        return " ".join(text.split())
    names = []
    for piece in _FLAG.split(text):
        piece = _LIST_AND.sub("", piece.strip().rstrip(",").strip()).strip(" ,")
        if piece:
            names.append(piece)
    return ", ".join(names)


def build_location(region: str, country: str, state: str) -> str | None:
    """The region as WWR states it, then any country or state limits in brackets:
    "Anywhere in the World (United States of America, Texas)"."""
    limits = [p for p in (clean_countries(country), " ".join(state.split())) if p]
    if region and limits:
        return f"{region} ({', '.join(limits)})"
    if limits:
        return ", ".join(limits)
    return region or None


def _text(item: Any, tag: str) -> str:
    return (item.findtext(tag) or "").strip()


def parse_feed(xml: str | bytes) -> list[RawJob]:
    root = ET.fromstring(xml)
    jobs: list[RawJob] = []
    for item in root.iter("item"):
        guid = _text(item, "guid")
        link = _text(item, "link")
        source_id = guid or link
        company, title = split_title(_text(item, "title"))
        if not source_id or not title:
            continue
        url = guid if guid.startswith("http") else link  # the guid has no utm tags
        extra = {k: v for k, v in (
            ("category", _text(item, "category")),
            ("skills", _text(item, "skills")),
            ("expires_at", _text(item, "expires_at")),
        ) if v}
        jobs.append(
            RawJob(
                source="wwr",
                source_id=source_id,
                url=url,
                title=title,
                company=company,
                location=build_location(_text(item, "region"), _text(item, "country"), _text(item, "state")),
                description=html_to_text(item.findtext("description")),
                posted_at=parse_time(_text(item, "pubDate")),
                apply_url=None,
                is_remote=True,
                employment_type=_text(item, "type") or None,
                extra=extra,
            )
        )
    return jobs


class WeWorkRemotely(Source):
    id = "wwr"
    default_interval_minutes = 30
    gives_post_time = True
    timeout_seconds = 60.0

    def fetch(self, ctx: FetchContext) -> list[RawJob]:
        jobs: dict[str, RawJob] = {}
        for feed in FEEDS:
            for job in parse_feed(ctx.get_text(feed, headers=FEED_HEADERS)):
                jobs.setdefault(job.source_id, job)  # a post can be in both feeds
        return list(jobs.values())


SOURCES = [WeWorkRemotely]
