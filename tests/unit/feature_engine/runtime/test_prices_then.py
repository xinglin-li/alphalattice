"""Whether the prices somebody read at a moment have moved since, over the days they read."""

from __future__ import annotations

from datetime import date

import numpy as np
import pytest

from alphalattice.foundation.feature_engine.runtime.past_rows import Builds
from alphalattice.foundation.feature_engine.runtime.prices_then import moved

TEST_SOURCE = "src/alphalattice/foundation/feature_engine/runtime/prices_then.py"
pytestmark = pytest.mark.proves("feature_engine.prices_say_whether_they_moved_since_a_moment")
SPAN = date(2026, 1, 2), date(2026, 3, 31)
HELD, LATER = date(2026, 7, 30), date(2026, 7, 31)


def _made(*rows: tuple[int, date, date]) -> Builds:
    """Builds published at these moments, each over its sessions."""
    published = np.array([at for at, _, _ in rows], dtype=np.int64)
    first, last = (np.array([row[i] for row in rows], dtype="datetime64[D]") for i in (1, 2))
    return Builds(published, published, first, last)


@pytest.mark.parametrize(
    ("since", "told"),
    [
        pytest.param([], (False, None), id="nothing-published-since"),
        pytest.param([(30, LATER, LATER)], (False, LATER), id="a-later-session"),
        pytest.param([(30, SPAN[1], SPAN[1])], (True, None), id="its-last-day-again"),
        pytest.param([(30, date(2026, 4, 1), HELD)], (False, None), id="days-held-it-never-read"),
        pytest.param([(30, SPAN[0], LATER)], (True, LATER), id="all-of-it-and-a-later-session"),
    ],
)
def test_the_days_read_moved_only_when_one_of_them_was_written_again(
    since: list[tuple[int, date, date]], told: tuple[bool, date | None]
) -> None:
    """Days held at the moment but past the span are neither its own nor later ones."""
    assert moved(_made((10, SPAN[0], HELD), *since), 20, *SPAN) == told
