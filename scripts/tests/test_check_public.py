"""Tests for the commit guard. All data here is made up."""

from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("check_public", ROOT / "scripts" / "check_public.py")
cp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cp)

AT = "@"


def rules(text, terms=None):
    return [rule for _n, rule in cp.scan_text(text, terms)]


def test_private_paths_are_forbidden():
    for path in (
        "cvs/any.pdf",
        "cvs/source/x.tex",
        "private/templates.yaml",
        "CONTEXT.md",
        "PROMPT.md",
        "BUILD_PROMPT.md",
        "docs/SOMEONE_INTERVIEW_REFERENCE.md",
        ".env",
        ".env.local",
        "dashboard/.env.production",
        "fixtures/cv.PDF",
    ):
        assert cp.path_forbidden(path), path


def test_public_paths_are_allowed():
    for path in ("SPEC.md", "CLAUDE.md", "collector/main.py", "config/keywords.yaml", "scripts/seed.py"):
        assert not cp.path_forbidden(path), path


def test_real_looking_email_is_blocked():
    assert rules(f"write to someone{AT}acme-corp.io today") == ["email address"]


def test_example_and_noreply_emails_are_allowed():
    assert rules(f"jane{AT}example.com and x{AT}mail.test") == []
    assert rules(f"Co-Authored-By: Claude <noreply{AT}anthropic.com>") == []


def test_package_and_action_refs_are_not_emails():
    assert rules('uses: actions/checkout@v7  "@supabase/supabase-js": "^2"') == []


def test_phone_numbers_are_blocked():
    # Built at runtime so this file holds nothing phone-shaped.
    digits = "1234" + "567"
    assert rules("call +92 300 " + digits) == ["phone number"]
    assert rules("call 0300-" + digits) == ["phone number"]
    assert rules("id 2030012345678") == []


def test_terms_match_across_separators_and_case():
    terms = [cp.term_pattern("Jane Placeholder")]
    assert rules("by jane_placeholder", terms) == ["private term #1"]
    assert rules("JANE-PLACEHOLDER.pdf", terms) == ["private term #1"]
    assert rules("janeplaceholder", terms) == ["private term #1"]
    assert rules("janeplaceholders", terms) == []


def test_word_terms_need_word_edges():
    terms = [cp.term_pattern("Acme")]
    assert rules("at Acme today", terms) == ["private term #1"]
    assert rules("acmeville", terms) == []


def test_digit_terms_match_inside_longer_numbers():
    terms = [cp.term_pattern("5550123")]
    assert rules("tel 9235550123", terms) == ["private term #1"]


def test_terms_file_is_optional(tmp_path):
    assert cp.load_terms(tmp_path / "missing.txt") is None
    f = tmp_path / "terms.txt"
    f.write_text("# comment\n\nAcme\n", encoding="utf-8")
    assert len(cp.load_terms(f)) == 1
