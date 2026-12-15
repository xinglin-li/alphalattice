"""Pure causal execution schedule and row compilation."""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import NamedTuple, Protocol, cast

import numpy as np
import pyarrow as pa
from numpy.typing import NDArray

from alphalattice.capabilities.data.enums import ExecutionSessionStatus, ExecutionVenueStatus
from alphalattice.capabilities.domain_contracts.arrow_identity import (
    canonical_row_hashes,
    canonical_utf8_row_list_wire,
)
from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.foundation.market_data_ops.returns.execution import (
    admitted_open_to_open_simple_returns,
)
from alphalattice.foundation.market_data_ops.sources.contracts import (
    CorporateActionEvent,
)
from alphalattice.kernel.execution import CANCELLED, ExecutionStopped

from .contracts import CausalExecutionSchedulePoint
from .methods import (
    ExecutionDividendWindows,
    ExecutionOutcomeMethodRecipe,
)

_SCHEMA_ID = "desktop-causal-execution-outcome"
_ELIGIBLE = {
    ExecutionSessionStatus.VERIFIED_ELIGIBLE,
    ExecutionSessionStatus.ASSUMED_ELIGIBLE_FROM_DAILY_BAR,
}


def _daily_session_axis(sessions: tuple[date, ...], *, minimum_sessions: int) -> tuple[date, ...]:
    """Admit one ordered session axis long enough for the requested method.

    The minimum used to be the literal three a two-point span needs. It is now
    supplied by the caller from its resolved recipe, because the axis length a
    schedule requires is a property of the method, not of this module.
    """
    ordered = tuple(sorted(set(sessions)))
    if minimum_sessions < 3:
        raise ValueError("causal execution session minimum is invalid")
    if ordered != sessions or len(ordered) < minimum_sessions:
        raise ValueError(
            "causal execution sessions must be sorted, unique, and cover the method span"
        )
    return ordered


def _schema() -> pa.Schema:
    timestamp = pa.timestamp("us", tz="UTC")
    return pa.schema(
        [
            pa.field("listing_id", pa.string(), nullable=False),
            pa.field("symbol", pa.string(), nullable=False),
            pa.field("sequence", pa.int32(), nullable=False),
            pa.field("formation_session", pa.date32(), nullable=False),
            pa.field("formation_close_at", timestamp, nullable=False),
            pa.field("entry_session", pa.date32(), nullable=False),
            pa.field("entry_open_at", timestamp, nullable=False),
            pa.field("holding_end_session", pa.date32(), nullable=False),
            pa.field("holding_end_open_at", timestamp, nullable=False),
            pa.field("actual_session_span", pa.int16(), nullable=False),
            pa.field("entry_status", pa.string(), nullable=False),
            pa.field("holding_end_status", pa.string(), nullable=False),
            pa.field("entry_open_split_adjusted", pa.float64(), nullable=True),
            pa.field("holding_end_open_split_adjusted", pa.float64(), nullable=True),
            pa.field("period_dividend_split_adjusted", pa.float64(), nullable=True),
            pa.field("simple_return", pa.float64(), nullable=True),
            pa.field("entry_source_row_hash", pa.string(), nullable=False),
            pa.field("holding_end_source_row_hash", pa.string(), nullable=False),
            pa.field("row_hash", pa.string(), nullable=False),
        ]
    )


class ExecutionOpen(NamedTuple):
    """The two market fields used by the causal open and return rules."""

    open: float
    volume: int | None


class _OpenObservation(Protocol):
    @property
    def open(self) -> float: ...
    @property
    def volume(self) -> int | None: ...


@dataclass(frozen=True, slots=True)
class ExecutionOpenColumns:
    """Aligned listing columns. Presence distinguishes a missing bar from an invalid bar."""

    open: NDArray[np.float64]
    volume: NDArray[np.int64] | NDArray[np.float64]
    present: NDArray[np.bool_]

    @classmethod
    def from_rows(
        cls,
        opens: NDArray[np.float64],
        volumes: NDArray[np.int64] | NDArray[np.float64],
        rows: NDArray[np.intp],
    ) -> ExecutionOpenColumns:
        """Gather admitted source rows. A negative position denotes an absent bar."""
        present = rows >= 0
        open_values = np.full(rows.shape, np.nan, dtype=np.float64)
        volume = np.zeros(rows.shape, dtype=volumes.dtype)
        matched = rows[present]
        open_values[present] = opens[matched]
        volume[present] = volumes[matched]
        return cls(open_values, volume, present)

    @classmethod
    def from_observations(cls, bars: Sequence[_OpenObservation | None]) -> ExecutionOpenColumns:
        """Project existing bar records into the shared open columns."""
        return cls(
            np.array([float(bar.open) if bar is not None else np.nan for bar in bars]),
            np.array(
                [
                    int(bar is not None and bar.volume is not None and int(bar.volume) > 0)
                    for bar in bars
                ],
                dtype=np.int64,
            ),
            np.array([bar is not None for bar in bars], dtype=np.bool_),
        )


@dataclass(frozen=True, slots=True)
class ExecutionValueColumns:
    """Statuses in point order and NaN at each point without an admitted return."""

    entry_status: NDArray[np.object_]
    holding_status: NDArray[np.object_]
    simple_return: NDArray[np.float64]


def _point_open(bar: _OpenObservation | None) -> ExecutionOpenColumns:
    return ExecutionOpenColumns.from_observations((bar,))


def _point_venue(venue: ExecutionVenueStatus | None) -> NDArray[np.object_] | None:
    return np.array([venue], dtype=object) if isinstance(venue, ExecutionVenueStatus) else None


def _session_statuses(
    bars: ExecutionOpenColumns, venues: NDArray[np.object_] | None
) -> tuple[NDArray[np.object_], NDArray[np.bool_]]:
    eligible = bars.present & np.isfinite(bars.open) & (bars.open > 0.0) & (bars.volume > 0)
    status = np.empty(bars.open.shape, dtype=object)
    status.fill(ExecutionSessionStatus.ELIGIBILITY_UNKNOWN)
    status[~bars.present] = ExecutionSessionStatus.NO_OFFICIAL_OPEN
    status[eligible] = ExecutionSessionStatus.ASSUMED_ELIGIBLE_FROM_DAILY_BAR
    if venues is not None:
        status[eligible & (venues == ExecutionVenueStatus.VERIFIED_ELIGIBLE)] = (
            ExecutionSessionStatus.VERIFIED_ELIGIBLE
        )
        restricted = venues == ExecutionVenueStatus.HALTED_OR_MARKET_RESTRICTED
        status[restricted] = ExecutionSessionStatus.HALTED_OR_MARKET_RESTRICTED
        eligible &= ~restricted
    return status, eligible


def execution_session_statuses(
    bars: ExecutionOpenColumns, *, venue_status: NDArray[np.object_] | None = None
) -> NDArray[np.object_]:
    """Classify each aligned observation in bar order."""
    return _session_statuses(bars, venue_status)[0]


def execution_values_for_columns(
    entry: ExecutionOpenColumns,
    holding: ExecutionOpenColumns,
    dividends: NDArray[np.float64],
    *,
    entry_venue_status: NDArray[np.object_] | None = None,
    holding_venue_status: NDArray[np.object_] | None = None,
) -> ExecutionValueColumns:
    """Evaluate aligned points through the shared session and return admission."""
    entry_status, entry_eligible = _session_statuses(entry, entry_venue_status)
    holding_status, holding_eligible = _session_statuses(holding, holding_venue_status)
    eligible = entry_eligible & holding_eligible
    invalid = np.flatnonzero(~np.isfinite(dividends) | (dividends < 0.0))
    if invalid.size:
        # Earlier eligible points can still refuse their gross before this invalid dividend.
        eligible[invalid[0] :] = False
    returns = np.full(dividends.shape, np.nan, dtype=np.float64)
    returns[eligible] = admitted_open_to_open_simple_returns(
        entry.open[eligible], holding.open[eligible], dividends[eligible]
    )
    if invalid.size:
        raise ValueError("causal execution dividend is invalid")
    return ExecutionValueColumns(entry_status, holding_status, returns)


def _open_volume_arrays(
    volume: pa.ChunkedArray,
) -> tuple[NDArray[np.int64] | NDArray[np.float64], NDArray[np.bool_] | None]:
    """Keep original volume values and carry null presence separately."""
    present = None
    if volume.null_count:
        present = volume.is_valid().to_numpy(zero_copy_only=False)
        volume = volume.fill_null(0)
    return volume.to_numpy(), present


class ExecutionOpens:
    """One listing's Arrow columns, matched to requested sessions by position."""

    def __init__(self, bars: pa.Table) -> None:
        self._sessions: NDArray[np.datetime64] = bars.column("session_date").to_numpy()
        self._ordered_rows: NDArray[np.intp] | None = None
        if not np.all(self._sessions[:-1] < self._sessions[1:]):
            order = np.argsort(self._sessions, kind="stable")
            ordered = self._sessions[order]
            # A legacy table with duplicate dates used the last row for that date.
            last = np.r_[ordered[:-1] != ordered[1:], True]
            self._ordered_rows = order[last]
            self._sessions = ordered[last]
        self.opens: NDArray[np.float64] = bars.column("open").to_numpy()
        self._volumes, self._volume_present = _open_volume_arrays(bars.column("volume"))

    def row_offsets(self, sessions: NDArray[np.datetime64]) -> NDArray[np.intp]:
        """Return the source row for each requested date, or -1 when absent."""
        positions = cast(NDArray[np.intp], np.searchsorted(self._sessions, sessions))
        within = np.flatnonzero(positions < self._sessions.size)
        found = within[self._sessions[positions[within]] == sessions[within]]
        rows = np.full(sessions.shape, -1, dtype=np.intp)
        matched = positions[found]
        rows[found] = matched if self._ordered_rows is None else self._ordered_rows[matched]
        return rows

    def columns(self, rows: NDArray[np.intp]) -> ExecutionOpenColumns:
        """Gather opens and volume eligibility without replacing absent observations."""
        return ExecutionOpenColumns.from_rows(self.opens, self._volumes, rows)

    def volume_at(self, row: int) -> int | None:
        """Recover a wire scalar from the exact value and its separate null mask."""
        if row < 0 or (self._volume_present is not None and not self._volume_present[row]):
            return None
        return cast(int, self._volumes[row].item())

    def evidence_volumes(self, rows: NDArray[np.intp], gathered: ExecutionOpenColumns) -> pa.Array:
        """Keep the gathered volume's original type and the source's nulls."""
        return pa.array(gathered.volume, mask=self.volume_missing(rows, gathered.present))

    def volume_missing(
        self, rows: NDArray[np.intp], present: NDArray[np.bool_]
    ) -> NDArray[np.bool_]:
        """Name missing volumes on an already gathered point axis."""
        missing = ~present
        if self._volume_present is not None:
            missing[present] = ~self._volume_present[rows[present]]
        return missing

    def observation_at(self, row: int) -> ExecutionOpen | None:
        """Read the original open and volume for an evidence row."""
        if row < 0:
            return None
        return ExecutionOpen(float(self.opens[row]), self.volume_at(row))

    def get(self, session: date) -> ExecutionOpen | None:
        """Project only the two fields of the observation the schedule requests."""
        wanted = np.datetime64(session, "D")
        position = int(np.searchsorted(self._sessions, wanted))
        if position == self._sessions.size or self._sessions[position] != wanted:
            return None
        row = position if self._ordered_rows is None else int(self._ordered_rows[position])
        return self.observation_at(row)


def execution_session_status(
    bar: _OpenObservation | None,
    *,
    venue_status: ExecutionVenueStatus | None = None,
) -> ExecutionSessionStatus:
    """Classify execution eligibility from an official bar and venue status.

    Args:
        bar: Daily observation, if one exists for the session.
        venue_status: Explicit venue eligibility or restriction, if known.

    Returns:
        The verified, assumed, missing, halted, or unknown session status.

    """
    status = execution_session_statuses(_point_open(bar), venue_status=_point_venue(venue_status))
    return ExecutionSessionStatus(status[0])


def _action_dividends(
    actions: tuple[CorporateActionEvent, ...], *, through: date
) -> dict[date, float]:
    """Validate actions and return provider split-adjusted cash amounts.

    The yfinance daily contract already expresses OHLCV and action amounts on
    the current share basis. Reapplying later split multipliers here would
    double-adjust the execution path and recreate split-sized returns.
    """
    dividends: dict[date, float] = {}
    for event in actions:
        if event.effective_date > through:
            continue
        if event.action_kind == "CASH_DIVIDEND":
            value = event.cash_amount
            if value is None or not math.isfinite(value) or value < 0.0:
                raise ValueError("causal execution dividend is invalid")
            dividends[event.effective_date] = dividends.get(event.effective_date, 0.0) + value
        elif event.action_kind == "SPLIT":
            value = event.new_shares_per_old_share
            if value is None or not math.isfinite(value) or value <= 0.0:
                raise ValueError("causal execution split is invalid")
        elif event.action_kind in {"CAPITAL_GAIN", "SPIN_OFF"}:
            raise ValueError("causal execution encountered an unsupported corporate action")
    return dividends


type _ExecutionPointValues = tuple[
    ExecutionSessionStatus, ExecutionSessionStatus, float | None, float | None, float | None
]


def _execution_values(
    *,
    entry_bar: _OpenObservation | None,
    holding_bar: _OpenObservation | None,
    period_dividend_split_adjusted: float,
    entry_venue_status: ExecutionVenueStatus | None = None,
    holding_venue_status: ExecutionVenueStatus | None = None,
) -> _ExecutionPointValues:
    """Resolve statuses, opens and return once for values and complete evidence rows."""
    entry = _point_open(entry_bar)
    holding = _point_open(holding_bar)
    values = execution_values_for_columns(
        entry,
        holding,
        np.array([period_dividend_split_adjusted], dtype=np.float64),
        entry_venue_status=_point_venue(entry_venue_status),
        holding_venue_status=_point_venue(holding_venue_status),
    )
    return _point_values(values, 0, entry, holding)


def _point_values(
    values: ExecutionValueColumns,
    row: int,
    entry: ExecutionOpenColumns,
    holding: ExecutionOpenColumns,
) -> _ExecutionPointValues:
    simple_return = float(values.simple_return[row])
    return (
        ExecutionSessionStatus(values.entry_status[row]),
        ExecutionSessionStatus(values.holding_status[row]),
        float(entry.open[row]) if entry.present[row] else None,
        float(holding.open[row]) if holding.present[row] else None,
        None if math.isnan(simple_return) else simple_return,
    )


def causal_execution_simple_return(
    *,
    entry_bar: _OpenObservation | None,
    holding_bar: _OpenObservation | None,
    period_dividend_split_adjusted: float,
    entry_venue_status: ExecutionVenueStatus | None = None,
    holding_venue_status: ExecutionVenueStatus | None = None,
) -> float | None:
    """Read the same admitted return without constructing unused evidence hashes.

    Args:
        entry_bar: Official entry observation, or an absent observation.
        holding_bar: Official exit observation, or an absent observation.
        period_dividend_split_adjusted: Admitted cash amount on the provider share basis.
        entry_venue_status: Optional explicit entry eligibility or restriction.
        holding_venue_status: Optional explicit exit eligibility or restriction.

    Returns:
        The complete evidence row's exact simple return, including absent eligibility.

    Raises:
        ValueError: The same dividend or return admission as the complete evidence row fails.
    """
    return _execution_values(
        entry_bar=entry_bar,
        holding_bar=holding_bar,
        period_dividend_split_adjusted=period_dividend_split_adjusted,
        entry_venue_status=entry_venue_status,
        holding_venue_status=holding_venue_status,
    )[-1]


def derive_causal_execution_row(
    *,
    listing_id: str,
    symbol: str,
    point: CausalExecutionSchedulePoint,
    entry_bar: _OpenObservation | None,
    holding_bar: _OpenObservation | None,
    period_dividend_split_adjusted: float,
    entry_venue_status: ExecutionVenueStatus | None = None,
    holding_venue_status: ExecutionVenueStatus | None = None,
) -> dict[str, object]:
    """Apply the tracked execution-status and open-return semantics to one triple."""
    values = _execution_values(
        entry_bar=entry_bar,
        holding_bar=holding_bar,
        period_dividend_split_adjusted=period_dividend_split_adjusted,
        entry_venue_status=entry_venue_status,
        holding_venue_status=holding_venue_status,
    )
    return _execution_evidence_row(
        listing_id=listing_id,
        symbol=symbol,
        point=point,
        entry_volume=entry_bar.volume if entry_bar is not None else None,
        holding_volume=holding_bar.volume if holding_bar is not None else None,
        period_dividend_split_adjusted=period_dividend_split_adjusted,
        execution_values=values,
    )


def _execution_evidence_row(
    *,
    listing_id: str,
    symbol: str,
    point: CausalExecutionSchedulePoint,
    entry_volume: int | None,
    holding_volume: int | None,
    period_dividend_split_adjusted: float,
    execution_values: _ExecutionPointValues,
) -> dict[str, object]:
    entry_status, holding_status, entry_open, holding_open, simple_return = execution_values
    adjusted_dividend = period_dividend_split_adjusted
    # The identities below are canonical JSON of these payloads. A session or
    # instant is encoded by ``canonical_hash`` as ``str(value)`` (its
    # ``default``); handing it the same string up front produces the same
    # bytes without the encoder leaving C for every temporal member, which is
    # most of what a million-row publication used to spend its clock on.
    entry_session = str(point.entry_session)
    holding_end_session = str(point.holding_end_session)
    entry_source = {
        "listing_id": listing_id,
        "session_date": entry_session,
        "open_split_adjusted": entry_open,
        "volume_raw": entry_volume,
        "status": entry_status,
    }
    holding_source = {
        "listing_id": listing_id,
        "session_date": holding_end_session,
        "open_split_adjusted": holding_open,
        "volume_raw": holding_volume,
        "dividend_split_adjusted": adjusted_dividend,
        "status": holding_status,
    }
    identity: dict[str, object] = {
        "listing_id": listing_id,
        "symbol": symbol,
        "sequence": point.sequence,
        "formation_session": str(point.formation_session),
        "formation_close_at": str(point.formation_close_at),
        "entry_session": entry_session,
        "entry_open_at": str(point.entry_open_at),
        "holding_end_session": holding_end_session,
        "holding_end_open_at": str(point.holding_end_open_at),
        "actual_session_span": point.actual_session_span,
        "entry_status": entry_status.value,
        "holding_end_status": holding_status.value,
        "entry_open_split_adjusted": entry_open,
        "holding_end_open_split_adjusted": holding_open,
        "period_dividend_split_adjusted": adjusted_dividend,
        "simple_return": simple_return,
        "entry_source_row_hash": canonical_hash(entry_source),
        "holding_end_source_row_hash": canonical_hash(holding_source),
    }
    values: dict[str, object] = {
        **identity,
        "formation_session": point.formation_session,
        "formation_close_at": point.formation_close_at,
        "entry_session": point.entry_session,
        "entry_open_at": point.entry_open_at,
        "holding_end_session": point.holding_end_session,
        "holding_end_open_at": point.holding_end_open_at,
    }
    values["row_hash"] = canonical_hash(identity)
    return values


def derive_observed_execution_rows(
    subjects: Iterable[tuple[str, str, CausalExecutionSchedulePoint]],
    entry_bars: Sequence[_OpenObservation | None],
    holding_bars: Sequence[_OpenObservation | None],
    dividends: NDArray[np.float64],
) -> Iterator[dict[str, object]]:
    """Evaluate already captured observations and seal their rows in caller order."""
    entry = ExecutionOpenColumns.from_observations(entry_bars)
    holding = ExecutionOpenColumns.from_observations(holding_bars)
    values = execution_values_for_columns(entry, holding, dividends)
    for row, (subject, entry_bar, holding_bar, amount) in enumerate(
        zip(subjects, entry_bars, holding_bars, dividends, strict=True)
    ):
        listing, symbol, point = subject
        yield _execution_evidence_row(
            listing_id=listing,
            symbol=symbol,
            point=point,
            entry_volume=entry_bar.volume if entry_bar is not None else None,
            holding_volume=holding_bar.volume if holding_bar is not None else None,
            period_dividend_split_adjusted=float(amount),
            execution_values=_point_values(values, row, entry, holding),
        )


def derive_listing_execution_rows(
    *,
    listing_id: str,
    symbol: str,
    points: Sequence[CausalExecutionSchedulePoint],
    windows: ExecutionDividendWindows,
    bars: ExecutionOpens,
    dividends: Mapping[date, float],
) -> Iterator[dict[str, object]]:
    """Evaluate a listing in columns, then seal its existing ordered evidence rows."""
    amounts = windows.read(dividends)
    stop = amounts.values.size
    entry_rows = bars.row_offsets(windows.entry_days[:stop])
    holding_rows = bars.row_offsets(windows.holding_days[:stop])
    entry, holding = bars.columns(entry_rows), bars.columns(holding_rows)
    values = execution_values_for_columns(entry, holding, amounts.values)
    amounts.require_complete()
    for row, point in enumerate(points):
        yield _execution_evidence_row(
            listing_id=listing_id,
            symbol=symbol,
            point=point,
            entry_volume=bars.volume_at(int(entry_rows[row])),
            holding_volume=bars.volume_at(int(holding_rows[row])),
            period_dividend_split_adjusted=float(amounts.values[row]),
            execution_values=_point_values(values, row, entry, holding),
        )


class ListingExecutionSchedule:
    """The shared Arrow columns and canonical clock spellings of a fixed schedule."""

    def __init__(self, points: Sequence[CausalExecutionSchedulePoint]) -> None:
        self._schema = _schema()
        self._length = len(points)
        fields = list(self._schema)[2:10]
        self._points = {
            field.name: pa.array([getattr(point, field.name) for point in points], type=field.type)
            for field in fields
        }
        # The scalar preimage uses str before timestamps are normalized to UTC in Arrow.
        self._seal_points = {
            field.name: pa.array([str(getattr(point, field.name)) for point in points], pa.string())
            for field in fields
            if pa.types.is_date(field.type) or pa.types.is_timestamp(field.type)
        }

    @property
    def formation_strings(self) -> pa.Array:
        """The exact formation strings carried in the source bindings."""
        return self._seal_points["formation_session"]

    def derive(
        self,
        *,
        listing_id: str,
        symbol: str,
        windows: ExecutionDividendWindows,
        bars: ExecutionOpens,
        dividends: Mapping[date, float],
    ) -> pa.Table:
        """Evaluate and seal one listing, with the scalar row's exact preimages."""
        amounts = windows.read(dividends)
        stop = amounts.values.size
        entry_rows = bars.row_offsets(windows.entry_days[:stop])
        holding_rows = bars.row_offsets(windows.holding_days[:stop])
        entry, holding = bars.columns(entry_rows), bars.columns(holding_rows)
        values = execution_values_for_columns(entry, holding, amounts.values)
        amounts.require_complete()
        return self._seal_columns(
            pa.repeat(pa.scalar(listing_id, type=pa.string()), self._length),
            pa.repeat(pa.scalar(symbol, type=pa.string()), self._length),
            entry,
            holding,
            amounts.values,
            values,
            volumes=(
                bars.evidence_volumes(entry_rows, entry),
                bars.evidence_volumes(holding_rows, holding),
            ),
        )

    def _seal_columns(
        self,
        listing: pa.Array,
        symbol: pa.Array,
        entry: ExecutionOpenColumns,
        holding: ExecutionOpenColumns,
        dividends: NDArray[np.float64],
        values: ExecutionValueColumns,
        *,
        volumes: tuple[pa.Array, pa.Array],
    ) -> pa.Table:
        points, seal_points = self._points, self._seal_points
        if self._length == 1 and len(listing) != 1:
            points = {name: pa.repeat(column[0], len(listing)) for name, column in points.items()}
            seal_points = {
                name: pa.repeat(column[0], len(listing)) for name, column in seal_points.items()
            }
        entry_status = pa.array(values.entry_status, type=pa.string())
        holding_status = pa.array(values.holding_status, type=pa.string())
        entry_open = pa.array(entry.open, mask=~entry.present)
        holding_open = pa.array(holding.open, mask=~holding.present)
        cash = pa.array(dividends)
        entry_source = pa.table(
            {
                "listing_id": listing,
                "session_date": seal_points["entry_session"],
                "open_split_adjusted": entry_open,
                "volume_raw": volumes[0],
                "status": entry_status,
            }
        )
        holding_source = pa.table(
            {
                "listing_id": listing,
                "session_date": seal_points["holding_end_session"],
                "open_split_adjusted": holding_open,
                "volume_raw": volumes[1],
                "dividend_split_adjusted": cash,
                "status": holding_status,
            }
        )
        columns = {
            "listing_id": listing,
            "symbol": symbol,
            **points,
            "entry_status": entry_status,
            "holding_end_status": holding_status,
            "entry_open_split_adjusted": entry_open,
            "holding_end_open_split_adjusted": holding_open,
            "period_dividend_split_adjusted": cash,
            "simple_return": pa.array(values.simple_return, mask=np.isnan(values.simple_return)),
            "entry_source_row_hash": pa.array(canonical_row_hashes(entry_source), pa.string()),
            "holding_end_source_row_hash": pa.array(
                canonical_row_hashes(holding_source), pa.string()
            ),
        }
        columns["row_hash"] = pa.array(
            canonical_row_hashes(pa.table({**columns, **seal_points})), pa.string()
        )
        return pa.Table.from_pydict(columns, schema=self._schema)


def derive_execution_cross_section(
    schedule: ListingExecutionSchedule,
    windows: ExecutionDividendWindows,
    sources: Iterable[tuple[str, str, pa.Table, Mapping[date, float]]],
    *,
    listing_count: int,
) -> pa.Table:
    """Use one admitted holdout schedule across listings, then seal the aligned columns."""
    if schedule._length != 1:
        raise ValueError("policy holdout extension requires one schedule point")
    dates = np.concatenate((windows.entry_days, windows.holding_days))
    ids, symbols = [], []
    shape = (dates.size, listing_count)
    opens: NDArray[np.float64] = np.empty(shape, dtype=np.float64)
    volumes: NDArray[np.int64] = np.empty(shape, dtype=np.int64)
    present: NDArray[np.bool_] = np.empty(shape, dtype=np.bool_)
    volume_missing: NDArray[np.bool_] = np.empty(shape, dtype=np.bool_)
    dividends: NDArray[np.float64] = np.empty(listing_count, dtype=np.float64)
    for index, (listing, symbol, table, events) in zip(range(listing_count), sources, strict=True):
        bars = ExecutionOpens(table)
        rows = bars.row_offsets(dates)
        gathered = bars.columns(rows)
        window = windows.read(events)
        window.require_complete()
        ids.append(listing)
        symbols.append(symbol)
        opens[:, index] = gathered.open
        volumes[:, index] = gathered.volume
        present[:, index] = gathered.present
        volume_missing[:, index] = bars.volume_missing(rows, gathered.present)
        dividends[index] = window.values[0]
    entry = ExecutionOpenColumns(opens[0], volumes[0], present[0])
    holding = ExecutionOpenColumns(opens[1], volumes[1], present[1])
    return schedule._seal_columns(
        pa.array(ids, type=pa.string()),
        pa.array(symbols, type=pa.string()),
        entry,
        holding,
        dividends,
        execution_values_for_columns(entry, holding, dividends),
        volumes=(
            pa.array(volumes[0], mask=volume_missing[0]),
            pa.array(volumes[1], mask=volume_missing[1]),
        ),
    )


@dataclass(frozen=True)
class ListingExecutionRows:
    """One listing's derived rows, grouped for publication, plus their source bindings.

    ``tables`` holds the rows of each ``(split, formation year)`` chunk in
    point order. ``source_row_bindings`` holds the canonical JSON bytes of the
    positional listing, formation and two source hashes per point.
    """

    listing_id: str
    tables: dict[tuple[str, int], pa.Table]
    source_row_bindings: bytes


@dataclass(frozen=True)
class ListingRowDerivation:
    """The per-listing unit of a daily publication: pure, order-preserving, pickle-safe.

    Everything a listing's rows depend on besides its own bars and actions is
    fixed for the publication -- the schedule points, the recipe, the session
    axis and the sealed formations -- so one listing is one unit of work that
    a worker process can derive from the listing's bars and actions alone.
    Derived in this process or in another, the rows, their hashes and their
    order are the same: the row function is the one every caller uses.
    """

    points: tuple[CausalExecutionSchedulePoint, ...]
    recipe: ExecutionOutcomeMethodRecipe
    ordered_sessions: tuple[date, ...]
    sealed_formations: frozenset[date]
    _windows: ExecutionDividendWindows = field(init=False, repr=False, compare=False)
    _schedule: ListingExecutionSchedule = field(init=False, repr=False, compare=False)
    _groups: dict[tuple[str, int], pa.Array] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        """Resolve the immutable schedule once for all listings."""
        object.__setattr__(
            self,
            "_windows",
            ExecutionDividendWindows(
                recipe=self.recipe, ordered_sessions=self.ordered_sessions, points=self.points
            ),
        )
        object.__setattr__(self, "_schedule", ListingExecutionSchedule(self.points))
        groups: dict[tuple[str, int], list[int]] = {}
        for position, point in enumerate(self.points):
            split = (
                "SEALED_HOLDOUT"
                if point.formation_session in self.sealed_formations
                else "DEVELOPMENT"
            )
            groups.setdefault((split, point.formation_session.year), []).append(position)
        object.__setattr__(
            self, "_groups", {key: pa.array(rows, pa.int32()) for key, rows in groups.items()}
        )

    def derive(
        self,
        *,
        listing_id: str,
        symbol: str,
        bars: pa.Table,
        actions: Sequence[CorporateActionEvent],
    ) -> ListingExecutionRows:
        """Derive one listing's ordered execution rows and source bindings.

        Args:
            listing_id: Listing whose rows are being derived.
            symbol: Display symbol retained in each row.
            bars: Raw daily observations for the listing.
            actions: Corporate actions effective during the axis.

        Returns:
            Split and year tables with their source-row bindings.

        """
        through = self.ordered_sessions[-1]
        bar_by_session = ExecutionOpens(bars)
        dividends = _action_dividends(tuple(actions), through=through)
        rows = self._schedule.derive(
            listing_id=listing_id,
            symbol=symbol,
            windows=self._windows,
            bars=bar_by_session,
            dividends=dividends,
        )
        sources = pa.table(
            {
                "listing_id": rows["listing_id"],
                "formation_session": self._schedule.formation_strings,
                "entry_source_row_hash": rows["entry_source_row_hash"],
                "holding_end_source_row_hash": rows["holding_end_source_row_hash"],
            }
        )
        return ListingExecutionRows(
            listing_id=listing_id,
            tables={key: rows.take(indices) for key, indices in self._groups.items()},
            source_row_bindings=canonical_utf8_row_list_wire(sources, ensure_ascii=True),
        )


def _derive_in_worker(
    *,
    derivation: ListingRowDerivation,
    listing_id: str,
    symbol: str,
    bars: pa.Table,
    actions: tuple[CorporateActionEvent, ...],
    cancelled: Callable[[], bool],
) -> ListingExecutionRows:
    if cancelled():
        raise ExecutionStopped(CANCELLED)
    return derivation.derive(listing_id=listing_id, symbol=symbol, bars=bars, actions=actions)


__all__ = [
    "ExecutionOpenColumns",
    "ExecutionValueColumns",
    "ListingExecutionRows",
    "ListingRowDerivation",
    "derive_causal_execution_row",
    "derive_listing_execution_rows",
    "derive_observed_execution_rows",
    "execution_session_status",
    "execution_session_statuses",
    "execution_values_for_columns",
]
