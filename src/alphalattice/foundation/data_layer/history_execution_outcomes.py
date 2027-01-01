"""Record and read execution outcomes and own the retained Local QA formats."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.domain_contracts.spans import span
from alphalattice.control.workspace_runtime.verified_facts import verified_bytes
from alphalattice.foundation.data_layer.history_runtime import (
    _hold_existing_result,
    _lock,
    _once,
    _open,
    _record_result_count,
    catalog_projection,
    catalog_root,
    catalog_session,
    recording,
    store,
)
from alphalattice.foundation.data_layer.log import read_committed_log, uuid7
from alphalattice.foundation.data_layer.result_receipts import (
    matches_result_values,
    read_result_receipts,
)
from alphalattice.foundation.data_layer.root import (
    data_root,
)
from alphalattice.kernel import storage
from alphalattice.kernel.files import resolved_path

if TYPE_CHECKING:
    import pyarrow as pa


def write_execution_outcome(
    content_hash: str, table: Any, *, upgrade_owner: tuple[Any, Path] | None = None
) -> str:
    """Admit one immutable outcome chunk through the Host's StorePort and log its profile."""
    import pyarrow as pa  # lazy: the optional data extra, as DuckDB

    from alphalattice.foundation.data_layer.store import stage  # lazy: the data extra is optional

    with _once:
        port = store()  # first open takes the log guard before history's lock
        with _lock:
            log, root = _open.get("log"), _open.get("root")
            if log is None or root is None:
                raise DataError(
                    "the Host's data root is unavailable; open its history before publishing",
                    code="data_layer.history_unavailable",
                )
            if upgrade_owner is not None and (
                log is not upgrade_owner[0]
                or resolved_path(root) != resolved_path(upgrade_owner[1])
            ):
                raise DataError(
                    "the upgrade and outcome writer do not own the same data root",
                    code="upgrade.refused",
                )
            if port is None:
                raise DataError(
                    "the Host's StorePort is unavailable", code="data_layer.history_unavailable"
                )
        type_name = "execution_outcome"
        exists = log.read(
            "SELECT 1 FROM definition WHERE family = 'artifact_type' AND name = ?", (type_name,)
        )
        if not exists:
            key = {"family": "artifact_type", "name": type_name, "version": 1}
            spec = {
                "storage": "table",
                "table": "results.execution_outcome",
                "measures": ["n_obs"],
                "keep": "while_active",
            }
            body = key | {
                "spec": spec,
                "status": "standard",
                "owner": "host",
                "text": "A sealed execution-outcome chunk.",
            }
            log.record(
                "definition.registered",
                ("definition", "artifact_type/" + type_name),
                key,
                text=json.dumps(body, sort_keys=True),
                node="host",
            )
        profile = _execution_outcome_profile(log.read, content_hash)
        artifact = profile[0] if profile else uuid7()
        if profile and profile[1] != "present":
            raise DataError("the outcome body was collected", code="data_layer.outcome_collected")
        if not profile:
            current = log.read(
                "SELECT max(version) FROM definition WHERE family = 'artifact_type' AND name = ?",
                (type_name,),
            )
            attrs = {
                "type": type_name,
                "type_version": int(current[0][0]),  # the registered one: no version defaults
                "identity_kind": "content",
                "storage": "table",
                "meaning": "The realized execution outcomes for a sealed chunk.",
                "content_digest": content_hash,
                "row_count": table.num_rows,
                "held": _open["workspace"] is not None,  # its workspace keeps it (governance)
            }
            log.record(
                "artifact.produced",
                ("artifact", artifact),
                attrs,
                workspace=_open["workspace"],
                node="host",
            )
            log.flush()
        else:  # another workspace's equal outcome: this one keeps it too
            _hold_existing_result(log, artifact)
        receipts = port.result_receipts({"execution_outcome": [artifact]}) if profile else {}
        if not matches_result_values(receipts.get(("execution_outcome", artifact)), table):
            with span("read", "result_body_rows"):
                count = storage.first(
                    port.lake.execute(
                        "SELECT count(*) FROM lake.results.execution_outcome WHERE artifact_id = ?",
                        (artifact,),
                    )
                )[0]
            if count == 0:
                with stage(
                    root,
                    "execution_outcome",
                    None,
                    table.append_column(
                        "artifact_id", pa.repeat(pa.scalar(artifact), table.num_rows)
                    ),
                ) as staged:
                    port.commit(staged)
            elif count != table.num_rows:
                raise DataError(
                    "the outcome body is incomplete", code="data_layer.outcome_incomplete"
                )
            else:
                columns = ", ".join(
                    '"' + name.replace('"', '""') + '"' for name in table.column_names
                )
                with span("read", "result_body_rows"):
                    held = (
                        port.lake.sql(
                            f"SELECT {columns} FROM lake.results.execution_outcome"
                            " WHERE artifact_id = ? ORDER BY formation_session, listing_id",
                            params=(artifact,),
                        )
                        .to_arrow_table()
                        .cast(table.schema)
                    )
                if not held.equals(table):
                    raise DataError(
                        "the outcome identity is already bound to different values",
                        code="data_layer.outcome_incomplete",
                    )
        _record_result_count(log, artifact, table.num_rows)
        return artifact


def _execution_outcome_profile(read: Callable[..., Any], content_hash: str) -> Any:
    """Find the one registered artifact for an old chunk digest, including after a restart."""
    rows = read(
        "SELECT a.artifact_id, a.body_state FROM artifact a JOIN definition d"
        " ON d.definition_id = a.type_id AND d.version = a.type_version"
        " WHERE d.family = 'artifact_type' AND d.name = 'execution_outcome'"
        " AND a.content_digest = ?",
        (content_hash,),
    )
    if len(rows) > 1:
        raise DataError(
            "the outcome digest names multiple artifacts", code="data_layer.outcome_incomplete"
        )
    return rows[0] if rows else None


def execution_outcome_artifact_id(content_hash: str) -> str:
    """Find the registered artifact named by a legacy outcome content digest."""
    artifact = _recorded_outcome_artifact_id(content_hash)
    if artifact is None:
        raise _missing_outcome()
    return artifact


def _recorded_outcome_artifact_id(content_hash: str) -> str | None:
    log = _open.get("log")
    if log is not None:
        profile = _execution_outcome_profile(log.read, content_hash)
    else:
        with read_committed_log(_open.get("root") or data_root()) as log_reader:
            profile = _execution_outcome_profile(
                lambda sql, args: log_reader.execute(sql, args).fetchall(), content_hash
            )
    if profile is None:
        return None
    if profile[1] != "present":
        raise _missing_outcome()
    return str(profile[0])


def _missing_outcome() -> DataError:
    return DataError("the outcome body is not in the catalog", code="data_layer.outcome_missing")


def _store_path_exists(path: Path) -> bool:
    try:
        path.lstat()
    except FileNotFoundError:
        return False
    return True


def _outcome_root_uninitialized(root: Path) -> bool:
    """Only absent stores are legacy; unreadable or partial roots retain their catalog refusal."""
    machine = root / "machine"
    return not (
        _store_path_exists(machine / "log.sqlite") or _store_path_exists(machine / "catalog.sqlite")
    )


def read_execution_outcome(content_hash: str, columns: list[str] | None = None) -> Any:
    """Read the outcome body through the data root's catalog, including from non-Host processes."""
    table = _catalog_outcome_rows(content_hash, columns)
    if table is None:
        raise _missing_outcome()
    return table


def _catalog_outcome_rows(content_hash: str, columns: list[str] | None) -> Any:
    selected = (
        "* EXCLUDE (artifact_id)"
        if columns is None
        else ", ".join('"' + name.replace('"', '""') + '"' for name in columns)
    )
    query = (
        f"SELECT {selected} FROM lake.results.execution_outcome "
        "WHERE artifact_id = ? ORDER BY formation_session, listing_id"
    )
    with _execution_outcome_query(content_hash, query) as found:
        if found is None:
            return None
        _, result = found
        table = result.to_arrow_table()
    if not table.num_rows:
        return None
    return table if columns is None else table.select(columns)


def execution_outcome_rows(
    content_hash: str, legacy: Callable[[], Any], columns: list[str] | None = None
) -> Any:
    """Read the catalog first and admit a proved legacy body only while the Host records."""
    # contract: remove fallback when supported workspaces no longer keep legacy Outcome chunks.
    if recording() or not _outcome_root_uninitialized(_open.get("root") or data_root()):
        table = _catalog_outcome_rows(content_hash, columns)
        if table is not None:
            return table
    try:
        table = legacy()
    except FileNotFoundError:
        raise _missing_outcome() from None
    if recording():
        write_execution_outcome(content_hash, table)
    return table if columns is None else table.select(columns)


def execution_outcome_extent(content_hash: str) -> tuple[str, int]:
    """Verify the selected outcome's body exists and give its artifact id and exact row count."""
    root = catalog_root()
    with catalog_session(root, with_receipt_frontier=True) as (reader, frontier):
        if reader is None:
            raise DataError(
                "the outcome catalog is unavailable", code="data_layer.history_unavailable"
            )
        artifact = _recorded_outcome_artifact_id(content_hash)
        if artifact is None:
            raise _missing_outcome()
        with storage.transaction(reader, begin="BEGIN"):
            receipts = read_result_receipts(
                reader, root, {"execution_outcome": [artifact]}, frontier
            )
            if (receipt := receipts.get(("execution_outcome", artifact))) is not None:
                return artifact, receipt.rows
            with span("read", "result_body_rows"):
                (count,) = storage.first(
                    reader.execute(
                        "SELECT count(*) FROM lake.results.execution_outcome WHERE artifact_id = ?",
                        (artifact,),
                    )
                )
    if not count:
        raise _missing_outcome()
    return artifact, int(count)


def read_legacy_execution_outcome(path: Path, content_hash: str) -> Any:
    """Decode an outcome chunk written as its own file before the catalog held outcomes, without
    rewriting or admitting it; none when the file does not seal the chunk `content_hash`."""
    import pyarrow.parquet as pq  # lazy: the optional data extra, as DuckDB

    with closing(pq.ParquetFile(path)) as body:
        metadata = body.schema_arrow.metadata or {}
        if (
            metadata.get(b"alphalattice.snapshot_kind") != b"CausalExecutionOutcomeChunk"
            or metadata.get(b"alphalattice.chunk_hash") != content_hash.encode()
        ):
            return None
        return body.read()


def _local_qa_validity_buffer(array: pa.Array) -> pa.Buffer | None:
    """Rebase validity bits and zero their unused tail; omit all-valid bitmaps."""
    import pyarrow as pa  # lazy: Arrow is the optional data extra

    if not array.null_count:
        return None
    bitmap = array.buffers()[0]
    bits_per_byte = pa.uint8().bit_width
    byte_offset, bit_offset = divmod(array.offset, bits_per_byte)
    byte_count = (len(array) + bit_offset + bits_per_byte - 1) // bits_per_byte
    bits = int.from_bytes(bitmap.slice(byte_offset, byte_count).to_pybytes(), "little")
    # Match the builder's offset-zero bitmap, including zero unused tail bits.
    bits = (bits >> bit_offset) & ((1 << len(array)) - 1)
    return pa.py_buffer(bits.to_bytes((len(array) + bits_per_byte - 1) // bits_per_byte, "little"))


def canonical_local_qa_table(table: pa.Table, schema: pa.Schema) -> pa.Table:
    """Restore the full row builder's typed buffers without deriving any row.

    Parquet readers can retain all-valid bitmaps or arbitrary bytes beneath
    nulls. Rebase slices, remove all-valid bitmaps, clear unused validity bits
    and fill null data with zero while preserving every valid value's bits.
    This fixed schema needs no per-cell Python value conversion.
    """
    import pyarrow as pa  # lazy: Arrow is the optional data extra
    import pyarrow.compute as pc  # lazy: only Local QA buffer normalization uses Arrow compute

    if not table.schema.equals(schema, check_metadata=True):
        raise ValueError("causal_outcomes.qa_preparation_part_invalid")
    arrays = []
    for field, column in zip(schema, table.columns, strict=True):
        array = column.combine_chunks()
        validity = _local_qa_validity_buffer(array)
        if pa.types.is_string(field.type):
            values = pc.fill_null(array, "") if array.null_count else array
            buffers = values.buffers()
            offsets = pa.Array.from_buffers(
                pa.int32(), len(values) + 1, [None, buffers[1]], offset=values.offset
            )
            first, stop = offsets[0].as_py(), offsets[-1].as_py()
            if first:
                offsets = pc.subtract(offsets, pa.scalar(first, type=pa.int32()))
            offset_width = pa.int32().bit_width // pa.uint8().bit_width
            value_buffers = [
                validity,
                offsets.buffers()[1].slice(
                    offsets.offset * offset_width, (len(values) + 1) * offset_width
                ),
                buffers[2].slice(first, stop - first),
            ]
        else:
            width = field.type.bit_width // pa.uint8().bit_width
            if array.null_count:
                zero = pa.Array.from_buffers(field.type, 1, [None, pa.py_buffer(bytes(width))])[0]
                values = pc.fill_null(array, zero)
            else:
                values = array
            value_buffers = [
                validity,
                values.buffers()[1].slice(values.offset * width, len(values) * width),
            ]
        arrays.append(
            pa.Array.from_buffers(
                field.type, len(array), value_buffers, null_count=array.null_count
            )
        )
    return pa.Table.from_arrays(arrays, schema=schema)


def local_qa_ipc(table: pa.Table) -> bytes:
    """Encode the canonical stream whose bytes a Local QA head and part commit."""
    import pyarrow as pa  # lazy: Arrow is the optional data extra

    sink = pa.BufferOutputStream()
    with pa.ipc.new_stream(sink, table.schema) as writer:
        writer.write_table(table)
    return cast(bytes, sink.getvalue().to_pybytes())


def read_local_qa_ipc(content: bytes) -> pa.Table:
    """Reopen a verified Local QA stream with its original schema and values."""
    import pyarrow as pa  # lazy: Arrow is the optional data extra

    return pa.ipc.open_stream(pa.py_buffer(content)).read_all()


def local_qa_part_bytes(table: pa.Table) -> memoryview:
    """Encode an immutable Local QA part with the recorded Parquet format."""
    import pyarrow as pa  # lazy: Arrow is the optional data extra
    import pyarrow.parquet as pq  # lazy: only Local QA part encoding needs Parquet

    sink = pa.BufferOutputStream()
    pq.write_table(table, sink, compression="zstd")
    return memoryview(sink.getvalue()).cast("B").toreadonly()


def read_local_qa_part(
    path: Path, schema: pa.Schema, *, byte_count: int, file_hash: str
) -> pa.Table:
    """Prove the recorded part bytes before decoding and restoring its canonical buffers."""
    import pyarrow as pa  # lazy: Arrow is the optional data extra
    import pyarrow.parquet as pq  # lazy: only Local QA part decoding needs Parquet

    try:
        content, digest = verified_bytes(path)
    except FileNotFoundError as exc:
        raise ValueError("causal_outcomes.qa_preparation_missing") from exc
    except OSError as exc:
        raise ValueError("causal_outcomes.qa_preparation_part_invalid") from exc
    if len(content) != byte_count or digest != file_hash:
        raise ValueError("causal_outcomes.qa_preparation_part_invalid")
    try:
        return canonical_local_qa_table(pq.read_table(pa.BufferReader(content)), schema)
    except (ValueError, pa.ArrowException) as exc:
        raise ValueError("causal_outcomes.qa_preparation_part_invalid") from exc


@contextmanager
def _execution_outcome_query(content_hash: str, query: str) -> Iterator[tuple[str, Any] | None]:
    """The outcome's rows on the catalog this process holds for its root (`catalog_projection`):
    the Host's, or outside a Host the process's one read session, opened once and closed at its
    owning lifetime, never a session per read. A Host with no catalog session refuses first."""
    in_host = recording()
    if in_host and _open.get("duckdb") is None:
        raise DataError("the outcome catalog is unavailable", code="data_layer.history_unavailable")
    artifact = _recorded_outcome_artifact_id(content_hash)
    if artifact is None:
        yield None
        return
    held = (
        catalog_projection("execution_outcome", query, (artifact,))
        if in_host
        else catalog_projection(
            "execution_outcome", query, (artifact,), root=_open.get("root") or data_root()
        )
    )
    with held as result:
        if result is None:
            raise DataError(
                "the outcome catalog is unavailable", code="data_layer.history_unavailable"
            )
        yield artifact, result
