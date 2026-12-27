"""What a judged file adds to the files judged before it on the same list.

The bar a lead has to pass counts the files tried and does not see what they are made of. Here the
daily lead of a file is set against theirs (`spanning.added`), and what is left is its own. A day
an earlier file was not judged on counts as its own too: nobody could have chosen that file by it.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Final, NamedTuple

import numpy as np
import numpy.typing as npt

from alphalattice.capabilities.portfolio_backtesting.active_metrics import (
    TRADING_SESSIONS_PER_YEAR,
)
from alphalattice.capabilities.portfolio_backtesting.contracts import FloatArray
from alphalattice.capabilities.validation.spanning import added

NAMED: Final = 3
"""How many of the files that had shown a lead are named."""


class LedDays(NamedTuple):
    """How far a file led holding its list on each session it was judged on, after costs."""

    sessions: npt.NDArray[np.datetime64]
    lead: FloatArray


class Earlier(NamedTuple):
    """A file judged before another on the same list."""

    trial: str
    name: str
    days: LedDays | None
    """None where its days cannot be read."""


def led_days(scorecard: Mapping[str, Any]) -> LedDays | None:
    """The daily lead a scorecard kept; None for one that kept no days."""
    if not (daily := scorecard.get("daily")) or not daily["sessions"]:
        return None
    ours, listed = (np.asarray(daily[book], dtype=np.float64) for book in ("strategy", "list"))
    return LedDays(np.asarray(daily["sessions"], dtype="datetime64[D]"), ours - listed)


def before_it(own: LedDays, earlier: Sequence[Earlier]) -> dict[str, Any]:
    """What a scorecard keeps of a file set against those judged before it.

    Returns:
        What it adds a year with its error (`yearly`, `error`), how many files were `judged`
        before it and how many it was set `against`, and the files that had shown most of its
        lead (`shown_by`), each with its try, its name and its part a year.
    """
    held = [one for one in earlier if one.days is not None]
    known = np.full((own.lead.size, len(held)), np.nan)
    for column, one in enumerate(held):
        assert one.days is not None
        _, mine, theirs = np.intersect1d(
            own.sessions, one.days.sessions, assume_unique=True, return_indices=True
        )
        known[mine, column] = one.days.lead[theirs]
    found = added(own.lead, known)
    return {
        "yearly": found.mean * TRADING_SESSIONS_PER_YEAR,
        "error": None if found.error is None else found.error * TRADING_SESSIONS_PER_YEAR,
        "judged": len(earlier),
        "against": found.against,
        "shown_by": [
            {
                "trial": held[at].trial,
                "name": held[at].name,
                "yearly": part * TRADING_SESSIONS_PER_YEAR,
            }
            for at, part in found.shown[:NAMED]
        ],
    }


__all__ = ["NAMED", "Earlier", "LedDays", "before_it", "led_days"]
