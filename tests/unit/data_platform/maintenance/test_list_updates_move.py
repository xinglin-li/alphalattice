"""What of an older store's updates and receipts has to be the same on the log."""

from __future__ import annotations

import pytest

from alphalattice.control.data_platform.maintenance.list_updates_move import UPDATES
from alphalattice.foundation.data_layer.told_move import Step

TEST_SOURCE = "src/alphalattice/control/data_platform/maintenance/list_updates_move.py"
pytestmark = pytest.mark.proves("data_platform.what_the_log_has_of_an_older_store_stands")
AUDIT, PUBLISHED = "action_audit.received", "data_update.received"


def step(kind: str, hour: int, hash_: str = "a") -> Step:
    """A receipt seen at an hour."""
    return Step(kind, hour, {"listing_id": "l"}, f'{{"hash":"{hash_}","observed_at":{hour}}}')


@pytest.mark.parametrize(
    ("one", "other", "same"),
    [
        (step(AUDIT, 1), step(AUDIT, 2), True),
        (step(AUDIT, 1), step(AUDIT, 1, "b"), False),
        (step(PUBLISHED, 1), step(PUBLISHED, 1), True),
        (step(PUBLISHED, 1), step(PUBLISHED, 2), False),
    ],
    ids=["an-audit-seen-again", "another-audit", "one-day", "a-day-published-at-another-hour"],
)
def test_only_an_audit_is_the_same_at_another_hour(one: Step, other: Step, same: bool) -> None:
    assert (UPDATES.says(one) == UPDATES.says(other)) is same


def test_only_an_update_that_had_not_ended_is_a_state_it_stood_in() -> None:
    kinds = ["maintenance.moved", "maintenance.settled", "maintenance.noted", PUBLISHED]
    assert [UPDATES.stood(step(kind, 1), ()) for kind in kinds] == [True, False, False, False]


def test_an_audit_comes_after_the_one_it_names() -> None:
    """The first of a chain names none; no other receipt follows one."""
    after = step(AUDIT, 1)._replace(attrs={"previous_receipt_hash": "b"})
    assert (UPDATES.follows(after), UPDATES.follows(step(AUDIT, 1))) == ("b", None)
