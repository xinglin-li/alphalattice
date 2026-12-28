"""The array door on a real data root and log: a digest names one array, a lane is held once per
machine by each workspace citing it, and a workspace copy carries its lanes onto its own log."""

from __future__ import annotations

import os
from contextlib import closing
from datetime import timedelta
from functools import partial
from pathlib import Path
from typing import Any
from unittest.mock import Mock

import numpy as np
import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.domain_contracts.spans import collect, readout
from alphalattice.control.workspace_runtime.verified_facts import (
    full_content_proof,
    verified_file_scope,
)
from alphalattice.foundation.data_layer import arrays, history, history_alpha_arrays
from alphalattice.kernel.identity import FileDigestTrust, blake3_filename
from alphalattice.kernel.resources import ResourceAmounts, ResourceLease, use_resource_lease
from devtools.testing.lock_order import recorded_apart
from tests._support.history_fixtures import open_store_fixture
from tests._support.identity_fixtures import fixture_digest

TEST_SOURCE = "src/alphalattice/foundation/data_layer/arrays.py"


def _workspace(log: Any, name: str) -> str:
    log.record("workspace.created", ("workspace", name), {"folder": f"/{name}", "name": name})
    return name


@pytest.mark.proves("data_layer.array_digest_names_one_array")
def test_a_digest_kept_again_with_another_dtype_is_refused_by_name() -> None:
    """Equal bytes are one array only with one dtype and shape: the log's profile refuses more."""
    lane = np.array([1.0, 2.0])
    history.keep_array({"value": lane}, use="score")
    with pytest.raises(DataError) as refused:
        history.keep_array({"value": lane.view("<i8")}, use="score")
    assert refused.value.failure.code == "data_layer.array_digest_reused"
    assert history.read_array(arrays.digest({"value": lane}), packed=True) == lane.tobytes()


@pytest.mark.proves("data_layer.array_door_holds_one_body_per_machine")
@pytest.mark.parametrize(
    "case",
    [
        "two-holders",
        "body-removed",
        "deletion-still-queued",
        "earlier-Snappy-body-removed",
        "earlier-format-matching-neither-encoding",
    ],
)
def test_two_workspaces_citing_one_lane_hold_one_body(
    monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    """Each live reference holds the same body across repeat keeps and collection."""
    if case == "earlier-format-matching-neither-encoding":
        _check_a_size_matching_neither_encoding_is_refused(monkeypatch)
        return
    if case != "two-holders":
        _check_collected_array_can_be_kept_again(
            monkeypatch, case == "deletion-still-queued", earlier=case.startswith("earlier")
        )
        return
    log, root = history.held(), history.data_root()
    lane = {"value": np.arange(5.0)}
    with verified_file_scope():
        for workspace in (_workspace(log, "w1"), _workspace(log, "w2"), "w1", "w2"):
            arrays.keep(root, log, lane, workspace=workspace, use="score")
        _check_the_host_reuses_only_a_proved_decode(root, lane)
    holds = log.read("SELECT root_kind, root_id FROM live_ref ORDER BY root_id")
    assert [tuple(row) for row in holds] == [("workspace", "w1"), ("workspace", "w2")]
    described = arrays.describe(lane)
    assert [path.name for path in (root / "blobs").iterdir()] == [described.artifact_id]
    # An Alpha part's typed relation and its body share the same workspace holders.
    workspaces = ("w1", "w2")
    for workspace in (*workspaces, *workspaces):
        digest = history.keep_alpha_part(
            "a" * 64, "layout", lambda: b"body", upgrade_owner=(log, root, workspace), use="score"
        )
    link = history._alpha_part_link(log.read, "a" * 64, "layout")
    assert link is not None and digest == link[2]
    for artifact in (link[0], link[1]):
        rows = log.read(
            "SELECT root_id FROM live_ref WHERE artifact_id = ?"
            " AND root_kind = 'workspace' ORDER BY root_id",
            (artifact,),
        )
        assert [row[0] for row in rows] == ["w1", "w2"]
    assert len(list((root / "blobs").iterdir())) == 2


def _check_the_host_reuses_only_a_proved_decode(root, lane):
    """Read the same held body from two Tasks and decode again if the proof cannot be reused."""
    described = arrays.describe(lane)
    digest = described.content_digest
    with collect() as ledger:
        for name in ("first", "second"):
            with use_resource_lease(ResourceLease(name, ResourceAmounts(memory_bytes=4096))):
                assert history.read_array(digest, packed=True) == lane["value"].tobytes()
        with full_content_proof():
            assert history.read_array(digest, packed=True) == lane["value"].tobytes()
        with use_resource_lease(ResourceLease("small", ResourceAmounts(memory_bytes=1))):
            for _ in range(2):
                assert history.read_array(digest, packed=True) == lane["value"].tobytes()
        path = root / "blobs" / described.artifact_id
        # Keep a valid Parquet table under the same path. Only the value proof can refuse it.
        replacement = arrays.describe({"value": lane["value"] + 1})
        replacement.write(path)
        try:
            with pytest.raises(DataError, match="does not prove its digest"):
                history.read_array(digest, packed=True)
        finally:
            described.write(path)
    spans = readout(ledger)["spans"]
    decodes = [row["count"] for row in spans if row["detail"] == "parquet_decode"]
    assert decodes == [5]


def _check_collected_array_can_be_kept_again(
    monkeypatch: pytest.MonkeyPatch, queued: bool, *, earlier: bool = False
) -> None:
    """Producing the same lane after collection places its original digest and body again, an
    earlier Snappy body as Snappy, so the catalog's recorded size names the file it holds."""
    log, root = history.held(), history.data_root()
    lane = {"value": np.array([1.0, -0.0])}
    with monkeypatch.context() as written:
        if earlier:
            encode = arrays.pq.write_table
            written.setattr(
                arrays.pq,
                "write_table",
                lambda *args, **kw: encode(*args, **{**kw, "compression": arrays.EARLIER_CODEC}),
            )
        digest = arrays.keep(root, log, lane, workspace=None, use="score")
    artifact = arrays.describe(lane).artifact_id
    path = root / "blobs" / artifact
    original = path.read_bytes()
    unlink = Path.unlink

    def held_file(candidate: Path, *args: Any, **kwargs: Any) -> None:
        if candidate == path:
            raise PermissionError("the collected body is still held open")
        unlink(candidate, *args, **kwargs)

    with closing(open_store_fixture(root, log)) as port, monkeypatch.context() as elapsed:
        after_window = log.clock() + timedelta(days=40) // timedelta(microseconds=1)
        elapsed.setattr(log, "clock", lambda: after_window)
        if queued:
            elapsed.setattr(Path, "unlink", held_file)
        assert port.collect_unheld() == [artifact]
    deletion = f"blobs/{artifact}"
    pending = "SELECT 1 FROM deletion_queue WHERE handle = ?"
    assert bool(log.read(pending, (deletion,))) is queued
    assert (
        log.read("SELECT body_state FROM artifact WHERE artifact_id = ?", (artifact,))[0][0]
        == "collected"
    )
    assert path.exists() is queued

    workspace = _workspace(log, "returns")
    replace = os.replace

    def held_target(source, target, *args, **kwargs):
        if Path(target) == path:
            raise PermissionError("the collected body still denies replacement")
        return replace(source, target, *args, **kwargs)

    with monkeypatch.context() as held:
        if queued:
            held.setattr(os, "replace", held_target)
        assert arrays.keep(root, log, lane, workspace=workspace, use="score") == digest
    assert not log.read(pending, (deletion,))
    profile = arrays.profile(log.read, digest)
    assert profile is not None
    assert (profile["artifact_id"], profile["body_state"]) == (artifact, "present")
    assert path.read_bytes() == original
    size = "SELECT size_bytes FROM artifact WHERE artifact_id = ?"
    assert log.read(size, (artifact,))[0][0] == len(original)
    assert history.read_array(digest, packed=True) == lane["value"].tobytes()
    assert [
        row[0]
        for row in log.read("SELECT root_id FROM live_ref WHERE artifact_id = ?", (artifact,))
    ] == [workspace]


def _check_a_size_matching_neither_encoding_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    """A packed array an earlier writer kept with its min/max statistics, collected, matches
    neither encoding this version writes: keeping it again is refused by name before anything is
    staged or recorded, and the array stays collected for its owner to rebuild."""
    log, root = history.held(), history.data_root()
    payload = bytes(range(48))
    with monkeypatch.context() as historical:
        encode = arrays.pq.write_table
        historical.setattr(
            arrays.pq,
            "write_table",
            lambda *args, **kw: encode(
                *args, **{**kw, "compression": arrays.EARLIER_CODEC, "write_statistics": True}
            ),
        )
        arrays.keep_packed(root, log, payload, workspace=None, use="score")
    artifact = arrays.describe_packed(payload).artifact_id
    with closing(open_store_fixture(root, log)) as port, monkeypatch.context() as elapsed:
        after_window = log.clock() + timedelta(days=40) // timedelta(microseconds=1)
        elapsed.setattr(log, "clock", lambda: after_window)
        assert port.collect_unheld() == [artifact]
    with pytest.raises(DataError) as refused:
        arrays.keep_packed(root, log, payload, workspace=_workspace(log, "rebuilds"), use="score")
    assert refused.value.failure.code == "data_layer.array_restore_mismatch"
    state = "SELECT body_state FROM artifact WHERE artifact_id = ?"
    assert log.read(state, (artifact,))[0][0] == "collected"
    assert not (root / "blobs" / artifact).exists() and not list((root / "blobs").glob(".*"))
    assert log.lineage("event_type", "artifact.restored") is None


def _check_a_workspace_copy_streams_a_large_parquet_body(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A copy carries the exact Parquet bytes with no whole-file read or shared write access."""
    log, root = history.held(), history.data_root()
    workspace = _workspace(log, "streamed")
    lane = {"value": np.random.default_rng(7).integers(0, 2**32, 400_000, dtype=np.uint32)}
    digest = arrays.keep(root, log, lane, workspace=workspace, use="score")
    body = root / "blobs" / arrays.describe(lane).artifact_id
    assert body.stat().st_size > 1024 * 1024
    expected = FileDigestTrust.fresh_digest(body)
    copy = tmp_path / "workspace-copy"
    read_bytes = Path.read_bytes

    def guard(path: Path) -> bytes:
        assert path != body, "the backup loaded its whole Parquet body"
        return read_bytes(path)

    with monkeypatch.context() as bounded:
        bounded.setattr(Path, "read_bytes", guard)
        assert arrays.carry(log.read, root, workspace, copy) == 1

    target = copy / arrays.CARRIED / f"{blake3_filename(digest)}.parquet"
    assert FileDigestTrust.fresh_digest(target) == expected
    assert not target.samefile(body)


@pytest.mark.proves("data_layer.workspace_copy_carries_its_lanes")
@pytest.mark.parametrize("case", ["carried-lanes", "streamed-Parquet"])
def test_a_workspace_copy_reads_the_lanes_it_carries_on_its_own_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    """A copy carries its source's lanes in the old form; its Host, on a root of its own, moves
    them onto its log when it opens, held by the copy's workspace. Its kept files and Alpha parts
    come once: a write or removal on the copy stands, and no carried body is read again."""
    if case == "streamed-Parquet":
        _check_a_workspace_copy_streams_a_large_parquet_body(tmp_path, monkeypatch)
        return
    source, copy = tmp_path / "source", tmp_path / "copy"
    source.mkdir()
    log, root = history.held(), history.data_root()
    held = history.workspace_on_log(source, "source")
    lane = {"value": np.array([np.nan, -0.0])}
    columns = arrays.keep(root, log, lane, workspace=held, use="score")
    packed = arrays.keep_packed(root, log, b"legacy", workspace=held, use="score")
    alpha_content = fixture_digest("carried-alpha")
    alpha = history.keep_alpha_part(
        alpha_content,
        "alpha-layout",
        lambda: b"alpha body",
        upgrade_owner=(log, root, held),
        use="score",
    )
    for name, data in (("dir/b", b"B"), ("dir/a", b"A"), ("dir/c", b"C")):
        history.keep_workspace_file(held, name, data)
    history.remove_workspace_file(held, "dir/c")
    assert history.carry_arrays(source, copy) == 6
    with history.own_root(tmp_path / "copy-root"):
        history.open_history("copy", "copy", copy)
        try:
            assert history.kept_file_names("copy", "dir", by_write=True) == ["b", "a"]
            history.keep_workspace_file("copy", "dir/b", b"B2")
            history.remove_workspace_file("copy", "dir/a")
        finally:
            history.close_history()
        reads, read_packed = [], arrays.read_packed

        def counted(*args: Any, **kwargs: Any) -> bytes:
            reads.append(args[2])
            return read_packed(*args, **kwargs)

        monkeypatch.setattr(arrays, "read_packed", counted)
        history.open_history("copy", "copy", copy)
        monkeypatch.setattr(arrays, "read_packed", read_packed)
        try:
            assert reads == []
            assert history.kept_file_names("copy", "dir", by_write=True) == ["b"]
            assert history.read_kept_file("copy", "dir/b") == b"B2"
            assert history.read_array(columns, packed=True) == lane["value"].tobytes()
            assert history.read_array(packed, packed=True) == b"legacy"
            assert history.alpha_part_body_digest(alpha_content, "alpha-layout") == alpha
            assert history.read_alpha_part(alpha_content, "alpha-layout") == b"alpha body"
            holds = history._open["log"].read("SELECT DISTINCT root_id FROM live_ref")
            assert [row[0] for row in holds] == ["copy"]
        finally:
            history.close_history()


class _Refused(Exception):
    """What ends the unit below, rolling its events back."""


def _kept_then_refused(log: Any, root: Path, lane: dict[str, Any]) -> None:
    with recorded_apart(), log.unit():
        arrays.keep(root, log, lane, workspace=None, durable=False, use="score")
        raise _Refused


def _rolled_back(log: Any, root: Path, lanes: list[dict[str, Any]], monkeypatch: Any) -> None:
    with pytest.raises(_Refused):
        _kept_then_refused(log, root, lanes[0])


def _first_rename_refused(
    log: Any, root: Path, lanes: list[dict[str, Any]], monkeypatch: Any
) -> None:
    synced = []
    fsync = os.fsync

    def record_sync(descriptor):
        fsync(descriptor)
        synced.append(os.fstat(descriptor))

    first, rename = arrays.describe(lanes[0]).artifact_id, os.replace

    def refuse_first(source: Any, target: Any) -> None:
        if Path(target).name == first:
            raise PermissionError(f"held: {target}")
        rename(source, target)

    def staged_then_flushed() -> None:
        # The product keeps no body inside a unit: that order is this staging's own. One unit
        # holds the batch open: its commit timer (BATCH_SECONDS) waits on the log's
        # guard, so a slow keep never commits the first lane before the second is staged; the
        # flush inside it commits, with the first rename refused, when the unit ends.
        with recorded_apart(), log.unit():
            with monkeypatch.context() as observed:
                observed.setattr(os, "fsync", record_sync)
                for lane in lanes:
                    arrays.keep(root, log, lane, workspace=None, durable=False, use="score")
                staged = tuple((root / "blobs").glob(f".*{arrays.STAGED}"))
                assert len(staged) == len(lanes)
                assert all(
                    any(os.path.samestat(path.stat(), found) for found in synced) for path in staged
                )
            monkeypatch.setattr(os, "replace", refuse_first)
            log.flush()

    with pytest.raises(PermissionError):
        staged_then_flushed()
    monkeypatch.setattr(os, "replace", rename)


@pytest.mark.proves("data_layer.array_bodies_settle_after_a_refused_placement_or_rollback")
@pytest.mark.parametrize(
    ("happen", "placed", "kept", "torn"),
    [
        pytest.param(_rolled_back, False, [], False, id="a unit rolled back"),
        pytest.param(
            _first_rename_refused, True, [0, 1], False, id="a commit's first rename refused"
        ),
        pytest.param(_first_rename_refused, False, [1], True, id="a staged body is torn"),
    ],
)
def test_a_staged_body_left_in_this_process_is_settled_at_its_next_start(
    monkeypatch: Any, happen: Any, placed: bool, kept: list[int], torn: bool
) -> None:
    """A body whose event rolled back, or whose rename after its commit was refused, is left to the
    next start in this very process: collected without its profile, placed with it, and every later
    lane of the commit placed meanwhile."""
    log, root = history.held(), history.data_root()
    lanes = [{"value": np.array([1.0, -0.0])}, {"value": np.array([2.0])}]
    happen(log, root, lanes, monkeypatch)
    first = arrays.describe(lanes[0]).artifact_id
    if torn:
        staged = next((root / "blobs").glob(f".{first}.*{arrays.STAGED}"))
        staged.write_bytes(b"torn")
        with pytest.raises(DataError, match="does not prove its digest"):
            arrays.settle(root, log.read, lambda _: False)
        assert not (staged.parent / first).exists() and staged.is_file()
        return
    port = open_store_fixture(root, log)
    port.close()
    assert port.started["placed"] == ([f"blobs/{first}"] if placed else [])
    assert len(port.started["collected"]) == int(not placed)
    held = sorted(path.name for path in (root / "blobs").iterdir())
    assert held == sorted(arrays.describe(lanes[i]).artifact_id for i in kept)
    for i in kept:
        assert (
            history.read_array(arrays.digest(lanes[i]), packed=True) == lanes[i]["value"].tobytes()
        )


@pytest.mark.proves("data_layer.an_alpha_part_held_at_its_commit_is_placed_by_its_next_use")
def test_an_alpha_part_held_at_its_commit_is_placed_by_its_next_use(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """No restart: whichever door meets the committed part next finds its body in its place."""
    keep = partial(history_alpha_arrays.keep_packed_alpha_part, use="score")
    layout = "layout/1"
    doors = (
        lambda digest, _: history.array_body_path(digest),
        lambda digest, _: history.alpha_part_body_path(digest, layout),
        lambda digest, _: history_alpha_arrays.hold_alpha_part(digest, layout),
        lambda _, part: keep(layout, part),
        lambda _, part: history.keep_array(packed=part, use="score"),
    )
    log, replace = history.held(), os.replace
    for n, door in enumerate(doors):
        part = b"part %d" % n
        kept = arrays.describe_packed(part)
        monkeypatch.setattr(os, "replace", Mock(side_effect=PermissionError("held")))
        with pytest.raises(PermissionError):
            keep(layout, part)
        monkeypatch.setattr(os, "replace", replace)
        body = history.data_root() / "blobs" / kept.artifact_id
        assert log.read("SELECT 1 FROM artifact WHERE artifact_id = ?", (body.name,))
        assert not body.exists()
        door(kept.content_digest, part)
        assert body.is_file(), n
