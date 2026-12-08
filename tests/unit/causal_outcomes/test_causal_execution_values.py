"""Inference values keep the full causal row's admissions and exact economics."""

from datetime import UTC, date, datetime, timedelta, timezone
from itertools import product
from struct import pack
from types import SimpleNamespace

import numpy as np
import pyarrow as pa
import pytest

from alphalattice.capabilities.data.enums import ExecutionVenueStatus
from alphalattice.foundation.causal_outcomes.execution import compile as execution
from alphalattice.foundation.causal_outcomes.execution.compile import (
    ExecutionOpen,
    causal_execution_simple_return,
    derive_causal_execution_row,
    execution_session_status,
)
from alphalattice.foundation.causal_outcomes.execution.contracts import (
    CausalExecutionSchedulePoint,
)
from alphalattice.foundation.causal_outcomes.execution.methods import (
    ExecutionDividendWindows,
    ExecutionOutcomeMethodError,
    build_five_session_recipe,
    period_dividend_for_point,
)
from alphalattice.foundation.market_data_ops.sources.contracts import RawDailyBar
from alphalattice.kernel.identity import is_blake3


def _bar(price: float, volume: int) -> RawDailyBar:
    return RawDailyBar(
        "listing-a", "synthetic", date(2026, 1, 5), price, price, price, price, volume
    )


@pytest.mark.parametrize("dividend", [0.0, 2.0])
@pytest.mark.parametrize(
    "entry,holding,entry_venue,holding_venue,eligible",
    [
        (_bar(100.0, 10), _bar(110.0, 10), None, None, True),
        (ExecutionOpen(100.0, 10), ExecutionOpen(110.0, 10), None, None, True),
        (
            _bar(100.0, 10),
            _bar(110.0, 10),
            ExecutionVenueStatus.VERIFIED_ELIGIBLE,
            ExecutionVenueStatus.VERIFIED_ELIGIBLE,
            True,
        ),
        (None, _bar(110.0, 10), None, None, False),
        (_bar(100.0, 10), None, None, None, False),
        (_bar(100.0, 0), _bar(110.0, 10), None, None, False),
        (_bar(100.0, 10), _bar(110.0, 0), None, None, False),
        (_bar(0.0, 10), _bar(110.0, 10), None, None, False),
        (_bar(100.0, 10), _bar(float("nan"), 10), None, None, False),
        (
            _bar(100.0, 10),
            _bar(110.0, 10),
            ExecutionVenueStatus.HALTED_OR_MARKET_RESTRICTED,
            None,
            False,
        ),
        (
            _bar(100.0, 10),
            _bar(110.0, 10),
            None,
            ExecutionVenueStatus.HALTED_OR_MARKET_RESTRICTED,
            False,
        ),
    ],
    ids=(
        "unrestricted",
        "arrow-open-and-volume",
        "verified",
        "entry-missing",
        "exit-missing",
        "entry-no-volume",
        "exit-no-volume",
        "entry-zero-price",
        "exit-nonfinite-price",
        "entry-restricted",
        "exit-restricted",
    ),
)
def test_inference_return_keeps_the_evidence_rows_exact_value_and_eligibility(
    entry, holding, entry_venue, holding_venue, eligible, dividend
):
    """Control: Inference returns match evidence-row eligibility and exact numerical values."""
    point = CausalExecutionSchedulePoint(
        sequence=1,
        formation_session=date(2026, 1, 2),
        formation_close_at=datetime(2026, 1, 2, 21, tzinfo=UTC),
        entry_session=date(2026, 1, 5),
        entry_open_at=datetime(2026, 1, 5, 14, 30, tzinfo=UTC),
        holding_end_session=date(2026, 1, 6),
        holding_end_open_at=datetime(2026, 1, 6, 14, 30, tzinfo=UTC),
        actual_session_span=2,
    )
    inputs = dict(
        entry_bar=entry,
        holding_bar=holding,
        period_dividend_split_adjusted=dividend,
        entry_venue_status=entry_venue,
        holding_venue_status=holding_venue,
    )
    value = causal_execution_simple_return(**inputs)
    row = derive_causal_execution_row(listing_id="listing-a", symbol="A", point=point, **inputs)
    assert value == row["simple_return"]
    if eligible:
        expected = 0.10000000000000009 if dividend == 0.0 else 0.1200000000000001
        assert pack("!d", value) == pack("!d", expected)
    else:
        assert value is None
    assert is_blake3(row["row_hash"])
    assert is_blake3(row["entry_source_row_hash"])
    assert is_blake3(row["holding_end_source_row_hash"])


@pytest.mark.proves("causal_outcomes.execution_arrays_keep_scalar_results")
def test_execution_columns_preserve_scalar_admission_and_float_bits():
    """Array execution keeps the scalar eligibility and admitted float bits."""
    bars = (
        None,
        SimpleNamespace(open=-1.0, volume=10),
        SimpleNamespace(open=0.0, volume=10),
        SimpleNamespace(open=float("nan"), volume=10),
        SimpleNamespace(open=float("inf"), volume=10),
        SimpleNamespace(open=100.0, volume=None),
        SimpleNamespace(open=100.0, volume=-1),
        SimpleNamespace(open=100.0, volume=0),
        SimpleNamespace(open=100.0, volume=10),
        SimpleNamespace(open=110.0, volume=10),
    )
    venues = (
        None,
        ExecutionVenueStatus.HALTED_OR_MARKET_RESTRICTED,
        ExecutionVenueStatus.VERIFIED_ELIGIBLE,
    )
    pairs = tuple(product(bars, venues))
    cases = tuple(product(pairs, pairs, (0.0, 2.0)))
    entries, exits, cash = zip(*cases, strict=True)

    def columns(pairs):
        return execution.ExecutionOpenColumns(
            np.array([bar.open if bar else np.nan for bar, _ in pairs]),
            np.array([bar.volume if bar and bar.volume is not None else 0 for bar, _ in pairs]),
            np.array([bar is not None for bar, _ in pairs]),
        )

    def venue_column(pairs):
        return np.array([venue for _, venue in pairs], dtype=object)

    actual = execution.execution_values_for_columns(
        columns(entries),
        columns(exits),
        np.asarray(cash),
        entry_venue_status=venue_column(entries),
        holding_venue_status=venue_column(exits),
    )
    for index, ((entry, entry_venue), (holding, holding_venue), dividend) in enumerate(cases):
        value = causal_execution_simple_return(
            entry_bar=entry,
            holding_bar=holding,
            period_dividend_split_adjusted=dividend,
            entry_venue_status=entry_venue,
            holding_venue_status=holding_venue,
        )
        assert actual.entry_status[index] is execution_session_status(
            entry, venue_status=entry_venue
        )
        assert actual.holding_status[index] is execution_session_status(
            holding, venue_status=holding_venue
        )
        if value is None:
            assert np.isnan(actual.simple_return[index])
        else:
            assert pack("!d", actual.simple_return[index]) == pack("!d", value)


@pytest.mark.proves("causal_outcomes.open_rows_keep_exact_nullable_volume")
def test_arrow_open_rows_preserve_exact_nullable_volume():
    """Positional Arrow open reads retain exact integer volume and nulls."""
    exact_volume = (1 << 53) + 1
    rows = pa.table({"volume": pa.array([exact_volume, None], type=pa.int64())})
    volumes, present = execution._open_volume_arrays(rows.column("volume"))

    assert volumes.dtype == np.int64
    assert present is not None
    assert [
        value.item() if valid else None for value, valid in zip(volumes, present, strict=True)
    ] == [
        exact_volume,
        None,
    ]


@pytest.mark.parametrize("off_axis_day", [None, 3, 10])
@pytest.mark.proves("causal_outcomes.execution_arrays_keep_scalar_results")
def test_dividend_windows_keep_the_scalar_boundaries_and_sum_bits(off_axis_day):
    """Dividend windows retain the scalar boundaries, sum bits, and refusal."""
    sessions = tuple(date(2026, 1, day) for day in (2, 5, 6, 7, 8, 9, 12, 13))
    points = tuple(
        CausalExecutionSchedulePoint(
            sequence=sequence,
            formation_session=date(2026, 1, formation),
            formation_close_at=datetime(
                2026, 1, formation, 16, microsecond=42, tzinfo=timezone(timedelta(hours=-5))
            ),
            entry_session=date(2026, 1, entry),
            entry_open_at=datetime(2026, 1, entry, 14, 30, tzinfo=UTC),
            holding_end_session=date(2026, 1, holding),
            holding_end_open_at=datetime(2026, 1, holding, 14, 30, tzinfo=UTC),
            actual_session_span=6,
        )
        for sequence, (formation, entry, holding) in enumerate(((2, 5, 12), (5, 6, 13)), 1)
    )
    dividends = {
        date(2026, 1, 5): 1e100,
        date(2026, 1, 6): 1e-20,
        date(2026, 1, 12): 2e-20,
        date(2026, 1, 13): 5e-20,
    }
    if off_axis_day is not None:
        dividends[date(2026, 1, off_axis_day)] = 50.0
    recipe = build_five_session_recipe()
    window = ExecutionDividendWindows(recipe=recipe, ordered_sessions=sessions, points=points)
    actual = window.read(dividends)
    entry_days = np.asarray([point.entry_session for point in points], dtype="datetime64[D]")
    exact_volume = (1 << 53) + 1
    bars = SimpleNamespace(
        row_offsets=lambda days: np.where(np.isin(days, entry_days), 0, -1),
        columns=lambda rows: execution.ExecutionOpenColumns.from_rows(
            np.array([100.0]), np.array([exact_volume], dtype=np.int64), rows
        ),
        evidence_volumes=lambda _rows, gathered: pa.array(gathered.volume, mask=~gathered.present),
        volume_at=lambda row: exact_volume if row >= 0 else None,
    )
    schedule = execution.ListingExecutionSchedule(points)
    arguments = {
        "listing_id": "listing-a",
        "symbol": "A",
        "windows": window,
        "bars": bars,
        "dividends": dividends,
    }
    if off_axis_day == 10:
        with pytest.raises(ExecutionOutcomeMethodError, match="DIVIDEND_EVENT_OFF_AXIS"):
            schedule.derive(**arguments)
        assert actual.values.size == 0
        return

    actual.require_complete()
    for point, value, expected in zip(
        points, actual.values, (1e-20 + 2e-20, 2e-20 + 5e-20), strict=True
    ):
        scalar = period_dividend_for_point(
            recipe=recipe, dividends=dividends, ordered_sessions=sessions, point=point
        )
        assert pack("!d", value) == pack("!d", scalar) == pack("!d", expected)
    arrow = schedule.derive(**arguments)
    scalar_rows = list(execution.derive_listing_execution_rows(points=points, **arguments))
    assert arrow.to_pylist() == scalar_rows
    assert arrow["holding_end_open_split_adjusted"].null_count == len(points)
    assert arrow["simple_return"].null_count == len(points)


@pytest.mark.parametrize("dividend", [-1.0, float("nan"), float("inf")])
@pytest.mark.parametrize("bar", [None, _bar(100.0, 0), _bar(100.0, 10)])
def test_invalid_dividends_are_refused_even_when_the_bar_cannot_execute(bar, dividend):
    """Control: Invalid dividends are refused before checking execution eligibility."""
    with pytest.raises(ValueError, match=r"^causal execution dividend is invalid$"):
        causal_execution_simple_return(
            entry_bar=bar, holding_bar=bar, period_dividend_split_adjusted=dividend
        )
