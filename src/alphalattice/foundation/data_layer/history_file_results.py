"""What a file's try came to, on the log beside its entry.

`record_result` writes the measures of a running try and ends it as completed; `record_failure`
ends one its own file stopped. Each is one unit, so a try that has ended always has its scorecard
and an open one never does, and the chance its writer gave it at the entry is settled with it.
`file_result` reads it back with how many files had been tried.
Nothing here says what the numbers mean: that word follows them and the count each time they are
read (`strategy_lead.word`), and is stored nowhere.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator, Mapping, Sequence
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Final, NamedTuple

from alphalattice.foundation.data_layer import return_series
from alphalattice.foundation.data_layer.history_file_tries import (
    BACKUP_FILE_COUNT,
    CHANCE_OF,
    METHOD,
    TOLD,
    FileFault,
    complete,
    counted_in,
    fail,
)
from alphalattice.foundation.data_layer.log import HostLog, define_in, uuid7
from alphalattice.kernel.clock import own_day

LEAD: Final = "strategy_lead"
LEAD_ERROR: Final = "strategy_lead_error"
SESSIONS: Final = "strategy_judged_sessions"
"""How many sessions a file was judged on: with the lead, its error and the files tried, all that
the word it got is worked out from (`strategy_lead.word`)."""
RANKING: Final = "model_ranking"
RANKING_ERROR: Final = "model_ranking_error"
RANKED_DAYS: Final = "model_ranked_days"
DAYS_TOGETHER: Final = "model_days_together"
"""How many days stay together in a model's error: the one number more its word needs."""
_RANKING_YEAR: Final = "model_ranking_in_a_year"
_COUNTED: Final = frozenset({SESSIONS, RANKED_DAYS, DAYS_TOGETHER})
"""The measures that count sessions; every other is a ratio."""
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
"""Each measure's better direction and what it is."""
_MODEL_METRICS: Final[Mapping[str, tuple[str, str]]] = {
    RANKING: ("higher", "How a model's scores ranked what followed, on average, -1 to 1."),
    _RANKING_YEAR: ("higher", "The same over one calendar year."),
    RANKING_ERROR: ("none", "How far a model's ranking would move had the days come otherwise."),
    RANKED_DAYS: ("none", "How many days a model's scores were read on."),
    DAYS_TOGETHER: ("none", "How many days stay together in a model's error."),
}


class Scorecard(NamedTuple):
    """How a kind of file's scorecard stands on the log; its body is its workspace's."""

    type: str
    """Its artifact type."""
    text: str
    lead: str
    """The measure its word is of."""
    error: str
    metrics: Mapping[str, tuple[str, str]]


SCORECARDS: Final[Mapping[str, Scorecard]] = {
    "strategy": Scorecard(
        "strategy_scorecard",
        "A strategy file's scorecard: its book and its list's on the same days.",
        LEAD,
        LEAD_ERROR,
        _METRICS,
    ),
    "model": Scorecard(
        "model_scorecard",
        "A model file's scorecard: how its scores ranked the returns that followed.",
        RANKING,
        RANKING_ERROR,
        _MODEL_METRICS,
    ),
}
"""Each kind of file's, by the kind an entry names."""
CHANCE_SCORE: Final = "chance_brier_score"
"""What a settled chance scores: the square of how far it stood from what came."""
_CHANCE_TEXT: Final = "How far the chance given at an entry stood from what came, squared."
NOT_RUN: Final = "did_not_run"
TOO_SHORT: Final = "span_too_short"
"""Why an ended try's chance has no score."""
BOOK_MEASURES: Final = tuple(name for name in _METRICS if name.startswith("book_"))
"""What is measured of the file's book and of its list's alike."""
_FILE: Final = "json_extract(r.params, '$.file')"
_RESULT: Final = (
    "SELECT a.content_digest,"
    " max(CASE WHEN n.name IN (SELECT value FROM json_each(?)) THEN m.value END),"
    " max(CASE WHEN n.name IN (SELECT value FROM json_each(?)) THEN m.value END),"
    " EXISTS(SELECT 1 FROM definition_name d WHERE d.definition_id = a.type_id"
    " AND d.family = 'artifact_type' AND d.name = ?),"
    f" (SELECT {TOLD.format(file=_FILE)}"
    " FROM trial t JOIN recipe r ON r.recipe_key = t.recipe_key WHERE t.trial_id = a.trial_id)"
    " FROM artifact a LEFT JOIN measure m ON m.artifact_id = a.artifact_id"
    " LEFT JOIN definition_name n ON n.definition_id = m.metric_id AND n.family = 'metric'"
    " WHERE a.trial_id = ? AND a.type_id IN (SELECT definition_id FROM definition_name"
    " WHERE family = 'artifact_type' AND name IN (SELECT value FROM json_each(?)))"
    " GROUP BY a.artifact_id"
)


_EPOCH: Final = datetime.fromtimestamp(0, UTC)
YEAR_OPENED: Final = "strategy_file.year_opened"
_YEAR_TEXT: Final = "The prices kept from a judged strategy file were opened to put it to work."
_YEAR_SPEC: Final = {
    "work": False,
    "subject": "trial",
    "required": ["after", "through"],
    "text": "none",
    "durable": True,
}
_YEAR: Final = (
    "SELECT recorded_us FROM event WHERE type = ? AND subject_id = ? ORDER BY seq LIMIT 1"
)
_OPENINGS: Final = (
    "SELECT o.subject_id, o.recorded_us, json_extract(o.attrs, '$.through') FROM event o"
    " JOIN trial own ON own.trial_id = ? JOIN selection s ON s.selection_id = own.selection_id"
    " WHERE o.type = ? AND o.subject_id <> own.trial_id AND o.workspace_id = s.workspace_id"
    " ORDER BY o.seq"
)
_FAMILY: Final = (
    "WITH RECURSIVE family(trial_id) AS (SELECT ?1"
    " UNION SELECT json_extract(t.context, '$.parent') FROM family f"
    " JOIN trial t ON t.trial_id = f.trial_id WHERE json_extract(t.context, '$.parent') IS NOT NULL"
    " UNION SELECT t.trial_id FROM family f"
    " JOIN trial t ON json_extract(t.context, '$.parent') = f.trial_id"
    " UNION SELECT t.trial_id FROM family f JOIN trial o ON o.trial_id = f.trial_id"
    " JOIN recipe same ON same.recipe_key = o.recipe_key"
    " JOIN recipe r ON json_extract(r.params, '$.file') = json_extract(same.params, '$.file')"
    " JOIN trial t ON t.recipe_key = r.recipe_key)"
    " SELECT trial_id FROM family WHERE trial_id IN (SELECT value FROM json_each(?2))"
)
YEAR_SHOWN: Final = "strategy_file.year_shown"
_SHOWN_TEXT: Final = "What the prices kept from a judged strategy file came to, once all were read."
_SHOWN_SPEC: Final = _YEAR_SPEC | {"required": ["through", "list_revision", "document"]}
_SHOWN: Final = (
    "SELECT json_extract(attrs, '$.document') FROM event WHERE type = ? AND subject_id = ?"
    " AND json_extract(attrs, '$.through') = ? AND json_extract(attrs, '$.list_revision') = ?"
    " ORDER BY seq LIMIT 1"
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
    " AND s.workspace_id = ? AND t.state <> 'cancelled'"
    " AND NOT (? AND t.state IN ('registered', 'running')) ORDER BY t.registered_seq DESC LIMIT 1"
)
_STRATEGY_ENTRIES: Final = (
    "SELECT t.trial_id, json_extract(t.context, '$.label'),"
    " coalesce(json_extract(h.attrs, '$.change'), x.text),"
    " t.state, p.confidence,"
    " max(CASE WHEN n.name = ? THEN m.value END),"
    " max(CASE WHEN n.name = ? THEN m.value END),"
    " cast(max(CASE WHEN n.name = ? THEN m.value END) AS integer)"
    " FROM trial t JOIN recipe r ON r.recipe_key = t.recipe_key"
    " JOIN selection s ON s.selection_id = t.selection_id"
    " JOIN definition_lineage u ON u.definition_id = s.universe_id"
    " JOIN definition_lineage k ON k.definition_id = r.method_id AND k.name = ?"
    " JOIN hypothesis i ON i.hypothesis_id = t.hypothesis_id"
    " JOIN event h ON h.seq = i.stated_seq JOIN event_text x ON x.seq = h.seq"
    " JOIN prediction p ON p.trial_id = t.trial_id AND json_extract(p.target, '$.true_when') = ?"
    " LEFT JOIN artifact a ON a.trial_id = t.trial_id AND a.type_id IN"
    " (SELECT definition_id FROM definition_name WHERE family = 'artifact_type' AND name = ?)"
    " LEFT JOIN measure m ON m.artifact_id = a.artifact_id"
    " LEFT JOIN definition_name n ON n.definition_id = m.metric_id AND n.family = 'metric'"
    " WHERE s.workspace_id = ? AND (? IS NULL OR u.name = ?)"
    " AND (? IS NULL OR t.registered_seq < (SELECT registered_seq FROM trial WHERE trial_id = ?))"
    " AND (? IS NULL OR t.trial_id IN (SELECT value FROM json_each(?)))"
    " GROUP BY t.trial_id ORDER BY t.registered_seq DESC"
)
_STRATEGY_SOURCES: Final = (
    "SELECT t.trial_id, json_extract(r.params, '$.file'), e.recorded_us, t.state"
    " FROM trial t JOIN recipe r ON r.recipe_key = t.recipe_key"
    " JOIN selection s ON s.selection_id = t.selection_id"
    " JOIN definition_lineage k ON k.definition_id = r.method_id AND k.name = ?"
    " JOIN event e ON e.seq = t.registered_seq"
    " WHERE s.workspace_id = ? AND EXISTS (SELECT 1 FROM prediction p"
    " WHERE p.trial_id = t.trial_id AND json_extract(p.target, '$.true_when') = ?)"
    " ORDER BY t.registered_seq DESC"
)
_PRIOR_SOURCE: Final = (
    "SELECT parent.trial_id, entered.recorded_us FROM trial own"
    " JOIN trial parent ON parent.trial_id = json_extract(own.context, '$.parent')"
    " JOIN selection s ON s.selection_id = parent.selection_id"
    " JOIN event entered ON entered.seq = parent.registered_seq"
    " WHERE own.trial_id = ? AND s.workspace_id = ?"
)

_ENDED: Final = (
    "SELECT 1 FROM trial t JOIN recipe r ON r.recipe_key = t.recipe_key"
    " JOIN selection s ON s.selection_id = t.selection_id"
    " JOIN definition_name n ON n.definition_id = r.method_id"
    " WHERE n.family = 'method' AND n.name = ? AND json_extract(r.params, '$.file') = ?"
    " AND s.workspace_id = ? AND t.state IN ('completed', 'failed') LIMIT 1"
)
_WRITTEN: Final = (
    "SELECT min(e.recorded_us) FROM trial t JOIN recipe r ON r.recipe_key = t.recipe_key"
    " JOIN definition_name n ON n.definition_id = r.method_id"
    " JOIN event e ON e.seq = t.registered_seq"
    " WHERE n.family = 'method' AND n.name = ? AND json_extract(r.params, '$.file') = ?"
)
_JUDGED: Final = (
    "SELECT t.trial_id, h.goal_id, e.recorded_us, a.content_digest,"
    f" {BACKUP_FILE_COUNT.format(trial='t.trial_id', until='NULL')} FROM artifact a"
    " JOIN trial t ON t.trial_id = a.trial_id JOIN selection s ON s.selection_id = t.selection_id"
    " JOIN event e ON e.seq = t.ended_seq"
    " LEFT JOIN hypothesis h ON h.hypothesis_id = t.hypothesis_id"
    " WHERE a.type_id = (SELECT definition_id FROM definition_name"
    " WHERE family = 'artifact_type' AND name = ?) AND s.workspace_id = ? AND t.state = 'completed'"
    " ORDER BY t.registered_seq DESC"
)
_JUDGED_FILES: Final = (
    "SELECT t.trial_id, json_extract(r.params, '$.file')"
    " || coalesce(json_extract(r.params, '$.tables'), '') AS file, s.universe_id AS universe,"
    " json_extract(t.context, '$.label') AS label, a.content_digest AS scorecard"
    " FROM trial own JOIN selection asked ON asked.selection_id = own.selection_id"
    " JOIN selection s ON s.workspace_id = asked.workspace_id"
    " JOIN trial t ON t.selection_id = s.selection_id"
    " JOIN recipe r ON r.recipe_key = t.recipe_key"
    " LEFT JOIN artifact a ON a.trial_id = t.trial_id AND t.state = 'completed'"
    " AND a.type_id = (SELECT definition_id FROM definition_name"
    " WHERE family = 'artifact_type' AND name = ?)"
    " WHERE own.trial_id = ? AND (a.artifact_id IS NOT NULL OR t.trial_id = own.trial_id)"
    " ORDER BY t.ended_seq"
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


@dataclass(frozen=True)
class ScoresResult:
    """What a judged model came to, as the log keeps it."""

    scorecard: str
    """The digest of its scorecard's document."""
    lead: float
    """How its scores ranked what followed, on average, from -1 to 1."""
    error: float | None
    """None over a span too short for one."""
    days: int
    """How many days it is the average of."""
    together: int
    """How many of them stay together in the error."""
    years: Sequence[tuple[int, float]]
    """Each calendar year's own."""
    tells: bool
    """Whether the span is long enough for the ranking to mean anything."""


class Chance(NamedTuple):
    """The chance a file was given at its entry to come out above zero, and what came."""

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
    """A strategy's lead over its list, or how a model's scores ranked what followed; None, like
    the error, when its own file stopped it."""
    error: float | None
    is_model: bool = False
    told: int = 1
    """The most versions its maker was ever said to have tried, this one among them."""


class StandingResult(NamedTuple):
    """The result of a try that has ended, as it is read back."""

    scorecard: str
    lead: float | None
    error: float | None
    files_then: int
    """How many files had been tried when this one started, itself among them."""
    files_now: int
    """How many its bar counts today: never fewer, though a set was ended before all of it ran."""
    counted_since_us: int
    """When this store counted its first file."""
    chance: Chance
    files_from_backup: int | None = None
    told: int = 1
    """The most versions its maker was ever said to have tried, this one among them."""


def measures_of(
    result: FileResult | ScoresResult,
) -> list[tuple[str, int, dict[str, str | int], float]]:
    """A result as the measures the log keeps: each one's name, version, whose it is and value.

    Raises:
        KeyError: A book lacks one of `BOOK_MEASURES`.
    """
    if isinstance(result, ScoresResult):
        error = [] if result.error is None else [(RANKING_ERROR, 1, {}, result.error)]
        years = [(_RANKING_YEAR, 1, {"year": year}, mean) for year, mean in result.years]
        counted = [(RANKED_DAYS, 1, {}, result.days), (DAYS_TOGETHER, 1, {}, result.together)]
        return [(RANKING, 1, {}, result.lead), *error, *counted, *years]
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


def settled(given: float, result: FileResult | ScoresResult | None) -> Chance:
    """What came of the chance `given` once a try ended with `result`; None did not run. It came
    true when the lead, or a model's ranking, is above zero, whatever word that gets."""
    if result is None:
        return Chance(given, None, None, NOT_RUN)
    if not result.tells:
        return Chance(given, None, None, TOO_SHORT)
    came_true = result.lead > 0
    off = given - came_true
    return Chance(given, came_true, off * off, None)


def record_result(
    log: HostLog,
    workspace: str,
    trial: str,
    result: FileResult | ScoresResult,
    *,
    actor: tuple[str, str],
) -> None:
    """Keep a running try's result and end it as completed: all of it or none of it.

    Raises:
        DataError: `trial` is no running try of this workspace.
    """
    measures = measures_of(result)
    kind = "model" if isinstance(result, ScoresResult) else "strategy"
    with log.unit() as con:
        complete(log, workspace, trial, actor=actor)
        artifact = _scorecard(log, con, workspace, trial, result.scorecard, actor, kind)
        log.record(
            "result.recorded", artifact, {"measures": measures}, workspace=workspace, actor=actor
        )
        if isinstance(result, FileResult):
            _keep_returns(log, con, workspace, trial, result, actor)
        _settle(log, con, workspace, trial, actor, result)
    log.flush()


def _keep_returns(
    log: HostLog,
    con: sqlite3.Connection,
    workspace: str,
    trial: str,
    result: FileResult,
    actor: tuple[str, str],
) -> None:
    """The months of a file's own book, as the series other results are set beside."""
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


def record_failure(
    log: HostLog,
    workspace: str,
    trial: str,
    fault: FileFault,
    scorecard: str,
    *,
    kind: str = "strategy",
    actor: tuple[str, str],
) -> None:
    """End a running try by what its own file did, with the scorecard that says it."""
    with log.unit() as con:
        fail(log, workspace, trial, fault, actor=actor)
        _scorecard(log, con, workspace, trial, scorecard, actor, kind)
        _settle(log, con, workspace, trial, actor)
    log.flush()


def _settle(
    log: HostLog,
    con: sqlite3.Connection,
    workspace: str,
    trial: str,
    actor: tuple[str, str],
    result: FileResult | ScoresResult | None = None,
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
    kind: str,
) -> tuple[str, str]:
    """A try's scorecard as its artifact, its type and measures defined before the first."""
    card = SCORECARDS[kind]
    for name, (direction, text) in card.metrics.items():
        unit = "sessions" if name in _COUNTED else "ratio"
        spec = {"unit": unit, "direction": direction, "params": {}}
        define_in(log, con, "metric", name, text, spec, workspace=workspace)
    kept = {"storage": "none", "table": None, "measures": sorted(card.metrics), "keep": "forever"}
    define_in(log, con, "artifact_type", card.type, card.text, kept, workspace=workspace)
    artifact = ("artifact", uuid7())
    profile = {
        "type": card.type,
        "type_version": 1,
        "identity_kind": "content",
        "storage": "none",
        "meaning": card.text,
        "trial_id": trial,
        "content_digest": digest,
    }
    log.record("artifact.produced", artifact, profile, workspace=workspace, actor=actor)
    return artifact


def open_year(
    log: HostLog, workspace: str, trial: str, *, after: date, through: date, actor: tuple[str, str]
) -> None:
    """Mark that the prices kept from a judged try are shown to it, before any of them is read. A
    try whose year is open keeps its first mark."""
    with log.unit() as con:
        if con.execute(_YEAR, (YEAR_OPENED, trial)).fetchone() is None:
            define_in(
                log, con, "event_type", YEAR_OPENED, _YEAR_TEXT, _YEAR_SPEC, workspace=workspace
            )
            span = {"after": after.isoformat(), "through": through.isoformat()}
            log.record(YEAR_OPENED, ("trial", trial), span, workspace=workspace, actor=actor)
    log.flush()


def year_opened(log: HostLog, trial: str) -> date | None:
    """The day the prices kept from a try were first shown to it, or None while they are shut."""
    found = log.read(_YEAR, (YEAR_OPENED, trial))
    if not found:
        return None
    return own_day(_EPOCH + timedelta(microseconds=found[0][0]))


class Seen(NamedTuple):
    """A year kept shut that another version of the same strategy has already been shown."""

    on: date
    """The day it was opened to put that version to work."""
    through: date
    """The last session it was opened through: only the days after it are unseen."""


def year_seen(log: HostLog, trial: str) -> Seen | None:
    """When prices kept from a try were first shown to another of its family: the versions joined
    by the try each names as the one it was changed from, and every try of the same files."""
    openings = {
        str(at): (us, through) for at, us, through in log.read(_OPENINGS, (trial, YEAR_OPENED))
    }
    if not openings:
        return None
    kin = {str(at) for (at,) in log.read(_FAMILY, (trial, json.dumps(list(openings))))}
    for at, (us, through) in openings.items():
        if at in kin:
            opened = own_day(_EPOCH + timedelta(microseconds=us))
            return Seen(opened, date.fromisoformat(through))
    return None


def record_year(
    log: HostLog,
    workspace: str,
    trial: str,
    *,
    through: date,
    list_revision: str,
    document: str,
    actor: tuple[str, str],
) -> None:
    """Keep what a try's opened prices came to by one session for one version of its list, named
    by its document, once every one of them was read."""
    with log.unit() as con:
        define_in(log, con, "event_type", YEAR_SHOWN, _SHOWN_TEXT, _SHOWN_SPEC, workspace=workspace)
        shown = {"through": through.isoformat(), "list_revision": list_revision}
        shown |= {"document": document}
        log.record(YEAR_SHOWN, ("trial", trial), shown, workspace=workspace, actor=actor)
    log.flush()


def year_shown(log: HostLog, trial: str, through: date, list_revision: str) -> str | None:
    """The document of what a try's opened prices came to by a session for that version of its
    list, or None while no run through them has ended there."""
    found = log.read(_SHOWN, (YEAR_SHOWN, trial, through.isoformat(), list_revision))
    return str(found[0][0]) if found else None


def newest_try(log: HostLog, workspace: str, file: str, *, ended: bool = False) -> str | None:
    """The newest try of these bytes in a workspace, open or ended, or the newest that has `ended`;
    None where there is none."""
    found = log.read(_NEWEST, (METHOD, file, workspace, ended))
    return str(found[0][0]) if found else None


class StrategySource(NamedTuple):
    """The identity and entry time of a strategy's try for predecessor resolution."""

    trial: str
    file: str
    entered_us: int
    state: str


def strategy_sources(log: HostLog, workspace: str) -> list[StrategySource]:
    """Read a workspace's sources before the caller examines any workspace files."""
    rows = log.read(_STRATEGY_SOURCES, (METHOD, workspace, CHANCE_OF["strategy"][0]))
    return [StrategySource(*row) for row in rows]


class StrategyEntry(NamedTuple):
    """What one try retains for an earlier-outcome summary without its scorecard file."""

    trial: str
    label: str
    change: str
    state: str
    chance: float
    lead: float | None
    error: float | None
    sessions: int | None


@contextmanager
def strategy_entries(
    con: sqlite3.Connection,
    workspace: str,
    universe: str | None = None,
    *,
    before_trial: str | None = None,
    trials: Sequence[str] | None = None,
) -> Iterator[Iterator[StrategyEntry]]:
    """Stream workspace entries by newest registration, including goal and loose tries."""
    selected = None if trials is None else json.dumps(trials)
    args = (
        LEAD,
        LEAD_ERROR,
        SESSIONS,
        METHOD,
        CHANCE_OF["strategy"][0],
        SCORECARDS["strategy"].type,
        workspace,
        universe,
        universe,
        before_trial,
        before_trial,
        selected,
        selected,
    )
    with closing(con.cursor()) as cursor:
        cursor.row_factory = lambda _cursor, row: StrategyEntry(*row)
        cursor.execute(_STRATEGY_ENTRIES, args)
        yield iter(cursor)


def prior_source(con: sqlite3.Connection, workspace: str, trial: str) -> tuple[str, int] | None:
    """Read the recorded predecessor's ID and registration time in the workspace."""
    row = con.execute(_PRIOR_SOURCE, (trial, workspace)).fetchone()
    return None if row is None else (str(row[0]), int(row[1]))


def judged_before(log: HostLog, workspace: str, file: str) -> bool:
    """Whether a try of these bytes has had its verdict in a workspace."""
    return bool(log.read(_ENDED, (METHOD, file, workspace)))


def first_entered(log: HostLog, file: str) -> datetime:
    """The moment these bytes were first entered in any workspace of this log: the first at which it
    is proved that they were as they are."""
    ((at,),) = log.read(_WRITTEN, (METHOD, file))
    return _EPOCH + timedelta(microseconds=at)


class JudgedTry(NamedTuple):
    """A try whose file ran over its span."""

    trial: str
    goal: str | None
    """The research it was entered for."""
    ended_us: int
    scorecard: str
    """Its document, by its content's digest."""
    files_from_backup: int | None = None


def judged(log: HostLog, workspace: str, kind: str) -> list[JudgedTry]:
    """Every try of a kind of file that ran over its span in a workspace, the last entered
    first."""
    return [JudgedTry(*row) for row in log.read(_JUDGED, (SCORECARDS[kind].type, workspace))]


class EarlierFile(NamedTuple):
    """A strategy file's try as another file is set against it."""

    trial: str
    file: str
    universe: str
    label: str | None
    scorecard: str | None
    """Its document, by its content's digest; None until it has its verdict."""


def judged_earlier(log: HostLog, trial: str) -> list[EarlierFile]:
    """The strategy files whose verdict was kept by now in the workspace of `trial`, on its list
    (`others_on_its_list`)."""
    kept = SCORECARDS["strategy"].type
    return others_on_its_list(
        trial, [EarlierFile(*row) for row in log.read(_JUDGED_FILES, (kept, trial))]
    )


def others_on_its_list(trial: str, tries: Sequence[EarlierFile]) -> list[EarlierFile]:
    """Of a workspace's `tries`, in the order they ended, every other file judged on the list of
    `trial`: once each, by its newest verdict, so a file is never set against its own bytes on
    the same tables."""
    (own,) = (one for one in tries if one.trial == trial)
    newest = dict[str, EarlierFile]()
    for one in tries:
        if one.scorecard and one.universe == own.universe and one.file != own.file:
            newest.pop(one.file, None)
            newest[one.file] = one
    return list(newest.values())


def try_result(con: sqlite3.Connection, trial: str) -> TryResult | None:
    """What a try came to, or None while it is open and when a person stopped it."""
    cards = SCORECARDS.values()
    named = ([card.lead for card in cards], [card.error for card in cards])
    types = json.dumps([card.type for card in cards])
    artifact = SCORECARDS["model"].type
    found = con.execute(_RESULT, (*map(json.dumps, named), artifact, trial, types)).fetchone()
    return None if found is None else TryResult(*found[:3], bool(found[3]), found[4])


def file_result(log: HostLog, trial: str) -> StandingResult | None:
    """The result of a try, or None while it is open."""
    with log.reading() as con:
        found = try_result(con, trial)
        if found is None:
            return None
        _, given, score, came_true, unscored = con.execute(_CHANCE, (trial, METHOD)).fetchone()
        then, origin = counted_in(con, trial)
        now, _ = counted_in(con)
    assert now.first_us is not None  # this try started
    files = origin if origin is not None else then.files
    chance = Chance(given, None if came_true is None else bool(came_true), score, unscored)
    return StandingResult(
        found.scorecard,
        found.lead,
        found.error,
        files,
        max(files, now.files),
        now.first_us,
        chance,
        origin,
        found.told,
    )


__all__ = [
    "BOOK_MEASURES",
    "CHANCE_SCORE",
    "DAYS_TOGETHER",
    "LEAD",
    "LEAD_ERROR",
    "NOT_RUN",
    "RANKED_DAYS",
    "RANKING",
    "RANKING_ERROR",
    "SCORECARDS",
    "SESSIONS",
    "TOO_SHORT",
    "Chance",
    "EarlierFile",
    "FileResult",
    "JudgedTry",
    "ScoresResult",
    "StandingResult",
    "StrategyEntry",
    "StrategySource",
    "TryResult",
    "file_result",
    "first_entered",
    "judged",
    "judged_earlier",
    "measures_of",
    "newest_try",
    "open_year",
    "others_on_its_list",
    "prior_source",
    "record_failure",
    "record_result",
    "record_year",
    "settled",
    "strategy_entries",
    "strategy_sources",
    "try_result",
    "year_opened",
    "year_shown",
]
