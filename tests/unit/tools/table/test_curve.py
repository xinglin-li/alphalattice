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
WORDS = json.loads((files("alphalattice.tools.table") / "words.json").read_text("utf-8"))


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
    then: Any = (),
    **asked: Any,
) -> dict[str, Any]:
    """What the step says of the points somebody handed over, the index as `market` has it, read
    to the last day that is open; `then` are the steps the question goes on with."""

    given = worth if isinstance(worth, dict) else {column: worth}

    def file(_: str, **_how: Any) -> TableRows:
        columns = {"day": TableColumn(np.asarray(days, dtype="datetime64[D]"), known=None)} | {
            name: TableColumn(np.asarray(one), None, hides=("told_by_file",))
            for name, one in given.items()
        }
        if names is not None:
            columns["symbol"] = TableColumn(np.asarray(names, dtype=object), known=None)
        return TableRows(columns, SESSIONS, {"from": "C:/seen.csv", "do": []}, None)

    def the_index(names: Any, *, every: bool) -> tuple[SimpleNamespace, ...]:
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
        courses=courses or the_index,
        table_tries=counts,
        table_look=never,
        table_factors=never,
        keep_table=never,
        say=lambda word, **_: word,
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
    assert "word" not in told and told["in_words"][0] == "curve_lead_borne"
    assert len(told["in_words"]) <= 8 and told["in_words"][-1] == "curve_hides"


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
    for one in ("lead", "above_cash"):
        assert told[one] == pytest.approx(worth[one], rel=1e-3)
    assert f"curve_read_{read.lower()}" in told["in_words"]


def test_returns_on_shut_days_missing_days_and_months_keep_their_place() -> None:
    """A Sunday's return belongs to Friday's close; a day with no row earned nothing, and is told;
    of rows a month apart the first has no beginning, and only begins the rest."""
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
    assert "curve_days_missing" in gone["in_words"]
    stood = measured(SESSIONS[1:], np.where(kept, returns, 0.0), column="ret")
    assert gone["curve"]["return"] == pytest.approx(stood["curve"]["return"], rel=1e-4)

    by_month = np.diff(WORTH[MONTHS]) / WORTH[MONTHS][:-1]
    monthly = measured(SESSIONS[MONTHS[1:]], by_month, column="monthly_return")
    points = measured(SESSIONS[MONTHS[1:]], WORTH[MONTHS[1:]])
    assert monthly["lead"] == pytest.approx(points["lead"]) and monthly["read"]["first_begins"]
    assert "curve_first_begins" in monthly["in_words"]


def test_a_short_rule_is_measured_beside_cash_and_noise_is_told_from_an_edge() -> None:
    """A rule that sells short trails a rising index and still earns more than luck: both are said,
    each by the one mark. The same wiggle with nothing behind it is told as luck by both, and as
    the best of many tries a small edge is no more than that."""
    wiggle = np.random.default_rng(5).normal(0.0, 0.004, len(SESSIONS))
    wiggle -= wiggle.mean()
    rising = MARKET - MARKET.mean() + 0.0008
    short = measured(SESSIONS, wiggle + 0.0005, column="ret", market=rising)
    assert short["lead"]["value"] < 0 < short["above_cash"]["value"]
    assert short["in_words"][:3] == [
        "curve_lead_lost_a_year",
        f"curve_own_{'many' if short['above_cash']['tries_borne'] >= 100 else 'borne'}",
        "curve_own_whose",
    ]
    noise = measured(SESSIONS, wiggle + 0.00002, column="ret", market=MARKET * 0)
    assert noise["lead"]["tries_borne"] == noise["above_cash"]["tries_borne"] == 0
    assert noise["in_words"][:2] == ["curve_lead_luck", "curve_own_luck"]

    small = measured(SESSIONS, wiggle + 0.0003, column="ret", market=MARKET * 0)
    borne = small["lead"]["tries_borne"]
    assert 1 <= borne < 100 and small["in_words"][0] == "curve_lead_borne"
    held = measured(SESSIONS, wiggle + 0.0003, column="ret", market=MARKET * 0, tries=borne)
    lost = measured(SESSIONS, wiggle + 0.0003, column="ret", market=MARKET * 0, tries=borne + 1)
    said = ["curve_lead_more_of" if borne > 1 else "curve_lead_borne", "curve_lead_luck_of"]
    assert [held["in_words"][0], lost["in_words"][0]] == said
    assert lost["in_words"][-1] == "curve_hides_told_its_tries" and lost["tries"] == borne + 1


GAINS = [name for name in WORDS if name.startswith(("curve_lead_", "curve_own_"))]
VERDICTS = ("more than", "told from luck", "tell that from luck", "超出", "优于", "区分", "排除")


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
    own = told["above_cash"]
    assert own["value"] < own["by_luck"]["one_time_in_twenty"]
    assert 1.5 < own["by_luck"]["half_the_time"] / own["error"] < 2.8
    assert told["in_words"][:2] == ["curve_of_a_version", "curve_own_luck_of"]
    assert told["in_words"][-1] == "curve_hides_more" and len(told["in_words"]) <= 8

    tried["v7"] = tried["v7"] + 0.0010
    edge = measured(SESSIONS, tried, **flat)
    assert (edge["read"]["column"], edge["in_words"][1]) == ("v7", "curve_own_more_of")
    kept = measured(SESSIONS, tried, kept="v3", **flat)
    alone = measured(SESSIONS, tried["v3"], column="v3", **flat)
    assert kept["curve"] == alone["curve"] and kept["lead"]["value"] == alone["lead"]["value"]
    assert kept["read"]["versions"]["best"] is False and "by_luck" not in alone["lead"]

    many = measured(SESSIONS, tried, tries=900, **flat)
    marks = [one["above_cash"]["by_luck"]["one_time_in_twenty"] for one in (edge, many)]
    assert marks[0] < marks[1] and many["in_words"][-1] == "curve_hides_told_its_tries"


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
    own, lead = again["above_cash"], again["lead"]
    assert own["by_luck"] == first["above_cash"]["by_luck"] == plain["above_cash"]["by_luck"]
    assert (again["tries_told_now"], "tries_told_now" in plain) == (1, False)
    assert again["in_words"][0] == "curve_told_fewer" and len(again["in_words"]) <= 8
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
    assert one["in_words"][0] == "curve_counted_before"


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
    left = told["read"].get("not_compared")
    assert left == (None if last == "named-twice" else ["none"])
    assert ("curve_left_empty" in told["in_words"]) is (last == "empty")

    alone = measured(SESSIONS, rows, of=["a", named[-1]])
    assert "versions" not in alone["read"] and "tries" not in alone


def test_versions_in_per_cent_are_read_alike_however_little_one_moves() -> None:
    """One that moves by hundredths of a per cent would, alone, pass for shares."""
    tried = {"calm": 4 * RETURNS, "even": 100 * RETURNS, "bold": 200 * RETURNS}
    told = measured(SESSIONS, tried, kept="calm")
    assert told["read"]["as"] == "RETURN_PERCENT" and abs(told["curve"]["return"]) < 0.02
    with pytest.raises(NotHeld, match=r"table\.column_unknown"):
        measured(SESSIONS, tried, kept="lost")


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
    assert alone["above_cash"] == with_one["above_cash"] and "lead" not in alone
    assert alone["in_words"][1] == f"curve_beside_{why}"
    young = measured(SESSIONS[:150], WORTH[:150], **given)
    way = "lost" if young["above_cash"]["value"] <= 0 else "short"
    assert young["in_words"][:2] == [f"curve_own_{way}_over_the_days", f"curve_beside_{why}"]
    assert young["above_cash"]["tries_borne"] is None and young["sessions"] == 149


def test_a_curve_too_short_to_tell_has_a_lead_of_its_days_and_no_tries() -> None:
    """Under two years no count of tries is said, and under one no yearly figure."""
    told = measured(SESSIONS[:200], WORTH[:200])
    assert (told["a_year"], told["lead"]["tries_borne"]) == (False, None)
    assert told["curve"]["return"] == pytest.approx(WORTH[199] / WORTH[0] - 1, rel=1e-4)
    way = "lost" if told["lead"]["value"] <= 0 else "short"
    assert told["in_words"][0] == f"curve_lead_{way}_over_the_days"
    assert "curve_own_whose" not in told["in_words"]


@pytest.mark.parametrize(
    ("given", "code"),
    [
        pytest.param({"worth": np.cumsum(OURS)}, "table.curve_unclear", id="a-total-from-zero"),
        pytest.param({"worth": 9_000 * OURS}, "table.curve_unclear", id="money-by-day"),
        pytest.param(
            {"worth": np.where(np.arange(len(OURS)) == 9, -1.0, OURS)},
            "table.curve_not_worth",
            id="a-day-that-lost-it-all",
        ),
        pytest.param({"worth": ["up"] * len(OURS)}, "table.curve_not_worth", id="words"),
        pytest.param({"tries": 0}, "table.curve_tries", id="no-tries"),
        pytest.param(
            {"days": SESSIONS[:40], "worth": WORTH[:40]}, "analysis.too_few_days", id="few"
        ),
        pytest.param(
            {"days": SESSIONS[[0, 70]], "worth": WORTH[:2]},
            "analysis.too_few_days",
            id="two-points",
        ),
        pytest.param(
            {"names": np.resize(["AAPL", "MSFT"], len(SESSIONS))}, "table.curve_not_one", id="names"
        ),
    ],
)
def test_what_is_no_curve_is_refused_by_name(given: dict[str, Any], code: str) -> None:
    """Each refusal names what to hand over instead."""
    with pytest.raises(NotHeld, match=code):
        measured(**{"days": SESSIONS, "worth": WORTH} | given)
