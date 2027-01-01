"""One event of a Task or a road reaches its Codex session once: in its turn, or by a wake."""

from __future__ import annotations

import subprocess
from collections import defaultdict
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from datetime import UTC, datetime, timedelta
from threading import Event, Thread
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest

from alphalattice.capabilities.domain_contracts import spawn
from alphalattice.control.product_host.composition import workspace_activity
from alphalattice.control.product_host.composition.session_wakes import RoadWake
from alphalattice.control.task_control.queue import write_queue_setting
from alphalattice.interface.local_application import cli_contract, thin_cli
from alphalattice.interface.local_application import client as client_module
from alphalattice.interface.local_application.client import LocalResearchClient
from alphalattice.interface.local_application.failure_codes import LocalResearchClientError
from alphalattice.kernel.config import AGENT_HOSTS, agent_hosts
from tests._support.portfolio_strategy_lab_fixtures import live as live
from tests.workspace_task_runner.task_control_support import task_contract

pytestmark = pytest.mark.usefixtures("native_host_services")

TEST_SOURCE = "src/alphalattice/control/product_host/composition/session_wakes.py"
NOW = datetime(2026, 12, 25, 14, 0, tzinfo=UTC)


class _Clock:
    """The Host's clock, moved by the test."""

    def __init__(self) -> None:
        self.now = NOW

    def __call__(self) -> datetime:
        return self.now


class _Desk:
    """A Host with a stand-in queue: its Tasks end, its sessions ask, its clock moves."""

    def __init__(self, live: Any, sent: list[tuple[str, str]]) -> None:
        self.live, self.sent = live, sent
        self.clock: _Clock = live.clock
        self.tasks: dict[str, Any] = {}
        self.arrived: defaultdict[str, Event] = defaultdict(Event)
        """Each session's first request at the Host."""
        self.answered: defaultdict[str, Event] = defaultdict(Event)
        """The end of that request, its answer sent or its client gone."""

    def watch(self) -> None:
        """Tell when a session's request arrives, and when the Host is done with it."""
        sessions = self.live.activity._sessions
        asking = sessions.asking

        @contextmanager
        def watched(session: tuple[str | None, str]) -> Iterator[None]:
            _, thread = session
            with asking(session):
                self.arrived[thread].set()
                yield
            self.answered[thread].set()

        sessions.asking = watched

    def task(self, name: str, *threads: str) -> str:
        """A Task each of these sessions registered its wake on."""
        envelope, goal, plan = task_contract(salt=f"{name}-{uuid4()}")
        registry = self.live.session.task_control_registry
        admitted = registry.admit(
            input_envelope=envelope, goal=goal, plan=plan, observed_at=self.clock()
        ).record
        self.tasks[name] = admitted
        for thread in threads:
            registry.register_wake(admitted.task_id, thread, name, observed_at=self.clock())
        return str(admitted.task_id)

    def end(self, name: str, *, heard: bool = True) -> None:
        """The Task ends; `heard`: the Host's hook sees it."""
        task = self.tasks[name]
        self.live.session.task_control_registry.request_cancel(
            task_id=task.task_id, expected_task_hash=task.record_hash, observed_at=self.clock()
        )
        if heard:
            self.hear(name)

    def hear(self, name: str) -> None:
        """The Host's own hook at the Task's end, once the wake thread has decided."""
        self.live.activity.command_returned("factor_research", self.tasks[name].task_id, None)
        self.live.activity.drain_wakes()

    def pass_time(self, seconds: float) -> None:
        """The clock moves on, and the timer's job runs at each due time it passes."""
        until, activity = self.clock.now + timedelta(seconds=seconds), self.live.activity
        timer = activity._sessions._timer
        while timer.due is not None and timer.due <= until:
            self.clock.now, at = timer.due, timer.due
            timer.arm(None)
            timer.fire()
            activity.drain_wakes()
            assert timer.due is None or timer.due > at
        self.clock.now = until

    def ask(self, thread: str, *, timeout: float = 30, **document: Any) -> dict[str, Any]:
        """One request the session's own command sends, until the Host is done with it."""
        self.answered[thread].clear()
        client = LocalResearchClient(self.live.workspace)
        client.sender = ("codex", thread)
        answer = client.exchange(document, timeout=timeout)[0]
        assert self.answered[thread].wait(30)
        return answer

    def read(self, thread: str, name: str, **fields: Any) -> dict[str, Any]:
        """The session's own read of the Task."""
        task_id = str(self.tasks[name].task_id)
        return self.ask(thread, operation="STATUS", task_id=task_id, **fields)

    def wake(self, name: str, thread: str) -> dict[str, Any]:
        """The Task's receipt of this session's wake."""
        registry = self.live.session.task_control_registry
        rows = registry.wake_registrations(self.tasks[name].task_id)
        return next(row for row in rows if row["thread_id"] == thread)


@pytest.fixture
def desk(live: Any, monkeypatch: pytest.MonkeyPatch) -> Iterator[_Desk]:
    """The Host, its queue replaced by a list of what was sent to which session."""
    sent: list[tuple[str, str]] = []

    run = spawn.run

    def queue(argv: list[str], **options: Any) -> Any:
        if argv[0] != "a-codex":
            return run(argv, **options)
        _codex, _queue, _to, thread, _with, message = argv
        sent.append((thread, message.rsplit(" ", 1)[-1]))
        said = f"Queued message item for thread {thread}."
        return subprocess.CompletedProcess(argv, 0, said, "")

    monkeypatch.setattr(spawn, "run", queue)
    monkeypatch.setattr(
        workspace_activity, "codex_command", lambda _path, **_: ("a-codex", "HOST_PATH")
    )
    # Every case's Task waits at once: the operator's setting, whatever `auto` gives this machine.
    runtime = live.session.task_control_registry.database_path.parent
    write_queue_setting(runtime, 12, chosen_by="HUMAN", chosen_at=live.clock())
    desk = _Desk(live, sent)
    desk.watch()
    yield desk


moved = pytest.mark.parametrize("live", [_Clock()], indirect=True, ids=["moved-clock"])


@moved
@pytest.mark.proves("composition.one_event_is_told_to_a_session_once")
def test_an_event_is_told_in_the_turn_or_by_one_wake(desk: _Desk) -> None:
    """Each session's own requests decide its wake: read, held, sent, and never both."""
    for name in ("in-flight", "after", "silent-before", "silent-after", "helped", "two-a", "two-b"):
        desk.task(name, name.split("-")[0] if name.startswith("two") else name)
    desk.pass_time(120)

    # Its wait was in flight at the event, and answered with it.
    waited: list[dict[str, Any]] = []
    wait = Thread(target=lambda: waited.append(desk.read("in-flight", "in-flight", wait_seconds=9)))
    wait.start()
    assert desk.arrived["in-flight"].wait(30)
    desk.end("in-flight")
    wait.join(30)
    assert waited[0]["lifecycle"] == "CANCELLED"

    # It asked something else just before, and reads the event a moment after it.
    desk.ask("after", operation="GOAL_LIST")
    desk.end("after")
    desk.pass_time(30)
    desk.read("after", "after")

    # Silent for a minute before the event: told at once.
    desk.end("silent-before")
    assert desk.sent == [("silent-before", "silent-before")]

    # At work at the event, silent from then on: told a minute after its last request.
    desk.ask("silent-after", operation="GOAL_LIST")
    desk.pass_time(20)
    desk.end("silent-after")
    desk.pass_time(39)
    assert len(desk.sent) == 1
    desk.pass_time(1)
    assert desk.sent[1:] == [("silent-after", "silent-after")]

    # A helper is a session of its own: its read leaves its lead's wake.
    desk.ask("helped", operation="GOAL_LIST")
    desk.end("helped")
    desk.read("a-helper", "helped")
    assert desk.wake("helped", "helped")["state"] == "PENDING"

    # Two Tasks at once: a read of one settles that one alone.
    desk.ask("two", operation="GOAL_LIST")
    desk.end("two-a")
    desk.end("two-b")
    desk.read("two", "two-a")
    desk.pass_time(300)
    assert sorted(desk.sent[2:]) == [("helped", "helped"), ("two", "two-b")]

    # A road's answer, and the date's update that road was given: one read tells of both.
    desk.ask("lead", operation="GOAL_LIST")
    road = _road(desk, {"update_task_id": desk.task("update", "lead")})
    desk.end("update")
    ledger = desk.live.operations.roads.ledger
    checkpoint = ledger.checkpoint(road, "JUDGEMENT", "briefs", {})
    desk.live.activity.queue_road_wake(road, RoadWake("lead", "the road", checkpoint, None))
    desk.live.activity.drain_wakes()
    assert set(ledger.held_wakes()) == {road}
    answer = desk.ask("lead", operation="ROAD_RUN", road_id=road)
    assert (answer["status"], answer["checkpoint_seq"]) == ("JUDGEMENT", checkpoint), answer
    assert ledger.held_wakes() == {}
    desk.pass_time(300)
    assert len(desk.sent) == 4

    # A road cancelled while the update it was given runs on: its end says nothing of that update.
    road = _road(desk, {"update_task_id": desk.task("running-on", "lead")})
    ledger.ended(road, "CANCELLED")
    desk.ask("lead", operation="GOAL_LIST")
    desk.end("running-on")
    assert desk.ask("lead", operation="ROAD_RUN", road_id=road)["outcome"] == "CANCELLED"
    desk.pass_time(300)
    assert desk.sent[4:] == [("lead", "running-on")]

    told = (("in-flight", "in-flight"), ("after", "after"), ("two-a", "two"), ("update", "lead"))
    for name, thread in told:
        receipt = desk.wake(name, thread)
        assert (receipt["state"], receipt["reason"]) == ("SETTLED", "READ_IN_ITS_TURN"), name


@moved
@pytest.mark.proves("composition.a_wake_is_never_lost")
def test_a_wake_no_session_read_is_sent(desk: _Desk, monkeypatch: pytest.MonkeyPatch) -> None:
    """A command killed with its turn, a Host stopped with wakes held, and a Task whose record
    cannot be read: every other session still hears, once."""
    for name in ("killed", "held", "unreadable"):
        desk.task(name, name)
    desk.pass_time(120)

    # The command's wait is at the Host when its turn ends: nobody has the answer.
    def killed() -> None:
        with suppress(LocalResearchClientError):
            desk.read("killed", "killed", wait_seconds=20, timeout=1)

    command = Thread(target=killed)
    command.start()
    assert desk.arrived["killed"].wait(30)
    command.join(30)
    desk.end("killed")
    assert desk.answered["killed"].wait(30)
    desk.pass_time(200)
    assert desk.sent == [("killed", "killed")]

    unreadable, status = desk.tasks["unreadable"].task_id, desk.live.dispatcher.status

    def refuse(task: Any, *args: Any, **fields: Any) -> Any:
        if task == unreadable:
            raise ValueError("task_control.database_authority_unreadable")
        return status(task, *args, **fields)

    monkeypatch.setattr(
        type(desk.live.dispatcher), "status", lambda _self, *a, **k: refuse(*a, **k)
    )
    desk.ask("held", operation="GOAL_LIST")
    desk.end("held")
    ledger = desk.live.operations.roads.ledger
    road = _road(desk, {})
    checkpoint = ledger.checkpoint(road, "JUDGEMENT", "briefs", {})
    desk.live.activity.queue_road_wake(road, RoadWake("held", "the road", checkpoint, None))
    desk.live.activity.drain_wakes()
    assert len(desk.sent) == 1 and set(ledger.held_wakes()) == {road}

    desk.live.stop()
    desk.live.start()
    desk.watch()
    desk.live.activity.drain_wakes()
    desk.pass_time(61)
    assert sorted(desk.sent[1:]) == [("held", "held"), ("held", "road")]
    assert desk.live.operations.roads.ledger.held_wakes() == {}

    # A second app can use the same session spelling. The two registrations keep separate
    # destinations even when the new app sorts first. Neither probe opens a native session.
    vendor, thread = "a-new-queue", "shared-id"
    old_host = AGENT_HOSTS["codex"]
    app = old_host._replace(host_id=vendor, session_variable="NEW_QUEUE_SESSION")
    monkeypatch.setattr(agent_hosts, "AGENT_HOSTS", {vendor: app, **AGENT_HOSTS})
    monkeypatch.setattr(
        cli_contract,
        "AGENT_SESSION_VARIABLES",
        ((vendor, app.session_variable), *cli_contract.AGENT_SESSION_VARIABLES),
    )
    monkeypatch.setattr(thin_cli, "AGENT_SESSION_VARIABLES", cli_contract.AGENT_SESSION_VARIABLES)
    monkeypatch.setattr(
        client_module.cli_invocation, "environment", lambda: {app.session_variable: thread}
    )
    assert client_module._wake_session() == (vendor, thread)

    select = workspace_activity.BUILTIN_NATIVE_HOSTS
    legacy = select(old_host.host_id).queue_transport
    own = legacy.model_copy(update={"channel": "new-queue", "verb": "send"})
    monkeypatch.setattr(
        workspace_activity,
        "BUILTIN_NATIVE_HOSTS",
        lambda host: SimpleNamespace(queue_transport=own) if host == vendor else select(host),
    )
    reached = []
    monkeypatch.setattr(
        workspace_activity,
        "codex_queue_reach",
        lambda target, _path, *, scratch_root, host: (
            reached.append((host, target)) or {"present": True}
        ),
    )
    task = desk.task("both", thread)  # an old registration, with no app field
    client = LocalResearchClient(desk.live.workspace)
    client.sender = vendor, thread
    registered = client.request(
        {
            "operation": "WAKE_REGISTER",
            "task_id": task,
            "wake_thread": thread,
            "wake_read": "read the alternate",
            "wake_codex_path": "fixture-queue",
        }
    )
    assert registered["status"] == "WAKE_REGISTERED", registered
    assert desk.answered[thread].wait(30)  # the Host stamps the session's last request as it ends
    assert reached == [(vendor, thread)]
    desk.pass_time(61)
    desk.end("both")
    rows = desk.live.session.task_control_registry.wake_registrations(desk.tasks["both"].task_id)
    assert {row.get("agent_vendor"): row["result"]["channel"] for row in rows} == {
        None: legacy.channel,
        vendor: own.channel,
    }
    assert sorted(desk.sent[-2:]) == [(thread, "alternate"), (thread, "both")]


@moved
@pytest.mark.proves("composition.a_flows_wakes_end_with_it")
def test_no_wake_of_a_first_use_is_sent_once_it_is_over(
    desk: _Desk, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its Tasks' and its road's wakes are settled for its own session; another Task's wake still
    goes out, and so does that of another session on the first use's Task."""
    ran, goal = desk.task("ran", "lead", "another"), str(uuid4())
    desk.task("other", "lead")
    goals = desk.live.operations.goals
    over = SimpleNamespace(state="CLOSED", goal_id=goal)
    monkeypatch.setattr(goals, "first_use", lambda: over)
    bound = {"task_id": ran, "agent_vendor": "codex", "agent_session": "lead"}
    monkeypatch.setattr(goals.store, "attributed", lambda _goal: (bound,))
    desk.pass_time(120)
    desk.end("ran")
    desk.end("other")
    desk.live.activity.queue_road_wake(_road(desk, {}), RoadWake("lead", "the road", None, goal))
    desk.live.activity.drain_wakes()
    assert sorted(desk.sent) == [("another", "ran"), ("lead", "other")]
    assert desk.wake("ran", "lead")["reason"] == "FLOW_OVER"


def _road(desk: _Desk, inputs: dict[str, Any]) -> str:
    """A review road the lead's session walks."""
    roads = desk.live.operations.roads
    return str(
        roads.ledger.approve(
            roads.specs["evidence-review"],
            inputs,
            caller="EXTERNAL_AUTOMATION",
            wake=None,
            requester={"agent_vendor": "codex", "agent_session": "lead"},
        )
    )


# Two first uses by Codex on 2026-12-25, in seconds from the Host's first request. A Task: when its
# wake was registered, its end, the Host's hook on it, and the lead's own read (None: the road's
# answer told it). A road's answer: when it came, when the lead read it, and whether it had a wake.
_LONG = SimpleNamespace(
    sent_before=10,
    asked=(
        *((0.0, 0.1), (31.6, 36.2), (127.7, 129.6), (164.1, 164.2), (177.3, 609.4)),
        *((650.4, 1026.4), (1028.5, 1077.1), (1080.4, 1342.5), (1356.0, 1368.2), (1377.0, 1436.1)),
        *((1445.4, 1453.4), (1456.1, 1501.1), (1504.9, 1619.5), (1635.9, 1635.9), (1638.3, 1648.0)),
        *((1652.6, 1689.4), (1698.8, 1705.8), (1708.5, 1778.9), (1799.3, 1807.2), (1816.2, 2175.4)),
        *((2189.9, 2190.0), (2199.0, 2239.5), (2565.2, 2566.7), (2605.0, 2606.3), (2661.4, 2662.7)),
        *((2852.7, 2852.8), (2864.6, 2864.7), (2969.4, 2980.5), (3076.8, 3077.7), (3085.4, 3087.6)),
    ),
    tasks={
        "prepare": (35.9, 826.4, 827.1, 826.9),
        "study": (1367.9, 1436.0, 1436.1, 1436.1),
        "strategy": (1453.1, 1618.2, 1619.4, 1619.0),
        "book": (1647.7, 1689.3, 1689.4, 1689.4),
        "activation": (1705.4, 1778.2, 1898.4, 1778.8),
        "update": (1778.2, 1950.4, 1950.8, None),
    },
    road=(
        (2175.3, 2175.4, True),
        (2239.1, 2239.5, True),
        (2980.4, 2980.5, True),
        (3071.8, 3077.7, True),
    ),
    helped=(2410.0, 2412.3, 2415.3, 2570.6, 2623.5, 2643.2, 2693.9, 2758.9, 2843.1, 2958.8, 3062.8),
)
_SHORT = SimpleNamespace(
    sent_before=2,
    asked=(
        *((0.0, 0.1), (25.1, 29.5), (83.5, 83.6), (110.5, 110.5), (112.7, 112.8), (122.6, 554.8)),
        *((572.8, 575.3), (598.8, 1775.2), (1837.0, 1840.3), (1849.6, 1849.9), (1882.3, 1915.8)),
    ),
    tasks={"prepare": (28.9, 669.8, 670.4, 670.1), "update": (1384.1, 1560.2, 1560.6, None)},
    road=((1775.1, 1775.2, False), (1915.7, 1915.8, False)),
    helped=(),
)


@moved
@pytest.mark.proves("composition.one_event_is_told_to_a_session_once")
@pytest.mark.parametrize("run", [_LONG, _SHORT], ids=["ten-wakes", "two-wakes"])
def test_a_recorded_first_use_queues_no_wake(desk: _Desk, run: SimpleNamespace) -> None:
    """The recorded order of events, played on the Host: each wake it sent then was news its lead
    read in the turn, and none is sent now."""
    activity, ledger = desk.live.activity, desk.live.operations.roads.ledger
    steps: list[tuple[float, int, Callable[[], object]]] = []
    road: list[str] = []
    asking: list[Any] = []

    def arrive() -> None:
        asking.append(activity.session_asking("lead"))
        asking[-1].__enter__()

    def told(answer: dict[str, Any]) -> None:
        if (settle := activity.session_told("lead", answer)) is not None:
            settle()

    def read_task(name: str) -> None:
        told({"task_id": str(desk.tasks[name].task_id), "lifecycle": "CANCELLED"})

    start, checkpoints = desk.clock.now, dict[int, int]()

    def road_answers(place: int, wakes: bool) -> None:
        if not road:
            road.append(_road(desk, {"update_task_id": str(desk.tasks["update"].task_id)}))
        checkpoints[place] = ledger.checkpoint(road[0], "JUDGEMENT", f"step {place}", {})
        if wakes:
            wake = RoadWake("lead", f"answer {place}", checkpoints[place], None)
            activity.queue_road_wake(road[0], wake)
            activity.drain_wakes()

    def read_road(place: int) -> None:
        answer = {"status": "JUDGEMENT", "road": "evidence-review", "road_id": road[0]}
        told(answer | {"checkpoint_seq": checkpoints[place]})

    for asked, answered in run.asked:
        steps.append((asked, 0, arrive))
        steps.append((answered, 5, lambda: asking.pop().__exit__(None, None, None)))
    for name, (registered, ended, hook, read) in run.tasks.items():
        steps.append((registered, 1, lambda name=name: desk.task(name, "lead")))
        steps.append((ended, 2, lambda name=name: desk.end(name, heard=False)))
        steps.append((hook, 3, lambda name=name: desk.hear(name)))
        if read is not None:
            steps.append((read, 4, lambda name=name: read_task(name)))
    for place, (came, read, wakes) in enumerate(run.road):
        steps.append((came, 3, lambda place=place, wakes=wakes: road_answers(place, wakes)))
        steps.append((read, 4, lambda place=place: read_road(place)))
    steps.extend((at, 1, lambda: activity.session_worked("lead")) for at in run.helped)

    for at, _order, step in sorted(steps, key=lambda row: row[:2]):
        desk.pass_time((start + timedelta(seconds=at) - desk.clock.now).total_seconds())
        step()
    desk.pass_time(600)
    assert len(run.tasks) + sum(wakes for *_, wakes in run.road) == run.sent_before
    assert desk.sent == []
    assert {desk.wake(name, "lead")["reason"] for name in run.tasks} == {"READ_IN_ITS_TURN"}
    assert ledger.held_wakes() == {}
