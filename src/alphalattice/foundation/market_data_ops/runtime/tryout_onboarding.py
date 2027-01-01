"""Run trial onboarding with the existing price writer and retained listing units."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from concurrent.futures import Future
from datetime import date, datetime
from typing import Any

from alphalattice.foundation.market_data_ops.sources.providers import (
    DEFERRED_PROVIDER_CODES,
    INCOMPLETE,
    NO_SUCH,
    REFUSED,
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
    listing_outcome_category,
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


def _settles(error: ProviderFetchError) -> bool:
    """Whether the run itself settles this failure: a deferral, or an answer that came and gives
    this one share no whole prices. Where no answer came, the trial waits for another attempt."""
    return error.code in DEFERRED_PROVIDER_CODES or error.answer in {NO_SUCH, INCOMPLETE, REFUSED}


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
            if _settles(error):
                raise
            raise TrialFetchInterrupted from error

    def fetch_action_history(self, **request: Any) -> Any:
        try:
            return self.provider.fetch_action_history(**request)
        except ProviderFetchError as error:
            if _settles(error):
                raise
            raise TrialFetchInterrupted from error

    def fetch_adjusted_close_history(self, **request: Any) -> Any:
        try:
            return self.provider.fetch_adjusted_close_history(**request)
        except ProviderFetchError as error:
            if _settles(error):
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
            if _settles(error):
                raise
            raise TrialFetchInterrupted from error


class TrialUniverseOnboarding(CurrentUniverseOnboarding):
    """Hold the trial's list, and publish it without the listings that have no whole prices to
    rank by while its floor of others is ready."""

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
        if isinstance(code, ProviderFetchError) and code.answer == INCOMPLETE:
            code = "data.provider_fetch_failed"  # a cut answer, empty or not, is no word on a share
        super()._record_listing_failure(listing, code=code, observed_at=observed_at, state=state)

    def _close_run(
        self, now: datetime, *, minimum_target_listings: int | None = None
    ) -> CurrentUniverseOnboardingOutcome:
        units = self.store.current_universe_onboarding_listings(self.onboarding_id)
        waiting = any(unit.state in {"PENDING", "RAW_READY", "QUALITY_ELIGIBLE"} for unit in units)
        ready = sum(unit.state == "FEATURE_READY" for unit in units)
        if not waiting and ready < TRYOUT_STANDARD.minimum_factor_listings:
            unanswered = [
                unit
                for unit in units
                if listing_outcome_category(unit.state, failure_code=unit.failure_code)
                == "ACQUISITION_FAILURE"
                and unit.failure_code != "data.empty_payload"  # the source has none of it
            ]
            if len(unanswered) + ready >= TRYOUT_STANDARD.minimum_factor_listings:
                for unit in unanswered:  # a busy source: the next attempt asks for them again
                    self._mark_listing(unit, state="PENDING", observed_at=now, origin=None)
                raise TrialFetchInterrupted()
            self.store.set_current_universe_onboarding_lifecycle(
                self.onboarding_id, lifecycle="BLOCKED", observed_at=now
            )
            return self._outcome(
                CurrentUniverseOnboardingStatus.BLOCKED, failure_code=TRYOUT_INSUFFICIENT_LISTINGS
            )
        return super()._close_run(now, minimum_target_listings=minimum_target_listings)
