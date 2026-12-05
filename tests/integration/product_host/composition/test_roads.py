"""A road's identity, its bound inputs, its step order and the one answer a walk ends at."""

from __future__ import annotations

import re
import threading
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from alphalattice.control.product_host.composition.evidence_road import EVIDENCE_REVIEW
from alphalattice.control.product_host.composition.roads import (
    RoadLedger,
    Roads,
    RoadSpec,
    RoadStep,
    answer_of,
    bound_inputs,
    road_identity,
)
from alphalattice.foundation.data_layer import create_data_root
from alphalattice.foundation.data_layer.log import HostLog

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
    current = ["road.first"]  # the refusal a walk meets; the earlier walk still meets the first

    def step(walk: Any) -> dict[str, Any]:
        earlier = threading.current_thread().name == "road-earlier"
        return {"status": "REFUSED", "failure_code": "road.first" if earlier else current[0]}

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
