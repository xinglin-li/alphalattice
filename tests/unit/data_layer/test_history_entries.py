"""What kind a finished work was, and a page of them as its row on the log gives it."""

from __future__ import annotations

import json
from contextlib import nullcontext
from types import SimpleNamespace
from typing import Any

import pytest

from alphalattice.foundation.data_layer.history_entries import entries, kind_of

TEST_SOURCE = "src/alphalattice/foundation/data_layer/history_entries.py"

ROW: dict[str, Any] = {
    "source": "goal",
    "kind": "research",
    "subject": "g",
    "workspace": "w",
    "title": "Calm",
    "asked": "Is it?",
    "state": None,
    "opened_seq": 1,
    "opened_us": 1,
    "ended_us": None,
    "outcome": None,
    "came": None,
    "word": None,
    "moved_us": 9,
    "moved_seq": 9,
    "noted_us": None,
    "note": None,
    "task": None,
    "day": None,
    "first_use": 0,
    "tries": None,
    "by_agent": None,
}


def answering(**page: Any) -> tuple[Any, list[tuple[Any, ...]]]:
    """A log whose page is this one, and what it was asked."""
    empty: dict[str, Any] = {"counts": {}, "total": 0, "files_now": 0, "reviews": {}, "opens": {}}
    document = json.dumps(empty | {"entries": []} | page)
    asked: list[tuple[Any, ...]] = []

    def execute(_sql: str, values: tuple[Any, ...]) -> Any:
        asked.append(values)
        return SimpleNamespace(fetchone=lambda: (document,))

    con = SimpleNamespace(execute=execute, create_function=lambda *_, **__: None)
    return SimpleNamespace(reading=lambda: nullcontext(con)), asked


@pytest.mark.proves("data_layer.an_entry_is_the_kind_its_work_was")
@pytest.mark.parametrize(
    ("ran", "kind"),
    [
        pytest.param((None, None, None), "research", id="nothing-yet"),
        pytest.param((0, "factor.screen", "factor.screen"), "factor", id="factor-screens"),
        pytest.param((0, "portfolio", "portfolio.policy"), "backtest", id="books"),
        pytest.param((0, "alpha.model", "factor.screen"), "research", id="two-studies"),
        pytest.param((0, "file", "file"), "research", id="strategy-files"),
        pytest.param((1, "factor.screen", "factor.screen"), "day", id="positions-for-a-date"),
    ],
)
def test_a_goal_is_the_kind_its_work_was(
    ran: tuple[int | None, str | None, str | None], kind: str
) -> None:
    """One kind of study throughout names it; anything more is a research."""
    assert kind_of(*ran) == kind


@pytest.mark.proves("data_layer.an_entry_is_the_kind_its_work_was")
def test_a_kind_never_done_counts_none() -> None:
    """The counts name every kind, so a page never has to guess at one that is missing."""
    log, asked = answering(counts={"day": 2}, total=2)

    found = entries(log, workspace="w", after=(7, 3))

    assert found.counts == {"research": 0, "backtest": 0, "factor": 0, "day": 2}
    assert asked[0][1:] == ("w", None, None, 7, 3, -1, True)  # the row to go on from, no limit


@pytest.mark.proves("data_layer.a_page_stands_in_its_own_order")
def test_a_page_stands_the_last_moved_first() -> None:
    """Whatever order the log gives its rows in, and a file with no result yet has no sessions."""
    tried = {"trial": "t", "state": "running", "label": "calm", "idea": None, "asked_us": 2}
    tried |= {"lead": None, "error": None, "sessions": None, "together": None, "scorecard": None}
    held = [ROW, ROW | {"opened_seq": 2, "moved_seq": 12, "tries": [tried]}]
    log, _ = answering(entries=held, total=2)

    found = entries(log).entries

    assert [one.opened_seq for one in found] == [2, 1]
    assert (found[0].tries[0].sessions, found[1].tries, found[1].task) == (None, (), None)


@pytest.mark.proves("data_layer.a_page_stands_in_its_own_order")
def test_a_models_try_says_how_many_of_its_days_stay_together() -> None:
    """The log's numbers are ratios; its two counts are whole, and a strategy's try has one."""
    tried = {"trial": "t", "state": "completed", "label": "ridge", "asked_us": 2, "lead": 0.03}
    tried |= {"idea": "Ranks last.", "error": 0.012, "sessions": 2247.0, "scorecard": "blake3:c"}
    model = tried | {"together": 84.0}
    held = [ROW | {"tries": [model, model | {"together": None}]}]
    log, _ = answering(entries=held, total=1)

    of_model, of_strategy = entries(log).entries[0].tries

    assert (repr(of_model.sessions), repr(of_model.together)) == ("2247", "84")
    assert (of_strategy.together, of_strategy.lead) == (None, 0.03)
