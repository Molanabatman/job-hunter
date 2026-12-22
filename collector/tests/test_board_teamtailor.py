"""Teamtailor board client: parsing and slug finding (fixture is made up, in the live feed's shape).
No network: list_jobs runs against an httpx mock transport."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
from defusedxml import ElementTree as ET

from collector.sources.base import BoardClient, FetchContext
from collector.sources.boards import teamtailor
from collector.text import html_to_text
from collector.sources.boards.teamtailor import (
    CLIENT,
    PER_PAGE,
    TeamtailorClient,
    board_host,
    board_slugs_in,
    country_to_code,
    fill_description,
    job_id_of,
    location_text,
    parse_feed,
    remote_flag,
    workplace_of,
)

FIXTURES = Path(__file__).parent / "fixtures"
SLUG = "brightfjord"

HEAD = '<?xml version="1.0" encoding="UTF-8"?>\n<rss version="2.0" xmlns:tt="https://teamtailor.com/locations">\n  <channel>\n'
CHANNEL = (
    "    <title>Brightfjord Analytics</title>\n    <description>Current job openings</description>\n"
    "    <link>https://brightfjord.teamtailor.com/jobs</link>\n"
)
TAIL = "  </channel>\n</rss>\n"


def load() -> bytes:
    return (FIXTURES / "teamtailor_feed.xml").read_bytes()


def parsed(company="Brightfjord Analytics AB"):
    return parse_feed(load(), SLUG, company)


def filled(company="Brightfjord Analytics AB"):
    """Parsed jobs with descriptions filled in, as the pipeline sees them after details."""
    return [fill_description(j) for j in parsed(company)]


def raw_descriptions():
    """Each fixture item's description HTML, by guid."""
    root = ET.fromstring(load())
    return {i.findtext("guid").strip(): i.findtext("description") for i in root.iter("item")}


def by_id(jobs):
    return {j.extra["job_id"]: j for j in jobs}


def feed(items: str, channel: str = CHANNEL) -> str:
    return HEAD + channel + items + TAIL


def item(
    title="Backend Developer",
    link="https://brightfjord.teamtailor.com/jobs/7000001-backend-developer",
    guid="0b1c2d3e-4f5a-4b6c-8d7e-9f0a1b2c3d4e",
    status="fully",
    pub="Fri, 18 Dec 2026 10:07:01 +0100",
    locations="",
    extra="",
) -> str:
    parts = ["    <item>"]
    if title is not None:
        parts.append(f"      <title>{title}</title>")
    parts.append("      <description>&lt;p&gt;Made-up text.&lt;/p&gt;</description>")
    if pub is not None:
        parts.append(f"      <pubDate>{pub}</pubDate>")
    if link is not None:
        parts.append(f"      <link>{link}</link>")
    if status is not None:
        parts.append(f"      <remoteStatus>{status}</remoteStatus>")
    if guid is not None:
        parts.append(f"      <guid>{guid}</guid>")
    parts.append(extra)
    parts.append(f"      <tt:locations>{locations}</tt:locations>")
    parts.append("      <tt:department/>\n      <tt:role/>\n    </item>\n")
    return "\n".join(parts)


def loc(name="", city="", country="") -> str:
    return (
        f"<tt:location><tt:name>{name}</tt:name><tt:address/><tt:zip/>"
        f"<tt:city>{city}</tt:city><tt:country>{country}</tt:country></tt:location>"
    )


def make_ctx(handler):
    now = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)
    client = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True)
    return FetchContext(client, now, now - timedelta(hours=48), None, 30.0)


# ---- parsing ---------------------------------------------------------------


def test_client_is_exported_and_follows_the_interface():
    assert CLIENT is TeamtailorClient and issubclass(CLIENT, BoardClient)
    assert CLIENT.ats == "teamtailor"
    assert teamtailor.CLIENT is CLIENT


def test_every_item_becomes_a_job_in_feed_order():
    jobs = parsed()
    assert [j.title for j in jobs] == [
        "Senior Python Developer",
        "Customer Success Manager | Nordics",
        "Warehouse Team Lead & Trainer",        # entity decoded
        "Data Analyst",
        "Support Engineer (Americas)",
        "Frontend Developer",
        "Marketing Intern",                     # double space collapsed
        "Field Technician",
    ]
    assert len({j.seen_key for j in jobs}) == 8


def test_list_defers_description_conversion():
    html = raw_descriptions()
    for job in parsed():
        assert job.description == "" and job.details_needed is True
        assert job.extra["html"] == html[job.extra["job_id"]]   # kept as raw text for fill_description


def test_fill_description_gives_the_same_text_as_converting_in_the_list():
    html = raw_descriptions()
    for job in filled():
        assert job.description == html_to_text(html[job.extra["job_id"]])   # what the list call used to set
        assert job.description and job.details_needed is False
        assert set(job.extra) == {"ats", "slug", "job_id", "country", "workplace"}


def test_job_details_makes_no_request():
    job = parsed()[0]
    assert TeamtailorClient().job_details(None, job) == fill_description(job)   # no context to call with
    ctx = make_ctx(lambda request: pytest.fail("job_details made a request"))
    assert TeamtailorClient().job_details(ctx, job).description and ctx.requests == 0


def test_fill_description_twice_is_harmless():
    job = fill_description(parsed()[0])
    again = TeamtailorClient().job_details(None, job)
    assert again == job and again.description and again.details_needed is False


def test_an_item_without_a_description_is_kept_with_empty_text():
    xml = feed(item().replace("      <description>&lt;p&gt;Made-up text.&lt;/p&gt;</description>\n", ""))
    job = parse_feed(xml, SLUG, None)[0]
    assert job.extra["html"] == "" and fill_description(job).description == ""


def test_remote_job_fields():
    job = by_id(filled())["3f2b9c41-7d6e-4a8b-9c1d-2e5f6a7b8c01"]
    assert job.source == "ats"
    assert job.source_id == "teamtailor:brightfjord:3f2b9c41-7d6e-4a8b-9c1d-2e5f6a7b8c01"
    assert job.seen_key == "ats:teamtailor:brightfjord:3f2b9c41-7d6e-4a8b-9c1d-2e5f6a7b8c01"
    assert job.url == "https://brightfjord.teamtailor.com/jobs/7012345-senior-python-developer"
    assert job.company == "Brightfjord Analytics AB"
    assert job.location == "Lisbon, Portugal"           # empty name: city, then country
    assert job.posted_at == datetime(2026, 12, 18, 9, 7, 1, tzinfo=timezone.utc)
    assert job.posted_at.tzinfo is not None
    assert job.apply_url is None                        # the feed has no apply link
    assert job.employment_type is None                  # nor an employment type
    assert job.is_remote is True
    assert job.free_text is False and job.details_needed is False
    assert job.extra == {
        "ats": "teamtailor", "slug": SLUG, "job_id": "3f2b9c41-7d6e-4a8b-9c1d-2e5f6a7b8c01",
        "country": "PT", "workplace": "remote",
    }


def test_description_is_plain_text():
    text = by_id(filled())["3f2b9c41-7d6e-4a8b-9c1d-2e5f6a7b8c01"].description
    order = [
        "Brightfjord Analytics builds forecasting tools for small ferry operators & harbour co-ops.",
        "About the role",
        "You will own the booking API",
        "What you'll do",
        "- Design and ship API endpoints in Python",
        "- Keep the nightly sync fast & reliable",
        "Who you are",
        "- 5+ years of Python",
    ]
    positions = [text.index(piece) for piece in order]
    assert positions == sorted(positions)
    assert "jobs@example.com" in text                   # address from the mailto link is kept
    assert "<" not in text and "&amp;" not in text and "&lt;" not in text
    assert "lite-youtube" not in text and "Play: Video" not in text


def test_hybrid_job_in_two_countries():
    job = by_id(parsed())["9a8b7c6d-5e4f-4a3b-8c2d-1e0f9a8b7c02"]
    assert job.location == "Oslo, Norway, Stockholm, Sweden"   # country not repeated after "Oslo, Norway"
    assert job.is_remote is None                        # hybrid: unsure
    assert job.extra["workplace"] == "hybrid"
    assert job.extra["country"] is None                 # two countries: no single code
    assert "Exempelvägen" not in job.location and "111 22" not in job.location   # no street or zip


def test_onsite_job_with_named_location():
    job = by_id(parsed())["c1d2e3f4-a5b6-4c7d-8e9f-0a1b2c3d4e03"]
    assert job.location == "Gothenburg Hub, Sweden"     # name wins over city
    assert job.is_remote is False
    assert job.extra["workplace"] == "onsite"
    assert job.extra["country"] == "SE"


def test_status_none_without_locations():
    job = by_id(parsed())["d4e5f6a7-b8c9-4d0e-9f1a-2b3c4d5e6f04"]
    assert job.location is None
    assert job.is_remote is None
    assert job.extra["workplace"] is None               # "none" means not set
    assert job.extra["country"] is None


def test_remote_in_several_countries_on_a_custom_domain():
    job = by_id(parsed())["e5f6a7b8-c9d0-4e1f-8a2b-3c4d5e6f7a05"]
    assert job.url == "https://careers.example.com/jobs/7012999-support-engineer-americas"
    assert job.location == "Canada, Remote within Texas, United States, Mexico City, Mexico"
    assert job.is_remote is True
    assert job.extra["workplace"] == "remote"
    assert job.extra["country"] is None                 # CA, US and MX
    assert job.posted_at == datetime(2026, 12, 18, 21, 8, 55, tzinfo=timezone.utc)   # -0500 to UTC


def test_several_locations_in_one_country():
    job = by_id(parsed())["f6a7b8c9-d0e1-4f2a-9b3c-4d5e6f7a8b06"]
    assert job.location == "Toronto, Canada, Vancouver, Canada"
    assert job.extra["country"] == "CA"


def test_remote_location_counts_only_when_status_is_not_set():
    job = by_id(parsed())["a7b8c9d0-e1f2-4a3b-8c4d-5e6f7a8b9c07"]
    assert job.location == "Remote, Germany"
    assert job.is_remote is True                        # location says remote, status "none"
    assert job.extra["workplace"] is None               # the extra comes from the status only
    assert job.extra["country"] == "DE"


def test_unknown_country_name_gives_no_code():
    job = by_id(parsed())["b8c9d0e1-f2a3-4b4c-9d5e-6f7a8b9c0d08"]
    assert job.location == "Port Example, Freedonia"
    assert job.extra["country"] is None


def test_company_fallbacks():
    jobs = parse_feed(load(), SLUG, None)
    companies = {j.extra["job_id"]: j.company for j in jobs}
    assert companies["9a8b7c6d-5e4f-4a3b-8c2d-1e0f9a8b7c02"] == "Brightfjord Nordic"   # item's company_name
    assert companies["3f2b9c41-7d6e-4a8b-9c1d-2e5f6a7b8c01"] == "Brightfjord Analytics"  # channel title
    assert {j.company for j in parse_feed(load(), SLUG, "Given Name")} == {"Given Name"}
    untitled = feed(item(), channel="    <title> </title>\n")
    assert parse_feed(untitled, SLUG, "")[0].company == SLUG


@pytest.mark.parametrize(
    "status, workplace, flag",
    [
        ("fully", "remote", True),
        ("hybrid", "hybrid", None),
        ("onsite", "onsite", False),
        ("none", None, None),
        ("temporary", None, None),
        ("", None, None),
        (None, None, None),
        (" Fully ", "remote", True),
        ("on-site", "onsite", False),
        ("remote", "remote", True),
        ("something-new", None, None),
    ],
)
def test_remote_status_values(status, workplace, flag):
    assert workplace_of(status) == workplace
    assert remote_flag(workplace_of(status), "Stockholm, Sweden") is flag


def test_remote_flag_location_fallback():
    assert remote_flag(None, "Remote within Texas, United States") is True
    assert remote_flag("hybrid", "Remote, Germany") is None        # the status wins
    assert remote_flag("onsite", "Remote, Germany") is False
    assert remote_flag(None, "Non-remote, Berlin") is None
    assert remote_flag(None, "Remotely-located office") is None
    assert remote_flag(None, None) is None


@pytest.mark.parametrize(
    "name, code",
    [
        ("Sweden", "SE"),
        ("United States", "US"),
        ("United States of America", "US"),
        ("U.S.A.", "US"),
        ("united  kingdom", "GB"),
        ("UK", "GB"),
        ("South Korea", "KR"),
        ("Korea, Republic of", "KR"),
        ("Vietnam", "VN"),
        ("Türkiye", "TR"),
        ("Pakistan", "PK"),
        ("de", "DE"),                       # already a code in the table
        ("Freedonia", None),
        ("Korea", None),                    # ambiguous: not guessed
        ("XX", None),
        ("", None),
        (None, None),
    ],
)
def test_country_to_code(name, code):
    assert country_to_code(name) == code


def _locs(*entries):
    root = ET.fromstring(feed(item(locations="".join(loc(*e) for e in entries))))
    return teamtailor._locations(root.find("channel/item"))


def test_location_text_names_the_country_once():
    assert location_text(_locs(("Oslo, Norway", "Oslo", "Norway"))) == "Oslo, Norway"
    assert location_text(_locs(("Remote (Norway)", "", "Norway"))) == "Remote (Norway)"
    assert location_text(_locs(("Remote - Norway", "", "Norway"))) == "Remote - Norway"
    assert location_text(_locs(("Remote within United States", "", "United States"))) == "Remote within United States"
    assert location_text(_locs(("", "Mexico City", "Mexico"))) == "Mexico City, Mexico"
    assert location_text(_locs(("", "Singapore", "Singapore"))) == "Singapore"
    assert location_text(_locs(("Indiana Office", "", "India"))) == "Indiana Office, India"
    assert location_text(_locs(("", "", "Sweden"))) == "Sweden"
    assert location_text(_locs(("Head Office", "", ""))) == "Head Office"
    assert location_text(_locs(("", "", ""))) is None
    assert location_text(_locs()) is None


def test_odd_and_malformed_items():
    items = "".join([
        item(guid="11111111-aaaa-4aaa-8aaa-111111111111"),                      # fine
        item(title=None, guid="22222222-aaaa-4aaa-8aaa-222222222222"),          # no title: skipped
        item(title=" ", guid="33333333-aaaa-4aaa-8aaa-333333333333"),           # blank title: skipped
        item(guid=None, link="https://brightfjord.teamtailor.com/jobs/7000444-x"),  # id from the link
        item(guid=None, link="https://brightfjord.teamtailor.com/careers"),     # no id at all: skipped
        item(link=None, guid="55555555-aaaa-4aaa-8aaa-555555555555"),          # no link: skipped
        item(link="/jobs/7000666-relative", guid="66666666-aaaa-4aaa-8aaa-666666666666"),  # not a URL: skipped
        item(guid="11111111-aaaa-4aaa-8aaa-111111111111", title="Repeat"),     # repeated id: skipped
        item(guid="77777777-aaaa-4aaa-8aaa-777777777777", pub="not a date", status=None,
             locations=loc(city="Lahore", country="Pakistan")),
        item(guid="88888888-aaaa-4aaa-8aaa-888888888888", pub=None,
             locations=loc(name="Anywhere") + loc(country="Spain") + loc(name="Anywhere")),
        "    <item><title>Junk</title></item>\n",                                 # nothing else: skipped
        "    <entry><title>Not an item</title></entry>\n",
    ])
    jobs = parse_feed(feed(items), SLUG, None)
    assert [j.extra["job_id"] for j in jobs] == [
        "11111111-aaaa-4aaa-8aaa-111111111111", "7000444",
        "77777777-aaaa-4aaa-8aaa-777777777777", "88888888-aaaa-4aaa-8aaa-888888888888",
    ]
    no_status = jobs[2]
    assert no_status.posted_at is None                  # unreadable date
    assert no_status.extra["workplace"] is None and no_status.is_remote is None
    assert no_status.location == "Lahore, Pakistan" and no_status.extra["country"] == "PK"
    mixed = jobs[3]
    assert mixed.posted_at is None                      # no pubDate
    assert mixed.location == "Anywhere, Spain"          # repeated location dropped
    assert mixed.extra["country"] == "ES"               # locations without a country do not count


def test_job_id_rules():
    link = "https://acme.teamtailor.com/jobs/8123456-senior-designer"
    assert job_id_of("5d4c3b2a-1f0e-4d9c-8b7a-6f5e4d3c2b1a", link) == "5d4c3b2a-1f0e-4d9c-8b7a-6f5e4d3c2b1a"
    assert job_id_of(" 5d4c3b2a ", link) == "5d4c3b2a"
    assert job_id_of("https://acme.teamtailor.com/jobs/8123456-senior-designer", "") == "8123456"
    assert job_id_of("https://acme.teamtailor.com/jobs/8123456", "") == "8123456"
    assert job_id_of(None, link) == "8123456"
    assert job_id_of("", "https://careers.example.com/jobs/8123456?utm_source=x") == "8123456"
    assert job_id_of(None, "https://acme.teamtailor.com/jobs/") is None
    assert job_id_of(None, "https://acme.teamtailor.com/jobs/8123x-odd") is None


def test_empty_board_is_an_empty_list():
    assert parse_feed(feed(""), SLUG, None) == []      # the live shape: channel, no items


@pytest.mark.parametrize(
    "payload",
    [
        "<!DOCTYPE html>\n<html><head><title>Teamtailor - 404</title></head><body><h1>Oops! 404.</h1></body></html>",
        "<html><body><p>Not found</p></body></html>",
        '{"error": "not found"}',
        "",
        b"   ",
        None,
        ["<rss/>"],
        '<?xml version="1.0"?><rss version="2.0"></rss>',                       # no channel
        '<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom"><title>x</title></feed>',
        '<?xml version="1.0"?><!DOCTYPE rss [<!ENTITY a "aaaa">]><rss><channel><title>&a;</title></channel></rss>',
    ],
)
def test_non_feed_payloads_raise(payload):
    with pytest.raises(ValueError):
        parse_feed(payload, SLUG, None)


# ---- fetching (mock transport, no network) ---------------------------------


def test_list_jobs_makes_one_request_for_the_whole_board():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=load(), headers={"Content-Type": "application/rss+xml; charset=utf-8"})

    ctx = make_ctx(handler)
    jobs = TeamtailorClient().list_jobs(ctx, SLUG, None)
    assert len(jobs) == 8
    assert ctx.requests == 1 and len(seen) == 1
    assert str(seen[0].url) == f"https://brightfjord.teamtailor.com/jobs.rss?per_page={PER_PAGE}"
    assert "rss" in seen[0].headers["Accept"]
    assert all(j.details_needed is True and j.description == "" for j in jobs)
    assert all(TeamtailorClient().job_details(ctx, j).description for j in jobs)
    assert ctx.requests == 1                            # the descriptions needed no request
    assert by_id(jobs)["c1d2e3f4-a5b6-4c7d-8e9f-0a1b2c3d4e03"].location == "Gothenburg Hub, Sweden"  # UTF-8 kept


def test_list_jobs_north_america_board():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=feed(item()).encode("utf-8"))

    ctx = make_ctx(handler)
    jobs = TeamtailorClient().list_jobs(ctx, "acme.na", "Acme")
    assert [r.url.host for r in seen] == ["acme.na.teamtailor.com"]
    assert jobs[0].source_id == "teamtailor:acme.na:0b1c2d3e-4f5a-4b6c-8d7e-9f0a1b2c3d4e"
    assert jobs[0].extra["slug"] == "acme.na"


def test_list_jobs_404_propagates():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(404, text="<!DOCTYPE html><html><body>Oops! 404.</body></html>",
                              headers={"Content-Type": "text/html; charset=utf-8"})

    ctx = make_ctx(handler)
    with pytest.raises(httpx.HTTPStatusError) as caught:
        TeamtailorClient().list_jobs(ctx, "gone-company", None)
    assert caught.value.response.status_code == 404
    assert ctx.requests == 1 and [r.url.host for r in seen] == ["gone-company.teamtailor.com"]   # no retry on .na


def test_list_jobs_html_page_with_200_is_a_failure_not_zero_jobs():
    ctx = make_ctx(lambda request: httpx.Response(200, text="<!DOCTYPE html><html><body>Jobs</body></html>"))
    with pytest.raises(ValueError):
        TeamtailorClient().list_jobs(ctx, SLUG, None)


def test_list_jobs_empty_board():
    ctx = make_ctx(lambda request: httpx.Response(200, content=feed("").encode("utf-8")))
    assert TeamtailorClient().list_jobs(ctx, SLUG, None) == []
    assert ctx.requests == 1


@pytest.mark.parametrize(
    "slug",
    ["", " ", "evil.example#", "evil.example/x?", "a/b", "acme.eu", "acme.na.extra", "-acme", "acme-",
     "acme_co", "user@acme", "a" * 64, None],
)
def test_bad_slugs_never_reach_the_network(slug):
    seen = []
    ctx = make_ctx(lambda request: seen.append(request) or httpx.Response(200, content=feed("").encode()))
    with pytest.raises(ValueError):
        TeamtailorClient().list_jobs(ctx, slug, None)
    assert seen == [] and ctx.requests == 0


def test_board_host():
    assert board_host("acme") == "acme.teamtailor.com"
    assert board_host("Acme-1700000001") == "acme-1700000001.teamtailor.com"
    assert board_host("acme.na") == "acme.na.teamtailor.com"
    assert board_host(" ACME.NA ") == "acme.na.teamtailor.com"


# ---- board_slugs_in --------------------------------------------------------


@pytest.mark.parametrize(
    "text, expected",
    [
        ("Apply at https://acme.teamtailor.com/jobs/8123456-senior-designer", {"acme"}),
        ("https://acme.teamtailor.com", {"acme"}),
        ("see acme.teamtailor.com/jobs for more", {"acme"}),                  # no scheme
        ("HTTPS://ACME.TEAMTAILOR.COM/jobs", {"acme"}),                       # lower-cased
        ("https://acme-1700000001.teamtailor.com/jobs/123", {"acme-1700000001"}),
        ("https://career.teamtailor.com/jobs/1234567-designer", {"career"}),   # Teamtailor's own board
        ("https://bixco.na.teamtailor.com/jobs/7001-product-manager", {"bixco.na"}),  # North America region
        ("(https://acme.teamtailor.com).", {"acme"}),                          # punctuation after the link
        ("Jobs: acme.teamtailor.com.", {"acme"}),                              # sentence-ending dot
        ('<a href="https://acme.teamtailor.com/jobs?x=1&amp;y=2">jobs</a>', {"acme"}),
        ("https://one.teamtailor.com/jobs and two.teamtailor.com, one.teamtailor.com/x", {"one", "two"}),
        ("acme.teamtailor.com\nACME.teamtailor.com/jobs", {"acme"}),
    ],
)
def test_slugs_found_in_links(text, expected):
    assert board_slugs_in(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "",
        "We hire with Teamtailor, see teamtailor.com",
        "https://www.teamtailor.com/en/pricing",
        "https://app.teamtailor.com/companies/abc/jobs",
        "https://api.teamtailor.com/v1/jobs",
        "https://docs.teamtailor.com/ and https://support.teamtailor.com/en/articles/1",
        "https://partner.teamtailor.com/job_boards/direct_apply",
        "https://na.teamtailor.com/jobs",
        "Mail comes from acme.na.teamtailor-mail.com only",                   # mail host, not a board
        "write to @acme.teamtailor.com",                                      # email-style domain, not a link
        "https://acme.teamtailor.com.evil.example/jobs",                       # host glued to a longer name
        "https://acme.teamtailor.community/jobs",
        "https://evilteamtailor.com/acme",
        "https://foo.acme.teamtailor.com/jobs",                                # not a board host form
        "https://acme.eu.teamtailor.com/jobs",                                 # unverified region form
        "https://careers.example.com/jobs/8123456-designer",                   # custom domain: not knowable
        "https://boards.greenhouse.io/acme and https://jobs.lever.co/acme",
        "acme teamtailor com",
    ],
)
def test_no_slug_when_there_is_no_board_link(text):
    assert board_slugs_in(text) == set()


def test_none_like_text_is_safe():
    assert board_slugs_in(None) == set()          # type: ignore[arg-type]
    assert TeamtailorClient().board_slugs_in("https://acme.teamtailor.com/jobs") == {"acme"}
