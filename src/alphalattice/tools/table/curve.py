"""What an account was worth by day, as somebody shows it, set beside the index over its own days.

A curve says how a strategy did and nothing of how. It is held to the mark a judged file's lead is
held to, one way alone: whether it led by more than luck would. What it hides is said each time,
and no word of a judge's is given on it.

The latest year of prices is read for no curve: a person could turn a curve until it won there, and
learn what stays closed until a strategy is put to work. It is set beside the index to that day.

Its points may stand a day, a week or a month apart; the index is read over the same stretches, and
as many days are kept together in the error as a judge keeps.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import replace
from typing import Any, Final

import numpy as np

from alphalattice.capabilities.portfolio_backtesting.active_metrics import TRADING_SESSIONS_PER_YEAR
from alphalattice.capabilities.quant.level_paths import YEAR_OF_SESSIONS
from alphalattice.capabilities.validation.chance import SPOKEN_FROM, TOGETHER, error_of
from alphalattice.investment.portfolio_strategy_lab.reporting.strategy_lead import (
    MANY,
    Lead,
    tries_borne,
)
from alphalattice.protocols.plugin_contract.readers import LEAST, Course, NotHeld, TableColumn
from alphalattice.protocols.plugin_contract.tool import Say

from .frame import DAY, NAME, Array, Table

_ONE: Final = "curve"
"""The name the rows of a curve stand under, which has none of its own."""
HIDES: Final = ("its_list", "its_costs", "known_when", "its_tries")
"""What a curve never shows, by the key of each one's sentence."""


def on_sessions(columns: Mapping[str, TableColumn], sessions: Array) -> dict[str, TableColumn]:
    """The points by the exchange's sessions: a day it was shut shows what the account was worth at
    the last close before it. Of two points that come to one session the later stands. Rows of
    several names are no points, and stay as they are."""
    if DAY not in columns or (NAME in columns and len(set(columns[NAME].values)) > 1):
        return dict(columns)  # the table itself says what it lacks
    days = columns[DAY].values.astype("datetime64[D]")
    at = np.searchsorted(sessions, days, side="right") - 1
    stands = ~np.isnat(days) & (at >= 0)
    order = np.flatnonzero(stands)[np.argsort(days[stands], kind="stable")]
    last = {int(at[row]): int(row) for row in order}
    rows = np.array([last[one] for one in sorted(last)], dtype=np.int64)
    held = {name: replace(one, values=one.values[rows]) for name, one in columns.items()}
    held[DAY] = replace(held[DAY], values=sessions[at[rows]])
    if NAME not in columns:
        held[NAME] = TableColumn(np.full(len(rows), _ONE, dtype=object))
    return held


def beside(
    found: Table, column: str, index: str, courses: Callable[..., tuple[Course, ...]], say: Say
) -> dict[str, Any]:
    """The curve in `column` set beside `index`, a fund or a share whose course the Host reads.

    Raises:
        NotHeld: `table.curve_not_one` for rows of several names, `table.curve_not_worth` for a
            value that is no worth, `table.curve_closed` where every point of it is of the latest
            year, `table.curve_unpriced` where the index has no price over it, or
            `analysis.too_few_days`.
    """
    if len(found.names) != 1:
        raise NotHeld("table.curve_not_one", asked=column, names=len(found.names))
    values = found.column(column).values if found.column(column).number else np.array([np.nan])
    if not (np.isfinite(values) & (values > 0)).all():
        raise NotHeld("table.curve_not_worth", asked=column)
    worth = np.asarray(values, dtype=np.float64)
    at, level = np.asarray(found.places[0]), np.full(len(found.sessions), np.nan)
    [own] = courses([index], every=True)
    closed = 0
    if own.open_to is not None:
        still = found.sessions[at] <= np.datetime64(own.open_to, "D")
        if not still.any():
            raise NotHeld("table.curve_closed", asked=column, to=str(own.open_to))
        closed, worth, at = int(np.count_nonzero(~still)), worth[still], at[still]
    _, rows, places = np.intersect1d(found.sessions, own.sessions, return_indices=True)
    level[rows] = own.worth[places, 0]
    within = np.isfinite(level[at])
    if not within.any():
        raise NotHeld("table.curve_unpriced", asked=index)
    worth, at = worth[within], at[within]
    sessions = int(at[-1] - at[0]) if len(at) else 0
    if sessions < LEAST or len(at) - 1 <= TOGETHER * (len(at) - 1) / sessions:
        raise NotHeld("analysis.too_few_days", has=sessions, needs=LEAST)

    ours, theirs = worth[1:] / worth[:-1] - 1.0, level[at[1:]] / level[at[:-1]] - 1.0
    apart = sessions / len(ours)
    together = max(1, round(TOGETHER / apart))
    ahead, a_year = ours - theirs, TRADING_SESSIONS_PER_YEAR / apart
    error = error_of(ahead, together=together)
    assert error is not None  # `LEAST` sessions are more than are kept together
    lead = Lead(float(ahead.mean()) * a_year, error * a_year)
    years = sessions / TRADING_SESSIONS_PER_YEAR
    whole = sessions >= YEAR_OF_SESSIONS
    span = 1.0 if whole else years
    borne = tries_borne(lead, len(ours), together=together) if sessions >= SPOKEN_FROM else None

    def came(moves: Array) -> dict[str, float]:
        path = np.cumprod(np.concatenate(([1.0], 1.0 + moves)))
        grown = float(path[-1] ** (1.0 / years) if whole else path[-1]) - 1.0
        return {
            "return": grown,
            "deepest_fall": float((path / np.maximum.accumulate(path) - 1.0).min()),
        }

    told = {
        "first": str(found.sessions[at[0]]),
        "last": str(found.sessions[at[-1]]),
        "sessions": sessions,
        "points": len(at),
        "sessions_apart": float(apart),
        "points_left_out": int(np.count_nonzero(~within)),
        **({"open_to": str(own.open_to), "points_closed": closed} if closed else {}),
        "a_year": whole,
        "curve": came(ours),
        "beside": {"name": index, **came(theirs)},
        "lead": {"value": lead.yearly * span, "error": error * a_year * span},
        "tries_borne": borne,
        "hides": [say(f"curve_hides_{one}") for one in HIDES],
    }
    return told | {"in_words": _words(told, say)}


def _words(told: Mapping[str, Any], say: Say) -> list[str]:
    """The answer in a few sentences: what both made, the lead with its error, how many tries it
    would bear, and what is asked for once."""
    basis = "a_year" if told["a_year"] else "over_the_days"
    lead, borne = told["lead"], told["tries_borne"]
    made = say(
        f"curve_made_{basis}",
        first=told["first"],
        last=told["last"],
        curve=f"{told['curve']['return']:+.1%}",
        name=told["beside"]["name"],
        beside=f"{told['beside']['return']:+.1%}",
    )
    led = say(
        f"curve_led_{basis}",
        lead=f"{100 * lead['value']:+.1f}",
        error=f"{100 * lead['error']:.1f}",
    )
    if borne is None:
        meant = say("curve_too_short", needed=SPOKEN_FROM)
    elif not borne:
        meant = say("curve_borne_none")
    elif borne >= MANY:
        meant = say("curve_borne_many")
    else:
        meant = say("curve_borne", borne=borne)
    shut = [say("curve_closed", day=told["last"])] if "open_to" in told else []
    return [made, *shut, led, meant, *told["hides"], say("curve_asks")]


__all__ = ["HIDES", "beside", "on_sessions"]
