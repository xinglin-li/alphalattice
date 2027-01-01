"""A table's rows as Parquet, written and read; a person's own file among what they come from.

A CSV or Parquet is read by a process of its own, whose DuckDB opens that one path and
no other, with nothing of a statement in it. When its columns were known nobody has said.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any, Final

from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.data_layer.root import sql_path
from alphalattice.kernel import storage

AT_ONCE: Final = 100_000
"""How many rows are written at a time."""
READS: Final = {".csv": "read_csv", ".parquet": "read_parquet"}
"""How a person's file is read, by how its name ends."""


def write(next_batch: Callable[[], Any], schema: Any, to: Path, at_most: int) -> int:
    """Every batch as Parquet at `to`; how many rows. Refused as `table.too_large` past `at_most`
    bytes, naming how much was read by then."""
    import pyarrow.parquet as pq  # lazy: the reading process holds the data extra

    held = 0

    def within() -> None:
        if to.stat().st_size > at_most:
            raise DataError(
                f"it is larger than the {at_most / 1e6:.0f} MB a table may be after {held:,}"
                f" rows of its {len(schema)} columns; name fewer columns or fewer days",
                code="table.too_large",
            )

    with pq.ParquetWriter(to, schema, compression="zstd") as writer:
        while (batch := next_batch()) is not None:
            writer.write_batch(batch)
            held += batch.num_rows
            within()
    within()  # its last part is written as it closes
    return held


def read(path: Path) -> Any:
    """Every row of a table's Parquet, as Arrow."""
    import pyarrow.parquet as pq  # lazy: as above

    return pq.read_table(path)


def open_file(path: Path, *, threads: int, memory_bytes: int) -> Any:
    """A session that can open `path` and nothing else."""
    session = storage.connect(
        storage.MEMORY, config={"threads": threads, "memory_limit": f"{memory_bytes}B"}
    )
    for statement in (
        f"SET allowed_paths = ['{sql_path(path)}']",
        "SET enable_external_access = false",
        "SET lock_configuration = true",
    ):
        session.execute(statement).complete()
    return session


def file_written(con: Any, path: Path, *, to: Path, at_most: int) -> dict[str, Any]:
    """The file's rows as Parquet at `to`: how many, and its columns, none said to be known."""
    import duckdb  # lazy: as above

    try:
        found = con.sql(f"SELECT * FROM {READS[path.suffix.lower()]}('{sql_path(path)}')")
        batches = found.to_arrow_reader(AT_ONCE)
        held = write(lambda: next(batches, None), batches.schema, to, at_most)
    except duckdb.Error as error:
        said = str(error).replace(sql_path(path), path.name).splitlines()[0]
        raise DataError(said, code="table.file_unreadable") from None
    columns = [
        {"name": name, "known": None, "hides": ["told_by_file"], "in_shares": 0}
        for name in found.columns
    ]
    return {"rows": held, "columns": columns, "through": None, "notes": []}


__all__ = ["AT_ONCE", "READS", "file_written", "open_file", "read", "write"]
