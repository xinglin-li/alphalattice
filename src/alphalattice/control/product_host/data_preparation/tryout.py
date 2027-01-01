"""Scope the existing workspace preparation Task to the five-minute trial."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid5

from alphalattice.control.data_platform.readiness import (
    WorkspaceConsentAction,
    WorkspaceReadinessConsent,
)
from alphalattice.control.data_platform.tryout_readiness import TrialReadiness
from alphalattice.control.task_control.runner import StageDisposition, StageExecutionResult
from alphalattice.foundation.market_data_ops.runtime.tryout_onboarding import TrialFetchInterrupted
from alphalattice.foundation.market_data_ops.runtime.universe_onboarding import (
    CurrentUniverseOnboardingStatus,
    DataTargetSessionLag,
)
from alphalattice.foundation.market_data_ops.sources.tryout import (
    TRYOUT_FETCH_INCOMPLETE,
    TRYOUT_INSUFFICIENT_LISTINGS,
    TRYOUT_LISTINGS,
    TRYOUT_SOURCE,
    TRYOUT_STANDARD,
    TRYOUT_WINDOW,
    discover_tryout_candidates,
    read_tryout_candidates,
)
from alphalattice.foundation.market_data_ops.sources.universe import candidate_manifest_document

from . import application as preparation


class TrialPreparation(preparation.WorkspacePreparationApplication):
    """Use the installed confirmation and execution runner with trial-only data."""

    def _gate(self) -> TrialReadiness:
        current = super()._gate()
        return TrialReadiness(
            market_data=current.market_data,
            feature_state=current.feature_state,
            panel_state=current.panel_state,
            profile_path=current.profile_path,
            provider=current.provider,
            _profile_id=current.market_profile_id,
            source_loader=self.source_loader or discover_tryout_candidates,
        )

    def readback(self, task_id: UUID | None = None) -> dict[str, Any]:
        """Name the trial's source."""
        return {**super().readback(task_id), "sources": [TRYOUT_SOURCE]}

    def plan(self, **request: Any) -> dict[str, Any]:
        """Describe the trial's list and history on a new trial plan."""
        answer = super().plan(**request)
        if answer.get("initial_history_years") is not None:
            answer["initial_history_years"] = TRYOUT_STANDARD.minimum_history_calendar_years
            answer["universe"] = "the Nasdaq-100, as a fund filing lists it"
            answer |= {
                "candidate_count": len(TRYOUT_LISTINGS),
                "candidate_count_basis": "SHIPPED_LIST",
            }
        return answer

    def _warm_feature_workers(self, task: preparation.TaskRecord) -> bool | None:
        """A trial ranks its own prices and prepares no Feature, so it needs no worker."""
        return False

    def replan_refusal(self, task: preparation.TaskRecord) -> str | None:
        """Keep an underfilled trial blocked under its recorded failure code."""
        if task.failure_code == TRYOUT_INSUFFICIENT_LISTINGS:
            return TRYOUT_INSUFFICIENT_LISTINGS
        return super().replan_refusal(task)

    def _perform(
        self,
        task: preparation.TaskRecord,
        plan: preparation.WorkspacePreparationPlan,
        stage: str,
        execution: preparation.TaskExecution,
    ) -> dict[str, Any] | StageExecutionResult:
        if plan.workspace_manifest.purpose != "TRYOUT" or plan.existing_inputs is not None:
            raise ValueError("candidate manifest does not match the workspace preparation scope")
        if stage == preparation.STAGES[0]:
            self._sources_allowed()
            return self._freeze_trial()
        if stage == preparation.STAGES[1]:
            self._sources_allowed()
            return self._prepare_trial(task, plan, stage, execution)
        if stage == preparation.STAGES[3]:
            updated = self._publish(task, data_update=plan.binding)
            return {"binding_hash": None, "manifest_hash": updated.manifest_hash}
        # Its prices are all a trial ranks: no Feature is prepared and no Factor input verified.
        return {"binding_hash": None, "status": "TRIAL_PRICES_ONLY"}

    def _freeze_trial(self) -> dict[str, Any]:
        from ..storage.contracts import storage_input_estimate  # lazy: at data admission

        captured = self.clock()
        bootstrap = (self.source_loader or discover_tryout_candidates)(observed_at=captured)
        if bootstrap.standard != TRYOUT_STANDARD:
            raise ValueError("candidate manifest does not match the workspace preparation scope")
        estimate = storage_input_estimate(
            active_listing_count=len(bootstrap.candidate_symbols),
            research_session_count=TRYOUT_WINDOW.days,
        )
        preparation.require_storage_capacity(
            self.session.workspace, additional_bytes=estimate["estimated_core_bytes"]
        )
        return {
            "captured_at": captured.isoformat(),
            "candidate": candidate_manifest_document(bootstrap.source_manifest),
            "input_estimate": estimate,
        }

    def _prepare_trial(
        self,
        task: preparation.TaskRecord,
        plan: preparation.WorkspacePreparationPlan,
        stage: str,
        execution: preparation.TaskExecution,
    ) -> dict[str, Any] | StageExecutionResult:
        gate = self._gate()
        profile = plan.binding.market_profile_id
        state = gate.market_data.readiness.load(profile)
        if state is not None and state.status != "ONBOARDING_IN_PROGRESS":
            manifest = gate.market_data.current_quality_filtered_research_manifest(
                market_profile_id=profile
            )
            if manifest is None:
                raise ValueError("workspace_preparation.data_not_ready")
            return {"manifest_revision": manifest.revision_sha256}
        if state is not None:
            onboarding = gate.resume_onboarding()
        else:
            sources = self._load(task.task_id, preparation.STAGES[0])
            assert sources is not None
            onboarding = gate.start_trial(
                WorkspaceReadinessConsent(
                    consent_id=uuid5(NAMESPACE_URL, plan.plan_hash),
                    market_profile_id=profile,
                    action=WorkspaceConsentAction.INITIALIZE,
                    approved_at=datetime.fromisoformat(task.input.payload["approved_at"]),
                ),
                read_tryout_candidates(sources["candidate"]),
                target_session=plan.target_session,
            )
        runner = onboarding.runner
        self._save(task, preparation.ONBOARDING, {"onboarding_id": runner.onboarding_id})
        retained = runner.retained_progress()
        activity = self._bound_listing_observer(task, execution, stage, retained)
        runner.listing_observer = activity.observe

        def cancelled() -> bool:
            return (
                self.session.task_control_registry.task(task.task_id).lifecycle
                is preparation.TaskLifecycle.CANCEL_REQUESTED
            )

        def publish_progress(progress) -> None:
            activity.flush(progress)
            self._listings_progress(task, self._progress_values(stage, progress))

        def checkpoint() -> bool:
            publish_progress(runner.retained_progress())
            if cancelled():
                return False
            self._capacity(task)
            return True

        if self._load(task.task_id, "progress", optional=True) is None:
            publish_progress(retained)
        outcome = None
        while outcome is None or outcome.status is CurrentUniverseOnboardingStatus.RUNNING:
            preparation.host_stop.checkpoint()
            if cancelled():
                return StageExecutionResult(StageDisposition.CANCELLED)
            self._capacity(task)
            try:
                outcome = runner.run(
                    observed_at=self.clock(),
                    minimum_target_listings=TRYOUT_STANDARD.minimum_factor_listings,
                    checkpoint=checkpoint,
                )
            except (TrialFetchInterrupted, DataTargetSessionLag):
                publish_progress(runner.retained_progress())
                return StageExecutionResult(
                    StageDisposition.DEFERRED, failure_code=TRYOUT_FETCH_INCOMPLETE
                )
            publish_progress(outcome)
        if outcome.status is CurrentUniverseOnboardingStatus.COMPLETED:
            ready = gate.complete_onboarding(onboarding, outcome, observed_at=self.clock())
            assert ready.manifest is not None
            return {"manifest_revision": ready.manifest.revision_sha256}
        if outcome.status is CurrentUniverseOnboardingStatus.DEFERRED:
            return StageExecutionResult(
                StageDisposition.DEFERRED, failure_code=TRYOUT_FETCH_INCOMPLETE
            )
        return StageExecutionResult(
            StageDisposition.BLOCKED,
            failure_code=outcome.failure_code or "workspace_preparation.data_incomplete",
        )
