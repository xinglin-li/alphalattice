"""Which days of a list's own members have a price, and when too few have."""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.investment.portfolio_strategy_lab.application.dated_trial import (
    priced_days,
    priced_years,
    require_priced,
)

TEST_SOURCE = "src/alphalattice/investment/portfolio_strategy_lab/application/dated_trial.py"
DAYS = tuple(date(2021, 1, day) for day in range(4, 14)) + tuple(
    date(2022, 1, day) for day in range(3, 13)
)
NAMES = tuple(f"n{at}" for at in range(10))


MEMBERS = dict.fromkeys(DAYS, frozenset(NAMES))


def _dated(
    unpriced: dict[str, tuple[date, ...]], no_bar: dict[str, tuple[date, ...]] | None = None
) -> Any:
    return SimpleNamespace(
        priced=lambda name, sessions: np.array(
            [day not in (no_bar or {}).get(name, ()) for day in sessions.tolist()]
        ),
        symbols={"n0": "OWN"},
        listed=SimpleNamespace(
            members={day: frozenset(NAMES) for day in DAYS},
            unpriced=unpriced,
            names={
                name: SimpleNamespace(ticker=name.upper(), issuer=f"{name} Inc.")
                for name in NAMES[1:]
            },
        ),
    )


@pytest.mark.proves("portfolio_strategy_lab.a_dated_list_is_judged_as_priced")
def test_a_year_is_judged_from_its_least_share_on_and_names_whose_prices_are_missing() -> None:
    """Fifteen of a hundred member days without a price is the most one year may have, however well
    the others are priced; the most missing company stands first."""
    said = priced_days(_dated({"n1": DAYS[:5], "n2": DAYS[:10]}), MEMBERS, date(2023, 1, 1))
    assert said["years"] == {"2021": 0.85, "2022": 1.0} and said["share"] == 0.925
    assert said["without"] == [
        {"ticker": "N2", "company": "n2 Inc.", "sessions": 10},
        {"ticker": "N1", "company": "n1 Inc.", "sessions": 5},
    ]
    with pytest.raises(DataError, match=r"84% .* 2021") as refused:
        priced_days(_dated({"n1": DAYS[:6], "n2": DAYS[:10]}), MEMBERS, date(2023, 1, 1))
    assert refused.value.failure.code == "strategy_judge.too_few_prices"


@pytest.mark.proves("portfolio_strategy_lab.a_dated_list_is_judged_as_priced")
def test_the_days_the_workspace_saw_itself_are_counted_by_the_prices_it_holds() -> None:
    """From the first day the workspace saw its list, a member without a bar has no price, a
    filing's own word counts no more, and too few prices stop a later year as an earlier one."""
    since = DAYS[10]
    said = priced_days(_dated({"n1": DAYS}, {"n0": DAYS[10:15]}), MEMBERS, since)
    assert said["years"] == {"2021": 0.9, "2022": 0.95}
    assert [(one["ticker"], one["sessions"]) for one in said["without"]] == [("N1", 10), ("OWN", 5)]
    with pytest.raises(DataError, match=r"80% .* 2022"):
        priced_days(_dated({}, {"n0": DAYS[10:], "n1": DAYS[10:]}), MEMBERS, since)


@pytest.mark.proves("portfolio_strategy_lab.a_dated_list_is_judged_as_priced")
def test_a_list_of_today_is_held_to_the_same_share_in_every_year() -> None:
    """A name counts on the days it is a member of alone; fifteen of a hundred without a price is
    the most one year may have here as well."""
    member = np.ones((len(DAYS), len(NAMES)), dtype=bool)
    tradable = member.copy()
    tradable[:5, 1] = tradable[:, 2] = False
    member[10:, 2] = False  # it left with the first year
    market: Any = SimpleNamespace(formation_sessions=DAYS, member=member, tradable=tradable)

    assert priced_years(market) == {2021: 0.85, 2022: 1.0}
    require_priced(priced_years(market))
    tradable[5, 1] = False
    with pytest.raises(DataError, match=r"84% .* 2021") as refused:
        require_priced(priced_years(market))
    assert refused.value.failure.code == "strategy_judge.too_few_prices"
