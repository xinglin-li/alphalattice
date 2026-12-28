"""A workspace's market rows published into world, the one store of committed market truth,
through the Host's StorePort.

A workspace's market-data.duckdb is a stage's write buffer: its listings, provider symbols, raw
daily bars, the provider's adjusted closes and corporate actions, in 0.2.7's tables. Each writer
journals what it wrote in its own transaction (duckdb.MARKET_DELTA). When a stage's market data
update ends, and when the Host opens the workspace with journal rows pending (`publish_pending`),
`publish` reads the rows the journal names, and only those, as Arrow through the stage's own
connection, and publishes them into the world tables in one catalog transaction, in order:

1. the sessions of each listing's market, generated reference data from its profile's pinned
   exchange calendar rules, retaining that origin and version and known before every cutoff;
2. the listings, each named by the uuid5 of its 0.2.7 id, on the market its profile's calendar
   names (`market_of`), with 0.2.7's universe class (its `mic`) as data, and their provider
   symbols, each listing with two aliases: its 0.2.7 id (LISTING_ALIAS) and its display symbol
   (DISPLAY_ALIAS);
3. the raw bars with the provider's adjusted close, then the corporate actions, each with its
   source's own last write (`source_observed_at`);
4. each workspace's original bar/action revision as its registered log fact, retaining its
   original key, fields and observation time for that workspace's audit cutoff read;

all but the sessions as legacy batches: the listings, provider symbols and universe members under
MARKET_OBSERVED, the bars and actions under MARKET_CLOSE. Each batch is judged once
(StorePort.publish): only rows whose values differ from world's newest version of their key
become versions, a changed row of a held key only when its source wrote it later, known at the
time its writer observed it. The journal is emptied through what was published once the catalog
has committed it, so a crash between the two publishes the same rows again, every one `same`.
"""

from __future__ import annotations

import json
import re
import sqlite3
import uuid
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import closing, contextmanager, nullcontext
from dataclasses import asdict
from datetime import UTC, date, datetime, timedelta
from functools import partial, wraps
from importlib import import_module
from itertools import groupby
from pathlib import Path
from typing import Any, Final

from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.domain_contracts.environment import package_versions
from alphalattice.capabilities.quant.sector_history import SectorReclassification
from alphalattice.control.workspace_runtime.database import (
    ASKED_NAMES_DATABASE_FILENAME,
    bind_each_connection,
    catalog_answer,
    hand_off,
    open_workspace_database,
    release_workspace_database,
    table_columns,
)
from alphalattice.foundation.data_layer import history
from alphalattice.foundation.data_layer.chain import canonical, digest
from alphalattice.foundation.data_layer.log import read_committed_log
from alphalattice.foundation.data_layer.project import (
    ADMISSION_SUMMARY_TEXT_VERSION,
    lineage,
    require_lineage,
)
from alphalattice.foundation.data_layer.store import KNOWN, StorePort, as_columns, newest, stage
from alphalattice.foundation.market_data_ops.sources.manifest import (
    ManifestListing,
    MarketProfile,
    UniverseManifest,
)
from alphalattice.foundation.market_data_ops.sources.membership import (
    WITHDRAWN,
    MembershipEpoch,
    MembershipEvent,
    MembershipSchedule,
    UniverseBootstrapRecord,
    resolve_membership_schedule,
    standing_events,
)
from alphalattice.foundation.market_data_ops.storage.universe_workspace import (
    UniverseWorkspaceReader,
    bootstrap_values,
    manifest_values,
    membership_values,
)
from alphalattice.kernel import storage

from . import market_snapshots

DATASET: Final = "market"
ASKED_NAMES: Final = "asked-names"
"""A publish of the companies no list holds, from the store they have of their own."""
_ASKED: Final = "asked/"
"""What an asked name's listing id begins with in world."""
UNIVERSE_STAGE_TABLES: Final = ("universe_bootstrap", "universe_membership_event")
_MANIFEST_TABLES: Final = ("universe_manifest", "universe_manifest_listing")
_UNIVERSE_HOME: Final = "alphalattice.world-universe:"
WORKSPACE_MARKET_FORMAT: Final = "alphalattice.world-market.v1"
"""A market profile created by a writer that already admits its observations to world."""
MARKET_CLOSE: Final = ("market-close", 1)
"""The lag rule of the bars and corporate actions, which carry no knowledge time: known at their
session's close (lag_seconds 0)."""
MARKET_OBSERVED: Final = ("market-observed", 1)
"""The lag rule of the listings, provider symbols and universe members: known from the start of
their valid date (UTC), the date their workspace records each observed as of, so a first use reads
at its own moment the reference rows it wrote. Every writer's alike: world keys are shared across
workspaces."""
LAG_RULES: Final = {
    MARKET_CLOSE: (
        "A 0.2.7 market row with no knowledge time of its own was known at its session's close.",
        {"lag_seconds": 0},
    ),
    MARKET_OBSERVED: (
        "A listing, provider symbol or universe member is known from the start of its valid date,"
        " the date its workspace records it observed as of.",
        {"lag_seconds": 0, "from": "valid"},
    ),
}
"""Each lag rule world registers, by name and version, with its text and its StorePort spec."""
LISTING_ALIAS: Final = "alphalattice-0.2.7-listing"
"""A listing's 0.2.7 id, its alias: an identity, a name for a key world already holds
(`world_listing` is its uuid5), so a read translating ids reads it at LATEST, whatever the
cutoff."""
LATEST: Final = 253_402_300_799_999_999
"""A read's own moment as a cutoff, the end of year 9999: all that is known when it runs, since
no knowledge time is later than the read."""
DISPLAY_ALIAS: Final = "display"
ASKED_ALIAS: Final = "asked-name"
"""What names an asked company by its symbol: world keeps one listing a symbol of a provider, and a
list's own company keeps its."""
CALENDARS: Final = "exchange-calendars"
"""The provider of the sessions: the exchange_calendars package the market profile names."""
PROVIDERS: Final = {
    LISTING_ALIAS: "A listing's id in 0.2.7, kept as an alias of its world listing.",
    DISPLAY_ALIAS: "A listing's display symbol, kept as an alias of its world listing.",
    CALENDARS: "The exchange_calendars package: each market's sessions, opens and closes.",
}
LISTINGS: Final = uuid.uuid5(uuid.NAMESPACE_URL, "alphalattice:world:listing")
"""The namespace of world listing ids: a 0.2.7 listing's world id is uuid5 of its id in it."""
KINDS: Final = {
    "SPLIT": "split",
    "CASH_DIVIDEND": "dividend",
    "CAPITAL_GAIN": "dividend",
    "SPIN_OFF": "spinoff",
}
"""0.2.7's action kinds in world's vocabulary; the action's id keeps 0.2.7's kind, so a capital
gain, a cash distribution, stays apart from a dividend on its day."""
FULL_DAY: Final = timedelta(hours=6, minutes=30)
CALENDAR_REACH: Final = timedelta(days=10)
"""Sessions read past the last valid date, so a date after the last session still finds its next."""
REVISION_TABLES: Final = ("bar_revision", "corporate_action_revision")
"""The revision source tables, in REVISIONS' order."""
REVISIONS: Final = dict(
    zip(
        REVISION_TABLES,
        (
            (
                "market.bar_revision",
                (
                    "revision_id",
                    "listing_id",
                    "provider",
                    "session_date",
                    "prior_payload_hash",
                    "next_payload_hash",
                    "observed_at",
                    "reason",
                ),
            ),
            (
                "market.action_revision",
                (
                    "revision_id",
                    "listing_id",
                    "provider",
                    "effective_date",
                    "action_kind",
                    "revision_kind",
                    "prior_payload_hash",
                    "next_payload_hash",
                    "observed_at",
                ),
            ),
        ),
        strict=True,
    )
)
"""The original revision facts, by source table: their registered event type and exact columns.
Earlier values kept only as digests remain digests; no numerical history is inferred."""
TABLES: Final = (
    "listing",
    "provider_symbol_mapping",
    "market_profile",
    "raw_daily_bar_current",
    "provider_adjusted_close_current",
    "corporate_action_current",
    "universe_manifest",
    "universe_manifest_listing",
    "universe_bootstrap",
    "universe_membership_event",
    *REVISIONS,
)
"""The 0.2.7 tables a workspace's market data is written in, and a publish reads."""
WORKSPACE: Final = "market_workspace"
"""The name of the in-memory database on the catalog session holding the rows one publish read
(`_delta`); a sector admission attaches the workspace's database under it, read-only."""
DROPS: Final = (
    "DROP TABLE IF EXISTS temp.market_ids",
    "DROP TABLE IF EXISTS temp.market_providers",
    "DROP TABLE IF EXISTS temp.market_bars",
)
"""The admission's temporary tables, dropped when it ends however it ends."""
ADMISSION_ROWS: Final = 1 << 21
"""The most bars one admission stages, in whole years: a market's history in one commit where it
fits, which DuckDB judges and writes across its threads at once (ls1-daily's 1,252,430 bars in
1.4 s against 2.9 s as eleven years); a longer one in groups of years under it, so its Arrow
batch stays bounded."""
_WRITTEN: Final = "strftime({0}, '%Y-%m-%d %H:%M:%S.%f+00')"
"""A 0.2.7 write time, which 0.2.7 keeps in UTC, as StorePort reads a staged time."""


UNIVERSE_EVENTS: Final = {
    "ENTRY": "universe.member_added",
    "EXIT": "universe.member_removed",
}
"""The journal's two membership changes, registered with the machine log."""


def _universe_journal(events: Sequence[Any], workspace_id: str) -> None:
    """Import 0.2.7 journal facts once, keeping the original content digest and knowledge time."""
    for kind in UNIVERSE_EVENTS.values():
        history.define(
            "event_type",
            kind,
            "A universe membership changed on its effective session.",
            {
                "work": False,
                "subject": "universe",
                "required": ["content_digest"],
                "text": "none",
                "durable": True,
            },
        )
    epoch = datetime(1970, 1, 1, tzinfo=UTC)
    lineages = _universe_lineages(workspace_id, (event.market_profile_id for event in events))
    for event in events:
        identity = lineages.get(event.market_profile_id)
        if identity is None:
            raise ValueError("universe manifest is not registered")
        attrs = {
            "sequence": event.sequence,
            "listing_id": event.listing_id,
            "effective_session": event.effective_session.isoformat(),
            "observed_at": event.observed_at.isoformat(),
            "authority": event.authority,
            "reference_hash": event.reference_hash,
            "manifest_revision": event.manifest_revision,
            "content_digest": event.event_hash,
        }
        history.record_new(
            "SELECT 1 FROM event WHERE subject_kind = 'universe' AND subject_id = ?"
            " AND type IN ('universe.member_added', 'universe.member_removed')"
            " AND json_extract(attrs, '$.content_digest') = ?",
            (identity, event.event_hash),
            UNIVERSE_EVENTS[event.kind],
            ("universe", identity),
            attrs,
            occurred_us=(event.decided_at - epoch) // timedelta(microseconds=1),
            workspace=None,
            node="market_data_ops",
        )


@contextmanager
def _universe_surface(connection: Any = None) -> Iterator[Any]:
    """The admitted reader's snapshot, or a cursor of its own on the open Host's store, closed when
    the read ends: a Task that leaves one open fails."""
    if connection is not None:
        yield connection
        return
    port = history.store()
    if port is None:
        raise DataError(
            "the Host's universe store is not open", code="data_layer.history_unavailable"
        )
    port.log.flush()
    with storage.cursor(port.lake) as own:
        yield own


def _on_a_surface(read: Callable[..., Any]) -> Callable[..., Any]:
    """`read` on the `connection` it is given, or on a cursor of its own (`_universe_surface`)."""

    @wraps(read)
    def on_it(*args: Any, **kwargs: Any) -> Any:
        with _universe_surface(kwargs.get("connection")) as surface:
            return read(*args, **(kwargs | {"connection": surface}))

    return on_it


def membership_events(
    market_profile_id: str,
    cutoff_us: int | None = None,
    *,
    workspace_id: str,
    connection: Any = None,
    log: sqlite3.Connection | None = None,
    through: int | None = None,
) -> tuple[Any, ...]:
    """Rebuild the 0.2.7 journal from the machine's registered events."""
    with _universe_surface(connection):
        identity = universe_lineage(workspace_id, market_profile_id, log=log)
        return _membership_events_for_lineage(market_profile_id, identity, cutoff_us, log, through)


def _membership_events_for_lineage(
    market_profile_id: str,
    identity: str | None,
    cutoff_us: int | None,
    log: sqlite3.Connection | None = None,
    through: int | None = None,
) -> tuple[MembershipEvent, ...]:
    if identity is None:
        return ()
    sequence_bound = "" if through is None else " AND seq <= ?"
    rows = _log_rows(
        "SELECT type, occurred_us, attrs FROM event WHERE subject_kind = 'universe'"
        " AND subject_id = ? AND type IN ('universe.member_added', 'universe.member_removed')"
        " AND (? IS NULL OR occurred_us <= ?)"
        f"{sequence_bound} ORDER BY CAST(json_extract(attrs, '$.sequence') AS INTEGER)",
        (identity, cutoff_us, cutoff_us) + (() if through is None else (through,)),
        log=log,
    )
    return tuple(_membership_event(market_profile_id, *row) for row in rows)


def _membership_event(market_profile_id: str, kind: str, occurred: int, raw: str) -> Any:
    """One registered membership event as the 0.2.7 journal row it was published from."""
    attrs = json.loads(raw)
    epoch = datetime(1970, 1, 1, tzinfo=UTC)
    return MembershipEvent(
        market_profile_id=market_profile_id,
        sequence=attrs["sequence"],
        listing_id=attrs["listing_id"],
        kind="ENTRY" if kind == UNIVERSE_EVENTS["ENTRY"] else "EXIT",
        effective_session=date.fromisoformat(attrs["effective_session"]),
        observed_at=datetime.fromisoformat(attrs["observed_at"]),
        decided_at=epoch + timedelta(microseconds=occurred),
        authority=attrs["authority"],
        reference_hash=attrs["reference_hash"],
        manifest_revision=attrs["manifest_revision"],
        event_hash=attrs["content_digest"],
    )


def _universe_lineages(
    workspace_id: str, profiles: Iterable[str], *, log: sqlite3.Connection | None = None
) -> dict[str, str]:
    """Each governed profile's universe lineage that exists, read at once."""
    names = {universe_name(workspace_id, profile): profile for profile in profiles}
    if not names:
        return {}
    if len(names) == 1:
        name, profile = next(iter(names.items()))
        identity = _lineage("universe", name, log=log)
        return {} if identity is None else {profile: identity}
    rows = _log_rows(
        "SELECT name, definition_id FROM definition_name WHERE family = 'universe'"
        " AND name IN (SELECT value FROM json_each(?))",
        (json.dumps(sorted(names)),),
        log=log,
    )
    return {names[name]: str(definition) for name, definition in rows}


def _settled_membership(
    lineages: Mapping[str, str], pending: Mapping[str, Sequence[Any]]
) -> dict[tuple[str, int], Any]:
    """World's events at each profile's own pending sequences, as `membership_events` reads
    them, by each profile's lineage: no other event of any profile's retained journal is read."""
    profiles = {subject: profile for profile, subject in lineages.items()}
    pairs = sorted(
        {
            (lineages[profile], item.sequence)
            for profile, items in pending.items()
            for item in items
            if profile in lineages
        }
    )
    rows = _log_rows(
        "SELECT e.subject_id, e.type, e.occurred_us, e.attrs FROM json_each(?) p"
        " JOIN event e ON e.subject_id = json_extract(p.value, '$[0]')"
        " AND CAST(json_extract(e.attrs, '$.sequence') AS INTEGER)"
        " = json_extract(p.value, '$[1]')"
        " WHERE e.subject_kind = 'universe'"
        " AND e.type IN ('universe.member_added', 'universe.member_removed')"
        " ORDER BY e.subject_id, CAST(json_extract(e.attrs, '$.sequence') AS INTEGER)",
        (json.dumps(pairs),),
    )
    settled = {}
    for subject, *row in rows:
        event = _membership_event(profiles[subject], *row)
        settled[(event.market_profile_id, event.sequence)] = event
    return settled


def merge_membership_events(
    settled: Sequence[MembershipEvent], pending: Sequence[MembershipEvent]
) -> tuple[MembershipEvent, ...]:
    """Read the durable journal and its stage's pending tail as one sequence."""
    events = {event.sequence: event for event in settled}
    for event in pending:
        if events.setdefault(event.sequence, event) != event:
            raise ValueError(
                "universe membership sequence is already recorded with different content"
            )
    return tuple(events[key] for key in sorted(events))


def world_listing(listing_id: str) -> str:
    """A 0.2.7 listing's world id."""
    return str(uuid.uuid5(LISTINGS, listing_id))


def asked_listing(listing_id: str) -> str:
    """The world listing of a company as its asked name's prices are kept, apart from the one the
    same company has in a list."""
    return world_listing(_ASKED + listing_id)


def universe_name(workspace_id: str, profile_id: str) -> str:
    """A workspace's governed profile, named by their registered ids."""
    return f"{workspace_id}/{profile_id}"


def universe_lineage(
    workspace_id: str, profile_id: str, *, log: sqlite3.Connection | None = None
) -> str | None:
    """The universe definition id assigned to a workspace's governed profile."""
    return _lineage("universe", universe_name(workspace_id, profile_id), log=log)


def universe_set_digest(listing_ids: Iterable[str]) -> str:
    """Name a frozen member set by the canonical sorted world listing IDs."""
    return digest(canonical(sorted({world_listing(listing) for listing in listing_ids})))


def universe_set_id(listing_ids: Iterable[str]) -> str | None:
    """The registered universe lineage of a frozen member set."""
    return _lineage("universe", universe_set_digest(listing_ids))


def admit_member_set(listing_ids: Iterable[str], valid_from: date, provider: str) -> str:
    """Admit a frozen set through StorePort, under MARKET_OBSERVED."""
    listings = sorted(set(listing_ids))
    content = universe_set_digest(listings)
    identity = history.define(
        "universe", content, "A frozen universe member set.", {"content_digest": content}
    )
    if identity is None:
        raise DataError(
            "the Host's universe log is not open", code="data_layer.history_unavailable"
        )
    _commit_universe_members(identity, ((item, valid_from, None) for item in listings), provider)
    return identity


def _commit_universe_members(
    identity: str,
    intervals: Iterable[tuple[str, date, date | None]],
    provider: str,
    known: Sequence[int] = (),
    retracted: Mapping[tuple[str, date], int] | None = None,
) -> None:
    """Admit one universe's legacy intervals through its registered StorePort, under
    MARKET_OBSERVED; each interval known at its `known` time, in microseconds, when given: when
    its membership was decided. `retracted` names intervals that never stood, by listing and
    first day, each with the time that was decided."""
    port = history.store()
    if port is None:
        raise DataError(
            "the Host's universe store is not open", code="data_layer.history_unavailable"
        )
    rows = [
        {
            "universe_id": identity,
            "listing_id": world_listing(listing),
            "valid_from": start.isoformat(),
            "valid_to": None if end is None else end.isoformat(),
        }
        for listing, start, end in intervals
    ]
    rows = [row | _known(at) for row, at in zip(rows, known, strict=True)] if known else rows
    if retracted:
        rows = [row | {"retracted": False} for row in rows] + [
            {
                "universe_id": identity,
                "listing_id": world_listing(listing),
                "valid_from": start.isoformat(),
                "valid_to": None,
                "retracted": True,
            }
            | _known(at)
            for (listing, start), at in retracted.items()
        ]
    if rows:
        lineage = port.log.require_lineage("provider", provider)
        port.publish("universe_member", lineage, _arrow(rows), MARKET_OBSERVED)


@contextmanager
def _log_connection(root: Path | None = None) -> Iterator[sqlite3.Connection | None]:
    """Read the Host's current batch, or the same data root's committed log outside a Host."""
    host = history.opened_log()
    held = host[0] if host is not None else history.holding()
    if held is not None:
        with held.reading() as con:
            if (
                root is None
                or Path(con.execute("PRAGMA database_list").fetchone()[2]).resolve()
                == (root / "machine" / "log.sqlite").resolve()
            ):
                yield con
                return
    root = root or history.data_root()
    if (root / "machine" / "log.sqlite").is_file():
        with read_committed_log(root) as con:
            yield con
    else:
        yield None


def _log_rows(
    sql: str, params: Sequence[Any], *, log: sqlite3.Connection | None = None
) -> list[tuple[Any, ...]]:
    with nullcontext(log) if log is not None else _log_connection() as con:
        return [] if con is None else [tuple(row) for row in con.execute(sql, params)]


def _lineage(family: str, name: str, *, log: sqlite3.Connection | None = None) -> str | None:
    if log is not None:
        return lineage(log, family, name)
    with _log_connection() as con:
        return None if con is None else lineage(con, family, name)


def _member_ids(
    connection: Any, set_id: str, cutoff_us: int, *, log: sqlite3.Connection | None = None
) -> tuple[str, ...]:
    """Read one content-keyed member set with its aliases known at the cutoff."""
    return _member_sets(connection, (set_id,), cutoff_us, log=log)[set_id]


def _member_sets(
    connection: Any,
    set_ids: Sequence[str],
    cutoff_us: int,
    *,
    log: sqlite3.Connection | None = None,
) -> dict[str, tuple[str, ...]]:
    """Read and verify content-keyed sets at the cutoff, with their 0.2.7 aliases at LATEST."""
    if not set_ids:
        return {}
    rows = connection.execute(
        "SELECT DISTINCT CAST(m.universe_id AS VARCHAR) AS set_id,"
        " CAST(m.listing_id AS VARCHAR) AS listing_id, p.symbol FROM universe_member_asof(?) m"
        " JOIN lake.world.provider_symbol p USING (listing_id)"
        " WHERE m.universe_id = ANY(?::VARCHAR[])"
        " AND p.provider_id = ? AND NOT p.retracted AND p.known_asof <= make_timestamptz(?)"
        " AND NOT EXISTS (SELECT 1 FROM lake.world.superseded s WHERE s.table_id = ?"
        " AND s.version_id = p.version_id"
        " AND s.superseded_asof <= make_timestamptz(?))",
        [
            cutoff_us,
            list(set_ids),
            _lineage("provider", LISTING_ALIAS, log=log),
            LATEST,
            _lineage("world_table", "provider_symbol", log=log),
            LATEST,
        ],
    ).fetchnumpy()
    definitions = dict(
        _log_rows(
            "SELECT definition_id, spec FROM definition_version WHERE version = 1"
            " AND definition_id IN (SELECT value FROM json_each(?))",
            (json.dumps(list(set_ids)),),
            log=log,
        )
    )
    identities: dict[str, set[str]] = {set_id: set() for set_id in set_ids}
    aliases: dict[str, list[str]] = {set_id: [] for set_id in set_ids}
    for set_id, listing, symbol in zip(
        rows["set_id"], rows["listing_id"], rows["symbol"], strict=True
    ):
        identities[set_id].add(listing)
        aliases[set_id].append(symbol)
    for set_id, listings in identities.items():
        if (
            set_id not in definitions
            or digest(canonical(sorted(listings)))
            != json.loads(definitions[set_id])["content_digest"]
        ):
            raise ValueError("market_data_ops.universe_manifest_membership_changed")
    return {set_id: tuple(sorted(members)) for set_id, members in aliases.items()}


def _after_commit(publish: Callable[[], None]) -> None:
    """Run `publish`, a record naming rows admitted so far, once they are committed
    (`StorePort.after_commit`)."""
    port = history.store()
    if port is None:
        raise DataError(
            "the Host's universe store is not open", code="data_layer.history_unavailable"
        )
    port.after_commit(publish)


def _admitted_together(admissions: Sequence[Callable[[], None]]) -> None:
    """Make `admissions` in one catalog snapshot of their own (`StorePort.admitting`)."""
    port = history.store()
    if port is None:
        raise DataError(
            "the Host's universe store is not open", code="data_layer.history_unavailable"
        )
    with port.admitting():
        for admission in admissions:
            admission()


def admit_universe_bootstrap(record: Any, provider: str, workspace_id: str) -> None:
    """Record one frozen bootstrap, with its cohort held as a world member set: the record, which
    names the set and its universe's lineage, once the set is committed (`StorePort.after_commit`),
    after the version that mints that lineage. One recorded with other content is refused now."""
    cohort = admit_member_set(record.cohort_listing_ids, record.history_start, provider)
    history.define(
        "event_type",
        "universe.bootstrapped",
        "A universe's initial cohort and boundary were frozen.",
        {
            "work": False,
            "subject": "universe",
            "required": ["member_set", "record_hash"],
            "text": "none",
            "durable": True,
        },
    )
    attrs = asdict(record)
    attrs.pop("cohort_listing_ids")
    attrs["member_set"] = cohort
    for key in ("t0_session", "history_start", "source_observed_at", "admitted_at"):
        attrs[key] = attrs[key].isoformat()
    opened = history.opened_log()
    if opened is None:
        raise DataError(
            "the Host's universe log is not open", code="data_layer.history_unavailable"
        )
    log = opened[0]
    epoch = datetime(1970, 1, 1, tzinfo=UTC)
    name = universe_name(workspace_id, record.market_profile_id)

    def unrecorded(con: sqlite3.Connection) -> str | None:
        """The universe's lineage while the bootstrap is unrecorded, else None."""
        identity = require_lineage(con, "universe", name)
        held = con.execute(
            "SELECT attrs FROM event WHERE type = 'universe.bootstrapped' AND subject_id = ?",
            (identity,),
        ).fetchall()
        if held and (len(held) != 1 or json.loads(held[0][0]) != attrs):
            raise ValueError("universe bootstrap is already recorded with different content")
        return None if held else identity

    with log.unit() as con:  # a universe with no lineage yet holds no record to disagree with
        if lineage(con, "universe", name) is not None and unrecorded(con) is None:
            return

    def publish() -> None:
        with log.unit() as con:
            identity = unrecorded(con)
            if identity is not None:
                log.record(
                    "universe.bootstrapped",
                    ("universe", identity),
                    attrs,
                    occurred_us=(record.admitted_at - epoch) // timedelta(microseconds=1),
                    node="market_data_ops",
                )

    _after_commit(publish)


@_on_a_surface
def universe_bootstrap(
    market_profile_id: str,
    cutoff_us: int,
    *,
    workspace_id: str,
    connection: Any = None,
    log: sqlite3.Connection | None = None,
    through: int | None = None,
) -> Any:
    """Rebuild the frozen bootstrap boundary and its cohort at the selection's cutoff."""
    identity = universe_lineage(workspace_id, market_profile_id, log=log)
    return _universe_bootstrap_for_lineage(connection, identity, cutoff_us, log, through)


def _universe_bootstrap_for_lineage(
    connection: Any,
    identity: str | None,
    cutoff_us: int,
    log: sqlite3.Connection | None = None,
    through: int | None = None,
) -> UniverseBootstrapRecord | None:
    if identity is None:
        return None
    sequence_bound = "" if through is None else " AND seq <= ?"
    found = _log_rows(
        "SELECT attrs FROM event WHERE type = 'universe.bootstrapped'"
        f" AND subject_id = ? AND occurred_us <= ?{sequence_bound}",
        (identity, cutoff_us) + (() if through is None else (through,)),
        log=log,
    )
    if not found:
        return None
    if len(found) != 1:
        raise ValueError("universe bootstrap is ambiguous")
    attrs = json.loads(found[0][0])
    return _bootstrap_record(
        attrs, _member_ids(connection, attrs["member_set"], cutoff_us, log=log)
    )


def _bootstrap_record(attrs: dict[str, Any], cohort: tuple[str, ...]) -> Any:
    """A registered bootstrap event's attributes, with its member set's cohort, as the record."""
    attrs = {key: value for key, value in attrs.items() if key != "member_set"}
    attrs["cohort_listing_ids"] = cohort
    for key in ("t0_session", "history_start"):
        attrs[key] = date.fromisoformat(attrs[key])
    for key in ("source_observed_at", "admitted_at"):
        attrs[key] = datetime.fromisoformat(attrs[key])
    return UniverseBootstrapRecord(**attrs)


def _settled_bootstraps(lineages: Mapping[str, str], profiles: Iterable[str]) -> dict[str, Any]:
    """Each profile's bootstrap at LATEST, as `universe_bootstrap` reads it, read at once by
    each profile's lineage."""
    profile_of = {lineages[profile]: profile for profile in profiles if profile in lineages}
    found: dict[str, list[dict[str, Any]]] = {}
    for subject, raw in _log_rows(
        "SELECT subject_id, attrs FROM event WHERE type = 'universe.bootstrapped'"
        " AND subject_id IN (SELECT value FROM json_each(?)) AND occurred_us <= ?",
        (json.dumps(sorted(profile_of)), LATEST),
    ):
        found.setdefault(profile_of[subject], []).append(json.loads(raw))
    if any(len(rows) != 1 for rows in found.values()):
        raise ValueError("universe bootstrap is ambiguous")
    with _universe_surface() as surface:
        members = _member_sets(
            surface, sorted({rows[0]["member_set"] for rows in found.values()}), LATEST
        )
    return {
        profile: _bootstrap_record(rows[0], members[rows[0]["member_set"]])
        for profile, rows in found.items()
    }


def admit_universe_manifest(manifest: Any, workspace_id: str) -> str:
    """Register an immutable manifest version and its content-keyed world member set: the
    version, which names the set, once the set is committed. A revision registered with other
    content is refused now."""
    listing_ids = [item.listing_id for item in manifest.listings]
    set_id = admit_member_set(
        listing_ids, manifest.profile.manifest_as_of, manifest.profile.provider
    )
    spec = asdict(manifest)
    spec["profile"]["manifest_as_of"] = manifest.profile.manifest_as_of.isoformat()
    spec["member_set"] = set_id
    spec = json.loads(json.dumps(spec))  # the version's canonical JSON shape, including tuples
    opened = history.opened_log()
    if opened is None:
        raise DataError(
            "the Host's universe log is not open", code="data_layer.history_unavailable"
        )
    log = opened[0]
    name = universe_name(workspace_id, manifest.profile.market_profile_id)

    def unregistered(con: sqlite3.Connection) -> int | None:
        """The version the revision would take, or None when it is registered."""
        versions = con.execute(
            "SELECT version, spec FROM definition WHERE family = 'universe'"
            " AND name = ? ORDER BY version",
            (name,),
        ).fetchall()
        for _, raw in versions:
            previous = json.loads(raw)
            if previous.get("revision_sha256") == manifest.revision_sha256:
                if previous != spec:
                    raise ValueError(
                        "universe manifest revision disagrees with its registered content"
                    )
                return None
        return len(versions) + 1

    with log.unit() as con:
        if unregistered(con) is None:
            return set_id

    def publish() -> None:
        with log.unit() as con:
            version = unregistered(con)
            if version is None:
                return
            key = {"family": "universe", "name": name, "version": version}
            body = key | {
                "status": "standard",
                "spec": spec,
                "owner": "market_data_ops",
                "text": "A frozen market universe manifest.",
            }
            if version > 1:
                body["relation"] = "not_comparable"
            log.record(
                "definition.registered",
                ("definition", f"universe/{name}"),
                key,
                text=canonical(body).decode(),
                node="market_data_ops",
            )

    _after_commit(publish)
    return set_id


@_on_a_surface
def load_universe_manifest(
    manifest_id: str, cutoff_us: int, *, workspace_id: str, connection: Any = None
) -> Any:
    """Read one immutable manifest and its member set at the selection's cutoff."""
    found = _log_rows(
        "SELECT v.spec FROM definition_version v JOIN definition_lineage l"
        " USING (definition_id)"
        " WHERE l.family = 'universe' AND instr(l.name, ?) = 1"
        " AND json_extract(v.spec, '$.manifest_id') = ?",
        (workspace_id + "/", manifest_id),
    )
    if len(found) != 1:
        raise ValueError("workspace manifest does not exist or is ambiguous")
    manifest, universe = _frozen_manifest(found[0][0])
    expected = tuple(sorted(item.listing_id for item in manifest.listings))
    if (
        universe_set_id(expected) != universe
        or _member_ids(connection, universe, cutoff_us) != expected
    ):
        raise ValueError("market_data_ops.universe_manifest_membership_changed")
    return manifest


def _frozen_manifest(raw: str) -> tuple[UniverseManifest, str]:
    """Decode the registered manifest while retaining its catalog member set reference."""
    spec = json.loads(raw)
    universe = spec.pop("member_set")
    spec["listings"] = tuple(ManifestListing(**item) for item in spec["listings"])
    profile = spec.pop("profile")
    profile["manifest_as_of"] = date.fromisoformat(profile["manifest_as_of"])
    spec["profile"] = MarketProfile(**profile)
    for key in ("universe_components", "qualification_obligations"):
        spec[key] = tuple(spec[key])
    return UniverseManifest(**spec), universe


@_on_a_surface
def membership_schedule(
    market_profile_id: str,
    sessions: Sequence[date],
    fallback_listing_ids: Sequence[str],
    cutoff_us: int,
    *,
    workspace_id: str,
    connection: Any = None,
) -> Any:
    """Read each session's membership at its close or the selection's earlier cutoff."""
    bootstrap = universe_bootstrap(
        market_profile_id, cutoff_us, workspace_id=workspace_id, connection=connection
    )
    events = membership_events(
        market_profile_id, cutoff_us, workspace_id=workspace_id, connection=connection
    )
    reference = resolve_membership_schedule(
        sessions=sessions,
        bootstrap=bootstrap,
        events=events,
        fallback_listing_ids=fallback_listing_ids,
    )
    if bootstrap is None:
        return reference
    profile = _log_rows(
        "SELECT v.spec FROM definition_version v JOIN definition_name n"
        " USING (definition_id)"
        " WHERE n.family = 'universe' AND n.name = ? ORDER BY v.version DESC LIMIT 1",
        (universe_name(workspace_id, market_profile_id),),
    )
    if not profile:
        raise ValueError("universe manifest is not registered")
    profile_market = market_of(json.loads(profile[0][0])["profile"]["calendar_id"])
    roster = sorted(set(bootstrap.cohort_listing_ids) | set(reference.admitted_listing_ids))
    days = list(reference.sessions)
    rows = connection.execute(
        "WITH days AS (SELECT unnest(?::DATE[]) AS day),"
        " clocks AS (SELECT s.session_date, max(s.close_utc) AS close_utc FROM lake.world.session s"
        " JOIN (SELECT DISTINCT l.market_id FROM lake.world.listing l"
        " JOIN provider_symbol_asof(?) p USING (listing_id)"
        " JOIN lake.world.market m USING (market_id) WHERE p.provider_id = ?"
        " AND p.symbol IN (SELECT unnest(?::VARCHAR[])) AND m.mic = ?"
        " AND NOT l.retracted AND l.known_asof <= make_timestamptz(?) AND NOT EXISTS"
        " (SELECT 1 FROM lake.world.superseded z WHERE z.table_id = ?"
        " AND z.version_id = l.version_id AND z.superseded_asof <= make_timestamptz(?))) m"
        " USING (market_id)"
        " WHERE NOT s.retracted AND s.known_asof <= make_timestamptz(?) AND NOT EXISTS"
        " (SELECT 1 FROM lake.world.superseded z WHERE z.table_id = ?"
        " AND z.version_id = s.version_id AND z.superseded_asof <= make_timestamptz(?))"
        " GROUP BY s.session_date),"
        " aliases AS (SELECT p.*, row_number() OVER (PARTITION BY p.listing_id"
        " ORDER BY p.valid_from DESC) AS n"
        " FROM lake.world.provider_symbol p WHERE p.provider_id = ? AND NOT p.retracted"
        " AND p.known_asof <= make_timestamptz(?) AND NOT EXISTS"
        " (SELECT 1 FROM lake.world.superseded s WHERE s.table_id = ?"
        " AND s.version_id = p.version_id AND s.superseded_asof <= make_timestamptz(?)))"
        " SELECT days.day, max(clocks.close_utc),"
        " list(a.symbol ORDER BY a.symbol) FILTER (WHERE a.symbol IS NOT NULL)"
        " FROM days LEFT JOIN clocks ON clocks.session_date = days.day"
        " LEFT JOIN universe_member_versions m ON m.universe_id = ? AND NOT m.retracted"
        " AND m.valid_from <= days.day AND (m.valid_to IS NULL OR days.day < m.valid_to)"
        " AND m.known_asof <= least(clocks.close_utc, make_timestamptz(?))"
        " AND (m.visible_to IS NULL OR m.visible_to > least(clocks.close_utc, make_timestamptz(?)))"
        " LEFT JOIN aliases a ON a.listing_id = m.listing_id AND a.n = 1"
        " GROUP BY days.day ORDER BY days.day",
        [
            days,
            LATEST,
            _lineage("provider", LISTING_ALIAS),
            roster,
            profile_market,
            cutoff_us,
            _lineage("world_table", "listing"),
            cutoff_us,
            cutoff_us,
            _lineage("world_table", "session"),
            cutoff_us,
            _lineage("provider", LISTING_ALIAS),
            LATEST,
            _lineage("world_table", "provider_symbol"),
            LATEST,
            universe_lineage(workspace_id, market_profile_id),
            cutoff_us,
            cutoff_us,
        ],
    ).fetchall()
    if any(clock is None for _, clock, _ in rows):
        raise ValueError("universe membership session close is unavailable")
    # The imported interval's legacy lag is its effective close. The journal is the owner of
    # each decision time, including decisions after that close. Apply its facts only once known,
    # so the interval projection cannot move a historical selection before the decision.
    journal = membership_events(market_profile_id, workspace_id=workspace_id, connection=connection)
    by_listing: dict[str, list[Any]] = {event.listing_id: [] for event in journal}
    for event in sorted(
        standing_events(journal), key=lambda item: (item.effective_session, item.sequence)
    ):
        by_listing[event.listing_id].append(event)
    cohort = set(bootstrap.cohort_listing_ids)
    selected_at = datetime(1970, 1, 1, tzinfo=UTC) + timedelta(microseconds=cutoff_us)
    members = []
    for day, close, values in rows:
        held = set(values or ())
        known = min(close, selected_at)
        for listing, changes in by_listing.items():
            last = next(
                (
                    event
                    for event in reversed(changes)
                    if event.effective_session <= day
                    and (event.effective_session < day or close <= selected_at)
                    and event.decided_at <= known
                ),
                None,
            )
            if (last.kind == "ENTRY") if last is not None else (listing in cohort):
                held.add(listing)
            else:
                held.discard(listing)
        members.append((day, tuple(sorted(held))))
    epochs = []
    for _, group in groupby(members, key=lambda item: item[1]):
        part = list(group)
        epochs.append(MembershipEpoch(part[0][0], part[-1][0], part[0][1]))
    return MembershipSchedule(
        reference.sessions,
        tuple(epochs),
        reference.basis_ranges,
        bootstrap,
        reference.journal_sequence,
        reference.admitted_listing_ids,
    )


@_on_a_surface
def load_universe_manifest_revision(
    manifest_revision: str, cutoff_us: int, *, workspace_id: str, connection: Any = None
) -> Any:
    """Resolve an immutable manifest revision from the machine's definitions."""
    rows = _log_rows(
        "SELECT json_extract(v.spec, '$.manifest_id') FROM definition_version v"
        " JOIN definition_lineage l USING (definition_id)"
        " WHERE l.family = 'universe' AND instr(l.name, ?) = 1"
        " AND json_extract(v.spec, '$.revision_sha256') = ?",
        (workspace_id + "/", manifest_revision),
    )
    if len(rows) != 1:
        raise ValueError("workspace manifest revision is missing or ambiguous")
    return load_universe_manifest(
        str(rows[0][0]), cutoff_us, workspace_id=workspace_id, connection=connection
    )


def _admit_universe_intervals(
    bootstrap: Any, events: Sequence[Any], provider: str, workspace_id: str
) -> None:
    """Admit the bootstrap cohort and its journal as legacy membership intervals, each known
    when its membership was decided, never before it took effect (MARKET_OBSERVED): the cohort's
    when the bootstrap was admitted, an entry's and an exit's when their events were. What a
    withdrawn event had changed is put right as of its withdrawal: an interval it opened is
    retracted, one it closed is open again."""
    identity = history.definition_lineage(
        "universe", universe_name(workspace_id, bootstrap.market_profile_id)
    )
    if identity is None:
        raise ValueError("universe manifest is not registered")
    admitted = max(_us(bootstrap.admitted_at), _us(bootstrap.history_start))
    active = {
        listing: (bootstrap.history_start, admitted) for listing in bootstrap.cohort_listing_ids
    }
    intervals: list[tuple[str, date, date | None]] = []
    known: list[int] = []
    standing = standing_events(events)
    for event in sorted(standing, key=lambda item: (item.effective_session, item.sequence)):
        decided = max(_us(event.observed_at), _us(event.decided_at), _us(event.effective_session))
        if event.kind == "ENTRY":
            if event.listing_id in active:
                raise ValueError("membership entry for a listing already present")
            active[event.listing_id] = (event.effective_session, decided)
        else:
            if event.listing_id not in active:
                raise ValueError("membership exit for a listing not present")
            start, _ = active.pop(event.listing_id)
            if start < event.effective_session:
                intervals.append((event.listing_id, start, event.effective_session))
                known.append(decided)
    for listing, (start, at) in active.items():
        intervals.append((listing, start, None))
        known.append(at)
    withdrawals = {e.reference_hash: _us(e.decided_at) for e in events if e.authority == WITHDRAWN}
    opened = {(listing, start) for listing, start, _ in intervals}
    retracted: dict[tuple[str, date], int] = {}
    for event in events:
        if (at := withdrawals.get(event.event_hash)) is None:
            continue
        listing, day = event.listing_id, event.effective_session
        known = [
            max(when, at)
            if name == listing and start <= day and (end is None or day < end)
            else when
            for (name, start, end), when in zip(intervals, known, strict=True)
        ]
        if event.kind == "ENTRY" and (listing, day) not in opened:
            retracted[listing, day] = at
    _commit_universe_members(identity, intervals, provider, known, retracted)


def admit_universe(database: Path, workspace_id: str) -> None:
    """Admit market and universe data together through their shared admission edge."""
    admit(database, workspace_id)


def carry_workspace(source: Path, database: Path) -> int:
    """Move the workspace whose market database is `database`, published on the data root
    `source`, onto this one: its selection's bodies are written back into its own pending tables
    from `source`'s catalog and the selection dropped (`market_snapshots.write_back`), so this
    root's admission publishes them under its own providers and its next publish selects them
    again. Content and source identity stay; version ids are this root's. A workspace with no
    published selection is left as it is, so a repeated carry writes nothing. No instance of the
    file is kept across it, since one would hold `source`'s catalog. Returns the rows written."""
    end = hand_off([database])
    try:
        with closing(open_workspace_database(database, read_only=False)) as connection:
            if not market_snapshots.anchored(connection):
                return 0
            archive = universe_archive_tables(database, connection, root=source)
            connection.attach_market_catalog(source)
            return market_snapshots.write_back(connection, database, archive=archive)
    finally:
        end()


def carry_selection(source: Path, database: Path) -> int:
    """Carry into this Host's catalog the world rows that the selection of `database`, a
    workspace's market database or a research-input copy of one, names in the catalog of the data
    root `source` it was published on (`StorePort.carry`): each version as it is, never current
    here, so the selection reads on this root as it read there: a research input keeps every
    version id. A repeated carry adds no row. The recovery a moved research input's refusal names
    (market_data_ops.catalog_selection_unavailable); a workspace a Host serves moves by
    `carry_workspace`. Returns the rows carried: none for a database with no selection."""
    port = history.store()
    if port is None:
        raise ValueError("workspace_database.market_catalog_unavailable")
    with closing(open_workspace_database(database, read_only=True)) as connection:
        if not market_snapshots.enabled(connection):
            return 0
        versions = connection.sql(
            "SELECT world_table, CAST(version_id AS VARCHAR) AS version_id"
            f" FROM {market_snapshots.VERSIONS}"
        ).to_arrow_table()
    return int(port.carry(source, versions))


def _admit_universe_contents(
    database: Path, workspace_id: str, connection: Any, scopes: Sequence[str] | None
) -> tuple[
    list[UniverseManifest],
    dict[str, tuple[UniverseBootstrapRecord | None, tuple[MembershipEvent, ...]]],
]:
    """Copy the manifests, bootstrap and journal of the workspace's market profiles `scopes`
    (every profile, None) before its publish is recorded, read through `connection`, the
    publish's own connection of the file."""
    market = UniverseWorkspaceReader(database.parent, through=connection)
    scoped = "" if scopes is None else " WHERE market_profile_id IN (SELECT unnest(?))"
    named = [] if scopes is None else [list(scopes)]
    if not table_columns(connection, "universe_manifest"):
        return [], {}
    manifest_ids = connection.sql(
        f"SELECT manifest_id FROM universe_manifest{scoped}"
        " ORDER BY market_profile_id, as_of_date, manifest_id",
        params=named,
    ).to_arrow_table()["manifest_id"]
    profiles = set()
    for table in UNIVERSE_STAGE_TABLES:
        if table_columns(connection, table):
            staged = connection.sql(
                f"SELECT DISTINCT market_profile_id FROM {table}{scoped}", params=named
            ).to_arrow_table()
            profiles.update(staged["market_profile_id"].to_numpy(zero_copy_only=False))
    manifests = []
    for name in manifest_ids.to_numpy(zero_copy_only=False):
        manifest = market._workspace_load_universe_manifest(name)
        admit_universe_manifest(manifest, workspace_id)
        manifests.append(manifest)
    if not profiles:
        return manifests, {}
    source_providers = connection.execute(
        "SELECT market_profile_id, provider FROM market_profile WHERE market_profile_id = ANY(?)",
        [sorted(profiles)],
    ).fetchnumpy()
    providers = dict(
        zip(source_providers["market_profile_id"], source_providers["provider"], strict=True)
    )
    minted: list[Callable[[], None]] = []
    placed = {}
    with _universe_surface() as catalog:
        lineages = _universe_lineages(workspace_id, profiles)
        for profile in sorted(profiles):
            staged = market._workspace_universe_bootstrap(profile)
            identity = lineages.get(profile)
            bootstrap = staged or _universe_bootstrap_for_lineage(catalog, identity, LATEST)
            if bootstrap is None:
                continue
            pending = market._workspace_membership_events(profile)
            settled = _membership_events_for_lineage(profile, identity, None)
            events = merge_membership_events(settled, pending)
            tail = events[len(settled) :]
            provider = providers[profile]
            if staged is not None:
                admit_universe_bootstrap(staged, provider, workspace_id)
            placed[profile] = (staged, pending)

            def intervals(
                bootstrap: Any = bootstrap,
                events: Sequence[MembershipEvent] = events,
                tail: Sequence[MembershipEvent] = tail,
                provider: str = provider,
            ) -> None:
                _admit_universe_intervals(bootstrap, events, provider, workspace_id)
                _after_commit(lambda: _universe_journal(tail, workspace_id))

            if identity is None:
                minted.append(intervals)
            else:
                intervals()
    if minted:
        # the lineage these intervals name is minted by the manifest's version, published at
        # this block's commit: they take a snapshot of their own after it
        _after_commit(lambda: _admitted_together(minted))
    return manifests, placed


def _retire_universe_stage(
    connection: Any,
    workspace_id: str,
    manifests: Sequence[UniverseManifest],
    placed: Mapping[str, tuple[UniverseBootstrapRecord | None, tuple[MembershipEvent, ...]]],
) -> None:
    """Clear only staged rows whose records and cohort are readable in World."""
    with storage.transaction(connection):
        if manifests:
            _retire_manifest_stage(connection, workspace_id, manifests)
        bootstraps = {profile: staged for profile, (staged, _) in placed.items() if staged}
        pending = {profile: events for profile, (_, events) in placed.items() if events}
        staged = {*bootstraps, *pending}
        lineages = _universe_lineages(workspace_id, staged) if staged else {}
        if bootstraps:
            settled_bootstraps = _settled_bootstraps(lineages, bootstraps)
            if any(settled_bootstraps.get(p) != staged for p, staged in bootstraps.items()):
                raise ValueError("world did not settle the staged universe bootstrap")
            connection.execute(
                "DELETE FROM universe_bootstrap USING (SELECT unnest(?::VARCHAR[]) AS profile,"
                " unnest(?::VARCHAR[]) AS record) staged"
                " WHERE market_profile_id = staged.profile AND record_hash = staged.record",
                [list(bootstraps), [staged.record_hash for staged in bootstraps.values()]],
            )
        if pending:
            settled = _settled_membership(lineages, pending)
            if any(
                settled.get((profile, item.sequence)) != item
                for profile, events in pending.items()
                for item in events
            ):
                raise ValueError("world did not settle the staged universe membership journal")
            keys = [
                (profile, item.event_hash) for profile, events in pending.items() for item in events
            ]
            connection.execute(
                "DELETE FROM universe_membership_event USING"
                " (SELECT unnest(?::VARCHAR[]) AS profile, unnest(?::VARCHAR[]) AS event) staged"
                " WHERE market_profile_id = staged.profile AND event_hash = staged.event",
                [[profile for profile, _ in keys], [event for _, event in keys]],
            )
        [(sequence, event_id)] = _log_rows(
            "SELECT seq, event_id FROM event WHERE type = 'admission' AND subject_id = ?"
            " AND json_extract(attrs, '$.dataset') = ? ORDER BY seq DESC LIMIT 1",
            (workspace_id, DATASET),
        )
        reference = (_UNIVERSE_HOME + json.dumps([workspace_id, sequence, event_id])).replace(
            "'", "''"
        )
        connection.execute(f"COMMENT ON TABLE universe_bootstrap IS '{reference}'")


def _retire_manifest_stage(
    connection: Any, workspace_id: str, manifests: Sequence[UniverseManifest]
) -> None:
    """Select a registered definition when it can reproduce every portable source column."""
    index = market_snapshots.UNIVERSE_SELECTION
    connection.execute(
        "CREATE TABLE IF NOT EXISTS universe_manifest_selection (manifest_id VARCHAR PRIMARY KEY,"
        " registered_seq BIGINT NOT NULL)"
    )
    candidates = {manifest.manifest_id: manifest for manifest in manifests}
    (pending,) = storage.first(
        connection.execute(
            "SELECT list(m) FROM universe_manifest m"
            " WHERE manifest_id IN (SELECT unnest(?::VARCHAR[]))",
            [list(candidates)],
        )
    )
    # Keep a local header when a legacy field cannot be reproduced by World.
    ready = {}
    for row in pending or ():
        manifest = candidates[row["manifest_id"]]
        if tuple(row.values()) == manifest_values(manifest):
            ready[manifest.manifest_id] = manifest
    if not ready:
        return
    expected = {
        key: tuple(sorted(item.listing_id for item in manifest.listings))
        for key, manifest in ready.items()
    }
    definitions = _log_rows(
        "WITH requested AS (SELECT json_extract(value, '$[0]') AS manifest_id,"
        " json_extract(value, '$[1]') AS name, json_extract(value, '$[2]') AS revision,"
        " json_extract(value, '$[3]') AS member_name"
        " FROM json_each(?))"
        " SELECT r.manifest_id, v.registered_seq, v.spec, m.definition_id FROM requested r"
        " JOIN definition_lineage l ON l.family = 'universe' AND l.name = r.name"
        " JOIN definition_version v USING (definition_id)"
        " LEFT JOIN definition_name m ON m.family = 'universe' AND m.name = r.member_name"
        " WHERE json_extract(v.spec, '$.revision_sha256') = r.revision",
        (
            json.dumps(
                [
                    (
                        key,
                        universe_name(workspace_id, manifest.profile.market_profile_id),
                        manifest.revision_sha256,
                        universe_set_digest(expected[key]),
                    )
                    for key, manifest in ready.items()
                ]
            ),
        ),
    )
    if len(definitions) != len(ready) or {key for key, _, _, _ in definitions} != ready.keys():
        raise ValueError("market_data_ops.universe_manifest_membership_changed")
    selected: list[tuple[str, int, str, tuple[str, ...]]] = []
    for key, sequence, spec, member_id in definitions:
        manifest = ready[key]
        registered, set_id = _frozen_manifest(spec)
        if registered != manifest or member_id is None or member_id != set_id:
            raise ValueError("market_data_ops.universe_manifest_membership_changed")
        selected.append((key, sequence, set_id, expected[key]))
    with _universe_surface() as surface:
        sets = _member_sets(surface, sorted({set_id for _, _, set_id, _ in selected}), LATEST)
    if any(sets[set_id] != expected for _, _, set_id, expected in selected):
        raise ValueError("market_data_ops.universe_manifest_membership_changed")
    keys, sequences = zip(*((key, sequence) for key, sequence, _, _ in selected), strict=True)
    connection.execute(
        f"INSERT OR REPLACE INTO {index} SELECT unnest(?::VARCHAR[]), unnest(?::BIGINT[])",
        [list(keys), list(sequences)],
    )
    for table in ("universe_manifest_listing", "universe_manifest"):
        connection.execute(
            f"DELETE FROM {table} WHERE manifest_id IN (SELECT unnest(?::VARCHAR[]))",
            [list(keys)],
        )


def _manifest_tables(
    database: Path,
    connection: Any,
    home: tuple[str, int, str],
    log: sqlite3.Connection,
) -> dict[str, Any]:
    """Read the exact manifest versions selected by this workspace, without opening a catalog."""
    index = market_snapshots.UNIVERSE_SELECTION
    if not _manifest_indexed(connection):
        return {}
    references = connection.sql(f"SELECT registered_seq, manifest_id FROM {index}").to_arrow_table()
    selected = dict(
        zip(
            map(int, references["registered_seq"].to_numpy(zero_copy_only=False)),
            references["manifest_id"].to_numpy(zero_copy_only=False),
            strict=True,
        )
    )
    if not selected:
        return {}
    workspace_id, limit, _event = home
    registered = _log_rows(
        "SELECT v.registered_seq, v.spec FROM definition_version v JOIN definition_lineage l"
        " USING (definition_id) WHERE l.family = 'universe' AND instr(l.name, ?) = 1"
        " AND v.registered_seq <= ? AND v.registered_seq IN (SELECT value FROM json_each(?))",
        (workspace_id + "/", limit, json.dumps(list(selected))),
        log=log,
    )
    if len(registered) != len(selected):
        raise ValueError("market_data_ops.catalog_selection_unavailable")
    headers, members = [], []
    for sequence, spec in registered:
        manifest, _set_id = _frozen_manifest(spec)
        if selected[sequence] != manifest.manifest_id:
            raise ValueError("market_data_ops.catalog_selection_unavailable")
        headers.append(manifest_values(manifest))
        members.extend((manifest.manifest_id, item.listing_id) for item in manifest.listings)
    return {
        name: _archive_table(connection, market_snapshots.pending_table(database, name), rows)
        for name, rows in zip(_MANIFEST_TABLES, (headers, members), strict=True)
    }


def _manifest_indexed(connection: Any) -> bool:
    return bool(table_columns(connection, market_snapshots.UNIVERSE_SELECTION))


def selected_manifest_matches(connection: Any, manifest: UniverseManifest) -> bool:
    """A repeat write of a selected manifest requires no staged row or new admission."""
    if not _manifest_indexed(connection):
        return False
    row = storage.first(
        connection.execute(
            f"SELECT registered_seq FROM {market_snapshots.UNIVERSE_SELECTION}"
            " WHERE manifest_id = ?",
            [manifest.manifest_id],
        )
    )
    if not row:
        return False
    home = _universe_home(connection)
    if home is None:
        raise ValueError("market_data_ops.catalog_selection_unavailable")
    owner, limit, _event_id = home
    found = _log_rows(
        "SELECT v.spec FROM definition_version v JOIN definition_lineage l USING (definition_id)"
        " WHERE l.family = 'universe' AND l.name = ? AND v.registered_seq = ?"
        " AND v.registered_seq <= ?",
        (universe_name(owner, manifest.profile.market_profile_id), row[0], limit),
    )
    if len(found) != 1:
        raise ValueError("market_data_ops.catalog_selection_unavailable")
    registered, _set_id = _frozen_manifest(found[0][0])
    return manifest_values(registered) == manifest_values(manifest)


def _archive_table(connection: Any, name: str, rows: Sequence[tuple[object, ...]]) -> Any:
    import pyarrow as pa  # lazy: the agent can run without the data extra

    schema = catalog_answer(
        connection,
        f"portable_universe_schema:{name}",
        lambda: connection.sql(f"SELECT * FROM {name} LIMIT 0").to_arrow_table().schema,
        named=None if ".main." in name else name,  # its database rules a temporary one out
    )
    values = [dict(zip(schema.names, row, strict=True)) for row in rows]
    return pa.Table.from_pylist(values, schema=schema)


def _bind_manifest_tables(connection: Any, database: Path) -> None:
    """Every workspace SQL reader sees the selected manifest rows and its pending writes."""
    if database.name != "market-data.duckdb":
        return

    def bind() -> None:
        if not _manifest_indexed(connection):
            return
        home = _universe_home(connection)
        if home is None:
            raise ValueError("market_data_ops.catalog_selection_unavailable")
        with _log_connection() as log:
            if log is None:
                raise ValueError("market_data_ops.catalog_selection_unavailable")
            projected = _manifest_tables(database, connection, home, log)
        views = []
        for name, table in projected.items():
            relation = f"settled_{name}"
            connection.register(relation, table)
            pending = market_snapshots.pending_table(database, name)
            key = "manifest_id, listing_id" if name.endswith("_listing") else "manifest_id"
            overlay = market_snapshots.overlay(pending, relation, key)
            views.append(f"CREATE OR REPLACE TEMP VIEW {name} AS {overlay}")
        if views:
            connection.execute(";".join(views))

    # The membership name also contains this stem, so one binding makes both relations.
    connection.bind_on_use({"universe_manifest": bind}, before_transaction=False)


bind_each_connection(_bind_manifest_tables)


def _universe_home(connection: Any) -> tuple[str, int, str] | None:
    """Read the workspace's published journal owner without changing a sealed file."""

    def read_comment() -> str | None:
        row = storage.first(
            connection.execute(
                "SELECT comment FROM duckdb_tables() WHERE database_name = current_database()"
                " AND schema_name = 'main' AND table_name = 'universe_bootstrap'"
            )
        )
        return row[0] if row else None

    comment = catalog_answer(connection, "universe_home", read_comment)
    if comment and comment.startswith(_UNIVERSE_HOME):
        try:
            workspace_id, sequence, event_id = json.loads(comment.removeprefix(_UNIVERSE_HOME))
        except (TypeError, ValueError) as error:
            raise ValueError("market_data_ops.catalog_selection_unavailable") from error
        if not (
            isinstance(workspace_id, str)
            and type(sequence) is int
            and sequence > 0
            and isinstance(event_id, str)
        ):
            raise ValueError("market_data_ops.catalog_selection_unavailable")
        return workspace_id, sequence, event_id
    return None


@contextmanager
def read_universe_selection(
    connection: Any, *, root: Path | None = None
) -> Iterator[tuple[tuple[str, int, str], Any, sqlite3.Connection] | None]:
    """Open the world and log proved by a workspace's sealed universe selection."""
    home = _universe_home(connection)
    if home is None:
        yield None
        return
    workspace_id, sequence, event_id = home
    with history.catalog_session(root) as catalog, _log_connection(root) as log:
        if (
            catalog is None
            or log is None
            or not _log_rows(
                "SELECT 1 FROM event WHERE seq = ? AND event_id = ? AND subject_id = ?",
                (sequence, event_id, workspace_id),
                log=log,
            )
        ):
            raise ValueError("market_data_ops.catalog_selection_unavailable")
        yield home, catalog, log


def universe_archive_tables(
    database: Path, connection: Any, *, root: Path | None = None
) -> dict[str, Any]:
    """Preserve the legacy table shape for a backup or a frozen selection of this workspace."""
    with read_universe_selection(connection, root=root) as selected:
        if selected is None:
            return {}
        home, catalog, log = selected
        return _universe_archive_tables(database, connection, home, catalog, log)


def _universe_archive_tables(
    database: Path,
    connection: Any,
    home: tuple[str, int, str],
    catalog: Any,
    log: sqlite3.Connection,
) -> dict[str, Any]:
    staged = UniverseWorkspaceReader(database.parent, through=connection)
    workspace_id, sequence, _event_id = home
    profiles = (
        connection.sql("SELECT market_profile_id FROM market_profile ORDER BY market_profile_id")
        .to_arrow_table()["market_profile_id"]
        .to_numpy(zero_copy_only=False)
    )
    lineages = _universe_lineages(workspace_id, profiles, log=log)
    bootstraps, events = [], []
    for profile in profiles:
        identity = lineages.get(profile)
        pending_bootstrap = staged._workspace_universe_bootstrap(profile)
        record = pending_bootstrap or _universe_bootstrap_for_lineage(
            catalog, identity, LATEST, log, sequence
        )
        if record is not None:
            bootstraps.append(bootstrap_values(record))
        settled = _membership_events_for_lineage(profile, identity, None, log, sequence)
        pending = staged._workspace_membership_events(profile)
        events.extend(map(membership_values, merge_membership_events(settled, pending)))
    result = {
        name: _archive_table(connection, name, rows)
        for name, rows in zip(UNIVERSE_STAGE_TABLES, (bootstraps, events), strict=True)
    }
    for name, archived in _manifest_tables(database, connection, home, log).items():
        pending = market_snapshots.pending_table(database, name)
        key = "manifest_id, listing_id" if name.endswith("_listing") else "manifest_id"
        connection.register("archived_manifest", archived)
        try:
            overlay = market_snapshots.overlay(pending, "archived_manifest", key)
            result[name] = connection.sql(overlay).to_arrow_table()
        finally:
            connection.unregister("archived_manifest")
    for name, table in result.items():
        result[name] = table.sort_by([(field.name, "ascending") for field in table.schema])
    return result


def market_of(calendar: str) -> str:
    """A market profile calendar's market: the ISO 10383 MIC its id names first, so XNYS_XNAS (or
    XNAS+XNYS, as older profiles join them) is XNYS (XNAS)."""
    return re.split("[_+]", calendar)[0]


def _record_admission_summary(
    workspace_id: str, providers: Sequence[str], attrs: dict[str, Any], started: int
) -> None:
    """Record the admission with the full provider list bound to its ledger event."""
    body = canonical(providers)
    history.record(
        "admission",
        ("workspace", workspace_id),
        attrs | {"provider": {"count": len(providers), "digest": digest(body)}},
        text=body.decode(),
        version=ADMISSION_SUMMARY_TEXT_VERSION,
        phase="completed",
        started_us=started,
        node="market_data_ops",
    )


def admit(database: Path, workspace_id: str) -> dict[str, Any] | None:
    """Publish every market row the workspace in `database` holds (`publish`, whole), read from
    the file opened read-only, which it leaves as it is, journal included; None with no Host
    history or no market database."""
    port = history.store()
    if port is None or not database.is_file():
        return None
    release_workspace_database(database)  # an instance of the file this process keeps open
    with closing(open_workspace_database(database, read_only=True)) as connection:
        return publish(database, connection, workspace_id, whole=True, emptying=False)


def _selection_snapshot(port: StorePort) -> int:
    with storage.cursor(port.lake) as lake:
        return storage.first(lake.execute("SELECT max(snapshot_id) FROM lake.snapshots()"))[0]


def _journal_head(connection: Any) -> int | None:
    if (
        storage.first(
            connection.execute(
                "SELECT 1 FROM duckdb_tables() WHERE database_name = current_database()"
                " AND table_name = ?",
                [JOURNAL],
            )
        )
        is None
    ):
        return None
    return storage.first(connection.execute(f"SELECT max(seq) FROM {JOURNAL}"))[0]


def publish_pending(database: Path, workspace_id: str) -> dict[str, Any] | None:
    """The Host's open: publish what the writers of the workspace in `database` journaled and
    world has not published (`publish`), a stage's writes committed before a crash or writes made
    outside a Host since its last publish. The file is opened read-only to find them and writable
    only when the journal holds rows, which the publish then empties; a workspace this machine's
    log has not published is published whole from the read-only connection, journal left. One
    holding bodies with no published selection (`_bodies_unselected`) is published whole from a
    writable connection, its version index installed if missing: its selection then references
    every body and the copies leave the file, in the transaction that places them. None with no
    Host history, no market database or nothing to publish."""
    if history.store() is None or not database.is_file():
        return None
    with closing(open_workspace_database(database, read_only=True)) as connection:
        held = storage.first(
            connection.execute(
                "SELECT count(*) FROM duckdb_tables() WHERE database_name = current_database()"
                " AND table_name = ?",
                [JOURNAL],
            )
        )[0]
        moving = _bodies_unselected(connection)
        if not moving and not (
            held and storage.first(connection.execute(f"SELECT 1 FROM {JOURNAL} LIMIT 1"))
        ):
            if published(workspace_id, dataset_of(database)):
                return None
            return publish(database, connection, workspace_id, whole=True, emptying=False)
    with closing(open_workspace_database(database, read_only=False)) as connection:
        if moving and not market_snapshots.enabled(connection):
            market_snapshots.install(connection)
        return publish(database, connection, workspace_id, whole=moving)


def _bodies_unselected(connection: Any) -> bool:
    """Whether the workspace holds market bodies with no published selection to reference them
    instead: one published whole from its file left as it was (`admit`), one written back to
    move it (`carry_workspace`), or one with no version index yet. Its next writable whole
    publish selects them and drops the copies (`publish`)."""
    held = storage.first(
        connection.execute(
            "SELECT coalesce(list(table_name), []) FROM duckdb_tables()"
            " WHERE database_name = current_database() AND schema_name = 'main'"
        )
    )[0]
    return not market_snapshots.anchored(connection) and any(
        storage.first(connection.execute(f"SELECT 1 FROM {table} LIMIT 1")) is not None
        for table in DELTA_TABLES
        if table in held
    )


def published(workspace_id: str, dataset: str = DATASET) -> bool:
    """Whether this machine's log records a market publish of the workspace, of its lists' store
    or of its asked names' (`dataset_of`)."""
    return bool(
        _log_rows(
            "SELECT 1 FROM event WHERE type = 'admission' AND subject_id = ?"
            " AND json_extract(attrs, '$.dataset') = ? LIMIT 1",
            (workspace_id, dataset),
        )
    )


def dataset_of(database: Path) -> str:
    """What a publish of a workspace's market store is recorded as. Each of its two stores has a
    journal and a first publish of its own."""
    return ASKED_NAMES if database.name == ASKED_NAMES_DATABASE_FILENAME else DATASET


JOURNAL: Final = "market_delta"
"""The workspace's journal of unpublished market writes (duckdb.MARKET_DELTA)."""
JOURNAL_KINDS: Final = frozenset({"bars", "actions", "reference", "universe"})
"""What a journal row names: raw bars or adjusted closes (world's bars), corporate actions, a
market profile's listings, symbols and manifests, or its universe bootstrap and membership
journal."""
MARKET_KINDS: Final = frozenset({"bars", "actions", "reference"})
"""The journal kinds whose rows the market batches publish (`_admit`); a profile's universe
(`_admit_universe_contents`) follows its reference and universe rows, the revision facts
(`_revisions`) its bars and actions."""


def publish(
    database: Path,
    connection: Any,
    workspace_id: str,
    *,
    whole: bool = False,
    emptying: bool = True,
) -> dict[str, Any] | None:
    """Publish into world, as `workspace_id`'s and in one catalog transaction, the market rows
    of the workspace in `database` its writers journaled (JOURNAL), then empty the journal
    through the last row it took. The rows are read through `connection`, an open connection of
    the file, as Arrow, only those the journal names (`_delta`); each batch is judged once
    (StorePort.publish) and dated by its writer's observed time. A crash before the catalog
    commits leaves the journal for the next publish; one after, before the journal is emptied,
    publishes the same rows again, each judged `same`, which takes no snapshot. `whole`
    publishes every row the tables hold, as does the first publish of a workspace this machine's
    log has none of (`published`): a new workspace's first, or one copied from another
    machine. `emptying` False leaves the journal, for a file the publish only reads (`admit`).
    The rows each world table took,
    those StorePort dropped and the later writes of held values it recorded; None when nothing
    was published: no Host history, no market tables, or no journal row. Refused by name: a
    market whose calendars disagree, and as StorePort refuses.

    The asked names' store (`dataset_of`) publishes its companies, bars and actions alone, each
    company under a world listing of its own (`asked_listing`): a list that holds the company too
    reads its own rows, never a day or a correction that a question brought."""
    port, dataset = history.store(), dataset_of(database)
    if port is None:
        return None
    held = set(
        storage.first(
            connection.execute(
                "SELECT list(table_name) FROM duckdb_tables() WHERE database_name ="
                " current_database()"
            )
        )[0]
        or ()
    )
    if not held >= set(TABLES):
        return None
    through = (
        storage.first(connection.execute(f"SELECT max(seq) FROM {JOURNAL}"))[0]
        if JOURNAL in held
        else None
    )
    whole = whole or not published(workspace_id, dataset)
    if through is None and not whole:
        return None
    snapshots = emptying and market_snapshots.VERSIONS in held
    # A writable whole publish selects every row, so every body it references leaves the file.
    moving = whole and snapshots
    versions: dict[str, list[Any]] = {}

    def remember(table: str, rows: Any) -> None:
        versions.setdefault(table, []).append(rows)

    if market_snapshots.VERSIONS in held and market_snapshots.anchored(connection):
        market_snapshots.bind_pending_reads(connection, database, port.root, live=True)
    started = port.log.clock()
    universe_manifests, universe_stage = [], {}
    with port.writing() as lake:  # one publish at a time: its attached rows have one name
        run = lake.execute
        try:
            kinds, scopes, observed, days = _delta(lake, connection, None if whole else through)
            if dataset == ASKED_NAMES:
                run(f"DELETE FROM {WORKSPACE}.provider_symbol_mapping").complete()
                for table in ("listing", *DELTA_TABLES):
                    run(
                        f"UPDATE {WORKSPACE}.{table} SET listing_id = '{_ASKED}' || listing_id"
                    ).complete()
                observed = {_ASKED + listing: at for listing, at in observed.items()}
            providers = _register(run)
            if dataset == ASKED_NAMES:
                history.define(
                    "provider", ASKED_ALIAS, "The symbol of a company that was asked about."
                )
            with port.admitting():  # one catalog snapshot holds every batch this publish makes
                admitted = (
                    _admit(
                        port,
                        lake,
                        providers,
                        observed,
                        days,
                        capture_versions=remember if snapshots else None,
                        display=ASKED_ALIAS if dataset == ASKED_NAMES else DISPLAY_ALIAS,
                    )
                    if kinds & MARKET_KINDS
                    else {"rows": {}}
                )
                if dataset == DATASET and kinds & {"reference", "universe"}:
                    universe_manifests, universe_stage = _admit_universe_contents(
                        database, workspace_id, connection, scopes
                    )
                if dataset == DATASET and kinds & {"bars", "actions"}:
                    _revisions(port, lake, workspace_id)
        finally:
            for drop in DROPS:
                run(drop).complete()
            run(f"DETACH DATABASE IF EXISTS {WORKSPACE}").complete()
    _record_admission_summary(
        workspace_id,
        sorted(providers),
        {"dataset": dataset, "journal": through} | admitted,
        started,
    )
    history.flush()
    if (universe_manifests or universe_stage) and emptying:
        _retire_universe_stage(connection, workspace_id, universe_manifests, universe_stage)
    if (through is not None or moving) and emptying and versions:
        _place_selection(
            port,
            database,
            connection,
            versions,
            through,
            moving=moving,
            snapshot=_selection_snapshot(port),
        )
    elif through is not None and emptying:
        connection.execute(f"DELETE FROM {JOURNAL} WHERE seq <= ?", [through])
    return admitted


def _place_selection(
    port: StorePort,
    database: Path,
    connection: Any,
    versions: Mapping[str, Sequence[Any]],
    through: int | None,
    *,
    moving: bool,
    snapshot: int,
) -> None:
    """Commit the workspace selection, remove only covered bodies and empty its journal."""
    names = dict(
        port.log.read(
            "SELECT definition_id, name FROM definition_lineage WHERE family = 'provider'"
        )
    )
    with storage.transaction(connection):
        market_snapshots.place_versions(
            connection,
            database,
            versions,
            names,
            asked_listing if dataset_of(database) == ASKED_NAMES else world_listing,
            snapshot,
            port.log.clock(),
        )
        for table in DELTA_TABLES:
            kind, date_column = DELTA[table]
            physical = market_snapshots.pending_table(database, table)
            version = "corporate_action" if kind == "actions" else "raw_bar"
            action = " AND p.action_kind = v.action_key" if kind == "actions" else ""
            journaled = (
                ""
                if moving
                else f" AND EXISTS (SELECT 1 FROM {JOURNAL} d WHERE d.seq <= ? AND d.kind = ?"
                " AND p.listing_id = d.listing_id AND p.provider = d.provider"
                f" AND p.{date_column} = d.day)"
            )
            connection.execute(
                f"DELETE FROM {physical} p USING {market_snapshots.VERSIONS} v"
                " WHERE v.world_table = ? AND p.listing_id = v.listing_id"
                f" AND p.provider = v.provider AND p.{date_column} = v.day{action}{journaled}",
                [version] if moving else [version, through, kind],
            )
        if through is not None:
            connection.execute(f"DELETE FROM {JOURNAL} WHERE seq <= ?", [through])


DELTA_TABLES: Final = (
    "raw_daily_bar_current",
    "provider_adjusted_close_current",
    "corporate_action_current",
)
"""The tables a journal row names rows of by their exact key, in DELTA's order."""
DELTA: Final = dict(
    zip(
        DELTA_TABLES,
        (("bars", "session_date"), ("bars", "session_date"), ("actions", "effective_date")),
        strict=True,
    )
)
"""The tables a journal row names rows of by their exact key, listing, provider and day: with
its kind and their date column."""
DELTA_READS: Final = (
    "listing",
    "provider_symbol_mapping",
    "market_profile",
    "raw_daily_bar_current",
    "provider_adjusted_close_current",
    "corporate_action_current",
    "bar_revision",
    "corporate_action_revision",
)
"""The tables `_delta` reads into WORKSPACE, one statement each: TABLES' first six, then the
revision tables."""
REVISED: Final = {"bar_revision": "bars", "corporate_action_revision": "actions"}
"""The revision tables a journal row names rows of by their `revision_id`: with its kind."""
OBSERVED_US: Final = "_observed_us"
"""The column a published provider symbol mapping carries: when its journal rows observed it."""


def _delta(
    lake: Any, connection: Any, through: int | None
) -> tuple[set[str], list[str] | None, dict[str, int], dict[date, int] | None]:
    """Fill WORKSPACE, an in-memory database on the catalog session, with the workspace's market
    tables holding only the rows the journal names through `through`, read through `connection`
    as Arrow: the bars, adjusted closes and actions of its exact keys, the revisions of its ids,
    the listings it names or whose profile it names whole, the provider symbol mappings of its
    exact keys or of a profile it names whole, each with its journal rows' latest observed time
    (OBSERVED_US), and every market profile; every row when `through` is None. Its kinds, the
    profiles it scopes (None: every one), each named listing's latest observed time in
    microseconds, its own row's where the journal names it, else its profile's, and each bar or
    action day's earliest (None: every day, as a whole publish). A mapping's time is its exact
    key's where the journal names it, else its profile's."""
    journal = "" if through is None else f"(SELECT * FROM {JOURNAL} WHERE seq <= {int(through)})"
    queries: dict[str, str] = {name: f"SELECT * FROM {name}" for name in DELTA_READS[:6]}
    queries.update(
        (name, f"SELECT {', '.join(columns)} FROM {name}")
        for name, (_, columns) in REVISIONS.items()
    )
    queries["provider_symbol_mapping"] = (
        f"SELECT *, NULL::BIGINT AS {OBSERVED_US} FROM provider_symbol_mapping"
    )
    kinds, scopes, observed, days = set(JOURNAL_KINDS), None, {}, None
    if journal:
        named_kinds, scopes = storage.first(
            connection.execute(
                "SELECT list(DISTINCT kind),"
                f" coalesce(list(DISTINCT scope ORDER BY scope) FILTER (scope IS NOT NULL), [])"
                f" FROM {journal}"
            )
        )
        kinds = set(named_kinds)
        whole = (
            "SELECT l.listing_id, NULL::VARCHAR AS provider, NULL::DATE AS day, d.kind,"
            f" d.observed_at, true AS whole FROM listing l JOIN {journal} d"
            " ON d.scope = l.market_profile_id AND d.listing_id IS NULL"
        )
        keyed = (
            f"SELECT listing_id, provider, day, kind, observed_at, false AS whole FROM {journal}"
            " WHERE listing_id IS NOT NULL"
        )
        for table, (kind, column) in DELTA.items():
            queries[table] += (
                f" t WHERE EXISTS (SELECT 1 FROM {journal} d WHERE d.kind = '{kind}'"
                " AND d.listing_id = t.listing_id AND d.provider = t.provider"
                f" AND d.day = t.{column})"
            )
        for table, kind in REVISED.items():
            queries[table] += (
                f" WHERE revision_id IN (SELECT revision_id FROM {journal}"
                f" WHERE kind = '{kind}' AND revision_id IS NOT NULL)"
            )
        queries["listing"] += (
            f" WHERE listing_id IN (SELECT listing_id FROM ({keyed} UNION ALL {whole}))"
        )
        queries["provider_symbol_mapping"] = (  # its exact key's time, or its profile's whole
            "SELECT t.*, epoch_us(coalesce(max(d.observed_at) FILTER (NOT d.whole),"
            f" max(d.observed_at))) AS {OBSERVED_US} FROM"
            f" provider_symbol_mapping t JOIN (SELECT * FROM ({keyed}) WHERE provider IS NOT NULL"
            f" UNION ALL {whole}) d ON d.kind = 'reference' AND d.listing_id = t.listing_id"
            " AND (d.provider IS NULL OR d.provider = t.provider AND d.day = t.effective_from)"
            " GROUP BY ALL"
        )
        listed, times = storage.first(
            connection.execute(
                "SELECT coalesce(list(listing_id), []), coalesce(list(us), []) FROM (SELECT"
                " listing_id,"
                " epoch_us(coalesce(max(observed_at) FILTER (kind = 'reference' AND provider"
                " IS NULL"
                " AND NOT whole), max(observed_at) FILTER (kind = 'reference'), max(observed_at)))"
                f" AS us FROM ({keyed} UNION ALL {whole}) GROUP BY ALL)"
            )
        )
        observed = dict(zip(listed, times, strict=True))
        dated, firsts = storage.first(
            connection.execute(
                "SELECT coalesce(list(day), []), coalesce(list(us), []) FROM (SELECT day,"
                f" epoch_us(min(observed_at)) AS us FROM {journal} WHERE day IS NOT NULL"
                " AND kind IN ('bars', 'actions') GROUP BY ALL)"
            )
        )
        days = dict(zip(dated, firsts, strict=True))
    lake.execute(f"ATTACH ':memory:' AS {WORKSPACE}").complete()
    for table in DELTA_READS:  # one read per table
        lake.register("delta_rows", connection.sql(queries[table]).to_arrow_table())
        try:
            lake.execute(f"CREATE TABLE {WORKSPACE}.{table} AS FROM delta_rows").complete()
        finally:
            lake.unregister("delta_rows")
    return kinds, scopes, observed, days


def _sector_change_mark(rows: Any) -> str:
    """Mark the typed row multiset, including every copy of a repeated row."""
    from alphalattice.capabilities.domain_contracts import arrow_identity  # lazy: pyarrow

    keys = [(name, "ascending") for name in rows.column_names]
    ordered = rows.sort_by(keys).replace_schema_metadata(None)
    return "arrow-rows-v1:" + arrow_identity.arrow_ipc_table_change_hash(ordered)


def admit_sectors(database: Path, workspace_id: str) -> dict[str, Any] | None:
    """Admit a workspace's legacy sector classifications after its market listings.

    Read the source once, as Arrow through a connection of its own file. Copy it to the lake
    only when its typed row multiset differs from the last admission.
    """
    port = history.store()
    if port is None or not database.is_file():
        return None
    tables = {
        "current": "sector_classification_current",
        "revision": "sector_classification_revision",
    }
    with closing(open_workspace_database(database, read_only=True)) as connection:
        present = {table for table in tables.values() if table_columns(connection, table)}
        if tables["current"] not in present:
            return None
        source_rows = {
            name: connection.sql(f"FROM {table}").to_arrow_table()
            for name, table in tables.items()
            if table in present
        }
    marks = {
        name: _sector_change_mark(source_rows[name]) if name in source_rows else None
        for name in tables
    }
    last = port.log.read(
        "SELECT json_extract(attrs, '$.marks') FROM event WHERE type = 'admission'"
        " AND subject_id = ? AND json_extract(attrs, '$.dataset') = ?"
        " ORDER BY seq DESC LIMIT 1",
        (workspace_id, "sector"),
    )
    if last and json.loads(last[0][0]) == marks:
        return None
    revision_columns = (
        set(source_rows["revision"].column_names) if "revision" in source_rows else set()
    )
    forward = {"effective_session", "prior_sector_name", "sector_name"} <= revision_columns

    with port.writing() as lake:
        run = lake.execute
        run(f"ATTACH ':memory:' AS {WORKSPACE}").complete()
        try:
            for name, rows in source_rows.items():
                lake.register("sector_rows", rows)
                try:
                    run(f"CREATE TABLE {WORKSPACE}.{tables[name]} AS FROM sector_rows").complete()
                finally:
                    lake.unregister("sector_rows")
            started = port.log.clock()
            providers = sorted(
                source_rows["current"]["provider"].unique().to_numpy(zero_copy_only=False)
            )
            rows = 0
            dropped: dict[str, int] = {}
            for provider in providers:
                history.define(
                    "provider", provider, f"The {provider} market data provider, as 0.2.7 named it."
                )
                history.define(
                    "sector_scheme", provider, f"The sector classification supplied by {provider}."
                )
                scheme = port.log.require_lineage("sector_scheme", provider)
                alias = port.log.lineage("provider", LISTING_ALIAS)
                prior = (
                    "(SELECT arg_min(r.prior_sector_name, r.effective_session)"
                    f" FROM {WORKSPACE}.sector_classification_revision r"
                    " WHERE r.listing_id = c.listing_id AND r.provider = c.provider"
                    " AND r.effective_session IS NOT NULL)"
                    if forward
                    else "NULL"
                )
                changed = (
                    " UNION ALL SELECT a.listing_id, r.effective_session AS valid_from,"
                    " r.sector_name AS sector_code"
                    f" FROM {WORKSPACE}.sector_classification_revision r"
                    " JOIN lake.world.provider_symbol a ON a.symbol = r.listing_id"
                    " AND a.provider_id = ?"
                    " WHERE r.provider = ? AND r.effective_session IS NOT NULL"
                    " AND r.sector_name IS NOT NULL"
                    " QUALIFY row_number() OVER (PARTITION BY a.listing_id, r.effective_session"
                    " ORDER BY r.retrieved_at DESC) = 1"
                    if forward
                    else ""
                )
                params = [alias, provider, *([alias, provider] if forward else []), scheme]
                batch = lake.sql(
                    "WITH facts AS (SELECT a.listing_id, min(l.first_session) AS valid_from,"
                    f" coalesce({prior}, c.sector_name) AS sector_code"
                    f" FROM {WORKSPACE}.sector_classification_current c"
                    " JOIN lake.world.provider_symbol a ON a.symbol = c.listing_id"
                    " AND a.provider_id = ?"
                    " JOIN lake.world.listing l ON l.listing_id = a.listing_id"
                    f" WHERE c.provider = ? GROUP BY ALL{changed})"
                    " SELECT ? AS scheme_id, listing_id,"
                    " strftime(valid_from, '%Y-%m-%d') AS valid_from,"
                    " strftime(lead(valid_from) OVER (PARTITION BY listing_id ORDER BY valid_from)"
                    " - INTERVAL 1 DAY, '%Y-%m-%d') AS valid_to,"
                    " sector_code FROM facts ORDER BY listing_id, valid_from",
                    params=params,
                ).to_arrow_table()
                expected = storage.first(
                    run(
                        f"SELECT count(*) FROM {WORKSPACE}.sector_classification_current"
                        " WHERE provider = ?",
                        [provider],
                    )
                )[0]
                pc = import_module("pyarrow.compute")  # lazy: the optional data extra

                if len(pc.unique(batch["listing_id"])) != expected:
                    raise DataError(
                        "a sector classification has no admitted market listing;"
                        " admit its market data first",
                        code="market_data.sector_listing_missing",
                    )
                if batch.num_rows:
                    with stage(
                        port.root,
                        "sector",
                        port.log.require_lineage("provider", provider),
                        batch,
                        lag=MARKET_CLOSE,
                    ) as staged:
                        done = port.commit(staged)
                        rows += done.rows
                        for reason, count in done.dropped.items():
                            dropped[reason] = dropped.get(reason, 0) + count
            _record_admission_summary(
                workspace_id,
                providers,
                {"dataset": "sector", "marks": marks, "rows": {"sector": rows}}
                | ({"dropped": dropped} if dropped else {}),
                started,
            )
            return {"rows": {"sector": rows}}
        finally:
            run(f"DETACH {WORKSPACE}").complete()


def sector_map(
    listings: Sequence[str], *, session: date, cutoff_us: int, cursor: Any | None = None
) -> dict[str, str]:
    """The unambiguous listing classifications valid at a session and known by a cutoff."""
    port = history.store() if cursor is None else None
    if cursor is None and port is None:
        raise DataError(
            "the Host's sector catalog is not open", code="market_data.sector_catalog_unavailable"
        )
    if not listings:
        return {}
    if port is not None:
        with storage.cursor(port.lake) as own:
            return sector_map(listings, session=session, cutoff_us=cutoff_us, cursor=own)
    (found,) = storage.first(
        cursor.execute(
            "WITH choices AS (SELECT DISTINCT a.symbol, s.scheme_id, s.sector_code, s.valid_from"
            " FROM sector_asof(?) s JOIN provider_symbol_asof(?) a ON a.listing_id = s.listing_id"
            " WHERE a.provider_id = ? AND a.symbol IN (SELECT unnest(?))"
            " AND s.valid_from <= ? AND (s.valid_to IS NULL OR s.valid_to >= ?)),"
            " current AS (SELECT * FROM choices QUALIFY row_number() OVER"
            " (PARTITION BY symbol, scheme_id ORDER BY valid_from DESC) = 1)"
            " SELECT map(list(symbol ORDER BY symbol), list(code ORDER BY symbol)) FROM"
            " (SELECT symbol, min(sector_code) AS code FROM current GROUP BY symbol"
            " HAVING count(*) = 1)",
            [
                cutoff_us,
                LATEST,
                _lineage("provider", LISTING_ALIAS),
                list(listings),
                session,
                session,
            ],
        )
    )
    return found or {}


def sector_transitions(
    listings: Sequence[str], *, cutoff_us: int, cursor: Any
) -> tuple[SectorReclassification, ...]:
    """The changes in force for the selected listings among versions known at the cutoff."""
    if not listings:
        return ()
    with market_snapshots.records(
        cursor,
        "WITH facts AS (SELECT DISTINCT a.symbol, s.scheme_id, s.valid_from, s.sector_code"
        " FROM sector_asof(?) s JOIN provider_symbol_asof(?) a ON a.listing_id = s.listing_id"
        " WHERE a.provider_id = ? AND a.symbol IN (SELECT unnest(?))),"
        " changes AS (SELECT symbol, valid_from, sector_code,"
        " lag(sector_code) OVER (PARTITION BY symbol, scheme_id ORDER BY valid_from) AS prior"
        " FROM facts) SELECT symbol, valid_from, prior, sector_code FROM changes"
        " WHERE prior IS NOT NULL AND prior <> sector_code ORDER BY valid_from, symbol",
        [cutoff_us, LATEST, _lineage("provider", LISTING_ALIAS), list(listings)],
        lambda row: SectorReclassification(*row),
    ) as transitions:
        return tuple(transitions)


def _revisions(port: Any, lake: Any, workspace_id: str) -> None:
    """Retain each workspace's original journal row once, at its own observation time."""
    run = lake.execute
    for table in REVISION_TABLES:
        type_, columns = REVISIONS[table]
        history.define(
            "event_type",
            type_,
            f"One original {table} fact, with its original key and fields.",
            {
                "work": False,
                "subject": table,
                "required": list(columns),
                "text": "none",
                "durable": False,
            },
        )
        # Pass the key sets to each engine's JSON table function as whole SQL values.
        (ids,) = storage.first(
            run(f"SELECT to_json(coalesce(list(revision_id), [])) FROM {WORKSPACE}.{table}")
        )
        with port.log.reading() as log:
            held = log.execute(
                "SELECT json_group_array(subject_id) FROM event WHERE type = ? AND workspace_id = ?"
                " AND subject_id IN (SELECT value FROM json_each(?))",
                (type_, workspace_id, ids),
            ).fetchone()[0]
        rows = run(
            f"SELECT {', '.join('r.' + name for name in columns)}, epoch_us(r.observed_at)"
            f" FROM {WORKSPACE}.{table} r WHERE r.revision_id NOT IN"
            " (SELECT json_extract_string(value, '$') FROM json_each(?))"
            " ORDER BY r.observed_at, r.revision_id",
            [held],
        ).fetchall()
        for row in rows:
            attrs = {
                name: value.isoformat() if isinstance(value, date) else value
                for name, value in zip(columns, row[:-1], strict=True)
            }
            history.record_new(
                "SELECT 1 FROM event WHERE type = ? AND subject_id = ? AND workspace_id = ?",
                (type_, attrs["revision_id"], workspace_id),
                type_,
                (table, attrs["revision_id"]),
                attrs,
                occurred_us=row[-1],
                workspace=workspace_id,
                node="market_data_ops",
            )


def _register(run: Any) -> set[str]:
    """Register each provider the tables name, the aliases' and the calendar's, and the lag rule;
    returns the tables' providers."""
    w = WORKSPACE
    named = {
        row[0]
        for row in run(
            f"SELECT provider FROM {w}.market_profile UNION SELECT provider FROM"
            f" {w}.provider_symbol_mapping UNION SELECT provider FROM {w}.raw_daily_bar_current"
            f" UNION SELECT provider FROM {w}.corporate_action_current"
        ).fetchall()
    }
    for name in sorted(named):
        history.define("provider", name, f"The {name} market data provider, as 0.2.7 named it.")
    for name, text in PROVIDERS.items():
        history.define("provider", name, text)
    for (rule, _version), (text, spec) in LAG_RULES.items():
        history.define("lag_rule", rule, text, spec)
    return named


def _fill(lake: Any, table: str, columns: Mapping[str, Sequence[str]]) -> None:
    """Fill a new temp table with text columns, in the table's order, as one relation."""
    import pyarrow as pa  # lazy: the optional data extra, as DuckDB

    lake.register(
        "temp_rows", pa.table({name: pa.array(held, pa.string()) for name, held in columns.items()})
    )
    try:
        lake.execute(f"INSERT INTO temp.{table} FROM temp_rows").complete()
    finally:
        lake.unregister("temp_rows")


def _admit(
    port: Any,
    lake: Any,
    providers: set[str],
    observed: Mapping[str, int],
    days: Mapping[date, int] | None,
    *,
    capture_versions: Callable[[str, Any], None] | None = None,
    display: str = DISPLAY_ALIAS,
) -> dict[str, Any]:
    """Every table's batches in world's order, from the rows `_delta` read; the rows each world
    table took, those StorePort dropped by reason, and the later writes of held values it
    recorded. A listing's first session is the earliest of world's and the rows read, since no
    writer deletes a market row. A listing's row and its symbols are known at its own `observed`
    time, by 0.2.7 listing id, and a session at the earliest observation of the rows
    of its day (`days`; a day beyond them, of the calendar's reach, at the latest), where the
    journal names them."""
    run, w = lake.execute, WORKSPACE
    named = storage.first(run(f"SELECT coalesce(list(listing_id), []) FROM {w}.listing"))[0]
    run("CREATE OR REPLACE TEMP TABLE market_ids (old VARCHAR, new UUID)").complete()
    _fill(lake, "market_ids", {"old": named, "new": [world_listing(old) for old in named]})
    listings = run(
        "SELECT l.listing_id, l.mic, p.currency, p.calendar_id, p.provider,"
        " strftime(least(min(b.first), min(m.effective_from), min(a.effective_date),"
        " min(h.first)), '%Y-%m-%d'), any_value(h.name)"
        f" FROM {w}.listing l JOIN {w}.market_profile p USING (market_profile_id)"
        f" LEFT JOIN (SELECT listing_id, min(session_date) AS first FROM {w}.raw_daily_bar_current"
        " GROUP BY ALL) b USING (listing_id)"
        f" LEFT JOIN {w}.provider_symbol_mapping m USING (listing_id)"
        f" LEFT JOIN {w}.corporate_action_current a USING (listing_id)"
        " JOIN temp.market_ids i ON i.old = l.listing_id"
        " LEFT JOIN (SELECT listing_id, min(first_session) AS first, any_value(issuer_name) AS name"
        f" FROM {newest('listing')} WHERE NOT retracted GROUP BY ALL) h ON h.listing_id = i.new"
        " GROUP BY ALL ORDER BY l.listing_id"
    ).fetchall()
    dated = [row for row in listings if row[5] is not None]  # a listing with no row of any date
    ids = {row[0]: world_listing(row[0]) for row in dated}
    latest = max(observed.values(), default=None)
    provider_ids = {
        name: port.log.require_lineage("provider", name)
        for name in sorted(providers | PROVIDERS.keys() | {display})
    }
    run("CREATE OR REPLACE TEMP TABLE market_providers (name VARCHAR, id VARCHAR)").complete()
    names = sorted(providers)
    _fill(lake, "market_providers", {"name": names, "id": [provider_ids[n] for n in names]})
    rows: dict[str, int] = {}
    dropped: dict[str, int] = {}
    rewritten: dict[str, int] = {}

    def commit(table: str, provider: str, batch: Any, lag: Any) -> None:
        if not batch.num_rows:
            return
        selected = table in {"raw_bar", "corporate_action"} or (
            table == "provider_symbol" and provider not in {LISTING_ALIAS, display}
        )
        receive = partial(capture_versions, table) if capture_versions and selected else None
        if receive is None:
            done = port.publish(table, provider_ids[provider], batch, lag)
        else:
            done = port.publish(table, provider_ids[provider], batch, lag, capture_versions=receive)
        if done.rows:
            rows[table] = rows.get(table, 0) + done.rows
        for reason, count in done.dropped.items():
            dropped[reason] = dropped.get(reason, 0) + count
        if done.rewritten:
            rewritten[table] = rewritten.get(table, 0) + done.rewritten

    sessions = _sessions(run, dated, days, latest=latest)
    markets = {mic: port.market_id(mic, provider_ids[CALENDARS]) for mic in sessions}
    arrow = import_module("pyarrow")  # lazy: the optional data extra, only for admission
    for mic, batch in sessions.items():
        if batch is not None:
            table = batch.append_column("market_id", arrow.repeat(markets[mic], batch.num_rows))
            commit("session", CALENDARS, table, None)
    for provider, batch in _grouped(
        (
            row[4],
            {
                "listing_id": ids[row[0]],
                "market_id": markets[market_of(row[3])],
                "universe_class": row[1],
                "currency": row[2],
                "issuer_name": row[6],  # the name world holds stands (world_companies)
                "first_session": row[5],
            }
            | _known(observed.get(row[0], latest)),
        )
        for row in dated
    ).items():
        commit("listing", provider, _arrow(batch), MARKET_OBSERVED)
    for provider, batch in _symbols(run, dated, ids, provider_ids, observed, display).items():
        commit("provider_symbol", provider, _arrow(batch), MARKET_OBSERVED)
    for provider, batch in _bars(lake):
        commit("raw_bar", provider, batch, MARKET_CLOSE)
    for provider, batch in _grouped(_actions(run, dated)).items():
        commit("corporate_action", provider, _arrow(batch), MARKET_CLOSE)
    noted = {"dropped": dropped, "rewritten": rewritten}
    return {"rows": rows} | {name: counts for name, counts in noted.items() if counts}


def _us(at: datetime | date) -> int:
    """An instant in integer microseconds since the epoch, a date's its start; a naive instant
    is UTC, as stored."""
    if not isinstance(at, datetime):
        at = datetime(at.year, at.month, at.day)
    if at.tzinfo is None:
        at = at.replace(tzinfo=UTC)
    return (at - datetime.fromtimestamp(0, UTC)) // timedelta(microseconds=1)


def _known(observed_us: int | None) -> dict[str, int]:
    """A batch row's KNOWN column: its writer's observed time; none without one."""
    return {} if observed_us is None else {KNOWN: observed_us}


def _arrow(rows: list[dict[str, Any]]) -> Any:
    """A batch built row by row as the Arrow table StorePort stages."""
    import pyarrow as pa  # lazy: the optional data extra, as DuckDB

    return pa.table(as_columns(rows))


def _grouped(pairs: Iterable[tuple[str, dict[str, Any]]]) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = {}
    for provider, row in pairs:
        out.setdefault(provider, []).append(row)
    return out


def _sessions(
    run: Any, dated: list[tuple[Any, ...]], days: Mapping[date, int] | None, *, latest: int | None
) -> dict[str, Any]:
    """Each market's sessions over every valid date the tables hold, from every calendar its
    profiles name; with a delta publish's `days`, only those days and the calendar's reach past
    the last, since world holds the sessions between. Calendars disagreeing on a session are
    refused by name."""
    codes: dict[str, set[str]] = {}
    for _, _, _, calendar, *_ in dated:
        codes.setdefault(market_of(calendar), set()).update(re.split("[_+]", calendar))
    if not codes:
        return {}
    w = WORKSPACE
    first, last = storage.first(
        run(
            f"SELECT min(d), max(d) FROM (SELECT session_date AS d FROM {w}.raw_daily_bar_current"
            f" UNION ALL SELECT effective_date FROM {w}.corporate_action_current UNION ALL SELECT"
            f" effective_from FROM {w}.provider_symbol_mapping UNION ALL SELECT effective_to FROM"
            f" {w}.provider_symbol_mapping)"
        )
    )
    if first is None:  # rows of no date: their markets' sessions are world's already
        return dict.fromkeys(sorted(codes))
    get_calendar = import_module("exchange_calendars").get_calendar  # lazy: untyped calendars
    calendar_version = dict(package_versions(("exchange-calendars",)))["exchange-calendars"]
    arrow = import_module("pyarrow")  # lazy: the optional data extra
    pc = import_module("pyarrow.compute")  # lazy: the optional data extra
    timestamp = arrow.timestamp("us", "UTC")
    full_day = arrow.scalar(FULL_DAY, type=arrow.duration("us"))
    observed = arrow.array(list(days) if days is not None else [], type=arrow.date32())
    times = arrow.array(list(days.values()) if days is not None else [], type=arrow.int64())
    reach = max(days.values(), default=None) if days is not None else None
    start, end = first, last + CALENDAR_REACH
    clocks = {}
    for market, named in codes.items():
        schedule = None
        for code in sorted(named):
            clock = get_calendar(code, start=start, end=end).schedule
            candidate = arrow.table(
                {
                    "session_date": arrow.array(clock.index).cast(arrow.date32()),
                    "open_utc": arrow.array(clock["open"]).cast(timestamp, safe=False),
                    "close_utc": arrow.array(clock["close"]).cast(timestamp, safe=False),
                }
            )
            if schedule is None:
                schedule = candidate
                continue
            overlap = pc.index_in(candidate["session_date"], value_set=schedule["session_date"])
            prior = schedule.take(overlap)
            changed = candidate.filter(
                pc.or_(
                    pc.not_equal(prior["open_utc"], candidate["open_utc"]),
                    pc.not_equal(prior["close_utc"], candidate["close_utc"]),
                )
            )
            if changed.num_rows:
                day = changed["session_date"][0].as_py()
                raise DataError(
                    f"the calendars {', '.join(sorted(named))} of market {market} disagree"
                    f" on {day}; give its profiles calendars that agree, then open the"
                    " workspace again",
                    code="market_data.market_calendar_ambiguous",
                )
            schedule = arrow.concat_tables((schedule, candidate.filter(pc.is_null(overlap))))
        schedule = schedule.sort_by("session_date")
        known = None
        if days is not None:
            selected = pc.index_in(schedule["session_date"], value_set=observed)
            keep = pc.or_(pc.is_valid(selected), pc.greater(schedule["session_date"], last))
            schedule = schedule.filter(keep)
            if reach is not None:
                known = pc.fill_null(pc.take(times, selected.filter(keep)), reach)
        elif latest is not None:
            known = arrow.repeat(latest, schedule.num_rows)
        half_day = pc.less(pc.subtract(schedule["close_utc"], schedule["open_utc"]), full_day)
        session_date = schedule["session_date"].cast(arrow.string())
        schedule = schedule.set_column(0, "session_date", session_date)
        schedule = schedule.append_column("half_day", half_day)
        schedule = schedule.append_column(
            "calendar_origin", arrow.repeat("exchange_calendars", schedule.num_rows)
        )
        schedule = schedule.append_column(
            "calendar_version", arrow.repeat(calendar_version, schedule.num_rows)
        )
        clocks[market] = schedule if known is None else schedule.append_column(KNOWN, known)
    return dict(sorted(clocks.items()))


def _symbols(
    run: Any,
    dated: list[tuple[Any, ...]],
    ids: Mapping[str, str],
    providers: Mapping[str, str],
    observed: Mapping[str, int],
    display: str,
) -> dict[str, list[dict[str, Any]]]:
    """Each provider's symbol rows, an interval with an end as one row, which StorePort writes as
    its two versions, carrying the source's lifecycle state; an alias keeps the valid_from it
    was first admitted with, so it is never doubled. A mapping is known at its own journal rows'
    time (OBSERVED_US), an alias at its listing's `observed` time, where the journal names one."""
    latest = max(observed.values(), default=None)
    held = run(
        "SELECT provider_id, CAST(listing_id AS VARCHAR), min(valid_from)::VARCHAR"
        " FROM lake.world.provider_symbol GROUP BY ALL"
    ).fetchall()
    aliases = {(provider, listing): valid for provider, listing, valid in held}
    out: dict[str, list[dict[str, Any]]] = {}
    for listing, provider, symbol, start, end, state, known in run(
        "SELECT listing_id, provider, provider_symbol, strftime(effective_from, '%Y-%m-%d'),"
        f" strftime(effective_to, '%Y-%m-%d'), lifecycle_state, {OBSERVED_US}"
        f" FROM {WORKSPACE}.provider_symbol_mapping"
        " ORDER BY listing_id, provider, effective_from"
    ).fetchall():
        if listing in ids:
            row = {"listing_id": ids[listing], "symbol": symbol, "valid_from": start}
            row |= {"valid_to": end, "lifecycle_state": state}
            at = observed.get(listing, latest) if known is None else known
            out.setdefault(provider, []).append(row | _known(at))
    shown = dict(run(f"SELECT listing_id, display_symbol FROM {WORKSPACE}.listing").fetchall())
    for listing, _, _, _, _, first, _ in dated:
        for alias, symbol in ((LISTING_ALIAS, listing), (display, shown[listing])):
            valid = aliases.get((providers[alias], ids[listing]), first)
            row = {"listing_id": ids[listing], "symbol": symbol, "valid_from": valid}
            row |= {"valid_to": None}
            out.setdefault(alias, []).append(row | _known(observed.get(listing, latest)))
    return out


def _bars(lake: Any) -> Iterator[tuple[str, Any]]:
    """Each provider's bars the publish read, with the provider's adjusted close, their source's
    last write and, as KNOWN, that write's time, in whole years of at most ADMISSION_ROWS bars, as
    DuckDB's Arrow result; StorePort judges them against world's newest version of their key."""
    w = WORKSPACE
    lake.execute(
        "CREATE OR REPLACE TEMP TABLE market_bars AS SELECT r.provider,"
        " CAST(i.new AS VARCHAR) AS listing_id, r.session_date, r.open, r.high, r.low, r.close,"
        " CAST(r.volume AS DOUBLE) AS volume, a.adjusted_close,"
        " r.payload_hash AS source_payload_digest,"
        f" {_WRITTEN.format('greatest(r.observed_at, a.updated_at)')} AS source_observed_at,"
        f" epoch_us(greatest(r.observed_at, a.updated_at)) AS {KNOWN}"
        f" FROM {w}.raw_daily_bar_current r LEFT JOIN {w}.provider_adjusted_close_current a"
        " USING (listing_id, provider, session_date)"
        " JOIN temp.market_ids i ON i.old = r.listing_id"
        " JOIN temp.market_providers v ON v.name = r.provider"
    ).complete()
    years = lake.execute(
        "SELECT provider, year(session_date), count(*) FROM temp.market_bars GROUP BY ALL"
        " ORDER BY ALL"
    ).fetchall()
    for provider, first, last in admissions(years):
        rows = lake.sql(
            "SELECT * EXCLUDE (provider, session_date),"
            " strftime(session_date, '%Y-%m-%d') AS session_date FROM temp.market_bars"
            " WHERE provider = ? AND year(session_date) BETWEEN ? AND ? ORDER BY ALL",
            params=[provider, first, last],
        ).to_arrow_table()
        yield provider, rows


def admissions(
    years: Iterable[tuple[str, int, int]], bound: int = ADMISSION_ROWS
) -> list[tuple[str, int, int]]:
    """Each admission of bars, as its provider and first and last year, from each provider's bars
    by year in order: consecutive whole years while their bars stay within `bound`, a year over
    it alone."""
    groups: list[tuple[str, int, int, int]] = []
    for provider, year, count in years:
        if groups and groups[-1][0] == provider and groups[-1][3] + count <= bound:
            groups[-1] = (provider, groups[-1][1], year, groups[-1][3] + count)
        else:
            groups.append((provider, year, year, count))
    return [(provider, first, last) for provider, first, last, _ in groups]


def _actions(run: Any, dated: list[tuple[Any, ...]]) -> Iterator[tuple[str, dict[str, Any]]]:
    """Each corporate action the publish read, a retracted one as its withdrawal, known (KNOWN)
    at its source's last write; StorePort judges them against world's newest version of their
    key."""
    currency = {row[0]: row[2] for row in dated}
    for action in run(
        "SELECT c.listing_id, c.provider, strftime(c.effective_date, '%Y-%m-%d'), c.action_kind,"
        " c.new_shares_per_old_share, c.cash_amount, c.provisional, c.provenance, c.status,"
        f" {_WRITTEN.format('c.observed_at')}, c.payload_hash, CAST(i.new AS VARCHAR),"
        " epoch_us(c.observed_at)"
        f" FROM {WORKSPACE}.corporate_action_current c"
        " JOIN temp.market_ids i ON i.old = c.listing_id"
        " JOIN temp.market_providers v ON v.name = c.provider"
        " ORDER BY ALL"
    ).fetchall():
        yield (
            action[1],
            world_action(
                action[:10], action[11], currency[action[0]], source_payload_digest=action[10]
            )
            | _known(action[12]),
        )


def world_action(
    action: Sequence[Any],
    listing_id: str,
    currency: str | None,
    *,
    source_payload_digest: str | None,
) -> dict[str, Any]:
    """One 0.2.7 action, as (listing, provider, date, kind, ratio, amount, provisional,
    provenance, status, its last write), as the world row of `listing_id`: its amount in the
    profile's `currency`, and a retracted one withdrawing its key. Refused by name: a kind world
    does not name."""
    _, _, day, kind, ratio, amount, provisional, provenance, status, written = action
    if kind not in KINDS:
        raise DataError(
            f"0.2.7 holds a {kind} action, a kind world does not name; open the workspace with"
            " the build that names it",
            code="market_data.action_kind_unknown",
        )
    return {
        "listing_id": listing_id,
        "effective_date": day,
        "kind": KINDS[kind],
        "action_id": kind,
        "ratio": ratio,
        "amount": amount,
        "currency": None if amount is None else currency,
        "provisional": provisional,
        "provenance": provenance,
        "retracted": status == "RETRACTED",
        "source_observed_at": written,
        "source_payload_digest": source_payload_digest,
    }
