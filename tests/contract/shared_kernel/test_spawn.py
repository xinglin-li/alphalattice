"""The process owner gives real children bounded, isolated streams and lifetimes."""

import ctypes
import gc
import importlib.util
import itertools
import json
import logging
import multiprocessing
import os
import pickle
import subprocess
import sys
import threading
import time
import weakref
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor, wait
from concurrent.futures.process import BrokenProcessPool
from contextlib import nullcontext, suppress
from functools import partial
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import psutil
import pytest

from alphalattice.capabilities.domain_contracts.waits import wait_until
from alphalattice.kernel.config import Change, override
from alphalattice.kernel.execution import (
    CANCELLED,
    ExecutionStopped,
    cancel_execution,
    execution_cancellation,
    linux_scope,
    process_execution,
    stop_deadline,
    stop_reason,
)
from alphalattice.kernel.execution import pool as execution_pool
from alphalattice.kernel.execution import spawn as execution_spawn
from alphalattice.kernel.execution.pool import ExecutionPool
from alphalattice.kernel.resources import (
    ResourceAmounts,
    ResourceLease,
    ResourceLeftOpen,
    current_resource_lease,
    finish_task_resources,
    task_resource_lifetime,
    use_resource_lease,
)
from tests._support.module_view import module_view
from tests._support.process_end import process_end

TEST_SOURCE = "src/alphalattice/capabilities/domain_contracts/spawn.py"


def _check_provider_unwind(owner: ExecutionPool) -> None:
    """A failed transport unwinds a full Daily fetch chunk under the accepted Task stop."""
    execution_id = uuid4()
    task = ResourceLease(execution_id, ResourceAmounts(workers=4))
    occupied = threading.Barrier(5)
    release_running = threading.Event()
    started: list[int] = []

    def fetch_listing(listing: int) -> str | None:
        started.append(listing)
        if listing >= 4:
            return "queued fetch started"
        occupied.wait(timeout=5)
        if listing == 0:
            raise ConnectionError("fixture provider failure")
        assert release_running.wait(timeout=5)
        return stop_reason()

    with (
        use_resource_lease(task),
        task_resource_lifetime(strict=True),
        execution_cancellation(execution_id),
    ):
        workers = owner.task_pool("universe-refresh-failure", workers=4)
        futures = [workers.submit(fetch_listing, listing) for listing in range(25)]
        running, queued = futures[:4], futures[4:]

        # The failing Future can report its error while its worker is occupied at completion.
        # Release all four workers as soon as the owner has cancelled every queued fetch.
        running[0].add_done_callback(lambda _: release_running.wait(timeout=5))

        def settled(_future: object) -> None:
            if all(future.cancelled() for future in queued):
                release_running.set()

        for future in queued:
            future.add_done_callback(settled)
        try:
            occupied.wait(timeout=5)
            with pytest.raises(ConnectionError, match="fixture provider failure"):
                running[0].result(timeout=5)
            cancel_execution(execution_id)
            deadline = stop_deadline()
            assert deadline is not None
            workers.cancel_batch(futures)
            assert time.monotonic() <= deadline
            assert sorted(started) == [0, 1, 2, 3]
            assert all(future.cancelled() for future in queued)
            assert [future.result(timeout=1) for future in running[1:]] == [CANCELLED] * 3
            assert "universe-refresh-failure" not in owner.registered_pool_names()
            finish_task_resources()
        finally:
            release_running.set()
            workers.close()


def _check_stop_while_joining(owner: ExecutionPool, monkeypatch: pytest.MonkeyPatch) -> None:
    """A Stop during a failed provider's unwind shortens the pending download's join."""
    execution_id = uuid4()
    lease = ResourceLease(execution_id, ResourceAmounts(workers=2))
    entered, release = threading.Event(), threading.Event()

    def observe_deadline() -> float | None:
        deadline = stop_deadline()
        if deadline is not None:
            release.set()
        return deadline

    def fetch() -> str | None:
        worker = threading.current_thread()
        join = worker.join

        def stop_during_join(timeout: float | None = None) -> None:
            cancel_execution(execution_id)
            join(timeout)

        monkeypatch.setattr(worker, "join", stop_during_join)
        entered.set()
        release.wait(timeout=2)
        return stop_reason()

    def fail() -> None:
        raise ConnectionError("deferred provider error")

    with (
        use_resource_lease(lease),
        task_resource_lifetime(strict=True),
        execution_cancellation(execution_id),
    ):
        monkeypatch.setattr(execution_pool, "stop_deadline", observe_deadline)
        workers = owner.task_pool("stop-during-unwind", workers=2)
        running, failed = workers.submit(fetch), workers.submit(fail)
        try:
            assert entered.wait(timeout=3)
            with pytest.raises(ConnectionError, match="deferred provider error"):
                failed.result(timeout=3)
            assert stop_deadline() is None
            workers.cancel_batch((running, failed))
            deadline = stop_deadline()
            assert deadline is not None and time.monotonic() <= deadline
            assert running.result(timeout=0) == CANCELLED
            assert "stop-during-unwind" not in owner.registered_pool_names()
            finish_task_resources()
        finally:
            release.set()
            workers.close()


@pytest.mark.proves("execution.registered_pools_keep_their_workers")
def test_registered_pools_keep_their_workers(monkeypatch: pytest.MonkeyPatch) -> None:
    """Register both pools and close the first without stopping the second's worker; a Task's
    pool, once ended or handed back, is kept by nothing the execution owner holds."""
    owner = process_execution()
    _check_provider_unwind(owner)
    with monkeypatch.context() as patch:
        _check_stop_while_joining(owner, patch)
    register = partial(owner._register_pool, host_lifetime=False, opener=sys._getframe())
    with (
        register(ThreadPoolExecutor(1), name="first-test-pool") as first,
        register(ThreadPoolExecutor(1), name="second-test-pool") as second,
    ):
        assert first is not second
        assert {"first-test-pool", "second-test-pool"} <= set(owner.registered_pool_names())
        first.shutdown()
        assert second.submit(lambda: 1).result(timeout=1) == 1

    task = ResourceLease(uuid4(), ResourceAmounts(workers=1))
    with use_resource_lease(task), task_resource_lifetime(strict=True):
        with register(ThreadPoolExecutor(1), name="returned") as returned:
            assert returned.submit(lambda: 2).result(timeout=1) == 2
            assert returned.submit(current_resource_lease).result(timeout=1) is task
        handed = register(ThreadPoolExecutor(1), name="handed")
        assert owner.hand_back_pool(handed) and not owner.hand_back_pool(handed)
        leaked = register(ThreadPoolExecutor(1), name="scope-proof")
        with pytest.raises(ResourceLeftOpen, match=r"executor:scope-proof at .*test_spawn\.py:"):
            finish_task_resources()
    other = ResourceLease(uuid4(), task.amounts)
    with (
        use_resource_lease(other),
        task_resource_lifetime(strict=True),
        pytest.raises(ResourceLeftOpen, match=str(task.holder)),
    ):
        leaked.submit(lambda: 3)
    handed.shutdown()
    dropped = [weakref.ref(returned), weakref.ref(handed)]
    del returned, handed
    gc.collect()
    assert [pool() for pool in dropped] == [None, None]

    token = uuid4()
    with (
        use_resource_lease(task),
        task_resource_lifetime(strict=True),
        execution_cancellation(token),
    ):
        task_pool = getattr(owner, "task_pool", None)
        assert task_pool is not None, "the execution owner must open the Task's pool"
        workers = task_pool("teardown-proof", workers=8)
        assert task_pool("teardown-proof", workers=8) is workers
        started, settle = threading.Event(), threading.Event()

        def work() -> str | None:
            assert current_resource_lease() is task
            started.set()
            assert settle.wait(3)
            return stop_reason()

        running = workers.submit(work)
        try:
            assert started.wait(3)
            queued = workers.submit(lambda: 7)
            queued.add_done_callback(lambda _done: settle.set())
            cancel_execution(token)
            with pytest.raises(ExecutionStopped, match=CANCELLED):
                workers.wait_next((running, queued))
            workers.cancel_batch((running, queued))
            finish_task_resources()
        finally:
            settle.set()
        assert queued.cancelled()
        assert wait((queued,), timeout=1).done == {queued}
        assert running.result(timeout=3) == CANCELLED
        with pytest.raises(ResourceLeftOpen, match="teardown-proof"):
            workers.submit(lambda: 0)

    host = ExecutionPool()
    process_threads = getattr(host, "process_threads", None)
    assert process_threads is not None, "the execution owner must hold process pools"
    process_workers = process_threads("host-proof", workers=1)
    assert process_threads("host-proof", workers=1) is process_workers
    entered, release = threading.Event(), threading.Event()

    def unfinished() -> None:
        entered.set()
        assert release.wait(3)

    with use_resource_lease(task), task_resource_lifetime(strict=True):
        task_workers = host.task_pool("host-task-proof", workers=1)
        running = task_workers.submit(unfinished)
        try:
            assert entered.wait(3)
            with pytest.raises(execution_spawn.TreeNotStopped, match="host-task-proof"):
                host.close_work_pools(deadline=time.monotonic())
            with pytest.raises(ResourceLeftOpen, match="host-task-proof"):
                task_workers.submit(lambda: 0)
            assert process_workers.submit(lambda: 9).result(timeout=3) == 9
        finally:
            release.set()
        running.result(timeout=3)
        host.close_work_pools(deadline=time.monotonic() + 3)
        with pytest.raises(ResourceLeftOpen, match="host-proof"):
            process_workers.submit(lambda: 0)
    assert "host-task-proof" not in host.registered_pool_names()
    assert "host-proof" not in host.registered_pool_names()

    background = host.process_threads("latest-proof", workers=1)
    submit_latest = getattr(background, "submit_latest", None)
    assert submit_latest is not None, "the pool owner must coalesce background requests"
    begun, resume = threading.Event(), threading.Event()
    rendered: list[int] = []

    def first_pass() -> None:
        rendered.append(1)
        begun.set()
        assert resume.wait(3)

    submit_latest("same-scope", first_pass)
    try:
        assert begun.wait(3)
        submit_latest("same-scope", lambda: rendered.append(2))
        submit_latest("same-scope", lambda: rendered.append(3))
        submit_latest("another-scope", lambda: rendered.append(4))
    finally:
        resume.set()
    host.close_work_pools(deadline=time.monotonic() + 3)
    assert rendered == [1, 3, 4]


@pytest.mark.proves("domain_contracts.child_processes_are_bounded_and_isolated")
def test_a_pool_stop_refuses_to_retire_an_unsettled_worker() -> None:
    """Both descendant waiting and worker joining use what remains of the accepted bound; an exit
    another joiner reaped first, its exit code unread here, settles the stop."""
    waits = []
    sentinel, running = multiprocessing.Pipe(duplex=False)  # its exit closes the writer
    worker = SimpleNamespace(
        pid=42,
        exitcode=None,
        sentinel=sentinel,
        kill=lambda: None,
        join=lambda *, timeout: waits.append(timeout),
    )
    observations = SimpleNamespace(
        Process=lambda _pid: SimpleNamespace(children=lambda *, recursive: []),
        NoSuchProcess=ProcessLookupError,
        wait_procs=lambda _members, *, timeout: (waits.append(timeout) or [], []),
    )
    with sentinel, running:
        with pytest.raises(execution_spawn.TreeNotStopped, match="worker 42 exceeded its stop"):
            execution_spawn.stop_pool(
                SimpleNamespace(_processes={42: worker}),
                processes=observations,
                deadline=time.monotonic() + 0.25,
            )
        descendant_wait, join_wait = waits
        assert 0 <= join_wait <= descendant_wait <= 0.25
        running.close()  # the worker exits, and the pool's manager thread reaps it first
        execution_spawn.stop_pool(
            SimpleNamespace(_processes={42: worker}),
            processes=observations,
            deadline=time.monotonic() + 0.25,
        )


@pytest.mark.proves("domain_contracts.child_processes_are_bounded_and_isolated")
def test_ambient_job_probe_adds_no_job(monkeypatch, tmp_path):
    """The ambient probe measures the caller's Job without adding its own."""
    from alphalattice.capabilities.domain_contracts import spawn

    calls = []
    monkeypatch.setenv("ALPHALATTICE_DATA_ROOT", str(tmp_path / "person-root"))
    monkeypatch.setattr(execution_spawn.subprocess, "CREATE_NO_WINDOW", 8, raising=False)
    monkeypatch.setattr(
        execution_spawn.subprocess, "run", lambda args, **kwargs: calls.append((args, kwargs))
    )
    monkeypatch.setattr(execution_spawn, "ChildJob", lambda: pytest.fail("probe added a Job"))
    spawn.ambient_job_probe([sys.executable, "probe.py", "--child"], creationflags=16)
    args, options = calls[0]
    assert args[1:] == ["probe.py", "--child"]
    assert options["creationflags"] == 24
    assert options["timeout"] == 60
    assert options["stdin"] == subprocess.DEVNULL
    assert options["capture_output"] is True
    assert options["text"] is True and options["encoding"] == "utf-8"
    assert options["env"]["GIT_TERMINAL_PROMPT"] == "0"
    assert "ALPHALATTICE_DATA_ROOT" not in options["env"]


@pytest.mark.proves("domain_contracts.child_processes_are_bounded_and_isolated")
def test_a_posix_group_is_killed_before_waiting_for_its_members(monkeypatch):
    """The group owner waits for its remaining member after sending the stop signal."""
    from alphalattice.capabilities.domain_contracts import spawn

    events = []

    class Member:
        pid = 456

        def status(self):
            return "running"

    member = Member()
    monkeypatch.setattr(
        execution_spawn.os, "killpg", lambda pid, sig: events.append(("kill", pid)), raising=False
    )
    monkeypatch.setattr(execution_spawn.os, "getpgid", lambda pid: 123, raising=False)
    monkeypatch.setattr(execution_spawn.signal, "SIGKILL", 9, raising=False)

    def members():
        events.append(("scan",))
        return [] if ("kill", 123) in events else [member]

    def wait(members, *, timeout):
        events.append(("wait", members[0].pid))
        return ([], members) if events.count(("wait", 456)) == 1 else (members, [])

    execution_spawn._stop_group(
        123, processes=module_view(psutil, process_iter=members, wait_procs=wait)
    )
    assert events == [("scan",), ("kill", 123), ("scan",), ("wait", 456), ("wait", 456)]

    # A timeout stops the owned group once, even when final cleanup follows.
    stops = []

    class Child:
        pid = 123
        stdin = stdout = stderr = None
        returncode = -9

        def communicate(self, input=None, timeout=None):
            if not stops:
                raise subprocess.TimeoutExpired("child", timeout)
            return b"", b""

        def poll(self):
            return self.returncode

    def stop(pid, sig):
        stops.append(pid)
        if len(stops) > 1:
            raise PermissionError("group no longer belongs to this child")

    monkeypatch.setattr(
        execution_spawn, "sys", SimpleNamespace(platform="linux", executable=sys.executable)
    )
    monkeypatch.setattr(execution_spawn.subprocess, "Popen", lambda *args, **kwargs: Child())
    monkeypatch.setattr(execution_spawn.os, "killpg", stop)
    monkeypatch.setattr(spawn, "psutil", module_view(psutil, process_iter=lambda: []))
    with pytest.raises(subprocess.TimeoutExpired):
        spawn.run([sys.executable, "-c", "pass"], timeout=1)
    assert stops == [123]


@pytest.mark.proves("domain_contracts.child_processes_are_bounded_and_isolated")
@pytest.mark.parametrize("ends", [True, False], ids=["just-ending", "still-running"])
def test_a_group_whose_signal_is_refused_has_ended_or_the_refusal_stands(monkeypatch, ends):
    """macOS refuses the signal once every member has ended and waits to be reaped, a moment
    before the last of them reads as ended. A member that goes on running keeps the refusal."""
    read = iter(["idle", "idle"])

    class Leader:
        pid = 123

        def children(self, *, recursive):
            return []

        def status(self):
            return next(read, psutil.STATUS_ZOMBIE) if ends else "running"

    def refused(pid, sig):
        raise PermissionError(1, "Operation not permitted")

    monkeypatch.setattr(execution_spawn.os, "killpg", refused, raising=False)
    monkeypatch.setattr(execution_spawn.signal, "SIGKILL", 9, raising=False)
    monkeypatch.setattr(execution_spawn, "REAP_TIMEOUT", 5 if ends else 0.02)
    observed = module_view(psutil, process_iter=lambda: [], Process=lambda pid: Leader())

    if ends:
        execution_spawn._stop_group(123, processes=observed)
        assert next(read, None) is None
    else:
        with pytest.raises(PermissionError):
            execution_spawn._stop_group(123, processes=observed)


@pytest.mark.proves("domain_contracts.child_processes_are_bounded_and_isolated")
@pytest.mark.skipif(sys.platform == "win32", reason="a process group is POSIX")
def test_a_child_that_ended_by_itself_is_stopped_and_keeps_its_exit_code():
    """Ended and not yet reaped, its group has nobody left to signal: no failure on any system,
    and its owner still reads what it ended with."""
    child = subprocess.Popen(
        [sys.executable, "-c", "raise SystemExit(3)"],
        stdin=subprocess.DEVNULL,
        start_new_session=True,
    )
    read = psutil.Process(child.pid)
    wait_until(lambda _: read.status() == psutil.STATUS_ZOMBIE, timeout=10, what="its end")

    execution_spawn._stop_group(child.pid, processes=psutil)

    assert child.wait(timeout=5) == 3


def _assert_cancelled_tree_exits(*, parent_returns=False):
    from alphalattice.capabilities.domain_contracts import spawn

    parent = """
import subprocess
import os
import sys
import threading

child = subprocess.Popen(
    [sys.executable, "-c", "import threading; threading.Event().wait(20)"],
    stdin=subprocess.DEVNULL,
    stdout=subprocess.DEVNULL,
    stderr=subprocess.DEVNULL,
    start_new_session=os.name == "posix",
    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
)
print(child.pid, flush=True)
if sys.argv[1] == "live":
    threading.Event().wait(20)
"""
    execution_id = uuid4()
    with (
        execution_cancellation(execution_id),
        spawn.InteractiveSession(timeout=10, stop_scope="tree") as session,
    ):
        child = session.start(
            [sys.executable, "-c", parent, "return" if parent_returns else "live"],
            stdout=subprocess.PIPE,
        )
        assert child.stdout is not None
        descendant = psutil.Process(int(child.stdout.readline()))
        try:
            if os.name == "posix":
                assert os.getsid(descendant.pid) == descendant.pid
            if parent_returns:
                assert child.wait(timeout=5) == 0
            with process_end(descendant.pid) as ended:
                cancel_execution(execution_id)
                # The cancellation, not the test, stops it.
                assert session._finished.wait(timeout=5)
                session.stop()
                assert ended()
            with pytest.raises(ExecutionStopped, match=CANCELLED.replace(".", r"\.")):
                session.check()
        finally:
            with suppress(psutil.NoSuchProcess):
                descendant.kill()
                descendant.wait(timeout=5)


def _leave_pool_descendant(ready):
    context = multiprocessing.get_context("spawn")
    received, published = context.Pipe(duplex=False)
    with received, published:
        child = context.Process(target=_escaped_session, args=(published,))
        child.start()
        published.close()
        if not received.poll(5):
            child.kill()
            child.join(timeout=5)
            raise TimeoutError("fixture descendant did not enter its new session")
        ready.write_text(str(received.recv()), encoding="ascii")
    os._exit(91)


def _escaped_session(published):
    vars(os)["setsid"]()
    with published:
        published.send(os.getpid())
    threading.Event().wait(25)


def _assert_pool_retains_escaped_child(ready):
    from alphalattice.capabilities.domain_contracts import spawn

    execution_id = uuid4()
    with execution_cancellation(execution_id):
        pool = process_execution()._register_pool(
            ProcessPoolExecutor(max_workers=1, mp_context=multiprocessing.get_context("spawn")),
            name="causal-derivation",
            host_lifetime=False,
            opener=sys._getframe(),
        )
        descendant = None
        try:
            future = pool.submit(_leave_pool_descendant, ready)
            with pytest.raises(BrokenProcessPool):
                future.result(timeout=10)
            pid = int(ready.read_text(encoding="ascii"))
            with suppress(psutil.NoSuchProcess):
                descendant = psutil.Process(pid)
            cancel_execution(execution_id)
            spawn.stop_pool(pool)
            if descendant is not None:
                with suppress(psutil.NoSuchProcess):
                    assert descendant.status() == psutil.STATUS_ZOMBIE
        finally:
            pool.shutdown(wait=True, cancel_futures=True)
            if descendant is not None:
                with suppress(psutil.NoSuchProcess):
                    descendant.kill()
                    descendant.wait(timeout=5)


@pytest.mark.proves("domain_contracts.child_processes_are_bounded_and_isolated")
@pytest.mark.parametrize(
    ("budget", "mode", "members", "limit_event", "stops", "report"),
    [
        (100, "observe", (120,), False, False, "spawn.tree_memory_limit"),
        (100, "enforce", (120,), False, True, "spawn.tree_memory_limit"),
        (100, "enforce", (70, 60), False, True, "spawn.tree_memory_limit"),
        (100, "enforce", (70,), False, False, ""),
        (100, "enforce", (97,), True, True, "spawn.tree_memory_limit"),
        (None, "enforce", (120,), False, False, "budget_bytes=undeclared"),
        (None, "cancel", (), False, True, ""),
        (None, "cancel-pool-admission", (), False, True, ""),
        (100, "darwin-aggregate", (70, 60), False, True, ""),
        (100, "linux-aggregate", (70, 60), False, True, ""),
        pytest.param(
            100,
            "host-observer-observe",
            (),
            False,
            False,
            "spawn.host_observer_unavailable",
            marks=pytest.mark.skipif(sys.platform != "linux", reason="Linux Host cgroup observer"),
        ),
        pytest.param(
            100,
            "windows-live-admission",
            (90, 70),
            False,
            False,
            "",
            marks=pytest.mark.skipif(sys.platform != "win32", reason="Windows Job accounting"),
        ),
        pytest.param(
            None,
            "cancel-retired-pool",
            (),
            False,
            True,
            "",
            marks=pytest.mark.skipif(
                sys.platform not in {"darwin", "linux"}, reason="POSIX retired pool ownership"
            ),
        ),
    ],
    ids=(
        "observe",
        "enforce",
        "grandchild",
        "under",
        "native-limit",
        "undeclared",
        "cancel",
        "cancel-pool-admission",
        "darwin-aggregate",
        "linux-aggregate",
        "host-observer-observe",
        "windows-live-admission",
        "cancel-retired-pool",
    ),
)
def test_spawn_judges_one_budget_for_the_whole_tree(
    budget, mode, members, limit_event, stops, report, caplog, tmp_path, monkeypatch
):
    """A tree charge includes all members, and an OS limit event can deny an allocation."""
    if mode == "windows-live-admission":
        _assert_windows_live_admission(budget, members, monkeypatch)
        return
    if mode == "cancel":
        _assert_cancelled_tree_exits()
        if sys.platform in {"win32", "darwin"}:
            _assert_cancelled_tree_exits(parent_returns=True)
        return
    if mode == "cancel-pool-admission":
        from alphalattice.capabilities.domain_contracts import spawn

        execution_id = uuid4()
        with execution_cancellation(execution_id):
            pool = process_execution()._register_pool(
                ProcessPoolExecutor(max_workers=1),
                name="causal-derivation",
                host_lifetime=False,
                opener=sys._getframe(),
            )
            try:
                cancel_execution(execution_id)
                with pytest.raises(ExecutionStopped, match=r"execution\.cancelled"):
                    pool.submit(os.getpid)
                assert not pool._processes
            finally:
                spawn.stop_pool(pool)
                pool.shutdown(wait=True, cancel_futures=True)
        return
    if mode in {"darwin-aggregate", "linux-aggregate"}:
        members_by_pid = dict(enumerate(members, start=1))
        processes = [
            SimpleNamespace(
                pid=pid,
                is_running=lambda: True,
                status=lambda: psutil.STATUS_RUNNING,
                children=lambda *, recursive: (),
            )
            for pid in members_by_pid
        ]
        # Each member is charged its private bytes, read by the one meter.
        monkeypatch.setattr(execution_spawn, "private_bytes", members_by_pid.__getitem__)
        ancestry = SimpleNamespace(
            remember=lambda _members: None,
            members=lambda _candidates: (False, processes),
        )
        watch = object.__new__(execution_spawn._PosixMemoryWatch)
        watch._lock = threading.RLock()
        watch._members = [] if mode == "darwin-aggregate" else processes
        watch.lineage = ancestry if mode == "darwin-aggregate" else None
        watch.processes = psutil
        watch.memory = execution_spawn.TreeMemory("host", budget, "enforce")
        if mode == "linux-aggregate":
            processes[0].children = lambda *, recursive: processes[1:]
            processes[1].children = lambda **_: pytest.fail("repeated the recursive tree scan")
        observed = watch._sample()
        assert observed == sum(members), f"{observed} == {sum(members)}"
        # A live member whose private bytes cannot be read fails the watch; an exited one drops out.
        monkeypatch.setattr(execution_spawn, "private_bytes", lambda pid: None)
        with pytest.raises(OSError, match=r"spawn\.tree_memory_unreadable: pid 1"):
            watch._sample()
        for process in processes:
            process.is_running = lambda: False
        assert watch._sample_owned() == 0
        return
    if mode == "cancel-retired-pool":
        if sys.platform == "linux":

            def unavailable_scope():
                pytest.fail("observe consulted the optional Linux cgroup manager")

            monkeypatch.setattr(execution_spawn, "linux_scope_available", unavailable_scope)
            monkeypatch.setattr(psutil.Process, "children", lambda self, recursive=False: [])
        # The pool's tree observes, whatever the Host's default mode (enforce, for a declared tree)
        with override(
            Change("test-observed-pool", {"ALPHALATTICE_PROCESS_MEMORY_MODE": "observe"})
        ):
            _assert_pool_retains_escaped_child(tmp_path / "descendant")
        return
    if mode == "host-observer-observe":
        observer = MagicMock()
        context = SimpleNamespace(
            Pipe=lambda: (MagicMock(), MagicMock()), Process=lambda **_: observer
        )
        monkeypatch.setattr(execution_spawn, "linux_scope_available", lambda: True)
        monkeypatch.setattr(execution_spawn.multiprocessing, "get_context", lambda _: context)
        memory = execution_spawn.TreeMemory("host", budget, "observe")

        def unavailable(_thread: threading.Thread) -> None:
            raise RuntimeError("fixture process-tree sampler is unavailable")

        monkeypatch.setattr(threading.Thread, "start", unavailable)
        with execution_spawn.current_tree(psutil, memory):
            observer.start.assert_not_called()
            assert f"{report}: kind=host phase=start" in caplog.text
        return
    with caplog.at_level(logging.INFO):
        memory = execution_spawn.TreeMemory("host", budget, mode)
        assert memory.observe(sum(members), limit_event=limit_event) is stops
        memory.finish()
    if report:
        assert report in caplog.text
        assert "kind=host" in caplog.text
        assert f"peak_bytes={sum(members)}" in caplog.text
    else:
        assert "spawn.tree_memory_limit" not in caplog.text
    if stops:
        with pytest.raises(execution_spawn.TreeMemoryLimit, match=r"spawn\.tree_memory_limit"):
            memory.check()
    else:
        memory.check()


@pytest.mark.proves("domain_contracts.child_processes_are_bounded_and_isolated")
@pytest.mark.parametrize(
    ("form", "mode", "reason"),
    [
        ("proved", "enforce", None),
        ("cgroup unavailable", "observe", "no user cgroup manager"),
        ("observer late", "observe", "Host observer not ready in 11 s"),
        ("observer dead", "observe", "Host observer exited with code 1"),
        ("observer refused", "observe", "CalledProcessError: busctl exited 1"),
    ],
    ids=str,
)
def test_a_linux_host_enforces_only_a_proved_admission(form, mode, reason, monkeypatch, tmp_path):
    """An unproved admission starts the Host observing its budget, never refused, and says why;
    an unready observer's own cap is cleared before the Host observes; an inherited one stays."""
    owner, observer = MagicMock(), MagicMock()
    owner.poll.return_value = form != "observer late"
    owner.recv_bytes.side_effect = {
        "proved": [b"ready"],
        "observer dead": EOFError,
        "observer refused": [b"refused CalledProcessError: busctl exited 1"],
    }.get(form)
    observer.is_alive.side_effect = [True, False] if form == "observer late" else None
    observer.is_alive.return_value = False
    observer.exitcode = 1 if form == "observer dead" else 0
    crossed = []  # the Host's memory as spawn pickles it for its observer process

    def process(**spawned):
        crossed.append(pickle.loads(pickle.dumps(spawned["args"][1])))
        return observer

    context = SimpleNamespace(Pipe=lambda: (owner, MagicMock()), Process=process)
    monkeypatch.setattr(
        execution_spawn, "linux_scope_available", lambda: form != "cgroup unavailable"
    )
    monkeypatch.setattr(execution_spawn.multiprocessing, "get_context", lambda _: context)
    # The Host starts in another live Host's capped serving cgroup it inherited. Its observer's
    # attach moves it into this admission's own, capped, before the late and refused rows fail;
    # the dead observer exits before any move.
    record = tmp_path / "cgroup"
    caps = {}
    for scope in ("inherited", "admitted"):
        caps[scope] = tmp_path / "app.slice" / f"alphalattice-{scope}.scope" / "serving"
        caps[scope].mkdir(parents=True)
        for name, value in (("memory.max", "100"), ("memory.oom.group", "1")):
            (caps[scope] / name).write_text(value)
    record.write_text("0::/app.slice/alphalattice-inherited.scope/serving\n")
    moves = form in {"proved", "observer late", "observer refused"}
    moved = "0::/app.slice/alphalattice-admitted.scope/serving\n"
    observer.start.side_effect = (lambda: record.write_text(moved)) if moves else None
    monkeypatch.setattr(
        execution_spawn, "linux_scope_group", partial(linux_scope.own_group, record)
    )
    release = partial(linux_scope.release_limit, root=tmp_path, record=record)
    monkeypatch.setattr(execution_spawn, "release_linux_limit", release)
    memory = execution_spawn.TreeMemory("host", 100, "enforce")
    with execution_spawn._supervised_linux_host(psutil, memory):
        assert memory.mode == mode
        cap = {
            scope: [(path / name).read_text() for name in ("memory.max", "memory.oom.group")]
            for scope, path in caps.items()
        }
        cleared = moves and form != "proved"
        assert cap == {
            "inherited": ["100", "1"],
            "admitted": ["max", "0"] if cleared else ["100", "1"],
        }
    assert memory.unproved == (reason and f"spawn.cgroup_admission_unproved: {reason}")
    assert observer.kill.called is (form == "observer late")
    assert [(sent.budget_bytes, sent.read_bytes) for sent in crossed] == (
        [] if form == "cgroup unavailable" else [(100, None)]
    )


@pytest.mark.proves("domain_contracts.child_processes_are_bounded_and_isolated")
@pytest.mark.skipif(sys.platform != "linux", reason="Linux cgroup admission")
def test_a_linux_child_whose_admission_is_unproved_runs_observing_its_budget(monkeypatch, tmp_path):
    """A child its cgroup did not admit (its scope resolving outside the cgroup root, or its
    launch acknowledgment late) runs with its budget observed and says why, as an unproved Host
    does; any other failure to launch it is raised."""
    # Acknowledges, through the boot's pipe, the very unit it was asked to start, placed outside
    # the cgroup root: only the root check refuses it.
    launcher = tmp_path / "systemd-run"
    launcher.write_text(
        f"#!{sys.executable}\nimport os, sys\n"
        "ready, start = sys.argv[sys.argv.index('--') + 5 : sys.argv.index('--') + 7]\n"
        "unit = next(a.removeprefix('--unit=') for a in sys.argv if a.startswith('--unit='))\n"
        "os.write(int(ready), f'0::/../../../{unit}\\n'.encode())\nos.close(int(ready))\n"
        "os.read(int(start), 1)\n"
    )
    launcher.chmod(0o755)
    environment = {**os.environ, "PATH": f"{tmp_path}{os.pathsep}{os.environ.get('PATH', '')}"}
    monkeypatch.setattr(execution_spawn, "linux_scope_available", lambda: True)
    command = [sys.executable, "-c", "print('ran')"]

    def observed() -> tuple[bytes, tuple[str, str | None]]:
        memory = execution_spawn.TreeMemory("plugin_child", 256 * 1024**2, "enforce")
        result = execution_spawn.run(
            psutil, dict, command, memory=memory, env=environment, timeout=30, capture_output=True
        )
        return result.stdout.strip(), (memory.mode, memory.unproved)

    assert observed() == (b"ran", ("observe", "spawn.cgroup_admission_unproved"))
    refusals = iter(
        (
            "spawn.cgroup_admission_unproved: launch acknowledgment timed out",
            "spawn.child_subreaper_unavailable",
        )
    )

    def refused(_args, *, limit, options):
        options.clear()  # the launcher spends the options it is given
        raise OSError(next(refusals))

    monkeypatch.setattr(execution_spawn, "start_linux_scope", refused)
    assert observed() == (
        b"ran",
        ("observe", "spawn.cgroup_admission_unproved: launch acknowledgment timed out"),
    )
    memory = execution_spawn.TreeMemory("plugin_child", 256 * 1024**2, "enforce")
    with pytest.raises(OSError, match=r"spawn\.child_subreaper_unavailable"):
        execution_spawn.run(psutil, dict, command, memory=memory, env=environment, timeout=30)
    assert (memory.mode, memory.unproved) == ("enforce", None)


@pytest.mark.proves("domain_contracts.child_processes_are_bounded_and_isolated")
@pytest.mark.skipif(not linux_scope.available(), reason="Linux user cgroup manager")
def test_a_scoped_child_given_no_runtime_directory_is_admitted_and_never_sees_it(tmp_path):
    """The launcher reaches the user manager although the child's environment names no
    XDG_RUNTIME_DIR, as a plugin child's does not, and the child never sees the one lent."""
    seen = tmp_path / "environment.json"
    dump = "import json, os, sys; json.dump(dict(os.environ), open(sys.argv[1], 'w'))"
    given = {"PATH": os.environ.get("PATH", "/usr/bin:/bin")}
    process, scope = linux_scope.start(
        [sys.executable, "-I", "-c", dump, str(seen)], limit=None, options={"env": given}
    )
    try:
        assert process.wait(timeout=30) == 0
    finally:
        scope.stop()
        scope.close()
    environment = json.loads(seen.read_text())
    assert scope.directory.name.startswith("alphalattice-")
    assert environment["PATH"] == given["PATH"] and "XDG_RUNTIME_DIR" not in environment


@pytest.mark.proves("domain_contracts.child_processes_are_bounded_and_isolated")
@pytest.mark.skipif(sys.platform != "linux", reason="Linux cgroup admission")
@pytest.mark.skipif(not linux_scope.available(), reason="Linux user cgroup manager")
def test_a_limited_child_holds_no_more_in_swap():
    """A child that touches four times its limit is ended on a system with swap to spare, where
    a limit on resident memory alone would page the rest out."""
    memory = execution_spawn.TreeMemory("plugin_child", 64 * 1024**2, "enforce")
    command = [sys.executable, "-I", "-c", "held = b'1' * (256 * 1024**2)"]
    with pytest.raises(execution_spawn.TreeMemoryLimit) as ended:
        execution_spawn.run(psutil, dict, command, memory=memory, env={}, timeout=30)
    assert memory.capped and ended.value.held_bytes >= 64 * 1024**2


@pytest.mark.proves("domain_contracts.child_processes_are_bounded_and_isolated")
def test_a_child_gets_closed_input_utf8_and_no_inherited_data_root(monkeypatch, tmp_path):
    """A real interpreter sees only the caller's chosen process environment."""
    name = "alphalattice.capabilities.domain_contracts.spawn"
    assert importlib.util.find_spec(name) is not None
    from alphalattice.capabilities.domain_contracts import spawn

    monkeypatch.setenv("ALPHALATTICE_DATA_ROOT", str(tmp_path / "person-root"))
    monkeypatch.setattr(
        psutil.Process, "threads", lambda _: pytest.fail("child startup listed its threads")
    )
    script = (
        "import os,sys; "
        "sys.stdout.buffer.write((str(len(sys.stdin.read()))+'|'+"
        "os.getenv('GIT_TERMINAL_PROMPT','')+'|'+"
        "str('ALPHALATTICE_DATA_ROOT' in os.environ)+'|café').encode('utf-8'))"
    )
    result = spawn.run([sys.executable, "-c", script], timeout=5, capture_output=True, text=True)
    assert result.returncode == 0 and result.stdout == "0|0|False|café"
    env = {**os.environ, "ALPHALATTICE_DATA_ROOT": str(tmp_path / "test-root")}
    selected = spawn.run(
        [sys.executable, "-c", "import os; print(os.environ['ALPHALATTICE_DATA_ROOT'])"],
        timeout=5,
        capture_output=True,
        text=True,
        env=env,
    )
    assert selected.stdout.strip() == str(tmp_path / "test-root")
    with pytest.raises(ValueError, match=r"spawn\.stdin_unfed"):
        spawn.run([sys.executable, "-c", "pass"], timeout=5, stdin=subprocess.PIPE)
    fed = spawn.run(
        [sys.executable, "-c", "import sys; print(sys.stdin.read())"],
        timeout=5,
        input="fed",
        capture_output=True,
        text=True,
    )
    assert fed.stdout.strip() == "fed"
    interpreter = spawn.run(
        ["python", "-c", "import sys; print(sys.executable)"],
        timeout=5,
        capture_output=True,
        text=True,
    )
    assert interpreter.args[0] == sys.executable
    assert os.path.samefile(interpreter.stdout.strip(), sys.executable)
    with pytest.raises(ValueError, match=r"spawn\.encoding_invalid"):
        spawn.run([sys.executable, "-c", "pass"], timeout=5, encoding="cp1252")


def _recorded_descendant(identity_file):
    pid, created = json.loads(identity_file.read_text(encoding="utf-8"))
    with suppress(psutil.NoSuchProcess):
        process = psutil.Process(pid)
        if process.create_time() == created:
            return process
    return None


def _descendant_running(process):
    # is_running checks the birth identity again. A POSIX zombie has exited.
    with suppress(psutil.NoSuchProcess):
        return (
            process is not None
            and process.is_running()
            and process.status() != psutil.STATUS_ZOMBIE
        )
    return False


@pytest.mark.proves("domain_contracts.child_processes_are_bounded_and_isolated")
@pytest.mark.parametrize("parent", ["live", "exited", "returned"])
def test_a_timed_out_child_and_its_descendant_are_stopped(parent, tmp_path):
    """Both timeout and ordinary return stop the descendant that the test launched."""
    from alphalattice.capabilities.domain_contracts import spawn

    identity_file = tmp_path / "descendant.json"
    streams = "stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL, " if parent != "exited" else ""
    linger = "print(identity,flush=True); threading.Event().wait(20)" if parent == "live" else ""
    script = (
        "import json,pathlib,subprocess,sys,threading; import psutil; "
        "p=subprocess.Popen([sys.executable,'-c','import threading; threading.Event().wait(20)'], "
        f"stdin=subprocess.DEVNULL,{streams}"
        "creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0)); "
        "identity=json.dumps([p.pid,psutil.Process(p.pid).create_time()]); "
        "pathlib.Path(sys.argv[1]).write_text(identity,encoding='utf-8'); " + linger
    )
    command = [sys.executable, "-c", script, str(identity_file)]
    try:
        began = time.monotonic()
        if parent == "returned":
            assert spawn.run(command, timeout=2, capture_output=True, text=True).returncode == 0
        else:
            with pytest.raises(subprocess.TimeoutExpired) as error:
                spawn.run(
                    command, timeout=3 if parent == "live" else 2, capture_output=True, text=True
                )
            if parent == "live":
                assert error.value.output
        if parent != "live":
            assert time.monotonic() - began < 3.5
        assert identity_file.is_file()
        descendant = _recorded_descendant(identity_file)
        if _descendant_running(descendant):
            try:
                descendant.wait(timeout=3)
            except psutil.TimeoutExpired:
                assert not _descendant_running(descendant), (
                    "the recorded descendant was still running after 3 seconds"
                )
    finally:
        if identity_file.is_file():
            survivor = _recorded_descendant(identity_file)
            if _descendant_running(survivor):
                with suppress(psutil.NoSuchProcess):
                    survivor.kill()
                    survivor.wait(timeout=5)


@pytest.mark.proves("domain_contracts.child_processes_are_bounded_and_isolated")
def test_an_interactive_session_feeds_turns_and_captures_streams(monkeypatch):
    """A real child consumes two turns before EOF and the owner closes both pipes."""
    from alphalattice.capabilities.domain_contracts import spawn

    monkeypatch.setattr(
        psutil.Process, "threads", lambda _: pytest.fail("child startup listed its threads")
    )
    code = (
        "import sys; a=sys.stdin.readline(); b=sys.stdin.readline(); "
        "print(a.strip()+'|'+b.strip()); print('error',file=sys.stderr)"
    )
    with spawn.InteractiveSession(timeout=10, stop_scope="tree") as session:
        child = session.start(
            [sys.executable, "-c", code], stdout=subprocess.PIPE, stderr=subprocess.PIPE
        )
        session.send(b"one\n")
        session.send(b"two\n")
        session.close_input()
        assert child.stdout.read().strip() == b"one|two"
        assert child.stderr.read().strip() == b"error"
        assert child.wait(timeout=5) == 0
        session.check()
    assert child.stdout.closed and child.stderr.closed


@pytest.mark.proves("domain_contracts.child_processes_are_bounded_and_isolated")
def test_an_interactive_session_stops_at_its_deadline():
    """The deadline terminates the real child and the owner reports timeout."""
    from alphalattice.capabilities.domain_contracts import spawn

    with spawn.InteractiveSession(timeout=0.5, stop_scope="tree") as session:
        child = session.start(
            [sys.executable, "-c", "import threading; threading.Event().wait(20)"]
        )
        assert child.wait(timeout=8) != 0
        with pytest.raises(subprocess.TimeoutExpired):
            session.check()


@pytest.mark.proves("domain_contracts.child_processes_are_bounded_and_isolated")
def test_an_interactive_session_times_its_turns_and_not_what_lies_between():
    """No deadline runs once its caller rests, and a child that never reads a turn too large for
    its pipe is ended at that turn's deadline."""
    from alphalattice.capabilities.domain_contracts import spawn

    code = "import sys, threading; print(sys.stdin.readline(), end='', flush=True); "
    code += "threading.Event().wait(60)"
    with spawn.InteractiveSession(timeout=20, stop_scope="tree") as session:
        child = session.start([sys.executable, "-c", code], stdout=subprocess.PIPE)
        session.timeout = 1.0
        session.send(b"one\n")
        assert child.stdout.readline().strip() == b"one"
        session.rest()
        with pytest.raises(subprocess.TimeoutExpired):
            child.wait(timeout=1.5)  # longer than the turn it rests from
        session.check()
        with suppress(OSError):  # the ended child's pipe
            session.send(bytes(1 << 22))
        with pytest.raises(subprocess.TimeoutExpired):
            session.check()


@pytest.mark.proves("domain_contracts.child_processes_are_bounded_and_isolated")
def test_a_turn_read_late_leaves_less_time_to_answer_it():
    """Reading and answering each fit the deadline and together pass it, so the child is ended."""
    from alphalattice.capabilities.domain_contracts import spawn

    code = "import sys, time; print('up', flush=True); time.sleep(0.7); "
    code += "sys.stdin.buffer.read(1 << 22); time.sleep(0.7); print('late', flush=True)"
    with spawn.InteractiveSession(timeout=20, stop_scope="tree") as session:
        child = session.start([sys.executable, "-c", code], stdout=subprocess.PIPE)
        assert child.stdout.readline().strip() == b"up"
        session.timeout = 1.0
        with suppress(OSError, ValueError):  # the ended child's pipes
            session.send(bytes(1 << 22))
            assert child.stdout.readline() == b""
        with pytest.raises(subprocess.TimeoutExpired):
            session.check()


@pytest.mark.proves("domain_contracts.child_processes_are_bounded_and_isolated")
@pytest.mark.parametrize("swap", [None, "max", "4096"], ids=["unread", "endless", "some"])
def test_a_linux_limit_whose_swap_is_not_shut_is_not_proved(tmp_path, swap):
    """A child that may move memory to swap holds more than its limit, and one whose swap limit
    cannot be read may too."""
    if swap is not None:
        (tmp_path / "memory.swap.max").write_text(swap)

    with pytest.raises(OSError, match="cgroup_admission_unproved: MemorySwapMax"):
        linux_scope.require_no_swap(tmp_path)
    (tmp_path / "memory.swap.max").write_text("0\n")
    linux_scope.require_no_swap(tmp_path)


@pytest.mark.proves("domain_contracts.child_processes_are_bounded_and_isolated")
def test_an_interactive_session_names_its_stop_scope(monkeypatch):
    """Root scope stops only the child; tree scope selects the POSIX group barrier."""
    from alphalattice.capabilities.domain_contracts import spawn

    with pytest.raises(ValueError, match="stop_scope"):
        spawn.InteractiveSession(timeout=1, stop_scope="unknown")

    calls = []

    class Child:
        pid = 123
        stdin = stdout = stderr = None
        stopped = False

        def poll(self):
            return 0 if self.stopped else None

        def kill(self):
            calls.append("root")
            self.stopped = True

        def wait(self, timeout):
            calls.append("wait")
            self.stopped = True

    monkeypatch.setattr(
        execution_spawn.os, "killpg", lambda pid, sig: calls.append(("group", pid)), raising=False
    )
    monkeypatch.setattr(execution_spawn.signal, "SIGKILL", 9, raising=False)
    monkeypatch.setattr(spawn, "psutil", module_view(psutil, process_iter=lambda: []))
    root = spawn.InteractiveSession(timeout=1, stop_scope="root")
    root.child = Child()
    root.stop()
    assert calls == ["root"]
    calls.clear()
    tree = spawn.InteractiveSession(timeout=1, stop_scope="tree")
    tree.child = Child()
    tree.stop()
    assert calls == [("group", 123), "wait"]

    calls.clear()
    monkeypatch.setattr(execution_spawn.subprocess, "Popen", lambda *_a, **_kw: Child())
    lease = ResourceLease(uuid4(), ResourceAmounts(workers=1))
    with use_resource_lease(lease), task_resource_lifetime(strict=True):
        leaked = spawn.InteractiveSession(timeout=10, stop_scope="root")
        child = leaked.start(["owned-child"])
        assert child.poll() is None
        with pytest.raises(ResourceLeftOpen, match=r"child at .*test_spawn\.py:"):
            finish_task_resources()
    assert child.poll() == 0 and calls == ["root"]


@pytest.mark.proves("domain_contracts.child_processes_are_bounded_and_isolated")
@pytest.mark.skipif(sys.platform != "win32", reason="Windows Job accounting")
def test_a_job_watch_keeps_its_handles_until_its_final_native_read():
    """An unjoined Job watch keeps its real native handles until it leaves the completion loop."""
    winapi = execution_spawn._winapi
    stopped = []
    released = []

    def exists(handle):
        try:
            return winapi.WaitForSingleObject(handle, 0) in {
                winapi.WAIT_TIMEOUT,
                winapi.WAIT_OBJECT_0,
            }
        except OSError as error:
            if error.winerror != 6:  # ERROR_INVALID_HANDLE
                raise
            return False

    job = execution_spawn.ChildJob()
    handle = job.handle
    port = job._memory_port = winapi.CreateEventW(0, True, False, None)
    job.memory = SimpleNamespace(enforce=False)
    job._memory_thread = SimpleNamespace(join=lambda **_: None, is_alive=lambda: True)
    job._memory_reserve = 17
    job.kernel = SimpleNamespace(
        PostQueuedCompletionStatus=lambda *a: True,
        VirtualFree=lambda reserve, *_: released.append(reserve),
        GetQueuedCompletionStatus=lambda *a: exists(port) and exists(handle),
    )
    job.terminate = lambda: stopped.append(True)

    try:
        with pytest.raises(execution_spawn.TreeNotStopped, match="Job memory watch unconfirmed"):
            job.close()
        assert stopped == [True] and exists(port) and exists(handle)
        assert not released
        job._read_job_memory(port)  # the existing sentinel ends the watch
        assert (job._memory_port, job.handle) == (None, None)
        assert not exists(port) and not exists(handle)
        job.close()
        assert job._memory_reserve is None and released == [17]
    finally:
        for native in (port, handle):
            if exists(native):
                winapi.CloseHandle(native)


@pytest.mark.proves("domain_contracts.child_processes_are_bounded_and_isolated")
@pytest.mark.skipif(sys.platform != "win32", reason="Windows detached breakaway")
def test_a_refused_detached_start_reaps_the_child_and_closes_its_pipe(monkeypatch):
    """A denied Job breakaway still reaps the child through its owned process handle; a held
    start asks no breakaway and keeps the child its caller's Job holds."""
    assert execution_spawn.sandboxed_token() is False  # this test's own process is no sandbox's
    reading = execution_spawn.token_reading()  # the same reader, which the preflight's probe sends
    assert reading is not None and not reading["restricted"] and reading["integrity"] >= 0x2000
    events = []
    flags = []
    unconfirmed = "tree_stop_unconfirmed"

    class Handle(int):
        def Close(self):
            events.append("close process")

    child = SimpleNamespace(
        pid=4567,
        stdin=SimpleNamespace(close=lambda: events.append("close pipe")),
        _handle=Handle(42),
        poll=lambda: None,
        kill=lambda: events.append("kill"),
        wait=lambda **_: events.append("reap"),
    )

    def popen(*args, **kwargs):
        flags.append(kwargs["creationflags"])
        assert kwargs.get("startupinfo") is None or os.get_handle_inheritable(ready_handle)
        return child

    def proof(_process, _job, inside):
        inside._obj.value = 1
        return True

    monkeypatch.setattr(
        execution_spawn,
        "stop_tree",
        MagicMock(side_effect=execution_spawn.TreeNotStopped(unconfirmed)),
    )
    monkeypatch.setattr(execution_spawn, "subprocess", module_view(subprocess, Popen=popen))
    monkeypatch.setattr(
        execution_spawn,
        "ctypes",
        module_view(
            execution_spawn.ctypes, WinDLL=lambda *a, **k: SimpleNamespace(IsProcessInJob=proof)
        ),
    )
    reader, writer = os.pipe()
    try:
        ready_handle = int(execution_spawn.descriptor_name(writer))
        with pytest.raises(
            (PermissionError, execution_spawn.TreeNotStopped),
            match=r"^local_web\.detached_breakaway_denied|^tree_stop_unconfirmed",
        ) as raised:
            execution_spawn.detached(["child"], log=None, env={}, processes=None, inherit=writer)
        assert not os.get_handle_inheritable(ready_handle)
    finally:
        os.close(writer)
        os.close(reader)
    assert isinstance(raised.value, PermissionError)
    assert str(raised.value) == "local_web.detached_breakaway_denied"
    assert raised.value.winerror == 0
    assert unconfirmed in raised.value.__notes__[0]
    assert events == ["kill", "reap", "close pipe", "close process"]
    held = execution_spawn.detached(["child"], log=None, env={}, processes=None, held=True)
    assert held is child and events[-1] == "close pipe"
    assert flags[0] & subprocess.CREATE_BREAKAWAY_FROM_JOB
    assert not flags[1] & subprocess.CREATE_BREAKAWAY_FROM_JOB


def _assert_windows_live_admission(budget, members, monkeypatch):
    """A Host's buffer reads its one reading: refused while it would pass the budget, admitted
    once the tree holds less, and unprovable, told apart from refused, while it cannot be read."""
    peak, released = members
    live = peak
    readable = True

    def query(_handle, kind, output, size, _returned):
        if kind == 9:
            output._obj.PeakJobMemoryUsed = peak
            return True
        assert (kind, size) == (28, 16)
        output._obj.JobMemory = live
        output._obj.PeakJobMemoryUsed = peak
        return readable

    job = object.__new__(execution_spawn.ChildJob)
    job.handle = 1
    job.kernel = SimpleNamespace(QueryInformationJobObject=query)
    job.assign = lambda _process: None
    job.finish_memory = lambda: None
    monkeypatch.setattr(execution_spawn, "ChildJob", lambda **_kwargs: job)

    returned = []
    memory = execution_spawn.TreeMemory("host", budget, "observe")
    lease = ResourceLease(uuid4(), ResourceAmounts(workers=1))
    with (
        execution_spawn.current_tree(psutil, memory),
        use_resource_lease(lease),
        task_resource_lifetime(strict=True),
    ):
        memory.read_bytes = lambda: live if readable else None
        refused = execution_spawn.reserve_host_tree_memory(24, on_close=lambda: None)
        assert refused == ("refused", None)
        live = released
        assert job._job_peak() == peak
        outcome, reservation = execution_spawn.reserve_host_tree_memory(
            24, on_close=lambda: returned.append(True)
        )
        assert outcome == "admitted" and reservation is not None
        reservation.close()
        readable = False
        unread = execution_spawn.reserve_host_tree_memory(24, on_close=lambda: None)
        assert unread == ("unprovable", None)
    assert returned == [True]


_ENDS_AS_ITS_CHILD_IS_MADE = """
import ctypes, os, sys
from alphalattice.capabilities.domain_contracts import spawn
from alphalattice.kernel.execution import spawn as owner

class Kernel:
    def __init__(self, real): self.real = real
    def __getattr__(self, name): return getattr(self.real, name)
    def CreateProcessW(self, *arguments):
        assert self.real.CreateProcessW(*arguments)
        os.write(1, str(arguments[-1]._obj.dwProcessId).encode())
        self.real.TerminateProcess(ctypes.c_void_p(-1), 9)

class Job(owner.ChildJob):
    def __init__(self, **asked):
        super().__init__(**asked)
        self.kernel = Kernel(self.kernel)

owner.ChildJob = Job
child = "import threading; threading.Event().wait(60)"
spawn.run([sys.executable, "-I", "-c", child], capture_output=True)
"""


@pytest.mark.proves("domain_contracts.child_processes_are_bounded_and_isolated")
@pytest.mark.skipif(sys.platform != "win32", reason="Windows Job accounting")
def test_a_child_ends_with_a_parent_that_ended_the_moment_it_was_made():
    """A child is in its parent's Job as Windows makes it, so none is left standing suspended by
    a parent closed before it could admit it."""
    parent = subprocess.run(
        [sys.executable, "-c", _ENDS_AS_ITS_CHILD_IS_MADE],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=60,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    assert parent.returncode == 9, parent.stderr
    child = int(parent.stdout)
    try:
        wait_until(lambda _left: not psutil.pid_exists(child), timeout=10, what="the child ended")
    finally:
        with suppress(psutil.NoSuchProcess):
            psutil.Process(child).kill()


@pytest.mark.proves("domain_contracts.child_processes_are_bounded_and_isolated")
@pytest.mark.skipif(sys.platform != "win32", reason="Windows Job accounting")
def test_a_job_stop_is_proved_when_a_member_joined_and_exited_after_its_capture():
    """A member that joins after the stop's first capture and exits before the next is counted
    in the Job's TotalProcesses but never captured; the Job's active count proves the stop."""
    job = execution_spawn.ChildJob()
    kernel = job.kernel
    wait = "import threading; threading.Event().wait({})"
    quiet = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    quiet["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    held = subprocess.Popen(
        [sys.executable, "-c", wait.format(60)], stdin=subprocess.DEVNULL, **quiet
    )
    late = []

    class LateMember:  # the real kernel; a member joins between the first capture and the stop
        def __getattr__(self, name):
            return getattr(kernel, name)

        def SetInformationJobObject(self, *arguments):
            # The member waits on its stdin, so it is alive when the checked assignment admits
            # it, and exits only once released.
            member = subprocess.Popen(
                [sys.executable, "-c", "import sys; sys.stdin.read()"],
                stdin=subprocess.PIPE,
                **quiet,
            )
            try:
                job.assign(int(member._handle))
            finally:
                member.communicate(input=b"", timeout=10)
            late.append(member.returncode)
            return kernel.SetInformationJobObject(*arguments)

    try:
        job.assign(int(held._handle))
        job.kernel = LateMember()
        job.terminate()
        assert late == [0] and held.wait(timeout=10) is not None
    finally:
        job.kernel = kernel
        if held.poll() is None:
            held.kill()
        execution_spawn.ChildJob.close(job)


@pytest.mark.proves("domain_contracts.child_processes_are_bounded_and_isolated")
@pytest.mark.skipif(sys.platform != "win32", reason="Windows Job accounting")
@pytest.mark.parametrize("member", ["opens", "refuses-then-ends", "refuses-and-lives"])
def test_a_job_stop_is_proved_by_the_active_count_when_a_member_refuses_its_open(
    member, monkeypatch
):
    """regression (the public Verify, 2026-12-19): a member Windows would not open failed the
    stop of a command that had ended. Its refusal is named only if it outlives the deadline."""
    import _winapi

    active = {"opens": [1, 0], "refuses-then-ends": [1, 1, 1, 0], "refuses-and-lives": [1] * 99}
    counts, calls, clock = iter(active[member]), [], itertools.count()

    def query(_job, kind, output, *_sizes):
        calls.append(kind)
        if kind == 1:
            output._obj.ActiveProcesses = next(counts)
        elif kind == 3:  # the member list: its length, then each PID
            ctypes.c_uint32.from_buffer(output, 4).value = 1
            ctypes.c_size_t.from_buffer(output, 8).value = 77
        return True

    def opened(*_arguments):
        ctypes.set_last_error(5)
        return int(_winapi.OpenProcess(0x100000, False, os.getpid())) if member == "opens" else None

    def called(name, answer):
        return lambda *_arguments: calls.append(name) or answer

    job = object.__new__(execution_spawn.ChildJob)
    job.handle = 1
    job.kernel = SimpleNamespace(
        QueryInformationJobObject=query,
        OpenProcess=opened,
        SetInformationJobObject=called("limit", True),
        TerminateJobObject=called("stop", True),
        WaitForMultipleObjects=called("wait", 0),
    )
    # Each read of the clock is a second later, so the deadline comes after a few reads.
    monkeypatch.setattr(
        execution_spawn, "time", module_view(time, monotonic=lambda: float(next(clock)))
    )
    if member == "refuses-and-lives":
        with pytest.raises(execution_spawn.TreeNotStopped, match=r"cannot open .* 77 \(error 5\)$"):
            job._terminate(1)
        return
    job._terminate(1)
    stop = [1, 3, 9, "limit", "stop"]
    if member == "opens":  # a stop that opens every member makes no call more
        assert calls == [*stop, "wait", 1]
    else:
        assert calls == [*stop, 1, 3, 1, 3, 1]


@pytest.mark.proves("domain_contracts.child_processes_are_bounded_and_isolated")
def test_concurrent_stops_wait_for_the_same_termination_barrier():
    """Concurrent callers return only after the owned child has stopped."""
    from alphalattice.capabilities.domain_contracts import spawn

    waiting, release, second_started, second_finished = (threading.Event() for _ in range(4))
    failures = []

    class Child:
        pid = 123
        stdin = stdout = stderr = None

        def poll(self):
            return 0 if release.is_set() else None

        def kill(self):
            pass

        def wait(self, timeout):
            waiting.set()
            if not release.wait(timeout):
                raise TimeoutError("child did not stop")

    owner = spawn.InteractiveSession(timeout=1, stop_scope="root")
    owner.child = Child()

    def stop(second=False):
        if second:
            second_started.set()
        try:
            owner.stop()
        except BaseException as error:
            failures.append(error)
        if second:
            second_finished.set()

    first = threading.Thread(target=stop)
    second = threading.Thread(target=stop, kwargs={"second": True})
    first.start()
    assert waiting.wait(timeout=2)
    second.start()
    assert second_started.wait(timeout=2)
    assert not second_finished.wait(timeout=0.05)
    release.set()
    first.join(timeout=2)
    second.join(timeout=2)
    assert second_finished.is_set() and not failures


LAUNCHER = """
import subprocess, sys, psutil
from alphalattice.capabilities.domain_contracts import spawn, waits

with spawn.reap_detached_sessions() as keep:
    own = subprocess.Popen(
        [sys.executable, "-c", "import threading; threading.Event().wait(30)"],
        stdin=subprocess.DEVNULL,
    )
    keep(own.pid)
    parent = subprocess.run(
        [sys.executable, "-c", "import subprocess, sys; "
         "print(subprocess.Popen([sys.executable, '-c', "
         "'import threading; threading.Event().wait(30)'], stdin=subprocess.DEVNULL, "
         "stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).pid)"],
        stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30, check=True)
    orphan = psutil.Process(int(parent.stdout))
    adopted = orphan.ppid() == psutil.Process().pid
    orphan.kill()
    try:
        waits.wait_until(
            lambda _left: not psutil.pid_exists(orphan.pid), timeout=5, what="the orphan reaped"
        )
        print("adopted" if adopted else "not-adopted", "gone")
    except waits.WaitTimeout:
        state = "zombie" if orphan.status() == psutil.STATUS_ZOMBIE else "alive"
        print("adopted" if adopted else "not-adopted", state)
    own.kill()
    own.wait(timeout=5)
"""


@pytest.mark.proves("domain_contracts.child_processes_are_bounded_and_isolated")
@pytest.mark.skipif(sys.platform != "linux", reason="a child subreaper is Linux's alone")
def test_a_subreaper_launcher_reaps_an_adopted_orphan_as_it_ends():
    """Under a subreaper launcher, an adopted orphan is gone to every reader once it ends."""
    done = subprocess.run(
        [sys.executable, "-c", LAUNCHER],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        encoding="utf-8",
        timeout=60,
        check=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    assert (done.returncode, done.stdout.strip()) == (0, "adopted gone"), done.stderr


@pytest.mark.proves("domain_contracts.child_processes_are_bounded_and_isolated")
@pytest.mark.parametrize("mode", ["observe", "enforce"])
def test_tree_memory_enforcement_belongs_to_the_budget_owner(mode: str) -> None:
    """The attached launch observes the serving Host budget and a plugin enforces its lease."""
    from alphalattice.capabilities.domain_contracts import spawn

    with override(Change("test-tree-mode", {"ALPHALATTICE_PROCESS_MEMORY_MODE": mode})):
        leased = spawn.tree_memory("plugin_child", 1 << 20)
        host = spawn.tree_memory("host")
        attached = spawn.tree_memory("attached_retrieval_host_child")
    assert (leased.budget_bytes, leased.enforce) == (1 << 20, True)
    assert host.mode == mode
    assert (attached.budget_bytes, attached.enforce) == (host.budget_bytes, False)
    with pytest.raises(ValueError, match=r"spawn.tree_memory_lease_mismatch"):
        spawn.tree_memory("plugin_child")


@pytest.mark.proves("execution.registered_pools_keep_their_workers")
def test_a_failed_pool_shutdown_still_closes_its_trees(monkeypatch):
    """The pool owner releases its stop registration and both trees after a shutdown failure."""
    from alphalattice.capabilities.domain_contracts import spawn

    failure = OSError("executor_shutdown_failed")
    closed = []

    def shutdown(**kwargs):
        pool._shutdown_thread = True
        raise failure

    pool = SimpleNamespace(_initializer=None, _initargs=(), submit=MagicMock(), shutdown=shutdown)
    names = ("first", "second")
    trees = [SimpleNamespace(_stopped=False, close=partial(closed.append, name)) for name in names]
    pool._owned_process_trees = trees
    monkeypatch.setattr(execution_spawn, "own_pool_trees", lambda *a: None)
    monkeypatch.setattr(execution_spawn, "label_windows_pool_workers", lambda *a: None)
    monkeypatch.setattr(
        spawn, "interrupt_on_execution_stop", lambda _: lambda: closed.append("stop")
    )
    spawn._own_process_pool(pool, "causal-derivation")

    with pytest.raises(OSError, match="executor_shutdown_failed") as raised:
        pool.shutdown()
    assert raised.value is failure
    assert closed == ["stop", "first", "second"] and trees == []
    assert {"submit", "shutdown"}.isdisjoint(vars(pool))


@pytest.mark.proves("domain_contracts.child_processes_are_bounded_and_isolated")
def test_a_reap_timeout_keeps_the_childs_original_stop(monkeypatch):
    """A secondary pipe-drain timeout keeps the original cancellation and closes both streams."""
    failure = ExecutionStopped(CANCELLED)
    attempts = []
    child = SimpleNamespace(
        pid=71,
        stdin=None,
        stdout=SimpleNamespace(close=lambda: attempts.append("stdout")),
        stderr=SimpleNamespace(close=lambda: attempts.append("stderr")),
        communicate=MagicMock(side_effect=[failure, subprocess.TimeoutExpired(["child"], 1)]),
        kill=MagicMock(),
        poll=MagicMock(return_value=None),
    )
    monkeypatch.setattr(execution_spawn, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(execution_spawn, "JobProcess", lambda *a, **k: child)
    job = SimpleNamespace(terminate=lambda: attempts.append("tree"), close=lambda: None)
    monkeypatch.setattr(execution_spawn, "ChildJob", lambda **_: job)
    monkeypatch.setattr(execution_spawn, "interruptible", lambda _: nullcontext())

    with pytest.raises((ExecutionStopped, subprocess.TimeoutExpired)) as raised:
        execution_spawn.run(None, dict, ["child"], timeout=1)
    assert raised.value is failure
    assert attempts == ["tree", "stdout", "stderr"]
    child.kill.assert_called_once_with()


@pytest.mark.proves("execution.a_piped_service_is_reaped_on_its_own_exit")
@pytest.mark.parametrize("ending", ["input-closed", "killed-at-once", "killed-past-its-bound"])
def test_a_piped_service_ends_and_is_reaped_by_its_owner(ending: str) -> None:
    """A piped service ends with its input closed and is reaped on its own exit; killed at once
    when asked; and killed once its bound passes when closing its input does not end it."""
    stays = ending == "killed-past-its-bound"  # a service that never reads its input
    holds = "import threading; threading.Event().wait()" if stays else "sys.stdin.read()"
    body = f"import sys; print('ready', flush=True); {holds}"
    process = execution_spawn.start_piped([sys.executable, "-c", body])
    startup = ThreadPoolExecutor(1)  # its interpreter's start has a bound of its own
    try:
        assert process.stdout is not None
        assert startup.submit(process.stdout.readline).result(timeout=60).strip() == b"ready"
        started = time.monotonic()  # the reap window opens on the ready service
        process.end(kill=ending == "killed-at-once", seconds=1)
    finally:
        if process.poll() is None:  # a service that never got ready ends here, its read with it
            process.kill()
            process.wait(10)
        startup.shutdown()
        for stream in (process.stdin, process.stdout):
            if stream is not None:
                stream.close()
    took = time.monotonic() - started

    assert process.returncode is not None
    assert (process.returncode == 0) == (ending == "input-closed")
    assert took < 10 and (took >= 1) == stays


def _priority() -> int:
    """A fold worker's own priority, as the OS reports it."""
    return psutil.Process().nice()


_HOST_ENTRY = """
import json, os, sys, threading, psutil
first = psutil.Process().nice()
held = threading.Event()
early = threading.Thread(target=held.wait, daemon=True)
early.start()
from alphalattice.capabilities.domain_contracts import spawn
spawn.lower_worker_priority()  # what the Host does where it enters serving
linux = sys.platform.startswith("linux")
thread = os.getpriority(os.PRIO_PROCESS, early.native_id) if linux else psutil.Process().nice()
with open({report!r}, "w", encoding="utf-8") as out:
    json.dump([first, psutil.Process().nice(), thread], out)
"""


@pytest.mark.proves("execution.a_parallel_worker_runs_below_the_foreground")
def test_a_sandbox_that_refuses_the_lower_priority_stops_no_start(monkeypatch) -> None:
    """A refused right is passed over; any other failure of the system call is told."""
    refused = MagicMock(
        side_effect=[PermissionError(1, "Operation not permitted"), OSError(22, "bad")]
    )
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(os, "nice", refused, raising=False)
    execution_spawn.lower_worker_priority()
    with pytest.raises(OSError, match="bad"):
        execution_spawn.lower_worker_priority()


@pytest.mark.proves("execution.a_parallel_worker_runs_below_the_foreground")
@pytest.mark.parametrize("started", ["fold worker", "detached Host"])
def test_a_worker_and_the_host_run_below_the_persons_foreground_from_their_start(
    tmp_path, monkeypatch, started
):
    """A fold worker, and a Host with a thread it started before serving, read below normal."""
    if started == "detached Host":
        report = tmp_path / "host-priority.json"
        host = execution_spawn.detached(
            [sys.executable, "-c", _HOST_ENTRY.format(report=str(report))],
            log=subprocess.DEVNULL,
            env=dict(os.environ),
            processes=psutil,
            held=True,  # it stays in this test's Job and ends with it
        )
        try:
            assert host.wait(60) == 0
        finally:
            if host.poll() is None:
                host.kill()
                host.wait(10)
        first, *priorities = json.loads(report.read_text(encoding="utf-8"))
        if sys.platform == "win32":  # created below normal, before its first instruction
            assert first in {psutil.BELOW_NORMAL_PRIORITY_CLASS, psutil.IDLE_PRIORITY_CLASS}
    else:
        monkeypatch.setenv("JOBLIB_TEMP_FOLDER", str(tmp_path))
        port = execution_pool.execution_port()
        port.close_idle_loky()
        lease = ResourceLease(uuid4(), ResourceAmounts(cpu=2, workers=2))
        try:
            with use_resource_lease(lease), task_resource_lifetime(strict=True):
                calls = [(_priority, (), {})] * 2
                with port.loky_stream(calls, workers=2, name="priority-holder") as completed:
                    priorities = list(completed)
                finish_task_resources(succeeded=True)
        finally:
            port.close_idle_loky()
    if sys.platform == "win32":
        below = {psutil.BELOW_NORMAL_PRIORITY_CLASS, psutil.IDLE_PRIORITY_CLASS}
        assert len(priorities) == 2 and set(priorities) <= below
    else:
        assert len(priorities) == 2 and min(priorities) >= execution_spawn.WORKER_NICENESS
