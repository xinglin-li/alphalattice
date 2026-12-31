"""A change of a stock list, from its source's reading until it is in force."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from alphalattice.foundation.data_layer import history
from alphalattice.foundation.data_layer.history_runtime import workspace_on_log
from alphalattice.foundation.market_data_ops.storage.list_changes import (
    Change,
    ListChanges,
    Reading,
    Waiting,
)

TEST_SOURCE = "src/alphalattice/foundation/market_data_ops/storage/list_changes.py"
pytestmark = pytest.mark.proves("market_data_ops.a_change_of_a_list_is_told_from_reading_to_force")


@pytest.fixture
def record() -> dict[str, int]:
    """The hour the workspace's own record of its list bears, by market."""
    return {}


@pytest.fixture
def changes(tmp_path: Path, record: dict[str, int]) -> Iterator[ListChanges]:
    """The changes of the lists of a workspace, on a log of its own."""
    history.open_history("w", "w", tmp_path / "w", root=tmp_path / "data")
    workspace_on_log(tmp_path / "w", "w", "w", tmp_path / "data")
    yield ListChanges("w", changed=lambda: dict(record))
    history.close_history()


def approved(changes: ListChanges, name: str, *, at_us: int, prior: str | None = "r0") -> str:
    changes.propose(
        name,
        market_profile="us",
        prior_revision=prior,
        fingerprint="members",
        additions=("NEW",),
        removals=(),
        renamed=(("OLD", "SAME"),),
        at_us=at_us,
    )
    changes.approve(name, {"by": "the person"}, at_us=at_us)
    return name


def stands(changes: ListChanges, name: str) -> Change:
    found = changes.one(name)
    assert found is not None
    return found


def test_a_change_goes_from_its_proposal_into_force(
    changes: ListChanges, record: dict[str, int]
) -> None:
    name = approved(changes, "first", at_us=1)
    assert stands(changes, name).lifecycle == "ONBOARDING_IN_PROGRESS"
    said = changes.said(name)
    assert (said.additions, said.removals, said.renamed) == (("NEW",), (), (("OLD", "SAME"),))
    assert said.approved_by == {"by": "the person"}

    record["us"] = changes.go(name, "ACTIVATED", "r1", at_us=5)
    changes.came(name)
    change = stands(changes, name)
    assert (change.lifecycle, change.next_revision, change.activated_us) == ("ACTIVATED", "r1", 5)
    assert change.going_us is None and changes.in_force("us") == [change]
    for refused in (
        lambda: changes.approve(name, None, at_us=6),
        lambda: changes.go(name, "ACTIVATED", "r2", at_us=6),
        lambda: changes.go("unknown", "ACTIVATED", "r2", at_us=6),
    ):
        with pytest.raises(ValueError, match=r"cannot be approved|not ready|does not exist"):
            refused()
    assert stands(changes, name) == change


def test_the_next_change_says_what_a_stop_left_unsaid(
    changes: ListChanges, record: dict[str, int]
) -> None:
    """The first came into force and was never said to; the second stopped before the record moved,
    and goes into force later. Their hours are apart though both were asked for at one."""
    first, second = approved(changes, "first", at_us=1), approved(changes, "second", at_us=2)
    record["us"] = changes.go(first, "ACTIVATED", "r1", at_us=5)
    assert stands(changes, first).activated_us == 5 and stands(changes, first).going_us == 5
    before = ListChanges("w", 4, changes.changed)
    assert before.in_force("us") == []  # a copy frozen before it knows of none

    assert changes.go(second, "ACTIVATED", "r2", at_us=5) == 6
    assert stands(changes, first).going_us is None
    assert [one.change_id for one in changes.in_force("us")] == [first]
    record["us"] = changes.go(second, "ACTIVATED", "r2", at_us=9)
    changes.came(second)
    assert [one.change_id for one in changes.in_force("us")] == [second, first]


def test_a_step_refused_beside_a_change_leaves_it_where_it_was(changes: ListChanges) -> None:
    name = approved(changes, "first", at_us=1)

    def refuse(_change: Change, _at_us: int) -> None:
        raise ValueError("no")

    before = stands(changes, name)
    with pytest.raises(ValueError, match="no"):
        changes.go(name, "ACTIVATED", "r1", at_us=5, beside=refuse)
    assert stands(changes, name) == before


def test_a_list_waits_in_place_of_the_one_before_until_none_does(changes: ListChanges) -> None:
    first = Waiting({"candidates": [{"symbol": "NEW"}]}, ("2026-07-31",), False)
    settled = first._replace(read_on=("2026-07-31", "2026-08-03"), settled=True)
    other = settled._replace(document={"candidates": []})
    changes.keep_waiting("us", None, at_us=1)
    for at, waiting in enumerate((first, settled, settled, other), start=2):
        changes.keep_waiting("us", waiting, at_us=at)
        assert changes.waiting("us") == waiting
    changes.keep_waiting("us", None, at_us=9)
    assert changes.waiting("us") is None
    told = changes._read(
        "SELECT type, t.seq IS NOT NULL FROM event LEFT JOIN event_text t USING (seq)"
        " WHERE workspace_id = ?1 AND subject_kind = 'list_waiting' ORDER BY seq"
    )
    kept = "list_waiting.kept"  # the list itself is told once, however long it waits
    assert [tuple(row) for row in told] == [
        *((kept, 1), (kept, 0), (kept, 1)),
        ("list_waiting.ended", 0),
    ]


def test_a_reading_is_told_once_and_the_last_ones_are_given(changes: ListChanges) -> None:
    first = Reading("a", 1, None, "members", "page", "2026-08-03")
    second = Reading("b", 3, 1, "members", "page", "2026-08-05")
    for one in (first, second, second):
        changes.read("us", one)
    assert changes.readings("us", 9) == [second, first]
    assert changes.readings("us", 1) == [second]
    assert ListChanges("w", 2).readings("us", 9) == [first]
