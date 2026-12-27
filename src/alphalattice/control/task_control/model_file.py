"""A model's file: what it says at its top, and what its answer may be.

It answers `scores(day)`, a number for each name, and says how many sessions `ahead` its scores
look. The larger a name's number, the more it is meant to earn over those sessions beside the
others; the numbers mean nothing else. The mould it shares with every other file is
`authored_file`.
"""

from __future__ import annotations

import math
from collections.abc import Collection, Iterable
from dataclasses import dataclass
from typing import Final

from alphalattice.control.task_control.authored_file import (
    AuthoredFile,
    Kind,
    identity,
    read_learns,
    read_top,
    whole,
    wrong,
)
from alphalattice.control.task_control.strategy_guard import ANSWER, StrategyRefused
from alphalattice.control.task_control.strategy_learning import MOST_AHEAD


@dataclass(frozen=True, slots=True)
class ModelFile(AuthoredFile):
    """What a model's file says of itself, with the exact bytes that say it."""

    ahead: int
    """How many sessions its scores look forward, from the next open; its `fit` learns from the
    return over as many."""

    @property
    def kind(self) -> Kind[ModelFile]:
        """A model."""
        return MODEL


def read_model(source: bytes) -> ModelFile:
    """Read what a model's file says of itself, without running it.

    Raises:
        StrategyRefused: `strategy_file.invalid`, with what is wrong, what to write, and the line.
    """
    top = read_top(source, MODEL)
    ahead = top.said["ahead"]
    if not whole(ahead, 1, MOST_AHEAD) or not isinstance(ahead, int):
        what = f"a whole number of sessions from 1 to {MOST_AHEAD}"
        raise wrong("ahead", what, MODEL.says["ahead"])
    learns = read_learns(top, MODEL)
    return ModelFile(top.name, top.universe, source, identity(source), learns, ahead)


MODEL: Final = Kind(
    noun="model",
    folder="models",
    asks="scores",
    says={"ahead": "21"},
    change={
        ANSWER: "answer with a number for each name you score, the larger the better: a dict or a "
        "pandas Series",
    },
    read=read_model,
)


def checked_scores(
    answer: Iterable[tuple[object, object]], names: Collection[str]
) -> dict[str, float]:
    """An answer's scores, once every one is what a score may be. A name whose number is missing
    has no score that day, as one the answer leaves out.

    Raises:
        StrategyRefused: `task_control.strategy_answer_invalid`, naming the first name that is
            not.
    """
    scores: dict[str, float] = {}
    for name, score in answer:
        if not isinstance(name, str) or name not in names:
            raise StrategyRefused(ANSWER, f"{name} is not on the list that day")
        if name in scores:
            raise StrategyRefused(ANSWER, f"{name} has two scores")
        if not isinstance(score, float):
            raise StrategyRefused(ANSWER, f"{name}'s score is {score}, not a number")
        if math.isinf(score):
            raise StrategyRefused(ANSWER, f"{name}'s score is {score}, not a finite number")
        scores[name] = score
    return {name: score for name, score in scores.items() if not math.isnan(score)}


__all__ = ["MODEL", "ModelFile", "checked_scores", "read_model"]
