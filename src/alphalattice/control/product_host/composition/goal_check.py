"""The Host's check of a goal's submission: only what it can decide (LAWS OP13)."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from contextvars import ContextVar
from datetime import datetime, timedelta
from importlib import import_module
from pathlib import Path
from typing import TYPE_CHECKING, Any, NamedTuple, cast
from uuid import UUID

import yaml  # type: ignore[import-untyped]
from pydantic import ValidationError

from alphalattice.control.data_platform.data_decision_rule import AGENT_CHOICE
from alphalattice.control.product_host.composition.plain_refusals import explain
from alphalattice.control.product_host.composition.task_kinds import RESEARCH_EXPERIMENT_TASK_KIND
from alphalattice.control.product_host.publication.goals import (
    GoalRefusal,
    GoalStore,
    opened_by_host,
    session_work_operation,
)
from alphalattice.interface.local_application import goal_history
from alphalattice.interface.local_application.cli_contract import refusal_words, worded
from alphalattice.interface.local_application.failure_codes import (
    bind_request_failure,
    located_failure,
)
from alphalattice.interface.local_application.goal_history import CONSIDERED, TAUGHT
from alphalattice.interface.local_application.goals import (
    FIRST_USE_HOURS,
    MOST_TRIES,
    Goal,
    GoalCriterion,
    GoalDeclaration,
    GoalEnding,
    GoalKind,
    GoalReferenceRequest,
    GoalSession,
    GoalStatement,
    GoalSubmission,
    GoalTaskFact,
    goal_delegation,
    is_first_use,
)
from alphalattice.interface.local_application.message_catalog import catalog_words, language_of
from alphalattice.interface.local_application.portfolio_research import (
    PortfolioResearchOperationRequest,
    validate_request_document,
)
from alphalattice.interface.local_application.record_report import step_word
from alphalattice.interface.local_application.request_offers import STAND_IN
from alphalattice.protocols.actor_execution.bundles import moment_text

if TYPE_CHECKING:
    from .roads import RoadLedger


class JourneyFacts(NamedTuple):
    """What a journey reads to answer; the goal owner alone writes."""

    workspace: Path
    store: GoalStore
    clock: Callable[[], datetime]
    task_facts: Callable[[UUID], tuple[Any, ...] | None]
    settles_data: Callable[[Goal], bool]
    preparation_completed: Callable[[], bool]
    roads: Callable[[], RoadLedger] | None
    tryout: bool


class GoalJourney:
    """A plain goal's answers wherever a journey may differ; a journey overrides its own.

    The goal owner keeps its lock, the order of events and every write, and asks here before
    opening, after opening, for a Task or a road, and before completion.
    """

    steps: frozenset[str] = frozenset()
    """The steps the person's sentence delegates to its agent for the journey's hours."""
    criteria: tuple[GoalCriterion, ...] = ()
    """What its declaration always asks, beside what the agent declares."""
    revision_refusal: str | None = None
    """Why its declaration is never revised; it is then never handed over by a prompt."""
    session_commands = "show, attach, note, revise and submit"
    """The goal commands its opening says take the goal from the session."""
    names_project_workspace = False
    """The owner records its workspace as the project's when it opens and when it completes."""
    keeps_earlier_work = False
    """Its record holds the work of the goals it resumed."""
    offers_its_submit = False
    """Once nothing holds it back, its read offers the submission ready to send."""

    def __init__(self, facts: JourneyFacts) -> None:
        """Bind what the owner lets a journey read."""
        self.facts = facts

    def belongs(self) -> None:
        """Before opening or revising: refused in a workspace that holds no goal of its kind."""

    def declared(self, declaration: GoalDeclaration) -> GoalDeclaration:
        """Before opening: the declaration as the goal keeps it."""
        return declaration

    def route(self, declaration: GoalDeclaration) -> dict[str, Any] | None:
        """Before opening: the answer that sends the declaration elsewhere, if any."""
        return None

    def existing(self) -> Goal | None:
        """Before opening: the one goal of this journey the workspace already holds, if any."""
        return None

    def resume_reason(
        self, first: Goal, declaration: GoalDeclaration, session: GoalSession | None
    ) -> str | None:
        """Before opening: why the existing goal ends and this one resumes it, if it does."""
        return None

    def reopens(self, held: Goal) -> bool:
        """Before opening: whether the held goal is the one asked for, however it is declared."""
        return False

    def conflict(self, prior: Goal, declaration: GoalDeclaration) -> dict[str, Any]:
        """Before opening: the answer where the existing goal was declared otherwise."""
        raise ValueError("goal.already_open_revise_it")

    def admit(self, declaration: GoalDeclaration, first: Goal | None) -> dict[str, Any] | None:
        """Before opening: the refusal of a new goal, if any."""
        return None

    def opened(self, goal: Goal, caller: str) -> dict[str, Any]:
        """After opening: what the answer says of the goal's own delegation."""
        return {}

    def questions(
        self, answer: dict[str, Any], declaration: Mapping[str, Any] | None
    ) -> dict[str, Any]:
        """What a journey asks at its opening: the answer with its questions to the person."""
        return answer

    def keeps_daily_question(self, goal: Goal) -> bool:
        """Whether the closed goal still answers the committee's Daily question."""
        return False

    def delegation_ends(self, goal: Goal) -> datetime:
        """When the goal's delegation ends: its hours from its opening."""
        return goal.intent_registered_at + timedelta(hours=FIRST_USE_HOURS)

    def grants(self, goal: Goal) -> bool:
        """Whether the goal's own sentence is the person's yes to the journey's steps."""
        return True

    def steps_of(self, goal: Goal) -> frozenset[str]:
        """The steps this goal's sentence is the yes to, while it stands."""
        return self.steps

    def delegated_steps(self, goal: Goal) -> frozenset[str]:
        """The steps delegated now; none once the goal is over or past its hours."""
        if goal.state != "OPEN" or self.facts.clock() >= self.delegation_ends(goal):
            return frozenset()
        return self.steps_of(goal) if self.grants(goal) else frozenset()

    def active(self, goal: Goal) -> bool:
        """Whether the goal's delegation stands now."""
        return bool(self.delegated_steps(goal))

    def delegation(self, goal: Goal) -> dict[str, Any]:
        """The delegation's steps, its readable end and whether it stands."""
        end = self.delegation_ends(goal)
        return {
            "steps": sorted(self.steps_of(goal)),
            "ends_at": end.isoformat(),
            "ends_at_reading": moment_text(end),
            "active": self.active(goal),
        }

    def delegated(self, goal: Goal, operation: str, caller: str) -> str | None:
        """The delegation's name where this step acts under it (OP19); every other step, and
        every step after, stays the person's. A data case the rule left is the agent's under an
        open goal that delegates none, where that goal settles it (`settles_data`); the case's own
        owner refuses it one on a holding."""
        if caller != "HUMAN" and operation == "DATA_ISSUE_CONFIRM" and not self.steps:
            settles = goal.state == "OPEN" and self.facts.settles_data(goal)
            return f"{AGENT_CHOICE}:{goal.goal_id}" if settles else None
        if caller == "HUMAN" or operation not in self.delegated_steps(goal):
            return None
        return goal_delegation(goal.declaration.kind, goal.goal_id)

    def intent(self, goal: Goal, task_id: UUID | None = None) -> dict[str, object]:
        """The open goal's own command to send again, for the Task named when one is."""
        return {}

    def continuation_key(self, goal: Goal, requests: object) -> str | None:
        """The offered request that continues the goal's own stopped Task, if any."""
        return None

    def analyst_reading(
        self, goal: Goal, road_id: str, question: dict[str, Any]
    ) -> tuple[str, int] | None:
        """The standing answer that covers the road's Analyst question, if any."""
        return None

    def left_network_open(self, goal: Goal) -> bool:
        """Whether the goal is over and its delegation's last network step opened it."""
        if not self.steps or self.active(goal):
            return False
        opened = False
        for entry in self.facts.store.attributed(goal.goal_id):
            if entry.get("operation") == "NETWORK_ACCESS_SET" and entry.get("delegation"):
                opened = entry.get("network_enabled") is True
        return opened

    def preparation_recovery(self, answer: dict[str, Any], goal: Goal, code: str) -> dict[str, Any]:
        """The answer of a preparation whose source supports no such date, with its way on."""
        return answer

    def hold(self, goal: Goal, task: str | None) -> dict[str, Any] | None:
        """Before completion: what the goal still owes, if anything."""
        return None

    def unproved(
        self,
        goal: Goal,
        submission: GoalSubmission,
        reads: Mapping[str, tuple[Any, dict[str, Any]]],
    ) -> list[dict[str, Any]]:
        """Before completion: each answer the evidence read for it does not carry."""
        return []


_PLAIN_KINDS = frozenset({"RESEARCH", "DATA", "OPERATIONS", "REVIEW"})


def journey_for(kind: GoalKind) -> type[GoalJourney]:
    """The one choice of a declaration's journey: its own module, loaded when first met."""
    if kind in _PLAIN_KINDS:
        return GoalJourney
    module = import_module(f".{kind.lower()}_journey", __package__)
    return cast(type[GoalJourney], module.JOURNEY)


# Task Control's lifecycle: a moving Task must end before a goal completes; one waiting on
# someone (a recovery, a review, a block, a deferral) is named in the submission's problems,
# unless a successor that succeeded continued it.
MOVING = frozenset({"QUEUED", "RUNNING", "CANCEL_REQUESTED"})
NO_EVIDENCE = "goal.criterion_evidence_required"
NO_DELIVERY = "goal.deliverable_missing"
ITS_TRIES = "EXPERIENCE_RESEARCH"
"""The read a goal cites its own research by."""
NOTHING_TRIED = "goal.research_without_a_judged_try"
COMPLETION_GUIDANCE = "goal.closure.ready"
UNANSWERED = {CONSIDERED: "goal.considered_unanswered", TAUGHT: "goal.taught_unanswered"}
"""What says that an end left out an answer its opening asked for."""
DIRECTIONS = "directions"
"""The answer an end owes where its opening was handed a direction of the person's."""
READING_GOAL_REFERENCE: ContextVar[bool] = ContextVar("reading_goal_reference", default=False)
"""An owner read that supplies evidence to a Goal, without embedding its completion offer."""
WAITING = frozenset({"DEFERRED", "REVIEW_PENDING", "BLOCKED", "RECOVERY_REQUIRED"})


def end_owes(declaration: GoalDeclaration, caller: str) -> tuple[str, ...]:
    """The answers a goal's end will be asked for beyond its declaration, fixed as it opens. A
    research an agent opens says what it considered and did not run, and what it taught; one the
    Host opens for a Session's first request, a guided first use and other work owe none."""
    own = declaration.kind == "RESEARCH" and session_work_operation(declaration) is None
    return tuple(UNANSWERED) if own and caller != "HUMAN" else ()


def end_asks(goal: Goal) -> dict[str, dict[str, str]]:
    """What an opening's answer says its end will ask, so an agent behind an earlier client reads
    it there; nothing for a goal whose end owes no more than its declaration."""
    asks = {name: str(worded(UNANSWERED[name])) for name in goal_history.owed(goal)}
    if goal_history.directed(goal):
        asks[DIRECTIONS] = str(worded(goal_history.DIRECTION_UNANSWERED))
    return {"end_asks": asks} if asks else {}


def missing_items(
    goal: Goal,
    submission: GoalEnding,
    *,
    tasks: tuple[GoalTaskFact, ...],
    cited_known: set[str],
    owed: tuple[str, ...] = (),
    unanswered: Sequence[tuple[str, dict[str, Any]]] = (),
) -> tuple[list[dict[str, Any]], list[str]]:
    """Check the submission as written before reading any of its reference owners.

    Args:
        goal: The open goal the submission answers.
        submission: The agent's completion document.
        tasks: The Tasks the goal's sessions started, with their lifecycles.
        cited_known: Every reference id the goal and the submission hold.
        owed: The answers the goal's own opening said its end owes.
        unanswered: What it leaves open of the person's directions (`goal_history.answered`).

    Returns:
        The missing items and the sorted reference IDs to verify.
    """
    missing: list[dict[str, Any]] = []

    def need(code: str, **where: Any) -> None:
        missing.append({"code": code, **where})

    answers = {a.criterion_id: a for a in submission.criteria}
    declared = {c.criterion_id for c in goal.declaration.criteria}
    for criterion_id in sorted(declared - set(answers)):
        need("goal.criterion_unanswered", criterion_id=criterion_id)
    for criterion_id in sorted(set(answers) - declared):
        need("goal.criterion_unknown", criterion_id=criterion_id)
    for answer in submission.criteria:
        if answer.answer in {"MET", "NOT_MET"} and not answer.evidence:
            need(NO_EVIDENCE, criterion_id=answer.criterion_id)
        if answer.answer == "NOT_ASSESSED" and not answer.note.strip():
            need("goal.criterion_reason_required", criterion_id=answer.criterion_id)
    for name in owed:
        if getattr(submission, name) is None:
            need(UNANSWERED[name], detail=str(worded(UNANSWERED[name])))
    open_ends = [*goal_history.unfounded(goal, submission), *unanswered]
    for code, where in open_ends:
        need(code, detail=str(worded(code)), **where)
    outcome = criteria_outcome(submission)
    if outcome is not None and submission.outcome != outcome:
        contradiction = "goal.outcome_contradicts_criteria"
        need(
            contradiction,
            outcome=outcome,
            detail=str(worded(contradiction)).format(outcome=outcome),
        )
    missing.extend(_deliverable_items(goal, submission))
    cited = {
        *(ref for a in submission.criteria for ref in a.evidence),
        *(ref for d in submission.deliverables for ref in d.references),
        *(ref for f in submission.findings for ref in f.evidence),
    }
    for reference_id in sorted(cited - cited_known):
        need("goal.reference_absent", reference_id=reference_id)
    for criterion in journey_for(goal.declaration.kind).criteria:
        if criterion.criterion_id not in declared:
            need("goal.criterion_unanswered", criterion_id=criterion.criterion_id)
    named = {task for p in submission.problems for task in p.task_ids}
    return missing + _task_items(tasks, named), sorted(cited & cited_known)


def _deliverable_items(goal: Goal, submission: GoalSubmission) -> list[dict[str, Any]]:
    """Check declared slots and require a verified delivery when a Goal is achieved."""
    items: list[dict[str, Any]] = []
    delivered = {d.deliverable_id for d in submission.deliverables}
    slots = {d.deliverable_id for d in goal.declaration.deliverables}
    required = {d.deliverable_id for d in goal.declaration.deliverables if d.required}
    for slot_id in sorted(required - delivered):
        items.append({"code": NO_DELIVERY, "deliverable_id": slot_id})
    if submission.outcome == "ACHIEVED" and not delivered and not required:
        items.append(
            {
                "code": NO_DELIVERY,
                "deliverable_id": sorted(slots)[0] if slots else "result",
            }
        )
    for slot_id in sorted(delivered - (slots or {"result"})):
        items.append({"code": "goal.deliverable_unknown", "deliverable_id": slot_id})
    return items


def _task_items(tasks: tuple[GoalTaskFact, ...], named: set[UUID]) -> list[dict[str, Any]]:
    """Each Task still moving, or waiting with neither a problem naming it nor a successor."""
    items = []
    for task in tasks:
        where = {"task_id": str(task.task_id), "state": task.state}
        if task.state in MOVING:
            items.append({"code": "goal.task_running", **where})
        elif task.state in WAITING and task.task_id not in named and not task.continued_by:
            items.append({"code": "goal.task_unaccounted", **where})
    return items


def criteria_outcome(submission: GoalSubmission) -> str | None:
    """The outcome a submission's criteria require; None where they leave it to the agent.

    A formula, and so the Host's. Every criterion MET gives ACHIEVED, every one NOT_MET gives
    NOT_ACHIEVED, and MET beside NOT_MET gives PARTLY_ACHIEVED. A criterion NOT_ASSESSED rules
    out only ACHIEVED: the agent judges PARTLY_ACHIEVED or NOT_ACHIEVED, and an ACHIEVED is
    corrected to the one its MET give.
    """
    said = {a.answer for a in submission.criteria}
    if not said:
        return None
    if "NOT_ASSESSED" in said:
        if submission.outcome != "ACHIEVED":
            return None
        return "PARTLY_ACHIEVED" if "MET" in said else "NOT_ACHIEVED"
    if said == {"MET"}:
        return "ACHIEVED"
    return "NOT_ACHIEVED" if said == {"NOT_MET"} else "PARTLY_ACHIEVED"


def corrected(
    goal: Goal,
    submission: GoalEnding,
    missing: list[dict[str, Any]],
    offered: Mapping[str, Any],
) -> dict[str, Any] | None:
    """The submission as the Host can correct it, the agent's words unchanged.

    Its outcome is the one its criteria give; a criterion citing no evidence, or only
    references the goal lacks, and a deliverable it left out cite each attach offered beside it.

    Args:
        goal: The open goal whose references may support a delivery.
        submission: The agent's completion document.
        missing: Its missing items.
        offered: The attaches offered beside it, by `attach:<reference_id>`.

    Returns:
        The corrected document, or None when there is nothing the Host can correct.
    """
    sent = submission.model_dump(mode="json", exclude_unset=True)
    document = submission.model_dump(mode="json", exclude_unset=True)
    for item in missing:
        if item["code"] == "goal.outcome_contradicts_criteria":
            document["outcome"] = item["outcome"]
    cited = [a["goal_reference"]["reference_id"] for a in offered.values()]
    absent = {m["reference_id"] for m in missing if m["code"] == "goal.reference_absent"}
    bare = {m["criterion_id"] for m in missing if m["code"] == "goal.criterion_evidence_required"}
    for answer in document.get("criteria", ()) if cited else ():
        evidence = answer.get("evidence") or []
        if answer["criterion_id"] in bare or (evidence and set(evidence) <= absent):
            answer["evidence"] = cited
    _first_use_delivery(goal, document, cited)
    if cited and not is_first_use(goal.declaration.kind):
        left_out = [m["deliverable_id"] for m in missing if m["code"] == NO_DELIVERY]
        delivered = [{"deliverable_id": slot, "references": cited} for slot in left_out]
        document["deliverables"] = [*document.get("deliverables", ()), *delivered]
    return None if document == sent else document


def _first_use_delivery(goal: Goal, document: dict[str, Any], cited: list[str]) -> None:
    """Fill the implicit first-use result only from the author's available evidence."""
    if (
        is_first_use(goal.declaration.kind)
        and not goal.declaration.deliverables
        and document["outcome"] == "ACHIEVED"
        and not document.get("deliverables")
    ):
        available = {r.reference_id for r in goal.references} | set(cited)
        evidence = next(
            (
                [ref for ref in answer.get("evidence", ()) if ref in available]
                for answer in document.get("criteria", ())
                if answer.get("evidence")
            ),
            [],
        )
        if evidence:
            document["deliverables"] = [{"deliverable_id": "result", "references": evidence}]


UPDATE_KIND = "portfolio_public_watermark_advancement"
"""A research update's Task kind: the date's published positions a first use completes on."""


def offered_attach(
    goal: Goal,
    missing: list[dict[str, Any]],
    tasks: tuple[GoalTaskFact, ...],
    resolve: Callable[[GoalReferenceRequest], dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    """Each attach a submission citing an absent reference needs, ready to send as it stands.

    Read from the goal's own work: what its research tried, and of its Tasks each succeeded
    research update's positions (PORTFOLIO) and, once published, their review (EVIDENCE_CRO), by a
    slug of the update's Task.

    Args:
        goal: The open goal.
        missing: The submission's missing items.
        tasks: The Tasks the goal's sessions started, and each update a review of theirs read.
        resolve: Reads one reference's request at its owner, as an attach would.

    Returns:
        The attach requests by `attach:<reference_id>`; none when the submission lacks no evidence.
    """
    offered = _own_work(goal, missing, tasks, resolve)
    if not any(m["code"] in {"goal.reference_absent", NO_EVIDENCE} for m in missing):
        return offered
    held = {r.reference_id for r in goal.references}
    for task in tasks:
        if task.kind != UPDATE_KIND or task.state != "SUCCEEDED":
            continue
        slug, read = str(task.task_id)[:8], {"operation": "RESEARCH_UPDATE_READBACK"}
        refs = [("positions", "PORTFOLIO", read | {"task_id": str(task.task_id)})]
        probe = {"reference_id": "probe", "label": "probe", "stage": "PORTFOLIO"}
        if (body := _readable(resolve, probe | {"request": refs[0][2]})) is None:
            continue
        standing = body.get("review_standing") or {}
        if standing.get("status") == "REVIEWED" and body.get("review_selector"):
            export = {"operation": "EVIDENCE_CRO_EXPORT", **body["review_selector"]}
            export["review_publication_hash"] = standing["review_publication_hash"]
            refs.append(("review", "EVIDENCE_CRO", export))
        for kind, stage, request in refs:
            reference_id = f"{kind}-{slug}"
            if reference_id not in held:
                offered[f"attach:{reference_id}"] = _attach(
                    goal,
                    reference_id,
                    f"The update's {kind}",
                    stage,
                    request,
                    f"the update's {kind}",
                )
    return offered


def _attach(
    goal: Goal, reference_id: str, label: str, stage: str, request: dict[str, Any], cited: str
) -> dict[str, Any]:
    named = {"reference_id": reference_id, "label": label, "stage": stage, "request": request}
    return {
        "operation": "GOAL_ATTACH",
        "goal_id": str(goal.goal_id),
        "change_reason": f"The submission cites {cited}.",
        "goal_reference": named,
    }


def _own_work(
    goal: Goal,
    missing: list[dict[str, Any]],
    tasks: tuple[GoalTaskFact, ...],
    resolve: Callable[[GoalReferenceRequest], dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    """The attach of what a research tried, where its submission lacks evidence or a deliverable;
    where nothing it tried was measured, of each factor study it finished."""
    wanted = {NO_EVIDENCE, NO_DELIVERY} | (set() if goal.references else {"goal.reference_absent"})
    if goal.declaration.kind != "RESEARCH" or not wanted & {m["code"] for m in missing}:
        return {}
    if any(ref.request.get("operation") == ITS_TRIES for ref in goal.references):
        return {}
    research = goal.declaration.research
    stages = () if research is None else research.required_stages
    stage = "PORTFOLIO" if "PORTFOLIO" in stages and "ALPHA" not in stages else "ALPHA"
    read = {"operation": ITS_TRIES, "goal_id": str(goal.goal_id)}
    language = language_of(goal.declaration.objective)
    tried = catalog_words()["goal.cites.tries"]["zh-CN" if language == "zh" else "en"]
    offers = [_attach(goal, "tries", tried, stage, read, "what this research tried")]
    offers += [
        _attach(
            goal,
            f"study-{str(task.task_id)[-8:]}",
            step_word("factor.screening-development", language),
            "FACTOR_FOUNDATION",
            {"operation": "EXPERIMENT_READBACK", "task_id": str(task.task_id)},
            "a finished factor study",
        )
        for task in tasks
        if task.kind == RESEARCH_EXPERIMENT_TASK_KIND
        and task.state == "SUCCEEDED"
        and not goal.references
    ]
    its_tries, *its_studies = offers
    if _readable(resolve, its_tries["goal_reference"]) is not None:
        return {"attach:tries": its_tries}
    return {
        f"attach:{one['goal_reference']['reference_id']}": one
        for one in its_studies
        if _readable(resolve, one["goal_reference"]) is not None
    }


def _readable(
    resolve: Callable[[GoalReferenceRequest], dict[str, Any]], reference: Mapping[str, Any]
) -> dict[str, Any] | None:
    """What a reference reads at its owner, as an attach would; None where the owner refuses it,
    so no attach is offered that would be refused when it is sent."""
    try:
        return resolve(GoalReferenceRequest.model_validate(reference))
    except (ValueError, KeyError, OSError):
        return None


def evidence_words(
    goal: Goal, missing: list[dict[str, Any]], offered: Mapping[str, Any]
) -> dict[str, str]:
    """What a research without evidence is told: to cite its own tries, or that it judged nothing
    yet, and the command that judges. A goal the Host opened for a session's work is no research
    of files, so it is never sent to judge one."""
    if not {NO_EVIDENCE, NO_DELIVERY} & {m["code"] for m in missing}:
        return {}
    if "attach:tries" in offered:
        return {"detail": str(worded("goal.cite_its_tries"))}
    if goal.declaration.kind != "RESEARCH" or goal.references or offered:
        return {}
    if opened_by_host(goal.declaration.title):
        return {}
    return refusal_words(NOTHING_TRIED)


def submission_grammar(reference_operations: Mapping[str, tuple[str, ...]]) -> dict[str, Any]:
    """The words a submission is checked in, short enough to show whole in a compact view.

    Args:
        reference_operations: Each read a reference may cite, with the stages it may stand for.

    Returns:
        The reference id grammar, a problem's fields and each stage's admitted reads.
    """
    stage_reads: dict[str, list[str]] = {}
    for operation, stages in reference_operations.items():
        for stage in stages:
            stage_reads.setdefault(stage, []).append(operation)
    (pattern,) = (m.pattern for m in GoalReferenceRequest.model_fields["reference_id"].metadata)
    return {
        "reference_id": f"{pattern}: an id of the goal's own, never a Task or result id; "
        "attach a stage's read under it first, or declare it in the submission's references.",
        "deliverable": str(worded("goal.delivery.default_slot")),
        "problem": {
            "problem_id": "An id in the reference_id grammar.",
            "text": "What stayed unresolved.",
            "task_ids": "The whole Task ids it accounts for (`goal show --view full`); a stop a "
            "later Task continued and finished needs none.",
        },
        "stage_reads": stage_reads,
    }


def resubmit(
    goal: Goal,
    submission: GoalEnding,
    missing: list[dict[str, Any]],
    offered: dict[str, Any],
    *,
    inline: bool = False,
) -> dict[str, Any]:
    """The resubmit an INCOMPLETE answer offers: the submission as the Host can correct it.

    Left open when nothing is correctable; bound to the goal's revision unless an offered
    attach revises the goal first. A reason refused as a credential is never offered back.
    """
    submission = goal_history.without_secrets(submission)
    request: dict[str, Any] = {
        "operation": "GOAL_SUBMIT",
        "goal_id": str(goal.goal_id),
        "goal_submission": corrected(goal, submission, missing, offered),
    }
    if inline:
        document = request["goal_submission"] or submission.model_dump(mode="json")
        held = {r["reference_id"] for r in document.get("references", [])}
        document["references"] = document.get("references", []) + [
            v["goal_reference"]
            for v in offered.values()
            if v["goal_reference"]["reference_id"] not in held
        ]
        request["goal_submission"] = document
    if not offered or inline:
        request["goal_hash"] = goal.goal_hash
    return request


def reference_request(document: dict[str, Any]) -> PortfolioResearchOperationRequest:
    """A reference's read as its request, a refusal located under the reference's `request`."""
    try:
        read = validate_request_document(document)
        request: PortfolioResearchOperationRequest = read.to_operation_request()
    except ValidationError as error:
        bind_request_failure(error, document, wrapper="request")
        raise
    return request


def goal_refusal(
    error: Exception,
    request: PortfolioResearchOperationRequest,
    *,
    attributed_goal_id: str | None = None,
) -> dict[str, object]:
    """A Goal refusal with exact read and recovery forms, reusing its owner's snapshot."""
    failure = located_failure(error, "goal.refused")
    code = str(failure["failure_code"])
    answer: dict[str, object] = {
        "status": "REFUSED",
        **failure,
        **refusal_words(code),
        **explain(code),
    }
    if code.partition(":")[0] == "goal.closed_open_a_follow_up":
        named = {
            name: str(value)
            for name, value in (
                ("goal_id", attributed_goal_id or request.goal_id),
                ("goal_hash", request.goal_hash),
            )
            if value is not None
        }
        offered = cast(
            dict[str, object],
            answer.get("next_requests") or {"schema": {"operation": "GOAL_SCHEMA"}},
        )
        offers = {"show": {"operation": "GOAL_SHOW", **named}, **offered}
        if attributed_goal_id is not None:
            _required, allowed = request.field_contract(request.operation)
            retry = validate_request_document(
                {
                    "operation": request.operation,
                    **{name: getattr(request, name) for name in allowed},
                }
            ).model_dump(mode="json", exclude_none=True, exclude_defaults=True)
            offers["retry"] = retry
        answer["next_requests"] = offers
    elif code in {
        "goal.page_token_invalid",
        "goal.page_token_scope_mismatch",
        "goal.page_token_stale",
    }:
        restart: dict[str, object] = {
            "operation": "GOAL_LIST",
            "page_size": request.page_size or 25,
        }
        if request.agent_session is not None:
            restart["agent_session"] = request.agent_session
        if request.task_id is not None:
            restart["task_id"] = str(request.task_id)
        answer["next_requests"] = {"restart": restart}
    elif code == "goal.reference_operation_not_admitted":
        answer["next_requests"] = {"schema": {"operation": "GOAL_SCHEMA"}}
    elif code == "goal.conclusion_requires_evidence" and isinstance(error, GoalRefusal):
        goal = error.goal
        identity = {"goal_id": str(goal.goal_id), "goal_hash": goal.goal_hash}
        answer["expected"] = {"attached_reference_ids": [r.reference_id for r in goal.references]}
        answer["next_requests"] = {
            "show": {"operation": "GOAL_SHOW", "goal_id": str(goal.goal_id)},
            "schema": {"operation": "GOAL_SCHEMA"},
            "attach": {
                "operation": "GOAL_ATTACH",
                **identity,
                "goal_reference": None,
                "change_reason": request.change_reason,
            },
            "note": {
                "operation": "GOAL_NOTE",
                **identity,
                "change_reason": request.change_reason,
                "goal_statement": {**(request.goal_statement or {}), "evidence": None},
            },
        }
    elif code == "goal.reference_not_found" and request.goal_hash is not None:
        answer["next_requests"] = {
            "narrative": {"operation": "GOAL_NARRATIVE", "goal_hash": request.goal_hash}
        }
    elif code == "goal.revision_conflict_read_latest" and request.goal_id is not None:
        # Read this Goal's head: its hash is a replaced revision, not the session's own Goal.
        offered = cast(dict[str, object], answer.get("next_requests") or {})
        answer["next_requests"] = {
            "show": {"operation": "GOAL_SHOW", "goal_id": str(request.goal_id)},
            **offered,
        }
    return answer


def completion_template(goal: Goal, references: Sequence[dict[str, Any]] = ()) -> str:
    """The open goal's completion to fill: the Host's slots prefilled, the judgment left.

    A GOAL_SUBMIT bound to the goal's revision: each criterion and deliverable slot by
    id, its words as a comment, the references to cite; the judgment is a placeholder the
    contract refuses until written.

    Args:
        goal: The goal's head revision.
        references: Exact owner-selected reads to submit inline.

    Returns:
        The request's YAML text, `request --file` sends it once filled.
    """

    def said(text: str) -> str:
        return " ".join(text.split())[:160]

    def quoted(value: str) -> str:
        return json.dumps(value, ensure_ascii=False)

    declared = goal.declaration
    selected = [r.reference_id for r in goal.references] + [
        str(r["reference_id"]) for r in references
    ]
    lines = [
        f"# The completion of goal {quoted(said(declared.title))}, revision {goal.revision}: your",
        "# judgment only; the Host adds its own facts (sessions, Tasks, requests). Replace each",
        "# <...>, then pass this file to `request` with --file to complete this revision.",
        "# A later revision refuses it (read the goal again). Use the reference ID for evidence:",
        *(f"#   {ref.reference_id}: {said(ref.label)} ({ref.stage})" for ref in goal.references),
        "# A read the goal does not hold yet goes under `references:` with its own id.",
        "operation: GOAL_SUBMIT",
        f"goal_id: {quoted(str(goal.goal_id))}",
        f"goal_hash: {quoted(goal.goal_hash)}",
        "goal_submission:",
        "  outcome: <ACHIEVED, PARTLY_ACHIEVED or NOT_ACHIEVED>",
        "  summary: <what the goal reached, in your words>",
        "  criteria:",
    ]
    if declared.search is not None:
        lines.insert(-1, '  rests_on: <the judged try ID this conclusion relies on, or "none">')
    for criterion in declared.criteria:
        lines += [
            f"  # {said(criterion.text)}",
            f"  - criterion_id: {quoted(criterion.criterion_id)}",
            "    answer: <MET, NOT_MET or NOT_ASSESSED>",
            f"    evidence: {json.dumps(selected)}",
            '    note: ""',
        ]
    if declared.deliverables:
        lines.append("  deliverables:")
    for deliverable in declared.deliverables:
        need = "required" if deliverable.required else "optional"
        lines += [
            f"  # {deliverable.kind}, {need}: {said(deliverable.description)}",
            f"  - deliverable_id: {quoted(deliverable.deliverable_id)}",
            f"    references: {json.dumps(selected or ['<reference id>'])}",
        ]
    if not declared.deliverables:
        lines += [
            "  deliverables:",
            '  - deliverable_id: "result"',
            f"    references: {json.dumps(selected or ['<reference id>'])}",
        ]
    owed = goal_history.owed(goal)
    if CONSIDERED in owed:
        lines += [
            "  # Up to five ideas you weighed and did not run; [] says that there were none.",
            "  considered:",
            "  - idea: <the idea>",
            "    why: <why it was not run>",
        ]
    rests_on = goal_history.tries(goal)[-MOST_TRIES:] if declared.kind == "RESEARCH" else []
    if TAUGHT in owed or rests_on:  # a research that tried something, whoever opened it
        lines += [
            "  # One to three lessons, each with the tries it rests on: leave out those it does",
            "  # not. Or `nothing_new: <why>` in place of `lessons`.",
            "  taught:",
            "    lessons:",
            "    - lesson: <one sentence for the next goal>",
            f"      tries: {json.dumps(rests_on)}",
            "      about: []  # as {kind: instrument, name: NVDA}, for later work on the same",
        ]
    if held := goal_history.directed(goal):
        lines += [
            "  # Whether this research followed each direction of the person's it was handed;",
            "  # `alphalattice direction list` says each in their words.",
            "  directions:",
        ]
    for direction in held:
        lines += [
            f"  - direction: {quoted(direction.short)}",
            "    followed: <true or false>",
            "    why: <why not, or leave this line out>",
        ]
    if references:
        lines += ["  references:", *(f"  - {json.dumps(ref)}" for ref in references)]
    return "\n".join(lines) + "\n"


def goal_schema(operations: Mapping[str, tuple[str, ...]], template: object) -> dict[str, Any]:
    """The existing declaration and submission schema, composed beside its grammar."""
    return {
        "status": "AVAILABLE",
        "detail": worded("goal.schema.language"),
        "grammar": submission_grammar(operations),
        "schemas": {
            "declaration": GoalDeclaration.model_json_schema(),
            "reference": GoalReferenceRequest.model_json_schema(),
            "statement": GoalStatement.model_json_schema(),
            "submission": GoalEnding.model_json_schema(),
        },
        "reference_operations": operations,
        "template": GoalDeclaration.model_validate(template).model_dump(
            mode="json", exclude_defaults=True
        ),
        "claim": "Contracts and declared budgets are not permission grants; the Host "
        "checks a submission against its own record, never the truth of its summary.",
    }


def _left_open(part: Any) -> Any:
    """A document with nothing where its template has a stand-in, `<what to write>`."""
    if isinstance(part, dict):
        return {name: _left_open(held) for name, held in part.items()}
    if isinstance(part, list):
        return [_left_open(held) for held in part]
    return None if isinstance(part, str) and STAND_IN.fullmatch(part) else part


def offer_completion(
    goal: Goal,
    body: dict[str, Any],
    tasks: tuple[GoalTaskFact, ...],
    resolve: Callable[[GoalReferenceRequest], dict[str, Any]],
) -> None:
    """Select exact reads once and leave only the author's judgments to fill. What the research
    still lacks is what this ending, sent as it is offered, leaves open."""
    refs = offered_attach(
        goal,
        [{"code": "goal.reference_absent" if goal.references else NO_EVIDENCE}],
        tasks,
        resolve,
    )
    cited = [v["goal_reference"] for v in refs.values()]
    body["yaml"] = completion_template(goal, cited)
    filled = [{"stage": one["stage"], "failure_code": "goal.stage_not_evidenced"} for one in cited]
    body["gaps"] = [gap for gap in body["gaps"] if gap not in filled]
    if not goal.references and not refs:
        return
    body["next_requests"]["complete"] = _left_open(yaml.safe_load(body["yaml"]))
    body["detail"] = worded(COMPLETION_GUIDANCE)
