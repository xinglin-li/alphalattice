"""Offline acceptance for stable daily maintenance contracts."""

from __future__ import annotations

import json
import math
import os
from concurrent.futures import ALL_COMPLETED
from concurrent.futures import wait as futures_wait
from contextlib import closing, nullcontext
from dataclasses import asdict, replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from threading import Barrier, Event, Thread, get_ident
from time import monotonic
from types import MethodType, SimpleNamespace
from typing import Any, cast
from unittest.mock import Mock
from uuid import uuid4

import pyarrow as pa
import pytest

from alphalattice.capabilities.domain_contracts.bounded_memo import open_stage_digests
from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.capabilities.domain_contracts.source_identity import open_source_role_acquisition
from alphalattice.capabilities.domain_contracts.spans import collect, readout
from alphalattice.control.data_platform.maintenance.contracts import (
    ActionAuditChainReceipt,
    ActionAuditScope,
    ListingMarketDataChange,
    MaintenancePhase,
    MaintenanceStatus,
    MaintenanceTrigger,
    MarketDataChangeSet,
    WorkspaceMaintenanceRequest,
)
from alphalattice.control.data_platform.maintenance.coordinator import (
    WorkspaceMaintenanceCoordinator,
    routine_adjusted_append_scale,
)
from alphalattice.control.data_platform.maintenance.invalidation import (
    FeatureInvalidationTopology,
)
from alphalattice.control.data_platform.maintenance.registry import (
    DuckDbWorkspaceMaintenanceRegistry,
)
from alphalattice.control.data_platform.readiness import (
    WorkspaceReadinessDecision,
    WorkspaceReadinessStatus,
)
from alphalattice.control.product_host.composition.portfolio_research_operations import (
    PortfolioResearchOperations,
)
from alphalattice.control.product_host.composition.task_supervision import TaskSupervisor
from alphalattice.control.product_host.data_preparation.application import (
    TASK_KIND as PREPARATION_TASK_KIND,
)
from alphalattice.control.product_host.maintenance import (
    MaintenanceBackgroundHost,
    MaintenanceWakeController,
)
from alphalattice.control.task_control.contracts import TaskLifecycle
from alphalattice.control.workspace_runtime.database import (
    WorkspaceConnection,
    open_workspace_database,
)
from alphalattice.control.workspace_runtime.mutation_gate import WorkspaceMutationGate
from alphalattice.control.workspace_runtime.writer_lease import WorkspaceWriterLease
from alphalattice.foundation.feature_engine.catalog.contracts import (
    FeatureCatalog,
    desktop_core_feature_bundle,
)
from alphalattice.foundation.feature_engine.inputs.contracts import (
    FeatureCandidateRecheck,
    MaterializedFeatureQualification,
)
from alphalattice.foundation.feature_engine.inputs.gateway import (
    FeatureInputGateway,
    FeatureInputGovernanceService,
)
from alphalattice.foundation.feature_engine.publication.current_storage import (
    canonical_cutoff_set,
)
from alphalattice.foundation.feature_engine.storage import repositories
from alphalattice.foundation.feature_engine.storage.repositories import (
    FeatureStateRepository,
    PanelStateRepository,
)
from alphalattice.foundation.market_data_ops.runtime import universe_maintenance
from alphalattice.foundation.market_data_ops.runtime.diagnostics import (
    audit_bounded_restatements,
)
from alphalattice.foundation.market_data_ops.runtime.universe_maintenance import (
    CurrentUniverseMaintenance,
    CurrentUniverseMaintenanceStatus,
    chunk_apply_at,
    current_universe_maintenance_id,
)
from alphalattice.foundation.market_data_ops.runtime.universe_onboarding import (
    CurrentUniverseOnboardingOutcome,
    CurrentUniverseOnboardingStatus,
)
from alphalattice.foundation.market_data_ops.sources.contracts import (
    CandidateDataRecheck,
    CorporateActionEvent,
    ProviderAdjustedClosePoint,
    RawDailyBar,
)
from alphalattice.foundation.market_data_ops.sources.manifest import (
    ManifestListing,
    UniverseManifest,
    build_quality_filtered_research_manifest,
)
from alphalattice.foundation.market_data_ops.sources.providers import (
    HydrationEvidence,
    ProviderFetchError,
)
from alphalattice.foundation.market_data_ops.sources.sanitization import (
    sanitize_payload,
)
from alphalattice.foundation.market_data_ops.storage import market_snapshots
from alphalattice.foundation.market_data_ops.storage.duckdb import (
    ActionAuditScopeInsufficient,
    FeatureSourceDelta,
    MarketDataRepository,
    ProviderAdjustedSeriesRevision,
)
from alphalattice.kernel.clock import utc_now
from alphalattice.kernel.execution import (
    EVENTS,
    EventDeadline,
    Events,
    ExecutionStopped,
    Timers,
    execution_port,
)
from tests._support.identity_fixtures import fixture_digest
from tests._support.stepped_clocks import stepped_walls, writer_wall
from tests.workspace_maintenance.acquisition_manifest import (
    NOW,
    acquisition_manifest,
    stored_actions,
)
from tests.workspace_maintenance.audit_workspace import (
    audit_one,
    full_action_audit_anchor,
    seed_action_audit_rows,
)
from tests.workspace_maintenance.bounded_provider_support import RecordingBoundedProvider
from tests.workspace_maintenance.data_update_support import (
    maintenance_workspace as _maintenance_workspace,
)

PLAYPEN_ROOT = Path(__file__).resolve().parents[3]


def _request(
    *, cutoff: datetime = NOW, profile: str = "us-current-index-research"
) -> WorkspaceMaintenanceRequest:
    return WorkspaceMaintenanceRequest.create(
        market_profile_id=profile,
        target_market_session=date(2026, 7, 31),
        knowledge_cutoff_at=cutoff,
        trigger=MaintenanceTrigger.STARTUP,
        membership_revision=fixture_digest("membership"),
        data_policy_hash=fixture_digest("data-policy"),
        feature_policy_hash=fixture_digest("feature-policy"),
    )


def test_a_sealed_request_changes_with_its_candidate_scopes_kept() -> None:
    """regression: a research update rebuilt the data update's request through
    `asdict`, which turned its recheck scopes into dicts its seal could not read, so no
    update planned while a recheck was due; the request's owner changes it, scopes kept."""

    feature = FeatureCandidateRecheck(
        parent_manifest_revision=fixture_digest("feature-parent"), listing_ids=("L1", "L2")
    )
    data = CandidateDataRecheck(
        prior_onboarding_id=fixture_digest("onboarding"),
        candidate_manifest_hash=fixture_digest("candidate-manifest"),
        qualified_parent_revision=fixture_digest("data-parent"),
        listing_ids=("L3",),
        history_start=date(2016, 9, 12),
    )
    request = _request().with_changes(candidate_recheck=feature, candidate_data_recheck=data)
    assert request.with_changes() == request
    moved = request.with_changes(target_market_session=date(2026, 7, 30))
    assert (moved.candidate_recheck, moved.candidate_data_recheck) == (feature, data)
    assert moved.request_hash != request.request_hash
    assert moved == WorkspaceMaintenanceRequest.create(
        market_profile_id="us-current-index-research",
        target_market_session=date(2026, 7, 30),
        knowledge_cutoff_at=NOW,
        trigger=MaintenanceTrigger.STARTUP,
        membership_revision=fixture_digest("membership"),
        data_policy_hash=fixture_digest("data-policy"),
        feature_policy_hash=fixture_digest("feature-policy"),
        candidate_recheck=feature,
        candidate_data_recheck=data,
    )


def test_dogfood_provider_allows_only_explicit_listing_scoped_history(tmp_path: Path) -> None:
    provider = RecordingBoundedProvider(
        tmp_path / "cache",
        earliest_allowed=date(2026, 6, 19),
        target=date(2026, 8, 3),
        bounded_subject_starts={"SPY": date(2026, 6, 16)},
        authorized_full_history_starts={"listing-aapl": date(2016, 8, 1)},
    )

    _started, scope = provider._record(
        kind="hydration",
        subject="AAPL",
        listing_id="listing-aapl",
        start=date(2016, 8, 1),
        end=date(2017, 7, 31),
    )
    assert scope == "LISTING_FULL_HISTORY"
    _started, scope = provider._record(
        kind="hydration",
        subject="SPY",
        listing_id="spy-reference",
        start=date(2026, 6, 16),
        end=date(2026, 8, 3),
    )
    assert scope == "ROLLING_BOUND"

    with pytest.raises(RuntimeError, match="BOUNDED_PROVIDER_PLAN_VIOLATION"):
        provider._record(
            kind="hydration",
            subject="MSFT",
            listing_id="listing-msft",
            start=date(2016, 8, 1),
            end=date(2017, 7, 31),
        )
    with pytest.raises(RuntimeError, match="BOUNDED_PROVIDER_PLAN_VIOLATION"):
        provider._record(
            kind="hydration",
            subject="AAPL",
            listing_id="listing-aapl",
            start=date(2016, 7, 31),
            end=date(2017, 7, 31),
        )
    with pytest.raises(RuntimeError, match="BOUNDED_PROVIDER_PLAN_VIOLATION"):
        provider._record(
            kind="daily",
            subject="AAPL",
            start=date(2016, 8, 1),
            end=date(2017, 7, 31),
        )


def test_membership_identity_is_stable_while_temporal_admission_changes() -> None:
    acquisition = acquisition_manifest()
    listing_ids = tuple(item.listing_id for item in acquisition.listings)
    first = build_quality_filtered_research_manifest(
        acquisition,
        eligible_listing_ids=listing_ids,
        quality_admission_hash="1" * 64,
    )
    second = build_quality_filtered_research_manifest(
        acquisition,
        eligible_listing_ids=listing_ids,
        quality_admission_hash="2" * 64,
    )
    reduced = build_quality_filtered_research_manifest(
        acquisition,
        eligible_listing_ids=("listing-aapl",),
        quality_admission_hash="3" * 64,
    )
    assert first.revision_sha256 == second.revision_sha256
    assert first.membership_fingerprint == acquisition.membership_fingerprint
    assert reduced.revision_sha256 != first.revision_sha256
    assert _request().request_hash != _request(cutoff=NOW + timedelta(minutes=1)).request_hash


def test_action_audit_receipts_chain_rolling_windows_to_full_anchor(tmp_path: Path) -> None:
    """Control: Action audit receipts chain rolling windows to full anchor, recorded together in
    one transaction that a refused link leaves empty."""
    full = full_action_audit_anchor(observed_at=NOW)
    rolling = ActionAuditChainReceipt.create(
        listing_id=full.listing_id,
        provider=full.provider,
        audit_scope=ActionAuditScope.ROLLING,
        previous_receipt_hash=full.receipt_hash,
        full_anchor_receipt_hash=full.full_anchor_receipt_hash,
        history_start=date(2026, 6, 17),
        history_end=date(2026, 8, 3),
        covered_through_session=date(2026, 8, 3),
        window_action_hash="f" * 64,
        action_set_hash="a" * 64,
        raw_evidence_hash="1" * 64,
        mapping_revision="c" * 64,
        data_policy_hash="d" * 64,
        provider_receipt_hash="2" * 64,
        observed_at=NOW + timedelta(days=1),
    )
    assert rolling.previous_receipt_hash == full.receipt_hash
    assert rolling.full_anchor_receipt_hash == full.full_anchor_receipt_hash
    with pytest.raises(ValueError, match="requires a full-history anchor"):
        ActionAuditChainReceipt.create(
            listing_id=full.listing_id,
            provider=full.provider,
            audit_scope=ActionAuditScope.ROLLING,
            previous_receipt_hash=full.receipt_hash,
            full_anchor_receipt_hash=None,
            history_start=rolling.history_start,
            history_end=rolling.history_end,
            covered_through_session=rolling.covered_through_session,
            window_action_hash=rolling.window_action_hash,
            action_set_hash=rolling.action_set_hash,
            raw_evidence_hash=rolling.raw_evidence_hash,
            mapping_revision=rolling.mapping_revision,
            data_policy_hash=rolling.data_policy_hash,
            provider_receipt_hash=rolling.provider_receipt_hash,
            observed_at=rolling.observed_at,
        )
    linked = {
        name: getattr(rolling, name)
        for name in vars(rolling)
        if name not in {"receipt_hash", "previous_receipt_hash", "observed_at"}
    }
    after_rolling = ActionAuditChainReceipt.create(
        **linked, previous_receipt_hash=rolling.receipt_hash, observed_at=NOW + timedelta(days=2)
    )
    registry = DuckDbWorkspaceMaintenanceRegistry(
        tmp_path / "market-data.duckdb", gate=WorkspaceMutationGate()
    )
    with pytest.raises(ValueError, match="missing predecessor"):
        registry.record_action_audits((full, after_rolling))
    assert registry.latest_action_audit(full.listing_id, full.provider) is None
    assert registry.record_action_audits((full, rolling)) == (True, True)
    assert registry.latest_action_audit(full.listing_id, full.provider) == rolling
    assert registry.action_audits((full.listing_id,), full.provider) == (rolling, full)
    anchors = tuple(
        ActionAuditChainReceipt.create(
            **{
                name: getattr(full, name)
                for name in vars(full)
                if name not in {"receipt_hash", "listing_id", "observed_at"}
            },
            listing_id=f"listing-{n:02d}",
            observed_at=NOW,
        )
        for n in range(40)  # past the one-statement VALUES set: the Arrow-backed insert
    )
    assert registry.record_action_audits((*anchors, full)) == (True,) * 40 + (False,)
    newest = registry.latest_action_audits(
        (full.listing_id, *(anchor.listing_id for anchor in anchors)), full.provider
    )
    assert newest == {full.listing_id: rolling} | {a.listing_id: a for a in anchors}


def test_an_action_audit_receipt_changed_in_place_is_refused_when_read(tmp_path: Path) -> None:
    """Control: Action audit receipt changed in place is refused when read."""

    import duckdb

    registry = DuckDbWorkspaceMaintenanceRegistry(
        tmp_path / "market-data.duckdb", gate=WorkspaceMutationGate()
    )
    full = full_action_audit_anchor(observed_at=NOW)
    assert registry.record_action_audit(full)
    replay = full_action_audit_anchor(observed_at=NOW + timedelta(minutes=1))
    assert replay.receipt_hash == full.receipt_hash
    assert not registry.record_action_audit(replay)
    assert registry.latest_action_audit("listing-aapl", "fixture") == full
    with pytest.raises(ValueError, match="receipt hash is invalid"):
        replace(full, covered_through_session=date(2026, 9, 30))
    connection = duckdb.connect(str(tmp_path / "market-data.duckdb"))
    try:
        stored = json.loads(
            connection.execute("SELECT receipt_json FROM action_audit_chain_receipt").fetchone()[0]
        )
        stored["covered_through_session"] = "2026-09-30"
        connection.execute(
            "UPDATE action_audit_chain_receipt SET receipt_json = ?", [json.dumps(stored)]
        )
    finally:
        connection.close()
    with pytest.raises(ValueError, match="receipt hash is invalid"):
        registry.latest_action_audit("listing-aapl", "fixture")
    with pytest.raises(ValueError, match="receipt hash was reused with new content"):
        registry.record_action_audit(replay)


def test_domain_topology_coalesces_changes_without_a_general_dag() -> None:
    change_set = MarketDataChangeSet(
        listing_changes=(
            ListingMarketDataChange(
                "listing-aapl",
                new_session_start=date(2026, 8, 3),
                raw_correction_start=date(2026, 7, 1),
                source_receipt_hashes=(fixture_digest("a"),),
            ),
            ListingMarketDataChange(
                "listing-msft",
                action_correction_start=date(2020, 1, 2),
                source_receipt_hashes=(fixture_digest("b"),),
            ),
        ),
        spy_correction_start=date(2026, 7, 15),
        sector_revision_changed=True,
        membership_additions=("listing-nvda", "listing-nvda"),
        membership_removals=("listing-old",),
        receipt_hashes=(fixture_digest("a"), fixture_digest("b")),
    )
    plan = FeatureInvalidationTopology(FeatureCatalog.load()).plan(
        change_set,
        history_start=date(2016, 1, 4),
        as_of_session=date(2026, 8, 3),
    )
    assert {item.kind for item in plan.invalidations} == {
        "normal_new_session",
        "ohlc_correction",
        "spy_correction",
        "sector_revision_change",
        "manifest_addition",
        "manifest_removal",
    }
    assert plan.ordered_stages[-1] == "active_panel_binding"
    assert plan.market_dependent_factor_ids
    assert len([item for item in plan.invalidations if item.kind == "manifest_addition"]) == 1


def test_registry_is_idempotent_and_persists_transport_degradation(tmp_path: Path) -> None:
    registry = DuckDbWorkspaceMaintenanceRegistry(
        tmp_path / "market-data.duckdb", gate=WorkspaceMutationGate()
    )
    request = _request()
    first = registry.admit(request, observed_at=NOW)
    assert registry.admit(request, observed_at=NOW) == first
    updated = registry.update(
        first.cycle_id,
        phase=MaintenancePhase.MARKET_DATA,
        status=MaintenanceStatus.DEFERRED,
        observed_at=NOW,
        retry_after_at=NOW + timedelta(minutes=5),
        failure_code="data.rate_limited",
        transport_workers=2,
    )
    assert updated.transport_workers == 2
    assert registry.latest_cycle(request.market_profile_id) == updated
    for name, readings in stepped_walls(NOW).items():  # two cycles in one tick or a step back
        with writer_wall(tmp_path / name, readings):
            registry.admit(_request(profile=name), observed_at=utc_now())
            later = _request(profile=name, cutoff=NOW - timedelta(days=1))
            latest = registry.admit(later, observed_at=utc_now())
        assert registry.latest_cycle(name) == latest
    ahead = utc_now() + timedelta(hours=2)  # a cycle committed before the clock stepped back
    registry.admit(_request(profile="earlier-release"), observed_at=ahead)
    store = tmp_path / "market-data.duckdb"  # a checkpoint after the step left it older
    os.utime(store, (store.stat().st_atime, ahead.timestamp() - 3 * 3600))
    with closing(WorkspaceWriterLease.acquire(tmp_path, keep_facts=False)):  # no kept bound yet
        later = _request(profile="earlier-release", cutoff=NOW - timedelta(days=1))
        latest = registry.admit(later, observed_at=utc_now())
    assert registry.latest_cycle("earlier-release") == latest


def test_registry_records_the_maintenance_scope_a_cycle_admitted_once(tmp_path: Path) -> None:
    """Registry records the maintenance scope a cycle admitted once."""

    registry = DuckDbWorkspaceMaintenanceRegistry(
        tmp_path / "market-data.duckdb", gate=WorkspaceMutationGate()
    )
    request = _request()
    cycle = registry.admit(request, observed_at=NOW)
    assert registry.market_data_scope(cycle.cycle_id) is None
    scope = {
        "maintenance_id": "m" * 64,
        "manifest_revision": "b" * 64,
        "as_of_session": "2026-07-31",
    }
    for _ in range(3):
        registry.record_market_data_scope(
            cycle.cycle_id,
            maintenance_id=scope["maintenance_id"],
            manifest_revision=scope["manifest_revision"],
            as_of_session=date(2026, 7, 31),
            observed_at=NOW,
        )
    assert registry.market_data_scope(cycle.cycle_id) == scope
    registry.record_market_data_scope(
        cycle.cycle_id,
        maintenance_id="n" * 64,
        manifest_revision="c" * 64,
        as_of_session=date(2026, 7, 31),
        observed_at=NOW + timedelta(seconds=1),
    )
    assert registry.market_data_scope(cycle.cycle_id)["maintenance_id"] == "n" * 64
    connection = open_workspace_database(registry.database_path, read_only=True)
    try:
        kinds = [
            row[0]
            for row in connection.execute(
                "SELECT kind FROM workspace_maintenance_event WHERE cycle_id = ? ORDER BY sequence",
                [cycle.cycle_id],
            ).fetchall()
        ]
    finally:
        connection.close()
    assert kinds == [
        "workspace_maintenance.admitted",
        "workspace_maintenance.market_data_scope",
        "workspace_maintenance.market_data_scope",
    ]


def test_registry_reconciles_only_stale_orphaned_running_cycles(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    registry = DuckDbWorkspaceMaintenanceRegistry(
        tmp_path / "market-data.duckdb", gate=WorkspaceMutationGate()
    )
    request = _request()
    cycle = registry.admit(request, observed_at=NOW)
    second = registry.admit(_request(cutoff=NOW - timedelta(days=1)), observed_at=NOW)
    other = registry.admit(_request(profile="other-profile"), observed_at=NOW)
    fresh = registry.admit(
        _request(cutoff=NOW + timedelta(seconds=1)), observed_at=NOW + timedelta(seconds=15)
    )

    assert (
        registry.reconcile_stale_running_cycles(
            request.market_profile_id,
            observed_at=NOW + timedelta(seconds=29),
        )
        == ()
    )
    assert registry.cycle(cycle.cycle_id).status is MaintenanceStatus.RUNNING

    statements: list[str] = []
    execute = WorkspaceConnection.execute

    def record(
        connection: WorkspaceConnection, query: str, *args: object, **kwargs: object
    ) -> WorkspaceConnection:
        statements.append(" ".join(query.lower().split()))
        return execute(connection, query, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(WorkspaceConnection, "execute", record)
        assert registry.reconcile_stale_running_cycles(
            request.market_profile_id,
            observed_at=NOW + timedelta(seconds=31),
        ) == tuple(sorted((cycle.cycle_id, second.cycle_id)))
    assert sum(sql.startswith("update workspace_maintenance_cycle") for sql in statements) == 1
    assert sum(sql.startswith("insert into workspace_maintenance_event") for sql in statements) == 1
    assert sum(sql.startswith("select ") and "max(" in sql for sql in statements) == 1
    for prior in (cycle, second):
        reconciled = registry.cycle(prior.cycle_id)
        assert reconciled.status is MaintenanceStatus.BLOCKED
        assert reconciled.failure_code == "workspace_maintenance.worker_lost"
        assert reconciled.updated_at == prior.updated_at
    assert registry.cycle(other.cycle_id) == other
    assert registry.cycle(fresh.cycle_id) == fresh


def test_early_resume_is_rejected_before_any_readiness_or_provider_work(
    tmp_path: Path,
) -> None:
    """Control: Early resume is rejected before any readiness or provider work."""
    registry = DuckDbWorkspaceMaintenanceRegistry(
        tmp_path / "market-data.duckdb", gate=WorkspaceMutationGate()
    )
    request = _request()
    cycle = registry.admit(request, observed_at=NOW)
    registry.update(
        cycle.cycle_id,
        phase=MaintenancePhase.MARKET_DATA,
        status=MaintenanceStatus.DEFERRED,
        observed_at=NOW,
        retry_after_at=NOW + timedelta(minutes=5),
        failure_code="data.rate_limited",
        transport_workers=2,
    )

    class ExplodingReadiness:
        def refresh_sources_if_due(self, **_kwargs):
            raise AssertionError("early resume reached durable readiness")

    manifest, market_data, feature_state, panel_state = _maintenance_workspace(
        tmp_path, eligible_listing_ids=("listing-aapl", "listing-msft")
    )
    coordinator = WorkspaceMaintenanceCoordinator(
        market_data=market_data,
        feature_state=feature_state,
        panel_state=panel_state,
        manifest=manifest,
        provider=SimpleNamespace(name="fixture"),
        mutation_gate=WorkspaceMutationGate(),
        readiness_gate=ExplodingReadiness(),
        feature_foundation=SimpleNamespace(catalog=FeatureCatalog.load()),
        registry=registry,
    )
    outcome = coordinator.run(request, observed_at=NOW + timedelta(minutes=1))
    assert outcome.status is MaintenanceStatus.DEFERRED
    assert outcome.retry_after_at == NOW + timedelta(minutes=5)


def test_candidate_binding_survives_a_reduced_research_manifest(
    tmp_path: Path,
) -> None:
    candidate = build_quality_filtered_research_manifest(
        acquisition_manifest(),
        eligible_listing_ids=("listing-aapl", "listing-msft"),
    )
    reduced = build_quality_filtered_research_manifest(
        candidate,
        eligible_listing_ids=("listing-aapl",),
    )
    market_data = MarketDataRepository(tmp_path / "workspace")
    feature_state = FeatureStateRepository(market_data.database, market_data=market_data)
    PanelStateRepository(market_data.database, market_data=market_data)
    market_data.bootstrap(candidate)
    feature_state.bind_feature_input_candidate(candidate, observed_at=NOW)
    market_data.bootstrap(reduced)

    restored = feature_state.feature_input_candidate(candidate.profile.market_profile_id)
    assert restored is not None
    assert restored.revision_sha256 == candidate.revision_sha256
    assert {item.listing_id for item in restored.listings} == {
        "listing-aapl",
        "listing-msft",
    }


def test_stale_candidate_membership_cannot_bypass_active_quarantine_child(
    tmp_path: Path,
) -> None:
    candidate = build_quality_filtered_research_manifest(
        acquisition_manifest(),
        eligible_listing_ids=("listing-aapl", "listing-msft"),
    )
    active = build_quality_filtered_research_manifest(
        candidate,
        eligible_listing_ids=("listing-aapl",),
    )
    market_data = MarketDataRepository(tmp_path / "workspace")
    feature_state = FeatureStateRepository(market_data.database, market_data=market_data)
    panel_state = PanelStateRepository(market_data.database, market_data=market_data)
    market_data.bootstrap(candidate)
    feature_state.bind_feature_input_candidate(candidate, observed_at=NOW)
    market_data.bootstrap(active)
    mutation_gate = WorkspaceMutationGate()

    def readiness(**kwargs):
        assert kwargs["operation_started_at"] == NOW
        return WorkspaceReadinessDecision(
            WorkspaceReadinessStatus.FEATURE_BUILDING, manifest=active
        )

    coordinator = WorkspaceMaintenanceCoordinator(
        market_data=market_data,
        feature_state=feature_state,
        panel_state=panel_state,
        manifest=active,
        provider=SimpleNamespace(name="fixture"),
        mutation_gate=mutation_gate,
        readiness_gate=SimpleNamespace(refresh_sources_if_due=readiness),
        feature_foundation=SimpleNamespace(catalog=FeatureCatalog.load(), manifest=active),
        registry=DuckDbWorkspaceMaintenanceRegistry(market_data.path, gate=mutation_gate),
    )
    stale_request = WorkspaceMaintenanceRequest.create(
        market_profile_id=active.profile.market_profile_id,
        target_market_session=date(2026, 7, 31),
        knowledge_cutoff_at=None,
        requested_at=NOW,
        trigger=MaintenanceTrigger.STARTUP,
        membership_revision=candidate.revision_sha256,
        data_policy_hash="d" * 64,
        feature_policy_hash="e" * 64,
    )

    outcome = coordinator.run(stale_request, observed_at=NOW)

    assert outcome.status is MaintenanceStatus.BLOCKED
    assert outcome.failure_code == "workspace_maintenance.membership_revision_mismatch"


@pytest.mark.proves("market_data_ops.an_unfinished_download_says_when_it_goes_on")
@pytest.mark.parametrize(
    ("asked", "ends"),
    [
        ("a-recheck", "deferred"),
        ("a-recheck", "blocked"),
        ("a-recheck", "running"),
        ("the-first-download", "deferred"),
        ("the-first-download", "blocked"),
    ],
)
def test_a_download_that_did_not_finish_stops_its_cycle_with_the_time_to_go_on(
    tmp_path: Path, asked: str, ends: str
) -> None:
    """A provider's limit ends the cycle as deferred until its own time, a refusal as blocked, and
    a recheck with work left as running: none of them ends the Daily with an error."""
    manifest, market_data, feature_state, panel_state = _maintenance_workspace(
        tmp_path, eligible_listing_ids=("listing-aapl", "listing-msft")
    )
    later = NOW + timedelta(minutes=5) if ends == "deferred" else None
    code = None if ends == "running" else "data.rate_limited"
    outcome = CurrentUniverseOnboardingOutcome(
        *("onboarding", CurrentUniverseOnboardingStatus(ends), 2, 1, 0, 0, 0),
        failure_code=code,
        retry_after_at=later,
    )
    first = asked == "the-first-download"
    standing = (
        WorkspaceReadinessStatus.ONBOARDING_IN_PROGRESS
        if first
        else WorkspaceReadinessStatus.RESEARCH_READY
    )
    gate = WorkspaceMutationGate()
    coordinator = WorkspaceMaintenanceCoordinator(
        market_data=market_data,
        feature_state=feature_state,
        panel_state=panel_state,
        manifest=manifest,
        provider=SimpleNamespace(name="fixture"),
        mutation_gate=gate,
        readiness_gate=SimpleNamespace(
            refresh_sources_if_due=lambda **_: WorkspaceReadinessDecision(standing),
            resume_onboarding=lambda: SimpleNamespace(
                runner=SimpleNamespace(run=lambda **_: outcome)
            ),
            candidate_data=SimpleNamespace(
                completed_if_unchanged=lambda *_, **__: None,
                advance=lambda *_, **__: (outcome, None),
            ),
        ),
        feature_foundation=SimpleNamespace(catalog=FeatureCatalog.load(), manifest=manifest),
        registry=DuckDbWorkspaceMaintenanceRegistry(market_data.path, gate=gate),
    )
    recheck = CandidateDataRecheck(
        *(fixture_digest(name) for name in ("onboarding", "source", "parent")),
        ("listing-new",),
        date(2026, 7, 31),
    )
    request = _request().with_changes(candidate_data_recheck=None if first else recheck)
    stopped = coordinator.run(request, observed_at=NOW)
    assert (stopped.phase, stopped.status) == (
        MaintenancePhase.MARKET_DATA,
        MaintenanceStatus[ends.upper()],
    )
    assert (stopped.retry_after_at, stopped.failure_code) == (later, code)


def test_cycle_blocked_inside_quality_governance_resumes_it_when_run_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Control: Cycle blocked inside quality governance resumes it when run again."""

    manifest, market_data, feature_state, panel_state = _maintenance_workspace(
        tmp_path, eligible_listing_ids=("listing-aapl", "listing-msft")
    )
    mutation_gate = WorkspaceMutationGate()
    registry = DuckDbWorkspaceMaintenanceRegistry(market_data.path, gate=mutation_gate)
    coordinator = WorkspaceMaintenanceCoordinator(
        market_data=market_data,
        feature_state=feature_state,
        panel_state=panel_state,
        manifest=manifest,
        provider=SimpleNamespace(name="fixture"),
        mutation_gate=mutation_gate,
        readiness_gate=SimpleNamespace(
            refresh_sources_if_due=lambda **_kwargs: WorkspaceReadinessDecision(
                WorkspaceReadinessStatus.RESEARCH_READY, manifest=None
            )
        ),
        feature_foundation=SimpleNamespace(catalog=FeatureCatalog.load(), manifest=manifest),
        registry=registry,
    )
    request = WorkspaceMaintenanceRequest.create(
        market_profile_id=manifest.profile.market_profile_id,
        target_market_session=date(2026, 7, 31),
        knowledge_cutoff_at=NOW,
        trigger=MaintenanceTrigger.STARTUP,
        membership_revision=manifest.revision_sha256,
        data_policy_hash="d" * 64,
        feature_policy_hash="e" * 64,
    )
    seen: list[tuple[MaintenanceStatus, MaintenancePhase, bool]] = []

    def observe_cycle(cycle, request_, now, *, resuming_quality_deferred, **_kwargs):
        seen.append((cycle.status, cycle.phase, resuming_quality_deferred))
        return coordinator._finish(
            cycle.cycle_id,
            phase=cycle.phase,
            status=cycle.status,
            observed_at=now,
            failure_code=cycle.failure_code,
        )

    monkeypatch.setattr(coordinator, "_run_cycle", observe_cycle)
    cycle = registry.admit(request, observed_at=NOW)
    for status, phase, expected in (
        (MaintenanceStatus.BLOCKED, MaintenancePhase.QUALITY, True),
        (MaintenanceStatus.REVIEW_PENDING, MaintenancePhase.QUALITY, True),
        (MaintenanceStatus.BLOCKED, MaintenancePhase.MARKET_DATA, False),
        (MaintenanceStatus.BLOCKED, MaintenancePhase.FEATURE, False),
        (MaintenanceStatus.RUNNING, MaintenancePhase.QUALITY, False),
    ):
        registry.update(
            cycle.cycle_id,
            phase=phase,
            status=status,
            observed_at=NOW,
            failure_code="workspace_maintenance.derived_manifest_evidence_incomplete"
            if status is MaintenanceStatus.BLOCKED
            else None,
        )
        coordinator.run(request, observed_at=NOW + timedelta(minutes=1))
        assert seen[-1] == (status, phase, expected), seen[-1]


def test_snapshot_publication_retries_one_transient_failure(tmp_path: Path) -> None:
    """Control: A transient publish error retries once, then succeeds."""
    manifest, market_data, feature_state, panel_state = _maintenance_workspace(
        tmp_path, eligible_listing_ids=("listing-aapl", "listing-msft")
    )

    class Publisher:
        def __init__(self) -> None:
            self.calls = 0

        def publish(self, **_kwargs):
            self.calls += 1
            if self.calls == 1:
                raise OSError("fixture transient publication failure")
            return "published"

    publisher = Publisher()
    mutation_gate = WorkspaceMutationGate()
    coordinator = WorkspaceMaintenanceCoordinator(
        market_data=market_data,
        feature_state=feature_state,
        panel_state=panel_state,
        manifest=manifest,
        provider=SimpleNamespace(name="fixture"),
        mutation_gate=mutation_gate,
        readiness_gate=SimpleNamespace(),
        feature_foundation=SimpleNamespace(catalog=FeatureCatalog.load()),
        registry=DuckDbWorkspaceMaintenanceRegistry(market_data.path, gate=mutation_gate),
        snapshot_publisher=publisher,
    )
    result = coordinator._publish_snapshot_with_bounded_retry(
        history_start=date(2016, 8, 1),
        as_of_session=date(2026, 7, 31),
        observed_at=NOW,
    )
    assert result == "published"
    assert publisher.calls == 2


def test_snapshot_publication_clock_cannot_precede_active_panel_cutoff(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Control: Snapshot publication clock cannot precede active panel cutoff."""
    manifest, market_data, feature_state, panel_state = _maintenance_workspace(
        tmp_path, eligible_listing_ids=("listing-aapl", "listing-msft")
    )
    active_cutoff = NOW + timedelta(minutes=5)
    monkeypatch.setattr(
        panel_state,
        "active_feature_panel",
        lambda _market_profile_id: {"knowledge_cutoff_at": active_cutoff.replace(tzinfo=None)},
    )

    class Publisher:
        observed_at: datetime | None = None

        def publish(self, **kwargs):
            self.observed_at = kwargs["observed_at"]
            return "published"

    publisher = Publisher()
    mutation_gate = WorkspaceMutationGate()
    coordinator = WorkspaceMaintenanceCoordinator(
        market_data=market_data,
        feature_state=feature_state,
        panel_state=panel_state,
        manifest=manifest,
        provider=SimpleNamespace(name="fixture"),
        mutation_gate=mutation_gate,
        readiness_gate=SimpleNamespace(),
        feature_foundation=SimpleNamespace(catalog=FeatureCatalog.load()),
        registry=DuckDbWorkspaceMaintenanceRegistry(market_data.path, gate=mutation_gate),
        snapshot_publisher=publisher,
    )

    result = coordinator._publish_snapshot_with_bounded_retry(
        history_start=date(2016, 8, 1),
        as_of_session=date(2026, 7, 31),
        observed_at=NOW,
    )

    assert result == "published"
    assert publisher.observed_at == active_cutoff


def test_blocked_partial_maintenance_does_not_publish_adjusted_revision(
    tmp_path: Path,
) -> None:
    """Control: Blocked partial maintenance never publish adjusted revision."""
    manifest, market_data, feature_state, panel_state = _maintenance_workspace(
        tmp_path, eligible_listing_ids=("listing-aapl", "listing-msft")
    )
    mutation_gate = WorkspaceMutationGate()
    registry = DuckDbWorkspaceMaintenanceRegistry(market_data.path, gate=mutation_gate)
    request = _request()
    cycle = registry.admit(request, observed_at=NOW)
    publish_calls = 0

    def publish_adjusted_return_revision() -> None:
        nonlocal publish_calls
        publish_calls += 1

    coordinator = WorkspaceMaintenanceCoordinator(
        market_data=market_data,
        feature_state=feature_state,
        panel_state=panel_state,
        manifest=manifest,
        provider=SimpleNamespace(name="fixture"),
        mutation_gate=mutation_gate,
        readiness_gate=SimpleNamespace(),
        feature_foundation=SimpleNamespace(catalog=FeatureCatalog.load()),
        registry=registry,
        publish_adjusted_return_revision=publish_adjusted_return_revision,
    )
    change_set = MarketDataChangeSet(
        listing_changes=(
            ListingMarketDataChange(
                listing_id="listing-aapl",
                adjusted_return_change_sessions=(date(2026, 7, 31),),
            ),
        )
    )

    outcome = coordinator._finish(
        cycle.cycle_id,
        phase=MaintenancePhase.MARKET_DATA,
        status=MaintenanceStatus.BLOCKED,
        observed_at=NOW,
        change_set=change_set,
        failure_code="data.full_history_audit_approval_required",
    )

    assert outcome.status is MaintenanceStatus.BLOCKED
    assert publish_calls == 0
    persisted = registry.cycle(cycle.cycle_id)
    assert persisted.market_data_change_set == change_set
    assert persisted.failure_code == "data.full_history_audit_approval_required"


def test_deferred_market_change_prefix_is_merged_without_losing_sessions() -> None:
    prior = MarketDataChangeSet(
        listing_changes=(
            ListingMarketDataChange(
                listing_id="listing-aapl",
                new_session_start=date(2026, 7, 31),
                new_sessions=(date(2026, 7, 31),),
                adjusted_return_change_sessions=(date(2026, 7, 31),),
                source_receipt_hashes=("a" * 64,),
                rebase_moved=(("y", (date(2021, 3, 1),)),),
            ),
        ),
        membership_additions=("listing-msft",),
        receipt_hashes=("1" * 64,),
    )
    current = MarketDataChangeSet(
        listing_changes=(
            ListingMarketDataChange(
                listing_id="listing-aapl",
                new_session_start=date(2026, 8, 3),
                new_sessions=(date(2026, 8, 3),),
                adjusted_return_change_sessions=(date(2026, 8, 3),),
                source_receipt_hashes=("b" * 64,),
                rebase_moved=(("x", (date(2022, 9, 19),)),),
            ),
        ),
        membership_removals=("listing-msft",),
        receipt_hashes=("2" * 64,),
    )

    merged = MarketDataChangeSet.merged(prior, current)

    item, both = merged.listing_changes[0], (date(2026, 7, 31), date(2026, 8, 3))
    assert item.new_session_start == both[0] and item.new_sessions == both
    assert item.adjusted_return_change_sessions == both
    assert item.source_receipt_hashes == ("a" * 64, "b" * 64)
    assert [f for f, _ in item.rebase_moved] == ["x", "y"]
    assert (merged.membership_additions, merged.membership_removals) == ((), ("listing-msft",))
    assert merged.receipt_hashes == ("1" * 64, "2" * 64)


@pytest.mark.parametrize("older", [False, True])
def test_unconsumed_feature_source_change_set_survives_cycle_and_manifest_change(
    older: bool,
) -> None:
    prior_manifest = acquisition_manifest()
    active_manifest = build_quality_filtered_research_manifest(
        prior_manifest,
        eligible_listing_ids=("listing-aapl",),
    )
    append_session = date(2026, 8, 3)
    raw_correction = date(2026, 7, 15)
    adjusted_correction = date(2026, 7, 16)
    adjusted_revisions = (
        ProviderAdjustedSeriesRevision(
            receipt_hash="1" * 64,
            listing_id="listing-aapl",
            provider="fixture",
            prior_series_hash="a" * 64,
            next_series_hash="b" * 64,
            scope_start=date(2026, 6, 19),
            scope_end=append_session,
            full_history=False,
            changed_value_count=1,
            changed_return_sessions=(append_session,),
            session_set_changed=True,
            uniform_rescale=False,
            source_receipt_hash="2" * 64,
            observed_at=NOW,
        ),
        ProviderAdjustedSeriesRevision(
            receipt_hash="3" * 64,
            listing_id="listing-aapl",
            provider="fixture",
            prior_series_hash="b" * 64,
            next_series_hash="c" * 64,
            scope_start=date(2016, 8, 3),
            scope_end=append_session,
            full_history=True,
            changed_value_count=100,
            changed_return_sessions=(adjusted_correction,),
            session_set_changed=False,
            uniform_rescale=False,
            source_receipt_hash="4" * 64,
            observed_at=NOW,
        ),
        ProviderAdjustedSeriesRevision(
            receipt_hash="5" * 64,
            listing_id="listing-aapl",
            provider="fixture",
            prior_series_hash="c" * 64,
            next_series_hash="d" * 64,
            scope_start=date(2016, 8, 3),
            scope_end=append_session,
            full_history=True,
            changed_value_count=100,
            changed_return_sessions=(),
            session_set_changed=False,
            uniform_rescale=True,
            source_receipt_hash="6" * 64,
            observed_at=NOW,
        ),
    )

    class Store:
        def load_universe_manifest_revision(self, _revision: str):
            return prior_manifest

        def feature_source_appends(self, *_args, **_kwargs):
            assert _args[0] == prior_manifest  # Still owed pre-exit source coverage.
            return (
                FeatureSourceDelta(
                    "listing-aapl",
                    (append_session,),
                    "7" * 64,
                ),
            )

        def raw_bar_semantic_deltas_since(self, *_args, **_kwargs):
            assert _args[0] == prior_manifest
            return (
                FeatureSourceDelta(
                    "listing-aapl",
                    (raw_correction,),
                    "8" * 64,
                ),
            )

        def provider_adjusted_semantic_deltas_since(self, *_args, **_kwargs):
            assert _args[0] == prior_manifest
            return adjusted_revisions

        def verified_feature_source_session_sets(self, *_args, **_kwargs):
            assert _args[0] == prior_manifest
            return frozenset({"listing-aapl"})

        def _connect(self, *, read_only):
            assert read_only and not older  # an earlier release's catalog follows the provider
            # A dividend learned late, and one the active Panel already read.
            return stored_actions(
                "listing-aapl",
                prior_manifest.profile.provider,
                held=(raw_correction, adjusted_correction, append_session),
                learned={adjusted_correction: NOW, raw_correction: NOW - timedelta(hours=2)},
            )

        def current_sector_state(self, _manifest):
            return SimpleNamespace(sector_revision="new-sector")

    coordinator = object.__new__(WorkspaceMaintenanceCoordinator)
    coordinator.market_data = Store()
    coordinator.feature_state = coordinator.market_data
    coordinator.manifest = active_manifest
    coordinator.feature_foundation = SimpleNamespace(
        catalog=FeatureCatalog.earlier() if older else FeatureCatalog.load(),
        panel=SimpleNamespace(policy_hash="legacy"),
    )

    change_set = coordinator._unconsumed_feature_source_change_set(
        {
            "manifest_revision": prior_manifest.revision_sha256,
            "sector_revision": "old-sector",
            "as_of_session": date(2026, 7, 31),
            "activated_at": NOW - timedelta(hours=1),
        },
        through=append_session,
    )

    assert change_set.membership_removals == ("listing-msft",)
    assert change_set.sector_revision_changed
    assert len(change_set.listing_changes) == 1
    change = change_set.listing_changes[0]
    assert change.new_sessions == (append_session,)
    assert change.raw_correction_sessions == (raw_correction,)
    assert change.adjusted_return_change_sessions == (
        (adjusted_correction, append_session) if older else (adjusted_correction,)
    )
    assert "5" * 64 not in change.source_receipt_hashes


def test_feature_source_appends_require_raw_and_adjusted_authority(tmp_path: Path) -> None:
    manifest = build_quality_filtered_research_manifest(
        acquisition_manifest(),
        eligible_listing_ids=("listing-aapl",),
    )
    market_data = MarketDataRepository(tmp_path / "workspace")
    feature_state = FeatureStateRepository(market_data.database, market_data=market_data)
    PanelStateRepository(market_data.database, market_data=market_data)
    market_data.bootstrap(manifest)
    feature_state.ensure_current_storage()
    catalog = FeatureCatalog.load()
    catalog_hash = catalog.binding.catalog_hash
    cutoff_payload, cutoff_hash = canonical_cutoff_set(
        {factor_id: None for factor_id in catalog.factor_ids},
        factor_ids=catalog.factor_ids,
    )
    connection = market_data._connect()
    try:
        for session, value in (
            (date(2026, 7, 31), 100.0),
            (date(2026, 8, 3), 101.0),
        ):
            connection.execute(
                """
                INSERT INTO raw_daily_bar_current
                VALUES (?, 'fixture', ?, ?, ?, ?, ?, 1000000, ?, ?)
                """,
                [
                    "listing-aapl",
                    session,
                    value,
                    value,
                    value,
                    value,
                    canonical_hash(["raw", session]),
                    NOW,
                ],
            )
            connection.execute(
                """
                INSERT INTO provider_adjusted_close_current
                VALUES (?, 'fixture', ?, ?, ?, ?)
                """,
                [
                    "listing-aapl",
                    session,
                    value,
                    canonical_hash(["adjusted", session]),
                    NOW,
                ],
            )
        connection.execute(
            """
            INSERT INTO feature_input_cutoff_set VALUES (?, ?, ?)
            """,
            [cutoff_hash, cutoff_payload, len(catalog.factor_ids)],
        )
        connection.execute(
            # A Feature row names the catalog that computed it. The column is
            # NOT NULL on purpose: a row whose producing catalog is unknown is a
            # row a catalog rotation could relabel for free.
            """
            INSERT INTO feature_daily_current (
                listing_id, session_date, catalog_hash, raw_input_hash,
                action_set_hash, market_reference_revision,
                cutoff_set_hash, row_hash, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                "listing-aapl",
                date(2026, 7, 31),
                catalog_hash,
                "a" * 64,
                "b" * 64,
                "c" * 64,
                cutoff_hash,
                "d" * 64,
                NOW,
            ],
        )
    finally:
        connection.close()

    appends = market_data.feature_source_appends(
        manifest,
        catalog_hash=catalog_hash,
        through=date(2026, 8, 3),
    )
    assert len(appends) == 1
    assert appends[0].sessions == (date(2026, 8, 3),)
    assert (
        market_data.feature_source_appends(
            manifest, catalog_hash=catalog_hash, through=date(2026, 8, 3), include_incomplete=True
        )
        == appends
    )
    assert market_data.verified_feature_source_session_sets(
        manifest,
        catalog_hash=catalog_hash,
        through=date(2026, 8, 3),
    ) == frozenset({"listing-aapl"})

    projected, _, _ = feature_state.projected_feature_frame(
        manifest, listing_id="listing-aapl", through=date(2026, 8, 3)
    )
    connection = market_data._connect()
    try:
        connection.execute(
            """
            DELETE FROM provider_adjusted_close_current
            WHERE listing_id = 'listing-aapl' AND session_date = DATE '2026-08-03'
            """
        )
    finally:
        connection.close()
    assert not market_data.verified_feature_source_session_sets(
        manifest,
        catalog_hash=catalog_hash,
        through=date(2026, 8, 3),
    )
    with pytest.raises(ValueError, match="missing provider adjusted close"):
        market_data.feature_source_appends(
            manifest,
            catalog_hash=catalog_hash,
            through=date(2026, 8, 3),
        )
    incomplete = market_data.feature_source_appends(
        manifest, catalog_hash=catalog_hash, through=date(2026, 8, 3), include_incomplete=True
    )
    assert incomplete[0].sessions == appends[0].sessions
    assert incomplete[0].evidence_hash != appends[0].evidence_hash
    without, _, _ = feature_state.projected_feature_frame(
        manifest, listing_id="listing-aapl", through=date(2026, 8, 3)
    )
    assert without == projected  # the frame reads the stored closes, never the provider's series
    assert without[-1]["provider_adjusted_close"] == without[-1]["close_raw"] == 101.0

    # A workspace of an earlier release reads the provider's series, as that release does.
    older = FeatureStateRepository(
        market_data.database, market_data=market_data, installed_catalog=FeatureCatalog.earlier()
    )
    asked = {"listing_id": "listing-aapl", "through": date(2026, 8, 3)}
    with pytest.raises(ValueError, match="provider adjusted series does not cover"):
        older.projected_feature_frame(manifest, **asked)
    rows, _, _ = older.projected_feature_frame(manifest, **asked, allow_missing_adjusted=True)
    assert rows[-1]["close_raw"] == 101.0 and math.isnan(rows[-1]["provider_adjusted_close"])
    span = {"daily_price_basis": "unadjusted", "start": date(2026, 7, 31), "through": NOW.date()}
    closes = [
        repositories.reference_adjusted_closes(state, "listing-aapl", **span)
        for state in (feature_state, older)
    ]
    assert closes == [{date(2026, 7, 31): 100.0, NOW.date(): 101.0}, {date(2026, 7, 31): 100.0}]


def test_child_sector_binding_preserves_evidence_time_and_is_idempotent(
    tmp_path: Path,
) -> None:
    parent = acquisition_manifest()
    child = build_quality_filtered_research_manifest(
        parent,
        eligible_listing_ids=("listing-aapl",),
    )
    market_data = MarketDataRepository(tmp_path / "workspace")
    feature_state = FeatureStateRepository(market_data.database, market_data=market_data)
    PanelStateRepository(market_data.database, market_data=market_data)
    market_data.bootstrap(parent)
    market_data.bootstrap(child)
    source_observed_at = NOW - timedelta(days=10)
    feature_state.activate_sector_revision(
        manifest=parent,
        observations=tuple(
            {
                "listing_id": listing.listing_id,
                "provider": "fixture",
                "provider_symbol": listing.provider_symbol,
                "sector_name": "Technology",
                "sector_key": None,
                "payload_hash": canonical_hash(["payload", listing.listing_id]),
                "evidence_hash": canonical_hash(["evidence", listing.listing_id]),
            }
            for listing in parent.listings
        ),
        observed_at=source_observed_at,
    )
    connection = feature_state._connect(read_only=True)
    try:
        revision_count_before = connection.execute(
            "SELECT count(*) FROM sector_classification_revision"
        ).fetchone()[0]
    finally:
        connection.close()

    first = feature_state.bind_current_sector_evidence_to_manifest(child)
    second = feature_state.bind_current_sector_evidence_to_manifest(child)

    assert first is not None
    assert second == first
    state = feature_state.current_sector_state(child)
    assert state is not None
    assert state.sector_observed_at == source_observed_at
    assert not feature_state.sector_revision_refresh_due(child, observed_at=NOW, every_days=30)
    connection = feature_state._connect(read_only=True)
    try:
        receipt = connection.execute(
            """
            SELECT observed_at FROM sector_reference_receipt
            WHERE manifest_revision = ? AND receipt_hash = ?
            """,
            [child.revision_sha256, first[1]],
        ).fetchone()
        revision_count_after = connection.execute(
            "SELECT count(*) FROM sector_classification_revision"
        ).fetchone()[0]
    finally:
        connection.close()
    assert receipt[0].replace(tzinfo=UTC) == source_observed_at
    assert revision_count_after == revision_count_before


def test_partial_sector_result_quarantines_missing_listing_and_activates_safe_subset(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = acquisition_manifest()
    listings = tuple(
        ManifestListing(
            listing_id=f"listing-{index:02d}",
            symbol=f"S{index:02d}",
            mic="XNAS",
            provider_symbol=f"S{index:02d}",
        )
        for index in range(50)
    )
    manifest = UniverseManifest(
        manifest_id="sector-partial-candidate",
        profile=source.profile,
        listings=listings,
        revision_sha256="7" * 64,
        membership_fingerprint="8" * 64,
        qualification_policy_hash="9" * 64,
    )
    market_data = MarketDataRepository(tmp_path / "workspace")
    feature_state = FeatureStateRepository(market_data.database, market_data=market_data)
    panel_state = PanelStateRepository(market_data.database, market_data=market_data)
    market_data.bootstrap(manifest)
    feature_state.bind_feature_input_candidate(manifest, observed_at=NOW)
    observations = tuple(
        {
            "listing_id": item.listing_id,
            "provider": "fixture",
            "provider_symbol": item.provider_symbol,
            "sector_name": "Sector A" if index < 25 else "Sector B",
            "sector_key": None,
            "payload_hash": f"{index + 1:064x}",
            "evidence_hash": f"{index + 101:064x}",
        }
        for index, item in enumerate(listings[:-1])
    )
    feature_state.stage_sector_observations(
        manifest_revision=manifest.revision_sha256,
        observations=observations,
        observed_at=NOW,
    )
    monkeypatch.setattr(
        market_data,
        "bind_action_audit_receipts_to_manifest",
        lambda _source, target, **_kwargs: tuple(item.listing_id for item in target.listings),
    )
    mutation_gate = WorkspaceMutationGate()
    governance = FeatureInputGovernanceService(
        market_data=market_data,
        panel_state=panel_state,
        mutation_gate=mutation_gate,
        gateway=FeatureInputGateway(),
    )
    # The partial exclusion activates through the Foundation's coordinator.
    feature_foundation = SimpleNamespace(
        catalog=FeatureCatalog.load(),
        manifest=manifest,
        sector_activation=SimpleNamespace(activate=feature_state.activate_sector_revision),
    )
    coordinator = WorkspaceMaintenanceCoordinator(
        market_data=market_data,
        feature_state=feature_state,
        panel_state=panel_state,
        manifest=manifest,
        provider=SimpleNamespace(name="fixture"),
        mutation_gate=mutation_gate,
        readiness_gate=SimpleNamespace(),
        feature_foundation=feature_foundation,
        registry=DuckDbWorkspaceMaintenanceRegistry(market_data.path, gate=mutation_gate),
        feature_input=governance,
    )
    request = WorkspaceMaintenanceRequest.create(
        market_profile_id=manifest.profile.market_profile_id,
        target_market_session=date(2026, 7, 31),
        knowledge_cutoff_at=NOW,
        trigger=MaintenanceTrigger.ONBOARDING,
        membership_revision=manifest.revision_sha256,
        data_policy_hash="d" * 64,
        feature_policy_hash="e" * 64,
    )

    # A preview timestamp cannot authorize later source observations. Fixed
    # cutoffs still refuse; an explicit acquisition request captures afterward.
    coordinator.clock = lambda: NOW + timedelta(minutes=5)
    with pytest.raises(ValueError, match="sector observation is after"):
        coordinator._apply_sector_partial_exclusion(request=request, observed_at=NOW)
    request = WorkspaceMaintenanceRequest.create(
        market_profile_id=request.market_profile_id,
        target_market_session=request.target_market_session,
        knowledge_cutoff_at=None,
        requested_at=NOW,
        trigger=request.trigger,
        membership_revision=request.membership_revision,
        data_policy_hash=request.data_policy_hash,
        feature_policy_hash=request.feature_policy_hash,
    )
    assert request.request_clock == NOW

    # A member of the reduced child without a reusable audit receipt for the
    # session refuses the exclusion instead of escaping and interrupting the
    # Task, and the cycle stops by a cause the user can act on: the evidence
    # shortfall by name, or the day's failed refresh when members of the
    # reduction failed it (a stale payload seals no audit).
    def refuse_binding(*_args, **_kwargs):
        raise ValueError(
            "source manifest has no reusable action-audit receipt: listing-07 as of 2026-07-31"
        )

    binding = market_data.bind_action_audit_receipts_to_manifest
    monkeypatch.setattr(market_data, "bind_action_audit_receipts_to_manifest", refuse_binding)
    assert (
        coordinator._apply_sector_partial_exclusion(request=request, observed_at=NOW)
        == "workspace_maintenance.derived_manifest_evidence_incomplete"
    )
    assert coordinator.manifest is manifest and len(coordinator.manifest.listings) == 50
    from alphalattice.control.data_platform.maintenance.waiting_candidates import (
        leave_out_waiting_candidates,
    )
    from alphalattice.foundation.market_data_ops.runtime.universe_maintenance import (
        current_universe_maintenance_id,
    )

    maintenance_id = current_universe_maintenance_id(
        manifest,
        as_of_session=request.target_market_session,
        authorized_full_history_listing_ids=(),
    )
    market_data.admit_current_universe_maintenance(
        manifest,
        maintenance_id=maintenance_id,
        as_of_session=request.target_market_session,
        observed_at=NOW,
    )
    market_data.update_current_universe_maintenance_listing(
        maintenance_id=maintenance_id,
        listing_id=listings[0].listing_id,
        state="FAILED",
        failure_code="data.maintenance_stale_payload",
        observed_at=NOW,
    )
    assert (
        coordinator._apply_sector_partial_exclusion(request=request, observed_at=NOW)
        == "data.listing_updates_incomplete"
    )
    monkeypatch.setattr(market_data, "bind_action_audit_receipts_to_manifest", binding)
    assert (
        coordinator._apply_sector_partial_exclusion(
            request=request,
            observed_at=NOW,
        )
        is None
    )
    assert len(coordinator.manifest.listings) == 49
    assert feature_state.current_sector_state(coordinator.manifest) is not None
    quarantines = panel_state.active_listing_quarantines(manifest.revision_sha256)
    assert len(quarantines) == 1
    assert quarantines[0].listing_id == listings[-1].listing_id
    disclosure = panel_state.feature_input_quality_disclosure(
        result_manifest_revision=coordinator.manifest.revision_sha256
    )
    assert disclosure["gateway_qualified"] is False  # Sector evidence is not raw-quality clearance.
    assert disclosure["quality_exclusion_count"] == 1
    admission_scope = dict(
        candidate_revision=manifest.revision_sha256,
        result_revision=coordinator.manifest.revision_sha256,
        as_of_session=request.target_market_session,
    )
    assert not panel_state.admits_feature_candidate_subset(**admission_scope)
    assert panel_state.admits_feature_candidate_subset(
        **admission_scope, allow_sector_preparation=True
    )
    assert not panel_state.admits_feature_candidate_subset(
        **admission_scope, allow_sector_preparation=True, qualification_hash="a" * 64
    )

    # A later recheck leaves an answered candidate to the build that follows, and asks for none
    # whose recorded Sector is still current.
    members, candidate = coordinator.manifest, listings[-1]
    recheck = request.with_changes(
        membership_revision=members.revision_sha256,
        candidate_recheck=FeatureCandidateRecheck(
            parent_manifest_revision=fixture_digest("feature-parent"),
            listing_ids=(candidate.listing_id,),
        ),
    )
    coordinator.manifest = manifest
    answer = {
        **observations[-1],
        "listing_id": candidate.listing_id,
        "provider": manifest.profile.provider,
        "provider_symbol": candidate.provider_symbol,
    }
    asked = []

    def observe(candidates, *, observed_at):
        asked.append([item.listing_id for item in candidates])
        return {candidate.listing_id: answer}, {}, False

    feature_foundation.observe_candidate_sectors = observe
    assert coordinator._candidate_only_sector_recheck(recheck, observed_at=NOW) == (False, None)
    assert asked == [[candidate.listing_id]]
    assert feature_foundation.rechecked_sectors == ((answer,), ())
    alone = replace(
        manifest, manifest_id="candidate-alone", listings=(candidate,), revision_sha256="6" * 64
    )
    market_data.bootstrap(alone)
    feature_state.activate_sector_revision(manifest=alone, observations=(answer,), observed_at=NOW)
    asked.clear()
    assert coordinator._candidate_only_sector_recheck(recheck, observed_at=NOW) == (False, None)
    assert asked == []
    assert feature_foundation.rechecked_sectors == ((), ())  # an earlier answer never outlives it

    # A candidate whose source has no bar of the session leaves the day's membership, whatever its
    # Sector; one whose bars came back stays in it.
    core = coordinator._sector_reduced_manifest(
        manifest, tuple(item.listing_id for item in listings[:-2])
    )
    market_data.bootstrap(core)
    pair = tuple(item.listing_id for item in listings[-2:])
    both = recheck.with_changes(
        membership_revision=core.revision_sha256,
        candidate_recheck=FeatureCandidateRecheck(fixture_digest("feature-parent"), pair),
    )
    receipts, later = {}, NOW + timedelta(days=1)
    market_data.update_current_universe_maintenance_listing(
        maintenance_id=maintenance_id,
        listing_id=listings[0].listing_id,
        state="UPDATED",
        change_document={"listing_id": listings[0].listing_id},
        raw_through=request.target_market_session,
        observed_at=NOW,
    )
    assert not leave_out_waiting_candidates(coordinator, both, maintenance_id, later)
    for waits, left in ((pair[1], members), (pair[0], core)):
        market_data.update_current_universe_maintenance_listing(
            maintenance_id=maintenance_id,
            listing_id=waits,
            state="FAILED",
            failure_code="data.empty_payload",
            observed_at=later,
        )
        coordinator.manifest = manifest
        assert leave_out_waiting_candidates(coordinator, both, maintenance_id, later)
        assert coordinator.manifest.revision_sha256 == left.revision_sha256
        assert not leave_out_waiting_candidates(coordinator, both, maintenance_id, later)
        held = panel_state.active_listing_quarantines(manifest.revision_sha256)
        (kept,) = [item for item in held if item.listing_id == waits]
        assert kept.recheck_after_at > later
        receipts[waits] = kept.execution_receipt_hash, kept.evidence_hash
    # The one a decision had set aside stays under it, over the day's own failed observation.
    assert receipts[pair[1]][0] == quarantines[0].execution_receipt_hash
    assert receipts[pair[1]][1] != quarantines[0].evidence_hash
    assert len({value for row in receipts.values() for value in row}) == 4

    # A member that failed can be set aside only over the members: every candidate waits, one with
    # its bars under the decision and evidence it stands on, asked again the next day; and what the
    # day has updated is not fetched again over them.
    for item in (*pair, listings[1].listing_id):
        market_data.update_current_universe_maintenance_listing(
            maintenance_id=maintenance_id,
            listing_id=item,
            state="UPDATED",
            change_document={"listing_id": item},
            raw_through=request.target_market_session,
            observed_at=later,
        )
    market_data.update_current_universe_maintenance_listing(
        maintenance_id=maintenance_id,
        listing_id=listings[2].listing_id,
        state="FAILED",
        failure_code="data.price_action_sentinel_quarantine",
        observed_at=later,
    )
    coordinator.manifest, day_after = manifest, later + timedelta(days=1)
    assert leave_out_waiting_candidates(coordinator, both, maintenance_id, day_after)
    assert coordinator.manifest.revision_sha256 == core.revision_sha256
    held = {
        item.listing_id: item
        for item in panel_state.active_listing_quarantines(manifest.revision_sha256)
    }
    assert {one: (held[one].execution_receipt_hash, held[one].evidence_hash) for one in pair} == (
        receipts
    )
    assert all(held[one].recheck_after_at > day_after for one in pair)
    over_members = current_universe_maintenance_id(
        core, as_of_session=request.target_market_session
    )
    states = {
        row.listing_id: row.state
        for row in market_data.current_universe_maintenance_listings(over_members)
    }
    assert states.pop(listings[1].listing_id) == "UPDATED"
    assert states[listings[2].listing_id] == "PENDING" and not set(pair) & set(states)
    # One the day's own data retry has just admitted stands under no decision yet: it waits too, for
    # its Sector, and an audit granted for it asks nothing of the members' round.
    fewer = coordinator._sector_reduced_manifest(
        manifest, tuple(item.listing_id for item in listings[:-3])
    )
    market_data.bootstrap(fewer)
    joined = listings[-3].listing_id
    market_data.update_current_universe_maintenance_listing(
        maintenance_id=maintenance_id,
        listing_id=joined,
        state="UPDATED",
        change_document={"listing_id": joined},
        raw_through=request.target_market_session,
        observed_at=later,
    )
    retried = both.with_changes(
        membership_revision=fewer.revision_sha256,
        candidate_data_recheck=CandidateDataRecheck(
            *(fixture_digest(name) for name in ("onboarding", "source", "parent")),
            (joined,),
            request.target_market_session,
        ),
        full_history_listing_ids=(joined,),
    )
    coordinator.manifest = manifest
    assert coordinator._granted_full_audits(retried) == (joined,)
    assert leave_out_waiting_candidates(coordinator, retried, maintenance_id, day_after)
    assert coordinator.manifest.revision_sha256 == fewer.revision_sha256
    assert coordinator._granted_full_audits(retried) == ()
    (new,) = [
        item
        for item in panel_state.active_listing_quarantines(manifest.revision_sha256)
        if item.listing_id == joined
    ]
    assert new.reason_codes == ("SECTOR_CLASSIFICATION_UNAVAILABLE",)
    assert new.recheck_after_at > day_after
    # A failure as wide as the source's own is no member's: the day keeps its list and waits. Its
    # members stand in two sectors of 25, where nine are that wide; candidates never count.
    for width, stays in ((8, False), (9, True)):
        for item in (*listings[:width], *listings[-2:]):
            market_data.update_current_universe_maintenance_listing(
                maintenance_id=maintenance_id,
                listing_id=item.listing_id,
                state="FAILED",
                failure_code="data.maintenance_stale_payload",
                observed_at=later,
            )
        coordinator.manifest = manifest
        left = leave_out_waiting_candidates(coordinator, both, maintenance_id, day_after)
        assert (left, coordinator.manifest is manifest) == (not stays, stays)

    # Once these names are U0 members, the same partial Sector evidence must
    # not derive a smaller active manifest that a later bind could journal.
    from alphalattice.foundation.market_data_ops.sources.membership import UniverseBootstrapRecord

    market_data.record_universe_bootstrap(
        UniverseBootstrapRecord(
            market_profile_id=manifest.profile.market_profile_id,
            t0_session=request.target_market_session,
            history_start=date(2016, 8, 1),
            cohort_listing_ids=tuple(item.listing_id for item in manifest.listings),
            cohort_hash="",
            manifest_revision=manifest.revision_sha256,
            candidate_manifest_hash="1" * 64,
            qualification_policy_hash="2" * 64,
            feature_input_policy_hash="3" * 64,
            source_observed_at=NOW,
            admitted_at=NOW,
            panel_snapshot_hash="4" * 64,
            derivation="FIRST_QUALIFIED_PUBLICATION",
        )
    )
    coordinator.manifest = manifest
    feature_state.stage_sector_observations(
        manifest_revision=manifest.revision_sha256, observations=observations, observed_at=NOW
    )
    assert (
        coordinator._apply_sector_partial_exclusion(request=request, observed_at=NOW)
        == "sector.partial_current_sector"
    )
    assert coordinator.manifest == manifest
    assert market_data.membership_events(manifest.profile.market_profile_id) == ()


def _baseline_qualification_fixture(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, sector_observed_at: datetime
):
    """A coordinator over a real repository whose Sector was activated at one instant,
    with the qualification owner and the admission gateway replaced by recorders, so the
    boundary sealed for the baseline judgement can be read back exactly."""

    source = acquisition_manifest()
    listings = tuple(
        ManifestListing(
            listing_id=f"listing-{index:02d}",
            symbol=f"S{index:02d}",
            mic="XNAS",
            provider_symbol=f"S{index:02d}",
        )
        for index in range(12)
    )
    manifest = UniverseManifest(
        manifest_id="baseline-candidate",
        profile=source.profile,
        listings=listings,
        revision_sha256="7" * 64,
        membership_fingerprint="8" * 64,
        qualification_policy_hash="9" * 64,
    )
    market_data = MarketDataRepository(tmp_path / "workspace")
    feature_state = FeatureStateRepository(market_data.database, market_data=market_data)
    panel_state = PanelStateRepository(market_data.database, market_data=market_data)
    market_data.bootstrap(manifest)
    feature_state.bind_feature_input_candidate(manifest, observed_at=NOW)
    feature_state.activate_sector_revision(
        manifest=manifest,
        observations=tuple(
            {
                "listing_id": item.listing_id,
                "provider": "fixture",
                "provider_symbol": item.provider_symbol,
                "sector_name": "Sector A" if index < 6 else "Sector B",
                "sector_key": None,
                "payload_hash": f"{index + 1:064x}",
                "evidence_hash": f"{index + 101:064x}",
            }
            for index, item in enumerate(listings)
        ),
        observed_at=sector_observed_at,
    )
    mutation_gate = WorkspaceMutationGate()
    bundle = desktop_core_feature_bundle()
    seen: dict[str, object] = {}

    def qualify_features(**kwargs):
        seen["qualify_observed_at"] = kwargs["observed_at"]
        return MaterializedFeatureQualification(
            session=kwargs["as_of_session"],
            catalog_hash="c" * 64,
            factor_ids=tuple(sorted(bundle.factor_ids)),
            eligible_listing_ids=tuple(kwargs["listing_ids"]),
            pending_listing_ids=(),
            exclusions=(),
            evidence_hash="e" * 64,
        )

    def admit_feature_baseline(**kwargs):
        seen["boundary"] = kwargs["temporal_boundary"]
        seen["admit_observed_at"] = kwargs["observed_at"]
        return SimpleNamespace(research_manifest=manifest)

    coordinator = WorkspaceMaintenanceCoordinator(
        market_data=market_data,
        feature_state=feature_state,
        panel_state=panel_state,
        manifest=manifest,
        provider=SimpleNamespace(name="fixture"),
        mutation_gate=mutation_gate,
        readiness_gate=SimpleNamespace(),
        feature_foundation=SimpleNamespace(
            catalog=FeatureCatalog.load(), manifest=manifest, qualify_features=qualify_features
        ),
        registry=DuckDbWorkspaceMaintenanceRegistry(market_data.path, gate=mutation_gate),
        feature_input=SimpleNamespace(admit_feature_baseline=admit_feature_baseline),
    )
    monkeypatch.setattr(
        coordinator, "_bind_derived_manifest_evidence", lambda *_args, **_kwargs: True
    )
    monkeypatch.setattr(coordinator, "_bind_manifest", lambda *_args, **_kwargs: None)
    return coordinator, manifest, seen


def _baseline_request(manifest: UniverseManifest, *, knowledge_cutoff_at: datetime | None):
    return WorkspaceMaintenanceRequest.create(
        market_profile_id=manifest.profile.market_profile_id,
        target_market_session=date(2026, 7, 31),
        knowledge_cutoff_at=knowledge_cutoff_at,
        requested_at=None if knowledge_cutoff_at is not None else NOW,
        trigger=MaintenanceTrigger.ONBOARDING,
        membership_revision=manifest.revision_sha256,
        data_policy_hash="d" * 64,
        feature_policy_hash="e" * 64,
    )


def test_baseline_qualification_is_sealed_at_the_assessment_instant(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Baseline qualification is sealed at the assessment instant."""

    coordinator, manifest, seen = _baseline_qualification_fixture(
        tmp_path, monkeypatch, sector_observed_at=NOW + timedelta(minutes=1)
    )
    coordinator.clock = lambda: NOW + timedelta(minutes=2)
    request = _baseline_request(manifest, knowledge_cutoff_at=None)
    outcome = coordinator._qualify_features_for_membership(request=request, observed_at=NOW)
    assert outcome == (MaintenanceStatus.RUNNING, "feature.baseline_qualification_applied", None)
    boundary = seen["boundary"]
    assert boundary.knowledge_cutoff_at == NOW + timedelta(minutes=2)
    assert boundary.materialized_at == NOW + timedelta(minutes=2)
    assert boundary.sector_source_observed_at == NOW + timedelta(minutes=1)
    assert boundary.market_as_of_session == date(2026, 7, 31)
    assert seen["qualify_observed_at"] == NOW + timedelta(minutes=2)
    assert seen["admit_observed_at"] == NOW + timedelta(minutes=2)
    # Without a coordinator clock the caller's instant is the assessment instant, as before.
    coordinator.clock = None
    seen.clear()
    with pytest.raises(ValueError, match="sector observation is after the knowledge cutoff"):
        coordinator._qualify_features_for_membership(request=request, observed_at=NOW)
    assert "boundary" not in seen


def test_baseline_qualification_keeps_an_explicit_cutoff_and_refuses_future_sources(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The refreshed instant never loosens the guards: an explicit request cutoff still
    refuses a Sector observed after it, and a Sector observed after the assessment
    instant itself is still from the future."""

    coordinator, manifest, seen = _baseline_qualification_fixture(
        tmp_path, monkeypatch, sector_observed_at=NOW + timedelta(minutes=1)
    )
    coordinator.clock = lambda: NOW + timedelta(minutes=2)
    fixed = _baseline_request(manifest, knowledge_cutoff_at=NOW)
    with pytest.raises(ValueError, match="sector observation is after the knowledge cutoff"):
        coordinator._qualify_features_for_membership(request=fixed, observed_at=NOW)
    assert "boundary" not in seen
    # An explicit cutoff after the observation binds exactly, at the assessment instant.
    later = _baseline_request(manifest, knowledge_cutoff_at=NOW + timedelta(minutes=1))
    outcome = coordinator._qualify_features_for_membership(request=later, observed_at=NOW)
    assert outcome == (MaintenanceStatus.RUNNING, "feature.baseline_qualification_applied", None)
    assert seen["boundary"].knowledge_cutoff_at == NOW + timedelta(minutes=1)
    assert seen["boundary"].materialized_at == NOW + timedelta(minutes=2)
    # A source observed after the assessment instant is refused.
    coordinator, manifest, seen = _baseline_qualification_fixture(
        tmp_path / "future", monkeypatch, sector_observed_at=NOW + timedelta(minutes=3)
    )
    coordinator.clock = lambda: NOW + timedelta(minutes=2)
    with pytest.raises(ValueError, match="sector observation is after the knowledge cutoff"):
        coordinator._qualify_features_for_membership(
            request=_baseline_request(manifest, knowledge_cutoff_at=None), observed_at=NOW
        )
    assert "boundary" not in seen


_CLOSES = {date(2026, 7, 29): 100.0, date(2026, 7, 30): 101.0, date(2026, 7, 31): 102.0}


def _bars(start: date, end: date) -> tuple[dict[str, object], ...]:
    return tuple(
        {"session_date": day.isoformat(), "open": close, "high": close + 1.0}
        | {"low": close - 1.0, "close": close, "volume": 1_000_000}
        for day, close in _CLOSES.items()
        if start <= day <= end
    )


def _seed_two_sessions(manifest, market_data, symbols, start: date = date(2026, 7, 29)) -> None:
    """Store each symbol's sessions from `start` through July 30, two by default, and their
    provider adjusted closes."""
    initial = {symbol: _bars(start, date(2026, 7, 30)) for symbol in symbols}
    market_data.apply_validated_batch(
        manifest,
        sanitize_payload(manifest, "fixture", initial, symbols),
        ingestion_id="initial",
        observed_at=NOW,
    )
    connection = market_data._connect()
    try:
        connection.execute(
            """
            INSERT INTO provider_adjusted_close_current
            SELECT listing_id, provider, session_date, close,
                   sha256(concat_ws('|', listing_id, CAST(session_date AS VARCHAR), close)), ?
            FROM raw_daily_bar_current
            """,
            [NOW.replace(tzinfo=None)],
        )
    finally:
        connection.close()


def _three_sessions(listing_id: str, start: date, end: date) -> HydrationEvidence:
    """A fixture provider's answer: the three sessions' bars in the window, adjusted alike."""
    rows = _bars(start, end)
    return HydrationEvidence(
        daily_rows=rows,
        actions=(),
        adjusted_closes=tuple(
            ProviderAdjustedClosePoint(
                listing_id=listing_id,
                provider="fixture",
                session_date=date.fromisoformat(str(row["session_date"])),
                adjusted_close=float(row["close"]),
            )
            for row in rows
        ),
    )


class _RecordingProvider:
    """A fixture provider of the sessions of `_CLOSES`, recording where each window starts; it
    sends the `restated` listing's last held adjusted close changed, and the `unsent` ones not."""

    name = "fixture"

    def __init__(self, restated: str = "", unsent: tuple[str, ...] = ()) -> None:
        self.starts: list[date] = []
        self.restated, self.unsent = restated, unsent

    def fetch_hydration(self, *, listing_id, provider_symbol, start, end):
        self.starts.append(start)
        answer = _three_sessions(listing_id, start, end)
        if listing_id not in {self.restated, *self.unsent}:
            return answer
        *held, last, new = answer.adjusted_closes
        if listing_id in self.unsent:
            return replace(answer, adjusted_closes=(*held, new))
        return replace(answer, adjusted_closes=(*held, replace(last, adjusted_close=99.0), new))


def _longer_than_a_window(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, symbols: tuple[str, ...] = ("AAPL",)
) -> tuple[Any, Any, Any]:
    """A workspace that holds each symbol's 91 flat sessions, and those with the next one."""
    days = [date(2026, 5, 1) + timedelta(days=offset) for offset in range(92)]
    monkeypatch.setitem(globals(), "_CLOSES", dict.fromkeys(days, 100.0))
    listings = tuple(ManifestListing(f"listing-{s.casefold()}", s, "XNAS", s) for s in symbols)
    manifest, market_data, _, _ = _maintenance_workspace(
        tmp_path,
        eligible_listing_ids=tuple(item.listing_id for item in listings),
        acquisition=replace(acquisition_manifest(), listings=listings),
    )
    _seed_two_sessions(manifest, market_data, symbols, days[0])
    return manifest, market_data, days


@pytest.mark.parametrize(
    "case",
    [
        "arrivals",
        "stop-between-arrivals",
        "admitted",
        "short",
        "one-fails",
        "deferred",
        "stopped",
        "between",
        "sizing",
    ],
)
def test_daily_transport_workers_fetch_only_and_main_thread_persists(
    tmp_path: Path, monkeypatch, case: str
) -> None:
    """Apply arrivals together on the writer and preserve observed work on stop."""
    if case not in {"arrivals", "stop-between-arrivals"}:  # a local set across two chunks
        return _local_set(tmp_path, monkeypatch, case)
    stopped = case == "stop-between-arrivals"
    manifest, market_data, _, _ = _maintenance_workspace(
        tmp_path, eligible_listing_ids=("listing-aapl", "listing-msft")
    )
    _seed_two_sessions(manifest, market_data, ("AAPL", "MSFT"))

    class ConcurrentFixtureProvider:
        name = "fixture"

        def __init__(self) -> None:
            self.barrier = Barrier(2)
            self.worker_ids: set[int] = set()

        def fetch_hydration(self, *, listing_id, provider_symbol, start, end):
            self.worker_ids.add(get_ident())
            self.barrier.wait(timeout=2.0)
            return _three_sessions(listing_id, start, end)

    provider = ConcurrentFixtureProvider()
    # A network chunk writes its first half while the rest arrive; a provider that reads local
    # data applies its whole chunk as one transaction, and one that does not say is a network one.
    local = type("Local", (), {"fetches_locally": True})()
    assert [chunk_apply_at(each, 25) for each in (provider, local)] == [13, 25]
    main_thread = get_ident()

    def next_arrival(futures):
        if stopped and len(futures) == 1:
            raise ExecutionStopped("cancelled")
        done, pending = futures_wait(futures, timeout=10, return_when=ALL_COMPLETED)
        assert not pending
        return {next(iter(done))}

    pool = execution_port().process_threads("universe-refresh", workers=2)
    monkeypatch.setattr(pool, "wait_next", next_arrival)
    reads: list[tuple[str, int]] = []

    def counted(name: str):
        read = getattr(market_data, name)

        def counting(scope, *args, **kwargs):
            reads.append((name, len(scope)))
            return read(scope, *args, **kwargs)

        return counting

    for name in (
        "actions_by_listing",
        "_adjusted_sessions_by_listing",
        "_adjusted_revisions",
    ):
        monkeypatch.setattr(market_data, name, counted(name))
    runner = CurrentUniverseMaintenance(
        store=market_data,
        manifest=manifest,
        provider=provider,
        as_of_session=date(2026, 7, 31),
        max_workers=2,
        mutation_gate=WorkspaceMutationGate(),
    )
    if stopped:
        with pytest.raises(ExecutionStopped, match="cancelled"):
            runner.run(observed_at=NOW)
        documents = market_data.current_universe_maintenance_listings(runner.maintenance_id)
        assert sorted((row.state, row.attempt_count) for row in documents) == [
            ("PENDING", 1),
            ("UPDATED", 1),
        ]
        return

    outcome = runner.run(observed_at=NOW)
    assert outcome.status is CurrentUniverseMaintenanceStatus.COMPLETED
    # An overlap re-sent unchanged, as providers do daily, changes only the new session.
    documents = market_data.current_universe_maintenance_listings(runner.maintenance_id)
    keys = ("new_sessions", "raw_correction_sessions", "adjusted_return_change_sessions")
    assert {tuple(tuple(row.change_document[key]) for key in keys) for row in documents} == {
        (("2026-07-31",), (), ("2026-07-31",))
    }
    assert len(provider.worker_ids) == 2 and not hasattr(runner, "_refresh_listing")
    assert main_thread not in provider.worker_ids
    assert sorted(reads) == [
        ("_adjusted_revisions", 2),
        ("_adjusted_sessions_by_listing", 2),  # before the writes and after the audit
        ("_adjusted_sessions_by_listing", 2),
        ("actions_by_listing", 2),
        ("actions_by_listing", 2),
    ]
    assert all(
        market_data.raw_bar_sessions(item.listing_id)[-1] == date(2026, 7, 31)
        for item in manifest.listings
    )
    # The session-only projection the Feature build plans on is the same
    # ordered axis as the bars, with and without the through bound.
    for item in manifest.listings:
        days = market_data.raw_bar_sessions(item.listing_id)
        assert market_data.raw_bar_sessions(item.listing_id) == days
        assert market_data.raw_bar_sessions(item.listing_id, through=date(2026, 7, 30)) == tuple(
            day for day in days if day <= date(2026, 7, 30)
        )
    assert market_data.manifest_raw_through(manifest) == date(2026, 7, 31)
    assert market_data.manifest_provider_adjusted_through(manifest) == date(2026, 7, 31)


def _local_set(tmp_path: Path, monkeypatch, case: str) -> None:
    """A local provider's set applies once across its chunks, or a chunk at a time by name."""
    # two fetch chunks of the fixed 25; sizing reads a Daily's 480 listings, 20 chunks
    symbols = tuple(f"L{n:02d}" for n in range(480 if case == "sizing" else 27))
    ids = tuple(f"listing-{s.casefold()}" for s in symbols)
    listings = tuple(ManifestListing(i, s, "XNAS", s) for i, s in zip(ids, symbols, strict=True))
    acquisition = replace(acquisition_manifest(), listings=listings)
    manifest, market_data, _, _ = _maintenance_workspace(
        tmp_path, eligible_listing_ids=ids, acquisition=acquisition
    )
    _seed_two_sessions(manifest, market_data, symbols)

    class LocalProvider:
        name, fetches_locally = "fixture", True

        def fetch_hydration(self, *, listing_id, provider_symbol, start, end):
            if case == "one-fails" and provider_symbol == "L26":  # after a chunk is carried
                raise ProviderFetchError("data.local_listing_missing", "no file", retryable=False)
            deferred = {"L01": "data.provider_timeout", "L02": "data.rate_limited"}
            if case == "deferred" and provider_symbol in deferred:  # the first code is kept
                raise ProviderFetchError(deferred[provider_symbol], "later", retryable=False)
            return _three_sessions(listing_id, start, end)

    if case == "short":  # the meter reads no memory to spare: the set applies chunk by chunk
        short = universe_maintenance.runtime_machine_capacity().model_copy(
            update={"available_memory_bytes": 1}
        )
        monkeypatch.setattr(universe_maintenance, "runtime_machine_capacity", lambda: short)
    if case == "stopped":  # stopped during the first chunk's fetch
        pool = execution_port().process_threads("universe-refresh", workers=2)
        monkeypatch.setattr(pool, "wait_next", Mock(side_effect=ExecutionStopped("cancelled")))
    measured: list[int] = []  # each sizing walk's listings
    held_bytes = universe_maintenance.held_bytes
    monkeypatch.setattr(
        universe_maintenance,
        "held_bytes",
        lambda ready: measured.append(len(ready)) or held_bytes(ready),
    )
    if case == "between":  # the second chunk's preparation fails after the first's fetch
        reads, stop = market_data.raw_bar_tables, Mock(side_effect=ExecutionStopped("cancelled"))
        calls = iter([reads, stop])  # the first chunk's read, then the second's fails
        monkeypatch.setattr(
            market_data, "raw_bar_tables", lambda *a, **k: next(calls, reads)(*a, **k)
        )
    runner = CurrentUniverseMaintenance(
        store=market_data,
        manifest=manifest,
        provider=LocalProvider(),
        as_of_session=date(2026, 7, 31),
        max_workers=1 if case == "deferred" else 2,  # one at a time: the first code is L01's
        mutation_gate=WorkspaceMutationGate(),
    )
    with (
        collect() as ledger,
        pytest.raises(ExecutionStopped) if case in {"stopped", "between"} else nullcontext(),
    ):
        outcome = runner.run(observed_at=NOW)
    counts = {row["detail"]: row["count"] for row in readout(ledger)["spans"]}
    units = market_data.current_universe_maintenance_listings(runner.maintenance_id)
    if case in {"stopped", "between"}:  # the second chunk was never prepared: no attempt spent
        assert [(u.state, u.attempt_count) for u in units if u.listing_id in ids[25:]] == [
            ("PENDING", 0)
        ] * 2
        first = {u.state for u in units if u.listing_id in ids[:25]}
        assert first == ({"UPDATED"} if case == "between" else {"PENDING"})
        return
    applies = 2 if case == "short" else 1  # short: the final chunk does not fit beside the carry
    assert counts.get("listing_maintenance") == counts.get("listing_action_audit") == applies
    assert counts.get("maintenance_set_over_memory") == (1 if case == "short" else None)
    updated = {u.listing_id for u in units if u.state == "UPDATED"}
    if case == "deferred":  # the first chunk's healthy arrivals still apply
        assert updated == set(ids[:25]) - {"listing-l01", "listing-l02"}
        assert outcome.status is CurrentUniverseMaintenanceStatus.DEFERRED
        assert outcome.failure_code == "data.provider_timeout"
        return
    assert set(ids) - updated == ({"listing-l26"} if case == "one-fails" else set())
    assert len(measured) == -(-len(ids) // 25) and sum(measured) == len(updated)  # each once
    assert outcome.status is CurrentUniverseMaintenanceStatus.COMPLETED


def test_run_releases_its_hold_around_the_provider_fetch_and_tells_the_caller(
    tmp_path: Path,
) -> None:
    """Run releases its hold around the provider fetch and tells the caller."""

    manifest, market_data, _, _ = _maintenance_workspace(
        tmp_path, eligible_listing_ids=("listing-aapl", "listing-msft")
    )
    initial = {
        symbol: tuple(
            {
                "session_date": session.isoformat(),
                "open": close,
                "high": close + 1.0,
                "low": close - 1.0,
                "close": close,
                "volume": 1_000_000,
            }
            for session, close in ((date(2026, 7, 29), 100.0), (date(2026, 7, 30), 101.0))
        )
        for symbol in ("AAPL", "MSFT")
    }
    market_data.apply_validated_batch(
        manifest,
        sanitize_payload(manifest, "fixture", initial, ("AAPL", "MSFT")),
        ingestion_id="initial",
        observed_at=NOW,
    )
    edges: list[str] = []

    class EdgeProvider:
        name = "fixture"

        def fetch_hydration(self, *, listing_id, provider_symbol, start, end):
            # A reader on another thread is not kept waiting by the run.
            open_workspace_database(market_data.path, read_only=True, wait_seconds=0.0).close()
            edges.append(f"fetch:{provider_symbol}")
            rows = tuple(
                {
                    "session_date": session.isoformat(),
                    "open": close,
                    "high": close + 1.0,
                    "low": close - 1.0,
                    "close": close,
                    "volume": 1_000_000,
                }
                for session, close in (
                    (date(2026, 7, 29), 100.0),
                    (date(2026, 7, 30), 101.0),
                    (date(2026, 7, 31), 102.0),
                )
                if start <= session <= end
            )
            return HydrationEvidence(
                daily_rows=rows,
                actions=(),
                adjusted_closes=tuple(
                    ProviderAdjustedClosePoint(
                        listing_id=listing_id,
                        provider="fixture",
                        session_date=date.fromisoformat(str(row["session_date"])),
                        adjusted_close=float(row["close"]),
                    )
                    for row in rows
                ),
            )

    outcome = CurrentUniverseMaintenance(
        store=market_data,
        manifest=manifest,
        provider=EdgeProvider(),
        as_of_session=date(2026, 7, 31),
        max_workers=1,
        mutation_gate=WorkspaceMutationGate(),
    ).run(
        observed_at=NOW,
        before_fetch=lambda: edges.append("before_fetch"),
        after_fetch=lambda: edges.append("after_fetch"),
    )

    assert outcome.status is CurrentUniverseMaintenanceStatus.COMPLETED
    assert (outcome.updated, outcome.failed) == (2, 0)
    assert edges[0] == "before_fetch"
    assert sorted(edges[1:3]) == ["fetch:AAPL", "fetch:MSFT"]
    assert edges[3:] == ["after_fetch"]


def test_raw_coverage_cannot_hide_stale_provider_adjusted_authority(tmp_path: Path) -> None:
    manifest, market_data, _, _ = _maintenance_workspace(
        tmp_path, eligible_listing_ids=("listing-aapl", "listing-msft")
    )
    rows = {
        symbol: tuple(
            {
                "session_date": session.isoformat(),
                "open": close,
                "high": close + 1.0,
                "low": close - 1.0,
                "close": close,
                "volume": 1_000_000,
            }
            for session, close in (
                (date(2026, 7, 30), 100.0),
                (date(2026, 7, 31), 101.0),
            )
        )
        for symbol in ("AAPL", "MSFT")
    }
    market_data.apply_validated_batch(
        manifest,
        sanitize_payload(manifest, "fixture", rows, ("AAPL", "MSFT")),
        ingestion_id="raw-current",
        observed_at=NOW,
    )
    connection = market_data._connect()
    try:
        connection.execute(
            """
            INSERT INTO provider_adjusted_close_current
            SELECT listing_id, provider, session_date, close,
                   sha256(concat_ws('|', listing_id, CAST(session_date AS VARCHAR), close)), ?
            FROM raw_daily_bar_current WHERE session_date = '2026-07-30'
            """,
            [NOW.replace(tzinfo=None)],
        )
    finally:
        connection.close()

    assert market_data.manifest_raw_through(manifest) == date(2026, 7, 31)
    assert market_data.manifest_provider_adjusted_through(manifest) == date(2026, 7, 30)


def test_missing_adjusted_target_is_an_append_even_when_raw_target_already_exists(
    tmp_path: Path,
) -> None:
    manifest, market_data, _, _ = _maintenance_workspace(tmp_path)
    rows = tuple(
        {
            "session_date": session.isoformat(),
            "open": close,
            "high": close + 1.0,
            "low": close - 1.0,
            "close": close,
            "volume": 1_000_000,
        }
        for session, close in (
            (date(2026, 7, 29), 100.0),
            (date(2026, 7, 30), 101.0),
            (date(2026, 7, 31), 102.0),
        )
    )
    market_data.apply_validated_batch(
        manifest,
        sanitize_payload(manifest, "fixture", {"AAPL": rows}, ("AAPL",)),
        ingestion_id="raw-current-adjusted-stale",
        observed_at=NOW,
    )
    connection = market_data._connect()
    try:
        connection.execute(
            """
            INSERT INTO provider_adjusted_close_current
            SELECT listing_id, provider, session_date, close,
                   sha256(concat_ws('|', listing_id, CAST(session_date AS VARCHAR), close)), ?
            FROM raw_daily_bar_current WHERE session_date < '2026-07-31'
            """,
            [NOW.replace(tzinfo=None)],
        )
    finally:
        connection.close()

    class FixtureProvider:
        name = "fixture"

        def fetch_hydration(self, *, listing_id, provider_symbol, start, end):
            del provider_symbol
            observed = tuple(
                row for row in rows if start <= date.fromisoformat(str(row["session_date"])) <= end
            )
            return HydrationEvidence(
                daily_rows=observed,
                actions=(),
                adjusted_closes=tuple(
                    ProviderAdjustedClosePoint(
                        listing_id=listing_id,
                        provider=self.name,
                        session_date=date.fromisoformat(str(row["session_date"])),
                        adjusted_close=float(row["close"]),
                    )
                    for row in observed
                ),
            )

    outcome = CurrentUniverseMaintenance(
        store=market_data,
        manifest=manifest,
        provider=FixtureProvider(),
        as_of_session=date(2026, 7, 31),
        max_workers=1,
        mutation_gate=WorkspaceMutationGate(),
    ).run(observed_at=NOW)

    listing = market_data.current_universe_maintenance_listings(outcome.maintenance_id)[0]
    assert (outcome.updated, outcome.failed) == (1, 0)
    assert listing.state == "UPDATED"
    assert market_data.manifest_provider_adjusted_through(manifest) == date(2026, 7, 31)


def test_failed_listing_gets_one_new_bounded_attempt_then_exactly_reuses(
    tmp_path: Path,
) -> None:
    manifest, market_data, _, _ = _maintenance_workspace(tmp_path)
    initial_rows = tuple(
        {
            "session_date": session.isoformat(),
            "open": close,
            "high": close + 1.0,
            "low": close - 1.0,
            "close": close,
            "volume": 1_000_000,
        }
        for session, close in (
            (date(2026, 7, 29), 100.0),
            (date(2026, 7, 30), 101.0),
        )
    )
    market_data.apply_validated_batch(
        manifest,
        sanitize_payload(manifest, "fixture", {"AAPL": initial_rows}, ("AAPL",)),
        ingestion_id="initial",
        observed_at=NOW,
    )

    class RecoveringProvider:
        name = "fixture"

        def __init__(self) -> None:
            self.calls = 0

        def fetch_hydration(self, *, listing_id, provider_symbol, start, end):
            del provider_symbol
            self.calls += 1
            rows = tuple(
                {
                    "session_date": session.isoformat(),
                    "open": close,
                    "high": close + 1.0,
                    "low": close - 1.0,
                    "close": close,
                    "volume": (1_000_000 if self.calls > 1 else 1_000_000.5),
                }
                for session, close in (
                    (date(2026, 7, 29), 100.0),
                    (date(2026, 7, 30), 101.0),
                    (date(2026, 7, 31), 102.0),
                )
                if start <= session <= end
            )
            return HydrationEvidence(
                daily_rows=rows,
                actions=(),
                adjusted_closes=tuple(
                    ProviderAdjustedClosePoint(
                        listing_id=listing_id,
                        provider=self.name,
                        session_date=date.fromisoformat(str(row["session_date"])),
                        adjusted_close=float(row["close"]),
                    )
                    for row in rows
                ),
            )

    provider = RecoveringProvider()
    progress = []
    maintenance = CurrentUniverseMaintenance(
        store=market_data,
        manifest=manifest,
        provider=provider,
        as_of_session=date(2026, 7, 31),
        max_workers=1,
        mutation_gate=WorkspaceMutationGate(),
        progress_sink=progress.append,
    )

    first = maintenance.run(observed_at=NOW)
    assert first.status is CurrentUniverseMaintenanceStatus.COMPLETED
    assert first.failed == 1
    failed = market_data.current_universe_maintenance_listings(first.maintenance_id)[0]
    assert (failed.state, failed.attempt_count) == ("FAILED", 1)

    second = maintenance.run(observed_at=NOW + timedelta(minutes=5))
    assert second.status is CurrentUniverseMaintenanceStatus.COMPLETED
    assert (second.updated, second.failed) == (1, 0)
    recovered = market_data.current_universe_maintenance_listings(second.maintenance_id)[0]
    assert (recovered.state, recovered.attempt_count) == ("UPDATED", 2)

    third = maintenance.run(observed_at=NOW + timedelta(minutes=10))
    assert third.status is CurrentUniverseMaintenanceStatus.COMPLETED
    assert provider.calls == 2
    assert progress[-1].status == "REUSED_EXACT"
    assert progress[-1].completed_units == progress[-1].total_units == 1


def test_failed_listing_stops_after_two_bounded_attempts(tmp_path: Path) -> None:
    """Control: Failed listing stops after two bounded attempts."""
    manifest, market_data, _, _ = _maintenance_workspace(tmp_path)
    seed_action_audit_rows(
        market_data, manifest, (date(2026, 7, 29), date(2026, 7, 30)), observed_at=NOW
    )

    class InvalidProvider:
        name = "fixture"

        def __init__(self) -> None:
            self.calls = 0

        def fetch_hydration(self, *, listing_id, provider_symbol, start, end):
            del provider_symbol
            self.calls += 1
            invalid = (
                {
                    "session_date": date(2026, 7, 31).isoformat(),
                    "open": 100.0,
                    "high": 101.0,
                    "low": 99.0,
                    "close": 100.0,
                    "volume": 1_000_000.5,
                },
            )
            return HydrationEvidence(
                daily_rows=invalid,
                actions=(),
                adjusted_closes=(
                    ProviderAdjustedClosePoint(
                        listing_id=listing_id,
                        provider=self.name,
                        session_date=date(2026, 7, 31),
                        adjusted_close=100.0,
                    ),
                ),
            )

    provider = InvalidProvider()
    maintenance = CurrentUniverseMaintenance(
        store=market_data,
        manifest=manifest,
        provider=provider,
        as_of_session=date(2026, 7, 31),
        max_workers=1,
        mutation_gate=WorkspaceMutationGate(),
    )
    for minutes in (0, 5, 10):
        outcome = maintenance.run(observed_at=NOW + timedelta(minutes=minutes))
    listing = market_data.current_universe_maintenance_listings(outcome.maintenance_id)[0]
    assert (listing.state, listing.attempt_count) == ("FAILED", 2)
    assert provider.calls == 2


def test_interrupted_pending_listing_at_attempt_limit_is_not_fetched(
    tmp_path: Path,
) -> None:
    manifest, market_data, _, _ = _maintenance_workspace(tmp_path)

    class ExplodingProvider:
        name = "fixture"

        def fetch_hydration(self, **_kwargs):
            raise AssertionError("an exhausted interrupted listing reached the Provider")

    maintenance = CurrentUniverseMaintenance(
        store=market_data,
        manifest=manifest,
        provider=ExplodingProvider(),
        as_of_session=date(2026, 7, 31),
        max_workers=1,
        mutation_gate=WorkspaceMutationGate(),
    )
    maintenance.admit(observed_at=NOW)
    for minute in (0, 1):
        market_data.begin_current_universe_maintenance_listing_attempt(
            maintenance_id=maintenance.maintenance_id,
            listing_ids=("listing-aapl",),
            observed_at=NOW + timedelta(minutes=minute),
        )
    # A set naming a listing the run does not hold is refused whole: nothing counted or updated.
    run = {"maintenance_id": maintenance.maintenance_id, "observed_at": NOW}
    named = ("listing-aapl", "listing-absent")
    with pytest.raises(ValueError, match="maintenance listing is not pending"):
        market_data.begin_current_universe_maintenance_listing_attempt(listing_ids=named, **run)
    with pytest.raises(ValueError, match="maintenance listing does not exist"):
        market_data._complete_maintenance_listings(
            [(listing, date(2026, 7, 31), {}) for listing in named], **run
        )

    outcome = maintenance.run(observed_at=NOW + timedelta(minutes=2))

    assert outcome.status is CurrentUniverseMaintenanceStatus.COMPLETED
    listing = market_data.current_universe_maintenance_listings(maintenance.maintenance_id)[0]
    assert listing.state == "FAILED"
    assert listing.attempt_count == 2
    assert listing.failure_code == ("data.listing_attempt_budget_exhausted_after_interruption")


def _two_exhausted_listings(tmp_path: Path):
    """Both names past the attempt budget, failed by a stale payload, with raw history."""

    manifest, market_data, _, _ = _maintenance_workspace(
        tmp_path, eligible_listing_ids=("listing-aapl", "listing-msft")
    )
    rows = tuple(
        {
            "session_date": session.isoformat(),
            "open": 100.0,
            "high": 101.0,
            "low": 99.0,
            "close": 100.0,
            "volume": 1_000_000,
        }
        for session in (date(2026, 7, 29), date(2026, 7, 30))
    )
    market_data.apply_validated_batch(
        manifest,
        sanitize_payload(manifest, "fixture", {"AAPL": rows, "MSFT": rows}, ("AAPL", "MSFT")),
        ingestion_id="initial",
        observed_at=NOW,
    )

    class CountingProvider:
        name = "fixture"

        def __init__(self) -> None:
            self.calls: list[str] = []
            self.stale: set[str] = set()

        def fetch_hydration(self, *, listing_id, provider_symbol, start, end):
            del provider_symbol
            self.calls.append(listing_id)
            sessions = (date(2026, 7, 29), date(2026, 7, 30), date(2026, 7, 31))
            if listing_id in self.stale:
                sessions = sessions[:2]  # a stale payload: nothing for the session
            rows = tuple(
                {
                    "session_date": session.isoformat(),
                    "open": 100.0,
                    "high": 101.0,
                    "low": 99.0,
                    "close": 100.0,
                    "volume": 1_000_000,
                }
                for session in sessions
                if start <= session <= end
            )
            return HydrationEvidence(
                daily_rows=rows,
                actions=(),
                adjusted_closes=tuple(
                    ProviderAdjustedClosePoint(
                        listing_id=listing_id,
                        provider=self.name,
                        session_date=date.fromisoformat(str(row["session_date"])),
                        adjusted_close=float(row["close"]),
                    )
                    for row in rows
                ),
            )

    provider = CountingProvider()

    def runner(**grants):
        return CurrentUniverseMaintenance(
            store=market_data,
            manifest=manifest,
            provider=provider,
            as_of_session=date(2026, 7, 31),
            max_workers=1,
            mutation_gate=WorkspaceMutationGate(),
            retry_grants=grants,
        )

    seed = runner()
    seed.admit(observed_at=NOW)
    for listing_id in ("listing-aapl", "listing-msft"):
        for minute in (0, 1):
            market_data.begin_current_universe_maintenance_listing_attempt(
                maintenance_id=seed.maintenance_id,
                listing_ids=(listing_id,),
                observed_at=NOW + timedelta(minutes=minute),
            )
        market_data.update_current_universe_maintenance_listing(
            maintenance_id=seed.maintenance_id,
            listing_id=listing_id,
            state="FAILED",
            failure_code="data.maintenance_stale_payload",
            observed_at=NOW + timedelta(minutes=2),
        )
    market_data.set_current_universe_maintenance_lifecycle(
        seed.maintenance_id, lifecycle="COMPLETED", observed_at=NOW + timedelta(minutes=2)
    )
    return market_data, provider, runner, seed.maintenance_id


def _listing_states(market_data: MarketDataRepository, maintenance_id: str):
    return {
        item.listing_id: (
            item.state,
            item.attempt_count,
            item.failure_code,
            None if item.retry_grant is None else ("held" if item.retry_grant.held else "consumed"),
        )
        for item in market_data.current_universe_maintenance_listings(maintenance_id)
    }


def test_granted_retry_survives_the_batch_boundary_and_a_restart(tmp_path: Path) -> None:
    """Granted retry survives the batch boundary and a restart."""

    market_data, provider, runner, maintenance_id = _two_exhausted_listings(tmp_path)
    wait = NOW + timedelta(minutes=7)
    grants = {
        "listing-aapl": ("1" * 64, wait),
        "listing-msft": ("2" * 64, wait),
    }
    first = runner(**grants).run(observed_at=NOW + timedelta(minutes=8), work_budget=1)
    assert first.status is CurrentUniverseMaintenanceStatus.RUNNING
    assert provider.calls == ["listing-aapl"]
    assert _listing_states(market_data, maintenance_id) == {
        "listing-aapl": ("UPDATED", 3, None, "consumed"),
        "listing-msft": ("PENDING", 2, None, "held"),
    }
    # A fresh owner, and a cycle whose own view names no grant at all: the
    # row's held grant is the authority.
    second = runner().run(observed_at=NOW + timedelta(minutes=9), work_budget=1)
    assert second.status is CurrentUniverseMaintenanceStatus.COMPLETED
    assert provider.calls == ["listing-aapl", "listing-msft"]
    assert _listing_states(market_data, maintenance_id) == {
        "listing-aapl": ("UPDATED", 3, None, "consumed"),
        "listing-msft": ("UPDATED", 3, None, "consumed"),
    }
    # The same waits grant nothing again: exact reuse, no fetch.
    third = runner(**grants).run(observed_at=NOW + timedelta(minutes=10))
    assert third.status is CurrentUniverseMaintenanceStatus.COMPLETED
    assert provider.calls == ["listing-aapl", "listing-msft"]


def test_a_consumed_grant_is_not_spent_again_and_a_new_wait_grants_once_more(
    tmp_path: Path,
) -> None:
    """recovery: a begun granted attempt is never re-granted, a new wait grants one more, and a
    member still stale keeps its stop, its cause naming the listing, last bar and session."""

    market_data, provider, runner, maintenance_id = _two_exhausted_listings(tmp_path)
    provider.stale = {"listing-msft"}
    wait = NOW + timedelta(minutes=7)
    grants = {"listing-msft": ("2" * 64, wait)}
    outcome = runner(**grants).run(observed_at=NOW + timedelta(minutes=8))
    assert outcome.status is CurrentUniverseMaintenanceStatus.COMPLETED
    assert provider.calls == ["listing-msft"]
    assert _listing_states(market_data, maintenance_id)["listing-msft"] == (
        "FAILED",
        3,
        "data.maintenance_stale_payload",
        "consumed",
    )
    (row,) = market_data.current_universe_maintenance_listings(maintenance_id)[1:]
    cause = row.change_document["failure_cause"]
    assert (cause["unit"], cause["sanitizer_code"]) == ("MSFT", "STALE_PAYLOAD"), cause
    assert "2026-07-30" in cause["detail"] and "2026-07-31" in cause["detail"], cause
    for minute in (9, 10):  # the same wait, a later cycle and a fresh owner
        again = runner(**grants).run(observed_at=NOW + timedelta(minutes=minute))
        assert again.status is CurrentUniverseMaintenanceStatus.COMPLETED
        assert provider.calls == ["listing-msft"]
    assert _listing_states(market_data, maintenance_id)["listing-msft"][1] == 3
    # A second confirmed wait: one more attempt, then the Provider recovers.
    provider.stale = set()
    second_wait = {"listing-msft": ("2" * 64, NOW + timedelta(minutes=15))}
    recovered = runner(**second_wait).run(observed_at=NOW + timedelta(minutes=16))
    assert recovered.status is CurrentUniverseMaintenanceStatus.COMPLETED
    assert provider.calls == ["listing-msft", "listing-msft"]
    assert _listing_states(market_data, maintenance_id)["listing-msft"] == (
        "UPDATED",
        4,
        None,
        "consumed",
    )
    # Interrupted after the granted attempt began: the grant is spent, the
    # existing exhaustion rule applies, and the Provider is not reached.
    third_wait = {"listing-aapl": ("1" * 64, NOW + timedelta(minutes=20))}
    market_data.requeue_failed_current_universe_maintenance_listings(
        maintenance_id=maintenance_id,
        maximum_attempts=2,
        retry_grants=third_wait,
        observed_at=NOW + timedelta(minutes=21),
    )
    market_data.begin_current_universe_maintenance_listing_attempt(
        maintenance_id=maintenance_id,
        listing_ids=("listing-aapl",),
        observed_at=NOW + timedelta(minutes=21),
    )
    interrupted = runner(**third_wait).run(observed_at=NOW + timedelta(minutes=22))
    assert interrupted.status is CurrentUniverseMaintenanceStatus.COMPLETED
    assert provider.calls == ["listing-msft", "listing-msft"]
    assert _listing_states(market_data, maintenance_id)["listing-aapl"] == (
        "FAILED",
        3,
        "data.listing_attempt_budget_exhausted_after_interruption",
        "consumed",
    )
    # Non-retryable now: a fresh wait cannot reopen it.
    fourth_wait = {"listing-aapl": ("1" * 64, NOW + timedelta(minutes=30))}
    assert (
        market_data.requeue_failed_current_universe_maintenance_listings(
            maintenance_id=maintenance_id,
            maximum_attempts=2,
            excluded_failure_codes=("data.listing_attempt_budget_exhausted_after_interruption",),
            retry_grants=fourth_wait,
            observed_at=NOW + timedelta(minutes=31),
        )
        == ()
    )


def test_a_table_written_before_grants_reads_without_one_and_is_not_migrated_by_reading(
    tmp_path: Path,
) -> None:
    """A table written before grants reads without one and is not migrated by reading."""

    market_data, provider, runner, maintenance_id = _two_exhausted_listings(tmp_path)
    connection = market_data.database.connect(read_only=False)
    try:
        for column in (
            "retry_grant_consumed_at",
            "retry_grant_wait_until",
            "retry_grant_receipt_hash",
        ):
            connection.execute(
                f"ALTER TABLE current_universe_maintenance_listing DROP COLUMN {column}"
            )
    finally:
        connection.close()

    def columns() -> set[str]:
        handle = market_data.database.connect(read_only=True)
        try:
            return {
                str(row[1])
                for row in handle.execute(
                    "PRAGMA table_info('current_universe_maintenance_listing')"
                ).fetchall()
            }
        finally:
            handle.close()

    before = columns()
    assert "retry_grant_receipt_hash" not in before and "attempt_count" in before
    assert _listing_states(market_data, maintenance_id) == {
        "listing-aapl": ("FAILED", 2, "data.maintenance_stale_payload", None),
        "listing-msft": ("FAILED", 2, "data.maintenance_stale_payload", None),
    }
    assert columns() == before
    # Over the old table, the budget still governs: nothing is granted,
    # nothing is fetched, both units are exhausted.
    exhausted = runner().run(observed_at=NOW + timedelta(minutes=8))
    assert exhausted.status is CurrentUniverseMaintenanceStatus.COMPLETED
    assert provider.calls == []
    # The runner's admission upgraded the table; a granted wait is now held
    # on the row and spent by the attempt, exactly as on a new workspace.
    assert "retry_grant_receipt_hash" in columns()
    wait = NOW + timedelta(minutes=9)
    granted = runner(**{"listing-aapl": ("1" * 64, wait)}).run(
        observed_at=NOW + timedelta(minutes=10)
    )
    assert granted.status is CurrentUniverseMaintenanceStatus.COMPLETED
    assert provider.calls == ["listing-aapl"]
    assert _listing_states(market_data, maintenance_id)["listing-aapl"] == (
        "UPDATED",
        3,
        None,
        "consumed",
    )
    # Half a grant is no grant: a receipt whose wait is missing exempts nothing.
    connection = market_data.database.connect(read_only=False)
    try:
        connection.execute(
            """
            UPDATE current_universe_maintenance_listing
            SET state = 'FAILED', failure_code = 'data.maintenance_stale_payload',
                retry_grant_receipt_hash = ?, retry_grant_wait_until = NULL,
                retry_grant_consumed_at = NULL
            WHERE maintenance_id = ? AND listing_id = 'listing-msft'
            """,
            ["2" * 64, maintenance_id],
        )
    finally:
        connection.close()
    assert _listing_states(market_data, maintenance_id)["listing-msft"] == (
        "FAILED",
        2,
        "data.maintenance_stale_payload",
        None,
    )
    half = runner().run(observed_at=NOW + timedelta(minutes=11))
    assert half.status is CurrentUniverseMaintenanceStatus.COMPLETED
    assert provider.calls == ["listing-aapl"]


def test_listing_authorization_reuses_verified_unaffected_prefix(tmp_path: Path) -> None:
    manifest, market_data, _, _ = _maintenance_workspace(
        tmp_path, eligible_listing_ids=("listing-aapl", "listing-msft")
    )
    base_id = current_universe_maintenance_id(
        manifest,
        as_of_session=date(2026, 7, 31),
    )
    market_data.admit_current_universe_maintenance(
        manifest,
        maintenance_id=base_id,
        as_of_session=date(2026, 7, 31),
        observed_at=NOW,
    )
    documents = {}
    for listing_id in ("listing-aapl", "listing-msft"):
        document = {
            "listing_id": listing_id,
            "audit_scope": "ROLLING",
            "history_start": "2026-07-01",
            "history_end": "2026-07-31",
            "provider_receipt_hash": canonical_hash([listing_id, "provider"]),
        }
        documents[listing_id] = document
        market_data.update_current_universe_maintenance_listing(
            maintenance_id=base_id,
            listing_id=listing_id,
            state="UPDATED",
            raw_through=date(2026, 7, 31),
            change_document=document,
            observed_at=NOW,
        )

    authorized = CurrentUniverseMaintenance(
        store=market_data,
        manifest=manifest,
        provider=SimpleNamespace(name="fixture"),
        as_of_session=date(2026, 7, 31),
        max_workers=1,
        full_audit_listing_ids=frozenset({"listing-msft"}),
        mutation_gate=WorkspaceMutationGate(),
    )
    authorized.admit(observed_at=NOW + timedelta(minutes=1))
    authorized.admit(observed_at=NOW + timedelta(minutes=2))

    by_listing = {
        item.listing_id: item
        for item in market_data.current_universe_maintenance_listings(authorized.maintenance_id)
    }
    assert by_listing["listing-aapl"].state == "UPDATED"
    assert by_listing["listing-aapl"].attempt_count == 0
    assert by_listing["listing-aapl"].change_document == documents["listing-aapl"]
    assert by_listing["listing-msft"].state == "PENDING"
    assert by_listing["listing-msft"].change_document is None


def test_reused_change_document_does_not_advance_action_audit_chain(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    manifest, market_data, feature_state, panel_state = _maintenance_workspace(tmp_path)
    mutation_gate = WorkspaceMutationGate()
    registry = DuckDbWorkspaceMaintenanceRegistry(market_data.path, gate=mutation_gate)
    coordinator = WorkspaceMaintenanceCoordinator(
        market_data=market_data,
        feature_state=feature_state,
        panel_state=panel_state,
        manifest=manifest,
        provider=SimpleNamespace(name="fixture"),
        mutation_gate=mutation_gate,
        readiness_gate=SimpleNamespace(),
        feature_foundation=SimpleNamespace(catalog=FeatureCatalog.load()),
        registry=registry,
    )
    document = {
        "listing_id": "listing-aapl",
        "audit_scope": "FULL",
        "history_start": "2026-07-01",
        "history_end": "2026-07-31",
        "new_session_start": "2026-07-31",
        "new_sessions": ["2026-07-31"],
        "raw_correction_start": None,
        "raw_correction_sessions": [],
        "action_correction_start": None,
        "adjusted_return_change_sessions": ["2026-07-31"],
        "window_action_hash": "1" * 64,
        "action_set_hash": "2" * 64,
        "raw_evidence_hash": "3" * 64,
        "mapping_revision": "4" * 64,
        "provider_receipt_hash": "5" * 64,
    }
    request = _request()

    # A routine refresh, or a whole read the person asked for, gives the rule nothing to record.
    audited: list[dict[str, str]] = []
    coordinator.diagnose = SimpleNamespace(audit=audited.append)
    first = coordinator._record_change_set(
        (document,), request=request, granted=("listing-aapl",), observed_at=NOW
    )
    first_receipt = registry.latest_action_audit("listing-aapl", "fixture")
    second = coordinator._record_change_set(
        (document,),
        request=request,
        granted=("listing-aapl",),
        observed_at=NOW + timedelta(minutes=1),
    )
    assert audited == []
    second_receipt = registry.latest_action_audit("listing-aapl", "fixture")

    assert first == second
    assert first_receipt is not None
    assert second_receipt is not None
    assert second_receipt.receipt_hash == first_receipt.receipt_hash
    monkeypatch.setattr(
        market_data,
        "full_action_audit_receipt_hashes",
        lambda hashes: frozenset(hashes),
    )
    assert (
        coordinator._pending_authorized_full_audit_listing_ids(
            request,
            ("listing-aapl",),
        )
        == ()
    )

    changed_policy = WorkspaceMaintenanceRequest.create(
        market_profile_id=request.market_profile_id,
        target_market_session=request.target_market_session,
        knowledge_cutoff_at=request.knowledge_cutoff_at,
        trigger=request.trigger,
        membership_revision=request.membership_revision,
        data_policy_hash="9" * 64,
        feature_policy_hash=request.feature_policy_hash,
        full_history_listing_ids=("listing-aapl",),
    )
    assert coordinator._pending_authorized_full_audit_listing_ids(
        changed_policy,
        ("listing-aapl",),
    ) == ("listing-aapl",)


def test_rolling_provider_receipt_cannot_be_laundered_into_full_audit_anchor(
    tmp_path: Path,
) -> None:
    """Control: Rolling provider receipt cannot be laundered into full audit anchor."""
    manifest, market_data, feature_state, panel_state = _maintenance_workspace(tmp_path)
    sessions = (
        date(2026, 7, 1),
        date(2026, 7, 2),
        date(2026, 7, 29),
        date(2026, 7, 30),
    )
    seed_action_audit_rows(market_data, manifest, sessions, observed_at=NOW)
    rolling_receipt, _counts = audit_one(
        market_data,
        manifest,
        listing_id="listing-aapl",
        provider="fixture",
        actions=(),
        adjusted_closes=tuple(
            ProviderAdjustedClosePoint(
                listing_id="listing-aapl",
                provider="fixture",
                session_date=session,
                adjusted_close=100.0,
            )
            for session in sessions[-2:]
        ),
        history_start=sessions[-2],
        history_end=sessions[-1],
        requested_as_of=sessions[-1],
        observed_at=NOW,
    )
    verification = dict(
        listing_id="listing-aapl", provider="fixture", requested_as_of=sessions[-1], now=NOW
    )
    assert market_data.reusable_action_audit_receipt(manifest, **verification) is None
    assert (
        market_data.verified_action_audit_receipt(
            manifest, receipt_hash=rolling_receipt.receipt_hash, **verification
        )
        == rolling_receipt
    )
    assert (
        market_data.verified_action_audit_receipt(manifest, receipt_hash="f" * 64, **verification)
        is None
    )
    # The exact receipt identity matters as well as matching the current bytes.
    with market_data._connect() as connection:
        connection.execute(
            "UPDATE action_audit_receipt SET max_adjusted_close_difference_bps = ? "
            "WHERE receipt_hash = ?",
            [rolling_receipt.max_adjusted_close_difference_bps + 1, rolling_receipt.receipt_hash],
        )
    try:
        assert (
            market_data.verified_action_audit_receipt(
                manifest, receipt_hash=rolling_receipt.receipt_hash, **verification
            )
            is None
        )
    finally:
        with market_data._connect() as connection:
            connection.execute(
                "UPDATE action_audit_receipt SET max_adjusted_close_difference_bps = ? "
                "WHERE receipt_hash = ?",
                [rolling_receipt.max_adjusted_close_difference_bps, rolling_receipt.receipt_hash],
            )
    mutation_gate = WorkspaceMutationGate()
    registry = DuckDbWorkspaceMaintenanceRegistry(market_data.path, gate=mutation_gate)
    polluted = ActionAuditChainReceipt.create(
        listing_id="listing-aapl",
        provider="fixture",
        audit_scope=ActionAuditScope.FULL,
        previous_receipt_hash=None,
        full_anchor_receipt_hash=None,
        history_start=rolling_receipt.history_start,
        history_end=rolling_receipt.history_end,
        covered_through_session=rolling_receipt.requested_as_of,
        window_action_hash=rolling_receipt.action_set_hash,
        action_set_hash=rolling_receipt.action_set_hash,
        raw_evidence_hash=rolling_receipt.raw_evidence_hash,
        mapping_revision=rolling_receipt.mapping_revision,
        data_policy_hash="incorrect-full-anchor-fixture",
        provider_receipt_hash=rolling_receipt.receipt_hash,
        observed_at=NOW,
    )
    registry.record_action_audit(polluted)
    coordinator = WorkspaceMaintenanceCoordinator(
        market_data=market_data,
        feature_state=feature_state,
        panel_state=panel_state,
        manifest=manifest,
        provider=SimpleNamespace(name="fixture"),
        mutation_gate=mutation_gate,
        readiness_gate=SimpleNamespace(),
        feature_foundation=SimpleNamespace(catalog=FeatureCatalog.load(), progress_sink=None),
        registry=registry,
    )

    required = coordinator._required_full_audit_listing_ids(
        NOW,
        as_of_session=date(2026, 7, 31),
        progress_operation_id="full-audit-preflight-fixture",
    )

    assert required == ("listing-aapl",)


def test_a_batched_action_audit_keeps_every_per_event_outcome(tmp_path: Path) -> None:
    """Control: Batched action audit keeps every per event outcome."""

    manifest, market_data, _, _ = _maintenance_workspace(tmp_path)
    sessions = tuple(date(2026, 7, 20) + timedelta(days=offset) for offset in range(5))
    seed_action_audit_rows(market_data, manifest, sessions, observed_at=NOW)
    adjusted = tuple(
        ProviderAdjustedClosePoint(
            listing_id="listing-aapl", provider="fixture", session_date=s, adjusted_close=100.0
        )
        for s in sessions
    )

    def event(session: date, kind: str, **values) -> CorporateActionEvent:
        return CorporateActionEvent(
            listing_id="listing-aapl",
            provider="fixture",
            effective_date=session,
            action_kind=kind,
            **values,
        )

    def audit(actions, *, seconds: int):
        return audit_one(
            market_data,
            manifest,
            listing_id="listing-aapl",
            provider="fixture",
            actions=actions,
            adjusted_closes=adjusted,
            history_start=sessions[0],
            history_end=sessions[-1],
            requested_as_of=sessions[-1],
            observed_at=NOW + timedelta(seconds=seconds),
        )

    first = (
        event(sessions[1], "CASH_DIVIDEND", cash_amount=1.0),
        event(sessions[2], "SPLIT", new_shares_per_old_share=2.0),
        event(sessions[3], "CASH_DIVIDEND", cash_amount=0.5),
    )
    _receipt, counts = audit(first, seconds=0)
    assert counts == {"inserted": 3, "corrected": 0, "retracted": 0}
    assert market_data.actions("listing-aapl") == first
    # The same observation again: nothing moves.
    _receipt, counts = audit(first, seconds=1)
    assert counts == {"inserted": 0, "corrected": 0, "retracted": 0}
    # One corrected, one absent (retracted), one new.
    second = (
        event(sessions[1], "CASH_DIVIDEND", cash_amount=1.25),
        event(sessions[2], "SPLIT", new_shares_per_old_share=2.0),
        event(sessions[4], "CASH_DIVIDEND", cash_amount=0.75),
    )
    _receipt, counts = audit(second, seconds=2)
    assert counts == {"inserted": 1, "corrected": 1, "retracted": 1}
    assert market_data.actions("listing-aapl") == second
    # The retracted event observed again: restored, not inserted.
    _receipt, counts = audit((*second, first[2]), seconds=3)
    assert counts == {"inserted": 0, "corrected": 1, "retracted": 0}
    assert set(market_data.actions("listing-aapl")) == {*second, first[2]}


@pytest.mark.parametrize(
    ("case", "error_type", "failure"),
    [
        ("rolling-only", ActionAuditScopeInsufficient, None),
        ("rolling", ActionAuditScopeInsufficient, "data.action_audit_invalid"),
        ("due", None, None),
        ("full", ActionAuditScopeInsufficient, "data.action_audit_invalid"),
        ("invalid", ValueError, "data.action_audit_invalid"),
        ("held-close-restated", None, None),
        ("held-close-missing", None, "data.provider_adjusted_series_incomplete"),
        ("re-sent", None, None),
    ],
    ids=(
        "rolling-only",
        "rolling",
        "due",
        "full",
        "invalid",
        "held-close-restated",
        "held-close-missing",
        "re-sent",
    ),
)
def test_rolling_action_ambiguity_uses_one_full_history_hydration(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    case: str,
    error_type: type[ValueError] | None,
    failure: str | None,
) -> None:
    """An ambiguous audit or a held session's restated adjusted close reads the whole history,
    and a refusal of that records its cause; a window re-sent as stored updates alone. One whose
    evidence is due is read whole at once, and once more where it is still due after its run."""
    manifest, market_data, sessions = _longer_than_a_window(tmp_path, monkeypatch)
    provider = _RecordingProvider("listing-aapl" if case == "held-close-restated" else "")
    if error_type is not None:
        refuse, audit = Mock(side_effect=error_type("recorded audit mismatch")), None
        if case == "rolling-only":  # the whole history explains what a short window cannot
            audit = market_data.complete_action_audit
            refuse = Mock(
                side_effect=lambda manifest, observation, **rest: (
                    audit(manifest, observation, **rest)
                    if observation.history_start == sessions[0]
                    else refuse.refusal()
                )
            )
            refuse.refusal.side_effect = error_type("rolling session-set ambiguity")
        monkeypatch.setattr(market_data, "complete_action_audit", refuse)
    if case == "held-close-missing":  # before the window, so no answer fills it
        with closing(market_data._connect()) as connection:
            connection.execute(
                "DELETE FROM provider_adjusted_close_current WHERE session_date = ?", [sessions[3]]
            )
    whole = frozenset({"listing-aapl"})
    maintenance = CurrentUniverseMaintenance(
        store=market_data,
        manifest=manifest,
        provider=provider,
        as_of_session=date(2026, 7, 31),
        max_workers=1,
        mutation_gate=WorkspaceMutationGate(),
        full_audit_listing_ids=whole if case == "full" else frozenset(),
        full_history_required_listing_ids=whole if case == "due" else frozenset(),
    )
    outcome = maintenance.run(observed_at=NOW)

    listing = market_data.current_universe_maintenance_listings(outcome.maintenance_id)[0]
    assert (outcome.failed, listing.failure_code) == (int(failure is not None), failure)
    again = [sessions[0]] if case in ("rolling-only", "rolling", "held-close-restated") else []
    first = sessions[0] if case in ("full", "due") else date(2026, 6, 15)
    assert provider.starts == [first, *again]
    if case == "due":
        for _again in range(2):
            maintenance.run(observed_at=NOW)
        assert provider.starts == [first, first]
    if failure == "data.action_audit_invalid":
        cause = listing.change_document["failure_cause"]
        assert (cause["exception_type"], cause["detail"], cause["step"]) == (
            error_type.__name__,
            "recorded audit mismatch",
            "Corporate action audit",
        )


def _turn_signal() -> None:
    """A clockless job runs on its turn's signal, never before its due time, and once."""
    wake, called, calls = MaintenanceWakeController(), Event(), []

    def run_once() -> None:
        # A cycle hashes each payload and observes each source once.
        calls.append(bool(None not in (open_stage_digests(), open_source_role_acquisition())))
        called.set()

    host = MaintenanceBackgroundHost(wake=wake, run_once=run_once)
    host.start()
    try:
        wake.set_next_due(NOW)
        assert not wake.signal_due_work(NOW - timedelta(seconds=1))
        assert wake.signal_due_work(NOW)
        assert called.wait(1.0)
        assert calls == [True]
    finally:
        host.close()


def _timed_wake() -> None:
    """A job the process's timer wakes at its due time with no turn, and nothing once closed."""
    wake, called, calls = MaintenanceWakeController(), Event(), []

    def once() -> None:
        calls.append(1)
        wake.set_next_due(None)
        called.set()

    wake.set_next_due(datetime.now(UTC) + timedelta(milliseconds=50))
    host = MaintenanceBackgroundHost(wake=wake, run_once=once, clock=lambda: datetime.now(UTC))
    host.start()
    try:
        assert called.wait(2)
        assert calls == [1]
    finally:
        assert host.close()
    called.clear()
    wake.set_next_due(datetime.now(UTC))
    wake.event.set()
    assert not called.wait(0.05)


def _daily_update(asleep: timedelta) -> None:
    """A daily job armed for tomorrow, its clock moved to the due time and ``asleep`` past it."""
    now, ran, called = [NOW], [], Event()
    wake = MaintenanceWakeController()

    def once() -> None:
        ran.append(now[0])
        wake.set_next_due(now[0] + timedelta(days=1))  # the next due time, from the clock owner
        called.set()

    wake.set_next_due(NOW + timedelta(days=1))
    timers = Timers(recheck_seconds=0.01)  # a jumped wall clock is read again at once
    host = MaintenanceBackgroundHost(wake=wake, run_once=once, clock=lambda: now[0], timers=timers)
    host.start()
    try:
        assert not ran  # armed for tomorrow: nothing runs today
        now[0] = NOW + timedelta(days=1) + asleep
        assert called.wait(5)
    finally:
        assert host.close()
        timers.close()
    assert ran == [now[0]]  # once, never once for each day it slept through


def _follow(published: bool, chunk: bool = False, risk: bool = False) -> None:
    """A STATUS follow on a running Task whose Task Control row arrives, or never does; on a
    preparation, a hydration chunk's listings move it on. A Risk study offers its sealed returns
    while the same stage is still running."""
    task, reads, follow = uuid4(), [], cast(Any, PortfolioResearchOperations._moved_on)
    kind = PREPARATION_TASK_KIND if chunk else "research_experiment" if risk else "research"
    running, staged = (
        SimpleNamespace(
            lifecycle=TaskLifecycle.RUNNING,
            verified_stage_count=count,
            task_kind=kind,
            task_id=task,
        )
        for count in (0, int(not chunk and not risk))
    )
    answers, loaded = [running], [25]
    return_surface: list[tuple[Path, str] | None] = [None]

    def stage() -> None:  # the Task's own writer: its row lands, its subject is published
        answers.append(staged)
        if risk:
            return_surface[0] = Path("risk-returns"), "sealed-source"
        else:
            loaded.append(50)
        EVENTS.publish(("task", str(task)))

    def status(_task_id: object) -> SimpleNamespace:
        reads.append(answers[-1])
        if published and len(reads) == 1:
            Thread(target=stage).start()
        return reads[-1]

    host = SimpleNamespace(
        dispatcher=SimpleNamespace(status=status),
        preparation=SimpleNamespace(listings_loaded=lambda _task_id: loaded[-1]),
        experiments=SimpleNamespace(risk_returns=lambda _task_id: return_surface[0]),
    )
    host._strategy_returns_ready = MethodType(
        PortfolioResearchOperations._strategy_returns_ready, host
    )
    if published:
        begun = monotonic()
        moved = follow(host, task, running, 5.0)
        # A chunk moves the count the status body reads, not the projection returned.
        assert moved is staged or ((chunk or risk) and moved is running)
        assert monotonic() - begun < 3.0
        if risk:
            assert host._strategy_returns_ready(moved) and moved.verified_stage_count == 0
        else:
            assert loaded == [25, 50]
        assert len(reads) <= 2  # once subscribed, once on the event
        return
    begun = monotonic()
    assert follow(host, task, running, 0.3) is running
    assert 0.3 <= monotonic() - begun < 3.0  # answered at its deadline, the seen state
    assert reads == [running]  # no event, no read: a poll would read the Task each pause
    with (
        Events().subscribed(("task", str(task))) as never,
        pytest.raises(
            EventDeadline, match=rf"^events\.deadline: Task {task} had no event within 0\.05 s$"
        ),
    ):
        never.wait(0, timeout=0.05, what=f"Task {task}")


def _named_offer() -> None:
    """A wait naming the Strategy controls answers at once when the Risk returns were sealed
    after the caller's first read and before the wait subscribed: no baseline absorbs them."""
    task = uuid4()
    running = SimpleNamespace(
        lifecycle=TaskLifecycle.RUNNING,
        verified_stage_count=0,
        task_kind="research_experiment",
        task_id=task,
    )
    host = SimpleNamespace(
        dispatcher=SimpleNamespace(status=lambda _task_id: running),
        experiments=SimpleNamespace(risk_returns=lambda _task_id: (Path("returns"), "sealed")),
    )
    host._strategy_returns_ready = MethodType(
        PortfolioResearchOperations._strategy_returns_ready, host
    )
    host.offers = MethodType(PortfolioResearchOperations.offers, host)
    follow = cast(Any, PortfolioResearchOperations._moved_on)
    begun = monotonic()
    assert follow(host, task, running, 5.0, "strategy_controls") is running
    assert monotonic() - begun < 3.0


def _ended() -> None:
    """A follow on a Task that has ended answers at once, with no read and no wait."""
    done = SimpleNamespace(lifecycle=TaskLifecycle.SUCCEEDED, verified_stage_count=2)
    host = SimpleNamespace(dispatcher=SimpleNamespace(status=None))  # never read
    assert cast(Any, PortfolioResearchOperations._moved_on)(host, uuid4(), done, 5.0) is done


def _held_clock_supervision() -> None:
    """The Supervisor's pass comes each interval on the clock owner's time, even on a Host whose
    own clock is held at one moment (an as-of Host)."""
    passed = Event()
    host = SimpleNamespace(
        dispatcher=SimpleNamespace(
            clock=lambda: NOW,  # held: never reaches a next pass
            observe_while_awake=lambda action: action(),
        ),
        workspace_session=SimpleNamespace(workspace=Path("unwritten")),
    )
    supervisor = TaskSupervisor(cast(Any, host), interval=0.05)
    cast(Any, supervisor).supervise_once = lambda: passed.set() or ()
    supervisor.start()
    try:
        assert passed.wait(5)
    finally:
        supervisor.stop()


def _signal_during_check() -> None:
    """A timer signal that lands while the worker reads an early clock is kept for its next pass,
    never cleared with the early wake's: the job runs, not an hour later."""
    timers = Timers()
    timers.close()  # no timer thread reads this clock: the worker's reads alone
    reads, ran, wake = iter([NOW - timedelta(seconds=1)]), Event(), MaintenanceWakeController()

    def clock() -> datetime:
        early = next(reads, None)
        if early is None:
            return NOW
        wake.event.set()  # the timer fires at the due time while this early read is taken
        return early

    def once() -> None:
        wake.set_next_due(None)
        ran.set()

    wake.set_next_due(NOW)
    host = MaintenanceBackgroundHost(wake=wake, run_once=once, clock=clock, timers=timers)
    host.start()
    try:
        wake.event.set()  # an early signal: the held update's scheduling wakes the worker
        assert ran.wait(5)
    finally:
        assert host.close()


class _SetAfterTimeout(Event):
    """The worker's wake event whose first wait runs out its hour; the timer's set lands at the
    worker's next touch of the event, before that touch reads it."""

    def __init__(self) -> None:
        super().__init__()
        self._ran_out = self._landing = False

    def _land(self) -> None:
        if self._landing:
            self._landing = False
            self.set()

    def wait(self, timeout: float | None = None) -> bool:
        if not self._ran_out:
            self._ran_out = self._landing = True
            return False
        self._land()
        return super().wait(timeout)

    def is_set(self) -> bool:
        observed = super().is_set()
        self._land()
        return observed


def _signal_after_timeout() -> None:
    """A timer signal that lands just after a wait runs out its hour is kept: the timed-out wait
    reads and clears nothing, and the job runs at once, not an hour later."""
    timers = Timers()
    timers.close()  # no timer thread: the event's own landing is the timer's set
    ran, wake = Event(), MaintenanceWakeController()
    cast(Any, wake)._wake = _SetAfterTimeout()

    def once() -> None:
        wake.set_next_due(None)
        ran.set()

    wake.set_next_due(NOW)
    host = MaintenanceBackgroundHost(wake=wake, run_once=once, clock=lambda: NOW, timers=timers)
    host.start()
    try:
        assert ran.wait(5)
    finally:
        assert host.close()


@pytest.mark.parametrize(
    "case",
    [
        pytest.param(
            lambda: _daily_update(timedelta(0)), id="a daily update reaching its due time runs once"
        ),
        pytest.param(
            lambda: _daily_update(timedelta(days=3)),
            id="the Host asleep past a due time runs once at wake",
        ),
        pytest.param(lambda: _follow(True), id="a wait whose event arrives returns at once"),
        pytest.param(
            lambda: _follow(True, chunk=True),
            id="a wait on a preparation returns as a chunk's listings land",
        ),
        pytest.param(
            lambda: _follow(True, risk=True),
            id="a Risk wait returns when its sealed returns land before covariance",
        ),
        pytest.param(
            _named_offer, id="a wait naming an offer sealed before it subscribed answers at once"
        ),
        pytest.param(
            lambda: _follow(False),
            id="a wait whose event never arrives is refused by name at its deadline",
        ),
        pytest.param(_ended, id="a wait on a Task that has ended answers at once"),
        pytest.param(_signal_during_check, id="a timer signal during an early check is kept"),
        pytest.param(
            _signal_after_timeout, id="a timer signal just after a timed-out wait is kept"
        ),
        pytest.param(_held_clock_supervision, id="a pass comes due on the clock owner's time"),
        pytest.param(_turn_signal, id="a turn's signal runs a clockless job once, never early"),
        pytest.param(_timed_wake, id="the timer wakes a job with no turn, and nothing once closed"),
    ],
)
@pytest.mark.proves("execution.a_wait_ends_on_its_owners_event")
def test_waits_end_on_their_owners_event_and_periodic_jobs_on_the_one_timer(case) -> None:
    """Each wait ends on its owner's event and each periodic job wakes at its due time once. An
    outside provider's retry keeps its named backoff: its owner's unit proof,
    tests/unit/market_data_ops/sources/test_providers.py::test_a_rate_limited_retry_waits_longer_each_time_up_to_its_cap."""
    case()


def _restatement_bar(session: date, *, close: float) -> RawDailyBar:
    return RawDailyBar(
        listing_id="listing-aapl",
        provider="fixture",
        session_date=session,
        open=close,
        high=close + 1.0,
        low=close - 1.0,
        close=close,
        volume=1_000_000,
    )


def test_bounded_restatement_observation_is_pure_and_content_addressed() -> None:
    """Bounded restatement observation is pure and content addressed."""

    qualified = (
        _restatement_bar(date(2026, 7, 29), close=100.0),
        _restatement_bar(date(2026, 7, 30), close=101.0),
    )
    outside = (
        _restatement_bar(date(2026, 7, 28), close=97.0),
        replace(qualified[0], listing_id="listing-other"),
    )
    qualified_table = pa.Table.from_pylist([asdict(bar) for bar in (*outside, *qualified)])
    unchanged = audit_bounded_restatements(
        candidate_bars=qualified,
        qualified_bars=qualified_table,
        provider="fixture",
        listing_scope=("listing-aapl",),
        session_scope_start=date(2026, 7, 29),
        session_scope_end=date(2026, 7, 30),
    )
    assert unchanged.corrections == ()
    assert unchanged.exact_reuse_count == 2
    assert unchanged.qualified_scope_identity == unchanged.candidate_scope_identity

    corrected = audit_bounded_restatements(
        candidate_bars=(
            _restatement_bar(date(2026, 7, 29), close=100.5),
            qualified[1],
            _restatement_bar(date(2026, 7, 31), close=102.0),
        ),
        qualified_bars=qualified_table,
        provider="fixture",
        listing_scope=("listing-aapl",),
        session_scope_start=date(2026, 7, 29),
        session_scope_end=date(2026, 7, 31),
    )
    assert len(corrected.corrections) == 1
    observation = corrected.corrections[0]
    assert observation.session_date == date(2026, 7, 29)
    assert observation.classification == "PROVIDER_CORRECTION_OBSERVED"
    assert observation.prior_identity != observation.candidate_identity
    assert corrected.exact_reuse_count == 1
    assert corrected.new_session_count == 1
    assert corrected.qualified_scope_identity != corrected.candidate_scope_identity

    with pytest.raises(ValueError, match="explicit ordered listing scope"):
        audit_bounded_restatements(
            candidate_bars=qualified,
            qualified_bars=qualified_table,
            provider="fixture",
            listing_scope=(),
            session_scope_start=date(2026, 7, 29),
            session_scope_end=date(2026, 7, 30),
        )
    with pytest.raises(ValueError, match="session scope is reversed"):
        audit_bounded_restatements(
            candidate_bars=qualified,
            qualified_bars=qualified_table,
            provider="fixture",
            listing_scope=("listing-aapl",),
            session_scope_start=date(2026, 7, 30),
            session_scope_end=date(2026, 7, 29),
        )
    with pytest.raises(ValueError, match="duplicate rows"):
        audit_bounded_restatements(
            candidate_bars=(qualified[0], qualified[0]),
            qualified_bars=qualified_table,
            provider="fixture",
            listing_scope=("listing-aapl",),
            session_scope_start=date(2026, 7, 29),
            session_scope_end=date(2026, 7, 30),
        )


def _restatement_workspace(tmp_path: Path):
    """A qualified two-session history plus a provider that restates one row."""

    manifest, market_data, _, _ = _maintenance_workspace(tmp_path)
    market_data.apply_validated_batch(
        manifest,
        sanitize_payload(
            manifest,
            "fixture",
            {
                "AAPL": tuple(
                    {
                        "session_date": session.isoformat(),
                        "open": close,
                        "high": close + 1.0,
                        "low": close - 1.0,
                        "close": close,
                        "volume": 1_000_000,
                    }
                    for session, close in (
                        (date(2026, 7, 29), 100.0),
                        (date(2026, 7, 30), 101.0),
                    )
                )
            },
            ("AAPL",),
        ),
        ingestion_id="restatement-initial",
        observed_at=NOW - timedelta(days=1),
    )

    corrected_rows = tuple(
        {
            "session_date": session.isoformat(),
            "open": close,
            "high": close + 1.0,
            "low": close - 1.0,
            "close": close,
            "volume": 1_000_000,
        }
        for session, close in (
            (date(2026, 7, 29), 100.5),
            (date(2026, 7, 30), 101.0),
            (date(2026, 7, 31), 102.0),
        )
    )

    class CorrectingProvider:
        name = "fixture"

        def fetch_hydration(self, *, listing_id, provider_symbol, start, end):
            del provider_symbol
            observed = tuple(
                row
                for row in corrected_rows
                if start <= date.fromisoformat(str(row["session_date"])) <= end
            )
            return HydrationEvidence(
                daily_rows=observed,
                actions=(),
                adjusted_closes=tuple(
                    ProviderAdjustedClosePoint(
                        listing_id=listing_id,
                        provider=self.name,
                        session_date=date.fromisoformat(str(row["session_date"])),
                        adjusted_close=float(row["close"]),
                    )
                    for row in observed
                ),
            )

    return manifest, market_data, CorrectingProvider()


def _qualified_state(market_data: MarketDataRepository) -> tuple[float, int, int]:
    connection = market_data._connect(read_only=True)
    try:
        close = connection.execute(
            """
            SELECT close FROM raw_daily_bar_current
            WHERE listing_id = 'listing-aapl' AND session_date = DATE '2026-07-29'
            """
        ).fetchone()
        sessions = connection.execute(
            "SELECT count(*) FROM raw_daily_bar_current WHERE listing_id = 'listing-aapl'"
        ).fetchone()
        revisions = connection.execute(
            "SELECT count(*) FROM bar_revision WHERE listing_id = 'listing-aapl'"
        ).fetchone()
    finally:
        connection.close()
    assert close is not None and sessions is not None and revisions is not None
    return float(close[0]), int(revisions[0]), int(sessions[0])


@pytest.mark.parametrize(
    ("older", "granted"),
    [(False, True), (True, True), (False, False)],
    ids=("own-series", "providers-series", "found-by-the-update"),
)
def test_maintenance_observes_restatement_before_explicit_qualification(
    tmp_path: Path, older: bool, granted: bool
) -> None:
    """A restated price is audited before it stands, with the old and the new value recorded:
    where its audit was granted, and as well where the update met it itself."""

    manifest, market_data, provider = _restatement_workspace(tmp_path)

    outcome = CurrentUniverseMaintenance(
        store=market_data,
        manifest=manifest,
        provider=provider,
        as_of_session=date(2026, 7, 31),
        max_workers=1,
        full_audit_listing_ids=frozenset({"listing-aapl"} if granted else ()),
        provider_series=older,
        mutation_gate=WorkspaceMutationGate(),
    ).run(observed_at=NOW)
    assert (outcome.updated, outcome.failed) == (1, 0)

    listing = market_data.current_universe_maintenance_listings(outcome.maintenance_id)[0]
    document = listing.change_document
    assert document is not None
    # The corrected close moves its returns; the provider's series, first stored here, moved none.
    moved = ["2026-07-29", "2026-07-30", "2026-07-31"]
    assert document["adjusted_return_change_sessions"] == ([] if older else moved)
    observation = document["restatement_observation"]
    assert observation["exact_reuse_count"] == 1
    assert observation["new_session_count"] == 1
    assert observation["qualified_scope_identity"] != observation["candidate_scope_identity"]
    (correction,) = observation["corrections"]
    assert correction["session_date"] == "2026-07-29"
    assert correction["classification"] == "PROVIDER_CORRECTION_OBSERVED"
    assert correction["prior_identity"] != correction["candidate_identity"]
    sentinel = document["price_action_sentinel"]
    assert sentinel["disposition"] == "ANCHORED"
    assert sentinel["finding_codes"] == []

    connection = market_data._connect(read_only=True)
    try:
        revisions = connection.execute(
            """
            SELECT session_date, prior_payload_hash, next_payload_hash, reason
            FROM bar_revision WHERE listing_id = 'listing-aapl'
            """
        ).fetchall()
        current_close = connection.execute(
            """
            SELECT close FROM raw_daily_bar_current
            WHERE listing_id = 'listing-aapl' AND session_date = DATE '2026-07-29'
            """
        ).fetchone()
    finally:
        connection.close()
    assert len(revisions) == 1
    session_value, prior_hash, next_hash, reason = revisions[0]
    assert str(session_value) == "2026-07-29"
    assert prior_hash != next_hash
    assert reason == "provider_fact_correction"
    assert current_close is not None and float(current_close[0]) == 100.5


def _listings_one_session_due(
    tmp_path: Path, *, dividend: bool = False, count: int = 2
) -> tuple[UniverseManifest, MarketDataRepository, object, date]:
    acquisition = acquisition_manifest()
    extra = tuple(
        ManifestListing(f"listing-{i}", f"T{i}", "XNAS", f"T{i}") for i in range(2, count)
    )
    acquisition = replace(acquisition, listings=(*acquisition.listings, *extra))
    manifest, market_data, _, _ = _maintenance_workspace(
        tmp_path,
        eligible_listing_ids=tuple(item.listing_id for item in acquisition.listings),
        acquisition=acquisition,
    )
    sessions = (date(2026, 7, 29), date(2026, 7, 30), date(2026, 7, 31))

    def rows(through: date, start: date = sessions[0]) -> tuple[dict[str, object], ...]:
        return tuple(
            {
                "session_date": session.isoformat(),
                "open": 100.0 + index,
                "high": 101.0 + index,
                "low": 99.0 + index,
                "close": 100.0 + index,
                "volume": 1_000_000,
            }
            for index, session in enumerate(sessions)
            if start <= session <= through
        )

    symbols = tuple(item.symbol for item in manifest.listings)
    market_data.apply_validated_batch(
        manifest,
        sanitize_payload(manifest, "fixture", dict.fromkeys(symbols, rows(sessions[1])), symbols),
        ingestion_id="initial",
        observed_at=NOW,
    )

    class Provider:
        name = "fixture"

        def fetch_hydration(self, *, listing_id, provider_symbol, start, end):
            fetched = rows(end, start)
            actions = ()
            if dividend and start <= sessions[2] <= end:
                actions = (
                    CorporateActionEvent(
                        listing_id, self.name, sessions[2], "CASH_DIVIDEND", cash_amount=0.25
                    ),
                )
            adjusted = tuple(
                ProviderAdjustedClosePoint(
                    listing_id, self.name, date.fromisoformat(row["session_date"]), row["close"]
                )
                for row in fetched
            )
            return HydrationEvidence(fetched, actions, adjusted)

    return manifest, market_data, Provider(), sessions[2]


@pytest.mark.parametrize("count", (2, 8))
@pytest.mark.parametrize("sink", (True, False))
def test_progress_counts_listings_without_reading_every_change_document(
    tmp_path: Path, monkeypatch, count, sink
) -> None:
    manifest, market_data, provider, as_of = _listings_one_session_due(tmp_path, count=count)
    reads = Mock(wraps=market_data.current_universe_maintenance_listings)
    monkeypatch.setattr(market_data, "current_universe_maintenance_listings", reads)
    if not sink:
        monkeypatch.setattr(
            market_data,
            "current_universe_maintenance_counts",
            lambda _: pytest.fail(
                "COUNT STOP op=progress_read observed=1 budget=0 fixture=no-sink wayon=reduce-work"
            ),
        )
    progress = []
    outcome = CurrentUniverseMaintenance(
        store=market_data,
        manifest=manifest,
        provider=provider,
        as_of_session=as_of,
        max_workers=1,
        mutation_gate=WorkspaceMutationGate(),
        progress_sink=progress.append if sink else None,
    ).run(observed_at=NOW)
    assert (outcome.status, outcome.updated, outcome.failed) == (
        CurrentUniverseMaintenanceStatus.COMPLETED,
        count,
        0,
    )
    per_listing = [
        (u.completed_units, u.total_units, u.counters)
        for u in progress
        if u.status == "RUNNING" and u.current_item is not None
    ]
    assert per_listing == (
        [(i, count, {"updated": i, "failed": 0, "pending": count - i}) for i in range(1, count + 1)]
        if sink
        else []
    )
    assert reads.call_count == 3, (
        f"COUNT STOP op=whole_read observed={reads.call_count} budget=3 wayon=reduce-work"
    )


_MAINTENANCE_TABLES = (
    "raw_daily_bar_current",
    "bar_revision",
    "corporate_action_current",
    "provider_attempt",
    "action_audit_receipt",
    "provider_adjusted_close_current",
    "provider_adjusted_series_revision",
    "data_quality",
    "current_universe_maintenance_listing",
)


def _maintenance_rows(market_data: MarketDataRepository) -> dict[str, list[tuple[object, ...]]]:
    connection = market_data.database.connect(read_only=True)
    try:
        return {
            table: sorted(connection.execute(f"SELECT * FROM {table}").fetchall(), key=repr)
            for table in _MAINTENANCE_TABLES
        }
    finally:
        connection.close()


@pytest.mark.parametrize("refused", ["", "restated", "audit-scope"])
def test_a_listing_that_fails_inside_its_transaction_is_rolled_back_and_applied_again(
    tmp_path: Path, monkeypatch, refused: str
) -> None:
    """A batch that fails after its bars, audit and updated states is rolled back whole, and
    each listing is applied again, each transaction naming the listings it reads. One that a
    listing refuses is applied again without it, and each gets what it gets alone."""
    transaction, last = market_snapshots.transaction, "listing-msft"
    out = ("listing-ko", last) if refused == "audit-scope" else (last,) if refused else ()

    def run(root: Path, *, fault: bool) -> dict[str, list[tuple[object, ...]]]:
        if refused:
            manifest, market_data, days = _longer_than_a_window(
                root, monkeypatch, ("AAPL", "GE", "KO", "MSFT")
            )
            provider, as_of, step = _RecordingProvider(last), days[-1], "complete_action_audit"
            if refused == "audit-scope":
                provider, step = _RecordingProvider(unsent=out), "_apply_validated_batches"
        else:
            manifest, market_data, provider, as_of = _listings_one_session_due(root, dividend=True)
            step = "_complete_maintenance_listings"
        faults: list[str] = []
        named: list[list[str]] = []

        def naming(database, listings=()):
            named.append(sorted(listings))
            return transaction(database, listings)

        monkeypatch.setattr(market_snapshots, "transaction", naming)

        class Gate(WorkspaceMutationGate):
            def run(self, operation, /, *args, **kwargs):  # type: ignore[no-untyped-def]
                result = super().run(operation, *args, **kwargs)
                if (
                    fault
                    and not faults
                    and operation.__name__ == step
                    and kwargs["_connection"] is not None
                ):
                    faults.append(step)
                    raise RuntimeError("fault after the batch's bars and audit")
                return result

        outcome = CurrentUniverseMaintenance(
            store=market_data,
            manifest=manifest,
            provider=provider,
            as_of_session=as_of,
            max_workers=1,
            mutation_gate=Gate(),
            adjusted_append_scale=routine_adjusted_append_scale if refused else None,
        ).run(observed_at=NOW)
        every = sorted(item.listing_id for item in manifest.listings)
        # A close the source sends in no answer fails its listing; a restated one is audited.
        failed = out if refused == "audit-scope" else ()
        assert (outcome.status, outcome.updated, outcome.failed) == (
            CurrentUniverseMaintenanceStatus.COMPLETED,
            len(every) - len(failed),
            len(failed),
        )
        kept = [each for each in every if each not in out]
        again = [[each] for each in every] if fault else [kept] if refused else []
        # One refused applies alone, and once more from its whole history, read outside.
        wholes = [[each] for each in out]
        again += wholes if fault else [[each] for each in out for _twice in range(2)]
        assert (sorted(named), faults) == (
            sorted([every, every, *again]),
            [step] if fault else [],
        )
        units = market_data.current_universe_maintenance_listings(outcome.maintenance_id)
        assert {u.attempt_count for u in units} == {1}
        assert tuple(u.listing_id for u in units if u.state == "FAILED") == failed
        assert {market_data.raw_bar_sessions(each)[-1] for each in every} == {as_of}
        return _maintenance_rows(market_data)

    assert run(tmp_path / "faulted", fault=True) == run(tmp_path / "clean", fault=False)
