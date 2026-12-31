"""PLAN, RUN and STATUS, readbacks, positions, ways on and pending decisions."""

from __future__ import annotations

from contextlib import suppress
from datetime import datetime
from functools import partial
from time import monotonic
from typing import (
    TYPE_CHECKING,
    Any,
    Final,
    cast,
)
from uuid import UUID

from alphalattice.capabilities.domain_contracts.source_identity import (
    source_read_admission,
)
from alphalattice.control.product_host.composition.plain_refusals import (
    deferral,
    preparation_deferral,
    refused,
    task_record_refusal,
)
from alphalattice.control.product_host.composition.portfolio_operations_core import (
    _LIVE_LIFECYCLES,
    _RECOVERY_SOURCES,
    _REVIEW_TASK_KIND,
    PORTFOLIO_RUN_COMMAND,
    PortfolioRunCommand,
    _PortfolioOperationsCore,
    task_status_body,
)
from alphalattice.control.product_host.composition.research_review_outcome import (
    _review_outcome_body as _review_outcome_body,
)
from alphalattice.control.product_host.composition.review_updates import (
    sealed_readback,
)
from alphalattice.control.product_host.composition.task_kinds import (
    DECISION_ADVANCEMENT_SCHEMA,
    RESEARCH_EXPERIMENT_TASK_KIND,
    STRATEGY_ACTIVATION_TASK_KIND,
    STRATEGY_JUDGE_TASK_KIND,
    STRATEGY_REPRODUCE_TASK_KIND,
    STRATEGY_SET_TASK_KIND,
    WORKSPACE_DATA_UPDATE_TASK_KIND,
)
from alphalattice.control.product_host.composition.task_recovery import (
    TaskAttentionFact,
    resolved_read,
    stop_detail,
)
from alphalattice.control.task_control.contracts import (
    TaskLifecycle,
    TaskRecord,
    TaskSafeProjection,
)
from alphalattice.control.task_control.registry import (
    TaskNotFoundError,
    TaskQueueFull,
)
from alphalattice.control.task_control.timing import read_stage_spans, task_timing
from alphalattice.foundation.feature_engine.runtime.strategy_days import supports_sector_research
from alphalattice.interface.local_application.cli_contract import (
    REQUEST_PROVENANCE,
    waits_for,
)
from alphalattice.interface.local_application.portfolio_research import (
    LocalApplicationError,
    OperationCaller,
    PortfolioResearchOperationRequest,
    _spec_document,
    public_control_document,
    spec_from_document,
)
from alphalattice.investment.portfolio_strategy_lab.application.contracts import (
    PortfolioResearchResult,
    PortfolioResearchSpec,
)
from alphalattice.investment.portfolio_strategy_lab.application.strategy_package import (
    FrozenStrategyPackage,
)
from alphalattice.investment.portfolio_strategy_lab.application.task import (
    portfolio_research_task_input,
)
from alphalattice.kernel.config import HOST_ITSELF
from alphalattice.kernel.execution import EVENTS, EventDeadline
from alphalattice.kernel.telemetry import resolved_input

if TYPE_CHECKING:
    from alphalattice.control.product_host.composition.published_day import PublishedDay

_JUDGES: Final = frozenset(
    {STRATEGY_JUDGE_TASK_KIND, STRATEGY_REPRODUCE_TASK_KIND, STRATEGY_SET_TASK_KIND}
)
"""The Tasks that judge a file on its list's earlier years."""


def _with_issues(answer: dict[str, Any]) -> dict[str, Any]:
    """An answer's next requests with the read of the recorded price issues."""
    return {**(answer.get("next_requests") or {}), "issues": {"operation": "DATA_ISSUES"}}


class PortfolioOperationsPlans(_PortfolioOperationsCore):
    """PLAN, RUN and STATUS, readbacks, positions, ways on and pending decisions."""

    __slots__ = ()

    def plan(self, document: dict[str, object]) -> dict[str, object]:
        """Resolve an explicit portfolio declaration into its exact execution preview.

        Args:
            document: Authored portfolio spec fields.

        Returns:
            Resolved identities, cache disposition, intervals, admitted controls, estimates and
            comparison limits; no task is executed.
        """
        assert self.application is not None
        spec = self._spec(document)
        planned = self.application.plan(spec)
        preview = planned.preview
        package = self._package(preview.strategy_package_id)
        controls, frozen = self._package_controls(
            package,
            spec=spec,
            eligible_count=preview.eligible_count,
            support=(preview.full_support_start, preview.full_support_end),
        )
        next_actions = {
            "RESULT_HIT": ("OPEN_CACHED_RESULT", "ADJUST_DECLARED_CONTROLS"),
            "EXECUTION_LEDGER_HIT": (
                "RUN_REPORT_DESCENDANTS",
                "ADJUST_DECLARED_CONTROLS",
            ),
            "FULL_NUMERICAL_MISS": (
                "ADMIT_DECLARED_PATH_RUN",
                "ADJUST_DECLARED_CONTROLS",
            ),
        }[preview.cache_state]
        return {
            "spec_hash": preview.spec_hash,
            "admission_hash": preview.admission_hash,
            "authorities_hash": preview.authorities_hash,
            "strategy_package_id": preview.strategy_package_id,
            "strategy_package_hash": preview.strategy_package_hash,
            "score_source_mode": preview.score_source_mode,
            "strategy": {
                "strategy_package_id": package.strategy_id,
                "package_hash": package.package_hash,
                "score_source_mode": preview.score_source_mode,
                "score_source": package.score_source(preview.score_source_mode).description,
                "risk_disposition": package.risk_disposition,
                "component_count": len(package.component_plan),
            },
            "available_controls": controls,
            "frozen_controls": frozen,
            "available_interval": {
                "start": preview.full_support_start,
                "end": preview.full_support_end,
                "sessions": preview.coverage.common_session_count,
                "selected_start": preview.selected_study_start,
                "selected_end": preview.selected_study_end,
            },
            "cache": {
                "state": preview.cache_state,
                "exact_hit": preview.exact_cache_hit,
                "result_hash": preview.cached_result_hash,
                "execution_ledger_coverage": preview.execution_ledger_coverage,
            },
            "estimated_work": {
                "basis": preview.work_estimate_basis,
                "formations": preview.prefix_work_formation_count,
                "score_replays": preview.estimated_score_replays,
                "risk_surface_builds": preview.estimated_risk_surface_builds,
                "optimizer_calls": preview.optimizer_call_count,
            },
            "limitations": {
                "strategy_claim_limits": list(package.claim_limits),
                "plan_refusals": list(preview.refusals),
                "refused_capability_count": len(preview.refusals),
                "comparison": preview.comparison_plan,
                "capacity": "NOT_MODELED",
            },
            "next_lawful_actions": list(next_actions),
            "next_requests": {"run": {"operation": "RUN", "spec": _spec_document(spec)}},
            "exact_cache_hit": preview.exact_cache_hit,
            "cached_result_hash": preview.cached_result_hash,
            "optimizer_call_count": preview.optimizer_call_count,
            "prefix_work_formation_count": preview.prefix_work_formation_count,
            "estimated_score_replays": preview.estimated_score_replays,
            "estimated_risk_surface_builds": preview.estimated_risk_surface_builds,
            "legal_recovery": list(preview.legal_recovery),
            "refusals": list(preview.refusals),
            "coverage": {
                "common_watermark_start": preview.coverage.common_watermark_start,
                "common_watermark_end": preview.coverage.common_watermark_end,
                "common_session_count": preview.coverage.common_session_count,
            },
        }

    def run(self, document: dict[str, object]) -> dict[str, object]:
        """Check bounded capacity, plan once and reuse or dispatch exact portfolio research.

        Args:
            document: Authored portfolio spec fields.

        Returns:
            Queue refusal, exact reused result or newly submitted task metadata.
        """
        assert self.application is not None
        spec = self._spec(document)
        # A full queue answers before the plan resolves sources, scope and caches; a
        # preview of a run's reuse takes no place.
        try:
            self.workspace_session.task_control_registry.check_capacity()
        except TaskQueueFull as error:
            return {
                "disposition": "REFUSED_QUEUE_FULL",
                "failure_code": "task_control.queue_full",
                "command_kind": PORTFOLIO_RUN_COMMAND,
                "task_id": None,
                "refusal_detail": str(error)[:200],
                "lifecycle": None,
            }
        # A preview's cache state can change after publication (or tamper).
        # Revalidate through the existing read-only owner once per RUN; pass the
        # resulting authorities to admission rather than resolving them again.
        with source_read_admission(self.dispatcher.check_task_admission):
            planned = self.application.plan(spec)
        # The one reuse rule, which the standalone script's run keeps too.
        reused = self.application.reused(spec, planned)
        if reused is not None:
            return {
                "disposition": "REUSED_EXACT",
                "command_kind": PORTFOLIO_RUN_COMMAND,
                "task_id": None,
                "refusal_detail": None,
                "lifecycle": None,
                "result_hash": reused.result.result_hash,
            }
        submission = self.dispatcher.submit(
            PortfolioRunCommand(application=self.application, spec=spec, planned=planned)
        )
        answer: dict[str, object] = {
            "disposition": submission.disposition,
            "command_kind": submission.command_kind,
            "task_id": None if submission.task_id is None else str(submission.task_id),
            "refusal_detail": submission.refusal_detail,
            "lifecycle": submission.lifecycle,
        }
        if (
            submission.task_id is not None
            and submission.lifecycle == TaskLifecycle.RECOVERY_REQUIRED.value
        ):
            projection = self.dispatcher.status(submission.task_id)
            answer["lifecycle"] = projection.lifecycle.value
            answer.update(self._stopped_answer(projection))
        return answer

    def status(
        self,
        task_id: UUID,
        *,
        wait_seconds: float | None = None,
        awaited_request: str | None = None,
    ) -> dict[str, object]:
        """Read one task and optionally wait for a bounded state transition.

        Args:
            task_id: Exact retained task identity.
            wait_seconds: Optional bounded long-poll duration.
            awaited_request: A request the wait ends on as soon as the Task offers it, even
                one offered before the wait began.

        Returns:
            Task lifecycle, failure/recovery facts, work-item timing and open supervisory remedies.
        """
        projection = self.dispatcher.status(task_id)
        if wait_seconds is not None and not self.offers(projection, awaited_request):
            projection = self._moved_on(task_id, projection, wait_seconds, awaited_request)
        body = task_status_body(projection)
        if self._strategy_returns_ready(projection):
            body["next_requests"] = {
                **cast(dict[str, Any], body.get("next_requests") or {}),
                "strategy_controls": {"operation": "RESEARCH_STRATEGY_CONTROLS"},
            }
        from ..data_preparation.application import (  # lazy: preparation Task status
            TASK_KIND as PREPARATION_TASK_KIND,
        )

        if projection.task_kind == PREPARATION_TASK_KIND:
            # What the person can already see, a read to send when they ask; never an input.
            body["preview"] = {"operation": "PREPARATION_PREVIEW", "task_id": str(task_id)}
        body.update(self._evidence_completion(projection))
        if projection.task_kind == _REVIEW_TASK_KIND:  # the review it published, by its hash
            succeeded = self.dispatcher.final_lifecycle(projection) is TaskLifecycle.SUCCEEDED
            body["artifact"] = self._read_back(projection) if succeeded else None
        body["worker_failure"] = self.dispatcher.failure(task_id)
        body["task_record_hash"] = projection.task_record_hash
        body["resume_refusal"] = self._resume_refusal(projection)
        stopped = self._stopped_answer(projection)
        if stopped:
            body.update(stopped)
        elif projection.lifecycle.value == "DEFERRED":
            # A deferred Task's read says when and by which request it resumes.
            body.update(self._deferred_way(projection.task_kind, task_id))
        registry = self.workspace_session.task_control_registry
        try:
            # One version of both, read once while nothing is written (W10).
            record, items = registry.task_with_work_items(task_id)
        except (KeyError, ValueError, TaskNotFoundError):
            return body
        timing = task_timing(
            record,
            items,
            now=self.dispatcher.clock(),
            spans=read_stage_spans(self.workspace_session.runtime_path, task_id),
            selected_stage=projection.current_stage,
        )
        body["timing"] = timing
        stage_timing = cast(dict[str, object] | None, timing["selected_stage"])
        body["stage_timing"] = stage_timing
        body["stage_updated_at"] = stage_timing["updated_at"] if stage_timing else None
        if record.task_kind == PREPARATION_TASK_KIND:
            body.update(self.preparation.activity_readback(record))
        fact = self.supervisor.attention((record,))[task_id]
        body["attention"] = fact.model_dump(mode="json")
        self._led_on(body, record, fact)
        # What the stopped stage's owner saw beside its code.
        cause = next((item.failure_cause for item in items if item.failure_cause), None)
        if cause is not None:
            body["failure_cause"] = cause.model_dump(mode="json")
        # The agent session that submitted it, where its request named one.
        agent = registry.submitted_by(task_id)
        body["submitted_by"] = (
            None if agent is None or agent.vendor == HOST_ITSELF else agent.model_dump(mode="json")
        )
        # Its open incident, as the Supervisor last found it (GY2, WK).
        incident = self.supervisor.open_incident(task_id)
        body["incident"] = (
            None
            if incident is None
            else {
                "key": incident.key,
                "code": incident.code,
                "detected_at": incident.incident.detected_at.isoformat(),
                "detail": incident.incident.user_safe_detail,
                "remedies": [r.action for r in incident.remedies if r.available],
                "read": {"operation": "TASK_RECOVERY", "task_id": str(task_id)},
            }
        )
        if projection.task_kind == STRATEGY_ACTIVATION_TASK_KIND:
            if projection.lifecycle is TaskLifecycle.SUCCEEDED:
                try:
                    activation = self.activation_task.readback(task_id)
                    body["activation_result"] = activation
                    if "next_requests" in activation:
                        body["next_requests"] = activation["next_requests"]
                except (OSError, ValueError):
                    body.update(refused("strategy_activation.result_unreadable"))
            elif (
                projection.lifecycle is TaskLifecycle.BLOCKED
                and projection.latest_failure_code
                and fact.resolution != "SUCCESSOR_SUCCEEDED"
            ):
                code = projection.latest_failure_code
                body.update(refused(code) | self.goals.held_file_way(record))
                if code == "storage.managed_capacity_exceeded":
                    body["next_requests"] = {
                        "cap": {"operation": "STORAGE_CAP_SHOW"},
                        "storage": {"operation": "STORAGE_READBACK"},
                        "cleanup": {"operation": "STORAGE_PLAN"},
                    }
        if projection.task_kind == STRATEGY_JUDGE_TASK_KIND:
            body |= self.judge_task.status(record, projection, self.goals)
        if projection.task_kind == STRATEGY_REPRODUCE_TASK_KIND:
            body |= self.reproduce_task.reproduced(record, projection)
        if projection.task_kind == STRATEGY_SET_TASK_KIND:
            body |= self.set_task.set_status(record, projection, self.goals)
        if (
            projection.lifecycle is TaskLifecycle.BLOCKED
            and projection.task_kind in _JUDGES
            and projection.latest_failure_code in self.judge_task.waits_for_years
        ):
            body |= self.years_behind.way_on()
        if not body.get("next_requests"):
            body.update(self._onward(record))
        if (
            projection.task_kind == WORKSPACE_DATA_UPDATE_TASK_KIND
            and projection.lifecycle not in _LIVE_LIFECYCLES
            and self.data_update is not None
            and (left_out := self.data_update.left_out(record))
        ):
            body |= {"left_out": left_out, "next_requests": _with_issues(body)}
        return body

    def _preparation_readback(self, task_id: UUID | None) -> dict[str, Any]:
        """Read recovery and timed provider deferrals on the same plan."""
        prepared = self.preparation.readback(task_id)
        if prepared.get("status") != "DEFERRED":
            return self.goals.preparation_recovery(prepared, REQUEST_PROVENANCE.get())
        return self._preparation_deferral(prepared)

    def _preparation_deferral(self, prepared: dict[str, Any]) -> dict[str, Any]:
        """The preparation read and plan project the same retained progress."""
        return preparation_deferral(
            {**prepared, "retry_after_at": (prepared.get("progress") or {}).get("retry_after_at")}
        )

    def _data_update_readback(self, task_id: UUID | None) -> dict[str, Any]:
        """A data update's readback; one the provider deferred says why, when, and how it
        resumes, and that the published inputs stand meanwhile."""
        from ..maintenance.daily_health import (  # lazy: to project a Daily receipt
            daily_health_body,
        )

        if self.data_update is None:
            raise ValueError("workspace_data_update.not_configured")
        updated = self.data_update.readback(task_id)
        if updated.get("status") != "REFUSED":
            updated["daily_health"] = daily_health_body(
                self.workspace_session.task_control_registry, task_id
            )
            if updated.get("left_out"):
                updated["next_requests"] = _with_issues(updated)
        if updated.get("task_lifecycle") == "BLOCKED" and updated.get("task_id"):
            # A stop its plan's rerun resumes offers that rerun.
            offer = self._resume_offer(UUID(str(updated["task_id"])))
            offered = cast(dict[str, Any], updated.get("next_requests") or {})
            task = self.workspace_session.task_control_registry.task(UUID(str(updated["task_id"])))
            way = (
                self._stopped_way(task.task_id, task.failure_code, "BLOCKED")
                if task.failure_code
                else {}
            )
            return {
                **updated,
                **way,
                "next_requests": {**offered, **(way.get("next_requests") or {}), **offer},
            }
        if updated.get("task_lifecycle") != "DEFERRED":
            return updated
        deferred = self.workspace_session.task_control_registry.task(UUID(str(updated["task_id"])))
        return deferral(
            updated,
            failure_code=deferred.failure_code,
            retry_after_at=None
            if updated.get("retry_after_at") is None
            else str(updated["retry_after_at"]),
            resume={
                "operation": "DATA_UPDATE_RUN",
                "update_plan_hash": str(updated["plan_hash"]),
            }
            if updated.get("plan_hash")
            else None,
            held=updated.get("inputs") is not None,
        )

    def _research_update_readback(
        self, task_id: UUID | None, *, publication_hash: str | None = None
    ) -> dict[str, Any]:
        """A research update's readback by its Task, with its way on (STATUS's deferral reader)."""
        from ..maintenance.daily_health import (  # lazy: to project a Daily receipt
            daily_health_body,
        )

        assert self.research_updates is not None and task_id is not None
        read = self._advancement_readback(task_id, publication_hash=publication_hash)
        if read.get("status") == "RECOVERY_REQUIRED":
            visible = self.dispatcher.status(task_id)
            if visible.lifecycle in (TaskLifecycle.QUEUED, TaskLifecycle.RUNNING):
                read = {
                    **read,
                    "status": visible.lifecycle.value,
                    "failure_code": None,
                    "next_requests": {
                        **cast(dict[str, Any], read.get("next_requests") or {}),
                        "wait": {
                            "operation": "STATUS",
                            "task_id": str(task_id),
                            "wait_seconds": 20,
                        },
                    },
                }
        body = {
            **self._research_update_way(task_id, read),
            "daily_health": daily_health_body(
                self.workspace_session.task_control_registry, task_id
            ),
        }
        if read.get("status") in _RECOVERY_SOURCES:
            task = self.workspace_session.task_control_registry.task(task_id)
            self._led_on(body, task, self.supervisor.attention((task,))[task_id])
        return body

    def _led_on(
        self, body: dict[str, object], task: TaskRecord, fact: TaskAttentionFact | None
    ) -> None:
        """Lead a read of a stop another Task ended to that Task, and of a dated update's to the
        positions of its own day beside it: that Task may have published later days as well."""
        resolved_read(body, fact)
        if (
            self.research_updates is None
            or fact is None
            or fact.resolution != "SUCCESSOR_SUCCEEDED"
            or task.input.input_schema_id != DECISION_ADVANCEMENT_SCHEMA
        ):
            return
        with suppress(ValueError):  # a day whose record cannot be read keeps the Task's own read
            published = self.research_updates.published_day(task)
            positions = cast(dict[str, Any], published.get("next_requests") or {})
            body["next_requests"] = {
                **cast(dict[str, Any], body.get("next_requests") or {}),
                **positions,
            }
            if task.failure_code == "research_update.parent_advanced":  # that day stood published
                said = published.keys() & body.keys() & {"detail", "next_action"}
                body.update({key: published[key] for key in said})

    def _advancement_readback(
        self, task_id: UUID, *, publication_hash: str | None = None
    ) -> dict[str, object]:
        """The advancement readback, a sealed update verified once per Host for every reader."""

        assert self.research_updates is not None
        final = partial(self.research_updates.final_names, task_id)

        def read(name: str | None) -> dict[str, object]:
            assert self.research_updates is not None
            return self.research_updates.readback(task_id, publication_hash=name)

        body = sealed_readback(self, task_id, publication_hash, read, final)
        return cast(dict[str, object], body)

    def _positions(
        self,
        body: dict[str, Any],
        caller: str | None = None,
        *,
        committee_context: dict[str, Any] | None = None,
        before: dict[str, str] | None = None,
        day: PublishedDay | None = None,
        position_at: datetime | None = None,
    ) -> dict[str, object]:
        """Owner position rows, Committee context and a caller's offer.

        Position rows use the Host clock unless a dated report supplies its publication time.
        `before` takes each listing's share before the date, and `day` carries its review standing.
        """
        # lazy: only this operation needs evidence review delivery.

        from . import committee  # lazy: this operation reads the committee
        from .evidence_review_delivery import (  # lazy: on use
            EvidenceReviewDelivery,
        )
        from .portfolio_result_context import (  # lazy: positions read
            position_rows,
        )

        holder = (
            self.roads.ledger.outside_update_holder(str(body["task_id"]))
            if caller is not None and isinstance(body.get("publication"), dict)
            else None
        )
        body = position_rows(
            body,
            holding_road=holder.run_request() if holder is not None else None,
            review=(
                partial(
                    EvidenceReviewDelivery(self.review).review_standing,
                    read_update=partial(self._read_review_update, readback=body),
                    day=day,
                )
                if self.review is not None
                else None
            ),
            risk=self._date_risk,
            now=position_at or self.dispatcher.clock(),
            before=before,
        )
        body.pop("committee_context", None)
        if committee_context is not None:
            body["committee_context"] = committee_context
            return body
        floor = (
            committee.floor_of(self.goals.store, str(body["task_id"]))
            if body.get("review_selector")
            else None
        )
        if floor is not None and floor.opened["selector"] == body.get("review_selector"):
            body["committee_context"] = committee.context(floor, self.dispatcher.clock())
        return (
            body
            if caller is None or holder is not None
            else committee.update_offer(self, body, caller)
        )

    def _research_update_way(self, task_id: UUID, read: dict[str, Any]) -> dict[str, Any]:
        """Read the owner's stop or timed deferral; cancellation retains its stop and Task."""
        assert self.research_updates is not None
        if read.get("publication_is_previous") is False:
            from .research_update_automation import (  # lazy: finished update read
                finished_update_way,
            )

            return finished_update_way(read, self.research_updates.clock())
        if read.get("status") == "CANCELLED":
            task = self.workspace_session.task_control_registry.task(task_id)
            return {
                **read,
                "detail": read.get("detail")
                or stop_detail(task.task_kind, task.failure_code or "", "TASK_CONTROL"),
                "next_requests": {
                    **cast(dict[str, Any], read.get("next_requests") or {}),
                    "task": {"operation": "STATUS", "task_id": str(task_id)},
                },
            }
        if read.get("status") == "DEFERRED":
            task = self.workspace_session.task_control_registry.task(task_id)
            plan = self.research_updates.prepare(str(task.input.payload["plan"]["content_hash"]))
            retry = (
                None if self.data_update is None else self.data_update.retry_after(plan.data_plan)
            )
            return deferral(
                read,
                failure_code=task.failure_code,
                retry_after_at=None if retry is None else retry.isoformat(),
                resume={"operation": "RESEARCH_UPDATE_RUN", "update_plan_hash": plan.content_hash},
                held=True,
            )
        offer = self._resume_offer(task_id) if read.get("status") == "BLOCKED" else {}
        code = read.get("failure_code")
        way: dict[str, Any] = {}
        if read.get("status") == "BLOCKED" and isinstance(code, str):
            way = self._stopped_way(task_id, code, "BLOCKED")
            if not (way.get("detail") or read.get("detail")):  # the stop's owner words it
                task = self.workspace_session.task_control_registry.task(task_id)
                way = {**way, "detail": stop_detail(task.task_kind, code, "TASK_CONTROL")}
        if not (offer or way):
            return read
        offered = cast(dict[str, Any], read.get("next_requests") or {})
        return {
            **read,
            **way,
            "next_requests": {
                **offered,
                **cast(dict[str, Any], way.get("next_requests") or {}),
                **offer,
            },
        }

    def _inputs_readiness(self) -> str | None:
        """The readiness an update's plan is refused by, read once for its refusal and for the
        offer of that plan; None where the inputs do not read."""
        from ..maintenance.data_update import (  # lazy: input-readiness refusal
            installed_data_update_binding,
            read_workspace_inputs,
        )

        workspace = self.workspace_session.workspace
        try:
            return read_workspace_inputs(
                workspace, installed_data_update_binding(workspace)
            ).readiness_status
        except (ValueError, OSError):
            return None

    def _inputs_way(self, answer: dict[str, Any]) -> dict[str, Any]:
        """Name the input owner's update, its retry time or its data case; or the update that is
        storing the list a plan needs, whose end a second plan would only be refused until."""
        code = str(answer.get("failure_code") or "")
        if code == "market_data_ops.universe_manifest_publish_pending" and (
            storing := self._settling()
        ):
            waits = "READ_OR_WAIT_FOR_THE_EXISTING_TASK"
            return {**answer, "next_action": waits, **waits_for(str(storing.task_id))}
        if code != "strategy_score.workspace_inputs_not_ready":
            return answer
        state, holder = self._inputs_readiness(), self._settling()
        return {
            **answer,
            "failure_code": code if state is None else f"{code}:{state}",
            "next_requests": {"status": {"operation": "STATUS", "task_id": str(holder.task_id)}}
            if holder is not None
            else {"data_update": {"operation": "DATA_UPDATE_PLAN"}},
        }

    def _settling(self) -> TaskRecord | None:
        """The update that holds the running place, which brings the inputs up to date; a second
        one would only wait behind it."""
        from ..maintenance.data_update import (  # lazy: input-readiness refusal
            DATA_UPDATE_TASK_KIND,
        )
        from .decision_advancement import (  # lazy: input-readiness refusal
            DecisionAdvancementApplication,
        )

        holder = self.workspace_session.task_control_registry.running_place_holder()
        updates = {DATA_UPDATE_TASK_KIND, DecisionAdvancementApplication.task_kind}
        return holder if holder is not None and holder.task_kind in updates else None

    def _deferred_way(self, task_kind: str, task_id: UUID) -> dict[str, object]:
        """A deferred Task's way on: its owner's words, its retry time, the request that resumes
        it and the readback that says so. A kind without a deferral readback goes on by
        its recovery view; a readback that refuses leaves its read, which says why."""
        from ..data_preparation.application import (  # lazy: preparation Task status
            TASK_KIND as PREPARATION_TASK_KIND,
        )
        from ..maintenance.data_update import (  # lazy: owner of a deferred Task
            DATA_UPDATE_TASK_KIND,
        )
        from .decision_advancement import (  # lazy: input-readiness refusal
            DecisionAdvancementApplication,
        )

        if task_kind == PREPARATION_TASK_KIND:
            operation, reader = "WORKSPACE_PREPARE_READBACK", self._preparation_readback
        elif task_kind == DATA_UPDATE_TASK_KIND:
            operation, reader = "DATA_UPDATE_READBACK", self._data_update_readback
        elif task_kind == DecisionAdvancementApplication.task_kind:
            # A research update the provider deferred in its data stage.
            operation, reader = "RESEARCH_UPDATE_READBACK", self._research_update_readback
        else:
            recovery = {"operation": "TASK_RECOVERY", "task_id": str(task_id)}
            return {"next_requests": {"recovery": recovery}}
        read = {"operation": operation, "task_id": str(task_id)}
        try:
            owned = reader(task_id)
        except (FileNotFoundError, KeyError, ValueError):
            return {"next_requests": {"read": read}}
        resume = (owned.get("next_requests") or {}).get("resume")
        return {
            "detail": owned.get("detail"),
            **(
                {"next_action": owned.get("next_action")}
                if task_kind == PREPARATION_TASK_KIND
                else {}
            ),
            "retry_after_at": owned.get("retry_after_at"),
            "next_requests": {**({"resume": resume} if resume else {}), "read": read},
        }

    def offers(self, projection: TaskSafeProjection, request: str | None) -> bool:
        """Whether the Task's status offers ``request`` now (no request: never)."""
        return request == "strategy_controls" and self._strategy_returns_ready(projection)

    def _strategy_returns_ready(self, projection: TaskSafeProjection) -> bool:
        return (
            projection.task_kind == RESEARCH_EXPERIMENT_TASK_KIND
            and projection.lifecycle is TaskLifecycle.RUNNING
            and self.experiments.risk_returns(projection.task_id) is not None
            and supports_sector_research(self.workspace_session.workspace)
        )

    def _moved_on(
        self,
        task_id: UUID,
        seen: TaskSafeProjection,
        wait_seconds: float,
        awaited_request: str | None = None,
    ) -> TaskSafeProjection:
        """The Task's status once it moves on from ``seen`` (its lifecycle, a verified stage
        a Risk study's sealed returns or a preparation's hydrated listings), or after
        ``wait_seconds``: a
        follow learns of a change when it happens. It reads again only on its Task's events
        (a Task Control row, a chunk's progress record, or its command returning), and nothing
        is held between reads, so the Task's own writes never wait on a follower. A wait that
        names ``awaited_request`` ends at any read after it subscribes that offers it: its
        readiness is no part of the baseline, so an offer made since the caller's read is never
        absorbed into it."""

        if seen.lifecycle not in _LIVE_LIFECYCLES:
            return seen
        from ..data_preparation.application import (  # lazy: preparation Task status
            TASK_KIND as PREPARATION_TASK_KIND,
        )

        def mark(projection: TaskSafeProjection) -> tuple[object, ...]:
            loaded = (
                self.preparation.listings_loaded(task_id)
                if projection.task_kind == PREPARATION_TASK_KIND
                else None
            )
            return (
                projection.lifecycle,
                projection.verified_stage_count,
                loaded,
                None if awaited_request else self._strategy_returns_ready(projection),
            )

        deadline = monotonic() + wait_seconds
        held = mark(seen)
        with EVENTS.subscribed(("task", str(task_id))) as moved:
            heard = 0
            current = self.dispatcher.status(task_id)  # what moved before the subscription
            while (
                current.lifecycle in _LIVE_LIFECYCLES
                and mark(current) == held
                and not (awaited_request and self.offers(current, awaited_request))
            ):
                remaining = deadline - monotonic()
                if remaining <= 0:
                    break
                try:
                    heard = moved.wait(heard, timeout=remaining, what=f"Task {task_id}")
                except EventDeadline:
                    break
                current = self.dispatcher.status(task_id)
        return current

    def _owner_answer(
        self, request: PortfolioResearchOperationRequest, caller: OperationCaller
    ) -> dict[str, object] | None:
        """An owner's answer to a workspace read, or none when its store refuses the read."""
        try:
            return self.execute(request, caller=caller)
        except (ValueError, KeyError, OSError):
            return None

    def pending_decisions(self, *, caller: OperationCaller = "HUMAN") -> dict[str, object]:
        """What waits on a person, each with the request that takes it (N5)."""
        # One reading of the Tasks serves the whole page: the studies waiting, the
        # stopped Tasks and the upgrade overview answer at one moment.

        from ..data_preparation.application import (  # lazy: preparation Task status
            TASK_KIND as PREPARATION_TASK_KIND,
        )
        from .pending_decisions import (  # lazy: only this operation needs pending decisions.
            input_versions,
            pending_decisions,
        )
        from .person_answers import waiting  # lazy: only this operation lists the questions

        batch = self.workspace_session.task_control_registry.record_collection()
        tasks = batch.records
        task_refusals = [task_record_refusal(task_id) for task_id in batch.refused_task_ids]
        from ....oversight.chief_risk_officer.runtime import (  # lazy: CRO decision attribution
            portfolio_review_task,
        )

        goal_attribution = self.goals.decision_attribution()
        for task in tasks:
            if task.task_kind == portfolio_review_task.TASK_KIND and (
                goal_ids := goal_attribution.get(("task_id", str(task.task_id)))
            ):
                goal_attribution.setdefault(("review_key", task.input.input_hash), set()).update(
                    goal_ids
                )
        # The workspace's own state is its owners' answers, read in one boundary; a store a
        # writer holds leaves its part unread rather than read as empty. A workspace with an input
        # version asks how far its data goes; one with none asks whether it was ever prepared.
        # The Tasks are read already and the gate keeps a Task's writers out, so the log stays free
        # for the pages read beside this one.
        preparation = data_update = None
        with self.workspace_session.reads(
            timeout_seconds=0.05, task_log=False, proves_market_bytes=False
        ) as batched:
            inputs = self._owner_answer(
                PortfolioResearchOperationRequest(operation="RESEARCH_INPUTS"), caller
            )
            if input_versions(inputs or {}):
                configured = self.workspace_manifest.data_update is not None
                if batched and configured and self.data_update is not None:
                    with suppress(ValueError, KeyError, OSError):
                        data_update = self.data_update.published_state()
            elif not any(task.task_kind == PREPARATION_TASK_KIND for task in tasks):
                preparation = self._owner_answer(
                    PortfolioResearchOperationRequest(operation="WORKSPACE_PREPARE_READBACK"),
                    caller,
                )
        awaiting = self.experiments.awaiting(tasks)
        if task_refusals:
            # An unreadable Task may already promote a study or admit a preview.
            # Keep readable curation, but do not infer either kind of absence.
            awaiting["promotion"] = []
        first = self.goals.first_use()
        data_run = self.goals.data_run()
        answer = pending_decisions(
            data_run=data_run,
            another_agents=data_run is not None
            and caller != "HUMAN"
            and self._data_decisions(caller) is None,
            first_use=None
            if first is None or not self.goals.first_use_delegation(first)["active"]
            else {
                "goal_id": str(first.goal_id),
                "goal_hash": first.goal_hash,
                "objective": first.declaration.objective,
                **self.goals.first_use_delegation(first),
                "delegated_steps": self.goals.record(first).get("delegated_steps", []),
            },
            tasks=tasks,
            goal_attribution=goal_attribution,
            attention=self.supervisor.attention(tasks),
            awaiting=awaiting,
            data_issues=self.data_issues.offered_choices(
                batch, (data_update or {}).get("manifest")
            ),
            overview=self._upgrade_overview(tasks, task_refusals),
            previews=[]
            if task_refusals
            else self.experiments.waiting_previews(awaiting["admitted"]),
            preparation=preparation,
            inputs=inputs,
            data_update=data_update,
            plugin_activations=self.goals.store.decisions.pending_plugin_activations(),
            asked=waiting(cast(Any, self), caller),
            held_days=None if self.automation is None else self.automation.held_by_earlier_days(),
        )
        if task_refusals:
            cast(list[dict[str, Any]], answer["decisions"]).extend(
                # An unreadable record is a defect the agent reads and repairs.
                {
                    "kind": "TASK_RECORD_UNREADABLE",
                    **item,
                    "waits_on": "AGENT",
                    "goal_ids": sorted(goal_attribution.get(("task_id", item["task_id"]), ())),
                }
                for item in task_refusals
            )
            cast(dict[str, int], answer["counts"])["TASK_RECORD_UNREADABLE"] = len(task_refusals)
            answer["detail"] = task_refusals[0]["detail"]
            answer["refusals"] = task_refusals
        return answer

    def _spec(self, document: dict[str, object]) -> PortfolioResearchSpec:
        request = dict(document)
        explicit_strategy = request.get("strategy_package_id")
        strategy_package_id = (
            self.workspace_manifest.default_strategy_package_id
            if explicit_strategy is None
            else str(explicit_strategy)
        )
        package = self._package(strategy_package_id)
        request = package.request_controls(request)
        default_mode = (
            self.workspace_manifest.default_score_source_mode
            if explicit_strategy is None
            else package.default_score_source_mode
        )
        if default_mode is None:
            default_mode = package.default_score_source_mode
        return spec_from_document(
            request,
            default_strategy_package_id=package.strategy_id,
            default_score_source_mode=default_mode,
            tranche_controls=package.uses_tranche_controls,
        )

    def _package(self, strategy_package_id: str | None) -> FrozenStrategyPackage:
        if strategy_package_id is None:
            raise LocalApplicationError(
                "strategy_book.strategy_package_required"
                if self.installed()
                else "research_workspace.strategy_not_installed"
            )
        package = self._packages.get(strategy_package_id)
        if package is None:
            raise LocalApplicationError(
                f"local_application.strategy_package_not_installed:{strategy_package_id}"
            )
        resolved_input("strategy_package_id", strategy_package_id, package.strategy_id)
        return package

    def _package_controls(
        self,
        package: FrozenStrategyPackage,
        *,
        spec: PortfolioResearchSpec | None = None,
        eligible_count: int | None = None,
        support: tuple[str, str] | None = None,
    ) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
        assert self.service is not None
        rows: list[dict[str, object]] = []
        frozen: list[dict[str, object]] = []
        surface = package.controls
        for control in self.service.controls.controls:
            fixed = surface.frozen_control(control.control_id)
            if fixed is not None:
                frozen.append(
                    {
                        "control_id": fixed.control_id,
                        "label": control.label,
                        "unit": control.unit,
                        "frozen_display": fixed.frozen_display,
                        "help": control.help,
                        "guard": control.guard,
                        "refusal": fixed.refusal_code,
                        "reason": fixed.reason,
                    }
                )
                continue
            minimum: str | None = None
            maximum: str | None = None
            if control.control_id == "exit_rank" and spec is not None:
                floor, ceiling = spec.exit_rank_band()
                minimum = str(floor)
                maximum = str(min(ceiling, eligible_count or ceiling))
            elif control.control_id in {"study_start", "study_end"} and support is not None:
                minimum, maximum = support
            rows.append(
                public_control_document(
                    control,
                    scope=(
                        "SHARED" if control.control_id in surface.shared else "PACKAGE_ADMITTED"
                    ),
                    minimum=minimum,
                    maximum=maximum,
                )
            )
        return rows, frozen

    def _result_spec(
        self, result: PortfolioResearchResult, task_id: UUID | None
    ) -> PortfolioResearchSpec:
        """The spec this result was admitted under, from its own durable task.

        Takes the opened result rather than a hash: the caller has it, and
        re-opening it here to compare one field was a read for nothing. The
        comparison itself is unchanged and still refuses a result whose task
        names a different configuration.
        """

        if task_id is None:
            raise LocalApplicationError("local_application.result_has_no_originating_task")
        task = self.workspace_session.task_control_registry.task(task_id)
        durable = portfolio_research_task_input(task)
        if result.spec_hash != durable.spec.spec_hash:
            raise LocalApplicationError("local_application.result_task_spec_mismatch")
        return durable.spec
