"""Rules before the AI model (SPEC.md section 4, rules 3 to 7).

prefilter (before any detail request): title, seniority words, and place when
the location is known. postfilter (with the full text): the years check for
"Senior" titles, place when there was no location, language and blocklist.
Each rejection carries a short reason code for the run counts, never post text.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import yaml

from collector.geo import pakistan_in_region
from collector.pipeline.application import EMAIL_RE
from collector.pipeline.normalise import norm, norm_company
from collector.pipeline.run import Decision
from collector.sources.base import RawJob

CONFIG = Path(__file__).resolve().parents[2] / "config" / "rules.yaml"

# Tag on a remote job limited to a region that takes Pakistan in, or that the post itself
# opens to Pakistan. The job feed ranks it with the worldwide jobs (migration 12).
PK_OPEN = "pk_open"

_NUM = r"(\d{1,2})\s*(?:\+|plus)?\s*(?:(?:-|–|—|to)\s*(\d{1,2})\s*\+?\s*)?(?:years?|yrs?)\b"
# "3-5 years of experience", "2+ yrs professional ..."
YEARS_RE = re.compile(
    r"(?<![\d.])" + _NUM +
    r"[^.\n]{0,60}?\b(?:experienc\w*|exp|professional|industry|hands[- ]on|commercial|production)\b",
    re.IGNORECASE,
)
# "Experience: 2-3 years", "Experience required: 3 years"
YEARS_LABEL_RE = re.compile(r"\b(?:experience|exp)\b[^.\n\d]{0,30}?(?<![\d.])" + _NUM, re.IGNORECASE)

_STOPWORDS = {
    "en": "the and to of a in for is you with we our are be will on as your this that or have from an at by",
    "de": "und der die das zu mit für ist wir sie ein eine den im auf von dem bei oder sind ihre unsere werden als auch",
    "fr": "le la les et des de du un une pour avec nous vous est en sur dans au aux par ou sont votre notre",
    "es": "el la los las y de del un una para con nosotros es en por que se su tu o al como",
    "pt": "o a os as e de do da um uma para com nós é em por que se seu sua ou ao como",
    "nl": "de het een en van voor met wij je is op in te zijn ons onze bij of als ook",
    "it": "il lo la gli le e di del un una per con noi è in su che si o al come",
}
_STOPSETS = {lang: set(words.split()) for lang, words in _STOPWORDS.items()}


def _phrase_pattern(phrases: list[str]) -> re.Pattern[str]:
    parts = []
    for phrase in sorted({p.strip().lower() for p in phrases if p and p.strip()}, key=len, reverse=True):
        tokens = [re.escape(t) for t in re.split(r"[\s_\-]+", phrase) if t]
        parts.append(r"[\s_\-,]*".join(tokens))
    return re.compile(r"(?<![a-z0-9])(?:" + "|".join(parts) + r")(?![a-z0-9])", re.IGNORECASE)


def _host(url: str) -> str:
    try:
        return (urlsplit(url).hostname or "").lower()
    except ValueError:  # a malformed link, e.g. "http://[bad"
        return ""


@dataclass
class Place:
    remote: bool
    pakistan: bool
    scope: str | None          # 'worldwide' | 'region' | 'unclear' for remote jobs
    region_note: str | None
    open_to_pakistan: bool = False   # a remote job whose stated region takes Pakistan in ("APAC", "UTC+1 to UTC+6")


class Rules:
    def __init__(self, config: dict[str, Any], blocklist: list[dict[str, str]] | None = None) -> None:
        c = config
        self.strong = _phrase_pattern(c["title_strong"])
        self.weak = _phrase_pattern(c["title_weak"])
        self.exclude = _phrase_pattern(c["title_exclude"])
        self.drop_title = _phrase_pattern(c["title_drop"]) if c.get("title_drop") else None
        self.hiring = _phrase_pattern(c["hiring_phrases"])
        self.drop_senior = _phrase_pattern(c["seniority_drop"])
        self.senior = _phrase_pattern(c["senior_words"])
        self.max_years = int(c.get("max_years", 3))
        self.remote = _phrase_pattern(c["remote_words"])
        self.not_remote = _phrase_pattern(c["not_remote_phrases"])
        self.pakistan = _phrase_pattern(c["pakistan_words"])
        self.worldwide = _phrase_pattern(c["worldwide_words"])
        self.web_roles = _phrase_pattern(c["web_roles"])
        self.track_patterns = [(track, _phrase_pattern(words)) for track, words in (c.get("track_keywords") or {}).items()]
        self.fallback_track = c.get("fallback_track", "fullstack")
        blocklist = blocklist or []
        self.block_companies = [norm_company(b["value"]) for b in blocklist if b["kind"] == "company"]
        # Built-in: companies that repost other employers' jobs (config, company_drop).
        self.block_companies += [norm_company(str(name)) for name in (c.get("company_drop") or [])]
        self.block_companies = [c for c in self.block_companies if c]
        self.block_domains = [b["value"].strip().lower().lstrip("@.") for b in blocklist if b["kind"] == "domain"]
        self.block_emails = {b["value"].strip().lower() for b in blocklist if b["kind"] == "email"}

    @classmethod
    def load(cls, blocklist: list[dict[str, str]] | None = None, path: Path = CONFIG) -> "Rules":
        return cls(yaml.safe_load(path.read_text(encoding="utf-8")), blocklist)

    # ---- single checks ----

    def title_ok(self, job: RawJob, title: str) -> bool:
        if job.free_text:
            body = job.description
            return bool((self.strong.search(body) or self.weak.search(body)) and self.hiring.search(body))
        if self.strong.search(title):
            return True
        return bool(self.weak.search(title) and not self.exclude.search(title))

    def years_asked(self, text: str) -> int | None:
        """The experience the post asks for: the largest of the lower bounds it
        states ("3-5 years" counts as 3). None when no figure is found."""
        found = [int(m.group(1)) for regex in (YEARS_RE, YEARS_LABEL_RE)
                 for m in regex.finditer(text or "") if int(m.group(1)) <= 15]
        return max(found) if found else None

    def _says_remote(self, text: str) -> bool:
        return bool(text and self.remote.search(text) and not self.not_remote.search(text))

    def place(self, job: RawJob, use_description: bool) -> Place | None:
        """Where the job is. None when it cannot be told yet (no location, and the
        description is not to be used or not fetched yet)."""
        location = job.location or ""
        if job.free_text:
            texts = [job.description]
        elif location or job.is_remote is not None:
            texts = [location, job.title or ""]
        elif use_description:
            texts = [job.title or "", job.description[:4000]]
        else:
            return None
        joined = "\n".join(texts)
        pakistan = bool(self.pakistan.search(joined)) or job.extra.get("country") == "PK"
        worldwide_location = bool(location and self.worldwide.search(location))
        remote = bool(job.is_remote) or self._says_remote(joined) or (
            worldwide_location and not self.not_remote.search(location))
        if job.source == "linkedin_apify":
            remote = job.is_remote is True
        if job.extra.get("workplace") in ("onsite", "hybrid"):
            remote = False   # the board's own field says so, whatever words the location holds
        scope = note = None
        inside = False
        if remote:
            note = location.strip() or None
            leftover = norm(self.worldwide.sub(" ", self.remote.sub(" ", location))) if location else ""
            if worldwide_location and not self.pakistan.search(location):
                scope = "worldwide"
            elif leftover and not job.free_text:
                scope, note = "region", location.strip()
                inside = not pakistan and pakistan_in_region(location) is True
            else:
                scope = "unclear"
        return Place(remote, pakistan, scope, note, inside)

    def is_english(self, text: str) -> bool:
        words = re.findall(r"[a-zà-ÿ]+", (text or "")[:4000].lower())
        if len(words) < 15:
            return True  # too short to judge (a title alone)
        scores = {lang: sum(1 for w in words if w in stop) for lang, stop in _STOPSETS.items()}
        other = max(v for lang, v in scores.items() if lang != "en")
        # Not English only when another language clearly shows: a list of tools
        # ("Stack: Python, Django, ...") has few stop words in any language.
        return not (other >= 3 and other > scores["en"])

    def company_blocked(self, job: RawJob) -> bool:
        """The company name alone: known from the listing, before any detail page is read."""
        company = norm_company(job.company or (job.description.split("\n", 1)[0] if job.free_text else ""))
        return any(re.search(rf"(?<![a-z0-9]){re.escape(blocked)}(?![a-z0-9])", company)
                   for blocked in self.block_companies)

    def blocked(self, job: RawJob) -> bool:
        if self.company_blocked(job):
            return True
        emails = {e.lower() for e in EMAIL_RE.findall(job.description or "")}
        if emails & self.block_emails:
            return True
        hosts = {_host(u) for u in (job.url, job.apply_url) if u}
        hosts |= {e.rsplit("@", 1)[1] for e in emails}
        return any(h == d or h.endswith("." + d) for h in hosts for d in self.block_domains if d)

    def email_blocked(self, email: str) -> bool:
        email = (email or "").strip().lower()
        domain = email.rsplit("@", 1)[-1]
        return email in self.block_emails or any(
            domain == d or domain.endswith("." + d) for d in self.block_domains if d)

    def guess_track(self, title: str, text: str) -> str:
        """A track from keywords, for when no AI model is available."""
        for haystack in (title or "", (text or "")[:3000]):
            for track, pattern in self.track_patterns:
                if pattern.search(haystack):
                    return track
        return self.fallback_track

    def is_web_role(self, title: str) -> bool:
        return bool(self.web_roles.search(title or ""))

    # ---- stages ----

    def _place_decision(self, job: RawJob, title: str, place: Place) -> Decision:
        if not (place.remote or place.pakistan):
            if job.extra.get("work_arrangement_unclear"):
                return Decision(True, updates={"tags": ["work_arrangement_unclear"]})
            return Decision(False, "place")
        web = bool(self.web_roles.search(title)) if not job.free_text else False
        inside = place.pakistan or place.open_to_pakistan
        if place.remote and (place.scope != "region" or inside):
            tier = 1
        elif place.remote:
            tier = 2
        else:
            tier = 4 if web else 3
        tags = (["remote"] if place.remote else []) + (["pakistan"] if place.pakistan else [])
        if place.remote and job.source == "linkedin_apify":
            tags.append("remote_evidence")
        if place.open_to_pakistan:
            tags.append(PK_OPEN)
        elif place.scope == "region" and not place.pakistan:
            tags.append("region")
        if job.extra.get("card_only"):
            tags.append("card_only")   # saved from a search card: the post's own text was not read
        return Decision(True, updates={
            "is_remote": place.remote,
            "remote_scope": place.scope,
            "region_note": place.region_note if place.scope == "region" else None,
            "country": "PK" if place.pakistan and not place.remote else None,
            "tier": tier,
            "tags": tags,
        })

    def title_decision(self, job: RawJob, title: str) -> Decision:
        """The checks that need the title alone. The company boards source runs them on
        every posting of a board, before anything else, to keep only what can pass."""
        if not self.title_ok(job, title):
            return Decision(False, "title")
        if not job.free_text and self.drop_title is not None and self.drop_title.search(title):
            return Decision(False, "title_kind")
        if not job.free_text and self.drop_senior.search(title):
            return Decision(False, "seniority")
        return Decision(True)

    def fits_title(self, job: RawJob) -> bool:
        return self.title_decision(job, job.title or "").keep

    def fits_listing(self, job: RawJob) -> bool:
        """What a listing alone can rule out: the title, and a blocked company. A board
        whose posts all fail here counts as holding nothing for us and is read once a day."""
        return self.fits_title(job) and not self.company_blocked(job)

    def prefilter(self, job: RawJob, title: str) -> Decision:
        decision = self.title_decision(job, title)
        if not decision.keep:
            return decision
        if self.company_blocked(job):   # before the detail page: a blocked company costs no request
            return Decision(False, "blocklist")
        place = self.place(job, use_description=False)
        if place is not None:
            return self._place_decision(job, title, place)
        return Decision(True)

    def postfilter(self, job: RawJob, title: str) -> Decision:
        if not job.free_text and self.senior.search(title):
            years = self.years_asked(job.description)
            if years is None or years > self.max_years:
                return Decision(False, "seniority")
        place = self.place(job, use_description=True)
        decision = self._place_decision(job, title, place)
        if not decision.keep:
            return decision
        if not self.is_english(f"{title}\n{job.description}"):
            return Decision(False, "language")
        if self.blocked(job):
            return Decision(False, "blocklist")
        return decision
