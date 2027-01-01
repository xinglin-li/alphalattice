"""Actor-neutral data operations, loaded at their first request."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast

from alphalattice.control.product_host.composition.plain_refusals import explain
from alphalattice.control.product_host.maintenance.data_update import (
    DATA_UPDATE_TASK_KIND,
    WorkspaceDataUpdateCommand,
    list_question,
)
from alphalattice.control.task_control.contracts import TaskLifecycle
from alphalattice.interface.local_application.failure_codes import located_failure

if TYPE_CHECKING:
    from alphalattice.interface.local_application import portfolio_research as requests

    from . import portfolio_research_operations as host
    from .operation_route_families import WorkspaceOperationCall
    from .research_update_automation import ResearchUpdateAutomation


def execute(
    call: WorkspaceOperationCall[host.PortfolioResearchOperations],
) -> dict[str, object] | None:
    """Dispatch a workspace data and storage operation."""
    operations, request, caller = call.operations, call.request, call.caller
    match request.operation:
        case "DATA_ISSUES":
            return cast(
                dict[str, object],
                operations.data_issues.readback(
                    limit=request.history_limit or 25,
                    cursor=request.history_cursor,
                    case_token=request.data_issue_case_token,
                    delegated_by=operations._data_decisions(caller),
                ),
            )
        case "DATA_ISSUE_REOPEN":
            assert request.data_issue_symbol is not None
            return cast(
                dict[str, object],
                operations.data_issues.reopen(
                    symbol=request.data_issue_symbol,
                    quarantine_hash=request.data_issue_quarantine_hash,
                    direct_person=call.direct_person,
                ),
            )
        case "DATA_ISSUE_REVOKE":
            assert request.data_issue_grant_hash is not None
            return cast(
                dict[str, object],
                operations.data_issues.revoke(
                    grant_hash=request.data_issue_grant_hash, caller=caller
                ),
            )
        case "DATA_ISSUE_CONFIRM" | "DATA_ISSUE_PREVIEW" | "DATA_ISSUE_DELEGATE":
            return cast(
                dict[str, object],
                operations.data_issues.operate(request, caller, operations._data_decisions(caller)),
            )
        case "STORAGE_CAP_SHOW":
            return operations.storage.cap_readback()
        case "STORAGE_CAP_SET":
            assert request.storage_cap_bytes is not None
            return operations.storage.set_cap(request.storage_cap_bytes, caller=caller)
        case "STORAGE_READBACK":
            return operations.storage.readback()
        case "STORAGE_PLAN":
            if request.source_name is not None:
                return operations.storage.plan_forgetting(request.source_name)
            return operations.storage.plan()
        case "STORAGE_CONFIRM":
            assert request.storage_plan_hash is not None
            said = request.person_confirmation
            return operations.storage.confirm(
                request.storage_plan_hash,
                caller=caller,
                source_name=request.source_name,
                question=None if said is None else said.question,
            )
        case "STORAGE_PIN":
            assert request.input_binding_hash is not None and type(request.input_pinned) is bool
            return operations.storage.pin(
                request.input_binding_hash, pinned=request.input_pinned, caller=caller
            )
        case "STORAGE_EVIDENCE_REBUILD":
            assert request.evidence_index_id is not None
            return operations.storage.rebuild_evidence_index(
                request.evidence_index_id, caller=caller
            )
        case "DATA_CHANGE_CONFIRM":
            return _data_confirm(operations, request, caller=caller)
        case "DATA_UPDATE_PLAN" | "DATA_UPDATE_RUN" | "DATA_UPDATE_READBACK":
            return _data_update(operations, request, caller=caller)
    return None


def _data_confirm(
    operations: host.PortfolioResearchOperations,
    request: requests.PortfolioResearchOperationRequest,
    caller: requests.OperationCaller,
) -> dict[str, object]:
    if operations.data_update is None or request.update_plan_hash is None:
        raise ValueError("workspace_data_update.not_configured")
    automation = (
        _daily_update_of(operations, request.update_plan_hash)
        if request.later_index_changes
        else None
    )
    if request.later_index_changes and automation is None:
        raise ValueError("research_update.later_index_changes_not_offered")
    admitted = operations.data_update.confirm(request.update_plan_hash, caller=caller)
    if automation is not None:
        from .research_update_automation import relayed_yes  # lazy: with that schedule alone

        automation.take_index_changes(relayed_yes(request, operations.dispatcher.clock()))
    task = operations.workspace_session.task_control_registry.task(admitted.task_id)
    # An audit recorded onto a research update's stopped data stage resumes by that update's
    # own run; the data update's run would execute it as a data update.
    resume = (
        {}
        if task.task_kind == DATA_UPDATE_TASK_KIND
        else operations._resume_offer(admitted.task_id)
    )
    return {
        "status": "APPROVED",
        "task_id": str(admitted.task_id),
        "lifecycle": admitted.lifecycle,
        # The yes admits the Task and starts nothing: until its run is sent, no wait ends.
        "next_action": "RESUME_APPROVED_WORK"
        if resume or admitted.lifecycle == TaskLifecycle.QUEUED.value
        else None,
        "next_requests": resume
        or {"run": {"operation": "DATA_UPDATE_RUN", "update_plan_hash": request.update_plan_hash}},
    }


def _daily_update_of(
    operations: host.PortfolioResearchOperations, plan_hash: str
) -> ResearchUpdateAutomation | None:
    """The daily update that runs on the list a plan asks the person to change, where the index
    itself changed it; none for an audit, any other confirmation or a list no strategy of the
    schedule runs on."""
    automation, update = operations.automation, operations.data_update
    if automation is None or update is None or not automation.runs_on_the_list():
        return None
    return automation if update.asks_index_change(plan_hash) else None


def _offers(
    operations: host.PortfolioResearchOperations, planned: dict[str, object]
) -> dict[str, object]:
    """A plan's answer with the person's other yes beside the one it asks for: to this change of
    the index and to its later ones, while a daily update runs on that list with no such yes."""
    asks = cast(dict[str, Any], planned.get("next_templates") or {}).get("confirm")
    if asks is None:
        return planned
    automation = _daily_update_of(operations, asks["update_plan_hash"])
    if automation is None or automation.index_yes() is not None:
        return planned
    later = {**asks, "later_index_changes": True}
    return {
        **planned,
        "detail": list_question(cast(dict[str, Any], planned["change"]), later=True),
        "next_templates": {"confirm": asks, "confirm_and_later": later},
    }


def _data_update(
    operations: host.PortfolioResearchOperations,
    request: requests.PortfolioResearchOperationRequest,
    caller: requests.OperationCaller,
) -> dict[str, object]:
    if (
        request.operation == "DATA_UPDATE_READBACK"
        and request.task_id is None
        and operations.workspace_manifest.data_update is None
    ):
        return {
            "status": "AWAITING_PREPARATION",
            "detail": "No list is chosen here, so nothing is updated by the day and nothing is due."
            " A first use chooses one; its preparation sets up the daily update.",
            "inputs": None,
            "current_input_failure": None,
            "receipt": None,
            "membership": None,
            "foundation_action": "UNCHANGED_NO_RESEARCH_OR_REVIEW",
            "task_id": None,
            "task_lifecycle": None,
            "selected": False,
            "latest_task_id": None,
            "plan_hash": None,
            "retry_after_at": None,
            "next_action": None,
        }
    try:
        if operations.data_update is None:
            raise ValueError("workspace_data_update.not_configured")
        if request.operation == "DATA_UPDATE_PLAN":
            planned = operations.data_update.plan(recovery_task_id=request.recovery_task_id)
            return _offers(operations, planned)
        if request.operation == "DATA_UPDATE_READBACK":
            return operations._data_update_readback(request.task_id)
        assert request.update_plan_hash is not None
        plan = operations.data_update.prepare(request.update_plan_hash)
        reused = operations.data_update.reusable(plan)
        if reused is not None:
            # follow the Task that sealed the reused update.
            sealed = operations.data_update.receipt_task(reused)
            return {
                "status": "REUSED_EXACT",
                "task_id": None,
                **(
                    {}
                    if sealed is None
                    else {
                        "publication_task_id": str(sealed),
                        "next_requests": {
                            "read": {
                                "operation": "DATA_UPDATE_READBACK",
                                "task_id": str(sealed),
                            }
                        },
                    }
                ),
                "receipt": reused.model_dump(mode="json"),
            }
        submitted = operations.dispatcher.submit(
            WorkspaceDataUpdateCommand(operations.data_update, plan)
        )
        # Read the Task's current state after any admitted reopening.
        again = {"operation": request.operation, "update_plan_hash": request.update_plan_hash}
        answer = operations._run_answer(submitted, plan, again=again)
        return {
            **answer,
            # A refused admission's words, a provider's wait among them.
            **(
                explain(submitted.refusal_detail, **operations._network())
                if submitted.refusal_detail
                else {}
            ),
            # The update it started, read by its Task.
            **(
                {
                    "next_requests": {
                        **cast(dict[str, Any], answer.get("next_requests") or {}),
                        "show": {
                            "operation": "DATA_UPDATE_READBACK",
                            "task_id": str(submitted.task_id),
                        },
                    }
                }
                if submitted.task_id
                else {}
            ),
        }
    except FileNotFoundError:
        return {
            "status": "REFUSED",
            "failure_code": "workspace_data_update.artifact_missing",
        }
    except (ValueError, KeyError) as error:
        update_refusal: dict[str, object] = {
            "status": "REFUSED",
            **located_failure(error, "workspace_data_update.refused"),
        }
        if update_refusal["failure_code"] in {
            "workspace_data_update.plan_required",
            "workspace_data_update.stale_plan",
        }:
            # A missing or displaced plan needs a fresh plan.
            update_refusal["next_requests"] = {"replan": {"operation": "DATA_UPDATE_PLAN"}}
        return update_refusal


def route(call: WorkspaceOperationCall[host.PortfolioResearchOperations]) -> dict[str, object]:
    """Serve a data family operation."""
    result = execute(call)
    assert result is not None
    return result
