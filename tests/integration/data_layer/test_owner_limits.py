"""The limits the owner of the money set, as the log keeps them."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest

from alphalattice.foundation.data_layer.history_runtime import opened_log
from alphalattice.foundation.data_layer.owner_limits import (
    OwnerLimits,
    change,
    open_again,
    opened_again,
    standing,
)

TEST_SOURCE = "src/alphalattice/foundation/data_layer/owner_limits.py"
NONE = OwnerLimits()


def _set(agreed: OwnerLimits, by: str = "person", **changes: Any) -> OwnerLimits:
    opened = opened_log()
    assert opened is not None
    who = ("person", "workbench") if by == "person" else ("agent", "codex")
    shown = "Set it?" if by == "person" else None
    return change(*opened, changes, agreed=agreed, by=who, shown=shown)


@pytest.mark.proves("data_layer.an_owners_limit_stands_as_its_last_change")
def test_what_stands_is_each_limits_last_change(recording_history: str) -> None:
    """With who made it, what stood before and the words the person said yes to; another workspace
    of the same log has none."""
    opened = opened_log()
    assert opened is not None
    assert standing(*opened) == (NONE, ()) and not NONE
    first = _set(NONE, largest_name=0.1, deepest_fall=0.2)
    second = _set(first, "agent", largest_name=0.08)
    last = _set(second, deepest_fall=None)

    limits, changes = standing(*opened)
    assert limits == last == OwnerLimits(largest_name=0.08)
    assert [(one.limit, one.value, one.was, one.by, one.who, one.shown) for one in changes] == [
        ("largest_name", 0.08, 0.1, "agent", "codex", None),
        ("deepest_fall", None, 0.2, "person", "workbench", "Set it?"),
    ]
    assert standing(opened[0], "another") == (NONE, ())


@pytest.mark.proves("data_layer.an_owners_limit_stands_as_its_last_change")
def test_a_strategy_is_opened_again_from_the_last_day_said(recording_history: str) -> None:
    """A second fall's yes stands after the first; the first said again changes nothing, and
    another strategy has none."""
    opened = opened_log()
    assert opened is not None
    for through in (date(2026, 9, 8), date(2026, 11, 2), date(2026, 9, 8)):
        open_again(
            *opened,
            "pair",
            through=through,
            fall=0.21,
            since=date(2026, 8, 3),
            who="workbench",
            shown="Let it buy again?",
        )
    assert opened_again(*opened, "pair") == date(2026, 11, 2)
    assert opened_again(*opened, "file") is None
