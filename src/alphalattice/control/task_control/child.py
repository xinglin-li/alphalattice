"""A Task's numerical work in the Host's worker processes (W10; LAWS OW2).

The Host keeps the Task: its registry, its receipts and every database write, so it stays
DuckDB's one writer, and its light reads no longer wait for the GIL behind a fit's Python work
(measured: a Host's STATUS p95 went from 174 ms idle to 2.2 s during an Alpha fit, its request
threads queued on the registry's lock whose holds the fit's row hashing stretched). One worker
process, started when the Host first needs it and kept, runs one call at a time, named by its
module and function, on arguments the parent hands it (frozen records, specs and paths): it
writes only the files its owner writes and answers with its result or with its failure's kind,
type and text. Kept warm, it pays its imports once and keeps what it verified. The parent
relays a Task's cancellation through a flag file the call reads; a worker whose parent is gone
stops.

Work of many independent units -- a first Feature build's listings -- spreads over up to N of
these kept workers (`ChildCalls`): worker 0 is the one a Task's call uses, and the others are
started beside it the first time they are needed and kept the same way. Each still runs one call
at a time; each such call holds the numerical libraries to one thread, so the workers do not
oversubscribe the processors; and the answers come back in the order the calls were made, so the
work's result does not depend on how many workers ran it.
"""

from __future__ import annotations

import importlib
import logging
import multiprocessing
import os
import pickle
import sys
import tempfile
import threading
import time
import weakref
from collections import deque
from collections.abc import Callable, Iterable, Iterator, Mapping
from concurrent import futures
from concurrent.futures import Future, ProcessPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from concurrent.futures.process import BrokenProcessPool
from contextlib import ExitStack, contextmanager, suppress
from contextvars import ContextVar
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any

from alphalattice.capabilities.domain_contracts import spawn
from alphalattice.capabilities.domain_contracts import telemetry_names as telemetry
from alphalattice.capabilities.domain_contracts.bounded_memo import (
    ScopedStageDigests,
    StageDigests,
    stage_digests,
)
from alphalattice.capabilities.domain_contracts.environment import (
    held_offline,
    numerical_thread_limit,
)
from alphalattice.capabilities.domain_contracts.host_stop import (
    HostStopping,
    checkpoint,
    stop_requested,
)
from alphalattice.capabilities.domain_contracts.project_layout import installation
from alphalattice.capabilities.domain_contracts.source_identity import (
    open_source_phase,
    open_source_role_acquisition,
    source_role_acquisition,
)
from alphalattice.capabilities.domain_contracts.spans import (
    SpanLedger,
    absorb,
    collect,
    cpu_seconds_of,
    span,
)
from alphalattice.kernel import storage
from alphalattice.kernel.config import Change, declare
from alphalattice.kernel.config import current as process_config
from alphalattice.kernel.execution import (
    CANCELLED,
    Bell,
    ExecutionStopped,
    carry_cancellation,
    child_process,
    interrupt_on_execution_stop,
    process_execution,
    stop_deadline,
    stop_reason,
    worker_cancellation,
)
from alphalattice.kernel.resources import (
    ResourceLease,
    bound_native_threads,
    cpu_width,
    current_resource_lease,
    native_thread_ceiling,
    task_has_parallel_policy,
    task_parallel_width,
    task_resource_lifetime,
    task_resource_owner,
    use_resource_lease,
    worker_resource_lease,
    worker_width,
)

from .scratch import retain_task_scratch_until, task_scratch_directory

if TYPE_CHECKING:  # the SDK is imported by a traced call alone
    from opentelemetry.sdk.trace import TracerProvider

    from alphalattice.foundation.data_layer.spans import RowsExporter

_LOG = logging.getLogger(__name__)
_TRACER: tuple[TracerProvider, RowsExporter] | None = None
"""This worker process's tracer provider and the exporter keeping its spans' rows."""
POLL_SECONDS = 0.5
"""How often the waiting parent reads the call's answer and the Task's cancellation."""

CALL_CLOSE_SECONDS = spawn.REAP_TIMEOUT
"""Local call-set close allowance when no execution stop deadline has been accepted."""

RETIRING_WAIT_SECONDS = 60.0
"""How long a worker's start waits for retiring spares, and a Task for its own workers, to exit
before it refuses by name."""
RETIRING_RETRY_SECONDS = 1.0
"""How long after a failed stop of a retiring worker its waiter begins another."""
SETTLE_SECONDS = 1.0
"""The least a Task waits for the workers it has just signalled, when its stop's deadline had
passed before the wait began, so it does not leave them ending behind it."""

WEDGED_SECONDS = 120.0
"""How long the worker owing a call may use no CPU at all before it is taken as wedged: a process
blocked on a lock, a wait or I/O that never returns, suspended, or never started, is ended and
its call interrupted, where a long numerical call keeps using CPU and is waited for."""

KEPT_WORKER_IDLE_SECONDS = 180.0
"""How long a kept worker waits with no call before it retires; the next call starts it again.
An execution parameter: an idle Host keeps no workers the person would see for its whole life."""

type _WorkerKey = int | KeptWorker
_WORKERS: dict[_WorkerKey, ProcessPoolExecutor] = {}
"""Kept workers by position or named owner. Ordinary calls use 0 and spreads use 1 onward."""


@dataclass
class _Retirement:
    """A retiring worker's exit: one thread stops it at a time, and a stop that failed leaves it
    free for the next waiter, or for a spare the Host's stop, to take over."""

    pids: tuple[int, ...]
    since: float
    stopping: bool = False
    retry_at: float = 0.0
    failure: str = ""
    """Its first failed stop's text, which is logged; empty while none has failed."""


@dataclass
class _TaskWorkers:
    pools: dict[_WorkerKey, ProcessPoolExecutor]
    start: Callable[[], None] | None
    retiring: dict[ProcessPoolExecutor, _Retirement] = field(default_factory=dict)
    """Each of `pools` being stopped, until its shutdown has succeeded (`stop_task_workers`)."""


_TASK_WORKERS: dict[ResourceLease, _TaskWorkers] = {}
"""Kept workers and their pending warm start belong to the Task's exact grant."""
_LOCAL_WORKERS: ContextVar[_TaskWorkers | None] = ContextVar("local_child_workers", default=None)
_WORKER_LOCK = threading.Lock()
_RETIRED = threading.Condition(_WORKER_LOCK)
"""Woken when a retiring worker's stop ends either way, and when a waiter's Task stops."""
_BUSY: dict[ProcessPoolExecutor, int] = {}
"""Each kept worker's calls in flight; one with none retires after `KEPT_WORKER_IDLE_SECONDS`."""
_BELLS: weakref.WeakKeyDictionary[ProcessPoolExecutor, Bell] = weakref.WeakKeyDictionary()
"""Each kept worker's doorbell: the parent rings it once a call's cancel flag is set, and the
worker's call looks at its flag (`worker_cancellation`)."""
_IDLE: dict[ProcessPoolExecutor, threading.Timer] = {}
"""Each idle kept worker's one pending retirement. A new call or the worker's retirement cancels
it: a pending timer holds its executor, whose semaphores and pipes stay open while it waits."""


def _cancel_idle(pool: ProcessPoolExecutor) -> None:
    """Cancel the pool's pending idle retirement, with `_WORKER_LOCK` held."""
    if (timer := _IDLE.pop(pool, None)) is not None:
        timer.cancel()


@dataclass(frozen=True)
class _Spare:
    start: _Start
    timer: threading.Timer


_SPARES: dict[ProcessPoolExecutor, _Spare] = {}
"""The idle healthy kept workers Tasks that finished handed to the Host (`_hand_back`), oldest
first, so a later Task adopts one started as its own start would be before it starts a worker
(`_adopted`).
One no Task adopts retires after `KEPT_WORKER_IDLE_SECONDS`, before any start of a worker beside
it (`_worker`), past the last finished Task's width (`_hand_back`), and at the Host's stop
(`retire_idle_workers`): a spare never runs beside a worker a Task had to start. A retiring one
stays in `_RETIRING` until its shutdown succeeds."""
SPARE_REMAINS = "spawn.tree_not_stopped: a retiring spare remains"
type _Start = tuple[int, tuple[str, ...]]


_RETIRING: dict[ProcessPoolExecutor, _Retirement] = {}
"""Each spare taken out of `_SPARES` to retire, until its shutdown has succeeded (`_stop_retiring`):
a worker's start waits for them before it publishes one, stopping again each whose stop failed
(`_await_retiring`), and the Host's stop joins each."""
_STARTS: weakref.WeakKeyDictionary[ProcessPoolExecutor, _Start] = weakref.WeakKeyDictionary()
"""How each kept worker started: its native thread width and the modules it imported ahead. A
spare serves only a start of the same, so it holds what a worker started anew would hold.
Every worker runs below normal priority (`_worker_started`)."""
_PHASES: weakref.WeakKeyDictionary[ProcessPoolExecutor, str] = weakref.WeakKeyDictionary()
"""The caller phase whose digests each kept worker holds until that phase's release."""


_MEMORY_METER: dict[str, Callable[[], bool]] = {}
"""Process state: the Host's memory meter (`install_memory_check`). While it reads short, a Task's
workers are not kept as spares and a spare is retired, never adopted."""


def _memory_short() -> bool:
    """Whether the Host's memory meter, when one is bound, reads short."""
    short = _MEMORY_METER.get("short")
    return short is not None and short()


def install_memory_check(short: Callable[[], bool]) -> None:
    """Bind the Host's memory meter to the spare kept workers."""
    _MEMORY_METER["short"] = short


_BELL: Bell | None = None
"""In a kept worker, its doorbell."""
_SHARED: dict[str, dict[str, Any]] = {}
"""In a kept worker, by call set, the values that set shipped once, by content key. Sets may
interleave on one worker; each set's close forgets its own."""


@dataclass(frozen=True)
class _Shared:
    """An argument a call set ships to each worker once: its content key, and its value on the
    first call to that worker (`carried`), resolved from the worker's holding after that."""

    key: str
    value: Any = None
    carried: bool = False


class ChildRefused(ValueError):
    """The worker's call refused its inputs (a `ValueError` there): its text, as a refusal here."""

    def __init__(self, message: str, *, type_name: str) -> None:
        """Keep the call's text as this refusal's and its exception's type name."""
        super().__init__(message)
        self.type_name = type_name


class ChildInterrupted(RuntimeError):
    """The worker's call failed otherwise, or the worker ended without answering."""

    def __init__(self, message: str, *, type_name: str, failure_class: str | None) -> None:
        """Keep the call's text, its exception's type name and its declared failure class."""
        super().__init__(message)
        self.type_name = type_name
        if failure_class is not None:
            self.failure_class = failure_class


class ChildStartFailed(ChildInterrupted):
    """The OS refused a worker's creation; no call was handed to that worker."""

    def __init__(self, error: OSError | MemoryError) -> None:
        """Keep a stable stop code and the original exception as the raised cause."""
        super().__init__(
            "task_control.child_start_failed", type_name=type(error).__name__, failure_class=None
        )


class ChildStopDeadline(ChildInterrupted):
    """One or more child calls were still running at the Task's stop deadline."""

    failure_code = "task_control.child_stop_deadline"

    def __init__(self, outstanding: Iterable[_Submitted]) -> None:
        workers = ", ".join(f"worker {item.worker}" for item in outstanding)
        super().__init__(
            f"{self.failure_code}: {workers}",
            type_name=type(self).__name__,
            failure_class=None,
        )


def run_in_child(
    target: str,
    arguments: Mapping[str, Any],
    *,
    cancelled: Callable[[], bool] | None = None,
) -> Any:
    """Run ``module:function`` in the Host's worker process on `arguments`; its answer.

    The function takes the arguments as keywords and ``cancelled``, a callable that reads true
    once the parent has relayed the Task's cancellation. The arguments and the answer cross by
    pickle; calls run one at a time.

    Args:
        target: The function, as ``package.module:name``.
        arguments: Its keyword arguments.
        cancelled: The Task's cancellation, read while the call runs.

    Returns:
        What the function returned.

    Raises:
        ChildRefused: The call raised a `ValueError`.
        ChildStartFailed: The OS refused the worker's creation.
        ChildInterrupted: The call raised anything else, or the worker ended without answering.
    """
    return _single_call(0, target, arguments, cancelled)


class KeptWorker:
    """One capability's reusable worker, with no other capability's calls behind it."""

    def __init__(self) -> None:
        """Reserve a distinct pool position without starting a process."""
        self._lock = threading.RLock()
        self._retiring = False

    def is_alive(self) -> bool:
        """Observe the pool's workers and settle an unexpected exit before replacement."""
        with self._lock:
            with _WORKER_LOCK:
                pool = _WORKERS.get(self)
            if pool is None:
                self._retiring = False
                return False
            if not self._retiring and child_process.pool_workers_alive(pool):
                return True
            _terminate_processes(pool)
            _retire_worker(self, pool, wait_for_exit=True)
            return False

    def call(
        self,
        target: str,
        arguments: Mapping[str, Any],
        *,
        cancelled: Callable[[], bool] | None = None,
    ) -> Any:
        """Run a verified call whose invocation ends when it answers."""
        with self.calling(target, arguments, cancelled=cancelled) as result:
            return result

    @contextmanager
    def calling(
        self,
        target: str,
        arguments: Mapping[str, Any],
        *,
        cancelled: Callable[[], bool] | None = None,
    ) -> Iterator[Any]:
        """Hold this call's exclusive stop and its worker through the caller's publication."""
        with self._lock, ExitStack() as scope:
            _check_cancelled(cancelled)
            self.is_alive()
            yield _single_call(self, target, arguments, cancelled, scope=scope)


def _single_call(
    worker: _WorkerKey,
    target: str,
    arguments: Mapping[str, Any],
    cancelled: Callable[[], bool] | None,
    *,
    scope: ExitStack | None = None,
) -> Any:
    """Run one ordinary or capability call, with a flag private to its invocation."""
    capability = scope is not None
    with ExitStack() as local:
        lifetime = local if scope is None else scope
        temporary = tempfile.TemporaryDirectory(
            prefix="alphalattice-call-", dir=task_scratch_directory(), delete=capability
        )
        lifetime.callback(temporary.cleanup)
        flag = Path(temporary.name) / "cancel"
        with span("wait", "worker"):
            submitted = _submitted(
                worker,
                target,
                arguments,
                flag,
                threads=1 if capability else None,
                preload_models=not capability,
                opens=() if capability else None,
                scope=scope,
            )
            exclusive = (
                _ExclusiveStop(worker, submitted, flag, cancelled)
                if isinstance(worker, KeptWorker)
                else None
            )
            if exclusive is not None:
                lifetime.callback(exclusive.finish)
                lifetime.callback(interrupt_on_execution_stop(carry_cancellation(exclusive.stop)))
            try:
                answer = _waited(submitted, flag, cancelled, exclusive=exclusive)
            except ChildStopDeadline:
                if not capability:
                    local.pop_all()
                    retain_task_scratch_until(submitted.settled)
                    submitted.future.add_done_callback(
                        lambda _done: temporary.cleanup() if submitted.settled() else None
                    )
                raise
    absorb(answer.get("spans"))
    _traced(answer)
    return _answered(answer)


class ChildCalls:
    """Calls of one function over the first `workers` kept workers, answered in the order made.

    A call goes to the first of those workers with no call of these pending, so a caller that
    keeps k calls ahead of the answers it takes keeps k workers busy and starts no more. Each
    call holds the numerical libraries to one thread. Its answer comes back through a file in
    the calls' own folder rather than the worker's pipe: a Windows pipe refuses a write of
    megabytes when the machine runs short of kernel resources (WinError 1450, measured under
    load with a first build's ~10 MB answers), where a file write does not. Use it as a context
    manager (`child_calls`): leaving it withdraws the calls not started, waits for the running
    ones, told to cancel, and removes the folder. `opens` names the workspace files the function
    opens (None, the default: any), and only those are let go while a call runs (`hand_off`).
    """

    def __init__(
        self,
        target: str,
        *,
        workers: int,
        cancelled: Callable[[], bool] | None = None,
        preload_models: bool = True,
        opens: Iterable[Path] | None = None,
    ) -> None:
        """Bind the function, how many kept workers its calls spread over, and the files it
        opens."""
        if workers < 1:
            raise ValueError("task_control.child_workers_invalid")
        self._target = target
        self._workers = worker_width(workers)
        self._cancelled = cancelled
        self._preload_models = preload_models
        self._opens = None if opens is None else tuple(opens)
        self._made = 0
        self._pending: deque[_Submitted] = deque()
        self._stop_by: float | None = None
        self._folder = tempfile.TemporaryDirectory(
            prefix="alphalattice-calls-", dir=task_scratch_directory(), delete=False
        )
        self._shipped: dict[tuple[_WorkerKey, str], ProcessPoolExecutor] = {}
        self._flag = Path(self._folder.name) / "cancel"

    def _next_worker(self) -> _WorkerKey:
        if not task_has_parallel_policy():
            busy = {item.worker for item in self._pending}
            oldest = self._pending[0].worker if self._pending else 1
            return next(
                (place for place in range(1, self._workers + 1) if place not in busy), oldest
            )
        worker: _WorkerKey | None = None
        while worker is None:
            width = task_parallel_width(self._workers)
            running = [item for item in self._pending if not item.settled()]
            busy = {item.worker for item in running}
            if len(busy) < width:
                worker = next(place for place in range(1, width + 1) if place not in busy)
            else:
                # Drain active work while leaving its answers in submission order.
                self._wait_for(running[0])
                checkpoint()
                _check_cancelled(self._cancelled)
        return worker

    def make(
        self,
        arguments: Mapping[str, Any],
        *,
        shared: Mapping[str, tuple[str, Any]] | None = None,
        on_close: Callable[[Callable[[], Any]], None] | None = None,
    ) -> None:
        """Submit the next call, waiting for room when the Task has a live parallel policy.

        With a fixed pool, a call can queue behind the oldest call when every worker is busy.
        Each of `shared` -- an argument's
        name to its content key and value, the same for many calls -- goes to each worker
        once in these calls: later calls name it by its key, and the worker holds it until
        these calls close. A worker started again receives it again. On close, an unread reply
        that has finished or refused is handed to its on_close reader without waiting for it.
        """
        worker = self._next_worker()
        if shared:
            pool = _worker(worker, threads=1)
            sent: dict[str, Any] = {"__call_set__": self._folder.name}
            for name, (key, value) in shared.items():
                carried = self._shipped.get((worker, key)) is not pool
                self._shipped[(worker, key)] = pool
                sent[name] = _Shared(key, value if carried else None, carried)
            arguments = {**arguments, **sent}
        answer = Path(self._folder.name) / f"{self._made}.answer"
        self._made += 1
        self._pending.append(
            _submitted(
                worker,
                self._target,
                arguments,
                self._flag,
                threads=1,
                answer=answer,
                preload_models=self._preload_models,
                opens=self._opens,
                on_close=on_close,
            )
        )

    def _wait_for(self, submitted: _Submitted) -> dict[str, Any]:
        with span("wait", "worker"):
            return _waited(
                submitted,
                self._flag,
                self._cancelled,
                lambda: [item.pool for item in self._pending if item is not submitted],
                settle_by=self._settlement_deadline,
            )

    def answer(self) -> Any:
        """The oldest unanswered call's answer, raising its failure as `run_in_child` does."""
        submitted = self._pending[0]
        try:
            answer = self._wait_for(submitted)
        except BaseException:
            if submitted.settled():
                self._pending.popleft()
            raise
        self._pending.popleft()
        return self._take(submitted, answer)

    @staticmethod
    def _take(submitted: _Submitted, answer: dict[str, Any]) -> Any:
        """Read a delivered reply and account for it as an ordered answer does."""
        absorb(answer.get("spans"))
        _traced(answer)
        if answer["status"] != "OK" or submitted.answer is None:
            return _answered(answer)
        with submitted.answer.open("rb") as source:
            result = pickle.load(source)
        submitted.answer.unlink()
        return result

    def _take_at_close(self, item: _Submitted) -> None:
        """Take only a reply already delivered by the worker, using no stop allowance."""
        future = item.future
        if (reader := item.on_close) is None or not future.done() or future.cancelled():
            return
        if future.exception() is not None:
            return
        answer = _answer(future, timeout=0.0)
        if answer is not None and (answer["status"] == "OK" or answer.get("kind") == "REFUSED"):
            reader(partial(self._take, item, answer))

    def _settlement_deadline(self) -> float:
        if self._stop_by is None:
            self._stop_by = _new_close_deadline()
        return self._stop_by

    def close(self) -> None:
        """Withdraw queued calls and give the live calls the remaining settlement allowance."""
        failure: BaseException | None = None

        def remember(error: BaseException, action: str) -> None:
            nonlocal failure
            if failure is None:
                failure = error
            else:
                failure.add_note(f"{action}: {error}")

        running = []
        for item in self._pending:
            try:
                item.future.cancel()
            except BaseException as error:
                remember(error, "Cancelling a queued child call")
            if not item.future.done():
                running.append(item)
        unconfirmed = set()
        if running:
            deadline = self._settlement_deadline()
            pools = dict.fromkeys(item.pool for item in running)
            try:
                _relay(self._flag, pools)
            except BaseException as error:
                remember(error, "Relaying child call cancellation")
            if failure is not None:
                for pool in pools:
                    if _task_owns_pool(pool):
                        try:
                            spawn.stop_pool(pool, deadline=deadline)
                        except BaseException as error:
                            unconfirmed.add(pool)
                            remember(error, "Stopping a child call pool")
            draining = [item.future for item in running if item.pool not in unconfirmed]
            if draining:
                try:
                    futures.wait(draining, timeout=max(0.0, deadline - time.monotonic()))
                except BaseException as error:
                    remember(error, "Draining child calls")
        pending, self._pending = self._pending, deque()
        for item in pending:
            if not item.settled() and item.pool not in unconfirmed and item.broken():
                try:
                    _retire_worker(
                        item.worker,
                        item.pool,
                        wait_for_exit=True,
                        deadline=self._settlement_deadline(),
                    )
                except BaseException as error:
                    unconfirmed.add(item.pool)
                    remember(error, "Retiring a broken child worker")
            if item.settled():
                try:
                    self._take_at_close(item)
                except BaseException as error:
                    remember(error, "Taking a settled child answer")
            else:
                self._pending.append(item)
        if self._pending:
            unsettled = tuple(self._pending)
            retain_task_scratch_until(lambda: all(item.settled() for item in unsettled))
            if failure is not None:
                raise failure
            raise ChildStopDeadline(unsettled)

        # Forget uses the call-set name as a key, after the calls that use the answer files.
        shipped, self._shipped = self._shipped, {}
        for worker in {worker for worker, _key in shipped}:
            if _kept_workers().get(worker) in shipped.values():
                try:
                    # A worker that has ended took its holding with it.
                    with suppress(ChildInterrupted):
                        _submitted(
                            worker,
                            f"{__name__}:_forget",
                            {"call_set": self._folder.name},
                            self._flag,
                            threads=1,
                            preload_models=self._preload_models,
                            opens=(),
                        )
                except BaseException as error:
                    remember(error, "Releasing shipped child call values")
        try:
            self._folder.cleanup()
        except BaseException as error:
            remember(error, "Removing the child call folder")
        if failure is not None:
            raise failure


class _HostCalls:
    """Run a bounded, storage-free call at its answer boundary under the Task's grant."""

    def __init__(self, target: str, cancelled: Callable[[], bool] | None) -> None:
        module, _, name = target.partition(":")
        self._function = getattr(importlib.import_module(module), name)
        self._cancelled = cancelled
        self._pending: deque[dict[str, Any]] = deque()

    def make(
        self,
        arguments: Mapping[str, Any],
        *,
        shared: Mapping[str, tuple[str, Any]] | None = None,
        on_close: Callable[[Callable[[], Any]], None] | None = None,
    ) -> None:
        """Retain the input until answer; the Host has no unread settled calls on close."""
        values = {name: value for name, (_, value) in (shared or {}).items()}
        self._pending.append({**arguments, **values})

    def _stop(self) -> str | None:
        return stop_reason() or (CANCELLED if self._cancelled and self._cancelled() else None)

    def answer(self) -> Any:
        """Compute in call order with the same native thread width and failure projection."""
        arguments = self._pending.popleft()
        checkpoint()
        if reason := self._stop():
            raise ExecutionStopped(reason)
        try:
            with (
                use_resource_lease(worker_resource_lease(1)),
                held_offline(),
                _numerical_threads(1, preload_models=False),
                source_role_acquisition(),
            ):
                result = self._function(
                    **arguments, cancelled=lambda: stop_requested() or self._stop() is not None
                )
        except (HostStopping, ExecutionStopped):
            raise
        except Exception as error:
            checkpoint()
            if reason := self._stop():
                raise ExecutionStopped(reason) from error
            return _answered(_failed_call(error))
        checkpoint()
        if reason := self._stop():
            raise ExecutionStopped(reason)
        return result

    def close(self) -> None:
        """Withdraw all calls that have not reached their answer boundary."""
        self._pending.clear()


@contextmanager
def child_calls(
    target: str,
    *,
    workers: int,
    cancelled: Callable[[], bool] | None = None,
    preload_models: bool = True,
    opens: Iterable[Path] | None = None,
    in_host: bool = False,
) -> Iterator[ChildCalls | _HostCalls]:
    """Hold an ordered call set in the Host for bounded numerical work or in kept workers."""
    calls: ChildCalls | _HostCalls
    if in_host:
        if opens != () or preload_models or current_resource_lease() is None:
            raise ValueError("task_control.host_call_requires_storage_free_task")
        calls = _HostCalls(target, cancelled)
    else:
        calls = ChildCalls(
            target, workers=workers, cancelled=cancelled, preload_models=preload_models, opens=opens
        )
    try:
        yield calls
    except BaseException as error:
        try:
            calls.close()
        except ChildStopDeadline as cleanup:
            raise cleanup from error
        except BaseException as cleanup:
            error.add_note(f"Closing child calls: {cleanup}")
        raise
    else:
        calls.close()


@dataclass(frozen=True)
class _Submitted:
    """One call handed to a kept worker: which worker, the process pool it had then, the call,
    and the file its answer comes back through, when it does not come through the pipe."""

    worker: _WorkerKey
    pool: ProcessPoolExecutor
    future: Future[dict[str, Any]]
    answer: Path | None = None
    on_close: Callable[[Callable[[], Any]], None] | None = None

    def broken(self) -> bool:
        return (
            self.future.done()
            and not self.future.cancelled()
            and isinstance(self.future.exception(), BrokenProcessPool)
        )

    def settled(self) -> bool:
        """A lost reply leaves the exact pool responsible for proving its worker exited."""
        return (self.future.done() and not self.broken()) or (
            getattr(self.pool, "_task_child_joined", False) is True
        )


def _submitted(
    worker: _WorkerKey,
    target: str,
    arguments: Mapping[str, Any],
    flag: Path,
    *,
    threads: int | None,
    answer: Path | None = None,
    preload_models: bool = True,
    opens: Iterable[Path] | None = None,
    scope: ExitStack | None = None,
    on_close: Callable[[Callable[[], Any]], None] | None = None,
) -> _Submitted:
    """Hand one call to a kept worker; one that has ended answers as an interruption. The worker
    may open the files this process holds that `opens` names (None: any), so none of them is kept
    open until the call ends."""
    from alphalattice.control.workspace_runtime.database import hand_off  # lazy: DuckDB
    from alphalattice.foundation.data_layer.root import DATA_ROOT_ENV  # lazy: the data layer

    pool = None
    ended = hand_off(opens)
    try:
        pool = _worker(worker, threads=threads)
        phase = open_source_phase(pool, partial(_release_phase, pool))
        if phase is not None:
            with _WORKER_LOCK:
                _PHASES[pool] = phase
        future = pool.submit(
            _call,
            target,
            dict(arguments),
            str(flag),
            threads,
            None if answer is None else str(answer),
            _carrier(),
            process_config().get(DATA_ROOT_ENV),
            preload_models,
            worker_resource_lease(threads),
            phase,
        )
    except BrokenProcessPool:
        ended()
        assert pool is not None
        raise _ended(worker, pool) from None
    except (OSError, MemoryError) as error:
        ended()
        if pool is not None:
            _retire_worker(worker, pool)
        raise ChildStartFailed(error) from error
    except BaseException:
        ended()
        raise
    future.add_done_callback(lambda _done: ended())
    _hold(worker, pool, future, scope=scope)
    return _Submitted(worker, pool, future, answer, on_close)


def _release_phase(pool: ProcessPoolExecutor, phase: str) -> None:
    """Queue release on the exact worker that read the phase."""
    with _WORKER_LOCK:
        if _PHASES.get(pool) == phase:
            del _PHASES[pool]
    with suppress(RuntimeError):  # A shut-down or broken pool takes its holdings with it.
        pool.submit(_forget_phase, phase)


def _hold(
    worker: _WorkerKey, pool: ProcessPoolExecutor, future: Future[Any], *, scope: ExitStack | None
) -> None:
    """Count a call in flight on a kept worker; its last call's end starts the idle wait."""
    with _WORKER_LOCK:
        if _WORKERS.get(worker) is not pool:
            return  # The Task owns its ahead workers through the end of its grant.
        _BUSY[pool] = _BUSY.get(pool, 0) + 1
        _cancel_idle(pool)

    def ended(_done: Future[Any]) -> None:
        with _WORKER_LOCK:
            if pool not in _BUSY:
                return
            _BUSY[pool] -= 1
            if _BUSY[pool]:
                return
            _cancel_idle(pool)
            timer = _IDLE[pool] = threading.Timer(
                KEPT_WORKER_IDLE_SECONDS, _idle_expired, (worker, pool)
            )
            timer.daemon = True
        timer.start()

    if scope is None:
        future.add_done_callback(ended)
    else:
        scope.callback(ended, future)


def _idle_expired(worker: _WorkerKey, pool: ProcessPoolExecutor) -> None:
    """Retire an idle kept worker on its timer's thread, which no caller joins: a failure is
    logged, and the worker's next call or the Host's stop ends it."""
    pids, since = _pids(pool), time.monotonic()
    try:
        _retire_idle(worker, pool)
    except Exception as error:
        _log_late_exit(pids, since, error)


def _pids(pool: ProcessPoolExecutor) -> tuple[int, ...]:
    return tuple(getattr(pool, "_processes", None) or ())


def _log_late_exit(pids: tuple[int, ...], since: float, error: Exception) -> None:
    seconds = time.monotonic() - since
    _LOG.warning("Worker %s has not exited %.1f s after its stop began: %s", pids, seconds, error)


def _retire_idle(
    worker: _WorkerKey,
    pool: ProcessPoolExecutor,
    *,
    scheduled: bool = True,
    deadline: float | None = None,
) -> None:
    """Retire a kept worker that took no call since its idle wait began, by `deadline` (else the
    call close allowance): its lock, its tree's stop and its join each end by it. One the Host's
    stop retires (not `scheduled`) stays owned until its join succeeds, so a retry finds it.

    Raises:
        TreeNotStopped: The worker's lock or its process outlived the deadline.
    """
    by = _new_close_deadline() if deadline is None else deadline
    lock = worker._lock if isinstance(worker, KeptWorker) else None
    if lock is not None and not lock.acquire(timeout=max(0.0, by - time.monotonic())):
        raise child_process.TreeNotStopped("spawn.tree_not_stopped: a kept worker is still held")
    try:
        with _WORKER_LOCK:
            if scheduled and _IDLE.get(pool) is not threading.current_thread():
                return  # Cancelled while it waited for the lock.
            _cancel_idle(pool)
            if _BUSY.get(pool) or _WORKERS.get(worker) is not pool:
                return
            if scheduled and lock is None:
                del _WORKERS[worker]
                _BUSY.pop(pool, None)
        if isinstance(worker, KeptWorker):
            worker._retiring = True  # its next call ends it first, should this stop fail
            _terminate_processes(pool, deadline=by)
            _retire_worker(worker, pool, wait_for_exit=True, deadline=by)
        elif scheduled:
            pool.shutdown(wait=False, cancel_futures=False)
        else:
            _retire_worker(worker, pool, wait_for_exit=True, deadline=by)
    finally:
        if lock is not None:
            lock.release()


def retire_idle_workers(deadline: float | None = None) -> None:
    """Join the Host's idle reusable workers and its spares by `deadline` (the Host's stop's;
    else the call close allowance). Active and task-owned pools stay held.

    Raises:
        TreeNotStopped: A worker's process outlived the deadline.
    """
    by = _new_close_deadline() if deadline is None else deadline
    with _WORKER_LOCK:
        idle = [(worker, pool) for worker, pool in _WORKERS.items() if not _BUSY.get(pool)]
        for pool in list(_SPARES):
            _retiring(pool)
        spares = list(_RETIRING)  # each retirement in flight or whose shutdown failed
    for pool in spares:
        _stop_retiring(pool, _RETIRING, deadline=by)
    for worker, pool in idle:
        _retire_idle(worker, pool, scheduled=False, deadline=by)


def _hand_back(owned: _TaskWorkers) -> None:
    """At a Task's finish, hand its idle healthy kept workers to the Host as spares (`_SPARES`),
    the spares capped at the Task's width, oldest retired first; none while the Task stops or
    memory reads short."""
    if stop_reason() is not None or _memory_short():
        return
    timers, retired = [], []
    with _WORKER_LOCK:
        width = len(owned.pools)
        for worker, pool in list(owned.pools.items()):
            if getattr(pool, "_pending_work_items", None) or not _healthy(pool):
                continue
            process_execution().hand_back_pool(pool)  # its Task entry, when it holds one
            del owned.pools[worker]
            timer = threading.Timer(KEPT_WORKER_IDLE_SECONDS, _retire_spare, (pool,))
            timer.daemon = True
            _SPARES[pool] = _Spare(_STARTS.get(pool, (1, ())), timer)
            timers.append(timer)
        while len(_SPARES) > width:
            retired.append(_retiring(next(iter(_SPARES))))
    for timer in timers:
        timer.start()
    for pool in retired:
        _end_retiring(pool, _RETIRING)


def _healthy(pool: ProcessPoolExecutor) -> bool:
    """Whether a kept worker's process still runs and its pool still takes calls."""
    native: Any = pool
    processes = list(getattr(native, "_processes", {}).values())
    if getattr(native, "_broken", False) or getattr(native, "_shutdown_thread", False):
        return False
    return bool(processes) and all(process.is_alive() for process in processes)


def _adopted(start: _Start, retired: list[ProcessPoolExecutor]) -> ProcessPoolExecutor | None:
    """With `_WORKER_LOCK` held, the oldest spare started as `start` would start one, taken into
    the current Task: enrolled in it (`adopt_pool`) and its doorbell cleared of an earlier Task's
    ring. A spare that is unhealthy or holds another caller phase's digests, and every spare
    while memory reads short, is never adopted: it joins `retired`. A stop the Task accepted
    before the transfer leaves the spare with the Host and is raised."""
    if not _SPARES:
        return None
    short = _memory_short()
    acquired = open_source_role_acquisition()
    phase = None if acquired is None else acquired.phase
    for pool, spare in list(_SPARES.items()):
        if short or not _healthy(pool) or _PHASES.get(pool, phase) != phase:
            retired.append(_retiring(pool))
        elif spare.start == start:
            if (reason := stop_reason()) is not None:  # a stop accepted first: it stays a spare
                raise ExecutionStopped(reason)
            _drop_spare(pool)
            process_execution().adopt_pool(pool, name="task-child")
            if (bell := _BELLS.get(pool)) is not None:
                bell.clear()
            return pool
    return None


def _drop_spare(pool: ProcessPoolExecutor) -> ProcessPoolExecutor:
    """With `_WORKER_LOCK` held, take a spare out of `_SPARES` and cancel its idle wait."""
    _SPARES.pop(pool).timer.cancel()
    return pool


def _retiring(pool: ProcessPoolExecutor) -> ProcessPoolExecutor:
    """With `_WORKER_LOCK` held, move a spare from `_SPARES` to `_RETIRING`, where it stays
    until its process has exited (`_stop_retiring`)."""
    _RETIRING[_drop_spare(pool)] = _Retirement(_pids(pool), time.monotonic())
    return pool


def _retire_spare(pool: ProcessPoolExecutor) -> None:
    """Retire a spare no Task adopted within `KEPT_WORKER_IDLE_SECONDS`."""
    with _WORKER_LOCK:
        spare = _SPARES.get(pool)
        if spare is None or spare.timer is not threading.current_thread():
            return  # Adopted or retired while it waited for the lock.
        _retiring(pool)
    _end_retiring(pool, _RETIRING)


def _stop_retiring(
    pool: ProcessPoolExecutor,
    held: dict[ProcessPoolExecutor, _Retirement],
    *,
    deadline: float | None = None,
) -> None:
    """End a worker of `held` (the spares' `_RETIRING`, or a Task's own) as an idle kept worker
    retires: its processes signalled, then joined by `deadline` (else the call close allowance),
    which also bounds the wait for another thread already stopping it. Only once its shutdown has
    succeeded is it taken out of `held`; one that raises stays there, free for the next stop."""
    by = _new_close_deadline() if deadline is None else deadline
    with _RETIRED:
        while (retirement := held.get(pool)) is not None and retirement.stopping:
            if (remaining := by - time.monotonic()) <= 0:
                raise child_process.TreeNotStopped(SPARE_REMAINS)
            _RETIRED.wait(remaining)
        if retirement is None:
            return  # The other thread's stop succeeded.
        retirement.stopping = True
    exited = False
    try:
        _terminate_processes(pool, deadline=by)
        _join_worker(pool, cancel_futures=True, deadline=by)
        exited = True
    finally:
        with _RETIRED:
            if exited:
                del held[pool]
            retirement.stopping = False
            retirement.retry_at = time.monotonic() + RETIRING_RETRY_SECONDS
            _RETIRED.notify_all()


def _end_retiring(pool: ProcessPoolExecutor, held: dict[ProcessPoolExecutor, _Retirement]) -> None:
    """Stop a worker of `held` where no caller can use its failure, which is logged once,
    whichever thread ends the worker then, and leaves the worker to the next stop."""
    retirement = held.get(pool)
    try:
        _stop_retiring(pool, held)
    except Exception as error:
        with _WORKER_LOCK:
            if retirement is None or retirement.failure:
                return
            retirement.failure = str(error) or repr(error)
        _log_late_exit(retirement.pids, retirement.since, error)


def _await_retiring(
    by: float, only: list[ProcessPoolExecutor] | None = None, *, own: _TaskWorkers | None = None
) -> None:
    """Wait until every retiring spare's process (or those of `only`) has exited, stopping again
    on a thread of its own each one no thread is stopping, so the Task's or the Host's stop ends
    the wait at once. Past `by`, refuse by name rather than start beside one; the next start
    tries again.

    With `own`, wait so for the workers that Task is stopping. Each stop accepted before or during
    the wait, a cancel after the Host's too, then bounds it by its own deadline, as it bounds the
    Task's other teardown; one whose deadline had passed as the wait began, by `SETTLE_SECONDS`.
    """
    began = time.monotonic()
    held = _RETIRING if own is None else own.retiring
    try:
        release = interrupt_on_execution_stop(_wake_starts)
    except ExecutionStopped:  # already timed out: the wait below raises it, or settles by it
        release = _unheld
    try:
        with _RETIRED:
            while waiting := [pool for pool in held if only is None or pool in only]:
                now = time.monotonic()
                for pool in waiting:
                    if not (retirement := held[pool]).stopping and now >= retirement.retry_at:
                        # Until its thread claims it, a pass another worker's exit wakes
                        # starts no second one.
                        retirement.retry_at = now + RETIRING_RETRY_SECONDS
                        threading.Thread(
                            target=_end_retiring, args=(pool, held), name="spare-stop", daemon=True
                        ).start()
                if own is None:
                    _check_cancelled(None)
                    checkpoint()
                elif stop_requested() or stop_reason() is not None:
                    ends = _new_close_deadline()
                    by = min(by, ends if ends > began else began + SETTLE_SECONDS)
                if now >= by:
                    raise child_process.TreeNotStopped(
                        SPARE_REMAINS if own is None else _remaining(held[p] for p in waiting)
                    )
                again = (held[pool].retry_at for pool in waiting if not held[pool].stopping)
                _RETIRED.wait(max(0.0, min(now + POLL_SECONDS, by, *again) - now))
    finally:
        release()


def _remaining(exits: Iterable[_Retirement]) -> str:
    """The refusal a Task's own workers past their bound are named by: each one's process and
    its first failed stop."""
    name = "spawn.tree_not_stopped: "
    return name + "; ".join(
        f"{list(exit_.pids)} {exit_.failure.removeprefix(name)}".rstrip() for exit_ in exits
    )


def _wake_starts() -> None:
    with _RETIRED:
        _RETIRED.notify_all()


def _new_close_deadline() -> float:
    deadline = stop_deadline()
    return time.monotonic() + CALL_CLOSE_SECONDS if deadline is None else deadline


def _waited(
    submitted: _Submitted,
    flag: Path,
    cancelled: Callable[[], bool] | None,
    sharing: Callable[[], Iterable[ProcessPoolExecutor]] = tuple,
    *,
    exclusive: _ExclusiveStop | None = None,
    settle_by: Callable[[], float] | None = None,
) -> dict[str, Any]:
    """Wait for a call's answer, relaying the Task's cancellation while it runs to its worker
    and to the workers of ``sharing``, the other calls running under the same flag."""
    progress: tuple[float | None, float] = (None, time.monotonic())
    # The Task's stop reaches the workers when it is accepted, through the execution's interrupt;
    # one accepted before this wait began is relayed at once.
    try:
        release = (
            interrupt_on_execution_stop(lambda: _relay(flag, {submitted.pool, *sharing()}))
            if exclusive is None
            else _unheld
        )
    except ExecutionStopped:  # already timed out
        release = _unheld
    try:
        if exclusive is not None:
            exclusive.check()
        # The answer ends the wait at once; each POLL_SECONDS without one relays a cancel only
        # the Task's predicate knows and samples the worker's CPU for the wedge.
        answer = None
        while answer is None:
            if exclusive is None:
                host_stopping = stop_requested()
                if host_stopping or stop_reason() is not None or (cancelled and cancelled()):
                    deadline = (settle_by or _new_close_deadline)()
                    _relay(flag, {submitted.pool, *sharing()})
                    remaining = max(0.0, deadline - time.monotonic())
                    if (answer := _answer(submitted.future, timeout=remaining)) is None:
                        raise ChildStopDeadline((submitted,))
                    if host_stopping and answer.get("type") == "ExecutionStopped":
                        checkpoint()
                    return answer
            answer = _answer(submitted.future)
            if answer is not None:
                break
            if exclusive is not None:
                exclusive.check()
            progress = _progressed(submitted.pool, progress)
            if time.monotonic() - progress[1] > WEDGED_SECONDS:
                raise _ended_wedged(submitted) from None
        if exclusive is not None:
            exclusive.check()
        return answer
    except BrokenProcessPool as broken:
        if exclusive is not None:
            exclusive.check()
        # The future keeps this exception; its traceback holds these frames, which hold the
        # future and its retired pool, a cycle only a collection would end.
        broken.__traceback__ = None
        raise _ended(submitted.worker, submitted.pool, deadline=stop_deadline()) from None
    finally:
        release()


def _check_cancelled(cancelled: Callable[[], bool] | None) -> None:
    if reason := stop_reason():
        raise ExecutionStopped(reason)
    if cancelled is not None and cancelled():
        raise ExecutionStopped(CANCELLED)


class _ExclusiveStop:
    """Stop only the owned tree and retain its position until its exit is proved."""

    def __init__(
        self,
        worker: KeptWorker,
        submitted: _Submitted,
        flag: Path,
        cancelled: Callable[[], bool] | None,
    ) -> None:
        self._worker = worker
        self._submitted = submitted
        self._flag = flag
        self._cancelled = cancelled
        self._lock = threading.Lock()
        self._deadline: float | None = None
        self._settled = False

    def stop(self) -> None:
        with self._lock:
            if self._settled:
                return
            if self._deadline is None:
                self._deadline = stop_deadline() or time.monotonic() + 1.0
            self._worker._retiring = True
            pool = self._submitted.pool
            _relay(self._flag, (pool,))
            spawn.stop_pool(pool, deadline=self._deadline)
            self._settled = True

    def check(self) -> None:
        try:
            _check_cancelled(self._cancelled)
        except ExecutionStopped:
            self.stop()
            raise

    def finish(self) -> None:
        try:
            self.check()
        finally:
            if self._settled:
                item = self._submitted
                _retire_worker(item.worker, item.pool)


def _unheld() -> None:
    """No interrupt to release."""


def _relay(flag: Path, pools: Iterable[ProcessPoolExecutor]) -> None:
    """Tell the calls under ``flag`` to cancel: set the flag, then ring each worker's bell."""
    if not flag.exists():
        flag.touch()
    for pool in pools:
        if (bell := _BELLS.get(pool)) is not None:
            bell.set()


def _answer(future: Future[Any], *, timeout: float | None = None) -> dict[str, Any] | None:
    """The call's answer within its caller's remaining allowance."""
    try:
        answer: dict[str, Any] = future.result(timeout=POLL_SECONDS if timeout is None else timeout)
    except FutureTimeout:
        return None
    return answer


def _progressed(
    pool: ProcessPoolExecutor, last: tuple[float | None, float]
) -> tuple[float | None, float]:
    """The worker's CPU seconds and when they last moved. Whatever the worker runs for this
    call -- the call itself, or one queued before it -- uses CPU while it works; a worker with
    no process to read (one that never started) never moves."""
    used = _cpu_seconds(pool)
    return last if used is None or used == last[0] else (used, time.monotonic())


def _cpu_seconds(pool: ProcessPoolExecutor) -> float | None:
    """The CPU seconds the pool's worker process has used, or None when it has none to read."""
    for process in list(getattr(pool, "_processes", {}).values()):
        if process.pid is not None:
            return cpu_seconds_of(process.pid)
    return None


def _ended_wedged(submitted: _Submitted) -> ChildInterrupted:
    """End a wedged worker's process and retire its pool; its call is interrupted by name."""
    _terminate_processes(submitted.pool)
    _retire_worker(submitted.worker, submitted.pool, wait_for_exit=True)
    return ChildInterrupted(
        "task_control.child_wedged", type_name="ChildWedged", failure_class=None
    )


def _terminate_processes(pool: ProcessPoolExecutor, *, deadline: float | None = None) -> None:
    """Signal the processes this exact pool still owns before joining its manager, their
    descendants awaited by `deadline` (else the spawn owner's own allowance)."""
    spawn.stop_pool(pool, deadline=deadline)


def _ended(
    worker: _WorkerKey, pool: ProcessPoolExecutor, *, deadline: float | None = None
) -> ChildInterrupted:
    """The interruption for a worker that ended; the next call to its place starts a new one."""
    _retire_worker(worker, pool, wait_for_exit=True, deadline=deadline)
    return ChildInterrupted(
        "task_control.child_process_ended", type_name="BrokenProcessPool", failure_class=None
    )


def _answered(answer: dict[str, Any]) -> Any:
    """A call's result, or its failure raised by kind."""
    if answer["status"] == "OK":
        return answer["result"]
    if answer["kind"] == "REFUSED":
        raise ChildRefused(answer["message"], type_name=answer["type"])
    raise ChildInterrupted(
        answer["message"], type_name=answer["type"], failure_class=answer["failure_class"]
    )


def _failed_call(error: BaseException) -> dict[str, Any]:
    declared = getattr(error, "failure_class", None)
    return {
        "status": "FAILED",
        "kind": "REFUSED" if isinstance(error, ValueError) else "INTERRUPTED",
        "type": type(error).__name__,
        "message": str(error)[:2000],
        "failure_class": declared if isinstance(declared, str) else None,
    }


def _worker_scope() -> _TaskWorkers | None:
    lease = task_resource_owner()
    owned = _TASK_WORKERS.get(lease) if lease is not None else None
    return owned if owned is not None else _LOCAL_WORKERS.get()


def _kept_workers(worker: _WorkerKey = 0) -> dict[_WorkerKey, ProcessPoolExecutor]:
    owned = _worker_scope() if isinstance(worker, int) else None
    return _WORKERS if owned is None else owned.pools


def _task_owns_pool(pool: ProcessPoolExecutor) -> bool:
    with _WORKER_LOCK:
        owned = _worker_scope()
        return owned is not None and pool in owned.pools.values()


@contextmanager
def bounded_child_workers() -> Iterator[None]:
    """Use the Task's kept workers or a temporary set owned by one standalone operation."""
    with _WORKER_LOCK:
        existing = _worker_scope()
    if existing is not None:
        yield
        return
    token = _LOCAL_WORKERS.set(_TaskWorkers({}, None))
    try:
        yield
    finally:
        failure = sys.exception()
        try:
            stop_task_workers()
        except BaseException as error:
            if failure is None:
                raise
            failure.add_note(f"Stopping standalone workers: {error}")
        finally:
            _LOCAL_WORKERS.reset(token)


def spare_task_workers() -> None:
    """At a finished Task's end, before its workers are joined (`stop_task_workers`), hand its idle
    healthy ones to the Host as spares (`_hand_back`)."""
    lease = task_resource_owner()
    with _WORKER_LOCK:
        owned = _TASK_WORKERS.get(lease) if lease is not None else None
    if owned is not None:
        _hand_back(owned)


def stop_task_workers() -> None:
    """Join the scoped workers before their owner releases its running place: all are stopped at
    once and waited for together (`_await_retiring`), so one that exits late takes no other's
    time and delays its Task instead of failing it.

    Raises:
        TreeNotStopped: A worker outlived `RETIRING_WAIT_SECONDS`, or the deadline of the Task's
            or the Host's stop; it stays the Task's.
    """
    with _WORKER_LOCK:
        owned = _worker_scope()
        if owned is None:
            return
        _drop_exited(owned)  # any that exited after an earlier stop had refused
        for pool in owned.pools.values():
            exit_ = owned.retiring.setdefault(pool, _Retirement(_pids(pool), time.monotonic()))
            exit_.retry_at = 0.0  # each stop signals at once; the pause is between its own tries
    try:
        _await_retiring(time.monotonic() + RETIRING_WAIT_SECONDS, own=owned)
    finally:
        with _WORKER_LOCK:
            _drop_exited(owned)


def _drop_exited(owned: _TaskWorkers) -> None:
    """With `_WORKER_LOCK` held, drop the Task's workers whose shutdown has succeeded."""
    for worker, pool in list(owned.pools.items()):
        if getattr(pool, "_task_child_joined", False):
            del owned.pools[worker]


def warm_task_workers() -> None:
    """Consume the current Task's warm start once, including after a deferred decision."""
    lease = task_resource_owner()
    with _WORKER_LOCK:
        owned = _TASK_WORKERS.get(lease) if lease is not None else None
        if owned is None or owned.start is None:
            return
        launch, owned.start = owned.start, None
    checkpoint()
    if reason := stop_reason():
        raise ExecutionStopped(reason)
    launch()


@contextmanager
def warm_child_workers(workers: int, *, modules: tuple[str, ...]) -> Iterator[Callable[[], None]]:
    """Hold a Task's kept workers and give its runner the startup after claim."""
    from alphalattice.foundation.data_layer.root import DATA_ROOT_ENV  # lazy: the data layer

    lease = task_resource_owner()
    assert lease is not None

    def start() -> None:
        warm = (modules, process_config().get(DATA_ROOT_ENV), worker_resource_lease(1))
        try:
            for worker in range(1, worker_width(workers) + 1):
                _worker(worker, threads=1, warm=warm).submit(os.getpid)
        except (OSError, MemoryError) as error:
            raise ChildStartFailed(error) from error

    owned = _TaskWorkers({}, start if workers else None)
    with _WORKER_LOCK:
        _TASK_WORKERS[lease] = owned
    failure: BaseException | None = None
    try:
        yield warm_task_workers
    except BaseException as error:
        failure = error
        raise
    finally:
        try:
            stop_task_workers()
        except BaseException as error:
            if failure is None:
                raise
            failure.add_note(f"Stopping kept Task workers: {error}")
        with _WORKER_LOCK:
            if _TASK_WORKERS.get(lease) is owned and not owned.pools:
                del _TASK_WORKERS[lease]


type _WarmImports = tuple[tuple[str, ...], str | None, ResourceLease | None]


def _worker(
    worker: _WorkerKey, *, threads: int | None, warm: _WarmImports | None = None
) -> ProcessPoolExecutor:
    """The kept worker at `worker`: the one there, else for a Task a spare another Task handed
    back that started as this one would (`_adopted`), else one started and published only once
    every spare has retired and its shutdown succeeded (`_await_retiring`), so no spare runs
    beside it and no caller sharing the place submits before then. A kept one leaves its idle
    wait, so it is not retired between its selection and the call `_hold` counts."""
    kept, by = None, time.monotonic() + RETIRING_WAIT_SECONDS
    while kept is None:  # each pass waits, by the start's one deadline, for the retiring shutdowns
        retired: list[ProcessPoolExecutor] = []
        try:
            kept = _kept_or_started(worker, threads, warm, retired)
        finally:  # before the started worker's process: it starts with its first call
            if kept is None or retired:
                _await_retiring(by, None if kept is None else retired)
    return kept


def _native_width(threads: int | None) -> int:
    """A worker's native pools: the Task's grant, never past the ceiling this Host published."""
    width = cpu_width(threads)
    return min(width, native_thread_ceiling() or width)


def _kept_or_started(
    worker: _WorkerKey,
    threads: int | None,
    warm: _WarmImports | None,
    retired: list[ProcessPoolExecutor],
) -> ProcessPoolExecutor | None:
    """`_worker`'s step under the lock: the kept or adopted worker, else one started and
    published when no spare retires; None, with `retired` filled, while one still does."""
    with _WORKER_LOCK:
        workers = _kept_workers(worker)
        kept = workers.get(worker)
        if kept is not None:
            _cancel_idle(kept)
            return kept
        width = _native_width(threads)
        start = width, () if warm is None else warm[0]
        if workers is not _WORKERS:
            if (reason := stop_reason()) is not None:  # a stopping Task takes no worker
                raise ExecutionStopped(reason)
            standalone = _LOCAL_WORKERS.get()
            if standalone is None or workers is not standalone.pools:
                if (kept := _adopted(start, retired)) is not None:
                    workers[worker] = kept
                    return kept
                retired += [_retiring(pool) for pool in list(_SPARES)]
        if retired or _RETIRING:
            return None
        context = multiprocessing.get_context("spawn")
        bell = context.Event()
        kept = workers[worker] = process_execution().open_kept_worker(
            context,
            initialize=_worker_started,
            arguments=(width, warm, bell),
            host_lifetime=workers is _WORKERS,
        )
        _BELLS[kept] = bell
        _STARTS[kept] = start
        return kept


def _retire_worker(
    worker: _WorkerKey,
    pool: ProcessPoolExecutor,
    *,
    wait_for_exit: bool = False,
    deadline: float | None = None,
) -> None:
    """Retire the worker at `worker` if it is still the one that ended, never its replacement."""
    # On a broken or terminated pool the manager joins the process. The Task keeps
    # its grant until that exit completes, including when a call loses its reply.
    if wait_for_exit:
        _join_worker(pool, cancel_futures=False, deadline=deadline)
    with _WORKER_LOCK:
        workers = _kept_workers(worker)
        if workers.get(worker) is pool:
            del workers[worker]
        _BUSY.pop(pool, None)
        _cancel_idle(pool)
    if not wait_for_exit:
        pool.shutdown(wait=False, cancel_futures=False)


def _join_worker(
    pool: ProcessPoolExecutor, *, cancel_futures: bool, deadline: float | None = None
) -> None:
    """Keep a successful join on the executor that owned the worker."""
    if deadline is not None:
        state = vars(pool)
        manager = state.get("_task_child_manager") or state.get("_executor_manager_thread")
        if manager is not None:
            state["_task_child_manager"] = manager
            pool.shutdown(wait=False, cancel_futures=cancel_futures)
            manager.join(timeout=max(0.0, deadline - time.monotonic()))
            if manager.is_alive():
                raise child_process.TreeNotStopped("spawn.tree_not_stopped: child manager remains")
            state.pop("_task_child_manager", None)
    pool.shutdown(wait=True, cancel_futures=cancel_futures)
    vars(pool)["_task_child_joined"] = True


def _worker_started(threads: int, warm: _WarmImports | None, bell: Bell) -> None:
    global _BELL
    _BELL = bell
    child_process.lower_worker_priority()  # below the person's foreground work
    bound_native_threads(threads)
    threading.Thread(target=child_process.watch_parent, name="parent-watch", daemon=True).start()
    # The worker's DuckDB driver, installed in the storage port before any call opens a file.
    from alphalattice.control.workspace_runtime import reader_threads  # lazy: the worker's own

    storage.install_driver(reader_threads.DRIVER)
    if warm is not None:
        modules, root, grant = warm
        with use_resource_lease(grant), held_offline():
            _follow_root(root)
            for module in modules:
                importlib.import_module(module)
            with _numerical_threads(1, preload_models=False):
                pass


_RECORDED: set[Path] = set()
"""The data roots this worker has recorded itself in (`record_worker`)."""


def _follow_root(root: str | None) -> None:
    """Name the caller's data root in this worker's environment, which `data_root` reads, and
    record this worker in it once, so a Host started after this one's Host ends waits for it."""
    from alphalattice.foundation.data_layer.log import record_worker  # lazy: the data layer
    from alphalattice.foundation.data_layer.root import DATA_ROOT_ENV, data_root  # lazy: the same

    declare(Change("task-worker-data-root", {DATA_ROOT_ENV: root}), native=True)
    where = data_root()
    host = spawn.worker_host_pid()
    if where not in _RECORDED and host is not None:
        record_worker(where, host=host)
        _RECORDED.add(where)


_PHASE: tuple[str, StageDigests] | None = None
"""The caller phase whose digests this worker holds for its next call."""


def _forget_phase(phase: str) -> None:
    global _PHASE
    if _PHASE is not None and _PHASE[0] == phase:
        _PHASE[1].close()
        _PHASE = None


def _phase_digests(phase: str | None) -> StageDigests | None:
    """The digests a call shares with the other calls of its caller's phase, each slot keyed by
    its exact payload; a call outside a phase holds its own, and a new phase replaces the held
    one."""
    global _PHASE  # one kept worker runs one call at a time
    if phase is None:
        return None
    if _PHASE is not None and _PHASE[0] != phase:
        _forget_phase(_PHASE[0])
    if _PHASE is None:
        # The caller closes this shared phase when its kept calls finish.
        _PHASE = phase, ScopedStageDigests(owner_lifetime=True)
    return _PHASE[1]


def _call(
    target: str,
    arguments: dict[str, Any],
    flag: str,
    threads: int | None = None,
    answer: str | None = None,
    trace: Mapping[str, str] | None = None,
    root: str | None = None,
    preload_models: bool = True,
    grant: ResourceLease | None = None,
    phase: str | None = None,
) -> dict[str, Any]:
    """One call in the worker, held offline: its result, or its failure's kind, type and text.

    The worker runs a Task's numerical work, which reads only sealed inputs, so each call holds
    its reads offline whatever the workspace allows, as the parent's run does. With
    `threads`, the numerical libraries are held to that many threads for the call; with
    `answer`, the result is written to that file and the pipe carries only that it was. The
    call's spans, with the worker's CPU seconds and bytes over it, ride beside the answer for
    the parent's stage ledger (A4). With `trace`, the W3C context of the step that sent the call,
    the call is one `worker.call` span in that trace, handed back as its step event (`trace`).
    The call reads the data root its caller names (`root`, unset for the default): a kept worker
    started under another root, before the caller's history opened, reads the caller's. The calls
    of one caller phase (`phase`) share its digests; each call observes its sources afresh.
    """
    ledger: SpanLedger | None = None
    rows: list[dict[str, Any]] = []
    try:
        assert _BELL is not None, "a call runs in a kept worker, which holds its bell"
        with (
            use_resource_lease(grant),
            worker_cancellation(flag, _BELL),
            task_resource_lifetime(strict=installation() == "checkout"),
        ):
            _follow_root(root)
            arguments = _held(arguments)
            module_name, _, name = target.partition(":")
            function = getattr(importlib.import_module(module_name), name)
            digests = _phase_digests(phase)
            with (
                held_offline(),
                _numerical_threads(threads, preload_models=preload_models),
                stage_digests(digests),  # the phase hashes a payload once
                source_role_acquisition(),  # a closure this process read holds: its code
                collect() as ledger,
                _worker_span(target, trace, rows),
            ):
                result = function(**arguments, cancelled=lambda: os.path.exists(flag))
        if answer is not None:
            with open(answer, "wb") as sink:
                pickle.dump(result, sink, protocol=pickle.HIGHEST_PROTOCOL)
            result = None
    except BaseException as error:
        return {
            **_failed_call(error),
            "spans": None if ledger is None else ledger.readout_value,
            "trace": rows or None,
        }
    return {
        "status": "OK",
        "result": result,
        "spans": None if ledger is None else ledger.readout_value,
        "trace": rows or None,
    }


def _carrier() -> dict[str, str]:
    """The trace of the step sending a call. Only a Host loads its history, so a process that has
    not cannot be recording, and pays no import for it."""
    history = sys.modules.get("alphalattice.foundation.data_layer.history")
    return {} if history is None else history.trace_carrier()


def _traced(answer: Mapping[str, Any]) -> None:
    """Hand the worker's spans to the Host's log, when the call carried a trace."""
    if answer.get("trace"):
        from alphalattice.foundation.data_layer.history import traced  # lazy: a traced answer alone

        traced(answer["trace"])


@contextmanager
def _worker_span(
    target: str, trace: Mapping[str, str] | None, rows: list[dict[str, Any]]
) -> Iterator[None]:
    """The call as one `worker.call` span in the trace `trace` names; its step event goes to
    `rows`. Without a trace, nothing: the SDK is imported only by a traced call."""
    if not trace:
        yield
        return
    from alphalattice.foundation.data_layer.spans import (  # lazy: the SDK, for a traced call alone
        RowsExporter,
        context_of,
        tracer_provider,
    )

    global _TRACER
    if _TRACER is None:  # one per worker process, kept with it
        kept = RowsExporter()
        _TRACER = (tracer_provider(kept), kept)
    provider, exporter = _TRACER
    tracer = provider.get_tracer("worker")
    try:
        with tracer.start_as_current_span(
            telemetry.SPAN_WORKER_CALL, context_of(trace), attributes={telemetry.CALL: target}
        ):
            yield
    finally:
        rows.extend(exporter.rows)
        exporter.rows.clear()


def _held(arguments: dict[str, Any]) -> dict[str, Any]:
    """A call's arguments with each shipped-once value resolved from this worker's holding."""
    call_set = arguments.pop("__call_set__", None)
    if call_set is None:
        return arguments
    holding = _SHARED.setdefault(call_set, {})
    for name, value in arguments.items():
        if isinstance(value, _Shared):
            if value.carried:
                holding[value.key] = value.value
            arguments[name] = holding[value.key]
    return arguments


def _forget(call_set: str, cancelled: Callable[[], bool]) -> None:
    """In a kept worker, drop what a closed call set shipped (`ChildCalls.close`)."""
    _SHARED.pop(call_set, None)


@contextmanager
def _numerical_threads(threads: int | None, *, preload_models: bool) -> Iterator[None]:
    """The numerical libraries held to `threads` threads for a block; unchanged without one."""
    if current_resource_lease() is not None:
        threads = cpu_width(threads)
    if threads is None:
        yield
        return
    with numerical_thread_limit(threads, preload_models=preload_models):
        yield


__all__ = [
    "ChildCalls",
    "ChildInterrupted",
    "ChildRefused",
    "ChildStartFailed",
    "child_calls",
    "run_in_child",
    "warm_child_workers",
    "warm_task_workers",
]
