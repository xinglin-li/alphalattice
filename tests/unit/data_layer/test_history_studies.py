"""Which studies a research holds, and in what state, from where their events stand on the log."""

from __future__ import annotations

from typing import Any

import pytest

from alphalattice.foundation.data_layer.history_studies import as_known

TEST_SOURCE = "src/alphalattice/foundation/data_layer/history_studies.py"


def ran(trial: str, asked: int, **more: Any) -> dict[str, Any]:
    """A study asked at one event, started at the next and ended at the one after."""
    said = {"trial_id": trial, "task_id": f"task-{trial}", "method": "alpha", "produced": 1}
    said |= {"asked_seq": asked, "started_seq": asked + 1, "ended_seq": asked + 2}
    return said | {"state": "completed"} | more


def held(rows: list[dict[str, Any]], until: int = 99) -> list[tuple[str, str]]:
    return [(row["trial_id"], row["state"]) for row in as_known(rows, until, {"surface"})]


@pytest.mark.proves("data_layer.a_study_counts_only_what_it_tried_itself")
@pytest.mark.parametrize(
    ("until", "state"),
    [(10, "registered"), (11, "running"), (12, "completed")],
    ids=["before its start", "before its end", "at its end"],
)
def test_a_study_stands_as_its_events_had_left_it(until: int, state: str) -> None:
    assert held([ran("t", 10)], until) == [("t", state)]


@pytest.mark.proves("data_layer.a_study_counts_only_what_it_tried_itself")
def test_a_stop_is_no_try_once_its_task_went_on_to_its_end() -> None:
    """Until then it was one. A stop whose Task never ended stays one, and so do two stops of
    studies that ran under no Task."""
    stop = {"state": "failed", "task_id": "k"}
    rows = [ran("stopped", 1, **stop), ran("resumed", 4, task_id="k"), ran("failed", 7, **stop)]
    rows[2]["task_id"] = "other"
    rows += [ran(name, at, state="failed", task_id=None) for name, at in (("a", 10), ("b", 13))]

    assert held(rows[:1], 3) == [("stopped", "failed")]
    assert held(rows[:2], 5) == [("stopped", "failed"), ("resumed", "running")]
    assert held(rows) == [
        ("resumed", "completed"),
        ("failed", "failed"),
        ("a", "failed"),
        ("b", "failed"),
    ]


@pytest.mark.proves("data_layer.a_study_counts_only_what_it_tried_itself")
def test_a_result_read_back_and_a_method_of_no_question_are_no_tries() -> None:
    """A file is a try of its own kind, read elsewhere; the rest come in the order asked."""
    rows = [
        ran("later", 7),
        ran("read back", 1, produced=0),
        ran("prepared", 4, method="surface"),
        ran("file", 5, method="strategy_file"),
        ran("earlier", 2),
    ]
    assert held(rows) == [("earlier", "completed"), ("later", "completed")]
