"""The list a file names on one day it runs: who is on it, and whether the file may be asked.

The day's list is the one its judge would read (`named_list`), and it is held to what the judge
holds a list to. One that falls short is never filled from another list: the file is not asked and
its book stays as it was.
"""

from __future__ import annotations

from collections.abc import Collection
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

from alphalattice.capabilities.data.errors import DataError
from alphalattice.control.task_control.file_list import FileList, Form
from alphalattice.foundation.feature_engine.runtime.file_lists import (
    NOT_HELD,
    NamedList,
    industries_on,
    require_enough,
)
from alphalattice.foundation.feature_engine.runtime.strategy_days import (
    ListOver,
    named_list,
)
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
from alphalattice.foundation.market_data_ops.storage.world_companies import list_told_on
from alphalattice.investment.portfolio_strategy_lab.application.file_day import DayList, NoAnswer
from alphalattice.investment.portfolio_strategy_lab.application.list_trial import (
    lacking,
    require_industries,
    too_many_lacking,
)

if TYPE_CHECKING:
    from alphalattice.foundation.feature_engine.catalog.contracts import FeatureCatalog


class ListOfDay(NamedTuple):
    """A named list on one day."""

    named: NamedList
    judged_on: DayList
    short: NoAnswer | None
    """What it lacks for its file to be asked; None where it lacks nothing."""


def list_of_day(
    workspace: Path,
    catalog: FeatureCatalog,
    of: FileList,
    day: date,
    *,
    now_us: int,
    across: bool = False,
    standing: Collection[str] = (),
) -> ListOfDay:
    """The list `of` a file's line on `day`, as the file's judge reads it.

    Args:
        workspace: The prepared workspace.
        catalog: The factors a day holds.
        of: The list.
        day: A closed session.
        now_us: The request's own moment, in microseconds.
        across: Whether its names are ranked across the whole list.
        standing: The listings a book that runs on it is kept by.
    """
    short: NoAnswer | None = None
    try:
        named = named_list(
            workspace, of, (day,), now_us=now_us, lived={}, across=across, standing=standing
        )
    except DataError as error:
        if error.failure.code != NOT_HELD:
            raise
        # An industry nobody is in any more is a list of none.
        named = NamedList({day: ()}, {}, across=across)
        short = NoAnswer(NOT_HELD, f"The list {of.line!r} names nobody on {day}: {error}.")
    lacks = lacking(workspace, catalog, named, now_us, {})
    held = len(named.members[day])
    if short is None and (missing := too_many_lacking(named, lacks)):
        short = NoAnswer(
            "strategy_judge.list_not_prepared",
            f"More than a tenth of the list {of.line!r} has no price or no factor here on {day}:"
            f" {missing}.",
        )
    told = None
    if short is None and named.at is not None:
        if of.form is Form.INDEX:
            told = list_told_on(of.value, named.at.known[day])
        try:
            require_enough(named)
            if not across:
                store = MarketDataRepository(workspace)
                require_industries(named, industries_on(named.members, named.at.known, store))
        except DataError as error:
            short = NoAnswer(error.failure.code, f"The list {of.line!r} falls short: {error}.")
    return ListOfDay(
        named,
        DayList(
            line=of.line,
            members=ListOver.of(of.line, named.members, (day,)).members,
            held=held,
            not_held=named.not_held.names,
            lacking=lacks.names,
            told=told,
        ),
        short,
    )


__all__ = ["ListOfDay", "list_of_day"]
