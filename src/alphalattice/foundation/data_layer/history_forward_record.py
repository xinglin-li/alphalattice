"""The forward record's events: a day's research book, its review and its outcome, and the range a
return was said to end in. Each is recorded in the log when it becomes known, so the log's own
knowledge time tells a forward day from a backfilled one (`reading.forward_record`). A book is a
prediction of its workspace; its review and its outcome name it. Nothing here re-dates a day: a book
published again is a new prediction, read as a correction of the first, never in its place."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from datetime import date
from typing import Any, Final

from alphalattice.foundation.data_layer.log import HostLog, define_in, uuid7

BOOK: Final = "research_book"
"""A forward-record prediction's `target.kind`."""
RANGE: Final = "return_range"
"""The `target.kind` of a range a return was said to end in. Whether it held is worked out from the
prices when it is read, so it has no outcome here."""
REVIEWED: Final = "review.published"
"""The event a published review of a day's book records, its subject that book's prediction."""
NET_RETURN: Final = "net_simple_return"
"""The metric a book's outcome is scored under: its net simple return at `SCORED_COST_BPS`."""
SCORED_COST_BPS: Final = 5
"""The per-side cost lane the score carries; the outcome's attributes hold every lane."""

_DEFINITIONS: Final = {
    REVIEWED: (
        "A review of a day's research book was published; its subject is the book.",
        {
            "work": False,
            "subject": "prediction",
            "required": ["publication"],
            "text": "none",
            "durable": False,
        },
    ),
    NET_RETURN: (
        "A research book's realized net simple return over its holding, after its modelled costs.",
        {"unit": "ratio", "direction": "higher", "params": {"cost_bps_per_side": SCORED_COST_BPS}},
    ),
}
_BOOK_OF = (
    "SELECT prediction_id, outcome_seq FROM prediction WHERE workspace_id = ?"
    " AND json_extract(target, '$.kind') = 'research_book' AND json_extract(target, ?) = ?"
    " ORDER BY registered_seq LIMIT 1"
)
_OF_ONE = (
    " FROM prediction WHERE workspace_id = ? AND json_extract(target, '$.kind') = 'return_range'"
    " AND json_extract(target, '$.of') = ?"
)
_RANGE_OF = (
    f"SELECT target, confidence{_OF_ONE} AND json_extract(target, '$.said') = ?"
    " AND json_extract(target, '$.sessions') = ? ORDER BY registered_seq LIMIT 1"
)
_RANGES = f"SELECT target, confidence{_OF_ONE} ORDER BY registered_seq DESC"
_REVIEW_OF = (
    "SELECT 1 FROM event WHERE type = 'review.published' AND subject_kind = 'prediction'"
    " AND subject_id = ? AND json_extract(attrs, '$.publication') = ?"
)


def record_book(
    log: HostLog,
    workspace: str,
    *,
    publication: str,
    proposal: str,
    chain: str,
    formation_session: date,
    entry_open_us: int,
    holding_end_open_us: int,
) -> None:
    """Register a published book of `workspace` once, as known now.

    `publication` is the name its review gives it, `proposal` the hash its outcome settles,
    `chain` the decision checkpoint its days share. Its horizon is its holding end's open."""
    target = {
        "kind": BOOK,
        "chain": chain,
        "publication": publication,
        "proposal": proposal,
        "formation_session": formation_session.isoformat(),
        "entry_open_us": entry_open_us,
    }
    with log.unit() as con:
        if con.execute(_BOOK_OF, (workspace, "$.publication", publication)).fetchone():
            return
        log.record(
            "prediction.registered",
            ("prediction", uuid7()),
            {"target": target, "horizon_us": holding_end_open_us, "confidence": 1.0},
            text=f"The research book {publication} for {formation_session.isoformat()}.",
            workspace=workspace,
        )


def reviewed_publications(log: HostLog, workspace: str, reviews: list[str]) -> dict[str, str]:
    """The intact forward book identities recorded beside the named reviews."""
    rows = log.read(
        "SELECT json_extract(e.attrs, '$.publication'), json_extract(p.target, '$.publication')"
        " FROM event e JOIN prediction p ON p.prediction_id = e.subject_id"
        " WHERE e.workspace_id = ? AND p.workspace_id = e.workspace_id"
        " AND e.type = 'review.published' AND e.subject_kind = 'prediction'"
        " AND json_extract(e.attrs, '$.publication') IN (SELECT value FROM json_each(?))",
        (workspace, json.dumps(reviews)),
    )
    return {str(review): str(publication) for review, publication in rows}


def record_range(
    log: HostLog,
    workspace: str,
    *,
    of: str,
    name: str,
    said: date,
    settles: date,
    sessions: int,
    low: float,
    high: float,
    chance: float,
    method: str,
    horizon_us: int,
    before_open: Callable[[], bool],
) -> dict[str, Any] | None:
    """The range one thing's return was said to end in, once a thing, said day and span: the first
    of the three, registered here unless it stands. `of` is its listing, which a new symbol leaves
    as it is, or a Sector's name; `name` is what it went by that day. Once the market has opened
    (`before_open`) only a range that stands is given, else None, and it is asked again when the
    log's write unit is held, since the bell may ring while another writer holds it."""
    target = {
        "kind": RANGE,
        "of": of,
        "name": name,
        "said": said.isoformat(),
        "settles": settles.isoformat(),
        "sessions": sessions,
        "low": low,
        "high": high,
        "method": method,
    }
    key = (workspace, of, target["said"], sessions)
    if not before_open():  # a question of the trading day takes no write unit
        found = log.read(_RANGE_OF, key)
        return _range_row(*found[0]) if found else None
    with log.unit() as con:
        found = con.execute(_RANGE_OF, key).fetchone()
        if found is not None:
            return _range_row(*found)
        if not before_open():
            return None
        log.record(
            "prediction.registered",
            ("prediction", uuid7()),
            {"target": target, "horizon_us": horizon_us, "confidence": chance},
            text=f"The return of {name} from {said} to {settles}: {low:+.2%} to {high:+.2%}.",
            workspace=workspace,
        )
        return target | {"chance": chance}


def ranges(log: HostLog, workspace: str, of: str) -> list[dict[str, Any]]:
    """Every range said of one thing in the workspace, the newest first, with its chance."""
    return [_range_row(*row) for row in log.read(_RANGES, (workspace, of))]


def _range_row(target: str, chance: float) -> dict[str, Any]:
    return dict(json.loads(target), chance=chance)


def record_review(log: HostLog, workspace: str, *, publication: str, review: str) -> None:
    """Record a published review of the book `publication` names once, as known now; another
    review of the same book is a new event too. Nothing for a book the log never registered: one
    published before its record began."""
    with log.unit() as con:
        book = con.execute(_BOOK_OF, (workspace, "$.publication", publication)).fetchone()
        if book is None or con.execute(_REVIEW_OF, (book[0], review)).fetchone():
            return
        define_in(log, con, "event_type", REVIEWED, *_DEFINITIONS[REVIEWED], workspace=workspace)
        log.record(REVIEWED, ("prediction", book[0]), {"publication": review}, workspace=workspace)


def record_outcome(
    log: HostLog,
    workspace: str,
    *,
    proposal: str,
    entry_session: date,
    holding_end_session: date,
    gross_return: float,
    net_returns: Mapping[int, float],
) -> None:
    """Record the settled outcome of the book `proposal` names, once, and score it; nothing for a
    book the log never registered. `net_returns` maps each per-side cost lane in basis points to
    its net simple return."""
    with log.unit() as con:
        book = con.execute(_BOOK_OF, (workspace, "$.proposal", proposal)).fetchone()
        if book is None or book[1] is not None:
            return
        define_in(log, con, "metric", NET_RETURN, *_DEFINITIONS[NET_RETURN], workspace=workspace)
        subject = ("prediction", book[0])
        log.record(
            "outcome.observed",
            subject,
            {
                "entry_session": entry_session.isoformat(),
                "holding_end_session": holding_end_session.isoformat(),
                "gross_return": gross_return,
                "net_returns": {str(bps): value for bps, value in sorted(net_returns.items())},
            },
            workspace=workspace,
        )
        log.record(
            "prediction.scored",
            subject,
            {"score": net_returns[SCORED_COST_BPS], "metric": NET_RETURN, "metric_version": 1},
            workspace=workspace,
        )
