"""Collector entry point.

    python -m collector.main [--trigger clock|backup|manual] [--only hn,wwr]
    python -m collector.main --dry-run     fetch live, write nothing (in-memory store)
    python -m collector.main --fixtures    no network: the pipeline on saved test data

Logs counts and source names only (run logs are public).
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import httpx
import yaml

from collector.config import MissingSetting, load_dotenv
from collector.log import describe_error, setup_logging, withheld_count
from collector.pipeline.run import Pipeline, run_collector
from collector.pipeline.store import MemoryStore, Store, SupabaseStore
from collector.sources.registry import cloud_sources

log = logging.getLogger("collector.main")

TRIGGERS = ("clock", "backup", "manual")
SEED_FILE = Path(__file__).resolve().parent.parent / "config" / "ats_seed.yaml"


MODEL_BUDGET_SECONDS = 150.0   # all model calls in one run, so the 8-minute job always finishes


def build_pipeline(store: Store, sources: dict, *, use_model: bool = True, alerts: bool = True,
                   model_budget_from_first_call: bool = False) -> Pipeline:
    """Rules, the AI model step and board auto-grow. Without use_model (or without
    keys) every job is saved with a keyword track and the "unclassified" tag.
    Lead sources get the AI lead check on the same model chain, and phone alerts
    unless alerts is False (dry runs and fixtures never alert)."""
    from collector.pipeline.classify import Classifier, reclassify
    from collector.pipeline.fit import PROFILE_KEY, Profile
    from collector.pipeline.llm import LLMConfig, ModelChain
    from collector.pipeline.rules import Rules

    rules = Rules.load(store.blocklist())
    pipeline = Pipeline(prefilter=rules.prefilter, postfilter=rules.postfilter)

    cfg = LLMConfig.load()
    chain = None
    profile = None
    if use_model:
        first_settings = store.settings()
        quotas = first_settings.get("llm_daily_quotas")
        # The owner's skills (scripts/load_profile.py): the fit score. None until it is loaded.
        profile = Profile.from_setting(first_settings.get(PROFILE_KEY))
        chain = ModelChain(cfg, store, quotas=quotas if isinstance(quotas, dict) else None,
                           budget_seconds=MODEL_BUDGET_SECONDS,
                           budget_from_first_call=model_budget_from_first_call)
    classifier = Classifier(chain, rules, cfg, profile)
    pipeline.classify = classifier

    # Project leads (SCOPE.md section 5): the AI lead check shares the chain and its time budget.
    from collector.pipeline.leads import LeadAlerts, LeadChecker, LeadConfig, LeadPipeline

    lead_cfg = LeadConfig.load()
    lead_alerts = None
    watch = None
    if alerts:
        from collector.alerts import Ntfy
        from collector.watch import HealthWatch

        ntfy = Ntfy.from_env()
        lead_alerts = LeadAlerts(store, ntfy, os.environ.get("DASHBOARD_URL", "").strip() or None)
        # Trouble with a source, the home worker or the flow of jobs goes to the phone too.
        watch = HealthWatch(store, ntfy, os.environ.get("DASHBOARD_URL", "").strip() or None)
    # M15: a short brief of a named business and a reply draft for the best leads.
    from collector.pipeline.lead_drafts import LeadResearch

    research = LeadResearch(store, chain, pagespeed_key=os.environ.get("PAGESPEED_API_KEY", "").strip() or None) \
        if chain is not None else None
    # M17: the Upwork lane looks for an open route for each new Upwork lead (SCOPE.md section 4).
    lane = None
    if "upwork" in sources:
        from collector.pipeline.upwork_lane import UpworkLane
        from collector.sources.upwork import load_config as load_upwork
        from collector.web_search import WebSearch

        lane_cfg = load_upwork()["lane"]
        lane = UpworkLane(store, chain, WebSearch.from_env(store, daily_max=lane_cfg["search_daily_max"]), lane_cfg,
                          not_business_hosts=lead_cfg.not_business_hosts,
                          pagespeed_key=os.environ.get("PAGESPEED_API_KEY", "").strip() or None)
    pipeline.leads = LeadPipeline(store, LeadChecker(chain, lead_cfg), lead_cfg, lead_alerts, research, lane)
    free_text = {sid for sid, src in sources.items() if getattr(src, "free_text", False)}

    # Drafts (SPEC.md section 7). Templates are empty until the owner approves and seeds them.
    from collector.pipeline.drafts import DraftMaker
    from collector.pipeline.maildns import MailDomainCheck

    dns_client = httpx.Client(timeout=10)
    settings = store.settings()
    signature = settings.get("signature")
    drafts = DraftMaker(store, store.templates(), signature if isinstance(signature, str) else None,
                        MailDomainCheck(dns_client), rules.email_blocked)
    pipeline.drafts = drafts

    def after_run() -> None:
        try:
            reclassify(store, classifier, free_text, drafts=drafts)
        finally:
            if chain is not None:
                chain.close()
            dns_client.close()
            _log_model(classifier, chain)
            skipped = " ".join(f"{k}={v}" for k, v in sorted(drafts.stats.skipped.items()))
            log.info("drafts: made=%d%s", drafts.stats.made, f" skipped[{skipped}]" if skipped else "")
            if watch is not None:
                watch.check()

    pipeline.after_run = after_run

    boards = sources.get("ats")
    if boards is not None:
        from collector.sources.ats import auto_grow, mark_matched

        boards.relevant = rules.fits_listing   # posts that cannot pass never leave the source

        def grow(jobs):
            mark_matched(store, jobs, datetime.now(timezone.utc))
            added = auto_grow(store, boards, jobs)
            if added:
                log.info("company boards added automatically: %d", added)

        pipeline.after_write = grow
    return pipeline


def _log_model(classifier, chain) -> None:
    s = classifier.stats
    calls = " ".join(f"{k}={v}" for k, v in chain.calls.items()) if chain else "none"
    parked = " ".join(f"{k}={v.replace(' ', '_')}" for k, v in sorted(chain.parked.items())) if chain else "all"
    log.info("model: batches=%d classified=%d unclassified=%d bad_answers=%d reclassified=%d "
             "reclassify_dropped=%d calls[%s] parked[%s]", s.batches, s.classified, s.unclassified,
             s.bad_answers, s.reclassified, s.reclassify_dropped, calls, parked)


def seed_boards() -> list[dict]:
    """The board rows from config/ats_seed.yaml, shaped for the ats_boards table."""
    if not SEED_FILE.exists():
        return []
    seed = yaml.safe_load(SEED_FILE.read_text(encoding="utf-8")) or {}
    return [
        {"ats": ats, "slug": b["slug"], "company": b.get("company"), "added_by": "seed"}
        for ats in ("greenhouse", "lever", "ashby")
        for b in (seed.get(ats) or [])
    ]


def memory_store_with_seed_boards() -> MemoryStore:
    store = MemoryStore()
    store.add_boards(seed_boards())
    return store


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="collector")
    parser.add_argument("--trigger", choices=TRIGGERS, default="manual")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="fetch live, write nothing")
    mode.add_argument("--fixtures", action="store_true", help="no network: run on saved test data")
    parser.add_argument("--only", help="comma-separated source IDs to run now, due or not")
    args = parser.parse_args(argv)

    setup_logging()
    load_dotenv()
    only = {s.strip() for s in args.only.split(",") if s.strip()} if args.only else None

    store: Store
    if args.fixtures:
        from collector.pipeline.fixtures import FixtureSource

        store, sources = MemoryStore(), {"fixture": FixtureSource()}
    else:
        sources = cloud_sources()   # home-only sources (LinkedIn from the laptop) run in collector/home.py
        if args.dry_run:
            store = memory_store_with_seed_boards()
        else:
            try:
                from collector.db import Supabase

                store = SupabaseStore(Supabase.from_env())
            except MissingSetting as exc:
                log.error("%s", exc)
                return 2
    if only and not only <= set(sources):
        log.error("unknown source in --only; known: %s", ",".join(sorted(sources)))
        return 2

    log.info("collector start: trigger=%s mode=%s", args.trigger,
             "fixtures" if args.fixtures else "dry-run" if args.dry_run else "live")
    try:
        pipeline = build_pipeline(store, sources, use_model=not args.fixtures,
                                  alerts=not (args.fixtures or args.dry_run))
        run_collector(store, sources, args.trigger, only=only, pipeline=pipeline)
    except Exception as exc:
        log.error("run failed: %s", describe_error(exc))
        return 1
    if withheld_count():
        log.error("log-safety: %d line(s) withheld. Failing the run.", withheld_count())
        return 1
    log.info("collector done")
    return 0


if __name__ == "__main__":
    sys.exit(main())
