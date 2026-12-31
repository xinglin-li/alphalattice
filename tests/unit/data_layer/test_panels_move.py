"""What an older store's Panels may leave behind, and what of them the log may have gone on from."""

from __future__ import annotations

from pathlib import Path

import pytest

from alphalattice.control.workspace_runtime.artifacts import PANEL_LIFECYCLES
from alphalattice.foundation.data_layer.panels import EVENTS
from alphalattice.foundation.data_layer.panels_move import FOLDER, PANELS, moved_family
from alphalattice.foundation.data_layer.store_move import Moving
from alphalattice.foundation.data_layer.told_move import Step

TEST_SOURCE = "src/alphalattice/foundation/data_layer/panels_move.py"
pytestmark = pytest.mark.proves("data_layer.an_older_panels_file_goes_and_nothing_else")


def unread() -> None:
    """No store is opened."""
    raise AssertionError("a store was opened")


def test_a_document_nothing_reads_is_named_before_a_store_is_read(tmp_path: Path) -> None:
    """The file of how the snapshots stand goes; another beside it is not dropped unseen."""
    folder = tmp_path / FOLDER
    folder.mkdir(parents=True)
    for name in (PANEL_LIFECYCLES, "notes.json"):
        (folder / name).write_text("{}", encoding="utf-8")
    moving = Moving("w", tmp_path / "moved", unread, unread, home=tmp_path)
    with pytest.raises(ValueError, match=r"holds notes\.json, which nothing here reads"):
        moved_family().carry(moving)


def test_a_file_of_the_snapshots_that_is_not_as_written_is_refused(tmp_path: Path) -> None:
    """Whether it refused a Panel is not known then."""
    folder = tmp_path / FOLDER
    folder.mkdir(parents=True)
    (folder / PANEL_LIFECYCLES).write_text('{"snapshots": []}', encoding="utf-8")
    moving = Moving("w", tmp_path / "moved", unread, unread, home=tmp_path)
    with pytest.raises(ValueError, match="whether it refused a Panel is not known"):
        PANELS.beside(moving, {})


def test_only_what_was_built_and_published_must_be_what_the_log_has() -> None:
    """Which Panel is in use, and how a snapshot stood, the log may have gone on from."""
    stood = {kind for kind in EVENTS if PANELS.stood(Step(kind, 0, {}, None), ())}
    assert EVENTS.keys() - stood == {"feature_panel.built", "feature_panel.published"}
