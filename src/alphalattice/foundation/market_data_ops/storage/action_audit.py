"""What an action audit decides from its inputs alone, apart from the store that reads them.

The market-data store (`storage.duckdb`) reads each observation's evidence, set-based across the
observations of one call, and writes the receipts; this module holds the observation it is
given and the pure parts of its judgment: the observation's own scope, the mapping revision in
force and the receipt's payload.
"""

from __future__ import annotations

import json
import math
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any, Final

import numpy as np
import pyarrow as pa

from alphalattice.foundation.market_data_ops.publication.projection import (
    ADJUSTED_CLOSE_AGREES_BPS,
    ADJUSTED_CLOSE_DIAGNOSTIC_POLICY_HASH,
    FeatureAdmissionBlocked,
    adjusted_ratio_from_columns,
)
from alphalattice.foundation.market_data_ops.sources.contracts import (
    CorporateActionEvent,
    ProviderAdjustedClosePoint,
)
from alphalattice.foundation.market_data_ops.sources.manifest import UniverseManifest

from . import own_records

PRECISION_KEPT = "adjusted_precision_kept"
"""The largest relative difference from the provider's re-sent closes that a refresh kept."""
ADJUSTMENT_SEGMENTS = "adjustment_segments"
"""A back-adjustment's segments as [first session, last session, factor], 1.0 included."""


class ActionAuditScopeInsufficient(ValueError):
    """A rolling action audit needs a wider provider observation to reconcile safely, for these
    `listings` when it established them."""

    listings: tuple[str, ...] = ()


def projection_refusal_listing(error: ValueError) -> str | None:
    """Return the refused listing when the audit's projection established it."""
    return error.audit_listing_id if isinstance(error, FeatureAdmissionBlocked) else None


AdjustedAppendScale = Callable[["AdjustedHistory", "AdjustedHistory"], float | None]


@dataclass(frozen=True)
class ActionAuditObservation:
    """One listing's provider observation that an action audit reconciles over its scope."""

    listing_id: str
    provider: str
    actions: Sequence[CorporateActionEvent]
    adjusted_closes: Sequence[ProviderAdjustedClosePoint]
    history_start: date
    history_end: date
    observed_at: datetime
    requested_as_of: date | None = None
    """The session the audit is for; None is its ``history_end``."""
    adjusted_tolerance: float = 0.0
    """The data rule's relative precision for stored adjusted closes observed again: within it
    the stored value stands, and its returns judge what changed. Zero when the run corrected
    a raw bar."""
    append_scale: AdjustedAppendScale | None = None
    """The coordinator's proof of an append on the retained series' scale."""
    settled_session: date | None = None
    """The newest stored session when its source settled it since it was read: its stored close
    is no evidence of the series' scale, and is replaced as a new session's is written."""
    settled_actions: Sequence[CorporateActionEvent] = ()
    """The settled session's actions as the store held them: its closes already carry them."""
    same_day: bool = False
    """Whether a payment on the day of a split stands where the source's own adjusted close of
    that day proves it, as in markets where both often fall together; else it is refused."""

    @property
    def as_of(self) -> date:
        """The session the audit is for."""
        return self.history_end if self.requested_as_of is None else self.requested_as_of


def audited_natural_keys(item: ActionAuditObservation) -> set[tuple[date, str]]:
    """The observation's action keys, once its scope and keys are proven its own."""
    if item.history_start > item.history_end or item.history_end < item.as_of:
        raise ValueError("action audit range must cover requested as_of")
    scope = (item.listing_id, item.provider)
    if any(
        (event.listing_id, event.provider) != scope
        or not item.history_start <= event.effective_date <= item.history_end
        for event in item.actions
    ):
        raise ValueError("action audit observation is outside its declared scope")
    keys = {(event.effective_date, event.action_kind) for event in item.actions}
    if len(keys) != len(item.actions):
        raise ValueError("action audit contains duplicate natural keys")
    if any(
        (point.listing_id, point.provider) != scope
        or not item.history_start <= point.session_date <= item.history_end
        for point in item.adjusted_closes
    ):
        raise ValueError("adjusted-close audit observation is outside its declared scope")
    return keys


def mapping_in_force(rows: Sequence[tuple[Any, ...]], as_of: date) -> list[tuple[Any, ...]]:
    """The mapping rows a listing's revision binds at `as_of`: those in force, else all of them.

    This current-only manifest has no historical mapping lifecycle yet; its one active mapping
    is a bootstrap identity, which future lifecycle authority must replace, not infer from.
    """
    current = [row for row in rows if row[1] <= as_of and (row[2] is None or row[2] >= as_of)]
    if not current and not rows:
        raise ValueError("listing has no provider symbol mapping")
    return current or list(rows)


def receipt_payload(
    manifest: UniverseManifest,
    item: ActionAuditObservation,
    *,
    active: tuple[CorporateActionEvent, ...],
    sessions: np.ndarray,
    closes: np.ndarray,
    adjusted: AdjustedHistory,
    mapping_revision: str,
    raw_digest: str,
    action_evidence: str,
    action_set_digest: str,
    adjusted_digest: str,
) -> dict[str, object]:
    """One observation's receipt payload over bars that cover its adjusted closes exactly,
    given as columns: their distinct sessions (``datetime64[D]``) and closes."""
    try:
        _previous, compared, _provider, _internal, difference_bps = adjusted_ratio_from_columns(
            sessions,
            closes,
            tuple(
                event
                for event in active
                if item.history_start <= event.effective_date <= item.history_end
            ),
            adjusted.sessions,
            adjusted.closes,
            daily_price_basis=manifest.profile.daily_price_basis,
            same_day=item.same_day,
        )
    except FeatureAdmissionBlocked as error:
        error.audit_listing_id = item.listing_id
        raise
    mismatches = compared[difference_bps > ADJUSTED_CLOSE_AGREES_BPS]
    return {
        "listing_id": item.listing_id,
        "provider": item.provider,
        "manifest_revision": manifest.revision_sha256,
        "mapping_revision": mapping_revision,
        "requested_as_of": item.as_of,
        "history_start": item.history_start,
        "history_end": item.history_end,
        "raw_evidence_hash": raw_digest,
        "action_set_hash": action_set_digest,
        "action_evidence_hash": action_evidence,
        "provider_adjusted_close_evidence_hash": adjusted_digest,
        "max_adjusted_close_difference_bps": (
            float(difference_bps.max()) if len(difference_bps) else 0.0
        ),
        "adjusted_close_mismatch_count": len(mismatches),
        "first_adjusted_close_mismatch_session": (
            mismatches[0].astype(object) if len(mismatches) else None
        ),
        "diagnostic_policy_hash": ADJUSTED_CLOSE_DIAGNOSTIC_POLICY_HASH,
        "observed_at": item.observed_at,
    }


@dataclass(frozen=True)
class AdjustedHistory:
    """One listing's unique, ordered sessions and their aligned binary64 closes."""

    sessions: np.ndarray
    closes: np.ndarray

    def __len__(self) -> int:
        """Return the number of aligned sessions."""
        return len(self.sessions)

    def take(self, rows: slice | np.ndarray) -> AdjustedHistory:
        """Select sessions and their aligned closes with the same index."""
        return AdjustedHistory(self.sessions[rows], self.closes[rows])

    def overlay(self, observed: AdjustedHistory) -> AdjustedHistory:
        """Overlay refreshed closes and retain unreplaced sessions in order."""
        sessions = np.union1d(self.sessions, observed.sessions)
        closes = np.empty(len(sessions), dtype=np.float64)
        closes[np.searchsorted(sessions, self.sessions)] = self.closes
        closes[np.searchsorted(sessions, observed.sessions)] = observed.closes
        return AdjustedHistory(sessions, closes)

    @classmethod
    def from_mapping(cls, values: Mapping[date, float]) -> AdjustedHistory:
        """Adapt existing mapping callers to ordered, typed columns."""
        ordered = sorted(values)
        return cls(
            np.asarray(ordered, dtype="datetime64[D]"),
            np.fromiter((values[session] for session in ordered), np.float64, len(ordered)),
        )


def _log_returns(closes: np.ndarray) -> np.ndarray:
    # Use the recorded scalar logarithm at the decision threshold.
    ratios = closes[1:] / closes[:-1]
    return np.fromiter(map(math.log, ratios), dtype=np.float64, count=len(ratios))


def adjusted_return_changes(
    prior: AdjustedHistory | Mapping[date, float],
    current: AdjustedHistory | Mapping[date, float],
    tolerance: float = 0.0,
    *,
    refreshed_from: date | np.datetime64 | None = None,
) -> tuple[date, ...]:
    """The sessions whose log return differs between two adjusted series past `tolerance`.

    A dividend rescales the closes before its ex-date and moves one return; the data rule's
    precision keeps a provider's re-rounding of the rest from counting as a change.

    `refreshed_from` names the first session a rolling refresh replaced, every earlier one
    kept as it was: a return can then change only from the kept session before it, so the
    earlier returns, which read the same two closes on both sides, are not compared.
    """
    if not isinstance(prior, AdjustedHistory):
        prior = AdjustedHistory.from_mapping(prior)
    if not isinstance(current, AdjustedHistory):
        current = AdjustedHistory.from_mapping(current)
    if refreshed_from is not None:
        start = np.searchsorted(prior.sessions, np.datetime64(refreshed_from, "D"))
        if start:
            since = prior.sessions[start - 1]
            prior = prior.take(slice(start - 1, None))
            current = current.take(slice(np.searchsorted(current.sessions, since), None))
    earlier = prior.sessions[1:]
    later = current.sessions[1:]
    shared, old_at, new_at = np.intersect1d(earlier, later, assume_unique=True, return_indices=True)
    difference = np.abs(_log_returns(current.closes)[new_at] - _log_returns(prior.closes)[old_at])
    present_on_one_side = np.setxor1d(earlier, later, assume_unique=True)
    changed = np.union1d(present_on_one_side, shared[difference > max(1e-12, tolerance)])
    return tuple(changed.tolist())


def _adjustment(
    common: np.ndarray,
    prior: np.ndarray,
    observed: np.ndarray,
    tolerance: float,
    actions: set[date],
) -> tuple[AdjustedHistory, list[list[Any]], float] | None:
    """A back-adjustment in the adjustment-factor form, when the refresh is one.

    Its returns agree with the stored ones within `tolerance` except at the action's sessions,
    and between them each stored close times one factor gives the re-sent close within it:
    the closes it writes are those products, so the stored returns are kept as they were. An
    action after the last stored session (the day's new one) breaks the series there.
    """
    if tolerance <= 0.0 or not len(common):
        return None
    cuts = np.flatnonzero(np.abs(_log_returns(observed) - _log_returns(prior)) > tolerance) + 1
    action_days = np.array(sorted(actions), dtype="datetime64[D]")
    after = bool(np.any(action_days > common[-1]))
    if not np.all(np.isin(common[cuts], action_days)) or not (len(cuts) or after):
        return None
    ratios = observed / prior
    ends = np.r_[cuts, len(common)]
    factors = ratios[ends - 1]
    if not after:
        factors[-1] = 1.0
    sizes = np.diff(ends, prepend=0)
    row_factors = np.repeat(factors, sizes)
    differences = np.abs(ratios / row_factors - 1.0)
    if np.any(differences > tolerance):
        return None
    rescaled = row_factors != 1.0
    if not np.any(rescaled):
        return None
    written = AdjustedHistory(common[rescaled], prior[rescaled] * row_factors[rescaled])
    disclosed: list[list[Any]] = []
    for first, end, factor in zip(ends - sizes, ends, factors, strict=True):
        disclosed.append([str(common[first]), str(common[end - 1]), float(factor)])
    return written, disclosed, float(differences.max())


def standing(
    prior: AdjustedHistory,
    observed: AdjustedHistory,
    tolerance: float,
    *,
    replaces: bool,
    actions: Iterable[date] = (),
) -> tuple[AdjustedHistory, AdjustedHistory, dict[str, Any]]:
    """The closes a refresh writes, the series it leaves, and what it discloses.

    A stored close observed again within the data rule's precision stands: a later observation
    does not rewrite a published session, so only the new sessions are written then. A
    back-adjustment is kept in the adjustment-factor form (`_adjustment`) by a full refresh;
    a rolling one cannot rescale the closes before its scope, so it asks for the full history.
    Otherwise a full refresh (`replaces`) leaves its own series and a rolling one the stored one
    updated. The disclosure carries `PRECISION_KEPT` and any `ADJUSTMENT_SEGMENTS`.
    """
    common, old_at, new_at = np.intersect1d(
        prior.sessions, observed.sessions, assume_unique=True, return_indices=True
    )
    old_closes, new_closes = prior.closes[old_at], observed.closes[new_at]
    new = observed.take(~np.isin(observed.sessions, common, assume_unique=True))
    if tolerance > 0.0 and len(common):
        largest = float(np.max(np.abs(new_closes - old_closes) / old_closes))
        if 0.0 < largest <= tolerance:
            return new, prior.overlay(new), {PRECISION_KEPT: largest}
    form = _adjustment(common, old_closes, new_closes, tolerance, set(actions))
    if form is not None and not replaces:
        raise ActionAuditScopeInsufficient("a back-adjustment reaches before the rolling scope")
    if form is not None:
        written = form[0].overlay(new)
        return (
            written,
            prior.overlay(written),
            {PRECISION_KEPT: form[2], ADJUSTMENT_SEGMENTS: form[1]},
        )
    return observed, (observed if replaces else prior.overlay(observed)), {}


def acted(actions: Iterable[CorporateActionEvent]) -> set[tuple[object, ...]]:
    """What each corporate action says, whoever observed it."""
    return {
        (a.effective_date, a.action_kind, a.cash_amount, a.new_shares_per_old_share)
        for a in actions
    }


def implied_factors(
    actions: Iterable[CorporateActionEvent],
    bars: AdjustedHistory,
    held: Iterable[CorporateActionEvent] = (),
) -> dict[date, float]:
    """Each cash dividend's implied adjustment factor, by its ex-date: one minus its amount (a
    day's dividends together) over the raw close of the session before it, where held. A day
    whose ``held`` dividend moved has the factor from the one to the other."""
    paid: dict[date, float] = {}
    for action in actions:
        if action.action_kind == "CASH_DIVIDEND" and action.cash_amount:
            paid[action.effective_date] = paid.get(action.effective_date, 0.0) + action.cash_amount
    factors = {}
    for day, amount in paid.items():
        at = int(np.searchsorted(bars.sessions, np.datetime64(day, "D")))
        if at:
            factors[day] = 1.0 - amount / float(bars.closes[at - 1])
    for day, carried in (implied_factors(held, bars) if held else {}).items():
        if carried != factors.get(day):
            factors[day] = factors.get(day, 1.0) / carried
    return factors


def tail_rescale(
    prior: AdjustedHistory,
    observed: AdjustedHistory,
    tolerance: float,
    implied: Mapping[date, float],
) -> float | None:
    """The factor a rolling refresh may apply to the whole stored series, or None.

    It is the back-adjustment (`_adjustment`) of the cash dividends dated after the last stored
    session, the series' only cut, whose factor equals theirs together (`implied`: for each,
    one minus its amount over the raw close before it) within `tolerance`. Every stored close is
    then that close times the factor, read from the store with no fetch; any other disagreement
    is no such rescale and keeps its full-history audit.
    """
    common, old_at, new_at = np.intersect1d(
        prior.sessions, observed.sessions, assume_unique=True, return_indices=True
    )
    # After the last stored session, not the last one the refresh shares: a bounded refresh of
    # an interior gap keeps the stored sessions beyond it, which this rescale would multiply.
    last = prior.sessions[-1] if len(common) else None
    after = {day for day in implied if np.datetime64(day, "D") > last} if last is not None else ()
    if not after:
        return None
    form = _adjustment(common, prior.closes[old_at], observed.closes[new_at], tolerance, set(after))
    if form is None or len(form[1]) != 1:
        return None
    factor = float(form[1][0][2])
    # A row that settled with its own dividend leaves two dates here, one of them stored already.
    explained = (math.prod(implied[day] for day in after), *(implied[day] for day in after))
    return factor if any(abs(factor / one - 1.0) <= tolerance for one in explained) else None


def rescaled(
    prior: AdjustedHistory, observed: AdjustedHistory, factor: float, tolerance: float
) -> tuple[AdjustedHistory, AdjustedHistory, dict[str, Any]]:
    """`standing`'s answer for a whole stored series rescaled by `factor` (`tail_rescale`):
    every stored close times the factor, then the refresh's new sessions."""
    new = observed.take(~np.isin(observed.sessions, prior.sessions, assume_unique=True))
    written = AdjustedHistory(prior.sessions, prior.closes * factor).overlay(new)
    _, old_at, new_at = np.intersect1d(
        prior.sessions, observed.sessions, assume_unique=True, return_indices=True
    )
    kept = float(np.max(np.abs(observed.closes[new_at] / (prior.closes[old_at] * factor) - 1.0)))
    segment = [str(prior.sessions[0]), str(prior.sessions[-1]), factor]
    return written, written, {PRECISION_KEPT: kept, ADJUSTMENT_SEGMENTS: [segment]}


def adjusted_stage(
    listing_id: str,
    provider: str,
    history: AdjustedHistory,
    observed_at: datetime,
) -> pa.Table:
    """These adjusted closes of the listing as columns to write, in session order; each row's
    payload hash is the engine's (``adjusted_close_observation_wire``, which ``sql_row_hashes``
    hashes)."""
    return pa.table(
        {
            "listing_id": pa.repeat(listing_id, len(history)),
            "provider": pa.repeat(provider, len(history)),
            "session_date": pa.array(history.sessions, pa.date32()),
            "adjusted_close": pa.array(history.closes, pa.float64()),
            "updated_at": pa.repeat(pa.scalar(observed_at, pa.timestamp("us")), len(history)),
        }
    )


def record_series_revisions(
    connection: Any, database: Path, revisions: Sequence[Any], observed_at: datetime
) -> bool:
    """Journal each adjusted-series receipt once and report whether any was new."""
    given = {revision.receipt_hash: revision for revision in revisions}
    if not given:
        return False
    named = "receipt_hash IN (SELECT unnest(?::VARCHAR[]))"
    with own_records.placed(connection, database, own_records.SERIES, named, [list(given)]) as held:
        known = connection.execute(f"SELECT receipt_hash FROM {held}").fetchnumpy()["receipt_hash"]
    new = [given[receipt] for receipt in given.keys() - set(known.tolist())]
    own_records.record(
        connection,
        own_records.SERIES,
        (
            {
                **{name: getattr(revision, name) for name in _SERIES_COLUMNS},
                "changed_return_sessions_json": json.dumps(
                    [item.isoformat() for item in revision.changed_return_sessions],
                    separators=(",", ":"),
                ),
                "observed_at": observed_at,
                "disclosed_json": json.dumps(revision.disclosed, sort_keys=True)
                if revision.disclosed
                else None,
            }
            for revision in sorted(new, key=lambda one: one.receipt_hash)
        ),
    )
    return bool(new)


_SERIES_COLUMNS: Final = (
    "receipt_hash", "listing_id", "provider", "prior_series_hash", "next_series_hash",
    "scope_start", "scope_end", "full_history", "changed_value_count", "session_set_changed",
    "uniform_rescale", "source_receipt_hash",
)  # fmt: skip
"""What a receipt and its row name alike."""


def closed_years(digests: Mapping[int, str], scope_end: date) -> dict[int, str]:
    """The digests of the years before `scope_end`'s, which a refresh renews as their facts."""
    return {year: digest for year, digest in digests.items() if year < scope_end.year}
