"""What was asked of the workspace, for the Workbench's Record page: each request, and for a day's
positions what was bought and sold and what they came to."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Final
from uuid import UUID

from alphalattice.control.product_host.composition.day_facts import book_cost
from alphalattice.control.product_host.composition.local_web_query import _optional
from alphalattice.control.product_host.publication.goals import session_work_operation
from alphalattice.interface.local_application.failure_codes import public_failure
from alphalattice.interface.local_application.web import LocalWebError
from alphalattice.investment.portfolio_strategy_lab.application.contracts import (
    HELD_WEIGHT_EPSILON,
)
from alphalattice.investment.portfolio_strategy_lab.application.decision_updates import (
    portfolio_update_positions,
)

if TYPE_CHECKING:
    from alphalattice.control.product_host.composition.portfolio_research_operations import (
        PortfolioResearchOperations,
    )
    from alphalattice.control.product_host.composition.research_history import ResearchHistory
    from alphalattice.interface.local_application.goals import Goal, GoalTaskFact
    from alphalattice.investment.portfolio_strategy_lab.application.decision_updates import (
        PortfolioObservedSettlement,
        PortfolioUpdatePublication,
    )

_DIGITS: Final = 6
SHOWN: Final = 20
"""How many requests one read answers; a read opens the records of no other."""
_UPDATE: Final = "portfolio_public_watermark_advancement"
_UNREADABLE: Final = "research_history.entry_unreadable"


def read_workbench_history(
    operations: PortfolioResearchOperations, query: Mapping[str, list[str]]
) -> dict[str, object]:
    """Record's one read: the newest requests, or those asked before one."""
    if set(query) - {"before"}:
        raise LocalWebError("workbench.query_field_unknown")
    before = None
    if (value := _optional(query, "before")) is not None:
        try:
            before = UUID(value)
        except ValueError as error:
            raise LocalWebError("local_web.query_parameter_invalid:before") from error
    return workbench_history(operations, before)


def workbench_history(
    operations: PortfolioResearchOperations, before: UUID | None = None
) -> dict[str, object]:
    """The newest requests, or those asked before the one named, each with its own result.

    A request's records are read as they were saved, each checked against its own digest, and
    nothing they rest on is proved again: the export of the day does that.

    Args:
        operations: The Host's operations: its goals, its History and its saved books.
        before: The request the last read ended with.

    Returns:
        The requests, `SHOWN` at most and the newest first, and the one to ask from for those
        before them.
    """
    with operations.dispatcher.serving_request():
        found, more = operations.goals.store.newest_first(SHOWN, before)
        page = _Days(operations)
        if before is not None:  # the last day of the page before this settled this one's first
            _request(operations, page, before)
        rows = [_request(operations, page, goal_id) for goal_id in found]
        page.settle()
        return {
            "status": "HISTORY",
            "requests": rows,
            "before": str(found[-1]) if more else None,
        }


def _request(
    operations: PortfolioResearchOperations, page: _Days, goal_id: UUID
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
        "result": _result(page, goal, tasks),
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


def _result(page: _Days, goal: Goal, tasks: Sequence[GoalTaskFact]) -> dict[str, object] | None:
    """The positions a request gave (`_Days.day`); None for a request that computed none. They are
    those of the update that finished last; where no Task of its record says so, of the last one
    read."""
    finished = [t for t in tasks if (t.kind, t.state) == (_UPDATE, "SUCCEEDED")]
    read = [
        str(r.request["task_id"])
        for r in goal.references
        if r.request.get("operation") == "RESEARCH_UPDATE_READBACK"
    ]
    if finished:
        last = max(finished, key=lambda t: t.updated_at or goal.intent_registered_at)
        return page.day(str(last.task_id))
    return page.day(read[-1]) if read else None


class _Days:
    """The days of one page: each day's own publication, opened once, and what the later ones
    settled of it. Each is read as it was saved, checked against its own digest."""

    def __init__(self, operations: PortfolioResearchOperations) -> None:
        self.operations = operations
        self.history: ResearchHistory = operations._research_history()
        self.opened: list[tuple[dict[str, object], PortfolioUpdatePublication]] = []

    def day(self, update: str) -> dict[str, object]:
        """An update's day and book, how many holdings it opened and closed (`bought`, `sold`;
        None where it compares with no day before) and, once settled, its net return (`net`), or
        the code of why its record cannot be read."""
        said: dict[str, object] = {
            "day": None,
            "update": update,
            "book": None,
            "bought": None,
            "sold": None,
            "net": None,
            "unreadable": None,
        }
        try:
            owner = self.history.research_updates()
            if owner is None:
                raise ValueError(_UNREADABLE)
            task = self.operations.workspace_session.task_control_registry.task(UUID(update))
            plan, value = self.history.final_publication(owner, task)
            positions = portfolio_update_positions(value)
            said["day"] = positions.schedule.entry_session.isoformat()
            if positions.preceding is not None:
                pairs = zip(positions.weights, positions.preceding, strict=True)
                held = [
                    (now > HELD_WEIGHT_EPSILON, was > HELD_WEIGHT_EPSILON) for now, was in pairs
                ]
                said["bought"], said["sold"] = held.count((True, False)), held.count((False, True))
            # a book whose record cannot be read is not linked; what else the day says stands
            said["book"] = str(self.history.checkpoint(plan.checkpoint_hash).book_task_id)
            self.opened.append((said, value))
        except (ValueError, LookupError, OSError) as error:
            said["unreadable"] = public_failure(error, _UNREADABLE)
        return said

    def settle(self) -> None:
        """Say what each day's holdings came to, after the cost its book was run at: the outcome a
        later update settled of the very proposal the day was made from."""
        updates = self.history.updates()
        if updates is None:
            return
        shown = {value.content_hash for _, value in self.opened}
        oldest = {value.checkpoint_hash: value for _, value in self.opened}
        outcomes: dict[str, PortfolioObservedSettlement] = {}
        for said, value in self.opened:
            step: PortfolioUpdatePublication | None = value
            try:
                while step is not None:
                    settled = [e for e in step.events if e.phase == "OUTCOME_SETTLED"]
                    outcomes |= {event.proposal_hash: event for event in settled}
                    # one update publishes each session it went over; its last settles only one
                    parent = None if value is oldest[value.checkpoint_hash] else step.parent_hash
                    ends = parent is None or parent in shown
                    step = None if ends else updates.store.load_decision_update(str(parent))
            except (ValueError, LookupError, OSError) as error:
                said["unreadable"] = public_failure(error, _UNREADABLE)
        costs: dict[str, str | None] = {}
        for said, value in self.opened:
            proposal, book = value.pending_proposal, str(said["book"])
            outcome = None if proposal is None else outcomes.get(proposal.content_hash)
            if outcome is None:
                continue
            if book not in costs:
                costs[book] = book_cost(self.operations, book)
            net = getattr(outcome, f"net_return_{costs[book]}bps", None)
            said["net"] = None if net is None else round(net, _DIGITS)
