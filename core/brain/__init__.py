"""Compatibility shim for the historical `core.brain` import path.

The implementation moved to `implementations/brain`; nothing else should be added
here. New code must import `implementations.brain`.
"""
from __future__ import annotations

import importlib
import sys

_SUBMODULES = (
    "agents",
    "config",
    "dispatch",
    "guard",
    "memory",
    "orchestrator",
    "plan",
    "cli",
    "router",
    "runtime",
    "sandbox",
    "server",
    "store",
    "verification",
)

for _name in _SUBMODULES:
    try:
        sys.modules[f"{__name__}.{_name}"] = importlib.import_module(
            f"implementations.brain.{_name}"
        )
    except ImportError:  # optional boundary dependencies (fastapi/uvicorn)
        pass

from implementations.brain import *  # noqa: F401,F403,E402
from implementations.brain import __all__  # noqa: F401,E402
