"""The research-input door's file seal, listing and view, with no log."""

from __future__ import annotations

import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier, local
from typing import Any, cast

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from blake3 import blake3

from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.domain_contracts.domain.errors import WorkspaceConflictError
from alphalattice.capabilities.domain_contracts.persistence import DURABLE_REPLACE_DELAYS
from alphalattice.control.workspace_runtime.artifacts import artifact_metadata_hash
from alphalattice.foundation.data_layer import chain, inputs, panel_storage
from alphalattice.kernel import files as kernel_files
from alphalattice.kernel.identity import (
    blake3_digest,
    blake3_filename,
    canonical_hash,
    integrity_blake3_path,
)

TEST_SOURCE = "src/alphalattice/foundation/data_layer/inputs.py"


@pytest.mark.proves("data_layer.research_input_seal_is_blake3_of_its_bytes")
@pytest.mark.parametrize(
    "size",
    [
        pytest.param(0, id="empty"),
        pytest.param(1, id="one-byte"),
        pytest.param((1 << 20) + 3, id="over-a-mebibyte"),
    ],
)
def test_a_files_seal_is_the_blake3_of_its_bytes_and_a_binding_lists_relative_paths(
    tmp_path: Path, size: int
) -> None:
    """The seal reads a file of any size, the empty one included, as BLAKE3 over its bytes; a
    binding's files are listed by their relative POSIX paths, nested folders included."""
    payload = bytes(range(256)) * (size // 256) + bytes(size % 256)
    nested = tmp_path / "source" / "artifacts" / "panel.parquet"
    nested.parent.mkdir(parents=True)
    nested.write_bytes(payload)
    (tmp_path / "source" / "market-data.duckdb").write_bytes(b"db")
    assert integrity_blake3_path(nested) == "blake3:" + blake3(payload).hexdigest()
    listed = sorted(relative for relative, _ in inputs.folder_files(tmp_path / "source"))
    assert listed == ["artifacts/panel.parquet", "market-data.duckdb"]


@pytest.mark.proves("data_layer.research_input_path_stays_in_its_binding")
@pytest.mark.parametrize(
    "relative",
    [
        pytest.param("../escape.duckdb", id="parent"),
        pytest.param("/abs/escape.duckdb", id="absolute"),
        pytest.param("binding/../../escape.duckdb", id="nested-parent"),
        pytest.param(r"..\escape.duckdb", id="windows-parent"),
        pytest.param(r"binding\..\..\escape.duckdb", id="windows-nested-parent"),
        pytest.param(r"C:\escape.duckdb", id="windows-drive"),
        pytest.param(r"C:escape.duckdb", id="windows-drive-relative"),
        pytest.param(r"\\host\share\escape.duckdb", id="windows-share"),
        pytest.param("", id="empty"),
    ],
)
def test_a_path_that_leaves_its_binding_is_refused_before_anything_is_kept(
    tmp_path: Path, relative: str
) -> None:
    """A file laid out outside `research-inputs/` is refused by name before any log or body is
    touched, so a carried or upgraded binding never writes beside its folder."""
    source = tmp_path / "file"
    source.write_bytes(b"bytes")
    binding = canonical_hash("binding")
    with pytest.raises(DataError) as refused:
        inputs.keep_binding(tmp_path, cast(Any, None), binding, [(relative, source)])
    assert refused.value.failure.code == "data_layer.input_invalid"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["file"]


def _store(root: Path, bindings: dict[str, dict[str, bytes]]) -> Any:
    """Blobs under `root` for each binding's members and manifest, and a read that answers the
    door's two lookups (a binding's manifest digest, a body's artifact) as a log would."""
    known: dict[str, str] = {}
    relations: dict[str, str] = {}

    def body(payload: bytes) -> str:
        digest = blake3_digest(payload)
        if digest not in known:
            known[digest] = f"artifact-{len(known)}"
            (root / "blobs").mkdir(parents=True, exist_ok=True)
            (root / "blobs" / known[digest]).write_bytes(payload)
        return digest

    for binding_hash, files in bindings.items():
        listed = [[relative, body(payload)] for relative, payload in sorted(files.items())]
        relations[binding_hash] = body(chain.canonical(listed))

    def read(sql: str, args: tuple[str, ...] = ()) -> list[tuple[str | None, ...]]:
        if "FROM workspace" in sql:  # no workspace's door holds a body here
            return []
        if "$.manifest" in sql:
            return [(relations[args[0]],)] if args[0] in relations else []
        return [(known[args[0]], "present", None)] if args[0] in known else []

    return read


@pytest.mark.proves("data_layer.research_input_view_lays_out_each_binding")
def test_a_view_lays_out_each_binding_and_places_a_shared_database_once(tmp_path: Path) -> None:
    """Each binding reads as its folder under the holder's view, its pooled database placed once
    beside it and kept for the next binding that shares it, each file the kept body's bytes."""
    a, b = canonical_hash("binding-a"), canonical_hash("binding-b")
    panel_a = f"{blake3_filename(a)}/source/panel.parquet"
    panel_b = f"{blake3_filename(b)}/source/panel.parquet"
    database = "databases/d/market-data.duckdb"
    read = _store(
        tmp_path,
        {
            a: {panel_a: b"panel-a", database: b"db"},
            b: {panel_b: b"panel-b", database: b"db"},
        },
    )
    folder = inputs.view(tmp_path, read, a, "w")
    assert folder == tmp_path / "views" / "w" / "research-inputs"
    assert inputs.view(tmp_path, read, b, "w") == folder
    files = {relative: path.read_bytes() for relative, path in inputs.folder_files(folder)}
    assert files == {
        panel_a: b"panel-a",
        panel_b: b"panel-b",
        database: b"db",
    }
    assert not [p for p in folder.iterdir() if p.name.startswith(".")]  # no staged folder left
    with pytest.raises(DataError) as refused:
        inputs.view(tmp_path, read, canonical_hash("missing"), "w")
    assert refused.value.failure.code == "data_layer.input_missing"


@pytest.mark.proves("data_layer.research_input_view_lays_out_each_binding")
def test_two_readers_of_one_host_lay_out_a_view_neither_made_yet(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two threads that both begin a binding's view each get it whole, and leave no stage."""
    binding = canonical_hash("asked-twice")
    files = {f"{blake3_filename(binding)}/source/{n}.parquet": n.encode() for n in "ab"}
    read = _store(tmp_path, {binding: files})
    place = tmp_path / "views" / "w" / "research-inputs"
    place.mkdir(parents=True)  # the unit file guard resolves no folder another thread is making
    both, met, link = Barrier(2, timeout=10), local(), os.link

    def linking(source: Path, target: Path) -> None:
        if not hasattr(met, "other"):  # each has made its stage and linked nothing yet
            met.other = both.wait()
        link(source, target)

    monkeypatch.setattr(inputs.os, "link", linking)
    with ThreadPoolExecutor(2) as pool:
        asked = [pool.submit(inputs.view, tmp_path, read, binding, "w") for _ in range(2)]
    assert [one.exception() for one in asked] == [None, None]
    assert [one.result() for one in asked] == [place, place]
    assert {relative: path.read_bytes() for relative, path in inputs.folder_files(place)} == files
    assert [kept.name for kept in place.iterdir()] == [blake3_filename(binding)]


HELD_PAST_THE_BOUND = (*DURABLE_REPLACE_DELAYS, *kernel_files.QUICK_REPLACE_DELAYS)
"""The waits of the rename, then of its staging folder's removal, which the same reader holds."""


@pytest.mark.skipif(sys.platform != "win32", reason="only Windows refuses it a held rename")
@pytest.mark.proves("data_layer.research_input_view_waits_out_a_held_link")
@pytest.mark.parametrize(
    ("holds", "released_at", "pauses"),
    [
        pytest.param("body", None, 0, id="own-reader-holds-the-kept-body"),
        pytest.param("link", 1, 1, id="foreign-reader-under-the-bound"),
        pytest.param("link", None, len(HELD_PAST_THE_BOUND), id="foreign-over-the-bound"),
    ],
)
def test_a_view_waits_out_a_reader_holding_its_fresh_link(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    holds: str,
    released_at: int | None,
    pauses: int,
) -> None:
    """A reader on the kept body leaves the view's rename free, a scanner on its fresh link is
    waited out, and past the bound it is refused naming the folder's whole path until released."""
    binding = canonical_hash("held")
    panel = f"{blake3_filename(binding)}/source/panel.parquet"
    read = _store(tmp_path, {binding: {panel: b"panel"}})
    place = tmp_path / "views" / "w" / "research-inputs" / blake3_filename(binding)
    handles: list[int] = []  # os.open shares read and write, never delete
    paused: list[float] = []
    link = os.link

    def linking(source: Path, target: Path) -> None:
        link(source, target)
        handles.append(os.open(source if holds == "body" else target, os.O_RDONLY))

    def pause(seconds: float) -> None:
        paused.append(seconds)
        if len(paused) == released_at:
            os.close(handles.pop())

    monkeypatch.setattr(inputs.os, "link", linking)
    monkeypatch.setattr(kernel_files, "pause", pause)
    try:
        if released_at is None and holds == "link":
            with pytest.raises(WorkspaceConflictError) as held:
                inputs.view(tmp_path, read, binding, "w")
            assert (held.value.failure.code, str(place) in str(held.value)) == (
                "catalog.replace_blocked",
                True,
            )
            assert not place.exists()
            os.close(handles.pop())
            monkeypatch.setattr(inputs.os, "link", link)
        assert (inputs.view(tmp_path, read, binding, "w") / panel).read_bytes() == b"panel"
    finally:
        for handle in handles:
            os.close(handle)
    assert len(paused) == pauses


@pytest.mark.proves("data_layer.research_input_views_go_with_their_bodies")
def test_a_collected_bindings_view_and_its_unlisted_database_are_dropped(tmp_path: Path) -> None:
    """A view of a binding whose bodies were collected goes, with each pooled database no kept
    binding in that view lists, while a kept binding's view and its database stay."""
    kept, collected = canonical_hash("kept"), canonical_hash("collected")
    kept_name, collected_name = blake3_filename(kept), blake3_filename(collected)
    read = _store(
        tmp_path,
        {
            kept: {
                f"{kept_name}/source/panel.parquet": b"panel-a",
                "databases/d/market-data.duckdb": b"d",
            },
            collected: {
                f"{collected_name}/x.parquet": b"x",
                "databases/e/market-data.duckdb": b"e",
            },
        },
    )
    folder = inputs.view(tmp_path, read, kept, "w")
    inputs.view(tmp_path, read, collected, "w")

    def after_collection(sql: str, args: tuple[str, ...] = ()) -> list[tuple[str | None, ...]]:
        return [] if "$.manifest" in sql and args[0] == collected else read(sql, args)

    assert inputs.drop_views(tmp_path, after_collection) == 2
    assert sorted(p.name for p in folder.iterdir()) == sorted([kept_name, "databases"])
    assert sorted(p.name for p in (folder / "databases").iterdir()) == ["d"]
    assert inputs.drop_views(tmp_path, after_collection) == 0


@pytest.mark.proves("data_layer.a_carried_binding_names_its_market_selection")
def test_a_carried_binding_takes_its_selection_only_from_its_own_files(tmp_path: Path) -> None:
    """A carried binding whose document names no market selection records none. One whose
    document is another binding's, or whose files lack the sealed index or the panel manifest its
    window is derived from, is refused by name before any database is read."""
    held, other = canonical_hash("held"), canonical_hash("other")
    document = tmp_path / "manifest.json"
    files = [(f"{blake3_filename(held)}/manifest.json", document)]
    named = {
        "binding_hash": held,
        "market_selection_id": "s-1",
        "panel_snapshot_hash": canonical_hash("panel"),
    }
    for body, refusal in (
        ({"binding_hash": held}, None),
        (named | {"binding_hash": other}, "holds the document of another binding"),
        (named, "names a selection its files do not hold"),
    ):
        document.write_text(json.dumps(body), encoding="utf-8")
        if refusal is None:
            assert inputs._sealed_selection(tmp_path, None, held, files) is None
            continue
        with pytest.raises(DataError, match=refusal) as refused:
            inputs._sealed_selection(tmp_path, None, held, files)
        assert refused.value.failure.code == "data_layer.input_invalid"


@pytest.mark.proves("data_layer.a_kept_body_is_used_where_it_stands")
@pytest.mark.parametrize(
    ("found", "standing", "used"),
    [
        (".a1.77.staging", {".a1.77.staging"}, ".a1.77.staging"),  # no commit yet
        (".a1.77.staging", {"a1"}, "a1"),  # its commit moved it after the lookup
        ("a1", {"a1"}, "a1"),
        (".a1.77.staging", set(), None),
        ("a1", set(), None),
    ],
    ids=["staged", "placed-since", "placed", "staged-and-gone", "gone"],
)
def test_a_kept_body_is_used_where_it_stands(
    tmp_path: Path, found: str, standing: set[str], used: str | None
) -> None:
    """The name a lookup found, then the settled place, each once, then the named refusal."""
    for name in standing:
        (tmp_path / name).write_text(name)
    tried = []

    def read(body: Path) -> str:
        tried.append(body.name)
        return body.read_text()

    if used is None:
        with pytest.raises(DataError, match="research input b1 is gone") as refused:
            inputs._use_body("b1", tmp_path / found, read)
        assert refused.value.failure.code == "data_layer.input_missing"
    else:
        assert inputs._use_body("b1", tmp_path / found, read) == used
    assert tried == ([found] if found in (used, "a1") else [found, "a1"])
    (tmp_path / found).write_text(found)
    with pytest.raises(FileNotFoundError, match="other"):  # a miss of the use's own is its own
        inputs._use_body("b1", tmp_path / found, lambda _body: (tmp_path / "other").read_text())


@pytest.mark.proves("data_layer.a_table_is_named_only_while_its_body_stands")
def test_a_table_whose_body_a_sweep_took_first_is_not_named() -> None:
    """The newest body of its bytes decides: an older one still there does not stand for it, and
    one in a workspace's own door is no body of the data root's."""
    rows = [("a3", "present", "w1"), ("a2", "present", None), ("a1", "collected", None)]
    assert inputs.kept_file(lambda _sql, _args: rows, "block_table", "d") == "a2"
    for gone in ([], rows[:1], rows[2:] + rows[1:2]):
        with pytest.raises(DataError, match="no longer there") as refused:
            inputs.kept_file(lambda _sql, _args, held=gone: held, "block_table", "d")
        assert refused.value.failure.code == "data_layer.input_missing"


@pytest.mark.proves("data_layer.a_legacy_part_is_read_while_its_commit_places_it")
@pytest.mark.parametrize("kept", [True, False], ids=["kept", "never-kept"])
def test_a_legacy_part_is_read_before_and_after_its_commit_places_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kept: bool
) -> None:
    """A part opened at its staged name reads its rows, digest and size there and, once its commit
    has moved it, in its place, with no workspace left to read it from; a part never kept reads
    the workspace body it is bound to."""
    logical = canonical_hash("part")
    stamped = {
        b"alphalattice.snapshot_kind": b"FeaturePanelChunk",
        b"alphalattice.chunk_hash": logical.encode(),
    }
    rows = pa.table({"factor": [1.0, None]}).replace_schema_metadata(stamped)
    place = tmp_path / "blobs" / "a1"
    staged = place.with_name(".a1.77.staging")
    own = panel_storage.PanelArtifactResolver(tmp_path / "w" / "artifacts")
    body = staged if kept else own._feature_panel_chunk_path(logical)
    body.parent.mkdir(parents=True)
    pq.write_table(rows, body)
    if kept:
        monkeypatch.setitem(inputs._unplaced, place, staged)

    def read(sql: str, _args: tuple[Any, ...]) -> list[tuple[Any, ...]]:
        if "SELECT folder" in sql:
            return [] if kept else [(str(tmp_path / "w"),)]
        if "body_state" in sql:
            return [("a1", "present", None)] if kept else []
        return [(1,)]

    digest, size = integrity_blake3_path(body), body.stat().st_size
    proof = (logical, artifact_metadata_hash(stamped), digest, None)
    part = panel_storage.open_legacy_input_part(tmp_path, read, "b1", "w", proof)
    for placed in (False, True):
        if placed and kept:
            staged.rename(place)
        assert part.rows().equals(rows, check_metadata=True)
        assert (part.raw_digest, part.byte_count) == (digest, size)
