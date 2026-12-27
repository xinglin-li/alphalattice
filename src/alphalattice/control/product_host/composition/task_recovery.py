"""One Task's recovery view: what stopped, what stays verified, what its owners permit.

Project Guanyin at G0 for the Local Web product: a read-only composition of
facts that existing owners already hold, read as one snapshot. Task Control
owns the lifecycle, the work board with its verified evidence, the cancellation
flags and the record version, and hands all of them over under one lock
(`board`), so every part below describes the same record version; the
dispatcher owns whether this Host's command has returned and why a worker
stopped outside Task Control, and those two facts are kept apart from Task
Control's state rather than masked over it; the service owns which Task kinds
it can resume; the owner that admits each Task kind declares its re-PLAN,
and the service hands those declarations over. Nothing here
repairs, retries, kills a process, restarts a native Agent or changes a
scientific policy -- `active_remediation_attempt_count` is 0 by contract, a
fact about this view -- and a timer establishes nothing: a heartbeat that is
late is reported as not recently observed, never as termination.

What this Host does not observe is said so: it records no model-execution
facts for its Tasks, so `model_facts` is NOT_OBSERVED and no generic
`RuntimeGuardianProjection` is invented from zeros; the generic pieces that
are source-backed (a `HealthSignal` from lifecycle and heartbeat, the
`RuntimeIncident` of a recorded stop) are carried as such. No domain guardian
projection is published for these Task kinds (the per-domain projections
retired with RT, 2026-09-29; workspace maintenance explains its own stop
codes), and this view does not transplant one.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Callable, Iterable, Iterator, Mapping
from datetime import datetime
from itertools import dropwhile
from typing import Any, Final, Literal, cast
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_serializer, model_validator

from alphalattice.capabilities.domain_contracts.bounded_memo import stage_digests
from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.capabilities.domain_contracts.sealing import (
    scoped_model_digest,
    seal_payload_digest,
)
from alphalattice.control.guanyin.data.workspace_maintenance import (
    maintenance_failure_detail,
    maintenance_words,
)
from alphalattice.control.guanyin.tasks.supervision import IncidentRecord
from alphalattice.control.observation_runtime.guardian import (
    GuardianHealth,
    HealthSignal,
    RuntimeGuardianProjection,
    RuntimeIncident,
)
from alphalattice.control.product_host.composition.plain_refusals import (
    STOP_WORDS_BOUND,
    explain,
    refused,
)
from alphalattice.control.product_host.composition.task_kinds import (
    DECISION_ADVANCEMENT_SCHEMA,
    does_its_work,
)
from alphalattice.control.task_control.contracts import (
    PLAN_WORK_ITEM_LIMIT,
    StageFailureCause,
    TaskExecution,
    TaskHeartbeatSignal,
    TaskLifecycle,
    TaskRecord,
    TaskRecoveryLink,
    TaskReplan,
    TaskSafeProjection,
    WorkItemLifecycle,
)
from alphalattice.control.task_control.registry import (
    LEDGER_REBUILT_DETAIL,
    LEDGER_REBUILT_NEXT,
    TaskBoardSnapshot,
    TaskNotFoundError,
    task_is_unrecoverable,
)
from alphalattice.control.task_control.runner import TaskHeartbeatReadout, task_last_seen
from alphalattice.interface.local_application.cli_contract import refusal_words
from alphalattice.interface.local_application.failure_codes import (
    FAILURE_DETAIL_WITHHELD,
    safe_failure_code,
)
from alphalattice.interface.local_application.message_catalog import catalog_words
from alphalattice.interface.local_application.portfolio_research import (
    PortfolioResearchOperationRequest,
)
from alphalattice.kernel.identity import BLAKE3_PATTERN

_TERMINAL = frozenset({TaskLifecycle.SUCCEEDED, TaskLifecycle.BLOCKED, TaskLifecycle.CANCELLED})
CANCELLATION_REPLAN = (
    "The cancellation stands. Verified stages and published results are kept. If a replan is "
    "offered, it continues the work only when the person, or the lead that cancelled it, "
    "wants to go on."
)

CANCELLATION_PENDING = (
    "Cancellation is requested; the worker acknowledges it at its next safe checkpoint, "
    "and until then the Task keeps running. Requested is not acknowledged."
)


def cancellation_pending(task_id: UUID) -> dict[str, object]:
    """The pending cancellation's own read, before the worker acknowledges its checkpoint."""
    return {
        "detail": CANCELLATION_PENDING,
        "next_action": "SEND_THE_OFFERED_REQUEST",
        "next_requests": {"task": {"operation": "STATUS", "task_id": str(task_id)}},
    }


_DATA_KINDS = frozenset(
    {"workspace_preparation", "workspace_data_update", "research_input_capture"}
)
"""Task kinds whose stop codes the workspace-maintenance guardian already explains."""

_MODEL_OPERATIONS = frozenset({"EVIDENCE_PREPARE", "EVIDENCE_REFRESH", "CRO_REVIEW"})
"""Admitting operations whose Tasks run an analyst or reviewer actor."""


class _Contract(BaseModel):  # type: ignore[misc]
    model_config = ConfigDict(extra="forbid", frozen=True)


class PreservedStage(_Contract):
    """Retain the complete Task Control work-item evidence and stop/recovery state.

    One work item of the Task's plan as Task Control holds it, with every evidence
    reference its verification recorded (`evidence_count` is that same number; nothing
    is truncated here). A verified stage is kept through recovery; a cancelled or blocked
    stage is kept as the record of where the Task stopped.
    """

    stage_id: str
    lifecycle: str
    evidence: tuple[str, ...]
    evidence_count: int = Field(ge=0)


class StopFact(_Contract):
    """Retain Task Control's typed stop and bounded public explanation.

    The typed reason Task Control recorded for a stop, with a bounded user-safe
    explanation. `recoverable` is Task Control's own RECOVERY_REQUIRED, never a guess
    from the code. `cause` is what the stopped stage's owner saw beside the code, as its
    work item keeps it.
    """

    code: str = Field(min_length=1, max_length=240)
    stage_id: str | None
    detail: str = Field(min_length=1, max_length=500)
    recoverable: bool
    cause: StageFailureCause | None = None


class WorkerStop(_Contract):
    """Retain the dispatcher's bounded operational worker-stop fact.

    The dispatcher's fact about the last time this Host's own command for the Task
    stopped outside Task Control: a typed code or the withheld marker, and the exception
    class -- never the message. Kept apart from Task Control's `stop`.
    """

    code: str = Field(min_length=1, max_length=240)
    failure_type: str | None = Field(default=None, max_length=80)
    detail: str = Field(min_length=1, max_length=500)


class LivenessFact(_Contract):
    """What the execution's heartbeats say, and only that, with their sources named.

    `telemetry` says what is available: the runner's operational signal bound to this
    Task, execution and worker (OPERATIONAL); Task Control's durable timestamp alone
    because no signal is recorded for this execution (DURABLE_ONLY), a sidecar could not
    be read so a signal may be hidden (UNREADABLE) or the recorded signal is not bound to
    this execution's worker (UNBOUND); or nothing at all before an execution exists
    (NONE). A signal of another execution never counts. `last_heartbeat_source` says
    which of the two timestamps -- the later one, the runner's own rule -- supplies
    `last_heartbeat_at` and `age_seconds`: an available signal is not necessarily the
    later timestamp, and an older signal is reported at its own age
    (`operational_age_seconds`), never as refreshed.
    """

    status: Literal["OBSERVED", "NOT_RECENT", "NOT_OBSERVED", "NOT_APPLICABLE"]
    telemetry: Literal["OPERATIONAL", "DURABLE_ONLY", "UNREADABLE", "UNBOUND", "NONE"]
    last_heartbeat_at: datetime | None
    last_heartbeat_source: Literal["OPERATIONAL_SIGNAL", "DURABLE_TIMESTAMP"] | None = None
    operational_at: datetime | None = None
    operational_age_seconds: float | None = Field(default=None, ge=0)
    signal_sequence: int | None = Field(default=None, ge=1)
    durable_at: datetime | None = None
    age_seconds: float | None = Field(default=None, ge=0)
    note: str = Field(min_length=1, max_length=400)


class PermittedAction(_Contract):
    """Name an owner-supported recovery action and its exact scope or refusal.

    One choice an owner supports right now, named by the operation that performs it,
    with what it touches and what it changes. An unavailable action says why.
    """

    action: Literal["CANCEL", "RECOVER", "REPLAN"]
    operation: str = Field(min_length=1, max_length=64)
    admits: bool
    """Whether performing `operation` admits or resumes work (a preview never does)."""
    available: bool
    requires_confirmation: bool
    scope: str = Field(min_length=1, max_length=400)
    expected_effect: str = Field(min_length=1, max_length=500)
    reason: str = Field(min_length=1, max_length=300)


class TaskAttentionFact(_Contract):
    """Whether this exact Task version still waits on a recovery choice.

    An explicit owner-replan link resolves only when it names this exact source
    version and its canonical child has succeeded. A Guanyin resolution resolves
    only the exact Task version it observed; historical incidents without that
    binding cannot clear current attention. A later successful admission of the
    exact same kind and sealed plan supersedes a blocked request. A rebuilt Task
    that cannot resume has no recovery decision, while retaining its stopped record.
    """

    unresolved: bool = Field(
        description="Whether this exact Task version still waits for a recovery choice."
    )
    resolution: Literal[
        "NOT_STOPPED", "STOPPED", "SUCCESSOR_SUCCEEDED", "INCIDENT_RESOLVED", "UNRECOVERABLE"
    ] = Field(description="Which current owner fact resolves or still holds this attention.")
    task_record_hash: str = Field(
        pattern=BLAKE3_PATTERN,
        description="The canonical Task record version this attention describes.",
    )
    successor_task_id: str | None = Field(
        default=None,
        description="The exact linked successor Task id, when a confirmed link applies.",
    )
    successor_task_hash: str | None = Field(
        default=None,
        pattern=BLAKE3_PATTERN,
        description="The canonical linked successor record hash, when it was readable.",
    )
    successor_lifecycle: str | None = Field(
        default=None,
        description="The linked successor's current lifecycle, when its record was readable.",
    )
    incident_key: str | None = Field(
        default=None,
        pattern=BLAKE3_PATTERN,
        description="The matching Guanyin incident that held or resolved this attention.",
    )

    @model_validator(mode="after")  # type: ignore[untyped-decorator]
    def validate_resolution(self) -> TaskAttentionFact:
        """Keep the resolution vocabulary consistent with its proof fields."""
        if self.unresolved != (self.resolution == "STOPPED"):
            raise ValueError("task attention unresolved state differs from its resolution")
        if self.resolution == "SUCCESSOR_SUCCEEDED" and (
            self.successor_task_id is None
            or self.successor_task_hash is None
            or self.successor_lifecycle != TaskLifecycle.SUCCEEDED.value
        ):
            raise ValueError("successful successor attention needs its canonical child facts")
        if self.resolution == "INCIDENT_RESOLVED" and self.incident_key is None:
            raise ValueError("resolved incident attention needs its incident key")
        return self


class TaskRecoveryView(_Contract):
    """Seal read-only recovery state, preserved evidence and owner-permitted actions.

    Seal a read-only task recovery projection with preserved evidence and owner-permitted actions.
    """

    kind: Literal["TaskRecoveryView"] = "TaskRecoveryView"
    guardian_mode: Literal["G0_READ_ONLY"] = "G0_READ_ONLY"
    active_remediation_attempt_count: Literal[0] = 0
    task_id: str
    task_kind: str
    lifecycle: str
    """Task Control's own lifecycle for this record version. The dispatcher's
    operation-return mask is not applied here; `operation_running` carries that fact."""
    operation_running: bool
    """This Host's command for the Task has not returned (a settled Task may still be
    publishing; a cancelled one may still be unwinding). Never a lifecycle."""
    cancellation: Literal["NOT_REQUESTED", "REQUESTED", "ACKNOWLEDGED"]
    stop: StopFact | None
    worker_failure: WorkerStop | None
    resume_refusal: str | None = Field(default=None, min_length=1, max_length=240)
    """Why this interrupted or parked Task cannot resume under what is installed now: its
    owner's typed refusal, or Task Control's when the compatibility moved against the latest
    execution. Asked before any resume; None when it would resume or nothing waits."""
    liveness: LivenessFact
    execution_binding_hash: str | None = Field(default=None, pattern=BLAKE3_PATTERN)
    """The compatibility binding of the latest execution; absent until a Task has started."""
    verified_stage_count: int = Field(ge=0)
    total_stage_count: int = Field(ge=1)
    stages: tuple[PreservedStage, ...] = Field(max_length=PLAN_WORK_ITEM_LIMIT)
    """Every work item of the plan, as many as Task Control's plan holds
    (`PLAN_WORK_ITEM_LIMIT`): a coverage run carries one set of its stages
    per unit."""
    artifact_refs: tuple[str, ...]
    """The safe projection's artifact references as Task Control publishes them (its own
    contract keeps the first sixteen distinct receipt references); the complete references
    are on `stages`."""
    actions: tuple[PermittedAction, ...]
    health: HealthSignal
    incidents: tuple[RuntimeIncident, ...]
    model_facts: Literal["NOT_OBSERVED"] = "NOT_OBSERVED"
    """This Host records no model-execution facts for its Tasks; a read-only view that
    called no model says nothing about what the Task used."""
    guardian: RuntimeGuardianProjection | None = None
    guardian_availability: Literal["PUBLISHED", "NOT_PUBLISHED"]
    """A domain Guanyin projection for this Task, when one is published by its owner."""
    task_record_hash: str = Field(pattern=BLAKE3_PATTERN)
    """The exact Task version every Task Control fact above describes; a confirmation carries
    it back and the owner refuses to act on any other version."""
    observed_at: datetime
    attention: TaskAttentionFact | None = Field(
        default=None,
        description="Current recovery attention bound to task_record_hash, when requested.",
    )
    view_hash: str = Field(pattern=BLAKE3_PATTERN)

    @model_serializer(mode="wrap")  # type: ignore[untyped-decorator]
    def omit_absent_attention(self, handler):  # type: ignore[no-untyped-def]
        """Keep the pre-attention view identity when its optional fact is absent."""
        serialized = handler(self)
        if self.attention is None:
            serialized.pop("attention", None)
        return serialized

    @model_validator(mode="after")  # type: ignore[untyped-decorator]
    def validate_identity(self) -> TaskRecoveryView:
        """Require aware observation time, bounded verified stages and exact recovery view identity.

        Returns:
            This contract after its declared consistency checks.

        Raises:
            ValueError: Clock, stage counts, guardian availability or view_hash differs.
        """
        if self.observed_at.tzinfo is None or self.observed_at.utcoffset() is None:
            raise ValueError("task recovery view clock must be timezone-aware")
        if self.attention is not None and self.attention.task_record_hash != self.task_record_hash:
            raise ValueError("task recovery attention differs from the viewed Task version")
        if self.verified_stage_count > self.total_stage_count:
            raise ValueError("task recovery view verified count exceeds plan")
        if (self.guardian is None) != (self.guardian_availability == "NOT_PUBLISHED"):
            raise ValueError("task recovery view guardian availability is inconsistent")
        if self.view_hash != scoped_model_digest(self, "view_hash", digest=canonical_hash):
            raise ValueError("task recovery view hash is invalid")
        return self


def _with_hash(model, values: dict[str, object], field: str):  # type: ignore[no-untyped-def]
    provisional = model.model_construct(**values, **{field: "0" * 64})
    identity = provisional.model_dump(mode="json", exclude={field})
    digest = (
        seal_payload_digest(field, identity, digest=canonical_hash)
        if model is TaskRecoveryView
        else canonical_hash(identity)
    )
    return model(**values, **{field: digest})


def _owner_words(code: str) -> str | None:
    """A stop code's words from its owners, the most actionable first, whatever the Task kind.

    The door's words for a data or Feature code, then the Host's (`explain`), which name the way
    on, then the maintenance guardian's, which name the stop: a stop reads its owner's words
    wherever it stopped, never words for one kind and the governed fallback for another (
    RR5's book read the bare code).
    """
    worded = (
        (
            refusal_words(code, for_stop=True).get("detail")
            if code.startswith(("data.", "feature."))
            else None
        )
        or explain(code).get("detail")
        or maintenance_words(code)
        or refusal_words(code, for_stop=True).get("detail")
    )
    return worded if isinstance(worded, str) and worded else None


def stop_detail(task_kind: str, code: str, source: str) -> str:
    """A bounded, user-safe explanation of one recorded stop code.

    Task Control's own codes and this Host's worker codes are explained here; every other
    code by its owners' words whatever the Task kind (`_owner_words`). Anything else is
    stated as what it is: the owner's typed code, with no retry implied. A code without
    installed words stays in the code field; it is never substituted for the person's
    explanation.
    """
    if code == "task_control.child_start_failed":
        return refusal_words(code)["detail"]
    if code == "task_control.ledger_rebuilt":
        return LEDGER_REBUILT_DETAIL
    if code == "TASK_WRITER_INTERRUPTED":
        return (
            "The writer stopped before the Task could record its next checkpoint. Stages "
            "already verified are kept; review the recovery view before resuming this Task."
        )
    if code.startswith("TASK_RECOVERY_EVIDENCE_INVALID:"):
        return (
            "A previously verified stage's evidence could not be verified during recovery, "
            "so the Task stopped before continuing. Restore the evidence or declare the work "
            "again through its owner's plan."
        )
    if code == "HOST_STOP_REQUESTED":
        return (
            "The Host stopped this Task at a safe point. Verified work is kept; "
            "serve the Host again to resume the same Task."
        )
    if code == "TASK_EXECUTION_INTERRUPTED":
        return (
            "The worker stopped before the current stage was verified. Verified stages and "
            "their artifacts are kept; resuming this same Task re-verifies them from their "
            "evidence and runs only the unverified stage again."
        )
    if code == "TASK_CANCELLED_BEFORE_START":
        return "Cancelled before any stage ran. Nothing was computed or published."
    if code in {"TASK_CANCELLED_AT_SAFE_CHECKPOINT", "TASK_CANCELLED_AFTER_WRITER_STOPPED"}:
        return (
            "The cancellation was acknowledged at a safe checkpoint. Stages verified before "
            "it are kept as recorded; the Task will not continue."
        )
    if code.startswith("TASK_STAGE_RAISED:"):
        return (
            "This stage raised the same unnamed error on three attempts in a row (its type and "
            "message are beside the code), so it was stopped rather than resumed again. Stages "
            "verified before it are kept. Once its cause is fixed, RECOVER with this version, "
            "as the recovery view offers it, reopens the same Task and runs the stage again."
        )
    if code == "TASK_STAGE_DID_NOT_COMPLETE":
        return (
            "A stage ended without completing and without a typed reason; its owner stopped "
            "the Task there. Nothing was retried."
        )
    if code in {"task_control.recovery_version_stale", "task_control.start_version_stale"}:
        return (
            "A confirmed resume reached Task Control after the Task had moved to another "
            "version and was refused there; nothing was started or changed. Review the Task "
            "again and confirm the version it shows now."
        )
    if code == "portfolio_application.task_not_dispatched":
        return (
            "The worker could not start this queued Task because the workspace's one active "
            "Task was still open (an interrupted Task holds that place). Nothing has run; resume "
            "it once the active Task has been resumed or cancelled."
        )
    if code.endswith("storage.managed_capacity_exceeded"):
        return (
            "The stage's write exceeds the workspace storage cap. Raise the cap (`storage "
            "set --cap-bytes <bytes>`), or preview a cleanup and confirm it on the person's "
            "yes, then resume the Task's offered request; "
            "its verified stages and retained results stay intact."
        )
    if code.endswith(":storage.disk_space_insufficient"):
        return (
            "The stage's write was refused by the workspace storage budget before anything "
            "was placed; nothing partial remains and no generation or receipt was published. "
            "Free managed space -- preview and confirm a cleanup plan, or review pinned "
            "inputs -- and prepare again; what is already sealed still reads."
        )
    if code.startswith("local_application.recovery_command_not_installed"):
        return (
            "This service has no recovery command for this Task kind; another adapter owns "
            "its resumption. The Task and its verified stages are unchanged."
        )
    if source == "WORKER":
        return (
            "This Host's command stopped outside Task Control with the recorded failure "
            "class; the Task's own lifecycle is the authority on what it may do next."
        )
    if (worded := _owner_words(code)) is not None:
        return worded[:STOP_WORDS_BOUND]
    if task_kind in _DATA_KINDS:
        return maintenance_failure_detail(code)[:STOP_WORDS_BOUND]
    return (
        "The Task stopped at a governed boundary whose reason has no installed explanation. "
        "Nothing was retried, and its verified stages are kept as recorded. Read its recovery "
        "view for the actions its owner permits."
    )[:STOP_WORDS_BOUND]


_STOPPED = frozenset(
    {TaskLifecycle.BLOCKED, TaskLifecycle.RECOVERY_REQUIRED, TaskLifecycle.CANCELLED}
)
"""The lifecycles `task_attention` reads as a stop, and a successor chain passes through."""


UPDATE_INPUTS_FIRST: Final = catalog_words()["research_update.inputs_first"]["en"]
"""Why a stopped update's plan is not offered while its inputs are not ready."""


def settled_by(holder: TaskRecord) -> str:
    """The same while a running update settles those inputs: that Task, and when to come back."""
    kind = "other" if holder.input.input_schema_id == DECISION_ADVANCEMENT_SCHEMA else "data"
    words = catalog_words()[f"research_update.{kind}_update_settles_inputs"]["en"]
    return words.replace("{subject}", str(holder.task_id))


def replan_offer(
    task: TaskRecord, owned: tuple[TaskReplan, Any] | None
) -> dict[str, object] | None:
    """Bind a stopped Task's preview or replacement route through its composed owner."""
    if owned is None:
        return None
    declared, owner = owned
    if declared.preview is None:
        return None
    _required, allowed = PortfolioResearchOperationRequest.field_contract(declared.preview)
    choices = allowed - {"recovery_task_id", "recovery_task_hash"}
    request = (
        {"operation": declared.preview}
        if not choices
        else cast(dict[str, object], owner.replan_request(task))
    )
    code = task.failure_code
    if isinstance(code, str) and code.partition(":")[0] == (
        "portfolio_update.revised_split_basis_requires_review"
    ):
        # Reopening the same declaration cannot change an already issued valuation.
        spec = request.get("spec")
        package = request.get("strategy_package_id") or (
            spec.get("strategy_package_id") if isinstance(spec, dict) else None
        )
        return refused(code, strategy_package_id=str(package) if package else None, for_stop=True)
    if task.lifecycle in _STOPPED:
        # A refused resume leaves its unbound plan read.
        if code := getattr(owner, "replan_refusal", lambda _: None)(task):
            refusal = {"failure_code": code, **refusal_words(code)}
            return {**refusal, "next_requests": {"plan": request}}
        return {
            **request,
            "recovery_task_id": str(task.task_id),
            "recovery_task_hash": task.record_hash,
        }
    return request


def _chain_end(
    task: TaskRecord,
    child: TaskRecord,
    successors: Mapping[UUID, TaskRecord],
    links: tuple[TaskRecoveryLink, ...],
) -> TaskRecord:
    """The Task a successor chain ends in, as a 0.1.3 workspace kept one.

    A successor that stopped too but whose own exact successor succeeded, at any depth, ends
    this stop as well; else `child`. One breadth-first walk over the links, each Task once.
    """
    if child.lifecycle not in _STOPPED:
        return child
    onward: dict[UUID, list[TaskRecoveryLink]] = {}
    for link in sorted(links, key=lambda link: (link.recorded_at, str(link.successor_task_id))):
        onward.setdefault(link.source_task_id, []).append(link)
    seen, queue = {task.task_id, child.task_id}, deque([child])
    while queue:
        node = queue.popleft()
        for link in onward.get(node.task_id, ()):
            following = successors.get(link.successor_task_id) if link.successor_task_id else None
            if (
                following is None
                or following.task_id in seen
                or link.source_record_hash != node.record_hash
                or following.task_kind != node.task_kind
            ):
                continue
            if following.lifecycle is TaskLifecycle.SUCCEEDED:
                return following
            seen.add(following.task_id)
            if following.lifecycle in _STOPPED:
                queue.append(following)
    return child


def _ended(actions: Any, attention: TaskAttentionFact | None) -> Any:
    """A stop its successor chain ended offers none of its own actions, each saying why."""
    if attention is None or attention.resolution != "SUCCESSOR_SUCCEEDED":
        return actions
    why = f"Continued by Task {attention.successor_task_id}, which succeeded."
    return type(actions)(a.model_copy(update={"available": False, "reason": why}) for a in actions)


def finished_stop(lifecycle: TaskLifecycle, fact: Mapping[str, object]) -> bool:
    """Whether the unfinished list leaves a stopped Task out.

    One owing no recovery, or a stop its successor chain ended, is finished there; a stop an
    incident resolved still waits for its decision.

    Args:
        lifecycle: The Task's lifecycle.
        fact: Its attention, as its recovery view carries it.

    Returns:
        True when the list leaves it out.
    """
    return (lifecycle is TaskLifecycle.RECOVERY_REQUIRED and not fact["unresolved"]) or (
        lifecycle is TaskLifecycle.BLOCKED and fact["resolution"] == "SUCCESSOR_SUCCEEDED"
    )


def resolved_read(body: dict[str, object], fact: TaskAttentionFact | None) -> None:
    """Lead a read of a stop its successor chain ended to that chain's end.

    Its history stays readable, and its only way on is the chain end's read: never its own
    resume, replan, cancel or network offer.

    Args:
        body: A status or recovery read, rewritten in place.
        fact: The stop's attention.
    """
    if fact is None or fact.successor_task_id is None:
        return
    successor = fact.successor_task_id
    led = {"successor": {"operation": "STATUS", "task_id": successor}}
    if fact.resolution == "NOT_STOPPED":  # cancelled, and the Task in its place is on its way
        body["next_requests"] = {**cast(dict[str, object], body.get("next_requests") or {}), **led}
        return
    if fact.resolution != "SUCCESSOR_SUCCEEDED":
        return
    for key in ("failure_code", "network_access", "next_command", "next_commands", "pack"):
        body.pop(key, None)
    # Only the fields each read already carries, so a typed read keeps its shape.
    owned = {
        "detail": f"Continued by Task {successor}, which succeeded.",
        "next_action": "READ_THE_TASK_WITH_TASK_SHOW",
        "resume_refusal": None,
        "worker_failure": None,
        "cancel_available": False,
    }
    body.update({key: value for key, value in owned.items() if key in body})
    body["next_requests"] = led


def asked_work(task: TaskRecord) -> tuple[str, str]:
    """What a Task was asked for, which a later Task of its kind may do in its place: a dated
    update's strategy, whose later update publishes every session through its own; any other
    kind's exact plan."""
    if task.input.input_schema_id == DECISION_ADVANCEMENT_SCHEMA:
        return task.task_kind, str(task.input.payload["plan"]["package_id"])
    return task.task_kind, str(task.plan.plan_hash)


def updates_since(
    task: TaskRecord, tasks: Iterable[TaskRecord], one_history: Callable[[str, str], bool]
) -> Iterator[TaskRecord]:
    """The updates admitted after a dated one that may do its day (`does_its_work`), in the
    admission order `tasks` has. Only that day's publication says that one did."""
    later = dropwhile(lambda t: t.task_id != task.task_id, tasks)
    next(later, None)
    return (t for t in later if does_its_work(task.input, t.input, one_history))


_GOES_ON: Final = frozenset(
    {
        TaskLifecycle.QUEUED,
        TaskLifecycle.RUNNING,
        TaskLifecycle.DEFERRED,
        TaskLifecycle.RECOVERY_REQUIRED,
    }
)
"""The states of an update that can still do the day it was admitted for."""


def stands_aside(task: TaskRecord, fact: TaskAttentionFact) -> bool:
    """Whether nothing starts a stopped Task: a later one has done its work, or, for a dated
    update, can still go on in its place. Where none can, it is its own recovery again."""
    if fact.resolution == "SUCCESSOR_SUCCEEDED":
        return True
    return _owes_a_day(task) and fact.successor_lifecycle in _GOES_ON


def _owes_a_day(task: TaskRecord) -> bool:
    """Whether a Task is a dated update stopped owing its recovery."""
    dated = task.input.input_schema_id == DECISION_ADVANCEMENT_SCHEMA
    return dated and task.lifecycle is TaskLifecycle.RECOVERY_REQUIRED


def _does_its_work(task: TaskRecord, later: TaskRecord) -> bool:
    """Whether a later Task did this one's work: the same ask; a dated update's through its
    session at least, as its owner found it published (`day_done`)."""
    if task.input.input_schema_id == DECISION_ADVANCEMENT_SCHEMA:
        return does_its_work(task.input, later.input, lambda *_: True)
    return asked_work(task) == asked_work(later)


def task_attention(
    task: TaskRecord,
    *,
    successors: Mapping[UUID, TaskRecord] | None = None,
    links: Iterable[TaskRecoveryLink] = (),
    incidents: Iterable[IncidentRecord] = (),
    superseded_by: TaskRecord | None = None,
    superseded_is_later: bool | None = None,
) -> TaskAttentionFact:
    """Project current stop attention from canonical Task, link and incident facts.

    A confirmed successor link is evidence only for its exact source record hash. A matching
    child must be a distinct canonical Task of the same kind that ``SUCCEEDED``, or whose chain
    did (`_chain_end`). A pending, failed, unreadable or invalid child keeps the source stopped
    unless another exact-version child succeeded or a resolved incident gives independent evidence.
    A blocked request may also be superseded by a later successful admission with
    its exact Task kind and ResearchPlan.plan_hash. A dated update, blocked or owed its recovery,
    is over only by the later one its owner names once its own date is published (`day_done`),
    never by a link's success; of several links, the one due first that can still go on stands in
    its place. Any other changed plan stays distinct; it needs the owner's explicit recovery link.
    Successful unrelated Tasks are never considered. Ledger-rebuilt Tasks cannot resume and hold
    no decision.

    A resolved incident is accepted only when it names this exact Task record hash
    and the same execution. Legacy resolved incidents without that hash are not
    proof of resolution and leave a stopped Task unresolved. An open incident for
    this Task's current execution takes precedence over a resolved incident.
    """
    if task.lifecycle not in _STOPPED:
        return TaskAttentionFact(
            unresolved=False,
            resolution="NOT_STOPPED",
            task_record_hash=task.record_hash,
        )

    successor_records, current_links_all = successors or {}, tuple(links)
    current_links = sorted(
        (
            link
            for link in current_links_all
            if link.source_task_id == task.task_id
            and link.source_record_hash == task.record_hash
            and link.successor_task_id is not None
            and link.successor_task_id != task.task_id
        ),
        key=lambda link: (link.recorded_at, str(link.successor_task_id)),
    )
    dated = task.input.input_schema_id == DECISION_ADVANCEMENT_SCHEMA
    if _owes_a_day(task):
        going = {
            (str(child.input.payload["plan"]["target"]), at): link
            for at, link in enumerate(current_links)
            if (child := successor_records.get(cast(UUID, link.successor_task_id)))
            and child.lifecycle in _GOES_ON
        }
        current_links = [going[min(going)]] if going else current_links[-1:]
    pending_successor: TaskAttentionFact | None = None
    for link in current_links:
        successor_id = link.successor_task_id
        assert successor_id is not None
        child = successor_records.get(successor_id)
        canonical_child = (
            child is not None
            and child.task_id == successor_id
            and child.task_id != task.task_id
            and child.task_kind == task.task_kind
        )
        if canonical_child:
            assert child is not None
            front = _chain_end(task, child, successor_records, current_links_all)
            if front.lifecycle is TaskLifecycle.SUCCEEDED and (
                not dated or task.lifecycle is TaskLifecycle.CANCELLED
            ):
                return TaskAttentionFact(
                    unresolved=False,
                    resolution="SUCCESSOR_SUCCEEDED",
                    task_record_hash=task.record_hash,
                    successor_task_id=str(front.task_id),
                    successor_task_hash=front.record_hash,
                    successor_lifecycle=front.lifecycle.value,
                )
        if pending_successor is None:
            pending_successor = TaskAttentionFact(
                unresolved=True,
                resolution="STOPPED",
                task_record_hash=task.record_hash,
                successor_task_id=str(successor_id),
                successor_task_hash=(child.record_hash if canonical_child and child else None),
                successor_lifecycle=(child.lifecycle.value if canonical_child and child else None),
            )

    if task.lifecycle is TaskLifecycle.CANCELLED:
        led = pending_successor
        return TaskAttentionFact(
            unresolved=False,
            resolution="NOT_STOPPED",
            task_record_hash=task.record_hash,
            successor_task_id=led and led.successor_task_id,
            successor_task_hash=led and led.successor_task_hash,
            successor_lifecycle=led and led.successor_lifecycle,
        )
    if (
        (task.lifecycle is TaskLifecycle.BLOCKED or _owes_a_day(task))
        and superseded_by is not None
        and superseded_by.task_id != task.task_id
        and _does_its_work(task, superseded_by)
        and (
            superseded_is_later
            if superseded_is_later is not None
            else superseded_by.admitted_at > task.admitted_at
        )
        and superseded_by.lifecycle is TaskLifecycle.SUCCEEDED
    ):
        return TaskAttentionFact(
            unresolved=False,
            resolution="SUCCESSOR_SUCCEEDED",
            task_record_hash=task.record_hash,
            successor_task_id=str(superseded_by.task_id),
            successor_task_hash=superseded_by.record_hash,
            successor_lifecycle=superseded_by.lifecycle.value,
        )
    if task_is_unrecoverable(task):
        return TaskAttentionFact(
            unresolved=False,
            resolution="UNRECOVERABLE",
            task_record_hash=task.record_hash,
        )

    current_execution = None if task.latest_execution_id is None else str(task.latest_execution_id)
    matching_incidents = tuple(
        incident
        for incident in incidents
        if incident.task_id == str(task.task_id) and incident.execution_id == current_execution
    )
    open_incident = next(
        (incident for incident in matching_incidents if incident.state == "OPEN"),
        None,
    )
    if open_incident is not None:
        return TaskAttentionFact(
            unresolved=True,
            resolution="STOPPED",
            task_record_hash=task.record_hash,
            successor_task_id=(
                None if pending_successor is None else pending_successor.successor_task_id
            ),
            successor_task_hash=(
                None if pending_successor is None else pending_successor.successor_task_hash
            ),
            successor_lifecycle=(
                None if pending_successor is None else pending_successor.successor_lifecycle
            ),
            incident_key=open_incident.key,
        )

    resolved_incident = next(
        (
            incident
            for incident in matching_incidents
            if incident.state == "RESOLVED"
            and incident.resolved_task_record_hash == task.record_hash
        ),
        None,
    )
    if resolved_incident is not None:
        return TaskAttentionFact(
            unresolved=False,
            resolution="INCIDENT_RESOLVED",
            task_record_hash=task.record_hash,
            incident_key=resolved_incident.key,
        )
    if pending_successor is not None:
        return pending_successor
    return TaskAttentionFact(
        unresolved=True,
        resolution="STOPPED",
        task_record_hash=task.record_hash,
    )


def _worker_stop(failure: str) -> tuple[str, str | None]:
    """The dispatcher's `Class: message` as a typed code and a class name, never the message."""

    head, _separator, tail = failure.partition(": ")
    if _separator == "":
        return (safe_failure_code(failure) or FAILURE_DETAIL_WITHHELD), None
    return (safe_failure_code(tail.strip()) or FAILURE_DETAIL_WITHHELD), head.strip()[:80] or None


def _bound_signal(
    execution: TaskExecution, readout: TaskHeartbeatReadout
) -> TaskHeartbeatSignal | None:
    """The signal the runner wrote for this execution: bound to its Task, execution and
    worker. A readable sidecar holds at most one; the latest wins should copies exist."""

    return max(
        (
            signal
            for signal in readout.signals
            if signal.task_id == execution.task_id
            and signal.execution_id == execution.execution_id
            and signal.worker_instance_id == execution.worker_instance_id
        ),
        key=lambda signal: (signal.observed_at, signal.sequence),
        default=None,
    )


def _liveness(
    projection: TaskSafeProjection,
    execution: TaskExecution | None,
    readout: TaskHeartbeatReadout,
    observed_at: datetime,
) -> LivenessFact:
    """The fact Task Control (`task_last_seen`) reads from the durable timestamp and the
    operational signal, the signal counted only when bound to this execution's identity.
    Availability and the source of the reported age are two facts: a bound signal older
    than the durable timestamp is available, reported at its own age, and not the source."""

    durable = execution.last_heartbeat_at if execution is not None else None
    signal = _bound_signal(execution, readout) if execution is not None else None
    telemetry: Literal["OPERATIONAL", "DURABLE_ONLY", "UNREADABLE", "UNBOUND", "NONE"] = (
        "NONE"
        if execution is None
        else "OPERATIONAL"
        if signal is not None
        else "UNREADABLE"  # a bound signal may sit in the sidecar that could not be read
        if readout.unreadable
        else "UNBOUND"
        if readout.signals
        else "DURABLE_ONLY"
    )
    operational_at = signal.observed_at if signal is not None else None
    sequence = signal.sequence if signal is not None else None
    seen = task_last_seen(durable, operational_at, observed_at)
    operational_age = seen.operational_age_seconds if seen is not None else None
    last_seen = seen.at if seen is not None else None
    last_source = seen.source if seen is not None else None
    source = (
        f"the runner's heartbeat #{sequence}"
        if last_source == "OPERATIONAL_SIGNAL"
        else "Task Control's durable timestamp (a stage boundary); the runner's heartbeat "
        f"#{sequence} is older, {int(operational_age or 0)} s ago"
        if telemetry == "OPERATIONAL"
        else "Task Control's durable timestamp only (a stage boundary; no runner heartbeat is "
        "recorded for this execution)"
        if telemetry == "DURABLE_ONLY"
        else "Task Control's durable timestamp only (a runner heartbeat store could not be "
        "read, so a signal for this execution may be hidden)"
        if telemetry == "UNREADABLE"
        else "Task Control's durable timestamp only (the recorded heartbeat is not bound to this "
        "execution's worker and is not counted)"
        if telemetry == "UNBOUND"
        else "nothing"
    )
    if projection.lifecycle not in {TaskLifecycle.RUNNING, TaskLifecycle.CANCEL_REQUESTED}:
        return LivenessFact(
            status="NOT_APPLICABLE",
            telemetry=telemetry,
            last_heartbeat_at=last_seen,
            last_heartbeat_source=last_source,
            operational_at=operational_at,
            operational_age_seconds=operational_age,
            signal_sequence=sequence,
            durable_at=durable,
            age_seconds=seen.age_seconds if seen is not None else None,
            note=(
                "The Task is not executing; its lifecycle, not a heartbeat, says where it stands."
            ),
        )
    if seen is None:
        return LivenessFact(
            status="NOT_OBSERVED",
            telemetry=telemetry,
            last_heartbeat_at=None,
            durable_at=None,
            age_seconds=None,
            note=(
                "No execution heartbeat has been recorded for this Task yet. Whether a worker "
                "is running is unknown to this view; nothing is inferred from time alone."
            ),
        )
    age = seen.age_seconds
    if seen.is_stale:
        return LivenessFact(
            status="NOT_RECENT",
            telemetry=telemetry,
            last_heartbeat_at=last_seen,
            last_heartbeat_source=last_source,
            operational_at=operational_at,
            operational_age_seconds=operational_age,
            signal_sequence=sequence,
            durable_at=durable,
            age_seconds=age,
            note=(
                f"No heartbeat for {int(age)} s by {source}. The worker may still be running or "
                "may have stopped; this view does not decide, retry, kill or restart anything."
            ),
        )
    return LivenessFact(
        status="OBSERVED",
        telemetry=telemetry,
        last_heartbeat_at=last_seen,
        last_heartbeat_source=last_source,
        operational_at=operational_at,
        operational_age_seconds=operational_age,
        signal_sequence=sequence,
        durable_at=durable,
        age_seconds=age,
        note=f"A heartbeat was recorded {int(age)} s ago by {source}.",
    )


def _actions(
    task: TaskRecord,
    projection: TaskSafeProjection,
    recoverable_kinds: frozenset[str],
    running: bool,
    replans: Mapping[str, TaskReplan],
    blocked_retry_reason: str | None = None,
    resume_refusal: str | None = None,
    replan_refusal: str | None = None,
) -> tuple[PermittedAction, ...]:
    short = str(task.task_id)[:8]
    lifecycle = projection.lifecycle
    cancel_reason = (
        "Task Control admits a cancellation request for this version."
        if projection.cancel_available and not projection.cancel_pending
        else "Cancellation is already requested; the worker has not acknowledged it yet."
        if projection.cancel_pending
        else f"The Task has ended ({lifecycle.value}); there is nothing to cancel."
    )
    cancel = PermittedAction(
        action="CANCEL",
        operation="CANCEL",
        admits=False,
        available=projection.cancel_available and not projection.cancel_pending,
        requires_confirmation=True,
        scope=(
            f"This Task only ({short}). Verified stages, their artifacts and every published "
            "result stay exactly as recorded; nothing is deleted or recomputed."
        ),
        expected_effect=(
            "Cancelled at once: it never started."
            if lifecycle is TaskLifecycle.QUEUED
            else "Cancelled at once: this Task's execution cannot be recovered."
            if task_is_unrecoverable(task)
            else "Closed at once: the stopped Task ends as cancelled, what it verified stays as "
            "recorded, and a goal it served no longer waits on it."
            if lifecycle is TaskLifecycle.BLOCKED
            else CANCELLATION_PENDING
        ),
        reason=cancel_reason,
    )
    # RECOVER is the owner's own re-enqueue: an interrupted Task, or a queued Task no command
    # is driving any more (its command returned without a dispatch while another Task held the
    # workspace's active place). A queued Task whose command is still waiting needs nothing.
    # It is an attempt: the Task may stop again, and Task Control records why.
    interrupted = lifecycle is TaskLifecycle.RECOVERY_REQUIRED
    parked = lifecycle is TaskLifecycle.QUEUED and not running
    # A BLOCKED Task is resumable only when its owner permits retrying its
    # repaired cause; the owner's words are the reason.
    retryable = lifecycle is TaskLifecycle.BLOCKED and blocked_retry_reason is not None
    resumable = interrupted or parked or retryable
    installed = task.task_kind in recoverable_kinds
    recover = PermittedAction(
        action="RECOVER",
        operation="RECOVER",
        admits=True,
        available=resumable and installed and resume_refusal is None,
        requires_confirmation=True,
        scope=(
            f"This same queued Task ({short}); no new Task and no new declaration. Nothing has "
            "run; it is handed back to the worker and starts once the workspace's active place "
            "is free."
            if lifecycle is TaskLifecycle.QUEUED
            else (
                f"This same Task ({short}); no new Task and no new declaration. Its "
                f"{projection.verified_stage_count} verified stage(s) and their artifacts are "
                "kept and re-verified from their evidence; only the unverified stage runs again."
                + (
                    " The blocked stage's checkpoint is re-verified and reused; only the "
                    "unfinished part is computed, after its owner re-checks the repaired cause."
                    if retryable
                    else ""
                )
            )
        ),
        expected_effect=(
            "An attempt: the Task starts under its first execution if the confirmed version "
            "still holds. If it completes it publishes once, and an identical declaration "
            "afterwards is reused exactly; it may stop again, and Task Control records why."
            if lifecycle is TaskLifecycle.QUEUED
            else (
                "An attempt: the Task returns to RUNNING under a new execution if the confirmed "
                "version still holds. If it completes it publishes once, and an identical "
                "declaration afterwards is reused exactly; it may stop again, and Task Control "
                "records why."
            )
        ),
        reason=(
            f"What this Task was admitted under has changed since ({resume_refusal}), so it "
            "cannot resume as recorded. Cancel it and plan the same work again."
            if resume_refusal is not None
            else (
                "Task Control holds this Task as interrupted and this service resumes its kind."
                if interrupted
                else str(blocked_retry_reason)
                if retryable
                else "No command is driving this queued Task any more; this service can hand "
                "it back to the worker."
            )
            if resumable and installed
            else (
                "The Task is queued and its command is still waiting its turn; nothing to resume."
                if lifecycle is TaskLifecycle.QUEUED
                else f"The Task is {lifecycle.value}; only an interrupted or parked queued Task "
                "can be resumed."
            )
            if not resumable
            else f"This service has no recovery command for {task.task_kind}."
        ),
    )
    declared = replans.get(task.task_kind)
    preview, admitting = (
        (None, "NONE") if declared is None else (declared.preview, declared.admitting)
    )
    actor = admitting in _MODEL_OPERATIONS
    direct = preview is not None and preview == admitting
    replan = PermittedAction(
        action="REPLAN",
        operation=preview or admitting,
        admits=preview is None or direct,
        available=preview is not None and replan_refusal is None,
        requires_confirmation=True,
        scope=(
            f"A new Task through {admitting}. This Task stays exactly as recorded: "
            "nothing here is changed, cancelled or deleted."
            if direct
            else (
                f"A new preview through {preview}, which records a plan and admits nothing. This "
                "Task stays exactly as recorded: nothing here is changed, cancelled or deleted."
            )
            if preview
            else (
                f"{admitting} admits a Task and runs its actor; it is that owner's own "
                "confirmed admission, not a re-plan. This Task stays exactly as recorded."
            )
        ),
        expected_effect=(
            LEDGER_REBUILT_NEXT
            if task.failure_code == "task_control.ledger_rebuilt"
            and preview is not None
            and replan_refusal is None
            else f"Starts a new Task through {admitting}; it does not resume or change this Task."
            if direct
            else (
                f"Nothing is admitted until {admitting} is confirmed with that owner"
                + (", which runs an analyst or reviewer actor" if actor else "")
                + ". An identical declaration is reused exactly once this Task has succeeded "
                "(no second Task or publication); a changed one admits a new Task beside this "
                "one; while this Task runs or waits, the owner answers with its own disposition."
            )
            if preview
            else (
                f"Only {admitting}, confirmed with its owner, admits work; it runs an actor and "
                "may publish. No confirmation-free re-plan exists for this kind."
            )
        ),
        reason=(
            replan_refusal
            if replan_refusal is not None
            else f"The owner admits this Task kind directly through {admitting}, "
            "without a plan preview."
            if direct
            else f"{task.task_kind} is previewed through {preview} and admitted through "
            f"{admitting}, each with that owner's own confirmation."
            if preview
            else f"No confirmation-free preview exists for {task.task_kind}; {admitting} admits."
        ),
    )
    return (cancel, recover, replan)


def _health_and_incidents(
    task: TaskRecord,
    projection: TaskSafeProjection,
    liveness: LivenessFact,
    stop: StopFact | None,
    observed_at: datetime,
) -> tuple[HealthSignal, tuple[RuntimeIncident, ...]]:
    lifecycle = projection.lifecycle
    if lifecycle is TaskLifecycle.SUCCEEDED:
        health = GuardianHealth.TERMINAL_SUCCEEDED
    elif lifecycle in {TaskLifecycle.BLOCKED, TaskLifecycle.CANCELLED}:
        health = GuardianHealth.TERMINAL_BLOCKED
    elif lifecycle in {
        TaskLifecycle.DEFERRED,
        TaskLifecycle.REVIEW_PENDING,
        TaskLifecycle.RECOVERY_REQUIRED,
    }:
        health = GuardianHealth.TERMINAL_DEFERRED
    elif liveness.status == "NOT_RECENT":
        health = GuardianHealth.LIVENESS_STALE
    elif lifecycle is TaskLifecycle.QUEUED:
        health = GuardianHealth.STARTING
    else:
        health = GuardianHealth.HEALTHY
    signal = _with_hash(
        HealthSignal,
        {
            "task_id": str(task.task_id),
            "status": health,
            "observed_at": observed_at,
            "last_heartbeat_at": liveness.last_heartbeat_at,
            "heartbeat_age_seconds": liveness.age_seconds,
        },
        "signal_hash",
    )
    incidents: list[RuntimeIncident] = []
    if stop is not None:
        incidents.append(
            _with_hash(
                RuntimeIncident,
                {
                    "incident_code": stop.code[:120],
                    "detected_at": observed_at,
                    "stage_id": stop.stage_id,
                    "user_safe_detail": stop.detail,
                    "shadow_only": True,
                },
                "incident_id",
            )
        )
    if health is GuardianHealth.LIVENESS_STALE:
        incidents.append(
            _with_hash(
                RuntimeIncident,
                {
                    "incident_code": "TASK_LIVENESS_NOT_RECENT",
                    "detected_at": observed_at,
                    "stage_id": projection.current_stage,
                    "user_safe_detail": liveness.note,
                    "shadow_only": True,
                },
                "incident_id",
            )
        )
    elif (
        health in {GuardianHealth.TERMINAL_BLOCKED, GuardianHealth.TERMINAL_DEFERRED}
        and not incidents
    ):
        incidents.append(
            _with_hash(
                RuntimeIncident,
                {
                    "incident_code": f"TASK_{lifecycle.value}",
                    "detected_at": observed_at,
                    "stage_id": projection.current_stage,
                    "user_safe_detail": (
                        f"The Task is {lifecycle.value} and its owner recorded no code."
                    ),
                    "shadow_only": True,
                },
                "incident_id",
            )
        )
    return signal, tuple(incidents)


def build_task_recovery_view(
    *,
    snapshot: TaskBoardSnapshot,
    running: bool,
    worker_failure: str | None,
    heartbeats: TaskHeartbeatReadout,
    recoverable_kinds: Iterable[str],
    observed_at: datetime,
    replans: Mapping[str, TaskReplan],
    blocked_retry_reason: str | None = None,
    resume_refusal: str | None = None,
    replan_refusal: str | None = None,
    attention: TaskAttentionFact | None = None,
) -> TaskRecoveryView:
    """Project one exact Task Control snapshot with separate dispatcher and liveness facts.

    Describe one Task version from Task Control's one-lock snapshot (`registry.board`),
    the dispatcher's two facts and what the runners' heartbeat sidecars hold for the
    snapshot's execution (read beside the snapshot through `TaskHeartbeatReader`: the
    rows under its id and the sidecars that could not be read). Each is kept apart from
    the durable snapshot. `replans` holds each Task kind's re-PLAN as the owner that admits
    it declares it; a kind no owner declares has none.
    """
    if observed_at.tzinfo is None or observed_at.utcoffset() is None:
        raise ValueError("task recovery view clock must be timezone-aware")
    task, items, execution, projection = (
        snapshot.task,
        snapshot.work_items,
        snapshot.execution,
        snapshot.projection,
    )
    if projection.task_record_hash != task.record_hash:
        raise ValueError("task_control.board_snapshot_inconsistent")
    lifecycle = projection.lifecycle
    stop: StopFact | None = None
    if task.failure_code:
        stopped = next(
            (
                item
                for item in items
                if item.lifecycle in {WorkItemLifecycle.BLOCKED, WorkItemLifecycle.CANCELLED}
                or (item.stage_id == task.active_work_item_id and item.failure_cause is not None)
            ),
            None,
        )
        stop = StopFact(
            code=task.failure_code,
            stage_id=stopped.stage_id if stopped is not None else task.active_work_item_id,
            detail=stop_detail(task.task_kind, task.failure_code, "TASK_CONTROL"),
            recoverable=lifecycle is TaskLifecycle.RECOVERY_REQUIRED,
            cause=stopped.failure_cause if stopped is not None else None,
        )
    worker: WorkerStop | None = None
    if worker_failure and lifecycle not in _TERMINAL:
        code, failure_type = _worker_stop(worker_failure)
        worker = WorkerStop(
            code=code,
            failure_type=failure_type,
            detail=stop_detail(task.task_kind, code, "WORKER"),
        )
    liveness = _liveness(projection, execution, heartbeats, observed_at)
    actions = _actions(
        task,
        projection,
        frozenset(recoverable_kinds),
        running,
        replans,
        blocked_retry_reason,
        resume_refusal,
        replan_refusal,
    )
    actions = _ended(actions, attention)
    health, incidents = _health_and_incidents(task, projection, liveness, stop, observed_at)
    values = {
        "task_id": str(task.task_id),
        "task_kind": task.task_kind,
        "lifecycle": lifecycle.value,
        "operation_running": running,
        "cancellation": (
            "REQUESTED"
            if lifecycle is TaskLifecycle.CANCEL_REQUESTED
            else "ACKNOWLEDGED"
            if lifecycle is TaskLifecycle.CANCELLED
            else "NOT_REQUESTED"
        ),
        "stop": stop,
        "worker_failure": worker,
        "resume_refusal": resume_refusal,
        "liveness": liveness,
        "execution_binding_hash": (
            execution.compatibility.compatibility_hash if execution is not None else None
        ),
        "verified_stage_count": projection.verified_stage_count,
        "total_stage_count": projection.total_stage_count,
        "stages": tuple(
            PreservedStage(
                stage_id=item.stage_id,
                lifecycle=item.lifecycle.value,
                evidence=tuple(evidence.reference for evidence in item.evidence),
                evidence_count=len(item.evidence),
            )
            for item in items
        ),
        "artifact_refs": projection.artifact_refs,
        "actions": actions,
        "health": health,
        "incidents": incidents,
        "model_facts": "NOT_OBSERVED",
        "guardian": None,
        "guardian_availability": "NOT_PUBLISHED",
        "task_record_hash": task.record_hash,
        "observed_at": observed_at,
        "attention": attention,
    }
    # Background projections can be built outside a serving request or work item.
    with stage_digests():
        return _with_hash(TaskRecoveryView, values, "view_hash")


def way_on(
    body: dict[str, object],
    way: Mapping[str, Any],
    offered: Mapping[str, object],
    subject: Mapping[str, object],
    stopped: bool,
) -> None:
    """Set a recovery view's offers and lead, as an admitted read of a stop gives them.

    Args:
        body: The view's answer, completed in place.
        way: The stopped Task's owner's words and way on; empty when it names none.
        offered: The view's own bound requests: recover, cancel, replan.
        subject: The requests its subject's owner offers.
        stopped: Whether the Task stopped, so an offer it carries leads.
    """
    owned = way.get("next_requests") or {}
    requests = {**owned, **offered, **subject}
    if requests:
        body["next_requests"] = requests
    for key in ("next_command", "next_commands", "pack"):
        if key in way:
            body[key] = way[key]
    if "detail" in body and body.get("lifecycle") == "CANCELLED":
        body["detail"] = CANCELLATION_REPLAN
    lead = (
        "REPORT_THE_STOP"
        if body.get("lifecycle") == "CANCELLED"
        else (
            way.get("next_action") or ("SEND_THE_OFFERED_REQUEST" if offered and stopped else None)
        )
    )
    if lead:
        body["next_action"] = lead


RecoverableKinds = Callable[[], frozenset[str]]

__all__ = [
    "CANCELLATION_PENDING",
    "CANCELLATION_REPLAN",
    "LivenessFact",
    "PermittedAction",
    "PreservedStage",
    "RecoverableKinds",
    "StopFact",
    "TaskAttentionFact",
    "TaskRecoveryView",
    "WorkerStop",
    "asked_work",
    "build_task_recovery_view",
    "cancellation_pending",
    "stop_detail",
    "task_attention",
    "task_facts",
    "way_on",
]


type DayDone = Callable[[TaskRecord], TaskRecord | None]
"""The later update that published a dated one's own day, as the updates' owner reads it."""


def task_facts(
    registry: Any, task_id: UUID, day_done: DayDone = lambda _task: None
) -> tuple[Any, ...] | None:
    """A Task's kind, lifecycle, update clock, the successor that continued its stop, its
    record's version and its sealed input.

    Args:
        registry: Task Control's registry.
        task_id: The Task.
        day_done: The updates' owner's answer for a dated one.

    Returns:
        The facts a goal reads: the fourth the successor that succeeded (read as
        `task_attention` reads it) or none, the fifth the version Task Control advances with
        each write of the Task's record, the sixth its input's hash, the work it was admitted
        to do, the seventh what stopped it; nothing when the Task is absent.
    """
    try:
        task = registry.task(task_id)
    except TaskNotFoundError:
        return None
    facts = task.task_kind, task.lifecycle.value, task.updated_at
    ended = task.lifecycle in (TaskLifecycle.BLOCKED, TaskLifecycle.CANCELLED)
    if not ended and not _owes_a_day(task):
        return (*facts, None, task.version, task.input.input_hash, task.failure_code)
    fact = continued_by(registry, task, day_done)
    did = fact.successor_task_id if fact.resolution == "SUCCESSOR_SUCCEEDED" else None
    return (
        *facts,
        UUID(did) if did else None,
        task.version,
        task.input.input_hash,
        task.failure_code,
    )


def continued_by(registry: Any, task: TaskRecord, day_done: DayDone) -> TaskAttentionFact:
    """What became of one stopped or ended Task, read from its own links and, for a dated update,
    from its day's publication."""
    links = registry.recovery_links(task.task_id)
    successors = {}
    for link in links:
        if link.successor_task_id is not None:
            successors[link.successor_task_id] = registry.task(link.successor_task_id)
    dated = task.input.input_schema_id == DECISION_ADVANCEMENT_SCHEMA
    done = day_done(task) if dated and task.lifecycle is not TaskLifecycle.CANCELLED else None
    return task_attention(
        task,
        successors=successors,
        links=links,
        superseded_by=done,
        superseded_is_later=True,
    )
