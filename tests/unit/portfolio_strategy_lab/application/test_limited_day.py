"""A day of a strategy's book under the limits its owner set, by hand."""

from __future__ import annotations

from datetime import date
from typing import Any, Final

import numpy as np
import pytest
from pydantic import TypeAdapter

from alphalattice.capabilities.portfolio_backtesting.contracts import FloatArray
from alphalattice.foundation.data_layer.owner_limits import OwnerLimits
from alphalattice.investment.portfolio_strategy_lab.application.limited_day import (
    DayLimits,
    DayRules,
    Fall,
    HeldPast,
    HeldToLimits,
    Settled,
    day_limits,
    fall_now,
    hold_to_limits,
    rules_of,
    shared_out,
)

TEST_SOURCE = "src/alphalattice/investment/portfolio_strategy_lab/application/limited_day.py"

KEPT = TypeAdapter(DayLimits)
AXIS = ("chip-a", "chip-b", "bank", "mine")
SECTORS = {"chip-a": "Technology", "chip-b": "Technology", "bank": "Financials"}
"""Nobody knows the Sector of the mine."""
EVERY = (True,) * 4
FALLEN = Fall(share=0.25, since=date(2026, 9, 1), through=date(2026, 9, 8))


def _held(
    rules: DayRules,
    held: tuple[float, ...],
    asked: tuple[float, ...],
    available: tuple[bool, ...] = EVERY,
) -> tuple[HeldToLimits, DayLimits]:
    wants, has = np.array(asked), np.array(held)

    def one_name(most: FloatArray) -> FloatArray:
        return shared_out(wants, most)

    kept = hold_to_limits(
        rules,
        axis=AXIS,
        asked=wants,
        held=has,
        available=np.array(available),
        one_name=one_name,
    )
    return kept, day_limits(rules, kept, axis=AXIS, held=has, asked=wants)


def _rules(fall: Fall | None = None, **limits: float) -> DayRules:
    return DayRules(OwnerLimits(**limits), fall, SECTORS if "largest_sector" in limits else {})


CASES: Final[dict[str, tuple[DayRules, dict[str, Any], tuple[float, ...], tuple[str, ...]]]] = {
    "a-name-past-its-limit-gives-the-rest-to-the-others": (
        _rules(largest_name=0.4),
        {"held": (0.0, 0.0, 0.0, 0.0), "asked": (0.6, 0.2, 0.2, 0.0)},
        (0.4, 0.3, 0.3, 0.0),
        ("largest_name",),
    ),
    "two-listings-use-one-issuer-limit": (
        DayRules(
            OwnerLimits(largest_name=0.4), issuers={"chip-a": "one-issuer", "chip-b": "one-issuer"}
        ),
        {"held": (0.0, 0.0, 0.0, 0.0), "asked": (0.35, 0.35, 0.3, 0.0)},
        (0.2, 0.2, 0.3, 0.0),
        ("largest_name",),
    ),
    "a-closed-listing-still-counts-against-its-receipt": (
        DayRules(
            OwnerLimits(largest_name=0.4), issuers={"chip-a": "one-issuer", "chip-b": "one-issuer"}
        ),
        {
            "held": (0.3, 0.0, 0.0, 0.0),
            "asked": (0.0, 0.3, 0.3, 0.0),
            "available": (False, True, True, True),
        },
        (0.0, 0.1, 0.3, 0.0),
        ("largest_name",),
    ),
    "what-nobody-has-room-for-stays-cash": (
        _rules(largest_name=0.2),
        {"held": (0.0, 0.0, 0.0, 0.0), "asked": (0.5, 0.3, 0.2, 0.0)},
        (0.2, 0.2, 0.2, 0.0),
        ("largest_name",),
    ),
    "a-name-held-past-a-new-limit-is-not-sold-and-not-added-to": (
        _rules(largest_name=0.2),
        {"held": (0.35, 0.0, 0.0, 0.0), "asked": (0.5, 0.15, 0.15, 0.0)},
        (0.35, 0.2, 0.2, 0.0),
        ("largest_name",),
    ),
    "a-name-held-past-its-limit-is-sold-as-far-as-the-strategy-asks": (
        _rules(largest_name=0.2),
        {"held": (0.5, 0.0, 0.0, 0.0), "asked": (0.3, 0.1, 0.0, 0.0)},
        (0.3, 0.1, 0.0, 0.0),
        ("largest_name",),
    ),
    "a-reduction-of-a-name-past-its-limit-is-given-nothing-back": (
        _rules(largest_name=0.2),
        {"held": (0.5, 0.0, 0.0, 0.0), "asked": (0.3, 0.6, 0.1, 0.0)},
        (0.3, 0.2, 0.2, 0.0),
        ("largest_name",),
    ),
    "a-sectors-purchases-are-cut-alike-to-its-room": (
        _rules(largest_sector=0.4),
        {"held": (0.1, 0.0, 0.2, 0.0), "asked": (0.4, 0.3, 0.3, 0.0)},
        (0.25, 0.15, 0.3, 0.0),
        ("largest_sector",),
    ),
    "a-sale-in-a-sector-makes-room-in-it": (
        _rules(largest_sector=0.4),
        {"held": (0.4, 0.0, 0.0, 0.0), "asked": (0.1, 0.3, 0.0, 0.0)},
        (0.1, 0.3, 0.0, 0.0),
        (),
    ),
    "a-sector-held-past-its-limit-is-not-added-to": (
        _rules(largest_sector=0.4),
        {"held": (0.3, 0.3, 0.0, 0.0), "asked": (0.35, 0.3, 0.2, 0.0)},
        (0.3, 0.3, 0.2, 0.0),
        ("largest_sector",),
    ),
    "a-name-with-no-known-sector-is-one-of-its-own": (
        _rules(largest_sector=0.4),
        {"held": (0.0, 0.0, 0.0, 0.0), "asked": (0.2, 0.1, 0.2, 0.5)},
        (0.2, 0.1, 0.2, 0.4),
        ("largest_sector",),
    ),
    "a-first-day-from-cash-buys-the-days-trading": (
        _rules(traded_a_day=0.1),
        {"held": (0.0, 0.0, 0.0, 0.0), "asked": (0.5, 0.3, 0.2, 0.0)},
        (0.05, 0.03, 0.02, 0.0),
        ("traded_a_day",),
    ),
    "sales-and-purchases-are-each-cut-to-the-days-trading": (
        _rules(traded_a_day=0.1),
        {"held": (0.6, 0.4, 0.0, 0.0), "asked": (0.4, 0.4, 0.15, 0.05)},
        (0.5, 0.4, 0.075, 0.025),
        ("traded_a_day",),
    ),
    "a-sale-the-days-trading-cut-makes-less-room-in-its-sector": (
        _rules(largest_sector=0.4, traded_a_day=0.1),
        {"held": (0.4, 0.0, 0.3, 0.0), "asked": (0.2, 0.2, 0.1, 0.0)},
        (0.35, 0.05, 0.25, 0.0),
        ("largest_sector", "traded_a_day"),
    ),
    "past-the-deepest-fall-only-sales-go-on": (
        _rules(FALLEN, deepest_fall=0.2, largest_name=0.3),
        {"held": (0.4, 0.2, 0.0, 0.0), "asked": (0.2, 0.4, 0.4, 0.0)},
        (0.2, 0.2, 0.0, 0.0),
        ("deepest_fall", "largest_name"),
    ),
    "a-name-nobody-can-trade-keeps-what-is-held-of-it-in-its-sector": (
        _rules(largest_sector=0.4),
        {
            "held": (0.3, 0.0, 0.0, 0.0),
            "asked": (0.0, 0.4, 0.0, 0.0),
            "available": (False, True, True, True),
        },
        (0.0, 0.1, 0.0, 0.0),
        ("largest_sector",),
    ),
    "limits-nothing-comes-to-change-nothing": (
        _rules(largest_name=0.9, largest_sector=0.9, traded_a_day=0.9, deepest_fall=0.9),
        {"held": (0.1, 0.0, 0.2, 0.0), "asked": (0.4, 0.3, 0.3, 0.0)},
        (0.4, 0.3, 0.3, 0.0),
        (),
    ),
}


@pytest.mark.proves("portfolio_strategy_lab.a_day_is_held_to_its_owners_limits")
@pytest.mark.parametrize("name", CASES, ids=list(CASES))
def test_a_day_is_held_to_its_owners_limits(name: str) -> None:
    """What the book is asked for under each limit, and which limits the day met. The settlement,
    from the sealed day alone, comes to the same."""
    rules, day, expected, met = CASES[name]
    kept, sealed = _held(rules, **day)
    assert kept.target == pytest.approx(expected)
    assert sealed.met == met
    again, _ = _held(rules_of(KEPT.validate_json(KEPT.dump_json(sealed))), **day)
    assert again.target.tobytes() == kept.target.tobytes()


@pytest.mark.proves("portfolio_strategy_lab.a_day_is_held_to_its_owners_limits")
def test_a_day_that_meets_no_limit_is_the_strategys_own_to_the_bit() -> None:
    """The very array the strategy asked for is given back."""
    asked = (1 / 3, 1 / 7, 1 / 11, 0.0)
    kept, sealed = _held(_rules(largest_name=0.9, traded_a_day=0.9), (0.1, 0.2, 0.3, 0.0), asked)
    assert kept.target.tobytes() == np.array(asked).tobytes()
    assert (kept.steps, sealed.changed, sealed.past) == ((), (), ())
    assert "issuers" not in KEPT.dump_python(sealed, mode="json")


@pytest.mark.proves("portfolio_strategy_lab.a_limited_day_says_what_changed")
def test_a_day_says_what_each_limit_changed_by_name_and_share() -> None:
    """The change each limit made, what was past one before the day, and whose Sector is unknown."""
    rules = _rules(largest_name=0.3, traded_a_day=0.1, largest_sector=0.5)
    _, sealed = _held(rules, (0.0, 0.0, 0.35, 0.1), (0.4, 0.0, 0.35, 0.1))
    changed = [(one.limit, one.listing_id, one.asked, one.given) for one in sealed.changed]
    assert changed == [
        ("largest_name", "chip-a", 0.4, pytest.approx(0.3)),
        ("largest_name", "mine", 0.1, pytest.approx(0.2)),
        ("traded_a_day", "chip-a", pytest.approx(0.3), pytest.approx(0.075)),
        ("traded_a_day", "mine", pytest.approx(0.2), pytest.approx(0.125)),
    ]
    assert sealed.past == (HeldPast(limit="largest_name", name="bank", share=0.35),)
    assert sealed.unknown == ("mine",)
    assert dict(sealed.sectors) == {"chip-a": "Technology", "bank": "Financials"}


DAYS = tuple(date(2026, 9, day) for day in range(1, 8))


def _settled(*returns: float) -> tuple[Settled, ...]:
    return tuple(
        Settled(began, ended, share)
        for began, ended, share in zip(DAYS, DAYS[1:], returns, strict=False)
    )


@pytest.mark.proves("portfolio_strategy_lab.a_fall_is_read_on_settled_days")
@pytest.mark.parametrize(
    ("returns", "opened", "expected"),
    [
        pytest.param((), None, None, id="nothing-is-settled-yet"),
        pytest.param((0.1, -0.1), None, None, id="a-fall-of-the-limit-is-not-past-it"),
        pytest.param((-0.2,), None, (0.2, 0, 1), id="the-first-day-falls-from-what-it-began-with"),
        pytest.param((0.5, -0.1, -0.1), None, (0.19, 1, 3), id="two-days-make-one-fall"),
        pytest.param((0.5, -0.2, 0.3), None, None, id="a-book-at-its-highest-is-in-no-fall"),
        pytest.param((0.5, -0.2, -0.05), 2, None, id="after-the-yes-it-is-measured-anew"),
        pytest.param((0.5, -0.2, 0.1, -0.2), 2, (0.2, 3, 4), id="a-second-fall-is-past-it-again"),
    ],
)
def test_a_fall_is_read_from_the_highest_settled_value(
    returns: tuple[float, ...], opened: int | None, expected: tuple[float, int, int] | None
) -> None:
    """The last settled value against the highest since the strategy began, or since the yes."""
    fall = fall_now(
        _settled(*returns), opened=None if opened is None else DAYS[opened], deepest=0.1
    )
    said = None if fall is None else (fall.share, fall.since, fall.through)
    if expected is not None:
        share, since, through = expected
        assert said == (pytest.approx(share), DAYS[since], DAYS[through])
    else:
        assert said is None


@pytest.mark.proves("portfolio_strategy_lab.a_fall_is_read_on_settled_days")
@pytest.mark.parametrize(
    ("deepest", "opened", "through", "stays"),
    [
        pytest.param(0.1, None, 2, True, id="what-it-holds-has-risen-again"),
        pytest.param(0.05, None, 2, True, id="the-limit-was-made-narrower"),
        pytest.param(0.3, None, 2, False, id="the-limit-was-made-wider-than-the-fall"),
        pytest.param(0.1, 2, 2, False, id="the-person-said-yes"),
        pytest.param(0.1, 2, 3, False, id="the-yes-came-while-the-day-before-was-under-way"),
        pytest.param(0.1, 1, 2, True, id="the-yes-was-to-an-earlier-fall"),
    ],
)
def test_a_book_past_its_fall_buys_again_only_on_a_yes(
    deepest: float, opened: int | None, through: int, stays: bool
) -> None:
    """It fell by a fifth, and what it still holds has risen to its highest value since."""
    before = Fall(share=0.2, since=DAYS[1], through=DAYS[through])
    fall = fall_now(
        _settled(0.5, -0.2, 0.5),
        opened=None if opened is None else DAYS[opened],
        deepest=deepest,
        before=before,
    )
    assert fall == (before if stays else None)


@pytest.mark.proves("portfolio_strategy_lab.a_fall_is_read_on_settled_days")
def test_no_limit_on_a_fall_is_no_fall() -> None:
    """With none set, a book that lost half is in no fall anyone asked about."""
    assert fall_now(_settled(-0.5), opened=None, deepest=None) is None
