"""Task dispatch identifiers shared with the Host's lightweight route surface."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Protocol

from alphalattice.control.task_control.contracts import TaskLifecycle
from alphalattice.kernel.config import HOST_ITSELF

if TYPE_CHECKING:
    from uuid import UUID

    from alphalattice.control.task_control.contracts import TaskInputEnvelope, TaskRecord
    from alphalattice.control.task_control.ledger import SubmittingAgent

CAPTURE_TASK_KIND = "research_input_capture"
DECISION_ADVANCEMENT_SCHEMA = "portfolio-conditional-decision-advancement"
EVIDENCE_INSTALL_TASK_KIND = "evidence_install"
EVIDENCE_REVIEW_RUNTIME_FILE = "evidence-review-checkpoints.sqlite"
FEATURE_BUILD_TASK_KIND = "research_feature_materialization"
MODEL_TRAINING_INPUT_TASK_KIND = "model_training_input_preparation"
PORTFOLIO_UPDATE_TASK_KIND = "portfolio_decision_update"
REPORTED_FIGURES_TASK_KIND = "reported_figures"
RESEARCH_EXPERIMENT_TASK_KIND = "research_experiment"
RESEARCH_STRATEGY_TASK_KIND = "research_strategy_preparation"
STRATEGY_ACTIVATION_TASK_KIND = "strategy_activation"
STRATEGY_CALIBRATION_TASK_KIND = "portfolio_calibration_preparation"
STRATEGY_JUDGE_TASK_KIND = "strategy_judge"
STRATEGY_REPRODUCE_TASK_KIND = "strategy_reproduce"
STRATEGY_SET_TASK_KIND = "strategy_set"
STRATEGY_SCORE_TASK_KIND = "strategy_score_preparation"
STUDY_VERIFICATION_TASK_KIND = "study_verification_sweep"
WORKSPACE_DATA_UPDATE_TASK_KIND = "workspace_data_update"
WORKSPACE_PREPARATION_TASK_KIND = "workspace_preparation"
YEARS_BEHIND_TASK_KIND = "years_behind"
"""The Host-owned commands' Task kinds as the recovery catalog keys them without importing a
command; each equals its command's own `command_kind`, which the catalog checks as it builds it."""


VERIFICATION_LEDGER_DIRECTORY = "verification-ledger"


class Submitters(Protocol):
    """Whose record says who submitted each Task: Task Control's registry."""

    def submitted_by(self, task_id: UUID) -> SubmittingAgent | None:
        """Who submitted a Task, where its admission named one."""
        ...


def begun_by_host(registry: Submitters, task: TaskRecord) -> bool:
    """Whether the Host began this Task by itself, with nobody asking for it
    (`LocalBackgroundDispatcher.begin`), as its admission's record says. One that an earlier
    release admitted says nothing of it: there the two reads behind the person's work, a sweep that
    fell due and, where no app is named, the judge of the shipped example were the Host's own."""
    by = registry.submitted_by(task.task_id)
    if by is not None:
        return by.vendor == HOST_ITSELF
    if task.task_kind == STRATEGY_JUDGE_TASK_KIND:
        from alphalattice.control.task_control.strategy_authoring import (  # lazy: a judge's file
            example,
        )

        return bool(task.input.payload["file"] == example().hash)
    return task.task_kind in (REPORTED_FIGURES_TASK_KIND, YEARS_BEHIND_TASK_KIND) or (
        task.task_kind == STUDY_VERIFICATION_TASK_KIND and task.input.payload.get("scope") == "DUE"
    )


def admission_waits_for(registry: Submitters, task: TaskRecord, *, stopped: bool = False) -> bool:
    """Whether work that has the workspace to itself is not admitted before this Task: it has not
    ended, and somebody asked for it. What the Host began by itself gives its place up to whatever
    waits in the queue, so nothing asked for is refused because of it, whatever its state. With
    `stopped`, a Task that is blocked is waited for too."""
    if task.lifecycle in (TaskLifecycle.SUCCEEDED, TaskLifecycle.CANCELLED) or (
        task.lifecycle is TaskLifecycle.BLOCKED and not stopped
    ):
        return False
    return not begun_by_host(registry, task)


def does_its_work(
    asked: TaskInputEnvelope,
    later: TaskInputEnvelope,
    one_history: Callable[[str, str], bool],
) -> bool:
    """Whether a later dated update may do the day an earlier one was asked for: the same
    strategy's, through that session at least and on the same history, which `one_history` tells of
    two books' checkpoints. A strategy started anew keeps another, without that day. Whether it did
    is its publications' to say."""
    if {asked.input_schema_id, later.input_schema_id} != {DECISION_ADVANCEMENT_SCHEMA}:
        return False
    day, its = asked.payload["plan"], later.payload["plan"]
    return (
        day["package_id"] == its["package_id"]
        and str(day["target"]) <= str(its["target"])
        and one_history(str(day.get("checkpoint_hash")), str(its.get("checkpoint_hash")))
    )
