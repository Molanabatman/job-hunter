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
