"""Run one source live, on this machine only, and print a short summary.

    python -m collector.try_source hn [--hours 48] [--show 5] [--details]

For developing adapters. It prints titles and companies to your own terminal,
so never run it in a workflow (run logs are public).
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime, timedelta, timezone

from collector.sources.base import FetchContext, new_http_client
from collector.sources.registry import all_sources


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="try_source")
    parser.add_argument("source")
    parser.add_argument("--hours", type=float, default=48)
    parser.add_argument("--show", type=int, default=5)
    parser.add_argument("--details", action="store_true", help="also call fetch_details() on the shown jobs")
    args = parser.parse_args(argv)
    # The Windows console cannot show every character in a job title: replace, never crash.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")

    sources = all_sources()
    if args.source not in sources:
        print("unknown source; known:", ", ".join(sorted(sources)))
        return 2
    source = sources[args.source]
    now = datetime.now(timezone.utc)
    with new_http_client() as client:
        ctx = FetchContext(client, now, now - timedelta(hours=args.hours), None, source.timeout_seconds)
        jobs = source.fetch(ctx)
        fresh = [j for j in jobs if j.posted_at and j.posted_at >= ctx.since]
        print(f"{source.id}: {len(jobs)} jobs, {len(fresh)} with posted_at in the last {args.hours:g}h, "
              f"{ctx.requests} requests, {sum(1 for j in jobs if j.posted_at is None)} without post time")
        for job in jobs[: args.show]:
            if args.details and job.details_needed:
                job = source.fetch_details(ctx, job)
            print("-", job.source_id, "|", job.title, "|", job.company, "|", job.location,
                  "|", job.posted_at, "| remote:", job.is_remote, "| desc chars:", len(job.description))
            print("  ", job.url)
        print(f"requests total: {ctx.requests}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
