"""Admit immutable Panel bodies through the existing results writer and workspace holds."""

from __future__ import annotations

import io
import json
import weakref
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.data_layer.log import uuid7
from alphalattice.foundation.data_layer.root import schema_text, statements
from alphalattice.kernel import storage
from alphalattice.kernel.identity import integrity_blake3, is_blake3, tagged_blake3

if TYPE_CHECKING:
    from collections.abc import Mapping
    from contextlib import AbstractContextManager
    from typing import Any, Protocol

    import pyarrow as pa

    from alphalattice.foundation.data_layer.log import HostLog

    class _PanelCommit(Protocol):
        @property
        def snapshot(self) -> int | None: ...

    class _PanelPort(Protocol):
        @property
        def lake(self) -> Any: ...
        @property
        def log(self) -> HostLog: ...
        @property
        def _writer(self) -> AbstractContextManager[object]: ...
        @property
        def _block(self) -> object | None: ...
        @property
        def _columns(self) -> dict[tuple[str, tuple[str, ...]], dict[str, str]]: ...

        def _catalog_columns(self, target: str) -> dict[str, str]: ...
        def publish_results(self, rows: Mapping[str, Any]) -> _PanelCommit: ...


PART_KIND = "feature_panel_part"
FEATURE_INPUT_KIND = "feature_input_snapshot"
CLOSURE_KIND = "feature_panel_closure"
CLOSURE_PROOF_KIND = "feature_panel_closure_proof"
RETENTION_KIND = "feature_panel_retention_receipt"
PART_ROWS = "lake.results.panel_part"
BODY_ROWS = "lake.results.panel_body"
_HASH_BATCH_ROWS = 4096
_TABLES_HELD: weakref.WeakSet[_PanelPort] = weakref.WeakSet()


@dataclass(frozen=True, slots=True)
class PanelAdmission:
    """The immutable Panel artifact and the snapshot that admitted its body."""

    artifact_id: str
    catalog_snapshot: int


@dataclass(frozen=True, slots=True)
class PanelFileSeal:
    """A compatibility body's existing logical and physical commitments."""

    kind: str
    content_hash: str
    schema_wire: bytes
    body_digest: str
    row_count: int
    storage_form: str = "parquet"

    @property
    def facts(self) -> _BodyFacts:
        """Return the admitted physical facts in catalog column order."""
        return self.schema_wire, self.body_digest, self.row_count, self.storage_form


type _BodyFacts = tuple[bytes, str, int, str]


def _descriptor_rows(entries: Sequence[tuple[str, str, str, _BodyFacts]]) -> pa.Table:
    import pyarrow as pa  # lazy: only Panel admission or read needs Arrow

    schema = pa.schema(
        [
            ("artifact_id", pa.string()),
            ("kind", pa.string()),
            ("content_hash", pa.string()),
            ("schema_wire", pa.binary()),
            ("body_digest", pa.string()),
            ("row_count", pa.int64()),
            ("storage_form", pa.string()),
        ]
    )
    return pa.Table.from_pylist(
        [
            dict(zip(schema.names, (artifact, kind, content_hash, *facts), strict=True))
            for artifact, kind, content_hash, facts in entries
        ],
        schema=schema,
    )


class _DigestSink(io.RawIOBase):
    """Hash one Arrow stream through a sink without retaining encoded batches."""

    def __init__(self) -> None:
        super().__init__()
        self.digest = integrity_blake3()
        self.size = 0

    def writable(self) -> bool:
        return True

    def tell(self) -> int:
        return self.size

    def write(self, payload: bytes, /) -> int:
        self.digest.update(payload)
        self.size += len(payload)
        return len(payload)


def _array_digest(rows: pa.Table) -> str:
    import pyarrow as pa  # lazy: only Panel admission or read needs Arrow

    sink = _DigestSink()
    with pa.PythonFile(sink, mode="w") as stream, pa.ipc.new_stream(stream, rows.schema) as writer:
        for offset in range(0, rows.num_rows, _HASH_BATCH_ROWS):
            writer.write_table(rows.slice(offset, _HASH_BATCH_ROWS).combine_chunks())
    return tagged_blake3(sink.digest)


def _column(name: str) -> str:
    return "value_" + name.encode("utf-8").hex()


def _column_type(field: pa.Field) -> str:
    import pyarrow as pa  # lazy: only Panel admission or read needs Arrow

    known = {
        pa.date32(): "DATE",
        pa.string(): "VARCHAR",
        pa.large_string(): "VARCHAR",
        pa.float64(): "DOUBLE",
        pa.int64(): "BIGINT",
        pa.bool_(): "BOOLEAN",
    }
    if field.type not in known:
        raise DataError(
            f"Panel column {field.name} has no admitted storage type for {field.type}",
            code="data_layer.panel_column_type_invalid",
        )
    return known[field.type]


def _tables(port: _PanelPort, schema: pa.Schema | None = None) -> None:
    """Install each catalog table once. Add the whole part's missing columns in one commit."""
    run = port.lake.execute
    tables = ("panel_body", "panel_part")
    expected = len(tables)
    if port in _TABLES_HELD:
        installed = expected
    else:
        installed = storage.first(
            run(
                "SELECT count(*) FROM duckdb_tables() WHERE database_name = 'lake'"
                " AND schema_name = 'results' AND table_name IN (?, ?)",
                tables,
            )
        )[0]
    fields = port._catalog_columns(PART_ROWS) if installed == expected else {}
    added = [
        (_column(field.name), _column_type(field))
        for field in schema or ()
        if _column(field.name) not in fields
    ]
    if installed == expected and not added:
        _TABLES_HELD.add(port)
        return
    with storage.transaction(port.lake):
        if installed != expected:
            for sql in statements(schema_text("panel.sql")):
                run(sql).complete()
        for column, kind in added:
            run(f"ALTER TABLE {PART_ROWS} ADD COLUMN {column} {kind}").complete()
    port._columns.pop((PART_ROWS, ()), None)
    _TABLES_HELD.add(port)


def _register(port: _PanelPort, kind: str) -> int:
    log = port.log
    key = {"family": "artifact_type", "name": kind}
    current = log.read(
        "SELECT version FROM definition_current WHERE family = ? AND name = ?",
        ("artifact_type", kind),
    )
    if current:
        return int(current[0][0])
    spec = {
        "storage": "table",
        "table": "results.panel_body",
        "retention": "while_active",
    }
    attrs = key | {"version": 1}
    definition = attrs | {"spec": spec, "status": "standard", "owner": "host"}
    log.record(
        "definition.registered",
        ("definition", "artifact_type/" + kind),
        attrs,
        text=json.dumps(definition | {"text": "An admitted Feature Panel body."}, sort_keys=True),
        node="host",
    )
    return 1


def _existing(port: _PanelPort, kind: str, content_hash: str) -> tuple | None:
    found = storage.first(
        port.lake.execute(
            f"SELECT artifact_id, schema_wire, body_digest, row_count, storage_form,"
            f" count(*) OVER () FROM {BODY_ROWS} WHERE kind = ? AND content_hash = ? LIMIT 1",
            (kind, content_hash),
        )
    )
    if found is not None and found[-1] != 1:
        raise DataError("Panel part has several admissions", code="data_layer.panel_incomplete")
    return found[:-1] if found is not None else None


def _name(
    port: _PanelPort,
    *,
    artifact_id: str,
    kind: str,
    content_hash: str,
    catalog_snapshot: int | None,
    row_count: int,
    workspace: str | None,
) -> PanelAdmission:
    log = port.log
    held = log.read("SELECT body_state, shape FROM artifact WHERE artifact_id = ?", (artifact_id,))
    if held:
        state, shape = held[0]
        if state != "present":
            raise DataError("The Panel part was collected", code="data_layer.panel_collected")
        snapshot = int(json.loads(shape)["catalog_snapshot"])
        if workspace is not None and not log.read(
            "SELECT 1 FROM live_ref WHERE artifact_id = ?"
            " AND root_kind = 'workspace' AND root_id = ?",
            (artifact_id, workspace),
        ):
            log.record("artifact.held", ("artifact", artifact_id), {}, workspace=workspace)
            log.flush()
        return PanelAdmission(artifact_id, snapshot)
    if catalog_snapshot is None:
        # A retry may find its committed descriptor after a stop before its artifact event.
        previous = log.read(
            "SELECT json_extract(e.attrs, '$.catalog_snapshot') FROM event e,"
            " json_each(e.attrs, '$.artifact_ids') a"
            " WHERE e.type IN ("
            "SELECT type FROM event_type_name WHERE named = 'admission.committed')"
            " AND a.value = ? ORDER BY seq LIMIT 1",
            (artifact_id,),
        )
        if not previous:
            raise DataError(
                "Panel part has no committed admission", code="data_layer.panel_incomplete"
            )
        catalog_snapshot = int(previous[0][0])
    log.record(
        "artifact.produced",
        ("artifact", artifact_id),
        {
            "type": kind,
            "type_version": _register(port, kind),
            "identity_kind": "content",
            "storage": "table",
            "meaning": "An admitted Feature Panel body.",
            "content_digest": content_hash,
            "shape": {"catalog_snapshot": catalog_snapshot},
            "row_count": row_count,
            "held": workspace is not None,
        },
        workspace=workspace,
        node="host",
    )
    log.flush()
    return PanelAdmission(artifact_id, catalog_snapshot)


def _require_uncollected(port: _PanelPort, kind: str, content_hash: str) -> None:
    if port.log.read(
        "SELECT 1 FROM artifact a JOIN definition d"
        " ON d.definition_id = a.type_id AND d.version = a.type_version"
        " WHERE d.family = 'artifact_type' AND d.name = ? AND a.content_digest = ?",
        (kind, content_hash),
    ):
        raise DataError("The Panel part was collected", code="data_layer.panel_collected")


def publish_panel_part(
    port: _PanelPort, rows: pa.Table, *, content_hash: str, workspace: str | None
) -> PanelAdmission:
    """Admit one Arrow part and its descriptor as one results commit."""
    import numpy as np  # lazy: build ordered row offsets on direct Arrow admission
    import pyarrow as pa  # lazy: only Panel admission or read needs Arrow

    if not is_blake3(content_hash) or rows.num_rows == 0:
        raise DataError("Invalid sealed Panel part", code="data_layer.panel_part_invalid")
    schema = rows.schema.serialize().to_pybytes()
    digest = _array_digest(rows)
    with port._writer:
        if port._block is not None:
            raise DataError(
                "Panel publication needs its committed snapshot",
                code="data_layer.panel_admission_unsettled",
            )
        _tables(port)
        held = _existing(port, PART_KIND, content_hash)
        if held is not None:
            artifact_id, *facts = held
            if tuple(facts) != (schema, digest, rows.num_rows, "arrow"):
                raise DataError(
                    "Panel part commitment conflict", code="data_layer.panel_commitment_conflict"
                )
            snapshot = None
        else:
            _require_uncollected(port, PART_KIND, content_hash)
            _tables(port, rows.schema)
            artifact_id = uuid7()
            descriptor = _descriptor_rows(
                [(artifact_id, PART_KIND, content_hash, (schema, digest, rows.num_rows, "arrow"))]
            )
            values = rows.rename_columns([_column(name) for name in rows.column_names])
            values = values.append_column(
                "artifact_id", pa.repeat(pa.scalar(artifact_id), rows.num_rows)
            ).append_column("row_no", pa.array(np.arange(rows.num_rows, dtype=np.int64)))
            commit = port.publish_results({"panel_body": descriptor, "panel_part": values})
            snapshot = commit.snapshot
        return _name(
            port,
            artifact_id=artifact_id,
            kind=PART_KIND,
            content_hash=content_hash,
            catalog_snapshot=snapshot,
            row_count=rows.num_rows,
            workspace=workspace,
        )


def admit_panel_files(port: _PanelPort, seals: Sequence[PanelFileSeal], *, workspace: str) -> None:
    """Commit compatibility descriptors in one results admission, with no second body."""
    if not seals:
        return
    # A publication can cite the same part twice through a retained projection.
    unique: dict[tuple[str, str], PanelFileSeal] = {}
    for seal in seals:
        key = seal.kind, seal.content_hash
        if key in unique and unique[key] != seal:
            raise DataError(
                "Panel part commitment conflict", code="data_layer.panel_commitment_conflict"
            )
        unique[key] = seal

    with port._writer:
        if port._block is not None:
            raise DataError(
                "Panel publication needs its committed snapshot",
                code="data_layer.panel_admission_unsettled",
            )
        _tables(port)
        names: dict[tuple[str, str], str] = {}
        fresh = []
        for key, seal in unique.items():
            held = _existing(port, *key)
            if held is None:
                _require_uncollected(port, *key)
                artifact_id = uuid7()
                fresh.append((artifact_id, *key, seal.facts))
            else:
                artifact_id, *facts = held
                if tuple(facts) != seal.facts:
                    raise DataError(
                        "Panel part commitment conflict",
                        code="data_layer.panel_commitment_conflict",
                    )
            names[key] = artifact_id
        snapshot = None
        if fresh:
            snapshot = port.publish_results({"panel_body": _descriptor_rows(fresh)}).snapshot
        minted = {entry[0] for entry in fresh}
        with port.log.unit():
            for key, seal in unique.items():
                artifact_id = names[key]
                _name(
                    port,
                    artifact_id=artifact_id,
                    kind=seal.kind,
                    content_hash=seal.content_hash,
                    catalog_snapshot=snapshot if artifact_id in minted else None,
                    row_count=seal.row_count,
                    workspace=workspace,
                )


def read_panel_part(port: _PanelPort, artifact_id: str) -> pa.Table:
    """Read an admitted body's exact typed Arrow schema and row order."""
    import pyarrow as pa  # lazy: only Panel admission or read needs Arrow

    with port._writer:
        held = port.log.read(
            "SELECT body_state FROM artifact WHERE artifact_id = ?", (artifact_id,)
        )
        if not held or held[0][0] != "present":
            raise DataError("Panel part is unavailable", code="data_layer.panel_part_unavailable")
        descriptor = storage.first(
            port.lake.execute(
                f"SELECT schema_wire, row_count, storage_form, count(*) OVER () FROM {BODY_ROWS}"
                " WHERE artifact_id = ? LIMIT 1",
                (artifact_id,),
            )
        )
        if descriptor is None or descriptor[2] != "arrow" or descriptor[3] != 1:
            raise DataError("Panel part has no Arrow admission", code="data_layer.panel_incomplete")
        raw_schema, row_count, _, _ = descriptor
        schema = pa.ipc.read_schema(pa.BufferReader(raw_schema))
        columns = ", ".join(_column(name) for name in schema.names)
        rows = (
            port.lake.sql(
                f"SELECT {columns} FROM {PART_ROWS} WHERE artifact_id = ? ORDER BY row_no",
                params=(artifact_id,),
            )
            .to_arrow_table()
            .rename_columns(schema.names)
        )
        if rows.num_rows != row_count:
            raise DataError("Panel part row count changed", code="data_layer.panel_incomplete")
        return rows.cast(schema)
