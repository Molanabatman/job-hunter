"""M3 check: a table of about 50 real posts with the decision for each.

    python -m collector.report_m3 [--only hn,wwr] [--limit 50] [--no-model]

Fetches live, runs the rules and the AI model, and writes nothing to the
database (in-memory store). The table goes to private/m3_report.md, which is
git-ignored because it holds post details. The console shows counts only.
Model calls made here count against the providers' free daily limits.
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from collector.config import load_dotenv
from collector.log import setup_logging
from collector.main import build_pipeline, memory_store_with_seed_boards
from collector.pipeline.run import Candidate, run_collector
from collector.sources.base import RawJob
from collector.sources.registry import all_sources

OUT = Path(__file__).resolve().parent.parent / "private" / "m3_report.md"
RULE_SAMPLE = 15   # rows kept for posts the rules dropped; the rest are model decisions


def _cell(value: Any, limit: int = 120) -> str:
    text = "" if value is None else str(value)
    text = " ".join(text.split()).replace("|", "/")
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _model_cell(cand: Candidate | None) -> str:
    if cand is None:
        return "not asked"
    v = cand.verdict
    if v is None:
        return "no answer (unclassified)"
    parts = [
        "hiring" if v.is_hiring else "NOT hiring",
        f"track={v.track}",
        f"years={v.min_years}",
        v.employment_type,
        f"scope={v.remote_scope}" + (f" ({v.region})" if v.region else ""),
    ]
    if v.flags:
        parts.append("flags=" + ",".join(v.flags))
    parts.append(v.classified_by.split(":")[0])
    return "; ".join(parts)


def _contact_cell(cand: Candidate | None) -> str:
    if cand is None or cand.verdict is None:
        return ""
    v = cand.verdict
    out = []
    if v.contact_email:
        out.append(f"email OK: {v.contact_email}")
    elif v.raw_email:
        out.append(f"email REJECTED (not in post): {v.raw_email}")
    if v.contact_first_name:
        out.append(f"name OK: {v.contact_first_name}")
    elif v.raw_first_name:
        out.append(f"name REJECTED: {v.raw_first_name}")
    return "<br>".join(_cell(x, 90) for x in out)


def _hook_cell(cand: Candidate | None) -> str:
    if cand is None or cand.verdict is None:
        return ""
    v = cand.verdict
    if v.hook:
        return _cell(v.hook, 220)
    if v.raw_hook:
        return "REJECTED: " + _cell(v.raw_hook, 200)
    return ""


def _final_cell(outcome: str, cand: Candidate | None, updates: dict[str, Any] | None) -> str:
    if outcome == "kept" and updates is not None:
        tags = ",".join(updates.get("tags") or [])
        return f"KEPT tier {updates.get('tier')} · {updates.get('track')}" + (f" · {tags}" if tags else "")
    return outcome.replace("rejected:", "dropped: ")


def pick(events: list[dict[str, Any]], limit: int) -> list[dict[str, Any]]:
    """Every model decision first (up to the limit), then a spread of rule drops by reason."""
    model = [e for e in events if e["cand"] is not None]
    rules_by_reason: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for e in events:
        if e["cand"] is None and e["outcome"].startswith("rejected:"):
            rules_by_reason[e["outcome"]].append(e)
    room_for_rules = min(RULE_SAMPLE, sum(len(v) for v in rules_by_reason.values()))
    chosen = model[: max(0, limit - room_for_rules)]
    picked_rules: list[dict[str, Any]] = []
    queues = list(rules_by_reason.values())
    while len(chosen) + len(picked_rules) < limit and any(queues):
        for q in queues:
            if q and len(chosen) + len(picked_rules) < limit:
                picked_rules.append(q.pop(0))
    return chosen + picked_rules


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="report_m3")
    parser.add_argument("--only", help="comma-separated source IDs (default: all)")
    parser.add_argument("--limit", type=int, default=50)
    parser.add_argument("--no-model", action="store_true", help="skip the AI model (keyword tracks only)")
    args = parser.parse_args(argv)

    setup_logging()
    load_dotenv()
    sources = all_sources()
    only = {s.strip() for s in args.only.split(",")} if args.only else set(sources)
    store = memory_store_with_seed_boards()
    pipeline = build_pipeline(store, sources, use_model=not args.no_model)

    events: list[dict[str, Any]] = []
    kept_updates: dict[int, dict[str, Any]] = {}

    def trace(sid: str, job: RawJob, title: str, outcome: str, cand: Candidate | None) -> None:
        events.append({"source": sid, "job": job, "title": title, "outcome": outcome, "cand": cand})

    pipeline.trace = trace
    result = run_collector(store, sources, "manual", only=only, pipeline=pipeline)
    for row in store.jobs:
        kept_updates[hash((row["source"], row["source_id"]))] = row

    rows = pick(events, args.limit)
    reasons = Counter(e["outcome"] for e in events)
    lines = [
        "# M3 check: rules and AI model on live posts",
        "",
        f"Run at {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC. Nothing was written to the database.",
        "",
        "Outcomes over all posts seen: " + ", ".join(f"{k} {v}" for k, v in reasons.most_common()),
        "",
        f"Written (would be): {result['totals']['written']}, unclassified: {result['totals']['unclassified']}.",
        "",
        "Check each row: is the decision right? For kept rows also the track, years, type, "
        "remote scope, the email/name (must be in the post) and the hook (one sentence about the post).",
        "",
        "| # | Source | Title | Company | Location | Model said | Decision | Contact | Hook | Link |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for n, e in enumerate(rows, 1):
        job: RawJob = e["job"]
        cand = e["cand"]
        updates = kept_updates.get(hash((job.source, job.source_id))) if e["outcome"] == "kept" else None
        lines.append("| " + " | ".join([
            str(n), e["source"], _cell(updates["title"] if updates else e["title"], 80),
            _cell((updates or {}).get("company") or job.company, 40), _cell(job.location, 40),
            _cell(_model_cell(cand), 160), _cell(_final_cell(e["outcome"], cand, updates), 80),
            _contact_cell(cand), _hook_cell(cand), f"[open]({job.url})",
        ]) + " |")
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"report written: private/m3_report.md rows={len(rows)} posts_seen={len(events)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
