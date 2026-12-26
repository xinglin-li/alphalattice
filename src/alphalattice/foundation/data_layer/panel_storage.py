"""The Panel's Data-owned compatibility body and its sealed Parquet facts."""

from __future__ import annotations

import json
from bisect import bisect_left
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import AbstractContextManager, ExitStack, closing, contextmanager
from dataclasses import dataclass, field
from datetime import date
from functools import partial
from operator import itemgetter
from pathlib import Path
from sys import getsizeof
from typing import Any
from uuid import uuid4

import pyarrow as pa
import pyarrow.parquet as pq

from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.domain_contracts.bounded_memo import (
    open_stage_digests,
    stage_blake3_digest,
    stage_digests,
)
from alphalattice.capabilities.domain_contracts.identity import canonical_json
from alphalattice.capabilities.domain_contracts.persistence import (
    DURABLE_REPLACE_DELAYS,
    fsync_directory,
    replace_with_retry,
)
from alphalattice.capabilities.domain_contracts.spans import span
from alphalattice.control.workspace_runtime.artifacts import (
    ArtifactDescriptor,
    ArtifactReachabilityReport,
    ArtifactResolver,
    artifact_metadata_hash,
    feature_panel_manifest_identity,
)
from alphalattice.control.workspace_runtime.content_store import (
    verified_array_read_scope,
    verified_request_value,
)
from alphalattice.control.workspace_runtime.verified_facts import (
    file_read_stamp,
    file_value_reuse_stamp,
    verified_file_digest,
    write_sealed_file,
)
from alphalattice.foundation.data_layer.arrays import write_parquet_file
from alphalattice.foundation.data_layer.inputs import (
    held_legacy_panel_body,
    manifest_held,
    use_kept_body,
)
from alphalattice.foundation.data_layer.panel_catalog import (
    BODY_ROWS,
    CLOSURE_KIND,
    FEATURE_INPUT_KIND,
    PART_KIND,
    PART_ROWS,
    RETENTION_KIND,
    PanelFileSeal,
    PanelStorageBinding,
    _array_seal_as,
    _DigestSink,
    admit_panel_files,
    panel_admissions,
    panel_part_projection,
    panel_reconciliation,
    require_panel_extents,
    require_panel_files,
    verify_panel_body,
)
from alphalattice.foundation.data_layer.root import MappedBody, mapped_body
from alphalattice.kernel import storage
from alphalattice.kernel.identity import (
    Stamp,
    blake3_from_filename,
    integrity_blake3,
    tagged_blake3,
)


@dataclass(frozen=True, slots=True)
class PanelPartRead:
    """An ordered projection of one held part. A legacy body is scanned on the calling thread
    from its mapping (``MappedBody.batches``), whatever its read-ahead and thread controls say."""

    start_session: date | None = None
    end_session: date | None = None
    sessions: Sequence[date] | None = None
    listings: Sequence[str] | None = None
    batch_size: int = 65_536
    batch_readahead: int = 0
    fragment_readahead: int = 0
    use_threads: bool = True


_DEFAULT_PANEL_PART_READ = PanelPartRead()


def _read_projection(body: MappedBody, stamp: Stamp | None, columns: list[str] | None) -> pa.Table:
    with span("serialize", "panel_compatibility_parquet_decode"):
        return body.read(columns)


@dataclass(frozen=True, slots=True)
class PanelChunkFile:
    """A compatibility part admitted against its recorded kind and logical digest. A part Data
    keeps may be opened before its commit places it, so each read of `path` goes through
    `use_kept_body`."""

    path: Path
    schema: pa.Schema
    _footer: pq.FileMetaData
    _admission: PanelFileSeal | None

    @contextmanager
    def _held_body(self) -> Iterator[tuple[MappedBody, Stamp | None]]:
        """Hold the mapping and the native stamp its admission proved."""
        with ExitStack() as held:
            body = use_kept_body(self.path, lambda at: held.enter_context(mapped_body(at)))
            if self._admission is None:
                yield body, None
                return
            stamp = file_read_stamp(body.handle)
            _require_panel_digest(self.path, self._admission, body=body)
            yield body, stamp
            if file_read_stamp(body.handle) != stamp:
                raise ValueError("feature_panel.chunk_commitment_conflict")

    @contextmanager
    def _projection_reader(
        self, body: MappedBody, stamp: Stamp | None
    ) -> Iterator[Callable[[list[str] | None], pa.Table]]:
        """Carry the most recent projection inside this one proved mapping."""
        retained: tuple[tuple[str, ...] | None, pa.Table] | None = None

        def read(columns: list[str] | None) -> pa.Table:
            nonlocal retained
            projection = None if columns is None else tuple(columns)
            if retained is not None and retained[0] == projection:
                assert stamp is not None
                if file_read_stamp(body.handle) != stamp:
                    raise ValueError("feature_panel.chunk_commitment_conflict")
                return retained[1]
            retained = None
            table = _read_projection(body, stamp, columns)
            if stamp is not None:
                retained = (projection, table)
            return table

        try:
            yield read
        finally:
            retained = None

    @contextmanager
    def value_reader(
        self,
    ) -> Iterator[tuple[Stamp | None, Callable[[list[str] | None], pa.Table]]]:
        """Share one verified body between row-identity and value checks."""
        with (
            self._held_body() as (body, observed),
            self._projection_reader(body, observed) as read,
        ):
            stamp = file_value_reuse_stamp(body.handle)
            yield stamp, read
            if stamp is not None and file_value_reuse_stamp(body.handle) != stamp:
                raise ValueError("feature_panel.chunk_commitment_conflict")

    @contextmanager
    def digest_reader(self) -> Iterator[tuple[str, Callable[[list[str] | None], pa.Table]]]:
        """The physical commitment and the body's rows, both of one held mapping: an admitted
        body's digest is the seal its mapping was just proved against, a legacy body's is taken
        of the mapping its rows decode."""
        with self._held_body() as (body, observed):
            digest = (
                self._admission.body_digest
                if self._admission is not None
                else verified_file_digest(self.path, handle=body.handle, mapped=body.view())
            )
            stamp = file_value_reuse_stamp(body.handle)
            yield digest, partial(_read_projection, body, observed)
            if stamp is not None and file_value_reuse_stamp(body.handle) != stamp:
                raise ValueError("feature_panel.chunk_commitment_conflict")

    def rows(self, columns: list[str] | None = None) -> pa.Table:
        """Read the requested columns from the exact compatibility body that was admitted."""
        with self._held_body() as (body, observed):
            return _read_projection(body, observed, columns)

    def batches(
        self, columns: list[str], read: PanelPartRead = _DEFAULT_PANEL_PART_READ
    ) -> Iterator[pa.RecordBatch]:
        """Scan the exact legacy body in order with a bounded, filtered Arrow projection."""
        import pyarrow.dataset as ds  # lazy: only a filtered read builds an Arrow expression

        predicates: list[ds.Expression] = []
        filtered: list[str] = []
        session = ds.field("session_date")
        if read.start_session is not None:
            predicates.append(session >= pa.scalar(read.start_session))
        if read.end_session is not None:
            predicates.append(session <= pa.scalar(read.end_session))
        if read.sessions is not None:
            predicates.append(session.isin(pa.array(read.sessions, type=pa.date32())))
        if predicates:
            filtered.append("session_date")
        if read.listings is not None:
            filtered.append("listing_id")
            predicates.append(
                ds.field("listing_id").isin(pa.array(read.listings, type=pa.string()))
            )
        predicate = None
        for term in predicates:
            predicate = term if predicate is None else predicate & term
        with self._held_body() as (body, _):
            yield from body.batches(
                columns,
                filter=predicate,
                filter_columns=filtered,
                batch_size=read.batch_size,
            )

    @property
    def raw_digest(self) -> str:
        """The verified physical commitment, using the older file proof for a legacy body."""
        if self._admission is not None:
            use_kept_body(self.path, partial(_require_panel_digest, admission=self._admission))
            return self._admission.body_digest
        return use_kept_body(self.path, verified_file_digest)

    @property
    def body_committed(self) -> bool:
        """Whether a physical seal binds these bytes; a pre-change body has only its row hashes."""
        return self._admission is not None

    @property
    def row_count(self) -> int:
        """The number of ordered values in this sealed part."""
        return self._footer.num_rows

    @property
    def byte_count(self) -> int:
        """The size of the existing compatibility bytes."""
        return use_kept_body(self.path, Path.stat).st_size

    @property
    def parquet_created_by(self) -> str:
        """The Parquet writer recorded in the original footer."""
        return self._footer.created_by

    @property
    def compression_codecs(self) -> tuple[str, ...]:
        """The sorted distinct codecs recorded across the part."""
        footer = self._footer
        return tuple(
            sorted(
                {
                    str(footer.row_group(group).column(column).compression)
                    for group in range(footer.num_row_groups)
                    for column in range(footer.row_group(group).num_columns)
                }
            )
        )


def _require_panel_digest(
    path: Path, admission: PanelFileSeal, *, body: MappedBody | None = None
) -> None:
    """Refuse a body whose bytes are not its admitted seal: proved from its mapping when the
    caller holds one, so the bytes proved are the bytes it decodes."""
    held = (None, None) if body is None else (body.handle, body.view())
    if verified_file_digest(path, handle=held[0], mapped=held[1]) != admission.body_digest:
        raise ValueError("feature_panel.chunk_commitment_conflict")


def open_panel_chunk_file(
    path: Path,
    content_hash: str,
    admission: PanelFileSeal | None = None,
    *,
    expected_digest: str | None = None,
) -> PanelChunkFile:
    """Bind a compatibility body before a caller projects data or reads physical facts."""

    if not path.is_file():
        raise FileNotFoundError("content-addressed feature panel chunk is missing")
    with mapped_body(path) as body:
        digest = admission.body_digest if admission is not None else expected_digest
        stamp = file_read_stamp(body.handle) if digest is not None else None
        if digest is not None and (
            verified_file_digest(path, handle=body.handle, mapped=body.view()) != digest
        ):
            raise ValueError("feature_panel.chunk_commitment_conflict")
        schema, footer = body.parquet().schema_arrow, body.parquet().metadata
        if stamp is not None and file_read_stamp(body.handle) != stamp:
            raise ValueError("feature_panel.chunk_commitment_conflict")
        if admission is not None and (
            footer.num_rows != admission.row_count
            or schema.serialize().to_pybytes() != admission.schema_wire
        ):
            raise ValueError("feature_panel.chunk_commitment_conflict")
        if admission is None and digest is not None:
            admission = PanelFileSeal(
                PART_KIND, content_hash, schema.serialize().to_pybytes(), digest, footer.num_rows
            )
    _require_chunk_identity(schema.metadata or {}, content_hash)
    return PanelChunkFile(path, schema, footer, admission)


def _require_chunk_identity(metadata: Mapping[bytes, bytes], content_hash: str) -> None:
    """Refuse a chunk map that is not a Feature Panel chunk of `content_hash`: the one rule its
    reader holds a file to and its writer holds the map to before any byte is written."""
    if metadata.get(b"alphalattice.snapshot_kind") != b"FeaturePanelChunk":
        raise ValueError("artifact is not a FeaturePanelChunk")
    if metadata.get(b"alphalattice.chunk_hash", b"").decode("utf-8") != content_hash:
        raise ValueError("feature panel chunk hash does not match requested URI")


def replayed_panel_body(
    rows: pa.Table, *, storage: Mapping[str, object] | None, stored: str
) -> tuple[str, int]:
    """Measure a rebuilt part on the encoding named by its original seal, `stored`."""
    if storage is not None:
        PanelStorageBinding.from_payload(storage)
        return _array_seal_as(rows, stored)
    sink = _DigestSink()
    with pa.PythonFile(sink, mode="w") as output:
        pq.write_table(rows, output, compression="zstd")
    return tagged_blake3(sink.digest), sink.size


def publish_feature_input_file(target: Path, table: pa.Table) -> None:
    """Publish the separately sealed Feature Input compatibility body."""

    target.parent.mkdir(parents=True, exist_ok=True)
    write_parquet_file(target, table)


def encode_panel_closure(table: pa.Table, *, content_hash: str, kind: str) -> memoryview:
    """Encode the sealed compatibility body without copying the encoded buffer."""

    metadata = dict(table.schema.metadata or {})
    metadata.update(
        {
            b"alphalattice.closure_kind": kind.encode("utf-8"),
            b"alphalattice.content_hash": content_hash.encode("ascii"),
        }
    )
    sink = pa.BufferOutputStream()
    pq.write_table(table.replace_schema_metadata(metadata), sink, compression="zstd")
    return memoryview(sink.getvalue()).cast("B")


def panel_closure_digest(data: bytes | memoryview) -> str:
    """Hash the exact sealed bytes of a Panel closure body."""
    return tagged_blake3(integrity_blake3(data))


def _closure_schema(schema: pa.Schema, content_hash: str, kind: str) -> pa.Schema:
    """Refuse a closure body whose metadata names another content hash or kind."""
    metadata = schema.metadata or {}
    if metadata.get(b"alphalattice.content_hash", b"").decode("ascii") != content_hash:
        raise ValueError("closure Parquet content hash metadata is invalid")
    if metadata.get(b"alphalattice.closure_kind", b"").decode("utf-8") != kind:
        raise ValueError("closure Parquet kind metadata is invalid")
    return schema


def verify_panel_closure(source: bytes | memoryview, *, content_hash: str, kind: str) -> pa.Schema:
    """Return the exact schema under the compatibility body's logical commitment."""
    with closing(pq.ParquetFile(pa.BufferReader(source))) as parquet:
        return _closure_schema(parquet.schema_arrow, content_hash, kind)


def read_panel_closure(
    source: Path | bytes,
    *,
    content_hash: str,
    kind: str,
    digest: str,
    byte_count: int,
    row_count: int,
) -> pa.Table:
    """Read exactly the rows of a proved compatibility closure body: a file's from its mapping,
    proved by the center on the open file and the mapping decoded, as its writer recorded or
    hashed afresh."""

    if isinstance(source, Path):
        if not source.is_file():
            raise FileNotFoundError("closure Parquet artifact is missing")
        with mapped_body(source) as body:
            _closure_schema(body.parquet().schema_arrow, content_hash, kind)
            if verified_file_digest(source, handle=body.handle, mapped=body.view()) != digest:
                raise ValueError("closure Parquet physical hash does not match its reference")
            if body.view().size != byte_count:
                raise ValueError("closure Parquet byte count does not match its reference")
            result = body.read()
    else:
        if panel_closure_digest(source) != digest:
            raise ValueError("closure Parquet physical hash does not match its reference")
        with closing(pq.ParquetFile(pa.BufferReader(source))) as parquet:
            _closure_schema(parquet.schema_arrow, content_hash, kind)
            if len(source) != byte_count:
                raise ValueError("closure Parquet byte count does not match its reference")
            result = parquet.read()
    if result.num_rows != row_count:
        raise ValueError("closure Parquet row count does not match its reference")
    return result


def publish_panel_retention_receipt(
    target: Path, serialized: bytes, *, workspace: Path, content_hash: str
) -> None:
    """Place the immutable retirement receipt under its existing name."""

    exists = target.exists()
    if exists and target.read_bytes() != serialized:
        raise ValueError("storage.eviction_readback_failed")
    digest: str | None = None

    def seals() -> list[PanelFileSeal]:
        nonlocal digest
        proof = _panel_document_proof(RETENTION_KIND, content_hash, serialized)
        digest = proof.body_digest
        return [proof]

    admit_workspace_panel_files(workspace, seals)
    if exists:
        return
    if digest is None:
        place_panel_closure_file(target, serialized)
    else:
        target.parent.mkdir(parents=True, exist_ok=True)
        write_sealed_file(target, serialized, digest=digest, published=True, durable=False)


def admit_workspace_panel_files(
    workspace: Path, seals: Callable[[], Sequence[PanelFileSeal]]
) -> None:
    """Bind live workspace compatibility files to Data before publishing their references."""
    from alphalattice.foundation.data_layer import history_runtime  # lazy: live Host admission

    if not history_runtime.recording():
        return
    workspace_id = history_runtime.kept_file_workspace(workspace)
    if workspace_id is None:
        return
    _log, _root, port = history_runtime._result_writer(None)
    admit_panel_files(port, seals(), workspace=workspace_id)


def publish_panel_manifest_file(target: Path, serialized: bytes, *, workspace: Path) -> str:
    """Expose a manifest for admitted parts and return the digest sealed by its writer."""
    target.parent.mkdir(parents=True, exist_ok=True)
    digest = write_sealed_file(target, serialized)
    fsync_directory(target.parent.parent)
    fsync_directory(target.parent.parent.parent)
    fsync_directory(workspace)
    return digest


def place_panel_closure_file(
    target: Path, body: bytes | memoryview, *, sealed: bool = False
) -> str | None:
    """Place the one compatibility file in a folder-backed closure. A `sealed` body is hashed once
    as it is written and synced, and its digest recorded with no read of the file and returned."""
    target.parent.mkdir(parents=True, exist_ok=True)
    if sealed:
        return write_sealed_file(target, body)
    staged = target.with_name(f".{target.name}.{uuid4().hex}.tmp")
    try:
        staged.write_bytes(body)
        replace_with_retry(staged, target, delays=DURABLE_REPLACE_DELAYS)
    finally:
        staged.unlink(missing_ok=True)
    return None


def _feature_input_facts(path: Path, digest: str, *, placed: bool) -> tuple[pa.Schema, int]:

    if not path.is_file():
        raise FileNotFoundError("content-addressed feature input is missing")
    with closing(pq.ParquetFile(path)) as body:
        schema, row_count = body.schema_arrow, body.metadata.num_rows
    metadata = schema.metadata or {}
    if placed:
        _require_feature_input_identity(metadata, digest)
    elif metadata.get(b"alphalattice.snapshot_hash", b"").decode("utf-8") != digest:
        raise ValueError("staged feature snapshot hash does not match its metadata")
    return schema, row_count


def _require_feature_input_identity(metadata: Mapping[bytes, bytes], content_hash: str) -> None:
    if metadata.get(b"alphalattice.snapshot_kind") != b"FeatureInputSnapshot":
        raise ValueError("artifact is not a FeatureInputSnapshot")
    if metadata.get(b"alphalattice.snapshot_hash", b"").decode("utf-8") != content_hash:
        raise ValueError("artifact snapshot hash does not match requested URI")


def place_feature_input_file(
    staged: Path,
    target: Path,
    *,
    workspace: Path,
    content_hash: str,
    verify: Callable[[Path], str],
) -> Mapping[bytes, bytes]:
    """Keep one typed upstream input body and admit its compatibility descriptor."""

    _feature_input_facts(staged, content_hash, placed=False)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        schema, row_count = _feature_input_facts(target, content_hash, placed=True)
        staged.unlink(missing_ok=True)
    else:
        replace_with_retry(staged, target)
        schema, row_count = _feature_input_facts(target, content_hash, placed=True)
    admit_workspace_panel_files(
        workspace,
        lambda: [
            PanelFileSeal(
                FEATURE_INPUT_KIND,
                content_hash,
                schema.serialize().to_pybytes(),
                verify(target),
                row_count,
            )
        ],
    )
    return schema.metadata or {}


def feature_input_metadata(workspace: Path, path: Path, content_hash: str) -> Mapping[bytes, bytes]:
    """A published Feature input's metadata map, from its admitted schema once its digest holds,
    or from a pre-change body's own footer."""

    admission = _compatibility_admission(workspace, content_hash, FEATURE_INPUT_KIND)
    if admission is None:
        schema, _ = _feature_input_facts(path, content_hash, placed=True)
        return schema.metadata or {}
    if not path.is_file():
        raise FileNotFoundError("content-addressed feature input is missing")
    _require_panel_digest(path, admission)
    metadata = pa.ipc.read_schema(pa.py_buffer(admission.schema_wire)).metadata or {}
    _require_feature_input_identity(metadata, content_hash)
    return metadata


def admit_panel_closure(
    workspace: Path,
    *,
    content_hash: str,
    physical_digest: str,
    schema: pa.Schema,
    row_count: int,
) -> None:
    """Bind the verified compatibility closure body without writing it again."""

    admit_workspace_panel_files(
        workspace,
        lambda: [
            PanelFileSeal(
                CLOSURE_KIND,
                content_hash,
                schema.serialize().to_pybytes(),
                physical_digest,
                row_count,
            )
        ],
    )


def admit_panel_proofs(workspace: Path, proofs: Sequence[tuple[str, bytes]], *, kind: str) -> None:
    """Commit the descriptors for a group of immutable compatibility proofs together."""
    admit_workspace_panel_files(
        workspace,
        lambda: [_panel_document_proof(kind, content_hash, body) for content_hash, body in proofs],
    )


def _panel_document_proof(kind: str, content_hash: str, body: bytes) -> PanelFileSeal:
    return PanelFileSeal(kind, content_hash, b"", stage_blake3_digest(body), 1, "json")


def _read_panel_file_seal(
    root: Path, artifact_id: str, content_hash: str, kind: str = PART_KIND
) -> PanelFileSeal:
    """Read the one immutable compatibility seal named by a committed artifact."""
    from alphalattice.foundation.data_layer import history_runtime  # lazy: live catalog owner

    query = (
        "SELECT schema_wire, body_digest, row_count, storage_form, count(*) OVER ()"
        f" FROM {BODY_ROWS}"
        " WHERE artifact_id = ? AND kind = ? AND content_hash = ? LIMIT 1"
    )
    with history_runtime.catalog_projection(
        "panel_compatibility_seal", query, (artifact_id, kind, content_hash), root=root
    ) as result:
        body = result.to_arrow_table() if result is not None else None
    if (
        body is None
        or body.num_rows != 1
        or body[3][0].as_py() != "parquet"
        or body[4][0].as_py() != 1
    ):
        raise DataError(
            "Panel part has no compatibility admission", code="data_layer.panel_incomplete"
        )
    return PanelFileSeal(
        kind, content_hash, body[0][0].as_py(), body[1][0].as_py(), body[2][0].as_py()
    )


def _compatibility_admission(
    workspace: Path, content_hash: str, kind: str = PART_KIND
) -> PanelFileSeal | None:
    """Read the physical proof of a compatibility body of `kind`; none for a pre-change body."""
    from alphalattice.foundation.data_layer import history_runtime  # lazy: live catalog owner

    with history_runtime._array_reader() as (root, read):
        rows = read(
            "SELECT a.artifact_id, a.body_state FROM artifact a"
            " JOIN definition d ON d.definition_id = a.type_id AND d.version = a.type_version"
            " JOIN workspace target ON target.folder = ? AND target.status = 'active'"
            " WHERE d.family = 'artifact_type' AND d.name = ? AND a.content_digest = ?"
            " AND EXISTS (SELECT 1 FROM live_ref l WHERE l.artifact_id = a.artifact_id"
            " AND l.root_kind = 'workspace' AND l.root_id = target.workspace_id)"
            " AND json_extract(a.shape, '$.body_bytes') IS NULL",
            (history_runtime.workspace_folder_key(workspace), kind, content_hash),
        )
        if not rows:
            return None
        if len(rows) != 1 or rows[0][1] != "present":
            raise ValueError("feature_panel.chunk_unserved")
        artifact_id = rows[0][0]
    return verified_request_value(
        ("panel-compatibility-seal", str(root), artifact_id, content_hash, kind),
        lambda: _read_panel_file_seal(root, artifact_id, content_hash, kind),
        nbytes=lambda value: len(value.schema_wire),
    )


type PanelValueProof = Stamp | tuple[str, str, str]
type PanelPart = PanelChunkFile | PanelCatalogChunk
type PanelInputProof = tuple[str, str, str, str | None]


@dataclass(frozen=True, slots=True)
class PanelCatalogChunk:
    """One workspace-held Arrow body and its sealed Data identity."""

    root: Path
    binding: PanelStorageBinding
    schema: pa.Schema
    _body_digest: str
    row_count: int
    byte_count: int

    def _verified_connection(self) -> AbstractContextManager[Any]:
        """Hold one catalog transaction across the full seal and the bounded projection."""
        return _verified_bodies(self.root, (self,))

    @property
    def body_committed(self) -> bool:
        """A catalog body is always sealed: each read checks it against its Data identity."""
        return True

    @property
    def raw_digest(self) -> str:
        """Return the physical seal after checking the current catalog body."""
        with self._verified_connection():
            return self._body_digest

    @contextmanager
    def value_reader(
        self,
    ) -> Iterator[tuple[PanelValueProof, Callable[[list[str] | None], pa.Table]]]:
        """Share one checked body across a set of identity and value projections."""
        with self._verified_connection() as cursor:

            def rows(columns: list[str] | None) -> pa.Table:
                return self._rows_on(cursor, columns)

            yield (str(self.root), self.binding.artifact_id, self._body_digest), rows

    @contextmanager
    def digest_reader(self) -> Iterator[tuple[str, Callable[[list[str] | None], pa.Table]]]:
        """The physical seal and the body's rows, under one check of the catalog body."""
        with self.value_reader() as ((_root, _artifact, digest), read):
            yield digest, read

    def _rows_on(self, cursor: Any, columns: list[str] | None) -> pa.Table:
        names = self.schema.names if columns is None else columns
        query, parameters, schema = self._projection(names)
        rows = cursor.sql(query, params=parameters).to_arrow_table()
        return rows.rename_columns(schema.names).cast(schema)

    def rows(self, columns: list[str] | None = None) -> pa.Table:
        """Materialize only the requested columns of a single part."""
        with self._verified_connection() as cursor:
            return self._rows_on(cursor, columns)

    def _projection(
        self,
        columns: list[str],
        *,
        start_session: date | None = None,
        end_session: date | None = None,
        sessions: Sequence[date] | None = None,
        listings: Sequence[str] | None = None,
    ) -> tuple[str, list[Any], pa.Schema]:
        return panel_part_projection(
            self.binding.artifact_id,
            self.schema,
            columns=columns,
            start_session=start_session,
            end_session=end_session,
            sessions=sessions,
            listings=listings,
        )

    def batches(
        self, columns: list[str], read: PanelPartRead = _DEFAULT_PANEL_PART_READ
    ) -> Iterator[pa.RecordBatch]:
        """Read selected cells in admitted row order on a private cursor."""
        query, parameters, schema = self._projection(
            columns,
            start_session=read.start_session,
            end_session=read.end_session,
            sessions=read.sessions,
            listings=read.listings,
        )
        with (
            self._verified_connection() as cursor,
            cursor.sql(query, params=parameters).to_arrow_reader(read.batch_size) as rows,
        ):
            for batch in rows:
                yield batch.rename_columns(schema.names).cast(schema)


@contextmanager
def _verified_bodies(
    root: Path,
    parts: Sequence[PanelCatalogChunk],
    *,
    held_files: dict[Path, None] | None = None,
) -> Iterator[Any]:
    """Hold one catalog transaction across every part's full seal and what reads them after;
    `held_files` takes the files they were checked in."""
    from duckdb import Error as DuckDBError  # lazy: only a catalog body needs this reader

    from alphalattice.foundation.data_layer import history_runtime  # lazy: live catalog owner

    artifact = parts[0].binding.artifact_id
    try:
        with history_runtime.catalog_session(root, verify_attachment=True) as session:
            cursor, identity = session
            if cursor is None:
                raise ValueError(f"feature_panel.chunk_unserved: {artifact}")
            with storage.transaction(cursor, begin="BEGIN TRANSACTION READ ONLY"):
                checked = []
                with verified_array_read_scope():
                    # The transaction holds one snapshot, so its admissions are read once.
                    admissions = panel_admissions(cursor, root, identity)
                    for part in parts:
                        artifact = part.binding.artifact_id
                        files = verify_panel_body(
                            cursor,
                            artifact,
                            part.schema,
                            part._body_digest,
                            part.row_count,
                            root=root,
                            admissions=admissions,
                        )
                        checked.append((artifact, files))
                        if held_files is not None:
                            held_files.update((path, None) for path, _stamp in files or ())
                yield cursor
                for artifact, files in checked:
                    require_panel_files(artifact, files)
    except (DataError, DuckDBError, OSError, pa.ArrowException) as error:
        raise ValueError(f"feature_panel.chunk_commitment_conflict: {artifact}") from error


def _authorize_panel_catalog_part(
    read: Callable[..., Any],
    workspace: Path,
    binding: PanelStorageBinding,
    content_hash: str,
    input_binding: str | None,
) -> tuple[PanelStorageBinding, int]:
    """Require the exact active workspace hold before reading its catalog body."""
    from alphalattice.foundation.data_layer import history_runtime  # lazy: live catalog owner

    artifact = binding.artifact_id
    hold = (
        "EXISTS (SELECT 1 FROM artifact b JOIN definition t ON t.definition_id = b.type_id"
        " AND t.version = b.type_version JOIN live_ref h ON h.artifact_id = b.artifact_id"
        " AND h.root_kind = 'workspace' AND h.root_id = w.workspace_id"
        " WHERE t.family = 'artifact_type' AND t.name = 'research_input_binding'"
        " AND b.content_digest = ?)"
        if input_binding is not None
        else "w.folder = ?"
    )
    query = (
        "SELECT DISTINCT a.shape FROM artifact a"
        " JOIN definition d ON d.definition_id = a.type_id AND d.version = a.type_version"
        " JOIN live_ref l ON l.artifact_id = a.artifact_id AND l.root_kind = 'workspace'"
        " JOIN workspace w ON w.workspace_id = l.root_id AND w.status = 'active'"
        " WHERE a.artifact_id = ? AND a.content_digest = ? AND a.body_state = 'present'"
        f" AND d.family = 'artifact_type' AND d.name = ? AND {hold}"
    )
    fixed = (
        content_hash,
        PART_KIND,
        input_binding or history_runtime.workspace_folder_key(workspace),
    )
    held = read(query, (artifact, *fixed))
    if not held and (reconciled := panel_reconciliation(read, artifact)) is not None:
        if reconciled.source != binding or reconciled.content_hash != content_hash:
            raise ValueError(f"feature_panel.chunk_commitment_conflict: {artifact}")
        binding = reconciled.destination
        artifact = binding.artifact_id
        held = read(query, (artifact, *fixed))
    if len(held) != 1:
        raise ValueError(f"feature_panel.chunk_unserved: {artifact}")
    try:
        issued = json.loads(held[0][0])
        if (
            not isinstance(issued, dict)
            or issued.get("catalog_snapshot") != binding.catalog_snapshot
        ):
            raise ValueError("Panel admission snapshot differs")
        body_bytes = issued.get("body_bytes")
        if type(body_bytes) is not int or body_bytes <= 0:
            raise ValueError("Panel admission has no canonical Arrow extent")
    except (ValueError, TypeError) as error:
        raise ValueError(f"feature_panel.chunk_commitment_conflict: {artifact}") from error
    return binding, body_bytes


def _held_admission(
    workspace: Path, binding: PanelStorageBinding, content_hash: str, input_binding: str | None
) -> tuple[PanelStorageBinding, int]:
    """The part's exact active hold, read as `open_panel_catalog_part` reads it first."""
    from alphalattice.foundation.data_layer import history_runtime  # lazy: live catalog owner

    with history_runtime._array_reader() as (_root, read):
        return _authorize_panel_catalog_part(read, workspace, binding, content_hash, input_binding)


def open_panel_catalog_part(
    workspace: Path,
    binding: PanelStorageBinding,
    content_hash: str,
    *,
    input_binding: str | None = None,
) -> PanelCatalogChunk:
    """Open the local admission serving a workspace-held or binding-held part."""
    from duckdb import Error as DuckDBError  # lazy: only a catalog body needs this reader

    from alphalattice.foundation.data_layer import history_runtime  # lazy: live catalog owner

    with history_runtime._array_reader() as (root, read):
        binding, body_bytes = _authorize_panel_catalog_part(
            read, workspace, binding, content_hash, input_binding
        )
    artifact = binding.artifact_id
    try:
        with history_runtime.catalog_session(root, verify_attachment=True) as session:
            cursor, identity = session
            if cursor is None:
                raise ValueError("Panel admission has no body descriptor")
            with storage.transaction(cursor, begin="BEGIN TRANSACTION READ ONLY"):
                facts = cursor.sql(
                    f"SELECT schema_wire, body_digest, row_count, count(*) OVER () FROM {BODY_ROWS}"
                    " WHERE artifact_id = ? AND kind = ? AND content_hash = ?"
                    " AND storage_form = 'arrow'"
                    " LIMIT 1",
                    params=(artifact, PART_KIND, content_hash),
                ).to_arrow_table()
                if facts.num_rows != 1 or facts[3][0].as_py() != 1:
                    raise ValueError("Panel admission has no unique body descriptor")
                row_count = facts[2][0].as_py()
                require_panel_extents(cursor, root, ((artifact, row_count),), identity)
        return _catalog_chunk(
            root, binding, facts[0][0].as_py(), facts[1][0].as_py(), row_count, body_bytes
        )
    except (DataError, DuckDBError, OSError, pa.ArrowException, ValueError, TypeError) as error:
        raise ValueError(f"feature_panel.chunk_commitment_conflict: {artifact}") from error


def _catalog_chunk(
    root: Path,
    binding: PanelStorageBinding,
    schema_wire: bytes,
    body_digest: str,
    row_count: int,
    body_bytes: int,
) -> PanelCatalogChunk:
    schema = pa.ipc.read_schema(pa.BufferReader(schema_wire))
    return PanelCatalogChunk(root, binding, schema, body_digest, row_count, body_bytes)


def _open_panel_catalog_parts(
    workspace: Path,
    requests: Sequence[tuple[PanelStorageBinding, str]],
    *,
    input_binding: str | None = None,
) -> tuple[PanelCatalogChunk, ...]:
    """Read the exact descriptors and row extents together on one held catalog snapshot."""
    from duckdb import Error as DuckDBError  # lazy: only a catalog body needs this reader

    from alphalattice.foundation.data_layer import history_runtime  # lazy: live catalog owner

    with history_runtime._array_reader() as (root, read):
        authorized = [
            (
                *_authorize_panel_catalog_part(read, workspace, binding, digest, input_binding),
                digest,
            )
            for binding, digest in requests
        ]
    expected = dict.fromkeys((binding.artifact_id, digest) for binding, _, digest in authorized)
    artifacts = [artifact for artifact, _ in expected]
    digests = [digest for _, digest in expected]
    try:
        with history_runtime.catalog_session(root, verify_attachment=True) as session:
            cursor, identity = session
            if cursor is None:
                raise ValueError(f"feature_panel.chunk_commitment_conflict: {artifacts}")
            with storage.transaction(cursor, begin="BEGIN TRANSACTION READ ONLY"):
                facts = cursor.sql(
                    "WITH requested AS (SELECT unnest(?::VARCHAR[]) AS artifact_id,"
                    " unnest(?::VARCHAR[]) AS content_hash)"
                    " SELECT b.artifact_id, b.content_hash, b.schema_wire,"
                    " b.body_digest, b.row_count"
                    f" FROM {BODY_ROWS} b JOIN requested r"
                    " ON b.artifact_id = r.artifact_id AND b.content_hash = r.content_hash"
                    " WHERE b.kind = ? AND b.storage_form = 'arrow'",
                    params=(artifacts, digests, PART_KIND),
                ).to_arrow_table()
                columns = [column.to_numpy(zero_copy_only=False) for column in facts.columns]
                result: dict[tuple[str, str], tuple[bytes, str, int]] = {}
                for artifact, digest, schema_wire, body_digest, row_count in zip(
                    *columns, strict=True
                ):
                    key = artifact, digest
                    if key in result:
                        raise ValueError(f"feature_panel.chunk_commitment_conflict: {artifact}")
                    result[key] = schema_wire, body_digest, int(row_count)
                require_panel_extents(
                    cursor,
                    root,
                    [(artifact, result[artifact, digest][2]) for artifact, digest in expected],
                    identity,
                )
        return tuple(
            _catalog_chunk(root, binding, *result[binding.artifact_id, digest], body_bytes)
            for binding, body_bytes, digest in authorized
        )
    except KeyError as error:
        raise ValueError(f"feature_panel.chunk_commitment_conflict: {error.args[0][0]}") from error
    except (DataError, DuckDBError, OSError, pa.ArrowException, TypeError) as error:
        raise ValueError(f"feature_panel.chunk_commitment_conflict: {artifacts}") from error


def bind_panel_input(
    resolver: ArtifactResolver,
    chunks: Sequence[Mapping[str, object]],
) -> tuple[str, tuple[PanelInputProof, ...]]:
    """Seal the worker's exact Panel bodies through their original Data owner."""
    from alphalattice.foundation.data_layer import history_runtime  # lazy: live catalog owner

    workspace = resolver.root.parent.resolve()
    bound = _input_panel_binding(resolver.root)
    holder = (
        bound.source_workspace_id
        if bound is not None
        else history_runtime.kept_file_workspace(workspace)
    )
    if holder is None:
        holder = history_runtime.workspace_on_log(workspace, workspace.name)
    proofs = []
    for chunk, part in zip(chunks, open_panel_manifest_parts(resolver, chunks), strict=True):
        source_binding = (
            PanelStorageBinding.from_payload(chunk["storage"])
            if isinstance(part, PanelCatalogChunk)
            else None
        )
        proofs.append(
            (
                str(chunk["chunk_hash"]),
                str(chunk["metadata_hash"]),
                part.raw_digest,
                source_binding.artifact_id if source_binding is not None else None,
            )
        )
    return holder, tuple(proofs)


@dataclass(frozen=True, slots=True)
class _PanelInputBinding:
    binding_hash: str
    source_workspace_id: str
    proofs: tuple[PanelInputProof, ...]


def _input_panel_binding(artifact_root: Path) -> _PanelInputBinding | None:
    """Read the held input manifest alongside a worker's staged metadata."""
    from alphalattice.foundation.data_layer import history_runtime  # lazy: live catalog owner

    source = artifact_root.parent
    binding = source.parent
    if source.name != "source" or binding.parent.name != "research-inputs":
        return None
    binding_hash = blake3_from_filename(binding.name)
    if binding_hash is None:
        return None
    document = binding / "manifest.json"
    if not document.is_file():
        return None

    def resolve() -> _PanelInputBinding | None:
        body = document.read_bytes()
        entry = json.loads(body)
        source_id = entry.get("panel_source_workspace_id") if isinstance(entry, dict) else None
        if source_id is None:
            return None  # an older bundle holds its own original file parts
        with history_runtime._array_reader() as (root, read):
            if not manifest_held(root, read, binding_hash, body):
                raise ValueError(f"feature_panel.chunk_unserved: input binding {binding_hash}")
        proofs = tuple(sorted(tuple(proof) for proof in entry["panel_parts"]))
        return _PanelInputBinding(binding_hash, source_id, proofs)

    def retained_bytes(value: _PanelInputBinding | None) -> int:
        if value is None:
            return 0
        return (
            getsizeof(value)
            + getsizeof(value.binding_hash)
            + getsizeof(value.source_workspace_id)
            + getsizeof(value.proofs)
            + sum(getsizeof(proof) + sum(map(getsizeof, proof)) for proof in value.proofs)
        )

    return verified_request_value(
        ("panel-input-binding", document),
        resolve,
        nbytes=retained_bytes,
        _request_only=True,
    )


class PanelPathEscape(ValueError):
    """The legacy Panel body resolves outside its recorded workspace."""


def _legacy_panel_path(resolver: ArtifactResolver, content_hash: str) -> Path:
    path = resolver._feature_panel_chunk_path(content_hash)
    if not path.resolve().is_relative_to(resolver.root.parent.resolve()):
        raise PanelPathEscape(f"Panel part {content_hash} escapes its workspace")
    return path


def verify_legacy_input_file(path: Path, proof: PanelInputProof) -> PanelChunkFile:
    """Open the exact legacy bytes named by a frozen binding or its carried member."""
    content, metadata, digest, _ = proof
    part = open_panel_chunk_file(path, content, expected_digest=digest)
    if artifact_metadata_hash(part.schema.metadata or {}) != metadata:
        raise ValueError(f"feature_panel.chunk_commitment_conflict: input part {content}")
    return part


def open_legacy_input_part(
    root: Path,
    read: Callable[..., Any],
    binding_hash: str,
    source_id: str,
    proof: PanelInputProof,
) -> PanelChunkFile:
    """Resolve a restored hold or the original workspace body of a proved binding."""
    content, _, digest, _ = proof
    path = held_legacy_panel_body(root, read, binding_hash, digest)
    if path is None:
        rows = read(
            "SELECT folder FROM workspace WHERE workspace_id = ? AND status = 'active'",
            (source_id,),
        )
        if len(rows) != 1 or not rows[0][0]:
            raise ValueError(f"feature_panel.chunk_unserved: input part {content}")
        resolver = ArtifactResolver(Path(rows[0][0]) / "artifacts")
        path = _legacy_panel_path(resolver, content)
    return use_kept_body(path, partial(verify_legacy_input_file, proof=proof))


def open_panel_part(
    resolver: ArtifactResolver,
    *,
    uri: str,
    content_hash: str,
    metadata_hash: str,
    storage: object | None = None,
    held: PanelPart | None = None,
) -> PanelPart:
    """Bind a semantic part address to its declared Data body. Every open passes the live
    admission; a `held` catalog part this address opened before keeps its descriptor, unread
    again, only while its exact hold still names its binding and body size."""
    if uri != resolver.feature_panel_chunk_uri(content_hash):
        raise ValueError("feature panel chunk URI does not match its content hash")
    bound = _input_panel_binding(resolver.root)
    expected = None if bound is None else _bound_part_proof(bound, content_hash, metadata_hash)
    input_binding = None if bound is None else bound.binding_hash
    if storage is None and bound is not None:
        if expected is None or expected[3] is not None:
            raise ValueError(f"feature_panel.chunk_unserved: input part {content_hash}")
        from alphalattice.foundation.data_layer import history_runtime  # lazy: input authority

        with history_runtime._array_reader() as (root, read):
            return open_legacy_input_part(
                root, read, bound.binding_hash, bound.source_workspace_id, expected
            )
    elif storage is None:
        admission = _compatibility_admission(resolver.root.parent, content_hash)
        part: PanelPart = open_panel_chunk_file(
            _legacy_panel_path(resolver, content_hash), content_hash, admission
        )
    else:
        binding = (
            storage
            if isinstance(storage, PanelStorageBinding)
            else PanelStorageBinding.from_payload(storage)
        )
        if expected is not None and expected[3] != binding.artifact_id:
            raise ValueError(f"feature_panel.chunk_commitment_conflict: input part {content_hash}")
        if not isinstance(held, PanelCatalogChunk) or _held_admission(
            resolver.root.parent, binding, content_hash, input_binding
        ) != (held.binding, held.byte_count):
            held = open_panel_catalog_part(
                resolver.root.parent, binding, content_hash, input_binding=input_binding
            )
        part = held
    if artifact_metadata_hash(part.schema.metadata or {}) != metadata_hash:
        raise ValueError(f"feature_panel.chunk_commitment_conflict: {content_hash}")
    if (
        expected is not None
        and isinstance(part, PanelCatalogChunk)
        and part._body_digest != expected[2]
    ):
        raise ValueError(f"feature_panel.chunk_commitment_conflict: input part {content_hash}")
    return part


def _bound_part_proof(
    bound: _PanelInputBinding, content_hash: str, metadata_hash: str
) -> PanelInputProof:
    """The input binding's proof of one part, which the part must match exactly."""
    proofs = bound.proofs
    index = bisect_left(proofs, content_hash, key=itemgetter(0))
    if index == len(proofs) or proofs[index][:2] != (content_hash, metadata_hash):
        raise ValueError(f"feature_panel.chunk_commitment_conflict: input part {content_hash}")
    return proofs[index]


def _manifest_part_claim(chunk: Mapping[str, object]) -> tuple[str, str, str]:
    content_hash, uri, metadata_hash = (
        chunk.get("chunk_hash"),
        chunk.get("uri"),
        chunk.get("metadata_hash"),
    )
    if (
        not isinstance(content_hash, str)
        or not isinstance(uri, str)
        or not isinstance(metadata_hash, str)
    ):
        raise ValueError(f"feature_panel.chunk_commitment_conflict: invalid part {content_hash}")
    if "storage" in chunk and chunk["storage"] is None:
        raise ValueError("feature_panel.chunk_commitment_conflict: empty storage binding")
    return content_hash, uri, metadata_hash


def open_panel_manifest_part(resolver: ArtifactResolver, chunk: Mapping[str, object]) -> PanelPart:
    """Open one entry without changing its semantic address or selecting a different body."""
    content_hash, uri, metadata_hash = _manifest_part_claim(chunk)
    return open_panel_part(
        resolver,
        uri=uri,
        content_hash=content_hash,
        metadata_hash=metadata_hash,
        storage=chunk.get("storage"),
    )


def open_panel_manifest_parts(
    resolver: ArtifactResolver, chunks: Sequence[Mapping[str, object]]
) -> tuple[PanelPart, ...]:
    """Verify a sequence of direct parts together, preserving each manifest entry's order.

    Catalog parts open on one held catalog snapshot, under an input binding too, where each must
    match the binding's proof as a single open requires.
    """
    if not chunks or len(chunks) == 1 or not all("storage" in chunk for chunk in chunks):
        return tuple(open_panel_manifest_part(resolver, chunk) for chunk in chunks)
    bound = _input_panel_binding(resolver.root)
    claims = [_manifest_part_claim(chunk) for chunk in chunks]
    requests = []
    expected: list[PanelInputProof | None] = []
    for chunk, (content_hash, uri, metadata_hash) in zip(chunks, claims, strict=True):
        if uri != resolver.feature_panel_chunk_uri(content_hash):
            raise ValueError("feature panel chunk URI does not match its content hash")
        binding = PanelStorageBinding.from_payload(chunk["storage"])
        proof = None if bound is None else _bound_part_proof(bound, content_hash, metadata_hash)
        if proof is not None and proof[3] != binding.artifact_id:
            raise ValueError(f"feature_panel.chunk_commitment_conflict: input part {content_hash}")
        requests.append((binding, content_hash))
        expected.append(proof)
    opened = _open_panel_catalog_parts(
        resolver.root.parent,
        requests,
        input_binding=None if bound is None else bound.binding_hash,
    )
    for part, (content_hash, _, metadata_hash), proof in zip(opened, claims, expected, strict=True):
        if artifact_metadata_hash(part.schema.metadata or {}) != metadata_hash:
            raise ValueError(f"feature_panel.chunk_commitment_conflict: {content_hash}")
        if proof is not None and part._body_digest != proof[2]:
            raise ValueError(f"feature_panel.chunk_commitment_conflict: input part {content_hash}")
    return opened


type PanelFileSizes = tuple[tuple[Path, int | None], ...]
"""A Panel's files, each with its size, or None where the file was not yet in its place."""


def _file_size(path: Path) -> int | None:
    try:
        return path.stat().st_size
    except OSError:
        return None


def panel_files_stand(files: PanelFileSizes) -> bool:
    """Whether each file is still there at its size: a stat a file, never a byte. False sends the
    caller to the whole read, which names what is wrong."""
    return all(size is not None and _file_size(path) == size for path, size in files)


def verify_panel_manifest_files(
    resolver: ArtifactResolver, snapshot_hash: str, chunks: Sequence[Mapping[str, object]]
) -> PanelFileSizes:
    """Verify a manifest's bodies as `verify_panel_manifest_parts` does, and name the files the
    Panel lies in for a later `panel_files_stand`: the manifest's own and its bodies'."""
    paths = {resolver._feature_panel_manifest_path(snapshot_hash): None}
    parts = verify_panel_manifest_parts(resolver, chunks, held_files=paths)
    paths |= {part.path: None for part in parts if isinstance(part, PanelChunkFile)}
    return tuple((path, _file_size(path)) for path in paths)


def verify_panel_manifest_parts(
    resolver: ArtifactResolver,
    chunks: Sequence[Mapping[str, object]],
    *,
    held_files: dict[Path, None] | None = None,
) -> tuple[PanelPart, ...]:
    """Verify each admitted body before accepting a manifest without projecting rows.

    The bodies of one catalog are checked on one held snapshot of it, each against its own seal.
    `held_files` takes the catalog files they were checked in.
    """
    with stage_digests(open_stage_digests()):
        parts = open_panel_manifest_parts(resolver, chunks)
        held: dict[Path, dict[str, PanelCatalogChunk]] = {}
        for part in parts:
            if isinstance(part, PanelCatalogChunk):
                held.setdefault(part.root, {}).setdefault(part.binding.artifact_id, part)
        for root, bodies in held.items():
            with _verified_bodies(root, tuple(bodies.values()), held_files=held_files):
                pass
    return parts


def panel_snapshot_missing_files(
    resolver: ArtifactResolver, *, snapshot_hash: str, manifest_uri: str
) -> tuple[Path, ...]:
    """Report missing legacy files and verify every present Panel part through its owner."""
    manifest_path = resolver._feature_panel_manifest_path(snapshot_hash).resolve()
    if not manifest_path.is_file():
        return (manifest_path,)
    manifest = resolver.load_feature_panel_manifest(manifest_uri)
    chunks = manifest.get("chunks")
    if not isinstance(chunks, list):
        raise ValueError(f"feature_panel.chunk_unserved: manifest {snapshot_hash}")
    missing, present = [], []
    for chunk in chunks:
        if "storage" not in chunk:
            path = resolver._feature_panel_chunk_path(str(chunk["chunk_hash"])).resolve()
            if not path.is_file():
                missing.append(path)
                continue
        present.append(chunk)
    open_panel_manifest_parts(resolver, present)
    return tuple(missing)


@dataclass(frozen=True, slots=True)
class PanelStorageFacts:
    """Deduplicated native storage for the active and retained Panel parts."""

    compressed_bytes: int | None
    uncompressed_bytes: int | None
    reachable_bytes: int | None


def _panel_part_key(entry: Mapping[str, object]) -> tuple[str, str | None]:
    storage = entry.get("storage")
    artifact = PanelStorageBinding.from_payload(storage).artifact_id if "storage" in entry else None
    return str(entry["chunk_hash"]), artifact


def _panel_entries(directory: Path, suffix: str) -> Iterator[Path]:
    try:
        yield from (path for path in directory.iterdir() if path.name.lower().endswith(suffix))
    except FileNotFoundError:
        return  # a new workspace may not yet have this category


def panel_storage_facts(
    resolver: ArtifactResolver, entries: Sequence[Mapping[str, object]]
) -> PanelStorageFacts:
    """Measure native bodies once even when parts or data files are shared."""
    from alphalattice.foundation.data_layer import history_runtime  # lazy: live catalog owner

    active = {_panel_part_key(entry): entry for entry in entries}
    reachable = dict(active)
    for path in _panel_entries(resolver.root / "feature-panel" / "manifests", ".json"):
        manifest_hash = blake3_from_filename(path.stem)
        if manifest_hash is None:
            raise ValueError("artifact content hash must be tagged BLAKE3")
        manifest = resolver.load_feature_panel_manifest(
            resolver.feature_panel_manifest_uri(manifest_hash)
        )
        chunks = manifest.get("chunks")
        if not isinstance(chunks, list):
            raise ValueError("feature panel manifest has no chunk catalog")
        for entry in chunks:
            reachable.setdefault(_panel_part_key(entry), entry)

    paths: dict[tuple[str, str | None], set[tuple[Path | None, str]]] = {}
    catalog: dict[Path, dict[str, list[tuple[str, str | None]]]] = {}
    opened = open_panel_manifest_parts(resolver, list(reachable.values()))
    for key, part in zip(reachable, opened, strict=True):
        if isinstance(part, PanelChunkFile):
            paths[key] = {(None, str(part.path))}
        else:
            group = catalog.setdefault(part.root, {})
            group.setdefault(part.binding.artifact_id, []).append(key)

    for root, artifacts in catalog.items():
        query = (
            "SELECT artifact_id, filename FROM ("
            f" SELECT DISTINCT artifact_id, filename FROM {PART_ROWS}"
            " WHERE artifact_id IN (SELECT unnest(?::VARCHAR[])))"
            " QUALIFY bool_and(filename IS NOT NULL) OVER (PARTITION BY artifact_id)"
        )
        data_root = root.resolve()
        with history_runtime.stream_catalog(query, (list(artifacts),), root=root) as relation:
            if relation is None:
                continue
            with relation.to_arrow_reader(len(artifacts)) as files:
                for batch in files:
                    artifacts_read = batch[0].to_numpy(zero_copy_only=False)
                    filenames = batch[1].to_numpy(zero_copy_only=False)
                    for artifact, name in zip(artifacts_read, filenames, strict=True):
                        for key in artifacts[artifact]:
                            paths.setdefault(key, set()).add((data_root, name))

    sizes: dict[tuple[int, int] | Path, tuple[int, int]] = {}
    identities: dict[tuple[Path | None, str], tuple[int, int] | Path] = {}

    def measured(path: Path, root: Path | None) -> tuple[int, int] | Path:
        resolved = path.resolve(strict=True)
        if root is not None and not resolved.is_relative_to(root):
            raise ValueError("Panel body is outside the Data root")
        facts = resolved.stat()
        identity = (facts.st_dev, facts.st_ino) if facts.st_ino else resolved
        if identity not in sizes:
            footer = pq.read_metadata(resolved)
            sizes[identity] = (
                facts.st_size,
                sum(
                    footer.row_group(group).column(column).total_uncompressed_size
                    for group in range(footer.num_row_groups)
                    for column in range(footer.num_columns)
                ),
            )
        return identity

    for root, name in {path for part_paths in paths.values() for path in part_paths}:
        try:
            identities[(root, name)] = use_kept_body(Path(name), partial(measured, root=root))
        except (OSError, ValueError, pa.ArrowException) as error:
            raise ValueError(
                f"feature_panel.chunk_commitment_conflict: storage file {name}"
            ) from error
    contents = {key: {identities[path] for path in part_paths} for key, part_paths in paths.items()}

    def total(parts: Mapping[tuple[str, str | None], object], measure: int) -> int | None:
        if any(key not in contents for key in parts):
            return None
        unique = {identity for key in parts for identity in contents[key]}
        return sum(sizes[identity][measure] for identity in unique)

    return PanelStorageFacts(total(active, 0), total(active, 1), total(reachable, 0))


def panel_reachability(
    resolver: ArtifactResolver, *, root_manifest_uris: Sequence[str]
) -> ArtifactReachabilityReport:
    """Classify Data-owned Panel bodies and manifests by reachability."""
    from alphalattice.foundation.data_layer import history_runtime  # lazy: live catalog owner

    panel_root = resolver.root / resolver._FEATURE_PANEL_ROOT
    manifests = {
        identity: path
        for path in _panel_entries(panel_root / "manifests", ".json")
        if (identity := blake3_from_filename(path.stem)) is not None
    }
    chunks = {
        identity: path
        for path in _panel_entries(panel_root / "chunks", ".parquet")
        if (identity := blake3_from_filename(path.stem)) is not None
    }
    with history_runtime._array_reader() as (_, read):
        held = read(
            "SELECT a.content_digest FROM artifact a"
            " JOIN definition d ON d.definition_id = a.type_id AND d.version = a.type_version"
            " JOIN live_ref l ON l.artifact_id = a.artifact_id AND l.root_kind = 'workspace'"
            " JOIN workspace w ON w.workspace_id = l.root_id AND w.status = 'active'"
            " WHERE a.body_state = 'present' AND d.family = 'artifact_type'"
            " AND d.name = ? AND w.folder = ?",
            (PART_KIND, history_runtime.workspace_folder_key(resolver.root.parent)),
        )
    known_chunks = set(chunks) | {str(row[0]) for row in held}
    reachable_manifests: set[str] = set()
    reachable_chunks: set[str] = set()
    unknown: set[str] = set()
    for uri in root_manifest_uris:
        try:
            snapshot_hash = resolver._hash_from_uri(uri, "manifests")
            payload = resolver._load_feature_panel_manifest(
                resolver._feature_panel_manifest_path(snapshot_hash), snapshot_hash
            )
        except (FileNotFoundError, ValueError):
            unknown.add(uri)
            continue
        reachable_manifests.add(snapshot_hash)
        for item in payload.get("chunks", []):
            if not isinstance(item, dict) or not isinstance(item.get("chunk_hash"), str):
                unknown.add(uri)
                continue
            reachable_chunks.add(str(item["chunk_hash"]))
    all_known_paths = set(manifests.values()) | set(chunks.values())
    lifecycle_path = resolver._feature_panel_lifecycle_path()
    if lifecycle_path.is_file():
        all_known_paths.add(lifecycle_path)

    def unreadable(error: OSError) -> None:
        if not isinstance(error, FileNotFoundError):
            raise error

    incomplete = set()
    for folder, _, files in panel_root.walk(on_error=unreadable):
        for name in files:
            path = folder / name
            relative = str(path.relative_to(resolver.root))
            if name.endswith(".tmp"):
                incomplete.add(relative)
            elif path not in all_known_paths:
                unknown.add(relative)
    reachable = {resolver.feature_panel_manifest_uri(value) for value in reachable_manifests} | {
        resolver.feature_panel_chunk_uri(value) for value in reachable_chunks
    }
    unreferenced = {
        resolver.feature_panel_manifest_uri(value) for value in set(manifests) - reachable_manifests
    } | {resolver.feature_panel_chunk_uri(value) for value in known_chunks - reachable_chunks}
    return ArtifactReachabilityReport(
        reachable=tuple(sorted(reachable)),
        unreferenced=tuple(sorted(unreferenced)),
        incomplete_publication=tuple(sorted(incomplete)),
        unknown_owner=tuple(sorted(unknown)),
    )


def panel_manifest_hashes(resolver: ArtifactResolver) -> set[str]:
    """List the workspace's retained Panel versions."""
    return {
        identity
        for path in _panel_entries(
            resolver.root / resolver._FEATURE_PANEL_ROOT / "manifests", ".json"
        )
        if (identity := blake3_from_filename(path.stem)) is not None
    }


@dataclass(frozen=True, slots=True)
class LegacyPanelCleanupFile:
    """One confined legacy body named by an admitted storage cleanup plan."""

    _path: Path

    def exists(self) -> bool:
        """Read the physical presence of the admitted legacy body."""
        return self._path.exists()

    def digest(self) -> str:
        """Verify the body's bytes against the cleanup plan's trust scope."""
        return verified_file_digest(self._path)

    def unlink(self) -> None:
        """Release this file after the plan's start is journalled."""
        self._path.unlink()


def legacy_panel_cleanup_file(workspace: Path, relative: str) -> LegacyPanelCleanupFile | None:
    """Resolve only legacy Panel names, keeping their physical operations inside Data."""
    if not relative.startswith("artifacts/feature-panel/chunks/"):
        return None
    target = (workspace / relative).resolve()
    if (
        not relative.endswith(".parquet")
        or not target.is_relative_to(workspace)
        or target.relative_to(workspace).as_posix() != relative
    ):
        raise ValueError(
            "storage.retention_root_mismatch: Cleanup target is outside input storage."
        )
    return LegacyPanelCleanupFile(target)


def legacy_panel_retirement_targets(
    resolver: ArtifactResolver,
    *,
    active: str,
    protected: set[str],
    superseded: str | None,
    superseded_only: bool,
    busy: bool,
) -> dict[str, str]:
    """Prove the active Panel and name only unreferenced old bodies in the cleanup receipt."""
    from alphalattice.foundation.data_layer import history_runtime  # lazy: log owner

    def entries(identity: str) -> list[dict[str, Any]]:
        return resolver.load_feature_panel_manifest(resolver.feature_panel_manifest_uri(identity))[
            "chunks"
        ]

    def local_paths(chunks: Sequence[Mapping[str, object]]) -> set[Path]:
        return {
            resolver._feature_panel_chunk_path(str(chunk["chunk_hash"]))
            for chunk in chunks
            if "storage" not in chunk
        }

    current = entries(active)
    try:
        open_panel_manifest_parts(resolver, current)
    except (FileNotFoundError, ValueError) as error:
        raise ValueError("storage.current_panel_root_unavailable") from error
    if busy:
        return {}
    retained = local_paths(current)
    for identity in protected - {active}:
        retained.update(local_paths(entries(identity)))
    with history_runtime._array_reader() as (_, read):
        held = read(
            "SELECT DISTINCT p.value FROM artifact b"
            " JOIN live_ref h ON h.artifact_id = b.artifact_id AND h.root_kind = 'workspace'"
            " JOIN workspace source ON source.workspace_id ="
            " json_extract(b.shape, '$.panel_source_workspace_id'),"
            " json_each(b.shape, '$.legacy_panel_parts') p"
            " WHERE b.body_state = 'present' AND source.folder = ?",
            (history_runtime.workspace_folder_key(resolver.root.parent),),
        )
    retained.update(resolver._feature_panel_chunk_path(row[0]) for row in held)
    candidates = (
        (local_paths(entries(superseded)) if superseded is not None else set())
        if superseded_only
        else set(
            _panel_entries(resolver.root / resolver._FEATURE_PANEL_ROOT / "chunks", ".parquet")
        )
    )
    return {
        target.relative_to(resolver.root.parent).as_posix(): verified_file_digest(target)
        for target in sorted(candidates - retained)
        if target.is_file()
    }


@dataclass(frozen=True)
class PublishedPanelChunk(ArtifactDescriptor):
    """A semantic Panel descriptor carrying its committed physical binding."""

    storage: PanelStorageBinding | None
    writer_body_proof: tuple[str, str, str] | None = field(default=None, repr=False, compare=False)


class PanelArtifactResolver(ArtifactResolver):
    """Publish workspace Panel parts and manifests through Data."""

    def publish_feature_input(self, staged_path: Path, content_hash: str) -> ArtifactDescriptor:
        """Verify a staged Parquet and atomically publish it under its content hash."""
        metadata = place_feature_input_file(
            staged_path.resolve(),
            self._feature_input_path(content_hash),
            workspace=self.root.parent,
            content_hash=content_hash,
            verify=verified_file_digest,
        )
        return ArtifactDescriptor(
            kind=self._FEATURE_INPUT_KIND,
            content_hash=content_hash,
            metadata_hash=artifact_metadata_hash(metadata),
            uri=self.feature_input_uri(content_hash),
        )

    def resolve_feature_input(self, descriptor: ArtifactDescriptor) -> Path:
        """Return a Feature input body's path only to trusted Data Operations code.

        An admitted body is held to its Data admission: its digest, and the metadata map of its
        admitted schema. A body published before admission is read by its own footer, with no
        rewrite or admission at read time.
        """
        if descriptor.kind != self._FEATURE_INPUT_KIND:
            raise ValueError("unsupported artifact kind")
        if descriptor.uri != self.feature_input_uri(descriptor.content_hash):
            raise ValueError("feature-input URI does not match its content hash")
        path = self._feature_input_path(descriptor.content_hash)
        metadata = feature_input_metadata(self.root.parent, path, descriptor.content_hash)
        if artifact_metadata_hash(metadata) != descriptor.metadata_hash:
            raise ValueError("feature-input metadata hash does not match descriptor")
        return path

    def publish_feature_panel_chunk(
        self,
        *,
        table: pa.Table,
        content_hash: str,
        metadata: Mapping[str, str],
    ) -> PublishedPanelChunk:
        """Admit one ordered Arrow body before any manifest can refer to it."""
        from alphalattice.foundation.data_layer import history_runtime  # lazy: live Host admission

        self._require_hash(content_hash)
        sealed_metadata = dict(table.schema.metadata or {}) | {
            b"alphalattice.snapshot_kind": b"FeaturePanelChunk",
            b"alphalattice.chunk_hash": content_hash.encode("utf-8"),
            **{
                f"alphalattice.{key}".encode(): value.encode("utf-8")
                for key, value in metadata.items()
            },
        }
        _require_chunk_identity(sealed_metadata, content_hash)
        legacy_path = _legacy_panel_path(self, content_hash)
        if legacy_path.is_file():
            old = open_panel_chunk_file(
                legacy_path,
                content_hash,
                _compatibility_admission(self.root.parent, content_hash),
            )
            old_rows = table.replace_schema_metadata(sealed_metadata)
            if (
                not old.schema.equals(old_rows.schema, check_metadata=True)
                or replayed_panel_body(old_rows, storage=None, stored=old.raw_digest)[0]
                != old.raw_digest
            ):
                raise ValueError(f"feature_panel.chunk_commitment_conflict: {content_hash}")
            return PublishedPanelChunk(
                kind="feature-panel-chunk",
                content_hash=content_hash,
                metadata_hash=artifact_metadata_hash(sealed_metadata),
                uri=self.feature_panel_chunk_uri(content_hash),
                storage=None,
            )
        workspace = history_runtime.kept_file_workspace(self.root.parent)
        if workspace is None:
            raise DataError(
                "Panel publication has no registered workspace",
                code="data_layer.panel_workspace_unavailable",
            )
        _log, root, port = history_runtime._result_writer(None)
        admission = port.publish_panel_part(
            table.replace_schema_metadata(sealed_metadata),
            content_hash=content_hash,
            workspace=workspace,
        )
        return PublishedPanelChunk(
            kind="feature-panel-chunk",
            content_hash=content_hash,
            metadata_hash=artifact_metadata_hash(sealed_metadata),
            uri=self.feature_panel_chunk_uri(content_hash),
            storage=PanelStorageBinding(admission.artifact_id, admission.catalog_snapshot),
            writer_body_proof=(
                (str(root), admission.artifact_id, admission.written_body_digest)
                if admission.written_body_digest is not None
                else None
            ),
        )

    def publish_feature_panel_manifest(
        self, *, payload: Mapping[str, object], snapshot_hash: str
    ) -> ArtifactDescriptor:
        """Publish and sync a path-free JSON manifest before retiring its staging."""
        self._require_hash(snapshot_hash)
        if payload.get("snapshot_hash") != snapshot_hash:
            raise ValueError("feature panel manifest hash does not match its payload")

        identity = dict(payload)
        identity.pop("snapshot_hash")
        if feature_panel_manifest_identity(identity, ensure_ascii=False) != snapshot_hash:
            raise ValueError("feature panel manifest payload hash is invalid")
        target = self._feature_panel_manifest_path(snapshot_hash)
        exists = target.exists()
        if exists:
            # A prior manifest owns its original proofs for this semantic identity.
            payload, metadata_hash = self._admitted_panel_manifest(
                self.feature_panel_manifest_uri(snapshot_hash), wire_digest=True
            )
        else:
            metadata_hash = None
        chunks = payload.get("chunks")
        if not isinstance(chunks, list):
            raise ValueError("feature panel manifest carries no chunk descriptors")
        if any(not isinstance(chunk, dict) for chunk in chunks):
            raise ValueError("feature panel manifest chunk descriptor is invalid")
        for part, chunk in zip(verify_panel_manifest_parts(self, chunks), chunks, strict=True):
            if part.row_count != int(str(chunk["row_count"])):
                raise ValueError("feature panel chunk row count does not match descriptor")
        if metadata_hash is None:
            serialized = canonical_json(payload, ensure_ascii=False).encode("utf-8")
            metadata_hash = publish_panel_manifest_file(
                target, serialized, workspace=self.root.parent
            )
        return ArtifactDescriptor(
            kind="feature-panel-manifest",
            content_hash=snapshot_hash,
            metadata_hash=metadata_hash,
            uri=self.feature_panel_manifest_uri(snapshot_hash),
        )

    def open_feature_panel_chunk_ref(
        self, *, uri: str, content_hash: str, metadata_hash: str
    ) -> PanelChunkFile:
        """Bind a manifest descriptor to its verified Data-owned compatibility body."""
        part = open_panel_part(
            self, uri=uri, content_hash=content_hash, metadata_hash=metadata_hash
        )
        assert isinstance(part, PanelChunkFile)
        return part
