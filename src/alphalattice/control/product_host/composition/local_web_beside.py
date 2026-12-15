"""Decide which Tasks the local Web session may run at once.

A study, an Evidence install and a preparation run beside others only where their writes and
thread scopes cannot meet.
"""

from __future__ import annotations

from collections.abc import Callable

from alphalattice.control.product_host.composition.task_kinds import (
    EVIDENCE_INSTALL_TASK_KIND,
    RESEARCH_STRATEGY_TASK_KIND,
)
from alphalattice.control.product_host.composition.task_kinds import (
    RESEARCH_EXPERIMENT_TASK_KIND as STUDY_TASK_KIND,
)
from alphalattice.control.task_control.contracts import TaskRecord
from alphalattice.investment.risk_research.experiments.contracts import (
    RISK_EXPERIMENT_KIND,
    RISK_RETURN_PREPARATION_KIND,
)


def runs_beside_others(task: TaskRecord) -> bool:
    """Whether a Task may run beside others.

    A Risk or Factor study writes only its own folder, and an Evidence install only its
    package. An Alpha study runs beside a Risk study only (`runs_beside`): its fold metrics are
    unscoped dot products over a fold's rows, long enough that the BLAS splits their sums by the
    process's thread count, which another Task's one-thread scope would narrow mid-run. A
    qualification reads the studies of its family, so it runs alone too.
    """
    if task.task_kind == EVIDENCE_INSTALL_TASK_KIND:
        return True
    from alphalattice.investment.alpha_research.experiments.authoring import (  # lazy: admission
        ALPHA_EXPERIMENT_KIND,
    )

    plan = task.input.payload.get("plan") if task.task_kind == STUDY_TASK_KIND else None
    return (
        isinstance(plan, dict)
        and plan.get("qualification_family") is None
        and plan.get("program", {}).get("kind") != ALPHA_EXPERIMENT_KIND
    )


def runs_beside(
    task: TaskRecord,
    other: TaskRecord,
    *,
    returns_ready: Callable[[TaskRecord, TaskRecord], bool] | None = None,
) -> bool:
    """Whether two Tasks may run at once, including a reader of a Risk Task's proved returns.

    A preparation shares its Risk producer's running place only once ``returns_ready`` reads
    that exact writer's sealed reference: a queued or recovered preparation waits for it, since
    the reference is the live attempt's and Task Control starts queued work again without the
    original admission.

    A Risk study computes in its own process (`risk_handoff.develop_risk_in_child`), so it opens
    no thread scope in the Host. Two Alpha studies stay apart: one whose folds run in the Host
    holds its numerical libraries at one thread there.
    """
    from alphalattice.investment.alpha_research.experiments.authoring import (  # lazy: admission
        ALPHA_EXPERIMENT_KIND,
    )

    task_study, other_study = _study_kind(task), _study_kind(other)
    for preparation, risk, kind in ((other, task, task_study), (task, other, other_study)):
        if kind == RISK_EXPERIMENT_KIND and _reads_returns_of(preparation, risk):
            return returns_ready is not None and returns_ready(preparation, risk)
    return (runs_beside_others(task) and runs_beside_others(other)) or any(
        {task_study, other_study} == {ALPHA_EXPERIMENT_KIND, risk}
        for risk in (RISK_EXPERIMENT_KIND, RISK_RETURN_PREPARATION_KIND)
    )


def _reads_returns_of(preparation: TaskRecord, risk: TaskRecord) -> bool:
    """Only a preparation admitted on this producer's returns may share its running place."""
    if preparation.task_kind != RESEARCH_STRATEGY_TASK_KIND:
        return False
    plan = preparation.input.payload.get("plan")
    if not isinstance(plan, dict) or plan.get("selected_book") is not None:
        return False
    request = plan.get("request")
    return isinstance(request, dict) and request.get("risk_task_id") == str(risk.task_id)


def _study_kind(task: TaskRecord) -> str | None:
    """A study's kind, unless it is a qualification; None for any other Task."""
    plan = task.input.payload.get("plan") if task.task_kind == STUDY_TASK_KIND else None
    if not isinstance(plan, dict) or plan.get("qualification_family") is not None:
        return None
    kind = plan.get("program", {}).get("kind")
    return kind if isinstance(kind, str) else None
