"""The research-input door's file seal, listing and view, with no log."""

from __future__ import annotations

import json
import mmap
import os
import sys
from pathlib import Path
from typing import Any, cast

import pytest
from blake3 import blake3

from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.domain_contracts import persistence
from alphalattice.capabilities.domain_contracts.domain.errors import WorkspaceConflictError
from alphalattice.capabilities.domain_contracts.persistence import DURABLE_REPLACE_DELAYS
from alphalattice.foundation.data_layer import chain, inputs
from alphalattice.kernel.identity import blake3_digest, blake3_filename, canonical_hash

TEST_SOURCE = "src/alphalattice/foundation/data_layer/inputs.py"
_SEAL_WINDOW = 64 << 20


@pytest.mark.proves("data_layer.research_input_seal_is_blake3_of_its_bytes")
@pytest.mark.parametrize(
    "size",
    [
        pytest.param(0, id="empty"),
        pytest.param(1, id="one-byte"),
        pytest.param((1 << 20) + 3, id="over-a-mebibyte"),
        pytest.param(_SEAL_WINDOW + 3, id="multiple-mappings"),
    ],
)
def test_a_files_seal_is_the_blake3_of_its_bytes_and_a_binding_lists_relative_paths(
    tmp_path: Path, size: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The seal reads a file of any size, the empty one included, as BLAKE3 over its bytes; a
    binding's files are listed by their relative POSIX paths, nested folders included."""
    payload = bytes(range(256)) * (size // 256) + bytes(size % 256)
    nested = tmp_path / "source" / "artifacts" / "panel.parquet"
    nested.parent.mkdir(parents=True)
    nested.write_bytes(payload)
    (tmp_path / "source" / "market-data.duckdb").write_bytes(b"db")
    reads = []
    mmap_file = mmap.mmap

    def read_only(fd, length, *, access, offset):
        assert access == mmap.ACCESS_READ
        reads.append((offset, length))
        return mmap_file(fd, length, access=access, offset=offset)

    with monkeypatch.context() as patches:
        patches.setattr(mmap, "mmap", read_only)
        assert inputs.file_digest(nested) == "blake3:" + blake3(payload).hexdigest()
    assert reads == [
        (offset, min(_SEAL_WINDOW, size - offset)) for offset in range(0, size, _SEAL_WINDOW)
    ]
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


@pytest.mark.skipif(sys.platform != "win32", reason="only Windows refuses it a held rename")
@pytest.mark.proves("data_layer.research_input_view_waits_out_a_held_link")
@pytest.mark.parametrize(
    ("holds", "released_at", "pauses"),
    [
        pytest.param("body", None, 0, id="own-reader-holds-the-kept-body"),
        pytest.param("link", 1, 1, id="foreign-reader-under-the-bound"),
        pytest.param("link", None, len(DURABLE_REPLACE_DELAYS), id="foreign-over-the-bound"),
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
    monkeypatch.setattr(persistence, "pause", pause)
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
            assert inputs._sealed_selection(held, files) is None
            continue
        with pytest.raises(DataError, match=refusal) as refused:
            inputs._sealed_selection(held, files)
        assert refused.value.failure.code == "data_layer.input_invalid"
