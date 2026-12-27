"""How a data root's path enters DuckDB SQL, and how a body is read from its mapping."""

from __future__ import annotations

import dis
import errno
import json
import os
import sys
import threading
import tracemalloc
from collections.abc import Callable
from pathlib import Path, PureWindowsPath
from typing import Any

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.data_layer import arrays, backup, history_alpha_arrays, inputs, root
from alphalattice.foundation.data_layer.log import envelope
from alphalattice.foundation.data_layer.panel_storage import (
    encode_panel_closure,
    open_panel_chunk_file,
    panel_closure_digest,
    read_panel_closure,
)
from alphalattice.foundation.data_layer.root import bound_reads, configure_read_cache, sql_path
from alphalattice.kernel import storage
from alphalattice.kernel.identity import blake3_digest, blake3_filename

TEST_SOURCE = "src/alphalattice/foundation/data_layer/root.py"


@pytest.mark.proves("data_layer.durable_publication_keeps_referenced_bodies")
@pytest.mark.parametrize("case", ["existing", "nested", "cross-volume", "backup-pool", "recovered"])
def test_referenced_bodies_are_proved_and_synced_before_publication(tmp_path, monkeypatch, case):
    payload = b"PAR1"
    digest = blake3_digest(payload)
    source = tmp_path / "source"
    source.write_bytes(payload)
    target = tmp_path / "body"
    parents = [tmp_path]
    synced, published = [], []
    fsync, replace = os.fsync, os.replace

    def record_sync(descriptor):
        fsync(descriptor)
        synced.append(os.fstat(descriptor))

    def publish(staged, named):
        assert Path(named) == target and not target.exists()
        assert any(os.path.samestat(Path(staged).stat(), found) for found in synced)
        if os.name != "nt":
            for parent in parents:
                assert any(os.path.samestat(parent.stat(), found) for found in synced), parent
        replace(staged, named)
        published.append(named)

    monkeypatch.setattr(os, "fsync", record_sync)
    monkeypatch.setattr(os, "replace", publish)
    if case == "cross-volume":

        def cross_volume(*_):
            raise OSError(errno.EXDEV, "different device")

        monkeypatch.setattr(os, "link", cross_volume)
        inputs._place(source, target, digest)
    elif case == "backup-pool":
        relative = "data/main/t/body"
        pool = tmp_path / "pool"
        target = pool / relative
        parents = [target.parent, *target.parent.parents[:4]]
        member = source.with_name("members") / relative
        member.parent.mkdir(parents=True)
        member.write_bytes(payload)
        entry = {"path": relative, "size": len(payload), "digest": digest}
        assert backup.copy_files(source.with_name("members"), pool, [entry]) == (relative,)
    elif case == "recovered":
        blobs = tmp_path / "blobs"
        blobs.mkdir()
        target = blobs / "body"
        parents = [blobs]
        staged = blobs / f".body.1{arrays.STAGED}"

        def read(*_):
            return [("present", digest, inputs.INPUT)]

        staged.write_bytes(b"torn")
        with pytest.raises(DataError, match="differs from"):
            arrays.settle(tmp_path, read, lambda _: False)
        assert staged.is_file() and not target.exists()
        staged.write_bytes(payload)
        assert arrays.settle(tmp_path, read, lambda _: False)["placed"] == ["blobs/body"]
    else:
        if case == "nested":
            target = tmp_path / "first" / "second" / "body"
            parents = [target.parent, target.parent.parent, tmp_path]
            root.make_body_directory(target.parent)
        staged = target.with_name(".body.partial")
        staged.write_bytes(payload)
        root.publish_body(staged, target)
    assert published == [target]
    assert target.read_bytes() == payload


@pytest.mark.proves("data_layer.paths_are_quoted_sql_literals")
@pytest.mark.parametrize(
    ("spelled", "literal"),
    [
        (r"D:\research\o'brien\lake.ducklake", "D:/research/o''brien/lake.ducklake"),
        (r"\\?\D:\research\lake.duckdb", "D:/research/lake.duckdb"),
        (r"\\?\UNC\server\share\lake.duckdb", "//server/share/lake.duckdb"),
    ],
)
def test_a_path_is_a_sql_literal_with_forward_slashes_and_quotes_doubled(spelled, literal):
    """A Windows path, an extended-length one in its ordinary spelling, reads with forward slashes
    and each quote doubled, so the literal attaches and neither ends early nor changes meaning."""
    assert sql_path(PureWindowsPath(spelled)) == literal


@pytest.mark.proves("data_layer.an_event_names_its_type_version")
def test_an_event_is_of_its_types_current_version_unless_it_names_another():
    """A new event's envelope names no version, the log writing its type's current one, or the
    version its writer names."""
    assert envelope("task.saved")["type_version"] is None
    assert envelope("task.requested", version=2)["type_version"] == 2


@pytest.mark.proves("data_layer.a_lake_session_bounds_its_read_ahead")
def test_a_lake_session_reads_ahead_no_scan_job():
    """A session over the lake turns DuckDB's read-ahead off: its default queue holds a Parquet
    file open per queued job, so a scan's descriptors grow with the lake's files."""
    run = []

    class Session:
        def execute(self, sql):
            run.append(sql)
            return self

        def complete(self):
            return None

    bound_reads(Session())
    assert run == ["SET read_ahead_depth = 0"]


@pytest.mark.proves("data_layer.local_parquet_reads_leave_no_engine_block_cache")
def test_a_local_parquet_reader_keeps_only_metadata_in_the_engine():
    statements = []

    class Session:
        def execute(self, statement):
            statements.append(statement)
            return self

        def complete(self):
            return None

    configure_read_cache(Session())
    assert statements == ["SET parquet_metadata_cache = true"]


@pytest.mark.proves("data_layer.extension_refusal_offers_the_installations_repair")
@pytest.mark.parametrize(
    ("kind", "repair"),
    [
        pytest.param("checkout", "uv sync --locked --extra data", id="a checkout"),
        pytest.param("uvx", "uvx launch again with --reinstall", id="a uvx run"),
        pytest.param("wheel", "uv tool install --reinstall", id="an installed release"),
    ],
)
def test_an_extension_that_cannot_load_names_its_installations_own_repair(kind, repair):
    """Only a checkout is told to run uv sync; a wheel or uvx user is offered their own way."""
    from alphalattice.foundation.data_layer.root import EXTENSION_REPAIR

    detail = EXTENSION_REPAIR.get(kind, "")
    assert repair in detail
    assert (kind == "checkout") == ("uv sync" in detail)


_ROWS = 125_000
"""Eight float64 columns of this many rows: about 8 MB, where a copy of the file stands a whole
file above what decoding the same bytes allocates for itself."""
_POOLS: list[Any] = []
"""Each measurement's proxy pool, kept for the process: Arrow buffers it allocated name it, and a
cache may free one after the test."""


type _Read = tuple[Path, Callable[[], Any]]
"""A body written under the test's root, and the read that decodes it."""


def _columns() -> dict[str, Any]:
    generator = np.random.default_rng(7)
    return {f"c{index}": generator.random(_ROWS) for index in range(8)}


def _array_read(root_path: Path, monkeypatch: pytest.MonkeyPatch, form: str) -> _Read:
    """An array kept under blobs/ (or staged beside its place, or carried in a copy), and its read
    by the door in `form`, against a log that holds its profile."""
    packed = form == "packed"
    array = (
        arrays.describe_packed(np.random.default_rng(7).bytes(8 << 20))
        if packed
        else arrays.describe(_columns())
    )
    target = root_path / "blobs" / array.artifact_id
    path = {
        "staged": target.with_name(f".{array.artifact_id}.1{arrays.STAGED}"),
        "carried": root_path / f"{blake3_filename(array.content_digest)}.parquet",
    }.get(form, target)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(array.body())
    if form == "staged":
        monkeypatch.setitem(arrays._unplaced, target, path)
    rows = [(array.artifact_id, "present", json.dumps(array.profile))]
    log = lambda _sql, _args: rows

    def packed() -> Any:
        """The packed read, with every batch reader it opens still held by something else."""
        held: list[Any] = []
        iter_batches = pq.ParquetFile.iter_batches

        def holding(self: pq.ParquetFile, *args: Any, **kwargs: Any) -> Any:
            held.append(iter_batches(self, *args, **kwargs))
            return held[-1]

        with monkeypatch.context() as patch:
            patch.setattr(pq.ParquetFile, "iter_batches", holding)
            return arrays.read_packed(root_path, log, array.content_digest)

    reads = {
        "packed": packed,
        "verified": lambda: arrays.verify(root_path, log, array.content_digest, array.artifact_id),
        "carried": lambda: arrays.read_file(path),
    }
    return path, reads.get(form, lambda: arrays.read_columns(root_path, log, array.content_digest))


def _legacy_column_file(tmp_path: Path, _monkeypatch: pytest.MonkeyPatch) -> _Read:
    path = tmp_path / "columns.parquet"
    pq.write_table(pa.table(_columns()), path, use_dictionary=False, compression="none")
    return path, lambda: arrays.read_column_file(path)


def _panel_part(tmp_path: Path, _monkeypatch: pytest.MonkeyPatch) -> _Read:
    content_hash = "a" * 64
    metadata = {
        b"alphalattice.snapshot_kind": b"FeaturePanelChunk",
        b"alphalattice.chunk_hash": content_hash.encode(),
    }
    path = tmp_path / "part.parquet"
    table = pa.table(_columns()).replace_schema_metadata(metadata)
    pq.write_table(table, path, use_dictionary=False, compression="none")
    return path, lambda: open_panel_chunk_file(path, content_hash).rows()


def _panel_closure(tmp_path: Path, _monkeypatch: pytest.MonkeyPatch) -> _Read:
    content_hash, kind = "b" * 64, "membership"
    path = tmp_path / "closure.parquet"
    body = encode_panel_closure(pa.table(_columns()), content_hash=content_hash, kind=kind)
    path.write_bytes(body)
    return path, lambda: read_panel_closure(
        path,
        content_hash=content_hash,
        kind=kind,
        digest=panel_closure_digest(body),
        byte_count=path.stat().st_size,
        row_count=_ROWS,
    )


def _alpha_part(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> _Read:
    """A child's staged Alpha part, kept by the Host through a door that takes its body."""
    payload = np.random.default_rng(7).bytes(8 << 20)
    path = tmp_path / "alpha-part-0"
    path.write_bytes(payload)
    parts = {("a" * 64, "layout"): (arrays.packed_digest(payload), path)}

    def kept(_content: str, _layout: str, body: Callable[[], Any], *, durable: bool) -> str:
        return arrays.packed_digest(body())

    monkeypatch.setattr(history_alpha_arrays, "keep_alpha_part", kept)
    monkeypatch.setattr(history_alpha_arrays, "flush", lambda: None)
    return path, lambda: history_alpha_arrays.keep_collected_alpha_parts(parts)


BODY_READS: dict[str, Callable[[Path, pytest.MonkeyPatch], _Read]] = {
    "an array in place": lambda root, patch: _array_read(root, patch, "columns"),
    "a packed lane": lambda root, patch: _array_read(root, patch, "packed"),
    "an array staged before its profile commits": lambda root, patch: _array_read(
        root, patch, "staged"
    ),
    "an array's full verification": lambda root, patch: _array_read(root, patch, "verified"),
    "a carried lane": lambda root, patch: _array_read(root, patch, "carried"),
    "a legacy column file": _legacy_column_file,
    "a Panel part": _panel_part,
    "a Panel closure": _panel_closure,
    "a collected Alpha part": _alpha_part,
}


def _held_bytes(result: Any) -> int:
    """What a read hands back: its own allocation, not a copy of the file."""
    if result is None:
        return 0
    if isinstance(result, dict):
        return sum(values.nbytes for values in result.values())
    return int(result.nbytes)


def _beyond_result(read: Callable[[], Any]) -> int:
    """The peak bytes a read held in the Arrow pool and the Python heap beyond its result."""
    default = pa.default_memory_pool()
    pool = pa.proxy_memory_pool(default)
    _POOLS.append(pool)
    pa.set_memory_pool(pool)
    tracemalloc.start()
    try:
        held = _held_bytes(read())
        python_peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
        pa.set_memory_pool(default)
    return pool.max_memory() + python_peak - held


def _decoding_alone(path: Path) -> int:
    """What decoding the body's bytes allocates when they are already in memory, on the calling
    thread as the reader decodes: a compressed body's pages, say (about a file's worth on macOS,
    where a pooled decode allocates far less); the read is held to this, not to a copy of the
    file. A body that is not Parquet decodes nothing."""
    loaded = pa.py_buffer(path.read_bytes())
    if loaded[:4].to_pybytes() != b"PAR1":
        return 0

    def decoded() -> Any:
        with pq.ParquetFile(pa.BufferReader(loaded)) as reader:
            return reader.read(use_threads=False)

    return _beyond_result(decoded)


@pytest.mark.proves("data_layer.a_body_is_read_from_one_mapping_released_after_it")
@pytest.mark.parametrize("kind", list(BODY_READS), ids=list(BODY_READS))
def test_a_body_is_decoded_from_its_mapping_with_no_copy_and_released_after_the_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    """requirement: each Data body read decodes from one mapping of its file, holding no copy of
    the file in the Arrow pool or the Python heap, and leaves the file free to replace and delete
    once it returns (Windows refuses both while a mapping is open)."""
    path, read = BODY_READS[kind](tmp_path, monkeypatch)
    size, decoding = path.stat().st_size, _decoding_alone(path)

    copied = _beyond_result(read) - decoding

    assert copied < size / 2, f"{kind} held {copied} bytes beyond decoding {size} bytes"
    replacement = tmp_path / "replacement"
    replacement.write_bytes(b"replaced")
    os.replace(replacement, path)
    path.unlink()
    assert not path.exists()


@pytest.mark.proves("data_layer.a_body_is_read_from_one_mapping_released_after_it")
@pytest.mark.parametrize(
    "ending", ["returns", "fails", "leaves its scan unfinished", "reads its scan to the end"]
)
def test_a_read_has_released_its_mapping_however_it_ends(tmp_path: Path, ending: str) -> None:
    """requirement: a body's read has unmapped its file however it ends: returning, failing
    with its error held, its scan left unfinished, or its scan read to the end, every time."""
    path, replacement = tmp_path / "body.parquet", tmp_path / "replacement"
    pq.write_table(pa.table({"value": np.arange(1000.0)}), path)
    if ending == "fails":
        written = path.read_bytes()
        path.write_bytes(written[:-12] + bytes(8) + written[-4:])  # a footer no reader opens
    held: Exception | None = None
    scan: Any = None
    try:
        with root.mapped_body(path) as body:
            if ending == "leaves its scan unfinished":
                scan = body.batches(columns=["value"], batch_size=100)
                assert next(scan).num_rows == 100
            elif ending != "reads its scan to the end":
                assert body.read().num_rows == 1000
        for _ in range(200 if ending == "reads its scan to the end" else 0):  # released at once
            with root.mapped_body(path) as body:
                assert (
                    sum(batch.num_rows for batch in body.batches(columns=["value"], batch_size=100))
                    == 1000
                )
    except (pa.ArrowException, OSError) as error:
        held = error

    assert (held is None) == (ending != "fails")
    if scan is not None:  # held past the read, and read again: refused by name
        with pytest.raises(ValueError, match=r"data_layer.scan_released"):
            next(scan)
    replacement.write_bytes(b"replaced")
    os.replace(replacement, path)
    assert path.read_bytes() == b"replaced"


@pytest.mark.proves("data_layer.a_body_is_read_from_one_mapping_released_after_it")
def test_a_filtered_scan_reads_only_the_row_groups_its_footer_allows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """requirement: a filtered scan of a body reads only the row groups whose footer statistics
    may hold a matching row, and yields exactly the matching rows, in order."""
    path = tmp_path / "body.parquet"
    days = np.repeat(np.arange(10, dtype=np.int32), 100)  # one row group a day
    pq.write_table(pa.table({"day": days, "value": np.arange(1000.0)}), path, row_group_size=100)
    asked: list[Any] = []
    iter_batches = pq.ParquetFile.iter_batches

    def recorded(reader: Any, *args: Any, **kwargs: Any) -> Any:
        asked.append(kwargs.get("row_groups"))
        return iter_batches(reader, *args, **kwargs)

    monkeypatch.setattr(pq.ParquetFile, "iter_batches", recorded)
    with root.mapped_body(path) as body:
        late = pa.compute.field("day") >= 7
        scanned = list(
            body.batches(columns=["value"], filter=late, filter_columns=["day"], batch_size=50)
        )

    assert asked == [[7, 8, 9]]
    assert pa.Table.from_batches(scanned).column("value").to_pylist() == list(
        np.arange(700.0, 1000.0)
    )


@pytest.mark.proves("data_layer.a_body_is_read_from_one_mapping_released_after_it")
def test_a_staged_body_is_placed_only_once_its_read_has_released_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """requirement: the batch that places a staged body waits for a read mapping it, so the
    rename (refused by Windows on a mapped file) never fails once the body's profile committed."""
    staged, _read = _array_read(tmp_path, monkeypatch, "staged")
    target = next(place for place, body in arrays._unplaced.items() if body == staged)
    waiting, placed = threading.Event(), threading.Event()
    loads = dis.get_instructions(arrays._settled)
    lock_line = next(step.positions.lineno for step in loads if step.argval == "_placing")

    def at_lock(frame: Any, event: str, _arg: Any) -> Any:  # the placing thread reaches its lock
        if event == "line" and frame.f_lineno == lock_line:
            waiting.set()
        return at_lock

    def place() -> None:
        sys.settrace(lambda frame, event, _a: at_lock if frame.f_code is settled else None)
        try:
            arrays._settled(target, staged, seal=arrays._artifact_seal(target.name), committed=True)
        finally:
            sys.settrace(None)
        placed.set()

    settled = arrays._settled.__code__
    placing = threading.Thread(target=place, daemon=True)
    with arrays._current_body(target) as body:
        assert arrays._placing.locked(), "a staged body was mapped outside the placement lock"
        placing.start()
        assert waiting.wait(30), "the placement never reached its lock"
        assert not placed.is_set() and staged.exists() and not target.exists()
        assert body.read().num_rows == _ROWS
    placing.join(30)

    assert placed.is_set() and target.is_file() and not staged.exists()


@pytest.mark.proves("data_layer.a_log_made_twice_at_once_stands_once")
@pytest.mark.parametrize("links", [True, False], ids=["links", "a-volume-without-links"])
def test_of_two_starts_that_make_a_log_the_first_ones_stands(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, links: bool
) -> None:
    """Two questions may start a new folder's Host at once: the second finds the first's log and
    never puts its own over it, on a volume without links too."""

    def refused(partial: Path, path: Path) -> None:
        raise OSError("this volume has no links")

    if not links:
        monkeypatch.setattr(root.os, "link", refused)
    log, made = tmp_path / "log.sqlite", []
    for start in (b"the first", b"the second"):
        partial = tmp_path / "log.partial"
        partial.write_bytes(start)
        made.append(root._first_in_place(partial, log))

    assert made == [True, False]
    assert (log.read_bytes(), [*tmp_path.iterdir()]) == (b"the first", [log])


@pytest.mark.proves("data_layer.a_log_made_twice_at_once_stands_once")
def test_a_start_that_meets_another_making_the_log_is_refused_by_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without links only one start at a time may look and publish; the next start finds a log."""

    def refused(partial: Path, path: Path) -> None:
        raise OSError("this volume has no links")

    monkeypatch.setattr(root.os, "link", refused)
    log, partial = tmp_path / "log.sqlite", tmp_path / "log.partial"
    partial.write_bytes(b"the second")
    with (tmp_path / ".log.sqlite.making").open("a+b", buffering=0) as other:
        storage.lock_byte(other)
        with pytest.raises(DataError) as told:
            root._first_in_place(partial, log)

    assert told.value.failure.code == "data_layer.host_running"
    assert not log.exists() and not partial.exists()
