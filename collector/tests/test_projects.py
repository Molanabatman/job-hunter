"""The owner's projects file (collector/projects.py) and scripts/load_projects.py.
All projects here are made up (example.com). Errors must never repeat the file's text."""

from __future__ import annotations

import copy
import importlib.util
from pathlib import Path

import pytest
import yaml

from collector.pipeline.leads import LeadConfig
from collector.projects import (MAX_PROJECTS, OwnerProject, ProjectsFileError, from_rows, load_file,
                                parse_projects)

ROOT = Path(__file__).resolve().parents[2]
KINDS = {"website", "fullstack", "automation"}

GOOD = {
    "id": "demo-shop",
    "title": "Demo shop for a bakery",
    "link": "https://shop.example.com/demo",
    "kinds": ["website"],
    "stack": ["Next.js", "Stripe"],
    "built": "Online ordering with card payments and an admin page.",
    "price_usd": [500, 1200],
    "delivery_days": [7, 14],
}


def project(**changes):
    item = copy.deepcopy(GOOD)
    item.update(changes)
    return item


def parse(*items):
    return parse_projects({"projects": list(items)}, KINDS)


def test_example_file_is_valid_and_not_approved():
    kinds = set(LeadConfig.load().work_kinds)
    approved, projects = load_file(ROOT / "config" / "projects.example.yaml", kinds)
    assert approved is False and len(projects) >= 1


def test_a_good_project_parses():
    p = parse(project())[0]
    assert (p.id, p.price_min_usd, p.price_max_usd, p.delivery_min_days, p.delivery_max_days) == ("demo-shop", 500, 1200, 7, 14)


@pytest.mark.parametrize("data", [
    ["not", "a", "mapping"],
    {"projects": []},
    {"projects": "x"},
    {},
])
def test_bad_file_shapes_are_rejected(data):
    with pytest.raises(ProjectsFileError):
        parse_projects(data, KINDS)


@pytest.mark.parametrize("changes", [
    {"id": "Demo"},
    {"id": "demo shop"},
    {"link": "javascript:alert(1)"},
    {"link": "ftp://x.example.com"},
    {"kinds": ["knitting"]},
    {"kinds": []},
    {"stack": []},
    {"stack": [f"tool{n}" for n in range(13)]},
    {"built": "too short"},
    {"price_usd": [500, 100]},
    {"delivery_days": 0},
    {"price_usd": True},
])
def test_bad_projects_are_rejected(changes):
    with pytest.raises(ProjectsFileError):
        parse(project(**changes))


def test_duplicate_ids_are_rejected():
    with pytest.raises(ProjectsFileError, match="twice"):
        parse(project(), project())


def test_too_many_projects_are_rejected():
    items = [project(id=f"p{n}") for n in range(MAX_PROJECTS + 1)]
    with pytest.raises(ProjectsFileError):
        parse(*items)
    assert len(parse(*items[:MAX_PROJECTS])) == MAX_PROJECTS


def test_a_single_number_becomes_a_range():
    p = parse(project(price_usd=300, delivery_days=5))[0]
    assert (p.price_min_usd, p.price_max_usd, p.delivery_min_days, p.delivery_max_days) == (300, 300, 5, 5)


def test_error_for_a_bad_link_names_the_project_and_field_but_not_the_value():
    secret = "javascript:privatevalue123"
    with pytest.raises(ProjectsFileError) as exc:
        parse(project(link=secret))
    message = str(exc.value)
    assert "demo-shop" in message and "link" in message
    assert "privatevalue123" not in message and "javascript" not in message


def test_error_for_a_bad_title_names_the_project_and_field_but_not_the_value():
    with pytest.raises(ProjectsFileError) as exc:
        parse(project(title="x" * 200 + "SECRETWORDS"))
    message = str(exc.value)
    assert "demo-shop" in message and "title" in message and "SECRETWORDS" not in message


def test_facts_text_holds_every_fact():
    text = parse(project())[0].facts_text()
    for part in ("Demo shop for a bakery", "https://shop.example.com/demo", "Next.js", "Stripe",
                 "Online ordering with card payments", "500", "1200", "7", "14"):
        assert part in text


def test_row_round_trips_through_from_rows():
    projects = parse(project(), project(id="second", kinds=["automation", "website"]))
    assert from_rows([p.row() for p in projects]) == projects
    assert all(isinstance(p, OwnerProject) for p in from_rows([p.row() for p in projects]))


def test_from_rows_skips_a_broken_row():
    assert from_rows([{"id": "x"}]) == []


def write(tmp_path, data, approved):
    path = tmp_path / "projects.yaml"
    path.write_text(yaml.safe_dump({"approved": approved, **data}), encoding="utf-8")
    return path


@pytest.mark.parametrize("approved", [True, False])
def test_load_file_returns_the_approved_flag(tmp_path, approved):
    got, projects = load_file(write(tmp_path, {"projects": [project()]}, approved), KINDS)
    assert got is approved and len(projects) == 1


def test_load_file_missing_file(tmp_path):
    with pytest.raises(ProjectsFileError, match="not found"):
        load_file(tmp_path / "nope.yaml", KINDS)


def test_load_file_invalid_yaml(tmp_path):
    path = tmp_path / "projects.yaml"
    path.write_text("projects: [unclosed\n  - : :", encoding="utf-8")
    with pytest.raises(ProjectsFileError, match="not valid YAML"):
        load_file(path, KINDS)


# ---- scripts/load_projects.py ----------------------------------------------------------------


@pytest.fixture
def script(monkeypatch):
    spec = importlib.util.spec_from_file_location("load_projects_script", ROOT / "scripts" / "load_projects.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "load_dotenv", lambda *a, **k: None)
    return module


@pytest.fixture
def fake_db(monkeypatch):
    import collector.db as db_module

    calls = []

    class FakeDb:
        def rpc(self, name, payload):
            calls.append((name, payload))
            return len(payload["p_rows"])

        def close(self):
            calls.append("closed")

    monkeypatch.setattr(db_module.Supabase, "from_env", classmethod(lambda cls: FakeDb()))
    return calls


def test_check_prints_counts_and_ids_only_and_loads_nothing(script, fake_db, tmp_path, capsys):
    path = write(tmp_path, {"projects": [project()]}, False)
    assert script.main(["--check", "--file", str(path)]) == 0
    out = capsys.readouterr().out
    assert "1 projects" in out and "demo-shop" in out
    assert "Demo shop" not in out and "example.com" not in out
    assert fake_db == []


def test_approved_file_is_loaded_once_with_the_rows(script, fake_db, tmp_path, capsys):
    path = write(tmp_path, {"projects": [project(), project(id="second")]}, True)
    assert script.main(["--file", str(path)]) == 0
    rpcs = [c for c in fake_db if c != "closed"]
    assert len(rpcs) == 1 and rpcs[0][0] == "replace_owner_projects"
    assert rpcs[0][1]["p_rows"] == [p.row() for p in parse(project(), project(id="second"))]
    out = capsys.readouterr().out
    assert "holds 2 projects" in out and "Demo shop" not in out and "example.com" not in out


def test_unapproved_file_is_not_loaded(script, fake_db, tmp_path, capsys):
    path = write(tmp_path, {"projects": [project()]}, False)
    assert script.main(["--file", str(path)]) == 1
    assert fake_db == []
    assert "not loaded" in capsys.readouterr().out


def test_bad_file_prints_an_error_without_the_private_value(script, fake_db, tmp_path, capsys):
    path = write(tmp_path, {"projects": [project(link="ftp://private.example.com")]}, True)
    assert script.main(["--file", str(path)]) == 1
    out = capsys.readouterr().out
    assert "demo-shop" in out and "private.example.com" not in out
    assert fake_db == []
