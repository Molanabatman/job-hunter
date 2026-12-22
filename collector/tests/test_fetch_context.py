"""FetchContext.get with a size limit: the body is read in pieces and dropped when too big.
No network: a mock transport."""

from __future__ import annotations

import gzip
import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from collector.sources.base import FetchContext, ResponseTooLarge, SourceTimeout

NOW = datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc)


def context(handler, limit: int | None, seconds: float = 30.0) -> FetchContext:
    ctx = FetchContext(httpx.Client(transport=httpx.MockTransport(handler)), NOW, NOW - timedelta(hours=1), None, seconds)
    ctx.max_response_bytes = limit
    return ctx


def test_a_body_inside_the_limit_reads_like_any_other():
    body = {"jobs": [{"title": "Ingénieur backend", "n": n} for n in range(50)]}
    ctx = context(lambda request: httpx.Response(200, json=body), limit=100_000)
    assert ctx.get_json("https://example.com/board") == body
    assert "Ingénieur backend" in ctx.get_text("https://example.com/board")      # the charset survives
    assert ctx.requests == 2


def test_a_compressed_body_is_measured_after_decompression():
    text = json.dumps({"pad": "x" * 200_000})
    packed = gzip.compress(text.encode())
    assert len(packed) < 5_000

    def handler(request):
        return httpx.Response(200, content=packed, headers={"content-encoding": "gzip", "content-type": "application/json"})

    assert context(handler, limit=500_000).get_json("https://example.com/b")["pad"] == "x" * 200_000
    with pytest.raises(ResponseTooLarge):
        context(handler, limit=50_000).get("https://example.com/b")


def test_a_body_past_the_limit_is_dropped_by_its_declared_or_its_real_size():
    big = b"x" * 300_000
    with pytest.raises(ResponseTooLarge):
        context(lambda request: httpx.Response(200, content=big), limit=100_000).get("https://example.com/b")

    def unsized():
        yield b"x" * 150_000
        yield b"x" * 150_000

    with pytest.raises(ResponseTooLarge):
        context(lambda request: httpx.Response(200, content=unsized()), limit=100_000).get("https://example.com/b")


def test_errors_and_throttling_behave_as_without_a_limit():
    ctx = context(lambda request: httpx.Response(404, text="gone"), limit=100_000)
    with pytest.raises(httpx.HTTPStatusError) as caught:
        ctx.get("https://example.com/b")
    assert caught.value.response.status_code == 404 and ctx.throttle is None
    ctx = context(lambda request: httpx.Response(429), limit=100_000)
    with pytest.raises(httpx.HTTPStatusError):
        ctx.get("https://example.com/b")
    assert ctx.throttle is not None


def test_a_body_that_keeps_coming_stops_at_the_deadline():
    ctx = context(lambda request: httpx.Response(200, content=(b"x" * 10 for _ in range(1000))), limit=10_000_000, seconds=5)

    def slow():
        ctx.deadline = 0.0           # the source's time ran out while the body was arriving
        yield b"x" * 10
        yield b"x" * 10

    ctx.client = httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(200, content=slow())))
    with pytest.raises(SourceTimeout):
        ctx.get("https://example.com/b")


def test_without_a_limit_nothing_changes():
    ctx = context(lambda request: httpx.Response(200, content=b"x" * 300_000), limit=None)
    assert len(ctx.get("https://example.com/b").content) == 300_000
