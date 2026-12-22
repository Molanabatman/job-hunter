"""A store that lives in one JSON file on this machine.

It is the in-memory store (MemoryStore) with load and save. The home worker's pilot uses it
(collector/home.py --pilot): rounds run minutes apart in separate processes, and each one
must remember what the earlier ones saw, without writing to the database.

The file holds public job posts and counts. It is written under private/ and never committed.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from collector.pipeline.store import MemoryStore
from collector.text import parse_time

RUNS_KEPT = 400


def _encode(value: Any) -> Any:
    if isinstance(value, datetime):
        return {"$time": value.isoformat()}
    if isinstance(value, dict):
        return {str(k): _encode(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [_encode(v) for v in value]
    return value


def _decode(value: Any) -> Any:
    if isinstance(value, dict):
        if set(value) == {"$time"}:
            return parse_time(value["$time"])
        return {k: _decode(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_decode(v) for v in value]
    return value


class LocalStore(MemoryStore):
    def __init__(self, path: Path, settings: dict[str, Any] | None = None) -> None:
        super().__init__(settings)
        self.path = path
        self.load()

    def load(self) -> None:
        """Read the file. A missing file is an empty store; a damaged one is set aside
        (renamed with ".bad") so a round never stops on it and nothing is silently lost."""
        if not self.path.exists():
            return
        try:
            raw = _decode(json.loads(self.path.read_text(encoding="utf-8")))
            self.sources = dict(raw.get("sources") or {})
            self.seen = set(raw.get("seen") or [])
            self.jobs = list(raw.get("jobs") or [])
            self.runs = list(raw.get("runs") or [])
            self.usage_rows = {(day, key): float(amount) for day, key, amount in raw.get("usage") or []}
            self.boards = {(b["ats"], b["slug"]): b for b in raw.get("boards") or []}
            self._settings.update(raw.get("settings") or {})
        except (OSError, ValueError, TypeError, AttributeError):
            self.path.replace(self.path.with_suffix(self.path.suffix + ".bad"))
            MemoryStore.__init__(self, self._settings)

    def save(self) -> None:
        data = {
            "sources": self.sources,
            "seen": sorted(self.seen),
            "jobs": self.jobs,
            "runs": self.runs[-RUNS_KEPT:],
            "usage": [[day, key, amount] for (day, key), amount in sorted(self.usage_rows.items())],
            "settings": self._settings,
            "boards": list(self.boards.values()),
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text(json.dumps(_encode(data)), encoding="utf-8")
        tmp.replace(self.path)
