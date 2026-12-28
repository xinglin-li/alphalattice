"""Actor-neutral Portfolio Research operations shared by Local Web and Agent.

HTTP owns authentication and encoding; the Agent bridge owns model-facing tool
shape.  This module owns neither.  It composes the same application, dispatcher,
Task registry and readback owners into one finite set of product operations."""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import partial
from typing import TYPE_CHECKING

from alphalattice.control.product_host.composition.goal_check import goal_refusal as goal_refusal
from alphalattice.control.product_host.composition.operation_route_families import (
    WorkspaceOperationCall,
    client_operation,
    workspace_operation,
)
from alphalattice.control.product_host.composition.portfolio_operations_answers import (
    PortfolioOperationsAnswers,
)
from alphalattice.control.product_host.composition.portfolio_operations_core import (
    _TASK_PAGE_ROWS as _TASK_PAGE_ROWS,
)
from alphalattice.control.product_host.composition.portfolio_operations_core import (
    FIRST_USE_STRATEGY_ID as FIRST_USE_STRATEGY_ID,
)
from alphalattice.control.product_host.composition.portfolio_operations_core import (
    PORTFOLIO_RUN_COMMAND as PORTFOLIO_RUN_COMMAND,
)
from alphalattice.control.product_host.composition.portfolio_operations_core import (
    ArtifactReference as ArtifactReference,
)
from alphalattice.control.product_host.composition.portfolio_operations_core import (
    PortfolioRunCommand as PortfolioRunCommand,
)
from alphalattice.control.product_host.composition.portfolio_operations_core import (
    _citation_page as _citation_page,
)
from alphalattice.control.product_host.composition.portfolio_operations_core import (
    _pages_citations as _pages_citations,
)
from alphalattice.control.product_host.composition.portfolio_operations_core import (
    _read_at as _read_at,
)
from alphalattice.control.product_host.composition.portfolio_operations_core import (
    _runner_retry_reason as _runner_retry_reason,
)
from alphalattice.control.product_host.composition.portfolio_operations_core import (
    _selector as _selector,
)
from alphalattice.control.product_host.composition.portfolio_operations_core import (
    reused_read as reused_read,
)
from alphalattice.control.product_host.composition.portfolio_operations_core import (
    task_status_body as task_status_body,
)
from alphalattice.control.product_host.composition.portfolio_operations_dispatch import (
    PortfolioOperationsDispatch,
)
from alphalattice.control.product_host.composition.portfolio_operations_installs import (
    PortfolioOperationsInstalls,
)
from alphalattice.control.product_host.composition.portfolio_operations_plans import (
    PortfolioOperationsPlans,
)
from alphalattice.control.product_host.composition.portfolio_operations_recovery import (
    PortfolioOperationsRecovery,
)
from alphalattice.control.product_host.composition.portfolio_operations_results import (
    PortfolioOperationsResults,
)
from alphalattice.control.product_host.composition.portfolio_operations_sessions import (
    PortfolioOperationsSessions,
)
from alphalattice.control.product_host.composition.portfolio_operations_settings import (
    PortfolioOperationsSettings,
)
from alphalattice.control.product_host.composition.portfolio_operations_upkeep import (
    PortfolioOperationsUpkeep,
)
from alphalattice.control.product_host.composition.portfolio_operations_views import (
    PortfolioOperationsViews,
)
from alphalattice.control.product_host.storage.inventory import StorageInventoryError
from alphalattice.control.product_host.storage.retention import StorageRetentionError
from alphalattice.interface.local_application.cli_contract import REQUEST_PROVENANCE
from alphalattice.interface.local_application.portfolio_request_fields.contracts import (
    REVIEW_OPERATIONS,
)
from alphalattice.interface.local_application.portfolio_research import (
    ASKS_FIRST,
    PERSON_DECISIONS,
    OperationCaller,
    PortfolioResearchOperationRequest,
)
from alphalattice.kernel.door import DoorPort
from alphalattice.protocols.actor_execution.answers import AgentRun
from alphalattice.protocols.actor_execution.bundles import AgentBundleRecord
from alphalattice.protocols.actor_execution.contracts import AgentExecutionBinding

if TYPE_CHECKING:
    from alphalattice.interface.local_application.cli_invocation import ForwardedCli


@dataclass(slots=True)
class PortfolioResearchOperations(
    PortfolioOperationsUpkeep,
    PortfolioOperationsDispatch,
    PortfolioOperationsSessions,
    PortfolioOperationsAnswers,
    PortfolioOperationsInstalls,
    PortfolioOperationsViews,
    PortfolioOperationsPlans,
    PortfolioOperationsRecovery,
    PortfolioOperationsResults,
    PortfolioOperationsSettings,
):
    """One product operation owner for every human and Agent caller."""

    door: DoorPort[
        WorkspaceOperationCall[PortfolioResearchOperations] | ForwardedCli, dict[str, object]
    ] = field(kw_only=True, repr=False)

    def _execute(
        self,
        request: PortfolioResearchOperationRequest,
        *,
        caller: OperationCaller,
        agent_execution: AgentExecutionBinding | None,
        direct_person: bool = False,
    ) -> dict[str, object]:
        reflection = request.operation == "REFLECTION_READ"
        if caller == "SERVICE_AUTOMATION":
            from .research_update_automation import (  # lazy: automation request
                require_service_operation,
            )

            require_service_operation(request.operation, caller)
        if (
            not reflection
            and request.operation in self.door.operations
            and not client_operation(request.operation)
            and (refusal := self._prepare_operation(request)) is not None
        ):
            return refusal
        call = WorkspaceOperationCall(
            self, request, caller, agent_execution, direct_person=direct_person
        )
        dispatch = partial(self.door.dispatch, request.operation, call)
        try:
            if (
                direct_person
                and request.operation in PERSON_DECISIONS
                and request.operation != "DECISION_ANSWER"
                and (
                    request.operation not in ASKS_FIRST
                    or getattr(REQUEST_PROVENANCE.get(), "answers", None) is not None
                )
            ):
                return self._confirmed(request, dispatch)
            return dispatch()
        except (StorageRetentionError, StorageInventoryError) as error:
            if not workspace_operation(request.operation):
                raise
            return {"status": "REFUSED", "failure_code": error.failure_code}

    def _review_operation(
        self,
        request: PortfolioResearchOperationRequest,
        *,
        caller: OperationCaller,
        read_files: tuple[str, ...] | None = None,
        agent_run: AgentRun | None = None,
        accepted_bundle: AgentBundleRecord | None = None,
    ) -> dict[str, object] | None:
        """Research review does not require installing a frozen strategy.

        ``read_files`` is what an agent's answer named as read and ``agent_run`` who made it,
        both kept with the answer.
        """
        if request.operation not in REVIEW_OPERATIONS:
            return None

        return self.door.dispatch(
            request.operation,
            WorkspaceOperationCall(
                self,
                request,
                caller,
                raw_review=True,
                read_files=read_files,
                agent_run=agent_run,
                accepted_bundle=accepted_bundle,
            ),
        )

    def _workspace_operation(
        self,
        request: PortfolioResearchOperationRequest,
        *,
        caller: OperationCaller,
    ) -> dict[str, object] | None:
        if not workspace_operation(request.operation):
            return None
        return self.door.dispatch(request.operation, WorkspaceOperationCall(self, request, caller))


__all__ = [
    "PORTFOLIO_RUN_COMMAND",
    "PortfolioResearchOperations",
    "PortfolioRunCommand",
    "task_status_body",
]


def route_client(call: WorkspaceOperationCall[PortfolioResearchOperations]) -> dict[str, object]:
    """Serve a client request without refreshing research inputs."""
    result = call.operations._client_operation(call.request, caller=call.caller)
    assert result is not None
    return result


def route_host(call: WorkspaceOperationCall[PortfolioResearchOperations]) -> dict[str, object]:
    """Serve an operation owned by the Host, the person's word on a finished work among them."""
    if call.request.operation == "RECORD_JUDGE":
        from ..evaluation.words import judged  # lazy: the works' own records, on use

        held: dict[str, object] = judged(call)
        return held
    return call.operations._execute_host(call.request, call.caller)


def route_goal(call: WorkspaceOperationCall[PortfolioResearchOperations]) -> dict[str, object]:
    """Serve a Goal operation."""
    return call.operations._execute_goal(call.request, call.caller)


def route_committee(call: WorkspaceOperationCall[PortfolioResearchOperations]) -> dict[str, object]:
    """Serve a committee request through the Host's existing authority checks."""
    return call.operations._committee(call.request, call.caller)
