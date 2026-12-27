"""A workspace's prices as they were published by an earlier moment, beside those it has now."""

from __future__ import annotations

from datetime import date

import numpy as np
import pytest

from alphalattice.foundation.feature_engine.runtime.past_rows import Builds
from alphalattice.foundation.feature_engine.runtime.prices_then import then_and_now

TEST_SOURCE = "src/alphalattice/foundation/feature_engine/runtime/prices_then.py"
pytestmark = pytest.mark.proves("feature_engine.prices_say_whether_they_moved_since_a_moment")
EARLIER, LATER = date(2026, 7, 30), date(2026, 7, 31)


def _made(*rows: tuple[int, date]) -> Builds:
    """Builds published at these moments, each ending on its session."""
    published = np.array([at for at, _ in rows], dtype=np.int64)
    last = np.array([day for _, day in rows], dtype="datetime64[D]")
    return Builds(published, published, last, last)


@pytest.mark.parametrize(
    ("rows", "told"),
    [
        pytest.param([(10, EARLIER)], (EARLIER, EARLIER, False), id="nothing-published-since"),
        pytest.param([(10, EARLIER), (30, LATER)], (EARLIER, LATER, True), id="a-later-session"),
        pytest.param([(10, LATER), (30, EARLIER)], (LATER, LATER, True), id="an-earlier-corrected"),
        pytest.param([(30, LATER)], (None, LATER, True), id="none-published-by-then"),
        pytest.param([], (None, None, False), id="none-at-all"),
    ],
)
def test_prices_moved_when_any_were_published_after_the_moment(
    rows: list[tuple[int, date]], told: tuple[date | None, date | None, bool]
) -> None:
    """A correction of a session already held moves them as a new session does."""
    assert then_and_now(_made(*rows), 20) == told
