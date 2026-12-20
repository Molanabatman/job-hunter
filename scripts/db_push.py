"""Apply the migrations in supabase/migrations to the Supabase database.

    python scripts/db_push.py [--dry-run]

Uses SUPABASE_DB_URL from .env (the "Session pooler" connection string, which
works over IPv4). The connection string holds the database password, so it is
masked in everything this script prints.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from collector.config import load_dotenv, require  # noqa: E402


def mask(text: str, url: str) -> str:
    secret_parts = [url]
    password = urlsplit(url).password
    if password:
        secret_parts.append(password)
    for part in secret_parts:
        text = text.replace(part, "***")
    return text


def main(argv: list[str]) -> int:
    load_dotenv()
    url = require("SUPABASE_DB_URL")
    cli = shutil.which("supabase") or shutil.which("supabase.exe")
    # On Windows npx is npx.cmd, which subprocess finds only by its full path.
    npx = shutil.which("npx") or "npx"
    command = [cli, "db", "push", "--db-url", url, "--yes"] if cli else [npx, "-y", "supabase", "db", "push", "--db-url", url, "--yes"]
    if "--dry-run" in argv:
        command.append("--dry-run")
    result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, input="y\n", timeout=300)
    print(mask(result.stdout, url))
    print(mask(result.stderr, url), file=sys.stderr)
    return result.returncode


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
