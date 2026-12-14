"""Stops private data from becoming public. The repo is public.

Run by the git hooks in .githooks/ (enable once per clone:
    git config core.hooksPath .githooks).

    --staged         check the files staged for commit      (pre-commit)
    --message FILE   check a commit message                 (commit-msg)
    --tree REF       check every file in a commit, e.g. HEAD (pre-push, CI)

It blocks:
- private paths (cvs/, private/, CONTEXT.md, PROMPT.md, BUILD_PROMPT.md,
  interview reference files, .env files, PDFs);
- email addresses, except reserved example domains;
- Pakistani phone numbers;
- every term in private/forbidden_terms.txt (names, employers, clients).
  That file is git-ignored, so the list itself never becomes public.
  Without it (as in CI) the other checks still run.

Findings name the file, line and rule, never the matched text.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TERMS_FILE = ROOT / "private" / "forbidden_terms.txt"

FORBIDDEN_PATHS = [
    re.compile(p, re.IGNORECASE)
    for p in (
        r"^cvs/",
        r"^private/",
        r"(^|/)CONTEXT\.md$",
        r"(^|/)PROMPT\.md$",
        r"(^|/)BUILD_PROMPT\.md$",
        r"_INTERVIEW_REFERENCE\.md$",
        r"(^|/)\.env",
        r"\.pdf$",
    )
]

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,}")
ALLOWED_EMAIL_DOMAINS = (
    "example.com",
    "example.org",
    "example.net",
    "test",
    "invalid",
    "example",
    "localhost",
    "users.noreply.github.com",
)
ALLOWED_EMAILS = {"noreply@anthropic.com"}  # commit co-author trailer

PHONE_RES = [
    re.compile(r"\+\s?92[\s\-.]?\d{2,3}[\s\-.]?\d{3,4}[\s\-.]?\d{3,4}"),
    re.compile(r"(?<!\d)03\d{2}[\s\-.]?\d{7}(?!\d)"),
]


def load_terms(path: Path = TERMS_FILE) -> list[re.Pattern[str]] | None:
    if not path.exists():
        return None
    patterns = []
    for line in path.read_text(encoding="utf-8").splitlines():
        term = line.strip()
        if term and not term.startswith("#"):
            patterns.append(term_pattern(term))
    return patterns


def term_pattern(term: str) -> re.Pattern[str]:
    """Case-insensitive. Spaces in a term also match _ - . or nothing.
    Word terms must stand alone; digit terms match anywhere."""
    tokens = [t for t in re.split(r"[\s_\-.]+", term) if t]
    body = r"[\s_\-.]*".join(re.escape(t) for t in tokens)
    if re.fullmatch(r"[+\d\s_\-.]+", term):
        return re.compile(body)
    return re.compile(r"(?<![A-Za-z0-9])" + body + r"(?![A-Za-z0-9])", re.IGNORECASE)


def email_allowed(address: str) -> bool:
    if address.lower() in ALLOWED_EMAILS:
        return True
    domain = address.rsplit("@", 1)[1].lower()
    return any(domain == d or domain.endswith("." + d) for d in ALLOWED_EMAIL_DOMAINS)


def path_forbidden(path: str) -> bool:
    norm = path.replace("\\", "/")
    return any(p.search(norm) for p in FORBIDDEN_PATHS)


def scan_text(text: str, terms: list[re.Pattern[str]] | None) -> list[tuple[int, str]]:
    """Return (line number, rule) for each problem found."""
    found: list[tuple[int, str]] = []
    for n, line in enumerate(text.splitlines(), start=1):
        for match in EMAIL_RE.finditer(line):
            if not email_allowed(match.group(0)):
                found.append((n, "email address"))
                break
        if any(p.search(line) for p in PHONE_RES):
            found.append((n, "phone number"))
        for i, pattern in enumerate(terms or [], start=1):
            if pattern.search(line):
                found.append((n, f"private term #{i}"))
    return found


def _git(*args: str) -> bytes:
    return subprocess.run(
        ["git", *args], cwd=ROOT, check=True, capture_output=True
    ).stdout


def _decode(blob: bytes) -> str | None:
    if b"\0" in blob:
        return None  # binary: only the path check applies
    return blob.decode("utf-8", errors="replace")


def check_files(files: list[tuple[str, bytes]], terms) -> list[str]:
    problems = []
    for path, blob in files:
        if path_forbidden(path):
            problems.append(f"{path}: private path, must not be committed")
            continue
        text = _decode(blob)
        if text is None:
            continue
        problems.extend(f"{path}:{n}: {rule}" for n, rule in scan_text(text, terms))
    return problems


def staged_files() -> list[tuple[str, bytes]]:
    names = _git("diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z").decode()
    return [(p, _git("show", f":{p}")) for p in names.split("\0") if p]


def tree_files(ref: str) -> list[tuple[str, bytes]]:
    names = _git("ls-tree", "-r", "--name-only", "-z", ref).decode()
    return [(p, _git("show", f"{ref}:{p}")) for p in names.split("\0") if p]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--staged", action="store_true")
    mode.add_argument("--message", metavar="FILE")
    mode.add_argument("--tree", metavar="REF")
    args = parser.parse_args(argv)

    terms = load_terms()
    if terms is None:
        print("check_public: private/forbidden_terms.txt not found; "
              "checking paths, email addresses and phone numbers only.")

    if args.message:
        text = Path(args.message).read_text(encoding="utf-8", errors="replace")
        text = "\n".join(l for l in text.splitlines() if not l.startswith("#"))
        problems = [f"commit message:{n}: {rule}" for n, rule in scan_text(text, terms)]
    elif args.staged:
        problems = check_files(staged_files(), terms)
    else:
        problems = check_files(tree_files(args.tree), terms)

    if problems:
        print("check_public: BLOCKED. Private data would become public:")
        for p in problems:
            print("  " + p)
        return 1
    print("check_public: ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
