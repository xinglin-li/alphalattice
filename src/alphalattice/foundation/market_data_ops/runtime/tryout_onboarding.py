"""Run trial onboarding with the existing price writer and retained listing units."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from concurrent.futures import Future
from datetime import date, datetime
from typing import Any

from alphalattice.foundation.market_data_ops.sources.providers import (
    DEFERRED_PROVIDER_CODES,
    HistoricalHydrationProvider,
    HydrationEvidence,
    MarketDataProvider,
    ProviderFetchError,
)
from alphalattice.foundation.market_data_ops.sources.sanitization import SanitizedColumns
from alphalattice.foundation.market_data_ops.sources.tryout import (
    TRYOUT_FETCH_INCOMPLETE,
    TRYOUT_INSUFFICIENT_LISTINGS,
    TRYOUT_STANDARD,
    trial_acquisition,
)
from alphalattice.foundation.market_data_ops.storage.duckdb import CurrentUniverseOnboardingListing

from .universe_onboarding import (
    CurrentUniverseOnboarding,
    CurrentUniverseOnboardingOutcome,
    CurrentUniverseOnboardingStatus,
    _Acquired,
    _onboarding_id,
)

_ListingFailure = tuple[CurrentUniverseOnboardingListing, ProviderFetchError]
_HydrationDownload = Future[tuple[HydrationEvidence, float]]


class TrialFetchInterrupted(ProviderFetchError):
    """The trial must settle retained work before it can offer another attempt."""

    def __init__(self) -> None:
        """Report an interrupted trial fetch that needs another confirmation."""
        super().__init__(
            TRYOUT_FETCH_INCOMPLETE, "The trial provider did not finish.", retryable=False
        )


class _TrialProvider:
    """Keep provider interruptions eligible for the next confirmed trial attempt."""

    def __init__(self, provider: MarketDataProvider) -> None:
        self.provider = provider
        self.name = provider.name

    def __getattr__(self, name: str) -> Any:
        return getattr(self.provider, name)

    def fetch_daily(self, symbols: Sequence[str], *, start: date, end: date) -> Any:
        try:
            return self.provider.fetch_daily(symbols, start=start, end=end)
        except ProviderFetchError as error:
            if error.code in DEFERRED_PROVIDER_CODES:
                raise
            raise TrialFetchInterrupted from error

    def fetch_action_history(self, **request: Any) -> Any:
        try:
            return self.provider.fetch_action_history(**request)
        except ProviderFetchError as error:
            if error.code in DEFERRED_PROVIDER_CODES:
                raise
            raise TrialFetchInterrupted from error

    def fetch_adjusted_close_history(self, **request: Any) -> Any:
        try:
            return self.provider.fetch_adjusted_close_history(**request)
        except ProviderFetchError as error:
            if error.code in DEFERRED_PROVIDER_CODES:
                raise
            raise TrialFetchInterrupted from error


class _HydratingTrialProvider(_TrialProvider):
    def fetch_hydration(self, **request: Any) -> HydrationEvidence:
        provider = self.provider
        if not isinstance(provider, HistoricalHydrationProvider):
            raise TypeError("trial provider does not implement historical hydration")
        try:
            return provider.fetch_hydration(**request)
        except ProviderFetchError as error:
            if error.code in DEFERRED_PROVIDER_CODES:
                raise
            raise TrialFetchInterrupted from error


class TrialUniverseOnboarding(CurrentUniverseOnboarding):
    """Hold the trial's list and require each listing old enough to rank for publication."""

    def __post_init__(self) -> None:
        """Bind onboarding to the whole list and its acquisition manifest."""
        super().__post_init__()
        if self.bootstrap.standard != TRYOUT_STANDARD:
            raise ValueError("candidate manifest does not match the workspace preparation scope")
        if self.requested_listing_ids or self.retry_of is not None:
            raise ValueError("trial onboarding resumes the original full basket")
        self.acquisition_manifest = trial_acquisition(self.profile_path, self.bootstrap)
        assert self.history_start is not None
        self.onboarding_id = _onboarding_id(
            self.bootstrap,
            self.acquisition_manifest,
            history_start=self.history_start,
            as_of_session=self.as_of_session,
        )
        provider = self.provider
        self.provider = (
            _HydratingTrialProvider(provider)
            if isinstance(provider, HistoricalHydrationProvider)
            else _TrialProvider(provider)
        )

    def _advance_listings(
        self,
        pending: Sequence[CurrentUniverseOnboardingListing],
        *,
        observed_at: datetime,
        workers: int,
        checkpoint: Callable[[], bool] | None,
    ) -> tuple[list[_ListingFailure], int]:
        failures, workers = super()._advance_listings(
            pending, observed_at=observed_at, workers=workers, checkpoint=checkpoint
        )
        if failures and all(error.code == TRYOUT_FETCH_INCOMPLETE for _, error in failures):
            raise TrialFetchInterrupted()
        return failures, workers

    def _accept_download(
        self,
        item: CurrentUniverseOnboardingListing,
        future: _HydrationDownload,
        ready: list[_Acquired],
        failures: list[_ListingFailure],
        *,
        observed_at: datetime,
    ) -> None:
        error = future.exception(timeout=0)
        if isinstance(error, TrialFetchInterrupted):
            failures.append((item, error))
            return
        super()._accept_download(item, future, ready, failures, observed_at=observed_at)

    def _refresh_raw(
        self, item: CurrentUniverseOnboardingListing, *, observed_at: datetime
    ) -> SanitizedColumns | ProviderFetchError | None:
        try:
            return super()._refresh_raw(item, observed_at=observed_at)
        except TrialFetchInterrupted as error:
            return error

    def _advance_listing_without_evidence(
        self, item: CurrentUniverseOnboardingListing, *, observed_at: datetime
    ) -> ProviderFetchError | None:
        try:
            return super()._advance_listing_without_evidence(item, observed_at=observed_at)
        except TrialFetchInterrupted as error:
            return error

    def _audit_refused(
        self,
        item: CurrentUniverseOnboardingListing,
        exc: ProviderFetchError | ValueError,
        refused: list[_ListingFailure],
        *,
        observed_at: datetime,
        on_provider_refusal: Callable[[], None] | None,
    ) -> None:
        if isinstance(exc, TrialFetchInterrupted):
            if on_provider_refusal is not None:
                on_provider_refusal()
            refused.append((item, exc))
            return
        super()._audit_refused(
            item, exc, refused, observed_at=observed_at, on_provider_refusal=on_provider_refusal
        )

    def _record_listing_failure(
        self,
        listing: CurrentUniverseOnboardingListing,
        *,
        code: str | ProviderFetchError,
        observed_at: datetime,
        state: str,
    ) -> None:
        if getattr(code, "code", code) == TRYOUT_FETCH_INCOMPLETE:
            raise TrialFetchInterrupted()
        super()._record_listing_failure(listing, code=code, observed_at=observed_at, state=state)

    def _close_run(
        self, now: datetime, *, minimum_target_listings: int | None = None
    ) -> CurrentUniverseOnboardingOutcome:
        units = self.store.current_universe_onboarding_listings(self.onboarding_id)
        if not any(unit.state in {"PENDING", "RAW_READY", "QUALITY_ELIGIBLE"} for unit in units):
            outcome = self._outcome(
                CurrentUniverseOnboardingStatus.BLOCKED, failure_code=TRYOUT_INSUFFICIENT_LISTINGS
            )
            ready, too_new = outcome.feature_ready, outcome.exclusion_counts["history_ineligible"]
            if ready < TRYOUT_STANDARD.minimum_factor_listings or ready + too_new != len(units):
                self.store.set_current_universe_onboarding_lifecycle(
                    self.onboarding_id, lifecycle="BLOCKED", observed_at=now
                )
                return outcome
        return super()._close_run(now, minimum_target_listings=minimum_target_listings)
