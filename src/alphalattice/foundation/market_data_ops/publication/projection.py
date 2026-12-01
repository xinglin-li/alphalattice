"""Feature-ready dynamic projections; adjusted rows are never persisted."""

from __future__ import annotations

import functools
import json
import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, fields
from datetime import date
from fractions import Fraction
from typing import Final, Literal

import numpy as np
import pyarrow as pa
from pyarrow import compute as pc

from alphalattice.capabilities.domain_contracts.bounded_memo import BoundedMemo
from alphalattice.foundation.market_data_ops.sources.contracts import (
    CorporateActionEvent,
    ProviderAdjustedClosePoint,
    RawDailyBar,
)
from alphalattice.kernel.identity import (
    canonical_json,
    identity_blake3,
    integrity_blake3,
    tagged_blake3,
)

DailyPriceBasis = Literal["unadjusted", "split_adjusted"]
_RAW_BAR_FIELDS: Final = tuple(item.name for item in fields(RawDailyBar))

ADJUSTED_CLOSE_DIAGNOSTIC_POLICY_HASH = tagged_blake3(
    identity_blake3(
        json.dumps(
            {
                "comparison": "provider-backward-action-adjustment",
                "threshold_bps": 5.0,
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    )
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
    return tagged_blake3(identity_blake3(canonical_json(value, ensure_ascii=False).encode("utf-8")))


def _plain_number(value: object) -> str | None:
    """How `_canonical_hash` spells a finite float or an int; None for anything else."""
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


def bar_hash_sql(alias: str) -> str:
    """`_bar_hash` in the engine over a relation's raw-bar columns (DOUBLE prices, a BIGINT
    volume, a DATE session), hashed by ``alphalattice_blake3``: the bytes `_canonical_hash`
    encodes for the bar's eight fields.

    DuckDB spells a DOUBLE, a BIGINT and a DATE cast to text as `repr` and `isoformat` do; a
    string is escaped and a non-finite price spelled as the encoder writes them.
    """
    payload = " || ',' || ".join(
        f"'\"{name}\":' || {spelled}"
        for name, spelled in (
            ("close", _json_double_sql(f"{alias}.close")),
            ("high", _json_double_sql(f"{alias}.high")),
            ("listing_id", _json_string_sql(f"{alias}.listing_id")),
            ("low", _json_double_sql(f"{alias}.low")),
            ("open", _json_double_sql(f"{alias}.open")),
            ("provider", _json_string_sql(f"{alias}.provider")),
            ("session_date", f"""'"' || CAST({alias}.session_date AS VARCHAR) || '"'"""),
            ("volume", f"CAST({alias}.volume AS VARCHAR)"),
        )
    )
    return f"system.main.alphalattice_blake3('{{' || {payload} || '}}')"


def adjusted_close_hash_sql(alias: str) -> str:
    """An adjusted close's payload hash in the engine over its columns: `_canonical_hash` of
    ``[listing_id, provider, session, adjusted_close]``, hashed by ``alphalattice_blake3``."""
    return (
        f"system.main.alphalattice_blake3('[' || {_json_string_sql(f'{alias}.listing_id')}"
        f" || ',' || {_json_string_sql(f'{alias}.provider')}"
        f""" || ',"' || CAST({alias}.session_date AS VARCHAR) || '",'"""
        f" || {_json_double_sql(f'{alias}.adjusted_close')} || ']')"
    )


def action_set_hash(actions: Iterable[CorporateActionEvent]) -> str:
    """Hash corporate actions in canonical listing and event order.

    Args:
        actions: Corporate action events to bind into one set.

    Returns:
        SHA-256 digest of the sorted action payload.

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
    return tagged_blake3(
        identity_blake3(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8"))
    )


def provider_adjusted_close_evidence_hash(
    points: Iterable[ProviderAdjustedClosePoint],
) -> str:
    """Hash an audit-only adjusted-close observation without persisting its rows.

    A float point's object is spelled as the encoder writes it (sorted keys, ``repr`` numbers,
    ASCII-escaped strings), so the payload is built directly; any other value is encoded by
    `json.dumps` itself.
    """
    ordered = sorted(points, key=lambda item: item.session_date)
    if not all(
        type(item.adjusted_close) is float and math.isfinite(item.adjusted_close)
        for item in ordered
    ):
        text = json.dumps(
            [
                {
                    "listing_id": item.listing_id,
                    "provider": item.provider,
                    "session_date": item.session_date.isoformat(),
                    "adjusted_close": item.adjusted_close,
                }
                for item in ordered
            ],
            sort_keys=True,
            separators=(",", ":"),
        )
    else:
        names = {
            key: json.dumps(key)
            for key in {value for item in ordered for value in (item.listing_id, item.provider)}
        }
        text = (
            "["
            + ",".join(
                f'{{"adjusted_close":{item.adjusted_close!r},"listing_id":{names[item.listing_id]},'
                f'"provider":{names[item.provider]},"session_date":"{item.session_date.isoformat()}"}}'
                for item in ordered
            )
            + "]"
        )
    return tagged_blake3(integrity_blake3(text.encode("utf-8")))


def _action_factors(
    ordered: Sequence[date], actions: tuple[CorporateActionEvent, ...]
) -> tuple[dict[date, float], dict[date, float]]:
    """The split multiplier and cash dividend of each session an action names, among the
    bars' sessions in order; every other session's are 1.0 and 0.0."""
    sessions = set(ordered)
    multipliers: dict[date, float] = {}
    dividends: dict[date, float] = {}
    for event in actions:
        if event.effective_date not in sessions:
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
            multipliers[event.effective_date] = multipliers.get(event.effective_date, 1.0) * value
        elif event.action_kind == "CASH_DIVIDEND":
            value = event.cash_amount
            if value is None or value < 0:
                raise FeatureAdmissionBlocked("INVALID_CASH_DIVIDEND", str(event.effective_date))
            dividends[event.effective_date] = dividends.get(event.effective_date, 0.0) + value
    for session in sessions:
        if multipliers.get(session, 1.0) != 1.0 and dividends.get(session, 0.0) != 0.0:
            raise FeatureAdmissionBlocked(
                "AMBIGUOUS_SAME_DAY_ACTIONS",
                f"split and cash dividend on {session.isoformat()}",
            )
    return multipliers, dividends


def _projection_inputs(
    bars: Iterable[RawDailyBar] | pa.Table,
) -> (
    tuple[
        str,
        Sequence[date],
        Sequence[float],
        Sequence[float],
        Sequence[float],
        Sequence[float],
        Sequence[int],
    ]
    | None
):
    """The ordered session and OHLCV columns of one listing's bars."""
    names = ("session_date", "open", "high", "low", "close", "volume")
    if isinstance(bars, pa.Table):
        if not bars.num_rows:
            return None
        listings = bars.column("listing_id")
        if pc.count_distinct(listings).as_py() != 1:
            raise ValueError("projection accepts exactly one listing")
        sessions, opens, highs, lows, closes, volumes = (
            bars.column(name).to_numpy().tolist() for name in names
        )
        return listings[0].as_py(), sessions, opens, highs, lows, closes, volumes
    ordered = tuple(sorted(bars, key=lambda bar: bar.session_date))
    if not ordered:
        return None
    listing = ordered[0].listing_id
    if any(bar.listing_id != listing for bar in ordered):
        raise ValueError("projection accepts exactly one listing")
    sessions, opens, highs, lows, closes, volumes = (
        [getattr(bar, name) for bar in ordered] for name in names
    )
    return listing, sessions, opens, highs, lows, closes, volumes


def project_research_series(
    bars: Iterable[RawDailyBar] | pa.Table,
    actions: Iterable[CorporateActionEvent],
    *,
    daily_price_basis: DailyPriceBasis = "unadjusted",
    action_digest: str | None = None,
) -> tuple[ProjectedBar, ...]:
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
        return ()
    listing, sessions, opens, highs, lows, closes, volumes = inputs
    ordered_actions = tuple(
        sorted(actions, key=lambda item: (item.effective_date, item.action_kind))
    )
    if any(item.listing_id != listing for item in ordered_actions):
        raise ValueError("action listing does not match bar listing")
    split_by_session, cash_by_session = _action_factors(sessions, ordered_actions)
    multipliers = [split_by_session.get(session, 1.0) for session in sessions]
    dividends = [cash_by_session.get(session, 0.0) for session in sessions]
    if daily_price_basis not in {"unadjusted", "split_adjusted"}:
        raise ValueError(f"unsupported daily price basis: {daily_price_basis}")
    projection_multipliers = (
        multipliers if daily_price_basis == "unadjusted" else [1.0] * len(sessions)
    )
    digest = action_set_hash(ordered_actions) if action_digest is None else action_digest

    later_multiplier = 1.0
    split_adjusted: list[tuple[float, float, float, float, float]] = [
        (0.0, 0.0, 0.0, 0.0, 0.0) for _ in sessions
    ]
    for index in range(len(sessions) - 1, -1, -1):
        split_adjusted[index] = (
            opens[index] / later_multiplier,
            highs[index] / later_multiplier,
            lows[index] / later_multiplier,
            closes[index] / later_multiplier,
            float(volumes[index]) * later_multiplier,
        )
        later_multiplier *= projection_multipliers[index]

    total_return = [0.0 for _ in sessions]
    total_return[-1] = split_adjusted[-1][3]
    for index in range(len(sessions) - 1, 0, -1):
        gross_return = (
            projection_multipliers[index] * (closes[index] + dividends[index]) / closes[index - 1]
        )
        if gross_return <= 0:
            raise FeatureAdmissionBlocked("INVALID_GROSS_RETURN", sessions[index].isoformat())
        total_return[index - 1] = total_return[index] / gross_return

    anchor = sessions[-1]
    return tuple(
        ProjectedBar(
            listing_id=listing,
            session_date=session,
            open_raw=opens[index],
            high_raw=highs[index],
            low_raw=lows[index],
            close_raw=closes[index],
            volume_raw=volumes[index],
            cash_dividend=dividends[index],
            new_shares_per_old_share=multipliers[index],
            split_ratio=multipliers[index],
            open_split_adjusted=split_adjusted[index][0],
            high_split_adjusted=split_adjusted[index][1],
            low_split_adjusted=split_adjusted[index][2],
            close_split_adjusted=split_adjusted[index][3],
            volume_split_adjusted=split_adjusted[index][4],
            close_total_return_adjusted=total_return[index],
            action_set_hash=digest,
            anchor_session=anchor,
        )
        for index, session in enumerate(sessions)
    )


SHARE_SPLIT_DENOMINATOR_LIMIT: Final = 100
"""The largest denominator a share count change's ratio takes, either way round."""

SHARE_SPLIT_RELATIVE_TOLERANCE: Final = 5e-6
"""How far a recorded ratio may sit from its simple fraction and still be one: the provider's
rounding of a reverse split (1/3 as 0.333333), never a spin-off's ratio."""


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

    def product(selected: Iterable[float]) -> float:
        value = 1.0
        for item in selected:
            value *= item
        return value

    rows = []
    for index, session in enumerate(sessions):
        later = (
            product(r for when, r, _ in ratios if when > session)
            if daily_price_basis == "split_adjusted"
            else 1.0
        )
        rows.append(
            AsTradedBar(
                session_date=session,
                open_as_traded=opens[index] * later,
                high_as_traded=highs[index] * later,
                low_as_traded=lows[index] * later,
                close_as_traded=closes[index] * later,
                volume_as_traded=float(volumes[index]) / later,
                price_adjustment_index=product(r for when, r, _ in ratios if when <= session),
                share_count_index=product(
                    r for when, r, share in ratios if share and when <= session
                ),
            )
        )
    return tuple(rows)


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
    order = np.argsort(sessions, kind="stable")
    sessions, closes = sessions[order], closes[order]
    empty = np.empty(0, "datetime64[D]"), np.empty(0, "datetime64[D]")
    if len(sessions) < 2:
        return (*empty, np.empty(0), np.empty(0), np.empty(0))
    ordered_actions = tuple(
        sorted(actions, key=lambda item: (item.effective_date, item.action_kind))
    )
    observed = tuple(sorted(adjusted_closes, key=lambda item: item.session_date))
    if any(
        item.listing_id != listing_id
        or item.provider != provider
        or not math.isfinite(item.adjusted_close)
        or item.adjusted_close <= 0
        for item in observed
    ):
        raise ValueError("provider adjusted-close diagnostic has invalid identity or value")
    if len({item.session_date for item in observed}) != len(observed):
        raise ValueError("provider adjusted-close diagnostic contains duplicate sessions")
    multipliers, dividends = _action_factors(sessions.astype(object), ordered_actions)
    if daily_price_basis not in {"unadjusted", "split_adjusted"}:
        raise ValueError(f"unsupported daily price basis: {daily_price_basis}")
    split = np.ones(len(sessions))
    dividend = np.zeros(len(sessions))
    for factors, column in ((multipliers, split), (dividends, dividend)):
        if factors:
            column[np.searchsorted(sessions, np.array(list(factors), "datetime64[D]"))] = list(
                factors.values()
            )
    if daily_price_basis != "unadjusted":
        split = np.ones(len(sessions))
    adjusted = np.full(len(sessions), np.nan)
    if observed:
        days = np.array([item.session_date for item in observed], "datetime64[D]")
        at = np.minimum(np.searchsorted(sessions, days), len(sessions) - 1)
        held = sessions[at] == days
        adjusted[at[held]] = np.array([item.adjusted_close for item in observed], np.float64)[held]
    pair = ~np.isnan(adjusted[:-1]) & ~np.isnan(adjusted[1:])
    provider_gross = adjusted[1:][pair] / adjusted[:-1][pair]
    denominator = closes[:-1][pair] - dividend[1:][pair]
    if (denominator <= 0.0).any():
        raise ValueError(
            "provider adjusted-close diagnostic has a non-positive backward-adjusted denominator"
        )
    internal_gross = split[1:][pair] * closes[1:][pair] / denominator
    difference_bps = np.abs(provider_gross / internal_gross - 1.0) * 10_000.0
    return sessions[:-1][pair], sessions[1:][pair], provider_gross, internal_gross, difference_bps
