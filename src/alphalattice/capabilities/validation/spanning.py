"""What a series of days earns beyond the series before it.

A file joined from the best of many that lead by luck leads by luck too, and by far more errors
than a bar for their number asks: of the ten best of a hundred files that know nothing, joined into
one, the bar alone called 97 in 100 better over five years of real returns. What such a file adds
to those before it is nothing, and that can be asked: the spanning test sets its days against
theirs, and what is left on average is what no fixed mix of them gives (Huberman and Kandel,
"Mean-Variance Spanning", 1987; Harvey and Liu, "Lucky Factors", ask it of one more factor beside
those already chosen).
"""

from __future__ import annotations

from typing import Final, NamedTuple

import numpy as np

from .chance import TOGETHER, error_of
from .screening_statistics import FloatArray

SESSIONS_EACH: Final = 10
"""How many sessions there must be for each series the days are set against."""
_SAME: Final = 1e-9
"""The part of a series' own spread under which what is left of it is only rounding."""


class Added(NamedTuple):
    """What days add to those before them, a day on average."""

    mean: float
    error: float | None
    """How far that mean would move had the days come in another order, wider for each series it
    was set against; None where the days are too few for one."""
    against: int
    """How many series it was set against."""
    shown: tuple[tuple[int, float], ...]
    """What the others had shown of the days' own mean: each by its place and its part, the largest
    first, those that took from it left out."""


def added(days: FloatArray, before: FloatArray, *, together: int = TOGETHER) -> Added:
    """What `days` earn beyond any fixed mix of the series `before` them.

    Args:
        days: One return a session.
        before: A column for each earlier series on the same sessions, NaN on those it does not
            know. There it counts as nothing, so what the days earned there is their own.
        together: How many sessions are kept together in the error.
    """
    known = np.nan_to_num(before)
    around = known - known.mean(axis=0)
    own = days - days.mean()
    spread = np.linalg.norm(around, axis=0)
    moves = np.flatnonzero(spread > _SAME * max(1.0, float(np.abs(known).max(initial=0.0))))
    alike = np.abs(own @ around[:, moves]) / spread[moves]
    most = days.size // SESSIONS_EACH
    asked = moves[np.argsort(-alike, kind="stable")[:most]]
    if not asked.size:
        return Added(float(days.mean()), error_of(days, together=together), 0, ())
    weights = np.linalg.lstsq(around[:, asked], own, rcond=None)[0]
    left = days - known[:, asked] @ weights
    parts = weights * known[:, asked].mean(axis=0)
    shown = tuple(
        (int(asked[at]), float(parts[at]))
        for at in np.argsort(-parts, kind="stable")
        if parts[at] > 0
    )
    if np.linalg.norm(left - left.mean()) <= _SAME * np.linalg.norm(own):
        return Added(0.0, 0.0, asked.size, shown)  # a mix of them, and nothing else
    error = error_of(left, together=together)
    if error is not None:
        error *= float(np.sqrt(days.size / (days.size - asked.size)))
    return Added(float(left.mean()), error, asked.size, shown)


__all__ = ["SESSIONS_EACH", "Added", "added"]
