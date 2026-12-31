"""Provider payload validation before any local database write."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any, Final

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc

from alphalattice.foundation.market_data_ops.sources.contracts import (
    CorporateActionEvent,
    RawDailyBar,
)
from alphalattice.foundation.market_data_ops.sources.manifest import UniverseManifest
from alphalattice.foundation.market_data_ops.sources.price_integrity import (
    SplitAdjustedPriceIntegrityError,
    split_adjusted_history_holds,
    validate_split_adjusted_history,
)

_PRICES: Final = ("open", "high", "low", "close")
_BAR: Final = (*_PRICES, "volume")
_ACTION_FIELDS: Final = (
    ("split_ratio", "SPLIT"),
    ("cash_dividend", "CASH_DIVIDEND"),
    ("capital_gain", "CAPITAL_GAIN"),
    ("spin_off", "SPIN_OFF"),
)
RAW_BAR_SCHEMA: Final = pa.schema(
    [
        ("listing_id", pa.string()),
        ("provider", pa.string()),
        ("session_date", pa.date32()),
        ("open", pa.float64()),
        ("high", pa.float64()),
        ("low", pa.float64()),
        ("close", pa.float64()),
        ("volume", pa.int64()),
    ]
)
"""A sanitized payload's bars as columns, ordered by listing and session."""


class CorruptedPayload(ValueError):
    """A provider payload that cannot become trusted market observations."""

    def __init__(self, code: str, detail: str) -> None:
        """Create an error with a stable failure code and detail.

        Args:
            code: Machine-readable payload failure code.
            detail: Human-readable explanation of the rejected payload.

        """
        super().__init__(f"{code}: {detail}")
        self.code = code


@dataclass(frozen=True)
class SanitizedBatch:
    """Validated raw bars and corporate actions from one provider batch."""

    provider: str
    bars: tuple[RawDailyBar, ...]
    actions: tuple[CorporateActionEvent, ...]


def _number(value: Any, field: str) -> float:
    if isinstance(value, bool):
        raise CorruptedPayload("CORRUPTED_PAYLOAD", f"{field} is boolean")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise CorruptedPayload("CORRUPTED_PAYLOAD", f"{field} is not numeric") from exc
    if not math.isfinite(number):
        raise CorruptedPayload("CORRUPTED_PAYLOAD", f"{field} is not finite")
    return number


def _session(value: Any) -> date:
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        return date.fromisoformat(value)
    raise CorruptedPayload("CORRUPTED_PAYLOAD", "session_date is invalid")


def bar_values(row: Mapping[str, Any]) -> tuple[float, float, float, float, float]:
    """A row's open, high, low, close and volume, each a finite number."""
    opened, high, low, close, volume = (_number(row.get(name), name) for name in _BAR)
    return opened, high, low, close, volume


def bar_fault(values: tuple[float, float, float, float, float]) -> str | None:
    """The code of what no trading day's own five values can be; None where nothing is wrong."""
    opened, high, low, close, volume = values
    if (
        min(opened, high, low, close) <= 0
        or low > min(opened, close)
        or high < max(opened, close)
        or high < low
    ):
        return "INVALID_OHLC"
    return "INVALID_VOLUME" if volume < 0 or not volume.is_integer() else None


def sanitize_payload(
    manifest: UniverseManifest,
    provider: str,
    payload: Mapping[str, Sequence[Mapping[str, Any]]],
    expected_symbols: Sequence[str],
) -> SanitizedBatch:
    """Convert a provider-shaped payload to typed raw observations.

    An HTTP success with an empty, partial, duplicated, non-finite, or
    internally inconsistent payload is still a hard failure.
    """
    normalized_expected = tuple(sorted({symbol.strip().upper() for symbol in expected_symbols}))
    if not normalized_expected:
        raise ValueError("expected_symbols must not be empty")
    actual = {symbol.strip().upper() for symbol in payload}
    missing = sorted(set(normalized_expected) - actual)
    unexpected = sorted(actual - set(normalized_expected))
    if missing or unexpected:
        raise CorruptedPayload("SYMBOL_MISMATCH", f"missing={missing}, unexpected={unexpected}")
    bars: list[RawDailyBar] = []
    actions: list[CorporateActionEvent] = []
    for symbol in normalized_expected:
        listing = manifest.listing_for_symbol(symbol)
        if listing is None:
            raise ValueError(f"{symbol} is not in the frozen manifest")
        rows = payload[symbol]
        if not rows:
            raise CorruptedPayload("CORRUPTED_PAYLOAD", f"{symbol} returned no rows")
        try:
            validate_split_adjusted_history(rows, symbol=symbol)
        except SplitAdjustedPriceIntegrityError as exc:
            raise CorruptedPayload(exc.code, str(exc)) from exc
        seen_sessions: set[date] = set()
        for row in rows:
            session = _session(row.get("session_date"))
            if session in seen_sessions:
                raise CorruptedPayload("DUPLICATE_SESSION", f"{symbol} {session.isoformat()}")
            seen_sessions.add(session)
            values = bar_values(row)
            if (fault := bar_fault(values)) is not None:
                raise CorruptedPayload(fault, f"{symbol} {session.isoformat()}")
            open_value, high, low, close, volume_value = values
            bars.append(
                RawDailyBar(
                    listing_id=listing.listing_id,
                    provider=provider,
                    session_date=session,
                    open=open_value,
                    high=high,
                    low=low,
                    close=close,
                    volume=int(volume_value),
                )
            )
            # Provider payloads use ``split_ratio`` as their wire vocabulary;
            # the canonical record explicitly names its new/old share meaning.
            split = row.get("split_ratio")
            # yfinance represents an ordinary no-split session as 0.0.
            if split not in (None, 0, 0.0, 1, 1.0):
                ratio = _number(split, "split_ratio")
                if ratio <= 0:
                    raise CorruptedPayload("INVALID_ACTION", f"{symbol} split_ratio")
                actions.append(
                    CorporateActionEvent(
                        listing.listing_id,
                        provider,
                        session,
                        "SPLIT",
                        new_shares_per_old_share=ratio,
                    )
                )
            dividend = row.get("cash_dividend")
            if dividend not in (None, 0, 0.0):
                amount = _number(dividend, "cash_dividend")
                if amount < 0:
                    raise CorruptedPayload("INVALID_ACTION", f"{symbol} cash_dividend")
                actions.append(
                    CorporateActionEvent(
                        listing.listing_id, provider, session, "CASH_DIVIDEND", cash_amount=amount
                    )
                )
            # These observations are retained as evidence, but the projection
            # refuses to infer their share-unit semantics.  They therefore
            # fail closed at feature admission rather than disappearing.
            for field, action_kind in (
                ("capital_gain", "CAPITAL_GAIN"),
                ("spin_off", "SPIN_OFF"),
            ):
                value = row.get(field)
                if value not in (None, 0, 0.0):
                    amount = _number(value, field)
                    if amount < 0:
                        raise CorruptedPayload("INVALID_ACTION", f"{symbol} {field}")
                    actions.append(
                        CorporateActionEvent(
                            listing.listing_id,
                            provider,
                            session,
                            action_kind,
                            cash_amount=amount,
                        )
                    )
    return SanitizedBatch(
        provider=provider,
        bars=tuple(sorted(bars, key=lambda item: (item.listing_id, item.session_date))),
        actions=tuple(
            sorted(
                actions, key=lambda item: (item.listing_id, item.effective_date, item.action_kind)
            )
        ),
    )


@dataclass(frozen=True)
class SanitizedColumns:
    """`sanitize_payload`'s batch with its bars as columns (`RAW_BAR_SCHEMA`)."""

    provider: str
    bars: pa.Table
    actions: tuple[CorporateActionEvent, ...]


def raw_bar_columns(bars: Sequence[RawDailyBar]) -> pa.Table:
    """Offer validated bar objects through the same typed schema as certified columns."""
    return pa.Table.from_arrays(
        [
            pa.array((getattr(bar, field.name) for bar in bars), type=field.type)
            for field in RAW_BAR_SCHEMA
        ],
        schema=RAW_BAR_SCHEMA,
    )


def sanitize_columns(
    manifest: UniverseManifest,
    provider: str,
    payload: Mapping[str, Sequence[Mapping[str, Any]]],
    expected_symbols: Sequence[str],
) -> SanitizedColumns:
    """`sanitize_payload` with its bars as columns: the same bars, actions and refusals.

    A payload whose columns are certified clean (`_certified`) is made into columns
    without a row object; any other is sanitized row by row, which refuses it by its own
    code or returns its bars.
    """
    certified = _certified(manifest, provider, payload, expected_symbols)
    if certified is not None:
        return certified
    batch = sanitize_payload(manifest, provider, payload, expected_symbols)
    return SanitizedColumns(batch.provider, raw_bar_columns(batch.bars), batch.actions)


def _certified(
    manifest: UniverseManifest,
    provider: str,
    payload: Mapping[str, Sequence[Mapping[str, Any]]],
    expected_symbols: Sequence[str],
) -> SanitizedColumns | None:
    """The payload as columns when every check `sanitize_payload` makes provably passes:
    typed numbers with no nulls, ISO session dates, distinct sessions, valid prices,
    volumes and actions, and a split-adjusted open history. None when any is unproved."""
    expected = tuple(sorted({symbol.strip().upper() for symbol in expected_symbols}))
    if not expected or {symbol.strip().upper() for symbol in payload} != set(expected):
        return None
    tables: list[pa.Table] = []
    actions: list[CorporateActionEvent] = []
    for symbol in expected:
        listing = manifest.listing_for_symbol(symbol)
        if listing is None or symbol not in payload or not payload[symbol]:
            return None
        columns = _typed_columns(payload[symbol])
        if columns is None:
            return None
        sessions, prices, volume, events = columns
        order = np.argsort(sessions, kind="stable")
        sessions, volume = sessions[order], volume[order]
        with np.errstate(invalid="ignore"):  # a value int64 cannot hold fails the check
            counted = volume.astype(np.int64)
        prices = {name: values[order] for name, values in prices.items()}
        events = {name: values[order] for name, values in events.items()}
        opens, high, low, close = (prices[name] for name in _PRICES)
        if (
            len(np.unique(sessions)) != len(sessions)
            or (np.minimum(np.minimum(opens, high), np.minimum(low, close)) <= 0).any()
            or (low > np.minimum(opens, close)).any()
            or (high < np.maximum(opens, close)).any()
            or (high < low).any()
            or (volume < 0).any()
            or (counted.astype(np.float64) != volume).any()
        ):
            return None
        for name, values in events.items():
            named = ~np.isnan(values) & (values != 0.0)
            if name == "split_ratio":
                named &= values != 1.0
            if (named & ((values <= 0.0) if name == "split_ratio" else (values < 0.0))).any():
                return None
        cash = np.zeros(len(sessions), bool)
        for name in ("cash_dividend", "capital_gain"):
            if name in events:
                cash |= ~np.isnan(events[name]) & (events[name] != 0.0)
        if not split_adjusted_history_holds(
            opens, events.get("split_ratio", np.full(len(sessions), np.nan)), cash
        ):
            return None
        days = sessions.astype("datetime64[D]")
        tables.append(
            pa.table(
                {
                    "listing_id": pa.array([listing.listing_id] * len(days), pa.string()),
                    "provider": pa.array([provider] * len(days), pa.string()),
                    "session_date": pa.array(days, pa.date32()),
                    **{name: pa.array(prices[name], pa.float64()) for name in _PRICES},
                    "volume": pa.array(counted, pa.int64()),
                },
                schema=RAW_BAR_SCHEMA,
            )
        )
        for name, kind in _ACTION_FIELDS:
            if name not in events:
                continue
            values = events[name]
            named = ~np.isnan(values) & (values != 0.0)
            if name == "split_ratio":
                named &= values != 1.0
            for at in np.flatnonzero(named):
                session = days[at].astype(object)
                amount = float(values[at])
                actions.append(
                    CorporateActionEvent(
                        listing.listing_id, provider, session, kind, new_shares_per_old_share=amount
                    )
                    if kind == "SPLIT"
                    else CorporateActionEvent(
                        listing.listing_id, provider, session, kind, cash_amount=amount
                    )
                )
    return SanitizedColumns(
        provider,
        pa.concat_tables(tables).sort_by(
            [("listing_id", "ascending"), ("session_date", "ascending")]
        ),
        tuple(sorted(actions, key=lambda a: (a.listing_id, a.effective_date, a.action_kind))),
    )


def _typed_columns(
    rows: Sequence[Mapping[str, Any]],
) -> tuple[np.ndarray, dict[str, np.ndarray], np.ndarray, dict[str, np.ndarray]] | None:
    """One symbol's rows as typed columns: ISO session dates as day numbers, finite prices
    and volume with no nulls, and each present action field (NaN for none). None when a
    value is of another type or form, which the row checks judge."""
    wanted = ("session_date", *_PRICES, "volume", *(field for field, _kind in _ACTION_FIELDS))
    try:
        table = {name: pa.array([row.get(name) for row in rows]) for name in wanted}
    except (pa.ArrowException, TypeError, ValueError, OverflowError):
        return None
    names = {name for name, column in table.items() if not pa.types.is_null(column.type)}
    if not {"session_date", *_PRICES, "volume"} <= names:
        return None
    session = table["session_date"]
    if session.null_count:
        return None
    if pa.types.is_string(session.type):
        if not pc.all(pc.match_substring_regex(session, r"^\d{4}-\d{2}-\d{2}$")).as_py():
            return None
        try:
            session = pc.cast(session, pa.date32())
        except pa.ArrowInvalid:
            return None
    elif not pa.types.is_date32(session.type):
        return None
    numeric: dict[str, np.ndarray] = {}
    for name in (*_PRICES, "volume", *(field for field, _kind in _ACTION_FIELDS if field in names)):
        column = table[name]
        if not (pa.types.is_floating(column.type) or pa.types.is_integer(column.type)):
            return None
        if column.null_count and name in (*_PRICES, "volume"):
            return None
        values = pc.cast(column, pa.float64(), safe=False).to_numpy(zero_copy_only=False)
        # A NaN is a value the row checks refuse, never an absent one.
        if np.isnan(values).sum() != column.null_count or np.isinf(values).any():
            return None
        numeric[name] = values
    return (
        session.to_numpy(zero_copy_only=False).astype("datetime64[D]").astype(np.int64),
        {name: numeric[name] for name in _PRICES},
        numeric["volume"],
        {field: numeric[field] for field, _kind in _ACTION_FIELDS if field in numeric},
    )
