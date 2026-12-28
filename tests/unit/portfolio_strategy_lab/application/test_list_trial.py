"""Whether a named list can be judged on, and what a scorecard says of it."""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from types import SimpleNamespace
from typing import Any

import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.control.task_control.file_list import FileList, Form
from alphalattice.foundation.feature_engine.runtime.file_lists import Lacks, NamedList
from alphalattice.foundation.feature_engine.runtime.strategy_days import ListOver
from alphalattice.investment.portfolio_strategy_lab.application.list_trial import (
    as_entered,
    list_facts,
    require_industries,
    require_whole,
)

TEST_SOURCE = "src/alphalattice/investment/portfolio_strategy_lab/application/list_trial.py"

FIRST, SECOND = date(2026, 3, 2), date(2026, 3, 3)
NAMES = tuple(f"n{at:02}" for at in range(40))


def listed(second: int = 40, **absent: int) -> NamedList:
    """Forty names on the first day and `second` on the next."""
    return NamedList({FIRST: NAMES, SECOND: NAMES[:second]}, absent)


@pytest.mark.proves("portfolio_strategy_lab.a_list_with_too_little_is_refused_by_name")
@pytest.mark.parametrize(
    ("named", "lacking", "code", "said"),
    [
        pytest.param(listed(), Lacks({}), None, "", id="whole"),
        pytest.param(listed(30), Lacks({}), None, "", id="thirty-names"),
        pytest.param(listed(29), Lacks({}), "list_too_short", "29 names on 2026-03-03", id="fewer"),
        pytest.param(
            listed(), Lacks({"A": 2, "B": 2, "C": 2, "D": 2}), None, "", id="a-tenth-lacks"
        ),
        pytest.param(
            listed(), Lacks({"A": 2, "B": 7}), "list_not_prepared", "here: B, A.", id="more"
        ),
        pytest.param(
            *(listed(), Lacks({"x1": 5, "x2": 4}, {"x1": "TWO", "x2": "TWO"})),
            *("list_not_prepared", "here: TWO, TWO."),
            id="two-listings-of-one-symbol",
        ),
        pytest.param(listed(GONE=9), Lacks({}), "list_not_prepared", "here: GONE.", id="not-held"),
        pytest.param(
            *(listed(), Lacks({f"N{at:02}": 1 for at in range(13)}), "list_not_prepared"),
            "N09 and 3 more.",
            id="many",
        ),
    ],
)
def test_a_list_is_judged_with_thirty_names_a_day_and_nine_tenths_of_its_prices(
    named: NamedList, lacking: Lacks, code: str | None, said: str
) -> None:
    """The refusal says the day, or the names that lack the most first."""
    if code is None:
        require_whole(named, lacking)
        return
    with pytest.raises(DataError) as refused:
        require_whole(named, lacking)

    assert refused.value.failure.code == f"strategy_judge.{code}"
    assert said in refused.value.failure.message


@pytest.mark.proves("portfolio_strategy_lab.a_list_with_too_little_is_refused_by_name")
def test_a_list_ranked_by_industry_is_refused_where_a_day_knows_none() -> None:
    """The refusal names the first such day; a day on which one name's is known goes on."""
    one, off = {NAMES[0]: "Energy"}, {"off-the-list": "Energy"}

    require_industries(listed(), {FIRST: one, SECOND: one})
    with pytest.raises(DataError, match="on 2026-03-02 no industry of any of them") as refused:
        require_industries(listed(), {SECOND: {}, FIRST: off})

    assert refused.value.failure.code == "strategy_judge.list_without_industries"


@pytest.mark.proves("portfolio_strategy_lab.a_list_with_too_little_is_refused_by_name")
def test_a_judge_that_finds_another_list_than_was_entered_refuses() -> None:
    """One name less on one day is another list."""
    line, sessions = "largest: 40", (FIRST, SECOND)
    entered = ListOver.of(line, listed().members, sessions).members
    trial: Any = SimpleNamespace(universe=line, spec={"members": entered, "ranks": "list"})

    as_entered(listed(), trial, sessions)
    with pytest.raises(DataError, match="has other names by now") as refused:
        as_entered(listed(39), trial, sessions)

    assert refused.value.failure.code == "strategy_judge.list_changed"


@pytest.mark.proves("portfolio_strategy_lab.a_list_with_too_little_is_refused_by_name")
def test_a_scorecard_names_what_its_list_does_not_hold_the_most_missed_first() -> None:
    """How many names a day, how they were ranked, whom today's knowledge chose, since when an
    index's own members are known, and which of its names have too little."""
    named = replace(
        listed(35, late=1, gone=2),
        called={"late": "LATE", "gone": "GONE"},
        **{"known_from": SECOND, "stood_in": 1, "roster_held": False},
    )
    lacks = Lacks({"h1": 1, "h2": 1}, {"h1": "HALF", "h2": "HALF"})

    said = list_facts(FileList(Form.INDEX, "SP500"), named, lacks)

    assert said == {
        "line": "index: SP500",
        "form": "index",
        "names_a_day": {"fewest": 35, "most": 40},
        "ranks": "industry",
        "chosen_today": False,
        "known_from": "2026-03-03",
        "stood_in": 1,
        "roster_held": False,
        "not_held": [{"name": "GONE", "sessions": 2}, {"name": "LATE", "sessions": 1}],
        "lacking": [{"name": "HALF", "sessions": 1}] * 2,
    }
