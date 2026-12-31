"""What `analyze relate` says one thing moves with (tools.relate)."""

from __future__ import annotations

from typing import Any

import numpy as np
import pytest

from alphalattice.protocols.plugin_contract.readers import Course, NotHeld
from alphalattice.tools.relate import work

TEST_SOURCE = "src/alphalattice/tools/relate/work.py"
DAYS = np.arange(np.datetime64("2025-01-02"), np.datetime64("2026-12-22"))
DAYS = DAYS[np.is_busday(DAYS)]
_RNG = np.random.default_rng(5)
MARKET, OIL, OWN, OTHER = _RNG.normal(0.0, 0.01, (4, len(DAYS) - 1))
"""Series with nothing in common: the market's days, an industry's, a company's own, one more."""


def _course(name: str, *daily: Any, **changes: Any) -> Course:
    """A thing whose return each session is the one given, a column each for a Sector."""
    worth = np.column_stack([np.cumprod(np.r_[1.0, 1.0 + one]) for one in daily])
    own: dict[str, Any] = {"kind": "SHARE", "title": name, "clock": "CLOSE", "sessions": DAYS}
    return Course(name=name, **(own | {"worth": worth, "index": worth[:, 0]} | changes))


SPY = _course("SPY", MARKET, kind="INDEX")


def _relate(
    asked: Course,
    *beside: Course,
    names: Any = (),
    since: str | None = None,
    until: str | None = None,
) -> Any:
    """The Host's courses, asked once: the names, then SPY and the asked one's Sector."""
    held = {one.name: one for one in (asked, SPY, *beside)}
    sector = f"sector:{asked.sector}"
    also = ("SPY", *((sector,) if asked.sector else ()))
    return work.answer(
        names=[asked.name, *names],
        say=lambda key, **filled: f"{key}({', '.join(map(str, filled.values()))})",
        courses=lambda names, *, every, beside: tuple(
            held[one] for one in dict.fromkeys((*names, *also)) if beside and every
        ),
        since=since,
        until=until,
    )


def _energy(asked: Any, *others: Any) -> Course:
    members = ("XOM", *(f"N{at}" for at, _ in enumerate(others)))
    return _course("sector:Energy", asked, *others, kind="SECTOR", members=members)


@pytest.mark.proves("tools.what_a_thing_moves_with_is_counted_once")
def test_a_share_is_set_on_the_market_then_on_its_sector_without_itself() -> None:
    """Made of twice the market and half its industry, it gives those numbers back, and the two
    explain all of it between them."""
    own = 2.0 * MARKET + 0.5 * OIL
    asked = _course("XOM", own, sector="Energy")
    told = _relate(asked, _energy(own, OIL + 0.001, OIL - 0.001))
    first, market, sector = told.subjects
    assert (market.name, sector.name) == ("SPY", "sector:Energy")
    assert sector.facts == {"companies": 2, "without": "XOM"}
    assert market.figures["slope"].value == pytest.approx(2.0)
    assert sector.figures["slope"].value == pytest.approx(0.5)
    assert first.figures["explained"].value == pytest.approx(1.0)
    parts = [one.figures["adds"].value for one in (market, sector)]
    alone = market.figures["correlation"].value
    assert parts == pytest.approx([alone**2, 1.0 - alone**2])
    assert first.figures["explained"].count == 252
    assert told.following["beside_its_sector"]["names"] == ["XOM", "sector:Energy"]


@pytest.mark.proves("tools.what_a_thing_moves_with_is_counted_once")
def test_what_two_of_them_share_is_counted_for_the_one_named_first() -> None:
    """The second is the first with noise of its own, so it adds next to nothing."""
    asked = _course("KO", OIL + 0.2 * OWN)
    first, second = _course("A", OIL), _course("B", OIL + 0.1 * OTHER)
    _, _, one, other = _relate(asked, first, second, names=["A", "B"]).subjects
    assert one.figures["adds"].value > 0.9 and other.figures["adds"].value < 0.01
    assert other.figures["correlation"].value > 0.9


@pytest.mark.proves("tools.a_slope_that_changed_says_by_how_much_and_how_sure")
def test_a_slope_of_the_last_quarter_is_set_against_the_year_before_it() -> None:
    late = np.arange(len(MARKET)) >= len(MARKET) - 63
    asked = _course("KO", np.where(late, 2.0, 1.0) * MARKET + 0.1 * OWN)
    told = _relate(asked)
    market = told.subjects[1].figures
    spans = [market[f"slope_{one}"] for one in ("before", "lately", "change")]
    assert [one.value for one in spans] == pytest.approx([1.0, 2.0, 1.0], abs=0.05)
    assert [one.count for one in spans] == [252, 63, 315]
    before, lately, change = (one.error for one in spans)
    assert change == pytest.approx(np.hypot(before, lately), rel=0.02)
    assert "within_luck()" not in told.deceives
    assert "within_luck()" in _relate(_course("KO", MARKET + OWN)).deceives


@pytest.mark.proves("tools.what_a_thing_moves_with_is_counted_once")
def test_the_markets_worst_twentieth_of_days_says_how_many_it_rests_on() -> None:
    told = _relate(_course("KO", 2.0 * MARKET + 0.001))
    market = told.subjects[1].figures
    worst = np.sort(MARKET[-252:])[:13].mean()
    assert market["its_worst_days"].value == pytest.approx(worst)
    assert market["on_its_worst_days"].value == pytest.approx(2.0 * worst + 0.001)
    assert market["on_its_worst_days"].count == 13


@pytest.mark.proves("tools.a_slope_that_changed_says_by_how_much_and_how_sure")
def test_a_young_share_has_no_change_of_slope() -> None:
    young = _course("NEW", MARKET + OWN).on(DAYS[-101:])
    told = _relate(young)
    assert told.subjects[0].figures["explained"].count == 100
    assert "slope_change" not in told.subjects[1].figures
    assert [(one.figure, one.needs, one.has) for one in told.lacks] == [
        ("slope_change", "315 sessions", 100)
    ]


@pytest.mark.proves("tools.a_slope_that_changed_says_by_how_much_and_how_sure")
def test_a_thing_that_stood_still_lately_has_no_slope_lately() -> None:
    late = np.arange(len(MARKET)) >= len(MARKET) - 63
    still = _course("STILL", np.where(late, 0.0, OIL))
    told = _relate(_course("KO", MARKET + OWN), still, names=["STILL"])
    assert ["slope_change" in one.figures for one in told.subjects[1:]] == [True, False]
    assert [(one.name, one.figure) for one in told.lacks] == [("STILL", "slope_change")]


@pytest.mark.proves("tools.what_a_thing_moves_with_is_counted_once")
def test_what_explains_nothing_of_its_own_is_refused_by_name() -> None:
    """The index alone, one thing twice, a price that stood still, and a fourth thing beside."""
    asked, twin = _course("KO", MARKET + OWN), _course("TWIN", 3.0 * MARKET)
    still = _course("STILL", 0.0 * MARKET)
    many = [_course(name, OWN + at * OIL) for at, name in enumerate("ABCD", start=1)]
    for found, names, code, said in (
        ((SPY,), (), "another_name_needed", "SPY"),
        ((asked, twin), ("TWIN",), "no_moves_of_its_own", "TWIN"),
        ((asked, still), ("STILL",), "no_moves_of_its_own", "STILL"),
        ((asked, *many), tuple("ABCD"), "too_many_beside", "D"),
    ):
        with pytest.raises(NotHeld, match=f"analysis.{code}") as refused:
            _relate(*found, names=names)
        assert refused.value.said == {"asked": said}


@pytest.mark.proves("tools.what_a_thing_moves_with_is_counted_once")
def test_historical_relationship_uses_no_regressions_after_that_span() -> None:
    first = _course("XOM", MARKET * 0.7 + OWN * 0.4)
    told = _relate(first, since="2025-06-02", until="2026-05-31")
    by_market = told.subjects[1].figures
    cutoff = np.datetime64("2026-05-29").item()
    assert all(figure.last == cutoff for figure in by_market.values())
    assert "slope_change" not in by_market
    assert told.sentence.startswith("through_previous_close(2026-05-29, 2026-05-31)")
