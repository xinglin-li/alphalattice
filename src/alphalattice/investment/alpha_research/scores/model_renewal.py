"""Bounded model renewal over the existing Alpha numerical and artifact owners.

The source is a sealed, local observation/label snapshot. No calendar, Provider,
workspace pointer, portfolio state or task runtime is owned by this module.
"""

from __future__ import annotations

import copy
import json
from collections import deque
from collections.abc import Callable, Iterable, Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field
from datetime import date
from functools import partial
from itertools import groupby
from pathlib import Path
from typing import Any, Literal, Self, cast

import numpy as np
import numpy.typing as npt
from pydantic import Field, model_validator

from alphalattice.capabilities.alpha_modeling.adapters.lightgbm_chronological import (
    chronological_lightgbm_booster_cache,
    chronological_lightgbm_booster_memo,
)
from alphalattice.capabilities.alpha_modeling.adapters.lightgbm_dynamic_panel import (
    DYNAMIC_PANEL_LIGHTGBM_ADAPTER_ID,
    build_dynamic_panel_lightgbm_recipe,
    build_dynamic_panel_lightgbm_search_domain,
)
from alphalattice.capabilities.alpha_modeling.catalog import AlphaModelCatalog
from alphalattice.capabilities.alpha_modeling.contracts import (
    AlphaEstimatorContent,
    AlphaFitProvenanceReceipt,
    AlphaModelFitSidecar,
    AlphaModelRecipeEnvelope,
    BoundAlphaModelFitInput,
    BoundAlphaTrainingInput,
    alpha_model_array_content_hash,
    alpha_model_array_content_hashes,
)
from alphalattice.capabilities.alpha_modeling.extension import ALPHA_MODELS
from alphalattice.capabilities.alpha_modeling.runtime.service import (
    AlphaModelFitExecutionResult,
    AlphaModelRuntimeService,
)
from alphalattice.capabilities.domain_contracts.bounded_memo import stage_canonical_digest
from alphalattice.capabilities.domain_contracts.host_stop import checkpoint, stop_requested
from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.capabilities.domain_contracts.spans import span, spanned
from alphalattice.control.workspace_runtime.content_store import (
    full_proof,
    verified_array_read_scope,
    verified_request_proof,
    verified_request_value,
    verified_source_value,
    verify_source_checks,
)
from alphalattice.foundation.data_layer import history_arrays
from alphalattice.foundation.data_layer.array_uses import LABEL, SCORE, TRAINING_SET
from alphalattice.foundation.data_layer.arrays import (
    immutable_npz_arrays,
    iter_immutable_npz_arrays,
    npz_bytes,
)
from alphalattice.investment.alpha_research.experiments.development_artifacts import (
    AlphaDevelopmentArtifactStore,
    lifecycle_read_memo,
    lifecycle_verification_scope,
    verify_lifecycle_binding,
)
from alphalattice.investment.alpha_research.inputs.frozen_price_volume import (
    FrozenPriceVolumeInputs,
    prepare_frozen_price_volume_history,
)
from alphalattice.investment.alpha_research.inputs.panel_feature_materialization import (
    _fit_temporal_scale,
    apply_frozen_temporal_scale,
    preflight_panel_training_support,
)
from alphalattice.investment.alpha_research.inputs.panel_feature_views import (
    PanelFeaturePreflight,
    PanelFeatureSourceArrays,
)
from alphalattice.investment.alpha_research.publication.artifacts import AlphaCurrentArtifactStore
from alphalattice.investment.alpha_research.publication.contracts import (
    FrozenScoreObservationSnapshot,
)
from alphalattice.investment.alpha_research.scores.frozen_inference import (
    AdmittedFrozenInference,
    ComponentFeatureHistory,
    FrozenMarketScale,
    admit_frozen_inference,
    component_feature_surfaces,
)
from alphalattice.investment.alpha_research.scores.heterogeneous_product import (
    INSTALLED_HETEROGENEOUS_ALPHA_STRATEGY,
    HeterogeneousAlphaComponentRecipe,
    component_recipe_is_current,
    is_installed_component,
    is_study_component,
)
from alphalattice.investment.alpha_research.scores.heterogeneous_replay import (
    AlphaRuntimeHeterogeneousPredictionOwner,
)
from alphalattice.investment.alpha_research.scores.product_lifecycle import (
    AlphaLifecycleError,
    AlphaModelLifecycleRecipe,
    ResolvedAlphaRefitPlan,
    _LifecycleContract,
    resolve_alpha_refit_plan,
)
from alphalattice.investment.alpha_research.scores.product_replay import (
    AlphaProductScoreProjection,
    HeterogeneousComponentScoringRecipe,
    HeterogeneousFormationScoreInput,
    HeterogeneousLiveModel,
    HeterogeneousPredictionRequests,
    HeterogeneousScoringError,
    HeterogeneousVintageFeatureSurface,
    _heterogeneous_candidate,
    score_heterogeneous_component,
)
from alphalattice.investment.alpha_research.targets.component_training import (
    compile_frozen_component_training_targets,
)
from alphalattice.kernel.execution import (
    CANCELLED,
    ExecutionStopped,
    KeptCalls,
    KeptWorkerAdmission,
    execution_port,
)
from alphalattice.kernel.identity import (
    BLAKE3_PATTERN,
    blake3_filename,
    identity_blake3,
    is_blake3,
    tagged_blake3,
)

type FloatArray = npt.NDArray[np.float64]


@contextmanager
def verified_lifecycle_admissions() -> Iterator[None]:
    """Share lifecycle admission, child, and fit proofs in one operation.

    ``admit_component_inference`` proves an admission from its bytes: the
    training observations and every prepared refit's arrays are read and their
    content hashes re-derived, the initial children re-read. One Host operation
    -- a readback, an exact-reuse RUN, one Task stage -- asks that of the same
    admission a dozen times, because every score verification re-admits the
    authority the score captured, and each answer re-reads the same hundreds of
    megabytes. Inside this scope the proof is performed once per (store, path,
    expected hash) and the verified contract reused for the rest of the
    operation; a fresh inference wrapper is still built per call, so the
    per-formation fit and prediction counters a score seals start at zero as
    before. The scope is the operation that read the bytes: it is
    entered by the Host at one request or one Task stage and released with it,
    never kept across requests.
    """
    with verified_array_read_scope(), lifecycle_verification_scope():
        yield


def _array_file(
    store: AlphaDevelopmentArtifactStore, use: str, **arrays: npt.NDArray[np.generic]
) -> str:
    """Keep arrays as one lane of the lifecycle, whose layout holds several uses."""
    with span("serialize", "lifecycle_npz"):
        payload = npz_bytes(arrays)
    return str(
        store._publish_packed_bytes(category="current/lifecycle-arrays", payload=payload, use=use)
    )


def _arrays(store: AlphaDevelopmentArtifactStore, identity: str) -> dict[str, FloatArray]:
    values, _ = store._frozen_arrays_with_identity("lifecycle-arrays", identity)
    return values


def _verify_arrays(store: AlphaDevelopmentArtifactStore, identity: str) -> None:
    """Retain an admission's complete structural proof, without packed or decoded bytes."""

    def check() -> None:
        payload, file_identity = store._frozen_payload_with_identity("lifecycle-arrays", identity)

        def decode() -> None:
            for _, value in iter_immutable_npz_arrays(payload):
                del value  # Complete each member's proof before decoding the next.

        verified_request_proof(
            ("lifecycle-npz-proof-v1", str(store.root), identity, *file_identity), decode
        )

    verified_source_value(
        ("lifecycle-npz-proof", str(store.root), identity),
        (store._packed_source_path("lifecycle-arrays", identity),),
        check,
        nbytes=0,
    )


def read_training_prices(
    store: AlphaDevelopmentArtifactStore,
    observation_hash: str,
    *,
    formula_ids: frozenset[str] | None = None,
) -> FrozenPriceVolumeInputs:
    """Resolve immutable observation values without exposing current publication operations."""
    return AlphaCurrentArtifactStore(store.root.parent).load_frozen_observations(
        observation_hash, formula_ids=formula_ids
    )


def read_training_axes(
    store: AlphaDevelopmentArtifactStore, observation_hash: str
) -> FrozenScoreObservationSnapshot:
    """The sessions and listings of immutable observations whose bodies are proved, with none
    of their values read (`read_training_prices`)."""
    return AlphaCurrentArtifactStore(store.root.parent).read_verified_observation_axes(
        observation_hash
    )


def copy_training_observations(
    source: AlphaDevelopmentArtifactStore,
    target: AlphaDevelopmentArtifactStore,
    observations: AlphaTrainingObservations,
    *,
    formula_ids: frozenset[str],
) -> FrozenPriceVolumeInputs:
    """Copy retained observation/label payloads and metadata into another lifecycle store.

    Args:
        source: Existing development artifact store with the sealed observation and lifecycle
            arrays.
        target: Caller-owned destination store for exact imported records/payloads.
        observations: Declared lifecycle training-observation record to import.
        formula_ids: Formula columns the caller keeps in memory. The imported arrays are complete.

    Returns:
        Model-validated original price/volume inputs read back before copying.
    """
    current = AlphaCurrentArtifactStore(source.root.parent)
    snapshot, original = current.load_frozen_observation(
        observations.observation_hash, formula_ids=formula_ids
    )
    target._publish("frozen-observation-snapshots", snapshot, "snapshot_hash")
    for category, identity, use in (
        *(("frozen-observation-arrays", block, None) for block in snapshot.array_files),
        ("lifecycle-arrays", observations.array_file_hash, LABEL),
    ):
        target.import_packed(source, category=category, content_hash=identity, use=use)
    target._publish("lifecycle-training-observations", observations, "content_hash")
    return original


class AlphaTrainingObservations(_LifecycleContract):
    """A target owner's labels, availability axis and independent observation seal."""

    purpose: Literal["POST_OBSERVED_MODEL_RENEWAL_QA"] = "POST_OBSERVED_MODEL_RENEWAL_QA"
    observation_hash: str = Field(pattern=BLAKE3_PATTERN)
    target_method_id: str
    target_authority_hash: str = Field(pattern=BLAKE3_PATTERN)
    label_available_sessions: tuple[date | None, ...]
    array_file_hash: str = Field(pattern=BLAKE3_PATTERN)
    training_support_hash: str | None = Field(
        default=None, pattern=BLAKE3_PATTERN, exclude_if=lambda v: v is None
    )


def publish_training_observations(
    store: AlphaCurrentArtifactStore,
    *,
    observation_hash: str,
    target_method_id: str,
    target_authority_hash: str,
    label_available_sessions: tuple[date | None, ...],
    targets: FloatArray,
    eligible: npt.NDArray[np.bool_],
    training_support_hash: str | None = None,
) -> AlphaTrainingObservations:
    """Publish dated targets and eligibility with explicit label-availability authority.

    Every available label matures after its source formation. Unavailable dates cannot carry finite
    targets, and requested eligibility cannot leave a declared reference population.

    Args:
        store: Current artifact publication/readback owner.
        observation_hash: Exact frozen observation selecting source axes.
        target_method_id: Declared lifecycle target method.
        target_authority_hash: Exact source target authority identity.
        label_available_sessions: Availability date or explicit absence for each formation.
        targets: Float64 formation-by-listing targets.
        eligible: Boolean target/support eligibility on the same axis.
        training_support_hash: Optional admitted training-support identity.

    Returns:
        Sealed training observations selecting the persisted target/eligibility arrays.

    Raises:
        AlphaLifecycleError: Target/eligibility axes or dtypes, availability clocks, unavailable
            labels or reference-population support are invalid.
    """
    return _training_observations(
        store,
        (observation_hash, store.load_frozen_observations(observation_hash)),
        target_method_id=target_method_id,
        target_authority_hash=target_authority_hash,
        label_available_sessions=label_available_sessions,
        targets=targets,
        eligible=eligible,
        training_support_hash=training_support_hash,
    )


def _training_observations(
    store: AlphaCurrentArtifactStore,
    observed: tuple[str, FrozenPriceVolumeInputs],
    *,
    target_method_id: str,
    target_authority_hash: str,
    label_available_sessions: tuple[date | None, ...],
    targets: FloatArray,
    eligible: npt.NDArray[np.bool_],
    training_support_hash: str | None,
) -> AlphaTrainingObservations:
    """`publish_training_observations` over an observation's hash and its value together: read
    back by that hash, or the value its caller has just published under it."""
    observation_hash, source = observed
    shape = (len(source.formation_sessions), len(source.ordered_listing_ids))
    if (
        targets.shape != shape
        or targets.dtype != np.float64
        or eligible.shape != shape
        or eligible.dtype != np.bool_
        or len(label_available_sessions) != len(source.formation_sessions)
        or any(
            end is not None and end <= start
            for start, end in zip(source.formation_sessions, label_available_sessions, strict=True)
        )
    ):
        raise AlphaLifecycleError("alpha_research.training_observations_axis_invalid")
    if any(
        end is None and np.isfinite(targets[i]).any()
        for i, end in enumerate(label_available_sessions)
    ):
        raise AlphaLifecycleError("alpha_research.training_observations_unavailable_labels")
    if source.reference_eligible is not None and np.any(eligible & ~source.reference_eligible):
        raise AlphaLifecycleError("alpha_research.training_rows_outside_reference")
    value = AlphaTrainingObservations.create(
        observation_hash=observation_hash,
        target_method_id=target_method_id,
        target_authority_hash=target_authority_hash,
        label_available_sessions=label_available_sessions,
        array_file_hash=_array_file(store, LABEL, targets=targets, eligible=eligible),
        training_support_hash=training_support_hash,
    )
    store._publish("lifecycle-training-observations", value, "content_hash")
    return value


@dataclass(frozen=True, slots=True)
class ResolvedPanelTrainingSupport:
    """Common support and row mask for one resolved immutable training view."""

    training: PanelFeatureSourceArrays
    preflight: PanelFeaturePreflight
    common_rows: npt.NDArray[np.bool_]


def resolve_panel_training_support(
    root: Path, training: PanelFeatureSourceArrays
) -> ResolvedPanelTrainingSupport:
    """Resolve the common support using the exact training view's numerical inputs."""
    # The common support reads this exact training view, independently of the
    # component's target method and its subsequent price-volume feature axis.
    arrays = (
        *np.moveaxis(training.raw_formula_values, -1, 0),
        training.total_return_target_z,
        training.raw_log_execution_returns,
        training.raw_simple_execution_returns,
        training.sector_context_values,
        training.market_context_values,
    )
    # Each distinct content is hashed once: two arrays of a view can hold equal bytes.
    hashes = alpha_model_array_content_hashes(
        arrays if training.reference_eligible is None else (*arrays, training.reference_eligible)
    )
    preflight, common_rows = verified_request_value(
        (
            "common-panel-training-support",
            root,
            tuple(sorted(training.source_identity_hashes.items())),
            training.formation_sessions,
            training.holding_end_sessions,
            training.ordered_listing_ids,
            training.ordered_factor_ids,
            training.absolute_state_factor_ids,
            training.ordered_sector_ids,
            tuple(sorted(training.sector_by_listing_id.items())),
            getattr(training.sector_by_listing_id, "reclassifications", ()),
            hashes[: len(arrays)],
            None if training.reference_eligible is None else hashes[-1],
        ),
        lambda: preflight_panel_training_support(training),
        nbytes=lambda val: val[1].nbytes + len(val[0].model_dump_json()),
        copy_mutable=True,
    )
    return ResolvedPanelTrainingSupport(training, preflight, common_rows)


def publish_component_training_observations(
    store: AlphaCurrentArtifactStore,
    *,
    component: HeterogeneousAlphaComponentRecipe,
    source: FrozenPriceVolumeInputs,
    training: PanelFeatureSourceArrays,
    resolved_support: ResolvedPanelTrainingSupport | None = None,
    compiled: tuple[FloatArray, tuple[date | None, ...]] | None = None,
    predecessor: str | None = None,
) -> AlphaTrainingObservations:
    """Prepare the frozen training support, not just the selected Feature mask.

    The research source's common sparse-view mask is a separate obligation from
    the component's 18/20 inputs. Dropping it admits extra historical rows even
    when every selected model column is finite. With the ``predecessor`` snapshot a renewal
    extends, the blocks this source repeats exactly are linked by their identities and only
    the rest is encoded (`AlphaCurrentArtifactStore.publish_frozen_observations`).
    """
    n = len(training.formation_sessions)
    if (
        source.formation_sessions[:n] != training.formation_sessions
        or source.ordered_listing_ids != training.ordered_listing_ids
        or dict(source.sector_by_listing_id) != dict(training.sector_by_listing_id)
        or getattr(source.sector_by_listing_id, "reclassifications", ())
        != getattr(training.sector_by_listing_id, "reclassifications", ())
        or (source.reference_eligible is None) != (training.reference_eligible is None)
        or (
            source.reference_eligible is not None
            and not np.array_equal(source.reference_eligible[:n], training.reference_eligible)
        )
    ):
        raise AlphaLifecycleError("alpha_research.training_source_axes_disagree")
    if resolved_support is None:
        resolved_support = resolve_panel_training_support(store.root, training)
    elif resolved_support.training is not training:
        raise AlphaLifecycleError("alpha_research.training_support_view_mismatch")
    support, common_rows = resolved_support.preflight, resolved_support.common_rows
    # The caller's targets, when it compiled the component's own method over these inputs.
    values, ends = compiled or compile_frozen_component_training_targets(
        source=source,
        formation_sessions=training.formation_sessions,
        holding_end_sessions=training.holding_end_sessions,
        raw_log_returns=training.raw_log_execution_returns,
        simple_returns=training.raw_simple_execution_returns,
        target_method_id=component.target_recipe,
        reference_eligible=(
            source.reference_eligible[:n] if source.reference_eligible is not None else None
        ),
        nominal_member_count=(
            source.nominal_member_count[:n] if source.nominal_member_count is not None else None
        ),
    )
    shape = (len(source.formation_sessions), len(source.ordered_listing_ids))
    targets: FloatArray = np.full(shape, np.nan, dtype=np.float64)
    eligible: npt.NDArray[np.bool_] = np.zeros(shape, dtype=np.bool_)
    targets[:n], eligible[:n] = values, common_rows
    snapshot = store.publish_frozen_observations(
        source, disposition="RECORDED_INPUT_QA", predecessor=predecessor
    )
    store._publish("lifecycle-training-support", support, "preflight_hash")
    return _training_observations(
        store,
        (snapshot.snapshot_hash, source),
        target_method_id=component.target_recipe,
        target_authority_hash=canonical_hash(
            {"source": dict(training.source_identity_hashes), "method": component.target_recipe}
        ),
        label_available_sessions=(*ends, *((None,) * (shape[0] - n))),
        targets=targets,
        eligible=eligible,
        training_support_hash=support.preflight_hash,
    )


class AlphaPreparedRefit(_LifecycleContract):
    """Bind one resolved causal refit plan to prepared row/value authority and market scaling."""

    plan: ResolvedAlphaRefitPlan
    observations_hash: str = Field(pattern=BLAKE3_PATTERN)
    array_file_hash: str = Field(pattern=BLAKE3_PATTERN)
    training_binding_hash: str = Field(pattern=BLAKE3_PATTERN)
    row_axis_hash: str = Field(pattern=BLAKE3_PATTERN)
    row_count: int = Field(ge=1)
    market_scale: FrozenMarketScale

    @model_validator(mode="after")  # type: ignore[untyped-decorator]
    def validate_preparation(self) -> Self:
        """Require exact observation, vintage and training-session preparation lineage.

        Returns:
            This contract after its declared consistency checks.

        Raises:
            AlphaLifecycleError: Plan/scaler source bindings, scaler vintage or scaler training
                sessions differ from the prepared plan.
        """
        if (
            self.plan.source_binding_hash != self.observations_hash
            or self.market_scale.source_binding_hash != self.observations_hash
            or self.market_scale.vintage != self.plan.vintage
            or self.market_scale.training_sessions != self.plan.training_sessions
        ):
            raise AlphaLifecycleError("alpha_research.refit_preparation_binding_invalid")
        return self

    def child_operation(self, *, recipe_hash: str, numerical_binding_hash: str) -> str:
        """Hash one prepared-input, recipe and numerical-owner fit operation.

        Args:
            recipe_hash: Exact child model recipe.
            numerical_binding_hash: Installed result-deciding numerical owner identity.

        Returns:
            Canonical ordered prepared-content/recipe/numerical operation identity.
        """
        return str(canonical_hash([self.content_hash, recipe_hash, numerical_binding_hash]))


@dataclass(frozen=True)
class AlphaRefitPrices:
    """One component's training prices and their price-volume history, read and computed once.

    The history runs through ``through``. A vintage whose last training session is no later
    reads its own rows from it: the pass is causal row by row
    (`prepare_frozen_price_volume_history`), so those rows are the ones its own pass computes.
    """

    observation_hash: str
    ordered_feature_ids: tuple[str, ...]
    through: date
    source: FrozenPriceVolumeInputs
    history: FloatArray


def read_alpha_refit_prices(
    store: AlphaDevelopmentArtifactStore,
    observations: AlphaTrainingObservations,
    *,
    ordered_feature_ids: tuple[str, ...],
    through: date,
) -> AlphaRefitPrices:
    """The training prices of ``observations`` and their history through ``through``."""
    with span("read", "training_prices"):
        source = read_training_prices(
            store, observations.observation_hash, formula_ids=refit_formula_ids(ordered_feature_ids)
        )
    with span("features", "price_volume_history"):
        history = prepare_frozen_price_volume_history(
            source, ordered_feature_ids=ordered_feature_ids, through=through
        )
    return AlphaRefitPrices(
        observation_hash=observations.observation_hash,
        ordered_feature_ids=ordered_feature_ids,
        through=through,
        source=source,
        history=history,
    )


def refit_formula_ids(ordered_feature_ids: tuple[str, ...]) -> frozenset[str]:
    """Formula inputs used by the component feature history and its momentum."""
    return frozenset(
        {
            "mom_252_21",
            *(
                name.split("::")[1]
                for name in ordered_feature_ids
                if name.startswith(
                    ("RELATIVE_STOCK_CROSS_SECTION::", "NON_NEUTRAL_STOCK_CROSS_SECTION::")
                )
            ),
        }
    )


def prepare_alpha_refit(
    store: AlphaDevelopmentArtifactStore,
    *,
    plan: ResolvedAlphaRefitPlan,
    observations: AlphaTrainingObservations,
    component: HeterogeneousAlphaComponentRecipe,
    prices: AlphaRefitPrices | None = None,
) -> AlphaPreparedRefit:
    """Prepare causal admitted component training rows and persist their exact fit binding.

    The resolved plan is rederived from retained observations. Labels must mature strictly before
    first formation; features reuse inference arithmetic and training-only market scaling. Candidate
    support intersects eligibility, finite targets and finite features before row/value identities
    are sealed.

    Args:
        store: Development artifact publication/readback owner.
        plan: Exact resolved lifecycle refit plan.
        observations: Sealed target/eligibility observations with availability dates.
        component: Installed component recipe deciding feature/target/candidate semantics.
        prices: These observations' prices and history through no earlier than the plan's
            last training session, read once for several vintages; otherwise read here.

    Returns:
        Persisted prepared refit with plan, row/value authority and market scale.

    Raises:
        AlphaLifecycleError: Plan/source/target binding, label maturity/shape or supported
            training-row count violates admission.
    """
    if prices is not None and (
        prices.observation_hash != observations.observation_hash
        or prices.ordered_feature_ids != plan.ordered_feature_ids
        or prices.through < plan.training_sessions[-1]
    ):
        prices = None
    if prices is None:
        prices = read_alpha_refit_prices(
            store,
            observations,
            ordered_feature_ids=plan.ordered_feature_ids,
            through=plan.training_sessions[-1],
        )
    source = prices.source
    expected = resolve_alpha_refit_plan(
        lifecycle=plan.lifecycle,
        vintage=plan.vintage,
        sessions=source.formation_sessions,
        component_recipe_hash=component.recipe_hash,
        source_binding_hash=observations.content_hash,
        ordered_listing_ids=source.ordered_listing_ids,
        ordered_feature_ids=component.ordered_feature_ids,
    )
    if expected != plan or observations.target_method_id != component.target_recipe:
        raise AlphaLifecycleError("alpha_research.refit_input_binding_invalid")
    # The resolved plan above selects one contiguous source window.
    start = source.formation_sessions.index(plan.training_sessions[0])
    stop = start + len(plan.training_sessions)
    training = slice(start, stop)
    positions: npt.NDArray[np.int64] = np.arange(start, stop, dtype=np.int64)
    if len(observations.label_available_sessions) != len(source.formation_sessions) or any(
        (end := observations.label_available_sessions[int(position)]) is None
        or end >= plan.first_formation
        for position in positions
    ):
        raise AlphaLifecycleError("alpha_research.refit_labels_not_mature")
    labels = _arrays(store, observations.array_file_hash)
    shape = (len(source.formation_sessions), len(source.ordered_listing_ids))
    if (
        labels["targets"].shape != shape
        or labels["eligible"].shape != shape
        or labels["eligible"].dtype != np.bool_
    ):
        raise AlphaLifecycleError("alpha_research.refit_label_axis_invalid")
    # Historical rows use exactly the one-day inference arithmetic, calculated once for
    # every vintage that shares these prices (`AlphaRefitPrices`).
    history = prices.history
    market = np.array(source.market_context_values, copy=True)
    market[1:, 0] = market[:-1, 0]
    market[0, 0] = np.nan
    _, params, _ = _fit_temporal_scale(market, positions)
    scale = FrozenMarketScale(
        vintage=plan.vintage,
        training_sessions=plan.training_sessions,
        source_binding_hash=observations.content_hash,
        center=params["center"],
        scale=params["scale"],
    )
    features = history[training].reshape(-1, len(plan.ordered_feature_ids))
    market_positions = [
        index
        for index, name in enumerate(plan.ordered_feature_ids)
        if name.startswith("MARKET_CONTEXT::")
    ]
    scaled_market = (
        apply_frozen_temporal_scale(
            features[:, market_positions], center=scale.center, scale=scale.scale
        )
        if market_positions
        else None
    )
    targets = labels["targets"][training].reshape(-1)
    momentum = source.formula_values.get("mom_252_21")
    candidate = np.stack(
        [
            _heterogeneous_candidate(
                component.component_id,
                eligible=(
                    labels["eligible"][position]
                    if source.reference_eligible is None
                    else labels["eligible"][position] & source.reference_eligible[position]
                ),
                momentum=None if momentum is None else momentum[position],
            )
            for position in positions
        ]
    )
    # Check Market support after applying admitted scales, then copy only rows
    # that will actually be published.
    finite_features = np.isfinite(features)
    if scaled_market is not None:
        finite_features[:, market_positions] = np.isfinite(scaled_market)
    supported = candidate.reshape(-1) & np.isfinite(targets) & finite_features.all(axis=1)
    del finite_features
    features = np.ascontiguousarray(features[supported])
    if scaled_market is not None:
        features[:, market_positions] = scaled_market[supported]
    targets = np.ascontiguousarray(targets[supported])
    if len(targets) <= len(plan.ordered_feature_ids):
        raise AlphaLifecycleError("alpha_research.refit_training_support_insufficient")
    rows: npt.NDArray[np.int64] = np.flatnonzero(supported).astype("<i8")
    row_hash = canonical_hash(
        {
            "sessions": plan.training_sessions,
            "listings": plan.ordered_listing_ids,
            "positions": tagged_blake3(identity_blake3(rows.tobytes())),
        }
    )
    with span("hash", "refit_arrays"):
        binding = canonical_hash(
            {
                "plan": plan.content_hash,
                "observations": observations.content_hash,
                "features": alpha_model_array_content_hash(features),
                "targets": alpha_model_array_content_hash(targets),
                "rows": row_hash,
                "weight_rule": "EQUAL_ROWS",
                "scale": scale.model_dump(mode="json"),
            }
        )
    value = AlphaPreparedRefit.create(
        plan=plan,
        observations_hash=observations.content_hash,
        array_file_hash=_array_file(store, TRAINING_SET, features=features, targets=targets),
        training_binding_hash=binding,
        row_axis_hash=row_hash,
        row_count=len(targets),
        market_scale=scale,
    )
    store._publish("lifecycle-prepared-refits", value, "content_hash")
    return value


class AlphaRenewedChild(_LifecycleContract):
    """Retain one fitted vintage/seed child and its operation/content/provenance evidence."""

    prepared_hash: str = Field(pattern=BLAKE3_PATTERN)
    lifecycle_hash: str = Field(pattern=BLAKE3_PATTERN)
    vintage: str
    seed: int
    operation_hash: str = Field(pattern=BLAKE3_PATTERN)
    estimator_hash: str = Field(pattern=BLAKE3_PATTERN)
    provenance_hash: str = Field(pattern=BLAKE3_PATTERN)
    environment_hash: str = Field(pattern=BLAKE3_PATTERN)


class AlphaImportedChild(_LifecycleContract):
    """Explicit historical payload admission, never a claim that this runtime fitted it."""

    prepared_hash: str = Field(pattern=BLAKE3_PATTERN)
    lifecycle_hash: str = Field(pattern=BLAKE3_PATTERN)
    vintage: str
    seed: int
    estimator_hash: str = Field(pattern=BLAKE3_PATTERN)
    payload_hash: str = Field(pattern=BLAKE3_PATTERN)
    source_index_hash: str = Field(pattern=BLAKE3_PATTERN)
    environment_hash: str = Field(pattern=BLAKE3_PATTERN)


def read_lifecycle_child(
    store: AlphaDevelopmentArtifactStore,
    child: AlphaRenewedChild | AlphaImportedChild,
    *,
    component: HeterogeneousAlphaComponentRecipe | None = None,
    copy_estimator: bool = True,
) -> tuple[AlphaPreparedRefit, AlphaEstimatorContent]:
    """Read a retained imported or renewed model against its exact prepared fit authority.

    Args:
        store: Development artifact readback owner.
        child: Declared imported or renewed vintage/seed model record.
        component: The component the caller's authority binds, read only when it is a study
            component; an installed one is resolved from the installed strategy.
        copy_estimator: Give callers that may change the estimator their own payload.

    Returns:
        Validated preparation and estimator content with matching feature/vintage/lifecycle lineage.

    Raises:
        AlphaLifecycleError: Installed component, fit receipt/operation or
            model/feature/vintage/lifecycle binding disagrees.
    """
    preparation = store._read_lifecycle_json(
        AlphaPreparedRefit, "lifecycle-prepared-refits", child.prepared_hash, "content_hash"
    )
    receipt = None
    proofs: tuple[object, ...]
    if isinstance(child, AlphaImportedChild):
        imported = store._read_lifecycle_import(child.payload_hash)
        model, proofs = imported.value, (imported.proof,)
    else:
        _, model, receipt, proofs = store._read_model_fit_sidecar(child.operation_hash)
    prepared = preparation.value
    verify_lifecycle_binding(
        ("lifecycle-child", store.root, child, component),
        (preparation.proof, *proofs),
        lambda: _verify_lifecycle_child(child, prepared, model, receipt, component),
    )
    return prepared, copy.deepcopy(model) if copy_estimator else model


@spanned("verify", "lifecycle_child")
def _verify_lifecycle_child(
    child: AlphaRenewedChild | AlphaImportedChild,
    prepared: AlphaPreparedRefit,
    model: AlphaEstimatorContent,
    receipt: AlphaFitProvenanceReceipt | None,
    study: HeterogeneousAlphaComponentRecipe | None,
) -> None:
    if isinstance(child, AlphaRenewedChild):
        assert receipt is not None
        component = next(
            (
                c
                for c in INSTALLED_HETEROGENEOUS_ALPHA_STRATEGY.components
                if component_recipe_is_current(
                    c.component_id, prepared.plan.component_recipe_hash, c.recipe_hash
                )
            ),
            None,
        )
        if (
            component is None
            and study is not None
            and is_study_component(study)
            and study.recipe_hash == prepared.plan.component_recipe_hash
        ):
            component = study
        if component is None:
            raise AlphaLifecycleError("alpha_research.lifecycle_component_not_installed")
        recipe = build_dynamic_panel_lightgbm_recipe(
            component.estimator_point.resolve(seed=child.seed)
        )
        numerical = ALPHA_MODELS.load(
            DYNAMIC_PANEL_LIGHTGBM_ADAPTER_ID
        ).describe_numerical_binding()
        expected_operation = prepared.child_operation(
            recipe_hash=recipe.recipe_hash, numerical_binding_hash=numerical.numerical_binding_hash
        )
        if (
            receipt.provenance_hash != child.provenance_hash
            or receipt.training_binding_hash != prepared.training_binding_hash
            or receipt.numerical_environment_hash != child.environment_hash
            or receipt.recipe_hash != recipe.recipe_hash
            or child.operation_hash != expected_operation
            or receipt.package_identity_hash != prepared.plan.lifecycle.content_hash
            or receipt.fit_plan_hash != canonical_hash([expected_operation, "FIXED_ITERATION"])
        ):
            raise AlphaLifecycleError("alpha_research.renewed_child_receipt_invalid")
    if (
        model.content_hash != child.estimator_hash
        or model.ordered_feature_ids != prepared.plan.ordered_feature_ids
        or prepared.plan.vintage != child.vintage
        or prepared.plan.lifecycle.content_hash != child.lifecycle_hash
    ):
        raise AlphaLifecycleError("alpha_research.renewed_child_binding_invalid")


@dataclass
class AlphaRefitBudget:
    """Caller admission, separate from scientific policy; charge before each fit.

    An attempt is spent when its fit published its sidecar or ended with its own refusal. One cut
    before either (its process ended, its worker never started, its Task was stopped) is not: the
    operation is still missing, and counting it twice would end an interrupted study for good.
    """

    maximum_fit_attempts: int
    attempts: int = 0
    store: AlphaCurrentArtifactStore | None = None
    admission_hash: str | None = None
    training_bindings: frozenset[str] = frozenset()
    calls: int = 0
    numerical_calls: int = 0
    _read: bool = field(default=False, init=False, repr=False)
    _refusals: dict[str, list[str]] = field(default_factory=dict, init=False, repr=False)

    def _folder(self) -> Path:
        assert self.store is not None
        if self.admission_hash is None or not is_blake3(self.admission_hash):
            raise AlphaLifecycleError("alpha_research.refit_budget_admission_invalid")
        return (
            self.store.root
            / "current/lifecycle-fit-attempts"
            / blake3_filename(self.admission_hash)
        )

    def _record(self, operation: str) -> Path:
        return self._folder() / f"{blake3_filename(operation)}.json"

    def _spent(self) -> int:
        """The attempts spent, read from their results once, then kept with this run's charges."""
        if self.store is None or self._read:
            return self.attempts
        recorded: dict[str, list[str]] = {}
        refused = unnamed = 0
        for path in self._folder().glob("*.json"):
            try:
                record = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(record, int):  # 0.2.15 and earlier: a number, naming no fit
                    unnamed += 1
                    continue
                recorded[record["operation"]] = record["refusals"]
                refused += len(record["refusals"])
            except (ValueError, KeyError, TypeError) as error:
                raise AlphaLifecycleError(
                    "alpha_research.refit_budget_admission_invalid"
                ) from error
        published = sum(self.store.has_model_fit_sidecar(operation) for operation in recorded)
        if unnamed:
            unnamed = min(unnamed, len(self._published_operations() - recorded.keys()))
        self.attempts = refused + published + unnamed
        self._refusals = recorded
        self._read = True
        return self.attempts

    def _published_operations(self) -> set[str]:
        """Every published fit of the admission's training inputs, whatever built it."""
        assert self.store is not None
        found = set()
        for path in (self.store.root / "current/model-fit-sidecar-by-operation").glob("*.json"):
            sidecar = AlphaModelFitSidecar.model_validate_json(path.read_bytes())
            receipt = self.store._read_lifecycle_json(
                AlphaFitProvenanceReceipt,
                "model-fit-provenance",
                sidecar.fit_provenance_hash,
                "provenance_hash",
            ).value
            if receipt.training_binding_hash in self.training_bindings:
                found.add(sidecar.operation_binding_hash)
        return found

    def require(self, count: int) -> None:
        """Check requested fit count against the remaining admitted attempt budget.

        Args:
            count: Number of additional fits required before proceeding.

        Raises:
            AlphaLifecycleError: Requested fits exceed remaining admitted attempts.
        """
        if count and count > self.maximum_fit_attempts - self._spent():
            raise AlphaLifecycleError("alpha_research.refit_budget_insufficient")

    def charge(self, operation: str) -> None:
        """Charge one attempt before fitting and retain which operation it is for.

        A durable budget requires an exact admission identity. This method does not execute the
        numerical fit.

        Args:
            operation: The fit's operation, whose sidecar or refusal says the attempt was spent.

        Raises:
            AlphaLifecycleError: Durable admission identity is absent/invalid or the admitted budget
                is exhausted.
        """
        if self.maximum_fit_attempts < 0 or self._spent() >= self.maximum_fit_attempts:
            raise AlphaLifecycleError("alpha_research.refit_budget_exhausted")
        self.attempts += 1
        self.calls += 1
        if self.store is not None and not self._record(operation).is_file():
            self._write(operation, [])

    def refuse(self, operation: str, reason: str) -> None:
        """Keep the refusal a charged fit ended with: its attempt stays spent.

        Args:
            operation: The charged operation.
            reason: The fit's own refusal.
        """
        if self.store is not None:
            refusals = self._refusals.get(operation)
            if refusals is None:
                record = json.loads(self._record(operation).read_text(encoding="utf-8"))
                refusals = record["refusals"]
            self._write(operation, [*refusals, reason])

    def _write(self, operation: str, refusals: list[str]) -> None:
        assert self.store is not None
        self.store._atomic_write(
            self._record(operation),
            (json.dumps({"operation": operation, "refusals": refusals}) + "\n").encode(),
        )
        self._refusals[operation] = refusals


def sets_proved_by_their_fit(
    store: AlphaDevelopmentArtifactStore, prepared: Iterable[AlphaPreparedRefit]
) -> frozenset[str]:
    """The training sets of `prepared` that were let go once their fit was sealed, by digest.

    The store's own log says that a set was let go, and a fit kept in this store names the same
    training binding, so the sealed fit stands for the set in a proof. Each is counted as one. A
    set let go with no such fit is not among them, and its reader is told that it went.
    """
    gone = [item for item in prepared if history_arrays.array_let_go(item.array_file_hash)]
    if not gone:
        return frozenset()
    sealed = {
        store._read_lifecycle_json(
            AlphaFitProvenanceReceipt, "model-fit-provenance", identity, "provenance_hash"
        ).value.training_binding_hash
        for identity in store.development_category_identities("model-fit-provenance")
    }
    taken = frozenset(i.array_file_hash for i in gone if i.training_binding_hash in sealed)
    for _ in taken:
        _count_a_set_by_its_fit()
    return taken


def _count_a_set_by_its_fit() -> None:
    with span("verify", "training_set_by_its_fit"):  # the step's readout says how many
        pass


def _values_to_fit(
    store: AlphaDevelopmentArtifactStore,
    prepared: AlphaPreparedRefit,
    component: HeterogeneousAlphaComponentRecipe,
) -> dict[str, FloatArray]:
    """The verified training values of a fit, held for it first. A set that was let go is prepared
    again from its kept observations, and is the one its record names."""
    if not history_arrays.hold_array(prepared.array_file_hash):
        observations = store._load(
            "lifecycle-training-observations",
            prepared.observations_hash,
            "content_hash",
            AlphaTrainingObservations,
        )
        again = prepare_alpha_refit(
            store,
            plan=prepared.plan,
            observations=observations,
            component=component,
            prices=_prices_to_prepare_again(store, observations, prepared.plan),
        )
        if again != prepared:
            raise AlphaLifecycleError("alpha_research.refit_prepared_values_invalid")
    return verified_prepared_values(store, prepared)


def _prices_to_prepare_again(
    store: AlphaDevelopmentArtifactStore,
    observations: AlphaTrainingObservations,
    plan: ResolvedAlphaRefitPlan,
) -> AlphaRefitPrices | None:
    """One read of the observations through their last session, kept in the Task's scope for its
    other vintages; None outside one, where the set's own read serves."""
    scope = lifecycle_read_memo()
    if scope is None:
        return None
    key = ("refit-prices", str(store.root), observations.observation_hash, plan.ordered_feature_ids)
    if key not in scope:
        for held in [k for k in scope if k[0] == "refit-prices"]:
            scope.pop(held)
        axes = read_training_axes(store, observations.observation_hash)
        scope[key] = read_alpha_refit_prices(
            store,
            observations,
            ordered_feature_ids=plan.ordered_feature_ids,
            through=axes.formation_sessions[-1],
        )
    return cast(AlphaRefitPrices, scope[key])


def verified_prepared_values(
    store: AlphaDevelopmentArtifactStore, prepared: AlphaPreparedRefit
) -> dict[str, FloatArray]:
    """One verified training value within a read scope; at most four/512 MiB.

    Dated model sets repeatedly name the same four live vintages. Retain only
    their immutable input values, not predictions or cross-request proof. The
    same matrix is checked again after scope exit (or bounded eviction).
    """
    scope = lifecycle_read_memo()
    key = ("prepared-values", str(store.root), prepared.content_hash)
    if scope is not None and key in scope:
        value = cast(dict[str, FloatArray], scope.pop(key))
        scope[key] = value
        return value
    values = _verify_prepared_values(store, prepared, read_values=True)
    assert values is not None
    if scope is not None:
        held = [k for k in scope if k[0] == "prepared-values"]
        limit = 512 * 1024 * 1024
        size = sum(v.nbytes for v in values.values())
        retained = sum(
            v.nbytes for k in held for v in cast(dict[str, FloatArray], scope[k]).values()
        )
        while held and (len(held) >= 4 or retained + size > limit):
            prior = cast(dict[str, FloatArray], scope.pop(held.pop(0)))
            retained -= sum(v.nbytes for v in prior.values())
        if size <= limit:
            scope[key] = values
    return values


def _check_prepared_values(prepared: AlphaPreparedRefit, values: dict[str, FloatArray]) -> None:
    plan = prepared.plan
    features, targets = values["features"], values["targets"]
    binding = stage_canonical_digest(
        {
            "plan": plan.content_hash,
            "observations": prepared.observations_hash,
            "features": alpha_model_array_content_hash(features),
            "targets": alpha_model_array_content_hash(targets),
            "rows": prepared.row_axis_hash,
            "weight_rule": "EQUAL_ROWS",
            "scale": prepared.market_scale.model_dump(mode="json"),
        }
    )
    if binding != prepared.training_binding_hash or len(targets) != prepared.row_count:
        raise AlphaLifecycleError("alpha_research.refit_prepared_values_invalid")


def _verify_prepared_values(
    store: AlphaDevelopmentArtifactStore, prepared: AlphaPreparedRefit, *, read_values: bool = False
) -> dict[str, FloatArray] | None:
    """Keep a complete training-binding proof of the sealed sources it read (LAWS.md EV2).

    The prepared refit's seal commits to its market scale, so the key names it through that seal.
    Fit admission can take the decoded values from a cold proof. On a proof hit it still
    opens its arrays through the sealed reader.
    """
    semantic_identity = (
        prepared.content_hash,
        prepared.array_file_hash,
        prepared.plan.content_hash,
        prepared.observations_hash,
        prepared.row_axis_hash,
        prepared.training_binding_hash,
        prepared.row_count,
    )

    values: dict[str, FloatArray] | None = None

    def check() -> None:
        if read_values:
            # The values a caller reads are the sealed arrays every reader shares (`_arrays`):
            # one decode, never a second copy beside it.
            held, file_identity = store._frozen_arrays_with_identity(
                "lifecycle-arrays", prepared.array_file_hash
            )

            def reconcile() -> None:
                nonlocal values
                _check_prepared_values(prepared, held)
                values = held

        else:
            payload, file_identity = store._frozen_payload_with_identity(
                "lifecycle-arrays", prepared.array_file_hash
            )

            def reconcile() -> None:
                # Decoded for this proof alone: no memo keeps them, since a proof is kept and
                # never decodes again.
                with span("serialize", "npz_decode"):
                    decoded = dict(immutable_npz_arrays(payload))
                _check_prepared_values(prepared, decoded)

        verified_request_proof(
            (
                "lifecycle-prepared-values-proof-v1",
                str(store.root),
                *semantic_identity,
                *file_identity,
            ),
            reconcile,
        )

    verified_source_value(
        ("lifecycle-prepared-values-proof", str(store.root), *semantic_identity),
        (store._packed_source_path("lifecycle-arrays", prepared.array_file_hash),),
        check,
        nbytes=0,
    )
    if read_values and values is None:
        return _arrays(store, prepared.array_file_hash)
    return values


def _refit_runtime() -> AlphaModelRuntimeService:
    return AlphaModelRuntimeService(
        AlphaModelCatalog((ALPHA_MODELS.load(DYNAMIC_PANEL_LIGHTGBM_ADAPTER_ID),))
    )


def _refit_binding(
    prepared: AlphaPreparedRefit, component: HeterogeneousAlphaComponentRecipe, seed: int
) -> tuple[AlphaModelRecipeEnvelope, str]:
    if (
        seed not in prepared.plan.lifecycle.seeds
        or prepared.plan.component_recipe_hash != component.recipe_hash
    ):
        raise AlphaLifecycleError("alpha_research.refit_child_recipe_invalid")
    recipe = build_dynamic_panel_lightgbm_recipe(component.estimator_point.resolve(seed=seed))
    numerical = _refit_runtime().resolve_numerical_binding(
        recipe=recipe, domain=build_dynamic_panel_lightgbm_search_domain()
    )
    return recipe, prepared.child_operation(
        recipe_hash=recipe.recipe_hash,
        numerical_binding_hash=numerical.numerical_binding_hash,
    )


def _fit_alpha_refit_model(
    *,
    prepared: AlphaPreparedRefit,
    recipe: AlphaModelRecipeEnvelope,
    operation: str,
    features: FloatArray,
    targets: FloatArray,
    cancelled: Callable[[], bool] = stop_requested,
) -> AlphaModelFitExecutionResult:
    """Fit one admitted seed on sealed arrays without opening the store or charging its budget."""
    checkpoint()
    if cancelled():
        raise ExecutionStopped(CANCELLED)
    plan = prepared.plan
    binding = prepared.training_binding_hash
    # NumPy's pickle transport does not preserve the read-only flag.
    features.setflags(write=False)
    targets.setflags(write=False)
    feature_hash = alpha_model_array_content_hash(features)
    target_hash = alpha_model_array_content_hash(targets)
    # FIXED_ITERATION consumes no tuning partition and measures no training error.
    fit_plan = BoundAlphaModelFitInput(
        fit_plan_hash=canonical_hash([operation, "FIXED_ITERATION"]),
        protocol_id="NESTED_EARLY_STOPPING_REFIT",
        parent_training_binding_hash=binding,
        ordered_feature_ids=plan.ordered_feature_ids,
        tuning_training_row_axis_hash=prepared.row_axis_hash,
        purge_row_axis_hash=canonical_hash([]),
        tuning_validation_row_axis_hash=prepared.row_axis_hash,
        tuning_training_feature_values_hash=feature_hash,
        tuning_training_target_values_hash=target_hash,
        tuning_validation_feature_values_hash=feature_hash,
        tuning_validation_target_values_hash=target_hash,
        tuning_training_features=features,
        tuning_training_targets=targets,
        tuning_validation_features=features,
        tuning_validation_targets=targets,
        selection_metric_id="fixed_iteration",
        maximum_iterations=500,
        early_stopping_rounds=50,
        training_error=None,
    )
    with span("fit", "lifecycle_child"):
        return _refit_runtime().fit(
            recipe=recipe,
            domain=build_dynamic_panel_lightgbm_search_domain(),
            fit_plan=fit_plan,
            training_input=BoundAlphaTrainingInput(
                training_binding_hash=binding,
                ordered_feature_ids=plan.ordered_feature_ids,
                features=features,
                targets=targets,
            ),
            package_identity_hash=plan.lifecycle.content_hash,
        )


def _publish_refit_model(
    store: AlphaCurrentArtifactStore,
    operation: str,
    answer: Callable[[], AlphaModelFitExecutionResult],
    budget: AlphaRefitBudget,
    *,
    settling: bool = False,
) -> None:
    """Publish a completed fit or retain its refusal. Close preserves the original stop."""
    try:
        fitted = answer()
    except ValueError as refusal:  # a stop or a lost worker is no refusal: the fit was cut
        budget.refuse(operation, str(refusal)[:200])
        if settling:
            return
        raise
    budget.numerical_calls += (
        fitted.provenance.fit_call_count + fitted.provenance.predict_call_count
    )
    store.publish_model_fit_sidecar(
        operation_binding_hash=operation,
        estimator_content=fitted.fit.estimator_content,
        fit_provenance=fitted.provenance,
    )


def fit_alpha_refit_child(
    store: AlphaCurrentArtifactStore,
    *,
    prepared: AlphaPreparedRefit,
    component: HeterogeneousAlphaComponentRecipe,
    seed: int,
    budget: AlphaRefitBudget,
) -> AlphaRenewedChild:
    """One fixed-recipe child, durable reuse through the existing fit sidecar. Only a fit reads
    the training values; the set that holds the child proves them (`verify_model_set`)."""
    plan = prepared.plan
    recipe, operation = _refit_binding(prepared, component, seed)
    if not store.has_model_fit_sidecar(operation):
        values = _values_to_fit(store, prepared, component)
        budget.charge(operation)
        _publish_refit_model(
            store,
            operation,
            partial(
                _fit_alpha_refit_model,
                prepared=prepared,
                recipe=recipe,
                operation=operation,
                features=values["features"],
                targets=values["targets"],
            ),
            budget,
        )
    _, estimator, provenance = store.load_model_fit_sidecar(operation, copy_estimator=False)
    if (
        provenance.recipe_hash != recipe.recipe_hash
        or provenance.training_binding_hash != prepared.training_binding_hash
        or provenance.package_identity_hash != plan.lifecycle.content_hash
        or estimator.ordered_feature_ids != plan.ordered_feature_ids
    ):
        raise AlphaLifecycleError("alpha_research.refit_sidecar_binding_invalid")
    child = AlphaRenewedChild.create(
        prepared_hash=prepared.content_hash,
        lifecycle_hash=plan.lifecycle.content_hash,
        vintage=plan.vintage,
        seed=seed,
        operation_hash=operation,
        estimator_hash=estimator.content_hash,
        provenance_hash=provenance.provenance_hash,
        environment_hash=provenance.numerical_environment_hash,
    )
    store._publish("lifecycle-model-children", child, "content_hash")
    return child


type LifecyclePredictionBatches = Callable[
    [HeterogeneousComponentScoringRecipe, tuple[HeterogeneousPredictionRequests, ...]],
    tuple[tuple[FloatArray, ...], ...],
]


def _predict_lifecycle_models(
    *,
    component: HeterogeneousComponentScoringRecipe,
    studies: tuple[HeterogeneousAlphaComponentRecipe, ...],
    models: tuple[HeterogeneousLiveModel, ...],
    matrices: tuple[tuple[FloatArray, ...], ...],
    workers: int,
    state: dict[str, Any],
    cancelled: Callable[[], bool],
) -> tuple[tuple[tuple[FloatArray, ...], ...], str]:
    """Predict one lane's held models for the formations in this call."""
    if cancelled():
        raise ExecutionStopped(CANCELLED)
    if "owner" not in state:
        state["owner"] = AlphaRuntimeHeterogeneousPredictionOwner(
            component_ids=(component.component_id,),
            studies=studies,
        )
        state["boosters"] = chronological_lightgbm_booster_memo(workers)
    owner = state["owner"]
    answers = []
    with chronological_lightgbm_booster_cache(held=state["boosters"]):
        for formation in matrices:
            values = []
            for model, features in zip(models, formation, strict=True):
                if cancelled():
                    raise ExecutionStopped(CANCELLED)
                features.setflags(write=False)
                values.append(owner(component=component, model=model, features=features))
            answers.append(tuple(values))
    return tuple(answers), owner.environment_hash


@contextmanager
def lifecycle_prediction_calls(
    admitted_component: HeterogeneousAlphaComponentRecipe,
    *,
    count: int,
    cancelled: Callable[[], bool],
) -> Iterator[LifecyclePredictionBatches | None]:
    """Keep single-thread prediction lanes and send several formations in one call."""
    admission = execution_port().kept_worker_admission() if count > 1 else None
    if admission is None:
        with chronological_lightgbm_booster_cache():
            yield None
        return
    workers = min(count, admission.width)
    component_id = admitted_component.component_id
    studies = (admitted_component,) if is_study_component(admitted_component) else ()
    owner = AlphaRuntimeHeterogeneousPredictionOwner(component_ids=(component_id,), studies=studies)
    state: dict[str, Any] = {}
    with ExitStack() as roster_scope:
        active: KeptCalls | None = None
        roster: tuple[str, ...] = ()

        def predict(
            component: HeterogeneousComponentScoringRecipe,
            batches: tuple[HeterogeneousPredictionRequests, ...],
        ) -> tuple[tuple[FloatArray, ...], ...]:
            nonlocal active, roster
            results: list[tuple[FloatArray, ...]] = []
            for lineages, rows in groupby(
                batches, key=lambda row: tuple(model.lineage_hash for model, _ in row)
            ):
                formations = tuple(rows)
                if active is None or lineages != roster:
                    roster_scope.close()
                    active = roster_scope.enter_context(
                        admission.calls(
                            f"{__name__}:_predict_lifecycle_models",
                            workers=workers,
                            cancelled=cancelled,
                            opens=(),
                        )
                    )
                    roster = lineages
                width = min(workers, len(lineages))
                group_size, remainder = divmod(len(lineages), width)
                cursor = 0
                for worker in range(width):
                    end = cursor + group_size + (worker < remainder)
                    models = tuple(model for model, _ in formations[0][cursor:end])
                    matrices = tuple(
                        tuple(matrix for _, matrix in row[cursor:end]) for row in formations
                    )
                    active.make(
                        {"component": component, "matrices": matrices, "workers": workers},
                        shared={
                            "state": (component_id, state),
                            "studies": (admitted_component.recipe_hash, studies),
                            "models": (str(worker), models),
                        },
                    )
                    cursor = end
                answers: list[list[FloatArray]] = [[] for _ in formations]
                for _ in range(width):
                    group, environment = active.answer()
                    if environment != owner.environment_hash:
                        raise HeterogeneousScoringError(
                            "alpha_research.heterogeneous_live_numerical_environment_incoherent"
                        )
                    for formation, values in zip(answers, group, strict=True):
                        formation.extend(values)
                results.extend(tuple(formation) for formation in answers)
            return tuple(results)

        yield predict


def _fit_missing_models(
    store: AlphaCurrentArtifactStore,
    *,
    component: HeterogeneousAlphaComponentRecipe,
    jobs: tuple[tuple[AlphaPreparedRefit, int], ...],
    budget: AlphaRefitBudget,
    admission: KeptWorkerAdmission,
    cancelled: Callable[[], bool] | None = None,
) -> None:
    """Charge, fit and seal in vintage and seed order with at most the admitted calls in flight."""
    pending: deque[str] = deque()
    workers = admission.width
    with admission.calls(
        f"{__name__}:_fit_alpha_refit_model", workers=workers, cancelled=cancelled, opens=()
    ) as calls:
        for prepared, seed in jobs:
            if len(pending) == workers:
                _publish_refit_model(store, pending.popleft(), calls.answer, budget)
            recipe, operation = _refit_binding(prepared, component, seed)
            values = _values_to_fit(store, prepared, component)
            checkpoint()
            if cancelled is not None and cancelled():
                raise ExecutionStopped(CANCELLED)
            budget.charge(operation)
            calls.make(
                {
                    "prepared": prepared,
                    "recipe": recipe,
                    "operation": operation,
                    "features": values["features"],
                    "targets": values["targets"],
                },
                on_close=partial(
                    _publish_refit_model, store, operation, budget=budget, settling=True
                ),
            )
            pending.append(operation)
        for operation in pending:
            _publish_refit_model(store, operation, calls.answer, budget)


def reuse_refit_child(
    source: AlphaDevelopmentArtifactStore,
    destination: AlphaDevelopmentArtifactStore,
    *,
    prepared: AlphaPreparedRefit,
    component: HeterogeneousAlphaComponentRecipe,
    seed: int,
) -> bool:
    """Relocate verified fit evidence, never invent a fit in the receiving workspace."""
    recipe = build_dynamic_panel_lightgbm_recipe(component.estimator_point.resolve(seed=seed))
    numeric = (
        ALPHA_MODELS.load(DYNAMIC_PANEL_LIGHTGBM_ADAPTER_ID)
        .describe_numerical_binding()
        .numerical_binding_hash
    )
    operation = prepared.child_operation(
        recipe_hash=recipe.recipe_hash, numerical_binding_hash=numeric
    )
    if not source.has_model_fit_sidecar(operation):
        return False
    _, model, receipt = source.load_model_fit_sidecar(operation, copy_estimator=False)
    if (
        receipt.recipe_hash != recipe.recipe_hash
        or receipt.training_binding_hash != prepared.training_binding_hash
        or receipt.package_identity_hash != prepared.plan.lifecycle.content_hash
        or receipt.fit_plan_hash != canonical_hash([operation, "FIXED_ITERATION"])
        or model.ordered_feature_ids != prepared.plan.ordered_feature_ids
    ):
        raise AlphaLifecycleError("alpha_research.refit_reuse_binding_invalid")
    destination.publish_model_fit_sidecar(
        operation_binding_hash=operation, estimator_content=model, fit_provenance=receipt
    )
    return True


class AlphaModelSetPublication(_LifecycleContract):
    """Complete verified set, published after its children; never a current pointer."""

    component: HeterogeneousAlphaComponentRecipe
    lifecycle: AlphaModelLifecycleRecipe
    formation: date
    children: tuple[AlphaRenewedChild | AlphaImportedChild, ...]

    @model_validator(mode="after")  # type: ignore[untyped-decorator]
    def complete(self) -> Self:
        """Require the exact lifecycle vintage-by-seed population and one coherent environment.

        Returns:
            This contract after its declared consistency checks.

        Raises:
            AlphaLifecycleError: Ordered children, child lifecycle lineage or numerical environment
                coherence differs from the declared publication.
        """
        expected = tuple(
            (vintage, seed)
            for vintage in self.lifecycle.vintages(self.formation)
            for seed in self.lifecycle.seeds
        )
        if (
            tuple((c.vintage, c.seed) for c in self.children) != expected
            or any(c.lifecycle_hash != self.lifecycle.content_hash for c in self.children)
            or len({c.environment_hash for c in self.children}) != 1
        ):
            raise AlphaLifecycleError("alpha_research.renewed_model_set_incomplete")
        return self


@spanned("verify", "model_set")
def verify_model_set(
    store: AlphaDevelopmentArtifactStore, value: AlphaModelSetPublication
) -> frozenset[str]:
    """Verify each model child and its prepared values against the declared lifecycle set.

    A training set that was let go after its fit is proved by that fit, whose receipt names the
    same training binding (`_verify_lifecycle_child`).

    Within an active verification scope, exact store/content proofs may be reused. Prepared-value
    verification is shared across children using the same preparation.

    Args:
        store: Development artifact readback owner.
        value: Sealed model-set publication whose children and preparations are checked.

    Returns:
        The training sets this proof took by their sealed fit, by digest.

    Raises:
        AlphaLifecycleError: Child content/receipt, component/lifecycle/feature lineage, formation
            causality or prepared values fail verification.
    """
    scope = None if full_proof() else lifecycle_read_memo()
    verified_inputs: set[str] = set()
    by_fit: set[str] = set()
    for child in value.children:
        prepared, model = read_lifecycle_child(
            store, child, component=value.component, copy_estimator=False
        )
        if (
            prepared.plan.component_recipe_hash != value.component.recipe_hash
            or prepared.plan.lifecycle != value.lifecycle
            or model.ordered_feature_ids != value.component.ordered_feature_ids
            or prepared.plan.first_formation > value.formation
        ):
            raise AlphaLifecycleError("alpha_research.renewed_model_set_binding_invalid")
        if prepared.content_hash not in verified_inputs:
            proof = ("prepared-proof", str(store.root), prepared.content_hash)
            gone = None if scope is None else cast(bool | None, scope.get(proof))
            if gone is None:
                gone = isinstance(child, AlphaRenewedChild) and history_arrays.array_let_go(
                    prepared.array_file_hash
                )
                if gone:
                    _count_a_set_by_its_fit()
                else:
                    _verify_prepared_values(store, prepared)
                if scope is not None:
                    scope[proof] = gone
            if gone:
                by_fit.add(prepared.array_file_hash)
            verified_inputs.add(prepared.content_hash)
    return frozenset(by_fit)


def publish_model_set(store: AlphaCurrentArtifactStore, value: AlphaModelSetPublication) -> str:
    """Verify a complete lifecycle model set before immutable publication.

    Args:
        store: Current model-set publication/readback owner.
        value: Sealed model-set publication to verify and retain.

    Returns:
        Published model-set URI.

    Raises:
        AlphaLifecycleError: Model-set child or prepared-value verification fails.
    """
    verify_model_set(store, value)
    return str(store._publish("lifecycle-model-sets", value, "content_hash"))


@spanned("write", "lifecycle_projection")
def publish_lifecycle_projection(
    store: AlphaDevelopmentArtifactStore, value: AlphaProductScoreProjection
) -> str:
    """Persist score/live arrays with the declared lifecycle projection metadata.

    Args:
        store: Development artifact owner for packed lifecycle arrays.
        value: Typed component score projection and its numerical lanes.

    Returns:
        Content identity of the persisted packed projection payload.
    """
    return _array_file(
        store,
        SCORE,
        scores=value.scores,
        live=value.live,
        metadata=np.asarray(value.model_dump_json()),
    )


def read_lifecycle_projection(
    store: AlphaDevelopmentArtifactStore, identity: str
) -> AlphaProductScoreProjection:
    """Reconstruct a typed lifecycle score projection from retained arrays and metadata.

    Args:
        store: Development artifact packed-payload readback owner.
        identity: Exact packed projection content identity.

    Returns:
        Model-validated projection using retained metadata, scores and live mask.
    """
    values = _arrays(store, identity)
    return cast(
        AlphaProductScoreProjection,
        AlphaProductScoreProjection.model_validate(
            {
                **json.loads(str(values["metadata"].item())),
                "scores": values["scores"],
                "live": values["live"],
            }
        ),
    )


class AlphaModelLifecycleAdmission(_LifecycleContract):
    """Operator-admitted QA source, initial models and bounded training permission."""

    purpose: Literal["POST_OBSERVED_MODEL_RENEWAL_QA"] = "POST_OBSERVED_MODEL_RENEWAL_QA"
    component: HeterogeneousAlphaComponentRecipe
    lifecycle: AlphaModelLifecycleRecipe
    observations_hash: str = Field(pattern=BLAKE3_PATTERN)
    prepared: tuple[AlphaPreparedRefit, ...]
    initial_children: tuple[AlphaImportedChild, ...]
    formation_start: date
    formation_end: date
    maximum_fit_attempts: int = Field(ge=0)
    environment_hash: str = Field(pattern=BLAKE3_PATTERN)
    fit_vintages: tuple[str, ...] = Field(default=(), exclude_if=lambda v: not v)
    training_factor_ids: tuple[str, ...] = Field(default=(), exclude_if=lambda v: not v)
    previous_admission_hash: str | None = Field(
        default=None, pattern=BLAKE3_PATTERN, exclude_if=lambda v: v is None
    )
    source_transition_hash: str | None = Field(
        default=None, pattern=BLAKE3_PATTERN, exclude_if=lambda v: v is None
    )
    renewal_through: date | None = Field(default=None, exclude_if=lambda v: v is None)
    fit_budget_binding_hash: str | None = Field(
        default=None, pattern=BLAKE3_PATTERN, exclude_if=lambda v: v is None
    )

    @property
    def budget_binding(self) -> str:
        """Read the explicit durable fit-budget binding or historical admission fallback.

        Returns:
            fit_budget_binding_hash when supplied, otherwise admission content_hash.
        """
        return self.fit_budget_binding_hash or self.content_hash

    @property
    def authority_hash(self) -> str:
        """Read this sealed lifecycle admission authority identity.

        Returns:
            The admission content_hash.
        """
        return self.content_hash

    @property
    def model_set(self) -> HeterogeneousAlphaComponentRecipe:
        """Read the admitted component recipe owning this lifecycle model set.

        Returns:
            The retained component recipe.
        """
        return self.component

    @model_validator(mode="after")  # type: ignore[untyped-decorator]
    def validate_admission(self) -> Self:
        """Require unique causal lifecycle preparations and coherent initial-child authority.

        Returns:
            This contract after its declared consistency checks.

        Raises:
            AlphaLifecycleError: Vintage/factor/fit axes repeat, period/renewal bounds disagree,
                preparation lifecycle/component authority differs or initial-child
                preparation/lifecycle/environment lineage is inconsistent.
        """
        vintages = tuple(v.plan.vintage for v in self.prepared)
        if (
            len(set(vintages)) != len(vintages)
            or self.training_factor_ids != tuple(sorted(set(self.training_factor_ids)))
            or len(set(self.fit_vintages)) != len(self.fit_vintages)
            or (
                self.renewal_through is None
                and bool(self.prepared)
                and not set(self.fit_vintages) <= set(vintages)
            )
            or self.formation_start > self.formation_end
            or (self.renewal_through is not None and self.renewal_through < self.formation_end)
            or any(
                p.plan.lifecycle != self.lifecycle
                or p.plan.component_recipe_hash != self.component.recipe_hash
                for p in self.prepared
            )
            or len({(c.vintage, c.seed) for c in self.initial_children})
            != len(self.initial_children)
            or any(
                c.prepared_hash not in {p.content_hash for p in self.prepared}
                or c.lifecycle_hash != self.lifecycle.content_hash
                or c.environment_hash != self.environment_hash
                for c in self.initial_children
            )
        ):
            raise AlphaLifecycleError("alpha_research.lifecycle_admission_invalid")
        return self

    def supports(self, formation: date) -> bool:
        """Check admitted formation bounds and matured preparation for every live vintage.

        Args:
            formation: Formation whose current model epoch is queried.

        Returns:
            True when formation is within declared bounds and every required vintage has mature
            preparation.
        """
        return self.formation_start <= formation <= self.formation_end and set(
            self.lifecycle.vintages(formation)
        ) <= {p.plan.vintage for p in self.prepared if p.plan.first_formation <= formation}

    def can_prepare(self, formation: date) -> bool:
        """Check whether training authority permits preparation of every required live vintage.

        Args:
            formation: Formation within the admitted initial/renewal interval.

        Returns:
            True when training factors exist and required vintages are prepared or admitted for
            fitting.
        """
        return (
            bool(self.training_factor_ids)
            and self.formation_start <= formation <= (self.renewal_through or self.formation_end)
            and set(self.lifecycle.vintages(formation))
            <= ({p.plan.vintage for p in self.prepared} | set(self.fit_vintages))
        )

    def planned_refits(
        self,
        store: AlphaCurrentArtifactStore,
        formations: tuple[date, ...],
        *,
        allow_preparation: bool = False,
        budget: AlphaRefitBudget | None = None,
    ) -> tuple[tuple[str, int], ...]:
        """Plan missing admitted vintage/seed fits after exact existing-sidecar readback.

        Initial children and exact retained sidecars need no new fit. Optional preparation permits
        only declared fit vintages; the total missing population must fit the durable admission
        budget.

        Args:
            store: Current artifact owner providing retained fit sidecars and attempt records.
            formations: Formation dates whose union of live vintages is planned.
            allow_preparation: Permit declared fit vintages without an existing prepared record.
            budget: The caller's open budget, whose attempts are read once; opened when absent.

        Returns:
            Ordered missing (vintage, seed) operations admitted by the remaining budget.

        Raises:
            AlphaLifecycleError: Required epoch/preparation is absent, a sidecar binding differs, a
                fit period is undeclared or remaining budget is insufficient.
        """
        numeric = (
            ALPHA_MODELS.load(DYNAMIC_PANEL_LIGHTGBM_ADAPTER_ID)
            .describe_numerical_binding()
            .numerical_binding_hash
        )
        initial = {(v.vintage, v.seed) for v in self.initial_children}
        missing: list[tuple[str, int]] = []
        for vintage in sorted({v for day in formations for v in self.lifecycle.vintages(day)}):
            prepared = next((p for p in self.prepared if p.plan.vintage == vintage), None)
            if prepared is None:
                if allow_preparation and vintage in self.fit_vintages:
                    missing.extend((vintage, seed) for seed in self.lifecycle.seeds)
                    continue
                raise AlphaLifecycleError("alpha_research.model_epoch_unavailable")
            for seed in self.lifecycle.seeds:
                if (vintage, seed) in initial:
                    continue
                recipe = build_dynamic_panel_lightgbm_recipe(
                    self.component.estimator_point.resolve(seed=seed)
                )
                operation = prepared.child_operation(
                    recipe_hash=recipe.recipe_hash, numerical_binding_hash=numeric
                )
                if store.has_model_fit_sidecar(operation):
                    _, _, receipt = store.load_model_fit_sidecar(operation, copy_estimator=False)
                    if (
                        receipt.recipe_hash != recipe.recipe_hash
                        or receipt.training_binding_hash != prepared.training_binding_hash
                    ):
                        raise AlphaLifecycleError("alpha_research.refit_sidecar_binding_invalid")
                else:
                    if vintage not in self.fit_vintages:
                        raise AlphaLifecycleError("alpha_research.refit_period_not_admitted")
                    missing.append((vintage, seed))
        (budget or self.refit_budget(store)).require(len(missing))
        return tuple(missing)

    def refit_budget(self, store: AlphaCurrentArtifactStore) -> AlphaRefitBudget:
        """Open this admission's durable budget for missing numerical work."""
        return AlphaRefitBudget(
            self.maximum_fit_attempts,
            store=store,
            admission_hash=self.budget_binding,
            training_bindings=frozenset(p.training_binding_hash for p in self.prepared),
        )

    def _spread_refits(
        self,
        store: AlphaCurrentArtifactStore,
        formations: tuple[date, ...],
        missing: tuple[tuple[str, int], ...],
        budget: AlphaRefitBudget,
        admission: KeptWorkerAdmission,
        *,
        cancelled: Callable[[], bool] | None = None,
    ) -> None:
        if len(missing) <= 1:
            return
        wanted = set(missing)
        prepared = {item.plan.vintage: item for item in self.prepared}
        order = dict.fromkeys(
            (vintage, seed)
            for formation in formations
            for vintage in self.lifecycle.vintages(formation)
            for seed in self.lifecycle.seeds
            if (vintage, seed) in wanted
        )
        _fit_missing_models(
            store,
            component=self.component,
            jobs=tuple((prepared[vintage], seed) for vintage, seed in order),
            budget=budget,
            admission=admission,
            cancelled=cancelled,
        )

    def children_for(
        self, store: AlphaCurrentArtifactStore, formation: date, *, budget: AlphaRefitBudget
    ) -> AlphaModelSetPublication:
        """Read, reuse or fit admitted lifecycle children and publish their verified complete set.

        Args:
            store: Current artifact owner for child fits/readback and model-set publication.
            formation: Formation supported by the admitted lifecycle preparations.
            budget: Attempt budget charged by any required numerical child fits.

        Returns:
            Verified complete model-set publication for the declared live-vintage window.

        Raises:
            AlphaLifecycleError: Formation/fit admission, durable budget, child readback or
                model-set completeness fails.
        """
        if not self.supports(formation):
            raise AlphaLifecycleError("alpha_research.model_epoch_unavailable")
        missing = self.planned_refits(store, (formation,), budget=budget)
        if len(missing) > 1 and (admission := execution_port().kept_worker_admission()) is not None:
            self._spread_refits(store, (formation,), missing, budget, admission)
        children: list[AlphaImportedChild | AlphaRenewedChild] = []
        initial = {(v.vintage, v.seed): v for v in self.initial_children}
        for vintage in self.lifecycle.vintages(formation):
            prepared = next(v for v in self.prepared if v.plan.vintage == vintage)
            for seed in self.lifecycle.seeds:
                child = initial.get((vintage, seed))
                if child is not None:
                    read_lifecycle_child(
                        store, child, component=self.component, copy_estimator=False
                    )
                    children.append(child)
                else:
                    children.append(
                        fit_alpha_refit_child(
                            store,
                            prepared=prepared,
                            component=self.component,
                            seed=seed,
                            budget=budget,
                        )
                    )
        result = AlphaModelSetPublication.create(
            component=self.component,
            lifecycle=self.lifecycle,
            formation=next(
                p.plan.first_formation
                for p in self.prepared
                if p.plan.vintage == self.lifecycle.vintages(formation)[0]
            ),
            children=tuple(children),
        )
        publish_model_set(store, result)
        return result


def renew_lifecycle_admission(
    store: AlphaCurrentArtifactStore,
    *,
    previous: AlphaModelLifecycleAdmission,
    observations: AlphaTrainingObservations,
    through: date,
    source_policy: Literal["APPEND_ONLY", "REVISED_INPUTS_NEW_VINTAGES_ONLY"] = "APPEND_ONLY",
) -> AlphaModelLifecycleAdmission:
    """Seal an append-only successor, preserving old period inputs and fit budget."""
    if not previous.training_factor_ids or through > (
        previous.renewal_through or previous.formation_end
    ):
        raise AlphaLifecycleError("alpha_research.training_source_renewal_not_admitted")
    old = store._load(
        "lifecycle-training-observations",
        previous.observations_hash,
        "content_hash",
        AlphaTrainingObservations,
    )
    if source_policy == "APPEND_ONLY":
        if not store.frozen_prefix_unchanged(observations.observation_hash, old.observation_hash):
            store.load_frozen_observations(observations.observation_hash).require_unchanged_prefix(
                store.load_frozen_observations(old.observation_hash)
            )
        current = store.load_frozen_observation_snapshot(observations.observation_hash)
        prior = store.load_frozen_observation_snapshot(old.observation_hash)
    else:
        # Revised inputs keep the calendar prefix, the order of the listings they had and the
        # prepared vintages. A company that joined the list stands among them, by its name.
        # Prove the packed observations by block before using the sealed axes.
        current = store.read_verified_observation_axes(observations.observation_hash)
        prior = store.read_verified_observation_axes(old.observation_hash)
        if current.formation_sessions[: len(prior.formation_sessions)] != prior.formation_sessions:
            raise AlphaLifecycleError("alpha_research.training_source_calendar_changed")
        had = set(prior.ordered_listing_ids)
        if tuple(x for x in current.ordered_listing_ids if x in had) != prior.ordered_listing_ids:
            raise AlphaLifecycleError("alpha_research.training_source_renewal_binding_invalid")
    sessions, listings = current.formation_sessions, current.ordered_listing_ids
    old_sessions = prior.formation_sessions
    before, after = (
        _arrays(store, old.array_file_hash),
        _arrays(store, observations.array_file_hash),
    )
    known: npt.NDArray[np.int64] = np.asarray(
        [
            i
            for i, end in enumerate(old.label_available_sessions)
            if end is not None and end <= old_sessions[-1]
        ],
        dtype=np.int64,
    )
    if source_policy == "APPEND_ONLY" and (
        any(
            old.label_available_sessions[int(i)] != observations.label_available_sessions[int(i)]
            for i in known
        )
        or any(
            not np.array_equal(before[name][known], after[name][known], equal_nan=True)
            for name in ("targets", "eligible")
        )
    ):
        raise AlphaLifecycleError("alpha_research.training_source_correction_not_admitted")
    if through > sessions[-1] or through < previous.formation_start:
        raise AlphaLifecycleError("alpha_research.training_source_renewal_support_invalid")
    if (
        observations.target_method_id != previous.component.target_recipe
        or observations.training_support_hash is None
    ):
        raise AlphaLifecycleError("alpha_research.training_source_renewal_binding_invalid")
    prepared = {p.plan.vintage: p for p in previous.prepared}
    needed = {
        v
        for day in sessions
        if previous.formation_start <= day <= through
        for v in previous.lifecycle.vintages(day)
    }
    for vintage in sorted(needed - prepared.keys()):
        if vintage not in previous.fit_vintages:
            raise AlphaLifecycleError("alpha_research.refit_period_not_admitted")
        plan = resolve_alpha_refit_plan(
            lifecycle=previous.lifecycle,
            vintage=vintage,
            sessions=sessions,
            component_recipe_hash=previous.component.recipe_hash,
            source_binding_hash=observations.content_hash,
            ordered_listing_ids=listings,
            ordered_feature_ids=previous.component.ordered_feature_ids,
        )
        prepared[vintage] = prepare_alpha_refit(
            store, plan=plan, observations=observations, component=previous.component
        )
    value = AlphaModelLifecycleAdmission.create(
        **{
            **previous.model_dump(exclude={"content_hash"}),
            "observations_hash": observations.content_hash,
            "prepared": tuple(prepared[v] for v in sorted(prepared)),
            "formation_end": previous.renewal_through or through,
            "previous_admission_hash": previous.content_hash,
            "fit_budget_binding_hash": previous.budget_binding,
            "source_transition_hash": canonical_hash(
                [
                    previous.observations_hash,
                    observations.content_hash,
                    "REVISED_INPUTS_NEW_VINTAGES_ONLY",
                ]
            )
            if source_policy != "APPEND_ONLY"
            else None,
        }
    )
    store._publish("lifecycle-admissions", previous, "content_hash")
    store._publish("lifecycle-admissions", value, "content_hash")
    return value


def verify_lifecycle_successor(
    store: AlphaCurrentArtifactStore,
    *,
    ancestor: AlphaModelLifecycleAdmission,
    successor: AlphaModelLifecycleAdmission,
) -> None:
    """A stored descendant cannot turn a source update into a wider fit grant."""
    seen: set[str] = set()
    current = successor
    while current != ancestor:
        if current.content_hash in seen or current.previous_admission_hash is None:
            raise AlphaLifecycleError("alpha_research.lifecycle_successor_unbound")
        seen.add(current.content_hash)
        parent = (
            ancestor
            if current.previous_admission_hash == ancestor.content_hash
            else store._load(
                "lifecycle-admissions",
                current.previous_admission_hash,
                "content_hash",
                AlphaModelLifecycleAdmission,
            )
        )
        if (
            current.component != parent.component
            or current.lifecycle != parent.lifecycle
            or current.training_factor_ids != parent.training_factor_ids
            or current.budget_binding != parent.budget_binding
            or current.maximum_fit_attempts != parent.maximum_fit_attempts
            or current.fit_vintages != parent.fit_vintages
            or current.renewal_through != parent.renewal_through
            or current.initial_children != parent.initial_children
            or current.formation_start != parent.formation_start
            or current.formation_end > (parent.renewal_through or parent.formation_end)
            or not {p.content_hash for p in parent.prepared}
            <= {p.content_hash for p in current.prepared}
            or (
                current.source_transition_hash is not None
                and current.source_transition_hash
                != canonical_hash(
                    [
                        parent.observations_hash,
                        current.observations_hash,
                        "REVISED_INPUTS_NEW_VINTAGES_ONLY",
                    ]
                )
            )
        ):
            raise AlphaLifecycleError("alpha_research.lifecycle_successor_permission_changed")
        current = parent


@dataclass(frozen=True)
class _LifecycleScoringRecipe:
    component_id: str
    recipe_hash: str
    feature_axis_hash: str
    feature_count: int
    ordered_feature_ids: tuple[str, ...]
    seeds: tuple[int, ...]
    vintage_count: int
    vintage_weights: tuple[int, ...]
    candidate_semantics: str
    score_aggregation: str


class AdmittedRenewingInference:
    """A renewable source for the same feature/scoring application operations."""

    def __init__(self, artifact_root: Path, authority: AlphaModelLifecycleAdmission):
        """Bind renewing scoring to lifecycle authority and its deterministic prediction owner.

        Args:
            artifact_root: Caller-owned artifact root used for current model storage.
            authority: Sealed lifecycle admission selecting one installed component.
        """
        self.store, self.authority = AlphaCurrentArtifactStore(artifact_root), authority
        self.prediction_owner = AlphaRuntimeHeterogeneousPredictionOwner(
            component_ids=(authority.component.component_id,),
            studies=(authority.component,) if is_study_component(authority.component) else (),
        )
        self.model_set_publication_hash: str | None = None
        self.fit_calls = 0
        self.fit_numerical_calls = 0
        self.models = tuple(authority.initial_children)

    def fit_study(
        self, formations: tuple[date, ...], *, cancelled: Callable[[], bool]
    ) -> AlphaRefitBudget:
        """Fit independent vintages already admitted for the sealed study in first-use order."""
        authority = self.authority
        budget = authority.refit_budget(self.store)
        admit = execution_port().kept_worker_admission
        admission = (
            admit(minimum=1) if authority.component.component_id == "G2_R0_TREND" else admit()
        )
        if admission is not None:
            missing = authority.planned_refits(self.store, formations, budget=budget)
            authority._spread_refits(
                self.store, formations, missing, budget, admission, cancelled=cancelled
            )
        return budget

    def features(
        self,
        source: FrozenPriceVolumeInputs,
        formation: date,
        *,
        history: ComponentFeatureHistory | None = None,
    ) -> tuple[HeterogeneousVintageFeatureSurface, ...]:
        """Prepare formation features with the exact admitted vintage market scalers.

        Args:
            source: Frozen source observations used for feature preparation.
            formation: Formation supported by admitted lifecycle preparations.
            history: Optional precomputed history on the identical source object and feature axis.

        Returns:
            Ordered admitted vintage feature surfaces bound to lifecycle authority.

        Raises:
            AlphaLifecycleError: Model epoch is unavailable or cached history source/feature
                authority differs.
        """
        if not self.authority.supports(formation):
            raise AlphaLifecycleError("alpha_research.model_epoch_unavailable")
        with span("features", "lifecycle_surfaces"):
            scales = tuple(
                next(p.market_scale for p in self.authority.prepared if p.plan.vintage == vintage)
                for vintage in self.authority.lifecycle.vintages(formation)
            )
            if history is not None:
                if (
                    history.source is not source
                    or history.feature_ids != self.authority.component.ordered_feature_ids
                ):
                    raise AlphaLifecycleError("alpha_research.feature_history_source_mismatch")
                return history.surfaces(
                    formation, scales=scales, authority_hash=self.authority.content_hash
                )
            return tuple(
                component_feature_surfaces(
                    source,
                    formation=formation,
                    feature_ids=self.authority.component.ordered_feature_ids,
                    scales=scales,
                    authority_hash=self.authority.content_hash,
                )
            )

    def score(
        self,
        *,
        formation: date,
        listing_ids: tuple[str, ...],
        eligible: npt.NDArray[np.bool_],
        surfaces: tuple[HeterogeneousVintageFeatureSurface, ...],
        raw_12_1_momentum: FloatArray | None = None,
    ) -> AlphaProductScoreProjection:
        """Renew required admitted models and score the declared live-vintage feature window.

        A durable budget governs missing child fits. The complete model-set publication is read back
        before prediction; observed fit counts and publication identity are retained by this scorer.

        Args:
            formation: Supported score formation.
            listing_ids: Exact ordered listing axis.
            eligible: Decision-eligibility mask on that axis.
            surfaces: Exact lifecycle vintage-count feature surfaces on admitted feature/listing
                axes.
            raw_12_1_momentum: Optional raw candidate-selection momentum lane.

        Returns:
            Typed heterogeneous component score projection under the declared lifecycle window.

        Raises:
            AlphaLifecycleError: Epoch, score axes, fit budget or model child authority fails.
            HeterogeneousScoringError: Bound component prediction/scoring fails.
        """
        view, inputs = self.prepare_score(
            formation=formation,
            listing_ids=listing_ids,
            eligible=eligible,
            surfaces=surfaces,
            raw_12_1_momentum=raw_12_1_momentum,
        )
        with span("predict", "heterogeneous_score"):
            projection = score_heterogeneous_component(
                component=view,
                inputs=inputs,
                prediction_owner=self.prediction_owner,
                declared_vintages=self.authority.lifecycle.vintages(formation),
            )
        return projection

    def _live_set(
        self, formation: date, budget: AlphaRefitBudget
    ) -> tuple[AlphaModelSetPublication, tuple[HeterogeneousLiveModel, ...]]:
        """The formation's published model set and its children as scoring models. One set serves
        every formation of the same live vintages, so a Task or request builds, publishes and
        proves it once (`lifecycle_read_memo`); a full proof holds none."""
        authority, scope = self.authority, lifecycle_read_memo()
        vintages = authority.lifecycle.vintages(formation)
        key = ("live-set", self.store.root, authority.content_hash, vintages)
        if scope is not None and key in scope and authority.supports(formation):
            return cast(
                tuple[AlphaModelSetPublication, tuple[HeterogeneousLiveModel, ...]], scope[key]
            )
        publication = authority.children_for(self.store, formation, budget=budget)
        models = []
        for child in publication.children:
            prepared, estimator = read_lifecycle_child(
                self.store, child, component=authority.component, copy_estimator=False
            )
            recipe = build_dynamic_panel_lightgbm_recipe(
                authority.component.estimator_point.resolve(seed=child.seed)
            )
            models.append(
                HeterogeneousLiveModel(
                    vintage=child.vintage,
                    seed=child.seed,
                    recipe_hash=recipe.recipe_hash,
                    lineage_hash=child.content_hash,
                    training_binding_hash=prepared.training_binding_hash,
                    estimator=estimator,
                )
            )
        if scope is not None:
            scope[key] = publication, tuple(models)
        return publication, tuple(models)

    def prepare_score(
        self,
        *,
        formation: date,
        listing_ids: tuple[str, ...],
        eligible: npt.NDArray[np.bool_],
        surfaces: tuple[HeterogeneousVintageFeatureSurface, ...],
        raw_12_1_momentum: FloatArray | None,
        budget: AlphaRefitBudget | None = None,
    ) -> tuple[HeterogeneousComponentScoringRecipe, HeterogeneousFormationScoreInput]:
        """Verify and bind one formation before its ordered prediction dispatch."""
        authority = self.authority
        _heterogeneous_candidate(
            authority.component.component_id, eligible=eligible, momentum=raw_12_1_momentum
        )
        if len(surfaces) != authority.lifecycle.vintage_count or any(
            surface.ordered_listing_ids != listing_ids
            or surface.ordered_feature_ids != authority.component.ordered_feature_ids
            for surface in surfaces
        ):
            raise AlphaLifecycleError("alpha_research.lifecycle_scoring_axis_invalid")
        budget = budget if budget is not None else authority.refit_budget(self.store)
        calls, numerical_calls = budget.calls, budget.numerical_calls
        with span("compute", "renew_children"):
            publication, models = self._live_set(formation, budget)
        self.fit_calls = budget.calls - calls
        self.fit_numerical_calls = budget.numerical_calls - numerical_calls
        self.model_set_publication_hash = publication.content_hash
        component, lifecycle = authority.component, authority.lifecycle
        view = _LifecycleScoringRecipe(
            component.component_id,
            component.recipe_hash,
            component.feature_axis_hash,
            component.feature_count,
            component.ordered_feature_ids,
            lifecycle.seeds,
            lifecycle.vintage_count,
            lifecycle.vintage_weights,
            component.candidate_semantics,
            lifecycle.score_aggregation,
        )
        return cast(
            HeterogeneousComponentScoringRecipe, view
        ), HeterogeneousFormationScoreInput.create(
            formation_session=formation,
            ordered_listing_ids=listing_ids,
            decision_eligible=eligible,
            raw_12_1_momentum=raw_12_1_momentum,
            feature_surfaces=surfaces,
            models=models,
            model_set_manifest_hash=publication.content_hash,
        )


def read_lifecycle_admission(root: Path, *, expected_hash: str) -> AlphaModelLifecycleAdmission:
    """Read exact installed lifecycle admission while refusing mixed frozen authority.

    Args:
        root: Admission file or directory containing model-lifecycle-admission.json.
        expected_hash: Required sealed lifecycle admission content identity.

    Returns:
        Validated admission for the exact installed component recipe.

    Raises:
        AlphaLifecycleError: Expected identity, competing frozen authority or installed component
            binding differs.
    """
    path = root if root.is_file() else root / "model-lifecycle-admission.json"
    if (root / "inference-authority.json").exists():
        raise AlphaLifecycleError("alpha_research.lifecycle_admission_binding_invalid")
    size: list[int] = []

    def read() -> AlphaModelLifecycleAdmission:
        payload = path.read_bytes()
        size.append(len(payload))
        authority = AlphaModelLifecycleAdmission.model_validate_json(payload)
        if authority.content_hash != expected_hash:
            raise AlphaLifecycleError("alpha_research.lifecycle_admission_binding_invalid")
        if not (
            is_installed_component(authority.component) or is_study_component(authority.component)
        ):
            raise AlphaLifecycleError("alpha_research.lifecycle_component_not_installed")
        return cast(AlphaModelLifecycleAdmission, authority)

    # The sealed file is parsed and its seals checked once while its bytes hold.
    return verified_source_value(
        ("lifecycle-admission", str(path), expected_hash), (path,), read, nbytes=lambda _: size[-1]
    )


def admit_component_inference(
    root: Path, *, store: AlphaCurrentArtifactStore, expected_hash: str
) -> AdmittedFrozenInference | AdmittedRenewingInference:
    """Admit verified renewing authority or the declared frozen inference fallback.

    A missing lifecycle admission selects the frozen-authority path. An active verification scope
    can reuse exact store/path/authority admission proof; it does not grant a new fit budget.

    Args:
        root: Caller-owned frozen/lifecycle authority file or directory.
        store: Current artifact store used to verify lifecycle retained evidence.
        expected_hash: Required authority content identity for the selected path.

    Returns:
        Admitted renewing or frozen component scorer.

    Raises:
        AlphaLifecycleError: Lifecycle admission and retained evidence cannot be verified.
        FrozenInferenceError: The selected frozen fallback authority/model closure cannot be
            verified.
    """
    return admit_component_inferences(((root, expected_hash),), store=store)[0]


def admit_component_inferences(
    requests: tuple[tuple[Path, str], ...], *, store: AlphaCurrentArtifactStore
) -> tuple[AdmittedFrozenInference | AdmittedRenewingInference, ...]:
    """Verify all renewing authorities in one acquisition of their shared retained sources."""
    scope = lifecycle_read_memo()
    held: dict[tuple[str, ...], AlphaModelLifecycleAdmission] = {}
    pending: dict[tuple[str, ...], tuple[Path, str]] = {}
    bindings: list[tuple[str, ...] | None] = []
    for root, expected_hash in requests:
        path = root if root.is_file() else root / "model-lifecycle-admission.json"
        if not path.exists():
            bindings.append(None)
            continue
        key = ("admission", str(store.root), str(path), expected_hash)
        bindings.append(key)
        record = None if scope is None else scope.get(key)
        if record is None:
            pending[key] = (root, expected_hash)
        else:
            held[key] = cast(AlphaModelLifecycleAdmission, record)
    if pending:
        verified = _verify_lifecycle_admission(tuple(pending.values()), store=store)
        held.update(zip(pending, verified, strict=True))
        if scope is not None:
            scope.update(held.items())
    return tuple(
        admit_frozen_inference(root, expected_hash=expected_hash)
        if key is None
        else AdmittedRenewingInference(store.root.parent, held[key])
        for (root, expected_hash), key in zip(requests, bindings, strict=True)
    )


def _verify_lifecycle_admission(
    requests: tuple[tuple[Path, str], ...], *, store: AlphaCurrentArtifactStore
) -> tuple[AlphaModelLifecycleAdmission, ...]:
    """Prove each authority's bindings, then read each shared source once. A training set let go
    after its fit is proved by that fit (`sets_proved_by_their_fit`)."""
    authorities = tuple(
        read_lifecycle_admission(root, expected_hash=expected_hash)
        for root, expected_hash in requests
    )
    observations: dict[str, AlphaTrainingObservations] = {}
    preparation_cache: dict[str, AlphaPreparedRefit] = {}
    array_hashes: dict[str, None] = {}

    def read_observations(identity: str) -> None:
        if identity not in observations:
            value = store._load(
                "lifecycle-training-observations",
                identity,
                "content_hash",
                AlphaTrainingObservations,
            )
            observations[identity] = value
            array_hashes[value.array_file_hash] = None

    for authority in authorities:
        read_observations(authority.observations_hash)
        for prepared in authority.prepared:
            identity = prepared.content_hash
            retained = preparation_cache.get(identity)
            if retained is None:
                retained = store._load(
                    "lifecycle-prepared-refits", identity, "content_hash", AlphaPreparedRefit
                )
                preparation_cache[identity] = retained
            if retained != prepared:
                raise AlphaLifecycleError("alpha_research.lifecycle_prepared_binding_invalid")
            array_hashes[prepared.array_file_hash] = None
            read_observations(prepared.observations_hash)
    by_fit = sets_proved_by_their_fit(store, preparation_cache.values())
    frozen_hashes = tuple(dict.fromkeys(value.observation_hash for value in observations.values()))
    verify_source_checks(
        (
            store.frozen_observation_check(frozen_hashes[0], *frozen_hashes[1:]),
            *(
                partial(_verify_arrays, store, identity)
                for identity in array_hashes
                if identity not in by_fit
            ),
        )
    )
    for authority in authorities:
        for child in authority.initial_children:
            read_lifecycle_child(store, child, component=authority.component, copy_estimator=False)
    return authorities
