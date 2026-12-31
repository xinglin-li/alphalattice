"""What a goal's opening and its end decide, and what of them is kept as they happen."""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from typing import Any, ClassVar
from unittest.mock import Mock
from uuid import UUID, uuid4

import numpy as np
import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.control.product_host.composition.goals import USAGE_EVENT, GoalApplication
from alphalattice.control.product_host.composition.portfolio_operations_dispatch import (
    PortfolioOperationsDispatch,
)
from alphalattice.control.product_host.publication.goals import (
    opened_by_host,
    session_work_declaration,
    session_work_operation,
)
from alphalattice.control.task_control.registry import (
    AdmissionRefused,
    DuckDbTaskControlRegistry,
    resolve_task_control_database,
)
from alphalattice.control.workspace_runtime.mutation_gate import WorkspaceMutationGate
from alphalattice.foundation.data_layer import (
    directions,
    earlier_works,
    encoders,
    history,
    recall,
    work_words,
)
from alphalattice.foundation.data_layer import history_file_tries as tries
from alphalattice.foundation.data_layer.history_work_facts import unsent
from alphalattice.interface.local_application import goal_history
from alphalattice.interface.local_application.cli_contract import (
    REQUEST_LANGUAGE,
    RequestProvenance,
    worded,
)
from alphalattice.interface.local_application.goals import (
    Goal,
    GoalCompletion,
    GoalDeclaration,
    GoalSession,
    GoalSubmission,
)
from alphalattice.interface.local_application.operations import GRAMMAR
from alphalattice.interface.local_application.portfolio_research import (
    PortfolioResearchOperationRequest as Request,
)
from alphalattice.interface.local_application.portfolio_research import decision_hash
from alphalattice.interface.local_application.questions import PersonConfirmation
from tests._support.goal_stores import goal_store
from tests._support.history_fixtures import FILE_ENTRY, instructed
from tests._support.history_fixtures import recording_history as recording_history
from tests._support.workspace_reporting import report_workspace
from tests.alternative_evidence_desk.planted_corpus import review_store
from tests.portfolio_strategy_lab.goal_support import DECLARATION, NOW, _submission
from tests.workspace_task_runner.task_control_support import task_contract

TEST_SOURCE = "src/alphalattice/control/product_host/composition/goals.py"


@pytest.mark.proves("composition.only_a_finished_first_use_owns_its_last_delegated_network_state")
@pytest.mark.parametrize(
    ("kind", "state", "changes", "expected"),
    [
        ("FIRST_USE", "CLOSED", [True], True),
        ("FIRST_USE", "OPEN", [True], False),
        ("FIRST_USE", "CLOSED", [True, False], False),
        ("FIRST_USE", "CLOSED", [False, True], True),
        ("RESEARCH", "CLOSED", [True], False),
    ],
    ids=("ended", "open", "turned-off-since", "turned-on-again", "a-research"),
)
def test_network_cleanup_uses_only_a_finished_first_uses_last_delegated_choice(
    tmp_path, kind, state, changes, expected
):
    from datetime import UTC, datetime
    from types import SimpleNamespace

    from alphalattice.control.product_host.composition.goals import GoalApplication

    entries = [
        {
            "operation": "NETWORK_ACCESS_SET",
            "delegation": "first-use-goal:one",
            "network_enabled": enabled,
        }
        for enabled in changes
    ]
    store = SimpleNamespace(attributed=lambda _: entries)
    app = GoalApplication(
        store,
        lambda: datetime(2026, 1, 1, tzinfo=UTC),
        lambda *_: {},
        lambda *_: None,
        lambda *_: None,
        workspace=tmp_path,
    )
    goal = SimpleNamespace(
        declaration=SimpleNamespace(kind=kind, first_use_list=None),
        state=state,
        goal_id="one",
        intent_registered_at=datetime(2026, 1, 1, tzinfo=UTC),
    )
    assert app.network_left_open(goal) is expected


TRIAL_STEPS = {
    "NETWORK_ACCESS_SET",
    "WORKSPACE_PREPARE_CONFIRM",
    "EVIDENCE_CONSENT_SET",
    "EVIDENCE_INSTALL",
}
ASKED = "Show me a five-minute trial."


@pytest.mark.proves("composition.a_trials_sentence_delegates_its_own_steps_until_its_end")
@pytest.mark.parametrize(
    ("sentence", "own_workspace", "state", "hours", "delegates"),
    [
        (ASKED, True, "OPEN", 23.9, True),
        ("给我看一个五分钟试用。", True, "OPEN", 0, True),
        ("Show me what this does.", True, "OPEN", 0, False),
        ("No, I do not want a trial.", True, "OPEN", 0, False),
        ("五分钟试用会下载什么\uff1f", True, "OPEN", 0, False),
        (ASKED, False, "OPEN", 0, False),
        (ASKED, True, "ABANDONED", 0, False),
        (ASKED, True, "COMPLETE", 0, False),
        (ASKED, True, "OPEN", 24, False),
    ],
    ids=[
        "asked",
        "chinese",
        "no-trial-named",
        "declined",
        "chinese-question",
        "elsewhere",
        "stopped",
        "reported",
        "past-its-hours",
    ],
)
def test_a_trials_sentence_delegates_its_four_steps_until_its_end(
    tmp_path, sentence, own_workspace, state, hours, delegates
):
    """The person's sentence lets the agent take the trial's four steps, and no other, in the
    trial's own workspace until it ends or a day has passed."""
    from datetime import UTC, datetime, timedelta
    from types import SimpleNamespace

    from alphalattice.control.product_host.composition.goals import GoalApplication
    from alphalattice.interface.local_application.portfolio_research import PERSON_DECISIONS

    opened = datetime(2026, 12, 22, 9, tzinfo=UTC)
    ledger = [
        {
            "operation": "NETWORK_ACCESS_SET",
            "delegation": "tryout-goal:one",
            "network_enabled": True,
        }
    ]
    app = GoalApplication(
        SimpleNamespace(attributed=lambda _: ledger),
        lambda: opened + timedelta(hours=hours),
        lambda *_: {},
        lambda *_: None,
        lambda *_: None,
        workspace=tmp_path,
        tryout=own_workspace,
    )
    goal = SimpleNamespace(
        declaration=SimpleNamespace(kind="TRYOUT", objective=sentence),
        state=state,
        goal_id="one",
        intent_registered_at=opened,
    )
    agent = {step for step in PERSON_DECISIONS if app.delegation(goal, step, "EXTERNAL_AUTOMATION")}
    assert agent == (TRIAL_STEPS if delegates else set())
    assert app.network_left_open(goal) is not delegates
    assert not any(app.delegation(goal, step, "HUMAN") for step in TRIAL_STEPS)


SENTENCE = "帮我找一个低波动的策略\uff0c少碰大盘股"
CLAUDE = RequestProvenance(vendor="claude-code", session="00000000-0000-0000-0000-000000000001")
CODEX = RequestProvenance(vendor="codex", session="00000000-0000-0000-0000-000000000002")


@pytest.fixture
def goals(recording_history: str, tmp_path: Path) -> GoalApplication:
    """The goals of an empty workspace whose history records."""
    workspace = report_workspace(tmp_path, workspace_id=recording_history)
    return GoalApplication(
        goal_store(tmp_path / "artifacts", recording_history),
        lambda: NOW,
        lambda _request, _caller: {},
        lambda _task: NOW + timedelta(seconds=10),
        lambda _task: None,
        workspace=workspace,
    )


def _opened(
    goals: GoalApplication,
    who: RequestProvenance = CLAUDE,
    declared: Any = None,
    by_host: bool = False,
    **given: str,
) -> dict[str, Any]:
    declaration = {**DECLARATION, "title": f"Facts {uuid4()}"} if declared is None else declared
    request = Request(operation="GOAL_OPEN", goal_declaration=declaration, **given)
    answer: dict[str, Any] = goals.operate(request, "EXTERNAL_AUTOMATION", who, by_host=by_host)
    assert answer["status"] == "GOAL_SAVED"
    return answer


def _opening(goal: str) -> tuple[dict[str, Any], str]:
    """What the goal's first revision says beside its own bytes, and the question it asks."""
    opened = history.opened_log()
    assert opened is not None
    [(attrs, text)] = opened[0].read(
        "SELECT e.attrs, x.text FROM event e JOIN event_text x USING (seq) WHERE"
        " e.type = 'goal.revised' AND e.subject_id = ? AND json_extract(e.attrs, '$.revision') = 1",
        (goal,),
    )
    return json.loads(attrs), json.loads(text)["declaration"]["objective"]


def _event(goal: str, kind: str) -> tuple[dict[str, Any], str]:
    """The goal's one event of this kind on the ledger."""
    opened = history.opened_log()
    assert opened is not None
    [(attrs, text)] = opened[0].read(
        "SELECT e.attrs, x.text FROM event e LEFT JOIN event_text x ON x.seq = e.seq"
        " WHERE e.type = ? AND e.subject_id = ?",
        (kind, goal),
    )
    return json.loads(attrs), text


@pytest.mark.proves(
    "composition.a_works_facts_are_kept_as_they_happen",
    "composition.a_work_names_its_instructions_as_it_begins",
)
@pytest.mark.parametrize("who", [CLAUDE, CODEX], ids=["claude-code", "codex"])
def test_an_opening_keeps_the_persons_sentence_and_who_opened_it(
    goals: GoalApplication, who: RequestProvenance
) -> None:
    """On this computer's ledger alone: the goal's record, which is handed on and printed, holds
    none of it. A step that no work left is refused, and nothing is opened."""
    earlier = goals.store.load(_opened(goals, who)["goal_hash"])
    left = GoalSubmission.model_validate(_submission(follow_ups=["Vary the list."]))
    ended = {"state": "COMPLETE", "submission": left, "revision": 2}
    checked = GoalCompletion(checked_at=NOW, sessions=(), request_count=1)
    ended |= {"completion": checked, "parent_hash": earlier.goal_hash}
    fields = {name: getattr(earlier, name) for name in Goal.model_fields if name != "goal_hash"}
    goals.store.publish(Goal.seal(**fields | ended), earlier.goal_hash)
    step = f"{str(earlier.goal_id)[-8:]}-a"
    for unknown in (step[:-1] + "b", "00000000-a"):
        with pytest.raises(ValueError, match=r"goal\.step_unknown"):
            _opened(goals, who, from_step=unknown)
    opened = _opened(goals, who, person_sentence=SENTENCE, from_step=step)

    said, objective = _opening(opened["goal_id"])
    assert (said["sentence"], objective) == (SENTENCE, DECLARATION["objective"])
    assert (said["host"], said["step"]) == (who.vendor, step)
    assert said["asks"] == ["considered", "taught"] == list(opened["end_asks"])
    goal = goals.store.load(opened["goal_hash"])
    assert SENTENCE not in goal.model_dump_json() and SENTENCE not in json.dumps(opened)
    assert {"AGENTS.md", "alphalattice_cro"} <= instructed("goal", opened["goal_id"])

    goals.store.bind(GoalSession(vendor=who.vendor, session_id=who.session), goal.goal_id)
    words = "Leave that conclusion open."
    document = {
        "operation": "GOAL_NOTE",
        "goal_hash": goal.goal_hash,
        "change_reason": "Record the person's response",
        "goal_statement": {
            "statement_id": "person-response",
            "kind": "PM_RESPONSE",
            "attribution": "PM",
            "text": words,
            "disposition": "REJECTED",
        },
    }
    confirmation = PersonConfirmation(
        question="What do you make of this conclusion?",
        words=words,
        decision_hash=decision_hash(document),
    )
    note = Request(**document, person_confirmation=confirmation)
    assert goals.relayed(note, "EXTERNAL_AUTOMATION", goal, who) is not None
    goals.operate(note, "EXTERNAL_AUTOMATION", replace(who, relayed=True))
    end = Request(operation="GOAL_ABANDON", goal_id=goal.goal_id, change_reason="Set this aside.")
    closed = goals.operate(end, "EXTERNAL_AUTOMATION", who)
    reread = goals.operate(Request(operation="GOAL_NARRATIVE", goal_id=goal.goal_id), "HUMAN")

    ledger = history.opened_log()
    assert ledger is not None
    [(actor_kind, actor_id)] = ledger[0].read(
        "SELECT actor_kind, actor_id FROM event WHERE type = 'feedback.given' AND subject_id = ?",
        (opened["goal_id"],),
    )
    assert (actor_kind, actor_id) == ("agent", f"{who.vendor}:{who.session}")
    assert _event(opened["goal_id"], "feedback.given") == (
        {"adopted": False, "relayed": True},
        words,
    )
    assert _event(opened["goal_id"], "goal.closed")[1] == "Set this aside."
    assert (reread["head_hash"], reread["goal"]["state"]) == (closed["goal_hash"], "ABANDONED")
    assert reread["goal"]["statements"][0]["text"] == words
    assert _opening(opened["goal_id"]) == (said, objective)
    assert goals.store.load(earlier.goal_hash) == earlier


@pytest.mark.proves("composition.only_a_works_own_end_has_it_sent_on")
@pytest.mark.parametrize("named", [True, False], ids=["a-receiver", "no-receiver"])
def test_a_work_is_to_be_sent_on_by_the_write_that_ends_it_alone(
    goals: GoalApplication, monkeypatch: pytest.MonkeyPatch, named: bool
) -> None:
    """A submit that ends nothing owes nothing; the end that holds owes the work once, in the
    language it was asked in, and a work that ended with no receiver named is never owed."""
    monkeypatch.setattr(goal_history, "remote_spans", lambda: object() if named else None)
    opened = _opened(goals)
    this = UUID(opened["goal_id"])
    log = history.opened_log()
    assert log is not None
    short = Request(operation="GOAL_SUBMIT", goal_id=this, goal_submission=_submission())
    refused = goals.operate(short, "EXTERNAL_AUTOMATION", CLAUDE)
    assert (refused["status"], refused["goal_id"]) == ("INCOMPLETE", opened["goal_id"])
    assert unsent(*log) == {}
    spoken = REQUEST_LANGUAGE.set("zh")
    try:
        left = Request(operation="GOAL_ABANDON", goal_id=this, change_reason="Too late.")
        goals.operate(left, "EXTERNAL_AUTOMATION", CLAUDE)
    finally:
        REQUEST_LANGUAGE.reset(spoken)
    assert unsent(*log) == ({opened["goal_id"]: "zh"} if named else {})
    instructed("goal", opened["goal_id"])  # the look its opening started has ended


@pytest.mark.proves("composition.a_works_facts_are_kept_as_they_happen")
@pytest.mark.parametrize("opening", [None, SENTENCE], ids=["given-late", "given-at-its-opening"])
def test_the_first_sentence_a_work_is_given_stands(
    goals: GoalApplication, opening: str | None
) -> None:
    """A later request may bring it, and none after it changes what the person asked; one that
    holds a credential is not written, and the goal's own words stay as they were."""
    given = {} if opening is None else {"person_sentence": opening}
    goal = goals.store.load(_opened(goals, **given)["goal_hash"])
    goal_history.asked(goal, "Use sk-" + "a" * 24, "EXTERNAL_AUTOMATION")
    before = goal_history.sentence(goal)
    for said in (SENTENCE, "Something else."):
        goal_history.asked(goal, said, "EXTERNAL_AUTOMATION")

    assert (before, goal_history.sentence(goal)) == (opening, SENTENCE)
    assert goal_history.owed(goal) == ("considered", "taught")


@pytest.mark.proves("composition.a_works_facts_are_kept_as_they_happen")
def test_a_goals_end_owes_what_its_own_opening_asked(goals: GoalApplication) -> None:
    """A research says what it considered and did not run, none included; it is incomplete until
    then. The end is one sentence on the ledger."""
    opened = _opened(goals)
    goal_id = UUID(opened["goal_id"])

    def submit(**more: Any) -> dict[str, Any]:
        document = _submission(**more)
        request = Request(operation="GOAL_SUBMIT", goal_id=goal_id, goal_submission=document)
        answer: dict[str, Any] = goals.operate(request, "EXTERNAL_AUTOMATION", CLAUDE)
        return answer

    silent = submit()
    assert silent["status"] == "INCOMPLETE"
    assert "goal.considered_unanswered" in {one["code"] for one in silent["missing"]}
    dropped = {"idea": "Trade it every day.", "why": "The costs would take the lead."}
    for answered in ([], [dropped]):
        given = GoalSubmission.model_validate(_submission(considered=answered))
        assert given.model_dump(mode="json")["considered"] == answered
    unsaid = GoalSubmission.model_validate(_submission())
    assert "considered" not in unsaid.model_dump(mode="json"), "a kept goal's hash would move"
    told = submit(considered=[dropped])
    assert "goal.considered_unanswered" not in {one["code"] for one in told.get("missing", ())}


@pytest.mark.proves("composition.a_works_facts_are_kept_as_they_happen")
@pytest.mark.parametrize("by_host", [True, False], ids=["the_host", "an_agent"])
def test_a_goal_is_its_openers_however_its_declaration_reads(
    goals: GoalApplication, by_host: bool
) -> None:
    """One the Host opened at a Session's first request owes nothing more and asks nothing; an
    agent's own, in the same words, keeps its question and what its end owes."""
    declared = session_work_declaration("EXPERIMENT_RUN", "claude-code")
    opened = _opened(goals, declared=declared, by_host=by_host)

    said, _objective = _opening(opened["goal_id"])
    assert "sentence" not in said
    assert ("asks" in said, "end_asks" in opened) == (not by_host, not by_host)
    store, goal = goals.store, UUID(opened["goal_id"])
    head = store.head(goal)
    assert head is not None
    work, question = (None, declared["objective"]) if not by_host else ("EXPERIMENT_RUN", None)
    assert store.question(head, store.attributed(goal)) == question
    listed = store.listing(limit=25, cursor=None)["goals"]
    assert [row["session_work"] for row in listed] == [work]
    shown = goals.operate(Request(operation="GOAL_SHOW", goal_id=goal), "HUMAN")
    assert shown["goal"]["session_work"] == work


@pytest.mark.proves("composition.a_works_facts_are_kept_as_they_happen")
@pytest.mark.parametrize(
    ("at_a_try", "at_the_end", "told"),
    [
        pytest.param(None, None, True, id="nobody-said"),
        pytest.param((), None, False, id="a-version-said-none"),
        pytest.param(None, [], False, id="its-end-said-none"),
    ],
)
def test_an_end_says_once_that_no_idea_left_out_was_written_down(
    goals: GoalApplication, at_a_try: tuple[()] | None, at_the_end: list[Any] | None, told: bool
) -> None:
    """Of a research whose files were judged; it stops nothing."""
    declared = session_work_declaration("STRATEGY_JUDGE", "codex")
    goal = _opened(goals, CODEX, declared=declared, by_host=True)["goal_id"]
    log, workspace = tries.ledger()
    version = replace(FILE_ENTRY, goal=goal, considered=at_a_try)
    tries.enter(log, workspace, version, actor=("agent", "codex"))
    left = {"criterion_id": "recorded", "answer": "NOT_ASSESSED", "note": "Nothing was run."}
    document = {"outcome": "NOT_ACHIEVED", "summary": "No.", "criteria": [left]}
    document |= {} if at_the_end is None else {"considered": at_the_end}
    request = Request(operation="GOAL_SUBMIT", goal_id=UUID(goal), goal_submission=document)

    ended = goals.operate(request, "EXTERNAL_AUTOMATION", CODEX)

    assert ended["status"] == "COMPLETE", ended
    assert ("weighed and left out" in str(worded(ended["closure_message_id"]))) is told


@pytest.mark.proves("composition.a_works_facts_are_kept_as_they_happen")
def test_a_goal_the_host_opened_is_known_by_its_title() -> None:
    """Whatever request began it, one an earlier release named or worded otherwise too; never a
    question."""
    own = {session_work_declaration(operation, "codex")["title"] for operation in GRAMMAR}

    assert all(map(opened_by_host, [*map(str, own), "Session work: experiment plan"]))
    assert not any(map(opened_by_host, [None, "", "Session work: is it worth it?", "study plan"]))
    declared = GoalDeclaration.model_validate(session_work_declaration("STRATEGY_JUDGE", "codex"))
    began = declared.objective.partition("`: ")[0]
    worded = {"objective": f"{began}`: Judges one, as was said once.", "scope": "Said once."}
    earlier = declared.model_copy(update=worded)
    asked = declared.model_copy(update={"objective": "Is this one worth it?"})
    assert [*map(session_work_operation, (declared, earlier, asked))] == ["STRATEGY_JUDGE"] * 2 + [
        None
    ]


@pytest.mark.proves("composition.a_works_facts_are_kept_as_they_happen")
@pytest.mark.parametrize("reviewed", [False, True], ids=["open", "already_reviewed"])
def test_a_dropped_goal_keeps_why(goals: GoalApplication, reviewed: bool) -> None:
    """Its end is read from its own event, also where a review had closed it on the ledger."""
    goal = _opened(goals)["goal_id"]
    if reviewed:
        note = json.dumps({"hypothesis": "", "method": "", "conclusion": "", "lessons": []})
        history.record("review.completed", ("goal", goal), {"verdict": "PASS"}, text=note)
    request = Request(
        operation="GOAL_ABANDON", goal_id=UUID(goal), change_reason="The list is wrong."
    )
    goals.operate(request, "EXTERNAL_AUTOMATION", CLAUDE)

    ended = {"state": "dropped", "host": "claude-code"}
    assert _event(goal, "goal.closed") == (ended, "The list is wrong.")


@pytest.mark.proves("composition.a_works_facts_are_kept_as_they_happen")
@pytest.mark.parametrize("road", ["submitted", "abandoned"])
def test_an_end_names_the_model_the_session_itself_reported(goals, road):
    """Both closing roads take the latest reading of the session that submitted the end."""
    opened = _opened(goals, declared=PLAIN)
    goal = UUID(opened["goal_id"])
    lead = {"agent_vendor": "claude-code", "agent_session": CLAUDE.session}
    for agent, model in (("child", "small"), (CLAUDE.session, "older"), (CLAUDE.session, "newer")):
        reading = {"event_kind": USAGE_EVENT, "agent_id": agent, "model": model}
        goals.store.attribute(goal, lead | reading)
    assert (goals.session_model(CLAUDE), goals.session_model(CODEX)) == ("newer", None)

    if road == "submitted":
        assert _submitted(goals, opened)["status"] == "COMPLETE"
    else:
        request = Request(operation="GOAL_ABANDON", goal_id=goal, change_reason="Asked twice.")
        goals.operate(request, "EXTERNAL_AUTOMATION", CLAUDE)

    ended, _ = _event(str(goal), "goal.closed")
    assert (ended.get("host"), ended.get("model")) == ("claude-code", "newer")


PLAIN = DECLARATION | {"deliverables": [], "research": None}
"""A research whose end needs no study's result."""


def _ended(goals: GoalApplication, title: str, taught: dict[str, Any] | None, **came: Any) -> Any:
    """A research of this question that ended, with what it taught."""
    opened = _opened(goals, declared=PLAIN | {"title": title, "objective": title})
    left = {"criterion_id": "folds", "answer": "NOT_ASSESSED", "note": "Nothing was run."}
    document = {"outcome": "NOT_ACHIEVED", "summary": f"No: {title}", "criteria": [left]}
    document |= {"considered": [], "taught": taught, **came}
    request = Request(
        operation="GOAL_SUBMIT", goal_id=UUID(opened["goal_id"]), goal_submission=document
    )
    return opened, goals.operate(request, "EXTERNAL_AUTOMATION", CLAUDE)


@pytest.mark.proves("composition.a_research_ends_with_what_it_taught")
def test_a_research_ends_with_what_it_taught(goals: GoalApplication) -> None:
    """It is incomplete until it says so, and names a try only where there is one. Its lessons are
    on the ledger with its end, each with the earlier ones about the same, and nobody is asked to
    record them again; nothing new is an answer, with why."""
    lesson = {"lesson": "Calm names lag in a rally.", "about": [{"kind": "theme", "name": "calm"}]}
    silent = _ended(goals, "Do calm names lead?", None)[1]
    unknown = _ended(goals, "Do they lag?", {"lessons": [lesson | {"tries": [str(uuid4())]}]})[1]
    opened, first = _ended(goals, "Do calm names lead at all?", {"lessons": [lesson]})
    again = _ended(goals, "Do calm names lead now?", {"lessons": [lesson]})[1]
    empty = _ended(goals, "Is the list whole?", {"nothing_new": "It was known."})[1]

    assert [one["code"] for one in silent["missing"]] == ["goal.taught_unanswered"]
    assert [one["code"] for one in unknown["missing"]] == ["goal.taught_try_unknown"]
    assert first["status"] == again["status"] == empty["status"] == "COMPLETE"
    [said] = first["taught"]
    assert (said["lesson"], said["earlier"]) == (lesson["lesson"], [])
    assert "experience" not in first["next_requests"] and "detail" not in first
    [later] = again["taught"]
    assert [one["lesson_id"] for one in later["earlier"]] == [said["lesson_id"]]
    assert again["detail"] == worded("experience.lesson.which_fits") and empty["taught"] == []
    verdict, text = _event(opened["goal_id"], "review.completed")
    note = json.loads(text)
    assert (verdict["verdict"], note["lessons"]) == ("failure", [lesson["lesson"]])
    assert (note["hypothesis"], note["conclusion"]) == (
        "Do calm names lead at all?",
        "No: Do calm names lead at all?",
    )


@pytest.mark.proves("composition.a_research_opens_on_the_earlier_works_near_it")
def test_a_research_opens_on_the_earlier_works_near_it(goals: GoalApplication) -> None:
    """Those that failed first, with what they taught and the steps they left open, in the room
    they have; the same opening asked again hands the same. With nothing near it says so."""
    empty = _opened(goals, declared=PLAIN | {"title": "Alone"})["earlier"]
    lesson = {"lessons": [{"lesson": "Calm names lag in a rally."}]}
    steps = {"follow_ups": ["Try it with a floor.", "Try it by sector."]}
    passed = {"outcome": "PARTLY_ACHIEVED"}
    _ended(goals, "Do calm names lead in a fall?", lesson, **passed)
    failed = _ended(goals, "Do calm names lead in a rally?", lesson, **steps)[0]["goal_id"]
    _ended(goals, "Is the parking garage full?", {"nothing_new": "It was."})
    for n in range(2):
        long = {"lessons": [{"lesson": f"Calm {n} {i} " + "x" * 220} for i in range(3)]}
        _ended(goals, f"Do calm names lead, {n}? " + "y" * 140, long)
    _opened(goals, declared=PLAIN | {"title": "Taken"}, from_step=f"{failed[-8:]}-a")
    asked = PLAIN | {"title": "Calm in a rally", "objective": "Do calm names lead in a rally?"}

    opened = _opened(goals, declared=asked)
    request = Request(operation="GOAL_OPEN", goal_declaration=asked)
    repeated = goals.operate(request, "EXTERNAL_AUTOMATION", CLAUDE)

    assert empty["works"] == [] and empty["detail"].startswith(worded("goal.earlier.none"))
    earlier = opened["earlier"]
    assert len(json.dumps(earlier, ensure_ascii=False)) <= 1500
    works = {one["id"]: one for one in earlier["works"]}
    assert len(works) == 3 and failed[-8:] in works and earlier["left_out"] > 0
    assert [one["came_to"] for one in earlier["works"]] == sorted(
        (one["came_to"] for one in earlier["works"]), key=["failure", "inconclusive"].index
    )
    assert works[failed[-8:]]["taught"] == [
        {"lesson": "Calm names lag in a rally.", "state": "unverified"}
    ]
    assert earlier["detail"].startswith(worded("goal.earlier.said")), "that they are no evidence"
    kept = _opening(opened["goal_id"])[0]["handed"]
    assert [one[-8:] for one in kept] == list(works), "by their whole ids"
    assert repeated["status"] == "REUSED_EXACT"
    assert [one["id"] for one in repeated["earlier"]["works"]] == list(works)


@pytest.mark.proves("composition.a_research_ends_with_what_it_taught")
def test_a_lesson_rests_on_the_tries_it_names(goals: GoalApplication) -> None:
    """A research that tried something names the tries each lesson rests on, and the ledger cites
    the events that entered them."""
    opened = _opened(goals, declared=PLAIN | {"title": "Calm names"})
    held = history.opened_log()
    assert held is not None
    entry = replace(FILE_ENTRY, goal=opened["goal_id"])
    trial = tries.enter(*held, entry, actor=("agent", "claude")).trial_id

    def submit(**named: Any) -> dict[str, Any]:
        document = {"outcome": "NOT_ACHIEVED", "summary": "No.", "considered": []}
        document["criteria"] = [{"criterion_id": "folds", "answer": "NOT_ASSESSED", "note": "No."}]
        document["taught"] = {"lessons": [{"lesson": "Calm names lag.", **named}]}
        request = Request(
            operation="GOAL_SUBMIT", goal_id=UUID(opened["goal_id"]), goal_submission=document
        )
        answer: dict[str, Any] = goals.operate(request, "EXTERNAL_AUTOMATION", CLAUDE)
        return answer

    unnamed, named = submit(), submit(tries=[trial])

    assert "goal.taught_try_required" in {one["code"] for one in unnamed["missing"]}
    assert named["status"] == "COMPLETE", named
    [(entered,)] = held[0].read(
        "SELECT e.event_id FROM trial t JOIN event e ON e.seq = t.registered_seq"
        " WHERE t.trial_id = ?",
        (trial,),
    )
    note = json.loads(_event(opened["goal_id"], "review.completed")[1])
    assert note["lessons"] == [{"lesson": "Calm names lag.", "facts": [entered]}]


@pytest.mark.proves("composition.a_research_ends_with_what_it_taught")
@pytest.mark.parametrize("part", ["lessons", "about", "conclusion"])
def test_an_end_whose_review_has_no_words_seals_nothing(goals: GoalApplication, part: str) -> None:
    """It is told before the goal is sealed, so the same goal can still be ended."""
    opened = _opened(goals, declared=PLAIN | {"title": "Calm names"})
    lesson = {"lesson": "Calm names lag.", "about": [{"kind": "theme", "name": "calm"}]}
    blank = {
        "lessons": {"taught": {"lessons": [lesson | {"lesson": " "}]}},
        "about": {"taught": {"lessons": [lesson | {"about": [{"kind": "theme", "name": " "}]}]}},
        "conclusion": {"summary": " "},
    }[part]
    document = {"outcome": "NOT_ACHIEVED", "summary": "No.", "considered": []}
    document |= {"criteria": [{"criterion_id": "folds", "answer": "NOT_ASSESSED", "note": "No."}]}
    document |= {"taught": {"lessons": [lesson]}}

    def submit(said: dict[str, Any]) -> dict[str, Any]:
        request = Request(
            operation="GOAL_SUBMIT", goal_id=UUID(opened["goal_id"]), goal_submission=said
        )
        answer: dict[str, Any] = goals.operate(request, "EXTERNAL_AUTOMATION", CLAUDE)
        return answer

    refused = submit(document | blank)

    assert refused["status"] == "INCOMPLETE"
    [missing] = refused["missing"]
    named = "conclusion" if part == "conclusion" else "lessons"
    assert (missing["code"], missing["part"]) == ("goal.taught_without_words", named)
    assert submit(document)["status"] == "COMPLETE"


@pytest.mark.proves("composition.a_research_ends_with_what_it_taught")
def test_nothing_new_is_said_with_why_and_handed_on(goals: GoalApplication) -> None:
    """A blank reason is no answer; a said one is what the next opening reads of that work."""
    with pytest.raises(ValueError, match="nothing_new"):
        _ended(goals, "Do calm names lead?", {"nothing_new": " "})
    _ended(goals, "Do calm names lead at all?", {"nothing_new": "Two works said it before."})

    [work] = _opened(goals, declared=PLAIN | {"title": "Do calm names lead now?"})["earlier"][
        "works"
    ]

    assert (work["taught"], work["nothing_new"]) == ([], "Two works said it before.")


@pytest.mark.proves("composition.a_research_opens_on_the_earlier_works_near_it")
def test_an_opening_begins_with_the_near_work_the_person_dropped(
    goals: GoalApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Before one that failed, with what they said of it; a word that adopts one moves nothing, and
    how each ended stays as it was. A word given since is in the same opening asked again. Of the
    works that are alike the dropped one is handed even where three are nearer."""
    passed = {"outcome": "PARTLY_ACHIEVED"}
    good = _ended(goals, "Do calm names lead in a fall?", {"nothing_new": "Known."}, **passed)
    _ended(goals, "Do calm names lead in a rally?", {"nothing_new": "Known."})
    asked = PLAIN | {"title": "Do calm names lead now?"}
    held = history.opened_log()
    assert held is not None
    given: dict[str, Any] = {"revision": "r", "workspace": held[1], "actor": ("person", "HUMAN")}

    def came(answer: dict[str, Any]) -> list[tuple[Any, ...]]:
        return [
            (one["came_to"], one.get("word"), one.get("said")) for one in answer["earlier"]["works"]
        ]

    work = good[0]["goal_id"]
    word = work_words.judge(held[0], work, "adopted", "Good.", saw=None, **given)
    first = came(_opened(goals, declared=asked))
    work_words.judge(held[0], work, "dropped", "Too dear.", saw=word.id, **given)
    again = goals.operate(
        Request(operation="GOAL_OPEN", goal_declaration=asked), "EXTERNAL_AUTOMATION", CLAUDE
    )

    assert first == [("failure", None, None), ("inconclusive", None, None)]
    assert came(again) == [("inconclusive", "dropped", "Too dear."), ("failure", None, None)]
    assert str(worded("goal.earlier.dropped")) in again["earlier"]["detail"]

    for fall in ("spring", "May"):
        _ended(goals, f"Do calm names lead in {fall}?", {"nothing_new": "Known."})
    found = recall.recall

    def by_words(*of: Any, **asked: Any) -> Any:
        return found(*of, **asked | {"words_alone": True})

    monkeypatch.setattr(recall, "missing_half", lambda _log: None)
    monkeypatch.setattr(recall, "recall", by_words)
    monkeypatch.setattr(recall, "likeness", lambda _log, _asked, said: [0.5] * len(said))
    ranked = came(_opened(goals, declared=PLAIN | {"title": "Do calm names lead at all?"}))
    failed = ("failure", None, None)
    assert ranked == [("inconclusive", "dropped", "Too dear."), failed, failed]


@pytest.mark.proves("composition.a_research_opens_on_the_earlier_works_near_it")
def test_an_opening_asked_again_searches_nothing_and_shows_the_goals_lessons(
    goals: GoalApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The works are the recorded ones; beside them, in the same room, stand the lessons an
    opening of this goal shows by now."""
    lesson = {"lesson": "Calm names lag in a rally.", "about": [{"kind": "theme", "name": "calm"}]}
    _ended(goals, "Do calm names lead?", {"lessons": [lesson]})
    asked = PLAIN | {"title": "Do calm names lead now?"}
    first = _opened(goals, declared=asked)
    tag = {"key": "theme", "value": "calm"}
    history.record("tag.added", ("goal", first["goal_id"]), tag)
    monkeypatch.setattr(earlier_works, "nearest", lambda _question: pytest.fail("searched"))

    request = Request(operation="GOAL_OPEN", goal_declaration=asked)
    again = goals.operate(request, "EXTERNAL_AUTOMATION", CLAUDE)

    assert "lessons" not in first["earlier"]
    assert again["status"] == "REUSED_EXACT"
    assert again["earlier"]["works"] == first["earlier"]["works"] != []
    said = {"lesson": "Calm names lag in a rally.", "state": "unverified"}
    assert again["earlier"]["lessons"] == [said]


@pytest.mark.proves("composition.a_research_opens_on_the_earlier_works_near_it")
def test_reviews_the_search_has_not_brought_in_are_brought_in_behind_an_opening(
    goals: GoalApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It answers by the words as their index stands; the next opening finds the rest too."""
    monkeypatch.setattr(recall, "missing_half", lambda _log: "NOT_INSTALLED")
    monkeypatch.setattr(earlier_works, "bring_in", lambda: None)  # as a review recorded elsewhere
    _ended(goals, "Do calm names lead?", {"nothing_new": "It was known."})
    ready, make_ready = Event(), recall.make_ready

    def told(*of: Any) -> None:
        make_ready(*of)
        ready.set()

    monkeypatch.setattr(recall, "make_ready", told)

    first = _opened(goals, declared=PLAIN | {"title": "Do calm names lead now?"})["earlier"]
    assert ready.wait(30)
    second = _opened(goals, declared=PLAIN | {"title": "Do calm names lead at all?"})["earlier"]

    assert first["works"] == []
    assert [one["question"] for one in second["works"]] == ["Do calm names lead?"]


class _Words:
    """An encoder that counts the pieces of a text, a word or a digit, as the store's own averages
    its tokens: an id is many pieces, and a likeness falls with each that says nothing."""

    places: ClassVar[dict[str, int]] = {}

    def __init__(self, _pack: Path) -> None:
        self.embed_query = self._vector

    def _vector(self, text: str) -> Any:
        row = np.zeros(encoders.DIMENSION, dtype=np.float32)
        for word in re.findall(r"[^\W\d_]+|\d", text.lower()):
            row[self.places.setdefault(word, len(self.places)) % encoders.DIMENSION] += 1
        return row / np.linalg.norm(row)

    def embed_passages(self, texts: Sequence[str]) -> Any:
        return np.stack([self._vector(text) for text in texts])


@pytest.mark.proves("composition.a_research_opens_on_the_earlier_works_near_it")
def test_a_work_its_words_found_stands_once_the_search_by_meaning_opens(
    goals: GoalApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The models open between two questions of the same words. The work the first found is as near
    the second: a likeness reads what a review says, never the ids that name it. A question unlike
    it is handed nothing."""
    monkeypatch.setattr(earlier_works, "make_ready", lambda: None)  # opened below, in its place
    question = "Do calm names lead now?\nDoes the signal survive costs?"
    # the planted reader goes before the store, whose own end puts the true one back
    with review_store(tmp_path), pytest.MonkeyPatch.context() as planted:
        planted.setattr(encoders, "StaticEncoder", _Words)
        _ended(goals, "Do calm names lead?", {"nothing_new": "It was known."})

        by_words = earlier_works.nearest(question)
        earlier_works._make_ready()
        by_meaning = earlier_works.nearest(question)
        unlike = earlier_works.nearest("Is the parking garage full?")

    assert (by_words.missing, by_meaning.missing) == ("NOT_IN_TIME", None)
    assert [one.question for one in by_words.works] == ["Do calm names lead?"]
    assert by_meaning.works == by_words.works
    assert (unlike.works, unlike.missing) == ((), None)


@pytest.mark.proves("composition.a_research_opens_on_the_earlier_works_near_it")
@pytest.mark.parametrize("half", ["NOT_INSTALLED", "NOT_READABLE", "NOT_IN_TIME"])
def test_an_opening_names_why_it_searched_by_words_alone(
    goals: GoalApplication, monkeypatch: pytest.MonkeyPatch, half: str
) -> None:
    """The works stand all the same."""
    _ended(goals, "Do calm names lead?", {"nothing_new": "It was known."})
    monkeypatch.setattr(recall, "missing_half", lambda _log: half)

    earlier = _opened(goals, declared=PLAIN | {"title": "Do calm names lead now?"})["earlier"]

    said = {
        "NOT_INSTALLED": "no_models",
        "NOT_READABLE": "models_unreadable",
        "NOT_IN_TIME": "models_late",
    }
    assert worded(f"goal.earlier.{said[half]}") in earlier["detail"]
    assert [one["question"] for one in earlier["works"]] == ["Do calm names lead?"]


@pytest.mark.proves("composition.a_research_opens_on_the_earlier_works_near_it")
@pytest.mark.parametrize("failing", ["search", "lines"])
def test_an_opening_names_on_its_event_the_works_its_answer_shows(
    goals: GoalApplication, monkeypatch: pytest.MonkeyPatch, failing: str
) -> None:
    """A search that fails opens the goal, says so and records none; a read of a work's further
    lines that fails drops them and never the work."""
    ended = _ended(goals, "Do calm names lead?", {"lessons": [{"lesson": "They lag."}]})[0]
    dropped = _opened(goals, declared=PLAIN | {"title": "Dropped"})["goal_id"]
    history.record("goal.closed", ("goal", dropped), {"state": "dropped"}, text="No use.")

    def fail(*_args: Any, **_asked: Any) -> Any:
        raise DataError("changed", code="data_layer.knowledge_model_unreadable")

    if failing == "search":
        monkeypatch.setattr(recall, "recall", fail)
    else:
        earlier_works.bring_in()
        monkeypatch.setattr(recall, "missing_half", lambda _log: "NOT_INSTALLED")
        monkeypatch.setattr(earlier_works, "taught", fail)

    opened = _opened(goals, declared=PLAIN | {"title": "Do calm names lead now?"})

    earlier, event = opened["earlier"], _opening(opened["goal_id"])[0]
    if failing == "search":
        assert (earlier["works"], event.get("handed")) == ([], None)
        assert earlier["detail"] == worded("goal.earlier.search_failed")
        return
    [work] = earlier["works"]
    assert event["handed"] == [ended["goal_id"]] and work["id"] == ended["goal_id"][-8:]
    assert (work["question"], work["came_to"]) == ("Do calm names lead?", "failure")
    assert (work["taught"], work["open_steps"]) == ([], [])
    count = worded("goal.earlier.unreviewed").format(count=1)
    assert count in earlier["detail"], "what ended with no review is counted"


WISHES = ("少碰波动大的", "Look at small companies more.")


def _keep(*said: str) -> list[directions.Direction]:
    """The person's directions kept in these words, in this order."""
    opened = history.opened_log()
    assert opened is not None
    log, workspace = opened
    more: Any = {"workspace": workspace, "goal": None, "actor": ("agent", "A")}
    return [directions.keep(log, one, **more) for one in said]


def _submitted(goals: GoalApplication, opened: dict[str, Any], **more: Any) -> dict[str, Any]:
    left = {"criterion_id": "folds", "answer": "NOT_ASSESSED", "note": "Nothing was run."}
    document = {"outcome": "NOT_ACHIEVED", "summary": "No.", "criteria": [left], "considered": []}
    document |= {"taught": {"nothing_new": "It was known."}, **more}
    request = Request(
        operation="GOAL_SUBMIT", goal_id=UUID(opened["goal_id"]), goal_submission=document
    )
    answer: dict[str, Any] = goals.operate(request, "EXTERNAL_AUTOMATION", CLAUDE)
    return answer


@pytest.mark.proves("composition.a_works_facts_are_kept_as_they_happen")
@pytest.mark.parametrize("road", ["submitted", "abandoned"])
@pytest.mark.parametrize("stop", ["_teach", "_close"])
def test_a_host_that_stops_in_a_goals_end_leaves_it_open_and_nothing_said(
    goals: GoalApplication, monkeypatch: pytest.MonkeyPatch, road: str, stop: str
) -> None:
    """The last revision, what it taught, the answers to the person's directions and the end stand
    together or not at all, and the same request sent again ends it."""
    (direction,) = _keep("Prefer simple rules.")
    opened = _opened(goals, declared=PLAIN)
    goal = UUID(opened["goal_id"])
    held = history.opened_log()
    assert held is not None
    log, workspace = held

    def end() -> dict[str, Any]:
        if road == "submitted":
            followed = [{"direction": direction.id, "followed": True}]
            return _submitted(goals, opened, directions=followed)
        gone = Request(operation="GOAL_ABANDON", goal_id=goal, change_reason="Asked twice.")
        return dict(goals.operate(gone, "EXTERNAL_AUTOMATION", CLAUDE))

    def said() -> list[Any]:
        return log.read("SELECT type FROM event WHERE subject_id = ? ORDER BY seq", (str(goal),))

    before = said()
    with monkeypatch.context() as stopped:
        stopped.setattr(goal_history, stop, Mock(side_effect=RuntimeError("the Host stopped")))
        with pytest.raises(RuntimeError, match="the Host stopped"):
            end()
    assert goals.store.head(goal).goal_hash == opened["goal_hash"]
    assert said() == before and directions.answers(log, str(goal)) == ()
    history.release_history()
    history.open_history(workspace, "test", goals.workspace)
    held = history.opened_log()
    assert held is not None
    log = held[0]

    end()

    assert goals.store.head(goal).state == ("COMPLETE" if road == "submitted" else "ABANDONED")
    closed = "done" if road == "submitted" else "dropped"
    assert _event(str(goal), "goal.closed")[0]["state"] == closed
    answered = [(one.id, one.followed) for one in directions.answers(log, str(goal))]
    assert answered == ([(direction.id, True)] if road == "submitted" else [])


@pytest.mark.proves("composition.a_works_facts_are_kept_as_they_happen")
@pytest.mark.parametrize("field", ["title", "objective"])
def test_a_goal_that_holds_a_key_is_refused_by_the_name_of_its_field(
    goals: GoalApplication, field: str
) -> None:
    """Before anything is written, and the refusal never says the key; naming where it is kept
    opens the goal."""
    secret = "Use sk-" + "a" * 24
    held = history.opened_log()
    assert held is not None

    with pytest.raises(ValueError, match=rf"^goal\.credential_refused:declaration\.{field}$") as no:
        _opened(goals, declared=PLAIN | {field: secret})

    assert secret not in str(no.value)
    assert goals.store.goal_ids() == ()
    said = (
        "SELECT 1 FROM event LEFT JOIN event_text USING (seq)"
        " WHERE instr(attrs || ifnull(text, ''), ?)"
    )
    assert held[0].read(said, (secret,)) == []
    assert _opened(goals, declared=PLAIN | {field: "Use the key kept in ORDERS_KEY."})["goal_id"]


@pytest.mark.proves("composition.a_research_opens_on_the_persons_directions")
@pytest.mark.parametrize("who", [CLAUDE, CODEX], ids=["claude-code", "codex"])
def test_a_direction_said_before_stands_first_in_every_later_opening(
    goals: GoalApplication, who: RequestProvenance
) -> None:
    """Whichever agent opens it or takes it over, in the person's words, before the earlier works;
    the log names what was handed. With none said, nothing is."""
    empty = _opened(goals, who, declared=PLAIN | {"title": "Before"})
    calm, small = _keep(*WISHES)
    asked = PLAIN | {"title": "After"}

    opened = _opened(goals, who, declared=asked)
    again = goals.operate(
        Request(operation="GOAL_OPEN", goal_declaration=asked), "EXTERNAL_AUTOMATION", who
    )
    _keep("Judge after costs only.")
    other = RequestProvenance(vendor="codex", session="00000000-0000-0000-0000-000000000009")
    take = Request(operation="GOAL_TAKE", goal_id=UUID(opened["goal_id"]))
    taken = goals.operate(take, "EXTERNAL_AUTOMATION", other)

    assert "directions" not in empty and "directions" not in empty["end_asks"]
    standing = opened["directions"]["standing"]
    assert [(one["id"], one["said"]) for one in standing] == [
        (small.id[-8:], WISHES[1]),
        (calm.id[-8:], WISHES[0]),
    ]
    order = list(opened)
    assert order.index("directions") < order.index("earlier")
    assert opened["end_asks"]["directions"] == worded("goal.direction_unanswered")
    held = history.opened_log()
    assert held is not None
    assert [one.id for one in directions.handed(*held, opened["goal_id"])] == [small.id, calm.id]
    assert again["directions"] == opened["directions"]
    assert taken["directions"]["standing"] == standing
    assert taken["directions"]["more"] == 1, "one said since, which this research is not owed"


@pytest.mark.proves("composition.a_research_opens_on_the_persons_directions")
def test_an_end_names_a_direction_by_its_whole_id_where_the_short_one_names_two(
    goals: GoalApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The opening hands each with its whole id; an answer by the end both share binds neither,
    nor does one by an end this goal's direction shares with one it was not handed."""
    made = iter(f"01a2ae1e-0000-7000-8000-{n}000abcdef01" for n in (1, 2, 3))
    monkeypatch.setattr(directions, "uuid7", lambda: next(made))
    calm, small = _keep(*WISHES)
    opened = _opened(goals, declared=PLAIN | {"title": "Alike"})
    assert [one["id"] for one in opened["directions"]["standing"]] == [small.id, calm.id]

    either = _submitted(goals, opened, directions=[{"direction": "abcdef01", "followed": True}])
    whole = [{"direction": one.id, "followed": True} for one in (calm, small)]

    said = either["missing"][0]
    assert (said["code"], said["ids"]) == (directions.AMBIGUOUS, [small.id, calm.id])
    held = history.opened_log()
    assert held is not None
    more: Any = {"workspace": held[1], "goal": None, "actor": ("agent", "A")}
    directions.take_back(held[0], calm.id, "不用管了", **more)
    alone = _opened(goals, declared=PLAIN | {"title": "One of them"})
    (later,) = _keep("Prefer simple rules.")
    shared = _submitted(goals, alone, directions=[{"direction": "abcdef01", "followed": True}])
    strange = _submitted(goals, alone, directions=[{"direction": later.id, "followed": True}])
    assert shared["missing"][0]["ids"] == [later.id, small.id, calm.id]
    assert strange["missing"][0]["code"] == "goal.direction_unknown"
    assert _submitted(goals, opened, directions=whole)["status"] == "COMPLETE"
    assert _submitted(goals, alone, directions=whole[1:])["status"] == "COMPLETE"


@pytest.mark.proves("composition.a_research_opens_on_the_persons_directions")
@pytest.mark.parametrize("road", ["ordinary", "competing"])
def test_an_end_answers_for_each_direction_it_was_handed(
    goals: GoalApplication, monkeypatch: pytest.MonkeyPatch, road: str
) -> None:
    """That it followed it, or not and why; it is incomplete until then. One taken back meanwhile is
    owed no more. What it answers stands on this computer's log, never in the goal's own record."""
    calm, small, gone = _keep(*WISHES, "只看科技股")
    opened = _opened(goals, declared=PLAIN | {"title": "Directed"})
    held = history.opened_log()
    assert held is not None
    more: Any = {"workspace": held[1], "goal": None, "actor": ("agent", "A")}
    directions.take_back(held[0], gone.id, "科技股不用管了", **more)
    followed = {"direction": calm.id[-8:], "followed": True}
    (later,) = _keep("Prefer simple rules.")
    unknown = {"direction": later.id, "followed": True}

    silent = _submitted(goals, opened)
    strange = _submitted(goals, opened, directions=[followed, unknown])
    with pytest.raises(ValueError, match=r"goal\.direction_reason_required"):
        _submitted(goals, opened, directions=[followed, {"direction": small.id, "followed": False}])
    twice = _submitted(goals, opened, directions=[followed, followed | {"direction": calm.id}])
    key = {"direction": small.id, "followed": False, "why": "It asked for sk-" + "a" * 24}
    secret = _submitted(goals, opened, directions=[followed, key])
    retry = secret["next_requests"]["complete"]["goal_submission"]
    assert retry["directions"] == [followed | {"why": None}, key | {"why": None}]
    with pytest.raises(ValueError, match=r"goal\.direction_reason_required"):
        goals.operate(
            Request(
                operation="GOAL_SUBMIT", goal_id=UUID(opened["goal_id"]), goal_submission=retry
            ),
            "EXTERNAL_AUTOMATION",
            CLAUDE,
        )
    why = "The list holds no small company."
    against = {"direction": small.id, "followed": False, "why": why}
    if road == "competing":  # the other review ends it after this one read it and before it writes
        deciding, won = goals.store.deciding, []

        def later_than_the_other() -> Any:
            if not won:
                won.append(None)
                won[0] = _submitted(goals, opened, directions=[followed, against])
            return deciding()

        monkeypatch.setattr(goals.store, "deciding", later_than_the_other)
        late = [followed, against | {"why": "The other review's answer."}]
        with pytest.raises(ValueError, match=r"goal\.revision_conflict_read_latest"):
            _submitted(goals, opened, summary="The other review.", directions=late)
        (sealed,) = won
    else:
        sealed = _submitted(goals, opened, directions=[followed, against])

    owed = [(one["code"], one["direction"]) for one in silent["missing"]]
    assert owed == [("goal.direction_unanswered", one.id[-8:]) for one in (small, calm)]
    assert [(one["code"], one["direction"]) for one in strange["missing"]] == [
        ("goal.direction_unknown", later.id),
        ("goal.direction_unanswered", small.id[-8:]),
    ]
    assert strange["next_requests"]["complete"]["goal_submission"]["directions"] == [
        followed | {"why": None},
        unknown | {"why": None},
    ], "what is offered back is what was sent"
    assert [(one["code"], one["direction"]) for one in twice["missing"]] == [
        ("goal.direction_answered_twice", calm.id[-8:]),
        ("goal.direction_unanswered", small.id[-8:]),
    ]
    assert [one["code"] for one in secret["missing"]] == ["goal.direction_reason_credential"]
    assert key["why"] not in json.dumps(secret), "a refused reason is printed back nowhere"
    assert sealed["status"] == "COMPLETE", "the reason in other words, while the goal was open"
    assert directions.answers(held[0], opened["goal_id"]) == (
        (small.id, WISHES[1], False, why),
        (calm.id, WISHES[0], True, None),
    )
    goal = goals.store.load(sealed["goal_hash"]).model_dump_json()
    shared = json.dumps(sealed["report"], ensure_ascii=False)
    for private in (*WISHES, why, small.id[-8:], calm.id[-8:]):
        assert private not in goal and private not in shared


@pytest.mark.proves("composition.a_closed_goal_takes_no_task")
def test_a_goal_closed_before_its_task_is_admitted_takes_none_and_one_admitted_goes_on(tmp_path):
    """The request found the goal open; the unit that admits its Task finds it closed. The Task
    admitted before is answered again, still in its queue."""
    store = goal_store(tmp_path / "artifacts")
    goals = GoalApplication(
        store,
        lambda: NOW,
        lambda *_: {},
        lambda _: NOW,
        lambda _: None,
        workspace=report_workspace(tmp_path),
    )
    opened = goals.operate(Request(operation="GOAL_OPEN", goal_declaration=DECLARATION), "HUMAN")
    goal = store.head(UUID(str(opened["goal_id"])))
    assert goal is not None
    registry = DuckDbTaskControlRegistry(
        resolve_task_control_database(tmp_path), gate=WorkspaceMutationGate()
    )
    host = SimpleNamespace(
        goals=goals, workspace_session=SimpleNamespace(task_control_registry=registry)
    )
    request = Request(operation="CRO_REVIEW")

    def admitted(salt: str) -> Any:
        envelope, task_goal, plan = task_contract(salt=salt)
        with PortfolioOperationsDispatch._while_open(host, goal, request):
            return registry.admit(
                input_envelope=envelope, goal=task_goal, plan=plan, observed_at=NOW
            ).record

    before = admitted("before")
    abandon = Request(operation="GOAL_ABANDON", goal_id=goal.goal_id, change_reason="Enough.")
    goals.operate(abandon, "HUMAN")

    with pytest.raises(AdmissionRefused) as refused:
        admitted("after")

    assert refused.value.answer["failure_code"] == "goal.closed_open_a_follow_up"
    assert admitted("before") == before == registry.task(before.task_id)
    assert [one.task_id for one in registry.tasks()] == [before.task_id]
