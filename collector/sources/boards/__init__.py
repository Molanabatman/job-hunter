"""Company-board clients (Greenhouse, Lever, Ashby). See BoardClient in ../base.py."""

from __future__ import annotations

import importlib
import pkgutil

from collector.sources.base import BoardClient


def all_clients() -> dict[str, BoardClient]:
    found: dict[str, BoardClient] = {}
    for module_info in pkgutil.iter_modules(__path__):
        if module_info.name.startswith("_"):
            continue
        module = importlib.import_module(f"{__name__}.{module_info.name}")
        cls = getattr(module, "CLIENT", None)
        if cls is not None:
            found[cls.ats] = cls()
    return found
