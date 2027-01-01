"""Content-addressed development Alpha evidence independent of Agent and publication."""

from __future__ import annotations

import copy
import json
import os
import pathlib
from collections import Counter
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from dataclasses import field as data_field
from datetime import date
from pathlib import Path
from time import perf_counter
from typing import TYPE_CHECKING, Any, BinaryIO, Self, TypeVar, cast

import numpy as np
import numpy.typing as npt
import pyarrow as pa
from pydantic import BaseModel, ConfigDict, Field, model_validator

from alphalattice.capabilities.alpha_modeling.contracts import (
    AlphaEstimatorContent,
    AlphaFitProvenanceReceipt,
    AlphaModelFitSidecar,
    alpha_model_array_content_hash,
)
from alphalattice.capabilities.alpha_modeling.runtime.numerical_environment import (
    AlphaModelNumericalEnvironment,
)
from alphalattice.capabilities.causal_inputs.contracts import (
    AnchoredInstantPolicy,
    SessionAnchor,
)
from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.domain_contracts.bounded_memo import BoundedMemo, stage_blake3_digest
from alphalattice.capabilities.domain_contracts.environment import file_trust
from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.capabilities.domain_contracts.persistence import replace_with_retry
from alphalattice.capabilities.domain_contracts.project_layout import (
    RESEARCH_WORKSPACE_MANIFEST_NAME,
    WorkspaceDataRootRefusal,
    recorded_data_root,
)
from alphalattice.capabilities.domain_contracts.sealing import scoped_payload_digest
from alphalattice.capabilities.domain_contracts.spans import span, spanned
from alphalattice.control.workspace_runtime.content_store import (
    ContentAddressedStore,
    ContentAddressedStoreError,
    full_content_proof,
    full_proof,
    staging_directory,
    verified_npz_arrays,
    verified_request_value,
    verified_source_value,
)
from alphalattice.control.workspace_runtime.verified_facts import (
    file_proof_observation,
    file_read_stamp,
    record_sealed_file,
    verified_file_digest,
    write_sealed_file,
)
from alphalattice.foundation.data_layer import arrays, history
from alphalattice.foundation.data_layer.array_uses import is_let_go
from alphalattice.foundation.data_layer.arrays import immutable_npz_arrays
from alphalattice.foundation.data_layer.history_alpha_arrays import keep_packed_alpha_part
from alphalattice.foundation.data_layer.root import link_body
from alphalattice.foundation.data_layer.upgrade import Family
from alphalattice.investment.alpha_research.calibration.return_unit import (
    RETURN_UNIT_CALIBRATION_CATEGORY,
    AlphaReturnUnitCalibrationEvidence,
)
from alphalattice.investment.alpha_research.scores.temporal_aggregation import (
    FIXED_ALPHA_ROW_AXIS_LANE_CATEGORY,
    FIXED_ALPHA_ROW_AXIS_RECEIPT_CATEGORY,
    PANEL_SCORE_READINESS_POLICY,
    PANEL_SCORE_READINESS_RECEIPT_CATEGORY,
    SEALED_PANEL_ALPHA_DECISION_SESSION_COUNT,
    SEALED_PANEL_ALPHA_FEATURE_COLUMN_COUNT,
    SEALED_PANEL_ALPHA_MODEL_RECIPE_ID,
    SEALED_PANEL_ALPHA_VIEW_ID,
    AlphaPanelSourceIdentity,
    AlphaScoreAggregationEvidence,
    AlphaScoreAggregationProgram,
    AlphaScoreAggregationSurface,
    FixedAlphaFoldRowAxis,
    FixedAlphaRowAxisReceipt,
    PanelScoreFoldIdentity,
    PanelScoreFormationReadinessReceipt,
    panel_score_surface_hash,
    resolve_panel_score_readiness_policy,
    row_axis_hash,
    score_value_hash,
)
from alphalattice.investment.alpha_research.simple_signal.contracts import (
    SIMPLE_SCORE_CATEGORY,
    SIMPLE_SCORE_VALUE_ARTIFACT_CATEGORY,
    SIMPLE_SCORE_VALUE_BINDING_CATEGORY,
    SIMPLE_SCORE_VALUE_PAYLOAD_CATEGORY,
    SimpleSignedScoreBinding,
    SimpleSignedScoreValueArtifact,
)
from alphalattice.investment.alpha_research.simple_signal.standardize import (
    score_values_identity,
)
from alphalattice.investment.alpha_research.targets.authority import (
    WholeUniverseAlphaTargetMethodBinding,
)
from alphalattice.investment.alpha_research.targets.canonical import (
    CanonicalAlphaScoreBinding,
    CanonicalAlphaTargetEvidence,
    CanonicalAlphaTargetRecipeBinding,
)
from alphalattice.investment.alpha_research.targets.total_return import (
    TotalReturnAlphaTargetEvidence,
    total_return_array_identity,
)
from alphalattice.kernel.files import path_spelling, resolved_path
from alphalattice.kernel.identity import (
    BLAKE3_PATTERN,
    FileDigestTrust,
    Sealed,
    Stamp,
    blake3_filename,
    blake3_from_filename,
    integrity_blake3,
    is_blake3,
    seal_bytes,
    tagged_blake3,
)

from .contracts import AlphaDevelopmentFitEvidence, AlphaExperimentBatchResult
from .development_contracts import (
    AlphaCandidateDevelopmentReport,
    AlphaCandidateDevelopmentScoreChunkRef,
    AlphaCandidateFoldEvidence,
    AlphaCandidateInferenceEvidence,
    AlphaCandidateNumericalFoldResult,
    AlphaCurrentRefitDiagnosticReport,
    AlphaDecisionReproducibilityReport,
    AlphaDevelopmentEstimatorState,
    AlphaDevelopmentExecutionReceipt,
    AlphaDevelopmentFoldSurface,
    AlphaDevelopmentSurfaceBinding,
    AlphaDevelopmentSurfaceManifest,
    AlphaDevelopmentValidationChunkRef,
    AlphaEstimatorState,
    AlphaModelSelectionDecision,
    AlphaModelSelectionProposal,
    AlphaModelViabilityAssessment,
    AlphaNumericalDevelopmentScoreChunkRef,
    CanonicalAlphaScoreSurface,
    LegacyAlphaCandidateFoldEvidence,
)

if TYPE_CHECKING:
    from alphalattice.investment.alpha_research.scaling.contracts import (
        CrossSectionalDispersionForecast,
    )

    from .campaign import (
        AlphaDevelopmentProgram,
    )
    from .campaign_evidence import (
        AlphaCampaignDecisionReceipt,
        AlphaDevelopmentDecisionDossier,
        AlphaDevelopmentMethodEvidence,
        AlphaDevelopmentTrialEvidence,
        AlphaInnerSelectionRecord,
        AlphaRecursiveReplayReceipt,
    )
    from .campaign_execution import (
        AlphaCampaignPredictionSurface,
    )
    from .fit_plan import (
        AlphaModelFitPlan,
    )
    from .target_preprocessing import (
        AlphaTargetClippingDetail,
        AlphaTargetPreprocessingComparisonEvidence,
        AlphaTargetPreprocessingComparisonProgram,
        AlphaTargetPreprocessingReceipt,
    )

CANONICAL_SCORE_SURFACE_CATEGORY = "canonical-score-surfaces"
"""Where the aggregated prediction surface lives, spelled once.

A consumer filtering evidence URIs needs the same spelling the store publishes
under; two spellings of one category is two definitions of where artifacts are.
"""

CANONICAL_SCORE_BINDING_CATEGORY = "canonical-score-bindings"


class PanelScoreSurfaceArtifact(BaseModel):  # type: ignore[misc]
    """Packed Alpha score lanes and their exact row/producer identity."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    kind: str = "PanelScoreSurfaceArtifact"
    source_surface_hash: str = Field(pattern=BLAKE3_PATTERN)
    fold_index: int = Field(ge=0)
    surface_id: str
    span_sessions: int = Field(ge=1)
    row_count: int = Field(ge=1)
    row_axis_hash: str = Field(pattern=BLAKE3_PATTERN)
    score_lane_hash: str = Field(pattern=BLAKE3_PATTERN)
    target_z_lane_hash: str = Field(pattern=BLAKE3_PATTERN)
    raw_simple_return_lane_hash: str = Field(pattern=BLAKE3_PATTERN)
    model_recipe_id: str | None = None
    producer_spec_id: str | None = None
    upstream_raw_score_artifact_hash: str | None = Field(default=None, pattern=BLAKE3_PATTERN)
    filter_spec_hash: str | None = Field(default=None, pattern=BLAKE3_PATTERN)
    filter_evidence_hash: str | None = Field(default=None, pattern=BLAKE3_PATTERN)
    fold_selection_hash: str | None = Field(default=None, pattern=BLAKE3_PATTERN)
    output_score_value_hash: str | None = Field(default=None, pattern=BLAKE3_PATTERN)
    artifact_hash: str = Field(pattern=BLAKE3_PATTERN)

    @classmethod
    def create(cls, **values: object) -> Self:
        provisional = cls.model_construct(**values, artifact_hash="0" * 64)
        return cls(
            **values,
            artifact_hash=str(
                canonical_hash(
                    provisional.model_dump(
                        mode="json", exclude={"artifact_hash"}, exclude_none=True
                    )
                )
            ),
        )

    @model_validator(mode="after")  # type: ignore[untyped-decorator]
    def validate_lineage(self) -> Self:
        lineage = (
            self.upstream_raw_score_artifact_hash,
            self.filter_spec_hash,
            self.filter_evidence_hash,
            self.fold_selection_hash,
            self.output_score_value_hash,
        )
        filtered = self.producer_spec_id is not None
        if (
            any(value is not None for value in lineage)
            != all(value is not None for value in lineage)
            or filtered != all(value is not None for value in lineage)
            or self.artifact_hash
            != canonical_hash(
                self.model_dump(mode="json", exclude={"artifact_hash"}, exclude_none=True)
            )
        ):
            raise ValueError("alpha_research.score_surface_artifact_invalid")
        return self


ALPHA_DEVELOPMENT_EXECUTION_RECEIPT_CATEGORY = "development-execution-receipts"
"""Category of the development authority parent, in this store's namespace.

Its own category rather than a field on an existing one: the receipt is written
after the children it names, and a category that mixed the two would have to be
written twice.
"""

ALPHA_DEVELOPMENT_BATCH_RESULT_CATEGORY = "development-batch-results"
"""The executed child axis, sealed after the run and content-addressed.

``AlphaExperimentBatchResult`` was returned to its caller and written nowhere, so
a receipt naming a ``batch_result_hash`` named nothing resolvable -- and a reader
had no way to learn which children the batch actually produced. It is published
unchanged; only a path to it is added.
"""

ALPHA_SCORE_AGGREGATION_PROGRAM_CATEGORY = "development/score-aggregation/programs"
ALPHA_SCORE_AGGREGATION_EVIDENCE_CATEGORY = "development/score-aggregation/evidence"
ALPHA_SCORE_AGGREGATION_SURFACE_CATEGORY = "development/score-aggregation/surfaces"
TOTAL_RETURN_TARGET_BINDING_CATEGORY = "development/total-return-target/bindings"
TOTAL_RETURN_TARGET_EVIDENCE_CATEGORY = "development/total-return-target/evidence"
TOTAL_RETURN_TARGET_SURFACE_CATEGORY = "development/total-return-target/surfaces"


_ModelT = TypeVar("_ModelT", bound=BaseModel)
"""The artifact model a reader asked for, so it comes back as that model.

Every model here is imported, and imported names are `Any` to the type checker
under this repository's `follow_imports = "skip"`. That is why 37 readers ended
up spelling their own `cast` around a `BaseModel`-typed load. One type variable
puts the cast in one place instead.
"""


_LIFECYCLE_READS: ContextVar[tuple[bool, BoundedMemo[tuple[object, ...], object]] | None] = (
    ContextVar("alpha_lifecycle_reads", default=None)
)


def _scoped_lifecycle_memo() -> BoundedMemo[tuple[object, ...], object] | None:
    held = _LIFECYCLE_READS.get()
    return held[1] if held is not None and held[0] == full_proof() else None


def lifecycle_read_memo() -> BoundedMemo[tuple[object, ...], object] | None:
    """The existing lifecycle memo for the current Task or request."""
    return None if full_proof() else _scoped_lifecycle_memo()


@contextmanager
def lifecycle_verification_scope() -> Iterator[None]:
    """Share lifecycle reads in the owning Task, including nested readers."""
    if _scoped_lifecycle_memo() is not None:
        yield
        return
    values: BoundedMemo[tuple[object, ...], object] = BoundedMemo()
    token = _LIFECYCLE_READS.set((full_proof(), values))
    try:
        yield
    finally:
        _LIFECYCLE_READS.reset(token)
        values.close()


type _FileSnapshot = tuple[bytes, os.stat_result, os.stat_result]


@dataclass(frozen=True, slots=True)
class _LifecycleSource[T]:
    value: T
    proof: object = data_field(default_factory=object)


def _lifecycle_file_memo() -> BoundedMemo[tuple[object, ...], object] | None:
    return _scoped_lifecycle_memo() if file_trust() else None


def _verified_lifecycle_source[S, T](
    key: tuple[object, ...],
    path: Path,
    read: Callable[[], S],
    verify: Callable[[S], T],
    digest: Callable[[S], str],
    admit: Callable[[], object] = lambda: None,
) -> _LifecycleSource[T]:
    """A recent file proves its bytes from the same read that supplies validation.

    `admit` is the source's own check (its place), run before any of its bytes are read: a cold
    read, a moved stamp and an unsettled one alike. Only a settled stamp the memo holds is
    answered without a read, and so without the check.
    """
    values = _lifecycle_file_memo()
    assert values is not None
    _, version, settled = file_proof_observation(path)
    key = ("source", path, *key)
    if version is None:
        values.pop(key, None)
        admit()
        return _LifecycleSource(verify(read()))
    held = cast(
        tuple[tuple[int, int, int, int, int], str | None, _LifecycleSource[T]] | None,
        values.get(key),
    )
    if held is not None and held[0] == version and settled:
        return held[2]
    admit()
    raw = read()
    checked_digest = None
    if not settled:
        with span("verify", "file_stamp_unsettled"):
            checked_digest = digest(raw)
    if held is not None and held[:2] == (version, checked_digest):
        checked = held[2]
    else:
        checked = _LifecycleSource(verify(raw))
    if file_proof_observation(path)[1] != version:
        raise AlphaDevelopmentArtifactReadbackError("Alpha lifecycle source changed during read")
    values[key] = version, checked_digest, checked
    return checked


def verify_lifecycle_binding(
    key: tuple[object, ...], proofs: tuple[object, ...], verify: Callable[[], None]
) -> None:
    """Reuse a binding only for the particular source proofs it checked."""
    values = _lifecycle_file_memo()
    if values is not None and values.get(key) == proofs:
        return
    verify()
    if values is not None:
        values[key] = proofs


class AlphaDevelopmentArtifactReadbackError(ValueError):
    """A development Alpha parent/child chain is missing, stale, or tampered."""


@dataclass
class StagedAlphaDevelopment:
    """Private handoff from one worker; the Host owns the catalog and the published paths."""

    folder: Path
    documents: dict[Path, Path] = data_field(default_factory=dict)
    chunks: dict[str, tuple[str, str, Path]] = data_field(default_factory=dict)
    summaries: dict[str, history.AlphaDevelopmentMeasures] = data_field(default_factory=dict)


_STAGED_DEVELOPMENT: ContextVar[tuple[StagedAlphaDevelopment, Callable[[], None]] | None] = (
    ContextVar("staged_alpha_development", default=None)
)


@contextmanager
def stage_alpha_development(
    folder: Path, checkpoint: Callable[[], None]
) -> Iterator[StagedAlphaDevelopment]:
    """Keep the child's evidence private until the Host commits the parts and rows."""
    output = StagedAlphaDevelopment(folder)
    token = _STAGED_DEVELOPMENT.set((output, checkpoint))
    try:
        yield output
    finally:
        _STAGED_DEVELOPMENT.reset(token)


_SHARED_LIFECYCLE_JSON = frozenset(
    {
        "current/lifecycle-admissions",
        "current/lifecycle-prepared-refits",
        "current/model-estimator-content",
    }
)


class AlphaDevelopmentArtifactStore:
    """Immutable development evidence in the established Alpha CAS namespace."""

    _PREFIX = "playpen://alpha-research/"

    _CURRENT_SCORE_COLUMNS = (
        "formation_session",
        "listing_id",
        "score",
        "availability",
    )
    _DEVELOPMENT_VALIDATION_COLUMNS = (
        "row_index",
        "formation_session",
        "listing_id",
        "target",
        "feature_available",
        "outcome_available",
        "feature_row_hash",
        "causal_outcome_row_hash",
    )
    _DEVELOPMENT_ECONOMIC_VALIDATION_COLUMNS = (
        "row_index",
        "formation_session",
        "listing_id",
        "target",
        "economic_return",
        "feature_available",
        "outcome_available",
        "feature_row_hash",
        "causal_outcome_row_hash",
    )
    _DEVELOPMENT_SCORE_COLUMNS = ("row_index", "score", "availability")

    def __init__(
        self,
        artifact_root: Path,
        *,
        packed_capacity: Callable[[int], None] = lambda _bytes: None,
        sharing_workspace: Path | None = None,
        source: AlphaDevelopmentArtifactStore | None = None,
    ) -> None:
        """Open the workspace's Alpha evidence and its retained artifact files. `source` is the
        store this one draws from in the same sharing workspace: an identity it holds is named
        again, never written twice."""
        self.root = artifact_root.resolve() / "alpha-research"
        self._packed_capacity = packed_capacity
        self._development_chunks: dict[str, tuple[str, pa.Table]] | None = None
        self._development_summaries: dict[str, history.AlphaDevelopmentMeasures] | None = None
        # A fold's listing positions and a score's values are numerical lanes: Parquet named by
        # the digest of their packed bytes; a store in a legacy format reads its `.bin` files.
        self._lanes = ContentAddressedStore(
            self.root, uri_prefix=self._PREFIX, capacity=packed_capacity
        )
        self._sharing_workspace = sharing_workspace.resolve() if sharing_workspace else None
        if self._sharing_workspace is not None and not self.root.is_relative_to(
            self._sharing_workspace
        ):
            raise ValueError("alpha_research.artifact_root_outside_sharing_workspace")
        workspace = self._sharing_workspace
        self._source = (
            source
            if workspace is not None
            and source is not None
            and source.root.is_relative_to(workspace)
            else None
        )
        self._peers: tuple[Path, ...] | None = None
        self._lifecycle_peers: tuple[Path, ...] | None = None

    def _workspace(self) -> Path | None:
        return self._sharing_workspace or next(
            (p for p in self.root.parents if (p / RESEARCH_WORKSPACE_MANIFEST_NAME).is_file()),
            None,
        )

    @staticmethod
    def _workspace_alpha_roots(workspace: Path) -> Iterator[Path]:
        yield workspace / "artifacts" / "alpha-research"
        experiments = workspace / "research-experiments"
        if experiments.is_dir() and resolved_path(experiments) == path_spelling(experiments):
            for experiment in sorted(experiments.iterdir()):
                if experiment.is_dir() and resolved_path(experiment) == path_spelling(experiment):
                    for kind in sorted(experiment.iterdir()):
                        yield kind / "alpha-research"

    def _held_identity(self, category: str, name: str) -> Path | None:
        """Find the first candidate body by name. Publication proves equality before linking."""
        if self._peers is None:
            workspace = self._workspace()
            local_roots = () if workspace is None else self._workspace_alpha_roots(workspace)
            self._peers = tuple(root for root in local_roots if root != self.root)
        roots = (self._source.root, *self._peers) if self._source else self._peers
        local = next((p for root in roots if (p := root / category / name).is_file()), None)
        if local is not None or category not in _SHARED_LIFECYCLE_JSON:
            return local
        if self._lifecycle_peers is None:
            workspace = self._workspace()
            self._lifecycle_peers = (
                () if workspace is None else self._active_lifecycle_peers(workspace)
            )
        return next(
            (
                body
                for root in self._lifecycle_peers
                if (body := root / category / name).is_file()
                and resolved_path(body) == path_spelling(body)
            ),
            None,
        )

    @classmethod
    def _active_lifecycle_peers(cls, workspace: Path) -> tuple[Path, ...]:
        """Reuse only Alpha documents from the active folders of this workspace's data root."""
        root = history.data_root().resolve()
        return tuple(
            candidate
            for peer in history.active_workspace_peers(workspace)
            if cls._peer_bound_to(peer, root)
            for candidate in cls._workspace_alpha_roots(peer)
        )

    @staticmethod
    def _peer_bound_to(peer: Path, root: Path) -> bool:
        manifest = peer / RESEARCH_WORKSPACE_MANIFEST_NAME
        if not manifest.is_file() or resolved_path(manifest) != path_spelling(manifest):
            return False
        try:
            bound = recorded_data_root(peer)
        except WorkspaceDataRootRefusal:
            return False
        return bound is None or Path(bound) == root

    @staticmethod
    def is_shared_lifecycle_json(member: Path) -> bool:
        """Whether a workspace member names an immutable, shareable Alpha lifecycle body."""
        match member.parts:
            case [*_, "alpha-research", "current", category, _]:
                return (
                    f"current/{category}" in _SHARED_LIFECYCLE_JSON
                    and member.suffix == ".json"
                    and blake3_from_filename(member.stem) is not None
                )
        return False

    @staticmethod
    def _require_hash(value: str) -> None:
        if not is_blake3(value):
            raise ValueError("Alpha artifact identity is not tagged BLAKE3")

    def _path(self, category: str, content_hash: str, suffix: str) -> Path:
        self._require_hash(content_hash)
        return self._document_path(
            self.root / category / f"{blake3_filename(content_hash)}.{suffix}"
        )

    @staticmethod
    def _document_path(target: Path) -> Path:
        staged = _STAGED_DEVELOPMENT.get()
        return target if staged is None else staged[0].documents.get(target, target)

    @classmethod
    def uri(cls, category: str, content_hash: str) -> str:
        return f"{cls._PREFIX}{category}/{content_hash}"

    @classmethod
    def _hash_from_uri(cls, uri: str, category: str) -> str:
        prefix = f"{cls._PREFIX}{category}/"
        if not uri.startswith(prefix):
            raise AlphaDevelopmentArtifactReadbackError("unsupported Alpha artifact URI")
        value = uri[len(prefix) :]
        cls._require_hash(value)
        return value

    @staticmethod
    def _json_bytes(payload: Mapping[str, object]) -> bytes:
        return json.dumps(
            payload,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            default=str,
        ).encode("utf-8")

    @staticmethod
    def _atomic_write(target: Path, content: bytes | memoryview) -> None:
        with span("write", "alpha_artifact"):
            target.parent.mkdir(parents=True, exist_ok=True)
            staged = target.with_name(f".{target.name}.{os.getpid()}.tmp")
            staged.write_bytes(content)
            replace_with_retry(staged, target)
            staged.unlink(missing_ok=True)

    @classmethod
    def publish_staged_documents(cls, documents: Mapping[Path, Path]) -> None:
        """Publish the documents in the child's order, after their bodies are durable."""
        for target, source in documents.items():
            cls._write_identity_json(
                target,
                source.read_bytes(),
                origin=source,
                prove_link=cls.is_shared_lifecycle_json(target),
            )

    @classmethod
    def _write_identity_json(
        cls,
        target: Path,
        serialized: bytes,
        origin: Path | None = None,
        *,
        prove_link: bool = False,
    ) -> None:
        """One content, one body: an equal file held (`origin`) is named again, else written."""
        if target.exists():
            if target.read_bytes() != serialized:
                raise ValueError("Alpha content identity was reused with different JSON")
            return
        if prove_link:
            cls._write_shared_identity_json(target, serialized, origin)
        elif (
            origin is None
            or not origin.is_file()
            or not link_body(origin, target, equal_to=serialized)
        ):
            cls._atomic_write(target, serialized)

    @staticmethod
    def _write_shared_identity_json(target: Path, serialized: bytes, origin: Path | None) -> None:
        digest = tagged_blake3(integrity_blake3(serialized))
        if origin is not None and link_body(
            origin, target, equal_to=serialized, equal_to_digest=digest, reuse_only=True
        ):
            return
        target.parent.mkdir(parents=True, exist_ok=True)
        write_sealed_file(target, serialized, digest=digest, published=True)

    @classmethod
    def _write_document(cls, target: Path, serialized: bytes, origin: Path | None = None) -> None:
        staged = _STAGED_DEVELOPMENT.get()
        prove_link = cls.is_shared_lifecycle_json(target)
        if staged is not None and not target.exists():
            output, _checkpoint = staged
            source = output.folder / f"alpha-document-{len(output.documents)}"
            cls._write_identity_json(source, serialized, origin, prove_link=prove_link)
            output.documents[target] = source
        else:
            cls._write_identity_json(target, serialized, origin, prove_link=prove_link)

    def _publish_identity_json(
        self,
        *,
        category: str,
        value: BaseModel,
        identity_field: str,
    ) -> str:

        history.flush()  # every array a sealed document can cite must already be committed
        with span("serialize", "alpha_json"):
            payload = value.model_dump(mode="json")
        content_hash = str(payload[identity_field])
        self._require_hash(content_hash)
        identity = dict(payload)
        identity.pop(identity_field)
        with span("hash", "alpha_json"):  # a record sealed in this stage is not hashed again
            if (
                scoped_payload_digest(identity, identity_field, content_hash, digest=canonical_hash)
                != content_hash
            ):
                raise ValueError("Alpha JSON identity field is invalid")
        with span("serialize", "alpha_json"):
            serialized = self._json_bytes(payload)
        target = self._path(category, content_hash, "json")
        name = f"{blake3_filename(content_hash)}.json"
        source = None if target.exists() else self._held_identity(category, name)
        self._write_document(target, serialized, source)
        return self.uri(category, content_hash)

    def _publish_packed_bytes(
        self,
        *,
        category: str,
        payload: bytes | memoryview,
        durable: bool = True,
        use: str | None = None,
    ) -> str:
        """Keep packed bytes, for the `use` its category does not say (`history.layout_use`)."""
        if category.startswith("current/") and self._packed_is_door(
            category.removeprefix("current/")
        ):
            digest: str = keep_packed_alpha_part(
                category,
                payload,
                use=use,
                capacity=self._packed_capacity,
                durable=durable,
            )
            return digest
        with span("hash", "alpha_packed"):
            content_hash = stage_blake3_digest(payload)
        target = self._path(category, content_hash, "bin")
        if not target.exists():
            self._packed_capacity(len(payload))
            self._atomic_write(target, payload)
        elif target.stat().st_size != len(payload):
            raise ValueError("Alpha packed content identity was reused")
        return content_hash

    def import_packed(
        self,
        source: AlphaDevelopmentArtifactStore,
        *,
        category: str,
        content_hash: str,
        use: str | None = None,
    ) -> str:
        """Keep an independently retained path to verified immutable input bytes.

        Sharing is opt-in and confined to one Host-bound workspace. A link's
        staged bytes are checked before publication. When the source cannot be
        linked, its open file supplies the verified bytes for a capacity-checked
        copy. An existing destination is independently admitted.
        """
        origin = source._path("current/" + category, content_hash, "bin")
        target = self._path("current/" + category, content_hash, "bin")
        if self._sharing_workspace is not None and not all(
            resolved_path(path).is_relative_to(path_spelling(self._sharing_workspace))
            for path in (origin, target)
        ):
            raise self._packed_readback_error("alpha_research.shared_input_outside_workspace")

        if self._packed_is_door(category):
            payload = source._frozen_payload(category, content_hash)
            return self._publish_packed_bytes(
                category="current/" + category, payload=payload, use=use
            )
        if not resolved_path(origin).is_relative_to(path_spelling(source.root.parent)):
            raise self._packed_readback_error("alpha_research.frozen_input_path_outside_root")

        proved: Stamp | None
        with origin.open("rb") as opened:
            if target.exists():
                proved = self._prove_packed_file(origin, opened, content_hash)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with staging_directory(target.parent, ".input-") as temporary:
                    staged = temporary / "payload"
                    sealed, linked = self._stage_packed_import(origin, opened, staged, content_hash)
                    proved = sealed.stamp if linked else None
                    try:
                        # Windows rename refuses a held name, while POSIX link creates only
                        # an absent name. The copy stage is already on the destination volume.
                        if proved is None and os.name == "nt":
                            staged.rename(target)
                        else:
                            os.link(staged, target)
                    except FileExistsError:
                        pass
                    else:
                        record_sealed_file(target, sealed, published=True)
                        return content_hash
            with target.open("rb") as held:
                self._prove_packed_file(target, held, content_hash, proved=proved)
        return content_hash

    def _stage_packed_import(
        self, origin: Path, opened: BinaryIO, staged: Path, content_hash: str
    ) -> tuple[Sealed, bool]:
        if self._sharing_workspace is not None:
            try:
                os.link(origin, staged)
            except OSError:
                pass
            else:
                source_stamp = file_read_stamp(opened)
                with staged.open("rb") as handle:
                    proved = self._prove_packed_file(staged, handle, content_hash)
                if source_stamp != proved:
                    raise self._packed_readback_error("alpha_research.frozen_input_content_invalid")
                return Sealed(content_hash, proved), True
        kept: list[bytes] = []
        self._prove_packed_file(origin, opened, content_hash, kept=kept)
        payload = kept[0]
        self._packed_capacity(len(payload))
        with span("write", "alpha_artifact"):
            return seal_bytes(staged, payload, content_hash), False

    def _prove_packed_file(
        self,
        path: Path,
        handle: BinaryIO,
        content_hash: str,
        *,
        proved: Stamp | None = None,
        kept: list[bytes] | None = None,
    ) -> Stamp:
        stamp: Stamp = file_read_stamp(handle)
        if not stamp[1] or stamp != proved:
            with span("verify", "alpha_import_packed_body"):
                digest = verified_file_digest(path, handle=handle, kept=kept)
            if digest != content_hash or file_read_stamp(handle) != stamp:
                raise self._packed_readback_error("alpha_research.frozen_input_content_invalid")
        return stamp

    _packed_readback_error = AlphaDevelopmentArtifactReadbackError

    def _packed_is_door(self, category: str) -> bool:
        return category in {
            "frozen-observation-arrays",
            "frozen-feature-arrays",
            "lifecycle-arrays",
        }

    def _publish_lane(
        self,
        *,
        category: str,
        columns: Mapping[str, npt.NDArray[Any]],
        expected_hash: str | None = None,
    ) -> str:
        with span("hash", "alpha_publication_lane"):
            described = arrays.describe(columns)
        if expected_hash is not None and described.content_digest != expected_hash:
            raise ValueError("alpha_research.fixed_alpha_row_axis_lane_invalid")
        history.keep_alpha_part(
            described.content_digest,
            category + "/parquet",
            described.body,
            capacity=self._packed_capacity,
        )
        return cast(str, described.content_digest)

    def _load_lane(self, *, category: str, content_hash: str) -> bytes | memoryview:

        self._lanes.require_hash(content_hash)
        try:
            layout = category + "/parquet"
            kept = history.kept_alpha_part(content_hash, layout)
            if kept is None:
                layout = category + "/bin"  # contract: pre-Parquet lanes retire at row U
            payload = cast(
                memoryview,
                kept[1] if kept is not None else history.read_alpha_part(content_hash, layout),
            )
            if layout.endswith("/parquet"):
                table = arrays.parquet_table(payload)
                lanes = [
                    memoryview(np.ascontiguousarray(table.column(name).to_numpy()))
                    .cast("B")
                    .toreadonly()
                    for name in table.column_names
                ]
                payload = lanes[0] if len(lanes) == 1 else memoryview(b"".join(lanes))
            if arrays.packed_digest(payload) != content_hash:
                raise ContentAddressedStoreError("content_store.artifact_tampered")
            return payload
        except DataError as error:
            if is_let_go(error):
                raise
            code = (
                "content_store.artifact_missing"
                if error.failure.code in {"data_layer.part_missing", "data_layer.array_missing"}
                else "content_store.artifact_tampered"
            )
            raise ContentAddressedStoreError(f"{code}: {content_hash}") from error

    def _score_body(self, content_hash: str, layout: str, kind: str) -> memoryview:

        try:
            return cast(memoryview, history.read_alpha_part(content_hash, layout))
        except DataError as error:
            if error.failure.code in {"data_layer.part_missing", "data_layer.array_missing"}:
                raise FileNotFoundError(f"{kind} is missing") from error
            if is_let_go(error):
                raise
            raise self._packed_readback_error(f"{kind} content changed") from error

    def _packed_source_path(self, category: str, content_hash: str) -> Path:
        """The source whose identity invalidates an Alpha packed read."""

        path = self._path(f"current/{category}", content_hash, "bin")
        if not self._packed_is_door(category):
            return path
        try:
            return cast(Path, history.alpha_part_body_path(content_hash, "current/" + category))
        except DataError as error:
            if error.failure.code in {"data_layer.part_missing", "data_layer.array_missing"}:
                raise FileNotFoundError(f"alpha array is missing: {content_hash}") from error
            raise

    def _frozen_payload(self, category: str, content_hash: str) -> bytes | memoryview:
        """Read immutable model/input bytes; this grants no current-pointer authority."""
        payload, _ = self._frozen_payload_with_identity(category, content_hash)
        return payload

    def _frozen_payload_with_identity(
        self, category: str, content_hash: str
    ) -> tuple[bytes | memoryview, tuple[str, ...]]:
        """Return a sealed payload's bytes without retaining a second packed-byte cache.

        The bytes are taken at their content-addressed name; full proof (an export, a stage's
        check of what it wrote, the scrub) hashes them and refuses a mismatch (LAWS.md EV2).
        """

        path = self._packed_source_path(category, content_hash)
        if self._packed_is_door(category):
            try:
                before = path.stat()
                payload: bytes | memoryview = history.read_alpha_part(
                    content_hash, "current/" + category
                )
                after = path.stat()
            except FileNotFoundError:  # let go or lost since its path was read: the log says which
                self._packed_source_path(category, content_hash)
                raise
            except DataError as error:
                if is_let_go(error):
                    raise
                if error.failure.code in {"data_layer.part_missing", "data_layer.array_missing"}:
                    raise FileNotFoundError(f"alpha array is missing: {content_hash}") from error
                raise self._packed_readback_error(
                    "alpha_research.frozen_input_content_invalid"
                ) from error
            if (before.st_dev, before.st_ino, before.st_size) != (
                after.st_dev,
                after.st_ino,
                after.st_size,
            ):
                raise self._packed_readback_error("alpha_research.frozen_input_content_invalid")
            return payload, (
                str(path),
                str(after.st_dev),
                str(after.st_ino),
                str(after.st_size),
                content_hash,
                content_hash,
            )
        resolved = path.resolve()
        if not resolved.is_relative_to(self.root.parent):
            raise self._packed_readback_error("alpha_research.frozen_input_path_outside_root")

        with span("read", "alpha_packed"), path.open("rb") as handle:
            stamp = file_read_stamp(handle)
            if full_proof():
                kept: list[bytes] = []
                observed_hash = verified_file_digest(path, handle=handle, kept=kept)
                payload = kept[0]
            else:
                observed_hash = content_hash
                payload = handle.read()
            if (
                observed_hash != content_hash
                or len(payload) != stamp[2]
                or file_read_stamp(handle) != stamp
            ):
                raise self._packed_readback_error("alpha_research.frozen_input_content_invalid")
        identity = (
            str(resolved),
            str(stamp[0]),
            str(stamp[1]),
            str(stamp[2]),
            observed_hash,
            content_hash,
        )
        return payload, identity

    def _frozen_arrays_with_identity(
        self, category: str, content_hash: str
    ) -> tuple[dict[str, npt.NDArray[Any]], tuple[str, ...]]:
        """Retain only immutable decoded arrays, kept under their sealed name (LAWS.md EV2)."""
        path = self._packed_source_path(category, content_hash)

        def verify() -> tuple[tuple[tuple[str, npt.NDArray[Any]], ...], tuple[str, ...]]:
            payload, file_identity = self._frozen_payload_with_identity(category, content_hash)
            arrays = verified_npz_arrays(
                payload,
                decode=immutable_npz_arrays,
                identity=("alpha-packed-arrays", str(self.root), category, *file_identity),
                sealed=self._packed_is_door(category),
            )
            return tuple(arrays.items()), file_identity

        arrays, file_identity = verified_source_value(
            ("alpha-packed-arrays", str(self.root), category, content_hash),
            (path,),
            verify,
            nbytes=lambda value: sum(array.nbytes for _, array in value[0]),
        )
        return dict(arrays), file_identity

    def _load_identity_json(
        self,
        *,
        uri: str,
        category: str,
        identity_field: str,
    ) -> dict[str, object]:
        value, _ = self._load_identity_json_with_identity(
            uri=uri, category=category, identity_field=identity_field
        )
        return value

    def _load_identity_json_with_identity(
        self,
        *,
        uri: str,
        category: str,
        identity_field: str,
    ) -> tuple[dict[str, object], tuple[str, ...]]:
        """Read and verify one exact JSON file snapshot, returning its descriptor identity."""
        raw, file_identity = self._verified_identity_json(
            uri=uri, category=category, identity_field=identity_field
        )
        return cast(dict[str, object], json.loads(raw)), file_identity

    def _identity_json_source(self, category: str, content_hash: str) -> tuple[Path, Path]:
        target = self.root / category / f"{blake3_filename(content_hash)}.json"
        resolved = target.resolve()
        if not resolved.is_relative_to(self.root.parent):
            raise AlphaDevelopmentArtifactReadbackError("Alpha JSON artifact is outside root")
        staged = _STAGED_DEVELOPMENT.get()
        if staged is not None and (source := staged[0].documents.get(target)) is not None:
            target = source
            resolved = target.resolve()
            if resolved != target or not resolved.is_relative_to(staged[0].folder):
                raise AlphaDevelopmentArtifactReadbackError("Alpha JSON artifact is outside root")
        return target, resolved

    def _verified_identity_json(
        self,
        *,
        uri: str,
        category: str,
        identity_field: str,
        snapshot: _FileSnapshot | None = None,
    ) -> tuple[bytes, tuple[str, ...]]:
        """The exact verified bytes of one JSON file snapshot and its descriptor identity."""

        content_hash = self._hash_from_uri(uri, category)
        target, resolved = self._identity_json_source(category, content_hash)

        def verify() -> tuple[bytes, tuple[str, ...]]:
            try:
                if snapshot is None:
                    with span("read", "alpha_json"):
                        raw, before, after = FileDigestTrust.read_snapshot(target)
                else:
                    raw, before, after = snapshot
                current = target.stat()
            except FileNotFoundError as error:
                raise FileNotFoundError("Alpha JSON artifact is missing") from error
            if (
                len(raw) != before.st_size
                or (before.st_dev, before.st_ino, before.st_size)
                != (after.st_dev, after.st_ino, after.st_size)
                or (before.st_mtime_ns, before.st_ctime_ns)
                != (after.st_mtime_ns, after.st_ctime_ns)
                or (after.st_dev, after.st_ino, after.st_size)
                != (current.st_dev, current.st_ino, current.st_size)
                or target.resolve() != resolved
            ):
                raise AlphaDevelopmentArtifactReadbackError(
                    "Alpha JSON artifact changed during read"
                )
            payload = json.loads(raw.decode("utf-8"))
            if not isinstance(payload, dict) or payload.get(identity_field) != content_hash:
                raise AlphaDevelopmentArtifactReadbackError(
                    "Alpha JSON requested identity is invalid"
                )
            if full_proof():
                identity = dict(payload)
                identity.pop(identity_field)
                with span("hash", "alpha_json"):
                    # Proved once in the stage: the record's own validator answers this proof.
                    proved = scoped_payload_digest(
                        identity, identity_field, content_hash, digest=canonical_hash
                    )
                    if proved != content_hash:
                        raise AlphaDevelopmentArtifactReadbackError(
                            "Alpha JSON payload hash is invalid"
                        )
            file_identity = (
                str(resolved),
                str(after.st_dev),
                str(after.st_ino),
                str(after.st_size),
                str(after.st_mtime_ns),
                str(after.st_ctime_ns),
                content_hash,
                identity_field,
            )
            return raw, file_identity

        if snapshot is not None:
            return verify()
        return verified_source_value(
            ("alpha-identity-json", str(self.root), category, content_hash, identity_field),
            (target,),
            verify,
            nbytes=lambda value: len(value[0]),
            published_change=lambda: AlphaDevelopmentArtifactReadbackError(
                "Alpha JSON artifact changed during read"
            ),
        )

    def _read_identity_json_with_identity(
        self,
        model: type[_ModelT],
        *,
        category: str,
        content_hash: str,
        identity_field: str,
        copy_mutable: bool = False,
        snapshot: _FileSnapshot | None = None,
    ) -> tuple[_ModelT, tuple[str, ...]]:
        """Reuse complete immutable Python-mode validation of exact verified bytes.

        The original descriptor, canonical content and model checks all run on
        a cold or invalidated read, and the bytes are parsed only then. Mutable
        models and ordinary non-opted reads retain their fresh parsing; the shared
        store's deep immutability check admits only fully immutable results to its
        existing bounded cache, or, with ``copy_mutable``, keeps a mutable one and
        hands each caller its own copy.
        """
        raw, file_identity = self._verified_identity_json(
            uri=self.uri(category, content_hash),
            category=category,
            identity_field=identity_field,
            snapshot=snapshot,
        )

        def verify() -> tuple[_ModelT, tuple[str, ...]]:
            return cast(_ModelT, model.model_validate(json.loads(raw))), file_identity

        if snapshot is not None:
            return verify()
        return verified_request_value(
            (
                "alpha-identity-model-python",
                str(self.root),
                category,
                content_hash,
                model,
                identity_field,
            ),
            verify,
            nbytes=int(file_identity[3]),
            copy_mutable=copy_mutable,
            file_snapshot=file_identity,
        )

    def _read_lifecycle_json(
        self,
        model: type[_ModelT],
        category: str,
        content_hash: str,
        identity_field: str,
    ) -> _LifecycleSource[_ModelT]:
        category = f"current/{category}"
        if _lifecycle_file_memo() is None:
            return _LifecycleSource(
                self._read_identity_json(
                    model,
                    category=category,
                    content_hash=content_hash,
                    identity_field=identity_field,
                )
            )
        # Every read of the file's bytes resolves it and holds it inside the root first (`admit`);
        # a settled stamp the memo holds is answered without a read, so it resolves no path (a
        # resolve per held read cost seconds per research Task).
        path = self._document_path(self.root / category / f"{blake3_filename(content_hash)}.json")

        def read() -> _FileSnapshot:
            try:
                with span("read", "alpha_json"):
                    return FileDigestTrust.read_snapshot(path)
            except FileNotFoundError as error:
                raise FileNotFoundError("Alpha JSON artifact is missing") from error

        def verify(snapshot: _FileSnapshot) -> _ModelT:
            with full_content_proof():
                value, _ = self._read_identity_json_with_identity(
                    model,
                    category=category,
                    content_hash=content_hash,
                    identity_field=identity_field,
                    snapshot=snapshot,
                )
            return value

        return _verified_lifecycle_source(
            (self.root, category, content_hash, identity_field, model),
            path,
            read,
            verify,
            lambda snapshot: tagged_blake3(integrity_blake3(snapshot[0])),
            lambda: self._identity_json_source(category, content_hash),
        )

    def _read_lifecycle_import(self, content_hash: str) -> _LifecycleSource[AlphaEstimatorContent]:
        def verify(payload: bytes | memoryview) -> AlphaEstimatorContent:
            return cast(AlphaEstimatorContent, AlphaEstimatorContent.model_validate_json(payload))

        def read() -> bytes | memoryview:
            with full_content_proof():
                return self._frozen_payload("imported-models", content_hash)

        if _lifecycle_file_memo() is None:
            payload = (
                self._frozen_payload("imported-models", content_hash) if file_trust() else read()
            )
            return _LifecycleSource(verify(payload))

        return _verified_lifecycle_source(
            (self.root, "imported-models", content_hash),
            self._packed_source_path("imported-models", content_hash),
            read,
            verify,
            # The packed reader has already proved its content address.
            lambda _: content_hash,
        )

    def _publish(self, category: str, value: BaseModel, identity_field: str) -> str:
        return str(
            self._publish_identity_json(
                category=f"current/{category}",
                value=value,
                identity_field=identity_field,
            )
        )

    def _read_identity_json(
        self,
        model: type[_ModelT],
        *,
        category: str,
        content_hash: str,
        identity_field: str,
    ) -> _ModelT:
        """One identity-checked JSON artifact, parsed in Python mode.

        `_load_identity_json` still proves the URI, the file, the requested
        identity and the payload hash; this adds the model and the return type.
        A reader states what it expects once, instead of building the URI,
        loading, validating and then casting the result back to the type it
        already named in its own signature.
        """

        value, _ = self._read_identity_json_with_identity(
            model,
            category=category,
            content_hash=content_hash,
            identity_field=identity_field,
        )
        return value

    def _read_identity_json_text(
        self,
        model: type[_ModelT],
        *,
        category: str,
        content_hash: str,
        identity_field: str,
    ) -> _ModelT:
        """The same artifact, parsed by the model's own JSON parser.

        Deliberately not folded into `_read_identity_json`. Python-mode and
        JSON-mode validation are two parsers with two coercion tables, and the
        models that arrive here were written against the JSON one. Merging them
        would be a silent parsing change wearing deduplication as a disguise.
        """

        return cast(
            _ModelT,
            model.model_validate_json(
                json.dumps(
                    self._load_identity_json(
                        uri=self.uri(category, content_hash),
                        category=category,
                        identity_field=identity_field,
                    ),
                    sort_keys=True,
                    separators=(",", ":"),
                )
            ),
        )

    def _load(
        self,
        category: str,
        content_hash: str,
        identity_field: str,
        model: type[_ModelT],
    ) -> _ModelT:
        """A `current/` category artifact, under the name the subclass calls.

        The signature is unchanged -- same order, same positional arguments --
        because `AlphaCurrentArtifactStore` inherits this and calls it for its
        own categories. Only the return type is sharper: it is the model the
        caller handed in, which is what let every caller here stop casting.
        """

        return self._read_identity_json(
            model,
            category=f"current/{category}",
            content_hash=content_hash,
            identity_field=identity_field,
        )

    def publish_campaign_program(self, value: AlphaDevelopmentProgram) -> str:
        return self._publish_identity_json(
            category="development/campaign/programs",
            value=value,
            identity_field="program_hash",
        )

    def load_total_return_target_binding(
        self, content_hash: str
    ) -> WholeUniverseAlphaTargetMethodBinding:
        return self._read_identity_json(
            WholeUniverseAlphaTargetMethodBinding,
            category=TOTAL_RETURN_TARGET_BINDING_CATEGORY,
            content_hash=content_hash,
            identity_field="binding_hash",
        )

    def load_total_return_target_evidence(
        self, content_hash: str
    ) -> TotalReturnAlphaTargetEvidence:
        return self._read_identity_json(
            TotalReturnAlphaTargetEvidence,
            category=TOTAL_RETURN_TARGET_EVIDENCE_CATEGORY,
            content_hash=content_hash,
            identity_field="evidence_hash",
        )

    def load_total_return_target_surface(
        self, evidence_hash: str
    ) -> tuple[TotalReturnAlphaTargetEvidence, pa.Table, pa.Table, pa.Table]:
        """Read a sealed target description and its three aligned value tables."""

        evidence = self.load_total_return_target_evidence(evidence_hash)
        directory = (
            self.root / TOTAL_RETURN_TARGET_SURFACE_CATEGORY / blake3_filename(evidence_hash)
        )
        targets = arrays.read_parquet_file(directory / "targets.parquet")
        dispersion = arrays.read_parquet_file(directory / "dispersion.parquet")
        bounds = arrays.read_parquet_file(directory / "bounds.parquet")
        sessions = len(evidence.formation_sessions)
        listings = len(evidence.ordered_listing_ids)
        shape = (sessions, listings)
        identities = {
            "raw_log_execution_return_identity": total_return_array_identity(
                np.asarray(
                    targets["raw_log_execution_return"].to_numpy(),
                    dtype=np.float64,
                ).reshape(shape)
            ),
            "simple_economic_return_identity": total_return_array_identity(
                np.asarray(targets["simple_economic_return"].to_numpy(), dtype=np.float64).reshape(
                    shape
                )
            ),
            "bounded_log_execution_return_identity": total_return_array_identity(
                np.asarray(
                    targets["bounded_log_execution_return"].to_numpy(), dtype=np.float64
                ).reshape(shape)
            ),
            "universe_centered_return_identity": total_return_array_identity(
                np.asarray(
                    targets["universe_centered_return"].to_numpy(),
                    dtype=np.float64,
                ).reshape(shape)
            ),
            "fit_target_identity": total_return_array_identity(
                np.asarray(targets["fit_target"].to_numpy(), dtype=np.float64).reshape(shape)
            ),
            "cross_sectional_dispersion_identity": total_return_array_identity(
                np.asarray(
                    dispersion["cross_sectional_dispersion"].to_numpy(zero_copy_only=False),
                    dtype=np.float64,
                )
            ),
            "clipping_boundary_identity": str(
                canonical_hash(
                    [
                        (float(left), float(right))
                        for left, right in zip(
                            bounds["lower_bound"].to_pylist(),
                            bounds["upper_bound"].to_pylist(),
                            strict=True,
                        )
                    ]
                )
            ),
            "holding_end_sessions_hash": str(
                canonical_hash(
                    [value.isoformat() for value in targets["holding_end_session"].to_pylist()]
                )
            ),
        }
        if any(getattr(evidence, key) != value for key, value in identities.items()):
            raise AlphaDevelopmentArtifactReadbackError(
                "Total-return target surface identity is invalid"
            )
        return evidence, targets, dispersion, bounds

    def load_total_return_simple_return_lane(
        self, evidence_hash: str
    ) -> tuple[TotalReturnAlphaTargetEvidence, tuple[date, ...], np.ndarray]:
        """Read the Portfolio target lane without opening Feature values.

        The full target reader verifies every diagnostic lane because Alpha
        training consumes them all. Portfolio needs only the exact simple
        execution-return lane and its row/holding axes. Reading those four
        parquet columns through the same evidence owner prevents a
        PORTFOLIO_ONLY route from paying for unrelated target diagnostics,
        while the durable lane identity is still re-derived before return.
        """

        evidence = self.load_total_return_target_evidence(evidence_hash)
        directory = (
            self.root / TOTAL_RETURN_TARGET_SURFACE_CATEGORY / blake3_filename(evidence_hash)
        )
        targets = arrays.read_parquet_file(
            directory / "targets.parquet",
            columns=[
                "formation_session",
                "holding_end_session",
                "listing_id",
                "simple_economic_return",
            ],
        )
        sessions = evidence.formation_sessions
        listings = evidence.ordered_listing_ids
        expected_rows = len(sessions) * len(listings)
        observed_sessions = tuple(targets["formation_session"].to_pylist())
        observed_listings = tuple(str(value) for value in targets["listing_id"].to_pylist())
        expected_sessions = tuple(session for session in sessions for _listing in listings)
        expected_listings = listings * len(sessions)
        if (
            targets.num_rows != expected_rows
            or observed_sessions != expected_sessions
            or observed_listings != expected_listings
        ):
            raise AlphaDevelopmentArtifactReadbackError(
                "total return simple-return row axis changed"
            )
        holding_rows = tuple(targets["holding_end_session"].to_pylist())
        holding_sessions: list[date] = []
        for position in range(len(sessions)):
            start = position * len(listings)
            values = holding_rows[start : start + len(listings)]
            if not values or len(set(values)) != 1:
                raise AlphaDevelopmentArtifactReadbackError("total return holding-end axis changed")
            holding_sessions.append(cast(date, values[0]))
        if canonical_hash([value.isoformat() for value in holding_rows]) != (
            evidence.holding_end_sessions_hash
        ):
            raise AlphaDevelopmentArtifactReadbackError("total return holding-end identity changed")
        simple = np.ascontiguousarray(
            np.asarray(
                targets["simple_economic_return"].to_numpy(zero_copy_only=False),
                dtype=np.float64,
            ).reshape(len(sessions), len(listings))
        )
        if total_return_array_identity(simple) != evidence.simple_economic_return_identity:
            raise AlphaDevelopmentArtifactReadbackError(
                "total return simple-return identity changed"
            )
        simple.setflags(write=False)
        return evidence, tuple(holding_sessions), simple

    def load_score_aggregation_program(self, content_hash: str) -> AlphaScoreAggregationProgram:
        return self._read_identity_json(
            AlphaScoreAggregationProgram,
            category=ALPHA_SCORE_AGGREGATION_PROGRAM_CATEGORY,
            content_hash=content_hash,
            identity_field="program_hash",
        )

    def load_score_aggregation_evidence(self, content_hash: str) -> AlphaScoreAggregationEvidence:
        return self._read_identity_json(
            AlphaScoreAggregationEvidence,
            category=ALPHA_SCORE_AGGREGATION_EVIDENCE_CATEGORY,
            content_hash=content_hash,
            identity_field="evidence_hash",
        )

    def load_score_aggregation_surface(
        self, content_hash: str
    ) -> tuple[AlphaScoreAggregationSurface, tuple[str, ...], np.ndarray]:
        """Read and verify the aggregation's row axis and scores."""
        surface = self._read_identity_json(
            AlphaScoreAggregationSurface,
            category=ALPHA_SCORE_AGGREGATION_SURFACE_CATEGORY,
            content_hash=content_hash,
            identity_field="surface_hash",
        )
        table = arrays.parquet_table(
            self._score_body(
                content_hash,
                ALPHA_SCORE_AGGREGATION_SURFACE_CATEGORY,
                "Alpha score aggregation surface",
            )
        )
        if table.column_names != ["row_id", "aggregated_score"]:
            raise AlphaDevelopmentArtifactReadbackError(
                "Alpha score aggregation surface schema is invalid"
            )
        row_ids = tuple(str(value) for value in table["row_id"].to_pylist())
        values = np.ascontiguousarray(table["aggregated_score"].to_numpy(), dtype=np.float64)
        sessions = tuple(date.fromisoformat(value.split("|", 1)[0]) for value in row_ids)
        listings = tuple(value.split("|", 1)[1] for value in row_ids)
        if (
            len(row_ids) != surface.row_count
            or row_axis_hash(sessions, listings) != surface.row_axis_hash
            or score_value_hash(values) != surface.aggregated_score_value_hash
        ):
            raise AlphaDevelopmentArtifactReadbackError(
                "Alpha score aggregation surface identity is invalid"
            )
        values.setflags(write=False)
        return surface, row_ids, values

    def publish_campaign_trial_evidence(self, value: AlphaDevelopmentTrialEvidence) -> str:
        return self._publish_identity_json(
            category="development/campaign/trial-evidence",
            value=value,
            identity_field="evidence_hash",
        )

    def publish_campaign_prediction_surface(
        self,
        *,
        evidence: AlphaDevelopmentTrialEvidence,
        surface: AlphaCampaignPredictionSurface,
    ) -> str:
        """Keep a campaign prediction under its evidence's semantic identity."""
        from .campaign_execution import (  # lazy: not at start
            alpha_campaign_prediction_artifact_hash,
        )

        if surface.trial_evidence_hash != evidence.evidence_hash:
            raise ValueError("ALPHA_CAMPAIGN_PREDICTION_EVIDENCE_MISMATCH")
        values = np.asarray(surface.predictions, dtype=np.float64)
        value_hash = alpha_model_array_content_hash(values)
        row_axis_hash = str(canonical_hash(surface.validation_row_ids))
        artifact_hash = alpha_campaign_prediction_artifact_hash(
            program_hash=evidence.program_hash,
            horizon_sessions=evidence.horizon_sessions,
            trial_hash=evidence.trial_hash,
            fold_index=evidence.fold_index,
            prediction_value_hash=value_hash,
            validation_row_axis_hash=row_axis_hash,
        )
        if (
            value_hash != evidence.prediction_value_hash
            or row_axis_hash != evidence.validation_row_axis_hash
            or artifact_hash != evidence.prediction_artifact_hash
            or artifact_hash != surface.artifact_hash
        ):
            raise ValueError("ALPHA_CAMPAIGN_PREDICTION_IDENTITY_MISMATCH")
        row_ids = pa.array(surface.validation_row_ids, type=pa.string())
        if row_ids.null_count:
            raise ValueError("ALPHA_CAMPAIGN_PREDICTION_IDENTITY_MISMATCH")
        table = pa.table({"row_id": row_ids, "prediction": pa.array(values, type=pa.float64())})

        written: str | None = None

        def accept_write(digest: str) -> None:
            nonlocal written
            written = digest

        kept = history.keep_alpha_part(
            artifact_hash,
            "development/campaign/prediction-surfaces",
            history.parquet_body(table),
            when_written=accept_write,
        )
        if written != kept:
            self.load_campaign_prediction_surface(evidence=evidence)
        return self.uri("development/campaign/prediction-surfaces", artifact_hash)

    def load_campaign_prediction_surface(
        self, *, evidence: AlphaDevelopmentTrialEvidence
    ) -> tuple[tuple[str, ...], np.ndarray]:
        """Read the prediction surface bound to the trial's evidence."""
        from .campaign_execution import (  # lazy: not at start
            alpha_campaign_prediction_artifact_hash,
        )

        with span("serialize", "alpha_prediction_readback"):
            table = arrays.parquet_table(
                self._score_body(
                    evidence.prediction_artifact_hash,
                    "development/campaign/prediction-surfaces",
                    "Alpha campaign prediction surface",
                )
            )
        if table.column_names != ["row_id", "prediction"]:
            raise AlphaDevelopmentArtifactReadbackError(
                "Alpha campaign prediction surface schema is invalid"
            )
        row_ids = tuple(str(value) for value in table["row_id"].to_pylist())
        values = np.asarray(table["prediction"].to_numpy(), dtype=np.float64)
        row_axis_hash = str(canonical_hash(row_ids))
        value_hash = alpha_model_array_content_hash(values)
        artifact_hash = alpha_campaign_prediction_artifact_hash(
            program_hash=evidence.program_hash,
            horizon_sessions=evidence.horizon_sessions,
            trial_hash=evidence.trial_hash,
            fold_index=evidence.fold_index,
            prediction_value_hash=value_hash,
            validation_row_axis_hash=row_axis_hash,
        )
        if (
            row_axis_hash != evidence.validation_row_axis_hash
            or value_hash != evidence.prediction_value_hash
            or artifact_hash != evidence.prediction_artifact_hash
        ):
            raise AlphaDevelopmentArtifactReadbackError(
                "Alpha campaign prediction surface identity is invalid"
            )
        values.setflags(write=False)
        return row_ids, values

    def publish_campaign_method_evidence(self, value: AlphaDevelopmentMethodEvidence) -> str:
        return self._publish_identity_json(
            category="development/campaign/method-evidence",
            value=value,
            identity_field="evidence_hash",
        )

    def publish_campaign_inner_selection_record(self, value: AlphaInnerSelectionRecord) -> str:
        return self._publish_identity_json(
            category="development/campaign/inner-selection-records",
            value=value,
            identity_field="record_hash",
        )

    def load_campaign_inner_selection_record(self, content_hash: str) -> AlphaInnerSelectionRecord:
        """Read one campaign inner-selection record by its content hash."""
        from .campaign_evidence import AlphaInnerSelectionRecord  # lazy: not at start

        return self._read_identity_json_text(
            AlphaInnerSelectionRecord,
            category="development/campaign/inner-selection-records",
            content_hash=content_hash,
            identity_field="record_hash",
        )

    def load_campaign_dossier(self, content_hash: str) -> AlphaDevelopmentDecisionDossier:
        """Read one campaign decision dossier and prove the program it names."""
        from .campaign_evidence import AlphaDevelopmentDecisionDossier  # lazy: not at start

        dossier = self._read_identity_json_text(
            AlphaDevelopmentDecisionDossier,
            category="development/campaign/dossiers",
            content_hash=content_hash,
            identity_field="dossier_hash",
        )
        self._load_identity_json(
            uri=self.uri("development/campaign/programs", dossier.program.program_hash),
            category="development/campaign/programs",
            identity_field="program_hash",
        )
        for record in dossier.inner_selection_records:
            self._load_identity_json(
                uri=self.uri("development/campaign/inner-selection-records", record.record_hash),
                category="development/campaign/inner-selection-records",
                identity_field="record_hash",
            )
        for child in dossier.trial_evidence:
            self._load_identity_json(
                uri=self.uri("development/campaign/trial-evidence", child.evidence_hash),
                category="development/campaign/trial-evidence",
                identity_field="evidence_hash",
            )
            self.load_campaign_prediction_surface(evidence=child)
        for child in dossier.method_evidence:
            self._load_identity_json(
                uri=self.uri("development/campaign/method-evidence", child.evidence_hash),
                category="development/campaign/method-evidence",
                identity_field="evidence_hash",
            )
        for forecast_hash in dossier.scale_forecast_hashes:
            self.load_canonical_dispersion_forecast(forecast_hash)
        return dossier

    def publish_simple_signed_score(self, value: SimpleSignedScoreBinding) -> str:
        """Publish one simple signed score binding into this same store.

        A method here rather than a second store. The score is Alpha-owned
        evidence with the same content-addressed, write-once, atomic discipline
        as everything else in this file, and a parallel store would be a second
        artifact runtime for one document family.
        """

        return self._publish_identity_json(
            category=SIMPLE_SCORE_CATEGORY,
            value=value,
            identity_field="binding_hash",
        )

    def load_simple_signed_score(self, content_hash: str) -> SimpleSignedScoreBinding:
        return self._read_identity_json(
            SimpleSignedScoreBinding,
            category=SIMPLE_SCORE_CATEGORY,
            content_hash=content_hash,
            identity_field="binding_hash",
        )

    def load_fixed_alpha_row_axis_receipt(self, content_hash: str) -> FixedAlphaRowAxisReceipt:
        """Read one exact Alpha-owned historical row-axis successor."""

        return self._read_identity_json(
            FixedAlphaRowAxisReceipt,
            category=FIXED_ALPHA_ROW_AXIS_RECEIPT_CATEGORY,
            content_hash=content_hash,
            identity_field="receipt_hash",
        )

    def load_fixed_alpha_row_axis_lane(self, content_hash: str) -> bytes | memoryview:
        """Read one exact packed listing-position lane by content hash."""

        try:
            return self._load_lane(
                category=FIXED_ALPHA_ROW_AXIS_LANE_CATEGORY, content_hash=content_hash
            )
        except ContentAddressedStoreError as error:
            if str(error).partition(":")[0] == "content_store.artifact_missing":
                raise
            raise AlphaDevelopmentArtifactReadbackError(
                "alpha_research.fixed_alpha_row_axis_lane_hash_invalid"
            ) from error

    def publish_panel_score_authority_group(
        self,
        *,
        row_axis_receipt: FixedAlphaRowAxisReceipt,
        row_axis_lane_payloads: tuple[bytes, ...],
        simple_score_binding: SimpleSignedScoreBinding,
        simple_score_values: npt.NDArray[np.float64],
        readiness_receipt: PanelScoreFormationReadinessReceipt,
    ) -> tuple[str, str, str, str]:
        """Publish one internally consistent Alpha successor authority group."""

        formation_sessions = tuple(
            session for fold in row_axis_receipt.folds for session in fold.validation_sessions
        )
        if (
            len(row_axis_lane_payloads) != len(row_axis_receipt.folds)
            or simple_score_binding.ordered_formation_sessions != tuple(sorted(formation_sessions))
            or simple_score_binding.ordered_listing_ids != row_axis_receipt.ordered_listing_ids
            or readiness_receipt.program_hash != row_axis_receipt.program_hash
            or readiness_receipt.formation_count != len(formation_sessions)
            or readiness_receipt.formation_axis_hash
            != canonical_hash([value.isoformat() for value in sorted(formation_sessions)])
        ):
            raise ValueError("alpha_research.panel_score_authority_group_invalid")
        for fold, payload in zip(row_axis_receipt.folds, row_axis_lane_payloads, strict=True):
            dtype = np.dtype(fold.listing_position_dtype)
            if len(payload) != fold.row_count * dtype.itemsize:
                raise ValueError("alpha_research.fixed_alpha_row_axis_lane_invalid")
            self._publish_lane(
                category=FIXED_ALPHA_ROW_AXIS_LANE_CATEGORY,
                columns={"listing_position": np.frombuffer(payload, dtype=dtype)},
                expected_hash=fold.listing_position_lane_hash,
            )
        self._publish_identity_json(
            category=FIXED_ALPHA_ROW_AXIS_RECEIPT_CATEGORY,
            value=row_axis_receipt,
            identity_field="receipt_hash",
        )

        values = np.ascontiguousarray(simple_score_values, dtype="<f8")
        expected_shape = (
            len(simple_score_binding.ordered_formation_sessions),
            len(simple_score_binding.ordered_listing_ids),
        )
        if (
            values.shape != expected_shape
            or not np.isfinite(values).all()
            or score_values_identity(values) != simple_score_binding.values_identity
        ):
            raise ValueError("Alpha simple-score values do not match their binding")
        payload_hash = self._publish_lane(
            category=SIMPLE_SCORE_VALUE_PAYLOAD_CATEGORY, columns={"score": values}
        )
        self._publish_identity_json(
            category=SIMPLE_SCORE_VALUE_BINDING_CATEGORY,
            value=simple_score_binding,
            identity_field="binding_hash",
        )
        value_artifact = SimpleSignedScoreValueArtifact.create(
            binding_hash=simple_score_binding.binding_hash,
            values_identity=simple_score_binding.values_identity,
            payload_hash=payload_hash,
            dtype="<f8",
            shape=expected_shape,
        )
        self._publish_identity_json(
            category=SIMPLE_SCORE_VALUE_ARTIFACT_CATEGORY,
            value=value_artifact,
            identity_field="artifact_hash",
        )
        self._publish_identity_json(
            category=PANEL_SCORE_READINESS_RECEIPT_CATEGORY,
            value=readiness_receipt,
            identity_field="receipt_hash",
        )
        handles = (
            row_axis_receipt.receipt_hash,
            simple_score_binding.binding_hash,
            value_artifact.artifact_hash,
            readiness_receipt.receipt_hash,
        )
        loaded_binding, _loaded_artifact, loaded_values = self.load_simple_signed_score_values(
            artifact_hash=handles[2], binding_hash=handles[1]
        )
        if (
            self.load_fixed_alpha_row_axis_receipt(handles[0]) != row_axis_receipt
            or self.load_panel_score_formation_readiness(handles[3]) != readiness_receipt
            or loaded_binding != simple_score_binding
            or not np.array_equal(loaded_values, values)
        ):
            raise ValueError("alpha_research.panel_score_successor_readback_failed")
        return handles

    def publish_panel_score_successor_authority(
        self,
        *,
        program_hash: str,
        source: AlphaPanelSourceIdentity,
        feature_column_count: int,
        folds: tuple[
            tuple[
                int,
                tuple[date, ...],
                tuple[str, ...],
                PanelScoreSurfaceArtifact,
                PanelScoreSurfaceArtifact,
            ],
            ...,
        ],
        historical_artifacts: tuple[PanelScoreSurfaceArtifact, ...],
        simple_score_materializer: Callable[
            [tuple[date, ...], tuple[str, ...]],
            tuple[SimpleSignedScoreBinding, npt.NDArray[np.float64]],
        ],
    ) -> tuple[str, str, str, str, str, float]:
        """Prove parity and publish all Alpha children before the caller's root marker."""

        if len(folds) != 5 or feature_column_count != SEALED_PANEL_ALPHA_FEATURE_COLUMN_COUNT:
            raise ValueError("alpha_research.fixed_alpha_successor_parity_failed")
        historical = {
            value.fold_index: value
            for value in historical_artifacts
            if value.model_recipe_id == SEALED_PANEL_ALPHA_MODEL_RECIPE_ID
            and value.producer_spec_id is None
        }
        identities = tuple(
            PanelScoreFoldIdentity.create(
                fold_index=fold_index,
                artifact_hash=fixed.artifact_hash,
                source_surface_hash=fixed.source_surface_hash,
                validation_session_count=len(tuple(dict.fromkeys(row_sessions))),
                validation_session_axis_hash=str(
                    canonical_hash([value.isoformat() for value in dict.fromkeys(row_sessions)])
                ),
                row_count=fixed.row_count,
                row_axis_hash=fixed.row_axis_hash,
                score_value_hash=fixed.score_lane_hash,
            )
            for fold_index, row_sessions, _row_listings, fixed, _control in folds
        )
        if any(
            historical.get(identity.fold_index) is None
            or historical[identity.fold_index].row_count != identity.row_count
            or historical[identity.fold_index].row_axis_hash != identity.row_axis_hash
            or historical[identity.fold_index].score_lane_hash != identity.score_value_hash
            for identity in identities
        ):
            raise ValueError("alpha_research.fixed_alpha_successor_parity_failed")
        formation_sessions = tuple(
            sorted(
                {session for _index, rows, _listings, _fixed, _control in folds for session in rows}
            )
        )
        ordered_listings = tuple(
            sorted(
                {
                    listing
                    for _index, _rows, listings, _fixed, _control in folds
                    for listing in listings
                }
            )
        )
        if (
            len(formation_sessions) != SEALED_PANEL_ALPHA_DECISION_SESSION_COUNT
            or len(ordered_listings) > np.iinfo(np.uint16).max
        ):
            raise ValueError("alpha_research.fixed_alpha_successor_axis_invalid")
        listing_at = {value: index for index, value in enumerate(ordered_listings)}
        row_folds: list[FixedAlphaFoldRowAxis] = []
        lane_payloads: list[bytes] = []
        for (fold_index, row_sessions, row_listings, fixed, control), identity in zip(
            folds, identities, strict=True
        ):
            sessions = tuple(dict.fromkeys(row_sessions))
            counts = Counter(row_sessions)
            if (
                tuple(session for session in sessions for _ in range(counts[session]))
                != row_sessions
                or fixed.row_axis_hash != control.row_axis_hash
            ):
                raise ValueError("alpha_research.fixed_alpha_successor_axis_invalid")
            payload = np.asarray(
                [listing_at[value] for value in row_listings], dtype="<u2"
            ).tobytes(order="C")
            lane_payloads.append(payload)
            row_folds.append(
                FixedAlphaFoldRowAxis(
                    fold_index=fold_index,
                    validation_sessions=sessions,
                    row_count_by_session=tuple(counts[value] for value in sessions),
                    listing_position_lane_hash=tagged_blake3(integrity_blake3(payload)),
                    row_count=identity.row_count,
                    row_axis_hash=identity.row_axis_hash,
                    fixed_score_artifact_hash=fixed.artifact_hash,
                    fixed_score_value_hash=fixed.score_lane_hash,
                    control_score_artifact_hash=control.artifact_hash,
                    control_score_value_hash=control.score_lane_hash,
                )
            )
        row_axis_receipt = FixedAlphaRowAxisReceipt.create(
            program_hash=program_hash,
            source_resolution_hash=source.source_resolution_hash,
            panel_snapshot_hash=source.panel_snapshot_hash,
            fixed_model_recipe_id=SEALED_PANEL_ALPHA_MODEL_RECIPE_ID,
            fixed_feature_view_id=SEALED_PANEL_ALPHA_VIEW_ID,
            ordered_listing_ids=ordered_listings,
            listing_axis_hash=str(canonical_hash(list(ordered_listings))),
            folds=tuple(row_folds),
        )
        simple_started = perf_counter()
        simple_score_binding, simple_score_values = simple_score_materializer(
            formation_sessions, ordered_listings
        )
        simple_seconds = perf_counter() - simple_started
        score_surface = panel_score_surface_hash(identities)
        readiness_receipt = PanelScoreFormationReadinessReceipt.create(
            program_hash=program_hash,
            source_identity_hash=source.identity_hash,
            score_surface_hash=score_surface,
            formation_count=len(formation_sessions),
            formation_axis_hash=str(
                canonical_hash([value.isoformat() for value in formation_sessions])
            ),
            observed_through=AnchoredInstantPolicy.exchange_event(
                offset_sessions=0,
                event="OFFICIAL_CLOSE",
                policy_id="SCORE_OBSERVATION_SESSION_CLOSE",
            ),
            source_available=AnchoredInstantPolicy.create(
                policy_id=source.governing_availability_policy_id,
                basis="INSTALLED_SOURCE_AVAILABILITY_POLICY",
                anchor=SessionAnchor(offset_sessions=0, event="OFFICIAL_CLOSE"),
                minutes_after_anchor=0,
                rationale=(
                    "installed source availability policy "
                    f"{source.governing_availability_policy_id}, 0 sessions after the "
                    "observation session close"
                ),
            ),
            derived_ready=resolve_panel_score_readiness_policy(PANEL_SCORE_READINESS_POLICY),
        )
        handles = self.publish_panel_score_authority_group(
            row_axis_receipt=row_axis_receipt,
            row_axis_lane_payloads=tuple(lane_payloads),
            simple_score_binding=simple_score_binding,
            simple_score_values=simple_score_values,
            readiness_receipt=readiness_receipt,
        )
        return (score_surface, *handles, simple_seconds)

    def load_panel_score_formation_readiness(
        self,
        content_hash: str,
        *,
        program_hash: str | None = None,
        score_surface_hash: str | None = None,
        formation_sessions: tuple[date, ...] | None = None,
    ) -> PanelScoreFormationReadinessReceipt:
        receipt = self._read_identity_json(
            PanelScoreFormationReadinessReceipt,
            category=PANEL_SCORE_READINESS_RECEIPT_CATEGORY,
            content_hash=content_hash,
            identity_field="receipt_hash",
        )
        expected = (program_hash, score_surface_hash, formation_sessions)
        if any(value is None for value in expected) != all(value is None for value in expected):
            raise AlphaDevelopmentArtifactReadbackError(
                "alpha_research.panel_score_readiness_expectation_incomplete"
            )
        if program_hash is not None and (
            receipt.program_hash != program_hash
            or receipt.score_surface_hash != score_surface_hash
            or receipt.formation_count != len(cast(tuple[date, ...], formation_sessions))
            or receipt.formation_axis_hash
            != canonical_hash(
                [value.isoformat() for value in cast(tuple[date, ...], formation_sessions)]
            )
        ):
            raise AlphaDevelopmentArtifactReadbackError(
                "alpha_research.panel_score_formation_readiness_unverified"
            )
        return receipt

    def load_simple_signed_score_values(
        self,
        *,
        artifact_hash: str,
        binding_hash: str,
    ) -> tuple[
        SimpleSignedScoreBinding,
        SimpleSignedScoreValueArtifact,
        npt.NDArray[np.float64],
    ]:
        """Load one exact value artifact without opening its source Panel."""

        try:
            artifact = self._read_identity_json(
                SimpleSignedScoreValueArtifact,
                category=SIMPLE_SCORE_VALUE_ARTIFACT_CATEGORY,
                content_hash=artifact_hash,
                identity_field="artifact_hash",
            )
            binding = self._read_identity_json(
                SimpleSignedScoreBinding,
                category=SIMPLE_SCORE_VALUE_BINDING_CATEGORY,
                content_hash=binding_hash,
                identity_field="binding_hash",
            )
            if artifact.binding_hash != binding_hash:
                raise ValueError("binding identity mismatch")
            expected_shape = (
                len(binding.ordered_formation_sessions),
                len(binding.ordered_listing_ids),
            )
            if (
                artifact.shape != expected_shape
                or artifact.values_identity != binding.values_identity
            ):
                raise ValueError("value artifact axis or binding mismatch")
            payload = self._load_lane(
                category=SIMPLE_SCORE_VALUE_PAYLOAD_CATEGORY, content_hash=artifact.payload_hash
            )
            dtype = np.dtype(artifact.dtype)  # the store proves the payload's digest at the edges
            if len(payload) != int(np.prod(artifact.shape, dtype=np.int64)) * dtype.itemsize:
                raise ValueError("value artifact payload mismatch")
            values: npt.NDArray[np.float64] = np.frombuffer(payload, dtype=dtype).reshape(
                artifact.shape
            )
            if not np.isfinite(values).all() or (
                full_proof() and score_values_identity(values) != artifact.values_identity
            ):  # the values' digest is proved with the payload's, at the edges (EV2)
                raise ValueError("value artifact numerical identity mismatch")
            values.setflags(write=False)
            return binding, artifact, values
        except Exception as error:
            if isinstance(error, AlphaDevelopmentArtifactReadbackError):
                raise
            raise AlphaDevelopmentArtifactReadbackError(
                "alpha_research.simple_signal_value_artifact_readback_failed"
            ) from error

    def load_simple_signed_score_metadata(
        self,
        *,
        artifact_hash: str,
        binding_hash: str,
    ) -> tuple[SimpleSignedScoreBinding, SimpleSignedScoreValueArtifact, int]:
        """Reopen one exact value handle without constructing its score matrix."""

        try:
            artifact = self._read_identity_json(
                SimpleSignedScoreValueArtifact,
                category=SIMPLE_SCORE_VALUE_ARTIFACT_CATEGORY,
                content_hash=artifact_hash,
                identity_field="artifact_hash",
            )
            binding = self._read_identity_json(
                SimpleSignedScoreBinding,
                category=SIMPLE_SCORE_VALUE_BINDING_CATEGORY,
                content_hash=binding_hash,
                identity_field="binding_hash",
            )
            payload = self._load_lane(
                category=SIMPLE_SCORE_VALUE_PAYLOAD_CATEGORY, content_hash=artifact.payload_hash
            )
            expected_shape = (
                len(binding.ordered_formation_sessions),
                len(binding.ordered_listing_ids),
            )
            expected_bytes = (
                int(np.prod(artifact.shape, dtype=np.int64)) * np.dtype(artifact.dtype).itemsize
            )
            if (
                artifact.binding_hash != binding_hash
                or artifact.shape != expected_shape
                or artifact.values_identity != binding.values_identity
                or len(payload) != expected_bytes  # its digest is the store's to prove (EV2)
            ):
                raise ValueError("value artifact metadata mismatch")
            return binding, artifact, len(payload)
        except Exception as error:
            if isinstance(error, AlphaDevelopmentArtifactReadbackError):
                raise
            raise AlphaDevelopmentArtifactReadbackError(
                "alpha_research.simple_signal_value_artifact_readback_failed"
            ) from error

    def load_campaign_decision(self, content_hash: str) -> AlphaCampaignDecisionReceipt:
        """Read one campaign decision receipt by its content hash."""
        from .campaign_evidence import AlphaCampaignDecisionReceipt  # lazy: not at start

        return self._read_identity_json_text(
            AlphaCampaignDecisionReceipt,
            category="development/campaign/decisions",
            content_hash=content_hash,
            identity_field="receipt_hash",
        )

    def load_campaign_replay(self, content_hash: str) -> AlphaRecursiveReplayReceipt:
        """Read one recursive replay receipt by its content hash."""
        from .campaign_evidence import AlphaRecursiveReplayReceipt  # lazy: not at start

        return self._read_identity_json_text(
            AlphaRecursiveReplayReceipt,
            category="development/campaign/replays",
            content_hash=content_hash,
            identity_field="replay_hash",
        )

    def _model_fit_sidecar_path(self, operation_binding_hash: str) -> Path:
        return self._path("current/model-fit-sidecar-by-operation", operation_binding_hash, "json")

    def has_model_fit_sidecar(self, operation_binding_hash: str) -> bool:
        """Whether evidence for this operation is already present."""
        return self._model_fit_sidecar_path(operation_binding_hash).exists()

    def publish_model_fit_sidecar(
        self,
        *,
        operation_binding_hash: str,
        estimator_content: AlphaEstimatorContent,
        fit_provenance: AlphaFitProvenanceReceipt,
    ) -> AlphaModelFitSidecar:
        """Publish additive model evidence without changing frozen state identities."""

        if fit_provenance.estimator_content_hash != estimator_content.content_hash:
            raise ValueError("ALPHA_MODEL_FIT_SIDECAR_CONTENT_MISMATCH")
        self._publish("model-estimator-content", estimator_content, "content_hash")
        self._publish("model-fit-provenance", fit_provenance, "provenance_hash")
        sidecar = AlphaModelFitSidecar.create(
            operation_binding_hash=operation_binding_hash,
            estimator_content_hash=estimator_content.content_hash,
            fit_provenance_hash=fit_provenance.provenance_hash,
        )
        self._publish("model-fit-sidecars", sidecar, "sidecar_hash")
        pointer = self._model_fit_sidecar_path(operation_binding_hash)
        payload = sidecar.model_dump(mode="json")
        if pointer.is_file():
            existing = json.loads(pointer.read_text(encoding="utf-8"))
            if existing != payload:
                raise AlphaDevelopmentArtifactReadbackError(
                    "model fit operation has divergent sidecar evidence"
                )
        else:
            self._write_document(pointer, self._json_bytes(payload))
        return sidecar

    def load_model_fit_sidecar(
        self,
        operation_binding_hash: str,
        *,
        copy_estimator: bool = True,
    ) -> tuple[AlphaModelFitSidecar, AlphaEstimatorContent, AlphaFitProvenanceReceipt]:
        """Verify the fit evidence. Callers borrowing the estimator must leave it unchanged."""
        sidecar, estimator, provenance, _ = self._read_model_fit_sidecar(operation_binding_hash)
        if copy_estimator and _lifecycle_file_memo() is not None:
            estimator = copy.deepcopy(estimator)
        return sidecar, estimator, provenance

    def _read_model_fit_sidecar(
        self,
        operation_binding_hash: str,
    ) -> tuple[
        AlphaModelFitSidecar, AlphaEstimatorContent, AlphaFitProvenanceReceipt, tuple[object, ...]
    ]:
        pointer = self._model_fit_sidecar_path(operation_binding_hash)
        key = (self.root, operation_binding_hash)

        def parse(raw: str | bytes) -> AlphaModelFitSidecar:
            payload = json.loads(raw)
            sidecar = cast(AlphaModelFitSidecar, AlphaModelFitSidecar.model_validate(payload))
            if sidecar.operation_binding_hash != operation_binding_hash:
                raise AlphaDevelopmentArtifactReadbackError("model fit sidecar operation changed")
            return sidecar

        def snapshot() -> _FileSnapshot:
            if not pointer.is_file():
                raise AlphaDevelopmentArtifactReadbackError("model fit sidecar is unavailable")
            return FileDigestTrust.read_snapshot(pointer)

        def verify(raw: _FileSnapshot) -> AlphaModelFitSidecar:
            payload, before, after = raw
            if len(payload) != before.st_size or (
                before.st_dev,
                before.st_ino,
                before.st_size,
                before.st_mtime_ns,
                before.st_ctime_ns,
            ) != (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns):
                raise AlphaDevelopmentArtifactReadbackError("model fit sidecar changed during read")
            return parse(payload.decode("utf-8"))

        if _lifecycle_file_memo() is None:
            if not pointer.is_file():
                raise AlphaDevelopmentArtifactReadbackError("model fit sidecar is unavailable")
            bound = _LifecycleSource(parse(pointer.read_text(encoding="utf-8")))
        else:
            bound = _verified_lifecycle_source(
                ("fit-pointer", *key),
                pointer,
                snapshot,
                verify,
                lambda raw: tagged_blake3(integrity_blake3(raw[0])),
            )
        sidecar = bound.value
        estimator = self._read_lifecycle_json(
            AlphaEstimatorContent,
            "model-estimator-content",
            sidecar.estimator_content_hash,
            "content_hash",
        )
        provenance = self._read_lifecycle_json(
            AlphaFitProvenanceReceipt,
            "model-fit-provenance",
            sidecar.fit_provenance_hash,
            "provenance_hash",
        )
        proofs = bound.proof, estimator.proof, provenance.proof
        verify_lifecycle_binding(
            ("fit-sidecar", *key, sidecar.sidecar_hash),
            proofs,
            lambda: self._verify_model_fit_sidecar(estimator.value, provenance.value),
        )
        return sidecar, estimator.value, provenance.value, proofs

    @spanned("verify", "model_fit_sidecar")
    def _verify_model_fit_sidecar(
        self,
        estimator: AlphaEstimatorContent,
        provenance: AlphaFitProvenanceReceipt,
    ) -> None:
        if provenance.estimator_content_hash != estimator.content_hash:
            raise AlphaDevelopmentArtifactReadbackError("model fit sidecar content changed")

    def publish_surface(self, value: AlphaDevelopmentSurfaceManifest) -> str:
        return self._publish("development-surfaces", value, "surface_hash")

    def load_surface_binding(self, value: str) -> AlphaDevelopmentSurfaceBinding:
        return self._load(
            "development-surface-bindings",
            value,
            "binding_hash",
            AlphaDevelopmentSurfaceBinding,
        )

    def load_current_refit_diagnostic(self, value: str) -> AlphaCurrentRefitDiagnosticReport:
        return self._load(
            "current-refit-diagnostics",
            value,
            "report_hash",
            AlphaCurrentRefitDiagnosticReport,
        )

    def current_refit_diagnostics(self) -> tuple[AlphaCurrentRefitDiagnosticReport, ...]:
        """Read the small content-addressed diagnostic inventory in canonical order."""

        root = self.root / "current" / "current-refit-diagnostics"
        if not root.is_dir():
            return ()
        return tuple(
            self.load_current_refit_diagnostic(_artifact_file_identity(path))
            for path in sorted(root.glob("*.json"), key=lambda value: value.name)
        )

    def load_surface(self, value: str) -> AlphaDevelopmentSurfaceManifest:
        return self._load(
            "development-surfaces",
            value,
            "surface_hash",
            AlphaDevelopmentSurfaceManifest,
        )

    def publish_validation_chunk(
        self,
        table: pa.Table,
        *,
        request_hash: str,
        development_surface_hash: str,
        fold_index: int,
        fold_commitment_hash: str,
    ) -> AlphaDevelopmentValidationChunkRef:
        identity = {
            "request_hash": request_hash,
            "development_surface_hash": development_surface_hash,
            "fold_index": fold_index,
            "fold_commitment_hash": fold_commitment_hash,
        }
        columns = tuple(table.schema.names)
        if columns not in (
            self._DEVELOPMENT_VALIDATION_COLUMNS,
            self._DEVELOPMENT_ECONOMIC_VALIDATION_COLUMNS,
        ):
            raise ValueError("AlphaDevelopmentValidationChunk schema is invalid")
        return cast(
            AlphaDevelopmentValidationChunkRef,
            self._publish_development_chunk(
                table=table,
                columns=columns,
                category="development-validation-chunks",
                kind="AlphaDevelopmentValidationChunk",
                identity=identity,
                model=AlphaDevelopmentValidationChunkRef,
            ),
        )

    def resolve_validation_chunk(
        self, value: AlphaDevelopmentValidationChunkRef, *, catalog_rows: pa.Table | None = None
    ) -> pa.Table:
        """Verify the exact validation rows named by the fold."""
        if (
            catalog_rows is None
            and self._development_chunks is None
            and self.catalog_development_reads()
        ):
            catalog_rows = history.read_alpha_development_chunks((value.content_hash,))[
                value.content_hash
            ]
        body = None
        if catalog_rows is None:
            body = self._development_chunk_body(
                "development-validation-chunks",
                value.content_hash,
                "AlphaDevelopmentValidationChunk",
            )
            columns = tuple(body[1].schema.names)
        else:
            columns = tuple(catalog_rows.schema.names)
        if columns not in (
            self._DEVELOPMENT_VALIDATION_COLUMNS,
            self._DEVELOPMENT_ECONOMIC_VALIDATION_COLUMNS,
        ):
            raise AlphaDevelopmentArtifactReadbackError(
                "AlphaDevelopmentValidationChunk schema changed"
            )
        return self._resolve_development_chunk(
            reference=value,
            columns=columns,
            category="development-validation-chunks",
            kind="AlphaDevelopmentValidationChunk",
            catalog_rows=catalog_rows,
            body=body,
            identity={
                "request_hash": value.request_hash,
                "development_surface_hash": value.development_surface_hash,
                "fold_index": value.fold_index,
                "fold_commitment_hash": value.fold_commitment_hash,
            },
        )

    def publish_fold_surface(self, value: AlphaDevelopmentFoldSurface) -> str:
        return self._publish("development-fold-surfaces", value, "surface_fold_hash")

    def load_fold_surface(self, value: str) -> AlphaDevelopmentFoldSurface:
        return self.read_fold_surface(value)[0]

    def read_fold_surface(self, value: str) -> tuple[AlphaDevelopmentFoldSurface, pa.Table]:
        """The fold surface with its validation chunk, resolved once for both.

        Loading the surface proves its chunk; a caller that goes on to read the
        chunk's rows takes them from this same resolution rather than proving
        the chunk a second time.
        """

        result = self._fold_surface_reference(value)
        return result, self.resolve_validation_chunk(result.validation_chunk)

    def _fold_surface_reference(self, value: str) -> AlphaDevelopmentFoldSurface:
        return self._load(
            "development-fold-surfaces",
            value,
            "surface_fold_hash",
            AlphaDevelopmentFoldSurface,
        )

    def publish_candidate_score_chunk(
        self,
        table: pa.Table,
        *,
        request_hash: str,
        development_surface_hash: str,
        candidate_id: str,
        candidate_card_hash: str,
        fold_index: int,
        fold_commitment_hash: str,
    ) -> AlphaCandidateDevelopmentScoreChunkRef:
        identity = {
            "request_hash": request_hash,
            "development_surface_hash": development_surface_hash,
            "candidate_id": candidate_id,
            "candidate_card_hash": candidate_card_hash,
            "fold_index": fold_index,
            "fold_commitment_hash": fold_commitment_hash,
        }
        return cast(
            AlphaCandidateDevelopmentScoreChunkRef,
            self._publish_development_chunk(
                table=table,
                columns=self._DEVELOPMENT_SCORE_COLUMNS,
                category="development-score-chunks",
                kind="AlphaCandidateDevelopmentScoreChunk",
                identity=identity,
                model=AlphaCandidateDevelopmentScoreChunkRef,
            ),
        )

    def resolve_candidate_score_chunk(
        self,
        value: AlphaCandidateDevelopmentScoreChunkRef | AlphaNumericalDevelopmentScoreChunkRef,
        *,
        catalog_rows: pa.Table | None = None,
    ) -> pa.Table:
        """Verify a legacy or numerical score chunk by its sealed reference."""
        if isinstance(value, AlphaNumericalDevelopmentScoreChunkRef):
            if catalog_rows is None:
                return self.resolve_numerical_score_chunk(value)
            return self.resolve_numerical_score_chunk(value, catalog_rows=catalog_rows)
        return self._resolve_development_chunk(
            reference=value,
            columns=self._DEVELOPMENT_SCORE_COLUMNS,
            category="development-score-chunks",
            kind="AlphaCandidateDevelopmentScoreChunk",
            catalog_rows=catalog_rows,
            identity={
                "request_hash": value.request_hash,
                "development_surface_hash": value.development_surface_hash,
                "candidate_id": value.candidate_id,
                "candidate_card_hash": value.candidate_card_hash,
                "fold_index": value.fold_index,
                "fold_commitment_hash": value.fold_commitment_hash,
            },
        )

    def publish_numerical_score_chunk(
        self,
        table: pa.Table,
        *,
        execution_binding_hash: str,
        development_surface_binding_hash: str,
        candidate_id: str,
        candidate_card_hash: str,
        fold_index: int,
        fold_commitment_hash: str,
    ) -> AlphaNumericalDevelopmentScoreChunkRef:
        identity = {
            "execution_binding_hash": execution_binding_hash,
            "development_surface_binding_hash": development_surface_binding_hash,
            "candidate_id": candidate_id,
            "candidate_card_hash": candidate_card_hash,
            "fold_index": fold_index,
            "fold_commitment_hash": fold_commitment_hash,
        }
        return cast(
            AlphaNumericalDevelopmentScoreChunkRef,
            self._publish_development_chunk(
                table=table,
                columns=self._DEVELOPMENT_SCORE_COLUMNS,
                category="numerical-development-score-chunks",
                kind="AlphaNumericalDevelopmentScoreChunk",
                identity=identity,
                model=AlphaNumericalDevelopmentScoreChunkRef,
            ),
        )

    def resolve_numerical_score_chunk(
        self,
        value: AlphaNumericalDevelopmentScoreChunkRef,
        *,
        catalog_rows: pa.Table | None = None,
    ) -> pa.Table:
        """Verify the score rows named by one numerical fold result."""
        return self._resolve_development_chunk(
            reference=value,
            columns=self._DEVELOPMENT_SCORE_COLUMNS,
            category="numerical-development-score-chunks",
            kind="AlphaNumericalDevelopmentScoreChunk",
            catalog_rows=catalog_rows,
            identity={
                "execution_binding_hash": value.execution_binding_hash,
                "development_surface_binding_hash": value.development_surface_binding_hash,
                "candidate_id": value.candidate_id,
                "candidate_card_hash": value.candidate_card_hash,
                "fold_index": value.fold_index,
                "fold_commitment_hash": value.fold_commitment_hash,
            },
        )

    def publish_canonical_target_recipe_binding(
        self, value: CanonicalAlphaTargetRecipeBinding
    ) -> str:
        return self._publish("canonical-target-recipe-bindings", value, "binding_hash")

    def load_canonical_target_recipe_binding(self, value: str) -> CanonicalAlphaTargetRecipeBinding:
        return self._load(
            "canonical-target-recipe-bindings",
            value,
            "binding_hash",
            CanonicalAlphaTargetRecipeBinding,
        )

    def publish_canonical_target_evidence(self, value: CanonicalAlphaTargetEvidence) -> str:
        return self._publish("canonical-target-evidence", value, "evidence_hash")

    def load_canonical_target_evidence(self, value: str) -> CanonicalAlphaTargetEvidence:
        return self._load(
            "canonical-target-evidence",
            value,
            "evidence_hash",
            CanonicalAlphaTargetEvidence,
        )

    def publish_return_unit_calibration(self, value: AlphaReturnUnitCalibrationEvidence) -> str:
        return self._publish(RETURN_UNIT_CALIBRATION_CATEGORY, value, "evidence_hash")

    def load_return_unit_calibration(self, value: str) -> AlphaReturnUnitCalibrationEvidence:
        return self._load(
            RETURN_UNIT_CALIBRATION_CATEGORY,
            value,
            "evidence_hash",
            AlphaReturnUnitCalibrationEvidence,
        )

    def load_canonical_score_surface(self, value: str) -> CanonicalAlphaScoreSurface:
        return self._load(
            CANONICAL_SCORE_SURFACE_CATEGORY,
            value,
            "surface_hash",
            CanonicalAlphaScoreSurface,
        )

    def load_target_preprocessing_detail(self, value: str) -> AlphaTargetClippingDetail:
        """Read one target clipping detail by its hash."""
        from .target_preprocessing import AlphaTargetClippingDetail  # lazy: not at start

        return self._load(
            "target-clipping-details",
            value,
            "detail_hash",
            AlphaTargetClippingDetail,
        )

    def load_target_preprocessing_receipt(self, value: str) -> AlphaTargetPreprocessingReceipt:
        """Read one target preprocessing receipt by its hash."""
        from .target_preprocessing import AlphaTargetPreprocessingReceipt  # lazy: not at start

        return self._load(
            "target-preprocessing-receipts",
            value,
            "receipt_hash",
            AlphaTargetPreprocessingReceipt,
        )

    def load_comparison_program(self, value: str) -> AlphaTargetPreprocessingComparisonProgram:
        """Read one target preprocessing comparison program by its hash."""
        from .target_preprocessing import (  # lazy: not at start
            AlphaTargetPreprocessingComparisonProgram,
        )

        return self._load(
            "comparison-programs",
            value,
            "program_hash",
            AlphaTargetPreprocessingComparisonProgram,
        )

    def development_category_dir(self, category: str) -> pathlib.Path:
        """Where one development category lives, spelled by the store itself.

        The writer wraps every development category under ``current/``; a caller
        assembling ``root / category`` by hand looks one level too high and
        silently reads an empty directory where published artifacts exist.
        """

        return self.root / "current" / category

    def study_root_hashes(self) -> tuple[str, ...]:
        """Every published study root's hash, sorted -- an axis, never a choice.

        Listing is for a caller that must refuse ambiguity: a reader that picked
        one of several roots by directory order would be selecting evidence.
        """

        return self.development_category_identities("target-study-roots")

    def development_category_identities(self, category: str) -> tuple[str, ...]:
        """List the tagged identities of a category's published JSON records."""
        directory = self.development_category_dir(category)
        return tuple(_artifact_file_identity(path) for path in sorted(directory.glob("*.json")))

    def load_comparison_evidence(self, value: str) -> AlphaTargetPreprocessingComparisonEvidence:
        """Read one target preprocessing comparison's evidence by its hash."""
        from .target_preprocessing import (  # lazy: not at start
            AlphaTargetPreprocessingComparisonEvidence,
        )

        return self._load(
            "comparison-evidence",
            value,
            "evidence_hash",
            AlphaTargetPreprocessingComparisonEvidence,
        )

    def publish_canonical_score_binding(self, value: CanonicalAlphaScoreBinding) -> str:
        return self._publish(CANONICAL_SCORE_BINDING_CATEGORY, value, "binding_hash")

    def load_canonical_score_binding(self, value: str) -> CanonicalAlphaScoreBinding:
        return self._load(
            CANONICAL_SCORE_BINDING_CATEGORY,
            value,
            "binding_hash",
            CanonicalAlphaScoreBinding,
        )

    def publish_canonical_dispersion_forecast(self, value: CrossSectionalDispersionForecast) -> str:
        return self._publish("canonical-dispersion-forecasts", value, "forecast_hash")

    def load_canonical_dispersion_forecast(self, value: str) -> CrossSectionalDispersionForecast:
        """Read one canonical cross-sectional dispersion forecast by its hash."""
        from ..scaling.contracts import CrossSectionalDispersionForecast  # lazy: not at start

        return self._load(
            "canonical-dispersion-forecasts",
            value,
            "forecast_hash",
            CrossSectionalDispersionForecast,
        )

    def publish_candidate_fold_evidence(self, value: AlphaCandidateFoldEvidence) -> str:
        if not isinstance(value, AlphaCandidateFoldEvidence):
            raise TypeError("active Alpha fold evidence publisher requires the thin contract")
        return self._publish("candidate-fold-evidence", value, "fold_evidence_hash")

    def load_candidate_fold_evidence(
        self,
        value: str,
        *,
        verify_score: bool = True,
    ) -> AlphaCandidateFoldEvidence | LegacyAlphaCandidateFoldEvidence:
        """Load a sealed fold record and verify its legacy children."""
        uri = self.uri("current/candidate-fold-evidence", value)
        payload = self._load_identity_json(
            uri=uri,
            category="current/candidate-fold-evidence",
            identity_field="fold_evidence_hash",
        )
        if any(
            field in payload
            for field in (
                "score_chunk",
                "metrics",
                "session_rank_ics",
                "session_spreads",
                "fit_ledger",
                "estimator_state_hash",
                "failure",
            )
        ):
            result = cast(
                LegacyAlphaCandidateFoldEvidence,
                LegacyAlphaCandidateFoldEvidence.model_validate(payload),
            )
            if verify_score and result.score_chunk is not None:
                if isinstance(result.score_chunk, AlphaNumericalDevelopmentScoreChunkRef):
                    self.resolve_numerical_score_chunk(result.score_chunk)
                else:
                    self.resolve_candidate_score_chunk(result.score_chunk)
            if result.estimator_state_hash is not None:
                self.load_any_development_estimator_state(result.estimator_state_hash)
            return result
        return cast(
            AlphaCandidateFoldEvidence,
            AlphaCandidateFoldEvidence.model_validate(payload),
        )

    def publish_candidate_numerical_fold_result(
        self,
        value: AlphaCandidateNumericalFoldResult,
    ) -> str:
        """Bind completed numerical evidence to its execution for an exact retry."""
        uri = self._publish("candidate-numerical-fold-results", value, "numerical_result_hash")
        pointer = self._document_path(
            self.root
            / "current"
            / "candidate-numerical-fold-by-binding"
            / f"{blake3_filename(value.execution_binding_hash)}.json"
        )
        payload = {
            "execution_binding_hash": value.execution_binding_hash,
            "numerical_result_hash": value.numerical_result_hash,
            "numerical_result_ref": uri,
        }
        if pointer.is_file():
            existing = json.loads(pointer.read_text(encoding="utf-8"))
            if existing != payload:
                raise AlphaDevelopmentArtifactReadbackError(
                    "candidate-fold execution binding has divergent numerical evidence"
                )
        else:
            self._write_document(pointer, self._json_bytes(payload))
        staged = _STAGED_DEVELOPMENT.get()
        if staged is not None:
            output, checkpoint = staged
            self._stage_catalog_chunks(output, self._development_chunks or {})
            checkpoint()
        return uri

    def load_candidate_numerical_fold_result(
        self,
        value: str,
    ) -> AlphaCandidateNumericalFoldResult:
        return self.read_candidate_numerical_fold_result(value)[0]

    def read_candidate_numerical_fold_result(
        self,
        value: str,
    ) -> tuple[AlphaCandidateNumericalFoldResult, pa.Table | None]:
        """The numerical fold result with its score chunk, resolved once for both.

        The chunk is proved as part of loading the result; a caller that reads
        the scores takes the rows of that same resolution. ``None`` when the
        result carries no score chunk.
        """

        return self._verify_numerical_fold(self._numerical_fold_reference(value))

    def _numerical_fold_reference(self, value: str) -> AlphaCandidateNumericalFoldResult:
        return self._load(
            "candidate-numerical-fold-results",
            value,
            "numerical_result_hash",
            AlphaCandidateNumericalFoldResult,
        )

    def _verify_numerical_fold(
        self, result: AlphaCandidateNumericalFoldResult, *, catalog_rows: pa.Table | None = None
    ) -> tuple[AlphaCandidateNumericalFoldResult, pa.Table | None]:
        if result.score_chunk is None:
            scores = None
        elif catalog_rows is None:
            scores = self.resolve_numerical_score_chunk(result.score_chunk)
        else:
            scores = self.resolve_numerical_score_chunk(
                result.score_chunk, catalog_rows=catalog_rows
            )
        if result.estimator_state_hash is not None:
            state = self.load_development_estimator_state(result.estimator_state_hash)
            if (
                state.execution_binding_hash != result.execution_binding_hash
                or state.development_surface_binding_hash != result.development_surface_binding_hash
                or state.candidate_id != result.candidate_id
                or state.fold_index != result.fold_index
            ):
                raise AlphaDevelopmentArtifactReadbackError(
                    "candidate numerical estimator binding changed"
                )
            if state.fit_evidence_hash is not None:
                if result.score_chunk is None or result.metrics is None:
                    raise AlphaDevelopmentArtifactReadbackError(
                        "candidate numerical fit evidence is incomplete"
                    )
                evidence = self.load_development_fit_evidence(state.fit_evidence_hash)
                score_evidence_hash = canonical_hash(
                    {
                        "score_chunk_content_hash": result.score_chunk.content_hash,
                        "fold_metrics_hash": result.metrics.metrics_hash,
                    }
                )
                if evidence.score_evidence_hash != score_evidence_hash:
                    raise AlphaDevelopmentArtifactReadbackError(
                        "candidate numerical score evidence changed"
                    )
        return result, scores

    def read_development_folds(
        self,
        fold_hashes: Sequence[str],
        numerical_hashes: Sequence[str],
        *,
        legacy_scores: Sequence[
            AlphaCandidateDevelopmentScoreChunkRef | AlphaNumericalDevelopmentScoreChunkRef
        ] = (),
    ) -> tuple[
        dict[str, tuple[AlphaDevelopmentFoldSurface, pa.Table]],
        dict[str, tuple[AlphaCandidateNumericalFoldResult, pa.Table | None]],
        dict[str, pa.Table],
    ]:
        """Project a stage's named validation rows and scores in one catalog read."""
        if not self.catalog_development_reads():
            return (
                {key: self.read_fold_surface(key) for key in dict.fromkeys(fold_hashes)},
                {
                    key: self.read_candidate_numerical_fold_result(key)
                    for key in dict.fromkeys(numerical_hashes)
                },
                {
                    ref.content_hash: self.resolve_candidate_score_chunk(ref)
                    for ref in legacy_scores
                },
            )
        folds = {key: self._fold_surface_reference(key) for key in dict.fromkeys(fold_hashes)}
        numerical = {
            key: self._numerical_fold_reference(key) for key in dict.fromkeys(numerical_hashes)
        }
        rows = history.read_alpha_development_chunks(
            (
                *(value.validation_chunk.content_hash for value in folds.values()),
                *(
                    value.score_chunk.content_hash
                    for value in numerical.values()
                    if value.score_chunk is not None
                ),
                *(ref.content_hash for ref in legacy_scores),
            )
        )
        return (
            {
                key: (
                    value,
                    self.resolve_validation_chunk(
                        value.validation_chunk,
                        catalog_rows=rows[value.validation_chunk.content_hash],
                    ),
                )
                for key, value in folds.items()
            },
            {
                key: self._verify_numerical_fold(
                    value,
                    catalog_rows=None
                    if value.score_chunk is None
                    else rows[value.score_chunk.content_hash],
                )
                for key, value in numerical.items()
            },
            {
                ref.content_hash: self.resolve_candidate_score_chunk(
                    ref, catalog_rows=rows[ref.content_hash]
                )
                for ref in legacy_scores
            },
        )

    def find_candidate_numerical_fold_result(
        self,
        execution_binding_hash: str,
    ) -> AlphaCandidateNumericalFoldResult | None:
        """Find and verify the complete fold for an execution binding, if any."""
        pointer = self._document_path(
            self.root
            / "current"
            / "candidate-numerical-fold-by-binding"
            / f"{blake3_filename(execution_binding_hash)}.json"
        )
        if not pointer.is_file():
            return None
        payload = json.loads(pointer.read_text(encoding="utf-8"))
        if str(payload.get("execution_binding_hash", "")) != execution_binding_hash:
            raise AlphaDevelopmentArtifactReadbackError("candidate-fold pointer binding changed")
        value = self.load_candidate_numerical_fold_result(
            str(payload.get("numerical_result_hash", ""))
        )
        if value.execution_binding_hash != execution_binding_hash:
            raise AlphaDevelopmentArtifactReadbackError("candidate-fold numerical binding changed")
        return value

    def publish_development_execution_receipt(
        self,
        value: AlphaDevelopmentExecutionReceipt,
    ) -> str:
        """Write the development authority parent through the store that owns the children.

        A second store beside this one would be a second answer to where Alpha
        development evidence lives, and the receipt exists precisely to be found
        next to the artifacts it names.
        """

        return self._publish(ALPHA_DEVELOPMENT_EXECUTION_RECEIPT_CATEGORY, value, "receipt_hash")

    def load_development_execution_receipt(self, value: str) -> AlphaDevelopmentExecutionReceipt:
        return self._load(
            ALPHA_DEVELOPMENT_EXECUTION_RECEIPT_CATEGORY,
            value,
            "receipt_hash",
            AlphaDevelopmentExecutionReceipt,
        )

    def publish_batch_result(self, value: AlphaExperimentBatchResult) -> str:
        """Seal the executed child axis so a reader can ask what the batch produced."""

        return self._publish(ALPHA_DEVELOPMENT_BATCH_RESULT_CATEGORY, value, "result_hash")

    def load_batch_result(self, value: str) -> AlphaExperimentBatchResult:
        return self._load(
            ALPHA_DEVELOPMENT_BATCH_RESULT_CATEGORY,
            value,
            "result_hash",
            AlphaExperimentBatchResult,
        )

    def publish_candidate_report(self, value: AlphaCandidateDevelopmentReport) -> str:
        """Seal the report and record its candidate measures in Host history."""
        uri = self._publish("candidate-development-reports", value, "report_hash")
        metrics = value.metrics
        if metrics is None:
            return uri
        named = (
            ("alpha_mae", metrics.mae),
            ("alpha_mse", metrics.mse),
            ("alpha_zero_relative_oos_r2", metrics.zero_relative_oos_r2),
            ("ic_mean", metrics.rank_ic_mean),
            ("ic_ir", metrics.icir),
            ("alpha_gross_decile_spread", metrics.gross_decile_spread_mean),
            ("alpha_formation_decile_turnover", metrics.formation_decile_turnover_mean),
            ("alpha_fold_mse_std", metrics.fold_mse_std),
        )
        measures: history.AlphaDevelopmentMeasures = [
            (name, 1, {"availability": metric.availability.value}, metric.value)
            for name, metric in named
        ]
        measures.extend(
            (
                ("n_obs", 1, {"axis": "comparison"}, metrics.common_surface_row_count),
                ("n_obs", 1, {"axis": "scored"}, metrics.scored_row_count),
                ("coverage", 1, {"aggregation": "fold_mean"}, metrics.fold_coverage_mean),
            )
        )
        if self._development_summaries is None:
            history.record_alpha_development_summary(value.report_hash, measures)
        else:
            self._development_summaries[value.report_hash] = measures
        return uri

    def load_candidate_report(self, value: str) -> AlphaCandidateDevelopmentReport:
        return self._load(
            "candidate-development-reports",
            value,
            "report_hash",
            AlphaCandidateDevelopmentReport,
        )

    def publish_candidate_inference_evidence(
        self,
        value: AlphaCandidateInferenceEvidence,
    ) -> str:
        return self._publish("candidate-inference-evidence", value, "evidence_hash")

    def load_candidate_inference_evidence(self, value: str) -> AlphaCandidateInferenceEvidence:
        return self._load(
            "candidate-inference-evidence",
            value,
            "evidence_hash",
            AlphaCandidateInferenceEvidence,
        )

    @contextmanager
    def admit_development_chunks(self) -> Iterator[None]:
        """Publish one catalog admission for the development stage's immutable chunks."""
        staged = _STAGED_DEVELOPMENT.get()
        if staged is None and not history.recording():
            yield
            return
        chunks: dict[str, tuple[str, pa.Table]] = {}
        summaries: dict[str, history.AlphaDevelopmentMeasures] = {}
        self._development_chunks = chunks
        self._development_summaries = summaries
        try:
            yield
            if staged is None:
                history.write_alpha_development_chunks(chunks, summaries=summaries)
            else:
                output = staged[0]
                self._stage_catalog_chunks(output, chunks)
                output.summaries.update(summaries)
        finally:
            self._development_chunks = None
            self._development_summaries = None

    @staticmethod
    def _stage_catalog_chunks(
        output: StagedAlphaDevelopment, chunks: Mapping[str, tuple[str, pa.Table]]
    ) -> None:
        for digest, (seal, table) in chunks.items():
            if digest in output.chunks:
                if output.chunks[digest][0] != seal:
                    raise AlphaDevelopmentArtifactReadbackError("staged Alpha catalog seal changed")
                continue
            path = output.folder / f"alpha-breakdown-{len(output.chunks)}"
            output.chunks[digest] = seal, history.stage_development_rows(path, table), path

    @classmethod
    def publish_staged_development(cls, output: StagedAlphaDevelopment) -> None:
        """Admit the returned catalog rows before making their evidence discoverable."""
        chunks: dict[str, tuple[str, pa.Table]] = {}
        for digest, (seal, expected, path) in output.chunks.items():
            rows = history.admit_development_rows(path, expected)
            if rows is None:
                raise AlphaDevelopmentArtifactReadbackError("staged Alpha catalog rows changed")
            chunks[digest] = seal, rows
        history.write_alpha_development_chunks(chunks, summaries=output.summaries)
        cls.publish_staged_documents(output.documents)

    @staticmethod
    def catalog_development_reads() -> bool:
        """Read the catalog on a data root and the files on a standalone workspace."""
        if _STAGED_DEVELOPMENT.get() is not None:
            return False  # The worker reads its verified transport bodies before catalog admission.
        return bool(
            history.recording() or (history.data_root() / "machine" / "catalog.sqlite").is_file()
        )

    def _publish_development_chunk(
        self,
        *,
        table: pa.Table,
        columns: tuple[str, ...],
        category: str,
        kind: str,
        identity: dict[str, object],
        model: type[BaseModel],
    ) -> BaseModel:
        from .development_chunk_identity import _chunk_content_hash  # lazy: not at start

        if tuple(table.schema.names) != columns or table.num_rows < 1:
            raise ValueError(f"{kind} schema is invalid")
        row_indices = tuple(int(value) for value in table["row_index"].to_pylist())
        if row_indices != tuple(range(table.num_rows)):
            raise ValueError(f"{kind} row index is not canonical")
        content_hash = _chunk_content_hash(table, identity)
        uri = self.uri(f"current/{category}", content_hash)
        values = {
            **identity,
            "row_count": table.num_rows,
            "content_hash": content_hash,
            "metadata_hash": "0" * 64,
            "uri": uri,
        }
        provisional = model.model_construct(**values)
        metadata_hash = canonical_hash(
            provisional.model_dump(mode="json", exclude={"metadata_hash", "uri"})
        )
        reference = model.model_validate({**values, "metadata_hash": metadata_hash})
        metadata = {
            b"alphalattice.snapshot_kind": kind.encode(),
            b"alphalattice.content_hash": content_hash.encode(),
            b"alphalattice.metadata_hash": metadata_hash.encode(),
        }
        history.keep_alpha_part(
            content_hash,
            "current/" + category,
            history.parquet_body(table.replace_schema_metadata(metadata)),
        )
        read = self._resolve_development_chunk(
            reference=reference,
            columns=columns,
            category=category,
            kind=kind,
            identity=identity,
            legacy_publication=True,
        )
        if self._development_chunks is None:
            history.write_alpha_development_chunks({content_hash: (metadata_hash, read)})
        return reference

    def _resolve_development_chunk(
        self,
        *,
        reference: BaseModel,
        columns: tuple[str, ...],
        category: str,
        kind: str,
        identity: dict[str, object],
        legacy_publication: bool = False,
        catalog_rows: pa.Table | None = None,
        body: tuple[str | None, pa.Table] | None = None,
    ) -> pa.Table:
        from .development_chunk_identity import (  # lazy: not at start
            _chunk_content_hash,
            _verified_content_hash,
        )

        content_hash = str(reference.content_hash)
        metadata_hash = str(reference.metadata_hash)
        uri = str(reference.uri)
        row_count = int(reference.row_count)
        if uri != self.uri(f"current/{category}", content_hash):
            raise AlphaDevelopmentArtifactReadbackError(f"{kind} URI changed")
        if (
            catalog_rows is None
            and self._development_chunks is None
            and not legacy_publication
            and self.catalog_development_reads()
        ):
            catalog_rows = history.read_alpha_development_chunks((content_hash,))[content_hash]
        if catalog_rows is not None:
            metadata = catalog_rows.schema.metadata or {}
            if metadata.get(b"alphalattice.metadata_hash") != metadata_hash.encode():
                raise AlphaDevelopmentArtifactReadbackError(f"{kind} metadata changed")
            table = catalog_rows.replace_schema_metadata(None)
            derived = _chunk_content_hash(table, identity)
        else:
            body_digest, read = body or self._development_chunk_body(category, content_hash, kind)
            metadata = read.schema.metadata or {}
            if (
                metadata.get(b"alphalattice.snapshot_kind") != kind.encode()
                or metadata.get(b"alphalattice.content_hash") != content_hash.encode()
                or metadata.get(b"alphalattice.metadata_hash") != metadata_hash.encode()
            ):
                raise AlphaDevelopmentArtifactReadbackError(f"{kind} metadata changed")
            table = read.replace_schema_metadata(None)
            derived = (
                _chunk_content_hash(table, identity)  # an earlier release's file, proved in full
                if body_digest is None
                else _verified_content_hash(body_digest, table, identity)
            )
        if (
            tuple(table.schema.names) != columns
            or table.num_rows != row_count
            or derived != content_hash
        ):
            raise AlphaDevelopmentArtifactReadbackError(f"{kind} content changed")
        for field, expected in identity.items():
            if getattr(reference, field) != expected:
                raise AlphaDevelopmentArtifactReadbackError(f"{kind} identity changed")
        if self._development_chunks is not None:
            self._development_chunks[content_hash] = (metadata_hash, table)
        return table

    def _development_chunk_body(
        self, category: str, content_hash: str, kind: str
    ) -> tuple[str | None, pa.Table]:
        """A development chunk's decoded table and the digest of the body it was decoded from;
        a validation chunk written before chunks were kept parts is read in place by Data's
        legacy reader, with no digest: its reader proves it by its full content hash."""
        layout = "current/" + category
        if category == "development-validation-chunks":
            kept = history.kept_alpha_part(content_hash, layout)
            if kept is not None:
                return kept[0], arrays.parquet_table(kept[1])  # Data proved this packed body
            path = self._path(f"current/{category}", content_hash, "parquet")
            if not path.is_file():
                raise FileNotFoundError(f"{kind} is missing")
            return None, arrays.read_parquet_file(path)  # a chunk file sealed before 0.2.12
        raw = self._score_body(content_hash, layout, kind)
        return tagged_blake3(integrity_blake3(raw)), arrays.parquet_table(raw)

    def publish_estimator_state(self, value: AlphaEstimatorState) -> str:
        return self._publish("estimator-states", value, "state_hash")

    def load_model_text(self, content_hash: str) -> str:
        """Open serialized model text after checking it under its content identity."""

        path = self._path("current/model-text", content_hash, "txt")
        value: str = path.read_text(encoding="utf-8")
        if canonical_hash(value) != content_hash:
            raise AlphaDevelopmentArtifactReadbackError("Alpha model-text content changed")
        return value

    def load_estimator_state(self, value: str) -> AlphaEstimatorState:
        result = self._load("estimator-states", value, "state_hash", AlphaEstimatorState)
        if result.model_text_hash is not None:
            self.load_model_text(result.model_text_hash)
        return result

    def publish_development_estimator_state(
        self,
        value: AlphaDevelopmentEstimatorState,
    ) -> str:
        return self._publish("development-estimator-states", value, "state_hash")

    def publish_development_fit_evidence(
        self,
        value: AlphaDevelopmentFitEvidence,
    ) -> str:
        return self._publish("development-fit-evidence", value, "evidence_hash")

    def publish_model_fit_plan(self, value: AlphaModelFitPlan) -> str:
        return self._publish("model-fit-plans", value, "fit_plan_hash")

    def publish_model_numerical_environment(
        self,
        value: AlphaModelNumericalEnvironment,
    ) -> str:
        return self._publish(
            "model-numerical-environments",
            value,
            "environment_hash",
        )

    def load_model_fit_plan(self, value: str) -> AlphaModelFitPlan:
        """Read one model fit plan by its hash."""
        from .fit_plan import AlphaModelFitPlan  # lazy: not at start

        return self._load(
            "model-fit-plans",
            value,
            "fit_plan_hash",
            AlphaModelFitPlan,
        )

    def load_model_numerical_environment(
        self,
        value: str,
    ) -> AlphaModelNumericalEnvironment:
        return self._load(
            "model-numerical-environments",
            value,
            "environment_hash",
            AlphaModelNumericalEnvironment,
        )

    def load_development_fit_evidence(self, value: str) -> AlphaDevelopmentFitEvidence:
        return self._load(
            "development-fit-evidence",
            value,
            "evidence_hash",
            AlphaDevelopmentFitEvidence,
        )

    def load_development_estimator_state(
        self,
        value: str,
    ) -> AlphaDevelopmentEstimatorState:
        """Read an estimator state and verify the evidence that binds its fit."""
        result = self._load(
            "development-estimator-states",
            value,
            "state_hash",
            AlphaDevelopmentEstimatorState,
        )
        if result.model_text_hash is not None:
            self.load_model_text(result.model_text_hash)
        if result.fit_evidence_hash is not None:
            evidence = self.load_development_fit_evidence(result.fit_evidence_hash)
            if evidence.fit_plan_hash is not None:
                fit_plan = self.load_model_fit_plan(evidence.fit_plan_hash)
                if (
                    fit_plan.parent_training_binding_hash != evidence.training_binding_hash
                    or fit_plan.numerical_binding_hash != evidence.numerical_binding_hash
                    or fit_plan.ordered_feature_ids != result.ordered_factor_ids
                ):
                    raise AlphaDevelopmentArtifactReadbackError(
                        "Alpha model fit plan binding changed"
                    )
            if evidence.numerical_environment_hash is not None:
                environment = self.load_model_numerical_environment(
                    evidence.numerical_environment_hash
                )
                if environment.numerical_binding_hash != evidence.numerical_binding_hash:
                    raise AlphaDevelopmentArtifactReadbackError(
                        "Alpha model numerical environment binding changed"
                    )
            if (
                evidence.execution_binding_hash != result.execution_binding_hash
                or evidence.candidate_id != result.candidate_id
                or evidence.fold_index != result.fold_index
                or evidence.adapter_id != result.adapter_id
                or evidence.numerical_binding_hash != result.numerical_binding_hash
                or evidence.state_projection_hash != result.state_projection_hash
            ):
                raise AlphaDevelopmentArtifactReadbackError(
                    "Alpha development fit evidence binding changed"
                )
            sidecar, estimator, provenance = self.load_model_fit_sidecar(
                evidence.execution_binding_hash, copy_estimator=False
            )
            if (
                sidecar.estimator_content_hash != evidence.estimator_content_hash
                or sidecar.fit_provenance_hash != evidence.fit_provenance_hash
                or estimator.adapter_id != evidence.adapter_id
                or estimator.ordered_feature_ids != result.ordered_factor_ids
                or provenance.recipe_hash != evidence.recipe_hash
                or provenance.training_binding_hash != evidence.training_binding_hash
                or provenance.fit_plan_hash != evidence.fit_plan_hash
                or provenance.numerical_environment_hash != evidence.numerical_environment_hash
                or provenance.estimator_content_hash != evidence.estimator_content_hash
                or provenance.fit_call_count != evidence.fit_call_count
                or provenance.predict_call_count != evidence.predict_call_count
            ):
                raise AlphaDevelopmentArtifactReadbackError(
                    "Alpha development model evidence binding changed"
                )
        return result

    def load_any_development_estimator_state(
        self,
        value: str,
    ) -> AlphaDevelopmentEstimatorState | AlphaEstimatorState:
        development_path = self._path("current/development-estimator-states", value, "json")
        if development_path.is_file():
            return self.load_development_estimator_state(value)
        return self.load_estimator_state(value)

    def publish_viability(self, value: AlphaModelViabilityAssessment) -> str:
        return self._publish("viability", value, "assessment_hash")

    def load_viability(self, value: str) -> AlphaModelViabilityAssessment:
        return self._load(
            "viability",
            value,
            "assessment_hash",
            AlphaModelViabilityAssessment,
        )

    def load_proposal(self, value: str) -> AlphaModelSelectionProposal:
        return self._load(
            "selection-proposals",
            value,
            "proposal_hash",
            AlphaModelSelectionProposal,
        )

    def load_decision(self, value: str) -> AlphaModelSelectionDecision:
        return self._load(
            "selection-decisions",
            value,
            "decision_hash",
            AlphaModelSelectionDecision,
        )

    def load_reproducibility(self, value: str) -> AlphaDecisionReproducibilityReport:
        return self._load(
            "decision-reproducibility",
            value,
            "report_hash",
            AlphaDecisionReproducibilityReport,
        )


_ALPHA_PACKED = frozenset(
    {
        "current/frozen-observation-arrays",
        "current/frozen-feature-arrays",
        "current/lifecycle-arrays",
    }
)
_ALPHA_LANES = frozenset({FIXED_ALPHA_ROW_AXIS_LANE_CATEGORY, SIMPLE_SCORE_VALUE_PAYLOAD_CATEGORY})
_ALPHA_SCORES = frozenset(
    {
        "current/development-score-chunks",
        "current/numerical-development-score-chunks",
        "development/campaign/prediction-surfaces",
        ALPHA_SCORE_AGGREGATION_SURFACE_CATEGORY,
    }
)


def alpha_array_files(workspace: Path) -> list[tuple[Path, str]]:
    """The old Alpha part files and the layout each existing reader commits."""

    def refuse(error: OSError) -> None:
        raise error

    found: list[tuple[Path, str]] = []
    for folder, children, _ in os.walk(workspace, onerror=refuse):
        if "alpha-research" not in children:
            continue
        children.remove("alpha-research")
        root = Path(folder, "alpha-research")
        if root.is_symlink():
            raise DataError(
                "the Alpha artifact directory is a link", code="data_layer.part_invalid"
            )
        for part, folders, files in os.walk(root, onerror=refuse):
            if any(Path(part, name).is_symlink() for name in folders):
                raise DataError(
                    "an Alpha artifact directory is a link", code="data_layer.part_invalid"
                )
            directory = Path(part).relative_to(root).as_posix()
            for name in files:
                path = Path(part, name)
                score = directory in _ALPHA_SCORES and path.suffix == ".parquet"
                lane = (directory in _ALPHA_PACKED and path.suffix == ".bin") or (
                    directory in _ALPHA_LANES and path.suffix in {".bin", ".parquet"}
                )
                if score or lane:
                    if blake3_from_filename(path.stem) is None or path.is_symlink():
                        raise DataError("an Alpha part is invalid", code="data_layer.part_invalid")
                    layout = (
                        directory + "/" + path.suffix[1:]
                        if directory in _ALPHA_LANES
                        else directory
                    )
                    found.append((path, layout))
    return sorted(found)


def _artifact_file_identity(path: Path) -> str:
    digest = blake3_from_filename(path.stem)
    if digest is None:
        raise AlphaDevelopmentArtifactReadbackError("Alpha artifact identity is not tagged BLAKE3")
    return digest


def alpha_array_upgrade_family(holder: Callable[[Path], str | None]) -> Family:
    """Keep old Alpha bodies under their identities, verify ALL EQUAL, and retain the files."""

    def step(runner: Any) -> None:
        for workspace in runner.workspaces:
            held = holder(workspace)
            for path, layout in alpha_array_files(workspace):
                if layout not in _ALPHA_SCORES:
                    arrays.read_file(
                        path
                    )  # prove the old lane's own cited digest before keeping it
                history.keep_alpha_part(
                    _artifact_file_identity(path),
                    layout,
                    path.read_bytes,
                    upgrade_owner=(runner.log, runner.root, held),
                )
            runner.log.flush()

    def verify(runner: Any) -> bool:
        for workspace in runner.workspaces:
            for path, layout in alpha_array_files(workspace):
                digest = history._alpha_part_body(
                    runner.log.read, _artifact_file_identity(path), layout
                )
                if (
                    digest is None
                    or arrays.read_packed(runner.root, runner.log.read, digest) != path.read_bytes()
                ):
                    return False
        return True

    def holds(workspace: Path) -> bool:
        try:
            workspace.stat()
        except FileNotFoundError:  # a new workspace has no old Alpha parts
            return False
        held = holder(workspace)
        for path, layout in alpha_array_files(workspace):
            digest = history.alpha_part_body_digest(_artifact_file_identity(path), layout)
            if digest is None or not (
                history.array_held_by(digest, held) or history.array_let_go(digest)
            ):
                return True
        return False

    return Family("alpha-arrays", step, verify, holds)


__all__ = [
    "AlphaDevelopmentArtifactReadbackError",
    "AlphaDevelopmentArtifactStore",
]
