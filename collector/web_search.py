"""Free web search for the Upwork lane (SCOPE.md section 4): Tavily's free plan.

Two uses only: finding the own site of a business an Upwork post names, and finding the same
request posted openly elsewhere. Never a person's name, never an address: the lane builds the
queries from a business name the post states, or a sentence of the post.

Tavily (docs read 20 Dec 2026): POST https://api.tavily.com/search with "Authorization: Bearer
<key>"; a basic search costs one credit; the free plan gives 1,000 credits a month (reset on the
1st), no card. 401 is a bad key, 432/433 a used-up plan, 429 a rate limit. Each search is counted
in `usage` as "search:tavily" per UTC day and stops at the daily cap. Without TAVILY_API_KEY
there is no search and the lane works from the post alone.

Logs carry status codes and counts only: never a query or a result.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import httpx

from collector.log import describe_error

log = logging.getLogger("collector.web_search")

API = "https://api.tavily.com/search"
USAGE_KEY = "search:tavily"
KEY_ENV = "TAVILY_API_KEY"
STOP_STATUSES = {401, 403, 429, 432, 433}


@dataclass
class SearchResult:
    title: str
    url: str
    content: str


class WebSearch:
    def __init__(self, store: Any, key: str, *, daily_max: int = 30) -> None:
        self.store = store
        self._headers = {"Authorization": f"Bearer {key}"}
        self.daily_max = daily_max
        self.stopped = False           # a bad key, a used-up plan or a rate limit: no more searches this run
        self.calls = 0

    @classmethod
    def from_env(cls, store: Any, *, daily_max: int = 30) -> "WebSearch | None":
        key = os.environ.get(KEY_ENV, "").strip()
        return cls(store, key, daily_max=daily_max) if key else None

    def used_today(self, now: datetime) -> int:
        if self.store is None:
            return self.calls
        rows = self.store.usage([now.date()], USAGE_KEY)
        return int(sum(float(v) for (_day, k), v in rows.items() if k == USAGE_KEY))

    def available(self, now: datetime) -> bool:
        return not self.stopped and self.used_today(now) < self.daily_max

    def search(self, client: httpx.Client, query: str, *, now: datetime, max_results: int = 5,
               exact: bool = False, exclude_domains: list[str] | None = None,
               timeout: float = 15.0) -> list[SearchResult]:
        """Results, or [] when no search is possible (cap, bad key, error). Never raises."""
        if not self.available(now) or timeout < 2:
            return []
        body: dict[str, Any] = {"query": query[:380], "search_depth": "basic", "max_results": max_results,
                                "include_answer": False, "include_raw_content": False}
        if exact:
            body["exact_match"] = True
        if exclude_domains:
            body["exclude_domains"] = list(exclude_domains)[:150]
        try:
            response = client.post(API, json=body, headers=self._headers, timeout=timeout)
        except httpx.HTTPError as exc:
            log.warning("web search: failed: %s", describe_error(exc))
            return []
        if response.status_code != 200:
            if response.status_code in STOP_STATUSES:
                self.stopped = True
            log.warning("web search: HTTP %d", response.status_code)
            return []
        self.calls += 1
        if self.store is not None:
            try:
                self.store.add_usage(now.date(), USAGE_KEY, 1)
            except Exception as exc:
                log.warning("web search: usage not recorded: %s", describe_error(exc))
        try:
            rows = response.json().get("results") or []
        except ValueError:
            return []
        out: list[SearchResult] = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            url, title, content = row.get("url"), row.get("title"), row.get("content")
            if isinstance(url, str) and url.startswith(("https://", "http://")):
                out.append(SearchResult(str(title or "")[:300], url[:500], str(content or "")[:2000]))
        return out
