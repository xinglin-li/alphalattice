"""One try of a model's file in a workspace: its scores of every past day, and how they ranked
the returns that followed.

The span, the days, the fits and a stopped run are a strategy's (`strategy_trial`). A model holds
nothing, so no book stands behind its result. Each day's scores are read as a study reads its
own: their rank correlation with what each name earned over the next `ahead` sessions, from the
next open to an open, and what the names a book would hold earned above the rest.

A day is read when enough of its list has both a score and a return: a study's hundred names, or
four fifths of a shorter list. A day with fewer, or whose scores are all alike, is counted and
never guessed.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

import numpy as np

from alphalattice.capabilities.portfolio_backtesting.contracts import FloatArray
from alphalattice.capabilities.validation.chance import error_of, kept_together, spoken_from
from alphalattice.capabilities.validation.screening_statistics import spearman_rank_correlation
from alphalattice.control.task_control.file_list import read_list
from alphalattice.control.task_control.model_authoring import model_child, scores
from alphalattice.control.task_control.model_file import ModelFile
from alphalattice.control.task_control.strategy_day import label_end
from alphalattice.control.task_control.strategy_guard import ANSWER, StrategyRefused
from alphalattice.foundation.data_layer.history_file_results import ScoresResult
from alphalattice.foundation.data_layer.history_file_tries import Entered, RunningTry
from alphalattice.foundation.feature_engine.runtime.strategy_days import (
    StrategyDay,
    as_they_stood,
    closed_sessions,
    open_returns,
    sessions_held,
)
from alphalattice.foundation.feature_engine.runtime.strategy_training import returns_that_followed
from alphalattice.investment.alpha_research.evaluation.metrics import HELD_NAMES, RankReading
from alphalattice.investment.alpha_research.experiments.policies import load_alpha_metric_policy
from alphalattice.investment.portfolio_strategy_lab.application.list_trial import (
    by_the_whole,
    lacking,
    list_facts,
)
from alphalattice.investment.portfolio_strategy_lab.application.strategy_run import (
    AskedDay,
    DaysRun,
    KeptAnswers,
)
from alphalattice.investment.portfolio_strategy_lab.application.strategy_trial import (
    days_asked,
    from_kept,
    learned_by,
    learning_of,
    learns_on,
    versions_of,
)
from alphalattice.investment.portfolio_strategy_lab.reporting.model_scorecard import LATELY

if TYPE_CHECKING:
    from alphalattice.control.task_control.file_exam import Asked
    from alphalattice.control.task_control.strategy_day import DayTable
    from alphalattice.foundation.feature_engine.catalog.contracts import FeatureCatalog

JUDGE: Final = 1
"""The judge's version: one that would say something else of the same file takes the next."""
_SHARE: Final = 0.8
"""The share of its list a day is read on, for a list too short for a study's hundred names."""


class ModelRun(DaysRun[ModelFile]):
    """One model's file over the sessions of a span."""

    def ask(self, index: int) -> Mapping[str, float]:
        """The day's scores, each by its listing.

        Raises:
            StrategyRefused: What the file did wrong, with the day it did it on.
            HostStopping: The Host stops; every day answered so far is kept.
        """
        if index < self._begun:
            kept: Mapping[str, float] = self._kept.days[index]["asked"]
            return kept
        child, day = self._next(index)
        answered = self._answer(child, day.table, None)
        if index in self._drawn:
            self._asked[index] = AskedDay(day.table, None, answered)
        listing = dict(zip(day.table.names, day.listings, strict=True))
        found = {listing[name]: score for name, score in answered.items()}
        self._kept.keep(day.table.day, found, {})
        return found

    def _answer(
        self, child: Asked, day: DayTable, held: Mapping[str, float] | None
    ) -> Mapping[str, float]:
        return scores(child, day)

    def _as_answered(self, index: int, day: StrategyDay) -> AskedDay:
        called = dict(zip(day.listings, day.table.names, strict=True))
        asked = self._kept.days[index]["asked"]
        return AskedDay(day.table, None, {called[one]: score for one, score in asked.items()})


@dataclass(frozen=True, slots=True)
class DayRead:
    """How one day's scores ranked what followed."""

    names: int
    """How many of the list had a score and a return."""
    ranking: float | None
    """The rank correlation, from -1 to 1; None for a day not read."""
    first: float | None
    """What the names a book would hold earned above the rest; None when the list has no rest."""
    left_out: str | None = None
    """Why the day was not read: `too_few_names` or `no_order`."""
    unpriced: int = 0
    """How many had a score and no price at the end of what followed, and so no return."""


def read_day(reading: RankReading, scored: FloatArray, followed: FloatArray) -> DayRead:
    """Read one day of a list.

    Args:
        reading: A study's reading, whose own rule says what the first names earned.
        scored: Each name's score, missing where it has none.
        followed: What each earned over the sessions the model looks ahead, missing where one of
            them has no price.
    """
    both = np.isfinite(scored) & np.isfinite(followed)
    names, unpriced = int(both.sum()), int(np.isfinite(scored).sum() - both.sum())
    full = reading.policy.minimum_cross_section
    if names < min(full, int(np.ceil(_SHARE * scored.size))):
        return DayRead(names, None, None, "too_few_names")
    mine, theirs = scored[both], followed[both]
    ranking = spearman_rank_correlation(mine, theirs)
    if ranking is None:
        return DayRead(names, None, None, "no_order")
    if names <= HELD_NAMES:
        return DayRead(names, ranking, None, unpriced=unpriced)
    reading.hold(mine, theirs)
    return DayRead(names, ranking, reading.held[-1], unpriced=unpriced)


def judge_model(
    workspace: Path,
    catalog: FeatureCatalog,
    model: ModelFile,
    entered: Entered,
    begin: Callable[[], RunningTry],
    folder: Path,
    *,
    now_us: int,
    lived: Mapping[date, int],
    keep: Callable[[dict[str, Any]], str],
) -> dict[str, Any]:
    """Judge a model as it was `entered`, by the arguments and the kept answers `judge_try` has for
    a strategy.

    Returns:
        The scorecard: how its scores ranked what followed, over the span and by month and year,
        with each day's reading.

    Raises:
        DataError: A day can no longer be read as it was known.
        StrategyRefused: What the file did wrong, with the day it did it on; or that no day of
            its span could be read.
    """
    if (entered.params["file"], entered.universe) != (model.hash, model.universe):
        raise ValueError("strategy_judge.another_try")
    versions = versions_of(catalog)

    def judged_from(kept: KeptAnswers) -> dict[str, Any]:
        known_us = kept.known_us
        through = date.fromisoformat(entered.last)
        sessions = closed_sessions(date.fromisoformat(entered.first), through, known_us=known_us)
        days = sessions[: -label_end(0, model.ahead)]
        of = read_list(entered.universe)
        over = days if of is None else sessions  # a named list was entered over its whole span
        asked, on = days_asked(workspace, catalog, over, known_us, lived, entered)
        begin()
        stood = partial(as_they_stood, workspace, now_us=known_us, lived=lived)
        listings = tuple(sorted({name for day in days for name in asked.members[day]}))
        returns = open_returns(workspace, listings, sessions, known_us=known_us)
        followed = returns_that_followed(returns, 0, len(days), model.ahead)
        learning = learning_of(
            *(workspace, catalog, model, days, folder, known_us, lived),
            across=by_the_whole(entered),
            held_from=days[0] if days else None,
        )
        run = ModelRun(model, days, asked, kept, folder, child=model_child, learning=learning)
        reading = RankReading(load_alpha_metric_policy())
        with run:
            read = [
                read_day(
                    reading,
                    *_on_list(listings, asked.members[day], run.ask(index), followed[index]),
                )
                for index, day in enumerate(days)
            ]
            again = run.ask_again()
            learned = learned_by(run.fits, keep, stood)
        read_from = {"known_us": known_us, **versions}
        listed = {}
        if of is not None and on is not None:
            lacks = lacking(workspace, catalog, on, known_us, lived)
            listed["judged_on"] = list_facts(of, on, lacks)
        return facts(model, days, read, prices_through=through) | {
            "file": model.hash,
            "judge": JUDGE,
            "prices_begin": sessions_held(workspace)[0].isoformat(),
            "read_from": read_from,
            "days_read": stood(days),
            "days_asked_again": again,
            **listed,
            **learned,
        }

    run = {"file": model.hash, "ahead": model.ahead, **versions, **learns_on(model)}
    return from_kept(folder, run, now_us, judged_from)


def _on_list(
    listings: Sequence[str],
    members: Collection[str],
    scored: Mapping[str, float],
    followed: FloatArray,
) -> tuple[FloatArray, FloatArray]:
    """The scores and the returns of the names on the list that day, in one order."""
    on = set(members)
    lanes = [lane for lane, name in enumerate(listings) if name in on]
    mine = np.array([scored.get(listings[lane], np.nan) for lane in lanes], dtype=np.float64)
    return mine, followed[lanes]


def facts(
    model: ModelFile, days: Sequence[date], read: Sequence[DayRead], *, prices_through: date
) -> dict[str, Any]:
    """What a scorecard says of a model's scores: every ranking a mean of the days read, from -1
    to 1, and what the first names earned a share over the sessions it looks ahead.

    Raises:
        StrategyRefused: `task_control.strategy_answer_invalid`: no day could be read.
    """
    left_out = Counter(day.left_out for day in read if day.left_out is not None)
    counted = [
        (day, one.ranking) for day, one in zip(days, read, strict=True) if one.ranking is not None
    ]
    if not counted:
        raise StrategyRefused(
            ANSWER,
            f"none of its {len(days)} days could be read: {left_out['no_order']} gave every name"
            f" one score, and {left_out['too_few_names']} scored too few of the list",
        )
    ranking = np.array([found for _, found in counted])
    first = np.array([one.first for one in read if one.first is not None])
    names = sorted(one.names for one in read if one.left_out is None)
    together = kept_together(model.ahead)
    return {
        "kind": model.kind.noun,
        "name": model.name,
        "span": {
            "first": days[0].isoformat(),
            "last": days[-1].isoformat(),
            "prices_through": prices_through.isoformat(),
            "sessions": len(counted),
        },
        "ahead": model.ahead,
        "ranking": {
            "mean": float(ranking.mean()),
            "error": error_of(ranking, together=together),
            "sessions_together": together,
        },
        "first_names": {
            "names": HELD_NAMES,
            "above_the_rest": float(first.mean()),
            "error": error_of(first, together=together),
        }
        if first.size
        else None,
        "lately": {
            "sessions": len(ranking[-LATELY:]),
            "mean": float(ranking[-LATELY:].mean()),
        },
        "months": list(_by(counted, "month", lambda day: day.isoformat()[:7])),
        "years": list(_by(counted, "year", lambda day: day.year)),
        "names_read": {"fewest": names[0], "middle": names[len(names) // 2], "most": names[-1]},
        "scores_without_a_return": sum(one.unpriced for one in read),
        "days_left_out": {why: left_out[why] for why in ("too_few_names", "no_order")},
        "daily": {
            "sessions": [day.isoformat() for day in days],
            "ranking": [one.ranking for one in read],
            "first_names": [one.first for one in read],
        },
    }


def _by(
    counted: Sequence[tuple[date, float]], name: str, part: Callable[[date], str | int]
) -> Iterator[dict[str, Any]]:
    """The mean ranking of each month or year, with how many days it is of."""
    found: dict[str | int, list[float]] = {}
    for day, ranking in counted:
        found.setdefault(part(day), []).append(ranking)
    for each, rankings in found.items():
        yield {name: each, "sessions": len(rankings), "mean": float(np.mean(rankings))}


def model_result(scorecard: Mapping[str, Any], digest: str) -> ScoresResult:
    """What the log keeps of a model's scorecard, whose document is `digest`."""
    ranking = scorecard["ranking"]
    return ScoresResult(
        scorecard=digest,
        lead=ranking["mean"],
        error=ranking["error"],
        days=scorecard["span"]["sessions"],
        together=ranking["sessions_together"],
        years=[(year["year"], year["mean"]) for year in scorecard["years"]],
        tells=ranking["error"] is not None
        and scorecard["span"]["sessions"] >= spoken_from(ranking["sessions_together"]),
    )


__all__ = ["JUDGE", "DayRead", "ModelRun", "facts", "judge_model", "model_result"]
