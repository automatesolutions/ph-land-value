"""Optional private extension hook.

The MIT core runs on its own. If the private `ph-land-value-pro` package is
installed, `load_pro()` returns that module. A missing package is not an error.
"""

from __future__ import annotations

from importlib import import_module
from types import ModuleType

PRO_MODULE = "ph_land_value_pro"


def load_pro() -> ModuleType | None:
    try:
        return import_module(PRO_MODULE)
    except ImportError:
        return None


def pro_available() -> bool:
    return load_pro() is not None
