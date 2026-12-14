"""LinkedIn through Apify: the fallback for when LinkedIn refuses GitHub's servers.

SPEC.md section 3: "An Apify LinkedIn scraper can then be switched on in Settings. It runs every
2 hours under the Apify budget cap." The source runs only while the setting
`linkedin_apify_fallback` is true (Source.requires_setting). Logged out only, like collector/
sources/linkedin.py: the actor reads public pages and needs no LinkedIn account or cookies.

What the actor says (read on 14 Dec 2026, with no token, from
https://api.apify.com/v2/acts/worldunboxer~rapid-linkedin-scraper/builds/default (build 1.2.164,
its inputSchema, dataset schema and README) and .../acts/worldunboxer~rapid-linkedin-scraper
(pricing). The actor was NOT run: runs cost money, so nothing below was seen in a live item.)

Input
* search_urls: an array of STRINGS (editor "stringList"), "LinkedIn job search URLs copied from
  your browser". The README's example is
  https://www.linkedin.com/jobs/search-results/?keywords=Software%20Engineer&geoId=101389470&f_TPR=r86400
  so the filters travel in the URL. When search_urls is given, every other search field
  (jobs_titles, location, posted_within, job_post_time, boolean_search_strings ...) is ignored,
  so the posted-within window (f_TPR) and the remote filter (f_WT=2) must be in the URLs.
* jobs_per_url: integer, 10 to 100000 (a value below 10 is refused by the input check, so
  config/linkedin_apify.yaml uses 10, not the 3 first planned). Per URL, unique jobs.
* jobs_entries: integer, 10 to 100000, default 1000: caps the whole run.
* include_job_details: boolean, default true (full text, employment type, ...).
  include_full_company_details and include_contact_details default to false and are sent as
  false: they cost more and bring personal data.
There is no work-arrangement filter outside the URL (the old field is accepted and ignored).

Output (one item per job; a field LinkedIn does not show is LEFT OUT, not null)
job_id (string), job_url, job_title, company_name, location, time_posted (relative, "2 days
ago"), posted_date ("YYYY-MM-DD"), job_description (plain text, with details),
job_description_raw_html, employment_type, seniority_level, easy_apply, and more that are not
used here (poster name and profile, company links, applicants). search_keyword, "keywords of
the search that first found the job", is documented, but no field names the search URL. Our
remote-only and Pakistan searches use the same keyword groups, so a job cannot be traced to the
remote-only search from its item. Hence is_remote is None, unless an item names its search URL
(a few likely field names are tried, see SEARCH_FIELDS) or config split_remote_runs is true,
which makes one run for the remote-only searches (all their jobs are flagged remote) and one for
the others. Without the flag, the place rule keeps only jobs whose place or title says remote or
that are in Pakistan.

Price (pay per event, changed 12 Dec 2026): $0.0001 per job, plus $0.00025 per job with
include_job_details, plus $0.00005 per GB of memory at the start: about $0.00035 per job, so a
24-job run costs at most about $0.0085 and 12 runs a day about $0.10 a day. collector/apify.py
caps each run (max_charge_usd) and the month.

One run per collector run (two with split_remote_runs): one search URL for each search in
config/linkedin.yaml, in the same order and with the same window as the own client
(max(2 hours, time since ctx.since), at most 48 hours). The jobs are returned whole, with their
text, so nothing is fetched later.

Run logs are public: counts and source names only. Never a job, a company or an address.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode

import yaml

from collector.apify import Apify, BudgetReached
from collector.sources.base import FetchContext, RawJob, Source
from collector.sources.linkedin import (
    Search,
    _merge,
    posted_time,
    search_params,
    search_plan,
    window_seconds,
)
from collector.sources.linkedin import load_config as load_search_config
from collector.text import html_to_text

log = logging.getLogger("collector.linkedin_apify")

CONFIG = Path(__file__).resolve().parents[2] / "config" / "linkedin_apify.yaml"
JOB_URL = "https://www.linkedin.com/jobs/view"
MIN_JOBS = 10   # the actor's own minimum for jobs_per_url and jobs_entries
# Fields an item might use to name the search URL that found it (not documented; tried in case).
SEARCH_FIELDS = ("search_url", "source_url", "input_url", "start_url")
_ID = re.compile(r"\d+")
_ID_IN_URL = re.compile(r"/jobs/view/(?:[^/?#]*-)?(\d+)")


# ---- config and the actor's input ---------------------------------------------------


def load_config(path: Path | None = None) -> dict[str, Any]:
    config = yaml.safe_load((path or CONFIG).read_text(encoding="utf-8"))
    if not isinstance(config, dict):
        raise ValueError("linkedin_apify.yaml is not a mapping")
    for key in ("actor", "search_url", "jobs_per_url", "max_items", "max_charge_usd",
                "memory_mb", "run_timeout_seconds"):
        if config.get(key) in (None, ""):
            raise ValueError(f"linkedin_apify.yaml has no {key}")
    return config


def search_address(config: dict[str, Any], search: Search, seconds: int) -> str:
    """The public job-search address for one search: the same keywords, place, window and
    remote filter the own client sends (collector.sources.linkedin.search_params)."""
    query = urlencode(search_params(search, seconds), quote_via=quote)
    return f"{str(config['search_url']).rstrip('?')}?{query}"


def actor_input(urls: list[str], config: dict[str, Any]) -> dict[str, Any]:
    return {
        "search_urls": urls,
        "jobs_per_url": max(MIN_JOBS, int(config["jobs_per_url"])),
        "jobs_entries": max(MIN_JOBS, int(config["max_items"])),
        "include_job_details": True,
        # Both default to false; they cost more, and the contact one returns personal data.
        "include_full_company_details": False,
        "include_contact_details": False,
    }


def run_groups(searches: list[Search], split_remote: bool) -> list[list[Search]]:
    """The searches of each actor run: all of them together, or the remote-only ones apart."""
    if not split_remote:
        return [searches]
    remote = [s for s in searches if s.remote_only]
    rest = [s for s in searches if not s.remote_only]
    return [group for group in (remote, rest) if group]


# ---- the items ------------------------------------------------------------------------


def _text(value: Any) -> str | None:
    if isinstance(value, (str, int)) and not isinstance(value, bool):
        return " ".join(str(value).split()) or None
    return None


def _job_id(item: dict[str, Any]) -> str | None:
    found = _text(item.get("job_id"))
    if found and _ID.fullmatch(found):
        return found
    link = _ID_IN_URL.search(str(item.get("job_url") or ""))
    return link.group(1) if link else None


def _description(item: dict[str, Any]) -> str:
    plain = item.get("job_description")
    if isinstance(plain, str) and plain.strip():
        return plain.strip()
    raw = item.get("job_description_raw_html")
    return html_to_text(raw) if isinstance(raw, str) and raw.strip() else ""


def parse_items(items: list[Any], *, now: datetime, remote: bool | None = None,
                remote_urls: frozenset[str] = frozenset()) -> list[RawJob]:
    """RawJobs from the actor's items. An item without an id or a title is skipped.

    `remote` is the flag for every job of this run (True when the run held only remote-only
    searches, else None); a job whose item names a remote-only search URL is flagged too."""
    jobs: list[RawJob] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        job_id, title = _job_id(item), _text(item.get("job_title"))
        if not job_id or not title:
            continue
        named_remote = any(item.get(key) in remote_urls for key in SEARCH_FIELDS
                           if isinstance(item.get(key), str))
        jobs.append(RawJob(
            source="linkedin_apify",
            source_id=job_id,
            url=f"{JOB_URL}/{job_id}/",
            title=title,
            company=_text(item.get("company_name")),
            location=_text(item.get("location")),
            description=_description(item),
            posted_at=posted_time(_text(item.get("time_posted")), _text(item.get("posted_date")), now),
            is_remote=True if (remote or named_remote) else None,
            employment_type=_text(item.get("employment_type")),
        ))
    return jobs


# ---- the source -----------------------------------------------------------------------


class LinkedInApify(Source):
    id = "linkedin_apify"
    default_interval_minutes = 120
    gives_post_time = True
    timeout_seconds = 240.0
    default_enabled = True                       # the Settings switch is the on/off
    requires_setting = "linkedin_apify_fallback"

    def fetch(self, ctx: FetchContext) -> list[RawJob]:
        config = load_config()
        search_config = load_search_config()
        seconds = window_seconds(ctx.now, ctx.since, search_config)
        searches = search_plan(search_config)
        apify = Apify(ctx, self.id)               # no APIFY_TOKEN: MissingSetting, the run fails
        found: dict[str, RawJob] = {}
        items = runs = 0
        cost = 0.0
        for group in run_groups(searches, bool(config.get("split_remote_runs"))):
            urls = [search_address(config, s, seconds) for s in group]
            remote_urls = frozenset(u for u, s in zip(urls, group) if s.remote_only)
            try:
                result = apify.run(
                    str(config["actor"]),
                    actor_input(urls, config),
                    max_charge_usd=float(config["max_charge_usd"]),
                    timeout_seconds=int(config["run_timeout_seconds"]),
                    memory_mb=int(config["memory_mb"]),
                    max_items=max(MIN_JOBS, int(config["max_items"])),
                )
            except BudgetReached:
                log.info("linkedin_apify: Apify budget for this month is used up, skipped")
                return list(found.values())      # nothing, or what an earlier run of this pass found
            runs += 1
            items += len(result.items)
            cost += result.cost_usd
            parsed = parse_items(result.items, now=ctx.now, remote_urls=remote_urls,
                                 remote=True if all(s.remote_only for s in group) else None)
            for job in parsed:
                _merge(found, job)
        log.info("linkedin_apify: searches=%d runs=%d items=%d unique=%d window_hours=%.1f cost_usd=%.4f",
                 len(searches), runs, items, len(found), seconds / 3600, cost)
        return list(found.values())


SOURCES = [LinkedInApify]
