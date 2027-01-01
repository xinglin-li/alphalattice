"""Offline equivalence and boundary tests for the performance closure."""

from __future__ import annotations

import json
import time
from dataclasses import replace
from datetime import UTC, date, datetime
from types import SimpleNamespace

import duckdb
import numpy as np
import pandas as pd
import pytest
from yfinance import data as yfinance_data

from alphalattice.foundation.feature_engine.catalog.contracts import FeatureCatalog
from alphalattice.foundation.feature_engine.producers.base_materializer import (
    BaseFeatureMaterializer,
)
from alphalattice.foundation.market_data_ops.publication.projection import _bar_hash
from alphalattice.foundation.market_data_ops.sources.contracts import RawDailyBar
from alphalattice.foundation.market_data_ops.sources.manifest import (
    ManifestListing,
    MarketProfile,
    UniverseManifest,
)
from alphalattice.foundation.market_data_ops.sources.providers import (
    ProviderFetchError,
    YFinanceMarketDataProvider,
)
from alphalattice.foundation.market_data_ops.sources.sanitization import (
    CorruptedPayload,
    SanitizedBatch,
    sanitize_payload,
)
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
from alphalattice.kernel.identity import blake3_digest

NOW = datetime(2026, 8, 3, 22, tzinfo=UTC)


def _manifest() -> UniverseManifest:
    profile = MarketProfile(
        "performance-fixture",
        "Performance fixture",
        "US",
        "USD",
        "XNYS",
        "yfinance",
        "unadjusted",
        date(2026, 8, 3),
        "CURRENT_UNIVERSE_RESEARCH_ONLY",
    )
    return UniverseManifest(
        "performance-fixture",
        profile,
        (ManifestListing("listing-aapl", "AAPL", "XNAS", "AAPL"),),
        "a" * 64,
    )


def _rows(sessions: tuple[date, ...]) -> tuple[dict[str, object], ...]:
    return tuple(
        {
            "session_date": session.isoformat(),
            "open": 100.0,
            "high": 101.0,
            "low": 99.0,
            "close": 100.0,
            "volume": 1_000 + index,
            "split_ratio": 2.0 if index == 1_000 else 0.0,
            "cash_dividend": 0.25 if index == 2_000 else 0.0,
            "capital_gain": 0.0,
        }
        for index, session in enumerate(sessions)
    )


def _legacy_bar_loop(bars) -> float:
    connection = duckdb.connect(":memory:")
    connection.execute(
        """
        CREATE TABLE raw_daily_bar_current (
            listing_id VARCHAR, provider VARCHAR, session_date DATE,
            open DOUBLE, high DOUBLE, low DOUBLE, close DOUBLE, volume BIGINT,
            payload_hash VARCHAR, observed_at TIMESTAMP,
            PRIMARY KEY (listing_id, provider, session_date)
        );
        CREATE TABLE data_quality (
            listing_id VARCHAR PRIMARY KEY, latest_session DATE,
            quality_state VARCHAR, summary VARCHAR, updated_at TIMESTAMP
        );
        """
    )
    started = time.perf_counter()
    connection.execute("BEGIN TRANSACTION")
    for bar in bars:
        payload_hash = _bar_hash(bar)
        current = connection.execute(
            """SELECT payload_hash FROM raw_daily_bar_current
            WHERE listing_id = ? AND provider = ? AND session_date = ?""",
            [bar.listing_id, bar.provider, bar.session_date],
        ).fetchone()
        if current is None:
            connection.execute(
                "INSERT INTO raw_daily_bar_current VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    bar.listing_id,
                    bar.provider,
                    bar.session_date,
                    bar.open,
                    bar.high,
                    bar.low,
                    bar.close,
                    bar.volume,
                    payload_hash,
                    NOW.replace(tzinfo=None),
                ],
            )
        connection.execute(
            """
            INSERT INTO data_quality VALUES (?, ?, 'READY', 'validated raw payload', ?)
            ON CONFLICT (listing_id) DO UPDATE SET
                latest_session = greatest(data_quality.latest_session, excluded.latest_session),
                updated_at = excluded.updated_at
            """,
            [bar.listing_id, bar.session_date, NOW.replace(tzinfo=None)],
        )
    connection.execute("COMMIT")
    elapsed = time.perf_counter() - started
    connection.close()
    return elapsed


def test_set_based_raw_persistence_is_equivalent_idempotent_and_faster(tmp_path) -> None:
    sessions = tuple(pd.bdate_range("2016-01-04", periods=2_520).date)
    manifest = _manifest()
    market_data = MarketDataRepository(tmp_path / "workspace")
    market_data.bootstrap(manifest)
    payload = {"AAPL": tuple(reversed(_rows(sessions)))}
    batch = sanitize_payload(manifest, "yfinance", payload, ("AAPL",))

    started = time.perf_counter()
    first = market_data.apply_validated_batch(
        manifest, batch, ingestion_id="initial", observed_at=NOW
    )
    set_seconds = time.perf_counter() - started
    legacy_seconds = _legacy_bar_loop(batch.bars)

    assert first == {
        "inserted": 2_520,
        "corrected": 0,
        "action_inserted": 2,
        "action_corrected": 0,
    }
    assert legacy_seconds / max(set_seconds, 1e-9) >= 20
    assert market_data.revision_count("listing-aapl") == 0
    assert market_data.action_revision_count("listing-aapl") == 0

    replay = market_data.apply_validated_batch(
        manifest, batch, ingestion_id="initial", observed_at=NOW
    )
    assert replay == {
        "inserted": 0,
        "corrected": 0,
        "action_inserted": 0,
        "action_corrected": 0,
    }

    corrected_bars = tuple(
        replace(bar, close=101) if bar.session_date == sessions[500] else bar for bar in batch.bars
    )
    corrected_actions = tuple(
        replace(action, cash_amount=0.5) if action.action_kind == "CASH_DIVIDEND" else action
        for action in batch.actions
    )
    corrected = SanitizedBatch("yfinance", corrected_bars, corrected_actions)
    outcome = market_data.apply_validated_batch(
        manifest, corrected, ingestion_id="correction", observed_at=NOW
    )
    assert outcome == {
        "inserted": 0,
        "corrected": 1,
        "action_inserted": 0,
        "action_corrected": 1,
    }
    assert market_data.revision_count("listing-aapl") == 1
    assert market_data.action_revision_count("listing-aapl") == 1
    assert market_data.apply_validated_batch(
        manifest, corrected, ingestion_id="correction", observed_at=NOW
    ) == {
        "inserted": 0,
        "corrected": 0,
        "action_inserted": 0,
        "action_corrected": 0,
    }
    connection = duckdb.connect(str(market_data.path), read_only=True)
    try:
        assert (
            connection.execute("SELECT count(*) FROM raw_daily_bar_current").fetchone()[0] == 2_520
        )
        assert connection.execute(
            "SELECT session_date, payload_hash FROM raw_daily_bar_current ORDER BY session_date"
        ).fetchall() == [(bar.session_date, _bar_hash(bar)) for bar in corrected_bars]
        assert (
            connection.execute(
                "SELECT count(*) FROM corporate_action_current WHERE status = 'ACTIVE'"
            ).fetchone()[0]
            == 2
        )
    finally:
        connection.close()


def _canonical_digest(value: object) -> str:
    """The canonical JSON digest a raw bar's payload hash is defined as."""
    payload = json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str
    )
    return blake3_digest(payload.encode("utf-8"))


def test_bar_payload_hash_is_the_canonical_json_digest(request) -> None:
    """Eviction preserves canonical digests across supported bar payload shapes."""
    from alphalattice.foundation.market_data_ops.publication import projection as owner

    request.addfinalizer(owner.configure_text_memo)
    owner.configure_text_memo(capacity=1)
    fields = ("listing_id", "provider", "session_date", "open", "high", "low", "close", "volume")
    bar = RawDailyBar(
        "listing-aapl", "yfinance", date(2026, 1, 2), 100.0, 101.25, 99.5, 100.75, 1_000
    )
    shapes = (
        # Written directly: plain text (unescaped under ensure_ascii=False), a date,
        # finite floats at their repr's edges, ints.
        bar,
        replace(bar, open=-0.0, high=5e-324, low=1e-7, close=0.1 + 0.2, volume=0),
        replace(bar, high=1.7976931348623157e308, close=1e16, volume=1_000.0),
        replace(bar, listing_id="listing-é-東京\u2028\x7f", volume=-1),
        # Left to the encoder: non-finite and numpy numbers, a bool or null volume,
        # escaped text, a datetime session.
        replace(bar, close=float("nan")),
        replace(bar, high=float("inf"), low=float("-inf")),
        replace(bar, close=np.float64(100.75), volume=np.int64(7)),
        replace(bar, volume=True),
        replace(bar, volume=None),
        replace(bar, listing_id='listing-"aapl"'),
        replace(bar, provider="y\\finance"),
        replace(bar, provider="y\nfinance"),
        replace(bar, session_date=datetime(2026, 1, 2, 21, 30)),
    )
    for shape in (*shapes, *shapes):
        expected = _canonical_digest({name: getattr(shape, name) for name in fields})
        assert _bar_hash(shape) == expected, shape
        assert owner._plain_text.cache_info().currsize == 1


class _Cache:
    def set_cache_location(self, _location: str) -> None:
        return None


class _Ticker:
    def __init__(self, frame: pd.DataFrame, calls: list[dict[str, object]]) -> None:
        self.frame = frame
        self.calls = calls
        self._data = SimpleNamespace(get=lambda *_args, **_kwargs: None)

    def history(self, **kwargs):
        self.calls.append(kwargs)
        return self.frame

    @property
    def actions(self) -> pd.DataFrame:
        return self.frame


class _YFinance:
    cache = _Cache()
    data = yfinance_data

    def __init__(self, frame: pd.DataFrame) -> None:
        self.frame = frame
        self.calls: list[dict[str, object]] = []

    def Ticker(self, _symbol: str, *, session=None) -> _Ticker:
        del session
        return _Ticker(self.frame, self.calls)


def _use_fake_yahoo(monkeypatch: pytest.MonkeyPatch, fake: _YFinance) -> None:
    """Run the real adapter against in-memory history without granting network access."""
    monkeypatch.setattr(YFinanceMarketDataProvider, "_module", lambda _self: fake)
    monkeypatch.setattr(
        "alphalattice.foundation.market_data_ops.sources.providers.require_network",
        lambda _source: None,
    )


def _history_frame() -> pd.DataFrame:
    index = pd.to_datetime(["2026-01-01", "2026-01-02", "2026-01-05", "2026-01-06"])
    return pd.DataFrame(
        {
            "Open": [49.5, 50.0, 50.0, 51.0],
            "High": [50.5, 50.5, 51.0, 52.0],
            "Low": [49.0, 49.5, 49.0, 50.0],
            "Close": [50.0, 50.0, 50.0, 51.0],
            "Adj Close": [49.5, 49.75, 50.0, 51.0],
            "Volume": [1_000, 1_100, 2_000, 2_100],
            "Dividends": [0.0, 0.5, 0.0, 0.0],
            "Stock Splits": [0.0, 0.0, 2.0, 0.0],
            "Capital Gains": [0.0, 0.0, 0.0, 0.25],
            "Repaired?": [False, False, True, False],
        },
        index=index,
    )


def test_one_response_hydration_splits_evidence_and_filters_window(tmp_path, monkeypatch) -> None:
    fake = _YFinance(_history_frame())
    _use_fake_yahoo(monkeypatch, fake)
    provider = YFinanceMarketDataProvider(tmp_path / "cache")
    evidence = provider.fetch_hydration(
        listing_id="listing-aapl",
        provider_symbol="AAPL",
        start=date(2026, 1, 2),
        end=date(2026, 1, 6),
    )

    assert len(fake.calls) == 1
    assert fake.calls[0] == {
        "start": "2026-01-02",
        "end": "2026-01-07",
        "auto_adjust": False,
        "actions": True,
        "repair": True,
        "raise_errors": True,
    }
    assert tuple(row["session_date"] for row in evidence.daily_rows) == (
        "2026-01-02",
        "2026-01-05",
        "2026-01-06",
    )
    assert [(item.action_kind, item.effective_date) for item in evidence.actions] == [
        ("CASH_DIVIDEND", date(2026, 1, 2)),
        ("SPLIT", date(2026, 1, 5)),
        ("CAPITAL_GAIN", date(2026, 1, 6)),
    ]
    assert all(item.listing_id == "listing-aapl" for item in evidence.actions)
    assert len(evidence.adjusted_closes) == 3
    assert evidence.repaired_sessions == (date(2026, 1, 5),)
    assert evidence.provider_policy_hash is not None
    legacy_daily = provider.fetch_daily(("AAPL",), start=date(2026, 1, 2), end=date(2026, 1, 6))[
        "AAPL"
    ]
    legacy_actions = provider.fetch_action_history(
        listing_id="listing-aapl",
        provider_symbol="AAPL",
        start=date(2026, 1, 2),
        end=date(2026, 1, 6),
    )
    legacy_adjusted = provider.fetch_adjusted_close_history(
        listing_id="listing-aapl",
        provider_symbol="AAPL",
        start=date(2026, 1, 2),
        end=date(2026, 1, 6),
    )
    assert evidence.daily_rows == legacy_daily
    assert evidence.actions == legacy_actions
    assert evidence.adjusted_closes == legacy_adjusted


def test_provider_rejects_unrepaired_split_discontinuity(tmp_path, monkeypatch) -> None:
    frame = _history_frame().copy()
    frame.loc[frame.index[:2], ["Open", "High", "Low", "Close"]] *= 2.0
    fake = _YFinance(frame)
    _use_fake_yahoo(monkeypatch, fake)

    with pytest.raises(ProviderFetchError) as captured:
        YFinanceMarketDataProvider(tmp_path / "cache").fetch_hydration(
            listing_id="listing-aapl",
            provider_symbol="AAPL",
            start=date(2026, 1, 1),
            end=date(2026, 1, 6),
        )

    assert captured.value.code == "data.unrepaired_split_adjustment"
    assert captured.value.retryable is False


def test_provider_rejects_other_split_day_price_discontinuity(tmp_path, monkeypatch) -> None:
    frame = _history_frame().copy()
    frame.loc[frame.index[2], ["Open", "High", "Low", "Close"]] *= 6.0
    fake = _YFinance(frame)
    _use_fake_yahoo(monkeypatch, fake)

    with pytest.raises(ProviderFetchError) as captured:
        YFinanceMarketDataProvider(tmp_path / "cache").fetch_hydration(
            listing_id="listing-aapl",
            provider_symbol="AAPL",
            start=date(2026, 1, 1),
            end=date(2026, 1, 6),
        )

    assert captured.value.code == "data.unrepaired_split_adjustment"
    assert captured.value.retryable is False


def test_provider_allows_cash_event_explained_price_discontinuity(tmp_path, monkeypatch) -> None:
    frame = _history_frame().iloc[:2].copy()
    frame.loc[frame.index[0], ["Open", "High", "Low", "Close"]] = [
        123.0,
        124.0,
        122.0,
        123.5,
    ]
    frame.loc[frame.index[1], ["Open", "High", "Low", "Close"]] = [
        20.5,
        22.0,
        20.0,
        21.5,
    ]
    frame.loc[frame.index[1], "Dividends"] = 103.75
    frame.loc[:, "Stock Splits"] = 0.0
    fake = _YFinance(frame)
    _use_fake_yahoo(monkeypatch, fake)

    evidence = YFinanceMarketDataProvider(tmp_path / "cache").fetch_hydration(
        listing_id="listing-kdp",
        provider_symbol="KDP",
        start=date(2026, 1, 1),
        end=date(2026, 1, 2),
    )

    assert len(evidence.daily_rows) == 2


@pytest.mark.parametrize("value", [pytest.param(float("nan"), id="nan"), 0.0, -1.0])
def test_one_response_hydration_rejects_invalid_adjusted_close(
    tmp_path, monkeypatch, value
) -> None:
    frame = _history_frame().iloc[1:].copy()
    frame.loc[frame.index[0], "Adj Close"] = value
    fake = _YFinance(frame)
    _use_fake_yahoo(monkeypatch, fake)
    provider = YFinanceMarketDataProvider(tmp_path / "cache")
    with pytest.raises(ProviderFetchError) as captured:
        provider.fetch_hydration(
            listing_id="listing-aapl",
            provider_symbol="AAPL",
            start=date(2026, 1, 2),
            end=date(2026, 1, 6),
        )
    assert captured.value.code == "data.invalid_adjusted_close_payload"
    assert "2026-01-02" in str(captured.value)


def _seasonality_reference(
    sessions: pd.DatetimeIndex,
    closes: np.ndarray,
    *,
    years: int,
    minimum_observations: int,
) -> np.ndarray:
    output = np.full(len(sessions), np.nan)
    visible_month_closes: dict[tuple[int, int], float] = {}
    for position, evaluation in enumerate(sessions):
        if position:
            visible = sessions[position - 1]
            visible_month_closes[(visible.year, visible.month)] = float(closes[position - 1])
        if position + 1 < minimum_observations:
            continue
        ordered = tuple(sorted(visible_month_closes.items()))
        monthly_returns = {
            key: float(np.log(close / prior_close))
            for (key, close), (_prior_key, prior_close) in zip(
                ordered[1:], ordered[:-1], strict=True
            )
            if prior_close > 0.0
        }
        if years == 1:
            selected = ((evaluation.year - 1, evaluation.month),)
        else:
            selected = tuple(
                key
                for key in monthly_returns
                if key[1] == evaluation.month and key[0] < evaluation.year
            )[-years:]
        values = [monthly_returns[key] for key in selected if key in monthly_returns]
        if len(values) == years:
            output[position] = float(np.mean(values))
    return output


def test_vectorized_seasonality_matches_full_history_reference_for_20_listings() -> None:
    sessions = pd.bdate_range("2016-01-04", periods=2_520)
    catalog = FeatureCatalog.load()
    specs = {item.factor_id: item for item in catalog.factors}
    materializer = BaseFeatureMaterializer(catalog)
    market_rng = np.random.default_rng(10_000)
    market_close = 100.0 * np.cumprod(1.0 + market_rng.normal(0.0002, 0.01, len(sessions)))
    market_frame = pd.DataFrame(
        {
            "session_date": sessions,
            "open_raw": market_close * 0.997,
            "high_raw": market_close * 1.01,
            "low_raw": market_close * 0.99,
            "close_raw": market_close,
            "volume_raw": market_rng.integers(1_000_000, 5_000_000, len(sessions)),
            "open_split_adjusted": market_close * 0.997,
            "high_split_adjusted": market_close * 1.01,
            "low_split_adjusted": market_close * 0.99,
            "close_split_adjusted": market_close,
            "provider_adjusted_close": market_close,
            "close_total_return_adjusted": market_close,
        }
    )
    for seed in range(20):
        rng = np.random.default_rng(seed)
        close = 100.0 * np.cumprod(1.0 + rng.normal(0.0002, 0.01, len(sessions)))
        frame = pd.DataFrame(
            {
                "session_date": sessions,
                "open_raw": close * 0.997,
                "high_raw": close * 1.01,
                "low_raw": close * 0.99,
                "close_raw": close,
                "volume_raw": rng.integers(1_000_000, 5_000_000, len(sessions)),
                "open_split_adjusted": close * 0.997,
                "high_split_adjusted": close * 1.01,
                "low_split_adjusted": close * 0.99,
                "close_split_adjusted": close,
                "provider_adjusted_close": close,
                "close_total_return_adjusted": close,
            }
        )
        block = materializer.materialize_listing(
            listing_id=f"seasonality-{seed}", projected_bars=frame, market_bars=market_frame
        )
        for factor_id, years in (("seasonality_12m", 1),):
            expected = _seasonality_reference(
                sessions,
                close,
                years=years,
                minimum_observations=specs[factor_id].minimum_observations,
            )
            actual = block.values[factor_id].to_numpy(dtype=float)
            np.testing.assert_array_equal(np.isnan(actual), np.isnan(expected))
            np.testing.assert_allclose(actual, expected, rtol=1e-12, atol=1e-12, equal_nan=True)


def test_one_response_hydration_rejects_empty_payload(tmp_path, monkeypatch) -> None:
    fake = _YFinance(_history_frame().iloc[0:0])
    _use_fake_yahoo(monkeypatch, fake)
    with pytest.raises(ProviderFetchError) as captured:
        YFinanceMarketDataProvider(tmp_path / "cache").fetch_hydration(
            listing_id="listing-aapl",
            provider_symbol="AAPL",
            start=date(2026, 1, 2),
            end=date(2026, 1, 6),
        )
    assert captured.value.code == "data.empty_payload"


def test_hydration_host_rejects_ticker_identity_mismatch() -> None:
    with pytest.raises(CorruptedPayload) as captured:
        sanitize_payload(
            _manifest(),
            "yfinance",
            {"MSFT": _rows((date(2026, 1, 2),))},
            ("AAPL",),
        )
    assert captured.value.code == "SYMBOL_MISMATCH"


def test_one_response_hydration_maps_shared_session_instability(tmp_path, monkeypatch) -> None:
    class UnstableTicker(_Ticker):
        def history(self, **_kwargs):
            raise RuntimeError("curl multi handle session already in use")

    class UnstableYFinance(_YFinance):
        def Ticker(self, _symbol: str, *, session=None):
            del session
            return UnstableTicker(self.frame, self.calls)

    fake = UnstableYFinance(_history_frame())
    _use_fake_yahoo(monkeypatch, fake)
    with pytest.raises(ProviderFetchError) as captured:
        YFinanceMarketDataProvider(tmp_path / "cache").fetch_hydration(
            listing_id="listing-aapl",
            provider_symbol="AAPL",
            start=date(2026, 1, 2),
            end=date(2026, 1, 6),
        )
    assert captured.value.code == "data.provider_session_unstable"
