"""Upgrade, replans, Task recovery, the Guardian read and the Task listing."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import fields
from typing import (
    Any,
    Final,
    cast,
)
from uuid import UUID

from pydantic import ValidationError

from alphalattice.control.data_platform.maintenance.contracts import WorkspaceDataUpdatePlan
from alphalattice.control.product_host.composition.plain_refusals import (
    explain,
    preparation_deferral,
    refused,
    task_record_refusal,
)
from alphalattice.control.product_host.composition.portfolio_operations_core import (
    _FINISHED_LIFECYCLES,
    _RECOVERY_SOURCES,
    _TASK_PAGE_ROWS,
    _AdmitsTasks,
    _PortfolioOperationsCore,
    _runner_retry_reason,
    task_status_body,
)
from alphalattice.control.product_host.composition.research_review_outcome import (
    _review_outcome_body as _review_outcome_body,
)
from alphalattice.control.product_host.composition.task_kinds import (
    DECISION_ADVANCEMENT_SCHEMA,
)
from alphalattice.control.product_host.composition.task_recovery import (
    UPDATE_INPUTS_FIRST,
    TaskAttentionFact,
    TaskRecoveryView,
    build_task_recovery_view,
    cancellation_pending,
    finished_stop,
    replan_offer,
    settled_by,
    stop_detail,
    way_on,
)
from alphalattice.control.task_control.contracts import (
    TaskLifecycle,
    TaskRecord,
    TaskReplan,
    TaskSafeProjection,
)
from alphalattice.control.task_control.registry import (
    LEDGER_REBUILT_NEXT,
    TaskNotFoundError,
    TaskQueueHeadAuthorityError,
    TaskTransitionRejected,
    TaskVersionStale,
)
from alphalattice.control.task_control.runner import (
    RECOVERY_PREFIX_UNVERIFIABLE,
    TaskHeartbeatReadout,
)
from alphalattice.control.task_control.timing import task_timing
from alphalattice.interface.local_application.cli_contract import (
    REQUEST_PROVENANCE,
    refusal_words,
)
from alphalattice.interface.local_application.dispatcher import (
    CommandSubmission,
)
from alphalattice.interface.local_application.portfolio_research import (
    PortfolioResearchOperationRequest,
    validate_request_document,
)

_STOP_FACTS: Final = frozenset({"next_action", "network_access", "issuer_coverage"})
"""What a stop's answer takes from its owner's way on beside the words and the requests."""


class PortfolioOperationsRecovery(_PortfolioOperationsCore):
    """Upgrade, replans, Task recovery, the Guardian read and the Task listing."""

    __slots__ = ()

    def upgrade(self, request: PortfolioResearchOperationRequest) -> dict[str, object]:
        """What an upgrade touched (`upgrade_overview`), or its acknowledgement."""
        registry = self.workspace_session.task_control_registry
        if request.operation == "UPGRADE_OVERVIEW":
            batch = registry.record_collection()
            return self._upgrade_overview(
                batch.records, [task_record_refusal(task_id) for task_id in batch.refused_task_ids]
            )

        # Upgrades read their installed identities and publications on demand.
        from .upgrade_overview import (  # lazy: on use
            acknowledge_upgrade,
        )

        overview = self._upgrade_overview(registry.tasks())
        assert request.upgrade_set_hash is not None
        return acknowledge_upgrade(
            self.workspace_session.workspace,
            overview,
            confirmed=request.upgrade_set_hash,
            now=self.dispatcher.clock(),
        )

    def _installed_study_identities(self) -> dict[str, str]:
        from .upgrade_overview import (  # lazy: upgrades read installed identities on demand
            installed_study_identities,
        )

        return installed_study_identities(self.experiments.installed_implementation)

    def _upgrade_overview(
        self, tasks: tuple[TaskRecord, ...], task_refusals: list[dict[str, Any]] | None = None
    ) -> dict[str, object]:
        # Upgrades read their installed identities and publications on demand.
        from .upgrade_overview import (  # lazy: on use
            upgrade_overview,
        )

        owed = tuple(t for t in tasks if t.lifecycle is TaskLifecycle.RECOVERY_REQUIRED)
        attention = self.supervisor.attention(owed) if owed else {}
        over = {t for t, fact in attention.items() if fact.resolution == "SUCCESSOR_SUCCEEDED"}
        tasks = tuple(task for task in tasks if task.task_id not in over)
        return upgrade_overview(
            workspace=self.workspace_session.workspace,
            registry=self.workspace_session.task_control_registry,
            review=self.review,
            resume_refusal=self.resume_refusal or (lambda _task: None),
            command_running=self.dispatcher.command_running,
            tasks=tasks,
            task_refusals=task_refusals or (),
            study_identities=self._installed_study_identities(),
            failed_studies=self.sweep.failed_studies(),
        )

    def _resume_refusal(self, projection: TaskSafeProjection) -> str | None:
        """Why a Task no command is driving cannot resume under what is installed now.

        Asked only of an interrupted or queued Task this Host is not already driving:
        a queued Task whose command waits its turn is not stalled."""

        if (
            self.resume_refusal is None
            or projection.lifecycle not in {TaskLifecycle.RECOVERY_REQUIRED, TaskLifecycle.QUEUED}
            or self.dispatcher.command_running(projection.task_id)
        ):
            return None
        return self.resume_refusal(
            self.workspace_session.task_control_registry.task(projection.task_id)
        )

    @staticmethod
    def _resume_refused(before: dict[str, object]) -> dict[str, object]:
        return {
            **before,
            "status": "REFUSED",
            "failure_code": before["resume_refusal"],
            "disposition": "REFUSED_CHANGED_SINCE_ADMISSION",
            "detail": (
                "This Task cannot resume: a recovery found a stage it had verified that no "
                f"longer verifies ({before.get('latest_failure_code')}), so every resume would "
                "stop there again. Its verified stages and artifacts stay as recorded. Start "
                "fresh: cancel it and send the same request again; the new run reuses what "
                "still verifies."
                if before["resume_refusal"] == RECOVERY_PREFIX_UNVERIFIABLE
                else "This Task cannot resume: what it was admitted under has changed since (the "
                "installed code, or the binding it was planned against), and its owner refuses "
                "it as recorded. Its verified stages and artifacts stay as recorded. Cancel it "
                "and plan the same work again; the new plan is made under what is installed now."
            ),
            "next_requests": {
                "cancel": {
                    "operation": "CANCEL",
                    "task_id": before["task_id"],
                    "expected_task_hash": before["task_record_hash"],
                },
                "recovery": {"operation": "TASK_RECOVERY", "task_id": before["task_id"]},
            },
        }

    def replans(self) -> dict[str, TaskReplan]:
        """Each Task kind's re-PLAN, as the owner that admits it declares it.

        Returns:
            The declarations of every owner this service composes, by Task kind.
        """
        return {
            replan.task_kind: replan
            for owner in self._task_admission_owners()
            for replan in owner.replans
        }

    def _task_admission_owners(self) -> Iterator[_AdmitsTasks]:
        """Open lazy owners only when the recovery view needs their declarations."""
        for item in fields(self):
            owner = getattr(self, item.name)
            if (
                owner is None
                and self.manifests is not None
                and (reader := item.metadata.get("owner"))
            ):
                owner = getattr(self, reader)
            if isinstance(owner, _AdmitsTasks):
                yield owner

    def recovery_view(self, task_id: UUID, *, inputs: bool = True) -> dict[str, object]:
        """What stopped, what stays verified and what the owners permit, at one moment.

        Task Control is read once under its own lock (`board`); the dispatcher's
        two facts are read beside it. The `status` block is that same projection as
        the operation reader sees it (the dispatcher's operation-return mask), not a
        second read, so the document never mixes Task versions. The supervisor's pass reads no
        workspace `inputs`, since a running update is writing them, so its view offers no
        update plan, which only they can check.
        """
        snapshot = self.workspace_session.task_control_registry.board(task_id)
        replan = self._task_replan(snapshot.task, inputs=inputs)
        resume_refusal = self._resume_refusal(snapshot.projection)
        attention = self.supervisor.attention((snapshot.task,)).get(task_id)
        heartbeats = (
            TaskHeartbeatReadout(signals=(), unreadable=())
            if snapshot.execution is None
            else self.heartbeats.read(snapshot.execution.execution_id)
        )
        view = build_task_recovery_view(
            replans=self.replans(),
            snapshot=snapshot,
            running=self.dispatcher.command_running(task_id),
            worker_failure=self.dispatcher.failure(task_id),
            heartbeats=heartbeats,
            recoverable_kinds=(
                self.recoverable_task_kinds() if self.recoverable_task_kinds else frozenset()
            ),
            observed_at=self.dispatcher.clock(),
            blocked_retry_reason=self.experiments.blocked_retry_reason(snapshot.task)
            or _runner_retry_reason(snapshot.task),
            resume_refusal=resume_refusal,
            replan_refusal=str(replan["detail"]) if replan and "failure_code" in replan else None,
            attention=attention,
        )
        status = task_status_body(self.dispatcher.masked(snapshot.projection))
        timing = task_timing(
            snapshot.task,
            snapshot.work_items,
            now=view.observed_at,
            selected_stage=snapshot.projection.current_stage,
        )
        status["timing"] = timing
        stage_timing = cast(dict[str, object] | None, timing["selected_stage"])
        status["stage_timing"] = stage_timing
        status["stage_updated_at"] = stage_timing["updated_at"] if stage_timing else None
        status["worker_failure"] = self.dispatcher.failure(task_id)
        status["task_record_hash"] = snapshot.projection.task_record_hash
        status["resume_refusal"] = resume_refusal
        body: dict[str, object] = {**view.model_dump(mode="json"), "status": status}
        if not inputs and (replan or {}).get("operation") == "RESEARCH_UPDATE_PLAN":
            body["actions"] = [
                action
                for action in cast(list[Any], body["actions"])
                if action["action"] != "REPLAN" or not action["available"]
            ]
        # Each permitted versioned action, bound to the Task and version this view read, so
        # `recovery run --from` sends what was seen; one moved since is refused, unapplied.
        versioned = {"RECOVER", "CANCEL"}
        available = [a for a in cast(list[Any], body.get("actions") or []) if a.get("available")]
        offered = {
            str(action["action"]).lower(): {
                "operation": action["operation"],
                "task_id": str(task_id),
                "expected_task_hash": snapshot.projection.task_record_hash,
            }
            for action in available
            if action.get("operation") in versioned
        }
        # The owner's verified durable declaration supplies every field. A stopped source
        # version is carried only when its declaration has a distinct preview and admission.
        if replan and "operation" in replan and any(a["action"] == "REPLAN" for a in available):
            offered["replan"] = replan
        if replan and "failure_code" in replan:
            offered.update(cast(dict[str, Any], replan.get("next_requests") or {}))
        # A blocked Task's owner's own way on, as its status offers it; the read is admitted,
        # so the stop is data and its action, or else its offer, leads.
        code = snapshot.projection.latest_failure_code
        way = (
            self._stopped_way(task_id, code, "BLOCKED", replan or {})
            if code and snapshot.projection.lifecycle is TaskLifecycle.BLOCKED
            else {}
        )
        context = self.review.task_subject(snapshot.task) if self.review else {}
        from ..data_preparation.application import (  # lazy: preparation Task status
            TASK_KIND as PREPARATION_TASK_KIND,
        )

        if snapshot.task.task_kind == PREPARATION_TASK_KIND:
            context.update(self.preparation.task_subject(snapshot.task))
        elif self.data_update and snapshot.task.task_kind == self.data_update.task_kind:
            context.update(self.data_update.task_subject(snapshot.task))
        body.update({key: value for key, value in context.items() if key != "next_requests"})
        subject = cast(dict[str, object], context.get("next_requests") or {})
        way_on(body, way, offered, subject, snapshot.projection.lifecycle in _RECOVERY_SOURCES)
        self._led_on(body, snapshot.task, attention)
        return body

    def _task_replan(self, task: TaskRecord, *, inputs: bool = True) -> dict[str, object] | None:
        """Bind a stopped Task's preview through its composed owner."""
        code = getattr(task, "failure_code", None)
        if code == "data.truth_review_required":
            return {
                "failure_code": code,
                **refusal_words(code),
                "next_requests": {"issues": {"operation": "DATA_ISSUES"}},
            }
        offer = cast(dict[str, object] | None, replan_offer(task, self._task_replan_owner(task)))
        if (
            inputs
            and offer is not None
            and offer.get("operation") == "RESEARCH_UPDATE_PLAN"
            and (state := self._inputs_readiness()) not in {None, "RESEARCH_READY"}
        ):  # its plan would be refused until the data update settles the inputs
            code = f"strategy_score.workspace_inputs_not_ready:{state}"
            if (holder := self._settling()) is None:
                offered = {"data_update": {"operation": "DATA_UPDATE_PLAN"}}
                return {
                    "failure_code": code,
                    "next_requests": offered,
                    "detail": UPDATE_INPUTS_FIRST,
                }
            follow = {
                "status": {"operation": "STATUS", "task_id": str(holder.task_id)},
                "read_again": {"operation": "TASK_RECOVERY", "task_id": str(task.task_id)},
            }
            return {"failure_code": code, "next_requests": follow, "detail": settled_by(holder)}
        return offer

    def _offers_replan(self, task: TaskRecord) -> bool:
        return "operation" in (self._task_replan(task) or {})

    def _task_replan_owner(self, task: TaskRecord) -> tuple[TaskReplan, Any] | None:
        """Find the owner behind the current composed replan declaration."""
        declaration = self.replans().get(task.task_kind)
        if declaration is None:
            return None
        for owner in self._task_admission_owners():
            if declaration in owner.replans:
                return declaration, owner
        return None

    @staticmethod
    def _normalized_operation_request(
        request: PortfolioResearchOperationRequest,
    ) -> dict[str, object]:
        """Return the JSON form of an operation, without recovery provenance fields."""
        values = {
            item.name: getattr(request, item.name)
            for item in fields(request)
            if item.name not in {"recovery_task_id", "recovery_task_hash"}
            and getattr(request, item.name) is not None
        }
        return cast(
            dict[str, object],
            validate_request_document(values).model_dump(mode="json", exclude_none=True),
        )

    def _normalized_replan_request(self, request: Mapping[str, object]) -> dict[str, object]:
        """Validate and normalize one owner-supplied operation request."""
        typed = validate_request_document(dict(request)).to_operation_request()
        return self._normalized_operation_request(typed)

    def _recovery_context(
        self, request: PortfolioResearchOperationRequest
    ) -> tuple[TaskRecord, TaskReplan, bool, dict[str, object]] | dict[str, object] | None:
        """Validate a replan preview or its exact previously offered admission."""
        source_id = request.recovery_task_id
        source_hash = request.recovery_task_hash
        if source_id is None and source_hash is None:
            return None
        if source_id is None or source_hash is None:
            return self._stale_recovery_context(
                source_id, code="portfolio_research.recovery_context_pair_required"
            )
        not_offered = "portfolio_research.recovery_request_not_offered"
        registry = self.workspace_session.task_control_registry
        try:
            source = registry.task(source_id)
        except TaskNotFoundError:
            raise
        if source.record_hash != source_hash:
            return self._stale_recovery_context(source_id)
        if source.lifecycle not in _RECOVERY_SOURCES:
            return self._stale_recovery_context(source_id, code=not_offered)
        owned = self._task_replan_owner(source)
        if owned is None:
            return self._stale_recovery_context(source_id, code=not_offered)
        declaration, _owner = owned
        if declaration.preview is None or request.operation not in {
            declaration.preview,
            declaration.admitting,
        }:
            return self._stale_recovery_context(source_id, code=not_offered)
        try:
            normalized = self._normalized_operation_request(request)
            if request.operation == declaration.preview:
                expected_offer = self._task_replan(source)
                if expected_offer is None:
                    return self._stale_recovery_context(source_id, code=not_offered)
                expected = self._normalized_replan_request(expected_offer)
                if normalized != expected:
                    return self._stale_recovery_context(source_id, code=not_offered)
                if declaration.preview == declaration.admitting:
                    try:
                        registry.record_recovery_link(
                            source_task_id=source.task_id,
                            source_record_hash=source.record_hash,
                            admission_request=cast(dict[str, Any], normalized),
                            observed_at=self.dispatcher.clock(),
                        )
                    except (TaskVersionStale, TaskTransitionRejected):
                        return self._stale_recovery_context(source_id)
                    return source, declaration, False, normalized
                return source, declaration, True, normalized
        except (KeyError, TypeError, ValueError, ValidationError):
            return self._stale_recovery_context(source_id, code=not_offered)
        # The registry read is outside the malformed-request handler: database authority
        # failures must retain the Task Control refusal instead of being called a bad request.
        previews = registry.recovery_links(source_id)
        if not any(
            link.source_record_hash == source_hash
            and link.successor_task_id is None
            and link.admission_request == normalized
            for link in previews
        ):
            return self._stale_recovery_context(source_id, code=not_offered)
        return source, declaration, False, normalized

    def _stale_recovery_context(
        self,
        source_id: UUID | None,
        *,
        code: str = "local_application.confirmation_stale",
    ) -> dict[str, object]:
        """Return the located refusal with a request to refresh this Task's recovery view."""
        answer: dict[str, object] = {
            **refused(code),
            "refused_at": "OPERATION_ENTRY",
            "next_requests": {
                "recovery": {
                    "operation": "TASK_RECOVERY",
                    **({"task_id": str(source_id)} if source_id is not None else {}),
                }
            },
        }
        if source_id is None:
            return answer
        answer["task_id"] = str(source_id)
        try:
            source = self.workspace_session.task_control_registry.task(source_id)
        except TaskNotFoundError:
            return answer
        answer["lifecycle"] = source.lifecycle.value
        answer["task_record_hash"] = source.record_hash
        return answer

    @staticmethod
    def _rewrite_admission_offer(
        value: object, operation: str, source_id: UUID, source_hash: str
    ) -> tuple[object, list[dict[str, object]]]:
        """Bind the matching owner request anywhere in its mapping or list of offers."""
        if isinstance(value, Mapping):
            if value.get("operation") == operation:
                offer = dict(value)
                original = dict(offer)
                offer["recovery_task_id"] = str(source_id)
                offer["recovery_task_hash"] = source_hash
                return offer, [original]
            found: list[dict[str, object]] = []
            rewritten: dict[object, object] = {}
            for key, item in value.items():
                updated, matches = PortfolioOperationsRecovery._rewrite_admission_offer(
                    item, operation, source_id, source_hash
                )
                rewritten[key] = updated
                found.extend(matches)
            return (rewritten if found else value), found
        if isinstance(value, list):
            found = []
            rewritten_items: list[object] = []
            for item in value:
                updated, matches = PortfolioOperationsRecovery._rewrite_admission_offer(
                    item, operation, source_id, source_hash
                )
                rewritten_items.append(updated)
                found.extend(matches)
            return (rewritten_items if found else value), found
        return value, []

    def _recovery_preview_answer(
        self, source: TaskRecord, declaration: TaskReplan, body: dict[str, object]
    ) -> dict[str, object]:
        """Persist each actual filled admission request and carry its exact source pair."""
        next_requests = body.get("next_requests")
        if next_requests is None:
            return body
        rewritten, matches = self._rewrite_admission_offer(
            next_requests,
            declaration.admitting,
            source.task_id,
            source.record_hash,
        )
        if not matches:
            return body
        registry = self.workspace_session.task_control_registry
        asked = [self._normalized_replan_request(match) for match in matches]
        # A plan made in the Task's place has written which run goes on, and may have ended it.
        written = [link.admission_request for link in registry.recovery_links(source.task_id)]
        if "replaces_task_id" in body and all(request in written for request in asked):
            return body
        try:
            for admission_request in asked:
                registry.record_recovery_link(
                    source_task_id=source.task_id,
                    source_record_hash=source.record_hash,
                    admission_request=cast(dict[str, Any], admission_request),
                    observed_at=self.dispatcher.clock(),
                )
        except (TaskVersionStale, TaskTransitionRejected):
            return self._stale_recovery_context(source.task_id)
        return {**body, "next_requests": rewritten}

    def _recovery_admission_answer(
        self,
        source: TaskRecord,
        admission_request: dict[str, object],
        body: dict[str, object],
    ) -> dict[str, object]:
        """Link only the distinct canonical same-kind Task the admitted operation returned."""
        value = body.get("task_id")
        if not isinstance(value, str):
            return body
        try:
            successor_id = UUID(value)
        except ValueError:
            return body
        if successor_id == source.task_id:
            return body
        try:
            successor = self.workspace_session.task_control_registry.task(successor_id)
        except TaskNotFoundError:
            return body
        if successor.task_kind != source.task_kind:
            return body
        self.workspace_session.task_control_registry.record_recovery_link(
            source_task_id=source.task_id,
            source_record_hash=source.record_hash,
            admission_request=cast(dict[str, Any], admission_request),
            successor_task_id=successor_id,
            observed_at=self.dispatcher.clock(),
        )
        return body

    def _run_answer(
        self,
        sent: CommandSubmission,
        data_plan: WorkspaceDataUpdatePlan | None = None,
        *,
        preparation_plan_hash: str | None = None,
        preparation_grant_hash: str | None = None,
        again: Mapping[str, object] | None = None,
    ) -> dict[str, Any]:
        """A run's answer by its Task as its status reads it, not the state it was admitted
        in: a stopped one with its stop's code, words and way on, an update resumed on its
        own move's checkpoint saying so. A refused admission names its code; a deferral refused
        before its retry time, that time, read for `data_plan`, and the run to send `again` then.
        """
        if sent.task_id is None:
            refused: dict[str, Any] = sent.answer()
            if (
                sent.refusal_detail == "workspace_data_update.retry_not_due"
                and data_plan is not None
                and self.data_update is not None
            ):
                retry = self.data_update.retry_after(data_plan)
                refused["retry_after_at"] = None if retry is None else retry.isoformat()
                refused |= {"next_requests": {"run": again}} if again else {}
            if (
                sent.refusal_detail == "workspace_preparation.retry_not_due"
                and preparation_plan_hash
            ):
                task = self.preparation.deferred_task(preparation_plan_hash)
                retry = None if task is None else self.preparation.retry_after(task)
                return preparation_deferral(
                    {
                        **refused,
                        "task_id": str(task.task_id) if task else None,
                        "plan_hash": preparation_plan_hash,
                        "retry_after_at": retry.isoformat() if retry else None,
                    },
                    grant_hash=preparation_grant_hash,
                )
            return refused
        projection = self.dispatcher.status(sent.task_id)
        return {
            "status": sent.disposition,
            "task_id": str(sent.task_id),
            "lifecycle": projection.lifecycle.value,
            "failure_code": None,
            **self._stopped_answer(projection),
            **(self.research_updates.resumed(sent.task_id) if self.research_updates else {}),
        }

    def _stopped_answer(self, projection: TaskSafeProjection) -> dict[str, Any]:
        """Cancellation or stop, with its owner's words and next request."""
        state = projection.lifecycle.value
        if projection.lifecycle is TaskLifecycle.CANCEL_REQUESTED:
            return cast(dict[str, Any], cancellation_pending(projection.task_id))
        if projection.lifecycle not in _RECOVERY_SOURCES:
            return {}
        task_id, code = projection.task_id, projection.latest_failure_code
        way = self._stopped_way(task_id, code, state) if code else {}
        answer: dict[str, Any] = {
            "lifecycle": state,
            **{key: value for key, value in way.items() if key in _STOP_FACTS},
        }
        answer["detail"] = way.get("detail") or stop_detail(
            projection.task_kind, code or "", "TASK_CONTROL"
        )
        if state == "BLOCKED":
            answer["failure_code"] = code
        elif code == "task_control.child_start_failed":
            answer["failure_code"] = code
            answer.update({key: way[key] for key in ("detail", "next_action") if key in way})
        offered = self._resume_offer(task_id) if state == "BLOCKED" else {}
        if code != "data.truth_review_required":
            offered["recovery"] = {"operation": "TASK_RECOVERY", "task_id": str(task_id)}
        way_on(answer, way, offered, {}, True)
        return answer

    def _resume_offer(self, task_id: UUID) -> dict[str, object]:
        """A stopped update's resume: its own plan run again, where its stop is one a rerun
        resumes.

        A data update and a research update stop in the data update's stages, whose owner says
        which stops a rerun resumes; each is offered through the door that reruns its kind.
        """
        from ..maintenance.data_update import (  # lazy: owner of a deferred Task
            DATA_UPDATE_TASK_KIND,
        )
        from .decision_advancement import PLANNED_ANEW  # lazy: owner of a stopped day

        if self.data_update is None:
            return {}
        task = self.workspace_session.task_control_registry.task(task_id)
        door = (
            "DATA_UPDATE_RUN"
            if task.task_kind == DATA_UPDATE_TASK_KIND
            else "RESEARCH_UPDATE_RUN"
            if task.input.input_schema_id == DECISION_ADVANCEMENT_SCHEMA
            else None
        )
        plan = task.input.payload.get("plan")
        if (
            door is None
            or task.lifecycle is not TaskLifecycle.BLOCKED
            or not self.data_update.resumes(task.failure_code)
            or (door == "RESEARCH_UPDATE_RUN" and task.failure_code in PLANNED_ANEW)
            or not isinstance(plan, dict)
        ):
            return {}
        return {"resume": {"operation": door, "update_plan_hash": str(plan["content_hash"])}}

    def _stopped_way(
        self, task_id: UUID, code: str, lifecycle: str, replan: dict[str, object] | None = None
    ) -> dict[str, Any]:
        """Name this stopped Task's lawful continuation, on the `replan` its answer already read."""
        book = (
            self.experiments.book_source(task_id)
            if code.startswith("portfolio_research.")
            else None
        )
        way = explain(
            code,
            task_id=str(task_id),
            lifecycle=lifecycle,
            portfolio=book,
            **self._network(),
        )
        # A code the door's table words reads in those words when its owner adds none, as a
        # refusal does at the door (OP4): a walk refused before it opens says why.
        way = way or dict(refusal_words(code) or {})
        way = self.review.next_install(way, task_id, code) if self.review else way
        task = self.workspace_session.task_control_registry.task(task_id)
        way = {**way, **self.goals.held_file_way(task)}
        if code == "research_update.parent_advanced" and self.research_updates is not None:
            published = self.research_updates.overtaken_positions(task)
            if published:
                return {**way, **published}
        request = self._task_replan(task) if replan is None else replan
        if request:
            offered = cast(dict[str, Any], way.get("next_requests") or {})
            continuation = (
                {"replan": request}
                if "operation" in request
                else cast(dict[str, Any], request.get("next_requests") or {})
            )
            way = {**way, "next_requests": {**offered, **continuation}}
            if "read_again" in continuation:  # the step is the running Task's, and so the words
                way["detail"] = request["detail"]
        return self.goals.preparation_recovery(way, REQUEST_PROVENANCE.get(), code)

    def guardian(self) -> dict[str, object]:
        """Read every Task not finished at once, as Guanyin sees it, for the PM.

        Each is its own recovery view, projected: its liveness, its real progress in stages,
        the work it keeps, its incidents and the recovery its owners permit (GY).
        Nothing here repairs or retries; a finished Task is its readback's, not this read's.
        """
        entries = []
        counts: dict[str, int] = {}
        batch = self.workspace_session.task_control_registry.record_collection()
        refusals = [task_record_refusal(task_id) for task_id in batch.refused_task_ids]
        for task in batch.records:
            if task.lifecycle in _FINISHED_LIFECYCLES:
                continue
            try:
                view = self.recovery_view(task.task_id)
            except TaskQueueHeadAuthorityError:
                raise  # the unreadable dependency belongs to the queue head, not this peer
            except (ValueError, KeyError, OSError):
                refusals.append(task_record_refusal(str(task.task_id)))
                continue
            if finished_stop(task.lifecycle, cast(dict[str, object], view["attention"])):
                continue
            stages = cast(list[dict[str, object]], view["stages"])
            health = cast(dict[str, object], view["health"])
            counts[str(health["status"])] = counts.get(str(health["status"]), 0) + 1
            entries.append(
                {
                    "task_id": view["task_id"],
                    "task_kind": view["task_kind"],
                    "lifecycle": view["lifecycle"],
                    "health": health,
                    "liveness": view["liveness"],
                    "progress": {
                        "verified_stage_count": view["verified_stage_count"],
                        "total_stage_count": view["total_stage_count"],
                        "current_stage": cast(dict[str, object], view["status"])["current_stage"],
                    },
                    "preserved_stages": [
                        stage["stage_id"] for stage in stages if stage["lifecycle"] == "VERIFIED"
                    ],
                    "incidents": view["incidents"],
                    "actions": [
                        action
                        for action in cast(list[dict[str, object]], view["actions"])
                        if action["available"]
                    ],
                    "next_requests": {
                        "recovery": {"operation": "TASK_RECOVERY", "task_id": view["task_id"]}
                    },
                }
            )
        return {
            "status": "TASK_GUARDIAN",
            **({"refusals": refusals} if refusals else {}),
            # Guanyin's own mode, read from its view rather than restated here.
            "guardian_mode": TaskRecoveryView.model_fields["guardian_mode"].default,
            "tasks": entries,
            "counts": counts,
            "detail": (
                f"{len(entries)} Task{'' if len(entries) == 1 else 's'} not finished."
                if entries
                else "Some Task records could not be read."
                if refusals
                else "No Task is running, waiting or stopped."
            ),
        }

    def tasks(
        self,
        *,
        agent_session: str | None = None,
        limit: int = 50,
        cursor: str | None = None,
    ) -> dict[str, object]:
        """The workspace's Tasks; or one agent session's, a page at a time.

        A session's page names each Task's submitter, final lifecycle and the artifact its owner
        reads back now: the activity feed's own readback, never the feed.

        Args:
            agent_session: The agent session whose Tasks to list; none lists every Task.
            limit: How many of the session's Tasks one page holds, at most 50.
            cursor: The `next_cursor` the session's previous page answered.

        Returns:
            The rows; a session's listing adds `next_cursor`.
        """
        registry = self.workspace_session.task_control_registry
        batch = registry.record_collection()
        records = {record.task_id: record for record in batch.records}
        attention = self.supervisor.attention(batch.records)
        if agent_session is None:
            all_tasks: dict[str, object] = {
                "tasks": [
                    self._task_row(value, records[value.task_id], attention.get(value.task_id))
                    for value in self.dispatcher.active()
                    if value.task_id in records
                ]
            }
            if batch.refused_task_ids:
                all_tasks["refusals"] = [
                    task_record_refusal(task_id) for task_id in batch.refused_task_ids
                ]
            return all_tasks
        submitted = registry.submitted_by_session(agent_session)
        if cursor is not None:
            position = next(
                (i for i, (task_id, _) in enumerate(submitted) if str(task_id) == cursor), None
            )
            if position is None:
                return {"status": "REFUSED", "failure_code": "tasks.cursor_moved_reload"}
            submitted = submitted[position + 1 :]
        page = submitted[: min(limit, _TASK_PAGE_ROWS)]
        projection_batch = registry.projection_collection(task_id for task_id, _ in page)
        projected = {value.task_id: value for value in projection_batch.projections}
        refused_ids = frozenset(projection_batch.refused_task_ids)
        canonical_refused_ids = frozenset(batch.refused_task_ids)
        rows: list[dict[str, object]] = []
        for task_id, agent in page:
            if task_id in refused_ids or task_id not in records:
                continue
            projection = projected.get(task_id) or self.dispatcher.status(task_id)
            final = self.dispatcher.final_lifecycle(projection)
            rows.append(
                {
                    **self._task_row(projection, records[task_id], attention.get(task_id)),
                    "submitted_by": agent.model_dump(mode="json"),
                    "final_state": None if final is None else final.value,
                    "artifact": (
                        self._read_back(projection) if final is TaskLifecycle.SUCCEEDED else None
                    ),
                }
            )
        answer: dict[str, object] = {
            "tasks": rows,
            "next_cursor": str(page[-1][0]) if len(submitted) > len(page) else None,
        }
        refusals = [
            task_record_refusal(str(task_id))
            for task_id, _ in page
            if str(task_id) in canonical_refused_ids and task_id not in refused_ids
        ]
        refusals.extend(
            self.task_projection_refusal(task_id) for task_id in projection_batch.refused_task_ids
        )
        if refusals:
            answer["refusals"] = refusals
        return answer

    @staticmethod
    def task_queue_authority_refusal(error: TaskQueueHeadAuthorityError) -> dict[str, object]:
        """Name the unreadable queue dependency without assigning a peer a false failure."""
        return {
            **refused("task_control.database_authority_unreadable"),
            "queue_head_task_id": error.task_id,
            "next_requests": {
                "workspace": {"operation": "WORKSPACE_SHOW"},
                "backups": {"operation": "WORKSPACE_BACKUPS"},
            },
        }

    @staticmethod
    def task_projection_refusal(task_id: UUID) -> dict[str, object]:
        """Name an unreadable Task projection without inventing its state."""
        code = "task_control.projection_unavailable"
        return {
            "task_id": str(task_id),
            "status": "REFUSED",
            "failure_code": code,
            **refusal_words(code),
            "next_requests": {
                "workspace": {"operation": "WORKSPACE_SHOW"},
                "backups": {"operation": "WORKSPACE_BACKUPS"},
            },
        }

    def _task_row(
        self,
        value: TaskSafeProjection,
        record: TaskRecord,
        attention: TaskAttentionFact | None = None,
    ) -> dict[str, object]:
        return {
            **task_status_body(value),
            "running_seconds": task_timing(
                record,
                (),
                now=self.dispatcher.clock(),
            )["running_seconds"],
            **self._evidence_completion(value),
            "task_record_hash": value.task_record_hash,
            **({"attention": attention.model_dump(mode="json")} if attention is not None else {}),
            **(
                {"detail": stop_detail(value.task_kind, value.latest_failure_code, "TASK_CONTROL")}
                if value.latest_failure_code == "task_control.ledger_rebuilt"
                else {}
            ),
            **(
                {"stop_next": LEDGER_REBUILT_NEXT}
                if value.latest_failure_code == "task_control.ledger_rebuilt"
                and self._offers_replan(record)
                else {}
            ),
            "resume_refusal": self._resume_refusal(value),
        }
