"""The one order the Host's shared locks are taken in, and the recorder that holds the tests to it.

Two threads that take two locks in opposite orders can each wait for the other for good, and a
test meets that only when the two moments coincide. So the tests record the order instead, as
Linux's lockdep and Rust's tracing-mutex do: which lock a thread waited for while it held which.
The orders form one graph over a whole run; a wait that closes a circle in it is refused by the
places of every step, though no thread hung. `ORDER` stands in that graph from the start, so one
wait against it is enough. `BEFORE` and `AFTER` give every other lock its side of it, by the reason;
a lock none of them names is refused (`unlisted`).

A lock is named by the statement that makes it (module, class and attribute), so its name holds
while lines move, and every object made there, one a workspace or one a key, shares it.
"""

from __future__ import annotations

import ast
import sys
import threading
from collections import Counter
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import astuple, dataclass, fields, is_dataclass
from importlib.machinery import SourceFileLoader
from itertools import pairwise
from pathlib import Path
from types import CodeType, FrameType
from typing import Any

import annotationlib

PRODUCT = Path(__file__).resolve().parents[2] / "alphalattice"

ORDER: tuple[str, ...] = (
    "control.product_host.composition.roads.Roads._road_locks",
    "control.product_host.composition.roads.Roads._lock",
    "control.product_host.composition.workspace_activity.WorkspaceActivity._road_wake_lock",
    "foundation.data_layer.history_runtime._once",
    "foundation.data_layer.governance.COPYING",
    "foundation.data_layer.operation_folder.ONE_WRITER",
    "foundation.data_layer.arrays._writing",
    "foundation.data_layer.store.StorePort._writer",
    "foundation.data_layer.log.HostLog._guard",
    "interface.local_application.dispatcher.LocalBackgroundDispatcher._lock",
)
"""The Host's shared locks, outermost first: a thread that holds one waits only for a later one."""
BEFORE: dict[str, tuple[str, ...]] = {
    "one start, stop, copy or backup of a data root at a time, which opens and closes the rest": (
        "control.product_host.composition.portfolio_operations_core._PortfolioOperationsCore"
        "._backup_lock",
        "foundation.data_layer.history_runtime._lifecycle",
        "foundation.data_layer.history_runtime._opening",
        "interface.local_application.mcp_stdio._server.opening",
    ),
    "one change of a Goal, a review, a trial or a schedule at a time, which reads and records it": (
        "control.product_host.composition.answer_turns.bounded_answer_turn.turn",
        "control.product_host.composition.answer_turns.bundle_turn.turn",
        "control.product_host.composition.evidence_review_application.EvidenceReviewApplication"
        "._answer_turn.turn",
        "control.product_host.composition.evidence_review_application.EvidenceReviewApplication"
        "._source_turn",
        "control.product_host.composition.feature_trials.FeatureTrials._lock",
        "control.product_host.composition.local_web_session.LocalPortfolioWebSession._admitting",
        "control.product_host.composition.research_experiments.ResearchExperimentApplication"
        "._curation_lock",
        "control.product_host.composition.research_update_automation.ResearchUpdateAutomation"
        "._authority",
        "control.product_host.composition.research_update_automation.ResearchUpdateAutomation"
        "._lock",
        "control.product_host.composition.strategy_watch._ONE_PROMISE",
        "control.product_host.composition.task_supervision.TaskSupervisor._lock",
        "control.product_host.composition.verification_sweep.StudyVerificationSweep.admission",
        "control.product_host.verdicts.strategy_set._ASKING",
        "control.workspace_runtime.mutation_gate.WorkspaceMutationGate._lock",
        "evidence.alternative_evidence.sources.campaign.SecCampaignLedger._turn",
        "interface.local_application.web.LocalWebApplication._offers",
        "kernel.door.decisions.Decisions.answering",
    ),
    "one call of an installed plugin at a time, whose caller records the answer under it": (
        "control.product_host.plugins.recorded_source.RecordedSourceAdmission._lock",
        "control.product_host.plugins.registry._Activation.lock",
        "control.task_control.child.KeptWorker._lock",
    ),
    "one fetch of the prices of asked companies at a time, which reads, writes and records them": (
        "foundation.market_data_ops.runtime.asked_names.AskedNames.fetch.turn",
    ),
    "one idle observer at a time, whose work reads and records": (
        "interface.local_application.dispatcher.LocalBackgroundDispatcher._idle",
    ),
    "a count of what runs, which reads each Task's state from the log": (
        "evidence.alternative_evidence.runtime.execution.RunningPreparations._lock",
    ),
    "one proof of a published source at a time, whose verifier opens and closes what it reads": (
        "control.workspace_runtime.content_store._SourceObservations.proving",
    ),
    "a Task's open resource, whose owner's own close runs under it": (
        "kernel.resources.TaskResource._lock",
    ),
    "an owner built once, at its first use, by a factory that may read the log": (
        "control.product_host.composition.local_web_session.HostPortfolioFreeze._finalization_lock",
        "control.product_host.composition.portfolio_operations_core._PortfolioOperationsCore"
        "._trial_lock",
    ),
    "one reader or writer of what is derived from the log, which it reads under it": (
        "control.product_host.composition.company_days._ANSWERING",
        "control.product_host.composition.company_days._READING",
        "control.product_host.composition.native_usage_reader.NativeUsageReader._reading",
        "control.product_host.composition.strategy_day_operations._ONE_EXPORT",
        "control.product_host.strategies.kept_tables._making",
        "evidence.alternative_evidence.storage.filing_notices._BINDING",
        "evidence.alternative_evidence.storage.world._ADMITTING",
        "foundation.data_layer.asking.StatementReader._turn",  # its `waits` publishes first
        "foundation.data_layer.knowledge.NumpyVectorIndex._guard",
        "foundation.data_layer.log.HostLog._lexical_guard",
        "foundation.data_layer.log.HostLog.knowledge_cache_lock",
        "foundation.data_layer.recall._guard",
        "foundation.data_layer.risk_history._writing",
        "foundation.data_layer.taken._ONE_TAKE",  # held over the reader's turn
    ),
}
"""The locks outside the order a thread may hold when it takes the data layer's, by the reason:
none is waited for by a thread that holds `_once` or a later one."""
AFTER: dict[str, tuple[str, ...]] = {
    "a Host's owner built once, at its first use, whose making reads and records nothing": (
        "control.product_host.composition.portfolio_operations_core._PortfolioOperationsCore"
        "._owner_lock",
        "control.product_host.composition.tool_calls._FIRST",
    ),
    "a memo or cache of what its holder already read or proved": (
        # a calendar is built from the library and this release's own files: a publish holds the
        # store's writer as it asks, and what holds this waits for the calendars' memo alone
        "capabilities.data.calendar._BUILDING",
        "capabilities.domain_contracts.bounded_memo.BoundedMemo._lock",
        "capabilities.domain_contracts.bounded_memo._CANONICAL_PROOF_LOCK",
        "capabilities.domain_contracts.source_identity._LISTING",
        "capabilities.domain_contracts.source_identity._ROLE_READ",
        "capabilities.domain_contracts.source_identity._RoleSources._observations",
        "capabilities.domain_contracts.source_identity._TREE_LOCK",
        "capabilities.knowledge.model_store._PACK_CHECK",
        "control.product_host.composition.evidence_review_application"
        ".EvidenceReviewApplication._sealed_export_lock",
        "control.product_host.composition.reference_prefixes.ReferenceLedger._lock",
        "control.product_host.composition.research_experiments.ResearchExperimentApplication"
        "._installed_lock",
        "control.product_host.composition.research_experiments.ResearchExperimentApplication"
        "._ledger_lock",
        "control.product_host.composition.resource_estimates.ResourceGate._lock",
        "control.product_host.composition.resource_estimates._GATES_LOCK",
        "control.product_host.storage.inventory._StageMeasure.lock",
        "control.product_host.storage.plan_previews.PreviewRegistry._lock",
        "control.workspace_runtime.content_store._ProvedValues.lock",
        "control.workspace_runtime.content_store._VERIFIED_ARRAY_CACHE_LOCK",
        "control.workspace_runtime.content_store._VERIFIED_MODEL_CACHE_LOCK",
        "control.workspace_runtime.content_store._VERIFIED_PROOF_CACHE_LOCK",
        "control.workspace_runtime.verified_facts._LOCK",
        "control.workspace_runtime.verified_facts._TrustJournal._writer",
        "control.workspace_runtime.verified_readbacks.VerifiedReadbacks._lock",
        "foundation.data_layer.arrays.DecodedArrayBodies._locks",
        "foundation.data_layer.result_receipts.ResultReceiptFrontier.lock",
        "foundation.market_data_ops.storage.market_snapshots._READ_LOCK",
        "interface.local_application.company_names.CompanyNames._lock",
        "interface.local_application.search_docs._BUILDING",
        "investment.alpha_research.experiments.development_chunk_identity._VERIFIED_CHUNK_LOCK",
        "investment.alpha_research.scores.heterogeneous_replay"
        ".AdmittedHeterogeneousCurrentClosure._array_lock",
        "kernel.identity.file_facts.FileDigestTrust.verified.gate",
        "kernel.identity.file_facts._KEYED_FILE_LOCK",
    ),
    "a database, connection or file whose holder makes one read or write on it": (
        "control.observation_runtime.telemetry.progress.WorkspaceProgressPublisher._lock",
        "control.product_host.composition.feature_trials.FeatureTrials._io_lock",
        "control.workspace_runtime.database._Instance.catalog_lock",
        "control.workspace_runtime.database._STATE",
        "control.workspace_runtime.lock._LOCK_INITIALIZATION_GUARD",
        "control.task_control.source_child.HostLine._lock",
        "control.workspace_runtime.reader_threads._LOCK",
        "foundation.data_layer.arrays._placing",
        "foundation.data_layer.encoders.Reranker._lock",
        "foundation.data_layer.encoders.StaticEncoder._lock",
        "foundation.data_layer.history_runtime._catalog_lock",
        "foundation.data_layer.log._committed_guard",
        "foundation.data_layer.passages.Passages._lock",
        "foundation.data_layer.reading.CatalogReader._lending",
        "foundation.data_layer.reading.CatalogReader._lock",
        "foundation.data_layer.reading.LogReader._turn",
        "kernel.storage.port._LOCK",
        "kernel.storage.transactions._LOCK",
    ),
    "a pool, worker, process or its memory, on which no owner's work runs": (
        "capabilities.alpha_modeling.runtime.lightgbm_threads._PROVING",
        "capabilities.domain_contracts.spawn._own_process_pool.admission",
        "control.product_host.composition.application_session._TASK_READER_POLICY",
        "control.product_host.composition.plugin_operations._staging_lock",
        "control.product_host.composition.work_notes.WorkNotes._starting",
        "control.product_host.composition.behind_task.Behind._starting",
        "control.task_control.child._ExclusiveStop._lock",
        "control.task_control.child._WORKER_LOCK",
        "control.task_control.plugin_staging.PluginStaging._lock",
        "control.task_control.scratch._SCOPE_LOCK",
        "kernel.execution.linux_pool.GuardedWorker._lock",
        "kernel.execution.pool.ExecutionPool._condition",
        "kernel.execution.pool.ExecutionPool._loky_lock",
        "kernel.execution.pool.ExecutionPool._thread_lock",
        "kernel.execution.pool._POOL_LOCK",
        "kernel.execution.pool._PROCESS_LOCK",
        "kernel.execution.pool._ThreadWork._lock",
        "kernel.execution.spawn.ChildJob._lock",
        "kernel.execution.spawn.InteractiveSession._lock",
        "kernel.execution.spawn.TreeMemory._reserve_lock",
        "kernel.execution.spawn._PosixMemoryWatch._closing",
        "kernel.execution.spawn._PosixMemoryWatch._lock",
        "kernel.execution.spawn.run.group_lock",
        "kernel.resources.ResourceLeases._lock",
        "kernel.resources._TaskResources.lock",
        "kernel.resources.cpu_budget._BUDGET_LOCK",
        "kernel.resources.numerical._LIMITS_LOCK",
        "kernel.resources.numerical._THREAD_POOLS_LOCK",
    ),
    "a clock, timer, signal, span or meter": (
        "capabilities.domain_contracts.source_identity._PHASE_LOCK",
        "capabilities.domain_contracts.spans.SpanLedger._lock",
        "capabilities.domain_contracts.spans._OPEN_LOCK",
        "capabilities.domain_contracts.work_census.Census._lock",
        "control.observation_runtime.telemetry.process_metrics.BusySampler._lock",
        "control.observation_runtime.telemetry.process_metrics._after_fork._metric_lock",
        "control.observation_runtime.telemetry.process_metrics._metric_lock",
        "control.product_host.maintenance.signals.MaintenanceWakeController._lock",
        "evidence.alternative_evidence.runtime.execution._LOG_LOCK",
        "kernel.clock.IncreasingClock._lock",
        "kernel.clock._held",
        "kernel.execution.cancel._Cancellation._condition",
        "kernel.execution.cancel._RUNNING_LOCK",
        "kernel.execution.events.Events._condition",
        "kernel.execution.timers.Timers._condition",
        "kernel.telemetry.meter._KINDS_LOCK",
    ),
    "one connection tried at a time, whose holder waits for the net and for the two below": (
        "kernel.egress.yahoo.yahoo_session.probing",  # its pace, and the session's own fields
    ),
    "a few fields in memory, set or read together": (
        "control.product_host.composition.evidence_review_application"
        ".EvidenceReviewApplication._answer_turns_lock",
        "control.product_host.composition.session_wakes.SessionsAtWork._lock",
        "control.product_host.composition.workspace_activity.WorkspaceActivity._lock",
        "control.product_host.composition.workspace_activity.WorkspaceActivity._wake_lock",
        "control.product_host.plugins.registry.PluginRegistry._source_lock",
        "control.product_host.serving._serve.shutdown_lock",
        "control.workspace_runtime.mutation_gate.WorkspaceMutationGate._observation",
        "evidence.alternative_evidence.runtime.execution.TaskCpuLeases._turn",
        "evidence.alternative_evidence.runtime.progress.PreparationProgress._lock",
        "evidence.alternative_evidence.runtime.service.EvidenceWriter._turn",
        "foundation.data_layer.asking.StatementReader._state",
        "foundation.data_layer.history_runtime._lock",
        "foundation.data_layer.work_words.Untold._lock",
        "foundation.market_data_ops.runtime.universe_onboarding.CurrentUniverseOnboarding"
        "._stream_hydrations.refill_gate",
        "foundation.market_data_ops.sources.providers.YFinanceMarketDataProvider"
        "._initialization_lock",
        "interface.local_application.client._PrintAllowance._lock",
        "interface.local_application.mcp_stdio._Resources.lock",
        "interface.local_application.script_run._Kept._lock",
        "interface.local_application.shown_pages.ShownPages._changed",
        "interface.local_application.web._Server._handler_lock",
        "kernel.config.port._startup_lock",
        "kernel.door.port._Family.lock",
        "kernel.egress.pace.Pace._lock",
        "kernel.egress.yahoo.yahoo_session.state",
    ),
}
"""The locks outside the order a thread takes last, by the reason: none is held by a thread that
waits for one of the order."""
NESTED: dict[str, str] = {
    "capabilities.domain_contracts.bounded_memo.BoundedMemo._lock": "a stage's digests are a memo "
    "whose close clears the memos inside it; none of those knows the one around it",
    "control.product_host.composition.evidence_review_application.EvidenceReviewApplication"
    "._answer_turn.turn": "a bundle's answer holds the bundle's turn while its analysis is filed "
    "under the analysis's own; a turn of an analysis takes no bundle's",
}
"""Locks of one name a thread may hold two of, and why no other thread takes the two reversed."""

_MAKERS = frozenset({"Lock", "RLock", "Condition"})
_BLOCKS = (ast.With, ast.If, ast.For, ast.While, ast.Try, ast.Match)
_real_lock, _real_rlock = threading.Lock, threading.RLock
_FILE = type(PRODUCT)
"""This machine's own kind of path: a case may give `os.name` another platform's."""
_MADE: dict[Path, tuple[tuple[int, int, str], ...]] = {}


def _makes_lock(node: ast.AST | None) -> bool:
    return getattr(node, "attr", getattr(node, "id", None)) in _MAKERS


def _made(statement: ast.AST) -> bool:
    return any(
        (_makes_lock(call.func) and not call.args)  # a Condition on a lock it is given makes none
        or any(k.arg == "default_factory" and _makes_lock(k.value) for k in call.keywords)
        for call in ast.walk(statement)
        if isinstance(call, ast.Call)
    )


def _statements(node: ast.AST, scope: tuple[str, ...]) -> Iterator[tuple[int, int, str]]:
    """The first line, last line and lock's name of each statement under `node` that makes one."""
    for child in ast.iter_child_nodes(node):
        if isinstance(child, ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
            yield from _statements(child, (*scope, child.name))
        elif isinstance(child, ast.stmt) and not isinstance(child, _BLOCKS) and _made(child):
            yield child.lineno, child.end_lineno or child.lineno, _target(child, scope)
        else:
            yield from _statements(child, scope)


def _target(statement: ast.stmt, scope: tuple[str, ...]) -> str:
    """The name a statement gives the lock it makes, in its scope."""
    targets = getattr(statement, "targets", None) or [getattr(statement, "target", None)]
    named = targets[0]
    if isinstance(named, ast.Tuple):  # a, self._lock = value, Lock()
        values = getattr(getattr(statement, "value", None), "elts", ())
        named = next(n for n, value in zip(named.elts, values, strict=True) if _made(value))
    if not isinstance(named, ast.Attribute | ast.Name):  # locks.setdefault(key, Lock())
        named = next(
            call.func.value
            for call in ast.walk(statement)
            if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)
        )
    if isinstance(named, ast.Attribute):  # self._lock belongs to the class, not its method
        return ".".join((*scope[:-1], named.attr))
    return ".".join((*scope, getattr(named, "id", "?")))


def locks_made(path: Path) -> tuple[tuple[int, int, str], ...]:
    """The first line, last line and name of each lock a product file makes."""
    # As its import reads it, which a unit test's file rule admits: the first lock is named there.
    source = SourceFileLoader(path.stem, str(path)).get_data(str(path))
    if b"Lock" not in source and b"Condition" not in source:
        return ()
    module = ".".join(path.relative_to(PRODUCT).with_suffix("").parts).removesuffix(".__init__")
    tree = ast.parse(source)
    renamed = {  # from threading import Lock as Mutex
        name.asname: name.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module == "threading"
        for name in node.names
        if name.asname
    }
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            node.id = renamed.get(node.id, node.id)
    return tuple((first, last, f"{module}.{name}") for first, last, name in _statements(tree, ()))


def unlisted(made: Iterable[str]) -> list[str]:
    """Each lock of the product with no one place in the order's lists, and each place with no
    lock."""
    outside = (lock for lists in (BEFORE, AFTER) for locks in lists.values() for lock in locks)
    places = Counter([*ORDER, *outside])
    locks = set(made)
    return [
        *(f"lock_order.unlisted: {lock}" for lock in sorted(locks - places.keys())),
        *(f"lock_order.no_such_lock: {lock}" for lock in sorted(places.keys() - locks)),
        *(f"lock_order.listed_twice: {lock}" for lock, count in places.items() if count > 1),
    ]


def _name(frame: FrameType | None) -> str | None:
    """The product's name for the lock a call makes; None when no product code makes it."""
    if frame is not None and frame.f_code is threading.Condition.__init__.__code__:
        frame = frame.f_back  # a Condition makes its own lock
    if frame is None:
        return None
    code = frame.f_code
    if code.co_filename.startswith("<") and code.co_name == "__init__":
        made = frame.f_locals.get("self")
        return _field(made) if is_dataclass(made) else None
    path = _FILE(code.co_filename)
    if not path.is_relative_to(PRODUCT):
        return None
    if path not in _MADE:
        _MADE[path] = locks_made(path)
    if not _MADE[path]:
        return None  # a compiled library's own, which has no frame: numpy's generator, say
    for first, last, name in _MADE[path]:
        if first <= frame.f_lineno <= last:
            return name
    raise LookupError(f"lock_order.unnamed_lock: {path}:{frame.f_lineno}")


def _field(made: Any) -> str | None:
    """The lock a dataclass's own `__init__` makes now: its first lock field not yet set."""
    makers = (threading.Lock, threading.RLock, threading.Condition)
    unset = (f.name for f in fields(made) if not hasattr(made, f.name))
    kinds = {f.name: f.default_factory for f in fields(made)}
    name = next(field for field in unset if kinds[field] in makers)
    owner = next(
        kind
        for kind in reversed(type(made).__mro__)
        if name in annotationlib.get_annotations(kind, format=annotationlib.Format.STRING)
    )
    module = owner.__module__.removeprefix("alphalattice.")
    return None if module == owner.__module__ else f"{module}.{owner.__qualname__}.{name}"


@dataclass(frozen=True)
class Wait:
    """One order two locks were taken in, where it was first seen."""

    held: str
    wanted: str
    held_at: str
    wanted_at: str
    test: str

    def __str__(self) -> str:
        return (
            f"holds {self.held} (taken in {self.held_at})\n"
            f"    and waits for {self.wanted} (in {self.wanted_at}); {self.test}"
        )


class Orders:
    """The orders a run took its locks in, and the circles they close with `ORDER`."""

    def __init__(self) -> None:
        first, last = "foundation.data_layer.history_runtime._once", ORDER[-1]
        stated = [
            *pairwise(ORDER),
            *((lock, first) for locks in BEFORE.values() for lock in locks),
            *((last, lock) for locks in AFTER.values() for lock in locks),
        ]
        self.seen = {pair: Wait(*pair, "ORDER", "ORDER", "the stated order") for pair in stated}
        self.refused: list[str] = []
        self.test = "before the first test"

    def add(self, wait: Wait) -> None:
        """Keep an order once; refuse it when the locks were also taken the other way round."""
        pair = wait.held, wait.wanted
        if pair in self.seen:
            return
        back = self._way(wait.wanted, wait.held)
        self.seen[pair] = wait
        if back is not None and not (wait.held == wait.wanted and wait.held in NESTED):
            steps = "\n  ".join(map(str, (wait, *back)))
            self.refused.append(f"lock_order.taken_both_ways:\n  {steps}")

    def _way(self, start: str, end: str) -> list[Wait] | None:
        """The shortest chain of kept orders from one lock to another."""
        ways: dict[str, list[Wait]] = {start: []}
        queue = [start]
        for lock in queue:
            if lock == end:
                return ways[lock]
            for (held, wanted), wait in list(self.seen.items()):
                if held == lock and wanted not in ways:
                    ways[wanted] = [*ways[lock], wait]
                    queue.append(wanted)
        return None

    def rows(self) -> list[list[str]]:
        """The orders seen, in plain values another process can take."""
        return [list(astuple(wait)) for wait in list(self.seen.values()) if wait.held_at != "ORDER"]

    def take_refused(self) -> list[str]:
        """The circles closed since the last call."""
        refused, self.refused = self.refused, []
        return refused


ORDERS = Orders()
"""The orders of this process's whole run."""


@contextmanager
def recorded_apart() -> Iterator[Orders]:
    """Record apart what a test stages on its own thread in an order the product never takes; the
    run's orders never see it, and keep what every other thread does."""
    around, _HELD.apart = _HELD.apart, Orders()
    try:
        yield _HELD.apart
    finally:
        _HELD.apart = around


def joined(runs: Iterable[Iterable[list[str]]]) -> list[str]:
    """The circles the whole run's orders close, its processes' together: also one no test failed
    for, closed after the last test or by two threads at one moment."""
    whole = Orders()
    for rows in runs:
        for row in rows:
            whole.add(Wait(*row))
    return whole.refused


class _Held(threading.local):
    def __init__(self) -> None:
        self.locks: list[tuple[NamedLock, CodeType, int]] = []
        self.apart: Orders | None = None


_HELD = _Held()


def _place(code: CodeType, line: int) -> str:
    path = _FILE(code.co_filename)
    file = path.relative_to(PRODUCT).as_posix() if path.is_relative_to(PRODUCT) else path.name
    return f"{file}:{line} {code.co_qualname}"


class NamedLock:
    """A product lock that says what its thread held when it had to wait for it."""

    __slots__ = ("__weakref__", "name", "on", "real")

    def __init__(self, name: str) -> None:
        self.real, self.name = self._make(), name
        self.on: list[Any] = []
        """The holding thread's own list: a Lock may be released by another thread."""

    def _make(self) -> Any:
        return _real_lock()

    def _wait(self, frame: FrameType) -> None:
        orders, held = _HELD.apart or ORDERS, _HELD.locks
        if any(lock is self for lock, _, _ in held):
            return
        for lock, code, line in held:
            if (lock.name, self.name) not in orders.seen:
                wanted_at = _place(frame.f_code, frame.f_lineno)
                orders.add(Wait(lock.name, self.name, _place(code, line), wanted_at, orders.test))

    def _take(self, blocking: bool, timeout: float, frame: FrameType) -> bool:
        held = _HELD.locks
        if frame.f_code.co_filename == threading.__file__ and frame.f_back is not None:
            frame = frame.f_back  # a Condition takes its lock for its own caller
        if held and blocking:
            self._wait(frame)
        if not self.real.acquire(blocking, timeout):
            return False
        held.append((self, frame.f_code, frame.f_lineno))
        self.on = held
        return True

    def acquire(self, blocking: bool = True, timeout: float = -1) -> bool:
        return self._take(blocking, timeout, sys._getframe(1))

    def __enter__(self) -> bool:
        return self._take(True, -1, sys._getframe(1))

    def release(self) -> None:
        held = self.on
        at = next((i for i in range(len(held) - 1, -1, -1) if held[i][0] is self), None)
        if at is not None:
            del held[at]
        self.real.release()

    def __exit__(self, *_: object) -> None:
        self.release()

    def locked(self) -> bool:
        return bool(self.real.locked())


class NamedRLock(NamedLock):
    """The re-entrant kind, with what a Condition asks of its lock around a wait."""

    __slots__ = ()

    def _make(self) -> Any:
        return _real_rlock()

    def _is_owned(self) -> bool:
        return bool(self.real._is_owned())

    def _release_save(self) -> tuple[Any, list[Any]]:
        held = _HELD.locks
        mine = [entry for entry in held if entry[0] is self]
        held[:] = [entry for entry in held if entry[0] is not self]
        return self.real._release_save(), mine

    def _acquire_restore(self, state: tuple[Any, list[Any]]) -> None:
        self._wait(sys._getframe(2))
        self.real._acquire_restore(state[0])
        self.on = _HELD.locks  # another thread held it since
        self.on.extend(state[1])


def _lock() -> Any:
    name = _name(sys._getframe(1))
    return _real_lock() if name is None else NamedLock(name)


def _rlock() -> Any:
    name = _name(sys._getframe(1))
    return _real_rlock() if name is None else NamedRLock(name)


def _made_already() -> bool:
    """Whether a loaded product module has made its locks, which then have no name."""
    loaded = [module for name, module in sys.modules.items() if name.startswith("alphalattice.")]
    files = (Path(file) for module in loaded if (file := getattr(module, "__file__", None)))
    return any(not path.is_relative_to(PRODUCT) or locks_made(path) for path in files)


def install() -> None:
    """Name every lock the product makes from now on in this process. A worker the product itself
    started has made its locks before it loads a test module, and records nothing."""
    if not _made_already():
        threading.__dict__.update(Lock=_lock, RLock=_rlock)


def installed() -> bool:
    """Whether this process names the product's locks."""
    return threading.Lock is _lock
