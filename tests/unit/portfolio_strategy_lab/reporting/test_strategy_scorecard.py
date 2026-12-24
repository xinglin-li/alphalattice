"""A scorecard read today: its word when it was judged, and the one its lead would get now."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest

from alphalattice.foundation.data_layer.history_file_results import (
    NOT_RUN,
    TOO_SHORT,
    Chance,
    StandingResult,
    TryResult,
)
from alphalattice.investment.portfolio_strategy_lab.reporting.strategy_lead import bar
from alphalattice.investment.portfolio_strategy_lab.reporting.strategy_scorecard import (
    ONE_LIST,
    OPENED_OUTSIDE,
    read_scorecard,
    read_try,
)

TEST_SOURCE = "src/alphalattice/investment/portfolio_strategy_lab/reporting/strategy_scorecard.py"

KEPT: dict[str, Any] = {
    "span": {
        "first": "2017-01-03",
        "last": "2025-12-19",
        "prices_through": "2025-12-23",
        "sessions": 2250,
    },
    "lead": {"yearly": 0.03, "error": 0.015},
    "strategy": {
        "yearly_return": 0.112,
        "deepest_fall": -0.31,
        "traded_a_year": 3.14,
        "costs_a_year": 0.0031,
    },
    "held_list": {"yearly_return": 0.082, "deepest_fall": -0.34},
    "failed": {"what": "2017-01-03: it returned a number", "change": "answer with shares"},
    "daily": {"sessions": [], "strategy": [], "list": []},
    "days_cut": 3,
}
DAY = 1_766_178_000_000_000  # 2025-12-19 21:00 UTC


def read(
    lead: float | None,
    then: int,
    now: int,
    *,
    exported: bool = False,
    sessions: int = 2250,
    error: float | None = 0.015,
) -> dict[str, Any]:
    error = None if lead is None or sessions < 22 else error
    chance = Chance(0.4, None, None, NOT_RUN if lead is None else TOO_SHORT)
    if lead is not None and sessions == 2250:
        chance = Chance(0.4, lead > 0, 0.36 if lead > 0 else 0.16, None)
    return read_scorecard(
        KEPT | {"span": KEPT["span"] | {"sessions": sessions}},
        StandingResult("blake3:a", lead, error, then, now, DAY, chance),
        held_through=date(2026, 12, 21),
        exported=exported,
    )


@pytest.mark.proves("portfolio_strategy_lab.a_scorecard_says_what_its_lead_means_today")
def test_a_lead_of_two_errors_is_better_as_the_first_file_and_not_once_ten_were_tried() -> None:
    """Two errors pass the first file's 1.66 and not the tenth's 2.61; both words are shown."""
    said = read(0.03, then=1, now=10)

    assert (said["word"], said["word_today"]) == ("better", "cannot be told from luck")
    assert said["only"] == ONE_LIST
    assert said["in_words"] == [
        "From 2017-01-03 to 2025-12-19 it earned 11.2% a year after costs, and holding its list"
        " 8.2%.",
        "Its lead is 3.0 points a year: as the first file tried here it needed 2.5 points, so it"
        " is better than its list by more than luck gives, on one list only.",
        "Now that 10 files were tried, the same lead reads: cannot be told from luck.",
        "Before it ran it was given a 40% chance to end ahead of its list, and it did.",
        "At its deepest it fell 31%, its list 34%. It traded 3.1 times its size a year, which cost"
        " 0.3 points.",
        "The prices after 2025-12-23 were not used.",
    ]
    assert said["lead"]["needed_to_be_better"] == pytest.approx(1.6593 * 0.015, rel=1e-3)
    assert said["lead"]["needed_today"] == pytest.approx(2.6146 * 0.015, rel=1e-3)
    assert said["files_tried"] == {"when_judged": 1, "now": 10, "counted_since": "2025-12-19"}
    assert (said["days_cut"], "daily" in said, "opened_outside" in said) == (3, False, False)
    assert said["kept_shut"]["after"] == "2025-12-23"


@pytest.mark.proves("portfolio_strategy_lab.a_scorecard_says_what_its_lead_means_today")
def test_a_file_that_did_not_run_has_a_word_and_no_number() -> None:
    """It still counts among the files tried, and a span exported for research is named."""
    said = read(None, then=2, now=2, exported=True)

    assert said["word"] == "did not run"
    assert said["in_words"] == [
        "It did not run: 2017-01-03: it returned a number. answer with shares."
    ]
    assert not {"lead", "word_today", "only"} & said.keys()
    assert said["opened_outside"] == OPENED_OUTSIDE


@pytest.mark.proves("portfolio_strategy_lab.a_scorecard_says_what_its_lead_means_today")
@pytest.mark.parametrize(("sessions", "missing"), [(252, 252), (21, 483)], ids=["year", "month"])
def test_a_span_too_short_to_tell_keeps_its_measures_and_shows_no_error(
    sessions: int, missing: int
) -> None:
    """A lead of sixty errors over one year is a lead and nothing more, and so is one over a
    month, which has no error at all."""
    said = read(0.9, then=1, now=1, sessions=sessions)

    assert (said["word"], said["lead"]) == ("the span is too short to tell", {"yearly": 0.9})
    assert said["sessions_missing"] == missing
    assert (said["days_cut"], "only" in said) == (3, False)
    assert said["in_words"][1] == (
        f"Its lead is 90.0 points a year: the span is {missing} sessions too short to tell what"
        " that means."
    )


@pytest.mark.proves("portfolio_strategy_lab.a_scorecard_says_what_its_lead_means_today")
@pytest.mark.parametrize(
    ("lead", "meant"),
    [
        pytest.param(-0.03, "-3.0 points a year: it fell behind by more than luck gives", id="w"),
        pytest.param(
            0.01,
            "1.0 points a year: as file number 12 tried here it needed 4.0 points, so it cannot"
            " be told from luck",
            id="luck",
        ),
    ],
)
def test_a_lead_is_said_with_what_it_needed(lead: float, meant: str) -> None:
    """The twelfth file needs more than the first, and its place is named."""
    assert read(lead, then=12, now=12)["in_words"][1] == f"Its lead is {meant}."


@pytest.mark.proves("portfolio_strategy_lab.a_scorecard_says_what_its_lead_means_today")
@pytest.mark.parametrize(
    ("lead", "sessions", "word", "chance"),
    [
        pytest.param(0.06, 2250, "better", {"came_true": True, "score": 0.36}, id="better"),
        pytest.param(
            0.01, 2250, "cannot be told from luck", {"came_true": True, "score": 0.36}, id="luck"
        ),
        pytest.param(-0.06, 2250, "worse", {"came_true": False, "score": 0.16}, id="worse"),
        pytest.param(
            0.9, 252, "the span is too short to tell", {"not_scored": TOO_SHORT}, id="too-short"
        ),
        pytest.param(None, 2250, "did not run", {"not_scored": NOT_RUN}, id="did-not-run"),
    ],
)
def test_the_chance_it_was_given_stands_beside_each_word(
    lead: float | None, sessions: int, word: str, chance: dict[str, Any]
) -> None:
    """A lead that cannot be told from luck is still a lead, so its chance came true; the words
    say what came only where it has a score."""
    said = read(lead, then=1, now=1, sessions=sessions)

    assert (said["word"], said["chance"]) == (word, {"given": 0.4} | chance)
    spoken = [line for line in said["in_words"] if "40% chance" in line]
    assert [line.endswith("it did.") for line in spoken] == (
        [chance["came_true"]] if "score" in chance else []
    )


@pytest.mark.proves("portfolio_strategy_lab.a_scorecard_says_what_its_lead_means_today")
@pytest.mark.parametrize(
    ("lead", "error", "sessions"),
    [(0.03, 0.015, 2250), (0.0, 0.0, 2250), (0.03, 0.015, 252), (None, None, 2250)],
    ids=["told", "the-list-itself", "too-short", "did-not-run"],
)
def test_a_try_reads_in_a_research_as_its_scorecard_did_when_it_was_judged(
    lead: float | None, error: float | None, sessions: int
) -> None:
    """What was tried since moves neither its word nor the lead it needed, only the mark its two
    errors would have to pass today. A span too short to tell has no mark, and a file that earned
    what its list did each day has no error to count its lead in."""
    kept = KEPT | {"span": KEPT["span"] | {"sessions": sessions}}

    line = read_try(kept, TryResult("blake3:a", lead, error), files_then=2, files_now=40)

    card = read(lead, then=2, now=40, sessions=sessions, error=error)
    today = card.get("lead", {}).pop("needed_today", None)
    assert line["word"] == card["word"]
    if lead is None:
        assert line == {"word": "did not run", "failed": KEPT["failed"]}
    else:
        assert (line["lead"], line["deepest_fall"]) == (card["lead"], -0.31)
        assert line.get("t") == (pytest.approx(2.0) if error and today is not None else None)
        marks = (line.get("mark"), line.get("mark_today"))
        assert marks == ((None, None) if today is None else (bar(2, sessions), bar(40, sessions)))
