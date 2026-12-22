"""A background loop's failed turn ends neither the loop nor its Host."""

import threading
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from datetime import datetime, timedelta
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast
from uuid import uuid4

import pytest

from alphalattice.control.product_host import serving
from alphalattice.control.product_host.composition.task_supervision import TaskSupervisor
from alphalattice.control.product_host.maintenance.signals import (
    MaintenanceBackgroundHost,
    MaintenanceWakeController,
)
from alphalattice.control.task_control import child
from alphalattice.interface.local_application import dispatcher, web
from alphalattice.interface.local_application.dispatcher import CommandAdmission
from alphalattice.kernel.clock import utc_now
from alphalattice.kernel.execution import (
    ExecutionHeartbeat,
    ExecutionPool,
    Loop,
    Timers,
    failing_loops,
)
from tests._support.portfolio_strategy_lab_fixtures import live  # noqa: F401
from tests.integration.product_host.test_local_web_service import _json

TEST_SOURCE = "src/alphalattice/control/product_host/serving.py"
WAIT = 20.0


class Turn:
    """One loop's turn: its first `failures` calls raise, and a later one works."""

    def __init__(self, failures: float) -> None:
        self.failures, self.calls = failures, 0
        self.third, self.worked = threading.Event(), threading.Event()

    def __call__(self, *_: object, **__: object) -> None:
        self.calls += 1
        if self.calls >= 4:  # the third failure is counted once the next turn begins
            self.third.set()
        if self.calls <= self.failures:
            raise OSError("qa turn failed")
        self.worked.set()


@contextmanager
def _run(name: str, run: Callable[[threading.Event], None]) -> Iterator[None]:
    stop = threading.Event()
    thread = threading.Thread(target=run, args=(stop,), name=name, daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join(WAIT)


def _trim(turn: Turn, _tmp: Path) -> Any:
    session = cast(Any, SimpleNamespace(seconds_to_trim=lambda: 0.01, trim_idle=turn))
    wake = threading.Event()
    return _run("qa", lambda s: serving._trim_until_stopped(session, s, wake, at_terminal=False))


def _idle_stop(turn: Turn, _tmp: Path) -> Any:
    host = SimpleNamespace(dispatcher=SimpleNamespace(_idle_expired=turn), idle_timeout_seconds=9)
    return _run("qa", lambda s: serving._stop_when_idle(cast(Any, host), s, bool, lambda: None))


@contextmanager
def _heartbeat(turn: Turn, _tmp: Path) -> Iterator[None]:
    pool = ExecutionPool(1)
    with pool.running(uuid4(), None, ExecutionHeartbeat(turn, 0.005, "qa")):
        yield
    pool.close()


@contextmanager
def _timers(turn: Turn, _tmp: Path, *, clock: bool = False) -> Iterator[None]:
    """The failing job beside one whose own time must be kept."""
    kept = threading.Event()

    def read() -> datetime:
        if clock:
            turn()
        return utc_now()

    with closing(Timers()) as timers:
        timers.job("qa", read, (lambda: None) if clock else turn).arm(utc_now())
        timers.job("qa-beside", utc_now, kept.set).arm(utc_now() + timedelta(seconds=0.05))
        assert kept.wait(WAIT), "one job's failure kept another's wake"
        yield


@contextmanager
def _maintenance(turn: Turn, _tmp: Path, *, clock: bool = False) -> Iterator[None]:
    """With `clock`, the first reading after each run fails too."""
    read_after = [0]

    def read() -> datetime:
        if clock and turn.calls != read_after[0]:
            read_after[0] = turn.calls
            raise OSError("qa turn failed")
        return utc_now()

    with closing(Timers(recheck_seconds=0.01)) as timers:
        wake = MaintenanceWakeController()
        wake.set_next_due(utc_now())
        with closing(
            MaintenanceBackgroundHost(
                wake=wake, run_once=turn, clock=read, timers=timers, name="qa"
            )
        ) as host:
            host.start()
            yield


@contextmanager
def _supervisor(turn: Turn, tmp: Path) -> Iterator[None]:
    passes = SimpleNamespace(observe_while_awake=lambda action: action())
    host = SimpleNamespace(workspace_session=SimpleNamespace(workspace=tmp), dispatcher=passes)
    with closing(Timers(recheck_seconds=0.01)) as timers:
        supervisor = TaskSupervisor(cast(Any, host), interval=0.01, timers=timers)
        cast(Any, supervisor).supervise_once = turn
        supervisor.start()
        yield
        supervisor.stop()


_LOOPS: dict[str, tuple[str, str, Callable[..., Any]]] = {
    "trim": ("host-trim", "qa", _trim),
    "idle-stop": ("host-idle-stop", "qa", _idle_stop),
    "heartbeat": ("qa", "qa", _heartbeat),
    "timer": ("timer qa", "timers", _timers),
    "timer-clock": ("timer qa clock", "timers", partial(_timers, clock=True)),
    "maintenance": ("qa", "qa", _maintenance),
    "maintenance-clock": ("qa", "qa", partial(_maintenance, clock=True)),
    "supervisor": ("guanyin-supervisor", "guanyin-supervisor", _supervisor),
}
"""Each loop's name in the Host's state, its thread's and what runs it."""


@pytest.mark.proves("product_host.no_background_failure_ends_the_host")
@pytest.mark.parametrize("failures", [1, float("inf")], ids=["once", "forever"])
@pytest.mark.parametrize("loop", _LOOPS, ids=str)
def test_a_loop_whose_turn_fails_keeps_its_schedule(monkeypatch, tmp_path, loop, failures) -> None:
    """One failure is followed by a turn that works; a lasting one is named with its cause."""
    for pause in ("first", "longest"):
        monkeypatch.setitem(cast(Any, Loop.__init__).__kwdefaults__, pause, 0.001)
    name, thread, running = _LOOPS[loop]
    turn = Turn(failures)
    with running(turn, tmp_path):
        assert (turn.worked if failures == 1 else turn.third).wait(WAIT), turn.calls
        assert thread in {each.name for each in threading.enumerate()}
        named = [row["cause"] for row in failing_loops() if row["loop"] == name]
        assert named == ([] if failures == 1 else ["OSError: qa turn failed"])


@pytest.mark.proves("product_host.no_background_failure_ends_the_host")
def test_a_host_answers_past_each_failure_of_its_own_upkeep(live, monkeypatch) -> None:  # noqa: F811
    """After each the same Host takes a write, and its state names what keeps failing."""
    live.web.application.route("POST", "/api/qa-write", mutates=True)(lambda *_: {"written": True})
    ticks = [live.dispatcher._last_needed]
    monkeypatch.setattr(dispatcher, "monotonic", lambda: ticks[0])

    def writes() -> bool:
        return bool(_json(live, "/api/qa-write", method="POST", payload={})["written"])

    late = Turn(1)
    monkeypatch.setattr(child, "retire_idle_workers", lambda *_: late())
    ticks[0] += 1801
    with pytest.raises(OSError, match="qa turn failed"):
        live.trim_idle()
    assert writes() and not live.dispatcher._deep_trimmed
    ticks[0] += 1801
    assert live.trim_idle() and late.calls == 2 and writes()

    kept = live._kept

    def half_way() -> None:
        kept()
        raise OSError("qa suspension failed")

    live._kept = half_way
    ticks[0] += 121
    with pytest.raises(OSError, match="qa suspension failed"):
        live.trim_idle()
    assert live.session.writer_lease.held and live.dispatcher._idle_resume is None and writes()

    idle, wakes, accepts = Turn(3), Turn(3), Turn(1)
    live.dispatcher.on_idle = idle
    done = SimpleNamespace(command_kind="qa_done", execute=lambda _task: None)
    for _ in range(3):
        done.admit = partial(CommandAdmission, task_id=uuid4(), lifecycle="QUEUED")
        task = live.dispatcher.submit(done).task_id
        live.dispatcher.drain_for_tests()
        assert "idle" not in str(live.dispatcher.failure(task))  # never the Task's before it
    live.activity.drain_wakes()  # the Tasks' own
    for _ in range(3):
        cast(Any, live.activity)._wake_sender.submit(live.activity._wake_step, wakes)
    live.activity.drain_wakes()
    state = live.activity.observer_state()["host"]
    failing = {row["loop"]: row["cause"] for row in cast(Any, state)["failing_loops"]}
    assert failing["codex-wake"] == failing["idle-work"] == "OSError: qa turn failed"

    select = web.select

    def refused_once(*given: Any) -> Any:
        accepts()
        return select(*given)

    monkeypatch.setattr(web, "select", refused_once)
    assert writes() and accepts.worked.wait(WAIT) and writes()


@pytest.mark.proves("product_host.no_background_failure_ends_the_host")
def test_an_idle_stop_waits_for_the_request_being_answered(live, monkeypatch) -> None:  # noqa: F811
    """A read of forty seconds is no activity, and its answer is still being sent."""
    ticks = [live.dispatcher._last_needed + 901]
    monkeypatch.setattr(dispatcher, "monotonic", lambda: ticks[0])
    with live.dispatcher.serving_request(resume_writer=False):
        ticks[0] += 40
        assert not live.dispatcher._idle_expired(900, lambda: False)
    assert live.dispatcher._idle_expired(900, lambda: False)
