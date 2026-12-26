"""What a strategy file's try came to, on the log beside its entry.

`record_result` writes the measures of a running try and ends it as completed; `record_failure`
ends one its own file stopped. Each is one unit, so a try that has ended always has its scorecard
and an open one never does, and the chance its writer gave it at the entry is settled with it.
`file_result` reads it back with how many files had been tried.
Nothing here says what the numbers mean: that word follows them and the count each time they are
read (`strategy_lead.word`), and is stored nowhere.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Final, NamedTuple

from alphalattice.foundation.data_layer import return_series
from alphalattice.foundation.data_layer.history_file_tries import (
    METHOD,
    FileFault,
    complete,
    counted,
    fail,
)
from alphalattice.foundation.data_layer.history_runtime import define_in
from alphalattice.foundation.data_layer.log import HostLog, uuid7

SCORECARD: Final = "strategy_scorecard"
"""The artifact type of a judged file's scorecard; its body is its workspace's."""
_SCORECARD_TEXT: Final = "A strategy file's scorecard: its book and its list's on the same days."
LEAD: Final = "strategy_lead"
LEAD_ERROR: Final = "strategy_lead_error"
SESSIONS: Final = "strategy_judged_sessions"
"""How many sessions a file was judged on: with the lead, its error and the files tried, all that
the word it got is worked out from (`strategy_lead.word`)."""
_METRICS: Final[Mapping[str, tuple[str, str]]] = {
    LEAD: ("higher", "A file's yearly return above holding its own list, both after costs."),
    LEAD_ERROR: ("none", "How far a file's yearly lead would move had the days come otherwise."),
    SESSIONS: ("none", "How many sessions a file was judged on."),
    "book_yearly_return": ("higher", "A book's yearly return after costs; in a year, that year's."),
    "book_yearly_volatility": ("lower", "How much a book's daily returns vary, a year."),
    "book_deepest_fall": ("higher", "A book's deepest fall from its highest worth, below zero."),
    "book_traded_a_year": ("none", "The share of itself a book trades one way in a year."),
    "book_costs_a_year": ("lower", "The return a book gives up to its trading costs in a year."),
}
"""Each measure's better direction and what it is; every one but the sessions is a ratio."""
CHANCE_SCORE: Final = "chance_brier_score"
"""What a settled chance scores: the square of how far it stood from what came."""
_CHANCE_TEXT: Final = "How far the chance given at an entry stood from what came, squared."
NOT_RUN: Final = "did_not_run"
TOO_SHORT: Final = "span_too_short"
"""Why an ended try's chance has no score."""
BOOK_MEASURES: Final = tuple(name for name in _METRICS if name.startswith("book_"))
"""What is measured of the file's book and of its list's alike."""
_RESULT: Final = (
    "SELECT a.content_digest, max(CASE WHEN n.name = ? THEN m.value END),"
    " max(CASE WHEN n.name = ? THEN m.value END)"
    " FROM artifact a LEFT JOIN measure m ON m.artifact_id = a.artifact_id"
    " LEFT JOIN definition_name n ON n.definition_id = m.metric_id AND n.family = 'metric'"
    " WHERE a.trial_id = ? AND a.type_id = (SELECT definition_id FROM definition_name"
    " WHERE family = 'artifact_type' AND name = ?) GROUP BY a.artifact_id"
)
_CHANCE: Final = (
    "SELECT p.prediction_id, p.confidence, p.score, json_extract(e.attrs, '$.came_true'),"
    " json_extract(e.attrs, '$.unscored') FROM prediction p"
    " LEFT JOIN event e ON e.seq = p.outcome_seq"
    " WHERE p.trial_id = ? AND json_extract(p.target, '$.kind') = ?"
)
_NEWEST: Final = (
    "SELECT t.trial_id FROM trial t JOIN recipe r ON r.recipe_key = t.recipe_key"
    " JOIN selection s ON s.selection_id = t.selection_id"
    " JOIN definition_name n ON n.definition_id = r.method_id"
    " WHERE n.family = 'method' AND n.name = ? AND json_extract(r.params, '$.file') = ?"
    " AND s.workspace_id = ? AND t.state <> 'cancelled' ORDER BY t.registered_seq DESC LIMIT 1"
)


@dataclass(frozen=True)
class FileResult:
    """What a judged file came to, as the log keeps it."""

    scorecard: str
    """The digest of its scorecard's document."""
    lead: float
    error: float
    books: Mapping[str, Mapping[str, float]]
    """`BOOK_MEASURES` of each book: the `strategy`'s and the `list`'s."""
    years: Sequence[tuple[int, Mapping[str, float]]]
    """Each calendar year with each book's return in it."""
    months: Sequence[str]
    """The span's months, as YYYY-MM."""
    monthly_returns: Sequence[float]
    """The file's own return in each of them, after costs."""
    sessions: int
    """How many sessions it was judged on."""
    tells: bool
    """Whether the span is long enough for the lead to mean anything: over a shorter one the
    chance its writer gave it is left unscored."""


class Chance(NamedTuple):
    """The chance a file was given at its entry to beat holding its list, and what came."""

    given: float
    came_true: bool | None
    """Whether its lead was above zero, whatever word it got; None when it has no score."""
    score: float | None
    unscored: str | None
    """`NOT_RUN` or `TOO_SHORT` when it has no score."""


class TryResult(NamedTuple):
    """What an ended try came to, whatever was tried beside it."""

    scorecard: str
    lead: float | None
    """None, like the error, when its own file stopped it."""
    error: float | None


class StandingResult(NamedTuple):
    """The result of a try that has ended, as it is read back."""

    scorecard: str
    lead: float | None
    """None, like the error, when its own file stopped it."""
    error: float | None
    files_then: int
    """How many files had been tried when this one started, itself among them."""
    files_now: int
    counted_since_us: int
    """When this store counted its first file."""
    chance: Chance


def measures_of(result: FileResult) -> list[tuple[str, int, dict[str, str | int], float]]:
    """A result as the measures the log keeps: each one's name, version, whose it is and value.

    Raises:
        KeyError: A book lacks one of `BOOK_MEASURES`.
    """
    measures: list[tuple[str, int, dict[str, str | int], float]] = [
        (LEAD, 1, {}, result.lead),
        (LEAD_ERROR, 1, {}, result.error),
        (SESSIONS, 1, {}, result.sessions),
    ]
    for book, measured in result.books.items():
        measures += [(name, 1, {"book": book}, measured[name]) for name in BOOK_MEASURES]
    for year, returns in result.years:
        measures += [
            ("book_yearly_return", 1, {"book": book, "year": year}, value)
            for book, value in returns.items()
        ]
    return measures


def settled(given: float, result: FileResult | None) -> Chance:
    """What came of the chance `given` once a try ended with `result`; None did not run. It came
    true when the lead is above zero, whatever word that lead gets."""
    if result is None:
        return Chance(given, None, None, NOT_RUN)
    if not result.tells:
        return Chance(given, None, None, TOO_SHORT)
    came_true = result.lead > 0
    off = given - came_true
    return Chance(given, came_true, off * off, None)


def record_result(
    log: HostLog, workspace: str, trial: str, result: FileResult, *, actor: tuple[str, str]
) -> None:
    """Keep a running try's result and end it as completed: all of it or none of it.

    Raises:
        DataError: `trial` is no running try of this workspace.
    """
    measures = measures_of(result)
    with log.unit() as con:
        complete(log, workspace, trial, actor=actor)
        artifact = _scorecard(log, con, workspace, trial, result.scorecard, actor)
        log.record(
            "result.recorded", artifact, {"measures": measures}, workspace=workspace, actor=actor
        )
        recipe = con.execute("SELECT recipe_key FROM trial WHERE trial_id = ?", (trial,)).fetchone()
        series, body = return_series.produced(
            trial, recipe[0], result.months, result.monthly_returns, 1
        )
        log.record(
            "artifact.produced",
            ("artifact", uuid7()),
            series,
            body=body,
            workspace=workspace,
            actor=actor,
        )
        _settle(log, con, workspace, trial, actor, result)
    log.flush()


def record_failure(
    log: HostLog,
    workspace: str,
    trial: str,
    fault: FileFault,
    scorecard: str,
    *,
    actor: tuple[str, str],
) -> None:
    """End a running try by what its own file did, with the scorecard that says it."""
    with log.unit() as con:
        fail(log, workspace, trial, fault, actor=actor)
        _scorecard(log, con, workspace, trial, scorecard, actor)
        _settle(log, con, workspace, trial, actor)
    log.flush()


def _settle(
    log: HostLog,
    con: sqlite3.Connection,
    workspace: str,
    trial: str,
    actor: tuple[str, str],
    result: FileResult | None = None,
) -> None:
    """Say what came of the chance a try was entered with: a score, or why it has none."""
    prediction, given, *_ = con.execute(_CHANCE, (trial, METHOD)).fetchone()
    chance = settled(given, result)
    named = {"came_true": chance.came_true, "unscored": chance.unscored}
    came = {name: said for name, said in named.items() if said is not None}
    subject = ("prediction", str(prediction))
    log.record("outcome.observed", subject, came, workspace=workspace, actor=actor)
    if chance.score is None:
        return
    spec = {"unit": "ratio", "direction": "lower", "params": {}}
    define_in(log, con, "metric", CHANCE_SCORE, _CHANCE_TEXT, spec, workspace=workspace)
    scored = {"score": chance.score, "metric": CHANCE_SCORE, "metric_version": 1}
    log.record("prediction.scored", subject, scored, workspace=workspace, actor=actor)


def _scorecard(
    log: HostLog,
    con: sqlite3.Connection,
    workspace: str,
    trial: str,
    digest: str,
    actor: tuple[str, str],
) -> tuple[str, str]:
    """A try's scorecard as its artifact, its type and measures defined before the first."""
    for name, (direction, text) in _METRICS.items():
        unit = "sessions" if name == SESSIONS else "ratio"
        spec = {"unit": unit, "direction": direction, "params": {}}
        define_in(log, con, "metric", name, text, spec, workspace=workspace)
    kept = {"storage": "none", "table": None, "measures": sorted(_METRICS), "keep": "forever"}
    define_in(log, con, "artifact_type", SCORECARD, _SCORECARD_TEXT, kept, workspace=workspace)
    artifact = ("artifact", uuid7())
    profile = {
        "type": SCORECARD,
        "type_version": 1,
        "identity_kind": "content",
        "storage": "none",
        "meaning": _SCORECARD_TEXT,
        "trial_id": trial,
        "content_digest": digest,
    }
    log.record("artifact.produced", artifact, profile, workspace=workspace, actor=actor)
    return artifact


def newest_try(log: HostLog, workspace: str, file: str) -> str | None:
    """The newest try of these bytes in a workspace, open or ended; None when none was entered."""
    found = log.read(_NEWEST, (METHOD, file, workspace))
    return str(found[0][0]) if found else None


def try_result(con: sqlite3.Connection, trial: str) -> TryResult | None:
    """What a try came to, or None while it is open and when a person stopped it."""
    found = con.execute(_RESULT, (LEAD, LEAD_ERROR, trial, SCORECARD)).fetchone()
    return None if found is None else TryResult(*found)


def file_result(log: HostLog, trial: str) -> StandingResult | None:
    """The result of a try, or None while it is open."""
    with log.reading() as con:
        found = try_result(con, trial)
        if found is None:
            return None
        _, given, score, came_true, unscored = con.execute(_CHANCE, (trial, METHOD)).fetchone()
        then, now = counted(log, trial), counted(log)
    assert now.first_us is not None  # this try started
    chance = Chance(given, None if came_true is None else bool(came_true), score, unscored)
    return StandingResult(*found, then.files, now.files, now.first_us, chance)


__all__ = [
    "BOOK_MEASURES",
    "CHANCE_SCORE",
    "LEAD",
    "LEAD_ERROR",
    "NOT_RUN",
    "SCORECARD",
    "SESSIONS",
    "TOO_SHORT",
    "Chance",
    "FileResult",
    "StandingResult",
    "TryResult",
    "file_result",
    "measures_of",
    "newest_try",
    "record_failure",
    "record_result",
    "settled",
    "try_result",
]
