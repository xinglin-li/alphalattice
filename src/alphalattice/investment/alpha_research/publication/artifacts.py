"""Current Alpha publication artifacts and authoritative marker-last readback."""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping
from contextlib import closing
from dataclasses import dataclass
from datetime import date
from functools import partial
from types import MappingProxyType
from typing import Any, Literal, cast

import numpy as np
import numpy.typing as npt
import pyarrow as pa
import pyarrow.compute as pc

from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.domain_contracts.arrow_identity import canonical_hash_with_rows
from alphalattice.capabilities.domain_contracts.bounded_memo import stage_axis_digest, stage_digests
from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.control.workspace_runtime.content_store import (
    verified_array_read_scope,
    verified_npz_arrays,
    verified_request_value,
    verified_source_observations,
    verified_source_proof,
    verified_source_value,
)
from alphalattice.control.workspace_runtime.verified_facts import file_proof_version
from alphalattice.foundation.data_layer import history
from alphalattice.foundation.data_layer.array_uses import is_let_go
from alphalattice.foundation.data_layer.arrays import (
    array_sealed,
    immutable_npz_arrays,
    iter_immutable_npz_arrays,
    npz_bytes,
    stable_npz_bytes,
)
from alphalattice.foundation.data_layer.history_alpha_arrays import keep_packed_alpha_part
from alphalattice.foundation.data_layer.history_alpha_scores import (
    FrozenScoreKeys,
    FrozenScoreRegistrations,
)
from alphalattice.foundation.data_layer.history_surfaces import (
    ALPHA_CANDIDATE_SCORE,
    ALPHA_CANDIDATE_SNAPSHOT_KIND,
    ALPHA_SELECTED_SCORE,
    keep_alpha_publication_chunk,
    read_alpha_publication_chunk,
)
from alphalattice.investment.alpha_research.inputs.frozen_price_volume import (
    FrozenPriceVolumeInputs,
    prefix_sectors,
)
from alphalattice.investment.alpha_research.inputs.panel_feature_views import (
    PanelFeatureBoundaryError,
)
from alphalattice.investment.alpha_research.scores.product_replay import (
    HeterogeneousVintageFeatureSurface,
)

from ..experiments.contracts import AlphaCandidateRole, AlphaCandidateStatus
from ..experiments.development_artifacts import (
    AlphaDevelopmentArtifactReadbackError,
    AlphaDevelopmentArtifactStore,
)
from ..experiments.development_contracts import (
    AlphaCandidateDevelopmentReport,
    AlphaCandidateFoldEvidence,
    AlphaCandidateInferenceEvidence,
    AlphaCandidateNumericalFoldResult,
    AlphaDecisionReproducibilityReport,
    AlphaDevelopmentEstimatorState,
    AlphaDevelopmentFoldSurface,
    AlphaDevelopmentSurfaceBinding,
    AlphaDevelopmentSurfaceManifest,
    AlphaEstimatorState,
    AlphaModelSelectionDecision,
    AlphaModelViabilityAssessment,
    AlphaNumericalDevelopmentScoreChunkRef,
    LegacyAlphaCandidateFoldEvidence,
)
from .contracts import (
    AlphaCurrentCandidateScoreChild,
    AlphaCurrentCandidateScoreChunkRef,
    AlphaCurrentRuntimeMarker,
    AlphaCurrentRuntimeReceipt,
    AlphaCurrentSafeProjection,
    AlphaCurrentStabilitySurface,
    CurrentFormationScoreChunkRef,
    CurrentFormationScoreSnapshot,
    CurrentRefitStabilityAssessment,
    FrozenComponentScoreSnapshot,
    FrozenFeaturePreparation,
    FrozenScoreObservationSnapshot,
    HistoryProofParts,
    SectorHistoryRecord,
    StoredRebase,
    WorkspaceObservationHistoryHead,
    array_blocks_digest,
    seal_current_contract,
)
from .workspace_history import (
    FrozenWindow,
    RebaseKeep,
    WorkspaceObservationBacking,
    WorkspaceObservationHistoryFrontier,
    WorkspaceObservationHistoryRetention,
    _WorkspaceObservationHistoryStore,
    patched,
    rebased,
    same_history_bits,
)

_OHLCV = frozenset({"open", "high", "low", "close", "volume"})
_Decoded = tuple[tuple[str, npt.NDArray[Any]], ...]


def _observation_part_key(root: object, content_hash: str) -> tuple[str, str, str]:
    """A decoded frozen block's key in its request: its store root and content identity."""
    return ("alpha-observation-part", str(root), content_hash)


def _decoded_bytes(values: _Decoded) -> int:
    return sum(array.nbytes for _, array in values)


def count_scored_development_rows(availability: pa.ChunkedArray) -> int:
    """Count the scored rows in a development fold's availability column."""
    return int(pc.sum(pc.equal(availability, "SCORED"), min_count=0).as_py())


class _Earlier:
    """The latest earlier snapshot of the same listings and formulas, found once when first asked.

    A rebase day's cross-sectional values, recomputed from rescaled prices, move by rounding
    alone; its blocks then stay the earlier ones'. Each snapshot is read once, in name order, so
    of two as long the same one is found on every machine.
    """

    def __init__(self, store: Any, source: Any) -> None:
        self.store, self.source, self.blocks = store, source, cast(tuple[str, ...] | None, None)
        self.kept: list[int] = []

    def matching_snapshot(
        self, *, allow_equal: bool = False
    ) -> FrozenScoreObservationSnapshot | None:
        sessions = self.source.formation_sessions
        formulas = tuple(sorted(self.source.formula_values))
        found: FrozenScoreObservationSnapshot | None = None
        folder = self.store.root / "current/frozen-observation-snapshots"
        for path in sorted(folder.glob("*.json")):
            value = FrozenScoreObservationSnapshot.model_validate_json(path.read_text("utf-8"))
            size = len(value.formation_sessions)
            if (
                value.ordered_listing_ids == self.source.ordered_listing_ids
                and value.ordered_formula_ids == formulas
                and value.array_blocks is not None
                and (size < len(sessions) or (allow_equal and size == len(sessions)))
                and sessions[:size] == value.formation_sessions
                and (not allow_equal or (not value.rebases and not value.kept_blocks))
                and (found is None or size > len(found.formation_sessions))
            ):
                found = value
        return found

    def block(self, index: int) -> str | None:
        if self.blocks is None:
            found = self.matching_snapshot()
            self.blocks = () if found is None else (found.array_blocks or ())
        return self.blocks[index] if index < len(self.blocks) else None


def _close(
    content: bytes | memoryview,
    payload: Mapping[str, npt.NDArray[Any]],
    agreement: tuple[float, float],
) -> dict[str, npt.NDArray[Any]] | None:
    """Decode the earlier block if its columns agree with the proposed values."""
    decoded: dict[str, npt.NDArray[Any]] = {}
    with closing(iter_immutable_npz_arrays(content)) as arrays:
        for name, old in arrays:
            values = payload.get(name)
            if values is None or old.dtype != values.dtype or old.shape != values.shape:
                return None
            if values.dtype.kind != "f" or name in _OHLCV:  # prices as stored, exactly
                if not np.array_equal(old, values, equal_nan=values.dtype.kind == "f"):
                    return None
            elif not np.allclose(old, values, rtol=agreement[0], atol=agreement[1], equal_nan=True):
                return None
            decoded[name] = old
    return decoded if decoded.keys() == payload.keys() else None


def _snapshot_sectors(
    snapshot: FrozenScoreObservationSnapshot, size: int
) -> tuple[tuple[slice, dict[str, str]], ...]:
    """The Sector runs of a snapshot's first `size` sessions, from its record alone."""
    sectors = (
        dict(snapshot.sector_by_listing_id)
        if snapshot.sector_history is None
        else snapshot.sector_history.history(dict(snapshot.sector_by_listing_id))
    )
    return prefix_sectors(sectors, snapshot.formation_sessions, size)


FROZEN_BLOCK_SESSIONS = 21
"""Sessions per frozen-observation block: a day rewrites its last block and shares the rest."""


class AlphaCurrentArtifactReadbackError(AlphaDevelopmentArtifactReadbackError):
    """A current Alpha publication chain is missing, stale, or tampered."""


@dataclass(frozen=True, slots=True)
class PublishedAlphaCurrentRuntime:
    """Retain a read-back current publication and its complete development/decision lineage."""

    marker: AlphaCurrentRuntimeMarker
    marker_ref: str
    surface: AlphaDevelopmentSurfaceManifest
    fold_surfaces: tuple[AlphaDevelopmentFoldSurface, ...]
    candidate_reports: tuple[AlphaCandidateDevelopmentReport, ...]
    candidate_inference_evidence: tuple[AlphaCandidateInferenceEvidence, ...]
    viability: AlphaModelViabilityAssessment
    current_stability: AlphaCurrentStabilitySurface | None
    current_candidate_scores: tuple[AlphaCurrentCandidateScoreChild, ...]
    decision: AlphaModelSelectionDecision | None
    reproducibility: AlphaDecisionReproducibilityReport | None
    current_score: CurrentFormationScoreSnapshot | None


class AlphaCurrentArtifactStore(AlphaDevelopmentArtifactStore):
    """Current publication owner composed over immutable development evidence."""

    _packed_readback_error = AlphaCurrentArtifactReadbackError

    _score_registrations: FrozenScoreRegistrations | None = None

    def bind_score_registration(self, workspace: Callable[[], str]) -> FrozenScoreRegistrations:
        """Bind current score publication to the Host's existing workspace log."""
        self._score_registrations = FrozenScoreRegistrations(workspace, self._legacy_score_keys)
        return self._score_registrations

    def _legacy_score_keys(self) -> Iterator[FrozenScoreKeys]:
        for digest in self.development_category_identities("frozen-component-scores"):
            yield self._frozen_score_keys(self.load_frozen_component_score(digest))

    @staticmethod
    def _frozen_score_keys(value: FrozenComponentScoreSnapshot) -> FrozenScoreKeys:
        return FrozenScoreKeys(
            value.snapshot_hash,
            value.request_hash,
            value.strategy_package_hash,
            value.component_recipe_hash,
        )

    def _observation_history(self) -> _WorkspaceObservationHistoryStore:
        """The kept history's store, reading the blocks this store froze."""
        return _WorkspaceObservationHistoryStore(
            self.root,
            error=AlphaCurrentArtifactReadbackError,
            block=self._window_block,
            frozen=self._frozen_windows,
        )

    def _window_block(self, content_hash: str) -> dict[str, npt.NDArray[Any]]:
        """A block decoded for one window and let go with it. The history holds the window's values
        whole and proves them by their digest, so its request keeps no second copy."""
        payload = self._frozen_payload("frozen-observation-arrays", content_hash)
        return dict(self._decoded_observation_part(content_hash, payload))

    def _frozen_windows(self, listings: tuple[str, ...]) -> list[FrozenWindow]:
        """The sessions and blocks of each snapshot of these listings, the most columns first."""
        found = []
        for path in sorted((self.root / "current/frozen-observation-snapshots").glob("*.json")):
            value = FrozenScoreObservationSnapshot.model_validate_json(path.read_text("utf-8"))
            if value.ordered_listing_ids == listings and value.array_blocks is not None:
                found.append(value)
        found.sort(key=lambda one: (-len(one.ordered_formula_ids), one.snapshot_hash))
        return [(one.formation_sessions, one.array_blocks or ()) for one in found]

    def load_workspace_observation_history(
        self,
        scope_hash: str,
        *,
        backing: WorkspaceObservationBacking | None = None,
        frontier: WorkspaceObservationHistoryFrontier | None = None,
    ) -> tuple[WorkspaceObservationHistoryHead, Mapping[str, npt.NDArray[np.float64]]] | None:
        """Verify a stable component/source slot and return immutable exact observation columns.

        An absent initial marker is cold. Corrupt or missing named current/previous artifacts
        refuse without repair; the caller proves the actual current dependency prefix before reuse.
        A caller holding the retained roots for one step can share verified decoded values
        between its reads through ``backing``. Each slot's marker and heads are still verified;
        a ``frontier`` the caller read of the slot (`workspace_observation_history_frontier`)
        stands for its marker and current head, which are then not read again.
        """
        loaded = self._observation_history().load(scope_hash, backing=backing, frontier=frontier)
        return cast(
            tuple[WorkspaceObservationHistoryHead, Mapping[str, npt.NDArray[np.float64]]] | None,
            loaded,
        )

    def workspace_observation_history_frontier(
        self, scope_hash: str
    ) -> WorkspaceObservationHistoryFrontier:
        """The slot's marker, current head and the step backing key that head loads under, read
        once without its columns; a cold slot's are None."""
        return cast(
            WorkspaceObservationHistoryFrontier,
            self._observation_history().frontier(scope_hash),
        )

    def publish_workspace_observation_history(
        self,
        *,
        scope_hash: str,
        selection_hash: str,
        dependency_prefix_hash: str,
        formation_sessions: tuple[date, ...],
        ordered_listing_ids: tuple[str, ...],
        stable_session_count: int,
        columns: Mapping[str, npt.NDArray[Any]],
        reuse: WorkspaceObservationHistoryHead | None = None,
        capacity: Callable[[int], None],
        loaded: tuple[WorkspaceObservationHistoryHead, Mapping[str, npt.NDArray[np.float64]]]
        | None = None,
        proofs: HistoryProofParts | None = None,
        rebases: tuple[StoredRebase, ...] = (),
        kept_rows: RebaseKeep = MappingProxyType({}),
        named_elsewhere: Callable[[], Collection[str]] = tuple,
    ) -> WorkspaceObservationHistoryHead:
        """Persist float64 Parquet segments and commit the stable slot's marker last.

        Capacity admission covers every new part, head and marker staging write. The caller
        holds the workspace mutation gate; semantic selection changes rebuild the slot, while
        verified identical complete stable-prefix segments may be reused. ``loaded`` is the
        caller's `load_workspace_observation_history` of the slot, read again only if the
        marker moved since. A window that no head of any slot needs from then on is let go, but
        for those of the heads that other records name (``named_elsewhere``).
        """
        slots = self._observation_history()
        published = slots.publish(
            scope_hash=scope_hash,
            selection_hash=selection_hash,
            dependency_prefix_hash=dependency_prefix_hash,
            formation_sessions=formation_sessions,
            ordered_listing_ids=ordered_listing_ids,
            stable_session_count=stable_session_count,
            columns=columns,
            reuse=reuse,
            capacity=capacity,
            loaded=loaded,
            proofs=proofs,
            rebased=(rebases, kept_rows),
        )
        slots.end_windows(named_elsewhere())
        return cast(WorkspaceObservationHistoryHead, published)

    def workspace_observation_history_retention(
        self,
        referenced_heads: tuple[str, ...] = (),
        *,
        active_scope_hashes: tuple[str, ...] | None = None,
    ) -> WorkspaceObservationHistoryRetention:
        """Verify bounded slot roots and exact unrooted candidates without deleting anything.

        None protects all current/previous slots. Explicit active slots plus referenced heads
        protect their transitive parts; returned head_hashes supports intersection with other pins.
        """
        return self._observation_history().retention(
            referenced_heads=referenced_heads, active_scope_hashes=active_scope_hashes
        )

    def publish_frozen_observations(
        self,
        source: FrozenPriceVolumeInputs,
        *,
        disposition: Literal["RECORDED_INPUT_QA", "SYNTHETIC_INPUT_QA"],
        predecessor: str | None = None,
    ) -> FrozenScoreObservationSnapshot:
        """Persist declared price/volume/context arrays and seal their frozen observation record.

        Packed arrays also retain named formula values and optional reference/population
        declarations. The disposition distinguishes recorded versus synthetic input-QA evidence
        without granting research admission.

        Args:
            source: Dated input axes, classification, source identity and numerical arrays.
            disposition: Declared recorded-input or synthetic-input QA disposition.
            predecessor: The snapshot this one extends, when the caller holds one: each of its
                blocks whose values this source repeats exactly is linked by its identity, after
                its body is read and proved, and only the other blocks are encoded.

        Returns:
            Sealed observation snapshot selecting the packed array payload.

        Raises:
            ValueError: Existing identity-addressed payload or snapshot conflicts with this
                publication.
        """
        return self._publish_observations(source, disposition, predecessor=predecessor)[0]

    def freeze_workspace_observations(
        self, source: FrozenPriceVolumeInputs
    ) -> tuple[FrozenScoreObservationSnapshot, FrozenPriceVolumeInputs]:
        """Publish workspace observations and hand their sealed values to the current inference."""
        predecessor = None
        if not source.rebases and not source.kept_rows:
            found = _Earlier(self, source).matching_snapshot(allow_equal=True)
            if found is not None:
                predecessor = found.snapshot_hash
        snapshot, arrays = self._publish_observations(
            source, "RECORDED_INPUT_QA", project=True, predecessor=predecessor
        )
        for name, values in arrays.items():
            if values.flags.writeable:
                arrays[name] = view = values.view()
                view.setflags(write=False)
        return snapshot, self._frozen_observation_values(snapshot, arrays)

    def _publish_observations(
        self,
        source: FrozenPriceVolumeInputs,
        disposition: Literal["RECORDED_INPUT_QA", "SYNTHETIC_INPUT_QA"],
        *,
        project: bool = False,
        predecessor: str | None = None,
    ) -> tuple[FrozenScoreObservationSnapshot, dict[str, npt.NDArray[Any]]]:
        arrays: dict[str, npt.NDArray[Any]] = {
            **{
                name: getattr(source, name)
                for name in (
                    "open",
                    "high",
                    "low",
                    "close",
                    "volume",
                    "market_context_values",
                    "sector_trend_values",
                )
            },
            **{
                f"formula::{name}": source.formula_values[name]
                for name in sorted(source.formula_values)
            },
            **(
                {"reference_eligible": source.reference_eligible}
                if source.reference_eligible is not None
                else {}
            ),
            **(
                {"nominal_member_count": source.nominal_member_count}
                if source.nominal_member_count is not None
                else {}
            ),
        }
        # A rebased listing's kept rows are written as stored, as the kept history writes them,
        # so a block with no other change keeps its bytes; the rebases scale them when read.
        listings, kept = source.ordered_listing_ids, source.kept_rows
        earlier = _Earlier(self, source) if source.rebases else None
        extended = self._extended(source, predecessor) if not source.rebases and not kept else None
        blocks: list[str] = []
        changed: dict[str, npt.NDArray[Any]] = {}
        for index, start in enumerate(
            range(0, len(source.formation_sessions), FROZEN_BLOCK_SESSIONS)
        ):
            rows = slice(start, start + FROZEN_BLOCK_SESSIONS)
            prepared = {name: values[rows] for name, values in arrays.items()}
            payload = {
                name: patched(
                    values,
                    f"ohlcv::{name}" if name in _OHLCV else name,
                    start,
                    kept,
                    listings,
                )
                for name, values in prepared.items()
            }
            linked = self._linked_prefix_block(extended, index, payload)
            if linked is not None:
                blocks.append(linked)
                continue
            block, retained = self._block(payload, earlier, index)
            blocks.append(block)
            if project and (earlier is not None or kept):
                published = rebased(
                    retained if retained is not None else payload,
                    listings,
                    source.rebases,
                    prefix="",
                    offset=start,
                )
                for name, values in published.items():
                    # The writer checks identical bool/int cells before choosing a kept block.
                    # Compare float bits after applying the same read projection to this block.
                    if (
                        values is not prepared[name]
                        and values.dtype == np.float64
                        and not same_history_bits(prepared[name], values)
                    ):
                        lane = changed.get(name)
                        if lane is None:
                            lane = changed[name] = arrays[name].copy()
                        lane[rows] = values
        array_blocks = tuple(blocks)
        snapshot = seal_current_contract(
            FrozenScoreObservationSnapshot,
            {
                "disposition": disposition,
                "formation_sessions": source.formation_sessions,
                "ordered_listing_ids": source.ordered_listing_ids,
                "sector_by_listing_id": dict(source.sector_by_listing_id),
                **(
                    {"sector_history": record}
                    if (record := SectorHistoryRecord.of(source.sector_by_listing_id)) is not None
                    else {}
                ),
                "array_content_hash": array_blocks_digest(array_blocks),
                "array_blocks": array_blocks,
                "source_binding_hash": source.source_binding_hash,
                "reference_eligibility_recorded": source.reference_eligible is not None,
                "nominal_population_recorded": source.nominal_member_count is not None,
                **(
                    {"ordered_formula_ids": tuple(sorted(source.formula_values))}
                    if source.formula_values
                    else {}
                ),
                "rebases": source.rebases,
                **(
                    {"kept_blocks": tuple(earlier.kept), "kept_agreement": source.rebase_agreement}
                    if earlier is not None and earlier.kept
                    else {}
                ),
            },
            "snapshot_hash",
        )
        self._publish("frozen-observation-snapshots", snapshot, "snapshot_hash")
        arrays.update(changed)
        return snapshot, arrays

    def _block(
        self, payload: Mapping[str, npt.NDArray[Any]], earlier: _Earlier | None, index: int
    ) -> tuple[str, dict[str, npt.NDArray[Any]] | None]:
        """A frozen block's file: the earlier snapshot's at this index when a rebase day's new
        values differ from it only by rounding, with its decoded columns for projection."""
        category = "current/frozen-observation-arrays"
        decoded: dict[str, npt.NDArray[Any]] | None = None

        def predecessor() -> str | None:
            nonlocal decoded
            assert earlier is not None
            block = earlier.block(index)
            if block is not None:
                try:
                    content = self._frozen_payload("frozen-observation-arrays", block)
                except DataError as error:
                    if is_let_go(error):  # nothing to compare with: the new values are kept
                        return None
                    raise
                decoded = _close(content, payload, earlier.source.rebase_agreement)
                if decoded is not None:
                    earlier.kept.append(index)
                    return block
            return None

        digest = keep_packed_alpha_part(
            category,
            lambda: stable_npz_bytes(payload),
            capacity=self._packed_capacity,
            durable=False,
            prefer_retained=predecessor if earlier is not None else None,
        )
        return digest, decoded

    def load_frozen_observation_snapshot(self, content_hash: str) -> FrozenScoreObservationSnapshot:
        """Load and validate a frozen observation snapshot by its declared identity.

        Args:
            content_hash: Observation snapshot identity selecting its JSON record.

        Returns:
            Validated observation snapshot with declared packed-array and source commitments.
        """
        return self._read_identity_json_with_identity(
            FrozenScoreObservationSnapshot,
            category="current/frozen-observation-snapshots",
            content_hash=content_hash,
            identity_field="snapshot_hash",
            copy_mutable=True,
        )[0]

    def load_frozen_observation_snapshots(
        self, content_hashes: Iterable[str]
    ) -> dict[str, FrozenScoreObservationSnapshot]:
        """Read each requested snapshot descriptor once in request order."""
        return {
            digest: self.load_frozen_observation_snapshot(digest)
            for digest in dict.fromkeys(content_hashes)
        }

    def load_frozen_observations(
        self, content_hash: str, *, formula_ids: frozenset[str] | None = None
    ) -> FrozenPriceVolumeInputs:
        """Reconstruct immutable input arrays from the declared frozen observation payload.

        Pickle loading is disabled. Exact archive columns and float64/bool/int64 dtypes are checked;
        arrays use immutable byte buffers. Reconstructed source_binding_hash is the observation
        snapshot identity.

        Args:
            content_hash: Frozen observation snapshot identity to read back.
            formula_ids: Formula columns the caller consumes. All packed columns are verified.

        Returns:
            Validated dated price/volume/context/formula inputs with immutable reconstructed arrays.

        Raises:
            AlphaCurrentArtifactReadbackError: Packed payload, expected archive columns or exact
                dtypes differ.
        """
        return self.load_frozen_observation(content_hash, formula_ids=formula_ids)[1]

    def load_frozen_observation(
        self, content_hash: str, *, formula_ids: frozenset[str] | None = None
    ) -> tuple[FrozenScoreObservationSnapshot, FrozenPriceVolumeInputs]:
        """Read the verified snapshot and reconstruct its requested Formula columns."""
        snapshot = self.load_frozen_observation_snapshot(content_hash)
        joined = len(snapshot.array_files) > 1
        read = self._frozen_observation_part if joined else self._frozen_observation_block
        selected = tuple(
            name
            for name in snapshot.ordered_formula_ids
            if formula_ids is None or name in formula_ids
        )
        omitted = tuple(
            f"formula::{name}" for name in snapshot.ordered_formula_ids if name not in selected
        )
        if omitted:
            read = partial(
                self._observation_projection, read, omitted, len(snapshot.ordered_listing_ids)
            )
        arrays = self._frozen_blocks(snapshot, read)
        arrays = rebased(arrays, snapshot.ordered_listing_ids, snapshot.rebases, prefix="")
        return snapshot, self._frozen_observation_values(snapshot, arrays, formula_ids=selected)

    @staticmethod
    def _observation_projection(
        read: Callable[[str], dict[str, npt.NDArray[Any]]],
        omitted: tuple[str, ...],
        listings: int,
        block: str,
    ) -> dict[str, npt.NDArray[Any]]:
        """Prove and check every packed column before leaving unneeded ones out of the join."""
        part = read(block)
        close = part.get("close")
        if close is None or not set(omitted).issubset(part):
            raise AlphaCurrentArtifactReadbackError(
                "alpha_research.frozen_observation_columns_invalid"
            )
        for name in omitted:
            values = part.pop(name)
            if values.dtype != np.dtype(np.float64) or values.shape != (len(close), listings):
                raise AlphaCurrentArtifactReadbackError(
                    "alpha_research.frozen_observation_dtype_invalid"
                )
        return part

    def verify_frozen_observations(self, content_hash: str, *other_hashes: str) -> None:
        """Verify an admission's observations and share their common packed inputs.

        Each snapshot binds its ordered blocks in its own validated identity. Retain the
        complete admission proof behind those snapshot reads and the packed file lifetimes.
        """
        self.frozen_observation_check(content_hash, *other_hashes)()

    def read_verified_observation_axes(self, content_hash: str) -> FrozenScoreObservationSnapshot:
        """The sealed axes once their packed bodies hold the checks of a full observation read: a
        proof kept until a body changes (`_observations_check`), so a caller that needs only
        sessions and listings decodes and joins no array."""
        snapshot = self.load_frozen_observation_snapshot(content_hash)
        self._observations_check((snapshot,), apply_rebases=True)()
        return snapshot

    def _verify_observation_blocks(
        self,
        snapshot: FrozenScoreObservationSnapshot,
        read: Callable[[str], dict[str, npt.NDArray[Any]]],
        *,
        apply_rebases: bool = False,
    ) -> None:
        sessions = snapshot.formation_sessions
        start = 0
        for block in snapshot.array_files:
            part = read(block)
            close = part.get("close")
            if close is None or close.ndim == 0 or start + len(close) > len(sessions):
                raise AlphaCurrentArtifactReadbackError(
                    "alpha_research.frozen_observation_columns_invalid"
                )
            end = start + len(close)
            if any(values.ndim == 0 or len(values) != len(close) for values in part.values()):
                raise AlphaCurrentArtifactReadbackError(
                    "alpha_research.frozen_observation_columns_invalid"
                )
            self._frozen_observation_values(snapshot, part, formation_sessions=sessions[start:end])
            if apply_rebases and snapshot.rebases:
                # The full observation reader applies these splits. Prove they can be
                # applied to the validated block before returning the renewal's axes.
                rebased(
                    part, snapshot.ordered_listing_ids, snapshot.rebases, prefix="", offset=start
                )
            del part, close
            start = end
        if start != len(sessions):
            raise AlphaCurrentArtifactReadbackError(
                "alpha_research.frozen_observation_columns_invalid"
            )

    def frozen_observation_check(self, content_hash: str, *other_hashes: str) -> Callable[[], None]:
        """Acquire the snapshot descriptors before handing their array checks to a worker."""
        snapshots = self.load_frozen_observation_snapshots((content_hash, *other_hashes))
        return self._observations_check(tuple(snapshots.values()))

    def _observations_check(
        self, snapshots: tuple[FrozenScoreObservationSnapshot, ...], *, apply_rebases: bool = False
    ) -> Callable[[], None]:
        """The array checks of snapshots already read.
        Retain snapshot proofs across cohorts and share packed reads within a cohort. A proof is
        named by its snapshot's content, not its descriptor's file, whose stamp a link moves. With
        `apply_rebases`, a rebased snapshot's splits are proved to apply too, as its own proof.
        """
        uses = Counter(block for snapshot in snapshots for block in snapshot.array_files)

        def check() -> None:
            batch = object()

            def read(block: str, *, joined: bool) -> dict[str, npt.NDArray[Any]]:
                if joined:  # decoded once in the request (`_frozen_observation_part`)
                    return self._frozen_observation_part(block)
                if uses[block] == 1:
                    return self._frozen_observation_block(block)
                kept = verified_request_value(
                    ("alpha-observation-proof-block", batch, block),
                    lambda: tuple(self._frozen_observation_block(block).items()),
                    nbytes=lambda values: sum(array.nbytes for _, array in values),
                    _request_only=True,
                )
                return dict(kept)

            with verified_array_read_scope(), verified_source_observations():
                for snapshot in snapshots:
                    rebases = apply_rebases and bool(snapshot.rebases)
                    proof = "alpha-current-observation-proof" + ("-rebased" if rebases else "")
                    verified_source_value(
                        (proof, str(self.root), snapshot.snapshot_hash),
                        tuple(
                            self._packed_source_path("frozen-observation-arrays", block)
                            for block in dict.fromkeys(snapshot.array_files)
                        ),
                        partial(
                            self._verify_observation_blocks,
                            snapshot,
                            partial(read, joined=len(snapshot.array_files) > 1),
                            apply_rebases=rebases,
                        ),
                        nbytes=0,
                    )

        return check

    def _frozen_observation_block(self, content_hash: str) -> dict[str, npt.NDArray[Any]]:
        arrays, _ = self._frozen_arrays_with_identity("frozen-observation-arrays", content_hash)
        return arrays

    def _frozen_observation_part(self, content_hash: str) -> dict[str, npt.NDArray[Any]]:
        """Join a block using the exact physical version verified by the array door.

        Retain decoded values in the existing request scope only, as one entry under the block's
        content charged for its bytes. An unsettled file's bytes are proved through the door
        before that entry is read or built. A file whose stamp is reusable is proved once per
        physical version in the scope: by the array owner's seal for that exact stamp
        (`array_sealed`, which opens nothing), else by the door's own read, whose bytes a miss of
        the content entry then decodes. The version keeps only a zero-byte mark that it was
        proved, never the arrays, so one unchanged block decodes once in its scope however its
        stamp settles; a replaced file is proved through the door again; and an evicted or
        unadmitted decode is made again through the door within the request's byte bound.
        """
        category = "frozen-observation-arrays"
        path = self._packed_source_path(category, content_hash)
        observed = file_proof_version(path)
        key = _observation_part_key(self.root, content_hash)
        if observed[1] is None:
            # The door must prove these bytes again. Their content identity still names
            # the request's decode once the proof has passed.
            payload = self._frozen_payload(category, content_hash)
            kept: _Decoded = verified_request_value(
                key,
                partial(self._decoded_observation_part, content_hash, payload),
                nbytes=_decoded_bytes,
                _request_only=True,
            )
            return dict(kept)

        proved: list[bytes | memoryview] = []

        def prove() -> bool:
            if not (self._packed_is_door(category) and array_sealed(path, observed[1])):
                proved.append(self._frozen_payload(category, content_hash))
                if file_proof_version(path) != observed:  # the bytes proved are another version's
                    raise self._packed_readback_error("alpha_research.frozen_input_content_invalid")
            return True

        verified_request_value((*key, str(path), observed[1]), prove, nbytes=0, _request_only=True)

        def decode() -> _Decoded:
            payload = proved[0] if proved else self._frozen_payload(category, content_hash)
            return self._decoded_observation_part(content_hash, payload)

        kept = verified_request_value(key, decode, nbytes=_decoded_bytes, _request_only=True)
        if file_proof_version(path) != observed:
            raise self._packed_readback_error("alpha_research.frozen_input_content_invalid")
        return dict(kept)

    def frozen_prefix_unchanged(
        self, content_hash: str, previous_hash: str, *, refuse: bool = True
    ) -> bool:
        """Whether one snapshot's observations keep another's unchanged as their prefix, decided
        by block identity: blocks start every FROZEN_BLOCK_SESSIONS sessions from the first, so a
        block the two share by content hash holds the same values; only a block they do not
        share is decoded and compared. Every block of both is still read once through the
        request, which proves its stored body as the full loads did: a missing or changed body
        is refused here. False when blocks cannot decide (a rebase, a single-file snapshot), and
        when ``refuse`` is off and the prefix differs: the caller then loads the observations.

        Raises:
            PanelFeatureBoundaryError: With ``refuse``, the prefix changed
                (`frozen_input_prefix_changed`), as
                `FrozenPriceVolumeInputs.require_unchanged_prefix` refuses it.
        """
        current = self.load_frozen_observation_snapshot(content_hash)
        previous = self.load_frozen_observation_snapshot(previous_hash)
        if (
            current.rebases
            or previous.rebases
            or current.kept_blocks
            or previous.kept_blocks
            or current.array_blocks is None
            or previous.array_blocks is None
        ):
            return False
        size = len(previous.formation_sessions)

        def changed() -> bool:
            if refuse:
                raise PanelFeatureBoundaryError("alpha_research.frozen_input_prefix_changed")
            return False

        if (
            current.formation_sessions[:size] != previous.formation_sessions
            or current.ordered_listing_ids != previous.ordered_listing_ids
            or current.ordered_formula_ids != previous.ordered_formula_ids
            or current.reference_eligibility_recorded != previous.reference_eligibility_recorded
            or current.nominal_population_recorded != previous.nominal_population_recorded
            or len(current.array_files) < len(previous.array_files)
            or _snapshot_sectors(current, size) != _snapshot_sectors(previous, size)
        ):
            return changed()
        for block, other in zip(previous.array_files, current.array_files, strict=False):
            if block == other:
                self._frozen_observation_part(block)  # its stored body, proved once
                continue
            before, after = (
                self._frozen_observation_part(block),
                self._frozen_observation_part(other),
            )
            if before.keys() != after.keys():
                return changed()
            for name, values in before.items():
                held = after[name]
                if (
                    held.dtype != values.dtype
                    or held.shape[1:] != values.shape[1:]
                    or len(held) < len(values)
                    or not np.array_equal(
                        held[: len(values)], values, equal_nan=values.dtype.kind == "f"
                    )
                ):
                    return changed()
        for block in current.array_files[len(previous.array_files) :]:
            self._frozen_observation_part(block)  # the new suffix's bodies, proved as before
        return True

    def _extended(
        self, source: FrozenPriceVolumeInputs, predecessor: str | None
    ) -> FrozenScoreObservationSnapshot | None:
        """The predecessor whose blocks this source can link: kept as packed blocks on the
        door, with no rebase, and with this source's calendar extending its own."""
        if predecessor is None or not self._packed_is_door("frozen-observation-arrays"):
            return None
        found = self.load_frozen_observation_snapshot(predecessor)
        size = len(found.formation_sessions)
        if (
            found.rebases
            or found.kept_blocks
            or found.array_blocks is None
            or source.formation_sessions[:size] != found.formation_sessions
            or source.ordered_listing_ids != found.ordered_listing_ids
        ):
            return None
        return found

    def _linked_prefix_block(
        self,
        predecessor: FrozenScoreObservationSnapshot | None,
        index: int,
        payload: Mapping[str, npt.NDArray[Any]],
    ) -> str | None:
        """The predecessor's block at this index when this payload holds exactly its values,
        linked by its identity with nothing encoded; None when it differs or cannot be linked.
        The predecessor's body is read, and so proved, in this request before it is linked."""
        if predecessor is None or index >= len(predecessor.array_files):
            return None
        block = predecessor.array_files[index]
        try:
            held = self._frozen_observation_part(block)
        except DataError as error:
            if is_let_go(error):  # nothing to link: the block is written
                return None
            raise
        if held.keys() != payload.keys() or any(
            held[name].dtype != values.dtype
            or held[name].shape != values.shape
            or not np.array_equal(
                np.ascontiguousarray(held[name]).view(np.uint8),
                np.ascontiguousarray(values).view(np.uint8),
            )
            for name, values in payload.items()
        ):
            return None
        category = "current/frozen-observation-arrays"
        history.keep_alpha_part(
            block,
            category,
            lambda: stable_npz_bytes(dict(payload)),
            capacity=self._packed_capacity,
            durable=False,
        )
        return block

    def _decoded_observation_part(
        self, content_hash: str, payload: bytes | memoryview
    ) -> tuple[tuple[str, npt.NDArray[Any]], ...]:
        """One decode of a block's proved payload; the Work Census counts each (CALL_INPUTS)."""
        decoded: _Decoded = immutable_npz_arrays(payload)
        return decoded

    @staticmethod
    def _frozen_blocks(
        snapshot: FrozenScoreObservationSnapshot,
        read_block: Callable[[str], dict[str, npt.NDArray[Any]]],
    ) -> dict[str, npt.NDArray[Any]]:
        """Copy each block in session order into the snapshot's joined arrays."""
        if len(snapshot.array_files) == 1:
            return read_block(snapshot.array_files[0])
        arrays: dict[str, npt.NDArray[Any]] = {}
        start, sessions = 0, len(snapshot.formation_sessions)
        for block in snapshot.array_files:
            part = read_block(block)
            end = start + len(next(iter(part.values())))
            if (arrays and set(part) != set(arrays)) or end > sessions:
                raise AlphaCurrentArtifactReadbackError(
                    "alpha_research.frozen_observation_columns_invalid"
                )
            for name, values in part.items():
                whole = arrays.get(name)
                if whole is None:
                    whole = arrays[name] = np.empty((sessions, *values.shape[1:]), values.dtype)
                if values.dtype != whole.dtype or values.shape[1:] != whole.shape[1:]:
                    raise AlphaCurrentArtifactReadbackError(
                        "alpha_research.frozen_observation_dtype_invalid"
                    )
                whole[start:end] = values
            start = end
        if start != sessions:
            raise AlphaCurrentArtifactReadbackError(
                "alpha_research.frozen_observation_columns_invalid"
            )
        for whole in arrays.values():
            whole.setflags(write=False)
        return arrays

    @staticmethod
    def _frozen_observation_values(
        snapshot: FrozenScoreObservationSnapshot,
        arrays: dict[str, npt.NDArray[Any]],
        *,
        formula_ids: tuple[str, ...] | None = None,
        formation_sessions: tuple[date, ...] | None = None,
    ) -> FrozenPriceVolumeInputs:
        formulas = snapshot.ordered_formula_ids if formula_ids is None else formula_ids
        names = {
            "open",
            "high",
            "low",
            "close",
            "volume",
            "market_context_values",
            "sector_trend_values",
        }
        names.update(f"formula::{name}" for name in formulas)
        if snapshot.reference_eligibility_recorded:
            names.add("reference_eligible")
        if snapshot.nominal_population_recorded:
            names.add("nominal_member_count")
        if set(arrays) != names:
            raise AlphaCurrentArtifactReadbackError(
                "alpha_research.frozen_observation_columns_invalid"
            )
        for name in names:
            values = arrays[name]
            expected_dtype = np.dtype(
                {"reference_eligible": "bool", "nominal_member_count": "int64"}.get(name, "float64")
            )
            if values.dtype != expected_dtype:
                raise AlphaCurrentArtifactReadbackError(
                    "alpha_research.frozen_observation_dtype_invalid"
                )
        return FrozenPriceVolumeInputs(
            formation_sessions=(
                snapshot.formation_sessions if formation_sessions is None else formation_sessions
            ),
            ordered_listing_ids=snapshot.ordered_listing_ids,
            sector_by_listing_id=(
                dict(snapshot.sector_by_listing_id)
                if snapshot.sector_history is None
                else snapshot.sector_history.history(dict(snapshot.sector_by_listing_id))
            ),
            source_binding_hash=snapshot.snapshot_hash,
            formula_values={name: arrays.pop(f"formula::{name}") for name in formulas},
            **arrays,
        )

    def publish_frozen_component_score(self, value: FrozenComponentScoreSnapshot) -> str:
        """Publish the sealed frozen component-score snapshot by identity.

        Args:
            value: Validated frozen component-score snapshot selecting its snapshot_hash
                destination.

        Returns:
            Published immutable record URI.

        Raises:
            ValueError: Existing content at that identity conflicts with the supplied record.
        """
        if self._score_registrations is not None:
            self._score_registrations.prepare()
        uri = self._publish("frozen-component-scores", value, "snapshot_hash")
        if self._score_registrations is not None:
            self._score_registrations.register(self._frozen_score_keys(value))
        return uri

    def publish_frozen_feature_preparation(
        self,
        *,
        observation: FrozenScoreObservationSnapshot,
        authority_hash: str,
        formation: date,
        surfaces: tuple[HeterogeneousVintageFeatureSurface, ...],
    ) -> FrozenFeaturePreparation:
        """Persist dated vintage feature matrices and seal their inference preparation.

        Args:
            observation: Frozen observation snapshot supplying source/listing authority.
            authority_hash: Exact inference authority identity.
            formation: Formation associated with the prepared vintages.
            surfaces: Nonempty ordered vintage feature surfaces sharing listing and feature axes.

        Returns:
            Sealed preparation binding vintages, source/value identities and the packed feature
            payload.
        """
        payload = npz_bytes({"features": np.stack([value.features for value in surfaces])})
        content = self._publish_packed_bytes(
            category="current/frozen-feature-arrays", payload=payload
        )
        result = seal_current_contract(
            FrozenFeaturePreparation,
            {
                "observation_snapshot_hash": observation.snapshot_hash,
                "inference_authority_hash": authority_hash,
                "formation_session": formation,
                "ordered_listing_ids": observation.ordered_listing_ids,
                "ordered_feature_ids": surfaces[0].ordered_feature_ids,
                "vintages": tuple(value.vintage for value in surfaces),
                "source_binding_hashes": tuple(value.source_binding_hash for value in surfaces),
                "feature_values_hashes": tuple(value.feature_values_hash for value in surfaces),
                "array_content_hash": content,
            },
            "preparation_hash",
        )
        self._publish("frozen-feature-preparations", result, "preparation_hash")
        return result

    def load_frozen_feature_preparation(
        self,
        content_hash: str,
    ) -> tuple[FrozenFeaturePreparation, tuple[HeterogeneousVintageFeatureSurface, ...]]:
        """Read back packed vintage features and reconcile every declared value identity.

        Args:
            content_hash: Frozen feature-preparation identity.

        Returns:
            Validated preparation and reconstructed vintage surfaces in declared order.

        Raises:
            AlphaCurrentArtifactReadbackError: Packed axes or reconstructed feature-value identities
                disagree.
        """
        result, result_file_identity = self._read_identity_json_with_identity(
            FrozenFeaturePreparation,
            category="current/frozen-feature-preparations",
            content_hash=content_hash,
            identity_field="preparation_hash",
        )

        def build_surfaces() -> tuple[HeterogeneousVintageFeatureSurface, ...]:
            payload, file_identity = self._frozen_payload_with_identity(
                "frozen-feature-arrays", result.array_content_hash
            )
            return self._frozen_feature_surfaces(
                result, payload, result_file_identity, file_identity
            )

        surfaces = verified_source_value(
            ("alpha-current-feature-surfaces", str(self.root), *result_file_identity),
            (self._packed_source_path("frozen-feature-arrays", result.array_content_hash),),
            build_surfaces,
            nbytes=lambda values: sum(surface.features.nbytes for surface in values),
        )
        return result, surfaces

    def _frozen_feature_surfaces(
        self,
        result: FrozenFeaturePreparation,
        payload: bytes | memoryview,
        result_file_identity: tuple[object, ...],
        file_identity: tuple[object, ...],
    ) -> tuple[HeterogeneousVintageFeatureSurface, ...]:
        arrays = verified_npz_arrays(
            payload,
            decode=immutable_npz_arrays,
            identity=(
                "alpha-current",
                str(self.root),
                "frozen-feature-arrays",
                result.preparation_hash,
                "HeterogeneousVintageFeatureSurface.create.v1",
                *result_file_identity,
                result.array_content_hash,
                *file_identity,
            ),
            sealed=True,  # a frozen-feature-arrays body, read through the array door
        )
        if set(arrays) != {"features"}:
            raise AlphaCurrentArtifactReadbackError("alpha_research.frozen_feature_columns_invalid")
        values = arrays["features"]
        if values.shape != (
            len(result.vintages),
            len(result.ordered_listing_ids),
            len(result.ordered_feature_ids),
        ):
            raise AlphaCurrentArtifactReadbackError("alpha_research.frozen_feature_axis_invalid")
        # Each vintage's Feature-value digest is derived from its decoded matrix and compared with
        # the preparation's once for this preparation and body; the proof is then a fact of the
        # body's file, and later reads take the digests the preparation declares.
        with verified_source_proof(
            ("alpha-feature-values-v1", result.preparation_hash, result.array_content_hash),
            (self._packed_source_path("frozen-feature-arrays", result.array_content_hash),),
        ) as due:
            found = tuple(
                HeterogeneousVintageFeatureSurface.create(
                    vintage=vintage,
                    ordered_listing_ids=result.ordered_listing_ids,
                    ordered_feature_ids=result.ordered_feature_ids,
                    features=values[index],
                    source_binding_hash=result.source_binding_hashes[index],
                    declared=None if due else result.feature_values_hashes[index],
                )
                for index, vintage in enumerate(result.vintages)
            )
            if tuple(value.feature_values_hash for value in found) != result.feature_values_hashes:
                raise AlphaCurrentArtifactReadbackError(
                    "alpha_research.frozen_feature_value_identity_invalid"
                )
        return found

    def load_frozen_component_score(self, content_hash: str) -> FrozenComponentScoreSnapshot:
        """Load and validate the exact frozen component-score snapshot.

        Args:
            content_hash: Identity selecting this record category and stored JSON.

        Returns:
            Validated frozen component-score snapshot from the selected stored record.
        """
        return self._load(
            "frozen-component-scores", content_hash, "snapshot_hash", FrozenComponentScoreSnapshot
        )

    def publish_refit_assessment(self, value: CurrentRefitStabilityAssessment) -> str:
        """Publish the sealed current-refit assessment by identity.

        Args:
            value: Validated current-refit assessment selecting its assessment_hash destination.

        Returns:
            Published immutable record URI.

        Raises:
            ValueError: Existing content at that identity conflicts with the supplied record.
        """
        return str(self._publish("refit-assessments", value, "assessment_hash"))

    def load_refit_assessment(self, value: str) -> CurrentRefitStabilityAssessment:
        """Load and validate the exact current-refit assessment.

        Args:
            value: Identity selecting this record category and stored JSON.

        Returns:
            Validated current-refit assessment from the selected stored record.
        """
        return cast(
            CurrentRefitStabilityAssessment,
            CurrentRefitStabilityAssessment.model_validate(
                self._load(
                    "refit-assessments", value, "assessment_hash", CurrentRefitStabilityAssessment
                )
            ),
        )

    def load_current_stability(self, value: str) -> AlphaCurrentStabilitySurface:
        """Load and validate the exact current-stability surface.

        Args:
            value: Identity selecting this record category and stored JSON.

        Returns:
            Validated current-stability surface from the selected stored record.
        """
        return cast(
            AlphaCurrentStabilitySurface,
            AlphaCurrentStabilitySurface.model_validate(
                self._load(
                    "current-stability-surfaces",
                    value,
                    "surface_hash",
                    AlphaCurrentStabilitySurface,
                )
            ),
        )

    def publish_current_candidate_score_chunk(
        self,
        table: pa.Table,
        *,
        request_hash: str,
        foundation_hash: str,
        logical_panel_hash: str,
        candidate_id: str,
        estimator_state_hash: str,
        stability_assessment_hash: str,
        formation_session: date,
        ordered_listing_ids: tuple[str, ...],
    ) -> AlphaCurrentCandidateScoreChunkRef:
        """Publish canonical candidate current scores and verify their content readback.

        The writer requires the exact score column inventory and nonempty sorted unique
        formation/listing keys. Content identity binds declared lineage, Arrow schema and rows;
        metadata binds the typed reference.

        Args:
            table: Canonical score rows with the installed column inventory.
            request_hash: Exact numerical request identity.
            foundation_hash: Admitted Foundation identity.
            logical_panel_hash: Logical source Panel identity.
            estimator_state_hash: Retained fitted estimator identity.
            stability_assessment_hash: Admitted refit-stability identity.
            formation_session: Formation associated with the published score rows.
            ordered_listing_ids: Exact ordered listing axis committed by the reference.
            candidate_id: Candidate identity owning these formation scores.

        Returns:
            Chunk reference after persisted URI, metadata and content verification.

        Raises:
            ValueError: Column inventory or row-key order/uniqueness violates publication.
            AlphaCurrentArtifactReadbackError: Persisted chunk readback differs from its
                declaration.
        """
        if (
            tuple(table.schema.names) != self._CURRENT_SCORE_COLUMNS
            or table.num_rows < 1
            or table.schema.metadata
        ):
            raise ValueError("Alpha current candidate score chunk schema is invalid")
        keys = table.select(["formation_session", "listing_id"])
        order = [(column, "ascending") for column in keys.column_names]
        if (
            any(column.null_count for column in keys.columns)
            or not keys.equals(keys.sort_by(order))
            or keys.group_by(keys.column_names).aggregate([]).num_rows != keys.num_rows
        ):
            raise ValueError("Alpha current candidate score rows are not canonical")
        identity = {
            "request_hash": request_hash,
            "foundation_hash": foundation_hash,
            "logical_panel_hash": logical_panel_hash,
            "candidate_id": candidate_id,
            "estimator_state_hash": estimator_state_hash,
            "stability_assessment_hash": stability_assessment_hash,
            "formation_session": formation_session,
            "ordered_listing_ids_hash": canonical_hash(ordered_listing_ids),
        }
        content_hash = canonical_hash_with_rows(
            {"identity": identity, "schema": str(table.schema)}, key="rows", table=table
        )
        category = "current-candidate-score-chunks"
        uri = self.uri(f"current/{category}", content_hash)
        provisional = AlphaCurrentCandidateScoreChunkRef.model_construct(
            **identity,
            content_hash=content_hash,
            metadata_hash="0" * 64,
            uri=uri,
            row_count=table.num_rows,
        )
        metadata_hash = canonical_hash(
            provisional.model_dump(mode="json", exclude={"metadata_hash", "uri"})
        )
        reference = AlphaCurrentCandidateScoreChunkRef(
            **provisional.model_dump(mode="python", exclude={"metadata_hash"}),
            metadata_hash=metadata_hash,
        )
        metadata = {
            b"alphalattice.snapshot_kind": ALPHA_CANDIDATE_SNAPSHOT_KIND,
            b"alphalattice.content_hash": content_hash.encode(),
            b"alphalattice.metadata_hash": metadata_hash.encode(),
        }
        layout = "current/" + category
        keep_alpha_publication_chunk(
            ALPHA_CANDIDATE_SCORE,
            content_hash,
            table.replace_schema_metadata(metadata),
            identity=reference.model_dump(
                mode="json", exclude={"content_hash", "metadata_hash", "uri", "row_count"}
            ),
            legacy_path=self._path(layout, content_hash, "parquet"),
            legacy_layout=layout,
        )
        self.resolve_current_candidate_score_chunk(reference)
        return reference

    def resolve_current_candidate_score_chunk(
        self,
        value: AlphaCurrentCandidateScoreChunkRef,
    ) -> pa.Table:
        """Resolve and verify the exact candidate current-score content.

        Args:
            value: Declared chunk reference with lineage, URI, content/metadata identities and row
                count.

        Returns:
            Arrow score table with schema metadata removed after declared content checks.

        Raises:
            AlphaCurrentArtifactReadbackError: URI, metadata commitments, columns, row count or
                lineage/schema/row content identity differs.
        """
        category = "current-candidate-score-chunks"
        expected_uri = self.uri(f"current/{category}", value.content_hash)
        if value.uri != expected_uri:
            raise AlphaCurrentArtifactReadbackError("Alpha current candidate score URI changed")
        table = self._read_current_score_rows(
            ALPHA_CANDIDATE_SCORE,
            value.content_hash,
            "current/" + category,
            "Alpha current candidate score",
        )
        metadata = table.schema.metadata or {}
        if (
            metadata.get(b"alphalattice.snapshot_kind") != ALPHA_CANDIDATE_SNAPSHOT_KIND
            or metadata.get(b"alphalattice.content_hash") != value.content_hash.encode()
            or metadata.get(b"alphalattice.metadata_hash") != value.metadata_hash.encode()
        ):
            raise AlphaCurrentArtifactReadbackError(
                "Alpha current candidate score metadata changed"
            )
        table = table.replace_schema_metadata(None)
        identity = {
            "request_hash": value.request_hash,
            "foundation_hash": value.foundation_hash,
            "logical_panel_hash": value.logical_panel_hash,
            "candidate_id": value.candidate_id,
            "estimator_state_hash": value.estimator_state_hash,
            "stability_assessment_hash": value.stability_assessment_hash,
            "formation_session": value.formation_session,
            "ordered_listing_ids_hash": value.ordered_listing_ids_hash,
        }
        if (
            tuple(table.schema.names) != self._CURRENT_SCORE_COLUMNS
            or table.num_rows != value.row_count
            or canonical_hash_with_rows(
                {"identity": identity, "schema": str(table.schema)}, key="rows", table=table
            )
            != value.content_hash
        ):
            raise AlphaCurrentArtifactReadbackError("Alpha current candidate score content changed")
        return table

    def publish_current_candidate_score(self, value: AlphaCurrentCandidateScoreChild) -> str:
        """Publish the sealed current candidate-score child by identity.

        Args:
            value: Validated current candidate-score child selecting its child_hash destination.

        Returns:
            Published immutable record URI.

        Raises:
            ValueError: Existing content at that identity conflicts with the supplied record.
        """
        return str(self._publish("current-candidate-scores", value, "child_hash"))

    def load_current_candidate_score(self, value: str) -> AlphaCurrentCandidateScoreChild:
        """Load a candidate score child and verify its declared score chunk.

        Args:
            value: Exact candidate score-child identity.

        Returns:
            Model-validated child after its chunk URI, metadata and content resolve.

        Raises:
            AlphaCurrentArtifactReadbackError: The child or declared chunk fails readback.
        """
        result = cast(
            AlphaCurrentCandidateScoreChild,
            AlphaCurrentCandidateScoreChild.model_validate(
                self._load(
                    "current-candidate-scores",
                    value,
                    "child_hash",
                    AlphaCurrentCandidateScoreChild,
                )
            ),
        )
        self.resolve_current_candidate_score_chunk(result.chunk)
        return result

    def _read_current_score_rows(
        self, kind: str, content_hash: str, layout: str, description: str
    ) -> pa.Table:
        try:
            return cast(
                pa.Table,
                read_alpha_publication_chunk(
                    kind,
                    content_hash,
                    legacy_layout=layout,
                    legacy_path=lambda: self._path(layout, content_hash, "parquet"),
                ),
            )
        except FileNotFoundError as error:
            raise FileNotFoundError(f"{description} is missing") from error
        except DataError as error:
            if error.failure.code in {"data_layer.part_missing", "data_layer.surface_missing"}:
                raise FileNotFoundError(f"{description} is missing") from error
            raise AlphaCurrentArtifactReadbackError(f"{description} content changed") from error

    def resolve_current_score_chunk(self, value: CurrentFormationScoreChunkRef) -> pa.Table:
        """Resolve and verify the exact selected current-score content.

        Args:
            value: Declared chunk reference with lineage, URI, content/metadata identities and row
                count.

        Returns:
            Arrow score table with schema metadata removed after declared content checks.

        Raises:
            AlphaCurrentArtifactReadbackError: URI, metadata commitments, columns, row count or
                lineage/schema/row content identity differs.
        """
        expected_uri = self.uri("current/current-score-chunks", value.content_hash)
        if value.uri != expected_uri:
            raise AlphaCurrentArtifactReadbackError("current Alpha score URI is invalid")
        table = self._read_current_score_rows(
            ALPHA_SELECTED_SCORE,
            value.content_hash,
            "current/current-score-chunks",
            "current Alpha score",
        )
        metadata = table.schema.metadata or {}
        if (
            metadata.get(b"alphalattice.content_hash") != value.content_hash.encode()
            or metadata.get(b"alphalattice.metadata_hash") != value.metadata_hash.encode()
        ):
            raise AlphaCurrentArtifactReadbackError("current Alpha score metadata changed")
        table = table.replace_schema_metadata(None)
        if (
            tuple(table.schema.names) != self._CURRENT_SCORE_COLUMNS
            or table.num_rows != value.row_count
            or canonical_hash_with_rows(
                {
                    "identity": {
                        "request_hash": value.request_hash,
                        "foundation_hash": value.foundation_hash,
                        "logical_panel_hash": value.logical_panel_hash,
                        "selected_candidate_id": value.selected_candidate_id,
                        "decision_hash": value.decision_hash,
                        "estimator_state_hash": value.estimator_state_hash,
                        "stability_assessment_hash": value.stability_assessment_hash,
                        "formation_session": value.formation_session,
                        "ordered_listing_ids_hash": value.ordered_listing_ids_hash,
                    },
                    "schema": str(table.schema),
                },
                key="rows",
                table=table,
            )
            != value.content_hash
        ):
            raise AlphaCurrentArtifactReadbackError("current Alpha score content changed")
        return table

    def load_current_score(self, value: str) -> CurrentFormationScoreSnapshot:
        """Load the selected formation score and verify its declared chunk.

        Args:
            value: Exact selected score-snapshot identity.

        Returns:
            Model-validated snapshot after its chunk URI, metadata and content resolve.

        Raises:
            AlphaCurrentArtifactReadbackError: The snapshot or declared chunk fails readback.
        """
        result = cast(
            CurrentFormationScoreSnapshot,
            CurrentFormationScoreSnapshot.model_validate(
                self._load(
                    "current-score-snapshots",
                    value,
                    "snapshot_hash",
                    CurrentFormationScoreSnapshot,
                )
            ),
        )
        self.resolve_current_score_chunk(result.chunk)
        return result

    def load_marker(self, value: str) -> AlphaCurrentRuntimeMarker:
        """Load and validate the exact current runtime marker.

        Args:
            value: Identity selecting this record category and stored JSON.

        Returns:
            Validated current runtime marker from the selected stored record.
        """
        return cast(
            AlphaCurrentRuntimeMarker,
            AlphaCurrentRuntimeMarker.model_validate(
                self._load("markers", value, "marker_hash", AlphaCurrentRuntimeMarker)
            ),
        )

    def publish_receipt(self, value: AlphaCurrentRuntimeReceipt) -> str:
        """Publish the sealed current runtime receipt by identity.

        Args:
            value: Validated current runtime receipt selecting its receipt_hash destination.

        Returns:
            Published immutable record URI.

        Raises:
            ValueError: Existing content at that identity conflicts with the supplied record.
        """
        return str(self._publish("receipts", value, "receipt_hash"))

    def publish_projection(self, value: AlphaCurrentSafeProjection) -> str:
        """Publish a safe projection and atomically replace the active projection pointer.

        Args:
            value: Sealed current projection selecting its immutable identity destination.

        Returns:
            Immutable projection URI also retained by the active lookup.

        Raises:
            ValueError: Immutable projection publication conflicts with existing content.
        """
        uri = self._publish("safe-projections", value, "projection_hash")
        pointer = self.root / "current" / "active-safe-projection.json"
        self._atomic_write(
            pointer,
            self._json_bytes({"projection_hash": value.projection_hash, "projection_ref": uri}),
        )
        return str(uri)

    def load_projection(self, value: str) -> AlphaCurrentSafeProjection:
        """Load and validate the exact safe current projection.

        Args:
            value: Identity selecting this record category and stored JSON.

        Returns:
            Validated safe current projection from the selected stored record.
        """
        return cast(
            AlphaCurrentSafeProjection,
            AlphaCurrentSafeProjection.model_validate(
                self._load("safe-projections", value, "projection_hash", AlphaCurrentSafeProjection)
            ),
        )

    def load_active_projection(self) -> AlphaCurrentSafeProjection:
        """Read the active projection only through its exact declared hash-to-URI route.

        Returns:
            Model-validated active projection selected by the checked pointer.

        Raises:
            AlphaCurrentArtifactReadbackError: The active pointer is absent or its reference differs
                from the identity-derived URI.
        """
        pointer = self.root / "current" / "active-safe-projection.json"
        if not pointer.is_file():
            raise AlphaCurrentArtifactReadbackError("current Alpha safe projection is unavailable")
        payload = json.loads(pointer.read_text(encoding="utf-8"))
        projection_hash = str(payload.get("projection_hash", ""))
        projection_ref = str(payload.get("projection_ref", ""))
        expected_ref = self.uri("current/safe-projections", projection_hash)
        if projection_ref != expected_ref:
            raise AlphaCurrentArtifactReadbackError("current Alpha projection pointer changed")
        return self.load_projection(projection_hash)

    def find_exact(self, request_hash: str) -> PublishedAlphaCurrentRuntime | None:
        """Find and authoritatively read back a publication for one exact numerical request.

        Args:
            request_hash: Exact request selecting a retained marker.

        Returns:
            Verified publication, or None when no marker is registered for that request.
        """
        marker_hash = self.marker_hash_for_request(request_hash)
        return None if marker_hash is None else self.authoritative_readback(marker_hash)

    def marker_hash_for_request(self, request_hash: str) -> str | None:
        """Resolve an exact marker cheaply; authoritative readback remains separate."""
        matches: list[str] = []
        for digest in self.development_category_identities("markers"):
            marker = self.load_marker(digest)
            if marker.request_hash == request_hash:
                matches.append(marker.marker_hash)
        if len(set(matches)) > 1:
            raise AlphaCurrentArtifactReadbackError(
                "multiple current Alpha markers claim a request"
            )
        return matches[0] if matches else None

    @staticmethod
    def _require_binding(condition: bool, detail: str) -> None:
        if not condition:
            raise AlphaCurrentArtifactReadbackError(detail)

    @stage_digests(use_current=True)
    def authoritative_readback(self, marker_hash: str) -> PublishedAlphaCurrentRuntime:
        """Read back the full current publication and reconcile every required parent/child lane.

        Readback checks development folds, candidate report/numerical/score/state/metric lineage,
        viability, optional current qualification, actor decision/proposal/reproducibility and
        selected score availability. Terminal status controls which downstream evidence may be
        exposed; registered non-admission and legacy numerical records follow their explicit
        compatibility rules.

        Args:
            marker_hash: Exact runtime marker selecting the complete retained publication.

        Returns:
            Publication aggregate only after required evidence, row counts/axes and disposition
            rules reconcile.

        Raises:
            AlphaCurrentArtifactReadbackError: Required artifact content or declared
                parent/child/decision/score lineage fails readback.
        """
        marker = self.load_marker(marker_hash)
        candidate_reports = tuple(
            self.load_candidate_report(value) for value in marker.candidate_report_hashes
        )
        catalog_folds = catalog_numerical = None
        named_evidence = {}
        catalog_scores: dict[str, pa.Table] = {}
        if self.catalog_development_reads():
            named_evidence = {
                key: self.load_candidate_fold_evidence(key, verify_score=False)
                for key in dict.fromkeys(
                    key for report in candidate_reports for key in report.fold_evidence_hashes
                )
            }
            catalog_folds, catalog_numerical, catalog_scores = self.read_development_folds(
                marker.development_fold_surface_hashes,
                tuple(
                    fold.numerical_result_hash
                    for fold in named_evidence.values()
                    if fold.numerical_result_hash is not None
                ),
                legacy_scores=tuple(
                    fold.score_chunk
                    for fold in named_evidence.values()
                    if isinstance(fold, LegacyAlphaCandidateFoldEvidence)
                    and fold.score_chunk is not None
                ),
            )
            catalog_scores.update(
                {
                    result.score_chunk.content_hash: scores
                    for result, scores in catalog_numerical.values()
                    if result.score_chunk is not None and scores is not None
                }
            )
        fold_surfaces = tuple(
            self.load_fold_surface(value) if catalog_folds is None else catalog_folds[value][0]
            for value in marker.development_fold_surface_hashes
        )
        candidate_inference_evidence = tuple(
            self.load_candidate_inference_evidence(value)
            for value in marker.candidate_inference_evidence_hashes
        )
        surface = self.load_surface(marker.development_surface_hash)
        viability = self.load_viability(marker.viability_assessment_hash)
        current_stability = (
            self.load_current_stability(marker.current_stability_surface_hash)
            if marker.current_stability_surface_hash
            else None
        )
        current_candidate_scores = tuple(
            self.load_current_candidate_score(value)
            for value in marker.current_candidate_score_child_hashes
        )
        decision = self.load_decision(marker.decision_hash) if marker.decision_hash else None
        reproducibility = (
            self.load_reproducibility(marker.reproducibility_report_hash)
            if marker.reproducibility_report_hash
            else None
        )
        current_score = (
            self.load_current_score(marker.current_score_snapshot_hash)
            if marker.current_score_snapshot_hash
            else None
        )
        proposal = (
            self.load_proposal(decision.authoritative_proposal_hash)
            if decision is not None
            else None
        )
        current_state = (
            self.load_estimator_state(marker.current_estimator_state_hash)
            if marker.current_estimator_state_hash
            else None
        )
        refit_assessment = (
            self.load_refit_assessment(marker.current_refit_assessment_hash)
            if marker.current_refit_assessment_hash
            else None
        )
        fold_surface_by_hash = {value.surface_fold_hash: value for value in fold_surfaces}
        self._require_binding(
            len(fold_surface_by_hash) == len(fold_surfaces),
            "current Alpha fold surface axis is not unique",
        )
        self._require_binding(
            surface.request_hash == marker.request_hash
            and surface.foundation_hash == marker.foundation_hash
            and tuple(value.surface_fold_hash for value in fold_surfaces)
            == marker.development_fold_surface_hashes
            and len(fold_surfaces) == len(surface.fold_commitment_hashes)
            and tuple(value.candidate_id for value in candidate_reports) == surface.candidate_ids
            and tuple(value.candidate_id for value in candidate_inference_evidence)
            == surface.candidate_ids
            and tuple(value.report_hash for value in candidate_reports)
            == marker.candidate_report_hashes
            and tuple(value.evidence_hash for value in candidate_inference_evidence)
            == marker.candidate_inference_evidence_hashes
            and viability.request_hash == marker.request_hash
            and viability.surface_hash == surface.surface_hash,
            "current Alpha parent/child binding changed",
        )
        expected_numerical_surface = seal_current_contract(
            AlphaDevelopmentSurfaceBinding,
            {
                "kind": "AlphaDevelopmentSurfaceBinding",
                "foundation_hash": surface.foundation_hash,
                "logical_panel_hash": surface.logical_panel_hash,
                "logical_semantic_index_hash": surface.logical_semantic_index_hash,
                "causal_outcome_snapshot_hash": surface.causal_outcome_snapshot_hash,
                "listing_set_hash": surface.listing_set_hash,
                "ordered_listing_ids_hash": surface.ordered_listing_ids_hash,
                "ordered_factor_ids_hash": surface.ordered_factor_ids_hash,
                "split_hash": surface.split_hash,
                "fold_commitment_hashes": surface.fold_commitment_hashes,
            },
            "binding_hash",
        )
        for fold_index, fold_surface in enumerate(fold_surfaces):
            self._require_binding(
                fold_surface.request_hash == marker.request_hash
                and fold_surface.development_surface_hash == surface.surface_hash
                and fold_surface.fold_index == fold_index
                and fold_surface.fold_commitment_hash == surface.fold_commitment_hashes[fold_index]
                and fold_surface.validation_chunk.request_hash == marker.request_hash
                and fold_surface.validation_chunk.development_surface_hash == surface.surface_hash
                and fold_surface.validation_chunk.fold_index == fold_index
                and fold_surface.validation_chunk.fold_commitment_hash
                == fold_surface.fold_commitment_hash,
                "current Alpha development fold surface binding changed",
            )

        reports_by_id = {value.candidate_id: value for value in candidate_reports}
        self._require_binding(
            len(reports_by_id) == len(candidate_reports),
            "current Alpha candidate report axis is not unique",
        )
        for candidate_index, (report, inference) in enumerate(
            zip(candidate_reports, candidate_inference_evidence, strict=True)
        ):
            fold_evidence_complete = len(report.fold_evidence_hashes) == len(fold_surfaces)
            registered_non_admission = bool(
                report.status is AlphaCandidateStatus.FAILED
                and not report.fold_evidence_hashes
                and report.failure_codes == ("alpha_research.ols3_required_factors_unavailable",)
            )
            self._require_binding(
                report.request_hash == marker.request_hash
                and report.development_surface_hash == surface.surface_hash
                and report.foundation_hash == marker.foundation_hash
                and report.candidate_card_hash == surface.candidate_card_hashes[candidate_index]
                and report.admitted_fold_count == len(fold_surfaces)
                and (fold_evidence_complete or registered_non_admission)
                and inference.request_hash == marker.request_hash
                and inference.candidate_id == report.candidate_id
                and inference.report_hash == report.report_hash
                and inference.admitted_fold_count == len(fold_surfaces),
                "current Alpha candidate report binding changed",
            )
            folds = tuple(
                self.load_candidate_fold_evidence(value)
                if catalog_folds is None
                else named_evidence[value]
                for value in report.fold_evidence_hashes
            )
            score_hashes: list[str] = []
            estimator_hashes: list[str] = []
            resolved_metrics = []
            successful_fold_count = 0
            scored_row_count = 0
            fold_pairs = (
                () if registered_non_admission else tuple(zip(folds, fold_surfaces, strict=True))
            )
            for fold_index, (fold, fold_surface) in enumerate(fold_pairs):
                self._require_binding(
                    fold.request_hash == marker.request_hash
                    and fold.development_surface_hash == surface.surface_hash
                    and fold.surface_fold_hash == fold_surface.surface_fold_hash
                    and fold.candidate_id == report.candidate_id
                    and fold.candidate_card_hash == report.candidate_card_hash
                    and fold.fold_index == fold_index
                    and fold.fold_commitment_hash == fold_surface.fold_commitment_hash,
                    "current Alpha fold evidence binding changed",
                )
                if isinstance(fold, AlphaCandidateFoldEvidence):
                    numerical = (
                        self.load_candidate_numerical_fold_result(fold.numerical_result_hash)
                        if catalog_numerical is None
                        else catalog_numerical[fold.numerical_result_hash][0]
                    )
                    self._require_binding(
                        numerical.execution_binding_hash == fold.execution_binding_hash
                        and numerical.development_surface_binding_hash
                        == expected_numerical_surface.binding_hash
                        and numerical.candidate_id == fold.candidate_id
                        and numerical.candidate_card_hash == fold.candidate_card_hash
                        and numerical.fold_index == fold.fold_index
                        and numerical.fold_commitment_hash == fold.fold_commitment_hash
                        and numerical.role is report.role,
                        "current Alpha numerical result parent binding changed",
                    )
                    authority: (
                        AlphaCandidateNumericalFoldResult | LegacyAlphaCandidateFoldEvidence
                    ) = numerical
                elif fold.numerical_result_hash is not None:
                    numerical = (
                        self.load_candidate_numerical_fold_result(fold.numerical_result_hash)
                        if catalog_numerical is None
                        else catalog_numerical[fold.numerical_result_hash][0]
                    )
                    self._require_binding(
                        numerical.execution_binding_hash == fold.execution_binding_hash
                        and numerical.development_surface_binding_hash
                        == expected_numerical_surface.binding_hash
                        and numerical.candidate_id == fold.candidate_id
                        and numerical.candidate_card_hash == fold.candidate_card_hash
                        and numerical.fold_index == fold.fold_index
                        and numerical.fold_commitment_hash == fold.fold_commitment_hash
                        and fold.restates(numerical),
                        "legacy Alpha numerical result parent binding changed",
                    )
                    authority = numerical
                else:
                    self._require_binding(
                        fold.role is report.role,
                        "legacy Alpha fold role binding changed",
                    )
                    authority = fold
                resolved_metrics.append(authority.metrics)
                if authority.metrics is not None:
                    self._require_binding(
                        authority.metrics.fold_index == fold_index,
                        "current Alpha fold metrics binding changed",
                    )
                if authority.fit_ledger is not None:
                    self._require_binding(
                        authority.fit_ledger.candidate_id == report.candidate_id
                        and authority.fit_ledger.fold_index == fold_index,
                        "current Alpha fit ledger binding changed",
                    )
                if authority.status is AlphaCandidateStatus.SUCCEEDED:
                    successful_fold_count += 1
                    assert authority.score_chunk is not None
                    if isinstance(authority.score_chunk, AlphaNumericalDevelopmentScoreChunkRef):
                        self._require_binding(
                            authority.score_chunk.candidate_id == report.candidate_id
                            and authority.score_chunk.candidate_card_hash
                            == report.candidate_card_hash
                            and authority.score_chunk.fold_index == fold_index
                            and authority.score_chunk.fold_commitment_hash
                            == fold_surface.fold_commitment_hash
                            and authority.score_chunk.row_count
                            == fold_surface.validation_chunk.row_count,
                            "current Alpha numerical score/validation surface rows changed",
                        )
                        score_table = (
                            self.resolve_numerical_score_chunk(authority.score_chunk)
                            if catalog_folds is None
                            else catalog_scores[authority.score_chunk.content_hash]
                        )
                    else:
                        self._require_binding(
                            authority.score_chunk.request_hash == marker.request_hash
                            and authority.score_chunk.development_surface_hash
                            == surface.surface_hash
                            and authority.score_chunk.candidate_id == report.candidate_id
                            and authority.score_chunk.candidate_card_hash
                            == report.candidate_card_hash
                            and authority.score_chunk.fold_index == fold_index
                            and authority.score_chunk.fold_commitment_hash
                            == fold_surface.fold_commitment_hash
                            and authority.score_chunk.row_count
                            == fold_surface.validation_chunk.row_count,
                            "current Alpha score/validation surface rows changed",
                        )
                        score_table = (
                            self.resolve_candidate_score_chunk(authority.score_chunk)
                            if catalog_folds is None
                            else catalog_scores[authority.score_chunk.content_hash]
                        )
                    scored_row_count += count_scored_development_rows(score_table["availability"])
                    score_hashes.append(authority.score_chunk.content_hash)
                if authority.estimator_state_hash is not None:
                    state = self.load_any_development_estimator_state(
                        authority.estimator_state_hash
                    )
                    if isinstance(state, AlphaDevelopmentEstimatorState):
                        self._require_binding(
                            state.candidate_id == report.candidate_id
                            and state.candidate_card_hash == report.candidate_card_hash
                            and state.fold_index == fold_index
                            and state.fold_commitment_hash == fold_surface.fold_commitment_hash
                            and stage_axis_digest("alpha-readback-factor", state.ordered_factor_ids)
                            == surface.ordered_factor_ids_hash,
                            "current Alpha numerical estimator binding changed",
                        )
                    else:
                        self._require_binding(
                            state.request_hash == marker.request_hash
                            and state.candidate_id == report.candidate_id
                            and state.scope == "DEVELOPMENT_FOLD"
                            and state.fold_index == fold_index
                            and stage_axis_digest("alpha-readback-factor", state.ordered_factor_ids)
                            == surface.ordered_factor_ids_hash,
                            "current Alpha development estimator binding changed",
                        )
                    estimator_hashes.append(state.state_hash)
            self._require_binding(
                tuple(score_hashes) == inference.score_chunk_hashes
                and tuple(estimator_hashes) == report.estimator_state_hashes
                and tuple(estimator_hashes) == inference.estimator_state_hashes
                and successful_fold_count == inference.successful_fold_count
                and scored_row_count == inference.scored_row_count,
                "current Alpha candidate inference lineage changed",
            )
            if report.metrics is not None:
                self._require_binding(
                    report.metrics.candidate_id == report.candidate_id
                    and tuple(resolved_metrics) == report.metrics.fold_metrics
                    and report.metrics.scored_row_count == inference.scored_row_count
                    and report.metrics.common_surface_row_count
                    == inference.common_surface_row_count,
                    "current Alpha candidate metrics lineage changed",
                )
            else:
                self._require_binding(
                    inference.common_surface_row_count == 0,
                    "failed Alpha candidate exposes successful inference evidence",
                )

        regularized_ids = tuple(
            value.candidate_id
            for value in candidate_reports
            if value.role in {AlphaCandidateRole.REGULARIZED_ALPHA, AlphaCandidateRole.MODEL_ALPHA}
        )
        self._require_binding(
            tuple(value.candidate_id for value in viability.candidates) == regularized_ids
            and viability.benchmark_candidate_id in reports_by_id
            and reports_by_id[viability.benchmark_candidate_id].role
            is AlphaCandidateRole.BENCHMARK,
            "current Alpha viability candidate surface changed",
        )

        if current_stability is not None:
            qualifications_by_id = {
                value.candidate_id: value for value in current_stability.candidates
            }
            viability_by_id = {value.candidate_id: value for value in viability.candidates}
            scores_by_id = {value.candidate_id: value for value in current_candidate_scores}
            self._require_binding(
                current_stability.request_hash == marker.request_hash
                and current_stability.viability_assessment_hash == viability.assessment_hash
                and tuple(qualifications_by_id) == viability.admissible_candidate_ids
                and tuple(scores_by_id) == current_stability.dual_qualified_candidate_ids,
                "current Alpha stability surface binding changed",
            )
            for candidate_id, qualification in qualifications_by_id.items():
                state = self.load_estimator_state(qualification.current_state_hash)
                assessment = self.load_refit_assessment(qualification.stability_assessment_hash)
                child = scores_by_id.get(candidate_id)
                current_sessions = tuple(
                    value.formation_session for value in state.validation_session_statistics
                )
                child_rows_valid = True
                if child is not None:
                    child_table = self.resolve_current_candidate_score_chunk(child.chunk)
                    child_rows_valid = (
                        tuple(child_table["formation_session"].to_pylist())
                        == (child.formation_session,) * len(child.ordered_listing_ids)
                        and tuple(str(value) for value in child_table["listing_id"].to_pylist())
                        == child.ordered_listing_ids
                    )
                self._require_binding(
                    qualification.development_candidate_hash
                    == viability_by_id[candidate_id].candidate_hash
                    and state.request_hash == marker.request_hash
                    and state.candidate_id == candidate_id
                    and state.scope == "CURRENT_REFIT"
                    and stage_axis_digest("alpha-readback-factor", state.ordered_factor_ids)
                    == surface.ordered_factor_ids_hash
                    and current_sessions == (current_stability.formation_session,)
                    and assessment.request_hash == marker.request_hash
                    and assessment.selected_candidate_id == candidate_id
                    and assessment.current_state_hash == state.state_hash
                    and assessment.development_state_hashes
                    == reports_by_id[candidate_id].estimator_state_hashes
                    and assessment.passed == qualification.stable
                    and (
                        (child is None and not qualification.stable)
                        or (
                            child is not None
                            and child.child_hash == qualification.current_score_child_hash
                            and child.request_hash == marker.request_hash
                            and child.foundation_hash == marker.foundation_hash
                            and child.logical_panel_hash == surface.logical_panel_hash
                            and child.estimator_state_hash == state.state_hash
                            and child.stability_assessment_hash == assessment.assessment_hash
                            and child.formation_session == current_stability.formation_session
                            and child.training_cutoff == current_stability.training_cutoff
                            and canonical_hash(child.ordered_listing_ids)
                            == surface.ordered_listing_ids_hash
                            and child_rows_valid
                        )
                    ),
                    "current Alpha candidate stability lineage changed",
                )
        else:
            self._require_binding(
                not current_candidate_scores,
                "legacy Alpha runtime exposes unbound current candidate scores",
            )

        if decision is None:
            self._require_binding(
                proposal is None and reproducibility is None,
                "current Alpha decision sidecars are incomplete",
            )
        else:
            assert proposal is not None
            self._require_binding(
                decision.request_hash == marker.request_hash
                and decision.viability_assessment_hash == viability.assessment_hash
                and proposal.proposal_hash == decision.authoritative_proposal_hash
                and proposal.viability_assessment_hash == viability.assessment_hash
                and proposal.action is decision.action
                and proposal.selected_candidate_id == decision.selected_candidate_id
                and proposal.reason_code == decision.reason_code
                and proposal.observed_candidate_ids
                == (
                    current_stability.dual_qualified_candidate_ids
                    if current_stability is not None
                    else tuple(value.candidate_id for value in viability.candidates)
                )
                and reproducibility is not None
                and reproducibility.decision_hash == decision.decision_hash
                and reproducibility.viability_assessment_hash == viability.assessment_hash
                and reproducibility.samples[0].proposal_hash == proposal.proposal_hash
                and reproducibility.samples[0].decision_surface_hash
                == canonical_hash(
                    proposal.model_dump(mode="json", exclude={"invocation_token", "proposal_hash"})
                ),
                "current Alpha decision/proposal lineage changed",
            )
            if decision.selected_candidate_id is not None:
                self._require_binding(
                    decision.selected_candidate_id
                    in (
                        current_stability.dual_qualified_candidate_ids
                        if current_stability is not None
                        else viability.admissible_candidate_ids
                    ),
                    "current Alpha decision selected an inadmissible candidate",
                )

        self._require_binding(
            (current_state is None) == (refit_assessment is None),
            "current Alpha refit state/assessment pair is incomplete",
        )
        if current_state is not None and refit_assessment is not None:
            self._require_binding(
                decision is not None
                and decision.selected_candidate_id is not None
                and current_state.request_hash == marker.request_hash
                and current_state.candidate_id == decision.selected_candidate_id
                and current_state.scope == "CURRENT_REFIT"
                and current_state.fold_index is None
                and stage_axis_digest("alpha-readback-factor", current_state.ordered_factor_ids)
                == surface.ordered_factor_ids_hash
                and refit_assessment.request_hash == marker.request_hash
                and refit_assessment.selected_candidate_id == decision.selected_candidate_id
                and refit_assessment.current_state_hash == current_state.state_hash
                and refit_assessment.development_state_hashes
                == reports_by_id[decision.selected_candidate_id].estimator_state_hashes,
                "current Alpha refit lineage changed",
            )

        if current_score is not None:
            score_table = self.resolve_current_score_chunk(current_score.chunk)
            score_listing_ids = tuple(str(value) for value in score_table["listing_id"].to_pylist())
            score_sessions = tuple(score_table["formation_session"].to_pylist())
            score_availability = tuple(
                str(value) for value in score_table["availability"].to_pylist()
            )
            availability_counts = {
                key: score_availability.count(key) for key in current_score.availability_counts
            }
            self._require_binding(
                decision is not None
                and decision.selected_candidate_id is not None
                and current_state is not None
                and refit_assessment is not None
                and refit_assessment.passed
                and current_score.request_hash == marker.request_hash
                and current_score.foundation_hash == marker.foundation_hash
                and current_score.logical_panel_hash == surface.logical_panel_hash
                and current_score.selected_candidate_id == decision.selected_candidate_id
                and current_score.decision_hash == decision.decision_hash
                and current_score.estimator_state_hash == current_state.state_hash
                and current_score.stability_assessment_hash == refit_assessment.assessment_hash
                and canonical_hash(current_score.ordered_listing_ids)
                == surface.ordered_listing_ids_hash
                and score_listing_ids == current_score.ordered_listing_ids
                and all(value == current_score.formation_session for value in score_sessions)
                and availability_counts == current_score.availability_counts,
                "current Alpha score lineage changed",
            )

        if marker.disposition == "CURRENT_SCORE_PUBLISHED":
            self._require_binding(
                current_score is not None,
                "current Alpha ready marker lacks a verified score",
            )
        elif marker.disposition == "NO_ADMISSIBLE_ALPHA_MODEL":
            self._require_binding(
                viability.disposition == "NO_ADMISSIBLE_ALPHA_MODEL"
                and decision is None
                and current_state is None
                and current_score is None,
                "current Alpha no-model marker contains downstream decisions",
            )
        elif marker.disposition == "NO_STABLE_CURRENT_ALPHA_MODEL":
            self._require_binding(
                current_stability is not None
                and not current_stability.dual_qualified_candidate_ids
                and decision is None
                and current_score is None,
                "current Alpha no-stable-model marker contains downstream decisions",
            )
        else:
            self._require_binding(
                current_score is None,
                "blocked current Alpha marker exposes a score",
            )
        return PublishedAlphaCurrentRuntime(
            marker=marker,
            marker_ref=self.uri("current/markers", marker.marker_hash),
            surface=surface,
            fold_surfaces=fold_surfaces,
            candidate_reports=candidate_reports,
            candidate_inference_evidence=candidate_inference_evidence,
            viability=viability,
            current_stability=current_stability,
            current_candidate_scores=current_candidate_scores,
            decision=decision,
            reproducibility=reproducibility,
            current_score=current_score,
        )


def build_current_candidate_score_child(
    *,
    request_hash: str,
    foundation_hash: str,
    logical_panel_hash: str,
    candidate_id: str,
    estimator_state: AlphaEstimatorState,
    assessment: CurrentRefitStabilityAssessment,
    formation_session: date,
    training_cutoff: date,
    ordered_listing_ids: tuple[str, ...],
    table: pa.Table,
    store: AlphaCurrentArtifactStore,
) -> AlphaCurrentCandidateScoreChild:
    """Publish a candidate formation chunk and seal its exact score-child lineage.

    Args:
        request_hash: Exact request identity.
        foundation_hash: Admitted Foundation identity.
        logical_panel_hash: Logical source Panel identity.
        candidate_id: Candidate owning these scores.
        estimator_state: Retained current estimator whose state_hash is bound.
        assessment: Refit-stability assessment whose identity is bound.
        formation_session: Published score formation.
        training_cutoff: Causal fitted-history cutoff no later than formation.
        ordered_listing_ids: Exact listing axis.
        table: Canonical score table to publish and verify.
        store: Current artifact publication/readback owner.

    Returns:
        Sealed current candidate-score child with its persisted chunk reference.

    Raises:
        ValueError: Score rows or sealed child consistency violate the declared boundary.
        AlphaCurrentArtifactReadbackError: Persisted score chunk fails verification.
    """
    chunk = store.publish_current_candidate_score_chunk(
        table,
        request_hash=request_hash,
        foundation_hash=foundation_hash,
        logical_panel_hash=logical_panel_hash,
        candidate_id=candidate_id,
        estimator_state_hash=estimator_state.state_hash,
        stability_assessment_hash=assessment.assessment_hash,
        formation_session=formation_session,
        ordered_listing_ids=ordered_listing_ids,
    )
    return seal_current_contract(
        AlphaCurrentCandidateScoreChild,
        {
            "kind": "AlphaCurrentCandidateScoreChild",
            "request_hash": request_hash,
            "foundation_hash": foundation_hash,
            "logical_panel_hash": logical_panel_hash,
            "candidate_id": candidate_id,
            "estimator_state_hash": estimator_state.state_hash,
            "stability_assessment_hash": assessment.assessment_hash,
            "formation_session": formation_session,
            "training_cutoff": training_cutoff,
            "ordered_listing_ids": ordered_listing_ids,
            "chunk": chunk,
        },
        "child_hash",
    )


__all__ = [
    "AlphaCurrentArtifactReadbackError",
    "AlphaCurrentArtifactStore",
    "PublishedAlphaCurrentRuntime",
    "build_current_candidate_score_child",
    "count_scored_development_rows",
]
