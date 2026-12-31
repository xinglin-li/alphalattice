"""A research begun in one app and gone on with in another: which works a session may take, what it
is told of the one it takes, and one walk from the first app's opening to the second's ending.

integration: the answer is composed over the goal store and the history log, which no unit test may
open. The walk is over a running Host, its log, Tasks and judgements the product's own; the two apps
are two made-up sessions that send what their agents would, and a file is answered in this process.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from dataclasses import fields
from datetime import timedelta
from threading import Event
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock
from uuid import UUID, uuid4

import pytest

from alphalattice.control.product_host.composition import application_session
from alphalattice.control.product_host.composition import goals as composition
from alphalattice.control.product_host.composition.goals import GoalApplication
from alphalattice.control.product_host.composition.local_web_session import LocalPortfolioWebSession
from alphalattice.control.product_host.goals.taking import ROOM, WORKS, Line, fitted
from alphalattice.control.workspace_runtime.network_access import NETWORK_SWITCH
from alphalattice.evidence.alternative_evidence.runtime.execution import PlatformIdentity
from alphalattice.foundation.data_layer import directions, history
from alphalattice.foundation.data_layer.history_entries import began_on
from alphalattice.foundation.data_layer.history_file_tries import ledger
from alphalattice.interface.local_application import goal_history
from alphalattice.interface.local_application.cli_contract import (
    RequestProvenance,
    refusal_words,
    worded,
)
from alphalattice.interface.local_application.goals import Goal, GoalCompletion, GoalSubmission
from alphalattice.interface.local_application.portfolio_research import (
    PortfolioResearchOperationRequest as Request,
)
from alphalattice.interface.local_application.portfolio_research import (
    validate_request_document,
)
from tests._support.asked_persons import Agent
from tests._support.history_fixtures import recording_history as recording_history
from tests._support.judged_strategies import ENTRY, EQUAL, written
from tests._support.judged_strategies import served as served
from tests.integration.composition.test_goals import CLAUDE, CODEX, _opened
from tests.integration.composition.test_goals import goals as goals
from tests.integration.composition.test_strategy_judge_task import answers_here, equal
from tests.portfolio_strategy_lab.goal_support import NOW, _submission

TEST_SOURCE = "src/alphalattice/control/product_host/goals/taking.py"
pytestmark = pytest.mark.proves("product_host.a_taken_work_says_where_it_stands")
GOAL = str(UUID(int=1))
SENTENCE = "Find me something that falls less than the list."
QUESTION = {
    "title": "Falls less",
    "objective": "Does any simple holding of the list fall less than the list?",
    "kind": "RESEARCH",
    "criteria": [{"criterion_id": "less", "text": "One falls less after costs."}],
    "deliverables": [{"deliverable_id": "tries", "kind": "RESULT", "description": "Each try."}],
    "research": {
        "purpose": "NEW_RESEARCH",
        "comparison_design": "Each beside holding the list.",
        "required_stages": ["PORTFOLIO"],
    },
}
FIRST_USE = {
    "title": "First use",
    "objective": "Build me positions for Tuesday.",
    "kind": "FIRST_USE",
    "target_date": "2026-09-15",
    "criteria": [{"criterion_id": "book", "text": "A reviewed book."}],
    "deliverables": [{"deliverable_id": "book", "kind": "RESULT", "description": "The book."}],
}


@pytest.fixture(autouse=True)
def no_instructions_read_behind(monkeypatch: pytest.MonkeyPatch) -> None:
    """An opening's own reading of the project's instructions goes on past these short cases."""
    monkeypatch.setattr(composition, "look_behind", lambda *_: None)


def _take(
    app: GoalApplication, name: str | None = None, who: RequestProvenance | None = CODEX
) -> dict[str, Any]:
    request = Request(operation="GOAL_TAKE", record_id=name)
    answer: dict[str, Any] = app.operate(request, "EXTERNAL_AUTOMATION", who)
    return answer


def _did(app: GoalApplication, goal: str, state: str, kind: str, **more: Any) -> str:
    """One Task of a goal, in this state, sent from the first app's session."""
    task = uuid4()
    held = getattr(app.task_facts, "held", {})
    held[task] = (kind, state, NOW, None, 1, None, more.pop("failure", None))
    facts: Any = lambda one: held.get(one)
    facts.held = held
    app.task_facts = facts
    sent = {"operation": "RUN", "status": "QUEUED", "task_id": str(task)}
    by = {"agent_vendor": CLAUDE.vendor, "agent_session": CLAUDE.session}
    app.store.attribute(UUID(goal), sent | by | {"recorded_at": NOW.isoformat()} | more)
    return str(task)


def _ended(app: GoalApplication, goal: str, *steps: str) -> None:
    """The goal closed with these next steps, as its record and the ledger hold it."""
    head = app.store.head(UUID(goal))
    assert head is not None
    came = GoalSubmission.model_validate(_submission(follow_ups=list(steps)))
    checked = GoalCompletion(checked_at=NOW, sessions=(), request_count=1)
    held = {name: getattr(head, name) for name in Goal.model_fields if name != "goal_hash"}
    held |= {"state": "COMPLETE", "submission": came, "completion": checked}
    held |= {"revision": head.revision + 1, "parent_hash": head.goal_hash}
    closed = app.store.publish(Goal.seal(**held), head.goal_hash)
    goal_history.saved(head, closed, "agent")


def test_two_open_works_are_named_the_last_worked_first_and_none_is_bound(
    goals: GoalApplication,
) -> None:
    """Each by the person's sentence, the app that worked it and its next step, with its take ready
    to send; the end of its id is enough. With one open there is one. The goal's own sessions are
    the one that opened it, those that worked on it and the one that took it on, no other."""
    calm = _opened(goals, CLAUDE, person_sentence="Find calm names.")["goal_id"]
    alone = _take(goals)
    small = _opened(goals, CODEX, person_sentence="Look at small companies.")["goal_id"]
    _did(goals, calm, "BLOCKED", "strategy_judge")

    offered = _take(goals)

    assert [one["asked"] for one in alone["works"]] == ["Find calm names."]
    assert [one["id"] for one in offered["works"]] == [small[-8:], calm[-8:]]
    assert [one["app"] for one in offered["works"]] == [None, "Claude Code"]
    assert offered["works"][1]["next_step"].endswith("read why, then go on")
    assert offered["next_requests"][f"take:{calm[-8:]}"] == {
        "operation": "GOAL_TAKE",
        "record_id": calm[-8:],
    }
    other = RequestProvenance(vendor="codex", session=str(uuid4()))
    _take(goals, who=other)
    assert goals.attributed_goal(other) is None
    asked = [goals.own_session(who, calm) for who in (CLAUDE, other, None)]
    assert asked == [True, False, False] and goals.own_session(CODEX, small)
    taken = _take(goals, calm[-8:], other)
    assert goals.own_session(other, calm) and not goals.own_session(other, small)
    unnamed = _opened(goals, None)["goal_id"]
    assert not goals.own_session(None, unnamed), "nothing says whose call it is"
    held = goals.attributed_goal(other)
    assert held is not None and str(held.goal_id) == calm == taken["goal_id"]
    first = goals.attributed_goal(CLAUDE)
    assert first is not None and str(first.goal_id) == calm, "the former session keeps its hold"


def test_an_ending_two_goals_share_binds_neither(
    goals: GoalApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    one, two = (UUID(f"00000000-0000-7000-8000-{n}000abcdef01") for n in (1, 2))
    monkeypatch.setattr(goals.store, "goal_ids", lambda: (one, two))

    either = _take(goals, "abcdef01")

    assert either["failure_code"] == "record.id_ambiguous"
    assert {sent["record_id"] for sent in either["next_requests"].values()} == {str(one), str(two)}
    with pytest.raises(ValueError, match=r"goal\.not_found"):
        _take(goals, "00000000")


def test_a_request_that_names_two_goals_binds_neither(goals: GoalApplication) -> None:
    """The global `--goal` beside another goal's id is refused; the same goal named twice is one."""
    calm, small = (UUID(_opened(goals, person_sentence=said)["goal_id"]) for said in ("a", "b"))
    who = RequestProvenance(vendor="codex", session=str(uuid4()))

    def take(record: UUID) -> dict[str, Any]:
        named = Request(operation="GOAL_TAKE", goal_id=calm, record_id=str(record)[-8:])
        answer: dict[str, Any] = goals.operate(named, "EXTERNAL_AUTOMATION", who)
        return answer

    with pytest.raises(ValueError, match=r"goal\.two_goals_named"):
        take(small)
    assert goals.attributed_goal(who) is None
    assert take(calm)["goal_id"] == str(calm)


def test_a_listed_work_whose_ending_an_ended_goal_shares_is_offered_by_its_whole_id(
    goals: GoalApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The offered take binds, whatever other goal of the workspace ends so."""
    goal = _opened(goals)["goal_id"]
    beside = UUID(f"00000000-0000-7000-8000-0000{goal[-8:]}")
    monkeypatch.setattr(goals.store, "goal_ids", lambda: (UUID(goal), beside))

    offered = _take(goals)

    assert offered["works"][0]["id"] == goal
    [sent] = offered["next_requests"].values()
    assert _take(goals, sent["record_id"])["goal_id"] == goal


def test_a_goal_that_ended_with_many_long_steps_is_listed_with_the_steps_that_have_room(
    goals: GoalApplication,
) -> None:
    goal = _opened(goals)["goal_id"]
    _ended(goals, goal, *(f"{number} {'x' * 200}" for number in range(16)))

    listed = _take(goals)

    (last,) = listed["finished"]
    assert len(json.dumps(listed["finished"], ensure_ascii=False)) <= ROOM
    assert last["open_steps"] and len(last["open_steps"]) + last["steps_left_out"] == 16


def test_a_goal_that_ended_says_what_it_came_to_and_the_steps_it_left(
    goals: GoalApplication,
) -> None:
    """By its id, and in the list once nothing is open; a workspace without any says so."""
    assert _take(goals)["detail"] == worded("goal.take.none")
    goal = _opened(goals, person_sentence="Find calm names.")["goal_id"]
    _ended(goals, goal, "Vary the list.")

    refused, listed = _take(goals, goal[-8:]), _take(goals)

    assert refused["failure_code"] == "goal.closed_open_a_follow_up"
    assert refused["next_requests"]["show"]["goal_id"] == goal
    assert listed["works"] == [] and listed["finished"] == refused["finished"]
    (last,) = listed["finished"]
    assert last["asked"] == "Find calm names."
    assert last["open_steps"] == [{"step": f"{goal[-8:]}-a", "text": "Vary the list."}]


def test_a_task_that_ended_after_the_list_is_done_when_the_goal_is_taken(
    goals: GoalApplication,
) -> None:
    goal = _opened(goals)["goal_id"]
    task = _did(goals, goal, "RUNNING", "workspace_data_update")
    listed = _take(goals)
    moving = _take(goals, goal)
    held: Any = goals.task_facts
    held.held[UUID(task)] = ("workspace_data_update", "SUCCEEDED", NOW, None, 2, None, None)

    ended = _take(goals, goal)

    assert task[-8:] in listed["works"][0]["next_step"]
    assert task[-8:] in moving["stands"]["left"]["running"][0]
    assert f"activity wait --goal {goal}" in moving["next_command"]
    assert ended["stands"]["left"]["running"] == [] and len(ended["stands"]["done"]) == 1
    assert "next_command" not in ended


def test_what_stopped_is_told_with_its_reason_and_the_request_that_goes_on(
    goals: GoalApplication,
) -> None:
    goal = _opened(goals)["goal_id"]
    task = _did(goals, goal, "BLOCKED", "workspace_data_update", failure="goal.not_found")

    taken = _take(goals, goal)

    (line,) = taken["stands"]["failed"]
    assert refusal_words("goal.not_found")["detail"] in line
    assert taken["next_requests"][f"recover:{task[-8:]}"] == {
        "operation": "TASK_RECOVERY",
        "task_id": task,
    }


def test_an_app_that_names_no_session_is_told_where_the_work_stands_and_binds_nothing(
    goals: GoalApplication,
) -> None:
    goal = _opened(goals, person_sentence="Find calm names.")["goal_id"]

    told = _take(goals, goal, None)

    assert told["failure_code"] == "goal.agent_session_required_name_the_goal_instead"
    assert told["stands"]["asked"] == "Find calm names." and "bound_session" not in told


@pytest.mark.parametrize(("hours", "end"), [(1, "until"), (25, "ended")], ids=["stands", "ran-out"])
def test_a_first_use_left_half_done_goes_on_by_its_own_command(
    goals: GoalApplication, hours: int, end: str
) -> None:
    """Its sentence is the yes to its steps for a day: once that is over the answer says it ended,
    and taking it delegates nothing."""
    goal = _opened(goals, declared=FIRST_USE)["goal_id"]
    goals.clock = lambda: NOW + timedelta(hours=hours)
    head = goals.store.head(UUID(goal))
    assert head is not None
    before = goals.delegated_steps(head)

    offered, taken = _take(goals), _take(goals, goal)

    own = offered["next_commands"][f"first_use:{goal[-8:]}"]
    assert "first-use" in own and FIRST_USE["target_date"] in own
    assert "next_requests" not in offered
    (yes,) = taken["stands"]["allowed"]
    assert yes["said"] == FIRST_USE["objective"] and end in yes
    assert taken["next_command"] == own
    assert goals.delegated_steps(head) == before and bool(before) is (end == "until")


def test_a_try_is_under_way_by_its_own_task_alone(goals: GoalApplication) -> None:
    """While one file is judged, another whose judging stopped is a next step, not under way."""
    goal = _opened(goals)["goal_id"]
    _did(goals, goal, "RUNNING", "strategy_judge")
    tries = [
        {"state": "running", "name": "stopped", "file": "f"},
        {"state": "running", "name": "judged", "file": "g", "judged_by": str(uuid4())},
    ]
    goals.read = lambda *_: {"tries": tries, "to_test": [], "files_tried_in_all": 2}

    left = _take(goals, goal)["stands"]["left"]

    assert [one.partition(":")[0] for one in left["running"]] == ["judged"]
    assert [one.partition(":")[0] for one in left["next"]] == ["stopped"]


def test_a_take_reads_the_goals_record_once(
    goals: GoalApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The record, the app that worked it, what was allowed and why a Task stopped are of one read,
    in the list and in the take."""
    goal = _opened(goals)["goal_id"]
    task = _did(goals, goal, "BLOCKED", "workspace_data_update", failure="goal.not_found")
    facts: Any = goals.task_facts
    entries, asked = Mock(wraps=goals.store.attributed), Mock(side_effect=facts)
    monkeypatch.setattr(goals.store, "attributed", entries)
    goals.task_facts = asked

    for name in (None, goal):
        entries.reset_mock()
        asked.reset_mock()
        _take(goals, name)
        assert entries.call_count == 1, name
        assert [str(one.args[0]) for one in asked.call_args_list] == [task], name


def test_what_the_person_allowed_is_told_in_their_words_the_last_answer_alone(
    goals: GoalApplication,
) -> None:
    """A setting stands until they change it; any other yes answered one request."""
    goal = _opened(goals)["goal_id"]
    for operation, words in (
        ("NETWORK_ACCESS_SET", "no"),
        ("NETWORK_ACCESS_SET", "yes, go online"),
        ("MODEL_ACTIVATE", "use that one"),
    ):
        said = {"words": words, "question": f"{operation}?", "relayed_at": NOW.isoformat()}
        goals.store.attribute(UUID(goal), {"operation": operation, "relayed": said})

    allowed = _take(goals, goal)["stands"]["allowed"]

    assert [(one["said"], one["until"]) for one in allowed] == [
        ("use that one", worded("goal.take.answered_once")),
        ("yes, go online", worded("goal.take.until_changed")),
    ]
    assert {one["on"] for one in allowed} == {NOW.date().isoformat()}


def test_helpers_work_of_the_former_session_is_offered_again(goals: GoalApplication) -> None:
    """A road of the goal by its run, and a bundle nobody answered by its role; another goal's road
    is not named."""
    goal = _opened(goals)["goal_id"]
    own, other = str(uuid4()), str(uuid4())
    states = {
        own: SimpleNamespace(road="evidence-review", requester={"goal_id": goal}),
        other: SimpleNamespace(road="evidence-review", requester={"goal_id": str(uuid4())}),
    }
    ledger: Any = SimpleNamespace(unended=lambda: [*states], read=states.get)
    goals.roads = lambda: ledger
    prepared = {"operation": "AGENT_BUNDLE_PREPARE", "status": "AGENT_BUNDLE_READY"}
    prepared |= {"bundle_reference": "b1", "agent_role": "alphalattice_risk"}
    goals.store.attribute(UUID(goal), prepared | {"recorded_at": NOW.isoformat()})

    taken = _take(goals, goal)

    road, bundle = taken["stands"]["left"]["waits"]
    assert own[-8:] in road and bundle.startswith("alphalattice_risk")
    assert taken["next_requests"][f"road:{own[-8:]}"] == {"operation": "ROAD_RUN", "road_id": own}
    assert not any(other[-8:] in name for name in taken["next_requests"])


@pytest.mark.parametrize("size", [5, 90, 160])
@pytest.mark.parametrize("letter", ["x", '"', "低"], ids=["plain", "escaped", "chinese"])
def test_what_has_no_room_is_counted_and_what_is_left_goes_first(letter: str, size: int) -> None:
    """Whatever its words are, the answer keeps to an opening's room, and a line's requests with
    it; every line stands with its requests or is counted by its part without them."""
    said = letter * size
    lines = [
        *(Line("left.waits", said, {f"road:{one}": {"road_id": GOAL}}) for one in range(4)),
        *(Line("failed", said, {f"recover:{one}": {"task_id": GOAL}}) for one in range(4)),
        *(Line("done", f"{one} {said}") for one in range(9)),
    ]
    left = {"running": [], "waits": [], "next": []}
    answer = {
        "stands": {"left": left, "allowed": [], "failed": [], "done": []},
        "next_requests": {"show": {"operation": "GOAL_SHOW"}},
    }

    told = fitted(answer, lines)

    assert len(json.dumps(told, ensure_ascii=False)) <= ROOM
    stands, left_out = told["stands"], told["stands"].get("left_out", {})
    held = {"left.waits": stands["left"]["waits"], "failed": stands["failed"]}
    held["done"] = stands["done"]
    for part, most in (("left.waits", 4), ("failed", 4), ("done", 9)):
        assert len(held[part]) + left_out.get(part, 0) == most, part
    sent = [name.partition(":")[0] for name in told["next_requests"]]
    assert sent.count("road") == len(held["left.waits"])
    assert sent.count("recover") == len(held["failed"])
    assert held["left.waits"] or not (held["failed"] or held["done"])


def test_the_persons_directions_leave_room_for_where_the_work_stands(
    goals: GoalApplication,
) -> None:
    """Seven long ones stand beside a full record: some are told, the others counted, and what is
    left of the work is told as well."""
    held = history.opened_log()
    assert held is not None
    for number in range(7):
        more: Any = {"workspace": held[1], "goal": None, "actor": ("agent", "A")}
        directions.keep(held[0], f"{number} {'x' * 60}", **more)
    goal = _opened(goals, person_sentence="Find calm names.")["goal_id"]
    found = {"tries": [], "to_test": [{"idea": "Hold half of them."}] * 9, "files_tried_in_all": 9}
    goals.read = lambda request, _: found if request.operation == "EXPERIENCE_RESEARCH" else {}

    taken = _take(goals, goal)

    told = {part: taken[part] for part in ("directions", "stands", "next_requests")}
    assert len(json.dumps(told, ensure_ascii=False)) <= ROOM
    standing = taken["directions"]["standing"]
    assert standing and len(standing) + taken["directions"]["more"] == 7
    assert taken["stands"]["left"]["next"]


def test_works_beyond_the_most_are_counted(goals: GoalApplication) -> None:
    for number in range(WORKS + 2):
        _opened(goals, person_sentence=f"Question {number}")

    offered = _take(goals)

    assert len(offered["works"]) + offered["left_out"] == WORKS + 2
    assert len(json.dumps(offered["works"], ensure_ascii=False)) <= ROOM
    assert offered["works"][0]["asked"] == f"Question {WORKS + 1}"


@pytest.fixture(scope="module")
def live(served: Callable[[str], LocalPortfolioWebSession]) -> Iterator[LocalPortfolioWebSession]:
    """One Host for the tests of two apps, each with a research of its own. Its workspace has no
    day of its own yet: a judge is told so at once, and waits for no process that reads the log. A
    Task's record is told the machine too, which Windows can take seconds to name."""
    machine = PlatformIdentity(
        system="", release="", architecture="", processor="", python="", libraries={}
    )
    with pytest.MonkeyPatch.context() as reached:
        reached.setattr(application_session, "platform_identity", lambda **_: machine)
        reached.setattr(history, "read_forward_record", lambda *_: None)
        reached.delenv(NETWORK_SWITCH, raising=False)
        service = served("taken")
        service.start()
        try:
            yield service
        finally:
            service.stop()


def _judge(agent: Agent, name: str) -> dict[str, Any]:
    entered = ENTRY | {"strategy_label": name}
    return agent.send(operation="STRATEGY_JUDGE", strategy_file=name, **entered)


def _follow(agent: Agent, offered: dict[str, Any]) -> dict[str, Any]:
    """Send a request an answer offered, as the CLI reads it."""
    request = validate_request_document(offered).to_operation_request()
    return agent.send(**{one.name: getattr(request, one.name) for one in fields(request)})


@pytest.mark.proves("product_host.a_research_is_gone_on_with_in_another_app")
def test_a_research_begun_in_one_app_is_found_by_its_sentence_in_another(
    live: LocalPortfolioWebSession,
) -> None:
    """The second app is offered it in the person's words, with who worked it, and takes it up."""
    first, second = Agent(live, "claude-code"), Agent(live, "codex")
    asked = "Look at small companies."
    opened = first.send(operation="GOAL_OPEN", goal_declaration=QUESTION, person_sentence=asked)
    goal = opened["goal_id"]
    offered = second.send(operation="GOAL_TAKE")
    (row,) = [one for one in offered["works"] if one["asked"] == asked]
    taken = _follow(second, offered["next_requests"][f"take:{row['id']}"])

    assert offered["status"] == "GOALS_TO_TAKE" and "bound_session" not in offered
    assert (row["id"], row["app"]) == (goal[-8:], "Claude Code")
    assert (taken["status"], taken["goal_id"]) == ("GOAL_TAKEN", goal)
    assert taken["stands"]["asked"] == asked
    assert taken["stands"]["worked_by"]["session"] == first.provenance.session


def test_a_research_cut_in_one_app_is_ended_in_another(
    live: LocalPortfolioWebSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first app has judged one file, had one fail, and is cut while the third is judged. The
    second is told all three and on which data, meets the running one when it sends the same step,
    and ends the research; its record names both."""
    held, reached = Event(), Event()

    def nobody(*_: Any) -> dict[str, float]:
        return {"NOBODY": 1.0}

    def when_let(*asked: Any) -> dict[str, float]:
        reached.set()
        assert held.wait(120)
        return equal(*asked)

    first, second = Agent(live, "claude-code"), Agent(live, "codex")
    opened = first.send(operation="GOAL_OPEN", goal_declaration=QUESTION, person_sentence=SENTENCE)
    goal = opened["goal_id"]
    original = None
    for name, rule in (("evenly", equal), ("nobody", nobody), ("slowly", when_let)):
        answers_here(monkeypatch, rule)
        written(live, name, EQUAL, above=f"# {name}\n")
        cut = _judge(first, name)
        if rule is not when_let:
            live.dispatcher.drain_for_tests(timeout=300)
        if name == "evenly":
            original = began_on(ledger()[0], goal)
    assert original is not None
    assert reached.wait(120)
    taken = second.send(operation="GOAL_TAKE", record_id=goal)
    same = _judge(second, "slowly")
    held.set()
    live.dispatcher.drain_for_tests(timeout=300)
    now = second.send(operation="GOAL_TAKE", record_id=goal)["stands"]

    stands = taken["stands"]
    assert len(json.dumps({"stands": stands}, ensure_ascii=False)) <= ROOM
    assert stands["left"]["running"] == ["slowly: being judged"]
    assert [line.partition(":")[0] for line in stands["done"]] == ["evenly"]
    (failed,) = stands["failed"]
    assert failed.startswith("nobody: ") and "NOBODY" in failed
    entered, counted = stands["tries"]["entered"], stands["tries"]["files_counted"]
    assert entered == 3 <= counted  # the store counts its other workspaces' files too
    span = {
        "from": original.valid_from,
        "through": original.valid_to,
        "version": original.version,
        "moved": False,
    }
    assert stands["data"].items() >= span.items()
    assert "later_to" not in stands["data"], "days kept shut are no later prices"
    assert f"activity wait --goal {goal}" in taken["next_command"]
    assert set(taken["end_asks"]) == {"considered", "taught"}
    assert (same["trial"], same["task_id"]) == (cut["trial"], cut["task_id"])
    assert now["left"]["running"] == []
    assert [line.partition(":")[0] for line in now["done"]] == ["slowly", "evenly"]

    offer = second.send(operation="GOAL_SHOW")["next_requests"]["complete"]
    offer["goal_submission"] |= {
        "outcome": "NOT_ACHIEVED",
        "summary": "None falls less.",
        "considered": [],
        "taught": {"nothing_new": "The list was held as it is."},
        "follow_ups": ["Hold half of them."],
    }
    for one in offer["goal_submission"]["criteria"]:
        one["answer"] = "NOT_MET"
    done = _follow(second, offer)
    whole = second.send(operation="RECORD_SHOW", record_id=goal)
    after = first.send(operation="GOAL_TAKE")

    assert done["status"] == "COMPLETE", done
    assert {one["host"] for one in whole["sessions"]} == {"claude-code", "codex"}
    assert SENTENCE not in {one["asked"] for one in after["works"]}
