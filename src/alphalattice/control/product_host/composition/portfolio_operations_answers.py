"""Agent answers: recording, their accepted context and its observation."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from uuid import UUID

from alphalattice.control.product_host.composition.portfolio_operations_core import (
    _PortfolioOperationsCore,
)
from alphalattice.control.product_host.composition.research_review_outcome import (
    _review_outcome_body as _review_outcome_body,
)
from alphalattice.interface.local_application.cli_contract import (
    REQUEST_PROVENANCE,
    refusal_words,
)
from alphalattice.interface.local_application.goals import (
    GoalAcceptedAnswerReceipt,
    GoalSession,
)
from alphalattice.interface.local_application.native_bridge import (
    deliver_accepted_answer,
)
from alphalattice.protocols.actor_execution.answers import (
    AgentAnswerRecord,
)
from alphalattice.protocols.actor_execution.bundles import AgentBundleRecord


class PortfolioOperationsAnswers(_PortfolioOperationsCore):
    """Agent answers: recording, their accepted context and its observation."""

    __slots__ = ()

    def record_agent_answer(
        self,
        bundle: AgentBundleRecord | None,
        body: Mapping[str, object],
        *,
        accepted_receipt: GoalAcceptedAnswerReceipt | None = None,
    ) -> dict[str, object] | None:
        """Wire one sealed answer to the shared native observation owner."""
        view = body.get("answer")
        delivery = view.get("accepted_delivery") if isinstance(view, dict) else None
        if body.get("disposition") not in {"ADMITTED", "REUSED_EXACT"}:
            return None
        provenance = REQUEST_PROVENANCE.get()
        references: dict[str, object] = {
            **({"host": provenance.vendor} if provenance is not None and provenance.vendor else {}),
            **(
                {"session_id": provenance.session}
                if provenance is not None and provenance.session
                else {}
            ),
            **({"bundle_reference": bundle.record_hash} if bundle is not None else {}),
            **({"task_id": body["task_id"]} if body.get("task_id") else {}),
        }

        def unavailable(reason: str, *missing: str) -> dict[str, object]:
            code = f"native_bridge.{reason}"
            return {
                "status": "UNAVAILABLE",
                "reason": code,
                **(refusal_words(code) or refusal_words("native_bridge.accepted_delivery_failed")),
                "missing": list(missing),
                **references,
            }

        if not isinstance(delivery, dict):
            if isinstance(view, dict) and view.get("verdict") in {"ACCEPTED", "DONE"}:
                return unavailable("accepted_delivery_unavailable", "accepted_delivery")
            return None
        if delivery.get("status") == "UNAVAILABLE":
            raise ValueError("native_bridge.accepted_delivery_unavailable")
        record = AgentAnswerRecord.model_validate(delivery["answer_record"])
        if record.verdict.value not in {"ACCEPTED", "DONE"}:
            return None
        references.update(answer_reference=record.record_hash, task_id=delivery["task_id"])
        run = record.agent_run
        if run is not None:
            references.update(host=run.host, session_id=run.session_id)
        if bundle is None:
            return unavailable("accepted_bundle_unavailable", "accepted_bundle")
        if run is None:
            return unavailable("accepted_author_not_observed", "accepted_author")
        if provenance is None or (provenance.vendor, provenance.session) != (
            run.host,
            run.session_id,
        ):
            return unavailable("parent_session_mismatch", "parent_session")
        task = self.workspace_session.task_control_registry.task(UUID(str(delivery["task_id"])))
        original_session = GoalSession(vendor=run.host, session_id=run.session_id)
        if accepted_receipt is None:
            return unavailable("accepted_context_unavailable", "first_accepted_context")
        receipt = accepted_receipt
        if (
            receipt.session != original_session
            or receipt.task_id != task.task_id
            or receipt.bundle_reference != bundle.record_hash
            or receipt.answer_reference != record.record_hash
            or receipt.bundle_role != bundle.role
            or receipt.verdict != record.verdict.value
        ):
            return unavailable("accepted_context_unavailable", "first_accepted_context")
        original_goal = receipt.goal_id
        if self.observer is None:
            return unavailable("history_unavailable", "native_history")
        observer = self.observer
        workspace = self.workspace_session.workspace
        found = self._session_binding(
            (original_session.vendor, original_session.session_id), Path(workspace)
        )
        if found is None:
            return unavailable("binding_mismatch", "native_binding")
        project, binding = found
        result = deliver_accepted_answer(
            project,
            binding,
            bundle=bundle,
            answer=record,
            contribution=delivery["contribution"],
            task_id=str(task.task_id),
            admitted_at=task.admitted_at,
            publish=lambda document: self.declare_event(
                observer, document, accepted_receipt=receipt
            ),
        )
        if result is not None and result.get("status") == "DELIVERED":
            result.update(
                original_session_host=original_session.vendor,
                original_session_id=original_session.session_id,
                original_goal_id=None if original_goal is None else str(original_goal),
            )
        return result

    def capture_accepted_answer_context(
        self, bundle: AgentBundleRecord | None, body: Mapping[str, object]
    ) -> GoalAcceptedAnswerReceipt | None:
        """Freeze the first genuine acceptance's prior packet before optional delivery.

        Called under the submission's mutation gate, it reads only product owner records, never
        native files or a Host; its caller isolates failures from the answer.
        """
        view = body.get("answer")
        delivery = view.get("accepted_delivery") if isinstance(view, dict) else None
        if bundle is None or not isinstance(delivery, dict) or "answer_record" not in delivery:
            return None
        record = AgentAnswerRecord.model_validate(delivery["answer_record"])
        run, provenance = record.agent_run, REQUEST_PROVENANCE.get()
        if (
            record.verdict.value not in {"ACCEPTED", "DONE"}
            or run is None
            or provenance is None
            or (provenance.vendor, provenance.session) != (run.host, run.session_id)
        ):
            return None
        task = self.workspace_session.task_control_registry.task(UUID(str(delivery["task_id"])))
        session = GoalSession(vendor=run.host, session_id=run.session_id)
        context = self.goals.accepted_answer_context(
            bundle_reference=bundle.record_hash,
            answer_reference=record.record_hash,
            session=session,
            first_submission=delivery.get("first_submission") is True,
            provenance=provenance,
        )
        return GoalAcceptedAnswerReceipt(
            **context.model_dump(),
            session=session,
            task_id=task.task_id,
            bundle_reference=bundle.record_hash,
            answer_reference=record.record_hash,
            bundle_role=bundle.role,
            verdict="ACCEPTED" if record.verdict.value == "ACCEPTED" else "DONE",
        )

    def observe_accepted_answer(
        self,
        body: dict[str, object],
        bundle: AgentBundleRecord | None,
        *,
        accepted_receipt: GoalAcceptedAnswerReceipt | None = None,
    ) -> dict[str, object]:
        """Keep observation optional at each accepted-answer door; a thread files its own."""
        from . import committee  # lazy: this operation reads the committee

        if committee.threaded(self.goals.store, bundle):
            return body
        failures = self.observer_failures
        conversation = self._observe(
            lambda: self.record_agent_answer(bundle, body, accepted_receipt=accepted_receipt)
        )
        if conversation is not None:
            body["conversation"] = conversation
        elif self.observer_failures > failures:
            view = body.get("answer")
            delivery = view.get("accepted_delivery") if isinstance(view, dict) else None
            unavailable_delivery = (
                isinstance(delivery, dict) and delivery.get("status") == "UNAVAILABLE"
            )
            reason = (
                "native_bridge.accepted_delivery_unavailable"
                if unavailable_delivery
                else "native_bridge.accepted_delivery_failed"
            )
            provenance = REQUEST_PROVENANCE.get()
            body["conversation"] = {
                "status": "UNAVAILABLE",
                "reason": reason,
                **refusal_words(reason),
                "missing": [
                    "accepted_delivery" if unavailable_delivery else "accepted_answer_delivery"
                ],
                **({"bundle_reference": bundle.record_hash} if bundle is not None else {}),
                **({"task_id": body["task_id"]} if body.get("task_id") else {}),
                **(
                    {"host": provenance.vendor}
                    if provenance is not None and provenance.vendor
                    else {}
                ),
                **(
                    {"session_id": provenance.session}
                    if provenance is not None and provenance.session
                    else {}
                ),
            }
        return body
