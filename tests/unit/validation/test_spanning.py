"""What days add to those before them, on made-up days that know nothing and on ones that do."""

from __future__ import annotations

import numpy as np
import pytest

from alphalattice.capabilities.portfolio_backtesting.contracts import FloatArray
from alphalattice.capabilities.validation.chance import bar, error_of
from alphalattice.capabilities.validation.spanning import SESSIONS_EACH, added

TEST_SOURCE = "src/alphalattice/capabilities/validation/spanning.py"

YEARS, FILES, ROUNDS = 5, 40, 20
SPAN = 252 * YEARS
A_DAY = 0.004
"""How far a made-up book's daily lead moves: about six points a year."""


def of_a_year(ratio: float) -> float:
    """The daily mean of a lead worth so many of its own yearly deviations a year."""
    return ratio * A_DAY / float(np.sqrt(252))


def passes(days: FloatArray, before: FloatArray) -> tuple[bool, bool]:
    """Whether a file's lead passes the bar for its count, and whether it is called better."""
    whole, needed = error_of(days), bar(before.shape[1] + 1, days.size)
    found = added(days, before)
    assert whole is not None and found.error is not None
    leads = days.mean() > needed * whole
    return leads, leads and found.mean > needed * max(whole, found.error)


def climbed(before: FloatArray) -> FloatArray:
    """A file changed step by step towards each earlier one, every change that helped kept."""
    held = before[:, np.argmax(before.mean(axis=0))]
    for one in before.T:
        tried = 0.8 * held + 0.2 * one
        if tried.mean() * held.std() > held.mean() * tried.std():
            held = tried
    return held


@pytest.mark.proves("validation.a_file_made_of_earlier_ones_adds_nothing")
def test_a_file_made_of_lucky_ones_is_not_better_and_a_true_one_still_is() -> None:
    """Forty files that know nothing, over five years: what is made of the luckiest passes the bar
    for its count nearly always and is better at most once in twenty, a cheaper one among them. An
    edge of its own of two deviations a year is found almost as often as by the count alone."""
    draw = np.random.default_rng(1226)
    came: dict[str, list[tuple[bool, bool]]] = {}
    for _ in range(ROUNDS):
        before = draw.normal(0, A_DAY, (SPAN, FILES))
        lucky = before[:, np.argsort(-before.mean(axis=0))]
        best, own = lucky[:, :10].mean(axis=1), draw.normal(0, A_DAY, SPAN)
        saved = 0.003 / 252 + draw.normal(0, A_DAY / 100, SPAN)
        for name, days in {
            "joined": best,
            "joined and cheaper": best + saved,
            "mixed": lucky[:, :20] @ (np.arange(20, 0, -1) / 210),
            "climbed": climbed(before),
            "an edge": own + of_a_year(2.0),
            "an edge like an earlier one": 0.7 * lucky[:, 30] + 0.714 * own + of_a_year(2.0),
        }.items():
            came.setdefault(name, []).append(passes(days, before))

    leads, better = (
        {name: np.mean([one[at] for one in all_]) for name, all_ in came.items()} for at in (0, 1)
    )
    made = ("joined", "joined and cheaper", "mixed", "climbed")
    assert min(leads[name] for name in made) > 0.75
    assert max(better[name] for name in made) <= 0.05
    edges = ("an edge", "an edge like an earlier one")
    assert min(better[name] for name in edges) > 0.7
    assert min(better[name] - leads[name] for name in edges) >= -0.1


@pytest.mark.proves("validation.a_file_made_of_earlier_ones_adds_nothing")
def test_the_first_file_adds_all_it_leads_by() -> None:
    """With none before it, or none whose days move, its mean and its error are its own."""
    days = np.random.default_rng(1).normal(0.0002, A_DAY, 600)

    for before in (np.empty((600, 0)), np.full((600, 2), np.nan), np.full((600, 1), 0.001)):
        assert added(days, before) == (days.mean(), error_of(days), 0, ())


@pytest.mark.proves("validation.a_file_made_of_earlier_ones_adds_nothing")
def test_an_equal_mix_of_three_is_theirs_part_by_part() -> None:
    """It adds nothing, the same days again add nothing, and each of the three has shown its third;
    one that had taken from the lead is not among them."""
    before = np.random.default_rng(2).normal(0, A_DAY, (600, 5)) + np.array(
        [0.003, 0.002, -0.001, 0, 0]
    )
    mix = before[:, :3].mean(axis=1)

    found, again = added(mix, before), added(before[:, 1], before)

    assert (found.mean, found.error, found.against) == (0.0, 0.0, 5)
    assert [at for at, part in found.shown if part > 1e-9] == [0, 1]
    assert [part for _, part in found.shown[:2]] == pytest.approx(before[:, :2].mean(axis=0) / 3)
    assert (again.mean, again.shown[0][0]) == (0.0, 1)


@pytest.mark.proves("validation.a_file_made_of_earlier_ones_adds_nothing")
def test_days_an_earlier_file_does_not_know_are_the_files_own() -> None:
    """The same rule run on for a hundred days more adds what it earned on them, and only that."""
    days = np.random.default_rng(3).normal(0.0003, A_DAY, 600)
    known = days[:, None].copy()
    known[500:] = np.nan

    found = added(days, known)

    assert found.mean == pytest.approx(days[500:].sum() / 600, rel=0.05)
    assert found.shown == ((0, pytest.approx(days[:500].sum() / 600, rel=0.05)),)


@pytest.mark.proves("validation.a_file_made_of_earlier_ones_adds_nothing")
def test_of_too_many_files_the_most_alike_are_asked() -> None:
    """One for ten sessions: with more, some mix of them gives any days at all."""
    draw = np.random.default_rng(4)
    before = draw.normal(0, A_DAY, (600, 200))
    like = 0.9 * before[:, 150] + 0.1 * draw.normal(0, A_DAY, 600) + 0.0004

    found = added(like, before)

    assert found.against == 600 // SESSIONS_EACH
    assert 150 in [at for at, _ in found.shown] or before[:, 150].mean() <= 0
    # the error is wider by the root of the days over those left
    assert found.error is not None and found.error < 0.5 * float(error_of(like) or 0)
