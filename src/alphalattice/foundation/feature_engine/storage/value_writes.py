"""A build's factor rows as the lake takes them: its value rows, and the receipts of what it read.

A build hands over a write a listing and span of sessions, in the frame its worker computed.
`batch` makes of them one table of value rows a catalog part and one row of receipts a write
(`lake_values.publish`). Nothing is compared with what stands: a row is named by its sources, so
the lake itself takes the rows it has.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date
from typing import TYPE_CHECKING, Any, Final

import numpy as np
import pyarrow as pa

from alphalattice.foundation.data_layer.chain import canonical
from alphalattice.foundation.feature_engine.panels.materialization_identity import (
    feature_materialization_coverage,
    feature_materialization_receipt_hash,
)
from alphalattice.foundation.feature_engine.storage.contracts import FeatureMaterializationWrite
from alphalattice.foundation.feature_engine.storage.lake_values import RECEIPTS, PartRows
from alphalattice.foundation.market_data_ops.storage.world import world_listing

if TYPE_CHECKING:
    import pandas as pd

_FACT: Final = ("session_date", "factor_id", "reason")


def batch(
    writes: Sequence[FeatureMaterializationWrite], factors: Mapping[str, Sequence[str]]
) -> tuple[list[PartRows], pa.Table]:
    """The value rows and the receipts of a build's writes.

    Args:
        writes: A build's writes, each of one listing and one catalog part, no session of a
            part's listing in two of them.
        factors: Each part's factors by its hash.

    Returns:
        The rows by part, and the receipts in the order of the writes.

    Raises:
        ValueError: A write has no row, no identity a row, or a fact outside its own rows.
    """
    by_part: dict[str, list[FeatureMaterializationWrite]] = {}
    for write in writes:
        by_part.setdefault(write.catalog_hash, []).append(write)
    parts = [
        PartRows(part, pa.concat_tables([_rows(write, factors[part]) for write in held]))
        for part, held in by_part.items()
    ]
    told: set[str] = set()
    receipts = [_receipt(write, factors[write.catalog_hash], told) for write in writes]
    return parts, pa.Table.from_pylist(receipts, RECEIPTS)


def _rows(write: FeatureMaterializationWrite, factors: Sequence[str]) -> pa.Table:
    """A write's value rows, a missing value a NaN as its worker computed it."""
    names = write.row_identities
    if not len(names) or len(names) != len(write.rows):
        raise ValueError("a factor row needs one identity, and a write at least one row")
    values = write.rows.loc[:, list(factors)].to_numpy(np.float64)
    columns: dict[str, Any] = {
        "listing_id": pa.repeat(world_listing(write.listing_id), len(names)),
        "session_date": pa.array([name.session_date for name in names], pa.date32()),
        "input_digest": [name.input_digest for name in names],
        "row_hash": [name.row_hash for name in names],
        "cutoff_set_hash": [name.cutoff_set_hash for name in names],
    }
    for at, factor in enumerate(factors):
        columns[factor] = pa.array(values[:, at], pa.float64())
    return pa.table(columns)


def _receipt(
    write: FeatureMaterializationWrite, factors: Sequence[str], told: set[str]
) -> dict[str, Any]:
    """What a write read, as `RECEIPTS` keeps it; `told` holds the cutoff sets the body has."""
    names = write.row_identities
    days = [name.session_date for name in names]
    worked = sorted(set(factors if write.factor_ids is None else write.factor_ids))
    window = write.source_window
    coverage = feature_materialization_coverage(
        rows=len(days),
        factor_count=len(factors),
        rebuilt_factor_count=len(worked),
        ineligible_count=len(write.ineligibility),
        source_window=None if window is None else window.to_payload(),
    )
    named = {
        "listing_id": write.listing_id,
        "raw_input_hash": write.raw_input_hash,
        "action_set_hash": write.action_set_hash_value,
        "market_reference_revision": write.market_reference_revision,
        "idempotency_key": write.idempotency_key,
    }
    first, last = min(days), max(days)
    receipt = feature_materialization_receipt_hash(
        **named,
        range_start=first,
        range_end=last,
        catalog_hash=write.catalog_hash,
        coverage=coverage,
    )
    cutoffs = {
        name.cutoff_set_hash: name.canonical_cutoffs
        for name in names
        if name.cutoff_set_hash not in told
    }
    told.update(cutoffs)
    return {
        "part": write.catalog_hash,
        "first_session": first,
        "last_session": last,
        "receipt_hash": receipt,
        "coverage": canonical(coverage).decode(),
        "factor_ids": None if worked == sorted(factors) else worked,
        "cutoffs": [
            {"cutoff_set_hash": digest, "input_cutoffs_json": text}
            for digest, text in cutoffs.items()
        ],
        "ineligible": ineligible_spans(write.ineligibility, sorted(days), worked),
        **named,
    }


def ineligible_spans(
    facts: pd.DataFrame, sessions: Sequence[date], factors: Sequence[str]
) -> list[dict[str, Any]]:
    """The spans of sessions in which a factor had no value for one reason, from a fact a session:
    a span goes on while the session is the next of `sessions`.

    Args:
        facts: A row a session and factor without a value: `session_date`, `factor_id` and
            `reason`.
        sessions: The sessions the facts are of, in order.
        factors: The factors they are of.

    Raises:
        ValueError: A fact is of another session or factor.
    """
    if not len(facts):
        return []
    days, names, reasons = (facts[name].to_numpy() for name in _FACT)
    axis = np.asarray(sessions, dtype="datetime64[D]")
    days = days.astype("datetime64[D]")
    at = np.searchsorted(axis, days)
    if (at == len(axis)).any() or (axis[np.minimum(at, len(axis) - 1)] != days).any():
        raise ValueError("feature ineligibility is outside rebuilt range")
    held = {name: rank for rank, name in enumerate(factors)}
    if not set(names) <= held.keys():
        raise ValueError("feature ineligibility is outside rebuilt factor scope")
    ranks = np.fromiter((held[name] for name in names), np.int64, len(names))
    order = np.lexsort((at, ranks))
    at, ranks, reasons = at[order], ranks[order], reasons[order]
    follows = (np.diff(ranks) == 0) & (np.diff(at) == 1) & (reasons[1:] == reasons[:-1])
    starts = [0, *(np.flatnonzero(~follows) + 1).tolist()]
    return [
        {
            "factor_id": factors[ranks[start]],
            "reason": str(reasons[start]),
            "first_session": sessions[at[start]],
            "last_session": sessions[at[end - 1]],
        }
        for start, end in zip(starts, [*starts[1:], len(at)], strict=True)
    ]


__all__ = ["batch", "ineligible_spans"]
