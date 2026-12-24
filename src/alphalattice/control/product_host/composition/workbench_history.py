"""What was asked of the workspace, for the Workbench's History page: each request, what it gave,
and where its minutes went."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any, Final
from uuid import UUID

from alphalattice.control.product_host.composition import committee
from alphalattice.control.product_host.composition.local_web_query import _optional, language_of
from alphalattice.control.product_host.publication.goals import session_work_operation
from alphalattice.interface.local_application.failure_codes import public_failure
from alphalattice.interface.local_application.person_report import Language
from alphalattice.interface.local_application.review_page import review_verdict, verdict_words
from alphalattice.interface.local_application.web import LocalWebError

if TYPE_CHECKING:
    from alphalattice.control.product_host.composition.portfolio_research_operations import (
        PortfolioResearchOperations,
    )
    from alphalattice.control.product_host.composition.research_history import ResearchHistory
    from alphalattice.interface.local_application.goals import Goal, GoalTaskFact

SHOWN: Final = 20
"""How many requests one read answers; a read opens the records of no other."""
_UPDATE: Final = "portfolio_public_watermark_advancement"
_UNREADABLE: Final = "research_history.entry_unreadable"


def read_workbench_history(
    operations: PortfolioResearchOperations, query: Mapping[str, list[str]]
) -> dict[str, object]:
    """History's one read: the newest requests, or those asked before one."""
    if set(query) - {"before", "language"}:
        raise LocalWebError("workbench.query_field_unknown")
    before = None
    if (value := _optional(query, "before")) is not None:
        try:
            before = UUID(value)
        except ValueError as error:
            raise LocalWebError("local_web.query_parameter_invalid:before") from error
    return workbench_history(operations, language_of(query), before)


def workbench_history(
    operations: PortfolioResearchOperations, language: Language, before: UUID | None = None
) -> dict[str, object]:
    """The newest requests, or those asked before the one named, each with its own result.

    A request's records are read as they were saved, each checked against its own digest, and
    nothing they rest on is proved again: the export of the day does that.

    Args:
        operations: The Host's operations: its goals, review application, History and clock.
        language: The language of a verdict's words.
        before: The request the last read ended with.

    Returns:
        The requests, `SHOWN` at most and the newest first, and the one to ask from for those
        before them.
    """
    with operations.dispatcher.serving_request():
        found, more = operations.goals.store.newest_first(SHOWN, before)
        history = operations._research_history()  # one for the page: a book is opened once
        rows = [_request(operations, history, goal_id, language) for goal_id in found]
        return {
            "status": "HISTORY",
            "requests": rows,
            "before": str(found[-1]) if more else None,
        }


def _request(
    operations: PortfolioResearchOperations,
    history: ResearchHistory,
    goal_id: UUID,
    language: Language,
) -> dict[str, object]:
    """One request, or the code of why its record cannot be read."""
    try:
        goal = operations.goals.store.head(goal_id)
        if goal is None:
            raise ValueError("goal.head_invalid")
        done = goal.completion
        tasks = _worked(operations, goal) if done is None else done.tasks
    except (ValueError, OSError) as error:
        return {"goal_id": str(goal_id), "unreadable": public_failure(error, _UNREADABLE)}
    ended = done.checked_at if done else goal.recorded_at if goal.state == "ABANDONED" else None
    declared = goal.declaration
    daily = any(t.kind == _UPDATE for t in tasks)
    return {
        "goal_id": str(goal_id),
        "kind": "FIRST_USE" if declared.kind == "FIRST_USE" else "DAILY" if daily else "OTHER",
        "title": declared.title,
        "session_work": session_work_operation(declared),
        "asked_for": None if declared.target_date is None else declared.target_date.isoformat(),
        "state": goal.state,
        "outcome": goal.submission.outcome if goal.submission else None,
        "started": goal.intent_registered_at.isoformat(),
        "ended": None if ended is None else ended.isoformat(),
        "tasks": [str(t.task_id) for t in tasks] if goal.state == "OPEN" else [],
        "result": _result(operations, history, goal, tasks, language),
    }


def _worked(operations: PortfolioResearchOperations, goal: Goal) -> list[GoalTaskFact]:
    """The Tasks the ledger of a request that is not complete names, as each stands."""
    from alphalattice.interface.local_application.goals import GoalTaskFact  # lazy: an open one

    entries = [e for e in operations.goals.store.attributed(goal.goal_id) if "operation" in e]
    tasks = []
    for task_id in dict.fromkeys(str(e["task_id"]) for e in entries if e.get("task_id")):
        facts = operations.goals.task_facts(UUID(task_id))
        if facts is not None:
            kind, state, at = facts[:3]
            tasks.append(GoalTaskFact(task_id=UUID(task_id), kind=kind, state=state, updated_at=at))
    return tasks


def _result(
    operations: PortfolioResearchOperations,
    history: ResearchHistory,
    goal: Goal,
    tasks: Sequence[GoalTaskFact],
    language: Language,
) -> dict[str, object] | None:
    """The positions a request gave: their day and book, how many are held and the review's word;
    None for a request that computed no positions. They are those of the update that finished last;
    where no Task of its record says so, of the last one read."""
    finished = [t for t in tasks if (t.kind, t.state) == (_UPDATE, "SUCCEEDED")]
    read = [str(r["task_id"]) for r in _reads(goal, "RESEARCH_UPDATE_READBACK")]
    if finished:
        last = max(finished, key=lambda t: t.updated_at or goal.intent_registered_at)
        update = str(last.task_id)
    elif read:
        update = read[-1]
    else:
        return None
    reviews = {str(r.get("update_task_id")): r for r in _reads(goal, "EVIDENCE_CRO_EXPORT")}
    review = reviews.get(update)
    code = None
    if review is not None and operations.review is not None:
        try:
            return _reviewed(operations, history, update, review, language)
        except (ValueError, OSError) as error:
            code = public_failure(error, _UNREADABLE)
    bare = {"held": None, "verdict": None, "waits": None}
    dated = _dated(operations, history, update)
    return bare | dated | {"unreadable": code or dated["unreadable"]}


def _reads(goal: Goal, operation: str) -> list[dict[str, Any]]:
    """The exact reads of one operation the request's references name, in their order."""
    return [r.request for r in goal.references if r.request.get("operation") == operation]


def _reviewed(
    operations: PortfolioResearchOperations,
    history: ResearchHistory,
    update: str,
    review: Mapping[str, Any],
    language: Language,
) -> dict[str, object]:
    """A day's result from its review's own records and its committee's, each proved by its own
    digest as it is read; a review of another update is refused."""
    application = operations.review
    assert application is not None
    view = application.review_publications.read(str(review["review_publication_hash"]))
    subject = view.dossier.update_subject
    if subject is None or str(subject.update_task_id) != update:
        raise ValueError(_UNREADABLE)
    floor = committee.published_floor(
        operations.goals.store, update, subject.update_publication_hash
    )
    decided = None if floor is None else committee.verdict(floor, operations.dispatcher.clock())
    said = {
        "recommendation": view.recommendation.model_dump(mode="json"),
        "dossier": view.dossier.model_dump(mode="json", include={"coverage"}),
    }
    stances = {} if floor is None or decided is None else committee.stances_on_holdings(floor)
    word = review_verdict(said, stances, None if decided is None else str(decided["outcome"]))
    waits = floor is not None and decided is None
    return {
        "day": subject.entry_session,
        "update": update,
        **_book(history, subject.checkpoint_hash),
        "held": view.dossier.held_count,
        "verdict": None if waits else verdict_words(word, language),
        "waits": "COMMITTEE_OPEN" if waits else None,
    }


def _book(history: ResearchHistory, checkpoint: str) -> dict[str, object]:
    """The saved book an update extends, or the code of why its record cannot be read: what else
    the request came to is said all the same, and its holdings are not linked."""
    try:
        return {"book": str(history.checkpoint(checkpoint).book_task_id), "unreadable": None}
    except (ValueError, OSError) as error:
        return {"book": None, "unreadable": public_failure(error, _UNREADABLE)}


def _dated(
    operations: PortfolioResearchOperations, history: ResearchHistory, update: str
) -> dict[str, object]:
    """The day and the book of an update's positions, from its last publication's own record, or
    the code of why it cannot be read."""
    try:
        owner = history.research_updates()
        if owner is None:
            raise ValueError(_UNREADABLE)
        task = operations.workspace_session.task_control_registry.task(UUID(update))
        plan, value = history.final_publication(owner, task)
    except (ValueError, LookupError, OSError) as error:
        code = public_failure(error, _UNREADABLE)
        return {"day": None, "update": update, "book": None, "unreadable": code}
    day = (value.pending_proposal or value.book).schedule.entry_session.isoformat()
    return {"day": day, "update": update, **_book(history, plan.checkpoint_hash)}
