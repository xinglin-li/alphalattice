"""Content-addressed storage for causal execution outcomes."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Final, cast

import pyarrow as pa
import pyarrow.compute as pc
from pydantic import BaseModel

from alphalattice.capabilities.domain_contracts.arrow_identity import (
    canonical_row_hashes,
    canonical_utf8_row_list_wire,
)
from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.control.workspace_runtime.artifacts import ArtifactDescriptor
from alphalattice.control.workspace_runtime.content_store import verified_source_value
from alphalattice.control.workspace_runtime.named_files import holds_documents
from alphalattice.control.workspace_runtime.verified_facts import (
    verified_file_digest,
    write_sealed_file,
)
from alphalattice.foundation.data_layer import history
from alphalattice.foundation.data_layer.named_files import NamedFiles, named_files
from alphalattice.kernel.files import path_spelling, resolved_path
from alphalattice.kernel.identity import (
    blake3_digest,
    blake3_filename,
    canonical_json,
    identity_blake3,
    integrity_blake3,
    is_blake3,
    tagged_blake3,
)

from .compile import _SCHEMA_ID, _schema
from .contracts import (
    CausalExecutionOutcomeChunk,
    LocalQAOutcomePreparationFile,
    LocalQAOutcomePreparationHead,
    LocalQAOutcomePreparationMarker,
    LocalQAOutcomePreparationPart,
    LocalQAOutcomePreparationRetentionInventory,
)

#: Storage category of the artifact method seal. It lives beside the manifest
#: rather than inside it because the manifest's bytes are frozen, and a seal is
#: a separate assertion about a snapshot rather than a field of one.
METHOD_BINDING_CATEGORY = "method-bindings"

#: Terminal authority for a method-bound snapshot. Separate from the binding
#: because a binding on disk proves only that a well-formed file exists; the
#: marker is what the publisher writes last, so its presence is the claim.
METHOD_SEAL_MARKER_CATEGORY = "method-seal-markers"

#: The development-only successor snapshot and its publication marker. Separate
#: categories rather than shared directories, so a reader of the frozen contract
#: never has to decide which of two schemas a file in "manifests" is -- and a
#: scope that carries no sealed holdout cannot be reached by a consumer looking
#: for one.
DEVELOPMENT_ONLY_MANIFEST_CATEGORY = "development-only-manifests"
DEVELOPMENT_ONLY_MARKER_CATEGORY = "development-only-markers"

LOCAL_QA_PREPARATION_CATEGORY = "local-qa-preparation"
RELEASE_CATEGORY: Final = "policy-holdout-releases"
CLAIM_CATEGORY: Final = f"{RELEASE_CATEGORY}/by-claim"
"""Where the entry of each claim says which release it has."""

PLACE: Final = Path("artifacts", "data-operations", "execution-outcomes")
"""Where a workspace's own outcomes are named: under it, on the log, each document has its name."""
ABOUT: Final[Mapping[str, str | None]] = {
    "manifests": "listing_set_hash",
    DEVELOPMENT_ONLY_MANIFEST_CATEGORY: "listing_set_hash",
    "markers": "snapshot_hash",
    DEVELOPMENT_ONLY_MARKER_CATEGORY: "snapshot_hash",
    METHOD_SEAL_MARKER_CATEGORY: "snapshot_hash",
    "receipts": "source_watermark_hash",
    METHOD_BINDING_CATEGORY: None,
    RELEASE_CATEGORY: None,
    CLAIM_CATEGORY: None,
}
"""Every category of the documents, and the field one is looked for by where its own identity is
not known."""


def _unmoved(workspace: Path) -> bool:
    """Whether the workspace's folder still holds a document the upgrade has not moved."""
    folders = (workspace / PLACE / name for name in ABOUT)
    return any(holds_documents(folder) for folder in folders)


_CHUNK_ROW_COUNT_INVALID = "causal execution outcome catalog row count is invalid"


def chunk_identity(ordered: pa.Table) -> str:
    """A chunk's identity: the canonical JSON of (listing, formation, row hash) per row, its rows
    ordered by formation session and listing. The rows are encoded from the columns in the
    canonical encoder's ASCII spelling, a formation session as ``str(value)``
    (`canonical_utf8_row_list_wire`): the same bytes, without a Python value per cell."""
    keys = ordered.select(["listing_id", "formation_session", "row_hash"])
    digest = identity_blake3(b'{"rows":')
    digest.update(canonical_utf8_row_list_wire(keys, ensure_ascii=True))
    digest.update(b',"schema":')
    digest.update(canonical_json(_SCHEMA_ID).encode("ascii"))
    digest.update(b"}")
    return tagged_blake3(digest)


_ROW_PROOF_BATCH_ROWS = 1024


def rows_intact(table: pa.Table) -> bool:
    """Prove canonical row digests in bounded Arrow batches."""
    clocks = tuple(field.name for field in table.schema if pa.types.is_timestamp(field.type))
    for batch in table.to_reader(max_chunksize=_ROW_PROOF_BATCH_ROWS):
        values = pa.Table.from_batches([batch]).drop_columns(["row_hash"])
        for name in clocks:
            index = values.schema.get_field_index(name)
            # Arrow's UTC spelling keeps exact microseconds. Python's datetime
            # string omits a zero fraction and spells the UTC offset explicitly.
            clock = pc.replace_substring_regex(
                pc.cast(values.column(index), pa.string()), r"(?:\.000000)?Z$", "+00:00"
            )
            values = values.set_column(index, name, clock)
        actual = pa.array(canonical_row_hashes(values), type=pa.string())
        if not actual.equals(batch.column("row_hash")):
            return False
    return True


def _chunk_payload_matches(ordered: pa.Table, content_hash: str) -> bool:
    return rows_intact(ordered) and chunk_identity(ordered) == content_hash


def carried_chunk_check(
    _workspace: Path, content_hash: str, profile: object, table: pa.Table
) -> None:
    """Refuse a carried outcome chunk that carries a profile, as none is written for one, or whose
    rows are not the ones `content_hash` names: each row's hash over its values, and the chunk's
    over its rows' (listing, formation, row hash)."""
    ordered = (
        table.cast(_schema())
        .combine_chunks()
        .sort_by([("formation_session", "ascending"), ("listing_id", "ascending")])
    )
    if profile is not None or not _chunk_payload_matches(ordered, content_hash):
        raise ValueError("causal_outcomes.chunk_identity_invalid")


def _local_qa_json(value: LocalQAOutcomePreparationHead | LocalQAOutcomePreparationMarker) -> bytes:
    return json.dumps(
        value.model_dump(mode="json"), ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")


class _ExecutionOutcomeArtifactStore:
    _PREFIX = "playpen://data-operations/execution-outcomes/"

    def __init__(
        self, artifact_root: Path, *, preparation_capacity: Callable[[int], None] | None = None
    ) -> None:
        self.root = artifact_root.resolve() / "data-operations" / "execution-outcomes"
        self._preparation_capacity = preparation_capacity
        self._files: NamedFiles | None = None

    @property
    def files(self) -> NamedFiles:
        """The documents, decided at the first use: a store reads one place."""
        if self._files is None:
            self._files = named_files(self.root, PLACE, _unmoved)
        return self._files

    @staticmethod
    def _require_local_qa_hash(value: str) -> None:
        if not is_blake3(value):
            raise ValueError("causal_outcomes.qa_preparation_reference_invalid")

    def _local_qa_path(self, category: str, value: str, suffix: str) -> Path:
        self._require_local_qa_hash(value)
        return (
            self.root
            / LOCAL_QA_PREPARATION_CATEGORY
            / category
            / f"{blake3_filename(value)}.{suffix}"
        )

    def _local_qa_marker_path(self) -> Path:
        return self.root / LOCAL_QA_PREPARATION_CATEGORY / "markers" / "current.json"

    def _read_local_qa_marker(self) -> LocalQAOutcomePreparationMarker | None:
        path = self._local_qa_marker_path()
        if not path.exists():
            # Uncommitted parts/heads can survive a process death. Only the
            # last-written marker grants durable preparation reuse.
            return None
        try:
            content = path.read_bytes()
            marker = cast(
                LocalQAOutcomePreparationMarker,
                LocalQAOutcomePreparationMarker.model_validate_json(content),
            )
            if content != _local_qa_json(marker):
                raise ValueError("noncanonical marker bytes")
            return marker
        except (OSError, ValueError) as exc:
            raise ValueError("causal_outcomes.qa_preparation_marker_invalid") from exc

    def _read_local_qa_head(self, head_hash: str) -> LocalQAOutcomePreparationHead:
        path = self._local_qa_path("heads", head_hash, "json")
        try:
            content = path.read_bytes()
        except FileNotFoundError as exc:
            raise ValueError("causal_outcomes.qa_preparation_missing") from exc
        except OSError as exc:
            raise ValueError("causal_outcomes.qa_preparation_head_invalid") from exc
        try:
            head = cast(
                LocalQAOutcomePreparationHead,
                LocalQAOutcomePreparationHead.model_validate_json(content),
            )
            if head.content_hash != head_hash or content != _local_qa_json(head):
                raise ValueError("head bytes disagree")
            return head
        except ValueError as exc:
            raise ValueError("causal_outcomes.qa_preparation_head_invalid") from exc

    def _read_local_qa_table(self, head: LocalQAOutcomePreparationHead) -> bytes:
        tables: list[tuple[pa.Table, int]] = []
        for part in head.parts:
            path = self._local_qa_path("parts", part.file_hash, "parquet")
            table = history.read_local_qa_part(
                path, _schema(), byte_count=part.byte_count, file_hash=part.file_hash
            )
            if table.num_rows != part.row_count:
                raise ValueError("causal_outcomes.qa_preparation_part_invalid")
            if tagged_blake3(integrity_blake3(history.local_qa_ipc(table))) != part.ipc_hash:
                raise ValueError("causal_outcomes.qa_preparation_ipc_mismatch")
            tables.append((table, part.point_count))
        table = history.canonical_local_qa_table(
            pa.concat_tables(
                [
                    table.slice(index * count, count)
                    for index in range(head.listing_count)
                    for table, count in tables
                ]
            ).combine_chunks(),
            _schema(),
        )
        content: bytes = history.local_qa_ipc(table)
        if (
            table.num_rows != head.listing_count * head.matured_point_count
            or tagged_blake3(integrity_blake3(content)) != head.ipc_hash
        ):
            raise ValueError("causal_outcomes.qa_preparation_ipc_mismatch")
        return content

    def load_local_qa_preparation(self) -> tuple[LocalQAOutcomePreparationHead, pa.Table] | None:
        """Read the sealed current QA head; missing or corrupt dependencies refuse."""
        marker = self._read_local_qa_marker()
        if marker is None:
            return None
        head = self._read_local_qa_head(marker.current_head_hash)
        paths = [
            self._local_qa_marker_path(),
            self._local_qa_path("heads", head.content_hash, "json"),
        ]
        commitments = [
            tagged_blake3(integrity_blake3(_local_qa_json(marker))),
            tagged_blake3(integrity_blake3(_local_qa_json(head))),
        ]
        for part in head.parts:
            paths.append(self._local_qa_path("parts", part.file_hash, "parquet"))
            commitments.append(part.file_hash)

        def verified() -> bytes:
            # Verify the small records again after leases were acquired: parsed
            # heads may have been replaced between discovery and admission.
            for path, expected in zip(paths, commitments, strict=True):
                if path.suffix == ".parquet":
                    # _read_local_qa_table verifies these exact bytes once.
                    continue
                try:
                    actual = verified_file_digest(path)
                except FileNotFoundError as exc:
                    raise ValueError("causal_outcomes.qa_preparation_missing") from exc
                if actual != expected:
                    raise ValueError("causal_outcomes.qa_preparation_part_invalid")
            return self._read_local_qa_table(head)

        content = verified_source_value(
            identity=("local-qa-outcome-preparation", head.content_hash, *commitments),
            sources=tuple(paths),
            builder=verified,
            nbytes=len,
        )
        return head, history.read_local_qa_ipc(content)

    def _write_local_qa(
        self,
        path: Path,
        content: bytes | memoryview,
        *,
        replace: bool = False,
        digest: str | None = None,
    ) -> None:
        if path.exists():
            existing = path.read_bytes()
            if existing == content:
                return
            if not replace:
                raise ValueError("causal_outcomes.qa_preparation_part_invalid")
        if self._preparation_capacity is None:
            raise ValueError("causal_outcomes.qa_preparation_capacity_required")
        self._preparation_capacity(len(content))
        path.parent.mkdir(parents=True, exist_ok=True)
        write_sealed_file(path, content, digest=digest)

    def publish_local_qa_preparation(
        self,
        *,
        table: pa.Table,
        increment: pa.Table | None,
        previous: LocalQAOutcomePreparationHead | None,
        values: Mapping[str, object],
    ) -> LocalQAOutcomePreparationHead:
        """Write only a base or new rows, their immutable head, and the marker last."""
        if self._preparation_capacity is None:
            raise ValueError("causal_outcomes.qa_preparation_capacity_required")
        ipc_hash = tagged_blake3(integrity_blake3(history.local_qa_ipc(table)))
        if (
            previous is not None
            and ipc_hash == previous.ipc_hash
            and all(getattr(previous, name) == value for name, value in values.items())
        ):
            return previous
        selected = table if previous is None else increment
        part = None
        if selected is not None:
            selected = history.canonical_local_qa_table(selected, _schema())
            content = history.local_qa_part_bytes(selected)
            file_hash = tagged_blake3(integrity_blake3(content))
            part = LocalQAOutcomePreparationPart.create(
                role="BASE" if previous is None else "INCREMENT",
                listing_count=values["listing_count"],
                point_count=selected.num_rows // cast(int, values["listing_count"]),
                row_count=selected.num_rows,
                ipc_hash=tagged_blake3(integrity_blake3(history.local_qa_ipc(selected))),
                file_hash=file_hash,
                byte_count=len(content),
            )
            self._write_local_qa(
                self._local_qa_path("parts", file_hash, "parquet"), content, digest=file_hash
            )
        head = LocalQAOutcomePreparationHead.create(
            **dict(values),
            previous_head_hash=None if previous is None else previous.content_hash,
            parts=(() if previous is None else previous.parts) + (() if part is None else (part,)),
            part=part,
            ipc_hash=ipc_hash,
        )
        self._write_local_qa(
            self._local_qa_path("heads", head.content_hash, "json"), _local_qa_json(head)
        )
        old = self._read_local_qa_marker()
        if (
            old is not None
            and self._read_local_qa_head(old.current_head_hash).through > head.through
        ):
            # A historical request can publish its exact immutable head, but
            # cannot replace the latest current/rollback retention roots.
            return head
        marker = LocalQAOutcomePreparationMarker.create(
            current_head_hash=head.content_hash,
            previous_head_hash=None if old is None else old.current_head_hash,
        )
        self._write_local_qa(self._local_qa_marker_path(), _local_qa_json(marker), replace=True)
        return head

    def _uri(self, category: str, value: str) -> str:
        return f"{self._PREFIX}{category}/{value}"

    @staticmethod
    def name(category: str, value: str) -> str:
        """The name of a category's document under the store."""
        return f"{category}/{blake3_filename(value)}.json"

    def _parquet_path(self, split: str, value: str) -> Path:
        return (
            self.root
            / split.casefold().replace("_", "-")
            / "chunks"
            / f"{blake3_filename(value)}.parquet"
        )

    def publish_json(
        self, *, category: str, payload: Mapping[str, object], identity_field: str
    ) -> ArtifactDescriptor:
        value = str(payload[identity_field])
        content = canonical_json(payload, ensure_ascii=False).encode("utf-8")
        name, field = self.name(category, value), ABOUT.get(category)
        about = None if field is None else payload.get(field)
        existing = self.files.read(name)
        if existing is None:
            told = None if about is None else str(about)
            metadata_hash = self.files.write_sealed(name, content, about=told)
        elif existing != content:
            raise ValueError("causal execution identity was reused with different bytes")
        else:
            metadata_hash = blake3_digest(content)
        return ArtifactDescriptor(
            kind=f"causal-execution-{category}",
            content_hash=value,
            metadata_hash=metadata_hash,
            uri=self._uri(category, value),
        )

    def load_json(self, *, category: str, uri: str) -> dict[str, object]:
        prefix = f"{self._PREFIX}{category}/"
        if not uri.startswith(prefix):
            raise ValueError("causal execution URI is invalid")
        value = uri[len(prefix) :]
        name = self.name(category, value)
        content = self.files.read(name)
        if content is None:
            raise FileNotFoundError(f"causal execution document is missing: {name}")
        payload = json.loads(content.decode("utf-8"))
        if not isinstance(payload, dict):
            raise ValueError("causal execution JSON is invalid")
        return payload

    def publish_chunk(self, *, split: str, table: pa.Table) -> CausalExecutionOutcomeChunk:
        ordered = table.sort_by([("formation_session", "ascending"), ("listing_id", "ascending")])
        content_hash = chunk_identity(ordered)
        history.write_execution_outcome(content_hash, ordered)
        metadata = {
            "alphalattice.snapshot_kind": "CausalExecutionOutcomeChunk",
            "alphalattice.chunk_hash": content_hash,
            "alphalattice.split": split,
        }
        metadata_hash = canonical_hash(metadata)
        dates = ordered.column("formation_session")
        first, last = dates[0].as_py(), dates[-1].as_py()
        return CausalExecutionOutcomeChunk(
            split=split,
            year=first.year,
            row_count=ordered.num_rows,
            first_formation_session=first,
            last_formation_session=last,
            content_hash=content_hash,
            metadata_hash=metadata_hash,
            uri=self._uri(f"{split.casefold().replace('_', '-')}/chunks", content_hash),
        )

    def read_legacy_chunk(
        self, chunk: CausalExecutionOutcomeChunk, *, count_error: str = _CHUNK_ROW_COUNT_INVALID
    ) -> pa.Table:
        """Prove the legacy file's row identities and extent before either reader admits it."""
        path = self._parquet_path(chunk.split, chunk.content_hash)
        table = history.read_legacy_execution_outcome(path, chunk.content_hash)
        if table is None:
            raise ValueError("causal execution chunk readback is invalid")
        table = (
            table.cast(_schema())
            .combine_chunks()
            .sort_by([("formation_session", "ascending"), ("listing_id", "ascending")])
        )
        if table.num_rows != chunk.row_count:
            raise ValueError(count_error)
        sessions = table["formation_session"]
        if (
            sessions[0].as_py() != chunk.first_formation_session
            or sessions[-1].as_py() != chunk.last_formation_session
            or not _chunk_payload_matches(table, chunk.content_hash)
        ):
            raise ValueError("causal execution chunk readback is invalid")
        return table

    def read_chunk(
        self, chunk: CausalExecutionOutcomeChunk, *, columns: list[str] | None = None
    ) -> pa.Table:
        """Read a catalog chunk, or verify a legacy body before it can be admitted."""

        table = history.execution_outcome_rows(
            chunk.content_hash, lambda: self.read_legacy_chunk(chunk), columns
        )
        self._check_row_count(chunk, table.num_rows)
        schema = _schema() if columns is None else pa.schema([_schema().field(c) for c in columns])
        return table.cast(schema)

    def verify_chunk_extent(self, chunk: CausalExecutionOutcomeChunk) -> str:
        """Admit the sealed chunk's catalog coverage without ordering or reading its values."""
        artifact: str
        artifact, count = history.execution_outcome_extent(chunk.content_hash)
        self._check_row_count(chunk, count)
        return artifact

    @staticmethod
    def _check_row_count(chunk: CausalExecutionOutcomeChunk, count: int) -> None:
        if count != chunk.row_count:
            raise ValueError(_CHUNK_ROW_COUNT_INVALID)

    def documents[Document: BaseModel](
        self, category: str, model: type[Document], *, about: str | None = None
    ) -> tuple[Document, ...]:
        """Every published document of a category, by its identity, validated as it is read; or
        those `about` one thing alone, by the field that says it (`ABOUT`). None is normal: a
        snapshot published before the method seam has no seal, and keeps none."""
        files = self.files
        names = files.names(category) if about is None else files.about(category, about)
        found = [
            model.model_validate_json(content)
            for name in names
            if name.endswith(".json") and (content := files.read(f"{category}/{name}")) is not None
        ]
        return tuple(
            one for one in found if about is None or getattr(one, str(ABOUT[category])) == about
        )


def local_qa_preparation_retention_inventory(
    artifact_root: Path, *, referenced_heads: tuple[str, ...] = ()
) -> LocalQAOutcomePreparationRetentionInventory:
    """Inventory only QA preparation bytes, protecting current, previous and explicit heads.

    Args:
        artifact_root: The workspace's existing artifacts root.
        referenced_heads: Exact head hashes protected by external pins or recovery roots.

    Returns:
        Sealed physical file commitments for the existing retention owner to admit.

    Raises:
        ValueError: A root reference or one of its committed physical artifacts is invalid.
    """
    store = _ExecutionOutcomeArtifactStore(artifact_root)
    marker = store._read_local_qa_marker()
    explicit = tuple(sorted(set(referenced_heads)))
    for value in explicit:
        store._require_local_qa_hash(value)
    roots = set(explicit)
    protected: dict[Path, str] = {}
    if marker is not None:
        protected[store._local_qa_marker_path()] = tagged_blake3(
            integrity_blake3(_local_qa_json(marker))
        )
        roots.add(marker.current_head_hash)
        if marker.previous_head_hash is not None:
            roots.add(marker.previous_head_hash)
    for root in sorted(roots):
        head = store._read_local_qa_head(root)
        protected[store._local_qa_path("heads", head.content_hash, "json")] = tagged_blake3(
            integrity_blake3(_local_qa_json(head))
        )
        for part in head.parts:
            protected[store._local_qa_path("parts", part.file_hash, "parquet")] = part.file_hash
    scope = store.root / LOCAL_QA_PREPARATION_CATEGORY
    files = set(path for path in scope.rglob("*") if path.is_file()) if scope.exists() else set()
    if not set(protected) <= files:
        raise ValueError("causal_outcomes.qa_preparation_missing")
    rooted: list[LocalQAOutcomePreparationFile] = []
    candidates: list[LocalQAOutcomePreparationFile] = []
    for path in sorted(files):
        if not resolved_path(path).is_relative_to(resolved_path(scope)):
            raise ValueError("causal_outcomes.qa_preparation_reference_invalid")
        item = LocalQAOutcomePreparationFile(
            relative_path=path_spelling(path).relative_to(resolved_path(artifact_root)).as_posix(),
            byte_count=path.stat().st_size,
            file_hash=verified_file_digest(path),
        )
        if path in protected:
            if item.file_hash != protected[path]:
                raise ValueError("causal_outcomes.qa_preparation_part_invalid")
            rooted.append(item)
        else:
            candidates.append(item)
    return LocalQAOutcomePreparationRetentionInventory.create(
        current_head_hash=None if marker is None else marker.current_head_hash,
        previous_head_hash=None if marker is None else marker.previous_head_hash,
        referenced_heads=explicit,
        protected_files=tuple(rooted),
        candidate_files=tuple(candidates),
    )


__all__ = [
    "DEVELOPMENT_ONLY_MANIFEST_CATEGORY",
    "DEVELOPMENT_ONLY_MARKER_CATEGORY",
    "LOCAL_QA_PREPARATION_CATEGORY",
    "METHOD_BINDING_CATEGORY",
    "METHOD_SEAL_MARKER_CATEGORY",
    "_ExecutionOutcomeArtifactStore",
    "local_qa_preparation_retention_inventory",
]
