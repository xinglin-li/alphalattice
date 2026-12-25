"""Whether a trained model still ranks the returns that follow: over every month it was scored on,
and the last months beside those before them."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date
from itertools import pairwise
from typing import Any, Final

import numpy as np
import numpy.typing as npt

from alphalattice.capabilities.validation.screening_statistics import newey_west_mean_test

from ..experiments.lifecycle_authoring import _UNRANKED
from ..experiments.policies import load_alpha_metric_policy
from .metrics import RankReading

_RECENT: Final = 6
"""How many of the last months say how a model does now."""
_CHANCE: Final = 2.0
"""The t under which a mean, or a change of it, cannot be told from chance."""


@dataclass(frozen=True)
class ScoredSessions:
    """A model's score of each name on each session, and what the name then returned to the next.

    Attributes:
        sessions: The sessions, each with when its return was settled.
        scores: A score a name, by session; not a number where the model gave none.
        returns: The return from the open after the session to the open after that, on the same
            names.
    """

    sessions: tuple[tuple[date, date | None], ...]
    scores: npt.NDArray[np.float64]
    returns: npt.NDArray[np.float64]


def model_record(
    scored: ScoredSessions, horizon: int, vintages: Sequence[str], chosen: bool
) -> dict[str, Any]:
    """How a model's scores ranked what followed: over every month, and the last beside the rest.

    A model that ranks only the candidates `chosen` for it is read over those, as its study reads
    it first; what the choice adds stands apart in `offered`, over every name.
    """
    ranked = np.where(scored.scores > _UNRANKED, scored.scores, np.nan)
    days = _days(replace(scored, scores=ranked), horizon)
    offered = _days(scored, horizon) if chosen else {}
    months = sorted({day[:7] for day in days})
    now = set(months[-_RECENT:])
    every = _mean([ic for ic, _ in days.values()], horizon)
    ahead = _mean([excess for _, excess in days.values()], horizon)
    recent = _mean([ic for day, (ic, _) in days.items() if day[:7] in now], horizon)
    before = _mean([ic for day, (ic, _) in days.items() if day[:7] not in now], horizon)
    last = max(days, default="")[:7]
    return {
        "horizon": horizon,
        "start": min(days, default=None),
        "end": max(days, default=None),
        "days": len(days),
        "names": int(np.median(np.isfinite(ranked).sum(axis=1))),
        "ic": every[0],
        "ic_t": every[1],
        "excess": ahead[0],
        "excess_t": ahead[1],
        "recent": recent[0],
        "before": before[0],
        "standing": model_standing(every, recent, before),
        "offered": dict(
            zip(("ic", "ic_t"), _mean([ic for ic, _ in offered.values()], horizon), strict=True)
        )
        if offered
        else None,
        "trained": max((v for v in vintages if v <= last), default=None),
        "next": min((v for v in vintages if v > last), default=None),
        "months": [_month(months[: at + 1], days, offered) for at in range(len(months))],
    }


def _month(
    months: Sequence[str],
    days: Mapping[str, tuple[float, float]],
    offered: Mapping[str, tuple[float, float]],
) -> dict[str, Any]:
    """The last of `months` by itself, and the mean IC of the last few up to it, once as many
    stand: over what the model ranks, and over every name where it ranks fewer."""

    def upto(of: Mapping[str, tuple[float, float]]) -> float | None:
        ics = [ic for day, (ic, _) in of.items() if months[-_RECENT] <= day[:7] <= months[-1]]
        return float(np.mean(ics)) if ics else None

    read = [read for day, read in days.items() if day[:7] == months[-1]]
    ic, excess = np.mean(read, axis=0).tolist()
    enough = len(months) >= _RECENT
    return {
        "month": months[-1],
        "ic": ic,
        "excess": excess,
        "days": len(read),
        "trend": upto(days) if enough else None,
        "trend_offered": upto(offered) if enough else None,
    }


def _days(scored: ScoredSessions, horizon: int) -> dict[str, tuple[float, float]]:
    """Each session's rank IC and what the first names earned above the rest, over the sessions
    the model predicts; a session whose return is not settled, or with too few names, is out."""
    unbroken = [end is not None and day < end for (_, end), (day, _) in pairwise(scored.sessions)]
    policy = load_alpha_metric_policy()
    found = {}
    for row in range(len(scored.sessions) - horizon + 1):
        if not all(unbroken[row : row + horizon - 1]):
            continue
        came = np.prod(1 + scored.returns[row : row + horizon], axis=0) - 1
        scores = scored.scores[row]
        live = np.isfinite(scores) & np.isfinite(came)
        reading = RankReading(policy)
        if reading.count(scores[live], came[live]) and reading.rank_ics:
            reading.hold(scores[live], came[live])
            found[scored.sessions[row][0].isoformat()] = (reading.rank_ics[0], reading.held[0])
    return found


def _mean(values: Sequence[float], horizon: int) -> tuple[float | None, float | None]:
    """A mean and its t, allowing for returns that share sessions with their neighbours."""
    if len(values) < 2:
        return None, None
    test = newey_west_mean_test(np.asarray(values, dtype=np.float64), minimum_lag=horizon - 1)
    return test.mean, test.t_stat


def model_standing(
    every: tuple[float | None, float | None],
    recent: tuple[float | None, float | None] = (None, None),
    before: tuple[float | None, float | None] = (None, None),
) -> str:
    """Whether a model is `unproven`, its mean being no more than chance gives; `fading`, the last
    months having fallen by more than chance; or `holds`."""
    if every[1] is None or every[1] < _CHANCE:
        return "unproven"
    if not (recent[0] and recent[1] and before[0] and before[1]):
        return "holds"
    spread = np.hypot(recent[0] / recent[1], before[0] / before[1])  # each mean's own error
    return "fading" if (recent[0] - before[0]) / spread <= -_CHANCE else "holds"
