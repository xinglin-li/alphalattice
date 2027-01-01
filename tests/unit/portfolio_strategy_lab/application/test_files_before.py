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
@pytest.mark.parametrize(
    "before",
    [
        pytest.param([], id="first"),
        pytest.param([Earlier("x", "Lost", None)], id="no-days"),
    ],
)
def test_with_nothing_to_set_it_against_all_of_its_lead_is_its_own(before: list[Earlier]) -> None:
    """To the last digit, so its word is the one its count alone gives."""
    listed = np.random.default_rng(6).normal(0, 0.01, 600)
    ours = listed + np.random.default_rng(7).normal(0.0002, 0.004, 600)
    own = led_days(kept(ours, listed, date(2021, 1, 1)))
    assert own is not None

    found = before_it(own, before)

    assert (found["yearly"], found["error"]) == tuple(lead(ours, listed))
    assert (found["judged"], found["against"], found["shown_by"]) == (len(before), 0, [])
    assert "days" not in found, "all of its days are compared, and no file is left out"


@pytest.mark.proves("portfolio_strategy_lab.a_file_is_set_against_those_before_it")
def test_a_file_is_set_against_an_earlier_one_on_the_days_both_were_judged_on() -> None:
    """The same returns again, over earlier years as well, have nothing of their own: the years the
    first was not judged on are no lead beyond it. How many days they share is said; with all of
    them shared nothing is."""
    draw = np.random.default_rng(8)
    listed = draw.normal(0, 0.01, 1000)
    ours = listed + draw.normal(0.0005, 0.004, 1000)
    own, again = led_days(kept(ours, listed)), kept(ours[400:], listed[400:], date(2021, 2, 4))
    assert own is not None
    other = kept(listed + draw.normal(0.0002, 0.004, 1000), listed)

    found = before_it(own, [Earlier("a", "First", led_days(again))])
    assert (found["yearly"], found["error"], found["days"], found["left_out"]) == (0.0, 0.0, 600, 0)
    both = [Earlier("a", "First", led_days(again)), Earlier("b", "Other", led_days(other))]
    assert (before_it(own, both)["days"], before_it(own, both)["against"]) == (600, 2)
    whole = before_it(own, [Earlier("b", "Other", led_days(other))])
    assert whole.keys() == {"yearly", "error", "judged", "against", "shown_by"}


@pytest.mark.proves("portfolio_strategy_lab.a_file_is_set_against_those_before_it")
@pytest.mark.parametrize("shared", [499, 0], ids=["fewer-than-half", "none"])
def test_an_earlier_file_of_too_few_shared_days_is_not_compared(shared: int) -> None:
    """One that would leave fewer than half of the days takes none of them away and none of the
    lead, though its returns are this very file's; the others are compared as without it, each
    named as itself. It is named as one that was not compared, and of many the first three are."""
    draw = np.random.default_rng(9)
    listed = draw.normal(0, 0.01, 1500)
    ours = listed + draw.normal(0.0005, 0.004, 1500)
    like = 0.6 * ours + 0.4 * listed + draw.normal(0.0002, 0.002, 1500)
    own = led_days(kept(ours[:1000], listed[:1000]))
    assert own is not None
    at = 1000 - shared
    part = kept(ours[at : at + 500], listed[at : at + 500], date(2020, 1, 1) + timedelta(days=at))
    short = Earlier("a", "Short", led_days(part))
    other = Earlier("b", "Other", led_days(kept(like[:1000], listed[:1000])))

    found, without = before_it(own, [short, other]), before_it(own, [other])

    assert (found.pop("days"), found.pop("left_out")) == (1000, 1)
    assert found.pop("left_out_files") == [{"trial": "a", "name": "Short"}]
    assert found == without | {"judged": 2}
    assert [one["trial"] for one in found["shown_by"]] == ["b"]
    alone = before_it(own, [short])
    assert (alone["yearly"], alone["against"]) == (pytest.approx(own.lead.mean() * 252), 0)
    many = before_it(own, [other, *(short._replace(trial=f"s{at}") for at in range(5))])
    assert many["left_out"] == 5
    assert [one["trial"] for one in many["left_out_files"]] == ["s0", "s1", "s2"]


@pytest.mark.proves("portfolio_strategy_lab.a_file_is_set_against_those_before_it")
@pytest.mark.parametrize("scorecard", [{}, kept([], [])], ids=["none-kept", "no-day"])
def test_a_scorecard_without_days_has_none_to_ask(scorecard: dict[str, Any]) -> None:
    assert led_days(scorecard) is None
