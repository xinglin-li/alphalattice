"""Read admitted workspace inputs for component inference, never future labels.

Data owns bar/action status and returns, Feature owns observation values,
Sector owns its causal states and Alpha owns Context assembly. This composition
only resolves their axes and delegates; it publishes no Foundation or book.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterator, Mapping
from contextlib import ExitStack, closing, nullcontext
from dataclasses import dataclass, replace
from datetime import date, datetime
from itertools import groupby
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Final, NamedTuple

import numpy as np
from numpy.typing import NDArray

from alphalattice.capabilities.alpha_modeling.contracts import (
    alpha_model_array_content_hashes,
)
from alphalattice.capabilities.data.calendar import CalendarSchedule, load_calendar_schedule
from alphalattice.capabilities.domain_contracts.environment import file_trust
from alphalattice.capabilities.domain_contracts.host_stop import checkpoint
from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.capabilities.domain_contracts.spans import span
from alphalattice.capabilities.quant.factor_contracts import FactorSpec
from alphalattice.capabilities.quant.sector_history import sector_ids, sector_subset
from alphalattice.control.data_platform.data_decision_rule import DataDecisionRule
from alphalattice.control.product_host.composition.research_workspace import (
    RESEARCH_WORKSPACE_MANIFEST_NAME,
    read_research_workspace_manifest,
)
from alphalattice.control.product_host.maintenance.data_update import (
    InputStatus,
    installed_data_update_binding,
    read_input_status,
)
from alphalattice.control.workspace_runtime.content_store import verified_request_value
from alphalattice.control.workspace_runtime.verified_facts import (
    file_proof_observation,
    full_proof,
    verified_file_digest,
)
from alphalattice.foundation.causal_outcomes.execution.compile import (
    ExecutionOpens,
    _action_dividends,
    execution_values_for_columns,
)
from alphalattice.foundation.causal_outcomes.execution.contracts import CausalExecutionSchedulePoint
from alphalattice.foundation.causal_outcomes.execution.methods import (
    ONE_SESSION_RECIPE_ID,
    ExecutionDividendWindows,
    build_installed_execution_outcome_method_catalog,
    resolve_schedule_points,
)
from alphalattice.foundation.feature_engine.catalog.contracts import desktop_core_feature_bundle
from alphalattice.foundation.feature_engine.producers.factors.catalog import (
    default_extension_kernel_registry,
)
from alphalattice.foundation.feature_engine.producers.factors.interactions import (
    interaction_market_state_children,
)
from alphalattice.foundation.feature_engine.producers.factors.session_liquidity import (
    session_liquidity_factor_specs,
)
from alphalattice.foundation.feature_engine.producers.factors.session_observation import (
    append_session_observation_values,
    session_observation_factor_specs,
)
from alphalattice.foundation.feature_engine.storage.listing_proofs import (
    feature_source_listing_proofs,
    feature_value_listing_proofs,
)
from alphalattice.foundation.feature_engine.storage.repositories import (
    FeatureStateRepository,
    PanelStateRepository,
    reference_adjusted_closes,
)
from alphalattice.foundation.market_data_ops.sources.contracts import (
    CorporateActionEvent,
)
from alphalattice.foundation.market_data_ops.sources.membership import MembershipSchedule
from alphalattice.foundation.market_data_ops.storage import world_reads
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
from alphalattice.foundation.market_data_ops.storage.rebase import recorded as recorded_rebases
from alphalattice.foundation.market_data_ops.storage.source_prefix import (
    market_data_source_prefix_proofs,
)
from alphalattice.investment.alpha_research.inputs.frozen_price_volume import (
    BoolArray,
    FloatArray,
    FrozenPriceVolumeInputs,
)
from alphalattice.investment.alpha_research.inputs.panel_feature_views import (
    IntArray,
    PanelFeatureSourceArrays,
    assemble_panel_context_arrays,
)
from alphalattice.investment.alpha_research.publication.contracts import (
    StoredRebase,
    WorkspaceObservationHistoryHead,
)
from alphalattice.investment.alpha_research.publication.workspace_history import (
    RebaseKeep,
    WorkspaceObservationBacking,
    rebase_keep,
    rebased,
    same_history_bits,
)
from alphalattice.investment.alpha_research.targets.component_training import (
    compile_frozen_component_training_targets,
)
from alphalattice.investment.sector_research.inputs.surface import compile_sector_context_arrays
from alphalattice.kernel import storage
from alphalattice.kernel.execution import (
    CANCELLED,
    ExecutionStopped,
    KeptWorkerAdmission,
    execution_port,
)
from alphalattice.kernel.identity import Stamp, blake3_from_hex
from alphalattice.markets import Market

if TYPE_CHECKING:
    import pandas as pd
    import pyarrow as pa

    from alphalattice.capabilities.quant.sector_history import SectorHistory
    from alphalattice.foundation.feature_engine.contracts import PanelSourceExclusion
    from alphalattice.foundation.feature_engine.storage.contracts import SectorReferenceState
    from alphalattice.foundation.market_data_ops.sources.manifest import UniverseManifest


TRAINING_TARGET_METHOD_ID: Final = "EXACT_FROZEN_G0_H1_WHOLE_UNIVERSE_TARGET"
"""The target a training view's `total_return_target_z` holds, compiled over its own inputs."""


class _FormationWorld(NamedTuple):
    """What the store says at one formation and clock: its Sector state, completed sessions,
    membership, Panel exclusions and Sector history, and the world catalog's snapshot it read."""

    sector: SectorReferenceState
    clocks: dict[date, Any]
    axis: tuple[date, ...]
    sessions: tuple[date, ...]
    schedule: MembershipSchedule
    listings: tuple[str, ...]
    exclusions: tuple[PanelSourceExclusion, ...]
    sector_history: SectorHistory | None
    served: int | None
    """`_world_snapshot` before the reads: any write to world after it moves it."""
    manifest: UniverseManifest
    """The active manifest it was read under."""
    calendar: CalendarSchedule
    """The captured exchange clocks held for the formation and its proved prefixes."""


def _world_snapshot(market: MarketDataRepository) -> int | None:
    """World's latest catalog snapshot, or None while the workspace's own tables serve it."""
    with world_reads.reading(market.path) as cursor:
        if cursor is None:
            return None
        ((latest,),) = cursor.execute("SELECT max(snapshot_id) FROM lake.snapshots()").fetchall()
        return int(latest)


class _MarketSourceProof(NamedTuple):
    """The native versions and exact bytes of a database and its optional WAL."""

    versions: tuple[Stamp | None, Stamp | None]
    digests: tuple[str, str | None]


@dataclass(frozen=True)
class PreparedWorkspaceComponentInputs:
    """One Task's independently held, verified raw and Feature observation history.

    Array storage is immutable bytes. A formation receives its own arrays and
    its own membership and causal Context calculation; no later maturity is
    visible through this held history.
    """

    workspace: Path
    through: date
    observed_at: datetime
    source_hash: str
    source_proof: _MarketSourceProof
    formation_sessions: tuple[date, ...]
    ordered_listing_ids: tuple[str, ...]
    ohlcv: Mapping[str, FloatArray]
    observations: Mapping[str, FloatArray]
    formula_values: Mapping[str, FloatArray]
    raw_simple: FloatArray
    actions: tuple[tuple[CorporateActionEvent, ...], ...]
    world: _FormationWorld
    """The capture formation's world, read under `source_proof`: a read at `through` takes it."""
    dependency_prefix_hash: str | None = None
    stable_session_count: int = 0
    reused_history_hash: str | None = None
    axes_proof: str | None = None
    listing_digests: tuple[str, ...] = ()
    listing_closed: tuple[str, ...] = ()
    restated_listing_ids: tuple[str, ...] = ()
    rebases: tuple[StoredRebase, ...] = ()
    """Every rebase of the store's bars its kept rows know, with the rows each still needs."""
    kept_rows: RebaseKeep = MappingProxyType({})
    """A rebased listing's rows kept as stored, `rebase_keep`'s, for its publishers."""
    rebase_agreement: tuple[float, float] = (0.0, 0.0)
    """The data rule's agreement those rows were kept within."""


def _market_source_proof(
    market: MarketDataRepository, held: _MarketSourceProof | None = None
) -> _MarketSourceProof:
    """Reuse a raw closure only while both names still hold its settled native versions."""
    database = market.path
    wal = database.with_suffix(f"{database.suffix}.wal")
    trusting = file_trust() and not full_proof()
    unsettled_database = unsettled_wal = None
    if held is not None and trusting:
        _, database_version, database_settled = file_proof_observation(database)
        wal_present, wal_version, wal_settled = file_proof_observation(wal)
        if (
            database_settled
            and (wal_settled if wal_present else held.digests[1] is None)
            and (database_version, wal_version) == held.versions
        ):
            return held
        unsettled_database = None if database_settled else database_version
        unsettled_wal = None if wal_settled else wal_version

    # Allow the database owner to release a handle before observing the pair that will be read.
    with storage.outside(database, wal), ExitStack() as files:
        database_body = files.enter_context(database.open("rb"))
        try:
            wal_body = files.enter_context(wal.open("rb"))
        except FileNotFoundError:
            wal_body = None
        database_before = file_proof_observation(database, handle=database_body)
        wal_before = (
            file_proof_observation(wal, handle=wal_body)
            if wal_body is not None
            else (False, None, False)
        )
        reproof = held is not None and trusting
        # The same native version can settle while the storage owner releases its handle.
        database_unsettled = database_before[1] is not None and (
            not database_before[2] or database_before[1] == unsettled_database
        )
        with (
            span("verify", "file_stamp_unsettled")
            if reproof and database_unsettled
            else nullcontext()
        ):
            database_digest: str = verified_file_digest(database, handle=database_body)
        wal_digest: str | None = None
        if wal_body is not None:
            wal_unsettled = wal_before[1] is not None and (
                not wal_before[2] or wal_before[1] == unsettled_wal
            )
            with (
                span("verify", "file_stamp_unsettled")
                if reproof and wal_unsettled
                else nullcontext()
            ):
                wal_digest = verified_file_digest(wal, handle=wal_body)
        if (
            database_before[:2] != file_proof_observation(database)[:2]
            or wal_before[:2] != file_proof_observation(wal)[:2]
        ):
            raise ValueError("strategy_score.source_revision_changed")
    current = _MarketSourceProof((database_before[1], wal_before[1]), (database_digest, wal_digest))
    if held is not None and current.digests != held.digests:
        raise ValueError("strategy_score.source_revision_changed")
    return held if held is not None and current == held else current


def _immutable_arrays(
    values: dict[str, FloatArray], previous: Mapping[str, FloatArray], prefix: str
) -> Mapping[str, FloatArray]:
    # Release each mutable capture lane as it is frozen. If the kept lane already
    # has these exact bits and axes, borrow its immutable backing.
    for name, array in values.items():
        held = previous.get(prefix + name)
        values[name] = (
            held
            if held is not None and same_history_bits(held, array)
            else np.frombuffer(array.tobytes(order="C"), dtype=array.dtype).reshape(array.shape)
        )
    return MappingProxyType(values)


class _PrefixProof(NamedTuple):
    """A prefix's proof whole, by its shared axes alone, and each listing's market part, read
    only when asked for (a whole match never asks)."""

    whole: str
    axes: str
    market: Callable[[], Mapping[str, str]]

    @classmethod
    def of(
        cls, axes: str, data: str, features: str | None, market: Callable[[], Mapping[str, str]]
    ) -> _PrefixProof:
        """The proof from its axes, the scope's market and Feature proofs and each listing's."""
        parts = {"kind": "WorkspaceObservationPrefixProof.v3", "axes": axes, "data": data}
        return cls(str(canonical_hash({**parts, "features": features})), axes, market)

    def listings(self, feature: Mapping[str, str]) -> dict[str, str]:
        """Each listing's proof: its market part and its own Feature values."""
        return {
            name: str(canonical_hash((value, feature.get(name))))
            for name, value in self.market().items()
        }


_KERNEL_IDS = sorted(
    spec.factor_id
    for spec in (*session_observation_factor_specs(), *session_liquidity_factor_specs())
)
PER_LISTING_REVIEWED = blake3_from_hex(
    "5b9854d6b4d063dc3cf0d3862e025820c04954d02f987c1cc3673aed52c93b17"
)
"""The digest of the extension kernel ids reviewed to compute one listing at a time (each gives a
listing subset its full frame's bytes; the test names them)."""
PER_LISTING_EXTENSIONS = (
    frozenset(_KERNEL_IDS) if canonical_hash(_KERNEL_IDS) == PER_LISTING_REVIEWED else frozenset()
)
"""The reviewed per-listing kernels; none while a kernel is added or changed unreviewed. Only
with every kept extension among them may a restated listing rebuild alone; any other kernel, a
cross-sectional one, keeps the whole capture cold."""


def _workspace_history_prefix_proof(
    market: MarketDataRepository,
    feature: FeatureStateRepository,
    *,
    sessions: tuple[date, ...],
    listings: tuple[str, ...],
    observed_at: datetime,
    catalog_hash: str,
    factor_ids: tuple[str, ...],
    extension_factor_ids: tuple[str, ...],
    feature_prefix_proof: str | None = None,
    world: _FormationWorld | None = None,
    calendar: CalendarSchedule,
) -> _PrefixProof:
    """Bind actual source values and the dependency axes of a completed prefix, whole, by its
    axes alone, and for each listing (its raw bars, actions and stored Feature values).

    Daily source identities and the observation instant are provenance. The
    old completed clocks and actual membership, exclusions, Sector and source
    values must still agree before an immutable preparation can be reused. The
    market reference's adjusted closes are not among them: no captured value reads
    them (training reads them live), and a provider restating them daily kept every
    real day cold. A capture's own sessions take its `world`, read at its formation.
    """
    with market.database.read_transaction() as connection:
        data, market_listing = market_data_source_prefix_proofs(
            market,
            listing_ids=listings,
            start=sessions[0],
            through=sessions[-1],
            _connection=connection,
        )
        features = (
            feature.feature_source_prefix_proof(
                listing_ids=listings,
                catalog_hash=catalog_hash,
                start=sessions[0],
                end=sessions[-1],
                factor_ids=factor_ids,
            )
            if feature_prefix_proof is None
            else feature_prefix_proof
        )
    schedule_slice = calendar.closed(
        start=sessions[0], end=sessions[-1], as_of_timestamp=observed_at
    )
    if world is None:
        readiness = market.readiness.load("us-current-index-research")
        if readiness is None or readiness.active_manifest_id is None:
            raise ValueError("strategy_score.workspace_not_qualified")
        manifest = market.load_universe_manifest(readiness.active_manifest_id)
        profile = manifest.profile.market_profile_id
        schedule = market.membership_schedule(
            profile,
            sessions=sessions,
            fallback_listing_ids=tuple(item.listing_id for item in manifest.listings),
        )
        history = feature.sector_history(manifest, listing_ids=listings)
        exclusions = PanelStateRepository(
            market.database, market_data=market
        ).panel_source_exclusions(
            market_profile_id=profile, sessions=sessions, listing_ids=listings
        )
    else:
        schedule, history, exclusions = world.schedule, world.sector_history, world.exclusions
    membership = []
    for (members, basis), days in groupby(
        sessions, key=lambda day: (schedule.members(day), schedule.basis(day))
    ):
        run = tuple(days)
        membership.append((run[0], run[-1], members, basis))
    if history is None or set(listings) - set(history):
        raise ValueError("strategy_score.sector_coverage_incomplete")
    registry = default_extension_kernel_registry()
    bundle = desktop_core_feature_bundle()
    axes = str(
        canonical_hash(
            {
                "kind": "WorkspaceObservationPrefixAxes.v1",
                "sessions": sessions,
                "listings": listings,
                "calendar": schedule_slice.to_pylist(),
                "membership": membership,
                "admitted_listings": schedule.admitted_listing_ids,
                "exclusions": tuple(
                    (
                        e.listing_id,
                        max(sessions[0], e.first_session),
                        min(sessions[-1], e.last_session),
                        e.evidence_hash,
                        e.reason_codes,
                    )
                    for e in exclusions
                ),
                "sector_map": dict(history),
                "sector_history": history.lineage_payload(),
                "execution_method": build_installed_execution_outcome_method_catalog()
                .resolve(ONE_SESSION_RECIPE_ID)
                .recipe_hash,
                "extension_rules": tuple(
                    (s.factor_id, registry.implementation_hash(s, core_bundle=bundle))
                    for s in (
                        *session_observation_factor_specs(),
                        *session_liquidity_factor_specs(),
                    )
                    if s.factor_id in extension_factor_ids
                ),
            }
        )
    )
    return _PrefixProof.of(axes, data, features, market_listing)


def workspace_observation_history_columns(
    value: PreparedWorkspaceComponentInputs,
) -> Mapping[str, FloatArray]:
    """Expose the held immutable numerical families to Alpha's preparation store."""
    return MappingProxyType(
        {
            **{"ohlcv::" + k: v for k, v in value.ohlcv.items()},
            **{"observations::" + k: v for k, v in value.observations.items()},
            **{"formula::" + k: v for k, v in value.formula_values.items()},
            "raw_simple": value.raw_simple,
        }
    )


def _formula_ids(
    ordered_feature_ids: tuple[str, ...], training_factor_ids: tuple[str, ...]
) -> tuple[str, ...]:
    return tuple(
        sorted(
            {
                name.split("::")[1]
                for name in ordered_feature_ids
                if name.startswith(
                    ("RELATIVE_STOCK_CROSS_SECTION::", "NON_NEUTRAL_STOCK_CROSS_SECTION::")
                )
            }
            | set(training_factor_ids)
        )
    )


def prepare_workspace_component_inputs(
    workspace: Path,
    *,
    through: date,
    observed_at: datetime,
    expected_source_hash: str,
    ordered_feature_ids: tuple[str, ...] = (),
    training_factor_ids: tuple[str, ...] = (),
    history: tuple[WorkspaceObservationHistoryHead, Mapping[str, FloatArray]] | None = None,
    prepared_backings: dict[tuple[object, ...], PreparedWorkspaceComponentInputs] | None = None,
    inputs: InputStatus | None = None,
) -> PreparedWorkspaceComponentInputs:
    """Verify and hold one maximum-cutoff history for projections in one Task.

    Capture validates the source, raw and Feature history and Sector mapping.
    Every formation verifies the current database bytes and performs its own
    ordinary Context and optional training-target checks.
    The caller owns the value's lifetime and discards it when its Task stage ends.

    Args:
        workspace: Admitted workspace; its retained writer lease and mutation gate
            must cover this read boundary, as the scoring application arranges.
        through: Maximum completed formation in the Task's pending requests.
        observed_at: Shared explicit calendar observation timestamp.
        expected_source_hash: Required admitted workspace score source.
        ordered_feature_ids: Exact inference Feature selections to prepare.
        training_factor_ids: Optional sorted unique mature training factors.
        history: A verified durable candidate; its current source prefix is
            independently proved here before any of its values are used.
        prepared_backings: Captures from this step, while their verified retained arrays
            and the workspace mutation boundary are held.
        inputs: The input status the calling stage carries; the capture rechecks it, never
            reading the status whole again. Without one it reads the status once.

    Returns:
        Independently held immutable raw and Feature history.

    Raises:
        ValueError: Ordinary cutoff admission or exact source proof fails.
    """
    key = (
        (
            workspace,
            through,
            observed_at,
            expected_source_hash,
            _formula_ids(ordered_feature_ids, training_factor_ids),
            training_factor_ids,
            # The advancing caller holds the decoded backing until the last preparation.
            id(history[1]) if history is not None else None,
        )
        if prepared_backings is not None
        else ()
    )
    held = prepared_backings.get(key) if prepared_backings is not None else None
    if held is not None:
        checked = _market_source_proof(MarketDataRepository(workspace), held.source_proof)
        if checked is not held.source_proof:
            held = replace(held, source_proof=checked)
            assert prepared_backings is not None
            prepared_backings[key] = held
        if history is not None and held.reused_history_hash is not None:
            return replace(held, reused_history_hash=history[0].head_hash)
        return held
    _, _, prepared = _read_workspace_component_inputs(
        workspace,
        formation=through,
        observed_at=observed_at,
        expected_source_hash=expected_source_hash,
        ordered_feature_ids=ordered_feature_ids,
        training_factor_ids=training_factor_ids,
        capture=True,
        history=history,
        inputs=inputs,
    )
    assert prepared is not None
    market = MarketDataRepository(workspace)
    with market.database.read_transaction() as connection:
        known = recorded_rebases(connection, market.path, prepared.ordered_listing_ids)
    if known or (history is not None and history[0].rebases):
        manifest = (workspace / RESEARCH_WORKSPACE_MANIFEST_NAME).exists()
        rule = (
            read_research_workspace_manifest(workspace).data_decision_rule if manifest else None
        ) or DataDecisionRule()
        columns = workspace_observation_history_columns(prepared)
        agreement = rule.rebase_agreement
        listings = prepared.ordered_listing_ids
        entries, keep = rebase_keep(history, listings, columns, known, agreement, rule.rule_hash)
        prepared = replace(prepared, rebases=entries, kept_rows=keep, rebase_agreement=agreement)
    if prepared_backings is not None:
        prepared_backings[key] = prepared
    return prepared


class StepBackings:
    """What one seal step holds between its components' preparations: decoded histories by their
    backing key, and captures (`prepare_workspace_component_inputs`), whose key ends with the
    identity of the history each was made over. Each history's readers are counted by its key
    before the first preparation, from each component's slot read
    (`StrategyScoringApplication.history_frontier`), and the history goes with the captures over
    it when its last reader finishes; a capture over none goes once no cold slot's component is
    left to finish."""

    def __init__(self, keys: Mapping[int, tuple[object, ...] | None]) -> None:
        """Count each history key's readers: the components whose slot loads under it."""
        self.decoded: WorkspaceObservationBacking = {}
        self.prepared: dict[tuple[object, ...], PreparedWorkspaceComponentInputs] = {}
        self._keys = dict(keys)
        self._readers = Counter(self._keys.values())

    def finished(self, index: int) -> None:
        """A component's last requested day is done: release what no unfinished one reads."""
        key = self._keys.pop(index)
        self._readers[key] -= 1
        if self._readers[key]:
            return
        del self._readers[key]
        held = self.decoded.pop(key, None) if key is not None else None
        over = None if held is None else id(held[0])
        for capture in [
            capture
            for capture in self.prepared
            if (capture[-1] is not None and capture[-1] == over)
            or (capture[-1] is None and None not in self._readers)
        ]:
            del self.prepared[capture]

    def clear(self) -> None:
        """Release everything this step holds."""
        self.decoded.clear()
        self.prepared.clear()


def workspace_score_source_identity(workspace: Path, *, of: Market | None = None) -> str:
    """Read the current qualified workspace score-source identity.

    Args:
        workspace: Caller-owned admitted workspace root.

    Returns:
        Deterministic identity of installed score inputs.
    """
    return workspace_input_status(workspace, of=of).source_identity


def workspace_input_status(workspace: Path, *, of: Market | None = None) -> InputStatus:
    """The workspace's installed input status, read whole once: the handle a stage or request
    carries, whose `recheck` reads only its recorded revisions."""
    return read_input_status(workspace, installed_data_update_binding(workspace, of=of))


def build_workspace_score_inputs(
    workspace: Path,
    *,
    formation: date,
    observed_at: datetime,
    expected_source_hash: str,
    ordered_feature_ids: tuple[str, ...] = (),
    prepared: PreparedWorkspaceComponentInputs | None = None,
    borrow_prepared: bool = False,
) -> FrozenPriceVolumeInputs:
    """Build exact qualified price-volume inference inputs for one completed formation.

    Args:
        workspace: Caller-owned admitted workspace root.
        formation: Explicit completed formation session.
        observed_at: Explicit calendar observation timestamp.
        expected_source_hash: Required exact workspace score source.
        ordered_feature_ids: Explicit inference feature selections.
        prepared: Optional Task-local maximum-cutoff history to project.
        borrow_prepared: Let a read-only consumer use the held lanes directly.

    Returns:
        Frozen source arrays assembled by the existing Data and Feature owners.
    """
    source, _ = read_workspace_component_inputs(
        workspace,
        formation=formation,
        observed_at=observed_at,
        expected_source_hash=expected_source_hash,
        ordered_feature_ids=ordered_feature_ids,
        prepared=prepared,
        borrow_prepared=borrow_prepared,
    )
    assert source is not None
    if prepared is None or not prepared.rebases:
        return source
    # The frozen observation lists the rebases its own rows and listings still need.
    rows, listings = len(source.formation_sessions), set(source.ordered_listing_ids)
    return replace(
        source,
        rebases=tuple(
            item.model_copy(
                update={
                    "rows": tuple((a, min(b, rows)) for a, b in item.rows if a < rows)
                    if item.listing_id in listings
                    else ()
                }
            )
            for item in prepared.rebases
        ),
        kept_rows=prepared.kept_rows,
        rebase_agreement=prepared.rebase_agreement,
    )


def read_workspace_component_inputs(
    workspace: Path,
    *,
    formation: date,
    observed_at: datetime,
    expected_source_hash: str,
    ordered_feature_ids: tuple[str, ...] = (),
    training_factor_ids: tuple[str, ...] = (),
    prepared: PreparedWorkspaceComponentInputs | None = None,
    borrow_prepared: bool = False,
    inputs: InputStatus | None = None,
) -> tuple[FrozenPriceVolumeInputs, PanelFeatureSourceArrays | None]:
    """Read exact qualified inference inputs and optional mature training support.

    Source identity is checked before and after reads. Membership, exclusions, calendar, causal
    outcomes and context arrays are supplied by their existing deterministic owners; unavailable
    future outcomes remain absent.

    Args:
        workspace: Caller-owned admitted workspace root.
        formation: Explicit completed formation session.
        observed_at: Explicit calendar observation timestamp.
        expected_source_hash: Required exact workspace score source.
        ordered_feature_ids: Explicit inference feature selections.
        training_factor_ids: Optional sorted unique factors selecting a mature training view.
        prepared: Optional Task-local maximum-cutoff history to project.
        borrow_prepared: A read-only consumer can borrow the Task's immutable lanes.
            Ordinary callers receive their own writable projection.
        inputs: Verified workspace status to recheck before using its source.

    Returns:
        Frozen inference inputs and optional training arrays with known one-session maturities.

    Raises:
        ValueError: Source changes, qualified support/calendar/sector coverage is absent or selected
            training support is invalid.
    """
    source, training, _ = _read_workspace_component_inputs(
        workspace,
        formation=formation,
        observed_at=observed_at,
        expected_source_hash=expected_source_hash,
        ordered_feature_ids=ordered_feature_ids,
        training_factor_ids=training_factor_ids,
        prepared=prepared,
        borrow_prepared=borrow_prepared,
        inputs=inputs,
    )
    assert source is not None
    return source, training


def _restated(
    head: WorkspaceObservationHistoryHead,
    proof: _PrefixProof,
    listings: tuple[str, ...],
    feature: Mapping[str, str],
) -> tuple[int, ...] | None:
    """The listings whose own proof moved while the shared axes held: only they rebuild (a
    corrected action, a restated history). A row worked out again from the same sources moves none.
    None where the axes moved, or the head holds no such proof."""
    if head.axes_proof != proof.axes or len(head.listing_digests) != len(listings):
        return None
    digests, current = head.listing_digests, proof.listings(feature)
    return tuple(c for c, name in enumerate(listings) if digests[c] != current[name])


def _reads(
    listings: tuple[str, ...], first: date, rebuilt: list[str], since: date
) -> tuple[tuple[tuple[str, ...], date], ...]:
    """Each read's listings and first session, as the cold path reads them: the kept listings
    from ``first``, the rebuilt ones from ``since``; each listing once, no empty read."""
    kept = tuple(name for name in listings if name not in set(rebuilt))
    return tuple((ids, start) for ids, start in ((kept, first), (tuple(rebuilt), since)) if ids)


def _bars(
    market: MarketDataRepository,
    reads: tuple[tuple[tuple[str, ...], date], ...],
    through: date,
    connection: Any,
) -> Iterator[tuple[str, pa.Table]]:
    """Stream one listing at a time through the shared Arrow read."""
    for ids, start in reads:
        with closing(
            market.raw_bar_tables(
                dict.fromkeys(ids, start), through=through, _connection=connection, as_iterator=True
            )
        ) as bars:
            yield from bars


def _fill_feature_values(
    feature: FeatureStateRepository,
    catalog: str,
    reads: tuple[tuple[tuple[str, ...], date], ...],
    end: date,
    factor_ids: tuple[str, ...],
    targets: Mapping[str, FloatArray],
    sessions: tuple[date, ...],
    listings: tuple[str, ...],
) -> None:
    """Fill the arrays from bounded Arrow batches keyed by session and listing."""
    import pyarrow as pa  # lazy: only a stored Feature read needs these arrays
    import pyarrow.compute as pc  # lazy: align the streamed Feature batches to the strategy axes

    session_axis = pa.array(sessions, pa.date32())
    listing_axis = pa.array(listings, pa.string())
    for ids, start in reads:
        for batch in feature.feature_rows(
            stream=True,
            listing_ids=ids,
            catalog_hash=catalog,
            start=start,
            end=end,
            factor_ids=factor_ids,
            _order_rows=False,
        ):
            at = pc.index_in(batch["session_date"], value_set=session_axis)
            if at.null_count:
                kept = pc.is_valid(at)
                batch = batch.filter(kept)
                at = pc.filter(at, kept)
            row = at.to_numpy()
            column = pc.index_in(batch["listing_id"], value_set=listing_axis).to_numpy()
            for name, target in targets.items():
                target[row, column] = batch[name].to_numpy(zero_copy_only=False)


def _rebuild_listings(
    values: FloatArray, frame: pd.DataFrame, spec: FactorSpec, rebuilt: list[str]
) -> FloatArray:
    """The values with the rebuilt listings' rows computed from their first session, as a cold
    capture computes them; the kernel groups its rows by listing (`PER_LISTING_EXTENSIONS`)."""
    if not rebuilt:
        return values
    mask = frame["listing_id"].isin(rebuilt).to_numpy()
    flat = values.reshape(-1).copy()
    flat[mask] = append_session_observation_values(
        frame[mask], spec, previous=None, compute=default_extension_kernel_registry().compute
    ).to_numpy(dtype=np.float64)
    return flat.reshape(values.shape)


def _compute_listing_formulas(
    columns: Mapping[str, np.ndarray[Any, Any]],
    specifications: tuple[FactorSpec, ...],
    cancelled: Callable[[], bool] | None = None,
) -> dict[str, FloatArray]:
    """Compute each recipe on complete histories for this worker's listings."""
    import pandas as pd  # lazy: only the worker that computes these formulas needs pandas

    compute = default_extension_kernel_registry().compute
    values = {}
    for spec in specifications:
        if cancelled is not None and cancelled():
            raise ExecutionStopped(CANCELLED)
        frame = pd.DataFrame(
            {
                field: columns[field]
                for field in ("session_date", "listing_id", *spec.required_fields)
                if field in columns
            },
            copy=False,
        )
        values[spec.factor_id] = append_session_observation_values(
            frame, spec, previous=None, compute=compute
        ).to_numpy(dtype=np.float64)
    return values


def _fill_listing_formulas(
    targets: Mapping[str, FloatArray],
    columns: Mapping[str, np.ndarray[Any, Any]],
    specifications: tuple[FactorSpec, ...],
    sessions: tuple[date, ...],
    listings: tuple[str, ...],
    admission: KeptWorkerAdmission,
) -> None:
    """Scatter complete listing histories and fill the Host's existing lanes in order."""
    rows, listing_count = len(sessions), len(listings)
    shape = (rows, listing_count)
    width = min(admission.width, listing_count)
    parts = np.array_split(np.arange(listing_count), width)
    fields = tuple(
        dict.fromkeys(field for spec in specifications for field in spec.required_fields)
    )
    session_axis = np.asarray(sessions, dtype=object)
    listing_axis = np.asarray(listings, dtype=object)
    with admission.calls(
        f"{__name__}:_compute_listing_formulas", workers=width, opens=(), preload_models=False
    ) as calls:
        for part in parts:
            calls.make(
                {
                    "columns": {
                        "session_date": np.repeat(session_axis, len(part)),
                        "listing_id": np.tile(listing_axis[part], rows),
                        **{
                            field: columns[field].reshape(shape)[:, part].reshape(-1)
                            for field in fields
                            if field in columns
                        },
                    },
                    "specifications": specifications,
                }
            )
        for part in parts:
            values = calls.answer()
            checkpoint()
            for name, value in values.items():
                targets[name][:, part] = value.reshape(rows, len(part))


def _tail_start(
    specification: FactorSpec,
    previous: FloatArray | None,
    shape: tuple[int, int],
    owned: tuple[FactorSpec, ...],
) -> int:
    """The first session an extension formula's frame needs: with a float restored prefix of
    whole sessions, an owned session recipe's declared finite history (its minimum observations
    less the new row) before its new sessions, whose values the append alone computes; else the
    first session, today's whole window. A recipe with no history frames its new sessions only."""
    if (
        previous is None
        or specification not in owned
        or previous.dtype != np.dtype(np.float64)
        or len(previous) % shape[1]
        or len(previous) > shape[0] * shape[1]
    ):
        return 0
    history = specification.minimum_observations - 1
    return int(max(0, min(len(previous) // shape[1], shape[0]) - history))


def _extension_columns(
    columns: dict[str, np.ndarray[Any, Any]],
    specifications: tuple[FactorSpec, ...],
    sessions: tuple[date, ...],
    listings: tuple[str, ...],
    *,
    training: bool,
    training_columns: Mapping[str, FloatArray],
    restored: Mapping[str, FloatArray] | None,
    rebuilt: list[str],
) -> dict[str, FloatArray]:
    shape = (len(sessions), len(listings))
    admission = (
        execution_port().kept_worker_admission()
        if training
        and restored is None
        and len(listings) > 1
        and PER_LISTING_EXTENSIONS.issuperset(
            {"close_to_close", *(spec.factor_id for spec in specifications)}
        )
        else None
    )
    if admission is not None:
        lanes = {
            spec.factor_id: (
                training_columns[spec.factor_id]
                if spec.factor_id in training_columns
                else np.empty(shape, dtype=np.float64)
            )
            for spec in specifications
        }
        _fill_listing_formulas(lanes, columns, specifications, sessions, listings, admission)
        return lanes

    import pandas as pd  # lazy: only the full extension kernels read a frame

    width, values, axes = len(listings), {}, {}
    # The owned session recipes, read once a call and only for a restored prefix: a rebuilt
    # listing reads its whole history, and a first build has no prefix to keep.
    owned = session_observation_factor_specs() if restored is not None and not rebuilt else ()
    for specification in specifications:
        name = specification.factor_id
        previous = restored["formula::" + name].reshape(-1) if restored is not None else None
        first = _tail_start(specification, previous, shape, owned)
        held = first * width  # leading rows the frame leaves out: the prefix holds their values
        if first not in axes:  # each window's session and listing columns are built once
            axes[first] = {
                "session_date": np.repeat(np.asarray(sessions[first:], dtype=object), width),
                "listing_id": np.tile(np.asarray(listings, dtype=object), len(sessions) - first),
            }
        frame = pd.DataFrame(
            {
                **axes[first],
                **{
                    field: columns[field][held:]
                    for field in specification.required_fields
                    if field in columns
                },
            }
        )
        lane: FloatArray = append_session_observation_values(
            frame,
            specification,
            previous=pd.Series(previous[held:]) if previous is not None else None,
            compute=default_extension_kernel_registry().compute,
        ).to_numpy(dtype=np.float64)
        if held and previous is not None:  # the frame left the prefix out: its values lead
            lane = np.concatenate((previous[:held], lane))
        lane = _rebuild_listings(lane.reshape(shape), frame, specification, rebuilt)
        training_column = training_columns.get(name)
        if training_column is not None:
            training_column[:] = lane
            lane = training_column
        values[name] = lane
    return values


def _kept_columns(columns: Mapping[str, FloatArray], kept: set[str]) -> Mapping[str, FloatArray]:
    """The kept history's columns, refused unless they are exactly the capture's."""
    expected = {
        *("ohlcv::" + name for name in ("open", "high", "low", "close", "volume")),
        "observations::dist_52w_high",
        "observations::dist_52w_low",
        "observations::close_to_close",
        "raw_simple",
        *("formula::" + name for name in kept),
    }
    if set(columns) != expected:
        raise ValueError("strategy_score.prepared_input_axis_invalid")
    return columns


class _Reuse(NamedTuple):
    """A capture's reuse of its kept history: the kept columns (whole, or all but the restated
    listings), the restated listing columns, and the current prefix's proof."""

    restored: Mapping[str, FloatArray] | None
    restated: tuple[int, ...]
    proved: _PrefixProof
    digests: tuple[str, ...]
    closed: tuple[str, ...]

    def parts(self) -> dict[str, Any]:
        """The capture's fields the next head seals: the current prefix's proof parts."""
        return {
            "dependency_prefix_hash": self.proved.whole,
            "axes_proof": self.proved.axes,
            "listing_digests": self.digests,
            "listing_closed": self.closed,
        }


def _kept_candidate(
    history: tuple[WorkspaceObservationHistoryHead, Mapping[str, FloatArray]] | None,
    listings: tuple[str, ...],
    sessions: tuple[date, ...],
    points: tuple[CausalExecutionSchedulePoint, ...],
) -> tuple[date, ...] | None:
    """The kept history's sessions when it is a prefix of today's axes, else None."""
    if history is None:
        return None
    head = history[0]
    kept: tuple[date, ...] = head.formation_sessions
    if (
        head.ordered_listing_ids == listings
        and len(kept) <= len(sessions)
        and kept == sessions[: len(kept)]
        and head.stable_session_count
        == sum(point.holding_end_session <= kept[-1] for point in points)
    ):
        return kept
    return None


def _carried_closed(
    head: WorkspaceObservationHistoryHead, listings: tuple[str, ...], end: date
) -> tuple[str, ...]:
    """The head's closed-year digests in sorted listing order, when they still answer for
    today's cutoff year (its prefix proved whole); else none, and they are read."""
    if len(head.listing_closed) != len(listings) or head.formation_sessions[-1].year != end.year:
        return ()
    closed_of = dict(zip(listings, head.listing_closed, strict=True))
    return tuple(closed_of[name] for name in sorted(listings))


def _kept_history_reuse(
    market: MarketDataRepository,
    feature: FeatureStateRepository,
    catalog: str,
    history: tuple[WorkspaceObservationHistoryHead, Mapping[str, FloatArray]] | None,
    *,
    world: _FormationWorld,
    points: tuple[CausalExecutionSchedulePoint, ...],
    observed_at: datetime,
    kept: set[str],
    selections: tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...], tuple[str, ...]],
) -> _Reuse:
    """Prove the kept history's prefix against the current sources and decide its reuse.

    The immutable child proves its own bytes. Reuse also needs the source owner to prove the
    *current* old values, not a revision or last date: whole when the prefix proof holds,
    listing by listing when it moved beside the same axes, whether or not a listing did.
    """
    kept_stored, selected_stored, kept_extensions, selected_extensions = selections
    sessions, listings = world.sessions, world.listings
    restored: Mapping[str, FloatArray] | None = None
    restated: tuple[int, ...] | None = None
    candidate_sessions = _kept_candidate(history, listings, sessions, points)
    same_columns = kept_stored == selected_stored and kept_extensions == selected_extensions
    ends = (
        (candidate_sessions[-1], sessions[-1])
        if candidate_sessions is not None and same_columns
        else (sessions[-1],)
    )
    with span("verify", "feature_prefix_proofs"):
        start = sessions[0]
        feature_proofs = feature.feature_source_prefix_proofs(
            listing_ids=listings,
            catalog_hash=catalog,
            start=start,
            ends=ends,
            factor_ids=selected_stored,
        )
        # A wider kept history's prefix is proved over its own Features, apart.
        kept_proof = (
            feature_proofs[0]
            if candidate_sessions is None or same_columns
            else feature.feature_source_prefix_proofs(
                listing_ids=listings,
                catalog_hash=catalog,
                start=start,
                ends=(candidate_sessions[-1],),
                factor_ids=kept_stored,
            )[0]
        )
    kept_prefix, whole = None, False
    listing_ends: tuple[date, ...] = (sessions[-1],)
    carried: tuple[str, ...] = ()
    if history is not None and candidate_sessions is not None:
        head, columns = history
        kept_prefix = _workspace_history_prefix_proof(
            market,
            feature,
            sessions=candidate_sessions,
            listings=listings,
            observed_at=observed_at,
            catalog_hash=catalog,
            factor_ids=kept_stored,
            extension_factor_ids=kept_extensions,
            feature_prefix_proof=kept_proof,
            calendar=world.calendar,
        )
        whole = kept_prefix.whole == head.dependency_prefix_hash
        if whole and same_columns:
            # The prefix held, its closed years with it: carry their digests, read the open year.
            carried = _carried_closed(head, listings, sessions[-1])
        elif not whole and same_columns and set(kept_extensions) <= PER_LISTING_EXTENSIONS:
            # Each listing's own values at the kept cutoff, so a restated listing rebuilds
            # alone; a cross-sectional kernel keeps the capture cold (no kept proofs read).
            listing_ends = (candidate_sessions[-1], sessions[-1])
    with span("verify", "feature_listing_proofs"):
        listing_proofs, closed = feature_source_listing_proofs(
            feature,
            listing_ids=listings,
            catalog_hash=catalog,
            start=start,
            ends=listing_ends,
            factor_ids=selected_stored,
            closed=carried,
        )
    if history is not None and kept_prefix is not None:
        head, columns = history
        restated = (
            _restated(head, kept_prefix, listings, listing_proofs[0]) if listing_ends[1:] else None
        )
        if restated is not None and len(restated) == len(listings):
            # Every listing at once: a history kept before 0.3.4 was proved by the values.
            by_value = feature_value_listing_proofs(
                feature,
                listing_ids=listings,
                catalog_hash=catalog,
                start=start,
                end=listing_ends[0],
                factor_ids=selected_stored,
            )
            restated = _restated(head, kept_prefix, listings, by_value)
        if whole or restated is not None:
            restored = rebased(_kept_columns(columns, kept), listings, head.rebases)
    with span("verify", "history_prefix_proof"):
        proved = _workspace_history_prefix_proof(
            market,
            feature,
            sessions=sessions,
            listings=listings,
            observed_at=observed_at,
            catalog_hash=catalog,
            factor_ids=selected_stored,
            extension_factor_ids=selected_extensions,
            feature_prefix_proof=feature_proofs[-1],
            world=world,
            calendar=world.calendar,
        )
    current = proved.listings(listing_proofs[-1])
    closed_of = dict(zip(sorted(listings), closed, strict=True))
    return _Reuse(
        restored,
        restated or (),
        proved,
        tuple(current[name] for name in listings),
        tuple(closed_of[name] for name in listings),
    )


def _formation_world(
    market: MarketDataRepository,
    feature: FeatureStateRepository,
    *,
    formation: date,
    observed_at: datetime,
) -> _FormationWorld:
    served = _world_snapshot(market)
    readiness = market.readiness.load("us-current-index-research")
    if readiness is None or readiness.active_manifest_id is None:
        raise ValueError("strategy_score.workspace_not_qualified")
    manifest = market.load_universe_manifest(readiness.active_manifest_id)
    sector = feature.current_sector_state(manifest)
    covered = market.manifest_raw_range(manifest)
    if sector is None or covered is None or not covered[0] <= formation <= covered[1]:
        raise ValueError("strategy_score.local_input_support_unavailable")
    # Only completed sessions exist here. Missing future maturities stay absent.
    calendar = load_calendar_schedule(("XNAS", "XNYS"), start=covered[0], end=formation)
    schedule_slice = calendar.closed(start=covered[0], end=formation, as_of_timestamp=observed_at)
    clocks = {}
    counts: dict[date, int] = {}
    for row in schedule_slice.to_pylist():
        day = row["session_date"]
        clocks[day] = row
        counts[day] = counts.get(day, 0) + 1
    axis = tuple(day for day in sorted(clocks) if counts[day] == 2)
    sessions = tuple(day for day in axis if day <= formation)
    if not sessions or sessions[-1] != formation:
        raise ValueError("strategy_score.formation_not_a_completed_session")
    schedule = market.membership_schedule(
        manifest.profile.market_profile_id,
        sessions=sessions,
        fallback_listing_ids=tuple(item.listing_id for item in manifest.listings),
    )
    # Historical leavers remain observations; already admitted future entrants
    # may warm up their own history without entering earlier references.
    listings = tuple(sorted(set(schedule.union) | set(schedule.admitted_listing_ids)))
    exclusions = PanelStateRepository(market.database, market_data=market).panel_source_exclusions(
        market_profile_id=manifest.profile.market_profile_id,
        sessions=sessions,
        listing_ids=listings,
    )
    return _FormationWorld(
        sector,
        clocks,
        axis,
        sessions,
        schedule,
        listings,
        exclusions,
        feature.sector_history(manifest, listing_ids=listings),
        served,
        manifest,
        calendar,
    )


def _schedule_through(schedule: MembershipSchedule, session: date) -> MembershipSchedule:
    """The schedule over its sessions through `session`, one of them: equal to resolving the same
    journal over those sessions, since each session's membership is read at its own close and the
    admitted roster is the journal's whole."""
    return MembershipSchedule(
        tuple(day for day in schedule.sessions if day <= session),
        tuple(
            replace(epoch, last_session=min(epoch.last_session, session))
            for epoch in schedule.epochs
            if epoch.first_session <= session
        ),
        tuple(
            replace(basis, last_session=min(basis.last_session, session))
            for basis in schedule.basis_ranges
            if basis.first_session <= session
        ),
        schedule.bootstrap,
        schedule.journal_sequence,
        schedule.admitted_listing_ids,
    )


def _projected_world(
    world: _FormationWorld,
    market: MarketDataRepository,
    feature: FeatureStateRepository,
    *,
    formation: date,
) -> _FormationWorld:
    """The world at an earlier formation, projected from a later one read under the same world
    snapshot and clock: its calendar, sessions and membership are the later one's through the
    formation, as each session's are its own. The Panel exclusions and the Sector history are
    read at the formation, as a fresh read reads them: an undated exclusion starts at the last
    session, and the history covers the formation's own listings."""
    schedule = _schedule_through(world.schedule, formation)
    listings = tuple(sorted(set(schedule.union) | set(schedule.admitted_listing_ids)))
    sessions = tuple(day for day in world.sessions if day <= formation)
    exclusions = PanelStateRepository(market.database, market_data=market).panel_source_exclusions(
        market_profile_id=world.manifest.profile.market_profile_id,
        sessions=sessions,
        listing_ids=listings,
    )
    return _FormationWorld(
        world.sector,
        {day: row for day, row in world.clocks.items() if day <= formation},
        tuple(day for day in world.axis if day <= formation),
        sessions,
        schedule,
        listings,
        exclusions,
        feature.sector_history(world.manifest, listing_ids=listings),
        world.served,
        world.manifest,
        world.calendar.through(formation),
    )


def _read_workspace_component_inputs(
    workspace: Path,
    *,
    formation: date,
    observed_at: datetime,
    expected_source_hash: str,
    ordered_feature_ids: tuple[str, ...] = (),
    training_factor_ids: tuple[str, ...] = (),
    prepared: PreparedWorkspaceComponentInputs | None = None,
    borrow_prepared: bool = False,
    capture: bool = False,
    history: tuple[WorkspaceObservationHistoryHead, Mapping[str, FloatArray]] | None = None,
    inputs: InputStatus | None = None,
) -> tuple[
    FrozenPriceVolumeInputs | None,
    PanelFeatureSourceArrays | None,
    PreparedWorkspaceComponentInputs | None,
]:
    import pandas as pd  # lazy: pandas loads where it is used, not at the Host's start

    market = MarketDataRepository(workspace)
    if prepared is None:
        # The source before the reads, and after them by its recorded revisions.
        inputs = (
            workspace_input_status(workspace)
            if inputs is None or inputs.root != workspace.resolve()
            else inputs.recheck()
        )
        if inputs.source_identity != expected_source_hash:
            raise ValueError("strategy_score.source_revision_changed")
        proof = _market_source_proof(market) if capture else None
    else:
        # The capture verified this identity around its proof of the store's bytes: the same
        # bytes carry its store-held values now. The Panel's files are the Task's to check
        # before it publishes; the capture's world serves while world has not moved since.
        if (
            prepared.workspace != workspace.resolve()
            or prepared.source_hash != expected_source_hash
            or prepared.observed_at != observed_at
            or formation > prepared.through
        ):
            raise ValueError("strategy_score.prepared_input_binding_invalid")
        proof = _market_source_proof(market, prepared.source_proof)
    from ..research_authoring.feature_activations import (  # lazy: as its data update binds it
        workspace_feature_catalog,
    )

    # The repository reads the catalog the workspace's data update binds: its activations too.
    catalog = workspace_feature_catalog(workspace)
    feature = FeatureStateRepository(market.database, market_data=market, installed_catalog=catalog)
    # A formation the capture holds reads its world from the capture's, read once at its
    # latest formation, while world has not moved since; any other reads its own.
    world = (
        _formation_world(market, feature, formation=formation, observed_at=observed_at)
        if prepared is None
        or formation not in prepared.world.sessions
        or prepared.world.served != _world_snapshot(market)
        else prepared.world
        if formation == prepared.through
        else _projected_world(prepared.world, market, feature, formation=formation)
    )
    sector, clocks, axis, sessions, schedule, listings, exclusions, sector_history, _, _, _ = world
    shape = (len(sessions), len(listings))
    if prepared is None:
        ohlcv: dict[str, FloatArray] = {
            name: np.full(shape, np.nan, dtype=np.float64)
            for name in ("open", "high", "low", "close", "volume")
        }
        raw_simple: FloatArray = np.full(shape, np.nan, dtype=np.float64)
    method = build_installed_execution_outcome_method_catalog().resolve(ONE_SESSION_RECIPE_ID)
    points = resolve_schedule_points(recipe=method, ordered_sessions=axis, session_clocks=clocks)
    by_formation = {point.formation_session: point for point in points}
    extension = {
        s.factor_id: s
        for s in (*session_observation_factor_specs(), *session_liquidity_factor_specs())
    }
    formula_ids = _formula_ids(ordered_feature_ids, training_factor_ids)
    stored = (
        tuple(sorted((set(formula_ids) | {"mom_252_21"}) - extension.keys())) if formula_ids else ()
    )
    selected_stored = tuple(sorted({"dist_52w_high", "dist_52w_low", *stored}))
    selected_extensions = tuple(
        sorted({"close_to_close", *(name for name in formula_ids if name in extension)})
    )
    # A kept history serves when it holds every column this capture needs; its prefix is proved
    # over the Features it was kept for, so a renewal day's wider history serves the next day.
    kept_stored, kept_extensions = selected_stored, selected_extensions
    needed = {*stored, *(name for name in formula_ids if name in extension)}
    kept = needed
    if capture and history is not None:
        kept = {name.split("::", 1)[1] for name in history[1] if name.startswith("formula::")}
        if (
            needed
            <= kept
            <= set(feature._feature_factor_ids(catalog.binding.catalog_hash)) | set(extension)
        ):
            kept_stored = tuple(
                sorted({"dist_52w_high", "dist_52w_low", *(kept - extension.keys())})
            )
            kept_extensions = tuple(sorted({"close_to_close", *(kept & extension.keys())}))
        else:
            history = None
    proof_parts: dict[str, Any] = {}
    restored: Mapping[str, FloatArray] | None = None
    restated: tuple[int, ...] = ()
    reused_count = return_start = 0
    if capture:
        reuse = _kept_history_reuse(
            market,
            feature,
            catalog.binding.catalog_hash,
            history,
            world=world,
            points=points,
            observed_at=observed_at,
            kept=kept,
            selections=(kept_stored, selected_stored, kept_extensions, selected_extensions),
        )
        restored, restated = reuse.restored, reuse.restated
        if restored is not None and history is not None:
            reused_count = len(history[0].formation_sessions)
            return_start = history[0].stable_session_count
            for name in ohlcv:
                ohlcv[name][:reused_count] = restored["ohlcv::" + name]
            raw_simple[:reused_count] = restored["raw_simple"]
        proof_parts = reuse.parts()
    rebuilt = [listings[column] for column in restated]
    listing_positions = {listing: index for index, listing in enumerate(listings)}
    formation_days = (
        np.asarray(sessions, dtype="datetime64[D]")
        if prepared is None or schedule.bootstrap is not None
        else None
    )
    if prepared is None:
        assert formation_days is not None
        scheduled_rows: NDArray[np.intp] = np.asarray(
            [index for index, session in enumerate(sessions) if session in by_formation],
            dtype=np.intp,
        )
        dividend_windows = ExecutionDividendWindows(
            recipe=method,
            ordered_sessions=axis,
            points=tuple(by_formation[sessions[index]] for index in scheduled_rows),
        )
        first_moving_point = int(np.searchsorted(scheduled_rows, return_start))
        with market._connect(read_only=True) as connection, connection.snapshot():
            with span("materialize", "ohlcv_returns"):
                actions_by_listing = market.actions_by_listing(listings, _connection=connection)
                actions = [actions_by_listing[listing] for listing in listings]
                for values in (*ohlcv.values(), raw_simple):
                    values[:, restated] = np.nan
                # Fill the arrays from one ordered bar read per history group.
                for listing, bars in _bars(
                    market,
                    _reads(listings, sessions[return_start], rebuilt, sessions[0]),
                    formation,
                    connection,
                ):
                    column = listing_positions[listing]
                    observed_opens = ExecutionOpens(bars)
                    bar_rows = observed_opens.row_offsets(formation_days)
                    target_rows = np.flatnonzero(bar_rows >= 0)
                    source_rows = bar_rows[target_rows]
                    for name, target in ohlcv.items():
                        values = (
                            observed_opens.opens if name == "open" else bars.column(name).to_numpy()
                        )
                        target[target_rows, column] = values[source_rows]
                    try:
                        dividends = _action_dividends(actions[column], through=formation)
                    except ValueError as error:
                        if proof is not None:
                            try:
                                _market_source_proof(market, proof)
                            except ValueError as changed:
                                raise changed from error
                        raise

                    start = 0 if column in restated else first_moving_point
                    amounts = dividend_windows.read(dividends, start=start)
                    stop = start + amounts.values.size
                    entry_rows = observed_opens.row_offsets(dividend_windows.entry_days[start:stop])
                    holding_rows = observed_opens.row_offsets(
                        dividend_windows.holding_days[start:stop]
                    )
                    values = execution_values_for_columns(
                        observed_opens.columns(entry_rows),
                        observed_opens.columns(holding_rows),
                        amounts.values,
                    )
                    amounts.require_complete()
                    raw_simple[scheduled_rows[start:stop], column] = values.simple_return
            observed: dict[str, FloatArray] = {
                name: np.full(shape, np.nan, dtype=np.float64)
                for name in ("dist_52w_high", "dist_52w_low")
            }
            if restored is not None:
                for name in observed:
                    observed[name][:reused_count] = restored["observations::" + name]
                    observed[name][:, restated] = np.nan
            with span("read", "feature_rows"):
                first = sessions[reused_count] if reused_count < len(sessions) else formation
                _fill_feature_values(
                    feature,
                    catalog.binding.catalog_hash,
                    _reads(listings, first, rebuilt, sessions[0]),
                    formation,
                    ("dist_52w_high", "dist_52w_low"),
                    observed,
                    sessions,
                    listings,
                )
    else:
        if sessions != prepared.formation_sessions[: len(sessions)] or not set(listings) <= set(
            prepared.ordered_listing_ids
        ):
            raise ValueError("strategy_score.prepared_input_axis_invalid")
        positions_by_listing = {
            listing: index for index, listing in enumerate(prepared.ordered_listing_ids)
        }
        column_positions = [positions_by_listing[listing] for listing in listings]
        first_column = column_positions[0]
        last_column = first_column + len(listings)
        columns = (
            slice(first_column, last_column)
            if column_positions == list(range(first_column, last_column))
            else column_positions
        )

        def bounded(values: FloatArray) -> FloatArray:
            selected = values[: len(sessions), columns]
            return selected if borrow_prepared else selected.copy()

        ohlcv = {name: bounded(values) for name, values in prepared.ohlcv.items()}
        observed = {name: bounded(values) for name, values in prepared.observations.items()}
        raw_simple = bounded(prepared.raw_simple)
        # Only maturities visible at this cutoff are admitted, including the
        # trailing observation rows which were mature at the later capture.
        tail = raw_simple[len(points) :]
        if not np.all(tail.view(np.uint64) == np.float64(np.nan).view(np.uint64)):
            if not raw_simple.flags.writeable:
                raw_simple = raw_simple.copy()
            raw_simple[len(points) :] = np.nan
        actions = [prepared.actions[column] for column in column_positions]
        for listing_actions in actions:
            _action_dividends(listing_actions, through=formation)
    reference_eligible: BoolArray | None = None
    nominal: IntArray | None = None
    if not capture and schedule.bootstrap is not None:
        reference_eligible = np.zeros(shape, dtype=np.bool_)
        nominal = np.empty(len(sessions), dtype=np.int64)
        for rows, columns in schedule.epoch_columns(listing_positions):
            reference_eligible[rows, columns] = True
            nominal[rows] = len(columns)
        assert formation_days is not None
        for exclusion in exclusions:
            left = formation_days.searchsorted(np.datetime64(exclusion.first_session))
            right = formation_days.searchsorted(np.datetime64(exclusion.last_session), side="right")
            reference_eligible[left:right, listing_positions[exclusion.listing_id]] = False
        # A missing close is not a usable observation. Zero volume is retained;
        # each selected feature still decides its own mathematical availability.
        reference_eligible &= np.isfinite(ohlcv["close"]) & (ohlcv["close"] > 0.0)
        reference_eligible.setflags(write=False)
        nominal.setflags(write=False)
    # This formula's kernel is installed, although the ordinary stored catalog
    # need not materialize its column. Invoke its owner; do not invent an alias
    # or change the workspace's global Feature catalog.
    if prepared is None:
        observation_frame = pd.DataFrame(
            {
                "session_date": np.repeat(np.asarray(sessions, dtype=object), len(listings)),
                "listing_id": np.tile(np.asarray(listings, dtype=object), len(sessions)),
                "close_split_adjusted": ohlcv["close"].reshape(-1),
            }
        )
        observation_spec = next(
            value
            for value in session_observation_factor_specs()
            if value.factor_id == "close_to_close"
        )
        with span("features", "close_to_close"):
            observed["close_to_close"] = _rebuild_listings(
                append_session_observation_values(
                    observation_frame,
                    observation_spec,
                    previous=(
                        pd.Series(restored["observations::close_to_close"].reshape(-1))
                        if restored is not None
                        else None
                    ),
                    compute=default_extension_kernel_registry().compute,
                )
                .to_numpy(dtype=np.float64)
                .reshape(shape),
                observation_frame,
                observation_spec,
                rebuilt,
            )
        del observation_frame
    formula_values: dict[str, FloatArray] = {}
    training_lanes: FloatArray | None = None
    if formula_ids:
        required = set(stored) | (set(formula_ids) & extension.keys())
        if prepared is not None and not required <= prepared.formula_values.keys():
            # A renewed authority can ask for another Feature set. The ordinary
            # full reader retains the new authority's exact declaration.
            result = _read_workspace_component_inputs(
                workspace,
                formation=formation,
                observed_at=observed_at,
                expected_source_hash=expected_source_hash,
                ordered_feature_ids=ordered_feature_ids,
                training_factor_ids=training_factor_ids,
                inputs=inputs,
            )
            _market_source_proof(market, proof)
            return result
        if prepared is not None:
            selected = (*stored, *(name for name in formula_ids if name in extension))
            if training_factor_ids and not capture and set(training_factor_ids) <= set(selected):
                # The training view and the named observations share one copy of the training
                # lanes, as the full reader's do: each borrowed column set is taken into its lane
                # once, never selected and then stacked again.
                training_lanes = np.empty((len(training_factor_ids), *shape), dtype=np.float64)
                for lane, name in zip(training_lanes, training_factor_ids, strict=True):
                    held = prepared.formula_values[name][: len(sessions)]
                    if isinstance(columns, slice):
                        lane[...] = held[:, columns]
                    else:
                        # The capture's own positions, checked against its listings above: "clip"
                        # gathers into the lane directly, where "raise" would buffer `out`.
                        np.take(held, columns, axis=1, out=lane, mode="clip")
            lanes = (
                {}
                if training_lanes is None
                else dict(zip(training_factor_ids, training_lanes, strict=True))
            )
            formula_values = {
                name: lanes[name] if name in lanes else bounded(prepared.formula_values[name])
                for name in selected
            }
        else:
            training_columns: dict[str, FloatArray] = {}
            if training_factor_ids and not capture:
                # Named frozen observations and the mature training view use the same
                # Formula cells. Keep each named lane contiguous for the artifact writer.
                training_lanes = np.empty((len(training_factor_ids), *shape), dtype=np.float64)
                training_columns = dict(zip(training_factor_ids, training_lanes, strict=True))
            for name in stored:
                training_column = training_columns.get(name)
                if training_column is None:
                    training_column = np.empty(shape, dtype=np.float64)
                training_column.fill(np.nan)
                formula_values[name] = training_column
            if restored is not None:
                for name in stored:
                    formula_values[name][:reused_count] = restored["formula::" + name]
                    formula_values[name][:, restated] = np.nan
            with span("read", "formula_rows"):
                first = sessions[reused_count] if reused_count < len(sessions) else formation
                _fill_feature_values(
                    feature,
                    catalog.binding.catalog_hash,
                    _reads(listings, first, rebuilt, sessions[0]),
                    formation,
                    stored,
                    formula_values,
                    sessions,
                    listings,
                )
            frame_columns = {
                **{
                    f"{name}_split_adjusted": ohlcv[name].reshape(-1)
                    for name in ("open", "high", "low", "close")
                },
                "volume": ohlcv["volume"].reshape(-1),
                "close_raw": ohlcv["close"].reshape(-1),
                "volume_raw": ohlcv["volume"].reshape(-1),
            }
            specifications = tuple(extension[name] for name in formula_ids if name in extension)
            if specifications:
                filled_training_lanes = False

                def compute_extensions() -> dict[str, FloatArray]:
                    with span("features", "extension_formulas"):
                        return _extension_columns(
                            frame_columns,
                            specifications,
                            sessions,
                            listings,
                            training=bool(training_factor_ids),
                            training_columns=training_columns,
                            restored=restored,
                            rebuilt=rebuilt,
                        )

                def freeze_extensions() -> tuple[tuple[str, FloatArray], ...]:
                    nonlocal filled_training_lanes
                    values = compute_extensions()
                    filled_training_lanes = True
                    return tuple(_immutable_arrays(values, {}, "").items())

                if (
                    training_factor_ids
                    and restored is None
                    and PER_LISTING_EXTENSIONS.issuperset(selected_extensions)
                ):
                    # Bind the actual numerical inputs, including a change not described by
                    # the source revision. A restored prefix keeps its own checked path.
                    fields = sorted(
                        {
                            field
                            for spec in specifications
                            for field in spec.required_fields
                            if field in frame_columns
                        }
                    )
                    extension_columns = verified_request_value(
                        (
                            "workspace-extension-columns",
                            workspace.resolve(),
                            catalog.binding.catalog_hash,
                            expected_source_hash,
                            formation,
                            sessions,
                            listings,
                            tuple(spec.factor_id for spec in specifications),
                            tuple(
                                zip(
                                    fields,
                                    alpha_model_array_content_hashes(
                                        tuple(frame_columns[field] for field in fields)
                                    ),
                                    strict=True,
                                )
                            ),
                        ),
                        freeze_extensions,
                        nbytes=lambda values: sum(value.nbytes for _, value in values),
                    )
                else:
                    extension_columns = tuple(compute_extensions().items())
                for name, values in extension_columns:
                    training_column = training_columns.get(name)
                    if training_column is not None:
                        if not filled_training_lanes and values is not training_column:
                            training_column[:] = values
                        values = training_column
                    formula_values[name] = values
            del frame_columns
    # The Sector each session reads, the store's history over these names.
    if sector_history is None or set(listings) - set(sector_history):
        raise ValueError("strategy_score.sector_coverage_incomplete")
    mapping = sector_subset(sector_history, listings)
    sectors = sector_ids(mapping)
    if capture:
        if training_factor_ids and (
            not points or tuple(sorted(set(training_factor_ids))) != training_factor_ids
        ):
            raise ValueError("strategy_score.training_source_axis_invalid")
        assert proof is not None
        previous = restored if restored is not None and reused_count == len(sessions) else {}
        raw_simple = _immutable_arrays({"raw_simple": raw_simple}, previous, "")["raw_simple"]
        held_history = PreparedWorkspaceComponentInputs(
            workspace=workspace.resolve(),
            through=formation,
            observed_at=observed_at,
            source_hash=expected_source_hash,
            source_proof=proof,
            formation_sessions=sessions,
            ordered_listing_ids=listings,
            ohlcv=_immutable_arrays(ohlcv, previous, "ohlcv::"),
            observations=_immutable_arrays(observed, previous, "observations::"),
            formula_values=_immutable_arrays(formula_values, previous, "formula::"),
            raw_simple=raw_simple,
            actions=tuple(actions),
            world=world,
            stable_session_count=len(points),
            reused_history_hash=(
                history[0].head_hash if restored is not None and history and not restated else None
            ),
            restated_listing_ids=tuple(rebuilt),
            **proof_parts,
        )
        # The same bytes as at the identity check above carry the same identity and world.
        checked = _market_source_proof(market, proof)
        return (
            None,
            None,
            (held_history if checked is proof else replace(held_history, source_proof=checked)),
        )
    raw_log = np.log1p(raw_simple)
    holdings = tuple(
        by_formation[session].holding_end_session if session in by_formation else None
        for session in sessions
    )
    known = tuple(point.formation_session for point in points)
    states, _identity = compile_sector_context_arrays(
        sessions=known,
        holding_end_sessions=tuple(point.holding_end_session for point in points),
        listing_ids=listings,
        raw_log_returns=raw_log[: len(known)],
        target_evidence_hash=expected_source_hash,
        sector_by_listing_id=mapping,
        sector_revision=sector.sector_revision,
        output_sessions=sessions,
        reference_eligible=(
            reference_eligible[: len(known)] if reference_eligible is not None else None
        ),
    )
    interactions: FloatArray = np.full((len(sessions), 2), np.nan, dtype=np.float64)
    if training_factor_ids:
        reference = feature.market_reference("SPY")
        if reference is None:
            raise ValueError("strategy_score.training_market_reference_absent")
        points_by_session = reference_adjusted_closes(
            feature,
            str(reference["listing_id"]),
            daily_price_basis=world.manifest.profile.daily_price_basis,
            start=sessions[0],
            through=formation,
        )
        if set(sessions) - points_by_session.keys():
            raise ValueError("strategy_score.training_market_reference_incomplete")
        interactions = interaction_market_state_children(
            pd.DataFrame(
                {
                    "session_date": sessions,
                    "listing_id": [str(reference["listing_id"])] * len(sessions),
                    "market_provider_adjusted_close": [points_by_session[d] for d in sessions],
                }
            )
        ).to_numpy(dtype=np.float64)
    sector_context, market_context = assemble_panel_context_arrays(
        formation_sessions=sessions,
        holding_end_sessions=holdings,
        ordered_listing_ids=listings,
        ordered_sector_ids=sectors,
        sector_by_listing_id=mapping,
        raw_log_execution_returns=raw_log,
        raw_simple_execution_returns=raw_simple,
        sector_state_values=states,
        # Inference does not need these columns; the frozen training-support
        # view does. Its values come from the existing Feature owner, not zeros.
        market_interaction_state_values=interactions,
        observation_returns=observed["close_to_close"],
        observation_high_distance=observed["dist_52w_high"],
        observation_low_distance=observed["dist_52w_low"],
        observation_volume_state=formula_values.get("volume_zscore_21"),
        observation_dollar_volume=formula_values.get("session_dollar_volume"),
        reference_eligible=reference_eligible,
        selected_sector_source_ids=None if training_factor_ids else ("sector_trend_20",),
        selected_market_source_ids=(
            None
            if training_factor_ids
            else (
                "market_drawdown_252",
                "observed_breadth_positive_share",
                "observed_new_high_low_share",
            )
        ),
    )
    del observed, states, interactions
    if (
        prepared is None
        and inputs is not None
        and inputs.recheck().source_identity != expected_source_hash
    ):
        raise ValueError("strategy_score.source_revision_changed")
    source = FrozenPriceVolumeInputs(
        formation_sessions=sessions,
        ordered_listing_ids=listings,
        sector_by_listing_id=mapping,
        **ohlcv,
        market_context_values=(
            market_context[:, [3, 8, 15]]
            if training_factor_ids
            else np.asfortranarray(market_context)
        ),
        sector_trend_values=(
            sector_context[:, :, 1] if training_factor_ids else sector_context.squeeze(axis=-1)
        ),
        source_binding_hash=expected_source_hash,
        formula_values=formula_values,
        reference_eligible=reference_eligible,
        nominal_member_count=nominal,
    )
    training = None
    if training_factor_ids:
        # A training view contains only rows with a known h1 maturity. Daily
        # inference retains the later observations without any target columns.
        size = len(points)
        if not size or tuple(sorted(set(training_factor_ids))) != training_factor_ids:
            raise ValueError("strategy_score.training_source_axis_invalid")
        target, _ = compile_frozen_component_training_targets(
            source=source,
            formation_sessions=sessions[:size],
            holding_end_sessions=tuple(p.holding_end_session for p in points),
            raw_log_returns=raw_log[:size],
            simple_returns=raw_simple[:size],
            target_method_id=TRAINING_TARGET_METHOD_ID,
            reference_eligible=(
                reference_eligible[:size] if reference_eligible is not None else None
            ),
            nominal_member_count=(nominal[:size] if nominal is not None else None),
        )
        if training_lanes is not None:
            for name in training_factor_ids:
                formula_values[name].setflags(write=False)
            training_lanes.setflags(write=False)
            formula = np.moveaxis(training_lanes[:, :size], 0, -1)
        else:
            formula = np.stack(
                [formula_values[name][:size] for name in training_factor_ids], axis=-1
            )
        arrays = [
            formula,
            target,
            raw_log[:size],
            raw_simple[:size],
            sector_context[:size],
            market_context[:size],
        ]
        for values in arrays:
            values.setflags(write=False)
        training = PanelFeatureSourceArrays(
            formation_sessions=sessions[:size],
            holding_end_sessions=tuple(p.holding_end_session for p in points),
            ordered_listing_ids=listings,
            ordered_factor_ids=training_factor_ids,
            absolute_state_factor_ids=training_factor_ids,
            ordered_sector_ids=sectors,
            sector_by_listing_id=mapping,
            raw_formula_values=formula,
            total_return_target_z=target,
            raw_log_execution_returns=arrays[2],
            raw_simple_execution_returns=arrays[3],
            sector_context_values=arrays[4],
            market_context_values=arrays[5],
            source_identity_hashes=MappingProxyType({"workspace": expected_source_hash}),
            reference_eligible=(
                reference_eligible[:size] if reference_eligible is not None else None
            ),
        )
    if proof is not None:
        _market_source_proof(market, proof)
    return source, training, prepared
