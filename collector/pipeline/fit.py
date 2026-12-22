"""How well a job fits the owner: the skills a post asks for against the owner's profile.

The AI step lists the technologies a post names ("skills"). This module compares them,
with plain arithmetic and no model, to a profile the owner keeps private: each skill with a
level from 1 (used it a little) to 3 (strong), and the years of experience. The result is a
score from 0 to 100 and the asked skills the profile lacks, so the job card can say why.

The profile is the settings row "profile", loaded from the owner's private file by
scripts/load_profile.py (format: config/profile.example.yaml). Nothing about the owner is
ever sent to an AI model: the model reads the post only. Without a profile, or when a post
names no skills, there is no score.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

PROFILE_KEY = "profile"
LEVELS = {1: 0.5, 2: 0.8, 3: 1.0}      # how much one asked skill counts at each level
MAX_SKILLS = 12
MAX_MISSING = 8
YEAR_GAP_COST = 0.15                   # each year the post asks beyond the owner's
YEAR_GAP_FLOOR = 0.55

# Other spellings of one skill. Keys and values are in the form skill_key gives.
_ALIASES = {
    "js": "javascript", "ecmascript": "javascript", "es6": "javascript", "ts": "typescript",
    "reactjs": "react", "nextjs": "next", "nodejs": "node", "expressjs": "express", "vuejs": "vue",
    "angularjs": "angular", "nestjs": "nest", "nuxtjs": "nuxt", "postgres": "postgresql", "psql": "postgresql",
    "mongo": "mongodb", "k8s": "kubernetes", "gcp": "googlecloud", "googlecloudplatform": "googlecloud",
    "amazonwebservices": "aws", "microsoftazure": "azure", "tailwindcss": "tailwind", "golang": "go",
    "csharp": "c#", "dotnet": ".net", "aspnet": ".net", "asp.net": ".net", "net": ".net", "cplusplus": "c++", "restapi": "rest",
    "restapis": "rest", "restfulapi": "rest", "restfulapis": "rest", "restful": "rest", "restfulservices": "rest", "restservices": "rest", "llms": "llm",
    "largelanguagemodels": "llm", "largelanguagemodel": "llm", "genai": "generativeai",
    "retrievalaugmentedgeneration": "rag", "ml": "machinelearning", "ai": "artificialintelligence",
    "cicd": "ci/cd", "ci": "ci/cd", "scikitlearn": "sklearn",
    "html5": "html", "css3": "css", "sqlserver": "mssql", "openaiapi": "openai",
    "amazonbedrock": "bedrock", "awsbedrock": "bedrock", "awslambda": "lambda", "amazons3": "s3", "awss3": "s3",
    "amazondynamodb": "dynamodb", "awsstepfunctions": "stepfunctions", "amazonsqs": "sqs", "awssqs": "sqs",
    "agents": "aiagents", "llmagents": "aiagents", "agenticai": "aiagents", "aiagent": "aiagents",
    "websocket": "websockets", "socketio": "socket.io", "threejs": "three", "api": "rest", "apis": "rest",
    "drizzleorm": "drizzle", "githubactions": "ci/cd", "promptengineering": "prompting", "prompts": "prompting",
}
_KEEP = "+#./"                          # "c++", "c#", ".net", "ci/cd" differ from "c", "net", "cicd"


def skill_key(name: Any) -> str:
    """One spelling for a skill: lower case, spaces and dashes gone, a trailing ".js"
    dropped ("Node.js", "NodeJS" and "node" are the same), known aliases folded."""
    if not isinstance(name, str):
        return ""
    name = re.sub(r"\(.*?\)", " ", name)             # "React (hooks)" is React
    key = "".join(ch for ch in name.strip().lower() if ch.isalnum() or ch in _KEEP)
    if key.endswith(".js") and len(key) > 3:
        key = key[:-3]
    if key != ".net":
        key = key.strip("./")
    return _ALIASES.get(key, key)


@dataclass
class Profile:
    skills: dict[str, float] = field(default_factory=dict)   # skill_key -> weight from LEVELS
    years: float | None = None

    @classmethod
    def from_setting(cls, value: Any) -> "Profile | None":
        """The profile from its settings row; None when there is none or it holds no skills."""
        if not isinstance(value, dict) or not isinstance(value.get("skills"), dict):
            return None
        skills: dict[str, float] = {}
        for name, level in value["skills"].items():
            key = skill_key(name)
            if not key or isinstance(level, bool) or not isinstance(level, (int, float)):
                continue
            weight = LEVELS.get(min(3, max(1, int(level))))
            skills[key] = max(skills.get(key, 0.0), weight)
        if not skills:
            return None
        years = value.get("years")
        years = float(years) if isinstance(years, (int, float)) and not isinstance(years, bool) and years >= 0 else None
        return cls(skills, years)


def clean_skills(names: Any) -> list[str]:
    """The model's skill list, checked: short strings, no repeats, at most MAX_SKILLS."""
    out: list[str] = []
    seen: set[str] = set()
    for name in names if isinstance(names, list) else []:
        if not isinstance(name, str):
            continue
        name = " ".join(name.split())
        key = skill_key(name)
        if not key or len(name) > 40 or key in seen:
            continue
        seen.add(key)
        out.append(name)
        if len(out) == MAX_SKILLS:
            break
    return out


def _named(name: str, lower: str, squeezed: str) -> bool:
    words = [re.escape(w) for w in name.lower().split()]
    before = r"(?<![a-z0-9])" if name[:1].isalnum() else ""          # ".NET" inside "ASP.NET"
    if words and re.search(before + r"\s+".join(words) + r"(?![a-z0-9+#])", lower):
        return True
    letters = "".join(ch for ch in name.lower() if ch.isalnum())
    return len(letters) > 3 and letters in squeezed      # "NodeJS" for a post that writes "Node.js"


def skills_in_text(names: list[str], text: str) -> list[str]:
    """Only the skills the post really names. A model sometimes adds what such a role
    "usually" needs; a skill that is not in the post is dropped."""
    lower = (text or "").lower()
    squeezed = "".join(ch for ch in lower if ch.isalnum())
    return [name for name in names if _named(name, lower, squeezed)]


_NUMBER = re.compile(r"\d[\d,.]*")
_INSIDE_NUMBER = re.compile(r"(?<=\d)[,.](?=\d)")
SALARY_MAX_CHARS = 80


def salary_in_text(value: Any, text: str) -> str | None:
    """The pay as the post states it, or None. Every number in it must be in the post,
    so a model can never make a figure up."""
    if not isinstance(value, str):
        return None
    salary = " ".join(value.split())
    numbers = _NUMBER.findall(salary)
    if not numbers or len(salary) > SALARY_MAX_CHARS:
        return None
    plain = _INSIDE_NUMBER.sub("", text or "")
    for number in numbers:
        digits = re.sub(r"[,.]", "", number)
        if not re.search(rf"(?<!\d){digits}(?!\d)", plain):
            return None
    return salary


class ProfileFileError(ValueError):
    pass


LEVEL_NAMES = {"strong": 3, "good": 2, "some": 1}


def profile_setting(data: Any) -> dict[str, Any]:
    """The settings value for the owner's profile file (config/profile.example.yaml):
    {"years": n or None, "skills": {name: level}}. A skill listed twice keeps its best level."""
    if not isinstance(data, dict):
        raise ProfileFileError("the file must hold 'years' and 'skills'")
    years = data.get("years")
    if years is not None and (isinstance(years, bool) or not isinstance(years, (int, float)) or not 0 <= years <= 60):
        raise ProfileFileError("'years' must be a number from 0 to 60, or left out")
    groups = data.get("skills")
    if not isinstance(groups, dict) or set(groups) - set(LEVEL_NAMES):
        raise ProfileFileError("'skills' must hold the lists " + ", ".join(LEVEL_NAMES))
    skills: dict[str, int] = {}
    keys: dict[str, str] = {}
    for group, level in LEVEL_NAMES.items():
        names = groups.get(group) or []
        if not isinstance(names, list):
            raise ProfileFileError(f"'skills.{group}' must be a list")
        for name in names:
            key = skill_key(name)
            if not key or len(str(name)) > 40:
                raise ProfileFileError(f"'skills.{group}' has an entry that is not a short skill name")
            if key in keys:                       # strong is read first, so the best level stays
                continue
            keys[key] = name = " ".join(name.split())
            skills[name] = level
    if not skills:
        raise ProfileFileError("the file lists no skills")
    return {"years": years, "skills": skills}


def fit(profile: Profile | None, skills: list[str], min_years: int | None) -> tuple[int | None, list[str]]:
    """(score 0 to 100, asked skills the profile lacks). (None, []) when there is no
    profile or the post names no skills: no evidence, no score."""
    if profile is None or not skills:
        return None, []
    have = 0.0
    missing: list[str] = []
    for name in skills:
        weight = profile.skills.get(skill_key(name))
        if weight is None:
            missing.append(name)
        else:
            have += weight
    score = have / len(skills)
    if min_years is not None and profile.years is not None and min_years > profile.years:
        score *= max(YEAR_GAP_FLOOR, 1 - YEAR_GAP_COST * (min_years - profile.years))
    return round(100 * score), missing[:MAX_MISSING]
