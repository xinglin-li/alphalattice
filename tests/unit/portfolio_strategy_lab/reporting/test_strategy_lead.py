"""A strategy's lead over its list: its error, its bar and its word."""

from __future__ import annotations

import numpy as np
import pytest

from alphalattice.interface.local_application.message_catalog import catalog_words
from alphalattice.investment.portfolio_strategy_lab.reporting.strategy_lead import (
    SPOKEN_FROM,
    TOGETHER,
    UNTOLD_SAID,
    UNTOLD_WAY,
    Lead,
    Word,
    bar,
    error_of,
    kept_together,
    lead,
    word,
)

TEST_SOURCE = "src/alphalattice/investment/portfolio_strategy_lab/reporting/strategy_lead.py"


@pytest.mark.proves("portfolio_strategy_lab.a_leads_error_is_the_block_bootstraps_own")
def test_the_error_is_what_an_endless_block_bootstrap_gives() -> None:
    """Forty thousand redrawn histories, made of runs of a month, spread by the error to within
    two in a hundred, and days that move together make it larger than days alone would."""
    rng = np.random.default_rng(1223)
    shock = rng.normal(0, 0.003, 1261)
    ahead = shock[1:] + 0.6 * shock[:-1] + 0.0002
    listed = rng.normal(0, 0.01, 1260)

    found = lead(listed + ahead, listed)

    starts = rng.integers(0, 1260, size=(40_000, 1260 // TOGETHER))
    runs = np.convolve(np.concatenate((ahead, ahead)), np.ones(TOGETHER), "valid")[:1260]
    redrawn = runs[starts].sum(axis=1) / 1260 * 252
    assert found.yearly == pytest.approx(ahead.mean() * 252)
    assert found.error == pytest.approx(redrawn.std(), rel=0.02)
    assert found.error > 1.2 * ahead.std() / np.sqrt(1260) * 252


@pytest.mark.proves("portfolio_strategy_lab.a_leads_error_is_the_block_bootstraps_own")
@pytest.mark.parametrize(
    "sessions", [1, TOGETHER, TOGETHER + 1], ids=["a-day", "one-block", "a-day-more"]
)
def test_a_span_of_one_block_has_a_lead_and_no_error(sessions: int) -> None:
    """A month is one block, so nothing says how far another would stand from it."""
    ahead = np.linspace(0.0, 0.002, sessions)

    found = lead(ahead, np.zeros(sessions))

    assert found.yearly == pytest.approx(ahead.mean() * 252)
    assert (found.error is None) == (sessions <= TOGETHER)
    assert word(found, 1, sessions, todays_members=False) is Word.TOO_SHORT


@pytest.mark.proves("portfolio_strategy_lab.a_leads_error_is_the_block_bootstraps_own")
def test_a_model_that_looks_far_ahead_is_given_the_error_its_shared_sessions_leave() -> None:
    """Readings whose neighbours share 20 of 21 sessions, 60 made-up spans of a thousand days. The
    true error is worked out from the overlap; days kept together no longer than it give 82%."""
    draw, days, ahead = np.random.default_rng(7), 1000, 21
    shared = np.arange(1 - ahead, ahead)
    true = np.sqrt(np.sum((ahead - abs(shared)) * (1 - abs(shared) / days)) / days)

    given = [
        error_of(
            np.convolve(draw.normal(size=days + ahead - 1), np.ones(ahead), "valid"),
            together=kept_together(ahead),
        )
        for _ in range(60)
    ]

    assert 0.88 < np.mean(given) / true < 1.02


@pytest.mark.proves("portfolio_strategy_lab.a_files_word_follows_its_lead_and_the_files_tried")
@pytest.mark.parametrize(
    ("sessions", "bars"),
    [
        pytest.param(504, [1.71, 2.80, 3.76, 4.68], id="two-years"),
        pytest.param(2261, [1.66, 2.61, 3.38, 4.04], id="nine-years"),
    ],
)
def test_the_bar_rises_with_the_files_tried_and_on_a_shorter_span(
    sessions: int, bars: list[float]
) -> None:
    """At every count the chance that one of them passes by luck alone is one in twenty: Student's
    t with 23 and with 107 degrees of freedom, as its printed tables have it."""
    assert [round(bar(files, sessions), 2) for files in (1, 10, 100, 1000)] == bars


@pytest.mark.proves("portfolio_strategy_lab.a_files_word_follows_its_lead_and_the_files_tried")
@pytest.mark.parametrize(
    ("found", "files", "missing", "said"),
    [
        pytest.param(None, 1, 0, Word.DID_NOT_RUN, id="did-not-run"),
        pytest.param(Lead(0.0271, 0.0158), 1, 0, Word.BETTER, id="better-as-the-first"),
        pytest.param(Lead(0.0271, 0.0158), 2, 0, Word.LUCK, id="the-same-lead-as-the-second"),
        pytest.param(Lead(-0.0271, 0.0158), 1, 0, Word.WORSE, id="worse"),
        pytest.param(Lead(-0.0271, 0.0158), 1000, 0, Word.WORSE, id="worse-after-any-number"),
        pytest.param(Lead(0.0, 0.0), 1, 0, Word.LUCK, id="the-list-itself"),
        pytest.param(Lead(0.9, 0.01), 1, 1, Word.TOO_SHORT, id="a-session-too-few"),
        pytest.param(None, 1, 1, Word.DID_NOT_RUN, id="did-not-run-and-too-short"),
    ],
)
def test_the_word_a_lead_is_given(found: Lead | None, files: int, missing: int, said: Word) -> None:
    """A lead of 1.715 errors passes for one file and not for two; however large, it has no word
    on a span one session too short. On today's members the one word that changes is better."""
    sessions = SPOKEN_FROM - missing
    assert word(found, files, sessions, todays_members=False) is said
    on_todays = Word.UNTOLD if said is Word.BETTER else said
    assert word(found, files, sessions, todays_members=True) is on_todays


@pytest.mark.proves("portfolio_strategy_lab.a_files_word_follows_its_lead_and_the_files_tried")
def test_the_reason_nobody_can_tell_is_one_sentence_wherever_it_is_read() -> None:
    """The scorecard's words and the pages', and the question that puts a file to work."""
    words = catalog_words()
    assert words["report.strategy.untold"]["en"] == UNTOLD_SAID
    assert words["report.strategy.untold_way"]["en"] == UNTOLD_WAY
    asked = words["strategy_deploy.past_of_a_file_untold"]
    assert all(asked[tongue].endswith(words["report.strategy.untold"][tongue]) for tongue in asked)
