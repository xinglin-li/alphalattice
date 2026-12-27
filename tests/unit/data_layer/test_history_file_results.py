"""A judged file's result as the measures the log keeps: whose each one is."""

from __future__ import annotations

from dataclasses import replace

import pytest

from alphalattice.foundation.data_layer.history_file_results import (
    BOOK_MEASURES,
    NOT_RUN,
    TOO_SHORT,
    EarlierFile,
    FileResult,
    ScoresResult,
    measures_of,
    others_on_its_list,
    settled,
)

TEST_SOURCE = "src/alphalattice/foundation/data_layer/history_file_results.py"

FILE = {name: float(n) for n, name in enumerate(BOOK_MEASURES)}
LIST = {name: 10.0 + n for n, name in enumerate(BOOK_MEASURES)}
RESULT = FileResult(
    scorecard="blake3:" + "a" * 64,
    lead=0.031,
    error=0.012,
    books={"strategy": FILE, "list": LIST},
    years=[(2024, {"strategy": 0.11, "list": 0.09})],
    months=["2024-12"],
    monthly_returns=[0.02],
    sessions=504,
    tells=True,
)
MODEL_RESULT = ScoresResult(
    scorecard="blake3:" + "c" * 64,
    lead=0.03,
    error=0.012,
    days=2247,
    together=84,
    years=[(2024, 0.04), (2025, 0.02)],
    tells=True,
)


@pytest.mark.proves("data_layer.a_files_measures_say_whose_they_are")
def test_the_lead_and_its_error_are_of_neither_book() -> None:
    """They set the two books apart, so they are kept with no book named."""
    alone = {name: value for name, _, whose, value in measures_of(RESULT) if not whose}

    assert alone == {
        "strategy_lead": 0.031,
        "strategy_lead_error": 0.012,
        "strategy_judged_sessions": 504,
    }


@pytest.mark.proves("data_layer.a_files_measures_say_whose_they_are")
@pytest.mark.parametrize(
    ("book", "held"), [("strategy", FILE), ("list", LIST)], ids=["the-file", "its-list"]
)
def test_each_book_keeps_every_measure_under_its_own_name(
    book: str, held: dict[str, float]
) -> None:
    """The file's numbers never stand under its list, nor the list's under the file."""
    kept = {name: value for name, _, whose, value in measures_of(RESULT) if whose == {"book": book}}

    assert kept == held


@pytest.mark.proves("data_layer.a_files_measures_say_whose_they_are")
def test_a_years_return_is_told_from_the_whole_spans() -> None:
    """Both are a yearly return; only the year's carries its year."""
    yearly = [
        (whose["book"], whose.get("year"), value)
        for name, _, whose, value in measures_of(RESULT)
        if name == "book_yearly_return"
    ]

    assert sorted(yearly, key=str) == [
        ("list", 2024, 0.09),
        ("list", None, LIST["book_yearly_return"]),
        ("strategy", 2024, 0.11),
        ("strategy", None, FILE["book_yearly_return"]),
    ]


@pytest.mark.proves("data_layer.a_files_measures_say_whose_they_are")
@pytest.mark.parametrize("error", [0.012, None], ids=["told", "too-short-for-an-error"])
def test_a_model_has_its_ranking_and_no_book(error: float | None) -> None:
    """A year's ranking is another measure than the span's, and an error it has none of is not
    written as a number."""
    measured = measures_of(MODEL_RESULT if error else replace(MODEL_RESULT, error=None))

    assert measured == [
        ("model_ranking", 1, {}, 0.03),
        *([("model_ranking_error", 1, {}, 0.012)] if error else []),
        ("model_ranked_days", 1, {}, 2247),
        ("model_days_together", 1, {}, 84),
        ("model_ranking_in_a_year", 1, {"year": 2024}, 0.04),
        ("model_ranking_in_a_year", 1, {"year": 2025}, 0.02),
    ]


@pytest.mark.proves("data_layer.a_files_measures_say_whose_they_are")
def test_a_book_that_lacks_a_measure_is_not_kept_in_part() -> None:
    """The missing one is named before anything is written."""
    short = {name: value for name, value in LIST.items() if name != "book_deepest_fall"}

    with pytest.raises(KeyError, match="book_deepest_fall"):
        measures_of(replace(RESULT, books={"strategy": FILE, "list": short}))


@pytest.mark.proves("data_layer.a_chance_comes_true_by_the_lead_alone")
@pytest.mark.parametrize(
    ("ended", "came"),
    [
        pytest.param({"lead": 0.031}, (True, 0.49, None), id="better"),
        pytest.param({"lead": 0.004}, (True, 0.49, None), id="luck-ahead"),
        pytest.param({"lead": -0.004}, (False, 0.09, None), id="luck-behind"),
        pytest.param({"lead": 0.0}, (False, 0.09, None), id="level"),
        pytest.param({"lead": -0.05}, (False, 0.09, None), id="worse"),
        pytest.param({"lead": 0.9, "tells": False}, (None, None, TOO_SHORT), id="too-short"),
        pytest.param(None, (None, None, NOT_RUN), id="did-not-run"),
    ],
)
def test_a_chance_is_scored_by_the_lead_alone_and_unscored_by_name(
    ended: dict[str, float] | None, came: tuple[bool | None, float | None, str | None]
) -> None:
    """Given 0.3, a file ahead of its list scores 0.49 and one behind 0.09, whatever the word its
    lead gets. A span too short to tell, or a file that did not run, says that and no number."""
    chance = settled(0.3, None if ended is None else replace(RESULT, **ended))

    assert (chance.given, chance.came_true, chance.unscored) == (0.3, came[0], came[2])
    assert chance.score == (None if came[1] is None else pytest.approx(came[1]))


@pytest.mark.proves("data_layer.a_file_knows_which_were_judged_before_it")
def test_a_file_is_set_against_the_others_judged_on_its_list() -> None:
    """In the order they ended, a renewed file by its newest verdict alone. Its own bytes judged
    before, a file of another list and one still running are none of them, and of two judged at
    once the one that ends second finds the first."""

    def tried(trial: str, file: str, scorecard: str | None, universe: str = "u") -> EarlierFile:
        return EarlierFile(trial, file, universe, file, scorecard)

    ended = [
        tried("1", "renewed", "a"),
        tried("2", "elsewhere", "b", universe="other"),
        tried("3", "own", "c"),
        tried("4", "second", "d"),
        tried("5", "renewed", "e"),
    ]
    running = [tried("6", "own", None), tried("7", "first", None)]

    held = [*running, *ended]
    assert [one.trial for one in others_on_its_list("6", held)] == ["4", "5"]
    assert [one.trial for one in others_on_its_list("7", held)] == ["3", "4", "5"]
    held = [running[0], *ended, tried("7", "first", "f")]
    assert [one.trial for one in others_on_its_list("6", held)] == ["4", "5", "7"]
    assert others_on_its_list("2", held) == []
