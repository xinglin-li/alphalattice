"""Which Tasks an admission waits for, asked of the six that have the workspace to themselves.

integration: each owner's own admission runs, over a workspace whose only Task is the one named.
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import nullcontext
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest

from alphalattice.control.product_host.composition import task_kinds
from alphalattice.control.product_host.data_preparation import (
    application,
    feature_research,
    input_capture,
    model_training,
    research_strategy,
)
from alphalattice.control.product_host.maintenance import data_update
from alphalattice.control.task_control.contracts import TaskLifecycle
from alphalattice.interface.local_application.cli_contract import worded_refusal

TEST_SOURCE = "src/alphalattice/control/product_host/composition/task_kinds.py"
HELD = UUID(int=7)
PLAN = SimpleNamespace(
    plan_hash="p",
    input_binding_hash="b",
    predecessor_task_id=None,
    existing_inputs="as they are",
    workspace_manifest=None,
    request=SimpleNamespace(risk_task_id=None),
)
CONTRACT = (object(), object(), object())


class _Admitted(Exception):
    """The owner went on past every Task that stood, and read its clock to admit."""


def _goes_on() -> Any:
    raise _Admitted


def _refusal(admit: Callable[[Any], Any], owner: Any) -> str | None:
    """What the owner's admission is refused with, or nothing where it goes on."""
    try:
        admit(owner)
    except _Admitted:
        return None
    except ValueError as error:
        return str(error)
    raise AssertionError("the admission neither went on nor was refused")


ADMISSIONS: dict[str, tuple[Any, Callable[[Any], Any], dict[str, Any], dict[str, Any]]] = {
    "workspace_data_update": (
        data_update,
        lambda own: data_update.WorkspaceDataUpdateApplication._admit_change(own, PLAN),
        {},
        {"_task_contract": lambda *_: CONTRACT},
    ),
    "feature_research": (
        feature_research,
        lambda own: feature_research.ResearchFeatureBuildApplication.admit(own, {}),
        {"_require": lambda *_: None},
        {"_contract": lambda *_: CONTRACT},
    ),
    "research_input": (
        input_capture,
        lambda own: input_capture.ResearchInputCaptureApplication.admit(own, PLAN),
        {"_source_and_parent": lambda *_: None},
        {"_task_contract": lambda *_: CONTRACT},
    ),
    "model_training": (
        model_training,
        lambda own: model_training.ModelTrainingInputApplication.admit(own, PLAN, "HUMAN"),
        {"_require": lambda *_: SimpleNamespace(experiment_inputs=())},
        {"_task_contract": lambda *_: CONTRACT, "read_factor_bundle": lambda *_: None},
    ),
    "research_strategy": (
        research_strategy,
        lambda own: research_strategy.ResearchStrategyPreparation.admit(own, PLAN, "HUMAN"),
        {"_require": lambda *_: None},
        {"_contract": lambda *_: CONTRACT},
    ),
    "workspace_preparation": (
        application,
        lambda own: application.WorkspacePreparationApplication.confirm(own, "p", caller="HUMAN"),
        {
            "require_confirmation_caller": lambda *_, **__: None,
            "tasks": lambda: (),
            "_planned": lambda _: PLAN,
            "_require": lambda _: SimpleNamespace(experiment_inputs=()),
            "_unready_anchor": lambda _: None,
        },
        {},
    ),
}
"""Each owner's admission by the first word of its refusal: its module, the call, and what of the
owner and of the module stands in for the reads before the Tasks are looked over."""
ENDED = {TaskLifecycle.SUCCEEDED, TaskLifecycle.CANCELLED}


@pytest.mark.proves("product_host.nothing_waits_for_the_work_behind")
@pytest.mark.parametrize("owner", ADMISSIONS, ids=str)
def test_an_admission_waits_for_no_work_that_makes_way(
    owner: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Over every kind and state: the two kinds a Host reads behind the person's own work refuse
    nothing in any state; another kind is waited for until it has ended, and a preparation waits for
    a blocked one too. What is refused names the Task and offers its read and its wait."""
    module, admit, own, stands_in = ADMISSIONS[owner]
    if hasattr(module, "require_no_pending_cleanup"):
        monkeypatch.setattr(module, "require_no_pending_cleanup", lambda _: None)
    for name, value in stands_in.items():
        monkeypatch.setattr(module, name, value)
    refused = dict[tuple[str, TaskLifecycle], str]()
    behind = (task_kinds.REPORTED_FIGURES_TASK_KIND, task_kinds.YEARS_BEHIND_TASK_KIND)
    for kind in (*behind, task_kinds.RESEARCH_EXPERIMENT_TASK_KIND):
        for state in TaskLifecycle:
            task = SimpleNamespace(task_id=HELD, task_kind=kind, lifecycle=state, input="another")
            registry = SimpleNamespace(tasks=lambda task=task: (task,), admit=None)
            gate = SimpleNamespace(hold=nullcontext, run=lambda admitted: admitted())
            session = SimpleNamespace(
                workspace=None, mutation_gate=gate, task_control_registry=registry
            )
            stand = SimpleNamespace(session=session, clock=_goes_on, **own)
            if (said := _refusal(admit, stand)) is not None:
                refused[kind, state] = said

    waits_for = set(TaskLifecycle) - ENDED
    if owner != "workspace_preparation":
        waits_for -= {TaskLifecycle.BLOCKED}
    code = f"{owner}.finish_or_recover_existing_task:{HELD}"
    another = task_kinds.RESEARCH_EXPERIMENT_TASK_KIND
    assert refused == {(another, state): code for state in waits_for}
    answer = worded_refusal({"status": "REFUSED", "failure_code": code})
    read = {"operation": "STATUS", "task_id": str(HELD)}
    assert answer["blocking_task_id"] == str(HELD)
    assert answer["next_requests"] == {"read": read, "wait": read | {"wait_seconds": 20}}
