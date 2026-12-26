"""Readiness admission for the trial's listed inputs."""

from __future__ import annotations

from datetime import date

from alphalattice.foundation.market_data_ops.runtime.tryout_onboarding import (
    TrialUniverseOnboarding,
)
from alphalattice.foundation.market_data_ops.sources.manifest import UniverseManifest
from alphalattice.foundation.market_data_ops.sources.tryout import (
    TRYOUT_WINDOW,
    read_tryout_candidates,
)
from alphalattice.foundation.market_data_ops.sources.universe import (
    CurrentUniverseBootstrap,
    candidate_manifest_document,
)
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository

from .readiness import (
    ReadinessOnboarding,
    WorkspaceConsentAction,
    WorkspaceReadinessConsent,
    WorkspaceReadinessGate,
    WorkspaceReadinessStatus,
    _utc,
    latest_settled_us_session,
)


def too_new_listings(
    market_data: MarketDataRepository, market_profile_id: str, prepared: UniverseManifest
) -> tuple[str, ...]:
    """The trial's listed symbols its prepared data leaves out: publication admits no other gap
    than a history that began inside the trial's window."""
    record = market_data.readiness.load(market_profile_id)
    if record is None or record.active_candidate_manifest_document is None:
        raise ValueError("workspace readiness has no completed trial")
    listed = read_tryout_candidates(record.active_candidate_manifest_document).candidate_symbols
    kept = {listing.symbol for listing in prepared.listings}
    return tuple(symbol for symbol in listed if symbol not in kept)


class TrialReadiness(WorkspaceReadinessGate):
    """Keep trial admissions and resumes in the workspace that owns the trial."""

    def start_trial(
        self,
        consent: WorkspaceReadinessConsent,
        bootstrap: CurrentUniverseBootstrap,
        *,
        target_session: date,
    ) -> ReadinessOnboarding:
        """Admit and persist the first data task for an approved trial."""
        now = _utc(consent.approved_at)
        if (
            consent.market_profile_id != self.market_profile_id
            or consent.action is not WorkspaceConsentAction.INITIALIZE
            or self.market_data.readiness.load(self.market_profile_id) is not None
        ):
            raise ValueError("workspace readiness has no matching trial initialization approval")
        if target_session > latest_settled_us_session(now):
            raise ValueError("workspace_readiness.target_not_available_at_approval")
        proposal = self._initial_proposal(bootstrap)
        runner = TrialUniverseOnboarding(
            store=self.market_data,
            bootstrap=bootstrap,
            profile_path=self.profile_path,
            provider=self.provider,
            as_of_session=target_session,
            history_start=target_session - TRYOUT_WINDOW,
        )
        self.market_data.bootstrap(runner.acquisition_manifest)
        runner.admit(observed_at=now)
        status = WorkspaceReadinessStatus.ONBOARDING_IN_PROGRESS
        transition = self.market_data.record_manifest_transition(
            transition_id=proposal.transition_id,
            market_profile_id=self.market_profile_id,
            prior_manifest_revision=None,
            membership_fingerprint=proposal.membership_fingerprint,
            additions=proposal.additions,
            removals=(),
            lifecycle=status.value,
            approved_at=now,
            created_at=now,
        )
        self.market_data.readiness.save(
            market_profile_id=self.market_profile_id,
            status=WorkspaceReadinessStatus.ONBOARDING_IN_PROGRESS.value,
            active_manifest_id=None,
            active_manifest_revision=None,
            active_membership_fingerprint=None,
            active_candidate_manifest_document=None,
            pending_membership_fingerprint=proposal.membership_fingerprint,
            pending_candidate_manifest_document=candidate_manifest_document(
                bootstrap.source_manifest
            ),
            last_checked_at=now,
            last_changed_at=None,
            failure_code=None,
            observed_at=now,
        )
        return ReadinessOnboarding(
            runner=runner, bootstrap=bootstrap, transition_id=transition.transition_id
        )

    def resume_onboarding(self) -> ReadinessOnboarding:
        """Reopen the captured trial without reading a regular candidate manifest."""
        state = self.market_data.readiness.load(self.market_profile_id)
        if state is None or state.status != WorkspaceReadinessStatus.ONBOARDING_IN_PROGRESS.value:
            raise ValueError("workspace readiness has no resumable onboarding")
        persisted = self.market_data.resumable_current_universe_onboarding_input(
            market_profile_id=self.market_profile_id
        )
        if persisted is None:
            raise ValueError("workspace readiness onboarding has no resumable task input")
        onboarding_id, document, history_start, as_of_session = persisted
        bootstrap = read_tryout_candidates(document)
        runner = TrialUniverseOnboarding(
            store=self.market_data,
            bootstrap=bootstrap,
            profile_path=self.profile_path,
            provider=self.provider,
            as_of_session=as_of_session,
            history_start=history_start,
        )
        if runner.onboarding_id != onboarding_id:
            raise ValueError("workspace readiness trial onboarding binding changed")
        return ReadinessOnboarding(
            runner=runner,
            bootstrap=bootstrap,
            transition_id=self._initial_proposal(bootstrap).transition_id,
        )
