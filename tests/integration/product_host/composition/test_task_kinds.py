"""Which Tasks an admission waits for, asked of the six that have the workspace to themselves.

integration: each owner's own admission runs, over a workspace whose only Task is the one named.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from contextlib import nullcontext
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import Mock
from uuid import UUID, uuid4

import pytest

from alphalattice.control.product_host.composition import task_kinds, verification_sweep
from alphalattice.control.product_host.composition.local_web_session import (
    LocalPortfolioWebSession,
)
from alphalattice.control.product_host.composition.portfolio_operations_upkeep import (
    PortfolioOperationsUpkeep,
)
from alphalattice.control.product_host.data_preparation import (
    application,
    feature_research,
    input_capture,
    model_training,
    research_strategy,
)
from alphalattice.control.product_host.maintenance import data_update
from alphalattice.control.task_control.child import ChildInterrupted, ChildRefused
from alphalattice.control.task_control.contracts import TaskLifecycle
from alphalattice.control.task_control.ledger import SubmittingAgent
from alphalattice.control.task_control.strategy_authoring import example
from alphalattice.interface.local_application import dispatcher as dispatcher_module
from alphalattice.interface.local_application.cli_contract import worded_refusal
from alphalattice.interface.local_application.dispatcher import LocalBackgroundDispatcher
from alphalattice.kernel.config import HOST_ITSELF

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
_HOSTS, _APPS = SubmittingAgent(vendor=HOST_ITSELF), SubmittingAgent(vendor="codex", session="s")
_SHIPPED = {"file": example().hash}
BEGUN: dict[str, tuple[str, SubmittingAgent | None, dict[str, str]]] = {
    "the Host's sweep": (task_kinds.STUDY_VERIFICATION_TASK_KIND, _HOSTS, {"scope": "DUE"}),
    "the Host's judge": (task_kinds.STRATEGY_JUDGE_TASK_KIND, _HOSTS, {}),
    "an earlier sweep": (task_kinds.STUDY_VERIFICATION_TASK_KIND, None, {"scope": "DUE"}),
    "earlier figures": (task_kinds.REPORTED_FIGURES_TASK_KIND, None, {}),
    "earlier years": (task_kinds.YEARS_BEHIND_TASK_KIND, None, {}),
    "an earlier judge of the example": (task_kinds.STRATEGY_JUDGE_TASK_KIND, None, _SHIPPED),
    "asked sweep": (task_kinds.STUDY_VERIFICATION_TASK_KIND, None, {"scope": "ALL"}),
    "asked judge": (task_kinds.STRATEGY_JUDGE_TASK_KIND, _APPS, _SHIPPED),
    "asked judge of a person's own": (task_kinds.STRATEGY_JUDGE_TASK_KIND, None, {"file": "own"}),
    "asked study": (task_kinds.RESEARCH_EXPERIMENT_TASK_KIND, None, {}),
}
"""Each Task that may stand: its kind, who its record says submitted it, and its request."""


@pytest.mark.proves("product_host.nothing_waits_for_the_work_behind")
@pytest.mark.parametrize("owner", ADMISSIONS, ids=str)
def test_an_admission_waits_for_no_work_that_makes_way(
    owner: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """In every state, what the Host began by itself refuses nothing, and what an app, the page or
    a standing yes asked for is waited for until it ended; a preparation waits for a blocked one
    too. The refusal names the Task, its read and its wait."""
    module, admit, own, stands_in = ADMISSIONS[owner]
    if hasattr(module, "require_no_pending_cleanup"):
        monkeypatch.setattr(module, "require_no_pending_cleanup", lambda _: None)
    for name, value in stands_in.items():
        monkeypatch.setattr(module, name, value)
    refused = dict[tuple[str, TaskLifecycle], str]()
    for case, (kind, by, payload) in BEGUN.items():
        for state in TaskLifecycle:
            task = SimpleNamespace(
                task_id=HELD,
                task_kind=kind,
                lifecycle=state,
                input=SimpleNamespace(payload=payload),
            )
            registry = SimpleNamespace(
                tasks=lambda task=task: (task,), admit=None, submitted_by=lambda _, by=by: by
            )
            gate = SimpleNamespace(hold=nullcontext, run=lambda admitted: admitted())
            session = SimpleNamespace(
                workspace=None, mutation_gate=gate, task_control_registry=registry
            )
            stand = SimpleNamespace(session=session, clock=_goes_on, **own)
            if (said := _refusal(admit, stand)) is not None:
                refused[case, state] = said

    waits_for = set(TaskLifecycle) - ENDED
    if owner != "workspace_preparation":
        waits_for -= {TaskLifecycle.BLOCKED}
    code = f"{owner}.finish_or_recover_existing_task:{HELD}"
    asked = [case for case in BEGUN if case.startswith("asked")]
    assert refused == {(case, state): code for case in asked for state in waits_for}
    answer = worded_refusal({"status": "REFUSED", "failure_code": code})
    read = {"operation": "STATUS", "task_id": str(HELD)}
    assert answer["blocking_task_id"] == str(HELD)
    assert answer["next_requests"] == {"read": read, "wait": read | {"wait_seconds": 20}}


CUT = ChildInterrupted("cut", type_name="ExecutionStopped", failure_class=None)
CUT_READ = ChildRefused("a read cut short", type_name="ValueError")


@pytest.mark.parametrize("comes", ["request", "task", "waiting"])
@pytest.mark.parametrize("answer", [CUT, CUT_READ], ids=["cut", "cut-read"])
@pytest.mark.proves("product_host.nothing_waits_for_the_work_behind")
def test_the_hosts_own_check_lets_a_study_go_for_asked_work(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, comes: str, answer: Exception
) -> None:
    """A request for work or another Task ends the worker in the middle of a study, no finding of
    it. After a request the check begins again once a Task has come, or on a quiet Host."""
    studies = [SimpleNamespace(task_id=uuid4()) for _ in range(2)]
    dispatcher, own, held = LocalBackgroundDispatcher(status_port=Mock()), uuid4(), [False]
    dispatcher._running[own] = None

    def verify(study: Any, cancelled: Callable[[], bool]) -> None:
        held[0] = True
        with dispatcher.serving_request():
            assert not cancelled(), "a read ends no check"
        if comes == "task":
            dispatcher._running[uuid4()] = None
        if comes == "waiting":  # its command met the held place and its request has returned
            dispatcher._waiting[uuid4()] = (Mock(), None)
        with dispatcher.serving_request(asked=comes == "request"):
            assert cancelled()
        raise answer

    monkeypatch.setattr(verification_sweep, "stop_task_workers", lambda: held.__setitem__(0, False))
    sweep = verification_sweep.StudyVerificationSweep(
        session=cast(Any, SimpleNamespace(workspace=tmp_path)),
        experiments=lambda: cast(Any, SimpleNamespace(verify_saved_study=verify)),
        installed=lambda: "installed",
        clock=lambda: datetime(2026, 12, 30, tzinfo=UTC),
        asked_work=dispatcher.asked_work,
    )
    monkeypatch.setattr(sweep, "saved_studies", lambda: studies)
    monkeypatch.setattr(sweep, "work_waits", lambda: False)
    monkeypatch.setattr(sweep, "due", lambda: True)
    task = SimpleNamespace(task_id=own, input=SimpleNamespace(payload={"scope": "DUE"}))

    sweep.execute_stage(task=cast(Any, task), execution=cast(Any, None), work_item=cast(Any, None))

    (report,) = (json.loads(path.read_text("utf-8")) for path in sweep.root.glob("*.json"))
    assert (report["remaining"], report["failed"], report["verified"]) == (2, [], [])
    assert not held[0]
    host = SimpleNamespace(sweep=sweep, dispatcher=dispatcher, _tasks_wait=lambda: False)
    monkeypatch.setattr(dispatcher, "begin", Mock())
    again = partial(PortfolioOperationsUpkeep.sweep_if_due, cast(Any, host))
    assert again() is False, "a Task still held here comes first, or a request cut it"
    dispatcher._running.clear()
    dispatcher._waiting.clear()
    assert again() is (comes != "request")
    dispatcher.admissions += comes == "request"
    assert again()
    sweep.held_off = dispatcher.admissions
    assert not again() and again(quiet=True)


@pytest.mark.parametrize("pressure", [False, True], ids=["room", "memory-short"])
@pytest.mark.proves("product_host.nothing_waits_for_the_work_behind")
def test_a_check_a_request_cut_begins_again_on_a_quiet_host(
    live: LocalPortfolioWebSession, monkeypatch: pytest.MonkeyPatch, pressure: bool
) -> None:
    """At two idle minutes it begins before the Host trims itself. Where memory is short then, the
    Host trims itself whole first, and still looks again until the check has begun."""
    held, operations = live.dispatcher, live.operations
    assert held is not None and operations is not None
    ticks, began = [held._last_needed], list[object]()
    monkeypatch.setattr(dispatcher_module, "monotonic", lambda: ticks[0])
    monkeypatch.setattr(operations.sweep, "due", lambda: True)
    monkeypatch.setattr(held, "begin", began.append)
    operations.sweep.held_off = held.admissions
    ticks[0] += 119
    assert not live.trim_idle() and not began, "the Host is not quiet yet"
    ticks[0] += 2
    if pressure:
        assert live.trim_idle(memory_pressure=True) and not began
        assert held.seconds_to_trim(120, 1800) is None and live.seconds_to_trim() == 120
    assert not live.trim_idle() and len(began) == 1
    assert live.session is not None and live.session.writer_lease.held
    assert not operations.sweep_held_off()
