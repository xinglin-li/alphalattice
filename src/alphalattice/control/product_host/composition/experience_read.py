"""Experience read and the research run's explicit hypothesis."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import asdict
from datetime import UTC, datetime
from functools import partial
from typing import TYPE_CHECKING, Any, Protocol
from uuid import UUID

from alphalattice.capabilities.data.errors import DataError
from alphalattice.control.product_host.composition.plain_refusals import refused
from alphalattice.foundation.data_layer import directions, experiences, history, lessons, reading
from alphalattice.foundation.data_layer.directions import Direction
from alphalattice.foundation.data_layer.history_runtime import experience_recovery_failed
from alphalattice.interface.local_application.cli_contract import (
    REQUEST_PROVENANCE,
    error_projection,
    refusal_words,
    worded,
)
from alphalattice.interface.local_application.failure_codes import public_failure
from alphalattice.investment.risk_research.experiments.contracts import RISK_RETURN_PREPARATION_KIND
from alphalattice.kernel.clock import utc_now
from alphalattice.protocols.plugin_contract.readers import KeptDirection

if TYPE_CHECKING:
    from alphalattice.control.product_host.publication.goals import GoalStore
    from alphalattice.interface.local_application.cli_contract import RequestProvenance
    from alphalattice.interface.local_application.goals import Goal
    from alphalattice.interface.local_application.portfolio_research import (
        PortfolioResearchOperationRequest,
    )
    from alphalattice.protocols.actor_execution.contracts import AgentExecutionBinding

    from .operation_route_families import WorkspaceOperationCall


class _GoalStoreOwner(Protocol):
    @property
    def store(self) -> GoalStore: ...
    def attributed_goal(self, provenance: RequestProvenance | None) -> Goal | None: ...
    def own_session(self, provenance: RequestProvenance | None, goal_id: str) -> bool: ...


class _ExperienceHost(Protocol):
    @property
    def goals(self) -> _GoalStoreOwner: ...


class _ExperimentRunner(Protocol):
    """The existing research admission boundary used by this route."""

    def run(
        self,
        plan_hash: str,
        *,
        caller: str,
        agent_execution: AgentExecutionBinding | None,
        hypothesis_id: str | None,
        expected_goal: str | None,
    ) -> dict[str, object]:
        """Admit an attributed run."""
        ...


def _prediction(trial: Mapping[str, Any]) -> str:
    """Whether a trial's study says how its score ranked the returns that followed. One made before
    studies were measured, or of a kind that is not measured, says so; no zero stands in for it."""
    if trial["method"] == RISK_RETURN_PREPARATION_KIND:
        return "PREDICTS_NOTHING"
    found = [m["value"] for m in trial["measures"] or () if m["metric"] == "ic_mean"]
    if not found:
        return "NOT_MEASURED"
    return "COULD_NOT_BE_MEASURED" if set(found) == {None} else "MEASURED"


def read_experience(request: PortfolioResearchOperationRequest) -> dict[str, object]:
    """Read bounded trials from the recorded experience view."""
    experience = history.read_experience(
        goal=str(request.goal_id) if request.goal_id else None,
        hypothesis=request.experience_hypothesis,
        method=request.experience_method,
        workspace=request.experience_workspace,
        limit=request.history_limit or 25,
    )
    if experience is None:
        return refused("experience.history_unavailable")
    trials = [trial | {"prediction": _prediction(trial)} for trial in experience["trials"]]
    return {
        "trials": trials,
        "notes": experience["notes"],
        "experiences": experience["experiences"],
        "source_counts": experience["source_counts"],
        "source_summary": _source_summary(experience["source_counts"]),
        "unattributed_in_page": sum(row["hypothesis_id"] is None for row in trials),
        **_review_recovery_notice(),
    }


def read_experience_class(request: PortfolioResearchOperationRequest) -> dict[str, object]:
    """Every trial of the named trial's class, at its width, as the history knew it at the
    request's known time (`history.read_experience_class`); refused by name for a trial the
    history does not hold."""
    assert request.experience_trial is not None
    known = request.experience_known_at
    try:
        found = history.read_experience_class(
            trial=request.experience_trial,
            width=request.experience_width or "method_version",
            cutoff_us=None
            if known is None
            else round(datetime.fromisoformat(known).timestamp() * 1_000_000),
        )
    except DataError as error:  # the read's own code, or the history unavailable
        return refused(public_failure(error, "experience.history_unavailable"))
    return refused("experience.history_unavailable") if found is None else found


_RECALL_REFUSALS = {
    "data_layer.knowledge_model_unavailable": "experience.recall_model_unreadable",
    "data_layer.knowledge_model_unreadable": "experience.recall_model_unreadable",
    "data_layer.knowledge_query_invalid": "experience.recall_query_invalid",
}


def recall_experience(request: PortfolioResearchOperationRequest) -> dict[str, object]:
    """The experiences most like the request's query in its workspace (the Host's when none is
    named), as known at its known time, each with its trials' classes
    (`history.recall_experiences`). Without the retrieval models it answers from the full-text
    half and names the missing vector half with the command that installs it; a model that is
    there but unreadable, or a query not admitted, is refused by name."""
    assert request.experience_query is not None
    opened = history.opened_log()
    workspace = request.experience_workspace or (opened[1] if opened else None)
    known = request.experience_known_at
    cutoff_us = (
        round(utc_now().timestamp() * 1_000_000)
        if known is None
        else round(datetime.fromisoformat(known).timestamp() * 1_000_000)
    )
    if workspace is None:
        return refused("experience.history_unavailable")
    try:
        found = history.recall_experiences(
            query=request.experience_query,
            workspace=workspace,
            cutoff_us=cutoff_us,
            limit=request.experience_limit or 5,
        )
    except DataError as error:  # the recall's own code, or the history unavailable
        code = public_failure(error, "experience.history_unavailable")
        code = _RECALL_REFUSALS.get(code, code)
        if code != "experience.recall_model_unreadable":
            return refused(code)
        return {**refused(code), **_pack_setup()}
    if found is None:
        return refused("experience.history_unavailable")
    if found["vector_half"] is not None:
        found["vector_half"].update(_pack_setup())
    for hit in found["hits"]:
        if hit["alike"] is not None:
            hit["alike"] = str(worded(f"experience.alike.{hit['alike'].lower()}"))
    nearest = found.pop("nearest")
    if nearest not in (None, "CLEAR"):
        found["detail"] = str(worded(f"experience.nearest.{nearest.lower()}"))
    return {**found, **_review_recovery_notice()}


def _review_recovery_notice() -> dict[str, object]:
    """Use the answer's existing diagnostic field for an incomplete opening recovery."""
    if experience_recovery_failed():
        return error_projection({"latest_failure_code": "experience.recovery_incomplete"})
    return {}


def _pack_setup() -> dict[str, object]:
    """The retrieval packs' install in the setup's own words: the store, the command and the
    consent it runs under (`retrieval_pack_setup.setup_guidance`)."""
    from .retrieval_pack_setup import setup_guidance  # lazy: the pack installer's words

    return setup_guidance("model_store.pack_not_installed")


def _source_summary(counts: dict[str, int]) -> str:
    return ", ".join(f"{key.replace('_', ' ')} {count}" for key, count in counts.items())


def _goal_kind_as_known(store: GoalStore, goal_id: UUID, when: datetime | None) -> str | None:
    goal = store.head(goal_id)
    while goal is not None and when is not None and goal.recorded_at > when:
        goal = store.load(goal.parent_hash) if goal.parent_hash is not None else None
    return goal.declaration.kind if goal is not None else None


def _related_goals(store: GoalStore, goal: UUID, when: datetime | None) -> tuple[str, ...]:
    kind = _goal_kind_as_known(store, goal, when)
    if kind is None:
        return ()
    return tuple(
        str(other)
        for other in store.goal_ids()
        if other != goal and _goal_kind_as_known(store, other, when) == kind
    )


def read_experience_brief(
    request: PortfolioResearchOperationRequest, store: GoalStore | None = None
) -> dict[str, object]:
    """What to know before new work on the request's goal, as known at its known time, in its
    budget (`history.read_experience_brief`); refused by name for a goal the history did not
    hold then."""
    assert request.goal_id is not None
    known = (
        None
        if request.experience_known_at is None
        else datetime.fromisoformat(request.experience_known_at)
    )
    try:
        found = history.read_experience_brief(
            goal=str(request.goal_id),
            budget=request.experience_budget or reading.BRIEF_BUDGET,
            cutoff_us=None if known is None else round(known.timestamp() * 1_000_000),
            related=() if store is None else _related_goals(store, request.goal_id, known),
        )
    except DataError as error:  # the read's own code, or the history unavailable
        return refused(public_failure(error, "experience.history_unavailable"))
    if found is None:
        return refused("experience.history_unavailable")
    return dict(
        found, source_summary=_source_summary(found["source_counts"]), **_review_recovery_notice()
    )


def record_experience(request: PortfolioResearchOperationRequest, caller: str) -> dict[str, object]:
    """Commit a review with its verdict, run aggregates and rendered experience before replying.
    A note missing a part, or one on an unfinished trial or Task, is refused by name."""
    assert request.review_subject and request.review_verdict and request.review_note is not None
    layer, unit = request.review_subject.split(":", 1)
    note = request.review_note
    try:
        text = experiences.note_text(
            note.get("hypothesis"), note.get("method"), note.get("conclusion"), note.get("lessons")
        )
        trials = note.get("trials")  # a review task's: the trials it reviewed
        about = experiences.about(note["lessons"])
        held = history.record_review(
            layer, unit, request.review_verdict, text, caller, trials, about
        )
    except experiences.NoteIncomplete as error:
        code = error.failure.code
        field = f"review_note.{error.key}"
        words = str(worded("protocol.error.field")).format(field=field)
        return {
            "status": "REFUSED",
            "failure_code": code,
            **refusal_words(code),
            "detail": f"{worded(code)} {words}",
            "fields": [["review_note", error.key]],
        }
    except (DataError, ValueError) as error:  # the note's or the history's own code
        answer = refused(public_failure(error, "experience.history_unavailable"))
        if isinstance(error, DataError) and error.failure.code == "experience.fact_unresolved":
            answer["detail"] = f"{answer['detail']} Here {error.failure.message}."
        return answer
    usage = {
        "input_tokens": held.get("gen_ai.usage.input_tokens"),
        "output_tokens": held.get("gen_ai.usage.output_tokens"),
        "cost_usd": held.get("cost_usd"),
    }
    missing = [name for name, value in usage.items() if value is None]
    usage_notice = (
        str(worded("experience.usage_not_reported", slots={"fields": ", ".join(missing)}))
        if missing
        else None
    )
    return {
        "status": "RECORDED",
        "note_id": held["note_id"],
        "verdict": held["verdict"],
        **usage,
        "seconds": held["seconds"],
        "place": held.get("place", []),
        "trials": held.get("trials", []),
        "lessons": held["lessons"],
        "usage_notice": usage_notice,
        **_which_fits(held["lessons"]),
    }


def _which_fits(lessons: list[dict[str, Any]]) -> dict[str, object]:
    """What to say of the earlier lessons an answer names, where it names any."""
    if not any(one["earlier"] for one in lessons):
        return {}
    return {"detail": str(worded("experience.lesson.which_fits"))}


def correct_lesson(request: PortfolioResearchOperationRequest, caller: str) -> dict[str, object]:
    """Commit what a lesson is about from now on, and answer the earlier ones about the same."""
    assert request.lesson_id is not None
    try:
        named = lessons.about(request.lesson_about)
    except ValueError:
        return refused("experience.about_invalid")
    try:
        held = history.set_lesson_about(request.lesson_id, named, caller)
    except (DataError, ValueError) as error:  # the lesson's or the history's own code
        return refused(public_failure(error, "experience.history_unavailable"))
    return {"status": "RECORDED", **held, **_which_fits([held])}


def weigh_lesson(
    request: PortfolioResearchOperationRequest,
    caller: str,
    own: Callable[[str], bool] | None = None,
) -> dict[str, object]:
    """Commit what a later work or lesson found of an earlier lesson, and answer how it stands and
    whether the finding counts; `own` says whether the call is from a session of the goal named."""
    assert request.lesson_id and request.lesson_found and request.lesson_by and request.lesson_why
    kind, unit = request.lesson_by.split(":", 1)
    try:
        held = history.record_finding(
            request.lesson_id, request.lesson_found, (kind, unit), request.lesson_why, caller, own
        )
    except (DataError, ValueError) as error:  # the finding's or the history's own code
        return refused(public_failure(error, "experience.history_unavailable"))
    waits = held.pop("waits_for")
    detail = None if waits is None else str(worded(f"experience.finding_waits_for_{waits}"))
    return {"status": "RECORDED", **held, "counted": waits is None, "detail": detail}


def _direction(one: Direction) -> KeptDirection:
    back = one.taken_back_us
    return KeptDirection(
        id=one.id,
        said=one.said,
        said_at=_moment(one.said_us),
        goal_id=one.goal,
        taken_back_at=None if back is None else _moment(back),
    )


def kept_directions(_operations: object) -> tuple[KeptDirection, ...]:
    """What the person said of how research should go, for a tool to answer from."""
    opened = history.opened_log()
    if opened is None:
        raise ValueError("experience.history_unavailable")
    return tuple(_direction(one) for one in directions.every(*opened))


def _moment(at_us: int) -> str:
    return datetime.fromtimestamp(at_us / 1e6, UTC).isoformat()


def route_directions(call: WorkspaceOperationCall[_ExperienceHost]) -> dict[str, object]:
    """Keep what the person said of how research should go, or take one back by their words."""
    request, opened = call.request, history.opened_log()
    if opened is None:
        return refused("experience.history_unavailable")
    log, workspace = opened
    goal = call.operations.goals.attributed_goal(REQUEST_PROVENANCE.get())
    within = None if goal is None else str(goal.goal_id)
    actor = ("person" if call.caller == "HUMAN" else "agent", call.caller)
    said, status = str(request.direction_said), "KEPT"
    try:
        if request.operation == "DIRECTION_KEEP":
            held = directions.keep(log, said, workspace=workspace, goal=within, actor=actor)
        else:
            status = "TAKEN_BACK"
            held = directions.take_back(
                log, str(request.direction_id), said, workspace=workspace, goal=within, actor=actor
            )
    except DataError as error:  # the direction's or the log's own code
        code = public_failure(error, "experience.history_unavailable")
        if code != directions.AMBIGUOUS:
            return refused(code)
        named = directions.fitting(directions.every(log, workspace), str(request.direction_id))
        return refused(code) | {"detail": f"{worded(code)} {', '.join(one.id for one in named)}"}
    detail = str(worded(f"direction.{status.lower()}"))
    return {"status": status, **asdict(_direction(held)), "detail": detail}


def run_with_hypothesis(
    application: _ExperimentRunner,
    request: PortfolioResearchOperationRequest,
    caller: str,
    agent_execution: AgentExecutionBinding | None,
) -> dict[str, object]:
    """Admit the requested trial with its stated hypothesis and goal."""
    assert request.experiment_plan_hash is not None
    provenance = REQUEST_PROVENANCE.get()
    return application.run(
        request.experiment_plan_hash,
        caller=caller,
        agent_execution=agent_execution,
        hypothesis_id=request.experience_hypothesis,
        expected_goal=provenance.goal_id if provenance else None,
    )


def route(call: WorkspaceOperationCall[_ExperienceHost]) -> dict[str, object]:
    """Serve a experience operation."""
    handlers = {
        "EXPERIENCE_READ": read_experience,
        "EXPERIENCE_CLASS": read_experience_class,
        "EXPERIENCE_RECALL": recall_experience,
    }
    if call.request.operation.startswith("DIRECTION_"):
        return route_directions(call)
    if call.request.operation == "EXPERIENCE_RECORD":
        return record_experience(call.request, call.caller)
    if call.request.operation == "EXPERIENCE_ABOUT":
        return correct_lesson(call.request, call.caller)
    if call.request.operation == "EXPERIENCE_WEIGH":
        own = partial(call.operations.goals.own_session, REQUEST_PROVENANCE.get())
        return weigh_lesson(call.request, call.caller, own)
    if call.request.operation == "EXPERIENCE_BRIEF":
        return read_experience_brief(call.request, call.operations.goals.store)
    return handlers[call.request.operation](call.request)
