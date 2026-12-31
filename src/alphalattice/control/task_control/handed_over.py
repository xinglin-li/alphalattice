"""What somebody hands over as a strategy, and what each kind of it needs before it can be tested.

A strategy seen elsewhere comes as words, as code, as positions by day or as a curve. `strategy
check` names the kind and what to bring for it, with the commands that go on from there. A file is
told by its name's end and, where it is a table, by its first line; nothing in it is ever run.
"""

from __future__ import annotations

import csv
import json
from collections.abc import Mapping, Sequence
from itertools import islice
from pathlib import Path
from typing import Any, Final

from alphalattice.foundation.data_layer.table_rows import READS
from alphalattice.foundation.data_layer.world_tables import SURFACE

WORDS: Final = "WORDS"
CODE: Final = "CODE"
POSITIONS: Final = "POSITIONS"
CURVE: Final = "CURVE"
KINDS: Final = (WORDS, CODE, POSITIONS, CURVE)
_SHARES: Final = ("weight", "share", "position", "allocation", "pct", "percent")
"""The words a column of shares goes by, the likeliest first."""
_CURVES: Final = 2
"""The most columns of a table with no names that are read as a curve, and one beside it: of more,
each is a name's."""
_FILE: Final = "seen"
_TABLE: Final = "Seen"
"""The names the commands give the strategy's file and the table under it, to change at will."""
_CLAIM: Final[dict[str, Any]] = {
    "source": "...",
    "public": "YYYY-MM-DD",
    "yearly": 0.0,
    "costs": 0.0,
    "first": "YYYY-MM-DD",
    "last": "YYYY-MM-DD",
    "tried": 1,
}
"""What its publisher said of it, by the fields `strategy judge --claim` reads."""


def what_to_bring(name: str | None, workspace: Path) -> dict[str, Any] | None:
    """The kind of what was handed over and what it needs; every kind's where nothing was named.
    None where `name` is a strategy's file of the workspace's own, which is checked itself. What to
    `bring` and the `claim` stand by the key of their sentence, a command by its words."""
    if name is None:
        return _answer(KINDS, {})
    path = Path(name).expanduser()
    own = (workspace / "strategies").resolve()
    if not path.is_absolute() or not path.is_file() or path.resolve().is_relative_to(own):
        return None
    if path.suffix.lower() not in READS:
        return _answer((CODE,), {})
    if path.suffix.lower() != ".csv":  # its columns are read with the rows, by the table's reader
        return _answer((POSITIONS, CURVE), {"file": str(path)})
    kind, column, wide = _table(path)
    laid = {} if wide else {"file": str(path)}  # one to be laid out anew is not the file to read
    return _answer((kind,), laid | {"column": column, "wide": wide})


def _table(path: Path) -> tuple[str, str, bool]:
    """Whether a table is positions or a curve, the column that says it, and whether it has a
    column for each name in place of a row."""
    heads = _heads(path)
    ours = {head: SURFACE["columns_also"].get(head.lower(), head.lower()) for head in heads}
    others = [head for head in heads if ours[head] not in {"day", "symbol"}]
    by_name = "symbol" in ours.values()
    if not by_name and len(others) > _CURVES:
        return POSITIONS, _SHARES[0], True
    likely = (
        head for word in _SHARES for head in others if by_name and head.lower().startswith(word)
    )
    column = next(likely, next(iter(others), _SHARES[0]))
    return (POSITIONS if by_name else CURVE), column, False


def _heads(path: Path) -> Sequence[str]:
    with path.open(encoding="utf-8-sig", errors="replace", newline="") as lines:
        return [head.strip() for row in islice(csv.reader(lines), 1) for head in row]


def _answer(kinds: Sequence[str], of: Mapping[str, Any]) -> dict[str, Any]:
    kind = kinds[0] if len(kinds) == 1 else None
    needs = [
        {
            "kind": one,
            "bring": "positions_wide" if of.get("wide") else one.lower(),
            "commands": _commands(one, of),
        }
        for one in kinds
    ]
    claimed = {} if kind == CURVE else {"claim": "claim", "claim_form": dict(_CLAIM)}
    told = {"status": "WHAT_TO_BRING", "kind": kind, **claimed, "needs": needs}
    return told | {"next_action": "BRING_WHAT_ITS_KIND_NEEDS"}


def _commands(kind: str, of: Mapping[str, Any]) -> dict[str, list[str]]:
    """The commands from what was handed over to the examination, in their order, as the words of
    each after the program's own."""
    table = of.get("file", "<file.csv>")
    column = of.get("column", _SHARES[0] if kind == POSITIONS else "<column>")
    step = {POSITIONS: "positions", CURVE: "curve"}.get(kind)
    laid = ["analyze", "table", table, "--steps", json.dumps([{"do": step, "of": column}])]
    if kind == CURVE:
        return {"measure": laid}
    begins = {"lay_out": [*laid, "--save-as", _TABLE]} if kind == POSITIONS else {}
    rules = ["--from-table", _TABLE, "--weight", "weight"] if kind == POSITIONS else []
    said = ["--idea", "<...>", "--label", "<...>", "--chance", "<0 to 1>"]
    return begins | {
        "write": ["strategy", "new", _FILE, *rules],
        "check": ["strategy", "check", _FILE],
        "judge": ["strategy", "judge", _FILE, *said, "--claim", "@<claim.json>"],
    }


__all__ = ["KINDS", "what_to_bring"]
