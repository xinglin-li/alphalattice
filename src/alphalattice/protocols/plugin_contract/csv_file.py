"""The map from a person's own CSV to a source's rows.

A source that uses it imports `fetch` from here, names the file and, in `columns`, which of its
columns is which of ours. The Host reads the file and nothing is sent anywhere.
"""

from __future__ import annotations

import csv
from io import StringIO
from typing import Any

from alphalattice.protocols.plugin_contract.data_source import ASKS_FILE, Ask


def fetch(ask: Ask, get: Any) -> list[dict[str, Any]]:
    """The file's rows of the names and days asked, each cell as it is written there."""
    named = {ours: get.source.columns.get(ours) or ours for ours in ("name", "day")}
    names, first, last = {*ask.names}, str(ask.first_day), str(ask.last_day)
    held = csv.DictReader(StringIO(get(ASKS_FILE).removeprefix("\ufeff")))
    if absent := [its for its in named.values() if its not in (held.fieldnames or ())]:
        raise ValueError(f"its first line has no {absent[0]}; `columns` says which of its is which")
    return [
        one
        for one in held
        if one[named["name"]] in names
        and (not _is_day(day := one[named["day"]]) or first <= day[:10] <= last)
    ]


def _is_day(said: str) -> bool:
    """Whether it is written as a day is, year first; another is handed on, to be named."""
    return len(said) >= 10 and said[:4].isdigit() and said[4] == said[7] == "-"
