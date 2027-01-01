"""Which changes of a stock list a trading day is told of."""

from __future__ import annotations

from datetime import UTC, date, datetime

import pytest

from alphalattice.control.data_platform.maintenance.registry import changes_of_a_day

TEST_SOURCE = "src/alphalattice/control/data_platform/maintenance/registry.py"
DAY = date(2026, 7, 31)


def _change(
    name: str, session: str, *, joined: str = "NEW", left: str = "OLD"
) -> dict[str, object]:
    return {"transition_id": name, "session": session, "joined": [joined], "left": [left]}


@pytest.mark.proves("data_platform.a_day_is_told_of_the_changes_that_concern_it")
def test_a_day_is_told_of_its_weeks_changes_and_of_an_older_one_that_moved_what_it_sold() -> None:
    """The newest first, each once as it was first noted; none of a later day."""
    noted = [
        (_change("older", "2026-05-04", left="GONE"), datetime(2026, 5, 4, 21, tzinfo=UTC)),
        (_change("a-week-ago", "2026-07-24"), datetime(2026, 7, 24, 21, tzinfo=UTC)),
        (_change("this-week", "2026-07-25"), datetime(2026, 7, 25, 21, tzinfo=UTC)),
        (_change("today", "2026-07-31"), datetime(2026, 7, 31, 21, tzinfo=UTC)),
        (_change("today", "2026-07-31", joined="AGAIN"), datetime(2026, 7, 31, 22, tzinfo=UTC)),
        (_change("tomorrow", "2026-08-03"), datetime(2026, 8, 3, 21, tzinfo=UTC)),
    ]
    told = changes_of_a_day(noted, DAY, sold=())
    assert [one["transition_id"] for one in told] == ["today", "this-week"]
    assert told[0]["joined"] == ["NEW"]
    sold = changes_of_a_day(noted, DAY, sold=("GONE",))
    assert [one["transition_id"] for one in sold] == ["today", "this-week", "older"]
