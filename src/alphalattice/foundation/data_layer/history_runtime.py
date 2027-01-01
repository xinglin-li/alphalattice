"""The machine's log as this process holds it, and the research history the Host records in it.

A process writes the log of the data root it holds (`held`): `ALPHALATTICE_DATA_ROOT`, else the
application data folder (`%LOCALAPPDATA%/AlphaLattice` on Windows, `$XDG_DATA_HOME/alphalattice`
elsewhere). It takes the root's lock at its first write, a Task's or the Host's, and keeps it until
`close_history`. Only one process holds a data root: another is refused by name
(`data_layer.host_running`), with the way on, a second data root or the other Host closed. A copy
of a workspace (a model sandbox, a saved-object readback) opens on a data root of its own
(`own_root`), so its Tasks never enter the machine's history; a restored workspace's first open is a
workspace like any other.

The Host opens its workspace's history when it starts (`open_history`): the held log, the reading
views and its workspace's row. A Host whose log or views will not open does not start: its Tasks
are written to that log. Research paths call `record` beside what they write today; it writes only
in a Host whose history is open (`recording`), and returns None elsewhere. Each event is a small
row in the step's own transaction; no artifact is kept, copied or hashed for its sake.

The open history also holds the Host's StorePort (`store`), the one writer of the catalog's world
tables, opened at its first use, so a Host that admits nothing never opens the catalog.

The open history also holds the Host's tracer (`spans.tracer_provider` over its log). `step` opens
one span for one step the Host serves, in the trace its client's W3C headers name, and `traced`
appends the spans a worker handed back with its answer. Both do nothing outside a Host whose
history is open.
"""

from __future__ import annotations

import ipaddress
import json
import logging
import os
import secrets
import sqlite3
import threading
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from contextlib import ExitStack, closing, contextmanager, nullcontext
from datetime import UTC, date, datetime, timedelta
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final
from urllib.parse import urlsplit

import alphalattice.foundation.data_layer.array_uses as array_uses
import alphalattice.foundation.data_layer.experiences as experiences
import alphalattice.foundation.data_layer.governance as governance
import alphalattice.foundation.data_layer.knowledge as knowledge
import alphalattice.foundation.data_layer.lessons as lessons
import alphalattice.foundation.data_layer.project as project
import alphalattice.foundation.data_layer.recall as recall
import alphalattice.foundation.data_layer.return_series as return_series
import alphalattice.foundation.data_layer.taken as taken
from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.domain_contracts import telemetry_names as telemetry
from alphalattice.capabilities.domain_contracts.environment import offline
from alphalattice.foundation.data_layer import factor_view, operation_folder
from alphalattice.foundation.data_layer.admit import secrets_in
from alphalattice.foundation.data_layer.asking import STATEMENTS_IDLE, WAIT_SECONDS, StatementReader
from alphalattice.foundation.data_layer.breakdown import goal_trace as traced_goal
from alphalattice.foundation.data_layer.breakdown import whole_calls
from alphalattice.foundation.data_layer.factor_view import Factors
from alphalattice.foundation.data_layer.log import (
    HostLog,
    _committed_guard,
    await_workers,
    define_in,
    envelope,
    read_committed_log,
    release_committed_log,
    set_host_log,
    uuid7,
)
from alphalattice.foundation.data_layer.reading import (
    _PART_ROWS,
    CONDITION_METRIC_VERSION,
    CONDITION_TYPE,
    CatalogReader,
    condition_events,
    reading_session,
)
from alphalattice.foundation.data_layer.root import (
    DATA_ROOT_ENV,
    PlaceCarried,
    create_data_root,
    data_root,
    make_body_directory,
    publish_body,
    require_catalog_attachment,
    write_carried,
)
from alphalattice.foundation.data_layer.source_tables import FOLDER as SOURCE_ROWS
from alphalattice.kernel import storage
from alphalattice.kernel.clock import utc_now, wall_time_ns
from alphalattice.kernel.config import Change, process_override
from alphalattice.kernel.config import current as process_config
from alphalattice.kernel.egress import direct_session
from alphalattice.kernel.execution import Timers, execution_port, interruptible
from alphalattice.kernel.files import resolved_path
from alphalattice.kernel.identity import FileDigestTrust, seal_bytes

if TYPE_CHECKING:
    from alphalattice.foundation.data_layer.knowledge import Retrieved
    from alphalattice.foundation.data_layer.result_receipts import ResultReceiptFrontier
    from alphalattice.foundation.data_layer.spans import ExternalSpanProcessor
    from alphalattice.foundation.data_layer.store import StorePort

OTLP_ENDPOINT_ENV: Final = "OTEL_EXPORTER_OTLP_ENDPOINT"
OTLP_TRACES_ENDPOINT_ENV: Final = "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT"
OTLP_METRICS_ENDPOINT_ENV: Final = "OTEL_EXPORTER_OTLP_METRICS_ENDPOINT"
_OTLP_SIGNAL_ENDPOINT_ENV: Final = {
    "traces": OTLP_TRACES_ENDPOINT_ENV,
    "metrics": OTLP_METRICS_ENDPOINT_ENV,
}
OTLP_CONTENT_ENV: Final = "OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT"
EVIDENCE_TYPE: Final = "research_evidence"
"""The artifact type of a trial's execution evidence, registered by the Host as its own."""


_EVIDENCE_TEXT: Final = "What one research trial's Desk run did: its program, inputs and artifacts."
SCORE_METRICS: Final = {
    "ic_t": (
        "The t of a score's mean rank correlation with the forward return, allowing for returns"
        " that share sessions (Newey-West); dims carry the horizon."
    ),
    "held_excess": (
        "What the 35 best-scored names earned above the rest, a session's mean, in the units of"
        " the study's own return; dims carry the horizon."
    ),
    "held_excess_t": "The t of `held_excess`, by the same test as `ic_t`; dims carry the horizon.",
}
"""The metrics a study records beside its mean rank correlation; the Host registers them as its
own, since a data root made before them holds only the metrics it was seeded with."""
SCORE_T_VERSION: Final = 2
"""The version of a study's two t's that is recorded now: the first is of another error, by which
luck passed two or three times as often as it said for a score that looks a month ahead."""
SCORE_T_METRICS: Final = {
    "ic_t": (
        "A score's mean rank correlation with the forward return, in its own errors: how far that"
        " mean would move had the same days come in another order, `sessions_together` of them kept"
        " as they are; dims carry the horizon and that number."
    ),
    "held_excess_t": "`held_excess` in its own errors, as `ic_t`; dims carry the same.",
}
"""What the two are in that version."""
_RETURN_SERIES_TEXT: Final = "A trial's headline monthly return series, kept with its profile."
_CONDITION_TEXT: Final = "A market's condition at a selection's cutoff, as registered metrics."
STEPS: Final = {
    telemetry.SPAN_GEN_AI_RETRIEVAL: (
        [],
        "none",
        "One source-scoped hybrid retrieval.",
    ),
    telemetry.SPAN_HOST_REQUEST: (
        [telemetry.OPERATION],
        "none",
        "One request a client sent the Host: its operation and route.",
    ),
    telemetry.SPAN_WORKER_CALL: (
        [telemetry.CALL],
        "none",
        "One call a Host worker ran for the step that sent it.",
    ),
    telemetry.SPAN_PRODUCT_OPERATION: (
        [telemetry.OPERATION, telemetry.CALLER],
        "optional",
        "One product operation the Host served; a record past the attributes' bound is the text.",
    ),
    telemetry.SPAN_CLI_CALL: (
        [telemetry.COMMAND],
        "none",
        "One CLI invocation: the command an agent or the person ran.",
    ),
    telemetry.GEN_AI_OPERATION_SEARCH_MEMORY: (
        [telemetry.GEN_AI_OPERATION_NAME, telemetry.GEN_AI_MEMORY_STORE_ID],
        "none",
        "One read of an agent memory store, as the gen_ai conventions name it.",
    ),
}
"""The Host's own step types, by required attributes and text: each span `step`, `begin` and a
worker open is one of these events."""
FACTS: Final = {
    telemetry.EVENT_TASK_TRANSITION: (
        "task",
        [],
        "optional",
        "A Task Control transition: a wake or a command's return.",
    ),
    telemetry.EVENT_ARTIFACT_VERIFIED: (
        "artifact",
        [],
        "optional",
        "A result's artifact, verified.",
    ),
    telemetry.EVENT_AGENT_ACTIVITY: (
        "agent_event",
        [telemetry.EVENT_KIND],
        "optional",
        "What an agent's client reported; its summary is the text.",
    ),
    telemetry.EVENT_PERSON_QUESTION: (
        None,
        [telemetry.CODE, telemetry.STATE],
        "none",
        "A question asked of the person, or answered.",
    ),
    telemetry.EVENT_CLOCK_CORRELATED: (
        None,
        [],
        "optional",
        "One correlation of a source's clock with the Host's.",
    ),
    telemetry.EVENT_REQUEST_REFUSED: (
        None,
        [telemetry.OPERATION, telemetry.FAILURE_CODE, telemetry.CALLER],
        "none",
        "A request the Host refused.",
    ),
}
"""The Host's own fact types, by subject kind, required attributes and text: each log record `fact`
emits is one of these events."""

_EPOCH: Final = datetime(1970, 1, 1, tzinfo=UTC)
_lock = threading.RLock()
"""Protect the in-memory handles and state. Release before using the log or StorePort."""
_opening = threading.RLock()
"""Serialize creation of an unpublished log, independently of the Host lifecycle."""
_lifecycle = threading.RLock()
"""Serialize Host start, last close and process-local root switches."""
CALLS_KEPT: Final = 1024
"""The live CLI calls, and the conversations' last calls, the Host keeps for links."""
_calls: dict[str, tuple[list[str], dict[str, Any]]] = {}
_conversations: dict[str, str] = {}
_once = threading.Lock()
_open: dict[str, Any] = {}
_catalog_surfaces: dict[Path, CatalogReader] = {}
_catalog_lock = threading.Lock()


def held(root: Path | None = None) -> HostLog:
    """This process's log: its data root's, opened at the first call and held until
    `close_history`. Refused by name when another process holds the root
    (`data_layer.host_running`, with the way on), its log does not open, or this process holds
    another root (`data_layer.root_held`): a process writes one data root's log. The Task workers
    of a Host that held the root and ended are waited for first (`await_workers`): they may still
    hold its log for a moment."""
    _, log = _log_at(root)
    if log is not None:
        return log
    with _opening:
        where, log = _log_at(root)
        if log is not None:
            return log
        try:
            create_data_root(where, before_log_writer=True)
            await_workers(where)
            log = HostLog.open(where)
        except DataError as error:
            if error.failure.code != "data_layer.host_running":
                raise
            raise DataError(
                "Send the same request once more: where the AlphaLattice Host that holds the data "
                f"root {where} serves this project, it answers. Where it serves another, set "
                f"{DATA_ROOT_ENV} to a folder of this project's own",
                code="data_layer.host_running",
            ) from error
        except (sqlite3.Error, OSError) as error:
            raise DataError(
                f"the log at {where} did not open ({error}); restore it from its last backup",
                code="data_layer.log_unavailable",
            ) from error
        set_host_log(log)
        with _lock:
            _open.update(log=log, root=where)
        return log


def _log_at(root: Path | None) -> tuple[Path, HostLog | None]:
    """Resolve the root and check the published log under the state lock."""
    with _lock:
        where = data_root() if root is None else root
        log: HostLog | None = _open.get("log")
        if log is not None and Path(_open["root"]) != Path(where):
            raise DataError(
                f"this process holds the data root {_open['root']}, not {where}",
                code="data_layer.root_held",
            )
        return where, log


def holding() -> HostLog | None:
    """The log this process holds, if it holds the data root named now; it takes none."""
    with _lock:
        log: HostLog | None = _open.get("log")
        return log if log is not None and Path(_open["root"]) == data_root() else None


def open_first() -> None:
    """Open the log when this process holds none of any root: a first open comes before `_once`,
    never under it."""
    with _lock:
        opened = "log" in _open
    if not opened:
        held()


def host_duckdb(root: Path) -> Any | None:
    """The loaded DuckDB instance held by this root's open Host history."""
    with _lock:
        active = _open.get("root")
        if active is not None and resolved_path(active) == resolved_path(root):
            return _open.get("duckdb")
        return None


def store() -> StorePort | None:
    """The Host's StorePort over its data root, opened at the first call and kept until the history
    closes; None outside a Host whose history is open, and without the data extra. Its opening
    reads the log, so it takes the log's guard before this module's lock, in the order a writer
    holding a log unit takes them when it records: the other order deadlocks the first open from
    a worker thread against a writer's unit. Once open, outside both, the Host's start collects the
    bodies nothing holds (`StorePort.collect_unheld`); a restore's own opening never does."""
    with _lock:
        port: StorePort | None = _open.get("store")
        log: HostLog | None = _open.get("log")
    if port is not None or log is None:
        return port
    with log.reading():
        with _lock:
            if _open.get("log") is not log:
                return None
            port = _open.get("store")
            if port is not None or not recording() or _open.get("reading") is None:
                return port
            root = Path(_open["root"])
            wal_held = "catalog_wal" in _open
        from alphalattice.foundation.data_layer.store import StorePort  # lazy: the data extra

        port = StorePort.open(
            root,
            log,
            owner=host_duckdb(root),
            owner_lifetime=True,
            wal_held=wal_held,
            bound=_renew_readers,
        )
        with _lock:
            _open["store"] = port
    # The collector takes the backup's lock first, so run it outside the log guard.
    port.started["unheld"] = port.collect_unheld()
    port.started["operations"] = operation_folder.sweep(root, port.log.read)
    return port


def _renew_readers() -> None:
    """Have the reading processes, the pages' and the statements', open their views again at their
    next read: a table was declared in the catalog after they opened."""
    with _lock:
        readers = [_open[name] for name in ("reading", "asking") if _open.get(name) is not None]
    for reader in readers:
        reader.renew()


def catalog_root() -> Path:
    """The catalog root the process reads by default, including the held Host's root."""
    with _lock:
        return (_open.get("root") or data_root()).resolve()


@contextmanager
def catalog_session(
    root: Path | None = None,
    *,
    verify_attachment: bool = False,
    with_receipt_frontier: bool = False,
) -> Iterator[Any | None]:
    """A catalog cursor with its requested Panel attachment or result receipt frontier."""
    where = catalog_root() if root is None else root.resolve()
    with _held_cursor(where) as (cursor, identity, frontier):
        if cursor is None:
            if verify_attachment or with_receipt_frontier:
                yield None, None
            else:
                yield None
            return
        if verify_attachment:
            require_catalog_attachment(where, identity)
        with interruptible(cursor.interrupt):
            if verify_attachment:
                yield cursor, identity
            elif with_receipt_frontier:
                yield cursor, frontier
            else:
                yield cursor
        if verify_attachment:
            require_catalog_attachment(where, identity)


def release_catalog_surfaces() -> None:
    """Let go of the catalogs this process reads outside a Host, once a command is answered: it
    may be an app's tool server, which would keep the root's files open. One that another command
    of the process is reading on closes with that read."""
    with _catalog_lock:
        surfaces = [*_catalog_surfaces.values()]
        _catalog_surfaces.clear()
    for surface in surfaces:
        surface.retire()


def _catalog_surface(root: Path) -> CatalogReader | None:
    """The process's one current catalog outside a Host, opened under the catalog lock, its views
    bound to the tables that stand now."""
    surface = _catalog_surfaces.get(root)
    if surface is not None and surface.outgrown():
        surface.rebind(root)
    if surface is None and (root / "machine" / "catalog.sqlite").is_file():
        identity = FileDigestTrust.identity(root / "machine" / "catalog.sqlite")
        connection = reading_session(root, log=False, owner_lifetime=True)
        if connection is not None:
            for previous in _catalog_surfaces.values():
                previous.retire()
            _catalog_surfaces.clear()
            surface = _catalog_surfaces[root] = CatalogReader(connection, catalog_identity=identity)
    return surface


@contextmanager
def _catalog_held(root: Path) -> Iterator[CatalogReader | None]:
    """The process's one current catalog outside a Host, under the catalog lock. Opening it reads
    the log, and a reader of the log may ask for the catalog, so the log reader's lock is first."""
    with _catalog_lock:
        surface = _catalog_surfaces.get(root)
        if surface is not None and not surface.outgrown():
            yield surface
            return
    with _committed_guard, _catalog_lock:
        yield _catalog_surface(root)


@contextmanager
def _catalog_borrowed(root: Path) -> Iterator[CatalogReader | None]:
    """That catalog for one read, which it stays open for whatever else of the process ends."""
    with _catalog_held(root) as surface:
        lent = None if surface is None else surface.lend()
    if lent is None:
        yield None
        return
    try:
        yield lent
    finally:
        lent.give_back()


@contextmanager
def _held_cursor(
    where: Path,
) -> Iterator[tuple[Any | None, tuple[object, ...] | None, ResultReceiptFrontier | None]]:
    """A cursor on the catalog this process holds at `where`: the Host's lake, else this process's
    catalog surface, opened here when none is. With it, the catalog file's identity, taken once
    at the holding's opening, and its result receipts' frontier."""
    port = store() if where == catalog_root() else None
    if port is not None:
        with closing(storage.cursor(port.lake)) as cursor:
            yield cursor, port.catalog_identity, port.receipt_frontier
        return
    with _catalog_borrowed(where) as surface:
        if surface is None:
            yield None, None, None
            return
        with closing(surface.cursor()) as cursor:
            yield cursor, surface.catalog_identity, surface.receipt_frontier


@contextmanager
def held_catalog(root: Path) -> Iterator[tuple[Any, tuple[object, ...] | None] | None]:
    """The catalog this process holds at `root`, as `catalog_session` reads it: a cursor on it and
    the catalog file's identity, taken once at the holding's opening; None when there is none.
    A proof that binds the catalog reads its identity and its metadata on this one holding, never
    beside it on a second SQLite library."""
    with _held_cursor(root.resolve()) as (cursor, identity, _):
        if cursor is None:
            yield None
            return
        with interruptible(cursor.interrupt):
            yield cursor, identity


@contextmanager
def _catalog_reader(root: Path | None) -> Iterator[CatalogReader | None]:
    """The Host's own reader where it holds that root, else this process's catalog, borrowed."""
    with _catalog_lock:
        host_root = _open.get("root") if recording() else None
        where = (root or host_root or data_root()).resolve()
        hosts = host_root is not None and host_root.resolve() == where
        surface = _open.get("catalog_reader") if hosts else None
        if hosts and surface is None and (port := _open.get("store")) is not None:
            # A catalog made on the first write was absent when the Host opened.
            surface = _open["catalog_reader"] = CatalogReader(
                storage.cursor(port.lake, owner_lifetime=True)
            )
    if hosts:
        yield surface
        return
    with _catalog_borrowed(where) as borrowed:
        yield borrowed


@contextmanager
def stream_catalog(query: str, parameters: Sequence[Any], *, root: Path) -> Iterator[Any | None]:
    """Stream a shaped query without opening the Data writer."""
    with _catalog_reader(root) as surface:
        if surface is None:
            yield None
            return
        with surface.stream(query, parameters) as result:
            yield result


@contextmanager
def catalog_projection(
    stage: str, query: str, parameters: Sequence[Any], *, root: Path | None = None
) -> Iterator[Any | None]:
    """Read one shaped result on the held catalog. Materialize it inside this context."""
    with _catalog_reader(root) as surface:
        if surface is None:
            yield None
            return
        with surface.projection(stage, query, parameters) as result:
            yield result


def workspace_folder_key(workspace: Path) -> str:
    """Use the ordinary workspace spelling for log identity, including Windows extended paths."""
    return str(resolved_path(workspace))


def workspace_on_log(
    folder: Path, name: str, workspace_id: str | None = None, root: Path | None = None
) -> str:
    """The held log's id for the workspace in `folder`, recording it when it is new.

    The Host names its workspace's id; it is recorded with the folder it was opened from, which
    belongs to that workspace alone from then on. Without an id, the folder's workspace is the
    one the log knows by that folder, or a new one.
    """
    log, where = held(root), workspace_folder_key(folder)
    with log.unit() as con:
        if workspace_id is None:
            known = con.execute(
                "SELECT workspace_id, status FROM workspace"
                " WHERE folder = ? AND status IN ('active', 'missing')",
                (where,),
            ).fetchone()
            if known is not None:
                if known[1] == "missing":  # its folder holds it again
                    governance.record_workspace_status(log, str(known[0]), "active")
                return str(known[0])
            workspace_id = uuid7()
        subject, place = (
            ("workspace", workspace_id),
            {
                "folder": where,
                telemetry.PRICE_READ_TRACKED: "1",
            },
        )
        status = con.execute(
            f"SELECT w.status, {project.UNCONFIRMED_DELETION} FROM workspace w"
            " WHERE w.workspace_id = ?",
            (workspace_id,),
        ).fetchone()
        if status is not None:
            if status[0] == "deleted" and not status[1]:
                raise DataError(
                    f"Workspace {workspace_id} was deleted. Create a new workspace to continue.",
                    code="data_layer.workspace_deleted",
                )
            if status[0] in ("missing", "deleted"):
                governance.record_workspace_status(log, workspace_id, "active")
            log.record("workspace.opened", subject, place, workspace=workspace_id)
        else:
            log.record("workspace.created", subject, place | {"name": name}, workspace=workspace_id)
    return workspace_id


def mark_missing(*, long_missing: bool = False) -> list[str]:
    """Reconcile workspace folders on the serving Host and return the IDs first marked missing."""
    opened = opened_log()
    if opened is None:
        return []
    return governance.reconcile_workspaces(opened[0], long_missing=long_missing)


def missing_workspaces() -> list[dict[str, Any]]:
    """The workspaces missing for so long that the person is asked about them
    (`governance.missing_workspaces`). None outside a recording Host."""
    opened = opened_log()
    return governance.missing_workspaces(opened[0]) if opened is not None else []


def delete_missing(offered: dict[str, Any], plan_hash: str) -> bool:
    """Record a missing workspace deleted on the person's word (`governance.delete_missing`)."""
    opened = opened_log()
    return opened is not None and governance.delete_missing(opened[0], offered, plan_hash)


def deleted_workspaces(receipt: str) -> list[tuple[str, list[dict[str, Any]]]]:
    """The deleted workspaces, each with the receipts recorded since its deletion. None outside a
    recording Host."""
    opened = opened_log()
    if opened is None:
        return []
    rows = opened[0].read(
        "SELECT w.workspace_id, r.attrs FROM workspace w LEFT JOIN event r ON r.type = ?"
        " AND r.subject_kind = 'workspace' AND r.subject_id = w.workspace_id"
        " AND r.seq > w.status_seq WHERE w.status = 'deleted' ORDER BY w.workspace_id, r.seq",
        (receipt,),
    )
    deleted: dict[str, list[dict[str, Any]]] = {}
    for workspace_id, attrs in rows:
        receipts = deleted.setdefault(str(workspace_id), [])
        if attrs is not None:
            receipts.append(json.loads(attrs))
    return list(deleted.items())


def admit_removal(
    workspace_id: str, receipt: str, attrs: Mapping[str, Any], *, resumed: bool = False
) -> bool:
    """Admit a deleted workspace's files to go when its folder is confirmed absent.

    Record the receipt durably on the first try. A resumed try already has its receipt.
    Return False outside a recording Host."""
    opened = opened_log()
    if opened is None:
        return False
    log = opened[0]
    with log.unit() as con:
        row = con.execute(
            "SELECT status, folder FROM workspace WHERE workspace_id = ?", (workspace_id,)
        ).fetchone()
        if row is None or row[0] != "deleted":
            return False
        if governance.folder_present(row[1]) is not False:
            return False
        if not resumed:
            log.record(receipt, ("workspace", workspace_id), dict(attrs), workspace=workspace_id)
    log.flush()
    return True


def _capture_message_content() -> bool:
    """Whether the OpenTelemetry GenAI capture mode permits content on spans."""
    return process_config().get(OTLP_CONTENT_ENV, "").strip().lower() in {
        "span_only",
        "span_and_event",
    }


def _otlp_endpoint(signal: str) -> str:
    """The OTLP/HTTP URL the process names for `signal` (traces or metrics): its own variable, else
    the base endpoint with the signal's path; empty when neither is set."""
    config = process_config()
    own = config.secret(_OTLP_SIGNAL_ENDPOINT_ENV[signal])
    endpoint = own.reveal().strip() if own is not None else ""
    if endpoint:
        return endpoint
    base = config.secret(OTLP_ENDPOINT_ENV)
    base_endpoint = base.reveal().strip() if base is not None else ""
    return f"{base_endpoint.removesuffix('/')}/v1/{signal}" if base_endpoint else ""


def _loopback(host: str | None) -> bool:
    """Whether `host` is a literal loopback address (127.0.0.0/8 or ::1), never a resolved name."""
    try:
        return ipaddress.ip_address(host or "").is_loopback
    except ValueError:
        return False


def otlp_refusal(endpoint: str, *, offline: bool) -> str | None:
    """Why `endpoint` may not receive OTLP, or None when it may: it is an HTTP URL without
    credentials, query or fragment, and offline only a receiver at a literal loopback address is
    admitted, since one on this machine is no egress; any other host is refused by name."""
    try:
        address = urlsplit(endpoint)
        host = address.hostname
    except ValueError:
        return "otlp.endpoint_invalid"
    if (
        address.scheme not in {"http", "https"}
        or not host
        or address.username is not None
        or address.password is not None
        or address.query
        or address.fragment
        or secrets_in({"endpoint": endpoint})
    ):
        return "otlp.endpoint_invalid"
    if offline and not _loopback(host):
        return f"otlp.offline_host_refused: {host}"
    return None


def _otlp_exporter(
    signal: str, can_export: Callable[[bool], bool] | None
) -> tuple[Any, bool] | None:
    """The SDK's OTLP/HTTP exporter for `signal` and whether its receiver is on loopback; it sends a
    batch while the workspace's network control allows it, and offline only to a loopback receiver.
    None when no endpoint is named or it is refused."""
    log = logging.getLogger(__name__)
    endpoint = _otlp_endpoint(signal)
    if not endpoint:
        return None
    if (refusal := otlp_refusal(endpoint, offline=offline())) is not None:
        log.warning("OTLP %s export is off: %s", signal, refusal)
        return None
    loopback = _loopback(urlsplit(endpoint).hostname)

    def allowed() -> bool:
        try:
            if (loopback or not offline()) and can_export is not None and can_export(loopback):
                return True
            log.warning("OTLP export is off: workspace network is not allowed")
        except Exception as error:
            log.warning(
                "OTLP export is off: network control unavailable (%s)", type(error).__name__
            )
        return False

    try:
        if signal == "traces":
            from opentelemetry.exporter.otlp.proto.http.trace_exporter import (  # lazy: opt-in
                OTLPSpanExporter as Exporter,
            )
            from opentelemetry.sdk.trace.export import (  # lazy: opt-in export
                SpanExportResult as Result,
            )
        else:
            from opentelemetry.exporter.otlp.proto.http.metric_exporter import (  # lazy: opt-in
                OTLPMetricExporter as Exporter,
            )
            from opentelemetry.sdk.metrics.export import (  # lazy: opt-in export
                MetricExportResult as Result,
            )

        class NetworkBoundExporter(Exporter):
            def export(self, batch, *args, **kwargs):
                return super().export(batch, *args, **kwargs) if allowed() else Result.FAILURE

        # No ambient proxy may carry a loopback send off the machine.
        session = direct_session() if loopback else None
        return NetworkBoundExporter(endpoint=endpoint, session=session), loopback
    except (OSError, ValueError) as error:
        log.warning(
            "OTLP export is off: endpoint or exporter unavailable (%s)", type(error).__name__
        )
        return None


def _remote(processor: Any, can_export: Callable[[bool], bool] | None) -> Any:
    """Scrub and send opted-in OTLP traces on `_otlp_exporter`'s terms."""
    bound = _otlp_exporter("traces", can_export)
    if bound is None:
        return None
    exporter, loopback = bound
    return processor(exporter, include_content=_capture_message_content(), loopback=loopback)


def _remote_meters(can_export: Callable[[bool], bool] | None) -> Any:
    """A meter provider sending opted-in OTLP metrics on the traces' terms, each histogram point's
    exemplar sampled by the SDK's trace-based filter; None when no metrics endpoint is admitted, so
    a Host with no collector records no metric."""
    bound = _otlp_exporter("metrics", can_export)
    if bound is None:
        return None
    from opentelemetry.sdk.metrics import (  # lazy: opt-in export
        MeterProvider,
        TraceBasedExemplarFilter,
    )
    from opentelemetry.sdk.metrics.export import (  # lazy: opt-in export
        PeriodicExportingMetricReader,
    )

    reader = PeriodicExportingMetricReader(bound[0])
    return MeterProvider(
        [reader], exemplar_filter=TraceBasedExemplarFilter(), shutdown_on_exit=False
    )


@contextmanager
def own_root(folder: Path) -> Iterator[Path]:
    """Hold `folder` as this process's data root while a copy of a workspace opens, so the copy's
    Tasks go to a log of its own and never the machine's; the root held before comes back after,
    and the catalog read on `folder` outside a Host is let go with the hold, so a folder made again
    at that path is read afresh; it closes with whoever still reads on it. Refused by name
    (`data_layer.root_held`) while this process's Host records."""
    with ExitStack() as settings:
        with _lifecycle, _opening, _lock:
            if recording():
                raise DataError(
                    f"this process's Host records in {_open['root']}; "
                    "a copy opens in another process",
                    code="data_layer.root_held",
                )
            aside = dict(_open)
            settings.enter_context(
                process_override(
                    Change("borrow-history-root", {DATA_ROOT_ENV: str(folder)}), native=True
                )
            )
            _open.clear()
        set_host_log(None)
        failure: BaseException | None = None
        try:
            yield folder
        except BaseException as error:
            failure = error
            raise
        finally:
            close_failure: BaseException | None = None
            with _lifecycle, _opening:
                try:
                    _close_history()
                except BaseException as error:
                    close_failure = error
                with _lock:
                    _open.update(aside)
                    try:
                        settings.close()
                    except BaseException as error:
                        if close_failure is None:
                            close_failure = error
                        else:
                            close_failure.add_note(f"Restoring the data root setting: {error}")
                set_host_log(aside.get("log"))
            try:
                with _catalog_lock:
                    surface = _catalog_surfaces.pop(folder.resolve(), None)
                if surface is not None:
                    surface.retire()
            except BaseException as error:
                if close_failure is None:
                    close_failure = error
                else:
                    close_failure.add_note(f"Closing the borrowed catalog: {error}")
            if close_failure is not None:
                if failure is None:
                    raise close_failure
                failure.add_note(f"Closing the borrowed history: {close_failure}")
                for note in getattr(close_failure, "__notes__", ()):
                    failure.add_note(note)


def release_history() -> None:
    """A Host's stop: its events are committed, and its history closes with the last Host this
    process opened on it."""
    with _lifecycle:
        with _lock:
            hosts = _open.get("hosts", 0) - 1
            log = _open.get("log")
            if hosts > 0:
                _open["hosts"] = hosts
        if hosts > 0:
            log.flush()
        else:
            _close_history()


def close_history() -> None:
    """Commit the open batch, close the reading session and release the data root; the live
    calls and the conversations' last calls go with it, so a history opened again links nothing
    to a call of the one before."""
    with _lifecycle:
        _close_history()


def _close_history() -> None:
    """Detach the Host's handles after its guarded reads, then close them outside both locks."""
    with _opening:
        with _lock:
            log = _open.get("log")
        with log.reading() if log is not None else nullcontext(), _lock:
            _calls.clear()
            _conversations.clear()
            _open.pop("hosts", None)
            _open.pop("remote", None)
            port = _open.pop("store", None)
            with _catalog_lock:
                catalog_reader = _open.pop("catalog_reader", None)
            readers = [_open.pop(one, None) for one in ("reading", "asking")]
            _open.pop("experience_recovery_failed", None)
            duckdb = _open.pop("duckdb", None)
            catalog_wal = _open.pop("catalog_wal", None)
            _open.pop("log", None)
            _open.pop("workspace", None)
            _open.pop("provider_series", None)
            _open.pop("portfolio_catalog_workspaces", None)
            _open.pop("root", None)
            provider = _open.pop("tracer", None)
            logger = _open.pop("logger", None)
            _open.pop("exporter", None)
            _open.pop("facts", None)
        set_host_log(None)

    failure: BaseException | None = None
    # End every span before closing the log and releasing its root.
    for close in (
        logger.shutdown if logger is not None else None,
        provider.shutdown if provider is not None else None,
        catalog_reader.close if catalog_reader is not None else None,
        port.close if port is not None else None,
        duckdb.close if duckdb is not None else None,
        catalog_wal.close if catalog_wal is not None else None,
        recall.close,
        *(partial(one.close, ended=True) for one in readers if one is not None),
        log.close if log is not None else None,
    ):
        if close is None:
            continue
        try:
            close()
        except BaseException as error:
            if failure is None:
                failure = error
            else:
                failure.add_note(f"Closing a history resource: {error}")
    if failure is not None:
        raise failure


def _hold_existing_result(log: HostLog, artifact: str) -> None:
    """Keep a shared result for the current workspace when it does not already hold it."""
    workspace = _open["workspace"]
    if workspace is not None and not log.read(
        "SELECT 1 FROM live_ref WHERE artifact_id = ? AND root_kind = 'workspace' AND root_id = ?",
        (artifact, workspace),
    ):
        log.record("artifact.held", ("artifact", artifact), {}, workspace=workspace, node="host")
        log.flush()


def _result_writer(upgrade_owner: tuple[Any, Path] | None) -> tuple[Any, Path, Any]:
    """Resolve the held StorePort and confirm an upgrade uses the same owner."""
    port = store()
    with _lock:
        log, root = _open.get("log"), _open.get("root")
        if log is None or root is None or port is None:
            raise DataError("Host data root is unavailable", code="data_layer.history_unavailable")
        if upgrade_owner is not None and (
            log is not upgrade_owner[0] or resolved_path(root) != resolved_path(upgrade_owner[1])
        ):
            raise DataError("upgrade owns a different data root", code="upgrade.refused")
    return log, root, port


def _produce_result_artifact(
    log: HostLog,
    artifact: str,
    kind: str,
    digest: str,
    metadata: Mapping[str, Any],
    row_count: int,
    meaning: str,
    *,
    workspace: str | None,
    held: bool | None = None,
) -> None:
    current = log.read(
        "SELECT max(version) FROM definition WHERE family = 'artifact_type' AND name = ?", (kind,)
    )
    attrs = {
        "type": kind,
        "type_version": int(current[0][0]),
        "identity_kind": "content",
        "storage": "table",
        "meaning": meaning,
        "content_digest": digest,
        "shape": dict(metadata),
        "row_count": row_count,
    }
    if held is not None:
        attrs["held"] = held
    log.record(
        "artifact.produced",
        ("artifact", artifact),
        attrs,
        workspace=workspace,
        node="host",
    )
    log.flush()


def _record_result_count(log: HostLog, artifact: str, count: int) -> None:
    """Record the count once after the artifact's body is committed."""
    if not log.read("SELECT 1 FROM measure WHERE artifact_id = ?", (artifact,)):
        log.record(
            "result.recorded",
            ("artifact", artifact),
            {"measures": [["n_obs", 1, {}, count]]},
            workspace=_open["workspace"],
            node="host",
        )
        log.flush()


def kept_file_workspace(folder: Path) -> str | None:
    """The id of the registered workspace whose folder is `folder`, or None when the log holds
    none: its kept files (`kept_files`) are named by it."""
    with log_reader() as (_root, read):
        rows = read(
            "SELECT workspace_id FROM workspace WHERE folder = ? AND status = 'active'",
            (workspace_folder_key(folder),),
        )
    return str(rows[0][0]) if len(rows) == 1 else None


def active_workspace_peers(workspace: Path) -> tuple[Path, ...]:
    """Other active folders bound to this data root, available only to a registered workspace."""
    folder = workspace_folder_key(workspace)
    with log_reader() as (_root, read):
        rows = read(
            "SELECT peer.folder FROM workspace peer WHERE peer.status = 'active'"
            " AND peer.folder IS NOT NULL AND peer.folder != ?"
            " AND EXISTS (SELECT 1 FROM workspace current"
            " WHERE current.folder = ? AND current.status = 'active') ORDER BY peer.folder",
            (folder, folder),
        )
    return tuple(Path(row[0]) for row in rows)


def read_kept_file(workspace_id: str, name: str) -> bytes | None:
    """The workspace's kept file `name`, proved, or None when it is not kept."""
    import alphalattice.foundation.data_layer.kept_files as kept_files  # lazy: the array door

    with log_reader() as (root, read):
        found: bytes | None = kept_files.read(root, read, workspace_id, name)
    return found


def read_document(digest: str) -> bytes | None:
    """The kept document a digest names, whichever workspace named it (`kept_files.document`)."""
    import alphalattice.foundation.data_layer.kept_files as kept_files  # lazy: the array door

    with log_reader() as (root, read):
        found: bytes | None = kept_files.document(root, read, digest)
    return found


def document_kept(digest: str) -> bool:
    """Whether the log keeps the document a digest names, its body unread."""
    import alphalattice.foundation.data_layer.arrays as arrays  # lazy: numpy, BLAKE3 and Parquet

    with log_reader() as (_root, read):
        known = arrays.profile(read, digest)
    return known is not None and known["body_state"] == "present"


def kept_file_digest(workspace_id: str, name: str) -> str | None:
    """The digest of the workspace's kept file `name`, or None when it is not kept."""
    import alphalattice.foundation.data_layer.kept_files as kept_files  # lazy: the array door

    with log_reader() as (_root, read):
        digest: str | None = kept_files.digest_of(read, workspace_id, name)
    return digest


def kept_file_names(workspace_id: str, folder: str, *, by_write: bool = False) -> list[str]:
    """The names of the workspace's kept files directly in `folder`: sorted, or `by_write`, the
    one written last at the end."""
    import alphalattice.foundation.data_layer.kept_files as kept_files  # lazy: the array door

    with log_reader() as (_root, read):
        found: list[str] = kept_files.names(read, workspace_id, folder, by_write=by_write)
    return found


def kept_files_held(workspace_id: str) -> dict[str, str]:
    """Every kept file of the workspace: its name and its newest digest."""
    import alphalattice.foundation.data_layer.kept_files as kept_files  # lazy: the array door

    with log_reader() as (_root, read):
        held_files: dict[str, str] = kept_files.held(read, workspace_id)
    return held_files


def keep_workspace_file(
    workspace_id: str,
    name: str,
    data: bytes | memoryview,
    *,
    durable: bool = True,
    rewrite: bool = False,
    also: Collection[str] = (),
) -> str:
    """Keep `data` as the workspace's file `name` on the log this process holds, the one its kept
    files are read from (`log_reader`): a Host's, else its data root's, opened (`held`).
    Returns its digest. `rewrite` and `also`: `kept_files.keep`'s."""
    import alphalattice.foundation.data_layer.kept_files as kept_files  # lazy: the array door

    log = _kept_file_log()
    digest: str = kept_files.keep(
        Path(_open["root"]),
        log,
        workspace_id,
        name,
        data,
        durable=durable,
        rewrite=rewrite,
        also=also,
    )
    return digest


def keep_workspace_files(workspace_id: str, files: Mapping[str, bytes | memoryview]) -> None:
    """Keep several files of the workspace as one change, all of them or none
    (`kept_files.keep_set`)."""
    import alphalattice.foundation.data_layer.kept_files as kept_files  # lazy: the array door

    kept_files.keep_set(Path(_open["root"]), _kept_file_log(), workspace_id, files)


def remove_workspace_file(workspace_id: str, name: str) -> None:
    """Remove the workspace's kept file `name` on the log its kept files are read from."""
    import alphalattice.foundation.data_layer.kept_files as kept_files  # lazy: the array door

    kept_files.remove(_kept_file_log(), workspace_id, name)


def workspace_files_alone(workspace_id: str, inside: str) -> tuple[int, dict[str, int]]:
    """How many files the workspace keeps under `inside`, and the bytes of each body that would go
    with them, by its digest (`kept_files.alone`)."""
    import alphalattice.foundation.data_layer.kept_files as kept_files  # lazy: the array door

    with log_reader() as (_root, read):
        found = kept_files.alone(read, workspace_id, inside)
    return len(found.names), dict(found.bodies.values())


def forget_workspace_files(workspace_id: str, inside: str) -> int:
    """Remove the workspace's kept files under `inside` with every body nothing else holds
    (`kept_files.forget`). Returns how many bodies another reader still has open, which the
    deletion queue takes at the Host's next start."""
    import alphalattice.foundation.data_layer.kept_files as kept_files  # lazy: the array door
    from alphalattice.foundation.data_layer.store import delete  # lazy: DuckDB

    log, root = _kept_file_log(), Path(_open["root"])
    with governance.COPYING:
        gone = [
            delete(root, log, f"blobs/{one}")
            for one in kept_files.forget(log, workspace_id, inside)
        ]
        log.flush()
    return gone.count(False)


def _kept_file_log() -> HostLog:
    """The log a kept file is written to: the one this process holds, whatever its root, as reads
    take it (`log_reader`); else the data root's, opened and held."""
    log: HostLog | None = _open.get("log")
    return log if log is not None else held()


def carry_arrays(
    workspace: Path, copy: Path, *, root: Path | None = None, place: PlaceCarried = write_carried
) -> int:
    """Write the arrays the log (`root`'s when named) holds for `workspace` into its copy `copy`,
    in the old lane form; the Host that admits the copy (`move_carried`) moves them onto the log
    its process holds. `place` is asked for each array's file.
    Returns the arrays carried.

    contract: carried lanes retire when a copy carries its own segment of the log, as carried
    Tasks do (`carry_tasks`)."""
    import alphalattice.foundation.data_layer.arrays as arrays  # lazy: numpy, BLAKE3 and Parquet

    where = data_root() if root is None else root
    log = holding()
    if log is not None and Path(_open["root"]) == Path(where):
        return _carry(arrays, log.read, where, workspace, copy, place)
    if not (where / "machine" / "log.sqlite").is_file():
        return 0
    with read_committed_log(where) as con:
        return _carry(arrays, _query(con), where, workspace, copy, place)


def _carry(
    arrays: Any,
    read: Callable[..., Any],
    root: Path,
    workspace: Path,
    copy: Path,
    place: PlaceCarried,
) -> int:
    known = read(
        "SELECT workspace_id FROM workspace WHERE folder = ? AND status = 'active'",
        (workspace_folder_key(workspace),),
    )
    if not known:
        return 0
    workspace_id = str(known[0][0])
    count = int(arrays.carry(read, root, workspace_id, copy, place=place))
    arrays.carry_uses(read, workspace_id, copy, place=place)
    rows = read(
        "SELECT a.content_digest, json_extract(a.shape, '$.layout'), b.content_digest,"
        " b.body_state, b.type_id = (SELECT definition_id FROM definition_name"
        " WHERE family = 'artifact_type' AND name = 'array'), held.artifact_id"
        " FROM live_ref l JOIN artifact a ON a.artifact_id = l.artifact_id"
        " JOIN definition_name d ON d.definition_id = a.type_id"
        " LEFT JOIN event_artifact u ON u.seq = a.produced_seq AND u.role = 'used'"
        " LEFT JOIN artifact b ON b.artifact_id = u.artifact_id"
        " LEFT JOIN live_ref held ON held.artifact_id = b.artifact_id"
        " AND held.root_kind = 'workspace' AND held.root_id = l.root_id"
        " WHERE l.root_kind = 'workspace' AND l.root_id = ?"
        " AND d.family = 'artifact_type' AND d.name = 'alpha_part'"
        " ORDER BY a.content_digest, json_extract(a.shape, '$.layout'),"
        " b.body_state = 'present' DESC, a.produced_seq DESC",
        (workspace_id,),
    )
    target = copy / arrays.CARRIED / "alpha-parts.json"
    ended = array_uses.released(read, workspace_id)
    if rows or target.exists():
        # A part's own relation comes first: the newest whose body stands, else the newest.
        parts: dict[tuple[Any, Any], list[Any]] = {}
        for row in rows:
            gone = row[3] == "collected" or row[2] in ended
            if (
                not row[0]
                or not row[1]
                or not row[2]
                or not (gone or row[3] == "present")
                or row[4] != 1
                or (row[5] is None and not gone)
            ):
                raise DataError(
                    "an Alpha part relation cannot be carried", code="data_layer.part_invalid"
                )
            parts.setdefault((row[0], row[1]), list(row[:3]))
        payload = json.dumps(list(parts.values()), separators=(",", ":")).encode()
        place(target, payload, partial(_write_index, target, payload))
    _carry_kept_files(read, workspace_id, copy / arrays.CARRIED, place)
    return count


def _write_index(target: Path, payload: bytes) -> None:
    make_body_directory(target.parent)
    staged = target.with_name(f".{target.name}.{os.getpid()}.tmp")
    publish_body(staged, target, sealed=seal_bytes(staged, payload))


def _carry_kept_files(
    read: Callable[..., Any], workspace_id: str, carried: Path, place: PlaceCarried
) -> None:
    """The workspace's kept files' index into its copy's carried arrays, whose bodies `arrays.carry`
    wrote beside it, in the order of their newest writes; the copy's Host names them under its own
    id at admission."""
    import alphalattice.foundation.data_layer.kept_files as kept_files  # lazy: the array door

    files = kept_files.held(read, workspace_id)
    target = carried / kept_files.CARRIED
    if not files and not target.exists():
        return
    payload = json.dumps([[n, d] for n, d in files.items()], separators=(",", ":")).encode()
    place(target, payload, partial(_write_index, target, payload))


def _import_kept_files(log: HostLog, folder: Path, workspace: str) -> None:
    """Name the kept files a copy carries under `workspace`, in their carried write order, once
    their carried bodies are kept. A name the log already has any event for under `workspace` is
    not named again: the index stays in the copy and is read at every start, so it applies once,
    and a write or removal since then stands. An index naming a body the copy did not carry is
    refused by name."""
    import alphalattice.foundation.data_layer.arrays as arrays  # lazy: numpy, BLAKE3 and Parquet
    import alphalattice.foundation.data_layer.kept_files as kept_files  # lazy: the array door

    index = folder / arrays.CARRIED / kept_files.CARRIED
    if index.is_symlink():
        raise DataError("the copy's kept-file index is a link", code="data_layer.kept_file_missing")
    if not index.is_file():
        return
    rows = json.loads(index.read_text(encoding="utf-8"))
    known = kept_files.known(log.read, workspace)
    for name, digest in rows:
        if name in known:
            continue
        if arrays.profile(log.read, digest) is None:
            raise DataError(
                f"the copy names its file {name} by a body it does not carry",
                code="data_layer.kept_file_missing",
            )
        kept_files.index(log, workspace, name, digest)


def _query(con: sqlite3.Connection) -> Callable[[str, tuple[Any, ...]], list[Any]]:
    return lambda sql, args: con.execute(sql, args).fetchall()


@contextmanager
def read_by_name(where: Path) -> Iterator[None]:
    """Say a log that cannot be read by name, wherever in a read SQLite finds it so.

    Raises:
        DataError: `data_layer.history_unavailable`, with the way on.
    """
    try:
        yield
    except sqlite3.Error as error:
        raise DataError(
            f"the log at {where} cannot be read ({error}); start the Host on its data root",
            code="data_layer.history_unavailable",
        ) from error


@contextmanager
def log_reader(root: Path | None = None) -> Iterator[tuple[Path, Callable[..., Any]]]:
    """The data root and a query on its log: the log this process holds, else a read-only
    attachment for this read. With `root`, that of a data root another Host may serve."""
    log: HostLog | None = _open.get("log")
    if log is not None and (
        root is None or resolved_path(root) == resolved_path(Path(_open["root"]))
    ):
        yield Path(_open["root"]), log.read
        return
    where = root or data_root()
    if not (where / "machine" / "log.sqlite").is_file():
        yield where, lambda _sql, _args: []  # a root with no log yet holds no array
        return
    with ExitStack() as stack:
        with read_by_name(where):
            con = stack.enter_context(read_committed_log(where))
        yield where, _query(con)


def record(
    type_: str,
    subject: tuple[str | None, str | None] = (None, None),
    attrs: Mapping[str, Any] | None = None,
    **more: Any,
) -> int | None:
    """Append one research event through the Host's log, in the Host's workspace unless `more`
    names another; None outside a Host whose history is open."""
    opened = opened_log()
    if opened is None:
        return None
    log, workspace = opened
    if type_ == "trial" and more.get("phase") in {"completed", "failed", "cancelled"}:
        try:
            port = store()
            native = (
                {"status": "UNMEASURED"}
                if port is None
                else port.trial_agent_usage(
                    str(subject[1]), workspace_id=str(more.get("workspace", workspace))
                )
            )
        except Exception as error:
            logging.getLogger(__name__).warning(
                "agent_telemetry.trial_unmeasured: %s", type(error).__name__
            )
            native = {"status": "UNMEASURED"}
        attrs = dict(attrs or {}) | {"agent_telemetry": native}
    more.setdefault("workspace", workspace)
    return int(log.record(type_, subject, attrs, **more))


def recording() -> bool:
    """Whether this process is a Host whose history records."""
    return "workspace" in _open


type Place = tuple[str | None, Path]


def place(folder: Path) -> Place:
    """What a memory of this process keeps an answer about `folder` by: the id its Host opened the
    workspace under, beside the path. A person may delete a folder and make another of the same
    name, and the path alone would answer the new one from the old. Nothing is read."""
    with _lock:
        return _open.get("workspace"), folder


def flush() -> None:
    """Commit the Host's open batch, so a reply never names an event a crash could still lose;
    nothing when this process holds no log."""
    log = _open.get("log")
    if log is not None:
        log.flush()


def opened_log() -> tuple[HostLog, str] | None:
    """The Host's log and its workspace while its history records; None outside a Host."""
    with _lock:
        return (_open["log"], str(_open["workspace"])) if recording() else None


def remote_spans() -> ExternalSpanProcessor | None:
    """What sends spans to the person's own collector; None where they named none."""
    with _lock:
        found: ExternalSpanProcessor | None = _open.get("remote")
        return found


def receive_agent_telemetry(rows: list[dict[str, Any]]) -> int:
    """The Host's existing log lifetime alone may open the catalog's writer, lazily."""
    port = store()
    if port is None:
        raise DataError(
            "The Host has no writable catalog; start a Host with the data extra",
            code="agent_telemetry.host_unavailable",
        )
    return port.telemetry_batch(rows)


def agent_telemetry(host: str, session: str, *, workspace_id: str) -> list[dict[str, Any]] | None:
    """Read the serving Host's exact workspace/vendor/session; absent means unmeasured."""
    port = store()
    return None if port is None else port.agent_telemetry(host, session, workspace_id=workspace_id)


def unplaced_agent_telemetry(*, workspace_id: str) -> int | None:
    """Count this Host workspace's records without a conversation/session identity."""
    port = store()
    return None if port is None else port.unplaced_telemetry(workspace_id=workspace_id)


def read_experience(**filters: Any) -> dict[str, Any] | None:
    """Read the open Host's experience and record the read; None if unavailable."""
    opened = _reader()
    if opened is None:
        return None
    reading, log, workspace = opened
    log.flush()
    scope = filters.get("workspace") or workspace
    trials, notes = reading.read("trials_and_notes", **filters)
    items, total = (
        experiences.recorded(log, **(filters | {"workspace": scope}))
        if scope is not None
        else ([], 0)
    )
    record("experience.read", attrs={"count": len(trials)})
    log.flush()
    return {
        "trials": trials,
        "notes": notes,
        "experiences": items,
        "source_counts": {
            "trials": len(trials),
            "conclusions": sum(note["type"] == "conclusion.drawn" for note in notes),
            "lessons": sum(note["type"] == "lesson.recorded" for note in notes),
            "recorded_experiences": total,
        },
    }


def read_as_of(cutoff_us: int) -> dict[str, Any] | None:
    """What the open Host's workspace knew, tried and decided by `cutoff_us`
    (`reading.as_of`), a read's refusal by its own code; None if unavailable."""
    opened = _reader()
    if opened is None or opened[2] is None:
        return None
    reading, log, workspace = opened
    log.flush()
    found: dict[str, Any] = reading.read("as_of", workspace=workspace, cutoff_us=cutoff_us)
    return found


def read_forward_record(cutoff_us: int | None = None) -> dict[str, Any] | None:
    """The open Host's workspace's forward record as known at `cutoff_us`, now when None
    (`reading.forward_record`); None if unavailable."""
    opened = _reader()
    if opened is None or opened[2] is None:
        return None
    reading, log, workspace = opened
    log.flush()
    found: dict[str, Any] = reading.read("forward_record", workspace=workspace, cutoff_us=cutoff_us)
    return found


def read_study_measures(metrics: Sequence[str]) -> dict[str, dict[str, float | None]]:
    """What each study of the open Host's workspace measured of itself, by its Task: the metrics
    named, all of its first candidate (`reading.study_measures`). Nothing where the history is
    not open. A page reads it, so no search of the experience is recorded."""
    opened = _reader()
    if opened is None or opened[2] is None:
        return {}
    reading, log, workspace = opened
    log.flush()
    found: dict[str, dict[str, float | None]] = reading.read(
        "study_measures", workspace=workspace, metrics=list(metrics)
    )
    return found


@contextmanager
def _held_log() -> Iterator[tuple[HostLog, str | None, Path] | None]:
    """Borrow the log under its guard, with the workspace and root for that lifetime."""
    with _lock:
        log: HostLog | None = _open.get("log")
    if log is None:
        yield None
        return
    with log.reading():
        with _lock:
            workspace, root = _open.get("workspace"), _open.get("root")
            current = _open.get("log") is log and root is not None
        yield (log, workspace, Path(root)) if current else None


def _reader(which: str = "reading") -> tuple[Any, HostLog, str | None] | None:
    """The open Host's reader, or the agents' (`asking`, a StatementReader), its log and
    workspace, with the log let go: a reader's process answers in its own turn, however long it
    takes, while the log is written."""
    with _held_log() as opened:
        reading = _open.get(which)
        return None if opened is None or reading is None else (reading, *opened[:2])


def start_log_reader() -> None:
    """Start the held Host's reader before a Task needs its first view."""
    if (opened := _reader()) is not None:
        opened[0].start_ahead()


def release_log_reader() -> None:
    """Release the reading session once its read is answered, keeping the held history."""
    release_committed_log()
    for which in ("reading", "asking"):
        if (opened := _reader(which)) is not None:
            opened[0].close()


def stop_statements() -> None:
    """End the statement in flight, if any, and let none start before the readers are released:
    a Host's stop joins the requests that wait on one."""
    if (opened := _reader("asking")) is not None:
        opened[0].stop()


def end_statements_when_idle(timers: Timers) -> None:
    """End the statements' process once `STATEMENTS_IDLE` passes without one, by the Host's
    `timers`; a statement in it then sets the time again as it ends."""
    if (opened := _reader("asking")) is None:
        return
    reader: StatementReader = opened[0]
    idle = timers.job("statements-idle", utc_now, reader.end_if_idle)
    reader.answered = lambda: idle.arm(utc_now() + STATEMENTS_IDLE)


def record_review(
    layer: str,
    unit: str,
    verdict: str,
    text: str,
    attribution: str,
    trials: list[str] | None = None,
    named: Sequence[tuple[tuple[str, str], ...]] = (),
) -> dict[str, Any]:
    """Commit the review, its lessons and its first experience before acknowledging the note; each
    lesson with the earlier ones it may say the same as, or the opposite of."""
    with _held_log() as held_log:
        if held_log is None or held_log[1] is None:
            raise ValueError("experience.history_unavailable")
        log, workspace, root = held_log
        with log.unit():
            seq = experiences.record_note(
                log,
                layer,
                unit,
                verdict,
                text,
                workspace=workspace,
                actor=("agent", attribution),
                trials=trials,
                named=named,
            )
            experiences.render_pending(log, root / "blobs", refresh=False)
        log.flush()
        note_id, attrs = log.read("SELECT event_id, attrs FROM event WHERE seq = ?", (seq,))[0]
        said = lessons.earlier(log, lessons.of_note(log, seq))
    return {"note_id": note_id, **json.loads(attrs), "lessons": said}


def record_finding(
    lesson: str,
    found: str,
    by: tuple[str, str],
    why: str,
    attribution: str,
    own: Callable[[str], bool] | None = None,
) -> dict[str, Any]:
    """Record what a later work or lesson of this workspace found of `lesson`; `own` says whether
    the call is from a session of the goal it names."""
    with _held_log() as held_log:
        if held_log is None or held_log[1] is None:
            raise ValueError("experience.history_unavailable")
        log, workspace, _ = held_log
        actor = ("agent", attribution)
        held = lessons.record_finding(
            log, lesson, found, by, why, workspace=workspace, actor=actor, own=own
        )
        log.flush()
        return held


def set_lesson_about(
    lesson: str, named: Sequence[tuple[str, str]], attribution: str
) -> dict[str, Any]:
    """Correct what `lesson` is about, for the openings that find it by that."""
    with _held_log() as held_log:
        if held_log is None or held_log[1] is None:
            raise ValueError("experience.history_unavailable")
        log, workspace, _ = held_log
        actor = ("agent", attribution)
        held = lessons.set_about(log, lesson, named, workspace=workspace, actor=actor)
        log.flush()
        return held


def experience_recovery_failed() -> bool:
    """Whether opening the current history left any saved reviews unrendered."""
    with _lock:
        return _open.get("experience_recovery_failed") is True


def render_in_background() -> None:
    """Refresh older rendered versions off the caller's path."""
    execution_port().process_threads("experience-render", workers=1).submit_latest(
        "notes", render_experiences
    )


def render_experiences() -> list[str]:
    """Refresh versions written by an older renderer, returning the refreshed experiences, once the
    lessons of the notes saved before a lesson stood by itself are taken over."""
    with _held_log() as held_log:
        if held_log is None:
            return []
        log, _, root = held_log
        lessons.take_over(log)
        made = experiences.refresh_rendered(log, root / "blobs")
        log.flush()
        return made


def hypothesis_goal(hypothesis: str, *, expected_goal: str | None = None) -> str | None:
    """Resolve an explicitly selected hypothesis in the current Host's log."""
    with _held_log() as opened:
        if opened is None:
            raise ValueError("experience.history_unavailable")
        log, current_workspace, _ = opened
        rows = log.read(
            "SELECT workspace_id, goal_id FROM hypothesis_scope WHERE hypothesis_id = ?",
            (hypothesis,),
        )
        if not rows:
            raise ValueError("experience.hypothesis_unknown")
        workspace, goal = rows[0]
        if workspace != current_workspace:
            raise ValueError("experience.hypothesis_workspace")
        if expected_goal is not None and goal != expected_goal:
            raise ValueError("experience.hypothesis_goal")
        return goal


def record_hypothesis(goal_id: str, name: str, text: str, actor: tuple[str, str]) -> str:
    """Return the one recorded Host-issued id for a goal statement, including on retry; the check
    and the append are one unit of the log, which may stand in a goal's own."""
    log = _open.get("log")
    if log is None:
        raise ValueError("experience.history_unavailable")
    with log.unit():
        rows = log.read(
            "SELECT e.subject_id, x.text, e.actor_id FROM event e "
            "LEFT JOIN event_text x ON x.seq=e.seq "
            "WHERE e.workspace_id=? AND e.type='hypothesis.stated' "
            "AND json_extract(e.attrs, '$.goal_id')=? "
            "AND json_extract(e.attrs, '$.statement_id')=?",
            (_open["workspace"], goal_id, name),
        )
        if rows:
            if len(rows) != 1 or rows[0][1] != text or rows[0][2] != actor[1]:
                raise ValueError("goal.duplicate_identifier")
            return str(rows[0][0])
        hypothesis_id = str(uuid7())
        record(
            "hypothesis.stated",
            ("hypothesis", hypothesis_id),
            {"goal_id": goal_id, "statement_id": name},
            text=text,
            actor=actor,
        )
    log.flush()
    return hypothesis_id


def record_new(
    exists: str,
    args: tuple[Any, ...],
    type_: str,
    subject: tuple[str | None, str | None] = (None, None),
    attrs: Mapping[str, Any] | None = None,
    **more: Any,
) -> int | None:
    """`record`, unless the row `exists` selects is already in the log; the check and the append
    are one unit of the log. None when it exists or nothing records."""
    if not recording():
        return None
    with _open["log"].unit() as con:
        if con.execute(exists, args).fetchone() is not None:
            return None
        return record(type_, subject, attrs, **more)


def define(
    family: str, name: str, text: str, spec: Mapping[str, Any] | None = None, *, version: int = 1
) -> str | None:
    """Register a version of a Host definition once and return its lineage, or None while
    recording defers. A later version is not comparable with the one before it."""
    if not recording():
        return None
    log: HostLog = _open["log"]
    with log.unit() as con:
        return define_in(
            log, con, family, name, text, spec, workspace=_open["workspace"], version=version
        )


def version(family: str, name: str) -> int | None:
    """The registered version of `family/name` new work is made under, its current one; None
    outside a Host, while deferred, or when nothing registers it."""
    log = _open.get("log")
    found = (
        None
        if log is None
        else log.read(
            "SELECT version FROM definition_current WHERE family = ? AND name = ?", (family, name)
        )
    )
    return int(found[0][0]) if found else None


def selection(window: Mapping[str, Any], *, actor: tuple[str, str]) -> str | None:
    """The id of the Host workspace's selection of `window` (its cutoff_us, universe name,
    valid_from, valid_to and spec): the one it made of an equal window, compared column by column,
    else a new one, named by a UUIDv7. Its universe is registered as a lineage first. None outside
    a Host, or while deferred."""
    if window.get("universe") is not None:
        define("universe", str(window["universe"]), project.UNIVERSE_TEXT)
    if not recording():
        return None
    log: HostLog = _open["log"]
    with log.unit() as con:
        chosen, made = select_in(log, con, window, workspace=_open["workspace"], actor=actor)
    if made:
        _record_condition(chosen, window, actor)
    return chosen


def select_in(
    log: HostLog,
    con: sqlite3.Connection,
    window: Mapping[str, Any],
    *,
    workspace: str,
    actor: tuple[str, str],
) -> tuple[str, bool]:
    """`selection` in `log`'s unit `con`, for `workspace`: its selection of `window`, whose
    universe is registered, and whether it was made now."""
    held = con.execute(project.SAME_WINDOW, project.window(con, workspace, window)).fetchone()
    if held is not None:
        return str(held[0]), False
    made = uuid7()
    log.record("selection.made", ("selection", made), window, workspace=workspace, actor=actor)
    return made, True


def _record_condition(selection: str, window: Mapping[str, Any], actor: tuple[str, str]) -> None:
    """Record the market's condition at a new selection's cutoff (reading.market_condition) as
    one `market_condition` artifact of that selection, its metrics as measures; nothing when the
    selection names no universe, and a warning, never a refusal, when world cannot be read, so a
    trial never waits on it."""
    opened = _reader()
    universe = (
        None
        if window.get("universe") is None
        else definition_lineage("universe", str(window["universe"]))
    )
    if opened is None or universe is None:
        return
    cutoff = int(window["cutoff_us"])
    older = _open.get("provider_series")
    measured = 1 if older is not None and older() else CONDITION_METRIC_VERSION
    try:
        values = opened[0].read(
            "market_condition", universe=universe, cutoff_us=cutoff, metric_version=measured
        )
    except DataError as error:
        logging.getLogger(__name__).warning("market_condition.unread: %s", error)
        return
    kind = version("artifact_type", CONDITION_TYPE)  # the Host registers it at its open
    if kind is None:
        return
    produced, result = condition_events(selection, universe, cutoff, values, kind, measured)
    artifact = ("artifact", uuid7())
    record("artifact.produced", artifact, produced, actor=actor)
    record("result.recorded", artifact, result, actor=actor)


def recipe(
    method: str, params: Mapping[str, Any], reads: Iterable[str] = (), *, actor: tuple[str, str]
) -> str | None:
    """The key of the recipe of `method`, at its registered version, with `params`, reading the
    artifacts `reads` names: the Host fills its upstream from their recipes. Defined, with a
    UUIDv7, at its first use. None outside a Host, or while deferred."""
    if not recording():
        return None
    log: HostLog = _open["log"]
    with log.unit() as con:
        return recipe_in(log, con, method, params, reads, workspace=_open["workspace"], actor=actor)


def recipe_in(
    log: HostLog,
    con: sqlite3.Connection,
    method: str,
    params: Mapping[str, Any],
    reads: Iterable[str] = (),
    *,
    workspace: str,
    actor: tuple[str, str],
) -> str:
    """`recipe` in `log`'s unit `con`, defined in `workspace` at its first use."""
    found = con.execute(
        "SELECT definition_id, version FROM definition_current"
        " WHERE family = 'method' AND name = ?",
        (method,),
    ).fetchone()
    if found is None:
        raise DataError(
            f"no method definition is named {method}", code="data_layer.method_unregistered"
        )
    read = sorted(set(reads))
    key = project.recipe_key(found[0], found[1], params, project.upstream(con, read))
    if con.execute("SELECT 1 FROM recipe WHERE recipe_key = ?", (key,)).fetchone() is None:
        attrs = {"method": method, "method_version": found[1], "params": dict(params)}
        attrs |= {"recipe_key": key} | ({"reads": read} if read else {})
        log.record("recipe.defined", ("recipe", uuid7()), attrs, workspace=workspace, actor=actor)
    return key


def record_return_series(
    trial: str,
    months: Sequence[str],
    returns: Sequence[float],
    *,
    actor: tuple[str, str] = ("host", "host"),
) -> str | None:
    """Keep `trial`'s headline monthly return series with its profile, as one inline
    `return_series` artifact (return_series.encode's body); the class read's effective N reads
    the newest one a trial holds. Refused by name for a malformed series or a trial the log does
    not hold; None outside a Host."""
    return_series.encode(months, returns)  # refused by name before the log is read
    log = _open.get("log")
    if log is None or not recording():
        return None
    found = log.read("SELECT recipe_key FROM trial WHERE trial_id = ?", (trial,))
    if not found:
        raise DataError(f"no trial {trial!r} is in the log", code="data_layer.trial_unknown")
    kind = version("artifact_type", return_series.TYPE)  # the Host registers it at its open
    if kind is None:
        return None
    produced, body = return_series.produced(trial, found[0][0], months, returns, kind)
    artifact = uuid7()
    record("artifact.produced", ("artifact", artifact), produced, body=body, actor=actor)
    return artifact


def definition_lineage(family: str, name: str) -> str | None:
    """Resolve any held name to its stored id in the open Host log."""
    log = _open.get("log")
    return None if log is None else log.lineage(family, name)


def read_experience_class(
    *, trial: str, width: str = "method_version", cutoff_us: int | None = None
) -> dict[str, Any] | None:
    """Every trial of `trial`'s experiment class at `width`, as known at `cutoff_us`, with the
    class's spread and search size (`reading.experience_class`), read by the open Host as one
    gen_ai `search_memory` span over the experience store; None if unavailable. The query and
    the records stay off the span: the conventions make both opt-in."""
    return _search_memory(
        "experience_class",
        lambda read: len(read["members"]),
        trial=trial,
        width=width,
        cutoff_us=cutoff_us,
    )


def read_sql(
    *,
    statement: str,
    waits: Callable[[], str | None] = lambda: None,
    factors: Callable[[], Factors | None] = lambda: None,
    count_capped: bool = False,
    save_capped: bool = False,
) -> dict[str, Any] | None:
    """One agent SELECT over the registered views, answered from a locked session
    (`sql_read.answer`) by a reader of its own, since one may take as long as a reader's deadline
    and no page waits for it; as one gen_ai `search_memory` span. `waits` is run as that reader
    says (`StatementReader.read`); `factors` gives what the workspace that asks may read of its
    factors, and is called only for a statement that may name one. None if unavailable."""

    def ask(file: Path | None = None) -> dict[str, Any] | None:
        return _search_memory(
            "sql",
            lambda read: len(read["rows"]),
            statement=statement,
            waits=waits,
            factors=factors,
            count_all=count_capped,
            file=file,
        )

    opened = _reader("asking") if count_capped and save_capped else None
    folder = opened[0].taken if opened is not None else None
    if folder is None:
        return ask()

    started = False
    found = None
    try:
        with taken.staged(folder, parquet=True, wait_seconds=WAIT_SECONDS) as table:
            started = True
            found = ask(table.staged)
            if found is not None and (whole := found.get("whole_table")) is not None:
                whole["path"] = str(table.name_it())
    except DataError as error:
        if not started:
            found = ask()
        elif found is None:
            raise
        if found is not None and found["truncated"]:
            found.pop("whole_table", None)
            found.setdefault("file_issue", {"code": error.failure.code})
    return found


def take_table(
    *,
    statement: str,
    parquet: bool,
    waits: Callable[[], str | None] = lambda: None,
    factors: Callable[[], Factors | None] = lambda: None,
    requested: str | None = None,
) -> dict[str, Any] | None:
    """The whole table of one agent SELECT over the market's views, written to one file by the
    statements' own reader (`taken.take_table`); as one gen_ai `search_memory` span. None if
    unavailable."""
    if (opened := _reader("asking")) is None or opened[0].taken is None:
        return None
    with taken.staged(opened[0].taken, parquet=parquet, wait_seconds=WAIT_SECONDS) as table:
        found = _search_memory(
            "take",
            lambda read: read["rows"],
            statement=statement,
            file=table.staged,
            parquet=parquet,
            waits=waits,
            factors=factors,
            requested=requested,
        )
        if found is None:
            return None
        file = table.name_it()
    return {"file": str(file), "bytes": file.stat().st_size} | found


def read_table(
    *,
    statement: str,
    to: Path,
    at_most: int,
    waits: Callable[[], str | None] = lambda: None,
    factors: Callable[[], Factors | None] = lambda: None,
    cutoff_us: int | None = None,
    exact: bool = True,
) -> dict[str, Any] | None:
    """Every row of one agent SELECT over the market's views, as they stand or as they were known
    at a cutoff, written as Parquet at `to`, a file in the store's staging, by the process that
    read them (`sql_read.table`); None if unavailable."""
    return _search_memory(
        "table",
        lambda read: int(read["rows"]),
        statement=statement,
        file=to,
        at_most=at_most,
        waits=waits,
        factors=factors,
        cutoff_us=cutoff_us,
        exact=exact,
    )


def older_pieces(cutoff_us: int) -> dict[str, list[tuple[list[str], date | None]]]:
    """Each symbol of `price` as known at a cutoff that a named list's older prices stand under,
    with its older pieces (`past_members.older_pieces`); none while the history is not open."""
    opened = _reader()
    if opened is None:
        return {}
    opened[1].flush()
    found: dict[str, list[tuple[list[str], date | None]]] = opened[0].read(
        "older_pieces", cutoff_us=cutoff_us
    )
    return found


def older_listings(cutoff_us: int) -> dict[str, list[str]]:
    """The same with the listings alone."""
    return {
        symbol: sorted({one for held, _ in pieces for one in held})
        for symbol, pieces in older_pieces(cutoff_us).items()
    }


def read_surface(
    *,
    waits: Callable[[], str | None] = lambda: None,
    factors: Callable[[], Factors | None] = lambda: None,
) -> dict[str, Any] | None:
    """What such a SELECT may read, as it stands (`sql_read.described`); None if unavailable."""
    return _search_memory("surface", lambda read: len(read["market"]), waits=waits, factors=factors)


def recall_experiences(
    *, query: str, workspace: str, cutoff_us: int, superseded: bool | None = False, limit: int = 5
) -> dict[str, Any] | None:
    """The experiences in `workspace` as known at `cutoff_us` most like `query` (`recall.recall`,
    one gen_ai.retrieval span), each hit with its text, how alike it is, its recency and
    importance, each cited fact that no longer stands then, and, for each trial its experience is
    on, that trial's class as known then (`read_experience_class`); beside them how alike the
    nearest is. None while the history is not open. With the retrieval models not installed the
    hits are ranked from the full-text half and `vector_half` names the missing half; it is None
    when both halves ran, and where nothing is there to search, which `nearest` then says."""
    with _lock:
        log, root = _open.get("log"), _open.get("root")
        if log is None or root is None or _open.get("reading") is None:
            return None
    # Flushed after `_lock` is let go: a registry write holds the log's guard and then asks
    # `held()` for `_lock`, so flushing under `_lock` would take the two locks in the other order.
    log.flush()
    # Asked before the search: it opens the models, or refuses a pack, for nothing to look through.
    asked: dict[str, Any] = {"query": query, "workspace": workspace, "cutoff_us": cutoff_us}
    if (nothing := recall.nothing_to_search(log, **asked)) is not None:
        return {"score_type": "RELEVANCE", "nearest": nothing, "vector_half": None, "hits": []}
    found, missing = recall.recall(
        log,
        Path(root),
        query=query,
        workspace=workspace,
        cutoff_us=cutoff_us,
        superseded=superseded,
        limit=limit,
    )
    nearest = None if missing is not None else recall.nearest(found)
    classes: dict[str, dict[str, Any] | None] = {}
    for named in dict.fromkeys(trial for item in found for trial in item.trials):
        classes[named] = read_experience_class(trial=named, cutoff_us=cutoff_us)
    return {
        "score_type": "RELEVANCE" if nearest is None else "LIKENESS",
        "nearest": nearest,
        "vector_half": None if missing is None else {"state": "NOT_INSTALLED", "detail": missing},
        "hits": [
            {
                "experience_id": item.hit.hit.source_id,
                "version": int(item.hit.hit.version),
                "score": item.score,
                "likeness": item.likeness,
                "alike": item.alike,
                "recency": item.recency,
                "importance": item.importance,
                "standing": "STALE" if item.stale else "CURRENT",
                "stale": list(item.stale),
                "text": item.hit.text,
                "lessons": lessons.of_review(
                    log, item.hit.hit.source_id, int(item.hit.hit.version)
                ),
                "classes": {trial: classes[trial] for trial in item.trials},
            }
            for item in found
        ],
    }


def index_references(
    *, workspace: str, revisions: Sequence[tuple[str, int]]
) -> recall.ReferenceIndex | None:
    """Chunk and embed the reference revisions `workspace` published (`recall.index_references`);
    None while the history is not open."""
    with _lock:
        log = _open.get("log")
        if log is None or _open.get("reading") is None:
            return None
    # Flushed after `_lock` is let go: a registry write holds the log's guard and then asks
    # `held()` for `_lock`, so flushing under `_lock` would take the two locks in the other order.
    log.flush()
    return recall.index_references(log, workspace=workspace, revisions=revisions)


def search_references(
    query: str,
    *,
    workspace: str,
    cutoff_us: int,
    ranges: tuple[tuple[str, int, int], ...],
    groups: tuple[tuple[str, ...], ...],
    depth: int | None,
    limit: int,
) -> Retrieved | None:
    """The reference chunks of `workspace` most like `query` (`recall.search_references`, one
    gen_ai.retrieval span); None while the history is not open."""
    with _lock:
        log, root = _open.get("log"), _open.get("root")
        if log is None or root is None or _open.get("reading") is None:
            return None
    # Flushed after `_lock` is let go: a registry write holds the log's guard and then asks
    # `held()` for `_lock`, so flushing under `_lock` would take the two locks in the other order.
    log.flush()
    return recall.search_references(
        log,
        Path(root),
        query,
        workspace=workspace,
        cutoff_us=cutoff_us,
        ranges=ranges,
        groups=groups,
        depth=depth,
        limit=limit,
    )


def read_experience_brief(
    *, goal: str, budget: int, cutoff_us: int | None = None, related: tuple[str, ...] = ()
) -> dict[str, Any] | None:
    """What to know before new work on `goal` as known at `cutoff_us`, fitted to `budget`
    tokens (`reading.brief`), read by the open Host as one gen_ai `search_memory` span counting
    the items it took; None if unavailable."""
    return _search_memory(
        "brief",
        lambda read: sum(len(part["items"]) for part in read["parts"]),
        experience_peers=related,
        goal=goal,
        budget=budget,
        cutoff_us=cutoff_us,
    )


def _source_files(log: HostLog, workspace: str) -> tuple[tuple[str, str, str], ...]:
    """What the workspace's own data sources brought, for the process that reads it."""
    import alphalattice.foundation.data_layer.kept_files as kept_files  # lazy: the array door

    found: tuple[tuple[str, str, str], ...] = kept_files.bodies(
        Path(_open["root"]), log.read, workspace, SOURCE_ROWS
    )
    return found


def _told(log: HostLog, waits: Callable[[], str | None]) -> str | None:
    """What `waits` says, with all it wrote committed for the process that reads next."""
    said = waits()
    log.flush()
    return said


def _search_memory(
    name: str,
    count: Callable[[dict[str, Any]], int],
    *,
    experience_peers: tuple[str, ...] | None = None,
    **filters: Any,
) -> dict[str, Any] | None:
    """The reader's `name` read, as one gen_ai `search_memory` client span over the experience
    store, its record count `count` of the answer; the query and the records stay off it, the
    conventions making both opt-in. None while the history is not open."""
    asking = name in {"sql", "surface", "take", "table"}
    opened = _reader("asking" if asking else "reading")
    if opened is None:
        return None
    reading, log, workspace = opened
    if asking:
        filters["waits"] = partial(_told, log, filters["waits"])
        factors = filters.pop("factors")
        if factor_view.may_name(filters.get("statement", factor_view.FACTOR)):
            filters["factors"] = factors()
        if workspace is not None and ("source_" in filters.get("statement", "source_").lower()):
            filters["brought"] = _source_files(log, workspace)
    else:
        log.flush()
    if experience_peers is not None and workspace is not None:
        items, total = experiences.recorded(
            log,
            workspace=workspace,
            goal=filters["goal"],
            related=experience_peers,
            cutoff_us=filters["cutoff_us"],
            limit=_PART_ROWS,
        )
        filters["recorded"] = lessons.by_themselves(log, items), total
        filters["lessons"] = lessons.for_opening(
            log, filters["goal"], cutoff_us=filters["cutoff_us"], limit=_PART_ROWS
        )
    provider = _open.get("tracer")
    if provider is None:
        found: dict[str, Any] = reading.read(name, **filters)
        return found
    from opentelemetry.trace import SpanKind  # lazy: the SDK, once open

    attributes = {
        telemetry.GEN_AI_OPERATION_NAME: telemetry.GEN_AI_OPERATION_SEARCH_MEMORY,
        telemetry.GEN_AI_MEMORY_STORE_ID: "experience",
    }
    with provider.get_tracer("host").start_as_current_span(
        telemetry.GEN_AI_OPERATION_SEARCH_MEMORY, kind=SpanKind.CLIENT, attributes=attributes
    ) as span:
        found = reading.read(name, **filters)
        span.set_attribute(telemetry.GEN_AI_MEMORY_RECORD_COUNT, count(found))
    log.flush()
    return found


@contextmanager
def step(
    name: str,
    headers: Mapping[str, str],
    *,
    caller: tuple[str, str] | None = None,
    goal: str | None = None,
    **attributes: str,
) -> Iterator[Callable[[str, str], None] | None]:
    """One span for one step the Host serves, in the trace `headers` (W3C) name, working for the
    Host's workspace and `goal` and acting for `caller` (an agent's session), whatever the baggage
    names; every span and record under it carries them. Nothing while the history is deferred."""
    provider = _open.get("tracer")
    if provider is None:
        yield
        return
    from opentelemetry import context  # lazy: the SDK, once open

    from alphalattice.foundation.data_layer.spans import context_of  # lazy: the SDK, once open

    # attached, not only the parent: the step's baggage is what its worker calls carry on
    actor = caller or (None, None)
    bound = context_of(
        headers,
        workspace_id=_open["workspace"],
        goal_id=goal,
        actor_kind=actor[0],
        actor_id=actor[1],
    )
    token = context.attach(bound)
    try:
        with provider.get_tracer("host").start_as_current_span(
            name, attributes=attributes, record_exception=False
        ) as span:
            yield span.set_attribute
    finally:
        context.detach(token)


def remember_call_inputs(trace: str, span: str, values: Mapping[str, Any]) -> None:
    """Keep owner-resolved inputs with a live call until its existing end arrives."""
    with _lock:
        if (opened := _calls.get(f"{trace}-{span}")) is not None:
            for field, value in values.items():
                opened[1].setdefault(field, value)


def call_inputs(trace: str, span: str) -> dict[str, Any]:
    """Read the resolved inputs for exactly this live call."""
    with _lock:
        opened = _calls.get(f"{trace}-{span}")
        return {} if opened is None else dict(opened[1])


def call(
    ids: tuple[str, str, str | None],
    started_us: int,
    attributes: Mapping[str, Any],
    *,
    caller: tuple[str, str] | None,
    conversation: str | None = None,
    ended: tuple[int, int] | None = None,
) -> None:
    """Record one CLI invocation's span, `ids` its (trace, span, parent): `started` the first time
    the Host sees it, so a reader sees it live, and completed with `ended` (its end and exit code).
    A conversation's consecutive calls are linked, each to the one before. The caller is the
    actor; a call naming none stays the Host's, marked unattributed. Nothing outside a Host."""
    exporter = _open.get("exporter")
    if exporter is None:
        return
    trace, span, parent = ids
    key = f"{trace}-{span}"
    with _lock:
        opened = _calls.pop(key, None) if ended is not None else None
        links = None if opened is None else opened[0]
        if ended is None and key in _calls:
            return
        if links is None:
            previous = _conversations.pop(conversation, None) if conversation else None
            links = [] if previous is None else [previous]
            if conversation:
                _conversations[conversation] = f"{trace}-{span}"
                _bound(_conversations)
        if ended is None:
            _calls[key] = (links, {})
            _bound(_calls)
    attrs = _attributes(attributes) | ({telemetry.LINKS: links} if links else {})
    attrs |= {} if caller else {telemetry.UNATTRIBUTED: True}
    if ended is not None:
        attrs[telemetry.EXIT_CODE] = ended[1]
    exporter.append(
        envelope(
            telemetry.SPAN_CLI_CALL,
            attrs=attrs,
            phase="started" if ended is None else "completed",
            workspace=_open["workspace"],
            actor=caller or ("host", "host"),
            node="cli",
            trace=trace,
            span=span,
            parent_span=parent,
            started_us=started_us,
            occurred_us=started_us if ended is None else ended[0],
        )
    )


def _bound(kept: dict[str, Any]) -> None:
    """Keep the newest CALLS_KEPT entries: a call whose end never comes is forgotten in time."""
    while len(kept) > CALLS_KEPT:
        kept.pop(next(iter(kept)))


def begin(
    name: str,
    attributes: Mapping[str, Any],
    text: str | None = None,
    *,
    workspace: str | None = None,
) -> dict[str, Any] | None:
    """Start one step the Host ends later (`finish`), a child of the current step, and record its
    started row now with exactly `attributes`, so a reader sees it live; None outside a Host.
    The step carries that row's `event_id`. The Host writes both rows itself, so no attributes
    merge or flatten; a row the log refuses raises its refusal (`DataError`), so the writer never
    counts it kept."""
    exporter = _open.get("exporter")
    if exporter is None:
        return None
    step = _new_step(name, workspace)
    row = envelope(name, attrs=attributes, text=text, phase="started", **_step_fields(step))
    exporter.append(row | {"occurred_us": step["started_us"]}, text, raising=True)
    return step | {"event_id": row["event_id"]}


def finish(
    step: Mapping[str, Any] | None,
    name: str,
    attributes: Mapping[str, Any],
    text: str | None = None,
    *,
    failed: bool,
    workspace: str | None = None,
) -> str | None:
    """Record the ended row of a step `begin` started, with exactly `attributes`; failed is its
    phase. A step this Host did not begin (None) is a new one, ended now, of type `name`. The
    ended row's event id; None outside a Host. A row the log refuses raises its refusal
    (`DataError`)."""
    exporter = _open.get("exporter")
    if exporter is None:
        return None
    step = step or _new_step(name, workspace)
    phase = "failed" if failed else "completed"
    fields = _step_fields(step) | {"started_us": step["started_us"]}
    row = envelope(step["name"], attrs=attributes, text=text, phase=phase, **fields)
    exporter.append(row, text, raising=True)
    return str(row["event_id"])


def _new_step(name: str, workspace: str | None) -> dict[str, Any]:
    """A step of type `name` starting now, a child of the current step (a new trace outside one),
    in `workspace` (the Host's by default)."""
    from opentelemetry import trace  # lazy: the SDK, once open

    current = trace.get_current_span().get_span_context()
    return {
        "name": name,
        "trace": f"{current.trace_id:032x}" if current.is_valid else secrets.token_hex(16),
        "span": secrets.token_hex(8),
        "parent_span": f"{current.span_id:016x}" if current.is_valid else None,
        "workspace": workspace or _open["workspace"],
        "node": "host",
        "started_us": wall_time_ns() // 1000,
    }


def _step_fields(step: Mapping[str, Any]) -> dict[str, Any]:
    return {key: step[key] for key in ("trace", "span", "parent_span", "workspace", "node")}


def fact(
    name: str,
    attributes: Mapping[str, Any],
    *,
    subject: tuple[str, str] | None = None,
    text: str | None = None,
    actor: tuple[str, str] | None = None,
    at: datetime | None = None,
    workspace: str | None = None,
) -> str | None:
    """Emit one log record, a fact in the span current here (a new trace outside one), in the
    Host's workspace, with `attributes` as they are (nested values kept); `text` is its body, `at`
    when it happened (now by default). Its event id; None outside a Host. A record the log refuses
    raises its refusal, so the writer never counts it kept."""
    provider = _open.get("logger")
    if provider is None:
        return None
    own = {telemetry.ALPHALATTICE_WORKSPACE_ID: workspace or _open["workspace"]}
    if subject is not None:
        own |= {
            telemetry.ALPHALATTICE_SUBJECT_KIND: subject[0],
            telemetry.ALPHALATTICE_SUBJECT_ID: subject[1],
        }
    if actor is not None:
        own |= {
            telemetry.ALPHALATTICE_ACTOR_KIND: actor[0],
            telemetry.ALPHALATTICE_ACTOR_ID: actor[1],
        }
    provider.get_logger("host").emit(
        event_name=name,
        body=text,
        attributes={**attributes, **own},
        timestamp=None if at is None else (at - _EPOCH) // timedelta(microseconds=1) * 1000,
    )
    if (refused := _open["facts"].refusal()) is not None:
        raise refused
    kept: str | None = _open["facts"].kept()
    return kept


def _attributes(values: Mapping[str, Any], prefix: str = "") -> dict[str, Any]:
    """OpenTelemetry attributes of `values`: a nested map flattened to dotted keys, None dropped,
    a list kept when it holds only strings, numbers or booleans."""
    out: dict[str, Any] = {}
    for key, value in values.items():
        name = f"{prefix}{key}"
        if isinstance(value, Mapping):
            out |= _attributes(value, f"{name}.")
        elif isinstance(value, list | tuple):
            if all(isinstance(item, str | int | float | bool) for item in value):
                out[name] = list(value)
        elif value is not None:
            out[name] = value
    return out


def goal_trace(
    goal_id: str,
    sessions: Iterable[str] = (),
    native: Iterable[Mapping[str, Any]] = (),
    *,
    workspace: str | None = None,
) -> dict[str, Any] | None:
    """A goal's waterfall and time breakdown, read from the log: each CLI call `workspace` (else
    the Host's) recorded naming the goal, or made by one of `sessions` (those that worked for it)
    naming none while the goal was the one it worked for, each whole (`breakdown.whole_calls`);
    and the steps under each call, its agents' gaps split by their conversations' `native` records
    where there are any (`breakdown.goal_trace`). A session working in another workspace on the
    same log adds nothing. None outside a Host."""
    log = _open.get("log")
    if log is None:
        return None
    where = workspace or _open["workspace"]
    asked_from = sorted(set(sessions)) or [""]  # a session id is never empty
    columns = (
        "seq, type, phase, span_id, trace_id, parent_span_id, actor_id, occurred_us, started_us,"
        " attrs"
    )
    calls = [
        dict(row)
        for row in log.read(
            f"SELECT {columns} FROM event WHERE type = '{telemetry.SPAN_CLI_CALL}'"
            f" AND workspace_id = ? AND (json_extract(attrs, '$.\"{telemetry.GOAL_ID}\"') = ?"
            f" OR json_extract(attrs, '$.\"{telemetry.GEN_AI_CONVERSATION_ID}\"') IN"
            f" ({', '.join('?' * len(asked_from))})) ORDER BY seq",
            (where, goal_id, *asked_from),
        )
    ]
    traces = sorted({row["trace_id"] for row in calls})
    rows: list[dict[str, Any]] = []
    for at in range(0, len(traces), 500):
        chunk = traces[at : at + 500]
        marks = ", ".join("?" * len(chunk))
        rows += map(
            dict,
            log.read(
                f"SELECT {columns} FROM event WHERE workspace_id = ?"
                f" AND trace_id IN ({marks}) AND phase IS NOT NULL ORDER BY seq",
                (where, *chunk),
            ),
        )
    steps = [row for row in rows if row["type"] != telemetry.SPAN_CLI_CALL]
    named = sorted(
        {goal_id, *(json.loads(row["attrs"]).get(telemetry.GOAL_ID) or "" for row in calls)}
    )
    goals = log.read(
        "SELECT goal_id, set_seq, closed_seq FROM goal"
        " WHERE goal_id IN (SELECT value FROM json_each(?)) ORDER BY set_seq",
        (json.dumps(named),),
    )
    calls = whole_calls(goal_id, calls, rows, goals)
    return traced_goal(calls, steps, native=native)


def traced(rows: Iterable[Mapping[str, Any]] | None) -> None:
    """Append the spans a worker handed back, through the Host's span exporter: one the log
    refuses is counted, never raised into the step. Nothing while deferred."""
    exporter = _open.get("exporter")
    if exporter is not None and rows:
        exporter.write(rows, remote=_open.get("remote"))


def trace_carrier() -> dict[str, str]:
    """The W3C headers of the step this thread serves, for a worker call to join its trace;
    none outside a Host, while deferred, or outside a step."""
    if "tracer" not in _open:
        return {}
    from opentelemetry import trace  # lazy: the SDK, once open

    from alphalattice.foundation.data_layer.spans import carrier  # lazy: the SDK, once open

    return carrier() if trace.get_current_span().get_span_context().is_valid else {}


@contextmanager
def _retrieval_span(query: str) -> Iterator[None]:
    """One store retrieval's span; the query text rides on it only where content is admitted."""
    attributes = {telemetry.GEN_AI_OPERATION_NAME: telemetry.GEN_AI_OPERATION_RETRIEVAL}
    if _capture_message_content():
        attributes[telemetry.GEN_AI_RETRIEVAL_QUERY_TEXT] = query
    with step(telemetry.SPAN_GEN_AI_RETRIEVAL, {}, **attributes):
        yield


knowledge.RETRIEVAL_SPAN = _retrieval_span  # the store's searches run in the Host's span
