"""What a try lacks before the judge gives it no word: rows of a table, or factors worked out."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.control.task_control.strategy_guard import StrategyRefused
from alphalattice.foundation.feature_engine.runtime.strategy_tables import KeptRows, TableDays
from alphalattice.investment.portfolio_strategy_lab.application import strategy_trial
from alphalattice.investment.portfolio_strategy_lab.application.strategy_run import KeptAnswers

TEST_SOURCE = "src/alphalattice/investment/portfolio_strategy_lab/application/strategy_trial.py"


@pytest.mark.proves("portfolio_strategy_lab.a_table_lacks_a_tenth_of_its_lists_days_at_most")
def test_a_table_may_lack_a_tenth_of_the_member_days_and_no_more() -> None:
    """Of ten names over ten days one is a tenth: it is counted. One day more is refused by name."""
    days = [date(2024, 6, 3) + timedelta(days=at) for at in range(10)]
    called = {f"id{at}": f"N{at}" for at in range(10)}
    members = dict.fromkeys(days, tuple(called))

    def lacking(first_of_n1: int) -> TableDays:
        held = [(days[0], name) for name in called.values() if name not in {"N0", "N1"}]
        held += [(day, "N1") for day in days[first_of_n1 : first_of_n1 + 1]]
        rows = KeptRows(
            *("T", "blake3:t", ("score",)),
            np.array([day for day, _ in held], dtype="datetime64[D]"),
            np.array([name for _, name in held], dtype=object),
            np.ones((len(held), 1)),
            0,
        )
        sessions = np.asarray(days, dtype="datetime64[D]")
        return TableDays([rows], {}, sessions=sessions, within=None)

    found = strategy_trial.members_missed(lacking(0), members, called)["T"]
    assert (found.names, found.share) == ({"N0": len(days)}, 0.1)
    with pytest.raises(StrategyRefused, match=r"N0 on 10 days, N1 on 1 day") as refused:
        strategy_trial.members_missed(lacking(1), members, called)
    assert refused.value.code == "strategy.table_misses_members"


@pytest.mark.proves("portfolio_strategy_lab.a_moment_without_factor_values_ends_no_try")
@pytest.mark.parametrize(
    ("code", "answered", "again"),
    [
        pytest.param("strategy_days.no_factor_values", 0, [(2, 0), (2, 1)], id="made-since"),
        pytest.param("strategy_days.factors_not_built", 0, [(2, 0), (2, 1)], id="none-was-made"),
        pytest.param("strategy_days.no_factor_values", 1, [], id="a-later-day-has-none"),
        pytest.param("feature.past_row_unavailable", 0, [], id="cannot-be-given-back"),
    ],
)
def test_a_run_of_a_moment_without_factor_values_begins_anew(
    tmp_path: Path, code: str, answered: int, again: list[tuple[int, int]]
) -> None:
    """Sent again it asks every day at the new moment, once, where that one refused its first day.
    A day it had answered stays answered at the first moment, however often a later one is found
    to have none; and at a moment that can no longer be given back the refusal stands."""
    moments: list[tuple[int, int]] = []

    def judged(kept: KeptAnswers) -> int:
        moments.append((kept.known_us, len(kept.days)))
        if not kept.days and (answered or kept.known_us > 1):
            kept.keep(date(2026, 1, 5), {"AAA": 1.0}, {"AAA": "AAA"})
        if kept.known_us < 2:
            raise DataError("that moment had none", code=code)
        return kept.known_us

    def start(now_us: int) -> int:
        return strategy_trial.from_kept(tmp_path, {"file": "one"}, now_us, judged)

    with pytest.raises(DataError):
        start(1)
    moments.clear()
    for now_us in (2, 3):
        if again:
            assert start(now_us) == 2
        else:
            with pytest.raises(DataError):
                start(now_us)
    assert moments == [(1, 0), *again] if again else moments == [(1, answered)] * 2
