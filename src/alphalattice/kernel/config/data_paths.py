"""Standard-library paths shared by the product and its standalone native hook."""

import os
from collections.abc import Mapping
from pathlib import Path

DATA_ROOT_ENV = "ALPHALATTICE_DATA_ROOT"
"""The process's data root override."""


def default_data_root(values: Mapping[str, str]) -> Path:
    """The data home when no explicit folder was named."""
    if os.name == "nt":
        local = values.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(local) / "AlphaLattice"
    data = values.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(data) / "alphalattice"


def ambient_data_root() -> Path:
    """The passive hook's root from the app environment, without initializing the Host."""
    named = os.environ.get(DATA_ROOT_ENV, "").strip()
    return Path(named) if named else default_data_root(os.environ)
