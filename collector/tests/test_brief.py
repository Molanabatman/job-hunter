"""The business brief (collector/pipeline/brief.py): fetching rules, page picking, contact route, scores.
Every site here is made up (example.com); nothing touches the network."""

from __future__ import annotations

import json
import time
from types import SimpleNamespace

import httpx
import pytest

from collector.pipeline import brief
from collector.pipeline.brief import Blocked, Fetcher

PUBLIC = "93.184.216.34"
KEY = "shop.example.com"
BASE = "https://shop.example.com/"


def resolver(ip: str):
    return lambda host, port: [(2, 1, 6, "", (ip, 0))]


def fetcher(handler, ip: str = PUBLIC) -> Fetcher:
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return Fetcher(client, time.monotonic() + 30, resolver(ip))


def html(body: str, status: int = 200) -> httpx.Response:
    return httpx.Response(status, text=body, headers={"content-type": "text/html; charset=utf-8"})


def page(url: str, kind: str, markup: str) -> brief.Page:
    return brief.read_page(url, kind, markup)


# ---- site key and addresses -------------------------------------------------------------------


def test_site_key_drops_www_case_and_trailing_dot():
    assert brief.site_key("https://WWW.Shop.Example.com./a") == KEY


def test_same_site_ignores_www_and_case():
    assert brief.same_site("https://www.SHOP.example.com/x", KEY)
    assert not brief.same_site("https://other.example.org/", KEY)


def test_public_address_is_allowed():
    assert brief._public("shop.example.com", resolver(PUBLIC))


@pytest.mark.parametrize("ip", ["127.0.0.1", "10.1.2.3", "192.168.0.5", "169.254.169.254", "::1"])
def test_private_addresses_are_refused(ip):
    assert not brief._public("x.example.com", resolver(ip))


def test_one_private_address_among_public_ones_is_refused():
    def mixed(host, port):
        return [(2, 1, 6, "", (PUBLIC, 0)), (2, 1, 6, "", ("10.0.0.1", 0))]
    assert not brief._public("x.example.com", mixed)


def test_failed_lookup_is_refused():
    def broken(host, port):
        raise OSError("no such host")
    assert not brief._public("x.example.com", broken)


# ---- Fetcher.get -------------------------------------------------------------------------------


def test_fetcher_reads_a_normal_page():
    f = fetcher(lambda r: html("<html><title>Hi</title></html>"))
    url, text = f.get(BASE, KEY)
    assert url == BASE and "<title>Hi</title>" in text


def test_fetcher_follows_a_redirect_within_the_site():
    def handler(request):
        if request.url.path == "/":
            return httpx.Response(301, headers={"location": "/home"})
        return html("<p>home</p>")
    url, text = fetcher(handler).get(BASE, KEY)
    assert url == "https://shop.example.com/home" and "home" in text


def test_fetcher_blocks_a_redirect_to_another_site():
    f = fetcher(lambda r: httpx.Response(302, headers={"location": "https://other.example.org/"}))
    with pytest.raises(Blocked):
        f.get(BASE, KEY)


def test_fetcher_blocks_too_many_redirects():
    f = fetcher(lambda r: httpx.Response(302, headers={"location": "/loop"}))
    with pytest.raises(Blocked, match="too many redirects"):
        f.get(BASE, KEY)
    assert f.requests == brief.MAX_REDIRECTS + 1


def test_fetcher_blocks_other_ports():
    f = fetcher(lambda r: html("x"))
    with pytest.raises(Blocked, match="port"):
        f.get("https://shop.example.com:8443/", KEY)


def test_fetcher_blocks_a_page_that_is_not_html():
    f = fetcher(lambda r: httpx.Response(200, text="{}", headers={"content-type": "application/json"}))
    with pytest.raises(Blocked, match="not a web page"):
        f.get(BASE, KEY)


def test_fetcher_allows_plain_text_when_html_is_not_required():
    f = fetcher(lambda r: httpx.Response(200, text="hello", headers={"content-type": "text/plain"}))
    assert f.get(BASE, KEY, html_only=False)[1] == "hello"


def test_fetcher_cuts_a_big_body(monkeypatch):
    monkeypatch.setattr(brief, "MAX_BYTES", 100)
    f = fetcher(lambda r: html("a" * 5000))
    assert len(f.get(BASE, KEY)[1]) == 100


def test_fetcher_refuses_a_private_host_before_any_request():
    calls = []

    def handler(request):
        calls.append(request)
        return html("x")
    with pytest.raises(Blocked, match="not public"):
        fetcher(handler, ip="10.0.0.1").get(BASE, KEY)
    assert calls == []


def test_fetcher_blocks_a_non_web_address():
    with pytest.raises(Blocked):
        fetcher(lambda r: html("x")).get("ftp://shop.example.com/", KEY)


# ---- robots.txt --------------------------------------------------------------------------------


def test_missing_robots_allows_everything():
    robots = brief.read_robots(fetcher(lambda r: httpx.Response(404)), BASE, KEY)
    assert robots.can_fetch(brief.ROBOTS_AGENT, BASE + "anything")


def test_broken_robots_allows_nothing():
    robots = brief.read_robots(fetcher(lambda r: httpx.Response(500)), BASE, KEY)
    assert not robots.can_fetch(brief.ROBOTS_AGENT, BASE)


def test_robots_rules_are_followed():
    text = "User-agent: *\nDisallow: /private"
    robots = brief.read_robots(fetcher(lambda r: httpx.Response(200, text=text, headers={"content-type": "text/plain"})), BASE, KEY)
    assert not robots.can_fetch(brief.ROBOTS_AGENT, BASE + "private/x")
    assert robots.can_fetch(brief.ROBOTS_AGENT, BASE)


# ---- reading and picking pages ---------------------------------------------------------------


HOME = """<html><head><title> Example  Shop </title><meta name="description" content="Nice things"></head>
<body><h1>Welcome</h1>
<a href="/contact-us">Contact</a> <a href="/about">About us</a> <a href="/our-services">Services</a>
<a href="/pricing">Pricing</a> <a href="/shop">Shop</a> <a href="https://other.example.org/about">Elsewhere</a>
<a href="mailto:info@shop.example.com">Mail</a> <a href="#top">Top</a></body></html>"""


def test_read_page_gets_title_description_and_links():
    p = page(BASE, "home", HOME)
    assert p.title == "Example Shop" and p.description == "Nice things" and p.headings == ["Welcome"]
    assert ("https://shop.example.com/about", "About us") in p.links
    assert all(not href.startswith("#") for href, _ in p.links)


def test_pick_pages_takes_one_per_kind_in_order_and_stays_on_site():
    picked = brief.pick_pages(page(BASE, "home", HOME), KEY)
    assert picked == [("https://shop.example.com/contact-us", "contact"), ("https://shop.example.com/about", "about"),
                      ("https://shop.example.com/our-services", "services"), ("https://shop.example.com/pricing", "pricing")]
    assert len(picked) <= brief.MAX_PAGES - 1
    assert [k for _, k in picked] == [k for k, _ in brief.PAGE_KINDS if k in {x for _, x in picked}]


def test_pick_pages_matches_whole_words_only():
    home = page(BASE, "home", '<a href="/workshops">Workshops</a>')
    assert brief.pick_pages(home, KEY) == []


def test_pick_pages_respects_the_limit():
    assert len(brief.pick_pages(page(BASE, "home", HOME), KEY, limit=2)) == 2


# ---- built with ------------------------------------------------------------------------------


@pytest.mark.parametrize("markup, tool", [
    ('<link href="/wp-content/themes/x.css">', "WordPress"),
    ('<script src="https://cdn.shopify.com/s/x.js"></script>', "Shopify"),
    ('<script src="/_next/static/chunks/a.js"></script>', "Next.js"),
])
def test_built_with_finds_signs(markup, tool):
    pages = [page(BASE, "home", "<p>plain</p>"), page(BASE + "about", "about", markup), page(BASE + "x", "pricing", markup)]
    assert brief.built_with(pages) == [(tool, BASE + "about")]


def test_built_with_plain_html_gives_nothing():
    assert brief.built_with([page(BASE, "home", "<p>plain</p>")]) == []


# ---- contact route ---------------------------------------------------------------------------


def contact_page(extra: str = "", form: bool = False) -> brief.Page:
    body = extra + ('<form><textarea></textarea></form>' if form else "")
    return page(BASE + "contact", "contact", f"<html><body>{body}</body></html>")


def test_role_mailbox_on_own_domain_wins():
    pages = [page(BASE, "home", "<p>x</p>"), contact_page('<a href="mailto:hello@shop.example.com">m</a>', form=True)]
    assert brief.contact_route(pages, KEY) == {"kind": "email", "value": "hello@shop.example.com", "url": BASE + "contact"}


def test_personal_address_is_never_returned():
    got = brief.contact_route([contact_page('<a href="mailto:jane@shop.example.com">m</a>')], KEY)
    assert got == {"kind": "page", "value": "Contact page", "url": BASE + "contact"}


def test_address_at_another_domain_is_ignored():
    got = brief.contact_route([contact_page('<a href="mailto:info@other.example.org">m</a>')], KEY)
    assert got["kind"] == "page"


def test_contact_page_with_a_form_gives_form():
    assert brief.contact_route([contact_page(form=True)], KEY)["kind"] == "form"


def test_contact_page_without_a_form_gives_page():
    assert brief.contact_route([contact_page()], KEY)["kind"] == "page"


def test_social_page_is_the_last_resort():
    home = page(BASE, "home", '<a href="https://www.linkedin.com/company/example-co">in</a>')
    got = brief.contact_route([home], KEY)
    assert got["kind"] == "social" and got["url"] == "https://www.linkedin.com/company/example-co"


def test_no_route_gives_none():
    assert brief.contact_route([page(BASE, "home", "<p>nothing</p>")], KEY) is None


# ---- pagespeed -------------------------------------------------------------------------------


def test_pagespeed_without_a_key_sends_nothing():
    def handler(request):
        raise AssertionError("no request expected")
    client = httpx.Client(transport=httpx.MockTransport(handler))
    assert brief.pagespeed(client, BASE, None, 30) is None
    assert brief.pagespeed(client, BASE, "", 30) is None


def test_pagespeed_gives_scores_out_of_100():
    body = {"lighthouseResult": {"categories": {"performance": {"score": 0.42}, "seo": {"score": 0.9}}}}
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=body)))
    got = brief.pagespeed(client, BASE, "k", 30)
    assert got["performance"] == 42 and got["seo"] == 90 and got["url"].startswith(brief.PAGESPEED_REPORT)


def test_pagespeed_quota_error_gives_none():
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(429)))
    assert brief.pagespeed(client, BASE, "k", 30) is None


# ---- the model's lines -----------------------------------------------------------------------


class FakeChain:
    def __init__(self, answer):
        self.answer, self.used, self.bad = answer, False, []

    def available(self, tried):
        return not self.used

    def complete(self, system, user, exclude):
        self.used = True
        text = self.answer if isinstance(self.answer, str) else json.dumps(self.answer)
        return text, SimpleNamespace(name="fake", label="Fake")

    def report_bad_answer(self, provider):
        self.bad.append(provider.name)


PAGES = [page(BASE, "home", "<p>Cakes</p>"), page(BASE + "about", "about", "<p>About</p>")]


def test_no_chain_gives_no_lines():
    assert brief.model_lines(None, "need a site", PAGES) == []


def test_good_model_lines_get_page_urls_and_labels():
    answer = {"sells": {"text": "Cakes and bread", "page": "1"}, "customers": {"text": "Local families", "page": "2"},
              "problems": [{"text": "No online ordering", "page": "1"}]}
    lines = brief.model_lines(FakeChain(answer), "need a shop", PAGES)
    assert lines == [{"label": "Sells", "text": "Cakes and bread", "url": BASE},
                     {"label": "Customers", "text": "Local families", "url": BASE + "about"},
                     {"label": "Problem", "text": "No online ordering", "url": BASE}]


def test_model_lines_with_bad_page_email_or_link_are_dropped():
    answer = {"sells": {"text": "Cakes", "page": "9"}, "customers": {"text": "Write to a@example.com", "page": "1"},
              "problems": [{"text": "See https://example.com/x", "page": "1"}, {"text": "Slow booking", "page": "2"}]}
    lines = brief.model_lines(FakeChain(answer), "x", PAGES)
    assert lines == [{"label": "Problem", "text": "Slow booking", "url": BASE + "about"}]


def test_unreadable_model_answer_is_reported_and_gives_no_lines():
    chain = FakeChain("not json at all")
    assert brief.model_lines(chain, "x", PAGES) == []
    assert chain.bad == ["fake"]


# ---- make_brief ------------------------------------------------------------------------------


def site(request: httpx.Request) -> httpx.Response:
    path = request.url.path
    if path == "/robots.txt":
        return httpx.Response(404)
    if path == "/":
        return html('<html><body><script src="/_next/static/a.js"></script><a href="/contact">Contact</a></body></html>')
    if path == "/contact":
        return html('<a href="mailto:info@shop.example.com">Mail</a><form><textarea></textarea></form>')
    return httpx.Response(404)


def run(handler, resolve=None):
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return brief.make_brief(client, BASE, "need a site", None, resolve=resolve or resolver(PUBLIC), pagespeed_key="")


def test_make_brief_reads_a_small_site():
    result = run(site)
    assert result["host"] == KEY and result["stopped"] is None
    assert result["pages"] == [BASE, BASE + "contact"]
    assert result["contact"]["kind"] == "email"
    labels = [line["label"] for line in result["lines"]]
    assert "Contact" in labels and "Built with" in labels
    assert result["speed"] is None


def test_make_brief_stops_when_robots_disallows_everything():
    def handler(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /", headers={"content-type": "text/plain"})
        return site(request)
    result = run(handler)
    assert result["stopped"] == "robots" and result["pages"] == []


def test_make_brief_stops_for_a_private_host():
    assert run(site, resolve=resolver("10.0.0.1"))["stopped"] == "not_allowed"


def test_make_brief_stops_when_the_home_page_goes_to_another_site():
    def handler(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(302, headers={"location": "https://other.example.org/"})
    assert run(handler)["stopped"] == "not_allowed"


def test_make_brief_stops_when_the_site_is_unreachable():
    def handler(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        raise httpx.ConnectError("down")
    assert run(handler)["stopped"] == "unreachable"


def test_a_site_that_does_not_answer_is_unreachable():
    def handler(request):
        raise httpx.ConnectError("down")
    assert run(handler)["stopped"] == "unreachable"


def test_a_robots_file_sent_to_another_site_allows_nothing():
    def handler(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(302, headers={"location": "https://other.example.org/robots.txt"})
        return httpx.Response(200, html="<html><body>Home</body></html>")
    assert run(handler)["stopped"] == "robots"
