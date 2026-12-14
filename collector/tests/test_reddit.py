"""Reddit adapter: parsing, the hiring filter, one run per subreddit, failures, the budget stop.
Fixtures are made up, in the shape the actor's README describes (not yet confirmed by a real run).
No network: httpx.MockTransport."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from collector.apify import RunFailed, month_spend
from collector.config import MissingSetting
from collector.pipeline.store import MemoryStore
from collector.sources.base import FetchContext
from collector.sources.reddit import Reddit, actor_input, is_hiring_post, load_config, parse_posts
from collector.sources.registry import all_sources

NOW = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)
SINCE = NOW - timedelta(hours=6)
POSTED = datetime(2026, 12, 14, 9, 30, tzinfo=timezone.utc)


def post(**changes):
    base = {
        "id": "abc123",
        "name": "t3_abc123",
        "title": "[Hiring] Backend developer (Python), remote",
        "selftext": "Small team, contract work. Send your CV to jobs@example.com",
        "author": "acme_poster",
        "subreddit": "forhire",
        "created_utc": POSTED.timestamp(),
        "permalink": "/r/forhire/comments/abc123/hiring_backend_developer/",
        "url": "https://www.reddit.com/r/forhire/comments/abc123/hiring_backend_developer/",
        "stickied": False,
        "link_flair_text": "Hiring",
    }
    base.update(changes)
    return {k: v for k, v in base.items() if v is not None}


# ---- parsing ----

def test_parsed_fields():
    job = parse_posts([post()], "forhire")[0]
    assert job.source == "reddit" and job.seen_key == "reddit:abc123"
    assert job.url == "https://www.reddit.com/r/forhire/comments/abc123/hiring_backend_developer/"
    assert job.title is None and job.company is None and job.location is None
    assert job.free_text is True
    assert job.description == (
        "[Hiring] Backend developer (Python), remote\n\n"
        "Small team, contract work. Send your CV to jobs@example.com"
    )
    assert job.posted_at == POSTED
    assert job.extra == {"subreddit": "forhire"}
    assert "acme_poster" not in repr(job)                       # the author is not kept at all


def test_a_post_without_a_body_has_the_title_as_its_description():
    assert parse_posts([post(selftext="")])[0].description == "[Hiring] Backend developer (Python), remote"
    assert parse_posts([post(selftext=None)])[0].description == "[Hiring] Backend developer (Python), remote"


def test_permalink_is_always_a_full_reddit_link():
    full = "https://www.reddit.com/r/forhire/comments/abc123/x/"
    assert parse_posts([post(permalink=full)])[0].url == full
    assert parse_posts([post(permalink="/r/forhire/comments/abc123/x/")])[0].url == full
    assert parse_posts([post(permalink=None)])[0].url == "https://www.reddit.com/r/forhire/comments/abc123/"
    # no subreddit anywhere: still a working link (Reddit finds the post from its id)
    bare = parse_posts([post(permalink=None, subreddit=None)])[0]
    assert bare.url == "https://www.reddit.com/comments/abc123/" and bare.extra == {}


def test_the_id_may_come_from_the_name():
    job = parse_posts([post(id=None, name="t3_zzz999")])[0]
    assert job.source_id == "zzz999"
    assert parse_posts([post(id="t3_q1w2e3")])[0].source_id == "q1w2e3"


def test_the_subreddit_comes_from_the_row_else_from_the_run():
    assert parse_posts([post(subreddit="remotejs")], "forhire")[0].extra == {"subreddit": "remotejs"}
    assert parse_posts([post(subreddit=None)], "jobbit")[0].extra == {"subreddit": "jobbit"}


@pytest.mark.parametrize("title, flair, hiring", [
    ("[Hiring] Backend developer", None, True),
    ("[HIRING] Backend developer", None, True),
    ("(Hiring) Backend developer", None, True),
    ("[hiring - remote] Backend developer", None, True),
    ("[ Hiring ] Backend developer", None, True),
    ("Hiring: Backend developer", None, True),
    ("HIRING - Backend developer", "", True),
    ("Backend developer wanted", "Hiring", True),               # the flair says it
    ("Backend developer wanted", "Now Hiring", True),
    ("[For Hire] Backend developer, 5 years", None, False),
    ("[FOR HIRE] Backend developer", "Hiring", False),         # the title wins over a stray flair
    ("(For Hire) Backend developer", None, False),
    ("[For-Hire] Backend developer", None, False),
    ("Backend developer wanted", "For Hire", False),
    ("[Hiring] Backend developer", "For Hire", False),
    ("[Task] Need a script written", "Task", False),
    ("Looking for a Python developer", None, False),            # no tag
    ("We are hiring a Python developer", None, False),          # no tag: not a "[Hiring]" post
    ("Is anyone hiring right now?", None, False),
])
def test_hiring_filter(title, flair, hiring):
    assert is_hiring_post(title, flair) is hiring
    assert [j.source_id for j in parse_posts([post(title=title, link_flair_text=flair)])] == (["abc123"] if hiring else [])


def test_pinned_and_removed_posts_and_unusable_rows_are_skipped():
    rows = [
        post(id="1", stickied=True),
        post(id="2", stickied="true"),
        post(id="3", selftext="[removed]"),
        post(id="4", selftext="[deleted]"),
        post(id=None, name=None),
        post(id="6", title=None),
        "not a dict",
        post(id="8", stickied=False),
        post(id="9", stickied=None),
    ]
    assert [j.source_id for j in parse_posts(rows)] == ["8", "9"]


def test_escaped_characters_are_decoded():
    job = parse_posts([post(title="[Hiring] R&amp;D engineer", selftext="Python &amp; AI, &lt;remote&gt;")])[0]
    assert job.description == "[Hiring] R&D engineer\n\nPython & AI, <remote>"


def test_post_time_reads_numbers_and_text():
    assert parse_posts([post(created_utc=str(POSTED.timestamp()))])[0].posted_at == POSTED
    assert parse_posts([post(created_utc=int(POSTED.timestamp()))])[0].posted_at == POSTED
    assert parse_posts([post(created_utc="2026-12-14T09:30:00Z")])[0].posted_at == POSTED
    assert parse_posts([post(created_utc=None)])[0].posted_at is None
    assert parse_posts([post(created_utc="soon")])[0].posted_at is None
    assert parse_posts([post(created_utc=True)])[0].posted_at is None


# ---- config ----

def test_the_shipped_config():
    config = load_config()
    assert config["actor"] == "red_crawler/reddit-content-fetcher"
    assert config["subreddits"] == ["forhire", "jobbit", "remotejs", "hiring"]
    assert config["limit"] == 25 and config["max_charge_usd"] == 0.01
    assert config["memory_mb"] == 512 and config["run_timeout_seconds"] == 90


def test_subreddit_names_are_tidied(tmp_path):
    path = tmp_path / "reddit.yaml"
    path.write_text("actor: someone/some-actor\nsubreddits: [r/forhire, /r/jobbit, forhire, 'bad name!', '']\n",
                    encoding="utf-8")
    assert load_config(path)["subreddits"] == ["forhire", "jobbit"]


def test_a_config_without_subreddits_is_refused(tmp_path):
    path = tmp_path / "reddit.yaml"
    path.write_text("actor: someone/some-actor\nsubreddits: []\n", encoding="utf-8")
    with pytest.raises(ValueError):
        load_config(path)
    path.write_text("subreddits: [forhire]\n", encoding="utf-8")
    with pytest.raises(ValueError):
        load_config(path)


def test_actor_input():
    assert actor_input({"limit": 25}, "forhire") == {
        "endpoint": "subreddit_posts", "subreddit": "forhire", "sort": "new", "limit": 25,
    }


# ---- the source, with Apify faked ----

class FakeApify:
    """Answers the Apify endpoints per subreddit (the run's input says which) and records the runs.
    fail: subreddits whose run ends FAILED. http_error: subreddits whose start gets a 500."""

    def __init__(self, rows_by_sub=None, *, fail=(), http_error=(), cost=0.004):
        self.rows = rows_by_sub or {}
        self.fail, self.http_error, self.cost = set(fail), set(http_error), cost
        self.started: list[dict] = []

    def _run(self, sub):
        status = "FAILED" if sub in self.fail else "SUCCEEDED"
        return {"id": f"run-{sub}", "status": status, "defaultDatasetId": f"ds-{sub}", "usageTotalUsd": self.cost}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        assert request.headers["Authorization"] == "Bearer test-token"
        if path == "/v2/users/me/limits":
            return httpx.Response(200, json={"data": {"limits": {"maxMonthlyUsageUsd": 5.0},
                                                      "current": {"monthlyUsageUsd": 0.0}}})
        if request.method == "POST" and path.endswith("/runs"):
            run_input = json.loads(request.content)
            sub = run_input["subreddit"]
            self.started.append({"path": path, "params": dict(request.url.params), "input": run_input})
            if sub in self.http_error:
                return httpx.Response(500, json={"error": "boom"})
            return httpx.Response(201, json={"data": self._run(sub)})
        if path.startswith("/v2/actor-runs/run-"):
            return httpx.Response(200, json={"data": self._run(path.rsplit("run-", 1)[1])})
        if path.startswith("/v2/datasets/ds-"):
            sub = path.split("/")[3].removeprefix("ds-")                  # /v2/datasets/ds-<sub>/items
            return httpx.Response(200, json=self.rows.get(sub, []))
        return httpx.Response(404)

    def started_for(self):
        return sorted(s["input"]["subreddit"] for s in self.started)


def ctx_for(fake: FakeApify, store: MemoryStore) -> FetchContext:
    client = httpx.Client(transport=httpx.MockTransport(fake))
    return FetchContext(client, NOW, SINCE, None, 240.0, state={"store": store})


def board_rows():
    return {
        "forhire": [post(id="f1", subreddit="forhire"),
                    post(id="f2", title="[For Hire] Python developer", subreddit="forhire")],
        "jobbit": [post(id="j1", subreddit="jobbit"), post(id="j2", stickied=True, subreddit="jobbit")],
        "remotejs": [post(id="r1", subreddit="remotejs")],
        "hiring": [post(id="h1", subreddit="hiring")],
    }


@pytest.fixture(autouse=True)
def token(monkeypatch):
    monkeypatch.setenv("APIFY_TOKEN", "test-token")


def test_one_run_per_subreddit_with_the_configured_input():
    fake, store = FakeApify(board_rows()), MemoryStore()
    jobs = Reddit().fetch(ctx_for(fake, store))
    assert fake.started_for() == ["forhire", "hiring", "jobbit", "remotejs"]
    for run in fake.started:
        assert run["input"] == {"endpoint": "subreddit_posts", "subreddit": run["input"]["subreddit"],
                                "sort": "new", "limit": 25}
        assert run["path"] == "/v2/acts/red_crawler~reddit-content-fetcher/runs"
        assert run["params"] == {"maxTotalChargeUsd": "0.0100", "timeout": "90", "memory": "512"}
    # [For Hire] and pinned posts are dropped; the order follows the config
    assert [j.source_id for j in jobs] == ["f1", "j1", "r1", "h1"]
    assert [j.extra["subreddit"] for j in jobs] == ["forhire", "jobbit", "remotejs", "hiring"]


def test_each_runs_cost_is_recorded_under_reddit():
    store = MemoryStore()
    Reddit().fetch(ctx_for(FakeApify(board_rows(), cost=0.004), store))
    assert store.usage([NOW.date()], "apify:") == {(NOW.date().isoformat(), "apify:reddit"): pytest.approx(0.016)}
    assert month_spend(store, NOW.date()) == pytest.approx(0.016)


def test_the_same_post_from_two_subreddits_comes_back_once():
    rows = {"forhire": [post(id="same")], "jobbit": [post(id="same")], "remotejs": [], "hiring": []}
    assert [j.source_id for j in Reddit().fetch(ctx_for(FakeApify(rows), MemoryStore()))] == ["same"]


def test_a_failing_subreddit_does_not_lose_the_others(caplog):
    fake = FakeApify(board_rows(), fail={"jobbit"}, http_error={"hiring"})
    with caplog.at_level(logging.INFO, logger="collector"):
        jobs = Reddit().fetch(ctx_for(fake, MemoryStore()))
    assert [j.source_id for j in jobs] == ["f1", "r1"]
    assert "subreddit jobbit failed: RunFailed" in caplog.text
    assert "subreddit hiring failed: HTTPStatusError status=500" in caplog.text
    assert "subreddits=4 ok=2 failed=2 rows=3 hiring_posts=2" in caplog.text


def test_every_subreddit_failing_raises_the_first_error():
    with pytest.raises(RunFailed):
        Reddit().fetch(ctx_for(FakeApify(board_rows(), fail={"forhire", "jobbit", "remotejs", "hiring"}), MemoryStore()))
    everyone = {"forhire", "jobbit", "remotejs", "hiring"}
    with pytest.raises(httpx.HTTPStatusError):
        Reddit().fetch(ctx_for(FakeApify(board_rows(), http_error=everyone), MemoryStore()))


def test_a_quiet_subreddit_is_not_a_failure():
    assert Reddit().fetch(ctx_for(FakeApify({}), MemoryStore())) == []   # four empty runs: no error


def test_budget_reached_gives_nothing_and_one_budget_line(caplog):
    store = MemoryStore(settings={"apify_monthly_cap_usd": 1})
    store.add_usage(NOW.date() - timedelta(days=2), "apify:x", 0.999)
    fake = FakeApify(board_rows())
    with caplog.at_level(logging.INFO, logger="collector"):
        assert Reddit().fetch(ctx_for(fake, store)) == []
    assert fake.started == []                                             # no run was started
    assert caplog.text.count("budget reached") == 1
    assert "failed" not in caplog.text.replace("failed=0", "")


def test_budget_running_out_part_way_keeps_what_was_fetched(caplog):
    # $0.012 left in the month: the first run reserves $0.01 and costs $0.01, so no second run may start.
    store = MemoryStore(settings={"apify_monthly_cap_usd": 0.012})
    fake = FakeApify(board_rows(), cost=0.01)
    with caplog.at_level(logging.INFO, logger="collector"):
        jobs = Reddit().fetch(ctx_for(fake, store))
    assert len(fake.started) == 1
    ran = fake.started[0]["input"]["subreddit"]
    assert [j.extra["subreddit"] for j in jobs] == [ran]                  # that subreddit's posts, no error
    assert caplog.text.count("budget reached") == 1
    assert "3 of 4 subreddits not run" in caplog.text


def test_no_token_is_a_missing_setting(monkeypatch):
    monkeypatch.delenv("APIFY_TOKEN", raising=False)
    with pytest.raises(MissingSetting):
        Reddit().fetch(ctx_for(FakeApify(board_rows()), MemoryStore()))


def test_nothing_from_a_post_reaches_the_log(caplog):
    with caplog.at_level(logging.DEBUG, logger="collector"):
        Reddit().fetch(ctx_for(FakeApify(board_rows(), fail={"jobbit"}), MemoryStore()))
    assert "collector.reddit" in {r.name for r in caplog.records}
    for private in ("acme_poster", "Backend developer", "example.com", "reddit.com", "abc123", "@"):
        assert private not in caplog.text


def test_source_settings_and_registry():
    source = all_sources()["reddit"]
    assert isinstance(source, Reddit)
    assert source.id == "reddit" and source.default_enabled is False and source.free_text is True
    assert source.default_interval_minutes == 360 and source.timeout_seconds == 240
