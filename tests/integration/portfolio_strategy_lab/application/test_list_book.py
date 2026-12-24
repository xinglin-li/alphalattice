"""A list's market side as the market store gives it."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

import numpy as np
import pytest

from alphalattice.foundation.market_data_ops.sources.contracts import (
    CorporateActionEvent,
    RawDailyBar,
)
from alphalattice.foundation.market_data_ops.sources.manifest import (
    ManifestListing,
    MarketProfile,
    UniverseManifest,
)
from alphalattice.foundation.market_data_ops.sources.membership import resolve_membership_schedule
from alphalattice.foundation.market_data_ops.sources.sanitization import SanitizedBatch
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
from alphalattice.investment.portfolio_strategy_lab.application.list_book import read_list_market

TEST_SOURCE = "src/alphalattice/investment/portfolio_strategy_lab/application/list_book.py"

DAYS = tuple(date(2026, 8, 3) + timedelta(days=n) for n in (0, 1, 2, 3, 4, 7, 8, 9, 10, 11))
NAMES = ("listing-a", "listing-b")


@pytest.mark.proves("portfolio_strategy_lab.a_lists_market_side_is_read_from_the_store")
def test_a_lists_market_side_is_made_from_the_stores_own_rows(tmp_path):
    """Its bars, its dividend and the exchange's calendar make each day's return. Only a real store
    shows that these are the columns it hands out."""
    manifest = UniverseManifest(
        manifest_id="list-book",
        profile=MarketProfile(
            market_profile_id="list-book",
            display_name="List book",
            market="US",
            currency="USD",
            calendar_id="XNYS",
            provider="fixture",
            daily_price_basis="unadjusted",
            manifest_as_of=DAYS[-1],
            data_validity_class="CURRENT_UNIVERSE_RESEARCH_ONLY",
        ),
        listings=tuple(
            ManifestListing(listing_id=name, symbol=symbol, mic="XNYS", provider_symbol=symbol)
            for name, symbol in zip(NAMES, ("AAA", "BBB"), strict=True)
        ),
        revision_sha256="1" * 64,
        universe_membership_basis="CURRENT_ACTIVE_SURVIVORS",
        is_point_in_time_historical=False,
    )
    store = MarketDataRepository(tmp_path / "workspace")
    store.bootstrap(manifest)
    bars = tuple(
        RawDailyBar(name, "fixture", day, 100.0, 102.0, 99.0, 101.0, 1000)
        for name in NAMES
        for day in DAYS
        if (name, day) != (NAMES[1], DAYS[4])
    )
    paid = CorporateActionEvent(NAMES[0], "fixture", DAYS[3], "CASH_DIVIDEND", cash_amount=0.5)
    store.apply_validated_batch(
        manifest,
        SanitizedBatch("fixture", bars, (paid,)),
        ingestion_id="list-book",
        observed_at=datetime(2026, 8, 15, 12, tzinfo=UTC),
    )
    members = resolve_membership_schedule(
        sessions=DAYS, bootstrap=None, events=(), fallback_listing_ids=NAMES
    )
    opened: list[object] = []
    with pytest.MonkeyPatch.context() as watched:
        reads = store.market_reads
        watched.setattr(store, "market_reads", lambda *a, **k: opened.append(k) or reads(*a, **k))
        market = read_list_market(
            store, members.members, universe="two", first=DAYS[0], through=DAYS[-1]
        )
    assert len(opened) == 1, "its bars, its actions and their revision are one snapshot"
    assert market.formation_sessions == DAYS[:8]
    assert market.ordered_listing_ids == NAMES
    paying, missing = np.round(market.realized_simple_returns.T, 12).tolist()
    assert paying == [0.0, 0.005] + [0.0] * 6
    # no bar on the fifth day: to the fourth's close, then from it
    assert missing == [0.0, 0.0, 0.01, round(100 / 101 - 1, 12)] + [0.0] * 4
    assert market.tradable[:, 1].tolist() == [day != DAYS[4] for day in DAYS[:8]]
    # the same prices, once a correction has come and gone: the same lanes at another revision
    for close, hour in ((101.5, 13), (101.0, 14)):
        store.apply_validated_batch(
            manifest,
            SanitizedBatch("fixture", (replace(bars[0], close=close), *bars[1:]), (paid,)),
            ingestion_id=f"list-book-{hour}",
            observed_at=datetime(2026, 8, 15, hour, tzinfo=UTC),
        )
    again = read_list_market(
        store, members.members, universe="two", first=DAYS[0], through=DAYS[-1]
    )
    np.testing.assert_array_equal(again.close_moves, market.close_moves)
    assert again.content_hash != market.content_hash
