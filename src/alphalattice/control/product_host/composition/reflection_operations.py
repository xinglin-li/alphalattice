"""Read a closed question from its own Host authority and the observation ledger."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING
from uuid import UUID

from alphalattice.control.observation_runtime.log_reads import ObservationStorageError
from alphalattice.control.observation_runtime.question_digest import (
    QuestionScope,
    ResultChecks,
    TerminalResultRef,
)
from alphalattice.control.product_host.composition.portfolio_operations_core import (
    _REFLECTABLE_REVIEW_STATES,
    _REVIEW_TASK_KIND,
)
from alphalattice.control.task_control.contracts import TaskLifecycle
from alphalattice.control.task_control.registry import TaskNotFoundError
from alphalattice.interface.local_application.cli_contract import worded_refusal
from alphalattice.interface.local_application.goals import is_first_use

if TYPE_CHECKING:
    from alphalattice.interface.local_application.portfolio_research import (
        PortfolioResearchOperationRequest,
    )

    from .operation_route_families import WorkspaceOperationCall
    from .portfolio_research_operations import PortfolioResearchOperations


def _goal(operations: PortfolioResearchOperations, question: UUID) -> QuestionScope:
    goal = operations.goals.store.head(question)
    if goal is None:
        raise ValueError("observation.question_scope_invalid")
    if goal.state == "OPEN":
        raise ValueError("observation.question_open")
    tasks = goal.completion.tasks if goal.completion else ()
    sessions = goal.completion.sessions if goal.completion else ()
    lead = sessions[0] if len(sessions) == 1 else None
    return QuestionScope(
        kind="FIRST_USE" if is_first_use(goal.declaration.kind) else "GOAL",
        question_id=str(question),
        opening_id=None,
        terminal_id=None,
        outcome="COMPLETE" if goal.state == "COMPLETE" else "CANCELLED",
        task_ids=tuple(str(task.task_id) for task in tasks),
        lead_session=lead.session_id if lead else None,
        lead_vendor=lead.vendor if lead else None,
        locator="goal",
        result_ref=TerminalResultRef("goal", goal.goal_hash),
    )


def _road(operations: PortfolioResearchOperations, question: str) -> QuestionScope:
    road = operations.roads.ledger.read(question)
    if road is None or road.road != "evidence-review":
        raise ValueError("observation.question_scope_invalid")
    if road.ended is None:
        raise ValueError("observation.question_open")
    refs = road.ended_refs or {}
    publication = refs.get("publication") or {}
    published_hash = publication.get("review_publication_hash")
    published = isinstance(published_hash, str) and refs.get("status") == "REVIEW_PUBLISHED"
    update = road.inputs.get("update_task_id")
    return QuestionScope(
        kind="DAILY" if update else "REVIEW",
        question_id=question,
        opening_id=None,
        terminal_id=None,
        outcome=(
            "COMPLETE" if published else "CANCELLED" if road.ended == "CANCELLED" else "FAILED"
        ),
        task_ids=tuple(
            dict.fromkeys(
                str(task)
                for task in (update, road.inputs.get("book_task_id"), refs.get("task_id"))
                if task
            )
        ),
        goal_id=road.requester.get("goal_id"),
        lead_session=road.requester.get("agent_session"),
        lead_vendor=road.requester.get("agent_vendor"),
        locator="road",
        result=ResultChecks(published=published),
        result_ref=TerminalResultRef("review", published_hash) if published else None,
    )


def _review(operations: PortfolioResearchOperations, question: UUID) -> QuestionScope:
    registry = operations.workspace_session.task_control_registry
    with registry.read_scope():
        task = registry.task(question)
        if task.task_kind != _REVIEW_TASK_KIND:
            raise ValueError("observation.question_scope_invalid")
        requester = registry.submitted_by(question)
    if task.lifecycle not in _REFLECTABLE_REVIEW_STATES:
        raise ValueError("observation.question_open")
    complete = task.lifecycle == TaskLifecycle.SUCCEEDED
    publication = operations.recorded_review_artifact_reference(task) if complete else None
    if complete and publication is None:
        raise ValueError("observation.question_trace_unavailable")
    return QuestionScope(
        kind="REVIEW",
        question_id=str(question),
        opening_id=None,
        terminal_id=None,
        outcome="COMPLETE" if complete else "CANCELLED",
        goal_id=requester.goal_id if requester else None,
        lead_session=requester.session if requester else None,
        lead_vendor=requester.vendor if requester else None,
        locator="task",
        result=ResultChecks(published=complete),
        result_ref=TerminalResultRef(
            "review", publication.artifact_hash if publication is not None else task.record_hash
        ),
    )


def _scope(
    operations: PortfolioResearchOperations,
    request: PortfolioResearchOperationRequest,
) -> QuestionScope:
    goal, road, task = request.goal_id, request.road_id, request.task_id
    if sum(value is not None for value in (goal, road, task)) != 1:
        raise ValueError("observation.question_scope_invalid")
    if goal is not None:
        return _goal(operations, goal)
    if road is not None:
        return _road(operations, road)
    assert task is not None
    return _review(operations, task)


def route(call: WorkspaceOperationCall[PortfolioResearchOperations]) -> dict[str, object]:
    """Read a question by ID in the workspace already admitted by the Door."""
    operations, request = call.operations, call.request
    code = "observation.question_scope_invalid"
    try:
        scope = _scope(operations, request)
        reader = operations.read_question_digest
        if reader is None:
            return _refused("observation.question_trace_unavailable")
        digest = json.loads(reader(scope))
    except TaskNotFoundError:
        return _refused(code)
    except ObservationStorageError as error:
        return _refused(error.failure_code)
    except ValueError as error:
        code = str(error)
        return _refused(
            code
            if code.startswith("observation.question_")
            else "observation.question_trace_unavailable"
        )
    return {"status": "REFLECTION_READ", "digest": digest}


def _refused(code: str) -> dict[str, object]:
    return worded_refusal({"status": "REFUSED", "failure_code": code, "refused": code})
