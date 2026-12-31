"""The factor values in the lake: each value once on the machine, and what a workspace chose.

A catalog part has one wide table of value rows (`store.feature_table`), a row named by the digest
of the source rows it was worked out from (`value_digests`), so two workspaces whose rows were
the same share it. What a workspace reads is a choice kept beside the values (`CHOICES`): for a
part, a listing and a session, the digest its newest build chose. A build writes both, and the
event that records it, in one commit of the lake (`publish`).

What a build read is its receipts (`RECEIPTS`): one body, kept by its content before the commit
names it and held from the commit on, so a body whose build never committed is let go as any that
nobody holds. Values may go and be worked out again; receipts stay, since a past day is worked out
from them (`builds`, `receipts`).

A choice counts once its build's event stands in the log. The writer appends that event before it
commits anything more, so at most the lake's newest admission lacks its own (`unrecorded`): a
process that reads while no Host has repaired it is given what stood before that build.
"""

from __future__ import annotations

import json
from collections.abc import Collection, Iterable, Iterator, Mapping, Sequence
from datetime import date
from itertools import pairwise
from pathlib import Path
from typing import Any, Final, NamedTuple

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc

import alphalattice.foundation.data_layer.arrays as arrays
from alphalattice.foundation.data_layer.array_uses import BUILD_RECEIPTS
from alphalattice.foundation.data_layer.chain import canonical
from alphalattice.foundation.data_layer.log import HostLog, define_in, envelope
from alphalattice.foundation.data_layer.root import owed_events
from alphalattice.foundation.data_layer.store import (
    CHANGES,
    CHOICES,
    FROZEN,
    Published,
    StorePort,
    feature_table,
)
from alphalattice.kernel import storage

ROW: Final = (
    "input_digest",
    "listing_id",
    "session_date",
    "row_hash",
    "cutoff_set_hash",
    "receipt",
)
"""What a value row carries beside its factors: its name, its key, the hash of its own values, its
cutoffs' name, and the body of receipts of the build that wrote it, which `publish` names."""


class PartRows(NamedTuple):
    """One catalog part's rows of a build: `ROW` without its receipt, then a DOUBLE a factor."""

    part: str
    rows: pa.Table


RECEIPTS: Final = pa.schema(
    [
        ("part", pa.string()),
        ("listing_id", pa.string()),
        ("first_session", pa.date32()),
        ("last_session", pa.date32()),
        ("receipt_hash", pa.string()),
        ("raw_input_hash", pa.string()),
        ("action_set_hash", pa.string()),
        ("market_reference_revision", pa.string()),
        ("idempotency_key", pa.string()),
        ("coverage", pa.string()),
        ("factor_ids", pa.list_(pa.string())),
        (
            "cutoffs",
            pa.list_(
                pa.struct([("cutoff_set_hash", pa.string()), ("input_cutoffs_json", pa.string())])
            ),
        ),
        (
            "ineligible",
            pa.list_(
                pa.struct(
                    [
                        ("factor_id", pa.string()),
                        ("reason", pa.string()),
                        ("first_session", pa.date32()),
                        ("last_session", pa.date32()),
                    ]
                )
            ),
        ),
    ]
)
"""A build's receipts, a row a part, listing and span of sessions: the names of what it read, the
coverage its receipt hash was made with (its source window included), the factors it worked out,
null for all of the part's, and the spans in which a factor had no value, with the reason. The
text of a cutoff set stands once in a body, with the first receipt whose rows name it. A listing
is named by the workspace's own id."""
BUILT: Final = "feature.built"
SAMPLED: Final = 50
"""The most rows of a sample: ones a build took as they stood, held to what it worked out. One
whose hash is the same is the same to the last bit and needs no look."""
WITHIN: Final = 1e-9
"""How far apart, of the larger, a stored value and one worked out again may lie: a price scaled
from another first session moves a value by 2.5e-12 at most."""
ENDED: Final = "feature.parts_ended"
_FORM: Final = {
    "work": False,
    "subject": "workspace",
    "required": ["began_us", "receipts", "catalog_parts", "first", "last", "spans"],
    "text": "none",
    "durable": False,
}


class Build(NamedTuple):
    """One build of a workspace's factor rows, as its event tells of it."""

    event_id: str
    began_us: int
    receipts: str
    """The digest of its receipts' body."""
    spans: tuple[tuple[date, date], ...]
    """The spans of sessions it wrote, each once."""


def publish(
    port: StorePort,
    workspace: str,
    parts: Sequence[PartRows],
    receipts: pa.Table,
    *,
    began_us: int,
) -> Published:
    """Write a build's rows, make them the workspace's choices and record the build, all of it or
    nothing.

    Args:
        port: The Host's store.
        workspace: The workspace the build is of; its first build that takes rows, and the first
            of each month, holds a sample of them to what it worked out (`_apart`).
        parts: Its rows by catalog part, each listing under its world id.
        receipts: What it read (`RECEIPTS`).
        began_us: When it began, in microseconds: a reader of an earlier moment finds it by this.

    Returns:
        The rows written, taken and chosen.
    """
    body = arrays.parquet_bytes(receipts.cast(RECEIPTS))
    digest = arrays.keep_packed(port.root, port.log, body, use=BUILD_RECEIPTS, workspace=None)
    attrs = says(receipts, digest, began_us=began_us)
    define_built(port.log, workspace)
    event = envelope(BUILT, ("workspace", workspace), workspace=workspace, node="store")
    held, found = {arrays.describe_packed(body).artifact_id}, []
    due, sampled, apart = _sample_due(port.log.read, workspace, began_us), None, []
    with port.admitting(whole=True):
        for part, rows in parts:
            named = rows.append_column("receipt", pa.repeat(digest, len(rows)))
            table = feature_table(part)
            found.append(port.choose(table, named, part, workspace, event["event_id"]))
            if found[-1].taken:
                # A row another workspace wrote is read by what that one's build kept.
                beside = (
                    arrays.profile(port.log.read, one)
                    for one in port.chosen_names(table, "receipt")
                )
                held |= {str(one["artifact_id"]) for one in beside if one is not None}
            if due and found[-1].taken:
                came, stands = port.taken_beside(table, SAMPLED)
                sampled = (sampled or 0) + len(came)
                apart += _apart(part, came, stands)
        total = Published(*(sum(counts) for counts in zip(*found, strict=True)))
        for one in sorted(held):
            port.owe(
                envelope("artifact.held", ("artifact", one), workspace=workspace, node="store")
            )
        told = total._asdict() | (
            {"sampled": sampled, "apart": apart} if sampled is not None else {}
        )
        port.owe(event | {"attrs": canonical(attrs | told).decode()})
    return total


def says(receipts: pa.Table, named: str, *, began_us: int) -> dict[str, Any]:
    """What a build's event says of it: when it began, its receipts by the name of their body, and
    the parts and spans of sessions it wrote."""
    ends = [
        receipts.column(name).to_numpy(zero_copy_only=False).astype("datetime64[D]")
        for name in ("first_session", "last_session")
    ]
    spans = np.unique(np.column_stack(ends), axis=0).astype(str).tolist()
    return {
        "began_us": began_us,
        "receipts": named,
        "catalog_parts": sorted(set(receipts.column("part").to_numpy(zero_copy_only=False))),
        "first": min(first for first, _ in spans),
        "last": max(last for _, last in spans),
        "spans": spans,
    }


def define_built(log: HostLog, workspace: str) -> None:
    """Make the log know the event of a build."""
    said = "A build wrote a workspace's factor rows and says what it read and what came of them."
    with log.unit() as con:
        define_in(log, con, "event_type", BUILT, said, _FORM, workspace=workspace)


def _sample_due(read: Any, workspace: str, began_us: int) -> bool:
    """Whether no build of the workspace begun this month sampled the rows it took."""
    month = "strftime('%Y-%m', {} / 1000000, 'unixepoch')".format
    sampled = read(
        "SELECT 1 FROM event WHERE type = ? AND workspace_id = ? AND attrs ->> 'sampled'"
        f" IS NOT NULL AND {month("(attrs ->> 'began_us')")} = {month('?')} LIMIT 1",
        (BUILT, workspace, began_us),
    )
    return not sampled


def _apart(part: str, came: pa.Table, stands: pa.Table) -> list[dict[str, Any]]:
    """The rows whose stored values are not those worked out now, within `WITHIN` of each other:
    one entry a row, for its first such factor, with how many there are."""
    factors = [name for name in came.column_names if name not in (*ROW, "recipe_key")]
    new, old = (
        np.column_stack([rows.column(name).to_numpy() for name in factors]).astype(np.float64)
        for rows in (came, stands)
    )
    differs = ~np.isclose(new, old, rtol=WITHIN, atol=0.0, equal_nan=True)
    apart = np.flatnonzero(differs.any(axis=1))
    first = differs[apart].argmax(axis=1)
    listings, days = (
        came.column(name).to_numpy()[apart] for name in ("listing_id", "session_date")
    )
    return [
        {
            "part": part,
            "listing": str(listing),
            "session": str(day),
            "factor_id": factors[at],
            "stored": repr(stored),
            "worked_out": repr(worked_out),
            "factors": count,
        }
        for listing, day, at, stored, worked_out, count in zip(
            listings.tolist(),
            days.astype("datetime64[D]").tolist(),
            first.tolist(),
            old[apart, first].tolist(),
            new[apart, first].tolist(),
            differs[apart].sum(axis=1).tolist(),
            strict=True,
        )
    ]


def rows_apart(read: Any, workspace: str) -> list[dict[str, Any]]:
    """What the workspace's newest sample found apart (`_apart`); empty when all its rows were
    held, or none was taken yet."""
    told = read(
        "SELECT attrs ->> 'apart' FROM event WHERE type = ? AND workspace_id = ?"
        " AND attrs ->> 'sampled' IS NOT NULL ORDER BY seq DESC LIMIT 1",
        (BUILT, workspace),
    )
    return list(json.loads(told[0][0])) if told else []


def builds(
    read: Any, workspace: str, *, first: date, last: date, by_us: int, done_us: int | None = None
) -> list[Build]:
    """The builds begun by a moment that wrote any session between two, the newest first: one
    look-up of the log, answered by `read` (`HostLog.read`). `done_us`: those alone that were also
    done by it, whose rows a research input frozen then reads (`told_after`)."""
    rows = read(
        "SELECT event_id, attrs ->> 'began_us', attrs ->> 'receipts', attrs ->> 'spans' FROM event"
        " WHERE type = ? AND workspace_id = ? AND attrs ->> 'first' <= ? AND attrs ->> 'last' >= ?"
        " AND attrs ->> 'began_us' <= ? AND (? IS NULL OR occurred_us <= ?)"
        " ORDER BY 2 DESC, seq DESC",
        (BUILT, workspace, last.isoformat(), first.isoformat(), by_us, done_us, done_us),
    )
    return [
        Build(str(event), int(began), str(body), _spans(spans))
        for event, began, body, spans in rows
    ]


def _spans(told: str) -> tuple[tuple[date, date], ...]:
    return tuple(
        (date.fromisoformat(first), date.fromisoformat(last)) for first, last in json.loads(told)
    )


def receipts(
    root: Path, read: Any, made: Iterable[Build], columns: Sequence[str] = RECEIPTS.names
) -> pa.Table:
    """The receipts of these builds in their order, `columns` of `RECEIPTS`, each with when its
    build began (`began_us`)."""
    asked = pa.schema([RECEIPTS.field(name) for name in columns])
    tables = [asked.append(pa.field("began_us", pa.int64())).empty_table()]
    for one in made:
        body = arrays.read_packed(root, read, one.receipts, packed_only=True)
        table = arrays.parquet_table(body, columns=columns)
        began = pa.repeat(pa.scalar(one.began_us, pa.int64()), len(table))
        tables.append(table.append_column("began_us", began))
    return pa.concat_tables(tables)


def cutoff_texts(root: Path, read: Any, named: pa.Table) -> pa.Table:
    """The text of each cutoff set of `named`, a row a `cutoff_set_hash` with the `receipt` of a
    build whose rows name it: a body holds every set its rows name, and most bodies the same.

    Raises:
        ValueError: A body does not hold a set its rows name.
    """
    name, found = "cutoff_set_hash", []
    while len(named):
        body = arrays.read_packed(root, read, named.column("receipt")[0].as_py(), packed_only=True)
        told = pc.list_flatten(arrays.parquet_table(body, columns=["cutoffs"]).column("cutoffs"))
        sets = pa.Table.from_struct_array(told)
        found.append(sets.filter(pc.is_in(sets.column(name), named.column(name))))
        left = named.filter(pc.invert(pc.is_in(named.column(name), sets.column(name))))
        if len(left) == len(named):
            raise ValueError("a build's receipts lack a cutoff set its rows name")
        named = left
    schema = RECEIPTS.field("cutoffs").type.value_type
    return pa.concat_tables([pa.schema(list(schema)).empty_table(), *found])


def unrecorded(lake: Any, read: Any) -> tuple[str, ...]:
    """The builds whose commit stands in the lake and whose event the log lacks, by their id."""
    newest = storage.first(
        lake.execute(
            f"SELECT commit_extra_info FROM {CHANGES} WHERE commit_message = 'admission'"
            " AND commit_extra_info IS NOT NULL ORDER BY snapshot_id DESC LIMIT 1"
        )
    )
    owed = [event["event_id"] for event in owed_events(newest[0])] if newest else []
    return tuple(
        event for event in owed if not read("SELECT 1 FROM event WHERE event_id = ?", (event,))
    )


def told_after(read: Any, cutoff_us: int) -> tuple[str, ...]:
    """The builds and ends of parts that came after a moment: with them `absent`, `standing` is
    what a workspace read then. One an earlier release made is as old as it was there."""
    rows = read(
        "SELECT event_id FROM event WHERE type IN (?, ?) AND occurred_us > ?",
        (BUILT, ENDED, cutoff_us),
    )
    return tuple(str(event) for (event,) in rows)


def frozen(read: Any, workspace: str) -> dict[str, int]:
    """The moment of each research input a workspace holds, by its binding."""
    return {
        str(binding): int(at)
        for whose, binding, at in read(FROZEN, ())
        if whose == workspace and at is not None
    }


def end_parts(
    port: StorePort, workspace: str, kept: Collection[str], *, listings: Sequence[str] | None = None
) -> int:
    """End what a workspace reads of the parts its catalog holds no more; the choices ended."""
    said = "A workspace's catalog holds some factors no more: it reads no row of theirs."
    form = _FORM | {"required": ["kept"]}
    with port.log.unit() as con:
        define_in(port.log, con, "event_type", ENDED, said, form, workspace=workspace)
    event = envelope(ENDED, ("workspace", workspace), workspace=workspace, node="store")
    with port.admitting(whole=True):
        ended = port.end_choices(workspace, sorted(kept), event["event_id"], listings=listings)
        port.owe(event | {"attrs": canonical({"kept": sorted(kept)}).decode()})
    return ended


def standing(
    part: str,
    columns: Sequence[str],
    absent: Collection[str] = (),
    *,
    within: tuple[date, date] | None = None,
    looks: Sequence[Collection[str]] | None = None,
    chosen_by: Collection[str] | None = None,
) -> str:
    """The query of one catalog part's rows a workspace reads: each listing and session once, with
    `columns` of its value row. Its two parameters are the workspace and the part.

    `absent` names the builds that do not count (`unrecorded`, `told_after`): what one of them
    chose is not read, and what it replaced still is. `within` bounds the sessions in both tables,
    so neither is read past them. With `looks`, each the builds that did not count at another
    moment, the rows read then come too, each once, and `replaced_by` says which build ended one.
    `chosen_by` keeps the rows of those builds alone, so the values of no other are read.
    """
    counted = " OR ".join(map(_counted, (absent, *(looks or ()))))
    values = "".join(f', v."{name}"' for name in columns)
    join = (
        f" JOIN lake.derived.{feature_table(part)} v ON v.recipe_key = c.recipe_key"
        " AND v.listing_id = c.listing_id AND v.session_date = c.session_date"
        " AND v.input_digest = c.input_digest"
    )
    ended, bounds = "", ""
    if looks is not None:
        ended = f", CASE WHEN c.replaced_by NOT IN ({_named(absent) if absent else "''"})"
        ended += " THEN c.replaced_by END AS replaced_by"
    if within is not None:
        spanned = "session_date BETWEEN DATE '{}' AND DATE '{}'".format(*within)
        bounds = f" AND c.{spanned}" + (f" AND v.{spanned}" if columns else "")
    if chosen_by is not None:
        bounds += f" AND c.build IN ({_named(chosen_by)})"
    return (
        f"SELECT c.listing_id, c.session_date, c.input_digest, c.build{ended}{values}"
        f" FROM lake.derived.{CHOICES} c{join if columns else ''}"
        " WHERE c.workspace_id = ? AND c.recipe_key = ?"
        f" AND ({counted}){bounds}"
    )


def by_file(lake: Any, queries: Mapping[str, str], *, by_month: bool) -> pa.Table:
    """The rows of some builds as a backup files them (`carried_values`), read at once: each
    part's own, by the part, from its query (`standing`). `file` is a row's build, with the month
    of its session after it where `by_month`."""
    file = "build || strftime(session_date, '.%Y%m')" if by_month else "build"
    whole = " UNION ALL BY NAME ".join(
        f"SELECT {file} AS file, '{part}' AS part,"
        f" * REPLACE (listing_id::VARCHAR AS listing_id) FROM ({query})"
        for part, query in queries.items()
    )
    ordered = f"FROM ({whole}) ORDER BY file, part, session_date, listing_id"
    found: pa.Table = lake.sql(ordered).to_arrow_table()
    return found


READ_ROWS: Final = 65_536
"""The rows a reader of `in_runs` holds beside those of the run it is reading."""


def in_runs(batches: Iterable[pa.RecordBatch], column: str) -> Iterator[tuple[str, pa.Table]]:
    """The rows of each value of a column, from a stream that is in its order."""
    held: list[pa.RecordBatch] = []
    of = ""
    for batch in batches:
        names = batch.column(column).to_numpy(zero_copy_only=False)
        starts = [0, *(np.flatnonzero(names[1:] != names[:-1]) + 1).tolist(), len(names)]
        for first, last in pairwise(starts):
            if held and names[first] != of:
                yield of, pa.Table.from_batches(held)
                held = []
            of = str(names[first])
            held.append(batch.slice(first, last - first))
    if held:
        yield of, pa.Table.from_batches(held)


def _counted(absent: Collection[str]) -> str:
    """Whether a choice is read where these builds do not count."""
    named = _named(absent)
    return (
        f"coalesce(c.replaced_by IN ({named}), c.replaced_by IS NULL)"
        f" AND NOT coalesce(c.build IN ({named}), false)"
    )


def _named(builds: Collection[str]) -> str:
    return ", ".join(f"'{build}'" for build in builds) or "NULL"


__all__ = [
    "BUILT",
    "ENDED",
    "READ_ROWS",
    "RECEIPTS",
    "ROW",
    "Build",
    "PartRows",
    "builds",
    "by_file",
    "cutoff_texts",
    "define_built",
    "end_parts",
    "frozen",
    "in_runs",
    "publish",
    "receipts",
    "rows_apart",
    "says",
    "standing",
    "told_after",
    "unrecorded",
]
