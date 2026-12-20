"""The Upwork lane: an open route for each new Upwork lead (SCOPE.md section 4, M17).

An Upwork lead is saved as "bid only". After each run, within a time budget, the best new ones
are checked for an open route, in this order:
1. Named business. The post gives its business's own site, or names the business and one free
   web search finds a site whose home page shows that name. The site is read once (the business
   brief, collector/pipeline/brief.py, robots.txt first) for its public contact route: a role
   address such as info@ at the site's own domain, a contact form, a contact page, or a business
   page the site links to. An address in a person's name is never kept.
2. Same request elsewhere: a copy of the same request already held from an open place (a
   cross-post), or one free web search for an exact sentence of the post that finds it on an
   open place (config/upwork.yaml, lane.open_places). The owner checks it is the same client.
3. Otherwise it stays "bid only".
A business already contacted is never routed again (one message per business).

What the lane never does: work out who a client is when the post names no business, guess an
address, or use a people-search or email-finder service. It only reads, and only saves the
route: the owner sends every message by hand, at most 5 a day (enforced by the database).

Logs carry counts only.
"""

from __future__ import annotations

import logging
import re
import time
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import urlparse

import httpx

from collector.log import describe_error
from collector.pipeline.brief import make_brief, name_words, site_key
from collector.pipeline.llm import ModelChain
from collector.web_search import WebSearch

log = logging.getLogger("collector.upwork_lane")

LANE_SOURCES = frozenset({"upwork"})
LOOK_BACK_HOURS = 12
BRIEF_SECONDS = 30.0
SEARCH_SECONDS = 15.0
PHRASE_WORDS = 12
ROUTE_KINDS = ("email", "form", "page", "social")
_SENTENCE = re.compile(r"(?<=[.!?])\s+|\n+")
_WORD = re.compile(r"[A-Za-z0-9']+")
_HEADER = re.compile(r"^(Budget|Skills|Client):", re.IGNORECASE)


def _on(host: str, sites: list[str] | tuple[str, ...]) -> bool:
    return any(host == s or host.endswith("." + s) for s in sites)


def post_text(body: str | None) -> str:
    """The client's own words: the post without the watcher's Budget, Skills and Client lines."""
    return "\n".join(line for line in (body or "").splitlines() if not _HEADER.match(line.strip())).strip()


def distinctive_phrase(body: str | None) -> str | None:
    """The first words of the post's longest plain sentence, for an exact-match search."""
    best: list[str] = []
    for sentence in _SENTENCE.split(post_text(body)):
        words = _WORD.findall(sentence)
        if 8 <= len(words) <= 40 and len(words) > len(best) and not re.search(r"https?://|@", sentence):
            best = words
    return " ".join(best[:PHRASE_WORDS]) if best else None


def phrase_found(phrase: str, text: str) -> bool:
    """At least 70% of the phrase's words appear in the result's text."""
    want = [w.lower() for w in _WORD.findall(phrase)]
    have = {w.lower() for w in _WORD.findall(text)}
    return bool(want) and sum(w in have for w in want) / len(want) >= 0.7


def route_of(contact: dict[str, Any] | None) -> str | None:
    """The route detail the owner uses: the role address, or the form, page or business page link."""
    if not isinstance(contact, dict) or contact.get("kind") not in ROUTE_KINDS:
        return None
    value = contact.get("value") if contact.get("kind") == "email" else contact.get("url")
    return str(value)[:300] if isinstance(value, str) and value else None


class UpworkLane:
    def __init__(self, store: Any, chain: ModelChain | None, search: WebSearch | None, config: dict[str, Any], *,
                 not_business_hosts: tuple[str, ...] = (), client: httpx.Client | None = None,
                 pagespeed_key: str | None = None, resolve: Any = None) -> None:
        self.store = store
        self.chain = chain
        self.search = search
        self.config = config                  # config/upwork.yaml, "lane"
        self.excluded = tuple(not_business_hosts) + tuple(config.get("not_business_sites") or ()) + ("upwork.com",)
        self.open_places = tuple(config.get("open_places") or ())
        self.client = client
        self.pagespeed_key = pagespeed_key
        self.resolve = resolve

    def run(self, now: datetime) -> dict[str, dict[str, Any]]:
        """Routes the new Upwork leads it has time for. Returns {lead id: {"route", "route_detail", ...}}."""
        routed: dict[str, dict[str, Any]] = {}
        try:
            leads = self.store.leads_for_lane(sorted(LANE_SOURCES), now - timedelta(hours=LOOK_BACK_HOURS),
                                              int(self.config.get("max_leads_per_run", 5)))
        except Exception as exc:  # migration 9 may not be applied yet
            log.warning("upwork lane skipped: %s", describe_error(exc))
            return routed
        if not leads:
            return routed
        owns = self.client is None
        client = self.client or httpx.Client()
        stop_at = time.monotonic() + float(self.config.get("budget_seconds", 60))
        counts: dict[str, int] = {}
        try:
            for lead in leads:
                if time.monotonic() > stop_at:
                    break                      # the rest wait for the next run
                result = self._route(client, lead, now, stop_at)
                if self.store.save_lane_result(lead["id"], **result):
                    routed[lead["id"]] = result
                    counts[result["result"]] = counts.get(result["result"], 0) + 1
        except Exception as exc:  # a store or network problem never loses the saved leads
            log.warning("upwork lane stopped: %s", describe_error(exc))
        finally:
            if owns:
                client.close()
        log.info("upwork lane: leads=%d routed=%d searches=%d results[%s]", len(leads), len(routed),
                 self.search.calls if self.search else 0, " ".join(f"{k}={v}" for k, v in sorted(counts.items())))
        return routed

    # ---- one lead ----

    def _route(self, client: httpx.Client, lead: dict[str, Any], now: datetime, stop_at: float) -> dict[str, Any]:
        bid_only = {"result": "bid_only", "route": "bid_only", "route_detail": None, "business_url": None,
                    "contact_key": None, "brief": None}
        score = int(lead.get("score") or 0)
        if score < int(self.config.get("min_score", 50)):
            return bid_only
        can_search = (self.search is not None and score >= int(self.config.get("search_min_score", 60)))

        # 1. A business the post names.
        site, found_by_search = lead.get("business_url"), False
        if not site and lead.get("business_name") and can_search:
            site, found_by_search = self._find_site(client, str(lead["business_name"]), now, stop_at), True
        if site:
            key = site_key(site)
            if self.store.business_contacted(key):
                return {**bid_only, "result": "business_contacted", "contact_key": key}
            brief = self._brief(client, lead, site, key, found_by_search, now, stop_at)
            detail = route_of((brief or {}).get("contact"))
            if detail:
                return {"result": "named_business", "route": "outside_contact", "route_detail": detail,
                        "business_url": site if found_by_search else None, "contact_key": key, "brief": brief}

        # 2. The same request posted openly elsewhere: a copy already held, then one web search.
        for url in lead.get("other_urls") or []:
            if isinstance(url, str) and _on(site_key(url), self.open_places):
                return self._same_request(url, bid_only)
        if can_search:
            url = self._find_same_request(client, lead, now, stop_at)
            if url:
                return self._same_request(url, bid_only)
        return bid_only

    def _same_request(self, url: str, bid_only: dict[str, Any]) -> dict[str, Any]:
        key = url.split("?", 1)[0].split("#", 1)[0].rstrip("/").lower()[:300]
        if self.store.business_contacted(key):
            return {**bid_only, "result": "business_contacted", "contact_key": key}
        return {**bid_only, "result": "same_request", "route": "outside_contact", "route_detail": url[:300],
                "contact_key": key}

    def _brief(self, client: httpx.Client, lead: dict[str, Any], site: str, key: str, found_by_search: bool,
               now: datetime, stop_at: float) -> dict[str, Any] | None:
        saved = self.store.business_brief(key)
        if saved and not saved.get("stopped"):
            return saved
        seconds = min(BRIEF_SECONDS, stop_at - time.monotonic())
        if seconds < 5:
            return None
        kwargs: dict[str, Any] = {"budget_seconds": seconds, "now": now, "pagespeed_key": self.pagespeed_key}
        if self.resolve is not None:
            kwargs["resolve"] = self.resolve
        if found_by_search:
            kwargs["expect_name"] = str(lead.get("business_name"))
        brief = make_brief(client, site, str(lead.get("summary") or lead.get("title") or ""), self.chain, **kwargs)
        if brief.get("stopped") != "other_business":
            self.store.save_business_brief(key, brief)
        return brief

    def _find_site(self, client: httpx.Client, name: str, now: datetime, stop_at: float) -> str | None:
        """The home page of the business's own site: a search result whose address or title carries
        the whole name. The brief then checks the home page shows it."""
        words = name_words(name)
        if not words or self.search is None:
            return None
        results = self.search.search(client, f'"{name}" official website', now=now, max_results=5,
                                     exclude_domains=list(self.excluded),
                                     timeout=min(SEARCH_SECONDS, stop_at - time.monotonic()))
        for r in results:
            host = site_key(r.url)
            if not host or _on(host, self.excluded):
                continue
            title_words = set(re.findall(r"[a-z0-9]+", r.title.lower()))
            if "".join(words) in host.replace("-", "").replace(".", "") or all(w in title_words for w in words):
                return f"{urlparse(r.url).scheme}://{urlparse(r.url).hostname}/"
        return None

    def _find_same_request(self, client: httpx.Client, lead: dict[str, Any], now: datetime,
                           stop_at: float) -> str | None:
        phrase = distinctive_phrase(lead.get("body"))
        if not phrase or self.search is None:
            return None
        results = self.search.search(client, f'"{phrase}"', now=now, max_results=5, exact=True,
                                     exclude_domains=["upwork.com"],
                                     timeout=min(SEARCH_SECONDS, stop_at - time.monotonic()))
        for r in results:
            host = site_key(r.url)
            if not _on(host, self.open_places) or "upwork" in (r.url + " " + r.title).lower():
                continue
            if phrase_found(phrase, r.title + " " + r.content):
                return r.url.split("#", 1)[0]
        return None
