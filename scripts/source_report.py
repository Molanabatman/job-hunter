"""Success rates per source, from the runs table (milestones 5 and 11).

    python scripts/source_report.py [--days 3] [--sources linkedin,indeed]

Reads the runs of the last N days (default 3), and the sources table for each source's on/off
switch, with the secret key from .env. Read-only: it changes nothing.

For each source it prints: runs attempted (the source was due and ran), runs failed, the success
rate, jobs fetched, jobs written to the database, HTTP requests made and, where a source defers
work to its next run (LinkedIn's job pages), the deferred count. A run counts as failed when the
source's stats hold an error. Runs that never finished (no stats) are counted apart.

The output holds counts, source names and error types with an HTTP status (what
collector.log.describe_error gives), so it can be pasted into a public place.
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from collector.config import MissingSetting, load_dotenv  # noqa: E402
from collector.db import Supabase  # noqa: E402
from collector.log import describe_error  # noqa: E402

PAGE = 500  # rows per request (Supabase caps one answer at 1000)


@dataclass
class SourceTotals:
    attempted: int = 0
    failed: int = 0
    fetched: int = 0
    written: int = 0
    requests: int = 0
    deferred: int = 0
    errors: Counter[str] = field(default_factory=Counter)

    @property
    def succeeded(self) -> int:
        return self.attempted - self.failed

    @property
    def success_rate(self) -> float | None:
        return self.succeeded / self.attempted if self.attempted else None


def _count(value: Any) -> int:
    """A stats number as an int; anything else (missing, null, text) is 0."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0
    return int(value)


def aggregate(
    runs: list[dict[str, Any]], only: set[str] | None = None
) -> tuple[dict[str, SourceTotals], int]:
    """Totals per source over the given runs, and the number of runs without stats.

    runs: rows of the runs table ({"stats": {"sources": {id: {...}}}}). only: keep these sources."""
    totals: dict[str, SourceTotals] = {}
    unfinished = 0
    for run in runs:
        stats = run.get("stats")
        sources = stats.get("sources") if isinstance(stats, dict) else None
        if not isinstance(sources, dict):
            unfinished += 1
            continue
        for sid, s in sources.items():
            if only is not None and sid not in only:
                continue
            if not isinstance(s, dict):
                continue
            t = totals.setdefault(sid, SourceTotals())
            t.attempted += 1
            if s.get("error"):
                t.failed += 1
                t.errors[str(s["error"])[:80]] += 1
            t.fetched += _count(s.get("fetched"))
            t.written += _count(s.get("written"))
            t.requests += _count(s.get("requests"))
            t.deferred += _count(s.get("deferred"))
    return totals, unfinished


def fetch_runs(db: Supabase, since: datetime) -> list[dict[str, Any]]:
    """Every run started since the given time, oldest first (in pages)."""
    stamp = since.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    rows: list[dict[str, Any]] = []
    while True:
        batch = db.select("runs", {
            "select": "id,started_at,stats",
            "started_at": f"gte.{stamp}",
            "order": "id.asc",
            "limit": str(PAGE),
            "offset": str(len(rows)),
        })
        rows.extend(batch)
        if len(batch) < PAGE:
            return rows


def render(
    totals: dict[str, SourceTotals],
    unfinished: int,
    *,
    days: float,
    since: datetime,
    run_count: int,
    switches: dict[str, bool] | None = None,
    only: set[str] | None = None,
) -> str:
    """The report as text. `switches` maps source id to its on/off setting, when known."""
    names = set(totals) | (only or set())
    rows = []
    for sid in sorted(names):
        t = totals.get(sid, SourceTotals())
        rate = f"{100 * t.success_rate:.1f}%" if t.success_rate is not None else "-"
        state = "-" if not switches or sid not in switches else ("on" if switches[sid] else "off")
        rows.append([
            sid, state, str(t.attempted), str(t.failed), rate,
            str(t.fetched), str(t.written), str(t.requests), str(t.deferred) if t.deferred else "-",
        ])
    head = ["source", "state", "runs", "failed", "success", "fetched", "written", "requests", "deferred"]
    widths = [max(len(head[i]), *(len(r[i]) for r in rows)) if rows else len(head[i]) for i in range(len(head))]

    def line(cells: list[str]) -> str:
        return "  ".join(c.ljust(widths[0]) if i == 0 else c.rjust(widths[i]) for i, c in enumerate(cells)).rstrip()

    unit = "day" if days == 1 else "days"
    out = [
        f"Source report: last {days:g} {unit} (since {since.strftime('%Y-%m-%d %H:%M')} UTC), "
        f"{run_count} collector runs" + (f", {unfinished} without stats" if unfinished else ""),
        "",
    ]
    if not rows:
        out.append("No source runs in this window.")
    else:
        out.append(line(head))
        out.extend(line(r) for r in rows)
    failures = [(sid, totals[sid]) for sid in sorted(totals) if totals[sid].errors]
    if failures:
        out += ["", "Failures by kind:"]
        for sid, t in failures:
            kinds = ", ".join(f"{kind} x{n}" for kind, n in t.errors.most_common())
            out.append(f"  {sid}: {kinds}")
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="source_report", description="Success rates per source.")
    parser.add_argument("--days", type=float, default=3, help="how many days back (default 3)")
    parser.add_argument("--sources", help="comma-separated source ids to show (default: all)")
    args = parser.parse_args(argv)
    if args.days <= 0:
        parser.error("--days must be above 0")
    only = {s.strip() for s in args.sources.split(",") if s.strip()} if args.sources else None

    load_dotenv()
    now = datetime.now(timezone.utc)
    since = now - timedelta(days=args.days)
    try:
        db = Supabase.from_env()
    except MissingSetting as exc:
        print(exc)  # names the missing setting, never a value
        return 2
    try:
        runs = fetch_runs(db, since)
        try:
            switches = {row["id"]: bool(row.get("enabled")) for row in db.select("sources", {"select": "id,enabled"})}
        except Exception:  # the switches are only a convenience for the reader
            switches = None
    except Exception as exc:
        print(f"could not read the runs table: {describe_error(exc)}")
        return 1
    finally:
        db.close()

    totals, unfinished = aggregate(runs, only)
    print(render(totals, unfinished, days=args.days, since=since, run_count=len(runs),
                 switches=switches, only=only))
    return 0


if __name__ == "__main__":
    sys.exit(main())
