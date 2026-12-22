"""Logged-out LinkedIn fallback, gated by Settings and the Apify spending cap.

The live actor ignored LinkedIn's remote and sort filters. Search keywords help
discover remote roles; the job itself must supply the work arrangement.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode

import yaml

from collector.apify import Apify, BudgetReached
from collector.sources.base import FetchContext, RawJob, Source
from collector.sources.linkedin import (
    Search,
    external_apply_url,
    posted_time,
    search_params,
    search_plan,
    window_seconds,
)
from collector.sources.linkedin import load_config as load_search_config
from collector.text import html_to_text, parse_time

log = logging.getLogger("collector.linkedin_apify")

CONFIG = Path(__file__).resolve().parents[2] / "config" / "linkedin_apify.yaml"
JOB_URL = "https://www.linkedin.com/jobs/view"
MIN_JOBS = 10   # the actor's own minimum for jobs_per_url and jobs_entries
MAX_EXCLUDED_JOBS = 500
_ID = re.compile(r"\d+")
_ID_IN_URL = re.compile(r"/jobs/view/(?:[^/?#]*-)?(\d+)")
_NON_REMOTE = re.compile(r"\b(?:hybrid|on[ -]?site|in[ -]office|office[ -]based|(?:no|not|non)[ -]remote)\b", re.I)
_NON_REMOTE_TITLE = re.compile(r"\b(?:hybrid|on[ -]?site|in[ -]office|office[ -]based)\s*[)\]]?$", re.I)
_REMOTE_LOCATION = re.compile(r"\b(?:remote|work from home|work from anywhere|worldwide)\b", re.I)
_REMOTE_TITLE = re.compile(r"(?:[|(/–—-]\s*remote\b|\bremote$)", re.I)
_ARRANGEMENT_LINE = re.compile(
    r"^\s*(?:work arrangement|workplace(?: type)?|work model|work location|location)\s*:\s*([^\n]+)",
    re.I | re.M,
)
_REMOTE_DESCRIPTION = re.compile(
    r"\b(?:this (?:role|position|job) is (?:fully |100% )?remote|"
    r"(?:fully|100%) remote (?:role|position|job|work)|work from anywhere in the world)\b",
    re.I,
)
_NON_REMOTE_DESCRIPTION = re.compile(
    r"\b(?:this (?:role|position|job) is (?:hybrid|on[ -]?site|in[ -]office|not remote)|"
    r"no remote work|(?:on[ -]?site|in[ -]office) only)\b",
    re.I,
)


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
    """Use the public search's supported keywords, place, and posting window."""
    params = search_params(search, seconds)
    if search.remote_only:
        params["keywords"] = f'({search.keywords}) AND ("remote" OR "work from home" OR "work from anywhere")'
    query = urlencode({key: params[key] for key in ("keywords", "location", "f_TPR")}, quote_via=quote)
    return f"{str(config['search_url']).rstrip('?')}?{query}"


def actor_input(urls: list[str], config: dict[str, Any], excluded: set[str] | None = None) -> dict[str, Any]:
    body = {
        "search_urls": urls,
        "jobs_per_url": max(MIN_JOBS, int(config["jobs_per_url"])),
        "jobs_entries": max(MIN_JOBS, int(config["max_items"])),
        "include_job_details": True,
        # Both default to false; they cost more, and the contact one returns personal data.
        "include_full_company_details": False,
        "include_contact_details": False,
    }
    if excluded:
        body["exclude_job_ids"] = sorted(excluded)
    return body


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


def _work_arrangement(item: dict[str, Any], title: str, location: str, description: str) -> bool | None:
    workplace = " ".join(_text(item.get(key)) or "" for key in ("workplace_type", "work_arrangement"))
    text = description[:4000]
    arrangement = _ARRANGEMENT_LINE.search(text)
    setting = arrangement[1] if arrangement else ""
    if (_NON_REMOTE.search("\n".join((workplace, location, setting))) or _NON_REMOTE_TITLE.search(title)
            or _NON_REMOTE_DESCRIPTION.search(text)):
        return False
    if isinstance(item.get("is_remote"), bool):
        return item["is_remote"]
    if (_REMOTE_LOCATION.search(workplace) or _REMOTE_LOCATION.search(location)
            or _REMOTE_TITLE.search(title) or _REMOTE_LOCATION.search(setting) or _REMOTE_DESCRIPTION.search(text)):
        return True
    return None


def parse_items(items: list[Any], *, now: datetime, include_unclear: bool = True) -> list[RawJob]:
    """Only evidence in the result can establish a work arrangement."""
    jobs: list[RawJob] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        job_id, title = _job_id(item), _text(item.get("job_title"))
        if not job_id or not title:
            continue
        location = _text(item.get("location"))
        description = _description(item)
        remote = _work_arrangement(item, title, location or "", description)
        try:
            apply_url = external_apply_url(_text(item.get("apply_url") or item.get("application_url")) or "")
        except ValueError:
            apply_url = None
        jobs.append(RawJob(
            source="linkedin_apify",
            source_id=job_id,
            url=f"{JOB_URL}/{job_id}/",
            title=title,
            company=_text(item.get("company_name")),
            location=location,
            description=description,
            posted_at=posted_time(_text(item.get("time_posted")), _text(item.get("posted_date")), now),
            apply_url=apply_url,
            is_remote=remote,
            employment_type=_text(item.get("employment_type")),
            extra={"work_arrangement_unclear": include_unclear and remote is None},
        ))
    return jobs


HEARTBEAT_KEY = "home_worker"        # the settings row collector/home.py writes after each round
HOME_SILENCE = timedelta(hours=2)


# ---- the source -----------------------------------------------------------------------


class LinkedInApify(Source):
    id = "linkedin_apify"
    default_interval_minutes = 120
    gives_post_time = True
    timeout_seconds = 240.0
    default_enabled = True                       # the Settings switch is the on/off
    requires_setting = "linkedin_apify_fallback"

    def ready(self, settings: dict[str, Any], now: datetime) -> bool:
        """The fallback is for when the home worker is away (SCOPE.md section 3): it runs only
        when the worker's heartbeat shows no good round for HOME_SILENCE. With no heartbeat at
        all (no home worker set up), the Settings switch alone decides, as before."""
        beat = settings.get(HEARTBEAT_KEY)
        if not isinstance(beat, dict):
            return True
        good = parse_time(beat.get("ok_at")) if beat.get("ok_at") else None
        return good is None or now - good >= HOME_SILENCE

    def fetch(self, ctx: FetchContext) -> list[RawJob]:
        config = load_config()
        search_config = load_search_config()
        seconds = window_seconds(ctx.now, ctx.since, search_config)
        searches = search_plan(search_config)
        apify = Apify(ctx, self.id)               # no APIFY_TOKEN: MissingSetting, the run fails
        store = ctx.state.get("store")
        since = ctx.now - timedelta(seconds=seconds)
        known = set(store.recent_job_ids(self.id, since, MAX_EXCLUDED_JOBS)) if store is not None else set()
        found: dict[str, RawJob] = {}
        items = runs = 0
        cost = 0.0
        for group in run_groups(searches, bool(config.get("split_remote_runs"))):
            urls = [search_address(config, s, seconds) for s in group]
            try:
                result = apify.run(
                    str(config["actor"]),
                    actor_input(urls, config, set(found) | known),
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
            parsed = parse_items(result.items, now=ctx.now, include_unclear=any(s.remote_only for s in group))
            for job in parsed:
                if job.source_id not in known:
                    found.setdefault(job.source_id, job)
        log.info("linkedin_apify: searches=%d runs=%d items=%d unique=%d window_hours=%.1f cost_usd=%.4f",
                 len(searches), runs, items, len(found), seconds / 3600, cost)
        return list(found.values())


SOURCES = [LinkedInApify]
