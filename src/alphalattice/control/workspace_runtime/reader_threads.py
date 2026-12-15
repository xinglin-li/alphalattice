"""The threads DuckDB and Arrow read with: the operator's, from the CPU budget.

Both engines keep one setting per process. DuckDB keeps it per database instance, and every
connection to the instance shares it (`SET threads`); Arrow keeps its CPU pool. The Host applies
each Task's grant when it starts or ends a Task (`apply_reader_threads`), and every DuckDB
connection a workspace reader opens takes the applied value (`connect_duckdb`), whichever reader
opens it; Arrow's pool is set once, at the first grant, to the process's whole budget, and never
resized. Before anything is applied both engines keep their own defaults. Under the operator's
thread share (`thread_share`, which Arrow reads itself), every instance a reader opens is created
with it for its worker and async I/O pools, so neither starts wider, and no budget applied later
widens it.
Every product opener of a file is this one, with one creation config, so a second opener in the
process matches it; a budget's later `SET` keeps that match. It opens through the storage port
(kernel.storage), whose driver is `DRIVER`, installed when this module is imported and by each
process's entry. Importing it loads neither engine: DuckDB loads at the first open, Arrow at the
first grant, so a CLI command that opens nothing pays for neither.
The product's queries order their rows and sum no floating-point values, so no result depends on
the count (a fixed query set gave the same bytes at 1 and 8 threads, 2026-09-26).
Every instance is created holding `MEMORY_LIMIT`: DuckDB keeps its memory limit per instance too, so
its opener alone sets it, and no connection's `SET` changes it for the others.
Each database spills to a stable folder outside the files it reads.
"""

from __future__ import annotations

import os
import tempfile
from collections.abc import Mapping
from pathlib import Path
from threading import Lock
from typing import TYPE_CHECKING, Any

from alphalattice.capabilities.domain_contracts.environment import (
    duckdb_thread_config,
    set_duckdb_pool_width,
    thread_share,
)
from alphalattice.kernel import storage
from alphalattice.kernel.identity import identity_blake3
from alphalattice.kernel.resources import (
    cpu_width,
    current_resource_lease,
    logical_cpu_count,
    native_thread_ceiling,
)

if TYPE_CHECKING:
    import duckdb

_LOCK = Lock()
_DIGEST_REGISTRATION = Lock()
_THREADS: list[int] = []
_ARROW_SET: list[bool] = []


def reader_threads() -> int | None:
    """The current DuckDB grant in this process, if any."""
    held = _THREADS
    return held[-1] if held else None


def arrow_pool_width(loaded: int, ceiling: int | None, share: int | None, cores: int | None) -> int:
    """Arrow's one width for the process: its budget (the ceiling its startup published, else the
    operator's share, else every logical core), never wider than the pool `loaded` with."""
    return min(ceiling or share or cores or loaded, loaded)


def apply_reader_threads(threads: int) -> int:
    """From now on, DuckDB connections opened here use `threads`, within the operator's share.

    Arrow's CPU pool is set once, at the first grant, to `arrow_pool_width`, and never resized
    again: Acero fixes its per-thread capacity at the process's first plan, and a pool widened
    past it fails every later plan (`thread index 13 is out of range [0, 13)`, 11-30)."""
    global _THREADS
    threads = max(1, min(int(threads), thread_share() or int(threads)))
    with _LOCK:
        _THREADS = [threads]
        if not _ARROW_SET:
            import pyarrow as pa  # lazy: Arrow loads at the first grant, not at the install

            ceiling, share, cores = native_thread_ceiling(), thread_share(), logical_cpu_count()
            pa.set_cpu_count(arrow_pool_width(pa.cpu_count(), ceiling, share, cores))
            _ARROW_SET.append(True)
    return threads


def clear_reader_threads() -> None:
    """Let new DuckDB instances use their defaults once the last Task releases its grant."""
    global _THREADS
    with _LOCK:
        _THREADS = []


def release_unused_reader_memory() -> None:
    """Ask Arrow's allocator to return unused memory at Task completion."""
    import pyarrow as pa  # lazy: Arrow loads with the reader's grant.

    pa.default_memory_pool().release_unused()


def configure_duckdb(connection: duckdb.DuckDBPyConnection) -> duckdb.DuckDBPyConnection:
    """Give a DuckDB connection's instance the applied threads."""
    threads = reader_threads()
    if threads is not None:
        connection.execute(f"SET threads TO {threads}").complete()
    elif current_resource_lease() is not None:
        set_duckdb_pool_width(connection, cpu_width())
    return connection


def _identity_batch(values: Any) -> Any:
    """Apply the hashing owner's tagged identity to DuckDB's UTF-8 values."""
    import pyarrow as pa  # lazy: only an active digest batch needs Arrow.

    from alphalattice.capabilities.domain_contracts.arrow_identity import (  # lazy: in the UDF.
        utf8_value_hashes,
    )

    return pa.array(utf8_value_hashes(values), type=pa.string())


SQL_ROW_HASH_SLICE_ROWS = 65_536
"""Rows whose digests are built at a time from a fetched wire column: the digest scratch (offsets,
byte ranges and digest text) is bounded by a slice, never the whole column."""


def sql_row_hashes(
    connection: duckdb.DuckDBPyConnection,
    sql: str,
    params: list[object] | None = None,
    *,
    hashed: tuple[str, ...],
) -> Any:
    """The one owner of SQL row hashing: ``sql`` builds each row hash's wire in SQL, under the
    column names ``hashed``; this thread fetches the statement's Arrow result in one parallel
    statement and replaces each wire column, in place and under its name, by its digests
    (`_identity_batch`, the digest `alphalattice_blake3` gives), built a slice of
    `SQL_ROW_HASH_SLICE_ROWS` at a time so their scratch is bounded. DuckDB's threads call no
    Python, so the hashing takes the interpreter lock on this thread, never per DuckDB batch."""
    import pyarrow as pa  # lazy: only a hashing statement needs Arrow.

    relation = connection.sql(sql, params=params) if params else connection.sql(sql)
    table = relation.to_arrow_table()
    for name in hashed:
        index = table.schema.get_field_index(name)
        wire = table.column(index)
        if not (pa.types.is_string(wire.type) or pa.types.is_large_string(wire.type)):
            wire = wire.cast(pa.string())  # a view or dictionary form of the same UTF-8 bytes
        digests = pa.chunked_array(
            [
                _identity_batch(wire.slice(start, SQL_ROW_HASH_SLICE_ROWS))
                for start in range(0, len(wire), SQL_ROW_HASH_SLICE_ROWS)
            ],
            type=pa.string(),
        )
        del wire  # the next hashed column's slices are not built beside this one's wire
        table = table.set_column(index, name, digests)
    return table


def _register_blake3_sql(connection: duckdb.DuckDBPyConnection) -> None:
    from duckdb.sqltypes import VARCHAR  # lazy: the driver has just opened DuckDB.

    connection.create_function(
        "alphalattice_blake3", _identity_batch, [VARCHAR], VARCHAR, type="arrow"
    )


def install_blake3_sql(connection: duckdb.DuckDBPyConnection) -> None:
    """Install the digest on an already open instance for the one view that calls it in SQL, a
    layered catalog's runtime view (current_storage._runtime_view); every other SQL row hash goes
    through `sql_row_hashes` (the `sql-row-hash-udf` rule refuses a new SQL call). A
    connection whose owner installs it on every instance at its open says so
    (`BLAKE3_SQL_INSTALLED`), and no catalog is asked: the catalog scan costs tens of
    milliseconds once an instance has loaded extensions. A new instance takes the registration
    at once; one that already holds the digest refuses it, and binding a call (never running
    it) shows it is there."""
    if getattr(type(connection), "BLAKE3_SQL_INSTALLED", False):
        return
    import duckdb  # lazy: the driver has just opened DuckDB.

    with _DIGEST_REGISTRATION:
        try:
            _register_blake3_sql(connection)
        except (duckdb.CatalogException, duckdb.NotImplementedException):
            connection.sql("SELECT alphalattice_blake3('')")  # refuses if another holds the name


MEMORY_LIMIT_BYTES = 2_000_000_000
MEMORY_LIMIT = f"{MEMORY_LIMIT_BYTES}B"
"""The memory each DuckDB instance holds, set by its opener at creation. DuckDB's own default is
80% of the machine's memory; a connection's `SET memory_limit` would move it for every connection
to the instance for the rest of its life."""

SPILL_ROOT = Path(tempfile.gettempdir()) / "alphalattice-duckdb-spill"
"""Where each instance spills: DuckDB's own default is beside its database, which adds a member
to a sealed folder (a research input's file set) while the instance spills."""


def _spill_directory(target: str) -> str:
    """The database's spill folder under `SPILL_ROOT`, shared by opens across restarts.

    DuckDB names files by process and instance and sweeps abandoned files on the first spill
    into this directory.
    """
    SPILL_ROOT.mkdir(parents=True, exist_ok=True)
    name = os.path.normcase(os.path.abspath(target.removeprefix("\\\\?\\")))
    key = identity_blake3(name.encode("utf-8")).hexdigest()[:16]
    return str(SPILL_ROOT / key)


class _DuckDB:
    """The DuckDB driver the storage port opens every instance through (kernel.storage)."""

    connection_type: type
    relation_type: type

    def connect(
        self, target: str, *, read_only: bool, config: Mapping[str, object]
    ) -> duckdb.DuckDBPyConnection:
        """Open `target` with `config` and `MEMORY_LIMIT`; a file takes the applied threads."""
        import duckdb  # lazy: DuckDB loads at the first open, not at the driver's install

        self.connection_type = duckdb.DuckDBPyConnection
        self.relation_type = duckdb.DuckDBPyRelation
        held = {"memory_limit": MEMORY_LIMIT, "temp_directory": _spill_directory(target)}
        connection = duckdb.connect(target, read_only=read_only, config={**held, **config})
        try:
            if target == storage.MEMORY:
                # The process's shared in-memory instance installs once, before opening cursors.
                _register_blake3_sql(connection)
                return connection
            return configure_duckdb(connection)
        except BaseException:
            connection.close()
            raise


DRIVER = _DuckDB()
"""The product's driver: installed in the storage port when this module is imported."""
storage.install_driver(DRIVER)


def connect_duckdb(path: Path | str, *, read_only: bool) -> duckdb.DuckDBPyConnection:
    """Open a DuckDB file created within the operator's share, with the applied threads."""
    connection: duckdb.DuckDBPyConnection = storage.connect(
        str(path),
        read_only=read_only,
        owner_lifetime=True,  # the workspace instance owner registers the borrowed handles
        config={
            "autoinstall_known_extensions": False,
            "autoload_known_extensions": False,
            **duckdb_thread_config(),
        },
    )
    return connection


__all__ = [
    "DRIVER",
    "apply_reader_threads",
    "clear_reader_threads",
    "configure_duckdb",
    "connect_duckdb",
    "reader_threads",
]
