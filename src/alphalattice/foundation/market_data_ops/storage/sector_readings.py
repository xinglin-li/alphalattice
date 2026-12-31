"""Which sectors a workspace's stock list took into use, told by events of the machine's log.

The lake's `company_sector` says what a source answered (`company_sectors`). A list takes a whole
set of answers at once, under one revision its Panels are bound to; the event names each answer by
its listing, the session it holds from and the moment it was said, so what stands for a list is
read from its newest event and never moves when another workspace learns more. What was answered
and is not in use yet, and a refresh that was put off, are events too. A store of an earlier
release that was not brought over, or an input frozen from one, answers from its own table.
"""

from __future__ import annotations

import json
from collections.abc import Collection, Iterable, Mapping, Sequence
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, Final, NamedTuple

from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.domain_contracts.bounded_memo import BoundedMemo
from alphalattice.control.workspace_runtime.database import table_columns
from alphalattice.foundation.data_layer import history

from . import company_sectors, world_reads
from .world import LATEST, _log_rows

TAKEN: Final = "sector.taken"
WAITING: Final = "sector.answered"
DEFERRED: Final = "sector.deferred"
JOINED: Final = "sector.joined"
_FORMS: Final[Mapping[str, tuple[str, dict[str, object]]]] = {
    TAKEN: (
        "A stock list took a set of sectors into use; its text names each answer.",
        {
            "subject": "sector_reference",
            "required": ["sector_revision", "receipt_hash", "listings", "read_us"],
            "text": "optional",
            "durable": True,
        },
    ),
    WAITING: (
        "Sectors were answered for a stock list and wait to be used; its text holds them, and one"
        " with none says that none waits any more.",
        {"subject": "sector_reference", "required": ["listings"], "text": "optional"},
    ),
    DEFERRED: (
        "A refresh of a stock list's sectors was put off or stopped, and why.",
        {"subject": "sector_reference", "required": ["status"], "text": "none"},
    ),
    JOINED: (
        "A workspace was brought to a data root that had been told of some sectors earlier than"
        " it: its text names each company, and from when to when its past days now know more.",
        {
            "subject": "workspace",
            "required": ["listings", "days"],
            "text": "required",
            "durable": True,
        },
    ),
}


class Named(NamedTuple):
    """How a list names an answer it took: as `company_sectors.answers` reads it, and when its
    source gave it, in microseconds."""

    source: str
    valid_from: date
    told_us: int
    given_us: int
    kept: tuple[str | None, str, str] | None = None
    """Its short name, symbol and evidence, where the catalog has the answer without them: an
    earlier release forgot them of an answer it replaced, and an older backup still has them."""


class Taken(NamedTuple):
    """The answer a list has in use for one company."""

    provider: str
    provider_symbol: str
    sector_name: str
    sector_key: str | None
    payload_hash: str
    evidence_hash: str
    sector_revision: str
    retrieved_at: datetime
    """When its source gave it."""
    read_us: int
    """The moment the list's sectors are read at: when it took them."""
    named: Named

    def observation(self, listing_id: str) -> dict[str, Any]:
        """The answer as a refresh carries it."""
        names = ("provider", "provider_symbol", "sector_name", "sector_key")
        kept = {name: getattr(self, name) for name in (*names, "payload_hash", "evidence_hash")}
        return {"listing_id": listing_id, **kept}


class Take(NamedTuple):
    """One set of sectors a list took into use."""

    manifest_revision: str
    read_us: int
    """The moment the list's sectors are read at: when it took them."""
    answers: dict[str, Taken]
    """By listing; empty where an earlier release took them and did not keep which."""


def us(at: datetime) -> int:
    """A moment in microseconds; one with no zone is UTC."""
    return int(world_reads.cutoff(at))


def moment(at_us: int) -> datetime:
    """Microseconds as a moment in UTC."""
    return company_sectors.UNDATED + timedelta(microseconds=at_us)


def _record(
    database: Path,
    kind: str,
    manifest_revision: str,
    attrs: Mapping[str, Any],
    text: str | None,
    occurred_us: int | None = None,
) -> None:
    """Tell one event of the workspace whose store is `database`."""
    (said, form), whose = _FORMS[kind], world_reads.workspace(database)
    if whose is not None:
        history.define("event_type", kind, said, form)
    subject, more = ("sector_reference", manifest_revision), {"occurred_us": occurred_us}
    if whose is None or (
        history.record(kind, subject, attrs, text=text, workspace=whose, **more) is None
    ):
        raise DataError(
            "a list's sectors are taken only while the Host's log is open and knows its workspace",
            code=company_sectors.UNAVAILABLE,
        )


def take(
    database: Path,
    manifest_revision: str,
    attrs: Mapping[str, Any],
    answers: Mapping[str, Named],
    occurred_us: int | None = None,
) -> None:
    """Tell that a list took these answers, by listing."""
    kept = {**attrs, "listings": len(answers)}
    _record(database, TAKEN, manifest_revision, kept, written(answers), occurred_us)


def bring(workspace_id: str, told: Iterable[Mapping[str, Any]]) -> None:
    """Tell what an earlier release's store holds, each event once and at its own time."""
    for one in told:
        subject = ("workspace" if one["type"] == JOINED else "sector_reference", one["subject"])
        history.define("event_type", one["type"], *_FORMS[one["type"]])
        history.record_new(
            "SELECT 1 FROM event WHERE type = ? AND subject_id = ? AND occurred_us = ?"
            " AND workspace_id = ?",
            (one["type"], one["subject"], one["occurred_us"], workspace_id),
            one["type"],
            subject,
            json.loads(one["attrs"]),
            text=one["text"],
            occurred_us=one["occurred_us"],
            workspace=workspace_id,
        )


def written(answers: Mapping[str, Named]) -> str:
    """The answers a list took, as its event holds them."""
    return as_text(
        {
            one: (of.source, of.valid_from.isoformat(), of.told_us, of.given_us, *(of.kept or ()))
            for one, of in answers.items()
        }
    )


def as_text(said: object) -> str:
    """What an event's text says, one form for equal things."""
    return json.dumps(said, sort_keys=True, separators=(",", ":"))


def taken(database: Path, listings: Collection[str]) -> dict[str, Taken]:
    """The answer in use of each listing in the workspace whose store is `database`, by its newest
    event that names the listing; one no list took is absent."""
    if not listings:
        return {}
    database = world_reads.placed(database)
    if history.store() is None:
        return _taken(database, listings)
    told = "SELECT max(seq) FROM event WHERE type = ? AND workspace_id = ?"
    ((newest,),) = _log_rows(told, (TAKEN, world_reads.workspace(database)))
    until = world_reads.moment(database)  # two inputs may share one body and not one moment
    key = (*world_reads.written(database), until, newest, frozenset(listings))
    if (kept := _IN_USE.get(key)) is None:
        kept = _IN_USE[key] = _taken(database, listings)
    return dict(kept)


_IN_USE: BoundedMemo[tuple[object, ...], dict[str, Taken]] = BoundedMemo(
    capacity=8, cache_id="market_data_ops.sectors_in_use"
)
"""The answers in use last asked for, by the companies and all that can change one."""


def _taken(database: Path, listings: Collection[str]) -> dict[str, Taken]:
    with company_sectors.storage_of(database) as own:
        if own is not None and company_sectors.answers_itself(database, own) is not None:
            return _of_old(own, "listing_id IN (SELECT unnest(?::VARCHAR[]))", list(listings))
    rows = _log_rows(
        "SELECT one.key, one.value, json_extract(e.attrs, '$.sector_revision'),"
        " json_extract(e.attrs, '$.read_us'), max(e.seq)"
        " FROM event e JOIN event_text x USING (seq), json_each(x.text) one"
        " WHERE e.type = ? AND e.workspace_id = ? AND e.occurred_us <= ?"
        " AND one.key IN (SELECT value FROM json_each(?)) GROUP BY one.key",
        (*_whose(database), json.dumps(sorted(listings))),
    )
    return _answers(
        database,
        {str(one): (_named(json.loads(value)), str(of), int(at)) for one, value, of, at, _ in rows},
    )


def revisions(database: Path) -> list[str]:
    """Every set of sectors the workspace took, newest first; those that stand in a store that was
    not brought over."""
    with company_sectors.storage_of(database) as own:
        if own is not None and company_sectors.answers_itself(database, own) is not None:
            held = own.execute(
                f"SELECT DISTINCT sector_revision AS one FROM {company_sectors.OLD[0]} ORDER BY 1"
            )
            return [str(one) for one in held.fetchnumpy()["one"].tolist()]
    rows = _log_rows(
        "SELECT json_extract(attrs, '$.sector_revision') AS revision, max(seq) FROM event"
        " WHERE type = ? AND workspace_id = ? AND occurred_us <= ? GROUP BY revision"
        " ORDER BY 2 DESC",
        _whose(database),
    )
    return [str(revision) for revision, _ in rows]


def take_of(database: Path, sector_revision: str) -> Take | None:
    """The newest time a list took one set of sectors; None where none did."""
    database = world_reads.placed(database)
    with company_sectors.storage_of(database) as own:
        if own is not None and company_sectors.answers_itself(database, own) is not None:
            return _take_of_old(own, sector_revision)
    rows = _log_rows(
        "SELECT e.subject_id, json_extract(e.attrs, '$.read_us'), x.text"
        " FROM event e LEFT JOIN event_text x USING (seq) WHERE e.type = ? AND e.workspace_id = ?"
        " AND e.occurred_us <= ? AND json_extract(e.attrs, '$.sector_revision') = ?"
        " ORDER BY e.seq DESC LIMIT 1",
        (*_whose(database), sector_revision),
    )
    if not rows:
        return None
    ((manifest, at, text),) = rows
    named = {
        listing: (_named(said), sector_revision, int(at))
        for listing, said in json.loads(text or "{}").items()
    }
    return Take(str(manifest), int(at), _answers(database, named))


def _whose(database: Path) -> tuple[str, str | None, int]:
    """What an event of a take is found by: its type, its workspace, and by when it was told."""
    if (of := world_reads.frozen(database)) is not None:
        return TAKEN, of.workspace, of.moment_us
    return TAKEN, world_reads.workspace(database), LATEST


def _answers(database: Path, held: Mapping[str, tuple[Named, str, int]]) -> dict[str, Taken]:
    """What the source said, of each answer named with its revision and the moment it is read at."""
    said = company_sectors.answers(database, {one: of[0] for one, of in held.items()})
    found = {}
    for one, (named, revision, read_us) in sorted(held.items()):
        of = said[one]
        details = named.kept or (of["sector_key"], of["source_symbol"], of["evidence_hash"])
        sector_key, symbol, evidence = details
        found[one] = Taken(
            *(named.source, symbol, of["sector"], sector_key, of["payload_hash"], evidence),
            *(revision, moment(named.given_us), read_us, named),
        )
    return found


def _named(said: Sequence[Any]) -> Named:
    source, session, told_us, given_us, *kept = said
    return Named(source, date.fromisoformat(session), told_us, given_us, tuple(kept) or None)


def _take_of_old(store: Any, sector_revision: str) -> Take | None:
    """The same of a store that was not brought over, which keeps of a revision what still stands
    under it, and not when it was taken. One with no receipts does not say which list it was."""
    answers = _of_old(store, "sector_revision = ?", sector_revision)
    receipts = "sector_reference_receipt"
    lists = (
        store.execute(
            f"SELECT manifest_revision FROM {receipts} WHERE sector_revision = ?", [sector_revision]
        ).fetchnumpy()["manifest_revision"]
        if table_columns(store, receipts)
        else ()
    )
    if not answers and not len(lists):
        return None
    return Take(str(next(iter(lists), "")), LATEST, answers)


def _of_old(store: Any, which: str, asked: object) -> dict[str, Taken]:
    """What stands in a store that was not brought over, which no list takes again."""
    rows = store.execute(
        "SELECT listing_id, provider, provider_symbol, sector_name, sector_key, payload_hash,"
        f" evidence_hash, sector_revision, retrieved_at FROM {company_sectors.OLD[0]}"
        f" WHERE {which} ORDER BY listing_id",
        [asked],
    ).fetchnumpy()
    found = {}
    for listing, *said, retrieved in zip(*(rows[name].tolist() for name in rows), strict=True):
        given = retrieved.replace(tzinfo=UTC)
        named = Named(said[0], company_sectors.ALWAYS, us(given), us(given))
        found[str(listing)] = Taken(*(*said, given, LATEST, named))
    return found


def wait(database: Path, manifest_revision: str, observations: Sequence[Mapping[str, Any]]) -> None:
    """Keep answers that are not in use yet, each with when it was given; none says that no answer
    of this list waits any more."""
    kept = [{**one, "retrieved_at": us(one["retrieved_at"])} for one in observations]
    text = as_text(kept) if kept else None
    _record(database, WAITING, manifest_revision, {"listings": len(kept)}, text)


def waiting(database: Path, manifest_revision: str | None = None) -> dict[str, dict[str, Any]]:
    """The answers that wait, of one list or of every list of the workspace, the newest of each
    listing: those given since its list last said that none waits, and not taken since."""
    rows = _log_rows(
        "SELECT e.type, e.subject_id, x.text FROM event e LEFT JOIN event_text x USING (seq)"
        " WHERE e.type IN (?, ?) AND e.workspace_id = ? AND e.occurred_us <= ?"
        " ORDER BY +e.seq",
        (WAITING, *_whose(database)),
    )
    by_list: dict[str, dict[str, dict[str, Any]]] = {}
    for kind, of, text in rows:
        if kind == TAKEN:
            for held in by_list.values():
                for listing in json.loads(text or "{}"):
                    held.pop(listing, None)
        elif text is None:
            by_list.pop(of, None)
        else:
            held = by_list.setdefault(of, {})
            for one in json.loads(text):
                before = held.get(one["listing_id"])
                if before is None or one["retrieved_at"] >= before["retrieved_at"]:
                    held[one["listing_id"]] = one
    chosen = by_list.values() if manifest_revision is None else [by_list.get(manifest_revision, {})]
    newest: dict[str, dict[str, Any]] = {}
    for held in chosen:
        for listing, one in held.items():
            if listing not in newest or one["retrieved_at"] > newest[listing]["retrieved_at"]:
                newest[listing] = one
    return {
        listing: {**one, "retrieved_at": moment(one["retrieved_at"])}
        for listing, one in sorted(newest.items())
    }


def defer(
    database: Path, manifest_revision: str, why: Mapping[str, object], occurred_us: int
) -> None:
    """Tell that a refresh was put off or stopped: its status, and why."""
    _record(database, DEFERRED, manifest_revision, why, None, occurred_us)


def progress(database: Path, manifest_revision: str) -> dict[str, Any] | None:
    """How the newest refresh of a list stands: put off or stopped, with why, or `COMPLETED` once
    its answers were taken; None where none was asked."""
    rows = _log_rows(
        "SELECT type, attrs, occurred_us FROM event WHERE type IN (?, ?) AND workspace_id = ?"
        " AND occurred_us <= ? AND subject_id = ? ORDER BY seq DESC LIMIT 1",
        (DEFERRED, *_whose(database), manifest_revision),
    )
    if not rows:
        return None
    kind, attrs, occurred_us = rows[0]
    said = {"status": "COMPLETED"} if kind == TAKEN else json.loads(attrs)
    return {"failure_code": None, **said, "updated_at": moment(occurred_us)}


def times_told(database: Path) -> tuple[int, int]:
    """How often a source said something new of the companies this workspace took, and how often it
    was not the first thing."""
    with company_sectors.storage_of(database) as own:
        if own is not None and company_sectors.answers_itself(database, own) is not None:
            every = own.execute(
                f"SELECT DISTINCT listing_id FROM {company_sectors.OLD[1]} ORDER BY 1"
            ).fetchnumpy()["listing_id"]
            return company_sectors.count(database, every.tolist())
    rows: Iterable[tuple[Any, ...]] = _log_rows(
        "SELECT DISTINCT one.key FROM event e JOIN event_text x USING (seq), json_each(x.text) one"
        " WHERE e.type = ? AND e.workspace_id = ? AND e.occurred_us <= ?",
        _whose(database),
    )
    return company_sectors.count(database, [str(row[0]) for row in rows])


__all__ = [
    "DEFERRED",
    "JOINED",
    "TAKEN",
    "WAITING",
    "Named",
    "Taken",
    "as_text",
    "bring",
    "defer",
    "moment",
    "progress",
    "revisions",
    "take",
    "take_of",
    "taken",
    "times_told",
    "us",
    "wait",
    "waiting",
    "written",
]
