"""What stands beside a verdict's word and never moves it: what is left of a lead when trading costs
more, and how a file has done on the days since it was written, which nobody could have fitted it
to.

Both are worked out at each read from the days a scorecard kept, so no book is walked again. Each
number stands with its error, so it is said only of as many sessions as a word is spoken over.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date
from typing import Any, Final, NamedTuple

import numpy as np

from alphalattice.capabilities.domain_contracts.runtime_resources import message_entries
from alphalattice.capabilities.portfolio_backtesting.active_metrics import (
    TRADING_SESSIONS_PER_YEAR,
)
from alphalattice.capabilities.portfolio_backtesting.contracts import (
    FloatArray,
    PortfolioCostPolicy,
    PortfolioPerSideCostAssumption,
)
from alphalattice.capabilities.validation.chance import SPOKEN_FROM, TOGETHER, fell
from alphalattice.investment.portfolio_strategy_lab.reporting.strategy_lead import lead

DEARER: Final = (2, 3)
"""How many times what a trade was charged the lead is worked out at besides."""


class Since(NamedTuple):
    """The days nobody could have fitted a file to."""

    written: date
    """The first day its bytes are known to have stood here as they are, as a person is told it."""
    sessions: int
    """How many sessions of later exchange days have closed."""
    public: bool = False
    """Whether that day is the one its publisher made it public on."""
    exchange_day: date | None = None
    """The exchange's day of that moment, whose later sessions count; None where it is `written`."""


def at_costs(scorecard: Mapping[str, Any]) -> list[dict[str, Any]]:
    """A strategy's lead had each trade cost twice and three times as much, its list's too; none
    from a scorecard that kept no trading, or whose span is too short for an error."""
    daily = scorecard["daily"]
    if "traded_more" not in daily or len(daily["sessions"]) < SPOKEN_FROM:
        return []
    charged = scorecard.get("costs", {}).get("basis_points_a_side")
    if charged is None:
        return []
    rate = PortfolioPerSideCostAssumption.from_bps_per_side(charged).platform_cost_bps
    (whole,) = PortfolioCostPolicy().cost_fraction(one_way_turnover=np.ones(1), cost_bps=rate)
    ours, listed, more = (np.asarray(daily[of]) for of in ("strategy", "list", "traded_more"))
    return [
        {"times": times, "basis_points_a_side": times * charged}
        | {"lead": lead(ours - (times - 1) * whole * more, listed)._asdict()}
        for times in DEARER
    ]


class Ended(NamedTuple):
    """A lead or a ranking that stopped: the year from which there is none left, and what it was
    before and since."""

    year: int
    before: float
    since: float


def ended(scorecard: Mapping[str, Any]) -> Ended | None:
    """The year a strategy's lead stopped (`stopped`), and what it was a year before and since."""
    daily = scorecard["daily"]
    ahead = np.asarray(daily["strategy"], dtype=np.float64) - np.asarray(daily["list"])
    found = stopped(daily["sessions"], ahead)
    if found is None:
        return None
    before, since = (part * TRADING_SESSIONS_PER_YEAR for part in (found.before, found.since))
    return Ended(found.year, before, since)


def stopped(days: Sequence[str], values: FloatArray, *, together: int = TOGETHER) -> Ended | None:
    """The first year from which on the mean of some days is above zero no more, over a year of
    sessions or longer and by more than luck moves it; None where it still is."""
    years = np.array([int(day[:4]) for day in days], dtype=np.int64)
    for year in np.unique(years)[1:]:
        before, since = values[years < year], values[years >= year]
        if since.size < TRADING_SESSIONS_PER_YEAR:
            return None
        if since.mean() <= 0 and fell(before, since, together=together):
            return Ended(int(year), float(before.mean()), float(since.mean()))
    return None


def judged_since(
    since: Since, days: Sequence[str], *, needed: int = SPOKEN_FROM
) -> tuple[dict[str, Any], slice]:
    """How many sessions there were since a file was written, how many of them are among the `days`
    it was judged on and how many a number is `needed` of; and where those days stand."""
    first = since.written.isoformat()
    after = (since.exchange_day or since.written).isoformat()
    judged = sum(day > after for day in days)
    said = {"written": first, "sessions": since.sessions, "judged": judged, "needed": needed}
    if since.public:
        said["public"] = True
    return said, slice(len(days) - judged, None)


def lead_since(scorecard: Mapping[str, Any], since: Since) -> dict[str, Any]:
    """The days since a strategy's file was written, and from enough of them on its lead over those
    it was judged on, with its error: of those days whole, and no yearly one."""
    daily = scorecard["daily"]
    said, own = judged_since(since, daily["sessions"])
    if said["judged"] < said["needed"]:
        return said
    found = lead(np.asarray(daily["strategy"][own]), np.asarray(daily["list"][own]))
    assert found.error is not None  # a word's days are more than an error's
    years = said["judged"] / TRADING_SESSIONS_PER_YEAR
    return said | {"lead": {"over_the_span": found.yearly * years, "error": found.error * years}}


def since_words(said: Mapping[str, Any], came: str | None) -> str:
    """The sentence for the days since a file was written, with what it `came` to on them once
    there are enough."""
    one = said["sessions"] == 1
    passed = f"{said['sessions']:,} later exchange session{' has' if one else 's have'} closed"
    known = (
        f"The file has stood here as it is since {said['written']} at the latest; {passed},"
        " which nobody could have fitted it to"
    )
    messages = message_entries()
    if came is None:
        return str(messages["report.strategy.since_short"]["words"]["en"]).format(
            since=known, needed=f"{said['needed']:,}"
        )
    return str(messages["report.strategy.since_judged"]["words"]["en"]).format(
        since=known, judged=f"{said['judged']:,}", came=came
    )


__all__ = [
    "DEARER",
    "Ended",
    "Since",
    "at_costs",
    "ended",
    "judged_since",
    "lead_since",
    "since_words",
    "stopped",
]
