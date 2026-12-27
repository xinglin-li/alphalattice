"""One run of a data source, and the rows it brings.

A run is the same on every road: the guarded child calls `fetch(ask, get)`, this Host answers each
`get` (`source_run.SourceRun`), and the rows are checked against what was asked before anything
takes them. What a run brings is one of the workspace's kept files, which names its source, the
source's fingerprint, what was asked and when.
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
from alphalattice.control.task_control.source_run import (
    Answers,
    Live,
    SourceRun,
    Spent,
    refused,
)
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

KEPT: Final = "source-rows"
"""The folder of the workspace's kept files that a source's rows are under."""
_META: Final = b"alphalattice.source"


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
    absent: tuple[str, ...]
    """The names asked for that the source gave no row of."""
    run: SourceRun
    guarded: GuardedRun
    staged: bytes
    """The file its child staged, as it wrote it."""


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
            raise _in_its_authors_words(error, source) from error
        finally:
            answering.close()
        table, staged = _staged_rows(staging, guarded.staged, source)
    checked = _checked(table, source, ask, now())
    asked = pa.array(ask.names)
    there = pc.is_in(asked, value_set=pc.unique(checked.column("name")))
    absent = tuple(asked.filter(pc.invert(there)).to_numpy(zero_copy_only=False))
    return Brought(checked, absent, run, guarded, staged)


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


def _in_its_authors_words(error: StagingRefused, source: DataSource) -> StagingRefused:
    """A guarded run's refusal as a source's author can act on it: they never wrote a lease."""
    if error.code == "task_control.plugin_lease_timeout":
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
        TYPES,
        read_rows,
    )

    columns = source.columns(source.serves)
    if source.actions == "apart":
        columns |= source.columns("actions")
    schema = pa.schema([(name, TYPES[kind]) for name, kind in columns.items()])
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


def _checked(table: pa.Table, source: DataSource, ask: Ask, now: datetime) -> pa.Table:
    """The rows with the two columns the Host adds, `public` and `unfinished`; a row that was not
    asked for, one given twice, or a value public before its day is refused by name."""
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
    if source.public_on == "field":
        public = table.column("public")
        early = pc.or_kleene(pc.is_null(public), pc.less(public, days))
        if (wrong := table.filter(early)).num_rows:
            name, day = wrong.column("name")[0].as_py(), wrong.column("day")[0].as_py()
            raise _invalid(f"{name}'s value of {day} is public before that day, or on none")
    else:
        after = 0 if source.public_on == "close" else source.public_on
        public = pc.add(days.cast(pa.int32()), pa.scalar(after, pa.int32())).cast(pa.date32())
        table = table.append_column("public", public)
    keys = ["name", "day", *(["public"] if source.public_on == "field" else [])]
    counts = table.group_by(keys).aggregate([([], "count_all")])
    if (twice := counts.filter(pc.greater(counts.column("count_all"), 1))).num_rows:
        name, day = twice.column("name")[0].as_py(), twice.column("day")[0].as_py()
        raise _invalid(f"{name} on {day} is given twice")
    unfinished = pa.nulls(table.num_rows, pa.bool_()).fill_null(False)
    if source.market is not None:
        calendar = market_calendar(source)
        ahead = calendar.closes.index[calendar.closes > now].to_numpy().astype("datetime64[D]")
        unfinished = pc.or_(
            pc.greater(days, pa.scalar(now.date())), pc.is_in(days, value_set=pa.array(ahead))
        )
    return table.append_column("unfinished", unfinished)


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
        The kept file and how many rows it has, the first few by column, the names it held none
        of, the source and its fingerprint, and, for prices with no splits told, what that means.
    """
    from alphalattice.foundation.data_layer import arrays, history  # lazy: a source's run

    source, name, now = declaration(verified), verified.spec.plugin_id, utc_now()
    if source.library is not None:
        from alphalattice.control.task_control import (  # lazy: a source that a library asks
            library_environment,
        )

        library_environment.use(source.library, workspace, name)
    brought = bring(workspace, verified, invocation, allowed=allowed)
    fingerprint = verified.spec.code_role_hash
    told = {"source": name, "fingerprint": fingerprint, "brought_at": now.isoformat()}
    about = told | {"asked": _params(invocation), "declared": source.model_dump(mode="json")}
    table = brought.table.replace_schema_metadata({_META: json.dumps(about)})
    file = f"{KEPT}/{name}/{blake3_hex(fingerprint)}/{now:%Y-%m-%d}.{uuid7()}.parquet"
    body = arrays.parquet_bytes(table)
    with execution_publication():  # a run stopped since its child ended keeps nothing
        history.keep_workspace_file(held, file, body)
    few = table.slice(0, 3)
    first = {
        name: [None if one != one else one for one in few.column(name).to_numpy().tolist()]
        for name in few.column_names  # NaN alone is not equal to itself
    }
    answer = {
        "file": file,
        "rows": table.num_rows,
        "first": json.loads(json.dumps(first, default=str)),
        "absent": list(brought.absent),
        "requests": brought.run.requests,
        "bytes": brought.run.received,
        **told,
    }
    return answer | ({"for_looking_only": _LOOKING_ONLY} if source.looking_only else {})


_LOOKING_ONLY: Final = (
    "this source tells no splits or dividends, so a split in these prices reads as a fall: look "
    "at them, and compute no return from them"
)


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
