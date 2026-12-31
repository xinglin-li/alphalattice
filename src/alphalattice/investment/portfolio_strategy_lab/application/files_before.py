"""What a judged file adds to the files judged before it on the same list.

The bar a lead has to pass counts the files tried and does not see what they are made of. Here the
daily lead of a file is set against theirs (`spanning.added`) on the days they were judged on too,
and what is left is its own: on another day an earlier file showed nothing, and what the later one
did there says nothing of what it adds. An earlier file that would leave fewer than half of the
days (`_SHARED`) is left out: it takes neither days nor lead.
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
"""How many of the files that had shown a lead, and of those that were left out, are named."""
_SHARED: Final = 0.5
"""The part of a file's days that must be left once an earlier one's are asked for as well. Over
five years of made-up days, with five files of the same days and one of a single year, an edge of
two deviations a year was called better in 98% of 400 trials with the short one left out; held to
the days all six share, in 26%."""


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
        lead (`shown_by`), each with its try, its name and its part a year. Where some of the
        file's days were not shared, or a file was `left_out`, how many days (`days`) it stands on
        and how many files were, the first of them by name (`left_out_files`).
    """
    held = [one for one in earlier if one.days is not None]
    judged = np.zeros((own.lead.size, len(held)), dtype=np.bool_)
    leads = np.zeros(judged.shape)
    for column, one in enumerate(held):
        assert one.days is not None
        _, mine, theirs = np.intersect1d(
            own.sessions, one.days.sessions, assume_unique=True, return_indices=True
        )
        judged[mine, column], leads[mine, column] = True, one.days.lead[theirs]
    shared, compared = _shared(judged)
    found = added(own.lead[shared], leads[np.ix_(shared, compared)])
    apart: dict[str, Any] = {}
    out = [one for at, one in enumerate(held) if at not in compared]
    if out or shared.sum() < own.lead.size:
        apart = {"days": int(shared.sum()), "left_out": len(out)}
    if out:
        apart["left_out_files"] = [{"trial": one.trial, "name": one.name} for one in out[:NAMED]]
    return {
        "yearly": found.mean * TRADING_SESSIONS_PER_YEAR,
        "error": None if found.error is None else found.error * TRADING_SESSIONS_PER_YEAR,
        "judged": len(earlier),
        "against": found.against,
        "shown_by": [
            {
                "trial": held[compared[at]].trial,
                "name": held[compared[at]].name,
                "yearly": part * TRADING_SESSIONS_PER_YEAR,
            }
            for at, part in found.shown[:NAMED]
        ],
        **apart,
    }


def _shared(
    judged: npt.NDArray[np.bool_],
) -> tuple[npt.NDArray[np.bool_], npt.NDArray[np.intp]]:
    """The days, one row each, that the earlier files, one column each, were `judged` on as well,
    and the places of the files that were judged on all of those: the ones that share the most are
    asked first, and one that would leave fewer than `_SHARED` of the days is left out."""
    days, compared = np.ones(judged.shape[0], dtype=np.bool_), []
    for column in np.argsort(-judged.sum(axis=0), kind="stable"):
        both = days & judged[:, column]
        if both.sum() >= _SHARED * days.size:
            days = both
            compared.append(column)
    return days, np.sort(np.asarray(compared, dtype=np.intp))


__all__ = ["NAMED", "Earlier", "LedDays", "before_it", "led_days"]
