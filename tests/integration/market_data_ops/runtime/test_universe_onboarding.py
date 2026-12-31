"""A changed list joins a company's kept history to prices read after its next dividend."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import numpy as np
import pytest

from alphalattice.capabilities.data.calendar import materialize_calendar_schedule
from alphalattice.control.data_platform.data_decision_rule import SHIPPED_PRECISION
from alphalattice.foundation.market_data_ops.publication.projection import dividend_adjusted_closes
from alphalattice.foundation.market_data_ops.runtime.universe_onboarding import (
    CurrentUniverseOnboarding,
)
from alphalattice.foundation.market_data_ops.sources.contracts import (
    CorporateActionEvent,
    ProviderAdjustedClosePoint,
)
from alphalattice.foundation.market_data_ops.sources.providers import HydrationEvidence
from tests.integration.market_data_ops.test_current_universe_onboarding import (
    AS_OF,
    OBSERVED_AT,
    PROFILE,
    _bootstrap,
)
from tests.workspace_maintenance.registries import market_on_log

TEST_SOURCE = "src/alphalattice/foundation/market_data_ops/runtime/universe_onboarding.py"
BEGAN, LATER = date(2024, 7, 31), date(2027, 1, 29)
OLD, INSIDE = date(2025, 11, 7), date(2026, 7, 10)
SOON, LAST = date(2026, 11, 6), date(2027, 1, 8)
KEPT = {OLD: 0.5, INSIDE: 0.4}
"""The dividends of a company at its first read; the second lies in the days read again."""


@dataclass
class Told:
    """What the source says of one company on a day after `AS_OF`."""

    paid: dict[date, float]
    split: dict[date, float] = field(default_factory=dict)
    adjusted_by: float = 1.0
    """What it multiplies its adjusted closes by, for no reason it gives."""
    closed: dict[date, float] = field(default_factory=dict)
    """The closes it says otherwise than it did at the first read."""
    whole: bool = False
    """Whether what it says moves the kept history, so that all of it is read again."""


LATER_TOLD = {
    "ONE": Told(KEPT | {SOON: 0.6}),
    "TWO": Told(KEPT | {SOON: 0.6, LAST: 0.7}),
    "CORRECTED": Told(KEPT | {INSIDE: 0.9, SOON: 0.6}, whole=True),
    "WITHDRAWN": Told({OLD: 0.5}, whole=True),
    "LATE": Told(KEPT | {AS_OF: 0.3}, whole=True),
    "SPLIT": Told(KEPT | {SOON: 0.6}, {LAST: 2.0}, whole=True),
    "SETTLED": Told(KEPT | {SOON: 0.6}, closed={AS_OF: 90.0}),
    "REPRICED": Told(KEPT | {SOON: 0.6}, closed={date(2026, 7, 28): 90.0}, whole=True),
    "WRONG": Told(KEPT, adjusted_by=0.99),
}


@dataclass
class Yahoo:
    """A source whose dividend takes its share off every earlier adjusted close, and whose split
    divides every earlier price."""

    says: dict[str, Told]
    days: tuple[date, ...]
    name: str = "yfinance"
    asked: list[tuple[str, date]] = field(default_factory=list)

    def history(
        self, symbol: str, listing: str = "", start: date = BEGAN
    ) -> tuple[HydrationEvidence, tuple[tuple[date, float], ...]]:
        told = self.says.get(symbol, Told(KEPT))
        after = [float(np.prod([n for on, n in told.split.items() if on > d])) for d in self.days]
        said = [told.closed.get(day, 100.0 + at % 17) for at, day in enumerate(self.days)]
        closes = np.array(said) / after
        paid = [("CASH_DIVIDEND", on, None, cash) for on, cash in told.paid.items()]
        if told.split:  # it divides the dividends before a split as it does the prices
            paid = [(kind, on, ratio, cash / 2.0) for kind, on, ratio, cash in paid]
        actions = tuple(
            CorporateActionEvent(listing, self.name, on, kind, ratio, cash)
            for kind, on, ratio, cash in sorted(
                [*paid, *(("SPLIT", on, ratio, None) for on, ratio in told.split.items())],
                key=lambda one: one[1],
            )
            if on <= self.days[-1]
        )
        adjusted = dividend_adjusted_closes(
            np.array(self.days, "datetime64[D]"), closes, actions,
            daily_price_basis="split_adjusted",
        )  # fmt: skip
        bars = tuple(zip(self.days, closes.tolist(), strict=True))
        rows = tuple(
            dict(zip(("open", "high", "low", "close"), (c, c + 1, c - 1, c), strict=True))
            | {"session_date": day.isoformat(), "volume": 1_000}
            | {"split_ratio": 0.0, "cash_dividend": 0.0, "capital_gain": 0.0}
            for day, c in bars
            if day >= start
        )
        points = tuple(
            ProviderAdjustedClosePoint(listing, self.name, day, close * told.adjusted_by)
            for day, close in zip(self.days, adjusted.tolist(), strict=True)
            if day >= start
        )
        since = tuple(action for action in actions if action.effective_date >= start)
        return HydrationEvidence(rows, since, points), bars

    def fetch_hydration(
        self, *, listing_id: str, provider_symbol: str, start: date, end: date
    ) -> HydrationEvidence:
        assert end == self.days[-1]
        self.asked.append((provider_symbol, start))
        return self.history(provider_symbol, listing_id, start)[0]

    def fetch_action_history(self, **asked) -> tuple[CorporateActionEvent, ...]:
        return self.fetch_hydration(**asked).actions

    def fetch_adjusted_close_history(
        self, *, listing_id: str, provider_symbol: str, start: date, end: date
    ) -> tuple[ProviderAdjustedClosePoint, ...]:
        return self.history(provider_symbol, listing_id, start)[0].adjusted_closes


@pytest.mark.proves("market_data_ops.a_kept_history_takes_the_scale_of_a_later_read")
def test_a_kept_history_is_brought_to_the_prices_read_after_its_next_dividend(
    tmp_path: Path,
) -> None:
    """The join of the two reads equals the source's own series of the later day, with no whole
    read for a dividend since. A difference nothing explains is still told, once, at the joint."""
    store = market_on_log(tmp_path / "workspace")

    def taken_in(symbols: tuple[str, ...], says: dict[str, Told], until: date, **kept):
        at = datetime(until.year, until.month, until.day, tzinfo=UTC) + timedelta(days=2)
        calendar = materialize_calendar_schedule(
            ("XNAS",), start=BEGAN, end=until, as_of_timestamp=at
        )
        source = Yahoo(says, tuple(calendar.column("session_date").to_pylist()))
        done = CurrentUniverseOnboarding(
            store=store,
            bootstrap=_bootstrap(symbols),
            profile_path=PROFILE,
            provider=source,
            as_of_session=until,
            history_start=BEGAN,
            **kept,
        ).run(observed_at=max(at, OBSERVED_AT))
        return source, done.research_manifest

    def raw(symbol: str, through: date) -> dict[date, float]:
        bars = store.raw_bar_tables({listings[symbol]: None}, through=through)[listings[symbol]]
        days, closes = (bars.column(name).to_pylist() for name in ("session_date", "close"))
        return dict(zip(days, closes, strict=True))

    _, first = taken_in((*LATER_TOLD, "GONE"), {}, AS_OF)
    listings = {symbol: first.listing_for_symbol(symbol).listing_id for symbol in LATER_TOLD}
    held = {symbol: raw(symbol, AS_OF) for symbol in LATER_TOLD}
    source, _ = taken_in(
        (*LATER_TOLD, "NEW"),
        LATER_TOLD,
        LATER,
        retained_listing_ids=tuple(sorted(listings.values())),
        adjusted_tolerance=SHIPPED_PRECISION,
    )
    receipts = store.latest_action_audit_receipts(tuple(listings.values()), provider=source.name)
    for symbol, told in LATER_TOLD.items():
        receipt, wrong = receipts[listings[symbol]], told.adjusted_by != 1.0
        assert receipt.history_end == LATER
        assert receipt.adjusted_close_mismatch_count == wrong, (symbol, receipt)
        starts = [start for asked, start in source.asked if asked == symbol]
        assert (len(starts), min(starts) == BEGAN) == ((2, True) if told.whole else (1, False))
        evidence, bars = source.history(symbol)
        assert raw(symbol, LATER) == pytest.approx(dict(bars)), symbol
        assert told.split or told.closed or raw(symbol, AS_OF) == held[symbol]
        kept = store.provider_adjusted_closes(listings[symbol], through=LATER)
        same = [one.adjusted_close for one in kept] == pytest.approx(
            [one.adjusted_close for one in evidence.adjusted_closes], rel=1e-9
        )
        assert same is not wrong, symbol
