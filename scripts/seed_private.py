"""Seed the private content: email templates, signature, sender name and blocklist.

    python scripts/seed_private.py

Reads the git-ignored private/templates.yaml and private/blocklist.yaml and
writes them to Supabase. Templates are seeded only when templates.yaml says
`approved: true`: the owner approves the wording first. The blocklist is seeded
either way. Prints counts only.
"""

from __future__ import annotations

import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from collector.config import load_dotenv  # noqa: E402
from collector.db import Supabase  # noqa: E402

PRIVATE = ROOT / "private"
TRACKS = {
    "ai_llm", "backend", "fullstack", "mern", "frontend",
    "automation", "ai_automation", "computer_vision", "seo_web",
}


def load_templates(path: Path) -> dict:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    templates = data.get("templates") or {}
    missing = TRACKS - set(templates)
    extra = set(templates) - TRACKS
    if missing or extra:
        raise SystemExit(f"templates.yaml: missing tracks {sorted(missing)}, unknown tracks {sorted(extra)}")
    cv_dir = ROOT / "cvs"
    for track, t in templates.items():
        for field in ("label", "subject", "body", "cv_file"):
            if not t.get(field):
                raise SystemExit(f"templates.yaml: {track} has no {field}")
        if "{greeting}" not in t["body"]:
            raise SystemExit(f"templates.yaml: {track} body has no {{greeting}}")
        if not (cv_dir / t["cv_file"]).exists():
            raise SystemExit(f"templates.yaml: {track} names a CV file that is not in cvs/")
    if not data.get("signature") or not data.get("sender_name"):
        raise SystemExit("templates.yaml: signature and sender_name are required")
    return data


def blocklist_rows(path: Path) -> list[dict]:
    blocklist = yaml.safe_load(path.read_text(encoding="utf-8")) or {} if path.exists() else {}
    rows = []
    for kind in ("company", "domain", "email"):
        for value in blocklist.get(kind) or []:
            value = str(value).strip()
            if value:
                rows.append({"kind": kind, "value": value if kind == "company" else value.lower()})
    return rows


def main() -> int:
    """The blocklist is seeded at once (the spec puts the current employer on it from day
    one). Templates, signature and sender name wait for `approved: true`."""
    load_dotenv()
    data = load_templates(PRIVATE / "templates.yaml")
    approved = data.get("approved") is True
    block_rows = blocklist_rows(PRIVATE / "blocklist.yaml")

    db = Supabase.from_env()
    try:
        if block_rows:
            db.insert("blocklist", block_rows, on_conflict="kind,value", duplicates="ignore")
        if approved:
            rows = [
                {"track": track, "label": t["label"], "subject": t["subject"], "body": t["body"], "cv_file": t["cv_file"]}
                for track, t in data["templates"].items()
            ]
            db.insert("templates", rows, on_conflict="track", duplicates="merge")
            db.insert(
                "settings",
                [
                    {"key": "signature", "value": data["signature"].strip()},
                    {"key": "sender_name", "value": data["sender_name"].strip()},
                ],
                on_conflict="key",
                duplicates="merge",
            )
    finally:
        db.close()
    print(f"seeded: {len(block_rows)} blocklist entries")
    if approved:
        print(f"seeded: {len(data['templates'])} templates, signature and sender name")
    else:
        print("templates.yaml is not marked approved: true. Templates, signature and sender name not seeded.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
