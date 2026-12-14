"""Turn a RawJob into comparable keys and a database row.

- fingerprint(): the cross-source duplicate key (company + title + place).
- is_fresh(): the 48-hour rule.
- provisional_title(): a title for free-text posts until the model gives one.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from datetime import datetime, timedelta

from collector.sources.base import RawJob

FRESH_HOURS = 48

_COMPANY_SUFFIX = re.compile(
    r"\b(inc|llc|l\.l\.c|ltd|limited|gmbh|corp|corporation|co|company|plc|pvt|private|"
    r"s\.?a|b\.?v|ag|oy|ab|srl|sas|pty|technologies|technology|labs|hq)\b\.?",
    re.IGNORECASE,
)
_BRACKETS = re.compile(r"[\(\[\{][^\)\]\}]*[\)\]\}]")
_TITLE_TAIL = re.compile(r"\s+[-–—|/:]\s+(remote|hybrid|on-?site|anywhere|worldwide)\b.*$", re.IGNORECASE)


def norm(text: str | None) -> str:
    """Lowercase ASCII words separated by single spaces."""
    if not text:
        return ""
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    return " ".join(re.sub(r"[^a-z0-9+#]+", " ", text.lower()).split())


def norm_company(company: str | None) -> str:
    return norm(_COMPANY_SUFFIX.sub(" ", company or ""))


def norm_title(title: str | None) -> str:
    title = _TITLE_TAIL.sub("", title or "")
    return norm(_BRACKETS.sub(" ", title))


def place_key(job: RawJob) -> str:
    if job.is_remote:
        return "remote"
    first = (job.location or "").split(",")[0].split(";")[0]
    return "remote" if "remote" in first.lower() else norm(first)


def fingerprint(job: RawJob, title: str | None = None) -> str:
    """Same company, title and place on two sources give the same key.
    Without a company (or a title) there is nothing safe to compare, so the
    key falls back to the job's own ID and never matches another source."""
    company = norm_company(job.company)
    title_key = norm_title(title if title is not None else job.title)
    if company and title_key:
        basis = f"{company}|{title_key}|{place_key(job)}"
    else:
        basis = f"own|{job.source}|{job.source_id}"
    return hashlib.sha1(basis.encode("utf-8")).hexdigest()[:20]


def is_fresh(job: RawJob, now: datetime, hours: int = FRESH_HOURS) -> bool:
    """Posted within the last 48 hours. No post time counts as "first seen now"."""
    posted = job.posted_at or now
    if posted > now:
        posted = now  # a date in the future is a source's clock or data error
    return now - posted <= timedelta(hours=hours)


def provisional_title(job: RawJob) -> str:
    """A title for a free-text post: its first line, shortened."""
    if job.title:
        return job.title.strip()[:200]
    for line in job.description.splitlines():
        line = line.strip(" -*#|")
        if line:
            return line[:140]
    return "(untitled post)"
