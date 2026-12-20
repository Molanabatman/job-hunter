"""Read lead sources live on this machine, run the AI lead check, save nothing, print the leads.

    .venv/Scripts/python scripts/try_leads.py wordpress_jobs
    .venv/Scripts/python scripts/try_leads.py reddit_hiring,reddit_phrases --apify-account 3

For the owner's checks (SCOPE.md section 6, M14). It prints post titles, summaries and reply
routes to your own terminal, so never run it in a workflow (run logs are public).
The Reddit sources cost Apify credit: about $0.0006 a run. --apify-account picks which of the
three Apify accounts pays for this test (SCOPE.md section 3: tests go on account 3).
No phone alert is sent and nothing is written to the database.
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from collector.config import load_dotenv  # noqa: E402
from collector.log import setup_logging  # noqa: E402
from collector.main import build_pipeline  # noqa: E402
from collector.pipeline.run import run_collector  # noqa: E402
from collector.pipeline.store import MemoryStore  # noqa: E402
from collector.sources.registry import all_sources  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="try_leads")
    parser.add_argument("sources", help="comma-separated lead source ids")
    parser.add_argument("--apify-account", type=int, choices=(1, 2, 3), help="Apify account for this test")
    parser.add_argument("--no-model", action="store_true", help="screen only, no AI lead check")
    parser.add_argument("--max-age-hours", type=float, help="look further back than config/leads.yaml (test only)")
    parser.add_argument("--show", type=int, default=40)
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    setup_logging()
    load_dotenv()

    sources = all_sources()
    wanted = {s.strip() for s in args.sources.split(",") if s.strip()}
    unknown = wanted - {sid for sid, s in sources.items() if getattr(s, "kind", "jobs") == "leads"}
    if unknown:
        print("not a lead source:", ", ".join(sorted(unknown)))
        return 2
    if args.apify_account:
        import collector.sources.reddit_leads as reddit_leads

        original = reddit_leads.load_config

        def on_account(path=None):
            config = original(path)
            config["account"] = args.apify_account
            return config

        reddit_leads.load_config = on_account

    store = MemoryStore()
    pipeline = build_pipeline(store, sources, use_model=not args.no_model, alerts=False)
    if args.max_age_hours:
        pipeline.leads.config.max_age_hours = args.max_age_hours
    result = run_collector(store, {sid: sources[sid] for sid in wanted}, "manual", only=wanted, pipeline=pipeline)

    print()
    for sid, s in result["sources"].items():
        rejected = ", ".join(f"{k} {v}" for k, v in sorted(s["rejected"].items())) or "none"
        print(f"{sid}: fetched {s['fetched']}, new {s['new']}, fresh {s['fresh']}, passed rules {s['matched']}, "
              f"cross-posts {s['duplicates']}, leads {s['written']}, no model answer {s['unclassified']}"
              f"{', FAILED ' + s['error'] if s['error'] else ''}")
        print(f"  dropped: {rejected}")
    spend = {k: round(v, 4) for k, v in store.usage_rows.items() if k[1].startswith("apify")}
    if spend:
        print("Apify spend recorded:", spend)
    now = datetime.now(timezone.utc)
    leads = sorted(store.leads, key=lambda lead: -lead["score"])
    print(f"\n{len(leads)} leads, best first:\n")
    for lead in leads[: args.show]:
        age = (now - datetime.fromisoformat(lead["posted_at"])).total_seconds() / 3600
        print(f"[{lead['score']:>3}] {lead['place']} | {lead['work_kind']} | "
              f"{lead.get('budget_text') or 'no budget'} | {age:.1f} h old | replies {lead.get('replies')}")
        print(f"      {lead['title']}")
        if lead.get("summary"):
            print(f"      {lead['summary']}")
        print(f"      route: {lead['route']}{' -> ' + lead['route_detail'] if lead.get('route_detail') else ''}"
              f"{' | flags: ' + ', '.join(lead['flags']) if lead['flags'] else ''}"
              f"{' | limit: ' + lead['location_limit'] if lead.get('location_limit') else ''}")
        print(f"      {lead['url']}")
        for other in lead.get("other_urls") or []:
            print(f"      also at {other}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
