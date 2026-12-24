"""Safe Data Operations projection of provider-adjusted return semantics."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from datetime import date, datetime

import duckdb
import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from alphalattice.capabilities.domain_contracts.bounded_memo import stage_digest
from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.capabilities.domain_contracts.sealing import seal_payload_digest
from alphalattice.control.workspace_runtime.artifacts import ADJUSTED_RETURN_CHAIN, ArtifactResolver
from alphalattice.foundation.market_data_ops.storage.duckdb import (
    MarketDataRepository,
    ProviderAdjustedSeriesRevision,
    _utc_naive,
)
from alphalattice.kernel.identity import BLAKE3_PATTERN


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


class AdjustedReturnSemanticDelta(BaseModel):
    """Describe one listing's adjusted-return semantic change."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    listing_id: str
    changed_return_sessions: tuple[date, ...]
    session_set_changed: bool
    uniform_rescale: bool
    semantic_hash: str = Field(pattern=BLAKE3_PATTERN)


class AdjustedReturnSemanticRevision(BaseModel):
    """Bind ordered adjusted-return deltas to one chain identity."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    cursor: int = Field(ge=0)
    chain_hash: str = Field(pattern=BLAKE3_PATTERN)
    deltas: tuple[AdjustedReturnSemanticDelta, ...]


def build_adjusted_return_semantic_revision(
    ledger: tuple[ProviderAdjustedSeriesRevision, ...],
    *,
    published: AdjustedReturnSemanticRevision | None = None,
) -> AdjustedReturnSemanticRevision:
    """Build a content-addressed chain without exposing mutable rows downstream.

    The published revision's deltas stay its prefix, as its readers bound them. The deltas past
    it are chained by their content, by listing and then session: the ledger orders one
    observation's rows by receipt hashes that bind the observation clock, so the same day
    observed twice would otherwise chain to two identities. Readers merge a listing's deltas
    whatever their order.
    """
    deltas: list[AdjustedReturnSemanticDelta] = []
    for value in ledger:
        identity = {
            "listing_id": value.listing_id,
            "changed_return_sessions": value.changed_return_sessions,
            "session_set_changed": value.session_set_changed,
            "uniform_rescale": value.uniform_rescale,
        }
        deltas.append(
            AdjustedReturnSemanticDelta(
                **identity,
                semantic_hash=seal_payload_digest("semantic_hash", identity, digest=canonical_hash),
            )
        )
    kept = (
        len(deltas) >= published.cursor
        and tuple(value.semantic_hash for value in deltas[: published.cursor])
        == tuple(value.semantic_hash for value in published.deltas)
        if published is not None
        else False
    )
    prefix = deltas[: published.cursor] if kept and published is not None else []
    frozen = (
        *prefix,
        *sorted(
            deltas[len(prefix) :],
            key=lambda value: (
                value.listing_id,
                value.changed_return_sessions,
                value.session_set_changed,
                value.uniform_rescale,
            ),
        ),
    )
    return AdjustedReturnSemanticRevision(
        cursor=len(frozen),
        chain_hash=stage_digest(
            (ADJUSTED_RETURN_CHAIN, tuple(value.semantic_hash for value in frozen)),
            [value.semantic_hash for value in frozen],
            canonical_hash,
        ),
        deltas=frozen,
    )


class AdjustedReturnSemanticRevisionPublisher:
    """The only adapter that turns the mutable ledger into a safe projection."""

    def __init__(self, *, store: MarketDataRepository, resolver: ArtifactResolver) -> None:
        """Bind the market-data ledger and its publication resolver.

        Args:
            store: Owner of provider-adjusted semantic revisions.
            resolver: Owner of the current immutable projection.

        """
        self.store = store
        self.resolver = resolver

    def refresh(self) -> AdjustedReturnSemanticRevision:
        """Publish the current semantic ledger as an immutable revision."""
        try:
            previous = self.resolver.read_adjusted_return_semantic_revision_head()
        except FileNotFoundError:
            previous = None
        published = (
            AdjustedReturnSemanticRevision.model_validate(previous[0])
            if previous is not None
            else None
        )
        revision = build_adjusted_return_semantic_revision(
            self.store.provider_adjusted_semantic_ledger(), published=published
        )
        self.resolver.publish_adjusted_return_semantic_revision(
            payload=revision.model_dump(mode="json"),
            chain_hash=revision.chain_hash,
            previous=previous,
        )
        return revision

    def load(self) -> AdjustedReturnSemanticRevision:
        """Load and validate the current published semantic revision."""
        return AdjustedReturnSemanticRevision.model_validate(
            self.resolver.load_current_adjusted_return_semantic_revision()
        )

    def load_or_backfill(self) -> AdjustedReturnSemanticRevision:
        """Load the current revision or publish one if none exists."""
        try:
            return self.load()
        except FileNotFoundError:
            return self.refresh()


__all__ = [
    "AdjustedReturnSemanticDelta",
    "AdjustedReturnSemanticRevision",
    "AdjustedReturnSemanticRevisionPublisher",
    "build_adjusted_return_semantic_revision",
]
