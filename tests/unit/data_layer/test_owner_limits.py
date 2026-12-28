"""Who may change a limit of the owner's, and what a limit may be."""

from __future__ import annotations

import json
from contextlib import nullcontext
from typing import Any

import pytest

from alphalattice.foundation.data_layer.owner_limits import Limit, OwnerLimits, change, percent

TEST_SOURCE = "src/alphalattice/foundation/data_layer/owner_limits.py"


class _Log:
    """A log in which these limits stand; nothing may be written to it."""

    def __init__(self, **stands: float) -> None:
        self.rows = [
            (limit, json.dumps({"value": value, "was": None}), "person", "workbench", 0)
            for limit, value in stands.items()
        ]

    def unit(self) -> Any:
        return nullcontext()

    def read(self, _sql: str, _of: tuple[str, ...]) -> list[Any]:
        return self.rows


@pytest.mark.proves("data_layer.a_limit_is_changed_only_by_who_may")
@pytest.mark.parametrize(
    "changes",
    [{"largest_sector": 0.3}, {"largest_name": 0.2}, {"largest_name": None}],
    ids=["a-first-one", "a-wider-one", "none-any-more"],
)
def test_an_agent_alone_only_makes_a_limit_narrower(changes: dict[Limit, float | None]) -> None:
    """A change with one of these beside a narrower one is refused whole."""
    stands = {"largest_name": 0.1, "traded_a_day": 0.3}
    log: Any = _Log(**stands)
    asked: dict[Limit, float | None] = {"traded_a_day": 0.1, **changes}
    with pytest.raises(ValueError, match=r"owner_limits\.person_only"):
        change(log, "w", asked, agreed=OwnerLimits(**stands), by=("agent", "codex"), shown=None)


@pytest.mark.proves("data_layer.a_limit_is_changed_only_by_who_may")
def test_a_change_to_limits_that_moved_since_writes_nothing() -> None:
    """The person's yes was to other values than those that stand."""
    log: Any = _Log(largest_name=0.1)
    with pytest.raises(ValueError, match=r"owner_limits\.changed_since"):
        change(
            log,
            "w",
            {"largest_name": 0.3},
            agreed=OwnerLimits(),
            by=("person", "workbench"),
            shown="Set it?",
        )


@pytest.mark.proves("data_layer.a_limit_is_changed_only_by_who_may")
@pytest.mark.parametrize(
    "value",
    [{"largest_name": 0.0}, {"traded_a_day": 10.0}, {"deepest_fall": 1.0}],
    ids=["nothing-of-the-book", "ten-times-the-book", "a-fall-that-leaves-nothing"],
)
def test_a_limit_is_a_share_of_the_book(value: dict[str, float]) -> None:
    """The whole book is one, except for a fall."""
    with pytest.raises(ValueError, match=r"owner_limits\.value"):
        OwnerLimits(**value)
    assert OwnerLimits(largest_name=1.0).largest_name == 1.0


@pytest.mark.proves("data_layer.a_limit_is_changed_only_by_who_may")
@pytest.mark.parametrize(
    ("share", "said"),
    [(0.1, "10%"), (0.29, "29%"), (0.255, "25.5%"), (0.21336, "21.34%")],
    ids=["whole", "whole-but-for-the-float", "one-place", "two-places-at-most"],
)
def test_a_share_is_said_with_no_place_it_does_not_have(share: float, said: str) -> None:
    assert percent(share) == said
