"""Which payouts of a source's list stand."""

from __future__ import annotations

from datetime import UTC, date, datetime
from types import SimpleNamespace

import pandas as pd
import pytest

from alphalattice.foundation.market_data_ops.sources import payouts
from alphalattice.foundation.market_data_ops.sources.payouts import Listed, Repeat

TEST_SOURCE = "src/alphalattice/foundation/market_data_ops/sources/payouts.py"
FIRST, AGAIN = date(2018, 7, 31), date(2018, 8, 9)
SPRING, AUTUMN = date(2018, 4, 30), date(2018, 10, 31)
PAIR = {FIRST: 0.4, AGAIN: 0.4}


@pytest.mark.proves("market_data_ops.only_a_payout_told_twice_is_left_out")
@pytest.mark.parametrize(
    ("paid", "told"),
    [
        (PAIR | {SPRING: 0.4, AUTUMN: 0.4}, {AGAIN: FIRST}),
        (PAIR | {SPRING: 0.4}, {AGAIN: FIRST}),
        (PAIR | {date(2018, 6, 29): 0.4, date(2018, 8, 31): 0.4}, {}),
        (PAIR | {SPRING: 0.4, date(2018, 9, 14): 0.4}, {}),
        (PAIR, {}),
        ({SPRING: 0.4, FIRST: 0.4, AGAIN: 0.5, AUTUMN: 0.4}, {}),
        ({SPRING: 0.4, FIRST: 0.4, date(2018, 8, 20): 0.4, AUTUMN: 0.4}, {}),
    ],
    ids=(
        "between two quarters",
        "the newest payout",
        "in a month's rhythm",
        "another soon after",
        "nothing else known",
        "another amount",
        "three weeks on",
    ),
)
def test_a_payout_is_told_twice_only_out_of_its_payers_rhythm(paid, told) -> None:
    """One of the same amount within days is the first again where the payer pays by the quarter."""
    assert payouts.told_twice(paid) == told


def _frame(amounts: dict[date, float], adjusted: list[float]) -> pd.DataFrame:
    days = [SPRING, FIRST, date(2018, 8, 1), AGAIN, AUTUMN]
    return pd.DataFrame(
        {"Dividends": [amounts.get(day, 0.0) for day in days], "Adj Close": adjusted},
        index=pd.to_datetime(days).tz_localize("America/New_York"),
    )


@pytest.mark.proves("market_data_ops.only_a_payout_told_twice_is_left_out")
@pytest.mark.parametrize("unit", [1.0, 100.0], ids=["in its prices' unit", "in pounds"])
def test_a_payout_the_library_dropped_comes_back_with_its_adjustment(unit: float) -> None:
    """At the unit of the one the library kept, and with every earlier adjusted close."""
    june = date(2018, 7, 2)
    listed = Listed(
        paid={june: 0.4} | PAIR, left={june: 0.99, FIRST: 0.98, AGAIN: 1.0 - 0.05 / unit}
    )
    found, left_out = payouts.as_listed(
        _frame({FIRST: 0.4 * unit}, [98.0, 100.0, 100.0, 100.0, 100.0]), listed
    )
    assert found["Dividends"].tolist() == pytest.approx([0.0, 0.4 * unit, 0.0, 0.4 * unit, 0.0])
    assert found["Adj Close"].tolist() == pytest.approx([93.1, 95.0, 95.0, 100.0, 100.0])
    assert left_out == {}


@pytest.mark.proves("market_data_ops.only_a_payout_told_twice_is_left_out")
def test_a_payout_told_twice_takes_nothing_off_the_earlier_prices() -> None:
    """Where the library let it stand; the payout it repeats is told with it."""
    listed = Listed(paid={SPRING: 0.4} | PAIR, left={SPRING: 0.99, FIRST: 0.98, AGAIN: 0.95})
    found, left_out = payouts.as_listed(
        _frame({SPRING: 0.4} | PAIR, [93.1, 95.0, 95.0, 100.0, 100.0]), listed
    )
    assert found["Dividends"].tolist() == [0.4, 0.4, 0.0, 0.0, 0.0]
    assert found["Adj Close"].tolist() == pytest.approx([98.0, 100.0, 100.0, 100.0, 100.0])
    assert left_out == {FIRST: Repeat(AGAIN, 0.4)}


@pytest.mark.proves("market_data_ops.only_a_payout_told_twice_is_left_out")
@pytest.mark.parametrize("kept", [FIRST, AGAIN], ids=["the first", "the second"])
def test_a_payout_left_out_is_named_in_its_prices_unit(kept: date) -> None:
    """The source lists it in pounds beside prices in pence, as the one the library kept shows."""
    listed = Listed(paid={SPRING: 0.4} | PAIR, left=dict.fromkeys((SPRING, FIRST, AGAIN), 0.99))
    frame = _frame({SPRING: 40.0, kept: 40.0}, [98.0, 99.0, 99.0, 100.0, 100.0])
    assert payouts.as_listed(frame, listed)[1] == {FIRST: Repeat(AGAIN, 40.0)}


@pytest.mark.proves("market_data_ops.only_a_payout_told_twice_is_left_out")
def test_a_payouts_record_names_the_one_that_repeats_it() -> None:
    """The name reads back as it was written, and an ordinary record names none."""
    repeat = Repeat(AGAIN, 0.1 + 0.2)
    assert payouts.named_in(payouts.naming(repeat)) == repeat
    assert payouts.named_in(payouts.naming(None)) is None


@pytest.mark.proves("market_data_ops.only_a_payout_told_twice_is_left_out")
def test_a_charts_payouts_are_heard_with_what_each_takes_off_the_prices_before_it() -> None:
    """One on its first day too, which takes off nothing here; one on a day with no close, by the
    next that has one. A payout of nought is none."""
    days = [FIRST, date(2018, 8, 1), AGAIN, date(2018, 8, 10), date(2018, 8, 13)]
    stamps = [datetime(one.year, one.month, one.day, 14, tzinfo=UTC).timestamp() for one in days]
    paid = zip(stamps, (0.4, 0.0, 0.4), strict=False)
    chart = {
        "timestamp": stamps,
        "meta": {"exchangeTimezoneName": "America/New_York"},
        "events": {"dividends": {str(at): {"date": at, "amount": sum_} for at, sum_ in paid}},
        "indicators": {
            "quote": [{"close": [100.0, 100.0, None, 50.0, 50.0]}],
            "adjclose": [{"adjclose": [98.0, 98.0, None, 50.0, 50.0]}],
        },
    }
    listed = Listed()
    listed.hear({"chart": {"result": [chart]}})
    assert listed == Listed(paid={FIRST: 0.4, AGAIN: 0.4}, left={FIRST: 1.0, AGAIN: 0.98})


@pytest.mark.proves("market_data_ops.only_a_payout_told_twice_is_left_out")
@pytest.mark.parametrize(
    "document",
    [None, {}, {"chart": {"result": None}}, SimpleNamespace()],
    ids=("nothing", "empty", "no answer", "another thing"),
)
def test_what_is_no_chart_lists_no_payout(document: object) -> None:
    """Then the library's answer stands as it is."""
    listed = Listed()
    listed.hear(document)
    assert listed == Listed()


@pytest.mark.proves("market_data_ops.only_a_payout_told_twice_is_left_out")
@pytest.mark.parametrize(
    ("found", "held", "whole"),
    [
        ({FIRST: 0.4, AGAIN: 0.4}, {SPRING: 0.4, FIRST: 0.4}, True),
        ({AGAIN: 0.4}, {SPRING: 0.4, FIRST: 0.4}, True),
        ({FIRST: 0.4, AGAIN: 0.4}, {FIRST: 0.4, AGAIN: 0.4}, False),
        ({AUTUMN: 0.4}, {SPRING: 0.4, FIRST: 0.4}, False),
        ({FIRST: 0.4, AGAIN: 0.5}, {SPRING: 0.4, FIRST: 0.4}, False),
    ],
    ids=(
        "the second is new",
        "the first stands before these days",
        "both are held",
        "one alone",
        "another amount",
    ),
)
def test_a_new_close_pair_in_a_few_days_is_left_to_the_whole_history(found, held, whole) -> None:
    """Those days do not hold the payer's rhythm, so nothing is decided there."""
    events = [
        [
            SimpleNamespace(action_kind="CASH_DIVIDEND", effective_date=day, cash_amount=amount)
            for day, amount in paid.items()
        ]
        for paid in (found, held)
    ]
    assert payouts.new_close_pair(*events) is whole
