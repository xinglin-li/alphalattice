"""The research strategy's controls: each missing component's first step, the Risk study's, and
the plan's declaration once its parents are determined."""

from __future__ import annotations

from contextlib import nullcontext
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest

from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.control.product_host.composition.research_workspace import (
    ResearchWorkspaceManifest,
    manifest_fields_hash,
    publish_research_workspace_manifest,
    read_research_workspace_manifest,
)
from alphalattice.control.product_host.data_preparation import research_strategy
from alphalattice.control.product_host.data_preparation.research_strategy import (
    ResearchStrategyPlan,
    ResearchStrategyPreparation,
)
from alphalattice.control.product_host.research_authoring.frozen_portfolio import (
    FrozenPortfolioPreparationRequest,
)
from alphalattice.control.task_control.contracts import TaskLifecycle
from alphalattice.investment.portfolio_strategy_lab.policies.installed_strategies import (
    FROZEN_RESEARCH_BOOK_RECIPES,
)

RISK = {
    "lifecycle": "SUCCEEDED",
    "kind": "risk.covariance-development",
    "sessions": {"start": "2020-01-02", "end": "2026-09-10"},
}
"""A completed Risk study wide enough for any window below."""
RISK_TASK = "00000000-0000-4000-8000-000000000001"


def _owner(tmp_path: Path, studies: list[dict[str, Any]]) -> ResearchStrategyPreparation:
    publish_research_workspace_manifest(tmp_path, ResearchWorkspaceManifest.research_only("fwd"))
    return ResearchStrategyPreparation(
        SimpleNamespace(workspace=tmp_path),  # type: ignore[arg-type]
        clock=lambda: datetime(2026, 10, 2, tzinfo=UTC),
        read_experiment=lambda _task: {},
        list_experiments=lambda: {"experiments": studies},
    )


def _alpha(component: str, **fields: object) -> dict[str, object]:
    return {
        "lifecycle": "SUCCEEDED",
        "kind": "alpha.model-development",
        "component_recipe_id": component,
        **fields,
    }


@pytest.mark.parametrize("taken", [True, False], ids=["resumed", "still-stopped"])
@pytest.mark.proves("product_host.strategy_preparation_reports_only_its_own_resume")
def test_a_preparation_reports_in_flight_only_when_its_task_was_taken(tmp_path, monkeypatch, taken):
    """Confirmation uses its Task's own resume result."""
    owner = _owner(tmp_path, [])
    tasks = []
    plan = ResearchStrategyPlan.create(
        workspace_manifest_hash=manifest_fields_hash(
            read_research_workspace_manifest(tmp_path), research_strategy.PLAN_FIELDS
        ),
        request=FrozenPortfolioPreparationRequest(
            input_binding_hash=canonical_hash({"input": "fixture"}),
            alpha_task_ids=(UUID(int=2),),
            risk_task_id=UUID(int=3),
        ),
        implementation_hash=research_strategy.implementation_hash(),
    )

    def admit(*, input_envelope, goal, plan, observed_at):
        task = SimpleNamespace(
            task_kind=research_strategy.TASK_KIND,
            task_id=UUID(int=1),
            lifecycle=TaskLifecycle.RECOVERY_REQUIRED,
            input=input_envelope,
            goal=goal,
            plan=plan,
        )
        tasks.append(task)
        return SimpleNamespace(record=task)

    owner.session.mutation_gate = SimpleNamespace(hold=nullcontext)
    owner.session.task_control_registry = SimpleNamespace(
        tasks=lambda: tuple(tasks), admit=admit, submitted_by=lambda _task: None
    )
    owner.admit(plan, "EXTERNAL_AUTOMATION")
    (task,) = tasks
    monkeypatch.setattr(
        owner, "readback", lambda task_id: {"status": "RECOVERY_REQUIRED", "task_id": str(task_id)}
    )

    def resume(commands, *, only_task_id):
        assert tuple(commands) == (research_strategy.TASK_KIND,)
        assert only_task_id == task.task_id
        return (task.task_id,) if taken else ()

    answer = owner.prepare(
        plan.plan_hash, caller="EXTERNAL_AUTOMATION", dispatcher=SimpleNamespace(resume=resume)
    )
    assert answer["task_id"] == str(task.task_id)
    assert answer["status"] == ("REUSED_IN_FLIGHT" if taken else "RECOVERY_REQUIRED")


def test_strategy_controls_offer_each_missing_components_first_step(tmp_path: Path) -> None:
    """regression (a fresh workspace found no way to its components): each missing component
    offers its first step, the input left to choose, a calibrated one listed first; a component a
    study holds is not missing."""
    studies: list[dict[str, Any]] = []
    owner = _owner(tmp_path, studies)
    controls = owner.controls()
    required = controls["required_components"]
    missing = controls["missing_components"]
    calibrated = {
        v.component_id
        for recipe in FROZEN_RESEARCH_BOOK_RECIPES
        for v in recipe.components
        if v.weight_rule == "mu.iv0"
    }
    assert sorted(missing) == required and missing[0] in calibrated
    for component in required:
        assert controls["next_requests"][f"component:{component}"] == {
            "operation": "MODEL_TRAINING_INPUT_PLAN",
            "research_input_id": None,
            "component_id": component,
        }
    studies.append(_alpha(missing[0]))
    again = owner.controls()
    assert again["missing_components"] == missing[1:]
    assert f"component:{missing[0]}" not in again["next_requests"]
    assert again["next_requests"]["plan"]["operation"] == "RESEARCH_STRATEGY_PLAN"
    assert again["risk_windows"] == []
    assert again["next_requests"]["risk"] == {
        "operation": "EXPERIMENT_CONTROLS",
        "research_input_id": None,
        "experiment_kind": "risk.return-surface",
    }
    studies.append(RISK)
    assert "risk" not in owner.controls()["next_requests"]


def test_strategy_controls_offer_the_risk_study_until_one_covers_the_window(
    tmp_path: Path,
) -> None:
    """requirement: the Risk study's controls are offered until a completed Risk study covers
    the window a calibrated Alpha study names; no window is known before one completes."""
    studies: list[dict[str, Any]] = []
    owner = _owner(tmp_path, studies)
    controls = owner.controls()
    assert controls["risk_windows"] == []
    assert controls["next_requests"]["risk"] == {
        "operation": "EXPERIMENT_CONTROLS",
        "research_input_id": None,
        "experiment_kind": "risk.return-surface",
    }
    studies.append(RISK)
    assert "risk" not in owner.controls()["next_requests"]


def _history_covers(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The input's calendar and the Risk study's returns reach far enough before the first
    formation."""
    history = tuple(date(2015, 1, 1) + timedelta(days=day) for day in range(4300))
    monkeypatch.setattr(
        research_strategy, "read_factor_bundle", lambda *_args: SimpleNamespace(sessions=history)
    )
    monkeypatch.setattr(research_strategy, "risk_return_surface", lambda *_: (tmp_path, history))
    monkeypatch.setattr(
        research_strategy.CausalRiskReturnReader, "available_sessions", lambda _self, axis: axis
    )


@pytest.mark.parametrize(
    ("risk_kind", "live_risk"),
    [
        pytest.param("risk.covariance-development", False, id="completed-covariance"),
        pytest.param("risk.covariance-development", True, id="live-covariance-sealed-returns"),
        pytest.param("risk.return-surface", False, id="completed-return-preparation"),
    ],
)
def test_strategy_controls_fill_the_plan_once_its_parents_are_determined(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, risk_kind: str, live_risk: bool
) -> None:
    """requirement (fewer agent steps): one completed study per component and one Risk study
    covering the calibrated study's window, on one input, fill the plan's declaration
    and let it seal its output directory."""
    _history_covers(tmp_path, monkeypatch)
    studies: list[dict[str, Any]] = []
    owner = _owner(tmp_path, studies)
    required = owner.controls()["required_components"]
    window = {"start": "2023-01-03", "end": "2026-06-30"}
    binding = canonical_hash({"input": "fixture"})
    alpha_tasks = [str(UUID(int=index + 1)) for index in range(len(required))]
    studies.extend(
        _alpha(c, task_id=task, input_binding_hash=binding, sessions=window)
        for c, task in zip(required, alpha_tasks, strict=True)
    )
    risk = {
        **RISK,
        "kind": risk_kind,
        "task_id": RISK_TASK,
        "input_binding_hash": binding,
        "research_lane": "PROMOTION",
        **({"lifecycle": "RUNNING"} if live_risk else {}),
    }
    studies.append(risk)
    if live_risk:
        completed_read = owner.read_experiment

        def unpublished(_task_id: UUID) -> dict[str, Any]:
            raise ValueError("research_experiment.not_published")

        owner.read_experiment = unpublished
        assert owner.controls()["next_requests"]["plan"]["experiment_document"] is None
        owner.live_risk_returns = lambda task_id, binding_hash: (
            (tmp_path, binding) if str(task_id) == RISK_TASK and binding_hash == binding else None
        )
    filled = owner.controls()
    assert filled["risk_windows"]
    declaration = filled["next_requests"]["plan"]["experiment_document"]
    assert declaration == {
        "input_binding_hash": binding,
        "alpha_task_ids": alpha_tasks,
        "risk_task_id": RISK_TASK,
    }
    owner.session.task_control_registry = SimpleNamespace(
        task=lambda task_id: SimpleNamespace(
            lifecycle=TaskLifecycle(risk["lifecycle"])
            if str(task_id) == RISK_TASK
            else TaskLifecycle.SUCCEEDED
        ),
        tasks=lambda: (),
    )
    if risk_kind == "risk.return-surface":
        assert "risk" not in filled["next_requests"]
        assert filled["next_requests"]["covariance"] == {
            "operation": "EXPERIMENT_CONTROLS",
            "research_input_id": None,
            "experiment_kind": "risk.covariance-development",
        }
        risk["lifecycle"] = "RUNNING"
        with pytest.raises(ValueError, match=r"^research_strategy\.completed_parent_required$"):
            owner.plan(declaration)
        risk["lifecycle"] = "SUCCEEDED"
    answer = owner.plan(declaration)
    plan = owner.last_plan
    assert plan is not None and answer["plan_hash"] == plan.plan_hash
    request_hex = canonical_hash(answer["declaration"]).split(":", 1)[1]
    assert plan.artifact_root_relative == f"artifacts/research-strategy-inputs/blake3-{request_hex}"
    if live_risk:
        with pytest.raises(ValueError, match="portfolio_risk_authority_retired"):
            owner._promoted_book_parent(
                {RISK_TASK: risk},
                UUID(RISK_TASK),
                "risk.covariance-development",
                "research_strategy.portfolio_risk_authority_retired",
            )
        pending = SimpleNamespace(
            task_kind="research_experiment",
            task_id=UUID(RISK_TASK),
            lifecycle=TaskLifecycle.RUNNING,
        )
        owner.session.mutation_gate = SimpleNamespace(hold=nullcontext)
        registry = owner.session.task_control_registry
        registry.tasks = lambda: (pending,)
        registry.submitted_by = lambda _task: None
        registry.admit = lambda **_values: SimpleNamespace(
            record=SimpleNamespace(task_id=UUID(int=100), lifecycle=TaskLifecycle.QUEUED)
        )
        listed_returns = owner.live_risk_returns
        owner.live_risk_returns = lambda *_: None
        with pytest.raises(ValueError, match="finish_or_recover_existing_task"):
            owner.admit(plan, "HUMAN")
        owner.live_risk_returns = listed_returns
        assert owner.admit(plan, "HUMAN").task_id == UUID(int=100)
        pending.task_id = UUID(int=101)
        with pytest.raises(ValueError, match="finish_or_recover_existing_task"):
            owner.admit(plan, "HUMAN")
        registry.tasks = lambda: ()
        risk["lifecycle"] = "SUCCEEDED"
        owner.read_experiment = completed_read
        assert owner.plan(declaration)["plan_hash"] == plan.plan_hash


FACTORS = ("mom_21", "vol_63")


def _study(task: str, **changed: object) -> dict[str, object]:
    """A completed, promoted model-development study as the listing records it."""
    from alphalattice.investment.alpha_research.scores.product_recipe import (
        PRODUCT_ESTIMATOR_POINT,
    )

    return {
        "task_id": task,
        "lifecycle": "SUCCEEDED",
        "kind": "alpha.model-development",
        "research_lane": "PROMOTION",
        "program_hash": canonical_hash({"study": task}),
        "model_adapter_id": "dynamic_panel_lightgbm",
        "model_parameters": PRODUCT_ESTIMATOR_POINT.model_dump(exclude={"kind", "adapter_id"}),
        "factor_ids": list(FACTORS),
        "target_recipe_id": "CROSS_SECTIONAL_TOTAL_RETURN_STD_Z",
        **changed,
    }


@pytest.mark.proves("product_host.strategy_controls_offer_each_promoted_study")
def test_strategy_controls_offer_each_promoted_study_as_a_strategy_of_its_own(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each promoted study is offered as its own strategy with its next request or its refusal's
    words; the Risk request names each draft's window, and each book's plan takes the Risk study
    covering its own parents' windows."""
    from alphalattice.investment.alpha_research.scores.study_component import study_component_id

    _history_covers(tmp_path, monkeypatch)
    monkeypatch.setattr(research_strategy, "frozen_training_factor_ids", lambda: FACTORS)
    own, other, explored, earlier = (str(UUID(int=index)) for index in (11, 12, 13, 14))
    studies: list[dict[str, Any]] = [
        _study(own),
        _study(other, model_adapter_id="ridge"),
        _study(explored, research_lane="EXPLORATION"),
        _study(earlier),
    ]
    owner = _owner(tmp_path, studies)
    component = study_component_id(str(studies[0]["program_hash"]))
    earlier_component = study_component_id(str(studies[3]["program_hash"]))
    offered = {v["study_task_id"]: v for v in owner.controls()["study_strategies"]}
    assert set(offered) == {own, other, earlier}
    assert offered[own] == {
        "study_task_id": own,
        "component_id": component,
        "next_request": {
            "operation": "MODEL_TRAINING_INPUT_PLAN",
            "research_input_id": None,
            "component_id": component,
        },
    }
    assert offered[other]["refusal"].startswith("alpha_research.study_adapter_not_refittable")
    assert "docs/public-source/verification/extending-workspace.md" in offered[other]["detail"]
    assert offered[other]["next_action"] == "EDIT_DECLARATION_AND_PLAN"
    binding = canonical_hash({"input": "fixture"})
    lifecycle, earlier_lifecycle, earlier_risk = (str(UUID(int=index)) for index in (21, 22, 23))
    window = {"start": "2023-01-03", "end": "2026-06-30"}
    studies.append(
        _alpha(component, task_id=lifecycle, input_binding_hash=binding, sessions=window)
    )
    # An earlier study's window lies before the wide Risk study.
    studies.append(
        _alpha(
            earlier_component,
            task_id=earlier_lifecycle,
            input_binding_hash=binding,
            sessions={"start": "2017-06-01", "end": "2019-06-28"},
        )
    )
    # Drafts alone and no Risk study: the Risk request's windows are each draft's own.
    missing = owner.controls()
    assert [v["alpha_task_id"] for v in missing["risk_windows"]] == [lifecycle, earlier_lifecycle]
    risk_route = missing["next_requests"]["risk"]
    assert risk_route["operation"] == "EXPERIMENT_CONTROLS"
    assert all(
        v["next_request"] == risk_route
        for v in missing["study_strategies"]
        if v["study_task_id"] in {own, earlier}
    )
    # The original book's parents on the wide Risk study, the earlier draft on its own.
    required = missing["required_components"]
    parents = [str(UUID(int=31 + index)) for index in range(len(required))]
    studies.extend(
        _alpha(c, task_id=task, input_binding_hash=binding, sessions=window)
        for c, task in zip(required, parents, strict=True)
    )
    studies.append({**RISK, "task_id": RISK_TASK, "input_binding_hash": binding})
    studies.append(
        {
            **RISK,
            "task_id": earlier_risk,
            "input_binding_hash": binding,
            "sessions": {"start": "2016-01-04", "end": "2019-12-31"},
        }
    )
    controls = owner.controls()
    # The calibrated parents' windows, then each draft's.
    named = [v["alpha_task_id"] for v in controls["risk_windows"]]
    assert named[-2:] == [lifecycle, earlier_lifecycle] and named[:-2]
    assert set(named[:-2]) <= set(parents)
    assert controls["next_requests"]["plan"]["experiment_document"] == {
        "input_binding_hash": binding,
        "alpha_task_ids": parents,
        "risk_task_id": RISK_TASK,
    }
    offered = {v["study_task_id"]: v for v in controls["study_strategies"]}
    declaration = {
        "input_binding_hash": binding,
        "alpha_task_ids": [lifecycle],
        "risk_task_id": RISK_TASK,
    }
    assert offered[own]["next_request"] == {
        "operation": "RESEARCH_STRATEGY_PLAN",
        "experiment_document": declaration,
    }
    assert offered[earlier]["next_request"] == {
        "operation": "RESEARCH_STRATEGY_PLAN",
        "experiment_document": {
            "input_binding_hash": binding,
            "alpha_task_ids": [earlier_lifecycle],
            "risk_task_id": earlier_risk,
        },
    }
    owner.session.task_control_registry = SimpleNamespace(
        task=lambda _: SimpleNamespace(lifecycle=TaskLifecycle.SUCCEEDED),
        tasks=lambda: (),
    )
    assert owner.plan(declaration)["status"] == "PLANNED"
