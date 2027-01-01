"""Map the Host's database answer into the source's declared rows."""

from __future__ import annotations

from typing import Any

from alphalattice.protocols.plugin_contract.data_source import ASKS_DATABASE, Ask


def fetch(ask: Ask, get: Any) -> list[dict[str, Any]]:
    """Select the asked names and days from the one typed result the Host has supplied."""
    rows = get(ASKS_DATABASE)
    if not isinstance(rows, list):
        raise ValueError("the database did not give a list of rows")
    name = get.source.columns.get("name", "name")
    day = get.source.columns.get("day", "day")
    names, first, last = set(ask.names), str(ask.first_day), str(ask.last_day)
    return [row for row in rows if row[name] in names and first <= row[day] <= last]
