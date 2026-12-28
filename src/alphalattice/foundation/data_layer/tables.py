"""The tables an agent's blocks make, kept by name in a workspace.

A table is an artifact of the store: its Parquet body under blobs/, collected as any body no one
holds is, sooner where together they pass their cap (`governance.past_their_cap`). What it was made
by stands on the log under its name, whole, back to the statement or the file it began from, so a
table whose body is gone, or that came with a copied workspace, can be made again. `pin` holds a
body for good.

A look at a return ahead is one event, by the goal it was taken in, or else the session: neither
another name for a table nor another span makes a second count of it.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

from alphalattice.capabilities.data.errors import DataError
from alphalattice.control.workspace_runtime.verified_facts import verified_file_digest
from alphalattice.foundation.data_layer import inputs
from alphalattice.foundation.data_layer.governance import TABLE
from alphalattice.foundation.data_layer.log import HostLog, define_in, uuid7

MADE: Final = "table.made"
LOOKED: Final = "outcome.looked"
PAIR_LOOKED: Final = "pair.looked"
_DEFINITIONS: Final = {
    MADE: (
        "A table was made in a workspace, by the steps its text holds.",
        {
            "work": False,
            "subject": "table",
            "required": ["name", "artifact", "content", "through", "rows"],
            "text": "required",
            "durable": False,
        },
    ),
    LOOKED: (
        "A block was asked what came after: one look at returns ahead.",
        {
            "work": False,
            "subject": None,
            "required": ["by", "spans"],
            "text": "none",
            "durable": False,
        },
    ),
    PAIR_LOOKED: (
        "A goal or session asked about the gap between two names.",
        {
            "work": False,
            "subject": None,
            "required": ["by", "first", "second"],
            "text": "none",
            "durable": False,
        },
    ),
}
_NEWEST: Final = (
    "WITH newest AS ("
    " SELECT json_extract(e.attrs, '$.artifact') AS artifact,"
    " json_extract(e.attrs, '$.through') AS through, json_extract(e.attrs, '$.rows') AS rows,"
    " json_extract(e.attrs, '$.content') AS content, t.text,"
    " COALESCE(json_extract(e.attrs, '$.market_from_seq'),"
    " CASE WHEN json_extract(e.attrs, '$.through') IS NOT NULL THEN e.seq END) AS market_from_seq"
    " FROM event e JOIN event_text t ON t.seq = e.seq"
    " WHERE e.type = 'table.made' AND e.workspace_id = ? AND e.subject_id = ?"
    " ORDER BY e.seq DESC LIMIT 1)"
    " SELECT artifact, through, rows, content, text, market_from_seq, EXISTS ("
    " SELECT 1 FROM event market WHERE market.seq > newest.market_from_seq"
    " AND market.type = 'admission' AND market.phase = 'completed'"
    " AND json_extract(market.attrs, '$.dataset') IN ('market', 'asked-names')) FROM newest"
)
_LOOKS: Final = (
    "SELECT count(*) FROM event WHERE type = 'outcome.looked' AND workspace_id = ?"
    " AND json_extract(attrs, '$.by') = ? AND (? IS NULL OR recorded_us < ?)"
)
_PAIR_LOOKS: Final = (
    "SELECT count(DISTINCT json_array(json_extract(attrs, '$.first'),"
    " json_extract(attrs, '$.second'))), coalesce(max(json_extract(attrs, '$.first') = ?"
    " AND json_extract(attrs, '$.second') = ?), 0)"
    " FROM event WHERE type = 'pair.looked' AND workspace_id = ?"
    " AND json_extract(attrs, '$.by') = ?"
)
type Read = Callable[..., list[Any]]


@dataclass(frozen=True, slots=True)
class Made:
    """A table as its workspace's log holds it."""

    name: str
    artifact: str
    through: str | None
    """The newest day a price was held of when it was made."""
    rows: int
    steps: Mapping[str, Any]
    """What makes it again: where it is from, whole, and every step since."""
    card: Sequence[Mapping[str, Any]]
    """Each of its columns, with when it was known and what misleads in it."""
    content: str | None
    """What its rows hash to: the same rows, the same hash, however its file holds them. None of
    one kept before it was written down."""
    body: Path | None
    """Where its Parquet lies; None once it is gone."""
    market_advanced: bool = False
    """Whether a market observation was admitted after these rows were first saved."""
    market_from_seq: int | None = None
    """The earliest save of any market rows reused in this table."""


def held(log: HostLog, root: Path, workspace: str, name: str) -> Made | None:
    """The newest table of a name, with its body where one is still kept."""
    found = log.read(_NEWEST, (workspace, _key(name)))
    if not found:
        return None
    artifact, through, rows, content, text, market_from_seq, market_advanced = found[0]
    told = json.loads(text)
    ((state,),) = log.read("SELECT body_state FROM artifact WHERE artifact_id = ?", (artifact,))
    body = root / "blobs" / artifact
    lies = body if state == "present" and body.is_file() else None
    return Made(
        name,
        artifact,
        through,
        int(rows),
        told["steps"],
        told["card"],
        content,
        lies,
        market_advanced,
        None if market_from_seq is None else int(market_from_seq),
    )


def keep(
    log: HostLog,
    root: Path,
    workspace: str,
    name: str,
    *,
    source: Path,
    steps: Mapping[str, Any],
    card: Sequence[Mapping[str, Any]],
    content: str,
    rows: int,
    through: str | None,
    market_from_seq: int | None = None,
) -> Made:
    """Keep a table's Parquet at `source` under a name, and take it from there. Refused as
    `table.name_taken` where the name stands for other steps. The body lies in place before the log
    names it, so a stop between the two leaves a body no name has, which is collected."""
    require_name(log, root, workspace, name, steps)
    digest = verified_file_digest(source)
    inputs.keep_file(root, log, TABLE, source, digest)
    source.unlink()  # the kept body may be this very file under another name
    with log.unit() as con:
        require_name(log, root, workspace, name, steps)
        define_in(log, con, "event_type", MADE, *_DEFINITIONS[MADE], workspace=workspace)
        artifact = inputs.kept_file(log.read, TABLE, digest)
        log.record(
            MADE,
            ("table", _key(name)),
            {
                "name": name,
                "artifact": artifact,
                "content": content,
                "through": through,
                "rows": rows,
                **({} if market_from_seq is None else {"market_from_seq": market_from_seq}),
            },
            text=json.dumps({"steps": steps, "card": card}, sort_keys=True),
            workspace=workspace,
        )
    log.flush()
    found = held(log, root, workspace, name)
    assert found is not None
    return found


def require_name(
    log: HostLog, root: Path, workspace: str, name: str, steps: Mapping[str, Any]
) -> None:
    """Refuse a name that stands for a table made by other steps."""
    stands = held(log, root, workspace, name)
    if stands is not None and _whole(stands.steps) != _whole(steps):
        raise DataError(f"{name} stands for a table made by other steps", code="table.name_taken")


def names(log: HostLog, workspace: str) -> list[str]:
    """The names a workspace's tables go by, the newest first."""
    rows = log.read(
        "SELECT json_extract(attrs, '$.name') FROM event WHERE type = 'table.made' AND"
        " workspace_id = ? GROUP BY subject_id ORDER BY max(seq) DESC LIMIT 20",
        (workspace,),
    )
    return [str(name) for (name,) in rows]


def pin(log: HostLog, workspace: str, artifact: str) -> None:
    """Hold a table's body for good, once."""
    with log.unit():
        if not pinned(log.read, artifact):
            log.record(
                "artifact.pinned", ("artifact", artifact), {"pin_id": uuid7()}, workspace=workspace
            )


def pinned(read: Read, artifact: str) -> bool:
    """Whether a table's body is held for good."""
    held_by = "SELECT 1 FROM live_ref WHERE artifact_id = ? AND root_kind = 'pin'"
    return bool(read(held_by, (artifact,)))


def look(log: HostLog, workspace: str, by: str, spans: int) -> int:
    """Count one look at returns `spans` sessions ahead, taken in the goal or the session `by`,
    before what it shows is known; how many there are now, this one among them."""
    with log.unit() as con:
        define_in(log, con, "event_type", LOOKED, *_DEFINITIONS[LOOKED], workspace=workspace)
        log.record(LOOKED, attrs={"by": by, "spans": spans}, workspace=workspace)
        return looks(log.read, workspace, by)


def looks(read: Read, workspace: str, by: str, *, before_us: int | None = None) -> int:
    """How many looks at a return ahead were taken in a goal or a session, all of them or those
    before a moment."""
    return int(read(_LOOKS, (workspace, by, before_us, before_us))[0][0])


def pair_look(log: HostLog, workspace: str, by: str, pair: tuple[str, str]) -> int:
    """Count distinct pairs over a goal or session, independent of the names' order."""
    first, second = sorted(name.casefold() for name in pair)
    with log.unit() as con:
        ((count, seen),) = log.read(_PAIR_LOOKS, (first, second, workspace, by))
        if seen:
            return int(count)
        define_in(
            log, con, "event_type", PAIR_LOOKED, *_DEFINITIONS[PAIR_LOOKED], workspace=workspace
        )
        log.record(
            PAIR_LOOKED, attrs={"by": by, "first": first, "second": second}, workspace=workspace
        )
        return int(count) + 1


def _key(name: str) -> str:
    return name.casefold()


def _whole(steps: Mapping[str, Any]) -> str:
    return json.dumps(steps, sort_keys=True)


__all__ = [
    "Made",
    "held",
    "keep",
    "look",
    "looks",
    "names",
    "pair_look",
    "pin",
    "pinned",
    "require_name",
]
