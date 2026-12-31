"""The past days a strategy's file learns from, read from its workspace.

A fit made on a day learns from the sessions before it, each as `strategy_days` gives it: its own
names, with their ranks at that close. Beside each name stands the return that followed: from the
open after that day, over so many sessions, to an open the fit's day has had. A holding is entered
and left at the open too. The return has the splits and dividends between, and is missing where
one of those sessions has no price: a name that stopped trading is counted and never guessed.

A fit has the clock of the day it is made on. On a day the workspace lived through, everything it
learns is read as it stood then: a price corrected later enters the next fit and changes no earlier
one. On any other day it is read from the history as fetched later, corrections included, as the
day itself is. Either way no return that ended after the fit's own open is learned from.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import date
from functools import partial
from itertools import groupby
from pathlib import Path
from typing import TYPE_CHECKING, BinaryIO, Final

import numpy as np

from alphalattice.capabilities.data.errors import DataError
from alphalattice.control.task_control.file_list import FileList
from alphalattice.control.task_control.strategy_day import FloatArray, label_end
from alphalattice.control.task_control.strategy_learning import (
    CodeArray,
    Learns,
    PastBlock,
    PastDays,
)
from alphalattice.foundation.feature_engine.runtime.strategy_days import (
    RETURNS,
    DayRevisions,
    StrategyDay,
    closed_sessions,
    known_at,
    listed,
    named_list,
    open_returns,
    sessions_held,
    strategy_days,
)
from alphalattice.kernel.identity import canonical_json, identity_blake3, tagged_blake3

if TYPE_CHECKING:
    from alphalattice.foundation.feature_engine.catalog.contracts import FeatureCatalog
    from alphalattice.markets import Market

_READ: Final = "past-days.partial"
"""The ranks of every day read so far, in the caller's own folder while its fits are made."""


@dataclass(frozen=True, slots=True)
class _Kept:
    """One past day whose ranks are on the disk."""

    starts: int
    names: tuple[str, ...]
    columns: CodeArray
    """Each name's place among the listings the returns are of."""
    revisions: DayRevisions


def past_days(
    workspace: Path,
    catalog: FeatureCatalog,
    learns: Learns,
    fits: Sequence[date],
    folder: Path,
    *,
    now_us: int,
    lived: Mapping[date, int],
    of: FileList | None = None,
    across: bool = False,
) -> Iterator[tuple[StrategyDay, PastDays]]:
    """Each day of `fits`, in order, with what a fit made on it learns from. Days that several
    fits know alike are read once, and each table is read from the disk only while it is the last
    one given.

    Args:
        workspace: The prepared workspace.
        catalog: The factors its days hold.
        learns: How many sessions, and how far ahead.
        fits: The days a fit is due.
        folder: Where the days read are kept until the last fit is made.
        now_us: The request's own moment, in microseconds.
        lived: The moment of each day's own book (`lived_days`).
        of: The list the file names; None for the workspace's own.
        across: Whether that list's names are ranked across all of it.

    Raises:
        DataError: A day can no longer be read as it was known, or too few lie before a fit.
    """
    venue = None if of is None else of.venue
    try:
        known = known_at(workspace, fits, now_us=now_us, lived=lived, of=venue)
        for known_us, alike in groupby(fits, key=known.__getitem__):
            before = {day: at for day, at in lived.items() if at <= known_us}
            with (folder / _READ).open("w+b") as kept:
                yield from _known(
                    *(workspace, catalog, learns, tuple(alike), kept),
                    known_us=known_us,
                    lived=before,
                    of=of,
                    across=across,
                    venue=venue,
                )
    finally:
        (folder / _READ).unlink(missing_ok=True)


def _known(
    workspace: Path,
    catalog: FeatureCatalog,
    learns: Learns,
    fits: tuple[date, ...],
    kept: BinaryIO,
    *,
    known_us: int,
    lived: Mapping[date, int],
    of: FileList | None,
    across: bool,
    venue: Market | None,
) -> Iterator[tuple[StrategyDay, PastDays]]:
    began = sessions_held(workspace, of=venue)[0]
    sessions = closed_sessions(began, fits[-1], known_us=known_us, of=venue)
    places = {session: place for place, session in enumerate(sessions)}
    begins = places[fits[0]] - learns.needed
    if begins < RETURNS:
        raise DataError(
            f"{learns.sessions} sessions to learn from, and {learns.needed - learns.sessions}"
            f" more for the return"
            f" that followed, do not lie between the workspace's second year and"
            f" {fits[0].isoformat()}",
            code="strategy_days.too_little_to_learn_from",
        )
    asked = sessions[begins:]
    on = None
    if of is not None:
        on = named_list(workspace, of, asked, now_us=known_us, lived=lived, across=across)
    members = listed(workspace, asked, now_us=known_us, lived=lived) if on is None else on.members
    listings = tuple(sorted({name for day in members.values() for name in day}))
    returns = open_returns(workspace, listings, asked, known_us=known_us, of=venue)
    days: list[_Kept] = []
    reading = strategy_days(workspace, catalog, asked, now_us=known_us, lived=lived, on=on)
    for fit in fits:
        end = places[fit] - begins
        while len(days) <= end:
            day = next(reading)
            columns = np.searchsorted(listings, day.listings).astype(np.int32)
            days.append(_Kept(kept.tell(), day.table.names, columns, day.revisions))
            kept.write(np.ascontiguousarray(day.table.ranks).data)
        learned = slice(end - learns.needed, learns.training_end(end))
        yield (
            day,
            _table(
                learns,
                tuple(catalog.factor_ids),
                asked[learned],
                days[learned],
                returns_that_followed(returns, learned.start, learned.stop, learns.ahead),
                known_us,
                kept,
            ),
        )


def returns_that_followed(returns: FloatArray, first: int, end: int, ahead: int) -> FloatArray:
    """The return after each of the sessions `first` to `end`, from the next open over `ahead`
    sessions, for each name; missing where any session of it is.

    Args:
        returns: Each session's return, from the open before it to its own.
    """
    grown = np.ones((end - first, returns.shape[1]))
    for at in range(label_end(first, 1), label_end(first, ahead) + 1):
        # One after another, so a longer span gives the same bytes.
        grown *= 1.0 + returns[at : at + len(grown)]
    return grown - 1.0


def _table(
    learns: Learns,
    factor_ids: tuple[str, ...],
    sessions: Sequence[date],
    days: Sequence[_Kept],
    followed: FloatArray,
    known_us: int,
    kept: BinaryIO,
) -> PastDays:
    read = {"returns_known_us": known_us, "days": [asdict(day.revisions) for day in days]}
    known = [np.isfinite(row[day.columns]) for row, day in zip(followed, days, strict=True)]
    rows = sum(int(on.sum()) for on in known)
    names = tuple(sorted({name for day in days for name in day.names}))
    return PastDays(
        learns=learns,
        factor_ids=factor_ids,
        sessions=tuple(sessions),
        names=names,
        rows=rows,
        left_out=sum(len(on) for on in known) - rows,
        revisions=tagged_blake3(identity_blake3(canonical_json(read).encode())),
        blocks=partial(_blocks, days, known, followed, names, len(factor_ids), kept),
    )


def _blocks(
    days: Sequence[_Kept],
    known: Sequence[np.ndarray[tuple[int], np.dtype[np.bool_]]],
    followed: FloatArray,
    names: tuple[str, ...],
    factors: int,
    kept: BinaryIO,
) -> Iterator[PastBlock]:
    place = {name: at for at, name in enumerate(names)}
    end = kept.tell()
    try:
        for day, on, row in zip(days, known, followed, strict=True):
            kept.seek(day.starts)
            ranks = np.fromfile(kept, dtype=np.float64, count=len(day.names) * factors)
            yield PastBlock(
                np.array([place[name] for name in day.names], dtype=np.int32)[on],
                ranks.reshape(-1, factors)[on],
                row[day.columns][on],
            )
    finally:
        kept.seek(end)


__all__ = ["past_days", "returns_that_followed"]
