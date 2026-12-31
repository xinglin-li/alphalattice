"""How far each thing named led the first over the same days, and whether luck alone could have."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from functools import reduce
from math import ceil
from typing import Any, Final

import numpy as np
from numpy.typing import NDArray

from alphalattice.capabilities.portfolio_backtesting.active_metrics import TRADING_SESSIONS_PER_YEAR
from alphalattice.capabilities.portfolio_backtesting.metrics import (
    annualized_volatility,
    maximum_drawdown,
)
from alphalattice.capabilities.quant.level_paths import YEAR_OF_SESSIONS
from alphalattice.capabilities.validation.chance import SPOKEN_FROM, bar
from alphalattice.investment.portfolio_strategy_lab.reporting.strategy_lead import lead
from alphalattice.markets import market as market_of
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

YEAR: Final = YEAR_OF_SESSIONS
"""The sessions of a year: what each came to is told for the last so many where no day is named, and
under so many a lead is told for its days and never as a yearly one."""
LONG: Final = 50.0
"""The years nobody waits for."""
_SAME: Final = 64 * np.finfo(np.float64).eps
"""Two returns nearer than this differ by rounding alone."""


def answer(
    *,
    names: Sequence[str],
    say: Say,
    courses: Callable[..., tuple[Course, ...]],
    since: str | None = None,
    until: str | None = None,
    market_comparison: tool_contract.MarketComparisonReader | None = None,
) -> Told:
    """Each thing named beside the first: what each came to, over the days every other tool takes,
    and whether luck alone makes the difference, which takes all the days they share. Of one alone
    it says what that came to, and how another is put beside it.

    Args:
        names: One to five of them.
        say: The tool's words in the language asked.
        courses: What a dollar in each came to.
        since: The day to count all of it from, at its close; where left out, the returns are of the
            last 252 sessions and the leads of every day all of them have.
        until: The ending close; the newest one where left out.
    """
    end = {} if until is None else {"until": until}
    if (
        market_comparison is not None
        and (aligned := market_comparison(names, since=since, **end)) is not None
    ):
        return tool_contract.market_comparison_answer(aligned, say, until=until, date_first=True)
    found = [*{one.name: one for one in courses(names, every=True)}.values()]
    if until is not None:
        found = list(courses_through(found, since, until))
    days = together(found).after(since)
    lately = days if since is not None else days.last(YEAR)
    lacks: list[Lack] = []
    subjects = [
        Subject(one.name, one.title, _own(one, at, lately, lacks, bounded=until is not None), {})
        for at, one in enumerate(found)
    ]
    index = _index(found)
    first, others = _titled(subjects[0], index, say), subjects[1:]
    came = [_came(_titled(one, index, say), say) for one in subjects]
    judged = [found[0].judged or one.judged for one in found]
    leads, against = [], len(others) - sum(judged[1:])
    for at, one in enumerate(others, start=1):
        if judged[at] and index in {first.name, one.name}:  # the market's figures alone
            subjects[at] = Subject(one.name, one.title, one.figures, {"beside": first.name})
            title = next(each.title for each in (one, subjects[0]) if each.name != index)
            leads.append(say("judged_apart", title=title))
            continue
        if judged[at]:  # its own judge gave its one verdict, with the versions tried counted
            led = _ahead(days, at)[0]
            subjects[at] = Subject(one.name, one.title, one.figures | led, {"beside": first.name})
            leads.append(_led(_titled(subjects[at], index, say), first.title, say))
            continue
        figures, verdict = _beside(one.name, days, at, against, lacks)
        ahead = {"better": found[at], "worse": found[0]}.get(verdict)
        if ahead is not None and ahead.todays_members:  # as its own scorecard says of a lead
            verdict = "cannot be told"
        subjects[at] = Subject(
            one.name,
            one.title,
            one.figures | figures,
            {"verdict": verdict, "beside": first.name},
        )
        leads.append(_led(_titled(subjects[at], index, say), first.title, say))
    over = {"days": len(days.sessions), "first": str(days.starts[0])}
    if not others:
        reference = market_of(None).reference
        led = say("alone", name=first.name, other=reference if index is None else "NVDA")
    elif len(days.sessions) > len(lately.sessions):
        led = say("over_all", **over, said=_listed(leads, say))
    else:
        led = _listed(leads, say)
    sentence = say(
        "over",
        first=str(lately.starts[0]),
        last=str(lately.sessions[-1]),
        days=len(lately.sessions),
        came=_listed(came, say),
        led=led,
    )
    return Told(
        sentence=tool_contract.ending_first(say, sentence, lately.sessions[-1].item(), until),
        basis="OPEN_TO_OPEN" if days.opens else "CLOSE_TO_CLOSE",
        subjects=subjects,
        lacks=lacks,
        deceives=_deceives(found, subjects, days, since, say),
        following=_following(found, subjects) if until is None else {},
    )


def _own(
    one: Course, at: int, days: Together, lacks: list[Lack], *, bounded: bool
) -> dict[str, Figure]:
    """What one came to over these days, its deepest fall in them, and how far it swung in the last
    year of them."""
    begun, ended, count = days.starts[0], days.sessions[-1], len(days.sessions)
    moves = _moves(one, days)

    def rests(value: float) -> Figure:
        return Figure(float(value), begun.item(), ended.item(), count)

    figures = {
        "return": rests(np.prod(moves) - 1.0),
        "deepest_fall_since": rests(-abs(maximum_drawdown(np.log(moves)))),
    }
    if bounded or count >= YEAR:
        window = days if bounded else days.last(YEAR)
        figures["volatility_annualized"] = Figure(
            annualized_volatility(window.returns[:, at]),
            window.starts[0].item(),
            ended.item(),
            len(window.sessions),
        )
    else:
        lacks.append(Lack(one.name, "volatility_annualized", _sessions(YEAR), count))
    return figures


def _moves(one: Course, days: Together) -> Array:
    """What a dollar put in it at the start of these days was multiplied by on each of them: of
    these sessions alone, none across a gap."""
    low, high = (
        int(np.searchsorted(one.sessions, day)) for day in (days.starts[0], days.sessions[-1])
    )
    path = one.path(low, high)
    at_end = np.searchsorted(one.sessions[low : high + 1], days.sessions)
    moves = np.asarray(path[at_end] / path[at_end - 1])
    if not np.isfinite(moves).all():  # a Sector none of whose companies was there all along
        raise NotHeld("analysis.no_day_in_common")
    return moves


def _ahead(days: Together, at: int) -> tuple[dict[str, Figure], float, float]:
    """Its lead over the first with the error, a year or over days fewer than one, and the two as
    yearly rates."""
    count = len(days.sessions)
    ahead = days.returns[:, at] - days.returns[:, 0]
    ahead[np.abs(ahead) <= _SAME] = 0.0
    yearly, error = lead(ahead, np.zeros(count))
    assert error is not None  # `LEAST` sessions are more than a run of them
    span = 1.0 if count >= YEAR else count / TRADING_SESSIONS_PER_YEAR
    basis = "a_year" if count >= YEAR else "over_the_days"
    first, last = days.starts[0].item(), days.sessions[-1].item()
    led = Figure(yearly * span, first, last, count, error * span)
    return {f"lead_{basis}": led}, yearly, error


def _beside(
    name: str, days: Together, at: int, against: int, lacks: list[Lack]
) -> tuple[dict[str, Figure], str]:
    """Its lead over the first with the error, how far it must lead to be told apart, and the word.

    The question is which of the two, so each comparison is read both ways, and luck calls either
    the better one time in twenty over all the comparisons asked.
    """
    count = len(days.sessions)
    figures, yearly, error = _ahead(days, at)
    needed = bar(2 * against, count) * error
    first, last = days.starts[0].item(), days.sessions[-1].item()
    if count < SPOKEN_FROM:
        lacks.append(Lack(name, "verdict", _sessions(SPOKEN_FROM), count))
        return figures, "too short"
    figures["lead_needed"] = Figure(needed, first, last, count)
    if abs(yearly) > needed:
        return figures, "better" if yearly > 0 else "worse"
    years = count / TRADING_SESSIONS_PER_YEAR
    # an error narrows as the root of the years, so the lead reaches the bar after so many
    more = years * (needed / yearly) ** 2 - years if yearly else np.inf
    if more <= LONG:  # in whole years, as the sentence says it
        figures["more_years"] = Figure(float(ceil(more)), first, last, count)
    return figures, "not told apart"


def _index(found: Sequence[Course]) -> str | None:
    """The name the market's fund goes by among the things compared."""
    return next((one.name for one in found if one.kind == "INDEX"), None)


def _titled(one: Subject, index: str | None, say: Say) -> Subject:
    """The index as a sentence names it."""
    return replace(one, title=say("index")) if one.name == index else one


def _sessions(count: int) -> str:
    return f"{count} sessions"


def _percent(value: float) -> str:
    return f"{100 * value:+.1f}%"


def _listed(parts: Sequence[str], say: Say) -> str:
    return reduce(lambda a, b: say("then", a=a, b=b), parts)


def _came(one: Subject, say: Say) -> str:
    return say("came", title=one.title, came=_percent(one.figures["return"].value))


def _led(one: Subject, first: str, say: Say) -> str:
    """One thing's lead over the first, its error and what the two mean."""
    figures = one.figures
    basis = "a_year" if "lead_a_year" in figures else "over_the_days"
    led, verdict = figures[f"lead_{basis}"], one.facts.get("verdict")
    if not led.error and not led.value:
        word = say("same")
    elif verdict is None:
        word = say("tries_not_counted")
    elif verdict == "not told apart":
        more = figures.get("more_years")
        word = say("never") if more is None else say("later", years=int(more.value))
    else:
        word = say(verdict.replace(" ", "_"))
    return say(
        f"{'behind' if led.value < 0 else 'ahead'}_{basis}",
        title=one.title,
        lead=f"{100 * abs(led.value):.1f}",
        error=f"{100 * (led.error or 0.0):.1f}",
        beside=first,
        word=word,
    )


def _deceives(
    found: Sequence[Course], told: Sequence[Subject], days: Together, since: str | None, say: Say
) -> list[str]:
    """What would mislead a reader of these very figures."""
    index = _index(found)
    first, warned = _titled(told[0], index, say), []
    came = [one.figures["return"] for one in told]
    grown = [one.value for one in came]
    if came[0].count != len(days.sessions):  # told for the last year, the leads for longer
        grown = [float(np.prod(_moves(one, days))) - 1.0 for one in found]
    for one, own in zip((_titled(one, index, say) for one in told[1:]), grown[1:], strict=True):
        led = one.figures.get("lead_a_year", one.figures.get("lead_over_the_days"))
        if led is None:  # a judged file beside the index, which no lead is told of
            continue
        if (own - grown[0]) * led.value < 0:
            warned.append(say("compounded", title=one.title, beside=first.title))
    return warned + [say(key, **filled) for key, filled in days.hides(found, since)]


def _following(found: Sequence[Course], told: Sequence[Subject]) -> Mapping[str, Mapping[str, Any]]:
    """For two shares or funds, whether the gap between their prices closes again; and for the first
    difference that stands, what the two move with."""
    gap: dict[str, Mapping[str, Any]] = {}
    if len(found) == 2 and all(one.kind in {"SHARE", "INDEX"} for one in found):
        gap["does_their_gap_close"] = {
            "operation": "ANALYZE_GAP",
            "pair": [one.name for one in found],
        }
    for one in told[1:]:
        if one.facts.get("verdict") in {"better", "worse"}:
            pair = [name for name in (one.name, found[0].name) if name != _index(found)]
            return {"what_it_moves_with": {"operation": "ANALYZE_RELATE", "names": pair}, **gap}
    return gap
