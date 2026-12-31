"""What an account was worth by day, or returned, set beside the index: how its file is read, its
arithmetic, its conclusion, and what is refused."""

from __future__ import annotations

import json
from importlib.resources import files
from types import SimpleNamespace
from typing import Any, cast

import numpy as np
import pytest

from alphalattice.capabilities.validation.chance import bar
from alphalattice.foundation.data_layer.account_columns import accounts
from alphalattice.investment.portfolio_strategy_lab.reporting.strategy_lead import (
    lead,
    tries_borne,
)
from alphalattice.protocols.plugin_contract.readers import NotHeld, TableColumn, TableRows
from alphalattice.tools.table import curve
from alphalattice.tools.table.curve import by_luck
from alphalattice.tools.table.work import answer

TEST_SOURCE = "src/alphalattice/tools/table/curve.py"
pytestmark = pytest.mark.proves("tools.a_curve_is_measured_and_never_judged")

EVERY = np.arange("2021-01-04", "2024-07-01", dtype="datetime64[D]")
SESSIONS = EVERY[np.is_busday(EVERY)]
RNG = np.random.default_rng(11)
MARKET = RNG.normal(0.0004, 0.01, len(SESSIONS))
OURS = MARKET + RNG.normal(0.0006, 0.004, len(SESSIONS))
WORTH = 10_000 * np.cumprod(1.0 + OURS)
WORDS = json.loads((files("alphalattice.tools.table") / "words.json").read_text("utf-8"))


NOT_SHOWN = ["curve_hides", "curve_ask_list", "curve_ask_costs"]


def _key(word: str, **slots: Any) -> str:
    """A sentence by its key, and one made of two by both of theirs."""
    return f"{slots['first']}+{slots['then']}" if word == "curve_then" else word


def _keys(told: dict[str, Any]) -> list[str]:
    return [one for said in told["in_words"] for one in said.split("+")]


def measured(
    days: Any,
    worth: Any,
    *,
    market: Any = MARKET,
    names: Any = None,
    open_to: Any = None,
    column: str = "Equity",
    counts: Any = None,
    courses: Any = None,
    of: Any = None,
    cash: Any = None,
    late: Any = (),
    rate: Any = None,
    then: Any = (),
    **asked: Any,
) -> dict[str, Any]:
    """What the step says of the points somebody handed over, the index as `market` has it, read
    to the last day that is open, and `cash` as what Treasury bills paid where they are held; what
    is `late` may be asked for again soon. `rate` is what the caller says cash paid, and `then` are
    the steps the question goes on with."""
    asked |= {} if rate is None else {"cash": rate}
    read: list[Any] = []

    given = worth if isinstance(worth, dict) else {column: worth}

    def file(_: str, **_how: Any) -> TableRows:
        columns = {"day": TableColumn(np.asarray(days, dtype="datetime64[D]"), known=None)} | {
            name: TableColumn(np.asarray(one), None, hides=("told_by_file",))
            for name, one in given.items()
        }
        if names is not None:
            columns["symbol"] = TableColumn(np.asarray(names, dtype=object), known=None)
        return TableRows(columns, SESSIONS, {"from": "C:/seen.csv", "do": []}, None)

    def of_a_fund(paid: Any) -> SimpleNamespace:
        held = np.isfinite(paid)
        if open_to is not None:
            held &= np.datetime64(open_to) >= SESSIONS
        level = np.cumprod(1.0 + np.asarray(paid)[held])
        return SimpleNamespace(sessions=SESSIONS[held], worth=level[:, None], open_to=open_to)

    def the_funds(names: Any, *, every: bool) -> tuple[SimpleNamespace, ...]:
        assert every and not read, "what a curve stands beside is read at one time"
        funds = {"SPY": market, "BIL": cash}
        if gone := [name for name in names if funds[name] is None]:
            again = {"next_step": "ask again at 09:30"}
            lacks = [{"name": name} | (again if name in late else {}) for name in gone]
            raise NotHeld("analysis.prices_not_held", asked=gone[0], lacks=lacks)
        read.append(names)
        return tuple(of_a_fund(funds[name]) for name in names)

    def never(*_asked: Any, **_how: Any) -> Any:
        raise AssertionError("a curve is no look at what came after a day")

    said = answer(
        rows_from="C:/seen.csv",
        table_rows=file,
        table_bars=never,
        courses=courses or the_funds,
        table_tries=counts,
        table_look=never,
        table_factors=never,
        keep_table=never,
        say=_key,
        session_after=never,
        steps=[
            {"do": "curve", "of": of or (list(given) if len(given) > 1 else column), **asked},
            *then,
        ],
    )
    assert "first_rows" not in said, "a curve's rows are the person's own"
    [told] = cast(list[dict[str, Any]], said["found"])
    return told | {"in_words": said["in_words"]}


def test_a_daily_curve_is_held_to_the_judges_own_arithmetic() -> None:
    """The lead, its error and the tries it would bear are those of a judged book of the same
    returns, and no word is given on it."""
    told = measured(SESSIONS, WORTH)
    ours = lead(OURS[1:], MARKET[1:])
    assert told["lead"]["value"] == pytest.approx(ours.yearly, rel=1e-4)
    assert told["lead"]["error"] == pytest.approx(ours.error, rel=1e-4)
    assert told["lead"]["tries_borne"] == tries_borne(ours, len(OURS) - 1) > 1
    assert told["curve"]["return"] == pytest.approx(
        (WORTH[-1] / WORTH[0]) ** (252 / (len(OURS) - 1)) - 1, rel=1e-4
    )
    assert "word" not in told and "curve_own_a_year" in _keys(told)
    assert "curve_lead_borne" in _keys(told)
    assert len(told["in_words"]) <= 8
    assert (
        told["in_words"][-1]
        == "curve_hides+curve_ask_list+curve_ask_costs+curve_ask_tries+curve_ask_days"
    )


RETURNS = np.concatenate(([np.nan], WORTH[1:] / WORTH[:-1] - 1.0))
MONTHS = np.flatnonzero(np.diff(SESSIONS.astype("datetime64[M]").astype(int)))


@pytest.mark.parametrize(
    ("column", "days", "cells", "read"),
    [
        pytest.param("ret", SESSIONS, RETURNS, "RETURN", id="a-share-its-first-day-empty"),
        pytest.param("ret", SESSIONS, 100 * RETURNS, "RETURN_PERCENT", id="in-per-cent"),
        pytest.param(
            "Return",
            SESSIONS,
            np.array([None, *(f"{100 * one:.6f}%" for one in RETURNS[1:])], dtype=object),
            "RETURN_PERCENT",
            id="written-with-the-sign",
        ),
        pytest.param("cum_ret", SESSIONS, WORTH / 10_000, "WORTH", id="grown-from-one"),
        pytest.param("Equity", SESSIONS[::-1], WORTH[::-1], "WORTH", id="the-newest-first"),
    ],
)
def test_each_form_of_the_same_account_is_the_same_answer(
    column: str, days: Any, cells: Any, read: str
) -> None:
    """Its numbers say which form it is, and the answer says how they were read."""
    told, worth = measured(days, cells, column=column), measured(SESSIONS, WORTH)
    assert (told["read"]["as"], told["read"]["column"]) == (read, column)
    assert told["read"]["sessions_without_a_row"] == 0
    for one in ("lead", "own"):
        assert told[one] == pytest.approx(worth[one], rel=1e-3)
    assert f"curve_read_{read.lower()}" in _keys(told)


def test_returns_on_shut_days_missing_days_and_months_keep_their_place() -> None:
    """A Sunday's return belongs to Friday's close; a day with no row earned nothing, and is told;
    a month's return began at the close of the month before, the first one's too."""
    returns = RETURNS[1:].copy()
    shut = SESSIONS[1:].copy()
    mondays = np.flatnonzero((shut.astype(int) + 3) % 7 == 0)[1:20]
    shut[mondays - 1] += np.timedelta64(2, "D")
    whole = measured(SESSIONS[1:], returns, column="ret")
    assert measured(shut, returns, column="ret")["lead"] == whole["lead"]

    kept = np.ones(len(returns), dtype=bool)
    kept[50:600:7] = False
    gone = measured(SESSIONS[1:][kept], returns[kept], column="ret")
    assert gone["read"]["sessions_without_a_row"] == int((~kept).sum())
    assert "curve_days_missing" in _keys(gone)
    stood = measured(SESSIONS[1:], np.where(kept, returns, 0.0), column="ret")
    assert gone["curve"]["return"] == pytest.approx(stood["curve"]["return"], rel=1e-4)

    by_month = np.diff(WORTH[MONTHS]) / WORTH[MONTHS][:-1]
    monthly = measured(SESSIONS[MONTHS[1:]], by_month, column="monthly_return")
    points = measured(SESSIONS[MONTHS], WORTH[MONTHS])
    assert monthly["lead"] == pytest.approx(points["lead"], rel=1e-3)
    assert monthly["points"] == len(by_month) + 1 and not monthly["read"]["first_begins"]

    first_days = SESSIONS[MONTHS[1:]].astype("datetime64[M]").astype("datetime64[D]")
    labelled = measured(first_days, by_month, column="monthly_return")
    assert labelled["lead"] == pytest.approx(monthly["lead"], rel=1e-3)
    assert "curve_whole_months" in _keys(labelled)

    quarters = measured(SESSIONS[MONTHS[3::3]], by_month[2::3], column="ret")
    assert quarters["read"]["first_begins"] and "curve_first_begins" in _keys(quarters)


CASH = np.full(len(SESSIONS), 0.02 / 252)
"""Two per cent a year, which a fund of bills paid each day alike."""


def test_a_short_rule_is_measured_beside_cash_and_noise_is_told_from_an_edge() -> None:
    """A rule that sells short trails a rising index and still earns more than luck above cash:
    both are said, each by the one mark, after what it made by itself. The same wiggle with nothing
    behind it is luck by both, and one that earns what cash pays leads it by nothing."""
    wiggle = np.random.default_rng(5).normal(0.0, 0.004, len(SESSIONS))
    wiggle -= wiggle.mean()
    rising = MARKET - MARKET.mean() + 0.0008
    held = {"column": "ret", "cash": CASH}
    short = measured(SESSIONS, wiggle + 0.0006, market=rising, **held)
    assert short["lead"]["value"] < 0 < short["above_cash"]["value"] < short["own"]["value"]
    assert short["own"].keys() == {"value", "error"}, "its mark is the one above cash"
    many = "many" if short["above_cash"]["tries_borne"] >= 100 else "borne"
    _, own, over_cash, over_index, *_ = short["in_words"]
    assert own == "curve_own_a_year+curve_halves"
    assert over_cash == f"curve_lead_{many}+curve_cash_paid_a_year+curve_ask_cash"
    assert over_index.startswith("curve_lead_lost_a_year")
    assert "curve_which_counts" in short["in_words"]
    even = wiggle[1:] - wiggle[1:].mean()
    paid = measured(SESSIONS[1:], even + CASH[1:], market=MARKET * 0, **held)
    assert paid["above_cash"]["value"] == pytest.approx(0.0, abs=2e-5)
    assert paid["cash"]["paid"]["return"] == pytest.approx(0.0202, abs=1e-4)
    noise = measured(SESSIONS, wiggle + 0.00002, column="ret", market=MARKET * 0)
    assert noise["lead"]["tries_borne"] == noise["own"]["tries_borne"] == 0
    assert "above_cash" not in noise and "curve_cash_unheld+curve_own_luck" in noise["in_words"]

    small = measured(SESSIONS, wiggle + 0.0003, column="ret", market=MARKET * 0)
    borne = small["lead"]["tries_borne"]
    assert 1 <= borne < 100 and "curve_lead_borne" in _keys(small)
    held = measured(SESSIONS, wiggle + 0.0003, column="ret", market=MARKET * 0, tries=borne)
    lost = measured(SESSIONS, wiggle + 0.0003, column="ret", market=MARKET * 0, tries=borne + 1)
    assert ("curve_lead_more_of" if borne > 1 else "curve_lead_borne") in _keys(held)
    assert "curve_lead_luck_of" in _keys(lost)
    assert lost["in_words"][-1] == "curve_hides+curve_ask_list+curve_ask_costs+curve_ask_days"
    assert lost["tries"] == borne + 1


STEPS = {"DAY": 252.0, "WEEK": 252 / 5, "MONTH": 252 * 12 / 261}
"""How many rows a year of 252 sessions holds, on this exchange, which shuts on no weekday."""


@pytest.mark.parametrize("cash", [True, False], ids=["cash", "no-cash"])
@pytest.mark.parametrize("columns", [1, 3], ids=["one", "three"])
@pytest.mark.parametrize("unit", ["share", "percent"], ids=str)
@pytest.mark.parametrize("step", STEPS, ids=str.lower)
def test_a_record_is_read_as_it_is(step: str, unit: str, columns: int, cash: bool) -> None:
    """By the day, the week and the month, in shares and in per cent, of one version and of
    three, its yearly gain, its growth and its error are those of plain arithmetic on its rows."""
    a_year, rng = STEPS[step], np.random.default_rng(17)
    days = {
        "DAY": SESSIONS[1:],
        "WEEK": np.arange("2015-01-09", "2024-06-01", 7, dtype="datetime64[D]"),
        "MONTH": np.arange("2014-02", "2024-06", dtype="datetime64[M]").astype("datetime64[D]")
        - np.timedelta64(1, "D"),
    }[step]
    if step != "DAY":
        days = days[days >= SESSIONS[0] + np.timedelta64(31, "D")]
    tried = {
        name: rng.normal(0.10 / a_year, 0.12 / a_year**0.5, len(days))
        for name in ("momentum", "value", "low_vol")[:columns]
    }
    best = max(tried, key=lambda name: tried[name].mean() / tried[name].std())
    given = {name: one * (100.0 if unit == "percent" else 1.0) for name, one in tried.items()}
    held = {"cash": CASH} if cash else {}
    told = measured(days, given, market=MARKET * 0, of=[*tried], **held, **{"as": unit})

    ours, count = tried[best], len(days)
    assert told["read"]["column"] == best and told["read"]["a_row_is"] == step
    assert told["read"]["as"] == ("RETURN_PERCENT" if unit == "percent" else "RETURN")
    assert told["own"]["value"] == pytest.approx(ours.mean() * a_year, rel=0.005)
    grown = float(np.prod(1.0 + ours)) ** (a_year / count) - 1.0
    assert told["curve"]["return"] == pytest.approx(grown, rel=0.005)
    plain = float(ours.std()) * a_year / count**0.5
    assert 0.5 < told["own"]["error"] / plain < 1.6
    assert _keys(told).count("curve_version_best") == (columns > 1)
    assert told.get("tries") == (columns if columns > 1 else None)
    if cash:
        assert told["above_cash"]["value"] == pytest.approx(ours.mean() * a_year - 0.02, abs=2e-3)
        assert told["cash"]["name"] == "BIL" and "curve_cash_paid_a_year" in _keys(told)
    else:
        assert "above_cash" not in told and "curve_cash_unheld" in _keys(told)
    assert len(told["in_words"]) <= 8


EVEN = np.random.default_rng(21).normal(0.0, 0.006, len(SESSIONS) - 1)
EVEN -= EVEN.mean()
"""Days that gain nothing in all, to which a case adds what it plants."""


@pytest.mark.parametrize(
    ("adds", "asked", "first"),
    [
        pytest.param(0.0010, {}, ["real_one", "says_real", "says_real"], id="skill"),
        pytest.param(0.0003, {}, ["luck", "says_luck", "says_luck"], id="luck"),
        pytest.param(-0.0003, {}, ["less", "says_less", "says_less"], id="behind-both"),
        pytest.param(0.0010, {"tries": 40}, ["real_of", "says_real_of", "says_real_of"], id="of"),
        pytest.param(0.0006, {"tries": 90}, ["luck", "says_luck_of", "says_luck_of"], id="picked"),
        pytest.param(
            0.0010, {"market": CASH + 0.0009}, ["depends", "says_real", "says_luck"], id="market"
        ),
        pytest.param(0.0010, {"cash": None}, ["real_one", "says_real", "says_real"], id="no-cash"),
    ],
)
def test_the_first_words_say_real_or_luck_and_beside_what(
    adds: float, asked: dict[str, Any], first: list[str]
) -> None:
    """The headline, each thing it is set beside, then what a record alone can never show."""
    how = {"cash": CASH, "market": MARKET * 0 + CASH, "column": "ret"} | asked
    told = measured(SESSIONS[1:], EVEN + CASH[1:] + adds, **how)
    said = told["in_words"][0].split("+")
    unseen = "curve_unseen_of" if "tries" in asked else "curve_unseen_one"
    assert said == [f"curve_answer_{one}" for one in first] + [unseen]
    assert len(told["in_words"]) <= 8


@pytest.mark.parametrize("rows", [slice(45), [0, 70]], ids=["45-days", "two-points"])
def test_a_record_of_a_few_rows_is_answered_and_never_refused(rows: Any) -> None:
    """The same first words as of any short record, with nothing told of an error."""
    told = measured(SESSIONS[rows], WORTH[rows], cash=CASH)
    assert told["in_words"][0] == "curve_answer_short+curve_unseen_one"
    read = ["curve_read_worth", "curve_no_flows"]
    assert _keys(told)[2:] == ["curve_own_made", "curve_ask_days", *read, *NOT_SHOWN]
    assert told["curve"]["return"] == pytest.approx(WORTH[rows][-1] / WORTH[0] - 1, rel=1e-4)


def test_real_or_luck_is_told_beside_the_pool_where_one_is_named() -> None:
    """A rule that only rises with what it chose from is luck beside that, whatever it made; and a
    record of under two years is too short to tell."""
    file = {"mine": EVEN + 0.0011, "all": EVEN[::-1] + 0.0010}
    told = measured(SESSIONS[1:], file, of="mine", pool="all", cash=CASH)
    assert told["in_words"][0].split("+")[:2] == ["curve_answer_luck", "curve_answer_says_luck"]
    short = measured(SESSIONS[1:300], EVEN[:299] + 0.004, column="ret", cash=CASH)
    assert short["in_words"][0].split("+")[0] == "curve_answer_short"


def test_the_pool_a_caller_names_is_what_the_first_words_are_of() -> None:
    """With too few of its days, or with no price here of anything else, the first words stay the
    pool's; and one column is no account and its own pool at once."""
    seldom = np.where(np.arange(len(EVEN)) < 40, EVEN, np.nan)
    few = measured(SESSIONS[1:], {"mine": EVEN + 0.001, "all": seldom}, of="mine", pool="all")
    assert few["in_words"][0] == "curve_answer_pool_short+curve_unseen_one"
    assert "lead_over_pool" not in few and "halves" not in few
    file, alone = {"mine": EVEN + 0.0011, "all": EVEN[::-1]}, {"market": None, "late": ("SPY",)}
    told = measured(SESSIONS[1:], file, of="mine", pool="all", **alone)
    assert "curve_answer_says_real" in told["in_words"][0].split("+")
    assert told["beside"]["too_few"] == told["cash"]["too_few"] == "UNPRICED"
    with pytest.raises(NotHeld, match=r"prices_not_held"):
        measured(SESSIONS[1:], file, of="mine", pool="all", beside="SPY", market=None)
    with pytest.raises(NotHeld, match=r"table\.curve_own_pool"):
        measured(SESSIONS[1:], {"mine": EVEN}, of="mine", pool="mine")


def test_what_cash_paid_is_never_dropped_for_being_late() -> None:
    """A price that may be asked for again soon is a refusal that says so; one that nobody has is
    an answer above nothing; and a rate the caller names is asked of nobody."""
    with pytest.raises(NotHeld, match=r"prices_not_held") as late:
        measured(SESSIONS, WORTH, late=("BIL",))
    assert late.value.said["asked"] == "BIL"
    assert "above_cash" not in measured(SESSIONS, WORTH)
    told = measured(SESSIONS, WORTH, late=("BIL",), rate=4.0)
    apart = told["own"]["value"] - told["above_cash"]["value"]
    assert apart == pytest.approx(np.log(1.04) * 252 / (365.25 * 5 / 7), rel=0.02)
    assert told["cash"]["rate"] == 4.0 and "curve_cash_rate" in _keys(told)
    for rate in (-100, float("nan"), "four"):
        with pytest.raises(NotHeld, match=r"table\.curve_cash_rate"):
            measured(SESSIONS, WORTH, rate=rate)


def test_two_halves_that_disagree_are_told_first() -> None:
    """A rule that stopped working halfway made its whole gain in its first half; one that went on
    alike has each half's gain told with its own."""
    half = np.arange(len(EVEN)) < len(EVEN) // 2
    broke = measured(SESSIONS[1:], EVEN + CASH[1:] + 0.0018 * half, column="ret", cash=CASH)
    halves = broke["halves"]
    gains = [halves[one]["value"] for one in ("first", "second")]
    assert halves["disagree"] and gains[0] > 0.3 > 0.2 > gains[1] and halves["beside"] == "cash"
    assert "curve_halves_disagree" in broke["in_words"][0]
    even = measured(SESSIONS[1:901], np.tile(EVEN[:450], 2) + 0.001, column="ret", cash=CASH)
    assert not even["halves"]["disagree"]
    assert "curve_halves" in even["in_words"][1] and "halves" not in even["in_words"][0]


def test_no_day_of_the_file_is_set_aside() -> None:
    """Its best days may be those its rule was chosen on: it is judged with them, and says so."""
    lucky = EVEN + CASH[1:] + np.where(np.arange(len(EVEN)) < 350, 0.004, 0.0)
    told = measured(SESSIONS[1:], lucky, column="ret", cash=CASH)
    assert told["points"] == len(lucky) + 1 and _keys(told).count("curve_ask_days") == 1
    for gone in ("unseen_from", "flows", "flow_at"):
        with pytest.raises(NotHeld, match=r"table\.step_unread"):
            measured(SESSIONS[1:], lucky, column="ret", cash=CASH, **{gone: "2023-01-03"})


def test_the_unit_a_file_writes_is_never_guessed() -> None:
    """A per cent sign settles it, whatever run the rows happen to have; and returns that hardly
    move by either reading are asked."""
    signed = measured(SESSIONS[1:5], ["1.00%", "1.10%", "1.20%", "1.30%"], column="ret")
    assert signed["read"]["as"] == "RETURN_PERCENT"
    assert signed["curve"]["return"] == pytest.approx(0.0468, abs=1e-4)
    turns = np.resize([1.0, -1.0], len(SESSIONS))
    # what an account swings in a year, read as shares: under 1%, then between 1% and 100%
    for size, read in ((0.0005, None), (0.01, "RETURN"), (0.06, "RETURN"), (0.09, None)):
        if read is not None:
            assert measured(SESSIONS, size * turns, column="ret")["read"]["as"] == read
            continue
        with pytest.raises(NotHeld, match=r"table\.curve_two_readings") as refused:
            measured(SESSIONS, size * turns, column="ret")
        assert {"as_shares", "in_per_cent"} <= refused.value.said.keys()
    assert measured(SESSIONS, 0.8 * turns, column="ret")["read"]["as"] == "RETURN_PERCENT"
    with pytest.raises(NotHeld, match=r"table\.curve_two_readings"):
        measured(SESSIONS, np.full(len(SESSIONS), 1e-6), column="ret")


def test_the_chance_of_luck_is_the_mark_read_backwards() -> None:
    """At the mark of so many tries luck does as well one time in twenty, and it does less often
    with one try than with forty."""
    for tries in (1, 40):
        mark = bar(tries, 1000)
        assert by_luck(mark, 1.0, tries, 1000, together=21) == pytest.approx(0.05, abs=1e-6)
    odds = [by_luck(3.0, 1.0, tries, 1000, together=21) for tries in (1, 40)]
    assert odds[0] < odds[1] < 1


def test_what_could_be_shares_or_per_cent_is_asked_and_one_word_settles_it() -> None:
    """A wild account in shares and a very calm one in per cent have the same numbers: both are
    told, and none is taken. What a caller says is read so, whatever the numbers look like."""
    wild = np.random.default_rng(3).normal(0.004, 0.075, len(SESSIONS))
    with pytest.raises(NotHeld, match=r"table\.curve_two_readings") as refused:
        measured(SESSIONS, wild, column="coin")
    said = refused.value.said
    assert said["asked"] == "coin"
    swing = float(wild.std()) * 252**0.5
    assert said["as_shares"]["swings"] == f"{swing:.2%}"
    assert said["in_per_cent"]["swings"] == f"{swing / 100:.2%}"
    share = measured(SESSIONS, wild, column="coin", **{"as": "share"})
    percent = measured(SESSIONS, wild, column="coin", **{"as": "percent"})
    assert share["own"]["value"] == pytest.approx(100 * percent["own"]["value"], rel=1e-6)
    assert [one["read"]["as"] for one in (share, percent)] == ["RETURN", "RETURN_PERCENT"]
    assert measured(SESSIONS, 100 * wild, column="coin_pct")["read"]["as"] == "RETURN_PERCENT"
    with pytest.raises(NotHeld, match=r"table\.curve_said"):
        measured(SESSIONS, wild, column="coin", **{"as": "bps"})


@pytest.mark.parametrize(
    "column",
    [
        "deposit",
        "withdrawals",
        "net_cash_flow",
        "account_deposit",
        "deposit_usd",
        "daily_deposits",
        "amountWithdrawn",
        pytest.param("Cash flow (EUR)", id="with-its-currency"),
        pytest.param("入金", id="paid-in-in-chinese"),
        pytest.param("取出金额", id="taken-out-in-chinese"),
        pytest.param("出入金", id="both-in-chinese"),
    ],
)
def test_money_paid_in_is_never_read_as_gain(column: str) -> None:
    """A file that tells of a payment is not judged, and the column is named: neither what the
    account was worth, nor its returns, which may be worked out from that. One whose column tells
    of none is judged."""
    paid = np.where(np.arange(len(SESSIONS)) == 400, 50.0, 0.0)
    for name, rows in (("equity", WORTH), ("ret", OURS)):
        with pytest.raises(NotHeld, match=r"table\.curve_payments") as refused:
            measured(SESSIONS, {name: rows, column: paid}, of=name)
        assert refused.value.said["asked"] == column
    research = ("bank_deposits_growth", "deposit_rate", "daily_flow", "存款增速")
    for other in (*research, "order_flow", "return_ex_deposits"):
        told = measured(SESSIONS, {"ret": OURS, other: paid / 100}, of="ret", cash=CASH)
        assert told["points"] == len(SESSIONS), "it tells of no payment"
    none = measured(SESSIONS, {"equity": WORTH, column: 0.0 * paid}, of="equity", cash=CASH)
    assert none["own"] == measured(SESSIONS, WORTH, cash=CASH)["own"]


def test_a_return_too_good_for_its_swings_is_doubted_first() -> None:
    """A rule that trades on a price it could not know yet gains so: the doubt and its way out come
    before every figure. A record too short, or by the month, is told as it is."""
    swing = float(EVEN.std()) * 252**0.5
    for ratio, doubted in ((2.6, False), (3.6, True)):
        gain = CASH[1:] + ratio * swing / 252
        held = {"column": "ret", "cash": CASH}
        told = measured(SESSIONS[1:], EVEN - EVEN.mean() + gain, **held)
        assert told["gain_for_its_swings"] == pytest.approx(ratio, rel=0.02)
        first = told["in_words"][0].split("+")[0]
        assert (first == "curve_answer_too_good") is doubted
    short = measured(SESSIONS[1:300], EVEN[:299] + 0.004, column="ret", cash=CASH)
    assert "gain_for_its_swings" not in short
    pool = {
        "mine": EVEN - EVEN.mean() + 0.004,
        "all": np.where(np.arange(len(EVEN)) < 9, EVEN, np.nan),
    }
    beside = measured(SESSIONS[1:], pool, of="mine", pool="all")
    assert beside["in_words"][0] == "curve_answer_too_good+curve_answer_pool_short"


@pytest.mark.parametrize("tongue", ["en", "zh"])
@pytest.mark.parametrize("ratio", [1.0, 4.0], ids=["as-usual", "too-good"])
@pytest.mark.parametrize("pool", [None, "every_name_of_the_list"], ids=["alone", "pool"])
def test_an_answer_shows_every_part_of_what_is_said(pool: str, ratio: float, tongue: str) -> None:
    """An answer leaves out a text past its bound, whole, and the first words are the last that may
    go: with every sentence at once each part is within it, in both languages."""

    def say(word: str, **slots: Any) -> str:
        return str(WORDS[word][tongue]).format(**slots)

    tried = {f"momentum_{at}": np.roll(EVEN, at) + 0.0001 * at for at in range(12)}
    of = {"of": [*tried], "pool": pool} if pool else {}
    file = tried | ({pool: EVEN} if pool else {})
    told = measured(SESSIONS[1:], file, cash=CASH, tries=900, **of)
    told["gain_for_its_swings"] = ratio
    for disagree in (False, True):
        told["halves"]["disagree"] = disagree
        for short in (0, 1):  # beside cash and the index on the same days, and on others
            told["cash"]["points"], told["beside"]["points"] = 700, 700 - short
            words = curve._words(told, say)
            assert len(words) <= 8
            assert max(map(len, words)) <= 900 and len(words[0]) > 200


def test_a_worth_that_leaps_names_the_day_and_gives_no_verdict() -> None:
    worth = WORTH.copy()
    worth[400:] *= 1.5
    told = measured(SESSIONS, worth, cash=CASH)
    assert [one["day"] for one in told["leaps"]] == [str(SESSIONS[400])]
    assert told["leaps"][0]["move"] == pytest.approx(worth[400] / worth[399] - 1, rel=1e-4)
    assert told["in_words"][0] == "curve_answer_waits+curve_leap_asks"
    assert not told.keys() & {"own", "lead", "tries", "if_all_gain", "if_all_paid"}
    crash = OURS.copy()
    crash[400] = -0.12
    fell = {"market": np.where(np.arange(len(MARKET)) == 400, -0.10, MARKET), "cash": CASH}
    young = measured(SESSIONS[380:430], worth[380:430], cash=CASH)
    assert young["in_words"][0] == told["in_words"][0]
    calm = measured(SESSIONS, 10_000 * np.cumprod(1.0 + crash), **fell)
    assert "leaps" not in calm and "curve_no_flows" in _keys(calm)


def test_a_short_file_by_the_month_is_read_by_its_names() -> None:
    """Eight rows of returns may rise by chance as a total does: their name says what they are."""
    rising = np.linspace(0.01, 0.06, 8)
    ends = SESSIONS[MONTHS[:8]]
    assert measured(ends, rising, column="net_return")["read"]["as"] == "RETURN"
    with pytest.raises(NotHeld, match=r"table\.curve_unclear"):
        measured(ends, rising - 0.03, column="result")


def test_returns_that_tie_from_day_to_day_are_no_running_total() -> None:
    """A price marked smoothly ties a day to the last; a total from zero goes on far more."""
    shocks = np.random.default_rng(12).normal(0.0002, 0.005, len(SESSIONS) + 1)
    tied = shocks[1:] + 0.9 * shocks[:-1]
    for _ in range(2):
        tied[1:] = 0.55 * tied[:-1] + 0.45 * tied[1:]
    ratio = float(np.var(np.diff(tied)) / np.var(tied))
    assert 0.5 < ratio < 1.0
    assert measured(SESSIONS, tied, column="result")["read"]["as"] == "RETURN"
    with pytest.raises(NotHeld, match=r"table\.curve_unclear"):
        measured(SESSIONS, np.cumsum(tied), column="result")
    assert measured(SESSIONS, np.cumsum(tied) / 50, column="result", **{"as": "share"})


def test_a_record_that_never_lost_is_no_worth() -> None:
    """Above zero each month, as a worth is, it is told from one by having no run. A few numbers
    near each other could be either, and are asked."""
    ends = SESSIONS[MONTHS]
    steady = np.random.default_rng(6).normal(0.008, 0.002, len(ends))
    assert steady.min() > 0
    for unit, read in ((1, "RETURN"), (100, "RETURN_PERCENT")):
        told = measured(ends, unit * steady, column="fund")
        assert told["read"]["as"] == read
        assert told["own"]["value"] == pytest.approx(steady.mean() * 252 * 12 / 261, rel=0.02)
    held = measured(ends, 1.7 * np.cumprod(1.0 + steady), column="fund", **{"as": "worth"})
    assert held["read"]["as"] == "WORTH"
    for either in (1.7 * np.cumprod(1.0 + steady), 0.5 + steady):
        with pytest.raises(NotHeld, match=r"table\.curve_two_readings") as refused:
            measured(ends, either, column="fund")
        assert {"as_worth", "in_per_cent"} <= refused.value.said.keys()


def test_a_pool_of_the_file_stands_beside_it_and_what_is_not_read_is_named() -> None:
    """The column a caller names as its pool is no version; every other one has its reason."""
    pool = np.random.default_rng(8).normal(0.0002, 0.006, len(SESSIONS))
    ours = pool + 0.0004
    file = {
        "mine": ours,
        "every_name": pool,
        "benchmark": MARKET,
        "drawdown": -np.abs(pool),
        "note": np.full(len(SESSIONS), np.nan),
        "names_held": np.arange(len(SESSIONS)) % 4 + 0.0,
        "curve_of_it": 100 * np.cumprod(1.0 + ours),
    }
    told = measured(SESSIONS, file, of=["mine", "every_name"], pool="every_name", cash=CASH)
    assert told["read"]["column"] == "mine" and "versions" not in told["read"]
    assert told["lead_over_pool"]["value"] == pytest.approx(0.0004 * 252, rel=1e-3)
    assert told["pool"]["name"] == "every_name" and len(told["in_words"]) <= 8
    assert {one["column"]: one["why"] for one in told["read"]["left_out"]} == {
        "benchmark": "BESIDE",
        "drawdown": "NOT_ITS_OWN",
        "note": "NO_NUMBER",
        "names_held": "NEITHER",
        "curve_of_it": "OTHER_FORM",
    }
    beside = measured(SESSIONS, file, of="mine", pool="benchmark")
    assert beside["lead_over_pool"] == pytest.approx(beside["lead"], rel=1e-3)
    unasked = measured(SESSIONS, file, of="mine")["read"]["left_out"]
    assert {"column": "every_name", "why": "NOT_ASKED"} in unasked
    with pytest.raises(NotHeld, match=r"table\.column_unknown"):
        measured(SESSIONS, file, of="mine", pool="lost")


GAINS = [name for name in WORDS if name.startswith(("curve_lead_", "curve_own_", "curve_cash"))]
VERDICTS = (
    "no edge",
    "no lead",
    "没有可供",
    "more than",
    "told from luck",
    "tell that from luck",
    "超出",
    "优于",
    "区分",
    "排除",
)


@pytest.mark.parametrize("name", GAINS, ids=GAINS)
def test_no_gain_of_a_curve_gets_a_verdict_in_words(name: str) -> None:
    """Past its mark or short of it, of one version too: of forty versions that know nothing, each
    made from the best before it, the best passes the mark of forty two times in three."""
    said = WORDS[name]
    every = [said["en"], said["zh"], *(text for text in said.get("one", {}).values())]
    assert not [text for text in every if any(verdict in text for verdict in VERDICTS)]


@pytest.mark.parametrize("of", ["lead", "own"])
@pytest.mark.parametrize("at", ["luck", "borne", "many", "luck_of", "more_of"])
def test_a_gain_set_beside_its_mark_says_what_the_mark_is_of(of: str, at: str) -> None:
    """The mark is of versions that were all fixed beforehand, which every sentence says, the one
    of a single version too."""
    said = WORDS[f"curve_{of}_{at}"]
    english = [said["en"], *([said["one"]["en"]] if "one" in said else [])]
    assert all("fixed before" in text for text in english) and "检验之前" in said["zh"]


def test_the_best_of_many_versions_is_held_to_what_luck_brings_the_best() -> None:
    """Of forty that know nothing the best is told as luck, and one with an edge among them as
    more. The one kept is read where it is named, and more tries that are told raise the mark."""
    rng = np.random.default_rng(29)
    noise = rng.normal(0.0, 0.004, (len(SESSIONS), 40))
    noise -= noise.mean(axis=0) - rng.normal(0.0, 0.004 / len(SESSIONS) ** 0.5, 40)
    tried = {f"v{at}": noise[:, at] for at in range(40)}
    flat = {"market": MARKET * 0}

    told = measured(SESSIONS, tried, **flat)
    ratios = {name: one.mean() / one.std() for name, one in tried.items()}
    assert told["read"]["column"] == max(ratios, key=ratios.__getitem__)
    assert told["read"]["versions"] == {"count": 40, "best": True} and told["tries"] == 40
    own = told["own"]
    assert own["value"] < own["by_luck"]["one_time_in_twenty"]
    assert 1.5 < own["by_luck"]["half_the_time"] / own["error"] < 2.8
    assert told["in_words"][1].startswith("curve_version_best+curve_own_a_year")
    assert told["in_words"][2] == "curve_cash_unheld+curve_own_luck_of"
    assert (
        told["in_words"][-1]
        == "curve_hides+curve_ask_list+curve_ask_costs+curve_ask_more+curve_ask_days"
        and len(told["in_words"]) <= 8
    )

    tried["v7"] = tried["v7"] + 0.0010
    edge = measured(SESSIONS, tried, **flat)
    assert edge["read"]["column"] == "v7" and "curve_own_more_of" in _keys(edge)
    kept = measured(SESSIONS, tried, kept="v3", **flat)
    alone = measured(SESSIONS, tried["v3"], column="v3", **flat)
    assert kept["curve"] == alone["curve"] and kept["lead"]["value"] == alone["lead"]["value"]
    assert kept["read"]["versions"]["best"] is False and "by_luck" not in alone["lead"]

    many = measured(SESSIONS, tried, tries=900, **flat)
    marks = [one["own"]["by_luck"]["one_time_in_twenty"] for one in (edge, many)]
    assert marks[0] < marks[1]
    assert many["in_words"][-1] == "curve_hides+curve_ask_list+curve_ask_costs+curve_ask_days"


@pytest.mark.parametrize("file", ["forty-columns", "one-that-was-one-of-forty"])
def test_a_count_of_tries_is_not_lowered_by_asking_again(file: str) -> None:
    """Told as the only one, a version of forty is still held to forty: those its file holds, also
    once it is asked about alone, or those that were told of the same rows before. What it would
    need alone is said beside it."""
    rng = np.random.default_rng(29)
    kept = rng.normal(0.0, 0.004, len(SESSIONS)) + 0.0005
    tried = {f"v{at}": rng.normal(0.0, 0.004, len(SESSIONS)) for at in range(39)} | {"kept": kept}
    held: list[int] = [1]

    def told_of(_columns: Any, tries: int | None) -> int:
        held.append(max(held[-1], tries or 1))
        return held[-1]

    many = file == "forty-columns"
    of: dict[str, Any] = {"kept": "kept"} if many else {"column": "ret"}
    of |= {"market": MARKET * 0, "counts": told_of}
    rows = tried if many else kept
    first = measured(SESSIONS, rows, **of, **({} if many else {"tries": 40}))
    again = measured(SESSIONS, rows, tries=1, **of)
    plain = measured(SESSIONS, rows, **of)

    assert (first["tries"], again["tries"], plain["tries"]) == (40, 40, 40)
    own, lead = again["own"], again["lead"]
    assert own["by_luck"] == first["own"]["by_luck"] == plain["own"]["by_luck"]
    assert (again["tries_told_now"], "tries_told_now" in plain) == (1, False)
    assert "curve_told_fewer" in _keys(again) and len(again["in_words"]) <= 8
    alone = bar(1, len(SESSIONS) - 1) * lead["error"]
    assert lead["needed_as_told_now"] == pytest.approx(alone, rel=0.01)
    assert lead["needed_as_told_now"] < lead["by_luck"]["one_time_in_twenty"]

    def not_held(*_asked: Any, **_how: Any) -> Any:
        raise NotHeld("analysis.prices_not_held")

    # refused, by itself or by a step that comes after it, it leaves no count behind
    with pytest.raises(NotHeld, match=r"prices_not_held"):
        measured(SESSIONS, rows, tries=900, courses=not_held, **of)
    with pytest.raises(NotHeld, match=r"table\.column_unknown"):
        measured(SESSIONS, rows, tries=900, then=[{"do": "describe", "columns": ["no"]}], **of)
    assert held[-1] == 40

    one = measured(SESSIONS, rows, **of | {"of": "kept" if many else "ret"})
    assert one["tries"] == 40 and "versions" not in one["read"]
    assert one["in_words"][1].startswith("curve_own_a_year+curve_counted_before")


@pytest.mark.parametrize("last", ["named-twice", "empty"])
def test_only_columns_that_were_compared_are_counted_as_versions(last: str) -> None:
    """A name given twice is one version, and a column without a number is none: the answer names
    the ones it left out. With one version left the file is read as that one."""
    rng = np.random.default_rng(5)
    tried = {name: rng.normal(0.0004, 0.004, len(SESSIONS)) for name in ("a", "b")}
    empty = np.full(len(SESSIONS), np.nan)
    held: list[int | None] = []

    def told_of(_columns: Any, tries: int | None) -> int:
        held.append(tries)
        return tries or 1

    rows = tried if last == "named-twice" else tried | {"none": empty}
    named = ["a", "b", "a"] if last == "named-twice" else ["a", "b", "none"]
    told = measured(SESSIONS, rows, of=named, counts=told_of)
    plain = measured(SESSIONS, tried)
    assert told["read"]["versions"] == plain["read"]["versions"] == {"count": 2, "best": True}
    assert (told["tries"], held) == (2, [2]) and told["lead"] == plain["lead"]
    empty_one = [{"column": "none", "why": "NO_NUMBER"}]
    assert told["read"].get("left_out", []) == (empty_one if last == "empty" else [])
    assert ("curve_left_no_number" in _keys(told)) is (last == "empty")

    alone = measured(SESSIONS, rows, of=["a", named[-1]])
    assert "versions" not in alone["read"] and "tries" not in alone


def test_versions_whose_numbers_are_in_two_units_are_named() -> None:
    """One column that can be per cent alone does not say what another holds that fits shares
    alone: both are named, and the caller's word settles it for the file."""
    tried = {"calm": 4 * RETURNS, "even": 100 * RETURNS, "bold": 200 * RETURNS}
    turns = np.resize([1.0, -1.0], len(SESSIONS))
    for file, names in (
        (tried, ("even", "calm")),
        ({"a": 0.008 * turns, "b": turns}, ("b", "a")),
    ):
        with pytest.raises(NotHeld, match=r"table\.curve_units_differ") as refused:
            measured(SESSIONS, file)
        assert (refused.value.said["asked"], refused.value.said["other"]) == names
    told = measured(SESSIONS, tried, kept="calm", **{"as": "percent"})
    assert told["read"]["as"] == "RETURN_PERCENT" and abs(told["curve"]["return"]) < 0.02
    # one that could be either goes by those that cannot, and one that hardly moves by all
    plain = {"wide": 0.08 * turns, "usual": 0.01 * turns, "still": 1e-6 * turns}
    assert measured(SESSIONS, plain)["read"]["as"] == "RETURN"
    with pytest.raises(NotHeld, match=r"table\.column_unknown"):
        measured(SESSIONS, tried, kept="lost")
    for worth, other in (
        ("momentum_fast_nav", "momentum_return"),
        ("entry_5_exit_20_nav", "entry_20_exit_5_return"),
    ):
        mixed = {worth: WORTH, other: RETURNS}
        assert accounts(mixed).read == tuple(mixed), "each is a version of its own"
    one = {"entry_5_exit_20_nav": WORTH, "return_entry_5_exit_20": RETURNS}
    assert accounts(one).read == ("entry_5_exit_20_nav",)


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
    """A curve that begins before the prices held here is set beside them from their first day."""
    market = MARKET.copy()
    market[:300] = np.nan
    told = measured(SESSIONS, WORTH, market=market)
    beside = told["beside"]
    assert (beside["first"], beside["points_left_out"]) == (str(SESSIONS[300]), 300)
    assert (told["first"], told["sessions"]) == (str(SESSIONS[0]), len(SESSIONS) - 1)
    assert beside["points"] + 300 == told["points"]
    assert "curve_part_judged_beside" in told["in_words"][0] and "curve_no_price" in _keys(told)
    whole, bills = measured(SESSIONS, WORTH), np.where(np.arange(len(SESSIONS)) < 300, np.nan, CASH)
    assert not {"curve_part_judged_beside", "curve_no_price"} & {*_keys(whole)}
    since = measured(SESSIONS, WORTH, cash=bills)
    assert since["cash"]["points_before"] == 300
    assert since["cash"]["paid"]["first"] == str(SESSIONS[300])
    assert since["cash"]["paid"]["return"] == pytest.approx(0.0202, abs=2e-4)
    assert since["cash"]["points"] == since["points"], "no row is left out for want of cash"
    paid = 0.02 * (len(SESSIONS) - 301) / (len(SESSIONS) - 1)
    apart = since["own"]["value"] - since["above_cash"]["value"]
    assert apart == pytest.approx(paid, abs=1e-4)
    assert "curve_cash_before" in _keys(since) and "curve_part_judged" not in _keys(since)
    late = np.where(np.arange(len(SESSIONS)) < len(SESSIONS) - 20, np.nan, CASH)
    assert "curve_cash_unheld" in _keys(measured(SESSIONS, WORTH, cash=late))


@pytest.mark.parametrize(
    ("given", "why"),
    [
        pytest.param({"open_to": SESSIONS[30].item()}, "closed", id="the-latest-year"),
        pytest.param({"market": MARKET * np.nan}, "unpriced", id="no-price-here"),
    ],
)
def test_what_no_index_can_stand_beside_is_still_told_on_its_own(
    given: dict[str, Any], why: str
) -> None:
    """Its own gain reads no price of ours: the same as with one, over all its days, and of a
    paper account of some months that they are too few to tell."""
    alone, with_one = measured(SESSIONS, WORTH, **given), measured(SESSIONS, WORTH)
    assert alone["own"] == with_one["own"] and "lead" not in alone
    assert alone["in_words"][3] == f"curve_beside_{why}"
    assert "curve_which_counts" not in _keys(alone)
    young = measured(SESSIONS[:150], WORTH[:150], **given)
    assert young["in_words"][0].startswith("curve_answer_short")
    assert young["in_words"][1] == "curve_own_over_the_days"
    assert ("curve_own_short" in _keys(young)) is (young["own"]["value"] > 0)
    assert young["own"]["tries_borne"] is None and young["sessions"] == 149
    bills = measured(SESSIONS, WORTH, cash=CASH, **given)
    closed = why == "closed"
    assert ("above_cash" in bills) is not closed
    assert ("curve_cash_closed" in _keys(bills)) is closed


def test_a_curve_too_short_to_tell_has_a_lead_of_its_days_and_no_tries() -> None:
    """Under two years no count of tries is said, and under one no yearly figure."""
    told = measured(SESSIONS[:200], WORTH[:200])
    assert (told["a_year"], told["lead"]["tries_borne"]) == (False, None)
    assert told["curve"]["return"] == pytest.approx(WORTH[199] / WORTH[0] - 1, rel=1e-4)
    way = "lost" if told["lead"]["value"] <= 0 else "short"
    assert f"curve_lead_{way}_over_the_days" in _keys(told)


@pytest.mark.parametrize(
    ("given", "code"),
    [
        pytest.param({"worth": np.cumsum(OURS)}, "table.curve_unclear", id="a-total-from-zero"),
        pytest.param({"worth": 9_000 * OURS}, "table.curve_unclear", id="money-by-day"),
        pytest.param(
            {"worth": np.where(np.arange(len(OURS)) == 9, -1.0, OURS), "as": "share"},
            "table.curve_not_worth",
            id="a-day-that-lost-it-all",
        ),
        pytest.param({"worth": ["up"] * len(OURS)}, "table.curve_not_worth", id="words"),
        pytest.param({"tries": 0}, "table.curve_tries", id="no-tries"),
        pytest.param(
            {"names": np.resize(["AAPL", "MSFT"], len(SESSIONS))}, "table.curve_not_one", id="names"
        ),
    ],
)
def test_what_is_no_curve_is_refused_by_name(given: dict[str, Any], code: str) -> None:
    """Each refusal names what to hand over instead."""
    with pytest.raises(NotHeld, match=code):
        measured(**{"days": SESSIONS, "worth": WORTH} | given)
