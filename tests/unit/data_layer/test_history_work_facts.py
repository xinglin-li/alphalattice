"""What the log holds of a work beside its row, as its reader says it."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any, cast

import pytest

from alphalattice.foundation.data_layer.history_work_facts import WorkFacts, work_facts

TEST_SOURCE = "src/alphalattice/foundation/data_layer/history_work_facts.py"

SILENT: dict[str, Any] = dict.fromkeys(
    ("sentence", "began", "began_by", "ended", "asked_by", "entered", "opened_us", "steps", "tries")
)


def read(**held: Any) -> WorkFacts:
    """The facts of a log that holds these alone."""
    log = SimpleNamespace(read=lambda *_: [(json.dumps(SILENT | held),)])
    return work_facts(cast("Any", log), "w", "work", steps="work", tries=())


@pytest.mark.proves("data_layer.a_work_says_only_what_was_recorded")
def test_what_nobody_recorded_is_none() -> None:
    assert read() == WorkFacts(None, None, None, None, None, None, {}, {})


@pytest.mark.proves("data_layer.a_work_says_only_what_was_recorded")
@pytest.mark.parametrize(
    ("held", "host", "model"),
    [
        ({"began": {"host": "a"}, "ended": {"host": "b", "model": "m"}}, "a", "m"),
        ({"began": {}, "ended": {"host": "b"}}, "b", None),
        ({"entered": {"host": "c", "model": "m"}}, "c", "m"),
        ({"asked_by": {"vendor": "d", "session": "s"}}, "d", None),
    ],
    ids=["a-goal", "a-goal-of-before", "a-file", "a-day"],
)
def test_a_work_names_who_did_it(held: dict[str, Any], host: str, model: str | None) -> None:
    """The program that opened it, and the model its end or its entry reported."""
    found = read(**held)
    assert (found.host, found.model) == (host, model)


@pytest.mark.proves("data_layer.a_work_says_only_what_was_recorded")
def test_a_trys_facts_stand_under_its_own_id() -> None:
    said = {"file": "f2", "parent": "t1", "parent_file": "f1", "change": "c", "considered": []}
    found = read(tries={"t2": said}, steps={"work-a": "later"})
    assert found.tries["t2"]._asdict() == said
    assert found.steps == {"work-a": "later"}
