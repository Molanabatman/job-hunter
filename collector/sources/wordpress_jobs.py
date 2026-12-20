"""jobs.wordpress.net: the official WordPress job board, read as project leads (SCOPE.md section 4).

The board's RSS feed (https://jobs.wordpress.net/feed/) lists only open listings, newest first:
title, link, publish time, the post id and the description (content:encoded, HTML). Checked on
20 Dec 2026: 9 items over 16 days; robots.txt disallows only /wp-admin/. The feed is openly
offered, so it is read directly.

The feed has no job type, budget or apply route. Each listing's page has them in its sidebar
("Apply via Email" with a mailto: link, or an apply link; Company, Job Type, Location, Budget),
so fetch_details() reads the page once for each new listing that passes the lead rules (about
two a week). A "Full Time" listing is a staff role: the lead rules drop it.

The apply route is the one the poster gave, so it becomes the lead's route (email or form).
Nothing here is logged except counts.
"""

from __future__ import annotations

import html
import re
from typing import Any
from xml.etree.ElementTree import Element, ParseError

from defusedxml import ElementTree as ET

from collector.sources.base import FetchContext, RawJob, Source
from collector.text import html_to_text, parse_time

FEED_URL = "https://jobs.wordpress.net/feed/"
PLACE = "jobs.wordpress.net"
CONTENT = "{http://purl.org/rss/1.0/modules/content/}encoded"
POST_ID = "{com-wordpress:feed-additions:1}post-id"

_GUID_ID = re.compile(r"[?&]p=(\d+)")
_APPLY = re.compile(r'class="[^"]*job-sidebar__apply[^"]*"[^>]*>\s*<a\s[^>]*href="([^"]+)"', re.IGNORECASE)
_DETAIL = re.compile(
    r'job-sidebar__detail-label[^>]*>\s*([^<]+?)\s*</span>\s*'
    r'<span[^>]*job-sidebar__detail-value[^>]*>\s*(.*?)\s*</span>',
    re.IGNORECASE | re.DOTALL,
)


def _post_id(item: Element) -> str | None:
    pid = (item.findtext(POST_ID) or "").strip()
    if pid.isdigit():
        return pid
    m = _GUID_ID.search(item.findtext("guid") or "")
    return m.group(1) if m else None


def parse_feed(xml_text: str) -> list[RawJob]:
    """Every listing in the feed. Raises ValueError on a payload that is not this feed."""
    try:
        root = ET.fromstring(xml_text)
    except ParseError:
        raise ValueError("wordpress jobs feed is not XML") from None
    channel = root.find("channel")
    if channel is None:
        raise ValueError("wordpress jobs feed has no channel")
    jobs: list[RawJob] = []
    for item in channel.findall("item"):
        pid = _post_id(item)
        title = " ".join(html.unescape(item.findtext("title") or "").split())
        link = (item.findtext("link") or "").strip()
        if not pid or not title or not link.startswith("https://jobs.wordpress.net/"):
            continue
        body = html_to_text(item.findtext(CONTENT) or item.findtext("description") or "")
        jobs.append(RawJob(
            source="wordpress_jobs",
            source_id=pid,
            url=link,
            title=title,
            company=None,
            location=None,
            description=body,
            posted_at=parse_time(item.findtext("pubDate")),
            details_needed=True,
            extra={"place": PLACE, "route_default": "email_or_form"},
        ))
    return jobs


def parse_listing(page: str) -> dict[str, Any]:
    """The sidebar of one listing page: apply route, company, job type, location, budget."""
    out: dict[str, Any] = {}
    m = _APPLY.search(page)
    if m:
        href = html.unescape(m.group(1)).strip()
        if href.lower().startswith("mailto:"):
            address = href[7:].split("?", 1)[0].strip()
            if address:
                out["apply_route"] = address
        elif href.lower().startswith(("https://", "http://")):
            out["apply_route"] = href
    for label, value in _DETAIL.findall(page):
        key = " ".join(html.unescape(label).split()).lower()
        text = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", value)).split())
        if text and text.upper() != "N/A":
            out[key] = text[:200]
    return out


class WordPressJobs(Source):
    id = "wordpress_jobs"
    kind = "leads"
    default_interval_minutes = 30
    gives_post_time = True
    timeout_seconds = 60.0

    def fetch(self, ctx: FetchContext) -> list[RawJob]:
        return parse_feed(ctx.get_text(FEED_URL, headers={"Accept": "application/rss+xml, application/xml"}))

    def fetch_details(self, ctx: FetchContext, job: RawJob) -> RawJob:
        details = parse_listing(ctx.get_text(job.url, headers={"Accept": "text/html"}))
        lines = [f"{label}: {details[key]}" for key, label in
                 (("company", "Company"), ("job type", "Job type"), ("location", "Location"), ("budget", "Budget"))
                 if details.get(key)]
        if lines:
            job.description = "\n".join(lines) + "\n\n" + job.description
        if details.get("company"):
            job.company = details["company"]
        if details.get("job type"):
            job.extra["job_type"] = details["job type"]
        if details.get("apply_route"):
            job.extra["apply_route"] = details["apply_route"]
        job.details_needed = False
        return job


SOURCES = [WordPressJobs]
