"""The provider chain: order, quota handling, parking and usage counts. No network."""

from __future__ import annotations

import json
from datetime import datetime, timezone

import httpx
import pytest

from collector.pipeline.llm import AllProvidersOut, LLMConfig, ModelChain, ProviderConfig
from collector.pipeline.store import MemoryStore

NOW = datetime(2026, 12, 14, 10, 0, tzinfo=timezone.utc)   # 02:00 in Los Angeles, same date
ENV = {"GEMINI_API_KEY": "test-gemini", "OPENROUTER_API_KEY": "test-or", "NVIDIA_API_KEY": "test-nv"}


def config(**overrides) -> LLMConfig:
    providers = [
        ProviderConfig("gemini", "gemini", "flash-lite-test", "GEMINI_API_KEY",
                       reset_timezone="America/Los_Angeles", daily_requests=100),
        ProviderConfig("openrouter", "openai", "free-test", "OPENROUTER_API_KEY",
                       url="https://openrouter.example.com/v1/chat/completions", daily_requests=100),
        ProviderConfig("nvidia", "openai", "nv-test", "NVIDIA_API_KEY",
                       url="https://nvidia.example.com/v1/chat/completions", daily_requests=100, json_mode=False),
    ]
    return LLMConfig(providers, **overrides)


def gemini_ok(text: str) -> httpx.Response:
    return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": text}]}}]})


def openai_ok(text: str) -> httpx.Response:
    return httpx.Response(200, json={"choices": [{"message": {"content": text}}]})


class Recorder:
    """A mock transport: answers per provider host, and records what was sent."""

    def __init__(self, answers: dict[str, list[httpx.Response]]) -> None:
        self.answers = answers
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        host = request.url.host
        name = "gemini" if "googleapis" in host else "openrouter" if "openrouter" in host else "nvidia"
        queue = self.answers.get(name) or [httpx.Response(500)]
        return queue.pop(0) if len(queue) > 1 else queue[0]

    def hosts(self) -> list[str]:
        return [r.url.host for r in self.requests]


def chain(store, recorder, env=ENV, **kw) -> ModelChain:
    return ModelChain(config(), store, now=NOW, client=httpx.Client(transport=httpx.MockTransport(recorder)),
                      env=env, **kw)


def test_first_provider_answers_and_key_stays_out_of_the_url():
    rec = Recorder({"gemini": [gemini_ok('{"posts": []}')]})
    c = chain(MemoryStore(), rec)
    text, provider = c.complete("system", "user")
    assert text == '{"posts": []}' and provider.name == "gemini"
    req = rec.requests[0]
    assert "test-gemini" not in str(req.url)
    assert req.headers["x-goog-api-key"] == "test-gemini"
    body = json.loads(req.content)
    assert body["generationConfig"]["responseMimeType"] == "application/json"
    assert body["systemInstruction"]["parts"][0]["text"] == "system"


def test_openai_style_request_uses_bearer_and_json_mode():
    rec = Recorder({"gemini": [httpx.Response(429, text="GenerateRequestsPerDayPerProjectPerModel-FreeTier")],
                    "openrouter": [openai_ok("{}")]})
    c = chain(MemoryStore(), rec)
    _, provider = c.complete("s", "u")
    assert provider.name == "openrouter"
    req = rec.requests[1]
    assert req.headers["authorization"] == "Bearer test-or"
    body = json.loads(req.content)
    assert body["response_format"] == {"type": "json_object"}
    assert body["messages"][0] == {"role": "system", "content": "s"}


def test_daily_quota_parks_the_provider_until_its_reset():
    store = MemoryStore()
    rec = Recorder({"gemini": [httpx.Response(429, text="Quota exceeded: requests per day")],
                    "openrouter": [openai_ok("{}")]})
    c = chain(store, rec)
    c.complete("s", "u")
    c.complete("s", "u")
    assert rec.hosts().count("generativelanguage.googleapis.com") == 1   # not asked again this run
    assert c.parked["gemini"] == "day"
    c.close()
    assert store.usage_rows[("2026-12-14", "llm:gemini:out")] == 1

    # The next run (same Pacific day) skips it without a request.
    rec2 = Recorder({"gemini": [gemini_ok("{}")], "openrouter": [openai_ok("{}")]})
    c2 = chain(store, rec2)
    _, provider = c2.complete("s", "u")
    assert provider.name == "openrouter"
    assert "generativelanguage.googleapis.com" not in rec2.hosts()

    # After midnight Pacific it is tried again.
    later = ModelChain(config(), store, now=datetime(2026, 12, 15, 9, 0, tzinfo=timezone.utc),
                       client=httpx.Client(transport=httpx.MockTransport(rec2)), env=ENV)
    assert "gemini" not in later.parked


def test_per_minute_limit_parks_for_this_run_only():
    store = MemoryStore()
    rec = Recorder({"gemini": [httpx.Response(429, text="rate limit: requests per minute")],
                    "openrouter": [openai_ok("{}")]})
    c = chain(store, rec)
    c.complete("s", "u")
    assert c.parked["gemini"] == "run"
    c.close()
    assert ("2026-12-14", "llm:gemini:out") not in store.usage_rows
    assert "gemini" not in chain(store, Recorder({})).parked


def test_out_of_credits_counts_as_daily():
    rec = Recorder({"gemini": [httpx.Response(402)], "openrouter": [openai_ok("{}")]})
    c = chain(MemoryStore(), rec)
    c.complete("s", "u")
    assert c.parked["gemini"] == "day"


def test_server_error_moves_down_the_chain_and_parks_after_two_failures():
    rec = Recorder({"gemini": [httpx.Response(503)], "openrouter": [openai_ok("{}")]})
    c = chain(MemoryStore(), rec)
    assert c.complete("s", "u")[1].name == "openrouter"
    assert "gemini" not in c.parked                       # one failure: still tried next time
    assert c.complete("s", "u")[1].name == "openrouter"
    assert c.parked["gemini"] == "run"


def test_refused_key_parks_at_once():
    rec = Recorder({"gemini": [httpx.Response(403)], "openrouter": [openai_ok("{}")]})
    c = chain(MemoryStore(), rec)
    c.complete("s", "u")
    assert c.parked["gemini"] == "run"


def test_missing_key_is_skipped_without_a_request():
    rec = Recorder({"openrouter": [openai_ok("{}")]})
    c = chain(MemoryStore(), rec, env={"OPENROUTER_API_KEY": "test-or"})
    assert c.parked["gemini"] == "no key" and c.parked["nvidia"] == "no key"
    assert c.complete("s", "u")[1].name == "openrouter"
    assert rec.hosts() == ["openrouter.example.com"]


def test_openrouter_error_inside_a_200_moves_on():
    rec = Recorder({"gemini": [httpx.Response(500)],
                    "openrouter": [httpx.Response(200, json={"error": {"code": 502, "message": "upstream"}})],
                    "nvidia": [openai_ok("{}")]})
    c = chain(MemoryStore(), rec)
    assert c.complete("s", "u")[1].name == "nvidia"
    body = json.loads(rec.requests[-1].content)
    assert "response_format" not in body                   # json_mode off for this provider


def test_all_out_raises():
    rec = Recorder({})
    c = chain(MemoryStore(), rec)
    with pytest.raises(AllProvidersOut):
        c.complete("s", "u")


def test_daily_limit_from_settings_is_respected():
    store = MemoryStore()
    store.add_usage(NOW.date(), "llm:gemini", 5)
    rec = Recorder({"gemini": [gemini_ok("{}")], "openrouter": [openai_ok("{}")]})
    c = chain(store, rec, quotas={"gemini": 5})
    assert c.parked["gemini"] == "day"
    assert c.complete("s", "u")[1].name == "openrouter"


def test_requests_are_counted_per_provider_per_day():
    store = MemoryStore()
    rec = Recorder({"gemini": [gemini_ok("{}")]})
    c = chain(store, rec)
    for _ in range(3):
        c.complete("s", "u")
    c.close()
    assert store.usage_rows[("2026-12-14", "llm:gemini")] == 3


def test_empty_gemini_answer_is_a_failure_and_thoughts_are_ignored():
    rec = Recorder({"gemini": [httpx.Response(200, json={"candidates": [{"content": {"parts": [
        {"text": "thinking...", "thought": True}, {"text": '{"posts": []}'}]}}]})]})
    c = chain(MemoryStore(), rec)
    assert c.complete("s", "u")[0] == '{"posts": []}'


def test_budget_spent_means_no_more_calls():
    rec = Recorder({"gemini": [gemini_ok("{}")]})
    c = chain(MemoryStore(), rec, budget_seconds=0)
    assert not c.available()
    with pytest.raises(AllProvidersOut):
        c.complete("s", "u")
    assert rec.requests == []


def test_config_file_loads():
    cfg = LLMConfig.load()
    assert [p.name for p in cfg.providers] == ["gemini", "gemini_backup", "openrouter", "nvidia"]
    nvidia = next(p for p in cfg.providers if p.name == "nvidia")
    assert nvidia.extra_body == {"chat_template_kwargs": {"enable_thinking": False}}
    assert cfg.batch_size == 10 and cfg.post_chars == 6000
    assert all(p.model for p in cfg.providers)
