"""What a strategy's file learns from: when a fit is due, and the past days it is given.

A file with `fit(day)` says at its top how often it learns, and in `fit` how many past sessions it
learns from and how far ahead. Both are read from its text (`strategy_file`), so what a fit needs
is known before anything is read. The first fit is due on the first day the file is asked for, and
the next by the calendar's quarter or by a number of sessions since the last one was due.

`PastDays` is one fit's table: a row for each name on each past day, with that day's ranks and the
return that followed, known by the fit's close. It goes to the fit's own child as a file in that
child's folder and nowhere else. The child that answers `positions` never has it.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Final, NamedTuple

import numpy as np
import numpy.typing as npt

from alphalattice.control.task_control.strategy_day import FloatArray, label_end
from alphalattice.control.task_control.strategy_guard import StrategyRefused
from alphalattice.kernel.identity import canonical_json, integrity_blake3, tagged_blake3

type CodeArray = npt.NDArray[np.int32]

QUARTER: Final = "quarter"
LEAST_EVERY, MOST_EVERY = 21, 252
"""How many sessions may lie between two fits: a month to a year."""
LEAST_SESSIONS, MOST_SESSIONS = 60, 2520
"""How many past sessions a fit may learn from: a quarter to ten years."""
MOST_AHEAD: Final = 252
"""How many sessions the return that followed may run, at most a year."""
LARGEST_TABLE: Final = 2_000_000_000
"""The most bytes a fit's table may have: all the memory its child may hold."""
TOO_LARGE: Final = "task_control.strategy_table_too_large"


@dataclass(frozen=True, slots=True)
class Learns:
    """How a file learns, as its own text says."""

    every: str | int
    """`quarter`, or the sessions from one fit to the next."""
    sessions: int
    """How many past days a fit learns from."""
    ahead: int
    """The return that followed a day runs from the next open over this many sessions."""
    uses_folds: bool = False
    """The file searches over forward training folds."""

    def training_end(self, fit: int) -> int:
        """The first feature session whose label would be too late for this fit.

        A search uses labels ending strictly before the fit session. A fit without folds can
        still use that morning's known open.
        """
        return fit + int(not self.uses_folds) - label_end(0, self.ahead)

    @property
    def needed(self) -> int:
        """How many sessions lie before the first day a fit can be made on."""
        return self.sessions - self.training_end(0)


class PastBlock(NamedTuple):
    """One past day's rows, each a name whose return is known."""

    names: CodeArray
    """Each row's place in the table's `names`."""
    ranks: FloatArray
    followed: FloatArray


@dataclass(frozen=True, slots=True)
class WrittenPast:
    """A fit's table on the disk, for its child to be given."""

    path: Path
    header: Mapping[str, Any]
    digest: str
    """Its header and its bytes as one identity."""


@dataclass(frozen=True, slots=True, eq=False)
class PastDays:
    """What one fit learns from."""

    learns: Learns
    factor_ids: tuple[str, ...]
    sessions: tuple[date, ...]
    names: tuple[str, ...]
    """Every name on the list on any of the sessions."""
    rows: int
    left_out: int
    """The names, day by day, whose return was not known by the fit's close, or never came."""
    revisions: str
    """Which version of each input its days and their returns were read from, as one hash."""
    blocks: Callable[[], Iterator[PastBlock]]
    """Reads each session's rows, in order."""

    @contextmanager
    def written(self, folder: Path) -> Iterator[WrittenPast]:
        """The table as a file of `folder`, gone afterwards.

        Raises:
            StrategyRefused: `task_control.strategy_table_too_large`, with its size.
        """
        size = self.rows * (8 * len(self.factor_ids) + 16)
        if size > LARGEST_TABLE:
            raise StrategyRefused(TOO_LARGE, f"its past days are {size / 1e9:.1f} GB")
        header = {
            "sessions_asked": self.learns.sessions,
            "ahead": self.learns.ahead,
            "factor_ids": self.factor_ids,
            "sessions": [session.isoformat() for session in self.sessions],
            "names": self.names,
            "rows": self.rows,
        }
        digest = integrity_blake3(canonical_json(header).encode())
        path = folder / "past.table"
        followed, places, counts = [], [], []
        try:
            with path.open("wb") as table:
                for block in self.blocks():
                    ranks = block.ranks.astype("<f8").tobytes()
                    digest.update(ranks)
                    table.write(ranks)
                    followed.append(block.followed)
                    places.append(block.names)
                    counts.append(len(block.names))
                for lane in (
                    np.concatenate(followed).astype("<f8"),
                    np.repeat(np.arange(len(counts)), counts).astype("<i4"),
                    np.concatenate(places).astype("<i4"),
                ):
                    digest.update(lane.tobytes())
                    table.write(lane.data)
            if sum(counts) != self.rows:
                raise ValueError("strategy_learning.rows_differ")
            yield WrittenPast(path, header, tagged_blake3(digest))
        finally:
            path.unlink(missing_ok=True)  # its child may have taken it


def due_days(every: str | int, sessions: Sequence[date]) -> tuple[date, ...]:
    """The days a fit is due among sessions that follow each other, the first of them one."""
    if every != QUARTER:
        return tuple(sessions[:: int(every)])
    due: list[date] = []
    for session in sessions:
        if not due or _quarter(session) != _quarter(due[-1]):
            due.append(session)
    return tuple(due)


def _quarter(day: date) -> tuple[int, int]:
    return day.year, (day.month - 1) // 3


__all__ = [
    "LEAST_EVERY",
    "LEAST_SESSIONS",
    "MOST_AHEAD",
    "MOST_EVERY",
    "MOST_SESSIONS",
    "QUARTER",
    "TOO_LARGE",
    "Learns",
    "PastBlock",
    "PastDays",
    "WrittenPast",
    "due_days",
]
