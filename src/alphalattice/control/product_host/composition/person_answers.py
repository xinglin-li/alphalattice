"""The person's own answer, given on the page, to a question an agent asked.

A click names the question's id and one of its choices; the Host takes the words, the scope and
the request each choice sends from the question it stored. The answer is written by the setting's
present owner and kept on the question with its road, `page` or `conversation`. The first answer
wins on either road. The record says which road carried it, never who was at the keyboard.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, MutableMapping
from contextlib import AbstractContextManager, nullcontext, suppress
from datetime import UTC, datetime
from pathlib import Path
from time import monotonic
from typing import Any, Final, Protocol
from uuid import UUID

from alphalattice.control.product_host.composition.pending_decisions import PERSON
from alphalattice.control.product_host.composition.plain_refusals import refused
from alphalattice.evidence.alternative_evidence.sources.admission import evidence_source_consent
from alphalattice.interface.local_application.activity import refusal_code
from alphalattice.interface.local_application.cli_contract import (
    REQUEST_PROVENANCE,
    RequestProvenance,
    worded,
)
from alphalattice.interface.local_application.goals import (
    DAILY_REQUESTS,
    SETTING_QUESTIONS,
    Goal,
    asks_who_reads,
    daily_reading_limit,
    decision_hash,
    page_answers,
)
from alphalattice.interface.local_application.message_catalog import catalog_words
from alphalattice.interface.local_application.portfolio_research import (
    PortfolioResearchOperationRequest,
)
from alphalattice.interface.local_application.questions import (
    ANALYST_READS_QUESTION,
    DEPLOY_QUESTION,
    HOST_WORDED,
    NETWORK_QUESTION,
    AnalystReadLimit,
    network_question,
    offered_question,
    runs_as,
)
from alphalattice.interface.local_application.task_folder import goes_with_its_task
from alphalattice.kernel.door import AskedQuestion, Decisions, DoorRefusal
from alphalattice.kernel.execution import EVENTS, EventDeadline

_ROADS: Final = {"page": "person_answer.on_the_page", "conversation": "person_answer.relayed"}


class _Host(Protocol):
    """What an answer needs of the Host; its operations load this module, so it names no class."""

    goals: Any
    roads: Any
    automation: Any
    dispatcher: Any
    workspace_session: Any
    question_waits: MutableMapping[object, str]

    def page_open(self) -> bool:
        """Whether a page holding the Workbench's session is open."""

    def execute(
        self, request: PortfolioResearchOperationRequest, *, caller: str
    ) -> dict[str, object]:
        """Serve one operation."""


def stands(asked: AskedQuestion, words: str = "person_answer.stands") -> str:
    """The first answer in words, for whoever meets the question after it."""
    kept = asked.request
    choice = str(worded("person_answer.choice." + str(kept.get("choice", "")).lower()))
    road = str(worded(_ROADS[str(kept.get("road", "conversation"))]))
    return str(worded(words)).format(
        choice=choice,
        road=road,
        at=datetime.fromisoformat(kept["answered_at"]).astimezone(UTC).strftime("%Y-%m-%d %H:%M"),
    )


def _told(asked: AskedQuestion) -> bool:
    """Whether the question keeps its answer, which one settled by an earlier version may not."""
    return {"choice", "road", "answered_at"} <= asked.request.keys()


def held_answers(decisions: Decisions, codes: Iterable[str]) -> dict[str, AskedQuestion]:
    """The person's answers that still answer these questions about workspace settings, by code,
    from one read of the store: a setting's latest answer answers its own question, and a no
    answers any question about the setting."""
    about = {code: SETTING_QUESTIONS[code] for code in codes if code in SETTING_QUESTIONS}
    if not about:
        return {}
    standing = decisions.standing(sorted({each for asks in about.values() for each in asks}))
    latest = {
        code: next((held for held in standing if held.code in asks), None)
        for code, asks in about.items()
    }
    return {
        code: held
        for code, held in latest.items()
        if held is not None and (held.code == code or held.request["choice"] == "decline")
    }


def parts_owed(workspace: Path, asked: AskedQuestion) -> bool:
    """Whether a relayed daily yes still owes the SEC budget or who reads the filings, by what
    their owners recorded: the network opens last, since its record says the question is answered.
    A question that asked only for the budget and the network takes them in either order, and one
    answered another way is refused as answered."""
    used = set(asked.request.get("used", ()))
    if not asks_who_reads(asked.request) or not (asked.open or used):
        return False
    budget, *readers = (decision_hash(DAILY_REQUESTS[at][1]) for at in (0, 1, 3))
    if budget not in used or used.isdisjoint(readers):
        return True
    from .evidence_review_bundles import (  # lazy: only the network's own turn reads it
        analyst_answer_scoped,
        analyst_consent_for,
        analyst_reading_record,
    )

    consent, scope = evidence_source_consent(workspace), daily_reading_limit(asked.goal).review
    reading = analyst_consent_for(analyst_reading_record(workspace), scope)
    requested = DAILY_REQUESTS[0][1]
    return not (
        consent.matches_person_budget(
            requested["evidence_documents_per_issuer"],
            requested.get("evidence_total_documents"),
            requested.get("evidence_total_bytes"),
        )
        and reading is not None
        and analyst_answer_scoped(reading, str(scope))
    )


def _open(host: _Host) -> list[AskedQuestion]:
    """Every question that can still take an answer, each goal read once."""
    heads: dict[str, Goal | None] = {}
    return [asked for asked in host.goals.store.decisions.asked() if live(host, asked, heads)]


def goal_still_asks(asked: AskedQuestion, goal: Goal | None) -> bool:
    """A workspace committee question can remain after its issuing Goal completes."""
    return goal is not None and (
        goal.state == "OPEN" or (goal.state == "COMPLETE" and asked.code == "committee.daily")
    )


def live(host: _Host, asked: AskedQuestion, heads: dict[str, Goal | None]) -> bool:
    """Whether an open question can still take an answer: its goal goes on, or it asks of the
    workspace's own setting after a first use; its review still waits for it, no answer the
    person already gave covering it; and a network it
    asks to open is closed. `heads` keeps the goals this read has read."""
    if not page_answers(asked.code, asked.request):
        return False
    if asked.goal:
        if asked.goal not in heads:
            heads[asked.goal] = host.goals.store.head(UUID(asked.goal))
        if not goal_still_asks(asked, heads[asked.goal]):
            return False
    if asked.code == ANALYST_READS_QUESTION:
        from .evidence_review_bundles import analyst_question_covered  # lazy: only its question

        if analyst_question_covered(host.workspace_session.workspace, asked.request, asked.goal):
            return False
    if road := asked.request.get("road_id"):
        return host.roads.asks(str(road), asked.id)
    if asked.code == DEPLOY_QUESTION:  # its strategy was put to work by another yes
        owner = host.activations
        return owner is None or runs_as(asked.request["terms"]) not in owner.running()
    if asked.code in {"network.workspace_access", "network.asked_prices"}:
        return bool(network_question(host.workspace_session.workspace, host.dispatcher.clock()))
    return True


def waiting(host: _Host, caller: str) -> list[dict[str, Any]]:
    """Each question that waits for the person. Several sessions' copies of one question about a
    workspace setting are one row, and so is who reads the filings of one goal: while its first
    use's one question is open, a review's stands behind it. The page gets the click that takes
    each choice; an agent, which relays the person's words by the question's own request, gets
    none. A first use's question says beside it that the workspace goes with its task, where its
    folder was made for one."""
    rows: dict[str, dict[str, Any]] = {}
    found = _open(host)
    first = {asked.goal for asked in found if _opens_a_first_use(asked)}
    beside = _said_beside(host) if first else {}
    for asked in found:
        behind = asked.code == ANALYST_READS_QUESTION and asked.goal in first
        if behind and not asked.request.get("first_use_analyst_question"):
            continue
        row = rows.setdefault(
            asked.id if asked.code in HOST_WORDED else asked.code,
            {
                **_row(asked, caller),
                **(beside if _opens_a_first_use(asked) else {}),
                "asked_for": [],
            },
        )
        if asked.goal and asked.goal not in row["asked_for"]:
            row["asked_for"].append(asked.goal)
    return list(rows.values())


def _said_beside(host: _Host) -> dict[str, str]:
    """What stands beside a first use's question: that its workspace goes with its task, and that
    the daily updates it asks about run already, where the person turned them on by themselves."""
    told = [goes_with_its_task(host.workspace_session.workspace)]
    settings = None if host.automation is None else host.automation.settings()
    if settings is not None and settings.enabled:
        told.append(catalog_words()["person_answer.updates_run_already"])
    said = [one for one in told if one is not None]
    if not said:
        return {}
    return {
        "beside": " ".join(one["en"] for one in said),
        "beside_zh": "".join(one["zh-CN"] for one in said),
    }


def waiting_by_goal(host: _Host) -> dict[str, list[tuple[str, str]]]:
    """The questions that still wait for the person, by the goal each was asked in: its id and its
    words. A read of one gives it whole (`question_read`)."""
    found: dict[str, list[tuple[str, str]]] = {}
    for asked in _open(host):
        found.setdefault(str(asked.goal), []).append((asked.id, str(asked.request["words"])))
    return found


def network_asked(host: _Host) -> dict[str, Any]:
    """The question about the network the reading agent's own session asked last and that still
    waits, as an answer carries it: what it asked the person for, and nothing wider."""
    reader, about = REQUEST_PROVENANCE.get(), SETTING_QUESTIONS["network.workspace_access"]
    asked = [one for one in _open(host) if one.code in about and host.goals.asked(one, reader)]
    if not asked:
        return {}
    last = max(asked, key=lambda one: UUID(one.id).int)
    return {
        "person_questions": [offered_question(last.request, last.id, on_the_page=host.page_open())]
    }


def _opens_a_first_use(asked: AskedQuestion) -> bool:
    """Whether it is the one question a first use opens with."""
    return bool(
        asked.request.get("first_use_analyst_question") or asked.code == "network.daily_updates"
    )


def _row(asked: AskedQuestion, caller: str) -> dict[str, Any]:
    """One open question as the pending read lists it."""
    choices = page_answers(asked.code, asked.request) if caller == "HUMAN" else ()
    return {
        "kind": "PERSON_QUESTION",
        "decision_id": asked.id,
        "question_code": asked.code,
        "detail": asked.request["words"],
        "detail_zh": asked.request["words_zh"],
        "next_requests": {
            choice: {
                "operation": "DECISION_ANSWER",
                "decision_id": asked.id,
                "decision_answer": choice,
            }
            for choice in choices
        },
    }


def question_read(
    host: _Host, request: PortfolioResearchOperationRequest, caller: str
) -> dict[str, object]:
    """One question the reading agent's own session asked, with its answer once it has one by
    either road; to any other reader it is no question that waits.

    An open one is given whole, as it was asked, so a session that took its goal since can put it
    to the person again. With `wait_seconds` an open question's read waits for the answer that
    long, only while the Workbench is open: without it the answer can come in the conversation
    alone, which the waiting agent would hold up.
    """
    asked_id = str(request.decision_id)
    decisions, reader = host.goals.store.decisions, REQUEST_PROVENANCE.get()

    def read() -> AskedQuestion | None:
        with decisions.answering:  # an answer being written is read once its owner wrote it
            found = next(iter(decisions.asked(asked_id)), None)
        return found if found is not None and host.goals.asked(found, reader) else None

    deadline = monotonic() + (request.wait_seconds or 0)
    held = object()  # this read's own mark, there only while it is held
    with EVENTS.subscribed(("question", asked_id)) as moved:
        heard, asked = 0, read()
        while (
            asked is not None
            and asked.open
            and live(host, asked, {})
            and host.page_open()
            and (left := deadline - monotonic()) > 0
        ):
            host.question_waits[held] = asked_id
            try:
                with suppress(EventDeadline):
                    heard = moved.wait(heard, timeout=left, what=f"question {asked_id}")
            finally:
                del host.question_waits[held]
            asked = read()
    if asked is None or not (live(host, asked, {}) if asked.open else _told(asked)):
        return refused("door.decision_not_pending")
    body: dict[str, object] = {
        "status": "PENDING_DECISIONS",
        "decision_id": asked_id,
        "standing": [],  # one question stands beside nothing
    }
    if not asked.open:
        kept = asked.request
        answered = {key: kept[key] for key in ("choice", "road", "answered_at")}
        given = stands(asked, "person_answer.given")
        body |= {"decisions": [], "counts": {}, "answered": answered, "detail": given}
        if road := kept.get("road_id"):  # a review's question: its road goes on by that answer
            body["next_requests"] = {"run": {"operation": "ROAD_RUN", "road_id": str(road)}}
        return body
    shown = host.page_open()
    return {
        **body,
        "decisions": [{**_row(asked, caller), "waits_on": PERSON}],
        "counts": {"PERSON_QUESTION": 1},
        "workbench_open": shown,
        **(
            {"person_questions": [offered_question(asked.request, asked.id, on_the_page=shown)]}
            if caller != "HUMAN" and not request.wait_seconds
            else {}
        ),
        "detail": worded("person_answer.waits" if shown else "person_answer.workbench_closed"),
    }


def answer(host: _Host, request: PortfolioResearchOperationRequest) -> dict[str, object]:
    """Take the person's click: settle the question it names, then have its owner write it.

    The question is settled first, so an answer relayed at the same moment meets it settled; an
    owner that refuses gives the question back, still open. An agent may relay here only a no
    that sends its owner nothing, to a question its own session asked; a yes keeps its own
    request.
    """
    provenance = REQUEST_PROVENANCE.get()
    relayed = provenance is not None and provenance.relayed
    decisions, choice = host.goals.store.decisions, str(request.decision_answer)
    found = decisions.asked(str(request.decision_id))
    if not found:
        return refused("door.decision_not_pending")
    [asked] = found
    answers = page_answers(asked.code, asked.request)
    if relayed and (answers.get(choice) != () or not host.goals.asked(asked, provenance)):
        return refused("door.person_required")
    if not asked.open:
        body = refused("door.decision_not_pending")
        return {**body, **({"detail": stands(asked)} if _told(asked) else {})}
    if choice not in answers:
        return refused("door.decision_answer_invalid")
    # Read before a road is held: whether a question still asks is the road's own read.
    goals = {each.id: each.goal for each in _open(host)}
    if asked.id not in goals:
        return refused("door.decision_not_pending")
    checkpoint = asked.request.get("road_id")
    holding: AbstractContextManager[object] = (
        host.roads.hold_person_question(str(checkpoint), asked.id)
        if checkpoint
        else nullcontext(asked)
    )
    with holding as current:
        if current is None:
            return refused("door.decision_not_pending")
        # One click on a workspace setting answers every session's copy of the question.
        # One worded for its own asking, about one strategy or one review, is answered alone.
        copies = () if relayed or asked.code in HOST_WORDED else (asked.code,)
        said = {
            "choice": choice,
            "road": "conversation" if relayed else "page",
            "at": host.dispatcher.clock().isoformat(),
        }
        try:
            settled = decisions.settle_asked(
                **said,
                question_id=asked.id,
                codes=copies,
                # A yes stands once its owner has written it (`network_set`).
                stands=asked.code in SETTING_QUESTIONS and not answers[choice],
            )
        except DoorRefusal as error:
            return refused(error.failure_code)
        body = _write(host, asked, answers[choice] or _written_no(asked.code, choice), relayed)
        if refusal_code(body) is not None:
            decisions.reopen_asked(settled)
            return body
        held = set(host.question_waits.values())
        waits = [each in held for each in settled if each in goals]
        for each in settled:
            EVENTS.publish(("question", each))
    row = {
        "recorded_at": said["at"],
        "operation": request.operation,
        "status": "DECISION_ANSWERED",
        "task_id": None,
        "answered": {"question_code": asked.code, "question": asked.request["words"], **said},
    }
    if not relayed:  # a relayed answer is in its goal's record with the relay itself
        for goal in sorted({goals[each] for each in settled if goals.get(each)}):
            host.goals.store.attribute(UUID(goal), row)
    return {
        "status": "DECISION_ANSWERED",
        "decision_id": asked.id,
        "decision_answer": choice,
        "question_code": asked.code,
        "road": said["road"],
        "agent_waiting": all(waits),
        **({"attributed_goal_id": asked.goal} if asked.goal and not relayed else {}),
    }


def _written_no(code: str, choice: str) -> tuple[dict[str, Any], ...]:
    """What a no is written as beside its own question: one to turning the network on turns it
    off, as the person does in Settings, so that no question they ask later opens it either."""
    return (dict(DAILY_REQUESTS[4][1]),) if (code, choice) == (NETWORK_QUESTION, "decline") else ()


def _write(
    host: _Host, asked: AskedQuestion, requests: tuple[dict[str, Any], ...], relayed: bool
) -> dict[str, object]:
    """Send what the choice means to its owner, as the person's own request: none, one, or the
    daily yes's three, up to the first one refused."""
    if not requests:
        return {"status": "OK"}
    limit = daily_reading_limit(asked.goal) if asked.code == "network.daily_updates" else None
    if asked.code == ANALYST_READS_QUESTION:
        issued = asked.request
        if issued.get("first_use_analyst_question"):
            issued = {**issued, "analyst_review": f"first-use:{asked.goal}"}
        limit = AnalystReadLimit.from_question(issued)
    token = REQUEST_PROVENANCE.set(
        RequestProvenance(analyst_read_limit=limit, answers=asked.id, relayed=relayed)
    )
    try:
        return _in_turn(host, *requests)
    finally:
        REQUEST_PROVENANCE.reset(token)


def _in_turn(host: _Host, request: dict[str, Any], *after: dict[str, Any]) -> dict[str, object]:
    """The answer to the last request sent: each goes only once the one before it was taken."""
    body = host.execute(PortfolioResearchOperationRequest(**request), caller="HUMAN")
    return _in_turn(host, *after) if after and refusal_code(body) is None else body


def network_set(host: _Host, *, enabled: bool | None) -> None:
    """The person set the workspace's network, themselves or by words an agent relayed: earlier
    answers about it stand no longer, and the one this carries stands from here. Set on the
    page, or turned off by words that answer no question, it also answers what is still open about
    it, but for the daily question's yes, which covers more than the network."""
    provenance = REQUEST_PROVENANCE.get()
    decisions = host.goals.store.decisions
    about = SETTING_QUESTIONS["network.workspace_access"]
    decisions.end_standing(about, but=provenance.answers if provenance else None)
    answers = tuple(one for one in about if one != "network.daily_updates") if enabled else about
    said = provenance is not None and provenance.relayed
    stops = provenance is not None and provenance.answers is None and not enabled
    if (not said or stops) and any(asked.code in answers for asked in decisions.asked()):
        for each in decisions.settle_asked(
            "approve" if enabled else "decline",
            road="conversation" if said else "page",
            at=host.dispatcher.clock().isoformat(),
            codes=answers,
            stands=True,
        ):
            EVENTS.publish(("question", each))


def unanswered(host: _Host, proposed: list[Any], answer: Mapping[str, object]) -> dict[str, object]:
    """An answer with the questions its owner put, without those the person already answered:
    a yes or a no to a workspace setting stands until they act on that setting again."""
    kept: list[Any] = []
    asked: set[object] = set()
    told: list[str] = []
    codes = [str(q.get("code")) if isinstance(q, Mapping) else "" for q in proposed]
    answers = held_answers(host.goals.store.decisions, codes)
    for question, code in zip(proposed, codes, strict=True):
        held = answers.get(code)
        if held is None:
            kept.append(question)
        else:
            asked.add(question["words"])
            told.append(f"{stands(held)} {worded('person_answer.until_changed')}")
    if not told:
        return dict(answer)
    body = {key: value for key, value in answer.items() if key != "person_questions"}
    said = answer.get("detail")  # a stop whose words are the question itself keeps none of them
    words = [str(said)] if said and said not in asked else []
    detail = " ".join(dict.fromkeys([*words, *told]))
    return {**body, **({"person_questions": kept} if kept else {}), "detail": detail}
