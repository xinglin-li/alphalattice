"""Task dispatch identifiers shared with the Host's lightweight route surface."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from alphalattice.control.task_control.contracts import TaskInputEnvelope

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
STRATEGY_SCORE_TASK_KIND = "strategy_score_preparation"
STUDY_VERIFICATION_TASK_KIND = "study_verification_sweep"
WORKSPACE_DATA_UPDATE_TASK_KIND = "workspace_data_update"
WORKSPACE_PREPARATION_TASK_KIND = "workspace_preparation"
YEARS_BEHIND_TASK_KIND = "years_behind"
"""The Host-owned commands' Task kinds as the recovery catalog keys them without importing a
command; each equals its command's own `command_kind`, which the catalog checks as it builds it."""


VERIFICATION_LEDGER_DIRECTORY = "verification-ledger"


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
