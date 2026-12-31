"""A workspace's references to committed market versions."""

from __future__ import annotations

import struct
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from concurrent.futures import Future, wait
from contextlib import closing, contextmanager
from contextvars import ContextVar, copy_context
from datetime import date
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import RLock
from typing import Any, Final
from uuid import UUID, uuid4

import pyarrow as pa
import pyarrow.compute as pc

from alphalattice.capabilities.domain_contracts.bounded_memo import (
    STAGE_WIRE_BYTES,
    BoundedMemo,
    StageBlake3,
)
from alphalattice.capabilities.domain_contracts.environment import file_trust
from alphalattice.capabilities.domain_contracts.spans import spanned
from alphalattice.control.workspace_runtime.database import (
    SELECTION_READER,
    MarketProjection,
    WorkspaceDatabase,
    bind_each_connection,
    market_projection_owner,
    table_columns,
)
from alphalattice.control.workspace_runtime.verified_facts import (
    file_fact,
    full_proof,
    stage_sealed_file_fact,
)
from alphalattice.foundation.data_layer import history
from alphalattice.foundation.data_layer.root import attached_output
from alphalattice.foundation.data_layer.store_move import left
from alphalattice.kernel import storage
from alphalattice.kernel.execution import execution_port
from alphalattice.kernel.identity import canonical_json, fold_file, identity_blake3, tagged_blake3

RECORD_BATCH_ROWS: Final = 4_096
"""Keep a projected Market record read within one batch of rows."""

VERSIONS = "market_catalog_version"
"""The workspace's exact current market version per local market key."""
ANCHOR = "market_catalog_anchor"
INDEX_REVISION: Final = "index_revision"
"""The anchor's marker of the version index, minted by each placement (`place_versions`) and by
nothing else: a held selection is read again when it moves, not when a pending write lands."""
UNIVERSE_SELECTION: Final = "universe_manifest_selection"
type _ReadKey = tuple[str, object]
_READ: BoundedMemo[_ReadKey, tuple[MarketProjection, set[str | UUID]]] = BoundedMemo(capacity=4)
"""Up to four projections, one per catalog root and selection (its anchor and sealed revision),
each with the readers holding it (a Task; outside any Task, a call or a connection): read once
while any holds it, and dropped at the last one's release."""
_READ_LOCK = RLock()
"""Orders a reader's admission against a release: a reader takes the held projection before it is
dropped, or reads the selection again after it."""
DATES = {
    "raw_bar": "session_date",
    "corporate_action": "effective_date",
    "provider_symbol": "valid_from",
}
OVERLAYS = {
    "raw_daily_bar_current": ("committed_raw_bars", "listing_id, provider, session_date"),
    "provider_adjusted_close_current": (
        "committed_adjusted_closes",
        "listing_id, provider, session_date",
    ),
    "corporate_action_current": (
        "committed_corporate_actions",
        "listing_id, provider, effective_date, action_kind",
    ),
    "provider_symbol_mapping": ("committed_mappings", "listing_id, provider, effective_from"),
}


def read_records[T](
    reader: Iterable[pa.RecordBatch], publish: Callable[[tuple[Any, ...]], T]
) -> Iterator[T]:
    """Build a returned Market record at the boundary, one Arrow batch at a time."""
    for batch in reader:
        columns = []
        for column in batch.columns:
            kind = column.type
            # Arrow's NumPy bridge casts a nullable integer to double unless its
            # bitmap is carried separately. Preserve the full integer payload.
            values = (
                pc.fill_null(column, pa.scalar(0, kind))
                if pa.types.is_integer(kind) and column.null_count
                else column
            ).to_numpy(zero_copy_only=False)
            if pa.types.is_date(kind):
                values = values.astype("datetime64[D]")
            elif pa.types.is_timestamp(kind):
                values = values.astype("datetime64[us]")
            boxed = values.astype(object)
            if column.null_count:
                boxed[pc.is_null(column).to_numpy(zero_copy_only=False)] = None
            columns.append(boxed)
        yield from map(publish, zip(*columns, strict=True))


@contextmanager
def records[T](
    connection: Any,
    query: str,
    params: Sequence[object],
    publish: Callable[[tuple[Any, ...]], T],
) -> Iterator[Iterator[T]]:
    """Keep a projected read open until its Market records have been consumed."""
    with (
        closing(connection.sql(query, params=params)) as relation,
        relation.to_arrow_reader(RECORD_BATCH_ROWS) as reader,
    ):
        yield read_records(reader, publish)


def install(connection: Any) -> None:
    """Install the version index for a new catalog-backed workspace."""
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS market_catalog_version (
            world_table VARCHAR NOT NULL,
            listing_id VARCHAR NOT NULL,
            provider VARCHAR NOT NULL,
            day DATE NOT NULL,
            action_key VARCHAR NOT NULL,
            version_id UUID NOT NULL,
            catalog_listing_id UUID NOT NULL,
            payload_hash VARCHAR,
            observed_at TIMESTAMP,
            adjusted_hash VARCHAR,
            adjusted_at TIMESTAMP,
            exact_volume BIGINT,
            PRIMARY KEY (world_table, listing_id, provider, day, action_key)
        )
        """
    )
    connection.execute(
        "CREATE TABLE IF NOT EXISTS market_catalog_anchor ("
        "singleton BOOLEAN PRIMARY KEY CHECK (singleton), snapshot_id BIGINT NOT NULL,"
        "cutoff_us BIGINT NOT NULL, index_revision VARCHAR)"
    )


def _ensure_index_revision(connection: Any) -> None:
    """Add the anchor's index revision to a workspace installed before it had one."""
    if INDEX_REVISION not in dict(table_columns(connection, ANCHOR)):
        connection.execute(f"ALTER TABLE {ANCHOR} ADD COLUMN {INDEX_REVISION} VARCHAR")


def enabled(connection: Any) -> bool:
    """Existing physical market stores have no version index."""
    return storage.first(
        connection.execute(
            "SELECT EXISTS (SELECT 1 FROM duckdb_tables() WHERE database_name = current_database()"
            " AND schema_name = 'main' AND table_name = ?)",
            [VERSIONS],
        )
    )[0]


def anchored(connection: Any) -> bool:
    """Whether the workspace has published its first version selection, read once per database
    instance: every connection a workspace opens asks."""
    return connection.market_fact(
        "published",
        lambda: (
            connection.market_fact("indexed", lambda: enabled(connection))
            and storage.first(connection.execute(f"SELECT 1 FROM {ANCHOR}")) is not None
        ),
    )


def closed_selection(connection: Any, database: Path) -> tuple[int, int] | None:
    """A fully published workspace selection that can be kept without market bodies."""
    if not enabled(connection):
        return None
    anchor = storage.first(connection.execute(f"SELECT snapshot_id, cutoff_us FROM {ANCHOR}"))
    if anchor is None:
        raise ValueError("market_data_ops.catalog_selection_unpublished")
    checks = " OR ".join(
        f"EXISTS (SELECT 1 FROM {pending_table(database, table)})" for table in OVERLAYS
    )
    (pending,) = storage.first(connection.execute(f"SELECT {checks}"))
    if pending:
        raise ValueError("market_data_ops.catalog_selection_unpublished")
    return int(anchor[0]), int(anchor[1])


def recorded_source_counts(
    connection: Any, database: Path, listing_ids: Sequence[str], through: date, *, indexed: bool
) -> tuple[tuple[Any, ...], tuple[Any, ...]] | None:
    """Read coverage from the selected versions and the writer's unpublished market keys.

    An older store or a repair can leave bodies without journal keys. Check their keys and use
    the named physical read in that case, since the writer did not record a complete answer.
    """
    selected = indexed and _published(connection) is not None
    has_keys = "row_key" in dict(table_columns(connection, "market_delta"))
    if not (selected or has_keys):
        return None
    published = (
        f"SELECT world_table, listing_id, provider, day, action_key FROM {VERSIONS}"
        " WHERE world_table IN ('raw_bar', 'corporate_action')"
        if selected
        else "SELECT NULL::VARCHAR, NULL::VARCHAR, NULL::VARCHAR, NULL::DATE,"
        " NULL::VARCHAR WHERE false"
    )
    pending = (
        "SELECT DISTINCT CASE kind WHEN 'bars' THEN 'raw_bar' ELSE 'corporate_action' END,"
        " listing_id, provider, day, row_key FROM market_delta WHERE row_key IS NOT NULL"
        if has_keys
        else "SELECT NULL, NULL, NULL, NULL, NULL WHERE false"
    )
    raw = pending_table(database, "raw_daily_bar_current")
    action = pending_table(database, "corporate_action_current")
    columns = "world_table, listing_id, provider, day, action_key"
    unpublished = (
        not selected
        or storage.first(
            connection.execute(
                f"SELECT EXISTS (FROM {raw}) OR EXISTS (FROM {action}) OR EXISTS ({pending})"
            )
        )[0]
    )
    if unpublished:
        sources = f"""
            WITH published({columns}) AS ({published}), pending({columns}) AS ({pending}),
                 bodies AS (
                     SELECT 'raw_bar', listing_id, provider, session_date, '' FROM {raw}
                     UNION ALL
                     SELECT 'corporate_action', listing_id, provider, effective_date, action_kind
                     FROM {action}
                 ), unrecorded AS (
                     (FROM bodies EXCEPT FROM pending) UNION ALL (FROM pending EXCEPT FROM bodies)
                 ), keys AS (
                     FROM published
                     UNION ALL FROM pending ANTI JOIN published
                       USING (world_table, listing_id, provider, day, action_key)
                 )
        """
        unrecorded = "EXISTS (FROM unrecorded)"
    else:
        sources = f"WITH keys({columns}) AS ({published})"
        unrecorded = "false"
    row = storage.first(
        connection.execute(
            f"""
            {sources}
            SELECT {unrecorded},
                   count(*) FILTER (WHERE world_table = 'raw_bar'),
                   min(day) FILTER (WHERE world_table = 'raw_bar'),
                   max(day) FILTER (WHERE world_table = 'raw_bar'),
                   count(DISTINCT listing_id) FILTER (WHERE world_table = 'raw_bar'),
                   count(*) FILTER (WHERE world_table = 'corporate_action'),
                   min(day) FILTER (WHERE world_table = 'corporate_action'),
                   max(day) FILTER (WHERE world_table = 'corporate_action')
            FROM keys
            WHERE listing_id IN (SELECT unnest(?)) AND day <= ?
            """,
            [list(listing_ids), through],
        )
    )
    return None if row[0] else (row[1:5], row[5:])


def source_reapplications(
    connection: Any, listing_ids: Sequence[str], through: date
) -> list[tuple[Any, ...]]:
    """Read the latest writer-reapplied transition in each source key's admitted history."""
    queries = [
        f"SELECT '{kind}' AS kind, listing_id, provider, {day} AS day,"
        f" {action} AS action_kind, revision_id, reapplied_seq FROM {table}"
        " WHERE reapplied_seq IS NOT NULL"
        for kind, table, day, action in (
            ("bar", "bar_revision", "session_date", "''"),
            ("action", "corporate_action_revision", "effective_date", "action_kind"),
        )
        if "reapplied_seq" in dict(table_columns(connection, table))
    ]
    if not queries:
        return []
    union = " UNION ALL ".join(queries)
    with records(
        connection,
        f"""
        SELECT kind, listing_id, provider, day, action_kind, revision_id
        FROM ({union})
        WHERE listing_id IN (SELECT unnest(?)) AND day <= ?
        QUALIFY row_number() OVER (
            PARTITION BY kind, listing_id, provider, day, action_kind ORDER BY reapplied_seq DESC
        ) = 1
        ORDER BY ALL
        """,
        [listing_ids, through],
        tuple,
    ) as selected:
        return list(selected)


def _write_archived_table(
    connection: Any, target: str, table: pa.Table, *, spill: Path | None = None
) -> dict[str, str]:
    """Write a portable relation and, when freezing an index, hash its typed input."""
    connection.register("selected_universe", table)
    try:
        connection.execute(f"INSERT INTO {target} FROM selected_universe")
        digests = {}
        if spill is not None:
            columns = connection.sql(f"DESCRIBE SELECT * FROM {target}").to_arrow_table()
            positions = [f"c{index}" for index in range(len(columns))]
            # INSERT maps the archive's columns by position and casts to the target types.
            projection = [
                f'CAST({position} AS {kind}) AS "' + name.replace('"', '""') + '"'
                for position, name, kind in zip(
                    positions,
                    columns["column_name"].to_numpy(zero_copy_only=False),
                    columns["column_type"].to_numpy(zero_copy_only=False),
                    strict=True,
                )
            ]
            query = (
                f"SELECT {', '.join(projection)} FROM selected_universe"
                f" AS archived({', '.join(positions)})"
            )
            digests = _table_digests(connection, query, table.num_rows, spill)
    finally:
        connection.unregister("selected_universe")
    connection.execute(f"COMMENT ON TABLE {target} IS NULL")
    return digests


def _drop_left(connection: Any, catalog: str, tables: list[str]) -> None:
    """Drop these tables from a copy, and the views an earlier release kept that read them."""
    (views,) = storage.first(
        connection.execute(
            "SELECT coalesce(list(view_name), []) FROM duckdb_views() WHERE NOT internal"
            " AND database_name = ? AND list_has_any(regexp_extract_all(sql, '\\w+'), ?)",
            [catalog, tables],
        )
    )
    gone = [*(("VIEW", name) for name in views), *(("TABLE", name) for name in tables)]
    connection.execute(";".join(f'DROP {kind} {catalog}.main."{name}"' for kind, name in gone))


@spanned("write", "selection_index")
def write_selection_index(
    connection: Any,
    database: Path,
    destination: Path,
    *,
    scratch: Path | None,
    archive: Mapping[str, pa.Table] | None = None,
) -> tuple[int, int, str]:
    """Freeze the published index and supporting tables without any market bodies: the
    selection's snapshot and cutoff, and the frozen file's logical content (`content_hash`, its
    spill in `scratch`), hashed from the copy's inputs in the same transaction. The copied tables
    have no key: it guards a table that is written, and its index took a quarter of the file.
    Refused by name with no scratch before anything is written. Its archived universe rows have the
    same columns and values as a workspace that kept them locally. It takes none of the tables an
    upgrade left behind for the release before it: a file that holds them answers from them, as one
    that release froze does."""
    if scratch is None:
        raise ValueError("market_data_ops.content_hash_scratch_unowned")
    if destination.exists():
        raise ValueError("market_data_ops.catalog_selection_unpublished")
    (source,) = storage.first(connection.execute("SELECT current_database()"))
    archive = dict(archive or {})
    quoted = '"' + source.replace('"', '""') + '"'
    contents = {}
    with attached_output(connection, destination, name="frozen_selection"):
        with (
            storage.transaction(connection),
            TemporaryDirectory(prefix="content-hash-", dir=scratch) as spill_path,
        ):
            spill = Path(spill_path)
            selected = closed_selection(connection, database)
            if selected is None:
                raise ValueError("market_data_ops.catalog_selection_unpublished")
            connection.execute(f"COPY FROM DATABASE {quoted} TO frozen_selection (SCHEMA)")
            names = _main_tables(connection, source)
            if stays := left(database.parent).intersection(names):
                _drop_left(connection, "frozen_selection", sorted(stays))
                names = [name for name in names if name not in stays]
            if UNIVERSE_SELECTION in names:
                if "universe_manifest" not in archive and storage.first(
                    connection.execute(f"SELECT 1 FROM {UNIVERSE_SELECTION} LIMIT 1")
                ):
                    raise ValueError("market_data_ops.catalog_selection_unavailable")
                connection.execute("DROP TABLE frozen_selection.universe_manifest_selection")
            live_columns = {
                table: ", ".join(held)
                for table, columns in (
                    ("market_profile", ("input_revision", "told_through")),
                    ("market_delta", ("row_key",)),
                    (ANCHOR, (INDEX_REVISION,)),
                )
                for has in (dict(table_columns(connection, table)),)
                if (held := [column for column in columns if column in has])
            }
            for table in ("bar_revision", "corporate_action_revision"):
                if "reapplied_seq" in dict(table_columns(connection, table)) and not storage.first(
                    connection.execute(
                        f"SELECT 1 FROM {table} WHERE reapplied_seq IS NOT NULL LIMIT 1"
                    )
                ):
                    live_columns[table] = "reapplied_seq"
                    if table in archive:
                        archive[table] = archive[table].drop_columns("reapplied_seq")
            for name in names:
                if name == UNIVERSE_SELECTION:
                    continue
                table = '"' + name.replace('"', '""') + '"'
                target = f"frozen_selection.main.{table}"
                column = live_columns.get(name)
                select = f"SELECT * EXCLUDE ({column})" if column is not None else "SELECT *"
                query = f"{select} FROM {quoted}.main.{table}"
                if name in OVERLAYS:
                    contents[name] = _table_digests(connection, f"{query} LIMIT 0", 0, spill)
                    continue
                if column is not None or name not in archive:  # without its live column
                    connection.execute(f"CREATE OR REPLACE TABLE {target} AS {query} WITH NO DATA")
                if name in archive:
                    contents[name] = _write_archived_table(
                        connection, target, archive[name], spill=spill
                    )
                else:
                    (rows,) = storage.first(connection.execute(f"INSERT INTO {target} {query}"))
                    contents[name] = _table_digests(connection, query, int(rows), spill)
        return (*selected, _content_digest(contents))


_CONTENT_VERSION: Final = 1
"""The version of `content_hash`'s encoding: a change to it moves every sealed index's identity."""

CONTENT_FACT: Final = f"market-index-content-v{_CONTENT_VERSION}"
"""The verification center's kind for a frozen index's `content_hash`, bound to the file's
digest: its writer records it at the freeze, and a later check reads it while the digest holds."""

_BATCH_ROWS: Final = 1 << 16
"""The sorted rows `content_hash` holds at once: one record batch of one table."""
_DIGEST_THREADS: Final = 8
"""The most threads one table's columns are hashed on, within the holder's grant: an execution
setting, since each column's digest is its own byte stream whatever thread takes it."""


def content_hash(connection: Any, catalog: str, *, scratch: Path | None) -> str:
    """The logical content of the database `catalog` names: each main table's rows sorted by
    every column; per column, BLAKE3 (tagged `blake3:`) over its name, its Arrow type, its
    validity mask and its values with each null slot set to the type's zero and every NaN to one
    canonical NaN; then BLAKE3 (tagged) over the canonical JSON of the encoding's version and each
    table's name and column digests. Never a file's bytes or a writer's version, so neither
    DuckDB's padding nor a library upgrade moves it.

    The sorted rows stream in record batches. A stage holds a bounded column wire for reuse
    while its exact bytes still match. Larger columns keep streaming. Each column's validity
    comes first, its length the table's row count. Its values follow the whole validity. Each batch
    writes them in their final form to the caller's owned `scratch`, so the column can add their
    total length before their bytes. A missing scratch directory is refused by name."""

    if scratch is None:
        raise ValueError("market_data_ops.content_hash_scratch_unowned")
    contents = {}
    quoted_catalog = '"' + catalog.replace('"', '""') + '"'
    tables = _main_tables(connection, catalog)
    relations = [f'{quoted_catalog}.main."' + name.replace('"', '""') + '"' for name in tables]
    with TemporaryDirectory(prefix="content-hash-", dir=scratch) as spill:
        # The counts and sorted rows read the same transaction snapshot or read-only file.
        if len(relations) == 1:
            counts = storage.first(connection.execute(f"SELECT count(*) FROM {relations[0]}"))
        elif relations:
            statements = " UNION ALL ".join(
                f"SELECT {index} AS table_ordinal, count(*) AS row_count FROM {relation}"
                for index, relation in enumerate(relations)
            )
            (counts,) = storage.first(
                connection.execute(
                    f"SELECT list(row_count ORDER BY table_ordinal) FROM ({statements})"
                )
            )
        else:
            counts = ()
        for name, relation, rows in zip(tables, relations, counts, strict=True):
            contents[name] = _table_digests(
                connection, f"SELECT * FROM {relation}", int(rows), Path(spill)
            )
    return _content_digest(contents)


def _main_tables(connection: Any, catalog: str) -> list[str]:
    (tables,) = storage.first(
        connection.execute(
            "SELECT coalesce(list(table_name ORDER BY table_name), []) FROM duckdb_tables()"
            " WHERE database_name = ? AND schema_name = 'main'",
            [catalog],
        )
    )
    return list(tables)


def _content_digest(contents: dict[str, dict[str, str]]) -> str:
    encoded = canonical_json({"version": _CONTENT_VERSION, "tables": contents}).encode("utf-8")
    return tagged_blake3(identity_blake3(encoded))


def _table_digests(connection: Any, query: str, rows: int, spill: Path) -> dict[str, str]:
    sorted_rows = connection.sql(f"SELECT * FROM ({query}) AS content ORDER BY ALL")
    with sorted_rows.to_arrow_reader(_BATCH_ROWS) as batches:
        return _streamed_digests(batches, rows, spill)


def _streamed_digests(batches: pa.RecordBatchReader, rows: int, spill: Path) -> dict[str, str]:
    """Each column's digest over one pass of the table's batches (`content_hash`).

    The columns are independent byte streams, so they are hashed side by side: each batch's
    columns go to the held threads, and the next batch is read once they finish, so a column
    takes its batches in order and one batch is held at a time, as when they ran in turn. Each
    call runs in a copy of the caller's context, so its stage digests are the caller's."""
    columns: list[_Column] = []
    try:
        wire_limit = STAGE_WIRE_BYTES // max(1, len(batches.schema))
        for index, field in enumerate(batches.schema):
            columns.append(_Column(field, rows, spill / str(index), wire_limit))
        pool = execution_port().held_threads(
            "content-digest", workers=max(1, min(len(columns), _DIGEST_THREADS))
        )
        running: list[Future[None]] = []
        try:
            for batch in batches:
                running = [
                    pool.submit(copy_context().run, column.take, array)
                    for column, array in zip(columns, batch.columns, strict=True)
                ]
                wait(running)
                for future in running:
                    future.result(timeout=0)
            running = [pool.submit(copy_context().run, column.digest) for column in columns]
            wait(running)
            return {
                column.name: future.result(timeout=0)
                for column, future in zip(columns, running, strict=True)
            }
        finally:
            wait(running)
    finally:
        for column in columns:
            column.close()


class _Column:
    """One column's digest as its batches arrive: its name, its Arrow type, its validity, then
    its values, each part length-prefixed so no two columns share a byte stream. A type the index
    does not hold is refused by name once the column holds a value."""

    def __init__(self, field: pa.Field, rows: int, spill: Path, wire_limit: int) -> None:
        self.name, kind = field.name, field.type
        self.values = _values_encoder(self.name, kind) if rows else None
        self.hasher = StageBlake3(wire_limit)
        for part in (self.name.encode("utf-8"), str(kind).encode("utf-8")):
            self.hasher.update(struct.pack("<Q", len(part)) + part)
        self.hasher.update(struct.pack("<Q", rows))  # one validity byte a row
        text = self.values is _text_values
        self.paths = [spill.with_name(f"{spill.name}-{part}") for part in range(1 + text)]
        self.files = [path.open("wb") for path in self.paths]

    def take(self, array: pa.Array) -> None:
        """Hash this batch's validity and write its values parts."""
        self.hasher.update(_fixed_bytes(pc.is_valid(array).cast(pa.uint8())))
        if self.values is not None:
            for file, part in zip(self.files, self.values(array), strict=True):
                file.write(part)

    def digest(self) -> str:
        """The column's digest, its values read back in order after the whole validity."""
        for file in self.files:
            file.close()
        sizes = [path.stat().st_size for path in self.paths]
        self.hasher.update(struct.pack("<Q", sum(sizes)))
        for path, size in zip(self.paths, sizes, strict=True):
            if not size:
                continue
            if self.hasher.fits(size):
                with path.open("rb") as handle:
                    payload = handle.read(size + 1)
                if len(payload) == size:
                    self.hasher.update(payload)
                    continue
            fold_file(self.hasher.streaming(), path)
        return self.hasher.tagged_digest()

    def close(self) -> None:
        """Release the column's files; the scratch folder's owner removes what is left."""
        for file in self.files:
            file.close()
        for path in self.paths:
            path.unlink(missing_ok=True)


def _values_encoder(name: str, kind: pa.DataType) -> Callable[[pa.Array], tuple[memoryview, ...]]:
    """The encoder of one batch's values for a column of `kind`: each null slot the type's zero,
    every NaN one canonical NaN."""
    if pa.types.is_string(kind) or pa.types.is_large_string(kind) or pa.types.is_string_view(kind):
        return _text_values
    if pa.types.is_boolean(kind):
        return lambda array: (_fixed_bytes(pc.fill_null(array, False).cast(pa.uint8())),)
    if pa.types.is_floating(kind):
        return _float_values
    if pa.types.is_integer(kind) or pa.types.is_temporal(kind):
        return partial(_integer_values, getattr(pa, f"int{kind.bit_width}")())
    raise ValueError(f"market_data_ops.content_hash_type_unsupported: {name} {kind}")


def _text_values(array: pa.Array) -> tuple[memoryview, memoryview]:
    """A text batch's lengths, then its characters, from its offset."""
    text = array.cast(pa.large_string())
    if text.null_count:
        text = pc.fill_null(text, "")
    _validity, offsets, data = text.buffers()
    bounds = pa.Array.from_buffers(pa.int64(), len(text) + 1, [None, offsets], offset=text.offset)
    start, end = bounds[0].as_py(), bounds[-1].as_py()
    characters = memoryview(b"") if data is None else memoryview(data)[start:end]
    return _fixed_bytes(pc.binary_length(text)), characters


def _float_values(array: pa.Array) -> tuple[memoryview]:
    """A float batch's values as float64, nulls zero and every NaN one canonical NaN."""
    values = array.cast(pa.float64())
    if values.null_count:
        values = pc.fill_null(values, 0.0)
    nan = pc.is_nan(values)
    if pc.any(nan).as_py():
        values = pc.if_else(nan, pa.scalar(float("nan"), pa.float64()), values)
    return (_fixed_bytes(values),)


def _integer_values(signed: pa.DataType, array: pa.Array) -> tuple[memoryview]:
    """An integer or temporal batch's values as signed integers of its width, nulls zero."""
    values = array.view(signed)
    return (_fixed_bytes(pc.fill_null(values, 0) if values.null_count else values),)


def _fixed_bytes(array: pa.Array) -> memoryview:
    """View fixed-width values at their offset, excluding any padding."""
    if not len(array):
        return memoryview(b"")
    width = array.type.byte_width
    start = array.offset * width
    return memoryview(array.buffers()[1]).cast("B")[start : start + len(array) * width]


def pending_table(database: Path, table: str) -> str:
    """Name the physical write table, through a cursor's temporary read overlay."""
    catalog = database.stem.replace('"', '""')
    return f'"{catalog}".main.{table}'


def _source_columns(table: str) -> tuple[str, str, str]:
    """Read source stamps from the workspace rows while its publication still holds them."""
    if table == "raw_bar":
        return (
            "raw_daily_bar_current",
            "l.payload_hash, l.observed_at, a.payload_hash, a.updated_at,"
            " CASE WHEN try_cast(cast(l.volume AS DOUBLE) AS BIGINT)"
            " IS DISTINCT FROM l.volume THEN l.volume END",
            " LEFT JOIN provider_adjusted_close_current a"
            " ON a.listing_id = l.listing_id AND a.provider = l.provider"
            " AND a.session_date = l.session_date",
        )
    if table == "provider_symbol":
        return "provider_symbol_mapping", "NULL, NULL, NULL, NULL, NULL", ""
    return (
        "corporate_action_current",
        "l.payload_hash, l.observed_at, NULL, NULL, NULL",
        "",
    )


def place_versions(
    connection: Any,
    database: Path,
    batches: Mapping[str, Sequence[pa.Table]],
    provider_names: Mapping[str, str],
    world_listing: Callable[[str], Any],
    snapshot: int,
    cutoff_us: int,
) -> None:
    """Replace the changed keys' references in the workspace's open transaction."""
    listings = connection.sql("SELECT listing_id FROM listing").to_arrow_table()
    locals_ = listings["listing_id"].to_pylist()
    aliases = pa.table(
        {
            "local_id": pa.array(locals_, type=pa.string()),
            "world_id": pa.array(
                [str(world_listing(listing)) for listing in locals_], type=pa.string()
            ),
        }
    )
    providers = pa.table(
        {
            "provider_id": pa.array(list(provider_names), type=pa.string()),
            "provider": pa.array(list(provider_names.values()), type=pa.string()),
        }
    )
    connection.register("snapshot_listings", aliases)
    connection.register("snapshot_providers", providers)
    try:
        for table, parts in batches.items():
            date = DATES[table]
            source, stamps, adjusted = _source_columns(table)
            versions = pa.concat_tables(parts)
            connection.register("snapshot_rows", versions)
            action = "v.action_id" if table == "corporate_action" else "''"
            action_join = " AND l.action_kind = v.action_id" if table == "corporate_action" else ""
            source_date = "effective_from" if table == "provider_symbol" else date
            try:
                landed = storage.first(
                    connection.execute(
                        f"""
                    INSERT OR REPLACE INTO {VERSIONS}
                    SELECT ?, ids.local_id, p.provider, v.{date}, {action}, v.version_id,
                           v.listing_id, {stamps}
                    FROM snapshot_rows v
                    LEFT JOIN snapshot_listings ids ON ids.world_id = CAST(v.listing_id AS VARCHAR)
                    LEFT JOIN snapshot_providers p USING (provider_id)
                    JOIN {source} l
                      ON l.listing_id = ids.local_id AND l.provider = p.provider
                      AND l.{source_date} = v.{date}{action_join}
                    {adjusted}
                    """,
                        [table],
                    )
                )
                if landed != (versions.num_rows,):
                    raise ValueError("market_data_ops.catalog_version_count_moved")
                if table == "provider_symbol":
                    physical = pending_table(database, source)
                    connection.execute(
                        f"DELETE FROM {physical} p USING {VERSIONS} v, snapshot_rows r"
                        " WHERE v.world_table = 'provider_symbol' AND v.version_id = r.version_id"
                        " AND p.listing_id = v.listing_id AND p.provider = v.provider"
                        " AND p.effective_from = v.day"
                    )
            finally:
                connection.unregister("snapshot_rows")
    finally:
        connection.unregister("snapshot_providers")
        connection.unregister("snapshot_listings")
    _ensure_index_revision(connection)
    connection.execute(
        f"INSERT OR REPLACE INTO {ANCHOR} (singleton, snapshot_id, cutoff_us, {INDEX_REVISION})"
        " VALUES (true, ?, ?, ?)",
        [snapshot, cutoff_us, uuid4().hex],
    )


def version_relations(references: str, catalog: str) -> dict[str, str]:
    """The selected shared bodies, using the caller's qualified index and catalog."""
    return {
        "committed_raw_bars": f"""
        SELECT p.listing_id, p.provider, p.day AS session_date, r.open, r.high, r.low, r.close,
               coalesce(p.exact_volume, try_cast(r.volume AS BIGINT)) AS volume,
               p.payload_hash, p.observed_at
        FROM {references} p JOIN {catalog}.world.raw_bar r
          ON r.version_id = p.version_id AND r.listing_id = p.catalog_listing_id
          AND r.session_date = p.day
        WHERE p.world_table = 'raw_bar'
        """,
        "committed_adjusted_closes": f"""
        SELECT p.listing_id, p.provider, p.day AS session_date, r.adjusted_close,
               p.adjusted_hash AS payload_hash, p.adjusted_at AS updated_at
        FROM {references} p JOIN {catalog}.world.raw_bar r
          ON r.version_id = p.version_id AND r.listing_id = p.catalog_listing_id
          AND r.session_date = p.day
        WHERE p.world_table = 'raw_bar' AND p.adjusted_hash IS NOT NULL
        """,
        "committed_corporate_actions": f"""
        SELECT p.listing_id, p.provider, p.day AS effective_date, p.action_key AS action_kind,
               r.ratio AS new_shares_per_old_share, r.amount AS cash_amount, r.provisional,
               r.provenance, p.payload_hash,
               CASE WHEN r.retracted THEN 'RETRACTED' ELSE 'ACTIVE' END AS status, p.observed_at
        FROM {references} p JOIN {catalog}.world.corporate_action r
          ON r.version_id = p.version_id AND r.listing_id = p.catalog_listing_id
          AND r.effective_date = p.day
        WHERE p.world_table = 'corporate_action'
        """,
        "committed_mappings": f"""
        SELECT p.listing_id, p.provider, r.symbol AS provider_symbol,
               p.day AS effective_from, r.valid_to AS effective_to, r.lifecycle_state
        FROM {references} p JOIN {catalog}.world.provider_symbol r
          ON r.version_id = p.version_id AND r.listing_id = p.catalog_listing_id
          AND r.valid_from = p.day
        WHERE p.world_table = 'provider_symbol'
        """,
    }


def overlay(pending: str, committed: str, key: str) -> str:
    """Present one body per key, staged before committed."""
    return (
        f"SELECT * FROM {pending} UNION ALL"
        f" SELECT prior.* FROM {committed} prior ANTI JOIN {pending} written USING ({key})"
    )


def _published(connection: Any) -> object:
    return storage.first(connection.execute(f"SELECT snapshot_id, cutoff_us FROM {ANCHOR}"))


_PROVED_INDEX: ContextVar[tuple[Path, str] | None] = ContextVar("proved_market_index", default=None)


@contextmanager
def proved_selection_index(database: Path, digest: str) -> Iterator[None]:
    """Carry a frozen index's proved raw digest through its binder's universe read.

    The binder has confirmed the file at this name and holds its writer lease.
    This scope only supplies the input to the existing content-fact lookup.
    """
    token = _PROVED_INDEX.set((database, digest))
    try:
        yield
    finally:
        _PROVED_INDEX.reset(token)


def _selection_generation(connection: Any, database: Path) -> tuple[object, object]:
    """Read an anchor with its index revision, which only a placement moves; for a workspace
    placed before it had one, the writer's committed revision; or the frozen file's proved
    identity."""
    if full_proof():
        return _published(connection), _legacy_generation(connection)
    if INDEX_REVISION in dict(table_columns(connection, ANCHOR)):
        row = storage.first(
            connection.execute(f"SELECT snapshot_id, cutoff_us, {INDEX_REVISION} FROM {ANCHOR}")
        )
        anchor = None if row is None else tuple(row[:2])
        if row is not None and row[2] is not None:
            return anchor, ("index", row[2])
    else:
        anchor = _published(connection)
    if "input_revision" in dict(table_columns(connection, "market_profile")):
        (values,) = storage.first(
            connection.execute(
                "SELECT list(DISTINCT input_revision ORDER BY input_revision)"
                " FROM market_profile WHERE input_revision IS NOT NULL"
            )
        )
        if values:
            return anchor, ("writer", tuple(values))
    proved = _PROVED_INDEX.get()
    sealed = (
        file_fact(database, CONTENT_FACT, _content=proved[1])
        if proved is not None and proved[0] == database and file_trust()
        else stage_sealed_file_fact(database, CONTENT_FACT)
    )
    return anchor, None if sealed is None else ("sealed", sealed)


def _legacy_generation(connection: Any) -> object:
    """Prove an index that has no writer revision or recorded frozen seal."""
    return storage.first(
        connection.execute(f"SELECT count(*), sum(hash(v)::HUGEINT) FROM {VERSIONS} v")
    )


def writer_revision(database: WorkspaceDatabase, market_profile_id: str) -> tuple[str, ...] | None:
    """The last admitted change and the committed selection it is read with, without a body read."""
    with database.read_transaction(bind_relations=False) as connection:
        if "input_revision" not in dict(table_columns(connection, "market_profile")):
            return None
        row = storage.first(
            connection.execute(
                "SELECT input_revision FROM market_profile WHERE market_profile_id = ?",
                [market_profile_id],
            )
        )
        if row is None or row[0] is None:
            return None
        epoch = database.committed_revision_epoch()
        if epoch is None:
            return None
        selected = _published(connection) if enabled(connection) else None
        return (epoch, str(row[0]), *(str(value) for value in selected or ()))


_BODIES = {
    "raw_bar": "committed_raw_bars",
    "corporate_action": "committed_corporate_actions",
    "provider_symbol": "committed_mappings",
}


def _require_held(connection: Any, bodies: Mapping[str, pa.Table | str]) -> None:
    """Refuse a selection whose versions the attached catalog does not all hold, as for a
    workspace copied from another data root: each world table's versions against its bodies
    `bodies` names. Its recovery is to carry them from the root it was published on
    (`world.carry_workspace` for a workspace, `world.carry_selection` for a research input)."""
    counts = []
    for table, view in _BODIES.items():
        body = bodies[view]
        count = body.num_rows if isinstance(body, pa.Table) else f"(SELECT count(*) FROM ({body}))"
        counts.append(f"SELECT '{table}' AS world_table, {count} AS found")
    (short,) = storage.first(
        connection.execute(
            f"SELECT count(*) FROM (SELECT world_table, count(*) AS named FROM {VERSIONS} GROUP"
            " BY ALL)"
            f" JOIN ({' UNION ALL '.join(counts)}) USING (world_table) WHERE named <> found"
        )
    )
    if short:
        raise ValueError("market_data_ops.catalog_selection_unavailable")


def _read_of(root: Path, selected: object, reader: str | UUID) -> MarketProjection | None:
    """Hold the process's proved read of this selection across equivalent workspace files for
    `reader`."""
    key = (str(root), selected)
    with _READ_LOCK:
        held = _READ.get(key)
        if held is None:
            return None
        held[1].add(reader)
        return held[0]


@contextmanager
def held_for_the_call() -> Iterator[None]:
    """Outside any Task, hold the Market selection this call reads for the call alone, released
    at its end; inside a Task, its Task holds it."""
    if market_projection_owner() is not None:
        yield
        return
    reader = uuid4()
    token = SELECTION_READER.set(reader)
    try:
        yield
    finally:
        try:
            release_selection_reads(reader)
        finally:
            SELECTION_READER.reset(token)


@contextmanager
def held_for_the_connection(connection: Any) -> Iterator[None]:
    """Outside any Task or call, the connection binding a Market selection holds it for its own
    use, released at its close; inside either, that reader holds it."""
    if market_projection_owner() is not None:
        yield
        return
    reader = uuid4()
    connection.at_close(partial(release_selection_reads, reader))
    token = SELECTION_READER.set(reader)
    try:
        yield
    finally:
        SELECTION_READER.reset(token)


def release_selection_reads(reader: str | UUID) -> None:
    """Release `reader`'s holds, named as it was admitted (a Task's lease may end first); a
    projection goes at its last holder's release."""
    with _READ_LOCK:
        for key, (_, holders) in list(_READ.items()):
            holders.discard(reader)
            if not holders:
                del _READ[key]


def _read_selection(
    connection: Any, attached: bool, selected: tuple[object, object], *, root: Path
) -> MarketProjection | None:
    """Read the selected bodies once while any reader holds them: a Task, a call or a connection
    (`held_for_the_connection`), never a read no one releases. A legacy index falls back to
    proving its version rows."""
    reader = market_projection_owner()
    if reader is None:
        raise ValueError("market_data_ops.selection_read_without_a_holder")
    anchor, generation = selected
    if generation is None:
        generation = _legacy_generation(connection)
    selected = (anchor, generation)
    with _READ_LOCK:  # one read of a selection, whichever readers ask for it at once
        bodies = _read_of(root, selected, reader)
        if bodies is not None:
            return bodies
        if not attached:
            return None
        relations = version_relations(VERSIONS, "workspace_market")
        bodies = MarketProjection(
            {
                name: connection.sql(f"SELECT * FROM ({sql}) ORDER BY listing_id").to_arrow_table()
                for name, sql in relations.items()
            }
        )
        _require_held(connection, bodies)
        _READ[str(root), selected] = bodies, {reader}
        return bodies


def write_back(
    connection: Any, database: Path, *, archive: Mapping[str, pa.Table] | None = None
) -> int:
    """Write the published selection's bodies, from the attached catalog, back into the
    workspace's pending tables and drop the selection, in one transaction: the workspace then
    holds its market data itself, as before its first publication. Refused by name when the
    catalog does not hold the whole selection. The universe archive becomes local in that same
    transaction. Returns the rows written."""
    committed = version_relations(VERSIONS, "workspace_market")
    _require_held(connection, committed)
    written = 0
    with storage.transaction(connection):
        for table, (view, key) in OVERLAYS.items():
            pending = pending_table(database, table)
            (count,) = storage.first(
                connection.execute(
                    f"INSERT INTO {pending} SELECT prior.* FROM ({committed[view]}) prior"
                    f" ANTI JOIN {pending} written USING ({key})"
                )
            )
            written += int(count)
        for name, rows in (archive or {}).items():
            table = '"' + name.replace('"', '""') + '"'
            connection.execute(f"DELETE FROM {table}")
            _write_archived_table(connection, table, rows)
            written += rows.num_rows
        if archive:
            connection.execute(f"DROP TABLE IF EXISTS {UNIVERSE_SELECTION}")
        connection.execute(f"DELETE FROM {VERSIONS}")
        connection.execute(f"DELETE FROM {ANCHOR}")
    return written


def bind_market_reads(
    connection: Any, database: Path, *, listings: Collection[str] | None = None
) -> None:
    """Bind a workspace connection's market relations to its committed selection, once the
    workspace has published one (`anchored`), read through this process's data root."""
    if anchored(connection):
        port = history.store()
        root = history.data_root() if port is None else port.root
        bind_pending_reads(connection, database, root, fresh=True, listings=listings)


# Every repository's connection to a workspace file reads its market relations through the
# index: a Feature or score read on its own connection sees the rows a market read sees.
bind_each_connection(bind_market_reads)


@contextmanager
def transaction(database: Any, listings: Collection[str] | None = None) -> Iterator[Any]:
    """A writable transaction of the workspace database `database` whose market relations read
    the pending rows over the committed selection (`bind_market_reads`): committed on success,
    rolled back on failure, its connection closed. With `listings`, a batch's own, the
    committed rows are theirs alone, so no statement of the batch reads the whole market; a
    transaction that asks for any other listing names none."""
    connection = database.connect(read_only=False)  # bound at its open (`bind_market_reads`)
    try:
        if listings is not None:
            bind_market_reads(connection, database.path, listings=listings)
        with connection.snapshot():
            yield connection
    finally:
        connection.close()


def bind_pending_reads(
    connection: Any,
    database: Path,
    root: Path,
    *,
    fresh: bool = False,
    live: bool = False,
    listings: Collection[str] | None = None,
) -> None:
    """Read each key from the staged delta first, then the workspace's committed selection: the
    instance's held projection, or the catalog's `live` rows, which a publishing transaction
    reads since it moves the selection. A `fresh` connection, just opened, has bound nothing.
    With `listings`, the held projection's rows are those listings' alone."""
    if (
        not fresh
        and not live
        and storage.first(
            connection.execute(
                "SELECT 1 FROM duckdb_views() WHERE temporary AND view_name ="
                " 'raw_daily_bar_current'"
            )
        )
    ):
        return
    committed = version_relations(VERSIONS, "workspace_market")

    def view(table: str, relation: str) -> str:
        _, key = OVERLAYS[table]
        return (
            f"CREATE OR REPLACE TEMP VIEW {table} AS"
            f" {overlay(pending_table(database, table), relation, key)}"
        )

    if live:  # a publishing transaction reads them at once, in place of any pending bind
        connection.bind_on_use({})
        connection.attach_market_catalog(root)
        connection.execute(
            ";".join(view(table, f"({committed[body]})") for table, (body, _) in OVERLAYS.items())
        )
        return
    held: list[MarketProjection | None] = []

    def bound(table: str) -> None:
        if not held:  # a connection that reads no market row attaches no catalog
            with held_for_the_connection(connection):
                bodies = connection.hold_market_selection(
                    partial(_selection_generation, database=database),
                    partial(_read_selection, root=root),
                    root,
                )
            if bodies is None:
                connection.attach_market_catalog(root)
                _require_held(connection, committed)
            held.append(bodies)
        body, _ = OVERLAYS[table]
        if held[0] is None:
            relation = f"({committed[body]})"
        else:
            relation = f"market_selection_{body}"
            rows = held[0][body] if listings is None else held[0].of_listings(body, listings)
            connection.register(relation, rows)
        connection.execute(view(table, relation))

    # Most opens read none of them: a view costs about half a millisecond to create.
    connection.bind_on_use({table: partial(bound, table) for table in OVERLAYS})
