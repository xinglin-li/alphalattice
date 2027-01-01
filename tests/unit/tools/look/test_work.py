"""What `analyze look` tells of a thing by its name (tools.look)."""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from typing import Any

import numpy as np
import pytest

from alphalattice.protocols.plugin_contract.readers import AtWork, BookNow, Course, NotHeld
from alphalattice.protocols.plugin_contract.tool import Figure
from alphalattice.tools.look import work

TEST_SOURCE = "src/alphalattice/tools/look/work.py"
DAYS = np.arange(np.datetime64("2025-06-02"), np.datetime64("2026-12-22"))
DAYS = DAYS[np.is_busday(DAYS)]
NEW_YEAR = int(np.searchsorted(DAYS, np.datetime64("2025-12-31")))


def _course(name: str = "KO", *, first: int = 0, **changes: Any) -> Course:
    """A share flat at 1 dollar, then in 2026: up a tenth, down a fifth of that, and flat at 1.2."""
    worth = np.ones(len(DAYS))
    worth[NEW_YEAR + 1] = 1.1
    worth[NEW_YEAR + 2] = 0.88
    worth[NEW_YEAR + 3 :] = 1.2
    own: dict[str, Any] = {
        "kind": "SHARE",
        "title": "Coca-Cola",
        "clock": "CLOSE",
        "sessions": DAYS[first:],
        "worth": worth[first:, None],
        "index": np.linspace(1.0, 1.0, len(DAYS))[first:],
        "price": 50.0 * worth[first:],
        "traded": np.full(len(DAYS) - first, 2e6),
    }
    return Course(name=name, **(own | changes))


def _look(*found: Course, held: BookNow | None = None, **given: Any) -> Any:
    def book_now() -> BookNow:
        if held is None:
            raise NotHeld("analysis.nothing_at_work")
        return held

    return work.answer(
        names=[one.name for one in found],
        say=lambda key, **filled: f"{key}({', '.join(map(str, filled.values()))})",
        courses=lambda _names: found,
        book_now=book_now,
        last_filings=lambda _symbol: (),
        **given,
    )


def _values(subject: Any) -> dict[str, float]:
    return {name: one.value for name, one in subject.figures.items()}


@pytest.mark.proves("tools.a_look_tells_what_its_prices_came_to")
def test_latest_swing_uses_earlier_nonoverlapping_windows_in_exchange_order() -> None:
    """A price gap invalidates its own earlier window without shifting later windows."""
    days = np.datetime64("2019-01-01") + np.arange(801)
    rng = np.random.default_rng(1226)
    daily = rng.normal(0, 0.015, len(days) - 1)
    gap = 250
    worth = np.r_[1, (1 + daily).cumprod()]
    worth[gap] = np.nan
    found = _look(
        _course(
            "NVDA",
            sessions=days,
            worth=worth[:, None],
            index=np.ones(len(days)),
            price=None,
            traded=None,
        )
    ).subjects[0]
    daily[gap - 1 : gap + 1] = np.nan
    prior = [daily[end - 21 : end] for end in range(len(daily) - 21, 20, -21)]
    complete = [np.std(one, ddof=1) * np.sqrt(252) for one in prior if np.isfinite(one).all()]
    recent = float(np.std(daily[-21:], ddof=1) * np.sqrt(252))
    low, median, high = np.percentile(complete, [25, 50, 75])
    figures = _values(found)
    assert [
        figures[key]
        for key in (
            "volatility_21_sessions",
            "usual_volatility_21_sessions",
            "volatility_21_sessions_q25",
            "volatility_21_sessions_q75",
            "volatility_21_sessions_ratio",
        )
    ] == pytest.approx([recent, median, low, high, recent / median])
    assert found.facts["volatility_history"]["complete"] == len(complete)
    assert found.facts["volatility_history"]["omitted"] == len(prior) - len(complete)
    current = _course(
        "NVDA",
        sessions=days,
        worth=worth[:, None],
        index=np.ones(len(days)),
        price=None,
        traded=None,
        market=days[-1].item(),
    )
    stale = _course(
        "KO",
        sessions=days[:-1],
        worth=worth[:-1, None],
        index=np.ones(len(days) - 1),
        price=None,
        traded=None,
        market=days[-1].item(),
    )
    (alone,) = _look(stale).subjects
    beside_stale, timely = _look(stale, current).subjects
    for subject in (alone, beside_stale):
        assert "volatility_21_sessions" not in subject.figures
        assert subject.facts["volatility_history"]["reason"] == "RECENT_MISSING_PRICE"
    assert timely.figures["return"].last == days[-2].item()
    assert timely.figures["volatility_21_sessions"].last == days[-1].item()
    daily[-2] = np.nan
    figures, history = work._relative_volatility(daily, days)
    assert figures == {} and history["reason"] == "RECENT_MISSING_PRICE"


@pytest.mark.proves("tools.a_look_tells_what_its_prices_came_to")
def test_a_look_counts_the_last_252_sessions_and_the_year_so_far_beside_them() -> None:
    """Each figure says the days it rests on, and what so few days cannot tell is named."""
    told = _look(_course(), amount=1000.0)
    (one,) = told.subjects
    figures = _values(one)
    assert told.basis == "CLOSE_TO_CLOSE"
    assert figures["return"] == pytest.approx(1.2 / 1.1 - 1.0)
    assert figures["return_this_year"] == pytest.approx(0.2)
    assert figures["worth"] == pytest.approx(1000.0 * 1.2 / 1.1)
    assert figures["deepest_fall_since"] == pytest.approx(-0.2)
    assert figures["deepest_fall"] == pytest.approx(-0.2)
    assert (figures["last_price"], figures["traded_a_day"]) == pytest.approx((60.0, 2e6))
    assert figures["falls_of_5pct"] == 1
    since = one.figures["return"]
    assert (since.first, since.last, since.count) == (DAYS[-253].item(), date(2026, 12, 21), 252)
    assert told.sentence.startswith("through_close(2026-12-21)")
    assert "lately(252, 2026-12-21, then(one_came_swing_fall_in_them(" in told.sentence
    year = one.figures["return_this_year"]
    assert (year.first, year.count) == (date(2025, 12, 31), len(DAYS) - 1 - NEW_YEAR)
    assert _values(_look(_course(), since="2026-01-05").subjects[0])["return_this_year"] == (
        pytest.approx(0.2)
    )
    fell = one.figures["deepest_fall_since"]
    assert (fell.first, fell.last) == (date(2026, 1, 1), date(2026, 1, 2))
    # July 2025 to November 2026 are whole; the worst of so few says little
    assert {(one.figure, one.has) for one in told.lacks} == {
        ("worst_month", 17),
        ("mean_of_worst_months", 17),
    }
    beside = _look(_course("KO", sector="Energy")).following["beside_its_sector"]
    assert beside == {"operation": "ANALYZE_COMPARE", "names": ["KO", "sector:Energy"]}


@pytest.mark.proves("tools.a_look_leaves_out_what_its_days_cannot_tell")
def test_a_young_share_has_no_swing_of_a_year_and_no_return_before_its_first_price() -> None:
    """What is left out is named with what it needs and the days there are. With no day named its
    return is over the days it has, and says how many."""
    young = _course(first=NEW_YEAR + 100)
    lately = _look(young)
    assert lately.subjects[0].figures["return"].count == len(young.sessions) - 1 < 252
    assert lately.sentence.startswith("through_close(2026-12-21)")
    assert f"lately({len(young.sessions) - 1}, 2026-12-21, then(one_came(" in lately.sentence
    assert "return_this_year" in {one.figure for one in lately.lacks}
    told = _look(young, since="2025-12-31")
    figures = _values(told.subjects[0])
    has = len(DAYS) - NEW_YEAR - 100
    lacks = {one.figure: one.has for one in told.lacks}
    left = ("return", "volatility_annualized", "deepest_fall")
    assert not {*left} & set(figures)
    assert {name: lacks[name] for name in left} == dict.fromkeys(left, has)
    assert "no_price_by(2025-12-31" in told.sentence
    first = str(DAYS[NEW_YEAR + 100])
    assert told.following["since_its_first_day"]["since"] == first


@pytest.mark.proves("tools.a_look_tells_what_its_prices_came_to")
def test_things_side_by_side_are_told_over_the_days_all_of_them_have() -> None:
    """The younger one's first day is where both are counted from, and the answer says so."""
    young = _course("NEW", first=NEW_YEAR + 3)
    old, new = _look(_course(), young, since="2025-12-31").subjects
    first = DAYS[NEW_YEAR + 3].item()
    assert old.figures["return"].first == new.figures["return"].first == first
    assert _values(old)["return"] == _values(new)["return"] == pytest.approx(0.0)
    said = _look(_course(), young, since="2025-12-31").deceives
    assert f"shorter(2025-12-31, {first})" in said


@pytest.mark.proves("tools.a_look_tells_what_its_prices_came_to")
def test_each_strategys_days_are_told_with_the_cost_they_bear() -> None:
    """One strategy's two books, run at different costs, come to two returns: the cost says why."""
    run = {"title": "Trend", "clock": "OPEN", "price": None, "traded": None}
    held = _course("book", kind="BOOK", cost="5", lived=date(2026, 12, 1), **run)
    named = _course("strategy:trend", kind="STRATEGY", cost="7", **run)
    said = _look(named, held).deceives
    assert {"replayed(Trend, 7)", "lived(2026-12-01, Trend, 5)"} <= set(said)


@pytest.mark.proves("tools.a_look_tells_what_its_prices_came_to")
def test_with_the_book_among_the_names_all_are_counted_from_the_next_open() -> None:
    """A strategy asked from a close buys at the open after it, so the others start there too."""
    book = _course("book", kind="BOOK", clock="OPEN", price=None, traded=None)
    held = BookNow(
        day=date(2026, 12, 22),
        task="day",
        weights={"KO": 0.7, "PEP": 0.3},
        position_basis="OBSERVED_RESEARCH_ENTRY",
        readback_operation="RESEARCH_UPDATE_READBACK",
    )
    told = _look(_course(clock="OPEN"), book, held=held)
    share, own = told.subjects
    assert told.basis == "OPEN_TO_OPEN"
    assert share.figures["return"].first == own.figures["return"].first == date(2026, 1, 1)
    assert _values(own)["return"] == pytest.approx(1.2 / 1.1 - 1.0)
    assert (_values(own)["holdings"], _values(own)["largest_weight"]) == (2, 0.7)
    assert own.facts["largest"] == "KO"
    assert share.facts["in_the_book"] == {
        "weight": 0.7,
        "rank": 1,
        "of": 2,
        "positions_for": "2026-12-22",
    }
    assert told.following["the_books_risk"] == {"operation": "BOOK_RISK", "task_id": "day"}


@pytest.mark.proves("tools.a_look_tells_what_its_prices_came_to")
@pytest.mark.parametrize(
    ("in_use", "basis", "known"),
    [
        (True, "OBSERVED_RESEARCH_ENTRY", True),
        (False, "OBSERVED_RESEARCH_ENTRY", False),
        (True, "CONDITIONAL_ESTIMATE", False),
    ],
)
def test_a_shares_answer_only_names_an_observed_position_of_the_running_book(in_use, basis, known):
    held = BookNow(date(2026, 12, 22), "day", {"KO": 0.5}, "Trend", in_use, position_basis=basis)
    (one,) = _look(_course(name="KO"), held=held).subjects
    assert ("in_the_book" in one.facts) == known


@pytest.mark.proves("tools.a_look_tells_what_its_prices_came_to")
@pytest.mark.parametrize("in_use", [True, False])
def test_the_first_delivery_tells_its_holdings_and_offers_the_dated_risk(in_use):
    """The book is known even when it has no returns to calculate."""

    def courses(_names):
        raise NotHeld("analysis.strategy_without_a_day", asked="book")

    held = BookNow(
        date(2026, 12, 22),
        "day",
        {"KO": 0.7, "PEP": 0.2},
        "Trend",
        in_use,
        position_basis="OBSERVED_RESEARCH_ENTRY",
        readback_operation="RESEARCH_UPDATE_READBACK",
        other_running=(("second", "Another Strategy"),) if in_use else (),
        stopped_on=None if in_use else date(2026, 12, 23),
    )
    told = work.answer(
        names=["book"],
        say=lambda key, **_: key,
        courses=courses,
        book_now=lambda: held,
        last_filings=lambda _: (),
    )
    (own,) = told.subjects
    assert (told.basis, own.title) == ("POSITIONS", "Trend")
    assert _values(own) == {"holdings": 2, "largest_weight": 0.7}
    assert own.facts == {
        "largest": "KO",
        "positions_for": "2026-12-22",
        "positions_strategy": "Trend",
        "positions_in_use": in_use,
        "position_basis": "OBSERVED_RESEARCH_ENTRY",
        **(
            {"other_running_strategies": ["Another Strategy"]}
            if in_use
            else {"stopped_on": "2026-12-23"}
        ),
    }
    if in_use:
        assert told.following["other_strategy_1"] == {
            "operation": "RESEARCH_UPDATE_READBACK",
            "strategy_package_id": "second",
        }
    else:
        assert "holdings_stopped" in told.sentence
    assert told.following["the_books_risk"] == {"operation": "BOOK_RISK", "task_id": "day"}


@pytest.mark.proves("tools.a_look_leaves_out_what_its_days_cannot_tell")
@pytest.mark.parametrize(
    ("since", "code"),
    [("2026-13-01", "day_invalid"), ("2026-12-21", "no_close_since")],
    ids=["no such day", "the last day itself"],
)
def test_a_day_nothing_can_be_counted_from_is_refused_by_name(since: str, code: str) -> None:
    with pytest.raises(NotHeld, match=f"analysis.{code}") as refused:
        _look(_course(), since=since)
    assert refused.value.said == {"asked": since}


@pytest.mark.proves("tools.a_look_leaves_out_what_its_days_cannot_tell")
def test_a_session_without_a_price_is_no_quiet_day() -> None:
    """Its day and the next are counted in nothing, and a last day after it has no return."""
    whole, gone = _course(), _course()
    gone.worth[NEW_YEAR + 50] = np.nan
    had, has = (_look(one).subjects[0].figures["falls_of_5pct"].count for one in (whole, gone))
    assert (had, has) == (len(DAYS) - 1, len(DAYS) - 3)
    late = _course()
    late.worth[-2] = np.nan
    told = _look(late)
    assert "last_day" not in told.subjects[0].figures
    assert {"last_day", "last_day_stands"} <= {one.figure for one in told.lacks}


@pytest.mark.proves("tools.a_look_tells_what_its_prices_came_to")
def test_things_that_end_on_other_days_end_together_and_the_index_with_them() -> None:
    """Each that goes on is named with its own last day; an index that ends before says so."""
    rising = np.linspace(1.0, 2.0, len(DAYS))
    ends = {"KO": -3, "PEP": -1, "VTI": None}
    found = [_course(name, title=name, index=rising).on(DAYS[:end]) for name, end in ends.items()]
    told = _look(*found)
    begun = told.subjects[0].figures["return"].first
    for one in told.subjects:
        assert one.figures["return"].last == DAYS[-4].item()
        index = one.figures["index_return"]
        assert (index.first, index.last, index.count) == (begun, DAYS[-4].item(), 252)
        assert index.value == pytest.approx(rising[-4] / rising[-256] - 1.0)
    assert f"late({DAYS[-4]}, PEP ({DAYS[-2]}), VTI ({DAYS[-1]}))" in told.deceives
    rising[-6:] = np.nan
    short = _look(*(replace(one, index=rising[: len(one.sessions)]) for one in found))
    assert short.subjects[0].figures["index_return"].last == DAYS[-7].item()


@pytest.mark.proves("tools.a_look_leaves_out_what_its_days_cannot_tell")
def test_a_sector_is_told_from_the_days_its_companies_have() -> None:
    """One company from the start, one that comes in later; before the first no day is counted."""
    worth = np.column_stack([_course().worth[:, 0], _course().worth[:, 0] * 2])
    worth[: NEW_YEAR + 2, 1] = np.nan
    worth[:5] = np.nan
    industry = _course("sector:X", kind="SECTOR", worth=worth, price=None, traded=None)
    (told,) = _look(industry).subjects
    assert told.figures["falls_of_5pct"].count == len(DAYS) - 6
    # the later one was not there at the start of either span
    assert told.figures["return"].value == pytest.approx(1.2 / 1.1 - 1.0)
    assert told.figures["return_this_year"].value == pytest.approx(0.2)
    empty = _look(industry, since=str(DAYS[2]))
    assert "return" not in empty.subjects[0].figures
    assert "return" in {one.figure for one in empty.lacks}


@pytest.mark.proves("tools.a_look_leaves_out_what_its_days_cannot_tell")
def test_a_price_that_never_moved_has_a_swing_of_nothing_and_no_error() -> None:
    flat = _course(worth=np.ones((len(DAYS), 1)), price=np.full(len(DAYS), 50.0))
    swing = _look(flat).subjects[0].figures["volatility_annualized"]
    assert (swing.value, swing.error) == (0.0, None)
    with pytest.raises(ValueError, match="a finite number"):
        Figure(float("nan"))


@pytest.mark.proves("tools.a_look_tells_what_its_prices_came_to")
def test_a_book_that_holds_cash_alone_is_told_without_a_largest_holding() -> None:
    book = _course("book", kind="BOOK", clock="OPEN", price=None, traded=None, cost="5")
    (told,) = _look(book, held=BookNow(date(2026, 12, 22), "day", {})).subjects
    assert told.figures["holdings"].value == 0
    assert "largest_weight" not in told.figures and "largest" not in told.facts
    assert told.facts["positions_for"] == "2026-12-22"


@pytest.mark.proves("tools.a_look_tells_what_its_prices_came_to")
def test_with_several_at_work_each_stands_in_the_first_lines() -> None:
    """Each with its day or what it waits for, before the one that is told whole."""
    each = (
        AtWork("Trend", "trend", date(2026, 12, 22), 2, "Its prices are not in."),
        AtWork("Calm", "calm", None, None, "Calm has no day yet."),
    )
    held = BookNow(date(2026, 12, 22), "day", {"KO": 0.7, "PEP": 0.2}, "Trend", True, at_work=each)

    def courses(_names):
        raise NotHeld("analysis.strategy_without_a_day", asked="book")

    told = work.answer(
        names=["book"],
        say=lambda key, **slots: " ".join([key, *map(str, slots.values())]),
        courses=courses,
        book_now=lambda: held,
        last_filings=lambda _: (),
    )
    places = [
        told.sentence.index(part)
        for part in (
            *("holdings_several 2", "holdings_settled Trend 2026-12-22 2"),
            *("holdings_put_off Trend Its prices", "Calm has no day yet."),
            *("holdings_apart", "holdings_told Trend"),
        )
    ]
    assert places == sorted(places)
    (own,) = told.subjects
    assert [row["positions_for"] for row in own.facts["strategies_at_work"]] == ["2026-12-22", None]


@pytest.mark.proves("tools.a_look_tells_what_its_prices_came_to")
@pytest.mark.parametrize("check", ["legacy reader", "proposal basis"])
def test_a_holdings_answer_reads_its_own_delivery_and_names_its_basis(check):
    """A legacy delivery has its old reader, and a proposal is identified as such."""
    held = BookNow(
        day=date(2026, 12, 22),
        task="legacy-day",
        weights={"KO": 1.0},
        strategy="Trend",
        in_use=True,
        position_basis="CONDITIONAL_ESTIMATE",
        readback_operation="PORTFOLIO_UPDATE_READBACK",
    )

    def courses(_names):
        raise NotHeld("analysis.strategy_without_a_day", asked="book")

    told = work.answer(
        names=["book"],
        say=lambda key, **_: key,
        courses=courses,
        book_now=lambda: held,
        last_filings=lambda _: (),
    )
    if check == "legacy reader":
        assert told.following == {
            "dated_positions": {"operation": "PORTFOLIO_UPDATE_READBACK", "task_id": "legacy-day"},
        }
    else:
        (own,) = told.subjects
        assert own.facts.get("position_basis") == "CONDITIONAL_ESTIMATE"
        assert "holdings_proposed" in told.sentence


@pytest.mark.proves("tools.a_look_tells_what_its_prices_came_to")
def test_a_historical_look_uses_the_requested_span_for_every_figure() -> None:
    one = _course()
    daily = one.worth[NEW_YEAR + 1 : NEW_YEAR + 5, 0] / one.worth[NEW_YEAR : NEW_YEAR + 4, 0] - 1
    first = date(2025, 12, 31)
    last = date(2026, 1, 6)
    told = _look(one, since=first.isoformat(), until=last.isoformat())
    assert "known_today" in told.sentence
    figures = told.subjects[0].figures
    assert figures["return"].value == pytest.approx(0.2)
    assert figures["volatility_annualized"].value == pytest.approx(
        np.std(daily, ddof=1) * np.sqrt(252)
    )
    assert all(figure.first is None or first <= figure.first for figure in figures.values())
    assert all(figure.last is None or figure.last <= last for figure in figures.values())
    weekend = _look(one, since=first.isoformat(), until="2026-01-04")
    assert weekend.subjects[0].figures["return"].last == date(2026, 1, 2)
    assert weekend.sentence.startswith("through_previous_close(2026-01-02, 2026-01-04)")
    # a swing over the asked days is never told as the last 252 sessions', nor of a few days at all
    assert "one_came(Coca-Cola, +20.0%)" in told.sentence
    longer = _look(one, since="2025-06-02", until="2026-03-31").sentence
    assert "one_came_swing_fall_in_them(Coca-Cola, +20.0%, " in longer
    younger = _look(one, since="2025-01-02", until="2026-03-31").sentence
    assert "no_price_by(2025-01-02, one_swing_fall_in_them(Coca-Cola, " in younger


@pytest.mark.proves("tools.a_look_tells_what_its_prices_came_to")
@pytest.mark.parametrize(
    ("until", "code"),
    [("2025-12-30", "analysis.until_before_since"), ("2027-01-01", "analysis.until_after_close")],
)
def test_a_historical_look_refuses_an_invalid_end_by_name(until: str, code: str) -> None:
    with pytest.raises(NotHeld, match=code) as error:
        _look(_course(), since="2025-12-31", until=until)
    assert error.value.said["until"] == until


@pytest.mark.proves("tools.a_look_tells_what_its_prices_came_to")
@pytest.mark.parametrize(
    ("today", "place"), [(0.05, "99.9"), (-0.05, "0.1")], ids=["a rise", "a fall"]
)
def test_a_look_opens_with_its_last_day_beside_the_swing_it_had_until_then(today, place):
    """The day itself is no part of the swing it is set beside, a day asked from has none, and a
    session without a price among the 21 leaves it untold."""
    daily = np.r_[np.random.default_rng(5).normal(0, 0.01, len(DAYS) - 2), today]
    worth = np.r_[1.0, (1 + daily).cumprod()]
    course = _course(worth=worth[:, None], price=50.0 * worth)
    told = _look(course)
    times = told.subjects[0].figures["last_day_in_swings"]
    assert times.value == pytest.approx(0.05 / np.std(daily[-22:-1], ddof=1))
    assert (times.first, times.last, times.count) == (DAYS[-22].item(), date(2026, 12, 21), 21)
    said = f"today_first(today(Coca-Cola, {today:+.1%}, 2026-12-21, {times.value:.1f}, {place})"
    assert said in told.sentence
    assert "today" not in _look(course, since="2026-01-05").sentence.replace("known_today", "")
    worth[-12] = np.nan
    halted = _look(_course(worth=worth[:, None], price=50.0 * worth))
    assert "last_day_in_swings" not in halted.subjects[0].figures
    assert "last_day" in halted.subjects[0].figures and "today_first" not in halted.sentence
