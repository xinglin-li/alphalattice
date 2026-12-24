"""A strategy file's scorecard as it is read: its kept facts, with what they mean today.

The facts were written once, when the file was judged. What they mean follows the number of files
tried, which only grows, so the word is worked out at each read: the one the file had when it was
judged and, beside it, the one its lead would get now.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, date, datetime
from typing import Any, Final

from alphalattice.foundation.data_layer.history_file_results import StandingResult, TryResult
from alphalattice.investment.portfolio_strategy_lab.reporting.strategy_lead import (
    SPOKEN_FROM,
    Lead,
    Word,
    bar,
    word,
)

ONE_LIST: Final = "on one list only"
"""What stands beside "better" until another list agrees."""
OPENED_OUTSIDE: Final = (
    "this span was also opened outside the ledger; tries made there are not counted"
)
"""What a scorecard says of a span that was exported for research."""


def read_scorecard(
    scorecard: Mapping[str, Any],
    standing: StandingResult,
    *,
    held_through: date,
    exported: bool,
) -> dict[str, Any]:
    """What a person or an agent is shown of a judged file.

    Args:
        scorecard: The document kept when it was judged.
        standing: Its lead and the files tried, as the log holds them.
        held_through: The last session the workspace holds now.
        exported: Whether a day of its span was exported for research.
    """
    lead = None if standing.lead is None else Lead(standing.lead, standing.error)
    sessions = scorecard["span"].get("sessions", 0)
    then, now = (word(lead, files, sessions) for files in (standing.files_then, standing.files_now))
    tried = {
        "when_judged": standing.files_then,
        "now": standing.files_now,
        "counted_since": datetime.fromtimestamp(standing.counted_since_us / 1e6, UTC)
        .date()
        .isoformat(),
    }
    chance = standing.chance
    said: dict[str, Any] = {
        "word": then.value,
        "in_words": _in_words(scorecard, lead, then, now, standing),
        "chance": {"given": chance.given}
        | (
            {"not_scored": chance.unscored}
            if chance.score is None
            else {"came_true": chance.came_true, "score": chance.score}
        ),
    }
    if then is Word.BETTER:
        said["only"] = ONE_LIST
    if lead is not None:
        said["word_today"] = now.value
        said["lead"] = _lead_shown(lead, then, standing.files_then, sessions)
        if lead.error is None or "error" not in said["lead"]:
            said["sessions_missing"] = SPOKEN_FROM - sessions
        else:
            said["lead"]["needed_today"] = bar(standing.files_now, sessions) * lead.error
        said["kept_shut"] = {
            "after": scorecard["span"]["prices_through"],
            "through": held_through.isoformat(),
            "writer": "model not known",
        }
    unshown = ("lead", "daily", "last_book")
    facts = {name: kept for name, kept in scorecard.items() if name not in unshown}
    outside = {"opened_outside": OPENED_OUTSIDE} if exported else {}
    return said | {"files_tried": tried} | outside | facts


def read_try(
    scorecard: Mapping[str, Any], result: TryResult, *, files_then: int, files_now: int
) -> dict[str, Any]:
    """One line of a research: the word a try had when it was judged, its lead with the error and
    the bar it had to pass, and the deepest fall; for a file that did not run, what to change. The
    lead in errors is its `t`, beside the mark it had to pass then and the one of today; a book
    that earned what its list did each day has an error of zero, and no `t`."""
    lead = None if result.lead is None else Lead(result.lead, result.error)
    sessions = scorecard["span"].get("sessions", 0)
    then = word(lead, files_then, sessions)
    if lead is None:
        return {"word": then.value, "failed": scorecard["failed"]}
    shown = _lead_shown(lead, then, files_then, sessions)
    marked = (
        {}
        if lead.error is None or "error" not in shown
        else {"mark": bar(files_then, sessions), "mark_today": bar(files_now, sessions)}
        | ({"t": lead.yearly / lead.error} if lead.error else {})
    )
    return {
        "word": then.value,
        "lead": shown,
        **marked,
        "deepest_fall": scorecard["strategy"]["deepest_fall"],
    }


def _lead_shown(lead: Lead, then: Word, files_then: int, sessions: int) -> dict[str, float]:
    """A lead with its error and the bar it had to pass; alone on a span too short to tell, where
    its error is no more to be trusted than a word."""
    if then is Word.TOO_SHORT or lead.error is None:
        return {"yearly": lead.yearly}
    needed = bar(files_then, sessions) * lead.error
    return {"yearly": lead.yearly, "error": lead.error, "needed_to_be_better": needed}


def _in_words(
    scorecard: Mapping[str, Any],
    lead: Lead | None,
    then: Word,
    now: Word,
    standing: StandingResult,
) -> list[str]:
    """The scorecard in a few sentences, what a person asks first said first."""
    span = scorecard["span"]
    if lead is None:
        failed = scorecard["failed"]
        return [f"It did not run: {failed['what']}. {failed['change']}."]
    ran, listed = scorecard["strategy"], scorecard["held_list"]
    tried = standing.files_then
    counted = "the first file tried here" if tried == 1 else f"file number {tried:,} tried here"
    needed = (
        ""  # on a span too short to have an error, no sentence says it
        if lead.error is None
        else f"as {counted} it needed {_points(bar(tried, span['sessions']) * lead.error)}"
    )
    meant = {
        Word.BETTER: f"{needed}, so it is better than its list by more than luck gives, {ONE_LIST}",
        Word.WORSE: "it fell behind by more than luck gives",
        Word.LUCK: f"{needed}, so it cannot be told from luck",
        Word.TOO_SHORT: f"the span is {SPOKEN_FROM - span['sessions']} sessions too short to tell"
        " what that means",
    }[then]
    foretold = (
        f"Before it ran it was given a {standing.chance.given:.0%} chance to end ahead of its"
        f" list, and it {'did' if standing.chance.came_true else 'did not'}."
    )
    sentences = [
        f"From {span['first']} to {span['last']} it earned {ran['yearly_return']:.1%} a year after"
        f" costs, and holding its list {listed['yearly_return']:.1%}.",
        f"Its lead is {_points(lead.yearly)} a year: {meant}.",
        *([] if standing.chance.score is None else [foretold]),
        f"At its deepest it fell {-ran['deepest_fall']:.0%}, its list"
        f" {-listed['deepest_fall']:.0%}. It traded {ran['traded_a_year']:.1f} times its size a"
        f" year, which cost {_points(ran['costs_a_year'])}.",
        f"The prices after {span['prices_through']} were not used.",
    ]
    if now is not then:
        sentences.insert(
            2,
            f"Now that {standing.files_now:,} files were tried, the same lead reads: {now.value}.",
        )
    return sentences


def _points(share: float) -> str:
    return f"{100 * share:.1f} points"


__all__ = ["ONE_LIST", "OPENED_OUTSIDE", "read_scorecard", "read_try"]
