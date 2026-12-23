"""Where the collector reads and writes state. SupabaseStore is the real one;
MemoryStore backs tests and --dry-run / --fixtures runs."""

from __future__ import annotations

import copy
from datetime import date, datetime, timezone
from typing import Any, Iterable, Protocol

from collector.db import Supabase

CHUNK = 500  # keys per request


def _chunks(items: list, size: int = CHUNK) -> Iterable[list]:
    for i in range(0, len(items), size):
        yield items[i:i + size]


def _iso(value: Any) -> Any:
    return value.isoformat() if isinstance(value, datetime) else value


class Store(Protocol):
    def ensure_sources(self, defaults: dict[str, int], disabled: set[str] = frozenset(),
                       kinds: dict[str, str] | None = None) -> None: ...
    def load_sources(self) -> dict[str, dict[str, Any]]: ...
    def update_source(self, source_id: str, values: dict[str, Any]) -> None: ...
    def filter_unseen(self, keys: list[str]) -> set[str]: ...
    def mark_seen(self, keys: list[str]) -> None: ...
    def jobs_by_fingerprint(self, fingerprints: list[str]) -> dict[str, dict[str, Any]]: ...
    def recent_job_ids(self, source: str, since: datetime, limit: int) -> list[str]: ...
    def newest_job_at(self) -> str | None: ...
    def database_mb(self) -> int | None: ...
    def insert_jobs(self, rows: list[dict[str, Any]]) -> list[dict[str, Any]]: ...
    def update_job(self, job_id: str, values: dict[str, Any]) -> None: ...
    def start_run(self, trigger: str) -> int | None: ...
    def finish_run(self, run_id: int | None, stats: dict[str, Any]) -> None: ...
    def settings(self) -> dict[str, Any]: ...
    def set_setting(self, key: str, value: Any) -> None: ...
    def blocklist(self) -> list[dict[str, str]]: ...
    def boards_due(self, limit: int, now: datetime | None = None, *, only: list[str] | None = None,
                   skip: list[str] | None = None) -> list[dict[str, Any]]: ...
    def board_slugs(self) -> set[tuple[str, str]]: ...
    def update_boards(self, rows: list[dict[str, Any]]) -> None: ...
    def add_boards(self, rows: list[dict[str, Any]]) -> None: ...
    def usage(self, days: list[date], prefix: str) -> dict[tuple[str, str], float]: ...
    def add_usage(self, day: date, key: str, amount: float) -> None: ...
    def unclassified_jobs(self, limit: int) -> list[dict[str, Any]]: ...
    def delete_job(self, job_id: str) -> None: ...
    def templates(self) -> dict[str, dict[str, Any]]: ...
    def emailed_addresses(self, emails: list[str]) -> set[str]: ...
    def insert_drafts(self, rows: list[dict[str, Any]]) -> list[dict[str, Any]]: ...
    # Project leads (migration 7)
    def insert_leads(self, rows: list[dict[str, Any]]) -> list[dict[str, Any]]: ...
    def add_lead_copies(self, rows: list[dict[str, str]]) -> int: ...
    def mark_lead_alerted(self, lead_id: str) -> bool: ...
    def count_lead_events(self, event: str, since: datetime) -> int: ...
    def count_leads(self, status: str) -> int: ...
    def top_new_leads(self, since: datetime, limit: int) -> list[dict[str, Any]]: ...
    def leads_needing_draft(self, min_score: int, since: datetime, max_tries: int, limit: int) -> list[dict[str, Any]]: ...
    def owner_projects(self) -> list[dict[str, Any]]: ...
    def business_brief(self, host: str) -> dict[str, Any] | None: ...
    def save_business_brief(self, host: str, brief: dict[str, Any]) -> None: ...
    def save_lead_research(self, lead_id: str, *, brief: dict[str, Any] | None, draft: dict[str, Any] | None,
                           tries: int | None, now: datetime) -> None:
        """Saves a brief and a draft when given. tries is the draft tries so far (saved plus one),
        or None when no draft was tried."""
    def leads_for_lane(self, sources: list[str], since: datetime, limit: int) -> list[dict[str, Any]]: ...
    def business_contacted(self, contact_key: str) -> bool: ...
    def save_lane_result(self, lead_id: str, *, result: str, route: str, route_detail: str | None,
                         business_url: str | None, contact_key: str | None, brief: dict[str, Any] | None) -> bool: ...


# What the brief and draft step reads of a lead.
LEAD_RESEARCH_COLUMNS = (
    "id,source,title,body,place,summary,work_kind,budget_text,deadline_text,route,route_detail,score,"
    "business_name,business_url,quote_expected,brief,draft_tries"
)

# What the Upwork lane reads of a lead (M17).
LANE_COLUMNS = "id,source,title,body,summary,score,business_name,business_url,other_urls,brief"
CONTACTED = ("replied", "won", "lost")

# Columns the model step needs to classify a saved job again.
RECLASSIFY_COLUMNS = (
    "id,source,source_id,url,apply_url,title,company,location,country,is_remote,"
    "remote_scope,region_note,employment_type,tier,tags,description,posted_at"
)


class SupabaseStore:
    def __init__(self, db: Supabase) -> None:
        self.db = db

    def ensure_sources(self, defaults: dict[str, int], disabled: set[str] = frozenset(),
                       kinds: dict[str, str] | None = None) -> None:
        """Create missing sources rows. Existing rows (and their switches) are left alone."""
        kinds = kinds or {}
        rows = [{"id": sid, "interval_minutes": minutes, "enabled": sid not in disabled,
                 "kind": kinds.get(sid, "jobs")}
                for sid, minutes in defaults.items()]
        self.db.insert("sources", rows, on_conflict="id", duplicates="ignore")

    def load_sources(self) -> dict[str, dict[str, Any]]:
        return {row["id"]: row for row in self.db.select("sources", {"select": "*"})}

    def update_source(self, source_id: str, values: dict[str, Any]) -> None:
        self.db.update("sources", {"id": f"eq.{source_id}"}, {k: _iso(v) for k, v in values.items()})

    def filter_unseen(self, keys: list[str]) -> set[str]:
        unseen: set[str] = set()
        for chunk in _chunks(sorted(set(keys))):
            unseen.update(self.db.rpc("filter_unseen", {"p_keys": chunk}) or [])
        return unseen

    def mark_seen(self, keys: list[str]) -> None:
        for chunk in _chunks(sorted(set(keys))):
            self.db.rpc("mark_seen", {"p_keys": chunk})

    def jobs_by_fingerprint(self, fingerprints: list[str]) -> dict[str, dict[str, Any]]:
        found: dict[str, dict[str, Any]] = {}
        for chunk in _chunks(sorted(set(fingerprints)), 100):
            rows = self.db.select("jobs", {
                "select": "id,source,fingerprint,apply_url,kind,first_seen_at",
                "fingerprint": f"in.({','.join(chunk)})",
                "order": "first_seen_at.asc",
            })
            for row in rows:
                found.setdefault(row["fingerprint"], row)  # the earliest copy
        return found

    def recent_job_ids(self, source: str, since: datetime, limit: int) -> list[str]:
        rows = self.db.select("jobs", {
            "select": "source_id",
            "source": f"eq.{source}",
            "first_seen_at": f"gte.{since.isoformat()}",
            "order": "first_seen_at.desc,id.desc",
            "limit": str(limit),
        })
        return [row["source_id"] for row in rows]

    def newest_job_at(self) -> str | None:
        """When the newest job was saved (the health watch); None for an empty table."""
        rows = self.db.select("jobs", {"select": "first_seen_at", "order": "first_seen_at.desc", "limit": "1"})
        return rows[0]["first_seen_at"] if rows else None

    def database_mb(self) -> int | None:
        """The database's size in MB (migration 14), for the health watch."""
        value = self.db.rpc("database_mb")
        return int(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None

    def insert_jobs(self, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """The rows actually inserted (id, source, source_id); duplicates are skipped."""
        inserted: list[dict[str, Any]] = []
        for chunk in _chunks(rows, 200):
            inserted += self.db.insert(
                "jobs", [{k: _iso(v) for k, v in r.items()} for r in chunk],
                on_conflict="source,source_id", duplicates="ignore", returning=True,
                select="id,source,source_id",
            )
        return inserted

    def update_job(self, job_id: str, values: dict[str, Any]) -> None:
        self.db.update("jobs", {"id": f"eq.{job_id}"}, {k: _iso(v) for k, v in values.items()})

    def start_run(self, trigger: str) -> int | None:
        rows = self.db.insert("runs", {"trigger": trigger}, returning=True)
        return rows[0]["id"] if rows else None

    def finish_run(self, run_id: int | None, stats: dict[str, Any]) -> None:
        if run_id is not None:
            self.db.update("runs", {"id": f"eq.{run_id}"}, {"finished_at": datetime.now(timezone.utc).isoformat(), "stats": stats})

    def settings(self) -> dict[str, Any]:
        return {row["key"]: row["value"] for row in self.db.select("settings", {"select": "key,value"})}

    def set_setting(self, key: str, value: Any) -> None:
        """Write one settings row (the home worker's heartbeat). The value is stored as JSON."""
        self.db.insert("settings", {"key": key, "value": value}, on_conflict="key", duplicates="merge")

    def blocklist(self) -> list[dict[str, str]]:
        return self.db.select("blocklist", {"select": "kind,value"})

    def boards_due(self, limit: int, now: datetime | None = None, *, only: list[str] | None = None,
                   skip: list[str] | None = None) -> list[dict[str, Any]]:
        """The enabled boards whose next poll time has passed, the longest overdue first
        (migration 11). only/skip: board systems to keep to, or to leave out."""
        now = now or datetime.now(timezone.utc)
        params = {
            "select": "ats,slug,company,fail_streak,last_polled_at,jobs_open,relevant_open,last_fresh_at,last_match_at",
            "enabled": "is.true",
            "next_poll_at": f"lte.{_iso(now)}",
            "order": "next_poll_at.asc",
            "limit": str(min(limit, 1000)),   # the API returns at most 1,000 rows a request
        }
        if only:
            params["ats"] = f"in.({','.join(only)})"
        elif skip:
            params["ats"] = f"not.in.({','.join(skip)})"
        return self.db.select("ats_boards", params)

    def board_slugs(self) -> set[tuple[str, str]]:
        return {(r["ats"], r["slug"]) for r in self.db.select("ats_boards", {"select": "ats,slug"})}

    def update_boards(self, rows: list[dict[str, Any]]) -> None:
        # Group by key set: one upsert per shape.
        shapes: dict[tuple, list] = {}
        for row in rows:
            shapes.setdefault(tuple(sorted(row)), []).append({k: _iso(v) for k, v in row.items()})
        for batch in shapes.values():
            self.db.insert("ats_boards", batch, on_conflict="ats,slug", duplicates="merge")

    def add_boards(self, rows: list[dict[str, Any]]) -> None:
        if rows:
            rows = [{k: _iso(v) for k, v in row.items()} for row in rows]
            self.db.insert("ats_boards", rows, on_conflict="ats,slug", duplicates="ignore")

    def usage(self, days: list[date], prefix: str) -> dict[tuple[str, str], float]:
        if not days:
            return {}
        rows = self.db.select("usage", {
            "select": "day,key,amount",
            "day": f"in.({','.join(d.isoformat() for d in days)})",
            "key": f"like.{prefix}*",
        })
        return {(r["day"], r["key"]): float(r["amount"]) for r in rows}

    def add_usage(self, day: date, key: str, amount: float) -> None:
        self.db.rpc("add_usage", {"p_day": day.isoformat(), "p_key": key, "p_amount": amount})

    def unclassified_jobs(self, limit: int) -> list[dict[str, Any]]:
        return self.db.select("jobs", {
            "select": RECLASSIFY_COLUMNS,
            "tags": "cs.{unclassified}",
            "status": "eq.new",
            "order": "first_seen_at.desc",
            "limit": str(limit),
        })

    def delete_job(self, job_id: str) -> None:
        self.db.delete("jobs", {"id": f"eq.{job_id}"})

    def templates(self) -> dict[str, dict[str, Any]]:
        return {r["track"]: r for r in self.db.select("templates", {"select": "track,subject,body,cv_file"})}

    def emailed_addresses(self, emails: list[str]) -> set[str]:
        found: set[str] = set()
        for chunk in _chunks(sorted({e.lower() for e in emails}), 50):
            quoted = ",".join('"' + e.replace('"', "") + '"' for e in chunk)
            rows = self.db.select("drafts", {
                "select": "to_email", "to_email": f"in.({quoted})", "state": "in.(sending,sent)",
            })
            found.update(r["to_email"].lower() for r in rows)
        return found

    def insert_drafts(self, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return (self.db.rpc("create_review_drafts", {"p_rows": rows}) or []) if rows else []

    # ---- project leads ----

    def insert_leads(self, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Save leads and log each as found (create_leads). Returns id, source, source_id of the new ones."""
        inserted: list[dict[str, Any]] = []
        for chunk in _chunks(rows, 100):
            inserted += self.db.rpc("create_leads", {"p_rows": chunk}) or []
        return inserted

    def add_lead_copies(self, rows: list[dict[str, str]]) -> int:
        return int(self.db.rpc("add_lead_copies", {"p_rows": rows}) or 0) if rows else 0

    def mark_lead_alerted(self, lead_id: str) -> bool:
        return self.db.rpc("mark_lead_alerted", {"p_lead_id": lead_id}) is True

    def count_lead_events(self, event: str, since: datetime) -> int:
        rows = self.db.select("lead_events", {
            "select": "id", "event": f"eq.{event}", "at": f"gte.{since.isoformat()}", "limit": "1000",
        })
        return len(rows)

    def count_leads(self, status: str) -> int:
        return len(self.db.select("leads", {"select": "id", "status": f"eq.{status}", "limit": "5000"}))

    def top_new_leads(self, since: datetime, limit: int) -> list[dict[str, Any]]:
        return self.db.select("leads", {
            "select": "title,place,source,score",
            "status": "eq.new",
            "first_seen_at": f"gte.{since.isoformat()}",
            "order": "score.desc,posted_at.desc",
            "limit": str(limit),
        })

    def leads_needing_draft(self, min_score: int, since: datetime, max_tries: int, limit: int) -> list[dict[str, Any]]:
        return self.db.select("leads", {
            "select": LEAD_RESEARCH_COLUMNS,
            "status": "eq.new",
            "draft_at": "is.null",
            "draft_tries": f"lt.{max_tries}",
            "score": f"gte.{min_score}",
            "first_seen_at": f"gte.{since.isoformat()}",
            "order": "score.desc,posted_at.desc",
            "limit": str(limit),
        })

    def owner_projects(self) -> list[dict[str, Any]]:
        return self.db.select("owner_projects", {"select": "*", "order": "id.asc"})

    def business_brief(self, host: str) -> dict[str, Any] | None:
        rows = self.db.select("business_briefs", {"select": "brief", "host": f"eq.{host}"})
        return rows[0]["brief"] if rows else None

    def save_business_brief(self, host: str, brief: dict[str, Any]) -> None:
        self.db.insert("business_briefs", {"host": host, "brief": brief}, on_conflict="host", duplicates="ignore")

    def save_lead_research(self, lead_id: str, *, brief: dict[str, Any] | None, draft: dict[str, Any] | None,
                           tries: int | None, now: datetime) -> None:
        values: dict[str, Any] = {} if tries is None else {"draft_tries": tries + 1}
        if brief is not None:
            values.update(brief=brief, brief_at=now.isoformat())
        if draft is not None:
            values.update(draft=draft, draft_at=now.isoformat())
        if values:
            self.db.update("leads", {"id": f"eq.{lead_id}"}, values)

    def leads_for_lane(self, sources: list[str], since: datetime, limit: int) -> list[dict[str, Any]]:
        return self.db.select("leads", {
            "select": LANE_COLUMNS,
            "source": f"in.({','.join(sources)})",
            "status": "eq.new",
            "lane_at": "is.null",
            "first_seen_at": f"gte.{since.isoformat()}",
            "order": "score.desc,posted_at.desc",
            "limit": str(limit),
        })

    def business_contacted(self, contact_key: str) -> bool:
        rows = self.db.select("leads", {
            "select": "id", "contact_key": f"eq.{contact_key}",
            "or": f"(status.in.({','.join(CONTACTED)}),answered_at.not.is.null)", "limit": "1",
        })
        return bool(rows)

    def save_lane_result(self, lead_id: str, *, result: str, route: str, route_detail: str | None,
                         business_url: str | None, contact_key: str | None, brief: dict[str, Any] | None) -> bool:
        return self.db.rpc("save_lane_result", {
            "p_lead_id": lead_id, "p_result": result, "p_route": route, "p_route_detail": route_detail,
            "p_business_url": business_url, "p_contact_key": contact_key, "p_brief": brief,
        }) is True


class MemoryStore:
    """In-memory stand-in with the same behaviour, for tests and dry runs."""

    def __init__(self, settings: dict[str, Any] | None = None) -> None:
        self.sources: dict[str, dict[str, Any]] = {}
        self.seen: set[str] = set()
        self.jobs: list[dict[str, Any]] = []
        self.runs: list[dict[str, Any]] = []
        self._settings = settings or {"daily_cap": 15}
        self._blocklist: list[dict[str, str]] = []
        self.boards: dict[tuple[str, str], dict[str, Any]] = {}
        self.usage_rows: dict[tuple[str, str], float] = {}
        self.drafts: list[dict[str, Any]] = []
        self._templates: dict[str, dict[str, Any]] = {}
        self.leads: list[dict[str, Any]] = []
        self.lead_events: list[dict[str, Any]] = []
        self.clock = lambda: datetime.now(timezone.utc)   # tests set a fixed time
        self.projects: list[dict[str, Any]] = []
        self.briefs: dict[str, dict[str, Any]] = {}

    def ensure_sources(self, defaults: dict[str, int], disabled: set[str] = frozenset(),
                       kinds: dict[str, str] | None = None) -> None:
        kinds = kinds or {}
        for sid, minutes in defaults.items():
            self.sources.setdefault(sid, {
                "id": sid, "enabled": sid not in disabled, "interval_minutes": minutes, "last_run_at": None,
                "last_ok_at": None, "last_count": None, "fail_streak": 0, "last_error": None,
                "kind": kinds.get(sid, "jobs"),
            })

    def load_sources(self) -> dict[str, dict[str, Any]]:
        return copy.deepcopy(self.sources)

    def update_source(self, source_id: str, values: dict[str, Any]) -> None:
        self.sources[source_id].update(values)

    def filter_unseen(self, keys: list[str]) -> set[str]:
        return {k for k in keys if k not in self.seen}

    def mark_seen(self, keys: list[str]) -> None:
        self.seen.update(keys)

    def jobs_by_fingerprint(self, fingerprints: list[str]) -> dict[str, dict[str, Any]]:
        found: dict[str, dict[str, Any]] = {}
        for job in self.jobs:
            if job["fingerprint"] in fingerprints:
                found.setdefault(job["fingerprint"], job)
        return found

    def recent_job_ids(self, source: str, since: datetime, limit: int) -> list[str]:
        rows = [job for job in self.jobs if job["source"] == source and job.get("first_seen_at")
                and job["first_seen_at"] >= since]
        rows.sort(key=lambda job: job["first_seen_at"], reverse=True)
        return [job["source_id"] for job in rows[:limit]]

    def newest_job_at(self) -> Any:
        times = [_iso(job["first_seen_at"]) for job in self.jobs if job.get("first_seen_at")]
        return max(times) if times else None

    def database_mb(self) -> int | None:
        return None

    def insert_jobs(self, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        existing = {(j["source"], j["source_id"]) for j in self.jobs}
        inserted: list[dict[str, Any]] = []
        for row in rows:
            if (row["source"], row["source_id"]) not in existing:
                job = {"id": f"job-{len(self.jobs) + 1}", **row}
                self.jobs.append(job)
                existing.add((row["source"], row["source_id"]))
                inserted.append({"id": job["id"], "source": row["source"], "source_id": row["source_id"]})
        return inserted

    def update_job(self, job_id: str, values: dict[str, Any]) -> None:
        for job in self.jobs:
            if job["id"] == job_id:
                job.update(values)

    def start_run(self, trigger: str) -> int | None:
        self.runs.append({"id": len(self.runs) + 1, "trigger": trigger, "stats": None})
        return len(self.runs)

    def finish_run(self, run_id: int | None, stats: dict[str, Any]) -> None:
        if run_id:
            self.runs[run_id - 1]["stats"] = stats

    def settings(self) -> dict[str, Any]:
        return dict(self._settings)

    def set_setting(self, key: str, value: Any) -> None:
        self._settings[key] = value

    def blocklist(self) -> list[dict[str, str]]:
        return list(self._blocklist)

    def boards_due(self, limit: int, now: datetime | None = None, *, only: list[str] | None = None,
                   skip: list[str] | None = None) -> list[dict[str, Any]]:
        now = now or self.clock()
        start = datetime.min.replace(tzinfo=timezone.utc)   # no poll time yet: due at once, first in line
        due = [b for b in self.boards.values()
               if b.get("enabled", True) and (b.get("next_poll_at") or start) <= now
               and (not only or b["ats"] in only) and (only or not skip or b["ats"] not in skip)]
        due.sort(key=lambda b: (b.get("next_poll_at") or start, b.get("last_polled_at") or start))
        return [dict(b) for b in due[:limit]]

    def board_slugs(self) -> set[tuple[str, str]]:
        return set(self.boards)

    def update_boards(self, rows: list[dict[str, Any]]) -> None:
        for row in rows:
            self.boards.setdefault((row["ats"], row["slug"]), {"enabled": True, "fail_streak": 0}).update(row)

    def add_boards(self, rows: list[dict[str, Any]]) -> None:
        for row in rows:
            self.boards.setdefault((row["ats"], row["slug"]), {"enabled": True, "fail_streak": 0, **row})

    def usage(self, days: list[date], prefix: str) -> dict[tuple[str, str], float]:
        wanted = {d.isoformat() for d in days}
        return {k: v for k, v in self.usage_rows.items() if k[0] in wanted and k[1].startswith(prefix)}

    def add_usage(self, day: date, key: str, amount: float) -> None:
        k = (day.isoformat(), key)
        self.usage_rows[k] = self.usage_rows.get(k, 0) + amount

    def unclassified_jobs(self, limit: int) -> list[dict[str, Any]]:
        rows = [j for j in self.jobs if "unclassified" in (j.get("tags") or []) and j.get("status", "new") == "new"]
        rows.sort(key=lambda j: str(j.get("first_seen_at")), reverse=True)
        return [copy.deepcopy(j) for j in rows[:limit]]

    def delete_job(self, job_id: str) -> None:
        self.jobs = [j for j in self.jobs if j["id"] != job_id]

    def templates(self) -> dict[str, dict[str, Any]]:
        return dict(self._templates)

    def emailed_addresses(self, emails: list[str]) -> set[str]:
        wanted = {e.lower() for e in emails}
        return {d["to_email"] for d in self.drafts if d["to_email"] in wanted and d["state"] in ("sending", "sent")}

    def insert_drafts(self, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        have = {d["job_id"] for d in self.drafts}
        eligible = {j["id"]: j for j in self.jobs
                    if j.get("status", "new") == "new" and j.get("kind", "manual") == "manual"}
        made = []
        for row in rows:
            job_id = row["job_id"]
            if job_id in eligible and job_id not in have:
                draft = {"id": f"draft-{len(self.drafts) + 1}", **row}
                self.drafts.append(draft)
                have.add(job_id)
                eligible[job_id]["kind"] = "email"
                made.append({"id": draft["id"], "job_id": job_id})
        return made

    # ---- project leads ----

    def _event(self, lead: dict[str, Any], event: str) -> None:
        self.lead_events.append({"lead_id": lead["id"], "source": lead["source"], "event": event,
                                 "score": lead.get("score"), "route": lead.get("route"),
                                 "at": self.clock()})

    def insert_leads(self, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        existing = {(lead["source"], lead["source_id"]) for lead in self.leads}
        inserted: list[dict[str, Any]] = []
        for row in rows:
            key = (row["source"], row["source_id"])
            if key in existing:
                continue
            lead = {"id": f"lead-{len(self.leads) + 1}", "status": "new", "other_urls": [],
                    "alerted_at": None, "first_seen_at": self.clock(), **row}
            self.leads.append(lead)
            existing.add(key)
            self._event(lead, "found")
            inserted.append({"id": lead["id"], "source": row["source"], "source_id": row["source_id"]})
        return inserted

    def add_lead_copies(self, rows: list[dict[str, str]]) -> int:
        changed = set()
        for row in rows:
            kept = next((lead for lead in self.leads if lead["fingerprint"] == row["fingerprint"]), None)
            if kept and row["url"] != kept["url"] and row["url"] not in kept["other_urls"]:
                kept["other_urls"].append(row["url"])
                changed.add(kept["id"])
        return len(changed)

    def mark_lead_alerted(self, lead_id: str) -> bool:
        for lead in self.leads:
            if lead["id"] == lead_id and lead.get("alerted_at") is None:
                lead["alerted_at"] = self.clock()
                self._event(lead, "alerted")
                return True
        return False

    def count_lead_events(self, event: str, since: datetime) -> int:
        return sum(1 for e in self.lead_events if e["event"] == event and e["at"] >= since)

    def count_leads(self, status: str) -> int:
        return sum(1 for lead in self.leads if lead.get("status") == status)

    def top_new_leads(self, since: datetime, limit: int) -> list[dict[str, Any]]:
        rows = [lead for lead in self.leads if lead.get("status") == "new" and lead["first_seen_at"] >= since]
        rows.sort(key=lambda lead: str(lead.get("posted_at")), reverse=True)   # newer first among equals
        rows.sort(key=lambda lead: -lead["score"])
        return [{k: lead.get(k) for k in ("title", "place", "source", "score")} for lead in rows[:limit]]

    def leads_needing_draft(self, min_score: int, since: datetime, max_tries: int, limit: int) -> list[dict[str, Any]]:
        rows = [lead for lead in self.leads
                if lead.get("status") == "new" and lead.get("draft_at") is None
                and lead.get("draft_tries", 0) < max_tries and lead["score"] >= min_score
                and lead["first_seen_at"] >= since]
        rows.sort(key=lambda lead: str(lead.get("posted_at")), reverse=True)
        rows.sort(key=lambda lead: -lead["score"])
        cols = LEAD_RESEARCH_COLUMNS.split(",")
        return [{k: lead.get(k, 0 if k == "draft_tries" else None) for k in cols} for lead in rows[:limit]]

    def owner_projects(self) -> list[dict[str, Any]]:
        return list(self.projects)

    def business_brief(self, host: str) -> dict[str, Any] | None:
        return self.briefs.get(host)

    def save_business_brief(self, host: str, brief: dict[str, Any]) -> None:
        self.briefs.setdefault(host, brief)

    def leads_for_lane(self, sources: list[str], since: datetime, limit: int) -> list[dict[str, Any]]:
        rows = [lead for lead in self.leads
                if lead["source"] in sources and lead.get("status") == "new" and lead.get("lane_at") is None
                and lead["first_seen_at"] >= since]
        rows.sort(key=lambda lead: str(lead.get("posted_at")), reverse=True)
        rows.sort(key=lambda lead: -lead["score"])
        return [{k: lead.get(k, [] if k == "other_urls" else None) for k in LANE_COLUMNS.split(",")}
                for lead in rows[:limit]]

    def business_contacted(self, contact_key: str) -> bool:
        return any(lead.get("contact_key") == contact_key
                   and (lead.get("status") in CONTACTED or lead.get("answered_at") is not None)
                   for lead in self.leads)

    def save_lane_result(self, lead_id: str, *, result: str, route: str, route_detail: str | None,
                         business_url: str | None, contact_key: str | None, brief: dict[str, Any] | None) -> bool:
        if route not in ("outside_contact", "bid_only") or (route == "outside_contact") != (
                result in ("named_business", "same_request")):
            return False
        for lead in self.leads:
            if lead["id"] == lead_id and lead.get("lane_at") is None:
                lead.update(lane_result=result, lane_at=self.clock(), route=route, contact_key=contact_key)
                if route == "outside_contact":
                    lead["route_detail"] = route_detail
                if business_url:
                    lead["business_url"] = business_url
                if brief is not None:
                    lead.update(brief=brief, brief_at=self.clock())
                self._event(lead, "routed")
                return True
        return False

    def save_lead_research(self, lead_id: str, *, brief: dict[str, Any] | None, draft: dict[str, Any] | None,
                           tries: int | None, now: datetime) -> None:
        for lead in self.leads:
            if lead["id"] == lead_id:
                if tries is not None:
                    lead["draft_tries"] = tries + 1
                if brief is not None:
                    lead.update(brief=brief, brief_at=now)
                if draft is not None:
                    lead.update(draft=draft, draft_at=now)
