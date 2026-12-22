"""The fit score: asked skills against a made-up profile. No model, no network."""

from __future__ import annotations

import pytest

from collector.pipeline.fit import (Profile, ProfileFileError, clean_skills, fit, profile_setting, salary_in_text,
                                    skill_key, skills_in_text)

PROFILE = Profile.from_setting({"years": 2, "skills": {
    "Python": 3, "FastAPI": 3, "PostgreSQL": 2, "React": 2, "Next.js": 3, "TypeScript": 2, "Docker": 1, "LLM": 3}})


@pytest.mark.parametrize("a, b", [
    ("Node.js", "nodejs"), ("NodeJS", "node"), ("Next.js", "NextJS"), ("React.js", "react"), ("JS", "JavaScript"),
    ("TS", "typescript"), ("Postgres", "PostgreSQL"), ("K8s", "Kubernetes"), ("REST APIs", "rest"),
    ("Tailwind CSS", "tailwind"), ("C#", "csharp"), (".NET", "dotnet"), ("ASP.NET", ".net"), ("Go", "golang"),
    ("CI/CD", "cicd"), ("LLMs", "llm"), ("React (hooks)", "React"), ("  Python. ", "python"), ("scikit-learn", "sklearn"),
])
def test_spellings_of_one_skill_meet(a, b):
    assert skill_key(a) == skill_key(b) != ""


@pytest.mark.parametrize("a, b", [("C", "C++"), ("C", "C#"), ("Java", "JavaScript"), ("React", "React Native"), ("Go", "Django")])
def test_different_skills_stay_apart(a, b):
    assert skill_key(a) != skill_key(b)


def test_odd_names_have_no_key():
    assert skill_key(None) == skill_key(5) == skill_key("  ") == skill_key("()") == ""


def test_a_post_asking_only_for_strong_skills_scores_100():
    assert fit(PROFILE, ["Python", "FastAPI", "LLMs"], None) == (100, [])


def test_levels_and_missing_skills_lower_the_score_and_are_named():
    score, missing = fit(PROFILE, ["Python", "Postgres", "Docker", "Go", "Kubernetes"], None)
    assert score == round(100 * (1.0 + 0.8 + 0.5) / 5) == 46
    assert missing == ["Go", "Kubernetes"]


def test_a_post_with_nothing_the_profile_has_scores_zero():
    assert fit(PROFILE, ["Rust", "Elixir"], None) == (0, ["Rust", "Elixir"])


def test_years_beyond_the_owners_cost_a_little_each_with_a_floor():
    assert fit(PROFILE, ["Python"], 2)[0] == 100
    assert fit(PROFILE, ["Python"], 3)[0] == 85
    assert fit(PROFILE, ["Python"], 4)[0] == 70
    assert fit(PROFILE, ["Python"], 9)[0] == 55
    no_years = Profile.from_setting({"skills": {"Python": 3}})
    assert fit(no_years, ["Python"], 9)[0] == 100            # no years in the profile: not judged


def test_no_profile_or_no_skills_gives_no_score():
    assert fit(None, ["Python"], None) == (None, [])
    assert fit(PROFILE, [], None) == (None, [])


def test_the_missing_list_is_short():
    asked = [f"Tool{i}" for i in range(12)]
    assert len(fit(PROFILE, asked, None)[1]) == 8


@pytest.mark.parametrize("value", [None, "text", [], {}, {"skills": []}, {"skills": {}}, {"skills": {"": 3, "Python": "high", "Go": True}}])
def test_a_missing_or_damaged_profile_is_no_profile(value):
    assert Profile.from_setting(value) is None


def test_profile_levels_are_clamped_and_the_best_spelling_wins():
    p = Profile.from_setting({"years": -1, "skills": {"node": 1, "Node.js": 3, "Python": 9, "Go": 0}})
    assert p.skills == {"node": 1.0, "python": 1.0, "go": 0.5} and p.years is None


def test_the_models_skill_list_is_cleaned():
    raw = ["Python", " python ", "Node.js", "NodeJS", 7, None, "", "x" * 41, "React  Native"] + [f"T{i}" for i in range(20)]
    cleaned = clean_skills(raw)
    assert cleaned[:3] == ["Python", "Node.js", "React Native"] and len(cleaned) == 12
    assert clean_skills("Python") == [] and clean_skills(None) == []


POST = """Senior Backend Engineer. We build with Python, FastAPI and Postgres on AWS.
Our front end is Node.js and React Native. Nice to have: C++, ASP.NET, CI/CD.
We are going to grow reactive systems. Pay: $120,000 - $150,000 a year, or 45.50 an hour."""


def test_only_skills_the_post_names_are_kept():
    asked = ["Python", "FastAPI", "Postgres", "AWS", "NodeJS", "React Native", "C++", ".NET", "CI/CD",
             "Kubernetes", "Go", "C", "Java", "Docker"]
    assert skills_in_text(asked, POST) == ["Python", "FastAPI", "Postgres", "AWS", "NodeJS", "React Native",
                                           "C++", ".NET", "CI/CD"]
    assert skills_in_text(["Python"], "") == [] and skills_in_text([], POST) == []


@pytest.mark.parametrize("salary, kept", [
    ("$120,000 - $150,000 a year", True), ("$120000 to $150000", True), ("45.50 an hour", True),
    ("  $120,000   -   $150,000 ", True),
    ("$130,000 a year", False),          # a number the post does not hold
    ("$120k", False),                    # rewritten, not copied
    ("competitive", False), ("", False), (None, False), (120000, False), ("$120,000 " + "x" * 80, False),
])
def test_salary_is_kept_only_when_every_number_is_in_the_post(salary, kept):
    got = salary_in_text(salary, POST)
    assert (got is not None) == kept
    if kept:
        assert got == " ".join(salary.split())


def test_the_profile_file_becomes_the_settings_value():
    value = profile_setting({"years": 2, "skills": {"strong": ["Python", "Node.js"], "good": ["React", "nodejs"],
                                                    "some": ["Docker"]}})
    assert value == {"years": 2, "skills": {"Python": 3, "Node.js": 3, "React": 2, "Docker": 1}}
    p = Profile.from_setting(value)
    assert p.years == 2 and p.skills == {"python": 1.0, "node": 1.0, "react": 0.8, "docker": 0.5}
    assert profile_setting({"skills": {"good": ["Go"]}}) == {"years": None, "skills": {"Go": 2}}


@pytest.mark.parametrize("data", [
    None, [], {}, {"skills": []}, {"skills": {}}, {"skills": {"expert": ["Go"]}}, {"skills": {"strong": "Go"}},
    {"skills": {"strong": [3]}}, {"skills": {"strong": ["x" * 41]}}, {"years": "two", "skills": {"strong": ["Go"]}},
    {"years": -1, "skills": {"strong": ["Go"]}}, {"years": True, "skills": {"strong": ["Go"]}},
])
def test_a_wrong_profile_file_is_refused(data):
    with pytest.raises(ProfileFileError):
        profile_setting(data)
