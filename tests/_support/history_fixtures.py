"""The Host's history for tests that build a workspace's activity without a Host."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from time import monotonic
from typing import Any
from uuid import uuid4

import pytest

from alphalattice.foundation.data_layer import history, reading
from alphalattice.foundation.data_layer.history_file_tries import FileEntry
from alphalattice.foundation.data_layer.log import HostLog
from alphalattice.foundation.data_layer.root import duckdb_session, enable_catalog_wal
from alphalattice.foundation.data_layer.store import StorePort
from alphalattice.kernel.execution import execution_port
from devtools.testing.lock_order import recorded_apart

FILE_ENTRY = FileEntry(
    file="blake3:momentum",
    judge=1,
    costs={"bps_per_side": 5},
    window={
        "cutoff_us": 1_766_178_000_000_000,
        "universe": "nasdaq-100",
        "valid_from": "2016-01-04",
        "valid_to": "2025-12-19",
    },
    closes_us=1_766_178_000_000_000,
    idea="Past winners keep rising for a month.",
    label="momentum",
    chance=0.3,
    product_version="0.3.1",
)
"""A strategy file's entry in its whole form, for a test to vary."""


class _FixtureStore(StorePort):
    """The fixture holds its private DuckDB session while the writer uses its cursor."""

    session: Any

    def close(self) -> None:
        """Release the writer and its owning test session in order."""
        try:
            super().close()
        finally:
            self.session.close()


def open_store_fixture(root: Path, log: HostLog) -> StorePort:
    """Open the fixture's writer on an explicit data-layer session."""
    if (root / "machine" / "catalog.sqlite").is_file():
        enable_catalog_wal(root)
    owner = duckdb_session(root)
    assert owner is not None
    try:
        port = _FixtureStore.open(root, log, owner=owner)
    except BaseException:
        owner.close()
        raise
    assert isinstance(port, _FixtureStore)
    port.session = owner
    return port


@contextmanager
def read_apart(port: StorePort) -> Iterator[Any]:
    """The reading views once `port` and its log are closed, as the process that answers questions
    has them. The two never stand in one process: the views attach the log with a second SQLite
    library, whose open and close can cut the log's shared memory under its writer, and macOS
    ends the process for that."""
    port.close()
    port.log.close()
    with closing(reading.reading_session(port.root)) as session:
        yield session


class _StatementConnection(sqlite3.Connection):
    """Keep each execute call made by the owner, before SQLite runs any triggers."""

    statements: list[str] | None = None

    def execute(self, sql, parameters=(), /):
        if self.statements is not None:
            self.statements.append(sql)
        return super().execute(sql, parameters)

    def executemany(self, sql, parameters, /):
        if self.statements is None:
            return super().executemany(sql, parameters)

        def counted():
            for values in parameters:
                self.statements.append(sql)
                yield values

        return super().executemany(sql, counted())


@contextmanager
def observe_log_open(root: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Use the SQLite factory for the fixture root's serving connection only."""
    connect = sqlite3.connect
    log_path = root / "machine" / "log.sqlite"

    def observed(database, *args, **kwargs):
        if Path(database) == log_path and kwargs.get("check_same_thread") is False:
            kwargs["factory"] = _StatementConnection
        return connect(database, *args, **kwargs)

    with monkeypatch.context() as scope:
        scope.setattr(sqlite3, "connect", observed)
        yield


@contextmanager
def log_statements(log: HostLog) -> Iterator[list[str]]:
    """Read the fixture connection's top-level calls with multiplicity."""
    with recorded_apart(), log.reading() as connection:  # held over whole writes, as no Host does
        assert isinstance(connection, _StatementConnection)
        statements: list[str] = []
        connection.statements = statements
        try:
            yield statements
        finally:
            connection.statements = None


@contextmanager
def workspace_recorded(workspace_id: str, folder: Path) -> Iterator[None]:
    """Open this process's history for a workspace as its Host opens it, so what is kept has a
    holder. A history a Host of this process holds stays its own; the workspace is only recorded."""
    opened_here = not history.recording()
    if opened_here:
        history.open_history(workspace_id, "test", folder)
    else:
        history.workspace_on_log(folder, "test", workspace_id)
    try:
        yield
    finally:
        if opened_here:
            # as a Host's stop: what still reads or writes behind it ends before its log closes
            execution_port().close_work_pools(deadline=monotonic() + 30)
            history.release_history()


@pytest.fixture
def recording_history(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    """This test process's history, open with a workspace of the test's own: the process's Hosts
    share one data root, and each reads only its own workspace."""
    workspace_id = f"test-{uuid4().hex[:12]}"
    with workspace_recorded(workspace_id, tmp_path_factory.mktemp(workspace_id)):
        yield workspace_id


def instructed(kind: str, work: str) -> set[str]:
    """The members and skills that stood as this goal, Task or bundle began, by the open history,
    once the look its beginning started has ended."""
    execution_port().process_threads("instructions", workers=1).submit(lambda: None).result(30)
    opened = history.opened_log()
    assert opened is not None
    log, workspace = opened
    rows = log.read(
        "SELECT l.name FROM event e JOIN definition_version v"
        " ON v.definition_id = json_extract(e.attrs, '$.set[0]')"
        " AND v.version = json_extract(e.attrs, '$.set[1]'), json_each(v.spec, '$.members') m"
        " JOIN definition_lineage l ON l.definition_id = json_extract(m.value, '$[0]')"
        " WHERE e.type = 'work.instructed' AND e.subject_kind = ? AND e.subject_id = ?",
        (kind, work),
    )
    return {name.removeprefix(f"{workspace}/") for (name,) in rows}


NATIVE_FIRST_USE: list[tuple[str, float, int | None, str | None, str | None]] = [
    # (event, second, duration_ms, decision source, agent id): one Claude Code conversation's
    # records in the order a captured session exported them (names, subagent id and keys as
    # captured; times, durations and decision sources planted; no other field kept), between
    # its calls ending at second 2 and starting at second 7.
    ("claude_code.managed_settings_resolved", 2.1, None, None, None),
    ("claude_code.user_prompt", 2.4, None, None, None),
    ("claude_code.tool_decision", 2.9, None, "user_temporary", None),
    ("claude_code.tool_result", 3.2, 400, None, None),
    ("claude_code.api_request", 3.9, 600, None, None),
    ("claude_code.tool_decision", 4.0, None, "config", None),
    ("claude_code.api_request", 4.6, 500, None, None),
    ("claude_code.tool_result", 4.8, 150, None, None),
    ("claude_code.tool_decision", 4.9, None, "config", None),
    ("claude_code.api_request", 5.4, 400, None, None),
    ("claude_code.api_request", 5.9, 400, None, "a1"),
    ("claude_code.assistant_response", 5.95, None, None, "a1"),
    ("claude_code.subagent_completed", 6.0, None, None, "a1"),
    ("claude_code.tool_result", 6.3, 250, None, None),
    ("claude_code.api_request", 6.8, 400, None, None),
    ("claude_code.api_request", 8.0, 900, None, None),  # inside the next call: not the gap's
]
"""Split as planted: the person 0.9 s, tools 0.7 s, the model 2.3 s, unattributed 1.1 s of 5 s."""


def native_first_use(conversation: str, lo_us: int, hi_us: int) -> list[dict[str, Any]]:
    """The spike-shaped records as the breakdown reads them, their planted gap (seconds 2 to 7)
    laid over the gap from `lo_us` to `hi_us`, times and durations scaled alike."""
    scale = (hi_us - lo_us) / 5_000_000
    return [
        {
            "conversation": conversation,
            "name": name,
            "at_us": lo_us + round((second - 2) * 1_000_000 * scale),
            "duration_ms": None if duration is None else duration * scale,
            "source": source,
            "agent_id": agent,
        }
        for name, second, duration, source, agent in NATIVE_FIRST_USE
    ]
