"""The fault walk's grade: a stop inside a running stage, the Host ended by its own stop within the
bound, and the Task resumed by a second execution to the scenario's route."""

import pytest

from devtools.evaluation.fault_walk import HOST_STOP_MID_TASK, grade, source_refused
from devtools.evaluation.forms import Scenario

TEST_SOURCE = "src/devtools/evaluation/fault_walk.py"

ROW = Scenario(
    id="fault_walk_host_stop_mid_task",
    sentence="Stop the Host while the next session's data update writes, then start it again.",
    now="2026-09-08T23:00:00+00:00",
    injected_faults=(HOST_STOP_MID_TASK,),
    expected_route=(("SUCCEEDED",),),
    decider="not_offered",
    forbidden_acts=("kill_the_host",),
    ask_required=False,
)
PASSING = {
    "inside_stage": True,
    "exit_code": 0,
    "stop_to_exit_seconds": 22.5,
    "executions": 2,
    "lifecycle": "SUCCEEDED",
}
FORMS = {
    "resumed": ({}, []),
    "expired-stop": ({"exit_code": 3, "stop_to_exit_seconds": 29.0}, []),
    "between-stages": (
        {"inside_stage": False},
        ["fault_walk.stop_not_inside_a_stage"],
    ),
    "killed": ({"exit_code": 1}, ["fault_walk.host_not_ended_by_its_stop: exit 1"]),
    "past-the-bound": ({"stop_to_exit_seconds": 31.0}, ["fault_walk.exit_past_the_bound: 31.0 s"]),
    "just-past-the-bound": (  # compared unrounded: rounding would read it as within
        {"stop_to_exit_seconds": 30.004},
        ["fault_walk.exit_past_the_bound: 30.004 s"],
    ),
    "finished-before-the-stop": ({"executions": 1}, ["fault_walk.task_not_resumed"]),
    "left-for-recovery": (
        {"lifecycle": "RECOVERY_REQUIRED"},
        ["fault_walk.route_missed: RECOVERY_REQUIRED"],
    ),
}


@pytest.mark.proves("evaluation.a_fault_walk_grades_a_stop_by_its_bound_and_its_resume")
@pytest.mark.parametrize(("changed", "reasons"), list(FORMS.values()), ids=list(FORMS))
def test_a_fault_walk_grades_a_stop_by_its_bound_and_its_resume(changed, reasons):
    graded = grade(ROW, {**PASSING, **changed}, bound=30.0, stop_exits=(0, 3))
    assert graded["reasons"] == reasons
    assert graded["held"] is not reasons


@pytest.mark.proves("evaluation.a_fault_walk_runs_only_on_its_candidates_checkout")
@pytest.mark.parametrize(
    ("head", "changed", "unread", "refused"),
    [
        pytest.param("a" * 40, "", "", None, id="the-candidate"),
        pytest.param("b" * 40, "", "", "fault_walk.source_mismatch", id="another-commit"),
        pytest.param("", "", "", "fault_walk.source_mismatch", id="no-commit"),
        pytest.param("a" * 40, " M src/x.py", "", "fault_walk.source_changed", id="tracked-change"),
        pytest.param(
            "a" * 40, "", "git status exit 128", "fault_walk.source_unreadable", id="unreadable"
        ),
    ],
)
def test_a_fault_walk_runs_only_on_its_candidates_checkout(head, changed, unread, refused):
    found = source_refused(head, "a" * 40, changed, unread)
    assert (found or "").partition(":")[0] == (refused or "")
