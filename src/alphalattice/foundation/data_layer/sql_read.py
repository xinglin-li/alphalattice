"""An agent's own read-only SQL over the market and the history (doc 09, step 3).

A reading process of its own (`reading.serve`) answers it from a locked session: the log's SQLite
and the DuckLake catalog attached READ_ONLY, then every file and network read turned off
(`enable_external_access`) and the configuration locked, so no statement reaches a file, the
network or another database, and none turns either back on. One statement is read, and only when
DuckDB's own parser classifies it SELECT. Its surface is the register (`surface`,
schema/surface.json): the views that stand there with a line for each of their columns, never the
log's or the catalog's tables nor a view the register does not name. Every relation it names, read
from DuckDB's own parse tree, is one of those views, one of its own CTEs or a row generator, and
it calls no function that reads the engine's settings or catalog. Its answer is cut at `ROWS` rows
and runs under the reader's deadline (`reading.READ_SECONDS`). A refusal says what to change in
the register's words, the names nearest to one it does not know and the columns of the views it
names; DuckDB's own words are withheld, and an answer holding a path of this machine is refused.

`take` writes such a statement's whole table to a file instead, by DuckDB's own COPY: over the
market's views alone, at most `TAKEN_ROWS` rows, in the one folder the session may write to.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import sys
import tempfile
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import ExitStack, contextmanager
from datetime import date, datetime, time, timedelta
from difflib import get_close_matches
from itertools import chain
from pathlib import Path
from typing import Any, Final

from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.data_layer import (
    factor_view,
    past_members,
    source_tables,
    sql_known,
    sql_slips,
)
from alphalattice.foundation.data_layer.member_days import (
    FILED,
    MEMBERS_WERE_PUBLIC,
    MemberAsked,
    changes_line,
    line_of,
    member_asked,
    worth_line,
)
from alphalattice.foundation.data_layer.root import sql_path
from alphalattice.foundation.data_layer.world_tables import (
    FACTOR,
    MARKS,
    SURFACE,
    VIEWS,
    declared_views,
)
from alphalattice.kernel import storage

ROWS: Final = 1000
"""The most rows a statement answers with; a longer answer is cut there and says so."""
CHARACTERS: Final = 8192
"""The longest statement read."""
_INTERVAL_MONTH_DAYS: Final = 30
_NANOSECONDS_PER_MICROSECOND: Final = 1000

TAKEN_ROWS: Final = 5_000_000
"""The most rows one taken table holds; a longer one is refused whole."""
_LOCKED: Final = ("SET enable_external_access = false", "SET lock_configuration = true")
_GENERATORS: Final = frozenset({"range", "generate_series", "unnest"})
"""Table functions besides the views' macros a statement may read: they make rows, read none."""
_ENGINE_READS: Final = ("current_setting", "getvariable", "duckdb_", "pragma_")
"""Scalar functions, by name or prefix, that read the engine's settings or catalog."""
_BROUGHT: Final[dict[int, list[source_tables.KeptRows]]] = {}
"""The files of the person's own sources that the session of this process holds."""
NO_MARKET: Final = "no prices stand here yet; prepare the market's data first, then ask again"
"""What a question to the market is told before any was prepared."""
ONE_DAYS: Final = (
    "`total_return` is that day's return, dividends in, as a fraction. For a span, multiply"
    " (1 + it) over the days."
)
"""What an answer that gives the column as it stands says: by its name alone it was read as the
return of the whole span."""
_MISSING: Final = re.compile(
    r'(?:Referenced column|column named|Referenced table) "([^"]+)"|Function with name "?(\w+)"?'
)
"""Where DuckDB's refusal names what it did not know: a column, a table's alias or a function. Only
the name is taken, and only when the statement itself holds it."""


# Only a plain SELECT with one relation can rule a read out without parsing or running it.
# Anything more expressive is inconclusive. Quoted literals are matched as one token.
_COLUMN: Final = r"(?:[a-z_][a-z_0-9]*\.)?[a-z_][a-z_0-9]*"
_VALUE: Final = r"(?:(?:DATE\s+)?'(?:[^']|'')*'|[+-]?\d+(?:\.\d+)?)"
_OPERATOR: Final = r"<=|>=|<>|!=|=|<|>"
_CONDITION: Final = (
    rf"{_COLUMN}\s*(?:(?:{_OPERATOR})\s*{_VALUE}|BETWEEN\s+{_VALUE}\s+AND\s+{_VALUE})"
)
_PROJECTION: Final = (
    rf"(?:{_COLUMN}|(?:COUNT|MIN|MAX|SUM|AVG)\s*\(\s*(?:DISTINCT\s+)?(?:\*|{_COLUMN})\s*\))"
    rf"(?:\s+AS\s+{_COLUMN})?"
)
_SELECT: Final = re.compile(
    rf"\s*SELECT\s+(?:DISTINCT\s+)?(?:\*|{_PROJECTION}(?:\s*,\s*{_PROJECTION})*)"
    rf"\s+FROM\s+([a-z_][a-z_0-9]*)"
    rf"(?:\s+WHERE\s+({_CONDITION}(?:\s+AND\s+{_CONDITION})*))?"
    rf"(?:\s+ORDER\s+BY\s+{_COLUMN}(?:\s+ASC|\s+DESC)?)?"
    rf"(?:\s+LIMIT\s+[0-9]+)?\s*;?\s*",
    re.IGNORECASE,
)
_PREDICATE: Final = re.compile(
    rf"(?:^|\s+AND\s+)({_COLUMN})\s*(?:({_OPERATOR})\s*({_VALUE})"
    rf"|BETWEEN\s+({_VALUE})\s+AND\s+({_VALUE}))",
    re.IGNORECASE,
)
_DATE_VALUE: Final = re.compile(r"(?:DATE\s+)?'(\d{4}-\d{2}-\d{2})'", re.IGNORECASE)
_SEALED_VALUE_DAYS: Final = dict.fromkeys(
    ("price", "source_price", "source_value", "source_row", FACTOR), "day"
)
_WITHOUT_SEALED_VALUES: Final = frozenset(
    {"company", "member", "agent_daily", "node_io", "search_size", "search_size_by_selection"}
)
_STANDING: Final = ("list", "symbol", "since", "until", "name")
"""The columns of `member` that need no past day."""
_FILED_PRECISION: Final = 28
_FILED_DECIMALS: Final = 8
_AS_TRADED: Final = (
    "filed_usd_per_share is as traded on filed_on. From one report to the next it gives how the"
    " price moved only where no split lies between, and never the dividends. `total_return` in"
    " `price` takes both in, for the companies that `price` holds."
)


def _literal_day(value: str) -> date | None:
    """Return a date only where SQL named it exactly as a valid ISO day."""
    literal = _DATE_VALUE.fullmatch(value)
    if literal is not None:
        try:
            return date.fromisoformat(literal[1])
        except ValueError:
            return None
    return None


def filings_asked(statement: str) -> bool:
    """Whether a statement asks for a past day of the list a fund's filings are held for, so that
    they are laid before it is read; False of one that will be refused."""
    import duckdb  # lazy: a question's own parse

    with storage.memory() as con:
        try:
            tree = _tree(con, statement)
            asked = _member_asked(tree, _on_the_surface(tree))
        except (duckdb.Error, DataError):
            return False
    return asked is not None and (asked.index == FILED or (asked.standing and not asked.index))


def _member_asked(tree: dict[str, Any], named: Iterable[str]) -> MemberAsked | None:
    if "member" not in named:
        return None
    held = {name: of["columns"] for name, of in VIEWS.items()}
    return member_asked([node for node, _ in _scoped(tree, frozenset())], named, held)


@contextmanager
def _member_scope(
    con: Any, asked: MemberAsked | None, waits: str | None = None
) -> Iterator[list[str] | None]:
    """Lay the rows of the days asked over the `member` view for this statement alone, and give
    what is said of them; None where the statement reads the store's own roster beside others."""
    if asked is None:
        yield None
        return
    if asked.standing:
        notes, laid = _what_stands(con, asked)
        notes = [*([waits] if waits else ()), *notes]
    elif asked.index == FILED and asked.left_since is None:
        rows, notes = past_members.filed_members(con, asked)
        notes = [*notes, *([_AS_TRADED] if rows and asked.by_share else ())]
        laid = _pyarrow().Table.from_pylist(rows, schema=_member_schema())
    else:
        notes, laid = _roster_of(con, asked)
    if laid is None:
        yield notes
        return
    con.register("member", laid)
    try:
        yield notes
    finally:
        con.unregister("member")


def _pyarrow() -> Any:
    import pyarrow as pa  # lazy: the reading process holds the data extra

    return pa


def _member_schema() -> Any:
    """Every registered column of `member`, those a past day's list has among them."""
    pa = _pyarrow()
    days = dict.fromkeys(("since", "until", "day", "filed_on", "public_on"), pa.date32())
    numbers = dict.fromkeys(
        ("filed_shares", "filed_value_usd", "filed_usd_per_share"),
        pa.decimal128(_FILED_PRECISION, _FILED_DECIMALS),
    )
    kinds = days | numbers
    columns = SURFACE["market"]["member"]["columns"]
    return pa.schema([(one, kinds.get(one, pa.string())) for one in columns])


def _what_stands(con: Any, asked: MemberAsked) -> tuple[list[str], Any]:
    """What the view holds for whoever looks at it: the lists this store has watched and, where the
    filed one is not among them, each stay in the fund's reports; and what stands by the day."""
    pa = _pyarrow()
    days, stays, renamed = past_members.filed_stays(con)
    here, since, own = _has_market(con), None, False
    if here:
        (since, own) = storage.first(
            con.execute("SELECT min(since), bool_or(list = ?) FROM member", [FILED])
        )
    if not here and not days:
        raise DataError(NO_MARKET, code="experience.no_market")
    schema = pa.schema([one for one in _member_schema() if one.name in _STANDING])
    rows = pa.Table.from_pylist([] if own else stays, schema=schema)
    if here:
        watched = con.sql(
            "SELECT m.list, m.symbol, m.since, m.until, c.name FROM member m"
            " LEFT JOIN company c ON c.symbol = m.symbol"
        ).to_arrow_table()
        rows = pa.concat_tables([watched.cast(schema), rows])
    notes = [f"The first observed list here is from {since}."] if since is not None else []
    if not days or asked.index not in {"", FILED}:
        return notes or ["This store holds no observed roster."], rows
    stands = (
        f"The Nasdaq-100 of past days stands here by {len(days)} reports of a fund, from {days[0]}"
        f" to {days[-1]}."
    )
    if own:
        named = "Name the day, or several with day IN, best each a quarter's end."
        return [*notes, f"{stands} {named}", MEMBERS_WERE_PUBLIC], rows
    return [
        *notes,
        f"{stands} Its rows are stays: since is the first report that has the company, until the"
        f" first that has it no more. `{line_of(FILED, days)}` writes the list on each of these"
        " days to a file.",
        MEMBERS_WERE_PUBLIC,
        *renamed,
    ], rows


def _roster_of(con: Any, asked: MemberAsked) -> tuple[list[str], Any]:
    """A list a store has watched, on days since its first one, or who left it since a day."""
    index, wanted = asked.index, asked.days or (asked.left_since or date.min,)
    since = None
    if _has_market(con):
        (since,) = storage.first(
            con.execute("SELECT min(since) FROM member WHERE list = ?", [index])
        )
    name = "S&P 500" if index == "SP500" else index
    if since is None or wanted[0] < since:
        known = (
            f"This store first observed its roster on {since}."
            if since is not None
            else "This store holds no roster for it."
        )
        days = past_members.filed_stays(con)[0] if index == FILED else []
        way = f" A fund's reports tell it: `{changes_line(wanted[0], days[-1])}`" if days else ""
        raise past_members.not_held(f"{name} history from {wanted[0]} is not held. {known}{way}")
    notes = [f"{name} is held from {since}; this answer uses observations in this store."]
    if asked.left_since is not None:
        return notes, None
    if asked.span is not None or asked.basis != "observed":
        raise past_members.not_held(
            f"{name} is held from {since}; read its list on days, or who left since a day."
        )
    schema = _member_schema()
    held = {one: f"m.{one}" for one in ("list", "symbol", "since", "until")}
    held |= {"name": "c.name", "day": "asked.day", "basis": "'observed'"}
    chosen = ", ".join(f"{held.get(one, 'NULL')} AS {one}" for one in schema.names)
    laid = con.sql(
        f"SELECT {chosen} FROM member m LEFT JOIN company c ON c.symbol = m.symbol,"
        " (SELECT unnest(?::DATE[]) AS day) asked"
        " WHERE m.list = ? AND m.since <= asked.day AND (m.until IS NULL OR m.until > asked.day)",
        params=[[*asked.days], index],
    ).to_arrow_table()
    return notes, laid.cast(schema)


def price_days(statement: str | None) -> tuple[date, date] | None:
    """The inclusive price or factor date bounds a query can reach, if any.

    Other or unrecognized SQL can reach any date. Only an unambiguous predicate or a
    known unrelated relation can narrow the bounds.
    """
    first, last = date.min, date.max
    matched = _SELECT.fullmatch(statement or "")
    if matched is None:
        return first, last
    view = matched[1].lower()
    if view in _WITHOUT_SEALED_VALUES:
        return None
    where = matched[2]
    day_column = _SEALED_VALUE_DAYS.get(view)
    if where is None or day_column is None:
        return first, last
    for predicate in _PREDICATE.finditer(where):
        column, op, value, low, high = predicate.groups()
        if column.lower() not in {day_column, f"{view}.{day_column}"}:
            continue
        if op is None:
            lower, upper = _literal_day(low), _literal_day(high)
            if lower is not None:
                first = max(first, lower)
            if upper is not None:
                last = min(last, upper)
            continue
        day = _literal_day(value)
        if day is None:
            continue
        if (op == "<" and day == date.min) or (op == ">" and day == date.max):
            return None
        if op in {"<", "<=", "="}:
            last = min(last, day - timedelta(days=1) if op == "<" else day)
        if op in {">", ">=", "="}:
            first = max(first, day + timedelta(days=1) if op == ">" else day)
    return (first, last) if first <= last else None


def could_read_days(statement: str | None, first: date, last: date) -> bool:
    """Whether SQL could have returned values for these days."""
    bounds = price_days(statement)
    return bounds is not None and bounds[0] <= last and first <= bounds[1]


def lock(session: Any, root: Path, taken: Path | None = None) -> Any:
    """Make the tables of the person's own sources in `session`, empty until a statement names one
    (`bring`), turn its file and network reads off and lock its configuration, once `root`'s log
    and catalog are attached; returns it. The catalog's own rows lie in files under `root`'s data
    folder, so that folder stays open to the engine, and the two `take` writes to: `taken` and the
    store's own staging, for a table an agent's blocks begin from. No statement names a file in
    any, since a function that reads one is off the surface."""
    folders = (root / "data", root / "staging", *(() if taken is None else (taken,)))
    allowed = ", ".join(f"'{sql_path(folder)}/'" for folder in folders)
    session.execute(f"SET allowed_directories = [{allowed}]").complete()
    session.execute(";\n".join((*source_tables.made(), *_LOCKED))).complete()
    return session


def bring(con: Any, root: Path, kept: Iterable[tuple[str, str, str]] | None) -> None:
    """Have the tables of the person's own sources hold `kept`, their files now
    (`source_tables.fill`); None leaves them as they are, for a statement that names none."""
    if kept is None:
        return
    files = [source_tables.KeptRows(*one) for one in kept]
    source_tables.fill(con, root, files, _BROUGHT.get(id(con), []))
    _BROUGHT.clear()  # this process has one session at a time
    _BROUGHT[id(con)] = files


def answer(
    con: Any,
    *,
    statement: str,
    root: Path,
    rows: int = ROWS,
    waits: str | None = None,
    count_all: bool = False,
    file: Path | None = None,
    preview: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    """The columns, their `types` as DuckDB names them and the first `rows` rows of one SELECT on
    the locked session `con`, and whether more were cut. Refused by name as `_admitted` refuses
    it; `experience.sql_refused` when DuckDB refuses or fails it; `experience.sql_names_a_path`
    when its answer holds a path of this machine."""
    import duckdb  # lazy: the reading process holds the data extra

    named, tree, membership = _admitted(con, statement)
    try:
        with _member_scope(con, membership, waits) as member_notes:
            if count_all:
                return _capped(
                    con, statement, root, named, tree, rows, file, waits, preview, member_notes
                )
            result = con.execute(statement)
            columns = [column[0] for column in result.description]
            types = [str(column[1]) for column in result.description]
            found = _preview(result, rows)
            notes = _statement_notes(con, columns, named, tree, waits, member_notes)
    except duckdb.Error as error:
        raise _refused(error, "experience.sql_refused", statement, named) from None
    return _preview_answer(root, columns, types, found[:rows], len(found) > rows, notes)


def _statement_notes(
    con: Any,
    columns: list[str],
    named: tuple[str, ...],
    tree: dict[str, Any],
    waits: str | None,
    member_notes: list[str] | None = None,
) -> list[str]:
    if member_notes is not None:
        return member_notes
    return [
        *([ONE_DAYS] if _gives_a_days_return(columns, tree, named) else ()),
        *_notes(con, tree, named, waits),
        *_not_here(con, tree, named),
    ]


def _preview_answer(
    root: Path,
    columns: list[str],
    types: list[str],
    found: Iterable[Iterable[Any]],
    truncated: bool,
    notes: list[str],
) -> dict[str, Any]:
    table = [[_plain(value) for value in row] for row in found]
    if _names_a_path([columns, table], _needles(root)):
        raise DataError(
            "the answer holds a path of this machine, which is never given",
            code="experience.sql_names_a_path",
        )
    return {
        "columns": columns,
        "types": types,
        "rows": table,
        "truncated": truncated,
        "notes": notes,
    }


def _gives_a_days_return(
    columns: Iterable[str], tree: dict[str, Any], named: Iterable[str]
) -> bool:
    """Whether the query uses the price view's own daily return."""
    if "price" not in named:
        return False
    read = _columns_read(tree)
    return (read is not None and "total_return" in map(str.lower, read)) or (
        "total_return" in map(str.lower, columns) and "total_return" in _lines(tree, named)
    )


def _preview(result: Any, shown: int) -> list[tuple[Any, ...]]:
    """Convert only the bounded rows that will be shown as JSON."""
    return result.fetchmany(shown + 1)


def _capped(
    con: Any,
    statement: str,
    root: Path,
    named: tuple[str, ...],
    tree: dict[str, Any],
    shown: int,
    file: Path | None,
    waits: str | None,
    preview: Callable[[dict[str, Any]], None] | None,
    member_notes: list[str] | None = None,
) -> dict[str, Any]:
    """Read a single ordered stream, preserving its preview before counting or writing the tail."""
    import pyarrow as pa  # lazy: the reading process holds the data extra

    query = con.sql(statement)
    columns, kinds = query.columns, query.types
    types = list(map(str, kinds))
    notes = _statement_notes(con, columns, named, tree, waits, member_notes)
    found: dict[str, Any] | None = None
    try:
        with query.to_arrow_reader(shown + 1) as batches:
            # A batch holds as many rows as were ready, often fewer than were asked for.
            read, rows = [], 0
            while rows <= shown and (batch := next(batches, None)) is not None:
                read.append(batch)
                rows += batch.num_rows
            head = pa.Table.from_batches(read, batches.schema).slice(0, shown)
            truncated = rows > shown
            values = _batch_cells(head, kinds)
            found = _preview_answer(root, columns, types, values, truncated, notes)
            if not truncated:
                return found
            found["shown_rows"] = shown
            if preview is not None:
                preview(found)
            history = bool(SURFACE["history"].keys() & set(named))
            return found | _count_and_write(chain(read, batches), file, history, types)
    except (OSError, pa.ArrowException) as error:
        if found is None:
            raise _refused(error, "experience.sql_refused", statement, named) from None
        return found | {"file_issue": {"code": "experience.sql_refused"}}


def _batch_cells(batch: Any, kinds: Sequence[Any]) -> Iterator[Iterable[Any]]:
    """Yield only the cells that the bounded JSON answer reads."""
    columns = batch.rename_columns(_export_columns(batch.schema.names)).to_pydict()
    for row in zip(*columns.values(), strict=True):
        yield (_native_value(cell, kind) for cell, kind in zip(row, kinds, strict=True))


def _native_value(value: Any, kind: Any) -> Any:
    if value is None:
        return value
    match kind.id:
        case "hugeint" | "uhugeint":
            return int(value)
        case "interval":
            return timedelta(
                days=_INTERVAL_MONTH_DAYS * value.months + value.days,
                microseconds=value.nanoseconds / _NANOSECONDS_PER_MICROSECOND,
            )
        case "array" | "list":
            return [_native_value(item, kind.children[0][1]) for item in value]
        case "struct":
            return {name: _native_value(value[name], field) for name, field in kind.children}
        case "map":
            (_, key), (_, item) = kind.children
            return {_native_value(left, key): _native_value(right, item) for left, right in value}
    return value


def _count_and_write(
    batches: Iterable[Any], file: Path | None, history: bool, types: list[str]
) -> dict[str, Any]:
    """Count every readable row and stage only batches that fit the file's row ceiling."""
    import pyarrow as pa  # lazy: the reading process holds the data extra
    import pyarrow.parquet as pq  # lazy: this reader alone stages the whole answer

    total = 0
    handles, writer = ExitStack(), None
    created = None
    counted = False
    issue: dict[str, Any] = {"code": "data_take.history_view"} if history else {}
    columns: list[str] = []
    try:
        for batch in batches:
            total += batch.num_rows
            if total > TAKEN_ROWS:
                issue = {"code": "data_take.too_many_rows", "row_limit": TAKEN_ROWS}
            if file is None or issue:
                continue
            try:
                if writer is None:
                    columns = _export_columns(batch.schema.names)
                    schema = batch.rename_columns(columns).schema.with_metadata(
                        {b"types": json.dumps(types).encode()}
                    )
                    sink = handles.enter_context(file.open("xb"))
                    created = file
                    writer = handles.enter_context(
                        pq.ParquetWriter(sink, schema, compression="zstd")
                    )
                writer.write_batch(batch.rename_columns(columns))
            except (OSError, pa.ArrowException):
                issue = {"code": "data_take.not_written"}
        counted = True
    finally:
        try:
            handles.close()
        except (OSError, pa.ArrowException):
            if not issue:
                issue = {"code": "data_take.not_written"}
        if created is not None and (issue or not counted):
            created.unlink(missing_ok=True)
    details: dict[str, Any] = {"total_rows": total}
    if issue:
        details["file_issue"] = issue
    elif writer is not None:
        details["whole_table"] = {"rows": total, "columns": columns}
    return details


def _export_columns(requested: Sequence[str]) -> list[str]:
    """Give every Parquet field a distinct name, as a taken SQL table has."""
    used: set[str] = set()
    columns = []
    for name in requested:
        suffix = 1
        chosen = name
        while chosen.casefold() in used:
            chosen = f"{name}_{suffix}"
            suffix += 1
        columns.append(chosen)
        used.add(chosen.casefold())
    return columns


def take(
    con: Any,
    *,
    statement: str,
    file: Path,
    parquet: bool,
    waits: str | None = None,
    requested: str | None = None,
) -> dict[str, Any]:
    """Write the whole table of one SELECT over the market's views to `file`, a new one in the
    folder the session may write to, and say what it holds: its rows, each column with the
    register's line, the first and last day of its first column of days, and the notes to
    read it with. The optional registered symbol selection and the export share one snapshot.
    No price row leaves this process.

    Raises:
        DataError: As `_admitted` and `answer` refuse a statement; `data_take.history_view` when it
            names a view of the history, `data_take.empty` when the table holds no row,
            `data_take.too_many_rows` past `TAKEN_ROWS`, and `data_take.not_written` when the disk
            does not take the file. What was written of it is the caller's to remove.
    """
    told, _ = take_with_tree(
        con,
        statement=statement,
        file=file,
        parquet=parquet,
        waits=waits,
        requested=requested,
        exact=parquet,
    )
    return told


def take_with_tree(
    con: Any,
    *,
    statement: str,
    file: Path,
    parquet: bool,
    waits: str | None,
    requested: str | None = None,
    exact: bool = False,
    past_lists: bool = True,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """What `take` says of the file it wrote, and the statement's parse tree. An `exact` Parquet
    file holds a sum of whole numbers as the decimal it is, and each column's type by its name."""
    import duckdb  # lazy: the reading process holds the data extra

    named, tree, membership = _admitted(con, statement)
    if kept := [view for view in named if view in SURFACE["history"]]:
        raise DataError(
            f"`{kept[0]}` is a view of the history, which is asked and not taken: send this"
            " statement to `alphalattice data ask`",
            code="data_take.history_view",
        )
    if membership is not None and membership.standing and not past_lists:
        membership = None  # a table begins from what this store has watched
        if not _has_market(con):
            raise DataError(NO_MARKET, code="experience.no_market")
    if membership is not None and membership.left_since is None and not past_lists:
        days = membership.days or membership.span or ()
        line = line_of(membership.index, days, known=membership.basis == "known")
        raise DataError(
            f"a table begins from a past day's list by its file: `{line}` writes it",
            code="experience.sql_refused",
        )
    form, read = _FORMS[parquet]
    path = sql_path(file)
    try:
        with _member_scope(con, membership, waits) as member_notes, storage.transaction(con):
            con.execute(f"CREATE OR REPLACE TEMP VIEW taken AS {statement}").complete()
            table = con.sql("FROM taken")
            kinds = [*zip(table.columns, map(str, table.types), strict=True)]
            chosen = _whole(kinds) if exact else "FROM taken"
            if exact:
                named_types = json.dumps([kind for _, kind in kinds]).replace("'", "''")
                form += f", KV_METADATA {{types: '{named_types}'}}"
            (rows,) = storage.first(
                con.execute(f"COPY ({chosen} LIMIT {TAKEN_ROWS + 1}) TO '{path}' ({form})")
            )
            if rows > TAKEN_ROWS:
                raise DataError(
                    f"it has more than the {TAKEN_ROWS:,} rows one file may hold; name fewer"
                    " days or fewer names",
                    code="data_take.too_many_rows",
                )
            day = next((name for name, kind in kinds if kind == "DATE"), None)
            first = last = None
            shown: list[str] | None = None
            if rows and (day is not None or requested is not None):
                held = '"' + day.replace('"', '""') + '"' if day is not None else "NULL"
                symbols = "list(DISTINCT symbol)" if requested is not None else "NULL"
                first, last, shown = storage.first(
                    con.execute(
                        f"SELECT min({held})::VARCHAR, max({held})::VARCHAR, {symbols}"
                        f" FROM {read.format(path=path)}"
                    )
                )
            if member_notes is not None and not rows:
                raise DataError(
                    " ".join(["it would hold no row.", *member_notes]), code="data_take.empty"
                )
            missing = []
            if requested is not None:
                (wanted,) = storage.first(
                    con.execute(f"SELECT list(DISTINCT symbol) FROM ({requested})")
                )
                missing = sorted(set(wanted or ()) - set(shown or ()))
            lacks = _not_here(con, tree, named) if member_notes is None else []
            if missing:
                lacks.append(
                    f"No price stands here in these days for {len(missing)} of the companies"
                    f" asked, so the table lacks them: {', '.join(missing)}."
                )
            if not rows and not _has_market(con):
                raise DataError("it would hold no row", code="data_take.empty")
            if not rows:
                began, ended = storage.first(con.execute("SELECT min(day), max(day) FROM price"))
                detail = (
                    f"it would hold no row; the prices here run from {began} to {ended}, "
                    "on trading days"
                )
                said = "".join(f". {one[:-1]}" for one in lacks)
                raise DataError(detail + said, code="data_take.empty")
            notes = _notes(con, tree, named, waits) if member_notes is None else member_notes
            notes = [*notes, *lacks]
    except duckdb.IOException:
        free = shutil.disk_usage(file.parent).free if file.parent.is_dir() else 0
        raise DataError(
            f"the disk did not take the file, with {free / 1e6:,.0f} MB free where it goes; make"
            " room, or name fewer days or columns",
            code="data_take.not_written",
        ) from None
    except duckdb.Error as error:
        raise _refused(error, "experience.sql_refused", statement, named) from None
    lines = _lines(tree, named)
    told = {
        "rows": rows,
        "columns": {name: lines.get(name.lower()) for name, _ in kinds},
        "first_day": first,
        "last_day": last,
        "notes": notes,
    }
    return told, tree


def table(
    con: Any,
    *,
    statement: str,
    file: Path,
    at_most: int,
    waits: str | None = None,
    exact: bool = True,
) -> dict[str, Any]:
    """`take`'s table as Parquet for an agent's blocks to begin from, refused as `table.too_large`
    past `at_most` bytes. Told of it: each column with what `sql_known` says of it, 0 where it was
    known at its row's close and None where its form does not show it, what misleads in it, and the
    power of a later split it stands in; the newest day a price is held of; and, where a later
    split has a say in its rows through a floor on a price, the statement with that floor on the
    price as it was traded."""
    told, tree = take_with_tree(
        con,
        statement=statement,
        file=file,
        parquet=True,
        waits=waits,
        exact=exact,
        past_lists=False,
    )
    if (size := file.stat().st_size) > at_most:
        raise DataError(
            f"it takes {size / 1e6:,.0f} MB, more than the {at_most / 1e6:.0f} MB a table may:"
            f" {told['rows']:,} rows of {len(told['columns'])} columns; name fewer columns or fewer"
            " days",
            code="table.too_large",
        )
    scalars = con.sql(
        "SELECT DISTINCT function_name FROM duckdb_functions()"
        " WHERE function_type = 'scalar' AND stability = 'CONSISTENT'"
    ).to_arrow_table()
    one_row = frozenset(scalars.column(0).to_numpy(zero_copy_only=False))
    marked = sql_known.marks(tree, MARKS, one_row)
    traded = None if _rows_stand(marked) else sql_known.by_the_price_traded(statement, tree)
    if traded and not _rows_stand(sql_known.marks(_tree(con, traded), MARKS, one_row)):
        traded = None
    if len(marked) != len(told["columns"]):
        marked = [sql_known.UNSAID] * len(told["columns"])
    return {
        "rows": told["rows"],
        "columns": [
            {
                "name": name,
                "known": 0 if one.said else None,
                "hides": list(one.hides),
                "in_shares": None if one.power is None else float(one.power),
            }
            for name, one in zip(told["columns"], marked, strict=True)
        ],
        "through": storage.first(con.execute("SELECT max(day)::VARCHAR FROM price"))[0]
        if _has_market(con)
        else None,
        "notes": told["notes"],
        "by_the_price_traded": traded,
    }


def _rows_stand(marked: Sequence[sql_known.Mark]) -> bool:
    """Whether no later split has a say in which days and names a statement gives."""
    of = [one.power for one in marked if one.day or one.key == "symbol"]
    return bool(of) and all(one == 0 for one in of)


def _whole(kinds: Iterable[tuple[str, str]]) -> str:
    """The rows of `taken`, each column of 128-bit whole numbers as a decimal of 38 digits: to a
    Parquet file DuckDB writes one as a float. A number of more digits is refused by DuckDB."""
    wide = [
        f'"{quoted}"::{re.sub(r"U?HUGEINT", "DECIMAL(38,0)", kind)} AS "{quoted}"'
        for name, kind in kinds
        if re.fullmatch(r"U?HUGEINT(\[\d*\])*", kind)
        for quoted in [name.replace('"', '""')]
    ]
    return f"SELECT * REPLACE ({', '.join(wide)}) FROM taken" if wide else "FROM taken"


_FORMS: Final = {
    False: (
        "FORMAT csv, HEADER",
        "read_csv('{path}', header = true, all_varchar = true, delim = ',', quote = '\"',"
        " escape = '\"')",
    ),
    True: ("FORMAT parquet", "read_parquet('{path}')"),
}
"""How a taken table is written and its days read back, by whether it is Parquet. In CSV an
empty field is no value, a day is ISO and a number the shortest text that reads back equal."""


def _lines(tree: dict[str, Any], named: Iterable[str]) -> dict[str, str]:
    """The register's line of each column of the views `named`, in lower case, but for a name the
    statement gives to something of its own: that is no longer the view's."""
    own = set()
    for node, _ in _scoped(tree, frozenset()):
        alias = str(node.get("alias") or "").lower()
        if alias and [alias] != [str(part).lower() for part in node.get("column_names", [])[-1:]]:
            own.add(alias)
    lines: dict[str, str] = {}
    for view in named:
        for column, line in VIEWS[view]["columns"].items():
            if column not in own:
                lines.setdefault(column, line)
    return lines


def _admitted(
    con: Any, statement: str
) -> tuple[tuple[str, ...], dict[str, Any], MemberAsked | None]:
    """The views one SELECT names, its parse tree and what it asks of past lists, once it may be
    run. Refused by name:
    `experience.sql_invalid` unless it is one statement of at most `CHARACTERS` that DuckDB
    classifies SELECT; `experience.sql_unreadable` where its parser stops, with the place and the
    usual cause; `experience.sql_off_the_surface` when it reads past the views' surface
    (`_on_the_surface`); `experience.no_market` when it asks for prices and none stand here; and
    `experience.sql_refused` for a form a past day's list cannot be read from (`member_asked`)."""
    import duckdb  # lazy: the reading process holds the data extra

    if not isinstance(statement, str) or not 0 < len(statement.strip()) <= CHARACTERS:
        raise DataError(
            f"a statement is 1 to {CHARACTERS} characters", code="experience.sql_invalid"
        )
    try:
        parsed = con.extract_statements(statement)
    except duckdb.Error as error:
        raise _unread(con, statement, error) from None
    if len(parsed) != 1 or parsed[0].type is not duckdb.StatementType.SELECT:
        kinds = ", ".join(each.type.name for each in parsed) or "none"
        change = (
            "nothing is written here, and only a SELECT reads"
            if len(parsed) == 1
            else "send each by itself: "
            + " and then ".join(f"`{one.query.strip().rstrip(';')}`" for one in parsed)
        )
        raise DataError(f"this is {kinds}; {change}", code="experience.sql_invalid")
    tree = _tree(con, statement)
    named = _on_the_surface(tree)
    membership = _member_asked(tree, named)
    if (
        membership is None
        and not SURFACE["market"].keys().isdisjoint(named)
        and not _has_market(con)
    ):
        raise DataError(NO_MARKET, code="experience.no_market")
    factor_view.needed(named)
    return named, tree, membership


def as_meant(statement: str) -> tuple[str, list[str]]:
    """A statement with every view it names under another spelling written by its own name, and
    what that view holds, said of each: a guess is taken where it can mean one thing alone.
    Asked only of one that the reader refused for a name it does not hold. Nothing is said of a
    name that was left as it stands, so what comes back with a word is a changed statement."""
    import duckdb  # lazy: a guessed name's own parse

    with storage.memory() as con:
        try:
            tree = _tree(con, statement)
        except duckdb.Error:
            return statement, []
    places = [
        (int(place), node["table_name"], view, bool(node.get("alias")))
        for node, ctes in _scoped(tree, frozenset())
        if node["type"] == "BASE_TABLE" and not node.get("schema_name")
        if (name := node.get("table_name", "").lower()) not in {*VIEWS, *ctes, FACTOR}
        and (view := sql_slips.spelled(name, SURFACE["market"])) is not None
        and view not in ctes  # there its own name is the statement's table
        and (place := node.get("query_location")) is not None
    ]
    places = [one for one in places if sql_slips.respelled(statement, [one]) != statement]
    meant = {name.lower(): view for _, name, view, _ in places}
    return sql_slips.respelled(statement, places), [
        f"`{name}` was read as `{view}`. {VIEWS[view]['line']}" for name, view in meant.items()
    ]


def columns_listed(statement: str) -> dict[str, Any] | None:
    """What a statement is told that asks which views or columns there are, as a question's answer:
    the columns of each view it names, else every view with its columns. None for any other."""
    if (asked := sql_slips.lists_columns(statement)) is None:
        return None
    named = [_view_called(name.lower()) for name in asked]
    if None in named:
        return None
    if named:
        columns = ["view", "column", "what_it_holds"]
        rows = [
            [view, column, line]
            for view in dict.fromkeys(filter(None, named))
            for column, line in VIEWS[view]["columns"].items()
        ]
    else:
        columns = ["view", "one_row", "columns"]
        rows = [
            [view, of["line"], ", ".join(of["columns"])]
            for part in ("market", "sources")
            for view, of in SURFACE[part].items()
        ]
    told = "`alphalattice data show` gives this with each view's days and example questions."
    types = ["VARCHAR"] * len(columns)
    return {"columns": columns, "types": types, "rows": rows, "truncated": False, "notes": [told]}


def _view_called(name: str) -> str | None:
    """The view a name is, or is another name or spelling of."""
    called = {other: view for view in VIEWS for other in (view, *VIEWS[view].get("also", ()))}
    return called.get(name) or sql_slips.spelled(name, VIEWS)


def _tree(con: Any, statement: str) -> dict[str, Any]:
    """A SELECT's parse tree as DuckDB gives it."""
    (tree,) = storage.first(con.execute("SELECT json_serialize_sql(?)", [statement]))
    parsed: dict[str, Any] = json.loads(tree)
    return parsed


def _unread(con: Any, statement: str, error: Exception) -> DataError:
    """The refusal of a statement DuckDB's parser stopped in, from the position it gives."""
    position = _tree(con, statement).get("position")
    if position is None:
        return _refused(error, "experience.sql_unreadable", statement, ())
    keywords = con.sql("SELECT keyword_name FROM duckdb_keywords()").to_arrow_table()
    columns = {column for view in VIEWS.values() for column in view["columns"]}
    words = set(keywords.column(0).to_numpy(zero_copy_only=False))
    said = sql_slips.unread(statement, int(position), columns, words)
    return DataError(said, code="experience.sql_unreadable")


def _set_apart(con: Any, tree: dict[str, Any], named: Iterable[str]) -> list[str]:
    """What prices of the person's own sources must be read with: that they are adjusted in two
    ways or stand in two currencies, or that one source's adjusted prices come from readings that
    differ, among the sources and symbols the statement asks for by name, or all."""
    if "source_price" not in named:
        return []
    readings = _narrowed(tree)
    where = " OR ".join(
        "(" + " AND ".join(f"(len(?) = 0 OR {one} IN (SELECT unnest(?)))" for one in _NARROWS) + ")"
        for _ in readings
    )
    read = con.sql(
        "SELECT source, prices_are AS way, currency AS money,"
        " bool_or(corrected AND prices_are <> 'raw') AS moved"
        f" FROM source_price WHERE prices_are IS NOT NULL AND ({where}) GROUP BY ALL ORDER BY ALL",
        params=[
            said for one in readings for column in _NARROWS for said in (one[column], one[column])
        ],
    ).to_arrow_table()
    names = read["source"].to_numpy(zero_copy_only=False).tolist()
    told = []
    for column, what in (
        ("way", "are adjusted differently, and a level or a return of one is not the other's"),
        ("money", "stand in different currencies"),
    ):
        ways: dict[str, list[str]] = {}
        for way, name in zip(read[column].to_numpy(zero_copy_only=False), names, strict=True):
            ways.setdefault(str(way), []).append(name)
        if len(ways) > 1:
            each = "; ".join(f"{way}: {', '.join(dict.fromkeys(of))}" for way, of in ways.items())
            told.append(f"These prices {what}: {each}.")
    if moved := [one for one, did in zip(names, read["moved"].to_numpy(), strict=True) if did]:
        told.append(
            f"{', '.join(dict.fromkeys(moved))} changed adjusted prices, a split or a dividend it"
            " had given before, so its"
            " days read at different times may not join: run it once for the whole span."
        )
    return told


_NARROWS: Final = ("source", "symbol")


def _narrowed(tree: dict[str, Any]) -> list[dict[str, list[str]]]:
    """The sources and symbols each reading of `source_price` in a statement is held to: what every
    row it takes must equal, by that reading's own WHERE. One reading that is held to nothing, or
    whose rows stand beside another table's, is held to nothing here either."""
    found, readings = [], 0
    for node, _ in _scoped(tree, frozenset()):
        readings += node["type"] == "BASE_TABLE" and node["table_name"].lower() == "source_price"
        read = node.get("from_table") if node["type"] == "SELECT_NODE" else None
        if not read or read["type"] != "BASE_TABLE" or read["table_name"].lower() != "source_price":
            continue
        name = (read["alias"] or "source_price").lower()
        must, held = [node["where_clause"]], []
        while must:
            one = must.pop()
            if one and one["type"] == "CONJUNCTION_AND":
                must += one["children"]
            elif one:
                held.append(one)
        found.append(
            {
                column: next(filter(None, (_equals(m, column, name) for m in held)), [])
                for column in _NARROWS
            }
        )
    everything: dict[str, list[str]] = {column: [] for column in _NARROWS}
    return found if len(found) == readings else [everything]


def _equals(node: Mapping[str, Any], column: str, relation: str) -> list[str]:
    """The texts one of which a relation's column must be for this condition to hold: `column =`
    a text or `column IN` texts alone; empty for any other condition."""
    if node["type"] == "COMPARE_EQUAL":
        sides = sorted((node["left"], node["right"]), key=lambda one: one["type"] != "COLUMN_REF")
    else:
        sides = node["children"] if node["type"] == "COMPARE_IN" else [{}]
    its = [one.lower() for one in sides[0].get("column_names", ())]
    texts = [one.get("literal") or {} for one in sides[1:]]
    if its not in ([column], [relation, column]) or any(
        one.get("kind") != "STRING" for one in texts
    ):
        return []
    return [one["text"] for one in texts]


def _notes(con: Any, tree: dict[str, Any], named: Iterable[str], waits: str | None) -> list[str]:
    """What an answer over `named` must say of itself: that a list is today's, that a newer name or
    list `waits` to be recorded, how many rows a day before their correction misses, and what sets
    two sources' prices apart."""
    waiting = _set_apart(con, tree, named)
    if "price" in named and (
        (columns := _columns_read(tree)) is None or "close_as_traded" in columns
    ):
        asked = list(
            dict.fromkeys(
                value for node, _ in _scoped(tree, frozenset()) for value in _compared(node)
            )
        )
        (disputes,) = storage.first(
            con.execute(
                "SELECT list(row(symbol, effective_date, ratio)"
                " ORDER BY symbol, effective_date, ratio)"
                " FROM (SELECT DISTINCT d.symbol, d.effective_date, d.ratio"
                " FROM market_trade_close_dispute d"
                " JOIN market_piece p ON p.listing_id = d.listing_id AND p.source = d.provider_id"
                " WHERE len(?) = 0 OR p.symbol IN (SELECT unnest(?)))",
                [asked, asked],
            )
        )
        waiting += [
            f"{symbol}: close_as_traded is unavailable before {day}. The reported {ratio:g} split"
            " conflicts with prices in the fund's filings."
            for symbol, day, ratio in disputes or ()
        ]
    waiting += [waits] if waits and not SURFACE["market"].keys().isdisjoint(named) else []
    declared = {view.name: name for name, view in declared_views().items() if view.name in named}
    if declared:
        corrected = " UNION ALL ".join(
            f"SELECT '{view}' AS name, count(*) AS n FROM {table}_known"
            " WHERE corrected AND visible_to IS NULL"
            for view, table in declared.items()
        )
        told = con.execute(f"SELECT list(name), list(n) FROM ({corrected}) WHERE n > 0")
        waiting += [
            f"{n:,} rows of `{view}` were corrected after they were public. Each is known here from"
            " the day this copy read its correction, so an earlier day misses it."
            for view, n in zip(*(one or [] for one in storage.first(told)), strict=True)
        ]
    if "member" not in named:
        return waiting
    (since,) = storage.first(con.execute("SELECT min(since) FROM member"))
    return [
        *waiting,
        "This store holds no observed roster."
        if since is None
        else f"The first observed list here is from {since}.",
    ]


def _not_here(con: Any, tree: dict[str, Any], named: Iterable[str]) -> list[str]:
    """Which symbols a statement over the market compares with that another company bore before,
    and which no company here has, with the command that brings them: a statement reads what stands
    here and fetches nothing."""
    if SURFACE["market"].keys().isdisjoint(named):
        return []
    factors = factor_view.notes(con, _columns_read(tree), named)
    asked = dict.fromkeys(
        value for node, _ in _scoped(tree, frozenset()) for value in _compared(node)
    )
    if not asked:
        return factors
    held, said = past_members.bore_before(con, asked, prices="price" in named)
    said = [*factors, *said]
    if not (left := [one for one in asked if one not in held]):
        return said
    if filed := past_members.filed_days(con, left):
        days = sorted({day for one in filed.values() for day in one})
        said.append(
            f"{', '.join(filed)} stood in the Nasdaq-100 reports of a fund:"
            f" `{worth_line(filed, days)}` tells what a share was worth on each of those days."
        )
    none = f"No company here has the symbol {', '.join(left)}, so this answer holds nothing of it"
    if not all(re.fullmatch(r"[\w.-]+", one) for one in left):
        return [*said, f"{none}."]  # a word no exchange writes is no company to fetch
    fetch = f"`alphalattice data fetch {' '.join(left)}` brings its prices, then ask again."
    return [*said, f"{none}: {fetch}"]


def _columns_read(tree: dict[str, Any]) -> set[str] | None:
    """The columns a statement names anywhere; None where it takes every one of a view."""
    read = set()
    for node, _ in _scoped(tree, frozenset()):
        if node.get("class") == "STAR":
            return None
        if node.get("class") == "COLUMN_REF":
            read.add(str(node["column_names"][-1]))
    return read


def symbols_named(statement: str) -> tuple[str, ...]:
    """The symbols one SELECT over the market compares with, from its words alone; none of one
    that names no symbol there or that will be refused."""
    return words_named(statement, "symbol")


def words_named(statement: str, column: str) -> tuple[str, ...]:
    """The texts one SELECT over the market compares a column with, from its words alone: by `=`
    or `IN`, and of any column but `symbol` by `LIKE` too, its marks kept."""
    import duckdb  # lazy: a question's own parse

    with storage.memory() as con:
        try:
            tree = _tree(con, statement)
            named = _on_the_surface(tree)
            _member_asked(tree, named)
        except (duckdb.Error, DataError):
            return ()
    if SURFACE["market"].keys().isdisjoint(named):
        return ()
    if column == "symbol" and set(named) == {"member"}:
        return ()  # who is in a list is told by the list, and no price is brought for it
    return tuple(
        dict.fromkeys(
            value for node, _ in _scoped(tree, frozenset()) for value in _compared(node, column)
        )
    )


_WHEN_IT_STOOD: Final = frozenset({"public_at", "known_day", "until"})
"""The columns that say from when to when a reported value was the latest word."""


def may_ask_of_a_past_day(statement: str) -> bool:
    """Whether a SELECT over what companies reported may ask what some past day knew, so that a
    later value told beside it would be hindsight. It does wherever it uses a column that says
    when a value stood, by whatever words. The one exception is `until IS NULL` as a condition
    that the whole statement requires: that asks for today's values."""
    import duckdb  # lazy: a question's own parse

    with storage.memory() as con:
        try:
            (asked,) = _tree(con, statement)["statements"]
        except (duckdb.Error, KeyError, ValueError):
            return True
    where = asked["node"].get("where_clause") or {}
    required = where["children"] if where.get("type") == "CONJUNCTION_AND" else [where]
    today = sum(
        one.get("type") == "OPERATOR_IS_NULL"
        and one["children"][0].get("column_names", [""])[-1].lower() == "until"
        for one in required
    )
    return _renames(asked) or sum(one.lower() in _WHEN_IT_STOOD for one in _texts(asked)) != today


def _renames(value: Any) -> bool:
    """Whether a parse tree gives columns names of its own or picks them by a pattern."""
    if isinstance(value, list):
        return any(map(_renames, value))
    if not isinstance(value, dict):
        return False
    own = value.get("column_name_alias") or (value.get("type") == "STAR" and value.get("columns"))
    return bool(own) or any(map(_renames, value.values()))


def _texts(value: Any) -> Iterator[str]:
    """Every text a parse tree holds."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, list | dict):
        for one in value.values() if isinstance(value, dict) else value:
            yield from _texts(one)


def _compared(node: Mapping[str, Any], column: str = "symbol") -> Iterator[str]:
    """The texts a node of the parse tree compares a column with, by `=` or `IN`, and of any but
    `symbol` by `LIKE`, also through `lower(...)`."""
    if node["type"] == "COMPARE_EQUAL":
        sides = [node.get("left"), node.get("right")]
    elif node["type"] == "COMPARE_IN":
        sides = list(node.get("children") or ())
    elif column != "symbol" and node.get("function_name") in {"~~", "~~*"}:
        sides = _given_to(node)
        sides = [*sides, *(inner for one in sides for inner in _given_to(one))]
    else:
        return
    columns = [one.get("column_names", [""])[-1].lower() for one in sides if one]
    if column not in columns:
        return
    for one in sides:
        literal = (one or {}).get("literal") or {}
        if literal.get("kind") == "STRING":
            yield literal["text"]


def _given_to(node: Mapping[str, Any]) -> list[dict[str, Any]]:
    """What a function of the parse tree is given."""
    return [one["expression"] for one in node.get("arguments") or ()]


def _has_market(con: Any) -> bool:
    """Whether the market's views stand: they need the catalog, which the first prices create."""
    views_named = "SELECT count(*) FROM duckdb_views() WHERE view_name = 'price'"
    return bool(storage.first(con.execute(views_named))[0])


def described(con: Any, *, waits: str | None = None) -> dict[str, Any]:
    """The register as it stands on this data: each market view with its line, its columns' lines,
    its questions, how many rows it holds and the first and last day they are of; each view of the
    history with its line and the names of its columns."""
    here = SURFACE["sources"] | (SURFACE["market"] if _has_market(con) else {})
    if FACTOR in here and not here[FACTOR]["parts"]:
        here = {name: view for name, view in here.items() if name != FACTOR}
    # One script whose statements the engine works one after another: every view in one statement
    # passes the session's memory.
    first, *others = (
        f"SELECT '{name}' AS name, count(*) AS held, min({view['days'][0]})::VARCHAR AS first_day,"
        f" max({view['days'][1]})::VARCHAR AS last_day FROM {name}"
        for name, view in here.items()
    )
    counted = [f"CREATE OR REPLACE TEMP TABLE view_span AS {first}"]
    counted += [f"INSERT INTO view_span {one}" for one in others]
    with storage.transaction(con):
        con.execute(";\n".join(counted)).complete()
        read = con.sql("FROM view_span").to_arrow_table()
    names, *held = (column.to_numpy(zero_copy_only=False) for column in read.columns)
    spans = dict.fromkeys(SURFACE["market"], (0, None, None))
    spans |= dict(zip(names, zip(*held, strict=True), strict=True))
    return {
        part: {
            name: {
                "line": view["line"],
                "columns": dict(view["columns"]),
                "rows": int(spans[name][0]),
                "first_day": spans[name][1],
                "last_day": spans[name][2],
                "asks": [{"question": asked, "statement": said} for asked, said in view["asks"]],
            }
            for name, view in SURFACE[part].items()
        }
        for part in ("market", "sources")
    } | {
        "history": {
            name: {"line": view["line"], "columns": ", ".join(view["columns"])}
            for name, view in SURFACE["history"].items()
        },
        "notes": [waits] if waits else [],
    }


def _on_the_surface(parsed: dict[str, Any]) -> tuple[str, ...]:
    """The registered views the SELECT names. Refused as `experience.sql_off_the_surface` unless
    every relation it names is one of them or its own CTE, every table function a row generator,
    and no function reads the engine's settings or catalog; read from DuckDB's parse tree."""
    if parsed.get("error"):
        raise DataError(
            "its form is not one this surface reads; write one plain SELECT",
            code="experience.sql_off_the_surface",
        )
    named: list[str] = []
    for node, ctes in _scoped(parsed, frozenset()):
        kind, name, off = node["type"], "", ""
        if kind == "BASE_TABLE":
            name = node.get("table_name", "")
            if node.get("catalog_name") or node.get("schema_name") or name.lower() not in ctes:
                if name.lower() in VIEWS and not node.get("catalog_name"):
                    named.append(name.lower())
                elif name.lower() == FACTOR:
                    raise factor_view.no_workspace()
                else:
                    off = _nearest_view(name)
        elif kind == "TABLE_FUNCTION":
            name = (node.get("function") or {}).get("function_name", "")
            if name not in _GENERATORS:
                off = _nearest_view(name)
        elif kind == "SHOW_REF":
            name = "SHOW, DESCRIBE or SUMMARIZE"
            off = "`alphalattice data show` lists every view and column"
        elif node.get("class") == "FUNCTION":
            name = node.get("function_name", "")
            if name.startswith(_ENGINE_READS):
                off = "no function reads the engine's settings or catalog"
        if off:
            raise DataError(
                f"{name} is off the surface: {off}", code="experience.sql_off_the_surface"
            )
    return tuple(dict.fromkeys(named))


def _nearest_view(name: str) -> str:
    """What to read in place of a relation the register does not hold."""
    asked = name.lower()
    called = {other: view for view in VIEWS for other in (view, *VIEWS[view].get("also", ()))}
    near = _view_called(asked) or next(
        (called[one] for one in get_close_matches(asked, called, n=1, cutoff=0.75)), None
    )
    if near is None:
        market = ", ".join(SURFACE["market"])
        return f"read {market}, or a view of the history; `alphalattice data show` lists them all"
    return f"read `{near}`, whose columns are {', '.join(VIEWS[near]['columns'])}"


def _scoped(value: Any, scope: frozenset[str]) -> Iterator[tuple[dict[str, Any], frozenset[str]]]:
    """Every node of a parse tree with the CTEs a relation in it may name, in lower case, as
    DuckDB resolves them: a query's own and those of the queries around it, an earlier one of the
    same WITH inside a later, and a recursive one inside its second half."""
    if isinstance(value, list):
        for item in value:
            yield from _scoped(item, scope)
        return
    if not isinstance(value, dict):
        return
    if isinstance(value.get("type"), str):
        yield value, scope
    for entry in (value.get("cte_map") or {}).get("map", []):
        yield from _scoped(entry["value"], scope)
        scope |= {entry["key"].lower()}
    again = {value["cte_name"].lower()} if value.get("type") == "RECURSIVE_CTE_NODE" else set()
    for key, item in value.items():
        if key != "cte_map":
            yield from _scoped(item, scope | again if key == "right" else scope)


def _refused(error: Exception, code: str, statement: str, named: Iterable[str]) -> DataError:
    """DuckDB's refusal in the register's words: its own may name anything the engine holds."""
    if type(error).__name__ == "PermissionException":
        return DataError("file and network reads are off for an agent's statement", code=code)
    found = _MISSING.search(str(error))
    name = next((one for one in found.groups() if one), "") if found else ""
    if not name or name.lower() not in statement.lower():
        name = ""
    if name and found and found[2]:
        return DataError(f"DuckDB has no function {name} for these arguments", code=code)
    if type(error).__name__ == "OutOfMemoryException":
        return DataError(
            "it needed more than the 1 GB a question's own rows may take; ask of fewer symbols or"
            " fewer days, or group the rows before joining them",
            code="experience.sql_too_large",
        )
    read = "; ".join(f"`{view}` has {', '.join(VIEWS[view]['columns'])}" for view in named)
    if date := sql_slips.bare_date(statement):
        return DataError(f"a date stands in quotes: write '{date}'", code=code)
    if f'"{name}"' in statement:
        return DataError(
            f"no column {name} stands in what it reads; a text stands in single quotes: '{name}'",
            code=code,
        )
    if "GROUP BY clause" in str(error):
        return DataError(
            "a column beside an aggregate must stand in GROUP BY too, or in an aggregate of its"
            " own such as last(close ORDER BY day)",
            code=code,
        )
    if name and (waiting := factor_view.waits(name, named)):
        return DataError(waiting, code=code)
    if name:
        columns = {column: view for view in named for column in VIEWS[view]["columns"]}
        called = SURFACE["columns_also"].get(name.lower())
        near = [called] if called in columns else get_close_matches(name.lower(), columns, n=1)
        said = f", the nearest is {near[0]}" if near else ""
        return DataError(f"no column {name} stands in what it reads{said}: {read}", code=code)
    return DataError(
        f"DuckDB refused it ({type(error).__name__}); its words are withheld"
        + (f". Its views: {read}" if read else ""),
        code=code,
    )


def _needles(root: Path) -> list[str]:
    """This machine's paths an answer must not hold, lower-cased with forward slashes: the data
    root, the home, the working and temporary folders and the interpreter's."""
    places = {
        root.resolve(),
        Path.home(),
        Path.cwd(),
        Path(tempfile.gettempdir()),
        Path(sys.prefix),
        Path(sys.base_prefix),
    }
    named = {place for place in places if place != Path(place.anchor)}  # a bare drive names none
    return sorted(str(place).replace(os.sep, "/").lower().rstrip("/") for place in named)


def _names_a_path(value: Any, needles: list[str]) -> bool:
    if isinstance(value, str):
        text = value.replace("\\", "/").lower()
        return any(needle in text for needle in needles)
    if isinstance(value, dict):
        return any(_names_a_path(item, needles) for item in (*value.keys(), *value.values()))
    if isinstance(value, list | tuple):
        return any(_names_a_path(item, needles) for item in value)
    return False


def _plain(value: Any) -> Any:
    """A cell in JSON's types: times in ISO form, other scalars DuckDB gives as their text."""
    if value is None or isinstance(value, bool | int | float | str):
        return value
    if isinstance(value, datetime | date | time):
        return value.isoformat()
    if isinstance(value, timedelta):
        return value.total_seconds()
    if isinstance(value, bytes | bytearray | memoryview):
        return bytes(value).hex()
    if isinstance(value, dict):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [_plain(item) for item in value]
    return str(value)  # Decimal, UUID and DuckDB's other scalars
