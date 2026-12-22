"""One Task has one command driving it at a time: a second waits for the first to return."""

from __future__ import annotations

from functools import partial
from pathlib import Path
from threading import Event
from types import SimpleNamespace as Record
from uuid import uuid4

import pytest

from alphalattice.control.task_control.contracts import TaskLifecycle
from alphalattice.control.task_control.scratch import own_task_scratch
from alphalattice.interface.local_application import dispatcher as owner

TEST_SOURCE = "src/alphalattice/interface/local_application/dispatcher.py"


@pytest.mark.parametrize(
    "case",
    [
        "a second run mid-attempt",
        "a run after the stop",
        "a run back without its place",
        "a run its owner confirmed",
    ],
)
@pytest.mark.proves("local_application.an_interrupted_task_recovers_once_its_one_command_returns")
def test_a_stopped_task_resumes_only_through_its_confirmed_recovery(tmp_path: Path, case: str):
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
