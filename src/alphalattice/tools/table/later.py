"""What a split that came later does to what a question compares by.

A price here stands in today's shares: each earlier one is divided by the splits made since, and
nobody knew those on its day. So a column carries the power of those splits it stands in, 1 for a
price and -1 for a count of shares, read from the statement that gave it (`sql_known`). A formula
over such columns has the power they give it. Where that is 0, a price times its volume or over
another of the same share, no later split changes a value. Any other power, and any form that shows
none, gets no verdict: asking once more with other splits could show that they moved a company up
or down its day, and never that they did not.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import replace
from fractions import Fraction
from typing import Final

from alphalattice.foundation.feature_engine.producers.factors.formula_language import (
    Constant,
    FormulaError,
    Node,
    Tree,
    signatures,
    units,
)

from .frame import DAY, NAME, Table

_AMONG_NAMES: Final = frozenset(one.partition("(")[0] for one in signatures()["SECTION"])
_ALIKE: Final = frozenset({"+", "-", "max", "min", "where", ">", "<", ">=", "<=", "=="})
"""Operators whose last two values must be of one power."""
_NOTHING: Final = Constant(0.0)


def power(tree: Tree, of: Mapping[str, float | None]) -> float | None:
    """The power of a later split a formula's values stand in; None where its form shows none.

    Args:
        tree: The formula.
        of: Each column it reads, with its own.
    """
    if any(one is None for one in of.values()):
        return None
    scales = {name: (Fraction(one or 0),) for name, one in of.items()} or {"": (Fraction(0),)}
    try:
        return float(units(_plain(tree, scales), scales)[0])
    except FormulaError:
        return None


def _plain(tree: Tree, scales: Mapping[str, tuple[Fraction, ...]]) -> Tree:
    """The same formula, a 0 beside a value written as that value, since 0 is of any power; refused
    where it sets names beside each other by one that a later split changes."""
    if not isinstance(tree, Node):
        return tree
    parts = [_plain(one, scales) for one in tree.arguments]
    if tree.operator in _ALIKE and len(parts) > 1:
        if parts[-1] == _NOTHING:
            parts[-1] = parts[-2]
        elif parts[-2] == _NOTHING:
            parts[-2] = parts[-1]
    if tree.operator in _AMONG_NAMES and units(parts[0], scales) != (Fraction(0),):
        raise FormulaError(f"factor_formula.level_use:{tree.operator}")
    return replace(tree, arguments=tuple(parts))


def unmoved(found: Table, names: Sequence[str]) -> float | None:
    """The power of what is made across names from columns: 0 where all of them have it, and none
    where one has another or shows none."""
    return 0 if all(found.column(name).in_shares == 0 for name in names) else None


def settled(found: Table, names: Sequence[str]) -> tuple[str, dict[str, str]] | None:
    """Why what a question compares by is no verdict, by its word and what that is said of; None
    where no later split changes a value or chose a row."""
    if unmoved(found, (DAY, NAME)) is None:
        return "rows_by_later_splits", {}
    if moved := [name for name in names if found.column(name).in_shares not in {0, None}]:
        return "settled_by_later_splits", {"columns": ", ".join(moved)}
    if unread := [name for name in names if found.column(name).in_shares is None]:
        return "later_splits_not_ruled_out", {"columns": ", ".join(unread)}
    return None


__all__ = ["power", "settled", "unmoved"]
