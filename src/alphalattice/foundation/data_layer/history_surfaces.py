"""Keep and read the Data Operations surfaces' sealed chunks in the catalog.

A surface's chunk (a Risk return block, a tradability decision or execution block, a session mark
block) is one artifact of its kind's type, its content_digest the chunk's own content_hash, its rows
in the kind's results table (schema/surfaces.sql). The digest names one artifact on the machine,
so a chunk a second store or workspace names is the same rows, held by that workspace and never
written or proved again. Whether a chunk is admitted is the log's to say: a chunk no artifact names
is not in the catalog, and its store reads what it kept before.

A catalog gains the tables at its first admission of a surface chunk, as it gains a feature set's:
they are not catalog.sql's, so a catalog made before them, by 0.2.10 or earlier, opens unchanged.
"""

from __future__ import annotations

import json
import weakref
from collections.abc import Callable, Sequence
from contextlib import ExitStack, closing
from pathlib import Path
from typing import Any, Final

from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.data_layer.history_runtime import (
    _array_reader,
    _hold_existing_result,
    _once,
    _open,
    _record_result_count,
    _result_writer,
    catalog_projection,
    recording,
)
from alphalattice.foundation.data_layer.log import uuid7
from alphalattice.foundation.data_layer.root import schema_text, statements
from alphalattice.kernel import storage
from alphalattice.kernel.identity import integrity_blake3, tagged_blake3

SURFACE_KINDS: Final = {
    "risk_return": (("formation_session", "listing_id"), "A sealed Risk return chunk."),
    "tradability_decision": (
        ("formation_session", "listing_id"),
        "A sealed tradability decision chunk.",
    ),
    "tradability_execution": (
        ("formation_session", "listing_id"),
        "A sealed tradability execution chunk.",
    ),
    "session_mark": (("session_date", "listing_id"), "A sealed session mark chunk."),
}
"""Each surface kind: its results table (named as the kind) ordered by its key, and its meaning."""


def _kind(kind: str) -> tuple[tuple[str, ...], str]:
    return SURFACE_KINDS[kind]  # a store names its own kind: any other is a defect


def _profile(read: Callable[..., Any], kind: str, content_hash: str) -> Any:
    rows = read(
        "SELECT a.artifact_id, a.body_state FROM artifact a JOIN definition d"
        " ON d.definition_id = a.type_id AND d.version = a.type_version"
        " WHERE d.family = 'artifact_type' AND d.name = ? AND a.content_digest = ?",
        (kind, content_hash),
    )
    if len(rows) > 1:
        raise DataError(
            f"the {kind} digest names several artifacts", code="data_layer.surface_incomplete"
        )
    return rows[0] if rows else None


def _admitted(kind: str, content_hash: str) -> str | None:
    """The artifact a chunk digest names, or None when no artifact names it."""
    with _array_reader() as (_root, read):
        profile = _profile(read, kind, content_hash)
    if profile is None:
        return None
    if profile[1] != "present":
        raise DataError(f"the {kind} body was collected", code="data_layer.surface_collected")
    return str(profile[0])


_TABLES_HELD: weakref.WeakSet[Any] = weakref.WeakSet()  # the StorePorts whose lake has them


def _tables(port: Any) -> None:
    """Make the surfaces' tables on a catalog that lacks them, in one commit; a port asks once."""
    if port in _TABLES_HELD:
        return
    held = storage.first(
        port.lake.execute(
            "SELECT count(*) FROM duckdb_tables() WHERE database_name = 'lake'"
            " AND schema_name = 'results' AND table_name IN (?, ?, ?, ?)",
            tuple(SURFACE_KINDS),
        )
    )[0]
    if held != len(SURFACE_KINDS):
        with storage.transaction(port.lake):
            for sql in statements(schema_text("surfaces.sql")):
                port.lake.execute(sql).complete()
    _TABLES_HELD.add(port)


def _register(log: Any, kind: str) -> None:
    if log.read("SELECT 1 FROM definition WHERE family = 'artifact_type' AND name = ?", (kind,)):
        return
    key = {"family": "artifact_type", "name": kind, "version": 1}
    spec = {
        "storage": "table",
        "table": f"results.{kind}",
        "measures": ["n_obs"],
        "keep": "while_active",
    }
    body = key | {"spec": spec, "status": "standard", "owner": "host", "text": _kind(kind)[1]}
    log.record(
        "definition.registered",
        ("definition", "artifact_type/" + kind),
        key,
        text=json.dumps(body, sort_keys=True),
        node="host",
    )


def write_surface_chunk(
    kind: str, content_hash: str, table: Any, *, capacity: Callable[[int], None] | None = None
) -> str:
    """Admit one sealed chunk's rows, as `write_surface_chunks` admits a run of them."""
    return write_surface_chunks(kind, [(content_hash, table)], capacity=capacity)[0]


def write_surface_chunks(
    kind: str,
    chunks: Sequence[tuple[str, Any]],
    *,
    capacity: Callable[[int], None] | None = None,
) -> list[str]:
    """Admit sealed chunks' rows, each `(content_hash, table)`, through the Host's StorePort in
    one commit, each held by its workspace; the artifact naming each, in order.

    A chunk already admitted is held and not written again. The log names a new chunk and records
    every hold only once its rows are committed (`StorePort.after_commit`): a refusal before
    that, by the disk floor, by `capacity` (which admits the staged bytes) or by the commit,
    leaves nothing named or held, so a later read or write admits the chunk again.
    """
    import pyarrow as pa  # lazy: the optional data extra, as DuckDB

    from alphalattice.foundation.data_layer.store import stage  # lazy: the data extra

    _kind(kind)
    with _once:
        log, root, port = _result_writer(None)
        _tables(port)
        _register(log, kind)
        named: dict[str, str] = {}
        held: list[str] = []  # artifacts another store or workspace named: their rows are in
        minted: list[tuple[str, str, Any]] = []
        for content_hash, table in chunks:
            if content_hash in named:
                continue
            profile = _profile(log.read, kind, content_hash)
            if profile is not None and profile[1] != "present":
                raise DataError(
                    f"the {kind} body was collected", code="data_layer.surface_collected"
                )
            if profile is not None:
                named[content_hash] = str(profile[0])
                held.append(str(profile[0]))
                continue
            named[content_hash] = uuid7()
            minted.append((named[content_hash], content_hash, table))
        if minted:
            rows = pa.concat_tables(
                [
                    table.append_column(
                        "artifact_id", pa.repeat(pa.scalar(artifact), table.num_rows)
                    )
                    for artifact, _hash, table in minted
                ]
            )
            with stage(root, kind, None, rows) as staged:
                if capacity is not None:
                    capacity(
                        (root / "staging" / staged.admission_id / f"{kind}.parquet").stat().st_size
                    )
                port.commit(staged)

        def publish() -> None:
            for artifact in held:
                _hold_existing_result(log, artifact)
            if not minted:
                return
            version = log.read(
                "SELECT max(version) FROM definition WHERE family = 'artifact_type' AND name = ?",
                (kind,),
            )
            for artifact, content_hash, table in minted:
                log.record(
                    "artifact.produced",
                    ("artifact", artifact),
                    {
                        "type": kind,
                        "type_version": int(version[0][0]),
                        "identity_kind": "content",
                        "storage": "table",
                        "meaning": _kind(kind)[1],
                        "content_digest": content_hash,
                        "row_count": table.num_rows,
                        "held": _open["workspace"] is not None,
                    },
                    workspace=_open["workspace"],
                    node="host",
                )
            log.flush()
            for artifact, _hash, table in minted:
                _record_result_count(log, artifact, table.num_rows)

        port.after_commit(publish)
        return [named[content_hash] for content_hash, _table in chunks]


def read_surface_chunk(kind: str, content_hash: str, columns: list[str] | None = None) -> Any:
    """The admitted chunk's rows in key order, or None when no artifact names the digest."""
    artifact = _admitted(kind, content_hash)
    return None if artifact is None else _rows(kind, artifact, columns)


def _rows(kind: str, artifact: str, columns: list[str] | None) -> Any:
    order = ", ".join(_kind(kind)[0])
    selected = (
        "* EXCLUDE (artifact_id)"
        if columns is None
        else ", ".join('"' + name.replace('"', '""') + '"' for name in columns)
    )
    query = f"SELECT {selected} FROM lake.results.{kind} WHERE artifact_id = ? ORDER BY {order}"
    with catalog_projection(kind, query, (artifact,)) as result:
        if result is None:
            raise DataError(
                "the surface catalog is unavailable", code="data_layer.history_unavailable"
            )
        table = result.to_arrow_table()
    if table.num_rows == 0:
        raise DataError(f"the {kind} body is not in the catalog", code="data_layer.surface_missing")
    return table


# contract: remove the file codecs only when pre-catalog surface chunks no longer open,
# and the Parquet preimage when no accepted tradability identity commits its bytes.
def read_legacy_surface_chunk(path: Path, columns: list[str], *, verify_bytes: bool = False) -> Any:
    """Decode the declared columns from a pre-catalog surface body, without admitting it."""
    import pyarrow.parquet as pq  # lazy: the optional data extra, as DuckDB

    source: Any = path
    if verify_bytes:
        import pyarrow as pa  # lazy: only the verified legacy bytes need an Arrow buffer

        from alphalattice.control.workspace_runtime.verified_facts import (  # lazy: file seal
            verified_bytes,
        )

        content, _ = verified_bytes(path)
        source = pa.BufferReader(content)
    return pq.read_table(source, columns=columns).combine_chunks()


def read_legacy_tradability_chunk(
    path: Path, payload_digest: str, validate_metadata: Callable[[dict[bytes, bytes]], None]
) -> Any | None:
    """Decode a proved pre-catalog tradability body, or None if the byte seal fails."""
    import pyarrow.parquet as pq  # lazy: the optional data extra, as DuckDB

    from alphalattice.control.workspace_runtime.verified_facts import (  # lazy: legacy byte proof
        file_read_stamp,
        verified_file_digest,
    )

    with ExitStack() as opened:
        try:
            handle = opened.enter_context(path.open("rb"))
            stamp = file_read_stamp(handle)
            if verified_file_digest(path, handle=handle) != payload_digest:
                return None
        except OSError:
            return None
        with closing(pq.ParquetFile(handle)) as body:
            validate_metadata(body.schema_arrow.metadata or {})
            table = body.read().replace_schema_metadata(None)
        return table if file_read_stamp(handle) == stamp else None


def legacy_surface_payload_digest(table: Any, metadata: dict[bytes, bytes]) -> str:
    """Hash the original zstd Parquet preimage of a tradability chunk without saving it."""
    import pyarrow as pa  # lazy: the optional data extra, as DuckDB
    import pyarrow.parquet as pq  # lazy: only the archived identity uses Parquet bytes

    buffer = pa.BufferOutputStream()
    pq.write_table(table.replace_schema_metadata(metadata), buffer, compression="zstd")
    return tagged_blake3(integrity_blake3(buffer.getvalue().to_pybytes()))


def surface_rows(
    kind: str,
    content_hash: str,
    rows: int,
    stored: Callable[[], Any],
    columns: list[str] | None = None,
) -> Any:
    """A chunk's rows in key order: the catalog's, held for the Host's workspace as its store
    names them, or, for a chunk no artifact names, those `stored` proves from the Parquet a 0.2.10
    workspace keeps, admitted under the same identity while a Host records when they are the
    `rows` its reference declares, so every later read, under this name or another, takes the
    catalog's rows. The caller judges the count."""
    artifact = _admitted(kind, content_hash)
    if artifact is not None:
        _hold(artifact)
        return _rows(kind, artifact, columns)
    table = stored()
    if table.num_rows == rows and recording():
        write_surface_chunk(kind, content_hash, table)
    return table if columns is None else table.select(columns)


def _hold(artifact: str) -> None:
    if recording():
        with _once:
            log, _root, _port = _result_writer(None)
            _hold_existing_result(log, artifact)


def hold_surface_chunk(kind: str, content_hash: str) -> bool:
    """Hold an admitted chunk for the Host's workspace; False when no artifact names it."""
    artifact = _admitted(kind, content_hash)
    if artifact is None:
        return False
    _hold(artifact)
    return True
