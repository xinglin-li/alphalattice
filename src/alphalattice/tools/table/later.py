"""Whether what a question compares by was settled by a split that came later.

A price here stands in today's shares: each earlier level is divided by the splits made since, and
nobody knew those on its day. A ratio, a change or a price times its volume says the same whatever
those splits were; a level does not. So the question itself is asked: its rows are read again with
the prices of each company multiplied by a constant of its own and its volumes divided by it, and
where the names of a day then stand in another order, or are other names, a later split decides.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Any, Final

import numpy as np
from numpy.typing import NDArray

from .frame import LIST_FROM, Panel, Shape

SHARES: Final = "shares_today"
"""Said of a column in today's shares, and of what is made of one."""
STATEMENT: Final = re.compile(r"\s*(?:--[^\n]*\n\s*)*(?:select|with|from)\b", re.I)
"""How what a table begins from starts where it is a statement."""
_IN_SHARES: Final = "open|high|low|close|volume|dividend|value"
_CHOSEN: Final = re.compile(rf"\b(?:where|qualify)\b.*\b(?:{_IN_SHARES})\b", re.I | re.S)
_FOLLOWS: Final = (
    "where|join|inner|left|right|full|cross|asof|anti|semi|natural|positional|on|using|group|order"
    "|limit|qualify|window|having|union|intersect|except|tablesample|offset"
)
_READ: Final = re.compile(
    rf'\b(from|join)\s+"?(price|figure)"?(?![\w"])(?!\s*\()'
    rf"(?=(\s+(?:as\s+)?(?!(?:{_FOLLOWS})\b)[a-z_\"][\w\"]*)?)",
    re.I,
)
_TIMES: Final = {
    "price": ", ".join(
        [f"{one} * {{by}} AS {one}" for one in ("open", "high", "low", "close", "dividend")]
        + ["volume / {by} AS volume"]
    ),
    "figure": "value * CASE unit WHEN 'USD/shares' THEN {by} WHEN 'shares' THEN 1 / {by}"
    " ELSE 1 END AS value",
}
"""Each view's columns in today's shares, as a split of `by` for one leaves them."""


def chooses(statement: str) -> bool:
    """Whether a statement keeps or drops rows by a column in today's shares."""
    return _CHOSEN.search(statement) is not None


def split(statement: str, names: Sequence[str], way: int) -> str | None:
    """The statement over prices that later splits of each company's own have moved, or None where
    no view it reads is found. A constant is a power of two, which moves no last digit.

    Args:
        statement: A SELECT over the market's views.
        names: The companies the question is of; a few have each a constant no other has.
        way: 1, or -1 for the constants turned over.
    """
    if len(names) < LIST_FROM:
        each = " ".join(
            f"WHEN '{name.replace(chr(39), chr(39) * 2)}' THEN {at - len(names) // 2}"
            for at, name in enumerate(names)
        )
        power = f"CASE symbol {each} ELSE 0 END"
    else:
        power = "(CAST(hash(symbol) % 25 AS INTEGER) - 12)"
    by = f"power(2.0, {way} * {power})"

    def moved(found: re.Match[str]) -> str:
        view = found[2].lower()
        named = "" if found[3] else f" AS {view}"
        return f"{found[1]} (SELECT * REPLACE ({_TIMES[view].format(by=by)}) FROM {view}){named}"

    asked, reads = _READ.subn(moved, statement)
    return asked if reads else None


def moves(was: Panel, now: Panel, shape: Shape, *, holds: bool) -> bool:
    """Whether a day's names, or one share's days, stand in another order or are others.

    Args:
        was: The signal as it is asked, by session and name.
        now: The same over the moved prices.
        shape: What a row is set beside.
        holds: Whether the signal is a condition, whose value counts and not its order.
    """
    seen = np.isfinite(was)
    if (seen != np.isfinite(now)).any():
        return True
    if holds:
        return bool((was[seen] != now[seen]).any())
    if shape is Shape.ONE:
        was, now, seen = was.T, now.T, seen.T
    order = np.argsort(np.where(seen, was, np.inf), axis=1, kind="stable")
    both = np.take_along_axis(seen, order, axis=1)
    pairs = both[:, 1:] & both[:, :-1]
    first, second = (
        _steps(np.where(both, np.take_along_axis(one, order, axis=1), 0.0)) for one in (was, now)
    )
    up, level = first
    after, still = second
    turned = (up > level) & (after <= still / 1000) | (up <= level / 1000) & (abs(after) > still)
    return bool((turned & pairs).any())


def _steps(values: Panel) -> tuple[Panel, Panel]:
    """How far each value stands from the one before it, and the distance below which the last
    digits alone may say so."""
    beside: NDArray[Any] = np.maximum(abs(values[:, 1:]), abs(values[:, :-1]))
    return np.diff(values, axis=1), 1e-7 * beside + 1e-10 * abs(values).max(axis=1, keepdims=True)


__all__ = ["SHARES", "STATEMENT", "chooses", "moves", "split"]
