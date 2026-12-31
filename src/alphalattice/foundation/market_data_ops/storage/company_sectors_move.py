"""The earlier releases' tables of sectors, brought to the lake's `company_sector` and the log.

What a source had said is carried whole, in the order it was said, by the one query that reads a
store before it is brought over. What each list had in use becomes an event of the log, as a
refresh tells it now; so do the answers that waited and the refreshes that were put off.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any, Final

import pyarrow as pa

from alphalattice.control.workspace_runtime.database import table_columns
from alphalattice.foundation.data_layer import store_move
from alphalattice.foundation.data_layer.store_move import Moving
from alphalattice.kernel import storage

from . import company_sectors, sector_readings, world_reads
from .listing_ids import world_listing

_RECEIPT, _PROGRESS, _WAITING = (
    "sector_reference_receipt",
    "sector_reference_progress",
    "sector_reference_staging",
)
TOLD_TABLES: Final = (_RECEIPT, _PROGRESS, _WAITING)
TABLES: Final = (*company_sectors.OLD, *TOLD_TABLES)
_TOLD: Final = "sector-readings"
"""What the move's folder calls the events it will tell."""
_EVENTS: Final = pa.schema(
    [
        ("place", pa.int64()),
        ("type", pa.string()),
        ("subject", pa.string()),
        ("attrs", pa.string()),
        ("text", pa.string()),
        ("occurred_us", pa.int64()),
    ]
)
_ANSWER: Final = ("sector", "sector_key", "source_symbol", "payload_hash", "evidence_hash")


def _rows(connection: Any, query: str) -> list[dict[str, Any]]:
    return company_sectors.told(connection.sql(query).fetchnumpy())


def _answers(store: Any) -> list[dict[str, Any]] | None:
    """Every answer an earlier release's store holds, a company's in the order said; None where it
    was brought over."""
    old = company_sectors.held_before(store)
    if old is None:
        return None
    answers = _rows(store, f"{old} ORDER BY listing_id, scheme, place")
    for one in answers:
        one["valid_from"] = one["valid_from"] or company_sectors.ALWAYS
    return answers


def carry(moving: Moving) -> None:
    """Lay down each answer as the lake keeps it."""
    with moving.source() as store:
        answers = _answers(store) or ()
    rows = [
        {
            "scheme_id": one["scheme"],
            "listing_id": world_listing(one["listing_id"]),
            "valid_from": one["valid_from"],
            "observed_at": sector_readings.moment(one["told_us"]),
            "kind": one["kind"],
            **{name: one[name] for name in _ANSWER},
        }
        for one in answers
    ]
    moving.keep(company_sectors.TABLE, pa.Table.from_pylist(rows, schema=company_sectors.SCHEMA))


def carry_told(moving: Moving) -> None:
    """Lay down each event as the log will tell it."""
    with moving.source() as store:
        answers = _answers(store)
        events = [] if answers is None else _events(store, answers)
    moving.keep(_TOLD, pa.Table.from_pylist(events, schema=_EVENTS))


def _events(store: Any, answers: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """What a list took, what waited and what was put off, in the order it was."""
    said = {(one["listing_id"], one["scheme"]): one for one in answers}  # the last of each
    in_use: dict[str, dict[str, sector_readings.Named]] = {}
    for one in _rows(
        store,
        "SELECT listing_id, provider, sector_revision, epoch_us(retrieved_at) AS given_us"
        f" FROM {company_sectors.OLD[0]} ORDER BY listing_id, provider",
    ):
        last = said[one["listing_id"], one["provider"]]
        in_use.setdefault(one["sector_revision"], {})[one["listing_id"]] = sector_readings.Named(
            one["provider"], last["valid_from"], last["told_us"], one["given_us"]
        )
    events = [
        _taken(one["manifest_revision"], one, in_use.pop(one["sector_revision"], {}))
        for one in _old(store, _RECEIPT, "observed_at", "receipt_hash")
    ]
    unnamed = {"receipt_hash": None, "at_us": 0}
    events += [_taken(of, {**unnamed, "sector_revision": of}, one) for of, one in in_use.items()]
    waiting: dict[str, list[dict[str, Any]]] = {}
    names = (*sector_readings.Taken._fields[:6], "listing_id")
    for one in _old(store, _WAITING, "retrieved_at", "listing_id"):
        kept = {name: one[name] for name in names} | {"retrieved_at": one["at_us"]}
        waiting.setdefault(one["manifest_revision"], []).append(kept)
    for manifest, kept_ones in waiting.items():
        last_us = max(one["retrieved_at"] for one in kept_ones)
        attrs = {"listings": len(kept_ones)}
        events.append(_event(sector_readings.WAITING, manifest, attrs, last_us, kept_ones))
    for one in _old(store, _PROGRESS, "updated_at", "manifest_revision"):
        if one["status"] != "COMPLETED":
            retry = one["retry_after_at"]
            why = {
                "status": one["status"],
                "failure_code": one.get("failure_code"),
                "retry_us": None if retry is None else sector_readings.us(retry),
            }
            manifest = one["manifest_revision"]
            events.append(_event(sector_readings.DEFERRED, manifest, why, one["at_us"]))
    events.sort(key=lambda one: one["occurred_us"])
    return [{"place": place, **one} for place, one in enumerate(events)]


def _old(store: Any, table: str, moment: str, order: str) -> list[dict[str, Any]]:
    """An old table's rows by their time; none where the store has no such table."""
    if not table_columns(store, table):
        return []
    return _rows(
        store, f"SELECT *, epoch_us({moment}) AS at_us FROM {table} ORDER BY at_us, {order}"
    )


def _taken(
    manifest: str, one: dict[str, Any], answers: dict[str, sector_readings.Named]
) -> dict[str, Any]:
    moments = (moment for of in answers.values() for moment in (of.told_us, of.given_us))
    read_us = max((one["at_us"], *moments))
    attrs = {
        "sector_revision": one["sector_revision"],
        "receipt_hash": one["receipt_hash"],
        "read_us": read_us,
        "listings": one.get("listing_count", len(answers)),
    }
    text = sector_readings.written(answers) if answers else None
    return _event(sector_readings.TAKEN, manifest, attrs, one["at_us"] or read_us) | {"text": text}


def _event(
    kind: str, subject: str, attrs: dict[str, Any], occurred_us: int, said: object = None
) -> dict[str, Any]:
    return {
        "type": kind,
        "subject": subject,
        "attrs": sector_readings.as_text(attrs),
        "text": None if said is None else sector_readings.as_text(said),
        "occurred_us": occurred_us,
    }


_STANDS: Final = (
    "sector_key, payload_hash, evidence_hash",
    "SELECT listing_id, id, provider, provider_symbol, sector_name, sector_revision,"
    " epoch_us(retrieved_at), {0} FROM current",
    "WITH named AS (SELECT attrs ->> 'sector_revision' AS revision, unnest(map_entries("
    "from_json(text, '\"MAP(VARCHAR, VARCHAR[])\"'))) AS one FROM event WHERE type = '{1}'),"
    " taken AS (SELECT revision, one.key AS listing_id, one.value[1] AS scheme_id,"
    " CAST(one.value[2] AS DATE) AS valid_from, CAST(one.value[3] AS BIGINT) AS told_us,"
    " CAST(one.value[4] AS BIGINT) AS given_us FROM named)"
    " SELECT t.listing_id, a.listing_id, a.scheme_id, a.source_symbol, a.sector, t.revision,"
    " t.given_us, {0} FROM taken t JOIN names n ON n.listing_id = t.listing_id"
    " JOIN answer a ON a.listing_id = n.id AND a.scheme_id = t.scheme_id"
    " AND a.valid_from = t.valid_from AND epoch_us(a.observed_at) = t.told_us",
)
"""What stands of each company in the store, and in what was laid down: the fields both name
alike, and the two queries. An event's companies are read as one map: joined to it, each would hold
the whole text, which for a list of 5,000 is more than a session may take."""


_WAITS: Final = {
    _RECEIPT: (
        "SELECT manifest_revision, sector_revision, receipt_hash, epoch_us(observed_at),"
        " listing_count FROM {}",
        "SELECT subject, attrs ->> 'sector_revision', attrs ->> 'receipt_hash', occurred_us,"
        " CAST(attrs ->> 'listings' AS INTEGER)"
        f" FROM event WHERE type = '{sector_readings.TAKEN}'"
        " AND attrs ->> 'receipt_hash' IS NOT NULL",
    ),
    _WAITING: (
        "SELECT manifest_revision, listing_id, provider, provider_symbol, sector_name, sector_key,"
        " payload_hash, evidence_hash, epoch_us(retrieved_at) FROM {}",
        "SELECT subject, one ->> 'listing_id', one ->> 'provider', one ->> 'provider_symbol',"
        " one ->> 'sector_name', one ->> 'sector_key', one ->> 'payload_hash',"
        " one ->> 'evidence_hash', CAST(one ->> 'retrieved_at' AS BIGINT) FROM (SELECT subject,"
        " unnest(from_json(text, '[\"JSON\"]')) AS one FROM event"
        f" WHERE type = '{sector_readings.WAITING}')",
    ),
    _PROGRESS: (
        "SELECT manifest_revision, status, {1}, epoch_us(retry_after_at), epoch_us(updated_at)"
        " FROM {0} WHERE status <> 'COMPLETED'",
        "SELECT subject, attrs ->> 'status', attrs ->> 'failure_code',"
        " CAST(attrs ->> 'retry_us' AS BIGINT), occurred_us"
        f" FROM event WHERE type = '{sector_readings.DEFERRED}'",
    ),
}
"""What each told table says, and what the events do: the sets a list took, by their receipts, the
answers it has not used yet, and the refreshes that were put off, each with when it is due."""


def _held(store: Any, table: str) -> store_move.Digest:
    """What an old table says; nothing where the store has none."""
    columns = {name for name, _ in table_columns(store, table)}
    why = "failure_code" if "failure_code" in columns else "NULL::VARCHAR"
    rows = _WAITS[table][0].format(table, why) if columns else "SELECT 1 WHERE false"
    return store_move.digest(store, rows)


def proof(moving: Moving) -> Iterator[tuple[store_move.Digest, store_move.Digest]]:
    """Every change ever said, in the store and in what was laid down."""
    changes = company_sectors.OLD[1]
    with moving.source() as store:
        if company_sectors.held_before(store) is None:
            return
        revision = _with_ids(store, changes)
    with store_move.beside(revision=revision, answer=moving.kept(company_sectors.TABLE)) as both:
        yield (
            store_move.digest(
                both,
                "SELECT id, provider, epoch_us(retrieved_at), next_payload_hash FROM revision",
            ),
            store_move.digest(
                both,
                "SELECT listing_id, scheme_id, epoch_us(observed_at), payload_hash FROM answer"
                " WHERE (listing_id, scheme_id, epoch_us(observed_at)) IN"
                " (SELECT (id, provider, epoch_us(retrieved_at)) FROM revision)",
            ),
        )


def proof_told(moving: Moving) -> Iterator[tuple[store_move.Digest, store_move.Digest]]:
    """What each company's sector stands as in its list, in the store and by the event that names
    its answer; then what each list took, was answered and has not used, and put off."""
    with moving.source() as store:
        if company_sectors.held_before(store) is None:
            return
        held = [_held(store, table) for table in _WAITS]
        current = _with_ids(store, company_sectors.OLD[0])
    with store_move.beside(
        current=current,
        names=current.select(["listing_id", "id"]).group_by(["listing_id", "id"]).aggregate([]),
        answer=moving.kept(company_sectors.TABLE),
        event=moving.kept(_TOLD),
    ) as both:
        said, old, new = _STANDS
        yield (
            store_move.digest(both, old.format(said)),
            store_move.digest(both, new.format(said, sector_readings.TAKEN)),
        )
        for old_rows, (_, told) in zip(held, _WAITS.values(), strict=True):
            yield old_rows, store_move.digest(both, told)


def _with_ids(store: Any, table: str) -> pa.Table:
    """An old table with the lake's id of each listing."""
    rows = store.sql(f"FROM {table}").to_arrow_table()
    ids = map(world_listing, rows["listing_id"].to_numpy(zero_copy_only=False))
    return rows.append_column("id", pa.array(ids, pa.string()))


def take(moving: Moving) -> None:
    """Admit the answers to the lake. One it holds from another workspace, or from an earlier
    release that wrote after the move, is one row and stays."""
    rows = moving.kept(company_sectors.TABLE)
    if rows.num_rows:
        done = company_sectors.admit(moving.port(), moving.workspace_id, rows)
        if done.dropped:
            raise ValueError(f"market_data.sector_not_kept: {done.dropped}")


def tell(moving: Moving) -> None:
    """Tell the log the events, once the lake has the answers they name."""
    rows, events = moving.kept(company_sectors.TABLE), moving.kept(_TOLD)
    columns = (events[name].to_numpy(zero_copy_only=False).tolist() for name in _EVENTS.names)
    told = [dict(zip(_EVENTS.names, one, strict=True)) for one in zip(*columns, strict=True)]
    takes = [one for one in told if one["type"] == sector_readings.TAKEN and one["text"]]
    if listings := sorted({one for event in takes for one in json.loads(event["text"])}):
        with world_reads.session() as cursor:
            assert cursor is not None  # the lake has just taken the answers
            held, params = company_sectors.of_lake(listings)
            others = cursor.sql(held, params=params).to_arrow_table()
        names = pa.table({"listing": listings, "id": [world_listing(one) for one in listings]})
        _keep(rows, others, names, takes)
        told += _joined(moving, rows, others, names, [one for one in told if one["text"]])
    sector_readings.bring(moving.workspace_id, told)


def _keep(rows: pa.Table, others: pa.Table, names: pa.Table, takes: list[dict[str, Any]]) -> None:
    """Name each answer with its details where the lake has it without them (`Named.kept`)."""
    with store_move.beside(own=rows, others=others, names=names) as both:
        answers = both.execute(
            "SELECT n.listing, epoch_us(o.observed_at) AS told_us, o.sector_key, o.source_symbol,"
            " o.evidence_hash FROM own o JOIN names n ON n.id = o.listing_id JOIN others h"
            " ON h.listing_id = n.listing AND h.scheme = o.scheme_id"
            " AND h.valid_from = o.valid_from AND h.told_us = epoch_us(o.observed_at)"
            " WHERE h.evidence_hash IS NULL AND o.evidence_hash IS NOT NULL"
        ).fetchnumpy()
    columns = (answers[name].tolist() for name in answers)
    kept = {(listing, told_us): said for listing, told_us, *said in zip(*columns, strict=True)}
    for event in takes if kept else ():
        text = json.loads(event["text"])
        for listing, named in text.items():
            named += kept.get((listing, named[2]), ())
        event["text"] = sector_readings.as_text(text)


def _joined(
    moving: Moving,
    rows: pa.Table,
    others: pa.Table,
    names: pa.Table,
    told: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """The one event that names each company whose earlier days another workspace of this computer
    had been told more of by then; none where no past day reads another sector than it did."""
    own = (
        "SELECT n.listing AS listing_id, o.scheme_id AS scheme, o.valid_from,"
        " epoch_us(o.observed_at) AS told_us, o.sector, o.kind, 0 AS place"
        " FROM own o JOIN names n ON n.id = o.listing_id"
    )
    every = (
        f"{own} UNION SELECT listing_id, scheme, valid_from, told_us, sector, kind, 0 FROM others"
    )
    with store_move.beside(own=rows, others=others, names=names) as both:
        told_at = both.execute(f"SELECT DISTINCT told_us FROM ({every}) ORDER BY told_us")
        moments = told_at.fetchnumpy()["told_us"].tolist()
        was = company_sectors.read_at(both, own, [], moments)
        now = company_sectors.read_at(both, every, [], moments)
    spans: dict[str, list[list[int]]] = {}
    for us, until in zip(moments, (*moments[1:], moving.port().log.clock()), strict=True):
        for listing in _differs(was[us], now[us]):
            held_spans = spans.setdefault(listing, [])
            if held_spans and held_spans[-1][1] == us:
                held_spans[-1][1] = until
            else:
                held_spans.append([us, until])
    if not spans:
        return []
    attrs = {"listings": len(spans), "days": _days(moving, spans)}
    last_us = max(event["occurred_us"] for event in told)
    joined = _event(sector_readings.JOINED, moving.workspace_id, attrs, last_us, spans)
    return [{"place": len(told), **joined}]


def _differs(was: company_sectors.SectorsAt, now: company_sectors.SectorsAt) -> set[str]:
    """The companies read otherwise; one nothing had been said of to this workspace was no part of
    its days."""

    def of(one: company_sectors.SectorsAt) -> dict[str, tuple[object, ...]]:
        found: dict[str, tuple[object, ...]] = {name: (is_,) for name, is_ in one.current.items()}
        for change in one.changes:
            found[change.listing_id] = (*found.get(change.listing_id, ()), change)
        return found

    before, after = of(was), of(now)
    return {name for name, said in before.items() if after.get(name) != said}


def _days(moving: Moving, spans: dict[str, list[list[int]]]) -> int:
    """How many sessions closed while some company read otherwise."""
    every = [span for held in spans.values() for span in held]
    with storage.cursor(moving.port().lake) as cursor:
        found = cursor.execute(
            "SELECT count(DISTINCT s.session_date) FROM lake.world.session s JOIN"
            " (SELECT unnest(?::BIGINT[]) AS since, unnest(?::BIGINT[]) AS until) p"
            " ON epoch_us(s.close_utc) >= p.since AND epoch_us(s.close_utc) < p.until",
            [[since for since, _ in every], [until for _, until in every]],
        )
        return int(storage.first(found)[0])


def moved_family() -> store_move.MovedFamily:
    """The family of what the sources said of a workspace's companies."""
    return store_move.MovedFamily("company-sectors", company_sectors.OLD, carry, proof, take)


def told_family() -> store_move.MovedFamily:
    """The family of which of it each list took, and what waits, which the log tells."""
    return store_move.MovedFamily(
        "list-sectors", TOLD_TABLES, carry_told, proof_told, tell, on_log=True
    )


__all__ = ["TABLES", "moved_family", "told_family"]
