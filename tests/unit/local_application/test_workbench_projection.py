"""What a saved book's page is told of its report."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import pytest

from alphalattice.interface.local_application.workbench_projection import portfolio_view

TEST_SOURCE = "src/alphalattice/interface/local_application/workbench_projection.py"


def _book(sessions: int) -> dict[str, Any]:
    """One installed book whose report has so many sessions."""
    days = [(date(2023, 1, 2) + timedelta(days=n)).isoformat() for n in range(sessions)]
    return {
        "reading_kind": "INSTALLED_RESULT",
        "reading_context": {"source": {"input_id": "input", "input_binding_hash": "a" * 64}},
        "position": {
            "ordered_listing_ids": ["one"],
            "session": days[-1],
            "weights": [1.0],
            "targets": None,
        },
        "selected_window_metrics": {
            "cumulative_return": 0.1,
            "annualized_return": 0.2,
            "maximum_drawdown": -0.05,
            "sharpe": 0.7,
        },
        "spec": {
            "top_k": 1,
            "tranches": 1,
            "exit_rank": 2,
            "weight_rule": "ew",
            "cost_bps_per_side": "5",
            "strategy_package_id": "package",
        },
        "originating_task_id": "task",
        "window": {"selected_start": days[0], "selected_end": days[-1]},
        "result_hash": "c" * 64,
        "series": [{"session": day, "net_simple_return": 0.0} for day in days],
    }


@pytest.mark.proves("local_application.a_book_under_a_year_shows_no_yearly_figure")
def test_a_book_under_a_year_shows_what_it_came_to_and_why_no_yearly_figure() -> None:
    short, whole = portfolio_view(_book(251)), portfolio_view(_book(252))
    told = ("total", "drawdown", "annual", "sharpe")
    assert [short["metrics"][name] for name in told] == [10.0, -5.0, None, None]
    assert [whole["metrics"][name] for name in told] == [10.0, -5.0, 20.0, 0.7]
    withheld = {name: one["reason"] for name, one in short["metricAbsences"].items()}
    assert withheld == dict.fromkeys(("annualized_return", "sharpe"), "SPAN_UNDER_A_YEAR")
    assert whole["metricAbsences"] == {}
