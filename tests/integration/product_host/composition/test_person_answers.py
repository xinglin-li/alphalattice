"""The person's answer to a question an agent asked: their click on the page, or their words
relayed. The first one stands."""

from __future__ import annotations

import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import Barrier, Event
from typing import Any
from uuid import UUID, uuid4

import pytest

from alphalattice.control.product_host.composition import portfolio_operations_dispatch
from alphalattice.control.product_host.composition.committee import committee_daily
from alphalattice.control.product_host.composition.person_answers import unanswered
from alphalattice.control.workspace_runtime.network_access import NETWORK_SWITCH
from alphalattice.evidence.alternative_evidence.sources.admission import (
    DEFAULT_SOURCE_CONSENT,
    EvidenceSourceConsent,
    evidence_source_consent,
    record_evidence_source_consent,
)
from alphalattice.interface.local_application import web
from alphalattice.interface.local_application.cli_contract import (
    REQUEST_PROVENANCE,
    RequestProvenance,
)
from alphalattice.interface.local_application.goals import SETTING_QUESTIONS, decision_hash
from alphalattice.interface.local_application.portfolio_research import (
    PortfolioResearchOperationRequest as Request,
)
from alphalattice.interface.local_application.questions import PersonConfirmation
from alphalattice.kernel.door import question_key
from tests.portfolio_strategy_lab.host_requests import _json, _request

TEST_SOURCE = "src/alphalattice/control/product_host/composition/person_answers.py"


@pytest.fixture(autouse=True)
def _the_workspaces_own_setting(monkeypatch: pytest.MonkeyPatch) -> None:
    """The workspace's setting decides, not the test run's offline switch; nothing here fetches.
    A page that was read stays open, however long a busy machine takes to the next step."""
    monkeypatch.delenv(NETWORK_SWITCH, raising=False)
    monkeypatch.setattr(web, "PAGE_QUIET_SECONDS", float("inf"))


class Agent:
    """One agent session with its own open goal, as its CLI reaches the Host."""

    def __init__(self, live: Any, vendor: str = "claude-code", session: str = "") -> None:
        self.live = live
        self.provenance = RequestProvenance(vendor=vendor, session=session or str(uuid4()))
        self.goal = live.operations._open_session_goal("EXPERIENCE_RECALL", self.provenance)

    def send(self, said: dict[str, Any] | None = None, **request: Any) -> dict[str, Any]:
        """Send one request, with the person's words when `said` relays them."""
        if said is not None:
            request["person_confirmation"] = PersonConfirmation(
                decision_hash=decision_hash(request), **said
            )
        token = REQUEST_PROVENANCE.set(self.provenance)
        try:
            answer = self.live.operations.execute(Request(**request), caller="EXTERNAL_AUTOMATION")
        finally:
            REQUEST_PROVENANCE.reset(token)
        return dict(answer)

    def ask_network(self) -> dict[str, Any]:
        """The network question this session's refused request put to the person."""
        refused = self.send(operation="NETWORK_ACCESS_SET", network_enabled=True)
        [question] = refused["person_questions"]
        assert question["code"] == "network.workspace_access"
        return dict(question)

    def wait(self, question: dict[str, Any], seconds: float = 20) -> dict[str, Any]:
        """One held read of its question's answer, as `decision wait` repeats it."""
        asked = UUID(question["question_id"])
        return self.send(operation="PENDING_DECISIONS", decision_id=asked, wait_seconds=seconds)

    def relay_network(self, question: dict[str, Any], words: str, on: bool) -> dict[str, Any]:
        """Relay the person's words as that question's answer."""
        return self.send(
            {"question": None, "words": words, "question_id": question["question_id"]},
            operation="NETWORK_ACCESS_SET",
            network_enabled=on,
        )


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


def _click(live: Any, question: dict[str, Any], choice: str) -> dict[str, Any]:
    """The person's click on one choice of an asked question, as the page sends it."""
    payload = {"decision_id": question["question_id"], "decision_answer": choice}
    return dict(_json(live, "/api/decisions/answer", method="POST", payload=payload))


def _first_use(live: Any, agent: Agent) -> dict[str, dict[str, Any]]:
    """The questions a first use puts to the person at its start, by their code."""
    criterion = {"criterion_id": "book", "text": "A reviewed book stands for the person."}
    declaration = {"title": "First use", "objective": "Build me a reviewed book."}
    declaration |= {"kind": "FIRST_USE", "criteria": [criterion]}
    opened = agent.send(operation="GOAL_OPEN", goal_declaration=declaration)
    return {q["code"]: dict(q) for q in opened["person_questions"]}


def _asked(live: Any) -> dict[str, dict[str, Any]]:
    """The questions the page shows as waiting for the person, by their code."""
    rows = _json(live, "/api/decisions")["decisions"]
    return {row["question_code"]: row for row in rows if row["kind"] == "PERSON_QUESTION"}


def _recorded(live: Any, agent: Agent) -> list[dict[str, Any]]:
    entries = live.operations.goals.store.attributed(agent.goal.goal_id)
    return [entry["answered"] for entry in entries if "answered" in entry]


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
    answered = _click(live, questions[0], choice)
    assert answered["status"] == "DECISION_ANSWERED", answered
    assert _network(live) is on and not _asked(live)
    for agent, question in zip((first, second), questions, strict=True):
        [kept] = _recorded(live, agent)
        assert (kept["choice"], kept["road"]) == (choice, "page")
        late = agent.relay_network(question, "Yes, go ahead.", on=True)
        assert late["failure_code"] == "person_confirmation.question_answered"
        assert "in the Workbench" in late["detail"]
    assert _network(live) is on
    seen = _json(live, "/api/activity")["items"]
    states = [q for item in seen for q in item.get("person_questions", ())]
    assert [(q["code"], q["road"]) for q in states if q["state"] == "ANSWERED"] == [
        ("network.workspace_access", "page")
    ]
    again = _click(live, questions[1], "approve")  # a page still showing the question
    assert again["failure_code"] == "door.decision_not_pending"
    assert "That answer stands" in again["detail"] and _network(live) is on


@pytest.mark.proves("product_host.a_persons_click_answers_the_asked_question")
@pytest.mark.parametrize("road", ["page", "conversation"])
def test_a_no_stands_until_the_person_acts_on_the_network_again(live: Any, road: str) -> None:
    """A no by either road is kept, and no later goal asks again until they set it themselves."""
    agent = Agent(live)
    question = agent.ask_network()
    if road == "page":
        _click(live, question, "decline")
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
    late = _click(live, question, "decline")
    assert late["failure_code"] == "door.decision_not_pending"
    assert "in the conversation" in late["detail"] and _network(live)
    # An earlier version kept an answer without its road or time: it is still refused by name.
    with closing(sqlite3.connect(live.operations.goals.store.decisions.path)) as con, con:
        con.execute(
            "UPDATE decision SET request = json_remove(request, '$.road', '$.answered_at') "
            "WHERE id = ?",
            (question["question_id"],),
        )
    assert _click(live, question, "decline")["failure_code"] == "door.decision_not_pending"
    assert agent.wait(question)["failure_code"] == "door.decision_not_pending"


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

    def click() -> dict[str, Any]:
        together.wait(10)
        return _click(live, question, "decline")

    def relay() -> dict[str, Any]:
        together.wait(10)
        return agent.relay_network(question, "Yes, go ahead.", on=True)

    with ThreadPoolExecutor(2) as pool:
        clicked, relayed = (each.result(30) for each in [pool.submit(click), pool.submit(relay)])
    first_no = clicked.get("status") == "DECISION_ANSWERED"
    assert first_no is ("failure_code" in relayed), (clicked, relayed)
    assert _network(live) is not first_no


@pytest.mark.proves("product_host.a_persons_click_answers_the_asked_question")
@pytest.mark.parametrize("choice", ["approve", "decline"])
def test_a_first_use_asks_none_of_its_questions_again_after_the_clicks(
    live: Any, choice: str
) -> None:
    """The daily network's one yes also writes the SEC budget it names, and its no writes neither;
    with all three answered, the first use opened again in another session asks nothing."""
    criterion = {"criterion_id": "book", "text": "A reviewed book stands for the person."}
    declaration = {"title": "First use", "objective": "Build me a reviewed book."}
    declaration |= {"kind": "FIRST_USE", "criteria": [criterion]}
    opened = Agent(live).send(operation="GOAL_OPEN", goal_declaration=declaration)
    question = next(q for q in opened["person_questions"] if q["code"] == "network.daily_updates")
    assert "on_the_page" not in question  # its work goes on under the delegation, unasked
    before = evidence_source_consent(live.workspace)
    assert _click(live, question, choice)["status"] == "DECISION_ANSWERED"
    consent = evidence_source_consent(live.workspace)
    assert _network(live) is (choice == "approve")
    assert (consent.actor, consent == before) == (
        ("HUMAN", False) if choice == "approve" else (before.actor, True)
    )
    again = Agent(live).send(operation="GOAL_OPEN", goal_declaration=declaration)
    assert again["goal_id"] == opened["goal_id"], again
    left = {q["code"]: q for q in again["person_questions"]}
    assert set(left) == set(_asked(live)) == {"review.analyst_reads", "committee.daily"}
    assert _click(live, left["review.analyst_reads"], "SUBAGENTS")["status"] == "DECISION_ANSWERED"
    assert _click(live, left["committee.daily"], choice)["status"] == "DECISION_ANSWERED"
    assert committee_daily(live.workspace) is (choice == "approve")
    third = Agent(live).send(operation="GOAL_OPEN", goal_declaration=declaration)
    assert third["goal_id"] == opened["goal_id"] and "person_questions" not in third, third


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
    answered = _click(live, question, "approve")
    consent = evidence_source_consent(live.workspace)
    if refused:
        assert answered["failure_code"] == "evidence_review.consent_budget_invalid"
        assert consent == earlier and not _network(live)
        assert "network.daily_updates" in _asked(live)
        return
    assert answered["status"] == "DECISION_ANSWERED" and _network(live)
    assert consent.actor == "HUMAN" and consent.within(DEFAULT_SOURCE_CONSENT)
    assert DEFAULT_SOURCE_CONSENT.within(consent)


@pytest.mark.proves("product_host.a_persons_click_answers_the_asked_question")
def test_the_second_request_of_one_answer_keeps_when_the_person_gave_it(live: Any) -> None:
    """A relayed daily yes is two requests; the later one leaves the answer as first recorded."""
    agent = Agent(live)
    question = _first_use(live, agent)["network.daily_updates"]
    said = {"question": question["words"], "words": "Yes, keep it on."}
    said |= {"question_code": question["code"], "question_id": question["question_id"]}
    kept = []
    for request in (
        {"operation": "NETWORK_ACCESS_SET", "network_enabled": True},
        {"operation": "EVIDENCE_CONSENT_SET", "evidence_documents_per_issuer": 3},
    ):
        answer = agent.send(said, **request)
        assert "failure_code" not in answer, answer
        [asked] = live.operations.goals.store.decisions.asked(question["question_id"])
        kept.append({key: asked.request[key] for key in ("choice", "road", "answered_at")})
    assert len(asked.request["used"]) == 2 and kept[0] == kept[1]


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
    assert _click(live, question, "IN_SESSION")["status"] == "DECISION_ANSWERED"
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
        assert _click(live, question, "IN_SESSION")["failure_code"] == "door.decision_not_pending"
        assert agent.wait(question)["failure_code"] == "door.decision_not_pending"
        return
    assert _click(live, question, "IN_SESSION")["status"] == "DECISION_ANSWERED"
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
            clicked = _click(live, question, "approve")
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
    assert _click(live, question, "approve")["agent_waiting"] is False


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
    assert _click(live, question, "approve")["agent_waiting"] is False
    outside()
    late = other.relay_network(question, "No, leave it.", on=False)
    assert late["failure_code"] == "person_confirmation.question_not_issued", late
    assert agent.wait(question)["answered"]["choice"] == "approve" and _network(live)
    with closing(sqlite3.connect(live.operations.goals.store.decisions.path)) as con, con:
        con.execute("UPDATE decision SET request = json_remove(request, '$.vendor')")
    outside()
    assert agent.wait(question)["answered"]["choice"] == "approve"


@pytest.mark.proves("product_host.a_waiting_agent_reads_the_persons_answer")
def test_a_first_use_goes_on_while_home_alone_asks_its_questions(live: Any, tmp_path: Path) -> None:
    """With the Workbench open its three questions stand on Home and the agent waits for none.
    Its review's own reading question stands behind the opening's, whose answer covers both."""
    agent = Agent(live)
    _json(live, "/api/activity")  # the page's own read: the Workbench is open
    opened = _first_use(live, agent)
    assert set(opened) == set(_asked(live)) and len(opened) == 3
    for question in opened.values():
        first = question["way_on"]["en"]
        assert question["on_the_page"] is True and "vendor" not in question
        assert first.startswith("The Workbench is open") and "and go on" in first
        assert "decision wait" not in first
    size: dict[str, Any] = {"analyst_reads_bundles": 2, "analyst_reads_bytes": 100_000}
    size["bundle_directory"] = str(tmp_path)
    [sized] = agent.send(operation="ANALYST_READS", **size)["person_questions"]
    reading = opened["review.analyst_reads"]
    rows = [r for r in _json(live, "/api/decisions")["decisions"] if "question_code" in r]
    assert len(rows) == 3 and sized["question_id"] != reading["question_id"]
    assert _asked(live)["review.analyst_reads"]["decision_id"] == reading["question_id"]
    assert _click(live, reading, "SUBAGENTS")["status"] == "DECISION_ANSWERED"
    assert "review.analyst_reads" not in _asked(live)


@pytest.mark.proves("product_host.a_waiting_agent_reads_the_persons_answer")
def test_an_agent_that_ended_its_turn_reads_the_kept_answer(live: Any) -> None:
    """With the Workbench closed nothing is held, and the click says no agent waits for it."""
    agent = Agent(live)
    live.web.application.page_seen = float("-inf")  # no page has asked for anything yet
    question = agent.ask_network()
    assert "on_the_page" not in question
    unheld = agent.wait(question)
    assert unheld["workbench_open"] is False and unheld["decisions"], unheld
    assert _click(live, question, "decline")["agent_waiting"] is False
    kept = agent.wait(question)
    assert (kept["answered"]["choice"], kept["answered"]["road"]) == ("decline", "page")
