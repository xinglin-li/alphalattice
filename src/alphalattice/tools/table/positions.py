"""Shares of the money held by day, as somebody hands them over, laid out for a strategy's file.

Such a table says on some days which share each name has, and leaves out what is not held. The file
over it is asked every day, so each name gets a row on every session from the first day given to the
last: its share, nothing where none was given, and whether that day was given at all. Between two
days given a file leaves what it holds; it does not trade back to the last shares.

The shares are taken as they stand, decided at the close of their day. What cannot be held here, a
short sale, is refused before anything is judged.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from typing import Any, Final

import numpy as np

from alphalattice.foundation.feature_engine.runtime.strategy_tables import spelled
from alphalattice.protocols.plugin_contract.readers import NotHeld, TableColumn

from . import later
from .blocks import COST_A_SIDE
from .frame import DAY, NAME, Array, Table, hidden

WEIGHT: Final = "weight"
GIVEN: Final = "given"
"""What a table laid out holds beside its day and its name: 1 on a day that was given, else 0."""
_WHOLE: Final = 1 + 1e-6
"""Up to where a day's shares add up to all of the money."""
_YEAR: Final = 252


def on_sessions(columns: Mapping[str, TableColumn], sessions: Array) -> dict[str, TableColumn]:
    """The rows by the exchange's sessions: a day it was shut counts on the next one and never
    earlier, where nobody had its shares yet. Of two days that come to one session, the later
    one's rows stand. A name is spelled as every table's is."""
    if DAY not in columns or NAME not in columns:
        return dict(columns)  # the table itself says what it lacks
    days = columns[DAY].values.astype("datetime64[D]")
    at = np.searchsorted(sessions, days)
    stands = ~np.isnat(days) & (at < len(sessions))
    newest = np.full(len(sessions) + 1, np.datetime64("0001-01-01", "D"))
    np.maximum.at(newest, at[stands], days[stands])
    stands[stands] = days[stands] == newest[at[stands]]
    held = {name: replace(one, values=one.values[stands]) for name, one in columns.items()}
    names = [spelled(str(name)) for name in held[NAME].values]
    held[NAME] = replace(held[NAME], values=np.array(names, dtype=object))
    held[DAY] = replace(held[DAY], values=sessions[at[stands]])
    return held


def laid_out(found: Table, column: str) -> tuple[Table, dict[str, Any]]:
    """The table with a row for every name it ever holds on each session, and what is told of it.

    Raises:
        NotHeld: `table.positions_not_numbers`, `table.positions_short` with the first such row,
            or `table.positions_empty`.
    """
    card = found.column(column)
    if not card.number:
        raise NotHeld("table.positions_not_numbers", asked=column)
    panel = found.panel(column)
    if np.isinf(panel).any():
        raise NotHeld("table.positions_not_numbers", asked=column)
    shares = np.nan_to_num(panel, nan=0.0)
    if len(below := np.argwhere(shares < 0)):
        day, name = below[0]
        raise NotHeld(
            "table.positions_short",
            asked=str(found.names[name]),
            day=str(found.sessions[day]),
            rows=len(below),
        )
    ever = shares.any(axis=0)
    if not ever.any():
        raise NotHeld("table.positions_empty", asked=column)
    names, shares = found.names[ever], shares[:, ever]
    given = np.zeros(len(found.sessions), dtype=bool)
    given[found.places[0]] = True
    days = np.repeat(np.arange(len(given)), len(names))
    each = np.tile(np.arange(len(names)), len(given))
    hides, stands = hidden(found, [column]), later.unmoved(found, [column, DAY, NAME])
    columns = {
        DAY: TableColumn(found.sessions[days], in_shares=stands),
        NAME: TableColumn(names[each].astype(object), in_shares=stands),
        WEIGHT: TableColumn(shares.ravel(), hides=hides, in_shares=stands),
        GIVEN: TableColumn(given[days].astype(np.float64), hides=hides, in_shares=stands),
    }
    laid = replace(found, columns=columns, names=names, places=(days, each))
    return laid, _told(laid, shares[given], given)


def _told(laid: Table, shares: Any, given: Array) -> dict[str, Any]:
    """How the shares were read, and what trading them takes: half of all that is bought and sold
    from one day given to the next, by the year, before any name's own rise moves a share."""
    sums, held = shares.sum(axis=1), np.count_nonzero(shares, axis=1)
    whole = shares / np.maximum(sums, 1.0)[:, None]
    moved = np.abs(np.diff(whole, axis=0)).sum(axis=1) / 2
    turnover = float(moved.sum() / (len(given) / _YEAR))
    return {
        "names": len(laid.names),
        "first": str(laid.sessions[0]),
        "last": str(laid.sessions[-1]),
        "days_given": len(shares),
        "days_changed": int(np.count_nonzero(moved > 0)),
        "names_a_day": {"fewest": int(held.min()), "most": int(held.max())},
        "in_cash": float(np.mean(1 - np.minimum(sums, 1.0))),
        "over_all_the_money": {
            "days": int(np.count_nonzero(sums > _WHOLE)),
            "largest_sum": float(sums.max()),
        },
        "turnover_a_year": turnover,
        "cost_a_year": 2 * turnover * COST_A_SIDE,
    }


__all__ = ["GIVEN", "WEIGHT", "laid_out", "on_sessions"]
