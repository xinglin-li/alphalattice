from datetime import date
from functools import partial
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest
from curl_cffi.requests.exceptions import DNSError
from curl_cffi.requests.exceptions import Timeout as CurlTimeout
from yfinance.exceptions import YFPricesMissingError, YFTzMissingError

from alphalattice.foundation.market_data_ops.sources.providers import (
    RATE_LIMIT_BACKOFF_CAP_SECONDS,
    ProviderFetchError,
    YFinanceMarketDataProvider,
    names_no_symbol,
)
from alphalattice.kernel.egress import EgressRefusal

TEST_SOURCE = "src/alphalattice/foundation/market_data_ops/sources/providers.py"


@pytest.mark.proves("market_data_ops.a_rate_limited_retry_backs_off")
def test_a_rate_limited_retry_waits_longer_each_time_up_to_its_cap():
    """A retry after a rate limit waits, doubling up to its cap, where another retryable failure,
    or a last attempt, waits for nothing."""
    waits: list[float] = []
    limited = ProviderFetchError("data.rate_limited", "429", retryable=True)
    for attempt in (1, 2, 10, 11):
        assert limited.backed_off(attempt, 11, sleep=waits.append) is limited
    timeout = ProviderFetchError("data.provider_timeout", "timeout", retryable=True)
    timeout.backed_off(1, 11, sleep=waits.append)
    assert waits == [2.0, 4.0, RATE_LIMIT_BACKOFF_CAP_SECONDS]  # the last attempt waits for none


def _provider_read(monkeypatch, answer, method="fetch_action_history"):
    """The adapter's read on a stood-in yfinance whose Ticker answers `answer`: a history
    frame, or the exception reading it raises."""
    monkeypatch.setenv("ALPHALATTICE_NETWORK_DISABLED", "0")  # the stand-in never connects

    class Ticker:
        def __init__(self, _symbol, session=None):
            self._data = SimpleNamespace(get=lambda *_args, **_kwargs: None)

        @property
        def actions(self):
            if isinstance(answer, BaseException):
                raise answer
            return answer

        def history(self, **options):
            """Return the same finished frame as the standalone action read."""
            assert options["repair"] is True
            return self.actions

    provider = YFinanceMarketDataProvider(Path("unused"))
    provider._runtime_module = SimpleNamespace(
        Ticker=Ticker, data=SimpleNamespace(lru_cache_freezeargs=lambda get: get)
    )
    return partial(getattr(provider, method), listing_id="listing-aapl", provider_symbol="AAPL")


@pytest.mark.proves("market_data_ops.provider_exceptions_map_to_failure_codes")
@pytest.mark.parametrize(
    ("raised", "code", "retryable"),
    [
        (EgressRefusal("egress.host_not_allowed", "yahoo"), "egress.host_not_allowed", False),
        (TimeoutError("read"), "data.provider_timeout", True),
        (RuntimeError("HTTP 429 Too Many Requests"), "data.rate_limited", True),
        (RuntimeError("curl: session already in use"), "data.provider_session_unstable", True),
        (RuntimeError("database is locked"), "data.provider_session_unstable", True),
        (CurlTimeout("curl: (28) Operation timed out", 28), "data.provider_timeout", True),
        (ValueError("unexpected payload"), "data.provider_fetch_failed", False),
    ],
    ids=("egress", "timeout", "rate-limit", "curl-session", "locked", "curl-timeout", "other"),
)
def test_each_provider_exception_maps_to_its_failure_code(monkeypatch, raised, code, retryable):
    """A provider exception becomes its stable failure code and retry flag: an egress refusal keeps
    its own, timeouts, rate limits and session instability retry, and anything else does not."""
    with pytest.raises(ProviderFetchError) as caught:
        _provider_read(monkeypatch, raised)(start=date(2026, 2, 9), end=date(2026, 2, 9))
    assert (caught.value.code, caught.value.retryable) == (code, retryable)


@pytest.mark.proves("market_data_ops.a_source_not_reached_says_nothing_of_a_symbol")
@pytest.mark.parametrize(
    ("raised", "none_such"),
    [
        (YFPricesMissingError("NOPE", ""), True),
        (YFTzMissingError("NOPE"), True),
        (DNSError("curl: (6) Could not resolve host"), False),
        (TimeoutError("read"), False),
    ],
    ids=("no-prices", "no-such-symbol", "no-host", "timeout"),
)
def test_only_the_sources_own_word_says_a_symbol_is_none(monkeypatch, raised, none_such):
    """The first two and a host that is not found have one failure code, so the code alone would
    call a real company missing whenever the network is down."""
    with pytest.raises(ProviderFetchError) as caught:
        _provider_read(monkeypatch, raised)(start=date(2026, 2, 9), end=date(2026, 2, 9))
    assert names_no_symbol(caught.value) is none_such


@pytest.mark.proves("market_data_ops.provider_frame_actions_inside_the_window")
@pytest.mark.parametrize(
    "missing_timestamp", [False, True], ids=("dated-bars", "missing-timestamp")
)
def test_a_frames_actions_are_its_window_splits_dividends_and_gains(monkeypatch, missing_timestamp):
    """The same frame feeds bars, actions and adjusted closes with their existing bounds."""

    def reject_row_series(_frame):
        raise AssertionError("history projection must read columns")

    monkeypatch.setattr(pd.DataFrame, "iterrows", reject_row_series)
    frame = pd.DataFrame(
        {
            "Open": [10.0] * 4,
            "High": [12.0] * 4,
            "Low": [9.0] * 4,
            "Close": [11.0] * 4,
            "Volume": [100, 200, 300, 400],
            "Adj Close": [9.5, 10.0, 10.5, 11.0],
            "Stock Splits": [0.0, 0.0, 3.0, 0.0],
            "Dividends": [0.5, 0.25, 0.0, 0.0],
            "Capital Gains": [0.0, 0.0, 0.0, 0.1],
            "Repaired?": [False, True, False, False],
        },
        index=pd.to_datetime(
            ["2026-02-09", "2026-02-10", None if missing_timestamp else "2026-03-16", "2026-03-17"],
            utc=True,
        ),
    )
    window = {"start": date(2026, 2, 10), "end": date(2026, 3, 17)}
    if missing_timestamp:
        for method in ("fetch_hydration", "fetch_action_history", "fetch_adjusted_close_history"):
            with pytest.raises(TypeError, match="Cannot compare NaT"):
                _provider_read(monkeypatch, frame, method)(**window)
        return

    hydration = _provider_read(monkeypatch, frame, "fetch_hydration")(**window)
    assert [row["session_date"] for row in hydration.daily_rows] == [
        "2026-02-10",
        "2026-03-16",
        "2026-03-17",
    ]
    assert hydration.daily_rows[0] == {
        "session_date": "2026-02-10",
        "open": 10.0,
        "high": 12.0,
        "low": 9.0,
        "close": 11.0,
        "volume": 200.0,
        "split_ratio": 0.0,
        "cash_dividend": 0.25,
        "capital_gain": 0.0,
    }
    assert hydration.repaired_sessions == (date(2026, 2, 10),)
    assert hydration.actions == _provider_read(monkeypatch, frame)(**window)
    assert [
        (a.effective_date, a.action_kind, a.cash_amount, a.new_shares_per_old_share)
        for a in hydration.actions
    ] == [
        (date(2026, 2, 10), "CASH_DIVIDEND", 0.25, None),
        (date(2026, 3, 16), "SPLIT", None, 3.0),
        (date(2026, 3, 17), "CAPITAL_GAIN", 0.1, None),
    ]
    assert hydration.adjusted_closes == _provider_read(
        monkeypatch, frame, "fetch_adjusted_close_history"
    )(**window)
    assert [point.adjusted_close for point in hydration.adjusted_closes] == [10.0, 10.5, 11.0]
    refuse = _provider_read(monkeypatch, frame.assign(Dividends=-0.25))
    with pytest.raises(ProviderFetchError, match="negative dividend") as refused:
        refuse(start=date(2026, 2, 9), end=date(2026, 2, 9))
    assert refused.value.code == "data.invalid_action_payload"


@pytest.mark.proves("market_data_ops.provider_repaired_history_converted_once")
@pytest.mark.parametrize(
    ("opens", "splits", "dividends", "refusal"),
    [
        ([10.0, 10.5, 10.2, 10.4], [0.0, 0.0, 0.0, 0.0], [0.0] * 4, None),
        ([10.0, 10.5, 3.5, 3.6], [0.0, 0.0, 3.0, 0.0], [0.0] * 4, "remains close to unrepaired"),
        ([10.0, 10.5, 60.0, 61.0], [0.0] * 4, [0.0] * 4, "unexplained split-sized"),
        ([10.0, 10.5, 60.0, 61.0], [0.0] * 4, [0.0, 0.0, 1.0, 0.0], None),
    ],
    ids=("repaired", "unrepaired-split", "unexplained-jump", "jump-on-a-cash-day"),
)
def test_a_repaired_history_is_converted_once_and_refused_as_the_row_check_refuses(
    monkeypatch, opens, splits, dividends, refusal
):
    """A repaired history's values convert once, a non-finite one to a missing value and a whole
    volume to its float; its split check reads those columns and goes through the row check only
    for a history it does not accept, which refuses it by the row check's own words."""
    from alphalattice.foundation.market_data_ops.sources import providers

    row_checks: list[str] = []
    row_check = providers.validate_split_adjusted_history

    def counted(rows, *, symbol):
        row_checks.append(symbol)
        return row_check(rows, symbol=symbol)

    monkeypatch.setattr(providers, "validate_split_adjusted_history", counted)
    frame = pd.DataFrame(
        {
            "Open": opens,
            "High": [max(value, 70.0) for value in opens],
            "Low": [1.0] * 4,
            "Close": [11.0, float("nan"), float("inf"), 11.0],
            "Volume": [100, 200, 300, 400],
            "Adj Close": [9.5, 10.0, 10.5, 11.0],
            "Stock Splits": splits,
            "Dividends": dividends,
            "Capital Gains": [0.0] * 4,
            "Repaired?": [False, True, True, False],
        },
        index=pd.to_datetime(["2026-02-09", "2026-02-10", "2026-02-11", "2026-02-12"], utc=True),
    )
    window = {"start": date(2026, 2, 9), "end": date(2026, 2, 12)}
    if refusal is not None:
        with pytest.raises(ProviderFetchError, match=refusal) as refused:
            _provider_read(monkeypatch, frame, "fetch_hydration")(**window)
        assert refused.value.code == "data.unrepaired_split_adjustment"
        assert row_checks == ["AAPL"]  # the row check names the refusal
        return
    hydration = _provider_read(monkeypatch, frame, "fetch_hydration")(**window)
    assert row_checks == []  # the columnar check accepted it on the converted columns
    assert [row["close"] for row in hydration.daily_rows] == [11.0, None, None, 11.0]
    assert [type(row["volume"]) for row in hydration.daily_rows] == [float] * 4
    assert hydration.daily_rows[2]["open"] == opens[2]
    assert hydration.repaired_sessions == (date(2026, 2, 10), date(2026, 2, 11))
