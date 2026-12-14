"""M4: point the Supabase clock at this repo and show what the clock has done.

    python scripts/setup_clock.py           set settings.github_repo from the git remote, then report
    python scripts/setup_clock.py --status  report only

The GitHub token is not handled here: the owner adds it as the Vault secret
'github_pat' in the Supabase dashboard. Prints booleans, times and status codes only.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from collector.config import load_dotenv  # noqa: E402
from collector.db import Supabase  # noqa: E402


def repo_from_git() -> str:
    url = subprocess.run(["git", "remote", "get-url", "origin"], cwd=ROOT, capture_output=True,
                         text=True, check=True).stdout.strip()
    m = re.search(r"github\.com[:/]([^/]+/[^/]+?)(?:\.git)?$", url)
    if not m:
        raise SystemExit("origin is not a GitHub repository")
    return m.group(1)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--status", action="store_true", help="report only")
    args = parser.parse_args(argv)
    load_dotenv()
    db = Supabase.from_env()
    if not args.status:
        db.insert("settings", {"key": "github_repo", "value": repo_from_git()},
                  on_conflict="key", duplicates="merge")
        print("settings.github_repo set from the git remote")
    status = db.rpc("clock_status") or {}
    print(f"token in Vault: {'yes' if status.get('has_token') else 'NO'}")
    print(f"repo setting:   {'yes' if status.get('has_repo') else 'NO'}")
    print("last cron runs:")
    for r in status.get("cron_runs") or []:
        print(f"  {r.get('at')}  {r.get('status')}")
    print("last GitHub answers (204 = workflow started):")
    for r in status.get("github_answers") or []:
        print(f"  {r.get('at')}  {r.get('status')}{'  (request failed)' if r.get('failed') else ''}")
    runs = db.select("runs", {"select": "started_at,trigger", "order": "started_at.desc", "limit": "8"})
    print("last collector runs:")
    for r in runs:
        print(f"  {r['started_at']}  {r['trigger']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
