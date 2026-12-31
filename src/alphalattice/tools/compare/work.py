"""How far each thing named led the first over the same days, and whether luck alone could have."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from functools import reduce
from math import ceil, sqrt
from typing import Any, Final

import numpy as np
from numpy.typing import NDArray

from alphalattice.capabilities.portfolio_backtesting.active_metrics import TRADING_SESSIONS_PER_YEAR
from alphalattice.capabilities.portfolio_backtesting.metrics import (
    annualized_volatility,
    maximum_drawdown,
)
from alphalattice.capabilities.quant.level_paths import YEAR_OF_SESSIONS
from alphalattice.capabilities.validation.chance import SPOKEN_FROM, TOGETHER, bar
from alphalattice.investment.portfolio_strategy_lab.reporting.strategy_lead import lead
from alphalattice.markets import market as market_of
from alphalattice.protocols.plugin_contract import tool as tool_contract
from alphalattice.protocols.plugin_contract.readers import (
    Course,
    NotHeld,
    Together,
    by_rows,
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
    coarse = next((one for one in found if not one.by_day), None)
    days = (together if coarse is None else by_rows)(found).after(since)
    lately = days if since is not None else days.last(days.rows_of(YEAR))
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
    if any(one.kind == "FILE" for one in found) and len(days.sessions) >= days.rows_of(YEAR):
        subjects = [_yearly(one, own, days) for one, own in zip(found, subjects, strict=True)]
        leads = _of_an_account(found, [_titled(own, index, say) for own in subjects], leads, say)
    grown = _grown(found, subjects, days)
    over = {"days": len(days.sessions), "first": str(days.starts[0])}
    rows = "" if coarse is None else "_rows"
    if not others:
        reference = market_of(None).reference
        led = say("alone", name=_named(found[0]), other=reference if index is None else "NVDA")
    elif len(days.sessions) > len(lately.sessions):
        said = _listed(leads, say)
        if any(judged) or any(one.kind == "FILE" for one in found):  # a file's own rates lead it
            led = say(f"over_all{rows}", **over, said=said)
        else:
            # what each came to comes first: the lead is of the average day, and the two may part
            whole = [
                say("came", title=_titled(one, index, say).title, came=_percent(own))
                for one, own in zip(subjects, grown, strict=True)
            ]
            led = say("over_all_came", **over, came=_listed(whole, say), said=said)
    else:
        led = _listed(leads, say)
    sentence = say(
        f"over{rows}",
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
        deceives=[
            *([] if coarse is None else [say("by_rows", title=coarse.title)]),
            *_deceives(found, subjects, grown, days, since, say),
        ],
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
    if bounded or count >= days.rows_of(YEAR):
        window = days if bounded else days.last(days.rows_of(YEAR))
        figures["volatility_annualized"] = Figure(
            annualized_volatility(window.returns[:, at]) / sqrt(days.apart),
            window.starts[0].item(),
            ended.item(),
            len(window.sessions),
        )
    else:
        lacks.append(Lack(one.name, "volatility_annualized", _sessions(YEAR), days.spanned))
    return figures


def _of_an_account(
    found: Sequence[Course], told: Sequence[Subject], leads: Sequence[str], say: Say
) -> list[str]:
    """The words of a person's own record: beside one other thing the record is what is spoken of,
    first how far apart the two rates of a year are, then what luck makes of the average of its
    rows. Beside several, each one's rate stands before the leads."""
    rates = [one.figures["return_a_year"].value for one in told]
    led = told[-1].figures.get("lead_a_year")
    if len(told) != 2 or led is None:
        return [
            *(
                say("a_year", title=one.title, came=_percent(rate))
                for one, rate in zip(told, rates, strict=True)
            ),
            *leads,
        ]
    own = 0 if found[0].kind == "FILE" else 1
    other, mean = 1 - own, led.value if own else -led.value
    apart = rates[own] - rates[other]
    verdict = _word(told[1], say, of_the_first=own == 0)
    return [
        say(
            f"rates_{'behind' if apart < 0 else 'ahead'}",
            title=told[own].title,
            came=_percent(rates[own]),
            gap=f"{100 * abs(apart):.1f}",
            beside=told[other].title,
            its=_percent(rates[other])
            if found[other].kind == "FILE"
            else say("with_dividends", came=_percent(rates[other])),
        ),
        say(
            f"mean_{'behind' if mean < 0 else 'ahead'}",
            lead=f"{100 * abs(mean):.1f}",
            error=f"{100 * (led.error or 0.0):.1f}",
            word=verdict,
        ),
    ]


def _named(one: Course) -> str:
    """How a call names it: a file by its name, without the folder it stands in."""
    return one.title if one.kind == "FILE" else one.name


def _yearly(one: Course, told: Subject, days: Together) -> Subject:
    """What it came to a year over all these days, as a person's own account is asked about."""
    came = float(np.prod(_moves(one, days))) ** (TRADING_SESSIONS_PER_YEAR / days.spanned) - 1.0
    rests = days.starts[0].item(), days.sessions[-1].item(), len(days.sessions)
    return replace(told, figures={**told.figures, "return_a_year": Figure(came, *rests)})


def _moves(one: Course, days: Together) -> Array:
    """What a dollar put in it at the start of these days was multiplied by on each of them: of
    these sessions alone, none across a gap."""
    low, high = (
        int(np.searchsorted(one.sessions, day)) for day in (days.starts[0], days.sessions[-1])
    )
    path = one.path(low, high)
    held = one.sessions[low : high + 1]
    at_end = np.searchsorted(held, days.sessions)
    at_start = at_end - 1 if days.apart == 1.0 else np.searchsorted(held, days.starts)
    moves = np.asarray(path[at_end] / path[at_start])
    if not np.isfinite(moves).all():  # a Sector none of whose companies was there all along
        raise NotHeld("analysis.no_day_in_common")
    return moves


def _ahead(days: Together, at: int) -> tuple[dict[str, Figure], float, float]:
    """Its lead over the first with the error, a year or over days fewer than one, and the two as
    yearly rates."""
    count = len(days.sessions)
    ahead = days.returns[:, at] - days.returns[:, 0]
    ahead[np.abs(ahead) <= _SAME] = 0.0
    yearly, error = lead(
        ahead,
        np.zeros(count),
        annual_sessions=TRADING_SESSIONS_PER_YEAR / days.apart,
        together=days.rows_of(TOGETHER),
    )
    assert error is not None  # `LEAST` sessions are more than a run of them
    whole = count >= days.rows_of(YEAR)
    span = 1.0 if whole else days.spanned / TRADING_SESSIONS_PER_YEAR
    basis = "a_year" if whole else "over_the_days"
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
    needed = bar(2 * against, count, together=days.rows_of(TOGETHER)) * error
    first, last = days.starts[0].item(), days.sessions[-1].item()
    if days.spanned < SPOKEN_FROM:
        lacks.append(Lack(name, "verdict", _sessions(SPOKEN_FROM), days.spanned))
        return figures, "too short"
    figures["lead_needed"] = Figure(needed, first, last, count)
    if abs(yearly) > needed:
        return figures, "better" if yearly > 0 else "worse"
    years = days.spanned / TRADING_SESSIONS_PER_YEAR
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


def _word(one: Subject, say: Say, *, of_the_first: bool = False) -> str:
    """What one thing's lead over the first means beside luck; `of_the_first`, what it means for
    the first."""
    figures = one.figures
    led = figures.get("lead_a_year") or figures["lead_over_the_days"]
    verdict = one.facts.get("verdict")
    if not led.error and not led.value:
        return say("same")
    if verdict is None:
        return say("tries_not_counted")
    if verdict == "not told apart":
        more = figures.get("more_years")
        return say("never") if more is None else say("later", years=int(more.value))
    if of_the_first:
        verdict = {"better": "worse", "worse": "better"}.get(verdict, verdict)
    return say(verdict.replace(" ", "_"))


def _led(one: Subject, first: str, say: Say) -> str:
    """One thing's lead over the first, its error and what the two mean."""
    figures = one.figures
    basis = "a_year" if "lead_a_year" in figures else "over_the_days"
    led, word = figures[f"lead_{basis}"], _word(one, say)
    return say(
        f"{'behind' if led.value < 0 else 'ahead'}_{basis}",
        title=one.title,
        lead=f"{100 * abs(led.value):.1f}",
        error=f"{100 * (led.error or 0.0):.1f}",
        beside=first,
        word=word,
    )


def _grown(found: Sequence[Course], told: Sequence[Subject], days: Together) -> list[float]:
    """What each came to over all the days the leads are of."""
    came = [one.figures["return"] for one in told]
    if came[0].count == len(days.sessions):
        return [one.value for one in came]
    return [float(np.prod(_moves(one, days))) - 1.0 for one in found]


def _deceives(
    found: Sequence[Course],
    told: Sequence[Subject],
    grown: Sequence[float],
    days: Together,
    since: str | None,
    say: Say,
) -> list[str]:
    """What would mislead a reader of these very figures; `grown` is what each came to over all
    the days the leads are of."""
    index = _index(found)
    first, warned = _titled(told[0], index, say), []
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
