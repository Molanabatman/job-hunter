"""Measure each Upwork search before the watcher runs (SCOPE.md section 4; M17).

    .venv/Scripts/python scripts/upwork_estimate.py          # shows the plan and the cost, runs nothing
    .venv/Scripts/python scripts/upwork_estimate.py --go     # runs it (about $0.0013 a search)

For every search in config/upwork.yaml, the Upwork actor runs once in its "estimate" mode: it
returns one row instead of posts, saying how many posts the search would have given a day over
the last 28 days, the cost a month at each Apify plan for a run every 30 minutes, which filter
cuts the most, and a few recent matches. It moves no feed position. Runs on the account in
config/upwork.yaml (the third one), with the test client id.

Use it to check that the search fits the $2 monthly cap: about 50 posts a day or fewer. The row
can hold post titles, so it is printed to your own terminal only: never run this in a workflow
(run logs are public).
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from collector.apify import Apify, BudgetReached  # noqa: E402
from collector.config import load_dotenv  # noqa: E402
from collector.log import describe_error, setup_logging  # noqa: E402
from collector.pipeline.store import MemoryStore  # noqa: E402
from collector.sources.base import FetchContext  # noqa: E402
from collector.sources.upwork import load_config, run_input  # noqa: E402

ROW_USD = 0.0009
START_USD = 0.0004
RUN_CAP_USD = 0.01
WATCHER = "upwork_estimate"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="upwork_estimate")
    parser.add_argument("--go", action="store_true", help="run the estimate (spends Apify credit)")
    parser.add_argument("--poll-minutes", type=int, default=30, help="how often the watcher will run")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")

    config = load_config()
    searches = config["searches"]
    print(f"Upwork estimate: {len(searches)} search(es), Apify account {config['account']}, "
          f"a run every {args.poll_minutes} minutes.")
    print(f"Expected cost: about ${len(searches) * (ROW_USD + START_USD):.4f} "
          f"(one row and one start a search; each run capped at ${RUN_CAP_USD:.2f}).")
    for search in searches:
        print(f"  {search['name']}: {json.dumps(search['filters'], ensure_ascii=False)}")
    if not args.go:
        print("\nNothing was run. Add --go to run it.")
        return 0

    setup_logging()
    load_dotenv()
    store = MemoryStore()
    now = datetime.now(timezone.utc)
    out_dir = ROOT / "private" / "upwork_read"
    out_dir.mkdir(parents=True, exist_ok=True)
    with httpx.Client() as client:
        for search in searches:
            ctx = FetchContext(client, now, now - timedelta(hours=1), None, 150.0, state={"store": store})
            apify = Apify(ctx, WATCHER, account=config["account"])
            print(f"\n[{search['name']}]")
            try:
                result = apify.run(
                    config["actor"],
                    run_input(config, search, client_id=config["test_client_id"],
                              estimate_poll_minutes=args.poll_minutes),
                    max_charge_usd=RUN_CAP_USD, timeout_seconds=120, memory_mb=config["memory_mb"], max_items=1)
            except BudgetReached:
                print("  the Apify budget on this account is used up")
                return 1
            except Exception as exc:
                print(f"  failed: {describe_error(exc)}")
                continue
            row = result.items[0] if result.items else None
            print(f"  cost ${result.cost_usd:.4f}, run {result.status}")
            if not isinstance(row, dict):
                print("  no estimate row came back")
                continue
            path = out_dir / f"estimate_{search['name']}_{now:%Y%m%d_%H%M}.json"
            path.write_text(json.dumps(row, indent=2, ensure_ascii=False), encoding="utf-8")
            print(json.dumps(row, indent=2, ensure_ascii=False)[:6000])
            print(f"  (saved to {path.relative_to(ROOT)}; private/ is never committed)")
    print("\nThe watcher's cap is $2 a month: about 50 posts a day or fewer fit it at a run every 30 minutes.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
