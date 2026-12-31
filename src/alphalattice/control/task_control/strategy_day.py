"""One day of a file: the table its Host sends, and the `day` the file is given.

A day is one line of JSON, which names its rows and columns, followed by one block of numbers:
factor values, their ranks, the returns and the models' scores, each a little-endian float64
matrix in row order. The Host writes it (`DayTable.message`); the strategy's guarded child reads
it (`Day`) as tables over the same numbers. A missing value is NaN. The kept tables a file names
come after them, each its own matrix (`DayRows`); a day of a file that names none is as it was.

What the file's last `fit` returned follows the numbers as bytes, on the first day that has it. A
day that `fit` is asked for names a file of past days beside it (`FitDay.learn`).
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date
from typing import TYPE_CHECKING, Any, Final

import numpy as np
import numpy.typing as npt

if TYPE_CHECKING:
    import pandas as pd

type FloatArray = npt.NDArray[np.float64]
type BoolArray = npt.NDArray[np.bool_]

FEWEST: Final = 5
"""The fewest names a sector has for one to be measured against it, as for every factor."""
TUNING_BYTES: Final = 4096
"""The most a fit's settings and validation results may take beside its model."""


def label_end(row: int, ahead: int) -> int:
    """The last open used in a row's return, starting at the next session's open."""
    return row + ahead + 1


def checked_tuning(report: Any) -> dict[str, Any]:
    """Read the recorded search results without opening the fit's model."""
    fields = {"tried", "chosen", "score", "first", "first_score", "nearby"}
    if (
        not isinstance(report, dict)
        or report.keys() != fields
        or type(report["tried"]) is not int
        or report["tried"] < 1
        or not isinstance(report["chosen"], dict)
        or not isinstance(report["first"], dict)
        or type(report["score"]) not in (float, int)
        or type(report["first_score"]) not in (float, int)
        or not isinstance(report["nearby"], list)
        or any(
            not isinstance(one, dict)
            or one.keys() != {"settings", "score"}
            or not isinstance(one["settings"], dict)
            or type(one["score"]) not in (float, int)
            for one in report["nearby"]
        )
    ):
        raise ValueError("past_days.tuning_invalid: give settings and their validation scores")
    encoded = json.dumps(report, allow_nan=False)
    if len(encoded.encode()) > TUNING_BYTES:
        raise ValueError("past_days.tuning_too_large: its report may hold at most 4 KB")
    return report


@dataclass(frozen=True, slots=True, eq=False)
class DayRows:
    """What a kept table says of a day's names: for each its newest row known by that close."""

    name: str
    """The table, as the file calls it."""
    columns: tuple[str, ...]
    names: tuple[str, ...]
    """The day's names in the order of the companies' own ids, a row each."""
    values: FloatArray
    stands: BoolArray
    """Which of the names have a row; the others' values are missing."""

    def of(self, names: Collection[str]) -> DayRows:
        """The rows of these names alone."""
        own = [at for at, name in enumerate(self.names) if name in names]
        kept = tuple(self.names[at] for at in own)
        return replace(self, names=kept, values=self.values[own], stands=self.stands[own])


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
    """The same factors as ranks from 0 to 1 inside the name's sector, by size alone; none where
    the sector has fewer than five names."""
    sessions: tuple[date, ...]
    returns: FloatArray
    """One row for each of `sessions`, oldest first, and one column for each name."""
    score_ids: tuple[str, ...]
    scores: FloatArray
    """Each name's scores, one column for each installed model in `score_ids`."""
    tables: tuple[DayRows, ...] = ()
    """What the kept tables a file names say that day."""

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

    def traded_for(self, sessions: int | None) -> DayTable:
        """The day of the names that had traded for so many sessions by its close; all of them
        for None. A name's place in its sector stays the one it has beside the whole list."""
        if sessions is None or sessions < 2:
            return self
        seen = np.isfinite(self.returns)
        since = np.where(seen.any(axis=0), len(self.sessions) - seen.argmax(axis=0), 0)
        own = np.flatnonzero(since >= sessions - 1)
        if len(own) == len(self.names):
            return self
        return replace(
            self,
            names=tuple(self.names[place] for place in own),
            sectors=tuple(self.sectors[place] for place in own),
            factors=self.factors[own],
            ranks=self.ranks[own],
            returns=self.returns[:, own],
            scores=self.scores[own],
            tables=tuple(one.of({self.names[place] for place in own}) for one in self.tables),
        )

    def message(
        self,
        asked: int,
        held: Mapping[str, float] | None,
        *,
        model: bytes | None = None,
        past: Mapping[str, Any] | None = None,
    ) -> bytes:
        """The day as its child reads it, bound to the question's number, with what the part
        due that day holds, where the file holds any; the `model` it is the first to have; and
        for a fit its `past`."""
        blocks = [
            np.ascontiguousarray(block, dtype="<f8")
            for block in (
                *(self.factors, self.ranks, self.returns, self.scores),
                *(one.values for one in self.tables),
            )
        ]
        header = {
            "id": asked,
            "date": self.day.isoformat(),
            "names": self.names,
            "sectors": self.sectors,
            "factor_ids": self.factor_ids,
            "sessions": [session.isoformat() for session in self.sessions],
            "score_ids": self.score_ids,
            "bytes": sum(block.nbytes for block in blocks),
        }
        if self.tables:
            header["tables"] = [
                {"name": one.name, "columns": one.columns, "names": one.names}
                for one in self.tables
            ]
        if held is not None:
            header["held"] = dict(held)
        if model is not None:
            header["model"] = len(model)
        if past is not None:
            header["past"] = dict(past)
        numbers = (block.data for block in blocks)
        return b"".join((json.dumps(header).encode(), b"\n", *numbers, model or b""))


def measured_sectors(sectors: Sequence[str | None]) -> list[str | None]:
    """Each name's sector, none for a name whose sector has fewer than five that day."""
    names = Counter(sectors)
    return [sector if names[sector] >= FEWEST else None for sector in sectors]


class Day:
    """What a file may know at one day's close."""

    def __init__(
        self,
        header: Mapping[str, Any],
        block: bytearray,
        model: Callable[[], object] | None = None,
    ) -> None:
        """Build a day's tables over its block of numbers, which this day owns: what a file
        changes in one reaches no other day. `model` reads what its last fit returned."""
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
        ranks, sectors = table(names, factors), header["sectors"]
        # A day no sector is known on has neither, and says so when asked, unless its names are
        # ranked across the whole list.
        if any(sectors) or np.isfinite(ranks.to_numpy()).any():
            self.ranks = ranks
            """The same factors as ranks from 0 to 1 inside each sector, or across a list that is
            one sector or short of a hundred names, by size alone: which end is better is the
            file's to say."""
        self.returns = table(sessions, names)
        """The last sessions' returns: a row for a session, oldest first, a column for a name."""
        if len(scores):
            self.scores = table(names, scores)
            """The installed models' scores: a row for a name, a column for a model."""
        if "tables" in header:
            self.tables = {
                one["name"]: table(pd.Index(one["names"]), pd.Index(one["columns"]))
                for one in header["tables"]
            }
            """The kept tables the file names: of each a row for a name, its newest known by the
            close, in the order of the companies' own ids; a name with no row is missing there."""
        if any(sectors):
            self.sector = pd.Series(sectors, index=names, dtype="str")
            """Each name's sector, missing where none is known."""
        if "held" in header:
            self.held = pd.Series(header["held"], dtype="float64")
            """What the part due today holds: each held name's share of that part."""
        self._read_model = model
        self._model: object = None

    def __getattr__(self, name: str) -> Any:
        """Refuse what this day does not have, with the way on where it is a sector's."""
        words = f"{type(self).__name__!r} object has no attribute {name!r}"
        if name == "model":
            words = "day has no model: this file has no fit"
        elif name == "tables":
            words = 'day has no tables: name them at the file\'s top, tables = {"T": ["score"]}'
        elif name in ("ranks", "sector"):
            words = (
                f"the sectors of {self.date} are not known, so the day has no {name}; rank the"
                " list itself instead: day.factors[factor].rank(pct=True)"
            )
        raise AttributeError(words, name=name, obj=self)

    def gives(self) -> str:
        """What a file finds on this day, in the words a refusal uses."""
        found = [name for name in vars(self) if not name.startswith("_")]
        return ", ".join([*found, *(["model"] if self._read_model else [])])

    @property
    def model(self) -> Any:
        """What the file's last `fit` returned: this day's own copy of it."""
        if self._read_model is None:
            raise AttributeError  # `__getattr__` says it
        if self._model is None:
            self._model = self._read_model()
        return self._model


class FitDay(Day):
    """The day a file's `fit` is asked for, with the past it learns from."""

    def __init__(self, header: Mapping[str, Any], block: bytearray) -> None:
        """Build the day, and keep where its past days are."""
        super().__init__(header, block)
        self._past = header["past"]
        self.fixed_settings: dict[str, Any] | None = self._past.get("fixed_settings")
        self._session_codes: npt.NDArray[Any] | None = None
        self.tuning: dict[str, Any] | None = None

    def gives(self) -> str:
        """What a file finds on the day of a fit."""
        return f"{super().gives()}, learn, folds, report_tuning"

    def folds(self, n: int = 3) -> tuple[tuple[npt.NDArray[np.intp], npt.NDArray[np.intp]], ...]:
        """Return expanding train and later validation indices for the rows of `learn`.

        Split by whole sessions, with the file's label horizon purged before each validation
        block. Empty sessions still count toward that gap.
        """
        if type(n) is not int or n < 1:
            raise ValueError("past_days.folds_invalid: n must be a positive integer")
        if self.fixed_settings is not None:
            raise ValueError("past_days.tuning_invalid: use the settings chosen before judgement")
        past = self._past
        total, ahead, rows = len(past["sessions"]), past["ahead"], past["rows"]
        label_span = label_end(0, ahead)
        needed = (n + 1) * (label_span + 1)
        if total < needed:
            raise ValueError(
                f"past_days.folds_too_few: folds({n}) needs {needed} sessions, has {total}"
            )
        width = total // (n + 1)
        if self._session_codes is None:
            self.learn(sessions=past["sessions_asked"])
        codes = self._session_codes
        assert codes is not None
        indices = np.arange(rows, dtype=np.intp)
        folds: list[tuple[npt.NDArray[np.intp], npt.NDArray[np.intp]]] = []
        for start in range(total - width * n, total, width):
            train_end, test_start, test_end = codes.searchsorted(
                [start - label_span, start, start + width - label_span]
            )
            if not train_end or test_start == test_end:
                raise ValueError(f"past_days.folds_empty: fold {len(folds) + 1} has no usable rows")
            folds.append((indices[:train_end], indices[test_start:test_end]))
        return tuple(folds)

    def report_tuning(self, report: dict[str, Any]) -> None:
        """Keep what this fit tried and chose beside its bytes, using only training folds."""
        if self.fixed_settings is not None:
            raise ValueError("past_days.tuning_invalid: this refit uses the first search's report")
        self.tuning = checked_tuning(report)

    def learn(self, *, sessions: int, ahead: int | None = None) -> tuple[pd.DataFrame, pd.Series]:
        """The past days: their ranks, a row for each name on each day and a column for each
        factor, and the return that followed each row, from the next open over `ahead` sessions,
        which a file whose top says it leaves out here."""
        import pandas as pd  # lazy: the Host that writes a day needs none

        past = self._past
        if (sessions, ahead or past["ahead"]) != (past["sessions_asked"], past["ahead"]):
            raise ValueError("learn is asked for what the file's text says")
        rows, factors = past["rows"], pd.Index(past["factor_ids"])
        start = 0

        def lane(kind: str, count: int) -> Any:
            nonlocal start
            found: npt.NDArray[Any] = np.fromfile(
                past["path"], dtype=kind, count=count, offset=start
            )
            start += found.nbytes
            return found

        ranks = lane("<f8", rows * len(factors)).reshape(rows, len(factors))
        followed, days, names = lane("<f8", rows), lane("<i4", rows), lane("<i4", rows)
        index = pd.MultiIndex(
            levels=[list(pd.DatetimeIndex(past["sessions"])), past["names"]],
            codes=[days, names],
            names=["date", "name"],
        )
        self._session_codes = index.codes[0]
        table = pd.DataFrame(ranks, index=index, columns=factors, copy=False)
        return table, pd.Series(followed, index=index, name="followed")


__all__ = ["FEWEST", "Day", "DayRows", "DayTable", "FitDay", "measured_sectors"]
