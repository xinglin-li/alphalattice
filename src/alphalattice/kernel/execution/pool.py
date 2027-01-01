"""Task admission and the owner directory of independently held worker pools."""

from __future__ import annotations

import logging
import sys
from collections import deque
from collections.abc import Callable, Hashable, Iterable, Iterator
from concurrent.futures import (
    FIRST_COMPLETED,
    Future,
    ProcessPoolExecutor,
    ThreadPoolExecutor,
    wait,
)
from contextlib import closing, contextmanager
from contextvars import Context
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import partial
from multiprocessing.context import BaseContext
from threading import Condition, Lock, RLock, Thread, local
from time import monotonic
from types import FrameType
from typing import TYPE_CHECKING, Any
from uuid import UUID
from weakref import WeakKeyDictionary

from alphalattice.kernel.clock import wall_time
from alphalattice.kernel.config import current as process_config
from alphalattice.kernel.resources import (
    ResourceLease,
    ResourceLeftOpen,
    TaskResource,
    active_task_resources,
    carry_resource_lease,
    current_resource_lease,
    register_task_resource,
    worker_width,
)

from .cancel import (
    ExecutionStopped,
    cancel_execution,
    carry_cancellation,
    execution_cancellation,
    execution_settlement_condition,
    interrupt_on_execution_stop,
    stop_deadline,
    stop_reason,
)
from .loops import Loop
from .port import (
    ExecutionHeartbeat,
    ExecutionLane,
    ExecutionPort,
    KeptWorkerAdmission,
    LokyCall,
    PublicationCheck,
    ThreadWork,
)
from .spawn import REAP_TIMEOUT, TreeNotStopped, lower_worker_priority, open_kept_process
from .timers import TIMERS

_DEFAULT_EXECUTION_TIMEOUT_SECONDS = 24 * 60 * 60
_LOKY_IDLE_SECONDS = 300  # Loky's existing idle allowance, also the Host slot's bound.
_LOG = logging.getLogger(__name__)
_POOLS: WeakKeyDictionary[Any, str] = WeakKeyDictionary()
_HAND_BACK = "_task_hand_back"
"""The attribute a Task-owned executor carries while its Task holds it: its hand-back, which
releases its Task entry and restores its own submit and shutdown, the executor left running
for the Host to hold (`hand_back_pool`). Its shutdown drops it, so nothing outlives the
executor."""
_POOL_LOCK = Lock()
_process_pool_owner: Callable[[ProcessPoolExecutor, str], None] | None = None
_kept_worker_admission: Callable[[int], KeptWorkerAdmission | None] | None = None


@dataclass(frozen=True, slots=True)
class _IdleLoky:
    key: tuple[object, ...]
    workers: Any
    expires: datetime


def _wall_time() -> datetime:
    return datetime.fromtimestamp(wall_time(), UTC)


def install_process_pool_owner(owner: Callable[[ProcessPoolExecutor, str], None]) -> None:
    """Bind the product's process observations at the execution boundary."""
    global _process_pool_owner
    _process_pool_owner = owner


def install_kept_worker_admission(owner: Callable[[int], KeptWorkerAdmission | None]) -> None:
    """Bind the Host's Task worker admission to the execution port."""
    global _kept_worker_admission
    _kept_worker_admission = owner


class _ThreadWork:
    """A single owner for submission, queue cancellation and joined thread shutdown."""

    def __init__(self, name: str, width: int, forget: Callable[[_ThreadWork], None]) -> None:
        self._name = name
        self._executor = ThreadPoolExecutor(max_workers=width, thread_name_prefix=name)
        self._forget = forget
        self._lock = RLock()
        self._closed = False
        self._pending: set[Future[Any]] = set()
        self.resource: TaskResource | None = None
        self._latest: dict[Hashable, Callable[[], object] | None] = {}
        with _POOL_LOCK:
            _POOLS[self._executor] = name

    def submit[T](self, call: Callable[..., T], /, *args: Any, **kwargs: Any) -> Future[T]:
        with self._lock:
            self._check_open()
            work: Callable[[], T] = partial(call, *args, **kwargs)
            return self._submit(self._task_context(work))

    def _submit[T](self, work: Callable[[], T]) -> Future[T]:
        future = self._executor.submit(work)
        self._pending.add(future)
        future.add_done_callback(self._settled)
        return future

    def _settled(self, future: Future[Any]) -> None:
        with self._lock:
            self._pending.discard(future)

    def _check_open(self) -> None:
        if self._closed:
            raise ResourceLeftOpen(
                f"host.resource_left_open: closed pool {self._name}",
                resource=f"closed pool {self._name}",
            )
        if self.resource is not None:
            self.resource.check_owner()

    def _task_context[T](self, work: Callable[[], T]) -> Callable[[], T]:
        return carry_resource_lease(carry_cancellation(work)) if self.resource is not None else work

    def submit_latest(self, key: Hashable, call: Callable[[], object]) -> None:
        """One active call per key, followed by the newest request that arrived meanwhile."""
        with self._lock:
            self._check_open()
            if key not in self._latest:
                self._submit(partial(self._drain_latest, key))
            self._latest[key] = self._task_context(call)

    def _take_latest(self, key: Hashable) -> Callable[[], object] | None:
        with self._lock:
            pending = self._latest.pop(key, None)
            if pending is not None:
                self._latest[key] = None
            return pending

    def _drain_latest(self, key: Hashable) -> None:
        while (pending := self._take_latest(key)) is not None:
            try:
                pending()
            except Exception as error:
                _LOG.warning("background %s failed: %s", self._name, type(error).__name__)

    def wait_next[T](
        self, futures: Iterable[Future[T]], *, timeout: float | None = None
    ) -> set[Future[T]]:
        pending = tuple(futures)
        wake: Future[None] = Future()

        def interrupted() -> None:
            if not wake.done():
                wake.set_result(None)

        release = interrupt_on_execution_stop(interrupted)
        try:
            if reason := stop_reason():
                raise ExecutionStopped(reason)
            observed: tuple[Future[Any], ...] = (*pending, wake)
            wait(observed, timeout=timeout, return_when=FIRST_COMPLETED)
            if reason := stop_reason():
                raise ExecutionStopped(reason)
            return {future for future in pending if future.done()}
        finally:
            release()

    def cancel_batch(self, futures: Iterable[Future[Any]]) -> None:
        pending = tuple(futures)
        if not pending:
            return
        if self.resource is not None:
            self.close()
            return
        # A standalone operation borrows this process pool alongside other callers.
        deadline = stop_deadline() or monotonic() + REAP_TIMEOUT
        running = [future for future in pending if not future.cancel()]
        if wait(running, timeout=max(0.0, deadline - monotonic())).not_done:
            raise TreeNotStopped(f"spawn.tree_not_stopped: {self._name} batch still running")

    def close(self, *, deadline: float | None = None, cancel_pending: bool = True) -> None:
        with self._lock:
            self._closed = True
            pending = tuple(self._pending) if cancel_pending else ()
            if cancel_pending:
                self._latest.clear()
        # Leave cancelled work on the native queue so the worker also notifies Future waiters.
        for future in pending:
            future.cancel()
        self._executor.shutdown(wait=False)
        if deadline is None:
            deadline = monotonic() + REAP_TIMEOUT
        workers = tuple(worker for worker in self._executor._threads if worker.is_alive())
        if workers and not _settle_threads(workers, deadline):
            raise TreeNotStopped(f"spawn.tree_not_stopped: {self._name} pool worker still running")
        self._forget(self)
        with self._lock:
            resource, self.resource = self.resource, None
            self._latest.clear()
        if resource is not None:
            resource.release()
        with _POOL_LOCK:
            _POOLS.pop(self._executor, None)


def _join_threads(workers: tuple[Thread, ...], deadline: float) -> bool:
    for worker in workers:
        worker.join(max(0.0, deadline - monotonic()))
        if worker.is_alive():
            return False
    return True


def _settle_threads(workers: tuple[Thread, ...], deadline: float) -> bool:
    condition = execution_settlement_condition()
    stopped = stop_deadline()
    if condition is None or stopped is not None:
        return _join_threads(workers, deadline if stopped is None else min(deadline, stopped))

    joined: bool | None = None

    def reap() -> None:
        nonlocal joined
        result = _join_threads(workers, deadline)
        with condition:
            joined = result
            condition.notify_all()

    # Native join cannot be interrupted. The owner waits for its result or the Task's stop.
    Thread(target=reap, name="pool-reap", daemon=True).start()
    with condition:
        while joined is None:
            remaining = min(deadline, stop_deadline() or deadline) - monotonic()
            if remaining <= 0:
                return all(not worker.is_alive() for worker in workers)
            condition.wait(remaining)
        return joined


class ExecutionPool:
    """Own the admission lanes for a Host's Task dispatch workers."""

    def kept_worker_admission(self, *, minimum: int = 2) -> KeptWorkerAdmission | None:
        """Ask the Host's Task owner which kept workers this caller may use."""
        owner = _kept_worker_admission
        return None if owner is None else owner(minimum)

    def __init__(self, width: int = 1) -> None:
        """Create a scheduler that starts its workers on demand."""
        if width < 1:
            raise ValueError("the execution width must be positive")
        self._pool = self._register_pool(
            ThreadPoolExecutor(max_workers=sys.maxsize, thread_name_prefix="task-dispatch"),
            name="task-dispatch",
            host_lifetime=True,  # the scheduler admits at most its configured running width
            opener=sys._getframe(),
        )
        self._width = width
        self._condition = Condition()
        self._pending: dict[ExecutionLane, deque[Callable[[], None]]] = {
            "interactive": deque(),
            "background": deque(),
        }
        self._running = 0
        self._closing = False
        self._local = local()
        self._thread_lock = RLock()
        self._thread_pools: dict[
            tuple[ResourceLease | None, str, int, object | None], _ThreadWork
        ] = {}
        self._loky_lock = Lock()
        self._loky_borrowed = False
        self._idle_loky: _IdleLoky | None = None
        self._loky_timer = TIMERS.job("idle-panel-folds", _wall_time, self._queue_loky_expiry)

    def task_pool(self, name: str, *, workers: int | None = None) -> ThreadWork:
        """Return a lazy, held pool for the current Task and admitted width."""
        lease = current_resource_lease()
        if lease is None or not active_task_resources():
            raise ResourceLeftOpen(
                f"host.resource_left_open: no Task for pool {name}",
                resource=f"pool {name} with no Task",
            )
        return self._threads(name, workers, lease)

    def held_threads(self, name: str, *, workers: int | None = None) -> ThreadWork:
        """Use the existing owner of this call's lifetime."""
        return self._threads(
            name, workers, current_resource_lease() if active_task_resources() else None
        )

    def process_threads(self, name: str, *, workers: int | None = None) -> ThreadWork:
        """Hold one lazy process pool for this purpose and admitted width."""
        return self._threads(name, workers, None)

    def open_threads(self, name: str, *, workers: int, host_lifetime: bool = False) -> ThreadWork:
        """Give this caller a separate handle to close at the end of its own work."""
        lease = current_resource_lease() if not host_lifetime and active_task_resources() else None
        return self._threads(name, workers, lease, identity=object())

    def _threads(
        self,
        name: str,
        workers: int | None,
        lease: ResourceLease | None,
        *,
        identity: object | None = None,
    ) -> ThreadWork:
        width = worker_width(workers)
        key = lease, name, width, identity
        with self._thread_lock:
            if pool := self._thread_pools.get(key):
                if pool.resource is not None:
                    pool.resource.check_owner()
                return pool

            def forget(closed: _ThreadWork) -> None:
                with self._thread_lock:
                    if self._thread_pools.get(key) is closed:
                        self._thread_pools.pop(key)

            pool = _ThreadWork(name, width, forget)
            if lease is not None:
                caller = sys._getframe(2)
                pool.resource = register_task_resource(
                    f"executor:{name}",
                    pool.close,
                    opener=(caller.f_code.co_filename, caller.f_lineno),
                    settle_on_success=pool.close,
                )
            self._thread_pools[key] = pool
            return pool

    def close_work_pools(self, *, deadline: float) -> None:
        """Settle Task work first so its process-held dependencies remain live during drain."""
        with self._thread_lock:
            ordered = sorted(self._thread_pools.items(), key=lambda item: item[0][0] is None)
        for (lease, _name, _width, _identity), pool in ordered:
            try:
                pool.close(deadline=deadline, cancel_pending=lease is not None)
            except TreeNotStopped as error:
                _LOG.warning("%s", error)
                raise

    def open_kept_worker(
        self,
        context: BaseContext,
        *,
        initialize: Callable[..., None],
        arguments: tuple[Any, ...],
        host_lifetime: bool,
    ) -> ProcessPoolExecutor:
        """Open and observe the child owner's kept worker under its granted lifetime."""
        native = open_kept_process(context, initialize=initialize, arguments=arguments)
        return self._register_pool(
            native, name="task-child", host_lifetime=host_lifetime, opener=sys._getframe(1)
        )

    def _register_pool[T](self, pool: T, *, name: str, host_lifetime: bool, opener: FrameType) -> T:
        """Record a native executor made inside the execution or spawn owner."""
        if isinstance(pool, ProcessPoolExecutor) and _process_pool_owner is not None:
            _process_pool_owner(pool, name)
        with _POOL_LOCK:
            _POOLS[pool] = name
        if not host_lifetime and isinstance(pool, (ThreadPoolExecutor, ProcessPoolExecutor)):
            _own_task_executor(pool, name, (opener.f_code.co_filename, opener.f_lineno))
        return pool

    def hand_back_pool(self, pool: Any) -> bool:
        """Release a running Task-owned executor from its Task, so it outlives the Task; False
        when the pool is no Task's."""
        hand_back = vars(pool).pop(_HAND_BACK, None) if hasattr(pool, "__dict__") else None
        if hand_back is None:
            return False
        hand_back()
        return True

    def adopt_pool(self, pool: ProcessPoolExecutor, *, name: str) -> None:
        """Return a kept process from the Host's spares to the current Task."""
        caller = sys._getframe(1)
        _own_task_executor(pool, name, (caller.f_code.co_filename, caller.f_lineno))

    def registered_pool_names(self) -> tuple[str, ...]:
        """Return the names of the pools currently held in this process."""
        with _POOL_LOCK:
            return tuple(sorted(_POOLS.values()))

    @contextmanager
    def loky_stream[T](
        self, calls: Iterable[LokyCall[T]], *, workers: int, name: str
    ) -> Iterator[Iterator[T]]:
        """Yield completed folds while holding only this Task's workers and mappings."""
        from joblib import Parallel, parallel_config  # lazy: only a parallel fold uses joblib

        backend = self._loky_backend(name=name)
        with (
            parallel_config(backend=backend, inner_max_num_threads=1),
            Parallel(
                n_jobs=workers,
                pre_dispatch=workers,
                max_nbytes="64M",
                mmap_mode="r",
                return_as="generator_unordered",
            ) as parallel,
        ):
            with closing(parallel(calls)) as stream:
                yield stream
            backend.completed = True

    def _borrow_loky(self, key: tuple[object, ...]) -> tuple[Any, bool]:
        with self._loky_lock:
            if self._closing or self._loky_borrowed:
                return None, False  # An overlapping Task owns a disposable executor.
            idle = self._idle_loky
            if (
                idle is not None
                and idle.key == key
                and idle.expires > _wall_time()
                and not idle.workers._flags.shutdown
            ):
                self._loky_timer.arm(None)
                self._idle_loky = None
                self._loky_borrowed = True
                return idle.workers, True
            self._close_idle_loky()
            self._loky_borrowed = True
            return None, True

    def _settle_loky(
        self, workers: Any, key: tuple[object, ...], *, primary: bool, completed: bool
    ) -> None:
        with self._loky_lock:
            if primary and completed and not self._closing:
                expires = _wall_time() + timedelta(seconds=_LOKY_IDLE_SECONDS)
                self._idle_loky = _IdleLoky(key, workers, expires)
                try:
                    self._loky_timer.arm(expires)
                except BaseException:
                    self._close_idle_loky()
                    raise
            elif workers is not None:
                _shutdown_loky(workers, kill=not completed)
            if primary:
                self._loky_borrowed = False

    def _queue_loky_expiry(self) -> None:
        with self._loky_lock:
            if (idle := self._idle_loky) is not None:
                if idle.expires <= _wall_time():
                    self._pool.submit(self._expire_loky, idle)
                else:
                    self._loky_timer.arm(idle.expires)

    def _expire_loky(self, idle: _IdleLoky) -> None:
        with self._loky_lock:
            if self._idle_loky is idle:
                try:
                    self._close_idle_loky()
                except Exception:
                    _LOG.exception("The idle fold executor did not shut down")

    def _close_idle_loky(self, *, deadline: float | None = None) -> None:
        if (idle := self._idle_loky) is not None:
            self._loky_timer.arm(None)
            _shutdown_loky(idle.workers, kill=False, deadline=deadline)
            self._idle_loky = None

    def close_idle_loky(self, *, deadline: float | None = None) -> None:
        """Close this Host's idle fold executor after its active Tasks have stopped."""
        timeout = -1.0 if deadline is None else max(0.0, deadline - monotonic())
        if not self._loky_lock.acquire(timeout=timeout):
            raise TreeNotStopped("spawn.tree_not_stopped: idle fold executor owner still busy")
        try:
            self._close_idle_loky(deadline=deadline)
        finally:
            self._loky_lock.release()

    def _loky_backend(self, *, name: str) -> Any:
        from joblib._memmapping_reducer import (  # lazy: only the fold pool maps arrays
            TemporaryResourcesManager,
            get_memmapping_reducers,
        )
        from joblib.externals.loky import (  # lazy: the fold executor starts on demand
            ProcessPoolExecutor as LokyExecutor,
        )

        if TYPE_CHECKING:
            # The installed backend has no stubs. Declare the extension points used here.
            class LokyBackend:
                backend_kwargs: dict[str, Any]
                parallel: Any

                def configure(self, n_jobs: int = 1, parallel: Any = None, **settings: Any) -> int:
                    raise NotImplementedError

                def effective_n_jobs(self, n_jobs: int) -> int:
                    raise NotImplementedError

                def _prepare_worker_env(self, n_jobs: int) -> dict[str, str]:
                    raise NotImplementedError

                def reset_batch_stats(self) -> None:
                    raise NotImplementedError
        else:
            from joblib._parallel_backends import LokyBackend  # lazy: parallel folds only

        owner = self

        class TaskLokyBackend(LokyBackend):
            _workers: Any = None
            _resource: TaskResource | None = None
            _remove_interrupt: Callable[[], None] | None = None
            _interrupted = False
            _primary = False
            _key: tuple[object, ...] = ()
            completed = False

            def configure(
                self,
                n_jobs: int = 1,
                parallel: Any = None,
                temp_folder: str | None = None,
                **settings: Any,
            ) -> int:
                n_jobs = self.effective_n_jobs(n_jobs)
                if n_jobs == 1:
                    return super().configure(n_jobs=n_jobs, parallel=parallel)
                if reason := stop_reason():
                    raise ExecutionStopped(reason)
                temp_folder = temp_folder or process_config().get("JOBLIB_TEMP_FOLDER")
                env = self._prepare_worker_env(n_jobs=n_jobs)
                self._key = (name, n_jobs, temp_folder, tuple(sorted(env.items())))
                workers, self._primary = owner._borrow_loky(self._key)
                try:
                    if workers is None:
                        manager = TemporaryResourcesManager(temp_folder, context_id=parallel._id)
                        job, result = get_memmapping_reducers(
                            unlink_on_gc_collect=True,
                            temp_folder_resolver=manager.resolve_temp_folder_name,
                            **(self.backend_kwargs | settings),
                        )
                        workers = owner._register_pool(
                            LokyExecutor(
                                max_workers=n_jobs,
                                timeout=_LOKY_IDLE_SECONDS,
                                env=env,
                                # Each fold worker runs below the person's foreground work.
                                initializer=lower_worker_priority,
                                job_reducers=job,
                                result_reducers=result,
                            ),
                            name=name,
                            host_lifetime=True,
                            opener=sys._getframe(),
                        )
                        # Parallel's feeder selects its memmap directory during reduction.
                        workers._temp_folder_manager = manager
                    else:
                        workers._temp_folder_manager.register_new_context(parallel._id)
                except BaseException:
                    owner._settle_loky(workers, self._key, primary=self._primary, completed=False)
                    raise
                self._workers = workers
                self.parallel = parallel
                self._resource = register_task_resource(
                    "process-pool:" + name,
                    self._close,
                    settle_on_success=self._return,
                    transfer_after_receipt=self._primary,
                )
                try:
                    self._remove_interrupt = interrupt_on_execution_stop(self._interrupt)
                    if reason := stop_reason():
                        raise ExecutionStopped(reason)
                except BaseException:
                    self.abort_everything(ensure_ready=False)
                    raise
                return n_jobs

            def _interrupt(self) -> None:
                self._interrupted = True
                _signal_loky_shutdown(self._workers, kill=True)

            def _close(self) -> None:
                self._settle(completed=False)

            def _return(self) -> None:
                self._settle(
                    completed=self.completed and not self._interrupted and stop_reason() is None
                )

            def _settle(self, *, completed: bool) -> None:
                if self._remove_interrupt is not None:
                    self._remove_interrupt()
                    self._remove_interrupt = None
                owner._settle_loky(
                    self._workers,
                    self._key,
                    primary=self._primary,
                    completed=completed and not self._interrupted,
                )
                self._workers = None

            def terminate(self) -> None:
                self.reset_batch_stats()
                if self._workers is None:
                    return
                if self.completed and not self._interrupted and stop_reason() is None:
                    try:
                        self._workers._temp_folder_manager._clean_temporary_resources(
                            context_id=self.parallel._id, allow_non_empty=True
                        )
                    except BaseException:
                        self.abort_everything(ensure_ready=False)
                        raise
                    if self._resource is None:
                        self._return()
                elif self._resource is None:
                    self._close()
                else:
                    self._resource.close()

            def abort_everything(self, ensure_ready: bool = True) -> None:
                # A failed managed call will leave its Parallel context before it can run again.
                self._interrupted = True
                self.terminate()

        return TaskLokyBackend()

    def submit[T](
        self, action: Callable[[], T], *, lane: ExecutionLane = "background"
    ) -> Future[T]:
        """Queue independent work with its own context and return its completion."""
        future: Future[T] = Future()
        context = Context()

        def run() -> None:
            if future.set_running_or_notify_cancel():
                try:
                    result = context.run(action)
                except BaseException as error:
                    future.set_exception(error)
                else:
                    future.set_result(result)

        with self._condition:
            if self._closing:
                raise RuntimeError("the execution pool is closed")
            self._pending[lane].append(run)
            self._start_ready()
        return future

    def grow(self, width: int) -> None:
        """Admit an additional running place supplied by the Host."""
        with self._condition:
            self._width = max(self._width, width)
            self._start_ready()

    def _start_ready(self) -> None:
        """Give the next free place to interactive work, FIFO within each lane."""
        interactive = self._pending["interactive"]
        background = self._pending["background"]
        while self._running < self._width and (queue := interactive or background):
            self._running += 1
            self._pool.submit(self._drive, queue.popleft())

    def _drive(self, action: Callable[[], None]) -> None:
        self._local.running = True
        try:
            action()
        finally:
            self._local.running = False
            with self._condition:
                self._running -= 1
                self._start_ready()
                self._condition.notify_all()

    @contextmanager
    def running(
        self,
        execution_id: UUID,
        timeout: float | None,
        heartbeat: ExecutionHeartbeat,
        *,
        publication_check: PublicationCheck | None = None,
    ) -> Iterator[None]:
        """Apply the per-execution deadline and settle the heartbeat on exit."""
        stop = heartbeat.stop

        # A failed beat waits no longer than its interval: a Task with none for 30 s reads as
        # stopped (`STALE_HEARTBEAT_SECONDS`).
        beat = Loop(
            heartbeat.name,
            first=heartbeat.interval,
            longest=heartbeat.interval,
            stopped=stop.is_set,
        )

        def pulse() -> None:
            sequence = 1
            with beat:
                heartbeat.emit(sequence)
            while not stop.wait(heartbeat.interval):
                sequence += 1
                with beat:
                    heartbeat.emit(sequence)

        if timeout is None:
            timeout = _DEFAULT_EXECUTION_TIMEOUT_SECONDS
        with execution_cancellation(execution_id, timeout, publication_check=publication_check):
            watcher = Thread(target=pulse, name=heartbeat.name, daemon=True)
            watcher.start()
            try:
                yield
            finally:
                stop.set()
                watcher.join(timeout=max(heartbeat.interval * 2, 1.0))
                if watcher.is_alive():
                    failure = TreeNotStopped(
                        f"spawn.tree_not_stopped: heartbeat for {execution_id}"
                    )
                    if (error := sys.exception()) is not None:
                        error.add_note(str(failure))
                    else:
                        raise failure

    def cancel(self, execution_id: UUID | None) -> None:
        """Stop the matching live execution."""
        cancel_execution(execution_id)

    def close(self, *, deadline: float | None = None) -> None:
        """Drain admitted work and join the Host's workers."""
        if getattr(self._local, "running", False):
            raise RuntimeError("a worker cannot close its execution pool")

        def remaining() -> float | None:
            return None if deadline is None else max(0.0, deadline - monotonic())

        left = remaining()
        if not self._condition.acquire(timeout=-1.0 if left is None else left):
            raise TreeNotStopped("spawn.tree_not_stopped: execution pool owner still busy")
        try:
            self._closing = True
            if not self._condition.wait_for(lambda: self._running == 0, timeout=remaining()):
                raise TreeNotStopped("spawn.tree_not_stopped: execution pool still running")
        finally:
            self._condition.release()
        self.close_idle_loky(deadline=deadline)
        if deadline is None:
            self._pool.shutdown()
            return
        self._pool.shutdown(wait=False)
        for thread in self._pool._threads:
            thread.join(remaining())
            if thread.is_alive():
                raise TreeNotStopped("spawn.tree_not_stopped: execution pool worker still running")


_PROCESS_LOCK = Lock()
_PROCESS: ExecutionPool | None = None


def _signal_loky_shutdown(workers: Any, *, kill: bool) -> None:
    """Wake Loky's manager without discarding the thread handle needed to join it."""
    workers._flags.flag_as_shutting_down(kill)
    if (wakeup := workers._executor_manager_thread_wakeup) is not None:
        wakeup.wakeup()


def _shutdown_loky(workers: Any, *, kill: bool, deadline: float | None = None) -> None:
    manager_thread = workers._executor_manager_thread
    _signal_loky_shutdown(workers, kill=kill)
    if manager_thread is not None:
        remaining = REAP_TIMEOUT if deadline is None else max(0.0, deadline - monotonic())
        manager_thread.join(timeout=min(REAP_TIMEOUT, remaining))
        if manager_thread.is_alive():
            raise TreeNotStopped("spawn.tree_not_stopped: fold executor manager still running")
    workers.shutdown(wait=True, kill_workers=kill)
    workers._temp_folder_manager._clean_temporary_resources(force=kill, allow_non_empty=True)


def _own_task_executor(
    pool: ThreadPoolExecutor | ProcessPoolExecutor, name: str, opener: tuple[str, int]
) -> None:
    native: Any = pool
    submit, shutdown = pool.submit, pool.shutdown
    own = {name: vars(native)[name] for name in ("submit", "shutdown") if name in vars(native)}
    retiring = None
    resource: TaskResource | None = None

    def end(*, wait: bool = True, cancel_futures: bool = False) -> None:
        nonlocal retiring
        deadline = stop_deadline() if wait and isinstance(pool, ProcessPoolExecutor) else None
        if not wait or deadline is not None:
            # ProcessPoolExecutor clears the manager handle even on an asynchronous shutdown.
            retiring = getattr(native, "_executor_manager_thread", None) or retiring
        shutdown(wait=wait and deadline is None, cancel_futures=cancel_futures)
        if not wait:
            native.shutdown, native.submit = end, guarded
            return
        if retiring is not None:
            remaining = REAP_TIMEOUT if deadline is None else max(0.0, deadline - monotonic())
            retiring.join(timeout=remaining)
            if retiring.is_alive():
                raise TreeNotStopped("spawn.tree_not_stopped: executor manager still running")
            retiring = None
        if resource is not None:
            resource.release()
            vars(native).pop("shutdown", None)
            vars(native).pop(_HAND_BACK, None)
            native.submit = closed

    def guarded[T](call: Callable[..., T], /, *args: Any, **kwargs: Any) -> Future[T]:
        assert resource is not None
        resource.check_owner()
        if isinstance(pool, ThreadPoolExecutor):
            return submit(carry_resource_lease(partial(call, *args, **kwargs)))
        return submit(call, *args, **kwargs)

    def closed(*_args: Any, **_kwargs: Any) -> None:
        assert resource is not None
        resource.check_owner()

    def hand_back() -> None:
        assert resource is not None
        resource.release()
        for method in ("submit", "shutdown"):
            vars(native).pop(method, None)
        vars(native).update(own)

    resource = register_task_resource(
        ("process-pool:" if isinstance(pool, ProcessPoolExecutor) else "executor:") + name,
        end,
        opener=opener,
    )
    if resource is not None:
        native.shutdown, native.submit = end, guarded
        vars(native)[_HAND_BACK] = hand_back


def process_execution() -> ExecutionPool:
    """Return the process lifetime execution owner without starting idle threads."""
    global _PROCESS
    with _PROCESS_LOCK:
        if _PROCESS is None:
            _PROCESS = ExecutionPool()
        return _PROCESS


def execution_port() -> ExecutionPort:
    """Expose the process owner's Task lifecycle to its domain callers."""
    return process_execution()
