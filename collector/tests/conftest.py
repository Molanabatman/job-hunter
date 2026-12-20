"""Shared test setup."""

from __future__ import annotations

import pytest

import collector.apify as apify


@pytest.fixture(autouse=True)
def no_apify_start_gap(monkeypatch):
    """The gap between Apify run starts (1.2 s in use) would only slow the tests down.
    test_apify.py checks the gap itself with a short value."""
    monkeypatch.setattr(apify, "START_GAP_SECONDS", 0.0)
    monkeypatch.setattr(apify, "SETTLE_SECONDS", 0.0)
    apify._last_start.clear()
