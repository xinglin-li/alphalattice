"""The tables an agent's blocks make, kept by name in a workspace.

A table is an artifact of the store: its Parquet body under blobs/, collected as any body no one
holds is, sooner where together they pass their cap (`governance.past_their_cap`). What it was made
by stands on the log under its name, whole, back to the statement or the file it began from, so a
table whose body is gone, or that came with a copied workspace, can be made again. `pin` holds a
body for good, or for a try that was judged on it, until
`governance.let_go_judged`.

A look at a return ahead is one event, by the goal it was taken in, or else the session: neither
another name for a table nor another span makes a second count of it.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

import numpy as np
from numpy.typing import NDArray

from alphalattice.capabilities.data.errors import DataError
from alphalattice.control.workspace_runtime.verified_facts import verified_file_digest
from alphalattice.foundation.data_layer import inputs, table_rows
from alphalattice.foundation.data_layer.governance import TABLE
from alphalattice.foundation.data_layer.log import HostLog, define_in, uuid7
from alphalattice.protocols.plugin_contract.readers import ModelOrigin, TableColumn

if TYPE_CHECKING:
    import pyarrow as pa

STATEMENT: Final = re.compile(r"\s*(?:--[^\n]*\n\s*)*(?:select|with|from)\b", re.IGNORECASE)
"""How a table's first step begins where it is a statement over the market's views, and neither
another table's name nor a file."""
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
    " CASE WHEN json_extract(e.attrs, '$.through') IS NOT NULL THEN e.seq END) AS market_from_seq,"
    " COALESCE(json_extract(e.attrs, '$.known_us'), e.recorded_us) AS named_us"
    " FROM event e JOIN event_text t ON t.seq = e.seq"
    " WHERE e.type = 'table.made' AND e.workspace_id = ? AND e.subject_id = ?"
    " AND (? IS NULL OR json_extract(e.attrs, '$.content') = ?)"
    " AND (? IS NULL OR json_extract(e.attrs, '$.day') = ?"
    " AND json_extract(e.attrs, '$.known_us') = ?)"
    " ORDER BY e.seq DESC LIMIT 1)"
    " SELECT artifact, through, rows, content, text, market_from_seq, named_us, EXISTS ("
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
type Read = Callable[..., Iterable[Any]]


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
    blocks: str | None = None
    """The version of the blocks that made it; None of one kept before it was written down."""
    named_us: int = 0
    """The moment the market it was made from was read at: an update's own, or when it was kept."""


def held(log: HostLog, root: Path, workspace: str, name: str) -> Made | None:
    """The newest table of a name, with its body where one is still kept."""
    return found(log.read, root, workspace, name)


def found(
    read: Read,
    root: Path,
    workspace: str,
    name: str,
    *,
    content: str | None = None,
    sealed: tuple[str, int] | None = None,
) -> Made | None:
    """The newest table of a name on the log `read` reads: of any rows, or of those that hash to
    `content`, or made for the update of a day from what was known at the moment it `sealed`."""
    day, known_us = sealed or (None, None)
    asked = (workspace, _key(name), content, content, day, day, known_us)
    newest = next(iter(read(_NEWEST, asked)), None)
    if newest is None:
        return None
    artifact, through, rows, content, text, market_from_seq, named_us, market_advanced = newest
    told = json.loads(text)
    ((state,),) = read("SELECT body_state FROM artifact WHERE artifact_id = ?", (artifact,))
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
        told.get("blocks"),
        int(named_us),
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
    blocks: str | None = None,
    sealed: tuple[str, int] | None = None,
) -> Made:
    """Keep a table's Parquet at `source` under a name, and take it from there, with the version
    of the `blocks` that made it and, where it was made for an update, its day and the moment it
    `sealed` its inputs at. Refused as `table.name_taken` where the name stands for other steps. The
    body lies in place before the log names it, so a stop between the two leaves a body no name has,
    which is collected."""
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
                **({} if sealed is None else {"day": sealed[0], "known_us": sealed[1]}),
            },
            text=json.dumps(
                {"steps": steps, "card": card, **({} if blocks is None else {"blocks": blocks})},
                sort_keys=True,
            ),
            workspace=workspace,
        )
    log.flush()
    found = held(log, root, workspace, name)
    assert found is not None
    return found


def read_rows(
    path: Path, card: Sequence[Mapping[str, Any]], *, exact: bool = True
) -> dict[str, TableColumn]:
    """A kept table's columns by name, with their card and precision."""
    import pyarrow as pa  # lazy: read only where a table is

    held = table_rows.read(path)
    found = {}
    for at, one in enumerate(card):
        column = held.column(at)
        kind = column.type
        precision = (
            kind.precision if exact and pa.types.is_decimal128(kind) and kind.scale == 0 else None
        )
        found[one["name"]] = TableColumn(
            values_of(column) if precision is None else column.to_numpy(zero_copy_only=False),
            one["known"],
            one.get("spans", 0),
            tuple(one["hides"]),
            ModelOrigin.read(one["made_by"]) if "made_by" in one else None,
            whole_precision=precision,
        )
    return found


def values_of(column: pa.ChunkedArray) -> NDArray[Any]:
    """A column as numpy holds it: numbers as they are or, with one missing or to an exact
    decimal, as floats; days as days; anything else as words, one object for each word."""
    import pyarrow as pa  # lazy: read only where a table is

    kind = column.type
    if pa.types.is_date(kind) or pa.types.is_timestamp(kind):
        return np.asarray(column.cast(pa.date32()).to_numpy(), dtype="datetime64[D]")
    if pa.types.is_boolean(kind) or pa.types.is_decimal(kind):
        return np.asarray(column.cast(pa.float64()).to_numpy(), dtype=np.float64)
    if pa.types.is_integer(kind) or pa.types.is_floating(kind):
        return np.asarray(column.to_numpy())
    words = column.cast(pa.string()).combine_chunks().dictionary_encode()
    codes = words.indices.fill_null(-1).to_numpy(zero_copy_only=False)
    return np.append(words.dictionary.to_numpy(zero_copy_only=False), None)[codes]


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


def pin(log: HostLog, workspace: str, artifact: str, *, trial: str | None = None) -> None:
    """Hold a table's body, once: for good, or for the `trial` judged on it, whose hold ends with
    `governance.let_go_judged`."""
    with log.unit():
        if trial is None and pinned(log.read, artifact):
            return
        attrs = {"pin_id": uuid7() if trial is None else trial}
        log.record("artifact.pinned", ("artifact", artifact), attrs, workspace=workspace)


def pinned(read: Read, artifact: str) -> bool:
    """Whether a table's body is held for good, whatever tries hold it too."""
    held_by = (
        "SELECT 1 FROM live_ref WHERE artifact_id = ? AND root_kind = 'pin'"
        " AND root_id NOT IN (SELECT trial_id FROM trial)"
    )
    return any(True for _ in read(held_by, (artifact,)))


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
    ((count,),) = read(_LOOKS, (workspace, by, before_us, before_us))
    return int(count)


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
    "found",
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
