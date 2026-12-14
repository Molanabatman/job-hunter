"""Collector entry point.

    python -m collector.main [--trigger clock|backup|manual] [--dry-run]

M0 stub: it only proves the safe logging and the workflow plumbing.
M2 adds the sources and the pipeline.
"""

from __future__ import annotations

import argparse
import logging
import sys

from collector.log import setup_logging, withheld_count

log = logging.getLogger("collector.main")

TRIGGERS = ("clock", "backup", "manual")


def run(trigger: str, dry_run: bool) -> int:
    log.info("collector start: trigger=%s dry_run=%s", trigger, dry_run)
    log.info("sources due: 0 (no sources yet)")
    log.info("collector done")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="collector")
    parser.add_argument("--trigger", choices=TRIGGERS, default="manual")
    parser.add_argument("--dry-run", action="store_true", help="read nothing remote, write nothing")
    args = parser.parse_args(argv)

    setup_logging()
    code = run(args.trigger, args.dry_run)
    if withheld_count():
        log.error("log-safety: %d line(s) withheld. Failing the run.", withheld_count())
        return 1
    return code


if __name__ == "__main__":
    sys.exit(main())
