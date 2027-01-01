"""A road's identity, its bound inputs, its step order and the one answer a walk ends at."""

from __future__ import annotations

import json
import os
import re
import threading
import time
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest

from alphalattice.control.product_host.composition.evidence_review_bundles import (
    analyst_reads_offer,
)
from alphalattice.control.product_host.composition.evidence_road import EVIDENCE_REVIEW
from alphalattice.control.product_host.composition.roads import (
    RoadLedger,
    Roads,
    RoadSpec,
    RoadStep,
    answer_of,
    bound_inputs,
    folder_answer,
    road_identity,
)
from alphalattice.control.task_control.contracts import TaskLifecycle
from alphalattice.foundation.data_layer import create_data_root
from alphalattice.foundation.data_layer.log import HostLog
from alphalattice.interface.local_application.cli_contract import command, join, shell
from alphalattice.interface.local_application.questions import (
    ANALYST_READS_QUESTION,
    person_question,
)
from alphalattice.protocols.actor_execution.answers import answer_digest
from alphalattice.protocols.actor_execution.bundles import answer_read

_GIVEN = {"strategy_package_id": "s1", "bundle_directory": "bundles"}

TEST_SOURCE = "src/alphalattice/control/product_host/composition/roads.py"


def _step(name: str, *after: str) -> RoadStep:
    return RoadStep(name, "task", ("RUN",), lambda walk: None, after=after)


@pytest.mark.proves("product_host.a_road_is_keyed_by_its_name_version_and_inputs")
def test_a_road_is_its_name_version_and_bound_inputs_alone() -> None:
    """The same inputs in any order, or with an input left None, are one road; another
    input value or another version is another."""

    def identity(given: dict[str, Any], version: int = 1) -> tuple[str, int, bytes]:
        return road_identity("evidence-review", version, bound_inputs(EVIDENCE_REVIEW, given))

    reordered = dict(reversed(list({**_GIVEN, "evidence_as_of": None}.items())))
    assert identity(reordered) == identity(_GIVEN)
    assert identity({**_GIVEN, "bundle_directory": "elsewhere"}) != identity(_GIVEN)
    assert identity(_GIVEN, version=2) != identity(_GIVEN)


@pytest.mark.proves("product_host.a_road_refuses_an_input_it_does_not_bind")
@pytest.mark.parametrize(
    ("given", "code"),
    [
        pytest.param({**_GIVEN, "goal": "x"}, "road.inputs_invalid:goal", id="undeclared"),
        pytest.param(
            {"bundle_directory": "b"}, "road.inputs_required:strategy_package_id", id="missing"
        ),
    ],
)
def test_an_input_the_road_does_not_declare_or_requires_is_refused_by_name(
    given: dict[str, Any], code: str
) -> None:
    """An undeclared input and a missing required one are refused with the input's name."""
    with pytest.raises(ValueError, match=re.escape(code)):
        bound_inputs(EVIDENCE_REVIEW, given)


@pytest.mark.proves("product_host.a_road_registers_its_steps_in_order")
def test_a_step_that_follows_a_later_step_is_refused_at_registration() -> None:
    """Steps run in their written order, so a step after one not yet written is refused."""
    with pytest.raises(ValueError, match=r"road.step_order_invalid"):
        replace(EVIDENCE_REVIEW, steps=(_step("briefs", "book"), _step("book")))


@pytest.mark.proves("product_host.a_walk_ends_at_one_answer_the_agent_acts_on")
@pytest.mark.parametrize(
    ("final", "answer"),
    [
        pytest.param({"next_action": "ASK_THE_PERSON_ONCE"}, ("PERSON_DECISION", None), id="ask"),
        pytest.param(
            {"lifecycle": "RECOVERY_REQUIRED"}, ("REFUSED", "road.step_stopped"), id="recovery"
        ),
        pytest.param({"next_action": "DISPATCH_ANALYSTS"}, ("JUDGEMENT", None), id="dispatch"),
        pytest.param({"next_action": "READ_EACH_BUNDLE_HERE"}, ("JUDGEMENT", None), id="read"),
        pytest.param({"status": "EVIDENCE_PREPARED"}, ("ENDED", None), id="nothing-to-read"),
        pytest.param(
            {"status": "REFUSED", "failure_code": "task_control.queue_full"},
            ("REFUSED", "task_control.queue_full"),
            id="coded",
        ),
        pytest.param({"status": "REFUSED"}, ("REFUSED", "road.step_stopped"), id="uncoded"),
    ],
)
def test_a_walks_final_answer_is_one_answer_kind(
    final: dict[str, Any], answer: tuple[str, str | None]
) -> None:
    """Each final answer the review's steps end at is projected to the kind the agent acts on."""
    assert answer_of(final) == answer


@pytest.mark.proves("product_host.a_walk_ends_at_one_answer_the_agent_acts_on")
def test_a_rerun_answers_with_what_its_own_walk_recorded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A rerun answers with the answer its own walk recorded: never with an earlier walk's that
    finished after the rerun was sent, nor with the road as read before its walk recorded."""
    current = ["road.first"]

    def step(walk: Any) -> dict[str, Any]:
        earlier = threading.current_thread().name == "road-earlier"
        return {
            "status": "REFUSED",
            "failure_code": "road.earlier_replay" if earlier else current[0],
        }

    spec = RoadSpec(
        "overlap",
        1,
        ("x",),
        ("x",),
        (RoadStep("only", "read", ("STATUS",), step),),
        {},
        walk=lambda *_: None,
        refs=lambda final: {},
    )
    session = SimpleNamespace(task_control_registry=SimpleNamespace(workspace_id="ws"))
    operations = SimpleNamespace(workspace_session=session, observer=None)
    walking, queued, own_walked = threading.Event(), threading.Event(), threading.Event()
    read, advance = RoadLedger.read, Roads.advance

    def reading(ledger: Any, road_id: str) -> Any:
        state = read(ledger, road_id)
        name = threading.current_thread().name
        if name == "road-earlier" and not walking.is_set():
            walking.set()  # the earlier walk has its cover: the rerun's ticket comes after it
            queued.wait(30)
        elif name == "MainThread" and queued.is_set():
            own_walked.wait(2)  # the rerun has read the road: its own walk records now, if it can
        return state

    def walked(owner: Any, road_id: str) -> Any:
        answer = advance(owner, road_id)
        if threading.current_thread().name == "road-own":
            own_walked.set()
        return answer

    def queue_road_advance(road_id: str) -> None:  # the wake thread: one walk, off the caller
        threading.Thread(target=roads.advance, args=(road_id,), name="road-own").start()
        queued.set()

    create_data_root(tmp_path)
    with HostLog.open(tmp_path) as log:
        roads = Roads(operations, (spec,), frozenset())
        roads.ledger = RoadLedger("ws", log=lambda: log)

        def run(**call: Any) -> dict[str, Any]:
            fields = {"road": None, "given": None, "road_id": None, "decision": None}
            fields |= {"checkpoint": None, "wake": None, "wait_seconds": 10}
            return roads.run(**{**fields, **call}, caller="EXTERNAL_AUTOMATION")

        first = run(road="overlap", given={"x": "1"})
        assert first["failure_code"] == "road.first", first
        current[0] = "road.second"  # what the rerun's own walk meets
        monkeypatch.setattr(RoadLedger, "read", reading)
        monkeypatch.setattr(Roads, "advance", walked)
        operations.observer = SimpleNamespace(queue_road_advance=queue_road_advance)
        earlier = threading.Thread(
            target=roads.advance, args=(first["road_id"],), name="road-earlier"
        )
        earlier.start()
        assert walking.wait(30)
        rerun = run(road_id=first["road_id"])
        earlier.join(30)
        assert own_walked.wait(30)
    assert (rerun["status"], rerun["failure_code"]) == ("REFUSED", "road.second"), rerun


_REFUSAL = "road.step_refused_again"
"""What the table road's first step answers every time it is walked."""
_HOLD = SimpleNamespace(entered=threading.Event(), go=threading.Event())
"""The first step's hold: it waits for `go` once it is entered; open unless a row closes it."""
_HOLD.go.set()


def _check(walk: Any) -> dict[str, Any]:
    _HOLD.entered.set()
    assert _HOLD.go.wait(30)
    return {"status": "REFUSED", "failure_code": _REFUSAL}


_TABLE = RoadSpec(
    "table",
    1,
    ("x",),
    ("x",),
    (
        RoadStep("check", "read", ("STATUS",), _check),
        RoadStep("briefs", "judgement", ("STATUS",), lambda walk: None),
        RoadStep("analyses", "answers", ("STATUS",), lambda walk: None),
    ),
    {},
    walk=lambda *_: None,
    refs=lambda final: {"failure_code": final["failure_code"]} if "failure_code" in final else {},
)
"""A road whose first step refuses the same way at every walk, then briefs and their answers."""


_NO_NETWORK = "evidence_review.workspace_network_not_allowed"
_INSTALLS = SimpleNamespace(state={}, admitted=[], started=threading.Event(), wakes=[])
"""The blocked road's installs: each Task's state, each admission in order, and the wake lines."""


class _InstallChain:
    """A walk's chain whose install request admits a Task that runs until a row ends it."""

    def send(self, step: str, document: dict[str, Any]) -> dict[str, Any]:
        if document["operation"] == "STATUS":
            state = _INSTALLS.state[document["task_id"]]
            return {"status": "REFUSED", "lifecycle": state.value, "failure_code": _NO_NETWORK}
        task = str(uuid4())
        _INSTALLS.state[task] = TaskLifecycle.RUNNING
        _INSTALLS.admitted.append(task)
        _INSTALLS.started.set()
        return {"status": "PENDING", "task_id": task}

    def stop(self, step: str, body: dict[str, Any]) -> dict[str, Any]:
        return {**body, "chain": {"stopped_at": step}}


def _install(walk: Any) -> dict[str, Any]:
    sent = walk.chain.send("install", {"operation": "EVIDENCE_INSTALL"})
    return {"status": "ROAD_WAITING", "waiting_task_id": sent["task_id"]}


_BLOCKED = RoadSpec(
    "blocked",
    1,
    ("x",),
    ("x",),
    (RoadStep("install", "task", ("EVIDENCE_INSTALL", "STATUS"), _install),),
    {},
    walk=lambda *_: _InstallChain(),
    refs=lambda final: {"lifecycle": final["lifecycle"]},
    owed={_NO_NETWORK: {"network": {"operation": "NETWORK_ACCESS"}}},
)
"""A road whose one step admits an install and waits on it; the install blocks for network."""


@pytest.fixture
def table_road(tmp_path: Path) -> Iterator[tuple[Roads, list[bool]]]:
    """The table road's owner on its own ledger, with the blocked road; a walk runs only while
    `walking[0]` is set, on a thread of its own as the activity's wake thread runs it."""
    walking = [False]

    def queue_road_advance(road_id: str) -> None:
        if walking[0]:
            threading.Thread(target=roads.advance, args=(road_id,)).start()

    unsettled = SimpleNamespace(question_by_id=lambda *_args, **_kw: None)
    operations = SimpleNamespace(
        workspace_session=SimpleNamespace(
            workspace=tmp_path, task_control_registry=SimpleNamespace(workspace_id="ws")
        ),
        observer=SimpleNamespace(
            queue_road_advance=queue_road_advance,
            queue_road_wake=lambda _road, wake: _INSTALLS.wakes.append(wake.line),
        ),
        goals=SimpleNamespace(store=SimpleNamespace(decisions=unsettled)),
        dispatcher=SimpleNamespace(
            status=lambda task: SimpleNamespace(lifecycle=_INSTALLS.state[str(task)])
        ),
    )
    create_data_root(tmp_path)
    with HostLog.open(tmp_path) as log:
        roads = Roads(operations, (_TABLE, _BLOCKED), frozenset({TaskLifecycle.RUNNING}))
        roads.ledger = RoadLedger("ws", log=lambda: log)
        yield roads, walking


@pytest.mark.proves("product_host.a_road_never_waits_on_its_own_caller")
def test_a_road_an_earlier_version_left_is_refused_by_name_and_left_as_it_is(
    table_road: tuple[Roads, list[bool]], tmp_path: Path
) -> None:
    """Nobody moves it on, so no call waits for its walk, though its briefs' every answer is in,
    and no wake or late input writes this version onto it. An ended one still tells its end."""
    roads, walking = table_road
    walking[0] = True
    folder = tmp_path / "analyst-u01"
    folder.mkdir()
    (folder / "answer.json").write_text(json.dumps({"findings": []}), encoding="utf-8")
    left = {"caller": "EXTERNAL_AUTOMATION", "wake": None, "requester": {}}
    road_id = roads.ledger.approve(_TABLE, bound_inputs(_TABLE, {"x": "1"}), **left)
    seq = roads.ledger.checkpoint(road_id, "JUDGEMENT", "briefs", {"answer_folders": [str(folder)]})
    held = folder_answer(str(folder))
    assert held is not None
    roads.ledger.answered(road_id, os.path.normcase(os.path.abspath(folder)), held[1], {})
    kept = roads.ledger.read(road_id)
    roads.specs["table"] = replace(_TABLE, version=2)

    def run(checkpoint: int | None, wake: dict[str, str] | None = None) -> dict[str, Any]:
        return roads.run(
            road=None,
            given=None,
            road_id=road_id,
            decision=None,
            checkpoint=checkpoint,
            wake=wake,
            wait_seconds=1,
            caller="EXTERNAL_AUTOMATION",
        )

    calls = [(None, None), (seq, None), (seq - 1, None), (None, {"thread": "t-1"})]
    told = [run(*call).get("failure_code") for call in calls]
    assert told == ["road.version_retired:table"] * len(calls)
    assert roads.ledger.read(road_id) == kept
    roads.ledger.ended(road_id, "CANCELLED", {})
    assert run(None)["status"] == "ENDED"


@pytest.mark.proves("product_host.a_road_never_waits_on_its_own_caller")
def test_a_late_input_sent_again_reads_the_road_no_more_than_a_call_without_it(
    table_road: tuple[Roads, list[bool]], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each read goes through the road's whole history under the owner's lock. One that is
    recorded is read once more, as the road then stands."""
    roads, _walking = table_road
    spec = replace(_TABLE, inputs=("x", "y"), late={"y": "analyses"})
    roads.specs["table"] = spec
    folder = tmp_path / "analyst-u01"
    folder.mkdir()
    left = {"caller": "EXTERNAL_AUTOMATION", "wake": None, "requester": {}}
    road_id = roads.ledger.approve(spec, bound_inputs(spec, {"x": "1"}), **left)
    roads.ledger.checkpoint(road_id, "JUDGEMENT", "briefs", {"answer_folders": [str(folder)]})
    read, reads = roads.ledger.read, []
    monkeypatch.setattr(roads.ledger, "read", lambda road: reads.append(road) or read(road))

    def reads_of(given: dict[str, str] | None) -> int:
        reads.clear()
        call = {"road": None, "decision": None, "checkpoint": None, "wake": None}
        told = roads.run(
            **call, given=given, road_id=road_id, wait_seconds=1, caller="EXTERNAL_AUTOMATION"
        )
        assert told["status"] == "JUDGEMENT", told
        return len(reads)

    plain = reads_of(None)
    assert (reads_of({"y": "2"}), reads_of({"y": "2"})) == (plain + 1, plain)
    kept = read(road_id)
    assert kept is not None and kept.inputs["y"] == "2"


@pytest.mark.proves("product_host.a_road_never_waits_on_its_own_caller")
@pytest.mark.parametrize(
    ("row", "mover"),
    [
        ("briefs awaiting an answer", "CALLER"),
        ("corrections awaiting an answer", "CALLER"),
        ("a person's question", "CALLER"),
        ("a step refused again the same way", "CALLER"),
        ("briefs with every answer in", "HOST"),
        ("a walk advancing", "HOST"),
        ("a named approval without a checkpoint", "HOST"),
        ("an ended road", "NOBODY"),
        pytest.param("a Daily road ended", "NOBODY", id="daily-ended"),
        pytest.param("a first-use road ended", "NOBODY", id="first-use-ended"),
        pytest.param("a road cancelled", "NOBODY", id="cancelled"),
    ],
)
def test_each_road_status_waits_only_where_the_host_moves_it_next(
    table_road: tuple[Roads, list[bool]], tmp_path: Path, row: str, mover: str
) -> None:
    """Each checkpoint whose next move is its caller's answers within a second with the steps
    owed, and a call naming it again answers the stall `road.caller_step_owed` with them; one the
    Host moves next is waited on to the call's bound. An ended road offers its recorded step."""
    roads, walking = table_road
    inputs = bound_inputs(_TABLE, {"x": "1"})

    def run(checkpoint: int | None, **call: Any) -> tuple[dict[str, Any], float]:
        began = time.monotonic()
        fields = {"road": None, "given": None, "decision": None, "wake": None}
        answer = roads.run(
            **{**fields, "road_id": road_id, **call},
            checkpoint=checkpoint,
            wait_seconds=3,
            caller="EXTERNAL_AUTOMATION",
        )
        return answer, time.monotonic() - began

    if row == "a step refused again the same way":
        walking[0], road_id = True, None
        first, seconds = run(None, road="table", given={"x": "1"}, road_id=None)
        road_id, seq = first["road_id"], first["checkpoint_seq"]
        assert (first["status"], first["failure_code"], first["step"]) == (
            "REFUSED",
            _REFUSAL,
            "check",
        ), first
        assert list(first["next_requests"]) == ["run"], first  # the run that walks it again
        again, seconds = run(seq)
        assert seconds < 1, (row, seconds, again)
        assert (again["status"], again["failure_code"]) == ("REFUSED", "road.caller_step_owed")
        assert (again["stalled_at"], again["checkpoint_seq"]) == ("REFUSED", seq), again
        assert again["checkpoint"]["failure_code"] == _REFUSAL, again  # the remedy it names
        assert again["next_requests"] == {}, again  # never the run it repeated
        _HOLD.entered.clear()
        _HOLD.go.clear()  # the next retry's walk holds in its step
        retried: list[dict[str, Any]] = []
        retry = threading.Thread(target=lambda: retried.append(run(seq)[0]))
        retry.start()
        try:
            assert _HOLD.entered.wait(30)
            threading.Timer(0.5, _HOLD.go.set).start()  # the step refuses again, then
            joined, seconds = run(seq)  # this call joined the retry in flight: no ticket
        finally:
            _HOLD.go.set()
            retry.join(30)
        assert seconds < 1.5, (row, seconds, joined)  # red before: STILL_RUNNING at its bound
        for answer in (joined, *retried):
            assert (answer["status"], answer["failure_code"]) == (
                "REFUSED",
                "road.caller_step_owed",
            ), answer
        return
    road_id = roads.ledger.approve(
        _TABLE,
        inputs,
        caller="EXTERNAL_AUTOMATION",
        wake=None,
        requester={"agent_session": "fixture"}
        if row == "a named approval without a checkpoint"
        else {},
    )
    if row == "a named approval without a checkpoint":
        pending, seconds = run(None)
        assert pending["status"] == "STILL_RUNNING" and seconds >= 2.5, (pending, seconds)
        return
    folder = tmp_path / "analyst-u01"
    folder.mkdir()
    (folder / "answer.json").write_text(json.dumps({"findings": []}), encoding="utf-8")
    question = {
        **person_question(ANALYST_READS_QUESTION),
        "question_id": "q-table",
        "analyst_reads_bundles": 1,
    }
    question["choices"] = {"SUBAGENTS": question["choices"]["SUBAGENTS"]}
    offer = analyst_reads_offer(question)
    kind, step, refs = {
        "briefs awaiting an answer": ("JUDGEMENT", "briefs", {}),
        "corrections awaiting an answer": (
            "REFUSED",
            "analyses",
            {"failure_code": "road.answers_need_correction"},
        ),
        "a person's question": ("PERSON_DECISION", "briefs", offer),
        "briefs with every answer in": ("JUDGEMENT", "briefs", {}),
        "a walk advancing": ("JUDGEMENT", "briefs", {}),
        "an ended road": ("JUDGEMENT", "briefs", {}),
        "a Daily road ended": ("JUDGEMENT", "briefs", {}),
        "a first-use road ended": ("JUDGEMENT", "briefs", {}),
        "a road cancelled": ("JUDGEMENT", "briefs", {}),
    }[row]
    seq = roads.ledger.checkpoint(road_id, kind, step, {**refs, "answer_folders": [str(folder)]})
    if row == "briefs with every answer in":
        held = folder_answer(str(folder))
        assert held is not None
        roads.ledger.answered(road_id, os.path.normcase(os.path.abspath(folder)), held[1], {})
    if row == "a walk advancing":
        roads.ledger.approve(
            _TABLE,
            inputs,
            caller="EXTERNAL_AUTOMATION",
            wake=None,
            requester={},
            advancing=True,
            road_id=road_id,
        )
    if mover == "NOBODY":
        outcome = "CANCELLED" if row == "a road cancelled" else "ENDED"
        terminal = {"step": "analyses"} if outcome == "ENDED" else {}
        action = {
            "a Daily road ended": "COMPLETE_THE_GOAL",
            "a first-use road ended": "COMPLETE_THE_FIRST_USE_GOAL",
        }.get(row)
        offer = {}
        if action:
            offer = {
                "next_action": action,
                "detail": "Complete the open goal using the offered request.",
                "next_requests": {
                    "complete": {"operation": "GOAL_SUBMIT", "goal_id": "g1", "attach": ["review"]}
                },
            }
        terminal.update(offer)
        roads.ledger.ended(road_id, outcome, terminal)
        for named in (None, seq):
            ended, seconds = run(named)
            assert seconds < 1, (row, seconds, ended)
            assert (ended["status"], ended["outcome"]) == ("ENDED", outcome), ended
            assert ended["checkpoint"] == terminal, ended
            lifted = {
                key: ended[key]
                for key in ("next_action", "detail", "next_requests")
                if key in ended
            }
            assert lifted == offer, ended
        return
    if row == "briefs awaiting an answer":  # another of them is in: its reader is not sent again
        read = tmp_path / "analyst-u00"
        read.mkdir()
        (read / "answer.json").write_text(json.dumps({"findings": []}), encoding="utf-8")
        packs = [[str(read)], [str(read), str(folder)]]
        both = {"answer_folders": [str(read), str(folder)], "analyst_packs": packs}
        seq = roads.ledger.checkpoint(road_id, kind, step, both)
        held = folder_answer(str(read))
        assert held is not None
        roads.ledger.answered(road_id, os.path.normcase(os.path.abspath(read)), held[1], {})
        told, _ = run(None)
        assert told["checkpoint"]["analyst_packs"] == [[str(folder)]], told
    owed = {"PERSON_DECISION": "relay"}.get(kind, "answer_1")
    again, seconds = run(seq)
    if mover == "HOST":
        assert seconds >= 2.5, (row, seconds, again)
        assert again["status"] == "STILL_RUNNING", (row, again)
        if row == "briefs with every answer in":  # its walk is slow: no call is told to read again
            told, seconds = run(None)
            assert seconds >= 2.5 and told["status"] == "STILL_RUNNING", (seconds, told)
            behind, seconds = run(seq - 1)  # one that holds an earlier checkpoint
            assert seconds >= 2.5 and behind["status"] == "STILL_RUNNING", (seconds, behind)
            woken, _ = run(None, wake={"thread": "t-1"})
            assert (woken["status"], woken["wake"]) == ("STILL_RUNNING", "REGISTERED"), woken
            for each in (told, behind, woken):
                assert not each.keys() & {"checkpoint", "next_action", "detail"}, each
        return
    assert seconds < 1, (row, seconds, again)
    assert (again["status"], again["failure_code"]) == ("REFUSED", "road.caller_step_owed"), again
    assert (again["stalled_at"], again["checkpoint_seq"]) == (kind, seq), again
    assert set(again["next_requests"]) == {owed}, again  # the step, never the run it repeated
    first, seconds = run(None)
    assert seconds < 1, (row, seconds, first)
    assert (first["status"], first["checkpoint_seq"]) == (kind, seq), first
    if owed == "answer_1":  # its readers send it by their own routes; missing, the lead sends it
        assert first["next_requests"] == {}, first  # the run waits for them, so it is no request
        waiting = first["next_templates"]["run"]
        assert waiting["request"]["road_checkpoint"] == seq, first
        assert waiting["condition"].endswith("receipts are in."), first
        missing = again["next_requests"][owed]
        assert (missing["operation"], missing["bundle_directory"]) == (
            "AGENT_ANSWER_SUBMIT",
            str(folder),
        ), again
        return
    assert list(first["next_requests"]) == [owed, "run"], first
    relay = first["next_requests"]["relay"]  # the offer's own question and relay, as recorded
    assert relay == {
        "operation": "ANALYST_READS_SET",
        "analyst_reads_bundles": 1,
        "analyst_reads_mode": "SUBAGENTS",
        "person_confirmation": {
            "question": question["words"],
            "question_code": ANALYST_READS_QUESTION,
            "question_id": "q-table",
            "words": None,
        },
    }, relay
    asked = join(
        [
            "--asked",
            question["words"],
            "--question-code",
            ANALYST_READS_QUESTION,
            "--question-id",
            "q-table",
        ],
        shell(),
    )
    spoken = join(["--person-said", "<their words>"], shell())
    assert offer["ask_now"][2].endswith(f"{spoken} {asked}"), offer
    line = command(relay, prefix=("alphalattice",))
    spoken = join(["--person-said", "<person_confirmation: their words>"], shell())
    assert line == (
        f"alphalattice analyst-reads set --bundles 1 --mode SUBAGENTS {spoken} {asked}"
    ), line


@pytest.mark.proves("product_host.a_road_answers_a_task_that_ended_unwell")
def test_an_install_that_blocks_is_answered_once_and_never_admitted_again_on_its_wake(
    table_road: tuple[Roads, list[bool]],
) -> None:
    """The road's step admits an install and waits; when it blocks, its end wakes the road,
    which answers it with the step owed, first in the woken caller's line, and admits it again
    neither on that wake nor at the Host's start: only the caller's retry admits it once more."""
    roads, walking = table_road
    wake, queue = {"thread": "lead-thread"}, roads.operations.observer.queue_road_wake
    ahead: list[bool] = []

    def queue_beside_a_waiting_call(road_id: str, told: Any) -> None:
        """A call that waits on the road's answer reads it while its wake is registered."""
        until = time.monotonic() + 5
        call = threading.Thread(target=roads._awaited, args=(road_id, 0, None, until))
        call.start()
        call.join(0.3)
        ahead.append(not call.is_alive())
        queue(road_id, told)

    roads.operations.observer.queue_road_wake = queue_beside_a_waiting_call

    def run(**call: Any) -> dict[str, Any]:
        fields = {"road": None, "given": None, "road_id": None, "decision": None}
        fields |= {"checkpoint": None, "wait_seconds": 10}
        return roads.run(**{**fields, "wake": wake, **call}, caller="EXTERNAL_AUTOMATION")

    first = run(road="blocked", given={"x": "1"})  # a queued caller returns before its Task ends
    assert first["status"] == "STILL_RUNNING", first
    road_id = first["road_id"]
    assert roads.advance(road_id) is None  # its walk admits the install and waits on it
    (blocked,) = _INSTALLS.admitted
    _INSTALLS.state[blocked] = TaskLifecycle.BLOCKED
    roads.task_moved(blocked)  # the install's end wakes the road
    assert _INSTALLS.admitted == [blocked]  # red before: its wake admitted it again
    state = roads.ledger.read(road_id)
    assert state is not None and state.checkpoint is not None
    assert (state.checkpoint[1], state.checkpoint[3]) == (
        "REFUSED",
        {"lifecycle": "BLOCKED", "failure_code": _NO_NETWORK},
    )
    assert _INSTALLS.wakes == [
        f"The road blocked reached REFUSED ({_NO_NETWORK}). Send first: alphalattice network "
        f"show. Then try it again: alphalattice road run --road-id {road_id}"
    ], _INSTALLS.wakes
    assert ahead == [False]  # no call reads the answer before its wake is there to settle
    restarted = Roads(roads.operations, tuple(roads.specs.values()), frozenset())
    restarted.ledger = roads.ledger
    restarted.task_moved(None)  # the Host's start replays its roads: the stop stays the caller's
    assert _INSTALLS.admitted == [blocked]
    _INSTALLS.started.clear()
    walking[0] = True
    again = run(road_id=road_id)  # the retry the answer owes, after the person's allowance
    assert again["status"] == "STILL_RUNNING", again
    assert _INSTALLS.started.wait(30)
    assert len(_INSTALLS.admitted) == 2, _INSTALLS.admitted  # its own walk admits it once


def _digest(answer: dict[str, Any]) -> str:
    """An answer's digest as a road receives it: its own fields, never the files it read."""
    return answer_digest(answer_read(answer)[0])


def _legacy_road(tmp_path: Path, kept: bool, filed: list[Any]) -> tuple[RoadSpec, Path, Any]:
    """A briefs-then-answers road whose one folder's accepted answer its owner keeps (`kept`) or
    knows by digest alone; its answers step files what the road holds for the folder."""
    folder, accepted = tmp_path / "ws" / "u01", {"read": [], "findings": ["accepted"]}
    folder.mkdir(parents=True)

    def file(walk: Any) -> dict[str, Any]:
        key = os.path.normcase(os.path.abspath(folder))
        now = folder_answer(str(folder))
        held = now[0] if now is not None and now[1] == walk.inbox.get(key) else None
        if (answer := walk.accepted.get(key) or held) is None:
            return {"status": "ROAD_WAITING"}
        filed.append(answer)
        return {"status": "REVIEW_PUBLISHED"}

    folders = [str(folder)]
    briefs = {"status": "BRIEFS", "next_action": "DISPATCH_ANALYSTS", "answer_folders": folders}
    spec = RoadSpec(
        "legacy", 1, ("x",), ("x",),
        (RoadStep("briefs", "judgement", ("STATUS",), lambda walk: briefs),
         RoadStep("answers", "answers", ("STATUS",), file, after=("briefs",))),
        {}, walk=lambda *_: None, refs=lambda end: {"answer_folders": end.get("answer_folders")},
        accepted_answer=lambda _o, _f, d: (d == _digest(accepted), accepted if kept else None),
    )  # fmt: skip
    return spec, folder, accepted


@pytest.mark.proves("product_host.a_road_never_waits_on_its_own_caller")
@pytest.mark.parametrize("kept", [True, False], ids=["owner-kept", "digest-only"])
def test_an_earlier_hosts_accepted_receipt_is_filed_or_refused_by_name(
    tmp_path: Path, kept: bool
) -> None:
    """A receipt recorded with no answer, its folder rewritten after its key ended, is filed as
    its owner kept it, or refused by name until that answer is written back, never owed."""
    filed: list[Any] = []
    spec, folder, accepted = _legacy_road(tmp_path, kept, filed)
    registry = SimpleNamespace(workspace_id="ws")
    session = SimpleNamespace(workspace=tmp_path, task_control_registry=registry)
    create_data_root(tmp_path / "root")
    with HostLog.open(tmp_path / "root") as log:
        operations = SimpleNamespace(workspace_session=session, observer=None)
        roads = Roads(operations, (spec,), frozenset())
        roads.ledger = RoadLedger("ws", log=lambda: log)

        def run(**call: Any) -> dict[str, Any]:
            fields = {"road": None, "given": None, "road_id": None, "decision": None}
            fields |= {"checkpoint": None, "wake": None, "wait_seconds": 5}
            return roads.run(**{**fields, **call}, caller="EXTERNAL_AUTOMATION")

        briefs = run(road="legacy", given={"x": "1"})
        road, seq, key = briefs["road_id"], briefs["checkpoint_seq"], os.path.normcase(folder)
        expected = {"operation": "ROAD_RUN", "road_id": road, "road_checkpoint": seq}
        assert "run" not in briefs["next_requests"]
        assert briefs["next_templates"]["run"] == {
            "request": expected,
            "condition": "Run this after all specialist answer receipts are in.",
        }
        (folder / "answer.json").write_text(json.dumps(accepted), encoding="utf-8")
        assert "run" not in run(road_id=road)["next_requests"]
        roads.ledger.answered(road, key, _digest(accepted), {})  # as an earlier Host did
        rewritten = {"read": [], "findings": ["rewritten"]}
        (folder / "answer.json").write_text(json.dumps(rewritten), encoding="utf-8")
        answer = run(road_id=road, checkpoint=seq)
        if not kept:  # its way on: the accepted answer written back, then the run files it
            assert answer["failure_code"] == "road.accepted_answer_unkept", answer
            assert answer["accepted_answers"] == [
                {"bundle_directory": str(folder), "answer_digest": _digest(accepted)}
            ]
            (folder / "answer.json").write_text(json.dumps(accepted), encoding="utf-8")
            answer = run(road_id=road, checkpoint=seq)
    assert (answer["status"], filed) == ("ENDED", [accepted]), answer


@pytest.mark.proves("product_host.a_road_keeps_accepted_answers_in_an_earlier_hosts_log")
def test_an_earlier_hosts_log_takes_an_accepted_answer_and_reads_its_textless_ones(
    tmp_path: Path,
) -> None:
    """A log whose road answers an earlier Host registered with no text takes an
    accepted answer's text in its own version and still reads every textless receipt."""
    spec, _folder, accepted = _legacy_road(tmp_path, True, [])
    definition = {"family": "event_type", "name": "road.answer", "version": 1}
    earlier = {"work": False, "subject": "road", "required": ["folder", "digest"], "text": "none"}
    words = {"spec": earlier | {"durable": True}, "text": "A road's answer.", "status": "standard"}
    create_data_root(tmp_path / "root")
    with HostLog.open(tmp_path / "root") as log:
        log.record(
            "definition.registered", ("definition", "event_type/road.answer"), definition,
            text=json.dumps(definition | words), node="host",
        )  # fmt: skip
        ledger = RoadLedger("ws", log=lambda: log)
        inputs = bound_inputs(spec, {"x": "1"})
        road = ledger.approve(spec, inputs, caller="EXTERNAL_AUTOMATION", wake=None, requester={})
        ledger.answered(road, "textless", "blake3:" + "a" * 64, {})
        ledger.answered(road, "accepted", _digest(accepted), {}, accepted)
        ledger.answered(road, "later", "blake3:" + "b" * 64, {})
        state = ledger.read(road)
    assert state is not None and set(state.inbox) == {"textless", "accepted", "later"}
    assert state.accepted == {"accepted": accepted}
