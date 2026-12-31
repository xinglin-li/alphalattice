"""What `analyze compare` says of things side by side (tools.compare)."""

from __future__ import annotations

import re
from dataclasses import replace
from datetime import date
from typing import Any

import numpy as np
import pytest

from alphalattice.protocols.plugin_contract.readers import Course, NotHeld
from alphalattice.tools.compare import work

TEST_SOURCE = "src/alphalattice/tools/compare/work.py"
DAYS = np.arange(np.datetime64("2023-01-03"), np.datetime64("2026-12-22"))
DAYS = DAYS[np.is_busday(DAYS)]
SWING = np.where(np.arange(len(DAYS) - 1) % 2, 0.01, -0.01)
"""A day up, a day down, as many of each: it averages nothing."""


def _course(name: str, daily: Any = 0.0, **changes: Any) -> Course:
    """A thing whose return each session is the one given."""
    worth = np.cumprod(np.r_[1.0, 1.0 + np.broadcast_to(daily, len(DAYS) - 1)])
    own: dict[str, Any] = {"kind": "SHARE", "title": name, "clock": "CLOSE", "sessions": DAYS}
    return Course(name=name, **(own | {"worth": worth[:, None], "index": worth} | changes))


def _compare(*found: Course, since: str | None = None, until: str | None = None) -> Any:
    return work.answer(
        names=[one.name for one in found],
        say=lambda key, **filled: f"{key}({', '.join(map(str, filled.values()))})",
        courses=lambda _names, *, every: found if every else (),
        since=since,
        until=until,
    )


def _values(subject: Any) -> dict[str, float]:
    return {name: one.value for name, one in subject.figures.items()}


@pytest.mark.proves("tools.a_difference_is_told_with_how_sure_it_is")
def test_a_lead_is_the_average_day_above_the_first_with_its_error_and_its_word() -> None:
    """One that gains a thousandth more each day leads by 252 of them a year. A steady lead is no
    luck, and one a twentieth of it, in the same swings, is not told apart."""
    steady, small, behind = (
        _course(name, by + SWING) for name, by in (("A", 0.001), ("B", 0.00001), ("C", -0.001))
    )
    told = _compare(_course("KO"), steady, small, behind)
    first, *others = told.subjects
    assert "verdict" not in first.facts and "lead_a_year" not in first.figures
    assert [one.facts["verdict"] for one in others] == ["better", "not told apart", "worse"]
    assert {one.facts["beside"] for one in others} == {"KO"}
    leads = [one.figures["lead_a_year"] for one in others]
    assert [one.value for one in leads] == pytest.approx([0.252, 0.00252, -0.252], abs=1e-4)
    assert (leads[0].first, leads[0].last) == (date(2023, 1, 3), date(2026, 12, 21))
    assert leads[0].count == len(DAYS) - 1
    # 21 days up and down in turn come to one day of the swing; there are 1034 / 21 such runs
    assert leads[0].error == pytest.approx(0.01 / 21 * 252 * np.sqrt(21 / 1034), rel=1e-3)
    assert told.following["what_it_moves_with"]["names"] == ["A", "KO"]
    assert "does_their_gap_close" not in told.following  # it is a question of two
    alike = _compare(_course("KO"), small).following
    assert alike == {"does_their_gap_close": {"operation": "ANALYZE_GAP", "pair": ["KO", "B"]}}
    assert not _compare(_course("KO"), replace(small, kind="SECTOR")).following


@pytest.mark.proves("tools.a_difference_is_told_with_how_sure_it_is")
def test_a_session_one_has_no_price_on_leaves_its_return_and_its_fall_of_the_others() -> None:
    """A day nothing is known of ends no path: what each came to is told of the sessions around
    it. A Sector none of whose companies was there all along is refused by name."""
    whole = _course("A", np.where(np.arange(len(DAYS) - 1) == 500, -0.2, 0.001))
    holed = whole.worth.copy()
    holed[600] = np.nan
    told = _compare(_course("KO"), replace(whole, worth=holed), since=str(DAYS[0]))
    told = told.subjects[1].figures
    assert told["return"].value == pytest.approx(whole.worth[-1, 0] / 1.001**2 - 1.0)
    assert told["deepest_fall_since"].value == pytest.approx(-0.2)
    assert told["return"].count == len(DAYS) - 3
    left, came = (np.where(at, 1.0, np.nan) for at in (DAYS[600] > DAYS, DAYS[599] <= DAYS))
    changed = replace(whole, kind="SECTOR", worth=np.column_stack([left, came]))
    with pytest.raises(NotHeld, match=r"analysis\.no_day_in_common"):
        _compare(_course("KO"), changed)


@pytest.mark.proves("tools.a_difference_is_told_with_how_sure_it_is")
def test_the_more_are_compared_the_larger_a_lead_each_needs() -> None:
    """The same lead that stands beside one other does not beside four. How many more years would
    tell follows from an error that narrows as the root of the years."""
    rng = np.random.default_rng(11)
    noise = rng.normal(0.0, 0.01, len(DAYS) - 1)
    noise -= noise.mean()
    alone = _compare(_course("KO"), _course("A", noise)).subjects[1].figures
    by = 1.05 * alone["lead_needed"].value / 252
    led = _course("A", noise + by)
    assert _compare(_course("KO"), led).subjects[1].facts["verdict"] == "better"
    many = _compare(_course("KO"), led, *(_course(name, SWING) for name in "BCD")).subjects[1]
    assert many.facts["verdict"] == "not told apart"
    figures, years = _values(many), (len(DAYS) - 1) / 252

    def needed(more: float) -> float:
        return float(figures["lead_needed"] * np.sqrt(years / (years + more)))

    more = figures["more_years"]  # whole years, the first at which the lead is enough
    assert (
        more == int(more)
        and f"later({int(more)})"
        in _compare(_course("KO"), led, *(_course(name, SWING) for name in "BCD")).sentence
    )
    assert needed(more) <= figures["lead_a_year"] < needed(more - 1)


@pytest.mark.proves("tools.a_difference_is_told_with_how_sure_it_is")
def test_a_lead_of_the_average_day_may_leave_its_holder_with_less() -> None:
    """Swinging by a tenth costs a holder more than the larger average day brings."""
    told = _compare(_course("KO", 0.0001), _course("WILD", 0.0002 + 10 * SWING))
    wild = _values(told.subjects[1])
    assert wild["lead_a_year"] > 0 > wild["return"] - _values(told.subjects[0])["return"]
    # with no day named, the returns are a year's and the lead rests on every day they share
    spans = [told.subjects[1].figures[one].count for one in ("return", "lead_a_year")]
    assert spans == [252, len(DAYS) - 1]
    # what each came to over those days is said before whose average day was ahead
    (said,) = re.findall(r"over_all_came\((.*)\)", told.sentence)
    ko, wild_came = (float(one) for one in re.findall(r"came\([^,]+, ([+-][\d.]+)%", said))
    assert wild_came < 0 < ko and said.index("came(") < said.index("ahead_a_year(")
    assert "compounded(WILD, KO)" in told.deceives


@pytest.mark.proves("tools.a_difference_is_told_with_how_sure_it_is")
def test_a_lead_shown_on_todays_companies_cannot_be_told() -> None:
    """Whichever is named first. Behind the index, the same list makes the word no kinder."""
    fund = _course("SPY", SWING, kind="INDEX")
    ahead, behind = (
        _course("strategy:x", by + SWING, kind="STRATEGY", cost="5", todays_members=True)
        for by in (0.001, -0.001)
    )
    for pair in ((fund, ahead), (ahead, fund)):
        told = _compare(*pair)
        assert told.subjects[1].facts["verdict"] == "cannot be told"
        assert "cannot_be_told()" in told.sentence and "todays_members(strategy:x)" in told.deceives
        assert not told.following
    assert _compare(fund, behind).subjects[1].facts["verdict"] == "worse"
    its_own = replace(ahead, todays_members=False)
    assert _compare(fund, its_own).subjects[1].facts["verdict"] == "better"


@pytest.mark.proves("tools.a_difference_is_told_with_how_sure_it_is")
def test_no_word_is_given_on_a_file_that_was_judged() -> None:
    """The versions tried are not counted here, and the last of many that know nothing leads the
    first by more than luck gives two: its lead is told with its error, whichever is named first,
    and the others of the question keep their word and the lead they need."""
    share = _course("A", 0.001 + SWING)
    first, best = (
        _course(name, by + SWING, kind="STRATEGY", judged=True)
        for name, by in (("strategy:first", 0.0), ("strategy:best", 0.001 + SWING))
    )
    for pair in ((first, best), (best, first), (_course("KO"), best), (best, _course("KO"))):
        told = _compare(*pair)
        assert set(told.subjects[1].facts) == {"beside"} and not told.following
        assert told.subjects[1].figures["lead_a_year"].error
        assert not {"lead_needed", "more_years"} & told.subjects[1].figures.keys()
        assert "tries_not_counted()" in told.sentence and "better()" not in told.sentence
    with_it = _compare(_course("KO"), best, share).subjects[2]
    alone = _compare(_course("KO"), share).subjects[1]
    assert with_it.facts["verdict"] == "better"
    assert with_it.figures["lead_needed"] == alone.figures["lead_needed"]


@pytest.mark.proves("tools.a_difference_is_told_with_how_sure_it_is")
def test_one_thing_by_two_names_leads_itself_by_nothing() -> None:
    """What rounding leaves between them is no lead."""
    ours = _course("book", 0.001 + SWING, kind="BOOK", cost="5", lived=date(2026, 12, 1))
    same = _course("strategy:x", 0.001 + SWING, kind="STRATEGY", cost="7")
    told = _compare(ours, replace(same, worth=same.worth * 1.7))  # the last bit differs
    lead = told.subjects[1].figures["lead_a_year"]
    assert (lead.value, lead.error) == (0.0, 0.0)
    assert told.subjects[1].facts["verdict"] == "not told apart"
    assert "better()" in _compare(_course("KO"), _course("A", 0.001)).sentence  # nor any error
    assert "same()" in told.sentence
    # the day one went to work, and the costs that may set two books of one strategy apart
    assert told.deceives == ["lived(book, 5, 2026-12-01)", "replayed(strategy:x, 7)"]


@pytest.mark.proves("tools.things_are_compared_over_the_same_days_alone")
def test_a_session_one_has_no_price_for_leaves_no_return_across_the_gap() -> None:
    """The day without a price goes, and the day after it, whose return would span both."""
    kept = np.delete(np.arange(len(DAYS)), 500)
    whole = _course("KO", 0.001)
    young = Course(
        name="NEW",
        kind="SHARE",
        title="NEW",
        clock="CLOSE",
        sessions=DAYS[kept][100:],
        worth=whole.worth[kept][100:],
        index=whole.index[kept][100:],
    )
    # what each came to is of those same sessions, the one with every price too
    told = _compare(whole, young, since="2023-01-02")
    came = [_values(one)["return"] for one in told.subjects]
    assert came == pytest.approx([1.001 ** (len(DAYS) - 103) - 1.0] * 2)
    lead = told.subjects[1].figures["lead_a_year"]
    assert lead.count == len(DAYS) - 1 - 100 - 2
    assert lead.value == 0.0
    assert told.deceives == [f"shorter(2023-01-02, {DAYS[100]})", "left_out(2)"]


@pytest.mark.proves("tools.things_are_compared_over_the_same_days_alone")
def test_under_a_year_a_lead_is_told_for_its_days_and_under_two_no_word_is_given() -> None:
    """A tenth of a year at a thousandth a day is no yearly quarter."""
    ours = _course("KO"), _course("A", 0.001 + SWING)
    part = _compare(*ours, since=str(DAYS[-101])).subjects[1]
    assert _values(part)["lead_over_the_days"] == pytest.approx(0.1)
    assert "lead_a_year" not in part.figures and part.facts["verdict"] == "too short"
    year = _compare(*ours, since=str(DAYS[-301]))
    assert _values(year.subjects[1])["lead_a_year"] == pytest.approx(0.252)
    assert year.subjects[1].facts["verdict"] == "too short"
    (short,) = year.lacks
    assert (short.name, short.figure, short.needs, short.has) == (
        "A",
        "verdict",
        "504 sessions",
        300,
    )
    # a year's swing is never of days before those compared
    assert "volatility_annualized" not in part.figures


@pytest.mark.proves("tools.things_are_compared_over_the_same_days_alone")
@pytest.mark.parametrize(
    ("since", "code"),
    [
        ("2026-13-01", "day_invalid"),
        ("2026-12-21", "no_close_since"),
        ("2026-12-01", "too_few_days"),
    ],
)
def test_days_nothing_can_be_told_of_are_refused_by_name(since: str, code: str) -> None:
    with pytest.raises(NotHeld, match=f"analysis.{code}"):
        _compare(_course("KO"), _course("A"), since=since)


@pytest.mark.proves("tools.things_are_compared_over_the_same_days_alone")
def test_one_name_alone_is_told_what_it_came_to_and_how_another_stands_beside_it() -> None:
    old = _course("KO")
    told, beside = _compare(old, old), _compare(old, _course("A"))
    assert [one.name for one in told.subjects] == ["KO"]
    assert told.subjects[0].figures == beside.subjects[0].figures
    assert "alone(KO, SPY)" in told.sentence


@pytest.mark.proves("tools.things_are_compared_over_the_same_days_alone")
def test_no_day_in_common_is_refused() -> None:
    old, new = _course("KO"), _course("A")
    apart = (old.on(DAYS[:100]), new.on(DAYS[200:]))
    with pytest.raises(NotHeld, match=r"analysis\.no_day_in_common"):
        _compare(*apart)


@pytest.mark.proves("tools.things_are_compared_over_the_same_days_alone")
def test_with_a_strategy_all_are_counted_from_the_first_open_after_the_day() -> None:
    asked = str(DAYS[-301])
    ours = (
        _course("SPY", clock="OPEN", kind="INDEX"),
        _course("book", clock="OPEN", kind="BOOK", cost="5"),
    )
    told = _compare(*ours, since=asked)
    assert told.basis == "OPEN_TO_OPEN"
    assert told.subjects[0].figures["return"].first == DAYS[-300].item()
    assert told.deceives == ["replayed(book, 5)"]


@pytest.mark.proves("tools.a_difference_is_told_with_how_sure_it_is")
def test_historical_comparison_ends_both_its_return_and_its_chance_test_at_the_cutoff() -> None:
    first, second = _course("A", SWING), _course("B", 0.001 + SWING)
    actual_end = np.datetime64("2026-05-29")
    base = np.datetime64("2025-11-03")
    told = _compare(first, second, since=str(base), until="2026-05-31")
    own, beside = told.subjects
    end_index = int(np.searchsorted(DAYS, actual_end))
    base_index = int(np.searchsorted(DAYS, base))
    assert own.figures["return"].value == pytest.approx(
        first.worth[end_index, 0] / first.worth[base_index, 0] - 1
    )
    assert all(
        figure.last == actual_end.item()
        for name, figure in beside.figures.items()
        if name.startswith("lead_")
    )
    assert told.sentence.startswith("through_previous_close(2026-05-29, 2026-05-31)")

    recent = _compare(first, second, until=str(actual_end)).subjects[1]
    assert recent.figures["return"].count == 252
    assert recent.figures["lead_a_year"].first == DAYS[0].item()
    assert recent.figures["lead_a_year"].last == actual_end.item()
