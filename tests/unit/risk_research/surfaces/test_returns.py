"""The Daily's causal return window uses only observations that have formed."""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import numpy as np
import pytest

from alphalattice.foundation.market_data_ops.sources.contracts import RawDailyBar
from alphalattice.investment.risk_research.surfaces.returns import (
    causal_forecast_returns,
    listing_sources,
)
from tests._support.identity_fixtures import fixture_digest

TEST_SOURCE = "src/alphalattice/investment/risk_research/surfaces/returns.py"


@pytest.mark.proves("risk_research.forecast_reads_only_formed_returns")
def test_a_forward_risk_window_ends_at_formation_with_later_bars_present() -> None:
    """The forecast's final return ends at formation even if a later bar is available."""
    start, formation, future = (date(2026, 1, day) for day in (5, 6, 7))
    listing = SimpleNamespace(listing_id="listing-a", symbol="AAA")
    manifest = SimpleNamespace(
        profile=SimpleNamespace(daily_price_basis="split_adjusted"),
        revision_sha256=fixture_digest("a"),
    )
    bars = tuple(
        RawDailyBar(
            listing_id=listing.listing_id,
            provider="test",
            session_date=day,
            open=price,
            high=price,
            low=price,
            close=price,
            volume=100,
        )
        for day, price in ((start, 100.0), (formation, 105.0), (future, 1.0))
    )
    reads = []

    def raw_bars(starts, *, through):
        reads.append((starts, through))
        return {listing.listing_id: tuple(bar for bar in bars if bar.session_date <= through)}

    market = SimpleNamespace(
        listing_scope=lambda _universe, *, listing_ids: (listing,),
        raw_bar_tables=raw_bars,
        actions_by_listing=lambda listing_ids: dict.fromkeys(listing_ids, ()),
    )
    returns, _ = causal_forecast_returns(
        market, manifest, ordered_listing_ids=(listing.listing_id,), raw_sessions=(start, formation)
    )
    assert reads == [({listing.listing_id: start}, formation)]
    # log(105) - log(100) and log(1.05) may differ in the last place by platform libm
    np.testing.assert_allclose(returns, [[np.log(1.05)]], rtol=1e-15, atol=0)


@pytest.mark.proves("risk_research.forecast_reads_only_formed_returns")
def test_an_earlier_books_later_returns_are_read_as_known_when_it_was_chosen() -> None:
    """Both the bars and the actions are read at the moment asked for, and as they stand where
    none is."""
    first, last = date(2026, 1, 5), date(2026, 1, 6)
    moments = []

    def read(listings, **more):
        moments.append(more.get("cutoff_us"))
        return dict.fromkeys(listings, ())

    store = SimpleNamespace(raw_bar_tables=read, actions_by_listing=read)
    listing = SimpleNamespace(listing_id="listing-a")
    listing_sources(store, (listing,), (first, last), known_us=7)
    listing_sources(store, (listing,), (first, last))
    assert moments == [7, 7, None, None]
