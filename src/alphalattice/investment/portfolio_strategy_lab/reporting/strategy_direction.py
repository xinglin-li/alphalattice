"""What a judged strategy's word leads to: how far it is from passing, what holds it there by the
numbers its judge kept, and the kinds of change that answer it. The writer of the file chooses;
nothing here writes a strategy or changes a word."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import TYPE_CHECKING, Any, Final, NamedTuple

import numpy as np

from alphalattice.capabilities.portfolio_backtesting.active_metrics import (
    TRADING_SESSIONS_PER_YEAR,
)
from alphalattice.investment.portfolio_strategy_lab.reporting.strategy_lead import Lead, Word

if TYPE_CHECKING:
    from alphalattice.foundation.data_layer.history_file_research import ResearchTry

TRIES: Final = 12
"""The most tries a question has where its person named no number: enough to answer the causes a
verdict names one after another, and few enough that the bar of the last is still in reach."""

MOST_TOLD: Final = 2
"""The most causes and the most changes an answer names, those that weigh most."""

_TAKEN: Final = 0.5
"""What took from a lead is a cause from this share of it on, whichever side of zero it stands."""

_A_LIFE: Final = 50
"""The most years of days a lead is said to need; past it, it is too small for any to tell."""

_CHANGES: Final[Mapping[str, tuple[str, ...]]] = {
    "costs": ("trade_less",),
    "cash": ("stay_in",),
    "timing": ("stop",),
    "choice": ("another_list", "stop"),
    "weights": ("another_list", "stop"),
    "years": ("another_list",),
    "names": ("more_names",),
    "industry": ("industry_limit",),
    "market": ("less_risk",),
    "earlier": ("stop",),
    "todays_list": ("dated_list",),
    "days": ("watch",),
    "small": ("stop",),
    "short": ("wait",),
}
"""The kinds of change that answer each cause."""

_CHEAPEST: Final = (
    "wait",
    "watch",
    "trade_less",
    "stay_in",
    "industry_limit",
    "more_names",
    "less_risk",
    "dated_list",
    "another_list",
    "stop",
)
"""The changes by the work each asks for, the least first; giving it up is said alone."""

_WON_BACK: Final = frozenset({"costs", "cash"})
"""What a change of how a file trades could win back, whatever names and days it chooses."""

_FREE: Final = frozenset({"wait", "watch", "stop"})
"""What needs no try of a new file."""


class Cause(NamedTuple):
    """One thing that holds a strategy from passing, by numbers of its own judgement."""

    name: str
    points: float
    """What it took from the lead a year, or gave to it, as a share of the book."""
    facts: Mapping[str, float | int | str] = {}


def direction(
    scorecard: Mapping[str, Any], found: Lead, then: Word, needed: float | None, adds: Lead | None
) -> dict[str, Any]:
    """How far a judged file is from passing, its causes that weigh most and what answers them.

    A cause is one of two kinds. What *took* from the lead is named where it took at least half as
    much as the lead is wide: trading beyond the list's, money out of the market, and the names or
    the days it chose. What a lead above zero *rests on* is named where without it none is left:
    few years, few names, one industry, rising and falling more than its list, the files before
    it. Where neither says enough, the days are too few for a lead of this size, or it is too
    small for any number of them.

    Args:
        scorecard: The document kept when it was judged.
        found: Its lead over its list.
        then: Its word.
        needed: The lead it had to have, a year; None where its days are too few for an error.
        adds: What it added to the files judged before it, where that was asked.
    """
    if then is Word.BETTER:
        return {"short_by": 0.0, "causes": [], "changes": []}
    if then is Word.TOO_SHORT or needed is None:
        held = [Cause("short", 0.0)]
    elif then is Word.UNTOLD:
        held = [Cause("todays_list", 0.0)]
    else:
        taken = [] if then is Word.REPEATS else _taken(scorecard, found.yearly)
        rests = _rests(scorecard, found, then, adds) if found.yearly > 0 else []
        held = sorted([*taken, *rests], key=lambda one: -abs(one.points))[:MOST_TOLD]
        if found.yearly > 0 and then is Word.LUCK and len(held) < MOST_TOLD:
            years = scorecard["span"]["sessions"] / _a_year(scorecard)
            enough = years * (needed / found.yearly) ** 2
            told = Cause("days", 0.0, {"years": round(enough)})
            held.append(told if enough <= _A_LIFE else Cause("small", 0.0))
    return {
        **({} if needed is None else {"short_by": max(needed - found.yearly, 0.0)}),
        "causes": [
            {"cause": one.name, "points": one.points, **({"facts": one.facts} if one.facts else {})}
            for one in held
        ],
        "changes": _changes(held, found.yearly),
    }


def _changes(held: Sequence[Cause], lead: float) -> list[dict[str, Any]]:
    """What answers the causes, the least work first. Where trading cost it, and it would trail with
    all of that and of its idle money won back, no change of either is worth a try: that is said,
    with how far behind it would still stand. Idle money by itself says nothing of the rule."""
    won_back = [one for one in held if one.name in _WON_BACK]
    reached = lead - sum(one.points for one in won_back)
    if any(one.name == "costs" for one in won_back) and reached <= 0:
        return [{"change": "stop", "answers": won_back[0].name, "tries": 0, "behind": -reached}]
    answers: dict[str, Cause] = {} if held else {"stop": Cause("none", 0.0)}
    for cause in held:
        for change in _CHANGES[cause.name]:
            answers.setdefault(change, cause)
    cheapest = sorted(answers, key=_CHEAPEST.index)
    if len(cheapest) > 1:
        cheapest = [one for one in cheapest if one != "stop"][:MOST_TOLD]
    return [
        {"change": one, "answers": answers[one].name, "tries": 0 if one in _FREE else 1}
        for one in cheapest
    ]


def _taken(scorecard: Mapping[str, Any], lead: float) -> list[Cause]:
    """What took from a lead, each in points a year; together with what it earned they are it."""
    ran, listed = scorecard["strategy"], scorecard["held_list"]
    costs = listed["costs_a_year"] - ran["costs_a_year"]
    found = [Cause("costs", costs, {"traded": ran["traded_a_year"]})]
    average, carried = scorecard.get("beside_its_average"), scorecard.get("carried_by")
    if average is not None:
        found.append(Cause("timing", average["lead"]["yearly"], {"changes": average["changes"]}))
    if carried is not None:  # what idle money cost is worked out by itself, and is nothing else
        out = carried["cash"]
        found.append(Cause("cash", out, {"cash": ran["cash"]}))
        if average is None:
            found.append(Cause("choice", lead - costs - out, {"names": ran["names_held"]}))
        else:  # its average shares beside the list in equal ones
            found.append(Cause("weights", lead - average["lead"]["yearly"] - out))
    return [one for one in found if one.points < 0 and -one.points >= _TAKEN * abs(lead)]


def _rests(scorecard: Mapping[str, Any], found: Lead, then: Word, adds: Lead | None) -> list[Cause]:
    """What a lead above zero would be gone without."""
    lead, daily, causes = found.yearly, scorecard["daily"], list[Cause]()
    if not daily["sessions"]:
        return causes
    ahead = np.asarray(daily["strategy"]) - np.asarray(daily["list"])
    years = np.array([day[:4] for day in daily["sessions"]])
    annual = _a_year(scorecard)
    yearly = annual / len(ahead)
    each = sorted(
        ((float(ahead[years == year].sum() * yearly), str(year)) for year in np.unique(years)),
        reverse=True,
    )
    best, led = sum(points for points, _ in each[:2]), sum(points > 0 for points, _ in each)
    if len(each) > 2 and 2 * led <= len(each) and lead - best <= 0:
        first, second = sorted(year for _, year in each[:2])
        counted = {"led": led, "of": len(each)}
        causes.append(Cause("years", best, {**counted, "first": first, "second": second}))
    beta, given = _market(np.asarray(daily["strategy"]), np.asarray(daily["list"]))
    given *= annual
    if beta > 1 and lead - given <= 0:
        falling = annual * _in_falling_months(daily["sessions"], ahead, np.asarray(daily["list"]))
        causes.append(Cause("market", given, {"beta": round(beta, 2), "falling": falling}))
    if (carried := scorecard.get("carried_by")) is not None:
        named = [one["points"] for one in carried["names"]]
        if named and lead - sum(named) - carried["took_most"] <= 0:
            causes.append(Cause("names", sum(named), {"names": len(named)}))
        if carried["industries"] and lead - carried["industries"][0]["points"] <= 0:
            largest = carried["industries"][0]
            causes.append(Cause("industry", largest["points"], {"industry": largest["name"]}))
    if adds is not None and (then is Word.REPEATS or adds.yearly <= 0):
        causes.append(Cause("earlier", lead - adds.yearly, {"adds": adds.yearly}))
    return causes


def _a_year(scorecard: Mapping[str, Any]) -> float:
    """How many sessions its figures a year are measured by."""
    return float(scorecard.get("annual_sessions", TRADING_SESSIONS_PER_YEAR))


def _market(ours: np.ndarray, listed: np.ndarray) -> tuple[float, float]:
    """How much more or less a book moves than its list, and what of its lead a session that alone
    would have given: its beta above one, on what the list earned."""
    spread = float(np.var(listed))
    if not spread:
        return 1.0, 0.0
    beta = float(np.mean((ours - ours.mean()) * (listed - listed.mean()))) / spread
    return beta, (beta - 1.0) * float(listed.mean())


def _in_falling_months(days: Sequence[str], ahead: np.ndarray, listed: np.ndarray) -> float:
    """The lead a session over the months in which the list fell."""
    months = np.array([day[:7] for day in days])
    fell = [month for month in np.unique(months) if np.prod(1 + listed[months == month]) < 1]
    within = np.isin(months, fell)
    return float(ahead[within].mean()) if within.any() else 0.0


class Nearest(NamedTuple):
    """The strategy of a question that stands nearest to passing, with its lead and its error."""

    one: ResearchTry
    lead: float
    error: float


def nearest(tries: Sequence[ResearchTry]) -> Nearest | None:
    """The strategy whose lead stands the most of its own errors above none; None where none has a
    lead with an error. A model's scores are no lead."""
    led = [
        Nearest(one, held.lead, held.error)
        for one in tries
        if (held := one.result) is not None and not held.is_model
        if held.lead is not None and held.error
    ]
    return max(led, key=lambda one: one.lead / one.error, default=None)


def direction_words(
    told: Mapping[str, Any],
    say: Callable[..., str],
    points: Callable[[float], str],
) -> list[str]:
    """What holds a strategy back and what answers it, a sentence each."""
    causes = [
        say(
            f"cause_{one['cause']}",
            points=points(abs(one["points"])),
            **{name: _shown(name, value, points) for name, value in one.get("facts", {}).items()},
        )
        for one in told["causes"]
    ]
    changes = [
        say("change_stop_behind", points=points(one["behind"]))
        if "behind" in one
        else say(f"change_{one['change']}", points=points(abs(_answered(told, one)["points"])))
        for one in told["changes"]
    ]
    return [*(causes or [say("cause_none")] * bool(changes)), *changes]


def _answered(told: Mapping[str, Any], change: Mapping[str, Any]) -> Mapping[str, Any]:
    held: Sequence[Mapping[str, Any]] = told["causes"]
    return next((one for one in held if one["cause"] == change["answers"]), {"points": 0.0})


def _shown(name: str, value: float | int | str, points: Callable[[float], str]) -> str:
    if name in ("falling", "adds"):
        return points(float(value))
    if name == "cash":
        return f"{float(value):.0%}"
    if name in ("traded", "names"):
        return f"{float(value):.1f}".removesuffix(".0")
    return str(value)


__all__ = ["TRIES", "Cause", "Nearest", "direction", "direction_words", "nearest"]
