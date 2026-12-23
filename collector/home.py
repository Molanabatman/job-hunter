"""The home worker: one round of the sources that only run on the owner's own machine.

    python -m collector.home             one round, saved to the database
    python -m collector.home --pilot     one round, nothing saved to the database
    python -m collector.home --report    what the rounds so far did (add --hours 48 for a window)

Windows Task Scheduler starts a round every few minutes (scripts/home_worker.py sets that
up). Today the only home source is LinkedIn's public job search (collector/sources/
linkedin_home.py): LinkedIn refuses GitHub's servers but answers a slow, logged-out reader
on a home connection.

A round runs the same pipeline as the cloud collector: seen-before check, rules, job pages,
duplicates, the AI model step, then the save. In pilot mode the save goes to a file on this
machine (private/home_worker/pilot_store.json) and the database is never touched.

Everything the worker keeps is under private/home_worker/ (never committed):
  rounds.jsonl      one line of counts per round: what --report adds up
  state.json        the jobs that wait for their page, and the round counter
  pilot_store.json  pilot mode only: what the rounds saw and kept
  worker.log        the run log (counts and source names only, like the cloud logs)
  round.lock        held while a round runs, so two rounds never overlap

--report prints job titles and companies of public job posts to your own terminal. Never
run it in a workflow.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import statistics
import sys
import time
from datetime import datetime, timedelta, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

from collector.config import MissingSetting, load_dotenv
from collector.log import SafeFormatter, describe_error, setup_logging, withheld_count
from collector.text import parse_time

log = logging.getLogger("collector.home")

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "private" / "home_worker"
HEARTBEAT_KEY = "home_worker"       # the settings row the Health page and the cloud collector read
LOCK_STALE = timedelta(minutes=30)  # a lock older than this was left by a round that died
BLOCKED_TARGET = 0.20               # the M18 check: under 20% of requests refused


# ---- one round at a time ----------------------------------------------------


class RoundLock:
    """A lock file, so a slow round and the next scheduled start never overlap."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.held = False

    def __enter__(self) -> "RoundLock":
        self.path.parent.mkdir(parents=True, exist_ok=True)
        for _ in range(2):
            try:
                handle = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except FileExistsError:
                try:
                    age = time.time() - self.path.stat().st_mtime
                except OSError:
                    continue   # it went away between the two calls: try again
                if age < LOCK_STALE.total_seconds():
                    return self
                self.path.unlink(missing_ok=True)   # left behind by a round that died
                continue
            with os.fdopen(handle, "w") as lock:
                lock.write(str(os.getpid()))
            self.held = True
            return self
        return self

    def __exit__(self, *exc: object) -> None:
        if self.held:
            self.path.unlink(missing_ok=True)


def setup_home_logging(data: Path) -> None:
    """The safe console logging, plus the same lines in a small rotating file. Started by
    Task Scheduler there is no console at all (pythonw), so the file is the only log."""
    if sys.stdout is None or sys.stderr is None:
        sink = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115 (lives as long as the process)
        sys.stdout = sys.stdout or sink
        sys.stderr = sys.stderr or sink
    setup_logging()
    data.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(data / "worker.log", maxBytes=1_000_000, backupCount=2, encoding="utf-8")
    handler.setFormatter(SafeFormatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logging.getLogger().addHandler(handler)


# ---- a round ----------------------------------------------------------------


def _skip_reason(row: dict[str, Any], now: datetime) -> str:
    if not row.get("enabled", True):
        return "off"
    until = parse_time(row.get("cooldown_until")) if row.get("cooldown_until") else None
    if until and until > now:
        return "cooldown"
    return "not_due"


def round_record(now: datetime, mode: str, sid: str, stats: dict[str, Any] | None,
                 metrics: dict[str, Any], row: dict[str, Any], seconds: float) -> dict[str, Any]:
    """One line for rounds.jsonl: counts only."""
    record: dict[str, Any] = {"at": now.isoformat(timespec="seconds"), "mode": mode, "source": sid,
                              "ran": stats is not None, "seconds": round(seconds, 1)}
    if stats is None:
        record["reason"] = _skip_reason(row, now)
        return record
    for key in ("searches", "searches_ok", "details", "details_ok", "cards", "blocked", "blocked_at",
                "newest_minutes", "waiting", "card_only", "by_search"):
        record[key] = metrics.get(key)
    for key in ("fetched", "new", "matched", "duplicates", "written", "deferred"):
        record[key] = stats.get(key, 0)
    if stats.get("error"):
        record["error"] = stats["error"]
    return record


def heartbeat(records: list[dict[str, Any]], now: datetime, history: list[dict[str, Any]]) -> dict[str, Any]:
    """What the Health page shows about the worker: when it was last seen and its last day."""
    day = [r for r in history if (parse_time(r.get("at")) or now) >= now - timedelta(hours=24)] + records
    ran = [r for r in day if r.get("ran")]
    requests = sum((r.get("searches") or 0) + (r.get("details") or 0) for r in ran)
    refused = sum(1 for r in ran if r.get("blocked"))
    last = records[-1] if records else {}
    good = [r.get("at") for r in ran if not r.get("blocked") and not r.get("error") and r.get("at")]
    return {
        "seen_at": now.isoformat(timespec="seconds"),
        "ok_at": max(good) if good else None,   # the last round LinkedIn answered in full, within a day
        "last": "refused" if last.get("blocked") else "ok" if last.get("ran") else last.get("reason", "idle"),
        "rounds_24h": len(ran),
        "requests_24h": requests,
        "refused_24h": refused,
        "written_24h": sum(r.get("written") or 0 for r in ran),
    }


def read_rounds(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue   # a half-written line from a round that was cut off
        if isinstance(row, dict):
            rows.append(row)
    return rows


def run_round(*, pilot: bool, data: Path = DATA, sources: dict[str, Any] | None = None,
              store: Any = None, now: datetime | None = None, pipeline: Any = None) -> int:
    """One round. Returns the exit code: 0 also when LinkedIn refused, 1 on a real error."""
    from collector.pipeline.run import run_collector
    from collector.sources.registry import home_sources

    now = now or datetime.now(timezone.utc)
    mode = "pilot" if pilot else "live"
    sources = home_sources() if sources is None else sources
    if not sources:
        log.error("no home sources found")
        return 1
    if store is None:
        if pilot:
            from collector.pipeline.local_store import LocalStore

            store = LocalStore(data / "pilot_store.json")
        else:
            from collector.db import Supabase
            from collector.pipeline.store import SupabaseStore

            try:
                store = SupabaseStore(Supabase.from_env())
            except MissingSetting as exc:
                log.error("%s", exc)
                return 2

    started = time.monotonic()
    log.info("home round start: mode=%s sources=%d", mode, len(sources))
    result: dict[str, Any] | None = None
    failed = False
    try:
        if pipeline is None:
            from collector.main import build_pipeline

            # A round spends minutes on paced requests first: the model's time budget
            # starts when the model step does.
            pipeline = build_pipeline(store, sources, alerts=False, model_budget_from_first_call=True)
        result = run_collector(store, sources, "home", now=now, pipeline=pipeline)
    except Exception as exc:
        failed = True
        log.error("home round failed: %s", describe_error(exc))
    seconds = time.monotonic() - started

    try:
        rows = store.load_sources()
    except Exception:
        rows = {}
    records = []
    for sid, source in sources.items():
        finish = getattr(source, "finish", None)
        metrics = finish(now) if callable(finish) else {}
        stats = (result or {}).get("sources", {}).get(sid)
        records.append(round_record(now, mode, sid, stats, metrics, rows.get(sid, {}), seconds))

    rounds_file = data / "rounds.jsonl"
    history = read_rounds(rounds_file)
    data.mkdir(parents=True, exist_ok=True)
    with rounds_file.open("a", encoding="utf-8") as out:
        for record in records:
            out.write(json.dumps(record) + "\n")
    try:
        store.set_setting(HEARTBEAT_KEY, heartbeat(records, now, history))
    except Exception as exc:   # the heartbeat never fails a round
        log.warning("heartbeat not written: %s", describe_error(exc))
    if pilot:
        try:
            store.save()
        except Exception as exc:   # the next round then starts from the last good save
            failed = True
            log.error("pilot store not saved: %s", describe_error(exc))
    for record in records:
        log.info("home round done: source=%s ran=%s searches=%s job_pages=%s refused=%s written=%s waiting=%s",
                 record["source"], record["ran"], record.get("searches_ok"), record.get("details_ok"),
                 record.get("blocked"), record.get("written"), record.get("waiting"))
    if withheld_count():
        log.error("log-safety: %d line(s) withheld", withheld_count())
        return 1
    return 1 if failed else 0


# ---- the report -------------------------------------------------------------


def _minutes(delta: timedelta) -> int:
    return int(delta.total_seconds() // 60)


def summarise(rounds: list[dict[str, Any]]) -> dict[str, Any]:
    """Add up the rounds: requests, refusals, how fast a refusal cleared, what was found."""
    ran = [r for r in rounds if r.get("ran")]
    requests = sum((r.get("searches") or 0) + (r.get("details") or 0) for r in ran)
    refused = [r for r in ran if r.get("blocked")]
    # How long after each refusal the next round got a search through.
    recover: list[int] = []
    for i, r in enumerate(rounds):
        if not (r.get("ran") and r.get("blocked")):
            continue
        at = parse_time(r.get("at"))
        for later in rounds[i + 1:]:
            if later.get("ran") and (later.get("searches_ok") or 0) > 0 and later.get("blocked_at") != "search":
                then = parse_time(later.get("at"))
                if at and then:
                    recover.append(_minutes(then - at))
                break
    # Gaps of half an hour or more between rounds: the laptop was asleep or off.
    times = [t for t in (parse_time(r.get("at")) for r in rounds) if t]
    gaps = [_minutes(b - a) for a, b in zip(times, times[1:]) if b - a >= timedelta(minutes=30)]
    ages = [r["newest_minutes"] for r in ran if isinstance(r.get("newest_minutes"), int)]
    skipped: dict[str, int] = {}
    for r in rounds:
        if not r.get("ran"):
            skipped[r.get("reason", "?")] = skipped.get(r.get("reason", "?"), 0) + 1
    return {
        "first": times[0] if times else None, "last": times[-1] if times else None,
        "rounds": len(rounds), "ran": len(ran), "skipped": skipped,
        "requests": requests, "refused": len(refused),
        "refused_share": (len(refused) / requests) if requests else None,
        "refused_at": {where: sum(1 for r in refused if r.get("blocked_at") == where)
                       for where in ("search", "job page")},
        "recover_median": int(statistics.median(recover)) if recover else None,
        "recover_max": max(recover) if recover else None,
        "gaps": len(gaps), "gap_longest": max(gaps) if gaps else None,
        "cards": sum(r.get("cards") or 0 for r in ran), "new": sum(r.get("new") or 0 for r in ran),
        "matched": sum(r.get("matched") or 0 for r in ran), "written": sum(r.get("written") or 0 for r in ran),
        "job_pages": sum(r.get("details_ok") or 0 for r in ran),
        "card_only": sum(r.get("card_only") or 0 for r in ran),
        "by_search": _by_search(ran),
        "newest_median": int(statistics.median(ages)) if ages else None,
        "waiting": (ran[-1].get("waiting") if ran else None),
        "errors": sum(1 for r in ran if r.get("error") and not r.get("blocked")),
    }


def _by_search(ran: list[dict[str, Any]]) -> dict[str, tuple[int, int]]:
    """Per search: how many times it answered, and the job cards it showed in all."""
    found: dict[str, tuple[int, int]] = {}
    for r in ran:
        for name, cards in (r.get("by_search") or {}).items():
            times, total = found.get(str(name), (0, 0))
            found[str(name)] = (times + 1, total + int(cards or 0))
    return found


def report(data: Path, hours: float | None, out=None) -> int:
    out = out or sys.stdout
    if hasattr(out, "reconfigure"):
        out.reconfigure(encoding="utf-8", errors="replace")
    rounds = read_rounds(data / "rounds.jsonl")
    now = datetime.now(timezone.utc)
    if hours:
        rounds = [r for r in rounds if (parse_time(r.get("at")) or now) >= now - timedelta(hours=hours)]
    if not rounds:
        print("No rounds yet.", file=out)
        return 0
    s = summarise(rounds)
    span = _minutes(s["last"] - s["first"]) / 60 if s["first"] and s["last"] else 0
    print(f"Home worker report: {s['first']:%d %b %H:%M} to {s['last']:%d %b %H:%M} UTC ({span:.1f} hours)", file=out)
    skipped = ", ".join(f"{k} {v}" for k, v in sorted(s["skipped"].items())) or "none"
    print(f"Rounds: {s['ran']} ran, skipped: {skipped}", file=out)
    print(f"Gaps of 30+ minutes (laptop asleep or off): {s['gaps']}"
          + (f", longest {s['gap_longest']} min" if s["gaps"] else ""), file=out)
    share = s["refused_share"]
    print(f"Requests: {s['requests']}, refused: {s['refused']}"
          + (f" ({share:.1%}; target under {BLOCKED_TARGET:.0%}: {'met' if share < BLOCKED_TARGET else 'NOT met'})"
             if share is not None else ""), file=out)
    print(f"Refused at: search {s['refused_at']['search']}, job page {s['refused_at']['job page']}", file=out)
    if s["recover_median"] is not None:
        print(f"After a refusal, the next good round came after {s['recover_median']} min (median), "
              f"{s['recover_max']} min at most", file=out)
    print(f"Found: {s['cards']} job cards, {s['new']} new, {s['matched']} passed the rules, "
          f"{s['job_pages']} job pages read, {s['card_only']} passed on without their page, "
          f"{s['written']} saved", file=out)
    for name, (times, cards) in sorted(s["by_search"].items()):
        print(f"  search {name}: answered {times} times, {cards / times:.0f} job cards a time", file=out)
    if s["newest_median"] is not None:
        print(f"Newest job on a round's pages: {s['newest_median']} min old (median)", file=out)
    print(f"Waiting for their page now: {s['waiting']}; rounds with another error: {s['errors']}", file=out)

    store_file = data / "pilot_store.json"
    if store_file.exists():
        from collector.pipeline.local_store import LocalStore

        jobs = sorted(LocalStore(store_file).jobs, key=lambda j: str(j.get("first_seen_at")), reverse=True)
        print(f"\nSaved in the pilot: {len(jobs)} jobs. The newest 40:", file=out)
        for job in jobs[:40]:
            seen, posted = job.get("first_seen_at"), job.get("posted_at")
            age = f"{_minutes(seen - posted):>4} min" if isinstance(seen, datetime) and isinstance(posted, datetime) else "       ?"
            scope = job.get("remote_scope") or ("remote" if job.get("is_remote") else "on site")
            how = "card" if "card_only" in (job.get("tags") or []) else "page"
            print(f"  {age} old when found | tier {job.get('tier')} | {scope:9s} | {how} | {str(job.get('title'))[:60]}"
                  f" | {str(job.get('company'))[:28]} | {str(job.get('location'))[:32]}", file=out)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="collector.home")
    parser.add_argument("--pilot", action="store_true", help="save nothing to the database")
    parser.add_argument("--report", action="store_true", help="print what the rounds so far did")
    parser.add_argument("--hours", type=float, help="with --report: only the last N hours")
    args = parser.parse_args(argv)
    if args.report:
        return report(DATA, args.hours)

    setup_home_logging(DATA)
    load_dotenv()
    with RoundLock(DATA / "round.lock") as lock:
        if not lock.held:
            log.info("home round skipped: the round before is still running")
            return 0
        return run_round(pilot=args.pilot)


if __name__ == "__main__":
    sys.exit(main())
