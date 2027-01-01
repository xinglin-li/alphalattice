"""A workspace's goals on the log: one write of each thing, and every read of it.

integration: the store writes the Host's log and the private store, which no unit test may open.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from typing import Any
from uuid import UUID, uuid4

import pytest

from alphalattice.control.product_host.publication import goals
from alphalattice.control.product_host.publication.goals import GoalStore
from alphalattice.foundation.data_layer.history_runtime import held
from alphalattice.interface.local_application.goals import Goal, GoalDeclaration, GoalSession
from tests._support.goal_stores import goal_store
from tests.portfolio_strategy_lab.goal_support import DECLARATION, NOW

TEST_SOURCE = "src/alphalattice/control/product_host/publication/goals.py"
pytestmark = pytest.mark.proves("product_host.a_goals_record_is_written_once_and_whole")
GOAL = UUID(int=1)


def _sealed(prior: Goal | None = None, reason: str = "Opened.", **said: Any) -> Goal:
    """The goal's first revision, or its next one."""
    held = {"goal_id": GOAL, "workspace_id": "workspace", "submitted_by": "HUMAN", "revision": 1}
    held |= {"intent_registered_at": NOW, "declaration": GoalDeclaration(**DECLARATION)}
    if prior is not None:
        held |= {"revision": prior.revision + 1, "parent_hash": prior.goal_hash}
    return Goal.seal(**held | {"recorded_at": NOW, "change_reason": reason} | said)


@pytest.fixture
def store(tmp_path: Path) -> GoalStore:
    """An empty workspace's goals."""
    return goal_store(tmp_path / "w" / "artifacts")


def _told(type_: str) -> int:
    """How many events of this type the log has."""
    return int(held().read("SELECT count(*) FROM event WHERE type = ?", (type_,))[0][0])


def test_a_record_is_read_in_its_order_and_each_answer_is_the_callers_own(
    store: GoalStore, tmp_path: Path
) -> None:
    """Whichever store asks; an update no goal owns has a record of its own, and a goal's is its
    workspace's alone."""
    store.publish(_sealed(), None)
    entries: list[dict[str, object]] = [{"n": 0, "held": ["a"]}, {"n": 1, "said": "复核"}]
    update = uuid4()

    places = [store.attribute(GOAL, one) for one in entries]
    places.append(store.attribute(update, {"decided_by": "RULE"}))

    assert places == [0, 1, 0]
    store.attributed(GOAL)[0]["held"] = "changed by its reader"
    assert list(store.attributed(GOAL)) == entries
    assert list(GoalStore(store.workspace / "artifacts", "workspace").attributed(GOAL)) == entries
    assert store.updates_ruled() == (update,) and store.attributed(uuid4()) == ()
    elsewhere = goal_store(tmp_path / "another" / "artifacts", "another")
    assert elsewhere.goal_ids() == () and elsewhere.attributed(GOAL) == ()


def test_of_two_sessions_that_revise_at_once_one_is_refused(store: GoalStore) -> None:
    """Both read the same head; the second to write is told to read the latest, and the goal has
    one next revision."""
    first = store.publish(_sealed(), None)
    both = Barrier(2)

    def revise(reason: str) -> str:
        both.wait()
        try:
            return store.publish(_sealed(first, reason), first.goal_hash).change_reason
        except ValueError as error:
            return str(error)

    with ThreadPoolExecutor(2) as sessions:
        said = list(sessions.map(revise, ("One.", "The other.")))

    assert said.count("goal.revision_conflict_read_latest") == 1
    head = store.head(GOAL)
    assert head is not None and head.change_reason in said and head.revision == 2
    assert _told("goal.revised") == 2


def test_what_is_asked_again_is_answered_with_what_stands(store: GoalStore) -> None:
    """A write whose answer was lost: the revision, the goal a receipt was filed under and a
    committee's seed are each the first one's."""
    first = store.publish(_sealed(), None)
    session = GoalSession(vendor="codex", session_id="s1")
    task, later = str(uuid4()), uuid4()

    assert store.publish(_sealed(), None) == first
    assert [store.event_goal("a receipt", lambda goal=goal: goal) for goal in (GOAL, later)] == [
        GOAL,
        GOAL,
    ]
    assert store.place_committee(task, GOAL) == store.place_committee(task, later)
    for _ in range(2):
        store.bind(session, GOAL)

    assert store.bound(session) == first
    kinds = ("goal.revised", "goal.receipt_filed", "committee.placed", "goal.session_bound")
    assert [_told(kind) for kind in kinds] == [1, 1, 1, 1]


@pytest.mark.parametrize("fault", ["key", "size", "ended"])
def test_a_revision_that_cannot_stand_is_refused_before_any_write(
    store: GoalStore, monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    """By name, and the refusal never says the key."""
    first = store.publish(_sealed(), None)
    secret = "sk-" + "a" * 24
    if fault == "size":
        monkeypatch.setattr(goals, "REVISION_BYTES", 100)
    if fault == "ended":
        first = store.publish(_sealed(first, "Not this.", state="ABANDONED"), first.goal_hash)
    before = _told("goal.revised")
    second = _sealed(first, f"Use {secret}" if fault == "key" else "Again.")

    with pytest.raises(ValueError, match=r"^goal\.") as refused:
        store.publish(second, first.goal_hash)

    assert (
        str(refused.value)
        == {
            "key": "goal.credential_refused:change_reason",
            "size": "goal.revision_too_large",
            "ended": "goal.closed_open_a_follow_up",
        }[fault]
    )
    assert _told("goal.revised") == before and store.head(GOAL) == first


def test_a_unit_that_fails_leaves_none_of_what_it_wrote(store: GoalStore) -> None:
    """A goal's revision and all that is said beside it stand together."""

    def stopped() -> None:
        with store.deciding():
            store.publish(_sealed(), None)
            store.attribute(GOAL, {"operation": "RUN"})
            raise RuntimeError("stopped")

    with pytest.raises(RuntimeError, match="stopped"):
        stopped()
    assert store.goal_ids() == () and store.attributed(GOAL) == ()
