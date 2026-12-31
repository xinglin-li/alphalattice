"""Prove which factor rows each listing reads over a prefix, its closed years apart.

The scope's proof (`FeatureStateRepository.feature_source_prefix_proofs`) is of every listing at
once, so any restatement moves it for each. A reader of the kept
score-input history compares these per-listing proofs to rebuild only the listings whose own
values moved.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import date
from typing import TYPE_CHECKING

import numpy as np
import pyarrow as pa

from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.foundation.feature_engine.storage.value_store import text_bytes
from alphalattice.kernel.identity import integrity_blake3, tagged_blake3

if TYPE_CHECKING:
    from alphalattice.foundation.feature_engine.storage.repositories import (
        FeatureStateRepository,
    )


def feature_source_listing_proofs(
    feature: FeatureStateRepository,
    *,
    listing_ids: Sequence[str],
    catalog_hash: str,
    start: date,
    ends: Sequence[date],
    factor_ids: Sequence[str],
    closed: Sequence[str] = (),
) -> tuple[tuple[dict[str, str], ...], tuple[str, ...]]:
    """The factor rows each listing reads from ``start`` to each cutoff, and in its closed years.

    The proof (``FeatureSourceListingProofV3``) binds the listing, the cutoff, the selection,
    the digest of its rows before the cutoffs' calendar year (its closed years) and the sessions
    and digests of its rows in that year; a restatement of one listing moves its own proof only.
    A caller that proved the closed years unchanged passes the digests it holds and only the open
    year is read.

    Args:
        feature: The workspace's Feature store.
        listing_ids: Nonempty unique listing scope, normalized to sorted order.
        catalog_hash: Exact installed computing catalog.
        start: First included session.
        ends: Nonempty requested cutoff sequence, in one calendar year when ``closed`` is given.
        factor_ids: Nonempty unique stored factor selection, normalized to sorted order.
        closed: The scope's closed-year digests, in its sorted order, proved unchanged.

    Returns:
        Each cutoff's proof of every listing in the requested cutoff order, and the closed-year
        digests in the scope's sorted order.

    Raises:
        ValueError: The request or selected catalog factors are invalid.
    """
    scope, factors, cutoffs = tuple(sorted(listing_ids)), tuple(sorted(factor_ids)), tuple(ends)
    if not scope or not factors or not cutoffs or any(start > end for end in cutoffs):
        raise ValueError("feature.source_prefix_request_invalid")
    if not set(factors) <= set(feature._feature_factor_ids(catalog_hash)):
        raise ValueError("feature row projection contains an unknown factor")
    opening = date(max(cutoffs).year, 1, 1)
    if closed and (len(closed) != len(scope) or min(cutoffs) < opening):
        raise ValueError("feature.source_prefix_request_invalid")
    since = max(start, opening) if closed else start
    rows = feature.values.listing_rows(catalog_hash, scope, (since, max(cutoffs)))
    digests = text_bytes(rows.column("input_digest"))
    said = {
        "kind": "FeatureSourceListingProofV3",
        "catalog_hash": catalog_hash,
        "start": start,
        "factor_ids": factors,
    }
    return _proofs(rows, lambda first, last: (digests[first:last],), said, scope, cutoffs, closed)


def feature_value_listing_proofs(
    feature: FeatureStateRepository,
    *,
    listing_ids: Sequence[str],
    catalog_hash: str,
    start: date,
    end: date,
    factor_ids: Sequence[str],
) -> dict[str, str]:
    """Each listing's proof as a history kept before 0.3.4 holds it: of the values and null flags
    of its rows (``FeatureSourceListingProofV2``), so such a history is taken up as it stands. Its
    arguments are `feature_source_listing_proofs`', for one cutoff."""
    scope, factors = tuple(sorted(listing_ids)), tuple(sorted(factor_ids))
    with feature._feature_row_query(
        listing_ids=scope,
        catalog_hash=catalog_hash,
        start=start,
        end=end,
        factor_ids=factors,
        _order_rows=False,
    ) as query:
        if query is None:
            return {}
        rows = query.order("listing_id, session_date").to_arrow_table()
    columns: list[np.ndarray] = []
    for name in factors:
        values = rows.column(name)
        columns += [
            np.ascontiguousarray(values.fill_null(0.0).to_numpy()),
            np.ascontiguousarray(values.is_null().to_numpy()),
        ]
    said = {
        "kind": "FeatureSourceListingProofV2",
        "catalog_hash": catalog_hash,
        "start": start,
        "factor_ids": factors,
    }
    ((proofs,), _) = _proofs(
        rows,
        lambda first, last: (one[first:last].tobytes() for one in columns),
        said,
        scope,
        (end,),
        (),
    )
    return proofs


def _proofs(
    rows: pa.Table,
    told: Callable[[int, int], Iterable[bytes | memoryview]],
    said: Mapping[str, object],
    scope: Sequence[str],
    cutoffs: Sequence[date],
    closed: Sequence[str],
) -> tuple[tuple[dict[str, str], ...], tuple[str, ...]]:
    """Each cutoff's proof of every listing of rows in listing and session order, of what `told`
    gives of a run of them, and the closed years' digests."""
    ids = rows.column("listing_id").to_numpy(zero_copy_only=False)
    days = rows.column("session_date").to_numpy(zero_copy_only=False).astype("datetime64[D]")
    keys = np.asarray(scope, dtype=object)
    bounds: list[int] = np.asarray(np.searchsorted(ids, keys, side="left"), np.int64).tolist()
    stops: list[int] = np.asarray(np.searchsorted(ids, keys, side="right"), np.int64).tolist()

    def digest(first: int, last: int) -> str:
        rows_hash = integrity_blake3(days[first:last].astype(np.int64).tobytes())
        for part in told(first, last):
            rows_hash.update(part)
        return tagged_blake3(rows_hash)

    def split(year: int) -> list[int]:
        first_day = np.datetime64(date(year, 1, 1), "D")
        return [
            first + int(np.searchsorted(days[first:stop], first_day))
            for first, stop in zip(bounds, stops, strict=True)
        ]

    # Each cutoff's closed years end at its own year; a year's digests are computed once.
    years = {end.year: split(end.year) for end in cutoffs}
    priors = {
        year: tuple(closed)
        or tuple(digest(first, cut) for first, cut in zip(bounds, cuts, strict=True))
        for year, cuts in years.items()
    }
    proofs: list[dict[str, str]] = []
    for end in cutoffs:
        bound, cuts = np.datetime64(end, "D"), years[end.year]
        proofs.append(
            {
                listing: str(
                    canonical_hash(
                        {
                            **said,
                            "listing_id": listing,
                            "end": end,
                            "closed": prior,
                            "rows": digest(
                                cut, cut + int(np.searchsorted(days[cut:stop], bound, "right"))
                            ),
                        }
                    )
                )
                for listing, prior, cut, stop in zip(
                    scope, priors[end.year], cuts, stops, strict=True
                )
            }
        )
    return tuple(proofs), priors[max(cutoffs).year]
