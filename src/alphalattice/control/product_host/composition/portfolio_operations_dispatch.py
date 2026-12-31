"""One request's execution: delivery, observation, memory and the Host's own operations."""

from __future__ import annotations

import shlex
from collections.abc import Callable, Mapping
from contextlib import AbstractContextManager, nullcontext, suppress
from dataclasses import fields, replace
from datetime import datetime
from functools import partial
from typing import (
    TYPE_CHECKING,
    Any,
    Literal,
    cast,
)
from uuid import UUID

from pydantic import ValidationError

from alphalattice.capabilities.domain_contracts import spans
from alphalattice.capabilities.domain_contracts.runtime_resources import (
    REQUESTS_RESOURCE,
    runtime_json,
)
from alphalattice.capabilities.domain_contracts.source_identity import (
    source_role_acquisition,
)
from alphalattice.control.product_host.composition import goal_opening
from alphalattice.control.product_host.composition.answer_turns import (
    CURRENT_OPERATION as _CURRENT_OPERATION,
)
from alphalattice.control.product_host.composition.answer_turns import (
    finish_observation,
    name_gate_holder,
)
from alphalattice.control.product_host.composition.company_name_display import company_names
from alphalattice.control.product_host.composition.goal_check import goal_refusal
from alphalattice.control.product_host.composition.plain_refusals import (
    named_books,
    refused,
    task_record_refusal,
)
from alphalattice.control.product_host.composition.portfolio_operations_core import (
    _carried,
    _Observed,
    _PortfolioOperationsCore,
    _request_fields,
    _selector,
    edge_proof,
)
from alphalattice.control.product_host.composition.portfolio_operations_recovery import (
    PortfolioOperationsRecovery,
)
from alphalattice.control.product_host.composition.research_read_scopes import (
    trial_reads_once,
    verified_study_evidence,
)
from alphalattice.control.product_host.composition.research_review_outcome import (
    _review_outcome_body as _review_outcome_body,
)
from alphalattice.control.product_host.composition.resource_estimates import (
    gate_for,
)
from alphalattice.control.product_host.composition.strategy_tasks import task_absent
from alphalattice.control.product_host.composition.task_recovery import (
    stop_detail,
)
from alphalattice.control.product_host.storage.inventory import StorageInventoryError
from alphalattice.control.product_host.storage.retention import (
    StorageRetentionError,
    require_no_pending_cleanup,
)
from alphalattice.control.task_control.registry import (
    LEDGER_REBUILT_NEXT,
    AdmissionRefused,
    TaskNotFoundError,
    TaskQueueHeadAuthorityError,
    TaskRecordAuthorityError,
)
from alphalattice.control.workspace_runtime.content_store import (
    verified_model_read_scope,
)
from alphalattice.control.workspace_runtime.mutation_gate import (
    GateBusy,
    gate_subject,
    request_deadline,
)
from alphalattice.control.workspace_runtime.network_access import (
    network_access,
    standing_access,
)
from alphalattice.evidence.alternative_evidence.publication.artifacts import (
    verified_evidence_records,
)
from alphalattice.evidence.alternative_evidence.sources.admission import (
    EvidenceSourceConsent,
    delegated_consent,
    evidence_source_consent,
    record_evidence_source_consent,
    set_workspace_network,
)
from alphalattice.foundation.feature_engine.runtime.strategy_days import LIST
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
from alphalattice.interface.local_application.activity import (
    ACTIVITY_REFUSAL_DAYS,
    WORKSPACE_SETTINGS,
    opens_goal,
    refusal_code,
    research_operation,
)
from alphalattice.interface.local_application.cli_contract import (
    REQUEST_PROVENANCE,
    RequestProvenance,
    disclosed,
    while_its_task_runs,
    worded,
    worded_refusal,
)
from alphalattice.interface.local_application.failure_codes import (
    located_failure,
    owner_failure_code,
    public_failure,
    typed_failures,
)
from alphalattice.interface.local_application.goals import (
    Goal,
    GoalDeclaration,
    GoalEnding,
    daily_reading_limit,
    goal_delegation,
    is_first_use,
    persons_words,
    yes_requests,
)
from alphalattice.interface.local_application.portfolio_research import (
    OperationCaller,
    PortfolioResearchOperationRequest,
    decision_hash,
    says_stop,
)
from alphalattice.interface.local_application.questions import (
    ANALYST_READS_QUESTION,
    AnalystReadLimit,
    PersonConfirmation,
    analyst_question_scope,
    asked_questions,
    offered_question,
)
from alphalattice.kernel.door import AnsweredQuestion, DoorRefusal, question_key
from alphalattice.kernel.execution import EVENTS
from alphalattice.protocols.actor_execution.answers import (
    AgentRun,
)
from alphalattice.protocols.actor_execution.contracts import AgentExecutionBinding

if TYPE_CHECKING:
    from alphalattice.control.product_host.composition.committee import Floor
    from alphalattice.control.product_host.composition.published_day import PublishedDay
    from alphalattice.control.product_host.composition.research_history import ResearchHistory
    from alphalattice.interface.local_application.person_report import Language


_ASKED_BY_THEIR_OWNER = frozenset({"COMMITTEE_DAILY_ASK", "GOAL_OPEN"})
"""Operations whose owner puts only the questions no answer of the person's already covers."""

_MEASURED_BY_SECTOR = frozenset(
    {
        "EXPERIMENT_CONTROLS",
        "EXPERIMENT_PLAN",
        "FEATURE_TRIAL",
        "MODEL_TRAINING_INPUT_PLAN",
        "RESEARCH_STRATEGY_CONTROLS",
        "RESEARCH_STRATEGY_PLAN",
    }
)
"""Where a study or a trained strategy begins: each measures a company against its sector."""


def _over_the_whole_list() -> dict[str, object]:
    """The call that asks a factor or a sign of a list of any size: its command's own example."""
    shown = runtime_json(REQUESTS_RESOURCE)["commands"]["analyze table"]["example"]
    return {"operation": "ANALYZE_TABLE", **shown["fields"]}


class PortfolioOperationsDispatch(_PortfolioOperationsCore):
    """One request's execution: delivery, observation, memory and the Host's own operations."""

    __slots__ = ()

    def execute(
        self,
        request: PortfolioResearchOperationRequest,
        *,
        caller: OperationCaller = "HUMAN",
        agent_execution: AgentExecutionBinding | None = None,
    ) -> dict[str, object]:
        """Run one submitted operation and return any writer refusal against that request."""
        try:
            answer = self._serve(request, caller=caller, agent_execution=agent_execution)
        except GateBusy as error:
            holder = error.holder or {}
            answer = {
                **refused(error.code),
                "blocking_operation": holder.get("operation"),
                "blocking_task_id": holder.get("task_id"),
            }
        if refusal_code(answer) == GateBusy.code:
            return self._writer_busy(request, answer)
        return while_its_task_runs(answer)

    def _writer_busy(
        self, request: PortfolioResearchOperationRequest, answer: dict[str, object]
    ) -> dict[str, object]:
        """Offer a bounded Task read, then the client's own operation in its JSON form."""
        if "blocking_operation" in answer:
            operation = answer.pop("blocking_operation")
            task_id = answer.pop("blocking_task_id", None)
        else:
            holder = self.workspace_session.mutation_gate.holder() or {}
            operation, task_id = holder.get("operation"), holder.get("task_id")
        next_requests: dict[str, object] = {}
        if isinstance(task_id, str):
            with suppress(ValueError):
                task = str(UUID(task_id))
                next_requests["wait"] = {"operation": "STATUS", "task_id": task, "wait_seconds": 20}
                answer["blocking_task_id"] = task
        if isinstance(operation, str):
            answer["blocking_operation"] = operation
        again = PortfolioOperationsRecovery._normalized_operation_request(request)
        if request.recovery_task_id is not None:
            again["recovery_task_id"] = str(request.recovery_task_id)
            again["recovery_task_hash"] = request.recovery_task_hash
        next_requests["again"] = again
        return {
            **answer,
            "detail": worded("workspace_context.writer_busy_detail"),
            "message_id": "workspace_context.writer_busy_detail",
            "next_action": "WAIT_FOR_TASK"
            if "wait" in next_requests
            else "ASK_THE_SAME_QUESTION_AGAIN",
            "next_requests": next_requests,
        }

    def _serve(
        self,
        request: PortfolioResearchOperationRequest,
        *,
        caller: OperationCaller,
        agent_execution: AgentExecutionBinding | None,
    ) -> dict[str, object]:
        """A keyed answer's one deadline bounds every gate wait it meets."""
        if self.workspace_manifest.purpose == "TRYOUT" and request.operation in {
            "PORTFOLIO_READBACK",
            "REPORT",
            "EXPORT",
        }:
            return worded_refusal({"status": "REFUSED", "failure_code": "tryout.no_book"})
        if self.workspace_manifest.purpose == "TRYOUT" and (
            request.operation.endswith(("_ACTIVATE", "_DEACTIVATE"))
            or request.operation
            in {"STRATEGY_ACTIVATE_RUN", "RUN", "PORTFOLIO_UPDATE_RUN", "RESEARCH_UPDATE_RUN"}
        ):
            return worded_refusal({"status": "REFUSED", "failure_code": "tryout.write_refused"})
        if request.operation == "REFLECTION_READ":
            with self.dispatcher.serving_request(resume_writer=False):
                return self._execute(request, caller=caller, agent_execution=agent_execution)
        if caller == "EXTERNAL_AUTOMATION" and request.operation == "HOST_STOP":
            # Shutdown needs the process and its Activity log, even while its workspace is lent.
            with self.dispatcher.serving_request(resume_writer=False):
                return self._execute_observed(
                    request,
                    caller=caller,
                    agent_execution=agent_execution,
                    process_stop=self._host_stop,
                )

        def run() -> dict[str, object]:
            if request.operation in _MEASURED_BY_SECTOR and self._list_has_small_sectors():
                return worded_refusal(
                    {
                        "status": "REFUSED",
                        "failure_code": "research_authoring.list_too_small",
                        "next_requests": {"table": _over_the_whole_list()},
                        "next_commands": self.judge_task.instead_of_a_study(),
                    }
                )
            answer = self._execute_request(request, caller=caller, agent_execution=agent_execution)
            return named_books(answer, self._packages, request.strategy_package_id)

        with self.dispatcher.serving_request():
            if request.operation in {
                "ANALYST_READS",
                "ANALYST_READS_SET",
                "COMMITTEE_DAILY_ASK",
                "COMMITTEE_DAILY_SET",
                "DECISION_ANSWER",
                "NETWORK_ACCESS_SET",
            }:
                # A new offer can replace the pending question only after its answer settles, and
                # a waiting agent reads the answer only once its owner has written it.
                with self.goals.store.decisions.answering:
                    return self._deliver_questions(request, run(), caller)
            if request.operation == "AGENT_ANSWER_SUBMIT" and request.committee_key is not None:
                from .host_answer_submission import answer_deadline  # lazy: a keyed agent answer

                with request_deadline(answer_deadline()):
                    return self._deliver_questions(request, run(), caller)
            return self._deliver_questions(request, run(), caller)

    def _list_has_small_sectors(self) -> bool:
        """Whether the workspace's list stands with sectors no figure is measured against."""
        listed = MarketDataRepository(
            self.workspace_session.workspace
        ).current_quality_filtered_research_manifest(market_profile_id=LIST)
        return listed is not None and listed.has_small_sectors

    def _deliver_questions(
        self,
        request: PortfolioResearchOperationRequest,
        answer: dict[str, object],
        caller: OperationCaller,
    ) -> dict[str, object]:
        """Queue the catalog's actual questions and keep the existing answer projection."""
        if request.operation == "PENDING_DECISIONS":
            return answer  # a question read again, which its asking queued
        proposed = answer.get("person_questions")
        if not proposed:
            return answer
        if request.operation not in _ASKED_BY_THEIR_OWNER and isinstance(proposed, list):
            from .person_answers import unanswered  # lazy: only an answer that asks the person

            answer = unanswered(cast(Any, self), proposed, answer)
            if not (proposed := answer.get("person_questions")):
                return answer
        provenance = REQUEST_PROVENANCE.get()
        # Interactive CLI and loopback requests can ask without an agent session.
        attended = caller != "SERVICE_AUTOMATION"
        queued: list[tuple[str, dict[str, Any], str | None]] = []
        for question in asked_questions(request.operation, proposed):
            road_id = None
            if question["code"] == ANALYST_READS_QUESTION:
                from .roads import ROAD_STEP  # lazy: only a review can ask this question

                if road_step := ROAD_STEP.get():
                    road_id = road_step.road_id
            # A goal's opening asks for the goal it opened, which its relay then names.
            attributed = answer.get("attributed_goal_id") or (
                answer.get("goal_id") if request.operation == "GOAL_OPEN" else None
            )
            kept = {**question, **({"road_id": road_id} if road_id else {})}
            if provenance is not None and provenance.vendor:
                kept["vendor"] = provenance.vendor  # the asker is a vendor's session, not an id
            key = question_key(
                question["code"],
                str(attributed) if attributed else (provenance.goal_id or "") if provenance else "",
                (provenance.session or "") if provenance else "",
                road=analyst_question_scope(kept),
            )
            if provenance is not None and provenance.answers and not provenance.relayed:
                # A click on terms that have moved since asks it again in the same place.
                for each in self.goals.store.decisions.asked(provenance.answers):
                    if each.code == question["code"]:
                        key = question_key(each.code, each.goal, each.session)
                        kept |= {"vendor": each.vendor} if each.vendor else {}
            # The opening and the sized offer answer the same operation, under separate keys.
            operation = (
                "ANALYST_READS" if question["code"] == ANALYST_READS_QUESTION else request.operation
            )
            queued.append((operation, kept, key))
        if not queued:
            return answer
        if request.operation == "COMMITTEE_DAILY_ASK":
            if not attended:
                return refused("door.person_unavailable")
            if provenance is None or not provenance.vendor or not provenance.session:
                return worded_refusal(refused("person_confirmation.session_required"))
            ((_, question, _),) = queued
            issued_id = self.goals.ask_daily(question, provenance.session)
            asked = offered_question(question, issued_id, on_the_page=self.page_open())
            return {**answer, "person_questions": [asked]}
        try:  # one request's questions, in one write
            offered = self.goals.store.decisions.ask_all("question", queued, attended=attended)
        except DoorRefusal as error:
            if not attended:
                return refused(error.failure_code)
            if refusal_code(answer) is None:
                raise
            return answer
        on_page = provenance is not None and provenance.session is not None and self.page_open()
        # A first use goes on under its delegation; any other question stops its asker.
        goes_on = request.operation == "GOAL_OPEN"
        for (_, question, _), decision in zip(queued, offered, strict=True):
            if question["code"] == ANALYST_READS_QUESTION and not question.get(
                "first_use_analyst_question"
            ):
                from .evidence_review_bundles import analyst_reads_offer  # lazy: a review offer

                return {
                    **answer,
                    **analyst_reads_offer(
                        {**question, "question_id": str(decision.id)}, on_the_page=on_page
                    ),
                }
        # The opening's relay names the issued question even if a sized offer appears later.
        issued = {
            question["code"]: str(d.id) for (_, question, _), d in zip(queued, offered, strict=True)
        }
        if not issued or not isinstance(proposed, list):
            return answer
        if request.opening_asks:  # only past the write above: a stop before it asked nothing
            store, now = self.goals.store, self.goals.clock().isoformat()
            opening = UUID(str(answer["goal_id"]))
            issues = store.issue_opening(opening, tuple(issued.values()), now)
            answer = {**answer, "opening_asks": issues}
        return {
            **answer,
            "person_questions": [
                offered_question(item, issued[item["code"]], on_the_page=on_page, goes_on=goes_on)
                if isinstance(item, dict) and item.get("code") in issued
                else item
                for item in proposed
            ],
        }

    def _standing_consent(
        self, request: PortfolioResearchOperationRequest, current: EvidenceSourceConsent
    ) -> dict[str, object] | None:
        """Read back only the person's budget whose requested fields still match."""
        if not current.matches_person_budget(
            request.evidence_documents_per_issuer,
            request.evidence_total_documents,
            request.evidence_total_bytes,
        ):
            return None
        return {
            **self._evidence_consent(current),
            "detail": worded(
                "evidence_review.consent_in_force_since", slots={"at": current.granted_at}
            )
            if current.granted_at
            else worded("evidence_review.consent_in_force"),
        }

    def _standing_answer(
        self, request: PortfolioResearchOperationRequest
    ) -> dict[str, object] | None:
        """The person's own setting where it already is what this repeated yes asks for: read
        back, with nothing recorded again. None where it differs or the request sets no setting."""
        workspace = self.workspace_session.workspace
        if request.operation == "EVIDENCE_CONSENT_SET":
            return self._standing_consent(request, evidence_source_consent(workspace))
        if request.operation == "NETWORK_ACCESS_SET":
            access = standing_access(**self._network(), enabled=request.network_enabled)
            answer = None if access is None else access.body()
        elif request.operation == "COMMITTEE_DAILY_SET":
            from . import committee  # lazy: this answer reads the committee's setting

            answer = committee.standing_daily(workspace, enabled=request.committee_daily_enabled)
        elif request.operation == "ANALYST_READS_SET":
            from .evidence_review_bundles import standing_reads  # lazy: a repeated yes

            answer = standing_reads(
                workspace, request.analyst_reads_mode, request.analyst_reads_bundles
            )
        else:
            return None
        return answer and {**answer, "detail": worded("person_confirmation.already_stands")}

    def _yes_in_turn(
        self,
        request: PortfolioResearchOperationRequest,
        provenance: RequestProvenance | None,
        execute: Callable[[PortfolioResearchOperationRequest], dict[str, object]],
    ) -> dict[str, object] | None:
        """A yes an agent relays by its question alone, where that yes is several requests: each
        goes in order as that relay's own, so its owner checks and records it as one sent by
        itself, up to the first refused; one admitted before is not sent again. None for any
        other answer."""
        said = request.person_confirmation
        if request.operation != "DECISION_ANSWER" or said is None:
            return None
        asked = next(iter(self.goals.store.decisions.asked(str(request.decision_id))), None)
        if asked is None or request.decision_answer != "approve":
            return None
        requests = yes_requests(asked.code, asked.request)
        if not requests or not self.goals.asked(asked, provenance):
            return None
        words, typed = asked.request["words"], said.shown or said.question
        shown = None if typed in (words, asked.request["words_zh"]) else typed
        given = said.model_copy(
            update={"question": words, "shown": shown, "question_code": asked.code}
            | {"question_id": asked.id}
        )
        for each in requests:
            decision = decision_hash(each)
            relay = PortfolioResearchOperationRequest(
                **each, person_confirmation=given.model_copy(update={"decision_hash": decision})
            )
            body = (
                self._standing_answer(relay) if decision in asked.request.get("used", ()) else None
            ) or execute(relay)
            if refusal_code(body) is not None:
                return body
        return {
            "status": "DECISION_ANSWERED",
            "decision_id": asked.id,
            "decision_answer": request.decision_answer,
            "question_code": asked.code,
            "road": "conversation",
            **({"attributed_goal_id": asked.goal} if asked.goal else {}),
        }

    def _stopped_in_words(
        self,
        request: PortfolioResearchOperationRequest,
        provenance: RequestProvenance | None,
        execute: Callable[[PortfolioResearchOperationRequest], dict[str, object]],
    ) -> dict[str, object]:
        """The person's stop, by their own words that an agent relays. It answers no question, so
        it needs none, nor a goal or a session of their asker's, and it is taken however often it
        is said: the network's owner writes it as it writes their own act in Settings."""
        assert request.person_confirmation is not None
        try:
            document = {field.name: getattr(request, field.name) for field in fields(request)}
            persons_words(document, request.person_confirmation)
        except ValueError as error:
            return self._relay_refusal(error)
        own = replace(
            provenance or RequestProvenance(), delegation=None, relayed=True, answers=None
        )
        scope = REQUEST_PROVENANCE.set(own)
        try:
            return worded_refusal(execute(request), **self._network())
        finally:
            REQUEST_PROVENANCE.reset(scope)

    def _relay_refusal(self, error: ValueError) -> dict[str, object]:
        """Word a relay refusal, including the Goal owner's offered continuation."""
        code = public_failure(error, "person_confirmation.refused")
        relay = getattr(error, "relay", None)
        return worded_refusal(
            {
                "status": "REFUSED",
                "failure_code": code,
                "refused": code,
                **({"next_requests": {"relay": relay}} if relay else {}),
                **getattr(error, "recovery", {}),
            },
            **self._network(),
        )

    def _execute_request(
        self,
        request: PortfolioResearchOperationRequest,
        *,
        caller: OperationCaller,
        agent_execution: AgentExecutionBinding | None,
    ) -> dict[str, object]:
        """Run one operation, recorded under the open goal it works for, if any (OP13).

        A request works for the goal its client names, else for the goal its agent session
        took; a recorded operation is then kept in the goal's record, and its activity rows
        name the goal. Reads and the goal's own operations are never attributed.
        """
        provenance = REQUEST_PROVENANCE.get()
        if provenance is not None and provenance.lead_step:
            if not self.goals.covers_lead_step(request):
                return worded_refusal(refused("goal.lead_step_not_covered"))
            if request.operation != "ROAD_RUN":  # whose review it runs is read at its road
                # Judged once, as it arrives: what the Host sends to serve it is the Host's own.
                scope = REQUEST_PROVENANCE.set(replace(provenance, lead_step=False))
                try:
                    return self._execute_request(
                        request, caller=caller, agent_execution=agent_execution
                    )
                finally:
                    REQUEST_PROVENANCE.reset(scope)
        sentence = None
        if request.operation != "GOAL_OPEN":  # whose own opening keeps it
            # Kept with its work alone: no answer, refusal or record after this is handed it.
            sentence, request = request.person_sentence, replace(request, person_sentence=None)
        if caller != "HUMAN":
            run = partial(self._execute_request, caller=caller, agent_execution=agent_execution)
            if (answered := self._yes_in_turn(request, provenance, run)) is not None:
                return answered
        if caller != "HUMAN" and says_stop(request):
            return self._stopped_in_words(
                request, provenance, partial(self._execute_observed, caller=caller)
            )
        try:
            request, issued_key = self.goals.identify_relay(
                request, caller, provenance, self.roads.asks
            )
        except ValueError as error:
            return self._relay_refusal(error)
        confirmation = request.person_confirmation
        daily = request.operation in {"COMMITTEE_DAILY_ASK", "COMMITTEE_DAILY_SET"}
        completed = None
        try:
            if request.operation == "COMMITTEE_DAILY_SET" and caller != "HUMAN":
                goal = self.goals.attributed_goal(
                    provenance, request=request, issued_key=issued_key
                )
            elif (
                request.operation in WORKSPACE_SETTINGS
                or request.operation.startswith("GOAL_")
                or not research_operation(request.operation)
            ):
                goal = None
            else:
                goal = self.goals.attributed_goal(provenance)
            if goal is not None and goal.state == "COMPLETE":
                completed, goal = goal, None
            member = False
            if request.operation in {
                "AGENT_BUNDLE_PREPARE",
                "COMMITTEE_SUBMIT",
                "AGENT_ANSWER_SUBMIT",
            }:
                from . import committee  # lazy: these requests can carry a committee membership

                bundle_reference = None
                if (
                    request.operation == "AGENT_ANSWER_SUBMIT"
                    and request.committee_key is not None
                    and request.bundle_directory is not None
                    and self.review is not None
                ):
                    from .evidence_review_bundles import (  # lazy: keyed review answers
                        EvidenceReviewBundles,
                    )

                    bundle = EvidenceReviewBundles(self.review).agent_bundle(
                        request.bundle_directory
                    )
                    bundle_reference = None if bundle is None else bundle.record_hash
                member, goal = committee.member_goal(
                    self.goals.store,
                    request,
                    goal,
                    provenance,
                    self.goals.clock(),
                    bundle_reference=bundle_reference,
                )
            if goal is None and opens_goal(request.operation, provenance, member=member):
                goal = self._open_session_goal(request.operation, provenance, sentence)
            elif goal is not None and sentence is not None:
                self._observe(partial(goal_opening.asked_later, goal, sentence, caller))
            if not daily and not request.operation.startswith("GOAL_"):
                # Before the work, which may deliver to the Session's binding (AUTOBIND).
                self._autobind(provenance, goal)
                self._name_goal(provenance, goal)
            if goal is not None and caller != "HUMAN":
                told = goal_opening.before_a_try(self.goals.store, request.operation, goal, caller)
                if told is not None:
                    return worded_refusal(told, **self._network())
        except ValueError as error:
            # A request naming a goal it cannot count toward is refused before it runs.
            code = public_failure(error, "goal.refused")
            return worded_refusal(
                {
                    "refused": code,
                    "next_action": "NAME_AN_OPEN_GOAL_OR_NONE",
                    **goal_refusal(
                        error,
                        request,
                        attributed_goal_id=provenance.goal_id if provenance else None,
                    ),
                }
            )
        try:
            relayed = self.goals.relayed(
                request, caller, completed or goal, provenance, self.roads.asks
            )
        except ValueError as error:
            if str(error).startswith(
                "person_confirmation.already_used:"
            ) or self.goals.answered_alike(request, provenance):
                standing = self._standing_answer(request)
                if standing is not None:
                    return standing
            return self._relay_refusal(error)
        if daily and goal is not None and (caller == "HUMAN" or relayed is not None):
            # A Daily reply can name a Session's Goal only after its authority is checked.
            self._autobind(provenance, goal)
            self._name_goal(provenance, goal)
        if goal is None and relayed is None:
            # Every refusal leaves with its words and a way on (OP4).
            answered = worded_refusal(
                _carried(
                    self._execute_observed(request, caller=caller, agent_execution=agent_execution),
                    request,
                )
                | goal_opening.question_not_kept(None, sentence),
                **self._network(),
            )
            if request.operation == "RUN":
                self.goals.offer_first_use_recovery(answered, goal=completed)
            elif request.operation == "STATUS":
                submitter = answered.get("submitted_by")
                goal_id = submitter.get("goal_id") if isinstance(submitter, Mapping) else None
                if goal_id is None or isinstance(goal_id, str):
                    self.goals.offer_first_use_recovery(
                        answered, goal_id=goal_id, task_id=request.task_id
                    )
            if request.operation.startswith("GOAL_"):
                # After a goal's own operation, so the bound fact is filed under it.
                held = None
                if request.operation in {"GOAL_OPEN", "GOAL_TAKE"}:
                    with suppress(Exception):
                        held = self.goals.attributed_goal(provenance)
                self._autobind(provenance, held)
                self._name_goal(provenance, held)
            return answered
        # A person's exact grant is its own authority, so the goal's stands aside for it.
        own = goal if relayed is None and request.data_issue_grant_hash is None else None
        delegation = None if own is None else self.goals.delegation(own, request.operation, caller)
        analyst_question = relayed.get("analyst_question") if relayed else None
        limit = None
        if isinstance(analyst_question, Mapping):
            limit = AnalystReadLimit.from_question(analyst_question)
        elif request.operation == "ANALYST_READS_SET" and relayed:
            limit = daily_reading_limit(cast(Any, goal or completed).goal_id)
        scope = REQUEST_PROVENANCE.set(
            replace(
                provenance or RequestProvenance(),
                goal_id=None if goal is None else str(goal.goal_id),
                delegation=delegation,
                relayed=relayed is not None,
                analyst_read_limit=limit,
                answers=cast(str | None, relayed.get("question_id")) if relayed else None,
            )
        )
        body: dict[str, object] = {"refused": "person_confirmation.refused"}
        road_id = relayed.get("road_id") if relayed is not None else None
        # The road question the relay answers: named by its id, or the one its words fit.
        question_id = relayed.get("question_id") if relayed is not None else None
        held_question = (
            self.roads.hold_person_question(str(road_id), question_id)
            if road_id and question_id
            else nullcontext()
        )
        try:
            with held_question as current, self._while_open(goal, request):
                if road_id and question_id and current is None:
                    body = refused("person_confirmation.analyst_offer_changed")
                else:
                    # The observer records the actual executor; delegation supplies authority
                    # only when the existing dispatcher checks the person's step.
                    body = self._execute_observed(
                        request,
                        caller=caller,
                        agent_execution=agent_execution,
                    )
                if (
                    relayed is not None
                    and refusal_code(body) is None
                    and confirmation is not None
                    and confirmation.question_code == ANALYST_READS_QUESTION
                ):  # a coded question's relay was settled where it was admitted (`reserve_relay`)
                    assert provenance is not None and goal is not None
                    key = relayed.get("question_key") or question_key(
                        confirmation.question_code, str(goal.goal_id), provenance.session or ""
                    )
                    self.goals.store.decisions.settle_question(
                        str(key),
                        request.operation,
                        confirmation.words,
                        at=str(relayed["relayed_at"]),
                        asked=str(relayed["question"])  # its registered words, however asked
                        if request.operation == "ANALYST_READS_SET"
                        else None,
                        choice=request.analyst_reads_mode,
                    )
                    if (
                        current is not None
                        and provenance.analyst_dispatch
                        and request.operation == "ANALYST_READS_SET"
                        and request.analyst_reads_mode == "SUBAGENTS"
                        and question_id
                        and request.analyst_reads_bundles is not None
                    ):
                        body.update(
                            self.roads.dispatch_accepted_analysts(
                                current,
                                str(question_id),
                                request.analyst_reads_bundles,
                                provenance.vendor,
                            )
                        )
        finally:
            REQUEST_PROVENANCE.reset(scope)
            if relayed is not None and refusal_code(body) is not None:
                # A refused decision did not use the person's yes, nor settle its question.
                self.goals.store.release_relay(str(relayed["key"]), _claimed(relayed, confirmation))
            elif question_id:
                EVENTS.publish(("question", str(question_id)))
        missing = goal_opening.question_not_kept(goal, sentence)
        if goal is not None:
            place = self._observe(
                lambda: self.goals.attribute(
                    goal, request, body, provenance, delegation=delegation, relayed=relayed
                )
            )
            if place is not None:
                missing |= goal_opening.question_missing(
                    self.goals.store, request.operation, goal, place
                )
            self._settle_first_use(goal)
            body = self.goals.resume_decided(
                goal, request, body, lambda r: self.execute(r, caller=caller)
            )
            body = {**body, "attributed_goal_id": str(goal.goal_id)}
        answer = worded_refusal(_carried(body, request) | missing, **self._network())
        if request.operation in {"RUN", "STATUS"}:
            self.goals.offer_first_use_recovery(
                answer, goal=goal or completed, task_id=request.task_id
            )
        return answer

    def _while_open(
        self, goal: Goal | None, request: PortfolioResearchOperationRequest
    ) -> AbstractContextManager[None]:
        """Let this request admit a new Task only while the goal it counts toward is open, as the
        unit that admits it finds it: a goal closed since the request came takes no work. A Task
        admitted before goes on."""
        if goal is None or goal.state != "OPEN":
            return nullcontext()

        def check() -> None:
            head = self.goals.store.head(goal.goal_id)
            if head is None or head.state != "OPEN":
                error = ValueError("goal.closed_open_a_follow_up")
                raise AdmissionRefused(
                    str(error),
                    answer=goal_refusal(error, request, attributed_goal_id=str(goal.goal_id)),
                )

        tasks = self.workspace_session.task_control_registry
        guarded: AbstractContextManager[None] = tasks.check_new_admission(check)
        return guarded

    def _execute_observed(
        self,
        request: PortfolioResearchOperationRequest,
        *,
        caller: OperationCaller = "HUMAN",
        agent_execution: AgentExecutionBinding | None = None,
        process_stop: Callable[[], dict[str, object]] | None = None,
    ) -> dict[str, object]:
        """Observe the actual caller and checked relay; domain owners keep authority.

        Answers/errors leave unchanged; observer failures are counted and isolated.
        """

        observer = self.observer
        provenance = REQUEST_PROVENANCE.get()
        # A Goal note's owner records the caller and checks its relay itself.
        authority = (
            "HUMAN"
            if provenance is not None
            and (provenance.delegation or (provenance.relayed and request.operation != "GOAL_NOTE"))
            else caller
        )
        span = (
            None
            if observer is None
            else self._observe(
                lambda: observer.entered(
                    request, caller=caller, relayed=bool(getattr(provenance, "relayed", False))
                )
            )
        )
        operation_scope = _CURRENT_OPERATION.set(span)
        try:
            if process_stop is not None:
                body = process_stop()
            elif isinstance(recovery := self._recovery_context(request), dict):
                body = recovery
            else:
                # Prove each lifecycle admission and Evidence record once per operation.
                from alphalattice.investment.alpha_research.scores import (  # lazy: first call
                    model_renewal,
                )

                execution_request = (
                    request
                    if recovery is None
                    or request.operation in {"DATA_UPDATE_PLAN", "WORKSPACE_PREPARE_PLAN"}
                    else replace(request, recovery_task_id=None, recovery_task_hash=None)
                )
                with (
                    spans.requested() as spent,
                    edge_proof(request.operation),
                    source_role_acquisition(fresh=True),
                    verified_model_read_scope(),
                    model_renewal.verified_lifecycle_admissions(),
                    verified_study_evidence(),
                    verified_evidence_records(),
                    trial_reads_once(),
                ):
                    body = typed_failures(
                        self._execute_within_memory(
                            execution_request,
                            caller=authority,
                            agent_execution=agent_execution,
                            direct_person=caller == "HUMAN",
                        )
                    )
                if span is not None and (rows := spent.rows()):
                    span.spans = [  # the largest first, bounded for the return's inline payload
                        {key: row[key] for key in row if key != "origin"} for row in rows[:8]
                    ]
                if recovery is not None:
                    source, declaration, is_preview, normalized = recovery
                    body = (
                        self._recovery_preview_answer(source, declaration, body)
                        if is_preview
                        else self._recovery_admission_answer(source, normalized, body)
                    )
        except BaseException as error:
            if isinstance(error, GateBusy):
                name_gate_holder(error.holder)
                holder = error.holder or {}
                body = {
                    **refused(error.code),
                    "blocking_operation": holder.get("operation"),
                    "blocking_task_id": holder.get("task_id"),
                }
            elif isinstance(error, TaskRecordAuthorityError):
                body = {
                    **refused("task_control.database_authority_unreadable"),
                    "refusals": [
                        task_record_refusal(task_id) for task_id in error.refused_task_ids
                    ],
                    "next_requests": {
                        "workspace": {"operation": "WORKSPACE_SHOW"},
                        "backups": {"operation": "WORKSPACE_BACKUPS"},
                    },
                }
            elif isinstance(error, TaskQueueHeadAuthorityError):
                body = self.task_queue_authority_refusal(error)
            elif isinstance(error, TaskNotFoundError) and (
                (
                    error.task_id == request.task_id
                    and request.operation in {"STATUS", "TASK_RECOVERY", "CANCEL", "RECOVER"}
                )
                or (
                    error.task_id == request.recovery_task_id
                    and request.recovery_task_id is not None
                )
            ):
                body = task_absent(error.task_id)
            else:
                code = owner_failure_code(error)
                if observer is not None and span is not None:
                    failure = error
                    self._observe(lambda: observer.failed(span, failure))
                if observer is not None and code is not None:
                    raised = code
                    self._observe(
                        lambda: observer.refused(request.operation, raised, caller=caller)
                    )
                # Observation keeps the original transport exception.
                _CURRENT_OPERATION.reset(operation_scope)
                raise
        return cast(
            dict[str, object],
            finish_observation(self, observer, span, request, body, caller, operation_scope),
        )

    def _observe(self, step: Callable[[], _Observed]) -> _Observed | None:
        """One observer step. Its failure is a fact about the observer, kept here."""

        try:
            return step()
        except Exception as error:
            self.observer_failures += 1
            self.last_observer_failure = type(error).__name__
            return None

    def _execute_within_memory(
        self,
        request: PortfolioResearchOperationRequest,
        *,
        caller: OperationCaller,
        agent_execution: AgentExecutionBinding | None,
        direct_person: bool,
    ) -> dict[str, object]:
        """A heavy plan's answer with its resource estimate; a heavy run refused before
        admission when its estimated peak exceeds the machine's available memory."""

        gate = gate_for(self.workspace_session.workspace)
        plan_hash = (
            request.experiment_plan_hash
            or request.update_plan_hash
            or request.preparation_plan_hash
        )
        action = partial(
            self._execute,
            request,
            caller=caller,
            agent_execution=agent_execution,
            direct_person=direct_person,
        )
        try:
            with (
                gate_subject(request.operation, request.task_id),
                gate.check_run_admission(
                    request.operation, plan_hash, self.workspace_session.task_control_registry
                ),
            ):
                body = (
                    self.dispatcher._admit(action) if request.operation == "RECOVER" else action()
                )
        except AdmissionRefused as error:
            answer: dict[str, object] | None = error.answer
            if answer is None:
                raise
            return answer
        gate.plan_answered(request.operation, body)
        task_id = body.get("task_id")
        if isinstance(task_id, str):
            gate.task_admitted(request.operation, plan_hash, task_id)
        return disclosed(body, request.operation, self._network)

    def _delivery_export(
        self, request: PortfolioResearchOperationRequest, caller: OperationCaller
    ) -> dict[str, object]:
        """Export dated sealed disclosures."""
        from .research_delivery import export_research_delivery  # lazy: numpy, for an export only

        if request.update_task_id is not None:
            task, now = str(request.update_task_id), self.dispatcher.clock()
            self._file_floor(task, now)
            return self._update_export(request, now, caller)
        return export_research_delivery(
            workspace=self.workspace_session.workspace,
            request=request,
            experiments=self.experiments,
            review=self.review,
            caller=caller,
        )

    def _update_export(
        self, request: PortfolioResearchOperationRequest, now: datetime, caller: OperationCaller
    ) -> dict[str, object]:
        """A date's published positions and the review's standing for that day."""
        from . import committee, evidence_review_application  # lazy: a dated delivery
        from .research_delivery import export_update_delivery  # lazy: numpy, for an export only

        parts = self._export_parts(request, now)
        exported = export_update_delivery(**parts)
        readback = parts["readback"]
        named = readback["review_selector"]["update_publication_hash"]
        shown = evidence_review_application.say_which_day_was_reviewed(
            readback.get("update") or {}, named, exported
        )
        if shown is not exported:
            return shown
        return committee.delivery_completed(
            self.goals, str(request.update_task_id), exported, caller
        )

    def _export_parts(
        self,
        request: PortfolioResearchOperationRequest,
        now: datetime,
        day: PublishedDay | None = None,
    ) -> dict[str, Any]:
        parts = self._delivery_parts(request, now, day=day)
        sealed = parts["readback"]["publication"]["checkpoint_hash"]
        data_issues = self.data_issues

        def read_data_decisions(**recorded: Any) -> dict[str, Any] | None:
            from ....investment.portfolio_strategy_lab.application import (  # lazy: for reports
                decision_updates,
            )

            assert self.updates is not None
            publication = decision_updates.PortfolioUpdatePublication.model_validate(
                parts["readback"]["publication"]
            )
            return cast(
                dict[str, Any] | None,
                data_issues.rule_decisions(
                    manifest_revision=self.updates.publication_manifest_revision(publication),
                    **recorded,
                ),
            )

        return {
            "workspace": self.workspace_session.workspace,
            **parts,
            "strategy": getattr(self._research_history().checkpoint(sealed), "name", None),
            "read_data_decisions": read_data_decisions,
            "read_left_out": data_issues.left_out,
            "read_index": None if (data := self.data_update) is None else data.index_notes,
        }

    def day_report(
        self, request: PortfolioResearchOperationRequest, reader: Language | None = None
    ) -> str:
        """The page an export of a date gives now, for the Workbench to show its `reader`.

        A read: it files no floor and completes no goal, as the export does beside its page, and
        it takes the day and its review as they were published, which the export proves whole.
        """
        from ....oversight.chief_risk_officer.decision import (  # lazy: saved book selector
            book_evidence,
        )
        from .research_delivery import delivery_page  # lazy: numpy, for a page only

        with self.dispatcher.serving_request(), verified_evidence_records():
            day = self._published_day(
                book_evidence.BookSelector(
                    update_task_id=request.update_task_id,
                    update_publication_hash=request.update_publication_hash,
                    position_basis=request.position_basis,
                ),
                every_record=True,
            )
            return delivery_page(
                reader=reader, **self._export_parts(request, self.dispatcher.clock(), day)
            )

    def _research_history(self) -> ResearchHistory:
        """The workspace's History over its present owners."""
        from .research_history import ResearchHistory  # lazy: research history requested

        return ResearchHistory(
            self.workspace_session,
            lambda: self.experiments,
            self.portfolio_pipeline,
            lambda: self.updates,
            lambda: self.research_updates,
            self.review_artifacts
            if self._review is None
            else self._review.review_publications.store,
        )

    def _delivery_parts(
        self,
        request: PortfolioResearchOperationRequest,
        now: datetime,
        positions: Callable[..., dict[str, object]] | None = None,
        floor: Callable[[str, str], Floor | None] | None = None,
        day: PublishedDay | None = None,
    ) -> dict[str, Any]:
        """What a date's delivery is composed from, for its export and for Today's read, which
        takes its positions alone (`position_rows`), since its first screen reads no Risk, carries
        the floors it has read (`floor`), and reads the date as it was published (`day`)."""
        from . import committee  # lazy: this operation reads the committee
        from .day_facts import day_put_off  # lazy: the modules a day's own read is made with
        from .research_delivery import score_names  # lazy: numpy, for a delivery only

        assert request.update_task_id is not None
        task, named = str(request.update_task_id), str(request.update_publication_hash)
        readback = (
            self._read_review_update(request.update_task_id, named, floor=floor)
            if day is None
            else dict(day.update)  # its book reads the same one
        )
        context = cast(dict[str, Any] | None, readback.get("committee_context"))
        stood = None
        if context:
            stood = floor(task, named) if floor else committee.floor_of(self.goals.store, task)
        before: dict[str, str] = {}
        carried: set[str] = set()
        rows = (
            self._positions(
                readback,
                committee_context=context,
                before=before,
                day=day,
                position_at=datetime.fromisoformat(
                    cast(dict[str, str], readback["publication"])["published_at"]
                ),
            )
            if positions is None
            else positions(readback, before=before, carried=carried, now=now)
        )
        review = self.review
        return {
            "request": request,
            "readback": rows,
            "review": review,
            "committee": None if stood is None else committee.commentary(stood, now),
            "goal_store": self.goals.store,
            "floor": stood,
            "companies": company_names(
                self.workspace_session.workspace, None if review is None else review.registry
            ),
            "scores": score_names(self._packages.get(str(readback.get("strategy_package_id")))),
            "before": before,
            "carried": carried,
            "put_off": day_put_off(self, rows),
            "read_update": partial(self._read_review_update, floor=floor),
            "day": day,
        }

    def _execute_goal(
        self, request: PortfolioResearchOperationRequest, caller: OperationCaller
    ) -> dict[str, object]:
        """Route goal operations and preserve their named refusals."""
        try:
            opens = is_first_use((request.goal_declaration or {}).get("kind"))
            opens = opens and request.operation == "GOAL_OPEN"
            first = self.goals.first_use() if opens else None
            if first is not None and first.state == "OPEN":
                # Past its hours, what its delegation opened closes before a new goal resumes it.
                self._settle_first_use(first)
            answer = self.goals.operate(request, caller, REQUEST_PROVENANCE.get())
            if (
                request.operation == "GOAL_OPEN"
                and (request.goal_declaration or {}).get("kind") == "TRYOUT"
                and answer.get("goal_id")
            ):
                from .tryout_ranking import publish_prepared_tryout_ranking  # lazy: tryout only

                ranking = publish_prepared_tryout_ranking(
                    self.workspace_session.workspace,
                    self.goals.store,
                    goal_id=UUID(str(answer["goal_id"])),
                    tasks=self.preparation.tasks,
                )
                if ranking is not None:
                    answer["tryout_ranking"] = ranking
                    answer["next_requests"] = {
                        **answer.get("next_requests", {}),
                        "evidence": {
                            "operation": "EVIDENCE_PREPARE",
                            "tryout_ranking_hash": ranking["artifact_hash"],
                        },
                    }
            if first is not None and answer.get("goal_id"):
                from .research_update_automation import (  # lazy: a first use opened again
                    resume_first_use_review,
                )

                review = resume_first_use_review(self)
                answer = {**answer, **({"first_use_review": review} if review else {})}
            if request.operation in {"GOAL_SUBMIT", "GOAL_ABANDON"}:
                self.work_notes.owe()  # an end the log holds may be one to send on
                first = self.goals.first_use()
                self._settle_first_use(first or self.goals.store.tryout())
                if (
                    first is not None
                    and first.state != "OPEN"
                    and self._automation is not None
                    and (line := self._automation.said_on()) is not None
                ):
                    answer = {**answer, "daily_update": line}
            return answer
        except ValidationError as error:
            document = {
                "GOAL_OPEN": GoalDeclaration,
                "GOAL_REVISE": GoalDeclaration,
                "GOAL_SUBMIT": GoalEnding,
            }.get(request.operation)
            schema = document.model_json_schema() if document is not None else None
            return {
                "status": "REFUSED",
                **located_failure(error, "goal.document_invalid", schema=schema),
                "next_action": "READ_GOAL_SCHEMA_AND_CORRECT_DOCUMENT",
                "next_requests": {"schema": {"operation": "GOAL_SCHEMA"}},
            }
        except (ValueError, KeyError, OSError) as error:
            return goal_refusal(error, request)

    def _confirmed(
        self,
        request: PortfolioResearchOperationRequest,
        dispatch: Callable[[], dict[str, object]],
    ) -> dict[str, object]:
        """File the explicitly authorized request before entering its domain owner."""
        decisions = self.goals.store.decisions
        kind: Literal["activation", "confirmation"] = (
            "activation"
            if request.operation == "STRATEGY_ACTIVATE_RUN"
            or request.operation.endswith(("_ACTIVATE", "_DEACTIVATE"))
            else "confirmation"
        )
        binding = decision_hash(
            {field.name: getattr(request, field.name) for field in fields(request)}
        )
        decisions.approve_person(kind, request.operation, binding)
        return dispatch()

    def _prepare_operation(
        self, request: PortfolioResearchOperationRequest
    ) -> dict[str, object] | None:
        """Refresh shared inputs before a non-client operation reads them."""
        self._refresh_prepared_inputs()
        try:
            if request.operation in {
                "GOAL_OPEN",
                "GOAL_REVISE",
                "GOAL_ATTACH",
                "GOAL_NOTE",
                "GOAL_TAKE",
                "GOAL_SUBMIT",
                "GOAL_ABANDON",
                "RUN",
                "RECOVER",
                "EXPERIMENT_RUN",
                "EXPERIMENT_PROMOTE",
                "EXPERIMENT_CONTINUE",
                "EXPERIMENT_CURATE",
                "EXPERIMENT_LINK_RISK",
                "EXPERIMENT_FOUNDATION_SEAL",
                "FREEZE",
                "DATA_CHANGE_CONFIRM",
                "DATA_ISSUE_CONFIRM",
                "DATA_ISSUE_DELEGATE",
                "DATA_ISSUE_REVOKE",
                "DATA_ISSUE_REOPEN",
                "DATA_UPDATE_RUN",
                "RESEARCH_INPUT_CONFIRM",
                "MODEL_TRAINING_INPUT_PREPARE",
                "FEATURE_CATALOG_BUILD",
                "FEATURE_TRIAL",
                "RESEARCH_STRATEGY_PREPARE",
                "RESEARCH_STRATEGY_INSTALL",
                "RESEARCH_UPDATE_RUN",
                "RESEARCH_UPDATE_AUTOMATION_CONFIGURE",
                "STRATEGY_SCORE_RUN",
                "STRATEGY_CALIBRATION_RUN",
                "PORTFOLIO_UPDATE_RUN",
            }:
                require_no_pending_cleanup(self.workspace_session.workspace)
        except (StorageRetentionError, StorageInventoryError) as error:
            return {"status": "REFUSED", "failure_code": error.failure_code}
        return None

    def _execute_host(
        self, request: PortfolioResearchOperationRequest, caller: OperationCaller
    ) -> dict[str, object]:
        """Serve operations owned by the Host itself."""
        if request.operation == "PENDING_DECISIONS":
            if request.decision_id is not None:
                from .person_answers import question_read  # lazy: only an agent's wait reads one

                read: dict[str, object] = question_read(cast(Any, self), request, caller)
                return read
            return self.pending_decisions(caller=caller)
        if request.operation == "DECISION_ANSWER":
            assert request.decision_id is not None and request.decision_answer is not None
            if caller != "HUMAN":
                return refused("door.person_required")
            decisions = self.goals.store.decisions
            pending = decisions.pending_plugin_activations(request.decision_id)
            if not pending:
                from .person_answers import answer  # lazy: only the person's own click

                taken: dict[str, object] = answer(cast(Any, self), request)
                return taken
            question = pending[0]
            said = request.person_confirmation
            if said is not None and self._relay(said) and said.question != question.words:
                return refused("person_confirmation.question_words_differ")
            decisions.answer(question, request.decision_answer, by_person=True)
            return {
                "status": "DECISION_ANSWERED",
                "decision_id": str(request.decision_id),
                "decision_answer": request.decision_answer,
            }
        if request.operation == "ACTIVITY_REFUSALS":
            if self.observer is None:
                return refused("activity.storage_unavailable")
            return self.observer.refusals(days=request.view_last_days or ACTIVITY_REFUSAL_DAYS)
        if request.operation == "NETWORK_ACCESS":
            delegation = self.goals.network_delegation(REQUEST_PROVENANCE.get(), caller)
            read = network_access(**self._network()).body(delegation=delegation)
            if caller == "HUMAN" or delegation is not None:
                return read
            from .person_answers import network_asked  # lazy: only an agent's own read

            return {**read, **network_asked(cast(Any, self))}
        if request.operation == "NETWORK_ACCESS_SET":
            # Network access is the person's authority; a client or an Agent reads it.
            if caller != "HUMAN":
                off = request.network_enabled is False
                only = "network_off_needs_words" if off else "network_access_human_only"
                return refused(f"local_application.{only}")
            assert request.network_enabled is not None
            # A delegated step holds only until its goal's delegation ends (OP19).
            delegated = self._delegating_goal()
            answer = set_workspace_network(
                **self._network(),
                enabled=request.network_enabled,
                delegation=None
                if delegated is None
                else goal_delegation(delegated.declaration.kind, delegated.goal_id),
                until=None if delegated is None else self.goals.delegation_ends(delegated),
                **self._answered_with(request.person_confirmation),
            ).body()
            if delegated is None:
                from .person_answers import network_set  # lazy: only the person sets it

                network_set(cast(Any, self), enabled=request.network_enabled)
                if self._automation is not None:
                    self._automation.follow_soon()  # the schedule may stand on that answer
            elif request.network_enabled:
                # Recall's models, fetched beside the data preparation, never on its path.
                self.start_first_use_packs(delegated.goal_id)
            self._source_consent()  # the daily yes answers for the SEC budget its question names
            return answer
        if request.operation == "EVIDENCE_CONSENT":
            return self._evidence_consent(evidence_source_consent(self.workspace_session.workspace))
        if request.operation == "EVIDENCE_INSTALL":
            assert request.evidence_setup is not None
            self._source_consent()
            return self._install_evidence(request.evidence_setup, caller)
        if request.operation == "EVIDENCE_CONSENT_SET":
            # Source consent is the person's; a goal's agent gives the default budget under its
            # delegation, and asks the person for more.
            workspace = self.workspace_session.workspace
            current = self._source_consent()
            per_issuer = request.evidence_documents_per_issuer
            documents = request.evidence_total_documents
            total_documents = current.total_documents if documents is None else documents
            byte_budget = request.evidence_total_bytes
            total_bytes = current.total_bytes if byte_budget is None else byte_budget
            confirmation = request.person_confirmation
            if caller != "HUMAN" or (
                confirmation is not None and confirmation.question_code == "network.daily_updates"
            ):
                standing = self._standing_consent(request, current)
                if standing is not None:
                    review = self.review
                    if review is not None and (installs := review.offered_installs()):
                        standing["next_requests"] = {
                            "install": {
                                "operation": "EVIDENCE_INSTALL",
                                "evidence_setup": shlex.join(installs[0]),
                            }
                        }
                    return standing
                if caller != "HUMAN":
                    return refused("evidence_review.consent_human_only")
            delegated = self._delegating_goal()
            assert per_issuer is not None
            try:
                consent = EvidenceSourceConsent(
                    documents_per_issuer=per_issuer,
                    total_documents=total_documents,
                    total_bytes=total_bytes,
                    actor="HUMAN"
                    if delegated is None
                    else goal_delegation(delegated.declaration.kind, delegated.goal_id),
                    granted_at=self.dispatcher.clock().isoformat(),
                )
            except ValueError:
                return refused("evidence_review.consent_budget_invalid")
            given = consent if delegated is None else delegated_consent(current, consent)
            if given is None:
                return refused("evidence_review.consent_beyond_delegation")
            saved = given if given is current else record_evidence_source_consent(workspace, given)
            return {
                **self._evidence_consent(saved),
                "detail": worded("evidence_review.consent_recorded"),
            }
        if request.operation in {"UPGRADE_OVERVIEW", "UPGRADE_ACKNOWLEDGE"}:
            return self.upgrade(request)
        if request.operation == "RESEARCH_HISTORY":
            from .research_history import (  # lazy: research history requested
                ResearchHistory,
            )

            try:
                if request.history_as_of is not None:  # a date's read: no listing beside it
                    listed = (
                        request.history_limit,
                        request.history_cursor,
                        request.history_entry_id,
                        request.history_kind,
                        request.strategy_package_id,
                        request.research_input_id,
                        request.input_binding_hash,
                    )
                    if any(value is not None for value in listed):
                        raise ValueError("research_history.as_of_takes_no_filters")
                    return ResearchHistory.as_of(request.history_as_of)
                answer = self._research_history().listing(
                    strategy=request.strategy_package_id,
                    input_id=request.research_input_id,
                    input_hash=request.input_binding_hash,
                    kind=request.history_kind,
                    limit=request.history_limit or 25,
                    cursor=request.history_cursor,
                    entry_id=request.history_entry_id,
                    installed_packages=tuple(self._packages),
                )
                if "entries" not in answer:
                    return answer
                records = self.workspace_session.task_control_registry.record_collection().records
                attention = self.supervisor.attention(records)
                by_id = {record.task_id: record for record in records}
                for entry in cast("list[dict[str, Any]]", answer["entries"]):
                    if entry["task_id"] is not None:
                        task_id = UUID(entry["task_id"])
                        fact = attention.get(task_id)
                        if fact is not None:
                            entry["attention"] = fact.model_dump(mode="json")
                        record = by_id.get(task_id)
                        if record is not None:
                            entry["task_kind"] = record.task_kind
                            entry["task_record_hash"] = record.record_hash
                        if (
                            record is not None
                            and record.failure_code == "task_control.ledger_rebuilt"
                        ):
                            entry["detail"] = stop_detail(
                                record.task_kind, record.failure_code, "TASK_CONTROL"
                            )
                            if self._offers_replan(record):
                                entry["stop_next"] = LEDGER_REBUILT_NEXT
                return answer
            except (ValueError, KeyError, OSError) as error:
                return {
                    "status": "REFUSED",
                    **located_failure(error, "research_history.refused"),
                }
        if request.operation.startswith("MODEL_"):
            return self._model_operation(request, caller)
        if request.operation == "PORTFOLIO_READBACK":
            # Only this operation reads the saved Portfolio context.
            from .portfolio_result_context import (  # lazy: on use
                read_portfolio,
            )

            return read_portfolio(self, request, caller=caller)
        if request.operation in {
            "STRATEGY_ACTIVATE",
            "STRATEGY_ACTIVATE_RUN",
            "STRATEGY_DEACTIVATE",
        }:
            return self._strategy_activation(request, caller)
        if request.operation in {
            "FEATURE_EXTENSIONS",
            "FEATURE_REVIEW",
            "FEATURE_ACTIVATE",
            "FEATURE_DEACTIVATE",
        }:
            return self._feature_extension_operation(request, caller)
        raise DoorRefusal("door.operation_unregistered", request.operation)

    def _execute_review(
        self, request: PortfolioResearchOperationRequest, run: Callable[[], dict[str, object]]
    ) -> dict[str, object]:
        """Retain the review owner's selector and book refusal projection."""
        try:
            return run()
        except ValueError as error:
            from ....oversight.chief_risk_officer.decision import (  # lazy: invalid view filter
                book_evidence,
            )

            if not isinstance(error, book_evidence.PortfolioEvidenceReviewError):
                raise
            stray = "product_host.evidence_review_update_selector_invalid:position_basis"
            if str(error) == stray:
                return refused(stray, book=_request_fields(request, "position_basis"))
            worded = self._selector_refusal(str(error), request)
            if worded is not None:
                return worded
            code = "product_host.evidence_review_evidence_not_current"
            if str(error) != code:
                raise
            selector = _selector(request)
            return refused(code, book=None if selector is None else selector.request_fields())

    def _agent_run(self) -> AgentRun | None:
        """The Session that submitted an answer, recorded beside it (AU3, LAWS.md ID7).

        A review member's own answer is named on its bundle's thread; otherwise which child
        wrote it is not observed, so the record names the host and Session alone. None for a
        request that names no agent Session.
        """
        provenance = REQUEST_PROVENANCE.get()
        if provenance is None or provenance.vendor is None or provenance.session is None:
            return None
        run: AgentRun = AgentRun.model_validate(
            {"host": provenance.vendor, "session_id": provenance.session, "basis": "NOT_OBSERVED"}
        )
        return run


def _claimed(
    relayed: Mapping[str, object], confirmation: PersonConfirmation | None
) -> AnsweredQuestion | None:
    """The catalog question a coded relay settled when it was admitted; who reads and a road's
    question settle after their decision instead."""
    if (
        confirmation is None
        or confirmation.question_code in (None, ANALYST_READS_QUESTION)
        or relayed.get("road_id")
        or not relayed.get("question_id")
    ):
        return None
    return AnsweredQuestion(str(relayed["question_id"]), str(relayed["decision_hash"]))
