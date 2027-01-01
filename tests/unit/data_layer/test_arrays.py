"""The array door's decisions, without a log: what names an array, how its body reads back against
its profile, and what start does with a staged body."""

from __future__ import annotations

import json
import os
import struct
import threading
import zipfile
from collections.abc import Callable, Iterator
from contextlib import nullcontext
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import Mock
from uuid import uuid4

import numpy as np
import pandas  # noqa: F401  # Arrow's NumPy conversion loads it: at collection, not in a test
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from blake3 import blake3

from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.domain_contracts import bounded_memo
from alphalattice.capabilities.domain_contracts.domain.errors import WorkspaceConflictError
from alphalattice.foundation.data_layer import array_archive, arrays
from alphalattice.kernel import files
from alphalattice.kernel.identity import blake3_digest, blake3_filename, file_facts
from alphalattice.kernel.identity.file_facts import FileDigestTrust, TrustEntry, file_stamp

TEST_SOURCE = "src/alphalattice/foundation/data_layer/arrays.py"
NAN = np.frombuffer(struct.pack("<Q", 0x7FF8000000000123), dtype="<f8")[0]  # a NaN with a payload
KINDS: dict[str, dict[str, Any]] = {
    "float64 NaN payload, -0": {"value": np.array([1.0, -0.0, NAN, np.inf])},
    "float32": {"value": np.array([-0.0, 2.5], dtype="<f4")},
    "int64": {"value": np.array([-(2**62), 7], dtype="<i8")},
    "int32": {"value": np.array([3, -1], dtype="<i4")},
    "bool": {"value": np.array([True, False, True])},
    "three columns of one 2-D shape": {
        "scores": np.array([[0.5, -0.0], [NAN, 1.0]]),
        "returns": np.array([[0.1, 0.2], [0.3, 0.4]]),
        "eligible": np.array([[True, False], [True, True]]),
    },
}


def _kept(root: Path, array: arrays.Described) -> tuple[Path, arrays.Read]:
    """The array's body under `root`'s blobs/, and a log that holds its profile."""
    path = root / "blobs" / array.artifact_id
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(array.body())
    rows = [(array.artifact_id, "present", json.dumps(array.profile))]
    return path, lambda _sql, _args: rows


def _packed(columns: dict[str, Any]) -> bytes:
    return b"".join(np.ascontiguousarray(values).tobytes() for values in columns.values())


@pytest.mark.proves("data_layer.array_door_keeps_every_lane_kind_bit_exact")
@pytest.mark.parametrize("kind", list(KINDS), ids=list(KINDS))
def test_every_lane_kind_reads_back_bit_exact(tmp_path: Path, kind: str) -> None:
    """Columns keep their dtype and bits, NaN payloads and signed zeros included, under the digest
    a document cites, read back flat as columns and whole as packed bytes, a read-only view; the
    body written to its file is the body made in memory."""
    columns = KINDS[kind]
    array = arrays.describe(columns)
    packed = _packed(columns)
    assert array.content_digest == "blake3:" + blake3(packed).hexdigest()
    path, read = _kept(tmp_path, array)
    written = tmp_path / "written"
    assert array.write(written) == path.stat().st_size
    assert written.read_bytes() == path.read_bytes()
    back = arrays.read_columns(tmp_path, read, array.content_digest)
    assert {name: (v.dtype.str, v.tobytes()) for name, v in back.items()} == {
        name: (v.dtype.str, v.tobytes()) for name, v in columns.items()
    }
    view = arrays.read_packed(tmp_path, read, array.content_digest)
    assert view == packed and view.readonly
    with pytest.raises(DataError) as refused:
        arrays.read_packed(tmp_path, read, array.content_digest, packed_only=True)
    assert refused.value.failure.code == "data_layer.array_profile_mismatch"


@pytest.mark.proves("data_layer.array_door_keeps_every_lane_kind_bit_exact")
def test_a_legacy_packed_lane_reads_back_as_its_bytes_alone(tmp_path: Path) -> None:
    """A lane known only by its packed bytes reads back as those bytes, never as columns."""
    array = arrays.describe_packed(memoryview(b"\x00\x01legacy lane"))
    path, read = _kept(tmp_path, array)
    written = tmp_path / "written"
    assert array.write(written) == path.stat().st_size
    assert written.read_bytes() == path.read_bytes()
    view = arrays.read_packed(tmp_path, read, array.content_digest)
    assert view == b"\x00\x01legacy lane" and view.readonly
    assert (
        arrays.read_packed(tmp_path, read, array.content_digest, packed_only=True)
        == b"\x00\x01legacy lane"
    )
    with pytest.raises(DataError) as refused:
        arrays.read_columns(tmp_path, read, array.content_digest)
    assert refused.value.failure.code == "data_layer.array_profile_mismatch"


@pytest.mark.proves("data_layer.array_door_keeps_every_lane_kind_bit_exact")
@pytest.mark.parametrize("form", ["numpy", "stable"])
def test_npz_lanes_keep_their_wire_and_decode_to_immutable_arrays(form: str) -> None:
    """Each NPZ writer matches its existing wire and decodes its columns without changing bits."""
    columns = {"values": np.array([1.5, -0.0]), "eligible": np.array([True, False])}
    legacy = BytesIO()
    if form == "numpy":
        np.savez(legacy, **columns)
        wire = arrays.npz_bytes(columns)
    else:
        with zipfile.ZipFile(legacy, "w", zipfile.ZIP_STORED) as archive:
            for name, values in columns.items():
                member = BytesIO()
                np.save(member, values, allow_pickle=False)
                archive.writestr(zipfile.ZipInfo(f"{name}.npy"), member.getvalue())
        wire = arrays.stable_npz_bytes(columns)

    assert wire == legacy.getvalue()
    with zipfile.ZipFile(BytesIO(wire)) as archive:
        decoded = [
            (member, array_archive.immutable_npy_array(archive.read(member)))
            for member in archive.namelist()
        ]
    assert [
        (name, values.dtype, values.tobytes(), values.flags.writeable) for name, values in decoded
    ] == [
        (f"{name}.npy", values.dtype, values.tobytes(), False) for name, values in columns.items()
    ]


@pytest.mark.proves("data_layer.array_door_keeps_every_lane_kind_bit_exact")
def test_a_proved_npz_snapshot_names_the_files_stamp_and_bytes(tmp_path: Path) -> None:
    """Proving a file returns its unchanged bytes and stamp only for the right digest."""
    path = tmp_path / "lane.npz"
    wire = arrays.npz_bytes({"value": np.array([1.5, -0.0])})
    path.write_bytes(wire)

    assert arrays.proved_array_snapshot(path, blake3_digest(wire)) == (file_stamp(path), wire)
    assert arrays.proved_array_bytes(path, blake3_digest(b"a different body")) is None
    assert path.read_bytes() == wire


@pytest.mark.proves("data_layer.array_door_refuses_a_wrong_dtype_or_shape_by_name")
def test_equal_bytes_of_another_dtype_or_shape_are_another_array() -> None:
    """One digest, three arrays: the artifact_id binds the dtype and shape with the bytes."""
    lane = np.array([1.0, 2.0, 3.0, 4.0])
    forms = (lane, lane.view("<i8"), lane.reshape(2, 2))
    named = [arrays.describe({"value": values}) for values in forms]
    assert len({array.content_digest for array in named}) == 1
    assert len({array.artifact_id for array in named}) == 3


def _rewrite(path: Path, values: np.ndarray, shape: list[int]) -> None:
    table = pa.table({"value": values}).replace_schema_metadata({"shape": json.dumps(shape)})
    pq.write_table(table, path, use_dictionary=False)


@pytest.mark.proves("data_layer.array_door_refuses_a_wrong_dtype_or_shape_by_name")
@pytest.mark.parametrize(
    ("change", "code"),
    [
        pytest.param(
            lambda path, lane: _rewrite(path, lane.view("<i8"), [4]),
            "data_layer.array_profile_mismatch",
            id="the same bytes as another dtype",
        ),
        pytest.param(
            lambda path, lane: _rewrite(path, lane, [2, 2]),
            "data_layer.array_profile_mismatch",
            id="another shape",
        ),
        pytest.param(
            lambda path, lane: _rewrite(path, lane + 1.0, [4]),
            "data_layer.array_tampered",
            id="other values",
        ),
        pytest.param(
            lambda path, _lane: path.write_bytes(b"not parquet"),
            "data_layer.array_tampered",
            id="a body that does not decode",
        ),
        pytest.param(lambda path, _lane: path.unlink(), "data_layer.array_missing", id="no body"),
    ],
)
def test_a_body_that_is_not_its_profile_is_refused_by_name(
    tmp_path: Path, change: Any, code: str
) -> None:
    """A read checks the body's columns, dtype and shape against its profile and proves its bytes;
    whatever differs is refused by its own name."""
    lane = np.array([1.0, 2.0, 3.0, 4.0])
    array = arrays.describe({"value": lane})
    path, read = _kept(tmp_path, array)
    change(path, lane)
    with pytest.raises(DataError) as refused:
        arrays.read_columns(tmp_path, read, array.content_digest)
    assert refused.value.failure.code == code


@pytest.mark.proves("data_layer.array_door_refuses_a_wrong_dtype_or_shape_by_name")
def test_a_profile_naming_another_arrays_body_under_the_asked_digest_is_refused(
    tmp_path: Path,
) -> None:
    """The proof binds the digest a read asks for: a profile that maps it to another, whole array's
    body and id is refused, never answered with that array's bytes."""
    asked = arrays.describe({"value": np.array([1.0, 2.0])})
    other = arrays.describe({"value": np.array([3.0, 4.0])})
    _path, read = _kept(tmp_path, other)
    with pytest.raises(DataError) as refused:
        arrays.read_packed(tmp_path, read, asked.content_digest)
    assert refused.value.failure.code == "data_layer.array_tampered"


@pytest.mark.proves("data_layer.array_door_refuses_a_wrong_dtype_or_shape_by_name")
@pytest.mark.parametrize("suffix", [".parquet", ".bin"], ids=["a table", "legacy packed bytes"])
def test_a_lane_file_read_in_place_proves_its_name(tmp_path: Path, suffix: str) -> None:
    """A carried lane file reads back under its name and is refused once its bytes change."""
    lane = np.array([1.0, -0.0])
    array = arrays.describe({"value": lane})
    path = tmp_path / f"{blake3_filename(array.content_digest)}{suffix}"
    path.write_bytes(lane.tobytes() if suffix == ".bin" else array.body())
    found = arrays.read_file(path)
    assert (found if isinstance(found, bytes) else found["value"].tobytes()) == lane.tobytes()
    if suffix == ".bin":
        path.write_bytes((lane + 1.0).tobytes())
    else:
        _rewrite(path, lane + 1.0, [2])
    with pytest.raises(DataError) as refused:
        arrays.read_file(path)
    assert refused.value.failure.code == "data_layer.array_tampered"


@pytest.mark.proves("data_layer.a_parquet_file_is_read_from_the_mapping_that_proves_its_seal")
def test_a_parquet_file_reads_back_from_the_mapping_that_proves_its_seal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """requirement: a Parquet file Data writes has the bytes pandas wrote before, and reads back
    whole or projected from the open file that proves its seal, refused once a byte changes."""

    def sealed(path: Path, write: Any) -> str:  # the trust door's writer, without its record
        with path.open("wb") as out:
            write(out)
        return blake3_digest(path.read_bytes())

    monkeypatch.setattr(arrays, "write_sealed_file", sealed)
    monkeypatch.setattr(
        arrays, "verified_file_digest", lambda p, **_: blake3_digest(p.read_bytes())
    )
    frame, earlier, path = (
        pa.table({"id": ["A", "B"], "value": [1.5, None]}).to_pandas(),
        BytesIO(),
        tmp_path / "v",
    )
    frame.to_parquet(earlier, index=False, compression="zstd")
    rows = pa.Table.from_pandas(frame, preserve_index=False)
    seal = arrays.write_parquet_file(path, rows)
    assert path.read_bytes() == earlier.getvalue() == arrays.parquet_bytes(rows)
    assert seal == blake3_digest(path.read_bytes())
    assert arrays.read_parquet_file(path, seal).equals(arrays.parquet_table(earlier.getvalue()))
    assert arrays.read_parquet_file(path, columns=["value"]).equals(rows.select(["value"]))
    pq.write_table(rows.set_column(1, "value", pa.array([2.5, None])), path, compression="zstd")
    with pytest.raises(DataError) as refused:
        arrays.read_parquet_file(path, seal)
    assert refused.value.failure.code == "data_layer.array_tampered"


@pytest.mark.proves("data_layer.array_start_places_only_a_committed_staged_body")
def test_a_body_its_capacity_refuses_leaves_nothing_staged(tmp_path: Path) -> None:
    """requirement: a body's exact size is admitted before any of it is written, so a capacity
    refusal stages nothing, charges no disk and records no profile."""
    (tmp_path / "blobs").mkdir()
    payload = b"\x00\x01a lane its budget refuses"
    admitted: list[tuple[int, list[Path]]] = []

    def refuse(size: int) -> None:
        admitted.append((size, list((tmp_path / "blobs").iterdir())))
        raise DataError("over budget", code="storage.managed_capacity_exceeded")

    class Log:
        def read(self, _sql: str, _args: tuple[Any, ...]) -> list[Any]:
            return []

        def record(self, *_args: Any, **_kwargs: Any) -> None:
            raise AssertionError("a refused body records no profile")

    with pytest.raises(DataError, match="over budget"):
        arrays.keep_packed(
            tmp_path, cast(Any, Log()), payload, workspace=None, capacity=refuse, use="score"
        )
    assert admitted == [(len(arrays.describe_packed(payload).body()), [])]
    assert list((tmp_path / "blobs").iterdir()) == []


@pytest.mark.proves("data_layer.array_start_places_only_a_committed_staged_body")
@pytest.mark.parametrize(
    ("kind", "committed"),
    [
        pytest.param(arrays.TYPE, False, id="array not committed"),
        pytest.param(arrays.TYPE, True, id="array committed"),
        pytest.param("research_input", True, id="UUID-named input committed"),
    ],
)
def test_start_places_a_staged_body_only_when_its_profile_committed(
    tmp_path: Path, kind: str, committed: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A body a crash left staged goes into place when the log holds its profile, and is handed
    to the collector when it does not. A placed input's content digest is recorded with the
    file-trust port; an array is sealed only by its first read's proof."""
    sealed: list[tuple[str, str]] = []
    monkeypatch.setattr(
        arrays, "record_sealed", lambda path, digest: sealed.append((path.name, digest))
    )
    array = arrays.describe_packed(b"staged body") if kind == arrays.TYPE else None
    artifact = array.artifact_id if array is not None else str(uuid4())
    staged = tmp_path / "blobs" / f".{artifact}.4242{arrays.STAGED}"
    staged.parent.mkdir()
    payload = array.body() if array is not None else b"staged body"
    staged.write_bytes(payload)
    digest = array.content_digest if array is not None else blake3_digest(payload)
    collected: list[str] = []

    def read(_sql, args):
        if not committed:
            return []
        if args == (artifact,):
            return [("present", digest, kind)]
        assert array is not None
        return [(artifact, "present", json.dumps(array.profile))]

    def collect(handle: str) -> bool:
        collected.append(handle)
        (tmp_path / handle).unlink()
        return True

    report = arrays.settle(tmp_path, read, collect)
    handle = f"blobs/{artifact}" if committed else f"blobs/{staged.name}"
    assert report == {
        "placed": [handle] if committed else [],
        "collected": [] if committed else [handle],
        "waiting": [],
    }
    left = [path.name for path in staged.parent.iterdir()]
    assert left == ([artifact] if committed else [])
    assert sealed == ([(artifact, digest)] if committed and kind != arrays.TYPE else [])
    if committed:
        assert (tmp_path / handle).read_bytes() == payload


class _Record:
    """The trust record's store, as its composer keeps it across a process's restart."""

    def __init__(self) -> None:
        self.entries: dict[str, TrustEntry] = {}

    def place(self, path: Path) -> tuple[dict[str, TrustEntry], str]:
        return self.entries, str(path)

    def kept(self, path: Path, key: str, entry: TrustEntry) -> None:
        """Kept already: `entries` is the record."""


class _Center:
    """The kernel's trust record bound as the composer binds it, on a driven clock: a writer's
    seal is kept, and a read asks it before reading the bytes."""

    def __init__(self, record: _Record, now: int = 0) -> None:
        self.record, self.now = record, now
        self.ticks: Iterator[int] = iter(())  # readings the clock gives before `now`
        self.trust = FileDigestTrust(
            store=record,
            lock=threading.Lock(),
            span=lambda _kind, _name: nullcontext(),
            time_ns=lambda: next(self.ticks, self.now),
            trusting=lambda: True,
        )
        file_facts.bind_sealed(self.trust.sealed, self.read)

    def read(self, path: Path, digest: str, handle: Any) -> file_facts.SealRead:
        return self.trust.seal_read(path, digest, handle)

    def settle(self, path: Path) -> None:
        """Past the racy tick of `path`'s newest clock, without waiting."""
        self.now = max(self.now, max(file_stamp(path)[-2:]) + 10**10)


@pytest.fixture
def center() -> Any:
    """A trust record bound for the test, the composer's binding restored after it."""
    sealed, reads = list(file_facts._SEALED), list(file_facts._READS)
    yield _Center(_Record())
    file_facts._SEALED[:], file_facts._READS[:] = sealed, reads


def _counted_proofs(monkeypatch: pytest.MonkeyPatch) -> list[bool]:
    """Each proof of a body's bytes by its artifact_id: the one BLAKE3 of the bytes it takes (a
    read takes no other)."""
    proofs: list[bool] = []

    def observe(hasher: Callable[..., Any]) -> Callable[..., Any]:
        def counted(*args: Any, **kwargs: Any) -> Any:
            proofs.append(True)
            return hasher(*args, **kwargs)

        return counted

    monkeypatch.setattr(arrays, "integrity_blake3", observe(arrays.integrity_blake3))
    monkeypatch.setattr(bounded_memo, "blake3_digest", observe(bounded_memo.blake3_digest))
    monkeypatch.setattr(bounded_memo, "identity_blake3", observe(bounded_memo.identity_blake3))
    return proofs


def _rewritten_while_read(monkeypatch: pytest.MonkeyPatch, path: Path, center: _Center) -> None:
    """The door's first read rewrites the body with its own bytes under a new stamp, settled,
    after the door read them and before it looks at the stamp again."""
    opened, rewrites = pq.ParquetFile, [True]

    class Rewritten:
        def __init__(self, source: Any, **options: Any) -> None:
            self.reader = opened(source, **options)

        def read(self, **options: Any) -> Any:
            table = self.reader.read(**options)
            if rewrites:
                rewrites.pop()
                _rewritten(path, path.read_bytes(), mapped=True)
                center.settle(path)
            return table

        def close(self) -> None:
            self.reader.close()

    monkeypatch.setattr(arrays.pq, "ParquetFile", Rewritten)


def _rewritten(path: Path, body: bytes, *, mapped: bool = False) -> None:
    """`body` written in place, its stamp moved past the last one: a rewrite inside one clock
    tick keeps the file's mtime on Windows, and a case tests a stamp change, not the clock. A
    body read through its mapping is written over its bytes (`mapped`), since Windows refuses
    to truncate a mapped file."""
    before = path.stat().st_mtime_ns
    if mapped:
        with path.open("r+b") as stream:
            stream.write(body)
    else:
        path.write_bytes(body)
    os.utime(path, ns=(before, before + 10**9))


def _changed(path: Path, center: _Center) -> None:
    """The body rewritten in place with other values of its shape, under a new stamp."""
    scores = np.array([[9.0, 9.0], [9.0, 9.0]])
    with pq.ParquetFile(path) as source:
        table = source.read()
    sink = pa.BufferOutputStream()
    pq.write_table(
        table.set_column(0, "scores", pa.array(scores.reshape(-1))), sink, use_dictionary=False
    )
    _rewritten(path, sink.getvalue().to_pybytes())
    center.settle(path)


FORMS = {
    "a fresh write then reads: proved while its stamp is inside the racy tick": ("fresh", 3, None),
    "a read after a restart: the writer's seal holds, no proof": ("restart", 0, None),
    "a stamp change, the same bytes: proved once, then trusted under its new stamp": (
        "stamp",
        1,
        None,
    ),
    "no seal (an older writer's): recorded by its first proof past the racy tick": (
        "unsealed",
        2,
        None,
    ),
    "a body changed under a new stamp: proved and refused": (
        "changed",
        1,
        "data_layer.array_tampered",
    ),
    "a torn body: refused before any proof": ("torn", 0, "data_layer.array_tampered"),
    "a body rewritten while it is read: proved, then trusted after a read under one stamp": (
        "observed",
        2,
        None,
    ),
    "a recovered body rewritten with other values: refused after a restart": (
        "placed",
        1,
        "data_layer.array_tampered",
    ),
    "an older release's seal over other values of its shape: proved and refused": (
        "legacy",
        1,
        "data_layer.array_tampered",
    ),
    "no record bound: every read proves": ("unbound", 3, None),
    "a fresh write whose clock crosses the racy tick during its first seal read: marked, then "
    "trusted": ("crossing", 1, None),
}
FORCED = {"fresh": 3, "crossing": 1}
"""The proofs the writer's seal would have spared but for the racy tick, each under its census
mark: a fresh write's three reads. An unsealed body's proof is its read's own on either side of
the tick, as every other form's is."""


@pytest.mark.proves("data_layer.array_body_proved_once_through_the_center")
@pytest.mark.parametrize("name", list(FORMS), ids=list(FORMS))
def test_a_sealed_body_is_proved_once_while_its_stamp_holds(
    tmp_path: Path, center: _Center, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    """requirement: a sealed body is trusted only while its settled stamp holds across the read,
    else proved (under the census mark when only the racy tick refused its seal) and other values
    refused."""
    form, proofs, code = FORMS[name]
    columns = KINDS["three columns of one 2-D shape"]
    array = arrays.describe(columns)
    path, read = _kept(tmp_path, array)
    if form == "legacy":
        _changed(path, center)  # other values of its shape, which no proof sealed
    elif form not in ("unsealed", "placed"):
        file_facts.record_sealed(path, arrays._artifact_seal(array.artifact_id))
    if form == "placed":
        path.replace(path.with_name(f".{array.artifact_id}.4242{arrays.STAGED}"))

        def recovery_read(sql, args):
            if args == (array.artifact_id,):
                return [("present", array.content_digest, arrays.TYPE)]
            return read(sql, args)

        arrays.settle(tmp_path, recovery_read, lambda _handle: False)
        _changed(path, center)
    if form == "legacy":
        file_facts.record_sealed(path, f"blake3:{array.artifact_id}")  # its seal's old form
    if form == "crossing":  # the clock reads inside the tick once, then past it for good
        center.ticks = iter([center.now])
    if form not in ("fresh", "unsealed"):
        center.settle(path)
    if form in ("restart", "placed"):
        center = _Center(center.record, center.now)  # the next process, its record kept
    if form == "stamp":
        _rewritten(path, path.read_bytes())
        center.settle(path)
    if form == "changed":
        _changed(path, center)
    if form == "torn":
        path.write_bytes(path.read_bytes()[: path.stat().st_size // 2])
        center.settle(path)
    if form == "unbound":
        file_facts._READS[:] = []
    if form == "observed":
        _rewritten_while_read(monkeypatch, path, center)
    counted = _counted_proofs(monkeypatch)
    marks: list[tuple[str, str]] = []

    def marked(kind: str, name: str) -> Any:
        marks.append((kind, name))
        return nullcontext()

    monkeypatch.setattr(arrays, "span", marked)
    for index in range(3):
        if code is not None:
            with pytest.raises(DataError) as refused:
                arrays.read_packed(tmp_path, read, array.content_digest)
            assert refused.value.failure.code == code
            break
        assert arrays.read_packed(tmp_path, read, array.content_digest) == _packed(columns)
        if form == "unsealed" and index == 0:
            center.settle(path)
    assert len(counted) == proofs
    assert [mark for mark in marks if mark[0] == "verify"] == [
        ("verify", "file_stamp_unsettled")
    ] * FORCED.get(form, 0)


@pytest.mark.proves("data_layer.array_body_proved_once_through_the_center")
def test_published_array_keeps_its_writer_proof_until_the_body_changes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The writer's scoped proof covers a fresh readback only while its exact stamp holds."""
    (tmp_path / "blobs").mkdir()
    from alphalattice.control.workspace_runtime import verified_facts as facts

    monkeypatch.setattr(facts, "wall_time_ns", lambda: 0)
    payload = b"daily packed"
    other = arrays.describe_packed(b"other packed").body().tobytes()

    class Log:
        row: tuple[str, str, str] | None = None
        unit = staticmethod(nullcontext)

        def read(self, sql: str, _args: tuple[Any, ...]) -> list[Any]:
            if "FROM definition_current" in sql:
                return [(1,)]
            return [] if self.row is None else [self.row]

        def record(self, _event, subject, attrs, *, workspace, committed) -> None:
            assert workspace is None
            self.row = (subject[1], "present", json.dumps(attrs["shape"]))
            committed(True)

    monkeypatch.setattr(arrays, "registered", lambda *_named: None)
    log = Log()
    counted = _counted_proofs(monkeypatch)
    with facts.verified_file_scope():
        digest = arrays.keep_packed(
            tmp_path, cast(Any, log), payload, workspace=None, durable=False, use="score"
        )
        assert arrays.read_packed(tmp_path, log.read, digest) == payload
        assert len(counted) == 1
        with facts.full_content_proof():
            assert arrays.read_packed(tmp_path, log.read, digest) == payload
        assert len(counted) == 2
        assert log.row is not None
        path = tmp_path / "blobs" / log.row[0]
        _rewritten(path, other)
        with pytest.raises(DataError) as refused:
            arrays.read_packed(tmp_path, log.read, digest)
        assert refused.value.failure.code == "data_layer.array_tampered"
        assert len(counted) == 3


@pytest.mark.proves("data_layer.array_body_proved_once_through_the_center")
@pytest.mark.parametrize("settles", [False, True], ids=["same-tick", "crosses-tick"])
def test_a_recent_packed_body_reuses_its_decode_only_for_the_same_bytes(
    tmp_path: Path, center: _Center, monkeypatch: pytest.MonkeyPatch, settles: bool
) -> None:
    """Reuse a proved packed decode and refuse other bytes under the same observed stamp."""
    payload = b"packed input"
    array = arrays.describe_packed(payload)
    replacement = arrays.describe_packed(b"other input!").body().tobytes()
    path, read = _kept(tmp_path, array)
    file_facts.record_sealed(path, arrays._artifact_seal(array.artifact_id))
    with path.open("rb") as handle:
        original_stamp = file_facts.handle_stamp(handle)
    clock = max(original_stamp[-2:]) + 10**9
    center.now = clock
    monkeypatch.setattr(
        arrays.spawn, "tree_memory", lambda _kind: SimpleNamespace(budget_bytes=2**20)
    )
    memo = arrays.DecodedArrayBodies()
    monkeypatch.setattr(arrays, "decoded_array_bodies", lambda _root, _create: memo)
    monkeypatch.setattr(file_facts, "handle_stamp", lambda _handle: original_stamp)
    decodes: list[str] = []

    def observe_decode(kind: str, detail: str) -> Any:
        if (kind, detail) == ("serialize", "parquet_decode"):
            decodes.append(detail)
        return nullcontext()

    monkeypatch.setattr(arrays, "span", observe_decode)
    assert arrays.read_packed(tmp_path, read, array.content_digest) == payload
    if settles:
        center.settle(path)
    assert arrays.read_packed(tmp_path, read, array.content_digest) == payload
    unchanged_decodes = len(decodes)

    center.now = clock
    _rewritten(path, replacement)
    with pytest.raises(DataError) as refused:
        arrays.read_packed(tmp_path, read, array.content_digest)
    assert refused.value.failure.code == "data_layer.array_tampered"
    assert unchanged_decodes == 1


@pytest.mark.proves("data_layer.a_staged_body_is_placed_or_refused_by_its_cause")
@pytest.mark.parametrize("held", [1, 2], ids=["held at one open", "held at the proof's open"])
@pytest.mark.parametrize("use", [arrays.read_packed, arrays.verify], ids=["read", "verify"])
def test_a_staged_body_is_placed_by_its_next_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, use: Any, held: int
) -> None:
    """The next read that misses a staged body places it, once a scanner lets its file go."""
    array = arrays.describe_packed(b"one packed part")
    path, read = _kept(tmp_path, array)
    staged = path.rename(arrays._staged(path))
    opened, opens = Path.open, iter(range(1, 9))

    def scanned(self: Path, *args: Any, **kwargs: Any) -> Any:
        if self == staged and next(opens) == held:
            raise PermissionError("held")
        return opened(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", scanned)
    monkeypatch.setattr(files, "pause", lambda _seconds: None)
    use(tmp_path, read, array.content_digest, *([path.name] if use is arrays.verify else []))
    assert [found.name for found in path.parent.iterdir()] == [path.name]


@pytest.mark.proves("data_layer.a_staged_body_is_placed_or_refused_by_its_cause")
@pytest.mark.parametrize(
    ("staged", "code", "waits"),
    [
        pytest.param(b"one packed part", "catalog.replace_blocked", True, id="held past its bound"),
        pytest.param(b"one packed pard", "data_layer.array_tampered", False, id="another body"),
        pytest.param(None, "data_layer.array_missing", False, id="nothing staged"),
    ],
)
def test_a_staged_body_not_placed_is_refused_by_its_cause(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, staged: bytes | None, code: str, waits: bool
) -> None:
    """A held file, proved once, is waited for within ten seconds; an unnamed body stays out."""
    array = arrays.describe_packed(b"one packed part")
    path, read = _kept(tmp_path, array)
    path.unlink()
    if staged is not None:
        arrays._staged(path).write_bytes(arrays.describe_packed(staged).body())
    waited: list[float] = []
    proofs, tries = _counted_proofs(monkeypatch), Mock(side_effect=PermissionError("held"))
    monkeypatch.setattr(files, "pause", waited.append)
    monkeypatch.setattr(files.time, "monotonic", lambda: sum(waited) + tries.call_count / 8)
    if waits:  # each refused replace takes an eighth of a second itself
        monkeypatch.setattr(os, "replace", tries)
    with pytest.raises((DataError, WorkspaceConflictError)) as refused:
        arrays.read_packed(tmp_path, read, array.content_digest)
    assert refused.value.failure.code == code and not path.exists()
    assert 8 < files.time.monotonic() <= 11 if waits else not waited  # the last try included
    assert len(proofs) == (staged is not None)
