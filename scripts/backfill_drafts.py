"""Preview drafts for recent eligible jobs. Pass --apply to queue them for review."""

from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from collector.config import load_dotenv  # noqa: E402
from collector.db import Supabase  # noqa: E402
from collector.log import describe_error, setup_logging  # noqa: E402
from collector.pipeline.application import application_evidence  # noqa: E402
from collector.pipeline.drafts import DraftMaker, eligible_to_email, is_role_address  # noqa: E402
from collector.pipeline.maildns import MailDomainCheck  # noqa: E402
from collector.pipeline.rules import Rules  # noqa: E402
from collector.pipeline.run import Candidate, MAX_WINDOW  # noqa: E402
from collector.sources.base import RawJob  # noqa: E402
from collector.pipeline.store import SupabaseStore  # noqa: E402
from collector.text import parse_time  # noqa: E402

PAGE_SIZE = 100


def recent_manual_jobs(db: Supabase, now: datetime):
    cutoff = (now - MAX_WINDOW).isoformat()
    after_id = None
    while True:
        params = {
            "select": "id,source,source_id,title,company,location,url,apply_url,description,posted_at,"
                      "is_remote,remote_scope,country,tags,track,min_years,classified_by,drafts(id)",
            "kind": "eq.manual", "status": "eq.new",
            "or": f'(posted_at.gte."{cutoff}",and(posted_at.is.null,first_seen_at.gte."{cutoff}"))',
            "order": "id.asc", "limit": str(PAGE_SIZE),
        }
        if after_id:
            params["id"] = f"gt.{after_id}"
        page = db.select("jobs", params)
        yield from page
        if len(page) < PAGE_SIZE:
            return
        after_id = page[-1]["id"]


def recovery_candidates(rows, rules: Rules, counts: Counter) -> list[tuple[str, Candidate]]:
    pairs = []
    for row in rows:
        counts["scanned"] += 1
        if (row.get("drafts") or not eligible_to_email(row) or not row.get("track")
                or row.get("classified_by") in (None, "rules")
                or (row.get("min_years") or 0) > rules.max_years):
            continue
        text = row.get("description") or ""
        candidates = [email for email in application_evidence(text) if not is_role_address(email)]
        if len(candidates) != 1:
            counts["ambiguous_address" if candidates else "no_application_evidence"] += 1
            continue
        job = RawJob(source=row["source"], source_id=row["source_id"], url=row["url"], title=row["title"],
                     company=row.get("company"), location=row.get("location"), description=text,
                     posted_at=parse_time(row.get("posted_at")), apply_url=row.get("apply_url"))
        if rules.blocked(job):
            counts["blocked_job"] += 1
            continue
        candidate = Candidate(job.source, job, row["title"], row, "", contact={"email": candidates[0]})
        pairs.append((row["id"], candidate))
    return pairs


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="preview counts only (default)")
    mode.add_argument("--apply", action="store_true", help="create reviewable drafts in Supabase")
    args = parser.parse_args(argv)
    setup_logging()
    load_dotenv()
    db = None
    try:
        db = Supabase.from_env()
        store = SupabaseStore(db)
        rules = Rules.load(store.blocklist())
        counts = Counter()
        pairs = recovery_candidates(recent_manual_jobs(db, datetime.now(timezone.utc)), rules, counts)
        with httpx.Client(timeout=10) as client:
            signature = store.settings().get("signature")
            maker = DraftMaker(store, store.templates(), signature if isinstance(signature, str) else None,
                               MailDomainCheck(client), rules.email_blocked)
            prepared = maker.prepare(pairs)
        queued = len(store.insert_drafts(prepared)) if args.apply else 0
        report = {"mode": "apply" if args.apply else "dry-run", **counts, "drafts_ready": len(prepared),
                  "drafts_queued": queued, "validation": maker.stats.skipped}
        print(json.dumps(report, sort_keys=True))
    except Exception as exc:
        print("Draft recovery failed:", describe_error(exc))
        return 1
    finally:
        if db is not None:
            db.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
