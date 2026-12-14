"""Does a domain accept mail? (SPEC.md section 7, step 1: "a DNS check, free".)

Uses DNS over HTTPS (Cloudflare's JSON API), so no DNS library is needed and it
works the same on Windows and on GitHub's runners. Only the employer's domain is
sent, never an address. Rules (RFC 5321 / RFC 7505):
- MX records that point somewhere: accepts mail.
- A "null MX" (a single MX of "."): refuses mail.
- No MX but an A or AAAA record: accepts mail (the implicit MX).
- The domain does not exist (NXDOMAIN) or has neither: refuses mail.
A lookup that fails (network, timeout) answers None: unknown.
"""

from __future__ import annotations

import logging

import httpx

from collector.log import describe_error

log = logging.getLogger("collector.maildns")

DOH_URL = "https://cloudflare-dns.com/dns-query"
TYPE_A, TYPE_MX, TYPE_AAAA = 1, 15, 28
NXDOMAIN = 3


class MailDomainCheck:
    def __init__(self, client: httpx.Client, timeout: float = 5.0) -> None:
        self.client = client
        self.timeout = timeout
        self.cache: dict[str, bool | None] = {}
        self.lookups = 0

    def _query(self, domain: str, rtype: str) -> dict | None:
        self.lookups += 1
        try:
            r = self.client.get(DOH_URL, params={"name": domain, "type": rtype},
                                headers={"accept": "application/dns-json"}, timeout=self.timeout)
            r.raise_for_status()
            data = r.json()
            return data if isinstance(data, dict) else None
        except (httpx.HTTPError, ValueError) as exc:
            log.warning("mail domain lookup failed: %s", describe_error(exc))
            return None

    @staticmethod
    def _answers(data: dict, rtype: int) -> list[str]:
        return [str(a.get("data", "")) for a in (data.get("Answer") or [])
                if isinstance(a, dict) and a.get("type") == rtype]

    def accepts_mail(self, domain: str) -> bool | None:
        domain = domain.strip().lower().rstrip(".")
        if not domain or "." not in domain:
            return False
        if domain in self.cache:
            return self.cache[domain]
        result = self._check(domain)
        self.cache[domain] = result
        return result

    def _check(self, domain: str) -> bool | None:
        mx = self._query(domain, "MX")
        if mx is None:
            return None
        if mx.get("Status") == NXDOMAIN:
            return False
        exchanges = [a.split()[-1].rstrip(".") for a in self._answers(mx, TYPE_MX) if a.split()]
        if exchanges:
            return any(exchanges)          # only "." (null MX) means "no mail here"
        for rtype, code in (("A", TYPE_A), ("AAAA", TYPE_AAAA)):
            data = self._query(domain, rtype)
            if data is None:
                return None
            if self._answers(data, code):
                return True
        return False
