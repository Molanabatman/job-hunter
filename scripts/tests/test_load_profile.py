"""The profile loader: file checks, the settings row, and scoring saved jobs again. No network."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import load_profile  # noqa: E402

EXAMPLE = Path(__file__).resolve().parents[2] / "config" / "profile.example.yaml"


class FakeDb:
    def __init__(self, jobs):
        self.jobs = jobs
        self.settings = {}
        self.updates = []

    def insert(self, table, row, **kw):
        assert table == "settings" and kw == {"on_conflict": "key", "duplicates": "merge"}
        self.settings[row["key"]] = row["value"]
        return []

    def select(self, table, params):
        assert table == "jobs" and params["status"] == "eq.new" and params["skills"] == "not.is.null"
        after = params["id"].removeprefix("gt.") if params["id"].startswith("gt.") else ""
        rows = sorted((j for j in self.jobs if j["id"] > after), key=lambda j: j["id"])
        return rows[: int(params["limit"])]

    def update(self, table, filters, values):
        self.updates.append((filters["id"].removeprefix("eq."), values))


def test_the_example_file_is_valid_and_check_writes_nothing(capsys):
    db = FakeDb([])
    assert load_profile.main(["--check", "--file", str(EXAMPLE)], db=db) == 0
    assert db.settings == {} and "10 skills" in capsys.readouterr().out


def test_loading_writes_the_row_and_scores_saved_jobs_again(capsys, monkeypatch):
    monkeypatch.setattr(load_profile, "PAGE", 2)          # three jobs: two pages
    jobs = [
        {"id": "a", "skills": ["Python", "Rust"], "min_years": None, "fit": None, "fit_missing": None},
        {"id": "b", "skills": ["Python", "FastAPI"], "min_years": 2, "fit": 100, "fit_missing": []},   # unchanged
        {"id": "c", "skills": ["Go"], "min_years": 5, "fit": 90, "fit_missing": ["Go"]},
    ]
    db = FakeDb(jobs)
    assert load_profile.main(["--file", str(EXAMPLE)], db=db) == 0
    assert db.settings["profile"]["years"] == 3 and db.settings["profile"]["skills"]["Python"] == 3
    assert db.updates == [("a", {"fit": 50, "fit_missing": ["Rust"]}), ("c", {"fit": 35, "fit_missing": []})]
    out = capsys.readouterr().out
    assert "2 changed of 3" in out and "Python" not in out


def test_a_missing_or_wrong_file_is_refused(tmp_path, capsys):
    db = FakeDb([])
    assert load_profile.main(["--file", str(tmp_path / "none.yaml")], db=db) == 1
    bad = tmp_path / "bad.yaml"
    bad.write_text("skills: {expert: [Go]}", encoding="utf-8")
    assert load_profile.main(["--file", str(bad)], db=db) == 1
    broken = tmp_path / "broken.yaml"
    broken.write_text("skills: [", encoding="utf-8")
    assert load_profile.main(["--file", str(broken)], db=db) == 1
    assert db.settings == {} and db.updates == []
