"""Admit immutable Panel bodies through the existing results writer and workspace holds."""

from __future__ import annotations

import io
import json
import weakref
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import nullcontext
from dataclasses import dataclass, field, replace
from datetime import date
from pathlib import Path
from sys import getsizeof
from typing import TYPE_CHECKING
from uuid import UUID

from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.domain_contracts.environment import file_trust
from alphalattice.capabilities.domain_contracts.spans import span
from alphalattice.control.workspace_runtime.content_store import (
    verified_array_read_scope,
    verified_request_proof,
    verified_request_value,
)
from alphalattice.control.workspace_runtime.verified_facts import (
    file_proof_observation,
    file_read_stamp,
    files_fact,
    full_proof,
    record_files_fact,
)
from alphalattice.foundation.data_layer.log import uuid7
from alphalattice.foundation.data_layer.root import (
    CatalogPartSources,
    catalog_part_sources,
    require_catalog_attachment,
    schema_text,
    statements,
)
from alphalattice.kernel import storage
from alphalattice.kernel.identity import (
    Stamp,
    identity_blake3,
    integrity_blake3,
    is_blake3,
    tagged_blake3,
)

if TYPE_CHECKING:
    from contextlib import AbstractContextManager
    from typing import Any, Protocol

    import pyarrow as pa

    from alphalattice.foundation.data_layer.log import HostLog

    class _PanelCommit(Protocol):
        @property
        def snapshot(self) -> int | None: ...

    class _PanelPort(Protocol):
        @property
        def root(self) -> Path: ...
        @property
        def catalog_identity(self) -> tuple[object, ...] | None: ...
        @property
        def lake(self) -> Any: ...
        @property
        def log(self) -> HostLog: ...
        @property
        def _writer(self) -> AbstractContextManager[object]: ...
        @property
        def _block(self) -> object | None: ...
        @property
        def _columns(self) -> dict[tuple[str, tuple[str, ...]], dict[str, str]]: ...

        def _catalog_columns(self, target: str) -> dict[str, str]: ...
        def publish_results(self, rows: Mapping[str, Any]) -> _PanelCommit: ...
        @property
        def panel_catalog_reader(self) -> Callable[[int], CatalogPartSources] | None: ...


PART_KIND = "feature_panel_part"
RECONCILIATION_KIND = "feature_panel_part_reconciliation"
FEATURE_INPUT_KIND = "feature_input_snapshot"
CLOSURE_KIND = "feature_panel_closure"
CLOSURE_PROOF_KIND = "feature_panel_closure_proof"
RETENTION_KIND = "feature_panel_retention_receipt"
PART_ROWS = "lake.results.panel_part"
BODY_ROWS = "lake.results.panel_body"
_HASH_BATCH_ROWS = 4096
_SEAL_READ_ROWS = 16 * _HASH_BATCH_ROWS
"""Rows a seal reads at once: it cuts them into canonical batches itself, so the read size never
moves a digest, and each fixed-width column's nulls are zeroed once per read, not per batch."""
_SEAL_PAD = 64
"""The alignment an Arrow stream pads a value buffer to: a variable-width column's batch carries
up to this many bytes of the values that follow it, as written from one chunk of the rows."""
_SEAL_SINK_BYTES = 1 << 22
"""Bytes the encoded stream gathers in C before one hash update, so the hash takes few large,
threaded updates instead of one call per buffer."""
_TABLES_HELD: weakref.WeakSet[_PanelPort] = weakref.WeakSet()


@dataclass(frozen=True, slots=True)
class PanelAdmission:
    """The immutable Panel artifact and the snapshot that admitted its body."""

    artifact_id: str
    catalog_snapshot: int
    written_body_digest: str | None = field(default=None, repr=False, compare=False)


@dataclass(frozen=True, slots=True)
class PanelStorageBinding:
    """The physical admission locator, independent of the semantic Panel identity."""

    artifact_id: str
    catalog_snapshot: int

    def to_payload(self) -> dict[str, object]:
        """Write the versioned binding of a direct Arrow part."""
        return {
            "format": "panel-arrow-v1",
            "artifact_id": self.artifact_id,
            "catalog_snapshot": self.catalog_snapshot,
        }

    @classmethod
    def from_payload(cls, value: object) -> PanelStorageBinding:
        """Refuse a malformed binding or an unknown storage form."""
        if isinstance(value, Mapping) and value.get("format") == "panel-arrow-v1":
            artifact_id = value.get("artifact_id")
            snapshot = value.get("catalog_snapshot")
            if isinstance(artifact_id, str) and type(snapshot) is int and snapshot > 0:
                try:
                    issued = UUID(artifact_id)
                except ValueError:
                    pass
                else:
                    if issued.version == 7 and str(issued) == artifact_id:
                        return cls(artifact_id, snapshot)
        raise ValueError("feature_panel.chunk_commitment_conflict: invalid storage binding")


@dataclass(frozen=True, slots=True)
class PanelReconciliation:
    """The original locator and the admission that now serves it on this machine."""

    source: PanelStorageBinding
    destination: PanelStorageBinding
    content_hash: str

    def to_payload(self) -> dict[str, object]:
        """Write the two locators and their shared logical chunk identity."""
        return {
            "source": self.source.to_payload(),
            "destination": self.destination.to_payload(),
            "content_hash": self.content_hash,
        }

    @classmethod
    def from_payload(cls, payload: str) -> PanelReconciliation:
        """Read the ledger's reconciliation with each locator's admission snapshot."""
        value = json.loads(payload)
        return cls(
            PanelStorageBinding.from_payload(value["source"]),
            PanelStorageBinding.from_payload(value["destination"]),
            value["content_hash"],
        )


def _reconciliation_key(artifact_id: str) -> str:
    return tagged_blake3(identity_blake3(artifact_id.encode("ascii")))


def panel_reconciliation(read: Callable[..., Any], artifact_id: str) -> PanelReconciliation | None:
    """Resolve a carried artifact ID to the one local admission recorded for it."""
    rows = read(
        "SELECT a.shape FROM artifact a JOIN definition_name d ON d.definition_id = a.type_id"
        " WHERE d.family = 'artifact_type' AND d.name = ? AND a.content_digest = ?",
        (RECONCILIATION_KIND, _reconciliation_key(artifact_id)),
    )
    if not rows:
        return None
    if len(rows) != 1:
        raise DataError(
            f"Panel part {artifact_id} has several reconciliations",
            code="data_layer.panel_incomplete",
        )
    record = PanelReconciliation.from_payload(rows[0][0])
    if record.source.artifact_id != artifact_id:
        raise DataError(
            f"Panel part {artifact_id} has a different reconciliation",
            code="data_layer.panel_incomplete",
        )
    return record


def panel_carried_locators(
    read: Callable[..., Any], binding: PanelStorageBinding
) -> list[PanelStorageBinding]:
    """Carry the locators that kept manifests and bindings can still name."""
    rows = read(
        "SELECT a.shape FROM artifact a JOIN definition_name d ON d.definition_id = a.type_id"
        " WHERE d.family = 'artifact_type' AND d.name = ?"
        " AND json_extract(a.shape, '$.destination.artifact_id') = ? ORDER BY a.content_digest",
        (RECONCILIATION_KIND, binding.artifact_id),
    )
    return [binding, *(PanelReconciliation.from_payload(row[0]).source for row in rows)]


@dataclass(frozen=True, slots=True)
class PanelFileSeal:
    """A compatibility body's existing logical and physical commitments."""

    kind: str
    content_hash: str
    schema_wire: bytes
    body_digest: str
    row_count: int
    storage_form: str = "parquet"

    @property
    def facts(self) -> _BodyFacts:
        """Return the admitted physical facts in catalog column order."""
        return self.schema_wire, self.body_digest, self.row_count, self.storage_form


type _BodyFacts = tuple[bytes, str, int, str]


def _descriptor_rows(entries: Sequence[tuple[str, str, str, _BodyFacts]]) -> pa.Table:
    import pyarrow as pa  # lazy: only Panel admission or read needs Arrow

    schema = pa.schema(
        [
            ("artifact_id", pa.string()),
            ("kind", pa.string()),
            ("content_hash", pa.string()),
            ("schema_wire", pa.binary()),
            ("body_digest", pa.string()),
            ("row_count", pa.int64()),
            ("storage_form", pa.string()),
        ]
    )
    return pa.Table.from_pylist(
        [
            dict(zip(schema.names, (artifact, kind, content_hash, *facts), strict=True))
            for artifact, kind, content_hash, facts in entries
        ],
        schema=schema,
    )


class _DigestSink(io.RawIOBase):
    """Hash one Arrow stream through a sink without retaining encoded batches."""

    def __init__(self, *, threaded: bool = False) -> None:
        super().__init__()
        self.digest = integrity_blake3(threaded=threaded)
        self.size = 0

    def writable(self) -> bool:
        return True

    def tell(self) -> int:
        return self.size

    def write(self, payload: bytes, /) -> int:
        self.digest.update(payload)
        self.size += len(payload)
        return len(payload)


def _array_seal(rows: pa.Table) -> tuple[str, int]:
    """Hash exact typed values, with no dependence on the input's batch cuts."""
    digest, size, _ = _stream_seal(rows.schema, rows.to_batches(max_chunksize=_SEAL_READ_ROWS))
    return digest, size


def _array_seal_as(
    rows: pa.Table, stored: str, canonical: tuple[str, int] | None = None
) -> tuple[str, int]:
    """The seal of `rows` that a stored digest names: the canonical one, or, where that differs,
    the seal the same rows took before a feed's cut stopped moving it (`_feed_cut_seal`) in a
    layout an earlier writer fed: this table's own, one chunk, or a batch of its own buffers at
    every canonical batch (`_own_cuts`), when that is `stored`. Any other mismatch stays the
    canonical seal, so each reader refuses it with its own code. `canonical` is that seal when
    already taken."""
    canonical = _array_seal(rows) if canonical is None else canonical
    if canonical[0] == stored:
        return canonical
    digest, size, _ = _feed_cut_seal(rows.schema, rows.to_batches(max_chunksize=_SEAL_READ_ROWS))
    if digest != stored:
        whole = rows.combine_chunks().to_batches(max_chunksize=_SEAL_READ_ROWS)
        digest, size, _ = _feed_cut_seal(rows.schema, whole)
    for cut in (_HASH_BATCH_ROWS, _SEAL_READ_ROWS):
        if digest != stored:
            own = _own_cuts(rows.to_batches(max_chunksize=_SEAL_READ_ROWS), cut)
            digest, size, _ = _feed_cut_seal(rows.schema, own)
    return (digest, size) if digest == stored else canonical


def _stream_seal(
    schema: pa.Schema,
    batches: Iterable[pa.RecordBatch],
    *,
    follow: bool = True,
    carry: bool = False,
) -> tuple[str, int, int]:
    """Apply the admission encoding to an ordered, bounded Arrow stream; without `follow`, the
    encoding before it, which only `_feed_cut_seal` asks for. With `carry`, each batch's
    following bytes are read from every row after it, as an earlier writer that sealed one
    buffer wrote them: the rows are carried until those bytes arrive, which only the
    compatibility read of such a digest asks for (`_verify_panel_seal`)."""
    import pyarrow as pa  # lazy: only Panel admission or read needs Arrow

    sink = _DigestSink(threaded=True)
    tail = None
    count = 0
    with (
        pa.PythonFile(sink, mode="w") as raw,
        pa.BufferedOutputStream(raw, buffer_size=_SEAL_SINK_BYTES) as stream,
        pa.ipc.new_stream(stream, schema) as writer,
    ):
        for batch in batches:
            table = _zero_fixed_width_nulls(pa.Table.from_batches([batch], schema=schema))
            count += table.num_rows
            if tail is not None:
                table = pa.concat_tables([tail, table])
            # A full batch is written once the next canonical batch's rows have arrived: what
            # follows it is read from those rows alone, so at most two batches are carried.
            while table.num_rows >= (_HASH_BATCH_ROWS << follow) and (
                not carry or _owed_arrived(table)
            ):
                following = table.slice(_HASH_BATCH_ROWS, None if carry else _HASH_BATCH_ROWS)
                _write_seal_batch(writer, table.slice(0, _HASH_BATCH_ROWS), following, follow)
                table = table.slice(_HASH_BATCH_ROWS)
            # The carried rows stay the slices they are; the encoding before kept its own copy.
            tail = (table if follow else table.combine_chunks()) if table.num_rows else None
        while tail is not None:  # the rows ended: what follows each batch is what is left
            following = tail.slice(_HASH_BATCH_ROWS, None if carry else _HASH_BATCH_ROWS)
            _write_seal_batch(writer, tail.slice(0, _HASH_BATCH_ROWS), following, follow)
            rest = tail.slice(_HASH_BATCH_ROWS)
            tail = rest if rest.num_rows else None
    return tagged_blake3(sink.digest), sink.size, count


def _owed_arrived(table: pa.Table) -> bool:
    """Whether the rows after the first canonical batch hold every following byte its null-free
    variable-width columns owe (`_owed`)."""
    head, rest = table.slice(0, _HASH_BATCH_ROWS), table.slice(_HASH_BATCH_ROWS)
    for index, column in enumerate(head.columns):
        if _elementwise(column.type) or column.null_count or not (owed := _owed(column)):
            continue
        if len(_following_bytes(rest.column(index), owed)) < owed:
            return False
    return True


def _feed_cut_seal(schema: pa.Schema, batches: Iterable[pa.RecordBatch]) -> tuple[str, int, int]:
    """The seal as it was written before this build: a null-free text batch cut by its feed wrote
    no following values. Only the compatibility reads use it, for a digest stored then; no write
    does. It stays while such digests can exist."""
    return _stream_seal(schema, batches, follow=False)


def _own_cuts(
    batches: Iterable[pa.RecordBatch], size: int = _HASH_BATCH_ROWS
) -> Iterator[pa.RecordBatch]:
    """The same rows cut every `size` rows into batches that hold their own buffers, as an
    earlier writer fed from reads of that size wrote them; each row is copied once, a cut at a
    time, so the stream stays bounded."""
    import numpy as np  # lazy: the row order a copy takes
    import pyarrow as pa  # lazy: only Panel admission or read needs Arrow

    held = None
    for batch in batches:
        table = pa.Table.from_batches([batch])
        table = table if held is None else pa.concat_tables([held, table])
        while table.num_rows >= size:
            cut = table.slice(0, size)
            yield cut.take(pa.array(np.arange(cut.num_rows))).combine_chunks().to_batches()[0]
            table = table.slice(size)
        held = table if table.num_rows else None
    if held is not None:
        yield held.take(pa.array(np.arange(held.num_rows))).combine_chunks().to_batches()[0]


def _masked_take(column: pa.Array) -> pa.Array:
    """The column with its bytes under nulls zeroed: each row taken by its own index, a null
    index wherever the row is null."""
    import numpy as np  # lazy: build the ordered indices carrying the validity mask
    import pyarrow as pa  # lazy: only Panel admission or read needs Arrow

    indices: np.ndarray[Any, np.dtype[np.int32]] = np.arange(len(column), dtype=np.int32)
    return column.take(pa.array(indices, mask=column.is_null().to_numpy(zero_copy_only=False)))


def _elementwise(kind: pa.DataType) -> bool:
    """A type whose values sit one per slot in one data buffer, so zeroing them under nulls is
    the same over any cut of the rows."""
    import pyarrow as pa  # lazy: only Panel admission or read needs Arrow

    return bool(
        pa.types.is_boolean(kind)
        or pa.types.is_integer(kind)
        or pa.types.is_floating(kind)
        or pa.types.is_temporal(kind)
    )


def _zero_fixed_width_nulls(rows: pa.Table) -> pa.Table:
    """Zero each fixed-width column's bytes under its nulls, over any number of rows at once.

    Elementwise, so a later cut into canonical batches writes the bytes a per-batch take
    writes; a variable-width column is left to `_write_seal_batch`, whose offsets and data a
    cut would not keep."""
    import pyarrow as pa  # lazy: only Panel admission or read needs Arrow

    batch = rows.combine_chunks()
    if not any(column.null_count and _elementwise(column.type) for column in batch.columns):
        return batch
    return pa.Table.from_arrays(
        [
            _zeroed_under_nulls(column.chunk(0))
            if column.null_count and _elementwise(column.type)
            else column
            for column in batch.columns
        ],
        schema=batch.schema,
    )


def _zeroed_under_nulls(column: pa.Array) -> pa.Array:
    """What `_masked_take` gives an elementwise column, without the index array: its values with
    zero in each null slot, under its own validity."""
    import pyarrow as pa  # lazy: only Panel admission or read needs Arrow
    import pyarrow.compute as pc  # lazy: only Panel admission or read needs Arrow

    zero = (
        pa.scalar(False)
        if pa.types.is_boolean(column.type)
        else pa.array([0], pa.int64() if column.type.bit_width == 64 else pa.int32()).view(
            column.type
        )[0]  # zero bytes, the slot a null index takes
    )
    values = pc.fill_null(column, zero)
    return pa.Array.from_buffers(
        column.type,
        len(column),
        [pc.is_valid(column).buffers()[1], values.buffers()[1]],
        null_count=column.null_count,
    )


def _write_seal_batch(writer: Any, rows: pa.Table, following: pa.Table, follow: bool) -> None:
    """Write one canonical batch as its rows write from one chunk: its variable-width columns'
    bytes under nulls zeroed here, its fixed-width columns' already (`_zero_fixed_width_nulls`),
    and each null-free variable-width column followed by the values of the rows after it, up to
    the stream's padding (`_followed_values`); without `follow`, as a feed cut it before."""
    import pyarrow as pa  # lazy: only Panel admission or read needs Arrow

    batch = rows.combine_chunks()
    arrays = [column.chunk(0) for column in batch.columns]
    written = [
        array
        if _elementwise(array.type) or not (array.null_count or follow)
        else _masked_take(array)
        if array.null_count
        else _followed_values(array, following.column(index))
        for index, array in enumerate(arrays)
    ]
    if any(new is not old for new, old in zip(written, arrays, strict=True)):
        batch = pa.Table.from_arrays(written, schema=batch.schema)
    writer.write_table(batch)


def _value_bytes(column: pa.Array) -> tuple[int, int]:
    """Where a variable-width column's values sit in its data buffer: first and end byte."""
    offsets = _offsets(column)
    return int(offsets[0].as_py()), int(offsets[len(offsets) - 1].as_py())


def _offsets(column: pa.Array) -> pa.Array:
    """A variable-width column's value offsets, one more than its rows, as an Arrow array."""
    import pyarrow as pa  # lazy: only Panel admission or read needs Arrow

    kind = pa.int64() if pa.types.is_large_string(column.type) else pa.int32()
    return pa.Array.from_buffers(
        kind, len(column) + 1, [None, column.buffers()[1]], offset=column.offset
    )


def _owed(column: pa.ChunkedArray | pa.Array) -> int:
    """Bytes of the following values a null-free variable-width batch carries written from one
    chunk: an Arrow stream writes a view's values on to the next padding boundary."""
    chunks = column.chunks if hasattr(column, "chunks") else [column]
    spans = [_value_bytes(chunk) for chunk in chunks]
    return -sum(end - first for first, end in spans) % _SEAL_PAD


def _following_bytes(column: pa.ChunkedArray, limit: int) -> bytes:
    """The first `limit` value bytes of the rows in `column`, in order across its chunks, each
    null row's span read as empty, as `_write_seal_batch` writes it. Only the leading rows read
    are masked, in a slice that doubles until it holds the bytes owed; nothing when none are."""

    def leading(chunk: pa.Array, rows: int) -> tuple[pa.Array, int, int]:
        head = chunk.slice(0, rows)
        head = _masked_take(head) if head.null_count else head
        return (head, *_value_bytes(head))

    found = b""
    for chunk in column.chunks if limit > 0 else ():
        rows = max(1, limit - len(found))
        head, first, end = leading(chunk, rows)
        while end - first < limit - len(found) and rows < len(chunk):
            rows += rows  # the slice doubles until it holds the bytes owed or the whole chunk
            head, first, end = leading(chunk, rows)
        if end > first:
            found += head.buffers()[2][first : min(end, first + limit - len(found))].to_pybytes()
        if len(found) >= limit:
            break
    return found


def _followed_values(column: pa.Array, following: pa.ChunkedArray) -> pa.Array:
    """A null-free variable-width batch whose written values end as one chunk of the rows ends
    them: its own values, then the following rows' first bytes up to the padding boundary (none
    after the last row). A view that already writes those same bytes is kept as it is."""
    import pyarrow as pa  # lazy: only Panel admission or read needs Arrow
    import pyarrow.compute as pc  # lazy: rebase the batch's offsets when its values are copied

    first, end = _value_bytes(column)
    data = column.buffers()[2]
    owed = _following_bytes(following, _owed(column))
    size = 0 if data is None else data.size
    written = min(end + _owed(column), size) - end  # what the stream writes past the values now
    if written == len(owed) and (not owed or data[end : end + written].to_pybytes() == owed):
        return column
    offsets = _offsets(column)
    rebased = pc.subtract(offsets, pa.scalar(first, offsets.type))
    values = (b"" if data is None else data[first:end].to_pybytes()) + owed
    return pa.Array.from_buffers(
        column.type, len(column), [None, rebased.buffers()[1], pa.py_buffer(values)]
    )


def _column(name: str) -> str:
    return "value_" + name.encode("utf-8").hex()


def _column_type(field: pa.Field) -> str:
    import pyarrow as pa  # lazy: only Panel admission or read needs Arrow

    known = {
        pa.date32(): "DATE",
        pa.string(): "VARCHAR",
        pa.large_string(): "VARCHAR",
        pa.float64(): "DOUBLE",
        pa.int64(): "BIGINT",
        pa.bool_(): "BOOLEAN",
    }
    if field.type not in known:
        raise DataError(
            f"Panel column {field.name} has no admitted storage type for {field.type}",
            code="data_layer.panel_column_type_invalid",
        )
    return known[field.type]


def _tables(port: _PanelPort, schema: pa.Schema | None = None) -> None:
    """Install each catalog table once. Add the whole part's missing columns in one commit."""
    run = port.lake.execute
    tables = ("panel_body", "panel_part")
    expected = len(tables)
    if port in _TABLES_HELD:
        installed = expected
    else:
        installed = storage.first(
            run(
                "SELECT count(*) FROM duckdb_tables() WHERE database_name = 'lake'"
                " AND schema_name = 'results' AND table_name IN (?, ?)",
                tables,
            )
        )[0]
    fields = port._catalog_columns(PART_ROWS) if installed == expected else {}
    added = [
        (_column(field.name), _column_type(field))
        for field in schema or ()
        if _column(field.name) not in fields
    ]
    if installed == expected and not added:
        _TABLES_HELD.add(port)
        return
    with storage.transaction(port.lake):
        if installed != expected:
            for sql in statements(schema_text("panel.sql")):
                run(sql).complete()
        for column, kind in added:
            run(f"ALTER TABLE {PART_ROWS} ADD COLUMN {column} {kind}").complete()
    port._columns.pop((PART_ROWS, ()), None)
    _TABLES_HELD.add(port)


def _register(port: _PanelPort, kind: str) -> int:
    log = port.log
    key = {"family": "artifact_type", "name": kind}
    current = log.read(
        "SELECT version FROM definition_current WHERE family = ? AND name = ?",
        ("artifact_type", kind),
    )
    if current:
        return int(current[0][0])
    if kind == RECONCILIATION_KIND:
        spec = {"storage": "none", "table": None, "retention": "forever"}
        meaning = "An original Feature Panel locator reconciled to this machine's exact admission."
    else:
        spec = {"storage": "table", "table": "results.panel_body", "retention": "while_active"}
        meaning = "An admitted Feature Panel body."
    attrs = key | {"version": 1}
    definition = attrs | {"spec": spec, "status": "standard", "owner": "host"}
    log.record(
        "definition.registered",
        ("definition", "artifact_type/" + kind),
        attrs,
        text=json.dumps(definition | {"text": meaning}, sort_keys=True),
        node="host",
    )
    return 1


def _existing(port: _PanelPort, kind: str, content_hash: str, storage_form: str) -> tuple | None:
    found = storage.first(
        port.lake.execute(
            f"SELECT artifact_id, schema_wire, body_digest, row_count, storage_form,"
            f" count(*) OVER () FROM {BODY_ROWS}"
            " WHERE kind = ? AND content_hash = ? AND (kind <> ? OR storage_form = ?) LIMIT 1",
            (kind, content_hash, PART_KIND, storage_form),
        )
    )
    if found is not None and found[-1] != 1:
        raise DataError("Panel part has several admissions", code="data_layer.panel_incomplete")
    return found[:-1] if found is not None else None


def _admissions(port: _PanelPort, keys: Sequence[tuple[str, str, str]]) -> list[tuple | None]:
    """Each (kind, content_hash, storage_form)'s admission in one read, in the order given:
    `_existing`'s row with its admissions' count last, or None."""
    kinds, hashes, forms = (list(column) for column in zip(*keys, strict=True))
    facts = port.lake.sql(
        "SELECT k.ordinal, b.artifact_id, b.schema_wire, b.body_digest, b.row_count,"
        " b.storage_form, count(*) OVER (PARTITION BY k.ordinal) FROM (SELECT"
        " unnest(?::VARCHAR[]) AS kind, unnest(?::VARCHAR[]) AS content_hash,"
        " unnest(?::VARCHAR[]) AS storage_form, unnest(range(?)) AS ordinal) k"
        f" JOIN {BODY_ROWS} b ON b.kind = k.kind AND b.content_hash = k.content_hash"
        " AND (b.kind <> ? OR b.storage_form = k.storage_form)"
        " WHERE b.content_hash IN (SELECT unnest(?::VARCHAR[]))",
        params=(kinds, hashes, forms, len(keys), PART_KIND, hashes),
    ).to_arrow_table()
    found: dict[int, tuple] = {}
    columns = [column.to_numpy(zero_copy_only=False) for column in facts.columns]
    for ordinal, *held in zip(*columns, strict=True):
        found.setdefault(int(ordinal), tuple(held))
    return [found.get(ordinal) for ordinal in range(len(keys))]


def _collected(port: _PanelPort, keys: Sequence[tuple[str, str, str]]) -> set[int]:
    """The positions in `keys` whose part was collected (`_require_uncollected`), in one read."""
    wanted = [[kind, content_hash, form == "arrow"] for kind, content_hash, form in keys]
    return {
        int(row[0])
        for row in port.log.read(
            "SELECT DISTINCT k.key FROM json_each(?) k JOIN definition d"
            " ON d.family = 'artifact_type' AND d.name = json_extract(k.value, '$[0]')"
            " JOIN artifact a ON d.definition_id = a.type_id AND d.version = a.type_version"
            " AND a.content_digest = json_extract(k.value, '$[1]') WHERE (d.name <> ? OR"
            " (json_extract(a.shape, '$.body_bytes') IS NOT NULL) = json_extract(k.value, '$[2]'))",
            (json.dumps(wanted), PART_KIND),
        )
    }


def _name(
    port: _PanelPort,
    *,
    artifact_id: str,
    kind: str,
    content_hash: str,
    catalog_snapshot: int | None,
    row_count: int,
    workspace: str | None,
    body_bytes: int | None = None,
) -> PanelAdmission:
    log = port.log
    held = log.read("SELECT body_state, shape FROM artifact WHERE artifact_id = ?", (artifact_id,))
    if held:
        state, shape = held[0]
        if state != "present":
            raise DataError("The Panel part was collected", code="data_layer.panel_collected")
        snapshot = int(json.loads(shape)["catalog_snapshot"])
        if workspace is not None and not log.read(
            "SELECT 1 FROM live_ref WHERE artifact_id = ?"
            " AND root_kind = 'workspace' AND root_id = ?",
            (artifact_id, workspace),
        ):
            log.record("artifact.held", ("artifact", artifact_id), {}, workspace=workspace)
            log.flush()
        return PanelAdmission(artifact_id, snapshot)
    if catalog_snapshot is None:
        # A retry may find its committed descriptor after a stop before its artifact event.
        previous = log.read(
            "SELECT json_extract(e.attrs, '$.catalog_snapshot') FROM event e,"
            " json_each(e.attrs, '$.artifact_ids') a"
            " WHERE e.type IN ("
            "SELECT type FROM event_type_name WHERE named = 'admission.committed')"
            " AND a.value = ? ORDER BY seq LIMIT 1",
            (artifact_id,),
        )
        if not previous:
            raise DataError(
                "Panel part has no committed admission", code="data_layer.panel_incomplete"
            )
        catalog_snapshot = int(previous[0][0])
    log.record(
        "artifact.produced",
        ("artifact", artifact_id),
        {
            "type": kind,
            "type_version": _register(port, kind),
            "identity_kind": "content",
            "storage": "table",
            "meaning": "An admitted Feature Panel body.",
            "content_digest": content_hash,
            "shape": {
                "catalog_snapshot": catalog_snapshot,
                **({"body_bytes": body_bytes} if body_bytes is not None else {}),
            },
            "row_count": row_count,
            "held": workspace is not None,
        },
        workspace=workspace,
        node="host",
    )
    log.flush()
    return PanelAdmission(artifact_id, catalog_snapshot)


def _require_uncollected(port: _PanelPort, kind: str, content_hash: str, storage_form: str) -> None:
    if port.log.read(
        "SELECT 1 FROM artifact a JOIN definition d"
        " ON d.definition_id = a.type_id AND d.version = a.type_version"
        " WHERE d.family = 'artifact_type' AND d.name = ? AND a.content_digest = ?"
        " AND (d.name <> ? OR (json_extract(a.shape, '$.body_bytes') IS NOT NULL) = ?)",
        (kind, content_hash, PART_KIND, storage_form == "arrow"),
    ):
        raise DataError("The Panel part was collected", code="data_layer.panel_collected")


def _kept_panel_body_bytes(port: _PanelPort, artifact_id: str, rows: pa.Table, digest: str) -> int:
    """Keep the first receipt for the same typed Panel values and exact schema."""
    query, parameters, schema = panel_part_projection(artifact_id, rows.schema)
    kept = port.lake.sql(query, params=parameters).to_arrow_table()
    kept = kept.rename_columns(schema.names).cast(schema)
    kept_digest, kept_bytes = _array_seal_as(kept, digest)
    receipt = "materialization_receipt_hash"
    if (
        kept_digest != digest
        or receipt not in schema.names
        or _array_seal(kept.drop_columns([receipt])) != _array_seal(rows.drop_columns([receipt]))
    ):
        raise DataError(
            "Panel part commitment conflict", code="data_layer.panel_commitment_conflict"
        )
    return kept_bytes


def record_panel_reconciliation(
    port: _PanelPort,
    source: PanelStorageBinding,
    destination: PanelStorageBinding,
    content_hash: str,
) -> None:
    """Keep one immutable translation after the destination admits an exact carried body."""
    if source == destination:
        return
    log = port.log
    with log.unit():
        proposed = PanelReconciliation(source, destination, content_hash)
        previous = panel_reconciliation(log.read, source.artifact_id)
        if previous == proposed:
            return
        if previous is not None or log.read(
            "SELECT 1 FROM artifact WHERE artifact_id = ?", (source.artifact_id,)
        ):
            raise DataError(
                f"Panel part {content_hash} cannot reconcile source {source.artifact_id}",
                code="data_layer.panel_commitment_conflict",
            )
        log.record(
            "artifact.produced",
            ("artifact", uuid7()),
            {
                "type": RECONCILIATION_KIND,
                "type_version": _register(port, RECONCILIATION_KIND),
                "identity_kind": "content",
                "storage": "none",
                "meaning": "An exact Feature Panel admission reconciled at the copy boundary.",
                "content_digest": _reconciliation_key(source.artifact_id),
                "shape": proposed.to_payload(),
                "used": [destination.artifact_id],
            },
            node="host",
        )


def publish_panel_part(
    port: _PanelPort,
    rows: pa.Table,
    *,
    content_hash: str,
    workspace: str | None,
    carried_digest: str | None = None,
) -> PanelAdmission:
    """Admit one Arrow part and its descriptor as one results commit."""
    import numpy as np  # lazy: build ordered row offsets on direct Arrow admission
    import pyarrow as pa  # lazy: only Panel admission or read needs Arrow

    if not is_blake3(content_hash) or rows.num_rows == 0:
        raise DataError("Invalid sealed Panel part", code="data_layer.panel_part_invalid")
    schema = rows.schema.serialize().to_pybytes()
    digest, body_bytes = _array_seal(rows)  # every admission records the canonical seal
    if (
        carried_digest is not None
        and carried_digest != _array_seal_as(rows, carried_digest, (digest, body_bytes))[0]
    ):
        raise DataError(
            f"Panel part commitment conflict: {content_hash}",
            code="data_layer.panel_commitment_conflict",
        )
    with port._writer:
        if port._block is not None:
            raise DataError(
                "Panel publication needs its committed snapshot",
                code="data_layer.panel_admission_unsettled",
            )
        _tables(port)
        held = _existing(port, PART_KIND, content_hash, "arrow")
        if held is not None:
            artifact_id, sealed_schema, sealed_digest, sealed_rows, storage_form = held
            if (sealed_schema, sealed_rows, storage_form) != (schema, rows.num_rows, "arrow") or (
                carried_digest is not None
                and sealed_digest != _array_seal_as(rows, sealed_digest, (digest, body_bytes))[0]
            ):
                raise DataError(
                    f"Panel part commitment conflict: {content_hash}",
                    code="data_layer.panel_commitment_conflict",
                )
            if carried_digest is not None:
                require_catalog_attachment(port.root, port.catalog_identity)
                verify_panel_body(
                    port.lake,
                    artifact_id,
                    rows.schema,
                    sealed_digest,
                    sealed_rows,
                    root=port.root,
                    catalog=(port.catalog_identity, port.panel_catalog_reader),
                )
                require_catalog_attachment(port.root, port.catalog_identity)
            elif sealed_digest != digest:
                body_bytes = _kept_panel_body_bytes(port, artifact_id, rows, sealed_digest)
            snapshot = None
        else:
            _require_uncollected(port, PART_KIND, content_hash, "arrow")
            _tables(port, rows.schema)
            artifact_id = uuid7()
            descriptor = _descriptor_rows(
                [(artifact_id, PART_KIND, content_hash, (schema, digest, rows.num_rows, "arrow"))]
            )
            values = rows.rename_columns([_column(name) for name in rows.column_names])
            values = values.append_column(
                "artifact_id", pa.repeat(pa.scalar(artifact_id), rows.num_rows)
            ).append_column("row_no", pa.array(np.arange(rows.num_rows, dtype=np.int64)))
            commit = port.publish_results({"panel_body": descriptor, "panel_part": values})
            snapshot = commit.snapshot
        admission = _name(
            port,
            artifact_id=artifact_id,
            kind=PART_KIND,
            content_hash=content_hash,
            catalog_snapshot=snapshot,
            row_count=rows.num_rows,
            workspace=workspace,
            body_bytes=body_bytes,
        )
        return replace(admission, written_body_digest=digest) if snapshot is not None else admission


def admit_panel_files(port: _PanelPort, seals: Sequence[PanelFileSeal], *, workspace: str) -> None:
    """Commit compatibility descriptors in one results admission, with no second body."""
    if not seals:
        return
    # A publication can cite the same part twice through a retained projection.
    unique: dict[tuple[str, str], PanelFileSeal] = {}
    for seal in seals:
        key = seal.kind, seal.content_hash
        if key in unique and unique[key] != seal:
            raise DataError(
                "Panel part commitment conflict", code="data_layer.panel_commitment_conflict"
            )
        unique[key] = seal

    with port._writer:
        if port._block is not None:
            raise DataError(
                "Panel publication needs its committed snapshot",
                code="data_layer.panel_admission_unsettled",
            )
        _tables(port)
        names: dict[tuple[str, str], str] = {}
        fresh = []
        keys = [(*key, seal.storage_form) for key, seal in unique.items()]
        admissions = _admissions(port, keys)
        absent = [at for at, held in enumerate(admissions) if held is None]
        found = _collected(port, [keys[at] for at in absent]) if absent else set()
        collected = {absent[at] for at in found}
        for at, ((key, seal), held) in enumerate(zip(unique.items(), admissions, strict=True)):
            if held is None:
                if at in collected:
                    raise DataError(
                        "The Panel part was collected", code="data_layer.panel_collected"
                    )
                artifact_id = uuid7()
                fresh.append((artifact_id, *key, seal.facts))
            elif held[-1] != 1:
                raise DataError(
                    "Panel part has several admissions", code="data_layer.panel_incomplete"
                )
            else:
                artifact_id, *facts = held[:-1]
                if tuple(facts) != seal.facts:
                    raise DataError(
                        "Panel part commitment conflict",
                        code="data_layer.panel_commitment_conflict",
                    )
            names[key] = artifact_id
        snapshot = None
        if fresh:
            snapshot = port.publish_results({"panel_body": _descriptor_rows(fresh)}).snapshot
        minted = {entry[0] for entry in fresh}
        with port.log.unit():
            for key, seal in unique.items():
                artifact_id = names[key]
                _name(
                    port,
                    artifact_id=artifact_id,
                    kind=seal.kind,
                    content_hash=seal.content_hash,
                    catalog_snapshot=snapshot if artifact_id in minted else None,
                    row_count=seal.row_count,
                    workspace=workspace,
                )


def panel_part_projection(
    artifact_id: str,
    schema: pa.Schema,
    *,
    columns: Sequence[str] | None = None,
    start_session: date | None = None,
    end_session: date | None = None,
    sessions: Sequence[date] | None = None,
    listings: Sequence[str] | None = None,
) -> tuple[str, list[Any], pa.Schema]:
    """Select sealed columns and cells without changing the original row order."""
    import pyarrow as pa  # lazy: only Panel admission or read needs Arrow

    selected = schema.names if columns is None else list(columns)
    filters = (
        ("session_date", ">= ?", start_session),
        ("session_date", "<= ?", end_session),
        ("session_date", "IN (SELECT unnest(?::DATE[]))", sessions),
        ("listing_id", "IN (SELECT unnest(?::VARCHAR[]))", listings),
    )
    required = set(selected) | {name for name, _, value in filters if value is not None}
    if not selected or len(set(selected)) != len(selected) or required - set(schema.names):
        raise DataError(
            f"Panel part {artifact_id} has an invalid projection: {selected!r}",
            code="data_layer.panel_projection_invalid",
        )
    projected = pa.schema([schema.field(name) for name in selected], metadata=schema.metadata)
    predicate = ["artifact_id = ?"]
    parameters: list[Any] = [artifact_id]
    for name, operation, value in filters:
        if value is not None:
            predicate.append(f"{_column(name)} {operation}")
            parameters.append(value if isinstance(value, date) else list(value))
    physical = ", ".join(_column(name) for name in selected)
    where = " AND ".join(predicate)
    return (
        f"SELECT {physical} FROM {PART_ROWS} WHERE {where} ORDER BY row_no",
        parameters,
        projected,
    )


type _PanelFiles = tuple[tuple[Path, Stamp], ...]


def _catalog_file_version(path: Path) -> Stamp:
    """The file identity and stat facts for an immutable DuckLake data or delete file."""
    with path.open("rb") as handle:
        return file_read_stamp(handle)


def _panel_files(reader: Any, artifact_id: str, row_count: int) -> _PanelFiles | None:
    """Name the exact immutable DuckLake files and delete masks serving a part."""
    with span("verify", "panel_body_inventory"):
        facts = storage.first(
            reader.execute(
                "WITH held AS (SELECT filename, count(*) AS extent"
                f" FROM {PART_ROWS} WHERE artifact_id = ? GROUP BY filename),"
                " matched AS (SELECT held.extent, f.data_file, f.delete_file FROM held"
                " LEFT JOIN ducklake_list_files('lake', 'panel_part', schema => 'results') f"
                " ON f.data_file = held.filename),"
                " paths AS (SELECT data_file AS path FROM matched WHERE data_file IS NOT NULL"
                " UNION SELECT delete_file FROM matched WHERE delete_file IS NOT NULL)"
                " SELECT CASE WHEN sum(extent) = ? AND bool_and(data_file IS NOT NULL)"
                " THEN (SELECT list(path ORDER BY path) FROM paths) END FROM matched",
                (artifact_id, row_count),
            )
        )
        # Inline rows have no immutable file stamp to reuse.
        files = (
            None
            if facts is None or facts[0] is None
            else tuple((path, _catalog_file_version(path)) for path in map(Path, facts[0]))
        )
        return files


def _body_conflict(artifact_id: str) -> DataError:
    return DataError(
        f"Panel part commitment conflict: {artifact_id}",
        code="data_layer.panel_commitment_conflict",
    )


def require_panel_files(artifact_id: str, files: _PanelFiles | None) -> None:
    """Refuse a physical body that changed while the transaction read it."""
    if files is not None and any(_catalog_file_version(path) != stamp for path, stamp in files):
        raise _body_conflict(artifact_id)


type _PanelCatalog = tuple[tuple[object, ...] | None, Callable[[int], CatalogPartSources] | None]


def _panel_admissions(
    reader: Any, root: Path, catalog: _PanelCatalog
) -> tuple[tuple[object, ...], CatalogPartSources]:
    """Bind the active Panel files to their exact committed admissions without reading rows."""
    attachment, read = catalog
    if attachment is None:
        return (), ()
    at = storage.first(reader.execute("SELECT max(snapshot_id) FROM lake.snapshots()"))[0]
    key = (str(root), attachment)

    def admitted() -> CatalogPartSources:
        with span("verify", "panel_admission_inventory"):
            if read is not None:
                return read(at)
            return catalog_part_sources(
                root / "machine" / "catalog.sqlite", "results.panel_part", at, native=reader
            )

    return key, verified_request_value(
        ("panel-admission-inventory", *key, at),
        admitted,
        nbytes=lambda rows: (
            getsizeof(rows)
            + sum(
                getsizeof(artifact) + getsizeof(paths) + sum(map(getsizeof, paths))
                for artifact, paths, _ in rows
            )
        ),
        file_snapshot=(str(root),),
    )


def _admitted_panel_paths(
    parts: CatalogPartSources, artifact_id: str, row_count: int
) -> tuple[str, ...]:
    return next(
        (paths for name, paths, extent in parts if name == artifact_id and extent == row_count),
        (),
    )


def _observe_panel_body(
    root: Path, paths: tuple[str, ...]
) -> tuple[_PanelFiles, bool, Path | None]:
    files = []
    complete = True
    unsettled = None
    for path in (root / name for name in paths):
        exists, stamp, settled = file_proof_observation(path)
        if not exists:
            raise FileNotFoundError(path)
        if stamp is None:
            complete = False
            stamp = _catalog_file_version(path)
        elif not settled:
            unsettled = path
        files.append((path, stamp))
    return tuple(files), complete and unsettled is None, unsettled if complete else None


def _carried_panel_kind(
    attachment: tuple[object, ...], artifact: str, schema: bytes, row_count: int
) -> str:
    """The kept fact a Panel body's proof leaves beside its files' digests: its sealed digest
    under this catalog, artifact, extent and schema wire."""
    schema_digest = tagged_blake3(identity_blake3(schema))
    return json.dumps(
        ["panel-body-seal-v1", repr(attachment), artifact, row_count, schema_digest],
        separators=(",", ":"),
    )


def _panel_proof_key(
    attachment: tuple[object, ...],
    artifact: str,
    schema: bytes,
    digest: str,
    row_count: int,
    files: _PanelFiles,
) -> tuple[object, ...]:
    return "panel-body", attachment, artifact, digest, row_count, schema, files


def require_panel_extents(
    reader: Any, root: Path, extents: Sequence[tuple[str, int]], catalog: _PanelCatalog
) -> None:
    """Verify descriptor extents and retain the immutable file inventory for body readers."""
    if not extents:
        return
    with verified_array_read_scope():
        _, parts = ((), ()) if full_proof() else _panel_admissions(reader, root, catalog)
        active = {}
        for artifact, count in extents:
            paths = _admitted_panel_paths(parts, artifact, count)
            if paths:
                files, _, _ = _observe_panel_body(root, paths)
                require_panel_files(artifact, files)
            else:
                active[artifact] = count
        if active:
            invalid = storage.first(
                reader.execute(
                    "WITH requested AS (SELECT unnest(?::VARCHAR[]) AS artifact_id,"
                    " unnest(?::BIGINT[]) AS extent),"
                    f" observed AS (SELECT artifact_id, count(*) AS extent FROM {PART_ROWS}"
                    " WHERE artifact_id IN (SELECT artifact_id FROM requested)"
                    " GROUP BY artifact_id)"
                    " SELECT r.artifact_id FROM requested r"
                    " LEFT JOIN observed o USING (artifact_id)"
                    " WHERE o.extent IS DISTINCT FROM r.extent"
                    " ORDER BY r.artifact_id LIMIT 1",
                    (list(active), list(active.values())),
                )
            )
            if invalid is not None:
                raise ValueError(f"feature_panel.chunk_commitment_conflict: {invalid[0]}")


def verify_panel_body(
    reader: Any,
    artifact_id: str,
    schema: pa.Schema,
    digest: str,
    row_count: int,
    *,
    root: Path | None = None,
    catalog: _PanelCatalog | None = None,
) -> _PanelFiles | None:
    """Check the ordered catalog values against their seal before a projected read."""
    if root is not None and catalog is not None:
        # A full proof has its own memo. Its first check still reads the body.
        with verified_array_read_scope():
            attachment, admitted = _panel_admissions(reader, root, catalog)
            paths = _admitted_panel_paths(admitted, artifact_id, row_count)
            if paths:
                files, settled, unsettled_file = _observe_panel_body(root, paths)
                schema_wire = schema.serialize().to_pybytes()

                def check() -> bool:
                    # A process of this data root proved these exact file versions: each file's
                    # digest is read at the version observed here, so a file another version
                    # replaced is proved again, and a proof is kept only for what it proved.
                    carried = _carried_panel_kind(attachment, artifact_id, schema_wire, row_count)
                    if settled and files_fact(files, carried) == digest:
                        require_panel_files(artifact_id, files)
                        return settled
                    _verify_panel_seal(
                        reader, artifact_id, schema, digest, row_count, inventory=lambda: files
                    )
                    if settled:
                        record_files_fact(files, carried, digest)
                    return settled

                if file_trust() and all(stamp[1] for _, stamp in files):
                    with (
                        span("verify", "file_stamp_unsettled") if unsettled_file else nullcontext()
                    ):
                        verified_request_proof(
                            _panel_proof_key(
                                attachment,
                                artifact_id,
                                schema_wire,
                                digest,
                                row_count,
                                files,
                            ),
                            check,
                        )
                else:
                    check()
                return files
    return _verify_panel_seal(reader, artifact_id, schema, digest, row_count)


def _verify_panel_seal(
    reader: Any,
    artifact_id: str,
    schema: pa.Schema,
    digest: str,
    row_count: int,
    *,
    inventory: Callable[[], _PanelFiles | None] | None = None,
) -> _PanelFiles | None:
    files = _panel_files(reader, artifact_id, row_count) if inventory is None else inventory()
    query, parameters, _ = panel_part_projection(artifact_id, schema)

    with (
        span("verify", "panel_body_seal"),
        reader.sql(query, params=parameters).to_arrow_reader(_SEAL_READ_ROWS) as rows,
    ):
        actual, _, count = _stream_seal(
            schema, (batch.rename_columns(schema.names).cast(schema) for batch in rows)
        )
    if actual != digest and count == row_count:  # a digest stored before the canonical seal
        actual, _, count = _earlier_seal(reader, query, parameters, schema, None)
    if actual != digest and count == row_count:  # or written from canonical-size reads
        actual, _, count = _earlier_seal(reader, query, parameters, schema, _own_cuts)
    if actual != digest and count == row_count:  # or sealed from one buffer
        actual, _, count = _earlier_seal(reader, query, parameters, schema, None, carry=True)
    if (actual, count) != (digest, row_count):
        raise _body_conflict(artifact_id)
    require_panel_files(artifact_id, files)
    return files


def _earlier_seal(
    reader: Any,
    query: str,
    parameters: Any,
    schema: pa.Schema,
    recut: Callable[[Iterator[pa.RecordBatch]], Iterable[pa.RecordBatch]] | None,
    *,
    carry: bool = False,
) -> tuple[str, int, int]:
    """One more read of a stored body, sealed as before a feed's cut stopped moving the seal,
    cut where the reader cuts its reads or, with `recut`, where an earlier writer cut them;
    with `carry`, as an earlier writer sealed it from one buffer (`_stream_seal`)."""
    with (
        span("verify", "panel_body_seal"),
        reader.sql(query, params=parameters).to_arrow_reader(_SEAL_READ_ROWS) as rows,
    ):
        read = (batch.rename_columns(schema.names).cast(schema) for batch in rows)
        if carry:
            return _stream_seal(schema, read, carry=True)
        return _feed_cut_seal(schema, read if recut is None else recut(read))


def read_panel_part(
    port: _PanelPort,
    artifact_id: str,
    *,
    columns: Sequence[str] | None = None,
    start_session: date | None = None,
    end_session: date | None = None,
    sessions: Sequence[date] | None = None,
    listings: Sequence[str] | None = None,
) -> pa.Table:
    """Read an admitted body's exact typed Arrow schema and row order."""
    import pyarrow as pa  # lazy: only Panel admission or read needs Arrow

    with port._writer:
        held = port.log.read(
            "SELECT body_state FROM artifact WHERE artifact_id = ?", (artifact_id,)
        )
        if not held or held[0][0] != "present":
            raise DataError(
                f"Panel part {artifact_id} is unavailable", code="data_layer.panel_part_unavailable"
            )
        descriptor = storage.first(
            port.lake.execute(
                f"SELECT schema_wire, row_count, storage_form, count(*) OVER (), body_digest"
                f" FROM {BODY_ROWS} WHERE artifact_id = ? AND kind = ? LIMIT 1",
                (artifact_id, PART_KIND),
            )
        )
        if descriptor is None or descriptor[2] != "arrow" or descriptor[3] != 1:
            raise DataError(
                f"Panel part {artifact_id} has no Arrow admission",
                code="data_layer.panel_incomplete",
            )
        raw_schema, row_count, _, _, digest = descriptor
        schema = pa.ipc.read_schema(pa.BufferReader(raw_schema))
        require_catalog_attachment(port.root, port.catalog_identity)
        files = verify_panel_body(
            port.lake,
            artifact_id,
            schema,
            digest,
            row_count,
            root=port.root,
            catalog=(port.catalog_identity, port.panel_catalog_reader),
        )
        query, parameters, projected = panel_part_projection(
            artifact_id,
            schema,
            columns=columns,
            start_session=start_session,
            end_session=end_session,
            sessions=sessions,
            listings=listings,
        )
        rows = port.lake.sql(query, params=parameters).to_arrow_table()
        if (
            start_session is end_session is sessions is listings is None
            and rows.num_rows != row_count
        ):
            raise DataError(
                f"Panel part {artifact_id} row count changed", code="data_layer.panel_incomplete"
            )
        require_panel_files(artifact_id, files)
        require_catalog_attachment(port.root, port.catalog_identity)
        return rows.rename_columns(projected.names).cast(projected)
