"""Finds every Source subclass listed in a SOURCES list in this package."""

from __future__ import annotations

import importlib
import pkgutil

import collector.sources as package
from collector.sources.base import Source

_SKIP = {"base", "registry"}


def all_sources() -> dict[str, Source]:
    found: dict[str, Source] = {}
    for module_info in pkgutil.iter_modules(package.__path__):
        name = module_info.name
        if name in _SKIP or name.startswith("_"):
            continue
        module = importlib.import_module(f"{package.__name__}.{name}")
        for cls in getattr(module, "SOURCES", []):
            if cls.id in found:
                raise RuntimeError(f"duplicate source id: {cls.id}")
            found[cls.id] = cls()
    return found


def cloud_sources() -> dict[str, Source]:
    """The sources the scheduled cloud collector runs (collector/main.py)."""
    return {sid: source for sid, source in all_sources().items() if source.runs_on == "cloud"}


def home_sources() -> dict[str, Source]:
    """The sources that only run on the owner's own machine (collector/home.py)."""
    return {sid: source for sid, source in all_sources().items() if source.runs_on == "home"}
