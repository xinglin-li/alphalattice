"""The array door: an array with no coordinates, kept once per machine through StorePort.

A lane is named by the digest sealed documents cite (`content_digest`): BLAKE3 over its columns'
C-order bytes, in order, as ContentAddressedStore named it. Its body is one Parquet table under
blobs/<artifact_id>, each column flat and plain-encoded (never a dictionary, so every value's bits
stay, NaN payloads and signed zeros included), the shape in its metadata: the form the old store
wrote, so a cited digest holds. A legacy lane known only by its packed bytes is a `packed` array:
one binary value. Its profile is a row of the log's artifact table, type `array`: the kind, shape
and each column's dtype in `shape`, storage blob, the cited digest in `content_digest`. Its
artifact_id is the BLAKE3 of FORM, that profile, the cited digest and the BLAKE3 of the bytes,
the digest computed over the same bytes: equal bytes of another dtype or shape are another
array, and an id names the digest its bytes were kept under. A workspace that keeps a lane
holds it by one live_ref (`artifact.held`).

Write order. The body is written beside its place (blobs/.<artifact_id>.<pid>.staging), then its
profile is recorded (`artifact.produced`, carrying the writing workspace's hold), then, once the
profile has committed, the body is renamed into place (the event's `committed` action). So no body
is in place without a committed profile, and a crash leaves at most a staged body: StorePort's
start moves it into place when its profile was committed and deletes it when not (`settle`).
Until its batch commits, the writing process reads the body where it is staged. A body is read
across processes only by a digest a document cites, and its writer commits the profiles before it
writes the document (`durable=False` defers that commit to it), so no document names a lane a
crash could lose.

A workspace that opens on another data root (a copy, a restored backup) carries its lanes in the
old form (`carry`); the Host that opens it moves them onto its own log (`import_carried`).

Every read checks the profile (kind, shape, dtype) against the body and proves the bytes by the
artifact_id: recomputed over the profile, the digest the read asks for and the body's bytes, it
must equal the profile's. A wrong dtype or shape, a changed body, or a profile that names another
array's body under the asked digest is refused by name. The proof is taken once: a body its writer
placed and sealed (`record_sealed`) is trusted while the trust record holds that seal for its
file, the file's stamp unchanged across the read (`seal_read`). The publishing scope can use the
writer's exact stamp before it settles. A changed stamp, no record, a body still staged, or a
full proof (LAWS.md EV2) proves it again, and `verify` always does. A read that proves a body under
such a stamp records the seal, so a body its writer
did not seal is proved once, then trusted in every process. The seal is a form no earlier release
recorded (`SEAL_FORM`): a body a start placed from staging is never sealed unproved, and an older
release's entry, which such a placement may have written, is not taken. A lane file read in
place (`read_file`) is proved by its SHA-256 against its name.
"""

from __future__ import annotations

import base64
import inspect
import json
import marshal
import os
import threading
import zipfile
from collections.abc import Callable, Collection, Generator, Iterator, Mapping, Sequence
from contextlib import AbstractContextManager, ExitStack, closing, contextmanager, nullcontext
from dataclasses import asdict, dataclass
from functools import partial
from io import BytesIO
from pathlib import Path
from types import CodeType
from typing import Any, BinaryIO, Final, cast

import numpy as np
import numpy.typing as npt
import pyarrow as pa
import pyarrow.parquet as pq

from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.domain_contracts import spawn
from alphalattice.capabilities.domain_contracts.bounded_memo import BoundedMemo, stage_blake3_digest
from alphalattice.capabilities.domain_contracts.environment import recorded_environment
from alphalattice.capabilities.domain_contracts.persistence import (
    ReplaceBlockedConflict,
    retry_held,
)
from alphalattice.capabilities.domain_contracts.spans import span
from alphalattice.control.workspace_runtime.verified_facts import (
    file_fact,
    file_read_stamp,
    held_digest,
    record_file_fact,
    record_sealed_file,
    verified_file_digest,
    write_sealed_file,
)
from alphalattice.foundation.data_layer.array_archive import (
    immutable_npy_array,
    open_npz,
    write_npz,
)
from alphalattice.foundation.data_layer.array_uses import (
    KEY,
    UNKNOWN,
    USES,
    WRITTEN,
    LetGo,
    admitted,
    bodies_let_go,
    held_uses,
    let_go,
    name_use,
    registered,
    released,
    was_held,
)
from alphalattice.foundation.data_layer.chain import canonical
from alphalattice.foundation.data_layer.log import HostLog, decoded_array_bodies
from alphalattice.foundation.data_layer.root import (
    MappedBody,
    PlaceCarried,
    copy_body,
    make_body_directory,
    mapped_body,
    publish_body,
    sync_body,
    write_carried,
)
from alphalattice.kernel import storage
from alphalattice.kernel.identity import (
    BLAKE3_TAG,
    FileDigestTrust,
    Sealed,
    Stamp,
    blake3_filename,
    blake3_from_filename,
    blake3_hex,
    identity_blake3,
    integrity_blake3,
    is_blake3,
    record_sealed,
    seal_bytes,
    seal_file,
    seal_kept,
    seal_read,
    tagged_blake3,
)
from alphalattice.kernel.resources import current_resource_lease

TYPE: Final = "array"
"""The artifact type of every array the door keeps."""
FORM: Final = b"alphalattice.array/2\x00"
"""The versioned start of what an artifact_id hashes: then the profile, the cited digest and the
bytes' BLAKE3."""
SEAL_FORM: Final = b"alphalattice.array-seal/1\x00"
"""The versioned start of an array's seal in the trust record, then its artifact_id: a seal is
recorded only by the writer of the bytes or by a read that proved them."""
PACKED: Final = "packed"
MEANING: Final = "An array with no coordinates: a numerical lane a sealed document cites by digest."
STAGED: Final = ".staging"
"""A body's suffix while it is written beside its place under blobs/."""
CARRIED: Final = Path("artifacts", "portfolio-strategy-lab", "carried")
"""Where a workspace copy carries its lanes, relative to the copy's folder (`carry`)."""
CARRIED_USES: Final = "array-uses.json"
"""Beside a copy's carried lanes: what each is kept for, and the bodies let go before the copy."""

type Read = Callable[[str, tuple[Any, ...]], list[Any]]
"""A query on the log: the Host's `HostLog.read`, or an attached reader's."""

THREADED: Final = 1 << 17
"""From this many bytes BLAKE3 hashes on every core; below it one thread is faster."""
VERIFY_BATCH_BYTES: Final = 262_144
"""The decoded bytes of one typed column that array verification asks Arrow for per batch."""

_writing = threading.Lock()
"""One write at a time in this process: a second writer of a lane sees the first's profile."""

_unplaced: dict[Path, Path] = {}
"""This process's bodies whose profiles wait in the log's open batch, by their place: each is
staged until its profile commits."""

_making: list[Path] = []
"""The one body the write holding `_writing` makes now: named before its file is made and until
`_unplaced` names it, so a start's `settle` never takes it for a crash's."""

HELD_BODY_DELAYS: Final = (0.1, 0.2, 0.4, 0.8, 1.5, 2.0, 3.0)
"""The pauses between placements of a committed body another program holds."""

HELD_BODY_SECONDS: Final = 10.0
"""The longest that wait, from its first refusal, each placement's own work included."""

_placing = threading.Lock()
"""Orders a staged body's read before or after its placement (`_current_body`, `_settled`):
Windows refuses to rename a file that an open mapping holds."""


def proved_array_bytes(path: Path, digest: str) -> bytes | None:
    """Read the named array body once and keep only the bytes that prove its declared digest."""
    with storage.outside(path):
        return FileDigestTrust.proven_bytes(path, digest)


def proved_array_snapshot(path: Path, digest: str) -> tuple[Stamp, bytes] | None:
    """Prove one array body and keep its change stamp for a deferred decode."""
    with storage.outside(path):
        _, before = FileDigestTrust.version(path)
        if before is None:
            return None
        payload = FileDigestTrust.proven_bytes(path, digest)
        if payload is None or FileDigestTrust.version(path) != (True, before):
            return None
        return before, payload


def read_sealed_parquet(path: Path, digest: str, *, columns: Sequence[str]) -> pa.Table:
    """Read a legacy array projection from the same open file that proves its seal."""
    with storage.outside(path), mapped_body(path) as body:
        stamp = file_read_stamp(body.handle)
        if FileDigestTrust.fresh_digest(path, handle=body.handle, mapped=body.view()) != digest:
            raise _tampered(digest)
        table: pa.Table = body.read(columns=list(columns))
        if file_read_stamp(body.handle) != stamp:
            raise _tampered(digest)
    return table


def npz_bytes(arrays: Mapping[str, npt.NDArray[Any]]) -> bytes:
    """Encode arrays in their supplied order using NumPy's NPZ format."""
    stream = BytesIO()
    write_npz(stream, arrays)
    return stream.getvalue()


def stable_npz_bytes(arrays: Mapping[str, npt.NDArray[Any]]) -> bytes:
    """An npz of `arrays` whose bytes depend on their values alone, so equal blocks share a file."""
    payload = BytesIO()
    with zipfile.ZipFile(payload, "w", zipfile.ZIP_STORED) as archive:
        for name, values in arrays.items():
            member = BytesIO()
            np.lib.format.write_array(member, np.ascontiguousarray(values), allow_pickle=False)
            archive.writestr(zipfile.ZipInfo(f"{name}.npy"), member.getvalue())
    return payload.getvalue()


def immutable_npz_arrays(payload: bytes | memoryview) -> tuple[tuple[str, npt.NDArray[Any]], ...]:
    """Keep the archive's arrays in its order, backed by immutable bytes."""
    return tuple(iter_immutable_npz_arrays(payload))


def iter_immutable_npz_arrays(
    payload: bytes | memoryview,
) -> Generator[tuple[str, npt.NDArray[Any]]]:
    """Open the archive on the supplied buffer and check each member's CRC as it is decoded."""
    with open_npz(pa.BufferReader(payload)) as archive:
        for member in archive.zip.infolist():
            if not member.filename.endswith(".npy"):
                raise ValueError(f"{member.filename} is not an array")
            yield (
                member.filename.removesuffix(".npy"),
                immutable_npy_array(archive.zip.read(member)),
            )


def digest(columns: Mapping[str, npt.NDArray[Any]]) -> str:
    """Name the lane by BLAKE3 over its columns' C-order bytes, in order."""
    return _cited(
        [memoryview(np.ascontiguousarray(values)).cast("B") for values in columns.values()]
    )


def packed_digest(payload: bytes | memoryview) -> str:
    """Name packed bytes without constructing an array."""
    return stage_blake3_digest(payload)


def _cited(buffers: list[memoryview]) -> str:
    """Hash the ordered bytes for the digest documents cite."""
    found = integrity_blake3()
    for buffer in buffers:
        found.update(buffer)
    return tagged_blake3(found)


def keep(
    root: Path,
    log: HostLog,
    columns: Mapping[str, npt.NDArray[Any]],
    *,
    use: str,
    workspace: str | None,
    durable: bool = True,
) -> str:
    """Keep numerical columns of one shape as one array, held by `workspace`, for one `use` of
    `array_uses.USES`; returns its digest.

    The same columns again add only the workspace's hold, and the use where it is another. Equal
    bytes already kept with another dtype or shape are refused
    (`data_layer.array_digest_reused`): a digest names one array.
    `durable=False` leaves the profile in the log's open batch: its caller commits it before it
    writes anything that cites the digest.
    """
    return _keep(root, log, describe(columns), workspace, durable, use=admitted(use))


def keep_packed(
    root: Path,
    log: HostLog,
    payload: bytes | memoryview,
    *,
    use: str,
    workspace: str | None,
    durable: bool = True,
    capacity: Callable[[int], None] | None = None,
    named: Callable[[str], None] | None = None,
) -> str:
    """Keep a lane's packed bytes for one `use` and return their BLAKE3 digest. `capacity` admits
    the body's exact size before any of it is written; `named` writes the events that name the body,
    in one unit with its own, so no stop leaves a held body that nothing names."""
    array = describe_packed(payload)
    return _keep(root, log, array, workspace, durable, capacity, use=admitted(use), named=named)


EARLIER_CODEC = "snappy"  # the codec array bodies were written with before they were uncompressed


@dataclass(frozen=True, slots=True)
class Described:
    """An array as the door names and writes it, before anything is written."""

    profile: dict[str, Any]
    """Its kind, shape and each column's name and dtype."""
    content_digest: str
    artifact_id: str
    table: Callable[[], Any]
    """Its Parquet table, over the caller's own buffers: made when written, never copied."""

    def write(self, path: Path) -> int:
        """Write the Parquet body to `path` as it is encoded; returns its size."""
        with pa.OSFile(str(path), mode="w") as sink:
            self._encode(sink)
            return int(sink.tell())

    def body(self, compression: str = "none") -> memoryview:
        """The Parquet body in memory, for a caller that keeps it as another array's bytes."""
        sink = pa.BufferOutputStream()
        self._encode(sink, compression)
        return memoryview(sink.getvalue()).cast("B").toreadonly()

    def _encode(self, sink: Any, compression: str = "none") -> None:
        """Plain-encoded and uncompressed, never a dictionary: snappy saved about a tenth of a
        float history body at about eleven times the encode, and a packed body is most often
        another encoded body. A packed body carries no column statistics: its one value's min
        and max would copy it twice, a reader proves it by its BLAKE3 instead, and Parquet drops
        them past 4 KiB. A body written compressed earlier reads as before."""
        statistics = self.profile["kind"] != PACKED
        _encode_table(self.table(), sink, compression, statistics=statistics)


def describe(columns: Mapping[str, npt.NDArray[Any]]) -> Described:
    """Numerical columns of one shape as one array: its profile, the digest documents cite, its
    artifact_id and its body. Refused by name unless the columns are one or more of one shape."""
    arrays, shape = column_buffers(columns)
    described = {
        "kind": "columns",
        "shape": shape,
        "columns": [[name, array.dtype.str] for name, array in arrays.items()],
    }
    buffers = [memoryview(array).cast("B") for array in arrays.values()]
    return _described(described, buffers, lambda: _columns_table(arrays, shape))


def describe_packed(payload: bytes | memoryview) -> Described:
    """A lane known by its packed bytes, as `describe` names an array."""
    described = {"kind": PACKED, "shape": [len(payload)], "columns": [[PACKED, "bytes"]]}
    return _described(described, [memoryview(payload)], lambda: _packed_table(payload))


def _described(
    described: dict[str, Any], buffers: list[memoryview], table: Callable[[], Any]
) -> Described:
    body = _buffer_digest(buffers)  # once: the cited digest and the artifact_id's both name it
    cited = BLAKE3_TAG + body.hex()
    return Described(described, cited, _named_body(described, cited, body).hexdigest(), table)


def profile(read: Read, content_digest: str) -> dict[str, Any] | None:
    """The array a digest names: its artifact_id, body state and profile; None when none does."""
    rows = read(
        "SELECT artifact_id, body_state, shape FROM artifact WHERE content_digest = ? AND type_id ="
        " (SELECT definition_id FROM definition_name WHERE family = 'artifact_type' AND name = ?)",
        (content_digest, TYPE),
    )
    if not rows:
        return None
    artifact, state, shape = rows[0]
    return {"artifact_id": artifact, "body_state": state, **json.loads(shape)}


def read_columns(root: Path, read: Read, content_digest: str) -> dict[str, npt.NDArray[Any]]:
    """The flat columns of the array a digest names, checked against its profile and proved."""
    with _body(root, read, content_digest) as (known, table, prove):
        if known["kind"] == PACKED:
            raise _mismatch(content_digest, "its kind: it is packed bytes, read as bytes")
        columns = _columns(known, table, content_digest)
        prove([memoryview(values).cast("B") for values in columns.values()])
    return columns


def read_packed(
    root: Path, read: Read, content_digest: str, *, packed_only: bool = False
) -> memoryview:
    """The bytes a digest names, proved: a read-only view of the decoded body, the array's
    columns' C-order bytes in order (joined once only when it has more than one column)."""
    buffers = _proved_buffers(root, read, content_digest, packed_only=packed_only)
    return buffers[0] if len(buffers) == 1 else memoryview(b"".join(buffers))


def proved_packed(path: Path, content_digest: str) -> memoryview:
    """The packed bytes of the body at `path`, for a process that holds no log to prove them by:
    refused as tampered unless they are what the digest names."""
    with mapped_body(path) as body:
        payload = _packed_batch(body.parquet(), content_digest).column(PACKED)[0].as_buffer()
        held = memoryview(payload.to_pybytes())
    if packed_digest(held) != content_digest:
        raise _tampered(content_digest)
    return held


def _proved_buffers(
    root: Path,
    read: Read,
    content_digest: str,
    *,
    packed_only: bool = False,
) -> list[memoryview]:
    """The body's bytes checked against its profile and the seal or artifact_id."""
    with _body(root, read, content_digest) as (known, table, prove):
        if known["kind"] == PACKED:
            buffers = [_packed_bytes(known, table, content_digest)]
        elif packed_only:
            raise _mismatch(content_digest, "its kind: it is not packed")
        else:
            columns = _columns(known, table, content_digest)
            buffers = [memoryview(values).cast("B").toreadonly() for values in columns.values()]
        prove(buffers)
    return buffers


def verify(
    root: Path, read: Read, content_digest: str, artifact_id: str, *, body: Path | None = None
) -> None:
    """Verify a retained body against its own profile, name, and cited column-bytes identity."""
    known = profile(read, content_digest)
    if known is None or known["artifact_id"] != artifact_id:
        raise _tampered(content_digest)
    _require_present(read, known, content_digest)
    target = root / "blobs" / artifact_id
    if body is None:
        in_place(root, read, artifact_id, content_digest)
    opened = _current_body(target) if body is None else mapped_body(body)
    _verify_saved_body(known, content_digest, opened)


def _verify_saved_body(
    known: dict[str, Any], content_digest: str, opened: AbstractContextManager[MappedBody]
) -> None:
    """Hash the sealed column bytes in their original column-major order, decoded from the
    body's mapping (`opened`) one column batch at a time."""
    try:
        with opened as body:
            found = _saved_column_digest(known, content_digest, body.parquet())
    except FileNotFoundError as error:
        raise _missing_body(content_digest) from error
    except (OSError, pa.ArrowException) as error:
        raise _tampered(content_digest) from error
    _prove(known, found, content_digest, require_content=True)


def _saved_column_digest(known: dict[str, Any], content_digest: str, reader: Any) -> bytes:
    found = integrity_blake3()
    if known["kind"] == PACKED:
        found.update(_packed_bytes(known, _packed_batch(reader, content_digest), content_digest))
        return found.digest()
    schema = reader.schema_arrow
    _column_shape(known, schema, reader.metadata.num_rows, content_digest)
    for name, dtype in known["columns"]:
        field = schema.field(name).type
        empty = pa.array([], type=field).to_numpy(zero_copy_only=False)
        if empty.dtype.str != dtype:
            raise _mismatch(content_digest, f"the dtype of {name}")
        # The hash is over entire columns in order. Read one column in small batches.
        batch_rows = max(1, VERIFY_BATCH_BYTES // empty.dtype.itemsize)
        for batch in reader.iter_batches(batch_size=batch_rows, columns=[name], use_threads=False):
            values = batch.column(0).to_numpy(zero_copy_only=False)
            if values.dtype.str != dtype:
                raise _mismatch(content_digest, f"the dtype of {name}")
            found.update(memoryview(np.ascontiguousarray(values)).cast("B"))
    return found.digest()


def settle(root: Path, read: Read, collect: Callable[[str], bool]) -> dict[str, list[str]]:
    """Each body a crash left staged under blobs/: moved into place when its profile was committed,
    else handed to `collect` (StorePort's `delete`, True once gone). StorePort's start calls it
    under the log, which a write of this process may be waiting for: it waits for no write, and
    leaves what this process staged. Returns the handles placed, collected and waiting."""
    report: dict[str, list[str]] = {"placed": [], "collected": [], "waiting": []}
    blobs = root / "blobs"
    if not blobs.is_dir():
        return report
    named = sorted(blobs.iterdir())  # an unreadable blobs/ stops the start: never empty
    # This process's own, read as a write names them: `_making`, then `_unplaced`.
    waiting = {*_making}
    waiting.update(list(_unplaced.values()))
    staging = (p for p in named if p.name.startswith(".") and p.name.endswith(STAGED))
    for staged in (p for p in staging if p not in waiting):
        name = staged.name.removeprefix(".").removesuffix(STAGED).rsplit(".", 1)[0]
        target = blobs / name
        rows = read(
            "SELECT a.body_state, a.content_digest, d.name FROM artifact a"
            " JOIN definition d ON d.definition_id = a.type_id WHERE a.artifact_id = ?",
            (name,),
        )
        if rows and rows[0][0] == "present" and not target.is_file():
            _, content_digest, kind = rows[0]
            if kind == TYPE:
                verify(root, read, content_digest, name, body=staged)
            elif verified_file_digest(staged) != content_digest:
                raise DataError(
                    f"staged research input {staged} differs from {content_digest}; "
                    "restore the data root",
                    code="data_layer.input_invalid",
                )
            publish_body(staged, target)
            if kind != TYPE:  # an array is sealed by its first settled read
                record_sealed(target, content_digest)
            report["placed"].append(f"blobs/{name}")
        else:
            handle = f"blobs/{staged.name}"
            report["collected" if collect(handle) else "waiting"].append(handle)
    return report


def keep_file(
    root: Path,
    log: HostLog,
    path: Path,
    *,
    use: str | None,
    workspace: str | None,
    durable: bool = True,
) -> str:
    """Keep a carried lane after proving the digest named by its file: a packed lane is kept
    from its mapping, with no copy read first. Its `use` is None where the copy does not say it:
    the document that cites it does (`history.name_earlier_arrays`)."""
    expected = _carried_digest(path)
    with mapped_body(path) as body:
        return _keep_carried(root, log, expected, _decoded(body, path), workspace, durable, use)


def _keep_carried(
    root: Path,
    log: HostLog,
    expected: str,
    found: dict[str, npt.NDArray[Any]] | memoryview,
    workspace: str | None,
    durable: bool,
    use: str | None,
) -> str:
    array = describe_packed(found) if isinstance(found, memoryview) else describe(found)
    if array.content_digest != expected:
        raise _tampered(expected)
    return _keep(root, log, array, workspace, durable, use=use)


def read_file(path: Path) -> dict[str, npt.NDArray[Any]] | bytes:
    """Prove a carried Parquet table or packed lane against its filename."""
    expected = _carried_digest(path)
    with mapped_body(path) as body:
        found = _owned(_decoded(body, path))
    cited = _cited([memoryview(found)]) if isinstance(found, bytes) else digest(found)
    if cited != expected:
        raise _tampered(expected)
    return found


def _carried_digest(path: Path) -> str:
    digest = blake3_from_filename(path.stem)
    if digest is None:
        raise DataError(
            f"{path} does not name a BLAKE3 lane. To use this version, start a fresh data root.",
            code="data_layer.schema_mismatch",
        )
    return digest


def _decoded(body: MappedBody, path: Path) -> dict[str, npt.NDArray[Any]] | memoryview:
    """A carried lane from its mapping: a packed lane as a view of it, a table decoded."""
    if path.suffix == ".bin":
        return memoryview(body.view()).toreadonly()
    try:
        table = body.read()
        shape = json.loads((table.schema.metadata or {}).get(b"shape", b"null"))
        return {name: array.reshape(shape) for name, array in _flat_columns(table).items()}
    except (OSError, ValueError, TypeError, pa.ArrowException) as error:
        raise _tampered(path.stem) from error


def _owned(
    found: dict[str, npt.NDArray[Any]] | memoryview,
) -> dict[str, npt.NDArray[Any]] | bytes:
    """A lane that outlives its mapping: a packed one's bytes, the returned value itself."""
    return found.tobytes() if isinstance(found, memoryview) else found


def carry(
    read: Read, root: Path, workspace: str, copy: Path, *, place: PlaceCarried = write_carried
) -> int:
    """Write each array `workspace` holds into the workspace copy `copy`,
    under CARRIED: a Parquet body as it is, a packed one as its bytes. A file the copy has is kept:
    each gets independent storage under another name. `place` is asked for each file, by the
    digest its body never changes under. Returns the arrays the copy now carries.

    contract: carried lanes retire when a copy carries its own segment of the log, as carried
    Tasks do (`carry_tasks`)."""
    rows = read(
        "SELECT a.artifact_id, a.content_digest, a.shape FROM live_ref l"
        " JOIN artifact a ON a.artifact_id = l.artifact_id"
        " WHERE l.root_kind = 'workspace' AND l.root_id = ? AND a.body_state = 'present'"
        " AND a.type_id = (SELECT definition_id FROM definition_name"
        " WHERE family = 'artifact_type' AND name = ?) ORDER BY a.content_digest",
        (workspace, TYPE),
    )
    folder = copy / CARRIED
    for artifact, content_digest, shape in rows:
        packed = json.loads(shape)["kind"] == PACKED
        target = folder / f"{blake3_filename(content_digest)}{'.bin' if packed else '.parquet'}"
        if target.is_file():
            continue
        carry_body = _carry_packed if packed else _carry_parquet
        write = partial(carry_body, root, read, artifact, content_digest, target)
        place(target, content_digest, write)
    return len(rows)


def _carry_packed(root: Path, read: Read, artifact: str, content_digest: str, target: Path) -> None:
    make_body_directory(target.parent)
    _place(target, read_packed(root, read, content_digest))


def _carry_parquet(
    root: Path, read: Read, artifact: str, content_digest: str, target: Path
) -> None:
    in_place(root, read, artifact, content_digest)
    _copy_parquet(root, artifact, target)


def _copy_parquet(root: Path, artifact: str, target: Path) -> None:
    """Copy exact body bytes, using the settled path if a commit moved the staged body."""
    source = root / "blobs" / artifact
    staged = _unplaced.get(source)
    if staged is not None:
        try:
            copy_body(staged, target)
            return
        except FileNotFoundError:
            if staged.exists():
                raise
    copy_body(source, target)


def carry_uses(
    read: Read, workspace: str, copy: Path, *, place: PlaceCarried = write_carried
) -> None:
    """Write what each lane the copy carries is kept for beside them, and name the bodies the
    workspace held that were let go, which no copy can carry."""
    gone = [asdict(body) for body in bodies_let_go(read, workspace)]
    uses = held_uses(read, workspace)
    target = copy / CARRIED / CARRIED_USES
    if not (uses or gone or target.exists()):
        return
    payload = json.dumps({"uses": uses, "let_go": gone}, separators=(",", ":")).encode()

    def write() -> None:
        make_body_directory(target.parent)
        _place(target, payload)

    place(target, payload, write)


def _import_uses(log: HostLog, carried: Path, workspace: str) -> dict[str, str]:
    """What a copy says of its lanes: each one's use, by digest, and the bodies that were let go
    before it was made, whose names `log` takes unless it knows them. A copy of an earlier version
    says neither."""
    index = carried / CARRIED_USES
    if not index.is_file() or index.is_symlink():
        return {}
    try:
        said = json.loads(index.read_text(encoding="utf-8"))
        uses = {digest: use for digest, use in said["uses"].items() if use in WRITTEN}
        gone = [LetGo(**row) for row in said["let_go"]]
        if not all(map(_names_one_array, gone)):
            raise ValueError("not the name of an array of this profile")
    except (AttributeError, KeyError, OSError, TypeError, ValueError) as error:
        raise DataError(
            f"{index} does not say what the copy's arrays are kept for; restore the copy again",
            code="data_layer.array_index_invalid",
        ) from error
    for body in gone:
        if not was_held(log.read, workspace, body.artifact_id):
            _name_let_go(log, body, workspace)
    return uses


def _names_one_array(body: LetGo) -> bool:
    """Whether a carried name is the one the door gives an array of its profile and digest."""
    if not is_blake3(body.digest):
        return False
    shape = json.loads(body.shape)
    if shape.keys() != {"kind", "shape", "columns"}:  # an array's profile holds no other name
        return False
    known = {**shape, "artifact_id": body.artifact_id}
    try:
        _prove(known, bytes.fromhex(blake3_hex(body.digest)), body.digest)
    except DataError:
        return False
    return True


def _name_let_go(log: HostLog, body: LetGo, workspace: str) -> None:
    """Record for `workspace` a body its own log let go: a new one as this log would hold its
    name, kept and then let go. One this log let go too is not let go again: the use this
    workspace names it by ties it to the name (`was_held`), since nothing holds a body that is
    gone. One that stands here for another workspace is held for this one, whose records cite it."""
    known = profile(log.read, body.digest)
    if known is not None:
        artifact = known["artifact_id"]
        if known["body_state"] == "present":
            _hold(log, artifact, workspace)
        else:
            registered(log, workspace)
            tie = {"key": KEY, "value": body.use if body.use in WRITTEN else UNKNOWN}
            log.record("tag.added", ("artifact", artifact), tie, workspace=workspace)
        return
    with log.unit():
        attrs = _produced(log, json.loads(body.shape), body.digest, body.size_bytes, workspace)
        if body.use in WRITTEN:
            registered(log, workspace)
            attrs["tags"] = {KEY: body.use}
        subject = ("artifact", body.artifact_id)
        log.record("artifact.produced", subject, attrs, workspace=workspace)
        log.record("artifact.collected", subject, {})


def _produced(
    log: HostLog, shape: dict[str, Any], content_digest: str, size: int, workspace: str | None
) -> dict[str, Any]:
    """The attributes of an array's `artifact.produced`: its profile."""
    current = log.read(
        "SELECT version FROM definition_current WHERE family = 'artifact_type' AND name = ?",
        (TYPE,),
    )
    return {
        "type": TYPE,
        "type_version": int(current[0][0]),  # the registered one: no version defaults
        "identity_kind": "content",
        "storage": "blob",
        "meaning": MEANING,
        "shape": shape,
        "size_bytes": size,
        "content_digest": content_digest,
        "held": workspace is not None,
    }


def import_carried(root: Path, log: HostLog, folder: Path, *, workspace: str) -> int:
    """Move the lanes a copy carries (`folder / CARRIED`) onto `log`, held by `workspace`: the
    copy's Host does at its open. A lane `workspace` holds already is not read again, nor one it
    let go since. Returns the lanes kept."""
    carried = folder / CARRIED
    if not carried.is_dir():
        return 0
    kept = 0
    uses, ended = _import_uses(log, carried, workspace), released(log.read, workspace)
    for path in sorted(carried.iterdir()):
        if path.suffix not in {".parquet", ".bin"} or path.name.startswith("."):
            continue
        if _carried_digest(path) in ended:
            continue
        known = profile(log.read, _carried_digest(path))
        if known is not None and log.read(
            "SELECT 1 FROM live_ref WHERE artifact_id = ? AND root_kind = 'workspace'"
            " AND root_id = ?",
            (known["artifact_id"], workspace),
        ):
            continue
        use = uses.get(_carried_digest(path))
        keep_file(root, log, path, use=use, workspace=workspace, durable=False)
        kept += 1
    log.flush()
    return kept


def _keep(
    root: Path,
    log: HostLog,
    array: Described,
    workspace: str | None,
    durable: bool,
    capacity: Callable[[int], None] | None = None,
    *,
    use: str | None,
    when_written: Callable[[str], None] | None = None,
    named: Callable[[str], None] | None = None,
) -> str:
    """Keep a described array. Its use is None only for a body that an earlier version kept. One
    that its own work cannot make again names the workspace that holds it."""
    if workspace is None and use is not None and not USES[use].passing:
        raise DataError(
            f"{USES[use].words} is kept by the workspace that needs it: open the workspace, or it"
            " would be let go after seven days",
            code="data_layer.array_holder_unnamed",
        )
    described, content_digest, artifact = array.profile, array.content_digest, array.artifact_id
    target = root / "blobs" / artifact
    with _writing:
        known = profile(log.read, content_digest)
        if known is not None:
            if known["artifact_id"] != artifact:
                raise DataError(
                    f"the digest {content_digest} already names an array of another dtype or shape",
                    code="data_layer.array_digest_reused",
                )
            state = known["body_state"]
            if state == "present" and not in_place(root, log.read, artifact, content_digest):
                staged, _size, sealed = _write_staged(target, array, capacity)
                publish_body(staged, target, sealed=sealed, whole_file=False, synced=True)
            with log.unit():
                if state == "collected":
                    _restore(log, target, known, array, workspace, capacity)
                elif state == "present":
                    _hold(log, artifact, workspace)
                else:
                    raise _missing_body(content_digest)
                if use is not None:
                    name_use(log, artifact, use, workspace)
                if named is not None:
                    named(content_digest)
        else:
            staged, size, sealed = _write_staged(target, array, capacity)
            _unplaced[target] = staged
            _making.clear()
            try:
                attrs = _produced(log, described, content_digest, size, workspace)
                if use is not None:
                    registered(log, workspace)
                    attrs["tags"] = {KEY: use}
                with log.unit():
                    log.record(
                        "artifact.produced",
                        ("artifact", artifact),
                        attrs,
                        workspace=workspace,
                        committed=lambda done: _settled(
                            target, staged, seal=sealed, committed=done
                        ),
                    )
                    if named is not None:
                        named(content_digest)
            except BaseException:
                _unplaced.pop(target, None)  # refused: its staged body goes at the next start
                raise
            if when_written is not None:
                when_written(content_digest)
        if durable:
            log.flush()
    return content_digest


def _restore(
    log: HostLog,
    target: Path,
    known: dict[str, Any],
    array: Described,
    workspace: str | None,
    capacity: Callable[[int], None] | None,
) -> None:
    """Keep the verified body still at its name, or stage its replacement when absent."""
    artifact = array.artifact_id
    event = "artifact.restored"
    try:
        with log.unit():
            settle_body: Callable[[bool], None] | None = None
            if target.is_file():
                _verify_saved_body(known, array.content_digest, mapped_body(target))
            else:
                recorded = log.read(
                    "SELECT size_bytes FROM artifact WHERE artifact_id = ?", (artifact,)
                )
                staged, _, sealed = _write_staged(target, array, capacity, recorded[0][0])
                _unplaced[target] = staged
                _making.clear()

                def publish(done: bool) -> None:
                    _settled(target, staged, seal=sealed, committed=done)

                settle_body = publish
            if log.lineage("event_type", event) is None:
                definition = {"family": "event_type", "name": event, "version": 1}
                log.record(
                    "definition.registered",
                    ("definition", f"event_type/{event}"),
                    definition,
                    text=canonical(
                        {
                            **definition,
                            "status": "standard",
                            "spec": {
                                "work": False,
                                "subject": "artifact",
                                "required": [],
                                "text": "none",
                                "durable": False,
                            },
                            "text": "The same array body was produced again after collection.",
                        }
                    ).decode(),
                )
            log.dequeue_deletion(f"blobs/{artifact}")
            log.record(
                event, ("artifact", artifact), {}, workspace=workspace, committed=settle_body
            )
    except BaseException:
        _unplaced.pop(target, None)
        raise


def _hold(log: HostLog, artifact: str, workspace: str | None) -> None:
    held = workspace is None or log.read(
        "SELECT 1 FROM live_ref WHERE artifact_id = ? AND root_kind = 'workspace' AND root_id = ?",
        (artifact, workspace),
    )
    if not held:
        log.record("artifact.held", ("artifact", artifact), {}, workspace=workspace)


def _staged(target: Path) -> Path:
    return target.with_name(f".{target.name}.{os.getpid()}{STAGED}")


def _write_staged(
    target: Path,
    array: Described,
    capacity: Callable[[int], None] | None,
    recorded: int | None = None,
) -> tuple[Path, int, Sealed]:
    """Write and sync a body beside its place, encoded once. `capacity` admits its exact size
    before a byte is written, so a refusal stages nothing and charges no disk: the body is then
    encoded in memory, admitted, and written as it is. A restored body (`recorded`, its catalog
    size) is written in the codec that reproduces that size, an earlier body's Snappy included,
    so the catalog keeps naming the file it holds; one neither reproduces is refused by name
    before anything is staged, and the array stays absent for its owner to rebuild. A write that
    fails leaves nothing staged."""
    body = None
    if capacity is not None or recorded is not None:
        body = array.body()
        if recorded is not None and len(body) != recorded:
            body = array.body(EARLIER_CODEC)
            if len(body) != recorded:
                raise DataError(
                    f"{array.artifact_id} was kept as {recorded} bytes in an earlier format this "
                    "version cannot write again; it stays absent until its owner rebuilds it",
                    code="data_layer.array_restore_mismatch",
                )
        if capacity is not None:
            capacity(len(body))
    _making[:] = [staged := _staged(target)]
    try:
        if body is None:
            size = array.write(staged)
        else:
            staged.write_bytes(body)
            size = len(body)
        sync_body(staged)
        with staged.open("rb") as written:
            sealed = Sealed(_artifact_seal(array.artifact_id), file_read_stamp(written))
    except BaseException:
        staged.unlink(missing_ok=True)
        raise
    return staged, size, sealed


def _settled(
    target: Path,
    staged: Path,
    *,
    seal: str | Sealed,
    committed: bool,
    carried: bool = False,
) -> None:
    """A body into place once its profile has committed. A body whose event rolled back, or whose
    rename failed, is this process's no longer: it stays staged for start's `settle`, which
    collects it without a profile and places it with one, and a later keep places it too."""
    with _placing:
        try:
            if committed:
                if isinstance(seal, Sealed):
                    if carried:
                        if FileDigestTrust.stamp(staged) != seal.stamp:
                            checked = seal_file(staged)
                            if checked.digest != seal.digest:
                                raise DataError(
                                    f"Invalid kept body {seal.digest}",
                                    code="data_layer.input_invalid",
                                )
                            seal = checked
                        publish_body(staged, target, synced=True)
                        record_sealed_file(target, seal, published=True, durable=False)
                    else:
                        publish_body(staged, target, sealed=seal, whole_file=False, synced=True)
                else:
                    publish_body(staged, target, synced=True)
                    record_sealed(target, seal)
        finally:
            del _unplaced[target]


def in_place(root: Path, read: Read, artifact: str, content_digest: str) -> bool:
    """Whether the body a committed record names is there to read, placed first when its rename
    was refused at its commit: this process's staged file, proved once against the record, goes
    into place as a start's `settle` puts it. A file another program still holds, at the open its
    proof reads or at its rename, is tried again after each of `HELD_BODY_DELAYS` within
    `HELD_BODY_SECONDS`, then refused as the blocked replacement it is. False with nothing staged:
    the body is missing, for its reader to name."""
    target = root / "blobs" / artifact
    if target in _unplaced or target.is_file():
        return True
    staged = _staged(target)
    known = profile(read, content_digest) if staged.is_file() else None
    if known is None or known["artifact_id"] != artifact:
        return target.is_file()  # another thread may have placed it since
    _require_present(read, known, content_digest)

    proved: Stamp | None = None

    def place() -> None:
        nonlocal proved
        with _placing:
            if target.is_file():
                return
            if proved is None:
                sync_body(staged)
            with staged.open("rb") as body:  # refused, the file is held: never a failed proof
                if (stamp := file_read_stamp(body)) != proved:
                    _verify_saved_body(known, content_digest, mapped_body(body))
                    proved = stamp
            publish_body(staged, target, synced=True)

    retry_held(place, target, delays=HELD_BODY_DELAYS, within=HELD_BODY_SECONDS)
    return True


def array_sealed(path: Path, observed: Stamp) -> bool:
    """Whether the trust record holds the array seal of the body at `path`, its physical identity
    as its filename, under exactly the settled stamp `observed` the caller already read: the seal
    the door takes to trust that body unread. It opens nothing."""
    try:
        seal = _artifact_seal(path.name)
    except ValueError:  # a name that is no physical identity
        return False
    return held_digest(path, holding=seal.__eq__, observed=observed) is not None


def _artifact_seal(artifact_id: str) -> str:
    """The seal of the array whose physical BLAKE3 identity, stored as its filename, is
    `artifact_id`: BLAKE3 over SEAL_FORM and that identity."""
    seal = identity_blake3(SEAL_FORM)
    seal.update(bytes.fromhex(artifact_id))
    return tagged_blake3(seal)


def _staged_table(root: Path, artifact: str, packed: bool, content_digest: str) -> Any:
    """An array's body decoded where it is staged while its profile waits to commit, else in
    place."""
    with _current_body(root / "blobs" / artifact) as body:
        return _body_table(body, packed, content_digest, artifact)


@contextmanager
def _current_body(target: Path) -> Iterator[MappedBody]:
    """`target`'s body mapped where it stands: staged while its profile waits to commit, read
    under `_placing`, which its placement takes too, else in place."""
    with _placing:
        staged = _unplaced.get(target)
        if staged is not None:
            with mapped_body(staged) as body:
                yield body
            return
    with mapped_body(target) as body:
        yield body


def _body_table(body: MappedBody | bytes, packed: bool, content_digest: str, artifact: str) -> Any:
    """Decode a mapped body or the exact wire kept for an unsettled packed body."""
    with span("serialize", "parquet_decode"):
        if isinstance(body, bytes):
            with closing(pq.ParquetFile(pa.BufferReader(body), pre_buffer=False)) as reader:
                return _packed_batch(reader, content_digest)
        return _packed_batch(body.parquet(), content_digest) if packed else body.read()


def _place(target: Path, payload: bytes | memoryview) -> None:
    staged = _staged(target)
    publish_body(staged, target, sealed=seal_bytes(staged, payload))


# Content-addressed column files predate the catalog's artifact profiles. Their
# callers still place and name the files; they use this door for the same body wire and proof.
_HELD_CODECS = frozenset({"SNAPPY", "ZSTD", "GZIP", "LZ4", "BROTLI"})


def column_buffers(
    columns: Mapping[str, npt.NDArray[Any]],
) -> tuple[dict[str, npt.NDArray[Any]], list[int]]:
    """Take contiguous buffers and their common shape, refusing empty or inconsistent columns."""
    arrays = {name: np.ascontiguousarray(values) for name, values in columns.items()}
    shapes = {array.shape for array in arrays.values()}
    if len(shapes) != 1:
        raise DataError(
            "an array's columns are one or more of one shape", code="data_layer.array_invalid"
        )
    return arrays, list(shapes.pop())


def read_parquet_file(
    path: Path, digest: str | None = None, *, columns: Sequence[str] | None = None
) -> pa.Table:
    """Decode a whole Parquet file, or its `columns`, on this thread from the mapping that proves
    it: against its file seal `digest` through the trust door on the same open file when given;
    a body whose identity its columns carry is proved by its reader."""
    with mapped_body(path) as body:
        if digest is not None and (
            verified_file_digest(path, handle=body.handle, mapped=body.view()) != digest
        ):
            raise _tampered(digest)
        table: pa.Table = body.read(columns=None if columns is None else list(columns))
    return table


def parquet_table(payload: bytes | memoryview, *, columns: Sequence[str] | None = None) -> pa.Table:
    """Decode a kept Parquet body in hand, or its `columns`, its schema metadata kept."""
    return pq.read_table(
        pa.BufferReader(payload), columns=None if columns is None else list(columns)
    )


def parquet_bytes(table: pa.Table) -> bytes:
    """`table` encoded as a Zstandard Parquet body in hand."""
    output = pa.BufferOutputStream()
    pq.write_table(table, output, compression="zstd")
    return bytes(output.getvalue().to_pybytes())


def write_parquet_file(path: Path, table: pa.Table, distinct: Collection[str] = ()) -> str:
    """Write `table` as a Zstandard Parquet file sealed as it is written; return its file seal.
    `distinct`: the columns whose values seldom repeat, written with no dictionary and their
    numbers split by byte, smaller and in under half the time."""
    packed: dict[str, Any] = {"compression": "zstd"}
    if distinct:
        numbers = [name for name in distinct if pa.types.is_float64(table.schema.field(name).type)]
        packed["use_dictionary"] = [name for name in table.column_names if name not in distinct]
        packed["column_encoding"] = dict.fromkeys(numbers, "BYTE_STREAM_SPLIT")
    return cast(str, write_sealed_file(path, lambda out: pq.write_table(table, out, **packed)))


def _encode_table(table: Any, sink: Any, codec: str, *, statistics: bool) -> None:
    pq.write_table(
        table, sink, use_dictionary=False, compression=codec, write_statistics=statistics
    )


def _held_codec(held: Path | None) -> str:
    # Encode like the held body so the placer can share equal files. New bodies are uncompressed.
    if held is not None and held.is_file():
        try:
            written = str(pq.ParquetFile(held).metadata.row_group(0).column(0).compression)
            if written in _HELD_CODECS:
                return written.lower()
        except (OSError, ValueError, IndexError, pa.ArrowException):
            pass
    return "none"


def write_column_file(
    path: Path,
    columns: Mapping[str, npt.NDArray[Any]],
    shape: list[int],
    content_digest: str,
    *,
    held: Path | None,
    place: Callable[[bytes], object],
    keep_fact: bool,
) -> None:
    """Encode the columns as the door writes them and seal the bytes placed by the caller."""
    kind = _column_kind() if keep_fact else None
    with span("serialize", "columns"):
        table = _columns_table(columns, shape)
        sink = pa.BufferOutputStream()
        _encode_table(table, sink, _held_codec(held), statistics=True)
    payload = sink.getvalue().to_pybytes()
    place(payload)
    if kind is not None:
        record_file_fact(
            path,
            kind,
            content_digest,
            written=True,
            _content=tagged_blake3(integrity_blake3(payload)),
        )


def _flat_columns(table: Any) -> dict[str, npt.NDArray[Any]]:
    return {
        name: np.ascontiguousarray(table.column(name).to_numpy()) for name in table.column_names
    }


def read_observation_columns(
    body: Path | memoryview, content_digest: str
) -> tuple[tuple[int, int], dict[str, npt.NDArray[Any]]]:
    """Read a sealed observation matrix over its original two axes and ordered lanes."""
    file_backed = isinstance(body, Path)
    with ExitStack() as stack:
        if isinstance(body, Path):
            reader = stack.enter_context(mapped_body(body)).parquet()
        else:
            reader = stack.enter_context(closing(pq.ParquetFile(pa.BufferReader(body))))
        metadata = reader.metadata
        shape = json.loads((metadata.metadata or {})[b"shape"])
        if (
            not isinstance(shape, list)
            or len(shape) != 2
            or any(type(value) is not int or value < 1 for value in shape)
            or metadata.num_rows != shape[0] * shape[1]
        ):
            raise _tampered(content_digest)
        columns = _flat_columns(reader.read(use_threads=not file_backed and pa.cpu_count() > 1))
    if (
        not columns
        or any(values.dtype != np.dtype("float64") for values in columns.values())
        or digest(columns) != content_digest
    ):
        raise _tampered(content_digest)
    return (shape[0], shape[1]), columns


def read_column_file(path: Path, body: MappedBody | None = None) -> dict[str, npt.NDArray[Any]]:
    """Read the legacy addressed table's columns flat from its mapping, `body` when the caller
    holds one, keeping the two format checks."""
    if body is None:
        with mapped_body(path) as mapped:
            return read_column_file(path, mapped)
    try:
        with span("read", "columns"):
            if body.view()[:4].to_pybytes() != b"PAR1":
                raise _tampered(path.stem)
            return _flat_columns(body.read())
    except pa.ArrowException as error:
        raise _tampered(path.stem) from error


def _stable_columns(path: Path) -> tuple[dict[str, npt.NDArray[Any]], str]:
    """Bind the decoded table to the bytes proved: one mapping of one open file, hashed afresh
    and decoded, with no changed read kept as a proof (its stamp moved during the read)."""
    with mapped_body(path) as body:
        stamp = file_read_stamp(body.handle)
        proved = FileDigestTrust.fresh_digest(path, handle=body.handle, mapped=body.view())
        columns = read_column_file(path, body)
        if file_read_stamp(body.handle) != stamp:
            raise _tampered(path.stem)
    return columns, proved


_INSTALLED_COLUMN_PROOF = (digest, _cited, read_column_file, _flat_columns, _stable_columns)


def prove_column_file(
    path: Path, content_digest: str, *, keep_fact: bool
) -> dict[str, npt.NDArray[Any]]:
    """Read flat columns and prove them against the digest in their address."""
    kind = _column_kind() if keep_fact else None
    stat = os.stat(path) if path.is_file() else None
    columns, content = _stable_columns(path)
    if kind is None or file_fact(path, kind, _content=content) != content_digest:
        with span("hash", "columns"):
            found = digest(columns)
        if found != content_digest:
            raise _tampered(content_digest)
        if stat is not None and kind is not None:
            record_file_fact(path, kind, content_digest, stat=stat, _content=content)
    return columns


def reuse_column_file(
    path: Path,
    columns: Mapping[str, npt.NDArray[Any]],
    content_digest: str,
    *,
    keep_fact: bool,
) -> None:
    """Confirm a placed legacy file can be reused at this address."""
    kind = _column_kind() if keep_fact else None
    if kind is not None and file_fact(path, kind) == content_digest:
        return
    stat = os.stat(path)
    existing, content = _stable_columns(path)
    if b"".join(values.tobytes() for values in existing.values()) != b"".join(
        values.tobytes() for values in columns.values()
    ):
        raise DataError(
            f"array digest {content_digest} already names other bytes",
            code="data_layer.array_digest_reused",
        )
    if kind is not None:
        record_file_fact(path, kind, content_digest, stat=stat, _content=content)


def _column_fact_kind(codes: tuple[CodeType, ...], toolchain: tuple[object, ...]) -> str:
    """The actual loaded proof code and toolchain, included in a reusable column fact."""

    def normalized(code: CodeType) -> CodeType:
        constants = tuple(
            normalized(value) if isinstance(value, CodeType) else value for value in code.co_consts
        )
        if code.co_flags & inspect.CO_HAS_DOCSTRING:
            constants = (None, *constants[1:])  # docstrings do not decide a proof
        return code.replace(co_consts=constants, co_filename="", co_firstlineno=1, co_linetable=b"")

    payload = [
        toolchain,
        [base64.b64encode(marshal.dumps(normalized(code))).decode("ascii") for code in codes],
    ]
    return "columns-v2:" + json.dumps(payload, ensure_ascii=True, separators=(",", ":"))


def _column_kind() -> str | None:
    """Name the installed producer closure used to key legacy column proofs."""
    functions = (digest, _cited, read_column_file, _flat_columns, _stable_columns)
    if functions != _INSTALLED_COLUMN_PROOF:
        return None  # an overridden reader has no declared producer closure
    functions = (*functions, FileDigestTrust.fresh_digest)
    if any(
        getattr(getattr(function, "__func__", function), "__closure__", None)
        for function in functions
    ):
        return None  # captured runtime state is not described by the code object
    codes = tuple(
        getattr(getattr(function, "__func__", function), "__code__", None) for function in functions
    )
    if not all(isinstance(code, CodeType) for code in codes):
        return None  # an unknown producer cannot reuse a held proof
    environment = recorded_environment(("numpy", "pyarrow"))
    toolchain = (
        environment["python"],
        environment["implementation"],
        environment["platform"],
        environment["architecture"],
        environment["byte_order"],
        tuple(sorted(cast(dict[str, str], environment["packages"]).items())),
    )
    return _column_fact_kind(cast(tuple[CodeType, ...], codes), toolchain)


def _columns_table(arrays: Mapping[str, npt.NDArray[Any]], shape: list[int]) -> Any:
    """The columns as one table over their own buffers: Arrow wraps a contiguous numeric array."""
    table = pa.table({name: array.reshape(-1) for name, array in arrays.items()})
    return table.replace_schema_metadata({"shape": json.dumps(shape)})


def _packed_table(payload: bytes | memoryview) -> Any:
    """The packed bytes as one large-binary value over the caller's buffer: two int64 offsets
    beside it, the bytes never copied."""
    offsets = pa.py_buffer(np.array([0, len(payload)], dtype="<i8"))
    values = pa.Array.from_buffers(pa.large_binary(), 1, [None, offsets, pa.py_buffer(payload)])
    return pa.table({PACKED: values})


type _Prove = Callable[[list[memoryview]], None]
"""A read body's proof: its bytes against its artifact_id, unless already sealed."""


type _DecodedArray = tuple[Stamp | bytes, Any]


def _decoded_size(entry: _DecodedArray) -> int:
    proof, table = entry
    return int(table.get_total_buffer_size()) + (len(proof) if isinstance(proof, bytes) else 0)


class DecodedArrayBodies:
    """Decoded Arrow buffers for one data root's open Host history."""

    def __init__(self) -> None:
        # Share the registered Host budget with the Tasks; make large bodies disposable.
        capacity = (spawn.tree_memory("host").budget_bytes or 0) // 32
        self._capacity = capacity
        self.tables = BoundedMemo[str, _DecodedArray](
            owner_lifetime=True,
            byte_capacity=self._capacity,
            retained_size_estimate=lambda _key, value: _decoded_size(value),
        )
        self._locks = tuple(threading.Lock() for _ in range(32))

    def lock(self, artifact: str) -> AbstractContextManager[bool]:
        """Join concurrent readers of the same sealed identity."""
        return self._locks[hash(artifact) % len(self._locks)]

    def admits_wire(self, size: int) -> bool:
        """Take a snapshot of an unsettled body's wire only within the existing allowance."""
        return size <= self._capacity and self.fits_task(size)

    def remember(self, artifact: str, proof: Stamp | bytes, table: Any) -> None:
        """Retain the proved body within the Host's share and any explicit Task grant."""
        entry = proof, table
        if self.fits_task(_decoded_size(entry)):
            self.tables[artifact] = entry

    @staticmethod
    def fits_task(size: int) -> bool:
        """An unmetered Task takes the Host's bound."""
        grant = current_resource_lease()
        limit = grant.amounts.memory_bytes if grant is not None else 0
        return not limit or size <= limit


@contextmanager
def _body(
    root: Path, read: Read, content_digest: str
) -> Iterator[tuple[dict[str, Any], Any, _Prove]]:
    """The profile the digest names, the body's table, and its proof, taken while the file the
    table was read from is still open; the table is decoded from the file's mapping, released
    once it is decoded. The bytes are proved unless the trust record holds the
    array's seal for the stamp observed before the read and the stamp stays unchanged.
    A proof of bytes read under such an unchanged stamp records the seal. The Host can carry
    the decoded buffers while that stamp holds. During the unsettled window, reuse a packed
    decode only while the open file agrees byte for byte with the proved wire. A staged body
    is always proved and records nothing."""
    known = profile(read, content_digest)
    if known is None:
        raise DataError(f"no array is named {content_digest}", code="data_layer.array_missing")
    _require_present(read, known, content_digest)
    artifact = known["artifact_id"]
    target = root / "blobs" / artifact
    seal = _artifact_seal(artifact)
    packed = known["kind"] == PACKED
    with ExitStack() as reading:
        source = None
        opened = cached = None
        held = racy = False
        memo = None
        wire: bytes | None = None
        try:
            if target in _unplaced:
                table = _staged_table(root, artifact, packed, content_digest)
            else:
                source = reading.enter_context(_opened_body(root, read, artifact, content_digest))
                held, opened, racy = seal_read(target, seal, source)
                if (opened is not None or (packed and racy)) and (
                    memo := decoded_array_bodies(root, DecodedArrayBodies)
                ) is not None:
                    reading.enter_context(memo.lock(artifact))
                    cached = memo.tables.get(artifact)
                    if (
                        cached is not None
                        and not isinstance(cached[0], bytes)
                        and (cached[0] != opened or not seal_kept(source, opened))
                    ):
                        del memo.tables[artifact]
                        cached = None
                    if cached is not None and not memo.fits_task(_decoded_size(cached)):
                        cached = None
                if cached is None or isinstance(cached[0], bytes):
                    with mapped_body(source) as body:
                        if cached is not None and not body.view().equals(pa.py_buffer(cached[0])):
                            assert memo is not None
                            del memo.tables[artifact]
                            cached = None
                            held = False
                        if cached is None:
                            if (
                                packed
                                and racy
                                and memo is not None
                                and memo.admits_wire(body.view().size)
                            ):
                                wire = body.view().to_pybytes()
                            table = _body_table(
                                body if wire is None else wire, packed, content_digest, artifact
                            )
                if cached is not None:
                    table = cached[1]
        except ReplaceBlockedConflict:
            raise
        except (OSError, pa.ArrowException) as error:
            if isinstance(error, FileNotFoundError):
                now = profile(read, content_digest)  # the collector may have taken it since
                _require_present(read, now or known, content_digest)
                raise _missing_body(content_digest) from error
            raise _tampered(content_digest) from error
        if source is None:
            yield (
                known,
                table,
                lambda buffers: _prove(known, _buffer_digest(buffers), content_digest),
            )
            return

        def prove(buffers: list[memoryview]) -> None:
            unchanged = seal_kept(source, opened)
            if cached is not None:
                if opened is not None:
                    if not unchanged:
                        raise _tampered(content_digest)
                    if isinstance(cached[0], bytes):
                        assert memo is not None
                        if not held:
                            record_sealed(target, seal, opened=opened, handle=source)
                        memo.remember(artifact, opened, table)
                return
            if not (held and unchanged):
                # Mark proof the seal would have spared once the stamp settled.
                with span("verify", "file_stamp_unsettled") if racy else nullcontext():
                    _prove(known, _buffer_digest(buffers), content_digest)
                if unchanged:
                    record_sealed(target, seal, opened=opened, handle=source)
            if memo is not None:
                if opened is not None and unchanged:
                    memo.remember(artifact, opened, table)
                elif wire is not None:
                    memo.remember(artifact, wire, table)

        yield known, table, prove


def _opened_body(root: Path, read: Read, artifact: str, content_digest: str) -> BinaryIO:
    """The body opened where it stands, placed first when only its staged file is there."""
    target = root / "blobs" / artifact
    try:
        return target.open("rb")
    except FileNotFoundError:
        in_place(root, read, artifact, content_digest)
        return target.open("rb")


def _require_present(read: Read, known: dict[str, Any], content_digest: str) -> None:
    if known["body_state"] == "collected":
        raise let_go(read, known["artifact_id"], content_digest)


def _packed_batch(reader: Any, content_digest: str) -> Any:
    """Decode the legacy frame's single value without reading a whole table. The batch reader is
    closed before this returns: open, it holds the reader's source, a body's mapping included,
    and a mapping still held when its read ends refuses to close."""
    schema = reader.schema_arrow
    if reader.metadata.num_rows != 1 or schema.names != [PACKED]:
        raise _mismatch(content_digest, "its packed form")
    if not (pa.types.is_binary(schema[0].type) or pa.types.is_large_binary(schema[0].type)):
        raise _mismatch(content_digest, "its packed form")
    with closing(reader.iter_batches(batch_size=1, use_threads=False)) as batches:
        batch = next(batches, None)
    if batch is None:
        raise _mismatch(content_digest, "its packed form")
    return batch


def _packed_bytes(known: dict[str, Any], table: Any, content_digest: str) -> memoryview:
    payload = table.column(PACKED)[0].as_buffer()
    if payload is None or len(payload) != known["shape"][0]:
        raise _mismatch(content_digest, "its size")
    return memoryview(payload).cast("B").toreadonly()


def _column_shape(known: dict[str, Any], schema: Any, rows: int, content_digest: str) -> None:
    if schema.names != [name for name, _dtype in known["columns"]]:
        raise _mismatch(content_digest, "its columns")
    stored = json.loads((schema.metadata or {}).get(b"shape", b"null"))
    if stored != known["shape"] or rows != int(np.prod(known["shape"], dtype=np.int64)):
        raise _mismatch(content_digest, "its shape")


def _columns(known: dict[str, Any], table: Any, content_digest: str) -> dict[str, Any]:
    _column_shape(known, table.schema, table.num_rows, content_digest)
    columns: dict[str, npt.NDArray[Any]] = {}
    for name, dtype in known["columns"]:
        values = np.ascontiguousarray(table.column(name).to_numpy())
        if values.dtype.str != dtype:
            raise _mismatch(content_digest, f"the dtype of {name}")
        columns[name] = values
    return columns


def _buffer_digest(buffers: list[memoryview]) -> bytes:
    """The BLAKE3 of the ordered bytes, the cited digest's value: hashed alone, from offset zero,
    since after a prefix that is not a whole number of BLAKE3's 1 KiB chunks its threads run three
    times slower."""
    size = sum(buffer.nbytes for buffer in buffers)
    if len(buffers) == 1:
        return bytes.fromhex(blake3_hex(stage_blake3_digest(buffers[0], threaded=size >= THREADED)))
    body = integrity_blake3(threaded=size >= THREADED)
    for buffer in buffers:
        body.update(buffer)
    return body.digest()


def _named_body(described: Mapping[str, Any], cited: str, body_digest: bytes) -> Any:
    """The artifact_id's hasher: FORM, the profile, the cited digest, then the bytes' BLAKE3."""
    named = identity_blake3(FORM)
    named.update(canonical({key: described[key] for key in ("kind", "shape", "columns")}))
    named.update(bytes.fromhex(blake3_hex(cited)))
    named.update(body_digest)
    return named


def _prove(
    known: dict[str, Any], body: bytes, content_digest: str, *, require_content: bool = False
) -> None:
    if require_content and body != bytes.fromhex(blake3_hex(content_digest)):
        raise _tampered(content_digest)
    if _named_body(known, content_digest, body).hexdigest() != known["artifact_id"]:
        raise _tampered(content_digest)


def _mismatch(content_digest: str, what: str) -> DataError:
    return DataError(
        f"the array {content_digest}'s body differs from its profile in {what}",
        code="data_layer.array_profile_mismatch",
    )


def _missing_body(content_digest: str) -> DataError:
    return DataError(
        f"the array {content_digest} has no body under blobs/; restore the data root",
        code="data_layer.array_missing",
    )


def _tampered(content_digest: str) -> DataError:
    return DataError(
        f"the array {content_digest}'s body does not prove its digest; restore the data root",
        code="data_layer.array_tampered",
    )


__all__ = [
    "CARRIED",
    "MEANING",
    "PACKED",
    "STAGED",
    "TYPE",
    "Described",
    "carry",
    "describe",
    "describe_packed",
    "digest",
    "import_carried",
    "keep",
    "keep_file",
    "keep_packed",
    "profile",
    "read_columns",
    "read_file",
    "read_packed",
    "settle",
]
