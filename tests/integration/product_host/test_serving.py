"""A background loop's failed turn ends neither the loop nor its Host."""

import json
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

from alphalattice.capabilities.domain_contracts.waits import wait_until
from alphalattice.control.product_host import serving
from alphalattice.control.product_host.composition.task_supervision import TaskSupervisor
from alphalattice.control.product_host.maintenance.signals import (
    MaintenanceBackgroundHost,
    MaintenanceWakeController,
)
from alphalattice.control.task_control import child
from alphalattice.interface.local_application import dispatcher, thin_cli, web
from alphalattice.interface.local_application.dispatcher import CommandAdmission
from alphalattice.kernel.clock import utc_now
from alphalattice.kernel.execution import (
    ExecutionHeartbeat,
    ExecutionPool,
    Loop,
    Timers,
    failing_loops,
)
from alphalattice.kernel.storage import host_lease_path, lock_byte
from tests._support.portfolio_strategy_lab_fixtures import live  # noqa: F401
from tests.integration.product_host.test_local_web_service import _json, _request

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
            raise OSError("C:/private/qa turn failed")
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
def _supervisor(turn: Turn, tmp: Path, *, arming: bool = False) -> Iterator[None]:
    """With `arming`, the next pass's time cannot be armed, so no timer ever wakes it."""
    passes = SimpleNamespace(observe_while_awake=lambda action: action())
    host = SimpleNamespace(workspace_session=SimpleNamespace(workspace=tmp), dispatcher=passes)
    with closing(Timers(recheck_seconds=0.01)) as timers:
        supervisor = TaskSupervisor(cast(Any, host), interval=0.01, timers=timers)
        cast(Any, supervisor).supervise_once = (lambda: None) if arming else turn
        if arming:
            refused = SimpleNamespace(arm=lambda at: None if at is None else turn())
            cast(Any, supervisor)._timer = refused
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
    "supervisor-arming": (
        "guanyin-supervisor",
        "guanyin-supervisor",
        partial(_supervisor, arming=True),
    ),
}
"""Each loop's name in the Host's state, its thread's and what runs it."""


@pytest.fixture
def short_pauses(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every loop made after this one waits a hundredth of a second after a failure."""
    for pause in ("first", "longest"):
        monkeypatch.setitem(cast(Any, Loop.__init__).__kwdefaults__, pause, 0.01)


@pytest.mark.usefixtures("short_pauses")
@pytest.mark.proves("product_host.no_background_failure_ends_the_host")
@pytest.mark.parametrize("failures", [1, float("inf")], ids=["once", "forever"])
@pytest.mark.parametrize("loop", _LOOPS, ids=str)
def test_a_loop_whose_turn_fails_keeps_its_schedule(tmp_path, loop, failures) -> None:
    """One failure is followed by a turn that works; a lasting one is named by its class."""
    name, thread, running = _LOOPS[loop]
    turn = Turn(failures)
    with running(turn, tmp_path):
        assert (turn.worked if failures == 1 else turn.third).wait(WAIT), turn.calls
        assert thread in {each.name for each in threading.enumerate()}
        named = [row["failure_type"] for row in failing_loops() if row["loop"] == name]
        assert named == ([] if failures == 1 else ["OSError"])


def _ends_at_once() -> Any:
    """A command whose Task does nothing."""
    admission = CommandAdmission(task_id=uuid4(), lifecycle=cast(Any, "QUEUED"))
    return SimpleNamespace(
        command_kind="qa_done", admit=lambda: admission, execute=lambda _task: None
    )


@pytest.mark.usefixtures("short_pauses")
@pytest.mark.proves("product_host.no_background_failure_ends_the_host")
def test_work_that_failed_comes_back_with_no_further_event(live, monkeypatch) -> None:  # noqa: F811
    """One Task ends, then nothing: the Host's upkeep comes back until it works. A road's advance
    is not tried again by itself; the state names both by class until a turn of each works."""
    idle, road = Turn(float("inf")), Turn(float("inf"))
    monkeypatch.setattr(live.operations.roads, "advance", road)
    live.dispatcher.on_idle = idle

    def failing() -> dict[str, Any]:
        rows = cast(Any, live.activity.observer_state()["host"]).get("failing_loops", ())
        return {row["loop"]: row for row in rows if row["loop"] in {"codex-wake", "idle-work"}}

    live.dispatcher.submit(_ends_at_once())
    assert idle.third.wait(WAIT)
    live.activity.drain_wakes()  # the ended Task's own
    for _ in range(3):
        live.activity.queue_road_advance("qa-road")
    live.activity.drain_wakes()
    assert road.calls == 3
    named = failing()
    assert {row["failure_type"] for row in named.values()} == {"OSError"} and len(named) == 2
    assert "private" not in str(live.activity.observer_state())
    idle.failures = 0
    live.activity.replay_wakes()
    assert idle.worked.wait(WAIT) and road.calls == 3
    wait_until(lambda _: not failing(), timeout=WAIT, what="both named no more")


@pytest.mark.proves("product_host.no_background_failure_ends_the_host")
def test_a_host_answers_past_each_failure_of_its_own_upkeep(live, monkeypatch) -> None:  # noqa: F811
    """After each the same Host takes a write, and a failed idle turn waits its pause."""
    live.web.application.route("POST", "/api/qa-write", mutates=True)(lambda *_: {"written": True})
    ticks = [live.dispatcher._last_needed]
    monkeypatch.setattr(dispatcher, "monotonic", lambda: ticks[0])

    def writes() -> bool:
        written = bool(_json(live, "/api/qa-write", method="POST", payload={})["written"])
        wait_until(  # its scope ends after its answer is read: the clock moves only then
            lambda _: live.dispatcher.seconds_to_trim(120, 1800) is not None,
            timeout=WAIT,
            what="the write's scope to end",
        )
        return written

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

    idle, accepts = Turn(1), Turn(1)
    live.dispatcher.on_idle = idle
    for _ in range(2):
        task = live.dispatcher.submit(_ends_at_once()).task_id
        live.dispatcher.drain_for_tests()
        assert "qa turn" not in str(live.dispatcher.failure(task))  # never the Task's before it
    assert idle.calls == 1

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


@pytest.mark.proves("product_host.no_background_failure_ends_the_host")
def test_a_persons_input_keeps_the_host_and_moves_no_trim(live, monkeypatch) -> None:  # noqa: F811
    """What a person does on the page holds the Host for one idle span. A read holds nothing, the
    trims come when they would have, no writer opens for it, and a Host that stops refuses it."""
    held = live.dispatcher
    ticks = [held._last_needed]
    monkeypatch.setattr(dispatcher, "monotonic", lambda: ticks[0])
    assert _json(live, "/api/session")["instance"] == live.web.application.external_instance

    def quiet() -> float:
        """The next trim's moment, once the last request has ended."""
        wait_until(lambda _: held._foreground_idle(suspended=True), timeout=20, what="its end")
        return cast(float, held.seconds_to_trim(120, 1800))

    def reads() -> None:
        assert _json(live, "/api/session/reading", method="POST", payload={}) == {
            "status": "READING"
        }

    # A Host that stays puts its writer away at two idle minutes, whatever is done on the page.
    due = quiet()
    ticks[0] += 100
    reads()
    assert quiet() == pytest.approx(due - 100), "the trim did not move"
    ticks[0] += 21
    assert live.trim_idle() and not live.session.writer_lease.held
    reads()
    assert not live.session.writer_lease.held, "and the writer stays away"
    # One that does not stay ends 900 s after the last input, whatever is only read.
    _json(live, "/api/session")
    assert quiet() == pytest.approx(120)
    ticks[0] += 100
    reads()
    ticks[0] += 899
    assert _json(live, "/api/session")["session_token"]
    quiet()
    assert not held._idle_expired(900, lambda: False)
    ticks[0] += 1
    assert held._idle_expired(900, lambda: False)
    status, _, raw = _request(live, "/api/session/reading", method="POST", payload={})
    assert status == 400 and b"local_application.dispatcher_closed" in raw


@pytest.mark.proves("product_host.a_host_that_ended_stands_in_no_starts_way")
@pytest.mark.parametrize("taken", [False, True])
def test_a_host_that_ended_with_its_app_stands_in_no_starts_way(
    taken: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A Host its app ended leaves its record behind. With its root free the next start is given
    as the first was; a root taken meanwhile is another start's Host, still to be verified."""
    root, workspace = tmp_path / "data", (tmp_path / "old").resolve()
    monkeypatch.setenv("ALPHALATTICE_DATA_ROOT", str(root))
    left = {"schema_id": "local-research-connection", "workspace": str(workspace)}
    left |= {"workspace_id": "research-old", "url": "http://127.0.0.1:9/", "launch": "foreground"}
    left |= {"instance": "i" * 32, "token": "t" * 43, "build_version": "0.3.0"}
    record = thin_cli.endpoint_path(root, workspace)
    record.parent.mkdir(parents=True)
    record.write_text(json.dumps(left | {"build_code": "one", "build_stamp": None}), "utf-8")
    with host_lease_path(root).open("w+b", buffering=0) as lease:

        def denied(*_: object, **__: object) -> None:
            if taken:
                lock_byte(lease)
            raise PermissionError("local_web.detached_breakaway_denied")

        monkeypatch.setattr(serving.spawn, "detached", denied)
        asked = SimpleNamespace(workspace=workspace, no_browser=True, port=0)
        assert serving._detach(cast(Any, asked)) == 2
    refused = json.loads(capsys.readouterr().out)
    said = "serving_host_unverified" if taken else "detached_breakaway_denied"
    assert refused["failure_code"] == f"local_web.{said}"
