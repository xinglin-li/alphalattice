"""How much of its list's days a table may lack before the judge gives it no word."""

from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pytest

from alphalattice.control.task_control.strategy_guard import StrategyRefused
from alphalattice.foundation.feature_engine.runtime.strategy_tables import KeptRows, TableDays
from alphalattice.investment.portfolio_strategy_lab.application import strategy_trial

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
