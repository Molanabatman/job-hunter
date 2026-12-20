"""Drafts (SPEC.md section 7, steps 1 and 2).

A matched job gets an email draft when its original text invites applications
to a verified address and the job is eligible. We also check that:
- it is not a role address (noreply, privacy, legal, abuse, security, press, ...);
- its domain accepts mail (DNS, see maildns.py);
- it is not blocklisted;
- it has not been emailed before (a draft to it was sent or is being sent).
The job's track picks the template and the CV. The draft waits for the owner's
click on the Ready to send page: nothing here sends anything.

Logs carry counts only, never addresses, names or text.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Any

from collector.pipeline.application import application_evidence

log = logging.getLogger("collector.drafts")

# Local parts that never take job applications (SPEC.md section 7, plus near relatives).
ROLE_LOCALS = {
    "noreply", "no-reply", "no_reply", "donotreply", "do-not-reply", "do_not_reply",
    "privacy", "legal", "abuse", "security", "press", "accommodations", "accommodation",
    "accessibility", "mailer-daemon", "postmaster", "hostmaster", "webmaster", "unsubscribe",
    "dmca", "gdpr", "dpo", "dataprotection", "data-protection", "compliance", "fraud",
    "media", "pr", "investors", "ir", "billing", "invoices", "bounce", "bounces", "notifications",
}
ROLE_PREFIXES = ("noreply", "no-reply", "donotreply", "do-not-reply", "bounce")
HOOK_LINE = re.compile(r"[ \t]*\{hook\}[ \t]*\n(?:[ \t]*\n)?")
ROLE_MAX = 80


def is_role_address(email: str) -> bool:
    local = email.split("@", 1)[0].lower().split("+", 1)[0]
    return local in ROLE_LOCALS or local.startswith(ROLE_PREFIXES)


def eligible_to_email(values: dict[str, Any]) -> bool:
    tags = values.get("tags") or []
    return "citizenship" not in tags and (
        "pakistan" in tags or values.get("country") == "PK"
        or (values.get("is_remote") is True and values.get("remote_scope") == "worldwide")
    )


def greeting(first_name: str | None, company: str | None) -> str:
    if first_name:
        return f"Hi {first_name},"
    if company:
        return f"Hi {company} team,"
    return "Hi there,"


def fill(template: dict[str, Any], *, role: str, first_name: str | None, company: str | None,
         hook: str | None, signature: str | None) -> tuple[str, str]:
    """(subject, body) from a template row. Plain replacement, never str.format: a
    template or a post may contain braces. Without a hook, its line and the blank
    line after it are removed."""
    role = " ".join((role or "").split())[:ROLE_MAX] or "Your opening"
    subject = template["subject"].replace("{role}", role)
    body = template["body"].replace("{greeting}", greeting(first_name, company))
    if hook:
        body = body.replace("{hook}", hook)
    else:
        body = HOOK_LINE.sub("", body).replace("{hook}", "")
    body = body.rstrip()
    if signature:
        body = f"{body}\n\n{signature.strip()}"
    return subject, body


@dataclass
class DraftStats:
    made: int = 0
    skipped: dict[str, int] = field(default_factory=dict)

    def skip(self, reason: str) -> None:
        self.skipped[reason] = self.skipped.get(reason, 0) + 1


class DraftMaker:
    """Makes drafts for saved jobs. `templates` maps track -> template row
    (subject, body, cv_file); empty until the owner approves and seeds them."""

    def __init__(self, store: Any, templates: dict[str, dict[str, Any]], signature: str | None,
                 dns: Any, blocked: Any) -> None:
        self.store = store
        self.templates = templates
        self.signature = signature
        self.dns = dns              # MailDomainCheck-like: accepts_mail(domain) -> bool | None
        self.blocked = blocked      # callable(email) -> bool
        self.stats = DraftStats()

    def prepare(self, pairs: list[tuple[str, Any]]) -> list[dict[str, Any]]:
        """Validate recipient and template, and build reviewable rows without writing."""
        wanted = [(job_id, c) for job_id, c in pairs if c.contact.get("email")]
        if not wanted:
            return []
        emailed = self.store.emailed_addresses(sorted({c.contact["email"] for _, c in wanted}))
        rows: list[dict[str, Any]] = []
        for job_id, cand in wanted:
            email = cand.contact["email"].lower()
            evidence = application_evidence(cand.job.description or "").get(email)
            track = (cand.updates.get("track") if cand.updates else None)
            template = self.templates.get(track or "")
            reason = None
            if cand.job.source == "himalayas":
                reason = "source_application_link_required"
            elif template is None:
                reason = "no_template"
            elif is_role_address(email):
                reason = "role_address"
            elif self.blocked(email):
                reason = "blocked"
            elif email in emailed:
                reason = "emailed_before"
            elif evidence is None:
                reason = "no_application_evidence"
            elif not eligible_to_email(cand.updates):
                reason = "eligibility_unconfirmed"
            else:
                accepts = self.dns.accepts_mail(email.rsplit("@", 1)[1])
                if accepts is False:
                    reason = "no_mail_domain"
                elif accepts is None:
                    self.stats.skip("dns_unknown_kept")   # lookup failed: keep the draft; a bounce shows later
            if reason:
                self.stats.skip(reason)
                continue
            role = cand.updates.get("title") or cand.title
            company = cand.updates.get("company") or cand.job.company
            subject, body = fill(template, role=role, first_name=cand.contact.get("first_name"),
                                 company=company, hook=cand.contact.get("hook"), signature=self.signature)
            rows.append({
                "job_id": job_id,
                "to_email": email,
                "to_name": cand.contact.get("first_name"),
                "subject": subject,
                "body": body,
                "hook": cand.contact.get("hook"),
                "cv_file": template["cv_file"],
                "state": "ready",
                "application_evidence": evidence,
            })
        return rows

    def __call__(self, pairs: list[tuple[str, Any]]) -> int:
        rows = self.prepare(pairs)
        if not rows:
            return 0
        made = self.store.insert_drafts(rows)
        self.stats.made += len(made)
        return len(made)
