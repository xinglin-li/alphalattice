"""Calendar-aware normalization, corporate actions, and deterministic quality gates."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, datetime
from uuid import uuid4

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc

from alphalattice.capabilities.data.calendar import canonicalize_calendar_schedule
from alphalattice.capabilities.data.contracts import DataQualityReport, SymbolQualityReport
from alphalattice.capabilities.data.errors import DataQualityError
from alphalattice.markets import holding_market, market

MISSING_RATIO_LIMIT = 0.02
MAXIMUM_CONSECUTIVE_GAP = 20
EXTREME_MOVE_THRESHOLD = 0.50


def _anniversary(value: date, years: int = 10) -> date:
    try:
        return value.replace(year=value.year - years)
    except ValueError:
        return value.replace(year=value.year - years, day=28)


def _longest_false_run(present: np.ndarray) -> int:
    """The longest run of False in ``present``, in its order."""
    if not present.size or present.all():
        return 0
    padded = np.concatenate(([True], present, [True])).astype(np.int8)
    edges = np.flatnonzero(np.diff(padded))
    return int((edges[1::2] - edges[::2]).max())


def _symbol_report(
    *,
    symbol: str,
    calendar_id: str,
    rows: Mapping[str, np.ndarray],
    expected: np.ndarray,
) -> SymbolQualityReport:
    """One symbol's report from its rows' columns, in table order, as whole-array counts."""
    dates = rows["session_date"]
    unique_dates = np.unique(dates)
    present = np.isin(expected, unique_dates)
    expected_count = int(expected.size)
    missing = expected_count - int(np.count_nonzero(present))
    missing_ratio = missing / expected_count if expected_count else 1.0
    duplicate_rows = int(dates.size - unique_dates.size)
    non_monotonic_rows = int(np.count_nonzero(dates[1:] <= dates[:-1]))
    open_, high, low, close = (
        rows[name] for name in ("open_raw", "high_raw", "low_raw", "close_raw")
    )
    invalid_ohlc_rows = int(
        np.count_nonzero(
            (np.minimum(np.minimum(open_, high), np.minimum(low, close)) <= 0.0)
            | (high < np.maximum(open_, close))
            | (low > np.minimum(open_, close))
            | (high < low)
        )
    )
    invalid_volume_rows = int(np.count_nonzero(rows["volume_negative"]))
    dividend, split = rows["cash_dividend"], rows["split_ratio"]
    invalid_corporate_action_rows = int(np.count_nonzero((dividend < 0.0) | (split <= 0.0)))
    previous = close[:-1]
    with np.errstate(divide="ignore", invalid="ignore"):
        moved = np.abs(close[1:] / previous - 1.0) > EXTREME_MOVE_THRESHOLD
    extreme_move_rows = int(
        np.count_nonzero((previous != 0.0) & moved & (split[1:] == 1.0) & (dividend[1:] == 0.0))
    )
    availability_after_as_of = int(np.count_nonzero(rows["available_after_as_of"]))

    reasons: list[str] = []
    first_session = unique_dates[0].astype(date) if unique_dates.size else None
    last_session = unique_dates[-1].astype(date) if unique_dates.size else None
    if not expected_count or first_session is None or unique_dates[0] > expected[0]:
        reasons.append("history_shorter_than_ten_calendar_years")
    if missing_ratio > MISSING_RATIO_LIMIT:
        reasons.append(f"missing_ratio_exceeds_0.02:{missing}/{expected_count}")
    maximum_gap = _longest_false_run(present)
    if maximum_gap > MAXIMUM_CONSECUTIVE_GAP:
        reasons.append(f"maximum_consecutive_gap_exceeds_20:{maximum_gap}")
    for label, count in (
        ("duplicate_rows", duplicate_rows),
        ("non_monotonic_rows", non_monotonic_rows),
        ("invalid_ohlc_rows", invalid_ohlc_rows),
        ("invalid_volume_rows", invalid_volume_rows),
        ("invalid_corporate_action_rows", invalid_corporate_action_rows),
        ("availability_after_as_of", availability_after_as_of),
    ):
        if count:
            reasons.append(f"{label}:{count}")

    try:
        holding_market(market(calendar_id))
    except ValueError as error:
        raise DataQualityError(
            "unknown calendar mapping", code="data.provider_schema_drift"
        ) from error
    return SymbolQualityReport(
        symbol=symbol,
        calendar_id=calendar_id,
        expected_sessions=expected_count,
        observed_sessions=expected_count - missing,
        missing_sessions=missing,
        missing_ratio=missing_ratio,
        maximum_consecutive_gap=maximum_gap,
        duplicate_rows=duplicate_rows,
        non_monotonic_rows=non_monotonic_rows,
        invalid_ohlc_rows=invalid_ohlc_rows,
        invalid_volume_rows=invalid_volume_rows,
        invalid_corporate_action_rows=invalid_corporate_action_rows,
        extreme_move_rows=extreme_move_rows,
        first_session=first_session,
        last_session=last_session,
        eligible=not reasons,
        reasons=tuple(reasons),
    )


def diagnose_daily_table(
    table: pa.Table,
    *,
    symbol_calendars: Mapping[str, str],
    schedule: pa.Table,
    as_of_timestamp: datetime,
    created_at: datetime,
) -> DataQualityReport:
    """Compare daily rows with the qualified ten-year session schedule.

    Read by column: a symbol's rows are the table's values at its row positions, in table
    order, and its expected sessions the schedule's sessions of its calendar from the
    anniversary on, in the schedule's canonical order -- the same rows and sessions a row
    mapping per table row and per schedule row gave, which cost a first use's onboarding
    about 20 s over its ~500 listings.
    """
    canonical_schedule = canonicalize_calendar_schedule(schedule)
    calendars_by_symbol = {
        symbol.strip().upper(): calendar.strip().upper()
        for symbol, calendar in symbol_calendars.items()
    }
    symbols = pc.utf8_upper(pc.utf8_trim_whitespace(table.column("symbol"))).to_numpy(
        zero_copy_only=False
    )
    seen, first = np.unique(symbols, return_index=True)
    stray = [str(value) for value in seen[np.argsort(first)] if value not in calendars_by_symbol]
    if stray:
        raise DataQualityError(
            f"table contains unexpected symbol {stray[0]}", code="data.symbol_mismatch"
        )
    available = table.column("availability_timestamp")
    columns: dict[str, np.ndarray] = {
        "session_date": table.column("session_date").to_numpy(zero_copy_only=False),
        **{
            name: table.column(name).to_numpy(zero_copy_only=False).astype(np.float64)
            for name in ("open_raw", "high_raw", "low_raw", "close_raw")
        },
        "cash_dividend": table.column("cash_dividend").to_numpy(zero_copy_only=False),
        "split_ratio": table.column("split_ratio").to_numpy(zero_copy_only=False),
        "volume_negative": pc.fill_null(pc.less(table.column("volume_raw"), 0), False).to_numpy(
            zero_copy_only=False
        ),
        "available_after_as_of": pc.greater(
            available, pa.scalar(as_of_timestamp, type=available.type)
        ).to_numpy(zero_copy_only=False),
    }
    anniversary = _anniversary(as_of_timestamp.date())
    sessions = canonical_schedule.filter(
        pc.greater_equal(canonical_schedule.column("session_date"), anniversary)
    )
    session_calendars = sessions.column("calendar_id").to_numpy(zero_copy_only=False)
    session_dates = sessions.column("session_date").to_numpy(zero_copy_only=False)
    expected_by_calendar: dict[str, np.ndarray] = {}
    reports: list[SymbolQualityReport] = []
    for symbol in sorted(calendars_by_symbol):
        calendar_id = calendars_by_symbol[symbol]
        expected = expected_by_calendar.get(calendar_id)
        if expected is None:
            expected = session_dates[session_calendars == calendar_id]
            expected_by_calendar[calendar_id] = expected
        positions = np.flatnonzero(symbols == symbol)
        reports.append(
            _symbol_report(
                symbol=symbol,
                calendar_id=calendar_id,
                rows=(
                    columns
                    if positions.size == table.num_rows
                    else {name: values[positions] for name, values in columns.items()}
                ),
                expected=expected,
            )
        )
    caveats = tuple(
        f"{item.symbol}:extreme_move_rows={item.extreme_move_rows}"
        for item in reports
        if item.extreme_move_rows
    )
    return DataQualityReport(
        report_id=uuid4(),
        created_at=created_at,
        as_of_timestamp=as_of_timestamp,
        symbol_reports=tuple(reports),
        all_eligible=all(item.eligible for item in reports),
        caveats=caveats,
    )
