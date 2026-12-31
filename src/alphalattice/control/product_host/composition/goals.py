"""The Host's revisioned Goal ledger and exact-read submission check (LAWS OP13).

Records declarations, attributed activity and submissions; never judges their truth or
computes research.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import AbstractContextManager, ExitStack, contextmanager, nullcontext, suppress
from dataclasses import dataclass, fields, replace
from dataclasses import field as dataclass_field
from datetime import date, datetime
from functools import partial
from pathlib import Path
from secrets import token_hex
from time import monotonic
from typing import TYPE_CHECKING, Any, Protocol, Self
from uuid import UUID

import yaml  # type: ignore[import-untyped]
from pydantic import ValidationError

from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.capabilities.domain_contracts.project_layout import command_prefix
from alphalattice.control.data_platform.contracts import (
    DataRemediationActorSubmission,
    DataRemediationExecutionReceipt,
)
from alphalattice.control.data_platform.data_decision_rule import (
    AGENT_CHOICE,
    ESCALATE,
    RULE_TASK,
    RULED_RUNS,
    RULED_TASKS,
    Authority,
    DataDecisionRule,
    Held,
    held_decisions,
    rule_actor_id,
)
from alphalattice.control.data_platform.data_decision_rule import attach as attach_rule
from alphalattice.control.product_host.composition import goal_opening
from alphalattice.control.product_host.composition.first_use_road import (
    record_first_use,
    record_open_first_use,
)
from alphalattice.control.product_host.composition.goal_check import (
    ITS_TRIES,
    NOTHING_TRIED,
    READING_GOAL_REFERENCE,
    GoalJourney,
    JourneyFacts,
    end_asks,
    end_owes,
    evidence_words,
    goal_schema,
    journey_for,
    missing_items,
    offer_completion,
    offered_attach,
    reference_request,
    resubmit,
)
from alphalattice.control.product_host.composition.plain_refusals import explain
from alphalattice.control.product_host.composition.research_workspace import (
    read_research_workspace_manifest,
)
from alphalattice.control.product_host.composition.strategy_scorecards import goal_search
from alphalattice.control.product_host.composition.task_kinds import STRATEGY_ACTIVATION_TASK_KIND
from alphalattice.control.product_host.goals import taking
from alphalattice.control.product_host.publication.goals import (
    SCHEDULE,
    GoalRefusal,
    GoalStore,
    first_use_review_road,
    session_work_operation,
    sessions_of,
)
from alphalattice.foundation.data_layer.log import uuid7
from alphalattice.foundation.feature_engine.inputs.gateway import FeatureInputAgentCase
from alphalattice.foundation.feature_engine.storage.repositories import PanelStateRepository
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
from alphalattice.interface.local_application import goal_history
from alphalattice.interface.local_application.activity import ExternalActivityEventDocument
from alphalattice.interface.local_application.cli_contract import (
    REQUEST_PROVENANCE,
    RequestProvenance,
    join,
    outcome_of,
    reflection_offer,
    refusal_words,
    shell,
    worded,
)
from alphalattice.interface.local_application.failure_codes import (
    located_failure,
    public_failure,
)
from alphalattice.interface.local_application.goals import (
    DAILY_NETWORK_ASK,
    Goal,
    GoalAcceptedAnswerContext,
    GoalAcceptedAnswerReceipt,
    GoalCompletion,
    GoalDeclaration,
    GoalEnding,
    GoalKind,
    GoalReference,
    GoalReferenceRequest,
    GoalSession,
    GoalStatement,
    GoalSubmission,
    GoalTaskFact,
    declaration_hash,
    is_first_use,
    one_answer_requests,
    page_answers,
    relayed_choice,
    relayed_decision,
    target_sessions,
    yes_requests,
)
from alphalattice.interface.local_application.native_bridge import joined_members
from alphalattice.interface.local_application.portfolio_research import (
    LEAD_STEP_OPERATIONS,
    PortfolioResearchOperationRequest,
    decision_hash,
    validate_request_document,
)
from alphalattice.interface.local_application.project_instructions import Work, look_behind
from alphalattice.interface.local_application.questions import (
    ANALYST_READS_QUESTION,
    CODED_ONLY,
    FIRST_USE_ANALYST_SCOPE,
    OWN_REQUEST,
    PersonConfirmation,
    analyst_question_scope,
    person_question,
    question_codes_for,
    relayed_question,
)
from alphalattice.interface.local_application.record_report import spoken
from alphalattice.kernel.config import AGENT_HOSTS
from alphalattice.kernel.door import AnsweredQuestion, AskedQuestion, question_key
from alphalattice.kernel.execution import EVENTS, EventDeadline
from alphalattice.kernel.identity import is_blake3
from alphalattice.protocols.actor_execution import ActorKind
from alphalattice.protocols.actor_execution.bundles import (
    bundle_directory_key,
    bundle_slot,
)

_SOURCE_DATE_REFUSALS = (
    "workspace_preparation.local_inputs_after_requested_date",
    "data.current_universe_no_feature_ready_listings",
)

TaskFacts = Callable[[UUID], tuple[Any, ...] | None]
"""A Task's kind, lifecycle, update time and succeeded successor, or nothing when absent."""
_RUN_BY = {**RULED_RUNS, "workspace_preparation": "WORKSPACE_PREPARE_CONFIRM"}
"""The operation that sends each run a data case can stop, by the run's Task kind."""

# Only exact read selections can be evidence. Plans, lists, newest-result defaults,
# actor requests and current activation are deliberately not evidence references.
REFERENCE_OPERATIONS = {
    "EXPERIMENT_CONTROLS": ("DATA_FEATURES",),
    "DATA_UPDATE_READBACK": ("DATA_FEATURES",),
    "EXPERIMENT_READBACK": ("FACTOR_FOUNDATION", "ALPHA", "RISK", "PORTFOLIO"),
    "EXPERIMENT_ALPHA_COMPARE": ("ALPHA",),
    "EXPERIMENT_CURATION": ("FACTOR_FOUNDATION",),
    "EXPERIMENT_FOUNDATION_READBACK": ("FACTOR_FOUNDATION",),
    "EXPERIMENT_COMPARE": ("PORTFOLIO",),
    "EXPERIMENT_RISK_EXPORT": ("RISK",),
    "REPORT": ("PORTFOLIO",),
    "COMPARE": ("PORTFOLIO",),
    "EVIDENCE_CRO_EXPORT": ("EVIDENCE_CRO",),
    "COMMITTEE_READ": ("EVIDENCE_CRO",),
    "RESEARCH_UPDATE_READBACK": ("PORTFOLIO",),
    # A formula factor's trial and its review packet, each read exactly.
    "FEATURE_TRIAL_READBACK": ("DATA_FEATURES",),
    "FEATURE_REVIEW": ("DATA_FEATURES",),
    # What the goal's own research tried: its judged files and its studies.
    "EXPERIENCE_RESEARCH": ("ALPHA", "PORTFOLIO"),
}
COMPARISON_REFUSALS = frozenset(
    {
        "portfolio_research.comparison_completed_books_required",
        "portfolio_research.comparison_input_or_support_mismatch",
        "portfolio_research.comparison_requires_two_results",
        "alpha_research.saved_comparison_input_binding_hash_mismatch",
        "alpha_research.saved_comparison_target_recipe_binding_hash_mismatch",
        "alpha_research.saved_comparison_target_materialization_binding_hash_mismatch",
        "alpha_research.saved_comparison_ordered_feature_ids_mismatch",
        "alpha_research.saved_comparison_target_values_mismatch",
        "alpha_research.saved_comparison_metric_policy_hash_mismatch",
        "alpha_research.saved_comparison_split_policy_hash_mismatch",
        "alpha_research.saved_comparison_fold_commitment_mismatch",
        "alpha_research.saved_comparison_score_support_mismatch",
    }
)
CONVERSATION_SHOWN = 50
"""A shown record keeps the newest entries; the narrative used by waiters keeps them all."""
ANSWERED = frozenset({"ACCEPTED", "DONE"})
"""An answer submission that closes its bundle: the product accepted it."""

_DECLARATION_TEMPLATE: dict[str, object] = {
    "title": "What the goal is called",
    "objective": "What is to be achieved, in one sentence.",
    "kind": "RESEARCH",
    "criteria": [{"criterion_id": "done", "text": "What completes it, in one sentence."}],
    "deliverables": [
        {
            "deliverable_id": "result",
            "kind": "RESULT",
            "description": "The exact result it delivers.",
        }
    ],
}
"""The shortest goal declaration, valid as it stands, its words for the author to replace
; `goal schema` prints every field."""

MESSAGE_EVENT = "NATIVE_COORDINATION_MESSAGE"
_EVENT_FIELDS = (
    ("agent_id", "native_agent_id"),
    ("role", "role"),
    ("message_kind", "message_kind"),
    ("message_id", "message_id"),
    ("message_sha256", "message_sha256"),
    ("recipient_id", "recipient_id"),
    ("reply_to", "reply_to"),
    ("reference", "reference"),
    ("input_channel", "input_channel"),
    ("source_time_kind", "source_time_kind"),
    ("submitted_by", "submitted_by"),
    ("bundle_reference", "bundle_reference"),
    ("answer_reference", "answer_reference"),
    ("authorship_basis", "authorship_basis"),
    ("bundle_role", "bundle_role"),
)
USAGE_EVENT = "NATIVE_AGENT_USAGE"
_USAGE_COUNTS = (
    "responses",
    "input_tokens",
    "cache_read_tokens",
    "cache_write_tokens",
    "output_tokens",
)
_USAGE_FIELDS = (
    "model",
    "efforts",
    "pin_differs",
    "spawned",
    *_USAGE_COUNTS,
    "last_at",
    "source_kind",
    "sample_time_kind",
    "sampled_at",
)
_NATIVE_USAGE_CHANNELS = frozenset(
    {
        "CODEX_SESSION_FILE",
        "CLAUDE_CODE_SESSION_FILE",  # retained historical observations
        *(host.usage_channel for host in AGENT_HOSTS.values() if host.usage_channel),
    }
)


def _usage_metadata(entry: Mapping[str, object]) -> dict[str, object]:
    """Project the recorded source once and retain the actual latest usage-record time."""
    metadata = {
        name: entry[name]
        for name in ("source_kind", "sample_time_kind", "sampled_at")
        if name in entry
    }
    channel = entry.get("input_channel")
    if (
        "source_kind" not in metadata
        and isinstance(channel, str)
        and channel in _NATIVE_USAGE_CHANNELS
    ):
        metadata["source_kind"] = channel
    if (
        metadata.get("sample_time_kind") == "LATEST_USAGE_RECORD_AT"
        and isinstance(entry.get("last_at"), str)
        and entry["last_at"]
    ):
        metadata["sampled_at"] = entry["last_at"]
    return metadata


def assignment_records(entries: Sequence[Mapping[str, Any]], goal: Goal) -> list[dict[str, Any]]:
    """Acceptance completes an exact bundle; closing the Goal archives unanswered work."""
    answered = {
        entry.get("bundle_reference"): entry
        for entry in entries
        if (entry.get("operation") == "AGENT_ANSWER_SUBMIT" and entry.get("status") in ANSWERED)
        or (
            entry.get("event_kind") == MESSAGE_EVENT
            and (
                (entry.get("input_channel"), entry.get("message_kind"))
                == ("PRODUCT_ACCEPTED_ANSWER", "answer")
                or (
                    entry.get("input_channel"),
                    entry.get("message_kind"),
                    entry.get("authorship_basis"),
                )
                == ("PRODUCT_REVIEW", "acceptance", "HOST_ACCEPTED")
            )
        )
    }
    prepared: dict[str, dict[str, Any]] = {}
    for entry in entries:
        reference = entry.get("bundle_reference")
        if (
            entry.get("operation") == "AGENT_BUNDLE_PREPARE"
            and entry.get("status") == "AGENT_BUNDLE_READY"
            and isinstance(reference, str)
        ):
            fields = {key: entry.get(key) for key in ("bundle_reference", "agent_role", "task_id")}
            prepared.setdefault(reference, {**fields, "prepared_at": entry.get("recorded_at")})
    for reference, row in prepared.items():
        answer = answered.get(reference)
        row["state"] = "COMPLETED" if answer else "ARCHIVED" if goal.state != "OPEN" else "OPEN"
        if answer:
            row["receipt"] = {
                key: answer[key]
                for key in ("recorded_at", "status", "answer_reference", "observation_id")
                if key in answer
            }
        elif goal.state != "OPEN":
            row["receipt"] = {"goal_id": str(goal.goal_id), "goal_hash": goal.goal_hash}
        else:
            row.update(
                reason="No accepted answer is recorded.",
                next_action="Ask the assigned specialist to submit the prepared answer.",
            )
    return list(prepared.values())


def conversation_entries(entries: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """The goal's conversation: what the product recorded of its Sessions' work, in time order.

    Each request a bound Session sent under the goal is a product fact, and so is an accepted
    answer filed beside it; previously filed messages stay as recorded.
    """
    rows: list[dict[str, Any]] = []
    for number, entry in enumerate(entries):
        if entry.get("event_kind") == MESSAGE_EVENT:
            rows.append(dict(entry))
        elif "operation" in entry and entry.get("agent_session"):
            rows.append(
                {
                    "recorded_at": entry.get("recorded_at"),
                    "message_kind": entry["operation"],
                    "message_id": f"request-{number}",
                    "input_channel": "PRODUCT_OPERATION",
                    "summary": str(entry.get("status") or ""),
                    "agent_vendor": entry.get("agent_vendor"),
                    "agent_session": entry.get("agent_session"),
                    "agent_id": entry.get("agent_session"),
                    **{
                        name: entry[name]
                        for name in ("task_id", "bundle_reference", "agent_role")
                        if entry.get(name)
                    },
                }
            )
    return sorted(rows, key=lambda row: str(row.get("recorded_at") or ""))


def narrative_mark(saved: Mapping[str, Any], tasks: int) -> str:
    """What a goal's waiter reads, as sixteen hex digits of three numbers that only grow: the
    rows the goal's record keeps (5), its head revision (3) and ``tasks`` (8), its Tasks'
    record versions summed, each successor that continued a stop counted once (Task Control
    advances a Task's version with each write of its record, its lifecycle among them). A
    message, any Task moving on or a new revision moves it; a read that finds nothing new
    keeps it."""
    record = saved["record"]
    rows = record["request_count"] + record["event_count"]
    revision = saved["head"]["revision"]
    return f"{rows & 0xFFFFF:05x}{revision & 0xFFF:03x}{tasks & 0xFFFFFFFF:08x}"


def lead_model(entries: Sequence[Mapping[str, object]], session: GoalSession) -> str | None:
    """The model a Session's own latest reading names, its subagents' apart; None when it reported
    none. What an agent says of itself is never read for it."""
    lead = {"agent_vendor": session.vendor, "agent_session": session.session_id}
    lead["agent_id"] = session.session_id
    own = [
        str(entry["model"])
        for entry in entries
        if entry.get("event_kind") == USAGE_EVENT
        and entry.get("model")
        and all(entry.get(key) == value for key, value in lead.items())
    ]
    return own[-1] if own else None


def session_usage(entries: Sequence[Mapping[str, object]]) -> list[dict[str, Any]]:
    """Each session's agents with their latest reading by model, without an unproved sum (AU).

    A reading is one participant's cumulative count from its admitted session file, the latest
    replacing the previous; parent and child readings are never added. One that differs from
    its role card says so (``pin_differs``).
    """
    readings: dict[tuple[str, str, str, str], Mapping[str, object]] = {}
    for entry in entries:
        key = (
            str(entry.get("agent_vendor")),
            str(entry.get("agent_session")),
            str(entry.get("agent_id")),
        )
        if entry.get("event_kind") == USAGE_EVENT and entry.get("model"):
            readings[(*key, str(entry["model"]))] = entry
    sessions: dict[tuple[str, str], dict[str, Any]] = {}
    for (vendor, session, agent, model), entry in sorted(readings.items()):
        texts = {name: str(entry.get(name, "")) for name in _USAGE_COUNTS}
        counts = {
            name: int(text) for name, text in texts.items() if text.isascii() and text.isdigit()
        }
        held = sessions.setdefault(
            (vendor, session),
            {"vendor": vendor, "session_id": session, "participants": {}},
        )
        participant = held["participants"].setdefault(
            agent,
            {
                "agent_id": agent,
                "role": entry.get("role"),
                **({"spawned": entry["spawned"]} if entry.get("spawned") else {}),
                "models": [],
                "pin_differs": [],
            },
        )
        participant["models"].append(
            {
                "model": model,
                "efforts": [e for e in str(entry.get("efforts") or "").split(",") if e],
                **counts,
                "last_at": entry.get("last_at"),
                **_usage_metadata(entry),
            }
        )
        differs = {*participant["pin_differs"], *str(entry.get("pin_differs") or "").split(",")}
        participant["pin_differs"] = sorted(differs - {""})
    return [
        {
            "vendor": held["vendor"],
            "session_id": held["session_id"],
            "participants": list(held["participants"].values()),
            "aggregation": "NOT_COMBINED",
        }
        for held in sessions.values()
    ]


def superseded_in_goal(tasks: list[GoalTaskFact], work: dict[UUID, str]) -> list[GoalTaskFact]:
    """A BLOCKED Task a later SUCCEEDED Task of the same work in the same goal finished is
    continued by it, so it accounts for itself (goals.md): the newest such successor. The same
    work is the same sealed input (``work``, by Task); a success for another request never
    continues a stop. A Task with no update clock (a legacy seal) or no known input is never
    continued this way."""
    marked = []
    for fact in tasks:
        stopped_at = fact.updated_at
        later = [
            (finished_at, other.task_id)
            for other in tasks
            if fact.state == "BLOCKED"
            and fact.continued_by is None
            and stopped_at is not None
            and other.kind == fact.kind
            and work.get(fact.task_id) is not None
            and work.get(other.task_id) == work.get(fact.task_id)
            and other.state == "SUCCEEDED"
            and (finished_at := other.updated_at) is not None
            and finished_at > stopped_at
        ]
        successor = max(later, default=None)
        continued = None if successor is None else {"continued_by": successor[1]}
        marked.append(fact if continued is None else fact.model_copy(update=continued))
    return marked


class RelayRefusal(ValueError):
    """A person's relay refusal with wording or recovery from the Goal owner."""

    def __init__(
        self,
        code: str = "person_confirmation.question_not_issued",
        *,
        recovery: dict[str, Any] | None = None,
    ) -> None:
        """Keep the original refusal code with its optional recovery fields."""
        super().__init__(code)
        self.recovery = recovery or {}


def _relay_session_required(*, missing_goal: bool = False) -> RelayRefusal:
    """Keep the session refusal code and identify the missing prerequisite."""
    message = (
        "person_confirmation.relay_goal_missing"
        if missing_goal
        else "person_confirmation.relay_session_missing"
    )
    return RelayRefusal(
        "person_confirmation.session_required", recovery={"detail": worded(message)}
    )


class DailySchedule(Protocol):
    """What the person's daily schedule answers about its own days (`ResearchUpdateAutomation`)."""

    def ran(self, task_id: UUID) -> str | None:
        """The strategy whose day the schedule ran under this Task; None for another's Task."""

    def deciding(self, package: str) -> AbstractContextManager[dict[str, str] | None]:
        """The setting a strategy's day decides under now, by its hash, or None once it stands
        not; while it is held, no change of the setting returns."""

    def approvals(self) -> Mapping[str, tuple[tuple[str, ...], datetime]]:
        """Every setting that was the person's yes, by its hash: its strategies and its time."""


@dataclass(frozen=True, slots=True)
class _RuleScope:
    """What a Task's rule decisions rest on: whose authority, the ledger that keeps them, what
    the Task's bounds count and the authority as each decision is written under it."""

    authority: str
    ledger: UUID
    bounds: Callable[[], Iterable[Mapping[str, object]]]
    deciding: Authority


class AnalystOfferChanged(ValueError):
    """A relayed Analyst answer that does not fit the pending question. Where that question is
    known, `relay` is its own relay request, so the refusal names the exact command to send."""

    code = "person_confirmation.analyst_offer_changed"

    def __init__(
        self, question: Mapping[str, Any] | None = None, question_id: str | None = None
    ) -> None:
        """Hold the pending question's relay, its own id kept, when the question is known."""
        super().__init__(self.code)
        self.relay: dict[str, Any] | None = None
        if question is not None and (bundles := question.get("analyst_reads_bundles")):
            from alphalattice.control.product_host.composition.roads import (  # lazy: refusal
                analyst_relay,
            )

            asked = {**question, "code": ANALYST_READS_QUESTION}
            self.relay = analyst_relay(
                {**asked, **({"question_id": question_id} if question_id else {})}, bundles
            )


@dataclass(slots=True)
class GoalReferenceReadScope:
    """One goal request's verified owner reads, never a cross-request cache.

    References naming one owner operation reuse its response here, each checking its own
    sealed identity. As a context manager it bounds the Alpha owner's verified chunk tables to
    this request: a task cited twice is read once, the next request afresh.
    """

    _responses: dict[str, dict[str, Any]] = dataclass_field(default_factory=dict)
    _artifacts: ExitStack | None = None
    owner_read_count: int = 0
    owner_read_cache_hits: int = 0
    reference_verification_count: int = 0

    def __enter__(self) -> Self:
        """Open this request's scope for the owners' verified reads."""
        stack = ExitStack()
        self._artifacts = stack
        return self

    def __exit__(self, *_exc: object) -> None:
        """Close the scope and release the reads it held."""
        stack, self._artifacts = self._artifacts, None
        if stack is not None:
            stack.close()

    def read(
        self,
        *,
        document: Mapping[str, Any],
        request: PortfolioResearchOperationRequest,
        reader: Callable[[PortfolioResearchOperationRequest, str], dict[str, Any]],
        caller: str,
        head: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """One owner read, answered once per request for the same exact document.

        A read for a goal, by the identity of its head this request already holds, is sent as
        that goal's, never as the goal the caller's request names or its Session holds: an open
        goal counts it, and a closed goal's read names no goal and no Session, so it neither
        refuses nor records under any.
        """
        key = canonical_hash(dict(document))
        cached = self._responses.get(key)
        if cached is not None:
            self.owner_read_cache_hits += 1
            return cached
        sent = REQUEST_PROVENANCE.get()
        token = REQUEST_PROVENANCE.set(
            sent
            if head is None or sent is None
            else replace(sent, goal_id=head["goal_id"])
            if head["state"] == "OPEN"
            else replace(sent, goal_id=None, session=None)
        )
        try:
            body = reader(request, caller)
        finally:
            REQUEST_PROVENANCE.reset(token)
        self._responses[key] = body
        self.owner_read_count += 1
        return body

    def counts(self) -> dict[str, int | bool]:
        """How many owner reads this request made, cached and verified."""
        return {
            "request_scoped": True,
            "reference_verification_count": self.reference_verification_count,
            "owner_read_count": self.owner_read_count,
            "owner_read_cache_hits": self.owner_read_cache_hits,
        }


_SESSION_GOAL_OPERATIONS = frozenset(
    {
        "GOAL_SHOW",
        "GOAL_NARRATIVE",
        "GOAL_PROFILE",
        "GOAL_EXPORT",
        "GOAL_ATTACH",
        "GOAL_NOTE",
        "GOAL_REVISE",
        "GOAL_SUBMIT",
        "GOAL_ABANDON",
    }
)
"""The operations that take the session's own goal when the request names none; a
write without its hash applies to the goal's current revision."""


if TYPE_CHECKING:
    from alphalattice.control.task_control.contracts import TaskRecord

    from .roads import RoadLedger, RoadState


class GoalApplication:
    """The goal ledger's owner: its operations, its record and its check (LAWS OP13)."""

    def __init__(
        self,
        store: GoalStore,
        clock: Callable[[], datetime],
        read: Callable[[PortfolioResearchOperationRequest, str], dict[str, Any]],
        admitted_at: Callable[[UUID], datetime],
        task_facts: TaskFacts,
        *,
        workspace: Path,
        preparation_completed: Callable[[], bool] = lambda: False,
        roads: Callable[[], RoadLedger] | None = None,
        update_names: Callable[[UUID], dict[str, Any]] | None = None,
        update_reviewed: Callable[[UUID], UUID | None] = lambda _: None,
        schedule: Callable[[], DailySchedule | None] = lambda: None,
        questions: Callable[[], Mapping[str, Sequence[tuple[str, str]]]] = dict,
        tryout: bool = False,
    ) -> None:
        """Bind the store, clock, owners' reader, Task facts; handoffs name `workspace`.
        `questions` reads what still waits for the person, by the goal it was asked in.
        `update_names` reads what an update and its review are called, and proves neither;
        `update_reviewed` names the update a review's Task read."""
        self.store, self.clock, self.read = store, clock, read
        self.admitted_at, self.task_facts = admitted_at, task_facts
        self.workspace, self.preparation_completed = workspace, preparation_completed
        self.roads, self.update_names = roads, update_names
        self.questions = questions
        self.update_reviewed = update_reviewed
        self.schedule = schedule
        self.tryout = tryout
        self.profile: Callable[[Goal], dict[str, Any]] = lambda _: {
            "status": "REFUSED",
            "failure_code": "activity.storage_unavailable",
        }

    def _journey(self, kind: GoalKind) -> GoalJourney:
        """The journey of a declaration's kind, bound to what it may read."""
        return journey_for(kind)(
            JourneyFacts(
                self.workspace,
                self.store,
                self.clock,
                self.task_facts,
                self._settles_data,
                self.preparation_completed,
                self.roads,
                self.tryout,
            )
        )

    # ------------------------------------------------------------------ attribution

    def workbench_session(self, provenance: RequestProvenance, goal_id: str | None) -> bool:
        """An automatic Workbench offer follows a session's own Goal binding."""
        session = self._session(provenance)
        if session is None:
            return False
        try:
            goal = self.store.named(session) if goal_id is not None else self.store.bound(session)
        except ValueError:
            return False
        return goal is not None and (goal_id is None or str(goal.goal_id) == goal_id)

    def own_session(self, provenance: RequestProvenance | None, goal_id: str) -> bool:
        """Whether a request comes from a session of a goal's own work: one bound to the goal, or
        one its record names. A request that gives no session is none of them: nothing says whose
        it is."""
        session = self._session(provenance)
        if provenance is None or session is None:
            return False
        named = sessions_of(self.store.attributed(UUID(goal_id)))
        own = {"vendor": session.vendor, "session_id": session.session_id}
        return own in named or self.workbench_session(provenance, goal_id)

    def attributed_goal(
        self,
        provenance: RequestProvenance | Goal | None,
        *,
        request: PortfolioResearchOperationRequest | None = None,
        issued_key: str | None = None,
    ) -> Goal | None:
        """Read the attributed Goal, keeping workspace Daily questions in their session."""
        if isinstance(provenance, Goal):
            return provenance
        if provenance is None:
            return None
        confirmation = request.person_confirmation if request is not None else None
        daily = (
            request is not None
            and request.operation == "COMMITTEE_DAILY_SET"
            and confirmation is not None
            and confirmation.question_code == CODED_ONLY["COMMITTEE_DAILY_SET"]
        )
        session = self._session(provenance) if daily or provenance.goal_id is None else None
        scope = (
            self._daily_question_scope(
                confirmation.question_id, session.session_id, issued_key=issued_key
            )
            if daily and confirmation is not None and session is not None
            else None
        )
        if scope == "":
            return None
        if scope:
            issued_for = self.store.head(UUID(scope))
            if issued_for is not None and (
                issued_for.state == "OPEN"
                or self._journey(issued_for.declaration.kind).keeps_daily_question(issued_for)
            ):
                return issued_for
        if provenance.goal_id is not None:
            head = self.store.head(UUID(str(provenance.goal_id)))
            if head is None:
                raise ValueError("goal.not_found")
            if head.state != "OPEN" and not (
                daily and self._journey(head.declaration.kind).keeps_daily_question(head)
            ):
                raise ValueError("goal.closed_open_a_follow_up")
            return head
        if session is None:
            return None
        return self.store.bound(session)

    def first_use(self) -> Goal | None:
        """The workspace's one first-use goal, if opened; its sentence and date reuse it."""
        return self.store.first_use()

    def first_use_list(self) -> str | None:
        """The list the workspace's first use starts on, where it names one."""
        first = self.first_use()
        return None if first is None else first.declaration.first_use_list

    def network_delegation(
        self, subject: Goal | RequestProvenance | None, caller: str
    ) -> str | None:
        """The attributed Goal's current preparation network authority, shared by both entries."""
        try:
            goal = self.attributed_goal(subject)
        except ValueError:
            return None
        return None if goal is None else self.delegation(goal, "NETWORK_ACCESS_SET", caller)

    def prepare(
        self,
        request: PortfolioResearchOperationRequest,
        caller: str,
        plan: Callable[..., dict[str, Any]],
    ) -> dict[str, Any]:
        """Plan within the first use's authority, cutoff and immutable-date recovery."""
        goal = self.first_use()
        try:
            answer = plan(
                network_delegation=self.network_delegation(REQUEST_PROVENANCE.get(), caller),
                recovery_task_id=request.recovery_task_id,
                **(
                    {"list_names": request.table_names}
                    if request.table_names
                    else self.preparation_scope(goal)
                ),
            )
        except ValueError as error:
            if str(error) not in _SOURCE_DATE_REFUSALS:
                raise
            answer = {
                "status": "REFUSED",
                "failure_code": public_failure(error, "workspace_preparation.refused"),
            }
        return self.preparation_recovery(answer, goal)

    def preparation_scope(self, goal: Goal | None = None) -> dict[str, Any]:
        """An open workspace first use caps preparation, independently of caller authority."""
        goal = goal or self.first_use()
        named = goal.declaration.target_date if goal and goal.state == "OPEN" else None
        dated = {} if named is None else target_sessions(named, self.clock())
        formation, cutoff = dated.get("formation_session"), dated.get("information_cutoff_at")
        return {
            "requested_formation_session": date.fromisoformat(str(formation))
            if formation
            else None,
            "requested_information_cutoff_at": datetime.fromisoformat(str(cutoff))
            if cutoff
            else None,
        }

    def preparation_recovery(
        self,
        answer: dict[str, Any],
        subject: Goal | RequestProvenance | None,
        code: str | None = None,
    ) -> dict[str, Any]:
        """Keep the original Goal, or explicitly choose a different date in a new workspace."""
        code = code or answer.get("failure_code") or answer.get("latest_failure_code")
        if code is None or code not in _SOURCE_DATE_REFUSALS:
            return answer
        subject = subject or self.first_use()
        try:
            subject = self.attributed_goal(subject)
        except ValueError:
            return answer
        if subject is None:
            return answer
        return self._journey(subject.declaration.kind).preparation_recovery(answer, subject, code)

    def delegation_ends(self, goal: Goal) -> datetime:
        """When a goal's delegation ends."""
        return self._journey(goal.declaration.kind).delegation_ends(goal)

    def delegated_steps(self, goal: Goal) -> frozenset[str]:
        """The steps the goal's sentence delegates to its agent now; none once it is over or past
        its hours."""
        return self._journey(goal.declaration.kind).delegated_steps(goal)

    def first_use_open(self, goal: Goal) -> bool:
        """Whether the goal still delegates the data decisions of its own preparation."""
        return "DATA_ISSUE_CONFIRM" in self.delegated_steps(goal)

    def covers_lead_step(self, request: PortfolioResearchOperationRequest) -> bool:
        """Whether the first use's yes covers a request nobody was asked to approve, read now.

        `LEAD_STEP_OPERATIONS` names each operation it can cover, and no other is. The first use
        is open and within its hours, the calling session is the one that holds it, and the
        request carries no person's answer. It joins that goal and opens none. A review it writes
        to is the first use's own: an answer's is read here, a road's where the road is found
        (`Roads.run`). Its lead reads the goal once it has ended too, whose words the command a
        person is then asked for repeats."""
        if request.operation not in LEAD_STEP_OPERATIONS:
            return False
        if request.operation == "GOAL_SHOW":
            session = self._session(REQUEST_PROVENANCE.get())
            named = None if session is None else self.store.named(session)
            return named is not None and is_first_use(named.declaration.kind)
        goal = self.first_use()
        if goal is None or not self._held_by_caller(goal) or not self.first_use_open(goal):
            return False
        if request.person_confirmation is not None or request.road_decision is not None:
            return False
        if request.operation == "GOAL_OPEN":
            return is_first_use((request.goal_declaration or {}).get("kind"))
        if request.operation == "AGENT_ANSWER_SUBMIT":
            if self.roads is None or request.bundle_directory is None:
                return False
            folder = str(request.bundle_directory)
            return self.own_review(self.roads().located("evidence-review", folder, self.workspace))
        return True

    def own_review(self, road: RoadState | None) -> bool:
        """Whether a review is the first use's own: the one its activation started, or one sent
        under its goal."""
        goal = self.first_use()
        if goal is None or road is None:
            return False
        started = first_use_review_road(self.store.first_use_attributed(goal.goal_id))
        return bool(road.road_id == started or road.requester.get("goal_id") == str(goal.goal_id))

    def held_file_way(self, task: TaskRecord) -> dict[str, Any]:
        """The way on of an activation another program's open file stopped: the open first use
        that holds it, sent again, admits it anew. Nothing for any other stop."""
        if (task.task_kind, task.failure_code) != (
            STRATEGY_ACTIVATION_TASK_KIND,
            "catalog.replace_blocked",
        ) or not (first := self.first_use_intent(task.task_id)):
            return {}
        return {"next_command": first["next_command"]}

    def first_use_intent(self, task_id: UUID | None = None) -> dict[str, object]:
        """The open first use as the workspace's intent, its own command sent again; empty when
        none is open, or when it neither started nor followed the Task named."""
        goal = self.first_use()
        return {} if goal is None else self._journey(goal.declaration.kind).intent(goal, task_id)

    def offer_first_use_recovery(
        self,
        answer: dict[str, object],
        *,
        goal: Goal | None = None,
        goal_id: str | None = None,
        task_id: str | UUID | None = None,
    ) -> None:
        """Offer the open first use where a Task or book run has no command of its own."""
        if any(
            answer.get(key)
            for key in ("next_command", "next_commands", "next_requests", "next_templates")
        ):
            return
        if isinstance(answer.get("task_id"), str) and outcome_of(answer) == "PENDING":
            return  # The client already offers its Task wait.
        unattributed = goal is None and goal_id is None
        task = task_id if task_id is not None else answer.get("task_id")
        if unattributed and task is None:
            return
        try:
            named = None if task is None else UUID(str(task))
            if goal is None:
                goal = self.first_use() if goal_id is None else self.store.head(UUID(goal_id))
            if goal is None or not (
                intent := self._journey(goal.declaration.kind).intent(goal, named)
            ):
                return
        except (OSError, RecursionError, ValueError):
            return
        answer["next_command"] = intent["next_command"]
        if unattributed:
            note = worded("local_client.workspace_first_use_resume")
            detail = answer.get("detail")
            answer["detail"] = f"{detail} {note}" if isinstance(detail, str) and detail else note

    def first_use_delegation(self, goal: Goal) -> dict[str, Any]:
        """A first use's or a trial's delegation: its authority and readable deadline."""
        return self._journey(goal.declaration.kind).delegation(goal)

    def delegation(self, goal: Goal, operation: str, caller: str) -> str | None:
        """The person's delegation one of the goal's requests acts under, if any (OP19)."""
        return self._journey(goal.declaration.kind).delegated(goal, operation, caller)

    def data_decisions(self, goal: Goal | None, caller: str) -> str | None:
        """The authority under which this caller decides data issues itself, if any.

        The issue list and the preview name it so that the agent confirms the case itself, under
        the goal, rather than asking the person for a grant.
        """
        return None if goal is None else self.delegation(goal, "DATA_ISSUE_CONFIRM", caller)

    @staticmethod
    def _data_index(
        entries: Sequence[Mapping[str, object]],
    ) -> dict[tuple[object, ...], list[Mapping[str, object]]]:
        index: dict[tuple[object, ...], list[Mapping[str, object]]] = {}
        for entry in entries:
            if entry.get("operation") == "DATA_ISSUE_CONFIRM":
                key = tuple(entry.get(k) for k in ("case_token", "option_id", "rule_hash"))
                index.setdefault(key, []).append(entry)
        return index

    def _data_rule_scope(
        self, task_id: UUID, goal_hash: str | None = None, goal_id: UUID | None = None
    ) -> tuple[Goal, tuple[dict[str, object], ...], str] | None:
        """The open Goal that owns this Task: its first use, else of those a dated book was run
        and resumed under, whose authority is the workspace's one policy, the earliest."""
        kind = (self.task_facts(task_id) or (None,))[0]
        goals = (
            [self.store.load(goal_hash)]
            if goal_hash
            else [self.store.head(g) for g in self.store.goal_ids()]
        )
        found = []
        for goal in goals:
            if (
                goal is None
                or goal.state != "OPEN"
                or (goal_id is not None and goal.goal_id != goal_id)
            ):
                continue
            entries = self.store.attributed(goal.goal_id)
            own = [e for e in entries if e.get("task_id") == str(task_id)]
            if own and self.first_use_open(goal):
                found.append((goal, entries, "first-use-goal"))
            elif kind in RULED_RUNS and any(e.get("operation") == RULED_RUNS[kind] for e in own):
                found.append((goal, entries, "workspace-rule-goal"))
        return min(found, key=lambda one: one[2] != "first-use-goal", default=None)

    def _ruled_alone(self, task_id: UUID) -> bool:
        """Whether the rule decides for this Task with no Goal: an update's, or a preparation of
        the person's own. A first use's is decided under its delegation alone, and not once that
        ends."""
        kind = (self.task_facts(task_id) or (None,))[0]
        if kind in RULED_RUNS or kind not in RULED_TASKS:
            return kind in RULED_RUNS
        first = self.first_use()
        return first is None or all(
            entry.get("task_id") != str(task_id)
            for entry in self.store.first_use_attributed(first.goal_id)
        )

    def _decided_for(self, task: str) -> list[dict[str, object]]:
        """Everything recorded for one Task, oldest first, under whichever goal ran it and in its
        own ledger: past its bound it stays past it, whoever takes it up next."""
        ledgers = (*self.store.goal_ids(), UUID(task))
        entries = [e for one in ledgers for e in self.store.attributed(one)]
        return sorted(
            (e for e in entries if e.get("task_id") == task),
            key=lambda entry: str(entry.get("recorded_at", "")),
        )

    def _rule_scope(self, task_id: UUID) -> _RuleScope | None:
        """Whose authority the rule decides this Task's data issues under: the one open Goal that
        owns it, else the person's daily schedule where it ran the Task, else the Task's own
        record."""
        task = str(task_id)
        if (owned := self._data_rule_scope(task_id)) is not None:
            goal, _entries, authority = owned

            @contextmanager
            def deciding() -> Iterator[dict[str, str] | None]:
                with self.store.deciding():  # a Goal is closed in such a unit too
                    head = self.store.head(goal.goal_id)
                    stands = head is not None and (
                        self.first_use_open(head)
                        if authority == "first-use-goal"
                        else head.state == "OPEN"
                    )
                    yield {"goal_hash": head.goal_hash} if head is not None and stands else None

            return _RuleScope(authority, goal.goal_id, partial(self._decided_for, task), deciding)
        schedule = self.schedule()
        package = None if schedule is None else schedule.ran(task_id)
        if package is None and not self._ruled_alone(task_id):
            return None
        return _RuleScope(
            RULE_TASK if package is None else SCHEDULE,
            task_id,
            partial(self._decided_for, task),
            partial(nullcontext, {})
            if schedule is None or package is None
            else partial(schedule.deciding, package),
        )

    def data_rule(self, task_id: UUID) -> Callable[..., Any] | None:
        """Keep each bounded rule choice in its authority's ledger: its open Goal's, or the
        Task's own where the person's schedule or no Goal ran it."""
        scope_owner = self._rule_scope(task_id)
        if scope_owner is None:
            return None
        authority, ledger = scope_owner.authority, scope_owner.ledger
        manifest = read_research_workspace_manifest(self.workspace)
        rule = manifest.data_decision_rule or DataDecisionRule()
        if rule.max_cases == 0 or rule.max_population_share == 0:
            return None
        delegation = f"{authority}:{ledger}"
        panel, market = PanelStateRepository(self.workspace), MarketDataRepository(self.workspace)
        recorded = set(self._data_index(self.store.attributed(ledger)))
        scope_evidence: Any = None
        scope: dict[str, Any] = {}
        settled: dict[Any, Held] = {}
        held: dict[Any, str] = {}

        def ruling(case: Any, evidence: Any) -> tuple[str, str]:
            nonlocal scope_evidence, scope, settled, held
            if evidence is not scope_evidence:
                cases = tuple(
                    map(
                        FeatureInputAgentCase.read_document,
                        panel.feature_input_case_documents(case.manifest_revision),
                    )
                )
                scope_evidence = evidence
                active = panel.active_listing_quarantines(
                    case.manifest_revision, include_profile_history=True
                )
                settled = held_decisions(
                    panel.feature_input_decisions(), rule.rule_hash, {q.listing_id for q in active}
                )
                held = {anomaly: one.option for anomaly, one in settled.items()}
                scope = rule.scope(
                    cases,
                    len({item.listing_id for item in evidence}),
                    scope_owner.bounds(),
                    held,
                    market.leaving_listings(case.manifest_revision),
                )
            return rule.ruling(case, evidence, scope, held)

        def holds(case: Any, evidence: Any) -> bool:
            """Whether the rule already settled this case, on the same anomaly, and stands by it."""
            with scope_owner.deciding() as current:
                stands = current is not None
            return stands and ruling(case, evidence)[1] == "HELD_BY_RULE"

        def decide(case: Any, evidence: Any, impact: Any, _budget: Any) -> Any:
            option, status = ruling(case, evidence)
            available = case.case_token in scope["case_tokens"]
            # Held before the day's own full check: named by the decision it holds, and its day.
            first = (
                next(
                    settled[item.listing_id, item.anomaly_signature_hash]
                    for item in case.evidence
                    if item.listing_id in case.listing_ids
                )
                if impact is None and status == "HELD_BY_RULE"
                else None
            )
            choice = (case.case_token, option, rule.rule_hash)
            with scope_owner.deciding() as current:
                if current is None:
                    return rule.submission(case, ESCALATE, str(ledger), authority=authority)
                if choice in recorded:
                    return rule.submission(case, option, str(ledger), authority=authority)
                self.store.attribute(
                    ledger,
                    {
                        "recorded_at": self.clock().isoformat(),
                        "operation": "DATA_ISSUE_CONFIRM",
                        "decided_by": "RULE",
                        "status": status,
                        "task_id": str(task_id),
                        "delegation": delegation,
                        **current,
                        "authority": authority,
                        "case_token": case.case_token,
                        "option_id": option,
                        "listing_ids": list(case.listing_ids),
                        "rule_hash": rule.rule_hash,
                        **{
                            k: scope[k]
                            for k in ("case_count", "affected_listing_count", "population_count")
                        },
                        "escalation_reason": None
                        if status != "ESCALATED"
                        else "CASE_CATALOG_UNAVAILABLE"
                        if not available
                        else "RULE_BOUND_EXCEEDED"
                        if scope["capped"]
                        else None,
                        **(
                            {
                                "held_from": {
                                    "case_token": first.case_token,
                                    "session": first.session,
                                }
                            }
                            if first
                            else {}
                        ),
                    },
                )
                recorded.add(choice)
            return rule.submission(case, option, str(ledger), authority=authority)

        own = {"task_id": str(task_id), "delegation": delegation, "authority": authority}

        def record(entry: dict[str, Any]) -> None:
            self.store.attribute(ledger, {"recorded_at": self.clock().isoformat(), **own, **entry})

        return attach_rule(
            decide,
            holds,
            rule,
            scope_owner.deciding,
            scope_owner.bounds,
            record,
            str(task_id),
        )

    def resume_decided(
        self,
        goal: Goal,
        request: PortfolioResearchOperationRequest,
        body: dict[str, object],
        send: Callable[[PortfolioResearchOperationRequest], dict[str, object]],
    ) -> dict[str, object]:
        """The last owed decision resumes the first use's own stopped preparation in the same act.

        The same Task continues at its stage under the goal's delegation: no plan,
        run or wait turn. Any other answer passes as it is.
        """
        requests = body.get("next_requests")
        if request.operation != "DATA_ISSUE_CONFIRM" or body.get("decisions_complete") is not True:
            return body
        key = self._journey(goal.declaration.kind).continuation_key(goal, requests)
        if key is None:
            return body
        assert isinstance(requests, dict)
        try:
            continued = send(PortfolioResearchOperationRequest(**requests[key]))
        except ValueError as error:
            code = public_failure(error, "workspace_preparation.refused")
            continued = {"failure_code": code, **refusal_words(code), **explain(code)}
        if not continued.get("task_id"):
            return {
                **body,
                "continuation_problem": {
                    k: v
                    for k, v in continued.items()
                    if k not in {"status", "outcome", "next_requests"}
                },
                "next_requests": continued.get("next_requests") or requests,
            }
        return {
            **body,
            "continued": continued,
            "task_id": continued["task_id"],
            "lifecycle": continued.get("lifecycle"),
            "next_action": "WAIT_FOR_TASK",
            "next_requests": {
                "issues": {"operation": "DATA_ISSUES"},
                "status": {"operation": "STATUS", "task_id": continued["task_id"]},
            },
        }

    @staticmethod
    def _recorded_data_actor(
        entry: Mapping[str, object], actor: DataRemediationActorSubmission, rule: str
    ) -> bool:
        """A saved choice names either its exact rule actor or its actual agent session."""
        if actor.actor_kind is ActorKind.HOST_FALLBACK:
            return is_blake3(rule) and (
                entry.get("decided_by"),
                entry.get("rule_hash"),
                actor.actor_id,
            ) == ("RULE", rule, rule_actor_id(rule))
        elif (
            entry.get("status") == "CONFIRMED_PENDING_REVALIDATION"
            and isinstance(vendor := entry.get("agent_vendor"), str)
            and isinstance(session := entry.get("agent_session"), str)
            and vendor
            and session
            and actor.actor_id == f"{vendor}:{session}"
        ):
            return True
        return False

    def _scheduled_choice(
        self, receipt: DataRemediationExecutionReceipt, rule: str, memo: dict[Any, Any]
    ) -> bool:
        """Verify a scheduled day's choice in its own ledger: the rule's exact entry, under a
        setting that was then the person's yes for the strategy the schedule ran."""
        proposal, schedule = receipt.submission.proposal, self.schedule()
        rationale = proposal.rationale.partition("; rule:")[0]
        try:
            task_id = UUID(rationale.partition(":")[2])
            if schedule is None:
                return False
            if SCHEDULE not in memo:
                memo[SCHEDULE] = schedule.approvals()
            if task_id not in memo:
                entries = self.store.attributed(task_id)
                memo[task_id] = self.store.scheduled(entries), self._data_index(entries)
            package, index = memo[task_id]
            for entry in index.get((proposal.case_token, proposal.option_id, rule), ()):
                packages, approved_at = memo[SCHEDULE].get(entry.get("settings_hash"), ((), None))
                if (
                    (entry.get("delegation"), entry.get("authority")) == (rationale, SCHEDULE)
                    and package in packages
                    and approved_at <= datetime.fromisoformat(str(entry["recorded_at"]))
                    and self._recorded_data_actor(entry, receipt.actor_submission, rule)
                ):
                    return True
        except (KeyError, OSError, TypeError, ValueError):
            return False
        return False

    def recorded_data_confirmation(
        self, receipt: DataRemediationExecutionReceipt, authority: dict[Any, Any] | None = None
    ) -> bool:
        """Verify original rule or delegated authority for this exact retained decision."""
        actor = receipt.actor_submission
        rationale, _, rule = receipt.submission.proposal.rationale.partition("; rule:")
        name = rationale.partition(":")[0]
        memo: dict[Any, Any] = authority if authority is not None else {}
        if rationale.startswith(f"{SCHEDULE}:"):
            return actor.actor_kind is ActorKind.HOST_FALLBACK and self._scheduled_choice(
                receipt, rule, memo
            )
        if not all(
            (
                actor.actor_kind in {ActorKind.EXTERNAL_AUTOMATION, ActorKind.HOST_FALLBACK},
                name in {"first-use-goal", "workspace-rule-goal", RULE_TASK, AGENT_CHOICE},
            )
        ):
            return False
        if name == RULE_TASK:
            return self._recorded_by_its_task(receipt, rationale, rule)
        workspace_rule, first_use = name == "workspace-rule-goal", name == "first-use-goal"
        if workspace_rule and actor.actor_kind is not ActorKind.HOST_FALLBACK:
            return False
        try:
            goal_id = UUID(rationale.split(":", 1)[1])
            if goal_id not in memo:
                head = self.store.head(goal_id)
                memo[goal_id] = (
                    head,
                    self._data_index(self.store.attributed(goal_id)) if head else {},
                )
            goal, index = memo[goal_id]
            if goal is None:
                return False
            if not all(
                (
                    not first_use
                    or "DATA_ISSUE_CONFIRM" in journey_for(goal.declaration.kind).steps,
                    rationale == f"{name}:{goal.goal_id}",
                )
            ):
                return False
            key = (
                receipt.submission.proposal.case_token,
                receipt.submission.proposal.option_id,
                rule if actor.actor_kind is ActorKind.HOST_FALLBACK else None,
            )
            for entry in index.get(key, ()):
                # The index already binds operation, case, option and rule.
                if entry.get("delegation") != rationale:
                    continue
                if workspace_rule:
                    scoped = self._data_rule_scope(
                        UUID(str(entry["task_id"])), str(entry["goal_hash"]), goal_id
                    )
                    if not all(
                        (scoped is not None, entry.get("authority") == "workspace-rule-goal")
                    ):
                        continue
                recorded_at = entry.get("recorded_at")
                if not isinstance(recorded_at, str):
                    continue
                stamped = datetime.fromisoformat(recorded_at)
                if not all(
                    (
                        goal.intent_registered_at <= stamped,
                        not first_use or stamped < self.delegation_ends(goal),
                    )
                ):
                    continue
                if self._recorded_data_actor(entry, actor, rule):
                    return True
        except (KeyError, OSError, TypeError, ValueError):
            return False
        return False

    def _recorded_by_its_task(
        self, receipt: DataRemediationExecutionReceipt, rationale: str, rule: str
    ) -> bool:
        """Whether a Task no Goal owned recorded this exact choice of the workspace's rule."""
        actor, proposal = receipt.actor_submission, receipt.submission.proposal
        if actor.actor_kind is not ActorKind.HOST_FALLBACK:
            return False
        try:
            task_id = UUID(rationale.partition(":")[2])
            if (self.task_facts(task_id) or (None,))[0] not in RULED_TASKS:
                return False
            kept = self._data_index(self.store.attributed(task_id))
        except (KeyError, OSError, TypeError, ValueError):
            return False
        return any(
            entry.get("delegation") == rationale and self._recorded_data_actor(entry, actor, rule)
            for entry in kept.get((proposal.case_token, proposal.option_id, rule), ())
        )

    def _settles_data(self, goal: Goal) -> bool:
        """Whether the calling session settles, under this goal it holds, the case the
        workspace's data stopped on: not one another goal's run stopped on."""
        return self._held_by_caller(goal) and self._stopped_run_goal() in {None, goal.goal_id}

    def _held_by_caller(self, goal: Goal) -> bool:
        """Whether the calling session holds this goal: it opened or took it. Naming a goal is no
        such hold."""
        session = self._session(REQUEST_PROVENANCE.get())
        held = None if session is None else self.store.bound(session)
        return held is not None and held.goal_id == goal.goal_id

    def _stopped_run_goal(self) -> UUID | None:
        """The goal whose run stopped last on the workspace's data; None where no goal's did.

        A run is its goal's while the goal is open. The first use's preparation stays the first
        use's after it ends: nobody else decides it (OP19).
        """
        first = self.first_use()
        stopped = []
        for goal_id in self.store.goal_ids():
            if first is not None and goal_id == first.goal_id:
                entries = self.store.first_use_attributed(goal_id)
            elif (head := self.store.head(goal_id)) is not None and head.state == "OPEN":
                entries = self.store.attributed(goal_id)
            else:
                continue
            for entry in entries:
                task, sent_by = entry.get("task_id"), entry.get("operation")
                if not task or sent_by not in _RUN_BY.values():
                    continue
                facts = self.task_facts(UUID(str(task)))
                if (
                    facts is not None
                    and sent_by == _RUN_BY.get(facts[0])
                    and facts[1] in {"BLOCKED", "DEFERRED", "REVIEW_PENDING"}
                    and facts[3] is None
                    and str(facts[6] or "").startswith(("data.", "feature_input."))
                ):
                    stopped.append((facts[2], str(entry.get("recorded_at")), goal_id))
        if not stopped:
            return None
        last = max(at for at, _, _ in stopped)
        # Another goal may send a stopped run again: it is the goal's that sent it first.
        return min((sent, goal_id) for at, sent, goal_id in stopped if at == last)[1]

    def data_run(self) -> tuple[str, bool] | None:
        """The goal whose run stopped last on the workspace's data, and whether an agent may still
        settle its cases: a first use's or a trial's, only while its delegation stands."""
        if (goal_id := self._stopped_run_goal()) is None:
            return None
        goal = self.store.head(goal_id)
        if goal is None or not (journey := self._journey(goal.declaration.kind)).steps:
            return str(goal_id), True
        return str(goal_id), "DATA_ISSUE_CONFIRM" in journey.delegated_steps(goal)

    def network_left_open(self, goal: Goal) -> bool:
        """Whether a goal that has ended left open the network its delegation opened.

        Args:
            goal: The workspace's first-use or trial goal.

        Returns:
            True when its delegation's last network step opened it and the goal is over.
        """
        return self._journey(goal.declaration.kind).left_network_open(goal)

    def identify_relay(
        self,
        request: PortfolioResearchOperationRequest,
        caller: str,
        provenance: RequestProvenance | None,
        asks: Callable[[str, str], bool],
    ) -> tuple[PortfolioResearchOperationRequest, str | None]:
        """Fill an omitted code from the question issued to the calling session."""
        confirmation = request.person_confirmation
        if (
            caller == "HUMAN"
            or confirmation is None
            or confirmation.question_id is None
            or confirmation.question_code is not None
        ):
            return request, None
        session = self._session(provenance)
        if session is None:
            raise _relay_session_required()
        issued = self.store.decisions.issued_question(confirmation.question_id)
        if issued is not None:
            key, question = issued
            try:
                kind, code, _, asked_session, *_ = json.loads(key)
            except (TypeError, ValueError):
                kind, code, asked_session = None, None, None
            asker = self._asker(confirmation.question_id, session)
            if kind == "question" and isinstance(code, str) and asked_session == asker:
                typed = confirmation.shown or confirmation.question
                if request.operation == "DECISION_ANSWER":
                    # The request itself names the question it answers, whatever its code.
                    if str(request.decision_id) != confirmation.question_id:
                        raise ValueError("person_confirmation.beyond_its_question")
                    answered = {"question": typed or question["words"]}
                    return replace(
                        request, person_confirmation=confirmation.model_copy(update=answered)
                    ), key
                words, _ = relayed_question(request.operation, code, typed or question["words"])
                named = confirmation.model_copy(
                    update={"question_code": code, "question": words, "shown": typed}
                )
                return replace(request, person_confirmation=named), key

        codes = question_codes_for(request.operation)
        failure = (
            AnalystOfferChanged.code
            if request.operation == "ANALYST_READS_SET"
            else "person_confirmation.question_not_issued"
        )
        if not codes:
            raise RelayRefusal(failure)
        attributed = request
        if request.operation == "COMMITTEE_DAILY_SET":
            attributed = replace(
                request,
                person_confirmation=confirmation.model_copy(update={"question_code": codes[0]}),
            )
        goal = self.attributed_goal(provenance, request=attributed, issued_key="")
        if request.operation != "COMMITTEE_DAILY_SET":
            bound = self.store.bound(session)
            if goal is None or bound is None or bound.goal_id != goal.goal_id:
                raise _relay_session_required(missing_goal=True)
        scope = str(goal.goal_id) if goal is not None else ""
        document = {field.name: getattr(request, field.name) for field in fields(request)}
        recovery = self._question_id_refusal(
            document,
            confirmation,
            tuple(question_key(code, scope, session.session_id) for code in codes),
            failure,
            asks,
        )
        raise recovery if recovery is not None else RelayRefusal(failure)

    def relayed(
        self,
        request: PortfolioResearchOperationRequest,
        caller: str,
        goal: Goal | None,
        provenance: RequestProvenance | None,
        asks: Callable[[str, str], bool] | None = None,
    ) -> dict[str, object] | None:
        """The person's yes an agent's request relays, held for it before it runs.

        It answers only its bound decision, from the session whose goal the request works for,
        once: the same words to the same question are refused while held or used, naming the
        nonce for the person's next yes. The Host's clock dates it; `release_relay` gives back
        one whose decision was refused.
        """
        confirmation = request.person_confirmation
        if confirmation is None or caller == "HUMAN":
            return None
        session = self._session(provenance)
        if session is None:
            raise _relay_session_required()
        workspace_daily = (
            request.operation == "COMMITTEE_DAILY_SET"
            and confirmation.question_code == CODED_ONLY["COMMITTEE_DAILY_SET"]
            and (goal is None or self._journey(goal.declaration.kind).keeps_daily_question(goal))
        )
        if not workspace_daily:
            held = self.store.bound(session)
            if (
                request.operation == "GOAL_NOTE"
                and (request.goal_statement or {}).get("kind") == "PM_RESPONSE"
            ):
                goal = (
                    self._selected(request)
                    if request.goal_id or request.goal_hash
                    else self.attributed_goal(provenance)
                )
            if goal is None or held is None or held.goal_id != goal.goal_id:
                raise _relay_session_required(missing_goal=True)
        found = (
            self.store.decisions.asked(confirmation.question_id) if confirmation.question_id else []
        )
        named = found[0] if found else None
        can_answer_named = named is not None and self.asked(named, provenance)
        if named is not None and named.request.get("road") == "page" and can_answer_named:
            from .person_answers import stands  # lazy: only after the person's own click

            raise RelayRefusal(
                "person_confirmation.question_answered", recovery={"detail": stands(named)}
            )
        if named is not None and named.goal and can_answer_named:
            from .person_answers import goal_still_asks  # lazy: only for a Goal's own question

            origin = goal
            if origin is None or str(origin.goal_id) != named.goal:
                origin = self.store.head(UUID(named.goal))
            if not goal_still_asks(named, origin):
                raise RelayRefusal("person_confirmation.question_not_issued")
        document = {field.name: getattr(request, field.name) for field in fields(request)}
        decision = relayed_decision(document, confirmation)
        road_binding: dict[str, object] = {}
        issued: Mapping[str, Any] | None = None
        if confirmation.question_code == ANALYST_READS_QUESTION:
            assert goal is not None
            asker = self._asker(confirmation.question_id, session)
            parts = (ANALYST_READS_QUESTION, str(goal.goal_id), asker)

            def fits(question: Mapping[str, Any]) -> bool:
                # Its id names the question, whatever language the agent asked it in; without
                # one, only its own words do.
                return (
                    (
                        confirmation.question_id is not None
                        or confirmation.question in (question["words"], question["words_zh"])
                    )
                    and request.analyst_reads_bundles == question.get("analyst_reads_bundles")
                    and request.analyst_reads_mode in question["choices"]
                )

            opening_key = question_key(*parts, road=FIRST_USE_ANALYST_SCOPE)
            question_id = confirmation.question_id
            question: dict[str, Any] | None = None
            if question_id is None:
                opening = self.store.decisions.pending_question(opening_key, request.operation)
                if opening is not None and fits(opening[1]):
                    question = opening[1]
                    road_binding["question_key"] = opening_key
                else:
                    # Keep the older unnamed road relay only when one live offer fits it.
                    # A standalone offer also counts toward ambiguity, but needs its own ID.
                    def live(qid: str, asked: dict[str, Any]) -> bool:
                        if road := asked.get("road_id"):
                            return asks is not None and asks(str(road), qid)
                        return bool(asked.get("analyst_review"))

                    pending = self.store.decisions.pending_review_questions
                    fitting = pending(
                        question_key(*parts),
                        "ANALYST_READS",
                        live,
                        bundles=request.analyst_reads_bundles,
                        words=confirmation.question,
                    )
                    asked = fitting or pending(question_key(*parts), "ANALYST_READS", live)
                    if len(asked) > 1:
                        raise AnalystOfferChanged()
                    if asked:
                        question_id, question = asked[0]
                        if not question.get("road_id"):
                            raise AnalystOfferChanged(question, question_id)
            if question_id is not None:
                selected = self.store.decisions.question_by_id(
                    question_id, "ANALYST_READS", settled=False
                )
                if selected is None:
                    recovery = self._question_id_refusal(
                        document,
                        confirmation,
                        (question_key(*parts),),
                        AnalystOfferChanged.code,
                        asks,
                    )
                    raise recovery if recovery is not None else AnalystOfferChanged()
                queued_key, question = selected
                road = question.get("road_id")
                scope = analyst_question_scope(question)
                issued_here = (
                    can_answer_named
                    and named is not None
                    and named.code == ANALYST_READS_QUESTION
                    and named.issued_key == queued_key
                )
                if not issued_here and queued_key != question_key(*parts, road=scope):
                    raise AnalystOfferChanged()
                road_binding = {"question_key": queued_key, "question_id": question_id}
                if road:
                    road_binding["road_id"] = road
            if question is None:
                raise AnalystOfferChanged()
            if not fits(question):
                raise AnalystOfferChanged(question, question_id)
            issued = question
            if question.get("first_use_analyst_question"):
                issued_for = named.goal if named is not None else str(goal.goal_id)
                question = {**question, "analyst_review": f"first-use:{issued_for}"}
            if question.get("analyst_review"):
                road_binding["analyst_question"] = question
        claim = None
        if confirmation.question_code is not None and confirmation.question_code != (
            ANALYST_READS_QUESTION
        ):
            code = confirmation.question_code
            held_by = (
                named.session if named is not None and can_answer_named else session.session_id
            )
            if named is not None and named.code == code and can_answer_named:
                keys = frozenset({named.issued_key})
            elif goal is not None and goal.state == "COMPLETE":
                keys = frozenset({question_key(code, str(goal.goal_id), held_by)})
            elif goal is not None:
                keys = frozenset(
                    question_key(code, asked_for, held_by) for asked_for in (str(goal.goal_id), "")
                )
            else:
                keys = frozenset({question_key(code, "", held_by)})
            claim = self._issued_question(
                request,
                confirmation,
                named,
                keys,
                decision,
                choice=relayed_choice(request),
                at=self.clock().isoformat(),
            )
            road_binding = {"question_id": claim.question_id}
        elif request.network_enabled and confirmation.question == DAILY_NETWORK_ASK:
            # Its yes is several requests, and only the issued question says which are still owed:
            # every command that carries its words names its id.
            raise ValueError("person_confirmation.question_id_required")
        if confirmation.nonce is not None:
            earlier = self.store.relay_nonce(confirmation.nonce)
            if earlier is None or earlier.get("decision_hash") != decision:
                raise ValueError("person_confirmation.repeat_unknown")
        binding = [decision, confirmation.words, confirmation.question, confirmation.nonce]
        if bound_id := road_binding.get("question_id") or road_binding.get("question_key"):
            binding.append(str(bound_id))
        key = canonical_hash(binding)
        words, shown = confirmation.question, confirmation.shown
        if claim is not None:  # in the words it was issued, which an earlier release may have put
            put = self.store.decisions.issued_question(claim.question_id)
            issued = put[1] if put else person_question(str(confirmation.question_code))
        if issued is not None and (claim is not None or confirmation.question_id is not None):
            # A coded question's record holds its registered words, and beside them the words
            # the relay says were shown, however it was sent.
            if words not in (issued["words"], issued["words_zh"]):
                shown = shown or words
            words = str(issued["words"])
        record: dict[str, object] = {
            "question": words,
            **({"shown": shown} if shown and shown != words else {}),
            "words": confirmation.words,
            "decision_hash": decision,
            "repeat_of": confirmation.nonce,
            "relayed_at": self.clock().isoformat(),
            "agent_vendor": session.vendor,
            "agent_session": session.session_id,
            "nonce": token_hex(16),
        }
        try:
            used = self.store.reserve_relay(
                key, record, operation=request.operation, question=claim
            )
        except ValueError as error:
            if claim is not None and str(error) == "person_confirmation.question_not_issued":
                scope = str(goal.goal_id) if goal is not None else ""
                recovery = self._question_id_refusal(
                    document,
                    confirmation,
                    (question_key(str(confirmation.question_code), scope, session.session_id),),
                    str(error),
                )
                if recovery is not None:
                    raise recovery from error
            raise
        if used is not None:
            raise ValueError(f"person_confirmation.already_used:{used['nonce']}")
        return {**record, "key": key, **road_binding}

    def answered_alike(
        self,
        request: PortfolioResearchOperationRequest,
        provenance: RequestProvenance | None,
    ) -> bool:
        """Whether the question this relay names has this same answer already, relayed or pressed
        in its own session or on the page, whatever words this relay carries."""
        said = request.person_confirmation
        if said is None or said.question_id is None:
            return False
        found = next(iter(self.store.decisions.asked(said.question_id)), None)
        if found is None or found.open or not self.asked(found, provenance):
            return False
        if found.code == ANALYST_READS_QUESTION:
            given = found.request.get("choice"), found.request.get("analyst_reads_bundles")
            return given == (request.analyst_reads_mode, request.analyst_reads_bundles)
        if found.request.get("road") != "page":
            return said.decision_hash in found.request.get("used", ())
        clicked = page_answers(found.code, found.request).get(str(found.request["choice"]), ())
        approved = found.request["choice"] == "approve"
        sent = [*clicked, *(yes_requests(found.code, found.request) if approved else ())]
        return said.decision_hash in {decision_hash(each) for each in sent}

    def _question_id_refusal(
        self,
        document: Mapping[str, Any],
        confirmation: PersonConfirmation,
        keys: tuple[str, ...],
        code: str,
        asks: Callable[[str, str], bool] | None = None,
    ) -> RelayRefusal | None:
        """Offer the same relay only when its displayed words identify one open question."""
        assert confirmation.question_id is not None
        analyst_key = next(
            (key for key in keys if json.loads(key)[1] == ANALYST_READS_QUESTION), None
        )
        pending = self.store.decisions.open_questions_for_unknown_id(
            confirmation.question_id, keys, document["operation"], scoped_key=analyst_key
        )
        if pending is None:
            return None
        if analyst_key is not None:
            pending = [
                (qid, question)
                for qid, question in pending
                if (road := question.get("road_id")) is None
                or (asks is not None and asks(str(road), qid))
            ]
        if not pending:
            return RelayRefusal(
                code,
                recovery={"detail": worded("person_confirmation.no_open_questions")},
            )

        request = validate_request_document(
            {name: value for name, value in document.items() if value is not None}
        ).model_dump(mode="json", exclude_none=True)
        asked = confirmation.shown
        if confirmation.question_code in (None, ANALYST_READS_QUESTION):
            asked = asked or confirmation.question
        matching = [
            qid
            for qid, question in pending
            if asked is not None and asked in (question["words"], question["words_zh"])
        ]
        if len(matching) == 1:
            (qid,) = matching
            retry = {**request["person_confirmation"], "question_id": qid}
            wording = worded("person_confirmation.retry_question_id")
            assert wording is not None
            return RelayRefusal(
                code,
                recovery={
                    "detail": wording.format(question_id=qid),
                    "next_requests": {"relay": {**request, "person_confirmation": retry}},
                },
            )

        relays: dict[str, Any] = {}
        for qid, question in pending:
            if question["code"] == ANALYST_READS_QUESTION:
                relay = AnalystOfferChanged(question, qid).relay
                if relay is not None:
                    relays[qid] = {**request, **relay}
            else:
                relays[qid] = {
                    **request,
                    "person_confirmation": {
                        "question": question["words"],
                        "question_code": question["code"],
                        "question_id": qid,
                        "words": None,
                    },
                }
        return RelayRefusal(
            code,
            recovery={
                "detail": worded("person_confirmation.choose_open_question"),
                "next_requests": relays,
            },
        )

    def ask_daily(self, question: Mapping[str, object], session: str) -> str:
        """Offer the unanswered first-use question or issue the workspace's next Daily question."""
        code = CODED_ONLY["COMMITTEE_DAILY_SET"]
        decisions = self.store.decisions
        first = self.first_use()
        if first is not None and first.state in {"OPEN", "COMPLETE"}:
            pending = decisions.pending_question(
                question_key(code, str(first.goal_id), session), "GOAL_OPEN"
            )
            if pending is not None:
                return pending[0]
        asked = decisions.ask_again(
            "COMMITTEE_DAILY_ASK", question, key=question_key(code, "", session)
        )
        return str(asked.id)

    def _daily_question_scope(
        self, question_id: str | None, session: str, *, issued_key: str | None = None
    ) -> str | None:
        """The scope of an issued Daily question, empty for a workspace question."""
        if question_id is None:
            return None
        if issued_key is None:
            issued = self.store.decisions.issued_question(question_id)
            issued_key = issued[0] if issued is not None else None
        try:
            kind, asked_code, goal_id, asked_session = json.loads(issued_key or "[]")
            if (kind, asked_code, asked_session) == (
                "question",
                CODED_ONLY["COMMITTEE_DAILY_SET"],
                session,
            ):
                return "" if goal_id == "" else str(UUID(goal_id))
        except (TypeError, ValueError):  # unissued or on a road
            pass
        return None

    def _issued_question(
        self,
        request: PortfolioResearchOperationRequest,
        confirmation: PersonConfirmation,
        named: AskedQuestion | None,
        keys: frozenset[str],
        decision: str,
        **kept: Any,
    ) -> AnsweredQuestion:
        """The claim a coded answer makes on the exact question the Host issued under its code for
        this session, in its goal or outside any goal (`keys`), which the relay names by id;
        `reserve_relay` admits it only
        while that question is open, or, for an answer the Host offers as several requests
        (`one_answer_requests`), once for each other request of the answer that settled it. What
        it offers is what the issued question's own words asked, whatever a later release asks.
        `kept` is what the question keeps of the answer: its choice and its time.

        Raises:
            ValueError: `person_confirmation.question_id_required`: the relay names no question;
                `.beyond_its_question`: the issued question did not ask this; or
                `.network_comes_last`: its other requests are not all recorded.
        """
        if confirmation.question_id is None:
            raise ValueError("person_confirmation.question_id_required")
        code = str(confirmation.question_code)
        # The write still checks this exact issued key, in the same transaction as settlement.
        asked = named if named is not None and named.issued_key in keys else None
        if (
            code in OWN_REQUEST
            and asked is not None
            and not any(
                all(getattr(request, name) == value for name, value in each.items())
                for requests in page_answers(code, asked.request).values()
                for each in requests
            )
        ):  # its yes is only the very request it offers, never one about another thing
            raise ValueError("person_confirmation.beyond_its_question")
        offered = one_answer_requests(code, asked.request) if asked is not None else frozenset()
        if asked is not None and offered and decision not in offered:
            if request.operation == "ANALYST_READS_SET":
                raise ValueError("person_confirmation.beyond_its_question")
            offered = frozenset()  # a no is one request
        if asked is not None and offered and request.network_enabled:
            from .person_answers import parts_owed  # lazy: only the daily yes is several

            if parts_owed(self.workspace, asked):
                raise ValueError("person_confirmation.network_comes_last")
        return AnsweredQuestion(confirmation.question_id, decision, keys, offered, **kept)

    def attribute(
        self,
        goal: Goal,
        request: PortfolioResearchOperationRequest,
        body: Mapping[str, Any],
        provenance: RequestProvenance | None,
        delegation: str | None = None,
        relayed: Mapping[str, object] | None = None,
    ) -> int:
        """Record one request the goal's work made, and the Task it started, if any; its place in
        the goal's record.

                A step the person delegated is recorded as theirs, by the delegation that carried it
        , and one they confirmed by the yes the agent relayed, whole; a network step
                records what it set.
        """
        receipt = body.get("receipt")
        task = (
            body.get("task_id")
            or body.get("publication_task_id")
            or (receipt.get("task_id") if isinstance(receipt, Mapping) else None)
        )
        bundle = body.get("bundle_reference")
        if (
            bundle is None
            and request.operation == "AGENT_ANSWER_SUBMIT"
            and request.bundle_directory
        ):
            # An Analyst's or CRO's answer names its bundle by directory; the record is its slot.
            bundle = bundle_slot(bundle_directory_key(request.bundle_directory))
        return self.store.attribute(
            goal.goal_id,
            {
                "recorded_at": self.clock().isoformat(),
                "operation": request.operation,
                "status": str(body.get("status", "")),
                "task_id": str(task) if task else None,
                **{
                    key: value
                    for key, value in (
                        (
                            "plan_hash",
                            body.get("plan_hash")
                            if request.operation == "EXPERIMENT_PLAN"
                            else None,
                        ),
                        ("review_publication_hash", body.get("review_publication_hash")),
                        ("case_token", request.data_issue_case_token),
                        ("option_id", request.data_issue_option_id),
                    )
                    if value is not None
                },
                **(
                    {"feature_trial_id": str(body["feature_trial_id"])}
                    if body.get("feature_trial_id")
                    else {}
                ),
                **(
                    {"bundle_reference": str(bundle)}
                    if bundle
                    and request.operation in {"AGENT_BUNDLE_PREPARE", "AGENT_ANSWER_SUBMIT"}
                    else {}
                ),
                **(
                    {"agent_role": str(body["agent_role"])}
                    if request.operation == "AGENT_BUNDLE_PREPARE" and body.get("agent_role")
                    else {}
                ),
                "agent_vendor": provenance.vendor if provenance else None,
                "agent_session": provenance.session if provenance else None,
                **({"delegation": delegation} if delegation else {}),
                **({"relayed": dict(relayed)} if relayed else {}),
                **(
                    {"network_enabled": request.network_enabled}
                    if request.operation == "NETWORK_ACCESS_SET"
                    else {}
                ),
            },
        )

    def decision_attribution(self) -> dict[tuple[str, str], set[str]]:
        """Exact retained request selectors and the Goals they counted toward.

        Legacy absent selectors stay unknown; reading adds no attribution.
        """
        indexed: dict[tuple[str, str], set[str]] = {}
        for goal_id in self.store.goal_ids():
            for entry in self.store.attributed(goal_id):
                if "operation" not in entry:
                    continue
                for key in ("task_id", "plan_hash", "review_publication_hash", "case_token"):
                    value = entry.get(key)
                    if value is not None:
                        if not isinstance(value, str) or not value:
                            raise ValueError("goal.attribution_invalid")
                        indexed.setdefault((key, value), set()).add(str(goal_id))
        return indexed

    def accepted_answer_context(
        self,
        *,
        bundle_reference: str,
        answer_reference: str,
        session: GoalSession,
        first_submission: bool,
        provenance: RequestProvenance | None,
    ) -> GoalAcceptedAnswerContext:
        """Keep the first accepted receipt's Goal before optional filing.

        An older answer without this metadata records no Goal, rather than borrowing present
        work. The existing write-once event receipt holds this context.
        """
        key = canonical_hash(
            ["PRODUCT_ACCEPTED_ANSWER", bundle_reference, answer_reference, session.model_dump()]
        )

        def decide() -> GoalAcceptedAnswerContext:
            if not first_submission:
                return GoalAcceptedAnswerContext(goal_id=None)
            goal = self.attributed_goal(provenance)
            return GoalAcceptedAnswerContext(goal_id=None if goal is None else goal.goal_id)

        return self.store.accepted_answer_context(key, decide)

    def file_event(
        self,
        document: ExternalActivityEventDocument,
        provenance: RequestProvenance | None,
        *,
        accepted_receipt: GoalAcceptedAnswerReceipt | None = None,
    ) -> tuple[ExternalActivityEventDocument, Goal | None, GoalSession | None]:
        """The event with the goal its session holds, looked up once at its first receipt.

        The session is the one the event declares (a native Team's), else the request's own; a
        goal the request names must be open. The Host's goal replaces any the producer wrote.
        """
        subject = dict(document.subject)
        subject.pop("goal_id", None)
        session = self._event_session(subject, provenance)
        # Only the accepted scientific owner passes a receipt; it must name this very event.
        if accepted_receipt is not None and (
            document.event_kind != MESSAGE_EVENT
            or subject.get("input_channel") != "PRODUCT_ACCEPTED_ANSWER"
            or subject.get("message_kind") != "answer"
            or session != accepted_receipt.session
            or subject.get("reference") != str(accepted_receipt.task_id)
            or subject.get("bundle_reference") != accepted_receipt.bundle_reference
            or subject.get("answer_reference") != accepted_receipt.answer_reference
            or subject.get("bundle_role") != accepted_receipt.bundle_role
        ):
            raise ValueError("goal.event_not_filed")

        def decide() -> UUID | None:
            if accepted_receipt is not None:
                return accepted_receipt.goal_id
            if provenance is not None and provenance.goal_id is not None:
                named = self.attributed_goal(RequestProvenance(goal_id=provenance.goal_id))
                return None if named is None else named.goal_id
            held = None if session is None else self.store.bound(session)
            return None if held is None else held.goal_id

        key = canonical_hash(
            [document.producer_id, document.producer_session, document.producer_sequence]
        )
        goal_id = self.store.event_goal(key, decide)
        if accepted_receipt is not None and goal_id != accepted_receipt.goal_id:
            raise ValueError("goal.event_not_filed")
        goal = None if goal_id is None else self.store.head(goal_id)
        if goal is not None:
            subject["goal_id"] = str(goal.goal_id)
        return document.model_copy(update={"subject": subject}), goal, session

    def record_event(
        self,
        goal: Goal,
        document: ExternalActivityEventDocument,
        observation_id: str,
        session: GoalSession | None,
    ) -> dict[str, Any]:
        """Keep one admitted Team event in the goal's record, as the Host filed it."""
        subject = document.subject
        entry: dict[str, Any] = {
            "recorded_at": self.clock().isoformat(),
            "event_kind": document.event_kind,
            "occurred_at": document.occurred_at.isoformat(),
            "observation_id": observation_id,
            "agent_vendor": session.vendor if session else None,
            "agent_session": session.session_id if session else None,
            "goal_hash": goal.goal_hash,
            "producer_id": document.producer_id,
            "producer_session": document.producer_session,
            "producer_sequence": document.producer_sequence,
            **{name: subject.get(key) for name, key in _EVENT_FIELDS},
            "summary": document.retained_summary()[0],
        }
        if document.event_kind == USAGE_EVENT:  # a reading keeps its counts (AU)
            entry.update({name: subject[name] for name in _USAGE_FIELDS if name in subject})
            entry.update(_usage_metadata(entry))
        self.store.attribute(goal.goal_id, entry)
        return {"goal_id": str(goal.goal_id)}

    def _event_session(
        self, subject: Mapping[str, str], provenance: RequestProvenance | None
    ) -> GoalSession | None:
        vendor, session_id = subject.get("native_host"), subject.get("native_session_id")
        if vendor is None or session_id is None:
            return self._session(provenance)
        try:
            session: GoalSession = GoalSession.model_validate(
                {"vendor": vendor, "session_id": session_id}
            )
        except ValidationError:
            return None
        return session

    def _asker(self, question_id: str | None, session: GoalSession) -> str:
        """The Session a question was issued to, where the one that relays its answer has since
        opened or taken the goal it was asked in; else the relaying one itself."""
        found = [] if question_id is None else self.store.decisions.asked(question_id)
        if found and found[0].goal and self._holds(session, found[0].goal):
            return str(found[0].session)
        return str(session.session_id)

    def _holds(self, session: GoalSession, goal_id: str) -> bool:
        held = self.store.bound(session)
        return held is not None and str(held.goal_id) == goal_id

    def asked(self, question: AskedQuestion, provenance: RequestProvenance | None) -> bool:
        """Whether the request comes from a Session that may ask the person this: one that holds
        the open goal it was asked in, or the one it was issued to, its vendor and id together. A
        question kept without its vendor is its goal's own Session's; where neither tells whose it
        is, it is nobody's."""
        session = self._session(provenance)
        if session is None:
            return False
        if question.goal and self._holds(session, question.goal):
            return True
        if session.session_id != question.session:
            return False
        if question.vendor is not None:
            return bool(session.vendor == question.vendor)
        goal = self.store.head(UUID(question.goal)) if question.goal else None
        if goal is None:
            return False
        return goal.completion is not None and session in goal.completion.sessions

    @staticmethod
    def _session(provenance: RequestProvenance | None) -> GoalSession | None:
        if provenance is None or provenance.vendor is None or provenance.session is None:
            return None
        session: GoalSession = GoalSession.model_validate(
            {"vendor": provenance.vendor, "session_id": provenance.session}
        )
        return session

    def _require_step(self, name: str | None) -> None:
        """Refuse a next step that no finished work of this workspace left: the record would never
        show who took it up, and nobody could say so later."""
        if name is None:
            return
        ending, _, letter = name.partition("-")
        for goal_id in goal_history.ending_in(ending):
            head = self.store.head(UUID(goal_id))
            came = None if head is None else head.submission
            if came is not None and ord(letter) - ord("a") < len(came.follow_ups):
                return
        raise ValueError("goal.step_unknown")

    def _ending(self, goal: Goal, provenance: RequestProvenance | None) -> goal_history.Ending:
        """Who ended the goal: the program, and the model its own latest reading names."""
        session = self._session(provenance)
        if session is None:
            return goal_history.Ending()
        return goal_history.Ending(
            session.vendor, lead_model(self.store.attributed(goal.goal_id), session)
        )

    def session_model(self, provenance: RequestProvenance | None) -> str | None:
        """The model of a Session at work, by the latest reading filed under the goal it holds."""
        session, goal = self._session(provenance), self.attributed_goal(provenance)
        if session is None or goal is None:
            return None
        return lead_model(self.store.attributed(goal.goal_id), session)

    def record(
        self,
        goal: Goal,
        *,
        whole_conversation: bool = False,
        head: Goal | None = None,
        versions: list[int] | None = None,
        read: taking.RecordRead | None = None,
    ) -> dict[str, Any]:
        """The Host's facts; a waiter reads every message, never only the shown tail. Each
        Task's record version, and one for a successor that continued its stop, goes to
        ``versions`` from the same read its row shows, and the requests and the Tasks' facts
        they were made from to ``read``."""
        journey = self._journey(goal.declaration.kind)
        recorded = (
            self.store.first_use_attributed if journey.keeps_earlier_work else self.store.attributed
        )
        entries = joined_members(recorded(goal.goal_id))
        if read is not None:
            read.entries = entries
        requests = [e for e in entries if "operation" in e]
        messages = conversation_entries(entries)
        assignments = assignment_records(entries, head or goal)
        tasks: list[GoalTaskFact] = []
        work: dict[UUID, str] = {}
        for task_id in dict.fromkeys(str(e["task_id"]) for e in requests if e.get("task_id")):
            facts = self.task_facts(UUID(task_id))
            if facts is not None:
                if read is not None:
                    read.facts[task_id] = facts
                if isinstance(sealed := (*facts, None, None, None)[5], str):
                    work[UUID(task_id)] = sealed
                if versions is not None:
                    versions.append((*facts, None, 0)[4] + ((*facts, None)[3] is not None))
                tasks.append(
                    GoalTaskFact(
                        task_id=UUID(task_id),
                        kind=facts[0],
                        state=facts[1],
                        updated_at=facts[2],
                        continued_by=(*facts, None)[3],
                    )
                )
        tasks = superseded_in_goal(tasks, work)
        delegated = [
            {
                key: e[key]
                # A delegated data decision keeps its choice and who took it.
                for key in (
                    "recorded_at",
                    "operation",
                    "status",
                    "network_enabled",
                    "case_token",
                    "option_id",
                    "symbols",
                    "delegation",
                    "agent_session",
                )
                if key in e
            }
            for e in requests
            if e.get("delegation")
        ]
        return {
            "sessions": sessions_of(entries),
            "question": self.store.question(goal, entries),
            "tasks": [t.model_dump(mode="json") for t in tasks],
            # The person's delegation and each step it took, as the ledger keeps it.
            **({"delegation": journey.delegation(goal)} if journey.steps else {}),
            **({"delegated_steps": delegated} if delegated else {}),
            "request_count": len(requests),
            "event_count": len(entries) - len(requests),
            "message_count": len(messages),
            "conversation": messages if whole_conversation else messages[-CONVERSATION_SHOWN:],
            "open_assignments": [a for a in assignments if a["state"] == "OPEN"],
            "closed_assignments": [a for a in assignments if a["state"] != "OPEN"],
            "session_usage": session_usage(entries),
        }

    # ------------------------------------------------------------------ operations

    def operate(
        self,
        request: PortfolioResearchOperationRequest,
        caller: str,
        provenance: RequestProvenance | None = None,
    ) -> dict[str, Any]:
        """Run one goal operation for its caller and the provenance its request carried."""
        if request.operation == "GOAL_SCHEMA":
            return goal_schema(REFERENCE_OPERATIONS, _DECLARATION_TEMPLATE)
        if request.operation == "GOAL_LIST":
            return self.store.listing(
                limit=request.history_limit or 25,
                cursor=request.history_cursor,
                agent_session=request.agent_session,
                task_id=request.task_id,
                page_size=request.page_size,
                page_token=request.page_token,
            )
        if request.operation == "GOAL_OPEN":
            return self._open(request, caller, provenance)
        if (
            request.operation in _SESSION_GOAL_OPERATIONS
            and request.goal_id is None
            and request.goal_hash is None
        ):
            bound = self.attributed_goal(provenance)
            if (
                bound is None
                and request.operation == "GOAL_SHOW"  # a read: its session's goal may have ended
                and (session := self._session(provenance)) is not None
            ):
                bound = self.store.named(session)
            if bound is None:
                raise ValueError("goal.goal_id_required")
            request = replace(request, goal_id=bound.goal_id)
        if request.operation == "GOAL_REVISE":
            assert request.goal_declaration is not None
            prior = self._selected(request)
            declaration = GoalDeclaration.model_validate(request.goal_declaration)
            self._journey(declaration.kind).belongs()
            for kind in (prior.declaration.kind, declaration.kind):
                if (fixed := journey_for(kind).revision_refusal) is not None:
                    raise ValueError(fixed)
            if (
                prior.state == "OPEN"
                and declaration.search is None
                and (search := goal_search(self.store, prior)) is not None
                and search.first_result_seq is not None
            ):
                declaration = GoalDeclaration.model_validate(
                    declaration.model_dump(mode="python") | {"search": search.plan}
                )
            if prior.declaration.intent() != declaration.intent():
                # The previous objective's pre-execution timing must not be attributed
                # to a newly worded one. Its original revision remains intact.
                retained = tuple(
                    ref.model_copy(update={"intent_relation": "POST_HOC"})
                    for ref in prior.references
                )
                return self._save(
                    request, caller, prior, declaration=declaration, references=retained
                )
            return self._save(request, caller, prior, declaration=declaration)
        if request.operation == "GOAL_TAKE":
            return self._take(request, caller, provenance)
        if request.operation == "GOAL_SUBMIT":
            return self._submit(request, caller, provenance)
        if request.operation == "GOAL_ABANDON":
            goal = self._head(request)
            if goal.state != "OPEN":
                raise ValueError("goal.closed_open_a_follow_up")
            ending = self._ending(goal, provenance)
            return self._save(request, caller, goal, state="ABANDONED", beside=ending)
        goal = self._selected(request)
        readers: dict[str, Callable[[Goal], dict[str, Any]]] = {
            "GOAL_NARRATIVE": partial(self._narrative_moved, request),
            "GOAL_PROFILE": self.profile,
        }
        if request.operation in readers:
            return readers[request.operation](goal)
        if request.operation == "GOAL_SHOW":
            view = self.completion_view(goal, caller)
            assert view is not None
            return view
        if request.operation == "GOAL_REFERENCE":
            reference_id = request.goal_reference_id
            assert reference_id is not None
            with GoalReferenceReadScope() as scope:
                return self.reference_readback(goal, reference_id, caller, scope=scope)
        if request.operation == "GOAL_EXPORT":
            return self.exported(goal, caller)
        if request.operation == "GOAL_CONTINUE":
            if not any(
                str(request.task_id) == ref.request.get("task_id") for ref in goal.references
            ):
                raise ValueError("goal.task_not_linked")
            draft = self.read(
                PortfolioResearchOperationRequest(
                    operation="EXPERIMENT_DRAFT",
                    task_id=request.task_id,
                    research_input_id=request.research_input_id,
                    input_binding_hash=request.input_binding_hash,
                ),
                caller,
            )
            return {
                **draft,
                "goal_hash": goal.goal_hash,
                "goal_id": str(goal.goal_id),
                "goal_continuation": "DRAFT_ONLY_EXPLICIT_REPLAN_REQUIRED",
                "objective": goal.declaration.objective,
                "claim": "No new input selection, Task, fit or current authority is implicit.",
            }
        if goal.state != "OPEN":
            raise ValueError("goal.closed_open_a_follow_up")
        if request.operation == "GOAL_ATTACH":
            draft_ref = GoalReferenceRequest.model_validate(request.goal_reference)
            if any(v.reference_id == draft_ref.reference_id for v in goal.references):
                return {
                    "status": "REFUSED",
                    "failure_code": "goal.reference_id_already_used",
                    "fields": [["goal_reference", "reference_id"]],
                    "expected": {
                        "attached_reference_ids": sorted(r.reference_id for r in goal.references)
                    },
                    **explain("goal.reference_id_already_used"),
                }
            with GoalReferenceReadScope() as scope:
                ref, _ = self._sealed_reference(goal, draft_ref, caller, scope=scope)
            return self._save(request, caller, goal, references=(*goal.references, ref))
        if request.operation == "GOAL_NOTE":
            return self._note(request, caller, goal, provenance)
        raise ValueError("goal.operation_not_supported")

    def _note(
        self,
        request: PortfolioResearchOperationRequest,
        caller: str,
        goal: Goal,
        provenance: RequestProvenance | None,
    ) -> dict[str, Any]:
        """Record one attributed statement against its verified references."""
        relay = None
        proposal = request.goal_statement or {}
        if proposal.get("kind") == "PM_RESPONSE" and caller != "HUMAN":
            confirmation = request.person_confirmation
            session = self._session(provenance)
            if (
                provenance is None
                or not provenance.relayed
                or session is None
                or confirmation is None
                or confirmation.words != proposal.get("text")
            ):
                raise ValueError("person_confirmation.not_the_persons_words")
            relay = goal_history.RelayedNote(f"{session.vendor}:{session.session_id}")
        goal, document = goal_history.replay_note(
            request.goal_statement, goal, self.store, caller, request.change_reason
        )
        statement = GoalStatement.model_validate(goal_history.prepare_note(document))
        self._require_references(goal, statement.evidence)
        if statement.disposition in {"SUPPORTS", "DOES_NOT_SUPPORT"} and not statement.evidence:
            raise GoalRefusal("goal.conclusion_requires_evidence", goal)
        if statement.responds_to and not any(
            s.statement_id == statement.responds_to for s in goal.statements
        ):
            raise ValueError("goal.response_target_absent")
        with GoalReferenceReadScope() as scope:
            # Re-read cited owners before accepting a statement; its text stays
            # attributed interpretation, never a correctness certificate.
            for ref in goal.references:
                if ref.reference_id in statement.evidence:
                    self._verified(ref, caller, scope=scope)
        return self._save(
            request, caller, goal, beside=relay, statements=(*goal.statements, statement)
        )

    def _open(
        self,
        request: PortfolioResearchOperationRequest,
        caller: str,
        provenance: RequestProvenance | None,
    ) -> dict[str, Any]:
        assert request.goal_declaration is not None
        declaration = GoalDeclaration.model_validate(request.goal_declaration)
        journey = self._journey(declaration.kind)
        journey.belongs()
        declaration = journey.declared(declaration)
        purpose = getattr(declaration.research, "purpose", None)
        if purpose == "CONTINUATION" and not declaration.parent_goal_id:
            raise ValueError("goal.continuation_requires_parent_goal")
        if (road := journey.route(declaration)) is not None:
            return road
        asks = end_owes(declaration, caller)
        session = self._session(provenance)
        opener = session.model_dump(mode="json") if session else caller
        near, found = None, goal_opening.Directed()
        if asks and not self._is_open(request, declaration_hash(declaration, opener)):
            near = goal_opening.nearest(declaration)  # before the store's lock: none waits for it
            found, near = goal_opening.directed(near)
        if request.goal_id is not None and self.store.head(request.goal_id) is None:
            raise ValueError("goal.id_is_the_hosts")  # a new goal's id is the Host's to mint
        prefix = command_prefix()
        named = request.goal_id is not None  # an existing goal's id is that goal, not another
        first = None if named else journey.existing()
        ended = None
        if first is not None:
            reason = journey.resume_reason(first, declaration, session)
            if reason is not None:
                # Found by the goal it resumes, so every retry finds the same successor.
                ended, opener = (first, reason), f"resumes:{first.goal_id}"
        key = declaration_hash(declaration, opener)
        held_id = request.goal_id or self.store.declared(key)
        prior = None if held_id is None else self.store.head(held_id)
        again = prior if named else first
        if again is not None and ended is None and journey.reopens(again):
            return {
                "status": "REUSED_EXACT",
                **self._identity_of(again),
                **self._bind(again, session),
                **journey.opened(again, caller),
            }
        if first is not None and ended is None:
            prior = first
            if prior.declaration != declaration:
                return journey.conflict(prior, declaration)
        if prior is not None:
            if prior.revision == 1 and prior.declaration == declaration:
                self._resumes(request, caller, prior.goal_id, ended)
                if journey.names_project_workspace:
                    record_open_first_use(self.workspace)
                answer = {"status": "REUSED_EXACT", **self._identity_of(prior)}
                bound = {**answer, **self._bind(prior, session), **end_asks(prior)}
                if asks:
                    before = goal_opening.again(goal_history.handed(prior))
                    held, before = goal_opening.directed_again(prior, caller, before)
                    bound |= goal_opening.handed(self.store, before, prior.goal_id, held)
                return journey.questions(bound, request.goal_declaration)
            raise ValueError("goal.already_open_revise_it")
        if (refused := journey.admit(declaration, first)) is not None:
            return refused
        parent = declaration.parent_goal_id
        if parent is not None and self.store.head(parent) is None:
            raise ValueError("goal.parent_absent")
        self._require_step(request.from_step)
        opening = goal_history.Opening(
            sentence=request.person_sentence,
            host=None if session is None else session.vendor,
            step=request.from_step,
            asks=asks,
            handed=None if near is None else tuple(one.work for one in near.works),
        )
        with self.store.deciding():
            stands = None if named else journey.existing()
            if self.store.declared(key) is None and stands == first:
                goal_id = UUID(uuid7())
                answer = self._save(
                    *(request, caller, None),
                    declaration=declaration,
                    goal_id=goal_id,
                    beside=opening,
                    declared=key,
                )
                self._resumes(request, caller, goal_id, ended)
            else:
                goal_id = None
        if goal_id is None:  # another request opened it meanwhile: this one is answered by it
            return self._open(request, caller, provenance)
        if journey.names_project_workspace:
            record_open_first_use(self.workspace)
        look_behind(self.workspace, Work("goal", str(goal_id)))
        saved = self.store.load(str(answer["goal_hash"]))
        goal_history.direct(saved, found.handed, caller)
        bound = self._bind(saved, session)
        result = {
            **answer,
            **bound,
            **end_asks(saved),
            **(goal_opening.handed(self.store, near, saved.goal_id, found) if asks else {}),
            **journey.opened(saved, caller),
            "goal_prompt": goal_prompt(saved, self.workspace, prefix),
            # The goal's commands take it from the session: no id, no hash.
            **(
                {
                    "claim": "This session is bound to the goal: every request it sends is "
                    f"recorded under it, and goal {journey.session_commands} take it "
                    "from the session, so name neither the goal nor its hash. `goal_prompt` "
                    "hands the goal to another agent."
                }
                if bound["bound_session"] is not None
                else {}
            ),
        }
        return journey.questions(result, request.goal_declaration)

    def _is_open(self, request: PortfolioResearchOperationRequest, key: str) -> bool:
        """Whether this request opens again a goal that was opened, by its id or declaration."""
        held = request.goal_id or self.store.declared(key)
        return held is not None and self.store.head(held) is not None

    def _resumes(
        self,
        request: PortfolioResearchOperationRequest,
        caller: str,
        goal_id: UUID,
        ended: tuple[Goal, str] | None,
    ) -> None:
        """Close the goal this one resumes, in the unit its record names that goal in."""
        if ended is None:
            return
        prior, reason = ended
        with self.store.deciding():
            self.store.resume(goal_id, prior.goal_id)
            self._save(request, caller, prior, state="ABANDONED", reason=reason)

    def first_use_analyst_reading(
        self, goal_id: UUID, road_id: str, question: dict[str, Any]
    ) -> tuple[str, int] | None:
        """Use the first-use answer when it covers the prepared road's offer."""
        goal = self.store.head(goal_id)
        if goal is None:
            return None
        return self._journey(goal.declaration.kind).analyst_reading(goal, road_id, question)

    def _bind(self, goal: Goal, session: GoalSession | None) -> dict[str, Any]:
        if session is None:
            return {"bound_session": None}
        self.store.bind(session, goal.goal_id)
        return {"bound_session": session.model_dump(mode="json")}

    def _take(
        self,
        request: PortfolioResearchOperationRequest,
        caller: str,
        provenance: RequestProvenance | None,
    ) -> dict[str, Any]:
        if request.goal_id is None and request.record_id is None:
            return taking.offered(self)
        found = taking.named(self, request)
        if len(found) > 1:
            return taking.which(found)
        goal = None if not found else self.store.head(found[0])
        if goal is None:
            raise ValueError("goal.not_found")
        if goal.state != "OPEN":
            return taking.ended(self, goal, request)
        session = self._session(provenance)
        if session is None:
            return taking.unnamed(self, goal, caller)
        return {
            "status": "GOAL_TAKEN",
            **self._identity_of(goal),
            **self._bind(goal, session),
            **taking.stands(self, goal, caller),
            **end_asks(goal),
            "claim": "Every request this session sends is recorded under the goal until it is "
            "submitted, abandoned or another goal is taken.",
        }

    @staticmethod
    def _reference_clash(goal: Goal, submission: GoalSubmission) -> dict[str, Any] | None:
        """Refuse clashing ids; identical held references keep a sendable retry."""
        held = {r.reference_id: r for r in goal.references}
        declared = [
            ("references", index, draft.reference_id)
            for index, draft in enumerate(submission.references)
        ] + [("files", index, file.reference_id) for index, file in enumerate(submission.files)]
        ids = [reference_id for _section, _index, reference_id in declared]
        clashing = {i for i in ids if i in held or ids.count(i) > 1}
        if not clashing:
            return None
        repeated = {
            draft.reference_id
            for draft in submission.references
            if draft.reference_id in held
            and draft.request == held[draft.reference_id].request
            and ids.count(draft.reference_id) == 1
        }
        answer: dict[str, Any] = {
            "status": "REFUSED",
            "failure_code": "goal.reference_id_already_used",
            "fields": [
                ["goal_submission", section, index, "reference_id"]
                for section, index, reference_id in declared
                if reference_id in clashing
            ],
            "expected": {"attached_reference_ids": sorted(held)},
            **explain("goal.reference_id_already_used"),
        }
        if repeated == clashing:
            document = submission.model_dump(mode="json")
            document["references"] = [
                ref for ref in document["references"] if ref["reference_id"] not in repeated
            ]
            answer["next_requests"] = {
                "submit": {
                    "operation": "GOAL_SUBMIT",
                    "goal_id": str(goal.goal_id),
                    "goal_hash": goal.goal_hash,
                    "goal_submission": document,
                }
            }
        return answer

    def _review_completion_hold(self, goal: Goal, task: str | None = None) -> dict[str, Any] | None:
        return self._journey(goal.declaration.kind).hold(goal, task)

    def first_use_ready_to_complete(self) -> Goal | None:
        """The first-use Goal, once its review and any offered committee are complete."""
        goal = self.first_use()
        if goal is not None and goal.state == "OPEN" and self._review_completion_hold(goal) is None:
            return goal
        return None

    def completion_view(
        self, goal: Goal, caller: str, *, delivery_task: str | None = None
    ) -> dict[str, Any] | None:
        """Read an offer, or withhold it from an ineligible delivery."""
        hold = self._review_completion_hold(goal, delivery_task) if goal.state == "OPEN" else None
        if delivery_task is not None and hold is not None:
            return None
        with GoalReferenceReadScope() as scope:
            body = self.readback(goal, caller, scope=scope)
            if goal.state == "OPEN":
                if hold is None:
                    if journey_for(goal.declaration.kind).offers_its_submit:
                        body["next_requests"]["submit"] = self._submit_request(goal)
                    read = partial(self._resolve, caller=caller, scope=scope)
                    offer_completion(goal, body, self._proving(body["record"]["tasks"]), read)
                else:
                    body.update(detail=hold["detail"], next_action=hold["next_action"])
                    body["next_requests"].update(hold.get("next_requests", {}))
            body["verification_counts"] = scope.counts()
            return body

    def _proving(self, recorded: Sequence[Mapping[str, Any]]) -> tuple[GoalTaskFact, ...]:
        """A goal's Tasks, and the update each review among them read: a day the schedule made is
        no Task of the session that reviews it, yet it is what that session's work rests on."""
        tasks = {task.task_id: task for task in map(GoalTaskFact.model_validate, recorded)}
        read = [self._reviewed(task) for task in tasks.values() if task.state == "SUCCEEDED"]
        updates = {update.task_id: update for update in read if update is not None}
        return tuple((updates | tasks).values())

    def _reviewed(self, review: GoalTaskFact) -> GoalTaskFact | None:
        """The update one Task of a goal reviewed; None for a Task that is no review, and for a
        review that cannot be read, which proves nothing."""
        try:
            update = self.update_reviewed(review.task_id)
            facts = None if update is None else self.task_facts(update)
        except (ValueError, KeyError, OSError):
            return None
        if update is None or facts is None:
            return None
        return GoalTaskFact(task_id=update, kind=facts[0], state=facts[1])

    def _submit(
        self,
        request: PortfolioResearchOperationRequest,
        caller: str,
        provenance: RequestProvenance | None,
    ) -> dict[str, Any]:
        """Seal once; a failed render still discloses the completed record."""
        assert request.goal_submission is not None
        goal = self._head(request)
        if request.goal_hash is not None and request.goal_hash != goal.goal_hash:
            raise ValueError("goal.revision_conflict_read_latest")
        if goal.state != "OPEN":
            raise ValueError("goal.closed_open_a_follow_up")
        if hold := self._review_completion_hold(goal):
            return {"status": "REFUSED", **self._identity_of(goal), **hold}
        submission = GoalEnding.model_validate(request.goal_submission)
        clash = self._reference_clash(goal, submission)
        if clash is not None:
            return clash
        known = {r.reference_id for r in goal.references}
        declared = {r.reference_id for r in submission.references} | {
            f.reference_id for f in submission.files
        }
        record = self.record(goal)
        tasks = tuple(GoalTaskFact.model_validate(t) for t in record["tasks"])
        answers, unanswered = goal_history.answered(goal, submission)
        missing, cited = missing_items(
            goal,
            submission,
            tasks=tasks,
            cited_known=known | declared,
            owed=goal_history.owed(goal),
            unanswered=unanswered,
        )
        search = goal_search(self.store, goal)
        choices = [] if search is None else search.choices()
        selected = submission.rests_on
        if choices and selected is None:
            missing.append(
                {
                    "code": "goal.search_rests_on_required",
                    "detail": worded("goal.search_rests_on_required"),
                    "tries": choices,
                }
            )
        elif selected not in {None, "none"} and str(selected) not in {x["trial"] for x in choices}:
            missing.append(
                {
                    "code": "goal.search_rests_on_unknown",
                    "detail": worded("goal.search_rests_on_unknown"),
                    "tries": choices,
                }
            )
        with GoalReferenceReadScope() as scope:
            added: list[GoalReference] = []
            checked: dict[str, tuple[GoalReference, dict[str, Any]]] = {}
            if not missing:
                failures: dict[str, str] = {}
                for draft in submission.references:
                    try:
                        ref, body = self._sealed_reference(goal, draft, caller, scope=scope)
                        added.append(ref)
                        checked[ref.reference_id] = (ref, body)
                    except (ValueError, KeyError, OSError) as error:
                        failures[draft.reference_id] = public_failure(
                            error, "goal.reference_unavailable"
                        )
                held = {r.reference_id: r for r in goal.references}
                for reference_id in cited:
                    code = failures.get(reference_id)
                    if (held_ref := held.get(reference_id)) is not None:
                        try:
                            checked[reference_id] = (
                                held_ref,
                                self._verified(held_ref, caller, scope=scope),
                            )
                        except (ValueError, KeyError, OSError) as error:
                            code = public_failure(error, "goal.reference_unavailable")
                    if code is not None:
                        missing.append(
                            {
                                "code": "goal.reference_unverified",
                                "reference_id": reference_id,
                                "failure_code": code,
                            }
                        )
                missing.extend(
                    self._journey(goal.declaration.kind).unproved(goal, submission, checked)
                )
            if missing:
                named = self.update_names

                def offer(ref: GoalReferenceRequest) -> dict[str, Any]:
                    if named is None or ref.request["operation"] != "RESEARCH_UPDATE_READBACK":
                        return self._resolve(ref, caller, scope=scope)
                    # the attach offered proves the update when it is sent
                    return named(UUID(str(ref.request["task_id"])))

                offered = offered_attach(goal, missing, self._proving(record["tasks"]), offer)
                return {
                    "status": "INCOMPLETE",
                    **self._identity_of(goal),
                    **evidence_words(goal, missing, offered),
                    "missing": missing,
                    "record": record,
                    "next_requests": {
                        "resubmit": resubmit(goal, submission, missing, offered),
                        "complete": resubmit(goal, submission, missing, offered, inline=True),
                        "show": {"operation": "GOAL_SHOW", "goal_id": str(goal.goal_id)},
                        **offered,
                    },
                    "claim": "Nothing was sealed. Each item names what the record lacks; the "
                    "Host does not judge whether the summary is true.",
                }
            if journey_for(goal.declaration.kind).names_project_workspace:
                # Before the seal, which every reader of the record checks: a later session on
                # either host serves this workspace, never one it names anew.
                record_first_use(self.workspace)
            completion = GoalCompletion(
                checked_at=self.clock(),
                sessions=tuple(GoalSession.model_validate(s) for s in record["sessions"]),
                tasks=tasks,
                request_count=int(record["request_count"]),
            )
            answer = self._save(
                request,
                caller,
                goal,
                reason="Submitted; the Host found the record complete.",
                state="COMPLETE",
                beside=replace(self._ending(goal, provenance), directions=answers),
                submission=submission.kept(),
                completion=completion,
                references=(*goal.references, *added),
            )
            result = {
                **answer,
                "status": "COMPLETE",
                "outcome": submission.outcome,
                "open_assignments": [],
                "claim": "Complete means the record is complete and its evidence verified, not "
                "that the objective was met.",
            }
            if search is not None and selected is not None:
                result["search_conclusion"] = search.conclusion(str(selected), spoken())
            try:
                sealed = self.store.load(str(answer["goal_hash"]))
                body = self.readback(sealed, caller, scope=scope, verified=checked, head=sealed)
                result["report"] = self.export(sealed, body, caller, scope=scope)
                result["closure_message_id"] = goal_history.closure(sealed)
                # A delivery the export could not read is the answer's, not only its report's.
                if unavailable := [
                    gap
                    for gap in result["report"]["delivery_gaps"]
                    if gap["status"] == "DELIVERY_UNAVAILABLE"
                ]:
                    result["deliveries_unavailable"] = unavailable
            except Exception as error:
                result["closure_message_id"] = "goal.closure.report_unavailable"
                result["report_error"] = {
                    "failure_code": "goal.closure.report_unavailable",
                    "cause_failure_code": public_failure(error, "goal.closure.report_unavailable"),
                }
            return result

    def _sealed_reference(
        self,
        goal: Goal,
        draft_ref: GoalReferenceRequest,
        caller: str,
        *,
        scope: GoalReferenceReadScope,
    ) -> tuple[GoalReference, dict[str, Any]]:
        """Seal an owner read and pass that verified body to this request's report."""
        read = draft_ref.request
        if read.get("operation") == ITS_TRIES and str(read.get("goal_id")) != str(goal.goal_id):
            raise ValueError("goal.research_of_another_goal")
        body = self._resolve(draft_ref, caller, scope=scope)
        relation = "POST_HOC"
        research = goal.declaration.research
        if research is None or research.purpose != "EXISTING_RESULTS":
            task = draft_ref.request.get("task_id")
            relation = (
                "NO_EXECUTION_TIME_PROOF"
                if not task
                else (
                    "QUESTION_RECORDED_BEFORE_TASK_ADMISSION"
                    if goal.intent_registered_at < self.admitted_at(UUID(task))
                    else "POST_HOC"
                )
            )
        identity = self._identity(body)
        return GoalReference(
            **draft_ref.model_dump(),
            identity=identity,
            intent_relation=relation,
            reference_hash=canonical_hash({"request": draft_ref.request, "identity": identity}),
        ), body

    def _head(self, request: PortfolioResearchOperationRequest) -> Goal:
        if request.goal_id is None:
            raise ValueError("goal.goal_id_required")
        head = self.store.head(request.goal_id)
        if head is None:
            raise ValueError("goal.not_found")
        return head

    def _exact(self, request: PortfolioResearchOperationRequest) -> Goal:
        assert request.goal_hash is not None
        goal = self.store.load(request.goal_hash)
        if request.goal_id is not None and goal.goal_id != request.goal_id:
            raise ValueError("goal.goal_id_mismatch")
        return goal

    def _selected(self, request: PortfolioResearchOperationRequest) -> Goal:
        """An exact revision by its hash, else the goal's current head."""
        return self._exact(request) if request.goal_hash else self._head(request)

    @staticmethod
    def _require_references(goal: Goal, references: tuple[str, ...]) -> None:
        if not set(references) <= {r.reference_id for r in goal.references}:
            raise ValueError("goal.reference_absent")

    @staticmethod
    def _identity_of(goal: Goal) -> dict[str, Any]:
        starts_on = goal.declaration.first_use_list
        return {
            "goal_id": str(goal.goal_id),
            "goal_hash": goal.goal_hash,
            "revision": goal.revision,
            "state": goal.state,
            **({} if starts_on is None else {"first_use_list": starts_on}),
        }

    def _save(
        self,
        request: PortfolioResearchOperationRequest,
        caller: str,
        prior: Goal | None,
        *,
        goal_id: UUID | None = None,
        reason: str | None = None,
        beside: goal_history.Opening | goal_history.Ending | goal_history.RelayedNote | None = None,
        declared: str | None = None,
        **changes: Any,
    ) -> dict[str, Any]:
        now = self.clock()
        fields = (
            {k: getattr(prior, k) for k in type(prior).model_fields if k != "goal_hash"}
            if prior
            else {
                "goal_id": goal_id,
                "workspace_id": self.store.workspace_id,
                "references": (),
                "statements": (),
            }
        )
        fields.update(changes)
        declaration = GoalDeclaration.model_validate(fields["declaration"])
        # A title-only change or attached evidence does not pretend to register a new design.
        intent_at = (
            prior.intent_registered_at
            if prior and prior.declaration.intent() == declaration.intent()
            else now
        )
        reason = reason or request.change_reason or ("Goal opened." if prior is None else None)
        if reason is None:
            raise ValueError("goal.change_reason_required")
        fields.update(
            parent_hash=prior.goal_hash if prior else None,
            revision=prior.revision + 1 if prior else 1,
            recorded_at=now,
            intent_registered_at=intent_at,
            submitted_by=caller,
            change_reason=reason,
            declaration=declaration,
        )
        value = Goal.seal(**fields)
        with self.store.deciding():  # a revision and all it says beside itself, whole or not at all
            if prior is None:
                known = beside if isinstance(beside, goal_history.Opening) else None
                saved = self.store.publish(
                    value,
                    None,
                    opening=goal_history.opening(value, known),
                    declared=declared,
                    actor=goal_history.actor_of(caller),
                )
                hypothesis_id = None
            else:
                saved = self.store.publish(
                    value, prior.goal_hash, actor=goal_history.actor_of(caller)
                )
                event = (
                    beside
                    if isinstance(beside, (goal_history.Ending, goal_history.RelayedNote))
                    else None
                )
                hypothesis_id = goal_history.saved(prior, saved, caller, event)
        answer: dict[str, Any] = {
            "status": "GOAL_SAVED",
            **self._identity_of(saved),
            "task_id": None,
            "numerical_work": "NONE",
            "next_requests": self._next(saved),
        }
        if hypothesis_id is not None:
            answer["hypothesis_id"] = hypothesis_id
        ended = saved.completion if request.operation == "GOAL_SUBMIT" else None
        if (
            ended is not None
            and saved.submission is not None
            and saved.submission.taught is not None
        ):
            goal_opening.bring_in()
            answer["taught"] = goal_history.lessons_of(saved)
            if any(one["earlier"] for one in answer["taught"]):
                answer["detail"] = str(worded("experience.lesson.which_fits"))
        elif ended is not None:
            answer["detail"] = str(worded("goal.experience.optional_recording")).format(
                subject=saved.goal_id,
                note=json.dumps({"hypothesis": "", "method": "", "conclusion": "", "lessons": []}),
            )
            answer["next_requests"].update(
                {
                    f"task:{task.task_id}": {"operation": "STATUS", "task_id": str(task.task_id)}
                    for task in ended.tasks
                }
            )
            answer["next_requests"]["experience"] = {
                "operation": "EXPERIENCE_RECORD",
                "review_subject": f"goal:{saved.goal_id}",
                "review_verdict": None,
                "review_note": None,
            }
        return answer

    def _resolve(
        self,
        ref: GoalReferenceRequest | GoalReference,
        caller: str,
        *,
        scope: GoalReferenceReadScope | None = None,
    ) -> dict[str, Any]:
        operation = str(ref.request.get("operation", ""))
        if ref.stage not in REFERENCE_OPERATIONS.get(operation, ()):
            raise ValueError("goal.reference_operation_not_admitted")
        request = reference_request(ref.request)
        if operation == "EXPERIMENT_CONTROLS" and not (
            request.input_binding_hash and request.research_input_id
        ):
            raise ValueError("goal.exact_input_required")
        if operation == "EVIDENCE_CRO_EXPORT":
            if not request.review_publication_hash or not any(
                (
                    request.result_hash,
                    request.handoff_hash,
                    request.update_task_id,
                    request.experiment_task_id,
                )
            ):
                raise ValueError("goal.exact_review_required")
            if request.experiment_task_id and not (
                request.experiment_receipt_hash and request.portfolio_session
            ):
                raise ValueError("goal.exact_review_required")
            if request.update_task_id and not (
                request.update_publication_hash and request.position_basis
            ):
                raise ValueError("goal.exact_review_required")
        reading = READING_GOAL_REFERENCE.set(True)
        try:
            body = (
                self.read(request, caller)
                if scope is None
                else scope.read(
                    document=ref.request, request=request, reader=self.read, caller=caller
                )
            )
        except ValueError as error:
            if (
                operation not in {"COMPARE", "EXPERIMENT_COMPARE", "EXPERIMENT_ALPHA_COMPARE"}
                or str(error) not in COMPARISON_REFUSALS
            ):
                raise
            body = {
                "status": "REFUSED",
                **located_failure(error, "goal.refused"),
            }
        finally:
            READING_GOAL_REFERENCE.reset(reading)
        if body.get("status") == "REFUSED" or body.get("refused"):
            if (
                operation in {"COMPARE", "EXPERIMENT_COMPARE", "EXPERIMENT_ALPHA_COMPARE"}
                and body.get("failure_code") in COMPARISON_REFUSALS
            ):
                return {
                    "status": "INCOMPATIBLE",
                    "owner_refusal": body,
                    "claim": "Owner refused this comparison; no metrics or common scope invented.",
                }
            raise ValueError(str(body.get("failure_code", body.get("refused"))))
        if operation == "EXPERIMENT_READBACK":
            kind = str(body.get("program", {}).get("kind", ""))
            stage = {
                "factor": "FACTOR_FOUNDATION",
                "alpha": "ALPHA",
                "risk": "RISK",
                "portfolio": "PORTFOLIO",
            }
            if kind and stage.get(kind.split(".")[0]) != ref.stage:
                raise ValueError("goal.experiment_stage_mismatch")
        if operation == ITS_TRIES and not body["measured"]:
            raise ValueError(NOTHING_TRIED)
        if operation == "COMMITTEE_READ" and (
            request.committee_role is not None
            or request.committee_seen is not None
            or body.get("stage") != "CLOSED"
            or body.get("tryout_review") is None
        ):
            raise ValueError("tryout.committee_report_required")
        return body

    @staticmethod
    def _identity(body: dict[str, Any]) -> dict[str, Any]:
        # Immutable scientific identities take precedence over volatile next-action text.
        identity: dict[str, Any] = {
            k: body[k] for k in ("task_id", "input_binding_hash", "result_hash") if k in body
        }
        for key, field in (
            ("program", "program_hash"),
            ("receipt", "receipt_hash"),
            ("evidence", "evidence_hash"),
            ("admission", "admission_hash"),
            ("publication", "content_hash"),
        ):
            if isinstance(body.get(key), dict) and field in body[key]:
                identity[field] = body[key][field]
        if not any(k.endswith("hash") for k in identity):
            read = {k: v for k, v in body.items() if k not in {"next_requests", "html"}}
            if "files_tried_in_all" in body:  # a research: its bar moves on, what it tried stands
                read = {
                    "goal_id": body["goal_id"],
                    "tries": sorted({t["trial"] for t in body["tries"]}),
                }
            identity["readback_hash"] = canonical_hash(read)
        return identity

    def _verified(
        self,
        ref: GoalReference,
        caller: str,
        *,
        scope: GoalReferenceReadScope | None = None,
    ) -> dict[str, Any]:
        if scope is not None:
            scope.reference_verification_count += 1
        body = self._resolve(ref, caller, scope=scope)
        if self._identity(body) != ref.identity:
            raise ValueError("goal.reference_changed_reattach_explicitly")
        return body

    @staticmethod
    def _summary(body: dict[str, Any]) -> dict[str, Any]:
        # Do not ship series/arrays, weights or model payloads to every specialist.
        summary = {
            k: v
            for k, v in body.items()
            if k
            in {
                "status",
                "task_id",
                "kind",
                "receipt",
                "result",
                "limitations",
                "claim",
                "failure_code",
                "input_binding_hash",
                "research_input_id",
                "alpha_source",
                "portfolio_source",
                "coverage",
                "admission",
                "classification",
                "candidates",
                "authoring_options",
                "features",
                "sessions",
                "next_requests",
                "summary",
                "link",
                "risk_surface",
                "data_quality",
                "factor_options",
                "limits",
                "input_id",
                "curation",
                "decisions",
                "dimensions",
                "support",
                "disposition",
                "owner_refusal",
                "risk",
                "fold_results",
                "folds",
                "score_support",
                "relation",
                "declared_parameter_difference",
                "declared_feature_difference",
                "prerequisites",
            }
            and k not in {"receipt", "portfolio_source"}
        }
        template = body.get("template", {}).get("experiment")
        if template:
            summary["input_scope"] = {
                key: template[key]
                for key in (
                    "data_snapshot_handle",
                    "universe_handle",
                    "sessions",
                    "publication_intent",
                )
                if key in template
            }
        if "dimensions" in body:
            summary["subjects"] = {
                side: {k: body[side].get(k) for k in ("task_id", "document", "limitations")}
                for side in ("left", "right")
                if isinstance(body.get(side), dict)
            }
        if isinstance(body.get("review"), dict):
            summary["review"] = {
                k: body["review"][k]
                for k in ("publication", "recommendation", "dossier")
                if k in body["review"]
            }
        if "result_hash" in body and "readouts" in body:
            # Installed books keep their original report vocabulary. They are
            # not rewritten into authored-experiment receipts or invented Tasks.
            summary.update(
                {
                    key: body[key]
                    for key in (
                        "result_hash",
                        "report_hash",
                        "originating_task_id",
                        "readouts",
                        "window",
                        "schedule",
                        "controls",
                        "unit_rows",
                        "report_unit",
                    )
                    if key in body
                }
            )
        if isinstance(body.get("document"), dict):
            summary["declaration"] = body["document"]
        if isinstance(body.get("receipt"), dict) and isinstance(body.get("fold_results"), list):
            receipt = body["receipt"]
            summary["alpha_receipt"] = {
                key: receipt.get(key)
                for key in (
                    "receipt_hash",
                    "program_hash",
                    "development_program_hash",
                    "metric_policy_hash",
                    "research_recipe_hash",
                    "split_policy",
                )
            }
        if isinstance(body.get("execution_preview"), dict):
            summary["evaluation_scope"] = body["execution_preview"]
        if isinstance(body.get("evidence"), dict):
            sessions = body["evidence"].get("formation_sessions", [])
            summary["evaluated_interval"] = {
                "start": sessions[0] if sessions else None,
                "end": sessions[-1] if sessions else None,
                "formation_count": len(sessions),
                "claim": "Recorded evaluated axis; not requested data support or execution cost.",
            }
        return summary

    @staticmethod
    def _next(goal: Goal) -> dict[str, Any]:
        identity = {"goal_id": str(goal.goal_id)}
        base: dict[str, Any] = {
            "show": {"operation": "GOAL_SHOW", **identity},
            "narrative": {"operation": "GOAL_NARRATIVE", "goal_hash": goal.goal_hash},
            "export": {"operation": "GOAL_EXPORT", "goal_hash": goal.goal_hash},
        }
        if goal.state != "OPEN":
            return {**base, **reflection_offer("goal_id", identity["goal_id"])}
        base["take"] = {"operation": "GOAL_TAKE", **identity}
        journey = journey_for(goal.declaration.kind)
        if not journey.offers_its_submit:  # else its verified read offers it
            base["submit"] = GoalApplication._submit_request(goal)
        if journey.revision_refusal is not None:
            return base
        return {
            **base,
            "revise": {
                "operation": "GOAL_REVISE",
                **identity,
                "goal_hash": goal.goal_hash,
                "goal_declaration": None,
                "change_reason": None,
            },
        }

    @staticmethod
    def _submit_request(goal: Goal) -> dict[str, Any]:
        return {
            "operation": "GOAL_SUBMIT",
            "goal_id": str(goal.goal_id),
            "goal_hash": goal.goal_hash,
            "goal_submission": None,
        }

    def _saved(
        self,
        goal: Goal,
        *,
        whole_conversation: bool = False,
        head: Goal | None = None,
        versions: list[int] | None = None,
    ) -> dict[str, Any]:
        """Project saved facts; a supplied head is this request's fresh publication.

        Normal reads resolve the current head here.
        """
        head = head if head is not None else self.store.head(goal.goal_id)
        statement_context = {}
        ancestor: Goal | None = goal
        while ancestor is not None:
            for statement in ancestor.statements:
                statement_context[statement.statement_id] = {
                    "goal_hash": ancestor.goal_hash,
                    "objective": ancestor.declaration.objective,
                    "design": "CURRENT_DESIGN"
                    if ancestor.declaration.intent() == goal.declaration.intent()
                    else "PRIOR_DESIGN",
                }
            ancestor = self.store.parent(ancestor)
        return {
            "goal_id": str(goal.goal_id),
            "goal_hash": goal.goal_hash,
            "goal": {
                **goal.model_dump(mode="json"),
                "session_work": session_work_operation(goal.declaration),
            },
            "statement_context": statement_context,
            "head_hash": head.goal_hash if head else None,
            "head": {
                **self._identity_of(head),
                "outcome": head.submission.outcome if head.submission else None,
            }
            if head
            else None,
            "state": goal.state,
            "outcome": goal.outcome(),
            "open_choices": [
                s.model_dump(mode="json") for s in goal.statements if s.disposition == "OPEN"
            ],
            "record": self.record(
                goal, whole_conversation=whole_conversation, head=head, versions=versions
            ),
            "next_requests": {
                **self._next(goal),
                **(
                    {
                        "prior_revision": {
                            "operation": "GOAL_SHOW",
                            "goal_hash": goal.parent_hash,
                        }
                    }
                    if goal.parent_hash
                    else {}
                ),
            },
        }

    def narrative(self, goal: Goal) -> dict[str, Any]:
        """The saved revision as recorded, without re-verifying its evidence.

        Its content hash was checked on load, so its recorded identities are exact;
        ``GOAL_SHOW`` re-checks every reference and ``GOAL_REFERENCE`` one. Its conversation is
        whole, so a waiter loses no message between reads.
        """
        # The mark sums the versions of the very Task reads the record's rows show, in its one
        # traversal, so a mark never names rows it did not read.
        versions: list[int] = []
        saved = self._saved(goal, whole_conversation=True, versions=versions)
        return {
            "status": "GOAL_NARRATIVE",
            **saved,
            "narrative_mark": narrative_mark(saved, sum(versions)),
            "references": [
                {
                    "reference": ref.model_dump(mode="json"),
                    "state": "SAVED_NOT_VERIFIED",
                    "next_requests": {
                        "open": ref.request,
                        "verify": {
                            "operation": "GOAL_REFERENCE",
                            "goal_hash": goal.goal_hash,
                            "goal_reference_id": ref.reference_id,
                        },
                    },
                }
                for ref in goal.references
            ],
            "evidence_verification": "NOT_PERFORMED",
            "claim": "Saved revision identity is verified; references are as recorded and "
            "not re-verified against their owners. GOAL_SHOW verifies all; "
            "GOAL_REFERENCE verifies one selected reference. "
            "No current/scientific approval or retention pin.",
        }

    def _narrative_moved(
        self, request: PortfolioResearchOperationRequest, goal: Goal
    ) -> dict[str, Any]:
        """The narrative once its mark moves on from ``goal_seen``, or after ``wait_seconds``:
        a goal's waiter learns of a message, a Task moving on or a revision when it happens.

        It reads again on each event for the goal (a revision, a row its record keeps) or for
        one of its Tasks, subscribing before each read, and nothing is held between reads.
        """
        body = self.narrative(goal)
        if request.wait_seconds is None:
            return body
        deadline = monotonic() + request.wait_seconds
        while (
            body["narrative_mark"] == request.goal_seen
            and body["state"] == "OPEN"
            and (left := deadline - monotonic()) > 0
        ):
            tasks = [("task", t["task_id"]) for t in body["record"]["tasks"]]
            with EVENTS.subscribed(("goal", body["goal_id"]), *tasks) as moved:
                body = self.narrative(self._selected(request))  # what moved before it
                if body["narrative_mark"] == request.goal_seen:
                    with suppress(EventDeadline):
                        moved.wait(0, timeout=left, what=f"goal {body['goal_id']}")
        return body

    def _reference_row(
        self,
        ref: GoalReference,
        caller: str,
        *,
        scope: GoalReferenceReadScope,
        verified: Mapping[str, tuple[GoalReference, dict[str, Any]]] | None = None,
    ) -> tuple[dict[str, Any], dict[str, Any] | None]:
        """Use a proof only for this identical full reference and request/caller.
        Public reads pass no proof and always verify at the owner.
        """
        row: dict[str, Any] = {
            "reference": ref.model_dump(mode="json"),
            "next_requests": {"open": ref.request},
        }
        gap: dict[str, Any] | None = None
        try:
            prior = (verified or {}).get(ref.reference_id)
            body = (
                prior[1]
                if prior is not None and prior[0] == ref
                else self._verified(ref, caller, scope=scope)
            )
            incomplete = (
                ref.request["operation"] == "EXPERIMENT_READBACK"
                and body.get("status") != "EXPERIMENT_PUBLISHED"
            )
            row.update(
                state="VERIFIED_TASK_STATE"
                if incomplete
                else "VERIFIED_REFUSAL"
                if body.get("status") == "INCOMPATIBLE"
                else "VERIFIED_READBACK",
                summary=self._summary(body),
            )
            if incomplete:
                gap = {
                    "reference_id": ref.reference_id,
                    "failure_code": body.get("failure_code") or "goal.task_not_succeeded",
                }
            row["next_requests"].update(body.get("next_requests", {}))
        except (ValueError, KeyError, OSError) as error:
            code = public_failure(error, "goal.reference_unavailable")
            row.update(state="UNAVAILABLE", failure_code=code)
            gap = {"reference_id": ref.reference_id, "failure_code": code}
        return row, gap

    def reference_readback(
        self,
        goal: Goal,
        reference_id: str,
        caller: str,
        *,
        scope: GoalReferenceReadScope | None = None,
    ) -> dict[str, Any]:
        """Verify one named reference of the exact saved revision at its owner."""
        ref = next((r for r in goal.references if r.reference_id == reference_id), None)
        if ref is None:
            raise ValueError("goal.reference_not_found")
        scope = scope or GoalReferenceReadScope()
        row, _gap = self._reference_row(ref, caller, scope=scope)
        return {
            "status": "GOAL_REFERENCE_READBACK",
            "goal_hash": goal.goal_hash,
            "reference": row,
            "verification_counts": scope.counts(),
            "evidence_verification": "SELECTED_REFERENCE",
            "claim": "Only the selected reference is checked at its owner; its state names "
            "the verification outcome. Other references are not checked by this read. "
            "Interpretations and role names are caller-attributed. Registration timing "
            "is not independent preregistration. No current/scientific approval or retention pin.",
        }

    def readback(
        self,
        goal: Goal,
        caller: str,
        *,
        scope: GoalReferenceReadScope | None = None,
        verified: Mapping[str, tuple[GoalReference, dict[str, Any]]] | None = None,
        head: Goal | None = None,
    ) -> dict[str, Any]:
        """Read a revision; proofs must belong to this exact request and caller.

        Only completion passes its freshly published head and already verified reads.
        """
        scope = scope or GoalReferenceReadScope()
        rows, missing = [], []
        for ref in goal.references:
            row, gap = self._reference_row(ref, caller, scope=scope, verified=verified)
            if gap is not None:
                missing.append(gap)
            rows.append(row)
        available = {r["reference"]["stage"] for r in rows if r["state"] == "VERIFIED_READBACK"}
        research = goal.declaration.research
        missing.extend(
            {"stage": s, "failure_code": "goal.stage_not_evidenced"}
            for s in (research.required_stages if research else ())
            if s not in available
        )
        conclusion = {}
        if (
            goal.submission is not None
            and goal.submission.rests_on is not None
            and (search_read := goal_search(self.store, goal)) is not None
        ):
            conclusion = search_read.conclusion(str(goal.submission.rests_on), spoken())
        return {
            "status": "GOAL_SHOW",
            **self._saved(goal, head=head),
            **({"search_conclusion": conclusion} if conclusion else {}),
            "references": rows,
            "verification_counts": scope.counts(),
            "gaps": missing,
            "evidence_verification": "COMPLETE",
            "claim": "Reference integrity is product-verified; interpretations and role names "
            "are caller-attributed. Registration timing is not independent preregistration. "
            "No current/scientific approval or retention pin.",
        }

    def _committee_delivery(
        self,
        source: dict[str, Any],
        caller: str,
        scope: GoalReferenceReadScope,
    ) -> dict[str, Any] | None:
        """Select the verified update's closed floor without asking for an interactive offer."""
        from . import committee  # lazy: dated delivery needs the committee owner

        answer = scope.read(
            document=source, request=reference_request(source), reader=self.read, caller=caller
        )
        selector = answer.get("review_selector")
        if not selector:
            return None
        floor = committee.published_floor(
            self.store, selector["update_task_id"], selector["update_publication_hash"]
        )
        if (
            floor is not None
            and floor.opened["selector"] == selector
            and floor.stage(self.clock()) == "CLOSED"
        ):
            return committee.delivery(floor)
        return None

    def exported(
        self, goal: Goal, caller: str, *, entry: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """A goal's page, every read it rests on verified first."""
        with GoalReferenceReadScope() as scope:
            body = self.readback(goal, caller, scope=scope)
            return self.export(goal, body, caller, scope=scope, entry=entry)

    def export(
        self,
        goal: Goal,
        body: dict[str, Any],
        caller: str,
        *,
        scope: GoalReferenceReadScope | None = None,
        entry: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """The verified readback with the book deliveries it names, as a sealed page. `entry` is
        the goal's in the record, where its reader holds it already."""
        from alphalattice.interface.local_application.experiment_report import render_goal

        from .record_operations import goal_entry  # lazy: an export

        scope = scope or GoalReferenceReadScope()
        # The goal's head as the readback holds it, once per export: the head completion just
        # sealed, or the one a saved revision's readback resolved, whatever revision is exported.
        head = body["head"]
        deliveries = []
        seals: set[str] = set()
        delivery_gaps = []
        dated_sources: list[dict[str, Any]] = []
        for row in body["references"]:
            if row["state"] != "VERIFIED_READBACK":
                continue
            delivery = row["next_requests"].get("delivery")
            source = row["reference"]["request"]
            if not delivery and source["operation"] == "RESEARCH_UPDATE_READBACK":
                if source in dated_sources:
                    continue
                dated_sources.append(source)
                delivery = self._committee_delivery(source, caller, scope)
            if delivery:
                delivery = dict(delivery)
                # A single exact selected link may join this book's export. Merely
                # citing an unrelated Risk study or review never associates it.
                selections = (
                    (
                        ("EVIDENCE_CRO_EXPORT", "review_publication_hash"),
                        ("EXPERIMENT_RISK_EXPORT", "risk_report_hash"),
                    )
                    if "task_id" in delivery
                    else ()
                )
                for operation, field in selections:
                    matches = []
                    for ref in goal.references:
                        q = ref.request
                        if q.get("operation") != operation:
                            continue
                        if operation == "EVIDENCE_CRO_EXPORT":
                            same = (
                                q.get("experiment_task_id") == delivery["task_id"]
                                and q.get("experiment_receipt_hash")
                                == delivery["experiment_receipt_hash"]
                                and q.get("portfolio_session") == delivery["portfolio_session"]
                            )
                        else:
                            same = q.get("task_id") == delivery["task_id"]
                        if same and q.get(field):
                            matches.append(q[field])
                    if len(set(matches)) == 1:
                        delivery[field] = matches[0]
                    elif matches:
                        delivery_gaps.append(
                            {
                                "task_id": delivery["task_id"],
                                "field": field,
                                "status": "EXPLICIT_SELECTION_REQUIRED",
                            }
                        )
                delivery_request = validate_request_document(delivery).to_operation_request()
                exported = scope.read(
                    document=delivery,
                    request=delivery_request,
                    reader=self.read,
                    caller=caller,
                    head=head,
                )
                seal = exported.get("export_hash")
                if not seal:  # unsealed is no delivery: its owner's refusal and way on
                    delivery_gaps.append(
                        {
                            "status": "DELIVERY_UNAVAILABLE",
                            "delivery": delivery,
                            **{
                                key: exported[key]
                                for key in ("failure_code", "next_action", "next_requests")
                                if key in exported
                            },
                        }
                    )
                    continue
                if seal in seals:
                    continue
                seals.add(seal)
                deliveries.append(exported)
        snapshot = {
            **body,
            "status": "GOAL_EXPORTED",
            "portfolio_deliveries": deliveries,
            "delivery_gaps": delivery_gaps,
            "verification_counts": scope.counts(),
        }
        snapshot["entry"] = (
            goal_entry(goal, self.workspace, goal_search(self.store, goal))
            if entry is None
            else entry
        )
        rendered = render_goal(snapshot, workspace=self.workspace)
        return {
            **snapshot,
            "html": rendered,
            "yaml": yaml.safe_dump(goal.declaration.model_dump(mode="json"), sort_keys=False),
            "export_hash": canonical_hash({**snapshot, "html": rendered}),
        }


def goal_prompt(goal: Goal, workspace: Path, prefix: tuple[str, ...]) -> str:
    """The `/goal ` prompt that hands a goal to Claude or Codex, at most 4,000 characters.

    Its commands name the goal's workspace, which every command requires, quoted for the shell
    the CLI prints commands for, so the agent taking the goal runs them as written.
    """

    def command(*parts: str) -> str:
        return join([*prefix, "--workspace", str(workspace), *parts], shell())

    criteria = "; ".join(f"{c.criterion_id}: {c.text}" for c in goal.declaration.criteria)
    goal_id = str(goal.goal_id)
    completion = str(workspace / "completion.yaml")
    text = (
        f"/goal {goal.declaration.objective} (Host goal {goal.goal_id}, {goal.declaration.kind}). "
        f"First run `{command('goal', 'take', goal_id)}`, so every request you send is recorded "
        "under it. Work through the alphalattice CLI on that workspace. Finish with "
        f"`{command('goal', 'submit', goal_id, '--file', completion)}` "
        f"(`{command('goal', 'schema')}` shows the document); you are done only when it answers "
        "COMPLETE. If it answers INCOMPLETE, supply each missing item and submit again. "
        f"Completion criteria: {criteria}"
    )
    return text[:4000]
