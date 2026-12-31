"""Workspace input maintenance over existing owners; never Factor research."""

from __future__ import annotations

from collections.abc import (
    Callable,
    Collection,
    Iterable,
    Iterator,
    Mapping,
    MutableMapping,
    Sequence,
)
from contextlib import nullcontext
from dataclasses import asdict, dataclass, replace
from datetime import date, datetime
from os.path import lexists
from pathlib import Path
from typing import Any, ClassVar, cast
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

import duckdb

from alphalattice.capabilities.data.market_days import session_after
from alphalattice.capabilities.domain_contracts.bounded_memo import FULL_PROOF, BoundedMemo
from alphalattice.capabilities.domain_contracts.identity import canonical_hash, schema_structure
from alphalattice.capabilities.domain_contracts.project_layout import resolve_playpen_root
from alphalattice.control.data_platform.contracts import DataRemediationExecutionReceipt
from alphalattice.control.data_platform.index_changes import (
    IndexOwes,
    IndexRule,
    IndexTaken,
    renames_said,
)
from alphalattice.control.data_platform.maintenance.contracts import (
    ListingMarketDataChange,
    MaintenanceStatus,
    MaintenanceTrigger,
    WorkingManifestBind,
    WorkspaceDataChange,
    WorkspaceDataUpdateBinding,
    WorkspaceDataUpdatePlan,
    WorkspaceDataUpdateReceipt,
    WorkspaceInputStatus,
    WorkspaceMaintenanceRequest,
    WorkspaceValuationGrant,
    workspace_maintenance_data_policy_hash,
)
from alphalattice.control.data_platform.maintenance.data_changes import (
    BookObligations,
    WorkspaceDataChanges,
)
from alphalattice.control.data_platform.maintenance.registry import (
    DuckDbWorkspaceMaintenanceRegistry,
)
from alphalattice.control.data_platform.readiness import (
    SourceLoader,
    WorkspaceConsentAction,
    WorkspaceReadinessConsent,
    WorkspaceReadinessGate,
    WorkspaceReadinessStatus,
    build_workspace_readiness,
    latest_settled_session,
    latest_settled_us_session,
    source_check_due,
    source_verification_failed,
)
from alphalattice.control.data_platform.task_telemetry import TaskTelemetry
from alphalattice.control.product_host.composition.application_session import (
    WorkspaceApplicationSession,
)
from alphalattice.control.product_host.composition.research_workspace import (
    RESEARCH_WORKSPACE_MANIFEST_NAME,
    ResearchWorkspaceManifest,
    ResearchWorkspaceManifestHolder,
    create_research_workspace_manifest,
    held,
    manifest_fields_hash,
    read_research_workspace_manifest,
    update_research_workspace_manifest,
)
from alphalattice.control.product_host.composition.task_kinds import admission_waits_for
from alphalattice.control.product_host.composition.workspace import WorkspaceRuntime
from alphalattice.control.product_host.data_preparation.left_out import left_out_by_update
from alphalattice.control.product_host.storage.backup import (
    defer_automatic_backup,
    settle_automatic_backup,
)
from alphalattice.control.product_host.storage.inventory import require_storage_capacity
from alphalattice.control.product_host.storage.plan_previews import (
    PLAN_PREVIEWS_DIRECTORY,
    PreviewRegistry,
)
from alphalattice.control.product_host.storage.retention import require_no_pending_cleanup
from alphalattice.control.task_control.contracts import (
    ResearchGoal,
    ResearchPlan,
    StageFailureCause,
    TaskEvidence,
    TaskExecution,
    TaskExecutionCompatibility,
    TaskInputEnvelope,
    TaskLifecycle,
    TaskRecord,
    TaskReplan,
    WorkItemDefinition,
)
from alphalattice.control.task_control.file_list import OWN_LIST
from alphalattice.control.task_control.registry import (
    DuckDbTaskControlRegistry,
    resolve_task_control_database,
)
from alphalattice.control.task_control.runner import (
    StageDisposition,
    StageExecutionResult,
)
from alphalattice.control.workspace_runtime.artifacts import ArtifactResolver
from alphalattice.control.workspace_runtime.content_store import ContentAddressedStoreError
from alphalattice.control.workspace_runtime.database import WorkspaceDatabase
from alphalattice.control.workspace_runtime.mutation_gate import WorkspaceMutationGate
from alphalattice.control.workspace_runtime.network_access import network_access
from alphalattice.control.workspace_runtime.paths import resolve_confined
from alphalattice.control.workspace_runtime.storage.readiness import WorkspaceReadinessRecord
from alphalattice.control.workspace_runtime.verified_facts import verified_file_digest
from alphalattice.control.workspace_runtime.writer_lease import WorkspaceWriterLease
from alphalattice.foundation.data_layer.panel_storage import (
    PanelFileSizes,
    PanelPathEscape,
    panel_files_stand,
    verify_panel_manifest_files,
)
from alphalattice.foundation.factor_research.publication.artifacts import (
    FactorResearchArtifactStore,
)
from alphalattice.foundation.feature_engine.contracts import panel_as_of_listing_identity
from alphalattice.foundation.feature_engine.producers.reference_data import (
    SPY_REFERENCE_ID,
    MarketReference,
)
from alphalattice.foundation.feature_engine.storage.repositories import (
    FeatureStateRepository,
    PanelStateRepository,
)
from alphalattice.foundation.market_data_ops.runtime.asked_names import AskedNames
from alphalattice.foundation.market_data_ops.runtime.universe_maintenance import (
    CurrentUniverseMaintenance,
    current_universe_maintenance_id,
)
from alphalattice.foundation.market_data_ops.runtime.universe_onboarding import (
    CurrentUniverseOnboardingStatus,
)
from alphalattice.foundation.market_data_ops.sources.local_file import LocalFileMarketDataProvider
from alphalattice.foundation.market_data_ops.sources.manifest import (
    UniverseManifest,
    read_market_profile,
)
from alphalattice.foundation.market_data_ops.sources.membership import (
    MembershipEvent,
    standing_events,
)
from alphalattice.foundation.market_data_ops.sources.providers import (
    HistoricalHydrationProvider,
    MarketDataProvider,
    fetches_locally,
    market_provider,
)
from alphalattice.foundation.market_data_ops.storage import market_snapshots, world_reads
from alphalattice.foundation.market_data_ops.storage.duckdb import (
    CurrentUniverseMaintenanceListing,
    ManifestTransitionRecord,
    MarketDataRepository,
)
from alphalattice.foundation.market_data_ops.storage.listing_markets import own_market
from alphalattice.foundation.market_data_ops.storage.listing_terms import (
    WorkbookRefused,
    keep_workspace_hkex_terms,
    listing_terms_history,
    workspace_hkex_terms_pending,
)
from alphalattice.foundation.market_data_ops.storage.world import market_of
from alphalattice.foundation.research_foundation.contracts import (
    PreResearchDeskSafeProjection,
    ResearchFoundationBinding,
)
from alphalattice.interface.local_application.dispatcher import CommandAdmission
from alphalattice.interface.local_application.failure_codes import public_failure
from alphalattice.interface.local_application.message_catalog import filled
from alphalattice.kernel import storage
from alphalattice.kernel.files import path_spelling, resolved_path
from alphalattice.kernel.identity import integrity_blake3_canonical
from alphalattice.markets import MARKETS, Market, market_file
from alphalattice.markets import market as market_named

PROFILE = (
    resolve_playpen_root(Path(__file__)) / "config/market-profiles/us-current-index-research.yaml"
)
PLAN_FIELDS = ("data_update",)
"""The manifest fields a plan reads: the data update binding it runs under and writes. A plan binds
them, never the whole manifest, so a publication of fields it does not read leaves it applicable
(OW10)."""

DATA_UPDATE_TASK_KIND = "workspace_data_update"
_STAGES = ("validate_update_request", "maintain_data_feature", "publish_update_receipt")
# One cycle advances one network chunk of listings: its preflight, capacity walk, cancel check
# and engine checkpoint are paid per chunk, whose listings commit in one or two batches. A
# provider that fetches locally advances its whole set in one cycle, which its runner applies
# as one transaction where the memory meter admits it, else one chunk (universe_maintenance).
_MAINTENANCE_CYCLE_LISTINGS = CurrentUniverseMaintenance.chunk_size
_KEPT_INPUTS: BoundedMemo[tuple[object, ...], InputStatus] = BoundedMemo(
    capacity=4, owner_lifetime=True
)
"""The input status this process last read whole for a workspace under a binding, rechecked by its
revisions at each later read (`read_input_status`); an evicted one is only read whole again."""
_MEMBERSHIP_REVIEW = "workspace_data_update.membership_changed_review_required"
"""A plan without a declared change met a changed membership; a new plan, not a retry."""
_RECOVERABLE_BLOCKS = {
    "data.truth_review_required",
    "workspace_maintenance.derived_manifest_evidence_incomplete",
    "workspace_maintenance.snapshot_publication_failed",
    "workspace_maintenance.feature_source_reconciliation_failed",
    "data.full_history_audit_approval_required",
    # Its way on is the plan run again once a person opens the network: the rerun resumes the
    # stopped Task, refused while it stays closed.
    "workspace_data_update.source_access_not_admitted",
    # Its way on is the backup's cause resolved and the plan run again: the stopped Task resumes,
    # its first stage retaking the backup.
    "workspace_data_update.archive_failed",
    # A strategy file's day was not answered: this computer had no room for its process, could not
    # hold it, or it ended twice, or the judged bytes were gone. The rerun asks for it once that is
    # put right.
    "task_control.strategy_no_room",
    "task_control.strategy_memory_unheld",
    "task_control.strategy_ended",
    "strategy_file.not_checked",
    # A table a strategy file reads could not be made for its day, or was made with another past.
    # That strategy waits; its day is asked once the table is right.
    "strategy.table_not_built",
    "strategy.table_not_of_the_day",
    "strategy.table_changed_its_past",
    "strategy.table_has_no_recipe",
    "strategy.table_let_go",
    "strategy.table_rows_twice",
    "strategy.table_column_unknown",
}
"""The stops a rerun of the same plan resumes, once a person has cleared their cause."""


def installed_data_update_binding(
    workspace: Path | None = None, *, of: Market | None = None
) -> WorkspaceDataUpdateBinding:
    """Bind the profile, data policy and workspace's catalog, or the shipped catalog (EX)."""
    from ..research_authoring.feature_activations import (  # lazy: not at start
        workspace_feature_catalog,
    )

    catalog = workspace_feature_catalog(workspace, of=of)
    if of is None:
        return _data_update_binding(catalog.binding.catalog_hash)
    return WorkspaceDataUpdateBinding.seal(
        market_profile_id=of.id,
        profile_file_hash=verified_file_digest(market_file(of)),
        data_policy_hash=workspace_maintenance_data_policy_hash(),
        feature_catalog_hash=catalog.binding.catalog_hash,
    )


def _data_update_binding(catalog_hash: str) -> WorkspaceDataUpdateBinding:
    return WorkspaceDataUpdateBinding.seal(
        profile_file_hash=verified_file_digest(PROFILE),
        data_policy_hash=workspace_maintenance_data_policy_hash(),
        feature_catalog_hash=catalog_hash,
    )


def _confined_workspace(root: Path) -> Path:
    root = root.resolve()
    for name in (
        "market-data.duckdb",
        "artifacts",
        "artifacts/feature-panel/manifests",
        "artifacts/factor-research",
        "yfinance-cache",
        "runtime",
    ):
        try:
            resolved_path(root / name).relative_to(path_spelling(root))
        except ValueError as error:
            raise ValueError("workspace_data_update.path_escapes_workspace") from error
    if not (root / "market-data.duckdb").is_file():
        raise ValueError("workspace_data_update.existing_data_required")
    return root


class PreparationInputAfterDate(ValueError):
    """Keep the proved source date beside its request's refusal."""

    failure_code: ClassVar[str] = "workspace_preparation.local_inputs_after_requested_date"

    def __init__(self, through: date, state: WorkspaceInputStatus):
        """Bind the proved source date and input state to the stable refusal code."""
        self.through, self.state = through, state
        super().__init__(self.failure_code)


def owner_answer(owner: TaskRecord) -> dict[str, object]:
    """The named-owner answer for the Task a refusal waits on: its id, its read, and a wait, or for
    a stopped one, which no wait ends, its cancel."""
    task = str(owner.task_id)
    after = (
        {
            "cancel": {
                "operation": "CANCEL",
                "task_id": task,
                "expected_task_hash": owner.record_hash,
            }
        }
        if owner.lifecycle is TaskLifecycle.BLOCKED
        else {"wait": {"operation": "STATUS", "task_id": task, "wait_seconds": 20}}
    )
    return {
        "blocking_task_id": task,
        "next_requests": {"read": {"operation": "STATUS", "task_id": task}, **after},
    }


def score_source_identity(status: WorkspaceInputStatus) -> str:
    """Identity of a verified input-status value, including captured Task readback."""
    if status.readiness_status != "RESEARCH_READY":
        raise ValueError("strategy_score.workspace_inputs_not_ready")
    return str(
        canonical_hash(
            {"manifest": status.manifest_revision, "data": status.data_revision_hash}
            | (
                {"panel": status.panel_hash}
                if status.strategy_feature_hash is None
                else {"strategy_features": status.strategy_feature_hash}
            )
        )
    )


@dataclass(frozen=True)
class InputStatus:
    """A verified input status that a stage or request carries: read whole and hashed once
    (`read_input_status`), then rechecked by its recorded revisions (`recheck`), never read whole
    again while they hold. Every writer that can change what the status says moves one of them:
    the readiness record (status, active manifest, source checks), the data revision over the
    manifest's listings, the active Panel, what the readiness status reads beside them
    (`_readiness_inputs`: the SPY reference, the Feature input gateway and its incidents), or the
    research foundation it names (`_research_foundation`)."""

    root: Path
    binding: WorkspaceDataUpdateBinding
    status: WorkspaceInputStatus
    allow_transition: bool
    readiness: WorkspaceReadinessRecord
    manifest: UniverseManifest
    listing_ids: tuple[str, ...]
    readiness_inputs: tuple[object, ...]
    foundation: tuple[str | None, str | None, bool]
    panel_files: PanelFileSizes
    """The files the active Panel lies in: one that left the disk moves no revision."""
    source_hash: str | None
    """The status's score source identity, hashed once as it was read; None where the source
    owner refuses one (inputs not ready)."""
    writer_revision: tuple[str, ...] | None = None

    @property
    def source_identity(self) -> str:
        """The status's score source identity as it was hashed at the read, or the source
        owner's refusal for a status it gives none."""
        if self.source_hash is not None:
            return self.source_hash
        return score_source_identity(self.status)

    def recheck(self) -> InputStatus:
        """This status while the readiness record, the data revision, the active Panel, what the
        readiness status reads beside them and the research foundation read as recorded, and the
        Panel's files stand; otherwise the status read whole, which answers and refuses as any
        whole read. A research input's sealed copy never moves, so outside a full proof its
        status answers as it was read."""
        market = MarketDataRepository(self.root)
        if FULL_PROOF.get() is None and world_reads.binding(market.path) is not None:
            return self
        profile = self.binding.market_profile_id
        if profile in MARKETS:
            return _read_input_status_whole(self.root, self.binding, allow_transition=False)
        with market.database.retain(read_only=True, proves_bytes=False):
            panels = PanelStateRepository(market.database, market_data=market)
            panel = panels.feature_panel_snapshot_for_active(profile)
            readiness = market.readiness.load(profile)
            if (
                readiness is not None
                and readiness == self.readiness
                and panel is not None
                and panel["snapshot_hash"] == self.status.panel_hash
                and _readiness_inputs(market, panels, readiness, self.status.manifest_revision)
                == self.readiness_inputs
                and _research_foundation(self.root) == self.foundation
                and panel_files_stand(self.panel_files)
            ):
                revision = market_snapshots.writer_revision(market.database, profile)
                if revision is not None and revision == self.writer_revision:
                    return self
                if (
                    revision is None or self.writer_revision is None
                ) and market.maintenance_revision_fingerprint(
                    self.manifest, listing_ids=self.listing_ids
                ) == self.status.data_revision_hash:
                    return self
        return _read_input_status_whole(
            self.root, self.binding, allow_transition=self.allow_transition
        )


def _readiness_inputs(
    market: MarketDataRepository,
    panels: PanelStateRepository,
    readiness: WorkspaceReadinessRecord,
    revision: str,
) -> tuple[object, ...]:
    """What the readiness status reads beside the readiness record and the active Panel: the SPY
    reference's revision and covered range (the readiness gate's check), and, as the status reads
    them, the Feature input gateway and its unresolved incidents. A SPY refresh writes the
    reference before the Panel is rebuilt, and an incident moves no other revision."""
    reference = FeatureStateRepository(market.database, market_data=market).market_reference()
    return (
        None if reference is None else str(reference["revision_hash"]),
        market.market_reference_raw_range(SPY_REFERENCE_ID),
        panels.feature_input_quality_disclosure(result_manifest_revision=revision).get(
            "gateway_qualified"
        )
        if readiness.status == "RESEARCH_READY"
        else None,
        panels.has_unresolved_feature_input(revision),
    )


def read_workspace_inputs(
    root: Path,
    binding: WorkspaceDataUpdateBinding,
    *,
    allow_transition: bool = False,
    through: date | None = None,
) -> WorkspaceInputStatus:
    """Local metadata/immutable-manifest read; never instantiate maintenance. One this process
    read before is rechecked by its revisions (`read_input_status`)."""
    return read_input_status(
        root, binding, allow_transition=allow_transition, through=through
    ).status


def read_input_status(
    root: Path,
    binding: WorkspaceDataUpdateBinding,
    *,
    allow_transition: bool = False,
    through: date | None = None,
) -> InputStatus:
    """The input status, as the handle a stage or request carries: one this process read before
    is rechecked by its revisions (`InputStatus.recheck`), whichever Task, request or thread read
    it; otherwise it is read whole. A full proof rechecks only what it read itself, and a read
    bounded `through` a date is whole."""
    root = _confined_workspace(root)
    if binding != installed_data_update_binding(root, of=MARKETS.get(binding.market_profile_id)):
        raise ValueError("workspace_data_update.installed_binding_mismatch")
    held: InputStatus | None = (
        _kept_inputs().get(_inputs_key(root, binding)) if through is None else None
    )
    if held is not None:
        # Only a Panel of another manifest needs the transition allowed (`_read_workspace_inputs`).
        if held.allow_transition != allow_transition and (
            allow_transition or held.status.panel_manifest_revision is None
        ):
            held = replace(held, allow_transition=allow_transition)
        if held.allow_transition == allow_transition:
            return held.recheck()
    return _read_input_status_whole(
        root, binding, allow_transition=allow_transition, through=through
    )


def _inputs_key(root: Path, binding: WorkspaceDataUpdateBinding) -> tuple[object, ...]:
    return ("workspace-input-status", root, binding)


def _kept_inputs() -> MutableMapping[tuple[object, ...], Any]:
    """Where this read's statuses are kept: the open full proof's own values, else the process's."""
    proof = FULL_PROOF.get()
    return _KEPT_INPUTS if proof is None else proof


def _read_input_status_whole(
    root: Path,
    binding: WorkspaceDataUpdateBinding,
    *,
    allow_transition: bool,
    through: date | None = None,
) -> InputStatus:
    market = MarketDataRepository(root)
    # Dozens of small reads over one database: one retained read-only instance serves them all;
    # a write inside is refused, not upgraded. Its byte proofs read the Panel's chunk files, never
    # the store's, so it attaches to a kept writable instance and the update's writer reuses it.
    with market.database.retain(read_only=True, proves_bytes=False):
        profile = binding.market_profile_id
        revision = market_snapshots.writer_revision(market.database, profile)
        venue = MARKETS.get(profile)
        state = (
            _read_workspace_inputs(root, binding, market, allow_transition=allow_transition)
            if venue is None
            else _read_strategy_market_inputs(root, binding, market, venue)
        )
        if revision is not None and revision == market_snapshots.writer_revision(
            market.database, profile
        ):
            state = replace(state, writer_revision=revision)
        if through is not None:
            # The list's own names and its market reference: another company's day is not theirs.
            reference = MarketReference.of(state.manifest).listing_id
            names = tuple(dict.fromkeys((*state.listing_ids, reference)))
            with market.market_reads(listings=names) as (connection, tables):
                physical = storage.first(
                    connection.execute(
                        f"SELECT max(d) FROM (SELECT session_date d FROM {tables['bars']} "
                        f"UNION ALL SELECT session_date FROM {tables['adjusted']})"
                    )
                )
            if not physical or physical[0] is None:
                raise ValueError("workspace_preparation.qualified_local_inputs_required")
            latest = max(physical[0], state.status.feature_through or physical[0])
            if latest > through:
                raise PreparationInputAfterDate(latest, state.status)
        if through is None:
            _kept_inputs()[_inputs_key(root, binding)] = state
        return state


def _read_strategy_market_inputs(
    root: Path, binding: WorkspaceDataUpdateBinding, market: MarketDataRepository, venue: Market
) -> InputStatus:
    """Read the prepared prices, lot terms and verified base rows of one held market."""
    from ..research_authoring.feature_activations import (  # lazy: not at start
        workspace_feature_catalog,
    )

    readiness = market.readiness.load(venue.id)
    manifest = market.current_quality_filtered_research_manifest(market_profile_id=venue.id)
    workspace = world_reads.workspace(market.database.path)
    if readiness is None or manifest is None or workspace is None:
        raise ValueError("workspace_data_update.existing_data_required")
    scope = tuple(item.listing_id for item in manifest.listings)
    cycle = DuckDbWorkspaceMaintenanceRegistry(workspace).latest_cycle(venue.id, completed=True)
    feature_hash = feature_through = None
    if cycle is not None and cycle.request.membership_revision == manifest.revision_sha256:
        feature = FeatureStateRepository(
            market.database,
            market_data=market,
            installed_catalog=workspace_feature_catalog(root, of=venue),
        )
        try:
            value = feature.panel_source_state_hash(
                listing_ids=scope,
                catalog_hash=binding.feature_catalog_hash,
                as_of_session=cycle.request.target_market_session,
                allow_missing_market_observations=True,
            )
        except ValueError:
            value = None
        if value is not None and value in cycle.effect_receipts:
            feature_hash, feature_through = value, cycle.request.target_market_session
    terms = listing_terms_history(
        {item.provider_symbol: item.listing_id for item in manifest.listings},
        world_reads.LATEST,
        workspace=workspace,
    )
    data_through = market.manifest_raw_through(manifest)
    last_workbook = min((rows[-1].refreshed_session for rows in terms.values()), default=None)
    workbook_reused_on = (
        min(rows[-1].read_on for rows in terms.values())
        if last_workbook is not None and data_through is not None and last_workbook < data_through
        else None
    )
    status = WorkspaceInputStatus.seal(
        manifest_revision=manifest.revision_sha256,
        data_revision_hash=integrity_blake3_canonical(
            {
                "market_data": market.maintenance_revision_fingerprint(manifest, listing_ids=scope),
                "listing_terms": {
                    name: [row._asdict() for row in rows] for name, rows in sorted(terms.items())
                },
            }
        ),
        data_through=data_through,
        adjusted_through=market.manifest_provider_adjusted_through(manifest),
        listing_workbook_reused_on=workbook_reused_on,
        strategy_feature_hash=feature_hash,
        strategy_feature_through=feature_through,
        readiness_status=(
            ("RESEARCH_READY" if feature_hash is not None else "FEATURE_BUILDING")
            if readiness.status in {"FEATURE_BUILDING", "RESEARCH_READY"}
            else readiness.status
        ),
        sources_checked_at=readiness.last_checked_at,
        foundation_hash=None,
        foundation_panel_hash=None,
        foundation_disposition="MISSING",
    )
    return InputStatus(
        root,
        binding,
        status,
        False,
        readiness,
        manifest,
        scope,
        (),
        (None, None, True),
        (),
        _score_source(status),
    )


def _research_foundation(root: Path) -> tuple[str | None, str | None, bool]:
    """The research foundation the workspace's desk names, its Panel, and whether it reads; none
    is a foundation not yet published."""
    store = FactorResearchArtifactStore(root / "artifacts")
    try:
        projection = PreResearchDeskSafeProjection.model_validate(
            store.pre_research_desk_projection()
        )
        foundation = ResearchFoundationBinding.model_validate(
            store.load_research_foundation(
                store.uri("research-desk/foundations", projection.foundation_hash)
            )
        )
    except FileNotFoundError:
        return None, None, True
    except ValueError:
        return None, None, False
    if foundation.foundation_hash != projection.foundation_hash:
        return None, None, False
    return foundation.foundation_hash, foundation.feature_panel_snapshot_hash, True


def read_archived_workspace_inputs(
    root: Path, *, workspace: Path, panel_hash: str
) -> tuple[WorkspaceDataUpdateBinding, WorkspaceInputStatus]:
    """Read the exact Panel in a verified archive using its owner's kept Feature catalog."""
    from ..research_authoring.feature_activations import feature_catalog_for  # lazy: on read

    root = _confined_workspace(root)
    resolver = ArtifactResolver(root / "artifacts")
    panel = resolver.load_feature_panel_manifest(resolver.feature_panel_manifest_uri(panel_hash))
    recorded = str(panel.get("safe_summary", {}).get("lineage", {}).get("catalog_hash", ""))
    catalog = feature_catalog_for(workspace, recorded)
    if catalog is None:
        raise ValueError("workspace_data_update.panel_binding_mismatch")
    binding = _data_update_binding(catalog.binding.catalog_hash)
    market = MarketDataRepository(root)
    with market.database.retain(read_only=True, proves_bytes=False):
        state = _read_workspace_inputs(
            root, binding, market, allow_transition=False, archived_panel_hash=panel_hash
        )
    return binding, state.status


def read_data_head(
    root: Path, binding: WorkspaceDataUpdateBinding, *, published: WorkspaceInputStatus | None
) -> tuple[UniverseManifest, dict[str, object]]:
    """The admitted data's manifest, and its last session and Panel with their revision where
    `published` may hold it.

    The manifest, the Panel and its parts are admitted as the whole status admits them. The
    revision says whether the data still is what an update published, so it is read only while
    that publication's last session and Panel are the current ones.
    """
    root = _confined_workspace(root)
    market = MarketDataRepository(root)
    with market.database.retain(read_only=True, proves_bytes=False):
        admitted = _admitted_inputs(root, binding, market, allow_transition=True)
        manifest = admitted.manifest
        through = market.manifest_raw_through(manifest)
        if through is None:
            raise ValueError("workspace_preparation.qualified_local_inputs_required")
        revision = (
            market.maintenance_revision_fingerprint(
                manifest, listing_ids=tuple(market.research_listing_sources(manifest))
            )
            if published is not None
            and published.data_through == through
            and published.panel_hash == admitted.snapshot["snapshot_hash"]
            else None
        )
    return manifest, {
        "manifest_revision": manifest.revision_sha256,
        "data_through": through.isoformat(),
        "panel_hash": admitted.snapshot["snapshot_hash"],
        "data_revision_hash": revision,
    }


@dataclass(frozen=True)
class _AdmittedInputs:
    """The active manifest and the verified Panel a workspace's input status starts from."""

    readiness: WorkspaceReadinessRecord
    manifest: UniverseManifest
    panels: PanelStateRepository
    snapshot: dict[str, Any]
    panel: dict[str, Any]
    panel_files: PanelFileSizes


def _admitted_inputs(
    root: Path,
    binding: WorkspaceDataUpdateBinding,
    market: MarketDataRepository,
    *,
    allow_transition: bool,
    archived_panel_hash: str | None = None,
) -> _AdmittedInputs:
    """Admit the active manifest and its Panel, every part against its seal, or refuse by name."""
    from ..research_authoring.feature_activations import feature_catalog_for  # lazy: not at start

    readiness = market.readiness.load(binding.market_profile_id)
    if readiness is None or readiness.active_manifest_id is None:
        raise ValueError("workspace_data_update.initialization_required")
    manifest = market.load_universe_manifest(readiness.active_manifest_id)
    revision = manifest.revision_sha256
    if (
        revision != readiness.active_manifest_revision
        or manifest.profile.market_profile_id != binding.market_profile_id
    ):
        raise ValueError("workspace_data_update.manifest_mismatch")
    profile = manifest.profile
    of = market_named(market_of(profile.calendar_id))
    source = of.sources.get(profile.provider)
    if (
        source is None
        or of.reach != "held"
        or (profile.market, profile.currency, profile.calendar_id, profile.daily_price_basis)
        != ("US", of.currency, "_".join(of.mics), source.prices)
    ):
        raise ValueError("workspace_data_update.profile_not_admitted")
    panels = PanelStateRepository(market.database, market_data=market)
    snapshot = panels.feature_panel_snapshot_for_active(binding.market_profile_id)
    if snapshot is None:
        raise ValueError("workspace_data_update.active_panel_required")
    if archived_panel_hash is not None and (
        snapshot["snapshot_hash"] != archived_panel_hash
        or snapshot["catalog_hash"] != binding.feature_catalog_hash
    ):
        raise ValueError("workspace_data_update.panel_binding_mismatch")
    resolver = ArtifactResolver(root / "artifacts")
    panel = resolver.load_feature_panel_manifest(str(snapshot["manifest_uri"]))
    try:
        files = verify_panel_manifest_files(
            resolver, str(snapshot["snapshot_hash"]), panel.get("chunks", [])
        )
    except PanelPathEscape as error:
        raise ValueError("workspace_data_update.path_escapes_workspace") from error
    if (
        panel["snapshot_hash"] != snapshot["snapshot_hash"]
        # A Panel under another catalog this workspace made (an activation since) is rebuilt
        # by the update under the binding's; a catalog it cannot resolve is refused.
        or (
            snapshot["catalog_hash"] != binding.feature_catalog_hash
            and feature_catalog_for(root, str(snapshot["catalog_hash"])) is None
        )
        or (
            snapshot["manifest_revision"] != revision
            and not (allow_transition and readiness.status == "FEATURE_BUILDING")
        )
    ):
        raise ValueError("workspace_data_update.panel_binding_mismatch")
    return _AdmittedInputs(readiness, manifest, panels, snapshot, panel, files)


def _read_workspace_inputs(
    root: Path,
    binding: WorkspaceDataUpdateBinding,
    market: MarketDataRepository,
    *,
    allow_transition: bool,
    archived_panel_hash: str | None = None,
) -> InputStatus:
    admitted = _admitted_inputs(
        root,
        binding,
        market,
        allow_transition=allow_transition,
        archived_panel_hash=archived_panel_hash,
    )
    readiness, manifest, panels = admitted.readiness, admitted.manifest, admitted.panels
    snapshot, panel, revision = admitted.snapshot, admitted.panel, manifest.revision_sha256
    gate = build_workspace_readiness(market, profile_path=PROFILE)
    local = gate._ready_or_blocked(readiness) if readiness.status == "RESEARCH_READY" else None
    input_status = local.status.value if local else readiness.status
    readiness_inputs = _readiness_inputs(market, panels, readiness, revision)
    _, _, gateway_qualified, has_incident = readiness_inputs
    if input_status == "RESEARCH_READY" and gateway_qualified is not True:
        input_status = "FEATURE_BUILDING"
    if has_incident:
        input_status = "DATA_REVIEW_PENDING"
    foundation = foundation_hash, foundation_panel, reads = _research_foundation(root)
    disposition = (
        "UNREADABLE"
        if not reads
        else "MISSING"
        if foundation_hash is None
        else "MATCHING_PANEL"
        if foundation_panel == snapshot["snapshot_hash"]
        else "PRIOR_INPUTS"
    )
    source_failed = source_verification_failed(
        readiness.last_checked_at, readiness.source_check_failed_at
    )
    listing_ids = tuple(market.research_listing_sources(manifest))
    status = WorkspaceInputStatus.seal(
        manifest_revision=revision,
        data_revision_hash=market.maintenance_revision_fingerprint(
            manifest, listing_ids=listing_ids
        ),
        data_through=market.manifest_raw_through(manifest),
        adjusted_through=market.manifest_provider_adjusted_through(manifest),
        panel_hash=snapshot["snapshot_hash"],
        panel_through=snapshot["as_of_session"],
        readiness_status=input_status,
        sources_checked_at=readiness.last_checked_at,
        source_check_failed_at=(readiness.source_check_failed_at if source_failed else None),
        source_disclosure=("LAST_KNOWN_MEMBERSHIP_AFTER_SOURCE_FAILURE" if source_failed else None),
        foundation_hash=foundation_hash,
        foundation_panel_hash=foundation_panel,
        foundation_disposition=disposition,
        panel_manifest_revision=str(snapshot["manifest_revision"])
        if snapshot["manifest_revision"] != revision
        else None,
        listing_set_hash=panel_as_of_listing_identity(panel)[0],
    )
    return InputStatus(
        root,
        binding,
        status,
        allow_transition,
        readiness,
        manifest,
        listing_ids,
        readiness_inputs,
        foundation,
        admitted.panel_files,
        _score_source(status),
    )


def _score_source(status: WorkspaceInputStatus) -> str | None:
    """The status's score source identity, or None where it refuses one."""
    try:
        return score_source_identity(status)
    except ValueError:
        return None


def inspect_existing_data_workspace(root: Path) -> dict[str, object]:
    """Read qualification without taking a writer lease or changing the source.

    This is input readback, not binding admission: the mutating command must still
    check outstanding Tasks and revalidate the source under its own lease.
    """
    try:
        state = read_workspace_inputs(root, installed_data_update_binding(root))
    except (ValueError, OSError, RuntimeError, duckdb.Error) as error:
        code = str(error)
        if not code.startswith("workspace_data_update."):
            code = "workspace_data_update.source_unreadable"
        action, detail = {
            "workspace_data_update.existing_data_required": (
                "SELECT_EXISTING_DATA_WORKSPACE",
                "No local market database exists here. "
                "Select a data workspace, not a virtual workspace.",
            ),
            "workspace_data_update.initialization_required": (
                "SELECT_QUALIFIED_SOURCE_OR_PREPARE_SEPARATE_WORKSPACE",
                "No qualified Universe/readiness is recorded. Use a qualified source "
                "or explicitly prepare a separate research workspace.",
            ),
            "workspace_data_update.active_panel_required": (
                "COMPLETE_SOURCE_FEATURE_PREPARATION",
                "The source has no admitted active Feature/Panel snapshot. "
                "Complete its governed preparation before binding.",
            ),
        }.get(
            code,
            (
                "INSPECT_SOURCE_BINDINGS",
                "Source qualification could not be verified; do not bind or overwrite it.",
            ),
        )
        return {
            "status": "NOT_QUALIFIED",
            "failure_code": code[:240],
            "message": detail,
            "next_action": action,
        }
    qualified = state.readiness_status == "RESEARCH_READY"
    return {
        "status": "QUALIFIED_LOCAL_INPUTS" if qualified else "NOT_QUALIFIED",
        "inputs": state.model_dump(mode="json"),
        **({} if qualified else {"next_action": "OPEN_SOURCE_READINESS"}),
        "claim": "INPUT_QUALIFICATION_ONLY_NOT_BINDING_OR_FORWARD_ADMISSION",
        "numerical_call_count": 0,
    }


def bind_existing_data_workspace(root: Path) -> ResearchWorkspaceManifest:
    """Local setup only. No market/Task database creation or source acquisition."""
    root = _confined_workspace(root)
    lease = WorkspaceWriterLease.acquire(root)
    try:
        manifest = (
            read_research_workspace_manifest(root)
            if (root / RESEARCH_WORKSPACE_MANIFEST_NAME).exists()
            else None
        )
        # The resolver refuses by name a store at the root that still holds Tasks.
        tasks = DuckDbTaskControlRegistry.read_existing_tasks(resolve_task_control_database(root))
        if any(
            task.lifecycle
            not in {TaskLifecycle.SUCCEEDED, TaskLifecycle.BLOCKED, TaskLifecycle.CANCELLED}
            for task in tasks
        ):
            raise ValueError("workspace_data_update.unsettled_tasks")
        binding = installed_data_update_binding(root)
        state = read_workspace_inputs(root, binding)
        if state.readiness_status != "RESEARCH_READY":
            raise ValueError("workspace_data_update.qualified_workspace_required")
        if manifest is None:
            # Explicit one-time binding, after qualified Data evidence was read.
            # Ordinary launcher startup still refuses unknown nonempty roots.
            return create_research_workspace_manifest(
                root,
                ResearchWorkspaceManifest.research_only(f"research-{uuid4()}").with_bindings(
                    data_update=binding
                ),
            )
        if manifest.data_update == binding:
            return manifest
        # The lease is held, so this process is the only writer; the one write all the same.
        _, updated = update_research_workspace_manifest(
            root,
            lambda current: current.with_bindings(data_update=binding),
            gate=WorkspaceMutationGate(),
        )
        return updated
    finally:
        lease.close()


def _partition_reuse(value: object) -> dict[str, int] | None:
    """The Panel's `partition_reuse` summary as two non-negative counts, or None when the
    Panel records none; any other shape is the Panel's own disclosure error."""
    if value is None:
        return None
    if not isinstance(value, dict):
        raise ValueError("workspace_data_update.partition_reuse_disclosure_invalid")
    counts = {}
    for key in ("reused_partition_count", "composed_partition_count"):
        count = value.get(key)
        if type(count) is not int or count < 0:
            raise ValueError("workspace_data_update.partition_reuse_disclosure_invalid")
        counts[key] = count
    return counts


def _restated_dates(item: ListingMarketDataChange) -> set[date]:
    """The distinct restated sessions of one listing's change: a raw bar corrected in place
    or an adjusted return that moved, on sessions the update did not add. One date named by
    both corrections is one session; a new session's own return is new work."""
    return (set(item.raw_correction_sessions) | set(item.adjusted_return_change_sessions)) - set(
        item.new_sessions
    )


def _moved(
    names: Mapping[str, str], joined: Iterable[str], left: Iterable[str], read_on: Iterable[date]
) -> dict[str, object]:
    """Who joined and who left an index, by name, and the trading days that read it so."""
    return {
        "joined": {one: names.get(one, "") for one in joined},
        "left": {one: names.get(one, "") for one in left},
        "read_on": [day.isoformat() for day in read_on],
    }


def list_question(change: Mapping[str, Any], *, later: bool) -> str:
    """What a changed stock list asks of the person: who left it, who joined it, what waits and the
    question to put to them, with the yes to the index's later changes too where it is offered."""
    asked = "workspace_data_update.list_change_asked" + ("_with_later" if later else "")
    moved = {"left": change["removals"], "joined": change["additions"]}
    named = {side: ", ".join(tickers) or "none" for side, tickers in moved.items()}
    return filled(asked, named, locale="en")


def _task_contract(plan: WorkspaceDataUpdatePlan):  # type: ignore[no-untyped-def]
    envelope = TaskInputEnvelope.create(
        task_kind=DATA_UPDATE_TASK_KIND,
        input_schema_id="workspace-data-update"
        if plan.change is None
        else "workspace-data-update-human-confirmed",
        payload={"plan": plan.model_dump(mode="json")},
    )
    goal = ResearchGoal.create(
        goal_kind="UPDATE_WORKSPACE_INPUTS",
        input_hash=envelope.input_hash,
        deliverable_kind="WorkspaceDataUpdateReceipt",
        summary="Update admitted inputs; retain Foundation research.",
    )
    items = tuple(
        WorkItemDefinition.create(
            stage_id=stage,
            dependency_ids=_STAGES[:index],
            verifier_id=f"workspace_data_update.{stage}",
        )
        for index, stage in enumerate(_STAGES)
    )
    workflow = ResearchPlan.create(
        goal_hash=goal.goal_hash,
        workflow_definition_hash=canonical_hash(_STAGES),
        verifier_catalog_hash=canonical_hash(tuple(item.verifier_id for item in items)),
        work_items=items,
    )
    return envelope, goal, workflow


NETWORK_WORK_WORDS = {
    "DATA": "missing market data through session {session}",
    "MEMBERSHIP": "the membership source check for session {session}",
    "CANDIDATES": "the failed-candidate data retry through session {session}",
    "HISTORY": "the admitted full-history acquisition",
    "REFERENCE": "the SPY market reference through session {session}",
    "SECTOR": "the candidate Sector source check for session {session}",
}
"""Named provider work: the same needs in the plan and a compact Task refusal."""


def one_update(
    its: WorkspaceDataUpdatePlan, asked: WorkspaceDataUpdatePlan, *, begun: bool
) -> bool:
    """Whether an update that has not ended is the one asked for: a list has one at a time,
    whatever moment each request was made at. One that still waits on data that moved since is no
    such: it ends by name at its start.

    Args:
        its: The plan of the update that has not ended.
        asked: The plan of the request.
        begun: Whether that update is past the check of its data.
    """
    return (
        asked.change is None
        and its.request.market_profile_id == asked.request.market_profile_id
        and (begun or its.before == asked.before)
    )


class WorkspaceDataUpdateApplication:
    """Own admitted Data/Feature maintenance, exact change consent and task-bound receipts."""

    task_kind = DATA_UPDATE_TASK_KIND
    replans = (
        TaskReplan(
            task_kind=DATA_UPDATE_TASK_KIND, preview="DATA_UPDATE_PLAN", admitting="DATA_UPDATE_RUN"
        ),
    )
    """The re-plan of the Task kind this owner admits, which the recovery view offers."""
    portfolio_obligations: Callable[[], BookObligations] | None = None
    names_apart: Callable[[], Sequence[str]] | None = None
    """The names on no list here that files at work wrote by hand."""
    recorded_data_confirmation: Callable[[DataRemediationExecutionReceipt], bool] | None = None
    data_rule: Callable[[UUID], Any] | None = None
    cycle_owner: Callable[[str], str | None] | None = None
    index_rule: IndexRule | None = None

    @property
    def manifest(self) -> ResearchWorkspaceManifest:
        """The workspace manifest, read from the one holder the Host refreshes."""
        return self._manifests.current

    @staticmethod
    def _bound_covers(day: date | None, target: date) -> bool:
        """A published through bound includes its stated session."""
        return day is not None and day >= target

    @classmethod
    def _held_lanes(cls, plan: WorkspaceDataUpdatePlan) -> tuple[bool, ...]:
        """Each through bound includes the stated session's data."""
        bounds = (
            plan.before.data_through,
            plan.before.adjusted_through,
            plan.before.feature_through,
        )
        return tuple(cls._bound_covers(day, plan.request.target_market_session) for day in bounds)

    def members(self, plan: WorkspaceDataUpdatePlan) -> frozenset[str]:
        """The listings of the membership this plan was made on."""
        market = MarketDataRepository(self.session.workspace)
        manifest = market.load_universe_manifest_revision(plan.before.manifest_revision)
        return frozenset(item.listing_id for item in manifest.listings)

    def _candidate_source_covers(self, plan: WorkspaceDataUpdatePlan) -> bool:
        """A Feature retry's captured parent can need data beyond the held child."""
        scope = plan.request.candidate_recheck
        if scope is None:
            return True
        market = MarketDataRepository(self.session.workspace)
        parent = market.load_universe_manifest_revision(scope.parent_manifest_revision)
        return all(
            self._bound_covers(bound, plan.request.target_market_session)
            for bound in (
                market.manifest_raw_through(parent),
                market.manifest_provider_adjusted_through(parent),
            )
        )

    def _reference_covers(self, plan: WorkspaceDataUpdatePlan) -> bool:
        """Read the Feature owner's verified market-reference coverage."""

        market = MarketDataRepository(self.session.workspace)
        manifest = market.current_quality_filtered_research_manifest(
            market_profile_id=plan.binding.market_profile_id
        )
        if manifest is None:
            return False
        reference = MarketReference.of(manifest)
        return (
            FeatureStateRepository(market.database, market_data=market).verified_market_reference(
                reference.manifest,
                reference_id=reference.reference_id,
                requested_as_of=plan.request.target_market_session,
            )
            is not None
        )

    def _candidate_sector_needs_provider(self, plan: WorkspaceDataUpdatePlan) -> bool:
        """A captured Feature retry needs the provider for unanswered parent listings."""
        scope = plan.request.candidate_recheck
        if scope is None:
            return False
        market = MarketDataRepository(self.session.workspace)
        parent = market.load_universe_manifest_revision(scope.parent_manifest_revision)
        recorded = FeatureStateRepository(
            market.database, market_data=market
        ).reusable_current_sector_observations(parent, observed_at=plan.request.request_clock)
        return len(recorded) < len(parent.listings)

    def network_work(self, plan: WorkspaceDataUpdatePlan) -> dict[str, str]:
        """Name the planned provider work, apart from local Feature/Panel completion."""

        target = plan.request.target_market_session
        data, adjusted, features = self._held_lanes(plan)
        venue = MARKETS.get(plan.binding.market_profile_id)
        work = {}
        if not (data and adjusted):
            work["DATA"] = NETWORK_WORK_WORDS["DATA"].format(session=target.isoformat())
        elif not features and not self._reference_covers(plan):
            work["REFERENCE"] = (
                NETWORK_WORK_WORDS["REFERENCE"].format(session=target.isoformat())
                if venue is None
                else f"the {venue.reference} market reference through session {target}"
            )
        if venue is not None:
            return work
        if source_check_due(
            plan.before.sources_checked_at,
            plan.request.request_clock,
            reference_session=target,
            failed_at=plan.before.source_check_failed_at,
            operation_started_at=plan.request.request_clock,
        ):
            work["MEMBERSHIP"] = NETWORK_WORK_WORDS["MEMBERSHIP"].format(session=target.isoformat())
        if plan.request.candidate_data_recheck is not None or not self._candidate_source_covers(
            plan
        ):
            work["CANDIDATES"] = NETWORK_WORK_WORDS["CANDIDATES"].format(session=target.isoformat())
        if self._candidate_sector_needs_provider(plan):
            work["SECTOR"] = NETWORK_WORK_WORDS["SECTOR"].format(session=target.isoformat())
        if plan.request.full_history_listing_ids or (
            plan.change is not None and plan.change.additions
        ):
            work["HISTORY"] = NETWORK_WORK_WORDS["HISTORY"]
        return work

    def historical_inputs_cover(self, plan: WorkspaceDataUpdatePlan) -> bool:
        """Use an inclusive ready snapshot only when no planned upkeep remains."""
        return (
            plan.before.readiness_status == "RESEARCH_READY"
            and all(self._held_lanes(plan))
            and not self.network_work(plan)
            and plan.request.candidate_recheck is None
            and plan.change is None
        )

    def workbook_pending(self, plan: WorkspaceDataUpdatePlan) -> bool:
        """Whether reusing held inputs would skip the workspace's supplied workbook."""
        venue = MARKETS.get(plan.binding.market_profile_id)
        if venue is None or venue.listing_terms is None:
            return False
        manifest = MarketDataRepository(self.session.workspace).load_universe_manifest_revision(
            plan.before.manifest_revision
        )
        try:
            pending: bool = workspace_hkex_terms_pending(
                self.session.workspace,
                self.manifest.workspace_id,
                {one.provider_symbol: one.listing_id for one in manifest.listings},
                observed_at=self.clock(),
            )
        except WorkbookRefused:
            # The data stage reports the file's refusal through its blocked result.
            return True
        return pending

    @property
    def _provider_requires_network(self) -> bool:
        """A source that does not say it fetches locally needs the default one's permission."""
        return not fetches_locally(self.provider)

    def source_access(self, plan: WorkspaceDataUpdatePlan) -> str:
        """The plan label and admission share the provider's access boundary."""
        if not self.network_work(plan):
            return "LOCAL_ADMITTED_INPUTS"
        if not self._provider_requires_network:
            return "HOST_SUPPLIED_PROVIDER"
        return (
            "WORKSPACE_NETWORK_ADMITTED"
            if self._source_access_admitted()
            else "EXPLICIT_NETWORK_REQUIRED"
        )

    def __init__(
        self,
        *,
        session: WorkspaceApplicationSession,
        manifest: ResearchWorkspaceManifest | ResearchWorkspaceManifestHolder,
        clock: Callable[[], datetime],
        provider: MarketDataProvider | None = None,
        source_loader: SourceLoader | None = None,
    ) -> None:
        """Wire held workspace declarations, explicit source owners and maintenance telemetry.

        Args:
            session: Retained workspace writer/task session.
            manifest: Held workspace declaration.
            clock: Explicit observed-time source.
            provider: Optional admitted market data provider.
            source_loader: Optional admitted source capture loader.
        """

        self.session, self.clock = session, clock
        self._manifests = held(manifest)
        source = read_market_profile(PROFILE).provider if provider is None else ""
        capture = session.workspace / "market-bars"
        if provider is None and lexists(capture):
            folder = resolve_confined(session.workspace, capture.name)
            provider = LocalFileMarketDataProvider(folder, name=source)
        self.provider = market_provider(session.workspace, source, provider)
        self.source_loader = source_loader
        self.last_plan: WorkspaceDataUpdatePlan | None = None
        self.changes = WorkspaceDataChanges(session.workspace, session.mutation_gate)
        self._previews: PreviewRegistry[WorkspaceDataUpdatePlan] = PreviewRegistry(
            model=WorkspaceDataUpdatePlan,
            clock=clock,
            root=session.workspace / "runtime" / PLAN_PREVIEWS_DIRECTORY / "data-update",
            hash_field="content_hash",
        )
        # The Task-bound work progress of the maintenance stage, kept beside the Task
        # (shared with first-use preparation): telemetry, never authority.
        self.telemetry = TaskTelemetry(
            session.workspace, root="runtime/data-update", stages=_STAGES, clock=clock
        )

    def _bring_names_apart(self, through: date, provider: MarketDataProvider) -> None:
        """Bring the prices of `names_apart` up to the update's session. One its source has no
        price of since is left to its file's own day, which says what its list lacks.

        Raises:
            ValueError: `workspace_data_update.held_valuation_unavailable`, where the source was
                busy or has no company's own history.
        """
        if not (names := () if self.names_apart is None else self.names_apart()):
            return
        unavailable = ValueError("workspace_data_update.held_valuation_unavailable")
        if not isinstance(provider, HistoricalHydrationProvider):
            raise unavailable
        asked = AskedNames(self.session.workspace, PROFILE)
        brought = asked.fetch(names, provider, through=through, observed_at=self.clock())
        if any(one.again for one in brought.values()):
            raise unavailable

    def _obligations(self) -> BookObligations:
        return {} if self.portfolio_obligations is None else self.portfolio_obligations()

    def _readiness(
        self, market: MarketDataRepository, *, of: Market | None = None
    ) -> WorkspaceReadinessGate:

        return build_workspace_readiness(
            market,
            profile_path=PROFILE,
            provider=self.provider,
            source_loader=self.source_loader,
            index_rule=self.index_rule,
            of=of,
        )

    def _approved_plans(self) -> tuple[WorkspaceDataUpdatePlan, ...]:
        return tuple(
            self._plan_of(t, require_current=False)
            for t in self.session.task_control_registry.tasks()
            if t.task_kind == self.task_kind
            and t.input.input_schema_id == "workspace-data-update-human-confirmed"
            and t.lifecycle is not TaskLifecycle.CANCELLED
        )

    def index_notes(self, session: date, sold: Collection[str] = ()) -> list[dict[str, object]]:
        """The index's own changes that concern the day chosen on `session`, the earliest first.

        Args:
            session: The trading day the positions are chosen on.
            sold: What that day sells, by ticker.

        Returns:
            Each with its state, who joined, who left and the days that read it: APPLIED on the
            trading day after the one that took it, or on the later one that sells what left;
            TAKEN that evening, for the next trading day on; WAITS where that day read it and
            left it for the next. None for a change the person approved themself.
        """
        registry, notes, named = self._registry(), [], set[str]()
        of = own_market(OWN_LIST)
        for one in registry.index_taken(session, sold):
            # What is sold for leaving left in the newest change that names it.
            gone = [ticker for ticker in one.left if ticker in sold and ticker not in named]
            named.update(one.joined, one.left)
            under, own = one.under, one.session == session
            if under is None or under.yes_at is None:
                continue
            if own or gone or session_after(of, one.session) == session:
                notes.append(
                    {
                        "state": "TAKEN" if own else "APPLIED",
                        **_moved(one.names, one.joined, one.left, under.read_on),
                        "sold": gone,
                        "rule": under.rule,
                        "yes_at": under.yes_at.isoformat(),
                    }
                )
        read = registry.index_reading(session)
        if (
            read is not None
            and (read.joined or read.left)
            and all(note["state"] != "TAKEN" for note in notes)
        ):
            moved = _moved(read.names, read.joined, read.left, read.read_on)
            notes.insert(0, {"state": "WAITS", **moved, "sold": []})
        return notes[::-1]

    def _note_taken(self, plan: WorkspaceDataUpdatePlan, change: WorkspaceDataChange) -> None:
        """Record the list this update made active, for the reports of the days it concerns."""
        registry, under = self._registry(), change.taken_under
        read = None if under is None else registry.index_reading(under.read_on[-1])
        taken = IndexTaken(
            session=plan.request.target_market_session,
            transition_id=str(change.transition_id),
            joined=change.additions,
            left=change.removals,
            names={} if read is None else read.names,
            under=under,
        )
        registry.record_index_taken(self._cycle_id(plan), taken, observed_at=self.clock())

    def index_owes(self) -> IndexOwes:
        """What a data update now settles of the index's own change. A day whose reading it waits
        for is planned on the list that update leaves."""
        gate = self._readiness(MarketDataRepository(self.session.workspace))
        if (change := gate.index_change()) is None:
            return ""
        if change.settled:
            return "PUBLICATION" if change.yes is None else ""
        due = WorkspaceReadinessStatus.SOURCE_CHECK_REQUIRED
        return "READING" if gate.assess(observed_at=self.clock()).status is due else ""

    def _binding(self, *, of: Market | None = None) -> WorkspaceDataUpdateBinding:
        binding = (
            self.manifest.data_update
            if of is None
            else installed_data_update_binding(self.session.workspace, of=of)
        )
        if binding is None:
            raise ValueError("workspace_data_update.not_configured")
        if manifest_fields_hash(
            read_research_workspace_manifest(self.session.workspace), PLAN_FIELDS
        ) != manifest_fields_hash(self.manifest, PLAN_FIELDS):
            raise ValueError("workspace_data_update.workspace_manifest_changed")
        if of is None and binding != installed_data_update_binding(self.session.workspace):
            raise ValueError("workspace_data_update.installed_binding_mismatch")
        return binding

    def plan(
        self,
        *,
        fresh: bool = False,
        recovery_task_id: UUID | None = None,
        of: Market | None = None,
        through: date | None = None,
    ) -> dict[str, object]:
        """Preview exact maintenance, due candidate checks and any explicit membership change.

        Raw candidate retries and Feature/Sector rechecks are planned apart; planning runs no
        Factor research and grants no source access. A data update that has not ended answers
        its own plan: its run follows it, or resumes a deferred one once due; planned
        anew, the later update queued behind the deferral. First, a cancelled update's
        orphaned membership is restored (`restored_membership`), or an unproved one refused.

        Args:
            fresh: Plan anew even while a data update has not ended: a research update's own
                data stage, sealed into its own Task.
            recovery_task_id: The exact stopped Task whose offered continuation is being read.
            of: Market of a held named strategy list.
            through: Session of the held strategy's own update.

        Returns:
            Transition refusal, ordinary maintenance plan, human confirmation proposal with source
            access and valuation obligations, or the plan of the update that has not ended.
        """
        if of is None and self.manifest.data_update is None:
            raise ValueError("workspace_data_update.not_configured")
        restored = {} if fresh else self.restored(self.cycle_owner)
        return {**self._planned(fresh, recovery_task_id, of=of, through=through), **restored}

    def restored(self, derived: Callable[[str], str | None] | None = None) -> dict[str, object]:
        """A cancelled Task's orphaned membership, back to its Panel's own.

        A plan proves an unnamed bind's owner by `derived`; a cancel restores named ones only.
        One that is owed is written under the workspace's writer, read again there: two plans
        that find it owed return it once.
        """
        from ...data_platform.maintenance.orphaned_bind import (  # lazy: not at start
            restore_orphaned_membership,
            restore_owed,
        )

        tasks, registry = self.session.task_control_registry, self._registry()
        market = MarketDataRepository(self.session.workspace)
        if not restore_owed(registry, market, tasks, derived):
            return {}
        with self.session.mutation_gate.hold():
            return restore_orphaned_membership(registry, market, tasks, self.clock(), derived)

    def _planned(
        self, fresh: bool, recovery_task_id: UUID | None, *, of: Market | None, through: date | None
    ) -> dict[str, object]:
        waiting = None if fresh or recovery_task_id is not None else self._waiting()
        binding = self._binding(of=of)
        state = read_workspace_inputs(self.session.workspace, binding, allow_transition=True)
        if waiting is not None and not self._overtaken(waiting, state):
            planned = self._plan_of(waiting)
            self.last_plan = planned
            return self._plan_answer(planned, self.clock(), admitted=True)
        now = self.clock()
        stopped = (
            (self.session.task_control_registry.task(recovery_task_id),)
            if recovery_task_id is not None
            else ()
            if fresh
            else reversed(self.session.task_control_registry.tasks())
        )
        for _task, planned in self._stopped_changes(state, stopped):
            self._require_plan(planned)
            self.last_plan = planned
            return self._plan_answer(planned, now, admitted=True)
        if state.panel_manifest_revision is not None:
            from ...data_platform.maintenance.orphaned_bind import (  # lazy: not at start
                stopped_holder,
            )

            holder = stopped_holder(
                self._registry(),
                MarketDataRepository(self.session.workspace),
                self.session.task_control_registry,
            )
            if holder is None:
                raise ValueError("workspace_data_update.transition_not_verified")
            return self._owner_action(state, holder)
        target = through if through is not None else latest_settled_session(now, of=of)
        if state.readiness_status == "ONBOARDING_IN_PROGRESS":
            return self._owner_action(state, self.transition_owner())
        change = None
        grants: tuple[WorkspaceValuationGrant, ...] = ()
        readiness = self._readiness(MarketDataRepository(self.session.workspace), of=of)
        if of is None:
            obligations = self._obligations()
            grants = self.changes.active_grants(self._approved_plans(), obligations)
            change = self.changes.proposal(
                state=state, readiness=readiness, observed_at=now, obligations=obligations
            )
            if state.readiness_status == "MANIFEST_UPDATE_PENDING" and change is None:
                return self._owner_action(state, None)
        # Two kinds of due work, planned apart: the raw retry of failed candidates and the
        # Feature/Sector recheck of quarantined parent members. A day may carry both; a retry
        # admitting nothing settles neither; Feature scope resolves on the parent after it.
        raw_recheck = (
            readiness.candidate_data.plan(observed_at=now, target_session=target)
            if change is None and of is None
            else None
        )
        request = WorkspaceMaintenanceRequest.create(
            market_profile_id=binding.market_profile_id,
            target_market_session=target,
            knowledge_cutoff_at=None,
            requested_at=now,
            trigger=MaintenanceTrigger.USER_REQUEST,
            membership_revision=state.manifest_revision,
            data_policy_hash=binding.data_policy_hash,
            feature_policy_hash=canonical_hash(
                {"catalog": binding.feature_catalog_hash, "invalidation": "domain-topology"}
            ),
            full_history_listing_ids=() if change is None else change.full_history_listing_ids,
            candidate_recheck=(
                readiness.plan_feature_candidate_recheck(observed_at=now)
                if change is None and of is None
                else None
            ),
            candidate_data_recheck=raw_recheck,
        )
        # The answer names this plan, never the owner's last one, which a concurrent plan
        # may have replaced in between.
        planned = WorkspaceDataUpdatePlan.seal(
            workspace_id=self.manifest.workspace_id,
            workspace_manifest_hash=manifest_fields_hash(self.manifest, PLAN_FIELDS),
            binding=binding,
            before=state,
            request=request,
            change=change,
            valuation_grants=grants,
        )
        self.last_plan = planned
        # A change plan is kept in the change store its person's confirm reads; a maintenance
        # plan is a preview its run finds after a Host restart within its hour.
        if change is not None:
            self.changes.save_plan(planned)
        else:
            self._previews.remember(planned)
        return self._plan_answer(planned, now, admitted=False)

    def _recheck_working_revision(
        self, task: TaskRecord, plan: WorkspaceDataUpdatePlan
    ) -> str | None:
        """Read the last working membership only if this Task bound it for its recheck."""
        if plan.change is not None or (
            plan.request.candidate_data_recheck is None and plan.request.candidate_recheck is None
        ):
            return None
        latest = max(
            self._registry().working_binds(self._cycle_id(plan)),
            key=lambda bind: bind.sequence,
            default=None,
        )
        return (
            latest.manifest_revision
            if latest is not None and latest.owner_task == str(task.task_id)
            else None
        )

    def _partial_transition(
        self, task: TaskRecord, plan: WorkspaceDataUpdatePlan, state: WorkspaceInputStatus
    ) -> bool:
        """Prove the journal or recheck bind that still owes its prior Panel an update."""
        change = plan.change
        if change is None:
            return (
                task.failure_code
                in {
                    "data.full_history_audit_approval_required",
                    "workspace_maintenance.candidate_recheck_source_changed",
                }
                and state.panel_hash == plan.before.panel_hash
                and state.panel_manifest_revision == plan.before.manifest_revision
                and self._recheck_working_revision(task, plan) == state.manifest_revision
            )
        if (
            task.input.input_schema_id != "workspace-data-update-human-confirmed"
            or change.action != "UNIVERSE"
            or state.panel_manifest_revision is None
        ):
            return False
        market = MarketDataRepository(self.session.workspace)
        transition = market.manifest_transition(str(change.transition_id))
        readiness = market.readiness.load(plan.binding.market_profile_id)
        if (
            state.panel_hash != plan.before.panel_hash
            or not self._accepts(plan, transition, state.manifest_revision)[0]
        ):
            return False
        if (
            transition.lifecycle != "ACTIVATED"
            or transition.approved_at is None
            or transition.activated_at is None
            or transition.market_profile_id != plan.binding.market_profile_id
            or transition.prior_manifest_revision != plan.before.manifest_revision
            or state.panel_manifest_revision != transition.prior_manifest_revision
            or transition.additions != tuple(sorted(change.additions))
            or transition.removals != tuple(sorted(change.removals))
            or readiness is None
            or canonical_hash(readiness.active_candidate_manifest_document)
            != change.candidate_document_hash
        ):
            raise ValueError("workspace_data_update.transition_not_verified")
        execution = self.changes.execution(plan)
        if execution is not None and (
            execution.request.membership_revision != transition.next_manifest_revision
        ):
            raise ValueError("workspace_data_update.execution_binding_invalid")
        return True

    def _owner_action(
        self, state: WorkspaceInputStatus, owner: TaskRecord | None
    ) -> dict[str, object]:
        """No plan: another change holds the workspace's inputs, its Task named where one does."""
        self.last_plan = None
        return {
            "status": "BLOCKED",
            "inputs": state.model_dump(mode="json"),
            "failure_code": "workspace_data_update.existing_owner_action_required",
            "next_action": "RESOLVE_EXISTING_WORKSPACE_TRANSITION",
            **({} if owner is None else owner_answer(owner)),
        }

    def holds_list(self, task: TaskRecord) -> bool:
        """Whether a Task its data stage stopped, which a rerun resumes, still holds the stock list
        it bound (`stopped_holder`), so nothing else can be planned until that rerun."""
        if task.lifecycle is not TaskLifecycle.BLOCKED or not self.resumes(task.failure_code):
            return False
        from ...data_platform.maintenance.orphaned_bind import (  # lazy: not at start
            stopped_holder,
        )

        holder = stopped_holder(
            self._registry(),
            MarketDataRepository(self.session.workspace),
            self.session.task_control_registry,
        )
        return holder is not None and holder.task_id == task.task_id

    def bound_the_list(self, task: TaskRecord, derived: Callable[[str], str | None]) -> bool:
        """Whether the stock list in force is one this unfinished Task bound, which nothing else
        is planned on until the Task has ended and the list was given back (`restored`)."""
        from ...data_platform.maintenance.orphaned_bind import (  # lazy: not at start
            list_holder,
        )

        return list_holder(
            self._registry(), MarketDataRepository(self.session.workspace), derived
        ) == str(task.task_id)

    def transition_owner(self) -> TaskRecord | None:
        """The unfinished update that owns the approved membership transition whose onboarding
        has not ended, as one a stop or kill left owed a recovery: its plan's change names the
        transition the store records onboarding. Its recovery runs at start; a plan made
        meanwhile names it to wait on. Reads the Task list alone where no update changes the
        membership."""
        changes = [
            (task, plan.change.transition_id)
            for task in self._unfinished()
            if (plan := self._plan_of(task, require_current=False)).change is not None
            and plan.change.action == "UNIVERSE"
        ]
        market = MarketDataRepository(self.session.workspace) if changes else None
        return next(
            (
                task
                for task, transition in changes
                if market is not None
                and market.manifest_transition(str(transition)).lifecycle
                == "ONBOARDING_IN_PROGRESS"
            ),
            None,
        )

    def _waiting(self) -> TaskRecord | None:
        """The data update that has not ended, if one has not."""
        return next(self._unfinished(), None)

    def _unfinished(self) -> Iterator[TaskRecord]:
        """The data updates that have not ended, newest first: queued, running, owed a
        recovery or deferred (`TaskLifecycle.DEFERRED`), whose run resumes it once due."""
        return (
            task
            for task in reversed(self.session.task_control_registry.tasks())
            if task.task_kind == self.task_kind
            and task.lifecycle
            in (
                TaskLifecycle.QUEUED,
                TaskLifecycle.RUNNING,
                TaskLifecycle.RECOVERY_REQUIRED,
                TaskLifecycle.DEFERRED,
            )
        )

    def _overtaken(self, task: TaskRecord, state: WorkspaceInputStatus) -> bool:
        """Whether a data update owed its recovery stopped before it wrote anything and the data
        has moved since its plan: it can never run, so a new plan is made and takes its place."""
        if (
            task.lifecycle is not TaskLifecycle.RECOVERY_REQUIRED
            or task.active_work_item_id != _STAGES[0]
        ):
            return False
        plan = self._plan_of(task, require_current=False)
        return plan.change is None and plan.before != state

    def _one_update(self, task: TaskRecord, plan: WorkspaceDataUpdatePlan) -> bool:
        begun = task.active_work_item_id not in (None, _STAGES[0])
        return one_update(self._plan_of(task, require_current=False), plan, begun=begun)

    def _plan_answer(
        self, planned: WorkspaceDataUpdatePlan, now: datetime, *, admitted: bool
    ) -> dict[str, object]:
        """A plan's answer: a change waits for its person's approval unless its Task was
        admitted, which its run follows or resumes, or a yes they gave covers it already."""

        state, request, change = planned.before, planned.request, planned.change
        target = request.target_market_session
        confirm = change is not None and change.taken_under is None and not admitted
        grants = planned.valuation_grants
        formation = self.changes.formation_scope(state) if change is not None else None
        network_work = self.network_work(planned)
        native = planned.binding.market_profile_id in MARKETS
        change_said = None if change is None else change.model_dump(mode="json")
        needs_words = confirm and change is not None and change.action == "UNIVERSE"
        follow: dict[str, object] = {
            "operation": "DATA_CHANGE_CONFIRM" if confirm else "DATA_UPDATE_RUN",
            "update_plan_hash": planned.content_hash,
        }
        asks: dict[str, object] = {}
        if needs_words and change_said is not None:
            follow["person_confirmation"] = {"question": None, "words": None}
            asks["detail"] = list_question(change_said, later=False)
        return {
            "status": "CONFIRMATION_REQUIRED" if confirm else "PLANNED",
            **asks,
            "plan_hash": planned.content_hash,
            "target_session": target.isoformat(),
            "inputs": state.model_dump(mode="json"),
            "work": (
                "Provider work: " + "; ".join(network_work.values()) + ". "
                if network_work
                else "No provider work: consume held market data. "
            )
            + (
                "Maintain the held list's Features."
                if native
                else "Maintain Feature, verify Panel; no Factor research."
            ),
            "source_access": self.source_access(planned),
            "source_check_due": not native
            and source_check_due(
                state.sources_checked_at,
                now,
                reference_session=target,
                failed_at=state.source_check_failed_at,
            ),
            "next_action": "DATA_CHANGE_CONFIRM" if confirm else None,
            "next_templates" if needs_words else "next_requests": {
                "confirm" if confirm else "run": follow
            },
            "candidate_recheck": asdict(request.candidate_recheck)
            if request.candidate_recheck is not None
            else None,
            "candidate_data_recheck": asdict(request.candidate_data_recheck)
            if request.candidate_data_recheck is not None
            else None,
            "change": change_said,
            **(
                {"renamed": list(renames_said(change.renamed))} if change and change.renamed else {}
            ),
            "audit_labels": []
            if change is None
            else [
                v.symbol
                for v in {
                    v.listing_id: v
                    for m in (
                        MarketDataRepository(
                            self.session.workspace
                        ).load_universe_manifest_revision(state.manifest_revision),
                        *(g.manifest for g in grants),
                        *((formation,) if formation is not None else ()),
                    )
                    for v in m.listings
                }.values()
                if v.listing_id in change.full_history_listing_ids
            ],
        }

    def asks_index_change(self, plan_hash: str) -> bool:
        """Whether a plan asks the person about a change the index made to its own list: no audit
        and nothing a rule takes."""
        change = self.changes.load_plan(plan_hash).change
        return change is not None and change.action == "UNIVERSE" and change.taken_under is None

    def confirm(self, plan_hash: str, *, caller: str) -> CommandAdmission:
        """Revalidate the exact change under the mutation gate and refuse invalid scope or caller.

        Membership changes need human consent; an audit an earlier release planned is stale.
        """

        plan = self.changes.load_plan(plan_hash)
        change = plan.change
        if caller != "HUMAN" and (change is None or change.action != "FULL_HISTORY_AUDIT"):
            raise ValueError("workspace_data_update.human_confirmation_required")
        if change is None:
            raise ValueError("workspace_data_update.change_proposal_required")
        self._require_plan(plan)
        return self._admit_change(plan)

    def _admit_change(self, plan: WorkspaceDataUpdatePlan) -> CommandAdmission:
        """Admit the change that is due now, once: the person's yes to it was given to this very
        plan or covers it already."""
        registry = self.session.task_control_registry
        envelope, goal, workflow = _task_contract(plan)

        def approve() -> CommandAdmission:
            for task in registry.tasks():
                if task.input == envelope and task.lifecycle is not TaskLifecycle.CANCELLED:
                    return CommandAdmission(task_id=task.task_id, lifecycle=task.lifecycle.value)
                if admission_waits_for(registry, task):
                    raise ValueError(
                        f"workspace_data_update.finish_or_recover_existing_task:{task.task_id}"
                    )
            now = self.clock()
            state = read_workspace_inputs(
                self.session.workspace, plan.binding, allow_transition=True
            )
            current = self.changes.proposal(
                state=state,
                readiness=self._readiness(MarketDataRepository(self.session.workspace)),
                observed_at=now,
                obligations=self._obligations(),
            )
            if (
                state != plan.before
                or current != plan.change
                or plan.request.target_market_session != latest_settled_us_session(now)
            ):
                raise ValueError("workspace_data_update.proposal_stale")
            task = registry.admit(
                input_envelope=envelope, goal=goal, plan=workflow, observed_at=now
            ).record
            return CommandAdmission(task_id=task.task_id, lifecycle=task.lifecycle.value)

        return cast(CommandAdmission, self.session.mutation_gate.run(approve))

    def _receipt(self, plan_hash: str | None = None) -> WorkspaceDataUpdateReceipt | None:

        return DuckDbWorkspaceMaintenanceRegistry.read_data_update_receipt(
            self.session.workspace / "market-data.duckdb", plan_hash
        )

    def receipt_task(self, receipt: WorkspaceDataUpdateReceipt) -> UUID | None:
        """The update Task that sealed a receipt: the one whose plan the receipt names.

        A reuse answers it, so a read follows the update it reused.

        Args:
            receipt: A sealed update receipt.

        Returns:
            The succeeded Task, or None for a receipt no retained Task sealed.
        """
        for task in reversed(self.session.task_control_registry.tasks()):
            if task.task_kind != self.task_kind or task.lifecycle is not TaskLifecycle.SUCCEEDED:
                continue
            plan = task.input.payload.get("plan")
            if isinstance(plan, dict) and plan.get("content_hash") == receipt.plan_hash:
                sealed: UUID = task.task_id
                return sealed
        return None

    def readback(self, task_id: UUID | None = None) -> dict[str, object]:
        """Read current Data state and an exact selected or latest update task record.

        The workspace's data state and, for one update Task, its record: the latest
        update Task by default, or the Task named by `task_id` -- an id that names no Task,
        or a Task of another kind, is a typed refusal that names the latest, never a
        fall-back to it. `selected` says whether a Task was asked for by id.
        """

        binding = self._binding()
        registry = self.session.task_control_registry
        latest = self._latest_task()
        task = latest
        if task_id is not None:
            try:
                task = registry.task(task_id)
            except KeyError:
                task = None
            if task is None or task.task_kind != self.task_kind:
                return {
                    "status": "REFUSED",
                    "failure_code": "workspace_data_update.task_kind_mismatch"
                    if task is not None
                    else "workspace_data_update.task_not_found",
                    "requested_task_id": str(task_id),
                    "task_kind": task.task_kind if task is not None else None,
                    "latest_task_id": str(latest.task_id) if latest else None,
                }
        plan = self._plan_of(task, require_current=False) if task is not None else None
        receipt = self._receipt(plan.content_hash if plan else None)
        retry_after = (
            self.retry_after(plan)
            if task is not None and plan is not None and task.lifecycle is TaskLifecycle.DEFERRED
            else None
        )
        sector_reference = None
        partition_reuse: dict[str, object] | None = None
        try:
            state = read_workspace_inputs(
                self.session.workspace, binding, allow_transition=True
            ).model_dump(mode="json")
            resolver = ArtifactResolver(self.session.workspace / "artifacts")
            summary = self._panel_summary(resolver, state["panel_hash"])
            sector_reference = summary.get("sector_reference")
            if sector_reference is not None and not isinstance(sector_reference, dict):
                raise ValueError("workspace_data_update.sector_reference_disclosure_invalid")
            # Partition reuse accounts for one Panel: with a receipt, the receipt's resulting
            # Panel (the update's own work, whatever is active now), else the current one, said so.
            if receipt is None:
                counts = _partition_reuse(summary.get("partition_reuse"))
                if counts is not None:
                    partition_reuse = {**counts, "source": "CURRENT_PANEL"}
            else:
                partition_reuse = self._receipt_partition_reuse(resolver, receipt)
            failure = None
        except FileNotFoundError:
            state, failure = None, "workspace_data_update.artifact_missing"
        except ValueError as error:
            state, failure = None, str(error)
        membership, membership_events = self._membership_readback(binding.market_profile_id)
        result = {
            "status": "PUBLISHED" if receipt else "NO_UPDATE_PUBLICATION",
            "inputs": state,
            "current_input_failure": failure,
            "receipt": receipt.model_dump(mode="json") if receipt else None,
            "membership": membership,
            "foundation_action": "UNCHANGED_NO_RESEARCH_OR_REVIEW",
            "task_id": str(task.task_id) if task is not None else None,
            "task_lifecycle": task.lifecycle.value if task is not None else None,
            "selected": task_id is not None,
            "latest_task_id": str(latest.task_id) if latest else None,
            "plan_hash": plan.content_hash if plan else None,
            "retry_after_at": retry_after.isoformat() if retry_after is not None else None,
            "next_action": None,
        }
        if sector_reference is not None and failure is None:
            result["sector_reference"] = sector_reference
        if failure is None and partition_reuse is not None:
            # One Panel's account of its composition: closed-year partitions kept and
            # recomposed, naming that Panel. Reuse, not new work; an unavailable historical
            # account is said so, never a later Panel's.
            result["partition_reuse"] = partition_reuse
        if task is not None and plan is not None:
            # The selected Task's own work as its owners' read-only facts, no verdict: its cycle,
            # the runner's listing units and its Feature and market-data steps' progress.
            binds = self._binds(plan)
            result["cycle"] = self._cycle_readback(plan, membership_events, binds)
            result["maintenance"] = self._maintenance_readback(plan)
            # This selected update's saved formation disposition, not a later
            # Panel or today's membership. Keep it visible if Feature's coverage
            # floors stop the update before a publication exists.
            result["removed_member_tails"] = [
                value.model_dump(mode="json")
                for value in (
                    receipt.removed_member_tails
                    if receipt is not None
                    else self.changes.removed_member_tails(plan)
                )
            ]
            result["work_progress"] = self.telemetry.work_progress(task)
            if left_out := self.left_out(task, binds):
                result["left_out"] = left_out
            # What its stopped step saw beside the code, as Task Control keeps it.
            cause = next(
                (
                    item.failure_cause
                    for item in registry.work_items(task.task_id)
                    if item.failure_cause is not None
                ),
                None,
            )
            if cause is not None:
                result["failure_cause"] = cause.model_dump(mode="json")
        return result

    def left_out(
        self, task: TaskRecord, binds: Sequence[WorkingManifestBind] | None = None
    ) -> list[dict[str, Any]]:
        """That this update may have left companies out, in the words an answer says it with; never
        of a cancelled one, whose list is taken back.

        Args:
            task: The update.
            binds: The lists its own cycle made active, where the reader holds them. They are read
                here otherwise; nothing is said of a plan that this version cannot open.
        """
        if task.lifecycle is TaskLifecycle.CANCELLED:
            return []
        if binds is None:
            try:
                plan = self._plan_of(task, require_current=False)
            except (KeyError, ValueError):
                return []
            binds = self._binds(plan)
        said: list[dict[str, Any]] = left_out_by_update(
            MarketDataRepository(self.session.workspace),
            binds,
            str(task.task_id),
            task.input.payload["plan"]["before"]["manifest_revision"],
        )
        return said

    def _latest_task(self) -> TaskRecord | None:
        """The newest update Task admitted here."""
        return next(
            (
                value
                for value in reversed(self.session.task_control_registry.tasks())
                if value.task_kind == self.task_kind
            ),
            None,
        )

    def published_state(self) -> dict[str, object]:
        """How far the workspace's admitted data goes, beside the latest update's publication.

        A head of `readback` for a reader that lists what waits: the active manifest, its Panel
        and every Panel part are verified as that read verifies them, and what only that read
        discloses is not read. `inputs` is None where the data is refused, as there.

        Returns:
            The data head, the update's receipt and its Task, under `readback`'s names, and the
            `manifest` the head was read from, for a reader of the same moment.
        """
        task = self._latest_task()
        plan = self._plan_of(task, require_current=False) if task is not None else None
        receipt = self._receipt(plan.content_hash if plan else None)
        manifest: UniverseManifest | None = None
        try:
            manifest, inputs = read_data_head(
                self.session.workspace,
                self._binding(),
                published=receipt.after
                if receipt and task and task.lifecycle is TaskLifecycle.SUCCEEDED
                else None,
            )
        except (ValueError, FileNotFoundError):
            inputs = None
        return {
            "manifest": manifest,
            "inputs": inputs,
            "receipt": receipt.model_dump(mode="json") if receipt else None,
            "task_id": str(task.task_id) if task is not None else None,
            "task_lifecycle": task.lifecycle.value if task is not None else None,
            "plan_hash": plan.content_hash if plan else None,
        }

    @staticmethod
    def _panel_summary(resolver: ArtifactResolver, panel_hash: str) -> dict[str, object]:
        panel = resolver.load_feature_panel_manifest(
            resolver.feature_panel_manifest_uri(panel_hash)
        )
        summary = panel["safe_summary"]
        if not isinstance(summary, dict):
            raise ValueError("workspace_data_update.panel_summary_invalid")
        return summary

    def _receipt_partition_reuse(
        self, resolver: ArtifactResolver, receipt: WorkspaceDataUpdateReceipt
    ) -> dict[str, object]:
        """The composition account of the Panel the receipt resulted in. A Panel manifest
        no longer present, or one that records no account, is unavailable by name: the
        selected update's own metadata is missing, and no later Panel stands in for it."""
        try:
            panel_hash = receipt.after.panel_hash
            if panel_hash is None:
                return {"availability": "UNAVAILABLE"}
            counts = _partition_reuse(
                self._panel_summary(resolver, panel_hash).get("partition_reuse")
            )
        except FileNotFoundError:
            return {
                "source": "RECEIPT_PANEL",
                "availability": "UNAVAILABLE",
                "failure_code": "workspace_data_update.receipt_panel_missing",
                "panel_hash": receipt.after.panel_hash,
            }
        if counts is None:
            return {
                "source": "RECEIPT_PANEL",
                "availability": "UNAVAILABLE",
                "failure_code": "workspace_data_update.receipt_panel_reuse_not_recorded",
                "panel_hash": receipt.after.panel_hash,
            }
        return {**counts, "source": "RECEIPT_PANEL", "panel_hash": receipt.after.panel_hash}

    @staticmethod
    def _restated_sessions(change: dict[str, object] | None) -> int:
        """Distinct restated dates of one listing: a raw bar corrected in place or an
        adjusted return that moved, on sessions the update did not add. One date named by
        both corrections is one restated session; a new session's own return is new work."""
        change = change or {}
        new_sessions = change.get("new_sessions")
        corrections = change.get("raw_correction_sessions")
        adjusted = change.get("adjusted_return_change_sessions")
        added = set(new_sessions) if isinstance(new_sessions, list) else set()
        restated = set(corrections) if isinstance(corrections, list) else set()
        if isinstance(adjusted, list):
            restated |= set(adjusted)
        return len(restated - added)

    def _cycle_readback(
        self,
        plan: WorkspaceDataUpdatePlan,
        events: tuple[MembershipEvent, ...] | None,
        binds: Sequence[WorkingManifestBind],
    ) -> dict[str, object] | None:
        """The maintenance cycle admitted for this plan's request, or None before it exists; `binds`
        are the lists it made active."""
        try:
            cycle = self._cycle(plan)
        except ValueError:
            return None
        changes = cycle.market_data_change_set
        updated_at = self.telemetry.instant(cycle.updated_at)
        additions = removals = None if events is None else 0
        if changes is not None and events:
            # Feature qualification can journal a revision already bound for candidate
            # preparation. The journal is the acceptance authority and its revision
            # must belong to this cycle.
            revisions = {item.manifest_revision for item in binds}
            revision = cycle.request.membership_revision
            if (
                plan.change is not None
                and plan.change.action == "UNIVERSE"
                and revision != plan.before.manifest_revision
            ):
                revisions.add(revision)
            accepted = [
                event
                for event in events
                if event.manifest_revision in revisions
                and cycle.request.request_clock <= event.observed_at <= updated_at
            ]
            additions = sum(event.kind == "ENTRY" for event in accepted)
            removals = len(accepted) - additions
        return {
            "cycle_id": cycle.cycle_id,
            "phase": cycle.phase.value,
            "status": cycle.status.value,
            "updated_at": updated_at.isoformat(),
            # The record's age by the product clock, for a page on another clock.
            "age_seconds": self.telemetry.age(cycle.updated_at),
            "retry_after_at": (
                cycle.retry_after_at.isoformat() if cycle.retry_after_at is not None else None
            ),
            "failure_code": cycle.failure_code,
            "transport_workers": cycle.transport_workers,
            "change_set": None
            if changes is None
            else {
                "change_set_hash": changes.change_set_hash,
                "listings_with_new_sessions": sum(
                    1 for item in changes.listing_changes if item.new_sessions
                ),
                # Listing-sessions: one per listing per new session, never trading days.
                "new_sessions": sum(len(item.new_sessions) for item in changes.listing_changes),
                # A restatement: a raw bar corrected in place, or an adjusted return moved on a
                # session the update did not add (a new session's return is new work, not a
                # correction); one date named by both is one session.
                "listings_with_corrections": sum(
                    1 for item in changes.listing_changes if _restated_dates(item)
                ),
                "restated_sessions": sum(
                    len(_restated_dates(item)) for item in changes.listing_changes
                ),
                "membership_additions": additions,
                "membership_removals": removals,
                "sector_revision_changed": changes.sector_revision_changed,
                "receipts": len(changes.receipt_hashes),
            },
        }

    _MAINTENANCE_ROWS = 96

    def _maintenance_readback(self, plan: WorkspaceDataUpdatePlan) -> dict[str, object] | None:
        """Read units of the Task's admitted cycle; legacy runs must match its manifest revision.
        Count every unit and show at most _MAINTENANCE_ROWS newest UPDATED/FAILED units and changes.
        Absent or unreadable historical scopes stay unavailable, never replaced by current data.
        """
        try:
            cycle = self._cycle(plan)
        except ValueError:
            return None
        request = cycle.request
        market = MarketDataRepository(self.session.workspace)
        scope = self._registry().market_data_scope(cycle.cycle_id)
        if scope is not None:
            maintenance_id = scope["maintenance_id"]
        else:
            try:
                manifest = market.load_universe_manifest_revision(request.membership_revision)
            except ValueError:
                return {
                    "availability": "UNAVAILABLE",
                    "failure_code": "workspace_data_update.maintenance_manifest_unavailable",
                    "membership_revision": request.membership_revision,
                    "as_of_session": request.target_market_session.isoformat(),
                }
            maintenance_id = current_universe_maintenance_id(
                manifest,
                as_of_session=request.target_market_session,
                authorized_full_history_listing_ids=tuple(sorted(request.full_history_listing_ids)),
            )
        try:
            run = market.current_universe_maintenance_run(maintenance_id)
        except ValueError:
            if scope is None:
                return None
            return {
                "availability": "UNAVAILABLE",
                "failure_code": "workspace_data_update.maintenance_run_missing",
                "maintenance_id": maintenance_id,
                "membership_revision": scope["manifest_revision"],
                "as_of_session": scope["as_of_session"],
            }
        if scope is None and run.research_manifest_revision != request.membership_revision:
            return {
                "availability": "UNAVAILABLE",
                "failure_code": "workspace_data_update.maintenance_scope_not_recorded",
                "membership_revision": request.membership_revision,
                "as_of_session": request.target_market_session.isoformat(),
            }
        try:
            listings = market.current_universe_maintenance_listings(maintenance_id)
        except ValueError as error:
            return {
                "availability": "UNREADABLE",
                "failure_code": "workspace_data_update.maintenance_units_unreadable",
                "maintenance_id": maintenance_id,
                "detail": str(error)[:200],
            }
        moved = sorted(
            (item for item in listings if item.state != "PENDING"),
            key=lambda item: (item.updated_at, item.symbol),
        )
        rows = []
        for item in moved[-self._MAINTENANCE_ROWS :]:
            change = item.change_document or {}
            new_sessions = change.get("new_sessions")
            sentinel = change.get("price_action_sentinel")
            added = set(new_sessions) if isinstance(new_sessions, list) else set()
            restated = self._restated_sessions(change)
            rows.append(
                {
                    "listing_id": item.listing_id,
                    "symbol": item.symbol,
                    "state": item.state,
                    "failure_code": item.failure_code,
                    "raw_through": item.raw_through.isoformat() if item.raw_through else None,
                    "new_sessions": sorted(added),
                    "restated_sessions": restated,
                    "audit_scope": change.get("audit_scope"),
                    "sentinel_disposition": (
                        sentinel.get("disposition") if isinstance(sentinel, dict) else None
                    ),
                    "attempt_count": item.attempt_count,
                    "updated_at": self.telemetry.instant(item.updated_at).isoformat(),
                }
            )

        def has_new_sessions(item: CurrentUniverseMaintenanceListing) -> bool:
            new_sessions = (item.change_document or {}).get("new_sessions")
            return isinstance(new_sessions, list) and bool(new_sessions)

        updated = [item for item in listings if item.state == "UPDATED"]
        return {
            "availability": "AVAILABLE",
            "maintenance_id": maintenance_id,
            "scope_source": "CYCLE_RECORD" if scope is not None else "CYCLE_REQUEST",
            "cycle_id": cycle.cycle_id,
            "lifecycle": run.lifecycle,
            "as_of_session": run.as_of_session.isoformat(),
            "manifest_revision": run.research_manifest_revision,
            "age_seconds": self.telemetry.age(
                max((item.updated_at for item in moved), default=run.updated_at)
            ),
            # Counts are over listings (units), as the runner recorded each: processed =
            # updated + failed; updated splits into new sessions fetched, history corrected
            # without one, and re-verified with nothing new.
            "counts": {
                "listings": len(listings),
                "processed": len(moved),
                "updated": len(updated),
                "failed": sum(item.state == "FAILED" for item in listings),
                "pending": sum(item.state == "PENDING" for item in listings),
                "with_new_sessions": sum(1 for item in updated if has_new_sessions(item)),
                "corrected": sum(
                    1
                    for item in updated
                    if not has_new_sessions(item) and self._restated_sessions(item.change_document)
                ),
                "reverified": sum(
                    1
                    for item in updated
                    if not has_new_sessions(item)
                    and not self._restated_sessions(item.change_document)
                ),
            },
            "rows": rows,
            "retained": len(rows),
            "moved": len(moved),
        }

    def _membership_readback(
        self, market_profile_id: str
    ) -> tuple[dict[str, object] | None, tuple[MembershipEvent, ...] | None]:
        """The Universe journal as the page reads it: the boundary, then the changes.

        References the journal rather than copying the membership: the
        bootstrap cohort by its identity and size, and the most recent
        events with their effective session, authority and reference. The
        full lists live once, in the workspace's Universe tables.
        """

        try:
            market = MarketDataRepository(self.session.workspace)
            bootstrap = market.universe_bootstrap(market_profile_id)
            if bootstrap is None:
                return None, ()
            events = standing_events(market.membership_events(market_profile_id))
            observations = market.universe_source_observations(market_profile_id)
        except (ValueError, OSError, duckdb.Error):
            return None, None
        return {
            "bootstrap": {
                "t0_session": bootstrap.t0_session.isoformat(),
                "history_start": bootstrap.history_start.isoformat(),
                "cohort_size": len(bootstrap.cohort_listing_ids),
                "cohort_hash": bootstrap.cohort_hash,
                "derivation": bootstrap.derivation,
                "initialization_assumption": bootstrap.initialization_assumption,
                "admitted_at": bootstrap.admitted_at.isoformat(),
                "record_hash": bootstrap.record_hash,
            },
            "journal_sequence": events[-1].sequence if events else 0,
            "latest_effective_session": (
                events[-1].effective_session.isoformat() if events else None
            ),
            "recent_events": [
                {
                    "sequence": item.sequence,
                    "listing_id": item.listing_id,
                    "kind": item.kind,
                    "effective_session": item.effective_session.isoformat(),
                    "observed_at": item.observed_at.isoformat(),
                    "decided_at": item.decided_at.isoformat(),
                    "authority": item.authority,
                    "reference_hash": item.reference_hash,
                    "manifest_revision": item.manifest_revision,
                }
                for item in events[-20:]
            ],
            "recent_source_observations": [
                {
                    "observation_hash": item.observation_hash,
                    "observed_at": item.observed_at.isoformat(),
                    "previous_observed_at": (
                        item.previous_observed_at.isoformat()
                        if item.previous_observed_at is not None
                        else None
                    ),
                    "candidate_membership_hash": item.candidate_membership_hash,
                    "source_identity_hash": item.source_identity_hash,
                    "first_eligible_session": item.first_eligible_session.isoformat(),
                }
                for item in observations
            ],
        }, events

    def reusable(self, plan: WorkspaceDataUpdatePlan) -> WorkspaceDataUpdateReceipt | None:
        """Require succeeded exact receipt, current inputs and all due/valuation obligations.

        Args:
            plan: Explicit sealed maintenance plan.

        Returns:
            Verified reusable receipt or None when work, valuation coverage or freshness remains
            owed.
        """

        self._require_plan(plan)
        try:
            current = read_workspace_inputs(self.session.workspace, plan.binding)
        except ValueError:
            return None  # An owed partial update is resumed from its Task, not a new base.
        receipt = self._receipt(plan.content_hash) or self._receipt()
        if (
            receipt is None
            or receipt.after != current
            or receipt.target_session != plan.request.target_market_session
            or source_check_due(
                current.sources_checked_at,
                self.clock(),
                reference_session=plan.request.target_market_session,
                failed_at=current.source_check_failed_at,
            )
        ):
            return None
        for task in self.session.task_control_registry.tasks():
            if task.task_kind == self.task_kind and task.lifecycle is TaskLifecycle.SUCCEEDED:
                original = self._plan_of(task, require_current=False)
                if original.content_hash == receipt.plan_hash and original.binding == plan.binding:
                    self._require_plan(original)
                    if (
                        plan.request.candidate_recheck is not None
                        or plan.request.candidate_data_recheck is not None
                    ) and original.request != plan.request:
                        # A due candidate check is work even when current members are fresh.
                        continue
                    if plan.change is not None and original != plan:
                        continue
                    needed = {
                        v.listing_id
                        for m in self.changes.valuation_scopes(plan)
                        for v in m.listings
                    }
                    covered = {
                        v.listing_id
                        for m in self.changes.valuation_scopes(original)
                        for v in m.listings
                    }
                    if not needed <= covered:
                        continue
                    try:
                        self.changes.verified_valuation(original, self.provider)
                    except ValueError:
                        continue
                    return receipt
        return None

    def prepare(self, plan_hash: str) -> WorkspaceDataUpdatePlan:
        """Reopen an exact maintenance preview, durable task plan or saved change plan.

        Args:
            plan_hash: Exact retained plan identity.

        Returns:
            Exact retained maintenance plan; task recovery remains possible after process loss.

        Raises:
            ValueError: The plan is past its hour or was never planned in this workspace.
        """
        # A maintenance preview runs within its hour across a Host restart, and never past it
        # from this Host's memory alone.
        if (kept := self._previews.runnable(plan_hash)) is not None:
            return kept
        # An already admitted request remains recoverable after process loss.
        for task in self.session.task_control_registry.tasks():
            if task.task_kind == self.task_kind:
                plan = self._plan_of(task, require_current=False)
                if plan.content_hash == plan_hash:
                    self._require_plan(plan)
                    return plan
        # A change plan is kept until its person confirms it; one kept nowhere is planned again,
        # never a tampered artifact.
        try:
            return self.changes.load_plan(plan_hash)
        except ContentAddressedStoreError as error:
            if str(error).partition(":")[0] == "content_store.artifact_missing":
                raise ValueError("workspace_data_update.plan_required") from error
            raise

    def admit(self, plan: WorkspaceDataUpdatePlan) -> CommandAdmission:
        """Require admitted source access and exact current maintenance or confirmed change scope.

        Args:
            plan: Explicit sealed maintenance plan.

        Returns:
            Reused/recoverable or newly admitted task identity/lifecycle.

        Raises:
            ValueError: Cleanup, source access, consent, retry time or exact before-state is
                inadmissible.
        """
        require_no_pending_cleanup(self.session.workspace)
        self._require_plan(plan)
        if self.network_work(plan) and not self._source_access_admitted():
            raise ValueError("workspace_data_update.source_access_not_admitted")
        registry = self.session.task_control_registry
        envelope, goal, workflow = _task_contract(plan)
        existing = next(
            (
                task
                for task in reversed(registry.tasks())
                if task.input.input_hash == envelope.input_hash
                and task.lifecycle is not TaskLifecycle.CANCELLED
            ),
            None,
        )
        if (
            existing is None
            and plan.change is not None
            and plan.change.action == "FULL_HISTORY_AUDIT"
        ):
            supplemented = self._supplemented(plan)
            if supplemented is not None:
                return CommandAdmission.reopened(
                    supplemented[0], self.resume_stopped(*supplemented)
                )
        if plan.change is not None and existing is None:
            if plan.change.taken_under is None:
                raise ValueError("workspace_data_update.human_confirmation_required")
            return self._admit_change(plan)
        if existing is not None:
            return CommandAdmission.reopened(existing, self.resume_stopped(existing, plan))
        waits = next((task for task in self._unfinished() if self._one_update(task, plan)), None)
        if waits is not None:
            after = self.resume_stopped(waits, self._plan_of(waits, require_current=False))
            runs = after.lifecycle in (TaskLifecycle.QUEUED, TaskLifecycle.RUNNING)
            return replace(CommandAdmission.reopened(waits, after), joined=runs)
        if (
            read_workspace_inputs(
                self.session.workspace, plan.binding, allow_transition=plan.change is not None
            )
            != plan.before
        ):
            raise ValueError("workspace_data_update.stale_plan")
        admitted = registry.admit(
            input_envelope=envelope,
            goal=goal,
            plan=workflow,
            observed_at=self.clock(),
            same_work=lambda task: (
                self._overtaken(task, plan.before)
                or (
                    task.lifecycle is not TaskLifecycle.RECOVERY_REQUIRED
                    and self._one_update(task, plan)
                )
            ),
            supersede_owed=True,
        )
        task = admitted.record
        return CommandAdmission(
            task.task_id, task.lifecycle.value, joined=admitted.duplicate_active
        )

    def _source_access_admitted(self) -> bool:
        """Whether the update may read its provider: one the Host supplies, or the network."""
        return (
            not self._provider_requires_network
            or network_access(self.session.workspace, now=self.clock()).allowed
        )

    @staticmethod
    def resumes(code: str | None) -> bool:
        """Whether a rerun of its plan resumes a Task the update's stages stopped with `code`."""
        return code in _RECOVERABLE_BLOCKS or (
            code is not None
            and code.split(":", 1)[0] == "research_update.input_source_access_not_admitted"
        )

    def resume_stopped(self, task: TaskRecord, plan: WorkspaceDataUpdatePlan) -> TaskRecord:
        """The Task a rerun of its plan finds, resumed where its deferral or stop allows.

        The provider's deferral is reopened once its retry time has passed, and refused before
        it (`workspace_data_update.retry_not_due`). The update's stop a person clears -- a
        data decision taken, the network allowed -- is reopened as owed a recovery, and refused by
        its code while the network it names stays closed. Either runs on from the stage it
        stopped in, the stop kept in the Task's own record; any other Task is answered as it
        stands.

        Args:
            task: The Task the plan's rerun found: this update's, or one whose stage ran it.
            plan: The data update plan that Task ran.

        Returns:
            The Task, reopened or as it stands.

        Raises:
            ValueError: `workspace_data_update.retry_not_due` before a deferral's retry time, or
                `workspace_data_update.source_access_not_admitted` while the network a stop
                names stays closed.
        """
        if task.lifecycle is TaskLifecycle.DEFERRED:
            retry_after = self.retry_after(plan)
            if retry_after is not None and self.clock() < retry_after:
                raise ValueError("workspace_data_update.retry_not_due")
            return self.session.task_control_registry.mark_recovery_required(
                task_id=task.task_id,
                failure_code=task.failure_code or "DATA_UPDATE_RETRY_DUE",
                observed_at=self.clock(),
            )
        if task.lifecycle is not TaskLifecycle.BLOCKED:
            return task
        if not self.resumes(task.failure_code):
            if (
                plan.change is None
                and task.failure_code != "workspace_maintenance.candidate_recheck_source_changed"
            ):
                return task
            state = read_workspace_inputs(
                self.session.workspace, plan.binding, allow_transition=True
            )
            partial = self._partial_transition(task, plan, state)
            if state.panel_manifest_revision is not None and not partial:
                raise ValueError("workspace_data_update.transition_not_verified")
            if not partial:
                return task
        if (
            task.failure_code is not None
            and task.failure_code.split(":", 1)[0]
            in {
                "workspace_data_update.source_access_not_admitted",
                "research_update.input_source_access_not_admitted",
            }
            and not self._source_access_admitted()
        ):
            raise ValueError(task.failure_code)
        return self.session.task_control_registry.mark_recovery_required(
            task_id=task.task_id,
            failure_code=task.failure_code,
            observed_at=self.clock(),
            allow_blocked=True,
            expected_task_hash=task.record_hash,
        )

    def execute(self, task_id: UUID, *, expected_task_hash: str | None = None) -> None:
        """Execute one exact admitted workspace data update task.

        Args:
            task_id: Exact retained task.
            expected_task_hash: Optional optimistic task identity.
        """
        record = self.session.task_control_registry.task(task_id)
        self._plan_of(record)
        self.session.execute_admitted(record, self, self.clock, expected_task_hash)

    def _require_plan(self, plan: WorkspaceDataUpdatePlan) -> None:
        if (
            plan.workspace_id != self.manifest.workspace_id
            or plan.workspace_manifest_hash != manifest_fields_hash(self.manifest, PLAN_FIELDS)
            or plan.binding != self._binding(of=MARKETS.get(plan.binding.market_profile_id))
        ):
            raise ValueError("workspace_data_update.task_binding_mismatch")
        approved = (
            {p.content_hash: p for p in self._approved_plans()} if plan.valuation_grants else {}
        )
        for grant in plan.valuation_grants:
            parent = approved.get(grant.approved_plan_hash)
            if (
                parent is None
                or parent.change is None
                or parent.workspace_id != plan.workspace_id
                or parent.workspace_manifest_hash != plan.workspace_manifest_hash
                or grant.manifest != parent.change.valuation_manifest
                or not set(grant.book_roots) <= {r for r, _ in parent.change.book_heads}
                or not set(grant.listing_ids) <= {v.listing_id for v in grant.manifest.listings}
            ):
                raise ValueError("workspace_data_update.valuation_grant_invalid")
        if plan.request.full_history_listing_ids:
            manifest = MarketDataRepository(self.session.workspace).load_universe_manifest_revision(
                plan.before.manifest_revision
            )
            formation = self.changes.formation_scope(plan.before, plan.change)
            allowed = {
                v.listing_id
                for m in (
                    manifest,
                    *self.changes.valuation_scopes(plan),
                    *((formation,) if formation is not None else ()),
                )
                for v in m.listings
            }
            if not set(plan.request.full_history_listing_ids) <= allowed:
                raise ValueError("workspace_data_update.audit_scope_invalid")

    def task_subject(self, task: TaskRecord) -> dict[str, object]:
        """Read this owner's admitted date, independent of the current workspace head."""
        try:
            plan = self._plan_of(task, require_current=False)
        except (KeyError, ValueError) as error:
            return {
                "subject_refusal": {
                    "status": "REFUSED",
                    "failure_code": public_failure(
                        error, "workspace_data_update.task_binding_mismatch"
                    ),
                }
            }
        return {"subject_context": {"date": plan.request.target_market_session.isoformat()}}

    def _plan_of(
        self, task: TaskRecord, *, require_current: bool = True
    ) -> WorkspaceDataUpdatePlan:
        if task.task_kind != self.task_kind:
            raise ValueError("workspace_data_update.task_kind_mismatch")
        plan = WorkspaceDataUpdatePlan.model_validate(task.input.payload["plan"])
        expected, goal, workflow = _task_contract(plan)
        if task.input != expected or task.goal != goal or task.plan != workflow:
            raise ValueError("workspace_data_update.task_binding_mismatch")
        if require_current:
            self._require_plan(plan)
        return cast(WorkspaceDataUpdatePlan, plan)

    def _registry(self) -> DuckDbWorkspaceMaintenanceRegistry:

        return DuckDbWorkspaceMaintenanceRegistry(self.session.task_control_registry.workspace_id)

    def _accepts(
        self,
        plan: WorkspaceDataUpdatePlan,
        transition: ManifestTransitionRecord,
        active: str | None,
    ) -> tuple[bool, str | None]:
        """Whether recovery accepts the active membership, and an admission to adopt; reads only.

        It accepts the journal's next membership or the one this plan's own cycle recorded
        making active: a stopped change owns the child it derived (a Sector exclusion, a gateway
        quarantine) until its Panel publishes.

        A change stopped part-way by 0.1.3 or earlier kept no record. Its active membership is
        accepted only where the gateway's own admission chain derives it from the journal's next
        membership at the change's session; `_step` records that admission as the cycle's
        working membership, `adopted:<admission_hash>`, once it has verified the transition.
        Nothing else is inferred. Retirement: remove the adoption in 0.2, once no supported
        workspace predates the record.
        """
        following = transition.next_manifest_revision
        if active == following:
            return True, None
        recorded = self._registry().working_manifest(self._cycle_id(plan))
        if recorded is not None or active is None or following is None:
            return active == recorded, None
        market = MarketDataRepository(self.session.workspace)
        admission = PanelStateRepository(market.database, market_data=market).deriving_admission(
            candidate_revision=following,
            result_revision=active,
            as_of_session=plan.request.target_market_session,
        )
        return admission is not None, admission

    def _cancelled(self, plan: WorkspaceDataUpdatePlan) -> StageExecutionResult:
        """The safe checkpoint honoured the Task's cancel; say so on the cycle too.

        The Task lifecycle stays the authority for the cancellation (the runner
        applies it from this result); the maintenance cycle the Task was running
        records the same fact, so no readback presents it as active work while
        the listing progress it made stays with its maintenance operation for
        the next plan. A cycle that never started, or already completed, is
        left as it is.
        """

        try:
            cycle = self._cycle(plan)
        except ValueError:
            return StageExecutionResult(StageDisposition.CANCELLED)
        if cycle.status not in {
            MaintenanceStatus.COMPLETED,
            MaintenanceStatus.NOOP,
            MaintenanceStatus.CANCELLED,
        }:
            self._registry().cancel(cycle.cycle_id, observed_at=self.clock())
        return StageExecutionResult(StageDisposition.CANCELLED)

    def _stopped_changes(
        self, state: WorkspaceInputStatus, tasks: Iterable[TaskRecord]
    ) -> Iterator[tuple[TaskRecord, WorkspaceDataUpdatePlan]]:
        """Each stopped membership change among these Tasks that still owes its Panel."""
        for task in tasks:
            if task.lifecycle is TaskLifecycle.BLOCKED:
                if task.task_kind != self.task_kind:
                    continue  # a research update resumes by its own run
                plan = self._plan_of(task, require_current=False)
                if self._partial_transition(task, plan, state):
                    yield task, plan

    def _supplemented(
        self, audit: WorkspaceDataUpdatePlan
    ) -> tuple[TaskRecord, WorkspaceDataUpdatePlan] | None:
        """The membership change an audit plan's confirmation was admitted onto, if any."""
        registry = self._registry()
        for task in reversed(self.session.task_control_registry.tasks()):
            if task.task_kind != self.task_kind or task.lifecycle in {
                TaskLifecycle.SUCCEEDED,
                TaskLifecycle.CANCELLED,
            }:
                continue
            plan = self._plan_of(task, require_current=False)
            if (
                (plan.change is not None and plan.change.action == "UNIVERSE")
                or self._recheck_working_revision(task, plan) is not None
            ) and audit.content_hash in registry.admitted_audit_plans(self._cycle_id(plan)):
                return task, plan
        return None

    def _cycle_id(self, plan: WorkspaceDataUpdatePlan) -> str:
        execution = self.changes.execution(plan) if plan.change is not None else None
        request = plan.request if execution is None else execution.request
        return str(canonical_hash(["workspace-maintenance", request.request_hash]))

    def _binds(self, plan: WorkspaceDataUpdatePlan) -> Sequence[WorkingManifestBind]:
        """The lists that this plan's own cycle made active; none where nothing names its cycle."""
        try:
            cycle = self._cycle_id(plan)
        except ValueError:
            return ()
        return cast(Sequence[WorkingManifestBind], self._registry().working_binds(cycle))

    def _cycle(self, plan: WorkspaceDataUpdatePlan):  # type: ignore[no-untyped-def]
        return self._registry().cycle(self._cycle_id(plan))

    def retry_after(self, plan: WorkspaceDataUpdatePlan) -> datetime | None:
        """When a deferred update of this plan may run again, as its cycle records it.

        Args:
            plan: The data update plan a deferred Task ran, its own or a research update's.

        Returns:
            The provider's retry time, or None where nothing names one.
        """

        market = MarketDataRepository(self.session.workspace)
        state = market.readiness.load(plan.binding.market_profile_id)
        if (
            plan.change is not None
            and plan.change.action == "UNIVERSE"
            and state is not None
            and state.status == "ONBOARDING_IN_PROGRESS"
        ):
            onboarding = self._readiness(market).resume_onboarding()
            deferred = market.current_hydration_deferred(onboarding.runner.onboarding_id)
            return None if deferred is None else deferred.retry_after_at
        execution = self.changes.execution(plan) if plan.change is not None else None
        return DuckDbWorkspaceMaintenanceRegistry.read_update_retry_after(
            market.database.path,
            plan.request.request_hash if execution is None else execution.request.request_hash,
        )

    def compatibility(self, task: TaskRecord) -> TaskExecutionCompatibility:
        """Bind exact maintenance schema, workflow, Data policy and execution identity.

        Args:
            task: Exact retained maintenance task.

        Returns:
            Deterministic execution compatibility declaration.
        """
        plan = self._plan_of(task)
        return TaskExecutionCompatibility.create(
            task_contract_hash=canonical_hash(schema_structure(WorkspaceDataUpdatePlan)),
            workflow_definition_hash=task.plan.workflow_definition_hash,
            input_schema_id=task.input.input_schema_id,
            domain_policy_hash=plan.binding.content_hash,
            framework_identity_hash=self.session.execution_identity(
                canonical_hash({"workflow": _STAGES})
            ),
        )

    def _completion(self, plan: WorkspaceDataUpdatePlan):  # type: ignore[no-untyped-def]

        from ...data_platform.maintenance.reconciliation import (  # lazy: not at start
            capture_verified_maintenance_completion,
        )

        market = MarketDataRepository(self.session.workspace)
        snapshot = PanelStateRepository(
            market.database, market_data=market
        ).feature_panel_snapshot_for_active(plan.binding.market_profile_id)
        if snapshot is None:
            raise ValueError(_MEMBERSHIP_REVIEW)
        if plan.change is None and snapshot["manifest_revision"] != plan.before.manifest_revision:
            # A revision admitting the same listings is governance, not a membership change: the
            # plan stops for review only when the Panel's members at its as-of session differ
            # from those it was made against.
            resolver = ArtifactResolver(self.session.workspace / "artifacts")
            panel = resolver.load_feature_panel_manifest(str(snapshot["manifest_uri"]))
            admitted = panel_as_of_listing_identity(panel)[0]
            if plan.before.listing_set_hash is None or admitted != plan.before.listing_set_hash:
                raise ValueError(_MEMBERSHIP_REVIEW)
        return capture_verified_maintenance_completion(
            cycle=self._cycle(plan), panel_snapshot=snapshot
        )

    def _verified_completion(self, plan: WorkspaceDataUpdatePlan) -> str:
        if plan.binding.market_profile_id not in MARKETS:
            return str(self._completion(plan).completion_hash)
        cycle = self._cycle(plan)
        current = read_workspace_inputs(self.session.workspace, plan.binding)
        if current.manifest_revision != plan.before.manifest_revision:
            raise ValueError(_MEMBERSHIP_REVIEW)
        if (
            cycle.status is not MaintenanceStatus.COMPLETED
            or current.strategy_feature_hash not in cycle.effect_receipts
            or not self._bound_covers(
                current.strategy_feature_through, plan.request.target_market_session
            )
        ):
            raise ValueError("workspace_data_update.evidence_invalid")
        return str(integrity_blake3_canonical([cycle.cycle_id, cycle.effect_receipts]))

    def execute_stage(
        self, *, task: TaskRecord, execution: TaskExecution, work_item: WorkItemDefinition
    ) -> StageExecutionResult:
        """Execute exact maintenance work with task-bound cancellation and telemetry.

        Args:
            task: Exact admitted maintenance task.
            execution: Current execution declaration.
            work_item: Exact installed workflow stage.

        Returns:
            Deterministic step result for the task's sealed maintenance plan.
        """
        return self.execute_step(
            self._plan_of(task),
            work_item.stage_id,
            cancelled=lambda: (
                self.session.task_control_registry.task(task.task_id).lifecycle
                is TaskLifecycle.CANCEL_REQUESTED
            ),
            bound_to=(task, execution),
        )

    def execute_step(
        self,
        plan: WorkspaceDataUpdatePlan,
        stage: str,
        *,
        cancelled: Callable[[], bool],
        bound_to: tuple[TaskRecord, TaskExecution] | None = None,
        decision_task: UUID | None = None,
    ) -> StageExecutionResult:
        """Share maintenance; keep telemetry and rule decisions on their exact owning Task."""
        self._require_plan(plan)
        rule_task = decision_task or (bound_to[0].task_id if bound_to else None)
        # Read before the step holds the workspace: a scheduled day's owner answers behind a lock.
        diagnose = (
            self.data_rule(rule_task)
            if self.data_rule and rule_task and stage == _STAGES[1]
            else None
        )
        scope = (
            nullcontext()
            if stage == _STAGES[0]
            else WorkspaceDatabase(self.session.workspace).retain(read_only=False)
        )
        # one market data update per writing step: its reads take the workspace, its buffer, and
        # the Host publishes what it wrote once, through the step's retained instance, at its end
        update = (
            nullcontext()
            if stage == _STAGES[0]
            else MarketDataRepository(self.session.workspace).writing()
        )
        with scope, update:
            try:
                return self._step(plan, stage, cancelled, bound_to, diagnose, rule_task)
            except WorkbookRefused as error:
                return StageExecutionResult(
                    StageDisposition.BLOCKED,
                    failure_code=error.failure.code,
                    failure_cause=StageFailureCause.from_facts(
                        {
                            "exception_type": type(error).__name__,
                            "step": stage,
                            "detail": error.failure.message,
                        }
                    ),
                )

    def _step(
        self,
        plan: WorkspaceDataUpdatePlan,
        stage: str,
        cancelled: Callable[[], bool],
        bound_to: tuple[TaskRecord, TaskExecution] | None,
        diagnose: Any,
        owner: UUID | None,
    ) -> StageExecutionResult:

        from ..research_authoring.feature_activations import (  # lazy: not at start
            workspace_feature_catalog,
        )

        if stage == _STAGES[0]:
            # The last update's backup, if it failed, is taken first; one that waits goes after.
            if settle_automatic_backup(
                self.session.workspace, clock=self.clock, gate=self.session.mutation_gate
            ):
                return StageExecutionResult(
                    StageDisposition.BLOCKED, failure_code="workspace_data_update.archive_failed"
                )
            if (
                read_workspace_inputs(
                    self.session.workspace, plan.binding, allow_transition=plan.change is not None
                )
                != plan.before
            ):  # another update moved the data while this one waited: running it again never helps
                return StageExecutionResult(
                    StageDisposition.BLOCKED, failure_code="workspace_data_update.stale_plan"
                )
            content = plan.content_hash
        elif stage == _STAGES[1]:
            if self.network_work(plan) and not self._source_access_admitted():
                return StageExecutionResult(
                    StageDisposition.BLOCKED,
                    failure_code="workspace_data_update.source_access_not_admitted",
                )
            market = MarketDataRepository(self.session.workspace)
            readiness = market.readiness.load(plan.binding.market_profile_id)
            assert readiness is not None and readiness.active_manifest_id is not None
            manifest = market.load_universe_manifest(readiness.active_manifest_id)
            provider = self.provider
            if plan.change is not None and plan.change.action == "UNIVERSE":
                gate = self._readiness(market)
                state = gate.assess(observed_at=self.clock())
                change, own = plan.change, plan.change.taken_under is not None
                if own:  # handed over once, on the road a person's approval takes it
                    state = (
                        gate.take_index_change(str(change.transition_id), observed_at=self.clock())
                        or state
                    )
                pending = state.status.value == "MANIFEST_UPDATE_PENDING"
                if pending and (
                    state.proposal is None or state.proposal.transition_id != change.transition_id
                ):
                    raise ValueError("workspace_data_update.transition_changed")
                if pending or (own and state.status.value != "ONBOARDING_IN_PROGRESS"):
                    # The list planned waits now, or this update took it before it was stopped. A
                    # yes that ended since, or an index read otherwise, leaves neither.
                    row = market.readiness.load(plan.binding.market_profile_id)
                    document = row and (
                        row.pending_candidate_manifest_document
                        if pending
                        else row.active_candidate_manifest_document
                    )
                    if document is None or (
                        canonical_hash(document) != change.candidate_document_hash
                    ):
                        raise ValueError("workspace_data_update.transition_changed")
                if pending:
                    task = next(
                        t
                        for t in self.session.task_control_registry.tasks()
                        if t.input == _task_contract(plan)[0]
                    )
                    onboarding = gate.start_approved_onboarding(
                        WorkspaceReadinessConsent(
                            consent_id=uuid5(NAMESPACE_URL, plan.content_hash),
                            market_profile_id=plan.binding.market_profile_id,
                            action=WorkspaceConsentAction.REFRESH_MANIFEST,
                            approved_at=task.admitted_at,
                            taken_under=change.taken_under,
                        )
                    )
                elif state.status.value == "ONBOARDING_IN_PROGRESS":
                    onboarding = gate.resume_onboarding()
                else:
                    onboarding = None
                if onboarding is not None:
                    # New members hydrate a chunk per run, as in first use; a cancel is honoured at
                    # the chunk boundary and each listing commits alone.
                    outcome = None
                    while (
                        outcome is None or outcome.status is CurrentUniverseOnboardingStatus.RUNNING
                    ):
                        if cancelled():
                            return self._cancelled(plan)
                        outcome = onboarding.runner.run(
                            observed_at=self.clock(),
                            work_budget=onboarding.runner.hydration_chunk_size,
                        )
                    if outcome.status is not CurrentUniverseOnboardingStatus.COMPLETED:
                        return StageExecutionResult(
                            StageDisposition.DEFERRED
                            if outcome.status is CurrentUniverseOnboardingStatus.DEFERRED
                            else StageDisposition.BLOCKED,
                            failure_code=outcome.failure_code
                            or "workspace_data_update.onboarding_incomplete",
                        )
                    gate.complete_onboarding(onboarding, outcome, observed_at=self.clock())
                transition = market.manifest_transition(str(plan.change.transition_id))
                readiness = market.readiness.load(plan.binding.market_profile_id)
                assert readiness is not None and readiness.active_manifest_id is not None
                accepted, adoption = self._accepts(
                    plan, transition, readiness.active_manifest_revision
                )
                if (
                    transition.activated_at is None
                    or transition.prior_manifest_revision != plan.before.manifest_revision
                    or not accepted
                ):
                    raise ValueError("workspace_data_update.transition_not_verified")
                self._note_taken(plan, change)
                if adoption is not None:
                    self._registry().record_working_manifest(
                        self._cycle_id(plan),
                        manifest_revision=readiness.active_manifest_revision,
                        authority=f"adopted:{adoption}",
                        observed_at=self.clock(),
                    )
                manifest = market.load_universe_manifest(readiness.active_manifest_id)
            execution = (
                self.changes.capture_execution(plan, manifest.revision_sha256)
                if plan.change is not None
                else None
            )
            request = plan.request if execution is None else execution.request
            venue = MARKETS.get(plan.binding.market_profile_id)
            if venue is not None and venue.listing_terms is not None:
                keep_workspace_hkex_terms(
                    self.session.workspace,
                    self.manifest.workspace_id,
                    {one.provider_symbol: one.listing_id for one in manifest.listings},
                    session=request.target_market_session,
                    observed_at=self.clock(),
                )
            if venue is None:
                resolver = ArtifactResolver(self.session.workspace / "artifacts")
                panel_hash = plan.before.panel_hash
                if (
                    panel_hash is None
                    or resolver.find_feature_panel_semantic_index(panel_snapshot_hash=panel_hash)
                    is None
                ):
                    raise ValueError("workspace_data_update.panel_semantic_index_missing")
            require_storage_capacity(self.session.workspace, additional_bytes=0)
            formation_failure = self.changes.maintain_formation(
                plan=plan, provider=provider, observed_at=self.clock(), cancelled=cancelled
            )
            if (
                formation_failure is not None
                and formation_failure[0] == "workspace_data_update.formation_cancelled"
            ):
                return self._cancelled(plan)
            if formation_failure is not None:
                return StageExecutionResult(
                    StageDisposition.BLOCKED,
                    failure_code=formation_failure[0],
                    failure_cause=StageFailureCause.from_facts(formation_failure[1]),
                )
            runtime = WorkspaceRuntime.create(
                workspace=self.session.workspace,
                manifest=manifest,
                provider=provider,
                artifact_root=self.session.workspace / "artifacts",
                max_live_symbols=1000,
                feature_catalog=workspace_feature_catalog(self.session.workspace, of=venue),
                application_controls=self.session,
            )
            try:
                if bound_to is not None:
                    runtime.feature_foundation.progress_sink = self.telemetry.bound_progress_sink(
                        *bound_to, stage, runtime.progress_publisher
                    )
                gate = self._readiness(runtime.market_data, of=venue)
                runtime.maintenance_registry = runtime.maintenance_registry.owned_by(owner)
                coordinator = runtime.maintenance_coordinator(
                    readiness_gate=gate,
                    clock=self.clock,
                    recorded_data_confirmation=self.recorded_data_confirmation,
                    diagnose=diagnose,
                )
                outcome = None
                while outcome is None or outcome.status is MaintenanceStatus.RUNNING:
                    if cancelled():
                        return self._cancelled(plan)
                    require_storage_capacity(
                        self.session.workspace,
                        additional_bytes=0,
                    )
                    outcome = coordinator.run(
                        request,
                        observed_at=self.clock(),
                        maintenance_work_budget=None
                        if fetches_locally(coordinator.provider)
                        else _MAINTENANCE_CYCLE_LISTINGS,
                    )
                if outcome.status not in {MaintenanceStatus.COMPLETED, MaintenanceStatus.NOOP}:
                    return StageExecutionResult(
                        StageDisposition.DEFERRED
                        if outcome.status is MaintenanceStatus.DEFERRED
                        else StageDisposition.BLOCKED,
                        failure_code=outcome.failure_code
                        or "workspace_data_update.review_required",
                        failure_cause=StageFailureCause.from_facts(outcome.failure_cause),
                    )
                try:
                    content = self._verified_completion(plan)
                except ValueError as error:
                    if str(error) != _MEMBERSHIP_REVIEW:
                        raise
                    # The cycle activated a quality-derived child membership the plan did not
                    # declare: applied, the Task stops by name for a plan on the new membership.
                    return StageExecutionResult(
                        StageDisposition.BLOCKED,
                        failure_code=public_failure(error, "workspace_data_update.blocked"),
                    )
                try:
                    self.changes.maintain_valuation(
                        plan=plan, provider=provider, observed_at=self.clock(), cancelled=cancelled
                    )
                    self._bring_names_apart(plan.request.target_market_session, provider)
                except ValueError as error:
                    if str(error) == "workspace_data_update.valuation_cancelled":
                        return self._cancelled(plan)
                    if str(error) not in {
                        "data.full_history_audit_approval_required",
                        "workspace_data_update.held_valuation_unavailable",
                    }:
                        raise
                    return StageExecutionResult(
                        StageDisposition.BLOCKED,
                        failure_code=public_failure(error, "workspace_data_update.blocked"),
                    )
            finally:
                runtime.close()
        elif stage == _STAGES[2]:
            receipt = self._receipt(plan.content_hash)
            if receipt is None:
                try:
                    self._verified_completion(plan)
                except ValueError as error:
                    if str(error) != _MEMBERSHIP_REVIEW:
                        raise
                    return StageExecutionResult(
                        StageDisposition.BLOCKED,
                        failure_code=public_failure(error, "workspace_data_update.blocked"),
                    )
                after = read_workspace_inputs(self.session.workspace, plan.binding)
                if after.foundation_hash != plan.before.foundation_hash:
                    raise ValueError("workspace_data_update.foundation_changed")
                cycle = self._cycle(plan)
                receipt = WorkspaceDataUpdateReceipt.seal(
                    plan_hash=plan.content_hash,
                    maintenance_request_hash=cycle.request.request_hash,
                    cycle_id=cycle.cycle_id,
                    target_session=plan.request.target_market_session,
                    completed_at=self.clock(),
                    before=plan.before,
                    after=after,
                    effect_receipts=cycle.effect_receipts,
                    transition_receipt_hash=None
                    if plan.change is None
                    else self.changes.capture_execution(plan, after.manifest_revision).content_hash,
                    valuation_receipt_hashes=self.changes.verified_valuation(plan, self.provider),
                    removed_member_tails=self.changes.removed_member_tails(plan),
                )
                self._registry().publish_data_update_receipt(receipt)
                # The backup is archive work: the Host takes it once idle.
                defer_automatic_backup(self.session.workspace, at=self.clock())
            content = receipt.content_hash
        else:
            raise ValueError("workspace_data_update.stage_unknown")
        return StageExecutionResult(
            StageDisposition.READY,
            evidence=(
                TaskEvidence(
                    evidence_kind="workspace_data_update.stage",
                    reference=f"playpen://workspace-data-update/{stage}/{content}",
                    content_hash=content,
                ),
            ),
        )

    def verify_stage(
        self,
        *,
        task: TaskRecord,
        execution: TaskExecution,
        work_item: WorkItemDefinition,
        evidence: tuple[TaskEvidence, ...],
    ) -> tuple[TaskEvidence, ...]:
        """Verify one exact task-bound maintenance stage through its owning verifier.

        Args:
            task: Exact retained task.
            execution: Current execution declaration.
            work_item: Exact installed stage.
            evidence: Declared stage evidence.

        Returns:
            Unchanged verified evidence.
        """
        from .daily_health import record_daily_health  # lazy: after verifying the update receipt

        plan = self._plan_of(task)
        verified = self.verify_step(plan, work_item.stage_id, evidence)
        if work_item.stage_id == _STAGES[-1]:
            record_daily_health(
                self.session.task_control_registry,
                task,
                plan.request.target_market_session,
                self.clock(),
                self.session.workspace,
            )
        return verified

    def verify_step(
        self,
        plan: WorkspaceDataUpdatePlan,
        stage: str,
        evidence: tuple[TaskEvidence, ...],
        *,
        require_current: bool = True,
    ) -> tuple[TaskEvidence, ...]:
        """Require exact plan, completed valuation or maintenance receipt evidence.

        Args:
            plan: Exact retained maintenance plan.
            stage: Installed stage identifier.
            evidence: Exact declared stage evidence tuple.
            require_current: Whether to require installed plan bindings during verification.

        Returns:
            Unchanged evidence after stage-specific content and valuation checks.

        Raises:
            ValueError: Plan/stage, completion, receipt or exact evidence is invalid.
        """
        if require_current:
            self._require_plan(plan)
        if stage == _STAGES[0]:
            content = plan.content_hash
        elif stage == _STAGES[1]:
            content = self._verified_completion(plan)
            self.changes.verified_valuation(plan, self.provider)
        elif stage == _STAGES[2]:
            receipt = self._receipt(plan.content_hash)
            if receipt is None:
                raise ValueError("workspace_data_update.receipt_absent")
            content = receipt.content_hash
        else:
            raise ValueError("workspace_data_update.stage_unknown")
        expected = (
            TaskEvidence(
                evidence_kind="workspace_data_update.stage",
                reference=f"playpen://workspace-data-update/{stage}/{content}",
                content_hash=content,
            ),
        )
        if evidence != expected:
            raise ValueError("workspace_data_update.evidence_invalid")
        return evidence


@dataclass
class WorkspaceDataUpdateCommand:
    """Dispatch one explicit admitted workspace maintenance plan."""

    application: WorkspaceDataUpdateApplication
    plan: WorkspaceDataUpdatePlan | None = None
    command_kind: str = DATA_UPDATE_TASK_KIND

    def admit(self) -> CommandAdmission:
        """Require an exact maintenance plan before deterministic task admission.

        Returns:
            Task admission from the maintenance owner.

        Raises:
            ValueError: Exact plan is absent or its declared admission checks refuse.
        """
        if self.plan is None:
            raise ValueError("workspace_data_update.plan_required")
        return self.application.admit(self.plan)

    def execute(self, task_id: UUID, *, expected_task_hash: str | None = None) -> None:
        """Execute one exact task admitted for workspace maintenance.

        Args:
            task_id: Exact retained task.
            expected_task_hash: Optional optimistic task identity.
        """
        self.application.execute(task_id, expected_task_hash=expected_task_hash)
