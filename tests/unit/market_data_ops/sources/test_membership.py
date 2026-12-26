"""Membership transitions as events, judged without a store."""

from __future__ import annotations

from datetime import UTC, date, datetime

import exchange_calendars
import numpy as np
import pytest

from alphalattice.foundation.market_data_ops.sources.membership import (
    MembershipEpoch,
    MembershipSchedule,
    membership_effective_session,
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


@pytest.mark.proves("market_data_ops.membership_takes_its_observation_close_and_deadline")
@pytest.mark.parametrize(
    ("observed", "decided", "expected"),
    [
        ("2026-09-04T19:00:00+00:00", "2026-09-05T12:00:00+00:00", "2026-09-04"),
        ("2026-09-04T21:00:00+00:00", "2026-09-04T22:00:00+00:00", "2026-09-08"),
        ("2026-11-27T17:59:00+00:00", "2026-11-27T20:00:00+00:00", "2026-11-27"),
        ("2026-11-27T18:01:00+00:00", "2026-11-27T20:00:00+00:00", "2026-11-30"),
    ],
)
def test_membership_clock_uses_observation_close_and_decision_deadline(
    observed: str, decided: str, expected: str
) -> None:
    assert membership_effective_session(
        observed_at=datetime.fromisoformat(observed),
        decided_at=datetime.fromisoformat(decided),
        not_before=date(2026, 1, 1),  # A historical catch-up target grants no earlier knowledge.
    ) == date.fromisoformat(expected)


@pytest.mark.proves("market_data_ops.membership_takes_its_observation_close_and_deadline")
@pytest.mark.parametrize(
    ("public_day", "accepted_at", "first_session"),
    [
        ("2026-11-27", "2026-11-27T17:59:00+00:00", "2026-11-27"),
        ("2026-11-27", "2026-11-27T18:01:00+00:00", "2026-11-30"),
        ("2026-11-27", None, "2026-11-30"),
        ("2026-11-28", "2026-11-28T16:00:00+00:00", "2026-11-30"),
        ("2026-12-31", None, "2027-01-04"),
        ("1994-03-07", None, "1994-03-08"),
    ],
)
def test_filing_membership_starts_when_its_filing_is_public(
    public_day: str, accepted_at: str | None, first_session: str
) -> None:
    """Filing dates without a time take the next formation, even on an early close."""
    from alphalattice.foundation.market_data_ops.sources.filings import filing_membership_clock

    day = date.fromisoformat(public_day)
    default = exchange_calendars.exchange_calendar.GLOBAL_DEFAULT_START.date()
    assert (day < default) == (day.year == 1994)  # the owner holds a day the library's omits
    assert filing_membership_clock(
        day,
        None if accepted_at is None else datetime.fromisoformat(accepted_at),
    )[1] == date.fromisoformat(first_session)
