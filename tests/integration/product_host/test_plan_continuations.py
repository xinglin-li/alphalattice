"""Verified expired plans offer their exact next declaration, never a default."""

import inspect
import json
from collections.abc import Iterator
from contextlib import nullcontext
from datetime import UTC, date, datetime, time, timedelta
from functools import partial
from itertools import count, cycle
from threading import Event, Thread, current_thread
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import pytest
from pydantic import ValidationError

from alphalattice.capabilities.domain_contracts import sealing
from alphalattice.capabilities.domain_contracts.bounded_memo import stage_digests
from alphalattice.control.product_host.composition import (
    decision_advancement,
    portfolio_updates,
    research_update_automation,
    strategy_calibration,
    strategy_scoring,
    task_recovery,
)
from alphalattice.control.product_host.composition.portfolio_operations_recovery import (
    PortfolioOperationsRecovery,
)
from alphalattice.control.product_host.composition.research_history import ResearchHistory
from alphalattice.control.product_host.composition.research_workspace import (
    ResearchWorkspaceCalibrationInput,
    ResearchWorkspaceManifest,
    ResearchWorkspaceScoreInput,
)
from alphalattice.control.product_host.data_preparation import (
    feature_research,
    input_capture,
    model_training,
    research_strategy,
)
from alphalattice.control.product_host.maintenance.data_update import (
    WorkspaceDataUpdateApplication,
)
from alphalattice.control.product_host.research_authoring.frozen_portfolio import (
    FrozenPortfolioPreparationRequest,
)
from alphalattice.control.product_host.research_authoring.input_revisions import ResearchInputSource
from alphalattice.control.product_host.storage.plan_previews import PreviewRegistry
from alphalattice.control.task_control import registry as task_store
from alphalattice.control.task_control.contracts import (
    TaskLifecycle,
    TaskRecord,
    TaskStartRefused,
)
from alphalattice.control.workspace_runtime.mutation_gate import WorkspaceMutationGate
from alphalattice.interface.local_application import dispatcher as host_dispatcher
from alphalattice.interface.local_application.answers import continuation_problem
from alphalattice.interface.local_application.cli_contract import (
    command_table,
    refusal_problem,
    refusal_words,
)
from alphalattice.interface.local_application.client import continued
from alphalattice.interface.local_application.dispatcher import CommandSubmission
from alphalattice.interface.local_application.portfolio_research import (
    PortfolioResearchRequestDocument,
)
from alphalattice.investment.portfolio_strategy_lab.application.decision_updates import (
    PortfolioDecisionCheckpoint,
)
from alphalattice.kernel.identity import blake3_filename
from tests._support import scheduled_workspaces as scheduled
from tests._support.identity_fixtures import fixture_digest
from tests._support.portfolio_book_fixtures import entry_book_without_paper
from tests.workspace_task_runner.task_control_support import compatibility, set_tasks_waiting


def test_an_expired_capture_plan_replans_its_input_or_names_an_unavailable_source(
    tmp_path, monkeypatch
):
    """regression (S3): expiry forbids the old run, while a verified plan's input
    still binds its re-plan. A missing or tampered record never becomes an anchor input."""
    plan = input_capture.ResearchInputCapturePlan.create(
        workspace_id="s1-workspace",
        workspace_manifest_hash=fixture_digest("workspace manifest"),
        input_id="s1-input",
        anchor_binding_hash=fixture_digest("anchor binding"),
        prior_binding_hash=fixture_digest("prior binding"),
        previous_publication_hash=None,
        source=ResearchInputSource(
            binding_hash=fixture_digest("binding"),
            manifest_revision="source-revision",
            data_revision_hash=fixture_digest("data revision"),
            panel_snapshot_hash=fixture_digest("panel snapshot"),
            panel_through=date(2026, 9, 30),
            outcome_watermark_hash=fixture_digest("outcome watermark"),
            outcome_recipe_hash=fixture_digest("outcome recipe"),
            outcome_policy_hash=fixture_digest("outcome policy"),
            materializer_hash=fixture_digest("materializer"),
        ),
        implementation_hash=fixture_digest("implementation"),
    )
    _exercise_replan(
        tmp_path,
        monkeypatch,
        input_capture,
        plan,
        lambda session, clock: input_capture.ResearchInputCaptureApplication(session, clock=clock),
        {"replan": {"operation": "RESEARCH_INPUT_PLAN", "research_input_id": plan.input_id}},
        "s1-input",
        input_capture._task_contract,
    )


def _exercise_replan(tmp_path, monkeypatch, owner, plan, make_app, expected, tamper, task_contract):
    """Use the real sealed store and public owner/client boundary; run no study."""
    now = datetime(2026, 10, 2, tzinfo=UTC)
    folder = tmp_path / "plans"
    PreviewRegistry(model=type(plan), clock=lambda: now, root=folder).remember(plan)

    def clock():
        return now + timedelta(hours=2)

    def registry(**_kwargs):
        return PreviewRegistry(model=type(plan), clock=clock, root=folder)

    monkeypatch.setattr(owner, "PreviewRegistry", registry)
    session = SimpleNamespace(workspace=tmp_path)
    app = make_app(session, clock)
    assert registry().runnable(plan.plan_hash) is None
    offers = app.replan_requests(plan.plan_hash)
    assert offers == expected
    assert continuation_problem({"next_requests": offers}) is None
    for offer in offers.values():
        operation = offer["operation"]
        request = continued(
            operation,
            {"next_requests": {"selected": offer}},
            {},
            frozenset(command_table()["fields"][operation]["allowed"]),
        )
        PortfolioResearchRequestDocument.model_validate(request)
        assert request == offer
    assert app.replan_requests(fixture_digest("unknown plan")) == {}
    path = folder / f"{blake3_filename(plan.plan_hash)}.json"
    assert tamper in path.read_text(encoding="utf-8")
    path.write_text(
        path.read_text(encoding="utf-8").replace(tamper, "another-source"),
        encoding="utf-8",
        newline="\n",
    )
    restarted = make_app(session, clock)
    assert restarted.replan_requests(plan.plan_hash) == {}
    task = _stopped_task(task_contract(plan))
    expected_request = next(iter(expected.values()))
    _assert_request(restarted.replan_request(task), expected_request)
    path.unlink()
    assert restarted.replan_requests(plan.plan_hash) == {}
    _assert_request(restarted.replan_request(task), expected_request)


def _planned_run(plan, published=None):
    """An update owner whose plan's day is published, or runs, by that plan's own Task alone."""
    return SimpleNamespace(
        did_instead=lambda _: (None, {}), resuming=lambda _: plan, reusable=lambda _: published
    )


def _stopped_task(contract, lifecycle=TaskLifecycle.BLOCKED):
    """A validated sealed Task retained after its ledger was rebuilt; no numerical run."""
    envelope, goal, workflow = contract
    now = datetime(2026, 10, 2, tzinfo=UTC)
    return TaskRecord.from_identity(
        task_id=uuid4(),
        task_kind=envelope.task_kind,
        input=envelope,
        goal=goal,
        plan=workflow,
        lifecycle=lifecycle,
        active_work_item_id=None,
        latest_execution_id=None,
        admitted_at=now,
        started_at=None,
        updated_at=now,
        failure_code="task_control.ledger_rebuilt",
        version=1,
    )


def _assert_request(request, expected):
    """The durable declaration crosses the same saved-answer client boundary unchanged."""
    assert request == expected
    offered = {"next_requests": {"replan": request}}
    assert continuation_problem(offered) is None
    operation = request["operation"]
    continued_request = continued(
        operation,
        offered,
        {},
        frozenset(command_table()["fields"][operation]["allowed"]),
    )
    PortfolioResearchRequestDocument.model_validate(continued_request)
    assert continued_request == expected


def test_an_expired_training_plan_keeps_its_component_input_and_revision(tmp_path, monkeypatch):
    """regression (S3): re-planning names the same training component and exact input;
    expiry still forbids running, and unavailable plans offer no guessed source."""
    plan = model_training.ModelTrainingInputPlan.create(
        workspace_id="s1-workspace",
        workspace_manifest_hash=fixture_digest("workspace manifest"),
        input_id="s1-input",
        input_binding_hash=fixture_digest("input binding"),
        component_ids=("G2_R0_TREND",),
        listing_count=50,
        source_session_count=252,
        implementation_hash=fixture_digest("implementation"),
    )
    _exercise_replan(
        tmp_path,
        monkeypatch,
        model_training,
        plan,
        lambda session, clock: model_training.ModelTrainingInputApplication(session, clock=clock),
        {
            "replan:G2_R0_TREND": {
                "operation": "MODEL_TRAINING_INPUT_PLAN",
                "component_id": "G2_R0_TREND",
                "research_input_id": plan.input_id,
                "input_binding_hash": plan.input_binding_hash,
                # A plan made before the light default names its full lifecycle.
                "model_lifecycle": "FULL",
            }
        },
        "s1-input",
        lambda value: model_training._task_contract(value, "INSTALLED_AGENT"),
    )


def test_an_expired_strategy_plan_keeps_its_parents_and_policy(tmp_path, monkeypatch):
    """regression (S3): a re-plan retains the authored Alpha/Risk parents and policy;
    unavailable or tampered declarations do not silently select other studies."""
    declaration = FrozenPortfolioPreparationRequest(
        input_binding_hash=fixture_digest("input binding"),
        alpha_task_ids=(UUID("00000000-0000-0000-0000-000000000001"),),
        risk_task_id=UUID("00000000-0000-0000-0000-000000000002"),
        unavailable_return_policy="quarantine_listings",
    )
    plan = research_strategy.ResearchStrategyPlan.create(
        workspace_manifest_hash=fixture_digest("workspace manifest"),
        request=declaration,
        implementation_hash=fixture_digest("implementation"),
    )
    _exercise_replan(
        tmp_path,
        monkeypatch,
        research_strategy,
        plan,
        lambda session, clock: research_strategy.ResearchStrategyPreparation(
            session,
            clock=clock,
            read_experiment=lambda _task: {},
            list_experiments=lambda: {"experiments": []},
        ),
        {
            "replan": {
                "operation": "RESEARCH_STRATEGY_PLAN",
                "experiment_document": declaration.model_dump(mode="json"),
            }
        },
        declaration.input_binding_hash,
        lambda value: research_strategy._contract(value, "INSTALLED_AGENT"),
    )


@pytest.mark.parametrize("component", [None, "G2_R0_TREND"])
def test_an_expired_score_plan_keeps_its_package_component_and_session(
    tmp_path, monkeypatch, component
):
    """regression (S3): a re-plan keeps the exact package, declared component and
    formation; it does not substitute a default package or the latest session."""
    binding = ResearchWorkspaceScoreInput(
        strategy_package_id="s1-package",
        strategy_package_hash=fixture_digest("strategy package"),
        component_id=component,
        authority_relative_path="artifacts/s1-authority",
        authority_hash=fixture_digest("authority"),
        source_kind="WORKSPACE_DATA_FEATURE",
    )
    plan = strategy_scoring.StrategyScorePlan.create(
        workspace_id="s1-workspace",
        workspace_manifest_hash=fixture_digest("workspace manifest"),
        binding=binding,
        formation_session=date(2026, 9, 30),
        source_identity_hash=fixture_digest("source identity"),
        implementation_hash=fixture_digest("implementation"),
    )
    manifest = ResearchWorkspaceManifest.create(
        workspace_id="s1-workspace",
        default_strategy_package_id=None,
        default_score_source_mode=None,
        strategy_artifacts=(),
        strategy_installation="NOT_INSTALLED",
    )
    _exercise_replan(
        tmp_path,
        monkeypatch,
        strategy_scoring,
        plan,
        lambda session, clock: strategy_scoring.StrategyScoringApplication(
            session=session, manifest=manifest, packages=dict, clock=clock
        ),
        {
            "replan": {
                "operation": "STRATEGY_SCORE_PLAN",
                "strategy_package_id": binding.strategy_package_id,
                "formation_session": plan.formation_session.isoformat(),
                **({"component_id": component} if component is not None else {}),
            }
        },
        binding.strategy_package_id,
        strategy_scoring._task_contract,
    )


def test_an_expired_calibration_plan_keeps_its_package_and_score(tmp_path, monkeypatch):
    """regression (S3): a re-plan keeps the same package and exact published score;
    an unavailable retained source cannot choose a newer score or a default package."""
    binding = ResearchWorkspaceCalibrationInput(
        strategy_package_id="s1-package",
        strategy_package_hash=fixture_digest("strategy package"),
        seed_hash=fixture_digest("seed"),
        source_kind="WORKSPACE_DATA_FEATURE",
    )
    plan = strategy_calibration.CalibrationPlan.create(
        workspace_manifest_hash=fixture_digest("workspace manifest"),
        binding=binding,
        score_snapshot_hash=fixture_digest("score snapshot"),
        history_score_hashes=(fixture_digest("prior score"),),
        source_hash=fixture_digest("source"),
        implementation_hash=fixture_digest("implementation"),
    )
    _exercise_replan(
        tmp_path,
        monkeypatch,
        strategy_calibration,
        plan,
        lambda session, clock: strategy_calibration.StrategyCalibrationApplication(
            scoring=SimpleNamespace(session=session), clock=clock
        ),
        {
            "replan": {
                "operation": "STRATEGY_CALIBRATION_PLAN",
                "strategy_package_id": binding.strategy_package_id,
                "score_snapshot_hash": plan.score_snapshot_hash,
            }
        },
        binding.strategy_package_id,
        strategy_calibration._task_contract,
    )


@pytest.mark.parametrize(
    "requested_input",
    [None, fixture_digest("requested portfolio input")],
    ids=("workspace-default", "explicit-input"),
)
def test_a_stopped_portfolio_update_retains_the_requested_input_not_its_resolved_input(
    tmp_path, requested_input
):
    """regression (TE12): a stop re-plans the person's input choice and observation end;
    a resolved input or newer workspace default cannot silently replace it."""
    session = SimpleNamespace(workspace=tmp_path)
    calibration = SimpleNamespace(scoring=SimpleNamespace(session=session))
    manifest = ResearchWorkspaceManifest.create(
        workspace_id="fixture",
        default_strategy_package_id=None,
        default_score_source_mode=None,
        strategy_artifacts=(),
        strategy_installation="NOT_INSTALLED",
    )
    app = portfolio_updates.PortfolioUpdateApplication(
        application=SimpleNamespace(session=session, ledger=None),
        calibration=calibration,
        manifest=manifest,
        clock=lambda: datetime(2026, 10, 2, tzinfo=UTC),
    )
    plan = portfolio_updates.PortfolioUpdatePlan.create(
        strategy_package_id="chosen-package",
        workspace_manifest_hash=fixture_digest("workspace manifest"),
        catalog_hash=fixture_digest("catalog"),
        checkpoint_hash=fixture_digest("checkpoint"),
        parent_hash=fixture_digest("parent"),
        prepared_input_hash=fixture_digest("prepared input"),
        requested_input_hash=requested_input,
        observed_through=date(2026, 9, 30),
        source_hash=fixture_digest("source"),
        market_hash=fixture_digest("market"),
        implementation_hash=fixture_digest("implementation"),
    )
    task = _stopped_task(portfolio_updates._task_contract(plan))
    _assert_request(
        app.replan_request(task),
        {
            "operation": "PORTFOLIO_UPDATE_PLAN",
            "strategy_package_id": "chosen-package",
            "prepared_input_hash": requested_input,
            "observed_through": "2026-09-30",
        },
    )


def _research_update_plan(
    manifest_hash: str, target: date = date(2026, 9, 30)
) -> decision_advancement.DecisionAdvancementPlan:
    """A research update planned for one package and session, its manifest fields named."""
    from alphalattice.capabilities.domain_contracts.identity import canonical_hash
    from alphalattice.control.data_platform.maintenance.contracts import (
        MaintenanceTrigger,
        WorkspaceDataUpdateBinding,
        WorkspaceDataUpdatePlan,
        WorkspaceInputStatus,
        WorkspaceMaintenanceRequest,
    )

    fixture = fixture_digest("research update authority")
    binding = WorkspaceDataUpdateBinding.seal(
        profile_file_hash=fixture,
        data_policy_hash=fixture,
        feature_catalog_hash=fixture,
    )
    before = WorkspaceInputStatus.seal(
        manifest_revision="r1",
        data_revision_hash=fixture,
        data_through=target,
        adjusted_through=target,
        panel_hash=fixture,
        panel_through=target,
        readiness_status="READY",
        sources_checked_at=None,
        foundation_hash=None,
        foundation_panel_hash=None,
        foundation_disposition="MISSING",
    )
    request = WorkspaceMaintenanceRequest.create(
        market_profile_id=binding.market_profile_id,
        target_market_session=target,
        knowledge_cutoff_at=None,
        trigger=MaintenanceTrigger.USER_REQUEST,
        membership_revision="r1",
        data_policy_hash=fixture,
        feature_policy_hash=canonical_hash({"catalog": fixture, "invalidation": "domain-topology"}),
        requested_at=datetime.combine(target + timedelta(days=2), time.min, UTC),
    )
    plan = decision_advancement.DecisionAdvancementPlan.create(
        workspace_manifest_hash=manifest_hash,
        catalog_hash=fixture,
        package_id="chosen-package",
        score_binding=ResearchWorkspaceScoreInput(
            strategy_package_id="chosen-package",
            strategy_package_hash=fixture,
            authority_relative_path="authority/fixture.json",
            authority_hash=fixture,
            source_kind="WORKSPACE_DATA_FEATURE",
        ),
        checkpoint_hash=fixture,
        parent_hash=None,
        target=target,
        decision_sessions=(target,),
        score_sessions=(target,),
        history_score_hashes=(),
        data_plan=WorkspaceDataUpdatePlan.seal(
            workspace_id="fixture",
            workspace_manifest_hash=fixture,
            binding=binding,
            before=before,
            request=request,
        ),
        implementation_hash=fixture,
        score_implementation_hash=fixture,
        calibration_implementation_hash=fixture,
        decision_implementation_hash=fixture,
    )
    return plan


def _update_owner(tmp_path):
    """The owner of research updates over a workspace that holds none, nothing of it admitted."""
    return decision_advancement.DecisionAdvancementApplication(
        SimpleNamespace(
            session=SimpleNamespace(workspace=tmp_path),
            clock=lambda: datetime(2026, 10, 2, tzinfo=UTC),
            calibration=SimpleNamespace(scoring=SimpleNamespace()),
        ),
        SimpleNamespace(),
    )


@pytest.mark.proves("product_host.history_names_the_sessions_an_unfinished_update_decides")
def test_history_tells_the_host_alone_which_sessions_an_unfinished_update_was_to_decide(tmp_path):
    plan = _research_update_plan(fixture_digest("research update authority"))
    task = _stopped_task(decision_advancement.task_contract(plan))
    batch = SimpleNamespace(records=(task,), refused_task_ids=())
    registry = SimpleNamespace(record_collection=lambda: batch)
    owner = _update_owner(tmp_path)
    history = ResearchHistory(
        SimpleNamespace(task_control_registry=registry),
        Mock(),
        None,
        lambda: None,
        lambda: owner,
        None,
    )
    (whole,), (told,) = (history.listing(limit=limit)["entries"] for limit in (None, 25))
    assert whole["decision_sessions"] == [plan.target.isoformat()]
    assert whole["checkpoint_hash"] == plan.checkpoint_hash
    assert set(whole) - set(told) == {"decision_sessions", "checkpoint_hash", "producer_kind"}
    assert told["strategy_name"] is None, "a book that cannot be opened names no row"


def test_a_stopped_research_update_retains_the_selected_package_and_target(tmp_path):
    """regression (TE12): the durable update target survives a stop without any current
    scoring, calibration, data or checkpoint admission being required for its next plan."""
    plan = _research_update_plan(fixture_digest("research update authority"))
    app = _update_owner(tmp_path)
    task = _stopped_task(decision_advancement.task_contract(plan))
    _assert_request(
        app.replan_request(task),
        {
            "operation": "RESEARCH_UPDATE_PLAN",
            "strategy_package_id": "chosen-package",
            "observed_through": "2026-09-30",
        },
    )


def _planned_update(tmp_path, monkeypatch, *, target=date(2026, 9, 30)):
    """A research update sealed by its own plan, its owners, manifest and kept plans in memory."""
    manifest = ResearchWorkspaceManifest.research_only("fixture")
    fixture = fixture_digest("research update authority")
    template = _research_update_plan(fixture, target)  # its score binding and data plan
    checkpoint = PortfolioDecisionCheckpoint.model_construct(
        content_hash=fixture,
        package=fixture,
        model_authority_hash=fixture,
        initial_book=entry_book_without_paper(target),
        epoch_start=date(2026, 1, 2),
        epoch_end=date(2026, 12, 31),
        recipe=SimpleNamespace(components=(SimpleNamespace(weight_rule="equal"),)),
    )
    authority = SimpleNamespace(
        model_set=SimpleNamespace(recipe_hash=fixture), supports=lambda day: True
    )
    scoring = SimpleNamespace(
        _binding=lambda package_id, component=None: template.bindings[0].model_copy(
            update={"strategy_package_id": package_id}
        ),
        authority_for_formation=lambda binding, day: SimpleNamespace(authority=authority),
        packages={template.package_id: SimpleNamespace(package_hash=fixture)},
        published_scores=lambda package_hash, recipes: (),
        store=SimpleNamespace(load_frozen_observation_snapshots=lambda digests: {}),
    )
    updates = SimpleNamespace(
        manifest=manifest,
        session=SimpleNamespace(
            workspace=tmp_path,
            task_control_registry=SimpleNamespace(tasks=list, recovery_links=tuple),
        ),
        clock=lambda: datetime.combine(target + timedelta(days=2), time.min, UTC),
        calibration=SimpleNamespace(scoring=scoring),
        application=SimpleNamespace(resolver=SimpleNamespace(strategy_catalog_hash=fixture)),
        store=SimpleNamespace(
            decision_history=lambda history_hash: (),
            load_running_book=lambda content_hash: checkpoint,
        ),
        issued_score_hashes=lambda package_id, recipe_hash: (),
        running=lambda package_id, current=True: checkpoint,
    )
    data = SimpleNamespace(
        transition_owner=lambda: None,
        holds_list=lambda task: task.lifecycle is TaskLifecycle.BLOCKED,
        bound_the_list=lambda task, owner: False,
        resumes=bool,  # any stop a code names
        restored=lambda owner: {},
        plan=lambda fresh: {"status": "PLANNED", "plan_hash": "data"},
        prepare=lambda plan_hash: template.data_plan,
        historical_inputs_cover=lambda data_plan: True,
        network_work=lambda data_plan: {},
        source_access=lambda data_plan: "NOT_REQUIRED",
    )
    status = SimpleNamespace(source_identity=fixture)  # the workspace's score source
    monkeypatch.setattr(decision_advancement, "workspace_input_status", lambda _w, **_named: status)
    app = decision_advancement.DecisionAdvancementApplication(updates, data)
    kept: dict[str, decision_advancement.DecisionAdvancementPlan] = {}
    app._save = lambda category, value: kept.setdefault(value.content_hash, value).content_hash
    app.prepare = kept.__getitem__
    planned = app.plan(template.package_id, target)  # sealed by the update's own plan
    assert planned["status"] == "PLANNED"
    plan = app.prepare(str(planned["update_plan_hash"]))
    return app, plan, updates, data, checkpoint


@pytest.mark.proves("product_host.a_day_its_worker_left_unfinished_goes_on")
@pytest.mark.parametrize("scored", [False, True], ids=["no-score-yet", "scored-before"])
def test_a_models_day_is_planned_though_no_source_can_be_read(tmp_path, monkeypatch, scored):
    """Features a dead worker left half built name no source: the day is planned all the same, and
    a score kept for it, which nothing can be compared with, is asked for again."""
    app, plan, *_ = _planned_update(tmp_path, monkeypatch)

    def refused(_workspace, **_named):
        raise ValueError("workspace_data_update.panel_binding_mismatch")

    monkeypatch.setattr(decision_advancement, "workspace_input_status", refused)
    score = SimpleNamespace(observation_snapshot_hash="kept", snapshot_hash="kept")
    app._historical_scores = lambda *_: {plan.target: score} if scored else {}
    app.scoring.store.load_frozen_observation_snapshots = lambda _: {
        "kept": SimpleNamespace(source_binding_hash="before")
    }
    anew = app.plan(plan.package_id, plan.target)
    assert anew["status"] == "PLANNED"
    assert anew["score_sessions"] == [plan.target.isoformat()]


@pytest.mark.proves("product_host.an_undated_daily_answers_the_latest_settled_session")
@pytest.mark.parametrize(
    ("stamp", "zone", "fold", "prior", "latest", "lifecycle", "named"),
    [
        ("2026-09-30T18:30", "America/New_York", 0, "2026-09-30", "2026-09-30", "SUCCEEDED", False),
        ("2026-09-30T20:30", "America/New_York", 0, "2026-09-30", "2026-09-30", "SUCCEEDED", False),
        ("2026-10-01T02:00", "America/New_York", 0, "2026-09-30", "2026-09-30", "SUCCEEDED", False),
        ("2026-10-03T12:00", "America/New_York", 0, "2026-10-02", "2026-10-02", "SUCCEEDED", False),
        ("2026-11-26T14:00", "America/New_York", 0, "2026-11-25", "2026-11-25", "SUCCEEDED", False),
        ("2026-11-01T01:30", "America/New_York", 0, "2026-10-30", "2026-10-30", "SUCCEEDED", False),
        ("2026-11-01T01:30", "America/New_York", 1, "2026-10-30", "2026-10-30", "SUCCEEDED", False),
        ("2026-10-01T08:30", "Asia/Shanghai", 0, "2026-09-30", "2026-09-30", "SUCCEEDED", False),
        (
            "2026-10-01T18:30",
            "America/New_York",
            0,
            "2026-09-30",
            "2026-10-01",
            "RECOVERY_REQUIRED",
            False,
        ),
        ("2026-10-01T18:30", "America/New_York", 0, "2026-09-30", "2026-10-01", "DEFERRED", False),
        ("2026-10-01T18:30", "America/New_York", 0, "2026-09-30", "2026-10-01", "RUNNING", False),
        ("2026-10-01T18:30", "America/New_York", 0, "2026-09-30", "2026-10-01", "SUCCEEDED", False),
        ("2026-10-01T18:30", "America/New_York", 0, "2026-09-30", "2026-10-01", "RUNNING", True),
        # Stopped by its data stage with the stock list still its own: nothing else can be planned.
        ("2026-10-01T18:30", "America/New_York", 0, "2026-09-30", "2026-10-01", "BLOCKED", False),
    ],
    ids=[
        "1830",
        "2030",
        "0200",
        "saturday",
        "holiday",
        "clock-repeat-first",
        "clock-repeat-second",
        "shanghai",
        "stopped",
        "deferred",
        "running",
        "ended",
        "named",
        "holds-the-list",
    ],
)
def test_an_undated_daily_answers_the_latest_settled_session(
    tmp_path, monkeypatch, stamp, zone, fold, prior, latest, lifecycle, named
):
    """A fixed clock sees the latest settled session and the Task that holds a later request."""
    from alphalattice.control.product_host.composition.portfolio_operations_plans import (
        PortfolioOperationsPlans,
    )
    from alphalattice.control.product_host.composition.research_update_automation import dated_plan
    from alphalattice.interface.local_application.portfolio_research import (
        PortfolioResearchOperationRequest,
    )

    wall = datetime.fromisoformat(stamp).replace(tzinfo=ZoneInfo(zone), fold=fold)
    now = wall.astimezone(UTC) if zone == "America/New_York" else wall
    app, plan, updates, _data, _checkpoint = _planned_update(
        tmp_path, monkeypatch, target=date.fromisoformat(prior)
    )
    app.clock = lambda: now
    task = _stopped_task(decision_advancement.task_contract(plan), TaskLifecycle(lifecycle))
    updates.session.task_control_registry.tasks = lambda: [task]
    app.reusable = lambda held: task.task_id if held == plan else None
    request = PortfolioResearchOperationRequest(
        operation="RESEARCH_UPDATE_PLAN",
        strategy_package_id=plan.package_id,
        observed_through=prior if named else None,
    )
    answer = dated_plan(app.plan, request, now)

    if prior == latest:
        assert answer["cached"] is True and answer["update_plan_hash"] == plan.content_hash
        assert answer["positions_for"]["as_of_session"] == latest
        if wall.weekday() == 5:  # Saturday: its sources revised since, it plans the work now due
            app._step = lambda held, stage: SimpleNamespace(source_hash=plan.catalog_hash)
            assert app.plan(plan.package_id)["cached"] is True
            revised = SimpleNamespace(source_identity=fixture_digest("revised sources"))
            monkeypatch.setattr(
                decision_advancement, "workspace_input_status", lambda _w, **_named: revised
            )
            due = app.plan(plan.package_id)
            assert (due["cached"], due["target_session"]) == (False, latest)
    elif named:
        assert answer["target_session"] == prior and "plan" not in answer["next_requests"]
    else:
        later = {
            "operation": "RESEARCH_UPDATE_PLAN",
            "strategy_package_id": plan.package_id,
            "observed_through": latest,
        }
        if lifecycle == "SUCCEEDED":
            assert answer["target_session"] == latest and answer["cached"] is False
            operations = SimpleNamespace(research_updates=app)
            read = PortfolioOperationsPlans._research_update_way(
                operations,
                task.task_id,
                {
                    "status": "ENTRY_SETTLED",
                    "publication_is_previous": False,
                    "strategy_package_id": plan.package_id,
                    "update": {"target_session": prior},
                },
            )
            assert read.get("next_requests", {}).get("plan") == later
        else:
            assert (answer["target_session"], answer.get("latest_session")) == (prior, latest)
            assert prior in answer["detail"] and latest in answer["detail"]
            assert answer["next_requests"]["plan"] == later
            assert answer["next_requests"]["task"] == {
                "operation": "STATUS" if lifecycle in {"DEFERRED", "RUNNING"} else "TASK_RECOVERY",
                "task_id": str(task.task_id),
            }


@pytest.mark.proves("product_host.a_replaced_strategy_only_settles_what_it_decided")
def test_a_replaced_strategy_decides_no_later_session_and_settles_the_last_one(
    tmp_path, monkeypatch
):
    """Two sessions after its last, a replaced strategy plans that last decision and no later
    one, then only its entry and outcome, however late it is asked; settled, it plans nothing."""
    from alphalattice.control.product_host.composition.portfolio_updates import (
        PortfolioUpdateApplication,
    )
    from tests._support.scheduled_workspaces import book, workspace

    last, entry, end = date(2026, 9, 30), date(2026, 10, 1), date(2026, 10, 2)
    app, plan, updates, _data, checkpoint = _planned_update(tmp_path, monkeypatch, target=last)
    package, history = plan.package_id, []
    row = book(package, "replaced").model_copy(update={"closes_after": last})
    updates.manifest = workspace(decision_updates=(row,))
    updates.history = updates.store.decision_history = lambda _hash: tuple(history)
    updates.owes = lambda name: PortfolioUpdateApplication.owes(updates, name)
    updates._load_plan = lambda _hash: SimpleNamespace(source_hash=app._source_now())
    app.clock = lambda: datetime(2026, 10, 10, 12, tzinfo=UTC)

    def published(**kept):
        fields = {"pending_proposal": None, "active_entry": None, "observed_through": last}
        entered = max(last, min(entry, kept.get("observed_through", last)))
        schedule = SimpleNamespace(schedule=SimpleNamespace(entry_session=entered))
        history.append(
            SimpleNamespace(
                content_hash=checkpoint.content_hash,
                plan_hash=plan.content_hash,
                book=schedule,
                **{**fields, **kept},
            )
        )

    def planned():
        return app.prepare(str(app.plan(package)["update_plan_hash"]))

    assert (planned().target, planned().decision_sessions) == (last, (last,))
    waits = SimpleNamespace(schedule=SimpleNamespace(entry_session=entry, holding_end_session=end))
    published(pending_proposal=waits)
    assert (planned().target, planned().decision_sessions) == (end, ())
    published(active_entry=SimpleNamespace(entry=waits), observed_through=entry)
    assert (planned().target, planned().decision_sessions) == (end, ())
    published(observed_through=end)
    with pytest.raises(ValueError, match=r"portfolio_update\.not_installed"):
        app.plan(package)


@pytest.mark.proves("product_host.a_change_of_the_strategies_waits_for_a_running_update_alone")
@pytest.mark.parametrize("lifecycle", TaskLifecycle, ids=lambda lifecycle: lifecycle.value)
def test_only_an_update_that_runs_is_what_a_start_waits_for(tmp_path, monkeypatch, lifecycle):
    """Any strategy's, since a plan is bound to all of them; one put off or stopped holds nobody."""
    app, plan, updates, _data, _checkpoint = _planned_update(tmp_path, monkeypatch)
    task = _stopped_task(decision_advancement.task_contract(plan), lifecycle)
    updates.session.task_control_registry.tasks = lambda: [task]
    runs = lifecycle.value in {"QUEUED", "RUNNING", "CANCEL_REQUESTED"}
    assert app.running() == (task.task_id if runs else None)


_OVER = {
    "BUILD_DIED": "feature.materialization_failed",
    "AUDIT_RAN_OUT": "workspace_maintenance.derived_manifest_evidence_incomplete",
}
"""The stops of a data stage whose day is planned again, not run on."""


class _WaitingDay:
    """An earlier day in a waiting state, in Task Control's registry and the Host's dispatcher."""

    day = date(2026, 9, 30)

    def __init__(self, tmp_path, monkeypatch, state, **sealed):
        self.app, *_, self.updates, self.data, self.book = _planned_update(tmp_path, monkeypatch)
        self.updates.manifest, self.updates.owes = scheduled.BOTH, lambda _package: True
        self.updates.history = lambda _hash: ()
        path = task_store.resolve_task_control_database(tmp_path)
        self.registry = task_store.DuckDbTaskControlRegistry(path, gate=WorkspaceMutationGate())
        self.updates.session.task_control_registry = self.registry
        self.updates.session.mutation_gate = self.registry.gate
        plan = self.app.prepare(str(self.planned(self.day)["update_plan_hash"]))
        fields = {k: v for k, v in plan if k != "content_hash"} | sealed
        self.plan = decision_advancement.DecisionAdvancementPlan.create(**fields)
        self.inputs = plan.data_plan.before
        monkeypatch.setattr(decision_advancement, "read_workspace_inputs", lambda *_: self.inputs)
        later = self.app.prepare(str(self.planned()["update_plan_hash"]))
        self.asked = {"same-day": _asked_again(self.plan), "later-day": later}  # planned before it
        own = plan.bindings[0].model_copy(update={"strategy_package_id": "another-package"})
        named = fields | {"package_id": "another-package", "score_binding": own}
        other = decision_advancement.DecisionAdvancementPlan.create(**named)
        self.asked["another-strategys"] = _asked_again(other)
        self.task_id = self._admitted(self.plan)
        self.other = self.registry.task(self._admitted(other))
        self._reach(state)
        clock = self.app.clock
        self.dispatcher = host_dispatcher.LocalBackgroundDispatcher(self.registry, clock=clock)
        self.dispatcher._owned_tasks.add(self.task_id)
        self.bound = state in {"BLOCKED", *_OVER}  # stopped with the stock list its own
        if state == "BUILD_DIED":  # no rerun resumes it
            self.data.holds_list = lambda _task: False
        self.data.bound_the_list = lambda task, _owner: self.bound and task == self.task()
        self.data.restored, planned = self._given_back, self.data.plan
        self.data.plan = lambda fresh: {} if self.bound else planned(fresh)  # nothing beside it

    def _admitted(self, plan, **sealed):
        sent, goal, work = decision_advancement.task_contract(plan)
        contract = {"input_envelope": sent, "goal": goal, "plan": work, **sealed}
        return self.registry.admit(**contract, observed_at=self.app.clock()).record.task_id

    def _reach(self, state):
        if state == "QUEUED":
            return
        at, fits = {"observed_at": self.app.clock()}, compatibility(self.task().plan)
        started = self.registry.start_next(compatibility=fits, worker_instance_id=uuid4(), **at)
        at["task_id"] = self.task_id
        if state == "RECOVERY_REQUIRED":
            self.registry.mark_recovery_required(**at, failure_code="host.stopped")
        elif state != "RUNNING":
            at |= {"execution_id": started[1].execution_id, "stage_id": self.plan.stages[0]}
            self.registry.begin_work_item(**at)
            code = _OVER.get(state, "a.b")
            self.registry.block_work_item(**at, failure_code=code, deferred=state == "DEFERRED")

    def stops_too(self, asked):
        """Another update of the strategy, whose worker died before it bound a list."""
        self.dispatcher.request_cancel(self.other.task_id)  # it stood first in the queue
        task = self._admitted(self.asked[asked])
        at, fits = {"observed_at": self.app.clock()}, compatibility(self.registry.task(task).plan)
        started = self.registry.start_next(
            compatibility=fits, worker_instance_id=uuid4(), expected_task_id=task, **at
        )
        at |= {"task_id": task, "execution_id": started[1].execution_id}
        self.registry.begin_work_item(**at, stage_id=self.plan.stages[0])
        self.registry.block_work_item(
            **at, stage_id=self.plan.stages[0], failure_code=_OVER["BUILD_DIED"], deferred=False
        )
        return task

    def answers_the_plan_of(self, stopped, body):
        """What the Host answers to the plan a stopped update printed, made as `body`."""
        recovery = PortfolioOperationsRecovery.__new__(PortfolioOperationsRecovery)
        recovery.workspace_session = SimpleNamespace(task_control_registry=self.registry)
        recovery.dispatcher = self.dispatcher
        declared = decision_advancement.DecisionAdvancementApplication.replans[0]
        return recovery._recovery_preview_answer(stopped, declared, body)

    def _given_back(self, _owner):
        if not self.bound or self.task().lifecycle is not TaskLifecycle.CANCELLED:
            return {}
        self.bound = False
        return {"restored_membership": {"owner_task": str(self.task_id)}}

    def runs(self, plan=None):
        """The day's plan, admitted as its run does."""
        return self.app.admit(self.app.prepare(str((plan or self.planned())["update_plan_hash"])))

    def task(self):
        return self.registry.task(self.task_id)

    def planned(self, target=None):
        return self.app.plan("chosen-package", target)

    def starts_anew(self):
        """The strategy started from a new book, whose history is without the day; its update."""
        anew = {"lineage_root_hash": None, "content_hash": fixture_digest("a new book")}
        book, began = self.book.model_copy(update=anew), self.updates.running
        self.updates.running = lambda package, current=True: (
            book if package == "chosen-package" else began(package)
        )
        books = {book.content_hash: book, self.book.content_hash: self.book}
        self.updates.store.load_running_book = books.__getitem__
        fields = {k: v for k, v in self.asked["later-day"] if k != "content_hash"}
        fields |= {"checkpoint_hash": book.content_hash}
        return decision_advancement.DecisionAdvancementPlan.create(**fields)

    def meets(self, change):
        """What other work moves while the day waits."""
        if change == "installed":
            self.updates.application.resolver.strategy_catalog_hash = fixture_digest("another's")
        elif change == "rested":
            self.updates.manifest = scheduled.OTHER_RETIRED
        elif change == "its-list-moved":
            root = {"lineage_root_hash": self.book.content_hash}
            now = self.book.model_copy(update=root | {"content_hash": fixture_digest("today")})
            self.updates.running = lambda _package, current=True: now if current else self.book
        elif change in {"put-to-work", "its-place-taken"}:
            row = scheduled.book("third" if change == "put-to-work" else "chosen-package", "row")
            until = None if change == "put-to-work" else self.day
            row = row.model_copy(update={"closes_after": until})
            rows = (*scheduled.BOTH_ROWS["decision_updates"], row)
            self.updates.manifest = scheduled.workspace(decision_updates=rows)


@pytest.mark.proves("product_host.a_waiting_day_only_others_changed_is_planned_anew")
@pytest.mark.parametrize("state", ["QUEUED", "DEFERRED", "RECOVERY_REQUIRED", "BLOCKED"])
@pytest.mark.parametrize(
    "change",
    ["installed", "put-to-work", "rested", "its-place-taken", "its-list-moved", "release-before"],
)
def test_a_waiting_day_only_others_moved_is_planned_anew(tmp_path, monkeypatch, state, change):
    """Its next plan is of the same day and ends nothing but one that bound the stock list. That
    plan's run takes its waiting place and ends it, but one that stopped, which holds work; either
    names the new one. Another strategy's waiting day stays as it is."""
    before = {"implementation_hash": fixture_digest("0.3.0")} if "before" in change else {}
    day = _WaitingDay(tmp_path, monkeypatch, state, **before)
    set_tasks_waiting(tmp_path, 2, day.app.clock())  # full, with another strategy's day
    if not before:  # nothing moved: the same day waits
        assert day.planned()["in_flight"]["task_id"] == str(day.task_id)
    day.meets(change)
    waited, anew = day.task(), day.planned()
    assert (anew["status"], anew["target_session"]) == ("PLANNED", "2026-09-30")
    assert anew["latest_session"] == "2026-10-01"  # planned next, as after any earlier day
    assert anew["replaces_task_id"] == str(day.task_id) and "in_flight" not in anew
    assert ("restored_membership" in anew) is (state == "BLOCKED")
    assert (day.task() == waited) is (state != "BLOCKED")
    new, stopped = day.runs(anew).task_id, state == "RECOVERY_REQUIRED"
    assert day.task() == waited if stopped else day.task().lifecycle is TaskLifecycle.CANCELLED
    assert day.registry.task(day.other.task_id) == day.other
    links = day.registry.recovery_links(day.task_id)
    after = {new: day.registry.task(new)}
    fact = task_recovery.task_attention(day.task(), successors=after, links=links)
    task_recovery.resolved_read(body := {"next_requests": {}}, fact)
    assert (fact.unresolved, fact.successor_task_id) == (stopped, str(new))
    assert task_recovery.stands_aside(day.task(), fact) is stopped  # nothing starts it meanwhile
    assert stopped or body["next_requests"]["successor"]["task_id"] == str(new)
    assert day.planned()["in_flight"]["task_id"] == str(new) != str(day.task_id)


@pytest.mark.proves("product_host.a_day_its_worker_left_unfinished_goes_on")
@pytest.mark.parametrize(
    ("state", "listed"),
    [("BUILD_DIED", True), ("BUILD_DIED", False), ("AUDIT_RAN_OUT", True)],
    ids=["its-worker-died", "its-worker-died-on-the-same-list", "its-audit-ran-out"],
)
def test_a_day_no_rerun_can_finish_is_planned_anew(tmp_path, monkeypatch, state, listed):
    """Its features' worker died, or its list's audit ran out: it offers no rerun, and its own run
    sent again leaves it as it stands. The next plan ends it, gives back a list it had bound and
    plans the day in its place."""
    day = _WaitingDay(tmp_path, monkeypatch, state)
    day.bound = listed
    host = SimpleNamespace(
        data_update=WorkspaceDataUpdateApplication,
        workspace_session=SimpleNamespace(task_control_registry=day.registry),
    )
    assert PortfolioOperationsRecovery._resume_offer(host, day.task_id) == {}
    stopped = day.task()
    anew = day.planned()
    assert (anew["target_session"], anew["latest_session"]) == ("2026-09-30", "2026-10-01")
    assert anew["replaces_task_id"] == str(day.task_id) and "in_flight" not in anew
    assert (day.task().lifecycle, day.bound) == (TaskLifecycle.CANCELLED, False)
    assert day.task().failure_code == _OVER[state]  # it keeps the reason it stopped for
    # The stopped day's own printed plan answers the run, though the plan ended that day.
    run = {"operation": "RESEARCH_UPDATE_RUN", "update_plan_hash": anew["update_plan_hash"]}
    answer = {**anew, "next_requests": {"run": run}}
    assert day.answers_the_plan_of(stopped, answer) == answer
    new = day.runs(anew).task_id
    assert day.registry.recovery_links(day.task_id)[-1].successor_task_id == new
    assert day.planned()["in_flight"]["task_id"] == str(new)
    assert day.registry.task(day.other.task_id) == day.other


@pytest.mark.proves("product_host.a_day_its_worker_left_unfinished_goes_on")
@pytest.mark.parametrize("state", _OVER, ids=["its-worker-died", "its-audit-ran-out"])
def test_the_saved_run_of_a_day_planned_again_resumes_nothing(tmp_path, monkeypatch, state):
    """Its own update had moved the running book's checkpoint before it stopped: the run its plan
    printed records no resume, and answers the Task as it stands, though the plan is no longer
    fresh."""
    day = _WaitingDay(tmp_path, monkeypatch, state)
    day.data.retry_after, day.app._moves = lambda _: None, lambda _: ()
    day.app._own_move, day.app._record_move = Mock(return_value=object()), Mock()
    day.meets("its-list-moved")
    stopped = day.task()
    sent = day.app.admit(day.app.resuming(day.plan.content_hash))
    assert (sent.task_id, sent.lifecycle, sent.joined) == (day.task_id, "BLOCKED", False)
    assert not day.app._record_move.called and day.app._confirmed == {}
    assert day.task() == stopped


@pytest.mark.proves("product_host.a_day_its_worker_left_unfinished_goes_on")
@pytest.mark.parametrize("listed", [True, False], ids=["its-list-changed", "on-the-same-list"])
def test_a_stopped_day_another_update_did_is_not_asked_for_again(tmp_path, monkeypatch, listed):
    """Its worker died, and another update published its day: it is left as it is, or ended for
    the list it holds alone, and no plan of its day is asked for."""
    day = _WaitingDay(tmp_path, monkeypatch, "BUILD_DIED")
    day.bound, stopped = listed, day.task()
    day.app.day_done = lambda task, *_, **__: day.other if task.task_id == day.task_id else None
    newest = day.planned()
    assert (newest["target_session"], "replaces_task_id" in newest) == ("2026-10-01", False)
    assert not day.registry.recovery_links(day.task_id)
    assert (day.task() == stopped, day.bound) == (not listed, False)


@pytest.mark.proves("product_host.a_day_its_worker_left_unfinished_goes_on")
def test_a_stopped_day_whose_book_cannot_be_read_refuses_no_later_day(tmp_path, monkeypatch):
    """A long stopped update whose book is gone is left as it is, and today is planned."""
    day = _WaitingDay(tmp_path, monkeypatch, "BUILD_DIED")
    day.bound, stopped = False, day.task()
    day.app._own_row_moved = Mock(side_effect=FileNotFoundError("the book is gone"))
    assert day.planned()["target_session"] == "2026-10-01"
    assert day.task() == stopped


@pytest.mark.proves("product_host.a_day_its_worker_left_unfinished_goes_on")
def test_a_stopped_day_a_later_update_has_just_taken_up_is_not_ended(tmp_path, monkeypatch):
    """The later update is admitted after the plan read the day as owed and before it could write:
    the day is that update's, and the plan answers it."""
    day = _WaitingDay(tmp_path, monkeypatch, "BUILD_DIED")
    day.bound, stopped, taken, owed = False, day.task(), [], day.app._still_owed

    def read_before(task, history):
        still = owed(task, history)
        if not taken:
            taken.append(day._admitted(day.asked["later-day"]))
        return still

    day.app._still_owed = read_before
    assert day.planned()["in_flight"]["task_id"] == str(taken[0])
    assert day.task() == stopped and not day.registry.recovery_links(day.task_id)


@pytest.mark.proves("product_host.a_day_its_worker_left_unfinished_goes_on")
@pytest.mark.parametrize("listed", [True, False], ids=["its-list-changed", "on-the-same-list"])
def test_a_dated_plan_answers_its_own_date_beside_a_stopped_day(tmp_path, monkeypatch, listed):
    """A plan of another date is of that date. It ends the stopped update only for the list it
    holds, and that day stays owed: the next undated plan is of it."""
    day = _WaitingDay(tmp_path, monkeypatch, "BUILD_DIED")
    day.bound, stopped = listed, day.task()
    dated = day.planned(date(2026, 10, 1))
    assert (dated["target_session"], "replaces_task_id" in dated) == ("2026-10-01", False)
    assert (day.task() == stopped, day.bound) == (not listed, False)
    owed = day.planned()
    assert (owed["target_session"], owed["replaces_task_id"]) == ("2026-09-30", str(day.task_id))


@pytest.mark.proves("product_host.a_day_its_worker_left_unfinished_goes_on")
@pytest.mark.parametrize("listed", [True, False], ids=["its-list-changed", "on-the-same-list"])
def test_a_stopped_day_of_a_book_begun_anew_holds_nothing(tmp_path, monkeypatch, listed):
    """The strategy started from a new book after its worker died: that day is no longer asked
    for, its list goes back, and the new book's own day is planned."""
    day = _WaitingDay(tmp_path, monkeypatch, "BUILD_DIED")
    day.bound, stopped = listed, day.task()
    day.starts_anew()
    newest = day.planned()
    assert (newest["status"], newest["target_session"]) == ("PLANNED", "2026-10-01")
    assert "replaces_task_id" not in newest and not day.bound
    assert (day.task() == stopped) is not listed


@pytest.mark.proves("product_host.a_day_its_worker_left_unfinished_goes_on")
def test_a_day_owed_on_an_old_book_is_not_asked_of_the_new_one(tmp_path, monkeypatch):
    """A plan of another date ended the stopped day for its list and wrote that day as owed; then
    the strategy started from a new book, which is asked for its own day alone."""
    day = _WaitingDay(tmp_path, monkeypatch, "BUILD_DIED")
    day.planned(date(2026, 10, 1))
    assert day.registry.recovery_links(day.task_id)
    day.starts_anew()
    newest = day.planned()
    assert (newest["target_session"], "replaces_task_id" in newest) == ("2026-10-01", False)


@pytest.mark.proves("product_host.a_day_its_worker_left_unfinished_goes_on")
def test_a_stopped_day_a_person_cancels_as_it_is_ended_stays_cancelled(tmp_path, monkeypatch):
    """Their cancel is written between the plan's reading and its end: the list goes back, that
    day is asked for no more, and today is planned."""
    day = _WaitingDay(tmp_path, monkeypatch, "BUILD_DIED")
    end = day.registry.end_waiting

    def cancelled_first(task, **written):
        assert day.dispatcher.request_cancel(day.task_id)
        return end(task, **written)

    monkeypatch.setattr(day.registry, "end_waiting", cancelled_first)
    newest = day.planned()
    assert (newest["target_session"], "replaces_task_id" in newest) == ("2026-10-01", False)
    assert (day.task().lifecycle, day.bound) == (TaskLifecycle.CANCELLED, False)
    assert not day.registry.recovery_links(day.task_id)


@pytest.mark.proves("product_host.a_day_its_worker_left_unfinished_goes_on")
@pytest.mark.parametrize("moving", [False, True], ids=["two-stopped-days", "nothing-changed"])
def test_a_plan_begins_anew_only_for_what_changed(tmp_path, monkeypatch, moving):
    """Two stopped days are ended in one pass and the earlier is planned first. A pass that ended
    nothing and found nothing changed plans the day as it is."""
    day = _WaitingDay(tmp_path, monkeypatch, "BUILD_DIED")
    day.bound, begun, plans = False, day.app._plan, []
    if moving:
        flips = cycle([True, False])
        day.app._still_owed = lambda *_: next(flips)
    else:
        second = day.stops_too("later-day")

    def planned(package, target, **more):
        plans.append(more.get("beside"))
        assert len(plans) < 9
        return begun(package, target, **more)

    day.app._plan = planned
    answer = day.planned()
    assert (answer["status"], plans.count(None)) == ("PLANNED", 1 if moving else 2)
    if not moving:
        assert answer["replaces_task_id"] == str(day.task_id)
        assert {day.registry.task(t).lifecycle for t in (second, day.task_id)} == {
            TaskLifecycle.CANCELLED
        }


@pytest.mark.proves("product_host.a_day_its_worker_left_unfinished_goes_on")
def test_two_stopped_days_are_each_planned_as_their_own(tmp_path, monkeypatch):
    """Whatever the order their ends were written in, an undated plan is of the earlier day and a
    dated one of its own, each in the place of that day's update."""
    day = _WaitingDay(tmp_path, monkeypatch, "BUILD_DIED")
    day.bound, second, began = False, day.stops_too("later-day"), day.app.clock()
    ticks = count(1)
    day.app.clock = lambda: began + timedelta(milliseconds=next(ticks))
    for asked, session, task in (
        (None, "2026-09-30", day.task_id),
        (date(2026, 10, 1), "2026-10-01", second),
        (day.day, "2026-09-30", day.task_id),
    ):
        answer = day.planned(asked)
        assert (answer["target_session"], answer["replaces_task_id"]) == (session, str(task))


@pytest.mark.proves("product_host.a_day_its_worker_left_unfinished_goes_on")
@pytest.mark.parametrize("cut", [False, True], ids=["in-one-plan", "a-host-stopped-between"])
def test_one_day_two_updates_stopped_in_is_planned_once(tmp_path, monkeypatch, cut):
    """0.3.2 left each as it stopped: both end, and one plan of the day takes their place, also
    where a Host stopped after the first end. Whichever of them printed that plan, it answers the
    run; and each names the update that took its place."""
    day = _WaitingDay(tmp_path, monkeypatch, "BUILD_DIED")
    day.bound, second = False, day.stops_too("same-day")
    both = [day.registry.task(t) for t in (day.task_id, second)]
    if cut:
        end, ends = day.registry.end_waiting, Mock(side_effect=[None, OSError("stopped")])
        with monkeypatch.context() as host:
            host.setattr(day.registry, "end_waiting", lambda *a, **k: ends() or end(*a, **k))
            with pytest.raises(OSError, match="stopped"):
                day.planned()
        rows = {day.registry.task(t).lifecycle.value for t in (day.task_id, second)}
        assert rows == {"CANCELLED", "BLOCKED"}
    answer = day.planned()
    rows = {day.registry.task(t).lifecycle.value for t in (day.task_id, second)}
    assert rows == {"CANCELLED"}
    assert answer["target_session"] == "2026-09-30"
    assert answer["replaces_task_id"] in {str(day.task_id), str(second)}
    run = {"operation": "RESEARCH_UPDATE_RUN", "update_plan_hash": answer["update_plan_hash"]}
    offered = {**answer, "next_requests": {"run": run}}
    assert [day.answers_the_plan_of(stopped, offered) for stopped in both] == [offered] * 2
    new = day.runs(answer).task_id
    assert day.planned()["in_flight"]["task_id"] == str(new)
    named = [day.registry.recovery_links(row.task_id)[-1].successor_task_id for row in both]
    assert named == [new, new]


@pytest.mark.proves("product_host.a_day_its_worker_left_unfinished_goes_on")
@pytest.mark.parametrize("moment", ["before-its-look", "after-its-look", "no-stopped-day"])
def test_a_book_begun_anew_while_a_plan_is_made_is_the_one_planned(tmp_path, monkeypatch, moment):
    """The plan read the old book; the strategy starts from a new one before the plan looks for a
    stopped day, or right after: it is read again, and the plan is the new book's."""
    day = _WaitingDay(tmp_path, monkeypatch, "BUILD_DIED")
    day.bound, new = False, []
    if moment == "no-stopped-day":
        assert day.dispatcher.request_cancel(day.task_id)
    looked_at = "_still_wanted" if moment == "after-its-look" else "_in_flight"
    look = getattr(day.app, looked_at)

    def starts_meanwhile(*read):
        seen = look(*read)
        if not new:
            new.append(day.starts_anew().checkpoint_hash)
        return seen

    setattr(day.app, looked_at, starts_meanwhile)
    answer = day.app.prepare(str(day.planned()["update_plan_hash"]))
    assert (answer.checkpoint_hash, answer.target) == (new[0], date(2026, 10, 1))


@pytest.mark.proves("product_host.a_day_its_worker_left_unfinished_goes_on")
def test_a_plan_whose_day_keeps_changing_is_refused_by_name(tmp_path, monkeypatch):
    """It begins anew three times, then says that another plan is changing the day and offers the
    same request, its date included."""
    from alphalattice.control.product_host.composition import portfolio_operations
    from alphalattice.control.product_host.composition.portfolio_operations_plans import (
        PortfolioOperationsPlans,
    )

    day = _WaitingDay(tmp_path, monkeypatch, "BUILD_DIED")
    looks = Mock(return_value={})  # something changed at every look
    day.app._ended_the_stopped = looks
    asked = research_update_automation.PortfolioResearchOperationRequest(
        operation="RESEARCH_UPDATE_PLAN",
        strategy_package_id="chosen-package",
        observed_through="2026-10-01",
    )
    refused = research_update_automation.dated_plan(day.app.plan, asked, day.app.clock())
    assert (looks.call_count, refused["status"]) == (4, "REFUSED")
    assert refused["failure_code"] == "research_update.day_changing"
    assert "Another plan is changing" in refusal_words(refused["failure_code"])["detail"]
    same = {k: getattr(asked, k) for k in ("operation", "strategy_package_id", "observed_through")}
    assert refused["next_requests"] == {"plan": same}

    publish_pending = "market_data_ops.universe_manifest_publish_pending"
    preparing_list = Mock(side_effect=ValueError(publish_pending))
    waiting = research_update_automation.dated_plan(preparing_list, asked, day.app.clock())
    assert (waiting["status"], waiting["failure_code"]) == ("REFUSED", publish_pending)
    assert "storing the company list" in waiting["detail"] and "in a moment" in waiting["detail"]
    assert waiting["next_requests"] == {"plan": same}
    preparing_list.assert_called_once_with("chosen-package", date(2026, 10, 1))

    # While an update stores that list, the refusal offers its wait, not the same plan again.
    storing = SimpleNamespace(task_id=uuid4())
    operations = SimpleNamespace(
        service=True,
        research_updates=SimpleNamespace(plan=preparing_list),
        dispatcher=SimpleNamespace(clock=day.app.clock),
        _settling=lambda: storing,
    )
    operations._inputs_way = lambda body: PortfolioOperationsPlans._inputs_way(operations, body)
    met = portfolio_operations.execute(operations, asked, caller="INSTALLED_AGENT")
    read = {"operation": "STATUS", "task_id": str(storing.task_id)}
    assert (met["failure_code"], met["detail"]) == (publish_pending, waiting["detail"])
    assert met["next_requests"] == {"read": read, "wait": {**read, "wait_seconds": 20}}


@pytest.mark.proves("product_host.a_day_its_worker_left_unfinished_goes_on")
@pytest.mark.parametrize("opened", [False, True], ids=["read-as-stopped", "just-opened"])
def test_two_plans_of_a_stopped_day_wait_for_its_list_and_end_it_once(
    tmp_path, monkeypatch, opened
):
    """The first has ended the day and not yet given its list back. The second, which had read it
    as stopped, or had only looked for a list to give back and found none, waits for that; both
    answer the one plan in its place."""
    day = _WaitingDay(tmp_path, monkeypatch, "BUILD_DIED")
    read, ended, returned, answers, early = Event(), Event(), Event(), [], []
    wanted, give_back = day.app._still_wanted, day.data.restored

    def read_as_stopped(task, history):
        still = wanted(task, history)
        if not opened:
            lets_the_first_end_it()
        return still

    def lets_the_first_end_it():
        if current_thread() is second and not read.is_set():
            read.set()
            assert ended.wait(20)

    def given_back(owner):
        if current_thread() is second:
            if ended.is_set() and not returned.is_set():
                early.append("the second did not wait for the first")
            given = give_back(owner)
            if opened:
                lets_the_first_end_it()
            return given
        if day.bound and day.task().lifecycle is TaskLifecycle.CANCELLED:
            ended.set()
            second.join(1)  # time enough for a second plan that does not wait
            given = give_back(owner)
            returned.set()
            return given
        return give_back(owner)

    second = Thread(target=lambda: answers.append(day.planned()), daemon=True)
    day.app._still_wanted, day.data.restored = read_as_stopped, given_back
    second.start()
    assert read.wait(20)
    first = day.planned()
    second.join(20)
    assert not early
    assert [answer["update_plan_hash"] for answer in answers] == [first["update_plan_hash"]]
    assert answers[0]["replaces_task_id"] == first["replaces_task_id"] == str(day.task_id)
    asked = [
        link.admission_request["operation"] for link in day.registry.recovery_links(day.task_id)
    ]
    assert (asked.count("RESEARCH_UPDATE_PLAN"), day.bound) == (1, False)  # one end, one day owed


@pytest.mark.proves("product_host.a_waiting_day_is_offered_next_wherever_a_host_stopped")
@pytest.mark.parametrize(
    "state", ["QUEUED", "DEFERRED", "RECOVERY_REQUIRED", "BLOCKED", "BUILD_DIED"]
)
@pytest.mark.parametrize(
    "stopped",
    ["at-the-list", "at-the-plan", "at-its-name", "in-the-admission", "after-the-admission"],
)
def test_a_waiting_day_is_offered_next_wherever_a_host_stopped(
    tmp_path, monkeypatch, state, stopped
):
    """Whatever was written, the retry the product itself gives, an undated plan and its run, is of
    the exact day; the one that waited names the one update that takes its place."""
    day, stop = _WaitingDay(tmp_path, monkeypatch, state), Mock(side_effect=OSError("stopped"))
    day.meets("installed")
    day.bound = day.bound or stopped == "at-the-list"
    ready = day.planned() if stopped == "in-the-admission" else None
    owner, name = {
        "at-the-list": (day.data, "restored"),
        "at-the-plan": (day.data, "plan"),
        "at-its-name": (day.registry, "record_recovery_link"),
        "in-the-admission": (task_store, "TaskAdmissionRequest"),
        "after-the-admission": (decision_advancement, "CommandAdmission"),
    }[stopped]
    kept = getattr(owner, name)
    if stopped == "at-the-list":  # the plan asks it once before, when nothing has ended
        stop = Mock(side_effect=[{}, OSError("stopped")])
    with monkeypatch.context() as host:
        host.setattr(owner, name, stop)
        with pytest.raises(OSError, match="stopped"):
            day.runs(ready)
    assert getattr(owner, name) == kept
    if stopped == "at-the-list":  # one of a later day that blocked since, and holds no list
        blocked = day._admitted(day.asked["later-day"])
        tasks, state_now = day.registry.tasks, {"lifecycle": TaskLifecycle.BLOCKED}

        def seen(task):
            return task.model_copy(update=state_now) if task.task_id == blocked else task

        monkeypatch.setattr(day.registry, "tasks", lambda: tuple(map(seen, tasks())))
        day.data.holds_list = lambda _task: False
    again = day.planned()
    assert (again["target_session"], again["latest_session"]) == ("2026-09-30", "2026-10-01")
    if stopped == "after-the-admission":
        new = UUID(again["in_flight"]["task_id"])
    else:
        assert again["replaces_task_id"] == str(day.task_id)
        new = day.runs(again).task_id
    holds_work = state == "RECOVERY_REQUIRED" and stopped != "at-the-list"
    ends = TaskLifecycle.RECOVERY_REQUIRED if holds_work else TaskLifecycle.CANCELLED
    assert (day.task().lifecycle, day.bound) == (ends, False)
    assert day.registry.recovery_links(day.task_id)[-1].successor_task_id == new
    sent = day.runs(day.planned())
    assert (sent.task_id, sent.joined) == (new, True)


@pytest.mark.proves("product_host.a_waiting_day_is_offered_next_wherever_a_host_stopped")
def test_a_waiting_day_that_starts_as_its_new_plan_runs_is_not_replaced(tmp_path, monkeypatch):
    """The run is refused with its own words, and nothing runs beside the one that started."""
    day = _WaitingDay(tmp_path, monkeypatch, "QUEUED")
    day.meets("installed")
    ready, admit = day.app.prepare(str(day.planned()["update_plan_hash"])), day.registry.admit

    def after_the_other(**asked):
        day._reach("RUNNING")
        return admit(**asked)

    monkeypatch.setattr(day.registry, "admit", after_the_other)
    with pytest.raises(ValueError, match="source_changed_before_admission"):
        day.app.admit(ready)
    assert [t.task_id for t in day.registry.tasks()] == [day.task_id, day.other.task_id]


@pytest.mark.proves("product_host.a_waiting_day_is_offered_next_wherever_a_host_stopped")
@pytest.mark.parametrize("cancelled", ["before-its-plan", "after-its-plan"])
def test_a_day_a_person_cancelled_is_no_ones_predecessor(tmp_path, monkeypatch, cancelled):
    """It stays as they left it: no undated plan offers its day, and no run names itself in it."""
    day = _WaitingDay(tmp_path, monkeypatch, "DEFERRED")
    day.meets("installed")
    anew = day.planned() if cancelled == "after-its-plan" else None
    assert day.dispatcher.request_cancel(day.task_id)
    ended = day.task()
    newest = day.planned()
    assert (newest["target_session"], "replaces_task_id" in newest) == ("2026-10-01", False)
    day.runs(anew or newest)
    assert day.task() == ended and ended.lifecycle is TaskLifecycle.CANCELLED
    assert not any(v.successor_task_id for v in day.registry.recovery_links(day.task_id))


@pytest.mark.proves("product_host.a_stopped_day_ends_with_the_one_that_does_it")
@pytest.mark.parametrize(
    ("state", "asks", "names", "answer"),
    [
        ("RECOVERY_REQUIRED", "same-day", True, "admitted"),
        ("RECOVERY_REQUIRED", "later-day", True, "admitted"),
        ("RECOVERY_REQUIRED", "another-strategys", False, "joined"),
        ("RECOVERY_REQUIRED", "a-new-book", False, "admitted"),
        ("RECOVERY_REQUIRED", "a-full-queue", False, "task_control.queue_full"),
        ("RECOVERY_REQUIRED", "a-list-it-bound", False, "source_changed_before_admission"),
        ("RUNNING", "same-day", False, "joined"),  # its resume came first
        ("DEFERRED", "same-day", False, "admitted"),
        ("BLOCKED", "same-day", False, "admitted"),
    ],
)
def test_a_run_names_itself_in_the_stopped_day_it_does(
    tmp_path, monkeypatch, state, asks, names, answer
):
    """A day owed its recovery names the update doing it from the transaction that admits that one,
    whichever asked first, and keeps all it holds; not admitted, nothing changes."""
    day = _WaitingDay(tmp_path, monkeypatch, state)
    before, plan = day.task(), day.asked.get(asks, day.asked["same-day"])
    if asks == "a-new-book":
        plan = day.starts_anew()
    if asks == "a-full-queue":
        set_tasks_waiting(tmp_path, 1, day.app.clock())  # another strategy's day waits in it
    elif asks == "a-list-it-bound":
        day.inputs = day.inputs.model_copy(update={"content_hash": fixture_digest("its list")})
    if answer in {"admitted", "joined"}:
        sent = day.app.admit(plan)
        assert sent.joined is (answer == "joined")
        assert day.registry.task(sent.task_id).lifecycle.value in {"QUEUED", state}
    else:
        with pytest.raises((ValueError, task_store.TaskQueueFull), match=answer):
            day.app.admit(plan)
    assert day.task() == before
    named = [link.successor_task_id for link in day.registry.recovery_links(day.task_id)]
    assert named == ([sent.task_id] if names else [])
    assert day.registry.task(day.other.task_id) == day.other


@pytest.mark.proves("product_host.a_stopped_day_ends_with_the_one_that_does_it")
@pytest.mark.parametrize("place", ["same-day", "later-day"])
def test_a_stopped_days_own_run_starts_nothing_beside_the_one_in_its_place(
    tmp_path, monkeypatch, place
):
    """Its own sealed plan, run again while an update in its place can go on, joins that one, of two
    the one due first; a cancelled one hides no other, and with none left it is its own recovery."""
    day = _WaitingDay(tmp_path, monkeypatch, "RECOVERY_REQUIRED")
    before, sent = day.task(), day.app.admit(day.asked[place])
    again = day.app.admit(day.app.resuming(day.plan.content_hash))
    assert (again.task_id, again.joined) == (sent.task_id, True)
    assert again.expected_task_hash is None and day.task() == before
    # Two under way, as an earlier release admitted them in either order.
    other = day.asked["later-day" if place == "same-day" else "same-day"]
    run = {"operation": "RESEARCH_UPDATE_RUN", "update_plan_hash": other.content_hash}
    newer = day._admitted(other, continues=(before,), admission_request=run)
    first = {"same-day": sent.task_id, "later-day": newer}[place]
    assert newer != sent.task_id and day.app.admit(day.plan).task_id == first
    assert day.dispatcher.request_cancel(newer)
    at = {"observed_at": day.app.clock()}
    fits = compatibility(day.registry.task(sent.task_id).plan)
    day.registry.start_next(compatibility=fits, worker_instance_id=uuid4(), **at)
    assert day.app.admit(day.plan).task_id == sent.task_id
    day.registry.mark_recovery_required(task_id=sent.task_id, failure_code="host.stopped", **at)
    assert day.app.admit(day.plan).task_id == sent.task_id
    assert day.dispatcher.request_cancel(sent.task_id)
    assert day.app.admit(day.plan).task_id == day.task_id


@pytest.mark.proves("product_host.a_stopped_day_ends_with_the_one_that_does_it")
@pytest.mark.parametrize("settled", ["its-own-date", "a-later-date"])
def test_a_stopped_day_is_over_by_its_own_dates_publication_alone(tmp_path, monkeypatch, settled):
    """A day that only settled what an earlier one formed stopped before it published. The later
    update's success ends it where that date is published too; otherwise it stays open, and the next
    plan ends it as a day that has passed, never as done."""
    day = _WaitingDay(tmp_path, monkeypatch, "RECOVERY_REQUIRED")
    beside = day._admitted(day.asked["later-day"])

    def publication(on):
        formed = SimpleNamespace(schedule=SimpleNamespace(formation_session=date(2026, 9, 29)))
        name = fixture_digest(f"settled on {on}")
        return SimpleNamespace(
            pending_proposal=None,
            book=formed,
            observed_through=on,
            content_hash=name,
            checkpoint_hash=day.book.history_hash,
        )

    own = [publication(day.day)] if settled == "its-own-date" else []
    history = (publication(date(2026, 9, 29)), *own, publication(date(2026, 10, 1)))
    day.updates.history = lambda _hash: history
    made = tuple(value.content_hash for value in history[1:])
    day.app._commit(
        day.asked["later-day"], decision_advancement.STAGES[5], made, fixture_digest("source")
    )
    ends = (day.task_id,) if own else ()
    assert day.app.day_done(day.task()) is None  # the later one has not succeeded
    assert day.app.days_done(beside, [day.task_id]) == ends  # its success is being written
    tasks, done = day.registry.tasks, {"lifecycle": TaskLifecycle.SUCCEEDED}

    def seen(task):
        return task.model_copy(update=done) if task.task_id == beside else task

    monkeypatch.setattr(day.registry, "tasks", lambda: tuple(map(seen, tasks())))
    did = day.app.day_done(day.task())
    assert (did and did.task_id) == (beside if own else None)
    # Whichever of the two was admitted first.
    assert day.app.day_done(day.task(), reversed(day.registry.tasks())) == did
    assert day.task().lifecycle is TaskLifecycle.RECOVERY_REQUIRED
    read = day.app.published_day(day.task())  # who ends it is whom its reader is led to
    assert read.get("publication_task_id") == (str(beside) if own else None)
    if own:
        positions = read["next_requests"]["positions"]
        assert positions["update_publication_hash"] == own[0].content_hash
        assert "2026-09-29" in read["detail"]  # where the positions it settled were decided
        assert day.app.did_instead(day.plan.content_hash) == (beside, positions)
    # One asked for that day and joined the later update, so its plan has no Task of its own.
    joined = day.app._save("decision-plans", day.asked["same-day"])
    assert day.app.did_instead(joined) == ((beside, positions) if own else (None, {}))
    # One planned after that day stood published does it again, on corrected data: its own work.
    corrected = _asked_again(day.plan, parent_hash=made[-1])
    assert day.app.did_instead(day.app._save("decision-plans", corrected)) == (None, {})
    anew = day.app._ended_as_done("chosen-package", history)
    ended = day.task()
    named = [link.successor_task_id for link in day.registry.recovery_links(day.task_id)]
    assert (ended.lifecycle, named) == (TaskLifecycle.CANCELLED, [beside] if own else [])
    assert ("replaces_task_id" in anew) is bool(own)
    if not own:
        said = day.app.overtaken_positions(ended)
        assert list(said) == ["detail"] and "2026-09-30 close has passed" in said["detail"]


@pytest.mark.proves("product_host.a_stopped_day_ends_with_the_one_that_does_it")
@pytest.mark.parametrize(
    "did", ["same-day", "later-day", "another-strategys", "one-that-failed", "a-new-books-day"]
)
def test_an_earlier_releases_stopped_day_ends_with_the_next_plan(tmp_path, monkeypatch, did):
    """One left open beside the update that published its day holds no later day, and its own
    plan's run is answered with that update; a day nobody did still waits."""
    day = _WaitingDay(tmp_path, monkeypatch, "RECOVERY_REQUIRED")
    other = day.asked.get(did, day.asked["same-day"])
    if did == "a-new-books-day":
        other = day.starts_anew()
    beside = day._admitted(other)
    tasks, state = day.registry.tasks, TaskLifecycle("BLOCKED" if "failed" in did else "SUCCEEDED")

    def seen(task):
        return task.model_copy(update={"lifecycle": state}) if task.task_id == beside else task

    monkeypatch.setattr(day.registry, "tasks", lambda: tuple(map(seen, tasks())))
    monkeypatch.setattr(day.app, "reusable", lambda _plan: None)
    done = did in {"same-day", "later-day"}
    assert day.app.did_instead(day.plan.content_hash) == (None, {})  # nothing holds that date yet
    own = {"operation": "EXPERIMENT_DELIVERY_EXPORT", "update_publication_hash": "that day's"}
    dated = {"publication_task_id": str(beside), "next_requests": {"positions": own}}
    monkeypatch.setattr(day.app, "published_day", lambda *_: dated)
    assert day.app.did_instead(day.plan.content_hash) == ((beside, own) if done else (None, {}))
    if did == "a-new-books-day":  # which of the two books goes on is the person's to settle
        with pytest.raises(ValueError, match=r"binding_changed:decision_updates"):
            day.planned()
        assert day.task().lifecycle is TaskLifecycle.RECOVERY_REQUIRED
        return
    anew = day.planned()
    if not done:
        waits = beside if "failed" in did else day.task_id  # the newest that still holds a list
        assert anew["in_flight"]["task_id"] == str(waits)
        assert day.task().lifecycle is TaskLifecycle.RECOVERY_REQUIRED
        return
    assert (anew["status"], anew["target_session"]) == ("PLANNED", "2026-10-01")
    assert anew["replaces_task_id"] == str(day.task_id)
    assert day.task().lifecycle is TaskLifecycle.CANCELLED and "in_flight" not in anew
    assert day.registry.recovery_links(day.task_id)[-1].successor_task_id == beside


@pytest.mark.proves("product_host.a_waiting_day_only_others_changed_is_planned_anew")
@pytest.mark.parametrize(
    ("state", "own"), [("DEFERRED", "decision_updates"), ("BLOCKED", "score_inputs")]
)
def test_a_day_whose_own_row_moved_is_never_ended(tmp_path, monkeypatch, state, own):
    """Its own strategy put to work anew is the person's to settle, and named."""
    day = _WaitingDay(tmp_path, monkeypatch, state)
    day.meets("put-to-work")
    if own == "decision_updates":
        anew = day.book.model_copy(update={"content_hash": fixture_digest("started anew")})
        day.updates.running = lambda _package, current=True: anew
    else:
        moved = day.plan.bindings[0].model_copy(update={"authority_hash": fixture_digest("other")})
        day.app.scoring._binding = lambda *_: moved
    before = day.task()
    with pytest.raises(ValueError, match=f"{_MOVED}:{own}$"):
        day.planned()
    assert day.task() == before


@pytest.mark.proves("product_host.an_update_under_way_owns_its_plan")
@pytest.mark.parametrize("change", ["its-list-moved", "put-to-work"])
def test_an_update_under_way_owns_its_plan(tmp_path, monkeypatch, change):
    """Asked, and run again, between the move its data stage makes and the Task's own record of
    it."""
    day = _WaitingDay(tmp_path, monkeypatch, "RUNNING")
    day.meets(change)
    before, answer = day.task(), day.planned()
    assert answer["update_plan_hash"] == day.plan.content_hash
    assert answer["in_flight"] == {"task_id": str(day.task_id), "lifecycle": "RUNNING"}
    sent = day.runs(answer)
    assert (sent.task_id, sent.joined, day.task()) == (day.task_id, True, before)


@pytest.mark.proves("product_host.a_research_update_plan_binds_only_the_fields_it_reads")
def test_a_planned_research_update_holds_across_an_evidence_binding_until_a_field_it_reads_moves(
    tmp_path, monkeypatch
):
    """regression (OW10): an Evidence install binding the workspace between a research update's
    seal and its start leaves the update startable; a field the update reads still refuses it."""
    from alphalattice.control.data_platform.data_decision_rule import DataDecisionRule
    from alphalattice.control.product_host.composition.research_workspace import (
        ResearchWorkspaceEvidenceReview,
    )

    app, plan, updates, _data, _checkpoint = _planned_update(tmp_path, monkeypatch)
    manifest = updates.manifest
    app._require(plan)
    evidence = ResearchWorkspaceEvidenceReview(
        relative_path="evidence/authority.json", file_digest=fixture_digest("evidence review")
    )
    updates.manifest = manifest.with_bindings(evidence_review=evidence)  # Evidence install
    app._require(plan)  # still startable: the update never reads the Evidence binding
    rule = DataDecisionRule(max_cases=3)
    assert rule != updates.manifest.data_decision_rule
    updates.manifest = updates.manifest.with_bindings(data_decision_rule=rule)  # a field it reads
    with pytest.raises(ValueError, match=r"research_update\.binding_changed"):
        app._require(plan)


_MOVED = "research_update.binding_changed"


@pytest.mark.proves("product_host.a_moved_update_binding_refuses_its_start_for_good")
@pytest.mark.parametrize(
    ("lifecycle", "code", "for_good"),
    [
        ("QUEUED", _MOVED, True),
        ("QUEUED", "research_update.source_changed_before_admission", False),
        ("RECOVERY_REQUIRED", _MOVED, False),
    ],
    ids=["queued-moved", "queued-other", "recovering"],
)
def test_a_queued_update_whose_binding_moved_is_refused_at_its_start_for_good(
    tmp_path, lifecycle, code, for_good
):
    """A queued update's moved binding ends it at Task Control's start, its call unchecked."""
    from alphalattice.control.product_host.composition.research_workspace import (
        initialize_research_workspace,
        read_research_workspace_manifest,
    )

    plan = _research_update_plan(fixture_digest("research update authority"))
    owner = SimpleNamespace(session=SimpleNamespace(workspace=tmp_path), clock=None)
    owner.calibration = SimpleNamespace(scoring=SimpleNamespace())
    app = decision_advancement.DecisionAdvancementApplication(owner, SimpleNamespace())
    task = _stopped_task(decision_advancement.task_contract(plan), TaskLifecycle(lifecycle))
    refused = decision_advancement.start_refusal(task, ValueError(code))
    assert (type(refused) is TaskStartRefused, str(refused)) == (for_good, code)
    if code == _MOVED:  # the real start check: the workspace's bound fields moved since the plan
        initialize_research_workspace(tmp_path)
        manifest = read_research_workspace_manifest(tmp_path)
        checkpoint = SimpleNamespace(initial_book=entry_book_without_paper(plan.target))
        owner.manifest = manifest
        owner.running = lambda *_a, **_k: checkpoint
        with pytest.raises(ValueError, match=_MOVED) as met:
            app.compatibility(task)
        assert (type(met.value) is TaskStartRefused) is for_good
    started = []
    app.session = SimpleNamespace(
        workspace=tmp_path,
        task_control_registry=SimpleNamespace(task=lambda _id: task),
        execute_admitted=lambda admitted, *_: started.append(admitted.task_id),
    )
    app.ledger = SimpleNamespace(task_observation_reads=nullcontext)
    owner.store = SimpleNamespace(task_observation_reads=lambda **_: nullcontext())
    if lifecycle == "QUEUED":  # handed to the start, whose compatibility checks the binding
        app.execute(task.task_id)
        assert started == [task.task_id]


def _send_two_replans(app, plan, task, monkeypatch):
    """Two submissions of one stopped version write one move and start one command."""
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier, Event

    from alphalattice.interface.local_application.dispatcher import LocalBackgroundDispatcher

    barrier = Barrier(2, timeout=10)
    commit = app.index.commit
    registry = app.session.task_control_registry
    dispatcher = LocalBackgroundDispatcher(registry)
    entered, release = Event(), Event()
    starts = []

    def wait_at_commit(kind, key, value):
        if isinstance(value, decision_advancement.OwnMoveSuccessor):
            barrier.wait()
        return commit(kind, key, value)

    def hold_execution(admitted, _runner, _clock, version):
        starts.append((admitted.task_id, version))
        entered.set()
        assert release.wait(10)

    def send():
        prepared = app.resuming(plan.content_hash)
        return dispatcher.submit(decision_advancement.DecisionAdvancementCommand(app, prepared))

    monkeypatch.setattr(app.session, "execute_admitted", hold_execution, raising=False)
    monkeypatch.setattr(app.ledger, "task_observation_reads", nullcontext)
    monkeypatch.setattr(
        app.updates.store, "task_observation_reads", lambda **_: nullcontext(), raising=False
    )
    try:
        with monkeypatch.context() as patch, ThreadPoolExecutor(2) as requests:
            patch.setattr(app.index, "commit", wait_at_commit)
            one, two = (requests.submit(send) for _ in range(2))
            answers = (one.result(timeout=15), two.result(timeout=15))
        assert {answer.task_id for answer in answers} == {task.task_id}
        assert {answer.disposition for answer in answers} == {"ADMITTED", "JOINED"}
        assert len(app._moves(plan)) == 2  # the previous move and this one
        assert entered.wait(10)
        assert send().disposition == "JOINED"  # the start of this stopped version is still owned

        running = task.model_copy(update={"lifecycle": TaskLifecycle.RUNNING})
        with monkeypatch.context() as patch:
            patch.setattr(registry, "tasks", lambda: [running])
            patch.setattr(registry, "task", lambda _id: running)
            patch.setattr(
                registry,
                "duplicate_admission",
                lambda **_scope: SimpleNamespace(record=running, duplicate_active=True),
            )
            assert send().disposition == "JOINED"
            release.set()
            assert dispatcher.close(timeout=10)
            assert starts == [(task.task_id, task.record_hash)]
            app.execute(task.task_id)
            assert len(app._moves(plan)) == 2 and app._confirmed == {}
    finally:
        release.set()
        dispatcher.close(timeout=10)


@pytest.mark.proves("product_host.a_resumed_update_follows_every_bind_of_its_own_data_stage")
@pytest.mark.parametrize(
    ("authority", "moved", "followed"),
    [
        ("feature_input_gateway", {}, True),
        ("feature_input_gateway", {"held": True}, True),
        ("feature_input_gateway", {"held": True, "timed_retry": True}, True),
        ("feature_input_gateway", {"simultaneous": True}, True),
        ("feature_input_gateway", {"bind_missing": True}, False),
        ("sector_partial_exclusion", {}, True),
        ("candidate_preparation", {}, True),
        ("sector_partial_exclusion", {"returned": True}, True),
        ("feature_input_gateway", {"recovered": True}, True),
        ("sector_partial_exclusion", {"returned": True, "owner_task": "another-task"}, False),
        ("feature_input_gateway", {"owner_task": "another-task"}, False),
        ("feature_input_gateway", {"cycle_id": "another-cycle"}, False),
        ("workspace_readiness", {}, False),
        ("feature_input_gateway", {"receipt": None}, False),
        ("", {"never_bound": True}, True),
    ],
    ids=[
        "completed",
        "held",
        "held-with-timed-resend",
        "simultaneous",
        "bind-missing",
        "excluded",
        "again",
        "returned",
        "recovered",
        "returned-by-another",
        "another-task",
        "another-cycle",
        "other",
        "unsealed",
        "a-place-that-binds-no-list",
    ],
)
def test_a_resumed_update_follows_every_bind_of_its_own_data_stage(
    tmp_path, monkeypatch, authority, moved, followed
):
    """A stopped update whose first own move is recorded, as an earlier build left it, plans and
    resumes on its data stage's last bind; any other last bind has its day planned in its place.
    One on another market's list, which no data stage binds, goes on as it was planned."""
    app, plan, updates, data, planned_on = _planned_update(tmp_path, monkeypatch)
    task = _stopped_task(decision_advancement.task_contract(plan), TaskLifecycle.RECOVERY_REQUIRED)
    updates.session.task_control_registry = SimpleNamespace(
        tasks=lambda: [task],
        task=lambda _id: task,
        may_start=lambda _id: True,
        recovery_links=lambda *_: (),
        record_recovery_link=Mock(),
        duplicate_admission=lambda **_scope: SimpleNamespace(record=task, duplicate_active=True),
    )
    planned_on = planned_on.model_copy(update={"ordered_listing_ids": ("held",)})
    updates.store.load_running_book = lambda _hash: planned_on
    binds: list[SimpleNamespace] = []
    working_binds = Mock(side_effect=lambda: tuple(binds))
    data._registry = lambda: SimpleNamespace(working_binds=working_binds)
    data._cycle_id, data.retry_after = lambda _plan: "cycle", lambda _plan: None

    def bind(revision: str, by: str, **changed: object) -> str:
        """The data stage's cycle binds one universe: the checkpoint an update now reads."""
        receipt = SimpleNamespace(
            plan_hash=plan.data_plan.content_hash,
            cycle_id="cycle",
            before=plan.data_plan.before,
            after=SimpleNamespace(manifest_revision=revision),
        )
        bound = {"cycle_id": "cycle", "owner_task": str(task.task_id), "receipt": receipt} | changed
        data._receipt = lambda _hash: bound["receipt"]
        binds.append(SimpleNamespace(authority=by, manifest_revision=revision, **bound))
        if changed.get("returned"):  # it excluded the name it had added: the planned universe
            updates.running = lambda _package, current=True: planned_on
            return str(planned_on.content_hash)
        now = planned_on.model_copy(
            update={
                "content_hash": fixture_digest(revision),
                "lineage_root_hash": plan.checkpoint_hash,
                "previous_checkpoint_hash": plan.checkpoint_hash,
                "source_hashes": (plan.checkpoint_hash, revision),
                "ordered_listing_ids": ("held", "new"),
            }
        )
        updates.running = lambda _package, current=True: now if current else planned_on
        return str(now.content_hash)

    def resumed_on() -> object:
        app._require(app.resuming(plan.content_hash))
        return app.resumed(task.task_id)["resumed_on_own_move"]["to_checkpoint_hash"]

    if moved.get("never_bound"):
        updates.running = lambda _package, current=True: planned_on
        app._require(app.resuming(plan.content_hash))
        # beside a list of the workspace's own, whose last update is another's, it does the same
        binds.append(SimpleNamespace(authority="own", cycle_id="its-own", owner_task="another"))
        app._require(app.resuming(plan.content_hash))
        assert app._moves(plan) == []
        return
    first = bind("first", "candidate_preparation")
    if moved.get("held"):
        from alphalattice.control.product_host.composition import portfolio_operations
        from alphalattice.control.product_host.composition.portfolio_operations_recovery import (
            PortfolioOperationsRecovery,
        )
        from alphalattice.interface.local_application.portfolio_research import (
            PortfolioResearchOperationRequest,
        )

        registry = updates.session.task_control_registry
        holder_id = uuid4()
        registry.may_start = lambda _id: False
        registry.running_place_holder = lambda: SimpleNamespace(task_id=holder_id)
        operations = SimpleNamespace(
            service=True,
            research_updates=app,
            _inputs_readiness=lambda: "RESEARCH_READY",
            _task_replan_owner=lambda _task: (app.replans[0], app),
        )
        operations._task_replan = lambda record: PortfolioOperationsRecovery._task_replan(
            operations, record
        )
        offered = operations._task_replan(task)
        assert offered is not None
        run = {"operation": "RESEARCH_UPDATE_RUN", "update_plan_hash": plan.content_hash}
        if moved.get("timed_retry"):
            now = updates.clock()
            retry_at = now + timedelta(minutes=5)
            deferred = CommandSubmission(
                task.task_kind, "REFUSED", now, refusal_detail="workspace_data_update.retry_not_due"
            )
            timed = SimpleNamespace(
                service=True,
                research_updates=_planned_run(plan),
                dispatcher=SimpleNamespace(submit=lambda _: deferred),
                data_update=SimpleNamespace(retry_after=lambda _: retry_at),
            )
            timed._run_answer = lambda *args, **kwargs: PortfolioOperationsRecovery._run_answer(
                timed, *args, **kwargs
            )
            before_due = portfolio_operations.execute(
                timed, PortfolioResearchOperationRequest(**run), caller="INSTALLED_AGENT"
            )
            assert before_due["retry_after_at"] == retry_at.isoformat()
            assert before_due["next_requests"] == {"run": run}
            run = before_due["next_requests"]["run"]
        answer = portfolio_operations.execute(
            operations, PortfolioResearchOperationRequest(**run), caller="INSTALLED_AGENT"
        )
        assert answer["failure_code"] == "task_control.recovery_waits_for_the_running_task"
        said = refusal_words(answer["failure_code"])["detail"]
        assert answer["detail"] == said != answer["failure_code"]
        assert answer["running_place_holder"] == str(holder_id)
        read = {"operation": "STATUS", "task_id": str(holder_id)}
        assert answer["next_requests"] == {"read": read, "wait": {**read, "wait_seconds": 20}}
        assert refusal_problem(answer, operation="RESEARCH_UPDATE_RUN") is None
        assert app._moves(plan) == [] and app._confirmed == {}
        registry.may_start = lambda _id: True
    assert resumed_on() == first
    if moved.get("bind_missing"):
        binds.clear()
        with pytest.raises(ValueError, match=_MOVED):
            resumed_on()
        return
    last = bind("last", authority, **moved)
    if not followed:
        anew = app.plan(plan.package_id, plan.target)  # the same day, in its place
        assert (anew["target_session"], anew["replaces_task_id"]) == (
            plan.target.isoformat(),
            str(task.task_id),
        )
        with pytest.raises(ValueError, match=_MOVED):
            resumed_on()
        return
    # The replan its stopped answer offers is that update, and its run goes on from the last bind.
    offered = app.plan(plan.package_id, plan.target)
    assert (offered["update_plan_hash"], offered["in_flight"]["task_id"]) == (
        plan.content_hash,
        str(task.task_id),
    )
    if moved.get("simultaneous"):
        _send_two_replans(app, plan, task, monkeypatch)
    elif moved.get("recovered"):  # the recovery its answer offers beside the replan
        started: list[object] = []
        updates.session.execute_admitted = lambda admitted, *_: started.append(admitted.task_id)
        monkeypatch.setattr(app.ledger, "task_observation_reads", nullcontext)
        updates.store.task_observation_reads = lambda **_: nullcontext()
        app.execute(task.task_id, expected_task_hash=task.record_hash)
        assert started == [task.task_id]
    else:  # its run starts that Task's own recovery, joining no other command
        for _ in range(2):
            admitted = app.admit(app.resuming(plan.content_hash))
            assert (admitted.joined, admitted.expected_task_hash) == (False, task.record_hash)
    observations = working_binds.call_count
    assert [resumed_on(), resumed_on()] == [last, last]  # a repeated resume moves nothing further
    assert working_binds.call_count - observations == 2


@pytest.mark.proves("product_host.a_run_whose_data_moved_offers_its_plan")
def test_a_run_whose_data_moved_since_its_plan_offers_that_plan_again() -> None:
    """The daily update began between an agent's plan and its run: the refusal says so without a
    fault, and offers the same strategy's plan, whose run joins the update under way."""
    from alphalattice.control.product_host.composition import portfolio_operations
    from alphalattice.control.product_host.composition.portfolio_operations_recovery import (
        PortfolioOperationsRecovery,
    )
    from alphalattice.interface.local_application.portfolio_research import (
        PortfolioResearchOperationRequest,
    )

    plan = _research_update_plan(fixture_digest("research update authority"))
    moved = "research_update.source_changed_before_admission"
    sent = CommandSubmission(
        "research_update", "REFUSED_INVALID_COMMAND", datetime.now(UTC), refusal_detail=moved
    )
    operations: Any = SimpleNamespace(
        service=True,
        research_updates=_planned_run(plan),
        dispatcher=SimpleNamespace(submit=lambda _: sent),
        data_update=None,
    )
    operations._run_answer = partial(PortfolioOperationsRecovery._run_answer, operations)
    answer = portfolio_operations.execute(
        operations,
        PortfolioResearchOperationRequest(
            operation="RESEARCH_UPDATE_RUN", update_plan_hash=plan.content_hash
        ),
        caller="INSTALLED_AGENT",
    )
    assert (answer["failure_code"], answer["task_id"]) == (moved, None)
    assert "daily update" in answer["detail"]
    assert answer["next_requests"] == {
        "plan": {
            "operation": "RESEARCH_UPDATE_PLAN",
            "strategy_package_id": plan.package_id,
        }
    }
    assert refusal_problem(answer, operation="RESEARCH_UPDATE_RUN") is None


@pytest.mark.proves("product_host.one_day_asked_twice_is_one_update")
@pytest.mark.parametrize("done_by", ["its-own-task", "another-update"])
def test_a_day_already_done_answers_its_run_with_the_read_of_its_positions(done_by) -> None:
    """The daily update published the day before the agent's run: the answer names what to read."""
    from alphalattice.control.product_host.composition import portfolio_operations
    from alphalattice.interface.local_application.portfolio_research import (
        PortfolioResearchOperationRequest,
    )

    published = uuid4()
    updates = _planned_run(object(), published)
    own = {  # that day's own publication: the one that did it may have published later ones too
        "operation": "EXPERIMENT_DELIVERY_EXPORT",
        "update_task_id": str(published),
        "update_publication_hash": fixture_digest("that day's publication"),
        "position_basis": "CONDITIONAL_ESTIMATE",
    }
    if done_by == "another-update":  # after its own Task stopped
        updates.did_instead = lambda _: (published, own)
    operations: Any = SimpleNamespace(service=True, research_updates=updates)
    request = {"operation": "RESEARCH_UPDATE_RUN", "update_plan_hash": fixture_digest("a plan")}
    answer = portfolio_operations.execute(
        operations, PortfolioResearchOperationRequest(**request), caller="INSTALLED_AGENT"
    )
    assert (answer["status"], answer["publication_task_id"]) == ("REUSED_EXACT", str(published))
    read = {"operation": "RESEARCH_UPDATE_READBACK", "task_id": str(published)}
    read = read if done_by == "its-own-task" else own
    assert answer["next_requests"] == {"read": read}
    _assert_request(answer["next_requests"]["read"], read)


@pytest.mark.proves("product_host.one_day_asked_twice_is_one_update")
@pytest.mark.parametrize("longer", [False, True], ids=["same-day", "a-day-within"])
def test_a_run_joined_to_a_longer_update_says_how_its_own_day_is_read(longer: bool) -> None:
    """A named date is never answered with another date's positions unsaid."""
    from alphalattice.control.product_host.composition import portfolio_operations
    from alphalattice.interface.local_application.portfolio_research import (
        PortfolioResearchOperationRequest,
    )

    plan = _research_update_plan(fixture_digest("research update authority"))
    later = plan.target + timedelta(days=1)
    began = _asked_again(plan, through=later) if longer else plan
    task = _stopped_task(decision_advancement.task_contract(began), TaskLifecycle.RUNNING)
    sent = SimpleNamespace(
        disposition="JOINED", task_id=task.task_id, lifecycle="RUNNING", answer=dict
    )
    operations: Any = SimpleNamespace(
        service=True,
        research_updates=_planned_run(plan),
        dispatcher=SimpleNamespace(submit=lambda _command: sent),
        workspace_session=SimpleNamespace(
            task_control_registry=SimpleNamespace(task={task.task_id: task}.__getitem__)
        ),
    )
    request = {"operation": "RESEARCH_UPDATE_RUN", "update_plan_hash": plan.content_hash}
    answer = portfolio_operations.execute(
        operations, PortfolioResearchOperationRequest(**request), caller="INSTALLED_AGENT"
    )
    assert (answer["status"], answer["task_id"]) == ("REUSED_IN_FLIGHT", str(task.task_id))
    said = answer.get("detail", "")
    assert bool(said) is longer
    assert not longer or (str(plan.target) in said and str(later) in said and "run again" in said)


@pytest.mark.proves("product_host.a_task_overtaken_in_the_queue_ends_by_name")
@pytest.mark.parametrize(
    "code",
    [
        "portfolio_calibration.stale_plan",
        "portfolio_update.parent_advanced",
        "portfolio_update.source_changed_before_seal",
        "portfolio_update.market_snapshot_changed",
    ],
)
def test_a_calibration_or_book_update_overtaken_in_the_queue_ends_by_name(code, monkeypatch):
    """What another update moved is no unknown error: the Task stops at once, its words say that
    nothing was lost and to plan again, and any other error is still raised."""
    from alphalattice.control.product_host.composition import (
        portfolio_updates,
        strategy_calibration,
        task_recovery,
    )

    if code.startswith("portfolio_calibration."):
        owner: Any = object.__new__(strategy_calibration.StrategyCalibrationApplication)
        owner._source = lambda _binding: "moved"
        plan: Any = SimpleNamespace(binding=None, source_hash="planned", plan_hash="plan")
        stopped = owner.execute_step(plan, strategy_calibration.STAGES[0], lambda _stage: "")
    else:
        held = "advanced" if code.endswith("parent_advanced") else "parent"
        moved = "moved" if "source_changed" in code else "planned"
        plan = SimpleNamespace(checkpoint_hash="book", parent_hash="parent", source_hash="planned")
        plan.raw_market_hash = plan.market_hash = "planned"
        plan.strategy_package_id = plan.observed_through = None
        owner = object.__new__(portfolio_updates.PortfolioUpdateApplication)
        owner.session = SimpleNamespace(workspace=None)
        owner.history = lambda _hash: (SimpleNamespace(content_hash=held),)
        owner._checkpoint = owner._plan_of = lambda _task: plan
        owner._market = lambda *_: SimpleNamespace(content_hash="corrected")
        owner.continued_market = lambda raw, _previous: raw
        monkeypatch.setattr(
            portfolio_updates, "workspace_score_source_identity", lambda _workspace: moved
        )
        stage = portfolio_updates.STAGES[code.endswith("market_snapshot_changed")]
        step: Any = {"task": None, "execution": None}
        stopped = owner.execute_stage(**step, work_item=SimpleNamespace(stage_id=stage))
        with pytest.raises(ValueError, match=r"portfolio_update\.stage_unknown"):
            owner.execute_stage(**step, work_item=SimpleNamespace(stage_id="another"))
    assert (stopped.disposition.value, stopped.failure_code) == ("BLOCKED", code)
    words = task_recovery.stop_detail("portfolio", code, "TASK")
    assert "Nothing was lost" in words and "Plan the same work again" in words


def _asked_again(plan, through=None, **changed):
    """The plan as another asker seals it a moment later: of the same day, or `through` a later
    one that decides this one's day first."""
    data = plan.data_plan
    held = {
        name: getattr(data.request, name)
        for name in inspect.signature(type(data.request).create).parameters
    }
    held["requested_at"] += timedelta(seconds=1)
    if through is not None:
        held["target_market_session"] = through
        days = (*plan.decision_sessions, through)
        changed |= {"target": through, "decision_sessions": days, "score_sessions": days}
    request = type(data.request).create(**held)
    fields = {n: getattr(data, n) for n in type(data).model_fields if n != "content_hash"}
    data = type(data).seal(**{**fields, "request": request})
    fields = {n: getattr(plan, n) for n in type(plan).model_fields if n != "content_hash"}
    return type(plan).create(**{**fields, "data_plan": data, **changed})


@pytest.mark.proves("product_host.one_day_asked_twice_is_one_update")
def test_a_day_the_update_under_way_decides_on_its_way_is_asked_of_no_second_one():
    """The Host's daily goes through the newest close while an agent asks for the day before it:
    the longer one does that day too. The longer one is never answered by the shorter, nor a day
    by an update of another history."""
    day = _research_update_plan(fixture_digest("research update authority"))
    longer = _asked_again(day, through=day.target + timedelta(days=1))
    other = _asked_again(longer, parent_hash=fixture_digest("another day stands published"))
    asked = {
        name: decision_advancement.task_contract(plan)[0]
        for name, plan in {"day": day, "longer": longer, "other": other}.items()
    }
    does = decision_advancement._does_the_day
    assert does(asked["longer"], asked["day"]) and does(asked["day"], asked["day"])
    assert not does(asked["day"], asked["longer"])
    assert not does(asked["other"], asked["day"])


@pytest.mark.proves("product_host.one_day_asked_twice_is_one_update")
def test_only_the_time_of_asking_is_left_out_of_what_an_update_asks():
    """Two plans of one day differ in four fields, and every other field is a difference."""
    plan = _research_update_plan(fixture_digest("research update authority"))
    envelope = decision_advancement.task_contract(plan)[0]
    again = decision_advancement.task_contract(_asked_again(plan))[0]
    asked = decision_advancement._work_asked(envelope)
    assert again.input_hash != envelope.input_hash
    assert decision_advancement._work_asked(again) == asked

    def leaves(value: Any, path: tuple[Any, ...] = ()) -> Iterator[tuple[Any, ...]]:
        nested = value.items() if isinstance(value, dict) else ()
        if isinstance(value, list | tuple):
            nested = enumerate(value)
        inner = [leaf for key, item in nested for leaf in leaves(item, (*path, key))]
        yield from inner or [path]

    left_out = set()
    for path in leaves(envelope.payload["plan"]):
        changed = json.loads(json.dumps(envelope.payload["plan"]))
        holder = changed
        for key in path[:-1]:
            holder = holder[key]
        holder[path[-1]] = "another"
        other: Any = SimpleNamespace(payload={"plan": changed})
        if decision_advancement._work_asked(other) == asked:
            left_out.add(path)
    assert left_out == {
        ("content_hash",),
        ("data_plan", "content_hash"),
        ("data_plan", "request", "request_hash"),
        ("data_plan", "request", "requested_at"),
    }


@pytest.mark.proves("product_host.one_day_asked_twice_is_one_update")
@pytest.mark.parametrize("seen_before_the_lock", [True, False], ids=["seen", "at-once"])
@pytest.mark.parametrize("longer", [False, True], ids=["same-day", "a-day-within"])
@pytest.mark.parametrize("lifecycle", list(TaskLifecycle), ids=lambda state: state.value)
def test_one_day_asked_twice_joins_only_the_update_under_way(
    tmp_path, monkeypatch, lifecycle, longer, seen_before_the_lock
):
    """The second asker is answered by the update queued or running, though that one has already
    moved the data; one that ended, stopped or was asked to stop is never joined."""
    app, plan, updates, _data, _checkpoint = _planned_update(tmp_path, monkeypatch)
    began = _asked_again(plan, through=plan.target + timedelta(days=1)) if longer else plan
    first = _stopped_task(decision_advancement.task_contract(began), lifecycle)
    new = SimpleNamespace(task_id=uuid4(), lifecycle=TaskLifecycle.QUEUED)

    def admit(*, same_work, **_sealed):
        """As the registry asks each Task inside its own transaction."""
        joined = same_work(first)
        return SimpleNamespace(record=first if joined else new, duplicate_active=joined)

    updates.session.task_control_registry = SimpleNamespace(
        tasks=lambda: [first] if seen_before_the_lock else [],
        duplicate_admission=lambda **_sealed: None,
        admit=admit,
        recovery_links=lambda: (),
        record_recovery_link=Mock(),
    )
    under_way = lifecycle in (TaskLifecycle.QUEUED, TaskLifecycle.RUNNING)
    app._require = app._fresh = lambda _plan: None
    data_now = "moved" if under_way and seen_before_the_lock else plan.data_plan.before
    monkeypatch.setattr(decision_advancement, "read_workspace_inputs", lambda *_: data_now)
    answer = app.admit(_asked_again(plan))
    assert (answer.task_id, answer.joined) == (
        first.task_id if under_way else new.task_id,
        under_way,
    )


@pytest.mark.parametrize("preprocess", [False, True])
def test_a_stopped_feature_build_retains_its_authored_definition(tmp_path, preprocess):
    """Control: Stopped feature build retains its authored definition."""
    from alphalattice.control.product_host.research_authoring.feature_research import (
        CATEGORY,
        ResearchFeatureDefinitions,
    )
    from alphalattice.foundation.feature_engine.catalog.contracts import FeatureCatalog
    from alphalattice.foundation.feature_engine.catalog.research import (
        ResearchFeatureChange,
        plan_research_feature_change,
    )
    from alphalattice.foundation.feature_engine.catalog.service import FeatureCatalogCrudPlanner
    from alphalattice.foundation.feature_engine.producers.factors.catalog import (
        default_extension_kernel_registry,
    )
    from alphalattice.foundation.feature_engine.producers.factors.formula import (
        formula_specification,
    )

    catalog = FeatureCatalog.load()
    base = FeatureCatalogCrudPlanner(default_extension_kernel_registry()).revision(catalog)
    specification = formula_specification(
        catalog.factors[0].model_copy(
            update={
                "factor_id": "v615_formula",
                "formula_ref": "factor.formula",
                "formula": "-(close / lag(close, 5) - 1)",
                "lag_sessions": 0,
                "core_anchor": False,
            }
        )
    )
    document = {
        "input_binding_hash": fixture_digest("input binding"),
        "base_revision_hash": base.revision_hash,
        "edits": [
            {
                "operation": "CREATE",
                "factor_id": "v615_formula",
                "specification": specification.model_dump(mode="json"),
                "preprocessing_recipe": "ROBUST_SECTOR_NEUTRAL_Z",
            }
        ],
        "reason": "Keep this authored declaration after a rebuilt ledger",
    }
    plan = plan_research_feature_change(
        catalog=catalog,
        base=base,
        source_panel_snapshot_hash=fixture_digest("source panel snapshot"),
        request=ResearchFeatureChange.model_validate_json(json.dumps(document)),
    )
    definitions = ResearchFeatureDefinitions(tmp_path)
    definitions.store.publish_json(
        category=CATEGORY,
        content_hash=plan.plan_hash,
        payload=plan.model_dump(mode="json"),
    )
    payload = {
        "sessions_hash": fixture_digest("sessions"),
        "listing_ids_hash": fixture_digest("listing ids"),
        "definition_plan_hash": plan.plan_hash,
        "input_binding_hash": fixture_digest("input binding"),
        "implementation_hash": fixture_digest("implementation"),
        "source_projection_hash": fixture_digest("source projection"),
        "caller": "INSTALLED_AGENT",
        **({"purpose": "PREPROCESS_VALUES"} if preprocess else {}),
    }
    task = _stopped_task(feature_research._contract(payload))
    app = feature_research.ResearchFeatureBuildApplication(
        SimpleNamespace(workspace=tmp_path),
        clock=lambda: datetime(2026, 10, 2, tzinfo=UTC),
    )
    _assert_request(
        app.replan_request(task),
        {
            "operation": "FEATURE_CATALOG_PLAN",
            "feature_document": plan.request.model_dump(mode="json"),
        },
    )


@pytest.mark.parametrize("default_selection", [False, True])
def test_a_stopped_book_retains_its_controls_window_and_admitted_package(
    tmp_path, default_selection
):
    """regression (TE12): a durable book's complete public declaration round-trips,
    freezing the admitted package when the original request used a workspace default."""
    from alphalattice.interface.local_application.portfolio_research import spec_from_document
    from alphalattice.investment.portfolio_strategy_lab.application.contracts import (
        WORKSPACE_DEFAULT_STRATEGY_PACKAGE_ID,
        PortfolioResearchSpec,
    )
    from tests.portfolio_strategy_lab.local_web_support import TEST_PACKAGE, _harness

    spec = PortfolioResearchSpec.create(
        strategy_package_id=WORKSPACE_DEFAULT_STRATEGY_PACKAGE_ID
        if default_selection
        else TEST_PACKAGE.strategy_id,
        top_k=35,
        tranches=3,
        exit_rank=70,
        cost_bps_per_side="7.5",
        study_start=date(2024, 1, 2),
        study_end=date(2024, 2, 1),
    )
    with _harness(tmp_path) as harness:
        planned = harness.application.plan(spec)
        admitted = harness.application.admit(spec=spec, planned=planned)
        original = harness.session.task_control_registry.task(admitted.task_id)
        task = _stopped_task((original.input, original.goal, original.plan))
        request = harness.application.replan_request(task)
        _assert_request(
            request,
            {
                "operation": "PLAN",
                "spec": {
                    "strategy_package_id": TEST_PACKAGE.strategy_id,
                    "score_source_mode": "HISTORICAL_ARRAY_REPLAY",
                    "top_k": "35",
                    "tranches": "3",
                    "exit_rank": "70",
                    "weight_rule": spec.weight_rule,
                    "cost_bps_per_side": "7.5",
                    "secondary_benchmark_view": spec.secondary_benchmark_view,
                    "report_unit": spec.report_unit,
                    "study_start": "2024-01-02",
                    "study_end": "2024-02-01",
                },
            },
        )
        reopened = spec_from_document(request["spec"])
        assert reopened.strategy_package_id == TEST_PACKAGE.strategy_id
        assert reopened.model_dump(mode="json", exclude={"spec_hash", "strategy_package_id"}) == (
            spec.model_dump(mode="json", exclude={"spec_hash", "strategy_package_id"})
        )
        assert harness.resolver.numerical_calls == 0


def test_a_training_replan_refuses_an_ambiguous_component_selection(tmp_path):
    """A retained training Task cannot choose one component from an ambiguous selection."""
    manifest = ResearchWorkspaceManifest.create(
        workspace_id="s1-workspace",
        default_strategy_package_id=None,
        default_score_source_mode=None,
        strategy_artifacts=(),
        strategy_installation="NOT_INSTALLED",
    )
    plan = model_training.ModelTrainingInputPlan.create(
        workspace_id="s1-workspace",
        workspace_manifest_hash=model_training.manifest_fields_hash(
            manifest, model_training.PLAN_FIELDS
        ),
        input_id="s1-input",
        input_binding_hash=fixture_digest("input binding"),
        component_ids=("G2_R0_TREND", "G6_R0_FAST_REBOUND"),
        listing_count=50,
        source_session_count=252,
        implementation_hash=fixture_digest("implementation"),
    )
    task = _stopped_task(model_training._task_contract(plan, "INSTALLED_AGENT"))
    app = model_training.ModelTrainingInputApplication(
        SimpleNamespace(workspace=tmp_path),
        clock=lambda: datetime(2026, 10, 2, tzinfo=UTC),
    )
    with pytest.raises(ValueError, match=r"model_training\.component_selection_invalid"):
        app.replan_request(task)


@pytest.mark.parametrize(
    "owner",
    [
        "workspace_preparation",
        "feature_research",
        "research_input",
        "research_strategy",
        "workspace_data_update",
        "model_training",
    ],
)
@pytest.mark.parametrize("suffix", [None, "", "invalid-task"])
def test_an_admission_refusal_names_its_blocking_task_and_offers_read_and_wait(owner, suffix):
    """Only a valid blocking Task supplies read/wait requests across the saved-answer seam."""
    suffix = str(uuid4()) if suffix is None else suffix
    code = f"{owner}.finish_or_recover_existing_task" + (f":{suffix}" if suffix else "")
    refused = CommandSubmission(
        command_kind=owner,
        disposition="REFUSED_INVALID_COMMAND",
        submitted_at=datetime(2026, 10, 2, tzinfo=UTC),
        refusal_detail=code,
    ).answer()
    expected = dict(
        status="REFUSED_INVALID_COMMAND", task_id=None, lifecycle=None, failure_code=code
    )
    if suffix not in ("", "invalid-task"):
        expected["blocking_task_id"] = suffix
        expected["next_requests"] = {
            "read": {"operation": "STATUS", "task_id": suffix},
            "wait": {"operation": "STATUS", "task_id": suffix, "wait_seconds": 20},
        }
    assert refused == expected
    for request in refused.get("next_requests", {}).values():
        _assert_request(request, request)


def test_a_stopped_tasks_answer_offers_its_way_on_never_a_wait_on_it() -> None:
    """requirement (answer truth): an answer about a BLOCKED, CANCELLED or RECOVERY_REQUIRED Task
    offers its way on; a wait or wake on that Task, or no offer at all, is refused."""
    from alphalattice.interface.local_application.answers import stopped_problem

    task = str(uuid4())
    wait = {"operation": "STATUS", "task_id": task, "wait_seconds": 20}
    wake = {"operation": "WAKE_REGISTER", "task_id": task}
    way = {"operation": "WORKSPACE_PREPARE_PLAN", "recovery_task_id": task}

    def asked(lifecycle: str, **offers: object) -> str | None:
        return stopped_problem({"task_id": task, "lifecycle": lifecycle, "next_requests": offers})

    assert asked("BLOCKED", wait=wait) and asked("CANCELLED", w=wake) and asked("RECOVERY_REQUIRED")
    assert asked("BLOCKED", replan=way) is None and asked("RUNNING", wait=wait) is None
    assert asked("CANCELLED") is None  # a cancel was the request: it needs no way on
    # The Task's record outranks an answer that names no state, as a refusal's blocker does.
    assert stopped_problem({"blocking_task_id": task, "next_requests": {"wait": wait}}, "BLOCKED")


def test_an_offer_sent_back_as_it_stands_is_admitted_and_keeps_the_first_uses_date(
    truth_check,
) -> None:
    """requirement (answer truth): a recovery-bound offer sent back verbatim is never refused as
    not offered, and an update of a dated first use's own strategy keeps that date."""
    task = str(uuid4())
    record = SimpleNamespace(lifecycle=SimpleNamespace(value="BLOCKED"))
    named = SimpleNamespace(target_date=date(2026, 10, 10))
    goal = SimpleNamespace(goal_id=uuid4(), declaration=named)
    kept = [{"held_update": {"package": "BAL"}}]  # the strategy this first use serves
    host = SimpleNamespace(
        replans=lambda: {
            "prep": SimpleNamespace(
                preview="WORKSPACE_PREPARE_PLAN", admitting="WORKSPACE_PREPARE_CONFIRM"
            )
        },
        workspace_session=SimpleNamespace(
            task_control_registry=SimpleNamespace(task=lambda _: record)
        ),
        goals=SimpleNamespace(
            first_use=lambda: goal,
            first_use_delegation=lambda _: {"active": True},
            store=SimpleNamespace(first_use_attributed=lambda _: kept),
        ),
    )

    def answer(digit: str, **update: object) -> dict[str, object]:
        replan = {"operation": "WORKSPACE_PREPARE_PLAN", "recovery_task_id": task}
        update = {"operation": "RESEARCH_UPDATE_PLAN", "strategy_package_id": "BAL", **update}
        offers = {
            "replan": {**replan, "recovery_task_hash": fixture_digest(("recovery offer", digit))},
            "update": update,
        }
        return {"task_id": task, "lifecycle": "BLOCKED", "next_requests": offers}

    code = "portfolio_research.recovery_request_not_offered"
    planted = list(truth_check(host, "STATUS", answer("a"), lambda _: {"failure_code": code}))
    assert [line.rsplit(" ", 1)[-1] for line in planted] == [code, "date"]
    dated = answer("b", observed_through="2026-10-09")
    beside = answer("c", strategy_package_id="ANOTHER")  # a person's own, which keeps no date of it
    for held in (dated, beside):
        assert list(truth_check(host, "STATUS", held, lambda _: {"status": "PLANNED"})) == []


def test_a_full_training_plan_keeps_its_hash_and_a_light_one_names_its_lifecycle() -> None:
    """A FULL training plan keeps its existing hash, while a LIGHT plan names its lifecycle."""
    from alphalattice.capabilities.domain_contracts.identity import canonical_hash

    fields = dict(
        workspace_id="s1-workspace",
        workspace_manifest_hash=fixture_digest("workspace manifest"),
        input_id="s1-input",
        input_binding_hash=fixture_digest("input binding"),
        component_ids=("G6_R0_FAST_REBOUND",),
        listing_count=50,
        source_session_count=252,
        implementation_hash=fixture_digest("implementation"),
    )
    before = model_training.ModelTrainingInputPlan.create(**fields)
    named = model_training.ModelTrainingInputPlan.create(**fields, model_lifecycle="FULL")
    light = model_training.ModelTrainingInputPlan.create(**fields, model_lifecycle="LIGHT")
    assert named == before and before.plan_hash == canonical_hash(fields)
    assert "model_lifecycle" not in before.model_dump(mode="json")
    assert light.plan_hash != before.plan_hash
    assert light.model_dump(mode="json")["model_lifecycle"] == "LIGHT"
    assert (
        model_training.ModelTrainingInputPlan.model_validate(light.model_dump(mode="json")) == light
    )


def test_recovery_provenance_is_paired_typed_and_worded() -> None:
    """A recovery request retains its source pair or refuses it by its own code."""

    from alphalattice.interface.local_application.cli_contract import refusal_words
    from alphalattice.interface.local_application.portfolio_research import (
        PortfolioResearchOperationRequest,
        PortfolioResearchRequestDocument,
    )

    source = UUID(int=83)
    source_hash = fixture_digest("recovery source task")
    context = {"recovery_task_id": str(source), "recovery_task_hash": source_hash}
    document = PortfolioResearchRequestDocument.model_validate(
        {"operation": "WORKSPACE_PREPARE_PLAN", **context}
    )
    request = document.to_operation_request()
    assert request.recovery_task_id == source and request.recovery_task_hash == source_hash
    assert (
        PortfolioResearchRequestDocument(operation="WORKSPACE_PREPARE_PLAN").recovery_task_id
        is None
    )
    for field in context:
        with pytest.raises(ValueError, match=r"portfolio_research\.recovery_context_pair_required"):
            PortfolioResearchRequestDocument.model_validate(
                {"operation": "WORKSPACE_PREPARE_PLAN", field: context[field]}
            )
    with pytest.raises(ValueError, match=r"portfolio_research\.recovery_task_id_invalid"):
        PortfolioResearchOperationRequest(
            operation="WORKSPACE_PREPARE_PLAN",
            recovery_task_id="not-a-task",
            recovery_task_hash=source_hash,
        )  # type: ignore[arg-type]
    for code in (
        "portfolio_research.recovery_context_pair_required",
        "portfolio_research.recovery_task_id_invalid",
        "portfolio_research.recovery_request_not_offered",
    ):
        words = refusal_words(code)
        assert "recovery" in words["detail"]
        assert words["next_action"] == "READ_THE_TASK_AND_CONFIRM_AGAIN"


@pytest.mark.proves("composition.a_decision_record_is_hashed_once_in_its_stage")
def test_a_decision_record_is_hashed_once_in_its_stage(monkeypatch):
    """requirement: a decision record made and read back in a stage is hashed once there, read
    elsewhere in full, and refused by name when changed; its identity, its defaulted purpose
    included, is the canonical hash of its JSON."""
    from alphalattice.capabilities.domain_contracts.identity import canonical_hash

    hashed = Mock(wraps=canonical_hash)
    monkeypatch.setattr(sealing, "canonical_hash", hashed)
    monkeypatch.setattr(decision_advancement, "canonical_hash", hashed)
    model, refused = decision_advancement.OwnMoveSuccessor, r"research_update\.identity_invalid"
    names = ("plan_hash", "from_checkpoint_hash", "to_checkpoint_hash", "cycle_id", "owner_task")
    values = {name: name for name in names} | {"reason": "r", "added_listing_ids": ("L1",)}
    with stage_digests():
        record = model.create(**values)
        assert model.model_validate_json(record.model_dump_json()) == record
        assert hashed.call_count == 1
        changed = record.model_dump(mode="json") | {"owner_task": "other"}
        with pytest.raises(ValidationError, match=refused):
            model.model_validate(changed)
    draft = model.model_construct(**values).model_dump(mode="json", exclude={"content_hash"})
    assert record.content_hash == canonical_hash(draft) and "purpose" in draft
    hashed.reset_mock()
    assert model.model_validate_json(record.model_dump_json()) == record
    assert hashed.call_count == 1
    with pytest.raises(ValidationError, match=refused):
        model.model_validate(changed)
