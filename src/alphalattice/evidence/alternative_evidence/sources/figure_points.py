"""What a company's reports say of the rule's figures, read out of the SEC's file of it.

The file is large and another's, so the Host has it read here, in a guarded child with no network
(`plugins/evidence.sec_figures.json`), and gets back only the points the rule names. The child has
this package's text and not its other files, so the rule comes with the request.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import date
from typing import Any, NamedTuple


class Point(NamedTuple):
    """What one report says of one figure for one period."""

    figure: str
    start: date | None
    """None for a figure of one day, such as the assets at a quarter's end."""
    end: date
    value: float
    unit: str
    tag: str
    accession: str
    form: str


def day(text: str | None) -> date | None:
    """The day a cell of the SEC names, None where it is empty."""
    return date.fromisoformat(text) if text else None


def points(company_facts: Mapping[str, Any], rule: Mapping[str, Any]) -> list[Point]:
    """What each quarterly and annual report says of the rule's figures, under each of their tags
    in the rule's order."""
    forms, facts = frozenset(rule["forms"]), company_facts.get("facts", {})
    said: list[Point] = []
    for figure, spec in rule["figures"].items():
        for name in spec["tags"]:
            space, _, tag = name.rpartition(":")
            held = facts.get(space or "us-gaap", {}).get(tag, {"units": {}})
            for unit, rows in held["units"].items():
                said += [
                    Point(
                        figure,
                        day(row.get("start")),
                        date.fromisoformat(row["end"]),
                        float(row["val"]),
                        unit,
                        tag,
                        row["accn"],
                        row["form"],
                    )
                    for row in rows
                    if row["form"] in forms  # a proxy statement repeats figures
                ]
    return said


def read(params: Mapping[str, Any], _context: object) -> dict[str, Any]:
    """The guarded child's one act: the points of `content`, the file as the SEC sent it."""
    said = points(json.loads(params["content"]), params["rule"])
    return {
        "points": [
            [one.isoformat() if isinstance(one, date) else one for one in point] for point in said
        ]
    }


def returned(output: Any) -> list[Point]:
    """The points a child gave back, as the Host holds them."""
    return [
        Point(figure, day(start), date.fromisoformat(end), *rest)
        for figure, start, end, *rest in output["points"]
    ]
