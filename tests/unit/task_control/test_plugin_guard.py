"""What a library is called with and what becomes of its answer, in the process that asks it."""

from __future__ import annotations

import math
from datetime import date, datetime
from types import SimpleNamespace
from typing import Any

import pytest

from alphalattice.control.task_control import plugin_guard

TEST_SOURCE = "src/alphalattice/control/task_control/plugin_guard.py"
KEY = "a-key-of-the-person"


class _Missing:
    """A day that is none, as pandas has it: it is not equal to itself."""

    def __eq__(self, other: object) -> bool:
        return False

    def __hash__(self) -> int:
        return 0

    def isoformat(self) -> str:
        return "NaT"


@pytest.mark.proves("task_control.a_librarys_answer_is_plain")
def test_a_librarys_answer_is_written_as_json_has_it() -> None:
    """A table is its rows, a model its fields, a day its text, one cell its value; a number or a
    day that is none is null, for JSON has neither."""
    cell = SimpleNamespace(item=lambda: 2.5)
    table = SimpleNamespace(columns=["day"], to_dict=lambda form: [{"day": date(2026, 8, 3)}])
    model = SimpleNamespace(model_dump=lambda: {"at": datetime(2026, 8, 3, 9), "of": cell})
    assert plugin_guard.plain(table) == [{"day": "2026-08-03"}]
    assert plugin_guard.plain((model,)) == [{"at": "2026-08-03T09:00:00", "of": 2.5}]
    assert plugin_guard.plain([math.nan, math.inf, _Missing(), None, True]) == [
        None,
        None,
        None,
        None,
        True,
    ]


@pytest.mark.proves("task_control.a_librarys_answer_is_plain")
def test_each_step_of_a_call_is_handed_the_name_and_the_key_in_their_places() -> None:
    """A step with no values is read and one with some is called; a word that only looks like a
    place stays as it is."""
    seen: list[Any] = []

    def ask(**given: Any) -> str:
        seen.append(given)
        return "answered"

    client = SimpleNamespace(prices=SimpleNamespace(ask=ask))
    module = SimpleNamespace(Client=lambda token: seen.append(token) or client)
    steps = [
        {"name": "Client", "with": {"token": "$KEY"}},
        {"name": "prices"},
        {"name": "ask", "with": {"symbol": "$NAME", "more": [{"of": "$NAME"}, "$OTHER", 1]}},
    ]
    values = {"KEY": plugin_guard.HeldKey(KEY), "NAME": "KO"}
    assert plugin_guard.steps(module, steps, values) == "answered"
    assert seen == [KEY, {"symbol": "KO", "more": [{"of": "KO"}, "$OTHER", 1]}]


@pytest.mark.proves("task_control.a_librarys_answer_is_plain")
def test_the_key_a_library_holds_is_the_value_and_prints_as_none() -> None:
    """A library that takes a sealed key opens it, one that takes words has them, and what a
    library shows of its own settings does not tell it."""
    held = plugin_guard.HeldKey(KEY)
    assert held == KEY and held.get_secret_value() == KEY
    assert KEY not in repr({"token": held}) and KEY not in f"{[held]}"
