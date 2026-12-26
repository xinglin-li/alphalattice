"""How much of what was missed a daily update fetches by itself."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from alphalattice.foundation.market_data_ops.runtime.refresh import (
    RefreshGapDisposition,
    normal_refresh_plan,
)

TEST_SOURCE = "src/alphalattice/foundation/market_data_ops/runtime/refresh.py"


@pytest.mark.proves("market_data_ops.a_long_absence_asks_before_it_is_fetched")
def test_three_month_absence_is_incremental_but_historical_gap_needs_approval() -> None:
    three_months = normal_refresh_plan(date(2026, 5, 1), date(2026, 8, 3))
    assert three_months.disposition is RefreshGapDisposition.NORMAL_INCREMENT
    assert three_months.missing_calendar_days == 94
    assert three_months.fetch_start == date(2026, 3, 17)
    assert len(three_months.windows) == 1

    extended = normal_refresh_plan(date(2025, 12, 31), date(2026, 8, 3))
    assert extended.disposition is RefreshGapDisposition.EXTENDED_CATCH_UP
    assert len(extended.windows) == 2
    assert extended.windows[0].end + timedelta(days=1) == extended.windows[1].start

    historical = normal_refresh_plan(date(2025, 1, 1), date(2026, 8, 3))
    assert historical.disposition is RefreshGapDisposition.EXPLICIT_APPROVAL_REQUIRED
    assert historical.windows == ()
