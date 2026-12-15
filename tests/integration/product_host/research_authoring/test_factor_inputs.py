"""The research-inputs upgrade keeps each binding once on a real data root and log.
It removes copies only after a machine backup replays their bytes exactly."""

from __future__ import annotations

import os
import shutil
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.control.product_host.research_authoring.factor_inputs import (
    AuthoringError,
    FactorInputBundle,
    factor_input_paths,
    legacy_bindings,
    read_factor_bundle,
    research_input_copies_family,
    research_input_upgrade_family,
)
from alphalattice.foundation.data_layer import history, inputs
from alphalattice.foundation.data_layer.backup import backup_data_root, restore_data_root
from alphalattice.kernel.identity import blake3_digest, blake3_filename, integrity_blake3_path
from tests._support.identity_fixtures import fixture_digest

TEST_SOURCE = "src/alphalattice/control/product_host/research_authoring/factor_inputs.py"


def _copy(workspace: Path, panel: bytes, database: bytes) -> str:
    """A current binding copy, its pooled database link, and a publication record."""
    inputs = workspace / "research-inputs"
    files = {"artifacts/panel.parquet": panel, "market-data.duckdb": database}
    database_hash = blake3_digest(database)
    bundle = FactorInputBundle.create(
        panel_snapshot_hash=fixture_digest("input panel"),
        outcome_snapshot_hash=fixture_digest("input outcomes"),
        sessions=(date(2026, 1, 2),),
        files=tuple(sorted((name, blake3_digest(body)) for name, body in files.items())),
        database_snapshot_hash=database_hash,
    )
    pooled = inputs / "databases" / blake3_filename(database_hash) / "market-data.duckdb"
    if not pooled.is_file():  # bindings of one database share its pool
        pooled.parent.mkdir(parents=True)
        pooled.write_bytes(database)
    binding_folder = inputs / blake3_filename(bundle.binding_hash)
    source = binding_folder / "source"
    (source / "artifacts").mkdir(parents=True)
    (source / "artifacts/panel.parquet").write_bytes(panel)
    os.link(pooled, source / "market-data.duckdb")
    (binding_folder / "manifest.json").write_text(bundle.model_dump_json())
    (inputs / "publications").mkdir(exist_ok=True)
    (inputs / "publications" / "receipt.json").write_text("{}")
    return bundle.binding_hash


def _assert_factor_manifest_digest(monkeypatch):
    """Two reconstructions of one manifest carry its hash, while changed bytes still refuse."""
    from alphalattice.capabilities.domain_contracts.bounded_memo import stage_digests
    from alphalattice.control.product_host.research_authoring import factor_inputs

    original = factor_inputs.stage_canonical_digest
    seen = []

    def counted(payload):
        seen.append(payload["panel_snapshot_hash"])
        return original(payload)

    monkeypatch.setattr(factor_inputs, "stage_canonical_digest", counted)
    with stage_digests():
        bundle = FactorInputBundle.create(
            panel_snapshot_hash=fixture_digest("input panel"),
            outcome_snapshot_hash=fixture_digest("input outcomes"),
            sessions=(date(2026, 1, 2),),
            files=(("artifacts/panel.parquet", fixture_digest("input panel bytes")),),
        )
        reread = FactorInputBundle.model_validate_json(bundle.model_dump_json())
        assert FactorInputBundle.model_validate_json(bundle.model_dump_json()) == reread == bundle
        different = bundle.model_dump() | {
            "panel_snapshot_hash": fixture_digest("changed input panel")
        }
        with pytest.raises(ValueError, match=r"research_experiment\.input_manifest_invalid"):
            FactorInputBundle.model_validate(different)
    assert seen == [fixture_digest("input panel"), fixture_digest("changed input panel")]


@pytest.mark.proves("product_host.research_input_copies_removed_after_backup_replay")
@pytest.mark.parametrize("volume", ["the data root's", "another"])
def test_copies_are_kept_read_back_and_removed_only_after_the_backup_replays_them(
    tmp_path: Path, monkeypatch, volume: str
) -> None:
    """Current copies upgrade ALL EQUAL and are removed only once their backup restored reads each
    binding equal, byte for byte, kept on another volume at the workspace's door, which the backup
    holds and a restore leaves there."""
    with monkeypatch.context() as probe:
        _assert_factor_manifest_digest(probe)
    apart = volume == "another"
    monkeypatch.setattr(inputs, "on_another_volume", lambda folder, root: apart, raising=False)
    original = tmp_path / "held"
    _copy(original, b"panel one", b"db")
    _copy(original, b"panel two", b"db")
    _kept_read_back_and_removed(tmp_path, original, apart=apart)


def _kept_read_back_and_removed(tmp_path: Path, original: Path, *, apart: bool) -> None:
    """Upgrade a copy of `original`'s research inputs, remove the copies
    after a replayed backup, and read every binding back equal."""
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    shutil.copytree(original / "research-inputs", workspace / "research-inputs")
    expected = dict(legacy_bindings(original))
    assert expected
    runner = SimpleNamespace(root=history.data_root(), log=history.held(), workspaces=(workspace,))
    held = history.workspace_on_log(workspace, "w") if apart else "w"
    family = research_input_upgrade_family(lambda _workspace: held)
    copies = research_input_copies_family(tmp_path / "machine-backups")
    assert family.holds(workspace) and copies.holds(workspace)
    family.step(runner)
    family.step(runner)  # a resumed step keeps what it kept and changes nothing
    assert family.verify(runner) is True  # ALL EQUAL
    assert not family.holds(workspace)
    reads: dict[str, FactorInputBundle] = {}
    for _round in range(2):  # each round reads every binding equal to its first read
        for binding_hash in expected:
            source, _artifacts = factor_input_paths(workspace, binding_hash)
            assert "views" in source.parts  # the data root's, never a copy
            bundle = read_factor_bundle(workspace, binding_hash)
            assert reads.setdefault(binding_hash, bundle) == bundle
    copies.step(runner)
    assert copies.verify(runner) is True
    assert not copies.holds(workspace)
    left = sorted(p.name for p in (workspace / "research-inputs").iterdir())
    assert left == [".door", "publications"] if apart else ["publications"]
    for binding_hash in expected:
        assert read_factor_bundle(workspace, binding_hash) == reads[binding_hash]
    (generation,) = (tmp_path / "machine-backups" / "generations").iterdir()
    restored = restore_data_root(generation, tmp_path / "restored")
    if apart:  # the door's bodies stay at the door
        assert not [p for p in (restored / "blobs").iterdir() if not p.name.startswith(".")]
    with history.own_root(restored):
        log = history.held()
        for binding_hash, files in expected.items():
            kept = dict(
                inputs.members(restored, log.read, binding_hash, *([held] if apart else []))
            )
            assert sorted(kept) == sorted(relative for relative, _path in files)
            for relative, path in files:
                assert integrity_blake3_path(kept[relative]) == integrity_blake3_path(path)


@pytest.mark.proves("product_host.research_input_copy_replay_unequal_keeps_every_copy")
@pytest.mark.parametrize("change", ["a copy changed", "a body only an older generation holds"])
def test_a_copy_that_differs_from_its_kept_bytes_keeps_every_copy(
    tmp_path: Path, monkeypatch, change: str
) -> None:
    """Copies of a workspace with no id on the log are refused before anything is kept, so none
    is kept unheld; a copy changed after it was kept, or a kept body only an older generation
    holds, stops the upgrade by name and no copy or pool is removed."""
    older = change != "a copy changed"
    monkeypatch.setattr(inputs, "on_another_volume", lambda folder, root: older, raising=False)
    workspace = tmp_path / "workspace"
    binding_hash = _copy(workspace, b"panel", b"db")
    runner = SimpleNamespace(root=history.data_root(), log=history.held(), workspaces=(workspace,))
    with pytest.raises(DataError) as unheld:
        research_input_upgrade_family(lambda _workspace: None).step(runner)
    assert unheld.value.failure.code == "upgrade.refused"
    assert not history.research_input_kept(binding_hash)
    held = history.workspace_on_log(workspace, "w") if older else "w"
    research_input_upgrade_family(lambda _workspace: held).step(runner)
    panel = (
        workspace
        / "research-inputs"
        / blake3_filename(binding_hash)
        / "source/artifacts/panel.parquet"
    )
    if older:  # each door's name of the panel is in the older generation alone
        deleted = tmp_path / "deleted"
        deleted.mkdir()
        files = dict(legacy_bindings(workspace))[binding_hash]
        gone = history.workspace_on_log(deleted, "deleted")
        inputs.keep_binding(runner.root, runner.log, binding_hash, files, workspace=gone)
        backup_data_root(runner.root, tmp_path / "machine-backups")
        shutil.rmtree(deleted)  # the person deletes that workspace's folder; its row stays
        door = workspace / "research-inputs" / ".door" / "blobs"
        next(p for p in door.iterdir() if p.samefile(panel)).unlink()
    else:
        panel.unlink()  # a new file, not the kept body a link may share
        panel.write_bytes(b"other")
    before = sorted(p.name for p in (workspace / "research-inputs").iterdir())
    with pytest.raises(DataError) as refused:
        research_input_copies_family(tmp_path / "machine-backups").step(runner)
    code = "data_layer.input_missing" if older else "upgrade.refused"
    assert refused.value.failure.code == code
    assert sorted(p.name for p in (workspace / "research-inputs").iterdir()) == before


def _tree(inputs: Path, binding_hash: str, bundle: FactorInputBundle, database: bool) -> None:
    name = blake3_filename(binding_hash)
    source = inputs / name / "source"
    (source / "artifacts").mkdir(parents=True)
    (source / "artifacts/panel.parquet").write_bytes(b"panel")
    if database:
        (source / "market-data.duckdb").write_bytes(b"db")
    (inputs / name / "manifest.json").write_text(bundle.model_dump_json())


@pytest.mark.proves("product_host.research_input_copies_listed_as_kept")
def test_each_copy_is_listed_as_the_door_keeps_it(tmp_path: Path) -> None:
    """A copy's files are listed under its binding, its database also at the pooled path the door
    reads; a copy a cleanup released lists only what it holds; publication records and pools are
    no binding, a workspace with no copies lists none, and a copy under another name is refused."""
    files = (
        ("artifacts/panel.parquet", blake3_digest(b"panel")),
        ("market-data.duckdb", blake3_digest(b"db")),
    )
    bundle = FactorInputBundle.create(
        panel_snapshot_hash=fixture_digest("input panel"),
        outcome_snapshot_hash=fixture_digest("input outcomes"),
        sessions=(date(2026, 1, 2),),
        files=files,
        database_snapshot_hash=files[1][1],
    )
    inputs = tmp_path / "research-inputs"
    _tree(inputs, bundle.binding_hash, bundle, database=True)
    (inputs / "publications").mkdir()
    database_name = blake3_filename(files[1][1])
    (inputs / "databases" / database_name).mkdir(parents=True)
    [(binding_hash, listed)] = legacy_bindings(tmp_path)
    assert binding_hash == bundle.binding_hash
    name = blake3_filename(binding_hash)
    assert sorted(relative for relative, _ in listed) == sorted(
        [
            f"{name}/manifest.json",
            f"{name}/source/artifacts/panel.parquet",
            f"{name}/source/market-data.duckdb",
            f"databases/{database_name}/market-data.duckdb",
        ]
    )
    (inputs / name / "source/market-data.duckdb").unlink()
    [(_, released)] = legacy_bindings(tmp_path)
    assert len(released) == 2
    assert legacy_bindings(tmp_path / "new-workspace") == []
    other = tmp_path / "other"  # a copy is kept only under the binding its own manifest names
    _tree(other / "research-inputs", fixture_digest("other input binding"), bundle, database=True)
    with pytest.raises(AuthoringError, match="input_manifest_identity_mismatch"):
        legacy_bindings(other)


@pytest.mark.proves("product_host.research_input_copy_removal_resumes_after_a_stop")
@pytest.mark.parametrize("stop", ["moving", "deleting"])
def test_a_removal_stopped_part_way_resumes_to_the_same_end(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stop: str
) -> None:
    """A stop while the verified copies move aside or are deleted leaves each tree whole or
    retired, and the next step finishes the recorded set, pools included, to publications alone."""
    from alphalattice.control.product_host.research_authoring import factor_inputs
    from alphalattice.control.task_control import upgrade

    workspace = tmp_path / "workspace"
    bindings = [_copy(workspace, b"panel one", b"db"), _copy(workspace, b"panel two", b"db")]
    runner = SimpleNamespace(root=history.data_root(), log=history.held(), workspaces=(workspace,))
    research_input_upgrade_family(lambda _workspace: "w").step(runner)
    copies = research_input_copies_family(tmp_path / "machine-backups")
    module, name = (os, "replace") if stop == "moving" else (factor_inputs.shutil, "rmtree")
    real, calls = getattr(module, name), []

    def stopped(*args, **kwargs):
        if stop == "moving" and Path(args[1]).parent.name != upgrade.RETIRED_DIRECTORY:
            return real(*args, **kwargs)
        calls.append(args)
        if len(calls) == (3 if stop == "moving" else 1):
            raise OSError("stopped")
        return real(*args, **kwargs)

    monkeypatch.setattr(module, name, stopped)
    with pytest.raises(OSError, match="stopped"):
        copies.step(runner)
    monkeypatch.setattr(module, name, real)
    for binding_hash, files in legacy_bindings(workspace):  # each tree left is whole
        assert (
            workspace / "research-inputs" / blake3_filename(binding_hash) / "manifest.json"
        ).is_file()
        assert all(path.is_file() for _relative, path in files)
    assert copies.holds(workspace) and copies.verify(runner) is False
    copies.step(runner)
    assert copies.verify(runner) is True and not copies.holds(workspace)
    assert sorted(p.name for p in (workspace / "research-inputs").iterdir()) == ["publications"]
    for binding_hash in bindings:
        assert read_factor_bundle(workspace, binding_hash).binding_hash == binding_hash


@pytest.mark.proves("product_host.a_staged_input_copy_is_proved_once")
def test_a_staged_private_copy_answers_its_keeper_with_no_second_hash(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The binding's own staged copy, proved once, answers the keeper's read in the same scope
    with no hash, though its stamp is unsettled; a linked input shares its source and is proved
    again."""
    from alphalattice.control.product_host.research_authoring import factor_inputs
    from alphalattice.control.workspace_runtime import verified_facts as facts
    from alphalattice.kernel.identity import file_facts

    hashed: list[bool] = []
    for name in ("integrity_blake3", "integrity_blake3_stream"):
        hasher = getattr(file_facts, name)
        monkeypatch.setattr(
            file_facts, name, lambda *a, h=hasher, **k: (hashed.append(True), h(*a, **k))[1]
        )
    copy, linked = tmp_path / "market-data.duckdb", tmp_path / "panel.parquet"
    for path, body in ((copy, b"copied bytes"), (linked, b"linked bytes")):
        path.write_bytes(body * 512)
        ahead = path.stat().st_mtime_ns + 60 * 10**9  # inside its racy tick throughout
        os.utime(path, ns=(ahead, ahead))
    facts.keep_file_facts(tmp_path)
    try:
        with facts.verified_file_scope(fresh=True):
            proved = factor_inputs.file_digests((copy,), staged=True)
            proved |= factor_inputs.file_digests((linked,))
            assert len(hashed) == 2
            assert facts.verified_file_digest(copy) == proved[copy]
            assert len(hashed) == 2  # the staged copy answers from its one proof
            assert facts.verified_file_digest(linked) == proved[linked]
            assert len(hashed) == 3  # the link is unsettled and not the binding's: proved again
    finally:
        facts.release_file_facts(tmp_path)
