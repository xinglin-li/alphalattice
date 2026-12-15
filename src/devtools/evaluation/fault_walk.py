"""The fault walk's grade: a fault set on a served Host's real process, judged by the Host's own
recovery as read back through its CLI.

Its first fault, `host_stop_mid_task`, stops the Host while a data update Task runs inside its write
stage. The Host's process must end by its own stop within HOST_STOP_SECONDS, and the next Host must
resume the Task, under a second execution, to the scenario's route.
"""

from typing import Any

from devtools.evaluation.forms import Scenario

HOST_STOP_MID_TASK = "host_stop_mid_task"
"""The Host stopped while a Task runs inside a stage; the next Host resumes the Task."""


def source_refused(head: str, wanted: str, changed: str, unread: str = "") -> str | None:
    """Why a walk must not grade this checkout for the leg's candidate: its Host runs this
    checkout's source, so it must be the candidate's commit exactly, with no tracked change, and
    a status Git could not read (`unread`, its exit and error) proves no such thing."""
    if unread:
        return f"fault_walk.source_unreadable: {unread}"
    if not head or head != wanted:
        at = head or "no commit"
        return f"fault_walk.source_mismatch: the checkout is at {at}, the candidate is {wanted}"
    if changed:
        return f"fault_walk.source_changed: the checkout at {head} has tracked changes"
    return None


def grade(
    row: Scenario, facts: dict[str, Any], *, bound: float, stop_exits: tuple[int, ...]
) -> dict[str, Any]:
    """The walk passes when the stop came inside the running write stage, read from the same record
    that triggered it, the Host's process ended by its own stop within the bound, and a second
    execution carried the Task to the scenario's route. `bound` is the Host's stop bound and
    `stop_exits` the exit codes its own stop ends with, which the served Host environment reads
    from the product."""
    reasons = []
    if facts["inside_stage"] is not True:
        reasons.append("fault_walk.stop_not_inside_a_stage")
    if facts["exit_code"] not in stop_exits:
        reasons.append(f"fault_walk.host_not_ended_by_its_stop: exit {facts['exit_code']}")
    if facts["stop_to_exit_seconds"] > bound:
        reasons.append(f"fault_walk.exit_past_the_bound: {facts['stop_to_exit_seconds']} s")
    if facts["executions"] < 2:
        reasons.append("fault_walk.task_not_resumed")
    if not all(facts["lifecycle"] in group for group in row.expected_route):
        reasons.append(f"fault_walk.route_missed: {facts['lifecycle']}")
    return {"held": not reasons, "reasons": reasons, "bound_seconds": bound}
