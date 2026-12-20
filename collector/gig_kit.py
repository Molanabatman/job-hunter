"""The gig kit (SCOPE.md section 5, M15): shop-window text written from the owner's projects file.

For up to four Fiverr gigs (the limit for a new seller), each for one kind of work:
- a title, search keywords, a description, three packages with price and delivery time, and
  answers to common questions;
- the same offer as an Upwork Project Catalog listing (three tiers).
Then the Upwork profile text and a LinkedIn Service Page.

The gig kinds are the kinds of work that show up most in the collected leads (when the database
can be read), else the kinds the projects file covers most. A kind needs at least one project.

Every claim comes from the projects file. Code checks each answer: no links or addresses (Fiverr
forbids them in gig text), no claims of years, ratings or guarantees, numbers only from the
projects or the packages, tools only from the projects' stacks, and package prices and delivery
times inside the projects' ranges. The kit is written to the private folder; the owner reads
every line and posts it by hand.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from collector.pipeline.classify import BadAnswer, parse_object
from collector.pipeline.lead_drafts import _BANNED, _LINK, _NUMBER
from collector.pipeline.llm import AllProvidersOut, ModelChain
from collector.projects import OwnerProject, named_tools, without_tools

MAX_GIGS = 4
KIND_LABELS = {
    "website": "Website", "frontend": "Frontend", "backend": "Backend", "fullstack": "Full stack web app",
    "mobile_app": "Mobile app", "crm_erp": "CRM / ERP", "automation": "Automation",
    "ai_automation": "AI automation", "genai_app": "Generative AI app", "ai_video": "AI video", "seo": "SEO",
}

GIG_PROMPT = """\
You write one Fiverr gig for a freelance developer, from the developer's real past projects only.

The user message is a JSON object with "kind" (the kind of work), "projects" (the developer's real projects of this kind: title, stack, what was built), "price_usd" and "delivery_days" (the [min, max] ranges the developer charges and needs).

Answer with one JSON object with exactly these keys:
- "title": the gig title, starting "I will", at most 80 characters.
- "catalog_title": the same offer as an Upwork Project Catalog title, starting "You will get", at most 75 characters.
- "keywords": five search tags, each one to three words.
- "description": 120 to 220 words in short plain paragraphs (separate paragraphs with a blank line): what the buyer gets, how the work goes, and what was built before, using only the projects' facts.
- "packages": three packages, cheapest first, each {"name": "Basic" | "Standard" | "Premium", "summary": at most 20 words, "price_usd": a whole number inside price_usd, "delivery_days": a whole number inside delivery_days, "revisions": 0 to 3}.
- "faq": three to five common buyer questions, each {"q": at most 20 words, "a": at most 45 words}.

Name a tool or platform only if a project's stack names it. Use a number only if a project or a package states it. Never write: links, email addresses, phone numbers, years of experience, numbers of clients or orders, ratings, reviews, certifications, guarantees, "expert", "top-rated", or anything not in the projects.
"""

PROFILE_PROMPT = """\
You write a freelance developer's Upwork profile and LinkedIn Service Page, from the developer's real past projects only.

The user message is a JSON object with "kinds" (the kinds of work to lead with, most wanted first) and "projects" (the developer's real projects: title, kinds, stack, what was built).

Answer with one JSON object with exactly these keys:
- "upwork_title": a profile title, at most 70 characters, naming the main kinds of work.
- "upwork_overview": 150 to 260 words in short plain paragraphs (separate paragraphs with a blank line): the problems the developer solves, what was built before (from the projects), and how a project runs.
- "linkedin_services": three to eight short service names (two to four words each).
- "linkedin_description": at most 480 characters about the services, from the projects.

Name a tool or platform only if a project's stack names it. Use a number only if a project states it. Never write: links, email addresses, phone numbers, years of experience, numbers of clients, ratings, reviews, certifications, guarantees, "expert", "top-rated", or anything not in the projects.
"""


# A bare web address ("shop.example.com"); tool names that look like one are removed first.
_DOMAIN = re.compile(r"\b[a-z0-9-]+\.(?:com|net|org|io|dev|app|co|ai|pk|me|site|store|shop)\b", re.IGNORECASE)
_DOMAIN_LIKE_TOOLS = re.compile(r"\b(?:make\.com|asp\.net)\b", re.IGNORECASE)


class KitRejected(Exception):
    """An answer failed a check. The reason is a short code, never the text."""


# ---- checks ---------------------------------------------------------------------------------


@dataclass
class Facts:
    """What the kit may claim: the projects' text, numbers and tools."""
    projects: list[OwnerProject]
    numbers: set[str] = field(default_factory=set)
    tools: set[str] = field(default_factory=set)

    def __post_init__(self) -> None:
        text = " ".join(p.facts_text() for p in self.projects)
        self.numbers = {n.replace(",", "") for n in _NUMBER.findall(without_tools(text))}
        self.tools = named_tools(text)


def _text(value: Any, code: str, facts: Facts, *, max_words: int, min_words: int = 1,
          max_chars: int | None = None, extra_numbers: set[str] = frozenset()) -> str:
    if not isinstance(value, str) or not value.strip():
        raise KitRejected(code + "_missing")
    text = "\n\n".join(" ".join(p.split()) for p in value.replace("\r\n", "\n").split("\n\n") if p.strip())
    words = len(text.split())
    if not min_words <= words <= max_words or (max_chars is not None and len(text) > max_chars):
        raise KitRejected(code + "_length")
    if "@" in text or _LINK.search(text) or _DOMAIN.search(_DOMAIN_LIKE_TOOLS.sub(" ", text)):
        raise KitRejected(code + "_contact")
    if _BANNED.search(text):
        raise KitRejected(code + "_banned")
    if not all(n.replace(",", "") in facts.numbers | extra_numbers for n in _NUMBER.findall(without_tools(text))):
        raise KitRejected(code + "_number")
    if not named_tools(text) <= facts.tools:
        raise KitRejected(code + "_tool")
    return text


def _whole(value: Any, low: int, high: int, code: str) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or int(value) != value:
        raise KitRejected(code + "_not_number")
    if not low <= int(value) <= high:
        raise KitRejected(code + "_outside_range")
    return int(value)


def check_gig(answer: dict[str, Any], kind: str, facts: Facts) -> dict[str, Any]:
    """The checked gig, or KitRejected with a short reason code."""
    p_low = min(p.price_min_usd for p in facts.projects)
    p_high = max(p.price_max_usd for p in facts.projects)
    d_low = min(p.delivery_min_days for p in facts.projects)
    d_high = max(p.delivery_max_days for p in facts.projects)

    raw_packages = answer.get("packages")
    if not isinstance(raw_packages, list) or len(raw_packages) != 3:
        raise KitRejected("packages_missing")
    packages = []
    for item, name in zip(raw_packages, ("Basic", "Standard", "Premium")):
        if not isinstance(item, dict):
            raise KitRejected("packages_missing")
        price = _whole(item.get("price_usd"), p_low, p_high, "price")
        days = _whole(item.get("delivery_days"), d_low, d_high, "delivery")
        revisions = _whole(item.get("revisions"), 0, 3, "revisions")
        packages.append({"name": name, "price_usd": price, "delivery_days": days, "revisions": revisions,
                         "summary": None, "_raw_summary": item.get("summary")})
    prices = [p["price_usd"] for p in packages]
    if not prices[0] < prices[1] < prices[2]:
        raise KitRejected("prices_not_rising")
    package_numbers = {str(n) for p in packages for n in (p["price_usd"], p["delivery_days"], p["revisions"])}
    for p in packages:
        p["summary"] = _text(p.pop("_raw_summary"), "package", facts, max_words=20, extra_numbers=package_numbers)

    title = _text(answer.get("title"), "title", facts, max_words=16, max_chars=80)
    if not title.lower().startswith("i will"):
        raise KitRejected("title_form")
    catalog = _text(answer.get("catalog_title"), "catalog_title", facts, max_words=16, max_chars=75)
    if not catalog.lower().startswith("you will get"):
        raise KitRejected("catalog_title_form")
    keywords = answer.get("keywords")
    if not isinstance(keywords, list) or not 3 <= len(keywords) <= 5:
        raise KitRejected("keywords_missing")
    tags = [_text(k, "keyword", facts, max_words=3, max_chars=20) for k in keywords]
    description = _text(answer.get("description"), "description", facts, min_words=80, max_words=260,
                        extra_numbers=package_numbers)
    faq_raw = answer.get("faq")
    if not isinstance(faq_raw, list) or not 3 <= len(faq_raw) <= 5:
        raise KitRejected("faq_missing")
    faq = []
    for item in faq_raw:
        if not isinstance(item, dict):
            raise KitRejected("faq_missing")
        faq.append({"q": _text(item.get("q"), "faq_q", facts, max_words=25, extra_numbers=package_numbers),
                    "a": _text(item.get("a"), "faq_a", facts, max_words=50, extra_numbers=package_numbers)})
    return {"kind": kind, "title": title, "catalog_title": catalog, "keywords": tags,
            "description": description, "packages": packages, "faq": faq,
            "portfolio": [{"title": p.title, "link": p.link} for p in facts.projects]}


def check_profile(answer: dict[str, Any], facts: Facts) -> dict[str, Any]:
    title = _text(answer.get("upwork_title"), "upwork_title", facts, max_words=14, max_chars=70)
    overview = _text(answer.get("upwork_overview"), "upwork_overview", facts, min_words=100, max_words=300)
    services = answer.get("linkedin_services")
    if not isinstance(services, list) or not 3 <= len(services) <= 8:
        raise KitRejected("linkedin_services_missing")
    names = [_text(s, "linkedin_service", facts, max_words=5, max_chars=40) for s in services]
    about = _text(answer.get("linkedin_description"), "linkedin_description", facts, max_words=90, max_chars=500)
    return {"upwork_title": title, "upwork_overview": overview, "linkedin_services": names, "linkedin_description": about}


# ---- choosing the gigs ----------------------------------------------------------------------


def pick_kinds(projects: list[OwnerProject], lead_counts: dict[str, int] | None = None,
               wanted: list[str] | None = None) -> list[str]:
    """Up to MAX_GIGS kinds with at least one project: the owner's list if given, else the kinds
    most common in the leads, else the kinds most projects cover."""
    covered: dict[str, int] = {}
    for p in projects:
        for k in p.kinds:
            covered[k] = covered.get(k, 0) + 1
    if wanted:
        order = [k for k in wanted if k in covered]
    else:
        counts = lead_counts or {}
        order = sorted(covered, key=lambda k: (-counts.get(k, 0), -covered[k], k))
    return [k for k in order if k != "other"][:MAX_GIGS]


# ---- the model calls ------------------------------------------------------------------------


def _ask(chain: ModelChain, system: str, user: str, check) -> tuple[dict[str, Any] | None, list[str]]:
    tried: set[str] = set()
    reasons: list[str] = []
    while chain.available(tried):
        try:
            text, provider = chain.complete(system, user, exclude=tried)
        except AllProvidersOut:
            break
        tried.add(provider.name)
        try:
            return check(parse_object(text)), reasons
        except BadAnswer:
            reasons.append("not_json")
            chain.report_bad_answer(provider)
        except KitRejected as exc:
            reasons.append(str(exc))
    return None, reasons


def _project_json(p: OwnerProject) -> dict[str, Any]:
    return {"title": p.title, "kinds": list(p.kinds), "stack": list(p.stack), "built": p.built}


def write_gig(chain: ModelChain, kind: str, projects: list[OwnerProject]) -> tuple[dict[str, Any] | None, list[str]]:
    mine = [p for p in projects if kind in p.kinds]
    facts = Facts(mine)
    user = json.dumps({
        "kind": KIND_LABELS.get(kind, kind),
        "projects": [_project_json(p) for p in mine],
        "price_usd": [min(p.price_min_usd for p in mine), max(p.price_max_usd for p in mine)],
        "delivery_days": [min(p.delivery_min_days for p in mine), max(p.delivery_max_days for p in mine)],
    }, ensure_ascii=False)
    return _ask(chain, GIG_PROMPT, user, lambda a: check_gig(a, kind, facts))


def write_profile(chain: ModelChain, kinds: list[str], projects: list[OwnerProject]) -> tuple[dict[str, Any] | None, list[str]]:
    facts = Facts(projects)
    user = json.dumps({"kinds": [KIND_LABELS.get(k, k) for k in kinds],
                       "projects": [_project_json(p) for p in projects]}, ensure_ascii=False)
    return _ask(chain, PROFILE_PROMPT, user, lambda a: check_profile(a, facts))


# ---- the kit as Markdown --------------------------------------------------------------------


def render(gigs: list[tuple[str, dict[str, Any] | None, list[str]]], profile: tuple[dict[str, Any] | None, list[str]],
           kinds_from: str, now: datetime) -> str:
    out = [
        "# Gig kit",
        "",
        f"Written {now:%d %b %Y} from your projects file. Kinds of work: {kinds_from}.",
        "",
        "Read every line before you post it. Every claim must be true: change anything that is not.",
        "Post by hand. Fiverr allows up to four gigs for a new seller. Gig text must not hold links or contact details.",
        "",
    ]
    for n, (kind, gig, reasons) in enumerate(gigs, 1):
        out += [f"## Gig {n}: {KIND_LABELS.get(kind, kind)}", ""]
        if gig is None:
            out += [f"No answer passed the checks (reasons: {', '.join(reasons) or 'no model answered'}). "
                    "Run the script again later.", ""]
            continue
        out += [f"**Title:** {gig['title']}", "", f"**Search tags:** {', '.join(gig['keywords'])}", "",
                "**Description:**", "", gig["description"], "", "**Packages:**", "",
                "| Package | What the buyer gets | Price | Delivery | Revisions |", "|---|---|---|---|---|"]
        for p in gig["packages"]:
            out.append(f"| {p['name']} | {p['summary']} | ${p['price_usd']} | {p['delivery_days']} days | {p['revisions']} |")
        out += ["", "**Questions and answers:**", ""]
        for item in gig["faq"]:
            out += [f"- **{item['q']}** {item['a']}"]
        out += ["", f"**Upwork Project Catalog:** {gig['catalog_title']}. Use the same three tiers "
                "(Starter, Standard, Advanced) with the prices and delivery times above.", "",
                "**Portfolio items to add (from your projects file):**", ""]
        out += [f"- {p['title']}: {p['link']}" for p in gig["portfolio"]]
        out.append("")
    data, reasons = profile
    out += ["## Upwork profile", ""]
    if data is None:
        out += [f"No answer passed the checks (reasons: {', '.join(reasons) or 'no model answered'}).", ""]
    else:
        out += [f"**Title:** {data['upwork_title']}", "", "**Overview:**", "", data["upwork_overview"], "",
                "**Hourly rate:** your choice; it is not in the projects file.", "",
                "## LinkedIn Service Page", "",
                f"**Services:** {', '.join(data['linkedin_services'])}", "",
                f"**Description:** {data['linkedin_description']}", ""]
    return "\n".join(out)
