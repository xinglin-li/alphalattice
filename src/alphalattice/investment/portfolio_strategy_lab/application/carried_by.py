"""What a judged file's lead came from before costs: names, industries, and money left out."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date
from typing import TYPE_CHECKING, Any, Final

import numpy as np

if TYPE_CHECKING:
    from alphalattice.capabilities.portfolio_backtesting.contracts import FloatArray
    from alphalattice.capabilities.quant.sector_history import SectorHistory
    from alphalattice.investment.portfolio_strategy_lab.application.list_book import BookPath

BEST: Final = 5
"""How many names a lead is asked to stand without."""


def carried_by(
    sessions: Sequence[date],
    symbols: Mapping[str, str],
    listings: Sequence[str],
    returns: FloatArray,
    ours: BookPath,
    beside: BookPath,
    sectors: SectorHistory,
    *,
    annual_sessions: float,
) -> dict[str, Any]:
    """The points a year of a lead that its `BEST` names gave and that as many took, and that each
    industry gave, the most first: what a book held of a name above its list, by what the name then
    earned. All names together give the whole lead before costs. `cash` is the part of it that came
    of holding more or less money out of the market than the list, at what the list earned.

    Args:
        sessions: The days decided on.
        symbols: Each listing's name to a person, where it is known.
        listings: The columns' listings.
        returns: What each name earned over each day's holding, NaN where no book held it.
        ours: The file's book.
        beside: Its list's.
        sectors: Each listing's industry by day; one of none is left out of the industries.
        annual_sessions: How many sessions a figure a year is measured by.
    """
    earned = np.where(np.isnan(returns), 0.0, returns)
    more = (ours.executed_weights - beside.executed_weights) * earned
    yearly = annual_sessions / len(more)
    names = more.sum(axis=0) * yearly
    industries: dict[str, float] = {}
    for rows, named in sectors.slices(sessions):
        sums = more[rows].sum(axis=0) * yearly
        for at, one in enumerate(listings):
            if (industry := named.get(one)) is not None:
                industries[industry] = industries.get(industry, 0.0) + float(sums[at])
    order = np.argsort(-names, kind="stable")
    invested = ours.executed_weights.sum(axis=1) - beside.executed_weights.sum(axis=1)
    return {
        "cash": float((invested * beside.gross_simple_returns).sum() * yearly),
        "names": [
            {"name": symbols.get(listings[at], listings[at]), "points": float(names[at])}
            for at in order[:BEST]
            if names[at] > 0
        ],
        "took_most": float(np.minimum(names[order[-BEST:]], 0.0).sum()),
        "industries": [
            {"name": name, "points": points}
            for name, points in sorted(industries.items(), key=lambda one: -one[1])
        ],
    }


__all__ = ["BEST", "carried_by"]
