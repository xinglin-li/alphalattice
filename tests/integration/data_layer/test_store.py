"""StorePort on a real data root and DuckLake catalog: the write order, its one repair, start-up
collection, the deletion queue, the live_ref guard and the writer's fences."""

from __future__ import annotations

import hashlib
import json
import math
import os
import sqlite3
import subprocess
import sys
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, closing, nullcontext, suppress
from datetime import UTC, date, datetime, timedelta
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import duckdb
import pyarrow as pa
import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.domain_contracts import spawn
from alphalattice.capabilities.domain_contracts.spans import collect, readout
from alphalattice.control.workspace_runtime import content_store, reader_threads, verified_facts
from alphalattice.foundation.data_layer import (
    array_uses,
    asking,
    create_data_root,
    governance,
    history,
    panel_catalog,
    reading,
)
from alphalattice.foundation.data_layer import log as host
from alphalattice.foundation.data_layer import root as data_root_module
from alphalattice.foundation.data_layer import store as storeport
from alphalattice.foundation.data_layer.chain import canonical
from alphalattice.foundation.data_layer.history_surfaces import SURFACE_TABLES
from alphalattice.foundation.data_layer.log import HostLog, envelope, verify_whole
from alphalattice.foundation.data_layer.panel_storage import (
    PanelStorageBinding,
    open_panel_catalog_part,
)
from alphalattice.foundation.data_layer.store import (
    RESULTS_KEYS,
    Derivation,
    StorePort,
    as_columns,
    delete,
    owed_events,
    repair,
    stage,
)
from alphalattice.foundation.data_layer.telemetry import decode
from alphalattice.foundation.data_layer.world_tables import WORLD
from alphalattice.kernel.config import Change, override
from alphalattice.kernel.identity import file_facts
from alphalattice.kernel.storage import port as port_module
from alphalattice.protocols.plugin_contract import CatalogRead
from tests._support.history_fixtures import log_statements, observe_log_open, open_store_fixture
from tests.pytest_environment import ConfigMonkeyPatch

TEST_SOURCE = "src/alphalattice/foundation/data_layer/store.py"
LISTING, MOVED = str(uuid.UUID(int=7)), str(uuid.UUID(int=8))
WRITTEN = {"source_observed_at": "2024-02-01 00:00:00+00"}  # a source's own write
CHILD = {
    "env": os.environ | {"PYTHONPATH": str(Path(host.__file__).parents[3])},
    "stdin": subprocess.DEVNULL,
    "text": True,
    "creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0),  # no window on Windows
}


@pytest.fixture
def root(tmp_path):
    """A new data root with its catalog, whose log registers the providers yf and calendar."""
    create_data_root(tmp_path / "data")
    with HostLog.open(tmp_path / "data") as log:
        for name in ("yf", "calendar"):
            key = {"family": "provider", "name": name, "version": 1}
            text = canonical(key | {"text": f"The {name} provider."}).decode()
            log.record("definition.registered", ("definition", f"provider/{name}"), key, text=text)
    return tmp_path / "data"


def arrow(rows: list[dict]) -> pa.Table:
    """An admission's rows as the Arrow table StorePort stages."""
    return pa.table(as_columns(rows))


def bars(count: int, close: float = 1.0, day: int = 1) -> pa.Table:
    """`count` daily bars of one listing from 2024-01-01, their source writing them on February
    `day`."""
    days = (f"2024-{d // 28 + 1:02d}-{d % 28 + 1:02d}" for d in range(count))
    bar = {"listing_id": LISTING, "close": close, "source_observed_at": f"2024-02-{day:02d}"}
    return arrow([bar | {"session_date": d} for d in days])


def outcome(day: str, simple_return: float | None = 0.1) -> dict:
    """One execution outcome of artifact art-1, formed on `day`: its 19 fields and its artifact."""
    at = f"{day} 14:30:00+00"
    rows = {"artifact_id": "art-1", "listing_id": LISTING, "symbol": "AAA", "sequence": 1}
    rows |= dict.fromkeys(("formation_session", "entry_session", "holding_end_session"), day)
    rows |= dict.fromkeys(("formation_close_at", "entry_open_at", "holding_end_open_at"), at)
    rows |= dict.fromkeys(("entry_status", "holding_end_status"), "verified")
    rows |= {"entry_open_split_adjusted": 1.0, "holding_end_open_split_adjusted": None}
    rows |= {"period_dividend_split_adjusted": 0.0, "simple_return": simple_return}
    rows |= {"entry_source_row_hash": "e", "holding_end_source_row_hash": "h", "row_hash": "r"}
    return rows | {"actual_session_span": 2}


def seed(root: Path, log: HostLog, sessions: list[tuple[str, str, bool]]) -> StorePort:
    """A Host whose log holds lag rule yf-close v1 (one hour) and whose world holds the listing
    on XNYS and its sessions, as (date, close, half day); returns its open StorePort."""
    rule = {"family": "lag_rule", "name": "yf-close", "version": 1, "text": "an hour after"}
    attrs = {key: rule[key] for key in ("family", "name", "version")}
    text = canonical(rule | {"spec": {"lag_seconds": 3600}}).decode()
    log.record("definition.registered", ("definition", "yf-close"), attrs, text=text)
    port = open_store_fixture(root, log)
    calendar = log.require_lineage("provider", "calendar")
    market_id = port.market_id("XNYS", calendar)
    days = [
        {
            "market_id": market_id,
            "session_date": day,
            "close_utc": f"{day} {close}+00",
            "half_day": half,
        }
        for day, close, half in sessions
    ]
    for table, rows in (
        ("listing", [{"listing_id": LISTING, "market_id": market_id}]),
        ("session", days),
    ):
        with stage(root, table, calendar, arrow(rows)) as staged:
            port.commit(staged)
    return port


def owe(port: StorePort) -> dict:
    """A catalog commit that carries its owed event, with no event in the log: the crash."""
    attrs = {
        "provider_id": port.log.require_lineage("provider", "yf"),
        "dataset": "raw_bar",
        "row_count": 1,
        "known_us": 1,
    }
    owed = envelope("admission.committed", ("admission", "adm-1"), attrs, workspace="w1")
    owed |= {"actor_id": "store", "occurred_us": 123}  # the writer's own
    info = canonical(owed).decode().replace("'", "''")
    for sql in (
        "BEGIN",
        "CREATE TABLE lake.main.bar AS SELECT 'adm-1' AS admission_id, 10.5 AS close",
        f"CALL lake.set_commit_message('host', 'admission', extra_info => '{info}')",
        "COMMIT",
    ):
        port.lake.execute(sql).complete()
    return owed


def _telemetry_during_task_admission(root, monkeypatch, rows):
    """Admit a Task while the Host's shared DuckLake instance is writing telemetry."""
    from alphalattice.control.product_host.composition import application_session
    from alphalattice.evidence.alternative_evidence.runtime.execution import CpuBudget
    from alphalattice.foundation.data_layer import history

    workspace = root.parent / "workspace"
    workspace.mkdir()
    now = datetime(2025, 1, 1, tzinfo=UTC)
    application_session.CpuBudgetStore(workspace / "runtime").write(
        1, chosen_by="HUMAN", chosen_at=now
    )
    with history.own_root(root):
        application_session.WorkspaceApplicationSession.open_history("w1", workspace, lambda: now)
        port = history.store()
        assert port is not None
        settings = "SELECT current_setting('threads'), current_setting('async_threads')"
        opened = port.lake.execute(settings).fetchone()
        monkeypatch.setattr(application_session, "apply_reader_threads", int)
        resume = threading.Event()

        def admit():
            policy = (CpuBudget(cpu_budget=1), application_session.machine_load(sample_busy=False))
            with application_session.TASK_LEASES.lease(uuid.uuid4(), 1, policy=policy):
                return application_session._apply_task_reader_policy()

        with ThreadPoolExecutor(max_workers=1) as pool:
            execute = duckdb.DuckDBPyConnection.execute

            def at_transaction(connection, sql, *args, **kwargs):
                if sql.startswith("INSERT INTO lake.telemetry.event"):
                    try:
                        assert pool.submit(admit).result(timeout=5) == 1
                    except TimeoutError as error:
                        raise AssertionError("Task admission stalled during telemetry") from error
                    finally:
                        resume.set()
                if sql.startswith("SET threads TO ?"):
                    # DuckDB's native resize can get stuck here. Model that wait so
                    # the red replay releases the transaction and its test thread.
                    assert resume.wait(10)
                    raise AssertionError("Task admission tried to resize the shared lake")
                return execute(connection, sql, *args, **kwargs)

            with monkeypatch.context() as transaction:
                transaction.setattr(duckdb.DuckDBPyConnection, "execute", at_transaction)
                assert port.telemetry_batch(rows) == 1
        (record,) = port.agent_telemetry("codex", "c", workspace_id="w1")
        assert record["output_tokens"] == 3
        assert port.lake.execute(settings).fetchone() == opened == (1, 1)


@pytest.mark.proves("data_layer.agent_otlp_is_one_catalog_batch")
@pytest.mark.parametrize(
    "case",
    (
        "conversation",
        "workspace",
        "stopping",
        "unfinished-result",
        "held-reader-on-reopen",
        "failed-commit",
        "concurrent-batches",
        "daily-admission",
        "task-admission",
    ),
)
def test_native_observations_commit_once_and_read_only_their_conversation(root, monkeypatch, case):
    """One sanitized export survives restart, without duplicate delivery or invented scope, and
    a Host stop that meets a batch in the catalog's session waits for it to commit."""

    from alphalattice.control.product_host.plugins.registry import BUILTIN_NATIVE_HOSTS

    def batch(session, workspace="w1"):
        attributes = (
            [{"key": "conversation.id", "value": {"stringValue": session}}] if session else []
        )
        attributes += [
            {"key": "model", "value": {"stringValue": "synthetic-model"}},
            {"key": "alphalattice.trial_id", "value": {"stringValue": "trial-1"}},
            {"key": "gen_ai.usage.input_tokens", "value": {"intValue": "15"}},
            {"key": "gen_ai.usage.cache_read.input_tokens", "value": {"intValue": "5"}},
            {"key": "gen_ai.usage.cache_write.input_tokens", "value": {"intValue": "0"}},
            {"key": "gen_ai.usage.output_tokens", "value": {"intValue": "3"}},
        ]
        return decode(
            "logs",
            json.dumps(
                {
                    "resourceLogs": [
                        {
                            "resource": {
                                "attributes": [
                                    {"key": "service.name", "value": {"stringValue": "codex"}}
                                ]
                            },
                            "scopeLogs": [
                                {"logRecords": [{"timeUnixNano": "123", "attributes": attributes}]}
                            ],
                        }
                    ]
                }
            ).encode(),
            "application/json",
            workspace_id=workspace,
            native_hosts={"codex": BUILTIN_NATIVE_HOSTS("codex").telemetry},
        )

    if case == "task-admission":
        _telemetry_during_task_admission(root, monkeypatch, batch("c"))
        return

    if case in {"held-reader-on-reopen", "failed-commit"}:
        from alphalattice.foundation.data_layer import history, history_runtime, reading
        from alphalattice.foundation.data_layer import root as catalog_owner

        if case == "held-reader-on-reopen":
            catalog_owner.catalog(root)
            with closing(sqlite3.connect(root / "machine/catalog.sqlite")) as catalog:
                assert catalog.execute("PRAGMA journal_mode = DELETE").fetchone() == ("delete",)
        else:
            monkeypatch.setattr(
                catalog_owner, "enable_catalog_wal", lambda root, **_: None, raising=False
            )
        driver = """
import sys
from pathlib import Path
import alphalattice.control.workspace_runtime.reader_threads
from alphalattice.foundation.data_layer import reading

requests, answers = sys.stdin.buffer, sys.stdout.buffer
matches = reading.catalog_matches

def hold_after_attach(connection, *, name):
    connection.execute("BEGIN").complete()
    held = matches(connection, name=name)
    count = f"SELECT count(*) FROM {name}.telemetry.event"
    assert connection.execute(count).fetchall() == [(0,)]
    reading._send(answers, "holding the catalog snapshot")
    assert requests.read(1) == b"r"
    assert connection.execute(count).fetchall() == [(0,)]
    connection.execute("ROLLBACK").complete()
    return held

reading.catalog_matches = hold_after_attach
reading.serve(Path(sys.argv[1]), requests, answers)
"""
        start = reading.child_process.start_piped

        def hold_reader(args):
            if args == [sys.executable, "-m", reading.__name__, str(root)]:
                args = [sys.executable, "-c", driver, str(root)]
            return start(args)

        monkeypatch.setattr(reading.child_process, "start_piped", hold_reader)
        workspace = root.parent / "workspace"
        workspace.mkdir()
        with ThreadPoolExecutor(max_workers=1) as replies, ExitStack() as opened:
            history.open_history("w1", "workspace", workspace, root=root)
            opened.callback(history.close_history)
            history_runtime.start_log_reader()
            port = history.store()
            assert port is not None
            reader = history_runtime._open["reading"]
            child = reader._child
            assert child is not None and child.stdin is not None and child.stdout is not None
            reading._send(child.stdin, ("trials_and_notes", {}))
            held = replies.submit(reading.received, child.stdout)
            assert held.result(timeout=20) == "holding the catalog snapshot"
            if case == "failed-commit":
                with pytest.raises(
                    duckdb.TransactionException, match='"COMMIT": database is locked'
                ):
                    port.telemetry_batch(batch("c"))
            else:
                try:
                    assert port.telemetry_batch(batch("c")) == 1
                except duckdb.TransactionException as error:
                    pytest.fail(f"the ahead reader blocked telemetry: {error}")
            child.stdin.write(b"r")
            child.stdin.flush()
            answer = replies.submit(reading.received, child.stdout)
            assert answer.result(timeout=20) == (True, ([], []))
            rows = port.agent_telemetry("codex", "c", workspace_id="w1")
            assert len(rows) == (0 if case == "failed-commit" else 1)
        return

    if case == "stopping":  # the batch holds the session's writer at its clock, then commits
        entered, release, done = threading.Event(), threading.Event(), {}
        with HostLog.open(root) as log:
            port, clock = open_store_fixture(root, log), log.clock

            def held() -> int:
                entered.set()
                release.wait(30)
                return clock()

            monkeypatch.setattr(log, "clock", held)
            call = threading.Thread(
                target=lambda: done.update(rows=port.telemetry_batch(batch("c")))
            )
            call.start()
            assert entered.wait(30)
            stop = threading.Thread(target=port.close)
            stop.start()
            stop.join(0.5)
            assert stop.is_alive()  # the close waits: DuckDB refuses to close a session in use
            release.set()
            call.join(30)
            stop.join(30)
        assert done == {"rows": 1} and not stop.is_alive()
        return
    with HostLog.open(root) as log:
        port = open_store_fixture(root, log)
        try:
            if case == "concurrent-batches":
                starting = threading.Barrier(2)

                def send(session):
                    starting.wait(timeout=10)
                    return port.telemetry_batch(batch(session))

                with ThreadPoolExecutor(max_workers=2) as pool:
                    assert list(pool.map(send, ("c1", "c2"))) == [1, 1]
                for session in ("c1", "c2"):
                    assert len(port.agent_telemetry("codex", session, workspace_id="w1")) == 1
                return
            if case == "daily-admission":
                entered = threading.Event()

                def send():
                    entered.set()
                    return port.telemetry_batch(batch("c"))

                with (
                    ThreadPoolExecutor(max_workers=1) as pool,
                    stage(
                        root, "raw_bar", log.require_lineage("provider", "yf"), bars(1)
                    ) as staged,
                ):
                    with port.admitting():
                        port.commit(staged)
                        pending = pool.submit(send)
                        assert entered.wait(10)
                        with pytest.raises(TimeoutError):
                            pending.result(timeout=0.2)
                    assert pending.result(timeout=10) == 1
                assert port.lake.execute("SELECT count(*) FROM lake.world.raw_bar").fetchall() == [
                    (1,)
                ]
                assert len(port.agent_telemetry("codex", "c", workspace_id="w1")) == 1
                return
            if case == "unfinished-result":
                pending = port.lake.execute("SELECT i FROM range(2) AS test_rows(i) ORDER BY i")
                assert pending.fetchone() == (0,)
                try:
                    assert port.telemetry_batch(batch("conversation-1")) == 1
                    (row,) = port.agent_telemetry("codex", "conversation-1", workspace_id="w1")
                    assert row["output_tokens"] == 3
                    assert port.unplaced_telemetry(workspace_id="w1") == 0
                    assert (
                        port.trial_agent_usage("trial-1", workspace_id="w1")["output_tokens"] == 3
                    )
                    assert pending.fetchall() == [(1,)]
                except duckdb.ResourceInUseException as error:
                    pytest.fail(f"telemetry used a connection with an unfinished result: {error}")
                finally:
                    pending.complete()
                return
            if case == "workspace":
                first, second = batch("conversation-1"), batch("conversation-1", "w2")
                # The catalog's idle check can precede an incoming observation.
                port.maintain_idle()
                assert port.telemetry_batch(first) == 1
                assert port.unplaced_telemetry(workspace_id="w1") == 0
                assert port.telemetry_batch(second) == 1
                assert port.telemetry_batch(second) == 0
                assert port.telemetry_batch(batch(None, "w2")) == 1
                for workspace in ("w1", "w2"):
                    (row,) = port.agent_telemetry("codex", "conversation-1", workspace_id=workspace)
                    assert row["workspace_id"] == workspace
                assert port.agent_telemetry("codex", "conversation-1", workspace_id="w3") == []
                assert port.unplaced_telemetry(workspace_id="w1") == 0
                assert port.unplaced_telemetry(workspace_id="w2") == 1
                assert port.trial_agent_usage("trial-1", workspace_id="w1")["output_tokens"] == 3
                assert port.trial_agent_usage("trial-1", workspace_id="w2")["output_tokens"] == 6
                return
            assert port.telemetry_batch(batch("conversation-1")) == 1
            assert port.telemetry_batch(batch("conversation-1")) == 0
            assert port.telemetry_batch(batch("conversation-2") + batch(None)) == 2
            (row,) = port.agent_telemetry("codex", "conversation-1", workspace_id="w1")
            assert row["uncached_input_tokens"] == 10 and row["output_tokens"] == 3
            assert row["agent_id"] is None and row["parent_agent_id"] is None
            assert port.agent_telemetry("claude-code", "conversation-1", workspace_id="w1") == []
            assert port.unplaced_telemetry(workspace_id="w1") == 1
            totals = port.trial_agent_usage("trial-1", workspace_id="w1")
            assert totals["status"] == "MEASURED"
            assert totals["input_tokens"] == 30 and totals["output_tokens"] == 9
            assert port.trial_agent_usage("absent", workspace_id="w1") == {
                "status": "UNMEASURED",
                "incomplete": 0,
            }
            from alphalattice.foundation.data_layer import history
            from alphalattice.interface.local_application.native_bridge import (
                NativeResearchBinding,
                read_session_usage,
            )

            monkeypatch.setattr(
                history,
                "agent_telemetry",
                lambda host, session, *, workspace_id: port.agent_telemetry(
                    host, session, workspace_id=workspace_id
                ),
            )
            posted = []

            def publish(documents):
                posted.extend(documents)
                return [{"status": "APPENDED"}] * len(documents)

            receipt = read_session_usage(
                root,
                NativeResearchBinding("conversation-1", root, ()),
                workspace_id="w1",
                publish=publish,
                filed={},
            )
            assert receipt["status"] == "DELIVERED"
            assert receipt["member_claims"] == "UNMEASURED" and receipt["lineage"] == []
            assert posted[0]["subject"]["input_tokens"] == "10"
            assert posted[0]["subject"]["input_channel"] == "CODEX_OTLP"
        finally:
            port.close()
        port = open_store_fixture(root, log)
        try:
            assert len(port.agent_telemetry("codex", "conversation-1", workspace_id="w1")) == 1
            assert port.unplaced_telemetry(workspace_id="w1") == 1
        finally:
            port.close()


@pytest.mark.proves("data_layer.repair_appends_each_owed_event_once")
def test_the_next_start_repairs_an_owed_event_once_even_below_the_floor(root):
    """A commit's missing event is appended once at the next start, with its writer's envelope and
    its snapshot, while staging is refused below the free-space floor; repair again adds none."""
    with HostLog.open(root) as log:
        port = open_store_fixture(root, log)
        owed = owe(port)
        port.close()
        with (
            pytest.raises(DataError, match="free-space floor") as refused,
            stage(
                root, "raw_bar", log.require_lineage("provider", "yf"), bars(1), floor_bytes=1 << 62
            ),
        ):
            pass
        port = open_store_fixture(root, log)
        again = repair(log, port.lake)
        kept = log.read(
            "SELECT type_version, workspace_id, actor_id, occurred_us, trace_id FROM event"
            " WHERE event_id = ?",
            (owed["event_id"],),
        )
        admission = log.read("SELECT provider_id, row_count, catalog_snapshot FROM admission")
        snapshot = port.lake.execute("SELECT max(snapshot_id) FROM lake.snapshots()").fetchone()
        port.close()
    assert refused.value.failure.code == "data_layer.below_free_floor"
    assert (port.started["repaired"], again) == ([owed["event_id"]], [])
    assert tuple(kept[0]) == (1, "w1", "store", 123, owed["trace_id"])
    assert tuple(admission[0]) == (json.loads(owed["attrs"])["provider_id"], 1, snapshot[0])


KILL = """
import json, os, sys
from pathlib import Path
import pyarrow as pa
from alphalattice.control.workspace_runtime import reader_threads
from alphalattice.kernel import storage
from alphalattice.foundation.data_layer import store
from alphalattice.foundation.data_layer.log import HostLog
from tests._support.history_fixtures import open_store_fixture
storage.install_driver(reader_threads.DRIVER)  # this process's entry installs its DuckDB driver
root, point, batch = Path(sys.argv[1]), sys.argv[2], json.loads(Path(sys.argv[3]).read_text())
lag = batch["lag"] and tuple(batch["lag"])
if batch.get("array"):
    import numpy as np
    from alphalattice.foundation.data_layer import arrays
    log = HostLog.open(root)
    if point == "commit":  # the body staged, its profile not committed
        log.flush = lambda: os._exit(9)
    else:  # the profile committed, the body staged
        arrays.os.replace = lambda *a: os._exit(9)
    arrays.keep(root, log, {"value": np.array(batch["rows"])}, use="score", workspace=None)
elif batch.get("owner"):
    from datetime import date, datetime
    from alphalattice.foundation.data_layer import history
    rows = batch["rows"]
    for row in rows:
        row.pop("artifact_id")
        for name in ("formation_session", "entry_session", "holding_end_session"):
            row[name] = date.fromisoformat(row[name])
        for name in ("formation_close_at", "entry_open_at", "holding_end_open_at"):
            row[name] = datetime.fromisoformat(row[name])
    values = pa.Table.from_pylist(rows)
    index = values.schema.get_field_index("holding_end_open_split_adjusted")
    values = values.set_column(
        index, "holding_end_open_split_adjusted", pa.nulls(len(rows), pa.float64())
    )
    history.open_history("crash-fixture", "crash", root.parent / "workspace", root)
    history.store()
    setattr(store.StorePort if point == "commit" else store, point, lambda *a: os._exit(9))
    history.write_execution_outcome("a" * 64, values)
elif batch.get("market"):
    from alphalattice.foundation.market_data_ops.sources.sanitization import sanitize_payload
    from alphalattice.foundation.market_data_ops.storage import world
    from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
    from alphalattice.foundation.data_layer import history
    from tests.workspace_maintenance.acquisition_manifest import NOW, acquisition_manifest
    workspace, manifest = root.parent / "workspace", acquisition_manifest()
    market = MarketDataRepository(workspace)
    market.bootstrap(manifest)  # journaled, for the Host's first publish
    history.open_history("w1", "workspace", workspace, root=root)
    world.publish_pending(market.path, "w1")  # the Host's open: the bars below are a later delta
    if point == "write":  # the write and its journal row committed, its publish not begun
        world.publish = lambda *a, **k: os._exit(9)
    elif point == "catalog":  # the publish's batches written, its catalog commit not made
        store.StorePort._close_block = lambda *a: os._exit(9)
    else:  # the catalog committed and its events appended, the journal not yet emptied
        summary = world._record_admission_summary
        world._record_admission_summary = lambda *a: (summary(*a), os._exit(9))
    days = [{"session_date": day, "open": 100.0, "high": 110.0, "low": 99.0, "close": 101.0}
            | {"volume": 1_000_000} for day in batch["rows"]]
    payload = sanitize_payload(manifest, "fixture", dict.fromkeys(("AAPL", "MSFT"), days),
                               ("AAPL", "MSFT"))
    market.apply_validated_batch(manifest, payload, ingestion_id="day-0", observed_at=NOW)
elif batch["table"] == "results":
    from types import SimpleNamespace

    with HostLog.open(root) as log:
        port = open_store_fixture(root, log)
        tables = {table: pa.table(store.as_columns(rows)) for table, rows in batch["rows"].items()}
        with store.stage(root, tables) as staged:
            if point == "commit":
                execute = port.lake.execute
                inserts = []

                def before_second_insert(sql, *args):
                    if sql.startswith("INSERT INTO lake.results."):
                        if inserts:
                            os._exit(9)
                        inserts.append(sql)
                    return execute(sql, *args)

                port.lake = SimpleNamespace(execute=before_second_insert)
            else:
                store.repair = lambda *a: os._exit(9)
            port.commit(staged)
else:
    with HostLog.open(root) as log:
        port = open_store_fixture(root, log)
        yf = log.require_lineage("provider", "yf")
        rows = pa.table(store.as_columns(batch["rows"]))
        with store.stage(root, batch["table"], yf, rows, lag=lag) as staged:
            setattr(store.StorePort if point == "commit" else store, point, lambda *a: os._exit(9))
            port.commit(staged)
"""
DAYS = [f"{2000 + d // 336}-{d % 336 // 28 + 1:02d}-{d % 28 + 1:02d}" for d in range(1500)]
BATCHES = {
    "observed": (
        "raw_bar",
        None,
        [{"listing_id": LISTING, "session_date": d} | WRITTEN for d in DAYS],
    ),
    "results": (
        "execution_outcome",
        None,
        [outcome(d, None if i % 3 else 0.1) for i, d in enumerate(DAYS)],
    ),
    "results set": (
        "results",
        None,
        {
            "execution_outcome": [outcome(day) for day in DAYS],
            "breakdown": [
                {
                    "artifact_id": "art-2" if day == DAYS[-1] else "art-1",
                    "metric_id": "metric-1",
                    "metric_version": 1,
                    "dims": json.dumps({"session": day}, separators=(",", ":")),
                    "value": 0.1,
                }
                for day in DAYS
            ],
        },
    ),
    "array": ("array", None, [1.0, -0.0]),
    "market": ("raw_bar", None, ["2026-07-27", "2026-07-28", "2026-07-29", "2026-07-30"]),
}


@pytest.mark.proves("data_layer.write_order_recovers_from_a_kill_at_each_point")
@pytest.mark.parametrize(
    ("batch", "point", "rows", "repaired"),
    [
        pytest.param("observed", "commit", 0, False, id="observed after the files"),
        pytest.param("observed", "repair", 1500, True, id="observed after the catalog commit"),
        pytest.param("observed", "delete", 1500, True, id="observed after the event"),
        pytest.param("results", "commit", 0, False, id="results after the files"),
        pytest.param("results", "repair", 1500, True, id="results after the catalog commit"),
        pytest.param("results", "delete", 1500, True, id="results after the event"),
        pytest.param("results set", "commit", 0, False, id="table set before catalog commit"),
        pytest.param("results set", "repair", 1500, True, id="table set after catalog commit"),
        pytest.param("array", "commit", 0, False, id="array after its staged body"),
        pytest.param("array", "repair", 1, False, id="array after its profile commit"),
        pytest.param("market", "write", 8, True, id="market write before its publish"),
        pytest.param("market", "catalog", 8, True, id="market publish before catalog commit"),
        pytest.param("market", "journal", 8, False, id="market publish before journal clears"),
    ],
)
def test_a_kill_at_each_point_of_the_write_order_recovers_at_start(
    root, batch, point, rows, repaired, monkeypatch
):
    """A Host killed at each write-order point of an observed, results or array write leaves no
    half write: the next start finds all of it or none, its event once, and no staging left."""
    # A legacy batch takes observed's kill path: its lag enters only inside the catalog commit,
    # and its rows are the lag-rule test's. After an array's rename nothing is left to repair.
    table, lag, given = BATCHES[batch]
    sent = root.parent / "batch.json"  # a file: 1,500 rows exceed a Windows command line
    sent.write_text(
        json.dumps(
            {
                "table": table,
                "lag": lag,
                "rows": given,
                "owner": batch == "results",
                "array": batch == "array",
                "market": batch == "market",
            }
        )
    )
    child = spawn.run(
        [sys.executable, "-c", KILL, str(root), point, str(sent)], **CHILD, timeout=120
    )
    assert child.returncode == 9
    if batch == "array":
        _an_array_after_a_kill(root, point, given)
        return
    if batch == "market":
        _a_market_publish_after_a_kill(root, rows, repaired)
        return
    assert len(list((root / "staging").iterdir())) == 2  # the folder and its dead producer's lock
    orphans = []
    if batch == "results set" and point == "commit":
        orphans = [path.relative_to(root).as_posix() for path in (root / "data").rglob("*.parquet")]
        assert orphans  # the first table wrote files before the second insert was stopped
    schema = "world" if table in WORLD else "results"
    with HostLog.open(root) as log:
        port = open_store_fixture(root, log)
        tables = tuple(given) if batch == "results set" else (table,)
        found = tuple(
            port.lake.execute(f"SELECT count(*) FROM lake.{schema}.{name}").fetchone()[0]
            for name in tables
        )
        events = log.read(
            "SELECT event_id FROM event e JOIN admission a ON a.admission_id = e.subject_id"
            " WHERE e.type = 'admission.committed' AND a.dataset = ?",
            (table,),
        )
        if batch == "results set":
            snapshots = port.lake.execute(
                "SELECT snapshot_id FROM lake.snapshots() WHERE commit_message = 'admission'"
            ).fetchall()
            records = log.read("SELECT attrs FROM event WHERE type = 'admission.committed'")
            assert len(records) == len(snapshots) == int(rows > 0)
            if rows:
                attrs = json.loads(records[0][0])
                assert attrs["catalog_snapshot"] == snapshots[0][0]
                assert attrs["tables"] == {name: rows for name in tables}
                assert attrs["row_count"] == rows * len(tables)
                assert attrs["artifact_ids"] == ["art-1", "art-2"]
        port.close()
    assert (found, len(events)) == ((rows,) * len(tables), int(rows > 0))
    assert port.started["repaired"] == [row[0] for row in events if repaired]
    staging, *collected = port.started["collected"]
    assert staging.startswith("staging/") and set(collected) == set(orphans)
    assert all(not (root / path).exists() for path in orphans)
    assert list((root / "staging").iterdir()) == []
    if batch == "results":
        from datetime import datetime

        from alphalattice.foundation.data_layer import history, history_execution_outcomes

        records = [{k: v for k, v in row.items() if k != "artifact_id"} for row in given]
        for row in records:
            for name in ("formation_session", "entry_session", "holding_end_session"):
                row[name] = date.fromisoformat(row[name])
            for name in ("formation_close_at", "entry_open_at", "holding_end_open_at"):
                row[name] = datetime.fromisoformat(row[name])
        expected = pa.Table.from_pylist(records)
        index = expected.schema.get_field_index("holding_end_open_split_adjusted")
        expected = expected.set_column(
            index, "holding_end_open_split_adjusted", pa.nulls(len(records), pa.float64())
        )
        history.open_history("crash-fixture", "crash", root.parent / "workspace", root)
        try:
            if point == "commit":
                # A concurrent log unit must be able to enter history while the first
                # outcome opens StorePort: the log guard precedes history's lock.
                from concurrent.futures import ThreadPoolExecutor
                from threading import Event

                unit_held, opening = Event(), Event()
                store = history_execution_outcomes.store

                def first_store():
                    opening.set()
                    return store()

                def log_unit():
                    with history._open["log"].unit():
                        unit_held.set()
                        assert opening.wait(5)
                        acquired = history._lock.acquire(timeout=2)
                        if acquired:
                            history._lock.release()
                        return acquired

                monkeypatch.setattr(history_execution_outcomes, "store", first_store)
                with ThreadPoolExecutor(max_workers=2) as pool:
                    unit = pool.submit(log_unit)
                    assert unit_held.wait(5)
                    writer = pool.submit(history.write_execution_outcome, "a" * 64, expected)
                    assert unit.result(timeout=10), "first outcome inverted the log/history locks"
                    artifact = writer.result(timeout=30)
            else:
                artifact = history.write_execution_outcome("a" * 64, expected)
            assert history.execution_outcome_extent("a" * 64) == (artifact, expected.num_rows)
            actual = history.read_execution_outcome("a" * 64).select(expected.column_names)
            assert actual.cast(expected.schema).equals(expected)
            assert (
                len(
                    history._open["log"].read(
                        "SELECT 1 FROM artifact WHERE artifact_id = ?", (artifact,)
                    )
                )
                == 1
            )
            assert (
                len(
                    history._open["log"].read(
                        "SELECT 1 FROM measure WHERE artifact_id = ?", (artifact,)
                    )
                )
                == 1
            )
        finally:
            history.close_history()


def _a_market_publish_after_a_kill(root, rows, published):
    """Start after a kill in a market write's publish, as the Host's open does: whatever the
    killed publish left, world holds the workspace's bars once, the batch's commit is recorded
    once, and the journal is empty. A publish killed before its catalog commit is made by the
    open (`published`); one killed after it is judged `same` there and commits nothing again."""
    from alphalattice.foundation.data_layer import history
    from alphalattice.foundation.market_data_ops.storage import world

    workspace = root.parent / "workspace"
    history.open_history("w1", "workspace", workspace, root=root)
    try:
        port = history.store()

        def committed() -> int:
            return port.log.read(
                "SELECT count(*) FROM event e JOIN admission a ON a.admission_id = e.subject_id"
                " WHERE e.type = 'admission.committed' AND a.dataset = 'raw_bar'"
            )[0][0]

        before = committed()
        world.publish_pending(workspace / "market-data.duckdb", "w1")
        events = committed()
        found = port.lake.execute("SELECT count(*) FROM lake.world.raw_bar").fetchone()[0]
    finally:
        history.release_history()
    with closing(duckdb.connect(str(workspace / "market-data.duckdb"), read_only=True)) as db:
        journal = db.execute("SELECT count(*) FROM market_delta").fetchone()[0]
    assert (found, before, events, journal) == (rows, int(not published), 1, 0)


def _an_array_after_a_kill(root, point, given):
    """Start after a kill in an array's write: a body whose profile never committed is collected,
    one whose profile committed is placed, and the lane reads back whole or is missing by name."""
    import numpy as np

    from alphalattice.foundation.data_layer import arrays

    lane = {"value": np.array(given)}
    artifact, kept = arrays.describe(lane).artifact_id, point != "commit"
    with HostLog.open(root) as log:
        port = open_store_fixture(root, log)
        port.close()
        assert port.started["placed"] == ([f"blobs/{artifact}"] if point == "repair" else [])
        collected = [handle.split("/")[1].startswith(".") for handle in port.started["collected"]]
        assert (collected, port.started["waiting"]) == ([] if kept else [True], [])
        assert [path.name for path in (root / "blobs").iterdir()] == ([artifact] if kept else [])
        if kept:
            assert (
                arrays.read_packed(root, log.read, arrays.digest(lane)) == lane["value"].tobytes()
            )
        else:
            with pytest.raises(DataError) as refused:
                arrays.read_packed(root, log.read, arrays.digest(lane))
            assert refused.value.failure.code == "data_layer.array_missing"


def _check_start_collects_orphan_staging(root, monkeypatch):
    """Start collects staging no producer holds and data files no snapshot names, keeps a held
    producer's and every named file, and a producer paused before its lock commits or is refused."""
    with (
        HostLog.open(root) as log,
        stage(root, "raw_bar", log.require_lineage("provider", "yf"), bars(300)) as staged,
    ):
        port = open_store_fixture(root, log)
        port.commit(staged)
        port.lake.execute("CALL ducklake_flush_inlined_data('lake')").complete()  # to files
        port.close()
    named = sorted((root / "data").rglob("*.parquet"))
    (root / "staging" / "adm-crashed").mkdir()
    orphan = named[0].parent / f"ducklake-{uuid.UUID(int=1)}.parquet"
    orphan.write_bytes(b"PAR1")
    with (
        HostLog.open(root) as log,
        stage(root, "raw_bar", log.require_lineage("provider", "yf"), bars(3, 2.0, day=2)) as live,
    ):
        first = open_store_fixture(root, log)  # a Host restarting while a producer stages
        first.commit(live)
        first.close()
        second = open_store_fixture(root, log)
        rows = second.lake.execute("SELECT count(*) FROM lake.world.raw_bar").fetchone()[0]
        second.close()
    data = orphan.relative_to(root).as_posix()
    assert (first.started["collected"], second.started["collected"]) == (
        ["staging/adm-crashed", data],
        [],
    )
    assert (sorted((root / "data").rglob("*.parquet")), rows) == (named, 303)
    with HostLog.open(root) as log:
        starts, lock = [], port_module.lock_byte

        def start_then_lock(handle):  # a Host starts while a producer pauses before its lock
            if not starts:
                starts.append(None)  # first: the start's own probe locks at once
                starts[0] = open_store_fixture(root, log)
                starts[0].close()
            lock(handle)

        monkeypatch.setattr(port_module, "lock_byte", start_then_lock)
        try:
            with stage(
                root, "raw_bar", log.require_lineage("provider", "yf"), bars(1, 3.0, day=3)
            ) as late:
                port = open_store_fixture(root, log)
                port.commit(late)
                port.close()
            outcome = "committed"
        except DataError as refused:
            outcome = refused.failure.code
    # POSIX removes the lock under the start's hold, so the producer's lock is on a removed file;
    # Windows cannot remove the file the producer has open, so the producer keeps it
    taken = "committed" if sys.platform == "win32" else "data_layer.staging_taken"
    assert (starts[0].started["collected"], outcome) == ([], taken)
    assert list((root / "staging").iterdir()) == []


def _check_staging_writes_each_reader_batch(tmp_path, _monkeypatch, chunks):
    import pyarrow.parquet as pq

    root = tmp_path
    rows = bars(2)

    def batches():
        for index, batch in enumerate(rows.to_batches(max_chunksize=2 // chunks)):
            if index:
                assert list((root / "staging").glob("*/*.parquet"))
            yield batch

    reader = pa.RecordBatchReader.from_batches(rows.schema, batches())
    with stage(root, "raw_bar", "yf", reader) as staged:
        assert staged.row_count == 2
        read = pq.read_table(root / "staging" / staged.admission_id / "raw_bar.parquet")
        assert read.equals(rows.append_column("provider_id", pa.array(["yf", "yf"])))


def _check_failed_stage_removes_partial_write(tmp_path, monkeypatch):
    import pyarrow.parquet as pq

    def fail(_rows, path):
        path.write_bytes(b"partial")
        raise OSError("write failed")

    root = tmp_path
    monkeypatch.setattr(pq, "write_table", fail)
    with (
        pytest.raises(OSError, match="write failed"),
        stage(root, "raw_bar", "yf", bars(1)),
    ):
        pytest.fail("a partial file is not an admission")
    assert list((root / "staging").iterdir()) == []


_OPEN_HELPERS = {
    "configure_read_cache": None,
    "open_writer_catalog": None,
    "catalog_matches": None,
    "registered": {},
    "view_statements": ("CREATE VIEW open_test_view AS SELECT 1",),
    "views": (),
    "start": {},
    "schema_text": "CREATE SCHEMA open_test_schema",
}
_OPEN_FAILURE_STEPS = (
    *_OPEN_HELPERS,
    "TimeZone",
    "CREATE VIEW agent_telemetry",
    "CREATE VIEW open_test_view",
    "CREATE SCHEMA open_test_schema",
)


def _check_open_failure_closes_its_session(tmp_path, monkeypatch, step):
    from types import SimpleNamespace
    from unittest.mock import Mock

    def fail(*args, **kwargs):
        raise RuntimeError("open failed")

    lake = Mock(spec=["execute", "close"])
    statement = Mock(spec=["complete"])
    lake.execute.side_effect = lambda sql: fail() if step in sql else statement
    owner = Mock(cursor=Mock(return_value=lake))
    held_catalog = Mock(spec=["close"])
    helpers = _OPEN_HELPERS | {"open_writer_catalog": held_catalog}
    for name, result in helpers.items():
        monkeypatch.setattr(
            storeport, name, fail if name == step else lambda *a, value=result, **kw: value
        )
    log = SimpleNamespace(reading=nullcontext)
    with pytest.raises(RuntimeError, match="open failed"):
        storeport.StorePort.open(tmp_path, log, owner=owner)
    lake.close.assert_called_once_with()
    owner.cursor.assert_called_once_with()
    owner.close.assert_not_called()
    if step in ("configure_read_cache", "open_writer_catalog"):
        held_catalog.close.assert_not_called()
    else:
        held_catalog.close.assert_called_once_with()


@pytest.mark.parametrize(
    "check",
    [
        pytest.param(
            _check_start_collects_orphan_staging,
            marks=pytest.mark.proves("data_layer.start_collects_what_no_write_owns"),
        ),
        pytest.param(
            partial(_check_staging_writes_each_reader_batch, chunks=1),
            marks=pytest.mark.proves("data_layer.staging_streams_reader_batches"),
        ),
        pytest.param(
            partial(_check_staging_writes_each_reader_batch, chunks=2),
            marks=pytest.mark.proves("data_layer.staging_streams_reader_batches"),
        ),
        pytest.param(
            _check_failed_stage_removes_partial_write,
            marks=pytest.mark.proves("data_layer.failed_stage_cleans_its_files"),
        ),
        *(
            pytest.param(
                partial(_check_open_failure_closes_its_session, step=step),
                marks=pytest.mark.proves("data_layer.failed_open_closes_its_session"),
            )
            for step in _OPEN_FAILURE_STEPS
        ),
    ],
    ids=("orphan-staging", "one-batch", "many-batches", "failed-write", *_OPEN_FAILURE_STEPS),
)
def test_start_collects_orphan_staging_and_unnamed_data_files(
    request, tmp_path, monkeypatch, check
):
    root = (
        request.getfixturevalue("root")
        if check is _check_start_collects_orphan_staging
        else tmp_path
    )
    check(root, monkeypatch)


@pytest.mark.proves("data_layer.held_files_wait_in_the_deletion_queue")
@pytest.mark.skipif(sys.platform != "win32", reason="only Windows refuses to delete an open file")
def test_a_held_file_waits_in_the_queue_and_goes_at_a_later_start(root):
    """A staging file another handle holds open is not deleted: its folder waits in the deletion
    queue with the error and its count of tries, and goes at the first start after it is let go."""
    (root / "staging" / "adm-held").mkdir()
    held = (root / "staging" / "adm-held" / "raw_bar.parquet").open("wb")
    with HostLog.open(root) as log:
        for _ in range(2):
            open_store_fixture(root, log).close()
        row = log.read("SELECT kind, attempts, last_error FROM deletion_queue")[0]
        held.close()
        port = open_store_fixture(root, log)
        port.close()
        assert log.read("SELECT count(*) FROM deletion_queue")[0][0] == 0
    assert port.started["collected"] == ["staging/adm-held"]
    assert (row["kind"], row["attempts"]) == ("staging", 2)
    assert row["last_error"].startswith("PermissionError")


@pytest.mark.proves("data_layer.live_ref_bodies_are_never_collected")
def test_a_body_a_live_ref_holds_is_never_deleted(root):
    """A blob whose artifact a live_ref holds is refused by name and stays; an unheld one goes."""
    profile = {"type": "model", "type_version": 1, "meaning": "a fitted model", "storage": "blob"}
    with HostLog.open(root) as log:
        for artifact in ("held", "free"):
            log.record(
                "artifact.produced",
                ("artifact", artifact),
                profile | {"identity_kind": "content", "content_digest": f"blake3:{artifact}"},
            )
        seq = log.read("SELECT max(seq) FROM event")[0][0]
    with closing(sqlite3.connect(root / "machine" / "log.sqlite")) as con, con:
        con.execute("INSERT INTO live_ref VALUES ('held', 'book', 'b1', ?)", (seq,))  # a book's pin
    for artifact in ("held", "free"):
        (root / "blobs" / artifact).write_bytes(b"model")
    with HostLog.open(root) as log:
        with pytest.raises(DataError, match="held by a live reference") as refused:
            delete(root, log, "blobs/held")
        assert delete(root, log, "blobs/free")
    assert refused.value.failure.code == "data_layer.live_ref_held"
    assert sorted(path.name for path in (root / "blobs").iterdir()) == ["held"]


@pytest.mark.proves("data_layer.admission_is_read_as_of_before_and_after_a_correction")
def test_an_admission_is_read_as_of_before_and_after_its_correction(root, monkeypatch):
    """One admission's rows share the known_at its event names, which rises though the wall clock
    steps back; the as-of read sees them before their correction and the correction after it."""
    root = root.parent / "o'brien" / "data"
    create_data_root(root)
    wall = [host.wall_time_ns()]
    monkeypatch.setattr(host, "wall_time_ns", lambda: wall[0])
    with HostLog.open(root) as log:
        key = {"family": "provider", "name": "yf", "version": 1}
        log.record(
            "definition.registered",
            ("definition", "provider/yf"),
            key,
            text=canonical(key | {"text": "The yf provider."}).decode(),
        )
        port = open_store_fixture(root, log)
        with stage(root, "raw_bar", log.require_lineage("provider", "yf"), bars(3)) as first:
            port.commit(first)
        wall[0] -= 3_600 * 10**9  # an hour back
        with stage(
            root, "raw_bar", log.require_lineage("provider", "yf"), bars(1, close=2.0, day=2)
        ) as correction:
            port.commit(correction)
        a, b = (
            dict(log.read("SELECT admission_id, known_us FROM admission"))[s.admission_id]
            for s in (first, correction)
        )
        stamps = port.lake.execute(
            "SELECT count(DISTINCT known_at), max(epoch_us(known_at)) FROM lake.world.raw_bar"
            " GROUP BY admission_id ORDER BY 2"
        ).fetchall()
        read = "SELECT count(*), max(close) FROM raw_bar_asof(?) WHERE listing_id = ?"
        seen = [port.lake.execute(read, (cutoff, LISTING)).fetchone() for cutoff in (a - 1, a, b)]
        superseded = port.lake.execute("SELECT by_admission_id FROM lake.world.superseded")
        replaced = superseded.fetchall()
        recorded = [row[0] for row in log.read("SELECT recorded_us FROM event ORDER BY seq")]
        port.close()
    assert (stamps, b > a) == ([(1, a), (1, b)], True)
    assert recorded == sorted(set(recorded))
    assert seen == [(0, None), (3, 1.0), (3, 2.0)]
    assert replaced == [(correction.admission_id,)]


def _one_snapshot(root, refused: bool) -> None:
    """Admissions in one block share one snapshot, each keeping its own admission and event, one
    whose rows never win against the block's own writes included; a refusal inside commits those
    made before it."""
    with HostLog.open(root) as log:
        port = open_store_fixture(root, log)
        yf = log.require_lineage("provider", "yf")
        before = port.lake.execute("SELECT max(snapshot_id) FROM lake.snapshots()").fetchone()[0]
        made = []

        def block() -> None:
            with port.admitting():
                for close, day in ((1.0, 1), (2.0, 2), (0.5, 1), (0.5, 1)):
                    with stage(root, "raw_bar", yf, bars(2, close=close, day=day)) as staged:
                        port.commit(staged)
                    made.append(staged.admission_id)
                if refused:  # a provider no lineage registers
                    with stage(root, "raw_bar", str(uuid.UUID(int=9)), bars(1)) as unknown:
                        port.commit(unknown)

        if refused:
            with pytest.raises(DataError, match="no provider lineage"):
                block()
        else:
            block()
        snapshots = port.lake.execute(
            "SELECT snapshot_id FROM lake.snapshots() WHERE snapshot_id > ?", [before]
        ).fetchall()
        info = port.lake.execute(
            "SELECT commit_extra_info FROM lake.snapshots() WHERE snapshot_id > ?", [before]
        ).fetchone()[0]
        admitted = [
            tuple(row) for row in log.read("SELECT admission_id, catalog_snapshot FROM admission")
        ]
        rows = port.lake.execute(
            "SELECT admission_id, count(*) FROM lake.world.raw_bar GROUP BY ALL ORDER BY ALL"
        ).fetchall()
        newest = port.lake.execute("SELECT max(close) FROM raw_bar_asof(?)", [2**62]).fetchone()
        superseded = port.lake.execute(
            "SELECT DISTINCT isfinite(superseded_asof), by_admission_id"
            " FROM lake.world.superseded ORDER BY ALL"
        ).fetchall()
        visible = port.lake.execute("SELECT DISTINCT close FROM raw_bar_versions ORDER BY 1")
        history = visible.fetchall()
        port.close()
    assert len(snapshots) == 1
    assert [event["subject_id"] for event in owed_events(info)] == made
    assert sorted(admitted) == sorted((made_id, snapshots[0][0]) for made_id in made)
    assert rows == sorted((made_id, 2) for made_id in made[:3])
    assert newest == (2.0,) and history == [(1.0,), (2.0,)]
    assert superseded == [(False, made[2]), (True, made[1])]


def _published_once_they_commit(root) -> None:
    """A record naming a block's rows is published once a block that opened commits them: never
    for one rolled back, and a block whose transaction never opened leaves none to join."""
    with HostLog.open(root) as log:
        port = open_store_fixture(root, log)
        yf = log.require_lineage("provider", "yf")
        published: list[int] = []
        versions: list[pa.Table] = []

        def block(interrupted: bool) -> list[int]:
            with port.admitting():
                port.publish("raw_bar", yf, bars(1), capture_versions=versions.append)
                count = "SELECT count(*) FROM admission"
                port.after_commit(lambda: published.append(log.read(count)[0][0]))
                inside = list(published)
                if interrupted:
                    raise KeyboardInterrupt
            return inside

        port.lake.execute("BEGIN")  # an open transaction refuses the next block's
        with pytest.raises(duckdb.TransactionException), port.admitting():
            pass
        port.lake.execute("ROLLBACK")
        with pytest.raises(KeyboardInterrupt):
            block(interrupted=True)
        rolled_back = list(published)
        inside = block(interrupted=False)
        assert len(versions) == 1
        retained = port.publish("raw_bar", yf, bars(1, close=2.0), capture_versions=versions.append)
        repeated = port.publish("raw_bar", yf, bars(1, close=2.0), capture_versions=versions.append)
        assert retained.snapshot is not None and repeated.snapshot is None
        assert versions[1].equals(versions[2])
        [(winner,), (older,)] = port.lake.execute(
            "SELECT CAST(version_id AS VARCHAR) FROM lake.world.raw_bar ORDER BY close"
        ).fetchall()
        assert [str(receipt["version_id"][0].as_py()) for receipt in versions] == [
            winner,
            older,
            older,
        ]
        port.close()
    assert (rolled_back, inside, published) == ([], [], [1])


def _legacy_rows_read_the_blocks_own_sessions(root) -> None:
    """A legacy row counts its lag from the sessions its block admitted before it, though an
    earlier legacy row of the block read the sessions before they were written; the block's
    commit leaves no lookup it held behind."""
    with HostLog.open(root) as log:
        port = seed(root, log, [("2024-01-05", "21:00:00", False)])
        calendar = log.require_lineage("provider", "calendar")
        yf = log.require_lineage("provider", "yf")
        market = port.lake.execute("SELECT market_id FROM lake.world.market").fetchone()[0]
        bar, rule = {"listing_id": LISTING, "adjusted_close": 0.5} | WRITTEN, ("yf-close", 1)
        later = {"market_id": str(market), "session_date": "2024-01-08", "half_day": False}
        later |= {"close_utc": "2024-01-08 21:00:00+00"}
        with port.admitting():
            port.publish("raw_bar", yf, arrow([bar | {"session_date": "2024-01-05"}]), rule)
            port.publish("session", calendar, arrow([later]))
            port.publish("raw_bar", yf, arrow([bar | {"session_date": "2024-01-08"}]), rule)
            port.publish("session", calendar, arrow([later | {"session_date": "2024-01-09"}]))
        known = port.lake.execute(
            "SELECT list(strftime(known_asof, '%d %H') ORDER BY session_date)"
            " FROM lake.world.raw_bar"
        ).fetchone()[0]
        held = port.lake.execute(
            "SELECT count(*) FROM duckdb_tables() WHERE temporary AND table_name IN"
            " ('session_current', 'listing_market')"
        ).fetchone()[0]
        port.close()
    assert known == ["05 22", "08 22"]  # each an hour after its own session's close
    assert held == 0  # the last session write left its lookup stale, and the commit dropped it


RECEIPT_BYTES = "1e03c644afd3a4fe87d8c420b1193c6a238e1bf3d96de6db4b1221483143d8ca"
"""The sha256 of `_receipts_keep_their_bytes`' receipts, read at the store's base and head alike."""


def _minted(value: object) -> bool:
    """Whether a value is an id a fresh root mints anew: a UUIDv7, never a listing's own UUIDv5."""
    try:
        return uuid.UUID(str(value)).version == 7
    except ValueError:
        return False


def _receipts_keep_their_bytes(root) -> None:
    """A block's admission receipts keep their bytes under a fixed clock: each event, the world
    rows it wrote, the versions it superseded and the writes it saw again, every minted id and
    catalog snapshot mapped one to one in the order they appear."""
    with pytest.MonkeyPatch.context() as fixed:
        # after the root's own creation: the log's clock then counts from it by one each read
        fixed.setattr(host, "wall_time_ns", lambda: 4_102_444_800_000_000_000)  # 2100-01-01 UTC
        with HostLog.open(root) as log:
            received, world = _block_receipts(root, log)
    tokens: dict[str, str] = {}

    def mapped(value, kind=None):
        """A minted value or snapshot by its first appearance, the same value always the same."""
        kind = kind or ("id" if _minted(value) else None)
        if kind:
            return (
                value
                if value is None
                else tokens.setdefault(f"{kind}:{value}", f"{kind}{len(tokens)}")
            )
        if isinstance(value, dict):
            return {key: mapped(item, MINTED_FIELDS.get(key)) for key, item in value.items()}
        return [mapped(item) for item in value] if isinstance(value, list) else value

    receipt = mapped({"events": received, "world": world})  # events, then rows in key order
    for table in ("superseded", "rewritten"):  # their order is the engine's: read in token order
        receipt["world"][table].sort()
    admissions = {event["subject_id"] for event in receipt["events"]}
    rows = [
        row
        for table in ("session", "raw_bar", "provider_symbol")
        for row in receipt["world"][table]
    ]
    versions = {row[-1] for row in rows}
    assert {row[-2] for row in rows} <= admissions  # each row names an admission the log holds
    assert {row[-1] for row in receipt["world"]["superseded"]} <= versions  # and replaces a row
    assert {row[-1] for row in receipt["world"]["rewritten"]} <= versions  # or sees one again
    assert len({event["attrs"]["catalog_snapshot"] for event in receipt["events"][-5:]}) == 1
    assert receipt["world"]["superseded"] and receipt["world"]["rewritten"]
    digest = hashlib.sha256(json.dumps(receipt, sort_keys=True).encode()).hexdigest()
    assert digest == RECEIPT_BYTES, digest


MINTED_FIELDS = {"catalog_snapshot": "snapshot", "trace_id": "trace", "span_id": "trace"}
"""The receipt fields a fresh root numbers or draws anew, beside its UUIDv7 ids."""


def _block_receipts(root, log) -> tuple[list[dict], dict[str, list[list[str]]]]:
    """One block's admissions, a legacy row over the block's own session, a supersession, a
    value written again and an interval among them; their events and the world they wrote."""
    port = seed(root, log, [("2024-01-05", "21:00:00", False)])
    calendar = log.require_lineage("provider", "calendar")
    yf = log.require_lineage("provider", "yf")
    market = port.lake.execute("SELECT market_id FROM lake.world.market").fetchone()[0]
    bar, rule = {"listing_id": LISTING, "session_date": "2024-01-05"}, ("yf-close", 1)
    changed = bar | {"adjusted_close": 0.6, "source_observed_at": "2024-02-02 00:00:00+00"}
    day = {"market_id": str(market), "session_date": "2024-01-08", "half_day": False}
    symbol = {"listing_id": LISTING, "symbol": "AAA", "valid_from": "2024-01-05"}
    with port.admitting():
        port.publish("raw_bar", yf, arrow([bar | {"adjusted_close": 0.5} | WRITTEN]), rule)
        port.publish("session", calendar, arrow([day | {"close_utc": "2024-01-08 21:00:00+00"}]))
        later = bar | {"session_date": "2024-01-08", "adjusted_close": 0.5} | WRITTEN
        port.publish("raw_bar", yf, arrow([changed, later]), rule)  # supersedes the first
        again = changed | {"source_observed_at": "2024-02-03 00:00:00+00"}
        port.publish("raw_bar", yf, arrow([again]), rule)  # the same value, written again
        port.publish("provider_symbol", yf, arrow([symbol | {"valid_to": "2024-01-08"}]), rule)
    events = log.read(
        "SELECT * FROM event WHERE type IN (SELECT type FROM event_type_name"
        " WHERE named = 'admission.committed') ORDER BY seq"
    )
    received = []
    for row in events:
        event = dict(zip(row.keys(), row, strict=True))
        del event["seq"]  # numbered among each log's other events
        received.append(event | {"attrs": json.loads(event["attrs"])})
    world = {}
    for table in ("session", "raw_bar", "provider_symbol", "superseded", "rewritten"):
        order = f"ORDER BY {', '.join(WORLD[table].key)}, known_asof" if table in WORLD else ""
        query = f"SELECT * EXCLUDE (version_id), version_id FROM lake.world.{table} {order}"
        world[table] = [
            [str(value) for value in row] for row in port.lake.execute(query).fetchall()
        ]
    port.close()
    return received, world


def _check_a_reader_publishes_one_admission(root, chunks):
    with HostLog.open(root) as log, closing(open_store_fixture(root, log)) as port:
        yf = log.require_lineage("provider", "yf")
        rows = bars(2)
        if chunks == "duplicate":

            def admit_then_repeat():
                port.publish("raw_bar", yf, bars(1))
                repeated = pa.RecordBatchReader.from_batches(rows.schema, rows.to_batches() * 2)
                port.publish("raw_bar", yf, repeated)

            with pytest.raises(DataError, match="appears twice in one admission"), port.admitting():
                admit_then_repeat()
            expected = 1
        else:
            reader = rows.to_reader(max_chunksize=2 // chunks)
            assert port.publish("raw_bar", yf, reader).rows == 2
            expected = 2
        [(count, admissions)] = port.lake.execute(
            "SELECT count(*), count(DISTINCT admission_id) FROM lake.world.raw_bar"
        ).fetchall()
        assert (count, admissions) == (expected, 1)


def _check_arrow_results_publish_as_one_admission(root, *, dictionary=False):
    cells = pa.table(
        {
            "artifact_id": ["risk-a", "risk-a"],
            "listing_i": [MOVED, LISTING],
            "listing_j": [LISTING, LISTING],
            "value": [0.25, 0.5],
        }
    )
    if dictionary:
        cells = pa.table(
            {
                name: cells[name].dictionary_encode()
                for name in ("artifact_id", "listing_i", "listing_j")
            }
            | {"value": cells["value"]}
        )
    axis = pa.table(
        {"artifact_id": ["risk-a", "risk-a"], "position": [1, 0], "listing_id": [MOVED, LISTING]}
    )
    with HostLog.open(root) as log, closing(open_store_fixture(root, log)) as port:
        publish = getattr(port, "publish_results", None)
        assert callable(publish), "the writer has no direct Arrow results admission"
        before = port.lake.execute("SELECT max(snapshot_id) FROM lake.snapshots()").fetchall()[0][0]
        execute = duckdb.DuckDBPyConnection.execute
        inserts = []
        probes = []

        def record_insert(connection, query, *args, **kwargs):
            if query.startswith("INSERT INTO lake.results.risk_covariance_"):
                inserts.append(query)
            if query.startswith("SELECT 1 FROM lake.results.risk_covariance_"):
                probes.append((query, args))
            return execute(connection, query, *args, **kwargs)

        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(duckdb.DuckDBPyConnection, "execute", record_insert)
            result = publish({"risk_covariance_cell": cells, "risk_covariance_order": axis})
        assert (result.snapshot, result.rows) == (before + 1, 4)
        assert len(inserts) == 2 and all("ORDER BY" not in insert for insert in inserts)
        assert len(probes) == 2
        assert all(
            "t.artifact_id IN (?)" in query and args == (("risk-a",),) for query, args in probes
        )
        with pytest.raises(DataError, match="already holds rows of these keys"):
            publish({"risk_covariance_cell": cells, "risk_covariance_order": axis})
        assert port.lake.execute("SELECT max(snapshot_id) FROM lake.snapshots()").fetchall() == [
            (result.snapshot,)
        ]
        assert port.lake.execute(
            "SELECT listing_i::VARCHAR, listing_j::VARCHAR, value"
            " FROM lake.results.risk_covariance_cell ORDER BY listing_i, listing_j"
        ).fetchall() == [(LISTING, LISTING, 0.5), (MOVED, LISTING, 0.25)]
        assert port.lake.execute(
            "SELECT position, listing_id::VARCHAR FROM lake.results.risk_covariance_order"
            " ORDER BY position"
        ).fetchall() == [(0, LISTING), (1, MOVED)]
        [(attrs,)] = log.read(
            "SELECT attrs FROM event WHERE type IN (SELECT type FROM event_type_name"
            " WHERE named = 'admission.committed')"
        )
        assert json.loads(attrs)["tables"] == {
            "risk_covariance_cell": 2,
            "risk_covariance_order": 2,
        }
        if dictionary:
            ordered = pa.table(
                {
                    "artifact_id": pa.DictionaryArray.from_arrays([0, 0], ["risk-b"]),
                    "listing_i": pa.DictionaryArray.from_arrays([0, 1], [LISTING, MOVED]),
                    "listing_j": pa.DictionaryArray.from_arrays([0, 0], [LISTING, MOVED]),
                    "value": [0.3, 0.7],
                }
            )
            duplicate = ordered.take(pa.array([0, 0, 1])).combine_chunks()
            with pytest.raises(DataError, match="appears twice in one admission"):
                publish({"risk_covariance_cell": duplicate})
            assert port.lake.execute(
                "SELECT max(snapshot_id) FROM lake.snapshots()"
            ).fetchall() == [(result.snapshot,)]
            admitted = publish({"risk_covariance_cell": ordered})
            assert (admitted.snapshot, admitted.rows) == (result.snapshot + 1, 2)
            assert port.lake.execute(
                "SELECT listing_i::VARCHAR, listing_j::VARCHAR, value"
                " FROM lake.results.risk_covariance_cell WHERE artifact_id = 'risk-b'"
                " ORDER BY listing_i, listing_j"
            ).fetchall() == [(LISTING, LISTING, 0.3), (MOVED, LISTING, 0.7)]


def _check_panel_part_admission_and_workspace_holds(root):
    rows = pa.table(
        {
            "session_date": pa.array([date(2024, 1, 3), date(2024, 1, 2)], type=pa.date32()),
            "listing_id": ["second", "first"],
            "row_hash": ["sha-second", "sha-first"],
            "materialization_receipt_hash": ["original", "original"],
            "not_lexical": [-0.0, None],
            "another_factor": [None, 3.5],
        }
    ).replace_schema_metadata({b"semantic": b"original"})
    content = "blake3:" + "a" * 64
    with HostLog.open(root) as log, closing(open_store_fixture(root, log)) as port:
        for workspace in ("w1", "w2"):
            log.record("workspace.created", ("workspace", workspace), {"name": workspace})
        first = port.publish_panel_part(rows, content_hash=content, workspace="w1")
        retry = port.publish_panel_part(rows, content_hash=content, workspace="w1")
        replay = rows.set_column(
            rows.schema.get_field_index("materialization_receipt_hash"),
            "materialization_receipt_hash",
            pa.array(["later", "later"]),
        )
        held = port.publish_panel_part(replay, content_hash=content, workspace="w2")
        assert first == retry == held
        assert first.catalog_snapshot > 0
        bodies = log.read("SELECT artifact_id FROM artifact WHERE content_digest = ?", (content,))
        assert [row[0] for row in bodies] == [first.artifact_id]
        holds = log.read(
            "SELECT root_id FROM live_ref WHERE artifact_id = ? AND root_kind = 'workspace'"
            " ORDER BY root_id",
            (first.artifact_id,),
        )
        assert [row[0] for row in holds] == ["w1", "w2"]
        restored = port.read_panel_part(first.artifact_id)
        assert restored.equals(rows, check_metadata=True)
        assert math.copysign(1.0, restored["not_lexical"][0].as_py()) == -1.0

        projected = port.read_panel_part(
            first.artifact_id,
            columns=("not_lexical", "session_date"),
            start_session=date(2024, 1, 2),
            end_session=date(2024, 1, 3),
            sessions=(date(2024, 1, 2), date(2024, 1, 3)),
            listings=("first", "second"),
        )
        assert projected.equals(rows.select(("not_lexical", "session_date")), check_metadata=True)
        assert math.copysign(1.0, projected["not_lexical"][0].as_py()) == -1.0
        assert port.read_panel_part(
            first.artifact_id, sessions=(date(2024, 1, 2),), listings=("first",)
        ).equals(rows.slice(1), check_metadata=True)
        for different in (
            rows.replace_schema_metadata({b"semantic": b"different"}),
            replay.set_column(
                rows.schema.get_field_index("not_lexical"), "not_lexical", pa.array([0.0, None])
            ),
        ):
            with pytest.raises(DataError, match="Panel part commitment conflict"):
                port.publish_panel_part(different, content_hash=content, workspace="w1")
        assert port.read_panel_part(first.artifact_id).equals(rows, check_metadata=True)


def _next_process(root: Path) -> None:
    """Leave this process's proofs and file records as a new Task process starts: only the data
    root's journals on disk remain."""
    content_store.release_verified_process_cache()
    verified_facts.release_file_facts(root)
    verified_facts._DATA_ROOTS.discard(Path(os.path.abspath(root)))
    verified_facts._PROCESS.clear()


def _sealed_reads(port: StorePort, artifact_id: str, rows: pa.Table) -> int:
    """Read the body whole in a fresh process and count the seal proofs the read ran."""
    with collect() as ledger:
        assert port.read_panel_part(artifact_id).equals(rows)
    return sum(
        row["count"]
        for row in readout(ledger)["spans"]
        if (row["category"], row["detail"]) == ("verify", "panel_body_seal")
    )


def _a_panel_body_is_proved_once_across_processes(root: Path) -> None:
    """A Task process reads a Panel body another process of its data root proved, by its files'
    trusted digests, without its rows: across idle maintenance and a new stamp, never a change."""
    with ConfigMonkeyPatch.context() as monkeypatch:
        monkeypatch.setenv("ALPHALATTICE_DATA_ROOT", str(root))  # its journals, as a Task's
        monkeypatch.setattr(file_facts, "RACY_SECONDS", 0.0)
        monkeypatch.setattr(verified_facts, "RACY_SECONDS", 0.0)
        rows = pa.table(
            {
                "session_date": pa.array([date(2024, 1, 2), date(2024, 1, 3)], type=pa.date32()),
                "listing_id": ["first", "second"],
                "value": [1.5, None],
            }
        )
        proofs = []
        with HostLog.open(root) as log, closing(open_store_fixture(root, log)) as port:
            log.record("workspace.created", ("workspace", "w1"), {"name": "w1"})
            part = port.publish_panel_part(rows, content_hash="blake3:" + "b" * 64, workspace="w1")
            (body,) = (folder := Path(root) / "data" / "results" / "panel_part").glob("*.parquet")
            other = rows.set_column(2, "value", pa.array([2.5, None]))
            port.publish_panel_part(other, content_hash="blake3:" + "c" * 64, workspace="w1")
            admitted = sorted(folder.glob("*.parquet"))
            record, verified = panel_catalog.record_files_fact, file_facts.FileDigestTrust.verified

            def rewritten(trust, path, handle=None, **read):  # in place, as its digest is read
                with body.open("r+b") as held:
                    wire = held.read()
                    held.seek(0)
                    held.write(wire.replace(b"duckdb", b"DUCKDB", 1))
                os.utime(body, ns=(settled - 10**9, settled - 10**9))
                return verified(trust, path, handle, **read)

            def replaced(files, kind, value):  # a third version lands as the proof is kept
                monkeypatch.setattr(file_facts.FileDigestTrust, "verified", rewritten)
                try:
                    record(files, kind, value)
                finally:
                    monkeypatch.setattr(file_facts.FileDigestTrust, "verified", verified)

            for change in ("proved", "carried", "maintained", "restamped", "changed", "replaced"):
                if change == "maintained":  # two small files: a merge candidate it leaves alone
                    port.maintain()
                    assert sorted(folder.glob("*.parquet")) == admitted
                settled = body.stat().st_mtime_ns - 10**9
                if change == "changed":  # the footer's writer name, which no read checks
                    body.write_bytes(body.read_bytes().replace(b"DuckDB", b"duckdb", 1))
                    monkeypatch.setattr(panel_catalog, "record_files_fact", replaced)
                if change == "replaced":
                    monkeypatch.setattr(panel_catalog, "record_files_fact", record)
                if change in {"restamped", "changed"}:
                    os.utime(body, ns=(settled, settled))
                _next_process(root)
                if change == "changed":  # the read that met the third version refuses it
                    with pytest.raises(DataError, match="Panel part commitment conflict"):
                        _sealed_reads(port, part.artifact_id, rows)
                    proofs.append(None)
                else:
                    proofs.append(_sealed_reads(port, part.artifact_id, rows))
        assert proofs == [1, 0, 0, 0, None, 1]


def _a_later_member_changed_in_place_is_never_carried(root: Path) -> None:
    """A proof over two files is carried only at the versions observed: a later member rewritten
    in place as its digest is read keeps none, and the same versions unmoved keep it."""
    with ConfigMonkeyPatch.context() as monkeypatch:
        monkeypatch.setenv("ALPHALATTICE_DATA_ROOT", str(root))
        monkeypatch.setattr(file_facts, "RACY_SECONDS", 0.0)
        monkeypatch.setattr(verified_facts, "RACY_SECONDS", 0.0)
        past = time.time_ns() - 10**10
        members = [root / "results" / name for name in ("first.bin", "second.bin")]
        for member in members:
            member.parent.mkdir(parents=True, exist_ok=True)
            member.write_bytes(member.name.encode() * 64)
            os.utime(member, ns=(past, past))

        def observed() -> list[tuple[Path, file_facts.Stamp]]:
            return [(path, verified_facts.file_proof_observation(path)[1]) for path in members]

        verified = file_facts.FileDigestTrust.verified

        def rewritten(trust, path, handle=None, **read):  # the later member, as it is hashed
            if Path(path) == members[1]:
                with members[1].open("r+b") as held:
                    held.write(b"X")
                os.utime(members[1], ns=(past, past))
            return verified(trust, path, handle, **read)

        before = observed()
        monkeypatch.setattr(file_facts.FileDigestTrust, "verified", rewritten)
        verified_facts.record_files_fact(before, "a-proof", "sealed")
        monkeypatch.setattr(file_facts.FileDigestTrust, "verified", verified)
        assert verified_facts.files_fact(observed(), "a-proof") is None
        verified_facts.record_files_fact(observed(), "a-proof", "sealed")
        assert verified_facts.files_fact(observed(), "a-proof") == "sealed"


@pytest.mark.parametrize(
    ("empty", "earlier"),
    [
        pytest.param(
            (61_440, 69_632),
            "blake3:93015e907675b4c9654b9a18aff29bb41bd32ab4d050400bb0bad1f74c99a794",
            id="across-the-readers-cut",
        ),
        pytest.param(
            (8_192, 20_480),
            "blake3:240a174134ad883c004d45ca45543c88632d166fc9017a64795ecb82f0f2b0a9",
            id="within-one-read",
        ),
    ],
)
@pytest.mark.proves("data_layer.a_panel_digest_stored_before_its_canonical_form_still_reads")
def test_a_one_buffer_digest_reads_back_past_an_empty_stretch(root, empty, earlier):
    """requirement: a digest sealed from one buffer reads back past an empty stretch."""
    count, (first, end) = 70_001, empty
    text = ["" if first <= i < end else f"L{i % 997:04d}-{'x' * (i % 5)}" for i in range(count)]
    rows = pa.table(
        {
            "session_date": pa.array([date(2024, 1, 2)] * count, type=pa.date32()),
            "listing_id": text,
            "value": pa.array([float(i % 97) for i in range(count)]),
        }
    )
    # `earlier` is what develop's own panel_catalog.py sealed for these rows fed as one chunk:
    # the batch before the empty rows took its padding from the text after them.
    assert panel_catalog._array_seal(rows)[0] != earlier
    with HostLog.open(root) as log, closing(open_store_fixture(root, log)) as port:
        log.record("workspace.created", ("workspace", "w1"), {"name": "w1"})
        part = port.publish_panel_part(rows, content_hash="blake3:" + "c" * 64, workspace="w1")
        panel_catalog.verify_panel_body(port.lake, part.artifact_id, rows.schema, earlier, count)


@pytest.mark.proves("data_layer.a_panel_digest_stored_before_its_canonical_form_still_reads")
def test_a_digest_stored_from_a_readers_cuts_reads_back_and_a_changed_body_never_does(root):
    """requirement: a digest stored from a reader's cuts reads back; a changed body never does."""
    count = 70_001
    rows = pa.table(
        {
            "session_date": pa.array([date(2024, 1, 2)] * count, type=pa.date32()),
            "listing_id": [f"L{i % 997:04d}-{'x' * (i % 5)}" for i in range(count)],
            "value": pa.array([float(i % 97) for i in range(count)]),
        }
    )
    content = "blake3:" + "b" * 64
    with HostLog.open(root) as log, closing(open_store_fixture(root, log)) as port:
        log.record("workspace.created", ("workspace", "w1"), {"name": "w1"})
        part = port.publish_panel_part(rows, content_hash=content, workspace="w1")
        query, parameters, _ = panel_catalog.panel_part_projection(part.artifact_id, rows.schema)

        def read() -> object:
            with port.lake.sql(query, params=parameters).to_arrow_reader(
                panel_catalog._SEAL_READ_ROWS
            ) as batches:
                cast_rows = (b.rename_columns(rows.schema.names).cast(rows.schema) for b in batches)
                return panel_catalog._feed_cut_seal(rows.schema, cast_rows)[0]

        stored = read()  # as the seal stored it before: cut where the reader cut its reads
        canonical = panel_catalog._array_seal(rows)[0]
        assert stored != canonical, "the reader's cuts must have moved the earlier seal"

        def seal_reads(digest: str) -> int:
            with collect() as ledger:
                panel_catalog.verify_panel_body(
                    port.lake, part.artifact_id, rows.schema, digest, count
                )
            return sum(
                row["count"]
                for row in readout(ledger)["spans"]
                if (row["category"], row["detail"]) == ("verify", "panel_body_seal")
            )

        assert seal_reads(canonical) == 1, "a canonical digest never reaches the compatibility read"
        assert seal_reads(stored) == 2
        # What the writer before stored for these rows fed in reads of 4,096 with buffers of
        # their own, as develop's own panel_catalog.py computed it; the store reads it back cut
        # where its reader cuts.
        earlier = "blake3:891ff67f596e3768ba63d34a01e538844be15567fb11f588cd13a16aca85b8d3"
        assert seal_reads(earlier) == 3
        listing = "value_" + b"listing_id".hex()
        port.lake.execute(
            f"UPDATE {panel_catalog.PART_ROWS} SET {listing} = ? WHERE artifact_id = ?"
            " AND row_no = ?",
            ("L0000-changed", part.artifact_id, count - 1),
        ).complete()
        for digest in (stored, canonical, earlier):
            with pytest.raises(DataError, match="Panel part commitment conflict"):
                panel_catalog.verify_panel_body(
                    port.lake, part.artifact_id, rows.schema, digest, count
                )


def _a_panel_read_under_the_log_never_waits_for_a_commit(root):
    """The Host that made the catalog reads its Panel under the log, as `workspace show` does. A
    commit holds the store's writer while it waits for the log, so a read that asked for the
    writer here would be refused by the order the locks are taken in (`devtools.testing`)."""
    rows = pa.table({"session_date": pa.array([date(2024, 1, 2)]), "listing_id": ["first"]})
    kept = "blake3:" + "a" * 64
    assert not (root / "machine" / "catalog.sqlite").exists()  # this Host makes it
    history.open_history("w1", "Workspace", root.parent, root)
    port = history.store()
    part = port.publish_panel_part(rows, content_hash=kept, workspace="w1")
    binding = PanelStorageBinding(part.artifact_id, part.catalog_snapshot)
    with port.log.reading():
        assert open_panel_catalog_part(root.parent, binding, kept).rows().equals(rows)
    history.close_history()


def _a_write_goes_on_while_the_log_reader_answers(root):
    """Another thread commits while the reader's process has each read to answer, however long."""
    asked = []

    def answer(reader, name, **_filters):
        writing = threading.Thread(target=history.held(root).flush)
        writing.start()
        writing.join(2)
        asked.append((name, writing.is_alive()))
        raise DataError("no answer", code="data_layer.history_unavailable")

    history.open_history("w1", "Workspace", root.parent, root)
    with pytest.MonkeyPatch.context() as slow:
        slow.setattr(reading.LogReader, "read", answer)
        slow.setattr(asking.StatementReader, "read", answer)
        for ask in (
            history.read_experience,
            history.read_forward_record,
            partial(history.read_as_of, 1),
            partial(history.read_sql, statement="SELECT 1"),
            partial(history.selection, {"universe": "u", "cutoff_us": 1}, actor=("agent", "A")),
            partial(history.read_study_measures, ["sharpe"]),
        ):
            with suppress(DataError):
                ask()
    names = (
        "trials_and_notes",
        "forward_record",
        "as_of",
        "sql",
        "market_condition",
        "study_measures",
    )
    assert asked == [(name, False) for name in names]
    history.close_history()


def _a_read_keeps_one_state_while_the_log_is_written(root):
    """A note the Host commits after a read's first statement is not in its second."""
    trials = reading.experience
    with (
        HostLog.open(root) as log,
        closing(reading.reading_session(root)) as session,
        pytest.MonkeyPatch.context() as beside,
    ):
        by = {"workspace": "w1", "actor": ("agent", "A")}
        log.record("workspace.created", ("workspace", "w1"), {"name": "w1"})
        log.record("goal.set", ("goal", "g"), {"title": "A goal"}, **by)
        log.flush()

        def then_a_note(con, **filters):
            found = trials(con, **filters)
            log.record("lesson.recorded", ("goal", "g"), text="Learned meanwhile", **by)
            log.flush()
            return found

        beside.setattr(reading, "experience", then_a_note)
        assert reading.answer(session, "trials_and_notes", {}) == ([], [])
        beside.undo()
        assert len(reading.answer(session, "trials_and_notes", {})[1]) == 1


def _built(tool: str) -> dict:
    """A producer's own event: a tool it called."""
    return envelope("tool.call", attrs={"tool": tool})


def _hand_over(port: StorePort, yf: str, event: dict, *, keep: bool = True) -> None:
    """A block that admits one bar and hands over an event."""
    with port.admitting(keep=keep):
        port.publish("raw_bar", yf, bars(1))
        port.owe(event)


def _told(log: HostLog) -> list[tuple[str, str | None, int]]:
    """Each admission's and each producer's event in the log's order: its type, tool, snapshot."""
    rows = log.read(
        "SELECT type, attrs ->> 'tool' AS tool, attrs ->> 'catalog_snapshot' AS snapshot FROM event"
        " WHERE type IN ('admission.committed', 'tool.call') ORDER BY seq"
    )
    return [(row["type"], row["tool"], int(row["snapshot"])) for row in rows]


def _follows_its_block(port, yf, monkeypatch):
    """After every admission of its block, one handed over later included."""
    with port.admitting():
        port.publish("raw_bar", yf, bars(1))
        port.owe(_built("first"))
        port.publish("raw_bar", yf, bars(2))
    return ["admission.committed", "admission.committed", "first"]


def _outlives_a_stop(port, yf, monkeypatch):
    """The process stops between the commit and the log; the next start writes it."""

    def stopped(*_, **__):
        raise KeyboardInterrupt

    with monkeypatch.context() as stop:
        stop.setattr(storeport, "repair", stopped)
        with pytest.raises(KeyboardInterrupt):
            _hand_over(port, yf, _built("first"))
    assert _told(port.log) == []
    return ["admission.committed", "first"]


def _stands_without_a_snapshot(port, yf, monkeypatch):
    """A block that wrote no row has no snapshot to carry it."""
    port.publish("raw_bar", yf, bars(1))
    _hand_over(port, yf, _built("first"))  # its bar is held already
    return ["admission.committed", "first"]


def _goes_with_its_block(port, yf, monkeypatch):
    """A block taken back takes its event back."""
    _hand_over(port, yf, _built("first"), keep=False)
    return []


def _is_refused_at_once(port, yf, monkeypatch, *, event, refusal):
    """One the log would refuse is refused before the commit; after it, it could not be written."""
    with pytest.raises(refusal):
        _hand_over(port, yf, event)
    return ["admission.committed"]


_refused_by_its_type = partial(_is_refused_at_once, event=envelope("tool.call"), refusal=DataError)
_refused_by_its_projection = partial(
    _is_refused_at_once,
    event=envelope("step.completed", ("task", "none"), {"step": "s"}),
    refusal=sqlite3.IntegrityError,
)


def _a_producers_event_is_written_once(root, told):
    """An event handed to a block is in the log once, naming its snapshot, exactly when the block's
    rows are committed, whatever stops in between."""
    with HostLog.open(root) as log:
        port = open_store_fixture(root, log)
        with pytest.MonkeyPatch.context() as patch:
            expected = told(port, log.require_lineage("provider", "yf"), patch)
        port.close()
        port = open_store_fixture(root, log)
        events = _told(log)
        newest = port.lake.execute("SELECT max(snapshot_id) FROM lake.snapshots()").fetchone()[0]
        again = repair(log, port.lake)
        port.close()
    assert [tool or kind for kind, tool, _ in events] == expected
    assert again == []
    assert {snapshot for *_, snapshot in events} <= {newest}


@pytest.mark.proves("data_layer.one_block_of_admissions_is_one_snapshot")
@pytest.mark.parametrize(
    "scenario",
    [
        pytest.param(
            partial(_a_producers_event_is_written_once, told=_follows_its_block),
            id="event-after-its-admissions",
            marks=pytest.mark.proves("data_layer.repair_appends_each_owed_event_once"),
        ),
        pytest.param(
            partial(_a_producers_event_is_written_once, told=_outlives_a_stop),
            id="event-a-stop-before-the-log",
            marks=pytest.mark.proves("data_layer.repair_appends_each_owed_event_once"),
        ),
        pytest.param(
            partial(_a_producers_event_is_written_once, told=_stands_without_a_snapshot),
            id="event-no-row-written",
            marks=pytest.mark.proves("data_layer.repair_appends_each_owed_event_once"),
        ),
        pytest.param(
            partial(_a_producers_event_is_written_once, told=_goes_with_its_block),
            id="event-a-block-taken-back",
            marks=pytest.mark.proves("data_layer.repair_appends_each_owed_event_once"),
        ),
        pytest.param(
            partial(_a_producers_event_is_written_once, told=_refused_by_its_type),
            id="event-its-type-refuses",
            marks=pytest.mark.proves("data_layer.repair_appends_each_owed_event_once"),
        ),
        pytest.param(
            partial(_a_producers_event_is_written_once, told=_refused_by_its_projection),
            id="event-its-projection-refuses",
            marks=pytest.mark.proves("data_layer.repair_appends_each_owed_event_once"),
        ),
        pytest.param(partial(_one_snapshot, refused=False), id="whole"),
        pytest.param(partial(_one_snapshot, refused=True), id="a-refusal-inside"),
        pytest.param(_published_once_they_commit, id="a-record-naming-its-rows"),
        pytest.param(_legacy_rows_read_the_blocks_own_sessions, id="its-own-sessions"),
        pytest.param(_receipts_keep_their_bytes, id="receipt-bytes"),
        pytest.param(_check_arrow_results_publish_as_one_admission, id="results-arrow"),
        pytest.param(_check_panel_part_admission_and_workspace_holds, id="panel-holds"),
        pytest.param(
            _a_panel_read_under_the_log_never_waits_for_a_commit,
            id="panel-read-under-the-log",
            marks=pytest.mark.proves(
                "data_layer.a_panel_read_under_the_log_never_waits_for_a_commit"
            ),
        ),
        pytest.param(
            _a_write_goes_on_while_the_log_reader_answers,
            id="write-beside-the-log-reader",
            marks=pytest.mark.proves("data_layer.heavy_work_runs_beside_the_writer"),
        ),
        pytest.param(
            _a_read_keeps_one_state_while_the_log_is_written,
            id="read-beside-a-write",
            marks=pytest.mark.proves("data_layer.a_read_keeps_one_state_of_the_log"),
        ),
        pytest.param(
            _a_panel_body_is_proved_once_across_processes,
            id="panel-proof-carried",
            marks=pytest.mark.proves("data_layer.a_panel_body_is_proved_once_across_processes"),
        ),
        pytest.param(
            _a_later_member_changed_in_place_is_never_carried,
            id="later-member-changed",
            marks=pytest.mark.proves("data_layer.a_panel_body_is_proved_once_across_processes"),
        ),
        pytest.param(
            partial(_check_arrow_results_publish_as_one_admission, dictionary=True),
            id="results-dictionary-arrow",
        ),
        pytest.param(
            partial(_check_a_reader_publishes_one_admission, chunks=1), id="publish-one-batch"
        ),
        pytest.param(
            partial(_check_a_reader_publishes_one_admission, chunks=2), id="publish-many-batches"
        ),
        pytest.param(
            partial(_check_a_reader_publishes_one_admission, chunks="duplicate"),
            id="publish-cross-batch-duplicate",
        ),
    ],
)
def test_a_block_of_admissions_is_one_snapshot_each_keeping_its_own_admission(root, scenario):
    """A block's admissions commit as one snapshot, each keeping its own admission and event, and
    what names their rows is published only once it commits."""
    scenario(root)


FEATURES = storeport.feature_table(str(uuid.UUID(int=8)))


def factors(digest: str, *names: str, days=("2024-01-02", "2024-01-03")) -> pa.Table:
    """A feature set's derived rows of two listings on `days`, one column per factor."""
    rows = [
        {"recipe_key": "r1", "input_digest": digest, "listing_id": listing, "session_date": day}
        | {name: 0.5 for name in names}
        for listing in (LISTING, MOVED)
        for day in days
    ]
    return arrow(rows)  # the catalog casts each listing's UUID and each session's DATE


def parts(digest: str, days=("2024-01-02", "2024-01-03")) -> pa.Table:
    """The partitions `factors` fills on `days`, each listing's month, under `digest`."""
    named = [f"{day[:7]}/{listing}" for listing in (LISTING, MOVED) for day in sorted(set(days))]
    named = list(dict.fromkeys(named))
    return pa.table({"part": named, "input_digest": [digest] * len(named)})


def roots(*tables: pa.Table) -> list[tuple[str, str, str]]:
    """Recipe r1's roots of the partitions in `tables`."""
    return [("r1", row["part"], row["input_digest"]) for t in tables for row in t.to_pylist()]


@pytest.mark.proves("data_layer.storeport_writes_each_derived_partition_once")
def test_a_derived_partition_is_written_once_and_valid_only_for_its_inputs(root, monkeypatch):
    """StorePort writes each derived partition once, valid for its inputs alone, and keeps it
    while a workspace roots it; parts written together store what each part alone stores; and
    the catalog connection it holds idle is closed when that hold or the writer's close fails."""
    catalog_path = root / "machine" / "catalog.sqlite"
    catalog_opens = []
    connect = sqlite3.connect

    def counted(database, *args, **kwargs):
        if database == catalog_path:
            catalog_opens.append(database)
        return connect(database, *args, **kwargs)

    with HostLog.open(root) as log:
        with monkeypatch.context() as observe:
            observe.setattr(sqlite3, "connect", counted)
            port = open_store_fixture(root, log)
        assert catalog_opens == [catalog_path]
        derive = partial(port.derive, FEATURES, recipe_key="r1", compute_ms=5)
        written = [derive(factors("d1", "momentum"), parts=parts("d1"))]
        written.append(derive(factors("d1", "momentum"), parts=parts("d1")))  # held already
        day = ("2024-01-04",)  # other inputs, and a column the table widens by
        written.append(derive(factors("d3", "momentum", "value", days=day), parts=parts("d3", day)))
        late = ("2023-12-29",)
        written.append(derive(factors("d1", "momentum", days=late), parts=parts("d1", late)))
        recomputed = factors("d2", "momentum").append_column("row_hash", pa.array(["h"] * 4))
        written.append(derive(recomputed, parts=parts("d2"), rooted_by="w1"))  # beside d1's
        log.rooted("w2", FEATURES, roots(parts("d1"), parts("d3", day), parts("d1", late)))
        kept = roots(parts("d1", late))
        dropped = log.rooted("w2", FEATURES, kept, exactly=True)  # w2 reads 2024 no more
        collected = port.collect(FEATURES)
        rooted = log.read(
            "SELECT workspace_id, input_digest FROM cache_root WHERE part = ?",
            (f"2024-01/{LISTING}",),
        )
        held = port.lake.execute(
            f"SELECT count(*), count(value), count(DISTINCT year(session_date)),"
            f" count(*) FILTER (WHERE input_digest = 'd2'), any_value(typeof(row_hash))"
            f" FROM lake.derived.{FEATURES}"
        ).fetchall()[0]
        hits = [log.cache_hit(FEATURES, "r1", f"2024-01/{LISTING}", d) for d in ("d1", "d2")]
        hits.append(log.cache_hit(FEATURES, "r1", f"2023-12/{LISTING}", "d1"))
        hits.append(log.cache_hit("factor_cov", "r1", f"2024-01/{LISTING}", "d2"))  # another table
        refused = []
        for table, rows, named in (
            ("feature_values", factors("d1", "momentum"), parts("d1")),
            (FEATURES, factors("d1", "momentum"), parts("d2")),
            (FEATURES, factors("d1", "momentum", days=("2023-12-29", "2024-01-02")), parts("d1")),
        ):
            with pytest.raises(DataError) as error:
                port.derive(table, rows, recipe_key="r1", parts=named, compute_ms=1)
            refused.append(error.value.failure.code)

        def risk(*digests: str, recipe: str = "r1") -> list[Derivation]:
            """A Risk stage's two tables on one day, a part under each digest (its value set by the
            digest's last character), derived as one snapshot."""
            day = pa.table({"part": ["2024-01-05"] * len(digests), "input_digest": list(digests)})
            rows = [
                {
                    "recipe_key": "r1",
                    "input_digest": d,
                    "as_of": "2024-01-05",
                    "value": int(d[1]) / 10,
                }
                for d in digests
            ]
            cov, specific = {"factor_i": "m", "factor_j": "m"}, {"listing_id": LISTING}
            return [
                Derivation("factor_cov", arrow([row | cov for row in rows]), "r1", day, 1),
                Derivation(
                    "specific_risk", arrow([row | specific for row in rows]), recipe, day, 1
                ),
            ]

        snapshots = "SELECT count(*) FROM lake.snapshots()"
        before = port.lake.execute(snapshots).fetchall()[0][0]
        batched = [port.derive_set(risk("k1"), rooted_by="w3"), port.derive_set(risk("k1"))]
        taken = port.lake.execute(snapshots).fetchall()[0][0] - before
        # On Windows the writer's idle catalog connection keeps a commit's closing connection from
        # checkpointing the catalog (each commit is still synced); elsewhere no connection is held.
        wal = root / "machine" / "catalog.sqlite-wal"
        committed_wal = wal.is_file()
        with pytest.raises(DataError) as error:  # k2's second names another recipe: none written
            port.derive_set(risk("k2", recipe="r2"))
        refused.append(error.value.failure.code)
        risk_held = port.lake.execute(
            "SELECT (SELECT count(*) FROM lake.derived.factor_cov),"
            " (SELECT count(*) FROM lake.derived.specific_risk)"
        ).fetchall()[0]
        risk_rooted = log.read("SELECT count(*) FROM cache_root WHERE workspace_id = 'w3'")
        # A group's parts in one derive_set store what each part's own derive_set stores.
        grouped = [
            port.derive_set(risk("g1", "g2")),
            *(port.derive_set(risk(d)) for d in ("s1", "s2")),
        ]
        arms = {
            table: port.lake.execute(
                f"SELECT input_digest[1] AS arm, * EXCLUDE (input_digest), input_digest[2] AS part"
                f" FROM lake.derived.{table} WHERE input_digest[1] IN ('g', 's') ORDER BY ALL"
            ).fetchall()
            for table in ("factor_cov", "specific_risk")
        }
        owed = repair(log, port.lake)  # a derived commit owes no event
        port.close()
    closes: list[str] = []  # a held connection whose WAL-index read fails is closed, then raises

    def unreadable(_sql: str) -> None:
        raise sqlite3.OperationalError("disk I/O error")

    unread = SimpleNamespace(execute=unreadable, close=lambda: closes.append("closed"))
    monkeypatch.setattr(data_root_module, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(
        data_root_module, "sqlite3", SimpleNamespace(connect=lambda *_, **__: unread)
    )
    with pytest.raises(sqlite3.OperationalError):
        data_root_module.hold_catalog(root)

    def failing_close() -> None:
        raise RuntimeError("the writer's close failed")

    writer = SimpleNamespace(  # a writer whose own close fails still closes the catalog it held
        _writer=nullcontext(),
        lake=SimpleNamespace(close=failing_close),
        _held_catalog=SimpleNamespace(close=lambda: closes.append("released")),
    )
    with pytest.raises(RuntimeError, match="close failed"):
        StorePort.close(cast("StorePort", writer))
    assert closes == ["closed", "released"]
    assert (committed_wal, wal.exists()) == (sys.platform == "win32", False)  # closed: checkpointed
    assert batched == [[1, 1], [0, 0]] and taken == 1 and risk_held == (1, 1)
    assert risk_rooted[0][0] == 2  # both tables' partitions, rooted together
    assert grouped == [[2, 2], [1, 1], [1, 1]]
    for rows in arms.values():
        assert len(rows) == 4 and [row[1:] for row in rows[:2]] == [row[1:] for row in rows[2:]]
    assert written == [4, 0, 2, 2, 4] and (dropped, collected) == (4, 6) and owed == []
    assert [tuple(row) for row in rooted] == [("w1", "d2")]  # derive rooted it under the writer
    assert held == (6, 0, 2, 4, "VARCHAR")  # d2's 2024 and d1's rooted 2023 alone
    assert hits == [False, True, True, False]  # the rooted inputs, its table alone
    mixed = ["data_layer.derived_rows_mixed"] * 2
    assert refused == ["data_layer.derived_table_not_admitted", *mixed, mixed[0]]


def _check_maintenance_keeps_owed_snapshots(root, log, port):
    """A week on, maintenance expires no snapshot from an owed event's on, so its repair still
    finds it; once repaired, it expires the rest and deletes the collected partition's files."""
    later = datetime.now(UTC) + timedelta(days=8)
    owed = owe(port)["event_id"]
    derive = partial(port.derive, FEATURES, recipe_key="r1", compute_ms=5, rooted_by="w1")
    derive(factors("d1", "momentum"), parts=parts("d1"))
    derive(factors("d2", "momentum"), parts=parts("d2"))
    files = partial(lambda: sum(f.stat().st_size for f in (root / "data").rglob("*.parquet")))
    held = port.maintain(later)  # merges the two derived files into one
    before = files()
    log.rooted("w1", FEATURES, roots(parts("d2")), exactly=True)
    port.collect(FEATURES)  # d1's file no longer read
    repaired = repair(log, port.lake)
    freed = port.maintain(later)
    after = files()
    read = port.lake.execute(
        f"SELECT count(*), any_value(input_digest) FROM lake.derived.{FEATURES}"
    ).fetchone()
    assert held["expired"] > 0 and (held["deleted"], repaired) == (2, [owed])  # the merged two
    assert freed["expired"] > 0 and freed["deleted"] > 0 and after < before
    assert read == (4, "d2")


def _check_maintenance_table_larger_than_budget(root, port, monkeypatch):
    limit = 64 * 1024 * 1024  # the opener's limit: compaction never moves it
    monkeypatch.setattr(reader_threads, "MEMORY_LIMIT_BYTES", limit)
    run = port.lake.execute
    run("SET memory_limit = ?", (f"{limit}B",)).complete()
    run("SET temp_directory = ?", (str(root / "machine" / "test-spill"),)).complete()
    run("SET threads = 1").complete()
    run("CREATE TABLE lake.derived.maintenance_probe (payload VARCHAR)").complete()
    for part in range(22):
        run(
            "INSERT INTO lake.derived.maintenance_probe"
            " SELECT sha256((i + ? * 28000)::VARCHAR) || sha256('x' || i::VARCHAR)"
            " FROM range(28000) x(i)",
            (part,),
        ).complete()
    contents = (
        "SELECT count(*), sum(octet_length(encode(payload))), sum(hash(payload))"
        " FROM lake.derived.maintenance_probe"
    )
    files = (
        "SELECT file_count FROM ducklake_table_info('lake') WHERE table_name = 'maintenance_probe'"
    )
    [before] = run(contents).fetchall()
    [(before_files,)] = run(files).fetchall()
    assert before[1] > limit  # decoded values, before any Arrow, Python or DuckDB row overhead
    calls = []

    class Lake:
        def __getattr__(self, name):
            return getattr(lake, name)

        def execute(self, statement, parameters=()):
            if statement.startswith("CALL ducklake_merge_adjacent_files") and (
                not parameters or parameters[0] == "maintenance_probe"
            ):
                [(setting,)] = run("SELECT current_setting('memory_limit')").fetchall()
                calls.append((parameters, setting))
            return run(statement, parameters)

    lake = port.lake
    monkeypatch.setattr(port, "lake", Lake())
    [(previous,)] = run("SELECT current_setting('memory_limit')").fetchall()
    port.maintain()
    [(restored,)] = run("SELECT current_setting('memory_limit')").fetchall()
    assert calls == [
        (
            ("maintenance_probe", "derived", storeport.FREQUENT_MERGE_BELOW, storeport.MERGE_BELOW),
            "64.0 MiB",
        )
    ]
    assert restored == previous
    assert run(contents).fetchall() == [before]
    [(after_files,)] = run(files).fetchall()
    assert after_files < before_files


@pytest.mark.proves("data_layer.maintenance_bounds_the_catalog")
@pytest.mark.parametrize(
    "case",
    [
        "owed",
        "inlined",
        "parquet",
        "settled",
        "tiers",
        "over-budget",
        "rewrite-budget",
        "oversized-rewrite",
    ],
)
def test_maintenance_bounds_catalog_and_preserves_its_readers(root, case, monkeypatch, caplog):
    """A real catalog keeps recovery snapshots and equal as-of rows through maintenance."""
    with HostLog.open(root) as log, closing(open_store_fixture(root, log)) as port:
        if case == "owed":
            _check_maintenance_keeps_owed_snapshots(root, log, port)
        elif case == "settled":
            _check_a_settled_file_is_left_unmerged(log, port, monkeypatch)
        elif case == "tiers":
            _check_maintenance_merge_tiers(port, monkeypatch)
        elif case == "over-budget":
            _check_maintenance_table_larger_than_budget(root, port, monkeypatch)
        elif case in {"rewrite-budget", "oversized-rewrite"}:
            _check_rewrite_fits_one_pass(
                port, monkeypatch, caplog, oversized=case == "oversized-rewrite"
            )
        else:
            listings = {"inlined": 108, "parquet": 1080}[case]
            _check_idle_maintenance_preserves_world_rows(root, log, port, listings, monkeypatch)


def _check_rewrite_fits_one_pass(port, monkeypatch, caplog, *, oversized):
    """The cap defers work, names a file too large for any pass, and preserves rows."""
    run = port.lake.execute
    tables = ("rewrite_budget_first", "rewrite_budget_second")
    for table in tables:
        rows = 5000 if oversized and table == tables[0] else 2500
        run(f"CREATE TABLE lake.derived.{table} (id BIGINT, payload VARCHAR)").complete()
        run(
            f"INSERT INTO lake.derived.{table} SELECT i, sha256(i::VARCHAR) FROM range(?) r(i)",
            (rows,),
        ).complete()
        run(f"DELETE FROM lake.derived.{table} WHERE id < ?", (rows - 50,)).complete()

    def files():
        return run(
            "SELECT t.table_name, f.path, f.data_file_id, f.file_size_bytes,"
            " coalesce(sum(d.file_size_bytes), 0)"
            " FROM __ducklake_metadata_lake.main.ducklake_data_file f"
            " JOIN __ducklake_metadata_lake.main.ducklake_table t USING (table_id)"
            " LEFT JOIN __ducklake_metadata_lake.main.ducklake_delete_file d"
            " ON d.data_file_id = f.data_file_id AND d.end_snapshot IS NULL"
            " WHERE t.table_name IN (?, ?) AND f.end_snapshot IS NULL"
            " GROUP BY ALL ORDER BY t.table_name",
            tables,
        ).fetchall()

    def rows():
        return [
            run(f"SELECT * FROM lake.derived.{table} ORDER BY id").fetchall() for table in tables
        ]

    before, expected = files(), rows()
    costs = [size + deleted for _, _, _, size, deleted in before]
    assert len(costs) == 2 and all(deleted > 0 for _, _, _, _, deleted in before)
    if oversized:
        assert before[0][3] > costs[1]
        monkeypatch.setattr(storeport, "REWRITE_BYTES_PER_PASS", costs[1])
        monkeypatch.setattr(storeport, "IDLE_MAINTENANCE_WRITES", 1)
        skipped = [{"path": before[0][1], "size_bytes": costs[0]}]
        message = f"Idle catalog maintenance skipped oversized rewrites {json.dumps(skipped)}"

        def reports():
            return [row.getMessage() for row in caplog.records if row.name == storeport.__name__]

        now = datetime.now(UTC)
        with caplog.at_level("WARNING", logger=storeport.__name__):
            port.maintain_idle(now)
            assert reports() == [message]
            after = files()
            assert after[0] == before[0] and after[1][-1] == 0
            port.maintain_idle(now)
            assert reports() == [message]
            port.maintain_idle(now + storeport.IDLE_MAINTENANCE_AGE)
            assert reports() == [message, message]
        assert files() == after and rows() == expected
        return
    monkeypatch.setattr(storeport, "REWRITE_BYTES_PER_PASS", min(costs) - 1, raising=False)
    port.maintain()
    assert files() == before
    monkeypatch.setattr(storeport, "REWRITE_BYTES_PER_PASS", max(costs), raising=False)
    port.maintain()
    assert [deleted > 0 for _, _, _, _, deleted in files()] == [False, True]
    port.maintain()
    assert [deleted for _, _, _, _, deleted in files()] == [0, 0]
    assert rows() == expected


def _check_a_settled_file_is_left_unmerged(log, port, monkeypatch):
    """A file already at the merge bound is never decoded again; the smaller ones after it merge,
    and every row reads as before."""
    run = port.lake.execute
    provider = log.require_lineage("provider", "yf")
    for day, listings in enumerate((4000, 1200, 1200)):  # over the inlining limit: one file each
        run(
            "INSERT INTO lake.world.raw_bar BY NAME "
            " SELECT ? AS provider_id, md5(i::VARCHAR)::UUID AS listing_id,"
            " (?::DATE + ?::INTEGER) AS session_date,"
            " md5(i::VARCHAR || ':' || session_date::VARCHAR)::UUID AS version_id,"
            " i::DOUBLE AS close, ? AS known_asof, false AS retracted,"
            " 'synthetic-maintenance' AS admission_id"
            " FROM range(?) t(i) ORDER BY listing_id",
            (provider, date(2024, 1, 1), day, datetime(2024, 4, 1, tzinfo=UTC), listings),
        ).complete()
    files = (
        "SELECT f.data_file_id, f.file_size_bytes FROM"
        " __ducklake_metadata_lake.main.ducklake_data_file f JOIN"
        " __ducklake_metadata_lake.main.ducklake_table t USING (table_id)"
        " WHERE t.table_name = 'raw_bar' AND f.end_snapshot IS NULL ORDER BY f.data_file_id"
    )
    rows = "SELECT count(*), sum(hash(r)) FROM lake.world.raw_bar r"
    (settled, *small), before = run(files).fetchall(), run(rows).fetchall()
    monkeypatch.setattr(storeport, "MERGE_BELOW", settled[1])  # the first file is at the bound
    port.maintain(datetime.now(UTC))
    (kept, merged), after = run(files).fetchall(), run(rows).fetchall()
    assert len(small) == 2 and all(size < settled[1] for _, size in small)
    assert kept == settled and merged[0] not in {file for file, _ in small}
    assert after == before


def _check_maintenance_merge_tiers(port, monkeypatch):
    """Merge fresh flushes and promote a mixed size band at its file-count bound."""
    run = port.lake.execute
    small = "world.inline_tiers_probe"
    large = "derived.large_tiers_probe"
    for table in (small, large):
        run(f"CREATE TABLE lake.{table} (payload VARCHAR)").complete()

    def append(table, first, size):
        run(
            f"INSERT INTO lake.{table} SELECT sha256((i + ?)::VARCHAR) FROM range(?) r(i)",
            (first, size),
        ).complete()

    def files(table):
        return run(
            "SELECT f.data_file_id, f.file_size_bytes, f.partial_max IS NOT NULL FROM"
            " __ducklake_metadata_lake.main.ducklake_data_file f JOIN"
            " __ducklake_metadata_lake.main.ducklake_table t USING (table_id)"
            " WHERE t.table_name = ? AND f.end_snapshot IS NULL ORDER BY f.data_file_id",
            (table.split(".")[1],),
        ).fetchall()

    flush = (
        "CALL ducklake_flush_inlined_data("
        "'lake', schema_name => 'world', table_name => 'inline_tiers_probe')"
    )
    for first in (0, 600):
        append(small, first, 600)
        run(flush).complete()
    run(
        "CALL ducklake_merge_adjacent_files('lake', 'inline_tiers_probe', schema => 'world')"
    ).complete()
    [protected] = files(small)
    assert protected[2] and protected[1] < storeport.FREQUENT_MERGE_BELOW
    append(small, 1200, 300)
    run(flush).complete()
    [_, flushed] = files(small)
    assert flushed[2] and flushed[1] < protected[1]
    append(small, 1500, 300)  # The second file is flushed by maintenance itself.
    assert files(small) == [protected, flushed]

    def content(table):
        return run(f"SELECT count(*), sum(hash(payload)) FROM lake.{table}").fetchone()

    inline_rows = content(small)
    port.maintain()
    frequent = files(small)
    assert content(small) == inline_rows

    count = storeport.LARGE_MERGE_MIN_FILES
    sizes = [9000, 9000, *([5000] * (count - 2))]
    for i, size in enumerate(sizes[:-1]):
        append(large, i * 9000, size)
    below_bound = files(large)
    port.maintain()
    assert files(large) == below_bound
    append(large, (count - 1) * 9000, sizes[-1])
    before = files(large)
    assert len(before) == count and before[0][1] > before[-1][1]
    assert all(
        storeport.FREQUENT_MERGE_BELOW <= size < storeport.MERGE_BELOW for _, size, _ in before
    )
    monkeypatch.setattr(storeport, "REWRITE_BYTES_PER_PASS", 0)
    large_rows = content(large)
    port.maintain()
    promoted = files(large)
    assert content(large) == large_rows
    assert {
        "fresh flushes folded": len(frequent) == 2
        and frequent[0] == protected
        and flushed not in frequent,
        "larger tier folded at its count bound": len(promoted) == 1 and promoted[0] not in before,
    } == {"fresh flushes folded": True, "larger tier folded at its count bound": True}


def _check_idle_maintenance_preserves_world_rows(root, log, port, listings, monkeypatch):
    """The idle write and age triggers compact both physical forms without moving as-of rows."""
    now = datetime.now(UTC)
    image = "SELECT * FROM raw_bar_asof(epoch_us(?)) ORDER BY listing_id, session_date"
    at = datetime(2024, 4, 1, tzinfo=UTC)
    run = port.lake.execute
    run("SET threads TO 6").complete()
    maintain = port.maintain

    def maintain_at_open_width(when):
        assert run("SELECT current_setting('threads')").fetchone() == (6,)
        return maintain(when)

    monkeypatch.setattr(port, "maintain", maintain_at_open_width)
    provider = log.require_lineage("provider", "yf")
    for day in range(126):
        run(
            "INSERT INTO lake.world.raw_bar BY NAME "
            " SELECT ? AS provider_id, md5(i::VARCHAR)::UUID AS listing_id,"
            " (?::DATE + ?::INTEGER) AS session_date,"
            " md5(i::VARCHAR || ':' || session_date::VARCHAR)::UUID AS version_id,"
            " i::DOUBLE AS close, ? AS known_asof, false AS retracted,"
            " 'synthetic-maintenance' AS admission_id"
            " FROM range(?) t(i) ORDER BY listing_id",
            (provider, date(2024, 1, 1), day, at, listings),
        ).complete()
        port.maintain_idle(now)
    catalog = (root / "machine/catalog.sqlite").as_uri()
    with closing(sqlite3.connect(catalog + "?mode=ro", uri=True)) as metadata:
        active, filed = metadata.execute(
            "SELECT count(*), coalesce(sum(record_count), 0) FROM ducklake_data_file"
            " WHERE end_snapshot IS NULL"
        ).fetchone()
    assert active <= 2 + storeport.IDLE_MAINTENANCE_WRITES
    assert 0 <= 126 * listings - filed < storeport.IDLE_MAINTENANCE_WRITES * listings
    before = port.lake.sql(image, params=(at,)).to_arrow_table()
    before_cutoff = port.lake.sql(image, params=(at - timedelta(seconds=1),)).to_arrow_table()
    old = run("SELECT count(*) FROM lake.snapshots()").fetchone()[0]
    port.maintain_idle(now + timedelta(days=8))
    assert run("SELECT count(*) FROM lake.snapshots()").fetchall() == [(1,)]
    assert old > 1 and before.num_rows == 126 * listings and before_cutoff.num_rows == 0
    assert port.lake.sql(image, params=(at,)).to_arrow_table().equals(before)
    cutoff = port.lake.sql(image, params=(at - timedelta(seconds=1),))
    assert cutoff.to_arrow_table().equals(before_cutoff)
    assert run("SELECT current_setting('threads')").fetchone() == (6,)


def snapshot(read: CatalogRead) -> int:
    """The catalog snapshot a read names."""
    return int(read.snapshot_id.removeprefix("lake:"))


@pytest.mark.proves("data_layer.legacy_rows_are_known_from_their_lag_rule")
def test_a_legacy_batch_is_known_from_its_lag_rule_and_the_new_columns_round_trip(
    root, monkeypatch
):
    """Every catalog table is admitted, moving its own version alone; a legacy row is known its
    rule's lag after its market's first close on or after its valid date; a batch moving a
    listing's market or naming an unregistered scheme is refused; typed columns read back whole."""
    assert WORLD["session"].key == ("market_id", "session_date")
    bar = {"listing_id": LISTING, "session_date": "2024-01-05", "adjusted_close": 0.5}
    bar |= WRITTEN
    action = {"listing_id": LISTING, "effective_date": "2024-01-06", "kind": "split"}
    action |= {"action_id": "s1", "provisional": True, "provenance": "derived"} | WRITTEN
    symbol = {"listing_id": LISTING, "symbol": "AAA", "valid_from": "2024-01-05"}
    rule, noon = ("yf-close", 1), "2024-01-07 12:00:00+00"  # Saturday's action counts from Monday
    sector = {"scheme_id": str(uuid.UUID(int=9)), "listing_id": LISTING}
    sector |= {"valid_from": "2024-01-05", "sector_code": "45"}
    batches = [
        ("raw_bar", [bar, bar | {"session_date": "2024-01-08"}], rule),  # a half day's close
        ("corporate_action", [action, action | {"action_id": "s2", "published_at": noon}], rule),
        ("provider_symbol", [symbol, symbol | {"symbol": "B", "valid_to": "2024-01-08"}], rule),
        ("execution_outcome", [outcome("2024-01-02"), outcome("2024-01-03", None)], None),
        ("raw_bar", [bar], ("yf-close", 2)),
        ("raw_bar", [bar | {"session_date": "2024-01-09"}], rule),
        ("listing", [{"listing_id": MOVED, "market": "XNYS"}], None),
        ("listing", [{"listing_id": MOVED, "market": "XNAS"}], None),
        ("raw_bar", [bar | {"listing_id": MOVED}], rule),
        ("execution_outcome", [outcome("2024-01-02")], None),
        ("sector", [sector], None),  # gics is no registered sector_scheme lineage
    ]
    refused = []
    with observe_log_open(root, monkeypatch):
        opened = HostLog.open(root)
    with opened as log:
        port = seed(
            root, log, [("2024-01-05", "21:00:00", False), ("2024-01-08", "18:00:00", True)]
        )
        calendar = log.require_lineage("provider", "calendar")
        yf = log.require_lineage("provider", "yf")
        watched = ("execution_outcome", "raw_bar")  # a results table and a world one
        reads = [port.catalog_read(watched)]
        versions = [reads[0].input_versions]
        moved = []  # each batch: the watched inputs its commit moved, and those it should
        sector_lineage_reads = []
        for table, rows, lag in batches:
            if table == "listing":
                rows = [
                    {
                        "listing_id": row["listing_id"],
                        "market_id": port.market_id(row["market"], yf),
                    }
                    for row in rows
                ]
            with stage(
                root,
                table,
                None if table in RESULTS_KEYS else yf,
                arrow(rows),
                lag=lag,
            ) as staged:
                try:
                    if table == "sector":
                        with log_statements(log) as sector_lineage_reads:
                            port.commit(staged)
                    else:
                        port.commit(staged)
                except DataError as error:
                    refused.append(error.failure.code)
                else:
                    reads.append(port.catalog_read(watched))
                    versions.append(reads[-1].input_versions)
                    changed = {k for k in watched if versions[-1][k] != versions[-2][k]}
                    moved.append((changed, {table} & set(watched)))
        unversioned = []
        unread: tuple[tuple[tuple[str, ...], int | str | None], ...] = (
            (("no_such_table",), None),  # undefined
            (watched, 10**9),  # unreached
            (watched, "market:42"),  # an id the catalog never named
        )
        for tables, at in unread:
            with pytest.raises(DataError) as error:
                port.catalog_read(tables, at)
            unversioned.append(error.value.failure.code)
        read = port.lake.execute
        known = [
            read(
                "SELECT count(known_at), list(strftime(known_asof, '%d %H') ORDER BY known_asof)"
                f" FROM lake.world.{table}"
            ).fetchone()
            for table in ("raw_bar", "corporate_action", "provider_symbol")
        ]
        carried = read(
            "SELECT (SELECT list(DISTINCT adjusted_close) FROM lake.world.raw_bar),"
            " provisional, provenance FROM lake.world.corporate_action"
        ).fetchone()
        outcomes = read(
            "SELECT simple_return, holding_end_open_split_adjusted, epoch_us(formation_close_at)"
            " FROM lake.results.execution_outcome ORDER BY 3"
        ).fetchall()
        ten_pm = 1_704_492_000_000_000  # 2024-01-05 22:00 UTC, the first bar's known_asof
        seen = [
            read(f"SELECT count(*) FROM raw_bar_asof({c})").fetchone()[0]
            for c in (ten_pm - 1, ten_pm)
        ]
        tables = read(
            "SELECT schema_name, list(table_name ORDER BY table_name) FROM duckdb_tables()"
            " WHERE database_name = 'lake' GROUP BY ALL"
        ).fetchall()
        columns = read(
            "SELECT column_name, data_type, is_nullable FROM duckdb_columns() WHERE database_name"
            " = 'lake' AND table_name = 'execution_outcome' AND column_name <> 'artifact_id'"
            " ORDER BY column_index"
        ).fetchall()
        admitted = log.read(
            "SELECT json_extract(attrs, '$.lag_rule_version'), json_extract(attrs, '$.parts')"
            " FROM event WHERE type = 'admission.committed' AND json_extract(attrs, '$.dataset')"
            " = 'raw_bar'"
        )
        lineage = log.read(
            "SELECT provider_id, json_extract(e.attrs, '$.artifact_ids') FROM admission a"
            " JOIN event e ON e.seq = a.admission_seq WHERE dataset = 'execution_outcome'"
        )
        market_id = read("SELECT market_id FROM lake.world.market WHERE mic = 'XNYS'").fetchone()[0]
        assert uuid.UUID(str(market_id)).version == 7
        sessions = read(
            "SELECT market_id, session_date, version_id, close_utc FROM lake.world.session"
            " ORDER BY session_date"
        ).fetchall()
        for label, mic, changed in (("same-code", "XNYS", False), ("new-code", "XNEW", True)):
            renamed = {"market_id": str(market_id), "mic": mic}
            if changed:
                renamed["valid_from"] = "2024-02-01"
            before = port.catalog_read(("market",)).input_versions
            with stage(root, "market", calendar, arrow([renamed])) as staged:
                assert port.commit(staged).rows == int(changed), label
            # A commit that admits no row changes nothing, so it moves no version.
            assert (port.catalog_read(("market",)).input_versions != before) == changed, label
            assert (
                read(
                    "SELECT market_id, session_date, version_id, close_utc FROM lake.world.session"
                    " ORDER BY session_date"
                ).fetchall()
                == sessions
            ), label
        renamed_at = read(
            "SELECT epoch_us(known_asof) FROM lake.world.market WHERE mic = 'XNEW'"
        ).fetchone()[0]
        assert [
            read("SELECT mic FROM market_asof(?) WHERE market_id = ?", [at, market_id]).fetchone()[
                0
            ]
            for at in (renamed_at - 1, renamed_at)
        ] == ["XNYS", "XNEW"]
        with pytest.raises(DataError, match="no current binding") as retired:
            port.market_id("XNYS", calendar)
        assert retired.value.failure.code == "data_layer.market_mic_ambiguous"
        with stage(
            root, "raw_bar", yf, arrow([bar | {"session_date": "2024-01-06"}]), lag=rule
        ) as staged:
            assert port.commit(staged).rows == 1
        assert read(
            "SELECT strftime(known_asof, '%d %H') FROM lake.world.raw_bar"
            " WHERE session_date = DATE '2024-01-06'"
        ).fetchone() == ("08 19",)
        orphan = {
            "market_id": str(uuid.UUID(int=99)),
            "session_date": "2024-01-05",
            "half_day": False,
        }
        with (
            stage(root, "session", calendar, arrow([orphan])) as staged,
            pytest.raises(DataError, match="is not registered"),
        ):
            port.commit(staged)
        reassigned = host.uuid7()
        with stage(
            root,
            "market",
            calendar,
            arrow([{"market_id": reassigned, "mic": "XNYS", "valid_from": "2024-03-01"}]),
        ) as staged:
            port.commit(staged)
        assert port.market_id("XNYS", calendar) == reassigned
        with stage(
            root,
            "market",
            calendar,
            arrow([{"market_id": host.uuid7(), "mic": "XNYS", "valid_from": "2024-03-01"}]),
        ) as staged:
            port.commit(staged)
        with pytest.raises(DataError, match="names several recorded markets"):
            port.market_id("XNYS", calendar)
        # An earlier kept snapshot reads its own versions; a collection, which commits deletes
        # and no admission, moves the results table's.
        first = snapshot(reads[1])
        again = port.catalog_read(watched, reads[1].snapshot_id)  # by the id that read named
        held = port.catalog_read(watched)
        bare = port.catalog_read(())  # a capability that declares no input
        log.queue_deletion("results/art-1", "rows", "collected")
        storeport.remove_bodies(root, log, port.lake)
        collected = port.catalog_read(watched)
        # An expired snapshot between kept ones is refused by name; maintenance that only moves
        # bytes and an expiry move no version; a missing change record falls back to the read.
        lake = port.lake.execute
        lake("CALL ducklake_expire_snapshots('lake', versions => ?)", ([first + 1],)).fetchall()
        with pytest.raises(DataError) as interior:
            port.catalog_read(watched, first + 1)
        port.maintain(datetime.now(UTC))
        maintained = port.catalog_read(watched)
        port.maintain(datetime.now(UTC) + timedelta(days=30))
        expired = port.catalog_read(watched)
        lake("DELETE FROM lake.world.raw_bar WHERE rowid = 0")  # one row of a flushed file
        deleted = port.catalog_read(watched)
        lake("CALL lake.set_option('rewrite_delete_threshold', 0.0)").fetchall()
        lake("CALL ducklake_rewrite_data_files('lake')").fetchall()  # applies that delete's file
        rewritten = port.catalog_read(watched)
        lake(f"DELETE FROM {storeport.CHANGES} WHERE snapshot_id = ?", [snapshot(rewritten)])
        lost = port.catalog_read(watched)
        port.close()
    assert all(changed == expected for changed, expected in moved)  # its own commits alone
    assert all(versions[-1].values()) and min(versions[0].values()) <= min(versions[-1].values())
    assert again == reads[1] and held.input_versions != again.input_versions
    assert bare == CatalogRead(snapshot_id=held.snapshot_id, input_versions={})
    assert collected.input_versions["raw_bar"] == held.input_versions["raw_bar"]
    assert collected.input_versions["execution_outcome"] > held.input_versions["execution_outcome"]
    assert interior.value.failure.code == "data_layer.input_unversioned"
    assert maintained.input_versions == expired.input_versions == collected.input_versions
    assert snapshot(maintained) > snapshot(collected)  # the flush committed a snapshot
    assert deleted.input_versions["raw_bar"] > expired.input_versions["raw_bar"]
    assert rewritten.input_versions == deleted.input_versions
    assert snapshot(rewritten) > snapshot(deleted)  # the rewrite committed a snapshot
    assert lost.input_versions == dict.fromkeys(watched, snapshot(lost))
    assert unversioned == ["data_layer.input_unversioned"] * 3
    schemas = dict(tables)
    kept = ("superseded", "rewritten")  # the versions' own records, keyed by no fact
    shipped = sorted(name for name, table in WORLD.items() if table.declared is None)
    assert shipped == [table for table in schemas["world"] if table not in kept]
    # The surface and Panel result tables are installed by their first admission.
    made_later = set(SURFACE_TABLES) | {"panel_body", "panel_part"}
    assert set(RESULTS_KEYS) - made_later <= set(schemas["results"])
    assert made_later <= set(RESULTS_KEYS) and not made_later & set(schemas["results"])
    at = "TIMESTAMP WITH TIME ZONE"  # 0.2.7's types in its field order; only its doubles are null
    types = ["VARCHAR"] * 2 + ["INTEGER"] + ["DATE", at] * 3 + ["SMALLINT"] + ["VARCHAR"] * 2
    types += ["DOUBLE"] * 4 + ["VARCHAR"] * 3
    assert [(kind, null) for _, kind, null in columns] == [(t, t == "DOUBLE") for t in types]
    assert {name for name, *_ in columns} == set(outcome("2024-01-02")) - {"artifact_id"}
    assert known == [  # the closed symbol B is its open version, then its closing one
        (0, ["05 22", "08 19"]),
        (0, ["07 12", "08 19"]),
        (0, ["05 22", "05 22", "08 19"]),
    ]
    assert carried == ([0.5], True, "derived")
    assert outcomes == [(0.1, None, 1_704_205_800_000_000), (None, None, 1_704_292_200_000_000)]
    assert seen == [0, 1]
    assert [tuple(row) for row in lineage] == [(None, '["art-1"]')]
    part = {"part": "2024", "min_known_asof_us": ten_pm, "max_known_asof_us": 1_704_740_400_000_000}
    assert [(version, json.loads(parts)) for version, parts in admitted] == [(1, [part])]
    assert refused == [
        "data_layer.lag_rule_unknown",
        "data_layer.legacy_anchor_missing",
        "data_layer.legacy_anchor_missing",
        "data_layer.result_key_present",
        "data_layer.lineage_unregistered",
    ]
    assert sum("FROM definition_lineage" in sql for sql in sector_lineage_reads) == 1


A, B, C, D = ("a" * 64, "b" * 64, "c" * 64, "d" * 64)  # four bodies' digests


def document(doc_id: str, digest: str, available: str, **facts: str) -> dict:
    """One legacy evidence document, as the evidence admission stages it."""
    row = {"doc_id": doc_id, "source_ref": doc_id, "doc_digest": digest}
    row |= {"byte_count": 1, "media_type": "text/html", "title": "t", "document_type": "10-K"}
    row |= {"entity_id": "AAA", "availability_basis": "OFFICIAL_ACCEPTANCE"}
    return row | {"available_at": available, "right_of_use": "SEC_PUBLIC_OFFICIAL_ACCESS"} | facts


@pytest.mark.proves("data_layer.a_legacy_document_is_known_from_its_availability")
def test_a_legacy_document_is_known_from_its_availability_never_its_filing_date(root):
    """A filing is known at its acceptance, not its filing date's midnight; a recorded import at
    its capture; a held document's other 0.2.7 body at its own availability; and a body observed
    now over a legacy one no earlier than its admission."""
    filed, accepted = "2024-01-05 00:00:00+00", "2024-01-05 21:30:00+00"
    filing = document(str(uuid.UUID(int=1)), A, accepted, published_at=filed)
    filing |= {"published_precision": "DATE", "accepted_at": accepted}
    capture = "2024-03-01 10:00:00+00"
    recorded = document(str(uuid.UUID(int=2)), B, capture, published_at=filed)
    recorded |= {"availability_basis": "RECORDED_IMPORT_CAPTURE_ACCEPTANCE_UNKNOWN"}
    rule = {"family": "lag_rule", "name": "evidence-availability", "version": 1, "text": "at once"}
    with HostLog.open(root) as log:
        provider = log.require_lineage("provider", "yf")
        filing["provider_id"] = recorded["provider_id"] = provider
        attrs = {key: rule[key] for key in ("family", "name", "version")}
        text = canonical(rule | {"spec": {"lag_seconds": 0}}).decode()
        log.record("definition.registered", ("definition", "evidence"), attrs, text=text)
        port = open_store_fixture(root, log)
        restated = "2024-02-01 00:00:00+00"  # the filing's other body, in 0.2.7 from then
        for rows in ([filing, recorded], [filing | {"doc_digest": C, "available_at": restated}]):
            with stage(
                root,
                "evidence_doc",
                provider,
                arrow(rows),
                lag=("evidence-availability", 1),
            ) as s:
                port.commit(s)
        before = log.clock()
        with stage(
            root,
            "evidence_doc",
            provider,
            arrow([recorded | {"doc_digest": D}]),
        ) as s:
            port.commit(s)  # observed now, over the legacy import
        admitted = log.clock()
        read = port.lake.execute
        known = read(
            "SELECT doc_digest, epoch_us(known_asof), lag_rule FROM lake.world.evidence_doc"
            " ORDER BY doc_digest"
        ).fetchall()
        seen = {
            at: read(
                f"SELECT list(doc_digest ORDER BY doc_digest) FROM evidence_doc_asof({at})"
            ).fetchone()[0]
            for at in (
                1_704_412_800_000_000,
                1_704_490_200_000_000,
                1_706_745_600_000_000,
                1_709_287_200_000_000,
            )
        }
        port.close()
    acceptance, restated, captured = (
        1_704_490_200_000_000,
        1_706_745_600_000_000,
        1_709_287_200_000_000,
    )
    assert known[:3] == [
        (A, acceptance, "evidence-availability"),
        (B, captured, "evidence-availability"),
        (C, restated, "evidence-availability"),  # legacy over legacy: its own availability
    ]
    assert known[3][0] == D and before < known[3][1] <= admitted and known[3][2] is None
    assert seen == {
        1_704_412_800_000_000: None,  # the filing date's midnight: nothing is public yet
        acceptance: [A],
        restated: [C],  # the filing's other body, from its own availability
        captured: [B, C],  # the observed body is known only now, after every cutoff here
    }


HELD = {"listing_id": LISTING, "session_date": "2024-01-05", "open": 0.0, "close": 5.0} | WRITTEN
LATER = {"source_observed_at": "2024-02-02 00:00:00+00"}
UNTIMED = {name: value for name, value in HELD.items() if name not in WRITTEN}
FUTURE = HELD | {"session_date": "2099-01-02"}  # known from a close still to come
SYMBOL = {"listing_id": LISTING, "symbol": "AAA", "valid_from": "2024-01-05"}
ACTION = {
    "listing_id": LISTING,
    "effective_date": "2024-01-05",
    "kind": "dividend",
    "action_id": "cash",
    "amount": 0.5,
    "provisional": False,
    "provenance": "provider-observation",
} | WRITTEN
RULE, MOVED_RULE = ("yf-close", 1), ("yf-close", 2)
SAME = (None, 0, 0, {}, 1, 0)
NEVER_WINS = "never wins"
"""`added`: the held version is retained or carried, never current, before the staged one."""


@pytest.mark.proves("data_layer.a_correction_is_known_from_its_admission")
@pytest.mark.parametrize(
    ("table", "held", "staged", "added", "expected"),
    [
        pytest.param("raw_bar", ([HELD], None), ([HELD], None), None, SAME, id="again"),
        pytest.param(
            "raw_bar",
            ([HELD], None),
            ([HELD | {"adjusted_close": None}], None),
            None,
            SAME,
            id="a column absent, then null",
        ),
        pytest.param(
            "raw_bar",
            ([HELD], None),
            ([HELD | {"retracted": False}], None),
            None,
            SAME,
            id="retracted absent, then false",
        ),
        pytest.param(
            "raw_bar",
            ([HELD], None),
            ([HELD | {"close": 5, "open": -0.0}], None),
            None,
            SAME,
            id="a float, then an integer and -0",
        ),
        pytest.param(
            "raw_bar", ([HELD], None), ([HELD], None), "dividend", SAME, id="a column added later"
        ),
        pytest.param(
            "raw_bar",
            ([HELD], None),
            ([HELD | {"close": 6.0} | LATER], None),
            None,
            (None, 1, 0, {}, 2, 1),
            id="a correction",
        ),
        pytest.param(
            "raw_bar",
            ([HELD], None),
            ([HELD | {"retracted": True} | LATER], None),
            None,
            (None, 1, 0, {}, 2, 1),
            id="a retraction",
        ),
        pytest.param(
            "raw_bar",
            ([HELD], None),
            ([HELD | LATER], None),
            None,
            (None, 0, 1, {}, 1, 0),
            id="a rewrite of the held value",
        ),
        pytest.param(
            "corporate_action",
            ([ACTION], None),
            ([ACTION | LATER], None),
            None,
            (None, 0, 0, {}, 1, 0),
            id="a rewrite touches no new part",
        ),
        pytest.param(
            "raw_bar",
            ([HELD], None),
            ([UNTIMED | {"close": 6.0}], None),
            None,
            ("admission_source_time_missing", 0, 0, {}, 1, 0),
            id="no source time",
        ),
        pytest.param(
            "raw_bar",
            ([HELD], None),
            ([HELD | {"close": 6.0, "source_observed_at": "2024-01-31 00:00:00+00"}], None),
            None,
            # the older value is kept once, its superseded row closing it before it opens
            (None, 0, 0, {"older": 1}, 2, 1),
            id="an all-dropped batch",
        ),
        pytest.param(
            "raw_bar",
            ([HELD], RULE),
            ([HELD | {"close": 6.0} | LATER], RULE),
            None,
            (None, 1, 0, {}, 2, 1),
            id="a legacy correction",
        ),
        pytest.param(
            "raw_bar",
            ([HELD], RULE),
            ([HELD | {"close": 6.0} | LATER], MOVED_RULE),
            None,
            ("lag_rule_version_moved", 0, 0, {}, 1, 0),
            id="another lag version",
        ),
        pytest.param(
            "raw_bar",
            ([FUTURE], RULE),
            ([FUTURE | {"close": 6.0} | LATER], None),
            None,
            ("admission_out_of_order", 0, 0, {}, 1, 0),
            id="known before the held version",
        ),
        pytest.param(
            "raw_bar",
            ([FUTURE], RULE),
            ([FUTURE | {"close": 6.0} | LATER], None),
            NEVER_WINS,
            (None, 1, 0, {}, 2, 1),
            id="known before a held version that never wins",
        ),
        pytest.param(
            "provider_symbol",
            ([SYMBOL | {"valid_to": "2024-01-05"}], RULE),
            ([SYMBOL | {"valid_to": "2024-01-08"}], RULE),
            None,
            (None, 1, 0, {}, 3, 2),
            id="an interval pair",
        ),
    ],
)
def test_one_fact_is_one_version_however_it_is_staged(
    root, monkeypatch, table, held, staged, added, expected
):
    """A staged row is a new version only when its conformed content differs from its key's newest
    one: each held version is superseded once, a new one is known from its admission, and an
    all-dropped batch is recorded with its drops once, though its commit is retried."""
    with HostLog.open(root) as log:
        port = seed(
            root,
            log,
            [
                ("2024-01-05", "21:00:00", False),
                ("2024-01-08", "18:00:00", True),
                ("2099-01-02", "21:00:00", False),
            ],
        )
        rule = {"family": "lag_rule", "name": "yf-close", "version": 2}
        text = canonical(
            rule
            | {"text": "two hours after", "spec": {"lag_seconds": 7200}}
            | {"relation": "not_comparable"}
        )
        log.record("definition.registered", ("definition", "yf-close/2"), rule, text=text.decode())
        with stage(
            root, table, log.require_lineage("provider", "yf"), arrow(held[0]), lag=held[1]
        ) as first:
            port.commit(first)
        if added == NEVER_WINS:  # the held version made never current, as a carry leaves it
            port.lake.execute(
                f"INSERT INTO lake.world.superseded SELECT world_table_id('{table}'), version_id,"
                f" TIMESTAMPTZ '-infinity', admission_id FROM lake.world.{table}"
            )
        elif added:  # a nullable column the table gains after the held version
            port.lake.execute(f"ALTER TABLE lake.world.{table} ADD COLUMN {added} DOUBLE")
        refused, done, admission = None, None, None
        try:
            with stage(
                root, table, log.require_lineage("provider", "yf"), arrow(staged[0]), lag=staged[1]
            ) as second:
                admission = second.admission_id
                if expected[3] or table == "corporate_action":  # retry after its owed event

                    def failing(*_):
                        monkeypatch.setattr(storeport, "repair", repair)
                        raise OSError("the repair failed")

                    monkeypatch.setattr(storeport, "repair", failing)
                    with pytest.raises(OSError, match="the repair failed"):
                        port.commit(second)
                done = port.commit(second)
        except DataError as error:
            refused = error.failure.code.removeprefix("data_layer.")
        read = port.lake.execute
        versions = read(f"SELECT count(*) FROM lake.world.{table}").fetchone()[0]
        replaced, most = read(
            "SELECT count(*), coalesce(max(n), 0) FROM"
            " (SELECT count(*) AS n FROM lake.world.superseded GROUP BY version_id)"
        ).fetchone()
        events = log.read(
            "SELECT json_extract(attrs, '$.dropped'), json_extract(attrs, '$.known_us') FROM event"
            " WHERE type = 'admission.committed' AND subject_id = ?",
            (admission,),
        )
        with closing(sqlite3.connect(root / "machine" / "log.sqlite")) as other:  # committed only
            kept = other.execute(
                "SELECT count(*) FROM event WHERE type = 'admission.committed' AND subject_id = ?",
                (admission,),
            ).fetchone()[0]
        if table == "corporate_action":
            parts = log.read(
                "SELECT json_extract(attrs, '$.parts'), json_extract(attrs, '$.rewritten')"
                " FROM event WHERE type = 'admission.committed' AND subject_id = ?",
                (admission,),
            )
            assert [(json.loads(row[0]), row[1]) for row in parts] == [([], 1)]
        known = {int(at) for _, at in events}
        unknown = read(
            f"SELECT count(*) FROM lake.world.{table} WHERE admission_id = ?"
            " AND epoch_us(known_asof) NOT IN (SELECT unnest(?::BIGINT[]))",
            (admission, sorted(known)),
        ).fetchone()[0]
        written = read(
            f"SELECT count(*) FROM lake.world.{table} WHERE admission_id = ?", (admission,)
        ).fetchone()[0]
        port.close()
    got = (done.rows, done.rewritten, done.dropped) if done else (0, 0, {})
    assert (refused, *got, versions, replaced) == expected
    if (
        done and not done.rows and not done.rewritten and done.dropped and not written
    ):  # no catalog commit carries it
        assert kept == 1, "an all-dropped admission's judgment is committed before its staging goes"
    assert most <= 1
    assert [json.loads(dropped or "{}") for dropped, _ in events] == (
        [expected[3]] if any(expected[1:4]) or table == "corporate_action" else []
    )
    assert unknown == 0


@pytest.mark.proves("data_layer.a_source_supersedes_only_with_a_later_write")
def test_an_interval_keeps_its_history_and_a_source_supersedes_only_with_a_later_write(root):
    """A closed interval is written as its open and closing versions, a later change of its end is
    known from its admission, and a bar is superseded only by a row its source wrote after its
    value's last write, a later write of the same value moving that time without a version."""
    symbol = {"listing_id": LISTING, "symbol": "AAA", "valid_from": "2024-01-05"}
    bar = {"listing_id": LISTING, "session_date": "2024-01-05", "close": 1.0}
    bar |= {"source_observed_at": "2024-02-01 00:00:00+00", "source_payload_digest": "original"}
    bars = [
        bar,
        bar | {"close": 0.5, "source_observed_at": "2024-01-31 00:00:00+00"},  # older
        bar | {"close": 0.7},  # the same write time, another value
        bar | {"close": 2.0, "source_observed_at": "2024-02-02 00:00:00+00"},  # later
        bar
        | {"close": 2.0, "source_observed_at": "2024-03-01 00:00:00+00"}
        | {"source_payload_digest": "next"},  # metadata still leaves this a rewrite, not a version
        bar | {"close": 3.0, "source_observed_at": "2024-02-15 00:00:00+00"},  # before the rewrite
        bar
        | {"close": 2.0, "source_observed_at": "2024-03-01 00:00:00+00"}
        | {"source_payload_digest": "next"},  # the same again
    ]
    rule = ("yf-close", 1)
    with HostLog.open(root) as log:
        port = seed(
            root, log, [("2024-01-05", "21:00:00", False), ("2024-01-08", "18:00:00", True)]
        )
        with stage(
            root,
            "provider_symbol",
            log.require_lineage("provider", "yf"),
            arrow([symbol | {"valid_to": "2024-01-05"}]),
            lag=rule,
        ) as s:
            first = port.commit(s)
        with stage(
            root,
            "provider_symbol",
            log.require_lineage("provider", "yf"),
            arrow([symbol | {"valid_to": "2024-01-08"}]),
            lag=rule,
        ) as s:
            moved = (s.admission_id, port.commit(s))
        done = []
        for row in bars:
            with stage(
                root, "raw_bar", log.require_lineage("provider", "yf"), arrow([row]), lag=rule
            ) as staged:
                done.append(port.commit(staged))
        known = dict(log.read("SELECT admission_id, known_us FROM admission"))[moved[0]]
        read = "SELECT list(valid_to ORDER BY valid_to) FROM lake.world.provider_symbol x"
        read += " WHERE known_asof <= make_timestamptz(?) AND NOT EXISTS (SELECT 1 FROM"
        read += " lake.world.superseded s WHERE s.version_id = x.version_id"
        read += " AND s.superseded_asof <= make_timestamptz(?))"
        ten_pm, half_day = 1_704_492_000_000_000, 1_704_740_400_000_000  # 01-05 22:00, 01-08 19:00
        ends = [
            port.lake.execute(read, (cutoff, cutoff)).fetchone()[0]
            for cutoff in (ten_pm - 1, ten_pm, half_day, known - 1, known)
        ]
        closes = port.lake.execute("SELECT close FROM raw_bar_latest").fetchall()
        versions = port.lake.execute("SELECT list(close ORDER BY close) FROM lake.world.raw_bar")
        versions = versions.fetchone()[0]
        port.close()
    assert (first.rows, moved[1].rows) == (2, 1)
    assert ends == [
        None,
        [date(2024, 1, 5)],
        [date(2024, 1, 5)],
        [date(2024, 1, 5)],
        [date(2024, 1, 8)],
    ]
    # A row that does not win is still kept once, as a version with no interval in the current
    # view: its batch takes a snapshot, and the latest close is unchanged.
    assert [(d.snapshot is None, d.rows, d.dropped, d.rewritten) for d in done] == [
        (False, 1, {}, 0),
        (False, 0, {"older": 1}, 0),
        (False, 0, {"equal_time": 1}, 0),
        (False, 1, {}, 0),
        (False, 0, {}, 1),
        (False, 0, {"older": 1}, 0),
        (True, 0, {}, 0),
    ]
    assert (closes, versions) == ([(2.0,)], [0.5, 0.7, 1.0, 2.0, 3.0])


STAGE = r"""
import sys, uuid
from pathlib import Path
import pyarrow as pa
import pyarrow.parquet as pq
from contextlib import closing, nullcontext
from alphalattice.foundation.data_layer.log import attach
from alphalattice.foundation.data_layer.project import require_lineage
from alphalattice.foundation.data_layer.store import as_columns, stage
rows = [{"listing_id": str(uuid.UUID(int=i % 500)), "session_date": f"{2000 + i // 500}-01-01",
         "close": float(i), "source_observed_at": "2024-02-01 00:00:00+00"}
        for i in range(100_000)]
rows = pa.table(as_columns(rows))
root = Path(sys.argv[1])
with closing(attach(root)) as con:
    provider = require_lineage(con, "provider", "yf")

write_table = pq.write_table

def held_write(*args, **kwargs):
    print("staging", flush=True)
    if sys.stdin.readline() != "append committed\n":
        raise RuntimeError("staging released before the append committed")
    return write_table(*args, **kwargs)

pq.write_table = held_write
with stage(root, "raw_bar", provider, rows) as staged:
    print(staged.row_count, flush=True)
"""


@pytest.mark.proves("data_layer.heavy_work_runs_beside_the_writer")
def test_an_append_waits_no_longer_while_a_large_admission_is_staged(root):
    """The Host commits an append while another process holds a 100,000-row Parquet stage."""
    with (
        HostLog.open(root) as log,
        spawn.InteractiveSession(timeout=120, stop_scope="tree") as session,
    ):
        child = session.start(
            [sys.executable, "-c", STAGE, str(root)],
            **(CHILD | {"stdin": subprocess.PIPE}),
            stdout=subprocess.PIPE,
        )
        assert child.stdout is not None
        assert child.stdout.readline() == "staging\n"
        sequence = log.record("outcome.observed", attrs={"n": 1})
        log.flush()
        with closing(host.attach(root)) as reader:
            event = reader.execute("SELECT seq FROM event WHERE seq = ?", (sequence,)).fetchone()
            assert event is not None and event["seq"] == sequence
        session.send("append committed\n")
        assert child.stdout.readline() == "100000\n"
        assert child.wait(timeout=120) == 0
        session.check()


BLOB = {"type": "model", "type_version": 1, "meaning": "a fitted model", "identity_kind": "content"}


def _produced(log: HostLog, artifact: str, storage: str) -> None:
    """Record `artifact` with a `storage` body: a blob's file, an inline body or no rows yet."""
    attrs = BLOB | {"storage": storage, "content_digest": f"blake3:{artifact}"}
    body = b"model" if storage == "inline" else None
    log.record("artifact.produced", ("artifact", artifact), attrs, body=body)


def _holds(log: HostLog, holder: str, monkeypatch) -> None:
    """Give artifact `a` the holder a case names, by its root's own events."""
    log.record("workspace.created", ("workspace", "w1"), {"name": "w1"})
    if holder in ("workspace", "deleted workspace") or holder.startswith("ended work"):
        log.record("artifact.held", ("artifact", "a"), {}, workspace="w1")
    if holder in ("pin", "unpinned"):
        log.record("artifact.pinned", ("artifact", "a"), {"pin_id": "p1"})
    if holder == "unpinned":
        log.record("artifact.unpinned", ("artifact", "a"), {"pin_id": "p1"})
    if holder.startswith("ended work"):
        uses = ("training-set", *(["label"] if holder.endswith("another use") else []))
        for use in uses:
            array_uses.name_use(log, "a", use, "w1")
        for ended in (2 - len(uses), 0):  # written once
            assert array_uses.release(log, "w1", "training-set", {"blake3:a"}, "fit") == ended
    if holder == "ended work of one of two":
        log.record("workspace.created", ("workspace", "w2"), {"name": "w2"})
        log.record("artifact.held", ("artifact", "a"), {}, workspace="w2")
    if holder == "ended work, then its pin":  # eight days after the work ended
        log.record("artifact.pinned", ("artifact", "a"), {"pin_id": "p1"})
        ended_at = host.wall_time_ns
        monkeypatch.setattr(host, "wall_time_ns", lambda: ended_at() + 8 * 86_400 * 10**9)
        log.record("artifact.unpinned", ("artifact", "a"), {"pin_id": "p1"})
    if holder == "ended work asked for again":
        log.record("artifact.held", ("artifact", "a"), {}, workspace="w1")
    if holder == "ended work, a deletion withdrawn":
        for status in ("missing", "deleted"):  # no person confirmed it
            governance.record_workspace_status(log, "w1", status)
        governance.withdraw_deletions(log)
    if holder == "deleted workspace":
        governance.record_workspace_status(log, "w1", "deleted", plan_hash="confirmed")


@pytest.mark.proves("data_layer.a_body_goes_only_when_nothing_holds_it")
@pytest.mark.parametrize(
    ("holder", "unheld", "retention_days", "kept"),
    [
        pytest.param("workspace", timedelta(0), None, True, id="held by its workspace"),
        pytest.param("pin", timedelta(0), None, True, id="held by a pin"),
        pytest.param("none", timedelta(days=7), None, True, id="held by the window"),
        pytest.param("none", timedelta(days=7), "30", True, id="held by the configured window"),
        pytest.param("none", timedelta(0), None, False, id="collected when none holds it"),
        pytest.param("unpinned", timedelta(0), None, False, id="collected once unpinned"),
        pytest.param("ended work, then its pin", timedelta(days=7), None, True, id="from the pin"),
        pytest.param("deleted workspace", timedelta(days=7), None, False, id="at once by delete"),
        pytest.param("ended work", timedelta(0), None, False, id="collected once its work ended"),
        pytest.param("ended work", timedelta(days=7), None, True, id="held seven days from there"),
        pytest.param("ended work beside another use", timedelta(0), None, True, id="held for it"),
        pytest.param("ended work of one of two", timedelta(0), None, True, id="held by the other"),
        pytest.param("ended work asked for again", timedelta(0), None, True, id="held again"),
        pytest.param(
            "ended work, a deletion withdrawn", timedelta(0), None, False, id="not taken back"
        ),
        pytest.param(
            "ended work, a clock set back",
            timedelta(days=7),
            None,
            True,
            id="held as the clock is set back",
        ),
        pytest.param(
            "deleted workspace", timedelta(0), None, False, id="collected once unheld by delete"
        ),
    ],
    ids=str,
)
def test_the_collector_takes_a_body_only_when_no_reference_pin_or_window_holds_it(
    root, monkeypatch, holder, unheld, retention_days, kept
):
    """The collector takes a body no live reference, pin or window holds: its event first, then
    its file; a held one, or one younger than the window, stays."""
    monkeypatch.setattr(governance, "UNHELD", unheld)
    with HostLog.open(root) as log:
        _produced(log, "a", "blob")
        if holder.startswith(("ended work", "deleted")):  # a month after it was made
            now = host.wall_time_ns
            monkeypatch.setattr(host, "wall_time_ns", lambda: now() + 30 * 86_400 * 10**9)
        _holds(log, holder, monkeypatch)
        if holder == "ended work, a clock set back":  # before the body was made
            monkeypatch.setattr(host, "wall_time_ns", lambda: now() - 30 * 86_400 * 10**9)
        (root / "blobs" / "a").write_bytes(b"model")
        port = open_store_fixture(root, log)
        if retention_days is not None:
            in_two_weeks = log.clock() + timedelta(days=14) // timedelta(microseconds=1)
            monkeypatch.setattr(log, "clock", lambda: in_two_weeks)
        with override(Change("test-retention", {"ALPHALATTICE_RETENTION_DAYS": retention_days})):
            collected = port.collect_unheld()
        port.close()
        state = log.read("SELECT body_state FROM artifact WHERE artifact_id = 'a'")[0][0]
    assert collected == ([] if kept else ["a"])
    assert (state, (root / "blobs" / "a").exists()) == (
        ("present", True) if kept else ("collected", False)
    )


@pytest.mark.proves("data_layer.every_body_kind_is_collected_and_a_crash_finishes_at_start")
@pytest.mark.parametrize("mixed_storage", [False, True], ids=["one-body", "three-bodies"])
def test_each_body_kind_goes_and_a_crash_after_the_event_is_finished_at_the_next_start(
    root, monkeypatch, mixed_storage
):
    """A blob, an inline body and a table's rows are collected; the event commits before a body
    goes, so a crash between them leaves the body queued, removed at the next start, and a
    collected body is never held again."""
    monkeypatch.setattr(governance, "UNHELD", timedelta(0))
    with observe_log_open(root, monkeypatch):
        opened = HostLog.open(root)
    with opened as log:
        port = open_store_fixture(root, log)
        with stage(root, "execution_outcome", None, arrow([outcome("2024-01-02")])) as staged:
            port.commit(staged)
        bodies = [("art-1", "table")]
        if mixed_storage:
            bodies.extend((("b", "blob"), ("i", "inline")))
            (root / "blobs" / "b").write_bytes(b"model")
        for artifact, storage in bodies:
            _produced(log, artifact, storage)
        monkeypatch.setattr(storeport, "remove_bodies", lambda *_: None)  # a crash: none removed
        with log_statements(log) as statements:
            collected = port.collect()
        with log.reading() as con:
            assert verify_whole(con)
        port.close()
        queued = [row[0] for row in log.read("SELECT handle FROM deletion_queue ORDER BY 1")]
        monkeypatch.undo()
        port = open_store_fixture(root, log)
        rows = port.lake.execute("SELECT count(*) FROM lake.results.execution_outcome").fetchone()
        port.close()
        with pytest.raises(DataError) as refused:
            log.record("artifact.held", ("artifact", "art-1"), {})
        left = log.read("SELECT count(*) FROM deletion_queue")[0][0]
        inline = log.read("SELECT count(*) FROM artifact_body")[0][0]
    assert collected == len(bodies)
    assert queued == (["blobs/b", "results/art-1"] if mixed_storage else ["results/art-1"])
    assert sum(sql.startswith("INSERT INTO event (") for sql in statements) == 1
    assert sum(sql.startswith("INSERT INTO deletion_queue") for sql in statements) == 1
    assert sum("UPDATE artifact AS a SET body_state" in sql for sql in statements) == 1
    assert sum(sql.startswith("INSERT OR REPLACE INTO chain_head") for sql in statements) == 1
    assert (rows[0], left, inline, (root / "blobs" / "b").exists()) == (0, 0, 0, False)
    assert sorted(port.started["collected"]) == queued
    assert refused.value.failure.code == "data_layer.artifact_held_collected"
