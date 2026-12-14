"""The M1 check: the tables exist, only the secret key can read them, and a CV
downloads with the secret key but is refused without it.

    python scripts/check_m1.py

If SUPABASE_PUBLISHABLE_KEY is in .env, the public key is tried too (it must be
refused). Prints PASS/FAIL lines with status codes only.
"""

from __future__ import annotations

import sys
from pathlib import Path
from urllib.parse import quote

import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from collector.config import load_dotenv, optional, require  # noqa: E402

TABLES = [
    "sources", "runs", "seen", "jobs", "drafts", "templates", "blocklist",
    "ats_boards", "settings", "usage", "login_attempts",
]


def main() -> int:
    load_dotenv()
    base = require("SUPABASE_URL").rstrip("/")
    secret = require("SUPABASE_SERVICE_ROLE_KEY")
    public = optional("SUPABASE_PUBLISHABLE_KEY")
    results: list[tuple[bool, str]] = []

    def check(ok: bool, label: str) -> None:
        results.append((ok, label))
        print(("PASS " if ok else "FAIL ") + label)

    with httpx.Client(timeout=30) as http:
        def get(path: str, key: str | None) -> httpx.Response:
            headers = {"apikey": key, "Authorization": f"Bearer {key}"} if key else {}
            return http.get(f"{base}{path}", headers=headers)

        for table in TABLES:
            r = get(f"/rest/v1/{table}?select=*&limit=1", secret)
            check(r.status_code == 200, f"table {table}: secret key reads it (status {r.status_code})")
        r = get("/rest/v1/jobs?select=*&limit=1", None)
        check(r.status_code in (401, 403), f"table jobs: no key is refused (status {r.status_code})")
        if public:
            for table in ("jobs", "drafts", "settings"):
                r = get(f"/rest/v1/{table}?select=*&limit=1", public)
                check(r.status_code in (401, 403), f"table {table}: publishable key is refused (status {r.status_code})")
        r = http.post(f"{base}/rest/v1/rpc/filter_unseen", json={"p_keys": ["check:1"]},
                      headers={"apikey": secret, "Authorization": f"Bearer {secret}"})
        check(r.status_code == 200, f"function filter_unseen: callable with secret key (status {r.status_code})")

        # Storage: list the bucket with the secret key, download one CV, then try without a key.
        r = http.post(f"{base}/storage/v1/object/list/cvs", json={"prefix": "", "limit": 100},
                      headers={"apikey": secret, "Authorization": f"Bearer {secret}"})
        names = [o["name"] for o in r.json()] if r.status_code == 200 else []
        pdfs = [n for n in names if n.lower().endswith(".pdf")]
        check(len(pdfs) > 0, f"bucket cvs: {len(pdfs)} PDFs listed with secret key (status {r.status_code})")
        if pdfs:
            path = f"/storage/v1/object/cvs/{quote(pdfs[0])}"
            r = get(path, secret)
            check(r.status_code == 200 and r.content[:5] == b"%PDF-",
                  f"CV download with secret key works (status {r.status_code}, {len(r.content)} bytes)")
            r = get(path, None)
            check(r.status_code >= 400, f"CV download without a key is refused (status {r.status_code})")
            r = http.get(f"{base}/storage/v1/object/public/cvs/{quote(pdfs[0])}")
            check(r.status_code >= 400, f"CV public link is refused (status {r.status_code})")
            if public:
                r = get(path, public)
                check(r.status_code >= 400, f"CV download with publishable key is refused (status {r.status_code})")

    failed = sum(1 for ok, _ in results if not ok)
    print(f"\n{len(results) - failed} passed, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
