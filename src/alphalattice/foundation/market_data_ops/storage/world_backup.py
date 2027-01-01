"""A workspace's prices inside a backup: every version in world of what it has selected, each with
its version id and when it was known, replaced and written again, so a computer that never saw the
workspace reads on each past day what was known then.

The rows name their provider, list, sector scheme and market instead of carrying the ids one
machine's log gave them. They are kept by the month each became known, so a day adds that day's
and no closed month is written again; a row known before every day is kept apart. StorePort alone
writes them back (`StorePort.carry_known`)."""

from __future__ import annotations

import json
import shutil
from collections.abc import Iterable, Iterator, Mapping, Sequence
from contextlib import closing
from pathlib import Path
from typing import Any, Final, NamedTuple, TypedDict

import pyarrow as pa
import pyarrow.compute as pc
from pyarrow import parquet

from alphalattice.capabilities.data.errors import DataError
from alphalattice.control.workspace_runtime.database import (
    ASKED_NAMES_DATABASE_FILENAME,
    WORKSPACE_MARKET_DATA_DATABASE_FILENAME,
    open_workspace_database,
    table_columns,
)
from alphalattice.control.workspace_runtime.reader_threads import sql_row_hashes
from alphalattice.foundation.data_layer import history
from alphalattice.foundation.data_layer.root import sql_path
from alphalattice.foundation.data_layer.store import LINEAGES, refuse_conflict
from alphalattice.foundation.market_data_ops.publication.projection import (
    adjusted_close_observation_wire,
)
from alphalattice.kernel import storage

from . import market_snapshots
from .filing_price_store import FILING
from .world import (
    ASKED_ALIAS,
    CALENDARS,
    DISPLAY_ALIAS,
    JOURNAL,
    LISTING_ALIAS,
    PROVIDERS,
    REVISED,
    UniverseWorkspaceReader,
    _log_connection,
    _log_rows,
    _record_admission_summary,
    admit_universe_manifest,
    dataset_of,
    world_listing,
)
from .world_companies import LIST, _columns

FORMAT: Final = "alphalattice.world-rows.v1"
"""The form of the rows in a backup; a product that does not know a form refuses it by name."""
FOLDER: Final = Path("held-state") / "world"
FOLDERS: Final = {
    WORKSPACE_MARKET_DATA_DATABASE_FILENAME: FOLDER,
    ASKED_NAMES_DATABASE_FILENAME: Path("held-state") / "asked-world",
}
"""Where a restore leaves the rows of each store of prices for the Host that opens the workspace
first (`admit`)."""
MEMBERS: Final = Path("held-state") / "members-world"
"""Where it leaves those of the companies that have left a list, which no store selects."""
_ADMITTED: Final = "-admitted"
"""After a folder's name: the same folder once world has the rows, while it is being removed."""
OWN: Final = (
    "listing_quality",
    "quality_measure",
    "series_revision",
    "price_rebase",
    "reference_reading",
    "panel_availability",
)
"""The tables whose rows are each one workspace's own and name it. One of them stands in a backup
where the workspace has a row of it; an earlier backup has none."""
LATER: Final = ("company_sector", *OWN)
"""Those the catalog makes at their first row, and no earlier backup holds."""
CARRIED: Final = (
    "session",
    "listing",
    "provider_symbol",
    "raw_bar",
    "corporate_action",
    "company_sector",
    "universe_member",
    "listing_quality",
    "panel_availability",
    "quality_measure",
    "series_revision",
    "price_rebase",
    "reference_reading",
)
"""World's tables a workspace's prices stand in, in the order they are written back. A market has
no row of its own here: a listing and a session name it."""
DATED: Final = (
    "session",
    "listing",
    "provider_symbol",
    "raw_bar",
    "corporate_action",
    "company_sector",
    "universe_member",
    "listing_quality",
    "panel_availability",
    "quality_measure",
    "series_revision",
    "price_rebase",
    "reference_reading",
    "superseded",
    "rewritten",
    "admission",
    "selection",
)
"""The tables kept by month: world's, what ended their versions, when each of their admissions was
committed, and the workspace's selection where it is not each key's newest version as world wrote
it."""
ENDED: Final = {
    "sector": ("sector_classification_current", "sector_classification_revision"),
}
"""World's tables that ended, by the name an earlier release's backup holds each under, with the
workspace's own tables it was copied from. The same backup holds those, and the upgrade after a
restore brings them over (`company_sectors_move`), so rows under an ended name are not read."""
UNDATED: Final = "undated-"
"""Before a table's name: its rows known before every day."""
_NAMES: Final = {**LINEAGES, "market_id": "market"}
"""The columns that hold an id of one machine, by what their text names instead."""
_UUIDS: Final = {
    "definition": (),
    "session": ("version_id",),
    "panel_availability": ("version_id",),
    "superseded": ("version_id",),
    "rewritten": ("version_id",),
    "admission": (),
    "selection": ("version_id", "catalog_listing_id"),
}
"""The columns that hold an id of world, where a table's are not its version's and its listing's."""
_ALIASES: Final = f"('{LISTING_ALIAS}', '{DISPLAY_ALIAS}', '{ASKED_ALIAS}')"
"""The names a company goes by here, none of them a price source's."""
_AT: Final = {"superseded": "superseded_asof", "rewritten": "source_observed_at"}
"""When world says a version was ended, or written again."""
_BY: Final = {"superseded": "by_admission_id"} | dict.fromkeys(CARRIED, "admission_id")
"""The column that names the admission a row, or its end, came by: what world held at a past
moment is read by when that was committed. A backup made before it was kept has none."""
_CATALOG: Final = "workspace_market"
_MONTH: Final = "strftime(timezone('UTC', {0}), '%Y-%m')"


class Prices(TypedDict):
    """What a backup holds of a workspace's prices, as they were known on each day: the form of
    their rows, and the snapshot of the machine's catalog all of them were read at."""

    format: str
    snapshot: int


class Part(NamedTuple):
    """One object of a backup: a table's rows of one month, or its rows of no day."""

    table: str
    month: str | None
    rows: pa.Table


def read(connection: Any, workspace_id: str) -> tuple[Prices, Iterator[Part]] | None:
    """What a backup keeps of the prices of the workspace in `connection`: every version of each
    key its selection names, so also those its research inputs name, which were frozen from that
    selection, and it never drops a key. None for a workspace that has published no selection. The
    rows come one part at a time, from one snapshot of the catalog. Refused by name when the
    catalog lacks a version the selection names."""
    if not market_snapshots.enabled(connection) or not market_snapshots.anchored(connection):
        return None
    port = history.store()
    where = history.data_root() if port is None else port.root
    # The selection is taken once, before the catalog's snapshot: every version it names is there.
    connection.execute(
        f"CREATE OR REPLACE TEMP TABLE held_index AS FROM {market_snapshots.VERSIONS}"
    )
    connection.attach_market_catalog(where)
    snapshot = _snapshot(connection)
    _select(connection, workspace_id, snapshot, where)
    return Prices(format=FORMAT, snapshot=snapshot), _parts(connection)


def read_members(connection: Any, workspace_id: str) -> tuple[Prices, Iterator[Part]] | None:
    """`read` for the companies the workspace's filing lists name and its store never selects:
    every version world has of them. None where no list's past members were ever priced, as on a
    data root no price has come into."""
    port = history.store()
    where = history.data_root() if port is None else port.root
    if not (where / "machine" / "catalog.sqlite").is_file():
        return None
    connection.attach_market_catalog(where)
    snapshot = _snapshot(connection)
    connection.execute(
        "CREATE OR REPLACE TEMP TABLE held_member AS SELECT DISTINCT listing_id"
        f" FROM {_world(snapshot, 'provider_symbol')} WHERE starts_with(symbol, ?)",
        [f"{FILING}/{workspace_id}/"],
    )
    if storage.first(connection.execute("SELECT 1 FROM held_member LIMIT 1")) is None:
        return None
    connection.execute(
        f"CREATE OR REPLACE TEMP TABLE held_index AS FROM {market_snapshots.VERSIONS} LIMIT 0"
    )
    _select(connection, workspace_id, snapshot, where, members=True)
    return Prices(format=FORMAT, snapshot=snapshot), _parts(connection)


ROW_AT_MOST: Final = 256
"""More bytes than one of these rows takes in a backup: a bar takes 80 in a store of a million, and
at most what replaced it (34) and the workspace's own selection of it (110) stand beside it."""
PART_AT_MOST: Final = 4096
"""More bytes than a part takes beside its rows: its columns' names and bounds, which are all of a
month that has one row (3.5 thousand measured, the row among them)."""


def bytes_at_most(connection: Any, workspace_id: str) -> int:
    """What the prices of the workspace in `connection` may take in a backup (`read`, with those of
    `read_members`), counted and not read: every row world has of its companies, every session, and
    every row of the workspace's own, whatever companies it chose, with what each says; and a file
    for each month a table has rows of."""
    port = history.store()
    where = history.data_root() if port is None else port.root
    if not (where / "machine" / "catalog.sqlite").is_file():
        return 0
    connection.attach_market_catalog(where)
    snapshot = _snapshot(connection)
    selected = market_snapshots.enabled(connection) and market_snapshots.anchored(connection)
    mine = f" UNION SELECT catalog_listing_id FROM {market_snapshots.VERSIONS}" if selected else ""
    filed = f"FROM {_world(snapshot, 'provider_symbol')} WHERE starts_with(symbol, $filed)"
    (made,) = _columns(
        connection.sql(
            "SELECT table_name FROM duckdb_tables() WHERE database_name = ?"
            " AND schema_name = 'world'",
            params=[_CATALOG],
        )
    )
    standing = set(made)  # the catalog makes a workspace's own table at its first row
    chosen = {
        table: ("0", "")
        if table == "session"
        else ("strlen(r::VARCHAR)", " WHERE r.workspace_id = $mine")
        if table in OWN
        else ("0", " WHERE r.listing_id IN (SELECT listing_id FROM company)")
        for table in CARRIED
        if table in standing
    }
    counted = " UNION ALL ".join(
        f"SELECT count(*) AS n, count(DISTINCT date_trunc('month', known_asof)) AS months,"
        f" sum({said}) AS said FROM {_world(snapshot, table)} r{where_it_is}"
        for table, (said, where_it_is) in chosen.items()
    )
    rows, months, said, members = storage.first(
        connection.execute(
            f"WITH company AS MATERIALIZED (SELECT listing_id {filed}{mine})"
            f" SELECT sum(n), sum(months), sum(said), (SELECT count(*) {filed}) FROM ({counted})",
            {"filed": f"{FILING}/{workspace_id}/"}
            | ({"mine": workspace_id} if standing & set(OWN) else {}),
        )
    )
    ((admitted,),) = _log_rows(
        "SELECT count(DISTINCT strftime('%Y-%m', known_us / 1000000, 'unixepoch')) FROM admission",
        (),
    )
    months_of = {table: int(admitted) for table in ("superseded", "rewritten", "admission")}
    months_of |= {"selection": int(months), "every other": int(months)}  # it names rows of theirs
    # beside its months a table may have a part of what is undated, and one that has no row is one
    parts = sum(months_of.values()) + len(DATED) + len(CARRIED)
    parts += parts if members else 0  # those that left a list stand in parts of their own
    return int(rows) * ROW_AT_MOST + int(said or 0) + parts * PART_AT_MOST


def _snapshot(connection: Any) -> int:
    found = connection.execute(f"SELECT max(snapshot_id) FROM {_CATALOG}.snapshots()")
    return int(storage.first(found)[0])


def _world(snapshot: int, table: str) -> str:
    return f"(SELECT * FROM {_CATALOG}.world.{table} AT (VERSION => {snapshot}))"


def _select(
    connection: Any, workspace_id: str, snapshot: int, root: Path, *, members: bool = False
) -> None:
    """Put the rows a backup keeps in temporary tables `held_<table>` of the connection: of each
    key the store's index names, or of every key of the `members`, whom no index names."""

    def world(table: str) -> str:
        return _world(snapshot, table)

    def make(name: str, query: str) -> None:
        connection.execute(f"CREATE OR REPLACE TEMP TABLE {name} AS {query}")

    with _log_connection(root) as log:
        if log is None:
            raise ValueError("market_data_ops.catalog_selection_unavailable")
        connection.register(
            "held_name_rows",
            _strings(
                ("id", "family", "name"),
                _log_rows(
                    "SELECT definition_id, family, name FROM definition_lineage"
                    " WHERE family IN ('provider', 'universe', 'sector_scheme', 'world_table')",
                    (),
                    log=log,
                ),
            ),
        )
        make("held_name", "FROM held_name_rows")
        connection.unregister("held_name_rows")
        mine = _workspace_universes(log, workspace_id)
        kinds = {
            "raw_bar": ("session_date", "''"),
            "corporate_action": ("effective_date", "r.action_id"),
            "provider_symbol": ("valid_from", "''"),
        }
        key = "world_table, catalog_listing_id, provider, day, action_key"
        every_key = " UNION ALL ".join(
            f"SELECT '{table}' AS world_table, r.listing_id AS catalog_listing_id,"
            f" p.name AS provider, r.{day} AS day, {action} AS action_key, r.version_id"
            f" FROM {world(table)} r JOIN held_name p ON p.id = r.provider_id"
            " AND p.family = 'provider' WHERE r.listing_id IN (SELECT listing_id FROM held_member)"
            for table, (day, action) in kinds.items()
        )
        make("held_key", every_key if members else f"SELECT {key}, version_id FROM held_index")
        connection.register("held_mine", pa.table({"name": pa.array(sorted(mine), pa.string())}))
        make(
            "held_company",
            "SELECT DISTINCT catalog_listing_id AS listing_id FROM held_key",
        )
        chosen = {
            table: "JOIN held_name p ON p.id = r.provider_id AND p.family = 'provider'"
            " WHERE EXISTS (SELECT 1 FROM held_key k WHERE k.world_table ="
            f" '{table}' AND k.catalog_listing_id = r.listing_id AND k.provider = p.name"
            f" AND k.day = r.{day} AND k.action_key = {action})"
            for table, (day, action) in kinds.items()
        }
        of_company = " WHERE r.listing_id IN (SELECT listing_id FROM held_company)"
        chosen["provider_symbol"] += (
            f" OR p.name IN {_ALIASES} AND r.listing_id IN (SELECT listing_id FROM held_company)"
        )
        chosen["listing"] = chosen["company_sector"] = of_company
        chosen["universe_member"] = (
            "JOIN held_name u ON u.id = r.universe_id AND u.family = 'universe'"
            f"{of_company} AND (starts_with(u.name, '{LIST}')"
            " OR u.name IN (SELECT name FROM held_mine))"
        )
        make(
            "held_market",
            "SELECT DISTINCT m.market_id, m.mic FROM"
            f" {world('market')} m JOIN {world('listing')} r USING (market_id){of_company}",
        )
        chosen["session"] = " WHERE r.market_id IN (SELECT market_id FROM held_market)"
        its_own = "r.workspace_id = '{}'".format(workspace_id.replace("'", "''"))
        chosen |= dict.fromkeys(OWN, f" WHERE {'false' if members else its_own}")
        for table in CARRIED:
            (columns,) = _columns(
                connection.sql(
                    "SELECT column_name FROM duckdb_columns() WHERE database_name = ?"
                    " AND schema_name = 'world' AND table_name = ?"
                    " AND column_name <> 'admission_id' ORDER BY column_index",
                    params=[_CATALOG, table],
                )
            )
            if not columns:  # the catalog makes the table at its first row
                assert table in LATER
                make(
                    f"held_{table}",
                    "SELECT NULL::UUID AS version_id, NULL::VARCHAR AS admission_id,"
                    " NULL::TIMESTAMPTZ AS known_asof, NULL::VARCHAR AS scheme_id WHERE false",
                )
                continue
            make(
                f"held_{table}",
                f"SELECT {', '.join(map(_named, columns))}, r.admission_id"
                f" FROM {world(table)} r {chosen[table]}",
            )
        every = " UNION ALL ".join(
            f"SELECT '{table}' AS world_table, version_id FROM held_{table}" for table in CARRIED
        )
        for table in ("superseded", "rewritten"):
            make(
                f"held_{table}",
                f"SELECT t.name AS world_table, s.version_id, s.{_AT[table]} AS moment"
                f"{', s.by_admission_id' if table in _BY else ''} FROM {world(table)} s"
                " JOIN held_name t ON t.id = s.table_id AND t.family = 'world_table'"
                f" SEMI JOIN ({every}) v ON v.world_table = t.name AND v.version_id = s.version_id",
            )
        connection.register(
            "held_admissions",
            _strings(
                ("admission_id", "known_us"),
                _log_rows("SELECT admission_id, known_us FROM admission", (), log=log),
            ),
        )
        named = " UNION ".join(f"SELECT {by} FROM held_{table}" for table, by in _BY.items())
        make(
            "held_admission",
            "SELECT admission_id, make_timestamptz(CAST(known_us AS BIGINT)) AS moment"
            f" FROM held_admissions WHERE admission_id IN ({named})",
        )
        connection.unregister("held_admissions")
        _define(connection, log)
    missing = storage.first(
        connection.execute(
            "SELECT count(*) FROM held_key k WHERE version_id NOT IN (SELECT version_id"
            f" FROM ({every}))"
        )
    )
    if missing[0]:
        raise ValueError("market_data_ops.catalog_selection_unavailable")
    if members:
        make("held_selection", "FROM held_index")  # no store selects them: it is empty
        return
    derived = _newest_as_written(connection)
    same = " AND ".join(
        f"d.{column} IS NOT DISTINCT FROM i.{column}"
        for column, _ in table_columns(connection, market_snapshots.VERSIONS)
    )
    row = "(world_table, listing_id, provider, day, action_key)"
    make(
        "held_selection",
        f"SELECT i.* FROM held_index i WHERE NOT EXISTS (SELECT 1 FROM {derived} d WHERE {same})"
        " UNION ALL BY NAME SELECT world_table, listing_id, provider, day, action_key,"
        f" catalog_listing_id FROM {derived} WHERE {row} NOT IN"
        f" (SELECT {row} FROM held_index)",
    )


def _named(column: str) -> str:
    """A world column in a backup's row: an id of one machine is written by name."""
    if column == "market_id":
        return "(SELECT mic FROM held_market m WHERE m.market_id = r.market_id) AS market_id"
    if (family := LINEAGES.get(column)) is None:
        return f"r.{column}"
    return (
        f"(SELECT name FROM held_name n WHERE n.id = r.{column} AND n.family = '{family}')"
        f" AS {column}"
    )


def _strings(columns: Sequence[str], rows: Iterable[Sequence[Any]]) -> pa.Table:
    """A few rows as a table of text."""
    kept = [tuple(map(str, row)) for row in rows]
    return pa.table(
        {name: pa.array([row[at] for row in kept], pa.string()) for at, name in enumerate(columns)}
    )


def _workspace_universes(log: Any, workspace_id: str) -> set[str]:
    """The workspace's own universes in world: each profile's, and the frozen sets its manifests
    and its bootstraps name."""
    own, mine = "l.family = 'universe' AND instr(l.name, ?) = 1", f"{workspace_id}/"
    found = _log_rows(
        f"SELECT l.name FROM definition_lineage l WHERE {own} UNION"
        " SELECT s.name FROM definition_version v"
        " JOIN definition_lineage l USING (definition_id) JOIN definition_lineage s"
        f" ON s.definition_id = json_extract(v.spec, '$.member_set') WHERE {own} UNION"
        " SELECT s.name FROM event e JOIN definition_lineage l ON l.definition_id ="
        " e.subject_id JOIN definition_lineage s ON s.definition_id ="
        " json_extract(e.attrs, '$.member_set')"
        f" WHERE e.type = 'universe.bootstrapped' AND {own}",
        (mine, mine, mine),
        log=log,
    )
    return {str(name) for (name,) in found}


def _define(connection: Any, log: Any) -> None:
    """Put what another machine's log must know of the names the rows carry in `held_definition`:
    each definition in its versions. A profile's own universe is registered by its manifests."""
    families, names = _columns(
        connection.sql(
            "SELECT 'provider' AS family, provider_id AS name FROM held_raw_bar"
            " UNION SELECT 'provider', provider_id FROM held_corporate_action"
            " UNION SELECT 'provider', provider_id FROM held_provider_symbol"
            " UNION SELECT 'sector_scheme', scheme_id FROM held_company_sector"
            " UNION SELECT 'universe', universe_id FROM held_universe_member"
            + "".join(
                f" UNION SELECT 'lag_rule', lag_rule FROM held_{table} WHERE lag_rule IS NOT NULL"
                for table in CARRIED
                if table not in ("session", *LATER)
            )
            + " ORDER BY ALL"
        )
    )
    rows = _log_rows(
        "SELECT l.family, l.name, v.version, v.text, v.spec FROM definition_version v"
        " JOIN definition_lineage l USING (definition_id) JOIN json_each(?) n"
        " ON l.family = json_extract(n.value, '$[0]') AND l.name = json_extract(n.value, '$[1]')"
        " WHERE json_extract(v.spec, '$.member_set') IS NULL ORDER BY 1, 2, 3",
        (json.dumps(list(zip(families, names, strict=True))),),
        log=log,
    )
    connection.register(
        "held_definition", _strings(("family", "name", "version", "text", "spec"), rows)
    )


def _newest_as_written(connection: Any) -> str:
    """The workspace's version index as a publish writes it, from the rows alone: each key's
    version that nothing superseded, with the stamps world keeps of it. What the workspace's own
    index says otherwise is kept as its `selection`."""
    (listings,) = _columns(connection.sql("SELECT listing_id FROM listing"))
    connection.register(
        "held_local",
        _strings(("local_id", "listing_id"), [(one, world_listing(one)) for one in listings]),
    )
    standing = (
        " r JOIN held_local l ON l.listing_id = CAST(r.listing_id AS VARCHAR) WHERE NOT EXISTS"
        " (SELECT 1 FROM held_superseded s WHERE s.world_table = '{0}'"
        " AND s.version_id = r.version_id)"
    )
    connection.register(
        "held_adjusted",
        sql_row_hashes(
            connection,
            f"SELECT version_id, {adjusted_close_observation_wire('a')} AS adjusted_hash FROM"
            " (SELECT r.version_id, l.local_id AS listing_id, r.provider_id AS provider,"
            f" r.session_date, r.adjusted_close FROM held_raw_bar{standing.format('raw_bar')}"
            " AND r.adjusted_close IS NOT NULL) a",
            hashed=("adjusted_hash",),
        ),
    )
    stamp = "timezone('UTC', r.source_observed_at)"
    connection.execute(
        "CREATE OR REPLACE TEMP TABLE held_written AS"
        " SELECT 'raw_bar' AS world_table, l.local_id AS listing_id, r.provider_id AS provider,"
        " r.session_date AS day, '' AS action_key, r.version_id,"
        f" r.listing_id AS catalog_listing_id, r.source_payload_digest AS payload_hash,"
        f" {stamp} AS observed_at, h.adjusted_hash,"
        f" CASE WHEN h.adjusted_hash IS NOT NULL THEN {stamp} END AS adjusted_at,"
        " NULL::BIGINT AS exact_volume FROM held_raw_bar r"
        " LEFT JOIN held_adjusted h ON h.version_id = r.version_id"
        f"{standing.format('raw_bar').removeprefix(' r')}"
        " UNION ALL SELECT 'corporate_action', l.local_id, r.provider_id, r.effective_date,"
        f" r.action_id, r.version_id, r.listing_id, r.source_payload_digest, {stamp},"
        f" NULL, NULL, NULL FROM held_corporate_action{standing.format('corporate_action')}"
        " UNION ALL SELECT 'provider_symbol', l.local_id, r.provider_id, r.valid_from, '',"
        " r.version_id, r.listing_id, NULL, NULL, NULL, NULL, NULL"
        f" FROM held_provider_symbol{standing.format('provider_symbol')}"
        f" AND r.provider_id NOT IN {_ALIASES}"
    )
    connection.unregister("held_adjusted")
    connection.unregister("held_local")
    return "held_written"


def _parts(connection: Any) -> Iterator[Part]:
    """The rows `_select` found, a month at a time in one order, so equal rows are equal bytes."""
    yield Part("definition", None, connection.sql("FROM held_definition").to_arrow_table())
    known = " UNION ALL ".join(
        f"SELECT version_id, known_asof FROM held_{table}"
        for table in ("raw_bar", "corporate_action", "provider_symbol")
    )
    for table in DATED:
        at = "moment" if table in _AT or table == "admission" else "known_asof"
        source = f"held_{table}"
        if table == "selection":  # by when its version was known; a key left out has none
            source = f"(SELECT s.*, k.known_asof FROM held_selection s LEFT JOIN ({known}) k"
            source += " USING (version_id))"
        dropped = " EXCLUDE (known_asof)" if table == "selection" else ""
        ordered = connection.sql(
            f"SELECT CASE WHEN isfinite({at}) THEN {_MONTH.format(at)} END AS held_month,"
            f" *{dropped} FROM {source} ORDER BY ALL NULLS FIRST"
        )
        for part in _months(table, ordered):
            if part.rows.num_rows or table not in LATER:
                yield part


def _months(table: str, ordered: Any) -> Iterator[Part]:
    """A table's rows, read once in the order of their `held_month` and cut where it changes, so
    one month is held at a time. A table without rows is one part, which says its columns."""
    held: list[pa.RecordBatch] = []
    month: str | None = None

    def part() -> Part:
        return Part(table, month, pa.Table.from_batches(held, columns).combine_chunks())

    with ordered.to_arrow_reader(market_snapshots.RECORD_BATCH_ROWS) as batches:
        columns = batches.schema.remove(batches.schema.get_field_index("held_month"))
        for batch in batches:
            runs, start = pc.run_end_encode(batch.column("held_month")), 0
            named = runs.values.to_numpy(zero_copy_only=False)
            rows = batch.drop_columns("held_month")
            for one, end in zip(named, runs.run_ends.to_numpy(), strict=True):
                if held and one != month:
                    yield part()
                    held.clear()
                month = one
                held.append(rows.slice(start, end - start))
                start = end
    yield part()


def name(part: Part) -> str:
    """A part's table as a backup's entry names it."""
    dated = part.month is not None or part.table not in DATED
    return part.table if dated else UNDATED + part.table


WHOLE: Final = frozenset({"definition", *(UNDATED + table for table in (*DATED, *ENDED))})
"""The parts of no month, as a backup's entries name them."""


def known_form(form: str) -> None:
    """Refuse by name rows in a form this product does not know."""
    if form != FORMAT:
        raise DataError(
            f"the backup keeps its prices as {form}, which this product does not know;"
            " restore it with the newer product that wrote it",
            code="market_data_ops.backup_prices_newer",
        )


def encode(rows: pa.Table) -> memoryview:
    """A part's bytes: equal rows give equal ones, whatever time zone the machine is in."""
    sink = pa.BufferOutputStream()
    parquet.write_table(rows, sink, compression="zstd", store_schema=False, write_statistics=False)
    return memoryview(sink.getvalue())


def _files(folder: Path, table: str) -> list[Path]:
    """The files a restore left of one table: its months, and its rows of no day."""
    months, whole = folder / table, folder / f"{UNDATED if table in DATED else ''}{table}.parquet"
    found = sorted(months.iterdir()) if months.is_dir() else []
    return [*found, *([whole] if whole.is_file() else [])]


def _has(folders: Sequence[Path], table: str) -> bool:
    """Whether a restore left a file of the table: it leaves none of a later table that had no row,
    or that the backup's product did not keep."""
    return any(_files(folder, table) for folder in folders)


def _rows(folders: Sequence[Path], table: str) -> str:
    """One table's rows in the files a restore left, as a relation: of several stores each row
    once, since a company may stand in more than one."""
    files = [f"'{sql_path(path)}'" for folder in folders for path in _files(folder, table)]
    rows = f"read_parquet([{', '.join(files)}], union_by_name => true)"
    return rows if len(folders) == 1 else f"(SELECT DISTINCT * FROM {rows})"


def _load(connection: Any, *folders: Path) -> None:
    """Read the rows a restore left in `folders` as the temporary tables `held_<table>`."""
    for table in DATED:
        _load_one(connection, folders, table)
    _load_one(connection, folders, "definition")


def _load_one(connection: Any, folders: Sequence[Path], table: str) -> None:
    if not _has(folders, table):  # made before it was kept, or empty
        if table in LATER:
            return
        assert table == "admission"
        connection.execute(
            "CREATE OR REPLACE TEMP TABLE held_admission AS SELECT NULL::VARCHAR AS admission_id,"
            " NULL::TIMESTAMPTZ AS moment WHERE false"
        )
        return
    ids = _UUIDS.get(table, ("version_id", "listing_id"))
    casts = ", ".join(f"CAST({column} AS UUID) AS {column}" for column in ids)
    replaced = f" REPLACE ({casts})" if casts else ""
    connection.execute(
        f"CREATE OR REPLACE TEMP TABLE held_{table} AS SELECT *{replaced}"
        f" FROM {_rows(folders, table)}"
    )
    if (by := _BY.get(table)) is not None:
        connection.execute(f"ALTER TABLE held_{table} ADD COLUMN IF NOT EXISTS {by} VARCHAR")


def select_again(connection: Any, folder: Path) -> None:
    """Give a restored workspace's market store the version index its backup was made with, from
    the rows in `folder`, which world has once a Host opens the workspace."""
    _load(connection, folder)
    key = "world_table, listing_id, provider, day, action_key"
    columns = ", ".join(
        column for column, _ in table_columns(connection, market_snapshots.VERSIONS)
    )
    connection.execute(
        f"INSERT INTO {market_snapshots.VERSIONS} SELECT {columns}"
        f" FROM {_newest_as_written(connection)}"
        f" ANTI JOIN held_selection USING ({key})"
        f" UNION ALL SELECT {columns} FROM held_selection WHERE version_id IS NOT NULL"
    )
    # The journal goes on after its last number, and names every profile and every correction, so
    # that the publish of the first start writes them into the log it opens on.
    numbered = [f"SELECT max(seq) AS n FROM {JOURNAL}"] + [
        f"SELECT max(reapplied_seq) FROM {table}"
        for table in REVISED
        if "reapplied_seq" in dict(table_columns(connection, table))
    ]
    (last,) = storage.first(
        connection.execute(f"SELECT 1 + coalesce(max(n), 0) FROM ({' UNION ALL '.join(numbered)})")
    )
    connection.execute(f"CREATE OR REPLACE SEQUENCE market_delta_seq START {int(last)}")
    connection.execute(
        f"INSERT INTO {JOURNAL} BY NAME SELECT nextval('market_delta_seq') AS seq, kind,"
        " market_profile_id AS scope, make_timestamp(a.cutoff_us) AS observed_at"
        f" FROM market_profile, {market_snapshots.ANCHOR} a,"
        " (VALUES ('reference'), ('universe')) k(kind)"
    )
    revised = " UNION ALL ".join(
        f"SELECT '{kind}' AS kind, observed_at, revision_id FROM {table}"
        for table, kind in REVISED.items()
    )
    connection.execute(
        f"INSERT INTO {JOURNAL} BY NAME SELECT nextval('market_delta_seq') AS seq, * FROM"
        f" (SELECT * FROM ({revised}) ANTI JOIN {JOURNAL} USING (revision_id) ORDER BY ALL)"
    )


def refuse_unfit(folder: Path, root: Path) -> None:
    """Refuse by name, before a restored workspace stands, rows the catalog of `root` holds with
    another content; a root that holds no catalog yet refuses none."""
    with history.catalog_session(root) as lake, _log_connection(root) as log:
        if lake is not None and log is not None:
            _refuse_conflicts(lake, log, folder)


def _refuse_conflicts(lake: Any, log: Any, *folders: Path) -> None:
    """Refuse by name, of all the tables at once, rows the catalog holds with another content."""
    ids, columns = _ids(lake, log), _world_columns(lake)
    refuse_conflict(
        lake,
        {
            table: (_by_this_log(_rows(folders, table), ids, kinds), kinds)
            for table, kinds in columns.items()
            if kinds and (table not in LATER or _has(folders, table))
        },
    )


def admit(workspace: Path, workspace_id: str) -> int | None:
    """A Host's open: write to world the prices a restore left in the workspace's folders, as they
    were known, before anything reads or publishes there. World has each version once, so an open
    cut short is finished by the next one. The rows leave a folder when world has them all.
    Returns the versions written; None where a restore left none."""
    for folder in (*FOLDERS.values(), MEMBERS):
        if (done := workspace / folder.with_name(folder.name + _ADMITTED)).is_dir():
            # an open that ended before the folder was gone
            shutil.rmtree(done)
    port = history.store()
    folders = {**FOLDERS, FILING: MEMBERS}
    left = {file: workspace / one for file, one in folders.items() if (workspace / one).is_dir()}
    if port is None or not left:
        return None
    started = port.log.clock()
    lacking = {table for table in LATER if not _has(tuple(left.values()), table)}
    own = "starts_with(r.universe_id, '{}/')".format(workspace_id.replace("'", "''"))
    with port.writing() as lake:
        with port.log.reading() as log:
            _refuse_conflicts(lake, log, *left.values())  # before the first table is carried
        for table in LATER:
            if table not in lacking:
                port.stand(table)
        try:
            # The stores as one set: a version one of them has and another lacks is not this
            # machine's own, which it would be to a second carry.
            _load(lake, *left.values())
            _register(lake)
            _admissions(port.log, lake)
            files, named = _columns(
                lake.sql(
                    " UNION ".join(
                        f"SELECT '{file}' AS file, name FROM {_rows((folder,), 'definition')}"
                        " WHERE family = 'provider'"
                        for file, folder in left.items()
                    )
                    + " ORDER BY ALL"
                )
            )
            provider = port.log.require_lineage("provider", CALENDARS)
            (markets,) = _columns(
                lake.sql(
                    "SELECT DISTINCT market_id FROM temp.held_listing UNION"
                    " SELECT DISTINCT market_id FROM temp.held_session ORDER BY 1"
                )
            )
            for mic in markets:
                port.market_id(mic, provider)
            columns, written = _world_columns(lake), 0
            with port.log.reading() as log:
                ids = _ids(lake, log)

            def carry(table: str, only: str = "true") -> int:
                mine = columns[table] | {"admission_id": "VARCHAR"}
                rows = _by_this_log(f"temp.held_{table}", ids, mine)
                ended, again = (
                    f"SELECT version_id, moment{also} FROM temp.held_{which}"
                    f" WHERE world_table = '{table}'"
                    for which, also in (("superseded", ", by_admission_id"), ("rewritten", ""))
                )
                carried: int = port.carry_known(table, f"{rows} WHERE {only}", ended, again)
                return carried

            for table in CARRIED:
                if table in lacking:
                    continue
                written += carry(table, f"NOT {own}" if table == "universe_member" else "true")
            # A profile's own universe has its id from its first manifest, whose symbols are read
            # from the prices just written. A company that was asked about is in no universe.
            if WORKSPACE_MARKET_DATA_DATABASE_FILENAME in left:
                _admit_manifests(workspace / WORKSPACE_MARKET_DATA_DATABASE_FILENAME, workspace_id)
            with port.log.reading() as log:
                ids = _ids(lake, log)
            written += carry("universe_member", own)
        finally:
            lake.execute(
                "; ".join(f"DROP TABLE IF EXISTS temp.held_{one}" for one in (*DATED, "definition"))
            )
    # The rows are this workspace's own, published: a publish now takes what its journal names.
    for file in left.keys() & FOLDERS.keys():
        published = {"dataset": dataset_of(Path(file)), "journal": None, "rows": {}}
        own_providers = [name for one, name in zip(files, named, strict=True) if one == file]
        _record_admission_summary(workspace_id, own_providers, published, started)
    history.flush()
    for folder in left.values():
        done = folder.with_name(folder.name + _ADMITTED)
        folder.rename(done)
        shutil.rmtree(done)
    return written


def _admit_manifests(database: Path, workspace_id: str) -> None:
    """Register in this machine's log the lists a restored store of prices has."""
    with closing(open_workspace_database(database, read_only=True)) as connection:
        market_snapshots.bind_market_reads(connection, database)
        reader = UniverseWorkspaceReader(database.parent, through=connection)
        (manifests,) = _columns(
            connection.sql(
                "SELECT manifest_id FROM universe_manifest"
                " ORDER BY market_profile_id, as_of_date, manifest_id"
            )
        )
        for manifest in manifests:
            admit_universe_manifest(
                reader._workspace_load_universe_manifest(manifest), workspace_id
            )


def _register(lake: Any) -> None:
    """Register the names the rows carry in this machine's log, each version it lacks."""
    history.define("provider", CALENDARS, PROVIDERS[CALENDARS])  # a session's market is named by it
    columns = "family, name, CAST(version AS BIGINT) AS version, text, spec"
    held = _columns(lake.sql(f"SELECT {columns} FROM temp.held_definition ORDER BY ALL"))
    for family, name, version, text, spec in zip(*held, strict=True):
        history.define(family, name, text, json.loads(spec), version=int(version))


def _admissions(log: Any, lake: Any) -> None:
    """Tell this machine's log of each admission the rows came by, with when it was committed: it
    is no snapshot of this catalog and brought no row here by itself."""
    known = {str(one) for (one,) in log.read("SELECT admission_id FROM admission")}
    held = _columns(
        lake.sql("SELECT admission_id, epoch_us(moment) FROM temp.held_admission ORDER BY 2, 1")
    )
    nothing: dict[str, Any] = {"provider_id": None, "dataset": "carried", "catalog_snapshot": None}
    nothing |= {"row_count": 0, "parts": []}
    log.record_set(
        [
            (*("admission.committed", ("admission", one)), nothing | {"known_us": int(us)}, None)
            for one, us in zip(*held, strict=True)
            if one not in known
        ],
        node="store",
        actor=("host", "store"),
    )


def _ids(lake: Any, log: Any) -> str:
    """The ids this machine gave each named provider, universe, scheme and market."""
    rows = _log_rows(
        "SELECT family, name, definition_id FROM definition_name"
        " WHERE family IN ('provider', 'universe', 'sector_scheme')",
        (),
        log=log,
    )
    markets = _columns(
        lake.sql(
            "SELECT 'market', m.mic, CAST(m.market_id AS VARCHAR) FROM lake.world.market m"
            " WHERE NOT m.retracted AND NOT EXISTS (SELECT 1 FROM lake.world.superseded s"
            " WHERE s.table_id = world_table_id('market') AND s.version_id = m.version_id)"
        )
    )
    known = [*rows, *zip(*markets, strict=True)]
    lake.register("carried_ids", _strings(("family", "name", "id"), known))
    return "carried_ids"


def _world_columns(lake: Any) -> dict[str, dict[str, str]]:
    """The columns of each world table a backup carries, and their types."""
    tables, columns, kinds = _columns(
        lake.sql(
            "SELECT table_name, column_name, data_type FROM duckdb_columns() WHERE"
            " database_name = 'lake' AND schema_name = 'world' AND column_name <> 'admission_id'"
            " ORDER BY table_name, column_index"
        )
    )
    found: dict[str, dict[str, str]] = {table: {} for table in CARRIED}
    for table, column, kind in zip(tables, columns, kinds, strict=True):
        if table in found:
            found[table][column] = kind
    return found


def _by_this_log(rows: str, ids: str, kinds: Mapping[str, str]) -> str:
    """The carried `rows` of a table with this machine's ids in place of names."""
    chosen = []
    for column, kind in kinds.items():
        value = f"r.{column}"
        if family := _NAMES.get(column):
            value = f"(SELECT id FROM {ids} n WHERE n.family = '{family}' AND n.name = {value})"
        chosen.append(f"CAST({value} AS {kind}) AS {column}")
    return f"SELECT {', '.join(chosen)} FROM {rows} r"
