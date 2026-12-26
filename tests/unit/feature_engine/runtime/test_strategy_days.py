"""What an action makes of a day's return, and the moment a lived day is known at."""

from __future__ import annotations

from datetime import UTC, date, datetime

import numpy as np
import pytest

from alphalattice.foundation.feature_engine.runtime.strategy_days import lived_days, shares_and_cash
from alphalattice.foundation.market_data_ops.sources.contracts import CorporateActionEvent

TEST_SOURCE = "src/alphalattice/foundation/feature_engine/runtime/strategy_days.py"


def us(at: datetime) -> int:
    return int(at.timestamp()) * 1_000_000


@pytest.mark.proves("feature_engine.a_return_is_what_a_share_and_its_dividend_paid")
@pytest.mark.parametrize(
    ("actions", "split_prices", "shares", "cash"),
    [
        pytest.param([("CASH_DIVIDEND", 0.5)], False, 1.0, 0.5, id="dividend"),
        pytest.param([("CASH_DIVIDEND", 0.5)] * 2, False, 1.0, 1.0, id="two-dividends"),
        pytest.param([("SPLIT", 2.0)], False, 2.0, 0.0, id="split"),
        pytest.param([("SPLIT", 2.0)], True, 1.0, 0.0, id="split-the-prices-carry"),
        pytest.param([("SPLIT", 2.0), ("CASH_DIVIDEND", 1)], True, 1.0, np.nan, id="both"),
        pytest.param([("SPIN_OFF", 3.0)], False, 1.0, np.nan, id="a-spin-off"),
    ],
)
def test_an_action_changes_the_day_it_takes_effect(actions, split_prices, shares, cash) -> None:
    """A split that the prices already carry changes nothing; a day whose dividend or spin-off
    has no known worth a share has no return."""
    days = [date(2026, 3, 2), date(2026, 3, 3)]
    events = [
        CorporateActionEvent(
            listing_id="l",
            provider="yfinance",
            effective_date=days[1],
            action_kind=kind,
            new_shares_per_old_share=worth if kind == "SPLIT" else None,
            cash_amount=worth if kind != "SPLIT" else None,
        )
        for kind, worth in actions
    ]

    held, paid = shares_and_cash([events], days, split_prices=split_prices)

    np.testing.assert_array_equal([held[:, 0], paid[:, 0]], [[1.0, shares], [0.0, cash]])


@pytest.mark.proves("feature_engine.a_lived_day_is_known_when_its_first_book_was_made")
def test_a_lived_day_is_known_when_its_first_book_was_made() -> None:
    """Neither a later book of the day, a correction or another strategy's, nor a book its record
    calls late or was never told of moves the moment."""
    late = {"status": "BACKFILLED", "reason": "BOOK_RECORDED_AFTER_ENTRY_OPEN"}
    untold = {"status": "BACKFILLED", "reason": "PUBLISHED_BEFORE_THE_RECORD_BEGAN"}
    booked = [
        ("2026-08-03", "2026-08-03T21:00:00.000007+00:00", {"status": "NO_REVIEW"}),
        ("2026-08-03", "2026-08-03T20:00:00+00:00", {"status": "CORRECTION"}),
        ("2026-08-03", "2026-08-03T22:00:00+00:00", {"status": "OUTCOME_NOT_YET_SETTLED"}),
        ("2026-07-31", "2026-08-04T21:00:00+00:00", late),
        ("2026-07-30", "2026-07-30T21:00:00+00:00", untold),
    ]
    days = [{"formation_session": day, "booked_at": made} | said for day, made, said in booked]

    lived = lived_days({"records": [{"days": days[2:]}, {"days": days[:2]}]})

    assert lived == {date(2026, 8, 3): us(datetime(2026, 8, 3, 21, tzinfo=UTC)) + 7}
    assert lived_days(None) == {}
