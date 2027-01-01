"""What one thing's days moved with, how much each explains, and whether that has changed."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from functools import reduce
from math import ceil
from typing import Any, Final

import numpy as np
from numpy.typing import NDArray

from alphalattice.capabilities.quant.level_paths import YEAR_OF_SESSIONS
from alphalattice.capabilities.validation.slopes import slopes_over_time
from alphalattice.protocols.plugin_contract import tool as tool_contract
from alphalattice.protocols.plugin_contract.readers import (
    Course,
    NotHeld,
    Together,
    courses_through,
    together,
)
from alphalattice.protocols.plugin_contract.tool import Figure, Lack, Say, Subject, Told

type Array = NDArray[np.float64]

GIVEN: Final = 3
"""How many things may be named beside the first."""
YEAR: Final = YEAR_OF_SESSIONS
LATELY: Final = 63
"""The sessions a slope lately is taken over, against the `YEAR` before them."""
WORST: Final = 20
"""One day in so many is among the market's worst."""
FEWEST: Final = 5
"""The fewest of the worst days a mean is taken over."""
_OWN: Final = 1e-9
"""The least part of a thing's days that must be its own, beside those named before it."""


def answer(
    *,
    names: Sequence[str],
    say: Say,
    courses: Callable[..., tuple[Course, ...]],
    since: str | None = None,
    until: str | None = None,
    market_comparison: tool_contract.MarketComparisonReader | None = None,
) -> Told:
    """The first thing named on the market, on its Sector without itself and on the others named.

    Args:
        names: The thing asked about, then up to three to set beside it.
        say: The tool's words in the language asked.
        courses: What a dollar in each came to, and in SPY and its Sector beside them.
        since: The day to count from, at its close; the last 252 sessions where left out.
        until: The ending close; the newest one where left out.
    """
    end = {} if until is None else {"until": until}
    if (
        market_comparison is not None
        and (aligned := market_comparison(names, since=since, **end)) is not None
    ):
        return tool_contract.market_comparison_answer(
            aligned, say, statistic="correlation", until=until, date_first=True
        )
    asked, *found = {one.name: one for one in courses(names, every=True, beside=True)}.values()
    index = next((one.name for one in (asked, *found) if one.kind == "INDEX"), None)
    ours = {index: 0, f"sector:{asked.sector}": 1}
    found.sort(key=lambda one: ours.get(one.name, len(ours)))  # the others keep their order
    given = [one.name for one in found if one.name not in ours]
    if len(given) > GIVEN:
        raise NotHeld("analysis.too_many_beside", asked=given[GIVEN])
    others = [left for one in found if (left := _without(one, asked)) is not None]
    if not others:
        raise NotHeld("analysis.another_name_needed", asked=asked.name)
    if until is not None:
        asked, *others = courses_through([asked, *others], since, until)
    every = together([asked, *others])
    days = every.after(since) if since is not None else every.after(None).last(YEAR)
    lacks: list[Lack] = []
    subjects = _related(asked, others, days if until is not None else every, days, lacks)
    return Told(
        sentence=tool_contract.ending_first(
            say, _sentence(subjects, index, days, say), days.sessions[-1].item(), until
        ),
        basis="OPEN_TO_OPEN" if days.opens else "CLOSE_TO_CLOSE",
        subjects=subjects,
        lacks=lacks,
        deceives=[
            say("no_cause"),
            *_unchanged(subjects, say),
            *(say(key, **filled) for key, filled in days.hides([asked, *others], since)),
        ],
        following=_following(asked) if until is None else {},
    )


def _without(one: Course, asked: Course) -> Course | None:
    """A Sector without the company asked about, which would otherwise explain itself."""
    return one.without(asked.name) if one.kind == "SECTOR" else one


def _related(
    asked: Course, others: Sequence[Course], every: Together, days: Together, lacks: list[Lack]
) -> list[Subject]:
    """The thing asked about, then each of the others with what it explains."""
    own, beside = days.returns[:, 0], days.returns[:, 1:]
    _moved(asked, own, None)
    for at, one in enumerate(others):
        _moved(one, beside[:, at], beside[:, :at] if at else None)
    steps = [slopes_over_time(own, beside[:, : at + 1]) for at in range(len(others))]
    whole = steps[-1]

    def rests(value: float, error: float | None = None) -> Figure:
        first, last = days.starts[0].item(), days.sessions[-1].item()
        return Figure(float(value), first, last, len(own), error)

    told = [Subject(asked.name, asked.title, {"explained": rests(whole.explained)}, {})]
    for at, one in enumerate(others):
        by_itself = slopes_over_time(own, beside[:, [at]]) if at else steps[0]
        held = whole.weighed(*np.eye(len(others))[at])
        before = steps[at - 1].explained if at else 0.0
        figures = {
            "correlation": rests(np.corrcoef(own, beside[:, at])[0, 1]),
            "adds": rests(max(steps[at].explained - before, 0.0)),
            "slope_alone": rests(*by_itself.weighed(1.0)),
            "slope": rests(*held),
        }
        if one.kind == "INDEX":
            figures |= _worst(own, beside[:, at], days)
        figures |= _lately(one, at + 1, every, lacks)
        facts: dict[str, Any] = {}
        if one.kind == "SECTOR":
            facts["companies"] = len(one.members)
            if one.name == f"sector:{asked.sector}":
                facts["without"] = asked.name
        told.append(Subject(one.name, one.title, figures, facts))
    return told


def _moved(one: Course, own: Array, before: Array | None) -> None:
    """Refuse a thing that never moved, or that moves exactly as those named before it."""
    if np.ptp(own) > 0 and (before is None or 1.0 - slopes_over_time(own, before).explained > _OWN):
        return
    raise NotHeld("analysis.no_moves_of_its_own", asked=one.name)


def _worst(own: Array, market: Array, days: Together) -> dict[str, Figure]:
    """The mean return on the market's worst days, and the market's own on them."""
    count = max(ceil(len(market) / WORST), FEWEST)
    at = np.argsort(market, kind="stable")[:count]
    first, last = days.starts[0].item(), days.sessions[-1].item()

    def mean(returns: Array) -> Figure:
        error = float(returns.std(ddof=1)) / count**0.5
        return Figure(float(returns.mean()), first, last, count, error)

    return {"on_its_worst_days": mean(own[at]), "its_worst_days": mean(market[at])}


def _lately(one: Course, at: int, every: Together, lacks: list[Lack]) -> dict[str, Figure]:
    """Its slope alone over the last sessions and over the year before them, and the change: one
    regression that gives each span its own level and slope, so the change has an error."""
    if (has := len(every.sessions)) < LATELY + YEAR:
        lacks.append(Lack(one.name, "slope_change", f"{LATELY + YEAR} sessions", has))
        return {}
    days = every.last(LATELY + YEAR)
    late = np.arange(LATELY + YEAR) >= YEAR
    x = days.returns[:, at]
    if not all(np.ptp(x[span]) > 0 for span in (late, ~late)):
        moved = f"a move in the last {LATELY} sessions and in the {YEAR} before"
        lacks.append(Lack(one.name, "slope_change", moved, 0))
        return {}
    fitted = slopes_over_time(
        days.returns[:, 0], np.column_stack((late, np.where(late, 0.0, x), np.where(late, x, 0.0)))
    )
    begun, turned, last = days.starts[0].item(), days.starts[YEAR].item(), days.sessions[-1].item()
    before, lately, change = (fitted.weighed(*by) for by in ((0, 1, 0), (0, 0, 1), (0, -1, 1)))
    return {
        "slope_before": Figure(before[0], begun, turned, YEAR, before[1]),
        "slope_lately": Figure(lately[0], turned, last, LATELY, lately[1]),
        "slope_change": Figure(change[0], begun, last, LATELY + YEAR, change[1]),
    }


def _percent(value: float, signed: bool = False) -> str:
    return f"{100 * value:{'+' if signed else ''}.1f}%"


def _give_or_take(one: Figure) -> dict[str, str]:
    return {"value": f"{one.value:.2f}", "error": f"{one.error or 0.0:.2f}"}


def _sentence(told: Sequence[Subject], index: str | None, days: Together, say: Say) -> str:
    """What each explains in turn, then the first one's slope, its worst days and the change."""
    asked, *others = (
        replace(one, title=say("index")) if one.name == index else one for one in told
    )
    first = others[0]
    parts = [say("explains", title=first.title, share=_percent(first.figures["adds"].value))]
    parts += [
        say(
            "sector_adds" if "without" in one.facts else "adds",
            title=one.title,
            share=_percent(one.figures["adds"].value),
        )
        for one in others[1:]
    ]
    span = {
        "title": asked.title,
        "days": len(days.sessions),
        "last": str(days.sessions[-1]),
        "said": reduce(lambda a, b: say("then", a=a, b=b), parts),
    }
    whole = _percent(asked.figures["explained"].value)
    said = [
        say("over", **span, whole=whole) if len(others) > 1 else say("over_one", **span),
        say("slope", title=first.title, **_give_or_take(first.figures["slope_alone"])),
    ]
    if (change := first.figures.get("slope_change")) is not None:
        lately, before = first.figures["slope_lately"], first.figures["slope_before"]
        spans = {"lately": f"{lately.value:.2f}", "before": f"{before.value:.2f}"}
        said.append(
            say(
                "change",
                days=LATELY,
                **spans,
                value=f"{change.value:+.2f}",
                error=f"{change.error or 0.0:.2f}",
            )
        )
    if (worst := first.figures.get("on_its_worst_days")) is not None:
        came, market = worst.value, first.figures["its_worst_days"].value
        returns = {"came": _percent(came, signed=True), "market": _percent(market, signed=True)}
        said.append(say("worst", title=first.title, days=worst.count, **returns))
    return reduce(lambda a, b: say("and_then", a=a, b=b), said)


def _unchanged(told: Sequence[Subject], say: Say) -> list[str]:
    """Said where the first slope's change is one luck makes: within two of its errors."""
    change = told[1].figures.get("slope_change")
    if change is None or abs(change.value) > 2.0 * (change.error or 0.0):
        return []
    return [say("within_luck")]


def _following(asked: Course) -> Mapping[str, Mapping[str, Any]]:
    """How a share has done beside the Sector it moves with."""
    if asked.sector is None:
        return {}
    names = [asked.name, f"sector:{asked.sector}"]
    return {"beside_its_sector": {"operation": "ANALYZE_COMPARE", "names": names}}
