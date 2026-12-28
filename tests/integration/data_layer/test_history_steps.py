"""What the log holds of how a work was done, read for one work alone."""

from __future__ import annotations

import json
from os.path import normcase
from typing import Any

import pytest

from alphalattice.foundation.data_layer.history_runtime import define_in
from alphalattice.foundation.data_layer.history_steps import steps_kept
from alphalattice.foundation.data_layer.log import HostLog
from tests.integration.data_layer.test_history_entries import (
    DAY,
    FIRST,
    SECOND,
    goal,
    judged,
    saved,
    task,
)
from tests.integration.data_layer.test_history_file_results import log as log

TEST_SOURCE = "src/alphalattice/foundation/data_layer/history_steps.py"

FACTS = ("agent.activity", "person.question", "request.refused")
OURS, THEIRS = "a" * 32, "b" * 32


def said(log: HostLog, type_: str, trace: str, attrs: dict[str, Any], **more: Any) -> None:
    """One event of a call, as the program writes it."""
    log.record(
        type_,
        ("goal", attrs.get("goal_id") or FIRST),
        attrs,
        trace=trace,
        workspace="w1",
        **more,
    )


@pytest.fixture
def two(log: HostLog) -> dict[str, str]:
    """Two works that did the same things, each for itself, on a log that knows a Host's types."""
    held = {}
    with log.unit() as con:
        for kind in (*FACTS, "road.answer", "road.checkpoint"):
            words = "none" if kind == "road.answer" else "optional"
            fact = {
                "work": False,
                "subject": "goal",
                "required": [],
                "text": words,
                "durable": True,
            }
            define_in(log, con, "event_type", kind, "A fact of a call.", fact, workspace="w1")
    for work, trace, name in ((FIRST, OURS, "calm"), (SECOND, THEIRS, "fast")):
        goal(log, work, name)
        held[name] = judged(log, name, work)
        held[work] = task(log, DAY, goal_id=work)
        ran = {"workspace": "w1", "trace": trace, "span": trace[:16]}
        log.record("task", ("task", held[work]), phase="started", **ran)
        plan = {"target_session": "2026-12-23", "authority": {"ordered_listing_ids": ["a", "b"]}}
        payload = {"plan": plan, "trial": held[name]}
        read = {"input": {"payload": payload}, "failure_code": "net.off"}
        for stood in ("RUNNING", "SUCCEEDED"):
            saved(log, held[work], read, stood)
        log.record("task", ("task", held[work]), phase="completed", started_us=1, **ran)
        for kind in ("issue", "answer"):
            handed = {"input_channel": "PRODUCT_REVIEW", "message_kind": kind, "role": name}
            said(
                log,
                "agent.activity",
                trace,
                {"goal_id": work, "subject": handed | {"bundle_reference": name}},
            )
        for _ in range(2):
            floor = {"input_channel": "PRODUCT_COMMITTEE", "reference": f"floor of {name}"}
            said(log, "agent.activity", trace, {"goal_id": work, "subject": floor})
        directory, at = f"/Out/{name}", {"trace": trace, "workspace": "w1"}
        placed = {"readers": [{"bundle_directory": directory, "bundle_reference": name}]}
        log.record("road.checkpoint", ("road", name), {}, text=json.dumps(placed), **at)
        came = {"goal_id": work, "folder": normcase(directory)}
        wrote = json.dumps({"notes": name})
        log.record("road.answer", ("road", name), came, text=wrote, version=2, **at)
        said(log, "request.refused", trace, {"failure_code": f"{name}.refused"})
        said(log, "person.question", trace, {"code": name, "state": "ANSWERED"})
        log.record(
            "review.completed",
            ("goal", work),
            {"verdict": "ok"},
            text="No document",
            workspace="w1",
        )
    return held


@pytest.mark.proves("data_layer.a_works_steps_are_read_with_what_they_took")
def test_a_work_is_read_with_its_own_steps_alone(log: HostLog, two: dict[str, str]) -> None:
    """Everything it did is there once, and nothing the other did; a note that is no document has
    no words here."""
    kept = steps_kept(log, FIRST, [OURS])

    (ran,), (tried,) = kept["tasks"], kept["tries"]
    reads = {name: value for name, value in ran["reads"].items() if value is not None}
    assert (ran["id"], ran["kind"], ran["lifecycle"]) == (two[FIRST], DAY, "SUCCEEDED")
    assert (ran["failure"], reads) == ("net.off", {"companies": 2, "last": "2026-12-23"})
    assert ran["trial"] == two["calm"], "the try it judged"
    assert ran["asked_us"] <= ran["began_us"] <= ran["ended_us"]
    assert (tried["trial"], tried["state"]) == (two["calm"], "completed")
    assert tried["asked_us"] <= tried["began_us"] <= tried["ended_us"]
    assert [(one["kind"], one["by"], one["bundle"]) for one in kept["handed"]] == [
        ("issue", "calm", "calm"),
        ("answer", "calm", "calm"),
    ]
    assert [one["bundle"] for one in kept["answers"]] == ["calm"]
    assert [one["said"] for one in (*kept["answers"], *kept["notes"])] == [{"notes": "calm"}, None]
    assert [one["code"] for one in (*kept["refused"], *kept["asked"])] == ["calm.refused", "calm"]
    assert kept["floors"] == ["floor of calm"]


@pytest.mark.proves("data_layer.a_works_steps_are_read_with_what_they_took")
def test_a_work_that_did_nothing_has_an_empty_list_of_each(log: HostLog) -> None:
    assert set(map(len, steps_kept(log, goal(log, FIRST, "Calm"), []).values())) == {0}
