"""Read lead sources live on this machine, run the AI lead check, save nothing, print the leads.

    .venv/Scripts/python scripts/try_leads.py wordpress_jobs
    .venv/Scripts/python scripts/try_leads.py reddit_hiring,reddit_phrases --apify-account 3

For the owner's checks (SCOPE.md section 6, M14 and M15). It prints post titles, summaries,
reply routes, business briefs and draft messages to your own terminal, so never run it in a
workflow (run logs are public). Drafts use private/projects.yaml (approved or not: nothing is
saved or sent here); --drafts sets how many of the best leads get one (default 4).
The Reddit sources cost Apify credit (about $0.0006 a run), as do facebook_groups (about $0.03)
linkedin_posts (at most $0.03) and upwork (at most $0.03, on the test feed so the live one does
not move). --apify-account picks which of the three Apify accounts pays
for this test (SCOPE.md section 3: tests go on account 3).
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
    parser.add_argument("--drafts", type=int, default=4, help="best leads that get a brief and a draft")
    parser.add_argument("--draft-min-score", type=int, default=60)
    parser.add_argument("--projects", type=Path, default=ROOT / "private" / "projects.yaml")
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
        import collector.sources.facebook_groups as facebook_groups
        import collector.sources.linkedin_posts as linkedin_posts
        import collector.sources.reddit_leads as reddit_leads

        for module in (reddit_leads, facebook_groups, linkedin_posts):
            def on_account(path=None, _original=module.load_config):
                config = _original(path)
                config["account"] = args.apify_account
                return config

            module.load_config = on_account
    if "upwork" in wanted:                    # a test never moves the live collector's Upwork feed position
        import collector.sources.upwork as upwork

        def on_test_feed(path=None, _original=upwork.load_config):
            config = _original(path)
            config.update(client_id=config["test_client_id"], watcher="upwork_test")
            if args.apify_account:
                config["account"] = args.apify_account
            return config

        upwork.load_config = on_test_feed

    store = MemoryStore(settings={"lead_draft_min_score": args.draft_min_score})
    pipeline = build_pipeline(store, sources, use_model=not args.no_model, alerts=False)
    if args.max_age_hours:
        pipeline.leads.config.max_age_hours = args.max_age_hours
    research = pipeline.leads.research
    if research is not None:
        from collector.projects import ProjectsFileError, load_file

        try:
            approved, projects = load_file(args.projects, set(pipeline.leads.config.work_kinds))
            store.projects = [p.row() for p in projects]
            print(f"projects file: {len(projects)} projects{'' if approved else ' (not approved yet)'}")
        except ProjectsFileError as exc:
            print(f"projects file: {exc}: drafts are skipped, briefs still run")
        research.max_per_run = args.drafts
        research.budget_seconds = 30.0 * args.drafts
        research.chain.deadline += 30.0 * args.drafts        # room for the drafts on top of the lead check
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
        if lead.get("reply_instruction"):
            print(f"      THE POST ASKS: {lead['reply_instruction']}")
        if lead.get("business_name") or lead.get("business_url"):
            print(f"      business: {lead.get('business_name') or '-'} | {lead.get('business_url') or 'no site linked'}")
        brief = lead.get("brief")
        if brief:
            print(f"      brief of {brief['host']}: {'stopped: ' + brief['stopped'] if brief.get('stopped') else str(len(brief['pages'])) + ' pages read'}")
            for line in brief.get("lines") or []:
                print(f"        {line['label']}: {line['text']}  <{line['url']}>")
        draft = lead.get("draft")
        if draft:
            print(f"      DRAFT ({draft['words']} words, {draft['model']}):")
            for n, first in enumerate(draft["first_lines"], 1):
                print(f"        first line {n}: {first}")
            for part in draft["parts"]:
                print(f"        [{part['source']}] {part['text']}")
        elif lead.get("draft_tries"):
            print("      no draft: every answer failed the checks")
        print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
