"""Places: country names and codes, and whether a remote job's stated region or
time-zone range takes in Pakistan.

Job posts state where a remote hire may live in a few words: "Remote - APAC",
"US only", "UTC+1 to UTC+6", "within 4 hours of CET". pakistan_in_region reads such
a text and says True (Pakistan is inside), False (it names places, none of them
Pakistan's) or None (it does not say). It never guesses: a text it cannot read is None,
and the AI model step gets to read the whole post.
"""

from __future__ import annotations

import re
from typing import Any

PAKISTAN_UTC_OFFSET = 5.0

# English country names to ISO 3166-1 alpha-2 codes.
# Names not listed give None: no guessing.
_COUNTRIES: dict[str, tuple[str, ...]] = {
    "AE": ("United Arab Emirates", "UAE"),
    "AR": ("Argentina",),
    "AT": ("Austria",),
    "AU": ("Australia",),
    "BD": ("Bangladesh",),
    "BE": ("Belgium",),
    "BG": ("Bulgaria",),
    "BR": ("Brazil",),
    "CA": ("Canada",),
    "CH": ("Switzerland",),
    "CL": ("Chile",),
    "CN": ("China",),
    "CO": ("Colombia",),
    "CR": ("Costa Rica",),
    "CY": ("Cyprus",),
    "CZ": ("Czech Republic", "Czechia"),
    "DE": ("Germany",),
    "DK": ("Denmark",),
    "EE": ("Estonia",),
    "EG": ("Egypt",),
    "ES": ("Spain",),
    "FI": ("Finland",),
    "FR": ("France",),
    "GB": ("United Kingdom", "UK", "Great Britain", "England", "Scotland", "Wales", "Northern Ireland"),
    "GR": ("Greece",),
    "HK": ("Hong Kong",),
    "HR": ("Croatia",),
    "HU": ("Hungary",),
    "ID": ("Indonesia",),
    "IE": ("Ireland",),
    "IL": ("Israel",),
    "IN": ("India",),
    "IS": ("Iceland",),
    "IT": ("Italy",),
    "JP": ("Japan",),
    "KE": ("Kenya",),
    "KR": ("South Korea", "Korea, Republic of", "Republic of Korea"),
    "LT": ("Lithuania",),
    "LU": ("Luxembourg",),
    "LV": ("Latvia",),
    "MA": ("Morocco",),
    "MT": ("Malta",),
    "MX": ("Mexico",),
    "MY": ("Malaysia",),
    "NG": ("Nigeria",),
    "NL": ("Netherlands", "The Netherlands", "Holland"),
    "NO": ("Norway",),
    "NZ": ("New Zealand",),
    "PE": ("Peru",),
    "PH": ("Philippines", "The Philippines"),
    "PK": ("Pakistan",),
    "PL": ("Poland",),
    "PT": ("Portugal",),
    "QA": ("Qatar",),
    "RO": ("Romania",),
    "RS": ("Serbia",),
    "RU": ("Russia", "Russian Federation"),
    "SA": ("Saudi Arabia",),
    "SE": ("Sweden",),
    "SG": ("Singapore",),
    "SI": ("Slovenia",),
    "SK": ("Slovakia",),
    "TH": ("Thailand",),
    "TR": ("Turkey", "Türkiye", "Turkiye"),
    "TW": ("Taiwan",),
    "UA": ("Ukraine",),
    "US": ("United States", "United States of America", "USA"),
    "UY": ("Uruguay",),
    "VN": ("Vietnam", "Viet Nam"),
    "ZA": ("South Africa",),
}


def _key(name: str) -> str:
    return " ".join(name.replace(".", "").split()).casefold()


_COUNTRY_CODES = {_key(name): code for code, names in _COUNTRIES.items() for name in names}


def country_to_code(name: Any) -> str | None:
    """An ISO 3166-1 alpha-2 code from a country name in the table (or from a code
    already in it). None for anything else."""
    key = _key(name) if isinstance(name, str) else ""
    if not key:
        return None
    code = _COUNTRY_CODES.get(key)
    if code is None and len(key) == 2 and key.upper() in _COUNTRIES:
        code = key.upper()
    return code


# ---- does a region include Pakistan? ----

def _words(phrases: tuple[str, ...]) -> str:
    return "|".join(r"[\s\-]*".join(re.escape(t) for t in re.split(r"[\s\-]+", p)) for p in
                    sorted(phrases, key=len, reverse=True))


# Regions and words that take Pakistan in.
_INSIDE = re.compile(
    r"(?<![a-z])(?:" + _words((
        "pakistan", "south asia", "southern asia", "asia pacific", "apac", "apj", "apjc", "amea", "menap",
        "worldwide", "world wide", "global", "globally", "anywhere", "any country", "all countries",
        "international",
    )) + r")(?![a-z])"
    # "Asia" alone, but not as the end of a narrower region ("Southeast Asia", "East Asia").
    r"|(?<!south[\s\-]east[\s\-])(?<!southeast[\s\-])(?<!east[\s\-])(?<!central[\s\-])(?<!north[\s\-])"
    r"(?<!northeast[\s\-])(?<![a-z])asia(?![a-z])(?![\s\-]*pacific)",
    re.IGNORECASE,
)
# Regions that leave Pakistan out.
_OUTSIDE_REGIONS = (
    "europe", "european union", "eea", "emea", "mena", "middle east", "gcc", "africa", "nordics", "nordic",
    "scandinavia", "dach", "benelux", "cee", "cis", "balkans", "baltics", "iberia",
    "americas", "north america", "south america", "latin america", "latam", "central america", "caribbean",
    "namer", "noram", "anz", "oceania", "southeast asia", "south east asia", "east asia", "central asia",
    "great britain", "britain", "england", "scotland", "wales", "northern ireland",
)
_OUTSIDE_NAMES = tuple(name for code, names in _COUNTRIES.items() if code != "PK" for name in names if len(name) > 3)
_OUTSIDE = re.compile(
    r"(?<![a-z])(?:" + _words(_OUTSIDE_REGIONS + _OUTSIDE_NAMES) + r")(?![a-z])", re.IGNORECASE)
# Short forms that are also everyday words or letter pairs: upper case only.
_OUTSIDE_SHORT = re.compile(r"(?<![A-Za-z])(?:USA?|U\.S\.A?\.?|UK|U\.K\.|UAE|EU|SEA)(?![A-Za-z])")

# ---- time zones ----

_ZONES = {  # hours from UTC; summer-time names where they differ
    "utc": 0, "gmt": 0, "wet": 0, "bst": 1, "cet": 1, "cest": 2, "eet": 2, "eest": 3, "msk": 3, "gst": 4,
    "pkt": 5, "ist": 5.5, "sgt": 8, "hkt": 8, "jst": 9, "kst": 9, "aest": 10, "aedt": 11, "nzst": 12,
    "est": -5, "edt": -4, "et": -5, "cst": -6, "cdt": -5, "ct": -6, "mst": -7, "mdt": -6, "mt": -7,
    "pst": -8, "pdt": -7, "pt": -8, "brt": -3, "art": -3,
}
_SIGN = r"[+\-\u2212\u2013]"
_OFFSET = r"(?:utc|gmt)\s*(" + _SIGN + r")\s*(\d{1,2})(?::?([0-5]\d))?"
_ZONE = r"(" + "|".join(sorted(_ZONES, key=len, reverse=True)) + r")(?![a-z])"
_POINT = r"(?:" + _OFFSET + r"|(?<![a-z])" + _ZONE + r")"
_RANGE = re.compile(
    _POINT + r"\s*(?:to|through|thru|until|and|[\-\u2013\u2014/])\s*" + _POINT, re.IGNORECASE)
_AROUND = re.compile(
    r"(?:(?:within|\+\s*/\s*-|\u00b1|plus\s+or\s+minus)\s*(\d{1,2})\s*(?:h|hrs?|hours?)\s*(?:of|from|around)?\s*"
    + _POINT + r")|(?:" + _POINT + r"\s*(?:\+\s*/\s*-|\u00b1)\s*(\d{1,2})(?:\s*(?:h|hrs?|hours?))?)",
    re.IGNORECASE)
_SINGLE = re.compile(_OFFSET, re.IGNORECASE)


def _hours(sign: str | None, hours: str | None, minutes: str | None, zone: str | None) -> float | None:
    if zone:
        return float(_ZONES[zone.lower()])
    if hours is None:
        return None
    value = int(hours) + (int(minutes) / 60 if minutes else 0)
    if value > 14:
        return None
    return value if sign == "+" else -value


def utc_ranges(text: str) -> list[tuple[float, float]]:
    """Every UTC-offset range the text states: "UTC+1 to UTC+6", "CET to IST",
    "within 4 hours of CET", "UTC+5" (a range of one point)."""
    ranges: list[tuple[float, float]] = []
    rest = text or ""
    for match in _RANGE.finditer(rest):
        g = match.groups()
        low, high = _hours(*g[0:4]), _hours(*g[4:8])
        if low is not None and high is not None:
            ranges.append((min(low, high), max(low, high)))
    rest = _RANGE.sub(" ", rest)
    for match in _AROUND.finditer(rest):
        g = match.groups()
        if g[0] is not None:
            centre, spread = _hours(*g[1:5]), int(g[0])
        else:
            centre, spread = _hours(*g[5:9]), int(g[9])
        if centre is not None and spread <= 12:
            ranges.append((centre - spread, centre + spread))
    rest = _AROUND.sub(" ", rest)
    for match in _SINGLE.finditer(rest):
        point = _hours(*match.groups(), None)
        if point is not None:
            ranges.append((point, point))
    return ranges


def pakistan_in_region(text: Any) -> bool | None:
    """True when the text's region or time-zone range takes in Pakistan, False when
    it names countries, regions or a time-zone range and none of them does, None
    when it names no place this module knows."""
    if not isinstance(text, str) or not text.strip():
        return None
    if _INSIDE.search(text):
        return True
    ranges = utc_ranges(text)
    if any(low <= PAKISTAN_UTC_OFFSET <= high for low, high in ranges):
        return True
    if ranges or _OUTSIDE.search(text) or _OUTSIDE_SHORT.search(text):
        return False
    return None
