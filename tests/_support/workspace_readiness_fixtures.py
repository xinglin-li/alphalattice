"""Shared real first-use workspace; source adapters are deterministic and offline."""

from dataclasses import asdict
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest

from alphalattice.capabilities.data.calendar import materialize_calendar_schedule
from alphalattice.control.data_platform.maintenance.coordinator import (
    WorkspaceMaintenanceCoordinator,
)
from alphalattice.control.product_host.composition.application_session import (
    WorkspaceApplicationSession,
)
from alphalattice.control.product_host.composition.local_web_session import LocalPortfolioWebSession
from alphalattice.control.product_host.composition.research_workspace import (
    ResearchWorkspaceManifest,
    publish_research_workspace_manifest,
    read_research_workspace_manifest,
)
from alphalattice.control.product_host.data_preparation import model_training
from alphalattice.control.product_host.maintenance import data_update
from alphalattice.control.product_host.maintenance.data_update import bind_existing_data_workspace
from alphalattice.control.product_host.research_authoring import model_training as training_source
from alphalattice.control.product_host.research_authoring.factor_inputs import (
    PROFILE,
    bind_factor_inputs,
    factor_input_paths,
    read_factor_bundle,
)
from alphalattice.control.task_control.contracts import TaskLifecycle
from alphalattice.control.task_control.upgrade import carry_tasks
from alphalattice.foundation.causal_outcomes.execution.methods import ONE_SESSION_RECIPE_ID
from alphalattice.foundation.data_layer import history
from alphalattice.foundation.data_layer.history import (
    carry_arrays,
    carry_research_inputs,
    data_root,
)
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
from alphalattice.kernel.execution.events import Subscription
from tests.portfolio_strategy_lab.host_requests import _json
from tests.researcher_methodology_surface.golden_variants import (
    READINESS_STANDARD,
    READINESS_UNIVERSE,
)
from tests.researcher_methodology_surface.real_workspace import (
    AS_OF,
    FACTOR_SCALE,
    OBSERVED_AT,
    SeededWalkProvider,
    _source_loader_for,
    build_real_risk_workspace,
    history_start,
    publish_causal_outcomes,
)
from tests.researcher_methodology_surface.session_workspace import carry_market
from tests.workspace_maintenance.registries import carry_list_updates
from tests.workspace_task_runner.task_control_support import complete_stage


def _publish_readiness(market, status):
    record = market.readiness.load(PROFILE)
    assert record is not None
    values = asdict(record)
    values.pop("updated_at")
    market.readiness.save(**{**values, "status": status, "observed_at": OBSERVED_AT})


def _legacy_anchor(root):
    manifest = read_research_workspace_manifest(root)
    (prepared,) = manifest.experiment_inputs
    market = MarketDataRepository(root)
    WorkspaceApplicationSession.open_history(manifest.workspace_id, root, lambda: OBSERVED_AT)
    try:
        with WorkspaceApplicationSession.acquire(root):
            bundle = read_factor_bundle(root, prepared.binding_hash)
            _publish_readiness(market, "FEATURE_BUILDING")
        # Existing development binding admits the same archive shape the old first use wrote.
        old = bind_factor_inputs(
            workspace=root,
            source=root,
            panel_snapshot_hash=bundle.panel_snapshot_hash,
            outcome_snapshot_hash=bundle.outcome_snapshot_hash,
            include_alpha_handoff=True,
        )
        with WorkspaceApplicationSession.acquire(root):
            old_source, _ = factor_input_paths(root, old.binding_hash)
            assert MarketDataRepository(old_source).readiness.load(PROFILE).status == (
                "FEATURE_BUILDING"
            )
            _publish_readiness(market, "RESEARCH_READY")
    finally:
        history.close_history()
    return old


def _follow_recovery_producer(live):
    registry = live.session.task_control_registry
    owner = live.operations.data_update
    assert owner is not None
    owner.plan(fresh=True)
    plan = owner.last_plan
    assert plan is not None
    envelope, goal, workflow = data_update._task_contract(plan)
    task = registry.admit(
        input_envelope=envelope, goal=goal, plan=workflow, observed_at=OBSERVED_AT
    ).record
    started = registry.start_next(
        compatibility=owner.compatibility(task),
        worker_instance_id=uuid4(),
        observed_at=OBSERVED_AT,
        expected_task_id=task.task_id,
    )
    assert started is not None
    market = MarketDataRepository(live.session.workspace)
    _publish_readiness(market, "FEATURE_BUILDING")
    answer = _json(live, "/api/workspace/preparation/plan", method="POST", payload={})
    assert answer["lifecycle"] == "RUNNING", answer
    assert answer["next_requests"]["producer"] == {
        "operation": "STATUS",
        "task_id": str(task.task_id),
    }
    assert not answer.get("plan_hash")

    original_wait = Subscription.wait

    def publish_at_wait(subscription, seen, *, timeout, what):
        assert what == f"Task {task.task_id}"
        _publish_readiness(market, "RESEARCH_READY")
        for stage in workflow.work_items:
            complete_stage(
                registry,
                task_id=task.task_id,
                execution_id=started[1].execution_id,
                stage_id=stage.stage_id,
                evidence_kind="data_update.fixture",
                now=OBSERVED_AT,
            )
        return original_wait(subscription, seen, timeout=timeout, what=what)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(Subscription, "wait", publish_at_wait)
        ended = _json(live, f"/api/status?task_id={task.task_id}&wait_seconds=10")
    assert ended["lifecycle"] == "SUCCEEDED", ended
    assert MarketDataRepository(live.session.workspace).readiness.load(PROFILE).status == (
        "RESEARCH_READY"
    )


def _exercise_training_recovery(live, old_anchor):
    owner = live.operations.model_training_inputs
    registry = live.session.task_control_registry
    old_plan = _json(
        live,
        "/api/experiments/training-inputs/plan",
        method="POST",
        payload={"research_input_id": "factor-development", "component_id": "G2_R0_TREND"},
    )
    assert old_plan["input_binding_hash"] == old_anchor.binding_hash
    admitted_old = _json(
        live,
        "/api/experiments/training-inputs/prepare",
        method="POST",
        payload={"experiment_plan_hash": old_plan["plan_hash"]},
    )
    assert admitted_old["status"] == "ADMITTED", admitted_old
    live.dispatcher.drain_for_tests(timeout=90)
    blocked = registry.task(UUID(admitted_old["task_id"]))
    assert blocked.lifecycle is TaskLifecycle.BLOCKED, blocked
    assert blocked.failure_code == "strategy_score.workspace_inputs_not_ready", blocked

    _follow_recovery_producer(live)
    plan = _json(live, "/api/workspace/preparation/plan", method="POST", payload={})
    assert plan["status"] == "CONFIRMATION_REQUIRED", plan
    recovery = _json(
        live,
        "/api/workspace/preparation/confirm",
        method="POST",
        payload={"preparation_plan_hash": plan["plan_hash"]},
    )
    assert recovery["status"] == "ADMITTED", recovery
    task_id = UUID(recovery["task_id"])
    live.dispatcher.drain_for_tests(timeout=150)
    settled = registry.task(task_id)
    assert settled.lifecycle is TaskLifecycle.SUCCEEDED, (settled, live.dispatcher.failure(task_id))
    prepared = _json(live, "/api/workspace/preparation/plan", method="POST", payload={})
    assert prepared["status"] == "ALREADY_PREPARED", prepared
    assert prepared["next_action"] == "RESEARCH_STRATEGY_CONTROLS"
    assert prepared["next_requests"]["strategy_controls"] == {
        "operation": "RESEARCH_STRATEGY_CONTROLS"
    }
    assert any(name.startswith("research_controls:") for name in prepared["next_requests"])

    planned = _json(
        live,
        "/api/experiments/training-inputs/plan",
        method="POST",
        payload={"research_input_id": "factor-development", "component_id": "G2_R0_TREND"},
    )
    assert planned["input_binding_hash"] != old_anchor.binding_hash
    plan = owner._plans.runnable(planned["plan_hash"])
    assert plan is not None, planned

    seen = []
    ready_source, _ = model_training.factor_input_paths(
        live.session.workspace, plan.input_binding_hash
    )

    def observe_training_input(source, *, inputs, **kwargs):
        assert source == ready_source
        assert inputs.status.readiness_status == "RESEARCH_READY"
        seen.append(source)
        # End at the numerical boundary after the actual training owner has read its input.
        raise ValueError("model_training.training_source_axis_mismatch")

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(training_source, "read_workspace_component_inputs", observe_training_input)
        admitted = _json(
            live,
            "/api/experiments/training-inputs/prepare",
            method="POST",
            payload={"experiment_plan_hash": plan.plan_hash},
        )
        assert admitted["status"] == "ADMITTED", admitted
        live.dispatcher.drain_for_tests(timeout=90)
        assert seen == [ready_source], admitted
    old = registry.task(blocked.task_id)
    assert old.input == blocked.input
    assert old.latest_execution_id == blocked.latest_execution_id
    assert old.lifecycle is TaskLifecycle.CANCELLED
    assert old.failure_code == f"TASK_SUPERSEDED:{admitted['task_id']}"
    answer = _json(live, f"/api/experiments/training-inputs/readback?task_id={old.task_id}")
    assert answer["status"] == "SUPERSEDED"
    assert answer["input_binding_hash"] == old_anchor.binding_hash
    assert answer["superseded_by_task_id"] == admitted["task_id"]
    assert "wait" not in answer["next_requests"]
    old_source, _ = factor_input_paths(live.session.workspace, old_anchor.binding_hash)
    assert MarketDataRepository(old_source).readiness.load(PROFILE).status == "FEATURE_BUILDING"
    return task_id


def carry_first_use_store(root):
    """Carry the Tasks, arrays, bound inputs and market rows after serving has stopped."""
    carry_tasks(root, root)
    carry_arrays(root, root)
    carry_research_inputs(root, root)
    carry_list_updates(root, root)
    carry_market(root, data_root())


@pytest.fixture(scope="session")
def fresh_prepared(tmp_path_factory):
    root = tmp_path_factory.mktemp("first-use")
    symbols = tuple(f"F{i:03d}" for i in range(120))
    schedule = materialize_calendar_schedule(
        ("XNAS",), start=history_start(FACTOR_SCALE), end=AS_OF, as_of_timestamp=OBSERVED_AT
    )
    provider = SeededWalkProvider(symbols, tuple(v["session_date"] for v in schedule.to_pylist()))
    live = LocalPortfolioWebSession.from_workspace(root, clock=lambda: OBSERVED_AT)
    live.data_provider = provider
    live.data_source_loader = _source_loader_for(symbols, FACTOR_SCALE)
    with live:
        # Bound execution width for the four-worker run, not its data or checks.
        budget = live.operations.set_cpu_budget("2", chosen_by="EXTERNAL_AUTOMATION")
        assert budget["status"] == "CPU_BUDGET" and budget["cpu_budget"] == 2
        session, app = live.session, live.operations.preparation
        verify = app.verify_stage
        bound_progress = []

        def interrupt_after_publication(**kwargs):
            value = verify(**kwargs)
            if kwargs["work_item"].stage_id == "prepare_features":
                # The Feature owners' finer work progress, kept beside the Task: at this
                # moment it names the current execution and stage, so the page may show it.
                bound_progress.append(app.readback()["work_progress"])

                # Replay the order seen in the failed first-use road: after its child
                # cycle publishes, the older coordinator rebinds that same active
                # manifest on the resumed cycle. Keep the real market/readiness owner.
                market = MarketDataRepository(root)
                profile = "us-current-index-research"
                ready = market.readiness.load(profile)
                assert ready is not None and ready.status == "RESEARCH_READY", ready
                manifest = market.load_universe_manifest(ready.active_manifest_id)
                resumed = SimpleNamespace(
                    mutation_gate=session.mutation_gate,
                    market_data=market,
                    manifest=SimpleNamespace(revision_sha256="prior-working-revision"),
                    _journal_membership=lambda *args, **kwargs: None,
                    _cycle_id=None,
                    feature_foundation=SimpleNamespace(),
                )
                WorkspaceMaintenanceCoordinator._bind_manifest(
                    resumed, manifest, observed_at=OBSERVED_AT
                )
            if kwargs["work_item"].stage_id == "publish_inputs":
                raise ConnectionError("simulated process interruption after input publication")
            return value

        app.verify_stage = interrupt_after_publication
        plan = _json(live, "/api/workspace/preparation/plan", method="POST", payload={})
        assert not (root / "market-data.duckdb").exists()
        with pytest.raises(ValueError, match="human_confirmation_required"):
            app.confirm(plan["plan_hash"], caller="INSTALLED_AGENT")
        admitted = _json(
            live,
            "/api/workspace/preparation/confirm",
            method="POST",
            payload={"preparation_plan_hash": plan["plan_hash"]},
        )
        task_id = UUID(admitted["task_id"])
        live.dispatcher.drain_for_tests(timeout=900)
        record = session.task_control_registry.task(task_id)
        assert record.lifecycle is TaskLifecycle.RECOVERY_REQUIRED, (
            record.failure_code,
            live.dispatcher.failure(task_id),
            app.readback(),
        )
        input_hash = record.input.input_hash
        (bound,) = bound_progress
        assert bound["availability"] == "BOUND" and bound["stage"] == "prepare_features"
        assert bound["execution_id"] == str(record.latest_execution_id)
        assert bound["stage_id"] and bound["status"] in {"RUNNING", "SUCCEEDED"}
        assert 0 <= bound["completed_units"] <= bound["total_units"]
        assert bound["unit_name"] and bound["heartbeat_sequence"] >= 1
        # Interrupted at publish_inputs: the kept observation is an earlier stage's and is said so.
        retained = app.readback()["work_progress"]
        assert retained["availability"] == "NOT_CURRENT" and retained["stage"] == "prepare_features"
        assert retained["stage_id"] == bound["stage_id"]
        publications = {
            p.name: p.read_bytes() for p in (root / "research-inputs/publications").glob("*.json")
        }

    # Restart through the real composition; no replay of source acquisition is allowed.
    class NoSourceCalls:
        def __getattribute__(self, name):
            raise AssertionError(f"source accessed during input readback recovery: {name}")

    reopened = LocalPortfolioWebSession.from_workspace(root, clock=lambda: OBSERVED_AT)
    reopened.data_provider = NoSourceCalls()
    with reopened as live:
        session, app = live.session, live.operations.preparation
        assert live.resumed_task_ids == (task_id,)
        live.dispatcher.drain_for_tests(timeout=120)
        record = session.task_control_registry.task(task_id)
        assert record.lifecycle is TaskLifecycle.SUCCEEDED, (
            record.failure_code,
            live.dispatcher.failure(task_id),
            app.readback(),
        )
        assert record.input.input_hash == input_hash
        assert {
            p.name: p.read_bytes() for p in (root / "research-inputs/publications").glob("*.json")
        } == publications
        assert app.confirm(plan["plan_hash"], caller="HUMAN").task_id == task_id
        count = len(session.task_control_registry.tasks())
        assert (
            _json(
                live,
                "/api/workspace/preparation/confirm",
                method="POST",
                payload={"preparation_plan_hash": plan["plan_hash"]},
            )["status"]
            == "REUSED_EXACT"
        )
        assert len(session.task_control_registry.tasks()) == count
        manifest = read_research_workspace_manifest(root)
        (binding,) = manifest.experiment_inputs
        archived, _ = factor_input_paths(root, binding.binding_hash)
        readiness = MarketDataRepository(archived).readiness.load(PROFILE)
        original_readiness = None if readiness is None else readiness.status
        if original_readiness != "RESEARCH_READY":
            # The test body owns the historical assertion. Source-dependent recovery steps
            # need a ready starting publication from which to create a separate legacy input.
            return root, original_readiness, app.readback()

        assert _json(live, "/api/experiments/controls")["status"] == "READY"
        prepared = _json(
            live,
            "/api/research-inputs/plan",
            method="POST",
            payload={"research_input_id": "factor-development"},
        )
        assert prepared["status"] in {"REUSED_EXACT", "CONFIRMATION_REQUIRED"}, prepared
        storage = _json(live, "/api/workspace/storage")
        assert storage["budget"]["active_listing_count"] == 120
        # The research inputs stay on the data root, never copied in, so no file is held twice.
        assert storage["managed_bytes"] == storage["logical_bytes"] > 0, storage["by_root"]
        assert storage["capacity_status"] == "WITHIN_BUDGET"
        # A first use composes its Panel once, for the membership its qualification binds
        # so the plan has nothing to release: no chunk lies outside the published one.
        assert (
            _json(live, "/api/workspace/storage/plan", method="POST", payload={})["targets"] == {}
        )
        assert len(session.task_control_registry.tasks()) >= 1
        assert app.plan()["status"] == "ALREADY_PREPARED"
    old_anchor = _legacy_anchor(root)
    recovery = LocalPortfolioWebSession.from_workspace(root, clock=lambda: OBSERVED_AT)
    recovery.data_provider = NoSourceCalls()
    with recovery as live:
        _exercise_training_recovery(live, old_anchor)
        view = live.operations.preparation.readback()
    carry_first_use_store(root)
    return root, original_readiness, view


@pytest.fixture(scope="session")
def prepared(tmp_path_factory):
    """Consumer input from verified product-written data, not another cold-build test.

    The fresh fixture above retains every initialization/recovery assertion.
    This path only supplies a starting workspace via the supported local binding
    operations. Each process gets an independent writable database copy.
    """
    symbols, sector_size = READINESS_UNIVERSE
    data = build_real_risk_workspace(
        tmp_path_factory.mktemp("prepared-input"),
        symbols=symbols,
        sector_size=sector_size,
        standard=READINESS_STANDARD,
    )
    root = data.workspace
    publish_research_workspace_manifest(root, ResearchWorkspaceManifest.research_only("prepared"))
    bind_existing_data_workspace(root)
    outcome, _ref = publish_causal_outcomes(data, at=OBSERVED_AT, recipe_id=ONE_SESSION_RECIPE_ID)
    bind_factor_inputs(
        workspace=root, source=root, outcome_snapshot_hash=outcome, include_alpha_handoff=True
    )
    return root
