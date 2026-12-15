"""A Host's stop leaves no Task thread or child process running, within its bound.

Each row is one boundary of the stop: an idle Host, a Task inside a slow provider call, a Task
waiting on its events, an upgrade in flight, an open reader, a repeated stop while draining, and
a child tree whose Task never reaches a safe point (a served Host process, which its stop ends);
and a Host owner a killed Task's resumption composed, which the next request still reaches.
"""

from __future__ import annotations

import os
import re
import socket
import subprocess
import sys
import textwrap
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit
from uuid import UUID, uuid4

import psutil
import pytest

from alphalattice.capabilities.domain_contracts import host_stop
from alphalattice.capabilities.domain_contracts.bounded_memo import BoundedMemo
from alphalattice.control.product_host.composition.local_web_session import (
    HostStopExpired,
    LocalPortfolioWebSession,
)
from alphalattice.control.product_host.composition.research_experiments import (
    ResearchExperimentApplication,
)
from alphalattice.interface.local_application.dispatcher import CommandAdmission
from alphalattice.kernel.execution import EVENTS
from alphalattice.kernel.resources import (
    ResourceAmounts,
    ResourceLease,
    ResourceLeftOpen,
    register_task_resource,
    task_resource_lifetime,
    use_resource_lease,
)
from tests.portfolio_strategy_lab.local_web_support import _manifest, _resolved, _Resolver

TEST_SOURCE = "src/alphalattice/control/product_host/composition/local_web_session.py"
ROOT = Path(__file__).resolve().parents[4]


def _workers() -> set[threading.Thread]:
    """The non-daemon threads alive now: a Host's Task and pool workers are among them."""
    return {
        thread
        for thread in threading.enumerate()
        if thread.is_alive() and not thread.daemon and thread is not threading.main_thread()
    }


class _Host:
    """One in-process Host session, stopped as the launcher stops it: the stop is read, then the
    dispatcher drains (the HOST_STOPPING answer's finishing Tasks), then the session stops."""

    def __init__(self, tmp_path: Path) -> None:
        workspace = tmp_path / "workspace"
        workspace.mkdir()
        self.options = {"workspace": workspace, "workspace_manifest": _manifest("qa-host-stop")}
        self.stopping = threading.Event()
        self.session = LocalPortfolioWebSession(**self.options, resolver=_Resolver(_resolved()))
        self.session.stop_requested = self.stopping.is_set
        self.before = _workers()
        self.url = self.session.start()

    def host_stop(self) -> list[str] | None:
        self.stopping.set()
        return self.session.dispatcher._begin_drain()

    def submit(self, execute: Callable[[UUID], None]) -> str:
        class _Command:
            command_kind = "qa_host_stop_command"

            def admit(self) -> CommandAdmission:
                return CommandAdmission(task_id=uuid4(), lifecycle="QUEUED")

            def execute(self, task_id: UUID) -> None:
                execute(task_id)

        return str(self.session.dispatcher.submit(_Command()).task_id)

    def stopped_within(self, seconds: float) -> float:
        """Stop, and prove that no thread the Host started still runs once it returns."""
        began = time.monotonic()
        self.session.stop()
        took = time.monotonic() - began
        assert took < seconds
        assert self.session.session is None
        left = {thread for thread in _workers() - self.before if thread.is_alive()}
        assert not left, sorted(thread.name for thread in left)
        return took


@contextmanager
def _host(tmp_path: Path) -> Iterator[_Host]:
    host = _Host(tmp_path)
    try:
        yield host
    finally:
        host.stopping.set()
        with suppress(Exception):
            host.session.stop()


@pytest.mark.proves("product_host.a_host_stop_leaves_no_work_running")
def test_an_idle_host_stops_with_nothing_left_running(tmp_path):
    """An idle Host's stop finishes no Task and leaves no thread it started running."""
    with _host(tmp_path) as host:
        assert host.host_stop() == []
        host.stopped_within(host_stop.HOST_STOP_SECONDS)


@pytest.mark.proves("product_host.a_host_stop_leaves_no_work_running")
def test_a_task_inside_a_slow_provider_call_ends_at_its_next_ticker(tmp_path):
    """A Task inside a slow provider loop ends at its next ticker's safe point, keeping the
    tickers it finished, and the stop returns within seconds."""
    tickers = [f"T{index:02d}" for index in range(40)]
    downloaded: list[str] = []
    second = threading.Event()

    def download(task_id: UUID) -> None:
        del task_id
        for ticker in tickers:
            host_stop.checkpoint()  # the provider loop's safe point, per ticker
            time.sleep(0.2)  # the provider's call for one ticker
            downloaded.append(ticker)
            if len(downloaded) == 2:
                second.set()

    with _host(tmp_path) as host:
        task = host.submit(download)
        assert second.wait(20)
        assert host.host_stop() == [task]
        host.stopped_within(5.0)
        kept = len(downloaded)
        assert 2 <= kept < len(tickers)  # what it finished is kept; the rest waits for resumption
        assert downloaded == tickers[:kept]


@pytest.mark.proves("product_host.a_host_stop_leaves_no_work_running")
def test_a_task_waiting_on_its_events_is_woken_by_the_drain(tmp_path):
    """A Task waiting on its own events is woken by the drain and ends at its safe point."""
    waiting = threading.Event()
    woken: list[bool] = []

    def wait_on_events(task_id: UUID) -> None:
        with EVENTS.subscribed(("task", str(task_id))) as heard:
            waiting.set()
            heard.wait(0, timeout=60.0, what="the Task's own events")
        woken.append(True)
        host_stop.checkpoint()

    with _host(tmp_path) as host:
        task = host.submit(wait_on_events)
        assert waiting.wait(20)
        assert host.host_stop() == [task]
        host.stopped_within(5.0)
        assert woken == [True]


@pytest.mark.proves("product_host.a_host_stop_leaves_no_work_running")
def test_an_upgrade_in_flight_reaches_its_safe_point_before_the_stop_returns(tmp_path):
    """An upgrade in flight reaches its safe point and is joined before the stop returns."""
    with _host(tmp_path) as host:
        reached: list[bool] = []

        def upgrade() -> None:
            reached.append(host.stopping.wait(60.0))  # its safe point: the Host's stop

        host.session._upgrading = threading.Thread(target=upgrade, name="first-start-upgrade")
        host.session._upgrading.start()
        host.host_stop()
        host.stopped_within(5.0)
        assert reached == [True]


@pytest.mark.proves("product_host.a_host_stop_leaves_no_work_running")
def test_an_open_reader_does_not_hold_a_stopped_host(tmp_path):
    """A reader connection left open on the Host does not keep it serving past its stop."""
    with _host(tmp_path) as host:
        address = urlsplit(host.url)
        assert address.hostname is not None and address.port is not None
        with socket.create_connection((address.hostname, address.port), timeout=10) as reader:
            # An open keep-alive reader that has asked nothing yet, as a page left open holds it.
            reader.sendall(b"GET /api/session HTTP/1.1\r\nHost: localhost\r\n")
            host.host_stop()
            host.stopped_within(host_stop.HOST_STOP_SECONDS)


@pytest.mark.proves("product_host.a_host_stop_leaves_no_work_running")
def test_a_repeated_stop_while_draining_names_the_same_work_and_keeps_the_lease(tmp_path):
    """A second stop while draining answers the same finishing Task; a stop past its bound
    names that Task and keeps the lease, and the stop completes once the Task ends."""
    release = threading.Event()
    running = threading.Event()

    def held(task_id: UUID) -> None:
        del task_id
        running.set()
        release.wait(60.0)

    with _host(tmp_path) as host:
        task = host.submit(held)
        assert running.wait(20)
        assert host.host_stop() == [task]
        assert host.host_stop() == [task]  # a second stop answers the same finishing Task
        with pytest.raises(HostStopExpired, match=rf"writer_still_live: tasks \['{task}'\]"):
            host.session.stop(timeout=0.2)
        assert host.session.session is not None  # the lease stays held while the Task runs
        contender = LocalPortfolioWebSession(**host.options, resolver=_Resolver(_resolved()))
        with pytest.raises(RuntimeError, match="writer_already_owned"):
            contender.start()
        release.set()
        host.stopped_within(host_stop.HOST_STOP_SECONDS)


_SERVED_HOST = textwrap.dedent(
    """
    import subprocess, sys, threading, time
    from pathlib import Path
    from uuid import uuid4

    from alphalattice.control.product_host.composition.local_web_session import (
        LocalPortfolioWebSession,
    )
    from alphalattice.control.product_host.composition.web_launcher import served_process
    from alphalattice.interface.local_application.dispatcher import CommandAdmission
    from tests.portfolio_strategy_lab.local_web_support import _manifest, _resolved, _Resolver

    workspace, child_record = Path(sys.argv[1]), Path(sys.argv[2])
    STOP_SECONDS = float(sys.argv[3])
    running = threading.Event()

    class NeverSafe:
        command_kind = "qa_never_safe_command"

        def admit(self):
            return CommandAdmission(task_id=uuid4(), lifecycle="QUEUED")

        def execute(self, task_id):
            # A tree of two that runs until it is ended: the child starts a grandchild, and each
            # waits on the input its parent holds.
            hidden = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            grandchild = (
                "import subprocess, sys; "
                "g = subprocess.Popen([sys.executable, '-c', 'import sys; sys.stdin.read()'], "
                f"stdin=subprocess.PIPE, creationflags={hidden}); "
                "print(g.pid, flush=True); sys.stdin.read()"
            )
            child = subprocess.Popen(
                [sys.executable, "-c", grandchild],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                text=True,
                creationflags=hidden,
            )
            below = child.stdout.readline().strip()
            child_record.write_text(f"{child.pid} {below}", encoding="utf-8")
            running.set()
            threading.Event().wait()  # it never reaches a safe point

    stopping = threading.Event()
    with served_process():
        session = LocalPortfolioWebSession(
            workspace=workspace,
            workspace_manifest=_manifest("qa-host-stop-served"),
            resolver=_Resolver(_resolved()),
        )
        session.stop_requested = stopping.is_set
        session.start()
        try:
            task = session.dispatcher.submit(NeverSafe()).task_id
            assert running.wait(60)
            print("task", task, flush=True)
            stopping.set()
            session.dispatcher._begin_drain()
        finally:
            print("stopping", time.monotonic(), flush=True)
            session.stop(timeout=STOP_SECONDS)
    print("unreached: the stop returned", flush=True)
    """
)


@pytest.mark.proves("product_host.a_host_stop_leaves_no_work_running")
def test_a_served_host_whose_task_never_stops_ends_its_tree_and_itself(tmp_path):
    """A served Host whose Task never reaches a safe point ends within its stop's bound, from
    the stop to the process's exit: it names the Task, ends the tree of two the Task started,
    and exits."""
    from alphalattice.control.product_host.composition.web_launcher import STOP_EXPIRED_EXIT

    bound = 2.0
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    child_record = tmp_path / "child.pid"
    script = tmp_path / "served_host.py"
    script.write_text(_SERVED_HOST, encoding="utf-8")
    environment = {
        **os.environ,
        "PYTHONPATH": os.pathsep.join([str(ROOT / "src"), str(ROOT)]),
    }
    ended = subprocess.run(
        [sys.executable, str(script), str(workspace), str(child_record), str(bound)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=environment,
        cwd=ROOT,
        stdin=subprocess.DEVNULL,
        timeout=120,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    exited_at = time.monotonic()  # one machine's monotonic clock, which every process shares
    lines = ended.stdout.splitlines()
    code = ended.returncode
    stopped_at = next(
        (float(line.split()[1]) for line in lines if line.startswith("stopping ")), None
    )
    output = ended.stdout + ended.stderr
    assert code == STOP_EXPIRED_EXIT, output
    assert stopped_at is not None, output
    # The stop's bound holds the drain, the tree's end and the exit; the last second is the
    # time the system takes to report an exited process.
    assert exited_at - stopped_at < bound + 1.0, output
    task = next(line.split()[1] for line in lines if line.startswith("task "))
    tree = [int(pid) for pid in child_record.read_text(encoding="utf-8").split()]
    assert len(tree) == 2, tree
    assert f"writer_still_live: tasks ['{task}']" in output
    ended = re.search(r"ended child processes \[([\d, ]*)\]", output)
    assert ended is not None, output
    assert set(tree) <= {int(pid) for pid in ended.group(1).split(", ")}
    assert "unreached" not in output
    for pid in tree:
        assert not psutil.pid_exists(pid) or psutil.Process(pid).status() == psutil.STATUS_ZOMBIE


_REFUSED_CLOSE = textwrap.dedent(
    """
    from contextlib import contextmanager

    from alphalattice.control.product_host.composition import web_launcher
    from alphalattice.control.product_host.composition.local_web_session import HostStopExpired
    from alphalattice.kernel.execution.spawn import TreeNotStopped

    @contextmanager
    def refusing_tree(*_args, **_kwargs):
        yield
        raise TreeNotStopped("spawn.tree_not_stopped: Host observer still retiring by its path")

    web_launcher.spawn.current_tree = refusing_tree  # its close cannot confirm its observer
    with web_launcher.served_process():
        raise HostStopExpired("local_web_session.writer_still_live: tasks [t]")
    print("unreached: the process outlived its stop", flush=True)
    """
)


@pytest.mark.proves("product_host.a_host_stop_leaves_no_work_running")
def test_a_serving_close_refused_at_the_stops_deadline_is_named_and_the_host_still_exits(tmp_path):
    """A stop past its bound ends the process even when the serving scope's close, spending
    only what the stop's deadline left, cannot confirm its observer by then: the refusal is
    named beside what still runs, and the exit code is the stop's own."""
    from alphalattice.control.product_host.composition.web_launcher import STOP_EXPIRED_EXIT

    script = tmp_path / "refused_close.py"
    script.write_text(_REFUSED_CLOSE, encoding="utf-8")
    ended = subprocess.run(
        [sys.executable, str(script)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={**os.environ, "PYTHONPATH": os.pathsep.join([str(ROOT / "src"), str(ROOT)])},
        cwd=ROOT,
        stdin=subprocess.DEVNULL,
        timeout=120,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    assert ended.returncode == STOP_EXPIRED_EXIT, ended.stderr[-2000:]
    assert ended.stdout.strip() == (
        "local_web_session.writer_still_live: tasks [t]; the serving tree's close refused: "
        "spawn.tree_not_stopped: Host observer still retiring by its path"
    )


@pytest.mark.proves("product_host.a_host_owner_outlives_the_task_that_composed_it")
def test_a_host_owner_a_task_composed_serves_the_requests_after_that_task(tmp_path):
    """A restored workspace's resumed Task composed the Host's experiments owner: once that Task
    ended, the next request (its `workspace show`) still reads the owner's checked plans, and a
    Task's own cache reached after it is refused naming that cache without its path."""
    lease = ResourceLease(uuid4(), ResourceAmounts(cpu=1))
    with use_resource_lease(lease), task_resource_lifetime(strict=False):
        experiments = ResearchExperimentApplication(
            session=SimpleNamespace(workspace=tmp_path),
            manifest=_manifest("qa-restored"),
            dispatcher=None,
            clock=lambda: datetime.now(UTC),
        )
    key = (uuid4(), "plan", "actor", "contract")
    experiments._task_plans[key] = ("plan", "binding")  # a request after the Task, in no Task
    assert experiments._task_plans.get(key) == ("plan", "binding")
    # The Task's own cache, reached after it, is refused naming it, with no absolute path.
    with use_resource_lease(lease), task_resource_lifetime(strict=False):
        task_cache: BoundedMemo[str, int] = BoundedMemo()
    with pytest.raises(ResourceLeftOpen) as refused:
        task_cache["key"] = 1
    named = refused.value.resource
    assert named is not None and os.sep not in named and "/" not in named
    expected = rf"cache at test_local_web_session\.py:\d+, task {lease.holder}"
    assert re.fullmatch(expected, named), named

    # A Task resource whose cleanup fails is refused naming it too.
    def refuse_close() -> None:
        raise OSError("still held")

    with (
        pytest.raises(ResourceLeftOpen) as failed,
        use_resource_lease(lease),
        task_resource_lifetime(strict=True),
    ):
        register_task_resource("handle", refuse_close, settle_on_success=lambda: None)
    expected = rf"handle at test_local_web_session\.py:\d+, task {lease.holder}"
    assert re.fullmatch(expected, failed.value.resource or ""), failed.value
