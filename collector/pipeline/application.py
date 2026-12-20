"""Find explicit email application instructions in the original post."""

from __future__ import annotations

import re

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,}")
_AT = r"(?:@|\s*[\[({<]\s*at\s*[\])}>]\s*|\s+at\s+)"
_DOT = r"(?:\.|\s*[\[({<]\s*dot\s*[\])}>]\s*|\s+dot\s+)"
_ADDRESS = re.compile(
    rf"(?<![\w.%+\-])(?P<local>[A-Za-z0-9._%+\-]+){_AT}"
    rf"(?P<domain>[A-Za-z0-9-]+(?:{_DOT}[A-Za-z0-9-]+)*{_DOT}[A-Za-z]{{2,}})"
    r"(?![\w-])", re.I,
)
_MATERIAL = r"(?:cv|r[eé]sum[eé]|application|cover letter|portfolio)"
_BEFORE = re.compile(
    rf"(?:\b(?:e-?mail|send|submit|share|forward)\s+(?:us\s+|me\s+)?(?:a copy of\s+)?"
    rf"(?:your\s+)?{_MATERIAL}(?:\s+(?:and|or|with)\s+(?:your\s+)?{_MATERIAL})?"
    rf"\s*(?:to|at|via)?|\bapply\s+(?:to|at|via(?: e-?mail)?|by e-?mail(?:ing)?(?:\s+to)?)"
    rf"|\b(?:to apply|how to apply)\s*[:\-–]?\s*(?:please\s+)?(?:e-?mail|write to)?"
    rf"|\bapplications?\s+(?:by e-?mail\s+)?(?:to|at))"
    r"\s*[:\-–>]?\s*[(<\[]?\s*(?:mailto:)?$",
    re.I,
)
_AFTER = re.compile(rf"^[>\])]?\s*(?:(?:with|your)\s+(?:your\s+)?{_MATERIAL}\b|to apply\b)", re.I)
_EMAIL_VERB = re.compile(r"\be-?mail\s*[:\-–]?\s*[(<\[]?\s*(?:mailto:)?$", re.I)
_NEGATIVE = re.compile(r"\b(?:do not|don't|never|no)\s+(?:e-?mail|send|submit|apply|applications?)\b", re.I)


def application_evidence(text: str) -> dict[str, str]:
    """Addresses explicitly invited for applications, with their exact source excerpt."""
    found: dict[str, str] = {}
    for match in _ADDRESS.finditer(text):
        address = match["local"] + "@" + re.sub(_DOT, ".", match["domain"], flags=re.I)
        if not EMAIL_RE.fullmatch(address):
            continue
        before = text[max(0, match.start() - 160):match.start()]
        after = text[match.end():match.end() + 80]
        instruction = _BEFORE.search(before)
        following = _AFTER.match(after)
        if not instruction and following:
            instruction = _EMAIL_VERB.search(before)
        if not instruction:
            continue
        lead = before[:instruction.start()].rstrip()
        # Negation in the instruction's clause, rather than unrelated text further up the post.
        clause = re.split(r"[.!?\n;]", lead)[-1]
        if _NEGATIVE.search(clause + " " + instruction.group()):
            continue
        excerpt = before[instruction.start():] + match.group() + (following.group() if following else "")
        found.setdefault(address.lower(), excerpt.strip())
    return found
