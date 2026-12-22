"""One collector run.

1. Pick the sources that are due (each has its own interval).
2. Fetch them in parallel threads, each within its own time budget.
   One failing source never stops the run.
3. Screen each source as it arrives: drop posts already seen, apply the
   48-hour rule and the rules (prefilter, details, postfilter), then drop
   cross-source duplicates by fingerprint (before the model, to save calls).
4. Classify every survivor of the run together, in batches (the AI model step).
5. Per source: write the survivors, record everything as seen, update its row.
6. Record per-source counts in the runs table.

Lead sources (Source.kind == "leads", SCOPE.md section 5) share steps 1, 2, 5 and 6, but are
screened, checked and saved by collector/pipeline/leads.py instead of the job rules and model.
Their AI check runs before the job model step, because leads go stale within the hour.

Logs hold counts and source names only (see collector/log.py).
"""

from __future__ import annotations

import logging
import queue
import threading
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Iterator

import httpx

from collector.log import describe_error
from collector.pipeline.application import application_evidence
from collector.pipeline.normalise import fingerprint, is_fresh, provisional_title
from collector.pipeline.store import Store
from collector.sources.base import FetchContext, RawJob, Source, SourceTimeout, new_http_client
from collector.text import parse_time

log = logging.getLogger("collector.run")

DUE_SLACK = timedelta(seconds=60)          # the clock is every 5 minutes; runs take time
WINDOW_OVERLAP = timedelta(minutes=15)     # re-read a little before the last good run
MAX_WINDOW = timedelta(hours=48)
FIRST_COOLDOWN = timedelta(minutes=30)
MAX_COOLDOWN = timedelta(hours=6)
DETAILS_BUDGET_SECONDS = 60.0
DESCRIPTION_LIMIT = 20_000
FETCH_THREADS = 6
STUCK_GRACE_SECONDS = 15.0   # past the longest source deadline, before an unended fetch is given up


@dataclass
class SourceStats:
    fetched: int = 0
    new: int = 0
    fresh: int = 0
    matched: int = 0
    duplicates: int = 0
    written: int = 0
    unclassified: int = 0
    drafted: int = 0
    alerted: int = 0           # lead sources: phone alerts sent
    deferred: int = 0          # details ran out of time or were throttled: retried next run
    requests: int = 0
    seconds: float = 0.0
    baseline: bool = False
    error: str | None = None
    rejected: dict[str, int] = field(default_factory=dict)

    def reject(self, reason: str) -> None:
        self.rejected[reason] = self.rejected.get(reason, 0) + 1


@dataclass
class Decision:
    """What a rules or model stage says about one job."""
    keep: bool
    reason: str = ""          # short code for the counts, e.g. "title"; never post text
    updates: dict[str, Any] = field(default_factory=dict)  # fields for the jobs row


@dataclass
class Candidate:
    """A job that passed the rules and is not a duplicate: it goes to the model."""
    source: str
    job: RawJob
    title: str
    updates: dict[str, Any]
    fp: str
    verdict: Any = None                                   # the model's checked answer, if any
    contact: dict[str, str] = field(default_factory=dict) # checked email, first name, hook (for drafts)
    merge_into: str | None = None   # a duplicate of this saved job id, sent to the model only for its email


# A filter stage: (job, title) -> Decision.
Stage = Callable[[RawJob, str], Decision]
# The model stage: all candidates of a run -> one Decision each, in order.
Classify = Callable[[list[Candidate]], list[Decision]]
# Optional observer for reports: (source id, job, title, outcome, candidate or None).
Trace = Callable[[str, RawJob, str, str, "Candidate | None"], None]


def keep_all(job: RawJob, title: str) -> Decision:
    return Decision(True)


@dataclass
class Pipeline:
    prefilter: Stage = keep_all    # cheap rules before details (title, seniority words, place)
    postfilter: Stage = keep_all   # rules after details (years, place, language, blocklist)
    classify: Classify | None = None                      # the AI model step
    drafts: Callable[[list[tuple[str, Candidate]]], int] | None = None  # (job id, candidate) -> drafts made
    after_write: Callable[[list[RawJob]], None] | None = None  # e.g. board auto-grow
    after_run: Callable[[], None] | None = None           # e.g. classify jobs saved unclassified
    trace: Trace | None = None
    leads: Any = None   # collector.pipeline.leads.LeadPipeline for lead sources; a model-less one if None


def _as_time(value: Any) -> datetime | None:
    return parse_time(value) if value else None


def is_due(source: Source, row: dict[str, Any], now: datetime) -> bool:
    if not row.get("enabled", True):
        return False
    if _cooling_down(row, now):
        return False
    last = _as_time(row.get("last_run_at"))
    if last is None:
        return True
    minutes = source.interval_minutes(now, int(row.get("interval_minutes") or source.default_interval_minutes))
    return now - last >= timedelta(minutes=minutes) - DUE_SLACK


def _cooling_down(row: dict[str, Any], now: datetime) -> bool:
    until = _as_time(row.get("cooldown_until"))
    return until is not None and until > now


def _cooldown_until(now: datetime, previous: dict[str, Any], response: httpx.Response,
                    source: Source | None = None) -> datetime:
    """When a throttled source may run again: the first wait, doubled for each refusal in a row,
    up to the longest wait. A source can set its own two limits (the home worker waits less)."""
    first = timedelta(minutes=source.first_cooldown_minutes) if source and source.first_cooldown_minutes \
        else FIRST_COOLDOWN
    longest = timedelta(minutes=source.max_cooldown_minutes) if source and source.max_cooldown_minutes \
        else MAX_COOLDOWN
    # An expired cooldown remains recorded until a successful run clears it.
    streak = int(previous.get("fail_streak") or 0) if previous.get("cooldown_until") else 0
    until = now + min(first * 2 ** min(streak, 6), longest)
    hint = response.headers.get("Retry-After", "").strip()
    try:
        retry_at = now + timedelta(seconds=int(hint)) if hint.isascii() and hint.isdecimal() else _as_time(hint)
    except (OverflowError, ValueError):
        retry_at = None
    return max(until, retry_at) if retry_at else until


def window_start(row: dict[str, Any], now: datetime) -> datetime:
    """Fetch posts newer than this: a little before the last good run, at most 48 hours back."""
    last_ok = _as_time(row.get("last_ok_at"))
    oldest = now - MAX_WINDOW
    if last_ok is None:
        return oldest
    return max(oldest, last_ok - WINDOW_OVERLAP)


def job_row(job: RawJob, title: str, fp: str, now: datetime, updates: dict[str, Any]) -> dict[str, Any]:
    row = {
        "source": job.source,
        "source_id": job.source_id,
        "fingerprint": fp,
        "url": job.url,
        "apply_url": job.apply_url,
        "title": title,
        "company": job.company,
        "location": job.location,
        "is_remote": bool(job.is_remote),
        "employment_type": (job.employment_type or "").strip().lower()[:40] or None,
        "tier": 1 if job.is_remote else 3,
        "tags": [],
        "description": (job.description or "")[:DESCRIPTION_LIMIT],
        # No post time: the first-seen time (SPEC.md section 4, rule 2). A future date is a source error.
        "posted_at": min(job.posted_at, now) if job.posted_at else now,
        "first_seen_at": now,
        "kind": "manual",
    }
    row.update(updates)
    return row


def _fetch(source: Source, ctx: FetchContext) -> tuple[list[RawJob], float]:
    started = time.monotonic()
    jobs = source.fetch(ctx)
    return jobs, time.monotonic() - started


class SourceStuck(Exception):
    """A source's fetch did not end within its own time plus a grace. Given up for this run."""


class SourceNotStarted(Exception):
    """A source never got a thread, because fetches that did not end held them all."""


def _fetch_all(due: list[str], sources: dict[str, Source],
               contexts: dict[str, FetchContext]) -> Iterator[tuple[str, Any, Exception | None]]:
    """Fetch the due sources on a few threads and give (source id, result, error) as each ends.

    One source must never hold up a run. Each source has its own deadline, but a deadline
    only acts between requests: an answer that never ends, or minutes of work on one odd
    answer, would keep a run waiting for ever, and the next run, and the next. So the wait
    ends a little after the longest deadline and a fetch still going is reported as
    SourceStuck. Each source is judged by its own deadline. The threads are daemon threads:
    one still busy cannot keep the process from ending."""
    todo: queue.SimpleQueue[str] = queue.SimpleQueue()
    for sid in due:
        todo.put(sid)
    done: queue.SimpleQueue[tuple[str, Any, Exception | None]] = queue.SimpleQueue()
    over = threading.Event()
    started: set[str] = set()
    gave_up: set[str] = set()

    def work() -> None:
        while not over.is_set():
            try:
                sid = todo.get_nowait()
            except queue.Empty:
                return
            if sid in gave_up:      # its time passed while it waited for a thread: do not start it now
                continue
            started.add(sid)
            try:
                done.put((sid, _fetch(sources[sid], contexts[sid]), None))
            except Exception as exc:
                done.put((sid, None, exc))

    for n in range(min(FETCH_THREADS, len(due))):
        threading.Thread(target=work, name=f"fetch_{n}", daemon=True).start()
    waiting = set(due)
    while waiting:
        next_limit = min(contexts[sid].deadline for sid in waiting) + STUCK_GRACE_SECONDS
        try:
            sid, value, exc = done.get(timeout=max(0.0, next_limit - time.monotonic()))
        except queue.Empty:
            moment = time.monotonic()
            for late in [s for s in due if s in waiting and contexts[s].deadline + STUCK_GRACE_SECONDS <= moment]:
                waiting.discard(late)
                gave_up.add(late)
                yield late, None, SourceStuck() if late in started else SourceNotStarted()
            continue
        if sid in waiting:          # an answer that comes after its source was given up is dropped
            waiting.discard(sid)
            yield sid, value, exc
    over.set()


@dataclass
class SourceWork:
    """One source's state between screening and writing."""
    candidates: list[Candidate] = field(default_factory=list)
    seen_now: list[str] = field(default_factory=list)   # keys to record as seen after writing
    deferred: set[str] = field(default_factory=set)     # keys to retry next run (details ran out of time)
    done: bool = False                                  # baseline run: nothing to write


def screen_source(
    store: Store,
    sid: str,
    source: Source,
    row: dict[str, Any],
    raw: list[RawJob],
    ctx: FetchContext,
    now: datetime,
    pipeline: Pipeline,
    stats: SourceStats,
    claimed: set[str],
) -> SourceWork:
    """Steps 1 to 5 for one source. `claimed` holds the fingerprints taken earlier in this run."""
    work = SourceWork()
    stats.fetched = len(raw)
    trace = pipeline.trace

    def reject(job: RawJob, title: str, reason: str) -> None:
        stats.reject(reason)
        if trace:
            trace(sid, job, title, f"rejected:{reason}", None)

    # 1. Duplicates by source ID (also inside this batch).
    by_key: dict[str, RawJob] = {}
    for job in raw:
        by_key.setdefault(job.seen_key, job)
    unseen = store.filter_unseen(list(by_key))
    new = [job for key, job in by_key.items() if key in unseen]
    stats.new = len(new)

    # 2. First run of a source without post times: record what exists, show nothing.
    if not source.gives_post_time and _as_time(row.get("last_ok_at")) is None:
        stats.baseline = True
        work.seen_now = [job.seen_key for job in new]
        work.done = True
        return work

    # 3. Freshness.
    fresh = [job for job in new if is_fresh(job, now)]
    stats.fresh = len(fresh)
    work.seen_now.extend(job.seen_key for job in new)

    # 4. Cheap rules, then full text for the survivors that need it, then the rest.
    survivors: list[tuple[RawJob, str, dict[str, Any]]] = []
    ctx.deadline = time.monotonic() + (source.details_budget_seconds or DETAILS_BUDGET_SECONDS)
    for job in fresh:
        title = provisional_title(job)
        try:
            decision = pipeline.prefilter(job, title)
        except Exception as exc:  # one odd post never fails the whole source
            log.warning("source=%s prefilter error: %s", sid, describe_error(exc))
            decision = Decision(False, "rule_error")
        if not decision.keep:
            reject(job, title, decision.reason or "prefilter")
            continue
        updates = dict(decision.updates)
        if job.details_needed:
            try:
                job = source.fetch_details(ctx, job)
            except SourceTimeout:
                work.deferred.add(job.seen_key)
                stats.deferred += 1
                continue
            except (httpx.HTTPError, ValueError, KeyError) as exc:
                reject(job, title, "details_" + describe_error(exc).split()[0])
                continue
        try:
            decision = pipeline.postfilter(job, updates.get("title", title))
        except Exception as exc:
            log.warning("source=%s postfilter error: %s", sid, describe_error(exc))
            decision = Decision(False, "rule_error")
        if not decision.keep:
            reject(job, title, decision.reason or "postfilter")
            continue
        updates.update(decision.updates)
        survivors.append((job, updates.get("title", title), updates))
    stats.matched = len(survivors)

    # 5. Cross-source duplicates: the earliest copy wins (this run first, then earlier runs).
    fresh_in_run: list[Candidate] = []
    for job, title, updates in survivors:
        fp = fingerprint(job, title)
        if fp in claimed:
            stats.duplicates += 1
            if trace:
                trace(sid, job, title, "duplicate", None)
            continue
        claimed.add(fp)
        fresh_in_run.append(Candidate(sid, job, title, updates, fp))
    if fresh_in_run:
        unseen_fps = store.filter_unseen([f"fp:{c.fp}" for c in fresh_in_run])
        earlier = [c for c in fresh_in_run if f"fp:{c.fp}" not in unseen_fps]
        if earlier:
            kept = store.jobs_by_fingerprint([c.fp for c in earlier])
            for dup in earlier:
                stats.duplicates += 1
                if trace:
                    trace(sid, dup.job, dup.title, "duplicate", None)
                original = kept.get(dup.fp)
                if not original or original.get("source") == "himalayas":
                    continue
                # Prefer the company's own link for applying.
                if not original.get("apply_url") and dup.job.apply_url:
                    store.update_job(original["id"], {"apply_url": dup.job.apply_url})
                # The kept copy has no draft but this one may hold an email: ask the model.
                if (pipeline.drafts and original.get("kind") == "manual"
                        and application_evidence(dup.job.description or "")):
                    dup.merge_into = original["id"]
        work.candidates = [c for c in fresh_in_run
                           if f"fp:{c.fp}" in unseen_fps or c.merge_into is not None]
    return work


def write_source(
    store: Store,
    sid: str,
    work: SourceWork,
    decisions: list[Decision],
    now: datetime,
    pipeline: Pipeline,
    stats: SourceStats,
) -> None:
    """Step 6 for one source: write what the model kept, then record everything as seen."""
    rows: list[dict[str, Any]] = []
    written_jobs: list[RawJob] = []
    kept: list[Candidate] = []
    merges: list[tuple[str, Candidate]] = []
    for cand, decision in zip(work.candidates, decisions):
        if cand.merge_into is not None:
            # A duplicate: never saved again; only its checked email can add a draft to the kept job.
            if decision.keep and cand.contact.get("email"):
                cand.updates = {**cand.updates, **decision.updates}
                merges.append((cand.merge_into, cand))
            continue
        if not decision.keep:
            stats.reject(decision.reason or "model")
            if pipeline.trace:
                pipeline.trace(sid, cand.job, cand.title, f"rejected:{decision.reason or 'model'}", cand)
            continue
        updates = {**cand.updates, **decision.updates}
        cand.updates = updates
        if "unclassified" in (updates.get("tags") or []):
            stats.unclassified += 1
        rows.append(job_row(cand.job, cand.title, cand.fp, now, updates))
        written_jobs.append(cand.job)
        kept.append(cand)
        if pipeline.trace:
            pipeline.trace(sid, cand.job, updates.get("title", cand.title), "kept", cand)
    inserted = store.insert_jobs(rows) if rows else []
    stats.written = len(inserted)
    work.seen_now.extend(f"fp:{c.fp}" for c in work.candidates)
    store.mark_seen([key for key in work.seen_now if key not in work.deferred])
    if pipeline.drafts:
        ids = {(r["source"], r["source_id"]): r["id"] for r in inserted}
        pairs = [(ids[(c.job.source, c.job.source_id)], c) for c in kept
                 if (c.job.source, c.job.source_id) in ids and c.contact.get("email")]
        try:
            stats.drafted = pipeline.drafts(pairs + merges) if pairs or merges else 0
        except Exception as exc:  # a draft problem never loses the saved jobs
            log.error("source=%s drafts failed: %s", sid, describe_error(exc))
    if pipeline.after_write and written_jobs:
        pipeline.after_write(written_jobs)


def _classify_all(pipeline: Pipeline, works: dict[str, SourceWork]) -> dict[str, list[Decision]]:
    cands = [c for w in works.values() for c in w.candidates]
    decisions: list[Decision]
    if not cands or pipeline.classify is None:
        decisions = [Decision(True) for _ in cands]
    else:
        try:
            decisions = pipeline.classify(cands)
            if len(decisions) != len(cands):
                raise ValueError("classify returned the wrong number of decisions")
        except Exception as exc:  # the model never blocks the pipeline
            log.error("model step failed, saving jobs unclassified: %s", describe_error(exc))
            decisions = [Decision(True, updates={
                "tags": list(c.updates.get("tags") or []) + ["unclassified"], "classified_by": "rules"})
                for c in cands]
    out: dict[str, list[Decision]] = {}
    i = 0
    for sid, w in works.items():
        out[sid] = decisions[i:i + len(w.candidates)]
        i += len(w.candidates)
    return out


def run_collector(
    store: Store,
    sources: dict[str, Source],
    trigger: str,
    *,
    now: datetime | None = None,
    only: set[str] | None = None,
    pipeline: Pipeline | None = None,
    client: httpx.Client | None = None,
) -> dict[str, Any]:
    now = now or datetime.now(timezone.utc)
    pipeline = pipeline or Pipeline()
    lead_sids = {sid for sid, s in sources.items() if getattr(s, "kind", "jobs") == "leads"}
    leads = pipeline.leads
    if leads is None and lead_sids:
        from collector.pipeline.leads import LeadPipeline
        leads = LeadPipeline(store)   # no model: lead posts wait for a run that has one
    store.ensure_sources({sid: s.default_interval_minutes for sid, s in sources.items()},
                         {sid for sid, s in sources.items() if not s.default_enabled},
                         {sid: "leads" for sid in lead_sids})
    rows = store.load_sources()
    if only:
        due = [sid for sid in sources if sid in only and not _cooling_down(rows.get(sid, {}), now)]
    else:
        due = [sid for sid, s in sources.items() if is_due(s, rows.get(sid, {}), now)]
        gated = {sid for sid in due if sources[sid].requires_setting}
        if gated:  # e.g. the LinkedIn Apify fallback runs only while its Settings switch is on
            settings = store.settings()
            due = [sid for sid in due
                   if sid not in gated or (settings.get(sources[sid].requires_setting) is True
                                           and sources[sid].ready(settings, now))]
    run_id = store.start_run(trigger)
    log.info("run start: trigger=%s sources_due=%d", trigger, len(due))

    all_stats: dict[str, SourceStats] = {sid: SourceStats() for sid in due}
    works: dict[str, SourceWork] = {}   # screened sources, in the order they finished
    lead_works: dict[str, Any] = {}     # screened lead sources (collector.pipeline.leads.LeadWork)
    claimed: set[str] = set()

    def record_failure(sid: str, exc: Exception) -> None:
        stats = all_stats[sid]
        stats.error = describe_error(exc)
        try:
            previous = rows.get(sid, {})
            values = {
                "last_run_at": now,
                "fail_streak": int(previous.get("fail_streak") or 0) + 1,
                "last_error": stats.error,
            }
            throttle = contexts[sid].throttle if sources[sid].back_off_when_throttled else None
            if throttle:
                if not previous.get("cooldown_until"):
                    values["fail_streak"] = 1
                values["cooldown_until"] = _cooldown_until(now, previous, throttle.response, sources[sid])
            store.update_source(sid, values)
        except Exception as store_exc:
            log.error("source=%s could not record failure: %s", sid, describe_error(store_exc))

    owns_client = client is None
    http = client or new_http_client()
    contexts: dict[str, FetchContext] = {}
    try:
        contexts = {
            sid: FetchContext(http, now, window_start(rows.get(sid, {}), now),
                              _as_time(rows.get(sid, {}).get("last_ok_at")),
                              sources[sid].timeout_seconds, state={"store": store})
            for sid in due
        }
        for sid, fetched, fetch_error in _fetch_all(list(due), sources, contexts):
            stats = all_stats[sid]
            try:
                if fetch_error is not None:
                    raise fetch_error
                raw, seconds = fetched
                stats.seconds = round(seconds, 1)
                if sid in lead_sids:
                    lead_works[sid] = leads.screen(sid, sources[sid], rows.get(sid, {}), raw,
                                                   contexts[sid], now, stats)
                else:
                    works[sid] = screen_source(store, sid, sources[sid], rows.get(sid, {}), raw,
                                               contexts[sid], now, pipeline, stats, claimed)
            except SourceNotStarted as exc:   # it did nothing wrong: it stays due, with no failure recorded
                stats.error = describe_error(exc)
            except Exception as exc:  # one source never stops the run
                if isinstance(exc, SourceStuck):
                    log.warning("source=%s did not end in time: given up for this run", sid)
                record_failure(sid, exc)
    finally:
        if owns_client:
            http.close()

    def mark_ok(sid: str) -> None:
        stats = all_stats[sid]
        if sources[sid].back_off_when_throttled and contexts[sid].throttle:
            record_failure(sid, contexts[sid].throttle)
            return
        store.update_source(sid, {
            "last_run_at": now, "last_ok_at": now, "last_count": stats.fetched,
            "fail_streak": 0, "last_error": None,
            **({"last_nonempty_at": now} if stats.fetched else {}),
            **({"cooldown_until": None} if rows.get(sid, {}).get("cooldown_until") else {}),
        })

    if lead_works:
        try:
            leads.check(lead_works)   # before the job model step: leads go stale within the hour
        except Exception as exc:      # posts without an answer are tried again next run
            log.error("lead check failed: %s", describe_error(exc))
    decisions = _classify_all(pipeline, works)
    for sid, lead_work in lead_works.items():
        try:
            leads.write(sid, lead_work, now, all_stats[sid])
            mark_ok(sid)
        except Exception as exc:
            record_failure(sid, exc)
    for sid, work in works.items():
        stats = all_stats[sid]
        try:
            write_source(store, sid, work, decisions[sid], now, pipeline, stats)
            mark_ok(sid)
        except Exception as exc:
            record_failure(sid, exc)
    if lead_works:
        try:
            for sid, count in leads.after_writes(now).items():
                if sid in all_stats:
                    all_stats[sid].alerted += count
        except Exception as exc:  # an alert problem never fails the run
            log.error("lead alerts failed: %s", describe_error(exc))
    for sid in due:
        all_stats[sid].requests = contexts[sid].requests if sid in contexts else 0
        _log_source(sid, all_stats[sid])

    if pipeline.after_run:
        try:
            pipeline.after_run()
        except Exception as exc:
            log.error("after-run step failed: %s", describe_error(exc))

    summary = {sid: asdict(s) for sid, s in all_stats.items()}
    totals = {
        "sources": len(due),
        "failed": sum(1 for s in all_stats.values() if s.error),
        "written": sum(s.written for sid, s in all_stats.items() if sid not in lead_sids),   # jobs
        "drafted": sum(s.drafted for s in all_stats.values()),
        "unclassified": sum(s.unclassified for sid, s in all_stats.items() if sid not in lead_sids),
        "leads": sum(all_stats[sid].written for sid in due if sid in lead_sids),
        "leads_unchecked": sum(all_stats[sid].unclassified for sid in due if sid in lead_sids),
        "alerted": sum(s.alerted for s in all_stats.values()),
    }
    store.finish_run(run_id, {"sources": summary, "totals": totals})
    log.info("run done: sources=%d failed=%d written=%d unclassified=%d leads=%d leads_unchecked=%d alerted=%d",
             totals["sources"], totals["failed"], totals["written"], totals["unclassified"],
             totals["leads"], totals["leads_unchecked"], totals["alerted"])
    return {"sources": summary, "totals": totals}


def _log_source(sid: str, s: SourceStats) -> None:
    if s.error:
        log.warning("source=%s FAILED: %s (requests=%d)", sid, s.error, s.requests)
        return
    rejected = " ".join(f"{k}={v}" for k, v in sorted(s.rejected.items()))
    log.info(
        "source=%s fetched=%d new=%d fresh=%d matched=%d duplicates=%d written=%d drafted=%d "
        "alerted=%d unclassified=%d deferred=%d requests=%d seconds=%.1f%s%s",
        sid, s.fetched, s.new, s.fresh, s.matched, s.duplicates, s.written, s.drafted, s.alerted,
        s.unclassified, s.deferred, s.requests, s.seconds, " baseline" if s.baseline else "",
        f" rejected[{rejected}]" if rejected else "",
    )
