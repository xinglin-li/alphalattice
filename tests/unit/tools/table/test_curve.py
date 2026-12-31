"""What an account was worth by day, set beside the index: its arithmetic, and what is refused."""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace
from typing import Any, cast

import numpy as np
import pytest

from alphalattice.investment.portfolio_strategy_lab.reporting.strategy_lead import (
    lead,
    tries_borne,
)
from alphalattice.protocols.plugin_contract.readers import NotHeld, TableColumn, TableRows
from alphalattice.tools.table.work import answer

TEST_SOURCE = "src/alphalattice/tools/table/curve.py"
pytestmark = pytest.mark.proves("tools.a_curve_is_measured_and_never_judged")

EVERY = np.arange("2021-01-04", "2024-07-01", dtype="datetime64[D]")
SESSIONS = EVERY[np.is_busday(EVERY)]
RNG = np.random.default_rng(11)
MARKET = RNG.normal(0.0004, 0.01, len(SESSIONS))
OURS = MARKET + RNG.normal(0.0006, 0.004, len(SESSIONS))
WORTH = 10_000 * np.cumprod(1.0 + OURS)


def measured(
    days: Any,
    worth: Any,
    *,
    market: Any = MARKET,
    names: Any = None,
    open_to: Any = None,
    **asked: Any,
) -> dict[str, Any]:
    """What the step says of the points somebody handed over, the index as `market` has it, read
    to the last day that is open."""

    def file(_: str, **_how: Any) -> TableRows:
        columns = {
            "day": TableColumn(np.asarray(days, dtype="datetime64[D]"), known=None),
            "Equity": TableColumn(np.asarray(worth, dtype=float), None, hides=("told_by_file",)),
        }
        if names is not None:
            columns["symbol"] = TableColumn(np.asarray(names, dtype=object), known=None)
        return TableRows(columns, SESSIONS, {"from": "C:/seen.csv", "do": []}, None)

    def courses(names: Any, *, every: bool) -> tuple[SimpleNamespace, ...]:
        assert names == ["SPY"] and every, "one that is not held refuses the question"
        held = np.isfinite(market)
        if open_to is not None:
            held &= np.datetime64(open_to) >= SESSIONS
        level = np.cumprod(1.0 + np.asarray(market)[held])
        index = SimpleNamespace(sessions=SESSIONS[held], worth=level[:, None], open_to=open_to)
        return (index,)

    def never(*_asked: Any, **_how: Any) -> Any:
        raise AssertionError("a curve is no look at what came after a day")

    said = answer(
        rows_from="C:/seen.csv",
        table_rows=file,
        table_bars=never,
        courses=courses,
        table_look=never,
        table_factors=never,
        keep_table=never,
        say=lambda word, **_: word,
        session_after=never,
        steps=[{"do": "curve", "of": "Equity", **asked}],
    )
    [told] = cast(list[dict[str, Any]], said["found"])
    return told


def test_a_daily_curve_is_held_to_the_judges_own_arithmetic() -> None:
    """The lead, its error and the tries it would bear are those of a judged book of the same
    returns, and no word is given on it."""
    told = measured(SESSIONS, WORTH)
    ours = lead(OURS[1:], MARKET[1:])
    assert told["lead"]["value"] == pytest.approx(ours.yearly, rel=1e-4)
    assert told["lead"]["error"] == pytest.approx(ours.error, rel=1e-4)
    assert told["tries_borne"] == tries_borne(ours, len(OURS) - 1) > 1
    assert told["curve"]["return"] == pytest.approx(
        (WORTH[-1] / WORTH[0]) ** (252 / (len(OURS) - 1)) - 1, rel=1e-4
    )
    assert "word" not in told and "curve_borne" in told["in_words"]
    assert len(told["hides"]) == 4 and told["in_words"][-1] == "curve_asks"


def test_a_curve_by_the_month_says_nearly_what_its_days_say() -> None:
    """Its points stand a month apart, each at a month's calendar end: one that is no session is
    read at the close before it, and as many days are kept together as a daily curve's."""
    months = np.arange("2021-02", "2024-07", dtype="datetime64[M]").astype("datetime64[D]")
    ends = months - np.timedelta64(1, "D")
    at = np.searchsorted(SESSIONS, ends, side="right") - 1
    told, daily = measured(ends, WORTH[at]), measured(SESSIONS, WORTH)
    assert told["points"] == len(ends) and 20 < told["sessions_apart"] < 22
    assert told["last"] == str(SESSIONS[at[-1]]) and not np.is_busday(ends).all()
    assert told["lead"]["value"] == pytest.approx(daily["lead"]["value"], abs=0.03)
    assert 0.6 < told["lead"]["error"] / daily["lead"]["error"] < 1.7


def test_the_days_the_index_has_no_price_on_are_left_out_and_told() -> None:
    """A curve that begins before the prices held here is measured from their first day."""
    market = MARKET.copy()
    market[:300] = np.nan
    told = measured(SESSIONS, WORTH, market=market)
    assert (told["first"], told["points_left_out"]) == (str(SESSIONS[300]), 300)


def test_a_curve_too_short_to_tell_has_a_lead_of_its_days_and_no_tries() -> None:
    """Under two years no count of tries is said, and under one no yearly figure."""
    told = measured(SESSIONS[:200], WORTH[:200])
    assert (told["a_year"], told["tries_borne"]) == (False, None)
    assert told["curve"]["return"] == pytest.approx(WORTH[199] / WORTH[0] - 1, rel=1e-4)
    assert "curve_too_short" in told["in_words"]


@pytest.mark.parametrize(
    ("given", "code"),
    [
        pytest.param({"worth": OURS}, "table.curve_not_worth", id="returns"),
        pytest.param({"worth": np.cumsum(OURS)}, "table.curve_not_worth", id="a-curve-from-zero"),
        pytest.param({"market": MARKET * np.nan}, "table.curve_unpriced", id="no-price-here"),
        pytest.param(
            {"days": SESSIONS[:40], "worth": WORTH[:40]}, "analysis.too_few_days", id="few"
        ),
        pytest.param({"open_to": date(2020, 12, 31)}, "table.curve_closed", id="all-closed"),
        pytest.param(
            {"names": np.resize(["AAPL", "MSFT"], len(SESSIONS))}, "table.curve_not_one", id="names"
        ),
    ],
)
def test_what_is_no_curve_is_refused_by_name(given: dict[str, Any], code: str) -> None:
    """Each refusal names what to hand over instead."""
    with pytest.raises(NotHeld, match=code):
        measured(**{"days": SESSIONS, "worth": WORTH} | given)
