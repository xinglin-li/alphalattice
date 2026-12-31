"""Which step of an older store's change says only where it stood."""

from __future__ import annotations

import pytest

from alphalattice.control.data_platform.maintenance.list_changes_move import CHANGES
from alphalattice.foundation.data_layer.told_move import Step

TEST_SOURCE = "src/alphalattice/control/data_platform/maintenance/list_changes_move.py"
pytestmark = pytest.mark.proves("data_platform.what_an_older_store_says_last_is_told_from_an_end")


@pytest.mark.parametrize(
    ("kind", "stood"),
    [
        pytest.param("list_waiting.kept", True, id="a-list-that-waited"),
        pytest.param("foundation_rebuild.began", True, id="a-rebuild-that-ran"),
        pytest.param("foundation_rebuild.blocked", True, id="a-rebuild-that-was-stuck"),
        pytest.param("foundation_rebuild.fulfilled", False, id="a-rebuild-that-ended"),
        pytest.param("list_change.approved", False, id="a-persons-yes"),
        pytest.param("list_change.in_force", False, id="a-change-in-force"),
    ],
)
def test_the_log_may_have_gone_on_from_a_step_that_ended_nothing(kind: str, stood: bool) -> None:
    """A step the log has already says nothing more, whatever it is."""
    assert kind in CHANGES.forms
    step = Step(kind, 1, {}, None)
    assert CHANGES.stood(step, []) is stood
    assert CHANGES.stood(step, [step])
