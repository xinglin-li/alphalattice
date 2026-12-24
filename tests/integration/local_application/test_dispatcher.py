"""One Task has one command driving it at a time: a second waits for the first to return. The
dispatcher never waits for the registry while it holds its own lock."""

from __future__ import annotations

from functools import partial
from pathlib import Path
from threading import Event, RLock, Thread
from types import SimpleNamespace as Record
from uuid import uuid4

import pytest

from alphalattice.control.task_control.contracts import TaskLifecycle
from alphalattice.control.task_control.scratch import own_task_scratch
from alphalattice.interface.local_application import dispatcher as owner

TEST_SOURCE = "src/alphalattice/interface/local_application/dispatcher.py"


def _resumes(tmp_path: Path, case: str):
    """requirement: a second run never drives a stopped Task; only a confirmed recovery (`resume`,
    or a run whose owner confirmed the resume) resumes it, once its old scratch scope has
    closed, from its verified stage."""
    after, confirmed = case == "a run after the stop", case == "a run its owner confirmed"
    task = Record(task_id=uuid4(), task_kind="experiment", lifecycle=TaskLifecycle.QUEUED)
    task.lifecycle = TaskLifecycle.RECOVERY_REQUIRED if after else task.lifecycle
    task.failure_code, stopped, release, epoch = None, Event(), Event(), str(uuid4())
    runs, verified, place = (
        [],
        ["execute"] if after else [],
        [case != "a run back without its place"],
    )
    port = Record(tasks=lambda: (task,), may_start=lambda _: place[0], turn_stamp=lambda: ("|",))
    port.safe_projection = lambda _: Record(lifecycle=task.lifecycle, task_record_hash="h")

    class Experiment:  # the same declaration names the same Task, as `run` answers it
        command_kind = "experiment"
        admit = staticmethod(
            lambda: owner.CommandAdmission(
                task.task_id,
                task.lifecycle.value,
                expected_task_hash="h"  # its owner reopened the stopped Task at this version
                if confirmed and task.lifecycle is TaskLifecycle.RECOVERY_REQUIRED
                else None,
            )
        )

        def execute(self, task_id, *, expected_task_hash=None):
            runs.append((task.lifecycle, expected_task_hash))  # before it opens the scratch
            with own_task_scratch(tmp_path, task_id, epoch):
                if task.lifecycle is TaskLifecycle.QUEUED:
                    verified.append("execute")
                    task.lifecycle = TaskLifecycle.RECOVERY_REQUIRED  # its worker stopped
                    stopped.set()
                    assert release.wait(10)  # the interrupted attempt still holds its scope
                elif expected_task_hash is not None:  # a confirmed recovery, from its prefix
                    verified.append(f"verify after {'+'.join(verified)}")
                    task.lifecycle = TaskLifecycle.SUCCEEDED

    dispatcher = owner.LocalBackgroundDispatcher(port, workers=lambda: 2)  # two places
    recover = partial(dispatcher.resume, {"experiment": Experiment()}, only_task_id=task.task_id)
    try:
        if not after:
            if not place[0]:
                release.set()  # it returns at once, with its place taken
            assert dispatcher.submit(Experiment()).disposition == "ADMITTED"
            assert stopped.wait(10)
        if case != "a run back without its place":
            sent = dispatcher.submit(Experiment())  # the racing run reaches submit after the stop
            assert sent.disposition == ("ADMITTED" if confirmed else "JOINED")
            if not confirmed:
                assert sent.answer()["next_requests"]["recovery"]["operation"] == "TASK_RECOVERY"
        if not after and not release.is_set():
            assert recover(expected_task_hash="h") == ()  # refused while its scope is open
        release.set()
        dispatcher.drain_for_tests()  # a confirmed run waits for the attempt, then starts
        if not confirmed:
            place[0] = True
            dispatcher.drive_waiting()  # a freed place starts no recovery nobody confirmed
            dispatcher.drain_for_tests()
            assert task.lifecycle is TaskLifecycle.RECOVERY_REQUIRED
            assert recover(expected_task_hash="h") == (task.task_id,)
            dispatcher.drain_for_tests()
    finally:
        release.set()
        dispatcher.close(timeout=10)
    assert [run for run in runs if run[0] is TaskLifecycle.RECOVERY_REQUIRED] == [
        (TaskLifecycle.RECOVERY_REQUIRED, "h")
    ]
    assert (
        verified == ["execute", "verify after execute"] and dispatcher.failure(task.task_id) is None
    )
    assert task.lifecycle is TaskLifecycle.SUCCEEDED


class _Registry:
    """One Task's registry, whose calls wait for the log; a wait past any use is `starved`."""

    def __init__(self, lifecycle=TaskLifecycle.RUNNING):
        self.log, self.asked, self.starved, self.tasks = RLock(), Event(), [], tuple
        self.lifecycle, self.finalized, self.meanwhile = lifecycle, 0, lambda: None

    def _call(self, lifecycle=None):
        self.asked.set()
        if not self.log.acquire(timeout=5):
            self.starved.append(lifecycle)
            raise TimeoutError
        self.lifecycle = lifecycle or self.lifecycle
        self.log.release()
        return Record(lifecycle=self.lifecycle, task_record_hash="h")

    def safe_projection(self, _):
        read, meanwhile, self.meanwhile = self._call(), self.meanwhile, lambda: None
        meanwhile()  # what reaches the Task after this read
        return read

    def request_cancel(self, **_):
        self._call(TaskLifecycle.CANCEL_REQUESTED)

    def finalize_cancel_after_writer_stopped(self, **_):
        self._call(TaskLifecycle.CANCELLED)
        self.finalized += 1


def _run(task_id, runs, held=None):
    admitted = owner.CommandAdmission(task_id, "QUEUED")
    execute = lambda _: (runs.append(task_id), held is None or held.wait(10))
    return Record(command_kind="experiment", admit=lambda: admitted, execute=execute)


def _told(_: Path, case: str):
    """`workspace show` holds the log and asks what runs as the dispatcher ends a Task's place."""
    registry, held, task_id = _Registry(), Event(), uuid4()
    dispatcher = owner.LocalBackgroundDispatcher(registry)
    dispatcher.submit(_run(task_id, [], held))
    end = Thread(target=held.set, daemon=True)
    if case == "a waiting Task is cancelled":
        held.set()
        dispatcher.drain_for_tests()
        end = Thread(target=dispatcher.request_cancel, args=(task_id,), daemon=True)
    with registry.log:
        registry.asked.clear()
        end.start()
        assert registry.asked.wait(10)
        dispatcher.command_running(task_id)
    end.join(10)
    dispatcher.drain_for_tests()
    assert dispatcher.close(timeout=10) and registry.starved == []
    assert registry.finalized == (case == "a waiting Task is cancelled")


def _acted_on(_: Path, case: str):
    """A cancel or a run arrives after the end read the registry and before the place goes."""
    cancelled, runs, task_id = case == "a cancel as it ends", [], uuid4()
    registry = _Registry(TaskLifecycle.RUNNING if cancelled else TaskLifecycle.RECOVERY_REQUIRED)
    dispatcher = owner.LocalBackgroundDispatcher(registry)

    def reopened():
        registry.lifecycle = TaskLifecycle.QUEUED
        dispatcher.submit(_run(task_id, runs))

    registry.meanwhile = partial(dispatcher.request_cancel, task_id) if cancelled else reopened
    dispatcher.submit(_run(task_id, runs))
    dispatcher.drain_for_tests()
    assert dispatcher.close(timeout=10) and not dispatcher.command_running(task_id)
    assert (registry.finalized, len(runs)) == ((1, 1) if cancelled else (0, 2))


def _handed_over(_: Path, case: str):
    """The log's reader asks what runs while the workspace is suspended, trimmed or reopened, which
    waits for the log; a request that comes meanwhile is served once that has ended."""
    dispatcher, order, answered = owner.LocalBackgroundDispatcher(_Registry()), [], Event()
    asks = lambda: (dispatcher.command_running(uuid4()), answered.set())
    serves = partial(dispatcher.admit_request, lambda: order.append("a request"))
    request = Thread(target=serves, daemon=True)

    def work():
        request.start()
        Thread(target=asks, daemon=True).start()
        order.append(answered.wait(10))

    if case == "trimmed":
        assert dispatcher.deepen_when_idle(0, work, lambda: None)
    elif case == "suspended":
        assert dispatcher.suspend_when_idle(0, work, lambda: None)
    else:
        assert dispatcher.suspend_when_idle(0, lambda: None, work)
        dispatcher.admit_request(lambda: None)
    request.join(10)
    assert dispatcher.close(timeout=10) and order == [True, "a request"]


@pytest.mark.proves("local_application.an_interrupted_task_recovers_once_its_one_command_returns")
@pytest.mark.proves("local_application.the_scheduler_never_waits_for_the_log")
@pytest.mark.parametrize(
    ("scenario", "case"),
    [
        pytest.param(_resumes, "a second run mid-attempt", id="second-run"),
        pytest.param(_resumes, "a run after the stop", id="after-the-stop"),
        pytest.param(_resumes, "a run back without its place", id="no-place"),
        pytest.param(_resumes, "a run its owner confirmed", id="confirmed"),
        pytest.param(_told, "a command returns", id="read-at-a-return"),
        pytest.param(_told, "a waiting Task is cancelled", id="read-at-a-cancel"),
        pytest.param(_acted_on, "a cancel as it ends", id="cancel-at-the-end"),
        pytest.param(_acted_on, "a run as it ends", id="run-at-the-end"),
        pytest.param(_handed_over, "suspended", id="read-at-a-suspension"),
        pytest.param(_handed_over, "trimmed", id="read-at-a-trim"),
        pytest.param(_handed_over, "reopened", id="read-at-a-reopening"),
    ],
)
def test_the_dispatcher_ends_one_command_before_the_next(tmp_path: Path, scenario, case: str):
    """A Task's place ends once, with what reached it acted on, whoever else holds the log."""
    scenario(tmp_path, case)
