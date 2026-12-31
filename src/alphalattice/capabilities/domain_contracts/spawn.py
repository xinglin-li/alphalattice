"""Bind kernel child execution to the product's environment and process observations."""

from __future__ import annotations

import multiprocessing
import multiprocessing.util
import os
import pickle
import subprocess
import sys
import tempfile
import warnings
from collections.abc import Callable
from concurrent.futures import Future, ProcessPoolExecutor
from contextlib import AbstractContextManager, nullcontext, suppress
from multiprocessing.connection import Connection
from pathlib import Path
from threading import Lock
from typing import Any, Literal, overload

import psutil

from alphalattice.capabilities.domain_contracts.runtime_resources import runtime_json
from alphalattice.kernel.config import Change, declare
from alphalattice.kernel.config import current as process_config
from alphalattice.kernel.execution import (
    ExecutionStopped,
    child_process,
    install_process_pool_owner,
    interrupt_on_execution_stop,
    stop_reason,
)
from alphalattice.kernel.resources import bound_native_threads, native_thread_settings

DEFAULT_TIMEOUT = child_process.DEFAULT_TIMEOUT
REAP_TIMEOUT = child_process.REAP_TIMEOUT
TreeNotStopped = child_process.TreeNotStopped
TreeMemoryLimit = child_process.TreeMemoryLimit
held_memory = child_process.held_memory
reserve_host_tree_memory = child_process.reserve_host_tree_memory
host_tree_memory = child_process.host_tree_memory
held_within = child_process.held_within
TreeMemory = child_process.TreeMemory
TreeReading = child_process.TreeReading
TreeReservation = child_process.TreeReservation
lower_worker_priority = child_process.lower_worker_priority
_worker_host: int | None = None
_warnings_log: Path | None = None
"""Where this Host's library warnings go (`route_warnings`); its pool workers are told it."""


def route_warnings(routing: bool = True) -> Path | None:
    """Send an attached Host's library warnings (Python's `warnings`: DuckDB's and numpy's
    notices among them) to its own log, never the person's terminal, and tell each pool worker
    it starts to send theirs there too. The log is a temporary `alphalattice-host-*.log`, as a
    detached Host's is; its stop line names it. Called with False as the Host ends, it gives
    the process its own warnings display back."""
    global _warnings_log, _shown
    if not routing:
        if _shown is not None:
            warnings.showwarning = _shown
        _warnings_log = _shown = None
        return None
    descriptor, name = tempfile.mkstemp(prefix="alphalattice-host-", suffix=".log")
    os.close(descriptor)
    _warnings_log, _shown = Path(name), warnings.showwarning
    _show_warnings_in(_warnings_log)
    return _warnings_log


_shown: Callable[..., None] | None = None
"""The process's own warnings display while its Host routes them, given back as it ends."""


def _show_warnings_in(log: Path) -> None:
    """Append each warning this process shows to `log`, a line at a time."""

    def show(
        message: Warning | str,
        category: type[Warning],
        filename: str,
        lineno: int,
        file: Any = None,
        line: str | None = None,
    ) -> None:
        del file
        try:
            with log.open("a", encoding="utf-8") as stream:
                stream.write(warnings.formatwarning(message, category, filename, lineno, line))
        except OSError:
            pass  # a removed log loses the warning, never the work

    warnings.showwarning = show


def tree_memory(kind: str, leased: int | None = None) -> child_process.TreeMemory:
    """Bind a registered tree budget. A leased tree enforces its caller's cap.
    A reference observes the serving owner's limit, leaving the breach receipt and stop to it."""
    rows = runtime_json("config/registries/process-budgets.json")["kinds"]
    if kind not in rows:
        raise ValueError(f"spawn.process_kind_unknown: {kind}")
    owner = rows[kind].get("budget_ref", kind)
    budget = rows.get(owner, {}).get("tree_memory_bytes")
    if (budget == "lease") != (leased is not None):
        raise ValueError(f"spawn.tree_memory_lease_mismatch: {kind}")
    if budget == "lease":
        budget = leased
    if budget == "undeclared" and owner == kind:
        budget = None
    elif type(budget) is not int or budget <= 0:
        raise ValueError(f"spawn.tree_memory_budget_invalid: {kind}")
    if owner != kind:
        mode = "observe"
    else:
        mode = "enforce" if leased is not None else process_config().settings.process_memory_mode
    return child_process.TreeMemory(kind, budget, mode)


def tree_budget(kind: str) -> int:
    """The bytes a kind's own tree is registered to hold."""
    budget = tree_memory(kind).budget_bytes
    if budget is None:
        raise ValueError(f"spawn.tree_memory_budget_invalid: {kind}")
    return budget


def kept_worker_bytes() -> int:
    """One kept worker's bytes, as registered beside the Host tree's budget
    (config/registries/process-budgets.json)."""
    return _host_worker_admission()[1]


def kept_worker_room(held: int) -> int:
    """How many kept workers fit beside the `held` bytes of the Host's tree: what its registered
    admission ceiling leaves, at one worker's registered bytes."""
    ceiling, each = _host_worker_admission()
    return max(0, ceiling - held) // each


def _host_worker_admission() -> tuple[int, int]:
    host = runtime_json("config/registries/process-budgets.json")["kinds"]["host"]
    ceiling, each = host.get("worker_admission_bytes"), host.get("kept_worker_bytes")
    if type(ceiling) is not int or type(each) is not int or ceiling <= 0 or each <= 0:
        raise ValueError("spawn.tree_memory_budget_invalid: host")
    return ceiling, each


def current_tree(
    kind: str, *, ended: Path | None = None, host_instance: str | None = None
) -> AbstractContextManager[None]:
    """Keep the installed process in its own registered tree for its real lifetime."""
    memory = tree_memory(kind)
    if ended is not None:
        fields = {"pid": str(os.getpid())}
        if host_instance is not None:
            fields["instance"] = host_instance
        memory.ended = (ended, fields)
    return child_process.current_tree(psutil, memory)


def _start_pool_worker(
    kind: str,
    initialize: Callable[..., None] | bytes | None,
    arguments: tuple[Any, ...],
    operator_limits: dict[str, str | None],
    warnings_log: Path | None = None,
    release: Connection | None = None,
    host_pid: int | None = None,
) -> None:
    global _worker_host
    _worker_host = host_pid
    if warnings_log is not None:
        _show_warnings_in(warnings_log)
    if release is not None:
        with release:
            if not release.poll(REAP_TIMEOUT) or release.recv_bytes() != b"1":
                raise OSError("spawn.worker_tree_admission_unproved")
    elif sys.platform == "win32" and multiprocessing.parent_process() is not None:
        owner = current_tree(kind)
        owner.__enter__()
        multiprocessing.util.Finalize(
            None,
            owner.__exit__,
            args=(None, None, None),
            exitpriority=10,
        )
    declare(Change("worker-operator-thread-settings", operator_limits))
    callback: Callable[..., None] | None
    if isinstance(initialize, bytes):
        # The parent sealed its own initializer and arguments. Delay importing
        # the causal implementation until this worker has its one-core slice.
        bound_native_threads(1)
        callback, arguments = pickle.loads(initialize)
    else:
        callback = initialize
    if callback is not None:
        callback(*arguments)


def worker_host_pid() -> int | None:
    """Keep a pool worker's Host identity across its private Linux guardian."""
    parent = multiprocessing.parent_process()
    return _worker_host if _worker_host is not None else (parent.pid if parent else None)


def _own_process_pool(pool: ProcessPoolExecutor, name: str) -> None:
    kind = {"task-child": "kept_worker", "causal-derivation": "causal_derivation_worker"}.get(name)
    if kind is None:
        return
    native: Any = pool
    initialize, arguments = native._initializer, native._initargs
    if name == "causal-derivation":
        initialize, arguments = pickle.dumps((initialize, arguments)), ()
    native._initargs = (kind, initialize, arguments, native_thread_settings(), _warnings_log)
    native._initializer = _start_pool_worker
    if sys.platform != "win32":
        child_process.own_pool_trees(pool, psutil, tree_memory(kind))
    else:
        child_process.label_windows_pool_workers(pool, kind)
    admission = Lock()
    submit, shutdown = pool.submit, pool.shutdown

    def stop() -> None:
        with admission:
            stop_pool(pool)

    release = interrupt_on_execution_stop(stop) if name == "causal-derivation" else None

    def submit_owned[T](call: Callable[..., T], /, *args: Any, **kwargs: Any) -> Future[T]:
        with admission:
            if (reason := stop_reason()) is not None:
                raise ExecutionStopped(reason)
            return submit(call, *args, **kwargs)

    def close_trees() -> None:
        with admission:
            child_process.close_pool_trees(pool)
            # These wrappers close over the executor. Drop them once its owners have settled.
            if native._shutdown_thread:
                for wrapper in ("shutdown", "submit", "_spawn_process"):
                    vars(native).pop(wrapper, None)

    def shutdown_owned(*, wait: bool = True, cancel_futures: bool = False) -> None:
        failure: BaseException | None = None
        try:
            wait_for_tree = sys.platform != "win32" and not child_process.pool_trees_stopped(pool)
            shutdown(wait=wait or wait_for_tree, cancel_futures=cancel_futures)
        except BaseException as error:
            failure = error
        for cleanup in (release, close_trees):
            if cleanup is None:
                continue
            try:
                cleanup()
            except BaseException as error:
                if failure is None:
                    failure = error
                else:
                    failure.add_note(f"Closing an owned process pool: {error}")
        if failure is not None:
            raise failure

    if name == "causal-derivation":
        native.submit = submit_owned
    native.shutdown = shutdown_owned


install_process_pool_owner(_own_process_pool)


def _default_environment() -> dict[str, str]:
    env = process_config().child_environment()
    # Only an explicitly supplied environment may carry the person's data root.
    env.pop("ALPHALATTICE_DATA_ROOT", None)
    return env


def attached(
    args: list[str],
    *,
    env: dict[str, str],
    job_factory: Any,
    process_kind: str | None = None,
) -> int:
    """Serve an attached Host with its caller's streams and owned lifetime."""
    return child_process.attached(
        args,
        env=env,
        job_factory=job_factory,
        processes=psutil,
        default_environment=_default_environment,
        memory=None if process_kind is None else tree_memory(process_kind),
    )


def ambient_job_probe(args: list[str], *, creationflags: int) -> subprocess.CompletedProcess[str]:
    """Run the leaf Job probe hidden and bounded without changing its Job membership."""
    return child_process.ambient_job_probe(
        args, creationflags=creationflags, env=_default_environment()
    )


def detached(
    args: list[str],
    *,
    log: Any,
    env: dict[str, str],
    inherit: int | None = None,
    held: bool = False,
) -> subprocess.Popen[bytes]:
    """Start a workspace-owned Host outside the launching turn's process group; it inherits the
    one descriptor ``inherit`` names (`descriptor_name`) besides its standard streams. A
    ``held`` start stays in its caller's Windows Job (`child_process.detached`)."""
    return child_process.detached(
        args, log=log, env=env, processes=psutil, inherit=inherit, held=held
    )


def sandboxed_token() -> bool:
    """Whether this Windows process holds an agent sandbox's token
    (`child_process.sandboxed_token`)."""
    return child_process.sandboxed_token()


def token_reading() -> dict[str, Any] | None:
    """This Windows process's own token: restricted, AppContainer and integrity RID
    (`child_process.token_reading`)."""
    return child_process.token_reading()


def descriptor_name(descriptor: int) -> str:
    """How a detached child names the descriptor it inherited (`inherited`)."""
    return child_process.descriptor_name(descriptor)


def inherited(name: str, flags: int) -> int:
    """The descriptor this process's parent handed it by name, kept from its own children."""
    return child_process.inherited(name, flags)


def stop_tree(
    pid: int, *, stop_root: Callable[[], object] | None = None, root: psutil.Process | None = None
) -> None:
    """Stop a process and its descendants, children first; an owner holding the root's handle
    passes its stop as ``stop_root`` and reaps the root itself. A caller that proved the root
    passes its handle as ``root``; one no longer running is refused (`psutil.NoSuchProcess`)."""
    child_process.stop_tree(pid, processes=psutil, stop_root=stop_root, root=root)


def end_served_children(*, deadline: float) -> list[int]:
    """End the serving Host's child tree by a deadline through the tree's owner, children first,
    and name the processes it held: what a stop past its bound leaves no longer outlives it.
    Empty when this process serves no Host tree (an in-process session owns no processes), and
    refused by name when its census fails or a member survives its kill."""
    return child_process.end_current_tree(deadline=deadline)


def stop_pool(pool: Any, *, deadline: float | None = None) -> None:
    """Stop the trees of a process pool whose caller owns its shutdown."""
    child_process.stop_pool(pool, processes=psutil, deadline=deadline)


def process_fields(process: psutil.Process, fields: tuple[str, ...]) -> dict[str, Any]:
    """Keep any readable fields, even when a process refuses part of the observation."""
    try:
        observed: dict[str, Any] = process.as_dict(fields)
    except (SystemError, psutil.Error):
        observed = dict.fromkeys(fields)
        if len(fields) > 1:
            for field in fields:
                with suppress(SystemError, psutil.Error):
                    observed[field] = process.as_dict((field,))[field]
    return observed


def reap_detached_sessions() -> AbstractContextManager[Callable[[int], None]]:
    """Reap Linux descendants owned by this dedicated launcher."""
    return child_process.reap_detached_sessions(processes=psutil)


@overload
def run(args: Any, *, text: Literal[True], **kwargs: Any) -> child_process.TreeRun[str]: ...


@overload
def run(args: Any, *, encoding: str, **kwargs: Any) -> child_process.TreeRun[str]: ...


@overload
def run(args: Any, **kwargs: Any) -> child_process.TreeRun[bytes]: ...


def run(
    args: Any,
    *,
    timeout: float = DEFAULT_TIMEOUT,
    input: Any = None,
    capture_output: bool = False,
    check: bool = False,
    process_kind: str | None = None,
    leased_memory: int | None = None,
    parent_bound: bool = False,
    **kwargs: Any,
) -> child_process.TreeRun[Any]:
    """Run one child until it exits or its finite deadline ends its tree; a kind leased its
    memory names the lease's bytes. A kind's run hands back its tree's peak and its source."""
    owner = child_process.parent_channel(args, kwargs) if parent_bound else nullcontext(args)
    with owner as command:
        return child_process.run(
            psutil,
            _default_environment,
            command,
            timeout=timeout,
            input=input,
            capture_output=capture_output,
            check=check,
            memory=None if process_kind is None else tree_memory(process_kind, leased_memory),
            **kwargs,
        )


class InteractiveSession(child_process.InteractiveSession):
    """Own a bounded multi-turn child with the product's process observations."""

    def __init__(
        self,
        *,
        timeout: float,
        stop_scope: str,
        affinity: int | None = None,
        priority: int | None = None,
        exit_code: int = 1,
        process_kind: str | None = None,
        leased_memory: int | None = None,
        active_processes: int | None = None,
    ) -> None:
        """Set the finite per-turn bound and whether teardown owns a tree or its root; a kind
        leased its memory names the lease's bytes, as `run` does."""
        super().__init__(
            processes=psutil,
            default_environment=_default_environment,
            timeout=timeout,
            stop_scope=stop_scope,
            affinity=affinity,
            priority=priority,
            exit_code=exit_code,
            memory=None if process_kind is None else tree_memory(process_kind, leased_memory),
            active_processes=active_processes,
        )


def run_root(
    args: Any, *, timeout: float, check: bool = False, **kwargs: Any
) -> subprocess.CompletedProcess[Any]:
    """Bound a normal-Host launcher while leaving its ready Host outside its root scope."""
    return child_process.run_root(
        psutil, _default_environment, args, timeout=timeout, check=check, **kwargs
    )


@overload
def check_output(args: Any, *, text: Literal[True], **kwargs: Any) -> str: ...


@overload
def check_output(args: Any, **kwargs: Any) -> bytes: ...


def check_output(args: Any, **kwargs: Any) -> Any:
    """Return a bounded child's output, refusing its nonzero exit."""
    return run(args, stdout=subprocess.PIPE, check=True, **kwargs).stdout


class ChildJob(child_process.ChildJob):
    """Create a kernel Job for the product's process owner."""

    def __init__(
        self,
        *,
        affinity: int | None = None,
        priority: int | None = None,
        memory: child_process.TreeMemory | None = None,
    ) -> None:
        """Create this parent's Job with its caller's optional affinity and priority."""
        super().__init__(affinity=affinity, priority=priority, memory=memory)
