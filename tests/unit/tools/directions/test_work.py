"""What stands of the person's directions, apart from what they took back."""

from __future__ import annotations

import pytest

from alphalattice.protocols.plugin_contract.readers import KeptDirection
from alphalattice.tools.directions import work

TEST_SOURCE = "src/alphalattice/tools/directions/work.py"


@pytest.mark.proves("tools.a_direction_taken_back_is_listed_apart")
def test_a_direction_taken_back_is_listed_apart() -> None:
    """In the order they were handed, each with all that is known of it; with none, both say so."""
    day = "2026-12-25T15:00:00+00:00"
    newer = KeptDirection("b", "Look at small companies more.", day, None, None)
    gone = KeptDirection("c", "Only technology.", day, "a-goal", day)
    older = KeptDirection("a", "少碰波动大的", day, "a-goal", None)

    said = work.answer(kept_directions=lambda: (newer, gone, older))
    none = work.answer(kept_directions=tuple)

    assert [one["id"] for one in said["directions"]] == ["b", "a"]
    assert said["taken_back"] == [
        {
            "id": "c",
            "said": "Only technology.",
            "said_at": day,
            "goal_id": "a-goal",
            "taken_back_at": day,
        }
    ]
    assert none == {"status": "DIRECTIONS", "directions": [], "taken_back": []}
