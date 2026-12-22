"""Add the company boards of an open public list to the ats_boards table.

    .venv/Scripts/python scripts/import_boards.py --dry-run         # download, check, print counts; write nothing
    .venv/Scripts/python scripts/import_boards.py --local FILE      # into a local store file (the laptop pilot)
    .venv/Scripts/python scripts/import_boards.py                   # into the database (needs migration 11)

    --systems greenhouse,ashby     only these board systems (default: all the collector has a client for)
    --limit 500                    at most this many new boards per system (for a small first step)
    --spread-hours 6               first polls are spread over this many hours (default 6)

The list is the "ats-companies" folder of github.com/kalil0321/ats-scrapers: one CSV per
board system with the columns name, slug, url. Its data is dedicated to the public domain
(CC0 1.0). It is downloaded on each run and never copied into this repo, so it stays as
fresh as its maintainers keep it.

Boards already in the table are left exactly as they are. A new board gets its first poll at
a random moment in the next hours, so a big import does not land on the board systems at
once. From then on each board earns its own pace (collector/sources/ats.py).

Prints counts only.
"""

from __future__ import annotations

import argparse
import csv
import io
import random
import re
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Iterable
from urllib.parse import unquote, urlsplit

import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from collector.log import describe_error  # noqa: E402
from collector.sources.base import DEFAULT_USER_AGENT  # noqa: E402

LIST_URL = "https://raw.githubusercontent.com/kalil0321/ats-scrapers/main/ats-companies/{system}.csv"
MAX_LIST_BYTES = 20_000_000
BATCH = 500
DEFAULT_SPREAD_HOURS = 6.0

# One DNS label: these systems put the slug in the host name.
_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
# A path word: letters, digits, dash, underscore, dot inside.
_WORD = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}")
# Ashby board names may also hold single spaces ("acme labs"); the client escapes them.
_NAME = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9._-]| (?! )){0,98}[A-Za-z0-9._-]|[A-Za-z0-9]")

# Per system: lower-case the slug or keep its case, and the shape it must have.
# (Greenhouse, Workable and the host-name systems ignore case or use lower case only;
# Ashby and SmartRecruiters names are kept as the list gives them.)
SYSTEMS: dict[str, tuple[bool, re.Pattern[str]]] = {
    "greenhouse": (True, _WORD),
    "lever": (False, _WORD),
    "ashby": (False, _NAME),
    "workable": (True, _WORD),
    "smartrecruiters": (False, _WORD),
    "recruitee": (True, _LABEL),
    "breezy": (True, _LABEL),
    "teamtailor": (True, _LABEL),
}
# Boards on a host the client does not read. Lever's EU boards answer only on its EU API.
_SKIP_HOSTS = {"lever": ("jobs.eu.lever.co",)}


def clean_slug(system: str, slug: str, url: str = "") -> str | None:
    """The slug as the client wants it, or None when the row cannot be used."""
    rule = SYSTEMS.get(system)
    slug = (slug or "").strip()
    if rule is None or not slug:
        return None
    lower, shape = rule
    if system == "ashby" and "%" in slug:
        slug = unquote(slug).strip()     # the list writes a space as %20
    if lower:
        slug = slug.lower()
    if not shape.fullmatch(slug) or ".." in slug:
        return None
    host = (urlsplit(url.strip()).hostname or "").lower() if url else ""
    if host in _SKIP_HOSTS.get(system, ()):
        return None
    return slug


def clean_name(name: str) -> str | None:
    name = " ".join((name or "").split())
    return name[:200] or None


def read_list(system: str, text: str) -> tuple[list[dict], Counter]:
    """Rows for ats_boards from one system's CSV text, and why rows were left out."""
    rows: list[dict] = []
    left_out: Counter = Counter()
    taken: set[str] = set()
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames or "slug" not in reader.fieldnames:
        raise ValueError("the list has no slug column")
    for item in reader:
        slug = clean_slug(system, item.get("slug") or "", item.get("url") or "")
        if slug is None:
            left_out["unusable"] += 1
            continue
        if slug.lower() in taken:
            left_out["repeat"] += 1
            continue
        taken.add(slug.lower())
        rows.append({"ats": system, "slug": slug, "company": clean_name(item.get("name") or ""), "added_by": "list"})
    return rows, left_out


def new_rows(rows: Iterable[dict], known: set[tuple[str, str]], limit: int | None) -> list[dict]:
    """The rows whose board is not in the table yet (case ignored), up to the limit."""
    have = {(ats, slug.lower()) for ats, slug in known}
    fresh = [row for row in rows if (row["ats"], row["slug"].lower()) not in have]
    return fresh if limit is None else fresh[:max(0, limit)]


def spread(rows: list[dict], now: datetime, hours: float, pick: Callable[[], float] = random.random) -> list[dict]:
    """Give each row its first poll time, somewhere in the next `hours`."""
    return [{**row, "next_poll_at": now + timedelta(hours=hours * pick())} for row in rows]


def download(client: httpx.Client, system: str) -> str:
    response = client.get(LIST_URL.format(system=system))
    response.raise_for_status()
    if len(response.content) > MAX_LIST_BYTES:
        raise ValueError("the list is larger than expected")
    return response.content.decode("utf-8-sig")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Add the boards of the open list to ats_boards.")
    parser.add_argument("--dry-run", action="store_true", help="write nothing")
    parser.add_argument("--local", metavar="FILE", help="write into this local store file, not the database")
    parser.add_argument("--systems", default=",".join(SYSTEMS), help="comma-separated board systems")
    parser.add_argument("--limit", type=int, default=None, help="at most this many new boards per system")
    parser.add_argument("--spread-hours", type=float, default=DEFAULT_SPREAD_HOURS)
    args = parser.parse_args(argv)

    systems = [s.strip() for s in args.systems.split(",") if s.strip()]
    unknown = [s for s in systems if s not in SYSTEMS]
    if unknown:
        print("unknown board system:", ", ".join(unknown))
        return 2
    if args.spread_hours < 0:
        print("--spread-hours cannot be negative")
        return 2

    db = None
    if args.dry_run:
        store = None
    elif args.local:
        from collector.pipeline.local_store import LocalStore

        store = LocalStore(Path(args.local))
    else:
        from collector.config import load_dotenv
        from collector.db import Supabase
        from collector.pipeline.store import SupabaseStore

        load_dotenv()
        db = Supabase.from_env()
        store = SupabaseStore(db)

    now = datetime.now(timezone.utc)
    known = store.board_slugs() if store is not None else set()
    total = 0
    failed = False
    try:
        with httpx.Client(headers={"User-Agent": DEFAULT_USER_AGENT}, timeout=60, follow_redirects=True) as client:
            for system in systems:
                try:
                    rows, left_out = read_list(system, download(client, system))
                except (httpx.HTTPError, ValueError) as exc:
                    failed = True
                    print(f"{system}: could not read the list ({describe_error(exc)})")
                    continue
                fresh = new_rows(rows, known, args.limit)
                notes = "".join(f", {reason} {n}" for reason, n in sorted(left_out.items()))
                print(f"{system}: in the list {len(rows)}{notes}; new {len(fresh)}")
                if store is not None:
                    fresh = spread(fresh, now, args.spread_hours)
                    for start in range(0, len(fresh), BATCH):
                        store.add_boards(fresh[start:start + BATCH])
                total += len(fresh)
        if args.local and store is not None:
            store.save()
    finally:
        if db is not None:
            db.close()
    print(f"{'would add' if args.dry_run else 'added'}: {total} boards")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
