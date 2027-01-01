"""A person's own file in place of a name: what is read of it, what is refused, and that each
figure the five questions give of it is the one its rows were made with."""

from __future__ import annotations

from datetime import date
from typing import Any

import numpy as np
import pytest

from alphalattice.protocols.plugin_contract.readers import Course, NotHeld, TableColumn
from alphalattice.tools.compare.work import answer as compare
from alphalattice.tools.foretell.work import answer as foretell
from alphalattice.tools.gap.work import answer as gap
from alphalattice.tools.look.work import TRADED
from alphalattice.tools.look.work import answer as look
from alphalattice.tools.relate.work import answer as relate
from alphalattice.tools.table.own import own_days

TEST_SOURCE = "src/alphalattice/tools/table/own.py"
pytestmark = pytest.mark.proves("tools.a_persons_file_stands_where_a_name_does")

EVERY = np.arange("2019-12-02", "2025-01-01", dtype="datetime64[D]")
SESSIONS = EVERY[np.is_busday(EVERY)]
DAYS = SESSIONS[np.datetime64("2020-01-02") <= SESSIONS]
RNG = np.random.default_rng(7)
MOVES = RNG.normal(0.0004, 0.01, len(DAYS) - 1)
OTHER = 0.0003 + 1.5 * MOVES + RNG.normal(0, 0.006, len(DAYS) - 1)
PRICE = 100 * np.r_[1, np.cumprod(1 + MOVES)]
SHOP = 50 * np.r_[1, np.cumprod(1 + OTHER)]
VOLUME = RNG.integers(1_000_000, 2_000_000, len(DAYS)).astype(float)


def _table(days: Any = DAYS, **columns: Any) -> dict[str, TableColumn]:
    held = {"day": np.asarray(days)} | {
        name.replace("_", " "): np.asarray(one) for name, one in columns.items()
    }
    return {name: TableColumn(one, None) for name, one in held.items()}


def _of(columns: dict[str, TableColumn], *parts: str) -> Any:
    return own_days(columns, parts, SESSIONS, asked="mine.csv")


def _course(name: str, columns: dict[str, TableColumn], *parts: str) -> Course:
    own = _of(columns, *parts)
    blank = np.full(len(own.sessions), np.nan)
    more = {"price": own.price, "traded": own.traded, "listed": False, "own": own.read}
    return Course(name, "FILE", name, "CLOSE", own.sessions, own.worth[:, None], blank, **more)


def _say(key: str, **_: object) -> str:
    return key


ONE = _course("lin.csv", _table(open=PRICE, high=PRICE, low=PRICE, close=PRICE, volume=VOLUME))
TWO = _course("shop.csv", _table(Price=SHOP))


def _nothing(*_: object, **__: object) -> Any:
    raise AssertionError("nothing of a file is read back or kept")


def test_what_it_did_and_how_it_moves_is_what_its_rows_say():
    told = look(
        names=["x"], say=_say, courses=lambda _: (ONE,), book_now=_nothing, last_filings=_nothing
    )
    found = {name: one.value for name, one in told.subjects[0].figures.items()}
    year = MOVES[-252:]
    assert found["return"] == pytest.approx(PRICE[-1] / PRICE[-253] - 1)
    assert found["volatility_annualized"] == pytest.approx(year.std(ddof=1) * 252**0.5)
    assert found["last_day"] == pytest.approx(MOVES[-1])
    assert found["last_day_stands"] == pytest.approx((MOVES[-1] >= MOVES).mean(), abs=1e-3)
    assert found["volatility_21_sessions"] == pytest.approx(MOVES[-21:].std(ddof=1) * 252**0.5)
    assert found["traded_a_day"] == pytest.approx((PRICE * VOLUME)[-TRADED:].mean())
    months = DAYS.astype("datetime64[M]")
    ends = PRICE[np.flatnonzero(months[1:] != months[:-1])]
    assert found["worst_month"] == pytest.approx((ends[1:] / ends[:-1] - 1).min())


def test_two_files_are_set_beside_each_other_as_two_names_are():
    told = compare(names=["x", "y"], say=_say, courses=lambda *_, **__: (ONE, TWO))
    lead = told.subjects[1].figures["lead_a_year"]
    assert lead.value == pytest.approx((OTHER - MOVES).mean() * 252)
    assert told.subjects[1].facts["verdict"] == "not told apart"


def test_beside_a_record_by_the_month_a_name_is_told_by_its_own_months():
    """The lead, its error and the volatility of the months, worked out here from the months' own
    ends; and the rows of a day give what they gave."""
    month = DAYS.astype("datetime64[M]")
    ends = np.r_[np.flatnonzero(month[1:] != month[:-1]), len(DAYS) - 1]
    record = _course("record.csv", _table(DAYS[ends], nav=SHOP[ends]))
    told = compare(names=["x", "y"], say=_say, courses=lambda *_, **__: (ONE, record))
    ours, theirs = (one[ends][1:] / one[ends][:-1] - 1 for one in (PRICE, SHOP))
    figures = told.subjects[1].figures
    apart = (ends[-1] - ends[0]) / len(ours)
    assert figures["lead_a_year"].value == pytest.approx((theirs - ours).mean() * 252 / apart)
    error = (theirs - ours).std() / len(ours) ** 0.5 * 252 / apart
    assert figures["lead_a_year"].error == pytest.approx(error)
    assert figures["return"].value == pytest.approx(np.prod(1 + theirs[-12:]) - 1)
    swing = theirs[-12:].std(ddof=1) * (252 / apart) ** 0.5
    assert figures["volatility_annualized"].value == pytest.approx(swing)
    assert (figures["lead_a_year"].count, "by_rows" in told.deceives) == (len(ours), True)
    assert told.subjects[1].facts["verdict"] == "not told apart"


def test_how_one_moves_with_another_is_the_slope_it_was_made_with():
    told = relate(names=["y", "x"], say=_say, courses=lambda *_, **__: (TWO, ONE))
    beside = told.subjects[1].figures
    assert beside["correlation"].value == pytest.approx(
        np.corrcoef(MOVES[-252:], OTHER[-252:])[0, 1]
    )
    assert beside["slope_alone"].value == pytest.approx(1.5, abs=3 * beside["slope_alone"].error)


def test_on_the_markets_worst_days_a_file_is_told_by_its_own_moves():
    market = Course("SPY", "INDEX", "SPY", "CLOSE", DAYS, ONE.worth, ONE.worth[:, 0])
    told = relate(names=["y"], say=_say, courses=lambda *_, **__: (TWO, market))
    worst = np.argsort(MOVES[-252:], kind="stable")[:13]
    assert told.subjects[1].figures["on_its_worst_days"].value == pytest.approx(
        OTHER[-252:][worst].mean()
    )


@pytest.mark.parametrize(("ahead", "spans"), [("day", 1), ("month", 21)])
def test_its_range_holds_as_often_as_it_says_and_none_of_it_is_kept(ahead, spans):
    told = foretell(
        names=["x"],
        say=_say,
        courses=lambda _: (ONE,),
        said_ranges=_nothing,
        session_after=lambda day, count: date.fromordinal(day.toordinal() + count),
        keep=_nothing,
        ahead=ahead,
    )
    figures, facts = told.subjects[0].figures, told.subjects[0].facts
    swing = figures["volatility_over_the_span"].value
    assert swing == pytest.approx(0.01 * spans**0.5, rel=0.25)
    assert figures["low"].value == pytest.approx(-1.28 * swing, rel=0.3)
    assert figures["held_before"].value == pytest.approx(0.8, abs=0.15)
    assert figures["traded_middle"].value == pytest.approx(PRICE[-1] * 1.5e6, rel=0.2)
    assert facts["kept"] is False
    assert "begun" not in told.deceives


def test_a_file_that_ended_earlier_moves_no_other_things_day():
    earlier = _course("old.csv", _table(DAYS[:600], close=PRICE[:600]))
    share = Course("A", "SHARE", "A", "CLOSE", DAYS, TWO.worth, TWO.index, market=DAYS[-1].item())
    told = foretell(
        names=["x", "A"],
        say=_say,
        courses=lambda _: (earlier, share),
        said_ranges=lambda _: (),
        session_after=lambda day, count: date.fromordinal(day.toordinal() + count),
        keep=lambda said: said,
    )
    assert [one.figures["low"].last for one in told.subjects] == [
        DAYS[599].item(),
        DAYS[-1].item(),
    ]


def test_the_ratio_and_the_half_time_of_a_pair_are_those_planted():
    drift = np.zeros(len(DAYS))
    noise = np.random.default_rng(5).normal(0, 0.01, len(DAYS))
    for row in range(1, len(DAYS)):
        drift[row] = 0.9 * drift[row - 1] + noise[row]
    pair = _course("pair.csv", _table(close=np.exp(0.5 + 0.8 * np.log(PRICE) + drift)))
    told = gap(
        pair=["p", "x"], say=_say, courses=lambda *_, **__: (pair, ONE), pair_look=lambda _: 1
    )
    assert told.subjects[0].figures["ratio"].value == pytest.approx(0.8, abs=0.05)
    half = told.subjects[0].facts["half_time"]
    assert half["low"] < np.log(0.5) / np.log(0.9) < half["high"]
    assert told.subjects[0].facts["verdict"] == "returns"


def test_a_close_with_its_dividends_is_the_course_and_the_traded_close_its_price():
    paid = PRICE * np.linspace(0.8, 1.0, len(DAYS))
    own = _of(_table(Close=PRICE, Adj_Close=paid, Volume=VOLUME))
    assert own.worth == pytest.approx(paid / paid[0])
    assert own.price == pytest.approx(PRICE)
    assert own.traded == pytest.approx(PRICE * VOLUME)
    assert (own.read["column"], own.read["read_as"]) == ("Adj Close", "PRICE_WHOLE")


def test_returns_in_per_cent_begin_the_day_before_and_a_benchmark_is_left_out_with_why():
    own = _of(_table(DAYS[1:], strategy_return=100 * OTHER, benchmark=MOVES))
    assert own.worth == pytest.approx(SHOP / SHOP[0])
    assert (own.read["read_as"], own.read["first"]) == ("RETURN_PERCENT", str(DAYS[0]))
    assert own.read["left_out"] == [{"column": "benchmark", "why": "BESIDE"}]


def test_money_written_as_text_is_read_and_a_missing_day_stays_empty():
    kept = np.r_[0:10, 11:30]
    text = np.array([f"${one:,.2f}" for one in 100 * PRICE[kept]], dtype=object)
    own = _of(_table(DAYS[kept], close=text))
    assert np.isnan(own.worth[10])
    assert own.worth[29] == pytest.approx(PRICE[29] / PRICE[0], abs=1e-5)


def test_a_symbol_picks_its_own_rows():
    both = _table(np.r_[DAYS, DAYS], close=np.r_[PRICE, SHOP])
    names = np.array(["AAA"] * len(DAYS) + ["BBB"] * len(DAYS), dtype=object)
    both["symbol"] = TableColumn(names, None)
    assert _of(both, "bbb").price == pytest.approx(SHOP)
    with pytest.raises(NotHeld, match=r"analysis\.file_of_symbols") as refused:
        _of(both)
    assert refused.value.said["symbols"] == ["AAA", "BBB"]


@pytest.mark.parametrize(
    ("columns", "parts", "code"),
    [
        ({"AAA": PRICE, "BBB": SHOP}, (), "analysis.file_of_several"),
        ({"note": ["a"] * len(DAYS)}, (), "analysis.file_without_a_course"),
        ({"note": ["a"] * len(DAYS)}, ("note",), "analysis.file_not_numbers"),
        ({"close": PRICE}, ("clse",), "analysis.file_part_unknown"),
        ({"close": PRICE - 100}, (), "table.curve_not_worth"),
    ],
    ids=["several", "none", "words", "no_such_column", "no_worth"],
)
def test_what_cannot_be_read_is_refused_with_the_files_own_columns(columns, parts, code):
    with pytest.raises(NotHeld) as refused:
        _of(_table(**columns), *parts)
    assert str(refused.value) == code
    if code != "analysis.file_not_numbers" and code.startswith("analysis"):
        assert refused.value.said["columns"] == [*columns]


def test_a_file_with_no_days_says_so_with_its_columns():
    with pytest.raises(NotHeld, match=r"analysis\.file_without_days") as refused:
        _of({"close": TableColumn(PRICE, None)})
    assert refused.value.said["columns"] == ["close"]


def test_returns_that_could_be_shares_or_per_cent_are_settled_by_one_word():
    either = _table(DAYS[1:], strategy=OTHER * 6)
    with pytest.raises(NotHeld, match=r"analysis\.file_two_readings") as refused:
        _of(either)
    assert {"as_shares", "in_per_cent"} <= refused.value.said.keys()
    assert _of(either, "share").read["read_as"] == "RETURN"
    assert _of(either, "percent").read["read_as"] == "RETURN_PERCENT"


MONTHS = np.flatnonzero(np.diff(DAYS.astype("datetime64[M]").astype(int), append=0) != 0)
"""The last session of each month."""


def _statement(words: dict[int, tuple[str, float]], *, newest_first: bool = False) -> Any:
    """A broker's statement of an account that grew as `SHOP` did: a line a month's end, and a line
    for each flow (its word and amount) in the month after so many ends."""
    held, lines = 1000.0, []
    for at, end in enumerate(MONTHS):
        if at:
            held *= SHOP[end] / SHOP[MONTHS[at - 1]]
        lines.append((DAYS[end], "month end", 0.0, held))
        if at in words:
            word, amount = words[at]
            held += amount
            lines.append((DAYS[end + 1], word, amount, held))
    if newest_first:
        lines.reverse()
    days, what, amount, worth = zip(*lines, strict=True)
    of = {"what": np.array(what, dtype=object), "amount": amount, "account_value": worth}
    return _table(np.array(days, dtype="datetime64[D]"), **of)


@pytest.mark.parametrize(
    ("words", "newest_first"),
    [
        ({3: ("deposit", 1900.0), 20: ("withdrawal", -700.0)}, False),
        ({3: ("ACH deposit", 1900.0), 20: ("Transfer in from old broker", 9000.0)}, True),
        ({3: ("存入", 1900.0), 20: ("提现", -700.0)}, False),
    ],
    ids=["english", "newest_first", "chinese"],
)
def test_money_put_in_and_taken_out_is_no_gain_and_no_loss(words, newest_first):
    """An account's own return, whatever came and went: the course it was made with."""
    own = _of(_statement(words, newest_first=newest_first))
    held = own.worth[np.isfinite(own.worth)]
    assert held[1:] / held[:-1] == pytest.approx(SHOP[MONTHS][1:] / SHOP[MONTHS][:-1])
    assert own.read["a_row_is"] == "MONTH"
    assert own.read["flows"]["days"] == 2


def test_a_dividend_and_a_fee_are_the_accounts_own():
    words = {3: ("dividend", 30.0), 8: ("custody fee", -12.0), 20: ("deposit", 1900.0)}
    own = _of(_statement(words))
    held = own.worth[np.isfinite(own.worth)]
    assert own.read["flows"]["days"] == 1
    assert held[-1] / held[0] > SHOP[MONTHS[-1]] / SHOP[MONTHS[0]]


def test_a_flow_of_which_no_amount_is_told_is_refused_with_its_line():
    told = _statement({3: ("deposit", 1900.0)})
    del told["amount"]
    with pytest.raises(NotHeld, match=r"table\.flows_unread") as refused:
        _of(told)
    assert refused.value.said["line"] == "deposit"


FLOWS = np.where(np.arange(len(DAYS)) == 300, 40.0, 0.0)
HELD = SHOP + 40.0 * np.where(np.arange(len(DAYS)) >= 300, SHOP / SHOP[300], 0.0)
"""An account that grew as `SHOP` did, with 40 put in at the close of one day."""


@pytest.mark.parametrize(
    "told",
    [
        {"net_cash_flow": FLOWS},
        {"deposits": FLOWS},
        {"deposits": FLOWS, "net_cash_flow": FLOWS},
        {"deposits": FLOWS * 1.1, "withdrawals": FLOWS / 10, "net_flow": FLOWS},
    ],
    ids=["net", "gross", "net_beside_gross", "both_ways"],
)
def test_a_payment_told_in_two_columns_is_left_aside_once(told):
    own = _of(_table(equity=HELD, **told))
    said, true = own.read["flows"], SHOP / SHOP[0]
    assert own.worth == pytest.approx(true)
    both = "withdrawals" in told
    assert said["paid_after_its_move"] == pytest.approx(true[-1] - 1, abs=1e-6)
    assert own.read["flows"]["put_in"] == (44.0 if both else 40.0)
    assert own.read["flows"]["taken_out"] == (4.0 if both else 0.0)


@pytest.mark.parametrize(
    ("columns", "code"),
    [
        ({"equity": HELD, "deposits": FLOWS, "net_flow": FLOWS * 2}, "flows_twice"),
        ({"equity": np.where(FLOWS > 0, np.nan, HELD), "deposits": FLOWS}, "flow_without_worth"),
        (
            {
                "equity": np.where(FLOWS > 0, np.nan, SHOP),
                "deposits": FLOWS * 10,
                "withdrawals": FLOWS * 10,
            },
            "flow_without_worth",
        ),
        ({"equity": HELD, "deposits": -FLOWS}, "flows_unfit"),
    ],
    ids=["disagree", "no_worth_that_day", "as_much_out_as_in_that_day", "wrong_sign"],
)
def test_a_payment_that_cannot_be_placed_is_refused(columns, code):
    with pytest.raises(NotHeld, match=rf"table\.{code}"):
        _of(_table(**columns))


def test_a_payment_on_the_day_of_another_line_is_taken_from_what_the_day_ended_at():
    told = _statement({3: ("deposit", 1900.0)})
    days = told["day"].values.copy()
    days[4] = days[3]  # the deposit's line on the day of the month's own
    told["day"] = TableColumn(days, None)
    own = _of(told)
    held = own.worth[np.isfinite(own.worth)]
    assert held[1:] / held[:-1] == pytest.approx(SHOP[MONTHS][1:] / SHOP[MONTHS][:-1])


def test_a_worth_that_leaps_with_no_payment_told_says_the_day():
    assert _of(_table(equity=HELD)).read["leaps"] == [str(DAYS[300])]
    assert "leaps" not in _of(_table(equity=SHOP)).read


def test_an_account_is_what_its_comparison_speaks_of():
    """The two rates and how far apart they are, then the mean the test is of, both from the
    account's side."""
    record = _course("record.csv", _statement({3: ("deposit", 1900.0)}))

    def say(key: str, **slots: object) -> str:
        return " ".join([key, *map(str, slots.values())])

    told = compare(names=["record.csv", "x"], say=say, courses=lambda *_, **__: (record, ONE))
    ours, theirs = (one.figures["return_a_year"].value for one in told.subjects)
    assert ("rates_ahead" if ours > theirs else "rates_behind") in told.sentence
    mean = told.subjects[1].figures["lead_a_year"].value
    assert ("mean_behind" if mean > 0 else "mean_ahead") in told.sentence


@pytest.mark.parametrize(
    ("name", "asked"),
    [
        ("paid_from_my_bank_account", "a.csv"),
        ("amount", "a.csv"),
        ("total", "adviser_invoices.csv"),
    ],
)
def test_a_list_of_invoices_is_never_what_an_account_was_worth(name, asked):
    bills = _table(**{name: 200 + SHOP / 10})
    with pytest.raises(NotHeld, match=r"analysis\.file_of_payments"):
        own_days(bills, (), DAYS, asked=asked)
    assert own_days(bills, ("worth",), DAYS, asked=asked).read["read_as"] == "WORTH"


@pytest.mark.parametrize("name", ["account_value", "value_after_fees", "strategy_net_of_costs"])
def test_what_is_told_after_what_was_paid_is_still_the_account(name):
    assert own_days(_table(**{name: SHOP}), (), DAYS, asked="a.csv").read["read_as"] == "WORTH"


@pytest.mark.parametrize("amount", [np.nan, np.inf], ids=["blank", "no_number"])
def test_a_deposit_with_no_amount_on_its_line_is_refused(amount):
    with pytest.raises(NotHeld, match=r"table\.flows_unread"):
        _of(_statement({3: ("deposit", 1900.0), 5: ("deposit", amount)}))


def _paid(first: float, last: float, **columns: Any) -> dict[str, Any]:
    """What is said of the money moved in an account of six quiet days, its worth from `first` to
    `last` on the third."""
    worth = [first, first, last, last, last, last]
    return dict(_of(_table(DAYS[:6], **{"account_value": worth, **columns})).read["flows"])


def _readings(said: dict[str, Any]) -> list[Any]:
    return [said["paid_before_its_move"], said["paid_after_its_move"]]


def test_a_payment_is_worked_before_its_rows_move_and_after_it():
    """100, with 100 paid in and 220 at the close: 10% or 20%, by which came first. The file does
    not say, and by day the verdict beside another thing is asked of both."""
    deposit = [0.0, 0.0, 100.0, 0.0, 0.0, 0.0]
    said = _paid(100.0, 220.0, deposit=deposit)
    assert _readings(said) == pytest.approx([0.10, 0.20]) and "doubt" not in said
    columns = _table(DAYS[:6], account_value=[100.0, 100.0, *[220.0] * 4], deposit=deposit)
    for before, came in ((True, 1.10), (False, 1.20)):
        own = own_days(columns, (), SESSIONS, asked="mine.csv", before=before)
        assert own.worth[-1] == pytest.approx(came)


def test_an_account_not_valued_every_trading_day_leaves_a_payments_step_open():
    """The same payment between two worths a week apart: figures, and nothing to judge by."""
    weeks = DAYS[:60:5]
    worth = [100.0, 100.0, *[220.0] * (len(weeks) - 2)]
    deposit = [0.0, 0.0, 100.0, *[0.0] * (len(weeks) - 3)]
    said = _of(_table(weeks, account_value=worth, deposit=deposit)).read["flows"]
    assert _readings(said) == pytest.approx([0.10, 0.20]) and said["doubt"] == {"why": "HOUR"}


def test_a_column_and_lines_that_tell_other_payments_are_both_named():
    """A deposit stands in the column and a withdrawal on a line alone: none of it is lost."""
    what = ["", "", "", "", "withdrawal", ""]
    amount, deposit = [0.0, 0.0, 0.0, 0.0, 500.0, 0.0], [0.0, 0.0, 100.0, 0.0, 0.0, 0.0]
    worth = [1000.0, 1000.0, 1100.0, 1100.0, 600.0, 600.0]
    columns = _table(DAYS[:6], account_value=worth, deposit=deposit, what=what, amount=amount)
    doubt = _of(columns).read["flows"]["doubt"]
    assert doubt["why"] == "SOURCES" and doubt["days"] == [str(DAYS[2]), str(DAYS[4])]
    assert (doubt["counted"], doubt["other"], doubt["apart"]) == (["what"], ["deposit"], 600.0)
    same = _table(
        DAYS[:6],
        account_value=[1000.0, 1000.0, *[1100.0] * 4],
        deposit=deposit,
        what=["", "", "deposit", "", "", ""],
        amount=deposit,
    )
    assert "doubt" not in _of(same).read["flows"]


@pytest.mark.parametrize(
    ("columns", "account"),
    [
        ({"deposit_eur": [0.0, 0.0, 90.0, 0.0, 0.0, 0.0]}, None),
        (
            {
                "what": ["", "", "deposit", "", "", ""],
                "amount": [0.0, 0.0, 90.0, 0.0, 0.0, 0.0],
                "currency": ["USD", "USD", "EUR", "USD", "USD", "USD"],
            },
            "USD",
        ),
    ],
    ids=["a_columns_name", "a_column_of_currencies"],
)
def test_a_payment_in_another_currency_is_named_and_no_rate_is_guessed(columns, account):
    """1,000 dollars rose to 1,100 by a deposit of 90 euros worth 100: nothing was made."""
    said = _paid(1000.0, 1100.0, **columns)
    doubt = said["doubt"]
    assert (doubt["why"], doubt["account"]) == ("CURRENCY", account)
    assert doubt["payments"] == [{"day": str(DAYS[2]), "currency": "EUR", "amount": 90.0}]


def test_a_payment_in_the_accounts_own_currency_is_left_aside():
    deposit = [0.0, 0.0, 100.0, 0.0, 0.0, 0.0]
    columns = _table(
        DAYS[:6], account_value_usd=[1000.0, 1000.0, *[1100.0] * 4], deposit_usd=deposit
    )
    own = _of(columns)
    assert "doubt" not in own.read["flows"] and own.worth[-1] == pytest.approx(1.0)


def test_the_same_net_of_other_sums_leaves_the_return_and_names_the_sums():
    """100 in by the column; 200 in and 100 out by the lines of the same day."""
    days = np.r_[DAYS[:3], DAYS[2], DAYS[3:6]]
    told = _table(
        days,
        account_value=[1000.0, 1000.0, 1200.0, 1100.0, 1100.0, 1100.0, 1100.0],
        deposit=[0.0, 0.0, 100.0, 0.0, 0.0, 0.0, 0.0],
        what=["", "", "deposit", "withdrawal", "", "", ""],
        amount=[0.0, 0.0, 200.0, 100.0, 0.0, 0.0, 0.0],
    )
    own = _of(told)
    said = own.read["flows"]
    assert "doubt" not in said and own.worth[-1] == pytest.approx(1.0)
    assert (said["put_in"], said["taken_out"]) == (200.0, 100.0), "from the lines, which have each"
    sums = {"days": [str(DAYS[2])], "columns": [100.0, 0.0], "lines": [200.0, 100.0]}
    assert said["gross_apart"] == sums


def test_a_currency_nobody_listed_is_still_another_one():
    currency = ["USD", "USD", "XAF", "USD", "USD", "USD"]
    deposit = [0.0, 0.0, 100.0, 0.0, 0.0, 0.0]
    doubt = _paid(1000.0, 1100.0, deposit=deposit, currency=currency)["doubt"]
    assert (doubt["account"], doubt["payments"][0]["currency"]) == ("USD", "XAF")
    all_of_it = _of(_table(DAYS[:6], balance=[1.0, 1.1] * 3, currency=["XAF"] * 6), "worth")
    assert all_of_it.read["currency"] == "XAF" and "flows" not in all_of_it.read


def test_only_the_days_asked_about_leave_a_return_open():
    """A payment after the last day asked is not read; one before the first leaves no doubt."""
    deposit = [0.0, 0.0, 100.0, 0.0, 0.0, 0.0]
    columns = _table(
        DAYS[:6], account_value=[100.0, 101.0, 220.0, 222.0, 224.0, 226.0], deposit=deposit
    )

    def asked(**days: Any) -> Any:
        own = own_days(columns, (), SESSIONS, asked="mine.csv", **days)
        assert own.sessions[-1] == DAYS[5], "the file is known to go on"
        return own.read.get("flows")

    before, after = asked(until=DAYS[1].item()), asked(since=DAYS[2].item())
    assert before is None or "doubt" not in before
    assert "doubt" not in after and (after["first"], after["last"]) == (str(DAYS[2]), str(DAYS[5]))
    assert _readings(after) == pytest.approx([226 / 220 - 1] * 2, abs=1e-6)
    assert _readings(asked())[0] != _readings(asked())[1]


def test_two_readings_that_end_at_one_return_still_went_there_by_other_days():
    """Up a tenth or a fifth on one day, down by as much more on the next: one return over the
    two, and another average and another luck beside anything."""
    paid = [0.0, 100.0, 220.0, 0.0, 0.0, 0.0]
    worth = [100.0, 220.0, *[440 * 12 / 13] * 4]
    said = _of(_table(DAYS[:6], account_value=worth, deposit=paid)).read["flows"]
    before, after = _readings(said)
    assert before == pytest.approx(after, abs=1e-6) and said["moves_apart"] > 0.1
    weeks = _of(_table(DAYS[:30:5], account_value=worth, deposit=paid)).read["flows"]
    assert weeks["doubt"] == {"why": "HOUR"}


@pytest.mark.parametrize("why", ["currency", "sources", "hour", "twice", "unread"])
def test_a_payment_before_the_first_day_asked_leaves_nothing_open(why):
    """The account stood at 150 by the day asked from, whatever was paid in before."""
    paid = {"deposit": [0.0, 50.0, 0.0, 0.0, 0.0, 0.0]}
    if why == "currency":
        paid["currency"] = ["USD", "EUR", "USD", "USD", "USD", "USD"]
    if why == "sources":
        paid |= {"what": ["", "deposit", "", "", "", ""], "amount": [0.0, 30.0, 0.0, 0.0, 0.0, 0.0]}
    if why == "twice":
        paid["net_flow"] = [0.0, 30.0, 0.0, 0.0, 0.0, 0.0]
    if why == "unread":
        paid = {"what": ["", "deposit", "", "", "", ""]}
    worth = [100.0, 150.0, 150.0, 153.0, 156.0, 165.0]
    columns = _table(DAYS[:6], account_value=worth, **paid)
    own = own_days(columns, (), SESSIONS, asked="mine.csv", since=DAYS[2].item())
    assert "flows" not in own.read and own.worth[-1] == pytest.approx(1.10)
    assert (own.sessions[0], own.read["first"]) == (DAYS[2], str(DAYS[2]))
    assert own.read["rows"] == 4
    if why in {"twice", "unread"}:
        with pytest.raises(NotHeld, match=rf"table\.flows_{why}"):
            own_days(columns, (), SESSIONS, asked="mine.csv")
        return
    whole = own_days(columns, (), SESSIONS, asked="mine.csv").read["flows"]
    assert why == "hour" or whole["doubt"]["why"] == why.upper()
