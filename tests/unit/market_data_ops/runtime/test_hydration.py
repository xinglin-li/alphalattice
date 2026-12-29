"""One market unit's requests: its retries, and what keeps the next one from starting."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest

from alphalattice.foundation.market_data_ops.runtime.hydration import acquire_hydration
from alphalattice.foundation.market_data_ops.sources.providers import ProviderFetchError

TEST_SOURCE = "src/alphalattice/foundation/market_data_ops/runtime/hydration.py"
DAY = date(2026, 7, 31)


class _Down:
    """A source that answers no request, each worth another try."""

    name = "down"

    def __init__(self) -> None:
        self.sent = 0

    def fetch_hydration(self, **_asked: Any) -> Any:
        self.sent += 1
        raise ProviderFetchError("data.provider_fetch_failed", "no answer", retryable=True)


@pytest.mark.proves("market_data_ops.a_retry_asks_leave_as_a_first_request_does")
def test_a_retry_does_not_start_once_the_source_may_not_be_asked() -> None:
    """Leave is asked before each try: the first is sent, and the second never starts."""
    source, leave = _Down(), iter((True, False))

    def before_each() -> None:
        if not next(leave):
            raise ProviderFetchError("data.stopped", "no leave", retryable=True)

    with pytest.raises(ProviderFetchError) as stopped:
        acquire_hydration(
            source,
            listing_id="one",
            provider_symbol="ONE",
            start=DAY,
            end=DAY,
            before_each=before_each,
        )
    assert (stopped.value.code, source.sent) == ("data.stopped", 1)
