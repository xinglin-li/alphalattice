"""Bounded construction and readback of causal tradability surfaces."""

from __future__ import annotations

import json
import math
import os
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import Path
from typing import Literal, cast

import numpy as np
import pyarrow as pa
from numpy.typing import NDArray
from pyarrow import compute as pc

from alphalattice.capabilities.data.enums import ExecutionSessionStatus
from alphalattice.capabilities.domain_contracts.arrow_identity import (
    canonical_row_hashes,
    utf8_value_hashes,
)
from alphalattice.capabilities.domain_contracts.persistence import replace_with_retry
from alphalattice.capabilities.domain_contracts.spans import span, spanned
from alphalattice.control.observation_runtime.telemetry.progress import WorkProgressUpdate
from alphalattice.control.workspace_runtime.artifacts import (
    ArtifactDescriptor,
    artifact_metadata_hash,
)
from alphalattice.foundation.causal_outcomes.execution.compile import (
    ExecutionOpenColumns,
    execution_session_status,
    execution_session_statuses,
)
from alphalattice.foundation.causal_outcomes.execution.contracts import CapturedMarketBar
from alphalattice.foundation.data_layer import history
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
from alphalattice.kernel.identity import (
    blake3_filename,
    canonical_hash,
    canonical_json,
    identity_blake3,
    integrity_blake3,
    is_blake3,
    tagged_blake3,
)

from .contracts import (
    DecisionTradabilityReason,
    DecisionTradabilityStatus,
    ExecutionObservationMethod,
    HistoricalDecisionTradabilitySurface,
    HistoricalExecutionAvailabilitySurface,
    HistoricalTradabilityBundle,
    TradabilitySurfaceChunk,
    seal_tradability_contract,
    tradability_chunk_identity,
)

type TradabilityMatrices = tuple[NDArray[np.bool_], NDArray[np.bool_], NDArray[np.float64]]

_ELIGIBLE_EXECUTION = (
    ExecutionSessionStatus.ASSUMED_ELIGIBLE_FROM_DAILY_BAR.value,
    ExecutionSessionStatus.VERIFIED_ELIGIBLE.value,
)

_PREFIX = "playpen://data-operations/tradability/"
_DECISION_SCHEMA_ID = "decision-tradability-snapshot"
_EXECUTION_SCHEMA_ID = "execution-availability-observation"
_KINDS = {"DECISION": "tradability_decision", "EXECUTION": "tradability_execution"}
_RUN_ROWS = 65_536  # a build admits its chunks in runs this long: one commit, bounded memory
"""Each surface kind's chunks, as the catalog keeps them."""


_ADV20_SESSIONS = 20


def _decision_schema() -> pa.Schema:
    return pa.schema(
        [
            pa.field("formation_session", pa.date32(), nullable=False),
            pa.field("intended_execution_session", pa.date32(), nullable=False),
            pa.field("listing_id", pa.string(), nullable=False),
            pa.field("decision_status", pa.string(), nullable=False),
            pa.field("reason_code", pa.string(), nullable=False),
            pa.field("causal_adv20", pa.float64(), nullable=True),
            pa.field("observed_through", pa.date32(), nullable=False),
            pa.field("source_row_hash", pa.string(), nullable=False),
            pa.field("row_hash", pa.string(), nullable=False),
        ]
    )


def _execution_schema() -> pa.Schema:
    return pa.schema(
        [
            pa.field("formation_session", pa.date32(), nullable=False),
            pa.field("intended_execution_session", pa.date32(), nullable=False),
            pa.field("listing_id", pa.string(), nullable=False),
            pa.field("execution_status", pa.string(), nullable=False),
            pa.field("observation_method", pa.string(), nullable=False),
            pa.field("observed_through", pa.date32(), nullable=False),
            pa.field("source_row_hash", pa.string(), nullable=False),
            pa.field("row_hash", pa.string(), nullable=False),
        ]
    )


def ordered_tradability_rows(
    table: pa.Table,
    *,
    sessions: tuple[date, ...],
    listings: tuple[str, ...],
    kind: str,
) -> pa.Table:
    """Validate and order the full rectangular slice an input names."""
    ordered = table.combine_chunks().sort_by(
        [("formation_session", "ascending"), ("listing_id", "ascending")]
    )
    # The exact rectangular axis, compared column against column: every row
    # at its position carries the session and listing that position names.
    expected_sessions = pa.array(
        np.repeat(np.asarray(sessions, dtype="datetime64[D]"), len(listings)), pa.date32()
    )
    expected_listings = pa.array(np.tile(np.asarray(listings, dtype=object), len(sessions)))
    if (
        ordered.num_rows != len(expected_sessions)
        or not pc.all(pc.equal(ordered["formation_session"], expected_sessions)).as_py()
        or not pc.all(pc.equal(ordered["listing_id"], expected_listings)).as_py()
    ):
        raise ValueError(f"data_tradability.{kind}_readback_axis_invalid")
    return ordered


def tradability_matrix_values(
    decision_table: pa.Table, execution_table: pa.Table, shape: tuple[int, int]
) -> TradabilityMatrices:
    """Project formation-major rows on already aligned decision and execution axes."""
    decision_values: NDArray[np.bool_] = np.asarray(
        pc.equal(
            decision_table["decision_status"],
            DecisionTradabilityStatus.PLANNED_ORDER_ELIGIBLE.value,
        ).to_numpy(zero_copy_only=False),
        dtype=np.bool_,
    ).reshape(shape)
    execution_values: NDArray[np.bool_] = np.asarray(
        pc.is_in(
            execution_table["execution_status"],
            value_set=pa.array(_ELIGIBLE_EXECUTION, pa.string()),
        ).to_numpy(zero_copy_only=False),
        dtype=np.bool_,
    ).reshape(shape)
    adv20: NDArray[np.float64] = np.asarray(
        decision_table["causal_adv20"].to_numpy(zero_copy_only=False),
        dtype=np.float64,
    ).reshape(shape)
    decision_values.setflags(write=False)
    execution_values.setflags(write=False)
    adv20.setflags(write=False)
    return decision_values, execution_values, adv20


class TradabilitySurfaceError(ValueError):
    """Stable Data-owned failure at the tradability authority boundary."""


class TradabilityBuildCancelled(RuntimeError):
    """Raised only between immutable chunk publications."""


@dataclass(frozen=True, slots=True)
class PublishedTradabilitySurfaces:
    """Carry built decision/execution authorities and their published artifact descriptors.

    Attributes:
        decision: Sealed planned-order eligibility manifest.
        decision_artifact: Published decision manifest descriptor.
        execution: Sealed observed execution-availability manifest.
        execution_artifact: Published execution manifest descriptor.
        bundle: Sealed linkage of the two manifests.
        bundle_artifact: Published bundle descriptor.
        matrices: Optional in-memory numerical values on the two published axes.
    """

    decision: HistoricalDecisionTradabilitySurface
    decision_artifact: ArtifactDescriptor
    execution: HistoricalExecutionAvailabilitySurface
    execution_artifact: ArtifactDescriptor
    bundle: HistoricalTradabilityBundle
    bundle_artifact: ArtifactDescriptor
    matrices: TradabilityMatrices | None = field(default=None, compare=False, repr=False)


@dataclass(frozen=True, slots=True)
class PortfolioTradabilityRiskInputs:
    """Narrow Risk evidence projected for Portfolio input construction."""

    return_surface_hash: str
    covariance_surface_hash: str
    epoch_hash: str
    market_profile_id: str
    ordered_listing_ids: tuple[str, ...]
    universe_manifest_revision: str
    formation_sessions: tuple[date, ...]
    formation_count: int
    asset_count: int
    available_return_sessions: tuple[date, ...]


@dataclass(frozen=True, slots=True)
class PortfolioTradabilityMarketInputs:
    """Market-only projection for a policy that consumes no covariance."""

    source_identity_hash: str
    epoch_hash: str
    market_profile_id: str
    ordered_listing_ids: tuple[str, ...]
    universe_manifest_revision: str
    formation_sessions: tuple[date, ...]
    available_return_sessions: tuple[date, ...]

    @property
    def asset_count(self) -> int:
        """Count the declared market-only listing axis.

        Returns:
            The number of ordered listing identities.
        """
        return len(self.ordered_listing_ids)

    @property
    def formation_count(self) -> int:
        """Count the declared market-only formation axis.

        Returns:
            The number of formation session labels.
        """
        return len(self.formation_sessions)


@dataclass(frozen=True, slots=True)
class _TradabilityBuildInputs:
    authority_hash: str
    epoch_hash: str
    formations: tuple[date, ...]
    available_sessions: tuple[date, ...]
    session_positions: Mapping[date, int]
    intended_execution_sessions: tuple[date, ...]
    schedule_hash: str
    ordered_listing_ids: tuple[str, ...]
    source_watermark_hash: str


def _chunk_identity(
    surface_kind: Literal["DECISION", "EXECUTION"], ordered: pa.Table
) -> tuple[tuple[date, ...], str, str, str]:
    """A chunk's sessions, payload digest, metadata hash and content hash: the digest of the
    Zstandard Parquet its ordered rows encode to with the owner's schema metadata."""
    formations = pc.unique(ordered.column("formation_session"))
    sessions = tuple(sorted(formations.to_numpy(zero_copy_only=False).astype(object)))
    if not sessions or len(sessions) > 21:
        raise TradabilitySurfaceError("data_tradability.chunk_session_axis_invalid")
    metadata = {
        b"alphalattice.snapshot_kind": (
            _DECISION_SCHEMA_ID if surface_kind == "DECISION" else _EXECUTION_SCHEMA_ID
        ).encode(),
        b"alphalattice.surface_kind": surface_kind.encode(),
    }
    payload_digest = history.legacy_surface_payload_digest(ordered, metadata)
    metadata_hash = artifact_metadata_hash(metadata)
    content_hash = canonical_hash(
        tradability_chunk_identity(
            surface_kind=surface_kind,
            formation_sessions=sessions,
            row_count=ordered.num_rows,
            payload_digest=payload_digest,
            metadata_hash=metadata_hash,
        )
    )
    return sessions, payload_digest, metadata_hash, content_hash


def carried_chunk_check(_workspace: Path, digest: str, profile: object, table: pa.Table) -> None:
    """Refuse a carried tradability chunk that carries a profile, as none is written for one, or
    whose rows do not encode to the identity `digest` names."""
    kind: Literal["DECISION", "EXECUTION"] = (
        "DECISION" if "decision_status" in table.column_names else "EXECUTION"
    )
    schema = _decision_schema() if kind == "DECISION" else _execution_schema()
    if profile is not None or table.schema.names != schema.names:
        raise TradabilitySurfaceError("data_tradability.chunk_tampered")
    ordered = table.cast(schema).combine_chunks()
    if _chunk_identity(kind, ordered)[3] != digest:
        raise TradabilitySurfaceError("data_tradability.chunk_tampered")


class TradabilityArtifactStore:
    """Own tradability chunks, admitted to the catalog, and compact JSON authorities."""

    def __init__(
        self, artifact_root: Path, *, capacity: Callable[[int], None] = lambda _bytes: None
    ) -> None:
        """Choose immutable tradability storage and its new-chunk capacity callback.

        Args:
            artifact_root: Workspace artifact root containing the Data operations subtree.
            capacity: Callback admitting the byte count before new chunk rows are committed.
        """
        self.root = artifact_root.resolve() / "data-operations" / "tradability"
        self._capacity = capacity

    @staticmethod
    def uri(category: str, content_hash: str) -> str:
        """Construct a content-addressed handle in the tradability owner namespace.

        Args:
            category: Owner artifact category, such as decision/chunks or current/markers.
            content_hash: Artifact identity appended to the category.

        Returns:
            The playpen URI; read/publish boundaries validate identities separately.
        """
        return f"{_PREFIX}{category}/{content_hash}"

    @staticmethod
    def _require_hash(value: str) -> None:
        if not is_blake3(value):
            raise TradabilitySurfaceError("data_tradability.artifact_identity_invalid")

    @staticmethod
    def _atomic_write(target: Path, content: bytes) -> None:
        target.parent.mkdir(parents=True, exist_ok=True)
        staged = target.with_name(f".{target.name}.{os.getpid()}.tmp")
        staged.write_bytes(content)
        replace_with_retry(staged, target)
        staged.unlink(missing_ok=True)

    def _path(self, category: str, content_hash: str, suffix: str) -> Path:
        self._require_hash(content_hash)
        return self.root / category / f"{blake3_filename(content_hash)}.{suffix}"

    def publish_chunk(
        self, *, surface_kind: Literal["DECISION", "EXECUTION"], table: pa.Table
    ) -> TradabilitySurfaceChunk:
        """Publish one canonical ordered chunk of at most 21 formation sessions.

        Rows are sorted by formation and listing, and identity binds the Zstandard-compressed
        Parquet payload those rows encode to with the owner's schema metadata, canonical
        metadata, session labels and row count. The rows go into the catalog under that
        identity; a chunk already admitted, by this store or another, is held and not written
        again.

        Args:
            surface_kind: DECISION or EXECUTION schema family.
            table: Nonempty Arrow table with the owner's declared column names.

        Returns:
            The validated content-addressed chunk reference.

        Raises:
            TradabilitySurfaceError: Column names or row/session count are invalid.
        """
        return self.publish_chunks(surface_kind=surface_kind, tables=(table,))[0]

    def publish_chunks(
        self,
        *,
        surface_kind: Literal["DECISION", "EXECUTION"],
        tables: Sequence[pa.Table],
        held_hashes: set[str] | None = None,
    ) -> tuple[TradabilitySurfaceChunk, ...]:
        """Seal each table as `publish_chunk` does and admit the run in one catalog commit."""
        schema = _decision_schema() if surface_kind == "DECISION" else _execution_schema()
        sealed = []
        for table in tables:
            if table.schema.names != schema.names or table.num_rows == 0:
                raise TradabilitySurfaceError("data_tradability.chunk_schema_invalid")
            ordered = table.combine_chunks().sort_by(
                [("formation_session", "ascending"), ("listing_id", "ascending")]
            )
            sealed.append((ordered.cast(schema), *_chunk_identity(surface_kind, ordered)))
        history.write_surface_chunks(
            _KINDS[surface_kind],
            [(content_hash, ordered) for ordered, *_, content_hash in sealed],
            capacity=self._capacity,
            held_hashes=held_hashes,
        )
        return tuple(
            TradabilitySurfaceChunk(
                surface_kind=surface_kind,
                formation_sessions=sessions,
                row_count=ordered.num_rows,
                payload_digest=payload_digest,
                metadata_hash=metadata_hash,
                content_hash=content_hash,
                uri=self.uri(f"{surface_kind.lower()}/chunks", content_hash),
            )
            for ordered, sessions, payload_digest, metadata_hash, content_hash in sealed
        )

    def _category(self, chunk: TradabilitySurfaceChunk) -> str:
        category = f"{chunk.surface_kind.lower()}/chunks"
        if chunk.uri != self.uri(category, chunk.content_hash):
            raise TradabilitySurfaceError("data_tradability.chunk_uri_invalid")
        return category

    def admit(self, chunk: TradabilitySurfaceChunk) -> None:
        """Hold the chunk for the Host's workspace, admitting it first when a 0.2.10 workspace
        keeps it as Parquet (`read_chunk`)."""
        self._category(chunk)
        if not history.hold_surface_chunk(_KINDS[chunk.surface_kind], chunk.content_hash):
            self.read_chunk(chunk)

    def read_chunk(self, chunk: TradabilitySurfaceChunk) -> pa.Table:
        """The chunk's rows from the catalog, in formation and listing order.

        A chunk no artifact names is one a 0.2.10 workspace keeps as Parquet under this store:
        its payload is proved once by the digest recorded at its write (hashed again only after
        a change, or in full proof), with its metadata and row count, and in a Host admitted
        under the same identity, so every later read, under any name, takes the catalog's rows.

        Raises:
            TradabilitySurfaceError: URI, payload digest, Arrow metadata or row count differs from
                the reference.
        """
        self._category(chunk)
        schema = _decision_schema() if chunk.surface_kind == "DECISION" else _execution_schema()
        table = history.surface_rows(
            _KINDS[chunk.surface_kind],
            chunk.content_hash,
            chunk.row_count,
            lambda: self._stored(chunk, schema),
        )
        if table.num_rows != chunk.row_count:
            raise TradabilitySurfaceError("data_tradability.chunk_row_count_invalid")
        return table.cast(schema)

    def _stored(self, chunk: TradabilitySurfaceChunk, schema: pa.Schema) -> pa.Table:
        """Prove a chunk a 0.2.10 workspace keeps as Parquet by the payload digest recorded at
        its write and its metadata hash, and return its rows."""
        path = self._path(self._category(chunk), chunk.content_hash, "parquet")

        def validate_metadata(metadata: dict[bytes, bytes]) -> None:
            if artifact_metadata_hash(metadata) != chunk.metadata_hash:
                raise TradabilitySurfaceError("data_tradability.chunk_metadata_tampered")

        table = history.read_legacy_tradability_chunk(path, chunk.payload_digest, validate_metadata)
        if table is None:
            raise TradabilitySurfaceError("data_tradability.chunk_tampered")
        return table.cast(schema)

    def publish_json(
        self,
        *,
        category: str,
        payload: Mapping[str, object],
        identity_field: str,
    ) -> ArtifactDescriptor:
        """Publish canonical JSON with a validated named identity field.

        Args:
            category: Owner artifact category used for storage and URI derivation.
            payload: JSON-compatible contract payload including its identity field.
            identity_field: Canonical content hash field excluded from its own preimage.

        Returns:
            The content/metadata/URI artifact descriptor, reusing existing identical bytes.

        Raises:
            TradabilitySurfaceError: The identity is malformed, its preimage differs or stored bytes
                reuse it inconsistently.
        """
        content_hash = str(payload[identity_field])
        self._require_hash(content_hash)
        identity = dict(payload)
        identity.pop(identity_field)
        if canonical_hash(identity) != content_hash:
            raise TradabilitySurfaceError("data_tradability.json_identity_invalid")
        content = canonical_json(payload).encode("utf-8")
        target = self._path(category, content_hash, "json")
        if target.exists() and target.read_bytes() != content:
            raise TradabilitySurfaceError("data_tradability.json_identity_reused")
        if not target.exists():
            self._atomic_write(target, content)
        return ArtifactDescriptor(
            kind=f"data-tradability-{category.replace('/', '-')}",
            content_hash=content_hash,
            metadata_hash=tagged_blake3(integrity_blake3(content)),
            uri=self.uri(category, content_hash),
        )

    def load_json(self, *, category: str, uri: str, identity_field: str) -> dict[str, object]:
        """Reopen a category-scoped JSON artifact and verify its requested identity.

        Args:
            category: Expected owner artifact category.
            uri: Content-addressed handle in that category.
            identity_field: Payload field expected to equal the handle's identity.

        Returns:
            The verified JSON object.

        Raises:
            TradabilitySurfaceError: URI scope, requested identity or canonical payload commitment
                differs.
            FileNotFoundError: The content-addressed artifact does not exist.
        """
        prefix = self.uri(category, "")
        if not uri.startswith(prefix):
            raise TradabilitySurfaceError("data_tradability.artifact_uri_invalid")
        content_hash = uri[len(prefix) :]
        payload = json.loads(self._path(category, content_hash, "json").read_text(encoding="utf-8"))
        if not isinstance(payload, dict) or payload.get(identity_field) != content_hash:
            raise TradabilitySurfaceError("data_tradability.json_requested_identity_invalid")
        identity = dict(payload)
        identity.pop(identity_field)
        if canonical_hash(identity) != content_hash:
            raise TradabilitySurfaceError("data_tradability.json_tampered")
        return cast(dict[str, object], payload)


class HistoricalTradabilityBuilder:
    """Build both surfaces from one bounded source read, published per 21-formation chunk."""

    def __init__(
        self,
        *,
        market_store: MarketDataRepository,
        artifact_root: Path,
        progress_sink: Callable[[WorkProgressUpdate], object] | None = None,
        capacity: Callable[[int], None] = lambda _bytes: None,
    ) -> None:
        """Bind the local Market source and bounded tradability artifact publication owner.

        Args:
            market_store: Local Market repository supplying source bars and session coverage.
            artifact_root: Workspace artifact root for immutable output surfaces.
            progress_sink: Optional safe progress-observation callback.
            capacity: Capacity admission callback before new chunk rows are committed.
        """
        self.market_store = market_store
        self.artifacts = TradabilityArtifactStore(artifact_root, capacity=capacity)
        self.progress_sink = progress_sink
        self._inputs: _TradabilityBuildInputs | None = None

    def current_surfaces_match(
        self,
        *,
        risk_inputs: PortfolioTradabilityRiskInputs,
        decision: HistoricalDecisionTradabilitySurface,
        execution: HistoricalExecutionAvailabilitySurface,
        bundle: HistoricalTradabilityBundle,
    ) -> bool:
        """Compare current surfaces with every source-derived build identity."""
        inputs = self._prepare_inputs(risk_inputs)
        return (
            bundle.universe_epoch_hash == inputs.epoch_hash
            and bundle.schedule_hash == inputs.schedule_hash
            and decision.universe_epoch_hash == inputs.epoch_hash
            and execution.universe_epoch_hash == inputs.epoch_hash
            and decision.ordered_listing_ids == inputs.ordered_listing_ids
            and execution.ordered_listing_ids == inputs.ordered_listing_ids
            and decision.source_watermark_hash == inputs.source_watermark_hash
            and execution.source_watermark_hash == inputs.source_watermark_hash
            and decision.schedule_hash == inputs.schedule_hash
            and execution.schedule_hash == inputs.schedule_hash
            and decision.formation_sessions == inputs.formations
            and execution.formation_sessions == inputs.formations
            and decision.intended_execution_sessions == inputs.intended_execution_sessions
            and execution.intended_execution_sessions == inputs.intended_execution_sessions
        )

    @spanned("materialize", "tradability")
    def build(
        self,
        *,
        risk_inputs: PortfolioTradabilityRiskInputs | None = None,
        market_inputs: PortfolioTradabilityMarketInputs | None = None,
        should_cancel: Callable[[], bool] | None = None,
        carry_matrices: bool = False,
    ) -> PublishedTradabilitySurfaces:
        """Build planned eligibility and observed execution availability from one authority.

        Exactly one Risk or market-only input authority is required. One bounded local
        source read covers the first formation's ADV20 history through the final intended
        execution session. Publication is chunked in at most 21 formations, with optional
        cancellation between immutable chunk publications. Current-universe scope and
        daily-bar execution limitations remain explicit in both resulting manifests.

        Args:
            risk_inputs: Optional resolved Risk return/covariance input authority.
            market_inputs: Optional market-only authority for a policy consuming no covariance.
            should_cancel: Optional cancellation predicate checked between chunk publications.
            carry_matrices: Include the numerical values for this build's exact axes.

        Returns:
            Published decision/execution manifests, their bundle and artifact descriptors.

        Raises:
            TradabilitySurfaceError: Authority choice, source coverage or output contract evidence
                is invalid.
            TradabilityBuildCancelled: The cancellation predicate requests a stop between chunks.
        """
        if (risk_inputs is None) == (market_inputs is None):
            raise TradabilitySurfaceError("data_tradability.one_authority_required")
        inputs = self._prepare_inputs(risk_inputs if risk_inputs is not None else market_inputs)
        formations = inputs.formations
        available = inputs.available_sessions
        positions = inputs.session_positions
        intended = inputs.intended_execution_sessions
        schedule_hash = inputs.schedule_hash
        listing_ids = inputs.ordered_listing_ids
        watermark_hash = inputs.source_watermark_hash
        decision_chunks: list[TradabilitySurfaceChunk] = []
        execution_chunks: list[TradabilitySurfaceChunk] = []
        decisions: list[pa.Table] = []
        executions: list[pa.Table] = []

        decision_counts: Counter[str] = Counter()
        execution_counts: Counter[str] = Counter()
        chunks = tuple(formations[index : index + 21] for index in range(0, len(formations), 21))
        if not listing_ids:
            raise TradabilitySurfaceError("data_tradability.listing_axis_invalid")
        first = positions[formations[0]] + 1 - _ADV20_SESSIONS
        last_execution = positions[formations[-1]] + 1
        axis = available[first : last_execution + 1]
        dates = pa.array(axis, type=pa.date32())
        bars = {
            listing: _TradabilityColumns(table, dates)
            for listing, table in self.market_store.raw_bar_tables(
                dict.fromkeys(listing_ids, axis[0]), through=axis[-1]
            ).items()
        }
        matrices: TradabilityMatrices | None = None
        if carry_matrices:
            shape = (len(formations), len(listing_ids))
            matrices = (
                np.empty(shape, dtype=np.bool_),
                np.empty(shape, dtype=np.bool_),
                np.empty(shape, dtype=np.float64),
            )
        matrix_rows = 0

        def rows_for(
            chunk: TradabilitySurfaceChunk, table: pa.Table, held_hashes: set[str]
        ) -> pa.Table:
            if chunk.content_hash not in held_hashes:
                return table
            with span("read", "tradability"):
                return ordered_tradability_rows(
                    self.artifacts.read_chunk(chunk),
                    sessions=chunk.formation_sessions,
                    listings=listing_ids,
                    kind=chunk.surface_kind.lower(),
                )

        def publish() -> None:
            nonlocal matrix_rows
            held_decisions: set[str] = set()
            held_executions: set[str] = set()
            decision_run = self.artifacts.publish_chunks(
                surface_kind="DECISION",
                tables=decisions,
                held_hashes=held_decisions if matrices is not None else None,
            )
            execution_run = self.artifacts.publish_chunks(
                surface_kind="EXECUTION",
                tables=executions,
                held_hashes=held_executions if matrices is not None else None,
            )
            if matrices is not None:
                for decision_chunk, execution_chunk, decision_rows, execution_rows in zip(
                    decision_run, execution_run, decisions, executions, strict=True
                ):
                    height = len(decision_chunk.formation_sessions)
                    values = tradability_matrix_values(
                        rows_for(decision_chunk, decision_rows, held_decisions),
                        rows_for(execution_chunk, execution_rows, held_executions),
                        (height, len(listing_ids)),
                    )
                    end = matrix_rows + height
                    for destination, value in zip(matrices, values, strict=True):
                        destination[matrix_rows:end] = value
                    matrix_rows = end
            decision_chunks.extend(decision_run)
            execution_chunks.extend(execution_run)
            decisions.clear()
            executions.clear()

        for chunk_index, chunk_formations in enumerate(chunks, start=1):
            if should_cancel is not None and should_cancel():
                raise TradabilityBuildCancelled
            indices: NDArray[np.intp] = np.asarray(
                [positions[formation] - first for formation in chunk_formations],
                dtype=np.intp,
            )
            width, height = len(listing_ids), len(chunk_formations)
            order = pa.array(
                np.arange(width * height, dtype=np.int32).reshape(width, height).T.ravel()
            )
            fields = {
                "formation_session": dates.take(pa.array(np.repeat(indices, width))),
                "intended_execution_session": dates.take(pa.array(np.repeat(indices + 1, width))),
                "listing_id": pa.array(listing_ids, pa.string()).take(
                    pa.array(np.tile(np.arange(width, dtype=np.int32), height))
                ),
            }
            decision = _decision_table(
                {
                    **fields,
                    **_formation_order(
                        [bars[listing].decision_columns(axis, indices) for listing in listing_ids],
                        order,
                    ),
                    "observed_through": fields["formation_session"],
                }
            )
            execution = _execution_table(
                {
                    **fields,
                    **_formation_order(
                        [bars[listing].execution_columns(indices + 1) for listing in listing_ids],
                        order,
                    ),
                    "observed_through": fields["intended_execution_session"],
                }
            )
            decision_counts.update(_status_counts(decision["decision_status"]))
            execution_counts.update(_status_counts(execution["execution_status"]))
            decisions.append(decision)
            executions.append(execution)
            if sum(table.num_rows for table in decisions) >= _RUN_ROWS:
                publish()
            self._progress(
                operation_id=schedule_hash,
                completed=chunk_index,
                total=len(chunks),
                current_item=chunk_formations[-1].isoformat(),
            )
        if decisions:
            publish()
        limitations = (
            "Current-universe research only; historical membership is not point-in-time.",
            "Daily-bar execution eligibility is assumed unless venue evidence is available.",
            "ADV20 is a capacity descriptor; Portfolio owns liquidity policy.",
        )
        common = {
            "universe_epoch_hash": inputs.epoch_hash,
            "ordered_listing_ids": listing_ids,
            "source_watermark_hash": watermark_hash,
            "schedule_hash": schedule_hash,
            "formation_sessions": formations,
            "intended_execution_sessions": intended,
            "data_validity_class": "CURRENT_UNIVERSE_RESEARCH_ONLY",
            "limitations": limitations,
        }
        decision = seal_tradability_contract(
            HistoricalDecisionTradabilitySurface,
            "surface_hash",
            **common,
            chunks=tuple(decision_chunks),
            eligible_row_count=decision_counts[DecisionTradabilityStatus.PLANNED_ORDER_ELIGIBLE],
            unavailable_row_count=decision_counts[
                DecisionTradabilityStatus.PLANNED_ORDER_UNAVAILABLE
            ],
        )
        execution = seal_tradability_contract(
            HistoricalExecutionAvailabilitySurface,
            "surface_hash",
            **common,
            chunks=tuple(execution_chunks),
            execution_status_counts=dict(sorted(execution_counts.items())),
        )
        decision_artifact = self.artifacts.publish_json(
            category="decision/manifests",
            payload=decision.model_dump(mode="json"),
            identity_field="surface_hash",
        )
        execution_artifact = self.artifacts.publish_json(
            category="execution/manifests",
            payload=execution.model_dump(mode="json"),
            identity_field="surface_hash",
        )
        bundle = seal_tradability_contract(
            HistoricalTradabilityBundle,
            "bundle_hash",
            universe_epoch_hash=inputs.epoch_hash,
            schedule_hash=schedule_hash,
            decision_surface_hash=decision.surface_hash,
            execution_surface_hash=execution.surface_hash,
            formation_count=len(formations),
            asset_count=len(listing_ids),
            coverage_start=formations[0],
            coverage_end=formations[-1],
        )
        bundle_artifact = self.artifacts.publish_json(
            category="bundles",
            payload=bundle.model_dump(mode="json"),
            identity_field="bundle_hash",
        )
        self._progress(
            operation_id=schedule_hash,
            completed=len(chunks),
            total=len(chunks),
            current_item=None,
            status="SUCCEEDED",
        )
        if matrices is not None:
            for values in matrices:
                values.setflags(write=False)
        return PublishedTradabilitySurfaces(
            decision=decision,
            decision_artifact=decision_artifact,
            execution=execution,
            execution_artifact=execution_artifact,
            bundle=bundle,
            bundle_artifact=bundle_artifact,
            matrices=matrices,
        )

    def _prepare_inputs(
        self,
        risk_inputs: PortfolioTradabilityRiskInputs | PortfolioTradabilityMarketInputs | None,
    ) -> _TradabilityBuildInputs:
        if risk_inputs is None:
            raise TradabilitySurfaceError("data_tradability.one_authority_required")
        authority_hash = canonical_hash(asdict(risk_inputs))
        cached = self._inputs
        if cached is not None:
            if cached.authority_hash != authority_hash:
                raise TradabilitySurfaceError("data_tradability.builder_authority_changed")
            return cached
        if (
            risk_inputs.asset_count != len(risk_inputs.ordered_listing_ids)
            or risk_inputs.formation_count != len(risk_inputs.formation_sessions)
            or not risk_inputs.formation_sessions
            or risk_inputs.formation_sessions != tuple(sorted(set(risk_inputs.formation_sessions)))
            or risk_inputs.available_return_sessions
            != tuple(sorted(set(risk_inputs.available_return_sessions)))
        ):
            raise TradabilitySurfaceError("data_tradability.risk_authority_mismatch")
        formations = risk_inputs.formation_sessions
        available = risk_inputs.available_return_sessions
        positions = {session: index for index, session in enumerate(available)}
        try:
            intended = tuple(available[positions[session] + 1] for session in formations)
        except (KeyError, IndexError) as error:
            raise TradabilitySurfaceError("data_tradability.next_session_unavailable") from error
        first_position = positions[formations[0]]
        if first_position < 19:
            raise TradabilitySurfaceError("data_tradability.adv20_warmup_unavailable")
        schedule_hash = canonical_hash(tuple(zip(formations, intended, strict=True)))
        try:
            manifest = self.market_store.load_universe_manifest_revision(
                risk_inputs.universe_manifest_revision
            )
            listing_ids = risk_inputs.ordered_listing_ids
            self.market_store.listing_scope(manifest, listing_ids=listing_ids)
        except (KeyError, ValueError) as error:
            raise TradabilitySurfaceError("data_tradability.universe_epoch_mismatch") from error
        if manifest.profile.market_profile_id != risk_inputs.market_profile_id or (
            listing_ids != tuple(sorted(set(listing_ids)))
        ):
            raise TradabilitySurfaceError("data_tradability.universe_epoch_mismatch")
        # Market usability also serves historical samples and held leavers. It
        # does not grant membership; the Portfolio consumer applies dated
        # membership before selecting positions from these covered observations.
        watermark = self.market_store.execution_source_watermark(
            manifest, through=intended[-1], listing_ids=listing_ids
        )
        watermark_hash = str(watermark["watermark_hash"])
        prepared = _TradabilityBuildInputs(
            authority_hash=authority_hash,
            epoch_hash=risk_inputs.epoch_hash,
            formations=formations,
            available_sessions=available,
            session_positions=positions,
            intended_execution_sessions=intended,
            schedule_hash=schedule_hash,
            ordered_listing_ids=listing_ids,
            source_watermark_hash=watermark_hash,
        )
        self._inputs = prepared
        return prepared

    def _progress(
        self,
        *,
        operation_id: str,
        completed: int,
        total: int,
        current_item: str | None,
        status: Literal["RUNNING", "SUCCEEDED"] = "RUNNING",
    ) -> None:
        if self.progress_sink is not None:
            self.progress_sink(
                WorkProgressUpdate(
                    operation_id=operation_id,
                    stage_id="build_historical_tradability",
                    status=status,
                    completed_units=completed,
                    total_units=total,
                    unit_name="chunks",
                    current_item=current_item,
                )
            )


class _TradabilityColumns:
    """One listing's market values aligned to the admitted calendar."""

    def __init__(self, table: pa.Table, dates: pa.Array) -> None:
        sessions = table.column("session_date")
        if pc.count_distinct(sessions).as_py() != len(sessions):
            raise TradabilitySurfaceError("data_tradability.source_duplicate")
        self.rows = pc.fill_null(pc.index_in(dates, value_set=sessions), -1).to_numpy()
        self.open = table.column("open").to_numpy()
        self.close = table.column("close").to_numpy()
        self.volume = table.column("volume").to_numpy()
        self.provider = table.column("provider").to_numpy()
        held = self.rows >= 0
        valid = (
            np.isfinite(self.open)
            & (self.open > 0)
            & np.isfinite(self.close)
            & (self.close > 0)
            & (self.volume > 0)
        )
        self.valid = held.copy()
        self.valid[held] = valid[self.rows[held]]
        self.invalid_prefix: NDArray[np.int64] = np.empty(len(dates) + 1, dtype=np.int64)
        self.invalid_prefix[0] = 0
        np.cumsum(~self.valid, dtype=np.int64, out=self.invalid_prefix[1:])
        self.turnover: NDArray[np.float64] = np.zeros(len(dates), dtype=np.float64)
        valid_rows = self.rows[self.valid]
        self.turnover[self.valid] = self.close[valid_rows] * self.volume[valid_rows]
        self.fragments = ["null"] * len(dates)
        self.encoded_through = 0

    def decision_columns(
        self, axis: tuple[date, ...], indices: NDArray[np.intp]
    ) -> dict[str, pa.Array]:
        """Project one listing's planned-order evidence without forming row objects."""
        stops = indices + 1
        starts = stops - _ADV20_SESSIONS
        valid = self.valid[indices]
        complete = valid & (self.invalid_prefix[starts] == self.invalid_prefix[stops])
        status = np.where(
            complete,
            DecisionTradabilityStatus.PLANNED_ORDER_ELIGIBLE.value,
            DecisionTradabilityStatus.PLANNED_ORDER_UNAVAILABLE.value,
        )
        reason = np.where(
            valid,
            np.where(
                complete,
                DecisionTradabilityReason.CAUSAL_MARKET_DATA_COMPLETE.value,
                DecisionTradabilityReason.ADV20_HISTORY_INCOMPLETE.value,
            ),
            DecisionTradabilityReason.FORMATION_MARKET_DATA_UNAVAILABLE.value,
        )
        adv = np.zeros(indices.shape, dtype=np.float64)
        for index in np.flatnonzero(complete):
            adv[index] = sum(self.turnover[starts[index] : stops[index]].tolist()) / _ADV20_SESSIONS
        return {
            "decision_status": pa.array(status, pa.string()),
            "reason_code": pa.array(reason, pa.string()),
            "causal_adv20": pa.array(adv, mask=~complete),
            "source_row_hash": self.history_identities(axis, starts, stops),
        }

    def execution_columns(self, indices: NDArray[np.intp]) -> dict[str, pa.Array]:
        """Gather the same observed opens, volume and admission statuses once."""
        bars = ExecutionOpenColumns.from_rows(self.open, self.volume, self.rows[indices])
        methods = np.where(
            bars.present,
            ExecutionObservationMethod.POST_SESSION_DAILY_BAR.value,
            ExecutionObservationMethod.POST_SESSION_DAILY_BAR_ABSENCE.value,
        )
        return {
            "execution_status": pa.array(execution_session_statuses(bars), pa.string()),
            "observation_method": pa.array(methods, pa.string()),
            "open_split_adjusted": pa.array(bars.open, mask=~bars.present),
            "volume_raw": pa.array(bars.volume, type=pa.int64(), mask=~bars.present),
        }

    def history_identities(
        self, axis: tuple[date, ...], starts: NDArray[np.intp], stops: NDArray[np.intp]
    ) -> pa.Array:
        """Seal the exact windows in a listing batch, encoding each reached bar once."""
        windows = []
        for start, stop in zip(starts, stops, strict=True):
            for position in range(max(start, self.encoded_through), stop):
                row = self.rows[position]
                if row >= 0:
                    self.fragments[position] = canonical_json(
                        (
                            axis[position],
                            float(self.open[row]),
                            float(self.close[row]),
                            int(self.volume[row]),
                            str(self.provider[row]),
                        )
                    )
            self.encoded_through = int(stop)
            windows.append("[" + ",".join(self.fragments[start:stop]) + "]")
        return pa.array(utf8_value_hashes(pa.array(windows, pa.string())), pa.string())


def _valid_formation_bar(bar: CapturedMarketBar | None) -> bool:
    return bool(
        bar is not None
        and all(math.isfinite(value) and value > 0.0 for value in (bar.open, bar.close))
        and bar.volume > 0
    )


_DecisionValues = tuple[DecisionTradabilityStatus, DecisionTradabilityReason, float | None]


def _decision_values(
    formation_valid: bool, history_complete: bool, dollar_volumes: Iterable[float]
) -> _DecisionValues:
    if not formation_valid:
        return (
            DecisionTradabilityStatus.PLANNED_ORDER_UNAVAILABLE,
            DecisionTradabilityReason.FORMATION_MARKET_DATA_UNAVAILABLE,
            None,
        )
    if not history_complete:
        return (
            DecisionTradabilityStatus.PLANNED_ORDER_UNAVAILABLE,
            DecisionTradabilityReason.ADV20_HISTORY_INCOMPLETE,
            None,
        )
    return (
        DecisionTradabilityStatus.PLANNED_ORDER_ELIGIBLE,
        DecisionTradabilityReason.CAUSAL_MARKET_DATA_COMPLETE,
        sum(dollar_volumes) / _ADV20_SESSIONS,
    )


def _decision_cell(
    *,
    listing_id: str,
    formation_session: date,
    history: tuple[date, ...],
    bars: Mapping[tuple[date, str], CapturedMarketBar],
) -> tuple[
    DecisionTradabilityStatus,
    DecisionTradabilityReason,
    float | None,
    tuple[CapturedMarketBar | None, ...],
]:
    """The decision rule for one ``(formation, listing)`` cell, and the bars it read."""
    formation_bar = bars.get((formation_session, listing_id))
    history_bars = tuple(bars.get((session, listing_id)) for session in history)
    values = _decision_values(
        _valid_formation_bar(formation_bar),
        len(history) == _ADV20_SESSIONS and all(_valid_formation_bar(bar) for bar in history_bars),
        (
            cast(CapturedMarketBar, bar).close * cast(CapturedMarketBar, bar).volume
            for bar in history_bars
        ),
    )
    return *values, history_bars


def _history_identity(
    history_bars: tuple[CapturedMarketBar | None, ...],
) -> str:
    """Hash the history rows, writing null where a session is absent."""
    return _source_identity(
        "null"
        if bar is None
        else canonical_json((bar.session_date, bar.open, bar.close, bar.volume, bar.provider))
        for bar in history_bars
    )


def _source_identity(parts: Iterable[str]) -> str:
    """Hash the canonical sequence of already encoded history observations."""
    return tagged_blake3(identity_blake3(("[" + ",".join(parts) + "]").encode("utf-8")))


def _decision_row(
    *,
    listing_id: str,
    formation_session: date,
    intended_execution_session: date | None,
    history: tuple[date, ...],
    bars: Mapping[tuple[date, str], CapturedMarketBar],
) -> dict[str, object]:
    status, reason, adv20, history_bars = _decision_cell(
        listing_id=listing_id, formation_session=formation_session, history=history, bars=bars
    )
    values: dict[str, object] = {
        "formation_session": formation_session,
        "intended_execution_session": intended_execution_session,
        "listing_id": listing_id,
        "decision_status": status.value,
        "reason_code": reason.value,
        "causal_adv20": adv20,
        "observed_through": formation_session,
        "source_row_hash": _history_identity(history_bars),
    }
    values["row_hash"] = canonical_hash(values)
    return values


def _formation_order(listings: list[dict[str, pa.Array]], order: pa.Array) -> dict[str, pa.Array]:
    """Interleave listing columns in the chunk's formation and listing order."""
    return {
        name: pa.concat_arrays([columns[name] for columns in listings]).take(order)
        for name in listings[0]
    }


def _status_counts(status: pa.ChunkedArray) -> dict[str, int]:
    counts = pc.value_counts(status)
    return dict(
        zip(
            counts.field("values").to_numpy(zero_copy_only=False),
            map(int, counts.field("counts").to_numpy()),
            strict=True,
        )
    )


def _decision_table(columns: dict[str, pa.Array]) -> pa.Table:
    """Seal a chunk's exact decision rows from its columns."""
    schema = _decision_schema()
    columns["row_hash"] = pa.array(canonical_row_hashes(pa.table(columns)), pa.string())
    return pa.Table.from_pydict(columns, schema=schema)


def _execution_table(columns: dict[str, pa.Array]) -> pa.Table:
    """Seal source and execution rows from their separate preimages."""
    schema = _execution_schema()
    source = pa.table(
        {
            "listing_id": columns["listing_id"],
            "session_date": columns["intended_execution_session"],
            "open_split_adjusted": columns["open_split_adjusted"],
            "volume_raw": columns["volume_raw"],
            "status": columns["execution_status"],
        }
    )
    sealed = {name: columns[name] for name in schema.names if name in columns}
    sealed["source_row_hash"] = pa.array(canonical_row_hashes(source), pa.string())
    sealed["row_hash"] = pa.array(canonical_row_hashes(pa.table(sealed)), pa.string())
    return pa.Table.from_pydict(sealed, schema=schema)


def decision_eligible_at_close(
    *,
    listing_id: str,
    formation_session: date,
    history: tuple[date, ...],
    bars: Mapping[tuple[date, str], CapturedMarketBar],
) -> bool:
    """Decision-only qualification; no future open or fill observation is read.

    The cell rule alone: the row this used to build also sealed the history
    identity and the row hash, which a yes/no question never reads, and the
    calibration owner asks it once per (formation, listing) over its whole
    history -- a hundred thousand rows per decision session on the QA book.
    """
    status, _reason, _adv20, _history_bars = _decision_cell(
        listing_id=listing_id, formation_session=formation_session, history=history, bars=bars
    )
    return status is DecisionTradabilityStatus.PLANNED_ORDER_ELIGIBLE


def decision_eligible_at_closes(
    *,
    formation_sessions: tuple[date, ...],
    listing_ids: tuple[str, ...],
    sessions: tuple[date, ...],
    bars: Mapping[tuple[date, str], CapturedMarketBar],
) -> NDArray[np.bool_]:
    """The same decision-only qualification over one admitted calendar axis.

    Each formation reads its twenty preceding sessions including itself. Validate
    a bar once, then count invalid bars in those exact windows. The scalar rule's
    ADV20 value and future entry are not inputs to its Boolean answer.
    """
    if sessions != tuple(sorted(set(sessions))):
        raise TradabilitySurfaceError("data_tradability.schedule_axis_invalid")
    if len(set(listing_ids)) != len(listing_ids):
        raise TradabilitySurfaceError("data_tradability.listing_axis_invalid")
    positions = {day: index for index, day in enumerate(sessions)}
    if any(day not in positions for day in formation_sessions):
        raise TradabilitySurfaceError("data_tradability.source_axis_mismatch")
    if not formation_sessions or not listing_ids:
        return np.zeros((len(formation_sessions), len(listing_ids)), dtype=np.bool_)
    selected_rows = [positions[day] for day in formation_sessions]
    through = max(selected_rows) + 1
    valid: NDArray[np.bool_] = np.fromiter(
        (
            _valid_formation_bar(bars.get((day, listing)))
            for day in sessions[:through]
            for listing in listing_ids
        ),
        dtype=np.bool_,
        count=through * len(listing_ids),
    ).reshape(through, len(listing_ids))
    qualified = np.zeros_like(valid)
    if through >= 20:
        invalid_counts: NDArray[np.int64] = np.zeros(
            (through + 1, len(listing_ids)), dtype=np.int64
        )
        np.cumsum(~valid, axis=0, dtype=np.int64, out=invalid_counts[1:])
        qualified[19:] = invalid_counts[20:] == invalid_counts[:-20]
    return qualified[selected_rows]


def _execution_cell(
    bar: CapturedMarketBar | None,
) -> tuple[ExecutionSessionStatus, ExecutionObservationMethod]:
    """The execution rule for one observed (or unobserved) entry session bar."""
    return execution_session_status(bar), (
        ExecutionObservationMethod.POST_SESSION_DAILY_BAR
        if bar is not None
        else ExecutionObservationMethod.POST_SESSION_DAILY_BAR_ABSENCE
    )


def _execution_row(
    *,
    listing_id: str,
    formation_session: date,
    intended_execution_session: date,
    bar: CapturedMarketBar | None,
) -> dict[str, object]:
    status, method = _execution_cell(bar)
    source = {
        "listing_id": listing_id,
        "session_date": intended_execution_session,
        "open_split_adjusted": None if bar is None else bar.open,
        "volume_raw": None if bar is None else bar.volume,
        "status": status.value,
    }
    values: dict[str, object] = {
        "formation_session": formation_session,
        "intended_execution_session": intended_execution_session,
        "listing_id": listing_id,
        "execution_status": status.value,
        "observation_method": method.value,
        "observed_through": intended_execution_session,
        "source_row_hash": canonical_hash(source),
    }
    values["row_hash"] = canonical_hash(values)
    return values


__all__ = [
    "HistoricalTradabilityBuilder",
    "PortfolioTradabilityMarketInputs",
    "PortfolioTradabilityRiskInputs",
    "PublishedTradabilitySurfaces",
    "TradabilityArtifactStore",
    "TradabilityBuildCancelled",
    "TradabilitySurfaceError",
]
