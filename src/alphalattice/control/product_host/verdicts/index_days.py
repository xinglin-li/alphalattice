"""The index's own days in a workspace: which fund it is, its prices, and what it came to over
days that are given, an update's settled ones, a replay's or those a file was judged on. It reads
the workspace's prices alone, so whoever says a result can set the index beside it."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from contextlib import closing
from dataclasses import replace
from datetime import UTC, date, datetime, time, timedelta
from itertools import pairwise
from math import isfinite
from pathlib import Path
from typing import Any, Final

import pyarrow as pa
import pyarrow.compute as pc

from alphalattice.control.product_host.composition.data_question import INDEX, asked_names
from alphalattice.control.workspace_runtime.database import open_workspace_database
from alphalattice.foundation.data_layer.calls import record_price_read
from alphalattice.foundation.feature_engine.producers.reference_data import SPY_REFERENCE_ID
from alphalattice.foundation.feature_engine.runtime.strategy_day_export import open_until
from alphalattice.foundation.feature_engine.runtime.strategy_days import (
    closed_sessions,
    sessions_held,
)
from alphalattice.foundation.feature_engine.storage.repositories import FeatureStateRepository
from alphalattice.foundation.market_data_ops.publication.projection import (
    ProjectedColumns,
    project_research_columns,
)
from alphalattice.foundation.market_data_ops.storage.duckdb import (
    MarketDataRepository,
    RawMarket,
    market_store,
)
from alphalattice.foundation.market_data_ops.storage.world_companies import price_basis
from alphalattice.foundation.market_data_ops.storage.world_reads import cutoff
from alphalattice.kernel import storage

_LISTS: Final = "us-current-index-research"
"""The market profile a workspace's own lists are of."""


def prepared_index(workspace: Path) -> tuple[MarketDataRepository, str] | None:
    """The lists' prices and the index fund's listing in them; None before a list's preparation
    has brought it."""
    if (market := market_store(MarketDataRepository(workspace))) is None:
        return None
    reference = FeatureStateRepository(workspace, market_data=market).market_reference(
        SPY_REFERENCE_ID
    )
    return None if reference is None else (market, str(reference["listing_id"]))


def index_prices(workspace: Path) -> tuple[MarketDataRepository, str] | None:
    """The prices and the index fund's listing in them: the lists', and before any was prepared
    those that were asked for; None in a workspace without it."""
    return prepared_index(workspace) or asked_index(workspace)


def asked_index(workspace: Path) -> tuple[MarketDataRepository, str] | None:
    """The index fund among the names that were asked for; None before its first price."""
    asked = asked_names(workspace)
    fund, apart = asked.listing_id(INDEX), asked.store()
    return None if apart is None or not apart.raw_bar_sessions(fund) else (apart, fund)


def index_listing(workspace: Path) -> str | None:
    """The index fund's listing in the workspace's prices; None in a workspace without it."""
    index = index_prices(workspace)
    return None if index is None else index[1]


def index_sessions(workspace: Path) -> tuple[date, ...]:
    """The sessions the index fund holds a price for; none in a workspace without it."""
    index = index_prices(workspace)
    return () if index is None else index[0].raw_bar_sessions(index[1])


def last_priced(workspace: Path) -> date | None:
    """The last session a price is held of: the index fund's, or the lists' where it has none."""
    if sessions := index_sessions(workspace):
        return max(sessions)
    if (market := market_store(MarketDataRepository(workspace))) is None:
        return None
    listed = market.source_admission_manifest(market_profile_id=_LISTS)
    ids = () if listed is None else tuple(one.listing_id for one in listed.listings)
    return max((last for _, last in market.listing_raw_ranges(ids).values()), default=None)


def open_to(workspace: Path) -> date | None:
    """The last day a new figure may read a price of: a year before the last session held, by the
    lists or by the index, whichever ends first. The year after it stays closed until a strategy
    is put to work. None in a workspace without the index."""
    prepared = prepared_index(workspace)
    index = prepared or asked_index(workspace)
    held = [] if index is None else [*index[0].raw_bar_sessions(index[1])[-1:]]
    if held and prepared is not None:
        held.append(sessions_held(workspace)[1])
    return open_until(min(held)) if held else None


def raw_prices(
    market: MarketDataRepository, listings: Sequence[str], first: date, through: date
) -> dict[str, ProjectedColumns]:
    """Each listing's prices over the span as research reads them; none for one without bars, or
    in a workspace whose market profile is not there."""
    return project_held_prices(
        market, lambda: market.raw_market(listings, first=first, through=through)
    )


def whole_prices(
    market: MarketDataRepository,
    listing: str,
    parts: Sequence[tuple[str, date]],
    first: date,
    through: date,
) -> dict[str, ProjectedColumns]:
    """A listing's prices with its company's older `parts` before them (`OlderPrices`), each with
    the payments and splits of its own days, as `price` joins them."""

    def joined() -> RawMarket:
        held = market.raw_market(
            [listing, *(one for one, _ in parts)], first=first, through=through
        )
        bars, actions = [], []
        for one, before in ((listing, date.max), *parts):
            own = held.bars[one].filter(pc.less(held.bars[one].column("session_date"), before))
            if not own.num_rows:
                continue
            since = own.column("session_date")[0].as_py()
            named = pa.repeat(pa.scalar(listing, own.schema.field("listing_id").type), own.num_rows)
            place = own.schema.get_field_index("listing_id")
            bars.insert(0, own.set_column(place, own.schema.field(place), named))
            actions += [
                replace(action, listing_id=listing)
                for action in held.actions[one]
                if since <= action.effective_date < before
            ]
        if not bars:
            return RawMarket({}, {}, held.revision)
        actions.sort(key=lambda action: action.effective_date)
        whole = pa.concat_tables(bars).combine_chunks()
        return RawMarket({listing: whole}, {listing: tuple(actions)}, held.revision)

    return project_held_prices(market, joined)


def project_held_prices(
    market: MarketDataRepository, read: Callable[[], RawMarket]
) -> dict[str, ProjectedColumns]:
    """Project the requested window from listing bars already held or read on demand."""
    with closing(open_workspace_database(market.path, read_only=True)) as store:
        profile = storage.first(
            store.execute(
                "SELECT provider FROM market_profile WHERE market_profile_id = ?", (_LISTS,)
            )
        )
    if profile is None:
        return {}
    basis = price_basis(market.path, str(profile[0]))
    held, found = read(), {}
    for listing, bars in held.bars.items():
        if not bars.num_rows:
            continue
        dates = bars.column("session_date")
        begins, ends = dates[0].as_py(), dates[-1].as_py()
        actions = [one for one in held.actions[listing] if begins <= one.effective_date <= ends]
        prices = project_research_columns(bars, actions, daily_price_basis=basis)
        assert prices is not None  # it has bars
        found[listing] = prices
    return found


def index_returns(workspace: Path, days: Sequence[Mapping[str, Any]]) -> dict[str, float]:
    """The index's return over each day given, by its formation session, in one read.

    The index is the fund SPY with its dividends, from the workspace's own prices, read here and
    never stored: the sealed benchmark's figures (`build_portfolio_benchmark_surface`) without the
    lineage a sealed input names, so nothing else is loaded and nothing is hashed. Nothing after
    the last holding given is read. A day the index has no price to enter or to end at is not
    named, and takes no other with it.
    """
    index = index_prices(workspace) if days else None
    if index is None:
        return {}
    market, listing = index
    entered, ended = (
        [date.fromisoformat(day[name]) for day in days]
        for name in ("entry_session", "holding_end_session")
    )
    prices = raw_prices(market, (listing,), min(entered), max(ended)).get(listing)
    if prices is None or not len(prices.sessions):
        return {}
    record_price_read(
        (date.fromisoformat(str(prices.sessions[0])), date.fromisoformat(str(prices.sessions[-1])))
    )
    lanes = zip(prices.open_split_adjusted.tolist(), prices.dividends.tolist(), strict=True)
    held = {
        str(day): lane
        for day, lane in zip(prices.sessions, lanes, strict=True)
        if isfinite(lane[0]) and lane[0] > 0
    }
    return {
        day["formation_session"]: sum(held[day["holding_end_session"]])
        / held[day["entry_session"]][0]
        - 1.0
        for day in sorted(days, key=lambda one: str(one["formation_session"]))
        if day["entry_session"] in held and day["holding_end_session"] in held
    }


def replayed_days(
    replayed: Sequence[Mapping[str, Any]], through: date | None
) -> list[dict[str, Any]]:
    """A book's replay as settled days are listed: each session's holding opens at the next one and
    ends at the one after, by the exchange, so a price the index lacks never moves a holding.

    Args:
        replayed: The replay's rows in order: a session and its net return.
        through: The last session a holding may have ended on; None where no price is held.
    """
    if not replayed or through is None:
        return []
    ended = datetime.combine(through + timedelta(days=1), time(), UTC)
    sessions = closed_sessions(
        date.fromisoformat(replayed[0]["session"]), through, known_us=cutoff(ended)
    )
    known = [day.isoformat() for day in sessions]
    following = dict(zip(known, pairwise(known[1:]), strict=False))
    return [
        {
            "formation_session": row["session"],
            "entry_session": following[row["session"]][0],
            "holding_end_session": following[row["session"]][1],
            "net_simple_return": row["net_simple_return"],
        }
        for row in replayed
        if row["session"] in following
    ]


def judged_days(scorecard: Mapping[str, Any], through: date | None) -> list[dict[str, Any]]:
    """The days a file was judged on, as settled days are listed (`replayed_days`)."""
    daily = scorecard["daily"]
    days = zip(daily["sessions"], daily["strategy"], strict=True)
    return replayed_days([{"session": day, "net_simple_return": net} for day, net in days], through)


def index_beside_judged(workspace: Path, scorecard: Mapping[str, Any]) -> dict[str, float]:
    """The index's return over the days a file was judged on, by day, of those it has a price for
    at both ends; none where they are another exchange's days."""
    if "venue" in scorecard:
        return {}
    through = max(index_sessions(workspace), default=None)
    return index_returns(workspace, judged_days(scorecard, through))
