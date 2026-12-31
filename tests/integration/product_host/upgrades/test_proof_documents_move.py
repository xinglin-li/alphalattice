"""An old workspace's documents of its Panels and outcomes go from its folder onto the log."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from alphalattice.control.product_host.storage.backup import WorkspaceBackups
from alphalattice.control.product_host.upgrades import store_move
from alphalattice.control.product_host.upgrades.proof_documents_move import FOLDERS
from alphalattice.control.workspace_runtime.artifacts import PANEL_PLACE, ArtifactResolver
from alphalattice.foundation.causal_outcomes.execution.artifacts import PLACE
from alphalattice.foundation.causal_outcomes.execution.readers import (
    CausalExecutionOutcomeDevelopmentReader,
)
from alphalattice.foundation.data_layer import arrays, history, kept_files
from alphalattice.foundation.data_layer.document_move import MovedDocuments
from alphalattice.foundation.data_layer.named_files import FolderFiles, KeptFiles, NamedFiles
from alphalattice.foundation.data_layer.store_move import Moving
from alphalattice.foundation.market_data_ops.storage import world_backup
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
from alphalattice.kernel import storage
from alphalattice.kernel.identity import blake3_filename
from tests._support.identity_fixtures import fixture_digest
from tests.integration.product_host.upgrades.test_store_move import (
    Cut,
    asked,
    backed_up,
    cut_at,
    old,
    start,
)

__all__ = ["backed_up", "old"]
pytestmark = [
    pytest.mark.proves("product_host.an_old_workspaces_documents_move_whole"),
    pytest.mark.usefixtures("backed_up"),
]
TEST_SOURCE = "src/alphalattice/control/product_host/upgrades/proof_documents_move.py"
PANEL, OUTCOME, MARK = (fixture_digest(name) for name in ("panel", "outcome", "watermark"))


def _document(place: Path, category: str, identity: str, **said: str) -> tuple[str, bytes]:
    name = f"{place.as_posix()}/{category}/{blake3_filename(identity)}.json"
    return name, json.dumps(said).encode()


DOCUMENTS = dict(
    (
        _document(PANEL_PLACE, "manifests", PANEL, snapshot_hash=PANEL),
        _document(PANEL_PLACE, "semantic-index", fixture_digest("i"), panel_snapshot_hash=PANEL),
        _document(PANEL_PLACE, "preprocessing-markers", PANEL, marker_hash="first"),
        _document(PLACE, "receipts", fixture_digest("r"), source_watermark_hash=MARK),
        _document(PLACE, "method-seal-markers", fixture_digest("m"), snapshot_hash=OUTCOME),
        _document(PLACE, "method-bindings", fixture_digest("b"), snapshot_hash=OUTCOME),
    )
)
"""Some of each store: looked for by its own name, by what it is about, or by the Panel it is of."""
STAYS = {
    f"{PANEL_PLACE.as_posix()}/chunks/rows.parquet": b"rows",
    f"{PLACE.as_posix()}/local-qa-preparation/markers/current.json": b"{}",
    "research-inputs/one/source/artifacts/feature-panel/manifests/one.json": b"{}",
}
"""What is no document of these stores: a Panel's rows, and an input's file."""


def _laid(workspace: Path, files: dict[str, bytes]) -> None:
    for name, body in files.items():
        path = workspace / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)


def _restored_with(workspace: Path, documents: dict[str, bytes]) -> None:
    """The folder as an earlier copy of the workspace has it, which knows of no move."""
    shutil.rmtree(workspace / store_move.FOLDER)
    _laid(workspace, documents)


def _there(workspace: Path) -> dict[str, bytes]:
    """The documents the folder still holds."""
    found = (path for folder in FOLDERS for path in (workspace / folder).glob("*.json"))
    return {path.relative_to(workspace).as_posix(): path.read_bytes() for path in found}


def _stores(workspace: Path) -> tuple[NamedFiles, NamedFiles]:
    """The files the two stores read now."""
    artifacts = workspace / "artifacts"
    outcomes = CausalExecutionOutcomeDevelopmentReader(artifacts).artifacts
    return ArtifactResolver(artifacts).panel_files, outcomes.files


def _read(workspace: Path) -> dict[str, bytes | None]:
    """Each document by its name, as its store gives it."""
    panel, outcomes = _stores(workspace)
    found = {}
    for name in DOCUMENTS:
        store, place = (panel, PANEL_PLACE) if "feature-panel" in name else (outcomes, PLACE)
        found[name] = store.read(name.removeprefix(f"{place.as_posix()}/"))
    return found


def test_the_documents_move_whole_and_the_rest_stays(
    old: tuple[MarketDataRepository, str],
) -> None:
    """Each is read from the log by its name and by what it is about. Its file stays for the
    release before, as the folder's rows and a frozen input's own files do."""
    workspace = old[0].path.parent
    _laid(workspace, DOCUMENTS | STAYS)
    assert all(isinstance(one, FolderFiles) for one in _stores(workspace))
    move = asked(old[0])
    assert move.plan is not None and "proof-documents" in move.plan.families
    move.run()

    panel, outcomes = _stores(workspace)
    assert isinstance(panel, KeptFiles) and isinstance(outcomes, KeptFiles)
    assert _read(workspace) == DOCUMENTS == _there(workspace)
    assert panel.about("semantic-index", PANEL) == panel.names("semantic-index")
    for category, what in (("method-seal-markers", OUTCOME), ("receipts", MARK)):
        assert outcomes.about(category, what) == outcomes.names(category) != []
    assert {name: (workspace / name).read_bytes() for name in STAYS} == STAYS
    assert start(old[0]) is None


ALL = len(DOCUMENTS) + 2
"""Every document and the two places, each named once in the rehearsal and once in the switch."""
STOPS = {
    "before a body": (arrays, "keep_packed", 0),
    "between two bodies": (arrays, "keep_packed", 3),
    "before a name": (kept_files, "adopt", ALL),
    "between two names": (kept_files, "adopt", ALL + 3),
    "before the last place": (kept_files, "adopt", 2 * ALL - 1),
}
"""What a run does one by one, and how many it has done when the process ends."""


@pytest.mark.parametrize(("owner", "name", "done"), STOPS.values(), ids=STOPS)
def test_a_stop_between_two_of_them_leaves_the_folder_in_use(
    old: tuple[MarketDataRepository, str],
    monkeypatch: pytest.MonkeyPatch,
    owner: Any,
    name: str,
    done: int,
) -> None:
    """The log then names none, and the next start moves them all."""
    workspace, real, asked_for = old[0].path.parent, getattr(owner, name), []
    _laid(workspace, DOCUMENTS)
    move = asked(old[0])

    def step(*args: Any, **more: Any) -> Any:
        if len(asked_for) == done:
            raise Cut
        asked_for.append(name)
        return real(*args, **more)

    with monkeypatch.context() as patch:
        patch.setattr(owner, name, step)
        with pytest.raises(Cut):
            move.run()
    assert history.kept_files_held(old[1]) == {}
    assert _there(workspace) == _read(workspace) == DOCUMENTS
    history.close_history()

    again = start(old[0])
    assert again is not None and again.state == "RUNNING"
    again.run()
    assert _read(workspace) == DOCUMENTS == _there(workspace)


def test_an_older_folder_restored_beside_the_log_adds_what_the_log_has_not(
    old: tuple[MarketDataRepository, str],
) -> None:
    """The same bytes are one body; of a Panel's two markers the log's, which came first, stands."""
    workspace = old[0].path.parent
    later = dict([_document(PANEL_PLACE, "manifests", fixture_digest("p2"), snapshot_hash="p2")])
    _laid(workspace, DOCUMENTS)
    asked(old[0]).run()

    marker = _document(PANEL_PLACE, "preprocessing-markers", PANEL, marker_hash="second")
    _restored_with(workspace, DOCUMENTS | later | dict([marker]))
    asked(old[0]).run()
    assert _read(workspace) == DOCUMENTS
    (name,) = later
    assert history.read_kept_file(old[1], name) == later[name]


def test_a_folder_that_says_otherwise_than_the_log_ends_the_move_by_name(
    old: tuple[MarketDataRepository, str],
) -> None:
    """A document's name is its identity, so other bytes under it are a damaged one: nothing is
    changed on either side."""
    workspace = old[0].path.parent
    _laid(workspace, DOCUMENTS)
    asked(old[0]).run()
    other = dict([_document(PANEL_PLACE, "manifests", PANEL, snapshot_hash="another")])
    _restored_with(workspace, other)
    move = asked(old[0])
    with pytest.raises(store_move.UpgradeEnded, match="another document"):
        move.run()
    assert _read(workspace) == DOCUMENTS and _there(workspace) == DOCUMENTS | other


@pytest.mark.parametrize("what", ["a link", "a document cut short"])
def test_a_document_that_does_not_read_is_named_before_anything_is_written(
    old: tuple[MarketDataRepository, str], tmp_path: Path, what: str
) -> None:
    """The plan refuses it, so no backup is made and the folder stays in use."""
    workspace = old[0].path.parent
    _laid(workspace, DOCUMENTS)
    bad = workspace / FOLDERS[0] / "bad.json"
    if what == "a link":
        outside = tmp_path / "outside.json"
        outside.write_text("{}", encoding="utf-8")
        bad.symlink_to(outside)
    else:
        bad.write_text('{"snapshot_', encoding="utf-8")
    move = start(old[0])
    assert move is not None and move.plan is not None and move.plan.refusal is not None
    assert "bad.json" in move.plan.refusal
    assert history.kept_files_held(old[1]) == {}


@pytest.mark.parametrize("named", [False, True], ids=["as they are named", "once they are named"])
def test_a_stop_past_the_lakes_commit_goes_on_whole(
    old: tuple[MarketDataRepository, str], monkeypatch: pytest.MonkeyPatch, named: bool
) -> None:
    """The log names every document or none, once the lake has committed. Each reads the same either
    way, and the folder stands until the next start has them all named and ends the move."""
    workspace = old[0].path.parent
    _laid(workspace, DOCUMENTS)
    move, take, taken = asked(old[0]), MovedDocuments.take, []

    def cut(moved: MovedDocuments, moving: Moving) -> None:
        take(moved, moving)
        taken.append(moved)
        if len(taken) == 2:  # the first is the rehearsal's, which is taken back
            raise Cut

    with monkeypatch.context() as patch:
        if named:
            patch.setattr(store_move, "switch", cut_at(store_move, "switch:take", "after"))
        else:
            patch.setattr(MovedDocuments, "take", cut)
        with pytest.raises(Cut):
            move.run()
    port = history.store()
    assert port is not None and move.plan is not None
    assert port.committed_for(move.plan.subject) is not None
    assert all(isinstance(one, KeptFiles) is named for one in _stores(workspace))
    assert _read(workspace) == DOCUMENTS == _there(workspace)
    history.close_history()

    again = start(old[0])
    assert again is not None and again.state == "RUNNING"
    again.run()
    assert _read(workspace) == DOCUMENTS == _there(workspace) and start(old[0]) is None


def _measured() -> list[tuple[Any, ...]]:
    """What was measured of the Panels' factors, and when each was known; [] in a
    store not yet moved, which has no table of it."""
    port = history.store()
    assert port is not None
    with storage.cursor(port.lake) as cursor:
        named = "SELECT 1 FROM duckdb_tables() WHERE table_name = 'panel_availability'"
        if cursor.execute(named).fetchone() is None:
            return []
        return cursor.execute(
            "SELECT version_id, availability_hash, epoch_us(known_asof)"
            " FROM lake.world.panel_availability ORDER BY ALL"
        ).fetchall()


@pytest.mark.parametrize("made", ["before the move", "after it"])
def test_a_backup_holds_the_documents_once_they_have_moved(
    old: tuple[MarketDataRepository, str],
    monkeypatch: pytest.MonkeyPatch,
    backed_up: pytest.MonkeyPatch,
    tmp_path: Path,
    made: str,
) -> None:
    """On a computer that never saw the workspace. An earlier release's backup never held its
    folder, so nothing is owed for them there and what is published next stands on the log."""
    store, workspace_id = old
    _laid(store.path.parent, DOCUMENTS)
    root = tmp_path / "backups"
    backups = WorkspaceBackups(store.path.parent, workspace_id=workspace_id, root=root)
    if made == "after it":
        asked(store).run()
    else:
        start(store)
    measured = _measured()
    backed_up.undo()
    kept = backups.create(reason="REQUEST")
    assert not DOCUMENTS.keys() & {entry.path for entry in kept.entries}
    history.close_history()
    monkeypatch.setenv("ALPHALATTICE_DATA_ROOT", str(tmp_path / "another"))
    restored = tmp_path / "restored"
    backups.restore(restored)
    history.open_history(workspace_id, "restored", restored)
    world_backup.admit(restored, workspace_id)
    assert all(isinstance(one, KeptFiles) for one in _stores(restored))
    if made == "after it":
        assert _read(restored) == DOCUMENTS
        assert measured == _measured() != []  # and what was measured of a Panel, as it was known
        assert _stores(restored)[0].about("semantic-index", PANEL) != []
    else:
        assert set(_read(restored).values()) == {None}
        again = start(MarketDataRepository(restored))
        assert again is not None and again.plan is not None
        assert "proof-documents" not in again.plan.families
