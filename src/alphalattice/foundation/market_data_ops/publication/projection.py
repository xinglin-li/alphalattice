"""Feature-ready dynamic projections; adjusted rows are never persisted."""

from __future__ import annotations

import functools
import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, fields
from datetime import date
from fractions import Fraction
from typing import Any, Final, Literal

import numpy as np
import pyarrow as pa
from pyarrow import compute as pc

from alphalattice.capabilities.domain_contracts.arrow_identity import float64_json_values
from alphalattice.capabilities.domain_contracts.bounded_memo import (
    BoundedMemo,
    stage_canonical_digest,
)
from alphalattice.foundation.market_data_ops.sources.contracts import (
    CorporateActionEvent,
    ProviderAdjustedClosePoint,
    RawDailyBar,
)
from alphalattice.kernel.identity import (
    canonical_hash,
    canonical_json,
    identity_blake3,
    provider_adjusted_close_wire_hash,
    tagged_blake3,
)

DailyPriceBasis = Literal["unadjusted", "split_adjusted"]
_RAW_BAR_FIELDS: Final = tuple(item.name for item in fields(RawDailyBar))
_MIN_RATIO_SESSIONS: Final = 2

ADJUSTED_CLOSE_DIAGNOSTIC_POLICY_HASH = canonical_hash(
    {
        "comparison": "provider-backward-action-adjustment",
        "threshold_bps": 5.0,
    }
)


class FeatureAdmissionBlocked(ValueError):
    """A known action ambiguity must not be guessed into a feature series."""

    audit_listing_id: str | None = None

    def __init__(self, code: str, detail: str) -> None:
        """Build a typed projection refusal with its failure code.

        Args:
            code: Stable feature admission failure code.
            detail: Human-readable reason for the refusal.

        """
        super().__init__(f"{code}: {detail}")
        self.code = code


@dataclass(frozen=True)
class ProjectedBar:
    """One frozen-snapshot row, projected from raw observations at read time."""

    listing_id: str
    session_date: date
    open_raw: float
    high_raw: float
    low_raw: float
    close_raw: float
    volume_raw: int
    cash_dividend: float
    new_shares_per_old_share: float
    # Compatibility vocabulary for existing formal feature consumers.
    split_ratio: float
    open_split_adjusted: float
    high_split_adjusted: float
    low_split_adjusted: float
    close_split_adjusted: float
    volume_split_adjusted: float
    close_total_return_adjusted: float
    action_set_hash: str
    anchor_session: date


@dataclass(frozen=True)
class ProviderAdjustedRatioDiagnostic:
    """Adjacent provider and internal gross-return ratio comparison."""

    previous_session: date
    session_date: date
    provider_gross_return: float
    internal_gross_return: float
    difference_bps: float


def _canonical_hash(value: object) -> str:
    """Hash the market projection's retained UTF-8 identities."""
    return stage_canonical_digest(value, ensure_ascii=False)


def _plain_number(value: object) -> str | None:
    """How canonical JSON spells a finite float or an int; None for anything else."""
    if type(value) is float:
        return repr(value) if math.isfinite(value) else None
    if type(value) is int:
        return repr(value)
    return None


@functools.lru_cache(maxsize=BoundedMemo.default_capacity())
def _plain_text(value: str) -> str | None:
    """How `_canonical_hash` spells a string it writes unescaped; None for one it escapes.

    With ``ensure_ascii=False`` the encoder escapes only a quote, a backslash and a
    control character (one below the space). Cached: a store's listing and provider
    names, a few thousand short strings, repeat on every bar.
    """
    if '"' in value or "\\" in value or any(character < " " for character in value):
        return None
    return f'"{value}"'


def configure_text_memo(*, capacity: int | None = None) -> None:
    """Set the raw-store owner's spelling memo capacity; no spelling changes on a miss."""
    global _plain_text
    bound = BoundedMemo.default_capacity() if capacity is None else max(1, capacity)
    _plain_text = functools.lru_cache(maxsize=bound)(_plain_text.__wrapped__)


def _bar_hash(bar: RawDailyBar) -> str:
    """A raw bar's payload hash: `_canonical_hash` of its eight fields.

    For the shapes a sanitized bar holds -- plain strings, a date, finite floats, an int
    -- the encoder's bytes are written directly rather than by building and encoding a
    mapping per bar (1.25M of them at first use); any other shape is encoded by
    `_canonical_hash` itself.
    """
    listing = _plain_text(bar.listing_id) if type(bar.listing_id) is str else None
    provider = _plain_text(bar.provider) if type(bar.provider) is str else None
    close = _plain_number(bar.close)
    high = _plain_number(bar.high)
    low = _plain_number(bar.low)
    open_ = _plain_number(bar.open)
    volume = _plain_number(bar.volume)
    if (
        listing is None
        or provider is None
        or type(bar.session_date) is not date
        or close is None
        or high is None
        or low is None
        or open_ is None
        or volume is None
    ):
        return _canonical_hash({name: getattr(bar, name) for name in _RAW_BAR_FIELDS})
    payload = (
        f'{{"close":{close},"high":{high},"listing_id":{listing},"low":{low},'
        f'"open":{open_},"provider":{provider},'
        f'"session_date":"{bar.session_date.isoformat()}","volume":{volume}}}'
    )
    return tagged_blake3(identity_blake3(payload.encode("utf-8")))


_JSON_ESCAPES: Final = (
    ("\\", "\\\\"),
    ('"', '\\"'),
    ("\n", "\\n"),
    ("\r", "\\r"),
    ("\t", "\\t"),
    ("\b", "\\b"),
    ("\f", "\\f"),
    *((chr(code), f"\\u{code:04x}") for code in range(ord(" ")) if chr(code) not in "\n\r\t\b\f"),
)


def _sql_text(value: str) -> str:
    """A SQL string literal of `value`, each control character by its code point."""
    return " || ".join(
        f"chr({ord(character)})" if character < " " else "'" + character.replace("'", "''") + "'"
        for character in value
    )


def _json_string_sql(expression: str) -> str:
    """A VARCHAR expression's JSON string as `json.dumps` writes it (``ensure_ascii=False``):
    quoted, with a quote, a backslash and a control character escaped."""
    escaped = expression
    for character, spelled in _JSON_ESCAPES:
        escaped = f"replace({escaped}, {_sql_text(character)}, {_sql_text(spelled)})"
    return (
        f"""'"' || CASE WHEN regexp_matches({expression}, '[\\x00-\\x1f"\\\\]')"""
        f""" THEN {escaped} ELSE {expression} END || '"'"""
    )


def _json_double_sql(expression: str) -> str:
    """A DOUBLE expression as `json.dumps` writes it: `repr`, which a cast to text spells,
    and ``NaN``, ``Infinity`` and ``-Infinity``."""
    return (
        f"CASE WHEN isnan({expression}) THEN 'NaN' WHEN {expression} = 'inf'::DOUBLE"
        f" THEN 'Infinity' WHEN {expression} = '-inf'::DOUBLE THEN '-Infinity'"
        f" ELSE CAST({expression} AS VARCHAR) END"
    )


def _json_date_sql(expression: str) -> str:
    """A typed DATE as a quoted ISO session date."""
    return f"""'"' || CAST({expression} AS VARCHAR) || '"'"""


def _market_wire_sql(fields: tuple[str, ...] | dict[str, str]) -> str:
    """The wire of an ordered list or a sorted-key object of encoded JSON SQL expressions, which
    the SQL row-hash owner hashes (reader_threads.sql_row_hashes)."""
    values: Iterable[str]
    if isinstance(fields, dict):
        left, right = "{", "}"
        values = (f"""'"{key}":' || {fields[key]}""" for key in sorted(fields))
    else:
        left, right = "[", "]"
        values = fields
    payload = " || ',' || ".join(values)
    return f"'{left}' || {payload} || '{right}'"


_RAW_WIRE_TYPES: Final = {
    "session_date": date,
    "open": float,
    "high": float,
    "low": float,
    "close": float,
    "volume": int,
}


def raw_bar_wire_overrides(bars: Sequence[RawDailyBar]) -> dict[str, pa.Array]:
    """Preserve the object writer's JSON spelling when native typing would change it."""
    fields = {}
    for name, kind in _RAW_WIRE_TYPES.items():
        fragments = [
            None if type(value) is kind else canonical_json(value, ensure_ascii=False)
            for value in (getattr(bar, name) for bar in bars)
        ]
        if any(fragment is not None for fragment in fragments):
            fields[f"wire_{name}"] = pa.array(fragments, type=pa.string())
    return fields


def raw_bar_observation_wire(alias: str, columns: Iterable[str] = ()) -> str:
    """The raw bar's existing payload identity's wire over eight typed columns."""
    fields = {
        "close": _json_double_sql(f"{alias}.close"),
        "high": _json_double_sql(f"{alias}.high"),
        "listing_id": _json_string_sql(f"{alias}.listing_id"),
        "low": _json_double_sql(f"{alias}.low"),
        "open": _json_double_sql(f"{alias}.open"),
        "provider": _json_string_sql(f"{alias}.provider"),
        "session_date": _json_date_sql(f"{alias}.session_date"),
        "volume": f"CAST({alias}.volume AS VARCHAR)",
    }
    for name in _RAW_WIRE_TYPES:
        if f"wire_{name}" in columns:
            fields[name] = f"coalesce({alias}.wire_{name}, {fields[name]})"
    return _market_wire_sql(fields)


def adjusted_close_observation_wire(alias: str) -> str:
    """The recorded adjusted-close identity's wire over listing, provider, date and close."""
    return _market_wire_sql(
        (
            _json_string_sql(f"{alias}.listing_id"),
            _json_string_sql(f"{alias}.provider"),
            _json_date_sql(f"{alias}.session_date"),
            _json_double_sql(f"{alias}.adjusted_close"),
        )
    )


def raw_bar_revision_wire(alias: str) -> str:
    """The recorded correction identity's wire over listing, provider, date and both payload
    hashes."""
    return _market_wire_sql(
        (
            _json_string_sql(f"{alias}.listing_id"),
            _json_string_sql(f"{alias}.provider"),
            _json_date_sql(f"{alias}.session_date"),
            _json_string_sql(f"{alias}.prior_hash"),
            _json_string_sql(f"{alias}.next_hash"),
        )
    )


def retracted_action_revision_wire(alias: str) -> str:
    """The existing action-revision identity's wire with a null next payload and a retraction
    kind."""
    return _market_wire_sql(
        {
            "action_kind": _json_string_sql(f"{alias}.action_kind"),
            "effective_date": _json_date_sql(f"{alias}.effective_date"),
            "listing_id": _json_string_sql(f"{alias}.listing_id"),
            "next_payload_hash": "'null'",
            "prior_payload_hash": _json_string_sql(f"{alias}.payload_hash"),
            "provider": _json_string_sql(f"{alias}.provider"),
            "revision_kind": _sql_text('"RETRACTED"'),
        }
    )


def action_set_hash(actions: Iterable[CorporateActionEvent]) -> str:
    """Hash corporate actions in canonical listing and event order.

    Args:
        actions: Corporate action events to bind into one set.

    Returns:
        Tagged BLAKE3 digest of the sorted action payload.

    """
    payload = [
        {
            "listing_id": item.listing_id,
            "provider": item.provider,
            "effective_date": item.effective_date.isoformat(),
            "action_kind": item.action_kind,
            "new_shares_per_old_share": item.new_shares_per_old_share,
            "cash_amount": item.cash_amount,
            "provisional": item.provisional,
            "provenance": item.provenance,
        }
        for item in sorted(
            actions,
            key=lambda event: (
                event.listing_id,
                event.effective_date,
                event.action_kind,
                event.provenance,
            ),
        )
    ]
    return canonical_hash(payload)


def provider_adjusted_close_evidence_hash(
    points: Iterable[ProviderAdjustedClosePoint],
) -> str:
    """Hash audit-only adjusted-close observations without persisting their rows."""
    return provider_adjusted_close_wire_hash(points)


def provider_adjusted_close_column_wire(
    listing_id: str,
    provider: str,
    days: pa.Array,
    closes: pa.Array,
) -> bytes:
    """The recorded adjusted-close JSON wire from one listing's aligned columns."""
    order = pc.sort_indices(days)
    dates = pc.take(days, order)
    values = pc.take(closes, order)
    rows = pc.binary_join_element_wise(
        '{"adjusted_close":',
        float64_json_values(values),
        ',"listing_id":' + canonical_json(listing_id),
        ',"provider":' + canonical_json(provider),
        ',"session_date":"',
        pc.cast(dates, pa.string()),
        '"}',
        "",
    )
    offsets = pa.array([0, len(rows)], type=pa.int32())
    body = pc.binary_join(pa.ListArray.from_arrays(offsets, rows), ",")[0].as_py()
    return ("[" + body + "]").encode("ascii")


def _same_day(sessions: np.ndarray, split: np.ndarray, dividend: np.ndarray) -> np.ndarray:
    """The sessions of both a split and a payment, which may be a sum of the old share or of the
    new one."""
    return np.asarray(sessions[(split != 1.0) & (dividend != 0.0)])


def _ambiguous(session: Any) -> FeatureAdmissionBlocked:
    return FeatureAdmissionBlocked(
        "AMBIGUOUS_SAME_DAY_ACTIONS", f"split and cash dividend on {session}"
    )


def _action_factors(
    ordered: np.ndarray, actions: tuple[CorporateActionEvent, ...], *, same_day: bool = False
) -> tuple[np.ndarray, np.ndarray]:
    """The split multiplier and cash dividend of each session an action names, among the
    bars' sessions in order; every other session's are 1.0 and 0.0. Both on one day are refused,
    but by a caller that proves the `same_day` itself."""
    sessions, inverse = (
        np.unique(ordered, return_inverse=True)
        if actions and (ordered[1:] <= ordered[:-1]).any()
        else (ordered, None)
    )
    multipliers, dividends = np.ones(len(sessions)), np.zeros(len(sessions))
    for event in actions:
        day = np.datetime64(event.effective_date, "D")
        index = int(np.searchsorted(sessions, day))
        if index == len(sessions) or sessions[index] != day:
            raise FeatureAdmissionBlocked(
                "ACTION_OUTSIDE_SNAPSHOT",
                f"{event.action_kind} {event.effective_date.isoformat()} has no matching session",
            )
        if event.action_kind in {"CAPITAL_GAIN", "SPIN_OFF"}:
            raise FeatureAdmissionBlocked(
                "UNSUPPORTED_CORPORATE_ACTION",
                f"{event.action_kind} has no qualified share-unit semantics",
            )
        if event.action_kind == "SPLIT":
            value = event.new_shares_per_old_share
            if value is None or value <= 0:
                raise FeatureAdmissionBlocked("INVALID_SPLIT_MULTIPLIER", str(event.effective_date))
            multipliers[index] = float(multipliers[index]) * value
        elif event.action_kind == "CASH_DIVIDEND":
            value = event.cash_amount
            if value is None or value < 0:
                raise FeatureAdmissionBlocked("INVALID_CASH_DIVIDEND", str(event.effective_date))
            dividends[index] = float(dividends[index]) + value
    if not same_day and len(both := _same_day(sessions, multipliers, dividends)):
        raise _ambiguous(both[0])
    if inverse is not None:
        return multipliers[inverse], dividends[inverse]
    return multipliers, dividends


def _projection_inputs(
    bars: Iterable[RawDailyBar] | pa.Table,
) -> tuple[str, np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray] | None:
    """The ordered session and OHLCV columns of one listing's bars."""
    names = ("session_date", "open", "high", "low", "close", "volume")
    if isinstance(bars, pa.Table):
        if not bars.num_rows:
            return None
        listings = bars.column("listing_id")
        if pc.count_distinct(listings).as_py() != 1:
            raise ValueError("projection accepts exactly one listing")
        sessions, opens, highs, lows, closes, volumes = (
            bars.column(name).to_numpy() for name in names
        )
        return listings[0].as_py(), sessions, opens, highs, lows, closes, volumes
    ordered = tuple(sorted(bars, key=lambda bar: bar.session_date))
    if not ordered:
        return None
    listing = ordered[0].listing_id
    if any(bar.listing_id != listing for bar in ordered):
        raise ValueError("projection accepts exactly one listing")
    sessions, opens, highs, lows, closes, volumes = (
        np.asarray([getattr(bar, name) for bar in ordered], dtype=dtype)
        for name, dtype in zip(
            names,
            ("datetime64[D]", "float64", "float64", "float64", "float64", "int64"),
            strict=True,
        )
    )
    return listing, sessions, opens, highs, lows, closes, volumes


@dataclass(frozen=True)
class ProjectedColumns:
    """One listing's aligned projection with one action digest for the entire session axis."""

    listing_id: str
    sessions: np.ndarray
    opens: np.ndarray
    highs: np.ndarray
    lows: np.ndarray
    closes: np.ndarray
    volumes: np.ndarray
    dividends: np.ndarray
    multipliers: np.ndarray
    open_split_adjusted: np.ndarray
    high_split_adjusted: np.ndarray
    low_split_adjusted: np.ndarray
    close_split_adjusted: np.ndarray
    volume_split_adjusted: np.ndarray
    total_return: np.ndarray
    action_set_hash: str


def project_research_columns(
    bars: Iterable[RawDailyBar] | pa.Table,
    actions: Iterable[CorporateActionEvent],
    *,
    daily_price_basis: DailyPriceBasis = "unadjusted",
    action_digest: str | None = None,
) -> ProjectedColumns | None:
    """Project a full feature series with the last session as the TR anchor.

    The backward anchor intentionally makes the latest total-return close equal
    to the latest split-adjusted close, while a later action cannot mutate an
    already-written Parquet snapshot.  ``unadjusted`` inputs require dynamic
    split projection. ``split_adjusted`` inputs (the current yfinance contract)
    already use a current share basis, so applying an action split again would
    corrupt prices and volume; their OHLCV is projected unchanged. A supplied
    action digest must describe the exact events passed as actions.
    """
    inputs = _projection_inputs(bars)
    if inputs is None:
        return None
    listing, sessions, opens, highs, lows, closes, volumes = inputs
    ordered_actions = tuple(
        sorted(actions, key=lambda item: (item.effective_date, item.action_kind))
    )
    if any(item.listing_id != listing for item in ordered_actions):
        raise ValueError("action listing does not match bar listing")
    multipliers, dividends = _action_factors(sessions, ordered_actions)
    if daily_price_basis not in {"unadjusted", "split_adjusted"}:
        raise ValueError(f"unsupported daily price basis: {daily_price_basis}")
    projection_multipliers = (
        multipliers if daily_price_basis == "unadjusted" else np.ones(len(sessions))
    )
    digest = action_set_hash(ordered_actions) if action_digest is None else action_digest

    later = np.ones(len(sessions))
    with np.errstate(over="ignore", invalid="ignore"):
        later[:-1] = np.cumprod(projection_multipliers[:0:-1])[::-1]
        if (later == 0.0).any():
            raise ZeroDivisionError("float division by zero")
        open_split, high_split, low_split, close_split = (
            column / later for column in (opens, highs, lows, closes)
        )
        volume_split = volumes.astype(np.float64) * later
    total_return = np.empty(len(sessions))
    total_return[-1] = close_split[-1]
    if len(sessions) > 1:
        gross_returns = total_return[:-1]
        prior_closes = closes[:-1]
        with np.errstate(over="ignore", invalid="ignore", divide="ignore", under="ignore"):
            np.add(closes[1:], dividends[1:], dtype=np.float64, out=gross_returns)
            np.multiply(projection_multipliers[1:], gross_returns, out=gross_returns)
            np.divide(gross_returns, prior_closes, dtype=np.float64, out=gross_returns)
            invalid = (gross_returns <= 0.0) | (prior_closes == 0.0)
            if invalid.any():
                index = len(prior_closes) - 1 - int(invalid[::-1].argmax())
                if prior_closes[index] == 0.0:
                    raise ZeroDivisionError("float division by zero")
                raise FeatureAdmissionBlocked("INVALID_GROSS_RETURN", str(sessions[index + 1]))
            # Scan from the anchor with the original divisions and rounding.
            reverse_returns = total_return[::-1]
            np.divide.accumulate(reverse_returns, out=reverse_returns)
    return ProjectedColumns(
        listing,
        sessions,
        opens,
        highs,
        lows,
        closes,
        volumes,
        dividends,
        multipliers,
        open_split,
        high_split,
        low_split,
        close_split,
        volume_split,
        total_return,
        digest,
    )


def project_research_series(
    bars: Iterable[RawDailyBar] | pa.Table,
    actions: Iterable[CorporateActionEvent],
    *,
    daily_price_basis: DailyPriceBasis = "unadjusted",
    action_digest: str | None = None,
) -> tuple[ProjectedBar, ...]:
    """Return projected records for callers whose contract is a per-bar result."""
    projected = project_research_columns(
        bars, actions, daily_price_basis=daily_price_basis, action_digest=action_digest
    )
    if projected is None:
        return ()
    anchor = projected.sessions[-1].item()
    return tuple(
        ProjectedBar(
            listing_id=projected.listing_id,
            session_date=session.item(),
            open_raw=float(projected.opens[index]),
            high_raw=float(projected.highs[index]),
            low_raw=float(projected.lows[index]),
            close_raw=float(projected.closes[index]),
            volume_raw=int(projected.volumes[index]),
            cash_dividend=float(projected.dividends[index]),
            new_shares_per_old_share=float(projected.multipliers[index]),
            split_ratio=float(projected.multipliers[index]),
            open_split_adjusted=float(projected.open_split_adjusted[index]),
            high_split_adjusted=float(projected.high_split_adjusted[index]),
            low_split_adjusted=float(projected.low_split_adjusted[index]),
            close_split_adjusted=float(projected.close_split_adjusted[index]),
            volume_split_adjusted=float(projected.volume_split_adjusted[index]),
            close_total_return_adjusted=float(projected.total_return[index]),
            action_set_hash=projected.action_set_hash,
            anchor_session=anchor,
        )
        for index, session in enumerate(projected.sessions)
    )


ADJUSTED_CLOSE_AGREES_BPS: Final = 5.0
"""How far a day's return may stand from the provider's own adjusted closes and agree with them."""

SHARE_SPLIT_DENOMINATOR_LIMIT: Final = 100
"""The largest denominator a share count change's ratio takes, either way round."""

SHARE_SPLIT_RELATIVE_TOLERANCE: Final = 5e-6
"""How far a recorded ratio may sit from its simple fraction and still be one: the provider's
rounding of a reverse split (1/3 as 0.333333), never a spin-off's ratio."""


def _return_factors(
    sessions: np.ndarray,
    ordered_actions: tuple[CorporateActionEvent, ...],
    daily_price_basis: DailyPriceBasis,
    *,
    same_day: bool = False,
) -> tuple[np.ndarray, np.ndarray]:
    """Each session's split factor, one where the prices already carry it, and its dividend."""
    split, dividend = _action_factors(sessions, ordered_actions, same_day=same_day)
    if daily_price_basis not in {"unadjusted", "split_adjusted"}:
        raise ValueError(f"unsupported daily price basis: {daily_price_basis}")
    return (split if daily_price_basis == "unadjusted" else np.ones(len(sessions))), dividend


def dividend_adjusted_closes(
    sessions: np.ndarray,
    closes: np.ndarray,
    actions: Iterable[CorporateActionEvent],
    *,
    daily_price_basis: DailyPriceBasis = "unadjusted",
) -> np.ndarray:
    """One listing's back-adjusted closes, computed from its stored closes and actions.

    The provider's own rule: a dividend takes its share of the previous close off every earlier
    close, so a return is ``close / (previous close - dividend)``. The provider's own series
    rounds differently at each fetch; this one is the same for the same stored rows. The newest
    close is the anchor, so a session without a dividend leaves every earlier value as it was.

    Args:
        sessions: The listing's distinct sessions in order, as ``datetime64[D]``.
        closes: The stored close of each session.
        actions: The listing's corporate actions over those sessions.
        daily_price_basis: Whether the stored prices already carry later splits.

    Returns:
        One adjusted close a session.

    Raises:
        ValueError: A dividend is not smaller than the close before it.
    """
    ordered = tuple(sorted(actions, key=lambda item: (item.effective_date, item.action_kind)))
    split, dividend = _return_factors(sessions, ordered, daily_price_basis)
    held = closes[:-1] - dividend[1:]
    if (held <= 0.0).any():
        raise ValueError("a dividend is not smaller than the close before it")
    later = np.ones(len(sessions))
    later[:-1] = np.cumprod((held / closes[:-1] / split[1:])[::-1])[::-1]
    return np.asarray(closes * later, dtype=np.float64)


def is_share_split(ratio: float) -> bool:
    """Whether a recorded split ratio changes the listing's share count or only its price.

    The provider has no spin-off event: a spin-off arrives as a fractional split ratio (RTX
    1.589 for Carrier and Otis, GE 1.281 and 1.253, DHR 1.128, MMM 1.196) that re-bases the
    price as a split does and issues no share of this listing. A share split or a stock dividend
    gives whole shares for whole shares, so its ratio, or for a reverse split its reciprocal, is
    a simple fraction (2, 3/2, 50, 21/20, 1/8 as 8, 1/20 as 20); any other ratio is a price
    adjustment.

    Args:
        ratio: New shares per old share, as the provider recorded it.

    Returns:
        True for a change of the share count, False for a price adjustment.
    """

    def simple(value: float) -> bool:
        fraction = Fraction(value).limit_denominator(SHARE_SPLIT_DENOMINATOR_LIMIT)
        return fraction > 0 and abs(float(fraction) / value - 1.0) <= (
            SHARE_SPLIT_RELATIVE_TOLERANCE
        )

    return math.isfinite(ratio) and ratio > 0 and (simple(ratio) or simple(1.0 / ratio))


@dataclass(frozen=True)
class AsTradedBar:
    """One session's prices and share volume as they traded, and the indices that re-base them.

    Point in time: no later event changes a session's values. ``price_adjustment_index``
    is the product of every recorded ratio effective on or before the session and
    ``share_count_index`` the product of the share splits among them, so the price at
    session t as it read at a later session T is ``close_as_traded(t) * price_adjustment_index(t)
    price_adjustment_index(T)``, and the share volume ``volume_as_traded(t) *
    share_count_index(T) / share_count_index(t)``.
    """

    session_date: date
    open_as_traded: float
    high_as_traded: float
    low_as_traded: float
    close_as_traded: float
    volume_as_traded: float
    price_adjustment_index: float
    share_count_index: float


AS_TRADED_FIELDS: Final = tuple(item.name for item in fields(AsTradedBar))[1:]
"""The source fields an as-traded row adds to a listing's feature frame."""


def project_as_traded_series(
    bars: Iterable[RawDailyBar] | pa.Table,
    actions: Iterable[CorporateActionEvent],
    *,
    daily_price_basis: DailyPriceBasis = "unadjusted",
) -> tuple[AsTradedBar, ...]:
    """Rebuild one listing's sessions as they traded, from its bars and every recorded split.

    ``unadjusted`` bars are as traded. ``split_adjusted`` bars (the current yfinance contract)
    are in the share basis of the download, every recorded ratio after a session applied to
    its prices and its volume as the provider's split mechanics apply them, so the session's
    values as traded multiply its prices by those ratios and divide its volume by them. The
    provider's share volume before a price adjustment is assumed scaled by it as by a split:
    that cannot be checked offline. ``actions`` must hold every recorded action of the
    listing, later ones included; a cash dividend moves no price here.

    Args:
        bars: The listing's daily bars.
        actions: Its recorded corporate actions, all of them.
        daily_price_basis: The basis its bars are stored in.

    Returns:
        One row per bar, in session order.

    Raises:
        FeatureAdmissionBlocked: A capital gain or a spin-off event, which have no share-unit
            semantics, or a split ratio that is not positive.
        ValueError: Bars of more than one listing, an action of another listing, or an
            unsupported price basis.
    """
    inputs = _projection_inputs(bars)
    if inputs is None:
        return ()
    listing, sessions, opens, highs, lows, closes, volumes = inputs
    if daily_price_basis not in {"unadjusted", "split_adjusted"}:
        raise ValueError(f"unsupported daily price basis: {daily_price_basis}")
    ratios: list[tuple[date, float, bool]] = []
    for event in actions:
        if event.listing_id != listing:
            raise ValueError("action listing does not match bar listing")
        if event.action_kind in {"CAPITAL_GAIN", "SPIN_OFF"}:
            raise FeatureAdmissionBlocked(
                "UNSUPPORTED_CORPORATE_ACTION",
                f"{event.action_kind} has no qualified share-unit semantics",
            )
        if event.action_kind == "SPLIT":
            value = event.new_shares_per_old_share
            if value is None or not math.isfinite(value) or value <= 0:
                raise FeatureAdmissionBlocked("INVALID_SPLIT_MULTIPLIER", str(event.effective_date))
            ratios.append((event.effective_date, value, is_share_split(value)))
    ratios.sort()
    dates = np.asarray([when for when, _, _ in ratios], dtype="datetime64[D]")
    values = np.asarray([rate for _, rate, _ in ratios], dtype=np.float64)
    shares = np.asarray([share for _, _, share in ratios], dtype=bool)
    cutoffs = np.searchsorted(dates, sessions, side="right")
    price_index, share_index = np.ones(len(ratios) + 1), np.ones(len(ratios) + 1)
    later = np.ones(len(sessions))
    with np.errstate(over="ignore", invalid="ignore"):
        np.cumprod(values, out=price_index[1:])
        np.cumprod(np.where(shares, values, 1.0), out=share_index[1:])
        if daily_price_basis == "split_adjusted" and len(ratios):
            starts, inverse = np.unique(cutoffs, return_inverse=True)
            suffix = np.ones(len(starts))
            # Advance each distinct suffix in the original date order. Reversing
            # the products would change floating-point rounding for old sessions.
            for index, rate in enumerate(values):
                suffix[: np.searchsorted(starts, index, side="right")] *= rate
            later = suffix[inverse]
        if (later == 0.0).any():
            raise ZeroDivisionError("float division by zero")
        prices = tuple(column * later for column in (opens, highs, lows, closes))
        volumes = volumes.astype(np.float64) / later
    return tuple(
        AsTradedBar(
            session.item(),
            *(float(column[index]) for column in prices),
            float(volumes[index]),
            float(price_index[cutoffs[index]]),
            float(share_index[cutoffs[index]]),
        )
        for index, session in enumerate(sessions)
    )


def provider_adjusted_ratio_diagnostics(
    bars: Iterable[RawDailyBar],
    actions: Iterable[CorporateActionEvent],
    adjusted_closes: Iterable[ProviderAdjustedClosePoint],
    *,
    daily_price_basis: DailyPriceBasis = "unadjusted",
) -> tuple[ProviderAdjustedRatioDiagnostic, ...]:
    """Compare provider adjusted-close ratios with its implied action convention.

    This is deliberately an internal consistency diagnostic, not independent
    action authority: both inputs currently come from the same provider.

    Yahoo-style adjusted close is a backward price adjustment, not a wealth
    index.  On an ex-dividend session its adjacent ratio is equivalent to
    ``close[t] / (close[t-1] - dividend[t])`` (plus any still-required split
    multiplier), whereas the economically meaningful total return remains
    ``(close[t] + dividend[t]) / close[t-1]``.  Comparing those two different
    conventions creates false mismatches precisely on volatile ex-dividend
    sessions.  This diagnostic therefore predicts the provider convention;
    :func:`project_research_series` remains the authority for total return.
    """
    ordered_bars = tuple(sorted(bars, key=lambda item: item.session_date))
    if not ordered_bars:
        return ()
    previous, sessions, provider_gross, internal_gross, difference_bps = adjusted_ratio_columns(
        ordered_bars[0].listing_id,
        ordered_bars[0].provider,
        np.array([item.session_date for item in ordered_bars], "datetime64[D]"),
        np.array([item.close for item in ordered_bars], np.float64),
        actions,
        adjusted_closes,
        daily_price_basis=daily_price_basis,
    )
    return tuple(
        ProviderAdjustedRatioDiagnostic(*row)
        for row in zip(
            previous.astype(object),
            sessions.astype(object),
            provider_gross.tolist(),
            internal_gross.tolist(),
            difference_bps.tolist(),
            strict=True,
        )
    )


def adjusted_ratio_columns(
    listing_id: str,
    provider: str,
    sessions: np.ndarray,
    closes: np.ndarray,
    actions: Iterable[CorporateActionEvent],
    adjusted_closes: Iterable[ProviderAdjustedClosePoint],
    *,
    daily_price_basis: DailyPriceBasis = "unadjusted",
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """`provider_adjusted_ratio_diagnostics` over one listing's bars as columns (distinct
    sessions as ``datetime64[D]`` and their closes): each compared pair's previous and
    current session, provider and internal gross return and difference in basis points, in
    session order, each value the one the row form computes and each refusal its own."""
    if len(sessions) < _MIN_RATIO_SESSIONS:
        empty = np.empty(0, "datetime64[D]"), np.empty(0, "datetime64[D]")
        return (*empty, np.empty(0), np.empty(0), np.empty(0))
    observed = tuple(sorted(adjusted_closes, key=lambda item: item.session_date))
    if any(
        item.listing_id != listing_id
        or item.provider != provider
        or not math.isfinite(item.adjusted_close)
        or item.adjusted_close <= 0
        for item in observed
    ):
        raise ValueError("provider adjusted-close diagnostic has invalid identity or value")
    return adjusted_ratio_from_columns(
        sessions,
        closes,
        actions,
        np.array([item.session_date for item in observed], "datetime64[D]"),
        np.fromiter((item.adjusted_close for item in observed), np.float64, len(observed)),
        daily_price_basis=daily_price_basis,
    )


def adjusted_ratio_from_columns(
    sessions: np.ndarray,
    closes: np.ndarray,
    actions: Iterable[CorporateActionEvent],
    adjusted_days: np.ndarray,
    adjusted_closes: np.ndarray,
    *,
    daily_price_basis: DailyPriceBasis = "unadjusted",
    same_day: bool = False,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Run the same diagnostic on the audit's already aligned adjusted-close columns. With
    `same_day` a payment on the day of a split is taken for one of the new share where the
    provider's own adjusted close of that day says so too, and refused where it does not."""
    if len(sessions) < _MIN_RATIO_SESSIONS:
        empty = np.empty(0, "datetime64[D]"), np.empty(0, "datetime64[D]")
        return (*empty, np.empty(0), np.empty(0), np.empty(0))
    if not np.all(np.isfinite(adjusted_closes) & (adjusted_closes > 0)):
        raise ValueError("provider adjusted-close diagnostic has invalid identity or value")
    if len(np.unique(adjusted_days)) != len(adjusted_days):
        raise ValueError("provider adjusted-close diagnostic contains duplicate sessions")
    order = np.argsort(sessions, kind="stable")
    sessions, closes = sessions[order], closes[order]
    ordered_actions = tuple(
        sorted(actions, key=lambda item: (item.effective_date, item.action_kind))
    )
    split, dividend = _return_factors(
        sessions, ordered_actions, daily_price_basis, same_day=same_day
    )
    adjusted = np.full(len(sessions), np.nan)
    if len(adjusted_days):
        at = np.minimum(np.searchsorted(sessions, adjusted_days), len(sessions) - 1)
        held = sessions[at] == adjusted_days
        adjusted[at[held]] = adjusted_closes[held]
    pair = ~np.isnan(adjusted[:-1]) & ~np.isnan(adjusted[1:])
    provider_gross = adjusted[1:][pair] / adjusted[:-1][pair]
    denominator = closes[:-1][pair] - dividend[1:][pair]
    if (denominator <= 0.0).any():
        raise ValueError(
            "provider adjusted-close diagnostic has a non-positive backward-adjusted denominator"
        )
    internal_gross = split[1:][pair] * closes[1:][pair] / denominator
    difference_bps = np.abs(provider_gross / internal_gross - 1.0) * 10_000.0
    if same_day:
        both = _same_day(sessions, *_action_factors(sessions, ordered_actions, same_day=True))
        agreed = sessions[1:][pair][difference_bps <= ADJUSTED_CLOSE_AGREES_BPS]
        if len(apart := both[~np.isin(both, agreed)]):
            raise _ambiguous(apart[0])
    return sessions[:-1][pair], sessions[1:][pair], provider_gross, internal_gross, difference_bps
