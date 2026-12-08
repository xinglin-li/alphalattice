"""The first use's Evidence install, which the Host admits from the book run's committed handoff.

Under a first use's delegation, the book run's command returning with its result committed has
the Host admit the Evidence install it offers for that book: the existing install Task, its
retrieval packs, preflight and acquisition included, under that Task's own network authority
and cancellation. Its issuers are the book's largest holdings, so no issuer is chosen and no
SEC budget is spent before a book exists. The date's review road only waits on that install.

When activation wins the race with this handoff, the road's own preparation takes the install
the Host offers after activation, as it does with no first use: later, and still correct.

Consumers: `PortfolioResearchOperations.first_use_task_returned` (the dispatcher's
command-returned hook) and `research_update_automation.first_update` (the road it hands the
install to).
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any, Final, Protocol, cast
from uuid import UUID

from alphalattice.control.product_host.composition.application_session import (
    WorkspaceApplicationSession,
)
from alphalattice.control.product_host.publication.goals import sessions_of
from alphalattice.control.task_control.contracts import TaskLifecycle
from alphalattice.control.workspace_runtime.network_access import network_access
from alphalattice.interface.local_application.cli_contract import (
    REQUEST_PROVENANCE,
    RequestProvenance,
    outcome_of,
)
from alphalattice.interface.local_application.client import evidence_offer
from alphalattice.interface.local_application.portfolio_research import (
    PortfolioResearchOperationRequest,
)

CALLER: Final = "EXTERNAL_AUTOMATION"
"""Who the Host's own first-use requests run as: the goal's delegation is their authority."""


class _Host(Protocol):
    """What the first use's install is admitted through: the Host's operations."""

    @property
    def goals(self) -> Any: ...

    @property
    def dispatcher(self) -> Any: ...

    @property
    def workspace_session(self) -> WorkspaceApplicationSession: ...

    def execute(
        self, request: PortfolioResearchOperationRequest, *, caller: Any = ...
    ) -> dict[str, object]: ...


def _delegating(host: _Host) -> Any:
    """The first use whose delegation is active, with the network allowed; else None."""
    goal = host.goals.first_use()
    if goal is None or not host.goals.first_use_delegation(goal)["active"]:
        return None
    workspace = host.workspace_session.workspace
    return goal if network_access(workspace, now=host.dispatcher.clock()).allowed else None


@contextmanager
def _as_goal(host: _Host, goal: Any) -> Iterator[None]:
    """The goal's own Session sends the Host's request, as its agent's would: the delegation is
    the authority it carries."""
    named = sessions_of(host.goals.store.attributed(goal.goal_id))
    session = named[0] if named else {}
    token = REQUEST_PROVENANCE.set(
        RequestProvenance(
            vendor=session.get("vendor"),
            session=session.get("session_id"),
            goal_id=str(goal.goal_id),
        )
    )
    try:
        yield
    finally:
        REQUEST_PROVENANCE.reset(token)


def install_at_book(host: _Host, task_id: UUID | str) -> str | None:
    """Admit the Evidence install as the first use's book run (`task_id`) returns with its result
    committed: the install the Host offers for that book under the delegation.

    Its Task id is recorded in the goal's ledger, for the review road to wait on. One per first
    use. None where the Task is not the goal's book run or did not succeed, an install is already
    recorded, or nothing is offered (Evidence installed, or no delegation).
    """
    goal = _delegating(host)
    if goal is None:
        return None
    entries = host.goals.store.attributed(goal.goal_id)
    task = str(task_id)
    if not any(e.get("operation") == "RUN" and e.get("task_id") == task for e in entries):
        return None
    if any(e.get("evidence_install") or e.get("operation") == "EVIDENCE_INSTALL" for e in entries):
        return None
    if host.dispatcher.status(UUID(task)).lifecycle is not TaskLifecycle.SUCCEEDED:
        return None
    request = PortfolioResearchOperationRequest
    with _as_goal(host, goal):
        results = host.execute(request(operation="RESULTS"), caller=CALLER)
        rows = cast(list[dict[str, Any]], results.get("results") or [])
        book = next((row for row in rows if row.get("task_id") == task), None)
        if book is None:
            return None
        preview = host.execute(
            request(operation="EVIDENCE_PREVIEW", result_hash=book["result_hash"]), caller=CALLER
        )
        offer = evidence_offer(preview)
        if offer is None or offer[0] != "evidence_install":
            return None
        sent = host.execute(request(**offer[1]), caller=CALLER)
    admitted = sent.get("task_id")
    if outcome_of(sent) == "REFUSED" or not admitted:
        host.goals.store.attribute(goal.goal_id, {"evidence_install_refused": sent})
        return None
    host.goals.store.attribute(goal.goal_id, {"evidence_install": str(admitted)})
    return str(admitted)


def evidence_install_of(entries: Any) -> str | None:
    """The Evidence install the Host admitted for the first use, as its ledger names it."""
    named = [entry["evidence_install"] for entry in entries if entry.get("evidence_install")]
    return str(named[-1]) if named else None
