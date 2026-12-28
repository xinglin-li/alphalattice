"""Twenty days of an installed strategy and of a file, both under the one set of their owner's
limits."""

from __future__ import annotations

from collections.abc import Callable, Iterator, Sequence
from datetime import date
from itertools import pairwise
from typing import Any, Final, NamedTuple

import numpy as np
import pytest

from alphalattice.foundation.data_layer.owner_limits import OwnerLimits
from alphalattice.investment.portfolio_strategy_lab.application.decision_updates import (
    LineAtClose,
    PortfolioUpdatePublication,
    advance_decision_state,
    line_at_close,
)
from alphalattice.investment.portfolio_strategy_lab.application.file_parts import (
    open_file_parts,
    opening_book,
    stuck_at_close,
    told_at_close,
)
from alphalattice.investment.portfolio_strategy_lab.application.limited_day import (
    DayRules,
    Settled,
    fall_now,
)
from alphalattice.investment.portfolio_strategy_lab.application.strategy_book import LastBook
from tests.portfolio_strategy_lab.synthetic_numerical import (
    HASH,
    build_numerical,
    prepared_for,
    snapshot_for,
)
from tests.unit.portfolio_strategy_lab.application import test_file_parts as files
from tests.unit.portfolio_strategy_lab.application.test_decision_updates import _at
from tests.unit.portfolio_strategy_lab.application.test_file_book import _answer, _running
from tests.unit.portfolio_strategy_lab.application.test_list_book import Prices, _points, _weekdays

TEST_SOURCE = "src/alphalattice/investment/portfolio_strategy_lab/application/decision_updates.py"
DAYS: Final = 20
SECTORS: Final = 4
type Day = PortfolioUpdatePublication
type Replay = Callable[..., list[Day]]
"""The days under one set of limits, or under each of several in turn, a day each."""


def _rules(
    limits: OwnerLimits | None, days: Sequence[Day], line: LineAtClose, axis: Sequence[str]
) -> DayRules | None:
    """What the Host makes of the limits for the next day, each name's Sector by its place."""
    if limits is None:
        return None
    settled = [
        Settled(
            one.entry.schedule.entry_session,
            one.entry.schedule.holding_end_session,
            one.net_return_5bps,
        )
        for events in (*(day.events for day in days), line.events)
        for one in events
        if one.net_return_5bps is not None
    ]
    last = days[-1].pending_proposal if days else None
    before = None if last is None or last.limits is None else last.limits.fall
    fall = fall_now(settled, opened=None, deepest=limits.deepest_fall, before=before)
    return DayRules(limits, fall, {name: f"S{at % SECTORS}" for at, name in enumerate(axis)})


def _installed(_monkeypatch: pytest.MonkeyPatch) -> Replay:
    world = build_numerical()

    def replay(*limits: OwnerLimits | None) -> list[Day]:
        days: list[Day] = []
        for day in range(world.first, world.first + DAYS):
            before, seen = days[-1] if days else None, snapshot_for(world, day)
            line = line_at_close(checkpoint=world.checkpoint, previous=before, observed=seen)
            days.append(
                advance_decision_state(
                    checkpoint=world.checkpoint,
                    previous=before,
                    prepared=prepared_for(world, day),
                    observed=seen,
                    plan_hash=HASH,
                    published_at=_at(world.sessions[day], 21),
                    line=line,
                    rules=_rules(
                        limits[len(days) % len(limits)],
                        days,
                        line,
                        world.checkpoint.ordered_listing_ids,
                    ),
                )
            )
        return days

    return replay


def _file(monkeypatch: pytest.MonkeyPatch) -> Replay:
    """Four parts that ask for four of twelve names in turn, on falling prices."""
    rng, parts = np.random.default_rng(1227), 4
    names = tuple(f"N{at:02d}" for at in range(12))
    monkeypatch.setattr(files, "NAMES", names)
    close = 100 * np.exp(np.cumsum(rng.normal(-0.002, 0.02, (DAYS + 8, 12)), axis=0))
    opens = close * np.exp(rng.normal(0, 0.008, close.shape))
    prices = Prices(
        _weekdays(date(2025, 5, 5), DAYS + 8),
        {name: list(zip(opens[:, at], close[:, at], strict=True)) for at, name in enumerate(names)},
        {},
    )

    def asks(day: int) -> dict[str, float]:
        order = np.argsort(np.sin(np.arange(12) * 1.7 + day / 3))
        return {names[at]: share for at, share in zip(order, (0.4, 0.25, 0.2, 0.15), strict=False)}

    held = tuple({name: share / parts for name, share in asks(at).items()} for at in range(parts))
    book = opening_book(
        LastBook(prices.days[3], 4, held, (0.0,) * parts, {}), names, _points(prices.days)[3]
    )
    running = _running(
        parts=parts,
        largest_name=0.3,
        ordered_listing_ids=names,
        listing_labels=names,
        initial_book=book,
    )

    def replay(*limits: OwnerLimits | None) -> list[Day]:
        days: list[Day] = []
        for row in range(4, 4 + DAYS):
            before, seen = days[-1] if days else None, files._seen(prices, row)
            line = line_at_close(
                checkpoint=running,
                previous=before,
                observed=seen,
                open_selected_book=open_file_parts,
            )
            told = told_at_close(line.book, seen)
            answer = _answer(
                formation_session=prices.days[row],
                part=row % parts,
                told=told,
                asked=tuple(sorted(asks(row).items())),
                stuck=stuck_at_close([*dict(told), *asks(row)], seen),
                departed=(),
            )
            days.append(
                advance_decision_state(
                    checkpoint=running,
                    previous=before,
                    prepared=answer,
                    observed=seen,
                    plan_hash=HASH,
                    published_at=_at(prices.days[row], 21),
                    open_selected_book=open_file_parts,
                    line=line,
                    rules=_rules(limits[len(days) % len(limits)], days, line, names),
                )
            )
        return days

    return replay


class World(NamedTuple):
    """One strategy at work, and its twenty days with no limit set."""

    replay: Replay
    plain: list[Day]


@pytest.fixture(scope="module", params=[_installed, _file], ids=["installed", "file"])
def world(request: pytest.FixtureRequest) -> Iterator[World]:
    with pytest.MonkeyPatch.context() as monkeypatch:
        replay: Replay = request.param(monkeypatch)
        yield World(replay, replay(None))


def _entries(days: Sequence[Day]) -> tuple[Any, Any]:
    """What was held before each entry of the replay and after it, a row an entry."""
    entries = [day.active_entry for day in days if day.active_entry is not None]
    before = np.array([one.pretrade_weights for one in entries])
    return before, np.array([one.entry.weights for one in entries])


@pytest.mark.proves("portfolio_strategy_lab.a_limited_book_goes_on_day_by_day")
def test_twenty_days_keep_inside_the_one_set_of_limits(world: World) -> None:
    """Every entry buys no name and no Sector past its limit, and buys and sells no more than the
    day's; the strategy's own book would have been past each."""
    limits = OwnerLimits(largest_name=0.04, largest_sector=0.2, traded_a_day=0.05)
    of = np.arange(len(_entries(world.plain)[0][0])) % SECTORS

    def most(days: Sequence[Day]) -> tuple[float, float, float]:
        """The largest name and Sector anything was bought into, and the most traded in a day."""
        before, after = _entries(days)
        bought, sold = np.maximum(after - before, 0.0), np.maximum(before - after, 0.0)
        sectors = np.array([np.bincount(of, row, SECTORS) for row in after])
        into = np.array([np.bincount(of, row, SECTORS) for row in bought]) > 1e-9
        name = np.where(bought > 1e-9, after, 0.0).max()
        return name, np.where(into, sectors, 0.0).max(), max(bought.sum(1).max(), sold.sum(1).max())

    held, own = most(world.replay(limits)), most(world.plain)
    bounds = (limits.largest_name, limits.largest_sector, limits.traded_a_day)
    assert all(share <= bound + 1e-6 for share, bound in zip(held, bounds, strict=True)), held
    assert all(share > bound for share, bound in zip(own, bounds, strict=True)), own


@pytest.mark.proves("portfolio_strategy_lab.a_limited_book_goes_on_day_by_day")
def test_an_entry_keeps_the_limits_its_day_was_sealed_with(world: World) -> None:
    """The owner sets others every day, so each entry is settled while those of the day after
    stand: it keeps inside its own and goes past the others."""
    name, trading = 0.04, 0.05
    days = world.replay(OwnerLimits(largest_name=name), OwnerLimits(traded_a_day=trading))
    before, after = _entries(days[1:])
    bought = np.maximum(after - before, 0.0)
    into, traded = np.where(bought > 1e-9, after, 0.0).max(axis=1), bought.sum(axis=1)
    assert len(traded) == DAYS - 1
    assert into[::2].max() <= name + 1e-6 and traded[1::2].max() <= trading + 1e-6
    assert into[1::2].max() > name + 1e-6 and traded[::2].max() > trading + 1e-6
    # each entry keeps what they changed on its own open, which the close before had estimated
    said = [(day.pending_proposal, later.active_entry) for day, later in pairwise(days)]
    for proposal, entry in said:
        assert proposal and proposal.limits and entry and entry.limits
        assert entry.limits.limits == proposal.limits.limits
        given = {one.listing_id: one.given for one in entry.limits.changed}
        assert given and set(given.values()) <= set(entry.target_weights)
        assert entry.limits.changed != proposal.limits.changed


@pytest.mark.proves("portfolio_strategy_lab.a_limited_book_goes_on_day_by_day")
def test_limits_that_nothing_meets_change_no_bit_of_twenty_books(world: World) -> None:
    wide = OwnerLimits(largest_name=1.0, largest_sector=1.0, traded_a_day=1.0, deepest_fall=0.99)
    under = world.replay(wide)
    books = [[one.book.content_hash for one in days] for days in (under, world.plain)]
    assert books[0] == books[1]


@pytest.mark.proves("portfolio_strategy_lab.a_limited_book_goes_on_day_by_day")
def test_a_book_past_its_fall_buys_nothing_from_that_day_on(world: World) -> None:
    """It goes on selling all the same."""
    plain = np.cumprod(
        [
            1.0 + one.net_return_5bps
            for day in world.plain
            for one in day.events
            if one.net_return_5bps
        ]
    )
    deepest = float((1.0 - plain / np.maximum.accumulate(plain)).max())
    days = world.replay(OwnerLimits(deepest_fall=deepest / 2.0))
    sealed = [day.pending_proposal for day in days]
    fallen = [bool(one and one.limits and one.limits.fall) for one in sealed]
    first = fallen.index(True)
    assert 0 < first < DAYS - 2 and all(fallen[first:])
    before, after = _entries(days[first + 1 :])
    assert np.maximum(after - before, 0.0).max() <= 1e-9
    assert (before - after).max() > 1e-6
