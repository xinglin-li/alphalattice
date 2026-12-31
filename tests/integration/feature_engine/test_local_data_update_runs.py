"""Local data update runs through real Data/Feature owners, offline: plans,
reviews, quarantine, refusals, cancellation and recovery."""

from __future__ import annotations

import json
import shutil
from collections import Counter
from contextlib import closing
from copy import deepcopy
from datetime import UTC, date, datetime, timedelta
from functools import partial
from hashlib import sha256
from pathlib import Path
from threading import Event, Thread
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock
from uuid import UUID

import pyarrow as pa
import pytest

from alphalattice.control.data_platform.data_decision_rule import DataDecisionRule
from alphalattice.control.data_platform.task_telemetry import TaskTelemetry
from alphalattice.control.guanyin.data.workspace_maintenance import maintenance_words
from alphalattice.control.product_host.composition.goals import GoalApplication
from alphalattice.control.product_host.composition.local_web_session import LocalPortfolioWebSession
from alphalattice.control.product_host.composition.research_workspace import (
    publish_research_workspace_manifest,
)
from alphalattice.control.product_host.maintenance.data_update import (
    WorkspaceDataUpdateApplication,
    bind_existing_data_workspace,
    read_data_head,
    read_workspace_inputs,
)
from alphalattice.control.workspace_runtime.mutation_gate import WorkspaceMutationGate
from alphalattice.foundation.data_layer.history import data_root, held, own_root
from alphalattice.foundation.data_layer.panel_storage import PanelArtifactResolver
from alphalattice.foundation.feature_engine.contracts import (
    FeatureBuildOutcome,
    FeatureBuildStatus,
)
from alphalattice.foundation.feature_engine.runtime.service import FeatureFoundationService
from alphalattice.foundation.feature_engine.storage.repositories import PanelStateRepository
from alphalattice.foundation.market_data_ops.sources.contracts import CorporateActionEvent
from alphalattice.foundation.market_data_ops.sources.providers import ProviderFetchError
from alphalattice.foundation.market_data_ops.storage.duckdb import (
    MarketDataRepository,
    ProviderAdjustedSeriesRevision,
)
from alphalattice.interface.local_application.portfolio_research import (
    PortfolioResearchOperationRequest,
)
from alphalattice.interface.local_application.portfolio_research import (
    PortfolioResearchRequestDocument as PortfolioResearchAgentRequest,
)
from alphalattice.kernel import storage
from alphalattice.kernel.identity import blake3_filename
from tests._support import development_universe, sufficient_universe
from tests._support.goal_stores import damaged
from tests._support.history_fixtures import workspace_recorded
from tests._support.identity_fixtures import fixture_digest
from tests._support.scheduled_workspaces import BOOK
from tests._support.storage_place_checks import assert_storage_places_known
from tests.portfolio_strategy_lab.host_requests import _json, _request
from tests.portfolio_strategy_lab.local_web_support import (
    InstalledAgent,
    _manifest,
    _resolved,
    _Resolver,
    admit_market_fixture,
)
from tests.pytest_environment import admitted
from tests.researcher_methodology_surface.golden_variants import (
    QUARANTINE_LISTINGS,
    QUARANTINE_SYMBOLS,
)
from tests.researcher_methodology_surface.real_workspace import (
    HISTORY_START,
    SYMBOLS,
)
from tests.researcher_methodology_surface.session_workspace import (
    copy_workspace,
    restore_seed,
    session_workspace,
)
from tests.workspace_maintenance.data_update_support import (
    _activate,
    _active_panel_manifest,
    _formula,
    _run_data_update,
    data_update_session,
    prepared_update_seed,
    run_update_to_status,
)
from tests.workspace_maintenance.data_update_support import (
    activated_seed as activated_seed,
)
from tests.workspace_maintenance.local_data_provider import (
    NOW,
    recording_provider,
    unchanged_membership_source,
)
from tests.workspace_maintenance.registries import market_on_log, registry_of


@pytest.fixture(scope="module")
def quarantine_scale_seed(tmp_path_factory):
    return prepared_update_seed(tmp_path_factory, "quarantine", QUARANTINE_SYMBOLS)


def _bytes(root: Path):
    """Every workspace file's bytes, except the writer lease and the sealed plan previews
    (`runtime/plan-previews`) with their trust lines: a plan seals its preview, planning included,
    so those files and the journal lines naming them move with the request itself and say nothing
    about what the update wrote; every other trust line is compared. A live Host keeps its stores
    open, so they are read outside the engine (`storage.outside`), as any byte reader is."""
    previews = root / "runtime" / "plan-previews"
    files = [
        path
        for path in root.rglob("*")
        if path.is_file()
        and path.name != ".alphalattice-writer.lock"
        and previews not in path.parents
    ]
    trust = root / "runtime" / "file-trust.jsonl"
    with storage.outside(*files):
        return {
            str(p.relative_to(root)): sha256(
                b"".join(
                    line
                    for line in p.read_bytes().splitlines(keepends=True)
                    if not line.strip()
                    or not json.loads(line)[0].startswith("runtime/plan-previews/")
                )
                if p == trust
                else p.read_bytes()
            ).hexdigest()
            for p in files
        }


@pytest.mark.parametrize(
    "failure,cancelled,expected",
    [
        (None, False, None),
        ("data.empty_payload", False, None),
        (
            "data.full_history_audit_approval_required",
            False,
            "data.full_history_audit_approval_required",
        ),
        ("data.action_audit_invalid", False, "data.action_audit_invalid"),
        (None, True, "workspace_data_update.formation_cancelled"),
    ],
)
def test_formation_catchup_distinguishes_absence_from_authority_failure(
    monkeypatch, failure, cancelled, expected
):

    from alphalattice.control.data_platform.maintenance.data_changes import WorkspaceDataChanges
    from alphalattice.foundation.market_data_ops.runtime.universe_maintenance import (
        CurrentUniverseMaintenanceOutcome,
        CurrentUniverseMaintenanceStatus,
    )

    calls = []
    rows = (
        ()
        if failure is None
        else (
            SimpleNamespace(
                state="FAILED",
                failure_code=failure,
                listing_id="listing-tap",
                change_document=None,
            ),
        )
    )
    runner = SimpleNamespace(
        maintenance_id="bounded-formation-catchup",
        store=SimpleNamespace(current_universe_maintenance_listings=lambda _: rows),
    )

    def run(**kwargs):
        calls.append(kwargs)
        return CurrentUniverseMaintenanceOutcome(
            runner.maintenance_id,
            CurrentUniverseMaintenanceStatus.COMPLETED,
            1,
            int(failure is None),
            int(failure is not None),
        )

    runner.run = run
    owner = object.__new__(WorkspaceDataChanges)
    scope = SimpleNamespace(listings=(SimpleNamespace(listing_id="listing-tap", symbol="TAP"),))
    monkeypatch.setattr(owner, "formation_scope", lambda *_: scope)
    monkeypatch.setattr(owner, "_quote_runner", lambda *_: runner)
    result = owner.maintain_formation(
        plan=SimpleNamespace(before=None, change=None),
        provider=None,
        observed_at=NOW,
        cancelled=lambda: cancelled,
    )
    assert (None if result is None else result[0]) == expected
    if result is not None:
        assert result[1] == (
            None
            if cancelled
            else {
                "exception_type": "UNKNOWN",
                "detail": "The source failure cause was not recorded.",
                "step": "Provider price history",
                "unit": "TAP",
                "row_count": "UNKNOWN",
                "sanitizer_code": "UNKNOWN",
            }
        )
    assert len(calls) == int(not cancelled)
    assert not calls or calls[0]["work_budget"] == 1
    assert not rows or rows[0].change_document is None


@pytest.mark.parametrize("empty,subcode", [(True, "CORRUPTED_PAYLOAD"), (False, "INVALID_VOLUME")])
def test_failed_price_history_keeps_source_facts_without_admitting_rows(tmp_path, empty, subcode):
    from alphalattice.foundation.market_data_ops.runtime.universe_maintenance import (
        CurrentUniverseMaintenance,
        CurrentUniverseMaintenanceStatus,
    )
    from alphalattice.foundation.market_data_ops.sources.manifest import (
        build_quality_filtered_research_manifest,
    )
    from alphalattice.foundation.market_data_ops.sources.providers import HydrationEvidence
    from alphalattice.foundation.market_data_ops.sources.sanitization import (
        CorruptedPayload,
        sanitize_payload,
    )
    from tests.workspace_maintenance.acquisition_manifest import acquisition_manifest

    manifest = build_quality_filtered_research_manifest(
        acquisition_manifest(), eligible_listing_ids=("listing-aapl",)
    )
    market = market_on_log(tmp_path / "workspace")
    market.bootstrap(manifest)
    valid = {
        "session_date": "2026-07-30",
        "open": 100.0,
        "high": 101.0,
        "low": 99.0,
        "close": 100.0,
        "volume": 1000,
    }
    market.apply_validated_batch(
        manifest,
        sanitize_payload(manifest, "fixture", {"AAPL": (valid,)}, ("AAPL",)),
        ingestion_id="qualified-history",
        observed_at=NOW,
    )
    before = market.raw_bar_tables({"listing-aapl": None})["listing-aapl"]
    rejected = () if empty else ({**valid, "session_date": "2026-07-31", "volume": -1},)
    with pytest.raises(CorruptedPayload) as caught:
        sanitize_payload(manifest, "fixture", {"AAPL": rejected}, ("AAPL",))
    assert caught.value.code == subcode

    class RejectedHistoryProvider:
        name = "fixture"

        def fetch_hydration(self, *, listing_id, provider_symbol, start, end):
            assert listing_id == "listing-aapl" and provider_symbol == "AAPL"
            return HydrationEvidence(daily_rows=rejected, actions=(), adjusted_closes=())

    runner = CurrentUniverseMaintenance(
        store=market,
        manifest=manifest,
        provider=RejectedHistoryProvider(),
        as_of_session=date(2026, 7, 31),
    )
    outcome = runner.run(observed_at=NOW)
    assert outcome.status is CurrentUniverseMaintenanceStatus.COMPLETED
    assert outcome.updated == 0 and outcome.failed == 1
    assert outcome.listing_changes == ()
    listing = market.current_universe_maintenance_listings(runner.maintenance_id)[0]
    assert listing.state == "FAILED"
    assert listing.failure_code == "data.sanitizer.corrupted_payload"
    assert listing.change_document == {
        "failure_cause": {
            "exception_type": "CorruptedPayload",
            "detail": "The provider price history failed validation.",
            "step": "Provider price history",
            "unit": "AAPL",
            "row_count": len(rejected),
            "sanitizer_code": subcode,
        },
        # The rejected rows are kept as source evidence beside the cause, never admitted.
        "rejected_history": {
            "provider": "fixture",
            "requested_through": "2026-07-31",
            "rows": [dict(row) for row in rejected],
            "provider_policy_hash": None,
            "repaired_sessions": [],
        },
    }
    assert market.raw_bar_tables({"listing-aapl": None})["listing-aapl"] == before
    assert market.manifest_raw_through(manifest) == date(2026, 7, 30)


def _is_the_readbacks_head(service):
    """The data head says what the whole readback says, and nothing where that one is refused."""
    head = service.operations.data_update.published_state()
    readback = _json(service, "/api/data-update")
    named = ("receipt", "task_id", "task_lifecycle", "plan_hash")
    assert {key: head[key] for key in named} == {key: readback[key] for key in named}
    if readback["inputs"] is None:
        assert head["inputs"] is None
        return
    assert head["manifest"].revision_sha256 == head["inputs"]["manifest_revision"]
    inputs = dict(head["inputs"])
    assert inputs.pop("data_revision_hash") is None, "no update published this data"
    assert inputs == {key: readback["inputs"][key] for key in inputs}


@pytest.mark.parametrize("source_unavailable", (False, True))
def test_real_update_plan_run_reuse_and_foundation_readback(
    qualified, tmp_path, monkeypatch, source_unavailable
):
    workspace = tmp_path / "workspace"
    shutil.copytree(qualified, workspace)
    manifest = bind_existing_data_workspace(workspace)
    admit_market_fixture(workspace, manifest.workspace_id)
    assert bind_existing_data_workspace(workspace) == manifest
    provider = recording_provider()
    market = MarketDataRepository(workspace)
    observations_before = market.universe_source_observations("us-current-index-research")
    membership_before = market.membership_events("us-current-index-research")
    source_calls = []
    verified_source = unchanged_membership_source(SYMBOLS)

    def source_loader(**kwargs):
        source_calls.append(kwargs["observed_at"])
        if source_unavailable:
            raise RuntimeError("fixture candidate source unavailable")
        return verified_source(**kwargs)

    before_foundation = _bytes(workspace / "artifacts/factor-research")

    def forbidden(*args, **kwargs):
        raise AssertionError("input update must not run Factor research")

    from alphalattice.foundation.research_foundation.mandate.foundation import (
        ResearchFoundationService,
    )

    monkeypatch.setattr(ResearchFoundationService, "publish", forbidden)
    service = LocalPortfolioWebSession(
        workspace=workspace,
        workspace_manifest=manifest,
        resolver=_Resolver(_resolved()),
        data_provider=provider,
        data_source_loader=source_loader,
        clock=lambda: NOW,
    )
    service.start()
    try:
        # The idle file-trust scrub rightly writes its receipt between this test's requests;
        # the test is about the data update, so it runs without that background worker.
        service.operations.stop_file_scrub(None)
        before = _bytes(workspace)
        planned = _json(service, "/api/data-update/plan", method="POST", payload={})
        assert planned["status"] == "PLANNED", planned
        assert planned["next_requests"] == {  # `data-update run --from` reads it
            "run": {"operation": "DATA_UPDATE_RUN", "update_plan_hash": planned["plan_hash"]}
        }
        assert _bytes(workspace) == before and provider.calls == []
        # Before any update Task: no work facts to read, and the Panel's own account of
        # its first composition (every partition composed, none reused).
        untouched = _json(service, "/api/data-update")
        assert untouched["task_id"] is None and "cycle" not in untouched, untouched
        assert untouched["partition_reuse"] == {
            "reused_partition_count": 0,
            "composed_partition_count": len(_active_panel_manifest(workspace)["chunks"]),
            "source": "CURRENT_PANEL",
        }, untouched
        agent = InstalledAgent(service.operations)
        via_agent = json.loads(
            agent.invoke(PortfolioResearchAgentRequest(operation="DATA_UPDATE_PLAN"))
        )
        assert via_agent == planned
        response = _json(
            service,
            "/api/data-update/run",
            method="POST",
            payload={"update_plan_hash": planned["plan_hash"]},
        )
        assert response["status"] == "ADMITTED", response
        assert response["next_requests"] == {
            "show": {"operation": "DATA_UPDATE_READBACK", "task_id": response["task_id"]}
        }
        service.dispatcher.drain_for_tests()
        status = _json(service, f"/api/status?task_id={response['task_id']}")
        assert status["lifecycle"] == "SUCCEEDED", status
        readback = _json(service, "/api/data-update")
        assert readback["inputs"]["data_through"] == NOW.date().isoformat()
        assert readback["inputs"]["panel_through"] == NOW.date().isoformat()
        assert readback["inputs"]["foundation_disposition"] == "PRIOR_INPUTS"
        # The update's own work, read back for its Task from the existing records: the
        # cycle it admitted (completed, one new session for every name), the maintenance
        # runner's units (every name updated, none pending, each with the new session),
        # the Task-bound progress of the maintenance stage (retained once the Task ended,
        # bound to that stage), and the Panel's own account of what it reused.
        assert readback["task_id"] == response["task_id"]
        cycle = readback["cycle"]
        assert (cycle["phase"], cycle["status"], cycle["failure_code"]) == (
            "completed",
            "completed",
            None,
        ), cycle
        assert cycle["change_set"]["listings_with_new_sessions"] == len(SYMBOLS)
        assert cycle["change_set"]["new_sessions"] == len(SYMBOLS)
        assert cycle["change_set"]["membership_additions"] == 0
        assert cycle["change_set"]["listings_with_corrections"] == 0
        assert cycle["change_set"]["restated_sessions"] == 0
        maintenance = readback["maintenance"]
        assert maintenance["availability"] == "AVAILABLE"
        assert maintenance["cycle_id"] == cycle["cycle_id"]
        assert maintenance["as_of_session"] == NOW.date().isoformat()
        # The units are keyed by the cycle's own request (its membership revision), which
        # for this plain update is the plan's manifest before and after alike.
        assert maintenance["manifest_revision"] == readback["inputs"]["manifest_revision"]
        assert maintenance["counts"] == {
            "listings": len(SYMBOLS),
            "processed": len(SYMBOLS),
            "updated": len(SYMBOLS),
            "failed": 0,
            "pending": 0,
            "with_new_sessions": len(SYMBOLS),
            "corrected": 0,
            "reverified": 0,
        }, maintenance["counts"]
        assert maintenance["moved"] == maintenance["retained"] == len(SYMBOLS)
        assert {row["symbol"] for row in maintenance["rows"]} == set(SYMBOLS)
        assert all(
            row["state"] == "UPDATED"
            and row["new_sessions"] == [NOW.date().isoformat()]
            and row["raw_through"] == NOW.date().isoformat()
            and row["audit_scope"] == "ROLLING"
            and row["restated_sessions"] == 0  # the new session's own return is not a correction
            for row in maintenance["rows"]
        ), maintenance["rows"][0]
        progress = readback["work_progress"]
        assert progress["availability"] == "NOT_CURRENT", progress
        assert progress["stage"] == "maintain_data_feature"
        assert progress["delivery"]["delivered"] >= 1 and progress["delivery"]["failures"] == 0
        sidecar = workspace / "runtime/data-update" / response["task_id"] / "work-progress.json"
        # The Task-bound copy is kept on the log as a span since 11-16 (no file): read it
        # through its owner's reader, which reads a legacy file first.
        kept = TaskTelemetry.read_json(sidecar, UUID(response["task_id"]))
        assert isinstance(kept, dict), kept
        assert (kept["task_id"], kept["stage"]) == (response["task_id"], "maintain_data_feature")
        # The receipt's resulting Panel, named, not whichever Panel is active today.
        assert readback["partition_reuse"] == {
            "reused_partition_count": len(_active_panel_manifest(workspace)["chunks"]) - 1,
            "composed_partition_count": 1,
            "source": "RECEIPT_PANEL",
            "panel_hash": readback["receipt"]["after"]["panel_hash"],
        }
        assert _json(service, "/api/data-update?task_id=" + response["task_id"])["cycle"] == cycle
        if source_unavailable:
            assert source_calls == [NOW]
            assert (
                readback["inputs"]["source_disclosure"]
                == "LAST_KNOWN_MEMBERSHIP_AFTER_SOURCE_FAILURE"
            )
            assert (
                readback["inputs"]["sources_checked_at"] == planned["inputs"]["sources_checked_at"]
            )
            assert readback["inputs"]["source_check_failed_at"] is not None
            assert (
                market.universe_source_observations("us-current-index-research")
                == observations_before
            )
            assert market.membership_events("us-current-index-research") == membership_before
        else:
            assert "source_disclosure" not in readback["inputs"]
        assert _bytes(workspace / "artifacts/factor-research") == before_foundation
        calls = list(provider.calls)
        repeated = _json(
            service,
            "/api/data-update/run",
            method="POST",
            payload={"update_plan_hash": planned["plan_hash"]},
        )
        assert repeated["status"] == "REUSED_EXACT" and repeated["task_id"] is None
        assert provider.calls == calls and len(service.session.task_control_registry.tasks()) == 1
        assert all(start > HISTORY_START for _, start, _ in calls)
        assert (
            json.loads(
                agent.invoke(PortfolioResearchAgentRequest(operation="DATA_UPDATE_READBACK"))
            )
            == readback
        )

        def cancelled_valuation(**_):
            raise ValueError("workspace_data_update.valuation_cancelled")

        owner = service.operations.data_update
        monkeypatch.setattr(owner.changes, "maintain_valuation", cancelled_valuation)
        cancelled = owner.execute_step(
            owner.prepare(planned["plan_hash"]),
            "maintain_data_feature",
            cancelled=lambda: False,
        )
        assert cancelled.disposition.value == "CANCELLED"
    finally:
        service.stop()


def test_a_restarted_host_runs_a_maintenance_plan_by_its_hash_within_its_hour(
    qualified, tmp_path, monkeypatch
):
    """A restarted host runs a maintenance plan by its hash within its hour."""

    workspace = tmp_path / "workspace"
    shutil.copytree(qualified, workspace)
    manifest = bind_existing_data_workspace(workspace)
    admit_market_fixture(workspace, manifest.workspace_id)
    clock = [NOW]

    def boot() -> LocalPortfolioWebSession:
        service = LocalPortfolioWebSession(
            workspace=workspace,
            workspace_manifest=manifest,
            resolver=_Resolver(_resolved()),
            data_provider=recording_provider(),
            data_source_loader=unchanged_membership_source(SYMBOLS),
            clock=lambda: clock[0],
        )
        service.start()
        return service

    service = boot()
    try:
        planned = _json(service, "/api/data-update/plan", method="POST", payload={})
        assert planned["status"] == "PLANNED", planned
    finally:
        service.stop()
    plan_hash = planned["plan_hash"]
    name = f"{blake3_filename(plan_hash)}.json"
    assert (workspace / "runtime/plan-previews/data-update" / name).is_file()
    assert not (workspace / "runtime/artifacts/data-update-plans" / name).exists()
    clock[0] = NOW + timedelta(minutes=59)
    service = boot()
    try:
        owner = service.operations.data_update
        assert owner.last_plan is None
        assert owner.prepare(plan_hash).content_hash == plan_hash
        from alphalattice.interface.local_application.cli_contract import command

        with monkeypatch.context() as moved:
            moved.setattr(
                owner, "reusable", Mock(side_effect=ValueError("workspace_data_update.stale_plan"))
            )
            refused = _json(
                service,
                "/api/data-update/run",
                method="POST",
                payload={"update_plan_hash": plan_hash},
            )
        assert refused["status"] == "REFUSED", refused
        assert refused["failure_code"] == "workspace_data_update.stale_plan", refused
        assert refused["next_requests"] == {"replan": {"operation": "DATA_UPDATE_PLAN"}}, refused
        assert command(refused["next_requests"]["replan"], prefix=("alphalattice",)) == (
            "alphalattice data-update plan"
        )
        clock[0] = NOW + timedelta(minutes=61)
        for hash_sent in (plan_hash, fixture_digest("unknown update plan")):
            refused = _json(
                service,
                "/api/data-update/run",
                method="POST",
                payload={"update_plan_hash": hash_sent},
            )
            assert refused["status"] == "REFUSED", refused
            assert refused["failure_code"] == "workspace_data_update.plan_required", refused
            assert refused["detail"].startswith("A data update's plan stays runnable"), refused
            # Plan the update again.
            assert refused["next_requests"] == {"replan": {"operation": "DATA_UPDATE_PLAN"}}
        assert service.session.task_control_registry.tasks() == ()
    finally:
        service.stop()


def test_selected_update_readback_is_scoped_by_its_own_cycle_and_counts_distinct_dates(
    tmp_path: Path, monkeypatch
) -> None:
    """Selected update readback is scoped by its own cycle and counts distinct dates."""

    from alphalattice.control.data_platform.maintenance.contracts import (
        ListingMarketDataChange,
        MaintenancePhase,
        MarketDataChangeSet,
    )
    from alphalattice.control.product_host.maintenance import data_update as owner

    session_date = date(2026, 8, 3)
    corrected = date(2026, 7, 30)
    revision_a, revision_b = "a" * 64, "b" * 64
    request_a = SimpleNamespace(
        membership_revision=revision_a,
        target_market_session=session_date,
        request_clock=datetime(2026, 8, 3, 23, tzinfo=UTC),
        full_history_listing_ids=(),
    )
    cycle_a = SimpleNamespace(
        cycle_id="cycle-a",
        request=request_a,
        phase=MaintenancePhase.COMPLETED,
        status=owner.MaintenanceStatus.COMPLETED,
        updated_at=datetime(2026, 8, 3, 23, 1, tzinfo=UTC),
        retry_after_at=None,
        failure_code=None,
        transport_workers=4,
        market_data_change_set=MarketDataChangeSet(
            listing_changes=(
                ListingMarketDataChange(
                    listing_id="l1",
                    new_sessions=(session_date,),
                    raw_correction_sessions=(corrected,),
                    adjusted_return_change_sessions=(corrected, session_date),
                ),
                ListingMarketDataChange(listing_id="l2", new_sessions=(session_date,)),
            ),
            membership_additions=("discarded-candidate",),
        ),
    )
    manifests = {revision_a: SimpleNamespace(revision_sha256=revision_a)}
    runs: dict[str, object] = {}
    listings: dict[str, tuple[object, ...]] = {}

    def unit(tag: str, listing: str, state: str, change: dict | None, seconds: int) -> object:
        return SimpleNamespace(
            listing_id=listing,
            symbol=f"{tag}_{listing}",
            state=state,
            failure_code="data.fetch_failed" if state == "FAILED" else None,
            raw_through=session_date if state == "UPDATED" else None,
            change_document=change,
            attempt_count=1,
            updated_at=datetime(2026, 8, 3, 23, 0, seconds),
        )

    for revision, tag in ((revision_a, "A"), (revision_b, "B")):
        manifest = SimpleNamespace(revision_sha256=revision)
        manifests[revision] = manifest
        maintenance_id = owner.current_universe_maintenance_id(manifest, as_of_session=session_date)
        runs[maintenance_id] = SimpleNamespace(
            lifecycle="COMPLETED",
            as_of_session=session_date,
            research_manifest_revision=revision,
            updated_at=datetime(2026, 8, 3, 23, 0, 30),
        )
        listings[maintenance_id] = (
            unit(
                tag,
                "l1",
                "UPDATED",
                {
                    "new_sessions": [session_date.isoformat()],
                    "raw_correction_sessions": [corrected.isoformat()],
                    "adjusted_return_change_sessions": [
                        corrected.isoformat(),
                        session_date.isoformat(),
                    ],
                    "audit_scope": "ROLLING",
                },
                1,
            ),
            unit(
                tag,
                "l2",
                "UPDATED",
                {
                    "raw_correction_sessions": [corrected.isoformat()],
                    "adjusted_return_change_sessions": [corrected.isoformat()],
                    "audit_scope": "ROLLING",
                },
                2,
            ),
            unit(tag, "l3", "UPDATED", {"audit_scope": "ROLLING"}, 3),
            unit(tag, "l4", "FAILED", None, 4),
            unit(tag, "l5", "PENDING", None, 0),
        )
    active = SimpleNamespace(active_manifest_id="manifest-b", active_manifest_revision=revision_b)

    class Market:
        def __init__(self, workspace: Path) -> None:
            self.readiness = SimpleNamespace(load=lambda profile: active)

        def load_universe_manifest(self, manifest_id: str) -> object:
            assert manifest_id == "manifest-b"
            return manifests[revision_b]

        def load_universe_manifest_revision(self, revision: str) -> object:
            if revision not in manifests or revision == "missing":
                raise ValueError("workspace manifest revision is missing or ambiguous")
            return manifests[revision]

        def current_universe_maintenance_run(self, maintenance_id: str) -> object:
            if maintenance_id not in runs:
                raise ValueError("current-universe maintenance does not exist")
            return runs[maintenance_id]

        def current_universe_maintenance_listings(self, maintenance_id: str) -> tuple:
            return listings[maintenance_id]

    monkeypatch.setattr(owner, "MarketDataRepository", Market)
    application = owner.WorkspaceDataUpdateApplication.__new__(owner.WorkspaceDataUpdateApplication)
    application.session = SimpleNamespace(workspace=tmp_path)
    application.telemetry = SimpleNamespace(
        instant=lambda value: value if value.tzinfo else value.replace(tzinfo=UTC),
        age=lambda value: 0.0,
    )
    plan = SimpleNamespace(request=request_a, binding=SimpleNamespace(market_profile_id="p"))
    monkeypatch.setattr(application, "_cycle", lambda plan: cycle_a)
    scopes: dict[str, dict[str, str] | None] = {"cycle-a": None}
    monkeypatch.setattr(
        application,
        "_registry",
        lambda: SimpleNamespace(
            market_data_scope=lambda cycle_id: scopes.get(cycle_id),
            working_binds=lambda cycle_id: (),
        ),
    )

    # A cycle recorded before the scope record existed: its own request, verified against
    # the run found (revision A), never the active manifest (revision B).
    maintenance = application._maintenance_readback(plan)
    assert maintenance["availability"] == "AVAILABLE"
    assert maintenance["scope_source"] == "CYCLE_REQUEST"
    assert maintenance["cycle_id"] == "cycle-a"
    assert maintenance["manifest_revision"] == revision_a, "the cycle's own revision, not B"
    # A cycle that recorded the run it admitted (a transition ran under revision B while its
    # request still names A): the recorded run, by name.
    run_b = owner.current_universe_maintenance_id(manifests[revision_b], as_of_session=session_date)
    scopes["cycle-a"] = {
        "maintenance_id": run_b,
        "manifest_revision": revision_b,
        "as_of_session": session_date.isoformat(),
    }
    recorded = application._maintenance_readback(plan)
    assert recorded["availability"] == "AVAILABLE" and recorded["scope_source"] == "CYCLE_RECORD"
    assert recorded["manifest_revision"] == revision_b
    assert {row["symbol"] for row in recorded["rows"]} == {"B_l1", "B_l2", "B_l3", "B_l4"}
    # A recorded run the store no longer holds is unavailable by name, never today's units.
    scopes["cycle-a"] = {
        "maintenance_id": "gone",
        "manifest_revision": revision_b,
        "as_of_session": "x",
    }
    missing = application._maintenance_readback(plan)
    assert missing["availability"] == "UNAVAILABLE"
    assert missing["failure_code"] == "workspace_data_update.maintenance_run_missing"
    scopes["cycle-a"] = None
    assert {row["symbol"] for row in maintenance["rows"]} == {"A_l1", "A_l2", "A_l3", "A_l4"}
    by_listing = {row["listing_id"]: row for row in maintenance["rows"]}
    assert by_listing["l1"]["restated_sessions"] == 1, "one date in both corrections is one"
    assert by_listing["l1"]["new_sessions"] == [session_date.isoformat()]
    assert by_listing["l2"]["restated_sessions"] == 1 and by_listing["l2"]["new_sessions"] == []
    assert by_listing["l3"]["restated_sessions"] == 0 and by_listing["l3"]["new_sessions"] == []
    assert maintenance["counts"] == {
        "listings": 5,
        "processed": 4,
        "updated": 3,
        "failed": 1,
        "pending": 1,
        "with_new_sessions": 1,
        "corrected": 1,
        "reverified": 1,
    }
    binds = application._registry().working_binds("cycle-a")
    cycle = application._cycle_readback(plan, (), binds)
    assert cycle["change_set"]["listings_with_corrections"] == 1
    assert cycle["change_set"]["restated_sessions"] == 1
    assert cycle["change_set"]["new_sessions"] == 2
    assert cycle["change_set"]["listings_with_new_sessions"] == 2
    assert cycle["change_set"]["membership_additions"] == 0
    plan.change = SimpleNamespace(action="UNIVERSE")
    plan.before = SimpleNamespace(manifest_revision=revision_b)
    departure = SimpleNamespace(
        observed_at=request_a.request_clock,
        manifest_revision=revision_a,
        kind="EXIT",
    )
    settled = application._cycle_readback(plan, (departure,), binds)["change_set"]
    assert (settled["membership_additions"], settled["membership_removals"]) == (0, 1)
    # A membership revision the store no longer resolves is unavailable by name.
    request_a.membership_revision = "missing"
    unavailable = application._maintenance_readback(plan)
    assert unavailable["availability"] == "UNAVAILABLE"
    assert unavailable["failure_code"] == "workspace_data_update.maintenance_manifest_unavailable"
    request_a.membership_revision = revision_a
    # Partition reuse: the receipt's resulting Panel, or unavailable by name -- never the
    # Panel active today.
    receipt = SimpleNamespace(after=SimpleNamespace(panel_hash="panel-of-the-receipt"))
    summaries = {
        "panel-of-the-receipt": {
            "partition_reuse": {"reused_partition_count": 7, "composed_partition_count": 2}
        },
        "panel-active-today": {
            "partition_reuse": {"reused_partition_count": 0, "composed_partition_count": 9}
        },
    }

    def panel_summary(resolver: object, panel_hash: str) -> dict:
        if panel_hash not in summaries:
            raise FileNotFoundError(panel_hash)
        return summaries[panel_hash]

    monkeypatch.setattr(
        owner.WorkspaceDataUpdateApplication, "_panel_summary", staticmethod(panel_summary)
    )
    assert application._receipt_partition_reuse(None, receipt) == {
        "reused_partition_count": 7,
        "composed_partition_count": 2,
        "source": "RECEIPT_PANEL",
        "panel_hash": "panel-of-the-receipt",
    }
    gone = SimpleNamespace(after=SimpleNamespace(panel_hash="panel-gone"))
    assert application._receipt_partition_reuse(None, gone) == {
        "source": "RECEIPT_PANEL",
        "availability": "UNAVAILABLE",
        "failure_code": "workspace_data_update.receipt_panel_missing",
        "panel_hash": "panel-gone",
    }


def test_raw_move_review_reopens_and_resumes_the_same_data_task(qualified, tmp_path, monkeypatch):
    from alphalattice.interface.local_application.client import LocalResearchClient

    workspace = tmp_path / "review-workspace"
    shutil.copytree(qualified, workspace)
    manifest = bind_existing_data_workspace(workspace)
    admit_market_fixture(workspace, manifest.workspace_id)
    provider = recording_provider()
    closes = provider._closes

    def with_unexplained_move(symbol, end):
        values = closes(symbol, end)
        if symbol == SYMBOLS[0] and NOW.date() in values:
            values[NOW.date()] *= 2.0
        return values

    monkeypatch.setattr(provider, "_closes", with_unexplained_move)

    def boot():
        return LocalPortfolioWebSession(
            workspace=workspace,
            workspace_manifest=manifest,
            resolver=_Resolver(_resolved()),
            data_provider=provider,
            data_source_loader=unchanged_membership_source(SYMBOLS),
            clock=lambda: NOW,
        )

    with boot() as live:
        plan = _json(live, "/api/data-update/plan", method="POST", payload={})
        request = {"update_plan_hash": plan["plan_hash"]}
        admitted = _json(live, "/api/data-update/run", method="POST", payload=request)
        live.dispatcher.drain_for_tests(timeout=180)
        status = _json(live, "/api/status?task_id=" + admitted["task_id"])
        assert status["lifecycle"] == "BLOCKED", status
        assert status["latest_failure_code"] == "data.truth_review_required", status
        body = _json(live, "/api/workspace/data-issues")
        client = LocalResearchClient(workspace)
        assert client.request({"operation": "DATA_ISSUES"}) == body
        issue = body["issues"][0]
        case = issue["case"]
        option = next(
            v for v in case["options"] if v["option_id"] == "retain_isolated_raw_move_with_caveat"
        )
        choice = {
            "data_issue_case_token": case["case_token"],
            "data_issue_evidence_hash": case["evidence_hash"],
            "data_issue_option_id": option["option_id"],
            "data_issue_option_hash": option["option_hash"],
        }
        key = f"preview:{case['case_token']}:{option['option_id']}"
        assert body["next_requests"][key] == {"operation": "DATA_ISSUE_PREVIEW", **choice}
        assert {
            value["data_issue_option_id"]
            for name, value in body["next_requests"].items()
            if name.startswith("preview:") and value["data_issue_case_token"] == case["case_token"]
        } == set(issue["confirmable_option_ids"])
        refused = client.request({"operation": "DATA_ISSUE_CONFIRM", **choice})
        assert "human_confirmation_required" in str(refused)
        from alphalattice.control.product_host.data_preparation.remediation import (
            WorkspaceDataIssueApplication,
        )
        from alphalattice.interface.local_application.cli import main as client_main
        from alphalattice.interface.local_application.request_offers import offered_requests
        from devtools.architecture.answer_continuations import request_line

        exported = tmp_path / "data-issues.json"
        exported.write_text(json.dumps(body), encoding="utf-8")
        selected = offered_requests(json.loads(exported.read_text("utf-8")))[key]
        preview = tmp_path / "preview.json"
        assert (
            client_main(
                [
                    "--workspace",
                    str(workspace),
                    *request_line(selected, tmp_path / "preview-request.json"),
                    "--output",
                    str(preview),
                ],
                serve=lambda _: pytest.fail("preview must use the running Host"),
            )
            == 0
        )
        proposed = json.loads(preview.read_text(encoding="utf-8"))
        assert proposed["status"] == "CONFIRMATION_REQUIRED" and not proposed["effect_applied"]
        expired = WorkspaceDataIssueApplication(
            live.session, lambda: NOW + timedelta(days=2)
        ).readback()
        # The elapsed case offers no choice; the stopped Task still offers to continue, and
        # the pending read is always offered (V237).
        assert [
            name
            for name in expired["next_requests"]
            if not name.startswith("continue:") and name != "pending"
        ] == []
        before = MarketDataRepository(workspace).raw_bar_tables({case["listing_ids"][0]: None})[
            case["listing_ids"][0]
        ]
        decision = _json(live, "/api/workspace/data-issues/confirm", method="POST", payload=choice)
        assert decision["status"] == "CONFIRMED_PENDING_REVALIDATION"
        assert decision["continuations"][0]["task_id"] == admitted["task_id"]
        calls = list(provider.calls)

    with boot() as live:
        pending = _json(live, "/api/workspace/data-issues")
        assert pending["issues"][0]["case"] == case
        assert pending["issues"][0]["status"] == "CONFIRMED_PENDING_REVALIDATION"
        assert not any(
            value.get("data_issue_case_token") == case["case_token"]
            for value in pending["next_requests"].values()
        )
        # The preview offered before the decision, sent now, refuses as the list does.
        held = _request(live, "/api/workspace/data-issues/preview", method="POST", payload=choice)
        assert json.loads(held[2])["failure_code"] == "feature_input.case_already_decided", held
        resumed = _json(live, "/api/data-update/run", method="POST", payload=request)
        assert resumed["task_id"] == admitted["task_id"]
        live.dispatcher.drain_for_tests(timeout=180)
        status = _json(live, "/api/status?task_id=" + admitted["task_id"])
        assert status["lifecycle"] == "SUCCEEDED", status
        # Listing acquisition was already complete. SPY was still owed because
        # the first command stopped at quality before its benchmark phase.
        assert all(symbols == ("SPY",) for symbols, _start, _end in provider.calls[len(calls) :])
        assert (
            MarketDataRepository(workspace).raw_bar_tables({case["listing_ids"][0]: None})[
                case["listing_ids"][0]
            ]
            == before
        )
        assert len(live.session.task_control_registry.tasks()) == 1
        repeated = _json(live, "/api/data-update/run", method="POST", payload=request)
        assert repeated["status"] == "REUSED_EXACT" and repeated["task_id"] is None
        effect = _json(live, "/api/workspace/data-issues/confirm", method="POST", payload=choice)
        assert effect["status"] == "ALREADY_APPLIED"
        assert effect["receipt_hash"] == decision["receipt_hash"]


@pytest.mark.parametrize(
    ("authority", "payers"),
    [
        pytest.param("session", 1, id="1"),
        pytest.param("session", 2, id="2"),
        pytest.param("schedule", 1, id="schedule-1"),
        pytest.param("schedule", 2, id="schedule-2"),
        pytest.param("schedule", 0, id="schedule-answered-meanwhile"),
        pytest.param("own", 1, id="own-1"),
    ],
)
def test_a_sessions_data_update_has_its_isolated_move_decided_by_the_rule_once(
    quarantine_scale_seed, tmp_path, monkeypatch, capsys, authority, payers
):
    """Under the shipped rule a day that a session, a person or a schedule ran asks nobody: its
    re-raised move holds, a payer's audit is approved, and past the audits' bound it stops. A choice
    the person saved while the rule decided stands."""
    from alphalattice.interface.local_application.cli import main as client_main

    # One jump that persists: re-acquired a day later it is the same move.
    workspace, boot = _quarantine_review_workspace(
        quarantine_scale_seed, tmp_path, monkeypatch, anomaly="level_shift", ruled=True
    )
    if authority == "session":
        monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "daily-lead")
    else:
        monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    from alphalattice.foundation.market_data_ops.storage.duckdb import (
        ActionAuditScopeInsufficient,
    )
    from alphalattice.interface.local_application.cli_contract import ANSWER_LANGUAGE, worded
    from tests.portfolio_strategy_lab.node_runner import read_in_chinese

    audit, paying = MarketDataRepository.complete_action_audit, QUARANTINE_SYMBOLS[1 : 1 + payers]

    def dividend(self, manifest, *observations, **rest):  # type: ignore[no-untyped-def]
        # Day 2 is the payers' ex-date: each provider back-adjusts the whole history, which a
        # rolling audit cannot explain; a full-history audit does. A batch holding a payer
        # refuses whole, and each listing then audits alone.
        named = {item.listing_id: item.symbol for item in manifest.listings}
        for item in observations:
            rolling = (item.as_of - item.history_start).days < 400
            if named.get(item.listing_id) in paying and item.as_of > NOW.date() and rolling:
                raise ActionAuditScopeInsufficient("dividend back-adjustment")
        return audit(self, manifest, *observations, **rest)

    monkeypatch.setattr(MarketDataRepository, "complete_action_audit", dividend)

    def cli(*arguments: str) -> dict:
        line = ["--workspace", str(workspace), "--view", "full", *arguments]
        code = client_main(line, serve=lambda _: pytest.fail("the Host is serving"))
        answer = json.loads(capsys.readouterr().out)
        assert code in {0, 3}, answer
        return answer["data"]

    def ledgers(live):
        tasks = live.session.task_control_registry.tasks()
        goals = live.operations.goals.store.goal_ids()
        assert bool(goals) == (authority == "session")
        return goals or [task.task_id for task in tasks]

    def ruled_entries(live, operation):
        return [
            e
            for ledger in ledgers(live)
            for e in live.operations.goals.store.attributed(ledger)
            if e.get("operation") == operation and e.get("decided_by") == "RULE"
        ]

    def run(live):
        plan = cli("data-update", "plan")["plan_hash"]
        if authority == "schedule":
            return _run_by_schedule(live, monkeypatch, plan)
        return cli("data-update", "run", "--plan", plan)

    decided, tokens = GoalApplication.data_rule, []

    def answered_meanwhile(self, task_id):
        decide = decided(self, task_id)

        def ruling(case, *rest):
            answer = decide(case, *rest)
            if not tokens:
                tokens.append(_confirm_quarantine(live)[0]["case_token"])
            return answer

        vars(ruling).update(vars(decide) if decide else {})
        return decide and ruling

    if not payers:
        monkeypatch.setattr(GoalApplication, "data_rule", answered_meanwhile)
    for at in (NOW, NOW + timedelta(days=1)):
        with boot(at) as live:
            admitted = run(live)
            live.dispatcher.drain_for_tests(timeout=180)
            if not payers:
                kept = live.operations.data_issues.panel.feature_input_resolution(tokens[0])
                receipt = kept["receipt"]
                assert receipt["actor_submission"]["actor_kind"] == "HUMAN", kept
                assert receipt["submission"]["proposal"]["option_id"] == "recoverable_quarantine"
                assert not kept["effect"]["failure_reasons"] and "prior_decisions" not in kept
                return
            status = _json(live, "/api/status?task_id=" + admitted["task_id"])
            assert status["lifecycle"] == "SUCCEEDED", status["latest_failure_code"]
            assert (
                len(live.session.task_control_registry.tasks()) == (at.date() - NOW.date()).days + 1
            )
            ruled = _json(live, "/api/workspace/data-issues")
            assert all(row["settled_by_rule"] for row in ruled["recorded_decisions"])
            for row in ruled["recorded_decisions"]:
                assert list(row["companies"]) == list(row["subjects"].values()), "named"
                assert row["sessions"], "the days whose prices were asked of"
            assert ruled["left_out"] == [], "a kept move changed nobody's result"
            assert ruled["issues"] == [], ruled["issues"]
            disclosed = ruled["decided_by_rule"]
            assert disclosed["rules"] == [
                {"rule_hash": DataDecisionRule().rule_hash, "source": "SHIPPED_DEFAULT"}
            ], disclosed
            # The move folds into one row, held on day 2; the day's audits are beside it.
            assert sorted(
                (row["symbol"], row["option_id"], row.get("held", False))
                for row in disclosed["decided"]
            ) == [
                (QUARANTINE_SYMBOLS[0], "retain_isolated_raw_move_with_caveat", at > NOW),
                *[(symbol, "full_history_audit", False) for symbol in paying if at > NOW],
            ], disclosed
            audits = payers * (at > NOW)
            assert disclosed["bounds"]["audits"] == {"count": audits}, disclosed
            assert disclosed["bounds"]["cases"]["held"] == (at > NOW), disclosed
            # A held case counts toward no bound: day 1's decision counts, day 2's re-raise holds.
            held, left = int(at > NOW), disclosed["effective_population"]
            names = f"{left} of {disclosed['source_population']}"
            en = (
                "Data issues decided by the shipped default rule: 1 decided within 10 cases and 2% "
                f"of names, {held} held from an earlier decision; full-history audits: {audits}. "
                f"Remaining research population (names): {names}."
            )
            zh = (
                "由内置默认规则决定的数据问题：1 个在 10 个案例与 2% 名称的上限内决定，"  # noqa: RUF001
                f"{held} 个沿用先前的决定；全历史审计：{audits} 个。"  # noqa: RUF001
                f"研究样本保留 {left}/{disclosed['source_population']} 个名称。"
            )
            page = read_in_chinese([disclosed["words"]], missing="Node is required", required=True)
            language = ANSWER_LANGUAGE.set("zh")  # the CLI reads the same table
            said = worded(en)
            ANSWER_LANGUAGE.reset(language)
            assert [disclosed["words"], page["read"][0], said] == [en, zh, zh], page
            assert disclosed["bounds"]["cases"]["listings"] == 1, disclosed
            ruled_cases, decided_in = ruled_entries(live, "DATA_ISSUE_CONFIRM"), ledgers(live)
    # Day 2 re-raised the same move over a longer window, a new case that held the rule's
    # decision on its anomaly and counted toward no bound.
    assert [e["status"] for e in ruled_cases] == ["DECIDED_BY_RULE", "HELD_BY_RULE"], ruled_cases
    assert ruled_cases[1]["case_count"] == 0, ruled_cases
    # The payer's whole history was read in line.
    payer_calls = [
        (a, b)
        for kind, symbol, a, b in boot.provider.calls
        if kind == "daily" and symbol == paying[0]
    ]
    assert any((b - a).days > 400 for a, b in payer_calls[1:]), payer_calls
    # A damaged record is named beside the rule's decisions, never a crash of the read.
    with boot(at) as live:
        for ledger in decided_in:
            damaged(ledger, "{", entry=0)
        read = _json(live, "/api/workspace/data-issues")["decided_by_rule"]
    assert {row["failure_code"] for row in read["unreadable_goals"]} == {
        "goal.attribution_invalid"
    }, read
    assert [row["option_id"] for row in read["decided"]] == [
        "retain_isolated_raw_move_with_caveat"
    ], read


@pytest.mark.private_data  # it updates its copy's market data
@pytest.mark.proves("data_platform.a_few_bad_prices_never_stop_a_day")
def test_a_member_with_a_bad_payment_is_set_aside_on_a_day_with_a_candidate_and_comes_back(
    quarantine_scale_seed, tmp_path, monkeypatch
):
    """A dividend above a quarter of the close, on a day a listing set aside is asked again: the
    rule sets the member aside and the day ends with no question, no other member fetched twice; on
    the next clean day both come in by themselves. Nightly: three days over sixty names."""
    listings = (*QUARANTINE_LISTINGS, development_universe.Listing("NEWA", "SP500", "Technology"))
    workspace, bad = tmp_path / "candidate-day", QUARANTINE_SYMBOLS[0]
    admitted(shutil.copytree(quarantine_scale_seed, workspace))
    binding, clock = bind_existing_data_workspace(workspace), [NOW]
    provider = development_universe.DevelopmentProvider(
        sessions=development_universe.calendar_sessions(),
        listings=listings,
        row_cap=sufficient_universe.ROW_CAP * 2,
    )
    sector_of, daily_of = provider.fetch_current_sector, provider.fetch_daily

    def sector(*, provider_symbol):
        if provider_symbol == "NEWA" and clock[0] == NOW:
            raise ProviderFetchError("sector.missing_current_sector", "none yet", retryable=False)
        return sector_of(provider_symbol=provider_symbol)

    def daily(symbols, **window):
        rows = dict(daily_of(symbols, **window))
        if bad in rows and clock[0] == NOW + timedelta(days=1):
            rows[bad] = [dict(row) for row in rows[bad]]
            rows[bad][-1]["cash_dividend"] = 0.6 * rows[bad][-1]["close"]
        return rows

    monkeypatch.setattr(provider, "fetch_current_sector", sector)
    monkeypatch.setattr(provider, "fetch_daily", daily)
    market = MarketDataRepository(workspace)

    def boot():
        return LocalPortfolioWebSession(
            workspace=workspace,
            workspace_manifest=binding,
            resolver=_Resolver(_resolved()),
            data_provider=provider,
            data_source_loader=partial(development_universe.source_loader, listings=listings),
            clock=lambda: clock[0],
        )

    def ended(live, started):
        live.dispatcher.drain_for_tests(timeout=300)
        return _json(live, "/api/status?task_id=" + started["task_id"])

    def members():
        return market.current_quality_filtered_research_manifest(
            market_profile_id="us-current-index-research"
        )

    def decided(live):
        """The rule's rows: the listings whose whole history was read, and the others."""
        issues = _json(live, "/api/workspace/data-issues")
        assert issues["issues"] == []
        rows = (issues["decided_by_rule"] or {"decided": []})["decided"]  # None: it decided none
        audits = {row["symbol"] for row in rows if row["option_id"] == "full_history_audit"}
        return audits, [row for row in rows if row["option_id"] != "full_history_audit"]

    with boot() as live:  # the person takes the entrant, whose Sector no source has yet
        live.operations.data_update._readiness(market).refresh_sources_if_due(observed_at=NOW)
        plan = _json(live, "/api/data-update/plan", method="POST", payload={})
        request = {"update_plan_hash": plan["plan_hash"]}
        _json(live, "/api/data-update/confirm", method="POST", payload=request)
        status = ended(live, _json(live, "/api/data-update/run", method="POST", payload=request))
        assert status["lifecycle"] == "SUCCEEDED", status
        # The list taken names each member by the ticker it had, so its audit stands: none is new.
        assert decided(live) == (set(), [])
    assert members().listing_for_symbol("NEWA") is None

    for day, aside, fetched_twice in ((1, True, 1), (2, False, 0)):
        clock[0] = NOW + timedelta(days=day)
        provider.calls.clear()
        with boot() as live:
            plan = _json(live, "/api/data-update/plan", method="POST", payload={})
            assert plan["status"] == "PLANNED" and plan["candidate_recheck"], plan
            status = ended(live, _run_by_schedule(live, monkeypatch, plan["plan_hash"]))
            assert status["lifecycle"] == "SUCCEEDED", status
            audits, (row,) = decided(live)
            assert audits == set(), "a day read a whole history again"
            through = _json(live, "/api/data-update")["inputs"]["panel_through"]
        assert through == (NOW.date() + timedelta(days=day)).isoformat()
        assert (row["symbol"], row["option_id"]) == (bad, "recoverable_quarantine")
        assert row["caveat"].startswith(
            "Its source's newest price or payment does not fit its history"
            if aside
            else "The earlier quarantine is no longer active"
        )
        manifest = members()
        assert (manifest.listing_for_symbol("NEWA") is None) == aside
        assert manifest.listing_for_symbol(bad) is not None  # set aside, it is a member still
        panel = PanelStateRepository(market.database, market_data=market)
        held = panel.active_listing_quarantines(
            manifest.revision_sha256, include_profile_history=True
        )
        assert len(held) == (2 if aside else 0)
        asked = Counter(symbol for kind, symbol, *_ in provider.calls if kind == "daily")
        assert sum(count > 1 for count in asked.values()) == fetched_twice, asked


@pytest.mark.private_data  # it updates its copy's market data
@pytest.mark.proves("data_platform.a_decided_row_never_stops_the_next_day")
@pytest.mark.parametrize("resumed", [True, False], ids=["resumed-that-day", "left-until-the-next"])
def test_a_person_is_asked_once_about_one_refused_row(
    quarantine_scale_seed, tmp_path, monkeypatch, resumed
):
    """Two companies pay 45% of their close on one day and the person sets one aside: the rerun, a
    Host started since, asks about the other alone. On the next day its source has corrected the
    other, and the first one's same row stops nothing. Once it is set aside no more, it is asked."""
    workspace, boot = _quarantine_review_workspace(
        quarantine_scale_seed, tmp_path, monkeypatch, anomaly="paid"
    )
    decided, other = QUARANTINE_SYMBOLS[:2]
    boot.paid.update({decided: 0.45, other: 0.45})
    market = MarketDataRepository(workspace)

    def day(live):
        """The day's update, run to its end or its stop, and the companies it asks about."""
        plan = _json(live, "/api/data-update/plan", method="POST", payload={})
        _, status = run_update_to_status(live, {"update_plan_hash": plan["plan_hash"]})
        issues = _json(live, "/api/workspace/data-issues")
        waiting = [i["case"] for i in issues["issues"] if i["status"] == "AWAITING_CHOICE"]
        asked = [one for case in waiting for one in case["listing_ids"]]
        return status["latest_failure_code"], sorted(symbols[one] for one in asked), issues

    listed = market.current_quality_filtered_research_manifest(
        market_profile_id="us-current-index-research"
    )
    symbols = {item.listing_id: item.symbol for item in listed.listings}
    review = "data.truth_review_required"
    with boot() as live:
        assert day(live)[:2] == (review, sorted((decided, other)))
        _confirm_quarantine(live, listed.listing_for_symbol(decided).listing_id)
    if resumed:
        with boot() as live:
            assert day(live)[:2] == (review, [other])
    del boot.paid[other]
    with boot(NOW + timedelta(days=1)) as live:
        code, asked, issues = day(live)
        assert (code, asked) == (None, [])
        assert [row["symbols"] for row in issues["left_out"]] == [[decided]]
    panel = PanelStateRepository(market.database, market_data=market)
    (standing,) = panel.active_listing_quarantines(
        listed.revision_sha256, include_profile_history=True
    )
    if resumed:
        profile = "us-current-index-research"
        held_on = NOW.date() + timedelta(days=1)
        scope = {
            "market_profile_id": profile,
            "sessions": [held_on],
            "listing_ids": [standing.listing_id],
        }
        sealed = panel.panel_source_exclusions(**scope)
        (left_out,) = issues["left_out"]
        offered = left_out["next_requests"][f"reopen:{decided}"]
        with boot(NOW + timedelta(days=1, hours=1)) as live:
            request = PortfolioResearchOperationRequest(**offered)
            denied = live.operations.execute(request, caller="EXTERNAL_AUTOMATION")
            assert str(denied["status"]).startswith("REFUSED")
            assert live.operations.execute(request)["status"] == "REOPENED"
        assert panel.panel_source_exclusions(**scope) == sealed
        assert (
            panel.quarantine_lineage(market_profile_id=profile, listing_id=standing.listing_id)[-1][
                1
            ]
            == "WITHDRAWN"
        )
    else:
        panel.clear_listing_quarantine(
            quarantine_hash=standing.quarantine_hash,
            qualification_receipt_hash=fixture_digest("corrected price evidence"),
            cleared_at=NOW + timedelta(days=1, hours=1),
        )
    with boot(NOW + timedelta(days=2)) as live:
        assert day(live)[:2] == (review, [decided])


def _run_by_schedule(live, monkeypatch, plan):
    """Run a planned update as the person's daily schedule runs its own day."""
    automation = live.operations.automation
    monkeypatch.setattr(automation, "installed", (BOOK,))
    monkeypatch.setattr(automation, "execute", lambda _: {"status": "NOTHING_DUE"})
    automation.configure(enabled=True, package_ids=(BOOK,), chosen_by="HUMAN")
    update = PortfolioResearchOperationRequest(operation="DATA_UPDATE_RUN", update_plan_hash=plan)
    monkeypatch.setattr(automation, "execute", lambda _: live.operations.execute(update))
    with automation._lock:
        return automation._run(BOOK, {"update_plan_hash": plan}, automation.settings())


def _quarantine_review_workspace(
    seed, tmp_path, monkeypatch, *, anomaly="single_session", ruled=False
):
    """Double one day's prices or keep the jump as a standing level shift, or have the listings
    `boot.paid` names pay that share of their close on the first day; unless `ruled`, the workspace
    configures no rule, so each case asks for a choice."""

    workspace = tmp_path / "quarantine-workspace"
    admitted(shutil.copytree(seed, workspace))
    manifest = bind_existing_data_workspace(workspace)
    if not ruled:
        manifest = manifest.with_bindings(data_decision_rule=DataDecisionRule(max_cases=0))
        publish_research_workspace_manifest(workspace, manifest)
    provider = development_universe.DevelopmentProvider(
        sessions=development_universe.calendar_sessions(),
        listings=QUARANTINE_LISTINGS,
        row_cap=sufficient_universe.ROW_CAP,
    )
    bars = provider.bars_for
    persistent = anomaly == "level_shift"

    def with_unexplained_move(symbol):
        rows = bars(symbol)
        if symbol != QUARANTINE_SYMBOLS[0] or anomaly == "paid":
            return rows
        cutoff = NOW.date()
        return [
            row.rescaled(2.0)
            if row.session == cutoff or (persistent and row.session > cutoff)
            else row
            for row in rows
        ]

    monkeypatch.setattr(provider, "bars_for", with_unexplained_move)
    paid, actions = {}, provider.actions

    def with_payment(item, listing_id):
        events = actions(item, listing_id)
        if item.symbol not in paid:
            return events
        close = next(row.close for row in bars(item.symbol) if row.session == NOW.date())
        cash = round(close * paid[item.symbol], 2)
        return (
            *events,
            CorporateActionEvent(
                listing_id, provider.name, NOW.date(), "CASH_DIVIDEND", cash_amount=cash
            ),
        )

    monkeypatch.setattr(provider, "actions", with_payment)

    def boot(clock=NOW):
        return LocalPortfolioWebSession(
            workspace=workspace,
            workspace_manifest=manifest,
            resolver=_Resolver(_resolved()),
            data_provider=provider,
            data_source_loader=partial(
                development_universe.source_loader, listings=QUARANTINE_LISTINGS
            ),
            clock=lambda: clock,
        )

    boot.provider, boot.paid = provider, paid  # type: ignore[attr-defined]
    return workspace, boot


def _confirm_quarantine(live, listing_id=None):
    """The person sets the first open case's stock, or this one, aside on the page's own route."""
    cases = [issue["case"] for issue in _json(live, "/api/workspace/data-issues")["issues"]]
    case = next(c for c in cases if listing_id is None or c["listing_ids"] == [listing_id])
    option = next(v for v in case["options"] if v["option_id"] == "recoverable_quarantine")
    choice = {
        "data_issue_case_token": case["case_token"],
        "data_issue_evidence_hash": case["evidence_hash"],
        "data_issue_option_id": option["option_id"],
        "data_issue_option_hash": option["option_hash"],
    }
    decision = _json(live, "/api/workspace/data-issues/confirm", method="POST", payload=choice)
    assert decision["status"] == "CONFIRMED_PENDING_REVALIDATION"
    return case, decision


def _decide_quarantine(live, plan):
    """Plan, run to the review stop, confirm ``recoverable_quarantine`` on the page's route."""

    request = {"update_plan_hash": plan["plan_hash"]}
    admitted, status = run_update_to_status(live, request, timeout=180)
    assert status["lifecycle"] == "BLOCKED", status
    assert status["latest_failure_code"] == "data.truth_review_required", status
    case, decision = _confirm_quarantine(live)
    continuation = decision["continuations"][0]
    assert continuation["task_id"] == admitted["task_id"]
    # The stop is explained on the page's own route, by its stable code.
    assert continuation["failure_reason"]["code"] == "data.truth_review_required"
    assert "data decision" in continuation["failure_reason"]["explanation"]
    return admitted["task_id"], request, case


@pytest.fixture(scope="module")
def standing_quarantine_seed(quarantine_scale_seed, tmp_path_factory):
    """One original first-day decision/publication; every recheck owns its copy."""

    def build(root):
        with pytest.MonkeyPatch.context() as monkeypatch:
            day_one = NOW
            workspace, boot = _quarantine_review_workspace(
                quarantine_scale_seed,
                tmp_path_factory.mktemp("standing-quarantine"),
                monkeypatch,
                anomaly="level_shift",
            )
            with boot(day_one) as live:
                plan = _json(live, "/api/data-update/plan", method="POST", payload={})
                task_id, request, case = _decide_quarantine(live, plan)
            # Reopened between the decision and its continuation: the same Task
            # continues from the recorded decision, nothing is asked again.
            with boot(day_one) as live:
                assert [str(item) for item in live.resumed_task_ids] == []
                _, status = run_update_to_status(live, request, task_id=task_id)
                assert status["lifecycle"] == "SUCCEEDED", status
                assert (
                    _json(live, "/api/data-update")["inputs"]["panel_through"]
                    == day_one.date().isoformat()
                )
        copy_workspace(workspace, root)
        return {"case": case}

    return session_workspace(tmp_path_factory, "standing_quarantine", build)


@pytest.mark.parametrize("day_two", ["unchanged", "new_anomaly", "explained", "without_bars"])
def test_a_standing_quarantine_is_continued_across_an_unchanged_anomaly_and_not_otherwise(
    standing_quarantine_seed, tmp_path, monkeypatch, day_two
):
    """A standing quarantine is continued across an unchanged anomaly and not otherwise."""

    day_one, day_two_clock = NOW, NOW + timedelta(days=1)
    source, metadata = standing_quarantine_seed
    restore_seed(source)  # its published market rows live in the machine it was built on
    workspace, boot = _quarantine_review_workspace(
        source, tmp_path, monkeypatch, anomaly="level_shift"
    )
    market = MarketDataRepository(workspace)
    panel_state = PanelStateRepository(market.database, market_data=market)
    parent = market.current_quality_filtered_research_manifest(
        market_profile_id="us-current-index-research"
    )
    provider = boot.provider  # type: ignore[attr-defined]
    case = deepcopy(metadata["case"])
    listing_id = case["listing_ids"][0]
    standing = panel_state.active_listing_quarantines(
        parent.revision_sha256, include_profile_history=True, qualification_domain="MARKET_DATA"
    )
    assert [item.listing_id for item in standing] == [listing_id]
    original = standing[0]
    assert original.recheck_after_at <= day_two_clock

    if day_two == "new_anomaly":
        # A second jump on the new session: a different anomaly, not the old one.
        bars = provider.bars_for

        def with_second_jump(symbol):
            return [
                row.rescaled(2.0)
                if symbol == QUARANTINE_SYMBOLS[0] and row.session == day_two_clock.date()
                else row
                for row in bars(symbol)
            ]

        monkeypatch.setattr(provider, "bars_for", with_second_jump)
    elif day_two == "without_bars":
        # The set-aside listing's source has no bar of the new session.
        every = provider.bars_for
        monkeypatch.setattr(
            provider,
            "bars_for",
            lambda symbol: [
                row
                for row in every(symbol)
                if symbol != QUARANTINE_SYMBOLS[0] or row.session < day_two_clock.date()
            ],
        )
    elif day_two == "explained":
        # The provider now reports the split behind the jump.
        fetch_actions = provider.fetch_action_history

        def split_history(*, listing_id, provider_symbol, start, end):
            if provider_symbol == QUARANTINE_SYMBOLS[0] and start <= day_one.date() <= end:
                return (
                    CorporateActionEvent(
                        listing_id=listing_id,
                        provider="yfinance",
                        effective_date=day_one.date(),
                        action_kind="SPLIT",
                        new_shares_per_old_share=0.5,
                        cash_amount=None,
                        provisional=False,
                        provenance="fixture",
                    ),
                )
            return fetch_actions(
                listing_id=listing_id, provider_symbol=provider_symbol, start=start, end=end
            )

        monkeypatch.setattr(provider, "fetch_action_history", split_history)

    with boot(day_two_clock) as live:
        plan = _json(live, "/api/data-update/plan", method="POST", payload={})
        assert plan["status"] == "PLANNED", plan
        _, status = run_update_to_status(live, {"update_plan_hash": plan["plan_hash"]})
        issues = _json(live, "/api/workspace/data-issues")
        current = panel_state.active_listing_quarantines(
            parent.revision_sha256, include_profile_history=True, qualification_domain="MARKET_DATA"
        )
        if day_two == "new_anomaly":
            assert status["lifecycle"] == "BLOCKED", status
            assert status["latest_failure_code"] == "data.truth_review_required"
            pending = [item for item in issues["issues"] if item["status"] == "AWAITING_CHOICE"]
            assert len(pending) == 1 and pending[0]["case"]["listing_ids"] == [listing_id]
            assert pending[0]["case"]["case_token"] != case["case_token"]
            sessions = pending[0]["case"]["evidence"][0]["unexplained_sessions"]
            assert sessions == [day_one.date().isoformat(), day_two_clock.date().isoformat()]
            assert [item.quarantine_hash for item in current] == [original.quarantine_hash]
            # The page says why it asks again over a listing that carries a decision.
            (note,) = pending[0]["standing_quarantine"]["standing"]
            assert note["quarantine_hash"] == original.quarantine_hash
            assert note["execution_receipt_hash"] == original.execution_receipt_hash
            assert note["continuation_refused"] == ["ANOMALY_CHANGED"]
            assert issues["continued_dispositions"] == []
            return
        assert status["lifecycle"] == "SUCCEEDED", status.get("worker_failure")
        assert not [item for item in issues["issues"] if item["status"] == "AWAITING_CHOICE"]
        readback = _json(live, "/api/data-update")
        assert readback["status"] == "PUBLISHED"
        assert readback["inputs"]["panel_through"] == day_two_clock.date().isoformat()
        assert readback["inputs"]["manifest_revision"] == parent.revision_sha256
        assert market.membership_events("us-current-index-research") == ()
        snapshot = panel_state.feature_panel_snapshot_for_active("us-current-index-research")
        from alphalattice.control.workspace_runtime.artifacts import ArtifactResolver

        payload = ArtifactResolver(workspace / "artifacts").load_feature_panel_manifest(
            str(snapshot["manifest_uri"])
        )
        if day_two == "explained":
            assert current == ()
            assert payload["safe_summary"]["quality_governance"]["admitted_listing_count"] == 60
            return
        # The one thing a person hears of it: the company is no part of the choice.
        told = [(row["done"], row["symbols"]) for row in issues["left_out"]]
        assert told == [("LEFT_OUT", [QUARANTINE_SYMBOLS[0]])]
        # Continued: a new quarantine over the new evidence, chained to the
        # original decision, due again a day later; no new decision recorded.
        assert len(current) == 1 and current[0].listing_id == listing_id
        continued = current[0]
        assert continued.quarantine_hash != original.quarantine_hash
        assert continued.continued_from_quarantine_hash == original.quarantine_hash
        assert continued.recheck_after_at > day_two_clock
        assert payload["safe_summary"]["quality_governance"]["admitted_listing_count"] == 59
        dispositions = issues["continued_dispositions"]
        assert len(dispositions) == 1
        chain = dispositions[0]
        assert chain["listing_id"] == listing_id
        assert chain["original"]["case_token"] == case["case_token"]
        assert chain["original"]["option_id"] == "recoverable_quarantine"
        assert chain["original"]["execution_receipt_hash"] == original.execution_receipt_hash
        assert [item["quarantine_hash"] for item in chain["continuations"]] == [
            continued.quarantine_hash
        ]
        latest = chain["continuations"][-1]
        assert latest["continued_from_quarantine_hash"] == original.quarantine_hash
        rule = (
            "source_still_without_bars"
            if day_two == "without_bars"
            else "unchanged_unexplained_move"
        )
        assert latest["rule"] == f"recoverable_quarantine.{rule}.v1"
        assert latest["current_evidence_hash"] != original.evidence_hash
        assert latest["unexplained_sessions"] == (
            [] if day_two == "without_bars" else [day_one.date().isoformat()]
        )
        assert len(live.session.task_control_registry.tasks()) == 2
        # The CLI operation and the page's route read the same disposition object.
        from alphalattice.interface.local_application.client import LocalResearchClient

        assert LocalResearchClient(workspace).request({"operation": "DATA_ISSUES"}) == issues
    # Reopened after the continuation: the disposition reads back, nothing resumes.
    with boot(day_two_clock) as live:
        assert not live.resumed_task_ids
        again = _json(live, "/api/workspace/data-issues")["continued_dispositions"]
        assert [item["continuations"][-1]["quarantine_hash"] for item in again] == [
            continued.quarantine_hash
        ]


def test_quarantine_decision_keeps_nominal_membership_and_continues_the_same_task(
    quarantine_scale_seed, tmp_path, monkeypatch
):
    """Quarantine decision keeps nominal membership and continues the same task."""
    from alphalattice.control.workspace_runtime.artifacts import ArtifactResolver
    from alphalattice.foundation.feature_engine.panels.reader import (
        FeaturePanelReader,
        FeaturePanelReadRequest,
    )

    workspace, boot = _quarantine_review_workspace(quarantine_scale_seed, tmp_path, monkeypatch)
    market = MarketDataRepository(workspace)
    parent = market.current_quality_filtered_research_manifest(
        market_profile_id="us-current-index-research"
    )
    assert market.universe_bootstrap("us-current-index-research") is not None
    with boot() as live:
        plan = _json(live, "/api/data-update/plan", method="POST", payload={})
        task_id, request, case = _decide_quarantine(live, plan)
        _, status = run_update_to_status(live, request, task_id=task_id)
        assert status["lifecycle"] == "SUCCEEDED", status
        readback = _json(live, "/api/data-update")
        assert readback["status"] == "PUBLISHED" and readback["current_input_failure"] is None
        assert readback["inputs"]["manifest_revision"] == parent.revision_sha256
        assert readback["inputs"]["panel_through"] == NOW.date().isoformat()
        current = market.current_quality_filtered_research_manifest(
            market_profile_id="us-current-index-research"
        )
        assert current.listings == parent.listings
        assert market.membership_events("us-current-index-research") == ()
        snapshot = PanelStateRepository(
            market.database, market_data=market
        ).feature_panel_snapshot_for_active("us-current-index-research")
        resolver = ArtifactResolver(workspace / "artifacts")
        payload = resolver.load_feature_panel_manifest(str(snapshot["manifest_uri"]))
        assert payload["safe_summary"]["membership"]["as_of_member_count"] == 60
        assert payload["safe_summary"]["quality_governance"]["admitted_listing_count"] == 59
        assert payload["safe_summary"]["membership"]["source_exclusions"]
        rows = pa.Table.from_batches(
            list(
                FeaturePanelReader(resolver).batches(
                    FeaturePanelReadRequest(
                        str(snapshot["manifest_uri"]), NOW.date(), NOW.date(), ("mom_126_21",)
                    )
                )
            )
        ).to_pandas()
        assert len(rows) == 60
        refused = rows["listing_id"].isin(case["listing_ids"])
        assert rows.loc[refused, "mom_126_21"].isna().all()
        assert rows.loc[~refused, "mom_126_21"].notna().sum() == 59
        assert len(live.session.task_control_registry.tasks()) == 1
        repeated = _json(live, "/api/data-update/run", method="POST", payload=request)
        assert repeated["status"] == "REUSED_EXACT" and repeated["task_id"] is None
    with boot() as live:
        reopened = _json(live, "/api/data-update")
        assert reopened["status"] == "PUBLISHED"
        assert reopened["inputs"]["manifest_revision"] == parent.revision_sha256
        assert not live.resumed_task_ids


def test_missing_quality_scope_refuses_publication_and_child_evidence_still_refuses(
    quarantine_scale_seed, tmp_path, monkeypatch
):
    """Missing quality scope refuses publication and child evidence still refuses."""

    from alphalattice.control.product_host.composition.workspace import WorkspaceRuntime
    from alphalattice.foundation.market_data_ops.sources.manifest import (
        build_quality_filtered_research_manifest,
    )

    workspace, boot = _quarantine_review_workspace(quarantine_scale_seed, tmp_path, monkeypatch)
    market = MarketDataRepository(workspace)
    parent = market.current_quality_filtered_research_manifest(
        market_profile_id="us-current-index-research"
    )
    with boot() as live:
        plan = _json(live, "/api/data-update/plan", method="POST", payload={})
        before = _json(live, "/api/data-update")["inputs"]
        task_id, request, _case = _decide_quarantine(live, plan)

        def unavailable(self, **kwargs):
            raise ValueError("fixture quality scope unavailable")

        monkeypatch.setattr(PanelStateRepository, "panel_source_exclusions", unavailable)
        for _attempt in range(2):
            _, status = run_update_to_status(live, request, timeout=180, task_id=task_id)
            assert status["lifecycle"] == "BLOCKED", status
            assert status["latest_failure_code"] == "feature.source_eligibility_unavailable", status
        after = _json(live, "/api/data-update")
        assert after["status"] == "NO_UPDATE_PUBLICATION"
        assert after["inputs"]["manifest_revision"] == parent.revision_sha256
        assert after["inputs"]["panel_through"] == before["panel_through"]

        def refuse(
            self, source, target, *, requested_as_of, now, verified=frozenset(), cutoff_us=None
        ):
            raise ValueError("source manifest has no reusable action-audit receipt: fixture")

        monkeypatch.setattr(MarketDataRepository, "bind_action_audit_receipts_to_manifest", refuse)
        child = build_quality_filtered_research_manifest(
            parent,
            eligible_listing_ids=tuple(item.listing_id for item in parent.listings[1:]),
        )
        with closing(
            WorkspaceRuntime.create(
                workspace=workspace,
                manifest=parent,
                provider=live.data_provider,
                artifact_root=workspace / "artifacts",
                application_controls=live.session,
            )
        ) as runtime:
            coordinator = runtime.maintenance_coordinator(
                readiness_gate=live.operations.data_update._readiness(market),
                clock=lambda: NOW,
            )
            assert not coordinator._bind_derived_manifest_evidence(
                parent,
                child,
                requested_as_of=NOW.date(),
                observed_at=NOW,
            )
        assert (
            market.current_quality_filtered_research_manifest(
                market_profile_id="us-current-index-research"
            )
            == parent
        )


def test_plan_and_binding_refusals_preserve_portfolio(qualified, tmp_path):
    workspace = tmp_path / "workspace"
    shutil.copytree(qualified, workspace)
    missing = tmp_path / "missing"
    with pytest.raises(ValueError, match="existing_data_required"):
        bind_existing_data_workspace(missing)
    assert not missing.exists()
    manifest = bind_existing_data_workspace(workspace)
    admit_market_fixture(workspace, manifest.workspace_id)
    provider = recording_provider()
    service = LocalPortfolioWebSession(
        workspace=workspace,
        workspace_manifest=manifest,
        resolver=_Resolver(_resolved()),
        data_provider=provider,
        data_source_loader=unchanged_membership_source(SYMBOLS),
        clock=lambda: NOW,
    )
    service.start()
    try:
        with pytest.raises(RuntimeError, match="writer_already_owned"):
            bind_existing_data_workspace(workspace)
        readback = _json(service, "/api/data-update")
        assert "data_update" not in _json(service, "/api/session?context=1")["research_context"]
        assert readback["status"] == "NO_UPDATE_PUBLICATION" and readback["inputs"] is not None
        plan = _json(service, "/api/data-update/plan", method="POST", payload={})
        market = MarketDataRepository(workspace)
        record = market.readiness.load("us-current-index-research")
        payload = record.__dict__.copy()
        payload["observed_at"] = payload.pop("updated_at")
        payload["last_checked_at"] = NOW
        market.readiness.save(**payload)
        refused = _json(
            service,
            "/api/data-update/run",
            method="POST",
            payload={"update_plan_hash": plan["plan_hash"]},
        )
        assert (
            refused["status"] == "REFUSED_INVALID_COMMAND"
            and "stale_plan" in refused["failure_code"]
        )
        assert provider.calls == [] and service.session.task_control_registry.tasks() == ()
        assert _json(service, "/api/plan", method="POST", payload={})["spec_hash"]
        # A frozen earlier manifest keeps the same strategy/default fields.
        assert (
            manifest.default_strategy_package_id
            == _manifest("data-update-qa").default_strategy_package_id
        )
    finally:
        service.stop()


def _feature_rows(
    workspace: Path, catalog, *, cutoffs: bool = False
) -> dict[tuple[str, date], dict[str, object]]:
    """The factor rows the workspace in a folder reads, a kept one's taken in as its Host would."""
    from alphalattice.foundation.feature_engine.storage.repositories import (
        FeatureStateRepository,
    )

    with workspace_recorded("data-update-qa", workspace):
        market = market_on_log(workspace)
    readiness = market.readiness.load("us-current-index-research")
    listings = tuple(
        item.listing_id
        for item in market.load_universe_manifest(readiness.active_manifest_id).listings
    )
    rows = (
        FeatureStateRepository(workspace, installed_catalog=catalog)
        .feature_rows(
            listing_ids=listings,
            catalog_hash=catalog.binding.catalog_hash,
            start=HISTORY_START,
            end=NOW.date(),
            row_hashes=True,
            cutoffs=cutoffs,
        )
        .to_pylist()
    )
    assert isinstance(rows, list)
    return {(str(row["listing_id"]), row["session_date"]): row for row in rows}


def _stored_catalogs(workspace: Path, catalog) -> dict[str, int]:
    """How many rows the workspace reads of each part of the catalog, for those it reads any."""
    from alphalattice.foundation.feature_engine.catalog.layer import FeatureCatalogLayer
    from alphalattice.foundation.feature_engine.storage.repositories import FeatureStateRepository

    feature = FeatureStateRepository(workspace, installed_catalog=catalog)
    listings = tuple({listing for listing, _ in _feature_rows(workspace, catalog)})
    parts = FeatureCatalogLayer.over(catalog).part_hashes
    counted = {part: feature.values.sessions_held(part, listings).num_rows for part in parts}
    return {part: rows for part, rows in counted.items() if rows}


def _same_value(old: object, new: object) -> bool:
    return (old is None and new is None) or old == new or (old != old and new != new)


def test_an_activation_computes_its_column_and_the_update_carries_every_other_value(
    qualified, activated_seed, tmp_path, monkeypatch
):
    """An activation computes its column and the update carries every other value."""

    from alphalattice.control.product_host.research_authoring.feature_activations import (
        workspace_feature_catalog,
    )
    from alphalattice.foundation.feature_engine.catalog.contracts import FeatureCatalog
    from alphalattice.foundation.feature_engine.catalog.layer import FeatureCatalogLayer

    layered, whole = tmp_path / "layered", tmp_path / "whole"
    shipped = FeatureCatalog.load()
    # Read here and below with no Host of their own.
    before = _feature_rows(admitted(shutil.copytree(qualified, tmp_path / "before")), shipped)
    shutil.copytree(activated_seed, layered)
    shutil.copytree(qualified, whole)
    assert before
    spec = _formula("formula_reversal_5", "close / lag(close, 5) - 1")
    extended = workspace_feature_catalog(layered)
    layer = FeatureCatalogLayer.over(extended)
    assert layer.layered and layer.base.binding.catalog_hash == shipped.binding.catalog_hash
    column = layer.columns[0].binding.catalog_hash
    with own_root(tmp_path / "whole-root"), monkeypatch.context() as unlayered:
        # The whole build an unlayered store makes, for the equivalence below, on a log of its own:
        # it is another copy of the same workspace.
        unlayered.setattr(
            FeatureCatalogLayer,
            "over",
            classmethod(lambda cls, catalog, base=None: cls(catalog=catalog, base=catalog)),
        )
        _activate(whole, spec)
        _run_data_update(whole)
        built = _feature_rows(whole, extended, cutoffs=True)
        assert _stored_catalogs(whole, extended) == {extended.binding.catalog_hash: len(built)}
        at_once = _active_panel_manifest(whole)

    # The two folders are one workspace, each with an update of its own: read this one's on
    # another machine.
    with own_root(tmp_path / "layered-data"), workspace_recorded("data-update-qa", layered):
        held = _feature_rows(admitted(layered), shipped)
        stored = _stored_catalogs(layered, extended)
        composed = _feature_rows(layered, extended)
        of_parts = [_feature_rows(layered, part, cutoffs=True) for part in layer.parts]
        panel = _active_panel_manifest(layered)
    assert all(held[key]["row_hash"] == row["row_hash"] for key, row in before.items())
    assert stored == {shipped.binding.catalog_hash: len(held), column: len(held)}, stored

    assert composed.keys() == built.keys() == held.keys()
    for key, row in built.items():
        said = [json.loads(str(rows[key]["input_cutoffs_json"])) for rows in of_parts]
        assert said[0] | said[1] == json.loads(str(row["input_cutoffs_json"])), key
        for factor_id in extended.factor_ids:
            assert _same_value(row[factor_id], composed[key][factor_id]), (factor_id, key)
    for key, row in before.items():
        for factor_id in shipped.factor_ids:
            assert _same_value(row[factor_id], composed[key][factor_id]), (factor_id, key)
    computed = [row["formula_reversal_5"] for row in composed.values()]
    assert sum(value is not None and value == value for value in computed) > len(computed) // 2

    assert panel["safe_summary"]["lineage"]["catalog_hash"] == extended.binding.catalog_hash
    assert panel["panel_content_hash"] == at_once["panel_content_hash"]


def test_a_layer_grows_by_an_activation_and_shrinks_by_a_deactivation(activated_seed, tmp_path):
    """requirement: a second activation computes its own column and holds the first; a
    deactivation drops its column catalog's rows and computes nothing, the shipped catalog's
    rows held throughout, and each update publishes the Panel of the catalog it installed."""

    from alphalattice.control.product_host.research_authoring.feature_activations import (
        workspace_feature_catalog,
    )
    from alphalattice.foundation.feature_engine.catalog.contracts import FeatureCatalog
    from alphalattice.foundation.feature_engine.catalog.layer import FeatureCatalogLayer

    workspace = tmp_path / "workspace"
    admitted(shutil.copytree(activated_seed, workspace))
    shipped = FeatureCatalog.load()
    reversal = _formula("formula_reversal_5", "close / lag(close, 5) - 1")
    drift = _formula("formula_drift_10", "close / lag(close, 10) - 1")
    first = FeatureCatalogLayer.over(workspace_feature_catalog(workspace))
    base = _feature_rows(workspace, shipped)
    reversal_rows = {
        key: row["row_hash"] for key, row in _feature_rows(workspace, first.columns[0]).items()
    }

    _activate(workspace, reversal, drift)
    _run_data_update(workspace)
    grown = FeatureCatalogLayer.over(workspace_feature_catalog(workspace))
    assert first.columns[0].binding.catalog_hash in grown.part_hashes
    assert {
        key: row["row_hash"] for key, row in _feature_rows(workspace, first.columns[0]).items()
    } == reversal_rows
    assert {key: row["row_hash"] for key, row in _feature_rows(workspace, shipped).items()} == {
        key: row["row_hash"] for key, row in base.items()
    }
    stored = _stored_catalogs(workspace, grown.catalog)
    assert stored == {part: len(base) for part in grown.part_hashes}
    assert (
        _active_panel_manifest(workspace)["safe_summary"]["lineage"]["catalog_hash"]
        == grown.catalog.binding.catalog_hash
    )

    _activate(workspace)
    _run_data_update(workspace)
    assert _stored_catalogs(workspace, shipped) == {shipped.binding.catalog_hash: len(base)}
    assert {key: row["row_hash"] for key, row in _feature_rows(workspace, shipped).items()} == {
        key: row["row_hash"] for key, row in base.items()
    }
    assert (
        _active_panel_manifest(workspace)["safe_summary"]["lineage"]["catalog_hash"]
        == shipped.binding.catalog_hash
    )


def test_transient_source_failure_resumes_captured_update(qualified, tmp_path):
    workspace = tmp_path / "workspace"
    shutil.copytree(qualified, workspace)
    manifest = bind_existing_data_workspace(workspace)
    admit_market_fixture(workspace, manifest.workspace_id)
    provider = recording_provider()
    provider.unavailable = True
    # An explicit recorded source-readiness signal, not a reclassification of
    # malformed Yahoo bars or proof that Yahoo exposes this finality signal.
    provider.unavailable_code = "data.daily_bar_not_final"
    clock = [NOW]
    service = LocalPortfolioWebSession(
        workspace=workspace,
        workspace_manifest=manifest,
        resolver=_Resolver(_resolved()),
        data_provider=provider,
        data_source_loader=unchanged_membership_source(SYMBOLS),
        clock=lambda: clock[0],
    )
    service.start()
    try:
        planned = _json(service, "/api/data-update/plan", method="POST", payload={})
        sent = _json(
            service,
            "/api/data-update/run",
            method="POST",
            payload={"update_plan_hash": planned["plan_hash"]},
        )
        service.dispatcher.drain_for_tests()
        status = _json(service, f"/api/status?task_id={sent['task_id']}")
        assert status["lifecycle"] == "DEFERRED", status.get("worker_failure") or status
        issues = _json(service, "/api/workspace/data-issues")
        assert issues["status"] == "DATA_TASK_WAITING_OR_BLOCKED" and not issues["issues"]
        calls = list(provider.calls)
        early = _json(
            service,
            "/api/data-update/run",
            method="POST",
            payload={"update_plan_hash": planned["plan_hash"]},
        )
        assert "retry_not_due" in early["failure_code"] and provider.calls == calls
        assert _json(service, "/api/workspace/data-issues") == issues
        assert _json(service, "/api/data-update")["receipt"] is None
        provider.unavailable = False
        clock[0] = NOW + timedelta(minutes=5)
        resumed = _json(
            service,
            "/api/data-update/run",
            method="POST",
            payload={"update_plan_hash": planned["plan_hash"]},
        )
        assert resumed["task_id"] == sent["task_id"]
        service.dispatcher.drain_for_tests()
        final = _json(service, f"/api/status?task_id={sent['task_id']}")
        assert final["lifecycle"] == "SUCCEEDED", final
        assert len(service.session.task_control_registry.tasks()) == 1
    finally:
        service.stop()


def test_a_failed_backup_stops_the_next_update_by_name_and_its_rerun_resumes(
    qualified, tmp_path, monkeypatch
):
    """Control: Failed backup stops next update by name and its rerun resumes."""
    from alphalattice.control.product_host.storage.backup import record_backup_failure

    workspace = tmp_path / "workspace"
    shutil.copytree(qualified, workspace)
    manifest = bind_existing_data_workspace(workspace)
    admit_market_fixture(workspace, manifest.workspace_id)
    wall = tmp_path / "wall"
    wall.write_text("a file, not a directory", encoding="utf-8")
    monkeypatch.setenv("ALPHALATTICE_BACKUP_ROOT", str(wall / "store"))
    record_backup_failure(workspace, OSError("the disk was full"), at=NOW)
    service = data_update_session(workspace, manifest)
    service.start()
    try:
        planned = _json(service, "/api/data-update/plan", method="POST", payload={})
        run = {"update_plan_hash": planned["plan_hash"]}
        sent = _json(service, "/api/data-update/run", method="POST", payload=run)
        service.dispatcher.drain_for_tests()
        stopped = _json(service, f"/api/status?task_id={sent['task_id']}")
        assert stopped["lifecycle"] == "BLOCKED", stopped
        assert stopped["failure_code"] == "workspace_data_update.archive_failed"
        monkeypatch.setenv("ALPHALATTICE_BACKUP_ROOT", str(tmp_path / "backups"))
        resumed = _json(service, "/api/data-update/run", method="POST", payload=run)
        assert resumed["task_id"] == sent["task_id"]
        service.dispatcher.drain_for_tests()
        final = _json(service, f"/api/status?task_id={sent['task_id']}")
        assert final["lifecycle"] == "SUCCEEDED", final
        assert list((tmp_path / "backups").rglob("generations/*.json"))
    finally:
        service.stop()


@pytest.mark.proves("product_host.an_overtaken_data_update_gives_way_to_a_newer_plan")
@pytest.mark.parametrize("left_stuck", [False, True], ids=["waiting", "left-by-an-earlier-build"])
def test_a_data_update_overtaken_in_the_queue_ends_by_name_and_holds_back_nothing(
    qualified, tmp_path, monkeypatch, left_stuck
):
    """The daily update moved the data while this one waited its turn: it stops at once with its
    own words and offers no recovery that could only fail again. One an earlier build left owing
    its recovery never answers a newer plan: that plan's run takes its place in one write."""
    workspace = tmp_path / "workspace"
    shutil.copytree(qualified, workspace)
    manifest = bind_existing_data_workspace(workspace)
    admit_market_fixture(workspace, manifest.workspace_id)
    monkeypatch.setenv("ALPHALATTICE_BACKUP_ROOT", str(tmp_path / "backups"))
    service = data_update_session(workspace, manifest)
    service.start()

    def state(task_id: object) -> tuple[str, str | None]:
        read = _json(service, f"/api/status?task_id={task_id}")
        return read["lifecycle"], read.get("failure_code")

    def update_again() -> str:
        planned = _json(service, "/api/data-update/plan", method="POST", payload={})
        run = {"update_plan_hash": planned["plan_hash"]}
        sent = _json(service, "/api/data-update/run", method="POST", payload=run)
        service.dispatcher.drain_for_tests()
        assert sent["task_id"] != str(waiting) and state(sent["task_id"])[0] == "SUCCEEDED", sent
        return str(sent["task_id"])

    try:
        app = service.operations.data_update
        app.plan()
        waiting = app.admit(app.last_plan).task_id
        market = MarketDataRepository(workspace)
        payload = market.readiness.load("us-current-index-research").__dict__.copy()
        payload["observed_at"] = payload.pop("updated_at")
        market.readiness.save(**{**payload, "last_checked_at": NOW})
        if left_stuck:
            stale = Mock(side_effect=ValueError("workspace_data_update.stale_plan"))
            with monkeypatch.context() as earlier:
                earlier.setattr(app, "execute_step", stale)
                with pytest.raises(ValueError, match="stale_plan"):
                    app.execute(waiting)
            assert state(waiting)[0] == "RECOVERY_REQUIRED"
            newer = update_again()
            assert state(waiting)[0] == "CANCELLED"
            with held().reading() as log:
                told = log.execute(
                    "SELECT details_json FROM workspace_task_event"
                    " WHERE task_id = ? AND kind = 'task.superseded'",
                    [str(waiting)],
                ).fetchall()
            assert [json.loads(row[0]) for row in told] == [{"by": newer}]
            return
        app.execute(waiting)
        assert state(waiting) == ("BLOCKED", "workspace_data_update.stale_plan")
        view: Any = service.operations.recovery_view(waiting)
        ways = {way["action"]: way["available"] for way in view["actions"]}
        assert ways == {"CANCEL": True, "RECOVER": False, "REPLAN": True}
        update_again()
    finally:
        service.stop()


def test_a_deferred_feature_build_is_built_again_once_its_retry_is_due(
    qualified, tmp_path, monkeypatch
):
    """The update's cycle runs the Feature build as its step (W10): a deferred build records
    its retry time on the cycle, the Task waits for it, and the next run builds again, where the
    retired Feature registry answered its deferred Task's projection and nothing resumed it."""
    workspace = tmp_path / "workspace"
    shutil.copytree(qualified, workspace)
    manifest = bind_existing_data_workspace(workspace)
    admit_market_fixture(workspace, manifest.workspace_id)
    clock = [NOW]
    retry_at = NOW + timedelta(minutes=2)
    builds: list[str] = []
    build = FeatureFoundationService.build

    def deferred_once(self, request, **kwargs):
        builds.append(request.request_hash)
        if len(builds) > 1:
            return build(self, request, **kwargs)
        # The cycle holds nothing across the build: another writer's short transaction runs.
        free = Event()
        probe = Thread(target=lambda: self.mutation_gate.run(free.set), daemon=True)
        probe.start()
        assert free.wait(timeout=5), "the cycle held the mutation gate across the Feature build"
        probe.join(timeout=5)
        return FeatureBuildOutcome(
            FeatureBuildStatus.DEFERRED,
            request.request_hash,
            None,
            {},
            retry_after_at=retry_at,
            failure_code="feature.sector_rate_limited",
        )

    monkeypatch.setattr(FeatureFoundationService, "build", deferred_once)
    service = LocalPortfolioWebSession(
        workspace=workspace,
        workspace_manifest=manifest,
        resolver=_Resolver(_resolved()),
        data_provider=recording_provider(),
        data_source_loader=unchanged_membership_source(SYMBOLS),
        clock=lambda: clock[0],
    )
    service.start()
    try:
        planned = _json(service, "/api/data-update/plan", method="POST", payload={})
        run = {"update_plan_hash": planned["plan_hash"]}
        sent = _json(service, "/api/data-update/run", method="POST", payload=run)
        service.dispatcher.drain_for_tests()
        status = _json(service, f"/api/status?task_id={sent['task_id']}")
        assert status["lifecycle"] == "DEFERRED", status
        assert len(builds) == 1
        early = _json(service, "/api/data-update/run", method="POST", payload=run)
        assert "retry_not_due" in early["failure_code"] and len(builds) == 1
        clock[0] = retry_at + timedelta(minutes=1)
        resumed = _json(service, "/api/data-update/run", method="POST", payload=run)
        assert resumed["task_id"] == sent["task_id"]
        service.dispatcher.drain_for_tests()
        final = _json(service, f"/api/status?task_id={sent['task_id']}")
        assert final["lifecycle"] == "SUCCEEDED", final
        assert len(builds) >= 2 and builds[1] == builds[0]
    finally:
        service.stop()


RECONCILIATION = "workspace_maintenance.feature_source_reconciliation_failed"


@pytest.mark.parametrize("stop", ["build", "reconciliation"])
def test_a_feature_build_that_failed_names_its_cause_beside_its_code(
    qualified, tmp_path, monkeypatch, stop
):
    """Control: Feature build failed names its cause beside its code."""
    workspace = tmp_path / "workspace"
    shutil.copytree(qualified, workspace)
    manifest = bind_existing_data_workspace(workspace)
    admit_market_fixture(workspace, manifest.workspace_id)
    failure = {
        "stage": "base_feature_materialization",
        "exception_type": "MemoryError",
        "listing_id": "listing-a",
        "first_target_session": "2026-09-01",
        "last_target_session": NOW.date().isoformat(),
        "detail": "",
        "traceback": (
            "service.py:1143 in build",
            "value_store.py:148 in persist",
        ),
    }

    def exhausted(self, request, **kwargs):
        return FeatureBuildOutcome(
            FeatureBuildStatus.BLOCKED,
            request.request_hash,
            None,
            {"materialized_listings": 0, "materialization_failure": failure},
            failure_code="feature.materialization_failed",
        )

    def unexplained(self, *_args, **_kwargs):  # a set change no session it lacked explains
        return (
            ProviderAdjustedSeriesRevision(
                receipt_hash=fixture_digest("changed series receipt"),
                next_series_hash=fixture_digest("changed series"),
                source_receipt_hash=fixture_digest("changed series receipt"),
                listing_id="listing-a",
                provider="fixture",
                prior_series_hash=None,
                scope_start=date(2026, 7, 1),
                scope_end=NOW.date(),
                full_history=False,
                changed_value_count=1,
                changed_return_sessions=(date(2026, 7, 1),),
                session_set_changed=True,
                uniform_rescale=False,
                observed_at=NOW,
            ),
        )

    if stop == "build":
        monkeypatch.setattr(FeatureFoundationService, "build", exhausted)
    else:
        monkeypatch.setattr(
            MarketDataRepository, "provider_adjusted_semantic_deltas_since", unexplained
        )
    service = data_update_session(workspace, manifest)
    service.start()
    try:
        planned = _json(service, "/api/data-update/plan", method="POST", payload={})
        run = {"update_plan_hash": planned["plan_hash"]}
        sent = _json(service, "/api/data-update/run", method="POST", payload=run)
        service.dispatcher.drain_for_tests()
        status = _json(service, f"/api/status?task_id={sent['task_id']}")
        assert status["lifecycle"] == "BLOCKED", status
        cause = {
            "exception_type": "MemoryError",
            "detail": "",
            "step": "base_feature_materialization",
            "unit": "listing-a",
            "first_session": "2026-09-01",
            "last_session": NOW.date().isoformat(),
        }
        if stop == "reconciliation":
            assert status["failure_code"] == RECONCILIATION
            assert maintenance_words(RECONCILIATION) in json.dumps(status), status
            cause = {
                "exception_type": "ValueError",
                "detail": "provider session-set change unexplained",
                "step": "source_reconciliation",
                "unit": "listing-a",
                "first_session": None,
                "last_session": None,
            }
        else:
            assert status["failure_code"] == "feature.materialization_failed"
            cause["traceback"] = list(failure["traceback"])
        assert status["failure_cause"] == cause
        assert _json(service, "/api/data-update")["failure_cause"] == cause
        if stop == "build":  # the Daily's research update stops with the data stage's cause
            record, item = _research_update_task(service, UUID(sent["task_id"]), tmp_path)
            assert record.failure_code == item.failure_code == status["failure_code"]
            assert item.failure_cause.model_dump(mode="json", exclude_none=True) == cause
    finally:
        service.stop()


def _research_update_task(service, data_task: UUID, root: Path) -> tuple[object, object]:
    """A research update Task whose update_inputs reads this data update's blocked result, run
    by the real Task runner: its record and BLOCKED work item, read back from its registry."""
    from alphalattice.control.product_host.composition import decision_advancement
    from alphalattice.control.task_control.contracts import TaskLifecycle, WorkItemLifecycle
    from alphalattice.control.task_control.registry import (
        DuckDbTaskControlRegistry,
        resolve_task_control_database,
    )
    from alphalattice.control.task_control.runner import (
        StageDisposition,
        StageExecutionResult,
        TaskControlRunner,
    )
    from tests.workspace_task_runner.task_control_support import FixtureTaskAdapter, task_contract

    (data_item,) = [
        item
        for item in service.session.task_control_registry.work_items(data_task)
        if item.lifecycle is WorkItemLifecycle.BLOCKED
    ]
    blocked = StageExecutionResult(
        StageDisposition.BLOCKED,
        failure_code=data_item.failure_code,
        failure_cause=data_item.failure_cause,
    )
    registry = DuckDbTaskControlRegistry(
        resolve_task_control_database(root / "research-update"), gate=WorkspaceMutationGate()
    )
    stages = decision_advancement.DecisionAdvancementApplication
    owner = object.__new__(stages)
    owner._inputs, owner.session = None, SimpleNamespace(task_control_registry=registry)
    owner.data = SimpleNamespace(
        historical_inputs_cover=lambda _plan: False, execute_step=lambda *_, **__: blocked
    )
    owner._plan_of = lambda _task: SimpleNamespace(data_plan=None)
    owner._cancel = owner._step = lambda *_: None

    class ResearchUpdate(FixtureTaskAdapter):
        def execute_stage(self, *, task, execution, work_item):
            self.executed.append(work_item.stage_id)
            update_inputs = SimpleNamespace(stage_id=decision_advancement.STAGES[1])
            return stages.execute_stage(
                owner, task=task, execution=execution, work_item=update_inputs
            )

    envelope, goal, plan = task_contract(salt="research-update")
    task = registry.admit(input_envelope=envelope, goal=goal, plan=plan, observed_at=NOW).record
    adapter = ResearchUpdate()
    runner = TaskControlRunner(
        registry=registry,
        adapters={adapter.task_kind: adapter},
        runtime_path=str(root / "research-update-runtime.sqlite"),
        clock=lambda: NOW,
        heartbeat_seconds=0.01,
    )
    try:
        runner.run_next()
    finally:
        runner.close()
    record = registry.task(task.task_id)
    assert record.lifecycle is TaskLifecycle.BLOCKED, record.failure_code
    (item,) = [
        state
        for state in registry.work_items(task.task_id)
        if state.lifecycle is WorkItemLifecycle.BLOCKED
    ]
    assert (item.failure_code, item.failure_cause) == (blocked.failure_code, blocked.failure_cause)
    return record, item


def _cancelled_cycle(tmp_path_factory, qualified, root: Path) -> dict[str, object]:
    """Run one maintenance cycle to its first listing and cancel it at the safe checkpoint."""
    from alphalattice.control.product_host.maintenance import data_update
    from alphalattice.control.workspace_runtime.network_access import set_network_access
    from alphalattice.kernel.config import Change, override

    workspace = tmp_path_factory.mktemp("cancelled-cycle") / "workspace"
    shutil.copytree(qualified, workspace)
    manifest = bind_existing_data_workspace(workspace)
    admit_market_fixture(workspace, manifest.workspace_id)
    provider = recording_provider()
    # A network provider's cycles stop between chunks, where the cancel lands; it needs the yes.
    provider.fetches_locally = False
    online = Change("a-remote-sources-yes", {"ALPHALATTICE_NETWORK_DISABLED": "0"})
    with pytest.MonkeyPatch.context() as monkeypatch, override(online):
        set_network_access(workspace, enabled=True, now=datetime.now(UTC))
        monkeypatch.setattr(data_update, "_MAINTENANCE_CYCLE_LISTINGS", 1)
        service = data_update_session(workspace, manifest, provider=provider)
        service.start()
        try:
            owner = service.operations.data_update
            planned = _json(service, "/api/data-update/plan", method="POST", payload={})
            plan = owner.prepare(planned["plan_hash"])
            checks = {"count": 0}

            def cancel_after_first_run() -> bool:
                checks["count"] += 1
                return checks["count"] > 1

            result = owner.execute_step(
                plan, "maintain_data_feature", cancelled=cancel_after_first_run
            )
            cycle_id = owner._cycle(plan).cycle_id
        finally:
            service.stop()
    copy_workspace(workspace, root)
    fetched = sorted({symbol for symbols, _s, _e in provider.calls for symbol in symbols})
    return {"disposition": result.disposition.value, "cycle_id": cycle_id, "fetched": fetched}


@pytest.fixture(scope="module")
def cancelled_cycle_seed(qualified, tmp_path_factory):
    """One cycle cancelled after its first listing; every test owns its copy."""

    def build(root: Path) -> dict[str, object]:
        return _cancelled_cycle(tmp_path_factory, qualified, root)

    return session_workspace(tmp_path_factory, "cancelled_cycle", build)


@pytest.fixture(scope="module")
def resumed_cycle_seed(cancelled_cycle_seed, tmp_path_factory):
    """The cancelled cycle's workspace after a new plan's update ran to its end."""
    source, cancelled = cancelled_cycle_seed

    def build(root: Path) -> dict[str, object]:
        restore_seed(source)
        copied = tmp_path_factory.mktemp("resumed-cycle") / "workspace"
        workspace = admitted(copy_workspace(source, copied))
        manifest = bind_existing_data_workspace(workspace)
        provider = recording_provider()  # a local provider resumes the rest in one cycle
        service = data_update_session(workspace, manifest, provider=provider)
        service.start()
        try:
            owner = service.operations.data_update
            again = _json(service, "/api/data-update/plan", method="POST", payload={})
            run = _json(
                service,
                "/api/data-update/run",
                method="POST",
                payload={"update_plan_hash": again["plan_hash"]},
            )
            service.dispatcher.drain_for_tests()
            status = _json(service, f"/api/status?task_id={run['task_id']}")
            cycle_id = owner._cycle(owner.prepare(again["plan_hash"])).cycle_id
        finally:
            service.stop()
        copy_workspace(workspace, root)
        fetched = sorted({symbol for symbols, _s, _e in provider.calls for symbol in symbols})
        return {"status": status, "cycle_id": cycle_id, "fetched": fetched, "cancelled": cancelled}

    return session_workspace(tmp_path_factory, "resumed_cycle", build)


def _seed_registry(seed, tmp_path: Path):
    """A copy of `seed`'s workspace and its maintenance registry, read with no Host."""

    source, metadata = seed
    restore_seed(source)  # its published market rows live in the machine it was built on
    workspace = copy_workspace(source, tmp_path / "workspace")
    return registry_of(workspace / "market-data.duckdb"), metadata


@pytest.mark.proves("data_platform.an_honoured_cancel_marks_its_cycle_at_the_safe_checkpoint")
def test_an_honoured_cancel_marks_its_cycle_at_the_safe_checkpoint(cancelled_cycle_seed, tmp_path):
    """An honoured cancel ends the step cancelled and marks its cycle where it stopped."""
    from alphalattice.control.data_platform.maintenance.contracts import MaintenanceStatus

    registry, cancelled = _seed_registry(cancelled_cycle_seed, tmp_path)
    assert cancelled["disposition"] == "CANCELLED"
    cycle = registry.cycle(cancelled["cycle_id"])
    assert cycle.status is MaintenanceStatus.CANCELLED
    assert cycle.failure_code == "workspace_maintenance.cancelled_at_safe_checkpoint"
    assert cycle.phase.value == "market_data" and cycle.retry_after_at is None
    assert cancelled["fetched"]
    assert_storage_places_known(tmp_path / "workspace", data_root())


@pytest.mark.proves("data_platform.recording_a_cancellation_twice_adds_nothing")
@pytest.mark.private_data  # its cancel writes the copy's maintenance registry
def test_recording_a_cancellation_twice_adds_nothing(cancelled_cycle_seed, tmp_path):
    """Recording the cancellation of a cancelled cycle again returns it unchanged."""
    registry, cancelled = _seed_registry(cancelled_cycle_seed, tmp_path)
    cycle = registry.cycle(cancelled["cycle_id"])
    assert registry.cancel(cycle.cycle_id, observed_at=NOW) == cycle


@pytest.mark.proves("data_platform.a_new_plan_after_a_cancel_reuses_its_listing_progress")
def test_a_new_plan_after_a_cancel_reuses_its_listing_progress(resumed_cycle_seed):
    """A legitimate new plan's update succeeds and fetches none the cancelled cycle fetched."""
    _source, resumed = resumed_cycle_seed
    before = set(resumed["cancelled"]["fetched"])
    # The reuse first: a cycle that fetched its listings again is named as such, whatever the
    # Task then made of it.
    assert set(resumed["fetched"]).isdisjoint(before - {"SPY"}), sorted(resumed["fetched"])
    assert resumed["status"]["lifecycle"] == "SUCCEEDED", resumed["status"]


@pytest.mark.proves("data_platform.the_resumed_cycle_completes")
def test_the_resumed_cycle_completes(resumed_cycle_seed, tmp_path):
    """Under this frozen clock the new plan binds the same request, so its cycle is the
    cancelled one resumed; under a moving clock it is a new cycle over the same maintenance
    operation. Either way it ends complete."""
    from alphalattice.control.data_platform.maintenance.contracts import MaintenanceStatus

    registry, resumed = _seed_registry(resumed_cycle_seed, tmp_path)
    assert registry.cycle(resumed["cycle_id"]).status is MaintenanceStatus.COMPLETED


@pytest.mark.proves("data_platform.a_completed_cycle_cannot_be_cancelled")
@pytest.mark.private_data  # its cancel writes the copy's maintenance registry
def test_a_completed_cycle_cannot_be_cancelled(resumed_cycle_seed, tmp_path):
    """A completed cycle refuses a cancellation."""
    registry, resumed = _seed_registry(resumed_cycle_seed, tmp_path)
    with pytest.raises(ValueError, match="already complete"):
        registry.cancel(resumed["cycle_id"], observed_at=NOW)


def test_update_authority_and_missing_input_refuse_before_work(qualified, tmp_path, monkeypatch):
    workspace = tmp_path / "workspace"
    shutil.copytree(qualified, workspace)
    manifest = bind_existing_data_workspace(workspace)
    admit_market_fixture(workspace, manifest.workspace_id)
    monkeypatch.setenv("ALPHALATTICE_NETWORK_DISABLED", "1")
    service = LocalPortfolioWebSession(
        workspace=workspace,
        workspace_manifest=manifest,
        resolver=_Resolver(_resolved()),
        clock=lambda: NOW,
        data_source_loader=unchanged_membership_source(),
    )
    service.start()
    manifest_path = workspace / "research-workspace.json"
    original_manifest = manifest_path.read_bytes()
    try:
        planned = _json(service, "/api/data-update/plan", method="POST", payload={})
        refused = _json(
            service,
            "/api/data-update/run",
            method="POST",
            payload={"update_plan_hash": planned["plan_hash"]},
        )
        assert "source_access_not_admitted" in refused["failure_code"]
        app = service.operations.data_update
        from alphalattice.control.data_platform.maintenance.contracts import WorkspaceDataUpdatePlan

        altered = app.last_plan.model_dump(mode="json")
        altered["request"]["target_market_session"] = "2026-08-04"
        with pytest.raises(ValueError, match="identity_invalid"):
            WorkspaceDataUpdatePlan.model_validate(altered)

        payload = json.loads(original_manifest)
        payload["data_update"]["profile_file_hash"] = "0" * 64
        manifest_path.write_text(json.dumps(payload), encoding="utf-8")
        try:
            assert (
                _json(service, "/api/data-update/plan", method="POST", payload={})["status"]
                == "REFUSED"
            )
        finally:
            manifest_path.write_bytes(original_manifest)

        resolver = PanelArtifactResolver(workspace / "artifacts")
        panel = json.loads(resolver.panel_manifest_bytes(planned["inputs"]["panel_hash"]))
        chunk = (
            workspace
            / "artifacts/feature-panel/chunks"
            / f"{blake3_filename(panel['chunks'][0]['chunk_hash'])}.parquet"
        )
        _is_the_readbacks_head(service)
        # The revision is read only while a publication's own session and Panel are current.
        published = read_workspace_inputs(workspace, manifest.data_update)
        for told, revision in (
            (published, published.data_revision_hash),
            (published.model_copy(update={"data_through": date(2020, 1, 2)}), None),
        ):
            _, head = read_data_head(workspace, manifest.data_update, published=told)
            assert head["data_revision_hash"] == revision
        held = chunk.with_suffix(".held")
        chunk.rename(held)
        try:
            missing = _json(service, "/api/data-update/plan", method="POST", payload={})
            assert (
                missing.items()
                >= {
                    "status": "REFUSED",
                    "failure_code": "workspace_data_update.artifact_missing",
                }.items()
            )
            assert (
                _json(service, "/api/data-update")["current_input_failure"]
                == missing["failure_code"]
            )
            _is_the_readbacks_head(service)
        finally:
            held.rename(chunk)
        market = MarketDataRepository(workspace)
        record = market.readiness.load("us-current-index-research")
        state = record.__dict__.copy()
        state["observed_at"] = state.pop("updated_at")
        market.readiness.save(**{**state, "status": "MANIFEST_UPDATE_PENDING"})
        blocked = _json(service, "/api/data-update/plan", method="POST", payload={})
        assert blocked["next_action"] == "RESOLVE_EXISTING_WORKSPACE_TRANSITION"
        assert service.session.task_control_registry.tasks() == ()
        market.readiness.save(**state)

        # A setup rebind must not replace authority below an admitted, unrun Task.
        app.provider = recording_provider()
        app.plan()
        app.admit(app.last_plan)
        assert app.provider.calls == []
        _is_the_readbacks_head(service)
        # An onboarding no update's approved change owns: an ordinary update is never named.
        market.readiness.save(**{**state, "status": "ONBOARDING_IN_PROGRESS"})
        waits = app.plan(fresh=True)
        market.readiness.save(**state)
        assert waits["failure_code"] == "workspace_data_update.existing_owner_action_required"
        assert "blocking_task_id" not in waits and app.transition_owner() is None
    finally:
        service.stop()
    with pytest.raises(ValueError, match="unsettled_tasks"):
        bind_existing_data_workspace(workspace)
    assert manifest_path.read_bytes() == original_manifest


def test_published_update_survives_process_death(qualified, tmp_path):
    """Control: Published update survives process death."""
    from tests.portfolio_strategy_lab.process_death import forced_process

    workspace = tmp_path / "workspace"
    shutil.copytree(qualified, workspace)
    manifest = bind_existing_data_workspace(workspace)
    admit_market_fixture(workspace, manifest.workspace_id)
    with forced_process(
        workspace,
        __name__,
        "publish_update_receipt",
        module_dir=(Path(__file__).resolve().parents[3] / "tests/workspace_maintenance"),
    ) as stopped:
        pass
    provider = recording_provider()
    service = data_update_session(workspace, manifest, provider=provider)
    service.start()
    try:
        service.dispatcher.drain_for_tests()
        status = _json(service, f"/api/status?task_id={stopped['task_id']}")
        assert status["lifecycle"] == "SUCCEEDED", status
        assert provider.calls == []
        assert len(service.session.task_control_registry.tasks()) == 1
        assert _json(service, "/api/data-update")["receipt"] is not None
    finally:
        service.stop()


def _crash_child(workspace: str, phase: str) -> None:
    import os
    from threading import Event

    from alphalattice.control.product_host.composition.research_workspace import (
        read_research_workspace_manifest,
    )

    root = Path(workspace)
    service = LocalPortfolioWebSession(
        workspace=root,
        workspace_manifest=read_research_workspace_manifest(root),
        resolver=_Resolver(_resolved()),
        data_provider=recording_provider(),
        data_source_loader=unchanged_membership_source(SYMBOLS),
        clock=lambda: NOW,
    )
    original = WorkspaceDataUpdateApplication.execute_stage

    def interrupted(self, **kwargs):
        result = original(self, **kwargs)
        if kwargs["work_item"].stage_id == phase:
            print(
                "CRASH_BOUNDARY:"
                + json.dumps({"pid": os.getpid(), "task_id": str(kwargs["task"].task_id)}),
                flush=True,
            )
            Event().wait()
        return result

    WorkspaceDataUpdateApplication.execute_stage = interrupted
    service.start()
    plan = _json(service, "/api/data-update/plan", method="POST", payload={})
    _json(
        service,
        "/api/data-update/run",
        method="POST",
        payload={"update_plan_hash": plan["plan_hash"]},
    )
    service.dispatcher.drain_for_tests()
    service.stop()
