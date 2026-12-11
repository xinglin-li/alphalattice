"""Write and read a result body's extent in the DuckLake commit that admitted it."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from contextlib import closing
from pathlib import Path
from typing import Any, Final, NamedTuple

from alphalattice.capabilities.domain_contracts.spans import span
from alphalattice.control.workspace_runtime.verified_facts import file_read_stamp, full_proof
from alphalattice.kernel import storage
from alphalattice.kernel.identity import Stamp

RESULT_RECEIPTS: Final = "result_receipts"
RESULT_RECEIPT_VERSION: Final = 1
RESULT_VALUE_ORDER: Final = {
    "execution_outcome": "formation_session, listing_id",
    "holding": "as_of, listing_id",
    "series": "name, session_date",
}
RESULT_RECEIPT_TABLES: Final = frozenset(RESULT_VALUE_ORDER) | {
    "breakdown",
    "risk_covariance_cell",
    "risk_covariance_order",
}

_METADATA: Final = "__ducklake_metadata_lake.main"
_CHANGES: Final = f"{_METADATA}.ducklake_snapshot_changes"
_VALUE_BATCH_ROWS: Final = 4096


class ResultExtent(NamedTuple):
    """The current extent, with the comparison projection when the writer bound it."""

    rows: int
    values: str | None


def write_result_receipts(
    reader: Any,
    root: Path,
    inputs: Mapping[str, tuple[str, Any]],
    tables: dict[str, Any],
    files: dict[str, Stamp],
) -> None:
    """Record extents and file stamps after INSERT, before committing its snapshot."""
    queries = [
        f"SELECT '{table}' AS result_table, artifact_id, filename, count(*) AS extent"
        f" FROM lake.results.{table} WHERE artifact_id IN (SELECT artifact_id FROM {source})"
        " GROUP BY artifact_id, filename"
        for table, (source, _) in inputs.items()
    ]
    with span("read", "result_writer_extent"):
        groups, artifacts, filenames, extents = storage.first(
            reader.execute(
                "SELECT list(result_table), list(artifact_id), list(filename), list(extent)"
                " FROM (" + " UNION ALL ".join(queries) + ")"
            )
        )
    names: dict[str, str | None] = {}
    counts: dict[str, dict[str, int]] = {}
    paths: dict[tuple[str, str], set[str]] = {}
    unavailable = set()
    for table, artifact, filename, extent in zip(
        groups or (), artifacts or (), filenames or (), extents or (), strict=True
    ):
        rows = counts.setdefault(table, {})
        rows[artifact] = rows.get(artifact, 0) + extent
        if filename not in names:
            names[filename] = _record_file(root, filename, files)
        key = table, artifact
        if (name := names[filename]) is None:
            unavailable.add(key)
        else:
            paths.setdefault(key, set()).add(name)
    for table, (_, schema) in inputs.items():
        recorded = tables.setdefault(table, {})
        if recorded is None:
            continue
        if table not in counts:
            tables[table] = None
            continue
        for artifact, extent in counts[table].items():
            recorded[artifact] = None
            key = table, artifact
            if key in unavailable:
                continue
            values = None
            if schema is not None:
                values = _written_values(reader, table, artifact, extent, schema)
            recorded[artifact] = [extent, values, sorted(paths[key])]


def _record_file(root: Path, filename: str, files: dict[str, Stamp]) -> str | None:
    try:
        path = Path(filename).resolve(strict=True)
        name = path.relative_to(root / "data").as_posix()
        relative = f"data/{name}"
        if relative not in files:
            files[relative] = _stamp(path)
        return relative
    except (OSError, ValueError, TypeError):
        return None


def _stamp(path: Path) -> Stamp:
    with path.open("rb") as handle:
        return file_read_stamp(handle)


def _written_values(
    reader: Any, table: str, artifact: str, row_count: int, schema: Any
) -> str | None:
    """Hash the stored projection using the publisher's comparison types and row order."""
    import pyarrow as pa  # lazy: the optional data extra is needed for value proofs only
    import pyarrow.compute as pc  # lazy: only the writer checks whether proof values contain NaN

    from alphalattice.capabilities.domain_contracts.arrow_identity import (  # lazy: Arrow extra
        arrow_table_content_hash,
    )

    columns = ", ".join('"' + name.replace('"', '""') + '"' for name in schema.names)
    query = (
        f"SELECT {columns} FROM lake.results.{table} WHERE artifact_id = ?"
        f" ORDER BY {RESULT_VALUE_ORDER[table]}"
    )

    def cast_batches(batches: Any) -> Any:
        yes = pa.scalar(True)
        for batch in batches:
            typed = batch.cast(schema)
            if any(
                pc.any(pc.is_nan(column)).equals(yes)
                for column in typed.columns
                if pa.types.is_floating(column.type)
            ):
                raise ValueError("NaN has no result equality receipt")
            yield typed

    try:
        with (
            span("read", "result_writer_values"),
            closing(reader.sql(query, params=(artifact,))) as relation,
            relation.to_arrow_reader(_VALUE_BATCH_ROWS) as batches,
            pa.RecordBatchReader.from_batches(schema, cast_batches(batches)) as typed,
        ):
            return arrow_table_content_hash(typed, row_count=row_count)
    except (pa.ArrowException, ValueError, TypeError):
        return None


def read_result_receipts(
    reader: Any, root: Path, requested: Mapping[str, Sequence[str]]
) -> dict[tuple[str, str], ResultExtent]:
    """Read only the writer proofs that can cover each requested artifact.

    The results schema writes files. Exact file bounds rule out unrelated admissions before
    their commit JSON is read. A missing bound keeps the file in consideration. A changed,
    unproved, or unreadable candidate still leaves the caller's body check in charge.
    """
    if not requested or full_proof():
        return {}
    wanted = sorted(
        {(table, artifact) for table, artifacts in requested.items() for artifact in artifacts}
    )
    with span("read", "result_commit_receipt"):
        tables, artifacts, proofs = storage.first(
            reader.execute(
                f"""WITH wanted AS (
                    SELECT pair[1] AS table_name, pair[2] AS artifact
                    FROM (SELECT unnest(CAST(? AS JSON)::VARCHAR[][]) AS pair)
                ), active AS (
                    SELECT wanted.*, t.table_id, col.column_id,
                           '/tables/' || replace(replace(wanted.table_name, '~', '~0'), '/', '~1')
                               AS table_path,
                           '/' || replace(replace(wanted.artifact, '~', '~0'), '/', '~1')
                               AS artifact_path
                    FROM wanted JOIN {_METADATA}.ducklake_table t USING (table_name)
                    JOIN {_METADATA}.ducklake_schema s USING (schema_id)
                    JOIN {_METADATA}.ducklake_column col USING (table_id)
                    WHERE t.end_snapshot IS NULL AND s.end_snapshot IS NULL
                      AND col.end_snapshot IS NULL AND s.schema_name = 'results'
                      AND col.column_name = 'artifact_id'
                ), possible AS MATERIALIZED (
                    SELECT a.*, f.begin_snapshot AS snapshot_id,
                           bool_or(f.partial_max IS NOT NULL OR EXISTS (
                               SELECT 1 FROM {_METADATA}.ducklake_delete_file d
                               WHERE d.data_file_id = f.data_file_id AND d.end_snapshot IS NULL
                           )) AS rewritten
                    FROM active a JOIN {_METADATA}.ducklake_data_file f USING (table_id)
                    LEFT JOIN {_METADATA}.ducklake_file_column_stats stats
                        ON stats.data_file_id = f.data_file_id AND stats.column_id = a.column_id
                    WHERE f.end_snapshot IS NULL
                      AND NOT coalesce(
                          stats.min_is_exact = 1 AND stats.min_value > a.artifact, false)
                      AND NOT coalesce(
                          stats.max_is_exact = 1 AND stats.max_value < a.artifact, false)
                    GROUP BY ALL
                ), loaded AS (
                    SELECT p.*, json_extract(
                        try_cast(c.commit_extra_info AS JSON), '/result_receipts')
                                     AS section
                    FROM possible p LEFT JOIN {_CHANGES} c USING (snapshot_id)
                ), parsed AS (
                    SELECT *, json_extract(section, table_path) AS binding,
                              json_extract(section, '/files') AS files
                    FROM loaded
                ), matches AS (
                    SELECT *, json_extract(binding, artifact_path) AS proof,
                           NOT rewritten AND coalesce(
                               json_extract(section, '/version') = '1'::JSON
                               AND json_type(binding) = 'OBJECT'
                               AND json_type(files) = 'OBJECT', false
                           ) AS usable
                    FROM parsed
                ), selected AS MATERIALIZED (
                    SELECT * FROM matches WHERE NOT usable OR proof IS NOT NULL
                    QUALIFY row_number() OVER (
                        PARTITION BY table_name, artifact ORDER BY snapshot_id DESC
                    ) = 1
                ), boundary AS (
                    SELECT (SELECT max(snapshot_id) FROM {_METADATA}.ducklake_snapshot) AS tip,
                           (SELECT min(snapshot_id) FROM selected WHERE usable) AS first
                ), recent AS MATERIALIZED (
                    SELECT c.snapshot_id, string_split(c.changes_made, ',') AS changes
                    FROM {_CHANGES} c CROSS JOIN boundary
                    WHERE c.snapshot_id >= first AND c.snapshot_id <= tip
                ), blocked AS (
                    SELECT a.table_id, max(r.snapshot_id) AS last
                    FROM (SELECT DISTINCT table_id FROM active) a CROSS JOIN recent r
                    WHERE r.changes IS NULL OR list_has_any(
                        list_transform(r.changes, lambda x: CASE
                            WHEN split_part(x, ':', 1) <> 'inserted_into_table'
                            THEN try_cast(split_part(x, ':', 2) AS BIGINT) END),
                        [a.table_id]
                    )
                    GROUP BY a.table_id
                ), safe AS (
                    SELECT selected.* FROM selected CROSS JOIN boundary
                    LEFT JOIN blocked USING (table_id)
                    WHERE usable AND proof IS NOT NULL
                      AND (blocked.last IS NULL OR blocked.last < selected.snapshot_id)
                      AND (SELECT count(*) FROM recent) = tip - first + 1
                )
                SELECT list(table_name), list(artifact),
                       list(json_object('extent', proof, 'files', (
                           SELECT json_group_object(
                               json_extract_string(path.value, '$'),
                               json_extract(files, '/' || replace(replace(
                                   json_extract_string(path.value, '$'), '~', '~0'), '/', '~1'))
                           )
                           FROM json_each(proof, '$[2]') path
                           WHERE json_type(path.value) = 'VARCHAR'
                       )))
                FROM safe""",
                (json.dumps(wanted),),
            )
        )
        found = {}
        stamps: dict[str, Stamp | None] = {}
        for table, artifact, proof in zip(tables or (), artifacts or (), proofs or (), strict=True):
            body = json.loads(proof)
            match body["extent"]:
                case [int() as rows, values, list() as paths] if (
                    type(rows) is int
                    and rows > 0
                    and paths
                    and all(isinstance(name, str) for name in paths)
                    and isinstance(body["files"], dict)
                    and _unchanged_files(root, paths, body["files"], stamps)
                ):
                    found[table, artifact] = ResultExtent(
                        rows, values if isinstance(values, str) else None
                    )
        return found


def matches_result_values(receipt: ResultExtent | None, table: Any) -> bool:
    """Check the same comparison projection against the receipt's admitted values."""
    if receipt is None or receipt.rows != table.num_rows or receipt.values is None:
        return False
    import pyarrow as pa  # lazy: the optional data extra is needed for value proofs only

    from alphalattice.capabilities.domain_contracts.arrow_identity import (  # lazy: Arrow extra
        arrow_table_content_hash,
    )

    try:
        return receipt.values == arrow_table_content_hash(table)
    except (pa.ArrowException, ValueError, TypeError):
        return False


def _unchanged_files(
    root: Path,
    names: Sequence[str],
    recorded: Mapping[str, Sequence[int]],
    seen: dict[str, Stamp | None],
) -> bool:
    for name in names:
        if name not in seen:
            try:
                path = (root / name).resolve(strict=True)
                seen[name] = _stamp(path) if path.is_relative_to(root / "data") else None
            except (OSError, ValueError):
                seen[name] = None
        if seen[name] is None or list(seen[name]) != recorded.get(name):
            return False
    return True
