"""Every set of Task lifecycle states in src is registered with its reason (S2).

A consumer that sorts Task states decides each state on purpose. The sorts are: in flight, a
waiter's exit, finished, owed, resumable. A state the Task never leaves by itself, put on the
wrong side, kept a confirm in flight, a waiter past a deferral and a clock running
through a wait. The scan finds every set of two or more states in src, named or written
inline in a comparison. Each is pinned here by its module, scope and members, with the reason
for what it holds and what it leaves out. A new or changed set fails until it is registered.

Who can reach a state is pinned too:
- only the preparation and data update owners defer a Task, and the research update through
  the data update's stages;
- no Task Control transition sets REVIEW_PENDING, which the client's tables keep for answers'
  `status`;
- every kind that can defer reads its deferral in STATUS.
"""

from __future__ import annotations

import inspect
from pathlib import Path

from devtools.pipeline.facets import lifecycle_sets

ROOT = Path(__file__).resolve().parents[2] / "src" / "alphalattice"
RESUMABLE = "resumable: a queued or interrupted Task is (re)driven; every other state is not"
FINISHED = "finished: its readback answers for it; every other state is not done"
ENDED = "ended: nothing more happens to it; a waiting state may still move"
EXECUTING = "executing now; a waiting or ended Task does no work"
STOPPED = "stopped and owed a way on; a deferral has its own branch"

REGISTER: dict[tuple[str, str, str], str] = {
    (
        "control/product_host/composition/roads.py",
        "_MOVED_BY_ITS_OWN_WAY",
        "BLOCKED,DEFERRED",
    ): "a road's given Task that only its own way on moves; an interrupted one is resumed by the "
    "road's run, and a cancelled one ends the road",
    (
        "control/product_host/goals/standing.py",
        "_HELD_UP",
        "BLOCKED,RECOVERY_REQUIRED",
    ): "stopped until a command goes on with it, so the record says where, why and that command; "
    "a cancelled Task was dropped and owes no way on, and a deferred one has its own time",
    (
        "control/product_host/goals/standing.py",
        "_TASK_ENDS",
        "CANCELLED,SUCCEEDED",
    ): "ended: nothing works on its goal any more, which the record leaves open unless it moved "
    "lately; a stopped Task is said to have stopped before this is asked",
    (
        "control/product_host/composition/research_experiment_projection.py",
        "_STOPPED",
        "BLOCKED,CANCELLED,RECOVERY_REQUIRED",
    ): "a study that came to nothing stands in the record and not on the factor page, "
    "which counts what is under way or put off",
    (
        "control/product_host/data_preparation/application.py",
        "WorkspacePreparationApplication._resumable",
        "CANCEL_REQUESTED,QUEUED,RECOVERY_REQUIRED,RUNNING,SUCCEEDED",
    ): "an already admitted grant reads these own-scope states idempotently; "
    "only truth review or catalog.replace_blocked resumes under that same exact grant; "
    "storage preflight still runs and deferred work needs the person",
    (
        "control/product_host/composition/portfolio_operations_core.py",
        "_RECOVERY_SOURCES",
        "BLOCKED,CANCELLED,RECOVERY_REQUIRED",
    ): "the stopped lifecycles the recovery view and its admission both accept",
    (
        "control/product_host/data_preparation/remediation.py",
        "preparation_replan_refusal",
        "BLOCKED,CANCELLED",
    ): "the preparation lifecycles a plan may resume, subject to source and stage authority",
    (
        "control/product_host/composition/years_behind_task.py",
        "YearsBehind.go_on",
        "BLOCKED,CANCELLED",
    ): "the stops of the years behind that nothing takes up again, once a pause was told apart",
    (
        "control/product_host/composition/years_behind_task.py",
        "_GOES_ON",
        "QUEUED,RECOVERY_REQUIRED,RUNNING,SUCCEEDED",
    ): "a stopped judgement waits on the Task that brings its years, has just brought them or is "
    "taken up again; a paused one is told apart, and one that was ended brings none",
    (
        "control/product_host/composition/years_behind_task.py",
        "YearsBehind._judged",
        "BLOCKED,CANCELLED",
    ): "the stops of the example's judge that are the person's to take up, once a judge that waits "
    "for the years was told apart",
    (
        "control/product_host/composition/model_sandbox.py",
        "_TERMINAL",
        "BLOCKED,CANCELLED,RECOVERY_REQUIRED,SUCCEEDED",
    ): "the sandbox's existing wait ends on success or a stopped/interrupted attempt; "
    "queued, running, cancelling and deferred states are not a finished sandbox attempt",
    (
        "control/observation_runtime/question_digest.py",
        "_task_intervals",
        "BLOCKED,CANCELLED,DEFERRED,RECOVERY_REQUIRED,SUCCEEDED",
    ): "the observed Task attempt's clock stops at its recorded release, deferral or recovery; "
    "a later RUNNING record opens its own measured interval",
    ("control/data_platform/task_telemetry.py", "EXECUTING", "CANCEL_REQUESTED,RUNNING"): EXECUTING,
    (
        "control/product_host/composition/application_session.py",
        "WorkspaceApplicationSession.execute_admitted",
        "QUEUED,RECOVERY_REQUIRED",
    ): RESUMABLE,
    (
        "control/product_host/composition/decision_advancement.py",
        "DecisionAdvancementApplication._in_flight",
        "DEFERRED,QUEUED,RECOVERY_REQUIRED,RUNNING",
    ): "a pending advancement of the strategy answers its own plan whatever target is asked, a "
    "deferred one too, whose run resumes it once due; a cancelling one is not pending",
    (
        "control/product_host/composition/decision_advancement.py",
        "DecisionAdvancementApplication.running",
        "CANCEL_REQUESTED,QUEUED,RUNNING",
    ): "a change of the strategies waits for the update that runs on their rows, one cancelling "
    "until its worker lets go; one put off or stopped holds nobody, since the next plan of its "
    "strategy ends it and plans its day anew",
    (
        "control/product_host/composition/decision_advancement.py",
        "DecisionAdvancementApplication._stopped.stops",
        "DEFERRED,RECOVERY_REQUIRED",
    ): "the stopped updates a rerun takes up as themselves, a deferral once due or one owed its "
    "recovery; only theirs can be an own move, and a blocked update keeps its own stop's way on",
    (
        "control/product_host/composition/decision_advancement.py",
        "DecisionAdvancementApplication.admit.underway",
        "QUEUED,RUNNING",
    ): "the same day asked twice joins the update under way; one owed its recovery, deferred, "
    "cancelling or ended does not do the day now, so a second asker is never answered by it",
    (
        "control/product_host/composition/decision_advancement.py",
        "DecisionAdvancementApplication.admit",
        "BLOCKED,RECOVERY_REQUIRED",
    ): "a stopped update holds work, so the one in its place names itself in it and never ends it",
    (
        "control/product_host/composition/strategy_activation_task.py",
        "StrategyActivationCommand._blocked_first_use",
        "BLOCKED,CANCELLED,RECOVERY_REQUIRED",
    ): "a stopped retry, including one that lost its writer, leaves the earlier held-file stop "
    "owed a continuation until an exact successor is live or succeeds",
    (
        "control/product_host/composition/task_recovery.py",
        "task_facts",
        "BLOCKED,CANCELLED",
    ): "these, and a day owed its recovery, may have been continued: their links and the later "
    "updates are read for the one that did the work",
    (
        "control/product_host/composition/task_recovery.py",
        "GOES_ON",
        "DEFERRED,QUEUED,RECOVERY_REQUIRED,RUNNING",
    ): "a stopped day is not started beside an update that can still do it; one blocked or "
    "cancelled cannot, and hides no other",
    (
        "control/product_host/composition/task_supervision.py",
        "TaskSupervisor.attention.doer.stopped",
        "BLOCKED,RECOVERY_REQUIRED",
    ): "only a day that stopped short is looked for in the publications",
    (
        "control/task_control/registry.py",
        "_WAITING_TASKS",
        "BLOCKED,DEFERRED,QUEUED,RECOVERY_REQUIRED",
    ): "no writer holds these, so their owner may end one in the write that admits its successor",
    (
        "control/product_host/composition/decision_advancement.py",
        "DecisionAdvancementApplication.admit",
        "BLOCKED,SUCCEEDED",
    ): "an exact terminal update can disclose its completed result or its owner's stop and "
    "recovery. Cancelled records cannot be reused, and live joins are decided by Task Control",
    (
        "control/product_host/composition/evidence_review_application.py",
        "EvidenceReviewApplication._active_refresh_task.active",
        "QUEUED,RECOVERY_REQUIRED,RUNNING",
    ): "an evidence refresh still owed; evidence Tasks never defer, and a cancelling one is not",
    (
        "control/product_host/composition/evidence_review_application.py",
        "EvidenceReviewApplication._prepare_tryout",
        "QUEUED,RUNNING",
    ): "the Goal's retained preparation is in flight only while queued or running; in every "
    "other state its recorded Task still owns the trial's review",
    (
        "control/product_host/composition/evidence_review_resume.py",
        "_matching_task.active",
        "QUEUED,RECOVERY_REQUIRED,RUNNING,SUCCEEDED",
    ): "a same-publication preparation may be read while queued, running or needing recovery, "
    "or after success with its packets rechecked; cancelling, cancelled, blocked, deferred and "
    "review-pending Tasks are not selected",
    (
        "control/product_host/composition/evidence_review_application.py",
        "EvidenceReviewApplication.recovery_commands",
        "QUEUED,RECOVERY_REQUIRED",
    ): RESUMABLE,
    (
        "control/product_host/composition/evidence_review_projection.py",
        "EvidenceCroProjector._coverage_progress",
        "CANCEL_REQUESTED,RUNNING",
    ): EXECUTING,
    (
        "control/product_host/composition/feature_trials.py",
        "_TERMINAL",
        "BLOCKED,CANCELLED,SUCCEEDED",
    ): ENDED,
    (
        "control/product_host/composition/resource_estimates.py",
        "_HOLDING_MEMORY",
        "CANCEL_REQUESTED,RUNNING",
    ): "Tasks still executing hold the memory a refused heavy run waits for",
    (
        "control/product_host/composition/goal_check.py",
        "MOVING",
        "CANCEL_REQUESTED,QUEUED,RUNNING",
    ): "a moving Task must end before its goal completes (OP13)",
    (
        "control/product_host/composition/goal_check.py",
        "WAITING",
        "BLOCKED,DEFERRED,RECOVERY_REQUIRED,REVIEW_PENDING",
    ): "a Task waiting on someone or on time is named in the submission's problems",
    (
        "control/product_host/composition/local_web_session.py",
        "LocalPortfolioWebSession.resume_refusal",
        "QUEUED,RECOVERY_REQUIRED",
    ): RESUMABLE,
    (
        "control/product_host/composition/local_web_session.py",
        "LocalPortfolioWebSession._recovery_commands",
        "QUEUED,RECOVERY_REQUIRED",
    ): RESUMABLE,
    (
        "control/product_host/composition/portfolio_operations_core.py",
        "PortfolioRunCommand.execute",
        "CANCELLED,CANCEL_REQUESTED",
    ): "cancelled or cancelling: the run stops at its boundary",
    (
        "control/product_host/composition/portfolio_operations_upkeep.py",
        "PortfolioOperationsUpkeep._tasks_wait",
        "DEFERRED,QUEUED,RUNNING",
    ): "a busy queue puts the verification sweep and the held-state backup off, a deferral "
    "holding the running place too, which they would only queue behind",
    (
        "control/product_host/data_preparation/remediation.py",
        "WorkspaceDataIssueApplication.left_out_by.live",
        "QUEUED,RUNNING",
    ): "an update that still runs has no end yet, so what it set aside up to now counts",
    (
        "control/product_host/composition/portfolio_operations_plans.py",
        "PortfolioOperationsPlans._research_update_readback",
        "QUEUED,RUNNING",
    ): "a resumed dated update offers a bounded wait while it is queued or running; other "
    "states keep their own readback",
    (
        "control/product_host/composition/task_operations.py",
        "_recover",
        "QUEUED,RECOVERY_REQUIRED",
    ): RESUMABLE,
    (
        "control/product_host/composition/portfolio_operations_recovery.py",
        "PortfolioOperationsRecovery._resume_refusal",
        "QUEUED,RECOVERY_REQUIRED",
    ): RESUMABLE,
    (
        "control/product_host/composition/portfolio_operations_core.py",
        "_LIVE_LIFECYCLES",
        "CANCEL_REQUESTED,DEFERRED,QUEUED,RUNNING",
    ): "a status long poll waits for these to move; a deferral moves when its resume is sent",
    (
        "interface/local_application/mcp_stdio.py",
        "_WAITING_LIFECYCLES",
        "CANCEL_REQUESTED,DEFERRED,QUEUED,RUNNING",
    ): "the MCP wait follows the Host STATUS long poll within its remaining budget and "
    "returns settled or recovery-required states immediately",
    (
        "control/product_host/composition/portfolio_operations_core.py",
        "_FINISHED_LIFECYCLES",
        "CANCELLED,SUCCEEDED",
    ): FINISHED,
    (
        "control/product_host/composition/portfolio_updates.py",
        "PortfolioUpdateApplication.admit",
        "QUEUED,RECOVERY_REQUIRED,RUNNING",
    ): "another update in progress refuses a second; updates never defer, and a cancelling one "
    "runs no further step",
    (
        "control/product_host/composition/research_experiments.py",
        "ResearchExperimentApplication._existing_task_answer",
        "QUEUED,RECOVERY_REQUIRED,RUNNING",
    ): "in flight answers REUSED_IN_FLIGHT; any other state answers as itself",
    (
        "control/product_host/composition/result_standing.py",
        "_RUNNING",
        "CANCEL_REQUESTED,DEFERRED,QUEUED,RUNNING",
    ): "a result's Task still on its way; studies never defer",
    (
        "control/product_host/composition/task_recovery.py",
        "_TERMINAL",
        "BLOCKED,CANCELLED,SUCCEEDED",
    ): ENDED,
    (
        "control/product_host/composition/task_recovery.py",
        "_liveness",
        "CANCEL_REQUESTED,RUNNING",
    ): EXECUTING,
    (
        "control/product_host/composition/task_recovery.py",
        "_health_and_incidents",
        "BLOCKED,CANCELLED",
    ): "terminal and blocked: the Guardian's TERMINAL_BLOCKED",
    (
        "control/product_host/composition/task_recovery.py",
        "_health_and_incidents",
        "DEFERRED,RECOVERY_REQUIRED,REVIEW_PENDING",
    ): "waiting on someone or on time: the Guardian's TERMINAL_DEFERRED",
    (
        "control/product_host/composition/task_recovery.py",
        "_STOPPED",
        "BLOCKED,CANCELLED,RECOVERY_REQUIRED",
    ): "blocked or interrupted Tasks owe recovery attention until an exact-version successful "
    "successor or resolved incident proves resolution (P3a), and a ledger-rebuilt one, which "
    "cannot resume, closes as UNRECOVERABLE; a cancelled Task owes none but folds under an "
    "exact-version successor that succeeded (BADGE: unrecoverable stops close, resolved stops "
    "fold under their successor); deferral waits on time, and other states owe no stopped "
    "attention; a successor chain passes through any of these stops to its first success; "
    "this owns the former pending_decisions._STOPPED classification",
    (
        "control/product_host/composition/task_supervision.py",
        "_FINISHED",
        "BLOCKED,CANCELLED,SUCCEEDED",
    ): ENDED,
    (
        "control/product_host/composition/task_supervision.py",
        "TaskSupervisor.supervise_once",
        "BLOCKED,RECOVERY_REQUIRED",
    ): "only blocked or interrupted views may suppress reopening a finding through resolved "
    "attention bound to that exact Task hash (P3a); queued and running liveness remain "
    "classified, while other states gain no resolution shortcut",
    (
        "control/product_host/composition/upgrade_overview.py",
        "upgrade_overview",
        "QUEUED,RECOVERY_REQUIRED",
    ): RESUMABLE,
    (
        "control/product_host/composition/verification_sweep.py",
        "StudyVerificationSweep.due",
        "BLOCKED,CANCELLED,SUCCEEDED",
    ): ENDED,
    (
        "control/product_host/composition/task_kinds.py",
        "admission_waits_for",
        "CANCELLED,SUCCEEDED",
    ): FINISHED,
    (
        "control/product_host/data_preparation/application.py",
        "WorkspacePreparationApplication.plan",
        "CANCELLED,SUCCEEDED",
    ): "an unfinished preparation is one not succeeded or cancelled",
    (
        "control/product_host/data_preparation/application.py",
        "WorkspacePreparationApplication.deferred_task",
        "BLOCKED,DEFERRED",
    ): "the two stops a preparation resumes from by the same plan",
    (
        "control/product_host/data_preparation/application.py",
        "WorkspacePreparationApplication._predecessor",
        "BLOCKED,CANCELLED",
    ): "a predecessor the next preparation may continue from",
    (
        "control/product_host/data_preparation/application.py",
        "WorkspacePreparationApplication._listing_activity",
        "CANCEL_REQUESTED,RUNNING",
    ): EXECUTING,
    (
        "control/product_host/data_preparation/feature_research.py",
        "ResearchFeatureBuildApplication._submit",
        "BLOCKED,RECOVERY_REQUIRED",
    ): "a stopped build is answered, not submitted again",
    (
        "control/product_host/verdicts/strategy_set.py",
        "_ENDED",
        "CANCELLED,SUCCEEDED",
    ): "ended: a set asked for again is another Task; a stopped one goes on where it stood",
    (
        "control/product_host/data_preparation/input_capture.py",
        "ResearchInputCaptureApplication.plan",
        "CANCELLED,SUCCEEDED",
    ): FINISHED,
    (
        "control/product_host/composition/goals.py",
        "GoalApplication._stopped_run_goal",
        "BLOCKED,DEFERRED,REVIEW_PENDING",
    ): "a goal's run stopped on the workspace's data, whose cases that goal's own session "
    "decides; one that needs recovery owes no data decision",
    (
        "control/product_host/data_preparation/remediation.py",
        "stopped_days",
        "BLOCKED,DEFERRED",
    ): "a strategy's latest dated update that stopped or waits, whose ledger says what its rule "
    "decided and the bound it passed; one that needs recovery has made no decision to say",
    (
        "control/product_host/data_preparation/remediation.py",
        "WorkspaceDataIssueApplication._waiting_tasks",
        "BLOCKED,DEFERRED,REVIEW_PENDING",
    ): "a preparation or update waiting on a data decision or on time, which the data issues "
    "continue",
    (
        "control/product_host/data_preparation/research_strategy.py",
        "ResearchStrategyPreparation.prepare",
        "BLOCKED,RECOVERY_REQUIRED",
    ): "a stopped preparation is answered, not prepared again",
    (
        "control/product_host/data_preparation/research_strategy.py",
        "ResearchStrategyPreparation.readback",
        "BLOCKED,CANCELLED",
    ): "an ended unsuccessful preparation offers its verified durable declaration for a "
    "new preview; a succeeded one is read back and an interrupted one is recoverable",
    (
        "control/product_host/maintenance/data_update.py",
        "WorkspaceDataUpdateApplication.admit",
        "QUEUED,RUNNING",
    ): "a second request for a list's update joins the one under way; one owed its recovery or "
    "deferred is that update too, but does nothing now, so its admission says how it goes on",
    (
        "control/product_host/maintenance/data_update.py",
        "bind_existing_data_workspace",
        "BLOCKED,CANCELLED,SUCCEEDED",
    ): ENDED,
    (
        "control/product_host/maintenance/data_update.py",
        "WorkspaceDataUpdateApplication._supplemented",
        "CANCELLED,SUCCEEDED",
    ): "an audit's confirmation joins the membership change it was admitted onto while that "
    "change has not succeeded or been cancelled; a stopped one still takes it on its resume",
    (
        "control/product_host/maintenance/data_update.py",
        "WorkspaceDataUpdateApplication._unfinished",
        "DEFERRED,QUEUED,RECOVERY_REQUIRED,RUNNING",
    ): "a data update that has not ended answers its own plan, a deferred one too, whose run "
    "resumes it once due, and a membership change among them owns its onboarding transition; "
    "a cancelling one is not waiting",
    ("control/task_control/registry.py", "ENDED_TASKS", "CANCELLED,SUCCEEDED"): FINISHED,
    ("control/task_control/registry.py", "_TERMINAL_TASKS", "BLOCKED,CANCELLED,SUCCEEDED"): ENDED,
    (
        "control/task_control/registry.py",
        "_RECOVERY_LINK_STOPPED",
        "BLOCKED,CANCELLED,RECOVERY_REQUIRED",
    ): "a new recovery preview requires the current blocked, cancelled or interrupted source "
    "version (P3a); moving, deferred, review and succeeded sources cannot create it, while "
    "confirmed successors retain the prior preview's source hash",
    (
        "control/task_control/registry.py",
        "_ACTIVE_TASKS",
        "CANCEL_REQUESTED,DEFERRED,RECOVERY_REQUIRED,REVIEW_PENDING,RUNNING",
    ): "started and unended: the one active Task; a queued one is not started",
    (
        "control/task_control/registry.py",
        "DuckDbTaskControlRegistry.pending_task_for_kind.select",
        "QUEUED,RUNNING",
    ): "the producer can still publish readiness; prefer running work to the earliest queued work",
    (
        "control/task_control/registry.py",
        "DuckDbTaskControlRegistry.publication_cancelled",
        "CANCELLED,CANCEL_REQUESTED",
    ): "an accepted or completed cancellation refuses artifact publication",
    (
        "control/task_control/registry.py",
        "DuckDbTaskControlRegistry.request_cancel.operation",
        "CANCELLED,CANCEL_REQUESTED",
    ): "a cancel already asked for or done answers as it stands",
    (
        "control/task_control/registry.py",
        "DuckDbTaskControlRegistry.request_cancel.operation",
        "BLOCKED,QUEUED",
    ): "work that never started, or a ledger-rebuilt stop that cannot resume, cancels at once and "
    "keeps the stop's failure code (BADGE: unrecoverable stops close); running work is asked to "
    "cancel",
    (
        "control/task_control/registry.py",
        "DuckDbTaskControlRegistry.reconcile_after_writer_acquisition.operation.running",
        "CANCEL_REQUESTED,RUNNING",
    ): EXECUTING,
    ("control/task_control/runner.py", "TaskControlRunner._step", "CANCEL_REQUESTED,RUNNING"): (
        "the runner steps on while executing"
    ),
    ("control/task_control/upgrade.py", "_heartbeat_step", "CANCEL_REQUESTED,RUNNING"): (
        "a running or cancelling worker may still write the old lease; refuse its live import"
    ),
    (
        "control/task_control/timing.py",
        "_ENDED",
        "BLOCKED,CANCELLED,DEFERRED,RECOVERY_REQUIRED,REVIEW_PENDING,SUCCEEDED",
    ): "the clock stops: ended, or waiting on someone or on time",
    (
        "foundation/feature_engine/producers/reference_data.py",
        "SectorRefreshStager._load",
        "BLOCKED,DEFERRED,RUNNING",
    ): "the sector staging file's own statuses, not a Task's",
    (
        "foundation/data_layer/project.py",
        "_wait_resolved",
        "BLOCKED,CANCEL_REQUESTED,RECOVERY_REQUIRED,REVIEW_PENDING",
    ): "an ordinary wait resolution retains review, cancellation and explicit recovery; "
    "another waiting Task resumes when its last ordinary wait resolves",
    (
        "interface/local_application/cli_contract.py",
        "_PENDING_STATES",
        "CANCEL_REQUESTED,DEFERRED,QUEUED,RECOVERY_REQUIRED,REVIEW_PENDING,RUNNING",
    ): "pending: the outcome's exit code 3; a waiter ends on WAIT_EXITS among them",
    ("interface/local_application/cli_contract.py", "_REFUSED_STATES", "BLOCKED,CANCELLED"): (
        "refused: the outcome's exit code 2"
    ),
    (
        "interface/local_application/cli_contract.py",
        "ACTION_STATES",
        "RECOVERY_REQUIRED,REVIEW_PENDING",
    ): "waiting on a request: a review to decide (an answer's status), a Task to recover",
    (
        "interface/local_application/dispatcher.py",
        "LocalBackgroundDispatcher._idle_expired",
        "DEFERRED,QUEUED,RECOVERY_REQUIRED,RUNNING",
    ): "owned admitted work keeps the Host; cancelled work still draining is held by _idle_busy",
    (
        "interface/local_application/dispatcher.py",
        "_SETTLED_LIFECYCLES",
        "BLOCKED,CANCELLED,SUCCEEDED",
    ): ENDED,
    (
        "interface/local_application/dispatcher.py",
        "LocalBackgroundDispatcher.resume",
        "QUEUED,RECOVERY_REQUIRED",
    ): RESUMABLE,
    (
        "interface/local_application/dispatcher.py",
        "LocalBackgroundDispatcher.submit",
        "BLOCKED,CANCELLED",
    ): "found stopped or cancelled when admitted: its command has nothing to run, so it is "
    "never read as running while that command waits its turn; a succeeded one still is, its "
    "command publishing",
    (
        "interface/local_application/dispatcher.py",
        "LocalBackgroundDispatcher._waits_its_turn",
        "QUEUED,RECOVERY_REQUIRED",
    ): "a command that returned before its Task's turn came is kept and driven again once the "
    "running place is free; a Task in any other state has nothing left for it",
    (
        "control/product_host/composition/portfolio_operations_core.py",
        "_REFLECTABLE_REVIEW_STATES",
        "CANCELLED,SUCCEEDED",
    ): "A review Task can be read for reflection only once it succeeds or is cancelled. "
    "A blocked Task can still be resumed.",
    (
        "control/product_host/composition/research_history.py",
        "_ENDED",
        "BLOCKED,CANCELLED,SUCCEEDED",
    ): ENDED,
    (
        "control/product_host/composition/research_update_automation.py",
        "_MOVING",
        "CANCEL_REQUESTED,QUEUED,RECOVERY_REQUIRED,RUNNING",
    ): "an update the automation attends still on its way: read again at the next idle; a "
    "deferral waits on its retry time instead",
    (
        "control/product_host/composition/research_update_automation.py",
        "_STOPPED",
        "BLOCKED,CANCELLED",
    ): "an attended update that stopped: its words name the way on, and no plan follows at once ",
}


def _sets() -> set[tuple[str, str, str]]:
    """Each set of two or more lifecycle states in src: its module, scope and members, by the
    facet the commit stage selects this census by (devtools.pipeline.facets)."""
    return {
        (path.relative_to(ROOT).as_posix(), where, members)
        for path in sorted(ROOT.rglob("*.py"))
        for where, members in lifecycle_sets(path.read_text(encoding="utf-8"))
    }


def test_every_lifecycle_set_is_registered_with_its_reason() -> None:
    """requirement (S2): each set of Task states in src is registered with what it holds
    and leaves out, so a new or changed one is classified on purpose before it lands."""

    found = _sets()
    unregistered = sorted(found - set(REGISTER))
    gone = sorted(set(REGISTER) - found)
    assert not unregistered, f"register each with its reason: {unregistered}"
    assert not gone, f"drop the register's entries no longer in src: {gone}"
    assert all(reason.strip() for reason in REGISTER.values())


def test_only_the_data_owners_defer_and_no_transition_sets_review_pending() -> None:
    """Only the data owners defer and no transition sets review pending."""

    from alphalattice.control.product_host.composition.portfolio_research_operations import (
        PortfolioResearchOperations,
    )

    deferring = sorted(
        path.relative_to(ROOT).as_posix()
        for path in ROOT.rglob("*.py")
        if "StageDisposition.DEFERRED" in path.read_text(encoding="utf-8")
    )
    assert deferring == [
        "control/product_host/composition/decision_advancement.py",  # its data stage's
        "control/product_host/data_preparation/application.py",
        "control/product_host/data_preparation/tryout.py",
        "control/product_host/maintenance/data_update.py",
        "control/task_control/runner.py",  # maps the disposition to the Task's lifecycle
    ], deferring
    registry = (ROOT / "control/task_control/registry.py").read_text(encoding="utf-8")
    assert "lifecycle=TaskLifecycle.REVIEW_PENDING" not in registry
    reader = inspect.getsource(PortfolioResearchOperations._deferred_way)
    assert "PREPARATION_TASK_KIND" in reader and "DATA_UPDATE_TASK_KIND" in reader
    assert "DecisionAdvancementApplication.task_kind" in reader
