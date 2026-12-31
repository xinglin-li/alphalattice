"""The data root's reading surface: views.sql in DuckDB over the log, and two artifacts compared.

`reading_session` is DuckDB with the log attached read-only and every view and macro of views.sql
defined (span, experience, approach_spread, search_size and the rest), the world's point-in-time
macros only when the catalog exists. The Host never opens it with the log: it writes the log through
Python's sqlite3, and DuckDB's sqlite extension is a second SQLite library, whose closing descriptor
releases every POSIX lock the process holds on the file, its writer's included. The Host reads the
views through `LogReader`, a process of their own that alone attaches the log (`serve`). Nothing
in it is stored; each view is computed on read, and `experience` reads profiles and measures only,
so it is whole whether or not any artifact body still exists. `compare` reads `measure` through
SQLite by its primary key, where DuckDB's SQLite scan would read every measure.
"""

from __future__ import annotations

import faulthandler
import itertools
import json
import math
import pickle
import sqlite3
import struct
import sys
from collections.abc import Collection, Iterator, Mapping, Sequence
from contextlib import closing, contextmanager, nullcontext, suppress
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from threading import Lock
from typing import IO, Any, Final

import alphalattice.foundation.data_layer.return_series as return_series
from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.data_layer import factor_view, past_members, sql_read, table_rows
from alphalattice.foundation.data_layer.chain import canonical, digest
from alphalattice.foundation.data_layer.log import read_committed_log
from alphalattice.foundation.data_layer.root import (
    attach_catalog,
    catalog_matches,
    configure_read_cache,
    duckdb_session,
    market_statements,
    require_log_schema,
    sql_path,
    view_statements,
)
from alphalattice.foundation.data_layer.world_tables import (
    Registered,
    market_views,
    registered,
    views,
)
from alphalattice.kernel import storage
from alphalattice.kernel.execution import ThreadWork, child_process, execution_port, interruptible
from alphalattice.kernel.resources import cpu_width
from alphalattice.markets import market

READING_DEFERRED = "reading views: deferred (DuckDB's sqlite extension absent)"
READ_SECONDS = 60
"""How long a read of the views waits for the reader's answer: a stuck reader is ended past it,
so its caller never waits on it for ever. The experience read
of a 200,000-event log answers in 0.2 s after the reader starts."""


def reading_session(
    root: Path,
    *,
    log: bool = True,
    owner: Any = None,
    owner_lifetime: bool = False,
    catalog_tables: dict[str, Registered] | None = None,
) -> Any | None:
    """DuckDB with `root`'s log attached read-only and views.sql defined, in UTC; None when
    `duckdb_session` defers (READING_DEFERRED). The caller closes it. Without `log`, only the
    catalog and the views that read no log: a process that opens the log through Python's
    sqlite3 opens it with no second SQLite library, whose closing descriptor would release the
    process's locks on the file."""
    connection = (
        duckdb_session(root, owner_lifetime=owner_lifetime)
        if owner is None
        else storage.cursor(owner, owner_lifetime=owner_lifetime)
    )
    if connection is None:
        return None
    try:
        _configure_reading(
            connection, root, log=log, shared=owner is not None, catalog_tables=catalog_tables
        )
    except BaseException:
        connection.close()
        raise
    return connection


_SHAPE: Final = "SELECT max(schema_version) FROM __ducklake_metadata_lake.main.ducklake_snapshot"
"""The catalog's count of the times a table of it was made, widened or dropped."""


def _configure_reading(
    connection: Any,
    root: Path,
    *,
    log: bool,
    shared: bool,
    catalog_tables: dict[str, Registered] | None = None,
    cutoff_us: int | None = None,
) -> None:
    """Attach the log and catalog as they stand when the reader first needs their views, or the
    catalog as it was known at a cutoff."""
    machine = root / "machine"
    alias = "read_lake" if shared else "lake"
    configure_read_cache(connection)
    connection.execute("SET TimeZone = 'UTC'").complete()
    if log:
        log_path = machine / "log.sqlite"
        require_log_schema(log_path)
        path = sql_path(log_path)
        connection.execute(f"ATTACH '{path}' AS log (TYPE SQLITE, READ_ONLY)").complete()
    lake = (machine / "catalog.sqlite").exists()
    held: dict[str, dict[str, tuple[str, bool]]] = {}
    if lake:  # before the ids: a table's is registered before the table is made
        attach_catalog(connection, root, name=alias, read_only=True)
        if not shared:
            connection.execute(f"SET VARIABLE catalog_shape = ({_SHAPE})").complete()
        held = catalog_matches(connection, name=alias)
    known: dict[str, Registered] = {}
    if lake and log:
        known = registered(connection, attached=True)
    elif lake and catalog_tables is not None:
        known = catalog_tables
    elif lake:
        with read_committed_log(root) as con:
            known = registered(con)
    if shared:
        # The read-only views and writer macros have their own in-memory namespaces.
        connection.execute("ATTACH ':memory:' AS read_views").complete()
        connection.execute("USE read_views").complete()
    world = "lake.world."
    if cutoff_us is not None:
        world = "as_known.world."
        connection.execute(";".join(_as_known(held, f"{alias}.world.", cutoff_us))).complete()
    declared = views(known, held)
    market = itertools.chain(_market(connection, cutoff_us), market_views())
    table_ids = {name: at.identity for name, at in known.items()}
    with storage.transaction(connection):  # one snapshot: alone, each statement loads the catalog
        for statement in itertools.chain(
            view_statements(table_ids), declared, market if lake and log else ()
        ):
            if (lake or "lake." not in statement) and (log or "log." not in statement):
                bound = statement.replace("lake.world.", world).replace("lake.", f"{alias}.")
                connection.execute(bound).complete()


def _market(connection: Any, cutoff_us: int | None) -> Iterator[str]:
    """The market's views, with the companies that left a list where some have older prices."""
    yield past_members.known_until(cutoff_us)
    yield from market_statements()
    yield from past_members.past_statements(connection)


def _as_known(held: Mapping[str, Collection[str]], world: str, cutoff_us: int) -> Iterator[str]:
    """Every world table by its own name with what was known at the cutoff, and what had been
    superseded by then, for the views over them to be bound to. A table that dates no knowledge,
    as that of the writes that added no version, is read whole."""
    yield "ATTACH ':memory:' AS as_known"
    yield "CREATE SCHEMA as_known.world"
    for table, columns in held.items():
        since = "superseded_asof" if table == "superseded" else "known_asof"
        then = f" WHERE {since} <= make_timestamptz({cutoff_us})" if since in columns else ""
        yield f"CREATE VIEW as_known.world.{table} AS SELECT * FROM {world}{table}{then}"


class CatalogReader:
    """Hold the catalog and one prepared SQL shape per named stage for its lifetime."""

    def __init__(
        self,
        connection: Any,
        *,
        catalog: str = "lake",
        catalog_identity: tuple[object, ...] | None = None,
    ) -> None:
        """Take ownership of the catalog connection and its prepared statements."""
        from alphalattice.foundation.data_layer.result_receipts import (  # lazy: live catalog
            ResultReceiptFrontier,
        )

        self.receipt_frontier = ResultReceiptFrontier()
        self._connection = connection
        self._catalog = catalog
        self.catalog_identity = catalog_identity
        self._connection.execute("SET TimeZone = 'UTC'").complete()
        self._lock = Lock()
        self._lending = Lock()
        self._borrowers = 0
        self._retired = False
        self._plans: dict[str, tuple[str, str]] = {}

    def lend(self) -> CatalogReader:
        """Give it to one more borrower, who gives it back."""
        with self._lending:
            self._borrowers += 1
        return self

    def give_back(self) -> None:
        """One borrower less; the last of a retired one closes it."""
        with self._lending:
            self._borrowers -= 1
            last = self._retired and not self._borrowers
        if last:
            self.close()

    def retire(self) -> None:
        """Close it once nobody reads on it, now or with its last borrower. Whoever retires it has
        taken it from where it was found, so it is lent no more."""
        with self._lending:
            self._retired = True
            idle = not self._borrowers
        if idle:
            self.close()

    def outgrown(self) -> bool:
        """Whether a table was made or widened since this reader's views were bound, which show
        nothing of it."""
        with self._lock:
            read = self._connection.execute(f"SELECT getvariable('catalog_shape') < ({_SHAPE})")
            return bool(storage.first(read)[0])

    def rebind(self, root: Path) -> None:
        """Bind the views anew to `root`'s tables as they stand; no read under way is cut."""
        with self._lock:
            run = self._connection.execute
            run(f"SET VARIABLE catalog_shape = ({_SHAPE})").complete()
            held = catalog_matches(self._connection)
            with read_committed_log(root) as log:
                known = registered(log)
            ids = next(iter(view_statements({name: at.identity for name, at in known.items()})))
            with storage.transaction(self._connection):
                run(";\n".join((ids, *views(known, held)))).complete()

    def cursor(self) -> Any:
        """Give a caller a separate short-lived cursor for an unprepared read."""
        with self._lock:
            return storage.cursor(self._connection)

    @contextmanager
    def stream(self, query: str, parameters: Sequence[Any]) -> Iterator[Any]:
        """Read a result on its own cursor while a caller consumes Arrow batches."""
        cursor = self.cursor()
        try:
            with interruptible(cursor.interrupt):
                yield cursor.sql(query.replace("lake.", f"{self._catalog}."), params=parameters)
        finally:
            cursor.close()

    @contextmanager
    def projection(self, stage: str, query: str, parameters: Sequence[Any]) -> Iterator[Any]:
        """Execute on a fresh statement snapshot and consume it before sharing the cursor."""
        from duckdb import ConstantExpression  # lazy: the catalog needs the optional data extra

        with self._lock, interruptible(self._connection.interrupt):
            previous, name = self._plans.get(stage, ("", f"result_{len(self._plans)}"))
            if previous != query:
                statement = query.replace("lake.", f"{self._catalog}.")
                self._connection.execute(f"PREPARE {name} AS {statement}").complete()
                self._plans[stage] = (query, name)
            # DuckDB's SQL EXECUTE cannot itself bind placeholders. Use the engine's typed
            # literal rendering so caller values never enter the statement as SQL.
            arguments = ", ".join(str(ConstantExpression(value)) for value in parameters)
            call = f"EXECUTE {name}({arguments})" if arguments else f"EXECUTE {name}"
            yield self._connection.sql(call)

    def close(self) -> None:
        """Close the held connection after its last stage consumes its result."""
        with self._lock:
            self._connection.close()


STATEMENTS: Final = "statements"
"""What the entry is given besides its root to answer an agent's statements (`asking`), before
the folder it may write a taken table to."""
FILE: Final = "file"
"""What it is given besides a path to read that one file of the person's."""
SESSION_BYTES: Final = 1_000_000_000
"""What a statement's DuckDB session may hold; the pages' holds the driver's own limit."""
_OUTLASTS: Final = (25.0, 65.0)
"""How long a statement, and the opening of its views, may outlast the Host that ends them."""


class LogReader:
    """The reading views of the data root's log, read in a process of their own (`serve`) that
    alone opens the log in DuckDB: started ahead by the Host, restarted when it has ended, and
    released by `close`. A read is one of `answer`'s, by name with its filters, and returns what
    that function does. The reader answers one call at a time, in a turn of its own, and keeps the
    state a read needs itself (`answer`): no caller holds the log for it, so a slow statement
    stops no writer."""

    def __init__(self, root: Path) -> None:
        """A reader of `root`'s log views and the executor for its request pipe."""
        self.root = root
        self._turn = Lock()
        self._ended = False
        self._child: child_process.PipedService | None = None
        self._used = False
        self._renewed = False
        self._answers: ThreadWork | None = None

    def renew(self) -> None:
        """Have the next read start another process, whose views are opened then; a read under way
        ends in the views it began with. It waits for nothing."""
        self._renewed = True

    def start_ahead(self) -> None:
        """Launch once ahead of the first read, without waiting for the child to import."""
        if not self._turn.acquire(blocking=False):
            return  # a read has the process already
        try:
            if self._child is None and not self._ended:
                with suppress(OSError, MemoryError):
                    self._child = self._launch()  # a refused spawn is still retried on read
        finally:
            self._turn.release()

    def _launch(self) -> child_process.PipedService:
        return child_process.start_piped([sys.executable, "-m", __name__, str(self.root)])

    def read(self, name: str, **filters: Any) -> Any:
        """The answer of the view read `name` (`serve`'s reads) with `filters`, as that read
        returns it; a read's own refusal by its code; refused as `data_layer.history_unavailable`
        when the reader cannot answer, or has not within READ_SECONDS, when its process is ended
        and the next read starts another; and once its history has closed."""
        with self._turn:
            if self._ended:
                raise DataError(
                    f"the history at {self.root} has closed", code="data_layer.history_unavailable"
                )
            child = self._child
            if self._renewed:
                self._renewed = False
                if child is not None:
                    _end(child, kill=not self._used)
                    self._child = child = None
            self._used = True
            if child is None or child.poll() is not None:
                try:
                    child = self._child = self._launch()
                except (OSError, MemoryError) as error:
                    raise DataError(
                        f"the reading views at {self.root} did not open ({error})",
                        code="data_layer.history_unavailable",
                    ) from error
            if self._answers is None:
                self._answers = execution_port().open_threads(
                    "log-reader", workers=1, host_lifetime=True
                )
            return _ask(child, (name, filters), self._answers, self.root)

    def close(self, *, ended: bool = False) -> None:
        """End the reader's process and answer pool once its read is answered. The next read can
        open both again, unless its history has `ended`."""
        with self._turn:
            self._ended = self._ended or ended
            child, self._child = self._child, None
            used, self._used = self._used, False
            answers, self._answers = self._answers, None
            try:
                if child is not None:
                    _end(child, kill=not used)
            finally:
                if answers is not None:
                    answers.close(cancel_pending=False)


def _ask(child: child_process.PipedService, request: Any, answers: ThreadWork, root: Path) -> Any:
    """One read's exchange with the reader's process `child`, its answer awaited on `answers`:
    a read's own refusal raised again by its code; refused as `data_layer.history_unavailable`
    when the process cannot answer, or has not within READ_SECONDS, when it is ended and reaped,
    so the next read starts another."""
    assert child.stdin is not None and child.stdout is not None
    try:
        _send(child.stdin, request)
        ok, value = answers.submit(received, child.stdout).result(READ_SECONDS)
    except TimeoutError as error:
        _end(child, kill=True)
        raise DataError(
            f"the reading views at {root} did not answer within {READ_SECONDS} s",
            code="data_layer.history_unavailable",
        ) from error
    except (OSError, EOFError) as error:
        raise DataError(
            f"the reading views' process at {root} ended ({error})",
            code="data_layer.history_unavailable",
        ) from error
    if not ok and isinstance(value, tuple):  # the read's own refusal: its code and message
        raise DataError(value[1], code=value[0])
    if not ok:
        raise DataError(
            f"the reading views at {root} did not answer ({value})",
            code="data_layer.history_unavailable",
        )
    return value


def _end(child: child_process.PipedService, *, kill: bool) -> None:
    """End the reader's process and reap it through its own owner (`PipedService.end`):
    killed at once, or with its input closed, killed if it has not returned within ten
    seconds."""
    child.end(kill=kill, seconds=10)


def framed(value: Any) -> bytes:
    """A message as both ends of the pipe write it: its length, then its bytes."""
    body = pickle.dumps(value)
    return struct.pack("<Q", len(body)) + body


def _send(stream: IO[bytes], value: Any) -> None:
    stream.write(framed(value))
    stream.flush()


def _requests(stream: IO[bytes]) -> Iterator[Any]:
    """Each request on `stream` until it ends."""
    header = stream.read(8)
    while len(header) == 8:
        yield pickle.loads(stream.read(struct.unpack("<Q", header)[0]))  # our own Host's request
        header = stream.read(8)


class TooLong(ValueError):
    """A message longer than its reader takes, of which nothing was read."""


def received(stream: IO[bytes], *, at_most: int | None = None) -> Any:
    """The next message of our own child; EOFError when it ended without one, and `TooLong` when
    it is more than `at_most` bytes long."""
    header = stream.read(8)
    if len(header) < 8:
        raise EOFError("no answer")
    length = struct.unpack("<Q", header)[0]
    if at_most is not None and length > at_most:
        raise TooLong(f"{length} bytes")
    return pickle.loads(stream.read(length))  # our own child's answer


def serve(
    root: Path,
    requests: IO[bytes],
    answers: IO[bytes],
    *,
    statements: bool = False,
    taken: Path | None = None,
    file: bool = False,
) -> None:
    """Answer each read sent, by name with its filters, from `reading_session` over `root` until
    the requests end. This process holds no HostLog, so its DuckDB is the only SQLite library that
    opens the log here. The pages' reads and an agent's `statements` each have a process of their
    own; a statement's is locked (`sql_read`), smaller (`SESSION_BYTES`, a quarter of the cores),
    may write whole tables to the folder `taken` alone, and ends itself when one outlasts the Host
    that would have ended it. So does one for a `file` of the person's, which is its `root` and the
    one path it opens."""
    from .taken import admits_capped_file  # lazy: only the reader's side of a table take

    read = _filed if file else _asked if statements else _read
    held: tuple[Any, tuple[bool, bool]] | None = None
    try:
        for name, filters in _requests(requests):
            late = _outlasting(name) if statements or file else nullcontext()
            try:
                with late:
                    held = _serving(root, held, statements=statements, taken=taken, file=file)
                    rejected_file = False
                    if statements and name == "sql" and filters.get("count_all"):
                        filters["preview"] = lambda shown: _send(answers, (None, shown))
                        if (target := filters.get("file")) is not None and not admits_capped_file(
                            taken, target
                        ):
                            filters["file"] = None
                            rejected_file = True
                    said = read(held[0], root, name, filters)
                    if rejected_file and said["truncated"]:
                        said.setdefault("file_issue", {"code": "data_take.not_written"})
                _send(answers, (True, said))
            except DataError as error:  # a read's own refusal, by its code
                _send(answers, (False, (error.failure.code, str(error))))
            except Exception as error:  # the Host refuses it by name
                _send(answers, (False, f"{type(error).__name__}: {error}"))
    finally:
        if held is not None:
            held[0].close()


@contextmanager
def _outlasting(name: str) -> Iterator[None]:
    """End this process if the read outlasts the Host that would have ended it: one that died
    ends nothing, and a statement hears of its closed pipe only once it has answered."""
    faulthandler.dump_traceback_later(_OUTLASTS[name == "ready"], exit=True)
    try:
        yield
    finally:
        faulthandler.cancel_dump_traceback_later()


def _read(session: Any, root: Path, name: str, filters: dict[str, Any]) -> Any:
    if name == "older_pieces":
        if not past_members.older_prices(session):
            return {}  # none was settled by any moment
        with closing(_session(root, cutoff_us=filters["cutoff_us"])) as known:
            return past_members.older_pieces(known)
    return answer(session, name, filters)


def _asked(session: Any, root: Path, name: str, filters: dict[str, Any]) -> Any:
    """An agent's statement, one's whole table, what one may read, or that the views stand open."""
    sql_read.bring(session, root, filters.pop("brought", None))
    factors = filters.pop("factors", None)
    factor_view.lay(session, factors)
    if name == "sql":
        return sql_read.answer(session, root=root, **filters)
    if name == "take":
        return sql_read.take(session, **filters)
    if name == "table":
        if (cutoff_us := filters.pop("cutoff_us", None)) is None:
            return sql_read.table(session, **filters)
        with closing(_statement_session(root, cutoff_us=cutoff_us)) as known:
            factor_view.lay(known, factors)
            return sql_read.table(known, **filters)
    return None if name == "ready" else sql_read.described(session, **filters)


def _filed(session: Any, path: Path, name: str, filters: dict[str, Any]) -> Any:
    """A person's file as a table's rows, or that it stands open."""
    if name == "ready":
        return None
    return table_rows.file_written(session, path, to=filters["to"], at_most=filters["at_most"])


def _serving(
    root: Path,
    held: tuple[Any, tuple[bool, bool]] | None,
    *,
    statements: bool,
    taken: Path | None = None,
    file: bool = False,
) -> tuple[Any, tuple[bool, bool]]:
    """The session every read here is answered from, with whether it has the catalog and the older
    prices of a named list: opened at the first read, and again once either stands, which a first
    use and a named list bring after the Host started this process."""
    lake = not file and (root / "machine" / "catalog.sqlite").exists()
    if held is not None:
        session, had = held
        if had == (lake, lake and (had[1] or past_members.older_prices(session))):
            return held
        session.close()
    if file:
        threads = max(1, cpu_width() // 4)
        opened = table_rows.open_file(root, threads=threads, memory_bytes=SESSION_BYTES)
        return opened, (False, False)
    session = _statement_session(root, taken=taken) if statements else _session(root)
    return session, (lake, lake and past_members.older_prices(session))


def _session(root: Path, *, cutoff_us: int | None = None, **bounds: int) -> Any:
    """A session over the log and the catalog, as they stand or as known at a cutoff."""
    if (session := duckdb_session(root, **bounds)) is None:
        raise DataError(READING_DEFERRED, code="data_layer.history_unavailable")
    try:
        _configure_reading(session, root, log=True, shared=False, cutoff_us=cutoff_us)
    except BaseException:
        session.close()
        raise
    return session


def _statement_session(
    root: Path, *, taken: Path | None = None, cutoff_us: int | None = None
) -> Any:
    """`_session` for an agent's statements, bounded and locked."""
    threads = max(1, cpu_width() // 4)
    session = _session(root, cutoff_us=cutoff_us, threads=threads, memory_bytes=SESSION_BYTES)
    try:
        return sql_read.lock(session, root, taken)
    except BaseException:
        session.close()
        raise


def answer(session: Any, name: str, filters: Mapping[str, Any]) -> Any:
    """One read by its name, all its statements on one committed state of the log, in one
    transaction, whatever the Host commits meanwhile."""
    reads = {
        "trials_and_notes": trials_and_notes,
        "experience_class": experience_class,
        "brief": brief,
        "as_of": as_of,
        "forward_record": forward_record,
        "study_measures": study_measures,
        "market_condition": market_condition,
    }
    with storage.transaction(session):
        return reads[name](session, **filters)


def trials_and_notes(con: Any, **filters: Any) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """A page of trials with a page of goal notes, as `experience` and `goal_notes` read them."""
    return experience(con, **filters), goal_notes(con, **filters)


def experience(
    con: Any,
    *,
    goal: str | None = None,
    hypothesis: str | None = None,
    method: str | None = None,
    workspace: str | None = None,
    limit: int = 25,
) -> list[dict[str, Any]]:
    """Read bounded trials from the experience view, newest first."""
    return _experience_rows(
        con,
        "experience",
        "registered_at DESC, trial_id",
        goal=goal,
        hypothesis=hypothesis,
        method=method,
        workspace=workspace,
        limit=limit,
    )


def goal_notes(con: Any, **filters: Any) -> list[dict[str, Any]]:
    """Read bounded goal conclusions and lessons, including goals without trials."""
    return _experience_rows(con, "goal_note", "recorded_at DESC, note_id", **filters)


def _experience_rows(
    con: Any,
    view: str,
    order: str,
    *,
    goal: str | None = None,
    hypothesis: str | None = None,
    method: str | None = None,
    workspace: str | None = None,
    limit: int = 25,
) -> list[dict[str, Any]]:
    filters = {
        "goal_id": goal,
        "hypothesis_id": hypothesis,
        "method": method,
        "workspace_id": workspace,
    }
    clauses = [f"{field} = ?" for field, value in filters.items() if value is not None]
    values = [value for value in filters.values() if value is not None]
    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    result = con.execute(
        f"SELECT * FROM {view}{where} ORDER BY {order} LIMIT ?",
        [*values, limit],
    )
    names = [column[0] for column in result.description]
    return [dict(zip(names, row, strict=True)) for row in result.fetchall()]


CLASS_WIDTHS = {
    "recipe": "c.recipe_key = a.recipe_key",
    "method_version": "c.method_id = a.method_id AND c.method_version = a.method_version",
    "method": "c.method_id = a.method_id",
}
"""An experiment's class at each width the agent may pick: the same recipe; the same method
version with other parameters; any version of the method."""


def experience_class(
    con: Any,
    *,
    trial: str,
    width: str = "method_version",
    cutoff_us: int | None = None,
    limit: int = 200,
) -> dict[str, Any]:
    """Every trial of `trial`'s class at `width`, across goals, workspaces and agents, as known at
    `cutoff_us` (now when None): those registered by then, each in the state it had then, its
    end's fields (result, candidates, end) only once it had ended, with the headline measures
    recorded by then; the class's spread per metric and its search size, over every member,
    failed and cancelled ones included. Refused by name for an unknown width, or a trial the
    history did not hold by then."""
    if width not in CLASS_WIDTHS:
        raise DataError(
            f"a class's width is one of {', '.join(CLASS_WIDTHS)}, not {width!r}",
            code="experience.class_width_unknown",
        )
    known = _known(con, cutoff_us)
    _class_now(con, trial, width, known)
    try:
        members = _members(con, known, limit=limit)
        measured = _MEASURED
        spread = _rows(
            con,
            f"SELECT metric, metric_version, dims, count(*) AS n, avg(value) AS mean,"
            f" stddev_samp(value) AS sd, min(value) AS lo, median(value) AS mid, max(value) AS hi"
            f" FROM ({measured}) GROUP BY ALL ORDER BY metric, metric_version, dims",
            {"known": known},
        )
        search = _rows(
            con,
            "SELECT count(*) AS trials, sum(candidates) AS candidates,"
            " count(DISTINCT recipe_key) AS recipes, count(DISTINCT goal_id) AS goals,"
            " count(DISTINCT workspace_id) AS workspaces, count(DISTINCT actor_id) AS actors,"
            " count(*) FILTER (WHERE state_then = 'completed') AS completed,"
            " count(*) FILTER (WHERE state_then IN ('failed', 'cancelled')) AS failed"
            " FROM class_now",
        )[0]
        independent = _effective_n(con, known)
        by_condition = _rows(
            con,
            f"WITH cond AS (SELECT c.trial_id, ml.name AS condition,"
            " m.metric_version AS condition_version, m.value AS level"
            " FROM class_now c JOIN log.artifact a ON a.selection_id = c.selection_id"
            " AND a.produced_seq <= $known JOIN log.definition_name tn"
            " ON tn.definition_id = a.type_id AND tn.family = 'artifact_type' AND tn.name = $type"
            " JOIN log.measure m ON m.artifact_id = a.artifact_id AND m.recorded_seq <= $known"
            " AND m.value IS NOT NULL"
            " JOIN log.definition_lineage ml ON ml.definition_id = m.metric_id"
            " QUALIFY row_number() OVER (PARTITION BY c.trial_id, ml.name"
            " ORDER BY a.produced_seq DESC) = 1),"
            " cuts AS (SELECT condition, condition_version, quantile_cont(level, 1 / 3) AS q1,"
            " quantile_cont(level, 2 / 3) AS q2 FROM cond GROUP BY condition, condition_version),"
            " bucket AS (SELECT trial_id, condition, condition_version, level,"
            " CASE WHEN level <= q1 THEN 'low' WHEN level <= q2 THEN 'mid' ELSE 'high' END AS band"
            " FROM cond JOIN cuts USING (condition, condition_version))"
            " SELECT b.condition, b.condition_version, b.band,"
            " min(b.level) AS level_lo, max(b.level) AS level_hi,"
            " e.metric, e.metric_version, count(*) AS n, avg(e.value) AS mean,"
            " stddev_samp(e.value) AS sd FROM bucket b"
            f" JOIN ({measured}) e USING (trial_id) WHERE e.dims = '{{}}'"
            " GROUP BY b.condition, b.condition_version, b.band, e.metric, e.metric_version"
            " ORDER BY b.condition, b.condition_version, min(b.level), e.metric, e.metric_version",
            {"known": known, "type": CONDITION_TYPE},
        )
    finally:
        con.execute("DROP TABLE IF EXISTS class_now")
    return {
        "trial": trial,
        "width": width,
        "cutoff_us": cutoff_us,
        "known_seq": known,
        "members": members,
        "spread": spread,
        "search": search,
        "effective_n": independent,
        "by_condition": by_condition,
    }


CONDITION_TYPE = "market_condition"
"""The Host's artifact type of a market's condition at a selection's cutoff: its measures are
CONDITION_METRICS, recorded once per selection, so every trial of that selection reads it."""
CONDITION_METRICS = {
    "market_vol_63d": (
        {"unit": "ratio", "direction": "none", "params": {"sessions": 63, "periods": 252}},
        "The universe's equal-weighted daily return's standard deviation over the 63 sessions to"
        " the cutoff, annualized.",
    ),
    "market_return_252d": (
        {"unit": "ratio", "direction": "none", "params": {"sessions": 252}},
        "The universe's equal-weighted return compounded over the 252 sessions to the cutoff.",
    ),
    "market_dispersion_21d": (
        {"unit": "ratio", "direction": "none", "params": {"sessions": 21}},
        "The mean, over the 21 sessions to the cutoff, of the standard deviation across the"
        " universe's members of their daily returns.",
    ),
}
"""A market's condition as registered, versioned metrics, never a tag: each with its spec and its
definition's words. A metric with too few sessions known is undefined (null)."""
CONDITION_METRIC_VERSION = 2
"""The version a condition is measured under. Version 1 took a daily return from the provider's own
adjusted close; version 2 takes it from the stored closes and dividends."""
CONDITION_RETURN_WORDS = (
    " A daily return is the close over the previous close less the day's dividend, from the stored"
    " prices and actions."
)
"""What version 2 adds to each definition's words."""


def market_condition(
    con: Any, *, universe: str, cutoff_us: int, metric_version: int = CONDITION_METRIC_VERSION
) -> dict[str, float | None]:
    """The condition of `universe` (its lineage id) as known at `cutoff_us`: CONDITION_METRICS
    over its members on the cutoff's date and their daily returns, dividends included, from
    world's point-in-time bars and actions alone, so nothing known later moves it. Under
    `metric_version` 1 a return comes from the provider's own adjusted close."""
    price, dividend = ("b.close", "coalesce(p.dividend, 0)")
    if metric_version == 1:  # contract: removed with FeatureCatalog.earlier
        price, dividend = ("b.adjusted_close", "0")
    found = _rows(
        con,
        "WITH day AS (SELECT CAST(make_timestamptz($cutoff) AS DATE) AS d),"
        " members AS (SELECT DISTINCT listing_id FROM universe_member_asof($cutoff), day"
        " WHERE universe_id = $universe AND valid_from <= d"
        " AND (valid_to IS NULL OR valid_to > d)),"
        " paid AS (SELECT provider_id, listing_id, effective_date AS session_date,"
        " sum(amount) AS dividend FROM corporate_action_asof($cutoff)"
        " WHERE kind = 'dividend' GROUP BY ALL),"
        f" bars AS (SELECT b.listing_id, b.session_date, {price} AS close,"
        f" {dividend} AS dividend"
        " FROM raw_bar_asof($cutoff) b JOIN members USING (listing_id)"
        " LEFT JOIN paid p USING (provider_id, listing_id, session_date), day"
        f" WHERE b.session_date <= d AND {price} > 0"
        " QUALIFY row_number() OVER (PARTITION BY b.listing_id, b.session_date"
        " ORDER BY b.provider_id) = 1),"
        " days AS (SELECT DISTINCT session_date FROM bars ORDER BY session_date DESC LIMIT 253),"
        " r AS (SELECT session_date, close / (lag(close)"
        " OVER (PARTITION BY listing_id ORDER BY session_date) - dividend) - 1 AS r FROM bars"
        " WHERE session_date >= (SELECT min(session_date) FROM days)),"
        " d AS (SELECT session_date, avg(r) AS m, stddev_samp(r) AS x,"
        " row_number() OVER (ORDER BY session_date DESC) AS back"
        " FROM r WHERE r IS NOT NULL GROUP BY session_date)"
        " SELECT CASE WHEN count(*) FILTER (WHERE back <= 63) = 63"
        f" THEN stddev_samp(m) FILTER (WHERE back <= 63) * sqrt({YEAR_SESSIONS}) END"
        " AS market_vol_63d,"
        " CASE WHEN count(*) FILTER (WHERE back <= 252) = 252"
        " THEN exp(sum(ln(1 + m)) FILTER (WHERE back <= 252)) - 1 END AS market_return_252d,"
        " CASE WHEN count(x) FILTER (WHERE back <= 21) = 21"
        " THEN avg(x) FILTER (WHERE back <= 21) END AS market_dispersion_21d FROM d",
        {"universe": universe, "cutoff": cutoff_us},
    )[0]
    return {name: found[name] for name in CONDITION_METRICS}


def condition_events(
    selection: str,
    universe: str,
    cutoff_us: int,
    values: dict[str, float | None],
    type_version: int,
    metric_version: int,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """The `artifact.produced` and `result.recorded` attributes that record `values`, a market's
    condition at `selection`'s cutoff: one artifact of the selection, its content digest over
    the values and what gives them their meaning (this universe at this cutoff, each metric at
    `metric_version`), so two different results of one question are two contents."""
    asked = {"universe_id": universe, "cutoff_us": cutoff_us, "metric_version": metric_version}
    asked["values"] = values
    produced = {
        "type": CONDITION_TYPE,
        "type_version": type_version,
        "identity_kind": "content",
        "content_digest": digest(canonical(asked)),
        "storage": "none",
        "meaning": f"The market's condition at selection {selection}'s cutoff.",
        "selection_id": selection,
    }
    measures = [[name, metric_version, {}, value] for name, value in sorted(values.items())]
    return produced, {"measures": measures}


_MEASURED = (  # each class member's headline measures recorded by then
    "SELECT c.trial_id, ml.name AS metric, m.metric_version, m.dims, m.value"
    " FROM class_now c JOIN log.measure m ON m.artifact_id = c.result_artifact"
    " JOIN log.definition_lineage ml ON ml.definition_id = m.metric_id"
    " WHERE m.recorded_seq <= $known AND m.value IS NOT NULL"
)


def _class_now(con: Any, trial: str, width: str, known: int) -> None:
    """Build `class_now`: every trial of `trial`'s class at `width` registered by seq `known`,
    each end's fields only once it had ended then. Refused by name, with nothing built, for a
    trial the history did not hold then, since a trial known then is a member of its own class."""
    then = "CASE WHEN c.ended_seq <= $known THEN c.{0} END AS {0}"  # an end's fields, once known
    con.execute(
        "CREATE OR REPLACE TEMP TABLE class_now AS SELECT c.* REPLACE ("
        + ", ".join(then.format(name) for name in ("result_artifact", "candidates", "ended_seq"))
        + "), CASE WHEN c.ended_seq <= $known THEN c.state ELSE 'running' END AS state_then"
        f" FROM class_member a JOIN class_member c ON {CLASS_WIDTHS[width]}"
        " WHERE a.trial_id = $trial AND a.registered_seq <= $known"
        " AND c.registered_seq <= $known",
        {"known": known, "trial": trial},
    )
    if storage.first(con.execute("SELECT count(*) FROM class_now"))[0] == 0:
        con.execute("DROP TABLE class_now")
        raise DataError(
            f"trial {trial!r} is not in the Host's history as known then",
            code="experience.trial_unknown",
        )


def _members(
    con: Any, known: int, *, limit: int, other_than: str | None = None, newest: bool = False
) -> list[dict[str, Any]]:
    """A page of `class_now`'s members, each with its measures known then: the oldest first, or
    the `newest` first, chosen from the whole class, leaving out goal `other_than`'s, so the page
    bound applies after the choice."""
    other = "" if other_than is None else " WHERE goal_id IS DISTINCT FROM $goal"
    members = _rows(
        con,
        f"SELECT * EXCLUDE (state) FROM class_now{other}"
        f" ORDER BY registered_seq {'DESC' if newest else 'ASC'}, trial_id LIMIT $limit",
        {"limit": limit} | ({} if other_than is None else {"goal": other_than}),
    )
    by_trial: dict[str, list[dict[str, Any]]] = {}
    for row in _rows(
        con,
        f"{_MEASURED} AND list_contains($trials, c.trial_id)"
        " ORDER BY c.trial_id, metric, metric_version, dims",
        {"known": known, "trials": [member["trial_id"] for member in members]},
    ):
        by_trial.setdefault(row.pop("trial_id"), []).append(row)
    for member in members:
        member["measures"] = by_trial.get(member["trial_id"], [])
    return members


def _known(con: Any, cutoff_us: int | None) -> int:
    """The last event recorded by `cutoff_us` (every event when None): a known time read as a
    seq, so every join cuts by seq exactly."""
    return int(
        storage.first(
            con.execute(
                "SELECT coalesce(max(seq), 0) FROM log.event WHERE ? IS NULL OR recorded_us <= ?",
                [cutoff_us, cutoff_us],
            )
        )[0]
    )


DECIDED: Final = (
    "decision.made",
    "road.decided",
    "road.approved",
    "road.answer",
    "review.completed",
)
"""The events that decide, read as decided by a date; a person's question decides once answered."""


def as_of(con: Any, *, workspace: str, cutoff_us: int) -> dict[str, Any]:
    """What `workspace` knew, tried and decided by `cutoff_us`, with no later knowledge: one cut,
    the last event recorded by then (`_known`), and a fact also happened by then (a step's start
    alone is none). Every set is the workspace's through the event that owns each row: an event's
    workspace, a trial's registration, an artifact's production. A trial's state is its last
    phased event at the cut, else registered. Facts of no workspace are counted apart; the
    workspace's rows imported with no knowledge time of their own are refused, counted, never
    shown. Refused by name for a workspace the log does not hold; a time before its first fact
    answers that refusal's code with the first fact's time, so the caller can ask again."""
    first = _rows(
        con,
        "SELECT e.occurred_us, make_timestamptz(e.occurred_us) AS first_at FROM log.workspace w"
        " JOIN log.event e ON e.seq = w.created_seq WHERE w.workspace_id = $w",
        {"w": workspace},
    )
    if not first:
        raise DataError(
            f"workspace {workspace!r} is not in the Host's history",
            code="history.workspace_unknown",
        )
    first_at = first[0]["first_at"].isoformat()
    if cutoff_us < first[0]["occurred_us"]:
        return {"failure_code": "history.before_first_fact", "first_fact_at": first_at}
    known = _known(con, cutoff_us)
    asked = {"w": workspace, "d": cutoff_us, "known": known}
    held = (  # a row of the workspace, known and happened by the cut, with a known time of its own
        " WHERE {e}.workspace_id = $w AND {e}.seq <= $known AND {e}.occurred_us <= $d"
        " AND NOT {e}.legacy"
    )
    facts = _rows(
        con,
        "SELECT e.type, count(*) AS facts FROM log.event e"
        + held.format(e="e")
        + " AND (e.phase IS NULL OR e.phase <> 'started') GROUP BY e.type ORDER BY e.type",
        asked,
    )
    trials = _rows(
        con,
        "SELECT t.trial_id, coalesce((SELECT CASE x.phase WHEN 'started' THEN 'running'"
        " ELSE x.phase END FROM log.event x WHERE x.type = 'trial' AND x.subject_id = t.trial_id"
        " AND x.phase IS NOT NULL AND x.seq <= $known AND x.occurred_us <= $d AND NOT x.legacy"
        " ORDER BY x.seq DESC LIMIT 1), 'registered') AS state,"
        " make_timestamptz(r.occurred_us) AS registered_at, count(*) OVER () AS total"
        " FROM log.trial t JOIN log.event r ON r.seq = t.registered_seq"
        + held.format(e="r")
        + " ORDER BY r.seq DESC LIMIT $rows",
        asked | {"rows": _PART_ROWS},
    )
    decisions = _rows(
        con,
        "SELECT e.seq, k.named AS type, e.subject_kind, e.subject_id,"
        " make_timestamptz(e.occurred_us) AS occurred_at,"
        " make_timestamptz(e.recorded_us) AS recorded_at, count(*) OVER () AS total"
        " FROM log.event e JOIN log.event_type_name k ON k.type = e.type"
        + held.format(e="e")
        + " AND (k.named IN (SELECT unnest($decided)) OR k.named = 'person.question'"
        " AND json_extract_string(e.attrs, '$.state') = 'ANSWERED')"
        " ORDER BY e.seq DESC LIMIT $rows",
        asked | {"decided": list(DECIDED), "rows": _PART_ROWS},
    )
    (produced,) = _rows(
        con,
        "SELECT count(DISTINCT a.artifact_id) AS artifacts, count(u.artifact_id) AS inputs"
        " FROM log.artifact a JOIN log.event p ON p.seq = a.produced_seq"
        " LEFT JOIN log.event_artifact u ON u.seq = a.produced_seq AND u.role = 'used'"
        + held.format(e="p"),
        asked,
    )
    (apart,) = _rows(
        con,
        "SELECT count(*) FILTER (WHERE e.workspace_id IS NULL AND e.occurred_us <= $d"
        " AND NOT e.legacy AND (e.phase IS NULL OR e.phase <> 'started'))"
        " AS machine_wide, count(*) FILTER (WHERE e.workspace_id = $w AND e.legacy)"
        " AS missing FROM log.event e WHERE e.seq <= $known",
        asked,
    )
    return {
        "workspace": workspace,
        "known_seq": known,
        "first_fact_at": first_at,
        "known": facts,
        "tried": _part(trials),
        "decided": _part(decisions),
        "produced": produced,
        "machine_wide_facts": apart["machine_wide"],
        "refused_rows": [
            {"failure_code": "history.knowledge_time_missing", "rows": apart["missing"]}
        ]
        if apart["missing"]
        else [],
    }


FORWARD_DISCLOSURE: Final = (
    "Theoretical performance, supplemental: research books no assets followed, each day's return"
    " settled from daily bars after its modelled per-side costs. Only forward days are linked:"
    " a book the log recorded before its entry opened and a review recorded before its holding"
    " ended. Returns are time-weighted, geometrically linked within each unbroken run of forward"
    " days and never across a break, and not annualized under a year."
)
"""What a forward record is, said with every read of it (GIPS 2020 for Firms, 4.C theoretical)."""
YEAR_SESSIONS: Final = market(None).session_count("annual_sessions")
"""The sessions a year's return compounds over when a period held a year is annualized."""
_BOOKS = (
    "SELECT json_extract_string(p.target, '$.chain') AS chain, p.target, p.horizon_us,"
    " r.seq AS booked_seq, r.recorded_us AS booked_us, r.legacy AS booked_legacy,"
    " v.recorded_us AS reviewed_us, json_extract_string(v.attrs, '$.publication') AS review,"
    " o.recorded_us AS settled_us, o.attrs AS outcome"
    " FROM log.prediction p JOIN log.event r ON r.seq = p.registered_seq"
    " LEFT JOIN (SELECT x.subject_id, min(x.seq) AS seq FROM log.event x"
    " JOIN log.event_type_name k ON k.type = x.type WHERE k.named = 'review.published'"
    " AND x.subject_kind = 'prediction' AND x.seq <= $known GROUP BY x.subject_id) f"
    " ON f.subject_id = p.prediction_id LEFT JOIN log.event v ON v.seq = f.seq"
    " LEFT JOIN log.event o ON o.seq = p.outcome_seq AND o.seq <= $known"
    " WHERE p.workspace_id = $w AND r.seq <= $known"
    " AND json_extract_string(p.target, '$.kind') = 'research_book'"
    " ORDER BY chain, json_extract_string(p.target, '$.formation_session'), r.seq"
)


_STUDY_MEASURES: Final = (
    "SELECT CAST(e.task_id AS VARCHAR) AS task, m.metric,"
    " json_extract_string(m.dims, '$.sessions') AS counts, m.value,"
    " json_extract_string(m.dims, '$.sessions_together') AS together"
    " FROM trial_measure m JOIN experience e USING (trial_id)"
    " WHERE e.workspace_id = $w AND list_contains($metrics, m.metric)"
    " AND coalesce(json_extract_string(m.dims, '$.names'), 'ranked') = 'ranked'"
    " QUALIFY dense_rank() OVER (PARTITION BY e.task_id ORDER BY m.recorded_seq, m.artifact_id,"
    " coalesce(json_extract_string(m.dims, '$.candidate'), '')) = 1"
)


def study_measures(
    con: Any, *, workspace: str, metrics: list[str]
) -> dict[str, dict[str, float | None]]:
    """What each study `workspace` ran measured of itself, over the names its model ranked, by its
    Task: the metrics named, all of one candidate, the first recorded and by its name the first of
    those recorded at once. A figure it has no value for is None, never another's. A count of
    sessions has what it counts after its metric's name (`n_obs.counted`), and `sessions_together`
    is what the study's t kept together, where it says so. A study that measured none has no
    entry."""
    found: dict[str, dict[str, float | None]] = {}
    for row in _rows(con, _STUDY_MEASURES, {"w": workspace, "metrics": metrics}):
        own = found.setdefault(row["task"], {})
        own[".".join(filter(None, (row["metric"], row["counts"])))] = row["value"]
        if row["together"] is not None:
            own["sessions_together"] = float(row["together"])
    return found


def forward_record(con: Any, *, workspace: str, cutoff_us: int | None = None) -> dict[str, Any]:
    """Each chain of research books `workspace` recorded, as known at `cutoff_us` (now when None):
    every day named with its status, and the forward days' period returns by GIPS 2020's rules.

    A day is its formation session's first book; a later book of the same session is a
    correction, named and never in its place. A day is FORWARD when the log recorded its book
    before its entry opened, its first review before its holding end opened, and its outcome;
    BACKFILLED, with the reason, when either was recorded late (or imported with no knowledge
    time); NO_REVIEW or OUTCOME_NOT_YET_SETTLED when that is missing. Nothing is imputed: a run of
    forward days breaks at any other day or a session between two, and runs are never linked."""
    known = _known(con, cutoff_us)
    chains: dict[str, list[dict[str, Any]]] = {}
    first: dict[tuple[str, str], str] = {}
    for row in _rows(con, _BOOKS, {"w": workspace, "known": known}):
        target = json.loads(row["target"])
        session, publication = target["formation_session"], target["publication"]
        day: dict[str, Any] = {
            "formation_session": session,
            "publication": publication,
            "booked_at": _at(row["booked_us"]),
            "entry_open_at": _at(target["entry_open_us"]),
            "holding_end_open_at": _at(row["horizon_us"]),
            "review": row["review"],
            "reviewed_at": _at(row["reviewed_us"]),
        }
        outcome = None if row["outcome"] is None else json.loads(row["outcome"])
        if outcome is not None:
            day |= {"settled_at": _at(row["settled_us"])} | outcome
        corrected = first.setdefault((row["chain"], session), publication)
        if corrected != publication:
            day |= {"status": "CORRECTION", "corrects": corrected}
        else:
            day |= day_status(
                booked_us=None if row["booked_legacy"] else row["booked_us"],
                entry_open_us=target["entry_open_us"],
                reviewed_us=row["reviewed_us"],
                holding_end_open_us=row["horizon_us"],
                settled=outcome is not None,
            )
        chains.setdefault(row["chain"], []).append(day)
    return {
        "workspace": workspace,
        "known_seq": known,
        "records": [
            {"chain": chain, "days": days, "forward_periods": forward_periods(days)}
            for chain, days in chains.items()
        ],
        "disclosure": FORWARD_DISCLOSURE,
    }


def day_status(
    *,
    booked_us: int | None,
    entry_open_us: int,
    reviewed_us: int | None,
    holding_end_open_us: int,
    settled: bool,
) -> dict[str, str]:
    """A day's status from when the log knew its book (None: imported with no knowledge time) and
    its first review: forward only when both came before the outcome could be known, and settled;
    otherwise BACKFILLED with its reason, NO_REVIEW or OUTCOME_NOT_YET_SETTLED."""
    if booked_us is None or booked_us >= entry_open_us:
        return {"status": "BACKFILLED", "reason": "BOOK_RECORDED_AFTER_ENTRY_OPEN"}
    if reviewed_us is None:
        return {"status": "NO_REVIEW"}
    if reviewed_us >= holding_end_open_us:
        return {"status": "BACKFILLED", "reason": "REVIEW_RECORDED_AFTER_HOLDING_END_OPEN"}
    return {"status": "FORWARD" if settled else "OUTCOME_NOT_YET_SETTLED"}


def forward_periods(days: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Each unbroken run of forward days, its net returns linked geometrically per cost lane: a
    run breaks at any other day and at a session between two days, and a correction is passed
    over. Only a run held a year or more by its dates carries an annualized return (GIPS 2020,
    2.A: a period under a year is never annualized)."""
    runs: list[list[dict[str, Any]]] = []
    previous: dict[str, Any] | None = None
    for day in days:
        if day["status"] == "CORRECTION":
            continue
        if day["status"] != "FORWARD":
            previous = None
            continue
        if previous is None or previous["holding_end_session"] != day["entry_session"]:
            runs.append([])
        runs[-1].append(day)
        previous = day
    periods = []
    for run in runs:
        linked = {
            lane: math.prod(1.0 + day["net_returns"][lane] for day in run) - 1.0
            for lane in run[0]["net_returns"]
        }
        start, end = run[0]["entry_session"], run[-1]["holding_end_session"]
        period = {"start": start, "end": end, "sessions": len(run), "net_return": linked}
        if date.fromisoformat(end) >= _a_year_after(date.fromisoformat(start)):
            period["annualized_net_return"] = {
                lane: (1.0 + value) ** (YEAR_SESSIONS / len(run)) - 1.0
                for lane, value in linked.items()
            }
        periods.append(period)
    return periods


PUBLISHED_BEFORE_THE_RECORD: Final = "PUBLISHED_BEFORE_THE_RECORD_BEGAN"
"""A sealed day the log never recorded: its book was published before the record began."""


def with_sealed_days(
    logged: dict[str, Any],
    books: Sequence[dict[str, Any]],
    outcomes: dict[str, dict[str, Any]],
    reviews: Sequence[dict[str, Any]],
    cutoff_us: int | None = None,
) -> dict[str, Any]:
    """`logged` (`forward_record`) with every published book it does not hold, as its sealed
    files hold it by the times they claim, published by `cutoff_us` (every one when None).

    A book is its chain, publication, proposal, formation session and its published, entry
    open and holding-end open times (`*_us`); `outcomes` maps a proposal to its settlement
    (`settled_us`, sessions and returns) and `reviews` names each review's publication, review
    and `published_us`. Such a day is BACKFILLED (PUBLISHED_BEFORE_THE_RECORD_BEGAN): its own
    files say when it was published, the log does not. Its first review and its outcome come
    where they exist, each missing one named in `gaps`, and nothing is linked across it."""

    def held(us: int) -> bool:
        return cutoff_us is None or us <= cutoff_us

    first: dict[str, dict[str, Any]] = {}
    for review in sorted(reviews, key=lambda r: int(r["published_us"])):
        if held(review["published_us"]):
            first.setdefault(review["publication"], review)
    logged_books = {day["publication"] for r in logged["records"] for day in r["days"]}
    added: dict[str, list[dict[str, Any]]] = {}
    for book in books:
        if book["publication"] in logged_books or not held(book["published_us"]):
            continue
        day: dict[str, Any] = {
            "formation_session": book["formation_session"],
            "publication": book["publication"],
            "booked_at": _at(book["published_us"]),
            "entry_open_at": _at(book["entry_open_us"]),
            "holding_end_open_at": _at(book["holding_end_open_us"]),
            "review": None,
            "reviewed_at": None,
            "status": "BACKFILLED",
            "reason": PUBLISHED_BEFORE_THE_RECORD,
            "gaps": [],
        }
        review = first.get(book["publication"])
        if review is None:
            day["gaps"].append("NO_REVIEW")
        else:
            day |= {"review": review["review"], "reviewed_at": _at(review["published_us"])}
        outcome = outcomes.get(book["proposal"])
        if outcome is None or not held(outcome["settled_us"]):
            day["gaps"].append("OUTCOME_NOT_YET_SETTLED")
        else:
            settled = {k: v for k, v in outcome.items() if k != "settled_us"}
            day |= {"settled_at": _at(outcome["settled_us"])} | settled
        added.setdefault(book["chain"], []).append(day)
    records = {record["chain"]: record for record in logged["records"]}
    for chain, days in added.items():  # only a chain a sealed day joined is linked again
        held_days = records[chain]["days"] if chain in records else []
        joined = sorted([*held_days, *days], key=lambda day: day["formation_session"])
        records[chain] = {
            "chain": chain,
            "days": joined,
            "forward_periods": forward_periods(joined),
        }
    return {**logged, "records": [records[chain] for chain in sorted(records)]}


def _a_year_after(start: date) -> date:
    try:
        return start.replace(year=start.year + 1)
    except ValueError:  # 29 February: a year on ends the day before its next year's 1 March
        return start.replace(year=start.year + 1, day=start.day - 1)


def _at(us: int | None) -> str | None:
    return None if us is None else (_EPOCH + timedelta(microseconds=us)).isoformat()


_EPOCH: Final = datetime.fromtimestamp(0, UTC)


def _part(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """A bounded set: its newest rows, and how many older ones the bound left out."""
    total = rows[0]["total"] if rows else 0
    return {
        "items": [
            {
                k: v.isoformat() if isinstance(v, datetime) else v
                for k, v in r.items()
                if k != "total"
            }
            for r in rows
        ],
        "omitted": total - len(rows),
    }


BRIEF_BUDGET = 2000
"""A brief's default budget in tokens: about a page an agent reads before it registers a trial."""
BRIEF_BUDGETS = range(100, 32_001)
"""The budgets a brief may be given, in tokens."""
CHARS_PER_TOKEN = 4
"""The estimate a brief counts tokens by: about four characters of English text a token, the
providers' published rule of thumb. An estimate, so a budget bounds a brief to within it."""
_PART_ROWS = 500
"""The most rows each part reads before it is fitted; the budget, not this, bounds the brief."""


def brief(
    con: Any,
    *,
    goal: str,
    budget: int = BRIEF_BUDGET,
    cutoff_us: int | None = None,
    recorded: tuple[list[dict[str, Any]], int] | None = None,
    lessons: tuple[list[dict[str, Any]], int, int] | None = None,
) -> dict[str, Any]:
    """What an agent reads before new work on `goal`, as known at `cutoff_us`, fitted to
    `budget` tokens in priority order: the goal's current decision of each kind, newest first;
    then the `lessons` it may show (`lessons.for_opening`), how many it leaves out untested and how
    many as broken; then similar
    experiences, the other goals' trials of its newest trial's method (`experience_class` at
    width method), with their conclusions. Each item is taken whole while it fits and counted as
    omitted when it does not. Refused by name for a budget out of range or a goal the history
    did not hold then."""
    if budget not in BRIEF_BUDGETS:
        raise DataError(
            f"a brief's budget is {BRIEF_BUDGETS.start} to {BRIEF_BUDGETS.stop - 1} tokens",
            code="experience.brief_budget_invalid",
        )
    known = _known(con, cutoff_us)
    asked = {"goal": goal, "known": known}
    if not _rows(con, "SELECT 1 FROM log.goal WHERE goal_id = $goal AND set_seq <= $known", asked):
        raise DataError(
            f"goal {goal!r} is not in the Host's history as known then",
            code="experience.goal_unknown",
        )
    decisions = _rows(
        con,
        "SELECT e.subject_id AS decision_id, json_extract_string(e.attrs, '$.kind') AS kind,"
        " json_extract_string(e.attrs, '$.chosen') AS chosen,"
        " CAST(json_extract(e.attrs, '$.alternatives') AS VARCHAR) AS alternatives,"
        " x.text AS reasons, make_timestamptz(e.recorded_us) AS made_at FROM log.event e"
        " JOIN log.event_type_name k ON k.type = e.type AND k.named = 'decision.made'"
        " LEFT JOIN log.event_text x ON x.seq = e.seq"
        " WHERE json_extract_string(e.attrs, '$.goal_id') = $goal AND e.seq <= $known"
        " QUALIFY row_number() OVER (PARTITION BY kind ORDER BY e.seq DESC) = 1"
        " ORDER BY e.seq DESC LIMIT $rows",
        asked | {"rows": _PART_ROWS},
    )
    newest = _rows(
        con,
        "SELECT trial_id FROM class_member WHERE goal_id = $goal AND registered_seq <= $known"
        " ORDER BY registered_seq DESC LIMIT 1",
        asked,
    )
    similar: list[dict[str, Any]] = []
    if newest:  # the other goals' trials of its method, newest first, from the whole class
        _class_now(con, newest[0]["trial_id"], "method", known)
        try:
            members = _members(con, known, limit=_PART_ROWS, other_than=goal, newest=True)
        finally:
            con.execute("DROP TABLE IF EXISTS class_now")
        similar = [_experience(member) for member in members]
        _conclude(con, similar, known)
    reviews, reviews_found = recorded if recorded is not None else ([], 0)
    lessons_shown, untested, broken = lessons if lessons is not None else ([], 0, 0)
    used, parts = 0, []
    for name, items in (
        ("decisions", decisions),
        ("lessons", lessons_shown),
        ("experiences", [*reviews, *similar]),
    ):
        taken, omitted = [], 0
        for item in items:
            cost = _tokens(item)
            if used + cost <= budget:
                taken.append(item)
                used += cost
            else:
                omitted += 1
        if name == "experiences":
            omitted += reviews_found - len(reviews)
        if name == "lessons":
            omitted += untested
        parts.append({"part": name, "items": taken, "omitted": omitted})
    return {
        "goal": goal,
        "cutoff_us": cutoff_us,
        "known_seq": known,
        "budget": budget,
        "used": used,
        "parts": parts,
        "source_counts": {
            "decisions": len(decisions),
            "lessons": len(lessons_shown) + untested,
            "broken_lessons": broken,
            "similar_trials": len(similar),
            "recorded_experiences": reviews_found,
        },
    }


def _experience(member: dict[str, Any]) -> dict[str, Any]:
    """A class member as a brief shows it: what was tried, how it stood then, its measures."""
    measures = {
        f"{m['metric']}@{m['metric_version']}" + ("" if m["dims"] == "{}" else m["dims"]): m[
            "value"
        ]
        for m in member["measures"]
    }
    keep = ("trial_id", "goal_id", "workspace_id", "method", "method_version", "params")
    return {key: member[key] for key in keep} | {
        "state": member["state_then"],
        "measures": measures,
    }


def _conclude(con: Any, experiences: list[dict[str, Any]], known: int) -> None:
    """Each experience's conclusions known then, from the index."""
    found: dict[str, list[str]] = {}
    for row in _rows(
        con,
        "SELECT subject_id, text FROM note_index WHERE kind = 'conclusion.drawn'"
        " AND subject_kind = 'trial' AND list_contains($trials, subject_id)"
        " AND seq <= $known AND text IS NOT NULL ORDER BY seq",
        {"trials": [e["trial_id"] for e in experiences], "known": known},
    ):
        found.setdefault(row["subject_id"], []).append(row["text"])
    for experience in experiences:
        experience["conclusions"] = found.get(experience["trial_id"], [])


def _tokens(item: dict[str, Any]) -> int:
    """An item's cost in the budget: its JSON's characters over `CHARS_PER_TOKEN`, rounded up."""
    return -(-len(json.dumps(item, default=str)) // CHARS_PER_TOKEN)


_SERIES = (  # each member's newest return series known then, one row per month
    "SELECT trial_id, registered_seq, unnest(CAST(j->'$.months' AS VARCHAR[])) AS month,"
    " unnest(CAST(j->'$.returns' AS DOUBLE[])) AS r FROM ("
    " SELECT c.trial_id, c.registered_seq, CAST(decode(b.body) AS JSON) AS j FROM class_now c"
    " JOIN log.artifact a ON a.trial_id = c.trial_id AND a.produced_seq <= $known"
    " JOIN log.definition_name tn ON tn.definition_id = a.type_id AND tn.family = 'artifact_type'"
    " AND tn.name = $type JOIN log.artifact_body b ON b.artifact_id = a.artifact_id"
    " QUALIFY row_number() OVER (PARTITION BY c.trial_id ORDER BY a.produced_seq DESC) = 1)"
)


def _effective_n(con: Any, known: int) -> dict[str, Any]:
    """The class's effective number of independent trials (return_series.effective_n): M members
    with a kept series, their mean pairwise correlation over common months estimated on the
    newest `return_series.SAMPLE` of them, pairs under `MIN_OVERLAP` common months left out."""
    found = _rows(
        con,
        f"WITH s AS ({_SERIES}),"
        " sample AS (SELECT * FROM s WHERE trial_id IN (SELECT trial_id FROM s GROUP BY trial_id"
        " ORDER BY max(registered_seq) DESC, trial_id LIMIT $sample)),"
        " pairs AS (SELECT corr(x.r, y.r) AS rho FROM sample x JOIN sample y"
        " ON x.month = y.month AND x.trial_id < y.trial_id GROUP BY x.trial_id, y.trial_id"
        " HAVING count(*) >= $overlap)"
        " SELECT (SELECT count(DISTINCT trial_id) FROM s) AS members_with_series,"
        " count(rho) AS pairs, avg(rho) AS mean_correlation FROM pairs WHERE isfinite(rho)",
        {
            "known": known,
            "type": return_series.TYPE,
            "sample": return_series.SAMPLE,
            "overlap": return_series.MIN_OVERLAP,
        },
    )[0]
    members = int(found["members_with_series"])
    return found | {
        "n": return_series.effective_n(found["mean_correlation"], members),
        "sample": min(members, return_series.SAMPLE),
        "min_overlap_months": return_series.MIN_OVERLAP,
        "method": return_series.METHOD,
    }


def _rows(con: Any, sql: str, parameters: Any = ()) -> list[dict[str, Any]]:
    result = con.execute(sql, parameters)
    names = [column[0] for column in result.description]
    return [dict(zip(names, row, strict=True)) for row in result.fetchall()]


def compare(con: sqlite3.Connection, a: str, b: str) -> list[dict[str, Any]]:
    """Two artifacts by their measures, bodies present or not. A version both hold compares
    directly; with none shared, a's newest version is converted to b's when every version between
    them is equal or convertible; otherwise each version is its own row, never merged."""
    sides: dict[str, dict[tuple[str, str], dict[int, float | None]]] = {"a": {}, "b": {}}
    for side, artifact in (("a", a), ("b", b)):
        rows = con.execute(
            "SELECT l.name, m.metric_version, m.dims, m.value FROM measure m"
            " JOIN definition_lineage l ON l.definition_id = m.metric_id WHERE m.artifact_id = ?",
            (artifact,),
        )
        for metric, version, dims, value in rows:
            sides[side].setdefault((metric, dims), {})[version] = value
    out: list[dict[str, Any]] = []
    for key in sorted(set(sides["a"]) | set(sides["b"])):
        out += _compare_metric(con, key, sides["a"].get(key, {}), sides["b"].get(key, {}))
    return out


def _compare_metric(
    con: sqlite3.Connection,
    key: tuple[str, str],
    a: dict[int, float | None],
    b: dict[int, float | None],
) -> list[dict[str, Any]]:
    metric, dims = key
    bridge = None if (set(a) & set(b)) or not a or not b else _bridge(con, metric, max(a), max(b))
    if bridge is None:
        versions = sorted(set(a) | set(b))
        return [_compared(con, metric, v, dims, a.get(v), b.get(v), v) for v in versions]
    scale, offset = bridge
    va, vb = max(a), max(b)
    value = a[va]
    converted = None if value is None else scale * value + offset
    return [_compared(con, metric, vb, dims, converted, b[vb], va)]


def _definition(con: sqlite3.Connection, metric: str, version: int) -> Any:
    return con.execute(
        "SELECT relation, conversion FROM definition"
        " WHERE family = 'metric' AND name = ? AND version = ?",
        (metric, version),
    ).fetchone()


def _compared(
    con: sqlite3.Connection,
    metric: str,
    version: int,
    dims: str,
    va: float | None,
    vb: float | None,
    a_version: int,
) -> dict[str, Any]:
    found = _definition(con, metric, version)
    return {
        "metric": metric,
        "version": version,
        "dims": dims,
        "a": va,
        "b": vb,
        "diff": vb - va if va is not None and vb is not None else None,
        "a_version": a_version,
        "relation": found[0] if found else None,
        "conversion": found[1] if found else None,
    }


def _bridge(con: sqlite3.Connection, metric: str, src: int, dst: int) -> tuple[float, float] | None:
    """The affine map from version `src`'s values to `dst`'s, or None past a non-comparable step."""
    scale, offset = 1.0, 0.0
    for version in range(min(src, dst) + 1, max(src, dst) + 1):
        found = _definition(con, metric, version)
        if found is None or found[0] not in ("equal", "convertible"):
            return None
        step = json.loads(found[1]) if found[0] == "convertible" else {"scale": 1.0, "offset": 0.0}
        scale, offset = step["scale"] * scale, step["scale"] * offset + step["offset"]
    return (scale, offset) if src <= dst else (1 / scale, -offset / scale)


if __name__ == "__main__":
    # The reading process's entry: the product's DuckDB driver, installed in the storage port.
    from alphalattice.control.workspace_runtime import reader_threads
    from alphalattice.kernel import storage

    storage.install_driver(reader_threads.DRIVER)
    _, held_root, *asked = sys.argv
    into = Path(asked[1]) if asked[1:] else None
    what = {"statements": asked[:1] == [STATEMENTS], "file": asked == [FILE]}
    serve(Path(held_root), sys.stdin.buffer, sys.stdout.buffer, taken=into, **what)  # noqa: TID251  # answer pipe
