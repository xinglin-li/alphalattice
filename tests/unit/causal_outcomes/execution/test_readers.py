"""A preparation's source prefix proofs, joined from one encoding, are the contract's own hashes."""

from datetime import UTC, date, datetime, timedelta

import pytest

from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.foundation.causal_outcomes.execution.contracts import (
    CapturedMarketBar,
    CausalExecutionSchedulePoint,
    LocalQAOutcomePreparationSourcePrefix,
)
from alphalattice.foundation.causal_outcomes.execution.methods import build_one_session_recipe
from alphalattice.foundation.causal_outcomes.execution.readers import (
    local_qa_source_prefix_hashes,
)
from alphalattice.foundation.market_data_ops.sources.contracts import CorporateActionEvent

TEST_SOURCE = "src/alphalattice/foundation/causal_outcomes/execution/readers.py"
DAYS = tuple(date(2026, 9, 1) + timedelta(days=offset) for offset in range(7))
LISTINGS = ("A", "B")


def _point(sequence: int) -> CausalExecutionSchedulePoint:
    formation, entry, end = DAYS[sequence - 1], DAYS[sequence], DAYS[sequence + 1]
    return CausalExecutionSchedulePoint(
        sequence=sequence,
        formation_session=formation,
        formation_close_at=datetime(formation.year, formation.month, formation.day, 20, tzinfo=UTC),
        entry_session=entry,
        entry_open_at=datetime(entry.year, entry.month, entry.day, 13, 30, tzinfo=UTC),
        holding_end_session=end,
        holding_end_open_at=datetime(end.year, end.month, end.day, 13, 30, tzinfo=UTC),
        actual_session_span=2,
    )


@pytest.mark.proves("causal_outcomes.a_prefix_proof_at_each_cutoff_is_the_contracts_hash")
def test_each_cutoffs_prefix_proof_is_its_own_contract_hash() -> None:
    """regression: the kept head's cutoff and the read's are hashed from one encoding of the
    widest prefix, each bounded as its own contract bounds it, an action between them included."""
    schedule = tuple(_point(sequence) for sequence in range(1, 6))
    bars = tuple(
        CapturedMarketBar(
            listing, "synthetic", day, 10.0, 11.0, 9.0, float("nan") if index == 3 else 10.5, 100
        )
        for index, day in enumerate(DAYS)
        for listing in LISTINGS
    )
    actions = (
        CorporateActionEvent("A", "synthetic", DAYS[1], "CASH_DIVIDEND", cash_amount=0.25),
        CorporateActionEvent("B", "synthetic", DAYS[4], "CASH_DIVIDEND", cash_amount=0.5),
    )
    recipe = build_one_session_recipe().recipe_hash

    def contract_hash(cutoff: date) -> str:
        prefix = LocalQAOutcomePreparationSourcePrefix(
            through=cutoff,
            listing_ids=LISTINGS,
            recipe_hash=recipe,
            schedule=tuple(v for v in schedule if v.formation_session <= cutoff),
            bars=tuple(v for v in bars if v.session_date <= cutoff),
            actions=tuple(v for v in actions if v.effective_date <= cutoff),
        )
        return canonical_hash(prefix.model_dump(mode="json"))

    for cutoffs in ((DAYS[3],), (DAYS[2], DAYS[5]), (DAYS[0], DAYS[3])):
        assert local_qa_source_prefix_hashes(
            cutoffs=cutoffs,
            listing_ids=LISTINGS,
            schedule=schedule,
            observations=bars,
            actions=actions,
            recipe_hash=recipe,
        ) == tuple(contract_hash(cutoff) for cutoff in cutoffs)
