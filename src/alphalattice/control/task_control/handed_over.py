"""What somebody hands over as a strategy, and what each kind of it needs before it can be tested.

A strategy seen elsewhere comes as words, as code, as positions by day or as a curve. `strategy
check` names the kind and what to bring for it, with the commands that go on from there. A file is
told by its name's end and, where it is a table, by its first line; nothing in it is ever run.

A curve needs nothing more: what an account was worth by day, or what each day returned, as the
person's own code wrote it. It is answered at once, by the question put to it here. So is a file
with a column for each version that was tried; its first rows tell it from one with a column of
shares for each name.
"""

from __future__ import annotations

import csv
import json
import re
from collections.abc import Mapping, Sequence
from itertools import islice, pairwise
from math import isfinite
from pathlib import Path
from statistics import median, pvariance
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
_ACCOUNT: Final = (
    ("equity", "worth", "nav", "balance", "value"),
    ("return", "returns", "ret", "rets", "pnl"),
    ("strategy", "portfolio", "net"),
)
"""The words a column of an account goes by: what it was worth, what it returned, whose it is."""
_NOT_ITS_OWN: Final = frozenset(
    {"benchmark", "bench", "market", "index", "spy", "hold", "bh", "asset", "underlying"}
    | {"gross", "cum", "cumulative", "drawdown", "position", "signal", "price", "close"}
)
"""The words that say a column is of what the account is set beside, or no account at all."""
_WORDS: Final = re.compile(r"[A-Z]?[a-z]+|[A-Z]+")
_CURVES: Final = 2
"""The most columns of a table with no names that are read as a curve, and one beside it: of more,
each is a version's or a name's."""
_ROWS: Final = 400
"""How many of a table's first rows are read to tell versions from names."""
_RETURN: Final = 10.0
"""The middle move, in per cent, above which a column holds no return by day."""
_SAME_WHOLE: Final = 0.02
"""How far the sum of a day's shares may move, in what they come to, and still be the one whole."""
_ONE_BEGINNING: Final = 0.1
"""How far from the middle one an account may stand on the first day and have begun with it."""
_EMPTY: Final = frozenset({"", "nan", "none", "null"})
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
    `bring` and the `claim` stand by the key of their sentence, a command by its words. A curve is
    the `question` the Host answers it by.

    Raises:
        ValueError: `table.file_missing` for a table that is not there.
    """
    if name is None:
        return _answer(KINDS, {})
    path = Path(name).expanduser()
    if path.suffix.lower() in READS and not path.is_file():
        raise ValueError("table.file_missing")
    own = (workspace / "strategies").resolve()
    if not path.is_absolute() or not path.is_file() or path.resolve().is_relative_to(own):
        return None
    if path.suffix.lower() not in READS:
        return _answer((CODE,), {})
    if path.suffix.lower() != ".csv":  # its columns are read with the rows, by the table's reader
        return _answer((POSITIONS, CURVE), {"file": str(path)})
    kind, column, wide = _table(path)
    if kind == CURVE:
        steps = [{"do": "curve", "of": column}]
        return {"question": {"operation": "ANALYZE_TABLE", "rows_from": str(path), "steps": steps}}
    laid = {} if wide else {"file": str(path)}  # one to be laid out anew is not the file to read
    return _answer((kind,), laid | {"column": column, "wide": wide})


def _table(path: Path) -> tuple[str, str | list[str], bool]:
    """Whether a table is positions or a curve, the column that says it or those of its versions,
    and whether it has a column for each name in place of a row."""
    heads, *rows = _begins(path) or [[]]
    ours = {head: SURFACE["columns_also"].get(head.lower(), head.lower()) for head in heads}
    others = [head for head in heads if head and ours[head] not in {"day", "symbol"}]
    if "symbol" in ours.values():
        likely = (head for word in _SHARES for head in others if head.lower().startswith(word))
        if (held := next(likely, None)) is not None:
            return POSITIONS, held, False
        account, _ = _account(others)
        return (POSITIONS, _first(others), False) if account is None else (CURVE, account, False)
    account, alike = _account(others)
    if len(alike) > _CURVES:
        cells = {
            head: [row[heads.index(head)] for row in rows if len(row) == len(heads)]
            for head in alike
        }
        if len(versions := _versions(cells)) > _CURVES:
            return CURVE, versions, False
    if account is not None:
        return CURVE, account, False
    if len(others) > _CURVES:
        return POSITIONS, _SHARES[0], True
    return CURVE, _first(others), False


def _first(others: Sequence[str]) -> str:
    return next(iter(others), _SHARES[0])


def _account(heads: Sequence[str]) -> tuple[str | None, list[str]]:
    """The column that says how the account itself did, among all a backtest writes; and every one
    that goes by the same word, or where none does by such a word every one that may be its own."""
    said = {head: {word.lower() for word in _WORDS.findall(head)} for head in heads}
    own = [head for head in heads if not said[head] & _NOT_ITS_OWN]
    for words in _ACCOUNT:
        for head in own:
            if by := said[head] & {*words}:
                return head, [one for one in own if by & said[one]]
    return None, own


def _begins(path: Path) -> list[list[str]]:
    """A table's heads and its first rows, by whichever mark parts its cells."""
    with path.open(encoding="utf-8-sig", errors="replace", newline="") as lines:
        first = lines.readline()
        lines.seek(0)
        parts = csv.reader(lines, delimiter=max(",;\t|", key=first.count))
        return [[cell.strip() for cell in row] for row in islice(parts, _ROWS + 1)]


def _versions(cells: Mapping[str, Sequence[str]]) -> list[str]:
    """The columns that are a version of one strategy each, by their numbers: what a day returned,
    of both signs and with no run; or what an account was worth, each from the one beginning. Shares
    held by day come to the same whole each day, and are none."""
    held = {head: told for head, column in cells.items() if (told := _numbers(column))}
    wholes = [(sum(row), sum(map(abs, row))) for row in zip(*held.values(), strict=True)]
    sums = [whole for whole, _ in wholes]
    if not sums or max(sums) - min(sums) <= _SAME_WHOLE * max(size for _, size in wholes):
        return []
    runs = {head for head, told in held.items() if _moves(told) < pvariance(told)}
    returned = {
        head
        for head, told in held.items()
        if head not in runs and min(told) < 0 < max(told) and _middle(told) <= _RETURN
    }
    if len(returned) > _CURVES:
        return [head for head, told in held.items() if head in returned or not any(told)]
    began = median(told[0] for told in held.values())
    return [
        head
        for head, told in held.items()
        if head in runs and min(told) > 0 and abs(told[0] - began) <= _ONE_BEGINNING * began
    ]


def _numbers(cells: Sequence[str]) -> list[float]:
    """A column's numbers, an empty cell as nothing gained; none where a cell is no number."""
    try:
        told = [0.0 if cell.lower() in _EMPTY else float(cell.rstrip("%")) for cell in cells]
    except ValueError:
        return []
    return told if all(map(isfinite, told)) else []


def _moves(told: Sequence[float]) -> float:
    return pvariance([after - before for before, after in pairwise(told)] or [0.0])


def _middle(told: Sequence[float]) -> float:
    return median(abs(one) for one in told if one)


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
    return {"status": "WHAT_TO_BRING", "kind": kind, **claimed, "needs": needs}


def _commands(kind: str, of: Mapping[str, Any]) -> dict[str, list[str]]:
    """The commands from what was handed over to the examination, in their order, as the words of
    each after the program's own."""
    table = of.get("file", "<file.csv>")
    column = of.get("column", _SHARES[0] if kind == POSITIONS else "<column>")
    step = {POSITIONS: "positions", CURVE: "curve"}.get(kind)
    laid = ["analyze", "table", table, "--steps", json.dumps([{"do": step, "of": column}])]
    if kind == CURVE and "file" not in of:
        return {"measure": ["strategy", "check", table]}
    if kind == CURVE:  # one of several kinds: which it is, the person says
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
