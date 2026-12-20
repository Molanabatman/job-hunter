"""Drafts: address checks, template filling, the DNS check and the run integration.
Made-up data only; the model and DNS are mock transports."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from collector.pipeline.classify import Classifier, reclassify
from collector.pipeline.drafts import DraftMaker, fill, greeting, is_role_address
from collector.pipeline.llm import LLMConfig, ModelChain, ProviderConfig
from collector.pipeline.maildns import MailDomainCheck
from collector.pipeline.rules import Rules
from collector.pipeline.run import Candidate, Pipeline, run_collector
from collector.pipeline.store import MemoryStore
from collector.sources.base import RawJob, Source

NOW = datetime(2026, 12, 14, 10, 0, tzinfo=timezone.utc)
RULES = Rules.load([{"kind": "domain", "value": "blocked.example.com"}])
TEMPLATE = {
    "subject": "{role}: backend engineer",
    "body": "{greeting}\n\n{hook}\n\nI build APIs. Code like {this} stays as written.\n\nMy CV is attached.",
    "cv_file": "Backend_CV.pdf",
}
TEMPLATES = {"backend": TEMPLATE}


# ---- addresses and filling ----

@pytest.mark.parametrize("email", [
    "noreply@acme.example.com", "no-reply@acme.example.com", "privacy@acme.example.com",
    "legal@acme.example.com", "abuse@acme.example.com", "security@acme.example.com",
    "press@acme.example.com", "accommodations@acme.example.com", "noreply-jobs@acme.example.com",
    "Security+jobs@acme.example.com",
])
def test_role_addresses(email):
    assert is_role_address(email)


@pytest.mark.parametrize("email", ["jobs@acme.example.com", "dana@acme.example.com", "careers@acme.example.com"])
def test_application_addresses(email):
    assert not is_role_address(email)


def test_greeting_order():
    assert greeting("Dana", "Acme") == "Hi Dana,"
    assert greeting(None, "Acme") == "Hi Acme team,"
    assert greeting(None, None) == "Hi there,"


def test_fill_with_hook_and_signature():
    subject, body = fill(TEMPLATE, role="Backend Engineer", first_name="Dana", company="Acme",
                         hook="I saw you are moving billing to event queues.", signature="Sam Example\nexample.com")
    assert subject == "Backend Engineer: backend engineer"
    assert body.startswith("Hi Dana,\n\nI saw you are moving billing to event queues.\n\nI build APIs.")
    assert "{this}" in body                                   # braces in a template are left alone
    assert body.endswith("My CV is attached.\n\nSam Example\nexample.com")


def test_fill_without_hook_removes_its_line_and_the_blank_after():
    _, body = fill(TEMPLATE, role="Backend Engineer", first_name=None, company=None, hook=None, signature=None)
    assert body.startswith("Hi there,\n\nI build APIs.")
    assert "{hook}" not in body and "\n\n\n" not in body


def test_long_role_is_clipped():
    subject, _ = fill(TEMPLATE, role="x" * 200, first_name=None, company=None, hook=None, signature=None)
    assert subject == "x" * 80 + ": backend engineer"


# ---- the draft maker ----

class FakeDns:
    def __init__(self, answers=None):
        self.answers = answers or {}
        self.asked = []

    def accepts_mail(self, domain):
        self.asked.append(domain)
        return self.answers.get(domain, True)


def cand(n, email, track="backend", first_name=None, hook=None, title="Backend Engineer", company="Acme"):
    job = RawJob(source="a", source_id=str(n), url=f"https://jobs.example.com/{n}", title=title,
                 company=company, location="Remote", description=f"Apply at {email}.", posted_at=NOW)
    c = Candidate("a", job, title, {"track": track, "is_remote": True, "remote_scope": "worldwide"}, f"fp{n}")
    c.contact = {k: v for k, v in (("email", email), ("first_name", first_name), ("hook", hook)) if v}
    return c


def maker(store=None, templates=TEMPLATES, dns=None, signature="Sam Example"):
    store = store or MemoryStore()
    store.jobs.append({"id": "job-1", "kind": "manual", "status": "new"})
    return DraftMaker(store, templates, signature, dns or FakeDns(), RULES.email_blocked), store


def test_a_checked_email_makes_one_ready_draft_and_marks_the_job():
    m, store = maker()
    made = m([("job-1", cand(1, "Jobs@Acme.example.com", first_name="Dana", hook="I saw your API launch."))])
    assert made == 1
    d = store.drafts[0]
    assert (d["job_id"], d["to_email"], d["to_name"], d["cv_file"], d["state"]) == \
        ("job-1", "jobs@acme.example.com", "Dana", "Backend_CV.pdf", "ready")
    assert d["body"].startswith("Hi Dana,\n\nI saw your API launch.") and d["hook"] == "I saw your API launch."
    assert store.jobs[0]["kind"] == "email"
    assert d["application_evidence"] == "Apply at Jobs@Acme.example.com"


@pytest.mark.parametrize("email,track,dns,reason", [
    ("jobs@acme.example.com", "seo_web", {}, "no_template"),
    ("noreply@acme.example.com", "backend", {}, "role_address"),
    ("jobs@blocked.example.com", "backend", {}, "blocked"),
    ("jobs@hr.blocked.example.com", "backend", {}, "blocked"),
    ("jobs@nomail.example.com", "backend", {"nomail.example.com": False}, "no_mail_domain"),
])
def test_checks_that_stop_a_draft(email, track, dns, reason):
    m, store = maker(dns=FakeDns(dns))
    assert m([("job-1", cand(1, email, track=track))]) == 0
    assert store.drafts == [] and m.stats.skipped == {reason: 1}


def test_an_address_already_emailed_gets_no_new_draft():
    store = MemoryStore()
    store.drafts.append({"id": "d0", "job_id": "old", "to_email": "jobs@acme.example.com", "state": "sent"})
    m, _ = maker(store)
    assert m([("job-1", cand(1, "jobs@acme.example.com"))]) == 0
    assert m.stats.skipped == {"emailed_before": 1}


def test_a_ready_draft_to_the_same_address_does_not_block_a_new_one():
    store = MemoryStore()
    store.drafts.append({"id": "d0", "job_id": "old", "to_email": "jobs@acme.example.com", "state": "ready"})
    m, _ = maker(store)
    assert m([("job-1", cand(1, "jobs@acme.example.com"))]) == 1


def test_unknown_dns_keeps_the_draft_and_counts_it():
    m, store = maker(dns=FakeDns({"acme.example.com": None}))
    assert m([("job-1", cand(1, "jobs@acme.example.com"))]) == 1
    assert m.stats.skipped == {"dns_unknown_kept": 1}


def test_one_draft_per_job():
    m, store = maker()
    m([("job-1", cand(1, "jobs@acme.example.com"))])
    assert m([("job-1", cand(1, "careers@acme.example.com"))]) == 0
    assert len(store.drafts) == 1


def test_candidates_without_email_are_ignored():
    m, store = maker()
    assert m([("job-1", cand(1, None))]) == 0 and store.drafts == []


def test_without_templates_nothing_is_drafted():
    m, store = maker(templates={})
    assert m([("job-1", cand(1, "jobs@acme.example.com"))]) == 0
    assert m.stats.skipped == {"no_template": 1}


# ---- DNS over HTTPS ----

def dns_client(answers):
    """answers: {(name, type): JSON dict or an int status code}"""
    asked = []

    def handler(request: httpx.Request) -> httpx.Response:
        key = (request.url.params["name"], request.url.params["type"])
        asked.append(key)
        a = answers.get(key, {"Status": 0})
        return httpx.Response(a, text="err") if isinstance(a, int) else httpx.Response(200, json=a)

    return httpx.Client(transport=httpx.MockTransport(handler)), asked


def test_mx_means_mail_is_accepted_and_answers_are_cached():
    client, asked = dns_client({("acme.example.com", "MX"): {"Status": 0, "Answer": [
        {"type": 15, "data": "10 mx1.acme.example.com."}]}})
    check = MailDomainCheck(client)
    assert check.accepts_mail("acme.example.com") is True
    assert check.accepts_mail("ACME.example.com") is True
    assert asked == [("acme.example.com", "MX")]


def test_null_mx_refuses_mail():
    client, _ = dns_client({("acme.example.com", "MX"): {"Status": 0, "Answer": [{"type": 15, "data": "0 ."}]}})
    assert MailDomainCheck(client).accepts_mail("acme.example.com") is False


def test_nxdomain_refuses_mail():
    client, _ = dns_client({("gone.example.com", "MX"): {"Status": 3}})
    assert MailDomainCheck(client).accepts_mail("gone.example.com") is False


def test_no_mx_but_an_address_record_accepts_mail():
    client, asked = dns_client({("acme.example.com", "A"): {"Status": 0, "Answer": [{"type": 1, "data": "192.0.2.1"}]}})
    assert MailDomainCheck(client).accepts_mail("acme.example.com") is True
    assert asked == [("acme.example.com", "MX"), ("acme.example.com", "A")]


def test_nothing_at_all_refuses_mail():
    client, _ = dns_client({})
    assert MailDomainCheck(client).accepts_mail("empty.example.com") is False


def test_a_failed_lookup_is_unknown():
    client, _ = dns_client({("acme.example.com", "MX"): 503})
    assert MailDomainCheck(client).accepts_mail("acme.example.com") is None


# ---- through the run ----

def model_answer(email=None, first_name=None):
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        posts = json.loads(body["contents"][0]["parts"][0]["text"])["posts"]
        text = json.dumps({"posts": [{
            "id": p["id"], "is_hiring": True, "title": "Backend Engineer", "track": "backend", "min_years": 2,
            "employment_type": "full_time", "remote_scope": "worldwide", "region": None, "flags": [],
            "company": None, "contact_email": email, "contact_first_name": first_name,
            "hook": "I saw you are rebuilding billing.",
        } for p in posts]})
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": text}]}}]})
    return handler


def pipeline_for(store, handler):
    cfg = LLMConfig([ProviderConfig("gemini", "gemini", "test", "GEMINI_API_KEY", daily_requests=100)])
    chain = ModelChain(cfg, store, now=NOW, client=httpx.Client(transport=httpx.MockTransport(handler)),
                       env={"GEMINI_API_KEY": "test-key"})
    classifier = Classifier(chain, RULES, cfg)
    drafts = DraftMaker(store, TEMPLATES, "Sam Example", FakeDns(), RULES.email_blocked)
    return Pipeline(prefilter=RULES.prefilter, postfilter=RULES.postfilter, classify=classifier, drafts=drafts), classifier, drafts


class ListSource(Source):
    default_interval_minutes = 5

    def __init__(self, sid, jobs):
        self.id = sid
        self.jobs = jobs

    def fetch(self, ctx):
        return list(self.jobs)


ENGLISH = (" We are a small team building tools for clinics. You will design and ship APIs with us, "
           "and work with the product team on new features every week.")


def posting(source, sid, desc):
    return RawJob(source=source, source_id=sid, url=f"https://jobs.example.com/{source}/{sid}",
                  title="Backend Engineer", company="Acme", location="Remote", description=desc + ENGLISH,
                  posted_at=NOW - timedelta(hours=1), is_remote=True)


def test_a_new_job_with_an_email_in_the_post_gets_a_draft():
    store = MemoryStore()
    pipe, _, drafts = pipeline_for(store, model_answer("jobs@acme.example.com", "Dana"))
    src = ListSource("a", [posting("a", "1", "Questions to Dana. Apply at jobs@acme.example.com.")])
    result = run_collector(store, {"a": src}, "manual", now=NOW, pipeline=pipe, client=httpx.Client())
    assert result["sources"]["a"]["drafted"] == 1 and result["totals"]["drafted"] == 1
    assert store.jobs[0]["kind"] == "email" and store.drafts[0]["job_id"] == store.jobs[0]["id"]


def test_an_instruction_deep_in_a_long_post_makes_a_draft_and_keeps_the_original():
    store = MemoryStore()
    quote = "Send your CV to jobs [at] acme [dot] example [dot] com"
    text = "Hiring a remote backend engineer. " + ENGLISH * 75 + "\n" + quote + "."
    assert text.index(quote) > 6000
    pipe, _, _ = pipeline_for(store, model_answer(None))
    src = ListSource("a", [posting("a", "1", text)])
    with httpx.Client() as client:
        result = run_collector(store, {"a": src}, "manual", now=NOW, pipeline=pipe, client=client)
    assert result["totals"]["drafted"] == 1
    assert store.drafts[0]["application_evidence"] == quote
    assert store.jobs[0]["description"].startswith(text)


def test_a_general_contact_or_negated_instruction_cannot_create_a_draft():
    store = MemoryStore()
    pipe, _, _ = pipeline_for(store, model_answer("jobs@acme.example.com"))
    src = ListSource("a", [posting("a", "1", "Do not send your CV to jobs@acme.example.com. Apply via our website.")])
    with httpx.Client() as client:
        result = run_collector(store, {"a": src}, "manual", now=NOW, pipeline=pipe, client=client)
    assert result["totals"]["written"] == 1 and result["totals"]["drafted"] == 0
    assert store.jobs[0]["kind"] == "manual"


def test_a_later_copy_with_an_email_adds_a_draft_to_the_kept_job():
    store = MemoryStore()
    pipe, _, _ = pipeline_for(store, model_answer(None))
    first = ListSource("a", [posting("a", "1", "Apply on our careers page.")])
    run_collector(store, {"a": first}, "manual", now=NOW, pipeline=pipe, client=httpx.Client())
    assert store.jobs[0]["kind"] == "manual" and store.drafts == []

    pipe2, _, _ = pipeline_for(store, model_answer("jobs@acme.example.com"))
    second = ListSource("b", [posting("b", "9", "Send your CV to jobs@acme.example.com.")])
    result = run_collector(store, {"b": second}, "manual", now=NOW + timedelta(minutes=5), pipeline=pipe2,
                           client=httpx.Client())
    assert result["sources"]["b"]["duplicates"] == 1 and result["sources"]["b"]["written"] == 0
    assert len(store.jobs) == 1 and store.jobs[0]["kind"] == "email"
    assert store.drafts[0]["job_id"] == store.jobs[0]["id"]
    assert store.drafts[0]["body"].startswith("Hi Acme team,")


def test_a_job_saved_unclassified_gets_its_draft_when_classified_later():
    store = MemoryStore()
    store.insert_jobs([{
        "source": "a", "source_id": "1", "url": "https://jobs.example.com/1", "title": "Backend Engineer",
        "company": "Acme", "location": "Remote", "is_remote": True, "remote_scope": "unclear", "tier": 1,
        "tags": ["remote", "unclassified"], "description": "Apply at jobs@acme.example.com." + ENGLISH,
        "first_seen_at": NOW.isoformat(), "status": "new", "kind": "manual", "fingerprint": "f",
    }])
    _, classifier, drafts = pipeline_for(store, model_answer("jobs@acme.example.com"))
    reclassify(store, classifier, set(), drafts=drafts)
    assert store.jobs[0]["kind"] == "email" and len(store.drafts) == 1
