"""PeoplePerHour: the site's official public jobs feed, read as project leads (SCOPE.md section 4).

The RSS feed (https://www.peopleperhour.com/feed/jobs) lists the 50 newest jobs, all categories
(about 20 a day). Each item has a title, the full job text (plain text), the link, the publish
time and the numeric job id. Checked on 20 Dec 2026: robots.txt allows the feed and the
/freelance-jobs/ pages. The feed has no budget and no client field.

Each job page has the budget (fixed price or per hour) and the proposal count, so
fetch_details() reads the page once for each new job that passes the lead rules. Only the
budget and the proposal count are taken from the page. The page also names the buyer: that
is never read or kept. Bids are placed by the user by hand, so the route is forced to
"free_bid" and a quote is expected.

Nothing here is logged except counts.
"""

from __future__ import annotations

import html
import re
from typing import Any
from xml.etree.ElementTree import ParseError

from defusedxml import ElementTree as ET

from collector.sources.base import FetchContext, RawJob, Source
from collector.text import html_to_text, parse_time

FEED_URL = "https://www.peopleperhour.com/feed/jobs"
PLACE = "PeoplePerHour"
JOB_PREFIX = "https://www.peopleperhour.com/freelance-jobs/"

_LINK_ID = re.compile(r"-(\d+)$")
_LABEL = re.compile(r'<label[^>]*class="[^"]*discreet[^"]*"[^>]*>\s*(Fixed Price|Per Hour)\s*</label>', re.IGNORECASE)
_PRICE = re.compile(r'class="[^"]*price-tag[^"]*"[^>]*>(.*?)</div>', re.IGNORECASE | re.DOTALL)
_PROPOSALS = re.compile(r'<meta\s[^>]*property="peopleperhourcom:proposals"[^>]*content="(\d+)"', re.IGNORECASE)


def _item_id(guid: str, link: str) -> str | None:
    if guid.isdigit():
        return guid
    m = _LINK_ID.search(link)
    return m.group(1) if m else None


def parse_feed(xml_text: str) -> list[RawJob]:
    """Every job in the feed. Raises ValueError on a payload that is not this feed."""
    try:
        root = ET.fromstring(xml_text)
    except ParseError:
        raise ValueError("peopleperhour feed is not XML") from None
    channel = root.find("channel")
    if channel is None:
        raise ValueError("peopleperhour feed has no channel")
    jobs: list[RawJob] = []
    for item in channel.findall("item"):
        link = (item.findtext("link") or "").strip()
        guid = (item.findtext("guid") or "").strip()
        title = " ".join(html.unescape(item.findtext("title") or "").split())
        pid = _item_id(guid, link)
        if not pid or not title or not link.startswith(JOB_PREFIX):
            continue
        body = html.unescape((item.findtext("description") or "").strip())
        if re.search(r"<[a-zA-Z/][^>]*>", body):
            body = html_to_text(body)
        jobs.append(RawJob(
            source="peopleperhour",
            source_id=pid,
            url=link,
            title=title,
            company=None,
            location=None,
            description=body,
            posted_at=parse_time((item.findtext("pubDate") or "").strip()),
            details_needed=True,
            extra={"place": PLACE, "route_forced": "free_bid", "quote_expected": True},
        ))
    return jobs


def parse_listing(page: str) -> dict[str, Any]:
    """The budget block and the proposal count of one job page. Nothing about the buyer."""
    out: dict[str, Any] = {}
    label = _LABEL.search(page)
    if label:
        out["price_type"] = "fixed" if label.group(1).lower().startswith("fixed") else "hourly"
    price = _PRICE.search(page)
    if price:
        text = html.unescape(re.sub(r"<[^>]+>", "", price.group(1)))
        text = " ".join(text.split())
        text = re.sub(r"(?<=\S)\(", " (", text)
        if text:
            out["price"] = text[:60]
    m = _PROPOSALS.search(page)
    if m:
        out["proposals"] = int(m.group(1))
    return out


class PeoplePerHour(Source):
    id = "peopleperhour"
    kind = "leads"
    default_interval_minutes = 15
    gives_post_time = True
    timeout_seconds = 60.0
    default_enabled = True

    def fetch(self, ctx: FetchContext) -> list[RawJob]:
        return parse_feed(ctx.get_text(FEED_URL, headers={"Accept": "application/rss+xml, application/xml"}))

    def fetch_details(self, ctx: FetchContext, job: RawJob) -> RawJob:
        details = parse_listing(ctx.get_text(job.url, headers={"Accept": "text/html"}))
        price = details.get("price")
        if price:
            kind = {"fixed": ", fixed price", "hourly": ", hourly"}.get(details.get("price_type", ""), "")
            job.description = f"Budget: {price}{kind}\n\n" + job.description
        if "proposals" in details:
            job.extra["replies"] = details["proposals"]
        job.details_needed = False
        return job


SOURCES = [PeoplePerHour]
