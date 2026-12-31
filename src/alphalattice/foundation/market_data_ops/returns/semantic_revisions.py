"""Which sessions of a listing's returns a change of its stored rows moved."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from datetime import date, datetime

import duckdb
import numpy as np

from alphalattice.foundation.market_data_ops.storage.duckdb import (
    _utc_naive,
)


def set_change_explained(
    changed: Iterable[date], through: date, held: Callable[[date], bool] = lambda _: True
) -> bool:
    """Whether a session outside a listing's own history explains its session-set change.

    A changed session on or before ``through`` that the listing ``held`` is a value revision of
    its history (a late dividend back-adjusts it); one after ``through``, or one it did not
    hold, changed the set. A change no such session explains is not admitted.
    """
    return any(day > through or not held(day) for day in changed)


def moved_returns(
    connection: duckdb.DuckDBPyConnection,
    observed_after: Mapping[str, datetime],
    *,
    provider: str,
    through: date,
) -> dict[str, tuple[date, ...]]:
    """The sessions whose dividend-adjusted return the stored rows moved, by listing.

    A corrected bar moves its own return and the next session's; a changed action moves the
    return of the first session it reaches. The provider's adjusted series is never read.

    Args:
        connection: A connection to the workspace's market rows.
        observed_after: Each listing's last consumed observation.
        provider: The listings' provider.
        through: The last session asked for.

    Returns:
        Each listing something moved, with its sessions in order.
    """
    rows = connection.execute(
        """
        WITH anchor AS (
            SELECT unnest($1::VARCHAR[]) AS listing_id,
                   unnest($2::TIMESTAMP[]) AS observed_after
        ), revised AS (
            SELECT r.listing_id, r.session_date AS day, true AS bar
            FROM bar_revision AS r JOIN anchor USING (listing_id)
            WHERE r.provider = $3 AND r.observed_at > anchor.observed_after
            UNION
            SELECT r.listing_id, r.effective_date, false
            FROM corporate_action_revision AS r JOIN anchor USING (listing_id)
            WHERE r.provider = $3 AND r.observed_at > anchor.observed_after
        ), reached AS (
            SELECT listing_id, day FROM revised WHERE bar
            UNION
            SELECT revised.listing_id, min(held.session_date)
            FROM revised JOIN raw_daily_bar_current AS held
              ON held.listing_id = revised.listing_id AND held.provider = $3
             AND (held.session_date > revised.day
                  OR (NOT revised.bar AND held.session_date = revised.day))
            GROUP BY revised.listing_id, revised.day, revised.bar
        )
        SELECT listing_id, day FROM reached WHERE day <= $4 ORDER BY listing_id, day
        """,
        [
            list(observed_after),
            [_utc_naive(value) for value in observed_after.values()],
            provider,
            through,
        ],
    ).fetchnumpy()
    listings, first = np.unique(rows["listing_id"], return_index=True)
    days = np.split(rows["day"].astype("datetime64[D]"), first[1:])
    return {
        str(listing): tuple(moved.tolist())
        for listing, moved in zip(listings, days, strict=len(listings) > 0)
    }


__all__ = [
    "moved_returns",
    "set_change_explained",
]
