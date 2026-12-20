"""Phone alerts through ntfy: the message ntfy receives, errors, the environment. No network."""

from __future__ import annotations

import json

import httpx
import pytest

from collector.alerts import AlertError, Ntfy
from collector.log import describe_error

TOPIC = "made-up-topic-for-tests"


def capture(status: int = 200):
    sent: list[tuple[str, dict]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append((str(request.url), json.loads(request.content)))
        return httpx.Response(status, json={"id": "m1"})

    return sent, httpx.Client(transport=httpx.MockTransport(handler))


def test_the_alert_ntfy_receives():
    sent, client = capture()
    Ntfy(TOPIC).publish(client, "Booking site for a studio", "Line one\n\n  Line   two  ",
                        click="https://dash.example.com/projects", tags=["briefcase"], priority=4)
    url, body = sent[0]
    assert url == "https://ntfy.sh"
    assert body == {"topic": TOPIC, "title": "Booking site for a studio", "message": "Line one\nLine two",
                    "priority": 4, "click": "https://dash.example.com/projects", "tags": ["briefcase"]}


def test_long_text_is_cut_and_priority_kept_in_range():
    sent, client = capture()
    Ntfy(TOPIC).publish(client, "t" * 500, "m" * 5000, priority=9)
    body = sent[0][1]
    assert len(body["title"]) == 120 and body["title"].endswith("…")
    assert len(body["message"]) == 900 and body["message"].endswith("…")
    assert body["priority"] == 5
    assert "click" not in body and "tags" not in body


def test_an_empty_message_is_still_sent():
    sent, client = capture()
    Ntfy(TOPIC).publish(client, "Title", "")
    assert sent[0][1]["message"] == " "


def test_a_refused_alert_raises_with_the_status_only():
    _sent, client = capture(status=429)
    with pytest.raises(AlertError) as err:
        Ntfy(TOPIC).publish(client, "Secret title", "Secret text")
    assert describe_error(err.value) == "AlertError status=429"
    assert TOPIC not in str(err.value) and "Secret" not in str(err.value)


def test_a_network_error_raises_an_alert_error():
    def broken(request):
        raise httpx.ConnectError("no route", request=request)

    client = httpx.Client(transport=httpx.MockTransport(broken))
    with pytest.raises(AlertError) as err:
        Ntfy(TOPIC).publish(client, "t", "m")
    assert TOPIC not in str(err.value)


def test_from_env(monkeypatch):
    monkeypatch.delenv("NTFY_TOPIC", raising=False)
    monkeypatch.delenv("NTFY_SERVER", raising=False)
    assert Ntfy.from_env() is None
    monkeypatch.setenv("NTFY_TOPIC", f"  {TOPIC} ")
    assert Ntfy.from_env() == Ntfy(TOPIC)
    monkeypatch.setenv("NTFY_SERVER", "https://ntfy.example.com/")
    assert Ntfy.from_env().server == "https://ntfy.example.com"
