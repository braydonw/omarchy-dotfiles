"""Cached loader for bin/omasync as an importable Python module."""

from __future__ import annotations

import importlib.machinery
import importlib.util
from types import ModuleType

from support.paths import CLI

_CACHED_CLI_MODULE: ModuleType | None = None


def load_cli_module() -> ModuleType:
    """Load bin/omasync once per process and return the module."""
    global _CACHED_CLI_MODULE
    if _CACHED_CLI_MODULE is None:
        loader = importlib.machinery.SourceFileLoader("omasync_cli_mod", str(CLI))
        spec = importlib.util.spec_from_loader("omasync_cli_mod", loader)
        assert spec is not None
        mod = importlib.util.module_from_spec(spec)
        loader.exec_module(mod)
        _CACHED_CLI_MODULE = mod
    return _CACHED_CLI_MODULE
