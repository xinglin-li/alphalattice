"""A split-adjusting provider's rebase of a listing's stored bars, kept as factors.

CRSP keeps prices as they traded and a cumulative adjustment factor (CFACPR, CFACSHR) that its
readers apply. A provider that reports a split rescales every earlier bar of the listing, each
re-rounded; the store instead keeps each stored bar times the split's factors and records one
row a split. The kept history and the frozen observations, whose bytes the rescale would
otherwise rewrite, keep theirs and apply the same factors, in the same order, when read: a
rebased value is the same float wherever it is read.
"""

from __future__ import annotations

import math
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime
from itertools import chain
from typing import Any, Final

import numpy as np
import numpy.typing as npt
import pyarrow as pa
import pyarrow.compute as pc

from alphalattice.foundation.market_data_ops.sources.contracts import (
    CorporateActionEvent,
    RawDailyBar,
)
from alphalattice.kernel import storage
from alphalattice.kernel.identity import canonical_hash

PRICES = ("open", "high", "low", "close")
"""The bar fields a rebase scales by its price factor; volume takes its volume factor."""
_RAW_VALUES = (*PRICES, "volume")
_BarValues = tuple[float, float, float, float, int]
HALF = 0.5
"""A share count is rounded half away from zero, as the provider rounds it: floor(x + HALF)."""
RAW_REBASES = "raw_rebases"
"""The rebases a refresh kept, as its change document and the Goal disclose them."""
_REBASE_VALUES_MAX_ROWS: Final = 32
"""Use one parameterized VALUES statement through the measured small-set bound."""


_RECEIPT = (
    "listing_id", "provider", "ex_date", "first_session", "last_session", "price_factor",
    "volume_factor", "largest_difference", "observed_at",
)  # fmt: skip
"""What a rebase's receipt binds."""


@dataclass(frozen=True)
class RawBarRebase:
    """One split's rebase of a listing's stored bars before its ex-date."""

    listing_id: str
    provider: str
    ex_date: date
    first_session: date
    last_session: date
    price_factor: float
    """One over the new shares per old share: a stored price times it."""
    volume_factor: float
    """The new shares per old share: a stored volume times it, rounded."""
    largest_difference: float
    """The largest relative difference from the provider's re-sent bars."""
    observed_at: datetime

    @property
    def receipt_hash(self) -> str:
        """Its identity, of each field it records.

        The fields are declared by name, so a new field is a new identity by intent.
        """
        declared = {name: getattr(self, name) for name in _RECEIPT}
        return canonical_hash(declared)

    def price(self, value: float) -> float:
        """A stored price after it."""
        return value * self.price_factor

    def volume(self, value: float) -> float:
        """A stored volume after it, rounded half away from zero as the provider rounds."""
        return math.floor(value * self.volume_factor + HALF)


def disclosure(rebase: RawBarRebase) -> dict[str, Any]:
    """A rebase as it is disclosed: its split, the sessions it scaled and its factors."""
    return {
        "ex_date": rebase.ex_date.isoformat(),
        "first_session": rebase.first_session.isoformat(),
        "last_session": rebase.last_session.isoformat(),
        "price_factor": rebase.price_factor,
        "volume_factor": rebase.volume_factor,
        "largest_difference": rebase.largest_difference,
        "receipt_hash": rebase.receipt_hash,
    }


def _rescaled(values: _BarValues, rebases: Iterable[RawBarRebase]) -> _BarValues:
    for rebase in rebases:
        open_price, high, low, close, volume = values
        values = (
            rebase.price(open_price),
            rebase.price(high),
            rebase.price(low),
            rebase.price(close),
            int(rebase.volume(volume)),
        )
    return values


def _difference(observed: RawDailyBar, expected: _BarValues) -> float:
    *prices, volume = expected
    price_differences = [
        abs(getattr(observed, name) / value - 1.0)
        for name, value in zip(PRICES, prices, strict=True)
    ]
    return float(max(*price_differences, abs(observed.volume - volume) / max(volume, 1)))


def _agrees(observed: RawDailyBar, expected: _BarValues, agreement: tuple[float, float]) -> bool:
    """Whether each field is within the rule's agreement: relative, then absolute near zero."""
    return all(
        abs(getattr(observed, n) - value) <= agreement[1] + agreement[0] * abs(value)
        for n, value in zip(_RAW_VALUES, expected, strict=True)
    )


def last_bar_per_session(bars: pa.Table) -> pa.Table:
    """Keep the last value in each same-session run, as the maintenance session map did."""
    sessions = bars["session_date"]
    if len(sessions) <= 1:
        return bars
    before_next = pc.not_equal(sessions.slice(0, len(sessions) - 1), sessions.slice(1))
    if pc.all(before_next).as_py():
        return bars
    return bars.filter(pa.chunked_array([*before_next.chunks, pa.array([True])]))


def _overlap(
    stored: pa.Table, observed: Sequence[RawDailyBar]
) -> Iterable[tuple[RawDailyBar, str, str, _BarValues]]:
    """Gather only the stored values that match the provider's rows."""
    sessions = stored["session_date"]
    dates = pa.array([bar.session_date for bar in observed], type=sessions.type)
    indices = pc.index_in(dates, value_set=sessions)
    fields = ("listing_id", "provider", *_RAW_VALUES)
    taken = stored.select(fields).take(pc.drop_null(indices))
    positions = pc.indices_nonzero(pc.is_valid(indices)).to_numpy()
    matched = (observed[position] for position in positions)
    columns = (taken[field].to_numpy().tolist() for field in fields)
    for bar, listing, provider, opening, high, low, close, volume in zip(
        matched, *columns, strict=True
    ):
        yield bar, listing, provider, (opening, high, low, close, volume)


def standing(
    stored: pa.Table,
    observed: Sequence[RawDailyBar],
    ex_dates: Collection[date],
    agreement: tuple[float, float],
) -> tuple[RawDailyBar, ...]:
    """The observed bars, a stored one before a known split's ex-date standing for its resend.

    A provider re-rounds the rescale it reported before, so a resent bar within the rule's
    agreement of the stored one is that bar, not a correction; one past it is as observed.
    """
    if not ex_dates or agreement[0] <= 0.0:
        return tuple(observed)
    last = max(ex_dates)
    reused = {
        bar.session_date: RawDailyBar(listing, provider, bar.session_date, *before)
        for bar, listing, provider, before in _overlap(
            stored, [bar for bar in observed if bar.session_date < last]
        )
        if _agrees(bar, before, agreement)
    }
    return tuple(reused.get(bar.session_date, bar) for bar in observed)


def _of(
    stored: pa.Table, splits: Sequence[CorporateActionEvent], observed_at: datetime
) -> tuple[RawBarRebase, ...]:
    """Each split's rebase of the stored bars before it, in session order."""
    sessions = stored["session_date"].to_numpy()
    listing_id = stored["listing_id"][0].as_py()
    provider = stored["provider"][0].as_py()
    first = sessions.item(0)
    ordered = sorted(splits, key=lambda item: item.effective_date)
    cutoffs = np.array([split.effective_date for split in ordered], dtype=sessions.dtype)
    ends = sessions.searchsorted(cutoffs)
    return tuple(
        RawBarRebase(
            listing_id,
            provider,
            split.effective_date,
            first,
            sessions.item(end - 1),
            1.0 / float(split.new_shares_per_old_share or 1.0),
            float(split.new_shares_per_old_share or 1.0),
            0.0,
            observed_at,
        )
        for split, end in zip(ordered, ends, strict=True)
        if end
    )


def recognize(
    stored: pa.Table,
    observed: Sequence[RawDailyBar],
    splits: Sequence[CorporateActionEvent],
    agreement: tuple[float, float],
    observed_at: datetime,
) -> tuple[tuple[RawDailyBar, ...], tuple[RawBarRebase, ...], bool] | None:
    """The bars to write, the rebases and whether they cover the stored history, if one is.

    `splits` are the newly reported splits. Every observed bar before a split's ex-date must be
    the stored one times the factors of the splits after it, applied in session order, within
    the rule's rebase `agreement`; the bars from the last ex-date on must be as stored. The
    rebases cover the stored history when every stored session before the last ex-date was
    observed. None otherwise: a correction no split explains restates as before.

    Any ratio is kept. A power of two scales prices and volumes exactly in binary; any other
    can flip a tie or a rounded volume in a Feature, which the Feature engine's early cutoff
    finds and rebuilds, cell by cell.
    """
    if agreement[0] <= 0.0 or not splits or not stored.num_rows:
        return None
    if observed_at.tzinfo is not None:  # as the store keeps it, so its receipt reads back
        observed_at = observed_at.astimezone(UTC).replace(tzinfo=None)
    rebases = _of(stored, splits, observed_at)
    prior = last_bar_per_session(stored)
    reused: dict[date, RawDailyBar] = {}
    largest = 0.0
    for bar, listing, provider, before in _overlap(prior, observed):
        expected = _rescaled(before, (r for r in rebases if r.ex_date > bar.session_date))
        largest = max(largest, _difference(bar, expected))
        if not _agrees(bar, expected, agreement):
            return None
        if expected != before:
            reused[bar.session_date] = RawDailyBar(listing, provider, bar.session_date, *expected)
    if not reused:
        return None
    bars = tuple(reused.get(bar.session_date, bar) for bar in observed)
    last = max(r.ex_date for r in rebases)
    sessions = stored["session_date"]
    seen = pa.array([bar.session_date for bar in observed], type=sessions.type)
    previous = pc.filter(sessions, pc.less(sessions, last))
    whole = pc.all(pc.is_in(previous, value_set=seen), min_count=0).as_py()
    return bars, tuple(replace(r, largest_difference=largest) for r in rebases), whole


def apply(
    columns: Mapping[str, npt.NDArray[np.float64]],
    rows: slice,
    column: int,
    price_factor: float,
    volume_factor: float,
) -> None:
    """Scale one listing's rows of these OHLCV arrays as the store scaled its bars.

    `columns` maps each bar field to its sessions by listings array, scaled in place.
    """
    for name in PRICES:
        columns[name][rows, column] = columns[name][rows, column] * price_factor
    columns["volume"][rows, column] = np.floor(
        columns["volume"][rows, column] * volume_factor + HALF
    )


def record(connection: Any, rebases: Iterable[RawBarRebase], ingestion_id: str) -> None:
    """Keep each rebase, once by its receipt, with the ingestion that wrote it."""
    _record_rows(connection, ((item, ingestion_id) for item in rebases))


def declare_rebases(connection: Any) -> None:
    """Declare the receipts of prices brought to another basis.

    Args:
        connection: Writable connection to the workspace's market store.
    """
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS raw_bar_rebase (
            receipt_hash VARCHAR PRIMARY KEY, listing_id VARCHAR NOT NULL,
            provider VARCHAR NOT NULL, ex_date DATE NOT NULL, first_session DATE NOT NULL,
            last_session DATE NOT NULL, price_factor DOUBLE NOT NULL,
            volume_factor DOUBLE NOT NULL, largest_difference DOUBLE NOT NULL,
            observed_at TIMESTAMP NOT NULL, ingestion_id VARCHAR NOT NULL
        )
        """
    )


def _record_rows(connection: Any, rebases: Iterable[tuple[RawBarRebase, str]]) -> None:
    rows: dict[str, tuple[Any, ...]] = {}
    for rebase, ingestion_id in rebases:
        receipt = rebase.receipt_hash
        if receipt not in rows:
            rows[receipt] = (
                receipt,
                *(getattr(rebase, name) for name in _RECEIPT),
                ingestion_id,
            )
    if not rows:
        return
    declare_rebases(connection)
    if len(rows) <= _REBASE_VALUES_MAX_ROWS:
        values = ", ".join(["(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"] * len(rows))
        connection.execute(
            f"INSERT INTO raw_bar_rebase VALUES {values} ON CONFLICT DO NOTHING",
            list(chain.from_iterable(rows.values())),
        ).complete()
        return
    names = ("receipt_hash", *_RECEIPT, "ingestion_id")
    types = (
        pa.string(),
        pa.string(),
        pa.string(),
        pa.date32(),
        pa.date32(),
        pa.date32(),
        pa.float64(),
        pa.float64(),
        pa.float64(),
        pa.timestamp("us"),
        pa.string(),
    )
    columns = dict(zip(names, zip(*rows.values(), strict=True), strict=True))
    observed = columns.pop("observed_at")
    naive = [value if value.utcoffset() is None else None for value in observed]
    aware = [value if local is None else None for value, local in zip(observed, naive, strict=True)]
    batch = pa.table(
        {
            **{
                name: pa.array(columns[name], type=kind)
                for name, kind in zip(names, types, strict=True)
                if name != "observed_at"
            },
            "observed_at": pa.array(naive, type=pa.timestamp("us")),
            "observed_with_zone": pa.array(aware, type=pa.timestamp("us", tz="UTC")),
        }
    )
    connection.register("raw_bar_rebase_rows", batch)
    try:
        payload = ", ".join(name for name in columns if name != "ingestion_id")
        connection.execute(
            f"INSERT INTO raw_bar_rebase SELECT {payload},"
            " coalesce(observed_at, CAST(observed_with_zone AS TIMESTAMP)), ingestion_id"
            " FROM raw_bar_rebase_rows ON CONFLICT DO NOTHING"
        ).complete()
    finally:
        connection.unregister("raw_bar_rebase_rows")


def unrebased(
    connection: Any,
    changed: str,
    writes: Iterable[tuple[int, Sequence[RawBarRebase], str]],
) -> tuple[str, list[list[int] | list[date]]]:
    """Record each write's rebases and filter its covered sessions in SQL."""
    items: list[int] = []
    starts: list[date] = []
    ends: list[date] = []
    receipts = []
    for item, rebases, ingestion_id in writes:
        for rebase in rebases:
            receipts.append((rebase, ingestion_id))
            items.append(item)
            starts.append(rebase.first_session)
            ends.append(rebase.last_session)
    if not items:
        return changed, []
    _record_rows(connection, receipts)
    return (
        f"""
        SELECT changed.* FROM ({changed}) AS changed
        ANTI JOIN (
            SELECT unnest(?::BIGINT[]) AS item, unnest(?::DATE[]) AS first_session,
                   unnest(?::DATE[]) AS last_session
        ) AS rebased
          ON changed.item = rebased.item
         AND changed.session_date BETWEEN rebased.first_session AND rebased.last_session
        """,
        [items, starts, ends],
    )


def watermark(connection: Any, listing_ids: Sequence[str]) -> dict[str, Any]:
    """These listings' rebases in a source watermark: none while there are none, so it holds."""
    rebases = recorded(connection, listing_ids)
    return {RAW_REBASES: [item.receipt_hash for item in rebases]} if rebases else {}


def rebase_disclosure(rebases: Sequence[RawBarRebase]) -> dict[str, Any]:
    """Rebases as a change document discloses them: none while there are none."""
    return {RAW_REBASES: [disclosure(item) for item in rebases]} if rebases else {}


def rebase_changes(
    corrected: Sequence[date], rebases: Sequence[RawBarRebase], stored: pa.ChunkedArray
) -> list[date]:
    """A refresh's changed stored sessions: a rebased one is its rebase's, not a change.

    A split's rebase changes no stored return before its ex-date, so its change is the ex-date
    where it is stored: the windows that read across it.
    """
    if not rebases:
        return sorted(set(corrected))
    covered = {s for s in corrected if any(r.first_session <= s <= r.last_session for r in rebases)}
    ex_dates = pa.array([r.ex_date for r in rebases], type=stored.type)
    present = pc.indices_nonzero(pc.is_in(ex_dates, value_set=stored)).to_numpy()
    observed_ex_dates = {rebases[position].ex_date for position in present}
    return sorted((set(corrected) - covered) | observed_ex_dates)


def ex_date_deltas(
    connection: Any, manifest: Any, after: datetime, through: date
) -> list[tuple[Any, ...]]:
    """A manifest's rebases recorded after `after`, each a raw change at its ex-date.

    A rebase writes no correction per session, so a reader of the corrections since a point
    learns of the split, and of the windows across its ex-date, from its row.
    """
    listings, provider = [item.listing_id for item in manifest.listings], manifest.profile.provider
    return [
        (r.listing_id, r.ex_date, r.receipt_hash, r.receipt_hash, r.observed_at)
        for r in recorded(connection, listings, provider=provider, after=after, through=through)
    ]


def recorded(
    connection: Any,
    listing_ids: Sequence[str],
    ingested: str = "",
    *,
    provider: str | None = None,
    after: datetime | None = None,
    through: date | None = None,
) -> tuple[RawBarRebase, ...]:
    """These listings' rebases in the order the store applied them: observed, then by ex-date.

    With `ingested`, only those an ingestion id beginning so wrote: a maintenance cycle's own,
    which a restart after the bars' commit reads back to disclose. Provider and date bounds
    select the rebases that contribute to a manifest's semantic deltas.
    """
    if (
        storage.first(
            connection.execute("SELECT 1 FROM duckdb_tables() WHERE table_name = 'raw_bar_rebase'")
        )
        is None
    ):
        return ()
    rows = connection.execute(
        """
        SELECT listing_id, provider, ex_date, first_session, last_session, price_factor,
               volume_factor, largest_difference, observed_at
        FROM raw_bar_rebase
        WHERE listing_id IN (SELECT unnest(?)) AND starts_with(ingestion_id, ?)
          AND (? IS NULL OR provider = ?)
          AND (? IS NULL OR observed_at > ?)
          AND (? IS NULL OR ex_date <= ?)
        ORDER BY observed_at, ex_date, listing_id
        """,
        [list(listing_ids), ingested, provider, provider, after, after, through, through],
    ).fetchall()
    return tuple(RawBarRebase(*row) for row in rows)
