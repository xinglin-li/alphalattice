"""The research-input door on a real data root and log: a binding's files are kept once under
blobs/, held by one pin per binding, read back as a folder, and collected only when no binding
holds them."""

from __future__ import annotations

import errno
import json
import os
import shutil
from datetime import date, timedelta
from functools import partial
from pathlib import Path
from typing import Any

import duckdb
import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.data_layer import arrays, governance, history, inputs, project
from alphalattice.foundation.data_layer.log import HostLog
from alphalattice.kernel.identity import blake3_filename, blake3_hex, integrity_blake3_path
from tests._support.history_fixtures import open_store_fixture
from tests._support.identity_fixtures import fixture_digest

TEST_SOURCE = "src/alphalattice/foundation/data_layer/inputs.py"


def _binding(folder: Path, files: dict[str, bytes]) -> Path:
    for relative, payload in files.items():
        path = folder / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(payload)
    return folder


def _laid_out(binding_hash: str, folder: Path) -> list[tuple[str, Path]]:
    """A binding's files at their paths under `research-inputs/`."""
    name = blake3_filename(binding_hash)
    return [(f"{name}/{relative}", path) for relative, path in inputs.folder_files(folder)]


def _tree(folder: Path) -> dict[str, bytes]:
    files = (path for path in folder.rglob("*") if path.is_file())
    return {path.relative_to(folder).as_posix(): path.read_bytes() for path in files}


def _junction(target: Path, link: Path) -> None:
    """A folder link to `target`: a junction on Windows, a symlink elsewhere."""
    if os.name == "nt":
        __import__("_winapi").CreateJunction(str(target), str(link))
    else:
        link.symlink_to(target, target_is_directory=True)


def _holders(log: Any, digest: str) -> list[tuple[str, str]]:
    rows = log.read(
        "SELECT r.root_kind, r.root_id FROM live_ref r JOIN artifact a"
        " ON a.artifact_id = r.artifact_id WHERE a.content_digest = ? ORDER BY 1, 2",
        (digest,),
    )
    return [(str(kind), str(root)) for kind, root in rows]


@pytest.mark.proves("data_layer.research_inputs_kept_once_and_held_per_workspace")
def test_a_binding_is_kept_once_held_by_its_workspace_and_read_back_as_its_folder(
    tmp_path: Path,
) -> None:
    """Two bindings sharing a file keep its bytes once, the workspace that binds them holding the
    shared body, each manifest and relation once, and no pin; each reads back as the folder it
    was bound from, byte for byte; a binding kept again records nothing twice."""
    log, root = history.held(), history.data_root()
    shared = b"duckdb file bytes"
    files = {"market-data.duckdb": shared, "artifacts/panel.parquet": b"a", "binding.json": b"{}"}
    first = _binding(tmp_path / "a", files)
    second = _binding(tmp_path / "b", {"market-data.duckdb": shared, "binding.json": b"[]"})
    bindings = ((fixture_digest("a"), first), (fixture_digest("b"), second))
    readonly = first / "artifacts/panel.parquet"
    mode = readonly.stat().st_mode
    readonly.chmod(0o444)
    try:
        for binding_hash, folder in bindings:
            inputs.keep_binding(
                root, log, binding_hash, _laid_out(binding_hash, folder), workspace="w"
            )
        assert readonly.stat().st_mode & 0o222 == 0
    finally:
        readonly.chmod(mode)
    events = log.read("SELECT count(*) FROM event")[0][0]
    inputs.keep_binding(
        root, log, fixture_digest("a"), _laid_out(fixture_digest("a"), first), workspace="w"
    )
    assert log.read("SELECT count(*) FROM event")[0][0] == events  # kept again: nothing new
    assert _holders(log, fixture_digest("a")) == [("workspace", "w")]
    for binding_hash, folder in bindings:
        view = inputs.view(root, log.read, binding_hash, "w")
        assert view == root / "views" / "w" / "research-inputs"
        assert _tree(view / blake3_filename(binding_hash)) == _tree(folder)
    duckdb = integrity_blake3_path(first / "market-data.duckdb")
    assert _holders(log, duckdb) == [("workspace", "w")]  # one body, held once
    bodies = [p for p in (root / "blobs").iterdir() if not p.name.startswith(".")]
    assert len(bodies) == 6  # four distinct files and two manifests
    with pytest.raises(DataError) as refused:
        inputs.view(root, log.read, fixture_digest("c"), "w")
    assert refused.value.failure.code == "data_layer.input_missing"


@pytest.mark.proves("data_layer.a_kept_input_is_read_while_its_commit_places_it")
@pytest.mark.parametrize("gone", [False, True], ids=["placed", "gone"])
@pytest.mark.parametrize(
    ("reader", "lookup", "at"),
    [
        ("hold", "_body", 1),  # the commit falls between the member list's lookup and its read
        ("hold", "_listed", 1),  # and between each member's lookup and the document's read
        ("carry", "_listed", 1),
        ("carry without links", "_listed", 1),
        ("view", "_listed", 1),
        ("view through a carried door", "_body", 3),  # the first member's, before its proof
        ("prove", "_body", 1),
    ],
)
def test_a_kept_input_is_read_while_its_commit_places_it(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
    reader: str,
    lookup: str,
    at: int,
    gone: bool,
) -> None:
    """A body just kept waits under a staged name for its commit, which another thread may run
    once a reader has looked that name up: the reader then uses the body in its place, and with
    neither there the binding is refused by name."""
    # Only this test commits: on a busy machine the log's own timer places a body before the lookup.
    monkeypatch.setattr(HostLog, "open", partial(HostLog.open, seconds=3600.0))
    log, root, binding = history.held(), history.data_root(), fixture_digest("a")
    name = blake3_filename(binding)
    files = {f"{name}/manifest.json": b"{}", f"{name}/market-data.duckdb": b"db"}
    folder = _binding(tmp_path / "a", files)
    laid_out = [(relative, folder / relative) for relative in files]
    door, blobs = None, root / "blobs"
    if "door" in reader:  # a workspace on another volume keeps the bodies in its own folder
        monkeypatch.setattr(inputs, "on_another_volume", lambda folder, root: True)
        history.open_history("w", "w", tmp_path / "w")
        request.addfinalizer(history.close_history)
        log, door = history.held(), tmp_path / "w" / inputs.DOOR
        blobs = door / "blobs"
    holder = None if reader == "hold" else "w"
    inputs.keep_binding(root, log, binding, laid_out, workspace=holder, durable=False)
    looked_up, waited = getattr(inputs, lookup), []

    def then_placed(*args: Any, **kwargs: Any) -> Any:
        found = looked_up(*args, **kwargs)
        waited.append(len(list(blobs.glob(f".*{inputs.STAGED}"))))
        if len(waited) == at:
            log.flush()
        if gone and len(waited) == at:
            for body in blobs.iterdir():
                body.unlink()
        return found

    def no_links(_source: Path, _target: Path) -> None:
        raise OSError(errno.ENOTSUP, "hard links are unavailable")

    def read() -> dict[str, bytes] | set[bytes] | bool:
        if reader == "hold":
            inputs.hold(root, log, binding, "w")
            return _holders(log, binding) == [("workspace", "w")]
        if reader.startswith("carry"):
            inputs.carry(log.read, root, "w", tmp_path / "copy")
            return {b"{}", b"db"} <= set(_tree(tmp_path / "copy" / inputs.CARRIED).values())
        if reader == "prove":
            return inputs.manifest_held(root, log.read, binding, b"{}")
        reads = "w" if door is None else "-"
        return _tree(inputs.view(root, log.read, binding, reads, door=door)) == files

    monkeypatch.setattr(inputs, lookup, then_placed)
    if reader == "carry without links":
        monkeypatch.setattr(inputs.os, "link", no_links)
    if gone:
        with pytest.raises(DataError, match=binding) as refused:
            read()
        assert refused.value.failure.code == "data_layer.input_missing"
    else:
        assert read()
    assert waited[at - 1] == 3  # two files and their list were staged at that lookup


@pytest.mark.proves("data_layer.research_input_held_by_each_workspace_binding_it")
@pytest.mark.parametrize("volume", ["the data root's", "another"])
def test_a_second_workspace_binding_a_kept_input_holds_it_too(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, volume: str
) -> None:
    """A binding is held by each workspace that binds it, kept on another volume at each one's
    door as one file record per body that outlives the first folder and refuses a gone body."""
    apart = volume == "another"
    monkeypatch.setattr(inputs, "on_another_volume", lambda folder, root: apart, raising=False)
    files = {"market-data.duckdb": b"db", "binding.json": b"{}"}
    binding, views = fixture_digest("a"), {}
    pooled = f"databases/{blake3_filename(fixture_digest('db'))}/market-data.duckdb"
    try:
        for name in ("w1", "w2"):
            workspace = tmp_path / name
            folder = _binding(workspace / "bound", files)  # the workspace's own files
            history.open_history(name, name, workspace)
            if not history.research_input_kept(binding, workspace):  # as a bind keeps it
                laid_out = [*_laid_out(binding, folder), (pooled, folder / "market-data.duckdb")]
                history.keep_research_input(binding, laid_out)
            history.hold_research_input(binding)  # the second holder, where its place keeps it
            # A bind names the workspace in Windows' extended spelling for its file I/O.
            spelled = Path("\\\\?\\" + str(workspace.resolve())) if os.name == "nt" else workspace
            views[name] = history.research_input_root(binding, spelled)
        log, root = history.held(), history.data_root()
        holders = log.read(
            "SELECT r.root_id FROM live_ref r JOIN artifact a ON a.artifact_id = r.artifact_id"
            " WHERE a.content_digest = ? AND r.root_kind = 'workspace' ORDER BY r.root_id",
            (binding,),
        )
        assert [row[0] for row in holders] == ["w1", "w2"]
        name = blake3_filename(binding)
        if not apart:
            assert views["w2"] == root / "views" / "w2" / "research-inputs"
            return
        door = tmp_path / "w2" / "research-inputs" / ".door"
        assert views["w2"] == door / "views" / "w2" / "research-inputs"
        assert not [p for p in (root / "blobs").iterdir() if not p.name.startswith(".")]
        own = tmp_path / "w1" / "bound" / "market-data.duckdb"
        assert (views["w2"] / name / "market-data.duckdb").samefile(own)
        from alphalattice.control.product_host.composition.saved_object_readback import (
            copy_workspace,
        )

        copy = tmp_path / "copy"
        copy_workspace(tmp_path / "w2", copy)  # the readback's and the model sandbox's copy
        assert not (copy / "research-inputs" / ".door").exists()  # the source log's door stays
        assert history.carry_research_inputs(tmp_path / "w2", copy) == 1  # the carry brings it
        carried = copy / inputs.CARRIED / blake3_hex(integrity_blake3_path(own))
        assert carried.samefile(own)  # one file record still
        unknown = tmp_path / "unknown"  # a copy the log does not know, door and all
        shutil.copytree(tmp_path / "w2", unknown)
        before = _tree(tmp_path / "w2")
        assert history.research_input_kept(binding, unknown)
        seen = history.research_input_root(binding, unknown)
        assert seen.is_relative_to(unknown) and _tree(seen / name) == files
        assert _tree(tmp_path / "w2") == before  # nothing written in another workspace
        planted = seen / name / "market-data.duckdb"
        planted.unlink()
        planted.write_bytes(b"planted")  # a copied view's file that is no kept body
        (seen / name / "extra.json").write_bytes(b"{}")
        assert _tree(history.research_input_root(binding, unknown) / name) == files
        forged = tmp_path / "forged"  # a copy whose door lists other files under the kept id
        shutil.copytree(unknown, forged)
        blobs = forged / "research-inputs" / ".door" / "blobs"
        listed = next(p for p in blobs.iterdir() if p.read_bytes().startswith(b"[["))
        listed.write_text(json.dumps(json.loads(listed.read_bytes())[:-1]))
        assert not history.research_input_kept(binding, forged)
        with pytest.raises(DataError) as forged_read:
            history.research_input_root(binding, forged)
        assert forged_read.value.failure.code == "data_layer.input_invalid"
        member = shutil.copytree(unknown, tmp_path / "member")  # other bytes under a kept digest
        blobs = (member / inputs.DOOR / "blobs").iterdir()
        blob = next(p for p in blobs if p.read_bytes() == b"db")
        blob.write_bytes(b"xx")
        assert not history.research_input_kept(binding, member)
        alias = shutil.copytree(unknown, tmp_path / "alias")  # a pooled file of other bytes
        (alias / seen.relative_to(unknown) / pooled).write_bytes(b"xx")
        outside = shutil.copytree(unknown, tmp_path / "outside")  # paths leading out of a copy
        within = seen.relative_to(unknown)
        (outside / within / name / "extra.json").write_bytes(b"{}")
        (outside / "staged").mkdir()
        (outside / "staged" / "kept.json").write_bytes(b"{}")
        kept_outside, linked = _tree(outside), []
        for part, target in (
            (inputs.DOOR, inputs.DOOR),  # the door itself, its bodies matching their seals
            (inputs.DOOR / "views", inputs.DOOR / "views"),
            (within / "databases", within / "databases"),  # the pooled paths
            (within / name / "nested", Path("staged")),  # a folder nested in the view's binding
        ):
            copy = shutil.copytree(unknown, tmp_path / f"linked-{len(linked)}")
            shutil.rmtree(copy / part, ignore_errors=True)
            _junction(outside / target, copy / part)
            linked.append(copy)
        assert not history.research_input_kept(binding, linked[0])
        for copy in (member, alias, *linked):
            with pytest.raises(DataError) as wrong:
                history.research_input_root(binding, copy)
            assert wrong.value.failure.code == "data_layer.input_invalid", copy.name
        # A copy its Host has opened: known on the log, its own door keeping nothing, it reads
        # the door its folder carries, verified as an unknown copy's; a linked door is refused.
        known = shutil.copytree(unknown, tmp_path / "known")
        history.workspace_on_log(known, "known", "known")
        shutil.rmtree(known / within / name)  # laid out again beside a link no stage is named as
        _junction(outside / "staged", known / within / f".{name}.{os.getpid()}{inputs.STAGED}")
        assert history.research_input_kept(binding, known)
        seen = history.research_input_root(binding, known)
        assert seen.is_relative_to(known) and _tree(seen / name) == files
        history.workspace_on_log(linked[0], "linked", "linked")
        assert not history.research_input_kept(binding, linked[0])
        with pytest.raises(DataError) as wrong:
            history.research_input_root(binding, linked[0])
        assert wrong.value.failure.code == "data_layer.input_invalid"
        assert _tree(outside) == kept_outside
        shutil.rmtree(tmp_path / "w1")  # the person deletes the first workspace's folder
        assert _tree(views["w2"] / name) == files
        assert inputs.kept(root, log.read, binding, "w2")
        next(p for p in (door / "blobs").iterdir() if p.read_bytes() == b"db").unlink()
        with pytest.raises(DataError) as refused:
            inputs.members(root, log.read, binding, "w2")
        assert refused.value.failure.code == "data_layer.input_missing"
    finally:
        history.close_history()


@pytest.mark.proves("data_layer.research_input_released_with_its_last_workspace")
def test_a_binding_goes_with_its_last_workspace_and_its_views_with_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """While a workspace binds it, the collector keeps every body of a binding; once the last
    workspace that binds it is deleted, its members and manifest are collected and the views
    that linked them are removed, so their bytes leave the disk; another binding's view stays."""
    monkeypatch.setattr(governance, "UNHELD", timedelta(0))
    with history.own_root(tmp_path / "root") as root:
        log = history.held()
        for workspace in ("w1", "w2"):
            log.record("workspace.created", ("workspace", workspace), {"name": workspace})
        gone, stays = fixture_digest("a"), fixture_digest("b")
        for binding_hash, workspace, payload in ((gone, "w1", b"one"), (stays, "w2", b"two")):
            folder = _binding(tmp_path / workspace, {"panel.parquet": payload})
            laid_out = _laid_out(binding_hash, folder)
            inputs.keep_binding(root, log, binding_hash, laid_out, workspace=workspace)
            inputs.view(root, log.read, binding_hash, "-")
        port = open_store_fixture(root, log)
        try:
            assert port.collect_unheld() == []  # held while a workspace binds it
            governance.record_workspace_status(log, "w1", "deleted", plan_hash="confirmed")
            assert len(port.collect_unheld()) == 2  # its member and its manifest
        finally:
            port.close()
        view = root / "views" / "-" / "research-inputs"
        assert sorted(p.name for p in view.iterdir()) == [blake3_filename(stays)]
        assert not inputs.kept(root, log.read, gone) and inputs.kept(root, log.read, stays)
        assert _tree(view / blake3_filename(stays)) == {"panel.parquet": b"two"}


_CUTOFF = 1_700_000_000_000_000


def _anchored_index(path: Path, snapshot: int, cutoff: int) -> Path:
    """A sealed index holding only its anchor: the snapshot and cutoff of its selection. One that
    already stands at `path`, shared with another binding, stays as it is."""
    if path.is_file():
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    with duckdb.connect(str(path)) as index:
        index.execute(
            "CREATE TABLE market_catalog_anchor (singleton BOOLEAN PRIMARY KEY,"
            " snapshot_id BIGINT NOT NULL, cutoff_us BIGINT NOT NULL)"
        )
        index.execute("INSERT INTO market_catalog_anchor VALUES (true, ?, ?)", [snapshot, cutoff])
    return path


def _sealed_binding(
    folder: Path, selection: str, *, snapshot: int, anchored: int, sealed_cutoff: int = _CUTOFF
) -> tuple[str, list[tuple[str, Path]]]:
    """A version 3 binding's files as a bind lays them out: its panel's manifest, its sealed index
    anchored at `anchored`, and its document naming `selection` at catalog `snapshot`, sealing an
    index anchored at `sealed_cutoff` (another member under the same snapshot when it is not the
    carried index's cutoff)."""
    from alphalattice.control.product_host.research_authoring.factor_inputs import (
        FactorInputBundle,
        file_digests,
    )
    from alphalattice.foundation.market_data_ops.storage import market_snapshots

    panel, outcome = fixture_digest("a"), fixture_digest("b")
    lineage = {"safe_summary": {"lineage": {"manifest_revision": "carried-universe"}}}
    manifest = f"artifacts/feature-panel/manifests/{blake3_filename(panel)}.json"
    _binding(folder, {f"source/{manifest}": json.dumps(lineage).encode()})
    carried = _anchored_index(folder / "source" / "market-data.duckdb", anchored, _CUTOFF)
    sealed = carried
    if sealed_cutoff != _CUTOFF:
        sealed = _anchored_index(
            folder.with_name(f"{folder.name}-sealed.duckdb"), anchored, sealed_cutoff
        )
    named = {manifest: folder / "source" / manifest, "market-data.duckdb": sealed}
    digests = file_digests(named.values())
    with duckdb.connect() as reader:
        reader.execute(f"ATTACH '{sealed.as_posix()}' AS sealed (READ_ONLY)")
        index_hash = market_snapshots.content_hash(reader, "sealed", scratch=folder.parent)
    bundle = FactorInputBundle.create(
        panel_snapshot_hash=panel,
        outcome_snapshot_hash=outcome,
        sessions=(date(2024, 1, 2), date(2024, 1, 31)),
        files=tuple(sorted((name, digests[path]) for name, path in named.items())),
        binding_version=3,
        outcomes=((str(project.uuid7()), fixture_digest("f")),),
        market_selection_id=selection,
        market_catalog_snapshot=snapshot,
        market_index_hash=index_hash,
    )
    (folder / "manifest.json").write_text(bundle.model_dump_json(indent=2), encoding="utf-8")
    return bundle.binding_hash, _laid_out(bundle.binding_hash, folder)


@pytest.mark.proves("data_layer.research_inputs_carried_into_a_copy")
def test_a_carried_binding_brings_the_market_selection_it_names(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A copy keeps a version 3 binding and its selection once its owner verified each member and
    the index's content; an unsealed, foreign or held index is refused by what is wrong with it."""
    from alphalattice.control.product_host.research_authoring import factor_inputs
    from alphalattice.control.product_host.research_authoring.factor_inputs import (
        carried_binding_check,
    )
    from alphalattice.control.workspace_runtime import verified_facts
    from alphalattice.control.workspace_runtime.database import keep_workspace_databases
    from alphalattice.control.workspace_runtime.writer_lease import WorkspaceWriterLease
    from alphalattice.foundation.market_data_ops.storage import market_snapshots
    from alphalattice.protocols.research_authoring.contracts import AuthoringError

    owned, unowned = tmp_path / "scratch", factor_inputs.task_scratch_directory  # None outside
    owned.mkdir()
    monkeypatch.setattr(factor_inputs, "task_scratch_directory", lambda: owned)
    log, root = history.held(), history.data_root()
    source = history.workspace_on_log(tmp_path / "source", "source")
    window = inputs.market_selection_window(
        cutoff_us=_CUTOFF,
        universe="carried-universe",
        first="2024-01-02",
        last="2024-01-31",
        snapshot=7,
        recipes={"feature_panel": fixture_digest("a"), "execution_outcome": fixture_digest("b")},
    )
    selection, forged, moved = (str(project.uuid7()) for _ in range(3))
    inputs._adopt_selection(log, source, {"selection_id": selection, **window})
    held, files = _sealed_binding(tmp_path / "a", selection, snapshot=7, anchored=7)
    inputs.keep_binding(root, log, held, files, workspace=source)
    copy = tmp_path / "copy"
    (index,) = (path for _relative, path in files if path.name == "market-data.duckdb")
    assert inputs.carry(log.read, root, source, copy) == 1
    bodies = {blake3_hex(integrity_blake3_path(path)) for _relative, path in files}
    carried = {p.name for p in (copy / inputs.CARRIED).iterdir() if not p.name.startswith(".")}
    assert carried == {
        f"{blake3_filename(held)}.json",
        *bodies,
    }  # nothing beside the binding's own files
    shared, pair = tmp_path / "b/source" / index.name, tmp_path / "pair"
    shared.parent.mkdir(parents=True)
    shutil.copyfile(index, shared)
    twin = _sealed_binding(tmp_path / "b", selection, snapshot=7, anchored=7)
    both = history.workspace_on_log(tmp_path / "both", "both")
    for one in ((held, files), twin):
        inputs.keep_binding(root, log, *one, workspace=both)
    assert inputs.carry(log.read, root, both, pair) == 2
    refused_copies = {}
    for name, named, anchored, sealed_cutoff in (
        ("forged", forged, 7, _CUTOFF + 1),  # another index under the same snapshot
        ("moved", moved, 8, _CUTOFF),  # its own index, of another snapshot
    ):
        workspace = history.workspace_on_log(tmp_path / f"{name}-source", name)
        bound, files = _sealed_binding(
            tmp_path / name, named, snapshot=7, anchored=anchored, sealed_cutoff=sealed_cutoff
        )
        inputs.keep_binding(root, log, bound, files, workspace=workspace)
        assert inputs.carry(log.read, root, workspace, tmp_path / f"{name}-copy") == 1
        refused_copies[name] = (bound, named)
    picked = (
        "SELECT s.cutoff_us, d.name, s.valid_from, s.valid_to, s.spec FROM selection s"
        " LEFT JOIN definition_lineage d ON d.definition_id = s.universe_id"
        " WHERE s.selection_id = ?"
    )
    with history.own_root(tmp_path / "other") as other:
        copied = history.held()
        for name, error, words in (
            ("forged", AuthoringError, "input_file_tampered"),
            ("moved", DataError, "seals the index of another selection"),
        ):
            bound, named = refused_copies[name]
            target = history.workspace_on_log(tmp_path / f"{name}-copy", f"{name}-copy")
            with pytest.raises(error, match=words):
                inputs.import_carried(
                    other,
                    copied,
                    tmp_path / f"{name}-copy",
                    workspace=target,
                    check=carried_binding_check,
                )
            assert not inputs.kept(other, copied.read, bound)
            assert not copied.read(picked, (named,))
        target = history.workspace_on_log(copy, "copy")
        with pytest.raises(DataError, match="names a market selection nothing verifies"):
            inputs.import_carried(other, copied, copy, workspace=target)
        assert not copied.read(picked, (selection,))
        with duckdb.connect() as reader:
            reader.execute(f"ATTACH '{index.as_posix()}' AS sealed (READ_ONLY)")
            content = market_snapshots.content_hash(reader, "sealed", scratch=owned)
        body = copy / inputs.CARRIED / blake3_hex(integrity_blake3_path(index))
        kept, record = body.read_bytes(), factor_inputs.record_file_fact
        listed = json.loads((copy / inputs.CARRIED / f"{blake3_filename(held)}.json").read_bytes())
        members = {
            relative.partition("/")[2]: copy / inputs.CARRIED / blake3_hex(digest)
            for relative, digest in listed
        }
        replacement = tmp_path / "replacement"

        def replaced_before_record(path: Path, *args: object, **kwargs: object) -> None:
            replacement.write_bytes(kept + b"replaced")
            os.utime(replacement, (1.0e9, 1.0e9))  # settled, so only its observation refuses it
            os.replace(replacement, path)
            record(path, *args, **kwargs)

        with monkeypatch.context() as during:  # a miss whose index is replaced after its read
            during.setattr(factor_inputs, "record_file_fact", replaced_before_record)
            carried_binding_check(held, members)
        assert verified_facts.file_fact(body, market_snapshots.CONTENT_FACT) is None
        body.write_bytes(kept)
        assert not any(owned.iterdir())  # each read's spill left the owned scratch
        with monkeypatch.context() as startup:  # a miss outside any owned scratch
            startup.setattr(factor_inputs, "task_scratch_directory", unowned)
            with pytest.raises(ValueError, match="content_hash_scratch_unowned"):
                carried_binding_check(held, members)
            started = tmp_path / "started"  # a Host's admission of the copy, before any Task
            writer = WorkspaceWriterLease.acquire(started)  # another start holds the workspace
            try:
                with pytest.raises(RuntimeError, match="writer_already_owned"):
                    factor_inputs.carried_binding_checker(started)(held, members)
            finally:
                writer.close()
            assert not (started / "staging").exists()  # refused before any spill
            factor_inputs.carried_binding_checker(started)(held, members)
            assert not any((started / "staging" / "task-scratch").iterdir())
        admit = partial(
            inputs.import_carried,
            other,
            copied,
            pair,
            workspace=target,
            check=carried_binding_check,
        )
        with (
            duckdb.connect(str(pair / inputs.CARRIED / body.name), read_only=True),
            pytest.raises(duckdb.ConnectionException, match="different configuration"),
        ):
            admit()
        end = keep_workspace_databases()
        try:
            assert admit() == 2
        finally:
            end()
        verified_facts.record_file_fact(body, market_snapshots.CONTENT_FACT, content, written=True)

        def hashed_again(*_args: object, **_kwargs: object) -> str:
            raise RuntimeError("the index was hashed again")

        monkeypatch.setattr(market_snapshots, "content_hash", hashed_again)
        with verified_facts.full_content_proof(), pytest.raises(RuntimeError, match="again"):
            inputs.import_carried(
                other, copied, copy, workspace=target, check=carried_binding_check
            )
        imported = inputs.import_carried(
            other, copied, copy, workspace=target, check=carried_binding_check
        )
        assert imported == 1
        assert copied.read(picked, (selection,)) == log.read(picked, (selection,))


@pytest.mark.proves("data_layer.research_inputs_carried_into_a_copy")
def test_a_copy_carries_its_workspace_bindings_onto_its_own_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A copy carries only its workspace's bindings, which its own root keeps and reads back byte
    for byte, refusing before any keep a body, path, digest or manifest name that is not sound."""
    log, root = history.held(), history.data_root()
    folder = _binding(tmp_path / "a", {"market-data.duckdb": b"db", "binding.json": b"{}"})
    held, alone = fixture_digest("a"), fixture_digest("b")
    inputs.keep_binding(root, log, held, _laid_out(held, folder), workspace="w")
    inputs.keep_binding(root, log, alone, _laid_out(alone, folder))
    copy, tampered = tmp_path / "copy", tmp_path / "tampered"
    carried = copy / inputs.CARRIED
    open_path = Path.open

    class ShortManifest:  # a write cut after four bytes, held open or used in a with block
        def __init__(self, stream) -> None:
            self.stream = stream

        def write(self, payload):
            self.stream.write(payload[:4])
            raise OSError("carried manifest write interrupted")

        def close(self) -> None:
            self.stream.close()

        def __enter__(self):
            return self

        def __exit__(self, *_exc) -> None:
            self.close()

    def interrupted_open(path, mode="r", *args, **kwargs):
        stream = open_path(path, mode, *args, **kwargs)
        if path.parent == carried and mode in {"wb", "xb"}:
            return ShortManifest(stream)
        return stream

    with monkeypatch.context() as interrupted:
        interrupted.setattr(Path, "open", interrupted_open)
        with pytest.raises(OSError, match="carried manifest write interrupted"):
            inputs.carry(log.read, root, "w", copy)
    assert not (carried / f"{blake3_filename(held)}.json").exists()
    assert inputs.carry(log.read, root, "w", copy) == 1

    def no_links(_source: Path, _target: Path) -> None:
        raise OSError(errno.ENOTSUP, "hard links are unavailable")

    copied = (
        tampered / inputs.CARRIED / blake3_hex(integrity_blake3_path(folder / "market-data.duckdb"))
    )
    copied.parent.mkdir(parents=True)
    copied.write_bytes(b"d")  # a direct copy left under its final digest by an older writer
    synced = []
    fsync = os.fsync

    def record_sync(descriptor):
        fsync(descriptor)
        synced.append(os.fstat(descriptor))

    with monkeypatch.context() as linkless:
        linkless.setattr(inputs.os, "link", no_links)
        linkless.setattr(os, "fsync", record_sync)
        assert inputs.carry(log.read, root, "w", tampered) == 1
    assert copied.read_bytes() == b"db"
    assert any(os.path.samestat(copied.stat(), found) for found in synced)
    manifest = copy / inputs.CARRIED / f"{blake3_filename(held)}.json"
    original = manifest.stat()
    manifest.chmod(0o444)
    try:
        assert inputs.carry(log.read, root, "w", copy) == 1
        assert manifest.stat().st_mtime_ns == original.st_mtime_ns
    finally:
        manifest.chmod(original.st_mode)

    conflicting = tampered / inputs.CARRIED / f"{blake3_filename(held)}.json"
    previous = conflicting.read_bytes()
    conflicting.write_bytes(b"[]")
    with pytest.raises(DataError, match="carried research input manifest differs") as refused:
        inputs.carry(log.read, root, "w", tampered)
    assert refused.value.failure.code == "data_layer.input_invalid"
    assert conflicting.read_bytes() == b"[]"
    conflicting.write_bytes(previous)
    body = next(p for p in (tampered / inputs.CARRIED).iterdir() if p.suffix != ".json")
    body.unlink()  # a new file, not the kept body a link may share
    body.write_bytes(b"other")
    escaping, unsealed, misnamed = (
        tmp_path / "escaping",
        tmp_path / "unsealed",
        tmp_path / "misnamed",
    )
    for forged in (escaping, unsealed, misnamed):
        assert inputs.carry(log.read, root, "w", forged) == 1
    manifest = escaping / inputs.CARRIED / f"{blake3_filename(held)}.json"
    listed = json.loads(manifest.read_bytes())
    manifest.write_text(json.dumps([[r"..\..\escape.duckdb", listed[0][1]], *listed[1:]]))
    manifest = unsealed / inputs.CARRIED / f"{blake3_filename(held)}.json"
    manifest.write_text(json.dumps([[listed[0][0], "../" + listed[0][1][7:]], *listed[1:]]))
    (misnamed / inputs.CARRIED / f"{blake3_filename(held)}.json").rename(
        misnamed / inputs.CARRIED / "..json"
    )
    with history.own_root(tmp_path / "other") as other:
        copied = history.held()
        for forged in (tampered, escaping, unsealed, misnamed):  # refused before anything is kept
            with pytest.raises(DataError) as refused:
                inputs.import_carried(other, copied, forged, workspace="w2")
            assert refused.value.failure.code == "data_layer.input_invalid"
        assert not [p for p in (other / "blobs").glob("*") if not p.name.startswith(".")]
        assert inputs.import_carried(other, copied, copy, workspace="w2") == 1
        assert not (copy / inputs.CARRIED).exists()
        view = inputs.view(other, copied.read, held, "w2")
        assert _tree(view / blake3_filename(held)) == _tree(folder)
        with pytest.raises(DataError):
            inputs.view(other, copied.read, alone, "w2")  # held by no workspace: not carried


def _bound(folder: Path, binding_hash: str) -> list[tuple[str, Path]]:
    """An input's files with the document that names each of its `source/` by its digest."""
    lines = [
        [path.relative_to(folder / "source").as_posix(), integrity_blake3_path(path)]
        for path in sorted((folder / "source").rglob("*.json"))
    ]
    (folder / "manifest.json").write_text(json.dumps({"files": lines}), encoding="utf-8")
    return _laid_out(binding_hash, folder)


@pytest.mark.proves("data_layer.a_document_of_an_input_is_the_logs_one_body")
def test_a_document_of_an_input_is_the_logs_one_body(tmp_path: Path) -> None:
    """Its folder has no file of it, the workspace that holds the input holds it, and a copy, which
    brings its documents before its inputs, reads it too; with its body gone the input is refused
    by name. One bound before documents stood on the log keeps its files."""
    log, root = history.held(), history.data_root()
    one, before = fixture_digest("a"), fixture_digest("b")
    proof = "artifacts/proofs/a.json"
    folder = _binding(tmp_path / "a", {f"source/{proof}": b"[1]", "source/rows.json": b"[2]"})
    files = _bound(folder, one)
    named = {f"{blake3_filename(one)}/source/{proof}"}
    digest = integrity_blake3_path(folder / "source" / proof)

    inputs.keep_binding(root, log, before, _laid_out(before, folder), workspace="w")
    inputs.keep_binding(
        root, log, before, _laid_out(before, folder), workspace="w", documents=named
    )
    inputs.keep_binding(root, log, one, files, workspace="w", documents=named)
    inputs.keep_binding(root, log, one, files, workspace="w", documents=named)
    view = inputs.view(root, log.read, one, "w") / blake3_filename(one)
    old = inputs.view(root, log.read, before, "w") / blake3_filename(before)
    assert _tree(view).keys() == {"manifest.json", "source/rows.json"}
    assert _tree(old).keys() == {"manifest.json", "source/rows.json", f"source/{proof}"}
    assert history.read_document(digest) == b"[1]"
    assert ("workspace", "w") in _holders(log, digest)

    copy = tmp_path / "copy"
    arrays.carry(log.read, root, "w", copy)
    assert inputs.carry(log.read, root, "w", copy) == 2
    log.record("workspace.created", ("workspace", "x"), {"name": "x"})
    arrays.import_carried(root, log, copy, workspace="x")
    assert inputs.import_carried(root, log, copy, workspace="x") == 2
    assert ("workspace", "x") in _holders(log, digest)
