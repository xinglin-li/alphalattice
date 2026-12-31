"""Shared bounded acquisition of an admitted market history."""

from collections.abc import Callable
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
    before_each: Callable[[], None] | None = None,
) -> HydrationEvidence:
    """Fetch one admitted market unit, including the current stop and retry rules. What
    `before_each` request raises keeps it, and every later one, from starting."""
    for attempt in range(1, retry_budget + 1):
        if before_each is not None:
            before_each()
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
            exc.backed_off(attempt, retry_budget)
    raise AssertionError("bounded hydration retry did not return")
