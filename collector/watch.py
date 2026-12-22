"""Health alerts on the phone: the collector tells the owner when it stops finding jobs.

A job tool that breaks quietly is worse than none: the owner keeps looking at a list that
no longer fills. After every cloud run this module looks for four kinds of trouble and
sends one ntfy message (collector/alerts.py) naming the new ones:

- a source that has failed several runs in a row for more than 2 hours;
- a source that runs without error but has found nothing for a day, when it used to
  (its feed or page has probably changed);
- the home LinkedIn worker silent, or refused by LinkedIn, for 6 hours;
- no job at all saved for 12 hours;
- the database near the free plan's 500 MB (past it Supabase makes it read-only).

A problem is reported once when it starts and again every 3 days while it lasts. The
settings row "health_alerts" remembers what was reported; a problem that goes away is
forgotten, so it is reported again if it returns. The collector cannot see its own
death: the Health page and the backup cron cover that.

Messages hold source names, hours and error types only: nothing about a job or the owner.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

from collector.log import describe_error

log = logging.getLogger("collector.watch")

ALERTS_KEY = "health_alerts"
HEARTBEAT_KEY = "home_worker"

FAIL_STREAK = 3
FAILING_AFTER = timedelta(hours=2)
SILENT_AFTER = timedelta(hours=24)
SILENT_RUNS = 30                      # or this many of the source's own intervals, if that is longer
RUNNING_WITHIN = timedelta(hours=6)   # "runs without error": a good run this recently (or within 2 intervals)
WORKER_AFTER = timedelta(hours=6)
WORKER_FORGET = timedelta(days=3)     # a worker silent this long was switched off on purpose
NO_JOBS_AFTER = timedelta(hours=12)
REPEAT_AFTER = timedelta(days=3)
DATABASE_LIMIT_MB = 500               # Supabase free plan
DATABASE_WARN_MB = 400
MAX_LINES = 8


@dataclass(frozen=True)
class Problem:
    key: str        # stable while the problem lasts, e.g. "failing:indeed"
    text: str       # one plain sentence for the phone


def _time(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, str) and value:
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    return None


def _hours(span: timedelta) -> str:
    hours = int(span.total_seconds() // 3600)
    return f"{hours} hours" if hours < 48 else f"{hours // 24} days"


def source_problems(rows: dict[str, dict[str, Any]], now: datetime) -> list[Problem]:
    found: list[Problem] = []
    for sid in sorted(rows):
        row = rows[sid]
        if not row.get("enabled"):
            continue
        last_ok = _time(row.get("last_ok_at"))
        last_run = _time(row.get("last_run_at"))
        if (row.get("fail_streak") or 0) >= FAIL_STREAK and last_run is not None:
            since = last_ok or last_run
            if last_ok is None or now - last_ok > FAILING_AFTER:
                error = str(row.get("last_error") or "").strip()[:60]
                found.append(Problem(f"failing:{sid}", f"{sid} has been failing for {_hours(now - since)}"
                                     + (f" ({error})." if error else ".")))
            continue
        nonempty = _time(row.get("last_nonempty_at"))
        interval = timedelta(minutes=int(row.get("interval_minutes") or 0))
        if nonempty is None or last_ok is None or row.get("last_count") \
                or now - last_ok > max(RUNNING_WITHIN, 2 * interval):
            continue
        quiet_for = max(SILENT_AFTER, SILENT_RUNS * interval)
        if now - nonempty > quiet_for:
            found.append(Problem(f"silent:{sid}", f"{sid} runs without error but has found nothing for "
                                                  f"{_hours(now - nonempty)}. Its feed or page may have changed."))
    return found


def worker_problems(heartbeat: Any, now: datetime) -> list[Problem]:
    if not isinstance(heartbeat, dict):
        return []
    seen = _time(heartbeat.get("seen_at"))
    if seen is None or now - seen > WORKER_FORGET:
        return []
    if now - seen > WORKER_AFTER:
        return [Problem("worker:silent", f"The home LinkedIn worker has been silent for {_hours(now - seen)}. "
                                         "Is the laptop on?")]
    ok = _time(heartbeat.get("ok_at"))
    if ok is not None and now - ok > WORKER_AFTER:
        return [Problem("worker:refused", f"LinkedIn has refused the home worker for {_hours(now - ok)}.")]
    return []


def job_problems(newest_job_at: Any, now: datetime) -> list[Problem]:
    newest = _time(newest_job_at)
    if newest is None or now - newest <= NO_JOBS_AFTER:
        return []       # an empty table is a new install, not a fault
    return [Problem("no_jobs", f"No new job has been saved for {_hours(now - newest)}.")]


def database_problems(megabytes: Any) -> list[Problem]:
    if isinstance(megabytes, bool) or not isinstance(megabytes, (int, float)) or megabytes < DATABASE_WARN_MB:
        return []
    return [Problem("database", f"The database is at {int(megabytes)} MB of its {DATABASE_LIMIT_MB} MB free limit.")]


def due(problems: list[Problem], reported: Any, now: datetime) -> tuple[list[Problem], dict[str, str]]:
    """(the problems to report now, the new "reported" record). A problem that is gone
    leaves the record; one already reported waits REPEAT_AFTER."""
    reported = reported if isinstance(reported, dict) else {}
    record: dict[str, str] = {}
    send: list[Problem] = []
    for problem in problems:
        last = _time(reported.get(problem.key))
        if last is None or now - last >= REPEAT_AFTER:
            send.append(problem)
            record[problem.key] = now.isoformat()
        else:
            record[problem.key] = last.isoformat()
    return send, record


def message(problems: list[Problem]) -> str:
    lines = [p.text for p in problems[:MAX_LINES]]
    if len(problems) > MAX_LINES:
        lines.append(f"And {len(problems) - MAX_LINES} more: see the Health page.")
    return "\n".join(lines)


class HealthWatch:
    """Called after each cloud run. Never raises: a failed alert must not fail the run."""

    def __init__(self, store: Any, ntfy: Any, dashboard_url: str | None = None,
                 client: httpx.Client | None = None) -> None:
        self.store = store
        self.ntfy = ntfy
        self.dashboard_url = (dashboard_url or "").rstrip("/") or None
        self.client = client

    def check(self, now: datetime | None = None) -> int:
        """The number of problems reported on this call."""
        if self.ntfy is None:
            return 0
        now = now or datetime.now(timezone.utc)
        try:
            settings = self.store.settings()
            problems = (source_problems(self.store.load_sources(), now)
                        + worker_problems(settings.get(HEARTBEAT_KEY), now)
                        + job_problems(self.store.newest_job_at(), now)
                        + database_problems(self._database_mb()))
            send, record = due(problems, settings.get(ALERTS_KEY), now)
            before = settings.get(ALERTS_KEY) if isinstance(settings.get(ALERTS_KEY), dict) else {}
            if send and not self._publish(send):
                return 0                      # not recorded: the next run tries again
            if record != before:
                self.store.set_setting(ALERTS_KEY, record)
        except Exception as exc:
            log.error("health watch failed: %s", describe_error(exc))
            return 0
        log.info("health watch: problems=%d reported=%d", len(problems), len(send))
        return len(send)

    def _database_mb(self) -> Any:
        try:
            return self.store.database_mb()
        except Exception:        # before migration 14 the function is missing: the other checks still run
            return None

    def _publish(self, problems: list[Problem]) -> bool:
        owns = self.client is None
        client = self.client or httpx.Client()
        try:
            self.ntfy.publish(client, "Job Hunter needs a look", message(problems),
                              click=f"{self.dashboard_url}/health" if self.dashboard_url else None,
                              tags=["warning"], priority=4)
            return True
        except Exception as exc:
            log.error("health alert not sent: %s", describe_error(exc))
            return False
        finally:
            if owns:
                client.close()
