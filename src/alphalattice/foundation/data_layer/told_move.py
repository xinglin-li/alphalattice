"""An earlier release's tables of a workspace that are events of the log now, moved together.

A family says, in SQL over its old tables, which events their rows come to and in what order, what
each row says, and what the events say of the same. The old tables are read whole and worked on
outside every store.

After an old backup is restored beside a newer data root the log knows some of it already. Of each
subject the steps are compared in their order: what the store tells beyond the log's is told, what
the log has beyond the store's stands, and where the two part the store is refused by name. An
event's id is worked out from its row, so two data roots that took one store in tell the same.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import AbstractContextManager
from datetime import UTC, datetime, timedelta
from functools import partial
from typing import Any, Final, NamedTuple

import pyarrow as pa
import pyarrow.compute as pc

from alphalattice.foundation.data_layer import store_move
from alphalattice.foundation.data_layer.chain import id_of_row
from alphalattice.foundation.data_layer.list_updates import Forms, tell
from alphalattice.foundation.data_layer.store_move import Digest, MovedFamily, Moving
from alphalattice.kernel import storage

Tables = dict[str, pa.Table]
Subject = tuple[str, str]
"""What an event is about: its kind and its name."""


class Step(NamedTuple):
    """One event of a subject, as the log has it or a store tells it."""

    type: str
    occurred_us: int
    attrs: dict[str, Any]
    text: str | None


class Told(NamedTuple):
    """Tables whose rows become events."""

    name: str
    """The family's name; what it lays down stands under it."""
    columns: Mapping[str, str]
    """Each old table with its columns. A store may lack a table, or a column an earlier release
    did not have yet."""
    forms: Forms
    """The events' types."""
    told: str
    """The rows as events, in the order the log is to have them."""
    was: str
    """What each old row says, as `part, said`."""
    now: str
    """What the events laid down, `laid`, say of the same."""
    beside: Callable[[Moving, Tables], Tables] = lambda _moving, _tables: {}
    """What else those statements read, by name."""
    says: Callable[[Step], Step] = lambda step: step
    """What of a step the log's has to say too."""
    stood: Callable[[Step, Sequence[Step]], bool] = lambda _step, _held: False
    """Whether a step says only where its subject stood when the store was last written, and not
    how it ended, and says nothing the steps the log has of it do not: the log may have gone on
    from there."""
    named: Callable[[Step], str] = lambda _step: ""
    """What a step is known by beside its kind and its day, for a refusal."""
    follows: Callable[[Step], str | None] = lambda _step: None
    """The subject, of the same kind, that a step comes after by its own word."""

    def family(self) -> MovedFamily:
        """The tables as a family of the move."""
        return MovedFamily(
            self.name,
            tuple(self.columns),
            partial(_carry, self),
            partial(_proof, self),
            partial(_take, self),
            on_log=True,
        )


def said(part: str, source: str, *values: str) -> str:
    """One part of what rows say: its name and the values as one text."""
    each = ", ".join(f"({value})::VARCHAR" for value in values)
    return f"SELECT '{part}' AS part, to_json([{each}])::VARCHAR AS said FROM {source}"


_TYPES: Final = (
    dict.fromkeys(("at", "until"), "TIMESTAMP")
    | dict.fromkeys(("session", "start", "through"), "DATE")
    | dict.fromkeys(("count", "sequence", "workers"), "BIGINT")
)
"""The SQL type of an old column by the ending of its name; any other is text."""


def _picked(table: str, names: list[str], standing: frozenset[str]) -> str:
    """The rows of one table a store may lack, or lack a column of."""
    stands = [f"{table}.{name}" in standing for name in names]
    each = (
        f"{name if there else 'NULL'}::{_TYPES.get(name.rpartition('_')[2], 'VARCHAR')} AS {name}"
        for name, there in zip(names, stands, strict=True)
    )
    source = f"FROM main.{table}" if any(stands) else "WHERE false"
    return f"SELECT '{table}' AS of_table, {', '.join(each)} {source}"


def old_rows(
    store: Callable[[], AbstractContextManager[Any]], columns: Mapping[str, str]
) -> pa.Table:
    """The rows of these tables in a store, read at once; `of_table` says whose each is."""
    with store() as connection:
        (held,) = storage.first(
            connection.execute(
                "SELECT list(table_name || '.' || column_name) FROM duckdb_columns()"
                " WHERE database_name = current_database() AND schema_name = 'main'"
                " AND table_name IN (SELECT unnest(?::VARCHAR[]))",
                [list(columns)],
            )
        )
        standing = frozenset(held or ())
        rows = (_picked(table, names.split(), standing) for table, names in columns.items())
        return connection.sql(" UNION ALL BY NAME ".join(rows)).to_arrow_table()


def apart(rows: pa.Table, columns: Mapping[str, str]) -> Tables:
    """Each table's own rows and columns."""
    whose = rows["of_table"]
    return {
        table: rows.filter(pc.equal(whose, table)).select(names.split())
        for table, names in columns.items()
    }


def _old(told: Told, moving: Moving) -> Tables:
    """The old tables of the workspace's store and of that of the companies asked about, together,
    with what the family's statements read beside them. One neither has is empty."""
    rows = old_rows(moving.source, told.columns)
    if moving.asked is not None:
        rows = pa.concat_tables([rows, old_rows(moving.asked, told.columns)])
    tables = apart(rows, told.columns)
    return tables | told.beside(moving, tables)


def _carry(told: Told, moving: Moving) -> None:
    """Lay down each row as its events, numbered in their order."""
    with store_move.beside(**_old(told, moving)) as session:
        laid = session.sql(told.told).to_arrow_table()
    moving.keep(told.name, laid.append_column("place", pa.array(range(len(laid)), pa.int64())))


def _proof(told: Told, moving: Moving) -> Iterator[tuple[Digest, Digest]]:
    """What the old rows say, and what their events do."""
    with store_move.beside(**_old(told, moving), laid=moving.kept(told.name)) as both:
        yield store_move.digest(both, told.was), store_move.digest(both, told.now)


def _take(told: Told, moving: Moving) -> None:
    """Tell the log in one unit what it lacks of each subject's steps."""
    log, workspace = moving.port().log, moving.workspace_id
    kinds = {name: str(form["subject"]) for name, (_words, form) in told.forms.items()}
    laid = moving.kept(told.name).select(["type", "subject", "occurred_us", "attrs", "text"])
    if laid["occurred_us"].null_count:
        first = pc.index(pc.is_null(laid["occurred_us"]), True).as_py()
        row = f"{laid['type'][first]} {laid['subject'][first]}"
        raise ValueError(f"the workspace's store gives {row} no hour")
    rows: list[tuple[Subject, Step]] = []
    steps: dict[Subject, list[Step]] = {}
    for type_, subject, at, attrs, text in zip(
        *(column.to_numpy(zero_copy_only=False) for column in laid.columns), strict=True
    ):
        rows.append(((kinds[type_], subject), _step(type_, at, attrs, text)))
        steps.setdefault(rows[-1][0], []).append(rows[-1][1])
    named = {(one[0], before) for one, step in rows if (before := told.follows(step)) is not None}
    with log.unit() as connection:
        held: dict[Subject, list[Step]] = {}
        asked = json.dumps(sorted(steps.keys() | named))
        for kind, subject, type_, at, attrs, text in log.read(_HELD, (asked, workspace)):
            held.setdefault((kind, subject), []).append(_step(type_, at, attrs, text))
        begins = {one: _begins(told, one, held.get(one, []), steps[one]) for one in steps}
        stands, passed, numbers = set(held), Counter[Subject](), Counter[tuple[Subject, str]]()
        for one, step in rows:
            passed[one] += 1
            numbers[one, step.type] += 1
            if passed[one] <= begins[one]:
                continue
            if (before := told.follows(step)) is not None and (one[0], before) not in stands:
                raise ValueError(
                    f"{step.type} {one[1]} comes after {before}, which neither the workspace's"
                    " store nor the log holds"
                )
            stands.add(one)
            tell(
                *(log, connection, told.forms, workspace, step.type, one[1], step.attrs),
                occurred_us=step.occurred_us,
                text=step.text,
                row=id_of_row(workspace, step.type, one[1], numbers[one, step.type]),
            )


def _step(type_: str, at: int, attrs: str, text: str | None) -> Step:
    """A step as it is compared and told: an attribute that is null says nothing."""
    given = {name: value for name, value in json.loads(attrs).items() if value is not None}
    return Step(type_, int(at), given, text)


def _begins(told: Told, one: Subject, held: Sequence[Step], laid: Sequence[Step]) -> int:
    """How many of a subject's steps in the store the log has or has gone past.

    Raises:
        ValueError: The two part, neither being how the other began.
    """
    pairs = enumerate(zip(held, laid, strict=False))
    alike = min(len(held), len(laid))
    at = next((n for n, (a, b) in pairs if told.says(a) != told.says(b)), alike)
    if at == len(held):
        return at
    there = held[at]
    if all(told.stood(step, held) for step in laid[at:]) and (
        at == len(laid) or not told.stood(there, held) or there.occurred_us > laid[-1].occurred_us
    ):
        return len(laid)
    words = [f"{step.type} of {_day(step)}{told.named(step)}" for step in (there, laid[at])]
    there, here = told.says(there), told.says(laid[at])
    other = "" if there.type != here.type else f" with another {', '.join(_other(there, here))}"
    raise ValueError(
        f"{one[0]} {one[1]} parts at step {at + 1}: the log has {words[0]} and the workspace's"
        f" store {words[1]}{other}"
    )


def _day(step: Step) -> str:
    """The day of a step; an older store kept an answer none but its question's."""
    at = datetime.fromtimestamp(0, UTC) + timedelta(microseconds=step.occurred_us)
    return at.date().isoformat()


def _other(there: Step, here: Step) -> Iterator[str]:
    """What two steps of one kind say otherwise, by name."""
    names = sorted(there.attrs.keys() | here.attrs.keys())
    yield from (name for name in names if there.attrs.get(name) != here.attrs.get(name))
    yield from (
        name for name in ("occurred_us", "text") if getattr(there, name) != getattr(here, name)
    )


_HELD: Final = (
    "SELECT e.subject_kind, e.subject_id, e.type, e.occurred_us, e.attrs, t.text"
    " FROM json_each(?) s CROSS JOIN event e ON e.subject_kind = json_extract(s.value, '$[0]')"
    " AND e.subject_id = json_extract(s.value, '$[1]') LEFT JOIN event_text t USING (seq)"
    " WHERE +e.workspace_id = ? ORDER BY e.seq"
)
"""Every step the log has of these subjects, oldest first."""

__all__ = ["Step", "Told", "apart", "old_rows", "said"]
