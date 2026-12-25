"""Shared bounded acquisition of an admitted market history."""

from datetime import date
from typing import Final

from alphalattice.foundation.market_data_ops.sources.providers import (
    HistoricalHydrationProvider,
    HydrationEvidence,
    ProviderFetchError,
)
from alphalattice.kernel.execution import ExecutionStopped, stop_reason

DEFAULT_HYDRATION_RETRIES: Final = 2


def acquire_hydration(
    provider: HistoricalHydrationProvider,
    *,
    listing_id: str,
    provider_symbol: str,
    start: date,
    end: date,
    retry_budget: int = DEFAULT_HYDRATION_RETRIES,
) -> HydrationEvidence:
    """Fetch one admitted market unit, including the current stop and retry rules."""
    for attempt in range(1, retry_budget + 1):
        if reason := stop_reason():
            raise ExecutionStopped(reason)
        try:
            return provider.fetch_hydration(
                listing_id=listing_id, provider_symbol=provider_symbol, start=start, end=end
            )
        except ProviderFetchError as exc:
            if exc.code in {"data.rate_limited", "data.provider_session_unstable"}:
                raise
            if not exc.retryable or attempt == retry_budget:
                raise
    raise AssertionError("bounded hydration retry did not return")
