"""A judged strategy priced once more the way its publisher said it was run: where the figure it was
shown with went.

Nothing here is a verdict. `as_told` takes the positions of the judge's own run and changes one
thing after another until it stands where the publisher stood: the days the figure is over, what a
trade was charged, the close each decision was made on, and the list as it is today, which alone
asks the file again. Each step holds what the ones before it changed, so they add up from the
judged figure to the last, and what is still missing of the publisher's own is what no step
explains. A figure over days that are not all judged here is of another period: what the days both
have came to is told, and no part of the gap is laid to the choice of days or left unexplained. A
step whose prices are not all there attributes nothing. The steps are one fixed set, worked out
once with the judgement and kept in its scorecard: who asks for a file again reads the same ones,
and nobody names another day, cost or list.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Final, NamedTuple

import numpy as np

from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.portfolio_backtesting.contracts import (
    COST_BPS_PER_SIDE_TENTHS_PER_BP,
    FloatArray,
    PortfolioCostPolicy,
    platform_one_way_cost_from_per_side,
)
from alphalattice.capabilities.portfolio_backtesting.metrics import evaluate_net_simple_return_path
from alphalattice.capabilities.quant.level_paths import YEAR_OF_SESSIONS
from alphalattice.control.task_control.strategy_child import NO_ROOM, UNHELD
from alphalattice.control.task_control.strategy_guard import StrategyRefused
from alphalattice.foundation.data_layer.history_file_tries import Claim
from alphalattice.investment.portfolio_strategy_lab.application.list_book import (
    BookPath,
    BoolArray,
    ListBookRefused,
    ListMarket,
    formation_points,
)

_FORTNIGHT: Final = timedelta(days=14)
"""Longer than any exchange stays shut."""
FREE: Final = Decimal(0)
"""What a trade is charged where a publisher names no cost: most figures are shown before any."""


class Held(NamedTuple):
    """A book and its list held beside it, over one market side."""

    market: ListMarket
    path: BookPath
    beside: BookPath


def as_told(
    claim: Claim,
    judged: Held,
    *,
    bps_per_side: int,
    todays: Callable[[Sequence[date]], Held] | None,
) -> dict[str, Any]:
    """The steps from what a file earned to how its publisher ran it.

    Args:
        claim: What its publisher said.
        judged: The judge's own book.
        bps_per_side: What the judge charged a trade.
        todays: The file asked again on the list as it is today, over the sessions it is given;
            None where it was judged on that list, or cannot be asked on it.

    Returns:
        `steps`, each with what the book and its list earned a year, over how many sessions and at
        what rate; `left_out`, the steps that could not be made, with why; `not_compared`, the days
        of its period that were not judged, first and last of each stretch; and, of a publisher's
        figure over judged days alone, how much of it is `not_explained`.
    """
    left_out: list[dict[str, Any]] = []
    own_rate = Decimal(bps_per_side) if judged.path.net_native is None else None
    steps = [_step("judged", judged, slice(None), own_rate)]
    days = judged.market.formation_sessions
    own, why = _claimed_days(claim, judged.market)
    outside = _not_judged(claim, judged.market)
    if why is None:
        steps.append(_step("shared_days" if outside else "its_days", judged, own, own_rate))
    else:
        left_out.append({"step": "its_days", "why": why})
    charged = FREE if claim.costs is None else Decimal(str(claim.costs))
    steps.append(_step("its_costs", judged, own, charged))
    # Where a close is missing the books stay at the open to the end, so no step is laid to it.
    filled: Callable[[str, Held, slice, Decimal], dict[str, Any]] = _step
    if unpriced := _held_without_a_close(judged.market, judged.path, own):
        left_out.append({"step": "at_the_close", "why": "unpriced", "rows": unpriced})
    else:
        filled = _closed_step
        steps.append(filled("at_the_close", judged, own, charged))
    if todays is not None:
        try:
            again = todays(days[own])
            rows = _held_without_a_close(again.market, again.path, slice(None))
            if rows and not unpriced:
                left_out.append({"step": "todays_list", "why": "unpriced", "rows": rows})
            else:
                steps.append(filled("todays_list", again, slice(None), charged))
        except (DataError, ListBookRefused, StrategyRefused) as error:
            if getattr(error, "code", None) in {NO_ROOM, UNHELD}:  # the same run goes on later
                raise
            left_out.append({"step": "todays_list", "why": "not_held"})
    said: dict[str, Any] = {"steps": steps, "left_out": left_out}
    if outside:
        said["not_compared"] = outside
    elif claim.yearly is not None and why != "not_judged":
        said["not_explained"] = claim.yearly - steps[-1]["yearly_return"]
    return said


def _claimed_days(claim: Claim, market: ListMarket) -> tuple[slice, str | None]:
    """Where the holdings a publisher's figure is of stand among the judged ones; all of them, with
    why, where he named no days or too few of them were judged for a yearly figure. Each is formed
    on or after his first day and has ended by his last, as the judge bounds its own span: what is
    formed on the last day is held after it, and earned nothing in his figure."""
    if claim.first is None and claim.last is None:
        return slice(None), "not_said"
    first = date.min if claim.first is None else date.fromisoformat(claim.first)
    last = date.max if claim.last is None else date.fromisoformat(claim.last)
    on = [
        at
        for at, point in enumerate(market.points)
        if first <= point.formation_session and point.holding_end_session <= last
    ]
    if len(on) < YEAR_OF_SESSIONS:
        return slice(None), "not_judged"
    return slice(on[0], on[-1] + 1), None


def _not_judged(claim: Claim, market: ListMarket) -> list[dict[str, str]]:
    """The stretches of a publisher's period, by their first and last days, that were not judged:
    before the first judged day, and after the last holding ended. The latest year held is always
    among them."""
    venue = None if market.paper is None else market.paper.venue
    first, last = market.points[0].formation_session, market.points[-1].holding_end_session
    stretches = []
    if claim.first is not None and (begins := date.fromisoformat(claim.first)) < first:
        stretches.append((begins, first - timedelta(days=1), first - _FORTNIGHT, first))
    if claim.last is not None and (ends := date.fromisoformat(claim.last)) > last:
        after = last + timedelta(days=1)
        stretches.append((after, ends, after, after + 3 * _FORTNIGHT))
    return [
        {"first": begins.isoformat(), "last": ends.isoformat()}
        for begins, ends, near, through in stretches
        if any(
            begins <= point.formation_session <= ends
            for point in formation_points(near, through + _FORTNIGHT, of=venue)
        )
    ]


def _held_without_a_close(market: ListMarket, path: BookPath, days: slice) -> int:
    """How many holdings of a book over some of its days have a bar whose close cannot be read at
    one of the two closes that price them: `_unpriced` where the book held the name."""
    held = path.executed_weights[days] > 0
    return int(np.count_nonzero(held & _unpriced(market)[days]))


def _unpriced(market: ListMarket) -> BoolArray:
    """Where a holding from close to close has no price: a bar stands at one of its closes and
    cannot be read there, or the session between them has none. A name without a bar is valued at
    its last close, as the judge values it, and one that has left is cash. The first and the last
    day are not priced from close to close at all (`at_the_close`)."""
    sessions = np.asarray(market.formation_sessions, dtype="datetime64[D]")
    there: BoolArray = np.ones(market.tradable.shape, dtype=np.bool_)
    there[2:] = market.last_bar[:-2] == sessions[2:, None]
    unread = there & ~market.tradable
    missing: BoolArray = np.zeros(there.shape, dtype=np.bool_)
    if len(missing) > 2:
        between = ~np.isfinite(market.realized_simple_returns[:-2])
        missing[1:-1] = (unread[1:-1] | unread[2:] | between) & ~market.leaves[1:-1]
    return missing


def _closed_step(name: str, held: Held, days: slice, bps_per_side: Decimal) -> dict[str, Any]:
    """A step at the close, with on how many of its days, the first and the last of its run, the
    books stay filled at the open, and how many holdings of the list have no readable close."""
    told = _step(name, at_the_close(held), days, bps_per_side)
    rows = np.arange(len(held.market.points))
    edges = int(np.count_nonzero(np.isin(rows[days], (rows[0], rows[-1]))))
    of_list = _held_without_a_close(held.market, held.beside, days)
    return (
        told
        | ({"days_at_the_open": edges} if edges else {})
        | ({"list_rows_unpriced": of_list} if of_list else {})
    )


def _net(path: BookPath, bps_per_side: Decimal | None) -> FloatArray:
    """A book's returns with each trade charged at a rate, to a tenth of a point and however high
    its publisher has it; with none, at what its exchange charged."""
    if bps_per_side is None:
        assert path.net_native is not None
        return path.net_native
    tenths = platform_one_way_cost_from_per_side(
        round(COST_BPS_PER_SIDE_TENTHS_PER_BP * bps_per_side)
    )
    net: FloatArray = PortfolioCostPolicy().net_simple_returns(
        gross_simple_returns=path.gross_simple_returns,
        one_way_turnovers=path.one_way_turnovers,
        cost_bps=tenths / COST_BPS_PER_SIDE_TENTHS_PER_BP,
    )
    return net


def _step(name: str, held: Held, days: slice, bps_per_side: Decimal | None) -> dict[str, Any]:
    """What a book and its list earned a year on some of their days, each trade charged so much
    (`_net`): from the close the first was decided on to the open the last holding ended at."""
    points = held.market.points[days]
    ours, listed = (
        evaluate_net_simple_return_path(
            net_simple_returns=_net(path, bps_per_side)[days],
            annual_sessions=held.market.annual_sessions,
        ).annualized_return
        for path in (held.path, held.beside)
    )
    return {
        "step": name,
        "yearly_return": ours,
        "list": listed,
        "first": points[0].formation_session.isoformat(),
        "last": points[-1].holding_end_session.isoformat(),
        "sessions": len(points),
        **({} if bps_per_side is None else {"basis_points_a_side": float(bps_per_side)}),
    }


def at_the_close(held: Held) -> Held:
    """The same books had each been filled at the close it was decided on, and not at the next
    open: what they held is held a night sooner, from close to close. A dividend is taken at the
    open it is paid on, and goes with that day's move.

    A close has no day before the first of a market side and none after its last, so those two days
    stay as they were, and so does a name's day without a price at one of its ends (`_unpriced`),
    which a step over a book that held it does not count (`as_told`)."""
    returns, moves = held.market.realized_simple_returns, held.market.close_moves
    opened = np.where(np.isnan(returns), 0.0, returns)
    closed = opened.copy()
    if len(returns) > 2:
        night = (1.0 + returns[:-2]) * (1.0 + moves[2:]) / (1.0 + moves[1:-1]) - 1.0
        priced = np.isfinite(night) & ~_unpriced(held.market)[1:-1]
        closed[1:-1] = np.where(priced, night, opened[1:-1])
        closed[held.market.leaves] = 0.0  # it is cash from there on, whatever the clock

    def filled(path: BookPath) -> BookPath:
        gross: FloatArray = np.einsum("ij,ij->i", path.executed_weights, closed)
        return replace(path, gross_simple_returns=gross)

    return Held(held.market, filled(held.path), filled(held.beside))


def shown(claim: Claim) -> dict[str, Any]:
    """What a publisher said, as a scorecard keeps it."""
    return {name: said for name, said in claim._asdict().items() if said is not None}


__all__ = ["Held", "as_told", "at_the_close", "shown"]
