"""Bounded numerical readback for an admitted tradability lineage."""

from __future__ import annotations

from datetime import date

import pyarrow as pa
import pyarrow.compute as pc

from alphalattice.capabilities.domain_contracts.spans import spanned

from .contracts import (
    HistoricalDecisionTradabilitySurface,
    HistoricalExecutionAvailabilitySurface,
    TradabilitySurfaceChunk,
)
from .surface import (
    TradabilityArtifactStore,
    TradabilityMatrices,
    ordered_tradability_rows,
    tradability_matrix_values,
)


@spanned("read", "tradability")
def read_tradability_matrices(
    *,
    store: TradabilityArtifactStore,
    decision: HistoricalDecisionTradabilitySurface,
    execution: HistoricalExecutionAvailabilitySurface,
    sessions: tuple[date, ...],
    listings: tuple[str, ...],
) -> TradabilityMatrices:
    """Read an exact rectangular slice without opening a workspace database."""
    if (
        not sessions
        or not listings
        or sessions != tuple(sorted(set(sessions)))
        or listings != tuple(sorted(set(listings)))
        or any(value not in decision.formation_sessions for value in sessions)
        or any(value not in decision.ordered_listing_ids for value in listings)
        or decision.formation_sessions != execution.formation_sessions
        or decision.ordered_listing_ids != execution.ordered_listing_ids
    ):
        raise ValueError("data_tradability.public_readback_axis_invalid")
    requested_sessions = set(sessions)

    def tables_for(
        chunks: tuple[TradabilitySurfaceChunk, ...],
    ) -> list[pa.Table]:
        selected = [
            chunk for chunk in chunks if requested_sessions.intersection(chunk.formation_sessions)
        ]
        return [store.read_chunk(chunk) for chunk in selected]

    decision_table = pa.concat_tables(tables_for(decision.chunks)).filter(
        pc.is_in(
            pc.field("formation_session"),
            value_set=pa.array(sessions, type=pa.date32()),
        )
        & pc.is_in(pc.field("listing_id"), value_set=pa.array(listings, type=pa.string()))
    )
    execution_table = pa.concat_tables(tables_for(execution.chunks)).filter(
        pc.is_in(
            pc.field("formation_session"),
            value_set=pa.array(sessions, type=pa.date32()),
        )
        & pc.is_in(pc.field("listing_id"), value_set=pa.array(listings, type=pa.string()))
    )
    decision_table = ordered_tradability_rows(
        decision_table,
        sessions=sessions,
        listings=listings,
        kind="decision",
    )
    execution_table = ordered_tradability_rows(
        execution_table,
        sessions=sessions,
        listings=listings,
        kind="execution",
    )
    return tradability_matrix_values(
        decision_table, execution_table, (len(sessions), len(listings))
    )


__all__ = ["read_tradability_matrices"]
