"""Name a value row by what it was worked out from.

A listing's factor values on one session are worked out from its own look-back and the market
reference's: stored bars, and the corporate actions effective by the session. Each session's
source is hashed once and a value row's digest folds the hashes of its look-back, so a history
built at once and the same history built day by day give the same digests, two lists share a
company's rows, and a changed source row moves the digests of the sessions that read it alone.

The prices as adjusted are never hashed. Their scale is set by the newest session of the build
that read them, so the same day's values differ in their last bits between two builds; the first
value written under a digest stands.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from datetime import date
from typing import TYPE_CHECKING, Any, Final, NamedTuple

import numpy as np

from alphalattice.kernel.identity import blake3_digest, integrity_blake3

if TYPE_CHECKING:
    from alphalattice.foundation.market_data_ops.publication.projection import DailyPriceBasis

BAR: Final = ("open_raw", "high_raw", "low_raw", "close_raw", "volume_raw")
"""A session's stored prices and volume, as a projected frame names them."""
REFERENCE_BAR: Final = ("close_raw",)
"""What a factor reads of the market reference's stored bar: a volume the provider corrects later
moves no value."""
SO_FAR: Final = ("price_adjustment_index", "share_count_index")
"""What a frame of prices as traded adds to a session: the products of every split up to it, those
long before its look-back included."""
ACTIONS: Final = ("cash_dividend", "new_shares_per_old_share")
"""What the actions effective on a session did."""
ANCHOR_MONTHS: Final = 13
"""The months a look-back reaches back at least, for the factors that read a month's first
session a year before the last month's."""
Window = tuple[date, date]
"""A look-back: its first session and the session whose values it gives."""


class ReadAs(NamedTuple):
    """How a build reads the sources its rows are named by."""

    basis: DailyPriceBasis
    """What the listing's stored prices are in."""
    reference_basis: DailyPriceBasis
    provider_series: bool
    """Whether the catalog reads the provider's own adjusted closes."""
    warmup: int
    """The sessions a look-back holds before its last, at least."""
    reference: str
    """The hash of the market reference's rows, which a worker keeps their folds under."""


class SourceRows(NamedTuple):
    """One listing's source by session, each session by its hash."""

    sessions: np.ndarray
    """The sessions in order, as ``datetime64[D]``: of a series aligned to a calendar, one with no
    bar included, since a look-back counts it."""
    hashes: np.ndarray
    """Each session's hash, a row of bytes."""
    opening: np.ndarray
    """Each session's hash as a look-back's first: without its actions, which change nothing
    after it and which a build that begins there does not read."""


def source_rows(
    frame: Mapping[str, Any],
    *,
    basis: DailyPriceBasis,
    provider_series: bool,
    bar: Sequence[str] = BAR,
) -> SourceRows:
    """Hash each session of a listing's projected frame once.

    Args:
        frame: The listing's projected input (``feature_source_frame``), by column.
        basis: What its stored prices are in: the same bars and split give other values in each.
        provider_series: Whether its adjusted closes are the provider's own series, which no
            stored bar or action tells.
        bar: The stored columns its values are worked out from.

    Returns:
        The listing's sessions and their hashes.
    """
    sessions = np.asarray(frame["session_date"], dtype="datetime64[D]")
    named = [*bar, *(name for name in SO_FAR if name in frame)]
    if provider_series:
        named.append("provider_adjusted_close")
    stored, actions = (
        np.column_stack([np.asarray(frame[name], dtype=np.float64) for name in names])
        for names in (named, ACTIONS)
    )
    for values in (stored, actions):
        values[np.isnan(values)] = np.nan  # one form of a value that is not there
    days = sessions.astype(np.int64)
    kind = np.full(len(days), basis == "unadjusted", dtype=np.int64)
    named_rows = []
    for parts in ((days, kind, stored, actions), (days, kind, stored)):
        rows = np.column_stack([part.view(np.uint8).reshape(len(days), -1) for part in parts])
        names = b"".join(integrity_blake3(row.tobytes()).digest() for row in rows)
        named_rows.append(np.frombuffer(names, dtype=np.uint8).reshape(len(days), -1))
    return SourceRows(sessions, *named_rows)


def windows(
    calendar: Sequence[date] | np.ndarray, targets: Sequence[date], *, warmup: int
) -> list[Window]:
    """Each target's look-back on a listing's `calendar`: its warm-up, or back to the first
    session of the thirteenth month before it where that is earlier."""
    sessions = np.asarray(calendar, dtype="datetime64[D]")
    days = np.asarray(targets, dtype="datetime64[D]")
    held = np.searchsorted(sessions, days)
    if (held == len(sessions)).any() or not np.array_equal(sessions[held], days):
        raise ValueError("feature.source_session_outside_calendar")
    anchors = np.searchsorted(
        sessions.astype("datetime64[M]"),
        days.astype("datetime64[M]") - np.timedelta64(ANCHOR_MONTHS, "M"),
    )
    starts = np.minimum(np.maximum(held - warmup, 0), anchors)
    return list(zip(sessions[starts].tolist(), days.tolist(), strict=True))


class LookBacks:
    """The folds of one listing's source over look-backs, each worked out once: a build's listings
    share most of the reference's."""

    def __init__(self, rows: SourceRows) -> None:
        """Take the listing's source."""
        self._rows = rows
        self._found: dict[Window, bytes] = {}

    def folds(self, asked: Iterable[Window]) -> list[bytes]:
        """Each look-back's hash, over the rows the listing has in it: a session the reference
        lacks is one its fold does not name."""
        rows, wanted = self._rows, list(asked)
        if new := [window for window in dict.fromkeys(wanted) if window not in self._found]:
            starts, ends = (
                np.asarray(list(days), dtype="datetime64[D]") for days in zip(*new, strict=True)
            )
            first = np.searchsorted(rows.sessions, starts)
            stop = np.searchsorted(rows.sessions, ends, side="right")
            for window, start, end in zip(new, first.tolist(), stop.tolist(), strict=True):
                fold = integrity_blake3(rows.opening[start : min(start + 1, end)].tobytes())
                fold.update(rows.hashes[start + 1 : end].tobytes())
                self._found[window] = fold.digest()
        return [self._found[window] for window in wanted]


def value_digest(part: str, stock: bytes, reference: bytes) -> str:
    """The digest of the value row one catalog part, by its hash, works out from the listing's
    look-back and the market reference's."""
    return blake3_digest(stock + reference + part.encode())


def partial_digest(digest: str, standing: str, factors: Iterable[str]) -> str:
    """The digest of a row of which `factors` alone were worked out from `digest`'s source and
    the others are as the row named `standing` holds them: no whole row's."""
    return blake3_digest("|".join((digest, standing, *sorted(factors))).encode())


def row_digests(
    part: str, stock: SourceRows, reference: LookBacks, targets: Sequence[date], *, warmup: int
) -> list[str]:
    """The digest of each target's value row of one catalog part, by its hash.

    Raises:
        ValueError: The listing's source has no such session.
    """
    asked = windows(stock.sessions, targets, warmup=warmup)
    both = zip(LookBacks(stock).folds(asked), reference.folds(asked), strict=True)
    return [value_digest(part, own, market) for own, market in both]


__all__ = [
    "ACTIONS",
    "REFERENCE_BAR",
    "LookBacks",
    "ReadAs",
    "SourceRows",
    "Window",
    "partial_digest",
    "row_digests",
    "source_rows",
    "value_digest",
    "windows",
]
