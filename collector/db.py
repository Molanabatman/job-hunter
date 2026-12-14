"""Supabase over HTTPS: the REST API (PostgREST) and Storage, with the secret key.

The collector never opens a direct Postgres connection (free-plan direct
connections are IPv6-only, which GitHub's runners lack).

Log safety: errors carry the HTTP status and PostgREST's error code only.
PostgREST error messages and details can quote row values (post text,
addresses), so they are never kept.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

import httpx

from collector.config import require


class SupabaseError(Exception):
    def __init__(self, status: int, code: str | None) -> None:
        super().__init__(f"Supabase request failed: status={status} code={code}")
        self.status_code = status  # collector.log.describe_error reports this
        self.code = code


def _check(response: httpx.Response) -> httpx.Response:
    if response.is_success:
        return response
    code = None
    try:
        body = response.json()
        if isinstance(body, dict):
            code = str(body.get("code") or body.get("error") or "")[:40] or None
    except ValueError:
        pass
    raise SupabaseError(response.status_code, code)


class Supabase:
    def __init__(self, url: str, key: str, timeout: float = 30.0) -> None:
        self.base = url.rstrip("/")
        self.client = httpx.Client(
            timeout=timeout,
            headers={"apikey": key, "Authorization": f"Bearer {key}"},
        )

    @classmethod
    def from_env(cls) -> "Supabase":
        return cls(require("SUPABASE_URL"), require("SUPABASE_SERVICE_ROLE_KEY"))

    def close(self) -> None:
        self.client.close()

    # ---- REST (PostgREST) ----

    def select(self, table: str, params: dict[str, str] | None = None) -> list[dict[str, Any]]:
        r = _check(self.client.get(f"{self.base}/rest/v1/{table}", params=params or {}))
        return r.json()

    def insert(
        self,
        table: str,
        rows: list[dict[str, Any]] | dict[str, Any],
        *,
        on_conflict: str | None = None,
        duplicates: str | None = None,   # None, "ignore" or "merge"
        returning: bool = False,
        select: str | None = None,       # columns to return (with returning=True)
    ) -> list[dict[str, Any]]:
        prefer = ["return=representation" if returning else "return=minimal"]
        if duplicates:
            prefer.append(f"resolution={duplicates}-duplicates")
        params = {"on_conflict": on_conflict} if on_conflict else {}
        if returning and select:
            params["select"] = select
        r = _check(self.client.post(
            f"{self.base}/rest/v1/{table}", params=params, json=rows,
            headers={"Prefer": ",".join(prefer)},
        ))
        return r.json() if returning else []

    def update(
        self, table: str, filters: dict[str, str], values: dict[str, Any], *, returning: bool = False
    ) -> list[dict[str, Any]]:
        """filters use PostgREST syntax, e.g. {"id": "eq.hn"}."""
        r = _check(self.client.patch(
            f"{self.base}/rest/v1/{table}", params=filters, json=values,
            headers={"Prefer": "return=representation" if returning else "return=minimal"},
        ))
        return r.json() if returning else []

    def delete(self, table: str, filters: dict[str, str]) -> None:
        if not filters:
            raise ValueError("refusing to delete without a filter")
        _check(self.client.delete(f"{self.base}/rest/v1/{table}", params=filters))

    def rpc(self, function: str, args: dict[str, Any] | None = None) -> Any:
        r = _check(self.client.post(f"{self.base}/rest/v1/rpc/{function}", json=args or {}))
        return r.json() if r.content else None

    # ---- Storage ----

    def upload(self, bucket: str, path: str, data: bytes, content_type: str) -> None:
        _check(self.client.post(
            f"{self.base}/storage/v1/object/{bucket}/{quote(path)}", content=data,
            headers={"Content-Type": content_type, "x-upsert": "true"},
        ))

    def download(self, bucket: str, path: str) -> bytes:
        return _check(self.client.get(f"{self.base}/storage/v1/object/{bucket}/{quote(path)}")).content
