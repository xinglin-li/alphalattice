"""Market value reads from world: the session that serves them, and 0.2.7's market tables as
world's as-of reads, in 0.2.7's names and columns.

World is the one store of committed market truth, and serves every market read (`reading`) of
a workspace published into it but those of a market data update (`writing`), a stage writing the
workspace: the stage's reads take the workspace's own tables, its write buffer, and when its
outermost update ends the Host publishes what its writers journaled (world.publish). Nothing a
stage wrote is read outside it before then. A workspace this machine's log records no publish of,
and a process with no catalog to read, read the workspace's tables.
A world read runs on `session`: in the Host a cursor on its StorePort's session, and in any other
process the data root's catalog attached read-only (`reading_session`, without the log), opened
once. DuckDB never opens the log: the facts a read takes from it come through Python's sqlite3,
the Host's own connection or a read-only one (`_log_rows`), so a process opens the file with one
SQLite library, whose locks no second library's closing descriptor releases.
Each relation reads world as of a cutoff in microseconds: a selection's, or `LATEST`, all that is
known. A listing is named by its 0.2.7 id, which world keeps as its alias (world.LISTING_ALIAS),
and a provider by its lineage's name.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import closing, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Final

import numpy as np
import pyarrow as pa
from numpy.typing import NDArray

from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.domain_contracts.spans import span
from alphalattice.control.workspace_runtime.database import (
    ASKED_NAMES_DATABASE_FILENAME,
    WorkspaceDatabase,
    open_workspace_database,
    store_fingerprint,
)
from alphalattice.foundation.data_layer import history
from alphalattice.foundation.data_layer.history import catalog_session as session
from alphalattice.foundation.data_layer.history_runtime import (
    catalog_root,
    read_by_name,
    workspace_folder_key,
)
from alphalattice.foundation.data_layer.input_decisions import InputDecisions
from alphalattice.foundation.data_layer.list_updates import Dated, require_dated, undated
from alphalattice.foundation.data_layer.panels import Panels, SealedPanel
from alphalattice.foundation.data_layer.root import WorldCatalog, data_root, world_table_ids
from alphalattice.foundation.data_layer.store import newest
from alphalattice.foundation.market_data_ops.storage.list_work import ListWork
from alphalattice.kernel import storage
from alphalattice.kernel.identity import blake3_from_filename
from alphalattice.markets import Market

from . import corrections, market_snapshots, world
from .listing_ids import ASKED, world_listing
from .world import ASKED_ALIAS, DATASET, DISPLAY_ALIAS, LATEST, LISTING_ALIAS, _log_rows

if TYPE_CHECKING:
    from alphalattice.foundation.data_layer.inputs import FrozenInput

WORLD_CATALOG: Final = WorldCatalog()
MOMENTS: Final = 32
"""The most moments one read sees at once (`at_moments`), each a bit of a row's mark."""

_SHOWN: Final = (
    f"(SELECT definition_id FROM market_aliases WHERE name IN ('{DISPLAY_ALIAS}', '{ASKED_ALIAS}'))"
)
"""The aliases that hold the symbol a listing is shown under: a list's, or an asked name's."""
WORKSPACE: Final = {
    "bars": "raw_daily_bar_current",
    "adjusted": "provider_adjusted_close_current",
    "actions": "corporate_action_current",
    "action_evidence": "corporate_action_current",
    "mappings": "provider_symbol_mapping",
    "bar_revisions": "bar_revision",
    "action_revisions": "corporate_action_revision",
}
"""The workspace's own market tables, by the name a value read gives each relation."""
_UPDATES: ContextVar[Mapping[str, dict[str, Callable[[str], Any]]]] = ContextVar(
    "market_updates", default=MappingProxyType({})
)
"""The market data updates open in this context, a stage's own work, by their database's
resolved path: what the outermost of each publishes at its end, each dataset's publish, the
first an update of it named. Every thread starts with a context of its own, so a Host request or
another task reads world while a stage writes; a stage's worker threads only fetch from its
provider, and the stage applies and reads on its own thread."""
_served: set[tuple[str, history.Place]] = set()
"""The (catalog, resolved database's place) pairs world serves (`_serves`): a publish is never
undone, so a pair once found stays."""


class SettlementCalendar(Dated):
    """Read clearing sessions from the live catalog or as a frozen input knew them."""

    def settlement_days(
        self, of: Market, first: date, last: date, *, moment_us: int | None = None
    ) -> NDArray[np.datetime64]:
        """Read recorded clearing days, including sessions beyond the market's price bars."""
        require_dated(self.cutoff_us, (moment_us,))
        sessions, markets = newest("session"), newest("market")
        visible = "NOT s.retracted AND NOT m.retracted"
        if moment_us is not None:
            sessions, markets = _seen("session", (moment_us,)), _seen("market", (moment_us,))
            visible = "s.seen <> 0 AND m.seen <> 0"
        with session() as cursor:
            if cursor is None:
                raise DataError(
                    f"No recorded {of.id} settlement calendar covers {first} through {last}.",
                    code="data.snapshot_incomplete",
                )
            if moment_us is not None:
                _log_tables(cursor, "admission")
            rows = cursor.sql(
                f"SELECT s.session_date, s.half_day FROM {sessions} s"
                f" JOIN {markets} m USING (market_id)"
                f" WHERE m.mic = ? AND {visible}"
                " AND s.session_date BETWEEN ? AND ? ORDER BY s.session_date",
                params=(of.id, first, last + world.CALENDAR_REACH),
            ).to_arrow_table()
        days = (
            rows["session_date"].to_numpy(zero_copy_only=False).astype("datetime64[D]", copy=False)
        )
        half = rows["half_day"].to_numpy(zero_copy_only=False)
        clears = np.logical_not(half)
        for at in np.flatnonzero(half):
            clears[at] = bool(of.rule("half_day_settlement", days[at].item()))
        return days[clears]


def cutoff(at: datetime) -> int:
    """A reader's UTC instant in integer microseconds; legacy naive instants are UTC."""
    if at.tzinfo is None:
        at = at.replace(tzinfo=UTC)
    return (at.astimezone(UTC) - datetime(1970, 1, 1, tzinfo=UTC)) // timedelta(microseconds=1)


@contextmanager
def reading(
    database: Path, *, with_market_tables: bool = True, dated: bool = False
) -> Iterator[Any | None]:
    """A cursor on world for the market and sector reads of the workspace in `database`; None,
    and the workspace's own tables answer, inside an update of it this context opened
    (`writing`), with no catalog to read, and while world holds no publish of it (`_serves`). The
    cursor's statements share one transaction, so they see one catalog snapshot.
    Universe readers use their own log lookups and need none of the market relation tables.

    Raises:
        DataError: `data_layer.frozen_input_read_undated` for a research input's copy whose reader
            does not say it is `dated`: that it asks for nothing past the input's `moment`.
    """
    if not dated and binding(database) is not None:
        raise undated()
    if str(database.resolve()) in _UPDATES.get():
        yield None
        return
    with session() as cursor:
        if cursor is None or not _serves(cursor, database):
            yield None
            return
        if with_market_tables:
            _log_tables(cursor)
        with storage.transaction(cursor) as snapshot:
            snapshot.discard()  # a read: it ends in ROLLBACK
            yield cursor


@contextmanager
def committed_market() -> Iterator[Any | None]:
    """Read shared price facts independently of a new workspace's staging transaction."""
    with session() as cursor:
        if cursor is None:
            yield None
            return
        _log_tables(cursor)
        with storage.transaction(cursor) as snapshot:
            snapshot.discard()
            yield cursor


def stands(database: Path) -> int | None:
    """What moves once `database`'s world reads may answer otherwise: world's newest snapshot, or
    of a research input's copy, which no later write reaches, its selection's cutoff. None while
    the store's own tables serve it."""
    if (of := frozen(database)) is not None:
        return of.copy_us
    with reading(database) as cursor:
        if cursor is None:
            return None
        latest = storage.first(cursor.execute("SELECT max(snapshot_id) FROM lake.snapshots()"))
        return int(latest[0])


def _serves(cursor: Any, database: Path) -> bool:
    """Whether world serves the workspace in `database`, a bound copy's as its owner's: once
    this machine's log records a market publish of it (world.published). The Host publishes its
    own workspace at its open; another, one no Host here has opened, holds its rows only in its
    own tables. The asked names' store answers from its own selection: world holds its companies
    under other listings than its own ids name (`asked_listing`)."""
    if database.name == ASKED_NAMES_DATABASE_FILENAME:
        return False
    (catalog,) = storage.first(
        cursor.execute("SELECT path FROM duckdb_databases() WHERE database_name = 'lake'")
    )
    key = (catalog, history.place(database.resolve()))
    if key not in _served:
        owner = workspace(database)
        if owner is None or not world.published(owner):
            return False
        _served.add(key)
    return True


def writes_to_world(database: Path) -> bool:
    """Whether this database is the open Host's own workspace with a live StorePort."""
    host = history.opened_log()
    return (
        host is not None
        and history.store() is not None
        and _folder(host[1]) == database.parent.resolve()
    )


@contextmanager
def writing(
    database: Path, publish: Callable[[str], Any], *, dataset: str = DATASET
) -> Iterator[None]:
    """One update of the workspace in `database`'s `dataset`: a stage writing it. Its reads, in
    this context, the stage's own work, take the workspace's own tables, the stage's buffer;
    every other reader keeps world. An update inside another of the same file joins it. When the
    outermost ends, in the Host whose workspace it is, each dataset's `publish` publishes into
    world, as that workspace's, what the updates' writers wrote, market data first; an update
    that ends before `database` exists wrote nothing. Elsewhere what was written waits for that
    Host's next publish."""
    path = str(database.resolve())
    open_updates = _UPDATES.get()
    if path in open_updates:
        open_updates[path].setdefault(dataset, publish)
        yield
        return
    publishes = {dataset: publish}
    token = _UPDATES.set({**open_updates, path: publishes})
    try:
        yield
    finally:
        _UPDATES.reset(token)
        host = history.opened_log()
        if host is not None and database.exists() and _folder(host[1]) == database.parent.resolve():
            with span("write", "market_publish"):
                for name in sorted(publishes, key=lambda name: name != DATASET):
                    publishes[name](host[1])


@dataclass(frozen=True)
class MarketSourceWritePoint:
    """Position in an open Market update's own unpublished source journal."""

    update: object
    profile_id: str
    revision: tuple[str, ...]
    sequence: int

    @classmethod
    def capture(cls, database: WorkspaceDatabase, profile_id: str) -> MarketSourceWritePoint | None:
        """Bind the source read to the update that owns its tables and pending journal."""
        update = _UPDATES.get().get(str(database.path.resolve()))
        if update is None or DATASET not in update or binding(database.path) is not None:
            return None
        revision = market_snapshots.writer_revision(database, profile_id)
        if revision is None:
            return None
        with database.read_transaction(bind_relations=False) as connection:
            sequence = world._journal_head(connection) or 0
        return cls(update, profile_id, revision, sequence)

    def changes_in(self, database: WorkspaceDatabase) -> frozenset[str] | None:
        """Changed bars, actions and mappings by listing, or None for an unproved interval."""
        current = self.capture(database, self.profile_id)
        if (
            current is None
            or current.update is not self.update
            or current.revision[0] != self.revision[0]
            or current.revision[2:] != self.revision[2:]
            or current.sequence < self.sequence
        ):
            return None
        if current.sequence == self.sequence:
            return frozenset() if current.revision == self.revision else None
        with database.read_transaction(bind_relations=False) as connection:
            kept, listings = storage.first(
                connection.execute(
                    "SELECT count(*) FILTER (WHERE seq = ?),"
                    " list(DISTINCT listing_id) FILTER (WHERE seq > ? AND listing_id IS NOT NULL"
                    " AND kind IN ('bars', 'actions', 'reference'))"
                    " FROM market_delta WHERE seq >= ?",
                    [self.sequence, self.sequence, self.sequence],
                )
            )
        if (self.sequence and not kept) or (not listings and current.revision != self.revision):
            return None
        return frozenset(listings or ())


def binding(database: Path) -> str | None:
    """The research-input binding whose copy `database` is, from its place in the workspace
    (research-inputs/<binding>/source/market-data.duckdb); None for any other database."""
    source = database.parent
    name = source.parent.name
    if source.name != "source" or source.parent.parent.name != "research-inputs":
        return None
    return blake3_from_filename(name)


def frozen(database: Path) -> FrozenInput | None:
    """The research input whose copy `database` is: the one its path carries from the view it was
    made in, else, of a path that came by name alone, as its own documents say it is. None for a
    database that is no copy."""
    found = binding(database)
    if found is None:
        return None
    carried: FrozenInput | None = getattr(database, "frozen", None)
    if carried is not None and carried.binding_hash == found:
        return carried
    return history.frozen_input(found, database.parents[3])


def placed(database: Path) -> Path:
    """The path as its input's view gives it, for an answer that asks of the input more than once:
    one that came by name alone is resolved here and never again in that answer."""
    if (found := frozen(database)) is None:
        return database
    from alphalattice.foundation.data_layer.inputs import InputPath  # lazy: BLAKE3

    return InputPath.of(database, found)


def selected(database: Path) -> int | None:
    """The cutoff of the selection made of the research-input copy `database`, in the workspace
    that holds it. None for a database that is no copy, and for a copy bound with no selection
    (outside a Host, or while world did not serve its tables) or with its own index, which then
    reads its own tables."""
    found = frozen(database)
    return None if found is None else found.copy_us


def moment(database: Path) -> int | None:
    """The last moment the research input whose copy `database` is knows of; None for a database
    that is no copy."""
    found = frozen(database)
    return None if found is None else found.moment_us


def market_selection_held(selection: str, catalog_snapshot: int) -> bool:
    """A binding's market selection and catalog snapshot must be recorded together."""
    return bool(
        _log_rows(
            "SELECT 1 FROM selection WHERE selection_id = ?"
            " AND json_extract(spec, '$.market_catalog_snapshot') = ?",
            (selection, catalog_snapshot),
        )
    )


COMPARED_NAMES: Final = ("bars", "adjusted", "actions", "mappings")
"""The relations a value read names, in COMPARED's order."""
COMPARED: Final = dict(
    zip(
        COMPARED_NAMES,
        (
            (
                "raw_daily_bar_current",
                "",
                "listing_id, provider, session_date, open, high, low, close,"
                " CAST(volume AS BIGINT)",
            ),
            (
                "provider_adjusted_close_current",
                "",
                "listing_id, provider, session_date, adjusted_close",
            ),
            (
                "corporate_action_current",
                " WHERE status = 'ACTIVE'",
                "listing_id, provider,"
                " effective_date, action_kind, new_shares_per_old_share, cash_amount, provisional,"
                " provenance",
            ),
            (
                "provider_symbol_mapping",
                "",
                "listing_id, provider, provider_symbol, effective_from, effective_to,"
                " lifecycle_state",
            ),
        ),
        strict=True,
    )
)
"""Each relation a value read names, with the workspace table, rows and columns it answers for."""


def holds(database: Path, cutoff_us: int, *, listings: Sequence[str] | None = None) -> bool:
    """Whether world, as it held the market tables at `cutoff_us`, answers each value read
    exactly as the workspace database `database` does: every relation's rows equal, both ways.
    A copy is bound to world only then; marks alone show a past admission, and world may hold
    another workspace's later value of a key since. A family upgrade names its source listing
    scope; without one, every held listing is compared as for a whole research-input copy."""
    root = catalog_root()
    if not (root / "machine" / "catalog.sqlite").is_file():
        return False
    with closing(open_workspace_database(database, read_only=True)) as cursor:
        cursor.attach_market_catalog(root)
        _log_tables(cursor)
        with world._log_connection(root) as log:
            if log is None:
                return False
            catalog = WorldCatalog("workspace_market", world_table_ids(log))
        named = relations(
            cutoff_us, cutoff_us, listings, workspace_id=workspace_id(database), catalog=catalog
        )
        with cursor.snapshot():
            (name,) = storage.first(cursor.execute("SELECT current_database()"))
            own_schema = '"' + name.replace('"', '""') + '".main'
            has_index = storage.first(
                cursor.execute(
                    "SELECT 1 FROM duckdb_tables() WHERE database_name = ? AND table_name = ?",
                    [name, market_snapshots.VERSIONS],
                )
            )
            committed = (
                market_snapshots.version_relations(
                    f"{own_schema}.{market_snapshots.VERSIONS}", catalog.name
                )
                if has_index
                else {}
            )
            for name in COMPARED_NAMES:
                table, rows, columns = COMPARED[name]
                pending = f"{own_schema}.{table}"
                source = pending
                if committed and table in market_snapshots.OVERLAYS:
                    view, key = market_snapshots.OVERLAYS[table]
                    projected = market_snapshots.overlay(pending, f"({committed[view]})", key)
                    source = f"({projected})"
                own = f"SELECT {columns} FROM {source}{rows}"
                held = f"SELECT {columns} FROM {named[name]}"
                differ = storage.first(
                    cursor.execute(
                        f"SELECT EXISTS (({held}) EXCEPT ALL ({own}))"
                        f" OR EXISTS (({own}) EXCEPT ALL ({held}))"
                    )
                )[0]
                if differ:
                    return False
            return True


def written(database: Path) -> tuple[str, int | None]:
    """What a workspace's store and the Host's catalog stand at, reading no row of either: the same
    until one of them is written."""
    port = history.store()
    return str(store_fingerprint(database)), None if port is None else port.newest_snapshot()


def home(database: Path) -> Path | None:
    """The folder of the workspace owning this database: a research input's copy has the one it
    was taken from."""
    found = frozen(database)
    return database.parent if found is None else found.home


def workspace(database: Path) -> str | None:
    """The registered workspace owning this database, if its folder is unambiguous."""
    if (found := frozen(database)) is not None:
        return found.workspace
    rows = _log_rows(
        "SELECT workspace_id FROM workspace WHERE folder = ? AND status = 'active'",
        (workspace_folder_key(database.parent),),
    )
    if len(rows) > 1:
        raise ValueError("market_data.workspace_identity_ambiguous: repair the workspace registry")
    return str(rows[0][0]) if rows else None


def decisions(database: Path) -> InputDecisions:
    """What was decided of the inputs of the workspace owning this database; for a research input's
    copy, as of its own `moment`. A log that cannot be read is said by name."""
    with read_by_name(data_root()):
        of = frozen(database)
        if of is not None:
            return InputDecisions(of.workspace, of.moment_us)
        return InputDecisions(workspace(database))


def panels(database: Path) -> Panels:
    """The Panels of the workspace owning this database; for a research input's copy, the one it
    is sealed with. A log that cannot be read is said by name."""
    with read_by_name(data_root()):
        of = frozen(database)
        if of is not None:
            return SealedPanel(of.workspace, of.moment_us, of.panel)
        return Panels(workspace(database))


def list_work(database: Path) -> ListWork:
    """The operations on the lists of the workspace owning this database, read as `decisions`
    are."""
    known = decisions(database)
    return ListWork(known.workspace_id, known.cutoff_us)


def _folder(workspace_id: str) -> Path | None:
    """The folder the log records for a workspace, resolved; None when it records none."""
    found = _log_rows("SELECT folder FROM workspace WHERE workspace_id = ?", (workspace_id,))
    return None if not found or found[0][0] is None else Path(found[0][0]).resolve()


def workspace_id(database: Path) -> str | None:
    """The log's unambiguous active workspace, including a bound copy's owner."""
    return workspace(database)


_LOG_TABLES: Final = (
    (
        "market_aliases",
        f"SELECT name, definition_id FROM definition_name WHERE family = 'provider'"
        f" AND name IN ('{LISTING_ALIAS}', '{DISPLAY_ALIAS}', '{ASKED_ALIAS}')",
        pa.schema([("name", pa.string()), ("definition_id", pa.string())]),
    ),
    (
        "definition_lineage",
        "SELECT definition_id, name FROM definition_lineage",
        pa.schema([("definition_id", pa.string()), ("name", pa.string())]),
    ),
    (
        "admission",
        "SELECT admission_id, known_us FROM admission",
        pa.schema([("admission_id", pa.string()), ("known_us", pa.int64())]),
    ),
    (
        "market_revisions",
        "SELECT type, workspace_id, occurred_us, recorded_us, attrs FROM event"
        " WHERE type IN ('market.bar_revision', 'market.action_revision')",
        pa.schema(
            [
                ("type", pa.string()),
                ("workspace_id", pa.string()),
                ("occurred_us", pa.int64()),
                ("recorded_us", pa.int64()),
                ("attrs", pa.string()),
            ]
        ),
    ),
)
"""The log's tables a world session's relations join, each with the read that fills it and the
schema it is registered with."""


def _log_tables(cursor: Any, *only: str) -> None:
    """Register on `cursor` the log's tables its relations join (`_LOG_TABLES`), as the log holds
    them now: after any admission this read made, whose providers they name."""
    for name, sql, schema in _LOG_TABLES:
        if only and name not in only:
            continue
        rows = [dict(zip(schema.names, row, strict=True)) for row in _log_rows(sql, ())]
        cursor.register(name, pa.Table.from_pylist(rows, schema=schema))


def relations(
    cutoff_us: int = LATEST,
    held_us: int | None = None,
    listings: Sequence[str] | None = None,
    *,
    workspace_id: str | None = None,
    catalog: WorldCatalog = WORLD_CATALOG,
) -> dict[str, str]:
    """WORKSPACE's relations as world knew them at `cutoff_us`, by the same names; with
    `held_us`, a selection's cutoff, only the rows world held by then: a 0.2.7 row's knowledge
    time is derived from its valid date, so a row admitted later can be known earlier. Of
    `listings` only when the read names them (`scope`), else of every listing world holds.
    Revision observations and payload references belong to `workspace_id`; no identity gives
    no journal observations. A name that was asked about (`listing_ids.ASKED`) has no mapping of
    its own in world: its provider is the one of its prices."""
    named = scope(listings)
    mapped = mappings(cutoff_us, held_us, named, catalog=catalog)
    if apart := [one for one in listings or () if one.startswith(ASKED)]:
        own = bars(cutoff_us, held_us, scope(apart), catalog=catalog)
        mapped = (
            f"(SELECT * FROM {mapped} UNION ALL SELECT listing_id, provider, NULL,"
            f" min(session_date), NULL, 'ACTIVE' FROM {own} GROUP BY listing_id, provider)"
        )
    return {
        "bars": bars(cutoff_us, held_us, named, workspace_id=workspace_id, catalog=catalog),
        "adjusted": adjusted(cutoff_us, held_us, named, workspace_id=workspace_id, catalog=catalog),
        "actions": actions(cutoff_us, held_us, named, workspace_id=workspace_id, catalog=catalog),
        "action_evidence": actions(
            cutoff_us, held_us, named, evidence=True, workspace_id=workspace_id, catalog=catalog
        ),
        "mappings": mapped,
        "bar_revisions": revisions("bar_revision", cutoff_us, held_us, workspace_id=workspace_id),
        "action_revisions": revisions(
            "corporate_action_revision", cutoff_us, held_us, workspace_id=workspace_id
        ),
    }


def scope(listings: Sequence[str] | None) -> tuple[str, str] | None:
    """The 0.2.7 ids a read names, resolved to their world ids once (`world_listing`): the
    relation that names a world row's listing by its 0.2.7 id, and the filter on a world row's
    listing (`{row}` its table's alias), so a world table's scan takes only those listings. One
    listing is named by constant and filtered by its id; several are joined to the read's ids, the
    join's filter reaching the scan. None for every listing, named through world's alias of each."""
    if listings is None:
        return None
    ids = sorted(set(listings))
    if not ids:
        return "(SELECT NULL::VARCHAR AS listing_id, NULL::UUID AS world WHERE false)", ""
    old = ["'" + listing.replace("'", "''") + "'" for listing in ids]
    new = [f"'{world_listing(listing)}'" for listing in ids]
    if len(ids) == 1:
        return (
            f"(SELECT {old[0]} AS listing_id, {new[0]}::UUID AS world)",
            f"{{row}}.listing_id = {new[0]}",
        )
    pairs = f"unnest([{', '.join(old)}]) AS listing_id, unnest([{', '.join(new)}])::UUID AS world"
    return f"(SELECT {pairs})", ""


def _asof(
    table: str,
    cutoff_us: int,
    held_us: int | None,
    *,
    versions: bool = False,
    catalog: WorldCatalog = WORLD_CATALOG,
) -> str:
    """`table`'s versions world knew at `cutoff_us` (views.sql's `<table>_asof`), or every
    version with when it was replaced (`<table>_versions`, `versions`); with `held_us`, as world
    held them then: a version is replaced only by an admission committed by `held_us`, since a
    row is known at its writer's observed time, which a publish after `held_us` may precede."""
    if held_us is None and catalog.table_ids is None:
        return f"{table}_versions" if versions else f"{table}_asof({cutoff_us})"
    schema = f"{catalog.name}.world"
    held = f"SELECT * FROM {schema}.superseded WHERE table_id = {catalog.table_id(table)}"
    if held_us is not None:
        held += (
            " AND by_admission_id IN (SELECT admission_id FROM admission"
            f" WHERE known_us <= {held_us})"
        )
    if versions:
        return (
            f"(SELECT r.*, s.superseded_asof AS visible_to FROM {schema}.{table} r"
            f" LEFT JOIN ({held}) s ON s.version_id = r.version_id"
            " WHERE s.superseded_asof IS DISTINCT FROM TIMESTAMPTZ '-infinity')"
        )
    at = f"make_timestamptz({cutoff_us})"
    return (
        f"(SELECT r.* FROM {schema}.{table} r"
        f" ANTI JOIN ({held} AND superseded_asof <= {at}) s"
        f" ON s.version_id = r.version_id WHERE r.known_asof <= {at} AND NOT r.retracted)"
    )


def _seen(table: str, moments: Sequence[int], catalog: WorldCatalog = WORLD_CATALOG) -> str:
    """`table`'s versions with `seen`, the moments that saw each: bit n is `moments[n]`. It is
    `_asof`'s rule with that moment as cutoff and as held moment, said once a version: known and
    held from the later of its own two times, until the earliest replacement was."""
    schema = f"{catalog.name}.world"
    seen = " + ".join(
        f"CASE WHEN v.held_from <= make_timestamptz({at}) AND (v.held_to IS NULL"
        f" OR v.held_to > make_timestamptz({at})) THEN {1 << place} ELSE 0 END"
        for place, at in enumerate(moments)
    )
    return (
        f"(SELECT v.*, CAST({seen} AS BIGINT) AS seen FROM (SELECT r.*,"
        " greatest(r.known_asof, make_timestamptz(a.known_us)) AS held_from, s.held_to"
        f" FROM {schema}.{table} r JOIN admission a ON a.admission_id = r.admission_id"
        " LEFT JOIN (SELECT z.version_id,"
        " min(greatest(z.superseded_asof, make_timestamptz(b.known_us))) AS held_to"
        f" FROM {schema}.superseded z JOIN admission b ON b.admission_id = z.by_admission_id"
        f" WHERE z.table_id = {catalog.table_id(table)} GROUP BY z.version_id) s"
        " ON s.version_id = r.version_id WHERE NOT r.retracted) v)"
    )


def at_moments(moments: Sequence[int], listings: Sequence[str]) -> dict[str, str]:
    """`listings`' bars, actions, mappings and symbols as world held them at any of `moments`, by
    the names of `relations`, each row with the moments that saw it (`_seen`): one read where a
    read a moment would take as many. A name that was asked about has the provider of its prices
    and the symbol it was asked by."""
    if not 0 < len(moments) <= MOMENTS:
        raise ValueError(f"a read sees 1 to {MOMENTS} moments, not {len(moments)}")
    named = scope(listings)

    def rows(columns: str, table: str, also: str = "", of: tuple[str, str] | None = named) -> str:
        return (
            f"(SELECT alias.listing_id, {columns}, r.seen FROM {_seen(table, moments)} r"
            f"{_named('r', None, of, WORLD_CATALOG)} AND r.seen <> 0{also})"
        )

    mapped = rows(
        "named.name AS provider, r.valid_from AS effective_from",
        "provider_symbol",
        " AND r.provider_id NOT IN (SELECT definition_id FROM market_aliases)",
    )
    if apart := [one for one in listings if one.startswith(ASKED)]:
        own = rows("named.name AS provider, r.session_date", "raw_bar", of=scope(apart))
        mapped = (
            f"(SELECT * FROM {mapped} UNION ALL SELECT listing_id, provider, min(session_date),"
            f" seen FROM {own} GROUP BY listing_id, provider, seen)"
        )
    return {
        "bars": rows("r.session_date, r.open, r.close", "raw_bar"),
        "actions": rows(
            "named.name AS provider, r.effective_date, r.action_id AS action_kind,"
            " r.ratio AS new_shares_per_old_share, r.amount AS cash_amount, r.provisional,"
            " r.provenance",
            "corporate_action",
        ),
        "mappings": mapped,
        "symbols": rows("r.symbol", "provider_symbol", f" AND r.provider_id IN {_SHOWN}"),
    }


def _held_by(row: str, held_us: int | None) -> str:
    """The condition that a world row's admission was committed by `held_us`; true without it."""
    if held_us is None:
        return "true"
    admitted = f"SELECT admission_id FROM admission WHERE known_us <= {held_us}"
    return f"{row}.admission_id IN ({admitted})"


def _named(
    row: str, held_us: int | None, named: tuple[str, str] | None, catalog: WorldCatalog
) -> str:
    """The joins that name a world row's listing by its 0.2.7 id and its provider by name, and the
    filter on the row: its admission held by `held_us`, and its listing, the read's own ids when it
    names its listings, else world's alias of every listing, read at LATEST (an identity)."""
    provider = f" JOIN definition_lineage named ON named.definition_id = {row}.provider_id"
    where = f" WHERE {_held_by(row, held_us)}"
    if named is None:
        aliases = _asof("provider_symbol", LATEST, None, catalog=catalog)
        return (
            " JOIN (SELECT listing_id AS world, symbol AS listing_id FROM"
            f" {aliases} WHERE provider_id = "
            f"(SELECT definition_id FROM market_aliases WHERE name = '{LISTING_ALIAS}')) alias"
            f" ON alias.world = {row}.listing_id{provider}{where}"
        )
    ids, within = named
    if within:
        return f" CROSS JOIN {ids} alias{provider}{where} AND {within.format(row=row)}"
    return f" JOIN {ids} alias ON alias.world = {row}.listing_id{provider}{where}"


def revisions(
    table: str,
    cutoff_us: int = LATEST,
    held_us: int | None = None,
    *,
    workspace_id: str | None = None,
) -> str:
    """This workspace's original journal observations at the cutoff; none without its identity."""
    type_, columns = corrections.FACTS[table]
    fields = []
    for name in columns:
        type_sql = (
            "TIMESTAMP"
            if name == "observed_at"
            else ("DATE" if name in {"session_date", "effective_date"} else "VARCHAR")
        )
        fields.append(f"CAST(json_extract_string(attrs, '$.{name}') AS {type_sql}) AS {name}")
    held = "" if held_us is None else f" AND recorded_us <= {held_us}"
    workspace = "NULL" if workspace_id is None else "'" + workspace_id.replace("'", "''") + "'"
    return (
        f"(SELECT {', '.join(fields)} FROM market_revisions WHERE type = '{type_}'"
        f" AND workspace_id = {workspace} AND occurred_us <= {cutoff_us}{held})"
    )


def _payload(
    table: str, row: str, dated: str, cutoff_us: int, held_us: int | None, workspace_id: str | None
) -> str:
    """A current payload reference, including an equal-value rewrite's original revision fact."""
    kind = f" AND e.action_kind = {row}.action_id" if table == "corporate_action_revision" else ""
    rows = revisions(table, cutoff_us, held_us, workspace_id=workspace_id)
    return (
        f"coalesce((SELECT e.next_payload_hash FROM {rows} e"
        " WHERE e.listing_id = alias.listing_id AND e.provider = named.name"
        f" AND e.{dated} = {row}.{dated}{kind}"
        f" ORDER BY e.observed_at DESC, e.revision_id DESC LIMIT 1), {row}.source_payload_digest)"
    )


def bars(
    cutoff_us: int = LATEST,
    held_us: int | None = None,
    named: tuple[str, str] | None = None,
    *,
    workspace_id: str | None = None,
    catalog: WorldCatalog = WORLD_CATALOG,
) -> str:
    """0.2.7's raw_daily_bar_current with its provider's adjusted close, as world knew it at
    `cutoff_us`: listing_id, provider, session_date, open, high, low, close, volume and
    adjusted_close and the original payload reference for audit evidence."""
    payload = _payload("bar_revision", "r", "session_date", cutoff_us, held_us, workspace_id)
    source = _asof("raw_bar", cutoff_us, held_us, catalog=catalog)
    return (
        "(SELECT alias.listing_id, named.name AS provider, r.session_date, r.open,"
        " r.high, r.low, r.close, CAST(r.volume AS BIGINT) AS volume, r.adjusted_close,"
        f" {payload} AS payload_hash"
        f" FROM {source} r{_named('r', held_us, named, catalog)})"
    )


def adjusted(
    cutoff_us: int = LATEST,
    held_us: int | None = None,
    named: tuple[str, str] | None = None,
    *,
    workspace_id: str | None = None,
    catalog: WorldCatalog = WORLD_CATALOG,
) -> str:
    """0.2.7's provider_adjusted_close_current, as world knew it at `cutoff_us`: listing_id,
    provider, session_date and adjusted_close, where the bar's provider gave one."""
    source = bars(cutoff_us, held_us, named, workspace_id=workspace_id, catalog=catalog)
    return (
        "(SELECT listing_id, provider, session_date, adjusted_close"
        f" FROM {source} WHERE adjusted_close IS NOT NULL)"
    )


def actions(
    cutoff_us: int = LATEST,
    held_us: int | None = None,
    named: tuple[str, str] | None = None,
    *,
    evidence: bool = False,
    workspace_id: str | None = None,
    catalog: WorldCatalog = WORLD_CATALOG,
) -> str:
    """0.2.7's active rows of corporate_action_current, as world knew them at `cutoff_us`:
    listing_id, provider, effective_date, action_kind, new_shares_per_old_share, cash_amount,
    provisional, provenance, status and payload reference. Normal reads hide withdrawals;
    audit evidence keeps the cutoff-visible withdrawal, as the original receipt's hash does."""
    source = _asof("corporate_action", cutoff_us, held_us, versions=evidence, catalog=catalog)
    payload = _payload(
        "corporate_action_revision", "c", "effective_date", cutoff_us, held_us, workspace_id
    )
    visible = (
        f" AND c.known_asof <= make_timestamptz({cutoff_us})"
        f" AND (c.visible_to IS NULL OR c.visible_to > make_timestamptz({cutoff_us}))"
        if evidence
        else ""
    )
    return (
        "(SELECT alias.listing_id, named.name AS provider, c.effective_date,"
        " c.action_id AS action_kind, c.ratio AS new_shares_per_old_share,"
        " c.amount AS cash_amount, c.provisional, c.provenance,"
        " CASE WHEN c.retracted THEN 'RETRACTED' ELSE 'ACTIVE' END AS status,"
        f" {payload} AS payload_hash"
        f" FROM {source} c{_named('c', held_us, named, catalog)}{visible})"
    )


def mappings(
    cutoff_us: int = LATEST,
    held_us: int | None = None,
    named: tuple[str, str] | None = None,
    *,
    catalog: WorldCatalog = WORLD_CATALOG,
) -> str:
    """0.2.7's provider_symbol_mapping, as world knew it at `cutoff_us`: listing_id, provider,
    provider_symbol, effective_from, effective_to and the source's lifecycle state; world's own
    aliases are not mappings. A closed interval's opening version remains active before its end."""
    return (
        "(SELECT alias.listing_id, named.name AS provider, m.symbol AS provider_symbol,"
        " m.valid_from AS effective_from, m.valid_to AS effective_to, m.lifecycle_state"
        f" FROM {_asof('provider_symbol', cutoff_us, held_us, catalog=catalog)} m"
        f"{_named('m', held_us, named, catalog)}"
        " AND m.provider_id NOT IN (SELECT definition_id FROM market_aliases))"
    )


def symbols(cutoff_us: int, held_us: int, listings: Sequence[str]) -> str:
    """The symbol each of `listings` was shown under, as world knew it at `cutoff_us`:
    listing_id and symbol. A renamed listing's newer symbol replaced the one before it."""
    named = scope(listings)
    return (
        "(SELECT alias.listing_id, m.symbol"
        f" FROM {_asof('provider_symbol', cutoff_us, held_us)} m"
        f"{_named('m', held_us, named, WORLD_CATALOG)} AND m.provider_id IN {_SHOWN})"
    )
