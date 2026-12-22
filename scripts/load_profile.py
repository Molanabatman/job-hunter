"""Check the owner's profile file, load it, and score the saved jobs again.

    .venv/Scripts/python scripts/load_profile.py            # check, load, score the new jobs again
    .venv/Scripts/python scripts/load_profile.py --check    # check only, nothing written

Reads the git-ignored private/profile.yaml (format: config/profile.example.yaml) and writes
it to the settings row "profile" (needs migration 13). The collector reads that row on each
run. Jobs already saved with status "new" get their fit score worked out again from the
skills stored with them, with no AI model. Prints counts only, never the profile.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from collector.config import load_dotenv  # noqa: E402
from collector.pipeline.fit import PROFILE_KEY, Profile, ProfileFileError, fit, profile_setting  # noqa: E402

DEFAULT = ROOT / "private" / "profile.yaml"
PAGE = 1000


def read_file(path: Path) -> dict[str, Any]:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except OSError:
        raise ProfileFileError(f"cannot read {path.name}: copy config/profile.example.yaml to private/profile.yaml") from None
    except yaml.YAMLError:
        raise ProfileFileError("the file is not valid YAML") from None
    return profile_setting(data)


def rescore(db: Any, profile: Profile) -> tuple[int, int]:
    """(jobs looked at, jobs changed): the fit of every new job that has skills stored."""
    seen = changed = 0
    last = ""
    while True:
        rows = db.select("jobs", {
            "select": "id,skills,min_years,fit,fit_missing", "status": "eq.new", "skills": "not.is.null",
            "id": f"gt.{last}" if last else "not.is.null", "order": "id.asc", "limit": str(PAGE),
        })
        for row in rows:
            seen += 1
            score, missing = fit(profile, row.get("skills") or [], row.get("min_years"))
            if score != row.get("fit") or missing != (row.get("fit_missing") or []):
                db.update("jobs", {"id": f"eq.{row['id']}"}, {"fit": score, "fit_missing": missing})
                changed += 1
        if len(rows) < PAGE:
            return seen, changed
        last = rows[-1]["id"]


def main(argv: list[str] | None = None, db: Any = None) -> int:
    parser = argparse.ArgumentParser(prog="load_profile")
    parser.add_argument("--check", action="store_true", help="check the file only")
    parser.add_argument("--file", type=Path, default=DEFAULT)
    args = parser.parse_args(argv)

    try:
        value = read_file(args.file)
    except ProfileFileError as exc:
        print(f"profile file: {exc}")
        return 1
    print(f"profile file ok: {len(value['skills'])} skills")
    if args.check:
        return 0

    own = db is None
    if own:
        load_dotenv()
        from collector.db import Supabase

        db = Supabase.from_env()
    try:
        db.insert("settings", {"key": PROFILE_KEY, "value": value}, on_conflict="key", duplicates="merge")
        seen, changed = rescore(db, Profile.from_setting(value))
    finally:
        if own:
            db.close()
    print(f"loaded. jobs scored again: {changed} changed of {seen}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
