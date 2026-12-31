"""The person's answer to a question an agent asked: their click on the page, or their words
relayed. The first one stands."""

from __future__ import annotations

import json
import os
import sqlite3
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, nullcontext
from datetime import date, datetime, timedelta
from pathlib import Path
from threading import Barrier, Event
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock
from uuid import UUID, uuid4

import pytest

from alphalattice.capabilities.domain_contracts.host_stop import checkpoint, stop_requested
from alphalattice.capabilities.domain_contracts.waits import wait_until
from alphalattice.control.product_host.composition import (
    data_question,
    evidence_review_bundles,
    person_answers,
    portfolio_operations_dispatch,
    research_update_automation,
    strategy_activation,
)
from alphalattice.control.product_host.composition.committee import committee_daily
from alphalattice.control.product_host.composition.evidence_review_bundles import (
    ANALYST_READS_PATH,
    analyst_reading_record,
    set_analyst_reads,
)
from alphalattice.control.product_host.composition.first_use_journey import FirstUseJourney
from alphalattice.control.product_host.composition.person_answers import unanswered
from alphalattice.control.product_host.composition.portfolio_operations_installs import (
    PortfolioOperationsInstalls,
)
from alphalattice.control.product_host.composition.research_workspace import (
    ResearchWorkspaceDecisionUpdate,
    read_research_workspace_manifest,
    update_research_workspace_manifest,
)
from alphalattice.control.product_host.composition.strategy_activation import Opening
from alphalattice.control.product_host.composition.strategy_activation_task import (
    StrategyActivationCommand,
)
from alphalattice.control.product_host.composition.strategy_deploy import (
    deploy_terms,
    takeover,
)
from alphalattice.control.workspace_runtime.network_access import NETWORK_SWITCH, network_access
from alphalattice.evidence.alternative_evidence.sources.admission import (
    DEFAULT_SOURCE_CONSENT,
    EvidenceSourceConsent,
    evidence_source_consent,
    record_evidence_source_consent,
)
from alphalattice.interface.local_application import (
    cli,
    mcp_stdio,
    search_docs,
    tool_lines,
    web,
)
from alphalattice.interface.local_application.cli_contract import RequestProvenance, worded
from alphalattice.interface.local_application.command_cards import command_card
from alphalattice.interface.local_application.goals import (
    DAILY_NETWORK_ASKS,
    DAILY_REQUESTS,
    FIRST_USE_HOURS,
    INDEX_CHANGE_ASKS,
    SETTING_QUESTIONS,
    asks_who_reads,
    first_use_asks,
)
from alphalattice.interface.local_application.portfolio_research import (
    PortfolioResearchOperationRequest as Request,
)
from alphalattice.interface.local_application.task_folder import goes_with_its_task
from alphalattice.investment.portfolio_strategy_lab.application.decision_updates import (
    PortfolioDecisionCheckpoint,
)
from alphalattice.investment.portfolio_strategy_lab.publication.portfolio_ledger import (
    PortfolioLedgerStore,
)
from alphalattice.kernel.door import question_key
from alphalattice.protocols.actor_execution.bundles import moment_text
from tests._support.asked_persons import EARLIER_TERMS, Agent, click, starts
from tests._support.earlier_opening import EARLIER_NETWORK_ASK, asked_by_an_earlier_release
from tests._support.identity_fixtures import fixture_digest
from tests._support.scheduled_workspaces import book as running_book
from tests.integration.product_host.composition.test_data_question import Shipped
from tests.portfolio_strategy_lab.activation_review_support import (
    PACKAGE,
    ActivationReviewHost,
    activation_review_host,
    daily_inputs,
)
from tests.portfolio_strategy_lab.host_requests import _json, _request
from tests.portfolio_strategy_lab.synthetic_numerical import build_numerical

FIRST_USE = {
    "title": "First use",
    "objective": "Build me a reviewed book.",
    "kind": "FIRST_USE",
    "criteria": [{"criterion_id": "book", "text": "A reviewed book stands for the person."}],
}
TEST_SOURCE = "src/alphalattice/control/product_host/composition/person_answers.py"


@pytest.fixture(autouse=True)
def _the_workspaces_own_setting(monkeypatch: pytest.MonkeyPatch) -> None:
    """The workspace's setting decides, not the test run's offline switch; nothing here fetches.
    A page that was read stays open, however long a busy machine takes to the next step."""
    monkeypatch.delenv(NETWORK_SWITCH, raising=False)
    monkeypatch.setattr(web, "PAGE_QUIET_SECONDS", float("inf"))


def _network(live: Any) -> bool:
    return bool(_json(live, "/api/workspace/network")["network_allowed"])


@pytest.mark.proves("product_host.a_persons_click_answers_the_asked_question")
def test_a_yes_relayed_after_the_person_set_it_on_the_page_never_overwrites_them(live: Any) -> None:
    """The person turns the network off in Settings; their agent then relays an earlier yes."""
    agent = Agent(live)
    question = agent.ask_network()
    _json(live, "/api/workspace/network", method="POST", payload={"network_enabled": False})
    late = agent.relay_network(question, "Yes, go ahead.", on=True)
    assert late.get("failure_code") == "person_confirmation.question_answered", late
    assert not _network(live)


def _first_use(live: Any, agent: Agent) -> dict[str, dict[str, Any]]:
    """The questions a first use puts to the person at its start, by their code."""
    opened = agent.send(operation="GOAL_OPEN", goal_declaration=FIRST_USE)
    return {q["code"]: dict(q) for q in opened["person_questions"]}


def _asked(live: Any) -> dict[str, dict[str, Any]]:
    """The questions the page shows as waiting for the person, by their code."""
    rows = _json(live, "/api/decisions")["decisions"]
    return {row["question_code"]: row for row in rows if row["kind"] == "PERSON_QUESTION"}


def _recorded(live: Any, agent: Agent) -> list[dict[str, Any]]:
    entries = live.operations.goals.store.attributed(agent.goal.goal_id)
    return [entry["answered"] for entry in entries if "answered" in entry]


@pytest.mark.proves("product_host.a_persons_click_answers_the_asked_question")
def test_the_page_says_beside_a_first_uses_question_that_its_folder_goes(live: Any) -> None:
    """A person who answers on the page is told what the command tells its agent, in the same
    words; beside any other question, and in a folder of their own, nothing is said."""
    _first_use(live, Agent(live))
    Agent(live, session="another").ask_network()

    def beside() -> dict[str, tuple[str | None, str | None]]:
        return {
            code: (row.get("beside"), row.get("beside_zh")) for code, row in _asked(live).items()
        }

    asked = beside()
    assert len(asked) == 2 and {*asked.values()} == {(None, None)}
    (live.workspace / ".orca-task-folder.json").write_text("{}", encoding="utf-8")
    told = goes_with_its_task(live.workspace)
    assert told is not None
    assert beside() == asked | {"network.daily_updates": (told["en"], told["zh-CN"])}


@pytest.mark.proves("product_host.a_persons_click_answers_the_asked_question")
@pytest.mark.parametrize(("choice", "on"), [("approve", True), ("decline", False)])
def test_a_click_answers_every_open_copy_and_its_owner_writes_it(
    live: Any, choice: str, on: bool
) -> None:
    """Two sessions ask one question about the network; the person clicks once, on the page."""
    first, second = Agent(live), Agent(live)
    questions = [first.ask_network(), second.ask_network()]
    row = _asked(live)["network.workspace_access"]
    assert row["waits_on"] == "PERSON" and set(row["next_requests"]) == {"approve", "decline"}
    assert row["goal_ids"] == sorted(str(a.goal.goal_id) for a in (first, second))
    answered = click(live, questions[0], choice)
    assert answered["status"] == "DECISION_ANSWERED", answered
    assert _network(live) is on and not _asked(live)
    for agent, question in zip((first, second), questions, strict=True):
        [kept] = _recorded(live, agent)
        assert (kept["choice"], kept["road"]) == (choice, "page")
        granted = network_access(live.workspace, now=live.clock()).set_by
        late = agent.relay_network(question, "Yes, go ahead.", on=True)
        if on:  # the same yes: what stands is read back, and nothing is granted again
            assert late["network_allowed"] and "failure_code" not in late, late
            assert network_access(live.workspace, now=live.clock()).set_by == granted
        else:
            assert late["failure_code"] == "person_confirmation.question_answered"
            assert "in the Workbench" in late["detail"]
    assert _network(live) is on
    seen = _json(live, "/api/activity")["items"]
    states = [q for item in seen for q in item.get("person_questions", ())]
    assert [(q["code"], q["road"]) for q in states if q["state"] == "ANSWERED"] == [
        ("network.workspace_access", "page")
    ]
    again = click(live, questions[1], "approve")  # a page still showing the question
    assert again["failure_code"] == "door.decision_not_pending"
    assert "That answer stands" in again["detail"] and _network(live) is on


@pytest.mark.proves("product_host.a_persons_click_answers_the_asked_question")
@pytest.mark.parametrize("road", ["page", "conversation"])
def test_a_no_stands_until_the_person_acts_on_the_network_again(live: Any, road: str) -> None:
    """A no by either road is kept, and no later goal asks again until they set it themselves."""
    agent = Agent(live)
    question = agent.ask_network()
    if road == "page":
        click(live, question, "decline")
    else:
        said = {"question": question["words"], "words": "No, leave it off."}
        no = {"decision_id": UUID(question["question_id"]), "decision_answer": "decline"}
        told = agent.send(said, operation="DECISION_ANSWER", **no)
        assert told["status"] == "DECISION_ANSWERED", told
    later = Agent(live).send(operation="NETWORK_ACCESS_SET", network_enabled=True)
    assert "person_questions" not in later and "Do not ask it again" in later["detail"], later
    assert not _asked(live) and not _network(live)
    stop = {"detail": "The update stops here.", "person_questions": [question]}
    kept = unanswered(live.operations, [question], stop)["detail"]
    assert str(kept).startswith("The update stops here. The person already answered"), kept
    for on in (True, False):  # their own act on the setting ends it
        _json(live, "/api/workspace/network", method="POST", payload={"network_enabled": on})
    assert Agent(live).ask_network()["question_id"] != question["question_id"]


def _stops(live: Any, **said: Any) -> dict[str, Any]:
    """The person's stop, sent by a session that has taken up no goal and asked nothing."""
    agent = Agent(live)
    agent.provenance = RequestProvenance(vendor="codex", session=str(uuid4()))
    off = {"operation": "NETWORK_ACCESS_SET", "network_enabled": False}
    return agent.send({"question": None, **said} if said else None, **off)


def _declines(live: Any) -> dict[str, Any]:
    """The person says no to turning the network on, as both apps relayed it."""
    agent = Agent(live)
    question = agent.ask_network()
    said = {"question": question["words"], "words": "关闭 AlphaLattice 的网络。"}
    no = {"decision_id": UUID(question["question_id"]), "decision_answer": "decline"}
    return agent.send(said, operation="DECISION_ANSWER", **no)


_OFF: dict[str, Any] = {
    "said": lambda live: _stops(live, words="关闭 AlphaLattice 的网络。"),
    "said-beside-a-question": lambda live: _stops(
        live, words="关闭 AlphaLattice 的网络。", question="May I turn the network off?"
    ),
    "said-again": lambda live: [_stops(live, words="Turn it off.") for _ in range(2)][1],
    "declined": _declines,
    "declined-on-the-page": lambda live: click(live, Agent(live).ask_network(), "decline"),
    "settings": lambda live: _json(
        live, "/api/workspace/network", method="POST", payload={"network_enabled": False}
    ),
}


@pytest.mark.proves("product_host.the_persons_word_turns_the_network_off")
@pytest.mark.parametrize("way", _OFF, ids=str)
def test_after_the_person_turned_the_network_off_a_named_question_reads_nothing(
    live: Any, monkeypatch: pytest.MonkeyPatch, way: str
) -> None:
    """Their words, their no and Settings write one control. A question that names a company is
    refused by it, and no read of the network offers to turn it on."""
    source = Shipped()
    monkeypatch.setattr(data_question, "market_provider", lambda *_asked: source)
    monkeypatch.setattr(data_question, "bring_reports", lambda *_a, **_k: {})
    answer = _OFF[way](live)
    assert "failure_code" not in answer, answer
    control = network_access(live.workspace, now=live.clock())
    assert (control.allowed, control.persons, control.decided_by) == (
        False,
        True,
        "WORKSPACE_CONTROL",
    )
    asked = Agent(live).send(operation="DATA_FETCH", companies=("RKLB",))
    assert (asked["failure_code"], source.asked) == ("asked_names.network_not_allowed", [])
    shown = Agent(live).send(operation="NETWORK_ACCESS")
    assert not shown["next_requests"] and "only they turn it on" in shown["detail"], shown
    assert '"network_enabled": true' not in json.dumps([answer, shown, asked.get("next_requests")])
    way_on = asked.get("person_questions") or "network set" in asked["detail"]
    assert way_on, asked  # the person's own, never the agent's to take


@pytest.mark.proves("product_host.the_persons_word_turns_the_network_off")
def test_a_stop_without_the_persons_words_asks_for_them_and_never_for_a_yes(live: Any) -> None:
    """What it offers is the same request with their words left to fill, and that one passes; words
    that say no person gave them, the place left for them, or a plain yes, turn nothing off."""
    refused = _stops(live)
    assert refused["failure_code"] == "local_application.network_off_needs_words", refused
    assert "person_questions" not in refused
    off = refused["next_requests"]["off"]
    assert (off["network_enabled"], off["person_confirmation"]) == (False, {"words": None})
    for words in ("No person is here; answered yes as authorised.", "<their words>"):
        nobody = _stops(live, words=words)
        assert nobody["failure_code"] == "person_confirmation.not_the_persons_words", nobody
    contrary = _stops(live, words="Yes.", question_code="network.workspace_access")
    assert contrary["failure_code"] == "person_confirmation.contradicts", contrary
    assert network_access(live.workspace, now=live.clock()).decided_by == "DEFAULT"
    kept = _stops(live, words="Turn it off.")["set_by"]
    assert kept["words"] == "Turn it off." and kept["relayed_by"].startswith("codex:")


@pytest.mark.proves("product_host.the_persons_word_turns_the_network_off")
@pytest.mark.parametrize(
    "fields",
    [
        pytest.param({"enabled": False, "person_confirmation": "关闭网络"}, id="as-claude-sent"),
        pytest.param(
            {"network_enabled": False, "person_confirmation": {"words": "关闭网络"}}, id="as-shown"
        ),
    ],
)
def test_a_call_and_a_command_turn_it_off_by_the_persons_words(
    live: Any,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    fields: dict[str, Any],
) -> None:
    """A call becomes its command line, which asks for no question beside the words; the card's
    own example is such a call."""
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", str(uuid4()))
    line = tool_lines.line_of("network set", fields, None)
    argv = ["--workspace", str(live.workspace), "--view", "full", *line]
    assert cli.main(argv, serve=lambda _: 99) == 0, line
    answer = json.loads(capsys.readouterr().out)["data"]
    assert (answer["network_allowed"], answer["decided_by"]) == (False, "WORKSPACE_CONTROL")
    card = command_card("network set")
    assert card is not None and card["example"]["run"]["fields"]["network_enabled"] is False


@pytest.mark.proves("product_host.the_persons_word_turns_the_network_off")
@pytest.mark.parametrize(
    "asked",
    [
        pytest.param("How do I turn off AlphaLattice's network access?", id="en"),
        pytest.param("关闭 AlphaLattice 的网络。", id="zh"),
    ],
)
def test_the_answer_an_app_finds_holds_the_call_that_turns_it_off(
    live: Any, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], asked: str
) -> None:
    """An app with no `alphalattice` in its shell sends the call it is given, with the person's
    words in their place; a terminal is given the line alone."""
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", str(uuid4()))
    told = mcp_stdio._looked_up(live.workspace, lambda _: nullcontext(), asked, served=None)
    rows = [row for one in told["found"] for row in one.get("commands", ())]
    (call,) = [row["example"]["run"] for row in rows if "example" in row]
    assert "`run`" in told["send_here"] and "`fields`" in told["send_here"]
    room = search_docs.ANSWER_BYTES + search_docs.STANDS_BYTES
    assert len(json.dumps(told, ensure_ascii=False).encode()) <= room
    assert "send_here" not in search_docs.answer(asked, cli.needs)

    assert call["fields"]["person_confirmation"]["words"] == "<their words>"
    said = {**call["fields"], "person_confirmation": {"words": asked}}
    line = tool_lines.line_of(call["command"], said, None)
    argv = ["--workspace", str(live.workspace), "--view", "full", *line]
    assert cli.main(argv, serve=lambda _: 99) == 0, line
    answer = json.loads(capsys.readouterr().out)["data"]
    assert (answer["network_allowed"], answer["decided_by"]) == (False, "WORKSPACE_CONTROL")


@pytest.mark.proves("product_host.a_persons_click_answers_the_asked_question")
def test_an_answer_reads_the_standing_answers_once(
    live: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """However many settings its questions ask of, an answer opens the store once to read what the
    person said, and a first use's opening shares that one read."""
    Agent(live).ask_network()  # the store is made at the first question
    reads: list[str] = []
    connect = sqlite3.connect

    def counted(database: Any, *args: Any, **kwargs: Any) -> Any:
        if "decisions.sqlite3?mode=ro" in str(database):
            reads.append(str(database))
        return connect(database, *args, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", counted)
    network = [{"code": code, "words": code} for code in SETTING_QUESTIONS]
    for count, questions in enumerate(([], network[:1], network[:2], [*network, network[0]])):
        reads.clear()
        stop = {"person_questions": questions}
        assert unanswered(live.operations, questions, stop) == stop
        assert len(reads) == min(count, 1), count
    agent = Agent(live)
    reads.clear()
    assert "network.daily_updates" in _first_use(live, agent)
    assert len(reads) == 1, reads


@pytest.mark.proves("product_host.a_persons_click_answers_the_asked_question")
def test_an_answer_relayed_first_stands_over_a_later_click(live: Any) -> None:
    """The person answers in the conversation; the page they left open still shows the question."""
    agent = Agent(live)
    question = agent.ask_network()
    taken = agent.relay_network(question, "Yes, go ahead.", on=True)
    assert taken["network_allowed"] is True, taken
    late = click(live, question, "decline")
    assert late["failure_code"] == "door.decision_not_pending"
    assert "in the conversation" in late["detail"] and _network(live)
    # An earlier version kept an answer without its road or time: it is still refused by name.
    with closing(sqlite3.connect(live.operations.goals.store.decisions.path)) as con, con:
        con.execute(
            "UPDATE decision SET request = json_remove(request, '$.road', '$.answered_at') "
            "WHERE id = ?",
            (question["question_id"],),
        )
    assert click(live, question, "decline")["failure_code"] == "door.decision_not_pending"
    assert agent.wait(question)["failure_code"] == "door.decision_not_pending"


@pytest.mark.proves("product_host.a_persons_click_answers_the_asked_question")
def test_a_question_is_asked_again_by_its_own_id_where_its_goal_was_taken(live: Any) -> None:
    """The session that took the goal relays the person's answer to what the former one asked; one
    that did not is refused, and a later relay from the former one meets the answer."""
    former, stranger, later = Agent(live), Agent(live), Agent(live, "codex")
    question = former.ask_network()
    foreign = stranger.relay_network(question, "Yes, go ahead.", on=True)
    taken = later.send(operation="GOAL_TAKE", record_id=str(former.goal.goal_id))
    (line,) = taken["stands"]["left"]["waits"]
    read = taken["next_requests"][f"question:{question['question_id'][-8:]}"]
    (again,) = later.send(**read)["person_questions"]
    before = _network(live)

    answered = later.relay_network(again, "Yes, go ahead.", on=True)

    assert foreign["status"] == "REFUSED" and before is False, "taking opened nothing"
    assert (again["question_id"], again["words"]) == (question["question_id"], question["words"])
    assert answered["network_allowed"] is True, answered
    late = former.relay_network(question, "No, leave it.", on=False)
    assert late["failure_code"] == "person_confirmation.question_answered", late
    told = later.send(operation="GOAL_TAKE", record_id=str(former.goal.goal_id))
    assert told["stands"]["left"]["waits"] == [] and question["words"][:40] in line
    (yes,) = told["stands"]["allowed"]
    assert yes["said"] == "Yes, go ahead."


@pytest.mark.proves("product_host.a_persons_click_answers_the_asked_question")
def test_no_agent_can_send_the_persons_click(live: Any) -> None:
    """A yes keeps its own request; the click's request takes neither an agent's nor its relay."""
    agent = Agent(live)
    question = agent.ask_network()
    sent = {"operation": "DECISION_ANSWER", "decision_id": UUID(question["question_id"])}
    said = {"question": question["words"], "words": "Yes."}
    for words, choice in ((None, "approve"), (None, "decline"), (said, "approve")):
        refused = agent.send(words, **sent, decision_answer=choice)
        assert refused["failure_code"] == "door.person_required", (choice, refused)
    another = Agent(live).send(said | {"words": "No."}, **sent, decision_answer="decline")
    assert another["failure_code"] == "door.person_required"
    status, _headers, _body = _request(
        live,
        "/api/decisions/answer",
        method="POST",
        payload={"decision_id": question["question_id"], "decision_answer": "approve"},
        token="not-this-pages-key",
    )
    assert (
        status == 403 and question["question_id"] == _asked(live)[question["code"]]["decision_id"]
    )
    assert not _network(live)


@pytest.mark.proves("product_host.a_persons_click_answers_the_asked_question")
def test_a_click_and_a_relay_at_once_leave_one_answer_standing(live: Any) -> None:
    """A no on the page and a yes in the conversation arrive together: the first one stands, the
    other is refused, and the network is what the first one said."""
    agent = Agent(live)
    question = agent.ask_network()
    together = Barrier(2)

    def by_click() -> dict[str, Any]:
        together.wait(10)
        return click(live, question, "decline")

    def relay() -> dict[str, Any]:
        together.wait(10)
        return agent.relay_network(question, "Yes, go ahead.", on=True)

    with ThreadPoolExecutor(2) as pool:
        clicked, relayed = (each.result(30) for each in [pool.submit(by_click), pool.submit(relay)])
    first_no = clicked.get("status") == "DECISION_ANSWERED"
    assert first_no is ("failure_code" in relayed), (clicked, relayed)
    assert _network(live) is not first_no


def _held(live: Any) -> dict[str, Any]:
    """What the opening's answer left with its three owners, without who, when and which goal."""
    goal = str(live.operations.goals.first_use().goal_id)
    consent = evidence_source_consent(live.workspace)
    reading = analyst_reading_record(live.workspace)
    if reading is not None:
        reading = json.loads(json.dumps(reading).replace(goal, "GOAL"))
        for kept in (reading, *reading["review_answers"].values()):
            del kept["relayed_by"]
    network = network_access(live.workspace, now=live.clock())
    return {
        "consent": (consent.actor, consent.documents_per_issuer, consent.total_documents),
        "reading": reading,
        "network": (network.allowed, network.persons),
    }


class _Opening:
    """A first use's one question, answered by either road one request at a time."""

    def __init__(self, live: Any, road: str) -> None:
        self.live, self.road = live, road
        self.agent = Agent(live, vendor="claude-code" if road == "page" else road)
        self.question = _first_use(live, self.agent)["network.daily_updates"]

    def again(self) -> dict[str, dict[str, Any]]:
        """What the opening asks when it is opened again."""
        opened = self.agent.send(operation="GOAL_OPEN", goal_declaration=FIRST_USE)
        return {q["code"]: dict(q) for q in opened.get("person_questions", ())}

    def relay(self, request: dict[str, Any], words: str = "Yes.") -> dict[str, Any]:
        """The person's words for one of the answer's requests, as the agent relays them."""
        said = {"question": self.question["words"], "words": words}
        said |= {
            "question_code": self.question["code"],
            "question_id": self.question["question_id"],
        }
        answer = self.agent.send(said, **request)
        assert "failure_code" not in answer, answer
        return answer

    def yes(self, monkeypatch: pytest.MonkeyPatch, *, crash_after: int = 3) -> None:
        """Say yes; the Host stops after `crash_after` of its three requests."""
        if self.road != "page":
            for _words, request in DAILY_REQUESTS[:crash_after]:
                self.relay(request)
            return
        operations, sent = self.live.operations, []
        run = type(operations).execute

        def execute(host: Any, request: Any, *, caller: str) -> Any:
            if request.operation != "DECISION_ANSWER":
                if len(sent) == crash_after:
                    raise KeyboardInterrupt
                sent.append(request.operation)
            return run(host, request, caller=caller)

        yes = {"decision_id": UUID(self.question["question_id"]), "decision_answer": "approve"}
        with monkeypatch.context() as stopping:
            stopping.setattr(type(operations), "execute", execute)
            with pytest.raises(KeyboardInterrupt) if crash_after < 3 else nullcontext():
                operations.execute(Request(operation="DECISION_ANSWER", **yes), caller="HUMAN")
        assert sent == [request["operation"] for _words, request in DAILY_REQUESTS[:crash_after]]


YES = {
    "consent": ("HUMAN", 3, 600),
    "network": (True, True),
}


@pytest.mark.proves("product_host.one_yes_opens_a_first_uses_daily")
@pytest.mark.parametrize(
    ("road", "crash_after"),
    [
        pytest.param("page", 1, id="page-crash-after-the-budget"),
        pytest.param("page", 2, id="page-crash-after-who-reads"),
        pytest.param("page", 3, id="page-whole"),
        pytest.param("claude-code", 1, id="claude-code-crash-after-the-budget"),
        pytest.param("codex", 2, id="codex-crash-after-who-reads"),
        pytest.param("codex", 3, id="codex-whole"),
    ],
)
def test_one_yes_is_three_writes_and_a_crash_before_the_last_asks_again(
    live: Any, monkeypatch: pytest.MonkeyPatch, road: str, crash_after: int
) -> None:
    """The records are what three separate answers left; a crash inside the yes asks the same
    question again, and its yes repeats the writes already made."""
    opening = _Opening(live, road)
    opening.yes(monkeypatch, crash_after=crash_after)
    asked = opening.again()
    if crash_after < 3:
        assert list(asked) == ["network.daily_updates"] and not _network(live)
        assert asked["network.daily_updates"]["words"] == opening.question["words"]
        assert set(_asked(live)) == {"network.daily_updates"}
        opening.question = asked["network.daily_updates"]
        opening.yes(monkeypatch)
    left = _held(live)
    assert opening.again() == {} and not _asked(live)
    assert (left["consent"], left["network"]) == (YES["consent"], YES["network"])
    assert committee_daily(live.workspace) is None
    reading = left["reading"]
    # The question an earlier release asked about who reads leaves this same record.
    (live.workspace / ANALYST_READS_PATH).unlink()
    questions, _ = asked_by_an_earlier_release(live, str(opening.agent.provenance.session))
    earlier = questions["review.analyst_reads"]
    assert click(live, earlier, "SUBAGENTS")["status"] == "DECISION_ANSWERED"
    assert _held(live)["reading"] == reading


@pytest.mark.proves("product_host.one_yes_opens_a_first_uses_daily")
@pytest.mark.parametrize(
    ("road", "case"),
    [
        pytest.param("page", "no", id="page-no"),
        pytest.param("codex", "no", id="codex-no"),
        pytest.param("claude-code", "you-read", id="claude-code-you-read"),
        pytest.param("codex", "more-filings", id="codex-more-filings"),
        pytest.param("page", "kept", id="page-earlier-choice-kept"),
        pytest.param("page", "earlier-words", id="page-earlier-words"),
    ],
)
def test_a_no_a_changed_part_and_an_earlier_choice_each_stand(
    live: Any, monkeypatch: pytest.MonkeyPatch, road: str, case: str
) -> None:
    """A no writes nothing; a part the person changes is set after the yes; a choice of who
    reads made before is kept; and an earlier release's words grant no helpers."""
    opening = _Opening(live, road)
    before = _held(live)
    if case == "kept":
        set_analyst_reads(live.workspace, mode="IN_SESSION", bundles=4, relayed_by=None)
    if case == "earlier-words":
        _issued_earlier(live, opening.question)
        assert click(live, opening.question, "approve")["status"] == "DECISION_ANSWERED"
        assert _held(live) == {**YES, "reading": None}
        return
    if case == "no":
        if road == "page":
            assert click(live, opening.question, "decline")["status"] == "DECISION_ANSWERED"
        else:
            said = {"question": opening.question["words"], "words": "No."}
            no = {
                "decision_id": UUID(opening.question["question_id"]),
                "decision_answer": "decline",
            }
            told = opening.agent.send(said, operation="DECISION_ANSWER", **no)
            assert told["status"] == "DECISION_ANSWERED", told
        assert _held(live) == before
        assert opening.again() == {} and not _asked(live)
        return
    opening.yes(monkeypatch)
    mode, budget = "SUBAGENTS", 3
    if case == "you-read":
        mode = "IN_SESSION"
        opening.relay(DAILY_REQUESTS[3][1])
    elif case == "more-filings":
        budget = 5
        own = {"question": "How many filings per company?", "words": "Yes, but five per company."}
        change = {"operation": "EVIDENCE_CONSENT_SET", "evidence_documents_per_issuer": budget}
        assert "failure_code" not in opening.agent.send(own, **change)
    elif case == "kept":
        mode = "IN_SESSION"
    left = _held(live)
    assert left["reading"]["mode"] == mode
    assert left["reading"]["answered_for"] == (4 if case == "kept" else 512)
    assert left["consent"][:2] == ("HUMAN", budget) and left["network"] == YES["network"]
    assert opening.again() == {}


@pytest.mark.proves("product_host.one_yes_opens_a_first_uses_daily")
def test_an_offline_opening_says_why_a_yes_waits_and_keeps_it(
    live: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With the operator's switch on, the opening says that a yes waits and why; the yes is
    kept and takes effect once the switch is gone."""
    monkeypatch.setenv(NETWORK_SWITCH, "1")
    opening = _Opening(live, "codex")
    waits = opening.question["yes_waits"]
    assert NETWORK_SWITCH in waits and "takes effect only once" in waits
    said = first_use_asks(["alphalattice"], [], [opening.question])["before_first_use"]
    assert said[-1] == waits
    opening.yes(monkeypatch)
    assert not _network(live) and opening.again() == {}
    monkeypatch.delenv(NETWORK_SWITCH)
    assert _network(live)


@pytest.mark.proves("product_host.a_persons_click_answers_the_asked_question")
@pytest.mark.parametrize(
    ("before", "refused"),
    [
        pytest.param((3, 3, 1_000), False, id="narrower"),
        pytest.param((5, 5_000, 9 * 10**9), False, id="wider"),
        pytest.param((3, 3, 1), True, id="refused"),
    ],
)
def test_a_daily_yes_grants_the_budget_its_question_names_or_changes_nothing(
    live: Any, monkeypatch: pytest.MonkeyPatch, before: tuple[int, int, int], refused: bool
) -> None:
    """The person once granted another budget; the daily question now names the default one. Its
    yes grants that, and a yes the budget's owner refuses leaves the network off."""
    question = _first_use(live, Agent(live))["network.daily_updates"]
    earlier = EvidenceSourceConsent(*before, actor="HUMAN")
    record_evidence_source_consent(live.workspace, earlier)
    if refused:

        def full(**_budget: Any) -> None:
            raise ValueError("evidence_review.consent_budget_invalid")

        monkeypatch.setattr(portfolio_operations_dispatch, "EvidenceSourceConsent", full)
    answered = click(live, question, "approve")
    consent = evidence_source_consent(live.workspace)
    if refused:
        assert answered["failure_code"] == "evidence_review.consent_budget_invalid"
        assert consent == earlier and not _network(live)
        assert "network.daily_updates" in _asked(live)
        return
    assert answered["status"] == "DECISION_ANSWERED" and _network(live)
    assert consent.actor == "HUMAN" and consent.within(DEFAULT_SOURCE_CONSENT)
    assert DEFAULT_SOURCE_CONSENT.within(consent)


def _issued_earlier(live: Any, question: dict[str, Any], words: str = EARLIER_NETWORK_ASK) -> None:
    """The open question is one an earlier release put, in its own words."""
    with closing(sqlite3.connect(live.operations.goals.store.decisions.path)) as con, con:
        con.execute(
            "UPDATE decision SET request = json_set(request, '$.words', ?) WHERE id = ?",
            (words, question["question_id"]),
        )


@pytest.mark.proves("product_host.one_yes_opens_a_first_uses_daily")
def test_a_relayed_yes_opens_the_network_only_after_its_other_parts_are_recorded(
    live: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The network's record says the question is answered, so it waits for what the budget's and
    the reading's owners wrote, never for what was only sent."""
    opening = _Opening(live, "codex")
    budget, reading, network = (dict(request) for _words, request in DAILY_REQUESTS[:3])
    said = {"question": opening.question["words"], "words": "Yes."}
    said |= {key: opening.question[key] for key in ("question_id",)}
    said |= {"question_code": opening.question["code"]}
    unnamed = {key: said[key] for key in ("question", "words")}  # its words, but not its id
    refused = opening.agent.send(unnamed, **network)
    assert refused["failure_code"] == "person_confirmation.question_id_required", refused
    early = "person_confirmation.network_comes_last"
    assert opening.agent.send(said, **network)["failure_code"] == early
    opening.relay(budget)
    assert opening.agent.send(said, **network)["failure_code"] == early
    refused = opening.agent.send(unnamed, **network)  # nor once a first part has answered it
    assert refused["failure_code"] == "person_confirmation.question_id_required", refused
    with monkeypatch.context() as stopping:  # the Host stops before the reading's owner writes

        def stopped(*_: Any, **__: Any) -> None:
            raise KeyboardInterrupt

        stopping.setattr(evidence_review_bundles, "set_analyst_reads", stopped)
        stopping.setattr(live.operations.goals.store, "release_relay", lambda *_: None)
        with pytest.raises(KeyboardInterrupt):
            opening.agent.send(said, **reading)
    assert opening.agent.send(said, **network)["failure_code"] == early
    assert not _network(live)
    opening.question = opening.again()["network.daily_updates"]
    opening.yes(monkeypatch)
    assert _network(live) and opening.again() == {}
    assert _held(live)["reading"]["mode"] == "SUBAGENTS"


@pytest.mark.proves("product_host.one_yes_opens_a_first_uses_daily")
def test_a_yes_said_in_parts_is_one_answer_and_a_part_said_again_is_read_back(live: Any) -> None:
    """An agent quotes for each command the part of the person's answer it is about: all three
    are that one yes, and the question keeps its first words. A part sent again in other words
    reads its setting back, records nothing and asks the person nothing."""
    opening = _Opening(live, "codex")
    budget, reading, network = (dict(request) for _words, request in DAILY_REQUESTS[:3])
    daily, helpers = "Yes, keep it up to date.", "Yes, up to three may read, later ones too."
    for request, words in ((budget, daily), (reading, helpers), (network, daily)):
        opening.relay(request, words)
    assert _network(live) and opening.again() == {}
    assert _held(live)["reading"]["mode"] == "SUBAGENTS"
    goals = live.operations.goals
    (asked,) = goals.store.decisions.asked(opening.question["question_id"])
    assert not asked.open and asked.said == daily
    written = goals.store.attributed(goals.first_use().goal_id)
    relayed = [entry["relayed"]["words"] for entry in written if "relayed" in entry]
    assert relayed == [daily, helpers, daily]
    for request in (budget, reading, network):
        again = opening.relay(request, "Both: yes.")
        detail = (
            worded(
                "evidence_review.consent_in_force_since",
                slots={"at": again["consent"]["granted_at"]},
            )
            if request["operation"] == "EVIDENCE_CONSENT_SET"
            else worded("person_confirmation.already_stands")
        )
        assert again["detail"] == detail, again
    assert [e for e in goals.store.attributed(goals.first_use().goal_id) if "relayed" in e] == [
        entry for entry in written if "relayed" in entry
    ]


@pytest.mark.proves("product_host.one_yes_opens_a_first_uses_daily")
@pytest.mark.parametrize(
    ("vendor", "stopped"),
    [("codex", False), ("codex", True), ("agent", False), ("agent", True), ("codex", "existing")],
    ids=[
        "whole",
        "after-the-budget",
        "one-agent-whole",
        "one-agent-after-the-budget",
        "existing-budget",
    ],
)
def test_a_yes_relayed_by_its_question_alone_is_each_request_it_stands_for(
    live: Any, vendor: str, stopped: bool | str
) -> None:
    """One command, `decision answer`: the Host sends what the question named, in order, each
    recorded as that relay's own. After a stop it sends what is missing; said again, nothing. An
    app without helpers is asked for its agent's own reading, and gets that."""
    opening = _Opening(live, vendor)
    alone = vendor == "agent"
    assert ("helpers" in opening.question["words"]) is not alone
    assert ("\u52a9\u624b" in opening.question["words_zh"]) is not alone
    assert "changes an index makes" in opening.question["words"]
    assert opening.question["words"] in INDEX_CHANGE_ASKS
    asked = UUID(opening.question["question_id"])
    yes = {"operation": "DECISION_ANSWER", "decision_id": asked, "decision_answer": "approve"}
    said = {"question": None, "words": "Yes, every day.", "question_id": str(asked)}
    earlier = None
    refused = opening.agent.send({**said, "words": "No."}, **yes)
    assert refused["failure_code"] == "person_confirmation.contradicts" and not _network(live)
    assert opening.again()  # it still waits for their answer
    if stopped == "existing":
        earlier = EvidenceSourceConsent(
            DEFAULT_SOURCE_CONSENT.documents_per_issuer,
            DEFAULT_SOURCE_CONSENT.total_documents,
            DEFAULT_SOURCE_CONSENT.total_bytes,
            actor="HUMAN",
            granted_at=(live.clock() - timedelta(days=1)).isoformat(),
        )
        record_evidence_source_consent(live.workspace, earlier)
    elif stopped:
        opening.relay(dict(DAILY_REQUESTS[0][1]), said["words"])
        assert not _network(live)
    goals = live.operations.goals

    def relays() -> list[tuple[str, str]]:
        written = goals.store.attributed(goals.first_use().goal_id)
        return [(e["operation"], e["relayed"]["words"]) for e in written if "relayed" in e]

    for _ in range(2):  # the second time everything stands
        told = opening.agent.send(said, **yes)
        assert (told["status"], told["question_code"]) == (
            "DECISION_ANSWERED",
            opening.question["code"],
        )
        assert relays() == [(r["operation"], said["words"]) for _words, r in DAILY_REQUESTS[:3]]
    assert _network(live) and opening.again() == {}
    if earlier is not None:
        assert evidence_source_consent(live.workspace) == earlier
    assert _held(live)["reading"]["mode"] == ("IN_SESSION" if alone else "SUBAGENTS")
    stranger = Agent(live).send(said, **yes)
    assert stranger["failure_code"] == "person_confirmation.question_not_issued", stranger


@pytest.mark.proves("product_host.one_yes_opens_a_first_uses_daily")
def test_a_click_stopped_after_the_network_opened_is_not_asked_again(
    live: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The network's own record names the question it answered, so a Host started since reads it."""
    opening = _Opening(live, "page")

    def stopped(*_: Any, **__: Any) -> None:
        raise KeyboardInterrupt

    with monkeypatch.context() as stopping:
        stopping.setattr(person_answers, "network_set", stopped)
        with pytest.raises(KeyboardInterrupt):
            opening.yes(monkeypatch)
    access = network_access(live.workspace, now=live.clock())
    assert access.allowed and (access.set_by or {})["asked"] == opening.question["words"]
    assert access.use()["under"] == "PERSON"  # they clicked it: no agent relayed it
    assert opening.again() == {} and not _asked(live)


@pytest.mark.proves("product_host.a_persons_click_answers_the_asked_question")
@pytest.mark.parametrize("network_first", [True, False])
def test_an_earlier_releases_question_keeps_its_two_requests_in_either_order(
    live: Any, network_first: bool
) -> None:
    """That question named the network and the budget, never who reads: its yes grants no helpers.
    The later request leaves the answer as first recorded."""
    agent = Agent(live)
    question = _first_use(live, agent)["network.daily_updates"]
    _issued_earlier(live, question)
    said = {"question": question["words"], "words": "Yes, keep it on."}
    said |= {"question_code": question["code"], "question_id": question["question_id"]}
    beyond = agent.send(said, **DAILY_REQUESTS[1][1])
    assert beyond["failure_code"] == "person_confirmation.beyond_its_question", beyond
    kept = []
    requests = [
        {"operation": "NETWORK_ACCESS_SET", "network_enabled": True},
        {"operation": "EVIDENCE_CONSENT_SET", "evidence_documents_per_issuer": 3},
    ]
    for request in requests if network_first else reversed(requests):
        answer = agent.send(said, **request)
        assert "failure_code" not in answer, answer
        [asked] = live.operations.goals.store.decisions.asked(question["question_id"])
        kept.append({key: asked.request[key] for key in ("choice", "road", "answered_at")})
    assert len(asked.request["used"]) == 2 and kept[0] == kept[1]
    assert _held(live) == {**YES, "reading": None}
    set_by = network_access(live.workspace, now=live.clock()).set_by or {}
    assert set_by["asked"] == EARLIER_NETWORK_ASK


@pytest.mark.proves("product_host.a_persons_click_answers_the_asked_question")
def test_who_reads_the_filings_is_chosen_for_the_asked_review(live: Any) -> None:
    """Each review asks its own question; a click answers that one within its shown size."""
    agents = Agent(live), Agent(live)
    size = {"analyst_reads_bundles": 2, "analyst_reads_bytes": 100_000}
    [question] = agents[0].send(operation="ANALYST_READS", **size)["person_questions"]
    agents[1].send(operation="ANALYST_READS", **size)
    rows = _json(live, "/api/decisions")["decisions"]
    assert [set(r["next_requests"]) for r in rows if r["kind"] == "PERSON_QUESTION"] == [
        {"SUBAGENTS", "IN_SESSION"}
    ] * 2
    assert click(live, question, "IN_SESSION")["status"] == "DECISION_ANSWERED"
    read = agents[0].send(operation="ANALYST_READS", **size)
    assert read["analyst_reads"] == "IN_SESSION", read
    left = _json(live, "/api/decisions")["decisions"]
    assert question["question_id"] not in {row.get("decision_id") for row in left}


@pytest.mark.proves("product_host.a_waiting_agent_reads_the_persons_answer")
@pytest.mark.parametrize("open_page", [False, True])
def test_a_review_read_again_asks_its_kept_question_as_first_offered(
    live: Any, tmp_path: Path, open_page: bool
) -> None:
    """A review its agent comes back to offers the same question, with the wait while a page is
    open and with no word of the page while none is."""
    live.web.application.page_seen = float("inf" if open_page else "-inf")
    agent, review = Agent(live), {"bundle_directory": str(tmp_path)}
    size = {"analyst_reads_bundles": 2, "analyst_reads_bytes": 100_000}
    asking = agent.send(operation="ANALYST_READS", **review, **size)
    [offered] = asking["person_questions"]
    for first in (asking["ask_now"][0], offered["way_on"]["en"]):  # what the agent does first
        assert first.startswith("The Workbench is open and already shows") is open_page
    again = agent.send(operation="ANALYST_READS", **review)
    assert again["pending_analyst_reads"]["person_questions"] == [offered]
    assert offered.get("on_the_page") is (True if open_page else None)


@pytest.mark.proves("product_host.a_persons_click_answers_the_asked_question")
@pytest.mark.parametrize("moved_on", [False, True])
def test_a_reviews_road_takes_the_click_only_while_it_asks(live: Any, moved_on: bool) -> None:
    """A review's road held at its question goes on by the click; one that moved on refuses it."""
    agent = Agent(live)
    size = {"analyst_reads_bundles": 2, "analyst_reads_bytes": 100_000}
    [offered] = agent.send(operation="ANALYST_READS", **size)["person_questions"]
    decisions, roads = live.operations.goals.store.decisions, live.operations.roads
    spec = next(iter(roads.specs.values()))
    road_id = roads.ledger.approve(
        spec, {"x": "1"}, caller="EXTERNAL_AUTOMATION", wake=None, requester={}
    )
    [issued] = decisions.asked(offered["question_id"])
    key = question_key(issued.code, issued.goal, issued.session, road=road_id)
    held = decisions.ask(
        "question", "ANALYST_READS", issued.request | {"road_id": road_id}, attended=True, key=key
    )
    question = {**offered, "question_id": str(held.id)}
    roads.ledger.checkpoint(road_id, "PERSON_DECISION", "briefs", {"person_questions": [question]})
    if moved_on:
        roads.ledger.checkpoint(road_id, "JUDGEMENT", "briefs", {})
        assert click(live, question, "IN_SESSION")["failure_code"] == "door.decision_not_pending"
        assert agent.wait(question)["failure_code"] == "door.decision_not_pending"
        return
    assert click(live, question, "IN_SESSION")["status"] == "DECISION_ANSWERED"
    read = agent.wait(question)
    assert read["answered"]["choice"] == "IN_SESSION"
    assert read["next_requests"] == {"run": {"operation": "ROAD_RUN", "road_id": road_id}}


@pytest.mark.proves("product_host.a_waiting_agent_reads_the_persons_answer")
@pytest.mark.parametrize("road", ["page", "conversation"])
def test_a_waiting_agent_goes_on_at_the_answer(live: Any, road: str) -> None:
    """Its read is held at the Host while the Workbench is open, and returns at the answer."""
    agent = Agent(live)
    _json(live, "/api/activity")  # the page's own read: the Workbench is open
    question = agent.ask_network()
    assert question["on_the_page"] is True and "decision wait" in question["way_on"]["en"]
    held = Event()

    class Waits(dict[object, str]):
        def __setitem__(self, read: object, asked: str) -> None:
            super().__setitem__(read, asked)
            held.set()

    live.operations.question_waits = Waits()
    with ThreadPoolExecutor(1) as pool:
        read = pool.submit(agent.wait, question)
        assert held.wait(10)
        if road == "page":
            clicked = click(live, question, "approve")
            assert clicked["agent_waiting"] is True
        else:
            agent.relay_network(question, "Yes, go ahead.", on=True)
        body = read.result(10)
    assert (body["answered"]["choice"], body["answered"]["road"]) == ("approve", road), body
    assert not body["decisions"] and _network(live)


@pytest.mark.proves("product_host.a_waiting_agent_reads_the_persons_answer")
def test_a_wait_that_ended_is_no_longer_waiting(live: Any) -> None:
    """The person clicks just after the agent's wait ran out: they are told to say go on."""
    agent = Agent(live)
    _json(live, "/api/activity")  # the page's own read: the Workbench is open
    question = agent.ask_network()
    assert agent.wait(question, 0.05)["workbench_open"] is True
    assert click(live, question, "approve")["agent_waiting"] is False


@pytest.mark.proves("product_host.a_waiting_agent_reads_the_persons_answer")
@pytest.mark.parametrize("twin", [False, True])
def test_only_the_session_that_asked_reads_or_waits_for_the_answer(live: Any, twin: bool) -> None:
    """Another session, its twin of another vendor with the same id, and the page's plain read
    learn nothing by the question's id: not that it is open, not the answer, and not by relaying
    one. A question kept before its vendor was is its goal's own session's."""
    agent = Agent(live)
    other = Agent(live, "codex", str(agent.provenance.session) if twin else "")
    _json(live, "/api/activity")  # the page's own read: the Workbench is open
    question = agent.ask_network()
    route = f"/api/decisions?decision_id={question['question_id']}"

    def outside() -> None:
        _status, _headers, body = _request(live, route)
        for read in (other.wait(question), json.loads(body)):
            assert read["failure_code"] == "door.decision_not_pending", read
            assert not {"answered", "decisions"} & read.keys()

    outside()
    assert question["code"] in _asked(live)  # the page's list keeps every question
    assert click(live, question, "approve")["agent_waiting"] is False
    outside()
    late = other.relay_network(question, "No, leave it.", on=False)
    assert late["failure_code"] == "person_confirmation.question_not_issued", late
    assert agent.wait(question)["answered"]["choice"] == "approve" and _network(live)
    with closing(sqlite3.connect(live.operations.goals.store.decisions.path)) as con, con:
        con.execute("UPDATE decision SET request = json_remove(request, '$.vendor')")
    outside()
    assert agent.wait(question)["answered"]["choice"] == "approve"


@pytest.mark.proves("product_host.a_waiting_agent_reads_the_persons_answer")
@pytest.mark.parametrize("choice", ["approve", "decline"])
def test_a_first_use_goes_on_while_home_alone_asks_its_question(
    live: Any, tmp_path: Path, choice: str
) -> None:
    """With the Workbench open its one question stands on Home and the agent does not wait.
    Its review's own reading question stands behind it: a yes answers both, a no leaves it."""
    agent = Agent(live)
    _json(live, "/api/activity")  # the page's own read: the Workbench is open
    opened = _first_use(live, agent)
    assert set(opened) == set(_asked(live)) and len(opened) == 1
    for question in opened.values():
        first = question["way_on"]["en"]
        assert question["on_the_page"] is True and "vendor" not in question
        assert first.startswith("The Workbench is open") and "and go on" in first
        assert "decision wait" not in first
    size: dict[str, Any] = {"analyst_reads_bundles": 2, "analyst_reads_bytes": 100_000}
    size["bundle_directory"] = str(tmp_path)
    [sized] = agent.send(operation="ANALYST_READS", **size)["person_questions"]
    assert set(_asked(live)) == {"network.daily_updates"}
    question = opened["network.daily_updates"]
    assert click(live, question, choice)["status"] == "DECISION_ANSWERED"
    left = _asked(live)
    assert [row["decision_id"] for row in left.values()] == (
        [] if choice == "approve" else [sized["question_id"]]
    )


@pytest.mark.proves("product_host.a_waiting_agent_reads_the_persons_answer")
def test_an_agent_that_ended_its_turn_reads_the_kept_answer(live: Any) -> None:
    """With the Workbench closed nothing is held, and the click says no agent waits for it."""
    agent = Agent(live)
    live.web.application.page_seen = float("-inf")  # no page has asked for anything yet
    question = agent.ask_network()
    assert "on_the_page" not in question
    unheld = agent.wait(question)
    assert unheld["workbench_open"] is False and unheld["decisions"], unheld
    assert click(live, question, "decline")["agent_waiting"] is False
    kept = agent.wait(question)
    assert (kept["answered"]["choice"], kept["answered"]["road"]) == ("decline", "page")


class _Strategies:
    """The workspace's strategies as the question's owner reads them: what runs, and what each
    one's newest book would open with. A start takes over what its Task's terms let it."""

    def __init__(self) -> None:
        self.runs, self.earned = ("pair",), 0.12
        self.stopped: date | None = None
        self.starts: list[tuple[UUID, Any]] = []
        self.done = Event()

    def running(self) -> tuple[str, ...]:
        return self.runs

    def own_names(self) -> dict[str, str]:
        return {}

    def manifest(self) -> Any:
        return SimpleNamespace(decision_updates=())

    def packages(self) -> dict[str, Any]:
        return {}

    def opening(self, name: str, _opened: Any = None, *, asked: bool = False) -> Opening:
        if name in self.runs:
            raise ValueError("strategy_activation.already_active")
        return Opening(
            book_task_id=UUID(int=len(name)),
            package_hash=fixture_digest(name),
            universe="us-current-index-research",
            decides_on=date(2026, 9, 10),
            enters_on=date(2026, 9, 11),
            closes_after=date(2026, 9, 9),
            record="FIRST" if self.stopped is None else "GOES_ON",
            since=self.stopped or date(2026, 9, 9),
            behind=0 if self.stopped is None else 6,
            past=(
                "strategy_deploy.past_of_a_book",
                {"first": "2023-01-03", "last": "2026-09-09", "earned": f"{self.earned:+.1%}"},
            ),
        )

    def continues(self, _book: UUID) -> None:
        return None

    def started(self, _name: str, _approved_at: datetime) -> None:
        return None

    def activate(self, book: UUID, takeover: Any = None) -> dict[str, object]:
        try:
            self.starts.append((book, takeover(None)))
        except ValueError as error:
            self.starts.append((book, str(error)))
        self.done.set()
        raise ValueError("strategy_activation.refused")  # the dated update is another test's


@pytest.fixture
def strategies(live: Any) -> _Strategies:
    owner = _Strategies()
    live.operations.activations = owner
    return owner


def _deploy(agent: Agent, name: str = "file") -> dict[str, Any]:
    asked = agent.send(operation="STRATEGY_DEPLOY", strategy_name=name)
    assert asked["status"] == "PERSON_DECISION_REQUIRED", asked
    [question] = asked["person_questions"]
    return dict(question)


def _relay(agent: Agent, question: dict[str, Any], name: str = "file") -> dict[str, Any]:
    said = {"question": None, "words": "Yes, start it.", "question_id": question["question_id"]}
    return agent.send(said, operation="STRATEGY_DEPLOY", strategy_name=name)


@pytest.mark.proves("product_host.one_question_puts_a_strategy_to_work")
@pytest.mark.parametrize("road", ["page", "conversation"])
def test_one_yes_by_either_road_starts_what_its_question_says(
    live: Any, strategies: _Strategies, road: str
) -> None:
    """The question names what starts, what stops, the session and the schedule; the yes hands
    the start exactly that, once, and a second one starts nothing."""
    agent = Agent(live)
    question = _deploy(agent)
    for fact in ("file would run", "2026-09-10", "takes the place of pair", "+12.0%", "stays off"):
        assert fact in question["words"], question["words"]
    assert not strategies.starts and question["terms"]["behind"] == 0
    assert set(question["terms"]) == EARLIER_TERMS
    if road == "page":
        assert _asked(live)["strategy.deploy"]["detail"] == question["words"]
        assert click(live, question, "approve")["status"] == "DECISION_ANSWERED"
    else:
        assert "task_id" in _relay(agent, question)
    assert strategies.done.wait(30)
    [(book, taken)] = strategies.starts
    assert book == UUID(int=len("file"))
    assert (taken.replaced, taken.schedule) == (("pair",), None)
    assert (taken.relayed or {}).get("words") == (None if road == "page" else "Yes, start it.")
    again = click(live, question, "approve")
    assert again["failure_code"] == "door.decision_not_pending" and len(strategies.starts) == 1


@pytest.mark.proves("product_host.one_question_puts_a_strategy_to_work")
@pytest.mark.parametrize("road", ["page", "conversation"])
def test_a_yes_to_terms_that_moved_is_asked_again_in_one_question(
    live: Any, strategies: _Strategies, road: str
) -> None:
    """Something the question said changed before the yes: nothing starts, and the one question
    left open says what is true now."""
    agent = Agent(live)
    question = _deploy(agent)
    strategies.earned = -0.03
    late = click(live, question, "approve") if road == "page" else _relay(agent, question)
    assert late["failure_code"] == "strategy_deploy.terms_changed", late
    assert not strategies.starts
    [row] = [r for r in _json(live, "/api/decisions")["decisions"] if "question_code" in r]
    assert "-3.0%" in row["detail"] and "+12.0%" not in row["detail"]
    [kept] = live.operations.goals.store.decisions.asked(row["decision_id"])
    assert (kept.vendor, kept.session) == (agent.provenance.vendor, agent.provenance.session)
    taken = click(live, {"question_id": row["decision_id"]}, "approve")
    assert taken["status"] == "DECISION_ANSWERED", taken


@pytest.mark.proves("product_host.one_question_puts_a_strategy_to_work")
def test_a_yes_to_one_strategy_answers_no_question_about_another(
    live: Any, strategies: _Strategies
) -> None:
    """Two agents ask about two strategies. A click settles its own; an agent cannot send the
    person's yes to one as the start of the other, nor start anything with no yes at all."""
    first, second = Agent(live), Agent(live)
    question, other = _deploy(first), _deploy(second, "ridge")
    wrong = _relay(first, question, "ridge")
    assert wrong["failure_code"] == "person_confirmation.beyond_its_question", wrong
    assert click(live, other, "decline")["status"] == "DECISION_ANSWERED"
    [left] = [r for r in _json(live, "/api/decisions")["decisions"] if "question_code" in r]
    assert left["decision_id"] == question["question_id"] and not strategies.starts
    strategies.runs = ("file",)  # another yes put it to work: its question asks nothing more
    assert "strategy.deploy" not in _asked(live)
    refused = first.send(operation="STRATEGY_DEPLOY", strategy_name="file")
    assert refused["failure_code"] == "strategy_activation.already_active", refused


@pytest.mark.proves("product_host.one_question_puts_a_strategy_to_work")
def test_a_no_names_its_question_by_id_however_long_its_words(
    live: Any, strategies: _Strategies
) -> None:
    """A question carries its strategy's own name, longer than a relay may quote: the id is
    enough, and one question's id never answers another."""
    agent = Agent(live)
    question, other = _deploy(agent, "a-study-of-" + "x" * 90), agent.ask_network()
    assert len(question["words"]) > 600
    said = {"question": None, "words": "No, keep the old one."}
    said["question_id"] = question["question_id"]
    sent = {"operation": "DECISION_ANSWER", "decision_answer": "decline"}
    wrong = agent.send(said, **sent, decision_id=UUID(other["question_id"]))
    assert wrong["failure_code"] == "person_confirmation.beyond_its_question", wrong
    told = agent.send(said, **sent, decision_id=UUID(question["question_id"]))
    assert told["status"] == "DECISION_ANSWERED", told
    assert not strategies.starts and set(_asked(live)) == {other["code"]}


@pytest.mark.proves("product_host.one_question_puts_a_strategy_to_work")
def test_a_strategy_that_comes_back_says_it_goes_on_from_its_record(
    live: Any, strategies: _Strategies
) -> None:
    strategies.stopped = date(2026, 8, 31)
    question = _deploy(Agent(live))
    for words in (question["words"], question["words_zh"]):
        assert "2026-08-31" in words and " 6 " in words
    assert (question["terms"]["record"], question["terms"]["behind"]) == ("GOES_ON", 6)


@pytest.mark.proves("product_host.one_question_puts_a_strategy_to_work")
@pytest.mark.parametrize("road", ["page", "conversation"])
def test_where_two_run_the_answer_says_which_one_goes(
    live: Any, strategies: _Strategies, road: str
) -> None:
    """A workspace that already runs two keeps both until the person names the one that goes;
    a yes that names neither, one that does not run, or that an installed strategy runs beside
    them, starts nothing."""
    strategies.runs = ("pair", "ridge")
    agent = Agent(live)
    question = _deploy(agent)
    assert set(question["choices"]) == {"replace_pair", "replace_ridge", "NO"}
    said = {"question": None, "words": "Ridge goes.", "question_id": question["question_id"]}
    for wrong in ({}, {"strategy_replaced": "another"}, {"strategy_beside": True}):
        sent = {"operation": "STRATEGY_DEPLOY", "strategy_name": "file"} | wrong
        refused = agent.send(said, **sent)
        assert refused["failure_code"] == "person_confirmation.beyond_its_question", refused
    if road == "page":
        assert set(_asked(live)["strategy.deploy"]["next_requests"]) == {
            "replace_pair",
            "replace_ridge",
            "decline",
        }
        assert click(live, question, "replace_ridge")["status"] == "DECISION_ANSWERED"
    else:
        assert "task_id" in agent.send(
            said, operation="STRATEGY_DEPLOY", strategy_name="file", strategy_replaced="ridge"
        )
    assert strategies.done.wait(30)
    [(_book, taken)] = strategies.starts
    assert taken.replaced == ("ridge",)


@pytest.mark.proves("product_host.one_question_puts_a_strategy_to_work")
def test_terms_that_move_after_the_yes_start_nothing(strategies: _Strategies, live: Any) -> None:
    """The start reads the terms once more under the writer's gate, before any work."""
    terms = deploy_terms(live.operations, "file").document()
    agreed = {"terms": terms, "replaced": ["pair"], "relayed": None}
    agreed["approved_at"] = "2026-09-10T20:00:00+00:00"
    assert takeover(live.operations, agreed).replaced == ("pair",)
    strategies.runs = ()
    with pytest.raises(ValueError, match=r"strategy_deploy\.terms_changed"):
        takeover(live.operations, agreed)


@pytest.mark.proves("product_host.a_real_start_takes_the_old_strategys_place_or_changes_nothing")
def test_a_real_book_takes_the_old_strategys_place_in_the_open_host(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """In one Host: a start refused halfway leaves the workspace's file as it was; the next yes
    puts the book to work and closes the old strategy; one stop then ends what runs."""
    with activation_review_host(tmp_path / "workspace") as world:
        live, owner = world.live, world.activation
        installed, old = owner.packages, SimpleNamespace(package_hash=fixture_digest("old"))
        monkeypatch.setattr(owner, "packages", lambda: installed() | {"old": old})
        _, manifest = update_research_workspace_manifest(
            live.workspace,
            lambda now: now.with_bindings(decision_updates=(running_book("old", "old"),)),
            gate=owner.gate,
        )
        owner.hold(manifest)
        assert owner.running() == ("old",)
        agent = Agent(live)

        def yes(question: dict[str, Any]) -> dict[str, Any]:
            """Click on the question, and read the start's Task once it has ended."""
            before = {task.task_id for task in starts(live)}
            assert click(live, question, "approve")["status"] == "DECISION_ANSWERED"
            [task] = [task for task in starts(live) if task.task_id not in before]
            for _ in range(24):
                body = live.operations.status(task.task_id, wait_seconds=5.0)
                if body["lifecycle"] not in {"QUEUED", "RUNNING"}:
                    break
            return dict(body)

        with monkeypatch.context() as halfway:
            refusal = ValueError("strategy_activation.configuration_changed")
            halfway.setattr(owner.ledger, "publish_decision_checkpoint", Mock(side_effect=refusal))
            refused = yes(_deploy(agent, PACKAGE))
        assert refused["failure_code"] == "strategy_activation.configuration_changed", refused
        assert read_research_workspace_manifest(live.workspace) == manifest

        opened = Mock(wraps=owner.ledger.load_execution)
        ready = Mock(wraps=owner.updating)
        automation = live.operations.automation
        soon = Mock(wraps=automation.follow_soon)  # the yes that waited for a strategy to run
        with monkeypatch.context() as counted:
            question = _deploy(agent, PACKAGE)
            counted.setattr(owner.ledger, "load_execution", opened)
            counted.setattr(owner, "updating", ready)
            counted.setattr(automation, "follow_soon", soon)
            done = yes(question)
        assert done["activation_result"]["status"] == "ACTIVATED"
        soon.assert_called_once_with()
        # Each is read again on the click, then once under the gate; the promise its history gives
        # is sealed from the book once it runs.
        assert (opened.call_count, ready.call_count) == (3, 2)
        rows = {v.strategy_package_id: v for v in owner.manifest().decision_updates or ()}
        assert owner.running() == (PACKAGE,) and set(rows) == {"old", PACKAGE}
        taken = rows[PACKAGE].takeover
        assert taken is not None and taken.replaced == ("old",)
        assert rows["old"].closes_after == taken.closes_after

        stopped = _json(live, "/api/strategy/deactivate", method="POST", payload={})
        assert stopped["stopped"] == [PACKAGE] and stopped["detail"], stopped
        assert owner.running() == () and owner.manifest().decision_updates == (rows["old"],)


@pytest.fixture
def swapped(tmp_path: Path) -> Iterator[tuple[ActivationReviewHost, str]]:
    """A Host on a workspace where another strategy, with its own sealed record, runs daily."""
    with activation_review_host(tmp_path / "workspace") as world:
        old = build_numerical().checkpoint
        world.packages.append(old.package)
        ledger = world.live.application.ledger
        ledger.publish_decision_checkpoint(old)
        name = old.package.strategy_id
        _bind(world, _row(name, old))
        yield world, name


def _row(name: str, checkpoint: Any, **changes: Any) -> Any:
    return ResearchWorkspaceDecisionUpdate(
        strategy_package_id=name,
        strategy_package_hash=checkpoint.package.package_hash,
        checkpoint_hash=checkpoint.content_hash,
        **changes,
    )


def _bind(world: ActivationReviewHost, *rows: Any) -> None:
    owner = world.activation
    _, manifest = update_research_workspace_manifest(
        world.live.workspace,
        lambda now: now.with_bindings(decision_updates=rows),
        gate=owner.gate,
    )
    owner.hold(manifest)


@pytest.mark.proves("product_host.a_swap_cut_anywhere_ends_by_itself_with_one_running")
def test_a_swap_cut_at_any_step_goes_on_in_its_task_and_the_next_daily_runs_one(
    swapped: tuple[ActivationReviewHost, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The Host stops at each step of one swap in turn and starts again. The old strategy runs
    until the one write and the new one from it; the same Task ends the swap, the schedule has
    moved, and the next day asks for the new one and for what the old one still owes."""
    world, old = swapped
    workspace, automation = world.live.workspace, world.live.operations.automation
    assert automation.answer_read(60)  # the start's own look is behind it
    # No cycle is due while the swap is cut; the next day's are run below, one after another.
    monkeypatch.setattr(type(automation.wake), "set_next_due", lambda _wake, _due: None)
    automation.installed = (old,)
    automation.configure(enabled=True, package_ids=(old,), chosen_by="HUMAN")
    question = _deploy(Agent(world.live), PACKAGE)
    assert set(question["terms"]) == EARLIER_TERMS  # an earlier release's yes goes on the same way
    steps = [
        (PortfolioLedgerStore, "publish_decision_checkpoint", old),
        (strategy_activation, "update_research_workspace_manifest", old),
        (PortfolioOperationsInstalls, "_hold_activation", PACKAGE),
        (StrategyActivationCommand, "_store", PACKAGE),
    ]
    for number, (owner, step, runs) in enumerate(steps):
        with monkeypatch.context() as cut:
            reached = _cut(cut, owner, step)
            if number == 0:
                click(world.live, question, "approve")
            else:
                world.again()
            assert reached.wait(60), step
            world.live.stop()
        assert _running(workspace) == [runs], step
    live, asked = world.again(), []
    for _ in range(24):
        [task] = starts(live)
        body = live.operations.status(task.task_id, wait_seconds=5.0)
        if body["lifecycle"] not in {"QUEUED", "RUNNING"}:
            break
    answer = body["activation_result"]
    assert (answer["strategy_package_id"], answer["replaced"]) == (PACKAGE, [old]), body
    assert _running(workspace) == [PACKAGE]

    automation = live.operations.automation
    assert automation.settings().package_ids == (PACKAGE,)

    def daily(request: Any) -> dict[str, Any]:
        asked.append((request.operation, request.strategy_package_id))
        return {"status": "OBSERVATIONS_PENDING", "task_id": None}

    automation.execute = daily
    evening = automation.clock() + timedelta(days=1, hours=8)
    automation.clock = lambda: evening
    for _ in range(3):
        automation._cycle()
    assert asked == [("RESEARCH_UPDATE_PLAN", name) for name in (PACKAGE, old)]


@pytest.mark.proves("product_host.a_swap_during_a_cycle_waits_for_nothing_it_holds")
def test_a_swap_lets_the_writer_go_before_it_waits_for_a_running_cycle(
    swapped: tuple[ActivationReviewHost, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A cycle runs a day under the schedule's lock and waits for the writer the start holds. The
    start lets the writer go first and then moves the schedule, so both end."""
    world, old = swapped
    live, owner = world.live, world.activation
    automation = live.operations.automation
    assert automation.answer_read(60)  # the start's own look is behind it
    monkeypatch.setattr(type(automation.wake), "set_next_due", lambda _wake, _due: None)
    automation.installed = (old,)
    automation.configure(enabled=True, package_ids=(old,), chosen_by="HUMAN")
    written, waits, ran = Event(), Event(), []
    evening, hold = automation.clock() + timedelta(days=1, hours=8), owner.hold

    def held(manifest: Any) -> None:
        """The start has written its row, and still holds the writer."""
        written.set()
        assert waits.wait(60)
        hold(manifest)

    def daily(request: Any) -> dict[str, Any]:
        if request.operation != "RESEARCH_UPDATE_RUN":
            return {"status": "PLANNED", "update_plan_hash": fixture_digest("the day")}
        waits.set()
        with owner.gate.try_hold(timeout_seconds=10):
            ran.append(automation.settings().package_ids)
        return {"status": "OBSERVATIONS_PENDING", "task_id": None}

    monkeypatch.setattr(owner, "hold", held)
    monkeypatch.setattr(automation, "execute", daily)
    question = _deploy(Agent(live), PACKAGE)
    with ThreadPoolExecutor(1) as pool:
        click(live, question, "approve")
        assert written.wait(60)
        monkeypatch.setattr(automation, "clock", lambda: evening)
        pool.submit(automation._cycle).result(60)
    [task] = starts(live)
    for _ in range(24):
        body = live.operations.status(task.task_id, wait_seconds=5.0)
        if body["lifecycle"] not in {"QUEUED", "RUNNING"}:
            break
    assert body["activation_result"]["replaced"] == [old], body
    assert ran == [(old,)] and automation.settings().package_ids == (PACKAGE,)


@pytest.fixture
def daily(live: Any, monkeypatch: pytest.MonkeyPatch) -> _Daily:
    """A first use to open in a Host where a strategy of the person's runs, its schedule never
    set."""
    case = _Daily(live, "the-book", monkeypatch)
    case.starts()
    return case


class _Daily:
    """The person's first use and their daily update, read as the page reads it. A day the
    schedule would run is answered as one that waits, so nothing is computed."""

    def __init__(self, live: Any, name: str, patch: pytest.MonkeyPatch) -> None:
        self.live, self.name, self.patch = live, name, patch
        self.goals, self.schedule = live.operations.goals, live.operations.automation
        self.schedule.installed = (name,)
        self.schedule.execute = lambda _request: {"status": "OBSERVATIONS_PENDING", "task_id": None}

    def starts(self) -> None:
        """The person's strategy starts to run forward: what its activation hands the schedule."""
        self.schedule.manifest = self.schedule.manifest.with_bindings(
            decision_updates=(running_book(self.name, "first"),)
        )
        self.schedule.follow_soon()

    def starts_a_file(self) -> None:
        """The first use starts one strategy file, which nothing installed: what it leaves."""
        row = running_book(self.name, "the file").model_copy(update={"runs": "STRATEGY_FILE"})
        self.schedule.manifest = self.schedule.manifest.with_bindings(decision_updates=(row,))
        self.schedule.follow_soon()

    def asks(self, road: str) -> _Opening:
        """The first use's opening, which asks the one question."""
        self.opening = _Opening(self.live, road)
        self.goal = self.goals.first_use().goal_id
        return self.opening

    def ends(self, how: str = "given-up") -> dict[str, Any]:
        """The first use is reported or given up, and what its agent is told."""
        request: dict[str, Any] = {"operation": "GOAL_ABANDON", "change_reason": "Done."}
        if how == "reported":
            open_still = {"criterion_id": "book", "answer": "NOT_ASSESSED", "note": "Closed."}
            told = {"outcome": "NOT_ACHIEVED", "summary": "Closed.", "criteria": [open_still]}
            # Its review is published: what that takes is the review's own cases'.
            self.patch.setattr(FirstUseJourney, "hold", lambda *_: None)
            request = {"operation": "GOAL_SUBMIT", "goal_submission": told}
        answer = self.opening.agent.send(goal_id=self.goal, **request)
        assert "failure_code" not in answer and answer["state"] != "OPEN", answer
        return answer

    def passes(self) -> None:
        """The first use's hours pass with no request from anyone: the time its wake is set to."""
        assert self.schedule.answer_read(60)
        left = self.schedule.wake.seconds_until_due(self.schedule.clock())
        assert 0 < left <= FIRST_USE_HOURS * 3600
        later = self.goals.clock() + timedelta(hours=FIRST_USE_HOURS)
        self.patch.setattr(self.goals, "clock", lambda: later)
        self.schedule.follow_soon()

    def turned(self, on: bool) -> None:
        """The person's own switch on the page."""
        names = [self.name] if on else []
        payload = {"automation_enabled": on, "automation_package_ids": names}
        _json(self.live, "/api/research-update/automation", method="POST", payload=payload)

    def network(self, on: bool) -> None:
        """The person's own network switch, which is also how an agent carries their stop."""
        payload = {"network_enabled": on}
        _json(self.live, "/api/workspace/network", method="POST", payload=payload)

    def aged(self) -> None:
        """Every setting so far was recorded before anything the person has said."""
        for record in (self.schedule.index.root / "index/research-update-automation").iterdir():
            os.utime(record, (0, 0))

    @property
    def runs(self) -> list[str]:
        """The strategies the daily update runs once the schedule has read the person's answer,
        by what the page reads; none while it is off."""
        assert self.schedule.answer_read(60)
        body = _json(self.live, "/api/research-update/automation")
        on = body["status"] == "ENABLED_SERVICE_LIFETIME"
        assert on or body["status"] == "DISABLED", body
        assert (body["next_due_at"] is not None) is on, body
        return list(body["settings"]["package_ids"]) if on else []


@pytest.mark.proves("product_host.a_first_uses_yes_turns_the_daily_update_on")
@pytest.mark.parametrize(
    ("road", "ends"),
    [
        ("page", "reported"),
        ("codex", "reported"),
        ("page", "given-up"),
        ("codex", "its-hours-pass"),
    ],
)
def test_a_first_uses_yes_turns_the_daily_update_on_at_its_end(
    daily: _Daily, road: str, ends: str
) -> None:
    """The person said yes to be kept up to date: once their first use is over, and never while
    it is still at work, the schedule runs their strategy, under that yes as they gave it."""
    opening = daily.asks(road)
    opening.yes(daily.patch)
    assert daily.runs == []
    if ends == "its-hours-pass":
        daily.passes()
    else:
        told = daily.ends(ends)["daily_update"]
        assert moment_text(daily.schedule.readback()["next_due_at"]) in told
    assert daily.runs == [daily.name]
    [asked] = daily.goals.store.decisions.asked(opening.question["question_id"])
    settings = daily.schedule.settings()
    given = settings.approval
    assert given.recorded_at == datetime.fromisoformat(asked.request["answered_at"])
    # The question never said what a day's rule may settle: its first day's report does.
    assert "schedule_decides" in daily.schedule._owed(daily.name, settings)
    if road == "page":
        # They pressed it: the question alone is kept, and no agent carried their words.
        assert given.relayed == {"question": opening.question["words"]}
        return
    assert given.relayed == {
        "question": opening.question["words"],
        "words": asked.said,
        "relayed_at": asked.request["answered_at"],
        "agent_vendor": "codex",
        "agent_session": opening.agent.provenance.session,
    }


@pytest.mark.proves("product_host.a_first_uses_yes_turns_the_daily_update_on")
@pytest.mark.parametrize(
    "case", ["a-no", "an-earlier-releases-question", "unanswered", "a-yes-recorded-in-part"]
)
def test_only_a_whole_yes_to_the_daily_update_turns_it_on(daily: _Daily, case: str) -> None:
    """A no, a question still open, the question of 0.2.16, whose yes promised the network alone,
    and a yes whose network was never recorded turn nothing on, and nothing is said of it."""
    opening = daily.asks("codex" if case == "a-yes-recorded-in-part" else "page")
    if case == "an-earlier-releases-question":
        _issued_earlier(daily.live, opening.question)
    if case == "a-yes-recorded-in-part":
        opening.yes(daily.patch, crash_after=2)
    elif case != "unanswered":
        choice = "decline" if case == "a-no" else "approve"
        assert click(daily.live, opening.question, choice)["status"] == "DECISION_ANSWERED"
    assert "daily_update" not in daily.ends()
    assert daily.runs == []


@pytest.mark.proves("product_host.a_first_uses_yes_turns_the_daily_update_on")
def test_a_daily_update_turned_off_after_the_yes_was_taken_stays_off(daily: _Daily) -> None:
    """The yes is taken once: the time their switch was recorded is not what holds it off."""
    daily.asks("page").yes(daily.patch)
    daily.ends()
    assert daily.runs == [daily.name]
    daily.turned(False)
    daily.aged()
    daily.schedule.follow_soon()
    assert daily.runs == []


@pytest.mark.proves("product_host.a_first_uses_yes_turns_the_daily_update_on")
@pytest.mark.parametrize("on", [True, False], ids=["on", "off"])
def test_what_the_person_set_during_the_first_use_stays_as_they_set_it(
    daily: _Daily, on: bool
) -> None:
    """Their own switch is newer than their answer at the start, so the end changes nothing."""
    daily.asks("codex").yes(daily.patch)
    daily.turned(True)
    if not on:
        daily.turned(False)
    settings = daily.schedule.settings()
    daily.ends()
    assert daily.runs == ([daily.name] if on else [])
    assert daily.schedule.settings() == settings


@pytest.mark.proves("product_host.a_first_uses_yes_turns_the_daily_update_on")
def test_a_capital_the_person_declared_is_no_choice_of_the_schedule(daily: _Daily) -> None:
    """A capital set during the first use is kept, and the yes still turns the update on."""
    daily.asks("page").yes(daily.patch)
    daily.schedule.set_capital(daily.name, 250_000.0)
    daily.ends()
    assert daily.runs == [daily.name]
    assert daily.schedule.settings().capital_usd_by_package == {daily.name: 250_000.0}


@pytest.mark.proves("product_host.a_first_uses_yes_turns_the_daily_update_on")
def test_a_yes_waits_for_a_strategy_that_runs(live: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """A first use that ends before its strategy runs turns nothing on; the yes stands, and the
    strategy the person starts later is kept up to date."""
    daily = _Daily(live, "the-book", monkeypatch)
    daily.asks("page").yes(monkeypatch)
    assert "daily_update" not in daily.ends()
    assert daily.runs == []
    daily.starts()
    assert daily.runs == [daily.name]


@pytest.mark.proves("product_host.a_first_uses_yes_turns_the_daily_update_on")
def test_a_file_the_first_use_started_waits_for_its_end_too(
    live: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A strategy file started under the yes is run by nobody but the first use while that is
    still at work; the same yes keeps it up to date from its end, until they stop."""
    daily = _Daily(live, "strongest-twenty", monkeypatch)
    daily.asks("codex").yes(monkeypatch)
    daily.starts_a_file()
    assert daily.runs == []
    assert "daily_update" in daily.ends()
    assert daily.runs == [daily.name]
    daily.network(False)
    assert daily.runs == []


@pytest.mark.proves("product_host.a_first_uses_yes_turns_the_daily_update_on")
@pytest.mark.parametrize("left", ["held-update", "dated-update", "review-road"])
def test_a_first_use_is_over_once_nothing_it_started_still_runs(daily: _Daily, left: str) -> None:
    """Its dated update, held or on its way, and its review end before the schedule begins, so
    no strategy has two updates at once."""
    daily.asks("page").yes(daily.patch)
    with daily.patch.context() as running:
        if left == "held-update":
            due = daily.schedule.clock() + timedelta(days=2)
            daily.schedule.hold(due, lambda: None, daily.goal)
            daily.passes()
        elif left == "dated-update":
            registry = type(daily.live.session.task_control_registry)
            running.setattr(registry, "pending_task_for_kind", lambda _registry, _kind: object())
            daily.ends()
        else:
            roads, walks = daily.live.operations.roads, SimpleNamespace(ended=None)
            daily.goals.store.attribute(daily.goal, {"review_road": "the-review"})
            running.setattr(roads, "cancel_when_free", lambda _road: None)  # a walk still holds it
            running.setattr(roads.ledger, "read", lambda _road: walks)
            daily.ends()
        assert daily.runs == []
    if left == "held-update":
        daily.schedule.hold(None, None, daily.goal)
    daily.schedule.command_completed()  # the Host's worker is idle
    assert daily.runs == [daily.name]


@pytest.mark.proves("product_host.a_first_uses_yes_turns_the_daily_update_on")
def test_a_host_stopped_at_the_end_turns_the_daily_update_on_when_it_starts_again(
    swapped: tuple[ActivationReviewHost, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first use is over and the Host stops before the schedule is set: the next Host comes
    to the same end, with no request from anyone."""
    world, _old = swapped
    monkeypatch.delenv(NETWORK_SWITCH, raising=False)
    schedule = research_update_automation.ResearchUpdateAutomation
    monkeypatch.setattr(  # the strategy whose book this Host serves is ready to be updated
        research_update_automation,
        "ResearchUpdateAutomation",
        lambda **given: schedule(**{**given, "installed_package_ids": (PACKAGE,)}),
    )
    _bind(world, running_book(PACKAGE, "first"))
    daily = _Daily(world.live, PACKAGE, monkeypatch)
    daily.asks("page").yes(monkeypatch)
    with monkeypatch.context() as cut:
        cut.setattr(daily.schedule.index, "commit", Mock(side_effect=ValueError("host.closing")))
        assert "daily_update" not in daily.ends()  # a refusal never fails the first use's end
        assert daily.runs == []
        world.live.stop()
    assert _Daily(world.again(), PACKAGE, monkeypatch).runs == [PACKAGE]


@pytest.mark.proves("product_host.a_first_uses_yes_turns_the_daily_update_on")
def test_a_first_use_taken_up_again_turns_it_on_only_at_its_own_end(
    live: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A first use whose hours passed before its strategy ran is taken up in a new session, which
    asks nothing the person has answered: the update waits for that one's end, then runs by the
    same yes."""
    daily = _Daily(live, "the-book", monkeypatch)
    first = daily.asks("codex")
    first.yes(daily.patch)
    daily.passes()
    assert daily.runs == []
    first.agent = Agent(live)
    assert first.again() == {}
    ended, daily.goal = daily.goal, daily.goals.first_use().goal_id
    assert daily.goal != ended
    daily.starts()
    assert daily.runs == []
    daily.ends()
    assert daily.runs == [daily.name]
    assert daily.schedule.settings().approval.relayed["question"] == first.question["words"]


@pytest.mark.proves("product_host.a_first_uses_yes_turns_the_daily_update_on")
@pytest.mark.parametrize("road", ["settings", "words"])
def test_the_persons_stop_turns_the_daily_update_off_for_good(daily: _Daily, road: str) -> None:
    """The question says until you say stop, and a stop is the network off. Another yes to the
    network while it is on is no stop, and the network on again is no new yes."""
    daily.asks("page").yes(daily.patch)
    daily.ends()
    daily.network(True)
    assert daily.runs == [daily.name]
    if road == "settings":
        daily.network(False)
    else:
        assert "failure_code" not in _stops(daily.live, words="关闭 AlphaLattice 的网络。")
    assert daily.runs == []
    daily.network(True)
    assert daily.runs == []


@pytest.mark.proves("product_host.a_first_uses_yes_turns_the_daily_update_on")
@pytest.mark.parametrize("names_them", [True, False], ids=["this-release", "the-one-before"])
def test_a_yes_to_the_indexs_own_changes_ends_with_the_daily_update(
    daily: _Daily, names_them: bool
) -> None:
    """The first use's yes covers them where its question said so, else the person's later yes
    does; their stop to the daily update ends either."""
    opening = daily.asks("page")
    if not names_them:
        [before] = [
            words
            for words in DAILY_NETWORK_ASKS - INDEX_CHANGE_ASKS
            if asks_who_reads({"words": words})
        ]
        _issued_earlier(daily.live, opening.question, before)
    opening.yes(daily.patch)
    daily.ends()
    assert daily.runs == [daily.name]
    assert (daily.schedule.index_yes() is not None) == names_them
    daily.schedule.take_index_changes(None)
    assert daily.schedule.index_yes() is not None
    daily.network(False)
    assert daily.runs == [] and daily.schedule.index_yes() is None


@pytest.mark.proves("product_host.a_first_uses_yes_turns_the_daily_update_on")
def test_a_yes_given_after_a_stop_turns_the_daily_update_on_again(daily: _Daily) -> None:
    """A second first use asks again after the stop, and its yes is newer than what it ended."""
    daily.asks("page").yes(daily.patch)
    daily.passes()
    assert daily.runs == [daily.name]
    daily.network(False)
    assert daily.runs == []
    daily.aged()
    second = daily.asks("page")
    second.yes(daily.patch)
    assert daily.runs == []
    daily.ends()
    assert daily.runs == [daily.name]
    [asked] = daily.goals.store.decisions.asked(second.question["question_id"])
    given = daily.schedule.settings().approval.recorded_at
    assert given == datetime.fromisoformat(asked.request["answered_at"])


@pytest.mark.proves("product_host.a_first_uses_yes_turns_the_daily_update_on")
def test_the_persons_stop_never_waits_for_a_day_the_schedule_is_running(daily: _Daily) -> None:
    """A day records in the goals' store under the schedule's lock, and the network is set under
    the store's lock: the one that sets it only wakes the schedule, so both end."""
    daily.asks("page").yes(daily.patch)
    daily.ends()
    assert daily.runs == [daily.name]
    running, told = Event(), Event()

    def day(request: Any) -> dict[str, Any]:
        if request.operation != "RESEARCH_UPDATE_RUN":
            return {"status": "PLANNED", "update_plan_hash": fixture_digest("the day")}
        running.set()
        assert told.wait(60)
        daily.goals.store.attribute(daily.goal, {"the_day": "recorded"})
        return {"status": "OBSERVATIONS_PENDING", "task_id": None}

    daily.schedule.execute = day
    daily.turned(False)
    daily.turned(True)
    assert running.wait(60)
    daily.network(False)
    told.set()
    assert daily.runs == [daily.name]  # the switch they pressed since is its own yes
    assert {"the_day": "recorded"} in daily.goals.store.attributed(daily.goal)


def _cut(patch: pytest.MonkeyPatch, owner: Any, step: str) -> Event:
    """Hold a start before `step` until its Host stops, and say when it got there."""
    reached = Event()

    def held(*_args: Any, **_named: Any) -> None:
        reached.set()
        wait_until(lambda _: stop_requested(), timeout=60, what=f"the Host's stop at {step}")
        checkpoint()

    patch.setattr(owner, step, held)
    return reached


def _running(workspace: Path) -> list[str]:
    """The strategies that decide the next session, by the manifest as it stands on disk."""
    rows = read_research_workspace_manifest(workspace).decision_updates or ()
    return [row.strategy_package_id for row in rows if row.closes_after is None]


@pytest.mark.proves("product_host.a_new_record_waits_for_the_old_one_to_settle")
def test_a_newer_book_waits_until_its_strategys_old_record_has_settled(
    swapped: tuple[ActivationReviewHost, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A strategy that gave its place away keeps its row while it settles: its newer book is not
    asked about until nothing is left, and the refusal names the update that settles it."""
    world, old = swapped
    live, owner = world.live, world.activation
    earlier = daily_inputs(world).checkpoint
    earlier = PortfolioDecisionCheckpoint.create(
        **{k: getattr(earlier, k) for k in type(earlier).model_fields if k != "content_hash"}
        | {"book_task_id": uuid4()}
    )
    live.application.ledger.publish_decision_checkpoint(earlier)
    kept = owner.manifest().decision_updates or ()
    _bind(world, *kept, _row(PACKAGE, earlier, closes_after=earlier.epoch_start))
    before = owner.manifest()
    refused = Agent(live).send(operation="STRATEGY_DEPLOY", strategy_name=PACKAGE)
    assert refused["failure_code"] == f"strategy_activation.still_settling:{PACKAGE}", refused
    assert refused["next_requests"]["update"]["strategy_package_id"] == PACKAGE
    with pytest.raises(ValueError, match=r"strategy_activation\.(still_settling|another_runs)"):
        owner.activate(world.task_id)
    assert owner.manifest() == before and owner.running() == (old,)
    monkeypatch.setattr(live.operations.updates, "owes", lambda _name: False)  # it has settled
    assert _deploy(Agent(live), PACKAGE)["terms"]["record"] == "BEGINS_AGAIN"


@pytest.mark.proves("product_host.a_stops_reason_is_told_in_whose_words_it_is")
@pytest.mark.parametrize(
    ("said", "by"),
    [
        ("Stop it, too much  Turnover!", "PERSON"),
        ("\u505c\u6389\u5427\uff0c\u592a\u9891\u7e41", "AGENT"),
        (None, "PERSON"),
    ],
)
def test_a_reason_is_the_persons_only_where_it_stands_in_what_they_said(
    said: str | None, by: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An agent relays the stop with a reason: one the person said is theirs and any other its own
    account. With no words relayed the person typed it."""
    manifest = SimpleNamespace(with_bindings=lambda **_: manifest, manifest_hash="after")
    row = SimpleNamespace(strategy_package_id="one", closes_after=None)
    manifest.decision_updates = [row]
    for name, stands in {
        "_bound": lambda *_: True,
        "_without": lambda *_: {},
        "update_research_workspace_manifest": lambda *_, **__: (manifest, manifest),
    }.items():
        monkeypatch.setattr(strategy_activation, name, stands)
    host: Any = SimpleNamespace(
        gate=SimpleNamespace(hold=nullcontext),
        manifest=lambda: manifest,
        between_updates=lambda _: None,
        hold=lambda _: None,
        running=lambda: ("another",),
        workspace=None,
    )
    stopped = strategy_activation.StrategyActivation.deactivate(
        host, "one", reason="Too much turnover.", said=said
    )
    assert (stopped["stop_reason"], stopped["stop_reason_by"]) == ("Too much turnover.", by)
