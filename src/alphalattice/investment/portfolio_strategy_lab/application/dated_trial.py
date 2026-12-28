"""The Nasdaq-100 on each day's own members, for a file that is judged on it.

Up to the first session the workspace saw the list itself, a day's names are the filing's in force
and its prices the list's own; from there on both are the workspace's. A judgement with too few of
its member days priced would be of the companies that happened to be served, so it is not made.
"""

from __future__ import annotations

from collections.abc import Collection, Iterator, Mapping, Sequence
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, NamedTuple

import numpy as np

from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.feature_engine.runtime.dated_days import DatedMarket
from alphalattice.foundation.feature_engine.runtime.strategy_days import (
    LIST,
    StrategyDay,
    listed,
    own_list_since,
    strategy_days,
    workspace_manifest,
)
from alphalattice.foundation.market_data_ops.sources.filings import NASDAQ_100_LIST
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
from alphalattice.investment.portfolio_strategy_lab.application.list_book import (
    ListMarket,
    formation_points,
    list_market,
)
from alphalattice.investment.portfolio_strategy_lab.application.strategy_run import ListDays

if TYPE_CHECKING:
    from alphalattice.foundation.feature_engine.catalog.contracts import FeatureCatalog

YEARS_NOT_IN: Final = "strategy_judge.years_not_in_yet"
"""The refusal of a judgement whose list's older prices are still to be read."""
LEAST_PRICED: Final = 0.85
"""The least share of a year's member days that must have a price for the year to be judged."""


class DatedInputs(NamedTuple):
    """What a run over the list's own days reads, and how much of the list had a price."""

    market: ListMarket
    days: ListDays
    priced: dict[str, Any]


def is_dated(workspace: Path) -> bool:
    """Whether the workspace's list is judged on each day's own members: the Nasdaq-100 is."""
    return bool(workspace_manifest(MarketDataRepository(workspace)).has_small_sectors)


def dated_inputs(
    workspace: Path,
    catalog: FeatureCatalog,
    sessions: Sequence[date],
    known_us: int,
    lived: Mapping[date, int],
    held: Collection[str] = (),
    *,
    settled: bool = False,
) -> DatedInputs:
    """The market side of the list on its own members over some sessions, with the names `held`,
    what reads its days, and the share of its member days with a price. A company read before a
    split known by then has no price of those days; where the list must be `settled`, there is none.

    Raises:
        DataError: `YEARS_NOT_IN` where prices of it are still to be asked for, or to be read
            again; `strategy_judge.too_few_prices`, with the year and its share.
    """
    since = own_list_since(workspace)
    own = tuple(day for day in sessions if day >= since)
    before = sessions[: len(sessions) - len(own)]
    members = dict(listed(workspace, own, now_us=known_us, lived=lived)) if own else {}
    besides = {name for day in members.values() for name in day}.union(held)
    dated = DatedMarket.read(
        workspace,
        catalog,
        NASDAQ_100_LIST,
        sessions[0],
        sessions[-1],
        known_us=known_us,
        besides=besides,
    )
    if awaited := dated.listed.owed if settled else dated.listed.unasked:
        raise DataError(
            f"prices of {awaited} of the list's companies are still to come in", code=YEARS_NOT_IN
        )
    members |= {day: dated.listed.members[day] for day in before}
    priced = priced_days(dated, members, since)
    points = formation_points(sessions[0], sessions[-1])
    market = list_market(
        universe=LIST,
        points=points,
        members=members,
        held=held,
        bars=dated.market.bars,
        actions=dated.market.actions,
        revision=dated.market.revision,
    )

    def days(asked: Sequence[date]) -> Iterator[StrategyDay]:
        early = [day for day in asked if day in dated.listed.members and day not in own]
        yield from dated.days(early)
        if later := asked[len(early) :]:
            yield from strategy_days(workspace, catalog, later, now_us=known_us, lived=lived)

    called = {**dated.symbols, **dated.called}
    return DatedInputs(market, ListDays(LIST, members, days, called), priced)


def priced_days(
    dated: DatedMarket, members: Mapping[date, Collection[str]], since: date
) -> dict[str, Any]:
    """By year, the share of the list's member days with a price, and each company without one on
    some of them, with on how many. Before `since` a price must also be proved by a filing."""
    years: dict[int, list[int]] = {}
    without: dict[str, int] = {}
    sessions = np.asarray(list(members), dtype="datetime64[D]")
    listings = {name for names in members.values() for name in names}
    priced = {name: dated.priced(name, sessions) for name in listings}
    for at, (day, names) in enumerate(members.items()):
        year = years.setdefault(day.year, [0, 0])
        for name in names:
            missing = not priced[name][at] or (
                day < since and day in dated.listed.unpriced.get(name, ())
            )
            year[0] += not missing
            year[1] += 1
            if missing:
                without[name] = without.get(name, 0) + 1
    shares = {year: found / asked for year, (found, asked) in years.items()}
    for judged, share in shares.items():
        if share < LEAST_PRICED:
            raise DataError(
                f"only {share:.0%} of the list's member days in {judged} have a price; a year is"
                f" judged from {LEAST_PRICED:.0%} on",
                code="strategy_judge.too_few_prices",
            )
    asked = sum(count for _, count in years.values())
    return {
        "share": sum(count for count, _ in years.values()) / asked if asked else 1.0,
        "years": {str(year): share for year, share in shares.items()},
        "without": [
            {
                "ticker": named.ticker if named else dated.symbols.get(name, name),
                "company": named.issuer if named else dated.symbols.get(name, name),
                "sessions": count,
            }
            for name, count in sorted(without.items(), key=lambda one: (-one[1], one[0]))
            for named in (dated.listed.names.get(name),)
        ],
    }


__all__ = ["YEARS_NOT_IN", "DatedInputs", "dated_inputs", "is_dated", "priced_days"]
