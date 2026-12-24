"""One day of a strategy: the table its Host sends, and the `day` its file is given.

A day is one line of JSON, which names its rows and columns, followed by one block of numbers:
factor values, their ranks, the returns and the models' scores, each a little-endian float64
matrix in row order. The Host writes it (`DayTable.message`); the strategy's guarded child reads
it (`Day`) as tables over the same numbers. A missing value is NaN.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING, Any

import numpy as np
import numpy.typing as npt

if TYPE_CHECKING:
    import pandas as pd

type FloatArray = npt.NDArray[np.float64]

GIVES = "date, names, factors, ranks, sector, returns, scores and held"
"""What a file finds on `day`, in the words a refusal uses."""


@dataclass(frozen=True, slots=True, eq=False)
class DayTable:
    """What is known of a list's names at one day's close, one row for each name."""

    day: date
    names: tuple[str, ...]
    """The names on the list that day."""
    sectors: tuple[str | None, ...]
    factor_ids: tuple[str, ...]
    factors: FloatArray
    """Each name's factor values, one column for each of `factor_ids`."""
    ranks: FloatArray
    """The same factors as ranks from 0 to 1 inside the name's sector, by size alone."""
    sessions: tuple[date, ...]
    returns: FloatArray
    """One row for each of `sessions`, oldest first, and one column for each name."""
    score_ids: tuple[str, ...]
    scores: FloatArray
    """Each name's scores, one column for each installed model in `score_ids`."""

    def __post_init__(self) -> None:
        """Refuse a table whose blocks do not match its own rows and columns."""
        names, factors = len(self.names), len(self.factor_ids)
        shapes = {
            "factors": (names, factors),
            "ranks": (names, factors),
            "returns": (len(self.sessions), names),
            "scores": (names, len(self.score_ids)),
        }
        wrong = [name for name, shape in shapes.items() if getattr(self, name).shape != shape]
        if wrong or len(self.sectors) != names or len(set(self.names)) != names:
            raise ValueError(f"strategy_day.shape_invalid: {', '.join(wrong) or 'names'}")

    def message(self, asked: int, held: Mapping[str, float]) -> bytes:
        """The day as its child reads it, bound to the question's number, with what the part
        due that day holds."""
        blocks = [
            np.ascontiguousarray(block, dtype="<f8")
            for block in (self.factors, self.ranks, self.returns, self.scores)
        ]
        header = {
            "id": asked,
            "date": self.day.isoformat(),
            "names": self.names,
            "sectors": self.sectors,
            "factor_ids": self.factor_ids,
            "sessions": [session.isoformat() for session in self.sessions],
            "score_ids": self.score_ids,
            "held": dict(held),
            "bytes": sum(block.nbytes for block in blocks),
        }
        return b"".join((json.dumps(header).encode(), b"\n", *(b.data for b in blocks)))


def sector_ranks(factors: FloatArray, sectors: Sequence[str | None]) -> FloatArray:
    """Each value's place from 0, the smallest, to 1 among its sector's that day: equal values
    share their middle place, and a sector's only value stands at 0.5. Missing where the value or
    the name's sector is."""
    ranks = np.full(factors.shape, np.nan)
    for sector in dict.fromkeys(name for name in sectors if name is not None):
        rows = np.flatnonzero([name == sector for name in sectors])
        order = np.argsort(factors[rows], axis=0, kind="stable")  # a missing value sorts last
        ordered = np.take_along_axis(factors[rows], order, axis=0)
        place = np.broadcast_to(np.arange(len(rows))[:, None], ordered.shape)
        begins = np.ones(ordered.shape, dtype=bool)
        begins[1:] = ordered[1:] != ordered[:-1]
        ends = np.ones(ordered.shape, dtype=bool)
        ends[:-1] = begins[1:]
        first = np.maximum.accumulate(np.where(begins, place, 0), axis=0)
        last = np.minimum.accumulate(np.where(ends, place, len(rows))[::-1], axis=0)[::-1]
        known = np.isfinite(ordered)
        widest = known.sum(axis=0) - 1
        shared = np.where(widest > 0, (first + last) / 2 / np.maximum(widest, 1), 0.5)
        placed = np.empty(ordered.shape)
        np.put_along_axis(placed, order, np.where(known, shared, np.nan), axis=0)
        ranks[rows] = placed
    return ranks


class Day:
    """What a strategy's file may know at one day's close."""

    def __init__(self, header: Mapping[str, Any], block: bytearray) -> None:
        """Build a day's tables over its block of numbers, which this day owns: what a file
        changes in one reaches no other day."""
        import pandas as pd  # lazy: the Host that writes a day needs none

        names, sessions = pd.Index(header["names"]), pd.DatetimeIndex(header["sessions"])
        numbers: FloatArray = np.frombuffer(block, dtype="<f8")
        start = 0

        def table(index: pd.Index, columns: pd.Index) -> pd.DataFrame:
            nonlocal start
            size = len(index) * len(columns)
            values = numbers[start : start + size].reshape(len(index), len(columns))
            start += size
            return pd.DataFrame(values, index=index, columns=columns, copy=False)

        factors, scores = pd.Index(header["factor_ids"]), pd.Index(header["score_ids"])
        self.date = date.fromisoformat(header["date"])
        self.names = names
        """The names on the list that day."""
        self.factors = table(names, factors)
        """Each name's factor values at the close: a row for a name, a column for a factor."""
        self.ranks = table(names, factors)
        """The same factors as ranks from 0 to 1 inside each sector, by size alone: which end is
        better is the file's to say."""
        self.returns = table(sessions, names)
        """The last sessions' returns: a row for a session, oldest first, a column for a name."""
        self.scores = table(names, scores)
        """The installed models' scores: a row for a name, a column for a model."""
        self.sector = pd.Series(header["sectors"], index=names, dtype="str")
        """Each name's sector, missing where none is known."""
        self.held = pd.Series(header["held"], dtype="float64")
        """What the part due today holds: each held name's share of that part."""


__all__ = ["GIVES", "Day", "DayTable", "sector_ranks"]
