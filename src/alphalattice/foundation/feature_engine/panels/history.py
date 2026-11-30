"""Model-eligible history boundary derived from authoritative Panel availability."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING

from alphalattice.foundation.feature_engine.contracts import canonical_hash

if TYPE_CHECKING:
    import pyarrow as pa


@dataclass(frozen=True)
class FeaturePanelHistoryEligibility:
    """Record the first fully available session and its warmup history."""

    panel_history_start: date
    model_eligible_history_start: date
    warmup_session_count: int
    observed_session_count: int
    factor_count: int
    eligibility_hash: str

    def safe_summary(self) -> dict[str, object]:
        """Return the eligibility dates and counts for a public summary."""
        return {
            "panel_history_start": self.panel_history_start.isoformat(),
            "model_eligible_history_start": self.model_eligible_history_start.isoformat(),
            "warmup_session_count": self.warmup_session_count,
            "observed_session_count": self.observed_session_count,
            "factor_count": self.factor_count,
            "eligibility_hash": self.eligibility_hash,
        }


def _history_from_columns(
    availability: pa.Table, factor_ids: tuple[str, ...]
) -> tuple[date, date, int, int]:
    """Count usable cells in each session after proving each session/factor key is unique."""
    import numpy as np  # lazy: group the encoded session keys
    import pyarrow as pa  # lazy: the stored availability is columnar here
    import pyarrow.compute as pc  # lazy: evaluate status and coverage as columns

    if not availability.num_rows:
        raise ValueError("feature panel eligibility has no admitted sessions")
    scoped = availability.select(["session_date", "factor_id", "status", "coverage"])
    factor_positions = pc.index_in(scoped["factor_id"], value_set=pa.array(factor_ids))
    if factor_positions.null_count:
        expected = pc.is_valid(factor_positions)
        scoped = scoped.filter(expected)
        factor_positions = pc.filter(factor_positions, expected)
        if not scoped.num_rows:
            raise ValueError("feature panel eligibility has no admitted sessions")
    dates = pc.cast(scoped["session_date"], pa.date32())
    if dates.null_count:
        raise ValueError("feature panel eligibility session date is missing")
    sessions, days = np.unique(dates.to_numpy(), return_inverse=True)
    keys = days * len(factor_ids) + factor_positions.to_numpy()
    if np.unique(keys).size != keys.size:
        raise ValueError("feature panel eligibility contains duplicate availability")
    usable = pc.fill_null(
        pc.and_(pc.equal(scoped["status"], "available"), pc.greater(scoped["coverage"], 0.0)),
        False,
    ).to_numpy(zero_copy_only=False)
    counts = np.bincount(days[usable], minlength=len(sessions))
    complete = np.flatnonzero(counts == len(factor_ids))
    if not len(complete):
        raise ValueError("feature panel has no model-eligible complete-factor session")
    index = int(complete[0])
    return sessions[0].item(), sessions[index].item(), index, len(sessions)


def derive_feature_panel_history_eligibility(
    availability: pa.Table,
    *,
    factor_ids: tuple[str, ...],
) -> FeaturePanelHistoryEligibility:
    """Return the first session with a usable value surface for every factor."""
    if not factor_ids or len(set(factor_ids)) != len(factor_ids):
        raise ValueError("feature panel eligibility factor axis is invalid")
    panel_history_start, first, warmup_session_count, observed_session_count = (
        _history_from_columns(availability, factor_ids)
    )
    factor_count = len(factor_ids)
    values = {
        "panel_history_start": panel_history_start,
        "model_eligible_history_start": first,
        "warmup_session_count": warmup_session_count,
        "observed_session_count": observed_session_count,
        "factor_count": factor_count,
    }
    return FeaturePanelHistoryEligibility(
        panel_history_start=panel_history_start,
        model_eligible_history_start=first,
        warmup_session_count=warmup_session_count,
        observed_session_count=observed_session_count,
        factor_count=factor_count,
        eligibility_hash=canonical_hash(values),
    )


__all__ = [
    "FeaturePanelHistoryEligibility",
    "derive_feature_panel_history_eligibility",
]
