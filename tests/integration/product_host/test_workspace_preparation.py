"""Preparation and recovery use real owners and recorded sources."""

from __future__ import annotations

import dataclasses
import json
import os
from contextlib import nullcontext
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import pytest

from alphalattice.control.data_platform.data_decision_rule import DataDecisionRule
from alphalattice.control.product_host.composition.application_session import (
    WorkspaceApplicationSession,
)
from alphalattice.control.product_host.composition.local_web_session import LocalPortfolioWebSession
from alphalattice.control.product_host.composition.research_workspace import (
    ResearchWorkspaceManifest,
    initialize_research_workspace,
    publish_research_workspace_manifest,
    read_research_workspace_manifest,
)
from alphalattice.control.product_host.data_preparation.application import (
    WorkspacePreparationApplication,
)
from alphalattice.control.product_host.maintenance.data_update import bind_existing_data_workspace
from alphalattice.control.product_host.research_authoring.factor_inputs import (
    factor_input_paths,
    read_factor_bundle,
)
from alphalattice.control.task_control.contracts import (
    TaskLifecycle,
    WorkItemLifecycle,
)
from alphalattice.foundation.data_layer.panel_storage import PanelArtifactResolver, bind_panel_input
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
from alphalattice.interface.local_application.cli_contract import refusal_words
from alphalattice.interface.local_application.portfolio_research import (
    PortfolioResearchOperationRequest,
)
from alphalattice.interface.local_application.portfolio_research import (
    PortfolioResearchRequestDocument as PortfolioResearchAgentRequest,
)
from alphalattice.kernel import files as kernel_files
from alphalattice.kernel.execution import Events
from tests._support.history_fixtures import workspace_recorded
from tests._support.identity_fixtures import fixture_digest
from tests.portfolio_strategy_lab.host_requests import _json
from tests.portfolio_strategy_lab.local_web_support import InstalledAgent
from tests.pytest_environment import upgraded
from tests.researcher_methodology_surface.real_workspace import (
    FACTOR_SCALE,
    OBSERVED_AT,
    _source_loader_for,
    build_real_risk_workspace,
)
from tests.workspace_maintenance.registries import market_on_log
from tests.workspace_task_runner.task_control_support import task_execution

NO_READY = "data.current_universe_no_feature_ready_listings"


def test_initialization_creates_real_factor_inputs_and_reopens_without_strategies(fresh_prepared):
    root, original_readiness, view = fresh_prepared
    assert original_readiness == "RESEARCH_READY"
    manifest = read_research_workspace_manifest(root)
    assert manifest.strategy_installation == "NOT_INSTALLED"
    assert manifest.default_strategy_package_id is None
    assert manifest.data_update is not None and len(manifest.experiment_inputs) == 1
    with WorkspaceApplicationSession.acquire(root) as session:
        app = WorkspacePreparationApplication(session, clock=lambda: OBSERVED_AT)
        assert app.readback() == view

    # The recovered input goes with the workspace as a carried store. Recompute the
    # sealed Panel's keyed proofs through the receiving reader, including its locator IDs.
    with LocalPortfolioWebSession.from_workspace(root, clock=lambda: OBSERVED_AT):
        (recovered,) = manifest.experiment_inputs
        bundle = read_factor_bundle(root, recovered.binding_hash)
        archived, artifacts = factor_input_paths(root, recovered.binding_hash)
        readiness = MarketDataRepository(archived).readiness.load(
            manifest.data_update.market_profile_id
        )
        assert readiness is not None and readiness.status == "RESEARCH_READY", readiness
        resolver = PanelArtifactResolver(artifacts)
        panel = resolver.load_feature_panel_manifest(
            resolver.feature_panel_manifest_uri(bundle.panel_snapshot_hash)
        )
        chunks = panel["chunks"]
        assert isinstance(chunks, list)
        assert bundle.panel_parts
        assert bind_panel_input(resolver, chunks) == (
            bundle.panel_source_workspace_id,
            bundle.panel_parts,
        )
    assert bundle.binding_version == 3 and bundle.market_selection is not None
    assert bundle.database_snapshot_hash is None


@pytest.mark.parametrize("at_cutoff", [False, True])
def test_new_preparation_plan_and_exact_task_reuse_ignore_the_operator_cap(
    tmp_path: Path,
    at_cutoff: bool,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Storage caps leave preparation identity unchanged; pending cleanup precedes admission."""
    from alphalattice.control.product_host.storage.retention import (
        BoundedStorageRetentionOwner,
        StorageRetentionError,
        file_content_hash,
    )
    from alphalattice.control.workspace_runtime.storage.capacity import StorageCapStore
    from tests.workspace_maintenance.local_data_provider import recording_provider

    publish_research_workspace_manifest(
        tmp_path, ResearchWorkspaceManifest.research_only("operator-cap-isolation")
    )
    with WorkspaceApplicationSession.acquire(tmp_path) as session:
        cutoff = (OBSERVED_AT - timedelta(days=16)).replace(hour=20)
        now = [cutoff if at_cutoff else OBSERVED_AT]
        acquired_at = []
        load = _source_loader_for(("AAA", "BBB"))

        def bounded_source(*, observed_at):
            acquired_at.append(observed_at)
            return load(observed_at=observed_at)

        app = WorkspacePreparationApplication(
            session,
            clock=lambda: now[0],
            provider=recording_provider(),
            source_loader=bounded_source,
        )
        store = StorageCapStore(tmp_path)
        previews = []
        requested = cutoff.date()
        scope = {
            "requested_formation_session": requested,
            "requested_information_cutoff_at": cutoff,
        }
        for gib in (10, 20):
            store.write(gib * 1024**3, chosen_by="HUMAN", chosen_at=OBSERVED_AT)
            previews.append(app.plan(**scope))
        assert previews[0]["target_session"] == str(
            requested - timedelta(days=1) if at_cutoff else requested
        )
        assert previews[0]["plan_hash"] == previews[1]["plan_hash"]
        if not at_cutoff:
            relative = "artifacts/feature-panel/chunks/obsolete.parquet"
            chunk = tmp_path / relative
            chunk.parent.mkdir(parents=True, exist_ok=True)
            chunk.write_bytes(b"obsolete panel chunk")
            targets = {relative: file_content_hash(chunk)}
            retention = BoundedStorageRetentionOwner(tmp_path)
            references = fixture_digest("cleanup references")
            cleanup = retention.input_plan(
                retention.publish_input_plan({"references_hash": references, "targets": targets})
            )
            unlink = Path.unlink

            def chunk_in_use(path, *args, **kwargs):
                if path == chunk:
                    raise PermissionError("chunk held open")
                return unlink(path, *args, **kwargs)

            with monkeypatch.context() as held:
                held.setattr(Path, "unlink", chunk_in_use)
                with pytest.raises(PermissionError, match="chunk held open"):
                    retention.apply_input_plan(
                        cleanup, references_hash=references, eligible_targets=targets
                    )
            with pytest.raises(StorageRetentionError, match="Resume approved cleanup") as refused:
                app.confirm(previews[0]["plan_hash"], caller="HUMAN")
            assert refused.value.failure_code == "storage.cleanup_recovery_required"
            assert session.task_control_registry.tasks() == ()
            assert (
                retention.apply_input_plan(
                    cleanup, references_hash=references, eligible_targets=targets
                )
                == 1
            )
        tasks = []
        for gib, preview in zip((10, 20), previews, strict=True):
            store.write(gib * 1024**3, chosen_by="HUMAN", chosen_at=OBSERVED_AT)
            task = session.task_control_registry.task(
                app.confirm(preview["plan_hash"], caller="HUMAN").task_id
            )
            tasks.append(task)
        assert tasks[0] == tasks[1]
        assert tasks[0].lifecycle is TaskLifecycle.QUEUED
        stored_cutoff = tasks[0].input.payload["plan"].get("information_cutoff_at")
        assert (datetime.fromisoformat(stored_cutoff) if stored_cutoff else None) == (
            None if at_cutoff else cutoff
        )
        execution = task_execution(tasks[0], app.compatibility(tasks[0]), now[0])
        if at_cutoff:
            now[0] += timedelta(hours=1)
        app.execute_stage(task=tasks[0], execution=execution, work_item=tasks[0].plan.work_items[0])
        frozen = app._load(tasks[0].task_id, "freeze_sources")
        assert frozen["captured_at"] == now[0].isoformat()
        assert acquired_at == [now[0]]
    if at_cutoff:
        for bounded in (False, True):
            root = tmp_path / str(bounded)
            publish_research_workspace_manifest(
                root, ResearchWorkspaceManifest.research_only("arrival")
            )
            now[0] = cutoff.replace(hour=21, minute=59)
            with WorkspaceApplicationSession.acquire(root) as session:
                app = WorkspacePreparationApplication(
                    session,
                    clock=lambda: now[0],
                    provider=recording_provider(),
                    source_loader=load,
                )
                preview = app.plan(**(scope if bounded else {}))
                assert preview == app.plan(), "held scope must leave the ordinary plan exact"
                now[0] += timedelta(minutes=1)
                with pytest.raises(ValueError, match=r"^workspace_preparation\.preview_stale$"):
                    app.confirm(preview["plan_hash"], caller="HUMAN")


@pytest.mark.parametrize("budget_defect", ["cap", "resealed_derivation", "policy_hash"])
def test_historical_frozen_budget_is_fully_checked_but_never_grants_current_capacity(
    tmp_path: Path,
    budget_defect: str,
) -> None:
    """legacy outer/inner seals and derivation hold; admission reads the live cap."""

    from alphalattice.capabilities.domain_contracts.identity import canonical_hash
    from alphalattice.control.product_host.storage.contracts import resolve_storage_budget
    from alphalattice.control.task_control.runner import StageDisposition
    from alphalattice.control.workspace_runtime.storage.capacity import StorageCapStore
    from tests.workspace_maintenance.local_data_provider import recording_provider

    publish_research_workspace_manifest(
        tmp_path, ResearchWorkspaceManifest.research_only("legacy-cap")
    )
    with WorkspaceApplicationSession.acquire(tmp_path) as session:
        app = WorkspacePreparationApplication(
            session,
            clock=lambda: OBSERVED_AT,
            provider=recording_provider(),
            source_loader=_source_loader_for(("AAA", "BBB")),
        )
        plan = app.plan()
        store = StorageCapStore(tmp_path)
        store.write(20 * 1024**3, chosen_by="HUMAN", chosen_at=OBSERVED_AT)
        assert app.plan()["plan_hash"] == plan["plan_hash"]
        task = session.task_control_registry.task(
            app.confirm(plan["plan_hash"], caller="HUMAN").task_id
        )
        execution = task_execution(task, app.compatibility(task), OBSERVED_AT)
        freeze, prepare = task.plan.work_items[:2]
        fresh = app.execute_stage(task=task, execution=execution, work_item=freeze)
        assert fresh.disposition is StageDisposition.READY
        path = app.telemetry.path(task.task_id, freeze.stage_id)
        legacy = json.loads(path.read_text("utf-8"))
        estimate = legacy.pop("input_estimate")
        assert not any("cap" in key or "budget" in key for key in estimate)
        legacy["budget_upper_bound"] = resolve_storage_budget(
            active_listing_count=estimate["active_listing_count"],
            research_session_count=estimate["research_session_count"],
        ).model_dump(mode="json")
        legacy["content_hash"] = canonical_hash(
            {key: value for key, value in legacy.items() if key != "content_hash"}
        )
        app.telemetry.replace_json(path, legacy)
        sealed = path.read_bytes()
        repeated = app.execute_stage(task=task, execution=execution, work_item=freeze)
        assert repeated.disposition is StageDisposition.READY
        assert (
            app.verify_stage(
                task=task, execution=execution, work_item=freeze, evidence=repeated.evidence
            )
            == repeated.evidence
        )
        store.write(1, chosen_by="HUMAN", chosen_at=OBSERVED_AT)
        blocked = app.execute_stage(task=task, execution=execution, work_item=prepare)
        assert blocked.failure_code == "storage.managed_capacity_exceeded"
        store.write("auto", chosen_by="HUMAN", chosen_at=OBSERVED_AT)
        assert (
            app.execute_stage(task=task, execution=execution, work_item=freeze).evidence
            == repeated.evidence
        )
        assert path.read_bytes() == sealed
        bad_receipt = json.loads(sealed)
        budget = bad_receipt["budget_upper_bound"]
        if budget_defect == "policy_hash":
            budget["policy_hash"] = fixture_digest("wrong budget policy")
        else:
            budget["managed_cap_bytes"] += 1024**3
            if budget_defect == "resealed_derivation":
                budget["cleanup_target_bytes"] = int(budget["managed_cap_bytes"] * 0.8)
                budget["high_water_bytes"] = int(budget["managed_cap_bytes"] * 0.9)
                budget["policy_hash"] = canonical_hash(
                    {key: value for key, value in budget.items() if key != "policy_hash"}
                )
        bad_receipt["content_hash"] = canonical_hash(
            {key: value for key, value in bad_receipt.items() if key != "content_hash"}
        )
        app.telemetry.replace_json(path, bad_receipt)
        inner_refusal = app.execute_stage(task=task, execution=execution, work_item=freeze)
        assert inner_refusal.failure_code == "workspace_preparation.stage_tampered"
        with pytest.raises(ValueError, match=r"^workspace_preparation\.stage_tampered$"):
            app.verify_stage(
                task=task, execution=execution, work_item=freeze, evidence=repeated.evidence
            )
        assert path.read_bytes() != sealed
        assert json.loads(path.read_text("utf-8")) == bad_receipt

        # Keep the separate outer-tamper refusal without resealing the stage.
        legacy["budget_upper_bound"]["managed_cap_bytes"] += 1
        app.telemetry.replace_json(path, legacy)
        tampered = app.execute_stage(task=task, execution=execution, work_item=freeze)
        assert tampered.failure_code == "workspace_preparation.stage_tampered"


def test_stage_file_replace_outlives_a_momentary_sharing_violation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Publication retries preserve bytes, clean staging and reach Task failure codes."""

    from alphalattice.capabilities.domain_contracts import persistence
    from alphalattice.capabilities.domain_contracts.domain.errors import WorkspaceConflictError
    from tests.workspace_maintenance.local_data_provider import recording_provider

    workspace = tmp_path / "held  twice"  # a valid folder name a collapsed cause would change
    workspace.mkdir()
    publish_research_workspace_manifest(workspace, ResearchWorkspaceManifest.research_only("retry"))
    with WorkspaceApplicationSession.acquire(workspace) as session:
        app = WorkspacePreparationApplication(
            session,
            clock=lambda: OBSERVED_AT,
            provider=recording_provider(),
            source_loader=_source_loader_for(("AAA", "BBB")),
        )
        admission = app.confirm(app.plan()["plan_hash"], caller="HUMAN")
        task = session.task_control_registry.task(admission.task_id)
        target = app._path(task.task_id, "progress")
        calls = []
        real_replace = os.replace

        def flaky(source, destination):
            if Path(destination).parent == target.parent:
                calls.append(Path(destination))
                if len(calls) < 3:
                    raise PermissionError("temporary sharing violation")
            real_replace(source, destination)

        monkeypatch.setattr(persistence.os, "replace", flaky)
        monkeypatch.setattr(kernel_files, "pause", lambda _: None)
        values = app._save(task, "progress", {"completed": 1}, progress=True)
        assert len(calls) == 3
        assert app._load(task.task_id, "progress") == values
        assert list(target.parent.iterdir()) == [target]
        before = target.read_bytes()

        # A STATUS read that meets the replace itself waits it out, on Windows a refused open.
        real_read, met = Path.read_text, []

        def replaced_meanwhile(path, *args, **kwargs):
            if path == target and not met:
                met.append(path)
                raise PermissionError("being replaced")
            return real_read(path, *args, **kwargs)

        with monkeypatch.context() as during:
            during.setattr(Path, "read_text", replaced_meanwhile)
            assert app._load(task.task_id, "progress", optional=True) == values
        assert met == [target]

        def refused(source, destination):
            if Path(destination).parent == target.parent:
                calls.append(Path(destination))
                raise PermissionError("persistent sharing violation")
            real_replace(source, destination)

        calls.clear()
        monkeypatch.setattr(persistence.os, "replace", refused)
        with pytest.raises(WorkspaceConflictError) as blocked:
            app._save(task, "progress", {"completed": 2}, progress=True)
        assert blocked.value.failure.code == "catalog.replace_blocked"
        assert isinstance(blocked.value.__cause__, PermissionError)
        assert len(calls) == len(persistence.DURABLE_REPLACE_DELAYS) + 1
        assert target.read_bytes() == before
        assert list(target.parent.iterdir()) == [target]

        # The real Task runner records the refused source receipt. This path does no
        # compute and needs no worker process or queue before the first stage.
        monkeypatch.setattr(WorkspaceApplicationSession, "task_resources", lambda *_: nullcontext())
        app.execute(task.task_id)
        failed = session.task_control_registry.task(task.task_id)
        assert failed.lifecycle is TaskLifecycle.BLOCKED
        assert failed.failure_code == "catalog.replace_blocked"
        (cause,) = (
            item.failure_cause
            for item in session.task_control_registry.work_items(task.task_id)
            if item.failure_code == "catalog.replace_blocked"
        )
        assert cause is not None and cause.exception_type == "PermissionError"
        assert str(calls[-1]) in cause.detail  # the held file's whole path, as written
        assert not (workspace / "market-data.duckdb").exists()
        assert list(target.parent.iterdir()) == [target]
        assert target.read_bytes() == before


def test_an_agent_resumes_a_granted_preparation_from_its_own_answer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An agent resumes a granted preparation from its own answer."""

    from tests.workspace_maintenance.local_data_provider import recording_provider

    grant = "9" * 64
    publish_research_workspace_manifest(tmp_path, ResearchWorkspaceManifest.research_only("grant"))
    with LocalPortfolioWebSession.from_workspace(tmp_path, clock=lambda: OBSERVED_AT) as live:
        session = live.session
        app = WorkspacePreparationApplication(
            session,
            clock=lambda: OBSERVED_AT,
            provider=recording_provider(),
            source_loader=_source_loader_for(("AAA", "BBB")),
        )
        asked: list[str | None] = []

        def person_granted(_plan_hash: str, grant_hash: str | None) -> bool:
            asked.append(grant_hash)
            return grant_hash == grant

        monkeypatch.setattr(app, "delegated_resume_allowed", person_granted)
        plan_hash = app.plan()["plan_hash"]
        with pytest.raises(ValueError, match="human_confirmation_required"):
            app.confirm(plan_hash, caller="EXTERNAL_AUTOMATION")
        assert asked == [None]
        admitted = app.confirm(plan_hash, caller="EXTERNAL_AUTOMATION", grant_hash=grant)

        def no_second_command(*_args: object, **_kwargs: object) -> None:
            raise AssertionError("joining the admitted preparation queued another command")

        operations = live.operations
        operations.preparation = app
        monkeypatch.setattr(app, "execute", no_second_command)
        admissions = live.dispatcher.admissions
        asked.clear()
        answer = operations._workspace_operation(
            PortfolioResearchOperationRequest(
                operation="WORKSPACE_PREPARE_CONFIRM", preparation_plan_hash=plan_hash
            ),
            caller="EXTERNAL_AUTOMATION",
        )
        assert answer == {"status": "REUSED_IN_FLIGHT", "task_id": str(admitted.task_id)}
        assert asked == [grant, grant]
        assert live.dispatcher.admissions == admissions
        with pytest.raises(ValueError, match="human_confirmation_does_not_use_delegation"):
            app.confirm(plan_hash, caller="HUMAN", grant_hash=grant)


@pytest.mark.parametrize(
    ("failure_code", "decisions_ready", "stop_at_verification"),
    [
        pytest.param(
            "data.truth_review_required", False, False, id="data.truth_review_required-False"
        ),
        pytest.param(
            "data.truth_review_required", True, False, id="data.truth_review_required-True"
        ),
        pytest.param("catalog.replace_blocked", False, False, id="catalog.replace_blocked-False"),
        pytest.param("catalog.replace_blocked", False, True, id="final-verification"),
    ],
)
def test_a_preparation_with_pending_truth_decisions_offers_issues_before_confirmation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    failure_code: str,
    decisions_ready: bool,
    stop_at_verification: bool,
) -> None:
    """A preparation with pending truth decisions offers issues before confirmation."""
    from alphalattice.control.product_host.composition.research_workspace import (
        ResearchWorkspaceExperimentInput,
    )
    from alphalattice.control.product_host.data_preparation import application as preparation_owner
    from alphalattice.control.product_host.data_preparation.remediation import (
        WorkspaceDataIssueApplication,
    )
    from alphalattice.control.task_control.runner import StageDisposition, StageExecutionResult
    from tests.workspace_maintenance.local_data_provider import recording_provider

    publish_research_workspace_manifest(
        tmp_path, ResearchWorkspaceManifest.research_only("truth-review")
    )
    manifest_before = read_research_workspace_manifest(tmp_path)
    provider = recording_provider()
    decision_reads: list[bool] = []

    def current_decisions_ready(_owner: WorkspaceDataIssueApplication, **_facts) -> bool:
        decision_reads.append(decisions_ready)
        return decisions_ready

    monkeypatch.setattr(
        WorkspaceDataIssueApplication, "current_decisions_ready", current_decisions_ready
    )
    with WorkspaceApplicationSession.acquire(tmp_path) as session:
        app = WorkspacePreparationApplication(
            session,
            clock=lambda: OBSERVED_AT,
            provider=provider,
            source_loader=_source_loader_for(("AAA", "BBB")),
        )
        plan = app.plan()
        admitted = app.confirm(plan["plan_hash"], caller="HUMAN")
        manifest_expected = manifest_before
        bundle_reads = []
        if stop_at_verification:
            binding = ResearchWorkspaceExperimentInput(
                input_id="factor-development", binding_hash=fixture_digest("factor binding")
            )
            manifest_expected = manifest_before.with_bindings(experiment_inputs=(binding,))
            publish_research_workspace_manifest(tmp_path, manifest_expected)
            # Retain the earlier checkpoints so the real runner reaches the final Factor verifier.
            task = session.task_control_registry.task(admitted.task_id)
            for stage in preparation_owner.STAGES[:-1]:
                app._save(task, stage, {"binding_hash": binding.binding_hash})

            def refuse_bundle(_workspace, binding_hash):
                bundle_reads.append(binding_hash)
                raise ValueError(failure_code)

            monkeypatch.setattr(preparation_owner, "read_factor_bundle", refuse_bundle)
        else:
            monkeypatch.setattr(
                app,
                "execute_stage",
                lambda **_kwargs: StageExecutionResult(
                    StageDisposition.BLOCKED, failure_code=failure_code
                ),
            )
        app.execute(admitted.task_id)
        blocked = session.task_control_registry.task(admitted.task_id)
        assert blocked.lifecycle is TaskLifecycle.BLOCKED
        if stop_at_verification:
            assert bundle_reads == [binding.binding_hash]
            assert app._path(admitted.task_id, preparation_owner.STAGES[-1]).is_file()
        view = app.readback(admitted.task_id)
        pending = failure_code == "data.truth_review_required" and not decisions_ready
        assert view["status"] == "BLOCKED"
        assert view["task_id"] == str(admitted.task_id)
        assert view["plan_hash"] == plan["plan_hash"]
        assert view["failure_code"] == failure_code
        assert view["inputs"] == [] and view["published_binding_hash"] is None
        assert view["execution_binding_changed"] is False
        assert view["next_action"] == ("DATA_ISSUES" if pending else None)
        assert view["next_requests"] == (
            {"issues": {"operation": "DATA_ISSUES"}}
            if pending
            else {}
            if stop_at_verification
            else {
                "confirm": {
                    "operation": "WORKSPACE_PREPARE_CONFIRM",
                    "preparation_plan_hash": plan["plan_hash"],
                }
            }
        )
        assert view["confirmation_available"] is (False if pending else None)
        assert decision_reads == (
            [decisions_ready] if failure_code == "data.truth_review_required" else []
        )
        assert (
            session.task_control_registry.task(admitted.task_id).record_hash == blocked.record_hash
        )
        assert app.tasks() == (blocked,)
        assert read_research_workspace_manifest(tmp_path) == manifest_expected
        assert provider.calls == []
        assert not (tmp_path / "market-data.duckdb").exists()


def test_a_delegated_data_decision_carries_its_preparation_past_a_storage_stop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An exact live grant resumes the same Task after data and storage stops."""

    from alphalattice.capabilities.domain_contracts import persistence
    from alphalattice.interface.local_application.cli import main as client_main
    from alphalattice.interface.local_application.client import LocalResearchClient
    from tests.workspace_readiness.unexplained_move import unexplained_move

    # Its preparation runs a Factor study, whose walk-forward policy needs FACTOR_SCALE's history.
    provider, symbols = unexplained_move(standard=FACTOR_SCALE)
    calls = []
    for name in ("fetch_daily", "fetch_action_history", "fetch_adjusted_close_history"):
        original = getattr(provider, name)

        def tracked(*args, method=original, **kwargs):
            calls.append(tuple(args[0]) if args else (kwargs["provider_symbol"],))
            return method(*args, **kwargs)

        monkeypatch.setattr(provider, name, tracked)
    root = tmp_path / "delegated"
    initialize_research_workspace(root)
    # The shipped rule settles this move by itself: this person keeps every choice.
    manifest = read_research_workspace_manifest(root)
    asks = manifest.with_bindings(data_decision_rule=DataDecisionRule(max_cases=0))
    publish_research_workspace_manifest(root, asks)
    live = LocalPortfolioWebSession.from_workspace(root, clock=lambda: OBSERVED_AT)
    live.data_provider = provider
    live.data_source_loader = _source_loader_for(symbols, FACTOR_SCALE)
    with live:
        registry, app = live.session.task_control_registry, live.operations.preparation
        plan = _json(live, "/api/workspace/preparation/plan", method="POST", payload={})
        first = _json(
            live,
            "/api/workspace/preparation/confirm",
            method="POST",
            payload={"preparation_plan_hash": plan["plan_hash"]},
        )
        live.dispatcher.drain_for_tests(timeout=900)
        stopped = registry.task(UUID(first["task_id"]))
        assert (stopped.lifecycle, stopped.failure_code) == (
            TaskLifecycle.BLOCKED,
            "data.truth_review_required",
        ), live.dispatcher.failure(stopped.task_id)

        # The person delegates the decision, on the Workbench's route.
        issues = _json(live, "/api/workspace/data-issues")
        agent = LocalResearchClient(root)
        # Its own confirm, sent before any decision, is refused with the way to the issues.
        pending = agent.request(issues["next_requests"][f"continue:{stopped.task_id}"])
        code = "workspace_preparation.human_confirmation_required"
        assert (pending["status"], pending["failure_code"]) == ("REFUSED", code), pending
        words = refusal_words(code)
        assert (
            pending["detail"] == words["detail"] and pending["next_action"] == words["next_action"]
        )
        assert app.tasks() == (registry.task(stopped.task_id),)
        offers = {
            name: value
            for name, value in issues["next_requests"].items()
            if name.startswith(f"delegate:{stopped.task_id}:")
        }
        listed = live.operations.data_issues.offered_choices(registry.record_collection())[
            "next_requests"
        ]
        assert {name: listed[name] for name in offers} == offers and offers.keys() <= listed.keys()
        assert all(name.startswith(("preview:", "delegate:")) for name in listed)
        offer = offers[min(offers, key=lambda name: ("retain" not in name, name))]
        delegated = _json(
            live,
            "/api/workspace/data-issues/delegate",
            method="POST",
            payload={key: value for key, value in offer.items() if key != "operation"},
        )
        assert delegated["status"] == "DELEGATED" and not delegated["effect_applied"]
        grant = delegated["grant"]["grant_hash"]

        # The agent decides it under the grant; its continuation is the stopped Task's own
        # confirm, carrying the grant, and resumes that same Task (OP4).
        decided = agent.request(delegated["next_requests"]["confirm"])
        assert decided.get("failure_code") is None, decided
        continuation = decided["next_requests"][f"continue:{stopped.task_id}"]
        assert continuation == {
            "operation": "WORKSPACE_PREPARE_CONFIRM",
            "preparation_plan_hash": stopped.input.payload["plan"]["plan_hash"],
            "data_issue_grant_hash": grant,
        }
        assert "preparation_plan" not in decided["next_requests"]

        # In-place continuation keeps verified source work and never re-fetches its listings.
        captured = app._load(stopped.task_id, "freeze_sources")
        calls_before = len(calls)
        verified_before = {
            item.stage_id: item.attempt_count
            for item in registry.work_items(stopped.task_id)
            if item.lifecycle is WorkItemLifecycle.VERIFIED
        }
        assert verified_before
        # A storage failure stops it again: its records cannot be replaced.
        records = app._path(stopped.task_id, "progress").parent
        real_replace = os.replace

        def refused(source: Any, destination: Any) -> None:
            if Path(destination).parent == records:
                raise PermissionError("persistent sharing violation")
            real_replace(source, destination)

        monkeypatch.setattr(persistence.os, "replace", refused)
        monkeypatch.setattr(kernel_files, "pause", lambda _: None)
        confirmed = agent.request(continuation)
        assert confirmed["task_id"] == str(stopped.task_id), confirmed
        live.dispatcher.drain_for_tests(timeout=900)
        halted = registry.task(stopped.task_id)
        assert (halted.lifecycle, halted.failure_code) == (
            TaskLifecycle.BLOCKED,
            "catalog.replace_blocked",
        ), live.dispatcher.failure(stopped.task_id)
        monkeypatch.setattr(persistence.os, "replace", real_replace)
        assert halted.input == stopped.input
        assert app.delegated_resume_allowed(continuation["preparation_plan_hash"], grant)
        assert not app.delegated_resume_allowed("0" * 64, grant)
        for lifecycle, failure in (
            (TaskLifecycle.BLOCKED, "other.stop"),
            (TaskLifecycle.DEFERRED, "catalog.replace_blocked"),
        ):
            with monkeypatch.context() as outside:
                outside.setattr(
                    app,
                    "tasks",
                    lambda lifecycle=lifecycle, failure=failure: (
                        halted.model_copy(update={"lifecycle": lifecycle, "failure_code": failure}),
                    ),
                )
                assert not app.delegated_resume_allowed(
                    continuation["preparation_plan_hash"], grant
                )
        with monkeypatch.context() as expired:
            expired.setattr(
                app, "clock", lambda: datetime.fromisoformat(delegated["grant"]["expires_at"])
            )
            with pytest.raises(ValueError, match=r"feature_input\.delegation_expired"):
                app.require_confirmation_caller(
                    continuation["preparation_plan_hash"],
                    caller="EXTERNAL_AUTOMATION",
                    grant_hash=grant,
                )

        # Its readback says what stopped it and offers the confirm that resumes it; the agent
        # resumes it from that answer, naming no grant.
        held = agent.request(
            {"operation": "WORKSPACE_PREPARE_READBACK", "task_id": str(stopped.task_id)}
        )
        assert held["failure_code"] == "catalog.replace_blocked", held
        assert held["detail"] == refusal_words(held["failure_code"])["detail"], held
        assert held["next_requests"]["confirm"]["operation"] == "WORKSPACE_PREPARE_CONFIRM", held
        readback = tmp_path / "stopped.json"
        readback.write_text(json.dumps(held), encoding="utf-8")
        resumed = tmp_path / "resumed.json"
        code = client_main(
            [
                "--workspace",
                str(root),
                "preparation",
                "confirm",
                "--from",
                str(readback),
                "--output",
                str(resumed),
            ],
            serve=lambda _: pytest.fail("the confirm must use the running Host"),
        )
        answer = json.loads(resumed.read_text(encoding="utf-8"))
        assert code in {0, 3} and answer["task_id"] == str(stopped.task_id), (code, answer)
        live.dispatcher.drain_for_tests(timeout=900)
        assert registry.task(stopped.task_id).lifecycle is TaskLifecycle.SUCCEEDED, (
            live.dispatcher.failure(stopped.task_id)
        )
        assert app.tasks() == (registry.task(stopped.task_id),)
        assert app._load(stopped.task_id, "freeze_sources") == captured
        assert (
            verified_before.items()
            <= {
                item.stage_id: item.attempt_count
                for item in registry.work_items(stopped.task_id)
                if item.lifecycle is WorkItemLifecycle.VERIFIED
            }.items()
        )
        assert not [call for call in calls[calls_before:] if call != ("SPY",)]
        revoked = _json(
            live,
            "/api/workspace/data-issues/revoke",
            method="POST",
            payload={"data_issue_grant_hash": grant},
        )
        assert revoked["status"] == "REVOKED"
        with pytest.raises(ValueError, match=r"feature_input\.delegation_revoked"):
            app.require_confirmation_caller(
                continuation["preparation_plan_hash"],
                caller="EXTERNAL_AUTOMATION",
                grant_hash=grant,
            )


def test_optional_progress_delivery_never_governs_the_stage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The Task-bound Feature progress is telemetry: a failed delivery is counted with its
    typed cause and the work goes on; a file that cannot be read, is malformed or is
    another Task's is never promoted, and the last valid observation is kept."""

    from alphalattice.capabilities.domain_contracts import persistence
    from alphalattice.capabilities.domain_contracts.domain.errors import WorkspaceConflictError
    from alphalattice.capabilities.domain_contracts.identity import canonical_hash
    from alphalattice.control.observation_runtime.telemetry.progress import (
        WorkProgressUpdate,
        WorkspaceProgressPublisher,
    )
    from alphalattice.control.product_host.maintenance.data_update import (
        WorkspaceDataUpdateApplication,
    )
    from tests.workspace_maintenance.local_data_provider import recording_provider

    publish_research_workspace_manifest(
        tmp_path, ResearchWorkspaceManifest.research_only("telemetry")
    )
    # An unrelated old Task's optional observations cannot stop either owner opening.
    old_task = uuid4()
    legacy = {
        tmp_path / "runtime" / owner / str(old_task) / f"{channel}.json": b"{not json"
        for owner in ("preparation", "data-update")
        for channel in ("work-progress", "listing-activity")
    }
    for path, content in legacy.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    with WorkspaceApplicationSession.acquire(tmp_path) as session:
        app = WorkspacePreparationApplication(
            session,
            clock=lambda: OBSERVED_AT,
            provider=recording_provider(),
            source_loader=_source_loader_for(("AAA", "BBB")),
        )
        WorkspaceDataUpdateApplication(
            session=session,
            manifest=read_research_workspace_manifest(tmp_path),
            clock=lambda: OBSERVED_AT,
            provider=recording_provider(),
            source_loader=_source_loader_for(("AAA", "BBB")),
        )
        assert {path: path.read_bytes() for path in legacy} == legacy
        task = session.task_control_registry.task(
            app.confirm(app.plan()["plan_hash"], caller="HUMAN").task_id
        )
        execution = task_execution(task, app.compatibility(task), OBSERVED_AT)
        publisher = WorkspaceProgressPublisher(tmp_path / "artifacts")
        sink = app._bound_progress_sink(task, execution, "prepare_features", publisher)
        update = WorkProgressUpdate(
            operation_id="build",
            stage_id="base_feature_materialization",
            status="RUNNING",
            completed_units=3,
            total_units=10,
            unit_name="listings",
        )
        sidecar = app._path(task.task_id, "work-progress")

        # A healthy delivery: both copies written, the readback names the observation.
        assert sink(update) is not None
        first = app.readback()["work_progress"]
        assert first["availability"] == "NOT_CURRENT"  # queued, not this execution's
        assert (first["completed_units"], first["total_units"]) == (3, 10)
        assert first["delivery"] == {
            "attempts": 1,
            "delivered": 1,
            "failures": 0,
            "last_failure": None,
            "last_delivered_at": OBSERVED_AT.isoformat(),
        }

        # The sidecar replace is refused for good: the sink still returns the projection,
        # the workspace projection is still published, the failure is counted with its
        # typed code, and the earlier valid sidecar stays what the readback shows.
        real_record = app.telemetry.record_json

        def refuse_sidecar(path, data):
            raise WorkspaceConflictError("log delivery refused", code="catalog.replace_blocked")

        monkeypatch.setattr(app.telemetry, "record_json", refuse_sidecar)
        heartbeat = publisher.read().heartbeat_sequence
        assert sink(update.model_copy(update={"completed_units": 4})) is not None
        assert publisher.read().heartbeat_sequence == heartbeat + 1
        degraded = app.readback()["work_progress"]
        assert degraded["completed_units"] == 3, "the last valid sidecar is retained"
        assert degraded["delivery"]["failures"] == 1
        assert degraded["delivery"]["last_failure"] == {
            "target": "TASK_SIDECAR",
            "code": "catalog.replace_blocked",
            "type": "WorkspaceConflictError",
            "at": OBSERVED_AT.isoformat(),
        }
        assert not sidecar.exists(), "no sidecar is written by log telemetry"
        monkeypatch.setattr(app.telemetry, "record_json", real_record)

        # The workspace projection itself refuses: nothing is written, nothing raised.
        def refuse_publish(_update):
            raise OSError("projection store unavailable")

        monkeypatch.setattr(publisher, "publish", refuse_publish)
        assert sink(update.model_copy(update={"completed_units": 5})) is None
        assert app.readback()["work_progress"]["delivery"]["last_failure"] == {
            "target": "WORKSPACE_PROJECTION",
            "code": None,
            "type": "OSError",
            "at": OBSERVED_AT.isoformat(),
        }
        assert app.readback()["work_progress"]["delivery"]["failures"] == 2

        # Read failures: a torn or foreign file is never promoted; the last valid
        # observation this process wrote stays beside an UNREADABLE answer.
        valid = json.dumps(app.telemetry.read_json(sidecar, task.task_id)).encode()
        sidecar.parent.mkdir(parents=True, exist_ok=True)
        sidecar.write_bytes(b"{not json")
        unreadable = app.readback()["work_progress"]
        assert unreadable["availability"] == "UNREADABLE"
        assert unreadable["cause"] == "JSONDecodeError"
        assert unreadable["last_valid"]["completed_units"] == 3
        assert unreadable["last_valid"]["stage"] == "prepare_features"
        assert unreadable["delivery"]["failures"] == 2
        forged = json.loads(valid)
        forged["task_id"] = str(uuid4())
        forged["content_hash"] = canonical_hash(
            {k: v for k, v in forged.items() if k != "content_hash"}
        )
        sidecar.write_text(json.dumps(forged), encoding="utf-8")
        assert app.readback()["work_progress"]["availability"] == "UNBOUND"
        malformed = json.loads(valid)
        malformed["projection"] = {"stage_id": "x"}
        malformed["content_hash"] = canonical_hash(
            {k: v for k, v in malformed.items() if k != "content_hash"}
        )
        sidecar.write_text(json.dumps(malformed), encoding="utf-8")
        assert app.readback()["work_progress"]["availability"] == "UNREADABLE"
        assert app.readback()["work_progress"]["cause"] == "projection_invalid"
        tampered = json.loads(valid)
        tampered["projection"]["completed_units"] = 9
        sidecar.write_text(json.dumps(tampered), encoding="utf-8")
        assert app.readback()["work_progress"]["cause"] == "content_hash"

        # Correctly sealed documents (inner projection hash and outer content hash both
        # consistent) whose values break the update owner's invariants -- a zero total, a
        # naive instant, negative counts -- are a typed invalid read: no numeric work, no
        # exception through the readback, never BOUND, and the last valid observation is
        # not replaced by them; a torn file afterwards still returns that observation.
        def sealed(**changes):
            document = json.loads(valid)
            projection = {k: v for k, v in document["projection"].items() if k != "projection_hash"}
            projection.update(changes)
            projection["projection_hash"] = canonical_hash(projection)
            document["projection"] = projection
            document["content_hash"] = canonical_hash(
                {k: v for k, v in document.items() if k != "content_hash"}
            )
            sidecar.write_text(json.dumps(document), encoding="utf-8")

        for malformed_values in (
            {"completed_units": 0, "total_units": 0, "percent_complete": 0.0},
            {"updated_at": "2026-08-02T06:30:00"},
            {"completed_units": -1, "total_units": -2, "percent_complete": 50.0},
        ):
            sealed(**malformed_values)
            invalid = app.readback()["work_progress"]
            assert invalid["availability"] == "UNREADABLE"
            assert invalid["cause"] == "projection_invalid"
            retained = invalid["last_valid"]
            assert (retained["completed_units"], retained["total_units"]) == (3, 10)
            assert invalid["last_valid"]["age_seconds"] >= 0.0
        sidecar.write_bytes(b"{not json")
        torn = app.readback()["work_progress"]
        assert torn["cause"] == "JSONDecodeError"
        assert torn["last_valid"]["completed_units"] == 3, "no malformed file poisoned the fallback"
        sidecar.write_bytes(valid)
        assert app.readback()["work_progress"]["completed_units"] == 3

        # Existence itself failing is said so, not raised through the readback.
        def refuse_stat(self):
            if self == sidecar:
                raise PermissionError("metadata unavailable")
            return real_exists(self)

        real_exists = Path.is_file
        monkeypatch.setattr(Path, "is_file", refuse_stat)
        assert app.readback()["work_progress"]["cause"] == "PermissionError"
        monkeypatch.setattr(Path, "is_file", real_exists)
        # The durable stage record keeps its fail-closed write regardless.
        progress_path = app._path(task.task_id, "progress")
        real_replace = os.replace

        def refuse_progress(source, destination):
            if Path(destination) == progress_path:
                raise PermissionError("persistent sharing violation")
            real_replace(source, destination)

        monkeypatch.setattr(persistence.os, "replace", refuse_progress)
        with pytest.raises(WorkspaceConflictError) as blocked:
            app._save(task, "progress", {"phase": "prepare_features"}, progress=True)
        assert blocked.value.failure.code == "catalog.replace_blocked"
        assert not (tmp_path / "market-data.duckdb").exists()


def test_listing_activity_is_bound_bounded_and_optional(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Listing activity telemetry is bound to its listing, bounded in size, and optional."""

    from alphalattice.capabilities.domain_contracts.domain.errors import WorkspaceConflictError
    from alphalattice.control.data_platform.task_telemetry import TaskTelemetry
    from alphalattice.foundation.market_data_ops.sources.providers import ProviderFetchError
    from tests.workspace_maintenance.local_data_provider import recording_provider

    symbols = ("AAA", "BBB", "CCC", "FAIL")
    publish_research_workspace_manifest(tmp_path, ResearchWorkspaceManifest.research_only("units"))
    provider = recording_provider(symbols=symbols)
    fetch = provider.fetch_daily
    seen: dict[tuple[str, ...], dict[str, Any]] = {}
    sidecar_path: list[Path] = []
    refused: list[int] = []
    observed = [OBSERVED_AT]
    real_record = TaskTelemetry.record_json

    def refuse_second_sidecar_write(path, data):
        # Refuse the tenth transition's telemetry retry; the chunk still carries its rows.
        if sidecar_path and path == sidecar_path[0]:
            refused.append(1)
            if len(refused) == 2:
                raise WorkspaceConflictError("log delivery refused", code="catalog.replace_blocked")
        real_record(path, data)
        if sidecar_path and path == sidecar_path[0] and len(refused) == 1:
            # Read at the first delivery, while the stage still runs.
            seen.setdefault(("delivered",), app.readback())
            seen.setdefault(("preview",), app.preview())

    monkeypatch.setattr(TaskTelemetry, "record_json", staticmethod(refuse_second_sidecar_write))
    rates: list[dict[str, Any]] = []
    progress_writes: list[tuple[int, int | None]] = []
    real_replace = TaskTelemetry.replace_json

    def keep_rates(path, data, **kwargs):
        rates.extend([data["hydration"]] if "hydration" in data else [])
        kept = real_replace(path, data, **kwargs)
        if "raw_ready" in data:  # the data stage's listing counts, and as a follow reads them
            progress_writes.append((data["raw_ready"], app.listings_loaded(task.task_id)))
        return kept

    monkeypatch.setattr(TaskTelemetry, "replace_json", staticmethod(keep_rates))
    with (
        workspace_recorded("units", tmp_path),
        WorkspaceApplicationSession.acquire(tmp_path) as session,
    ):
        app = WorkspacePreparationApplication(
            session,
            clock=lambda: observed[0],
            provider=provider,
            source_loader=_source_loader_for(symbols),
        )
        task = session.task_control_registry.task(
            app.confirm(app.plan()["plan_hash"], caller="HUMAN").task_id
        )
        sidecar_path.append(app._path(task.task_id, "listing-activity"))

        def observe_from_the_network_edge(symbols_requested, **kwargs):
            # Read during the chunk, retaining the first read of each symbol.
            observed[0] += timedelta(milliseconds=100)
            seen.setdefault(tuple(symbols_requested), app.readback())
            if symbols_requested == ("FAIL",):
                raise ProviderFetchError("data.provider_fetch_failed", "fixture", retryable=False)
            return fetch(symbols_requested, **kwargs)

        provider.fetch_daily = observe_from_the_network_edge  # type: ignore[method-assign]
        from alphalattice.control.product_host.data_preparation import (
            application as preparation_owner,
        )

        events = Events()  # the preparation's own events, apart from the Task Control rows'
        monkeypatch.setattr(preparation_owner, "EVENTS", events)
        with events.subscribed(("task", str(task.task_id))) as chunks:
            app.execute(task.task_id)
        # Each listing count the data stage keeps (its "0 of N", then each chunk's) is an
        # event a STATUS follow hears, and the follow reads that count back.
        assert chunks.heard == len(progress_writes) >= 2
        assert progress_writes[0] == (0, 0) and progress_writes[-1] == (3, 3)
        assert all(kept == read for kept, read in progress_writes)

        # The initial denominator precedes the first hydration and activity delivery.
        first = seen[("AAA",)]
        assert first["progress"] == {
            "task_id": str(task.task_id),
            "input_hash": task.input.input_hash,
            "stage": "progress",
            "phase": "prepare_data",
            "candidates": 4,
            "raw_ready": 0,
            "quality_eligible": 0,
            "failed": 0,
            "exclusion_counts": {
                "acquisition_failure": 0,
                "history_ineligible": 0,
                "quality_rejection": 0,
            },
            "retry_after_at": None,
            "content_hash": first["progress"]["content_hash"],
        }
        assert first["listing_activity"] == {
            "availability": "NONE",
            "delivery": {
                "attempts": 0,
                "delivered": 0,
                "failures": 0,
                "last_failure": None,
                "last_delivered_at": None,
            },
        }
        # A chunk's listings are staged, qualified and audited together once fetched, so
        # nothing is announced while they are fetched.
        assert seen[("FAIL",)]["listing_activity"]["availability"] == "NONE"
        assert seen[("FAIL",)]["activity_timing"]["last_work_at"] is None
        # The fifth transition delivers activity while the durable chunk count stays zero.
        during = seen[("delivered",)]["listing_activity"]
        work_timing = seen[("delivered",)]["activity_timing"]
        sampled, worked = (
            datetime.fromisoformat(work_timing[key]) for key in ("sampled_at", "last_work_at")
        )
        assert sampled >= worked > OBSERVED_AT
        assert worked == max(datetime.fromisoformat(row["noted_at"]) for row in during["rows"])
        assert during["availability"] == "BOUND"
        assert during["stage"] == "prepare_data"
        assert during["execution_id"] == str(
            session.task_control_registry.task(task.task_id).latest_execution_id
        )
        assert (during["observed"], during["retained"], during["dropped"]) == (5, 5, 0)
        assert during["delivery"]["attempts"] == 1
        assert during["counts"] == {
            "candidates": 4,
            "raw_ready": 3,
            "quality_eligible": 1,
            "feature_ready": 0,
            "failed": 1,
            "exclusion_counts": {
                "acquisition_failure": 1,
                "history_ineligible": 0,
                "quality_rejection": 0,
            },
        }
        assert seen[("delivered",)]["progress"]["raw_ready"] == 0, "the chunk record waits"
        assert all(r["noted_at"] and r["observed_at"] for r in during["rows"])

        # The preview while the stage ran: the universe its sources froze and the listings the
        # store recorded as audited by then (all three of the chunk), said as preliminary.
        during_preview = seen[("preview",)]
        assert (during_preview["status"], during_preview["preliminary"]) == ("PREVIEW", True)
        assert during_preview["universe"]["listings"] == 4
        assert (during_preview["market"]["candidates"], during_preview["market"]["loaded"]) == (
            4,
            3,
        )
        assert during_preview["state"].startswith("3 of 4 listings loaded; preliminary")

        # Completed stage activity remains history, with each transition's origin and cause.
        after = app.readback()
        assert seen[("FAIL",)]["left_out"] is None, "the list is not made yet"
        (said,) = after["left_out"]
        assert (said["symbols"], said["message"]) == (["FAIL"], "data.left_out.not_in_list")
        # The stage's per-chunk progress record carries its measured hydration rate.
        assert rates and rates[-1]["listings"] == 3 and rates[-1]["seconds"] >= 0
        # The preview after the stage: every loaded listing's recent moves; reading it writes
        # nothing of the Task's.
        records = app._path(task.task_id, "progress").parent
        kept = {p: p.read_bytes() for p in records.rglob("*") if p.is_file()}
        preview = app.preview(task.task_id)
        assert {p: p.read_bytes() for p in records.rglob("*") if p.is_file()} == kept
        market = preview["market"]
        assert (market["candidates"], market["loaded"]) == (4, 3)
        assert sorted(row["symbol"] for row in market["listings"]) == ["AAA", "BBB", "CCC"]
        assert all(row["last_close"] > 0 and row["last_session"] for row in market["listings"])
        assert market["breadth"]["listings_with_a_month"] == 3
        # Bound to the onboarding this Task ran: a later maintenance retry of its failed
        # candidate shares its candidate manifest, and the preview still reads its own.
        from alphalattice.foundation.market_data_ops.runtime.universe_onboarding import (
            CurrentUniverseOnboarding,
        )
        from alphalattice.foundation.market_data_ops.sources.universe import (
            bootstrap_from_candidate_manifest_document,
        )
        from tests.researcher_methodology_surface.real_workspace import PROFILE_PATH

        store = market_on_log(session.workspace)
        owned = json.loads(app._path(task.task_id, "onboarding").read_text("utf-8"))
        run = store.current_universe_onboarding_run(owned["onboarding_id"])
        frozen = json.loads(app._path(task.task_id, "freeze_sources").read_text("utf-8"))
        (failed,) = (
            item.listing_id
            for item in store.current_universe_onboarding_listings(run.onboarding_id)
            if item.symbol == "FAIL"
        )
        retry = CurrentUniverseOnboarding(
            store=store,
            bootstrap=bootstrap_from_candidate_manifest_document(frozen["candidate"]),
            profile_path=PROFILE_PATH,
            provider=provider,
            as_of_session=run.as_of_session,
            history_start=run.history_start,
            requested_listing_ids=(failed,),
            retry_of=run.onboarding_id,
        )
        retry.admit(observed_at=observed[0] + timedelta(hours=1))
        later = store.current_universe_onboarding_run(retry.onboarding_id)
        assert later.candidate_manifest_hash == run.candidate_manifest_hash
        assert later.onboarding_id != run.onboarding_id and later.created_at > run.created_at
        market = app.preview(task.task_id)["market"]
        assert (market["candidates"], market["loaded"]) == (4, 3), "the retry's, not its own"
        assert (store.onboarding_preview(retry.onboarding_id) or {}).get("candidates") == 1
        activity = after["listing_activity"]
        assert after["activity_timing"]["last_work_at"] is None
        assert activity["availability"] == "NOT_CURRENT"
        assert (activity["observed"], activity["retained"], activity["dropped"]) == (10, 10, 0)
        rows = activity["rows"]
        # In chunk order: the failure as it happens, then the chunk's acquisitions, quality
        # verdicts and audits.
        assert [(r["symbol"], r["state"], r["origin"]) for r in rows] == [
            ("FAIL", "RAW_FAILED", None),
            ("AAA", "RAW_READY", "ACQUIRED"),
            ("BBB", "RAW_READY", "ACQUIRED"),
            ("CCC", "RAW_READY", "ACQUIRED"),
            ("AAA", "QUALITY_ELIGIBLE", "LOCAL"),
            ("BBB", "QUALITY_ELIGIBLE", "LOCAL"),
            ("CCC", "QUALITY_ELIGIBLE", "LOCAL"),
            ("AAA", "FEATURE_READY", "LOCAL"),
            ("BBB", "FEATURE_READY", "LOCAL"),
            ("CCC", "FEATURE_READY", "LOCAL"),
        ]
        assert rows[1]["raw_through"] is not None and rows[1]["observed_at"].startswith("2026-")
        assert rows[0]["failure_code"] == "data.provider_fetch_failed"
        assert all(len(r["listing_id"]) > 8 for r in rows), "the exact listing, not only a symbol"
        assert (
            activity["age_seconds"]
            == (observed[0] - datetime.fromisoformat(activity["written_at"])).total_seconds()
        )
        # The chunk reconciles all ten rows after the refused telemetry delivery.
        assert (activity["delivery"]["attempts"], activity["delivery"]["delivered"]) == (3, 2)
        assert activity["delivery"]["failures"] == 1
        assert activity["delivery"]["last_failure"]["target"] == "LISTING_ACTIVITY"
        assert activity["delivery"]["last_failure"]["code"] == "catalog.replace_blocked"
        assert activity["counts"] == {
            "candidates": 4,
            "raw_ready": 3,
            "quality_eligible": 3,
            "feature_ready": 3,
            "failed": 1,
            "exclusion_counts": {
                "acquisition_failure": 1,
                "history_ineligible": 0,
                "quality_rejection": 0,
            },
        }

        # A malformed snapshot is a typed invalid read beside the last valid one; the
        # retained rows are not lost to it.
        sidecar_path[0].parent.mkdir(parents=True, exist_ok=True)
        sidecar_path[0].write_bytes(b"{not json")
        unreadable = app.readback()["listing_activity"]
        assert unreadable["availability"] == "UNREADABLE"
        assert unreadable["cause"] == "JSONDecodeError"
        assert len(unreadable["last_valid"]["rows"]) == 10
        json_rows = json.loads(json.dumps(after["listing_activity"]["rows"]))
        assert json_rows == rows
        # The stage itself moved on and stopped at the fixture's own population floor,
        # untouched by the telemetry.
        stopped = session.task_control_registry.task(task.task_id)
        assert (stopped.lifecycle.value, stopped.failure_code) == (
            "BLOCKED",
            "feature.baseline_qualified_population_insufficient",
        )


def test_listing_counts_follow_each_listings_own_transition(tmp_path: Path) -> None:
    """Listing counts follow each listing's own transition."""

    from alphalattice.foundation.market_data_ops.runtime.universe_onboarding import (
        CurrentUniverseOnboardingOutcome,
        CurrentUniverseOnboardingStatus,
        ListingUnitObservation,
    )
    from tests.workspace_maintenance.local_data_provider import recording_provider

    publish_research_workspace_manifest(tmp_path, ResearchWorkspaceManifest.research_only("count"))
    with WorkspaceApplicationSession.acquire(tmp_path) as session:
        app = WorkspacePreparationApplication(
            session,
            clock=lambda: OBSERVED_AT,
            provider=recording_provider(),
            source_loader=_source_loader_for(("AAA", "BBB")),
        )
        task = session.task_control_registry.task(
            app.confirm(app.plan()["plan_hash"], caller="HUMAN").task_id
        )
        execution = task_execution(task, app.compatibility(task), OBSERVED_AT)
        # The store at stage entry: X FEATURE_READY, V QUALITY_ELIGIBLE, W RAW_READY, the
        # retained Y and the fresh Z still PENDING; one more candidate untouched.
        seed = CurrentUniverseOnboardingOutcome(
            onboarding_id="o",
            status=CurrentUniverseOnboardingStatus.RUNNING,
            candidates=6,
            raw_ready=3,
            quality_eligible=2,
            feature_ready=1,
            failed=0,
            exclusion_counts={
                "acquisition_failure": 0,
                "history_ineligible": 0,
                "quality_rejection": 0,
            },
        )
        delivery = app._bound_listing_observer(task, execution, "prepare_data", seed)
        at = datetime.fromisoformat("2026-08-02T06:30:00+00:00")

        def announce(
            symbol: str, state: str, run_start: str, origin: str | None, reasons=()
        ) -> None:
            delivery.observe(
                ListingUnitObservation(
                    listing_id=symbol.lower() + "-listing",
                    symbol=symbol,
                    state=state,
                    observed_at=at,
                    run_start_state=run_start,
                    origin=origin,
                    reasons=reasons,
                    failure_code="data.retained_action_evidence_not_reusable"
                    if state == "AUDIT_FAILED"
                    else None,
                )
            )

        counts = lambda: (  # a compact view of the four moving counts
            delivery.counts["raw_ready"],
            delivery.counts["quality_eligible"],
            delivery.counts["feature_ready"],
            delivery.counts["failed"],
        )
        # The retained Y fails its tail audit before any raw or quality admission: one
        # failure, and X keeps its eligibility (the supervisor's counterexample).
        announce("Y", "AUDIT_FAILED", "PENDING", None)
        assert counts() == (3, 2, 1, 1)
        # Z is acquired, admitted by the quality gate, then fails its audit: the admission
        # it held is given back, its raw bars stay counted.
        announce("Z", "RAW_READY", "PENDING", "ACQUIRED")
        announce("Z", "QUALITY_ELIGIBLE", "PENDING", "LOCAL")
        assert counts() == (4, 3, 1, 1)
        announce("Z", "AUDIT_FAILED", "PENDING", None)
        assert counts() == (4, 2, 1, 2)
        # W retains its seeded raw count; V retains eligibility through Feature admission.
        announce(
            "W", "QUALITY_INELIGIBLE", "RAW_READY", "LOCAL", ("insufficient_research_history",)
        )
        assert counts() == (4, 2, 1, 3)
        assert delivery.counts["exclusion_counts"] == {
            "acquisition_failure": 0,
            "history_ineligible": 1,
            "quality_rejection": 2,
        }
        announce("V", "FEATURE_READY", "QUALITY_ELIGIBLE", "LOCAL")
        assert counts() == (4, 2, 2, 3)
        assert delivery.counts["candidates"] == 6
        # The chunk boundary agrees with the runner's own count of the same units.
        boundary = CurrentUniverseOnboardingOutcome(
            onboarding_id="o",
            status=CurrentUniverseOnboardingStatus.RUNNING,
            candidates=6,
            raw_ready=4,
            quality_eligible=2,
            feature_ready=2,
            failed=3,
            exclusion_counts={
                "acquisition_failure": 0,
                "history_ineligible": 1,
                "quality_rejection": 2,
            },
        )
        delivery.flush(boundary)
        assert app.readback()["listing_activity"]["counts"] == delivery.counts
        assert delivery.delivery["attempts"] == 2  # the sixth unit's delivery, the boundary


def test_listing_delivery_stays_cheap_under_persistent_refusal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Listing delivery stays cheap under persistent refusal."""

    from alphalattice.capabilities.domain_contracts.domain.errors import WorkspaceConflictError
    from alphalattice.control.data_platform.task_telemetry import TaskTelemetry
    from alphalattice.foundation.market_data_ops.runtime.universe_onboarding import (
        CurrentUniverseOnboardingOutcome,
        CurrentUniverseOnboardingStatus,
        ListingUnitObservation,
    )
    from tests.workspace_maintenance.local_data_provider import recording_provider

    publish_research_workspace_manifest(tmp_path, ResearchWorkspaceManifest.research_only("cost"))
    sleeps: list[float] = []
    replaces: list[Path] = []
    refusing = [True]
    real_record = TaskTelemetry.record_json

    def record(path, data):
        if refusing[0] and path.name == "listing-activity.json":
            replaces.append(path)
            raise WorkspaceConflictError("log delivery refused", code="catalog.replace_blocked")
        real_record(path, data)

    monkeypatch.setattr(TaskTelemetry, "record_json", staticmethod(record))
    monkeypatch.setattr(kernel_files, "pause", sleeps.append)
    with WorkspaceApplicationSession.acquire(tmp_path) as session:
        app = WorkspacePreparationApplication(
            session,
            clock=lambda: OBSERVED_AT,
            provider=recording_provider(),
            source_loader=_source_loader_for(("AAA", "BBB")),
        )
        task = session.task_control_registry.task(
            app.confirm(app.plan()["plan_hash"], caller="HUMAN").task_id
        )
        execution = task_execution(task, app.compatibility(task), OBSERVED_AT)
        seed = CurrentUniverseOnboardingOutcome(
            onboarding_id="o",
            status=CurrentUniverseOnboardingStatus.RUNNING,
            candidates=12,
            raw_ready=2,
            quality_eligible=1,
            feature_ready=1,
            failed=0,
        )
        delivery = app._bound_listing_observer(task, execution, "prepare_data", seed)
        assert delivery.counts == {
            "candidates": 12,
            "raw_ready": 2,
            "quality_eligible": 1,
            "feature_ready": 1,
            "failed": 0,
            "exclusion_counts": None,
        }, "seeded from the retained progress, not from zero"
        at = datetime.fromisoformat("2026-08-02T06:30:00+00:00")
        units = [
            ("F001", "RAW_READY", "ACQUIRED"),
            ("F001", "QUALITY_ELIGIBLE", "LOCAL"),
            ("F001", "FEATURE_READY", "LOCAL"),
            ("F002", "RAW_READY", "RETAINED"),
            ("F002", "QUALITY_INELIGIBLE", "LOCAL"),
            ("F003", "RAW_FAILED", None),
            ("F004", "RAW_READY", "ACQUIRED"),
            ("F004", "QUALITY_ELIGIBLE", "LOCAL"),
            ("F004", "AUDIT_FAILED", None),
            ("F005", "RAW_READY", "ACQUIRED"),
        ]
        for symbol, state, origin in units:
            delivery.observe(
                ListingUnitObservation(
                    listing_id=symbol.lower() + "-listing",
                    symbol=symbol,
                    state=state,
                    observed_at=at,
                    run_start_state="PENDING",
                    origin=origin,
                    failure_code="data.x" if state.endswith("FAILED") else None,
                )
            )
        # Both bounded attempts retain observations despite refusing the write.
        assert delivery.delivery["attempts"] == 2
        assert delivery.delivery["failures"] == 2
        assert delivery.delivery["delivered"] == 0
        assert sleeps == [] and len(replaces) == 2
        assert len(delivery.rows) == 10 and delivery.observed == 10
        assert not delivery.path.exists()
        assert delivery.counts == {
            "candidates": 12,
            "raw_ready": 2 + 4,
            "quality_eligible": 1 + 2 - 1,
            "feature_ready": 1 + 1,
            "failed": 0 + 3,
            "exclusion_counts": None,
        }, "raw availability, quality and failures are advanced separately"
        # The successful chunk boundary reconciles retained work with the runner's counts.
        refusing[0] = False
        boundary = CurrentUniverseOnboardingOutcome(
            onboarding_id="o",
            status=CurrentUniverseOnboardingStatus.RUNNING,
            candidates=12,
            raw_ready=6,
            quality_eligible=2,
            feature_ready=2,
            failed=3,
        )
        delivery.flush(boundary)
        assert (delivery.delivery["attempts"], delivery.delivery["delivered"]) == (3, 1)
        activity = app.readback()["listing_activity"]
        assert activity["availability"] == "NOT_CURRENT"  # not this execution's Task run
        assert (activity["observed"], activity["retained"], activity["dropped"]) == (10, 10, 0)
        assert [r["symbol"] for r in activity["rows"]][:3] == ["F001", "F001", "F001"]
        assert activity["counts"] == delivery.counts
        assert all(datetime.fromisoformat(r["noted_at"]) == OBSERVED_AT for r in activity["rows"])
        assert activity["delivery"]["failures"] == 2
        # A boundary with nothing new does not write again; a differing owner count does.
        delivery.flush(boundary)
        assert delivery.delivery["attempts"] == 3
        delivery.flush(dataclasses.replace(boundary, failed=4))
        assert delivery.delivery["attempts"] == 4
        assert app.readback()["listing_activity"]["counts"]["failed"] == 4


@pytest.mark.parametrize(
    "scope",
    ["first-use", "tryout-short", "tryout-hole", "tryout-resume", "tryout-then-first-use"],
)
def test_admitted_recorded_sources_offer_only_the_confirm_under_the_offline_switch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], scope: str
) -> None:
    """Regression: network show and the plan told a lead to restart
    despite admitted recorded sources. State reads retain the switch, and the real plan's
    offered confirmation admits a queued Task without a network request or numerical run."""
    from alphalattice.interface.local_application.cli_contract import offered_requests
    from tests.workspace_maintenance.local_data_provider import recording_provider

    monkeypatch.setenv("ALPHALATTICE_NETWORK_DISABLED", "1")
    if scope != "first-use":
        provider, captures = _prepare_recorded_tryout(tmp_path, monkeypatch, capsys, scope)
        if scope == "tryout-then-first-use":
            _first_use_takes_the_trials_prices(tmp_path, monkeypatch, provider, captures)
        return
    publish_research_workspace_manifest(
        tmp_path, ResearchWorkspaceManifest.research_only("recorded-sources")
    )
    start = LocalPortfolioWebSession.from_workspace(tmp_path, clock=lambda: OBSERVED_AT)
    start.data_provider = recording_provider()
    start.data_source_loader = _source_loader_for(("AAA", "BBB"))
    with start as live:
        reads = [
            _json(live, "/api/workspace/network"),
            _json(
                live,
                "/api/workspace/network",
                method="POST",
                payload={"network_enabled": True},
            ),
        ]
        for state in reads:
            assert state["network_allowed"] is False, state
            assert state["decided_by"] == "OPERATOR_OFFLINE_SWITCH", state
            assert state["detail"] == (
                "ALPHALATTICE_NETWORK_DISABLED=1 keeps this process offline. "
                "Network-dependent steps refuse; steps with already admitted recorded or "
                "captured sources may proceed. Workspace settings cannot lift the switch."
            )
            assert state["next_action"] is None, state
            assert state["next_requests"] == {}, state
        plan = _json(live, "/api/workspace/preparation/plan", method="POST", payload={})
        offered = offered_requests(plan)["confirm"]
        assert offered["operation"] == "WORKSPACE_PREPARE_CONFIRM", offered
        admitted = live.operations.preparation.confirm(
            offered["preparation_plan_hash"], caller="HUMAN"
        )
        task = live.session.task_control_registry.task(admitted.task_id)
        assert task.lifecycle is TaskLifecycle.QUEUED
        assert not (tmp_path / "market-data.duckdb").exists()
    assert plan["confirmation_available"] is True, plan
    assert plan["next_action"] == "WORKSPACE_PREPARE_CONFIRM", plan
    assert {q["operation"] for q in offered_requests(plan).values()} == {
        "WORKSPACE_PREPARE_CONFIRM"
    }
    assert plan["source_access"] == {
        "status": "ADMITTED",
        "authorization_required": False,
        "verified_source_checkpoint_retained": False,
        "network_requests": "UNKNOWN_UNTIL_EXECUTION",
    }


def _index_lists_of(names: tuple[str, ...], monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    """Serve the shipped index lists with `names` in each; the list of the ones asked for."""
    from alphalattice.capabilities.data.universe import (
        FROZEN_UNIVERSE_SOURCES,
        FetchedUniverseSource,
    )
    from alphalattice.foundation.market_data_ops.sources import universe

    captures: list[Any] = []

    def fetch_source(requested):
        """Read the fixture's membership response with its original source columns."""
        assert requested == FROZEN_UNIVERSE_SOURCES[requested.index]
        captures.append(requested.index)
        header = "".join(f"<th>{column}</th>" for column in requested.header_prefix)
        rows = "".join(f"<tr>{f'<td>{name}</td>' * 4}</tr>" for name in names)
        table = f"<table><tr>{header}</tr>{rows}</table>"
        return FetchedUniverseSource(requested, table.encode(), OBSERVED_AT, fixture_digest(table))

    monkeypatch.setattr(universe, "fetch_universe_source", fetch_source)
    return captures


def _prepare_recorded_tryout(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    scope: str,
) -> tuple[Any, list[Any]]:
    """Drive the preparation's data owner with the shipped list and recorded prices: with too many
    stocks too new, with a hole in one's, stopped once and resumed, or whole. Its provider and the
    index lists asked for."""
    from dataclasses import replace
    from datetime import date
    from math import log
    from time import perf_counter

    from alphalattice.control.data_platform.tryout_readiness import left_out_listings
    from alphalattice.control.product_host.composition import entry
    from alphalattice.control.product_host.composition.tryout_ranking import read_trial_momentum
    from alphalattice.control.task_control.runner import StageDisposition
    from alphalattice.foundation.feature_engine.storage.repositories import FeatureStateRepository
    from alphalattice.foundation.market_data_ops.runtime.universe_onboarding import history_floor
    from alphalattice.foundation.market_data_ops.sources.providers import (
        INCOMPLETE,
        ProviderFetchError,
        no_such_symbol,
    )
    from alphalattice.foundation.market_data_ops.sources.tryout import (
        TRYOUT_LISTINGS,
        TRYOUT_SOURCE,
        TRYOUT_WINDOW,
        discover_tryout_candidates,
    )
    from alphalattice.investment.portfolio_strategy_lab.application.tryout import (
        tryout_ranking_declaration,
    )
    from tests.workspace_maintenance.local_data_provider import trial_provider

    names = tuple(row.symbol for row in TRYOUT_LISTINGS)
    recent = "SPCX"  # its shares have traded for weeks, too few to rank
    captures = _index_lists_of(names, monkeypatch)
    start = OBSERVED_AT.date() - TRYOUT_WINDOW - timedelta(days=30)
    if scope == "tryout-then-first-use":  # which reads the years before the trial's too
        start = history_floor(OBSERVED_AT.date()) - timedelta(days=7)
    provider = trial_provider(now=OBSERVED_AT, start=start)
    original = provider.fetch_daily
    short, hole, interrupted = (
        scope == name for name in ("tryout-short", "tryout-hole", "tryout-resume")
    )
    affected, gone, behind = "MSFT", "WBD", "WMT"  # the second left the market, the third lags
    late = {recent, *names[:20]} if short else {recent}  # one stock under the floor of 80
    cut = no_such_symbol(gone) if interrupted else None  # its source's word, or a cut answer
    if short or hole:
        cut = ProviderFetchError(
            "data.empty_payload", "Recorded cut answer", retryable=False, answer=INCOMPLETE
        )

    def fetch_prices(symbols, *, start, end):
        """Fail one unfinished request, or leave a hole in it; the late listings begin late."""
        if symbols == (affected,):
            if interrupted:
                raise ProviderFetchError(
                    "data.provider_fetch_failed", "Recorded interruption", retryable=False
                )
            if hole:
                rows = original(symbols, start=start, end=end)[affected]
                return {affected: (*rows[:100], *rows[140:])}
        if cut is not None and symbols == (gone,):
            raise cut
        if late.issuperset(symbols):
            start = max(start, end - timedelta(days=60))
        if hole and symbols == (behind,):
            end -= timedelta(days=7)
        return original(symbols, start=start, end=end)

    monkeypatch.setattr(provider, "fetch_daily", fetch_prices)
    monkeypatch.chdir(tmp_path)
    workspace = tmp_path / "workspaces" / "tryout-1"
    publish_research_workspace_manifest(
        workspace, ResearchWorkspaceManifest.research_only("tryout-data", purpose="TRYOUT")
    )
    host = LocalPortfolioWebSession.from_workspace(workspace, clock=lambda: OBSERVED_AT)
    host.data_provider = provider
    host.data_source_loader = discover_tryout_candidates
    profile = "us-current-index-research"

    def command(*, outcome="OK"):
        """Read the real trial command's Goal and preparation outcome."""
        from alphalattice.interface.local_application.cli_contract import EXIT_CODES

        code = entry.main(["--view", "full", "--workspace", str(workspace), "tryout", "run"])
        envelope = json.loads(capsys.readouterr().out)
        assert code == EXIT_CODES[outcome], envelope
        assert envelope["outcome"] == outcome
        return envelope["data"]

    with host as live:
        app = live.operations.preparation
        store = MarketDataRepository(workspace)
        opened = command()
        plan = opened["preparation"]
        assert plan["sources"] == [TRYOUT_SOURCE]
        assert plan["initial_history_years"] == 1
        assert captures == [] and provider.calls == [] and app.tasks() == ()
        confirm = opened["next_requests"]["confirm"]
        assert confirm["operation"] == "WORKSPACE_PREPARE_CONFIRM"
        admitted = app.confirm(confirm["preparation_plan_hash"], caller="HUMAN")
        execute = app.execute_stage
        data_attempts: list[tuple[StageDisposition, float, int]] = []

        def measure(**args):
            """Run each real stage, noting what the data stage read and how long it took."""
            stage = args["work_item"].stage_id
            began = perf_counter()
            result = execute(**args)
            if stage == "prepare_data":
                data_attempts.append(
                    (result.disposition, perf_counter() - began, len(provider.calls))
                )
            return result

        monkeypatch.setattr(app, "execute_stage", measure)

        def run_data(task_id):
            """Run the stored Task to where it stops."""
            record = live.session.task_control_registry.task(task_id)
            live.session.execute_admitted(record, app, app.clock)

        run_data(admitted.task_id)
        stopped = app.readback(admitted.task_id)
        if short:  # eighty with the one whose answer was cut: it is asked for again
            assert stopped["failure_code"] == "tryout.fetch_incomplete", stopped
            cut, late = None, {*late, gone}
            retry = app.confirm(confirm["preparation_plan_hash"], caller="HUMAN")
            run_data(retry.task_id)
            stopped = app.readback(retry.task_id)
            assert stopped["failure_code"] == "tryout.insufficient_listings", stopped
            assert stopped["progress"]["quality_eligible"] == 79
            refused = command(outcome="REFUSED")
            assert refused["goal_id"] == opened["goal_id"]
            assert refused["failure_code"] == stopped["failure_code"]
            assert refused["next_action"] == refused["preparation"]["next_action"]
            assert (
                store.current_quality_filtered_research_manifest(market_profile_id=profile) is None
            )
            return provider, captures
        if not interrupted:
            assert stopped["status"] == "SUCCEEDED", stopped
            if hole:  # the rest is ranked without the ones that have no whole prices
                prepared = store.current_quality_filtered_research_manifest(
                    market_profile_id=profile
                )
                left = {recent, affected, gone}
                assert set(left_out_listings(store, profile, prepared)) == left
                assert set(command()["tryout_ranking"]["unranked"]) == {*left, behind}
            return provider, captures
        assert stopped["failure_code"] == "tryout.fetch_incomplete", stopped
        assert 0 < stopped["progress"]["quality_eligible"] < len(names)
        reads_before = len(provider.calls)
        already_fetched = {call[0] for call in provider.calls}
        interrupted = False
        resumed = command()
        assert resumed["goal_id"] == opened["goal_id"]
        assert resumed["preparation"]["task_id"] == str(admitted.task_id)
        assert resumed["next_requests"]["resume"] == confirm
        assert len(provider.calls) == reads_before
        retry = app.confirm(confirm["preparation_plan_hash"], caller="HUMAN")
        assert retry.task_id == admitted.task_id
        run_data(retry.task_id)
        interrupted_data, resumed_data = data_attempts
        disposition, resumed_seconds, resume_end = resumed_data
        assert disposition is StageDisposition.READY, app.readback(retry.task_id)
        assert not already_fetched.intersection(
            call[0] for call in provider.calls[reads_before:resume_end]
        )
        assert captures == []
        prepared = store.current_quality_filtered_research_manifest(market_profile_id=profile)
        assert prepared is not None
        assert {item.symbol for item in prepared.listings} == set(names) - {recent, gone}
        assert prepared.universe_components == ("NASDAQ100",)
        assert set(left_out_listings(store, profile, prepared)) == {recent, gone}
        assert app.readback(retry.task_id)["status"] == "SUCCEEDED"
        end = date.fromisoformat(plan["target_session"])
        with monkeypatch.context() as published:  # another workspace prepared a later day since
            later = (end - TRYOUT_WINDOW, end + timedelta(days=1))
            published.setattr(MarketDataRepository, "manifest_raw_range", lambda *_, **__: later)
            ranking = command()["tryout_ranking"]
        assert ranking["unranked"] == [recent, gone] and ranking["feature_id"] == "mom_252_21"
        assert ranking["formation_date"] == plan["target_session"]
        shown = {row["symbol"]: row["momentum"] for row in ranking["ranking"]}
        for name in shown:  # twelve months to a month ago, from the provider's own closes
            points = provider.fetch_adjusted_close_history(
                listing_id=name, provider_symbol=name, start=end - TRYOUT_WINDOW, end=end
            )
            closes = [point.adjusted_close for point in points]
            assert shown[name] == pytest.approx(log(closes[-22] / closes[-253]))
        assert set(shown) == set(names) - {recent, gone}
        assert list(shown.values()) == sorted(shown.values(), reverse=True)
        rule, read = tryout_ranking_declaration(), FeatureStateRepository
        inputs = {
            row["listing_id"]: {key: row[key] for key in ("raw_input_hash", "action_set_hash")}
            for row in ranking["ranking"]
        }
        with monkeypatch.context() as restated:  # one stock's rows, restated by the provider
            sources = read(workspace).feature_source_inputs_by_listing(
                {item.listing_id: (prepared, end - TRYOUT_WINDOW) for item in prepared.listings},
                through=end,
            )
            sources[min(sources)] = replace(sources[min(sources)], raw_hash=fixture_digest("new"))
            restated.setattr(read, "feature_source_inputs_by_listing", lambda *_, **__: sources)
            _, changed = read_trial_momentum(workspace, rule, prepared, formation=end)
        assert [key for key in inputs if changed[key] != inputs[key]] == [min(sources)]
        print(
            f"Recorded {len(names)}-name prepare_data: {interrupted_data[1]:.3f}s before "
            "interruption, "
            f"{resumed_seconds:.3f}s on resume"
        )
    return provider, captures


def _first_use_takes_the_trials_prices(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, provider: Any, captures: list[Any]
) -> None:
    """A first use after a trial reads the index lists and downloads only the years before the
    trial's: the rest is this computer's already."""
    from dataclasses import replace
    from datetime import date

    from alphalattice.capabilities.data.universe import FROZEN_UNIVERSE_SOURCES
    from alphalattice.control.data_platform.readiness import (
        WorkspaceConsentAction,
        WorkspaceReadinessConsent,
    )
    from alphalattice.foundation.market_data_ops.runtime.universe_onboarding import history_floor
    from alphalattice.foundation.market_data_ops.sources import universe
    from alphalattice.foundation.market_data_ops.sources.providers import HydrationEvidence
    from alphalattice.foundation.market_data_ops.sources.tryout import TRYOUT_WINDOW

    floor = OBSERVED_AT.date() - TRYOUT_WINDOW
    first_use_floor = history_floor(OBSERVED_AT.date())
    hydration_reads = []

    def hydrate(*, listing_id, provider_symbol, start, end):
        """Serve and record the raw hydration request separately from the provider audit."""
        hydration_reads.append((provider_symbol, start, end))
        arguments = {
            "listing_id": listing_id,
            "provider_symbol": provider_symbol,
            "start": start,
            "end": end,
        }
        return HydrationEvidence(
            daily_rows=tuple(
                provider.fetch_daily((provider_symbol,), start=start, end=end)[provider_symbol]
            ),
            actions=tuple(provider.fetch_action_history(**arguments)),
            adjusted_closes=tuple(provider.fetch_adjusted_close_history(**arguments)),
        )

    first = tmp_path / "first-use"
    publish_research_workspace_manifest(first, ResearchWorkspaceManifest.research_only("first-use"))
    adjusted_history = provider.fetch_adjusted_close_history
    audit_reads = []

    def revised_audit(*, listing_id, provider_symbol, start, end):
        """Give the later observation a revised adjustment basis for the shared interval."""
        audit_reads.append((provider_symbol, start, end))
        points = adjusted_history(
            listing_id=listing_id, provider_symbol=provider_symbol, start=start, end=end
        )
        return tuple(
            replace(point, adjusted_close=point.adjusted_close * 0.999999) for point in points
        )

    monkeypatch.setattr(provider, "fetch_adjusted_close_history", revised_audit)
    monkeypatch.setattr(provider, "fetch_hydration", hydrate, raising=False)
    first_host = LocalPortfolioWebSession.from_workspace(first, clock=lambda: OBSERVED_AT)
    first_host.data_provider = provider
    first_host.data_source_loader = universe.discover_current_universe_candidates
    with first_host as live:
        application = live.operations.preparation
        target = date.fromisoformat(application.plan()["target_session"])
        market = market_on_log(first)
        gate = application._gate()
        assert market.readiness.load(gate.market_profile_id) is None
        union = gate.start_approved_onboarding(
            WorkspaceReadinessConsent(
                consent_id=uuid4(),
                market_profile_id=gate.market_profile_id,
                action=WorkspaceConsentAction.INITIALIZE,
                approved_at=OBSERVED_AT,
            ),
            target_session=target,
        )
        assert union.bootstrap.standard == universe.ORIGINAL_RESEARCH_WHITELIST_STANDARD
        assert captures == list(FROZEN_UNIVERSE_SOURCES)
        shared = union.runner.provider.shared  # it reads this computer's prices first
        listings = union.runner.acquisition_manifest.listings
        reused = {row.symbol for row in listings if row.listing_id in shared}
        assert {"AAPL", "WMT"} <= reused and "XEL" not in reused  # never the trial's whole list
        provider.calls.clear()
        progress = union.runner.run(observed_at=OBSERVED_AT, work_budget=1)
        assert progress.feature_ready == 1
        assert hydration_reads and all(end < floor for _, _, end in hydration_reads)

        assert any(start <= first_use_floor < floor <= end for _, start, end in audit_reads)


@pytest.mark.proves("product_host.a_preparation_reusing_local_data_shows_no_preliminary_view")
@pytest.mark.private_data
def test_a_preparation_reusing_qualified_local_data_has_no_preliminary_view(tmp_path: Path):
    """A preparation over the workspace's qualified local data loads no listings, so its preview
    answers that none exists, naming the source mode, never a universe it did not freeze."""
    root = build_real_risk_workspace(tmp_path).workspace
    publish_research_workspace_manifest(root, ResearchWorkspaceManifest.research_only("reused"))
    bind_existing_data_workspace(root)
    with (
        workspace_recorded("reused", root),
        WorkspaceApplicationSession.acquire(root) as session,
    ):
        app = WorkspacePreparationApplication(session, clock=lambda: OBSERVED_AT)
        task = app.confirm(app.plan()["plan_hash"], caller="HUMAN")
        verify = app.verify_stage

        def stop_after_the_sources(**kwargs):
            # The view is the sources' to decide; the later stages are not this test's.
            value = verify(**kwargs)
            if kwargs["work_item"].stage_id == "freeze_sources":
                raise ConnectionError("simulated interruption after the sources froze")
            return value

        app.verify_stage = stop_after_the_sources
        with pytest.raises(ConnectionError, match="after the sources froze"):
            app.execute(task.task_id)
        preview = app.preview(task.task_id)
    assert (preview["status"], preview["source_mode"]) == (
        "PREVIEW_UNAVAILABLE",
        "REUSED_QUALIFIED_LOCAL_DATA",
    ), preview
    assert "universe" not in preview and "market" not in preview


def test_missing_source_authority_refuses_before_task_or_market_database(tmp_path: Path):
    """Without source authority the plan offers no confirm and the confirm is refused; a
    permission that ends after the sources are captured is refused by name by the data stage,
    before any market database exists."""
    from tests.workspace_maintenance.local_data_provider import recording_provider

    publish_research_workspace_manifest(
        tmp_path, ResearchWorkspaceManifest.research_only("offline")
    )
    with WorkspaceApplicationSession.acquire(tmp_path) as session:
        app = WorkspacePreparationApplication(session, clock=lambda: OBSERVED_AT)
        plan = app.plan()
        assert plan["confirmation_available"] is False
        assert plan["source_access_failure"] == "workspace_preparation.source_access_not_admitted"
        # Only a refusal carries the network's own way on, with the workspace to restart.
        assert plan["source_access"]["network_access"]["network_allowed"] is False
        assert plan["source_access"]["workspace_path"] == str(tmp_path)
        assert "existing_inputs" not in app.last_plan.model_dump(mode="json")
        with pytest.raises(ValueError, match="source_access_not_admitted"):
            app.confirm(plan["plan_hash"], caller="HUMAN")
        assert not session.task_control_registry.tasks()
        assert not (tmp_path / "market-data.duckdb").exists()
        loader = _source_loader_for(("AAA", "BBB"))

        def captured_then_expired(**kwargs):
            sources = loader(**kwargs)
            app.provider = None  # the permission ends once the sources are captured
            return sources

        app.provider, app.source_loader = recording_provider(), captured_then_expired
        task = app.confirm(app.plan()["plan_hash"], caller="HUMAN")
        app.execute(task.task_id)
        record = session.task_control_registry.task(task.task_id)
        assert (record.lifecycle.value, record.failure_code) == (
            "BLOCKED",
            "workspace_preparation.source_access_not_admitted",
        )
        assert not (tmp_path / "market-data.duckdb").exists()


def test_a_preview_past_its_hour_is_refused_by_the_host_that_planned_it(tmp_path: Path):
    """A preview past its hour is refused by the host that planned it."""

    publish_research_workspace_manifest(
        tmp_path, ResearchWorkspaceManifest.research_only("offline")
    )
    clock = [OBSERVED_AT]
    with WorkspaceApplicationSession.acquire(tmp_path) as session:
        app = WorkspacePreparationApplication(session, clock=lambda: clock[0])
        plan_hash = app.plan()["plan_hash"]
        with pytest.raises(ValueError, match="source_access_not_admitted"):
            app.confirm(plan_hash, caller="HUMAN")
        clock[0] = OBSERVED_AT + timedelta(minutes=61)
        assert app.last_plan is not None and app.last_plan.plan_hash == plan_hash
        restarted = WorkspacePreparationApplication(session, clock=lambda: clock[0])
        for host in (app, restarted):
            with pytest.raises(ValueError, match="preview_required"):
                host.confirm(plan_hash, caller="HUMAN")
        assert not session.task_control_registry.tasks()


def test_a_preview_past_its_hour_offers_the_preparation_again(tmp_path: Path):
    """regression (the sweep of S1): a confirm past the preview's hour was refused
    `workspace_preparation.preview_required` with its words and no request; it offers planning
    the preparation again."""

    clock = [OBSERVED_AT]
    with LocalPortfolioWebSession.from_workspace(tmp_path, clock=lambda: clock[0]) as live:
        plan = _json(live, "/api/workspace/preparation/plan", method="POST", payload={})
        clock[0] = OBSERVED_AT + timedelta(minutes=61)
        refused = _json(
            live,
            "/api/workspace/preparation/confirm",
            method="POST",
            payload={"preparation_plan_hash": plan["plan_hash"]},
        )
        assert refused["failure_code"] == "workspace_preparation.preview_required", refused
        assert refused["next_requests"] == {"replan": {"operation": "WORKSPACE_PREPARE_PLAN"}}
        assert not live.session.task_control_registry.tasks()


def test_a_preparation_answer_names_its_own_plan_whatever_its_owner_holds_last(
    tmp_path: Path, monkeypatch
):
    """A preparation answer names its own plan whatever its owner holds last."""

    publish_research_workspace_manifest(
        tmp_path, ResearchWorkspaceManifest.research_only("offline")
    )
    with WorkspaceApplicationSession.acquire(tmp_path) as session:
        app = WorkspacePreparationApplication(session, clock=lambda: OBSERVED_AT)
        kept = []
        remember = app._previews.remember
        other = SimpleNamespace(
            plan_hash="f" * 64,
            target_session=OBSERVED_AT.date(),
            existing_inputs=None,
            predecessor_task_id=None,
        )

        def concurrent(plan):
            kept.append(plan.plan_hash)
            entry = remember(plan)
            app.last_plan = other  # another request's plan, arriving in between
            return entry

        monkeypatch.setattr(app._previews, "remember", concurrent)
        answer = app.plan()
        assert answer["plan_hash"] == kept[0] != other.plan_hash
        assert "f" * 64 not in json.dumps(answer, default=str)


@pytest.mark.parametrize("injected", (False, True))
def test_empty_start_and_actor_boundary_without_strategy_or_data_authority(
    tmp_path: Path, injected, monkeypatch
):
    from unittest.mock import Mock

    from alphalattice.evidence.alternative_evidence.sources.admission import admit_official_source
    from tests.alternative_evidence_desk.sec_fixture_transport import SecFixtureTransport

    source = admit_official_source(
        network_consent=True,
        transport=SecFixtureTransport() if injected else None,
        workspace_root=tmp_path,
        now=OBSERVED_AT,
    )
    with pytest.raises(ValueError, match="operation_hash_invalid"):
        PortfolioResearchOperationRequest(
            operation="STORAGE_CONFIRM", storage_plan_hash="../outside"
        )
    (tmp_path / "out" / "nested").mkdir(parents=True)
    with LocalPortfolioWebSession.from_workspace(
        tmp_path, clock=lambda: OBSERVED_AT, official_source=source
    ) as live:
        assert live.operations.official_source is source
        assert live.operations.evidence_install.official_source is source
        with monkeypatch.context() as missing:
            missing.setattr(
                "alphalattice.control.product_host.composition.evidence_authority_setup.run_setup",
                Mock(side_effect=FileNotFoundError("risk.json")),
            )
            refusal = live.operations.execute(
                PortfolioResearchOperationRequest(
                    operation="EVIDENCE_INSTALL",
                    evidence_setup="--acquire-sec --entities AAPL --preflight",
                ),
                caller="HUMAN",
            )
            assert refusal["status"] == "REFUSED" and refusal["failure_code"]
        projection = _json(live, "/api/session")
        assert projection["strategy"] is None and projection["installed_strategies"] == []
        assert not live.operations.installed()
        assert live.review is not None and not live.review.has_evidence_authority
        readback = _json(live, "/api/workspace/preparation")
        assert readback["status"] == "INITIALIZATION_REQUIRED"
        assert readback["progress"] is None and readback["work_progress"] is None
        # The entry page learns this with the session: the same readback, one request.
        assert _json(live, "/api/session?context=1")["research_context"]["preparation"] == readback
        assert _json(live, "/api/workspace/storage")["managed_bytes"] == 0
        assert _json(live, "/api/experiments/controls")["status"] == "RESEARCH_INPUT_NOT_ADMITTED"
        plan = _json(live, "/api/workspace/preparation/plan", method="POST", payload={})
        confirmation = {"preparation_plan_hash": plan["plan_hash"]}
        bridge = InstalledAgent(live.operations)
        ask = PortfolioResearchAgentRequest(operation="WORKSPACE_PREPARE_CONFIRM", **confirmation)
        refused = json.loads(bridge.invoke(ask))
        assert "human_confirmation_required" in str(refused)
        assert (
            _json(
                live,
                "/api/workspace/preparation/confirm",
                method="POST",
                payload=confirmation,
            )["failure_code"]
            == "workspace_preparation.source_access_not_admitted"
        )
        assert (
            _json(live, "/api/results")["failure_code"]
            == "research_workspace.strategy_not_installed"
        )
        daily = _json(live, "/api/research-update/automation")
        assert (daily["status"], daily["runs_forward"]) == ("DISABLED", []), "off, not refused"
        assert not live.session.task_control_registry.tasks()
        assert not (tmp_path / "market-data.duckdb").exists()
        manifest_bytes = (tmp_path / "research-workspace.json").read_bytes()
    with LocalPortfolioWebSession.from_workspace(tmp_path, clock=lambda: OBSERVED_AT) as reopened:
        assert _json(reopened, "/api/session")["workspace_id"] == projection["workspace_id"]
    assert (tmp_path / "research-workspace.json").read_bytes() == manifest_bytes
    # Unknown contents cannot be adopted as empty.
    unknown = tmp_path / "unknown"
    (unknown / "out").mkdir(parents=True)
    (unknown / ("out/.alphalattice-writer.lock" if injected else "market-data.duckdb")).write_bytes(
        b"not a database"
    )
    with pytest.raises(ValueError, match="nonempty_manifest_absent"):
        LocalPortfolioWebSession.from_workspace(unknown)


@pytest.mark.private_data
def test_explicit_qualified_data_binding_creates_its_manifest_without_manual_json(tmp_path):
    from alphalattice.control.product_host.maintenance.data_update import (
        bind_existing_data_workspace,
        inspect_existing_data_workspace,
    )
    from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
    from alphalattice.kernel import storage
    from tests.researcher_methodology_surface.real_workspace import build_real_risk_workspace
    from tests.workspace_readiness.storage_support import future_sample

    data = build_real_risk_workspace(
        tmp_path / "known-data", symbols=tuple(f"F{i:03d}" for i in range(120))
    )
    root = data.workspace
    assert not (root / "research-workspace.json").exists()
    database = (root / "market-data.duckdb").read_bytes()
    inspection = inspect_existing_data_workspace(root)
    assert inspection["status"] == "QUALIFIED_LOCAL_INPUTS"
    assert "next_action" not in inspection  # what succeeded gives no order
    assert not (root / "research-workspace.json").exists()
    assert (root / "market-data.duckdb").read_bytes() == database
    manifest = bind_existing_data_workspace(root)
    assert manifest.strategy_installation == "NOT_INSTALLED"
    assert manifest.data_update is not None and not manifest.experiment_inputs
    assert (root / "market-data.duckdb").read_bytes() == database
    assert bind_existing_data_workspace(root) == manifest
    # A bound folder this data root has not served owes its first start's upgrade, which the
    # person acknowledges before the Host composes; this is that acknowledged start.
    upgraded(root)

    class NoSources:
        def __getattribute__(self, name):
            raise AssertionError(f"qualified local preparation accessed sources: {name}")

    def held_bytes() -> bytes:
        # The live Host holds the file, and Windows refuses a bare read of it: a byte reader
        # names the file to its owner first, as every reader outside the engine does.
        with storage.outside(root / "market-data.duckdb"):
            return (root / "market-data.duckdb").read_bytes()

    start = LocalPortfolioWebSession.from_workspace(root, clock=lambda: OBSERVED_AT)
    start.data_provider = NoSources()
    with start as live:
        before_read = held_bytes()
        too_late = live.operations.preparation.plan(
            requested_formation_session=datetime.fromisoformat(
                inspection["inputs"]["panel_through"]
            ).date()
            - timedelta(days=1),
        )
        assert too_late["failure_code"] == "workspace_preparation.local_inputs_after_requested_date"
        assert held_bytes() == before_read
        assert not live.session.task_control_registry.tasks()
        through = datetime.fromisoformat(inspection["inputs"]["panel_through"]).date()
        late = through + timedelta(days=7)
        market = MarketDataRepository(root)
        assert market.manifest_raw_range(data.manifest) == market.market_reference_raw_range("SPY")
        listing_id = data.manifest.listings[0].listing_id
        for table, field, served in (
            ("raw_daily_bar_current", "data_through", market.raw_bar_sessions),
            (
                "provider_adjusted_close_current",
                "adjusted_through",
                lambda listing, *, through: tuple(
                    row.session_date
                    for row in market.provider_adjusted_closes(listing, through=through)
                ),
            ),
        ):
            with future_sample(market, live.session.mutation_gate, table, listing_id, late):
                # The later row is world's, where the Host serves it, not only the stage's buffer.
                assert late in served(listing_id, through=late)
                mutated = held_bytes()
                refused = live.operations.preparation.plan(requested_formation_session=through)
                assert refused["source_inputs"][field] == str(through)
                assert refused["source_through"] == str(late)
                assert (
                    refused["failure_code"]
                    == "workspace_preparation.local_inputs_after_requested_date"
                )
                assert not live.session.task_control_registry.tasks()
                assert held_bytes() == mutated
        perform = live.operations.preparation._perform

        def interrupt_before_publication(task, plan, stage, execution):
            if stage == "publish_inputs":
                raise ValueError("test_retry_existing_local_preparation")
            return perform(task, plan, stage, execution)

        live.operations.preparation._perform = interrupt_before_publication
        plan = _json(live, "/api/workspace/preparation/plan", method="POST", payload={})
        assert plan["source_mode"] == "REUSE_QUALIFIED_LOCAL_DATA_NO_DOWNLOAD", plan
        assert plan["confirmation_available"] is True
        sent = _json(
            live,
            "/api/workspace/preparation/confirm",
            method="POST",
            payload={
                "preparation_plan_hash": plan["plan_hash"],
            },
        )
        live.dispatcher.drain_for_tests(timeout=240)
        task = _json(live, "/api/status?task_id=" + sent["task_id"])
        assert task["lifecycle"] == "BLOCKED", task["latest_failure_code"]
        live.operations.preparation._perform = perform
        retried = _json(
            live,
            "/api/workspace/preparation/confirm",
            method="POST",
            payload={
                "preparation_plan_hash": plan["plan_hash"],
            },
        )
        assert retried["task_id"] == sent["task_id"]
        live.dispatcher.drain_for_tests(timeout=240)
        task = _json(live, "/api/status?task_id=" + sent["task_id"])
        assert task["lifecycle"] == "SUCCEEDED", task["latest_failure_code"]
        assert _json(live, "/api/experiments/controls")["status"] == "READY"
        assert (
            _json(live, "/api/workspace/preparation/plan", method="POST", payload={})["status"]
            == "ALREADY_PREPARED"
        )
    unknown = tmp_path / "unknown-data"
    unknown.mkdir()
    (unknown / "notes.txt").write_text("keep", encoding="utf-8")
    with pytest.raises(ValueError, match="existing_data_required"):
        bind_existing_data_workspace(unknown)
    assert not (unknown / "research-workspace.json").exists()


@pytest.mark.parametrize("source_kind", ["absent", "legacy", "corrupt"])
def test_source_inspection_is_read_only_and_explains_missing_qualification(
    tmp_path, monkeypatch, source_kind
):
    from alphalattice.control.product_host.maintenance.data_update import (
        inspect_existing_data_workspace,
    )
    from alphalattice.control.workspace_runtime.database import WorkspaceDatabase
    from alphalattice.control.workspace_runtime.writer_lease import WorkspaceWriterLease

    root = tmp_path / "source"
    if source_kind != "absent":
        root.mkdir()
        if source_kind == "legacy":
            with WorkspaceDatabase(root).connect(read_only=False) as connection:
                connection.execute("CREATE TABLE old_bars (session_date DATE)")
        else:
            (root / "market-data.duckdb").write_bytes(b"not a database")
    before = {p.name: p.read_bytes() for p in root.glob("*") if p.is_file()}
    monkeypatch.setattr(
        WorkspaceWriterLease, "acquire", lambda *_: pytest.fail("inspection took a writer lease")
    )
    result = inspect_existing_data_workspace(root)
    assert result["status"] == "NOT_QUALIFIED"
    assert (
        result["failure_code"]
        == {
            "absent": "workspace_data_update.existing_data_required",
            "legacy": "workspace_data_update.initialization_required",
            "corrupt": "workspace_data_update.source_unreadable",
        }[source_kind]
    )
    assert result["message"] and result["next_action"]
    assert {p.name: p.read_bytes() for p in root.glob("*") if p.is_file()} == before
    if source_kind == "absent":
        assert not root.exists()


def test_cancel_requested_during_hydration_is_honoured_at_the_chunk_boundary(tmp_path, monkeypatch):
    """Cancel requested during hydration is honoured at the chunk boundary; the data stage's
    hydration runs inside one market data update, which the Host admits once when it ends."""
    from contextlib import contextmanager

    from alphalattice.control.workspace_runtime.database import live_workspace_connections
    from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
    from tests.workspace_maintenance.local_data_provider import recording_provider

    publish_research_workspace_manifest(tmp_path, ResearchWorkspaceManifest.research_only("cancel"))
    provider = recording_provider()
    market = MarketDataRepository(tmp_path)
    writing, updates = MarketDataRepository.writing, []

    @contextmanager
    def counted(repository):
        with writing(repository) as mark:
            updates.append(repository.path)
            try:
                yield mark
            finally:
                updates.pop()

    monkeypatch.setattr(MarketDataRepository, "writing", counted)
    with (
        workspace_recorded("cancel", tmp_path),
        WorkspaceApplicationSession.acquire(tmp_path) as session,
    ):
        app = WorkspacePreparationApplication(
            session,
            clock=lambda: OBSERVED_AT,
            provider=provider,
            source_loader=_source_loader_for(("AAA", "BBB")),
        )
        task = app.confirm(app.plan()["plan_hash"], caller="HUMAN")
        accepted: list[str] = []
        fetch = provider.fetch_daily

        def cancel_while_fetching(symbols, **kwargs):
            # The runner is at its network edge; the request lands on Task
            # Control's store and is accepted before the fetch returns.
            if not accepted:
                accepted.append(bool(updates))  # the fetch runs inside the stage's update
                current = session.task_control_registry.task(task.task_id)
                session.task_control_registry.request_cancel(
                    task_id=task.task_id,
                    expected_task_hash=current.record_hash,
                    observed_at=app.clock(),
                )
                accepted.append(session.task_control_registry.task(task.task_id).lifecycle.value)
            return fetch(symbols, **kwargs)

        provider.fetch_daily = cancel_while_fetching  # type: ignore[method-assign]
        app.execute(task.task_id)
        assert accepted == [True, "CANCEL_REQUESTED"]
        assert session.task_control_registry.task(task.task_id).lifecycle.value == "CANCELLED"
        # Honoured at the chunk boundary: the chunk's units are persisted and kept.
        disclosure = market.latest_current_universe_onboarding_disclosure(
            market_profile_id="us-current-index-research"
        )
        assert disclosure is not None
        assert disclosure["state_counts"] == {"FEATURE_READY": 2}
        hydrated = len(provider.calls)
        assert {call[0] for call in provider.calls} == {("AAA",), ("BBB",)}

        retry = WorkspacePreparationApplication(
            session,
            clock=lambda: OBSERVED_AT + timedelta(days=2),
            provider=provider,
            source_loader=lambda **_kwargs: (_ for _ in ()).throw(
                AssertionError("retry must use its original captured membership")
            ),
        )
        proposed = retry.plan()
        assert proposed["resume_from_cancelled_task"] == str(task.task_id)
        resumed = retry.confirm(proposed["plan_hash"], caller="HUMAN")
        retry.execute(resumed.task_id)
        # The retry's data stage completed from the persisted units -- nothing
        # was hydrated again -- and the Task moved on to the Feature stage,
        # where this two-name fixture stops at its own population floor; that
        # stop is the fixture's size, not the cancellation's.
        assert not [call for call in provider.calls[hydrated:] if call[0] != ("SPY",)]
        assert provider.calls[hydrated:]  # the Feature stage's market reference, its own fetch
        progress = retry._load(resumed.task_id, "progress")
        assert progress is not None and progress["phase"] == "prepare_features"
        after = session.task_control_registry.task(resumed.task_id)
        assert (after.lifecycle.value, after.failure_code) == (
            "BLOCKED",
            "feature.baseline_qualified_population_insufficient",
        )
        # The readback tells one Task's story: asked for A it stays A (cancelled, A's own
        # progress record, no input of its own), unasked it discovers the latest (B), and a
        # Task that does not exist or is not a preparation is a typed refusal that names
        # the latest without becoming it.

        from alphalattice.control.task_control.contracts import (
            ResearchGoal,
            ResearchPlan,
            TaskInputEnvelope,
            WorkItemDefinition,
        )

        selected = retry.readback(task.task_id)
        assert (selected["task_id"], selected["status"], selected["selected"]) == (
            str(task.task_id),
            "CANCELLED",
            True,
        )
        assert selected["latest_task_id"] == str(resumed.task_id)
        assert selected["progress"]["phase"] == "prepare_data"
        assert selected["inputs"] == [] and selected["published_binding_hash"] is None
        discovered = retry.readback()
        assert (discovered["task_id"], discovered["selected"]) == (str(resumed.task_id), False)
        missing = retry.readback(uuid4())
        assert (missing["status"], missing["failure_code"], missing["latest_task_id"]) == (
            "REFUSED",
            "workspace_preparation.task_not_found",
            str(resumed.task_id),
        )
        envelope = TaskInputEnvelope.create(
            task_kind="qa_other_kind", input_schema_id="qa-other-input", payload={"qa": 1}
        )
        goal = ResearchGoal.create(
            goal_kind="QA_OTHER",
            input_hash=envelope.input_hash,
            deliverable_kind="Nothing",
            summary="A Task of another kind, admitted for the refusal only.",
        )
        foreign = session.task_control_registry.admit(
            input_envelope=envelope,
            goal=goal,
            plan=ResearchPlan.create(
                goal_hash=goal.goal_hash,
                workflow_definition_hash=fixture_digest("foreign workflow"),
                verifier_catalog_hash=fixture_digest("foreign verifier catalog"),
                work_items=(
                    WorkItemDefinition.create(
                        stage_id="only", dependency_ids=(), verifier_id="qa.only"
                    ),
                ),
            ),
            observed_at=retry.clock(),
        ).record
        mismatch = retry.readback(foreign.task_id)
        assert (mismatch["status"], mismatch["failure_code"], mismatch["task_kind"]) == (
            "REFUSED",
            "workspace_preparation.task_kind_mismatch",
            "qa_other_kind",
        )
        assert retry.readback()["task_id"] == str(resumed.task_id), "not the latest preparation"
    assert live_workspace_connections(market.path) is None
    # The writer lease went with the session: another session takes it at once.
    with WorkspaceApplicationSession.acquire(tmp_path):
        pass


@pytest.mark.parametrize(
    ("terminal", "failure_code", "decisions_ready", "same_binding", "dated"),
    [
        ("CANCELLED", None, None, False, False),
        ("BLOCKED", "data.preparation_fixture_fix_required", None, False, False),
        ("BLOCKED", "data.preparation_fixture_fix_required", None, True, False),
        ("BLOCKED", "data.truth_review_required", False, False, False),
        ("BLOCKED", "data.truth_review_required", True, False, False),
        ("BLOCKED", NO_READY, None, False, False),
        ("BLOCKED", NO_READY, None, False, True),
    ],
    ids=(
        "cancelled",
        "fixed-fixture-on-new-binding",
        "blocked-on-same-binding",
        "truth-choice-awaiting",
        "truth-choice-ready",
        "no-ready-listings",
        "dated-no-ready-listings",
    ),
)
def test_cancelled_preparation_reuses_captured_scope_without_new_discovery(
    tmp_path, monkeypatch, terminal, failure_code, decisions_ready, same_binding, dated
):
    from alphalattice.control.product_host.data_preparation import application as preparation_owner
    from alphalattice.control.product_host.data_preparation.remediation import (
        WorkspaceDataIssueApplication,
    )
    from alphalattice.control.task_control.runner import StageDisposition, StageExecutionResult
    from tests.workspace_maintenance.local_data_provider import recording_provider

    publish_research_workspace_manifest(tmp_path, ResearchWorkspaceManifest.research_only("cancel"))
    provider = recording_provider()
    with LocalPortfolioWebSession.from_workspace(tmp_path, clock=lambda: OBSERVED_AT) as live:
        session = live.session
        registry = session.task_control_registry

        def stop_raw(app):
            perform = app._perform

            def wrapped(task, plan, stage, execution):
                if stage == "prepare_data":
                    if terminal == "BLOCKED":
                        return StageExecutionResult(
                            StageDisposition.BLOCKED,
                            failure_code=failure_code,
                        )
                    current = registry.task(task.task_id)
                    registry.request_cancel(
                        task_id=task.task_id,
                        expected_task_hash=current.record_hash,
                        observed_at=app.clock(),
                    )
                return perform(task, plan, stage, execution)

            app._perform = wrapped

        first = WorkspacePreparationApplication(
            session,
            clock=lambda: OBSERVED_AT,
            provider=provider,
            source_loader=_source_loader_for(("AAA", "BBB")),
        )
        stop_raw(first)
        cutoff = OBSERVED_AT - timedelta(days=2)
        original = first.plan(
            requested_formation_session=cutoff.date() if dated else None,
            requested_information_cutoff_at=cutoff if dated else None,
        )
        task = first.confirm(original["plan_hash"], caller="HUMAN")
        first.execute(task.task_id)
        assert registry.task(task.task_id).lifecycle.value == terminal
        if terminal == "BLOCKED" and not same_binding:
            monkeypatch.setattr(
                preparation_owner,
                "_implementation",
                lambda: fixture_digest("updated implementation"),
            )
        if decisions_ready is not None:
            monkeypatch.setattr(
                WorkspaceDataIssueApplication,
                "current_decisions_ready",
                lambda _owner, **_facts: decisions_ready,
            )
            stopped = registry.task(task.task_id)
            view = first.readback(task.task_id)
            assert view["execution_binding_changed"] is True
            assert view["failure_code"] == "data.truth_review_required"
            assert view["task_id"] == str(task.task_id)
            assert view["plan_hash"] == original["plan_hash"]
            assert view["confirmation_available"] is False
            assert view["next_action"] == (
                "WORKSPACE_PREPARE_PLAN" if decisions_ready else "DATA_ISSUES"
            )
            assert view["next_requests"] == (
                {"plan": {"operation": "WORKSPACE_PREPARE_PLAN"}}
                if decisions_ready
                else {"issues": {"operation": "DATA_ISSUES"}}
            )
            assert registry.task(task.task_id).record_hash == stopped.record_hash
            assert first.tasks() == (stopped,)
            assert provider.calls == []
            return

        def no_discovery(**_kwargs):
            raise AssertionError("retry must use its original captured membership")

        retry = WorkspacePreparationApplication(
            session,
            clock=lambda: OBSERVED_AT + timedelta(days=2),
            provider=provider,
            source_loader=no_discovery,
        )
        stop_raw(retry)
        if dated:
            before = registry.task(task.task_id)
            for recovery in (None, task.task_id):
                with pytest.raises(ValueError, match=failure_code):
                    retry.plan(recovery_task_id=recovery)
            assert retry.tasks() == (before,) and provider.calls == []
            assert first._load(task.task_id, "freeze_sources") == retry._load(
                task.task_id, "freeze_sources"
            )
            return
        if same_binding:
            assert retry.plan()["task_id"] == str(task.task_id)
        live.operations.preparation = retry
        if failure_code == NO_READY:
            from alphalattice.control.product_host.composition.plain_refusals import explain

            assert explain(failure_code) == explain("data.provider_fetch_failed")
        recovery = live.operations.recovery_view(task.task_id)["next_requests"]["replan"]
        proposed = live.operations.execute(
            PortfolioResearchAgentRequest.model_validate(recovery).to_operation_request()
        )
        assert proposed.get("failure_code") is None, proposed
        assert registry.task(task.task_id).record_hash == recovery["recovery_task_hash"]
        assert proposed["predecessor_task_id"] == str(task.task_id)
        assert proposed["resume_from_cancelled_task"] == (
            str(task.task_id) if terminal == "CANCELLED" else None
        )
        assert proposed["target_session"] == original["target_session"]
        work = proposed["recovery_work"]
        assert work["reused_stages"] == work["retained_verified_stages"] == ["freeze_sources"]
        assert work["remaining_stages"] == [
            "prepare_data",
            "prepare_features",
            "publish_inputs",
            "verify_inputs",
        ]
        assert work["sources_may_be_accessed"] == ["yfinance"]
        assert proposed["candidate_count"] == 2
        estimate = proposed["resource_estimate"]
        assert (estimate["wall_status"], estimate["elapsed_scope"]) == (
            "UNKNOWN",
            "REMAINING_WORK",
        )
        assert estimate["wall_seconds"] is None
        assert estimate["memory_scope"] == "FULL_TASK_CONSERVATIVE"
        confirmation = live.operations.execute(
            PortfolioResearchAgentRequest.model_validate(
                proposed["next_requests"]["confirm"]
            ).to_operation_request()
        )
        assert confirmation["task_id"], confirmation
        resumed = registry.task(UUID(confirmation["task_id"]))
        assert registry.recovery_links(task.task_id)[-1].successor_task_id == resumed.task_id
        with pytest.raises(ValueError, match=r"workspace_preparation\.resume_scope_changed"):
            # The retained plan's own list is taken: names sent beside a recovery are not read.
            retry.plan(recovery_task_id=task.task_id, list_names="no ticker")
        assert resumed.task_id != task.task_id
        live.dispatcher.drain_for_tests()
        assert registry.task(resumed.task_id).lifecycle.value == terminal
        assert provider.calls == []
        assert (
            retry._load(resumed.task_id, "freeze_sources")["candidate"]
            == first._load(task.task_id, "freeze_sources")["candidate"]
        )
        continuations = WorkspaceDataIssueApplication(session, retry.clock).readback()[
            "continuations"
        ]
        assert [item["task_id"] for item in continuations] == (
            [str(resumed.task_id)] if terminal == "BLOCKED" else []
        )


@pytest.mark.parametrize(
    "lifecycle", ["QUEUED", "RECOVERY_REQUIRED", "RUNNING", "CANCEL_REQUESTED"]
)
def test_a_plan_confirmed_while_its_task_runs_answers_that_task(tmp_path, lifecycle: str) -> None:
    """A plan confirmed while its task runs answers that task."""

    from alphalattice.interface.local_application.dispatcher import CommandSubmission

    task_id = uuid4()

    class Preparation:
        """The permission check on the confirm route."""

        def require_confirmation_caller(self, *_args: object, **_kwargs: object) -> None:
            return None

    class Dispatcher:
        """Project the registry's existing admission through the confirm route."""

        def submit(self, command):
            return CommandSubmission(
                command_kind=command.command_kind,
                disposition="JOINED",
                task_id=task_id,
                lifecycle=lifecycle,
                submitted_at=OBSERVED_AT,
            )

    with LocalPortfolioWebSession.from_workspace(tmp_path, clock=lambda: OBSERVED_AT) as live:
        operations = live.operations
        operations.preparation = Preparation()  # type: ignore[assignment]
        operations.dispatcher = Dispatcher()  # type: ignore[assignment]
        answer = operations._workspace_operation(
            PortfolioResearchOperationRequest(
                operation="WORKSPACE_PREPARE_CONFIRM",
                preparation_plan_hash=fixture_digest("preparation plan"),
            ),
            caller="HUMAN",
        )
    assert answer == {"status": "REUSED_IN_FLIGHT", "task_id": str(task_id)}


def test_a_cancelled_successor_without_a_verified_stage_gives_its_source_back() -> None:
    """A cancelled successor without a verified stage gives its source back."""

    from alphalattice.control.product_host.data_preparation.remediation import (
        superseded_preparations,
    )
    from alphalattice.control.task_control.contracts import TaskLifecycle, WorkItemLifecycle

    source = uuid4()
    items: dict[object, tuple[SimpleNamespace, ...]] = {}
    registry = SimpleNamespace(work_items=lambda task_id: items[task_id])

    def successor(lifecycle: TaskLifecycle, *stages: WorkItemLifecycle) -> SimpleNamespace:
        task = SimpleNamespace(
            task_id=uuid4(),
            task_kind="workspace_preparation",
            lifecycle=lifecycle,
            input=SimpleNamespace(payload={"source_task_id": str(source)}),
        )
        items[task.task_id] = tuple(SimpleNamespace(lifecycle=stage) for stage in stages)
        return task

    def held(task: SimpleNamespace) -> frozenset[str]:
        return superseded_preparations(registry, [task])  # type: ignore[arg-type]

    pending, verified = WorkItemLifecycle.PENDING, WorkItemLifecycle.VERIFIED
    assert held(successor(TaskLifecycle.CANCELLED, WorkItemLifecycle.CANCELLED)) == frozenset()
    assert held(successor(TaskLifecycle.CANCELLED, verified, pending)) == {str(source)}
    for lifecycle in TaskLifecycle:
        if lifecycle is not TaskLifecycle.CANCELLED:
            assert held(successor(lifecycle, pending)) == {str(source)}, lifecycle
    other = successor(TaskLifecycle.RUNNING, pending)
    other.task_kind = "workspace_data_update"
    assert held(other) == frozenset()
    # One rule: the plan and the data issues' readback both read it, and neither keeps its own.


@pytest.mark.proves("product_host.preparation_retries_source_transport_on_the_same_plan")
@pytest.mark.parametrize("header", [None, "seconds", "date", "zero", "past"])
def test_a_provider_timeout_before_source_capture_uses_the_preparation_retry(
    tmp_path, monkeypatch, header
):
    """The preparation's provider retry keeps the original plan and unverified stage."""
    from email.utils import format_datetime

    from alphalattice.capabilities.data import universe
    from alphalattice.capabilities.data.errors import DataProviderError
    from alphalattice.interface.local_application.message_catalog import catalog_words
    from tests.researcher_methodology_surface.real_workspace import SYMBOLS
    from tests.workspace_maintenance.local_data_provider import recording_provider

    now = OBSERVED_AT
    told = now + timedelta(hours=1)
    retry_after = {
        "seconds": "3600",
        "date": format_datetime(told),
        "zero": "0",
        "past": format_datetime(now - timedelta(hours=1)),
    }.get(header)
    deferrals = 3 if header in {"zero", "past"} else 1
    # The fake fetcher is the only transport. No test changes the Host's network setting.
    monkeypatch.setattr(universe, "offline", lambda: False)
    loads = []
    sleeps = []
    source = _source_loader_for(SYMBOLS)

    def load(**request):
        loads.append(request)
        if len(loads) <= deferrals:
            if retry_after is not None:
                return universe.fetch_universe_source(
                    next(iter(universe.FROZEN_UNIVERSE_SOURCES.values())),
                    clock=lambda: now,
                    fetcher=lambda _uri: SimpleNamespace(
                        status_code=429, headers={"Retry-After": retry_after}
                    ),
                    sleep=sleeps.append,
                )
            raise DataProviderError(
                "Universe source timed out", code="data.provider_timeout", retryable=True
            )
        return source(**request)

    provider = recording_provider(now=now)
    live = LocalPortfolioWebSession.from_workspace(tmp_path, clock=lambda: now)
    live.data_provider = provider
    live.data_source_loader = load
    publish_research_workspace_manifest(
        tmp_path, ResearchWorkspaceManifest.research_only("retry-source")
    )
    with live:
        app, operations = live.operations.preparation, live.operations
        plan = app.plan()["plan_hash"]
        task = app.confirm(plan, caller="HUMAN").task_id
        previous_delay = timedelta()
        for attempt in range(deferrals):
            app.execute(task)
            answer = operations._preparation_readback(task)
            assert answer["status"] == "DEFERRED", answer
            retry_at = datetime.fromisoformat(answer["retry_after_at"])
            delay = retry_at - now
            assert delay > previous_delay
            previous_delay = delay
            if header is None:
                assert answer["failure_code"] == "data.provider_timeout"
                words = catalog_words()["workspace_preparation.source_timeout_at"]["en"]
                assert answer["detail"] == words.format(subject=answer["retry_after_at"])
            else:
                assert answer["failure_code"] == "data.rate_limited"
                if header in {"seconds", "date"}:
                    assert retry_at == told
                    assert not sleeps
            resume = answer["next_requests"]["resume"]
            assert resume["preparation_plan_hash"] == plan
            assert len(loads) == attempt + 1
            assert app._load(task, "freeze_sources", optional=True) is None
            now = retry_at
            assert app.confirm(plan, caller="HUMAN").task_id == task
        provider.unavailable, provider.unavailable_code = True, "data.rate_limited"
        app.execute(task)
        assert len(loads) == deferrals + 1
        assert app._load(task, "freeze_sources", optional=True) is not None


def test_a_deferred_preparation_confirmed_again_goes_to_its_owner(tmp_path, monkeypatch, capsys):
    """A provider deferral offers one exact continuation, before and after its stored time."""
    from shlex import split

    from alphalattice.control.product_host.composition.plain_refusals import preparation_deferral
    from alphalattice.control.product_host.data_preparation import application as preparation_owner
    from alphalattice.interface.local_application import client
    from alphalattice.interface.local_application.cli import request_of
    from alphalattice.interface.local_application.cli_contract import ANSWER_LANGUAGE, command
    from tests.researcher_methodology_surface.real_workspace import SYMBOLS
    from tests.workspace_maintenance.local_data_provider import recording_provider

    now = OBSERVED_AT
    provider = recording_provider(now=now)
    provider.unavailable, provider.unavailable_code = True, "data.rate_limited"
    live = LocalPortfolioWebSession.from_workspace(tmp_path, clock=lambda: now)
    live.data_provider = provider
    live.data_source_loader = _source_loader_for(SYMBOLS)
    publish_research_workspace_manifest(
        tmp_path, ResearchWorkspaceManifest.research_only("deferred")
    )
    with live:
        app, operations = live.operations.preparation, live.operations
        manifest = app.plan()
        plan = manifest["plan_hash"]
        task = app.confirm(plan, caller="HUMAN").task_id
        app.execute(task)
        deferred = live.session.task_control_registry.task(task)
        assert deferred.lifecycle is TaskLifecycle.DEFERRED, deferred
        retry = datetime.fromisoformat(app.readback(task)["progress"]["retry_after_at"])
        fetches = len(provider.calls)
        assert fetches and retry > now
        verified = []
        # Exercise the real preparation stages on the small offline universe. The Factor
        # workload's population floor belongs to its own larger test.
        monkeypatch.setattr(
            preparation_owner,
            "factor_workflow",
            lambda **bind: verified.append(bind["binding_hash"]),
        )

        def request(document, *, timeout=None):
            operation = document["operation"]
            if operation == "GOAL_OPEN":
                return {"status": "OPEN", "goal_id": "fixture"}
            if operation == "DATA_ISSUES":
                return {"status": "OK"}
            if operation == "STATUS":
                live.dispatcher.drain_for_tests()
                return operations.status(task)
            request = PortfolioResearchAgentRequest.model_validate(document).to_operation_request()
            return operations._workspace_operation(request, caller="HUMAN")

        def wait(seconds):
            nonlocal now
            now += timedelta(seconds=seconds)
            provider.unavailable = False

        def tick():
            return (now - OBSERVED_AT).total_seconds()

        def spacing(began, deadline):
            left = min(began + 1, deadline) - tick()
            if left > 0:
                wait(left)

        clock = SimpleNamespace(monotonic=tick, perf_counter=tick)
        host = SimpleNamespace(request=request, workspace=tmp_path, goal=None)
        resume = {"operation": "WORKSPACE_PREPARE_CONFIRM", "preparation_plan_hash": plan}
        read = {"operation": "WORKSPACE_PREPARE_READBACK", "task_id": str(task)}
        planned = {"operation": "WORKSPACE_PREPARE_PLAN"}

        def road(cap):
            with monkeypatch.context() as road_clock:
                road_clock.setattr(client, "time", clock)
                road_clock.setattr(client, "utc_now", lambda: now)
                road_clock.setattr(client, "pause", wait)
                road_clock.setattr(client, "spaced", spacing)
                chain = client._Chain(host, "first_use", clock.monotonic() + cap)
                date = str(now.date())
                answer, _ = client._prepared(
                    chain,
                    "Read the preparation",
                    {"entry_session": date, "named_date": date},
                    SimpleNamespace(),
                    lambda _opening: None,
                )
                return answer

        remaining = (retry - now).total_seconds()
        before = {
            "readback": request(read),
            "confirm-before": request(resume),
            "plan-before": request(planned),
            "road-too-short": road(remaining / 2),
        }
        chinese = ANSWER_LANGUAGE.set("zh")
        try:
            before["readback-zh"] = request(read)
        finally:
            ANSWER_LANGUAGE.reset(chinese)
        for name, answer in before.items():
            assert answer["retry_after_at"] == retry.isoformat(), (name, answer)
            assert answer["next_action"] == "WAIT_FOR_PROVIDER_THEN_RESUME_PREPARATION"
            assert answer["next_requests"]["resume"] == resume
            assert answer["next_requests"]["read"] == read
            assert retry.isoformat() in answer["detail"]
        assert "\u8bf7\u7b49\u5230" in before["readback-zh"]["detail"]
        untimed = preparation_deferral({**before["readback"], "retry_after_at": None})
        assert untimed["retry_after_at"] is None and retry.isoformat() not in untimed["detail"]
        assert untimed["next_requests"]["resume"] == resume
        assert before["confirm-before"]["failure_code"] == "workspace_preparation.retry_not_due"
        assert len(provider.calls) == fetches
        assert live.session.task_control_registry.task(task).record_hash == deferred.record_hash

        after = road(remaining + 60)
        assert now >= retry and len(provider.calls) > fetches, after
        assert after["status"] == "ALREADY_PREPARED", app.readback(task)
        assert verified and verified[-1] == app.readback(task)["published_binding_hash"]
        printed = command(
            before["confirm-before"]["next_requests"]["resume"], prefix=(), quoting="posix"
        )
        assert printed and request_of(split(printed)) == resume
        again = request(request_of(split(printed)))
        assert again["status"] == "REUSED_EXACT" and again["publication_task_id"] == str(task)
        with capsys.disabled():
            for name, answer in {
                **before,
                "no-provider-time": untimed,
                "road-through": after,
                "confirm-after": again,
            }.items():
                print(
                    "PREPARATION_REPLAY",
                    name,
                    json.dumps(
                        {
                            "status": answer["status"],
                            "detail": answer.get("detail"),
                            "retry_after_at": answer.get("retry_after_at"),
                            "next_action": answer.get("next_action"),
                            "commands": {
                                key: command(value)
                                for key, value in answer.get("next_requests", {}).items()
                                if key in {"read", "resume"}
                            },
                        }
                    ),
                )


def test_a_plan_estimate_refuses_its_confirm_before_admission_when_memory_is_short(
    tmp_path, monkeypatch
) -> None:
    """The live confirm route admits a plan through the registry's memory decision."""

    from alphalattice.control.product_host.composition import resource_estimates
    from tests.workspace_maintenance.local_data_provider import recording_provider
    from tests.workspace_task_runner.task_control_support import compatibility

    publish_research_workspace_manifest(tmp_path, ResearchWorkspaceManifest.research_only("memory"))
    with LocalPortfolioWebSession.from_workspace(tmp_path, clock=lambda: OBSERVED_AT) as live:
        app = WorkspacePreparationApplication(
            live.session,
            clock=lambda: OBSERVED_AT,
            provider=recording_provider(),
            source_loader=_source_loader_for(("AAA", "BBB")),
        )
        registry = live.session.task_control_registry
        operations = live.operations
        operations.preparation = app
        executed = []
        monkeypatch.setattr(app, "execute", lambda task_id, **_: executed.append(task_id))
        plan = operations.execute(
            PortfolioResearchOperationRequest(operation="WORKSPACE_PREPARE_PLAN")
        )
        estimate = plan["resource_estimate"]
        assert estimate["label"] == "ESTIMATE" and estimate["peak_memory_bytes"] > 0
        assert estimate["wall_seconds"] > 0 and estimate["cpu_cores"] >= 1
        assert (estimate["cpu_budget"], estimate["cpu_selection"], estimate["cpu_scope"]) == (
            "auto",
            "RUN_START",
            "EXECUTION_ONLY",
        )
        assert datetime.fromisoformat(estimate["cpu_sampled_at"]).utcoffset().total_seconds() == 0
        assert (
            estimate["cpu_load"]["busy_processors"] is not None
        )  # automatic sizing reads the load
        assert estimate["basis_details"]["reference_units"] == 520
        assert estimate["basis_details"]["reference_wall_seconds"] == 390
        assert estimate["basis_details"]["plan_units"] is None
        assert estimate["basis_details"]["size_basis"] == "CALIBRATION_REFERENCE_SIZE"
        confirm = PortfolioResearchOperationRequest(
            operation="WORKSPACE_PREPARE_CONFIRM", preparation_plan_hash=plan["plan_hash"]
        )

        peak = estimate["peak_memory_bytes"]
        read_tasks = app.tasks
        cancelled = False
        task_id = None

        def ending_tasks():
            nonlocal cancelled
            snapshot = read_tasks()
            if not cancelled and snapshot:
                cancelled = True
                (running,) = snapshot
                requested, _ = registry.request_cancel(
                    task_id=running.task_id,
                    expected_task_hash=running.record_hash,
                    observed_at=OBSERVED_AT,
                )
                registry.finalize_cancel_after_writer_stopped(
                    task_id=running.task_id,
                    expected_task_hash=requested.record_hash,
                    observed_at=OBSERVED_AT,
                )
            return snapshot

        for state, available, expected in (
            ("first send", peak - 1, "REFUSED"),
            ("room for a new Task", peak + 1, "ADMITTED"),
            ("resend while running", peak - 1, "REUSED_IN_FLIGHT"),
            ("cancel after the candidate scan", peak - 1, "REFUSED"),
        ):
            with monkeypatch.context() as patch:
                patch.setattr(
                    resource_estimates,
                    "available_work_memory_bytes",
                    lambda available=available: available,
                )
                if state == "cancel after the candidate scan":
                    patch.setattr(app, "tasks", ending_tasks)
                answer = operations.execute(confirm)
            assert answer["status"] == expected, (state, answer)
            if expected == "REFUSED":
                assert answer["failure_code"] == resource_estimates.MEMORY_INSUFFICIENT
                assert answer["next_action"] == "ASK_THE_PERSON_TO_FREE_MEMORY_THEN_RUN_AGAIN"
                assert answer["next_requests"]["again"] == {
                    "operation": "WORKSPACE_PREPARE_CONFIRM",
                    "preparation_plan_hash": plan["plan_hash"],
                }
                if cancelled:
                    (ended,) = registry.tasks()
                    assert ended.task_id == task_id
                    assert ended.lifecycle is TaskLifecycle.CANCELLED
                else:
                    assert not registry.tasks()
            elif expected == "ADMITTED":
                live.dispatcher.drain_for_tests()
                (queued,) = registry.tasks()
                assert answer["task_id"] == str(queued.task_id)
                started = registry.start_next(
                    compatibility=compatibility(queued.plan),
                    worker_instance_id=uuid4(),
                    observed_at=OBSERVED_AT,
                    expected_task_id=queued.task_id,
                )
                assert started is not None
                active, _ = started
                task_id = active.task_id
                assert active.lifecycle is TaskLifecycle.RUNNING
            else:
                assert answer == {"status": "REUSED_IN_FLIGHT", "task_id": str(task_id)}
        assert cancelled and task_id is not None
        assert executed == [task_id] and live.dispatcher.admissions == 1
        task = registry.task(task_id)

        gate = resource_estimates.gate_for(tmp_path)
        monkeypatch.setattr(resource_estimates, "available_work_memory_bytes", lambda: peak)
        assert gate.stage_refusal(task) is None
        monkeypatch.setattr(resource_estimates, "available_work_memory_bytes", lambda: peak - 1)
        assert gate.stage_refusal(task) == resource_estimates.MEMORY_INSUFFICIENT
        monkeypatch.setattr(resource_estimates, "available_work_memory_bytes", lambda: None)
        assert gate.stage_refusal(task) is None  # an unknown amount skips the check

        for component, calls, wall, cores in (
            ("G2_R0_TREND", 8856, 96, 26),
            ("G6_R0_FAST_REBOUND", 12624, 399, 25),
        ):
            alpha = {
                "status": "PLANNED",
                "plan_hash": component,
                "execution_preview": {
                    "component_id": component,
                    "prediction_call_upper_bound": calls,
                    "methodology_id": "MODEL_LIFECYCLE_REPLAY",
                    "model_adapter_id": "dynamic_panel_lightgbm",
                },
            }
            for budget, expected in ((1, round(wall * 1.5)), (4, wall), (cores, wall)):
                resource_estimates.CpuBudgetStore(tmp_path / "runtime").write(
                    budget, chosen_by="EXTERNAL_AUTOMATION", chosen_at=OBSERVED_AT
                )
                gate.plan_answered("EXPERIMENT_PLAN", alpha)
                assert alpha["resource_estimate"]["wall_seconds"] == expected
                assert alpha["resource_estimate"]["cpu_budget"] == budget
                # A fixed budget never waits for a load sample it does not use (each stage checks).
                assert alpha["resource_estimate"]["cpu_load"]["busy_processors"] is None
                assert alpha["plan_hash"] == component
                assert alpha["resource_estimate"]["basis_details"]["cpu_scaling_cap"] == 1.5
            assert alpha["resource_estimate"]["peak_memory_bytes"] == int(3.3 * 2**30)
            alpha["execution_preview"]["model_adapter_id"] = "regularized_linear"
            gate.plan_answered("EXPERIMENT_PLAN", alpha)
            assert alpha["resource_estimate"]["wall_seconds"] == round(185 * calls / 8832)
