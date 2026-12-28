"""A list's market side as the market store gives it."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace

import numpy as np
import pyarrow as pa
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
from alphalattice.investment.portfolio_strategy_lab.application import dated_trial, strategy_trial
from alphalattice.investment.portfolio_strategy_lab.application.list_book import (
    list_market,
    read_list_market,
)
from alphalattice.investment.portfolio_strategy_lab.application.strategy_book import LastBook
from alphalattice.investment.portfolio_strategy_lab.application.strategy_judge import go_on

TEST_SOURCE = "src/alphalattice/investment/portfolio_strategy_lab/application/list_book.py"

DAYS = tuple(date(2026, 8, 3) + timedelta(days=n) for n in (0, 1, 2, 3, 4, 7, 8, 9, 10, 11))
NAMES = ("listing-a", "listing-b")


@pytest.mark.proves("portfolio_strategy_lab.a_lists_market_side_is_read_from_the_store")
@pytest.mark.parametrize(
    "case",
    [
        pytest.param(None, id="store"),
        pytest.param((False, True), id="left-the-list-current-list"),
        pytest.param((True, True), id="left-the-list-dated-list"),
        pytest.param((False, False), id="still-a-member-current-list"),
        pytest.param((True, False), id="still-a-member-dated-list"),
    ],
)
def test_a_lists_market_side_is_made_from_the_stores_own_rows(tmp_path, monkeypatch, case):
    """Its bars, its dividend and the exchange's calendar make each day's return. Only a real store
    shows that these are the columns it hands out."""
    if case is not None:
        _an_opening_holding_is_priced_even_after_it_leaves_the_list(tmp_path, monkeypatch, *case)
        return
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


def _an_opening_holding_is_priced_even_after_it_leaves_the_list(
    tmp_path, monkeypatch, dated, departed
):
    """A departing holding keeps its price and opening weight without taking any list weight."""
    days = DAYS[:7]
    symbols = ("LEAVES", "STAYS", "WAITS")
    bars = {}
    for name in symbols:
        price = [100.0, 100.0, 100.0, *([200.0] * 4)] if name == "LEAVES" else [100.0] * 7
        bars[name] = pa.table(
            {
                "session_date": pa.array(days, pa.date32()),
                "open": price,
                "close": price,
                "volume": [1000, 0 if name == "WAITS" else 1000, *([1000] * 5)],
            }
        )
    members = {day: set(symbols[1:] if departed and day > days[0] else symbols) for day in days}
    raw = SimpleNamespace(bars=bars, actions={}, revision="blake3:" + "0" * 64)

    def listed(_workspace, asked, **_clock):
        return {day: members[day] for day in asked}

    def open_dated(_workspace, _catalog, _list, _first, _last, *, known_us, besides):
        assert known_us == 100 and besides == set(symbols)
        return SimpleNamespace(
            market=raw,
            priced=lambda _name, asked: np.ones(len(asked), dtype=bool),
            listed=SimpleNamespace(members={days[0]: symbols}, owed=0, unasked=0, unpriced={}),
            symbols={},
            called=dict(zip(symbols, symbols, strict=True)),
        )

    def read_market(listings, **_span):
        assert tuple(listings) == symbols
        return raw

    monkeypatch.setattr(strategy_trial, "is_dated", lambda _: dated)
    monkeypatch.setattr(strategy_trial, "listed", listed)
    monkeypatch.setattr(
        strategy_trial,
        "MarketDataRepository",
        lambda *_args, **_kwargs: SimpleNamespace(
            raw_market=read_market, market_reads=lambda **_scope: None
        ),
    )
    monkeypatch.setattr(dated_trial, "own_list_since", lambda _: days[1])
    monkeypatch.setattr(dated_trial, "listed", listed)
    monkeypatch.setattr(dated_trial, "DatedMarket", SimpleNamespace(read=open_dated))
    stored = SimpleNamespace(known_us=100)
    opening = LastBook(days[0], 1, ({"LEAVES": 0.2},), (0.8,), {"LEAVES": "LEAVES"})
    requests = []

    def ask(day, held):
        requests.append(held)
        return {"LEAVES": 0.2, "WAITS": 0.8} if day == 0 else {"STAYS": 1.0}

    market, asked, _ = strategy_trial._inputs(tmp_path, None, days, stored, {}, ("LEAVES",))
    run = SimpleNamespace(
        file=SimpleNamespace(parts=1, largest_name=1.0),
        ask=ask,
        ask_again=lambda: 0,
        fits=None,
        symbols=dict(zip(symbols, symbols, strict=True)),
    )
    gone = go_on(market, run, opening)
    position = market.ordered_listing_ids.index("LEAVES")

    assert gone.sessions[0] == days[1]
    assert requests[0] == pytest.approx(opening.names[0])
    assert gone.beside.gross_simple_returns[0] == pytest.approx(0.0 if departed else 1 / 3)
    assert gone.path.executed_weights[0, position] == pytest.approx(0.2 if departed else 1.0)
    assert market.tradable[1, position]
    assert market.member[1, position] == ("LEAVES" in asked.members[days[1]])
    if not departed:
        old = list_market(
            universe="us-current-index-research",
            points=market.points,
            members={day: names | {"LEAVES"} for day, names in members.items()},
            bars=bars,
            actions={},
            revision=raw.revision,
        )
        assert market.content_hash == old.content_hash and market.over == old.over
