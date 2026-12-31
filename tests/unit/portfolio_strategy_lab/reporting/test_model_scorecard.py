"""A model's scorecard read today: the word its ranking had, and what it says in words."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import numpy as np
import pytest

from alphalattice.control.task_control import model_file
from alphalattice.foundation.data_layer.history_file_results import (
    NOT_RUN,
    Chance,
    StandingResult,
    TryResult,
)
from alphalattice.investment.portfolio_strategy_lab.application.model_trial import DayRead, facts
from alphalattice.investment.portfolio_strategy_lab.reporting.beside_a_word import Since
from alphalattice.investment.portfolio_strategy_lab.reporting.model_scorecard import (
    LATELY,
    line_of,
    read_model,
    read_scorecard,
    read_try,
)
from alphalattice.investment.portfolio_strategy_lab.reporting.strategy_lead import UNTOLD_SAID
from alphalattice.investment.portfolio_strategy_lab.reporting.strategy_scorecard import KeptShut

TEST_SOURCE = "src/alphalattice/investment/portfolio_strategy_lab/reporting/model_scorecard.py"

MODEL = model_file.read_model(
    b'name = "one"\nuniverse = "sp-500"\nahead = 5\n\n\ndef scores(day):\n    return {}\n'
)
KEPT: dict[str, Any] = {
    "kind": "model",
    "name": "one",
    "span": {
        "first": "2017-01-03",
        "last": "2025-11-20",
        "prices_through": "2025-12-23",
        "sessions": 2247,
        "todays_members": False,
    },
    "ahead": 21,
    "ranking": {"mean": 0.03, "error": 0.012, "sessions_together": 84},
    "first_names": {"names": 35, "above_the_rest": -0.0042, "error": 0.002},
    "lately": {"sessions": 126, "mean": 0.011},
    "names_read": {"fewest": 430, "middle": 470, "most": 492},
    "days_left_out": {"too_few_names": 2, "no_order": 1},
    "failed": {"what": "2017-01-03: it scored a number", "change": "answer with scores"},
    "daily": {"sessions": [], "ranking": [], "first_names": []},
}
DAY = 1_766_145_600_000_000  # 2025-12-19 12:00 UTC


def read(mean: float | None, then: int, now: int, *, sessions: int = 2247) -> dict[str, Any]:
    chance = Chance(0.4, True, 0.36, None) if mean else Chance(0.4, None, None, NOT_RUN)
    return read_scorecard(
        KEPT | {"span": KEPT["span"] | {"sessions": sessions}},
        StandingResult("blake3:a", mean, mean and 0.012, then, now, DAY, chance),
        KeptShut(date(2026, 12, 21), exported=False, opened=None),
        Since(date(2025, 12, 19), 200),
    )


@pytest.mark.proves("portfolio_strategy_lab.a_models_scorecard_says_what_its_ranking_means")
def test_a_ranking_of_two_and_a_half_errors_is_better_first_and_luck_once_ten_were_tried() -> None:
    """Runs of 84 sessions leave 27 of them, so the first file's bar is 1.71 errors and the
    tenth's 2.79."""
    said = read(0.03, then=1, now=10)

    assert (said["word"], said["word_today"]) == ("better", "cannot be told from luck")
    assert said["in_words"][1:] == [
        "On 2,247 days from 2017-01-03 to 2025-11-20 its scores were set against what each name"
        " earned over the next 21 sessions.",
        "They ranked it by 0.030 on average, where 0 is no order and 1 a perfect one: as the first"
        " file tried here it needed 0.020, so they say more than luck gives, on one list only.",
        "Now that 10 files were tried, the same ranking reads: cannot be told from luck.",
        "Before it ran it was given a 40% chance to rank above zero, and it did.",
        "The 35 names it put first earned 0.42 points less than the rest over those sessions,"
        " before costs.",
        "Over its last 126 days the ranking was 0.011.",
        "A day was read on 430 to 492 names; 3 days were left out.",
        "The file has stood here as it is since 2025-12-19 at the latest;"
        " 200 later exchange sessions have"
        " closed, which nobody could have fitted it to. How it did on them is said once it is"
        " judged on 504.",
        "The prices after 2025-12-23 were not used.",
    ]
    assert said["ranking"] == {
        "mean": 0.03,
        "error": 0.012,
        "needed_to_be_better": pytest.approx(1.708 * 0.012, rel=2e-3),
        "needed_today": pytest.approx(2.79 * 0.012, rel=2e-2),
    }
    assert (said["kind"], said["ahead"], "daily" in said) == ("model", 21, False)
    assert said["files_tried"] == {"when_judged": 1, "now": 10, "counted_since": "2025-12-19"}


AHEAD = {"names": 35, "above_the_rest": 0.0042, "error": 0.002}


def ranked(before: float, since: float) -> dict[str, Any]:
    """Nine years of days whose scores ranked by one number until 2022 and by another from then."""
    first, rng = date(2017, 1, 2), np.random.default_rng(7)
    days = [first + timedelta(days=n) for n in range(9 * 364) if n % 7 < 5]
    values = [
        (before if day.year < 2022 else since) + drawn
        for day, drawn in zip(days, rng.normal(0, 0.05, len(days)), strict=True)
    ]
    sessions = [day.isoformat() for day in days]
    return {"daily": {"sessions": sessions, "ranking": values, "first_names": []}}


@pytest.mark.proves("portfolio_strategy_lab.a_models_scorecard_says_what_its_ranking_means")
@pytest.mark.parametrize(
    ("mean", "tried", "kept", "said"),
    [
        pytest.param(0.03, 1, ranked(0.03, 0.03), ["better"], id="better"),
        pytest.param(0.03, 1, ranked(0.05, -0.01), ["better", "until"], id="a-ranking-that-ended"),
        pytest.param(
            0.03, 1, {"first_names": KEPT["first_names"]}, ["better", "first_less"], id="first-less"
        ),
        pytest.param(0.03, 10, {}, ["luck"], id="as-luck-is"),
        pytest.param(-0.01, 1, {}, ["no_better"], id="nothing"),
        pytest.param(-0.05, 1, {}, ["worse"], id="the-wrong-way"),
        pytest.param(
            0.03, 1, {"scores_without_a_return": 12}, ["better", "unpriced"], id="names-that-left"
        ),
    ],
)
def test_a_models_first_sentence_is_the_verdict_and_what_weighs_on_it_follows(
    mean: float, tried: int, kept: dict[str, Any], said: list[str]
) -> None:
    """Asked by their keys, in their order, before any figure."""
    heard: list[str] = []

    def say(key: str, **_slots: object) -> str:
        heard.append(key)
        return key

    card = read_scorecard(
        KEPT | {"first_names": AHEAD} | kept,
        StandingResult("blake3:a", mean, 0.012, 1, tried, DAY, Chance(0.4, True, 0.36, None)),
        KeptShut(date(2026, 12, 21), exported=False, opened=None),
        Since(date(2025, 12, 19), 200),
        say=say,
    )

    assert [key.removeprefix("model_") for key in heard if key.startswith("model_")] == said
    assert card["in_words"][: len(said)] == [f"model_{key}" for key in said]


@pytest.mark.proves("portfolio_strategy_lab.a_models_scorecard_says_what_its_ranking_means")
def test_a_model_that_looks_far_ahead_needs_a_longer_span_before_its_ranking_has_a_word() -> None:
    """Runs of 84 sessions are trusted over four of them and never under two years: at 503 days
    one more is missing. A ranking is then a number and nothing more."""
    said = read(0.3, then=1, now=1, sessions=503)

    assert said["word"] == "the span is too short to tell"
    assert (said["ranking"], said["sessions_missing"]) == ({"mean": 0.3}, 1)
    assert said["word"] in said["in_words"][2]


@pytest.mark.proves("portfolio_strategy_lab.a_models_scorecard_says_what_its_ranking_means")
def test_a_model_read_on_todays_members_is_never_better() -> None:
    """No judge of a model writes whose members it read, so each is: its ranking stands as it is,
    and no list is named where it could be told."""
    span = {name: value for name, value in KEPT["span"].items() if name != "todays_members"}
    chance = Chance(0.4, True, 0.36, None)
    said = read_scorecard(
        KEPT | {"span": span},
        StandingResult("blake3:a", 0.03, 0.012, 1, 1, DAY, chance),
        KeptShut(date(2026, 12, 21), exported=False, opened=None),
        Since(date(2025, 12, 19), 200),
    )

    assert (said["word"], "only" in said) == ("cannot be told on this list", False)
    assert said["ranking"] == read(0.03, then=1, now=1)["ranking"]
    assert said["in_words"][2].endswith(f"it needed 0.020, and they have that. {UNTOLD_SAID}")


@pytest.mark.proves("portfolio_strategy_lab.a_models_scorecard_says_what_its_ranking_means")
def test_a_model_that_did_not_run_says_why_and_one_that_did_has_one_line_in_its_research() -> None:
    """The line has the ranking in the lead's place, its marks and its last six months."""
    stopped = read(None, then=2, now=2)
    line = read_try(KEPT, TryResult("blake3:a", 0.03, 0.012), files_then=1, files_now=10)
    failed = read_try(KEPT, TryResult("blake3:a", None, None), files_then=1, files_now=1)

    assert stopped["word"] == failed["word"] == "did not run"
    assert stopped["in_words"] == [
        "It did not run: 2017-01-03: it scored a number. answer with scores."
    ]
    assert not {"ranking", "word_today", "kept_shut"} & stopped.keys()
    assert failed["failed"] == KEPT["failed"]
    assert (line["kind"], line["word"], line["lately"]) == ("model", "better", 0.011)
    assert (
        read_try(line_of(KEPT), TryResult("blake3:a", 0.03, 0.012), files_then=1, files_now=10)
        == line
    )
    measure = line["measure"]
    assert (measure["metric"], measure["value"], measure["horizon_sessions"]) == (
        "ic_mean",
        0.03,
        21,
    )
    assert measure["t"] == pytest.approx(2.5)
    assert measure["mark"] < measure["t"] < measure["mark_today"]


@pytest.mark.proves("portfolio_strategy_lab.a_models_scorecard_says_what_its_ranking_means")
@pytest.mark.parametrize(
    ("last_months", "files", "stands"),
    [
        pytest.param(0.02, 1, "untold", id="as-before-on-todays-members"),
        pytest.param(-0.02, 1, "fading", id="the-other-way-round"),
        pytest.param(0.02, 10**6, "unproven", id="one-of-very-many"),
    ],
)
def test_a_judged_model_stands_on_the_page_in_the_form_of_a_trained_one(
    last_months: float, files: int, stands: str
) -> None:
    """Three years of days whose ranking is 0.02 and moves by 0.1 a day, the last six months as
    given; one day was left out, and on one its list had no rest to stand above, which the
    month's other days still say."""
    turns = np.random.default_rng(1).normal(0, 0.1, 630 + LATELY)
    ranked = np.concatenate(
        [
            part - part.mean() + mean
            for part, mean in zip(np.split(turns, [630]), (0.02, last_months), strict=True)
        ]
    )
    read = [DayRead(3, None, None, "too_few_names"), DayRead(20, float(ranked[0]), None)]
    read += [DayRead(100, float(ic), 0.02) for ic in ranked[1:]]
    days = [date(2023, 1, 2) + timedelta(days=place) for place in range(len(read))]
    scorecard = facts(MODEL, days, read, prices_through=days[-1])

    row = read_model(line_of(scorecard), files_now=files)

    record = row["record"]
    assert (row["name"], row["standing"], record["standing"]) == ("one", stands, stands)
    assert row["ic"] == pytest.approx(ranked.mean()) and row["ic_t"] > 2
    assert (
        (row["start"], row["end"])
        == (record["start"], record["end"])
        == ("2023-01-02", days[-1].isoformat())
    )
    assert (record["horizon"], record["days"], record["names"]) == (5, len(ranked), 100)
    assert record["recent"] == pytest.approx(ranked[-LATELY:].mean())
    assert record["before"] == pytest.approx(ranked[:-LATELY].mean())
    first, *_, last = record["months"]
    assert (first["month"], first["days"], first["excess"]) == (
        "2023-01",
        29,
        pytest.approx(0.02),
    )
    assert last["excess"] == pytest.approx(0.02) and last["trend"] is not None
    assert (record["offered"], record["trained"], record["next"]) == (None, None, None)
