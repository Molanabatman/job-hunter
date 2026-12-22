"""Places: country codes, and whether a stated region or time-zone range includes Pakistan."""

from __future__ import annotations

import pytest

from collector.geo import country_to_code, pakistan_in_region, utc_ranges


@pytest.mark.parametrize("name, code", [
    ("United States", "US"), ("usa", "US"), ("U.S.A.", "US"), ("Türkiye", "TR"), ("Pakistan", "PK"),
    ("gb", "GB"), ("Atlantis", None), ("European Union", None), ("", None), (None, None), (5, None),
])
def test_country_names_become_codes_without_guessing(name, code):
    assert country_to_code(name) == code


@pytest.mark.parametrize("text", [
    "Remote - APAC", "Asia Pacific", "Asia-Pacific", "Remote (Asia)", "South Asia", "Pakistan",
    "India, Pakistan, Philippines, Poland", "Europe, Middle East, Africa, Asia Pacific",
    "Worldwide", "Anywhere in the World (Poland)", "Global, Hong Kong, Singapore", "Remote, international",
    "UTC+5", "GMT +5", "UTC+1 to UTC+6", "UTC+3 – UTC+8", "between GMT+2 and GMT+8", "CET to IST",
    "within 4 hours of CET", "UTC ± 6 hours", "CET +/- 4h",
])
def test_regions_and_time_zone_ranges_that_take_pakistan_in(text):
    assert pakistan_in_region(text) is True


@pytest.mark.parametrize("text", [
    "Remote, USA", "United States", "US only", "U.S.", "Remote - UK", "London, ENG, UK", "Canada, United States",
    "Europe", "EU time zones", "EMEA", "MENA", "LATAM", "Remote (Latin America)", "North America", "Americas",
    "Southeast Asia", "South-East Asia", "East Asia", "Central Asia", "SEA",
    "Bengaluru, Karnataka, India", "Türkiye", "United Arab Emirates",
    "UTC+5:30", "GMT-5 to GMT+3", "UTC-8 through UTC+2", "UTC+2 - UTC+4", "PST to EST", "CET +/- 3 hours",
    "within 2 hours of EST",
])
def test_regions_and_ranges_that_leave_pakistan_out(text):
    assert pakistan_in_region(text) is False


@pytest.mark.parametrize("text", [
    "", "   ", None, 12, "Remote", "Remote job", "Home based", "EST hours", "Springfield",
    "help us build the sea of tools",     # "us" and "sea" as plain words are not places
    "Lahore",                              # cities are the rules' job (pakistan_words), not this module's
])
def test_texts_that_name_no_known_place_are_left_open(text):
    assert pakistan_in_region(text) is None


def test_ranges_are_read_in_hours_from_utc():
    assert utc_ranges("UTC-8 through UTC+2") == [(-8, 2)]
    assert utc_ranges("UTC+5:30") == [(5.5, 5.5)]
    assert utc_ranges("within 3 hours of CET") == [(-2, 4)]
    assert utc_ranges("PST to EST, or UTC+1") == [(-8, -5), (1, 1)]
    assert utc_ranges("UTC+25") == []                              # not a real offset
    assert utc_ranges("no zones here") == []
