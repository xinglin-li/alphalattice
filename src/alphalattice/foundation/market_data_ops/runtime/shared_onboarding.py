"""Supply committed raw prices at the ordinary onboarding provider boundary."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Final

import numpy as np
import pyarrow as pa

from alphalattice.foundation.market_data_ops.sources.manifest import (
    build_current_index_acquisition_manifest,
)
from alphalattice.foundation.market_data_ops.sources.providers import (
    HistoricalHydrationProvider,
    HydrationEvidence,
    MarketDataProvider,
)
from alphalattice.foundation.market_data_ops.sources.universe import CurrentUniverseBootstrap
from alphalattice.foundation.market_data_ops.storage import world_reads
from alphalattice.foundation.market_data_ops.storage.duckdb import (
    _ONBOARDING_BARS,
    _RAW_BAR_COLUMNS,
    MarketDataRepository,
    _read_market_records,
)

from .universe_onboarding import _listing_calendar, history_floor, materialize_calendar_schedule

_FIELDS = _RAW_BAR_COLUMNS[2:]
_SHARED_SYMBOLS: Final = frozenset(
    {
        "AAPL",
        "AMAT",
        "AMD",
        "AMGN",
        "AMZN",
        "AVGO",
        "COST",
        "CRWD",
        "CSCO",
        "GOOG",
        "GOOGL",
        "INTC",
        "KLAC",
        "LIN",
        "LRCX",
        "META",
        "MRVL",
        "MSFT",
        "MU",
        "NFLX",
        "NVDA",
        "PANW",
        "PLTR",
        "QCOM",
        "SNDK",
        "SPCX",
        "STX",
        "TSLA",
        "TXN",
        "WMT",
    }
)
"""The stocks whose committed prices a first use takes before it downloads. It decides what a first
use fetches, so the trial's own list never widens it."""


def _raw_ranges(
    market: MarketDataRepository,
    listing_ids: Sequence[str],
    *,
    provider: str,
    start: date,
    end: date,
    observed_at: datetime,
) -> dict[str, pa.Table]:
    if not listing_ids or not world_reads.writes_to_world(market.path):
        return {}
    with world_reads.committed_market() as connection:
        if connection is None:
            return {}
        relations = world_reads.relations(world_reads.cutoff(observed_at), listings=listing_ids)
        bars = (
            connection.sql(
                f"SELECT {_ONBOARDING_BARS} FROM {relations['bars']}"
                " WHERE provider = ? AND session_date BETWEEN ? AND ?"
                " ORDER BY listing_id, session_date",
                params=[provider, start, end],
            )
            .to_arrow_table()
            .combine_chunks()
        )
        if not bars.num_rows:
            return {}
        return {
            listing_id: bars.slice(first, last - first)
            for listing_id, first, last in market._listing_runs(bars.column("listing_id").chunk(0))
        }


def with_shared_prices(
    provider: MarketDataProvider,
    market: MarketDataRepository,
    profile_path: Path,
    bootstrap: CurrentUniverseBootstrap,
    *,
    target: date,
    observed_at: datetime,
) -> MarketDataProvider:
    """Hold only the usable raw intervals of the shared stocks before ordinary union hydration."""
    if not isinstance(provider, HistoricalHydrationProvider):
        return provider
    shared_symbols = _SHARED_SYMBOLS.intersection(bootstrap.candidate_symbols)
    if not shared_symbols:
        return provider
    acquisition = build_current_index_acquisition_manifest(profile_path, bootstrap)
    listings = {
        row.listing_id: row.symbol for row in acquisition.listings if row.symbol in shared_symbols
    }
    start = history_floor(target, bootstrap.standard)
    raw = _raw_ranges(
        market,
        tuple(listings),
        provider=provider.name,
        start=start,
        end=target,
        observed_at=observed_at,
    )
    if not raw:
        return provider
    calendars = _listing_calendar(bootstrap)
    schedules: dict[str, np.ndarray] = {}
    shared = {}
    for listing_id, table in raw.items():
        calendar = calendars[listings[listing_id]]
        if calendar not in schedules:
            schedules[calendar] = (
                materialize_calendar_schedule(
                    (calendar,), start=start, end=target, as_of_timestamp=observed_at
                )
                .column("session_date")
                .to_numpy(zero_copy_only=False)
            )
        sessions = schedules[calendar]
        held = table.column("session_date").to_numpy(zero_copy_only=False)
        first, last = held[0], held[-1]
        if not np.array_equal(sessions[(sessions >= first) & (sessions <= last)], held):
            continue
        missing = []
        if sessions[0] < first:
            missing.append((start, first.item() - timedelta(days=1)))
        if sessions[-1] > last:
            missing.append((last.item() + timedelta(days=1), target))
        shared[listing_id] = table.select(_FIELDS), tuple(missing)
    return _SharedPriceProvider(provider, start, target, shared) if shared else provider


class _SharedPriceProvider:
    """Reuse only raw rows and leave the existing full provider audit in charge."""

    def __init__(
        self,
        provider: HistoricalHydrationProvider,
        start: date,
        end: date,
        shared: Mapping[str, tuple[pa.Table, tuple[tuple[date, date], ...]]],
    ) -> None:
        self.provider = provider
        self.name = provider.name
        self.start = start
        self.end = end
        self.shared = shared

    def __getattr__(self, name: str) -> Any:
        return getattr(self.provider, name)

    def fetch_hydration(
        self, *, listing_id: str, provider_symbol: str, start: date, end: date
    ) -> HydrationEvidence:
        retained = self.shared.get(listing_id) if (start, end) == (self.start, self.end) else None
        if retained is None:
            return self.provider.fetch_hydration(
                listing_id=listing_id, provider_symbol=provider_symbol, start=start, end=end
            )
        bars, missing = retained
        pieces = tuple(
            self.provider.fetch_hydration(
                listing_id=listing_id, provider_symbol=provider_symbol, start=lower, end=upper
            )
            for lower, upper in missing
        )
        with bars.to_reader() as reader:
            rows = tuple(
                _read_market_records(reader, lambda row: dict(zip(_FIELDS, row, strict=True)))
            )
        return HydrationEvidence(
            daily_rows=(*rows, *(row for part in pieces for row in part.daily_rows)),
            actions=(),
            adjusted_closes=(),
            repaired_sessions=tuple(day for part in pieces for day in part.repaired_sessions),
        )
