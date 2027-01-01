"""What a workspace's frozen copy may ask the log."""

from __future__ import annotations

import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.data_layer.list_updates import LATEST, require_dated

TEST_SOURCE = "src/alphalattice/foundation/data_layer/list_updates.py"
pytestmark = pytest.mark.proves("data_layer.a_frozen_input_is_never_told_of_now")


def test_a_frozen_copys_read_without_its_moment_is_refused() -> None:
    with pytest.raises(DataError) as refused:
        require_dated(5, ("list", 4))
    assert refused.value.failure.code == "data_layer.frozen_input_read_undated"


def test_a_dated_read_and_the_workspaces_own_are_let_through() -> None:
    require_dated(5, ("list", 5))
    require_dated(LATEST, ("list",))
