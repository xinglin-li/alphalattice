import threading
import time
from collections.abc import Callable
from concurrent.futures import Future, ProcessPoolExecutor
from itertools import count
from types import SimpleNamespace
from typing import cast
from uuid import UUID

import pytest

from alphalattice.control.task_control import child
from alphalattice.kernel.execution import (
    CANCELLED,
    cancel,
    cancel_execution,
    child_process,
    execution_cancellation,
    interruptible,
    stop_reason,
    worker_cancellation,
)
from alphalattice.kernel.execution.cancel import interrupt_on_execution_stop

TEST_SOURCE = "src/alphalattice/control/task_control/child.py"


@pytest.mark.proves("execution.cancellation_matches_one_execution")
def test_cancellation_belongs_to_the_named_execution():
    """Only an accepted signal naming the active execution reaches its work."""
    execution = UUID(int=1)
    with execution_cancellation(execution):
        cancel_execution(UUID(int=2))
        assert stop_reason() is None
        cancel_execution(execution)
        assert stop_reason() == CANCELLED
    assert stop_reason() is None


@pytest.mark.proves("execution.an_interrupt_releases_unrelated_resources")
@pytest.mark.parametrize("release_other_early", [True, False], ids=["unregister", "past-deadline"])
def test_one_engine_interrupt_cannot_hold_another_resources_release(
    monkeypatch: pytest.MonkeyPatch, release_other_early: bool
) -> None:
    """A slow interrupt leaves unrelated release and the remaining first attempts available."""
    execution = UUID(int=1)
    entered, discharge, released, interrupted = (threading.Event() for _ in range(4))
    attempts: list[None] = []
    watchers: list[threading.Thread] = []
    monkeypatch.setattr(cancel, "monotonic", lambda: 2.0 if discharge.is_set() else 0.0)

    def watch_thread(**kwargs) -> threading.Thread:
        watcher = threading.Thread(**kwargs)
        watchers.append(watcher)
        return watcher

    monkeypatch.setattr(cancel, "Thread", watch_thread)

    def blocked_interrupt() -> None:
        entered.set()
        discharge.wait(timeout=5)

    def other_interrupt() -> None:
        attempts.append(None)
        interrupted.set()

    with execution_cancellation(execution):
        release_first = interrupt_on_execution_stop(blocked_interrupt)
        release_other = interrupt_on_execution_stop(other_interrupt)
        releaser = threading.Thread(target=lambda: (release_other(), released.set()))
        cancel_execution(execution)
        try:
            assert entered.wait(timeout=5)
            if release_other_early:
                releaser.start()
                assert released.wait(timeout=2)
            assert not interrupted.is_set()
            discharge.set()
            if not release_other_early:
                assert interrupted.wait(timeout=1)
                watchers[0].join(timeout=1)
                assert not watchers[0].is_alive()
                cancel_execution(execution)
                assert len(watchers) == 1
        finally:
            discharge.set()
            release_first()
            if releaser.ident is not None:
                releaser.join(timeout=5)
            else:
                release_other()
    assert not releaser.is_alive()
    assert len(attempts) == int(not release_other_early)


class _Bell:
    """A worker's bell that counts each look its listener takes before waiting."""

    def __init__(self) -> None:
        self.rung, self.looks = threading.Event(), threading.Semaphore(0)
        self.before_clear: Callable[[], object] | None = None

    def set(self) -> None:
        self.rung.set()

    def clear(self) -> None:
        if (hook := self.before_clear) is not None:
            self.before_clear = None
            hook()
        self.rung.clear()

    def wait(self, timeout: float | None = None) -> bool:
        self.looks.release()
        return self.rung.wait(timeout)


@pytest.mark.proves("execution.a_kept_call_stops_when_its_bell_rings_with_its_flag")
def test_a_kept_call_stops_when_its_bell_rings_with_its_flag(tmp_path):
    """A kept call stops once its worker's bell rings with the call's own flag set; a ring for
    another call leaves it running, and the call's end releases its listener, even when the end
    and its ring land just before the listener clears the bell."""
    flag, bell, interrupted = tmp_path / "cancel", _Bell(), threading.Event()
    with worker_cancellation(str(flag), bell), interruptible(interrupted.set):
        assert bell.looks.acquire(timeout=5)  # listening, its flag not set
        bell.set()  # a ring for another call
        assert bell.looks.acquire(timeout=5) and stop_reason() is None
        flag.touch()
        bell.set()
        assert interrupted.wait(5) and stop_reason() == CANCELLED
    assert not [t for t in threading.enumerate() if t.name == "execution-bell"]
    bell, clearing = _Bell(), threading.Event()
    with worker_cancellation(str(tmp_path / "other"), bell):
        assert bell.looks.acquire(timeout=5)
        bell.before_clear = lambda: bell.rung.clear() or clearing.set() or bell.rung.wait(5)
        bell.set()  # a ring for another call; the call ends before the listener clears it
        assert clearing.wait(5)
    assert not [t for t in threading.enumerate() if t.name == "execution-bell"]


class _Ended(Exception):
    """Stands in for the worker's exit, so the test process itself goes on."""


@pytest.mark.proves("task_control.a_worker_ends_with_its_parent")
@pytest.mark.parametrize(
    "parent",
    [
        pytest.param(SimpleNamespace(sentinel=7), id="blocks-on-the-parents-sentinel"),
        pytest.param(None, id="no-parent-ends-at-once"),
    ],
)
def test_a_kept_worker_ends_when_its_parent_ends(monkeypatch, parent):
    """A kept worker blocks on its parent's sentinel, with no loop or timer, and ends with
    code 3 when it returns; a worker with no parent ends at once."""
    waited: list[list[int]] = []

    def ended(code: int) -> None:
        raise _Ended(code)

    monkeypatch.setattr(child_process.multiprocessing, "parent_process", lambda: parent)
    monkeypatch.setattr(child_process.multiprocessing.connection, "wait", waited.append)
    monkeypatch.setattr(child_process, "os", SimpleNamespace(_exit=ended))  # its exit, recorded
    with pytest.raises(_Ended, match="3"):
        child_process.watch_parent()
    assert waited == ([] if parent is None else [[7]])


@pytest.mark.proves("task_control.a_wedged_worker_is_ended_by_name")
@pytest.mark.parametrize(
    ("used", "ended"),
    [
        pytest.param([3.0] * 9, ["terminated", "shut down"], id="no-cpu-past-the-bound-is-ended"),
        pytest.param([1.0, 2.0, 3.0, 4.0], [], id="a-call-using-cpu-is-waited-for"),
        pytest.param([None] * 9, ["terminated", "shut down"], id="a-worker-never-started-is-ended"),
    ],
)
def test_a_worker_that_makes_no_progress_is_ended_and_its_call_interrupted(
    tmp_path, monkeypatch, used, ended
):
    """A call whose worker uses no CPU for longer than its bound ends that worker's process and
    is interrupted by name; a worker that keeps using CPU is waited for to its answer."""
    clock, cpu, ends = count(0, 100), iter(used), []
    monkeypatch.setattr(child.time, "monotonic", lambda: next(clock))
    monkeypatch.setattr(child, "cpu_seconds_of", lambda _pid: next(cpu))
    monkeypatch.setattr(
        child.spawn, "stop_pool", lambda _pool, **_kwargs: ends.append("terminated")
    )

    class _Running:
        def result(self, timeout: float) -> dict:
            if next(polls) == len(used) - 1:
                return {"status": "OK"}
            raise child.FutureTimeout

    class _Pool:
        def __init__(self) -> None:
            self._processes = {7: SimpleNamespace(pid=7)}

        def shutdown(self, *, wait: bool, cancel_futures: bool) -> None:
            ends.append("shut down")

    polls = count()
    pool = cast("ProcessPoolExecutor", _Pool())
    monkeypatch.setitem(child._BUSY, pool, 1)
    submitted = child._Submitted(2, pool, cast("Future", _Running()))
    if ended:
        with pytest.raises(child.ChildInterrupted, match=r"task_control\.child_wedged"):
            child._waited(submitted, tmp_path / "cancel", None)
    else:
        assert child._waited(submitted, tmp_path / "cancel", None) == {"status": "OK"}
    assert ends == ended
    assert (pool in child._BUSY) == (not ended)


@pytest.mark.proves("task_control.a_failed_worker_stop_keeps_its_owner")
def test_a_failed_task_worker_stop_leaves_only_that_pool_owned(monkeypatch):
    """The other pool is joined; the failed pool is stopped again until the bound, then refused
    with its cause, and stays with the Task's worker owner."""
    stopped = []
    failure = OSError("worker_stop_unconfirmed")

    class Pool:
        def shutdown(self, **options):
            stopped.append(options)

    first, second, lease = object(), Pool(), object()
    monkeypatch.setattr(child, "task_resource_owner", lambda: lease)
    monkeypatch.setattr(child, "RETIRING_WAIT_SECONDS", 20.0)
    monkeypatch.setattr(child, "RETIRING_RETRY_SECONDS", 0.05)
    tried = []

    def clock():
        """The bound passes once the stop was tried twice, however slowly this machine runs."""
        return time.monotonic() + (child.RETIRING_WAIT_SECONDS if len(tried) > 1 else 0.0)

    monkeypatch.setattr(child, "time", SimpleNamespace(**{**vars(time), "monotonic": clock}))

    def stop(pool, *, deadline):
        assert deadline > 0
        if pool is first:
            tried.append(pool)
            raise failure
        stopped.append(pool)

    monkeypatch.setattr(child.spawn, "stop_pool", stop)
    try:
        with (
            pytest.raises(child_process.TreeNotStopped, match="worker_stop_unconfirmed"),
            child.warm_child_workers(0, modules=()),
        ):
            child._TASK_WORKERS[lease].pools.update({1: first, 2: second})
        assert len(tried) > 1
        assert stopped == [second, {"wait": True, "cancel_futures": True}]
        assert child._TASK_WORKERS[lease].pools == {1: first}
    finally:
        child._TASK_WORKERS.pop(lease, None)
