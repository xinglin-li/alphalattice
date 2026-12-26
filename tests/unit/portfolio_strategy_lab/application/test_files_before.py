"""A judged file's days set against those of the files judged before it."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import numpy as np
import pytest

from alphalattice.investment.portfolio_strategy_lab.application.files_before import (
    Earlier,
    before_it,
    led_days,
)
from alphalattice.investment.portfolio_strategy_lab.reporting.strategy_lead import lead

TEST_SOURCE = "src/alphalattice/investment/portfolio_strategy_lab/application/files_before.py"


def kept(ours: Any, listed: Any, first: date = date(2020, 1, 1)) -> dict[str, Any]:
    """A scorecard's own days, one after another from `first`."""
    days = [(first + timedelta(days=at)).isoformat() for at in range(len(ours))]
    return {"daily": {"sessions": days, "strategy": list(ours), "list": list(listed)}}


@pytest.mark.proves("portfolio_strategy_lab.a_file_is_set_against_those_before_it")
def test_a_file_that_is_the_mean_of_two_has_nothing_of_its_own() -> None:
    """The two are matched by their days, one of them judged over an earlier span; the one that
    gave most is named first, with its part of the lead a year; a file whose days cannot be read is
    counted and not asked."""
    draw = np.random.default_rng(5)
    listed = draw.normal(0, 0.01, 660)
    first, second = (listed + draw.normal(more, 0.004, 660) for more in (0.001, 0.0004))
    one, two = led_days(kept(first, listed)), led_days(kept(second, listed))
    own = led_days(kept(((first + second) / 2)[60:], listed[60:], date(2020, 3, 1)))
    assert own is not None

    earlier = [Earlier("b", "Second", two), Earlier("a", "First", one), Earlier("x", "Lost", None)]
    found = before_it(own, earlier)

    assert (found["yearly"], found["error"]) == (0.0, 0.0)
    assert (found["judged"], found["against"]) == (3, 2)
    assert [(one["trial"], one["name"]) for one in found["shown_by"]] == [
        ("a", "First"),
        ("b", "Second"),
    ]
    assert sum(one["yearly"] for one in found["shown_by"]) == pytest.approx(own.lead.mean() * 252)


@pytest.mark.proves("portfolio_strategy_lab.a_file_is_set_against_those_before_it")
@pytest.mark.parametrize("before", [[], [Earlier("x", "Lost", None)]], ids=["first", "no-days"])
def test_with_nothing_to_set_it_against_all_of_its_lead_is_its_own(before: list[Earlier]) -> None:
    """To the last digit, so its word is the one its count alone gives."""
    listed = np.random.default_rng(6).normal(0, 0.01, 600)
    ours = listed + np.random.default_rng(7).normal(0.0002, 0.004, 600)
    own = led_days(kept(ours, listed))
    assert own is not None

    found = before_it(own, before)

    assert (found["yearly"], found["error"]) == tuple(lead(ours, listed))
    assert (found["judged"], found["against"], found["shown_by"]) == (len(before), 0, [])


@pytest.mark.proves("portfolio_strategy_lab.a_file_is_set_against_those_before_it")
@pytest.mark.parametrize("scorecard", [{}, kept([], [])], ids=["none-kept", "no-day"])
def test_a_scorecard_without_days_has_none_to_ask(scorecard: dict[str, Any]) -> None:
    assert led_days(scorecard) is None
