"""Read one database in a Host-owned process and stage a bounded answer."""

from __future__ import annotations

import json
import os
import stat
import sys
from collections.abc import Iterator
from contextlib import suppress
from pathlib import Path
from typing import Any, Final
from zoneinfo import ZoneInfo

import duckdb
import pyarrow as pa
import pyarrow.compute as pc

from alphalattice.control.task_control.source_run import _here
from alphalattice.control.workspace_runtime.database import attach_source_database
from alphalattice.kernel import storage
from alphalattice.kernel.execution import child_process
from alphalattice.kernel.files import replace_with_retry
from alphalattice.protocols.plugin_contract.data_source import Ask, DataSource

MAX_COPY: Final = 4 << 30
PARAMETERS: Final = frozenset({"names", "first_day", "last_day"})
FUNCTIONS: Final = frozenset(
    {
        "abs",
        "avg",
        "count",
        "date_part",
        "date_trunc",
        "greatest",
        "least",
        "lower",
        "max",
        "min",
        "round",
        "sum",
        "timezone",
        "trim",
        "unnest",
        "upper",
        "%",
        "*",
        "+",
        "-",
        "/",
        "//",
    }
)
TYPES: Final = frozenset(
    {
        "BIGINT",
        "DATE",
        "DECIMAL",
        "DOUBLE",
        "FLOAT",
        "INTEGER",
        "SMALLINT",
        "TIMESTAMP",
        "TIMESTAMP_TZ",
        "TIMESTAMPTZ",
        "TINYINT",
        "VARCHAR",
    }
)
NUMBERS: Final = frozenset(
    {
        "tinyint",
        "smallint",
        "integer",
        "bigint",
        "hugeint",
        "utinyint",
        "usmallint",
        "uinteger",
        "ubigint",
        "uhugeint",
        "float",
        "double",
        "decimal",
    }
)
SQLITE_HEADER: Final = b"SQLite format 3\0"
BATCH_ROWS: Final = 32
SQL_NODES: Final = frozenset(
    {
        "BASE_TABLE",
        "CASE",
        "COLUMN_REF",
        "COMPARE_BETWEEN",
        "COMPARE_EQUAL",
        "COMPARE_GREATERTHAN",
        "COMPARE_GREATERTHANOREQUALTO",
        "COMPARE_IN",
        "COMPARE_LESSTHAN",
        "COMPARE_LESSTHANOREQUALTO",
        "COMPARE_NOTEQUAL",
        "COMPARE_NOT_IN",
        "CONJUNCTION_AND",
        "CONJUNCTION_OR",
        "DISTINCT_MODIFIER",
        "EMPTY",
        "FUNCTION",
        "JOIN",
        "LIMIT_MODIFIER",
        "OPERATOR_CAST",
        "OPERATOR_COALESCE",
        "OPERATOR_IS_NOT_NULL",
        "OPERATOR_IS_NULL",
        "OPERATOR_NOT",
        "ORDER_ASCENDING",
        "ORDER_DEFAULT",
        "ORDER_DESCENDING",
        "ORDER_MODIFIER",
        "SELECT_NODE",
        "STAR",
        "SUBQUERY",
        "TYPE",
        "VALUE_CONSTANT",
        "VALUE_PARAMETER",
    }
)


class Refused(Exception):
    """A control word and a row count safe to send back to the Host."""

    def __init__(self, code: str, rows: int = 0, *, column: str | None = None) -> None:
        """Keep the refusal's public classification."""
        super().__init__(code)
        self.code, self.rows = code, rows
        self.column = column


def _quoted(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _nodes(value: Any) -> Iterator[dict[str, Any]]:
    if isinstance(value, dict):
        yield value
        for one in value.values():
            yield from _nodes(one)
    elif isinstance(value, list):
        for one in value:
            yield from _nodes(one)


def _statement(con: duckdb.DuckDBPyConnection, query: str, ask: Ask, whole: bool) -> dict[str, Any]:
    try:
        parsed = con.extract_statements(query)
        if len(parsed) != 1 or parsed[0].type is not duckdb.StatementType.SELECT:
            raise Refused("statement")
        named = parsed[0].named_parameters
        if not named <= PARAMETERS:
            raise Refused("parameters")
        if not named and not whole:
            raise Refused("whole")
        (serialized,) = storage.first(con.execute("SELECT json_serialize_sql(?)", [query]))
        tree = json.loads(serialized)
    except (duckdb.Error, TypeError) as error:
        raise Refused("statement") from error
    if tree.get("error"):
        raise Refused("statement")
    has_table = False
    for node in _nodes(tree):
        kind = node.get("type")
        if isinstance(kind, str) and kind not in SQL_NODES:
            raise Refused("surface")
        if (node.get("cte_map") or {}).get("map") or node.get("sample"):
            raise Refused("surface")
        if kind == "BASE_TABLE":
            # DuckDB parses a two-part name as schema.table. Our fresh default catalog has no
            # schema called source, so this spelling resolves to the declared catalog as well.
            if node.get("catalog_name", "").lower() != "source" and not (
                not node.get("catalog_name") and node.get("schema_name", "").lower() == "source"
            ):
                raise Refused("surface")
            if node.get("schema_name", "").lower() in {"information_schema", "pg_catalog"}:
                raise Refused("surface")
            has_table = True
        if node.get("class") == "FUNCTION" and (
            node.get("catalog")
            or node.get("schema")
            or node.get("function_name", "").lower() not in FUNCTIONS
        ):
            raise Refused("surface")
        if node.get("class") in ("COLLATE", "LAMBDA", "WINDOW"):
            raise Refused("surface")
        if kind == "TYPE" and (
            node.get("catalog")
            or node.get("schema")
            or node.get("type_name", "").upper() not in TYPES
        ):
            raise Refused("surface")
    if not has_table:
        raise Refused("surface")
    values = {"names": list(ask.names), "first_day": ask.first_day, "last_day": ask.last_day}
    return {one: values[one] for one in named}


def _stamp(value: os.stat_result) -> tuple[int, int, int, int]:
    return value.st_dev, value.st_ino, value.st_size, value.st_mtime_ns


def _journal(path: Path) -> bool:
    for suffix, minimum in (("-wal", 0), ("-journal", 1)):
        with suppress(FileNotFoundError):
            if path.with_name(path.name + suffix).stat().st_size >= minimum:
                return True
    return False


def _sqlite_copy(original: str, target: Path) -> None:
    path = _here(Path(original))
    if path is None or not path.is_absolute():
        raise Refused("file")
    for _ in range(2):
        try:
            before = path.stat()
            if not stat.S_ISREG(before.st_mode):
                raise Refused("file")
            if _journal(path):
                raise Refused("snapshot")
            if before.st_size > MAX_COPY:
                raise Refused("copy_limit")
            with path.open("rb") as read, target.open("wb") as write:
                header = read.read(100)
                if not header.startswith(SQLITE_HEADER):
                    raise Refused("format")
                write.write(header)
                total = len(header)
                while chunk := read.read(1 << 20):
                    total += len(chunk)
                    if total > MAX_COPY:
                        raise Refused("copy_limit")
                    write.write(chunk)
                stable = _stamp(before) == _stamp(os.fstat(read.fileno()))
            if (
                stable
                and total == before.st_size
                and _stamp(before) == _stamp(path.stat())
                and not _journal(path)
            ):
                return
        except OSError as error:
            raise Refused("file") from error
    raise Refused("snapshot")


def _attach(
    con: duckdb.DuckDBPyConnection,
    source: DataSource,
    folder: Path,
    secret: str,
    zone: ZoneInfo | None,
) -> None:
    database = source.database
    assert database is not None
    if database.file is not None:
        copy = folder / "source.sqlite"
        _sqlite_copy(database.file, copy)
        attach_source_database(con, str(copy), engine="sqlite", use_login=False)
        return
    user, _, password = secret.partition(":")
    assert database.port is not None and database.host and database.database
    # This is a private, in-memory secret. SQL from the declaration is checked and runs later.
    engine = database.engine
    host = "127.0.0.1" if engine == "mysql" and database.host == "localhost" else database.host
    transport = ""
    if engine == "postgres":
        tls = "sslmode=verify-full sslrootcert=system" if database.tls else "sslmode=disable"
        transport = f"{tls} passfile=source-no-password-file connect_timeout=10 gssencmode=disable"
        if zone is not None:
            transport += f" options='-c TimeZone={zone.key}'"
    elif engine == "mysql":
        mode = "verify_identity" if database.tls else "disabled"
        transport = f"ssl_mode={mode}"
        if zone is not None:
            con.execute("SET mysql_session_time_zone = ?", [zone.key])
    options = (
        f"TYPE {engine}, HOST {_quoted(host)}, PORT {database.port}, "
        f"DATABASE {_quoted(database.database)}, USER {_quoted(user)}, PASSWORD {_quoted(password)}"
    )
    con.execute(f"CREATE TEMPORARY SECRET source_login ({options})")
    attach_source_database(con, transport, engine=engine, use_login=True)
    con.execute("DROP TEMPORARY SECRET source_login")


def _identifier(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


def _date_in_zone(clock: str, zone: ZoneInfo | None) -> str:
    if zone is None:
        return "error('source_database_day_zone')"
    return f"CAST(timezone({_quoted(zone.key)}, {clock}) AS DATE)"


def _day_expression(column: str, kind: str, zone: ZoneInfo | None) -> str:
    if kind == "date":
        return column
    if kind == "timestamp with time zone":
        nonnull = _date_in_zone(column, zone)
    elif kind.startswith("timestamp"):
        nonnull = "error('source_database_naive')"
    elif kind == "varchar":
        date_only = f"regexp_full_match({column}, '[0-9]{{4}}-[0-9]{{2}}-[0-9]{{2}}')"
        has_offset = f"regexp_matches({column}, '[T ].*(Z|[+-][0-9]{{2}}:?[0-9]{{2}})$')"
        dated = _date_in_zone(f"CAST({column} AS TIMESTAMPTZ)", zone)
        nonnull = (
            f"CASE WHEN {date_only} THEN CAST({column} AS DATE) "
            f"WHEN {has_offset} THEN {dated} ELSE error('source_database_naive') END"
        )
    else:
        raise Refused("types")
    return f"CASE WHEN {column} IS NULL THEN NULL ELSE {nonnull} END"


def _projection(
    relation: duckdb.DuckDBPyRelation,
    source: DataSource,
    zone: ZoneInfo | None,
    most: int,
    password: str,
) -> duckdb.DuckDBPyRelation:
    """Serialize typed columns in DuckDB and keep the result in Arrow until writing batches."""
    columns = relation.columns
    must = source.row(source.parts()[0]).keys() | source.columns.keys()
    required = {source.columns.get(ours, ours) for ours in must} - {None}
    wanted = required | (source.row().keys() - source.columns.keys())
    if not required.issubset(columns) or any(columns.count(name) > 1 for name in wanted):
        raise Refused("column")
    if password and any(password in name for name in wanted.intersection(columns)):
        raise Refused("secret_result")
    day = source.columns.get("day", "day")
    fields, too_wide, confidential = [], [], []
    for name, type_ in zip(columns, relation.types, strict=True):
        if name not in wanted:
            continue
        column, kind = _identifier(name), type_.id
        if name == day:
            value = _day_expression(column, kind, zone)
        elif kind.startswith("timestamp") and kind != "timestamp with time zone":
            value = f"CASE WHEN {column} IS NOT NULL THEN error('source_database_naive') END"
        elif kind in {"varchar", "date", "timestamp with time zone", "null"} or kind in NUMBERS:
            value = column
        else:
            raise Refused("types")
        if password and (kind == "varchar" or kind in NUMBERS):
            # Check the returned text itself. Numbers keep the spelling sent in the JSON.
            checked = column if kind == "varchar" else f"CAST(to_json({column}) AS VARCHAR)"
            confidential.append(f"contains({checked}, getvariable('source_result_password'))")
        if kind == "varchar":
            bound = source.limits.bytes
            # Guard raw text before JSON can expand it. Only borderline cells need an
            # encoded length. The longest JSON escape for one byte occupies six bytes.
            over = (
                f"CASE WHEN strlen({column}) > {bound} THEN true "
                f"WHEN 6 * strlen({column}) + 2 > {bound} "
                f"THEN strlen(CAST(to_json({column}) AS VARCHAR)) > {bound} ELSE false END"
            )
            too_wide.append(f"WHEN {over} THEN {_quoted(name)}")
            value = f"CASE WHEN NOT ({over}) THEN {value} END"
        fields.append(f"{column} := {value}")
    oversized = f"CASE {' '.join(too_wide)} END" if too_wide else "NULL::VARCHAR"
    found_secret = f"coalesce({' OR '.join(confidential)}, false)" if confidential else "false"
    return relation.limit(most + 1).select(
        f"CAST(to_json(struct_pack({', '.join(fields)})) AS VARCHAR), {oversized}, {found_secret}"
    )


def _received(folder: Path, rows: int) -> None:
    next_count = folder / "count.next"
    next_count.write_text(str(rows), encoding="ascii")
    replace_with_retry(next_count, folder / "count")


def _write(
    con: duckdb.DuckDBPyConnection,
    source: DataSource,
    bindings: dict[str, Any],
    folder: Path,
    zone: ZoneInfo | None,
    secret: str,
) -> None:
    database = source.database
    assert database is not None
    most = source.limits.rows or 100_000
    relation = con.sql(database.select, params=bindings or None)
    password = secret.partition(":")[2]
    if password:
        con.execute("SET VARIABLE source_result_password = ?", [password])
    projected = _projection(relation, source, zone, most, password)
    count, size = 0, 2
    with (folder / "answer").open("xb") as sink:
        sink.write(b"[")
        for batch in projected.to_arrow_reader(min(BATCH_ROWS, most + 1)):
            preceding = count
            count += batch.num_rows
            _received(folder, count)
            if count > most:
                raise Refused("rows", count)
            if password and pc.any(batch.column(2)).equals(pa.scalar(True)):
                raise Refused("secret_result", count)
            oversized = batch.column(1)
            if oversized.null_count < len(oversized):
                raise Refused("bytes", count, column=pc.drop_null(oversized)[0].as_py())
            lines = batch.column(0)
            lengths = pc.binary_length(lines.cast(pa.binary()))
            body_bytes = int(lengths.to_numpy(zero_copy_only=True).sum(dtype="int64"))
            size += body_bytes + batch.num_rows - (preceding == 0)
            if size > source.limits.bytes:
                raise Refused("bytes", count)
            if preceding:
                sink.write(b",")
            joined = pc.binary_join(pa.ListArray.from_arrays([0, len(lines)], lines), ",")
            sink.write(joined[0].as_py().encode())
        sink.write(b"]")


def _native_failure(error: Exception, phase: str, sqlite: bool) -> str:
    """Classify a native error. No part of its message leaves the process."""
    words = str(error).lower()
    if phase == "extension":
        return "wheel"
    if phase == "attach":
        if sqlite:
            return "format"
        if any(
            one in words
            for one in ("authentication failed", "access denied", "no password supplied")
        ):
            return "password"
        if any(
            one in words
            for one in (
                "does not support ssl",
                "ssl error",
                "ssl connection",
                "ssl is required",
                "certificate verify",
                "did not match the host name",
                "certificate verification",
                "tls error",
                "tls handshake",
            )
        ):
            return "tls"
        if "time zone" in words or "timezone" in words:
            return "day_zone"
        return "unreachable"
    if "source_database_naive" in words:
        return "naive"
    if "source_database_day_zone" in words:
        return "day_zone"
    if "column" in words or "binder" in words:
        return "column"
    if "table" in words or "catalog" in words:
        return "table"
    return "read"


def main() -> None:
    """Accept only the Host's stdin. Return a control receipt apart from the staged rows."""
    if os.name != "nt":
        child_process.watch_spawn_parent(int(sys.argv[1]))
    params = json.load(sys.stdin)
    source = DataSource.model_validate_json(json.dumps(params["source"]))
    ask = Ask.model_validate_json(json.dumps(params["ask"]))
    folder = Path(params["folder"])
    os.chdir(folder)
    secret = params["secret"]
    zone = ZoneInfo(params["zone"]) if params["zone"] else None
    phase = "config"
    result: dict[str, Any] = {"ok": True}
    try:
        with storage.connect(
            storage.MEMORY,
            read_only=False,
            config={
                "autoload_known_extensions": False,
                "autoinstall_known_extensions": False,
                "threads": 1,
                "memory_limit": "512MiB",
                "temp_directory": str(folder / "temp"),
            },
        ) as con:
            database = source.database
            assert database is not None
            bindings = _statement(con, database.select, ask, database.whole)
            if zone is not None:
                con.execute("SET TimeZone = ?", [zone.key])
            phase = "extension"
            con.execute(f"LOAD {_quoted(params['extension'])}")
            phase = "attach"
            _attach(con, source, folder, secret, zone)
            con.execute("SET enable_external_access=false")
            con.execute("SET lock_configuration=true")
            phase = "read"
            _write(con, source, bindings, folder, zone, secret)
    except Refused as error:
        result = {"code": error.code, "rows": error.rows}
        if error.column is not None:
            result["column"] = error.column
    except (TypeError, ValueError, OverflowError):
        result = {"code": "types", "rows": 0}
    except (duckdb.Error, OSError) as error:
        result = {
            "code": _native_failure(
                error, phase, source.database is not None and not source.asks_network
            ),
            "rows": 0,
        }
    (folder / "receipt").write_text(json.dumps(result), encoding="ascii")


if __name__ == "__main__":
    main()
