"""What a verdict leads to: its causes by the judge's own numbers, and the changes that answer."""

from __future__ import annotations

from typing import Any, Literal

import numpy as np
import pytest

from alphalattice.interface.local_application.message_catalog import filled
from alphalattice.investment.portfolio_strategy_lab.reporting.strategy_direction import (
    direction,
    direction_words,
)
from alphalattice.investment.portfolio_strategy_lab.reporting.strategy_lead import Lead, Word

TEST_SOURCE = "src/alphalattice/investment/portfolio_strategy_lab/reporting/strategy_direction.py"
Locale = Literal["en", "zh-CN"]
YEARS = range(2018, 2026)
BOOK = {"costs_a_year": 0.001, "traded_a_year": 2.0, "cash": 0.0, "names_held": 40.0}


def card(
    ahead: dict[int, float] | None = None, *, beta: float = 1.0, **more: Any
) -> tuple[dict[str, Any], float]:
    """A judged card of eight years of 240 days, `ahead` a year above a list that rises and falls,
    and its lead a year."""
    rng = np.random.default_rng(7)
    days = [f"{year}-{1 + at // 20:02d}-{1 + at % 20:02d}" for year in YEARS for at in range(240)]
    listed = 0.01 * rng.standard_normal(len(days))
    listed += 0.0004 - listed.mean()
    each = np.repeat([(ahead or {}).get(year, 0.0) for year in YEARS], 240) / 252
    ours = beta * listed + each
    daily = {"sessions": days, "strategy": ours.tolist(), "list": listed.tolist()}
    kept = {"daily": daily, "span": {"sessions": len(days)}}
    kept |= {"strategy": dict(BOOK), "held_list": dict(BOOK)}
    return kept | more, float((ours - listed).mean() * 252)


def carried(names: list[float], took: float, **more: Any) -> dict[str, Any]:
    return {
        "carried_by": {
            "cash": 0.0,
            "names": [{"name": f"N{at}", "points": one} for at, one in enumerate(names)],
            "took_most": took,
            "industries": [{"name": "Technology", "points": 0.001}],
        }
        | more
    }


def held_by(told: dict[str, Any]) -> list[str]:
    return [one["cause"] for one in told["causes"]]


@pytest.mark.proves("portfolio_strategy_lab.a_verdict_names_its_causes_and_changes")
@pytest.mark.parametrize(
    ("days", "cash", "costs", "cause", "change"),
    [
        pytest.param(
            *(0.011, -0.05, 0.004, ("cash", -0.05)),
            {"change": "stay_in", "tries": 1},
            id="its-days-lead",
        ),
        pytest.param(
            *(-0.002, -0.037, 0.004, ("cash", -0.037)),
            {"change": "stay_in", "tries": 1},
            id="its-days-trail",
        ),
        pytest.param(
            *(-0.034, -0.005, 0.021, ("timing", -0.034)),
            {"change": "trade_less", "tries": 1, "behind": 0.019},
            id="costs-too",
        ),
    ],
)
def test_money_left_out_is_its_own_cause_and_ends_nothing_by_itself(
    days: float, cash: float, costs: float, cause: tuple[str, float], change: dict[str, Any]
) -> None:
    """What being out of the market cost is worked out by itself. A file that would trail with its
    trading costs won back too says how far, beside the change that wins them back."""
    average = {"lead": {"yearly": days}, "changes": 74}
    kept, _ = card(beside_its_average=average, carried_by={"cash": cash, "names": []})
    kept["strategy"] |= {"cash": 0.24, "costs_a_year": costs}

    told = direction(kept, Lead(-0.039, 0.036), Word.LUCK, 0.123, None)

    first = told["causes"][0]
    assert (first["cause"], first["points"]) == (cause[0], pytest.approx(cause[1]))
    assert held_by(told) == [cause[0], *(["costs"] if "behind" in change else [])]
    assert told["short_by"] == pytest.approx(0.162)
    answers = "costs" if "behind" in change else "cash"
    assert told["changes"] == [pytest.approx(change | {"answers": answers})]


@pytest.mark.proves("portfolio_strategy_lab.a_verdict_names_its_causes_and_changes")
def test_every_change_known_to_answer_a_cause_is_told() -> None:
    """Causes stand by their weight and each change by the cause it answers: none is left out, or
    put before another for the work it asks."""
    kept, lead = card(dict.fromkeys(YEARS, 0.004), **carried([0.03] * 5, -0.02))
    kept["strategy"] |= {"costs_a_year": 0.031, "traded_a_year": 15.5}

    told = direction(kept, Lead(lead, 0.02), Word.LUCK, 0.06, None)

    assert held_by(told) == ["names", "costs"]
    assert [one["change"] for one in told["changes"]] == ["more_names", "trade_less"]


@pytest.mark.proves("portfolio_strategy_lab.a_verdict_names_its_causes_and_changes")
@pytest.mark.parametrize(
    ("ahead", "beta", "cause"),
    [
        pytest.param({2019: 0.2, 2021: 0.1, 2022: -0.04}, 1.0, "years", id="two-good-years"),
        pytest.param(dict.fromkeys(YEARS, -0.001), 1.5, "market", id="more-of-the-market"),
    ],
)
def test_a_lead_is_named_by_what_it_would_be_gone_without(
    ahead: dict[int, float], beta: float, cause: str
) -> None:
    """Two years of eight, or moving more than the list, may be all there is to a lead."""
    kept, lead = card(ahead, beta=beta)

    told = direction(kept, Lead(lead, 0.03), Word.LUCK, 0.09, None)

    assert lead > 0 and cause in held_by(told)


@pytest.mark.proves("portfolio_strategy_lab.a_verdict_names_its_causes_and_changes")
@pytest.mark.parametrize(
    ("size", "held_back", "changes"),
    [
        pytest.param(1.0, ("days", {"years": 17}), ["watch"], id="its-days-can-tell"),
        pytest.param(0.1, ("small", {}), [], id="no-days-would"),
    ],
)
def test_a_steady_small_lead_needs_days_and_no_change(
    size: float, held_back: tuple[str, dict[str, int]], changes: list[str]
) -> None:
    """Nothing it rests on is missing: its own days to come can tell it, which takes no try; or no
    change is known, where more days than anybody waits would not tell it from luck."""
    names = carried([0.004 * size] * 5, -0.015 * size)
    kept, lead = card(dict.fromkeys(YEARS, 0.02 * size), **names)

    told = direction(kept, Lead(lead, 0.01), Word.LUCK, 0.03, None)

    [cause] = told["causes"]
    assert (cause["cause"], cause.get("facts", {})) == held_back
    assert told["changes"] == [
        {"change": one, "answers": held_back[0], "tries": 0} for one in changes
    ]


@pytest.mark.proves("portfolio_strategy_lab.a_verdict_names_its_causes_and_changes")
@pytest.mark.parametrize(
    ("word", "lead", "needed", "changes"),
    [
        pytest.param(Word.BETTER, 0.09, 0.05, [], id="passed"),
        pytest.param(Word.UNTOLD, 0.09, 0.05, ["dated_list"], id="todays-list"),
        pytest.param(Word.TOO_SHORT, 0.09, None, ["wait"], id="too-short"),
        pytest.param(Word.WORSE, -0.05, 0.05, ["another_list"], id="its-names-trail"),
        pytest.param(Word.REPEATS, 0.09, 0.05, [], id="nothing-new"),
        pytest.param(Word.LUCK, 0.0, 0.05, [], id="nothing-to-name"),
    ],
)
@pytest.mark.parametrize("locale", ["en", "zh-CN"])
def test_no_verdict_but_a_pass_stands_alone(
    word: Word, lead: float, needed: float | None, changes: list[str], locale: Locale
) -> None:
    """Whatever else the word is, what was measured stands behind it in sentences: what holds it
    back, and what is known of each change, or that none is known. Nothing says what to do."""
    kept, _ = card({year: lead for year in YEARS}, **carried([0.01] * 5, -0.02))

    told = direction(kept, Lead(lead, 0.02), word, needed, Lead(0.001, 0.01))

    assert [one["change"] for one in told["changes"]] == changes

    def say(key: str, **slots: object) -> str:
        return filled(f"report.strategy.{key}", slots, locale=locale)

    said = direction_words(told, say, lambda share: f"{share:.1%}")
    assert "{" not in "".join(said)
    assert len(said) == (
        0 if word is Word.BETTER else max(len(held_by(told)), 1) + len(changes or ".")
    ), said
