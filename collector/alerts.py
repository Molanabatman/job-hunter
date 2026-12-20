"""Phone alerts through ntfy (SCOPE.md section 3, "Phone alerts").

ntfy is a free push app. The collector publishes to one topic; the owner's phone
subscribes to it. Anyone who knows the topic name can read it, so the name is a long
random secret (env NTFY_TOPIC), kept with the other secrets and never logged.

An alert holds a lead's title, its source and a link to the dashboard, and nothing
about the owner. Checked on 20 Dec 2026: ntfy.sh lets an anonymous sender publish
250 messages a day per IP address and keeps each message for 12 hours.

Publishing uses ntfy's JSON form (POST to the server root), so titles in any
language travel as UTF-8. Errors are reported as a type and an HTTP status only.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass

import httpx

from collector.log import describe_error

log = logging.getLogger("collector.alerts")

DEFAULT_SERVER = "https://ntfy.sh"
TITLE_LIMIT = 120
MESSAGE_LIMIT = 900


class AlertError(Exception):
    """An alert was not accepted. The message never holds the topic or the text."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code      # read by describe_error


@dataclass
class Ntfy:
    topic: str
    server: str = DEFAULT_SERVER
    timeout: float = 15.0

    @classmethod
    def from_env(cls) -> "Ntfy | None":
        """The configured sender, or None when NTFY_TOPIC is not set (alerts are then skipped)."""
        topic = os.environ.get("NTFY_TOPIC", "").strip()
        if not topic:
            return None
        server = os.environ.get("NTFY_SERVER", "").strip() or DEFAULT_SERVER
        return cls(topic=topic, server=server.rstrip("/"))

    def publish(
        self,
        client: httpx.Client,
        title: str,
        message: str,
        *,
        click: str | None = None,
        tags: list[str] | None = None,
        priority: int = 3,
    ) -> None:
        """Send one alert. Raises AlertError when ntfy does not accept it."""
        body: dict[str, object] = {
            "topic": self.topic,
            "title": _cut(title, TITLE_LIMIT),
            "message": _cut_lines(message, MESSAGE_LIMIT) or " ",
            "priority": max(1, min(5, int(priority))),
        }
        if click:
            body["click"] = click
        if tags:
            body["tags"] = tags
        try:
            response = client.post(self.server, json=body, timeout=self.timeout)
        except httpx.HTTPError as exc:
            raise AlertError(describe_error(exc)) from None
        if not response.is_success:
            raise AlertError("ntfy refused the alert", status_code=response.status_code)


def _cut(text: str, limit: int) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _cut_lines(text: str, limit: int) -> str:
    """Like _cut, but keeps the line breaks (the daily summary is a short list)."""
    lines = [" ".join(line.split()) for line in (text or "").splitlines()]
    text = "\n".join(line for line in lines if line)
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"
