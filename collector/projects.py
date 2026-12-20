"""The owner's projects file (SCOPE.md section 5): real projects that first-message drafts and the
gig kit may cite. Every claim the system makes about the owner comes from this file.

The file is private (private/projects.yaml, git-ignored). config/projects.example.yaml shows the
format with made-up projects. scripts/load_projects.py checks the file and loads it into the
owner_projects table once it says `approved: true`.

Errors name the project and the field, never a value: the file is private.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import yaml

MAX_PROJECTS = 40
_ID = re.compile(r"^[a-z0-9][a-z0-9_-]{0,39}$")


class ProjectsFileError(ValueError):
    """The projects file is not usable. The message names the place, never the private value."""


@dataclass(frozen=True)
class OwnerProject:
    id: str
    title: str
    link: str
    kinds: tuple[str, ...]
    stack: tuple[str, ...]
    built: str
    price_min_usd: int
    price_max_usd: int
    delivery_min_days: int
    delivery_max_days: int

    def facts_text(self) -> str:
        """Everything the file says about this project, as one text: a draft's numbers and
        names must come from here."""
        return " ".join([
            self.title, self.link, " ".join(self.stack), self.built,
            f"{self.price_min_usd} {self.price_max_usd} {self.delivery_min_days} {self.delivery_max_days}",
        ])

    def row(self) -> dict[str, Any]:
        return {
            "id": self.id, "title": self.title, "link": self.link, "kinds": list(self.kinds),
            "stack": list(self.stack), "built": self.built,
            "price_min_usd": self.price_min_usd, "price_max_usd": self.price_max_usd,
            "delivery_min_days": self.delivery_min_days, "delivery_max_days": self.delivery_max_days,
        }


def _text(value: Any, where: str, low: int, high: int) -> str:
    if not isinstance(value, str):
        raise ProjectsFileError(f"{where}: must be text")
    value = " ".join(value.split())
    if not low <= len(value) <= high:
        raise ProjectsFileError(f"{where}: must be {low} to {high} characters")
    return value


def _range(value: Any, where: str, low: int) -> tuple[int, int]:
    """[min, max] or a single number."""
    if isinstance(value, bool):
        raise ProjectsFileError(f"{where}: must be a number or [min, max]")
    items = value if isinstance(value, list) else [value, value]
    if len(items) != 2 or not all(isinstance(n, int) and not isinstance(n, bool) for n in items):
        raise ProjectsFileError(f"{where}: must be a whole number or [min, max]")
    a, b = items
    if a < low or b < a:
        raise ProjectsFileError(f"{where}: min must be at least {low} and not above max")
    return a, b


def parse_projects(data: Any, work_kinds: set[str]) -> list[OwnerProject]:
    if not isinstance(data, dict):
        raise ProjectsFileError("the file must be a mapping with a 'projects' list")
    raw = data.get("projects")
    if not isinstance(raw, list) or not raw:
        raise ProjectsFileError("'projects' must be a non-empty list")
    if len(raw) > MAX_PROJECTS:
        raise ProjectsFileError(f"at most {MAX_PROJECTS} projects")
    out: list[OwnerProject] = []
    seen: set[str] = set()
    for n, item in enumerate(raw, 1):
        if not isinstance(item, dict):
            raise ProjectsFileError(f"project {n}: must be a mapping")
        pid = item.get("id")
        if not isinstance(pid, str) or not _ID.match(pid):
            raise ProjectsFileError(f"project {n}: id must be lowercase letters, digits, - or _ (up to 40)")
        if pid in seen:
            raise ProjectsFileError(f"project {pid}: id used twice")
        seen.add(pid)
        where = f"project {pid}"
        link = _text(item.get("link"), f"{where} link", 10, 300)
        parsed = urlparse(link)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise ProjectsFileError(f"{where} link: must start with https://")
        kinds = item.get("kinds")
        if not isinstance(kinds, list) or not kinds or not all(isinstance(k, str) for k in kinds):
            raise ProjectsFileError(f"{where} kinds: must be a list of work kinds")
        unknown = sorted(set(kinds) - work_kinds)
        if unknown:
            raise ProjectsFileError(f"{where} kinds: unknown kinds {unknown} (see config/leads.yaml work_kinds)")
        stack = item.get("stack")
        if not isinstance(stack, list) or not 1 <= len(stack) <= 12:
            raise ProjectsFileError(f"{where} stack: must be a list of 1 to 12 tools")
        stack_items = tuple(_text(s, f"{where} stack", 1, 40) for s in stack)
        price = _range(item.get("price_usd"), f"{where} price_usd", 0)
        days = _range(item.get("delivery_days"), f"{where} delivery_days", 1)
        out.append(OwnerProject(
            id=pid,
            title=_text(item.get("title"), f"{where} title", 3, 120),
            link=link,
            kinds=tuple(dict.fromkeys(kinds)),
            stack=stack_items,
            built=_text(item.get("built"), f"{where} built", 10, 400),
            price_min_usd=price[0], price_max_usd=price[1],
            delivery_min_days=days[0], delivery_max_days=days[1],
        ))
    return out


def load_file(path: Path, work_kinds: set[str]) -> tuple[bool, list[OwnerProject]]:
    """(approved, projects). Raises ProjectsFileError when the file is missing or wrong."""
    if not path.exists():
        raise ProjectsFileError(f"{path.name} not found")
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError:
        raise ProjectsFileError(f"{path.name} is not valid YAML") from None
    projects = parse_projects(data, work_kinds)
    return data.get("approved") is True, projects


def from_rows(rows: list[dict[str, Any]]) -> list[OwnerProject]:
    """Projects as the database returns them (owner_projects)."""
    out = []
    for r in rows:
        try:
            out.append(OwnerProject(
                id=str(r["id"]), title=str(r["title"]), link=str(r["link"]),
                kinds=tuple(r.get("kinds") or ()), stack=tuple(r.get("stack") or ()), built=str(r["built"]),
                price_min_usd=int(r["price_min_usd"]), price_max_usd=int(r["price_max_usd"]),
                delivery_min_days=int(r["delivery_min_days"]), delivery_max_days=int(r["delivery_max_days"]),
            ))
        except (KeyError, TypeError, ValueError):
            continue          # a row the loader would not have written
    return out


# ---- tools a text names ---------------------------------------------------------------------
# A draft or the gig kit may name a tool only if the post or the projects file names it: naming
# one is a claim of skill. Unambiguous names only ("Make", "Go", "Swift" and "Bubble" are
# ordinary words too, so they are left out; "Make.com" is in).

TOOL_ALIASES: dict[str, tuple[str, ...]] = {
    "React": ("react", "react.js", "reactjs"),
    "React Native": ("react native",),
    "Next.js": ("next.js", "nextjs"),
    "Vue": ("vue", "vue.js", "vuejs"),
    "Nuxt": ("nuxt", "nuxt.js"),
    "Angular": ("angular",),
    "Svelte": ("svelte", "sveltekit"),
    "Node.js": ("node.js", "nodejs"),
    "TypeScript": ("typescript",),
    "JavaScript": ("javascript",),
    "Python": ("python",),
    "Django": ("django",),
    "FastAPI": ("fastapi",),
    "Flask": ("flask",),
    "Laravel": ("laravel",),
    "PHP": ("php",),
    "Ruby on Rails": ("rails", "ruby on rails"),
    "Java": ("java",),
    "Kotlin": ("kotlin",),
    "Flutter": ("flutter",),
    ".NET": (".net", "asp.net", "dotnet"),
    "C#": ("c#",),
    "WordPress": ("wordpress",),
    "WooCommerce": ("woocommerce",),
    "Elementor": ("elementor",),
    "Shopify": ("shopify",),
    "Wix": ("wix",),
    "Webflow": ("webflow",),
    "Squarespace": ("squarespace",),
    "Framer": ("framer",),
    "n8n": ("n8n",),
    "Zapier": ("zapier",),
    "Make.com": ("make.com",),
    "Airtable": ("airtable",),
    "Supabase": ("supabase",),
    "Firebase": ("firebase",),
    "PostgreSQL": ("postgresql", "postgres"),
    "MySQL": ("mysql",),
    "MongoDB": ("mongodb", "mongo"),
    "Redis": ("redis",),
    "AWS": ("aws",),
    "Azure": ("azure",),
    "Google Cloud": ("google cloud", "gcp"),
    "Docker": ("docker",),
    "Kubernetes": ("kubernetes", "k8s"),
    "Stripe": ("stripe",),
    "PayPal": ("paypal",),
    "OpenAI": ("openai", "chatgpt", "gpt-4", "gpt-4o", "gpt-5"),
    "Claude": ("claude", "anthropic"),
    "Gemini": ("gemini",),
    "LangChain": ("langchain",),
    "Three.js": ("three.js", "threejs"),
    "Tailwind": ("tailwind", "tailwindcss"),
    "GraphQL": ("graphql",),
    "HubSpot": ("hubspot",),
    "Salesforce": ("salesforce",),
    "Odoo": ("odoo",),
    "Twilio": ("twilio",),
    "Vapi": ("vapi",),
    "ElevenLabs": ("elevenlabs", "eleven labs"),
    "Power BI": ("power bi", "powerbi"),
}

_TOOL_PATTERNS = tuple(
    (name, re.compile("|".join(r"(?<![A-Za-z0-9])" + re.escape(a) + r"(?![A-Za-z0-9#])" for a in aliases),
                      re.IGNORECASE))
    for name, aliases in TOOL_ALIASES.items()
)


def named_tools(text: str) -> set[str]:
    """The tools (canonical names) a text names."""
    return {name for name, pattern in _TOOL_PATTERNS if pattern.search(text or "")}


def without_tools(text: str) -> str:
    """The text with tool names blanked out, so "n8n" or "GPT-4" is not read as a number."""
    for _name, pattern in _TOOL_PATTERNS:
        text = pattern.sub(" ", text or "")
    return text or ""
