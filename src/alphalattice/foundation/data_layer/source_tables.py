"""What the person's own sources brought, as the tables a statement's process reads it by.

A run of a source is kept as files of its workspace, one a form (`task_control.source_rows`). The
process that answers statements holds what stands of them in memory: the tables under
`sources.sql`'s views, empty until a statement names one, then folded from the files the Host
names, and again only once those files are others. A file kept before a source filled a form is
read as it was, in its own columns.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, NamedTuple

from alphalattice.foundation.data_layer.root import schema_text, statements
from alphalattice.kernel import storage

if TYPE_CHECKING:
    import pyarrow as pa

FOLDER: Final = "source-rows"
"""The folder of a workspace's kept files that its sources' rows are under."""
META: Final = b"alphalattice.source"
"""The key of a kept file's own account of its run: its source, what was asked, declared and when,
its form and the last day it holds."""
FORMS: Final = ("external_price", "external_split", "external_dividend", "macro_release")
_TABLES: Final = ("kept_price", "kept_action", "kept_value", "kept_row")
_KNOWN: Final = (
    "DELETE FROM kept_known",
    "INSERT INTO kept_known SELECT t.market, t.known_at, c.day"
    " FROM (SELECT DISTINCT market, known_at FROM told_price) t"
    " ASOF JOIN (SELECT DISTINCT market, day, closed_at FROM kept_price) c"
    " ON c.market = t.market AND t.known_at <= c.closed_at",
)
"""The first trading day at whose close each moment was known, once for each moment of a market."""


class KeptRows(NamedTuple):
    """One kept file of a source's rows."""

    name: str
    digest: str
    artifact: str


def made() -> list[str]:
    """The statements that make the views a statement may name, and what they stand on, empty."""
    return statements(schema_text("sources.sql"))


def account(body: bytes | memoryview) -> dict[str, Any]:
    """What a kept file says of its run; a file kept before this one names no form."""
    import pyarrow as pa  # lazy: a listing
    import pyarrow.parquet as pq  # lazy: a listing

    return _account(pq.read_schema(pa.BufferReader(body)))


def _account(schema: pa.Schema) -> dict[str, Any]:
    told: dict[str, Any] = json.loads((schema.metadata or {}).get(META, b"{}"))
    return told


def fill(con: Any, root: Path, kept: Sequence[KeptRows], held: Sequence[KeptRows]) -> None:
    """Fold into `con` the rows of `kept`, reading only files not among those `held` already. A file
    is folded in the order it was kept, and its rows are read as they are folded, so what is held
    is one row for each thing told however often it was read.

    Raises:
        DataError: `data_layer.array_tampered` for a body that is not what the log names.
    """
    if set(kept) == set(held):
        return
    from alphalattice.foundation.data_layer import arrays  # lazy: the array door

    script = []
    fresh = sorted(set(kept) - set(held), key=_order)
    if not set(held) <= set(kept) or _order(fresh[0]) < max(map(_order, held), default=()):
        fresh = sorted(kept, key=_order)  # one was forgotten, or one from before these came
        script = [f"DELETE FROM {table}" for table in _TABLES]
    brought = []
    for one in fresh:
        rows, fold = _read(arrays.proved_packed(root / "blobs" / one.artifact, one.digest))
        name = f"brought_{len(brought)}"
        brought.append((name, rows))
        script.append(
            fold.replace("USING brought", f"USING {name}").replace("FROM brought", f"FROM {name}")
        )
    try:
        for name, rows in brought:
            con.register(name, rows)
        with storage.transaction(con):
            con.execute(";\n".join((*script, *_KNOWN))).complete()
    finally:
        for name, _ in brought:
            con.unregister(name)


def _order(one: KeptRows) -> tuple[str, ...]:
    """When a file was kept, by its own name: its day and its time-ordered id."""
    return tuple(one.name.rpartition("/")[2].split(".")[:2])


def _read(body: memoryview) -> tuple[Any, str]:
    """A kept file's rows, read only as they are folded, and the statement that folds them; a file
    that names no form goes to `kept_row`, its own columns as JSON."""
    import pyarrow as pa  # lazy: a statement that names a source
    import pyarrow.dataset as ds  # lazy: a statement that names a source

    form = ds.ParquetFileFormat()
    part = form.make_fragment(pa.BufferReader(body))
    told = _account(part.physical_schema)
    if named := told.get("form"):
        folds = dict(zip(FORMS, statements(schema_text("source_folds.sql")), strict=True))
        return ds.FileSystemDataset([part], part.physical_schema, form), folds[named]
    rows = part.to_table()
    for name in ("source", "brought_at"):
        rows = rows.append_column(f"_{name}", pa.repeat(told[name], rows.num_rows))
    own = "* EXCLUDE (name, day, _source, _brought_at)"
    held = f"to_json(struct_pack(*COLUMNS({own})))"
    return rows, f"INSERT INTO kept_row SELECT _source, name, day, {held}, _brought_at FROM brought"
