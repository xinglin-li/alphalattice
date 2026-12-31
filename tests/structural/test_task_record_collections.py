"""every whole canonical Task reader declares whether it needs complete authority."""

from __future__ import annotations

import ast
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / "src" / "alphalattice"
COMPOSITION = "control/product_host/composition/"
PREPARATION = "control/product_host/data_preparation/"

# These readers select latest/reusable authority, establish absence/completeness, or mutate
# admission, recovery, incident or retention state. Missing canonical authority must stop them.
# Repeated names pin multiple calls; preparation wrappers are included because they carry the
# same complete scan. Changing a reader to partial requires reviewing that reader's meaning.
STRICT_READERS = {
    COMPOSITION + "decision_advancement.py": (
        "DecisionAdvancementApplication",
        # Admission reads four times: this plan's own update that stopped for good, the same day's
        # update under way, this plan's own ended Task, and the stopped ones whose day it does.
        # A plan ends stopped updates only on complete reads: before a list is given back, before
        # it takes the writer, and there before and after the ends.
        "plan _plan admit admit admit admit _stopped _completed_input reusable publication_task "
        "readback _cycle_owner expected_minutes running _ended_the_stopped _ended_the_stopped "
        "_ended_the_stopped _still_owed day_done did_instead _ended_as_done",
    ),
    COMPOSITION + "evidence_review_application.py": (
        "EvidenceReviewApplication",
        # Trial preparation must establish whether the exact ranking already owns a Task.
        "_run_tasks _active_refresh_task offered_installs _completed_task "
        "_accepted_answer_delivery recovery_commands risk_lines _prepare_tryout",
    ),
    # Continuation chooses a retained preparation only from complete canonical authority.
    COMPOSITION + "evidence_review_resume.py": ("", "resumable_preparation"),
    # The same install sent again continues each blocked one not yet continued.
    COMPOSITION + "evidence_authority_setup.py": ("EvidenceInstall", "_continue_blocked"),
    COMPOSITION + "feature_trials.py": ("FeatureTrials", "way_on"),
    COMPOSITION + "local_web_session.py": ("LocalPortfolioWebSession", "_recovery_commands"),
    COMPOSITION + "portfolio_operations_core.py": (
        "_PortfolioOperationsCore",
        # A day's admission asks which days the schedule published, from complete authority.
        "__post_init__ _published_days",
    ),
    COMPOSITION + "portfolio_operations_installs.py": (
        "PortfolioOperationsInstalls",
        "_install",
    ),
    COMPOSITION + "portfolio_operations_recovery.py": (
        "PortfolioOperationsRecovery",
        "upgrade",
    ),
    COMPOSITION + "portfolio_operations_settings.py": (
        "PortfolioOperationsSettings",
        "cpu_budget",
    ),
    COMPOSITION + "portfolio_operations_upkeep.py": (
        "PortfolioOperationsUpkeep",
        # A set is let go only where no work that still needs it goes unread.
        "_tasks_start_now _tasks_wait _training_sets_to_end settle_interrupted_ends",
    ),
    COMPOSITION + "portfolio_operations_views.py": (
        "PortfolioOperationsViews",
        "_strategy_task _automation_answer",
    ),
    COMPOSITION + "portfolio_updates.py": (
        "PortfolioUpdateApplication",
        "reusable admit readback publication_task",
    ),
    COMPOSITION + "research_experiments.py": (
        "ResearchExperimentApplication",
        "_prerequisites intents _qualification _risk_studies "
        "_task_for_plan_hash _matching_task admit",
    ),
    COMPOSITION + "strategy_activation.py": (
        "StrategyActivation",
        "standing _newest_book",
    ),
    # A first-use activation continues a held-file stop only from complete authority.
    COMPOSITION + "strategy_activation_task.py": (
        "StrategyActivationCommand",
        "_blocked_first_use",
    ),
    # The newest Task of a work behind the person's, and of the example's judge, say what is next.
    COMPOSITION + "behind_task.py": ("", "BehindCommand.task"),
    COMPOSITION + "years_behind_task.py": ("", "YearsBehind._judged"),
    # A strategy's newest book is chosen for an answer: one that cannot be read may be the newest.
    COMPOSITION + "strategy_board.py": ("", "saved_books"),
    COMPOSITION + "strategy_calibration.py": (
        "StrategyCalibrationApplication",
        "prepare published_input reusable admit readback",
    ),
    COMPOSITION + "strategy_scoring.py": (
        "StrategyScoringApplication",
        "prepare admit _legacy_publications readback",
    ),
    COMPOSITION + "task_supervision.py": ("TaskSupervisor", "supervise_once"),
    COMPOSITION + "verification_sweep.py": (
        "StudyVerificationSweep",
        "due saved_studies work_waits",
    ),
    PREPARATION + "application.py": (
        "WorkspacePreparationApplication",
        "tasks readback preview plan deferred_task delegated_resume_allowed confirm confirm "
        "confirm require_confirmation_caller _require_requested_date owns_published_manifest",
    ),
    PREPARATION + "feature_research.py": (
        "ResearchFeatureBuildApplication",
        "_submit admit prepared_source",
    ),
    PREPARATION + "input_capture.py": (
        "ResearchInputCaptureApplication",
        "plan confirm admit admit",
    ),
    PREPARATION + "model_training.py": ("ModelTrainingInputApplication", "prepare admit"),
    # Replan admission needs complete authority to decide whether a successor supersedes it.
    PREPARATION + "remediation.py": ("", "preparation_replan_refusal"),
    PREPARATION + "research_strategy.py": ("ResearchStrategyPreparation", "plan prepare admit"),
    "control/product_host/maintenance/data_update.py": (
        "WorkspaceDataUpdateApplication",
        # DUPD: select the exact retained Human approval/journal only from complete authority.
        "_approved_plans _unfinished _admit_change.approve receipt_task "
        "_latest_task reusable prepare admit _step _planned _supplemented",
    ),
    # Whether a set of these versions goes on already, before another is sent.
    "control/product_host/verdicts/strategy_set.py": ("StrategySetCommand", "_tasks"),
    "control/product_host/storage/input_references.py": ("ResearchInputStorage", "_holding_tasks"),
    "control/task_control/registry.py": ("DuckDbTaskControlRegistry", "active_task"),
    "evidence/alternative_evidence/runtime/task_adapter.py": (
        "AlternativeEvidenceDocumentTaskAdapter",
        "_carried_index completed_unit run_tasks prepared_receipts",
    ),
    "interface/local_application/dispatcher.py": (
        "LocalBackgroundDispatcher",
        # Idle expiry must prove no owned Task still needs the Host from complete authority.
        "resume _waits_its_turn drive_waiting _idle_expired",
    ),
}

# Display collections preserve readable peers and name unreadable canonical Task IDs. Data
# issues preserve cases, but withhold continuation grants when the complete Task scan is unknown.
# Recovery command construction has both boundaries: compatibility reads may inspect known peers,
# while the default actual-resume branch keeps its strict scan above.
# P3a TASKS projects attention from readable canonical records and names unreadable IDs on
# the selected session page; it grants no admission, control or supervision authority.
# BADGE: History's rows (in `_execute_host`) and the supervisor's attention projection fold a
# resolved stop under its successor from readable canonical records in admission order; they
# grant no authority either.
PARTIAL_READERS = {
    # Both pages name each record they cannot read beside the rest (their `lost`).
    COMPOSITION + "research_experiment_projection.py": ("", "read_workbench_factors"),
    COMPOSITION + "strategy_board.py": ("", "_held"),
    COMPOSITION + "local_web_session.py": ("LocalPortfolioWebSession", "_recovery_commands"),
    COMPOSITION + "evidence_review_application.py": (
        "EvidenceReviewApplication",
        "recovery_commands",
    ),
    COMPOSITION + "research_history.py": ("ResearchHistory", "listing"),
    # The memory refusal names the Tasks still executing, read only when it refuses.
    COMPOSITION + "resource_estimates.py": ("ResourceGate", "run_refusal"),
    # Readable completed studies can add a notice about a possible holdout read.
    COMPOSITION + "research_experiments.py": (
        "ResearchExperimentApplication",
        "listing holdout_query_cutoff",
    ),
    COMPOSITION + "portfolio_operations_dispatch.py": (
        "PortfolioOperationsDispatch",
        "_execute_host",
    ),
    COMPOSITION + "portfolio_operations_plans.py": (
        "PortfolioOperationsPlans",
        "pending_decisions",
    ),
    COMPOSITION + "portfolio_operations_recovery.py": (
        "PortfolioOperationsRecovery",
        "guardian upgrade tasks",
    ),
    COMPOSITION + "task_supervision.py": ("TaskSupervisor", "attention"),
    COMPOSITION + "upgrade_overview.py": ("", "upgrade_overview"),
    PREPARATION + "remediation.py": ("WorkspaceDataIssueApplication", "readback"),
}


# The public Task listing names unreadable records. The stopped summary withholds
# the queued count when the listing is incomplete.
PUBLIC_TASK_LISTINGS = {
    (COMPOSITION + "task_operations.py", "execute", "operations"),
    (COMPOSITION + "record_operations.py", "_stopped_summary", "host"),
}


def _expected_readers():
    expected = Counter()
    for action, groups in (("tasks", STRICT_READERS), ("record_collection", PARTIAL_READERS)):
        for path, (owner, functions) in groups.items():
            for function in functions.split():
                scope = f"{owner}.{function}" if owner else function
                expected[path, scope, action] += 1
    expected[COMPOSITION + "portfolio_operations_core.py", "reused_read", "tasks"] = 1
    # Prewarm selects the latest exact source-book update from complete canonical authority.
    expected[
        COMPOSITION + "portfolio_result_context.py", "forward_update_read_requests", "tasks"
    ] = 1
    expected[
        "control/product_host/maintenance/data_update.py",
        "bind_existing_data_workspace",
        "read_existing_tasks",
    ] = 1
    for path, scope, _ in PUBLIC_TASK_LISTINGS:
        expected[path, scope, "public-TASKS"] += 1
    return expected


def _record_reader_calls(sources, *, canonical=False):
    found = Counter()
    for path, source in sources.items():
        tree = ast.parse(source)
        parents = {
            child: parent for parent in ast.walk(tree) for child in ast.iter_child_nodes(parent)
        }
        for node in ast.walk(tree):
            if not (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and (
                    node.func.attr == "model_validate_json"
                    and isinstance(node.func.value, ast.Name)
                    and node.func.value.id == "TaskRecord"
                    if canonical
                    else node.func.attr in {"tasks", "record_collection", "read_existing_tasks"}
                )
            ):
                continue
            scope = []
            parent = node
            while parent in parents:
                parent = parents[parent]
                if isinstance(parent, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                    scope.append(parent.name)
            scope = ".".join(reversed(scope))
            action = node.func.attr
            if (
                action == "tasks"
                and isinstance(node.func.value, ast.Name)
                and (path, scope, node.func.value.id) in PUBLIC_TASK_LISTINGS
            ):
                action = "public-TASKS"
            found[path, scope, action] += 1
    return found


def test_every_whole_task_reader_keeps_its_reviewed_authority_requirement():
    sources = {
        path.relative_to(ROOT).as_posix(): path.read_text(encoding="utf-8")
        for path in ROOT.rglob("*.py")
    }
    assert _record_reader_calls(sources) == _expected_readers(), (
        "Review added or moved canonical Task readers: display collections must name unreadable "
        "rows, and admission/control/supervision/retention must keep complete authority."
    )


def test_the_census_discovers_a_new_reader_and_a_strict_reader_changed_to_partial():
    """A planted bypass must change the census, not escape its source discovery."""
    path = COMPOSITION + "task_supervision.py"
    strict = (
        "class TaskSupervisor:\n"
        "    def supervise_once(self, registry):\n"
        "        return registry.tasks()\n"
    )
    partial = strict.replace("registry.tasks()", "registry.record_collection()")
    assert _record_reader_calls({path: strict}) != _record_reader_calls({path: partial})
    fresh = "def new_reader(registry):\n    return registry.tasks()\n"
    discovered = _record_reader_calls({"new_reader.py": fresh})
    assert discovered == Counter({("new_reader.py", "new_reader", "tasks"): 1})
    assert discovered - _expected_readers()

    path = COMPOSITION + "record_operations.py"
    projection = "def _stopped_summary(host):\n    return host.tasks()\n"
    assert _record_reader_calls({path: projection}) == Counter(
        {(path, "_stopped_summary", "public-TASKS"): 1}
    )
    canonical = projection.replace("host.tasks()", "registry.tasks()")
    assert _record_reader_calls({path: canonical}) - _expected_readers()


def test_canonical_task_parsers_cannot_bypass_stored_identity_validation():
    """Control: Canonical Task parsers retain stored-identity validation."""
    path = "control/task_control/registry.py"
    source = (ROOT / path).read_text(encoding="utf-8")
    expected = Counter(
        {
            (path, "DuckDbTaskControlRegistry._verified_record", "model_validate_json"): 1,
            (path, "DuckDbTaskControlRegistry.queued_task.head", "model_validate_json"): 1,
        }
    )
    assert _record_reader_calls({path: source}, canonical=True) == expected
    bypass = "\ndef bypass(document):\n    return TaskRecord.model_validate_json(document)\n"
    assert _record_reader_calls({path: source + bypass}, canonical=True) != expected
