"""The two-day Upwork read (SCOPE.md section 6, the M17 check): live posts, nothing saved.

    .venv/Scripts/python scripts/upwork_read.py                    # shows the plan and the cost, runs nothing
    .venv/Scripts/python scripts/upwork_read.py --go               # one pass now
    .venv/Scripts/python scripts/upwork_read.py --go --hours 48    # a pass every 30 minutes for two days
    .venv/Scripts/python scripts/upwork_read.py --report           # what the read found so far (free)
    .venv/Scripts/python scripts/upwork_read.py --redraft 8        # drafts for the best saved leads (free)

Each pass does what the live collector will do, on this machine: new Upwork posts from the
actor (on the test client id, so the live feed's position does not move), the hard filter, the
AI lead check, the lane (named business, public contact route, same request posted openly) and
the drafts. Nothing goes to the database, no phone alert is sent and nothing is sent to anyone.

What each pass finds is kept in private/upwork_read/ (never committed): the leads, with their
routes, briefs and drafts, and the spend. --report prints the cost per day against the $2 cap,
the lane's results, every "named business" lead with its site and contact route for you to
check by hand, and the drafts. Drafts need a complete projects file (private/projects.yaml); if
it is not ready during the read, --redraft makes them later for the saved leads, outside
contacts first, without reading Upwork again.

Cost: $0.0009 a post and $0.0004 a run (Free plan, 20 Dec 2026), on Apify account 3. At about
50 posts a day, two days is about $0.13. The read stops at $0.30 (--cap). Web searches use the
free Tavily key (TAVILY_API_KEY in .env) when it is set; without it the lane only follows a
site the post links. It prints post text to your own terminal: never run it in a workflow. While it runs, it asks
Windows not to sleep; closing the lid can still put the laptop to sleep.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import collector.sources.upwork as upwork  # noqa: E402
from collector.config import load_dotenv  # noqa: E402
from collector.log import describe_error, setup_logging  # noqa: E402
from collector.main import build_pipeline  # noqa: E402
from collector.pipeline.run import run_collector  # noqa: E402
from collector.pipeline.store import MemoryStore  # noqa: E402

OUT = ROOT / "private" / "upwork_read"
LEADS = OUT / "leads.jsonl"
PASSES = OUT / "passes.jsonl"
USAGE = OUT / "usage.json"
DRAFTS = OUT / "drafts.jsonl"
WATCHER = "upwork_read"
MONTHLY_CAP_USD = 2.0
POSTS_A_DAY = 50
POST_USD = 0.0009
START_USD = 0.0004


def read_config(cap: float) -> dict[str, Any]:
    """config/upwork.yaml on the test client id, with the read's own spend key and cap."""
    config = _load_config()
    config.update(client_id=config["test_client_id"], watcher=WATCHER, monthly_cap_usd=cap)
    return config


_load_config = upwork.load_config


def load_usage() -> dict[tuple[str, str], float]:
    if not USAGE.exists():
        return {}
    rows = json.loads(USAGE.read_text(encoding="utf-8"))
    return {(r["day"], r["key"]): float(r["amount"]) for r in rows}


def save_usage(rows: dict[tuple[str, str], float]) -> None:
    USAGE.write_text(json.dumps([{"day": d, "key": k, "amount": v} for (d, k), v in sorted(rows.items())], indent=1),
                     encoding="utf-8")


def read_spend(rows: dict[tuple[str, str], float]) -> float:
    return sum(v for (_d, k), v in rows.items() if k.endswith(WATCHER))


def one_pass(args: argparse.Namespace) -> None:
    upwork.load_config = lambda path=None: read_config(args.cap)
    sources = {"upwork": upwork.Upwork()}
    store = MemoryStore(settings={"lead_draft_min_score": args.draft_min_score})
    store.usage_rows.update(load_usage())                # the read's spend, model and search counts so far
    pipeline = build_pipeline(store, sources, use_model=True, alerts=False)
    lane = pipeline.leads.lane
    if lane is not None:                                  # a pass's store is empty: route every lead now
        lane.config = {**lane.config, "max_leads_per_run": 30, "budget_seconds": 240}
    research = pipeline.leads.research
    if research is not None:
        load_projects(store, args.projects, set(pipeline.leads.config.work_kinds))
        research.max_per_run = args.drafts
        research.budget_seconds = 40.0 * args.drafts
        research.chain.deadline += 40.0 * args.drafts + 240
    started = datetime.now(timezone.utc)
    result = run_collector(store, sources, "manual", only={"upwork"}, pipeline=pipeline)
    stats = result["sources"].get("upwork", {})
    save_usage(store.usage_rows)

    with LEADS.open("a", encoding="utf-8") as f:
        for lead in store.leads:
            f.write(json.dumps({"pass_at": started.isoformat(), **lead}, default=str, ensure_ascii=False) + "\n")
    lane_counts: dict[str, int] = {}
    for lead in store.leads:
        key = lead.get("lane_result") or "not_routed"
        lane_counts[key] = lane_counts.get(key, 0) + 1
    row = {"at": started.isoformat(), "fetched": stats.get("fetched", 0), "leads": len(store.leads),
           "rejected": stats.get("rejected", {}), "error": stats.get("error"), "lane": lane_counts,
           "spend": round(read_spend(store.usage_rows), 4)}
    with PASSES.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row) + "\n")
    print(f"{started:%d %b %H:%M} UTC: posts {row['fetched']}, leads {row['leads']}, lane "
          f"{' '.join(f'{k}={v}' for k, v in sorted(lane_counts.items())) or '-'}, "
          f"read spend so far ${row['spend']:.4f}{', FAILED ' + row['error'] if row['error'] else ''}")


def keep_awake(on: bool) -> None:
    """On Windows, ask the system not to sleep while the read runs (closing the lid still can)."""
    if sys.platform != "win32":
        return
    import ctypes

    es_continuous, es_system_required = 0x80000000, 0x00000001
    ctypes.windll.kernel32.SetThreadExecutionState(es_continuous | (es_system_required if on else 0))


def load_projects(store: MemoryStore, path: Path, work_kinds: set[str]) -> bool:
    from collector.projects import ProjectsFileError, load_file

    try:
        _approved, projects = load_file(path, work_kinds)
    except ProjectsFileError as exc:
        print(f"projects file: {exc}: drafts are skipped (--redraft makes them later)")
        return False
    store.projects = [p.row() for p in projects]
    return True


def read_leads() -> list[dict[str, Any]]:
    """The saved leads, one per post (the latest record wins), with any later draft merged in."""
    leads: dict[str, dict[str, Any]] = {}
    if LEADS.exists():
        for line in LEADS.read_text(encoding="utf-8").splitlines():
            if line.strip():
                lead = json.loads(line)
                leads[lead["url"]] = lead
    if DRAFTS.exists():
        for line in DRAFTS.read_text(encoding="utf-8").splitlines():
            if line.strip():
                row = json.loads(line)
                if row["url"] in leads:
                    leads[row["url"]]["draft"] = row["draft"]
    return list(leads.values())


def redraft(args: argparse.Namespace) -> int:
    """Drafts for the best saved leads that have none: outside contacts first, then by score."""
    saved = [lead for lead in read_leads() if not lead.get("draft") and lead["score"] >= args.draft_min_score]
    saved.sort(key=lambda lead: (lead.get("route") != "outside_contact", -lead["score"]))
    saved = saved[: args.redraft]
    if not saved:
        print("No saved lead needs a draft.")
        return 0
    store = MemoryStore(settings={"lead_draft_min_score": args.draft_min_score})
    store.usage_rows.update(load_usage())
    pipeline = build_pipeline(store, {}, use_model=True, alerts=False)
    research = pipeline.leads.research
    if research is None:
        print("No AI model key is set: drafts need one.")
        return 2
    if not load_projects(store, args.projects, set(pipeline.leads.config.work_kinds)):
        return 2
    now = datetime.now(timezone.utc)
    for n, lead in enumerate(saved, 1):
        store.leads.append({**lead, "id": f"saved-{n}", "status": "new", "first_seen_at": now, "draft": None,
                            "draft_at": None, "draft_tries": 0})
    research.max_per_run = len(saved)
    research.budget_seconds = 40.0 * len(saved)
    research.chain.deadline += 40.0 * len(saved)
    research.run(now)
    save_usage(store.usage_rows)
    made = [lead for lead in store.leads if lead.get("draft")]
    with DRAFTS.open("a", encoding="utf-8") as f:
        for lead in made:
            f.write(json.dumps({"url": lead["url"], "draft": lead["draft"]}, default=str, ensure_ascii=False) + "\n")
    print(f"Drafts made: {len(made)} of {len(saved)}. Run with --report to read them.")
    return 0


def report(show_drafts: int) -> int:
    if not PASSES.exists():
        print("Nothing read yet. Run with --go first.")
        return 1
    passes = [json.loads(line) for line in PASSES.read_text(encoding="utf-8").splitlines() if line.strip()]
    leads = read_leads()
    first = datetime.fromisoformat(passes[0]["at"])
    last = datetime.fromisoformat(passes[-1]["at"])
    days = max((last - first).total_seconds() / 86400, 1 / 48)
    spend = read_spend(load_usage())
    posts = sum(p["fetched"] for p in passes)
    print(f"{len(passes)} passes over {days:.1f} days: {posts} posts, {len(leads)} leads, spend ${spend:.4f}.")
    print(f"Posts a day: {posts / days:.0f}. Cost a day: ${spend / days:.4f}, so about ${spend / days * 30:.2f} "
          f"a month (cap ${MONTHLY_CAP_USD:.2f}): {'fits' if spend / days * 30 <= MONTHLY_CAP_USD else 'DOES NOT FIT'}.")
    dropped: dict[str, int] = {}
    for p in passes:
        for k, v in (p.get("rejected") or {}).items():
            dropped[k] = dropped.get(k, 0) + v
    print("Dropped by the lead screen: " + (", ".join(f"{k} {v}" for k, v in sorted(dropped.items())) or "none"))
    counts: dict[str, int] = {}
    for lead in leads:
        counts[lead.get("lane_result") or "not_routed"] = counts.get(lead.get("lane_result") or "not_routed", 0) + 1
    print("Lane results: " + (", ".join(f"{k} {v}" for k, v in sorted(counts.items())) or "none"))

    named = [lead for lead in leads if lead.get("lane_result") == "named_business"]
    print(f"\nNamed business ({len(named)}): check that each shows the right business and a working contact route.\n")
    for n, lead in enumerate(named, 1):
        print(f"{n:>2}. [{lead['score']}] {lead['title']}")
        print(f"    post: {lead['url']}")
        print(f"    business: {lead.get('business_name') or '-'} | site: {lead.get('business_url') or '-'}")
        print(f"    contact: {lead.get('route_detail') or '-'}")
    same = [lead for lead in leads if lead.get("lane_result") == "same_request"]
    if same:
        print(f"\nSame request posted openly ({len(same)}):\n")
        for lead in same:
            print(f" - [{lead['score']}] {lead['title']}\n   post: {lead['url']}\n   open at: {lead.get('route_detail')}")

    drafted = [lead for lead in leads if lead.get("draft")]
    drafted.sort(key=lambda lead: (lead.get("route") != "outside_contact", -lead["score"]))
    print(f"\nDrafts ({len(drafted)}; outside contact first):\n")
    for lead in drafted[:show_drafts]:
        draft = lead["draft"]
        print(f"[{lead['score']}] {lead['title']} | route {lead.get('route')}")
        if draft.get("subject"):
            print(f"  subject: {draft['subject']}")
        if draft.get("seen_line"):
            print(f"  opens: {draft['seen_line']}")
        for n, line in enumerate(draft.get("first_lines") or [], 1):
            print(f"  first line {n}: {line}")
        for part in draft.get("parts") or []:
            print(f"  [{part['source']}] {part['text']}")
        print()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="upwork_read")
    parser.add_argument("--go", action="store_true", help="read live posts (spends Apify credit)")
    parser.add_argument("--hours", type=float, default=0, help="keep reading this long (the laptop stays on)")
    parser.add_argument("--every", type=int, default=30, help="minutes between passes")
    parser.add_argument("--cap", type=float, default=0.30, help="stop the read at this spend in dollars")
    parser.add_argument("--report", action="store_true", help="print what the read found so far")
    parser.add_argument("--redraft", type=int, default=0, help="make drafts for this many saved leads")
    parser.add_argument("--drafts", type=int, default=6, help="best leads per pass that get a draft")
    parser.add_argument("--draft-min-score", type=int, default=60)
    parser.add_argument("--show-drafts", type=int, default=8)
    parser.add_argument("--projects", type=Path, default=ROOT / "private" / "projects.yaml")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    if args.report:
        return report(args.show_drafts)
    if args.redraft:
        setup_logging()
        load_dotenv()
        return redraft(args)

    config = read_config(args.cap)
    passes = max(1, int(args.hours * 60 // args.every)) if args.hours else 1
    per_pass = len(config["searches"]) * START_USD
    print(f"Upwork read: {passes} pass(es), one every {args.every} minutes, Apify account {config['account']}, "
          f"test client id.")
    print(f"Expected cost: about ${passes * per_pass + POSTS_A_DAY * POST_USD * max(args.hours, 0.5) / 24:.2f} "
          f"at about {POSTS_A_DAY} posts a day. The read stops at ${args.cap:.2f}.")
    if not args.go:
        print("\nNothing was run. Add --go to run it.")
        return 0

    setup_logging()
    load_dotenv()
    OUT.mkdir(parents=True, exist_ok=True)
    keep_awake(passes > 1)
    try:
        for n in range(passes):
            if read_spend(load_usage()) >= args.cap - 0.005:
                print(f"Stopped: the read's cap of ${args.cap:.2f} is reached.")
                break
            started = time.monotonic()
            try:
                one_pass(args)
            except Exception as exc:
                print(f"pass failed: {describe_error(exc)}")
            if n + 1 < passes:
                time.sleep(max(0.0, args.every * 60 - (time.monotonic() - started)))
    finally:
        keep_awake(False)
    print("\nRun with --report to see what the read found.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
