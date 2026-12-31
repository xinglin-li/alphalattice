"""What somebody hands over as a strategy, and what each kind of it needs before it can be tested.

A strategy seen elsewhere comes as words, as code, as positions by day or as a curve. `strategy
check` names the kind and what it needs. A file is told by its name's end and, where it is a table,
by its first line. Nothing in it is ever run.

A curve needs nothing more: what an account was worth by day, or what each row returned, as the
person's own code wrote it. It is answered at once, by the question put to it here, which names
every column that holds an account; `account_columns` tells them from a column for each name.
"""

from __future__ import annotations

import csv
from collections.abc import Sequence
from itertools import islice
from pathlib import Path
from typing import Any, Final

from alphalattice.foundation.data_layer.account_columns import FIRST_ROWS, accounts, named_account
from alphalattice.foundation.data_layer.table_rows import READS
from alphalattice.foundation.data_layer.world_tables import SURFACE
from alphalattice.kernel.files import path_spelling, resolved_path

WORDS: Final = "WORDS"
CODE: Final = "CODE"
POSITIONS: Final = "POSITIONS"
CURVE: Final = "CURVE"
KINDS: Final = (WORDS, CODE, POSITIONS, CURVE)
_SHARES: Final = ("weight", "share", "position", "allocation", "pct", "percent")
"""The words a column of shares goes by, the likeliest first."""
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
    `bring` and the `claim` stand by the key of their sentence. A curve is
    the `question` the Host answers it by.

    Raises:
        ValueError: `table.file_missing` for a table that is not there.
    """
    if name is None:
        return _answer(KINDS)
    path = Path(name).expanduser()
    if path.suffix.lower() in READS and not path.is_file():
        raise ValueError("table.file_missing")
    own = (workspace / "strategies").resolve()
    if (
        not path.is_absolute()
        or not path.is_file()
        or resolved_path(path).is_relative_to(path_spelling(own))
    ):
        return None
    if path.suffix.lower() not in READS:
        return _answer((CODE,))
    if path.suffix.lower() != ".csv":  # its columns are read with the rows, by the table's reader
        return _answer((POSITIONS, CURVE))
    kind, column, wide = _table(path)
    if kind == CURVE:
        steps = [{"do": "curve", "of": column}]
        return {"question": {"operation": "ANALYZE_TABLE", "rows_from": str(path), "steps": steps}}
    return _answer((kind,), wide=wide)


def _table(path: Path) -> tuple[str, str | list[str], bool]:
    """Whether a table is positions or a curve, the columns that say it, and whether it has a
    column for each name in place of a row."""
    heads, *rows = _begins(path) or [[]]
    ours = {head: SURFACE["columns_also"].get(head.lower(), head.lower()) for head in heads}
    others = [head for head in heads if head and ours[head] not in {"day", "symbol"}]
    if "symbol" in ours.values():
        likely = (head for word in _SHARES for head in others if head.lower().startswith(word))
        if (held := next(likely, None)) is not None:
            return POSITIONS, held, False
        if (account := named_account(others)) is not None:
            return CURVE, account, False
        return POSITIONS, next(iter(others), _SHARES[0]), False
    whole = [row for row in rows if len(row) == len(heads)]
    read = accounts({head: [row[heads.index(head)] for row in whole] for head in others}).read
    if read:
        return CURVE, read[0] if len(read) == 1 else [*read], False
    return POSITIONS, _SHARES[0], True


def _begins(path: Path) -> list[list[str]]:
    """A table's heads and its first rows, by whichever mark parts its cells."""
    with path.open(encoding="utf-8-sig", errors="replace", newline="") as lines:
        first = lines.readline()
        lines.seek(0)
        parts = csv.reader(lines, delimiter=max(",;\t|", key=first.count))
        return [[cell.strip() for cell in row] for row in islice(parts, FIRST_ROWS + 1)]


def _answer(kinds: Sequence[str], *, wide: bool = False) -> dict[str, Any]:
    kind = kinds[0] if len(kinds) == 1 else None
    needs = [
        {
            "kind": one,
            "bring": "positions_wide" if wide else one.lower(),
        }
        for one in kinds
    ]
    claimed = {} if kind == CURVE else {"claim": "claim", "claim_form": dict(_CLAIM)}
    return {"status": "WHAT_TO_BRING", "kind": kind, **claimed, "needs": needs}


__all__ = ["KINDS", "what_to_bring"]
