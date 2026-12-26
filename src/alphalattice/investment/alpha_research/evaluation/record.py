"""Whether a trained model still ranks the returns that follow: over every month it was scored on,
and the last months beside those before them."""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date
from itertools import pairwise
from typing import Any, Final, NamedTuple

import numpy as np
import numpy.typing as npt

from alphalattice.capabilities.validation.chance import (
    CHANCE,
    bar,
    fell,
    kept_together,
    mean_in_errors,
    spoken_from,
)
from alphalattice.capabilities.validation.screening_statistics import average_ranks

from ..experiments.lifecycle_authoring import _UNRANKED
from ..experiments.policies import load_alpha_metric_policy
from .metrics import RankReading

_RECENT: Final = 6
"""How many of the last months say how a model does now."""
_TENTHS: Final = 10
"""The equal groups a day's ranking is cut into."""
_FIRST: Final = 10
"""How many of the names a model rates highest are told."""


class _Day(NamedTuple):
    """One session's reading: its rank IC, what the first names earned above the rest, and what each
    tenth of its ranking earned above all of it, the lowest scores first."""

    ic: float
    excess: float
    tenths: npt.NDArray[np.float64]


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
    it first; what the choice adds stands apart in `offered`, over every name. `tenths` is what
    each tenth of its ranking earned above all of it, on average, with its t. Each t is in the
    errors a judged model is given; over too few days for a word, `sessions_missing` says how many
    more it needs.
    """
    ranked = np.where(scored.scores > _UNRANKED, scored.scores, np.nan)
    days = _days(replace(scored, scores=ranked), horizon)
    ics = {day: read.ic for day, read in days.items()}
    offered = (
        {day: read.rank_ics[0] for day, _, _, read in _settled(scored, horizon)} if chosen else {}
    )
    months = sorted({day[:7] for day in days})
    now = set(months[-_RECENT:])
    together = kept_together(horizon)
    every = _mean([*ics.values()], together)
    ahead = _mean([read.excess for read in days.values()], together)
    recent, before = (
        np.array([ic for day, ic in ics.items() if (day[:7] in now) is lately], dtype=np.float64)
        for lately in (True, False)
    )
    tenths = np.array([read.tenths for read in days.values()]).reshape(-1, _TENTHS).T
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
        "tenths": [
            dict(zip(("excess", "t"), _mean(one[np.isfinite(one)], together), strict=True))
            for one in tenths
        ],
        "recent": _mean(recent, together)[0],
        "before": _mean(before, together)[0],
        "standing": model_standing(
            every[1], (len(days), together), fallen=fell(before, recent, together=together)
        ),
        "sessions_missing": sessions_missing(len(days), together),
        "offered": dict(zip(("ic", "ic_t"), _mean([*offered.values()], together), strict=True))
        if offered
        else None,
        "trained": max((v for v in vintages if v <= last), default=None),
        "next": min((v for v in vintages if v > last), default=None),
        "months": by_month({day: (one.ic, one.excess) for day, one in days.items()}),
    }


def months_after(months: Sequence[Mapping[str, Any]], trained: Sequence[str]) -> list[float | None]:
    """How each training's own months came out, from the month it was made to the next training:
    the mean rank IC over their days, None where none of them has a record.

    Args:
        months: The months of a model's record (`model_record`), in order.
        trained: The months it was trained in, in order.
    """
    found: list[float | None] = []
    for at, since in enumerate(trained):
        until = trained[at + 1] if at + 1 < len(trained) else None
        own = [m for m in months if since <= m["month"] and (until is None or m["month"] < until)]
        days = sum(m["days"] for m in own)
        found.append(sum(m["ic"] * m["days"] for m in own) / days if days else None)
    return found


def first_names(now: Mapping[str, float], earlier: Mapping[str, float]) -> list[dict[str, Any]]:
    """The names a model rates highest, the first of them first: each with its `rank` and with
    `before`, its rank a session earlier, None where it had none.

    Args:
        now: The model's score of each name it ranks, on its last session.
        earlier: The same on the session before; empty where there is none.
    """
    ranks = [
        {name: place for place, name in enumerate(sorted(of, key=lambda n: (-of[n], n)), 1)}
        for of in (now, earlier)
    ]
    first = list(ranks[0].items())[:_FIRST]
    return [{"name": name, "rank": place, "before": ranks[1].get(name)} for name, place in first]


def by_month(
    days: Mapping[str, tuple[float, float]],
) -> list[dict[str, Any]]:
    """Each month of `days`, one after another, each with its rank IC and what the first names
    earned above the rest: both means, and the mean IC of the last few months up to it, once as
    many stand. A day whose names left no rest has a rank IC, no excess; a month of such days alone
    has none."""
    own = _grouped(days)
    ranked = {day: ic for day, (ic, _) in days.items()}
    months = list(own)

    def upto(at: int) -> float | None:
        if at + 1 < _RECENT:
            return None
        first, last = months[at + 1 - _RECENT], months[at]
        ics = [ic for day, ic in ranked.items() if first <= day[:7] <= last]
        return float(np.mean(ics)) if ics else None

    found = []
    for at, (month, read) in enumerate(own.items()):
        apart = [day for day in read if np.isfinite(day[1])]
        found.append(
            {
                "month": month,
                "ic": float(np.mean(read, axis=0)[0]),
                "excess": float(np.mean(apart, axis=0)[1]) if apart else None,
                "days": len(read),
                "trend": upto(at),
            }
        )
    return found


def _grouped(days: Mapping[str, tuple[float, float]]) -> dict[str, list[tuple[float, float]]]:
    found: dict[str, list[tuple[float, float]]] = {}
    for day, read in days.items():
        found.setdefault(day[:7], []).append(read)
    return found


def _days(scored: ScoredSessions, horizon: int) -> dict[str, _Day]:
    """Each session's whole reading (`_settled`)."""
    found = {}
    for day, scores, came, reading in _settled(scored, horizon):
        reading.hold(scores, came)
        found[day] = _Day(reading.rank_ics[0], reading.held[0], _tenths(scores, came))
    return found


def _settled(
    scored: ScoredSessions, horizon: int
) -> Iterator[tuple[str, npt.NDArray[np.float64], npt.NDArray[np.float64], RankReading]]:
    """Each session, the scores it gave and what their names came to over the sessions the model
    predicts, read for their order; a session whose return is not settled, or with too few names,
    is out."""
    unbroken = [end is not None and day < end for (_, end), (day, _) in pairwise(scored.sessions)]
    policy = load_alpha_metric_policy()
    for row in range(len(scored.sessions) - horizon + 1):
        if not all(unbroken[row : row + horizon - 1]):
            continue
        came = np.prod(1 + scored.returns[row : row + horizon], axis=0) - 1
        scores = scored.scores[row]
        live = np.isfinite(scores) & np.isfinite(came)
        reading = RankReading(policy)
        if reading.count(scores[live], came[live]) and reading.rank_ics:
            yield scored.sessions[row][0].isoformat(), scores[live], came[live], reading


def _tenths(
    scores: npt.NDArray[np.float64], came: npt.NDArray[np.float64]
) -> npt.NDArray[np.float64]:
    """What each tenth of a ranking earned above all of it, the lowest scores first; one no name
    falls in, where many share a score, is not a number."""
    tenth = (_TENTHS * (average_ranks(scores) - 0.5) / scores.size).astype(np.int64)
    held = np.bincount(tenth, minlength=_TENTHS).astype(np.float64)
    ahead = np.bincount(tenth, weights=came - came.mean(), minlength=_TENTHS)
    return np.divide(ahead, held, out=np.full(_TENTHS, np.nan), where=held > 0)


def _mean(
    values: Sequence[float] | npt.NDArray[np.float64], together: int
) -> tuple[float | None, float | None]:
    """A mean and its t, by the error of days kept `together`."""
    if len(values) < 2:
        return None, None
    return mean_in_errors(np.asarray(values, dtype=np.float64), together=together)


def sessions_missing(sessions: int, together: int) -> int:
    """How many more sessions a ranking needs before a word is said of it, so many of them being
    kept `together` in its error."""
    return max(0, spoken_from(together) - sessions)


def model_standing(
    t: float | None, read: tuple[int, int] | None = None, *, fallen: bool = False
) -> str:
    """Whether a model's span is too `short` to tell; it is `unproven`, its mean being no more than
    chance gives; `fading`, its last months having `fallen` by more than chance; or `holds`.

    Args:
        t: Its mean rank IC in errors.
        read: The sessions it was read on and how many its error kept together; None for a study
            older than that, which stands by the t it recorded.
        fallen: Whether its last months fell.
    """
    if read is not None and sessions_missing(*read):
        return "short"
    mark = CHANCE if read is None else max(CHANCE, bar(1, read[0], together=read[1]))
    if t is None or t < mark:
        return "unproven"
    return "fading" if fallen else "holds"
