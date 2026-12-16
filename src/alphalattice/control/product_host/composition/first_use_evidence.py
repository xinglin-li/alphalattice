"""The first use's Evidence install, which the Host admits from the book run's committed handoff.

Under a first use's delegation, the book run's command returning with its result committed has
the Host admit the Evidence install it offers for that book: the existing install Task, its
retrieval packs, preflight and acquisition included, under that Task's own network authority
and cancellation. Its issuers are the book's largest holdings, so no issuer is chosen and no
SEC budget is spent before a book exists. The date's review road only waits on that install.

When activation wins the race with this handoff, the road's own preparation takes the install
the Host offers after activation, as it does with no first use: later, and still correct.

The first use's network step also fetches the retrieval packs recall's vector half reads
(`FirstUsePacks`), in the background beside the data preparation, on no request's or Task's path:
until they land, recall answers from its full-text half and names the missing half.

Consumers: `PortfolioResearchOperations.first_use_task_returned` (the dispatcher's
command-returned hook) and `research_update_automation.first_update` (the road it hands the
install to).
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Final, Protocol, cast
from uuid import UUID

from alphalattice.control.product_host.composition.application_session import (
    WorkspaceApplicationSession,
)
from alphalattice.control.product_host.maintenance.signals import (
    MaintenanceBackgroundHost,
    MaintenanceWakeController,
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


class FirstUsePacks:
    """The retrieval packs a first use's network step fetches: one background fetch a Host, on
    the Host's maintenance worker (`MaintenanceBackgroundHost`), through the Evidence install's
    own fetch (`install_missing_packs`). The Host's stop, or the end of the first use's authority
    (its delegation or its network), cancels it at the next file, keeping each file verified. Its
    outcome is kept in the goal's ledger: `retrieval_packs` is INSTALLED or NONE_MISSING, or
    `retrieval_packs_failed` names why none was fetched."""

    def __init__(self, workspace: Path, clock: Callable[[], datetime], goals: Any) -> None:
        """Fetch into the application's model store for `workspace`'s first use, reading its
        network on `clock` and keeping the outcome in `goals`' ledger."""
        self._workspace, self._clock, self._goals = workspace, clock, goals
        self._stopping = threading.Event()
        self._goal: UUID | None = None
        self._fetched = False
        self._worker: MaintenanceBackgroundHost | None = None

    def start(self, goal_id: UUID) -> bool:
        """Begin the fetch under `goal_id`'s network step, once a Host, when the network is
        allowed (an offline process fetches nothing); whether this began it."""
        if self._goal is not None or self._stopping.is_set():
            return False
        if not network_access(self._workspace, now=self._clock()).allowed:
            return False
        self._goal = goal_id
        wake = MaintenanceWakeController()
        self._worker = MaintenanceBackgroundHost(wake=wake, run_once=self._fetch)
        self._worker.start()
        wake.event.set()
        return True

    def _fetch(self) -> None:
        goal = self._goal
        if goal is None or self._fetched or self._stopping.is_set():
            return
        self._fetched = True
        from alphalattice.capabilities.knowledge import model_store  # lazy: a pack fetch

        from .evidence_authority_setup import install_missing_packs  # lazy: a pack fetch

        try:
            fetched = install_missing_packs(
                model_store.default_store_root(),
                network_consent=True,
                workspace=self._workspace,
                now=self._clock(),
                cancelled=lambda: self._stopping.is_set() or not self._authorized(goal),
            )
        except Exception as error:  # kept by name in the ledger; recall names the missing half
            if not self._stopping.is_set():
                reason = getattr(error, "code", None) or str(error) or type(error).__name__
                self._goals.store.attribute(goal, {"retrieval_packs_failed": str(reason)})
            return
        outcome = "INSTALLED" if fetched else "NONE_MISSING"
        self._goals.store.attribute(goal, {"retrieval_packs": outcome})

    def _authorized(self, goal_id: UUID) -> bool:
        """Whether the first use still authorizes the fetch: its delegation active (not
        submitted, abandoned or past its hours) and its workspace's network allowed."""
        goal = self._goals.store.head(goal_id)
        return (
            goal is not None
            and self._goals.first_use_delegation(goal)["active"]
            and network_access(self._workspace, now=self._clock()).allowed
        )

    def close(self, timeout: float | None) -> bool:
        """Cancel the fetch, keeping what verified; whether it has ended within `timeout`."""
        self._stopping.set()
        if self._worker is None:
            return True
        if timeout is None:
            self._worker.close(timeout=0.0)
            self._worker.wait_stopped()
            return True
        return self._worker.close(timeout=timeout)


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
