"""The Nasdaq-100 on each day's own members, for a file that is judged on it.

Up to the first session the workspace saw the list itself, a day's names are the filing's in force
and its prices the list's own; from there on both are the workspace's. A judgement with too few of
its member days priced would be of the companies that happened to be served, so it is not made.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Collection, Iterator, Mapping, Sequence
from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, NamedTuple

import numpy as np

from alphalattice.capabilities.data.errors import DataError
from alphalattice.control.task_control.file_list import FileList, Form
from alphalattice.foundation.feature_engine.runtime.dated_days import DatedMarket
from alphalattice.foundation.feature_engine.runtime.file_lists import (
    NOT_HELD,
    Lacks,
    NamedList,
    by_industry,
    by_largest,
    by_names,
    companies_of,
    industries_on,
    known_listings,
    members_of,
    require_enough,
    traded_from,
)
from alphalattice.foundation.feature_engine.runtime.own_prices import without_builds
from alphalattice.foundation.feature_engine.runtime.strategy_days import (
    LIST,
    StrategyDay,
    closed_sessions,
    listed,
    own_list_since,
    read_at,
    strategy_days,
    workspace_manifest,
)
from alphalattice.foundation.market_data_ops.sources.filings import NASDAQ_100_LIST
from alphalattice.foundation.market_data_ops.storage import coverage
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
    on: NamedList | None = None
    """The list a file names inside it; None for the workspace's own."""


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
    of: FileList | None = None,
    across: bool = False,
) -> DatedInputs:
    """The market side of the list on its own members over some sessions, with the names `held`,
    what reads its days, and the share of its member days with a price. A company read before a
    split known by then has no price of those days; where the list must be `settled`, there is none.
    A file that names a list `of` its own runs on the part of the Nasdaq-100 it names, ranked
    `across` that part or by industry.

    Raises:
        DataError: `YEARS_NOT_IN` where prices of it are still to be asked for, or to be read
            again; `strategy_judge.too_few_prices`, with the year and its share; or, of a list a
            file names, `strategy_judge.list_too_short`, with the day.
    """
    since = own_list_since(workspace)
    own = tuple(day for day in sessions if day >= since)
    before = sessions[: len(sessions) - len(own)]
    at = None if of is None else read_at(workspace, sessions, now_us=known_us, lived=lived)
    members = dict(listed(workspace, own, now_us=known_us, lived=lived, at=at)) if own else {}
    written = written_apart(workspace, of, known_us)
    besides = {name for day in members.values() for name in day}.union(held, written)
    dated = DatedMarket.read(
        workspace,
        catalog,
        NASDAQ_100_LIST,
        sessions[0],
        sessions[-1],
        known_us=known_us,
        besides=besides,
    )
    members |= {day: dated.listed.members[day] for day in before}
    on, universe, sectors = None, LIST, None
    awaited = dated.listed.owed if settled else dated.listed.unasked
    if of is not None and at is not None:
        whole = {day: tuple(members[day]) for day in sessions}
        on = _part(workspace, of, whole, at.known, dated, frozenset(before), written)
        on, universe = replace(on, across=across, at=at), of.line
        members = dict(on.members)
        if of.form is not Form.LARGEST:  # who is largest hangs on the prices of them all
            waits = dated.listed.waits
            awaited = sum(waits[one] or settled for one in waits.keys() & on.union)
    if awaited:
        raise DataError(
            f"prices of {awaited} of the list's companies are still to come in", code=YEARS_NOT_IN
        )
    if on is not None and at is not None:
        require_enough(on)
        store = MarketDataRepository(workspace)
        sectors = industries_on({day: members[day] for day in before}, at.known, store)
        on = replace(on, unpriced=_unpriced(dated, members, since))
    priced = priced_days(dated, members, since)
    points = formation_points(sessions[0], sessions[-1])
    market = list_market(
        universe=universe,
        points=points,
        members=members,
        held=held,
        bars=dated.market.bars,
        actions=dated.market.actions,
        revision=dated.market.revision,
    )

    def days(asked: Sequence[date]) -> Iterator[StrategyDay]:
        early = [day for day in asked if day in dated.listed.members and day not in own]
        yield from dated.days(early, on, sectors)
        if later := asked[len(early) :]:
            yield from strategy_days(workspace, catalog, later, now_us=known_us, lived=lived, on=on)

    called = {**dated.symbols, **dated.called}
    return DatedInputs(market, ListDays(universe, members, days, called), priced, on)


def refuse_another_index() -> DataError:
    """The refusal of an index named in the workspace of another."""
    return DataError(
        f"its own list is the {NASDAQ_100_LIST}, and it holds no other index: judge the file in a"
        " workspace of the large list",
        code=NOT_HELD,
    )


def _part(
    workspace: Path,
    of: FileList,
    whole: Mapping[date, tuple[str, ...]],
    known: Mapping[date, int],
    dated: DatedMarket,
    before: Collection[date],
    written: Mapping[str, str],
) -> NamedList:
    """The part of the dated list a file names: by hand, with the names `written` that are not on
    it, by today's industries of the companies the workspace still holds, or its largest.

    Raises:
        DataError: `strategy_judge.list_not_held`: another index, or no such industry.
    """
    if of.form is Form.INDEX:
        raise refuse_another_index()
    if of.form is Form.NAMES:
        held = {name: listing for listing, name in {**dated.called, **written}.items()}
        later = {name for day, names in whole.items() if day not in before for name in names}
        earlier = dated.called.keys() | written
        there = {day: earlier if day in before else later | {*written} for day in whole}
        named = by_names(whole, held, of.names, there)
        return replace(named, companies=companies_of(named))
    market = MarketDataRepository(workspace)
    if of.form is Form.INDUSTRY:
        return by_industry(whole, industries_on(whole, known, market), of.value)
    # The days the workspace saw are measured by what it knew on each, as on its own list.
    seen = {day: names for day, names in whole.items() if day not in before}
    told = {day: names for day, names in whole.items() if day in before}
    members: dict[date, tuple[str, ...]] = {}
    if told:
        scheduled = closed_sessions(traded_from(min(told)), max(told), known_us=dated.known_us)
        members |= by_largest(told, scheduled, dated.market.bars, of.count)
    if seen:
        manifest = workspace_manifest(market)
        members |= members_of(
            of, seen, known, market, manifest, closed_sessions, now_us=dated.known_us
        ).members
    return NamedList(members, {})


def written_apart(workspace: Path, of: FileList | None, known_us: int) -> dict[str, str]:
    """The names a hand wrote that are on no list here and have prices of their own, by listing."""
    if of is None or not of.names:
        return {}
    market = MarketDataRepository(workspace)
    manifest = workspace_manifest(market)
    held = coverage.by_ticker(of.names, market, manifest)
    apart = without_builds(manifest, held.values())
    stands = known_listings(market, sorted(apart), known_us)
    return {listing: name for name, listing in held.items() if listing in stands}


def _unpriced(dated: DatedMarket, members: Mapping[date, Collection[str]], since: date) -> Lacks:
    """On how many of its days each member has no price, by its listing."""
    gone = Counter(name for _day, name, priced in _member_days(dated, members, since) if not priced)
    return Lacks(gone, {name: _called(dated, name)[0] for name in gone})


def _called(dated: DatedMarket, name: str) -> tuple[str, str]:
    """A listing's ticker and its company, by the filing that names it."""
    if named := dated.listed.names.get(name):
        return named.ticker, named.issuer
    symbol = dated.symbols.get(name, name)
    return symbol, symbol


def _member_days(
    dated: DatedMarket, members: Mapping[date, Collection[str]], since: date
) -> Iterator[tuple[date, str, bool]]:
    """Each day of each member, and whether it has a price. Before `since` one must also be proved
    by a filing."""
    sessions = np.asarray(list(members), dtype="datetime64[D]")
    listings = {name for names in members.values() for name in names}
    priced = {name: dated.priced(name, sessions) for name in listings}
    for at, (day, names) in enumerate(members.items()):
        for name in names:
            proved = day >= since or day not in dated.listed.unpriced.get(name, ())
            yield day, name, bool(priced[name][at]) and proved


def priced_days(
    dated: DatedMarket, members: Mapping[date, Collection[str]], since: date
) -> dict[str, Any]:
    """By year, the share of the list's member days with a price, and each company without one on
    some of them, with on how many. Before `since` a price must also be proved by a filing."""
    years: dict[int, list[int]] = {}
    without: dict[str, int] = {}
    for day, name, priced in _member_days(dated, members, since):
        year = years.setdefault(day.year, [0, 0])
        year[0] += priced
        year[1] += 1
        if not priced:
            without[name] = without.get(name, 0) + 1
    shares = {year: found / asked for year, (found, asked) in years.items()}
    require_priced(shares)
    asked = sum(count for _, count in years.values())
    return {
        "share": sum(count for count, _ in years.values()) / asked if asked else 1.0,
        "years": {str(year): share for year, share in shares.items()},
        "without": [
            {"ticker": ticker, "company": company, "sessions": count}
            for name, count in sorted(without.items(), key=lambda one: (-one[1], one[0]))
            for ticker, company in (_called(dated, name),)
        ],
    }


def priced_years(market: ListMarket) -> dict[int, float]:
    """By year, the share of a list's member days with a price that can be read."""
    years = np.array([day.year for day in market.formation_sessions])
    shares = {}
    for year in np.unique(years).tolist():
        asked = market.member[years == year]
        found = market.tradable[years == year] & asked
        shares[year] = float(found.sum() / asked.sum()) if asked.any() else 1.0
    return shares


def require_priced(shares: Mapping[int, float]) -> None:
    """Refuse the first year of which fewer than `LEAST_PRICED` of the member days have a price,
    whichever way the list is read.

    Raises:
        DataError: `strategy_judge.too_few_prices`, with the year and its share.
    """
    for judged, share in shares.items():
        if share < LEAST_PRICED:
            raise DataError(
                f"only {share:.0%} of the list's member days in {judged} have a price; a year is"
                f" judged from {LEAST_PRICED:.0%} on",
                code="strategy_judge.too_few_prices",
            )


__all__ = [
    "YEARS_NOT_IN",
    "DatedInputs",
    "dated_inputs",
    "is_dated",
    "priced_days",
    "priced_years",
    "refuse_another_index",
    "require_priced",
]
