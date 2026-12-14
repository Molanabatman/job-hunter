"""An offline source built from the made-up test fixtures, for --fixtures runs.

The fixtures include email addresses and names on purpose: the log-safety test
runs the whole pipeline on them and checks that none reach the output.
"""

from __future__ import annotations

import dataclasses
import json
from datetime import timedelta
from pathlib import Path

from collector.sources.base import FetchContext, RawJob, Source
from collector.sources.hn import parse_comments
from collector.sources.remoteok import parse_jobs as parse_remoteok

FIXTURES = Path(__file__).resolve().parent.parent / "tests" / "fixtures"


class FixtureSource(Source):
    id = "fixture"
    default_interval_minutes = 5
    gives_post_time = True

    def fetch(self, ctx: FetchContext) -> list[RawJob]:
        hn = parse_comments(json.loads((FIXTURES / "hn_comments.json").read_text(encoding="utf-8")), 9000002)
        remoteok = parse_remoteok(json.loads((FIXTURES / "remoteok.json").read_text(encoding="utf-8")))
        return [
            dataclasses.replace(job, source=self.id, source_id=f"{job.source}-{job.source_id}",
                                posted_at=ctx.now - timedelta(hours=1))
            for job in hn + remoteok
        ]
