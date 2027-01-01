"""Whether a change of a list that a stop left on its way into force is in force."""

from __future__ import annotations

import pytest

from alphalattice.foundation.market_data_ops.storage.list_changes import Change, as_it_stands

TEST_SOURCE = "src/alphalattice/foundation/market_data_ops/storage/list_changes.py"
pytestmark = pytest.mark.proves("market_data_ops.a_change_of_a_list_is_in_force_or_not")
ON_ITS_WAY = Change(
    *("change", "us", "before", None, "members", 1, 0, "ONBOARDING_IN_PROGRESS", 1, 2, None),
    *(7, "ACTIVATED", "after"),
)


@pytest.mark.parametrize(
    ("changed", "stands"),
    [
        pytest.param({"us": 7}, ("ACTIVATED", "after", 7), id="the-record-bears-its-hour"),
        pytest.param({"us": 6}, ("ONBOARDING_IN_PROGRESS", None, None), id="the-one-before-it"),
        pytest.param({"eu": 7}, ("ONBOARDING_IN_PROGRESS", None, None), id="another-market's"),
        pytest.param({}, ("ONBOARDING_IN_PROGRESS", None, None), id="no-record-yet"),
    ],
)
def test_the_workspaces_record_says_whether_it_moved(
    changed: dict[str, int], stands: tuple[object, ...]
) -> None:
    found = as_it_stands(ON_ITS_WAY, changed)
    assert (found.lifecycle, found.next_revision, found.activated_us) == stands


def test_a_change_that_was_said_to_be_in_force_asks_no_record() -> None:
    said = ON_ITS_WAY._replace(
        lifecycle="ACTIVATED", next_revision="after", activated_us=7, going_us=None
    )
    assert as_it_stands(said, {"us": 9}) is said
