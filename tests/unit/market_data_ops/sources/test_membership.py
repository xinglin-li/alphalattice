"""Membership transitions as events, judged without a store."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

import exchange_calendars
import numpy as np
import pytest

from alphalattice.foundation.market_data_ops.sources.membership import (
    FORWARD_AS_OBSERVED,
    INITIAL_COHORT_BACKFILL,
    MembershipEpoch,
    MembershipEvent,
    MembershipSchedule,
    UniverseBootstrapRecord,
    journal_members,
    membership_effective_session,
    membership_events_for_transition,
    membership_identity,
    resolve_membership_schedule,
    standing_events,
    withdrawal_events,
)

TEST_SOURCE = "src/alphalattice/foundation/market_data_ops/sources/membership.py"
T0 = date(2026, 1, 5)
"""The first session a cohort is observed on; those before it are backfilled with that cohort."""
SESSIONS = tuple(
    day
    for day in (date(2025, 12, 29) + timedelta(days=offset) for offset in range(21))
    if day.weekday() < 5 and day != date(2026, 1, 1)
)
COHORT = UniverseBootstrapRecord(
    market_profile_id="p",
    t0_session=T0,
    history_start=SESSIONS[0],
    cohort_listing_ids=("A", "B", "C"),
    cohort_hash="",
    source_observed_at=datetime(2026, 1, 5, 22, tzinfo=UTC),
    admitted_at=datetime(2026, 1, 5, 22, tzinfo=UTC),
    derivation="FIRST_QUALIFIED_PUBLICATION",
    manifest_revision="1" * 64,
    candidate_manifest_hash="2" * 64,
    qualification_policy_hash="3" * 64,
    feature_input_policy_hash="4" * 64,
    panel_snapshot_hash="5" * 64,
)


def _change(before: str, after: str, effective: date, sequence: int = 1) -> MembershipEvent:
    """The one event between two sets of one-letter listings, from a session on."""
    at = datetime.combine(effective, datetime.min.time(), tzinfo=UTC)
    [event] = membership_events_for_transition(
        market_profile_id="p",
        current_listing_ids=tuple(before),
        next_listing_ids=tuple(after),
        effective_session=effective,
        observed_at=at,
        decided_at=at,
        authority="test",
        reference_hash="e" * 64,
        manifest_revision="6" * 64,
        first_sequence=sequence,
    )
    return event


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


@pytest.mark.proves("market_data_ops.a_membership_journal_replays_to_dated_intervals")
def test_journal_replay_keeps_earlier_intervals_and_their_identities() -> None:
    """Journal replay keeps earlier intervals and their identities."""

    entry = SESSIONS[SESSIONS.index(T0) + 1]
    exit_session = SESSIONS[SESSIONS.index(T0) + 3]
    re_entry = SESSIONS[SESSIONS.index(T0) + 5]
    events = (
        _change("ABC", "ABCD", entry),
        _change("ABCD", "ACD", exit_session, 2),
        _change("ACD", "ABCD", re_entry, 3),
    )
    schedule = resolve_membership_schedule(
        sessions=SESSIONS, bootstrap=COHORT, events=events, fallback_listing_ids=()
    )
    before_t0 = [session for session in SESSIONS if session < T0]
    for session in before_t0:
        assert schedule.members(session) == ("A", "B", "C")
        assert schedule.basis(session) == INITIAL_COHORT_BACKFILL
    assert schedule.basis(T0) == FORWARD_AS_OBSERVED
    assert schedule.members(T0) == ("A", "B", "C")
    assert schedule.members(entry) == ("A", "B", "C", "D")
    assert schedule.members(exit_session) == ("A", "C", "D")
    assert schedule.members(re_entry) == ("A", "B", "C", "D")
    assert [epoch.listing_ids for epoch in schedule.epochs] == [
        ("A", "B", "C"),
        ("A", "B", "C", "D"),
        ("A", "C", "D"),
        ("A", "B", "C", "D"),
    ]
    assert schedule.union == ("A", "B", "C", "D")
    assert schedule.row_count() == sum(len(schedule.members(s)) for s in SESSIONS)

    # A future event changes no earlier session's computational identity.
    shorter = resolve_membership_schedule(
        sessions=SESSIONS, bootstrap=COHORT, events=events[:1], fallback_listing_ids=()
    )
    for session in SESSIONS:
        if session < exit_session:
            assert schedule.epoch(session).membership_hash == shorter.epoch(session).membership_hash
    assert schedule.epochs[0].membership_hash == membership_identity(("A", "B", "C"))

    # Membership needs the bootstrap first; a workspace still building its
    # cohort holds the manifest under construction on every session.
    building = resolve_membership_schedule(
        sessions=SESSIONS, bootstrap=None, events=(), fallback_listing_ids=("C", "A")
    )
    assert building.epochs[0].listing_ids == ("A", "C")
    assert {item.basis for item in building.basis_ranges} == {INITIAL_COHORT_BACKFILL}
    with pytest.raises(ValueError, match="before the bootstrap"):
        resolve_membership_schedule(
            sessions=SESSIONS,
            bootstrap=COHORT,
            events=(_change("ABC", "ABCD", SESSIONS[0]),),
            fallback_listing_ids=(),
        )
    with pytest.raises(ValueError, match="already present"):
        resolve_membership_schedule(
            sessions=SESSIONS,
            bootstrap=COHORT,
            events=(_change("BC", "ABC", entry),),
            fallback_listing_ids=(),
        )


@pytest.mark.proves("market_data_ops.a_cancelled_updates_list_change_is_taken_back")
def test_an_unpublished_updates_changes_are_taken_back_once_and_no_others() -> None:
    """The journal only grows: each change is answered by its opposite, and every reading passes
    over both, so the list is as it was on every session. A second cancel finds nothing, another
    update's change stands, and the listing may enter again."""
    entry, later = (SESSIONS[SESSIONS.index(T0) + n] for n in (1, 5))
    kept = _change("ABC", "ABCE", T0)
    kept = replace(kept, manifest_revision="7" * 64, event_hash="")
    exit_, entered = _change("ABCE", "ACE", entry, 2), _change("ACE", "ACDE", entry, 3)
    cancelled = datetime.combine(entry, datetime.min.time(), tzinfo=UTC) + timedelta(hours=2)
    events = (kept, exit_, entered)

    own = {exit_.event_hash, entered.event_hash}
    taken = withdrawal_events(events, recorded=own, observed_at=cancelled)

    assert [(e.sequence, e.kind, e.listing_id) for e in taken] == [
        (4, "EXIT", "D"),
        (5, "ENTRY", "B"),
    ]
    assert [e.reference_hash for e in taken] == [entered.event_hash, exit_.event_hash]
    journal = (*events, *taken)
    assert standing_events(journal) == (kept,)
    assert withdrawal_events(journal, recorded=own, observed_at=cancelled) == ()
    before, after = (
        resolve_membership_schedule(
            sessions=SESSIONS, bootstrap=COHORT, events=e, fallback_listing_ids=()
        )
        for e in ((kept,), journal)
    )
    assert after == before  # its sequence too, which a Panel's identity holds
    again = _change("ABCE", "ABCDE", later, 6)
    assert journal_members(COHORT, (*journal, again)) == ("A", "B", "C", "D", "E")
    # The same list may come back: a published update let D in, another took it out again, and the
    # one cancelled let it in anew under the very manifest the first had.
    published = _change("ABCE", "ABCDE", entry, 2), _change("ABCDE", "ABCE", entry, 3)
    last = _change("ABCE", "ABCDE", later, 4)
    assert last.manifest_revision == published[0].manifest_revision
    journal = (kept, *published, last)
    [only] = withdrawal_events(journal, recorded={last.event_hash}, observed_at=cancelled)
    assert only.reference_hash == last.event_hash
    assert standing_events((*journal, only)) == (kept, *published)
