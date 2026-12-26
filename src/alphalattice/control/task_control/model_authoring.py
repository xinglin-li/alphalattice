"""`model new` and `model check`: the file a model starts from, and its exam.

`model new <name>` writes `models/<name>.py`, a ridge over every factor that learns each quarter
and works as it stands. `model check <name>` asks a file to score made-up days: a dozen whose
names come and go, then one for each factor on which no name has that factor, as happens when a
source is late. A file may score some names or none on such a day; it may not break. How a file is
written, asked twice and kept is every kind's (`file_exam`).
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping, Sequence
from pathlib import Path
from typing import Any, Final

import numpy as np

from alphalattice.control.task_control import file_exam
from alphalattice.control.task_control.model_file import MODEL, ModelFile, checked_scores
from alphalattice.control.task_control.strategy_child import StrategyChild
from alphalattice.control.task_control.strategy_day import DayTable
from alphalattice.control.task_control.strategy_guard import ANSWER, StrategyRefused

START: Final = '''"""Weigh every factor by what the last years taught.

`alphalattice model check {file}` runs this file on a few made-up days and says what to change.

scores(day) is asked once for each day, at its close. It answers a number for each name: the
larger, the more the name is meant to earn beside the others from the next open, over the `ahead`
sessions the file names. A name it leaves out, or whose number is missing, has no score that day.
`day` gives:

    day.date      the day
    day.names     the names on the list that day
    day.factors   each name's factor values, a column for each factor: day.factors["vol_63"]
    day.ranks     the same factors as ranks from 0 to 1 inside the name's sector, 1 the largest;
                  missing in a sector of fewer than five names
    day.sector    each name's sector: day.sector[name]
    day.returns   the last 252 sessions' returns: a row for a session, a column for a name
    day.model     what fit(day) returned the last time it was asked: this day's own copy

fit(day) is asked on the first day, then at the pace `fit_every` names: "quarter", or a number of
sessions from 21 to 252. In it, `x, y = day.learn(sessions=1260)` gives the past days, once and
with the number written out: x their ranks, a row for each name on each day, and y the return that
followed over `ahead` sessions, only where it was known by then. What it returns, at most 16 MB,
is kept as day.model until the next fit. A fit that fails keeps the last one. A model that learns
nothing has no fit and no `fit_every`.

factors, ranks and returns are pandas DataFrames; sector is a Series by name. A value can be
missing, and some days a whole factor is. Nothing else can be opened: no other file, no network,
no other day. Keep nothing between days: each answer comes from its own day alone. numpy, pandas,
scipy, scikit-learn and statsmodels can be imported. `alphalattice model new` printed what each
factor measures.
"""

import numpy as np
import pandas as pd

name = "Slow ridge"
universe = "us-current-index-research"  # the list whose names it scores: the workspace's own
ahead = 21  # how many sessions its scores look forward
fit_every = "quarter"  # how often fit(day) is asked

PENALTY = 0.01


def fit(day):
    x, y = day.learn(sessions=1260)
    columns, y = x.columns, y.to_numpy()
    x = np.nan_to_num(x.to_numpy(), nan=0.5)
    x -= x.mean(axis=0)
    slope = np.linalg.solve(
        x.T @ x / len(x) + PENALTY * np.eye(len(columns)), x.T @ (y - y.mean()) / len(x)
    )
    return pd.Series(slope, index=columns)


def scores(day):
    return day.ranks.fillna(0.5) @ day.model
'''
"""The file `model new` writes, one that passes its check as it stands."""


def model_child(source: bytes, scratch: Path) -> StrategyChild:
    """A model's own guarded child: the one every file runs in, asked for its scores."""
    return StrategyChild(source, scratch, asks=MODEL.asks)


def new_model(workspace: Path, name: str, factors: Mapping[str, str]) -> dict[str, Any]:
    """`model new`: write a model's file that runs as it stands (`file_exam.write_new`)."""
    return file_exam.write_new(workspace, MODEL, name, START, factors)


def check_model_file(
    workspace: Path,
    name: str,
    factors: Collection[str],
    *,
    child: Callable[[bytes, Path], file_exam.Asked] = model_child,
) -> dict[str, Any]:
    """`model check`: run a model's file on made-up days, stopping at the first fault
    (`file_exam.check_file`).

    Args:
        workspace: The workspace whose `models/<name>.py` is checked.
        name: The file's name, without `.py`.
        factors: The factors a day gives.
        child: Runs the file; its own guarded child when omitted.
    """
    return file_exam.check_file(workspace, MODEL, name, lambda file: _exam(file, factors, child))


def _exam(
    model: ModelFile, factors: Collection[str], child: Callable[[bytes, Path], file_exam.Asked]
) -> dict[str, Any]:
    """Ask the file to score every made-up day; an ordinary one has a score at least."""
    days = [*file_exam.sample_days(factors, file_exam.DAYS), *_days_without(factors)]
    scored: list[int] = []

    def ask(child: file_exam.Asked, number: int) -> dict[str, float]:
        return scores(child, days[number])

    def count(number: int, found: dict[str, float]) -> None:
        if number >= file_exam.DAYS:
            return
        if not found:
            refused = StrategyRefused(ANSWER, "it scored no name")
            refused.day = days[number].day
            raise refused
        scored.append(len(found))

    cost = file_exam.asked_twice(model, days, child, ask, count)
    sample = {"days": len(days), "names": len(days[0].names), "fewest_scored": min(scored)}
    return {"ahead": model.ahead, "sample": sample, **cost}


def _days_without(factors: Collection[str]) -> Sequence[DayTable]:
    """A made-up day for each factor, on which no name has it."""
    days = file_exam.sample_days(factors, len(factors))
    for lane, day in enumerate(days):
        for table in (day.factors, day.ranks):
            table[:, lane] = np.nan
    return days


def scores(child: file_exam.Asked, day: DayTable) -> dict[str, float]:
    """A model's scores for a day, checked; a refusal says which day it was."""
    try:
        return checked_scores(child.shares(day, None), day.names)
    except StrategyRefused as refused:
        refused.day = day.day
        raise


__all__ = ["START", "check_model_file", "model_child", "new_model", "scores"]
