"""Compose ordinary first use with the shared raw price reader."""

from __future__ import annotations

from datetime import date, datetime

from alphalattice.control.data_platform.readiness import (
    ReadinessOnboarding,
    SourceLoader,
    WorkspaceReadinessConsent,
    WorkspaceReadinessGate,
)
from alphalattice.foundation.market_data_ops.runtime.shared_onboarding import with_shared_prices
from alphalattice.foundation.market_data_ops.sources.universe import CurrentUniverseBootstrap

from .application import WorkspacePreparationApplication


class SharedPriceReadiness(WorkspaceReadinessGate):
    """Supply reusable raw prices once the existing owner has verified the scope."""

    def start_approved_onboarding(
        self,
        consent: WorkspaceReadinessConsent,
        *,
        source_loader: SourceLoader | None = None,
        target_session: date | None = None,
    ) -> ReadinessOnboarding:
        """Supply retained raw prices after the confirmed candidate scope is read."""
        load = source_loader or self.source_loader

        def scoped(*, observed_at: datetime) -> CurrentUniverseBootstrap:
            bootstrap = load(observed_at=observed_at)
            if target_session is not None:
                self.provider = with_shared_prices(
                    self.provider,
                    self.market_data,
                    self.profile_path,
                    bootstrap,
                    target=target_session,
                    observed_at=observed_at,
                )
            return bootstrap

        return super().start_approved_onboarding(
            consent, source_loader=scoped, target_session=target_session
        )

    def resume_onboarding(self) -> ReadinessOnboarding:
        """Rebind retained raw prices for the original onboarding scope."""
        onboarding = super().resume_onboarding()
        runner = onboarding.runner
        runner.provider = with_shared_prices(
            runner.provider,
            self.market_data,
            self.profile_path,
            onboarding.bootstrap,
            target=runner.as_of_session,
            observed_at=onboarding.bootstrap.source_manifest.as_of_timestamp,
        )
        return onboarding


class SharedPricePreparation(WorkspacePreparationApplication):
    """Bind a shared-price readiness gate at the ordinary preparation entry."""

    def _gate(self) -> SharedPriceReadiness:
        gate = super()._gate()
        return SharedPriceReadiness(
            market_data=gate.market_data,
            feature_state=gate.feature_state,
            panel_state=gate.panel_state,
            profile_path=gate.profile_path,
            provider=gate.provider,
            source_loader=gate.source_loader,
            _profile_id=gate.market_profile_id,
        )
