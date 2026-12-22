"""AI model providers, tried in order (SPEC.md section 4, "Model providers").

The chain moves down when a provider is out of quota, fails, or has no key.
- A daily quota error parks the provider until its daily reset (its own time zone).
- A per-minute limit or a server error parks it for the rest of this run only.
Requests are counted per provider per day in the `usage` table for the Health page:
key "llm:<name>" holds the request count, "llm:<name>:out" is set when the daily
quota ran out. Logs carry provider names, status codes and counts only: never
post text, prompts or answers.
"""

from __future__ import annotations

import logging
import os
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Protocol
from zoneinfo import ZoneInfo

import httpx
import yaml

from collector.log import describe_error

log = logging.getLogger("collector.llm")

CONFIG = Path(__file__).resolve().parents[2] / "config" / "llm.yaml"
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
MAX_OUTPUT_TOKENS = 8192
FAILURES_BEFORE_PARKING = 2   # failed calls in one run before the provider is parked for the run


class UsageStore(Protocol):
    def usage(self, days: list[date], prefix: str) -> dict[tuple[str, str], float]: ...
    def add_usage(self, day: date, key: str, amount: float) -> None: ...


@dataclass
class ProviderConfig:
    name: str
    kind: str                      # 'gemini' or 'openai' (OpenAI-style chat completions)
    model: str
    key_env: str
    url: str | None = None
    reset_timezone: str = "UTC"
    daily_requests: int = 500
    json_mode: bool = True
    extra_body: dict[str, Any] = field(default_factory=dict)

    @property
    def label(self) -> str:
        return f"{self.name}:{self.model}"

    def today(self, now: datetime) -> date:
        return now.astimezone(ZoneInfo(self.reset_timezone)).date()


@dataclass
class LLMConfig:
    providers: list[ProviderConfig]
    batch_size: int = 10
    post_chars: int = 6000
    timeout_seconds: float = 90.0

    @classmethod
    def load(cls, path: Path = CONFIG) -> "LLMConfig":
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        providers = [ProviderConfig(**p) for p in raw["providers"]]
        return cls(providers, int(raw.get("batch_size", 10)), int(raw.get("post_chars", 6000)),
                   float(raw.get("timeout_seconds", 90)))


class QuotaError(Exception):
    def __init__(self, daily: bool) -> None:
        super().__init__("daily quota" if daily else "rate limit")
        self.daily = daily


class ProviderFailed(Exception):
    """A call that did not give a usable answer. The message is a short code, never response text."""


class AllProvidersOut(Exception):
    pass


def _says_daily(response: httpx.Response) -> bool:
    """Whether a 429 is about the daily quota (not the per-minute one). Reads the body
    for the provider's quota name; nothing from it is logged."""
    text = response.text.lower()
    return any(marker in text for marker in ("perday", "per-day", "per day", "daily", "free-models-per-day"))


def _raise_for_status(response: httpx.Response) -> None:
    status = response.status_code
    if status == 429:
        raise QuotaError(daily=_says_daily(response))
    if status == 402:                      # out of credits
        raise QuotaError(daily=True)
    if status in (401, 403):
        raise ProviderFailed(f"key refused (HTTP {status})")
    if status >= 400:
        raise ProviderFailed(f"HTTP {status}")


def call_gemini(client: httpx.Client, cfg: ProviderConfig, key: str, system: str, user: str,
                timeout: float) -> str:
    body: dict[str, Any] = {
        "systemInstruction": {"parts": [{"text": system}]},
        "contents": [{"role": "user", "parts": [{"text": user}]}],
        "generationConfig": {
            "temperature": 0,
            "maxOutputTokens": MAX_OUTPUT_TOKENS,
            "responseMimeType": "application/json",
        },
    }
    for k, v in cfg.extra_body.items():
        if isinstance(v, dict) and isinstance(body.get(k), dict):
            body[k] = {**body[k], **v}
        else:
            body[k] = v
    response = client.post(GEMINI_URL.format(model=cfg.model), json=body,
                           headers={"x-goog-api-key": key}, timeout=timeout)
    _raise_for_status(response)
    try:
        data = response.json()
        parts = data["candidates"][0]["content"]["parts"]
    except (ValueError, KeyError, IndexError, TypeError):
        raise ProviderFailed("no answer in response") from None
    text = "".join(p.get("text", "") for p in parts if isinstance(p, dict) and not p.get("thought"))
    if not text.strip():
        raise ProviderFailed("empty answer")
    return text


def call_openai(client: httpx.Client, cfg: ProviderConfig, key: str, system: str, user: str,
                timeout: float) -> str:
    if not cfg.url:
        raise ProviderFailed("no url in config")
    body: dict[str, Any] = {
        "model": cfg.model,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "temperature": 0,
        "max_tokens": MAX_OUTPUT_TOKENS,
    }
    if cfg.json_mode:
        body["response_format"] = {"type": "json_object"}
    body.update(cfg.extra_body)
    response = client.post(cfg.url, json=body, headers={"Authorization": f"Bearer {key}"}, timeout=timeout)
    _raise_for_status(response)
    try:
        data = response.json()
    except ValueError:
        raise ProviderFailed("response not JSON") from None
    if isinstance(data, dict) and data.get("error") and not data.get("choices"):
        # OpenRouter can return 200 with an error from the upstream model.
        code = data["error"].get("code") if isinstance(data["error"], dict) else None
        if code == 429:
            raise QuotaError(daily=False)
        raise ProviderFailed(f"error in response (code {code})")
    try:
        text = data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError):
        raise ProviderFailed("no answer in response") from None
    if not text or not str(text).strip():
        raise ProviderFailed("empty answer")
    return str(text)


CALLERS = {"gemini": call_gemini, "openai": call_openai}


class ModelChain:
    """Sends one prompt to the first provider that can take it."""

    def __init__(
        self,
        config: LLMConfig,
        store: UsageStore,
        *,
        now: datetime | None = None,
        client: httpx.Client | None = None,
        quotas: dict[str, int] | None = None,
        budget_seconds: float = 180.0,
        env: dict[str, str] | None = None,
        budget_from_first_call: bool = False,
    ) -> None:
        self.config = config
        self.store = store
        self.now = now or datetime.now(timezone.utc)
        self.client = client or httpx.Client(timeout=config.timeout_seconds)
        self._owns_client = client is None
        # The budget normally runs from the start of the run. The home worker spends minutes
        # on slow, paced requests before the model step, so there it starts at the first use.
        self._budget_seconds = budget_seconds
        self.deadline: float | None = None if budget_from_first_call else time.monotonic() + budget_seconds
        env = os.environ if env is None else env
        self.keys = {p.name: env.get(p.key_env, "").strip() for p in config.providers}
        self.quota = {p.name: int((quotas or {}).get(p.name, p.daily_requests)) for p in config.providers}
        self.calls: dict[str, int] = {p.name: 0 for p in config.providers}   # this run
        self.failures: dict[str, int] = {p.name: 0 for p in config.providers}
        self.parked: dict[str, str] = {}   # provider -> 'day' | 'run' | 'no key'
        self._unflushed: dict[tuple[date, str], float] = {}
        self.used_today: dict[str, float] = {}
        self._load_usage()

    # ---- state ----

    def _load_usage(self) -> None:
        for p in self.config.providers:
            if not self.keys[p.name]:
                self.parked[p.name] = "no key"
        days = sorted({p.today(self.now) for p in self.config.providers})
        try:
            rows = self.store.usage(days, "llm:")
        except Exception as exc:  # the model must never block the run
            log.warning("model usage could not be read: %s", describe_error(exc))
            rows = {}
        for p in self.config.providers:
            day = p.today(self.now).isoformat()
            self.used_today[p.name] = float(rows.get((day, f"llm:{p.name}"), 0))
            if rows.get((day, f"llm:{p.name}:out")):
                self.parked.setdefault(p.name, "day")
            elif self.used_today[p.name] >= self.quota[p.name]:
                self.parked.setdefault(p.name, "day")

    def _count(self, p: ProviderConfig, key_suffix: str = "", amount: float = 1) -> None:
        k = (p.today(self.now), f"llm:{p.name}{key_suffix}")
        self._unflushed[k] = self._unflushed.get(k, 0) + amount

    def flush(self) -> None:
        """Write this run's counts to the usage table."""
        pending, self._unflushed = self._unflushed, {}
        for (day, key), amount in pending.items():
            try:
                self.store.add_usage(day, key, amount)
            except Exception as exc:
                log.warning("model usage could not be saved: %s", describe_error(exc))

    def close(self) -> None:
        self.flush()
        if self._owns_client:
            self.client.close()

    def remaining(self) -> float:
        if self.deadline is None:
            self.deadline = time.monotonic() + self._budget_seconds
        return self.deadline - time.monotonic()

    def available(self, exclude: set[str] | frozenset[str] = frozenset()) -> bool:
        return self.remaining() > 5 and any(
            p.name not in self.parked and p.name not in exclude for p in self.config.providers)

    # ---- calls ----

    def _park(self, p: ProviderConfig, scope: str, why: str) -> None:
        self.parked[p.name] = scope
        if scope == "day":
            self._count(p, ":out", 1)
        log.warning("model provider=%s parked for the %s: %s", p.name, "day" if scope == "day" else "run", why)

    def complete(self, system: str, user: str, exclude: set[str] | frozenset[str] = frozenset()) -> tuple[str, ProviderConfig]:
        """The first usable answer, and the provider that gave it. Raises AllProvidersOut."""
        for p in self.config.providers:
            if p.name in self.parked or p.name in exclude:
                continue
            if self.used_today[p.name] >= self.quota[p.name]:
                self._park(p, "day", "daily request limit in config reached")
                continue
            timeout = min(self.config.timeout_seconds, self.remaining())
            if timeout < 5:
                break
            self.calls[p.name] += 1
            self.used_today[p.name] += 1
            self._count(p)
            try:
                return CALLERS[p.kind](self.client, p, self.keys[p.name], system, user, timeout), p
            except QuotaError as exc:
                self._park(p, "day" if exc.daily else "run", str(exc))
            except ProviderFailed as exc:
                self._failed(p, str(exc), fatal=str(exc).startswith("key refused"))
            except httpx.HTTPError as exc:
                self._failed(p, describe_error(exc), fatal=False)
        raise AllProvidersOut()

    def _failed(self, p: ProviderConfig, why: str, fatal: bool) -> None:
        self.failures[p.name] += 1
        if fatal or self.failures[p.name] >= FAILURES_BEFORE_PARKING:
            self._park(p, "run", why)
        else:
            log.warning("model provider=%s call failed: %s", p.name, why)

    def report_bad_answer(self, p: ProviderConfig) -> None:
        """The answer could not be used (not JSON, wrong shape)."""
        self._failed(p, "answer not usable", fatal=False)
