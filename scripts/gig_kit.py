"""Write the gig kit from the owner's projects file (SCOPE.md section 5, M15).

    .venv/Scripts/python scripts/gig_kit.py
    .venv/Scripts/python scripts/gig_kit.py --kinds website,automation   # choose the gigs yourself

Reads private/projects.yaml (it must say `approved: true`) and writes private/gig_kit.md: up to
four Fiverr gigs, their Upwork Project Catalog titles, the Upwork profile text and a LinkedIn
Service Page. The gigs follow the kinds of work most common in the collected leads when the
database can be read, else the kinds the projects file covers most. Uses the free model chain
(keys in .env). Prints counts only. Nothing is posted: read the kit and post it by hand.
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from collector.config import load_dotenv  # noqa: E402
from collector.gig_kit import pick_kinds, render, write_gig, write_profile  # noqa: E402
from collector.log import describe_error  # noqa: E402
from collector.pipeline.leads import LeadConfig  # noqa: E402
from collector.projects import ProjectsFileError, load_file  # noqa: E402

DEFAULT_IN = ROOT / "private" / "projects.yaml"
DEFAULT_OUT = ROOT / "private" / "gig_kit.md"


def lead_counts(days: int = 30) -> dict[str, int] | None:
    """Leads per kind of work in the last days, or None when the database cannot be read
    (before the release the leads table is not live)."""
    try:
        from collector.db import Supabase

        db = Supabase.from_env()
        try:
            since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
            rows = db.select("leads", {"select": "work_kind", "first_seen_at": f"gte.{since}", "limit": "5000"})
        finally:
            db.close()
    except Exception as exc:  # no keys, no table yet, no network
        print(f"lead counts not read ({describe_error(exc)}): using the projects file")
        return None
    counts: dict[str, int] = {}
    for row in rows:
        kind = row.get("work_kind") or "other"
        counts[kind] = counts.get(kind, 0) + 1
    return counts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="gig_kit")
    parser.add_argument("--file", type=Path, default=DEFAULT_IN)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--kinds", help="comma-separated work kinds, in order (see config/leads.yaml)")
    args = parser.parse_args(argv)

    out = args.out.resolve()
    if out.is_relative_to(ROOT) and not out.is_relative_to(ROOT / "private"):
        print("not written: the kit holds private text, so --out must be in private/ or outside the repo")
        return 1
    kinds_known = set(LeadConfig.load().work_kinds)
    try:
        approved, projects = load_file(args.file, kinds_known)
    except ProjectsFileError as exc:
        print(f"projects file: {exc}")
        return 1
    if not approved:
        print("not written: the projects file does not say 'approved: true' yet")
        return 1

    load_dotenv()
    wanted = [k.strip() for k in args.kinds.split(",") if k.strip()] if args.kinds else None
    counts = None if wanted else lead_counts()
    kinds = pick_kinds(projects, counts, wanted)
    if not kinds:
        print("no gigs: no project matches the kinds asked for")
        return 1
    kinds_from = "chosen by you" if wanted else ("most common in the collected leads" if counts else
                                                 "the ones your projects file covers most")

    from collector.pipeline.llm import LLMConfig, ModelChain
    from collector.pipeline.store import MemoryStore

    chain = ModelChain(LLMConfig.load(), MemoryStore(), budget_seconds=300)
    try:
        gigs = []
        for kind in kinds:
            gig, reasons = write_gig(chain, kind, projects)
            gigs.append((kind, gig, reasons))
            print(f"gig {kind}: {'ok' if gig else 'refused (' + ', '.join(reasons) + ')'}")
        profile = write_profile(chain, kinds, projects)
        print(f"profile: {'ok' if profile[0] else 'refused (' + ', '.join(profile[1]) + ')'}")
    finally:
        chain.close()

    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(gigs, profile, kinds_from, datetime.now(timezone.utc)), encoding="utf-8")
    print(f"written: {out.relative_to(ROOT) if out.is_relative_to(ROOT) else out.name} "
          f"({sum(1 for _k, g, _r in gigs if g)} of {len(gigs)} gigs)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
