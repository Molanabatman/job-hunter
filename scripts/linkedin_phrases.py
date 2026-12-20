"""The LinkedIn phrase test (SCOPE.md section 6, M16): which "buyer" phrases find real requests.

    .venv/Scripts/python scripts/linkedin_phrases.py          # shows the plan and the cost, runs nothing
    .venv/Scripts/python scripts/linkedin_phrases.py --go     # runs it (about $0.20 of free credit)

Each candidate phrase in config/linkedin_posts.yaml (test.candidates) is searched once on its own
through Apify's LinkedIn post search: the newest 12 posts of the last 24 hours, on the third
Apify account (SCOPE.md section 3: tests go there). Every post goes through the AI lead check.
Nothing is saved, sent or alerted. It prints, per phrase, how many posts came back, how many
passed the check, and the best few leads, so the owner can pick the phrases for
config/linkedin_posts.yaml (phrases:).

Cost: $0.002 a post plus $0.00005 a run start (Free plan, 20 Dec 2026). 8 phrases x 12 posts is
at most about $0.19. Each run is capped at $0.03 and the whole test at $0.25: it stops there.
It prints post text to your own terminal, so never run it in a workflow (run logs are public).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from collector.apify import Apify, BudgetReached  # noqa: E402
from collector.config import load_dotenv  # noqa: E402
from collector.log import setup_logging  # noqa: E402
from collector.main import build_pipeline  # noqa: E402
from collector.pipeline.run import run_collector  # noqa: E402
from collector.pipeline.store import MemoryStore  # noqa: E402
from collector.sources.base import FetchContext, RawJob  # noqa: E402
from collector.sources.linkedin_posts import (  # noqa: E402
    LinkedInPosts, build_queries, load_config, parse_items, run_input)

POST_USD = 0.002
START_USD = 0.00005
TEST_CAP_USD = 0.25
WATCHER = "linkedin_phrase_test"
GOOD_SCORE = 60


def probe_for(phrase: str, sid: str, config: dict[str, Any], cap_left: float) -> LinkedInPosts:
    """A one-phrase reader on the test account, newest posts of the test window."""
    test = config["test"]

    def fetch(self: LinkedInPosts, ctx: FetchContext) -> list[RawJob]:
        apify = Apify(ctx, WATCHER, account=test["account"])
        try:
            result = apify.run(
                config["actor"], run_input(build_queries([phrase]), test["max_posts"],
                                           posted_limit=test["posted_limit"]),
                max_charge_usd=min(config["max_charge_usd"], cap_left),
                timeout_seconds=config["run_timeout_seconds"], memory_mb=config["memory_mb"],
                max_items=test["max_posts"])
        except BudgetReached:
            print("  Apify budget on the test account is used up")
            return []
        return parse_items(result.items, sid, config)

    cls = type(f"Probe_{sid}", (LinkedInPosts,), {"id": sid, "fetch": fetch})
    return cls()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="linkedin_phrases")
    parser.add_argument("--go", action="store_true", help="run the test (spends Apify credit)")
    parser.add_argument("--only", help="comma-separated numbers of the phrases to test (1 = first)")
    parser.add_argument("--show", type=int, default=3, help="best leads shown per phrase")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")

    config = load_config()
    test = config["test"]
    phrases = list(enumerate(test["candidates"], 1))
    if args.only:
        wanted = {int(n) for n in args.only.split(",") if n.strip()}
        phrases = [(n, p) for n, p in phrases if n in wanted]
    print(f"Phrase test: {len(phrases)} phrases, newest {test['max_posts']} posts of the last "
          f"{test['posted_limit']} each, Apify account {test['account']}.")
    print(f"Expected cost: at most about ${len(phrases) * (test['max_posts'] * POST_USD + START_USD):.2f} "
          f"(each run capped at ${config['max_charge_usd']:.2f}, the whole test at ${TEST_CAP_USD:.2f}).")
    for n, phrase in phrases:
        print(f"  {n}. {phrase}")
    if not args.go:
        print("\nNothing was run. Add --go to run it.")
        return 0

    setup_logging()
    load_dotenv()
    spent = 0.0
    results: list[tuple[int, str, int, list[dict[str, Any]], float]] = []
    for n, phrase in phrases:
        if TEST_CAP_USD - spent < 0.01:
            print(f"\nStopped before phrase {n}: the test cap of ${TEST_CAP_USD:.2f} is reached.")
            break
        sid = f"linkedin_phrase_{n}"
        store = MemoryStore()
        probe = probe_for(phrase, sid, config, TEST_CAP_USD - spent)
        pipeline = build_pipeline(store, {sid: probe}, use_model=True, alerts=False)
        pipeline.leads.research = None                  # no briefs or drafts in this test
        pipeline.leads.config.max_age_hours = 25        # the test reads a whole day
        print(f"\n[{n}] {phrase}")
        result = run_collector(store, {sid: probe}, "manual", only={sid}, pipeline=pipeline)
        stats = result["sources"].get(sid, {})
        cost = sum(v for (_day, key), v in store.usage_rows.items() if key.endswith(WATCHER))
        spent += cost
        leads = sorted(store.leads, key=lambda lead: -lead["score"])
        results.append((n, phrase, int(stats.get("fetched") or 0), leads, cost))
        print(f"  posts {stats.get('fetched', 0)}, leads {len(leads)}, "
              f"score {GOOD_SCORE}+ {sum(1 for lead in leads if lead['score'] >= GOOD_SCORE)}, "
              f"cost ${cost:.4f}{', FAILED ' + stats['error'] if stats.get('error') else ''}")
        for lead in leads[: args.show]:
            print(f"    [{lead['score']:>3}] {lead['work_kind']} | {lead.get('budget_text') or 'no budget'} | {lead['title']}")
            print(f"          {lead['url']}")

    print("\nSummary (best phrases first):")
    ranked = sorted(results, key=lambda r: (-sum(1 for lead in r[3] if lead["score"] >= GOOD_SCORE), -len(r[3])))
    for n, phrase, posts, leads, cost in ranked:
        good = sum(1 for lead in leads if lead["score"] >= GOOD_SCORE)
        print(f"  {n}. {phrase}: {posts} posts, {len(leads)} leads, {good} at {GOOD_SCORE}+, ${cost:.4f}")
    print(f"Total Apify cost: ${spent:.4f}")
    print("\nPut the phrases worth keeping under 'phrases:' in config/linkedin_posts.yaml.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
