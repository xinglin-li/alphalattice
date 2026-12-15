"""Write and read a result body's extent in the DuckLake commit that admitted it."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from contextlib import closing
from pathlib import Path
from threading import Lock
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


class ResultReceiptFrontier:
    """Continuity and latest blocking changes on one held catalog's snapshot stream."""

    def __init__(self) -> None:
        """Start without knowledge about any committed snapshot."""
        self.lock = Lock()
        self.tip = -1
        self.gap = -1
        self.blocked: dict[str, int] = {}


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
    reader: Any,
    root: Path,
    requested: Mapping[str, Sequence[str]],
    frontier: ResultReceiptFrontier,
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
        with frontier.lock:
            tip, gap, blocked, tables, artifacts, snapshots, proofs = storage.first(
                reader.execute(
                    f"""WITH wanted AS (
                    SELECT pair[1] AS table_name, pair[2] AS artifact
                    FROM (SELECT unnest(?::VARCHAR[][]) AS pair)
                ), receipt_tables AS MATERIALIZED (
                    SELECT t.table_name, t.table_id
                    FROM {_METADATA}.ducklake_table t
                    JOIN {_METADATA}.ducklake_schema s USING (schema_id)
                    WHERE t.end_snapshot IS NULL AND s.end_snapshot IS NULL
                      AND s.schema_name = 'results'
                      AND t.table_name IN (SELECT unnest(?::VARCHAR[]))
                ), active AS (
                    SELECT wanted.*, t.table_id, col.column_id,
                           '/tables/' || replace(replace(wanted.table_name, '~', '~0'), '/', '~1')
                               AS table_path,
                           '/' || replace(replace(wanted.artifact, '~', '~0'), '/', '~1')
                               AS artifact_path
                    FROM wanted JOIN receipt_tables t USING (table_name)
                    JOIN {_METADATA}.ducklake_column col USING (table_id)
                    WHERE col.end_snapshot IS NULL AND col.column_name = 'artifact_id'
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
                    SELECT max(snapshot_id) AS tip FROM {_METADATA}.ducklake_snapshot
                ), recent AS MATERIALIZED (
                    SELECT c.snapshot_id, c.changes_made, lag(c.snapshot_id, 1, ?::BIGINT)
                        OVER (ORDER BY c.snapshot_id) AS previous
                    FROM {_CHANGES} c
                    WHERE c.snapshot_id > ? AND c.snapshot_id <= (SELECT tip FROM boundary)
                ), continuity AS (
                    SELECT tip, greatest(
                        ?::BIGINT,
                        max(CASE WHEN changes_made IS NULL THEN snapshot_id
                                 WHEN snapshot_id > previous + 1 THEN snapshot_id - 1 END),
                        CASE WHEN coalesce(max(snapshot_id), ?::BIGINT) < tip THEN tip END
                    ) AS gap
                    FROM boundary LEFT JOIN recent ON true GROUP BY tip
                ), changed_tables AS (
                    SELECT t.table_name, max(r.snapshot_id) AS last
                    FROM recent r
                    CROSS JOIN unnest(string_split(r.changes_made, ',')) AS u(change)
                    JOIN receipt_tables t
                        ON t.table_id = try_cast(split_part(change, ':', 2) AS BIGINT)
                    WHERE split_part(change, ':', 1) <> 'inserted_into_table'
                    GROUP BY t.table_name
                ), file_paths AS (
                    SELECT table_name, artifact, snapshot_id, proof, files,
                           list_transform(list_filter(
                               try_cast(json_extract(proof, '$[2]') AS JSON[]),
                               lambda path: json_type(path) = 'VARCHAR'),
                               lambda path: json_extract_string(path, '$')) AS names
                    FROM selected WHERE usable AND proof IS NOT NULL
                ), results AS (
                    SELECT list(table_name) AS tables, list(artifact) AS artifacts,
                           list(snapshot_id) AS snapshots,
                           list(json_object('extent', proof, 'names', names, 'stamps',
                               list_transform(names, lambda name: json_extract(
                                   files, '/' || replace(replace(name, '~', '~0'), '/', '~1')
                               )))) AS proofs
                    FROM file_paths
                )
                SELECT tip, gap, (SELECT map(list(table_name), list(last)) FROM changed_tables),
                       tables, artifacts, snapshots, proofs
                FROM continuity CROSS JOIN results""",
                    (
                        wanted,
                        sorted(RESULT_RECEIPT_TABLES),
                        frontier.tip,
                        frontier.tip,
                        frontier.gap,
                        frontier.tip,
                    ),
                )
            )
            # An older read transaction may still hold a snapshot before this prefix.
            # Its caller takes the body proof, and its read does not move the held frontier.
            if tip is None or tip < frontier.tip:
                return {}
            frontier.tip = tip
            frontier.gap = gap
            if blocked:
                frontier.blocked = frontier.blocked | blocked
            blockers = frontier.blocked
        found = {}
        stamps: dict[str, Stamp | None] = {}
        for table, artifact, snapshot, proof in zip(
            tables or (), artifacts or (), snapshots or (), proofs or (), strict=True
        ):
            if snapshot <= max(gap, blockers.get(table, -1)):
                continue
            body = json.loads(proof)
            match body["extent"]:
                case [int() as rows, values, list() as paths] if (
                    type(rows) is int
                    and rows > 0
                    and paths
                    and all(isinstance(name, str) for name in paths)
                    and body["names"] == paths
                    and _unchanged_files(
                        root, paths, dict(zip(paths, body["stamps"], strict=True)), stamps
                    )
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
