"""One run of a data source, and the rows it brings.

A run is the same on every road: the guarded child calls `fetch(ask, get)`, this Host answers each
`get` (`source_run.SourceRun`), and rows nobody asked for end it before anything takes them. Then
they fill the form of their kind (`source_forms`), whose check is the only one. Each form a run
fills is one of the workspace's kept files, which names its source, the source's fingerprint, what
was asked and when; a kind no form describes is kept in its own columns.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from importlib import import_module
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, Protocol
from uuid import uuid4, uuid7

from alphalattice.capabilities.data.calendar import exchange_calendar
from alphalattice.control.task_control.plugin_staging import (
    StagingRefused,
    check_plugin_input,
    staging_folder,
)
from alphalattice.control.task_control.source_forms import (
    DIVIDEND,
    PRICE,
    SERIES,
    SPLIT,
    Filled,
    filled,
    fills_a_form,
)
from alphalattice.control.task_control.source_run import (
    Answers,
    Live,
    OwnFile,
    SourceRun,
    Spent,
    database_limit_refused,
    refused,
)
from alphalattice.foundation.data_layer.source_tables import FOLDER as KEPT
from alphalattice.foundation.data_layer.source_tables import META, account
from alphalattice.kernel.clock import utc_now
from alphalattice.kernel.config import current as process_config
from alphalattice.kernel.egress import SentKey
from alphalattice.kernel.execution import execution_publication
from alphalattice.kernel.identity import blake3_from_hex, blake3_hex
from alphalattice.protocols.plugin_contract import (
    ActionInvocation,
    ActionSpec,
    CatalogRead,
    ExecutionContext,
)
from alphalattice.protocols.plugin_contract.data_source import (
    ROWS,
    Ask,
    DataSource,
    key_variable,
)

if TYPE_CHECKING:
    import pyarrow as pa

    from alphalattice.control.task_control.plugin_child import GuardedRun

_OWN: Final = "own"
"""What a kept file is named by in place of a form, where its rows fill none."""
KINDS: Final = {
    PRICE: "prices",
    SPLIT: "actions",
    DIVIDEND: "actions",
    SERIES: "series",
    _OWN: "own",
}
"""The kind of rows each kept form holds, in the order a page lists them."""


class SourcePlugin(Protocol):
    """A data source's verified closure, as the plugin registry gives it."""

    @property
    def spec(self) -> ActionSpec:
        """What the Host holds it to."""
        ...

    @property
    def entry(self) -> str:
        """Its module and function."""
        ...

    @property
    def sources(self) -> Mapping[str, bytes]:
        """Its files' bytes."""
        ...

    @property
    def source(self) -> DataSource | None:
        """What it declares."""
        ...


def declaration(plugin: SourcePlugin) -> DataSource:
    """What a data source declares."""
    if plugin.source is None:
        raise TypeError(f"{plugin.spec.plugin_id} is no source of data")
    return plugin.source


def asking(verified: SourcePlugin, params: Mapping[str, Any]) -> ActionInvocation:
    """One question to a source, checked and keyed once: what every road then runs.

    Args:
        verified: The source's closure.
        params: What is asked, as `data_source.INPUT_SCHEMA` has it.
    """
    invocation: ActionInvocation = verified.spec.invoke(
        params, CatalogRead(snapshot_id="source", input_versions={})
    )
    check_plugin_input(invocation, verified.spec)
    return invocation


def _closed() -> bool:
    """The network where nobody says that it is open."""
    return False


@dataclass(frozen=True, slots=True)
class Brought:
    """One run's checked rows."""

    table: pa.Table
    """Its rows as the source gave them, under our names."""
    filled: Filled
    """The same in the forms of their kind, and what no form took."""
    absent: tuple[str, ...]
    """The names asked for that the source gave no row of."""
    run: SourceRun
    guarded: GuardedRun
    staged: bytes
    """The file its child staged, as it wrote it."""
    market: str | None
    """The calendar of the forms filled by these rows."""


def bring(
    folder: Path,
    verified: SourcePlugin,
    invocation: ActionInvocation,
    *,
    allowed: Callable[[], bool] = _closed,
    answers: Callable[[SentKey | None], Answers] | None = None,
    record: list[dict[str, Any]] | None = None,
    now: Callable[[], datetime] = utc_now,
    started: Callable[[], None] | None = None,
) -> Brought:
    """Run a source once and check its rows against what was asked.

    Args:
        folder: Where its staging folder is made, removed when it ends.
        verified: The source's closure.
        invocation: What is asked (`asking`).
        allowed: Whether the network is open, asked as each request leaves.
        answers: What answers in place of the real addresses.
        record: Where each answer is kept for a recording.
        now: The clock that says whether the newest day has ended.
        started: Called once its guarded child runs.

    Raises:
        StagingRefused: whatever ended it, by name.
    """
    import pyarrow as pa  # lazy: a run's rows
    import pyarrow.compute as pc  # lazy: a run's rows

    from alphalattice.control.task_control.plugin_child import (  # lazy: a run
        GuardedPlugin,
    )

    source = declaration(verified)
    if source.market is not None:
        market_calendar(source)  # one nobody knows is refused before anything is asked
    ask = Ask.model_validate_json(json.dumps(_params(invocation)))
    key = None if answers is not None else person_key(source)
    invocation_id = uuid4()
    with staging_folder(folder, f"staging/plugin-runs/{invocation_id}") as staging:
        spent = Spent(source.limits)
        if answers is not None:
            answering = answers(key)
        elif source.database is not None:
            from alphalattice.control.task_control.database_run import (  # lazy: database runs
                DatabaseRead,
            )

            zone = source.zone if source.market is None else str(market_calendar(source).tz)
            answering = DatabaseRead(source, ask, folder, allowed, zone)
        elif source.file is not None:
            answering = OwnFile(source.file)
        elif source.library is not None:
            answering = _library(verified.spec.plugin_id, source, folder, allowed, spent, key)
        else:
            answering = Live(verified.spec.plugin_id, source, key, allowed)
        run = SourceRun(source, staging, answering, key, record, spent)
        context = ExecutionContext(
            invocation_id=invocation_id,
            catalog_snapshot_id=invocation.catalog_snapshot_id,
            readonly_data_root=staging,
            staging_dir=staging,
            lease=verified.spec.lease,
        )
        try:
            guarded = GuardedPlugin(
                verified.entry, verified.sources, invocation, source=run
            ).guarded(context, started)
        except StagingRefused as error:
            told = _in_its_authors_words(error, source, getattr(answering, "rows_received", 0))
            if source.database is not None:
                told = StagingRefused(
                    told.code, f"{verified.spec.plugin_id}: {told.next_step}", told.refusals
                )
            raise told from error
        finally:
            answering.close()
        table, staged = _staged_rows(staging, guarded.staged, source)
    _require_asked(table, ask)
    calendar = None if source.market is None else market_calendar(source)
    found = filled(
        source, verified.spec.plugin_id, table, calendar, read_at=now(), run=str(invocation_id)
    )
    if not fills_a_form(source):
        table = _as_it_came(table, source)
    asked = pa.array(ask.names)
    there = pc.is_in(asked, value_set=pc.unique(table.column("name")))
    absent = tuple(asked.filter(pc.invert(there)).to_numpy(zero_copy_only=False))
    return Brought(
        table, found, absent, run, guarded, staged, None if calendar is None else str(calendar.name)
    )


def _library(
    name: str,
    source: DataSource,
    folder: Path,
    allowed: Callable[[], bool],
    spent: Spent,
    key: SentKey | None,
) -> Answers:
    """What asks a source's library, in the environment the person said yes to."""
    from alphalattice.control.task_control import (  # lazy: a source that a library asks
        library_environment,
        library_run,
    )

    assert source.library is not None
    python = library_environment.python_of(source.library)
    asked: Answers = library_run.Library(name, source, python, folder, allowed, spent, key)
    return asked


def _params(invocation: ActionInvocation) -> dict[str, Any]:
    """What an invocation asks, as JSON has it."""
    asked: dict[str, Any] = invocation.model_dump(mode="json")["params"]
    return asked


SAID: Final = {
    "task_control.plugin_network_refused": "ask through `get`, which `fetch` is handed",
    "task_control.plugin_lease_memory": "read less at a time: fewer names or days, smaller pages",
}
"""What a source's author changes where another plugin's would change its lease."""


def _in_its_authors_words(
    error: StagingRefused, source: DataSource, received: int = 0
) -> StagingRefused:
    """A guarded run's refusal as a source's author can act on it: they never wrote a lease."""
    if error.code == "task_control.plugin_lease_timeout":
        if source.database is not None:
            return database_limit_refused("seconds", source.limits.seconds, received)
        return refused(
            "task_control.source_limit_reached",
            f"it took more than {source.limits.seconds} seconds",
        )
    if error.code in SAID:
        what = error.next_step.rpartition("; ")[0]
        return StagingRefused(error.code, f"{what}; {SAID[error.code]}", error.refusals)
    return error


SHORTEST_KEY: Final = 8
"""A key is taken out of every answer by its value, so one a figure or a word could spell would
change what the source said."""


def person_key(source: DataSource) -> SentKey | None:
    """The person's key for the one host it goes to, for the send alone: they said where it may go
    by the variable they set, which is that host's and never the source's to name."""
    if source.key is None or source.key_host is None:
        return None
    host, variable = source.key_host, key_variable(source.key_host)
    secret = process_config().secret(variable)
    held = 0 if secret is None else len(secret.reveal().strip())
    if secret is None or held < SHORTEST_KEY:
        found = "is not set" if not held else f"holds fewer than {SHORTEST_KEY} characters"
        raise refused(
            "task_control.source_key_absent", f"{variable}, the key that goes to {host}, {found}"
        )
    return SentKey(secret, host, source.key.name, source.key.location)


def _staged_rows(
    staging: Path, answered: Mapping[str, Any] | None, source: DataSource
) -> tuple[pa.Table, bytes]:
    """The one file the child staged, its columns and count the ones it answered."""
    import pyarrow as pa  # lazy: a run's rows

    from alphalattice.control.task_control.source_child import (  # lazy: a run's rows
        read_rows,
        staged_schema,
    )

    schema = staged_schema(source)
    path = staging / ROWS
    entries = {entry.name for entry in staging.iterdir()}
    if entries != {ROWS} or path.is_symlink() or not path.is_file() or path.lstat().st_nlink > 1:
        raise _invalid(f"it staged {sorted(entries)}, not {ROWS} alone")
    staged = path.read_bytes()
    try:
        table = read_rows(staged)
    except (OSError, pa.ArrowInvalid) as error:
        raise _invalid(f"{ROWS} cannot be read") from error
    if not table.schema.equals(schema) or answered != {"file": ROWS, "rows": table.num_rows}:
        raise _invalid(f"{ROWS} is not the rows it answered")
    return table, staged


def _invalid(what: str) -> StagingRefused:
    from alphalattice.control.task_control.plugin_child import NEXT  # lazy: a refused run

    code = "task_control.source_rows_invalid"
    return StagingRefused(code, f"{what}; {NEXT[code]}")


def _require_asked(table: pa.Table, ask: Ask) -> None:
    """Refuse a run that brings a row nobody asked for, by its name and day."""
    import pyarrow as pa  # lazy: a run's rows
    import pyarrow.compute as pc  # lazy: a run's rows

    names, days = table.column("name"), table.column("day")
    outside = pc.or_(
        pc.invert(pc.is_in(names, value_set=pa.array(ask.names))),
        pc.or_(pc.less(days, pa.scalar(ask.first_day)), pc.greater(days, pa.scalar(ask.last_day))),
    )
    if (wrong := table.filter(outside)).num_rows:
        name, day = wrong.column("name")[0].as_py(), wrong.column("day")[0].as_py()
        raise refused("task_control.source_row_not_asked", f"{name} on {day}")


def _as_it_came(table: pa.Table, source: DataSource) -> pa.Table:
    """A series no form describes, with the day each value was public; one given twice, or public
    before its day, is refused by name."""
    import pyarrow as pa  # lazy: a run's rows
    import pyarrow.compute as pc  # lazy: a run's rows

    days = table.column("day")
    if source.public_on == "field":
        said = pc.utf8_slice_codeunits(table.column("public"), 0, 10).cast(pa.date32())
        table = table.set_column(table.column_names.index("public"), "public", said)
        if (wrong := table.filter(pc.less(said, days))).num_rows:
            name, day = wrong.column("name")[0].as_py(), wrong.column("day")[0].as_py()
            raise _invalid(f"{name}'s value of {day} is public before that day")
    else:
        assert isinstance(source.public_on, int)
        public = pc.add(days.cast(pa.int32()), pa.scalar(source.public_on, pa.int32()))
        table = table.append_column("public", public.cast(pa.date32()))
    counts = table.group_by(["name", "day", "public"]).aggregate([([], "count_all")])
    if (twice := counts.filter(pc.greater(counts.column("count_all"), 1))).num_rows:
        name, day = twice.column("name")[0].as_py(), twice.column("day")[0].as_py()
        raise _invalid(f"{name} on {day} is given twice")
    return table


def market_calendar(source: DataSource) -> Any:
    """The sessions of the source's market, from the first its calendar knows.

    Raises:
        StagingRefused: `task_control.source_market_unknown` for a code no calendar has.
    """
    assert source.market is not None
    code = source.market.calendar
    calendars = import_module("exchange_calendars")  # lazy: a priced source's sessions
    try:
        return exchange_calendar(code)
    except calendars.errors.InvalidCalendarName as error:
        raise refused("task_control.source_market_unknown", code) from error
    except ValueError:  # its own first day is after the one our calendars start on
        return calendars.get_calendar(code)


def run_source(
    workspace: Path,
    held: str,
    verified: SourcePlugin,
    invocation: ActionInvocation,
    *,
    allowed: Callable[[], bool],
) -> dict[str, Any]:
    """Ask a source on the person's behalf and keep what it brings.

    Args:
        workspace: Its folder, whose staging folder the run uses.
        held: The workspace's id, whose kept files the rows go to.
        verified: The source's closure.
        invocation: What is asked (`asking`).
        allowed: Whether the network is open, asked as each request leaves.

    Returns:
        Each kept table: its kind, its file, how many rows it has and the SELECT that reads it;
        the first few rows by column, the rows no form took and why, the names it held none of,
        the source and its fingerprint, and, for prices with no splits told, what that means.
    """
    import pyarrow as pa  # lazy: a source's run
    import pyarrow.compute as pc  # lazy: as above

    from alphalattice.foundation.data_layer import arrays, history  # lazy: as above

    source, name, now = declaration(verified), verified.spec.plugin_id, utc_now()
    if source.library is not None or (source.database is not None and source.asks_network):
        from alphalattice.control.task_control import (  # lazy: a source with its own packages
            library_environment,
        )

        library = library_environment.for_source(source)
        assert library is not None
        library_environment.use(library, workspace, name)
    brought = bring(workspace, verified, invocation, allowed=allowed)
    fingerprint = verified.spec.code_role_hash
    told = {"source": name, "fingerprint": fingerprint, "brought_at": now.isoformat()}
    declared = source.model_dump(mode="json", exclude={"database"})
    whose = source.whose
    if source.database is not None:
        declared["database"] = {"engine": source.database.engine}
        whose = name
    about = told | {"asked": _params(invocation), "declared": declared, "whose": whose}
    tables = brought.filled.tables if fills_a_form(source) else {"": brought.table}
    folder, kept, bodies = f"{KEPT}/{name}/{blake3_hex(fingerprint)}", [], {}
    unfilled = ()
    if source.serves == "prices":
        forms = (PRICE,) if source.actions == "none" else (PRICE, SPLIT, DIVIDEND)
        unfilled = tuple(form for form in forms if form not in tables)
        about |= {
            "market": brought.market,
            "refused": sorted({f"{one['name']}/{one['day']}" for one in brought.filled.refused}),
        }
        if not tables:
            file = f"{folder}/{now:%Y-%m-%d}.{uuid7()}.{PRICE}.none.parquet"
            empty = pa.table({"source_id": pa.array([], pa.string())})
            account = about | {
                "form": PRICE,
                "empty": True,
                "unfilled": unfilled,
            }
            bodies[file] = arrays.parquet_bytes(
                empty.replace_schema_metadata({META: json.dumps(account)})
            )
    for index, (form, table) in enumerate(tables.items()):
        last = str(pc.max(table.column("date" if form else "day")))
        reading: dict[str, Any] = {"unfilled": unfilled} if unfilled and index == 0 else {}
        meta = json.dumps(about | {"form": form} | reading)
        file = f"{folder}/{now:%Y-%m-%d}.{uuid7()}.{form or _OWN}.{last}.parquet"
        bodies[file] = arrays.parquet_bytes(table.replace_schema_metadata({META: meta}))
        read = f"SELECT * FROM {READ_BY[form]} WHERE source = '{name}'"
        kept.append({"kind": form or None, "file": file, "rows": table.num_rows, "ask": read})
    with execution_publication():  # a run stopped since its child ended keeps nothing of it
        history.keep_workspace_files(held, bodies)
    few = brought.table.slice(0, 3)
    first = {
        name: [None if one != one else one for one in few.column(name).to_numpy().tolist()]
        for name in few.column_names  # NaN alone is not equal to itself
        if not name.startswith("beside")
    }
    answer = {
        "kept": kept,
        "rows": brought.table.num_rows,
        **brought.filled.left_out(),
        "first": json.loads(json.dumps(first, default=str)),
        "absent": list(brought.absent),
        "requests": brought.run.requests,
        "bytes": brought.run.received,
        **told,
    }
    if not fills_a_form(source):
        answer["in_its_own_columns"] = _OWN_COLUMNS
    return answer | ({"for_looking_only": _LOOKING_ONLY} if source.looking_only else {})


READ_BY: Final = {
    PRICE: "source_price",
    SPLIT: "source_price",
    DIVIDEND: "source_price",
    SERIES: "source_value",
    "": "source_row",
}
"""The view a question reads each kept form by, and the rows that filled none."""
_OWN_COLUMNS: Final = (
    "no form describes these rows as they are declared, so they stand in the source's own columns; "
    "declare what they count in `unit` and they stand beside every other series"
)
_LOOKING_ONLY: Final = (
    "this source tells no splits or dividends, so a split in these prices reads as a fall: look "
    "at them, and compute no return from them"
)


def kept_tables(held: str) -> list[dict[str, str | None]]:
    """Each kind of rows each source has brought, by kind.

    Args:
        held: The workspace's id.

    Returns:
        One entry a kind and source: the `source`, its `kind`, `whose` the rows are and the last
        day they go to (`through`); the two are None for rows kept before a file said them.
    """
    from alphalattice.foundation.data_layer import history  # lazy: a listing

    ends: dict[tuple[str, str], str] = {}
    newest: dict[str, str] = {}
    for file in history.kept_files_held(held):
        folder, _, rest = file.partition("/")
        if folder == KEPT:
            name, _, run = rest.split("/")
            said = run.split(".")
            kind, end = (KINDS.get(said[2], "own"), said[3]) if len(said) > 3 else ("own", "")
            ends[kind, name] = max(end, ends.get((kind, name), ""))
            newest[name] = file
    whose = {}
    for name, file in newest.items():
        body = history.read_kept_file(held, file)
        whose[name] = None if body is None else account(body).get("whose")
    order = [*dict.fromkeys(KINDS.values())]
    return [
        {"source": name, "kind": kind, "whose": whose[name], "through": end or None}
        for (kind, name), end in sorted(ends.items(), key=lambda one: (order.index(one[0][0]), one))
    ]


def kept_rows(
    held: str, current: Mapping[str, str], lapsed: Mapping[tuple[str, str], str]
) -> list[dict[str, Any]]:
    """What each source has brought, whether or not it is still there.

    Args:
        held: The workspace's id.
        current: The fingerprint of each source that is enabled now, by its name.
        lapsed: When the person's yes to a name and fingerprint lapsed, where one did.

    Returns:
        One entry a source and fingerprint: how many files, the last day it brought one, and
        whether it is kept up, with the day its yes lapsed where that is on record.
    """
    from alphalattice.foundation.data_layer import history  # lazy: a listing

    days: dict[tuple[str, str], list[str]] = {}
    for file in history.kept_files_held(held):
        folder, _, rest = file.partition("/")
        if folder == KEPT:
            name, code, run = rest.split("/")
            days.setdefault((name, code), []).append(run.partition(".")[0])
    found = []
    for (name, code), brought in sorted(days.items()):
        fingerprint, last = blake3_from_hex(code), max(brought)
        kept_up, since = current.get(name) == fingerprint, lapsed.get((name, fingerprint), "")
        found.append(
            {
                "source": name,
                "fingerprint": fingerprint,
                "files": len(brought),
                "last_brought": last,
                "kept_up": kept_up,
                **({} if kept_up or since[:10] < last else {"not_kept_up_since": since[:10]}),
            }
        )
    return found
