"""Membership transitions as events, judged without a store."""

from __future__ import annotations

from datetime import UTC, date, datetime

import numpy as np
import pytest

from alphalattice.foundation.market_data_ops.sources.membership import (
    MembershipEpoch,
    MembershipSchedule,
    membership_events_for_transition,
)

TEST_SOURCE = "src/alphalattice/foundation/market_data_ops/sources/membership.py"


@pytest.mark.proves("market_data_ops.a_membership_transition_is_its_exits_then_entries")
def test_transition_events_are_the_exits_then_entries_between_two_sets() -> None:
    events = membership_events_for_transition(
        market_profile_id="p",
        current_listing_ids=("A", "B", "C"),
        next_listing_ids=("A", "C", "D", "E"),
        effective_session=date(2026, 1, 5),
        observed_at=datetime(2026, 1, 8, 22, tzinfo=UTC),
        decided_at=datetime(2026, 1, 8, 22, tzinfo=UTC),
        authority="feature_input_gateway",
        reference_hash="7" * 64,
        manifest_revision="8" * 64,
        first_sequence=4,
    )
    assert [(item.sequence, item.listing_id, item.kind) for item in events] == [
        (4, "B", "EXIT"),
        (5, "D", "ENTRY"),
        (6, "E", "ENTRY"),
    ]

    sessions = tuple(date(2026, 1, day) for day in (2, 5, 6, 8, 9))
    positions = {"C": 0, "B": 1, "A": 2}
    for ranges in (
        ((2, 9, ("A", "C")),),
        ((1, 5, ("A",)), (6, 7, ()), (8, 10, ("B", "C"))),
        ((8, 9, ("B",)), (2, 6, ("C", "A"))),
    ):
        schedule = MembershipSchedule(
            sessions,
            tuple(
                MembershipEpoch(date(2026, 1, first), date(2026, 1, last), members)
                for first, last, members in ranges
            ),
            (),
            None,
            0,
            tuple(positions),
        )
        expected = np.array(
            [[listing in schedule.members(day) for listing in positions] for day in sessions],
            dtype=bool,
        )
        indexed = np.zeros_like(expected)
        for rows, columns in schedule.epoch_columns(positions):
            indexed[rows, columns] = True
        assert np.array_equal(indexed, expected)
