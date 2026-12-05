"""The Panel's Data-owned compatibility body and its sealed Parquet facts."""

from __future__ import annotations

import json
import os
from collections.abc import Callable, Mapping, Sequence
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO
from uuid import uuid4

import pyarrow as pa
import pyarrow.parquet as pq

from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.domain_contracts.identity import canonical_json
from alphalattice.capabilities.domain_contracts.persistence import (
    DURABLE_REPLACE_DELAYS,
    fsync_directory,
    replace_durably,
    replace_with_retry,
)
from alphalattice.control.workspace_runtime.artifacts import (
    ArtifactDescriptor,
    ArtifactResolver,
    artifact_metadata_hash,
)
from alphalattice.control.workspace_runtime.content_store import verified_request_value
from alphalattice.control.workspace_runtime.verified_facts import (
    file_read_stamp,
    record_sealed_file,
    verified_file_digest,
)
from alphalattice.foundation.data_layer.panel_catalog import (
    BODY_ROWS,
    CLOSURE_KIND,
    FEATURE_INPUT_KIND,
    PART_KIND,
    RETENTION_KIND,
    PanelFileSeal,
    admit_panel_files,
)
from alphalattice.foundation.data_layer.root import link_body
from alphalattice.kernel.identity import SealingOutput, integrity_blake3, seal_bytes, tagged_blake3


@dataclass(frozen=True, slots=True)
class PanelChunkFile:
    """A compatibility part admitted against its recorded kind and logical digest."""

    path: Path
    schema: pa.Schema
    _footer: pq.FileMetaData
    _admission: PanelFileSeal | None

    def rows(self, columns: list[str] | None = None) -> pa.Table:
        """Read the requested columns from the exact compatibility body that was admitted."""
        if self._admission is None:
            return pq.read_table(self.path, columns=columns)
        with self.path.open("rb") as stream:
            stamp = file_read_stamp(stream)
            _require_panel_digest(self.path, self._admission, handle=stream)
            with closing(pq.ParquetFile(stream)) as body:
                rows = body.read(columns=columns)
            if file_read_stamp(stream) != stamp:
                raise ValueError("feature_panel.chunk_commitment_conflict")
        return rows

    @property
    def raw_digest(self) -> str:
        """The verified physical commitment, using the older file proof for a legacy body."""
        if self._admission is not None:
            _require_panel_digest(self.path, self._admission)
            return self._admission.body_digest
        return verified_file_digest(self.path)

    @property
    def row_count(self) -> int:
        """The number of ordered values in this sealed part."""
        return self._footer.num_rows

    @property
    def byte_count(self) -> int:
        """The size of the existing compatibility bytes."""
        return self.path.stat().st_size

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
    path: Path, admission: PanelFileSeal, *, handle: BinaryIO | None = None
) -> None:
    if verified_file_digest(path, handle=handle) != admission.body_digest:
        raise ValueError("feature_panel.chunk_commitment_conflict")


def open_panel_chunk_file(
    path: Path, content_hash: str, admission: PanelFileSeal | None = None
) -> PanelChunkFile:
    """Bind a compatibility body before a caller projects data or reads physical facts."""

    if not path.is_file():
        raise FileNotFoundError("content-addressed feature panel chunk is missing")
    with path.open("rb") as stream:
        if admission is not None:
            stamp = file_read_stamp(stream)
            _require_panel_digest(path, admission, handle=stream)
        with closing(pq.ParquetFile(stream)) as body:
            schema, footer = body.schema_arrow, body.metadata
        if admission is not None and (
            file_read_stamp(stream) != stamp
            or footer.num_rows != admission.row_count
            or schema.serialize().to_pybytes() != admission.schema_wire
        ):
            raise ValueError("feature_panel.chunk_commitment_conflict")
    _require_chunk_identity(schema.metadata or {}, content_hash)
    return PanelChunkFile(path, schema, footer, admission)


def _require_chunk_identity(metadata: Mapping[bytes, bytes], content_hash: str) -> None:
    """Refuse a chunk map that is not a Feature Panel chunk of `content_hash`: the one rule its
    reader holds a file to and its writer holds the map to before any byte is written."""
    if metadata.get(b"alphalattice.snapshot_kind") != b"FeaturePanelChunk":
        raise ValueError("artifact is not a FeaturePanelChunk")
    if metadata.get(b"alphalattice.chunk_hash", b"").decode("utf-8") != content_hash:
        raise ValueError("feature panel chunk hash does not match requested URI")


def publish_panel_chunk_file(
    target: Path,
    table: pa.Table,
    *,
    content_hash: str,
    metadata: Mapping[str, str],
    admission: PanelFileSeal | None = None,
    held_body: Path | None = None,
) -> Mapping[bytes, bytes]:
    """Publish the one body current path readers use, or read its original sealed metadata.

    A new body is hashed as it is written, synced and published, and its digest recorded with no
    read of its bytes."""

    supplied = {
        b"alphalattice.snapshot_kind": b"FeaturePanelChunk",
        b"alphalattice.chunk_hash": content_hash.encode("utf-8"),
        **{
            f"alphalattice.{key}".encode(): value.encode("utf-8") for key, value in metadata.items()
        },
    }
    if (local := target.exists()) or held_body is not None:
        existing_path = target if local else held_body
        assert existing_path is not None
        existing = open_panel_chunk_file(existing_path, content_hash, admission)
        kept = existing.schema.metadata or {}
        if existing.row_count != table.num_rows or any(
            kept.get(key) != value for key, value in supplied.items()
        ):
            raise ValueError("feature_panel.chunk_commitment_conflict")
        if existing_path != target:
            assert admission is not None
            link_body(
                existing_path, target, verify=lambda path: _require_panel_digest(path, admission)
            )
        return kept

    target.parent.mkdir(parents=True, exist_ok=True)
    # Parquet keeps the schema metadata it is given byte for byte: the writer's map is the file's.
    merged = dict(table.schema.metadata or {}) | supplied
    _require_chunk_identity(merged, content_hash)  # the checks its reader makes, before a write
    staged = target.with_name(f".{target.name}.{uuid4().hex}.tmp")
    try:
        with SealingOutput(staged) as output:
            pq.write_table(table.replace_schema_metadata(merged), output, compression="zstd")
            sealed = output.seal()
        with staged.open("r+b") as handle:
            os.fsync(handle.fileno())
        replace_with_retry(staged, target)
        record_sealed_file(target, sealed, published=True)  # a content-addressed body
    finally:
        staged.unlink(missing_ok=True)
    return merged


def publish_feature_input_file(target: Path, table: pa.Table) -> None:
    """Publish the separately sealed Feature Input compatibility body."""

    target.parent.mkdir(parents=True, exist_ok=True)
    staged = target.with_name(f".{target.name}.{uuid4().hex}.tmp")
    try:
        pq.write_table(table, staged, compression="zstd")
        replace_with_retry(staged, target)
    finally:
        staged.unlink(missing_ok=True)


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


def _closure_source(
    source: Path | bytes | memoryview, content_hash: str, kind: str
) -> tuple[Path | pa.BufferReader, pa.Schema]:

    held = source if isinstance(source, Path) else pa.BufferReader(source)
    with closing(pq.ParquetFile(held)) as parquet:
        schema = parquet.schema_arrow
    metadata = schema.metadata or {}
    if metadata.get(b"alphalattice.content_hash", b"").decode("ascii") != content_hash:
        raise ValueError("closure Parquet content hash metadata is invalid")
    if metadata.get(b"alphalattice.closure_kind", b"").decode("utf-8") != kind:
        raise ValueError("closure Parquet kind metadata is invalid")
    return held, schema


def verify_panel_closure(source: bytes | memoryview, *, content_hash: str, kind: str) -> pa.Schema:
    """Return the exact schema under the compatibility body's logical commitment."""
    return _closure_source(source, content_hash, kind)[1]


def read_panel_closure(
    source: Path | bytes,
    *,
    content_hash: str,
    kind: str,
    digest: str,
    byte_count: int,
    row_count: int,
    sealed: Callable[[Path, str], bool],
) -> pa.Table:
    """Read exactly the rows of a proved compatibility closure body."""

    if isinstance(source, Path):
        if not source.is_file():
            raise FileNotFoundError("closure Parquet artifact is missing")
        held, _ = _closure_source(source, content_hash, kind)
        valid, size = sealed(source, digest), source.stat().st_size
    else:
        valid, size = panel_closure_digest(source) == digest, len(source)
        if not valid:
            raise ValueError("closure Parquet physical hash does not match its reference")
        held, _ = _closure_source(source, content_hash, kind)
    if not valid:
        raise ValueError("closure Parquet physical hash does not match its reference")
    if size != byte_count:
        raise ValueError("closure Parquet byte count does not match its reference")
    result = pq.read_table(held)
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
    admit_panel_proofs(workspace, [(content_hash, serialized)], kind=RETENTION_KIND)
    if exists:
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    staged = target.with_name(f".{target.name}.{uuid4().hex}.tmp")
    try:
        staged.write_bytes(serialized)
        replace_with_retry(staged, target)
    finally:
        staged.unlink(missing_ok=True)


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


def publish_panel_manifest_file(
    target: Path,
    serialized: bytes,
    *,
    workspace: Path,
    seals: Callable[[], Sequence[PanelFileSeal]],
) -> str:
    """Expose the canonical manifest only after its part admissions and holds are durable, and
    return the digest of its bytes, taken as they were written."""
    admit_workspace_panel_files(workspace, seals)
    target.parent.mkdir(parents=True, exist_ok=True)
    staged = target.with_name(f".{target.name}.{uuid4().hex}.tmp")
    try:
        sealed = seal_bytes(staged, serialized)
        replace_durably(staged, target)
    finally:
        staged.unlink(missing_ok=True)
    fsync_directory(target.parent.parent)
    fsync_directory(target.parent.parent.parent)
    fsync_directory(workspace)
    return record_sealed_file(target, sealed)


def place_panel_closure_file(
    target: Path, body: bytes | memoryview, *, sealed: bool = False
) -> str | None:
    """Place the one compatibility file in a folder-backed closure. A `sealed` body is hashed once
    as it is written and synced, and its digest recorded with no read of the file and returned."""
    target.parent.mkdir(parents=True, exist_ok=True)
    staged = target.with_name(f".{target.name}.{uuid4().hex}.tmp")
    try:
        seal = None
        if sealed:
            seal = seal_bytes(staged, body)
            with staged.open("r+b") as handle:
                os.fsync(handle.fileno())
        else:
            staged.write_bytes(body)
        replace_with_retry(staged, target, delays=DURABLE_REPLACE_DELAYS)
        return None if seal is None else record_sealed_file(target, seal)
    finally:
        staged.unlink(missing_ok=True)


def _feature_input_facts(path: Path, digest: str, *, placed: bool) -> tuple[pa.Schema, int]:

    if not path.is_file():
        raise FileNotFoundError("content-addressed feature input is missing")
    with closing(pq.ParquetFile(path)) as body:
        schema, row_count = body.schema_arrow, body.metadata.num_rows
    metadata = schema.metadata or {}
    if placed and metadata.get(b"alphalattice.snapshot_kind") != b"FeatureInputSnapshot":
        raise ValueError("artifact is not a FeatureInputSnapshot")
    if metadata.get(b"alphalattice.snapshot_hash", b"").decode("utf-8") != digest:
        if not placed:
            raise ValueError("staged feature snapshot hash does not match its metadata")
        raise ValueError("artifact snapshot hash does not match requested URI")
    return schema, row_count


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
        lambda: [
            PanelFileSeal(kind, content_hash, b"", panel_closure_digest(body), 1, "json")
            for content_hash, body in proofs
        ],
    )


def _read_panel_file_seal(root: Path, artifact_id: str, content_hash: str) -> PanelFileSeal:
    """Read the one immutable compatibility seal named by a committed artifact."""
    from alphalattice.foundation.data_layer import history_runtime  # lazy: live catalog owner

    query = (
        "SELECT schema_wire, body_digest, row_count, storage_form, count(*) OVER ()"
        f" FROM {BODY_ROWS}"
        " WHERE artifact_id = ? AND kind = ? AND content_hash = ? LIMIT 1"
    )
    with history_runtime.catalog_projection(
        "panel_compatibility_seal", query, (artifact_id, PART_KIND, content_hash), root=root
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
        PART_KIND, content_hash, body[0][0].as_py(), body[1][0].as_py(), body[2][0].as_py()
    )


def _compatibility_admission(
    workspace: Path, content_hash: str, *, shared: bool = False
) -> tuple[PanelFileSeal | None, tuple[Path, ...]]:
    """Select the admitted compatibility seal, and its holder folders for shared publication."""
    from alphalattice.foundation.data_layer import history_runtime  # lazy: live catalog owner

    with history_runtime._array_reader() as (root, read):
        rows = read(
            "SELECT a.artifact_id, a.body_state FROM artifact a"
            " JOIN definition d ON d.definition_id = a.type_id AND d.version = a.type_version"
            " JOIN workspace target ON target.folder = ? AND target.status = 'active'"
            " WHERE d.family = 'artifact_type' AND d.name = ? AND a.content_digest = ?"
            " AND (? OR EXISTS (SELECT 1 FROM live_ref l WHERE l.artifact_id = a.artifact_id"
            " AND l.root_kind = 'workspace' AND l.root_id = target.workspace_id))",
            (str(workspace.resolve()), PART_KIND, content_hash, shared),
        )
        if not rows:
            return None, ()
        if len(rows) != 1 or rows[0][1] != "present":
            raise ValueError("feature_panel.chunk_unserved")
        artifact_id = rows[0][0]
        folders = (
            tuple(
                Path(row[0])
                for row in read(
                    "SELECT w.folder FROM live_ref l JOIN workspace w ON w.workspace_id = l.root_id"
                    " WHERE l.artifact_id = ? AND l.root_kind = 'workspace'"
                    " AND w.status = 'active' AND w.folder IS NOT NULL ORDER BY w.workspace_id",
                    (artifact_id,),
                )
            )
            if shared
            else ()
        )
    seal = verified_request_value(
        ("panel-compatibility-seal", str(root), artifact_id, content_hash),
        lambda: _read_panel_file_seal(root, artifact_id, content_hash),
        nbytes=lambda value: len(value.schema_wire),
    )
    return seal, folders


class PanelArtifactResolver(ArtifactResolver):
    """Resolve the workspace's Panel addresses through Data's compatibility storage."""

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

    def publish_feature_panel_chunk(
        self,
        *,
        table: pa.Table,
        content_hash: str,
        metadata: Mapping[str, str],
    ) -> ArtifactDescriptor:
        """Atomically publish one semantic, year-bounded panel chunk."""
        self._require_hash(content_hash)
        target = self._feature_panel_chunk_path(content_hash)
        admission, folders = _compatibility_admission(self.root.parent, content_hash, shared=True)
        held_body = None
        if admission is not None and not target.exists():
            candidates = (
                ArtifactResolver(folder / "artifacts")._feature_panel_chunk_path(content_hash)
                for folder in folders
            )
            held_body = next((path for path in candidates if path.is_file()), None)
            if held_body is None:
                raise FileNotFoundError("content-addressed feature panel chunk is missing")
        stored_metadata = publish_panel_chunk_file(
            target,
            table,
            content_hash=content_hash,
            metadata=metadata,
            admission=admission,
            held_body=held_body,
        )
        return ArtifactDescriptor(
            kind="feature-panel-chunk",
            content_hash=content_hash,
            metadata_hash=artifact_metadata_hash(stored_metadata),
            uri=self.feature_panel_chunk_uri(content_hash),
        )

    def publish_feature_panel_manifest(
        self, *, payload: Mapping[str, object], snapshot_hash: str
    ) -> ArtifactDescriptor:
        """Publish and sync a path-free JSON manifest before retiring its staging."""
        self._require_hash(snapshot_hash)
        if payload.get("snapshot_hash") != snapshot_hash:
            raise ValueError("feature panel manifest hash does not match its payload")

        target = self._feature_panel_manifest_path(snapshot_hash)
        serialized = canonical_json(payload, ensure_ascii=False).encode("utf-8")
        if target.exists():
            existing = self._load_feature_panel_manifest(target, snapshot_hash)
            if existing != json.loads(serialized):
                raise ValueError("feature panel manifest identity was reused with new content")

        def seals() -> list[PanelFileSeal]:
            files = []
            chunks = payload.get("chunks")
            if not isinstance(chunks, list):
                raise ValueError("feature panel manifest carries no chunk descriptors")
            for chunk in chunks:
                if not isinstance(chunk, dict):
                    raise ValueError("feature panel manifest chunk descriptor is invalid")
                digest = str(chunk["chunk_hash"])
                part = self.open_feature_panel_chunk_ref(
                    uri=str(chunk["uri"]),
                    content_hash=digest,
                    metadata_hash=str(chunk["metadata_hash"]),
                )
                if part.row_count != int(str(chunk["row_count"])):
                    raise ValueError("feature panel chunk row count does not match descriptor")
                files.append(
                    PanelFileSeal(
                        PART_KIND,
                        digest,
                        part.schema.serialize().to_pybytes(),
                        part.raw_digest,
                        part.row_count,
                    )
                )
            return files

        metadata_hash = publish_panel_manifest_file(
            target, serialized, workspace=self.root.parent, seals=seals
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
        if uri != self.feature_panel_chunk_uri(content_hash):
            raise ValueError("feature panel chunk URI does not match its content hash")
        admission, _ = _compatibility_admission(self.root.parent, content_hash)
        part = open_panel_chunk_file(
            self._feature_panel_chunk_path(content_hash), content_hash, admission
        )
        if artifact_metadata_hash(part.schema.metadata or {}) != metadata_hash:
            raise ValueError("feature panel chunk metadata hash does not match descriptor")
        return part

    def resolve_feature_panel_chunk(self, descriptor: ArtifactDescriptor) -> Path:
        """Resolve the compatibility URI through the same admitted body check."""
        if descriptor.kind != "feature-panel-chunk":
            raise ValueError("artifact is not a feature panel chunk")
        return self.open_feature_panel_chunk_ref(
            uri=descriptor.uri,
            content_hash=descriptor.content_hash,
            metadata_hash=descriptor.metadata_hash,
        ).path
