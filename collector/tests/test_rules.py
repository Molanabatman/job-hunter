"""The rules before the AI model (SPEC.md section 4, rules 3 to 7): title,
seniority, place (with tiers and tags), language and blocklist.

All data is made up: fictional companies, example.* addresses, no network.
The keyword lists are the real ones from config/rules.yaml (Rules.load), so a
few tests walk the whole list to make sure every entry really works.

The 17 bugs these tests first found (as strict xfails) are fixed; the tests
now guard against them coming back.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import httpx
import pytest
import yaml

from collector.pipeline.normalise import provisional_title
from collector.pipeline.rules import CONFIG, Place, Rules
from collector.pipeline.run import Pipeline, run_collector
from collector.pipeline.store import MemoryStore
from collector.sources.base import RawJob, Source

NOW = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)
CFG = yaml.safe_load(CONFIG.read_text(encoding="utf-8"))

# English filler with plenty of stop words and none of the remote / Pakistan
# words, so it never changes the place, only lets the language check pass.
ENGLISH = (
    "We are looking for a developer to join our team. You will build and maintain the "
    "services that power our product, work with the rest of the team, and help us ship "
    "new features every week. We value clear writing and careful testing."
)
GERMAN = (
    "Wir suchen einen Backend-Entwickler für unser Team. Sie werden die Schnittstellen "
    "entwickeln und warten, die unser Produkt antreiben, und mit den Designern und den "
    "anderen Entwicklern zusammenarbeiten. Die Stelle ist vollständig besetzt und Sie "
    "werden Teil eines kleinen und freundlichen Teams, das auf Qualität achtet."
)
FRENCH = (
    "Nous recherchons un développeur backend pour rejoindre notre équipe. Vous allez "
    "développer et maintenir les API qui font fonctionner notre produit, travailler avec "
    "les designers et les autres ingénieurs, et nous aider à livrer des fonctionnalités "
    "chaque semaine. Le poste est ouvert et vous ferez partie d'une petite équipe."
)
SPANISH = (
    "Buscamos un desarrollador backend para unirse a nuestro equipo. Vas a construir y "
    "mantener las API que hacen funcionar nuestro producto, trabajar con los diseñadores "
    "y el resto de los ingenieros, y ayudarnos a lanzar nuevas funciones cada semana. El "
    "puesto es totalmente abierto y formarás parte de un equipo pequeño y amable."
)
PORTUGUESE = (
    "Estamos à procura de um desenvolvedor backend para se juntar à nossa equipe. Você "
    "vai construir e manter as APIs que fazem o nosso produto funcionar, trabalhar com os "
    "designers e com os outros engenheiros, e nos ajudar a lançar novas funcionalidades "
    "toda semana. A vaga é totalmente aberta e você fará parte de uma equipe pequena."
)
DUTCH = (
    "Wij zoeken een backend ontwikkelaar voor ons team. Je gaat de API's bouwen en "
    "onderhouden die ons product laten werken, samenwerken met de ontwerpers en de andere "
    "ontwikkelaars, en ons helpen om elke week nieuwe functies te leveren. De functie is "
    "volledig open en je wordt onderdeel van een klein en vriendelijk team."
)
ITALIAN = (
    "Cerchiamo uno sviluppatore backend per entrare nel nostro team. Costruirai e "
    "manterrai le API che fanno funzionare il nostro prodotto, lavorerai con i designer e "
    "con gli altri ingegneri, e ci aiuterai a rilasciare nuove funzionalità ogni "
    "settimana. Il ruolo è completamente aperto e farai parte di un piccolo team."
)


@pytest.fixture(scope="module")
def rules() -> Rules:
    return Rules.load()


def job(title: str | None = "Backend Engineer", *, company: str | None = "Fictional Co",
        location: str | None = None, is_remote: bool | None = None,
        description: str = ENGLISH, free_text: bool = False, **kw) -> RawJob:
    """A titled post by default. With free_text=True there is no title."""
    return RawJob(
        source="test", source_id=kw.pop("source_id", "1"),
        url=kw.pop("url", "https://example.com/jobs/1"),
        title=None if free_text else title, company=company, location=location,
        description=description, posted_at=NOW, is_remote=is_remote, free_text=free_text, **kw,
    )


def post(body: str, **kw) -> RawJob:
    """A free-text post (Hacker News, X, Reddit): no title, no company."""
    kw.setdefault("company", None)
    return job(free_text=True, description=body, **kw)


def pre(rules: Rules, j: RawJob):
    return rules.prefilter(j, j.title or provisional_title(j))


def full(rules: Rules, j: RawJob):
    return rules.postfilter(j, j.title or provisional_title(j))


PLACE_KEYS = ("is_remote", "remote_scope", "region_note", "country", "tier", "tags")


def place_fields(decision) -> dict:
    """Only the place fields of a decision's updates (other stages may add more keys)."""
    return {key: decision.updates[key] for key in PLACE_KEYS}


# ====================================================================== config

def test_config_has_every_list_the_rules_need():
    for key in ("title_strong", "title_weak", "title_exclude", "hiring_phrases", "seniority_drop",
                "senior_words", "remote_words", "not_remote_phrases", "pakistan_words",
                "worldwide_words", "web_roles"):
        assert CFG[key], key
    assert CFG["max_years"] == 3


# ======================================================================= title

# Titles with a strong keyword and no broad word (engineer, developer, ...), so
# only the strong list can let them pass.
STRONG_ONLY = [
    "Python Specialist", "Django Specialist", "FastAPI Specialist", "Flask Specialist",
    "Kotlin Specialist", "Java Specialist", "JavaScript Specialist", "TypeScript Specialist",
    "PHP Specialist", "Laravel Specialist", "Node.js Expert", "NodeJS Expert", "Next.js Expert",
    "NextJS Expert", "React Specialist", "React Native Specialist", "Frontend Specialist",
    "Front-End Specialist", "Backend Specialist", "Back End Specialist", "Full Stack Wizard",
    "Fullstack Wizard", "MERN Stack Specialist", "MEAN Stack Specialist", "AI Specialist",
    "A.I. Specialist", "ML Specialist", "LLM Specialist", "GenAI Specialist",
    "Generative AI Specialist", "Machine Learning Researcher", "Deep Learning Researcher",
    "NLP Researcher", "Computer Vision Researcher", "RAG Specialist", "Chatbot Specialist",
    "Automation Specialist", "RPA Consultant", "n8n Consultant", "Zapier Consultant",
    "Make.com Consultant", "SEO Specialist", "AEO Specialist", "Shopify Expert",
    "WordPress Expert", "Search Engine Optimization Executive", "Answer Engine Optimization Specialist",
    "SWE", "SDE",
]


@pytest.mark.parametrize("title", STRONG_ONLY)
def test_a_strong_keyword_alone_passes(rules, title):
    assert rules.title_ok(job(title), title)


@pytest.mark.parametrize("phrase", CFG["title_strong"])
def test_every_strong_keyword_in_the_config_passes(rules, phrase):
    title = f"Wanted: {phrase} wizard"
    assert rules.title_ok(job(title), title)


@pytest.mark.parametrize("phrase", CFG["title_strong"])
def test_no_strong_keyword_matches_inside_another_word(rules, phrase):
    title = f"pre{phrase}post"
    assert not rules.title_ok(job(title), title)


@pytest.mark.parametrize("title", [
    "FULL-STACK", "Full   Stack", "Full_Stack", "full stack", "FULLSTACK", "Front-End", "Back-End",
    "NEXT.JS", "next.js", "Node.js", "NODE.JS", "(Node.js)", "[Python]", "Python/Django", "React.js",
    "C++ / Python", "AI-powered Search", "AI/ML", "Ai", "Python, Go", "Software Engineer (Remote)",
    "Software Engineer - Lahore", "Front end", "REACT NATIVE", "react-native",
])
def test_title_matching_ignores_case_and_punctuation(rules, title):
    assert rules.title_ok(job(title), title)


@pytest.mark.parametrize("title", [
    "Raider Operations Associate",   # "ai" inside "Raider"
    "Mailchimp Specialist",          # "ai" inside "Mailchimp"
    "Retail Associate",
    "Paid Media Buyer",
    "Chairman",
    "Storage Clerk",                 # "rag" inside "Storage"
    "Seoul Office Associate",        # "seo" inside "Seoul"
    "Reactor Operator",              # "react" inside "Reactor"
    "HTML",                          # "html" alone is not a role, and "ml" is not inside it
    "HTML Specialist",
    "CSS and HTML Trainer",
])
def test_words_inside_other_words_do_not_count(rules, title):
    assert not rules.title_ok(job(title), title)


@pytest.mark.parametrize("title", [
    "Engineer", "Developer", "Programmer", "Coder", "Intern", "Internship", "DevOps Engineer",
    "Data Engineer", "QA Engineer", "Solutions Engineer", "Cloud Developer", "Game Developer",
    "Mobile Developer", "Platform Engineer (Remote)", "Junior Developer", "Developer Advocate",
    "HTML Developer", "Software Engineering Intern", "Salesforce Developer",  # "Salesforce" is not "sales"
])
def test_a_broad_word_passes_when_no_excluded_word_is_present(rules, title):
    assert rules.title_ok(job(title), title)


@pytest.mark.parametrize("title", [
    "Sales Engineer", "Mechanical Engineer", "Civil Engineer", "Electrical Engineer", "Hardware Engineer",
    "Firmware Engineer", "Embedded Engineer", "Network Engineer", "Support Engineer",
    "Customer Support Engineer", "Technical Support Engineer", "Field Engineer", "Manufacturing Engineer",
    "Process Engineer", "Maintenance Engineer", "HVAC Engineer", "Chemical Engineer", "Structural Engineer",
    "Customer Success Engineer", "Help Desk Engineer", "Recruiter Intern", "Graphic Designer Intern",
    "Talent Acquisition Intern", "Sales Intern", "Accountant Intern", "Technical Writer Intern",
    "Account Executive Developer",
])
def test_a_broad_word_fails_when_an_excluded_word_is_present(rules, title):
    assert not rules.title_ok(job(title), title)


@pytest.mark.parametrize("phrase", CFG["title_exclude"])
def test_every_excluded_word_in_the_config_blocks_a_broad_title(rules, phrase):
    title = f"{phrase} Engineer"
    assert not rules.title_ok(job(title), title)


@pytest.mark.parametrize("title", [
    "Embedded Software Engineer",         # strong "software engineer" beats "embedded"
    "Software Developer, Sales Platform",
    "Python Tutor",
    "Support Engineer (Python)",
    "Customer Support - Django",
    "Shopify Designer",
])
def test_a_strong_keyword_wins_over_an_excluded_word(rules, title):
    assert rules.title_ok(job(title), title)


@pytest.mark.parametrize("title", [
    "Data Analyst", "Sales Representative", "Account Executive", "Customer Success Associate",
    "Graphic Designer", "Technical Recruiter", "Product Manager", "Teacher", "Accountant",
    "Content Writer", "Nurse", "Driver", "Office Assistant", "Marketing Specialist", "",
])
def test_a_title_with_no_role_keyword_fails(rules, title):
    assert not rules.title_ok(job(title), title)


# Free-text posts: the body needs a role keyword AND a hiring phrase.

@pytest.mark.parametrize("body", [
    "Acme | Backend Engineer | Remote | Full-time\nWe build things.",
    "We are hiring a Python developer. Remote.",
    "We're hiring: React developer",
    "Looking for a WordPress expert",
    "Seeking an AI person to join our team",
    "Open roles: frontend and backend. Apply at jobs@example.com",
    "JOIN US: LLM TEAM",
    "Send your CV for the Shopify position",
    "We are hiring an engineer to join our team.",          # broad word only
    "Fictional Co is hiring. Looking for a Node.js dev.",
])
def test_free_text_with_a_role_and_a_hiring_phrase_passes(rules, body):
    assert rules.title_ok(post(body), "")


@pytest.mark.parametrize("body", [
    "We are hiring a barista. Remote.",                     # hiring phrase, no role
    "Hiring a nurse for our clinic.",
    "I love Python and I am a developer. Remote.",          # role, no hiring phrase
    "Great Python tutorial. Read the docs.",
    "We are hiring a retail clerk",                         # "ai" inside "retail" is no role
    "Python is a nice language, applying it is easy.",      # "applying" is not "apply"
    "Python tips: contractual terms vary.",                 # "contractual" is not "contract"
    "",
])
def test_free_text_without_both_parts_fails(rules, body):
    assert not rules.title_ok(post(body), "")


def test_free_text_looks_at_the_body_not_the_title_argument(rules):
    j = post("Hello world, nothing to see here.")
    assert not rules.title_ok(j, "Python Developer, we are hiring")


@pytest.mark.parametrize("phrase", CFG["hiring_phrases"])
def test_every_hiring_phrase_in_the_config_works(rules, phrase):
    assert rules.title_ok(post(f"{phrase}: Python developer. Remote."), "")


def test_titled_posts_do_not_need_a_hiring_phrase(rules):
    assert rules.title_ok(job("Python Developer", description=""), "Python Developer")


def test_the_title_argument_is_what_is_checked_for_titled_posts(rules):
    j = job("Sales Representative")
    assert rules.title_ok(j, "Python Developer")
    assert not rules.title_ok(j, "Sales Representative")


def test_prefilter_rejects_on_title_first(rules):
    d = pre(rules, job("Sales Representative", location="Berlin"))
    assert (d.keep, d.reason, d.updates) == (False, "title", {})


@pytest.mark.parametrize("title", ["Web Developers Wanted", "Software Engineers", "Interns"])
def test_plural_role_words_pass(rules, title):
    assert rules.title_ok(job(title), title)


# =================================================================== seniority

SENIORITY_DROPPED = [
    "Staff Backend Engineer", "Principal Python Developer", "Lead Frontend Developer",
    "Tech Lead - Python", "Team Lead, React", "Head of Backend", "Frontend Head",
    "Director, AI Platform", "VP of Backend", "VP Python Engineering", "Vice President, AI",
    "Backend Engineering Manager", "Backend Architect", "Cloud Solutions Architect (Python)",
    "Chief AI Officer", "CTO (Node.js)", "Distinguished Engineer, AI", "Python Developer - Lead",
    "staff python developer", "LEAD PYTHON DEVELOPER",
]


@pytest.mark.parametrize("title", SENIORITY_DROPPED)
def test_prefilter_drops_staff_lead_head_and_similar_titles(rules, title):
    d = pre(rules, job(title, is_remote=True))
    assert (d.keep, d.reason) == (False, "seniority")


@pytest.mark.parametrize("phrase", CFG["seniority_drop"])
def test_every_seniority_drop_word_in_the_config_works(rules, phrase):
    d = pre(rules, job(f"{phrase} Backend Engineer", is_remote=True))
    assert (d.keep, d.reason) == (False, "seniority")


@pytest.mark.parametrize("title", [
    "Headless CMS Developer", "Staffing Platform Engineer", "Leaderboard Developer",
    "Backend Engineer, Leadership Tools", "Senior Python Developer", "Junior Python Developer",
])
def test_lookalike_words_are_not_dropped_by_the_seniority_rule(rules, title):
    assert pre(rules, job(title, is_remote=True)).keep


def test_a_senior_title_is_not_dropped_before_the_text_is_read(rules):
    assert pre(rules, job("Senior Python Developer", is_remote=True)).keep


@pytest.mark.parametrize("description, keep", [
    ("2 years of experience", True),
    ("3 years of experience", True),
    ("1 year of experience", True),
    ("0-2 years of experience", True),
    ("3-5 years of experience", True),            # counts as 3
    ("3 to 5 years of experience", True),         # counts as 3
    ("3–5 years of experience", True),       # en dash
    ("3—5 years of experience", True),       # em dash
    ("3+ years of experience", True),
    ("3 plus years of experience", True),
    ("2 years' experience in Python", True),
    ("4 years of experience", False),
    ("4-6 years of experience", False),
    ("5+ years of experience", False),
    ("5 to 7 years of professional experience", False),
    ("10+ years of experience", False),
    ("", False),                                  # no years stated
    ("Build great things with a friendly team.", False),
    ("3 months of experience", False),            # months are not years
    ("We were founded 10 years ago. Expect 2 years of experience.", True),
    ("We were founded 10 years ago. Come and build things.", False),   # no years asked: dropped
    ("2 years of experience and 5 years of cloud experience", False),  # the largest figure counts
])
@pytest.mark.parametrize("senior", ["Senior Python Developer", "Sr. Python Developer", "Sr Python Developer",
                                    "Snr Python Developer", "SENIOR PYTHON DEVELOPER"])
def test_a_senior_title_is_kept_only_when_the_text_asks_for_3_years_or_less(rules, senior, description, keep):
    j = job(senior, is_remote=True, description=description)
    d = rules.postfilter(j, senior)
    assert d.keep is keep
    if not keep:
        assert d.reason == "seniority"


@pytest.mark.parametrize("word", CFG["senior_words"])
def test_every_senior_word_in_the_config_works(rules, word):
    title = f"{word} Backend Engineer"
    assert rules.postfilter(job(title, is_remote=True, description="2 years of experience"), title).keep
    d = rules.postfilter(job(title, is_remote=True, description="8 years of experience"), title)
    assert (d.keep, d.reason) == (False, "seniority")


@pytest.mark.parametrize("title", ["Python Developer", "Junior Python Developer", "Software Engineer II"])
def test_a_title_without_senior_ignores_the_years_asked(rules, title):
    """Years are only a rule for Senior titles; the AI model judges the rest."""
    j = job(title, is_remote=True, description="10+ years of experience. " + ENGLISH)
    assert rules.postfilter(j, title).keep


def test_free_text_posts_skip_the_seniority_rules(rules):
    body = "Fictional Co is hiring a Staff Python engineer, Senior level, 10+ years of experience. Remote."
    j = post(body)
    assert pre(rules, j).keep
    assert full(rules, j).keep


def test_max_years_defaults_to_3_and_can_be_changed_in_the_config():
    cfg = {k: v for k, v in CFG.items() if k != "max_years"}
    assert Rules(cfg).max_years == 3
    strict = Rules({**CFG, "max_years": 1})
    lenient = Rules({**CFG, "max_years": 5})
    j = job("Senior Python Developer", is_remote=True, description="4 years of experience")
    assert not strict.postfilter(j, "Senior Python Developer").keep
    assert lenient.postfilter(j, "Senior Python Developer").keep


# ------------------------------------------------------------------ years_asked

@pytest.mark.parametrize("text, years", [
    ("3+ years of experience", 3),
    ("2 years experience", 2),
    ("1 year of experience", 1),
    ("5+ years of experience", 5),
    ("3-5 years of experience", 3),
    ("3 to 5 years of experience", 3),
    ("2 - 4 years of professional experience", 2),
    ("3–5 years of experience", 3),
    ("3 plus years of experience", 3),
    ("3+ yrs exp", 3),
    ("2 years' experience", 2),
    ("3 years of Python experience", 3),
    ("4 years in the industry", 4),
    ("at least 4 years of hands-on work", 4),
    ("Minimum 3 years of professional work", 3),
    ("0-2 years of experience", 0),
    ("2 years of experience and 5 years of cloud experience", 5),
    ("", None),
    (None, None),
    ("Build great things.", None),
    ("3 months of experience", None),
    ("We were founded 10 years ago. We need a Python expert.", None),
    ("We were founded 10 years ago.\nLooking for experience in Python.", None),
    ("20+ years of experience", None),            # above 15: treated as noise
])
def test_years_asked(rules, text, years):
    assert rules.years_asked(text) == years


@pytest.mark.parametrize("text, years", [
    ("Experience: 2-3 years", 2),
    ("Experience required: 3 years", 3),
])
def test_years_after_an_experience_label(rules, text, years):
    assert rules.years_asked(text) == years


def test_senior_post_with_an_experience_label_is_kept(rules):
    j = job("Senior Python Developer", is_remote=True, description="Experience: 3 years\nSkills: Python")
    assert rules.postfilter(j, "Senior Python Developer").keep


def test_company_age_in_the_same_sentence_as_a_word_starting_with_exp_is_ignored(rules):
    text = "We were founded 10 years ago and are expanding fast."
    assert rules.years_asked(text) is None


def test_senior_post_with_company_age_in_the_same_sentence_is_kept(rules):
    desc = "3 years of experience required. Founded 10 years ago, we are expanding fast."
    j = job("Senior Python Developer", is_remote=True, description=desc)
    assert rules.postfilter(j, "Senior Python Developer").keep


# ======================================================================== place

REMOTE_LOCATIONS = [
    # location, is_remote flag, scope, tier, tags, region_note
    ("Remote", None, "unclear", 1, ["remote"], None),
    ("remote", None, "unclear", 1, ["remote"], None),
    ("REMOTE", None, "unclear", 1, ["remote"], None),
    ("Fully Remote", None, "unclear", 1, ["remote"], None),
    ("Remote-first", None, "unclear", 1, ["remote"], None),
    ("Work from home", None, "unclear", 1, ["remote"], None),
    ("WFH", None, "unclear", 1, ["remote"], None),
    (None, True, "unclear", 1, ["remote"], None),                    # the flag alone
    ("", True, "unclear", 1, ["remote"], None),
    ("Anywhere", None, "worldwide", 1, ["remote"], None),
    ("Worldwide", True, "worldwide", 1, ["remote"], None),
    ("Remote - Worldwide", None, "worldwide", 1, ["remote"], None),
    ("Remote (Global)", None, "worldwide", 1, ["remote"], None),
    ("Remote, any country", None, "worldwide", 1, ["remote"], None),
    ("Anywhere in the world", None, "worldwide", 1, ["remote"], None),
    ("Remote - US", None, "region", 2, ["remote", "region"], "Remote - US"),
    ("Remote, USA", None, "region", 2, ["remote", "region"], "Remote, USA"),
    ("USA Only", True, "region", 2, ["remote", "region"], "USA Only"),
    ("Europe", True, "region", 2, ["remote", "region"], "Europe"),
    ("Remote (EMEA)", None, "region", 2, ["remote", "region"], "Remote (EMEA)"),
    ("Remote - Germany", None, "region", 2, ["remote", "region"], "Remote - Germany"),
    ("Remote, Canada", None, "region", 2, ["remote", "region"], "Remote, Canada"),
    ("Remote - Southeast Asia", None, "region", 2, ["remote", "region"], "Remote - Southeast Asia"),
    ("Remote (UTC-8 to UTC+2)", None, "region", 2, ["remote", "region"], "Remote (UTC-8 to UTC+2)"),
    # A region or time-zone range that takes Pakistan in ranks with the worldwide jobs.
    ("Remote - Asia", None, "region", 1, ["remote", "pk_open"], "Remote - Asia"),
    ("Remote - APAC", None, "region", 1, ["remote", "pk_open"], "Remote - APAC"),
    ("Remote, EMEA and Asia Pacific", None, "region", 1, ["remote", "pk_open"], "Remote, EMEA and Asia Pacific"),
    ("Remote (UTC+1 to UTC+6)", None, "region", 1, ["remote", "pk_open"], "Remote (UTC+1 to UTC+6)"),
    ("Remote, within 4 hours of CET", None, "region", 1, ["remote", "pk_open"], "Remote, within 4 hours of CET"),
]


@pytest.mark.parametrize("location, flag, scope, tier, tags, note", REMOTE_LOCATIONS)
def test_remote_jobs_get_scope_tier_and_tags(rules, location, flag, scope, tier, tags, note):
    d = pre(rules, job(location=location, is_remote=flag))
    assert d.keep and d.reason == ""
    assert d.updates == {
        "is_remote": True, "remote_scope": scope, "region_note": note,
        "country": None, "tier": tier, "tags": tags,
    }


@pytest.mark.parametrize("word", CFG["remote_words"])
def test_every_remote_word_in_the_config_means_remote(rules, word):
    d = pre(rules, job(location=word))
    assert d.keep and d.updates["is_remote"] is True and d.updates["tier"] in (1, 2)


@pytest.mark.parametrize("word", CFG["worldwide_words"])
def test_every_worldwide_word_in_the_config_gives_worldwide_scope(rules, word):
    d = pre(rules, job(location=f"Remote {word}"))
    assert d.updates["remote_scope"] == "worldwide" and d.updates["tier"] == 1


def test_the_source_remote_flag_alone_is_enough(rules):
    d = pre(rules, job(location="Germany", is_remote=True))
    assert d.keep and d.updates["is_remote"] is True and d.updates["tier"] == 2


def test_the_location_text_can_say_remote_when_the_flag_says_no(rules):
    d = pre(rules, job(location="Remote", is_remote=False))
    assert d.keep and d.updates["is_remote"] is True


@pytest.mark.parametrize("location", [
    "Berlin (not remote)", "Onsite only - Berlin", "On-site only, London", "Non-remote, Dubai",
    "No remote - Toronto", "Remote not available, Paris", "Not a remote position, Madrid",
    "In office only, Oslo", "Office based - Rome", "NOT REMOTE", "Remote (not remote)",
    "Hybrid, Berlin", "On-site, Berlin",
])
def test_not_remote_phrases_do_not_count_as_remote(rules, location):
    d = pre(rules, job(location=location))
    assert (d.keep, d.reason, d.updates) == (False, "place", {})


@pytest.mark.parametrize("phrase", CFG["not_remote_phrases"])
def test_every_not_remote_phrase_in_the_config_blocks_remote(rules, phrase):
    d = pre(rules, job(location=f"Berlin, Germany - {phrase}"))
    assert (d.keep, d.reason) == (False, "place")


@pytest.mark.parametrize("location", [
    "New York, NY", "Berlin, Germany", "Hyderabad, India", "Bangalore", "Dubai, UAE", "London",
    "San Francisco, CA, USA", "Toronto, Canada", "Cairo, Egypt", "Dhaka, Bangladesh",
])
def test_on_site_jobs_outside_pakistan_are_dropped(rules, location):
    d = pre(rules, job(location=location))
    assert (d.keep, d.reason, d.updates) == (False, "place", {})


def test_a_source_that_says_not_remote_with_a_foreign_city_is_dropped(rules):
    d = pre(rules, job(location="New York", is_remote=False))
    assert (d.keep, d.reason) == (False, "place")


PAKISTAN_UPDATES = {"is_remote": False, "remote_scope": None, "region_note": None,
                    "country": "PK", "tier": 3, "tags": ["pakistan"]}


@pytest.mark.parametrize("location", [
    "Lahore", "Karachi, Pakistan", "Islamabad, PK", "Rawalpindi", "Pakistan", "Lahore, Punjab, Pakistan",
    "LAHORE", "karachi", "Peshawar", "Quetta", "Faisalabad", "Multan", "Sialkot",
    "Hybrid - Lahore", "Lahore (onsite only)", "Karachi, Sindh (office based)",
])
def test_on_site_jobs_anywhere_in_pakistan_are_kept_as_tier_3(rules, location):
    d = pre(rules, job(location=location))
    assert d.keep and d.updates == PAKISTAN_UPDATES


@pytest.mark.parametrize("word", CFG["pakistan_words"])
def test_every_pakistan_word_in_the_config_is_kept(rules, word):
    d = pre(rules, job(location=word))
    assert d.keep and d.updates == PAKISTAN_UPDATES


def test_hyderabad_sindh_with_a_comma_is_pakistan(rules):
    d = pre(rules, job(location="Hyderabad, Sindh"))
    assert d.keep and d.updates["country"] == "PK"


@pytest.mark.parametrize("title", [
    "SEO Specialist", "AEO Specialist", "Shopify Developer", "WordPress Developer",
    "Search Engine Optimization Executive", "Answer Engine Optimization Specialist",
])
def test_web_roles_on_site_in_pakistan_are_tier_4(rules, title):
    d = pre(rules, job(title, location="Lahore, Pakistan"))
    assert d.keep and d.updates["tier"] == 4
    assert d.updates["country"] == "PK" and d.updates["tags"] == ["pakistan"]


@pytest.mark.parametrize("role", CFG["web_roles"])
def test_every_web_role_in_the_config_gives_tier_4_on_site_and_tier_1_remote(rules, role):
    title = f"{role} Specialist"
    assert pre(rules, job(title, location="Karachi")).updates["tier"] == 4
    assert pre(rules, job(title, location="Remote")).updates["tier"] == 1


def test_other_roles_on_site_in_pakistan_stay_tier_3(rules):
    assert pre(rules, job("Python Developer", location="Lahore")).updates["tier"] == 3


def test_a_web_role_that_is_remote_is_not_tier_4(rules):
    d = pre(rules, job("WordPress Developer", location="Remote - US"))
    assert d.updates["tier"] == 2


@pytest.mark.parametrize("location", [
    "Remote - Pakistan", "Remote, Pakistan", "Pakistan (Remote)", "Remote - Lahore", "Remote (Karachi)",
])
def test_a_remote_job_whose_region_includes_pakistan_is_tier_1(rules, location):
    d = pre(rules, job(location=location))
    assert d.keep
    assert d.updates["tier"] == 1
    assert d.updates["is_remote"] is True
    assert d.updates["country"] is None          # country is only for on-site Pakistan
    assert d.updates["tags"] == ["remote", "pakistan"]   # and no "region" warning
    assert d.updates["remote_scope"] == "region"
    assert d.updates["region_note"] == location


def test_a_remote_title_with_a_pakistan_city_is_remote_tier_1(rules):
    d = pre(rules, job("Backend Engineer (Remote)", location="Lahore"))
    assert d.updates["tier"] == 1 and d.updates["tags"] == ["remote", "pakistan"]


def test_place_returns_a_place_object(rules):
    place = rules.place(job(location="Remote - US"), use_description=False)
    assert isinstance(place, Place)
    assert (place.remote, place.pakistan, place.scope, place.region_note) == (True, False, "region", "Remote - US")
    place = rules.place(job(location="Lahore"), use_description=False)
    assert (place.remote, place.pakistan, place.scope, place.region_note) == (False, True, None, None)


def test_distributed_systems_in_the_title_does_not_make_an_on_site_job_remote(rules):
    d = pre(rules, job("Distributed Systems Engineer", location="New York, NY, USA"))
    assert (d.keep, d.reason) == (False, "place")


@pytest.mark.parametrize("location", ["Worldwide", "Global"])
def test_a_worldwide_location_without_a_remote_flag_is_remote(rules, location):
    d = pre(rules, job(location=location))
    assert d.keep and d.updates["remote_scope"] == "worldwide"


def test_remote_anywhere_in_pakistan_is_region_scope(rules):
    d = pre(rules, job(location="Remote, anywhere in Pakistan"))
    assert d.updates["remote_scope"] == "region"


# ---- no location: the prefilter cannot tell, the postfilter reads the text

@pytest.mark.parametrize("title", ["Backend Engineer", "Python Developer", "SEO Specialist"])
def test_prefilter_passes_a_titled_post_with_no_location_and_no_flag(rules, title):
    j = job(title)
    d = pre(rules, j)
    assert (d.keep, d.reason, d.updates) == (True, "", {})
    assert rules.place(j, use_description=False) is None


def test_place_can_be_told_from_the_description_when_asked(rules):
    place = rules.place(job(description="This is a remote role. " + ENGLISH), use_description=True)
    assert place is not None and place.remote


@pytest.mark.parametrize("snippet, tier, remote, tags", [
    ("This is a remote role.", 1, True, ["remote"]),
    ("Work from home, flexible hours.", 1, True, ["remote"]),
    ("Fully remote, worldwide.", 1, True, ["remote"]),
    ("Our office is in Lahore.", 3, False, ["pakistan"]),
    ("Based in Karachi, hybrid.", 3, False, ["pakistan"]),
    ("Remote, or come to our Islamabad office.", 1, True, ["remote", "pakistan"]),
])
def test_postfilter_decides_place_from_the_description(rules, snippet, tier, remote, tags):
    d = rules.postfilter(job(description=f"{snippet} {ENGLISH}"), "Backend Engineer")
    assert d.keep
    assert d.updates["tier"] == tier and d.updates["is_remote"] is remote and d.updates["tags"] == tags


@pytest.mark.parametrize("snippet", [
    "Onsite only in Berlin.",
    "Hybrid, Berlin office.",
    "Remote-first company. Not remote for this role, Berlin office.",
    "Our office is in Toronto.",
    "",
])
def test_postfilter_drops_a_job_whose_description_is_not_remote_or_pakistan(rules, snippet):
    d = rules.postfilter(job(description=f"{snippet} {ENGLISH}"), "Backend Engineer")
    assert (d.keep, d.reason) == (False, "place")


def test_only_the_first_4000_characters_of_the_description_are_read_for_place(rules):
    inside = job(description=ENGLISH + " " * 3000 + " This job is remote.")
    outside = job(description=ENGLISH + " " * 4100 + " This job is remote.")
    assert rules.postfilter(inside, "Backend Engineer").keep
    assert rules.postfilter(outside, "Backend Engineer").reason == "place"


def test_the_title_is_searched_for_place_when_there_is_no_location(rules):
    d = rules.postfilter(job("Backend Engineer (Remote)"), "Backend Engineer (Remote)")
    assert d.keep and d.updates["tier"] == 1
    d = rules.postfilter(job("SEO Specialist - Karachi"), "SEO Specialist - Karachi")
    assert d.keep and d.updates["tier"] == 4 and d.updates["country"] == "PK"


def test_a_known_location_is_not_overruled_by_the_description(rules):
    j = job(location="Berlin, Germany", description="This is a remote role. " + ENGLISH)
    assert (pre(rules, j).keep, rules.postfilter(j, "Backend Engineer").reason) == (False, "place")


def test_postfilter_place_matches_prefilter_place_for_a_known_location(rules):
    j = job(location="Remote - US")
    assert place_fields(rules.postfilter(j, "Backend Engineer")) == place_fields(pre(rules, j))


def test_distributed_systems_in_the_description_does_not_make_a_job_remote(rules):
    desc = "You will build distributed systems. Our office is in Berlin. " + ENGLISH
    d = rules.postfilter(job(description=desc), "Backend Engineer")
    assert (d.keep, d.reason) == (False, "place")


# ---- free-text posts: the place comes from the body

def test_free_text_remote_post_is_tier_1(rules):
    d = pre(rules, post("Acme | Backend Engineer | Remote | Full-time\nWe are hiring. " + ENGLISH))
    assert d.keep and d.updates["tier"] == 1 and d.updates["tags"] == ["remote"]
    assert d.updates["is_remote"] is True


@pytest.mark.parametrize("body", [
    "Fictional Co is hiring a React developer. Remote (US only).",
    "Fictional Co is hiring a React developer. Fully remote, worldwide.",
])
def test_free_text_remote_scope_is_left_to_the_ai_model(rules, body):
    """No location field: the scope stays 'unclear' (tier 1) and the model fills it in later."""
    d = pre(rules, post(body))
    assert d.keep and d.updates["remote_scope"] == "unclear" and d.updates["tier"] == 1
    assert "region" not in d.updates["tags"]


def test_free_text_post_in_pakistan_is_tier_3(rules):
    d = pre(rules, post("Fictional Co is hiring a React developer in Lahore, Pakistan. Send your CV."))
    assert d.keep and d.updates == PAKISTAN_UPDATES


def test_free_text_post_that_is_remote_or_pakistan_has_both_tags(rules):
    d = pre(rules, post("Fictional Co is hiring a React developer. Karachi or remote."))
    assert d.updates["tier"] == 1 and d.updates["tags"] == ["remote", "pakistan"]


@pytest.mark.parametrize("body", [
    "Fictional Co is hiring a React developer. Onsite in Berlin.",
    "Fictional Co is hiring a React developer. Not remote, Berlin.",
    "Fictional Co is hiring a React developer. Onsite only.",
    "Fictional Co is hiring a React developer in Toronto.",
])
def test_free_text_post_with_no_remote_and_no_pakistan_is_dropped(rules, body):
    j = post(body)
    assert (pre(rules, j).keep, pre(rules, j).reason) == (False, "place")
    assert (full(rules, j).keep, full(rules, j).reason) == (False, "place")


def test_free_text_place_is_decided_already_in_the_prefilter(rules):
    j = post("Fictional Co is hiring a React developer. Remote.")
    assert rules.place(j, use_description=False) is not None


# ====================================================================== language

@pytest.mark.parametrize("name, text", [
    ("german", GERMAN), ("french", FRENCH), ("spanish", SPANISH),
    ("portuguese", PORTUGUESE), ("dutch", DUTCH), ("italian", ITALIAN),
])
def test_non_english_posts_are_dropped_with_reason_language(rules, name, text):
    assert not rules.is_english(text)
    d = rules.postfilter(job(is_remote=True, description=text), "Backend Engineer")
    assert (d.keep, d.reason) == (False, "language")


def test_an_english_description_is_kept(rules):
    assert rules.is_english(ENGLISH)
    assert rules.postfilter(job(is_remote=True, description=ENGLISH), "Backend Engineer").keep


@pytest.mark.parametrize("text", [
    "Senior Backend Engineer", "Backend Engineer (Remote)", "Wir suchen einen Entwickler",
    "one two three four five six seven eight nine ten eleven twelve thirteen fourteen",
    "", None,
])
def test_a_text_too_short_to_judge_counts_as_english(rules, text):
    assert rules.is_english(text)


def test_english_with_a_foreign_title_is_still_english(rules):
    assert rules.is_english("Backend Entwickler (m/w/d)\n" + ENGLISH)


def test_the_title_is_part_of_the_language_check(rules):
    assert not rules.is_english("Backend Entwickler\n" + GERMAN)


def test_only_the_first_4000_characters_are_judged_for_language(rules):
    assert len(ENGLISH * 20) > 4000
    assert rules.is_english(ENGLISH * 20 + " " + GERMAN * 30)


def test_a_terse_english_stack_list_is_english(rules):
    text = ("Stack: Python, Django, PostgreSQL, Redis, Docker, Kubernetes, AWS, Terraform, "
            "GitHub Actions, Datadog. Full-time. Apply: jobs@example.com")
    assert rules.is_english(text)
    assert rules.postfilter(job(is_remote=True, description=text), "Backend Engineer").keep


# ===================================================================== blocklist

BLOCKLIST = [
    {"kind": "company", "value": "Acme"},
    {"kind": "company", "value": "Quillfeather Labs Ltd"},
    {"kind": "domain", "value": "blocked.example"},
    {"kind": "domain", "value": "@Spam-Agency.Example.org"},
    {"kind": "email", "value": "Recruiter@Agency.example"},
]


@pytest.fixture(scope="module")
def blocking() -> Rules:
    return Rules.load(BLOCKLIST)


def is_blocked(rules: Rules, **kw) -> bool:
    return rules.blocked(job(is_remote=True, **kw))


@pytest.mark.parametrize("company", [
    "Acme", "ACME", "acme", "Acme Labs Ltd", "Acme, Inc.", "The Acme Group", "Acme Technologies",
    "Quillfeather", "Quillfeather Limited", "QUILLFEATHER LABS",
])
def test_blocked_companies_match_the_normalised_name(blocking, company):
    assert is_blocked(blocking, company=company)


@pytest.mark.parametrize("company", ["Acmeville", "Pacme", "Acmes", "Quillfeathers", "Fictional Co", "", None])
def test_other_companies_are_not_blocked(blocking, company):
    assert not is_blocked(blocking, company=company)


def test_company_match_is_on_the_name_only_not_the_description(blocking):
    assert not is_blocked(blocking, company="Fictional Co", description="Acme is our partner. " + ENGLISH)


def test_a_free_text_post_is_checked_by_the_company_in_its_first_line(blocking):
    assert blocking.blocked(post("Acme | Backend Engineer | Remote\nWe are hiring."))
    assert blocking.blocked(post("Acme Labs is hiring a Python developer."))
    assert not blocking.blocked(post("Acmeville | Backend Engineer | Remote\nWe are hiring."))
    assert not blocking.blocked(post("Fictional Co | Backend Engineer | Remote\nWe are hiring Acme fans."))


def test_a_free_text_post_with_a_company_uses_the_company_field(blocking):
    assert blocking.blocked(post("Backend Engineer | Remote\nWe are hiring.", company="Acme Inc"))
    assert not blocking.blocked(post("Acme | Backend Engineer\nWe are hiring.", company="Fictional Co"))


@pytest.mark.parametrize("url", [
    "https://blocked.example/jobs/1",
    "https://BLOCKED.example/jobs/1",
    "https://jobs.blocked.example/jobs/1",
    "https://a.b.blocked.example/jobs/1",
    "http://blocked.example",
    "https://blocked.example:8443/x",
    "https://www.spam-agency.example.org/x",
    "https://spam-agency.example.org",
])
def test_blocked_domain_in_the_job_url(blocking, url):
    assert is_blocked(blocking, url=url)


@pytest.mark.parametrize("url", [
    "https://careers.blocked.example/apply",
    "https://spam-agency.example.org/apply",
])
def test_blocked_domain_in_the_apply_url(blocking, url):
    assert is_blocked(blocking, apply_url=url)


@pytest.mark.parametrize("url", [
    "https://notblocked.example/jobs/1",         # not a subdomain
    "https://blocked.example.com/jobs/1",        # blocked name is only a prefix
    "https://example.com/blocked.example",       # in the path
    "https://example.com/jobs?next=blocked.example",
    "https://example.com/jobs/1",
    "not a url",
    "",
])
def test_other_urls_are_not_blocked(blocking, url):
    assert not is_blocked(blocking, url=url)
    assert not is_blocked(blocking, apply_url=url or None)


@pytest.mark.parametrize("text", [
    "Write to hr@blocked.example for details.",
    "Write to hr@blocked.example.",                 # sentence end
    "Write to <hr@blocked.example>",
    "Write to (hr@blocked.example)",
    "mailto:hr@blocked.example?subject=Hello",
    "Write to HR@BLOCKED.EXAMPLE",
    "Write to hr@mail.blocked.example",            # subdomain
    "Write to jobs@spam-agency.example.org",
])
def test_blocked_domain_in_an_email_in_the_text(blocking, text):
    assert is_blocked(blocking, description=f"{ENGLISH} {text}")


@pytest.mark.parametrize("text", [
    "Write to hr@notblocked.example",
    "Write to hr@blocked.example.com",
    "Write to hr@example.com",
    "Visit https://blocked.example/jobs for more",   # a link in the text is not an email or the job link
    "Write to hr [at] blocked [dot] example",
    "",
])
def test_other_text_is_not_blocked(blocking, text):
    assert not is_blocked(blocking, description=f"{ENGLISH} {text}")


@pytest.mark.parametrize("text", [
    "Write to recruiter@agency.example",
    "Write to RECRUITER@Agency.Example",
    "Write to recruiter@agency.example.",
    "Write to <recruiter@agency.example>, thanks",
    "mailto:recruiter@agency.example",
])
def test_blocked_exact_email_in_the_text(blocking, text):
    assert is_blocked(blocking, description=f"{ENGLISH} {text}")


@pytest.mark.parametrize("text", [
    "Write to other@agency.example",               # same domain, different address (domain not blocked)
    "Write to xrecruiter@agency.example",
    "Write to recruiter@agency.example.org",
    "Write to recruiter@other.example",
])
def test_other_emails_are_not_blocked(blocking, text):
    assert not is_blocked(blocking, description=f"{ENGLISH} {text}")


@pytest.mark.parametrize("company", ["Jobgether", "JOBGETHER", "Jobgether Inc."])
def test_a_built_in_reposter_is_dropped_without_any_blocklist(rules, company):
    """config/rules.yaml, company_drop: it reposts other employers' jobs under its own name."""
    assert rules.blocked(job(company=company))
    assert pre(rules, job(company=company, is_remote=True)).reason == "blocklist"


def test_the_built_in_list_adds_to_the_owners_blocklist(blocking):
    assert is_blocked(blocking, company="Jobgether")
    assert is_blocked(blocking, company="Acme")


def test_a_config_without_the_built_in_list_still_loads(tmp_path):
    import yaml
    from collector.pipeline.rules import CONFIG
    config = yaml.safe_load(CONFIG.read_text(encoding="utf-8"))
    config.pop("company_drop")
    path = tmp_path / "rules.yaml"
    path.write_text(yaml.safe_dump(config), encoding="utf-8")
    assert not Rules.load(None, path).blocked(job(company="Jobgether"))


def test_a_blocked_company_is_dropped_before_its_detail_page_is_read(blocking):
    """The pre-filter runs before fetch_details, so a blocked company costs no request."""
    waiting = job(company="Acme Labs Ltd", is_remote=True, description="", details_needed=True)
    assert pre(blocking, waiting).reason == "blocklist"
    assert pre(blocking, job(company="Fictional Co", is_remote=True, description="", details_needed=True)).keep


def test_an_empty_blocklist_blocks_nothing(rules):
    assert not rules.blocked(job(company="Acme", url="https://blocked.example/1", description="hr@blocked.example"))
    assert not Rules.load(None).blocked(job(company="Acme"))


def test_blocklist_entries_that_normalise_to_nothing_are_ignored():
    r = Rules.load([
        {"kind": "company", "value": "Labs Inc"},      # only company suffixes
        {"kind": "company", "value": ""},
        {"kind": "company", "value": "   "},
        {"kind": "domain", "value": ""},
        {"kind": "domain", "value": "."},
        {"kind": "domain", "value": "@"},
        {"kind": "email", "value": ""},
        {"kind": "phone", "value": "x"},               # unknown kind
    ])
    assert not r.blocked(job(company="Labs Co", url="https://example.com/1", description="Mail a@example.com"))
    assert not r.blocked(job(company="Fictional Co", url="https://example.org/1"))


def test_blocklist_values_are_trimmed_and_case_folded():
    r = Rules.load([
        {"kind": "company", "value": "  ACME  "},
        {"kind": "domain", "value": "  Blocked.EXAMPLE "},
        {"kind": "email", "value": "  HR@Blocked.Example "},
    ])
    assert r.blocked(job(company="acme"))
    assert r.blocked(job(url="https://blocked.example/1"))
    assert r.blocked(job(description="hr@blocked.example"))


@pytest.mark.parametrize("field", ["url", "apply_url"])
def test_a_malformed_link_does_not_crash_the_blocklist_check(blocking, field):
    assert not is_blocked(blocking, **{field: "http://[bad"})


# ---- through postfilter

@pytest.mark.parametrize("kw", [
    {"company": "Acme Labs Ltd"},
    {"url": "https://jobs.blocked.example/1"},
    {"apply_url": "https://blocked.example/apply"},
    {"description": ENGLISH + " Apply: hr@blocked.example"},
    {"description": ENGLISH + " Apply: recruiter@agency.example"},
])
def test_postfilter_rejects_a_blocked_job_with_reason_blocklist(blocking, kw):
    j = job(is_remote=True, **kw)
    d = blocking.postfilter(j, "Backend Engineer")
    assert (d.keep, d.reason) == (False, "blocklist")


def test_postfilter_keeps_a_job_that_is_not_blocked(blocking):
    d = blocking.postfilter(job(is_remote=True, company="Fictional Co"), "Backend Engineer")
    assert d.keep and d.updates["tier"] == 1


def test_a_job_saved_from_its_search_card_is_marked(rules):
    """The home LinkedIn worker passes a job on without its page when no page can be had."""
    card = job("Backend Developer", location="Lahore, Punjab, Pakistan", is_remote=True, description="",
               extra={"card_only": True})
    d = rules.postfilter(card, card.title)
    assert d.keep and d.updates["tier"] == 1 and "card_only" in d.updates["tags"]
    page = job("Backend Developer", location="Lahore, Punjab, Pakistan", is_remote=True)
    assert "card_only" not in rules.postfilter(page, page.title).updates["tags"]


def test_a_senior_job_saved_from_its_card_is_dropped_because_no_years_are_known(rules):
    card = job("Senior Backend Developer", location="Pakistan", is_remote=True, description="",
               extra={"card_only": True})
    assert rules.postfilter(card, card.title).reason == "seniority"


def test_prefilter_looks_at_the_company_name_only(blocking):
    """The name comes with the listing. A blocked link or address waits for the full post."""
    assert pre(blocking, job(is_remote=True, company="Acme")).reason == "blocklist"
    other = job(is_remote=True, url="https://blocked.example/1", description="hr@blocked.example")
    assert pre(blocking, other).keep
    assert blocking.postfilter(other, other.title).reason == "blocklist"


def test_a_listing_fits_when_the_title_fits_and_the_company_is_not_blocked(blocking):
    assert blocking.fits_listing(job("Backend Engineer", company="Fictional Co"))
    assert not blocking.fits_listing(job("Backend Engineer", company="Acme"))
    assert not blocking.fits_listing(job("Sales Manager", company="Fictional Co"))


# ============================================================ reasons and order

def test_the_first_failing_rule_gives_the_reason(blocking):
    # Every rule fails here: title, seniority, blocked company, place, language.
    bad = dict(company="Acme", location="Berlin", description=GERMAN)
    assert pre(blocking, job("Sales Staff Manager", **bad)).reason == "title"
    assert pre(blocking, job("Staff Python Developer", **bad)).reason == "seniority"
    assert pre(blocking, job("Python Developer", **bad)).reason == "blocklist"
    # A blocked link is only checked on the full post, so it comes last.
    bad = dict(company="Fictional Co", url="https://blocked.example/1", location="Berlin", description=GERMAN)
    assert pre(blocking, job("Python Developer", **bad)).reason == "place"
    assert blocking.postfilter(job("Python Developer", **bad), "Python Developer").reason == "place"
    bad["location"] = "Remote"
    assert blocking.postfilter(job("Python Developer", **bad), "Python Developer").reason == "language"
    bad["description"] = ENGLISH
    assert blocking.postfilter(job("Python Developer", **bad), "Python Developer").reason == "blocklist"


def test_postfilter_checks_seniority_before_place(blocking):
    j = job("Senior Python Developer", location="Berlin", description=ENGLISH)
    assert blocking.postfilter(j, j.title).reason == "seniority"


def test_a_good_job_passes_both_stages_with_the_same_place_fields(blocking):
    j = job("Python Developer", location="Remote - Worldwide")
    a, b = pre(blocking, j), blocking.postfilter(j, j.title)
    assert a.keep and b.keep and place_fields(a) == place_fields(b)
    assert place_fields(b) == {"is_remote": True, "remote_scope": "worldwide", "region_note": None,
                               "country": None, "tier": 1, "tags": ["remote"]}


def test_a_region_limited_job_keeps_the_region_note_and_warning_tag(blocking):
    d = blocking.postfilter(job("Python Developer", location="Remote - US"), "Python Developer")
    assert place_fields(d) == {"is_remote": True, "remote_scope": "region", "region_note": "Remote - US",
                               "country": None, "tier": 2, "tags": ["remote", "region"]}


# ============================================================= through the run

class ListSource(Source):
    id = "test"
    default_interval_minutes = 30

    def __init__(self, jobs):
        self.jobs = jobs

    def fetch(self, ctx):
        return list(self.jobs)


def test_the_rules_plug_into_a_collector_run_and_count_rejections_by_reason():
    rules = Rules.load([{"kind": "company", "value": "Acme"}])

    def make(sid, title, company, **kw):
        kw.setdefault("is_remote", True)
        return RawJob(source="test", source_id=sid, url=f"https://example.com/jobs/{sid}", title=title,
                      company=company, location=kw.pop("location", None),
                      description=kw.pop("description", ENGLISH), posted_at=NOW - timedelta(hours=1), **kw)

    jobs = [
        make("1", "Backend Engineer", "Alpha Works"),                                   # kept, tier 1
        make("2", "Sales Executive", "Beta Works"),                                     # title
        make("3", "Staff Backend Engineer", "Gamma Works"),                             # seniority (prefilter)
        make("4", "Senior Backend Engineer", "Delta Works", description="5+ years of experience. " + ENGLISH),
        make("5", "Senior Backend Engineer", "Epsilon Works", location="Remote - US",   # kept, tier 2
             description="2 years of experience. " + ENGLISH),
        make("6", "Backend Engineer", "Zeta Works", location="Berlin, Germany", is_remote=None),   # place
        make("7", "Backend Engineer", "Eta Works", description=GERMAN),                 # language
        make("8", "Backend Engineer", "Acme Labs"),                                     # blocklist
        make("9", "SEO Specialist", "Theta Works", location="Lahore, Pakistan", is_remote=None),   # kept, tier 4
        make("10", "Frontend Developer", "Iota Works", location="Karachi", is_remote=None),        # kept, tier 3
    ]
    store = MemoryStore()
    result = run_collector(store, {"test": ListSource(jobs)}, "manual", now=NOW,
                           pipeline=Pipeline(prefilter=rules.prefilter, postfilter=rules.postfilter),
                           client=httpx.Client())
    stats = result["sources"]["test"]
    assert stats["rejected"] == {"title": 1, "seniority": 2, "place": 1, "language": 1, "blocklist": 1}
    assert stats["matched"] == 4 and stats["written"] == 4
    tiers = {row["company"]: row["tier"] for row in store.jobs}
    assert tiers == {"Alpha Works": 1, "Epsilon Works": 2, "Theta Works": 4, "Iota Works": 3}
    by_company = {row["company"]: row for row in store.jobs}
    assert by_company["Epsilon Works"]["tags"] == ["remote", "region"]
    assert by_company["Theta Works"]["country"] == "PK"


# ================================================= the boards' own fields, title kinds

@pytest.mark.parametrize("workplace", ["onsite", "hybrid"])
def test_a_board_that_says_onsite_or_hybrid_is_not_remote_whatever_the_location_says(rules, workplace):
    j = job(location="Remote friendly - Berlin", is_remote=None, extra={"workplace": workplace, "country": "DE"})
    assert pre(rules, j).reason == "place"
    in_pakistan = job(location="Lahore (remote days)", extra={"workplace": workplace, "country": "PK"})
    d = pre(rules, in_pakistan)
    assert d.keep and d.updates["is_remote"] is False and d.updates["country"] == "PK"


def test_a_boards_remote_field_alone_leaves_the_scope_open(rules):
    d = pre(rules, job(location=None, is_remote=True, extra={"workplace": "remote", "country": "NL"}))
    assert d.keep and d.updates["remote_scope"] == "unclear" and d.updates["tier"] == 1


def test_a_boards_country_code_for_pakistan_counts_as_pakistan(rules):
    d = pre(rules, job(location="Remote", is_remote=True, extra={"workplace": "remote", "country": "PK"}))
    assert d.keep and "pakistan" in d.updates["tags"] and d.updates["tier"] == 1


@pytest.mark.parametrize("title", [
    "AI Trainer (Physical Sciences)", "Python Coding AI Trainer", "Freelance AI Trainer - Civil Engineers",
    "AI Evaluator - Music Theory", "AI Tutor, Python", "Data Annotator (AI)", "AI UGC Ad Editor",
    "Generative AI Video Editor", "Technical Mentor - Android Developer", "Python Instructor",
    "Machine Learning Data Labeling Specialist",
    "Fitness Trainer, AI Expert", "Weld Inspector, AI Expert", "Materials Scientist, AI Expert",
])
def test_titles_that_are_not_software_jobs_are_dropped_even_with_a_strong_word(rules, title):
    d = pre(rules, job(title=title, location="Remote"))
    assert not d.keep and d.reason == "title_kind"


@pytest.mark.parametrize("title", [
    "AI Engineer", "AI Platform Engineer", "Machine Learning Engineer, Training Infrastructure",
    "Backend Developer",
    "Software Engineer, Model Training", "Developer Advocate",
])
def test_real_engineering_titles_near_those_words_still_pass(rules, title):
    assert pre(rules, job(title=title, location="Remote")).keep


@pytest.mark.parametrize("title", [
    "CEO - AI Finance", "CEO Office - AI Neobank App", "COO, AI Platform", "Founder in Residence (AI)",
    "Co-Founder (AI Startup)", "Technical Cofounder - Python",
])
def test_company_heads_are_dropped_as_too_senior(rules, title):
    d = pre(rules, job(title=title, location="Remote"))
    assert not d.keep and d.reason == "seniority"


@pytest.mark.parametrize("title", ["Founding Engineer", "Founding Full Stack Engineer", "Software Engineer (Founders team)"])
def test_founding_engineers_are_not_company_heads(rules, title):
    assert pre(rules, job(title=title, location="Remote")).keep


def test_the_title_checks_are_one_rule_for_the_pipeline_and_the_boards_source(rules):
    assert rules.fits_title(job(title="Backend Engineer"))
    assert not rules.fits_title(job(title="Head Chef"))
    assert not rules.fits_title(job(title="AI Trainer"))
    assert not rules.fits_title(job(title="Director of Engineering"))
