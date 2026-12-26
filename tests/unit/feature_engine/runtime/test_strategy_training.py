"""The return that followed each past day, worked out from every session's own."""

from __future__ import annotations

import numpy as np
import pytest

from alphalattice.foundation.feature_engine.runtime.strategy_training import returns_that_followed

TEST_SOURCE = "src/alphalattice/foundation/feature_engine/runtime/strategy_training.py"


@pytest.mark.proves("feature_engine.what_followed_a_day_is_whole_or_missing")
def test_what_followed_a_day_is_whole_or_missing_and_ends_with_its_span() -> None:
    """Three sessions ahead of each of days 1 to 3: every session from the second after a day
    enters its return once, one without a price leaves it missing, and sessions after the span,
    known or not, move no byte of it."""
    returns = np.array([[0.01 * day, 0.02] for day in range(8)])
    returns[4, 1] = np.nan

    followed = returns_that_followed(returns, 1, 4, 3)

    assert followed[:, 0] == pytest.approx(
        [1.03 * 1.04 * 1.05 - 1, 1.04 * 1.05 * 1.06 - 1, 1.05 * 1.06 * 1.07 - 1]
    )
    assert np.isnan(followed[:2, 1]).all() and followed[2, 1] == pytest.approx(1.02**3 - 1)
    longer = np.vstack([returns, np.full((5, 2), np.nan)])
    assert returns_that_followed(longer, 1, 4, 3).tobytes() == followed.tobytes()
