"""Localized company names from the installed table of admitted SEC identifiers."""

from __future__ import annotations

import json
from collections.abc import Mapping
from importlib.resources import files
from threading import Lock
from typing import cast


class CompanyNames:
    """One lazy lookup of the packaged index, shared by a process's display reads."""

    def __init__(self) -> None:
        """Start with no table loaded."""
        self._lock = Lock()
        self._names: Mapping[str, str] | None = None

    def name(self, cik: str | None, english: str, language: str) -> str:
        """Use a published Chinese name when one exists for this exact issuer."""
        if language != "zh" or cik is None:
            return english
        with self._lock:
            if self._names is None:
                resource = files(__package__).joinpath("company_names_zh.json")
                self._names = cast(
                    dict[str, str], json.loads(resource.read_text(encoding="utf-8"))["names"]
                )
            return self._names.get(cik, english)


company_name = CompanyNames().name
