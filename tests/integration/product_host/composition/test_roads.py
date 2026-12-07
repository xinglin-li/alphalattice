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
from alphalattice.foundation.data_layer import create_data_root
from alphalattice.foundation.data_layer.log import HostLog
from alphalattice.interface.local_application.cli_contract import command, join, shell
from alphalattice.interface.local_application.questions import (
    ANALYST_READS_QUESTION,
    person_question,
)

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
        pytest.param({"next_action": "READ_EVIDENCE"}, ("ENDED", None), id="nothing-to-read"),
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


@pytest.fixture
def table_road(tmp_path: Path) -> Iterator[tuple[Roads, list[bool]]]:
    """The table road's owner on its own ledger; a walk runs only while `walking[0]` is set, on
    a thread of its own as the activity's wake thread runs it."""
    walking = [False]

    def queue_road_advance(road_id: str) -> None:
        if walking[0]:
            threading.Thread(target=roads.advance, args=(road_id,)).start()

    unsettled = SimpleNamespace(question_by_id=lambda *_args, **_kw: None)
    operations = SimpleNamespace(
        workspace_session=SimpleNamespace(task_control_registry=SimpleNamespace(workspace_id="ws")),
        observer=SimpleNamespace(queue_road_advance=queue_road_advance),
        goals=SimpleNamespace(store=SimpleNamespace(decisions=unsettled)),
    )
    create_data_root(tmp_path)
    with HostLog.open(tmp_path) as log:
        roads = Roads(operations, (_TABLE,), frozenset())
        roads.ledger = RoadLedger("ws", log=lambda: log)
        yield roads, walking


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
        ("an ended road", "NOBODY"),
    ],
)
def test_each_road_status_waits_only_where_the_host_moves_it_next(
    table_road: tuple[Roads, list[bool]], tmp_path: Path, row: str, mover: str
) -> None:
    """Each checkpoint whose next move is its caller's answers within a second with the steps
    owed, and a call naming it again answers the stall `road.caller_step_owed` with them; one the
    Host moves next is waited on to the call's bound, as today; an ended road answers ENDED."""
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
        _TABLE, inputs, caller="EXTERNAL_AUTOMATION", wake=None, requester={}
    )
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
    if row == "an ended road":
        roads.ledger.ended(road_id, "ENDED", {"step": "analyses"})
        for named in (None, seq):
            ended, seconds = run(named)
            assert seconds < 1, (row, seconds, ended)
            assert (ended["status"], ended["outcome"]) == ("ENDED", "ENDED"), ended
            assert "next_requests" not in ended, ended  # nobody moves it: nothing is owed
        return
    owed = {"PERSON_DECISION": "relay"}.get(kind, "answer_1")
    again, seconds = run(seq)
    if mover == "HOST":
        assert seconds >= 2.5, (row, seconds, again)
        assert again["status"] == "STILL_RUNNING", (row, again)
        return
    assert seconds < 1, (row, seconds, again)
    assert (again["status"], again["failure_code"]) == ("REFUSED", "road.caller_step_owed"), again
    assert (again["stalled_at"], again["checkpoint_seq"]) == (kind, seq), again
    assert set(again["next_requests"]) == {owed}, again  # the step, never the run it repeated
    first, seconds = run(None)
    assert seconds < 1, (row, seconds, first)
    assert (first["status"], first["checkpoint_seq"]) == (kind, seq), first
    if owed == "answer_1":  # its readers send it by their own routes; missing, the lead sends it
        assert list(first["next_requests"]) == ["run"], first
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
    assert offer["ask_now"][2].endswith(f'--person-said "<their words>" {asked}'), offer
    line = command(relay, prefix=("alphalattice",))
    assert line == (
        f"alphalattice analyst-reads set --bundles 1 --mode SUBAGENTS "
        f"--person-said <person_confirmation: their words> {asked}"
    ), line
