"""The scale a dividend gives a kept series, by the store's own rule."""

from __future__ import annotations

from datetime import date

import numpy as np
import pytest

from alphalattice.foundation.market_data_ops.storage.action_audit import (
    AdjustedHistory,
    tail_rescale,
)

TEST_SOURCE = "src/alphalattice/foundation/market_data_ops/storage/action_audit.py"
FIRST, SECOND, INSIDE = date(2026, 8, 7), date(2026, 11, 6), date(2026, 7, 29)


@pytest.mark.proves("market_data_ops.a_kept_series_is_scaled_by_the_dividends_since")
@pytest.mark.parametrize(
    ("scale", "implied", "factor"),
    [
        (0.99, {FIRST: 0.99}, 0.99),
        (0.99 * 0.98, {FIRST: 0.99, SECOND: 0.98}, 0.99 * 0.98),
        (0.98, {FIRST: 0.99, SECOND: 0.98}, 0.98),
        (0.99, {INSIDE: 0.99}, None),
        (0.97, {FIRST: 0.99, SECOND: 0.98}, None),
        (1.0, {FIRST: 0.99}, None),
    ],
    ids=["one", "two-together", "one-already-in", "stored-before", "unexplained", "no-change"],
)
def test_a_kept_series_takes_the_scale_that_the_dividends_since_explain(
    scale: float, implied: dict[date, float], factor: float | None
) -> None:
    """The dividends after the last stored day explain a scale together, or one of them does where
    the rest were stored already; any other difference is none of theirs."""
    days = np.arange("2026-07-27", "2026-08-01", dtype="datetime64[D]")
    kept = AdjustedHistory(days, np.array([100.0, 101.0, 99.0, 102.0, 103.0]))
    read = AdjustedHistory(days[2:], kept.closes[2:] * scale)
    assert tail_rescale(kept, read, 1e-6, implied) == (factor and pytest.approx(factor))
