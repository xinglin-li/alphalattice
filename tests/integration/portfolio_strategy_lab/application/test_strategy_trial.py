"""The span a strategy's file is judged on.

integration: the exchange's calendar and its closing times are the product's own.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.data_layer.history_file_results import BOOK_MEASURES
from alphalattice.investment.portfolio_strategy_lab.application import strategy_trial

TEST_SOURCE = "src/alphalattice/investment/portfolio_strategy_lab/application/strategy_trial.py"

NOW = int(datetime(2026, 12, 23, 12, tzinfo=UTC).timestamp() * 1_000_000)


def holds(monkeypatch: pytest.MonkeyPatch, first: date, last: date) -> None:
    """A workspace that holds prices from one session to another."""
    monkeypatch.setattr(strategy_trial, "sessions_held", lambda _: (first, last))


@pytest.mark.proves("portfolio_strategy_lab.a_file_is_judged_where_it_can_be_shown_a_year")
def test_a_file_is_judged_from_a_year_in_to_a_year_before_the_end(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """2023 has 250 sessions, so the 253rd, the first with a year of returns behind it, is the
    third of 2024. The span ends on the last session a year before the last one held, and it is
    known what the file came to at that session's own close, a short day's too."""
    holds(monkeypatch, date(2023, 1, 3), date(2026, 11, 29))

    span = strategy_trial.judged_span(tmp_path, now_us=NOW)

    assert (span.first, span.last) == (date(2024, 1, 4), date(2025, 11, 28))
    # The day after Thanksgiving closes at one in New York.
    assert datetime.fromtimestamp(span.closes_us / 1e6, UTC) == datetime(
        2025, 11, 28, 18, tzinfo=UTC
    )


@pytest.mark.proves("portfolio_strategy_lab.a_file_is_judged_where_it_can_be_shown_a_year")
def test_a_workspace_with_too_little_history_judges_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two years and a half are a year to be shown and half a year to be judged on."""
    holds(monkeypatch, date(2024, 6, 3), date(2026, 12, 22))

    with pytest.raises(DataError, match="2024-06-03 to 2026-12-22") as refused:
        strategy_trial.judged_span(tmp_path, now_us=NOW)

    assert refused.value.failure.code == "strategy_judge.history_too_short"


@pytest.mark.proves("portfolio_strategy_lab.a_file_is_judged_where_it_can_be_shown_a_year")
@pytest.mark.parametrize(("sessions", "tells"), [(503, False), (504, True)], ids=["short", "two"])
def test_a_chance_is_scored_from_the_shortest_span_a_word_is_spoken_over(
    sessions: int, tells: bool
) -> None:
    """One session under two years the lead means nothing, so it settles no chance either."""
    book = {name.removeprefix("book_"): 0.1 for name in BOOK_MEASURES}
    scorecard = {
        "span": {"sessions": sessions},
        "lead": {"yearly": 0.03, "error": 0.01},
        "strategy": book,
        "held_list": book,
        "years": [],
        "daily": {"sessions": ["2025-01-02"], "strategy": [0.01], "list": [0.0]},
    }

    assert strategy_trial.file_result(scorecard, "blake3:a").tells is tells
