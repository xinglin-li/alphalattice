"""The fault table's reading and its grade: each pair named, each case judged by its own facts."""

import uuid

import pytest

from devtools.evaluation.fault_table import (
    FAULTS,
    FaultTable,
    Repeats,
    grade,
    its_own_study_followed,
    load,
)

TEST_SOURCE = "src/devtools/evaluation/fault_table.py"
REVIEW = "{task: evidence_install, operation: EVIDENCE_INSTALL, stops_at: review.offline}"
TABLE = f"""
version: 1
stages:
  build: {{task: build_task, operation: BUILD}}
  daily_update: {{task: update_task, operation: UPDATE}}
  review: {REVIEW}
lanes:
  kill:
  - {{fault: host_killed, stage: build}}
  - {{fault: host_killed, stage: daily_update, inside: scores}}
left_out:
- {{faults: [host_killed], stages: [review], reason: It never starts.}}
- {{faults: [{", ".join(FAULTS[1:])}], stages: [build, daily_update, review], reason: Elsewhere.}}
still_owed: []
"""
BUILD, DAILY = "host_killed/build", "host_killed/daily_update/scores"


def ended(kind, lifecycle, resolution=None, code=None):
    """One Task's end as the walk keeps it."""
    row = {"task_kind": kind, "lifecycle": lifecycle, "resolution": resolution}
    return {**row, "failure_code": code}


PASSING = {
    "acted": {BUILD: "build_task", DAILY: "update_task scores"},
    "started": [None, BUILD, DAILY],
    "refused": [{"code": "review.offline", "line": "review", "after": DAILY}],
    "published": {"first use": "POSITIONS", "day 1": "POSITIONS"},
    "tasks": [
        ended("build_task", "BLOCKED", "SUCCESSOR_SUCCEEDED"),
        ended("build_task", "SUCCEEDED"),
        ended("update_task", "SUCCEEDED"),
        ended("evidence_install", "BLOCKED", "STOPPED", "review.offline"),
    ],
}


def refused(code: str, after: str | None) -> dict[str, object]:
    """The passing walk with one more printed command refused."""
    return {"refused": [{"code": code, "line": "replan", "after": after}]}


FORMS = {
    "recovered": ({}, {}, []),
    "fault-never-acted": (
        {"acted": {BUILD: "build_task"}},
        {DAILY: ["fault_table.fault_not_met"]},
        [],
    ),
    "host-back-by-no-printed-start": (
        {"started": [None, BUILD]},
        {DAILY: ["fault_table.host_not_started_as_printed"]},
        [],
    ),
    "printed-command-refused": (
        refused("build.not_ready:LATE", BUILD),
        {BUILD: ["fault_table.road_not_as_printed: build.not_ready:LATE"]},
        [],
    ),
    "refused-before-any-fault": (
        refused("build.unnamed", None),
        {},
        ["fault_table.road_not_as_printed: build.unnamed"],
    ),
    "no-positions": (
        {"published": {"first use": "POSITIONS", "day 1": "LOOP"}},
        {},
        ["fault_table.no_positions: day 1 LOOP"],
    ),
    "unfinished": (
        {"published": {"first use": "POSITIONS"}},
        {},
        ["fault_table.walk_unfinished: 1 of 2"],
    ),
    "another-task-of-the-kind-succeeded": (
        {"tasks": [ended("build_task", "BLOCKED", "STOPPED"), ended("build_task", "SUCCEEDED")]},
        {},
        ["fault_table.road_not_as_printed: walk.task_left:build_task BLOCKED"],
    ),
    "review-stopped-elsewhere": (
        {"tasks": [ended("evidence_install", "BLOCKED", "STOPPED", "review.disk_full")]},
        {},
        ["fault_table.road_not_as_printed: walk.task_left:evidence_install BLOCKED"],
    ),
    "a-step-of-the-readers-own": (
        refused("walk.no_command_printed:first-use prepare", BUILD),
        {BUILD: ["fault_table.road_not_as_printed: walk.no_command_printed:first-use prepare"]},
        [],
    ),
}


@pytest.mark.proves("evaluation.a_fault_case_holds_only_when_its_road_ends_in_positions")
@pytest.mark.parametrize(("changed", "cases", "walk"), list(FORMS.values()), ids=list(FORMS))
def test_a_fault_case_holds_only_when_its_road_ends_in_positions(changed, cases, walk):
    """The fault acted, no printed command was refused after it, and no Task was left blocked."""
    graded = grade(load(TABLE), "kill", {**PASSING, **changed})
    assert graded["cases"] == {BUILD: [], DAILY: [], **cases}
    assert graded["walk"] == walk
    assert graded["held"] is not bool(cases or walk)


@pytest.mark.proves("evaluation.a_refusal_the_fault_table_still_owes_fails_once_repaired")
@pytest.mark.parametrize(
    ("met", "timing", "walk"),
    [
        pytest.param(refused("build.owed", BUILD), "", [], id="still-refused"),
        pytest.param({}, "", ["fault_table.no_longer_owed: build.owed"], id="repaired"),
        pytest.param({}, ", by_timing: true", [], id="left-to-timing"),
    ],
)
def test_a_refusal_the_fault_table_still_owes_fails_once_repaired(met, timing, walk):
    """A row for a refusal the product still owes holds its lane, until the refusal is gone."""
    row = f"still_owed: [{{code: build.owed, lanes: [kill]{timing}}}]"
    owed = load(TABLE.replace("still_owed: []", row))
    assert grade(owed, "kill", {**PASSING, **met})["walk"] == walk


@pytest.mark.proves("evaluation.a_fault_left_to_timing_reads_unproved_when_unmet")
@pytest.mark.parametrize(
    ("changed", "unproved", "cases"),
    [
        pytest.param({"acted": {DAILY: "update_task"}}, [BUILD], {DAILY: []}, id="unmet"),
        pytest.param({}, [], {BUILD: [], DAILY: []}, id="met"),
    ],
)
def test_a_fault_left_to_timing_reads_unproved_when_unmet(changed, unproved, cases):
    """It is counted neither with the held cases nor with the red ones."""
    table = _table("stage: build}", "stage: build, by_timing: true}")
    graded = grade(table, "kill", {**PASSING, **changed})
    assert (graded["unproved"], graded["cases"], graded["held"]) == (unproved, cases, True)


_HELD = {"step": "training", "operation": "MODEL_TRAINING_INPUT_PREPARE", "task_id": None}
_READ = {"step": "study", "operation": "STATUS", "task_id": "a"}
_ENDED = {"step": "study_task", "operation": "STATUS", "task_id": "a", "outcome": "OK"}


@pytest.mark.proves("evaluation.a_study_met_again_counts_only_once_followed_to_its_end")
@pytest.mark.parametrize(
    ("progress", "followed"),
    [
        pytest.param([_HELD, _READ, {"follow": {}}, _ENDED, _HELD], True, id="followed-and-asked"),
        pytest.param([_HELD, _READ], False, id="read-alone"),
        pytest.param([_HELD, _READ, _ENDED], False, id="never-asked-again"),
        pytest.param([_READ, {**_ENDED, "task_id": "b"}, _HELD], False, id="another-study"),
        pytest.param([_READ, {**_ENDED, "outcome": "PENDING"}, _HELD], False, id="still-running"),
    ],
)
def test_a_study_met_again_counts_only_once_followed_to_its_end(progress, followed):
    """The read that decides whose study it is comes before any wait."""
    assert its_own_study_followed(progress) is followed


def _table(old: str, new: str) -> FaultTable:
    assert old in TABLE
    return load(TABLE.replace(old, new))


@pytest.mark.proves("evaluation.the_fault_table_names_every_pair_once")
@pytest.mark.parametrize(
    ("old", "new", "code"),
    [
        pytest.param(
            "[build, daily_update, review]", "[build, review]", "pair_unnamed", id="missing"
        ),
        pytest.param(
            "stages: [review]", "stages: [review, build]", "walked_and_left_out", id="both"
        ),
        pytest.param("stage: build}", "stage: other}", "pair_unknown", id="unknown-stage"),
    ],
)
def test_the_fault_table_names_every_pair_once(old, new, code):
    """A pair neither walked nor left out, or both, or outside the table is refused by name."""
    with pytest.raises(ValueError, match=f"fault_table.*{code}"):
        _table(old, new)


@pytest.mark.proves("evaluation.a_fault_case_holds_only_when_its_road_ends_in_positions")
@pytest.mark.parametrize(("stopped", "loops"), [(6, False), (1, True)], ids=["goes-on", "loops"])
@pytest.mark.parametrize(
    ("printed", "answered"),
    [("activity wait --task {}", None), ("first-use prepare", "{}")],
    ids=["by-a-command", "by-the-answer"],
)
def test_a_command_printed_again_is_a_loop_only_while_no_other_task_is_named(
    printed, answered, stopped, loops
):
    """A first use whose Host dies at each of its Tasks is sent again after every one, whether a
    command or only the answer names the Task."""
    repeats, met = Repeats(), []
    for turn in range(6):
        task = uuid.uuid5(uuid.NAMESPACE_OID, str(turn % stopped))
        named = answered and answered.format(task)
        met += [repeats.loop(printed.format(task), named), repeats.loop("first-use prepare", None)]
    assert any(met) is loops
