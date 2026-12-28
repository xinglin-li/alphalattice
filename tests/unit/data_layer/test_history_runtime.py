"""What a memory of this process keeps its answer about a folder by."""

from __future__ import annotations

from pathlib import Path

import pytest

from alphalattice.foundation.data_layer import history_runtime

TEST_SOURCE = "src/alphalattice/foundation/data_layer/history_runtime.py"


@pytest.mark.proves("data_layer.a_place_is_a_folder_under_the_workspace_opened_there")
def test_a_place_is_a_folder_under_the_workspace_its_host_opened(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """One path stands for as many places as workspaces were opened there, and for one of its own
    where no Host is open."""
    folder, places = Path("workspace"), []
    for named in ("first", "second", None):
        if named is None:
            monkeypatch.delitem(history_runtime._open, "workspace")
        else:
            monkeypatch.setitem(history_runtime._open, "workspace", named)
        places.append(history_runtime.place(folder))

    assert places == [("first", folder), ("second", folder), (None, folder)]
