"""A laptop pilot of the company boards source at full size. Nothing goes to the database.

    .venv/Scripts/python scripts/import_boards.py --local private/boards_pilot/store.json   # once: the board list
    .venv/Scripts/python scripts/boards_pilot.py --rounds 12        # 12 rounds, one every 5 minutes (about an hour)
    .venv/Scripts/python scripts/boards_pilot.py --report           # what the rounds showed

Each round is one run of the real "ats" source and the real rules against the live public
boards, with a local file as the store (private/boards_pilot/, never committed). The AI model
step is left out on purpose: it would use up the live collector's free quota. Jobs that pass
the rules are kept in the local file, unclassified.

It answers, before any release: how many boards a run gets through, how each board system
behaves (errors, "too many requests"), how many boards are gone, and how many jobs a day
pass the rules. The rounds file holds counts only.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from collector.log import describe_error, setup_logging  # noqa: E402
from collector.text import parse_time  # noqa: E402

DATA = ROOT / "private" / "boards_pilot"
ROUND_SECONDS = 300

log = logging.getLogger("collector.boards_pilot")


def one_round(store, source, pipeline, now: datetime) -> dict[str, Any]:
    """Run the source once and return the round's counts."""
    from collector.pipeline.run import run_collector

    started = time.monotonic()
    record: dict[str, Any] = {"at": now.isoformat(timespec="seconds")}
    try:
        result = run_collector(store, {"ats": source}, "manual", now=now, pipeline=pipeline, only={"ats"})
        stats = result["sources"].get("ats") or {}
        for key in ("fetched", "new", "fresh", "matched", "duplicates", "written", "deferred", "requests", "error"):
            record[key] = stats.get(key)
        record["rejected"] = stats.get("rejected") or {}
    except Exception as exc:
        record["failed"] = describe_error(exc)
    record["seconds"] = round(time.monotonic() - started, 1)
    record["boards"] = dict(source.last_counts)
    return record


def board_summary(boards: list[dict[str, Any]], now: datetime) -> dict[str, dict[str, int]]:
    """Per board system: how many boards, how many read so far, and what they showed."""
    out: dict[str, Counter] = {}
    for b in boards:
        c = out.setdefault(b["ats"], Counter())
        c["boards"] += 1
        c["switched_off"] += b.get("enabled", True) is False
        if b.get("last_polled_at") is None:
            c["not_read_yet"] += 1
            continue
        if b.get("fail_streak"):
            c["failing"] += 1
            c["error:" + str(b.get("last_error") or "unknown")] += 1
            continue
        c["read_ok"] += 1
        c["empty"] += not b.get("jobs_open")
        c["with_fitting_titles"] += bool(b.get("relevant_open"))
        c["fresh_fitting_job_seen"] += b.get("last_fresh_at") is not None
        c["gave_a_saved_job"] += b.get("last_match_at") is not None
        c["due_now"] += (b.get("next_poll_at") or now) <= now
    return {ats: dict(c) for ats, c in sorted(out.items())}


def polls_a_day(boards: list[dict[str, Any]], now: datetime) -> int:
    """The steady load: how many polls a day the boards read so far ask for at their current pace."""
    from collector.sources.ats import POLL_RECENT_ONLY, next_poll_minutes
    from collector.sources.boards import all_clients

    recent_only = {ats for ats, client in all_clients().items() if client.lists_recent_only}
    total = 0.0
    for b in boards:
        if b.get("enabled", True) is False or b.get("last_polled_at") is None or b.get("fail_streak"):
            continue
        minutes = next_poll_minutes(
            jobs_open=int(b.get("jobs_open") or 0), relevant_open=int(b.get("relevant_open") or 0),
            last_fresh_at=b.get("last_fresh_at"), last_match_at=b.get("last_match_at"), now=now)
        if b["ats"] in recent_only:
            minutes = min(minutes, POLL_RECENT_ONLY)
        total += 24 * 60 / minutes
    return round(total)


def read_rounds(path: Path) -> list[dict[str, Any]]:
    rows = []
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                rows.append(json.loads(line))
            except ValueError:
                continue
    return rows


def report(data: Path = DATA) -> int:
    from collector.pipeline.local_store import LocalStore

    rounds = read_rounds(data / "rounds.jsonl")
    store = LocalStore(data / "store.json")
    now = datetime.now(timezone.utc)
    boards = list(store.boards.values())
    if not boards:
        print("No boards in the pilot store. Import them first (see the top of this file).")
        return 1
    print(f"Rounds: {len(rounds)}")
    if rounds:
        first, last = parse_time(rounds[0]["at"]), parse_time(rounds[-1]["at"])
        hours = max((last - first).total_seconds() / 3600, ROUND_SECONDS / 3600) if first and last else 0
        total = Counter()
        for r in rounds:
            total.update({k: v for k, v in (r.get("boards") or {}).items() if isinstance(v, int)})
            total.update({k: r.get(k) or 0 for k in ("matched", "written", "requests", "deferred")})
        seconds = sorted(r.get("seconds") or 0 for r in rounds)
        print(f"  over {hours:.1f} hours; a round took {seconds[len(seconds) // 2]:.0f} s (middle), {seconds[-1]:.0f} s (longest)")
        print(f"  board polls: ok {total['ok']}, gone {total['gone']}, error {total['error']}, "
              f"too many requests {total['throttled']} (+{total['waiting']} left waiting), out of time {total['late']}, given up as stuck {total['stuck']}")
        print(f"  postings listed {total['listed']}, with a fitting title {total['fitting']}, fresh and fitting {total['kept']}")
        print(f"  passed the rules {total['matched']}, saved {total['written']}, details put off {total['deferred']}")
        if hours:
            print(f"  that is about {total['written'] / hours * 24:.0f} saved jobs a day at this stage")
    print(f"\nBoards: {len(boards)}; polls a day asked for by the boards read so far: {polls_a_day(boards, now)}")
    for ats, counts in board_summary(boards, now).items():
        main = ", ".join(f"{k} {v}" for k, v in counts.items() if not k.startswith("error:") and v)
        errors = ", ".join(f"{k[6:]} x{v}" for k, v in counts.items() if k.startswith("error:"))
        print(f"  {ats}: {main}" + (f"\n      errors: {errors}" if errors else ""))
    tiers = Counter(f"tier {j.get('tier')}" + (f" ({j.get('remote_scope')})" if j.get("remote_scope") else "")
                    for j in store.jobs)
    print(f"\nJobs kept in the pilot file: {len(store.jobs)}  " + ", ".join(f"{k}: {v}" for k, v in sorted(tiers.items())))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Pilot the company boards source on this PC; nothing is saved to the database.")
    parser.add_argument("--rounds", type=int, default=1)
    parser.add_argument("--every", type=int, default=ROUND_SECONDS, help="seconds from one round's start to the next")
    parser.add_argument("--report", action="store_true")
    args = parser.parse_args(argv)
    if args.report:
        return report()

    from collector.pipeline.local_store import LocalStore
    from collector.pipeline.rules import Rules
    from collector.pipeline.run import Pipeline
    from collector.sources.ats import CompanyBoards, mark_matched

    setup_logging()
    store = LocalStore(DATA / "store.json")
    if not store.boards:
        print("No boards in the pilot store. Import them first (see the top of this file).")
        return 1
    rules = Rules.load([])
    source = CompanyBoards()
    source.relevant = rules.fits_listing
    pipeline = Pipeline(prefilter=rules.prefilter, postfilter=rules.postfilter,
                        after_write=lambda jobs: mark_matched(store, jobs, datetime.now(timezone.utc)))
    DATA.mkdir(parents=True, exist_ok=True)
    for n in range(args.rounds):
        started = time.monotonic()
        record = one_round(store, source, pipeline, datetime.now(timezone.utc))
        with (DATA / "rounds.jsonl").open("a", encoding="utf-8") as out:
            out.write(json.dumps(record) + "\n")
        store.save()
        wait = args.every - (time.monotonic() - started)
        if n + 1 < args.rounds and wait > 0:
            time.sleep(wait)
    return 0


if __name__ == "__main__":
    sys.exit(main())
