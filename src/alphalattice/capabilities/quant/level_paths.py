"""What a row of levels, one a session, says of how a price moves: read by the opened company's page
and by the agent's tools, and by nothing that decides a position."""

from __future__ import annotations

from typing import Final

import numpy as np
from numpy.typing import NDArray

from alphalattice.capabilities.portfolio_backtesting.metrics import (
    annualized_volatility,
    maximum_drawdown,
)
from alphalattice.markets import market

type FloatArray = NDArray[np.floating]

YEAR_OF_SESSIONS: Final = market(None).session_count("year_sessions")
"""One year of history, counted back in sessions: the span a figure is taken over, or needs. What a
daily figure is scaled to a year by is another thing, `active_metrics.TRADING_SESSIONS_PER_YEAR`."""


def exponential_average(values: FloatArray, *, start: float, decay: float) -> FloatArray:
    """The running average that lets each earlier value fade by `decay` a step.

    Args:
        values: The values in order.
        start: The average before the first of them.
        decay: The part of the average kept at each step.

    Returns:
        The average known before each value, and after the last: one more than the values.
    """
    known: FloatArray = np.empty(len(values) + 1, dtype=np.float64)
    known[0] = start
    for at, value in enumerate(values):
        known[at + 1] = decay * known[at] + (1.0 - decay) * value
    return known


def swing_and_fall(levels: FloatArray, sessions: int) -> tuple[float | None, float | None]:
    """How far the daily returns of the last sessions spread, as a yearly rate, and the deepest fall
    over them.

    Args:
        levels: A level a session, the last of them the newest.
        sessions: How many returns they are read over.

    Returns:
        Both, or None for each where one of those sessions has no level: a return over a missing
        session is not a day's.
    """
    held = np.asarray(levels[-(sessions + 1) :], dtype=np.float64)
    if len(held) <= sessions or not np.isfinite(held).all():
        return None, None
    return (
        annualized_volatility(held[1:] / held[:-1] - 1.0),
        maximum_drawdown(np.diff(np.log(held))),
    )


__all__ = ["YEAR_OF_SESSIONS", "exponential_average", "swing_and_fall"]
