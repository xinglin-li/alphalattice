"""An operation on a stock list, told company by company, through its stops and to its end."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from alphalattice.foundation.data_layer import history
from alphalattice.foundation.data_layer.history_runtime import workspace_on_log
from alphalattice.foundation.market_data_ops.storage.list_work import ListWork, Moved, PutOff

TEST_SOURCE = "src/alphalattice/foundation/market_data_ops/storage/list_work.py"
pytestmark = pytest.mark.proves("market_data_ops.an_operation_on_a_list_is_told_company_by_company")
FRIDAY = "2026-07-31"
LISTED = (("l1", "AAA", None), ("l2", "BBB", None), ("l3", "CCC", None))


@pytest.fixture
def works(tmp_path: Path) -> Iterator[ListWork]:
    """The operations on the lists of a workspace, on a log of its own."""
    history.open_history("w", "w", tmp_path / "w", root=tmp_path / "data")
    workspace_on_log(tmp_path / "w", "w", "w", tmp_path / "data")
    yield ListWork("w")
    history.close_history()


def upkeep(
    works: ListWork, name: str = "u1", *, session: str = FRIDAY, companies=LISTED, at_us: int = 1
) -> str:
    works.begin(
        name,
        "upkeep",
        manifest_id="m",
        manifest_revision="r",
        as_of_session=session,
        listed=len(LISTED),
        companies=companies,
        at_us=at_us,
    )
    return name


def states(works: ListWork, name: str) -> dict[str, tuple[str, int]]:
    return {one.listing_id: (one.state, one.attempts) for one in works.companies(name)}


def test_an_upkeep_goes_from_company_to_company_to_its_end(works: ListWork) -> None:
    name = upkeep(works)
    works.attempt(name, ["l1", "l2"], at_us=2)
    works.tell_changes(name, {"l1": (FRIDAY, {"inserted": 1})}, at_us=3)
    works.written(name, ["l1"], at_us=4)
    works.move(name, [Moved("l2", "FAILED", "data.x", change={"why": "x"})], at_us=4)
    works.go(name, "COMPLETED", at_us=5)

    first, second, third = works.companies(name)
    assert (first.state, first.through, first.change) == ("UPDATED", FRIDAY, {"inserted": 1})
    assert (second.state, second.failure_code, second.change) == ("FAILED", "data.x", {"why": "x"})
    assert (third.state, third.attempts, third.change) == ("PENDING", 0, None)
    assert works.counts(name) == {"FAILED": 1, "PENDING": 1, "UPDATED": 1}
    ended = works.one(name)
    assert ended is not None and (ended.lifecycle, ended.updated_us) == ("COMPLETED", 5)

    with pytest.raises(ValueError, match="listing is not pending"):
        works.attempt(name, ["l1", "l3"], at_us=6)
    with pytest.raises(ValueError, match="does not exist"):
        works.move(name, [Moved("l3", "FAILED"), Moved("l9", "FAILED")], at_us=6)
    with pytest.raises(ValueError, match="once each"):
        works.move(name, [Moved("l3", "FAILED"), Moved("l3", "PENDING")], at_us=6)
    assert works.companies(name) == [first, second, third]  # one refused moves none


def test_a_change_told_and_not_written_is_there_for_the_next_run(works: ListWork) -> None:
    name = upkeep(works)
    works.attempt(name, ["l1"], at_us=2)
    works.tell_changes(name, {"l1": (FRIDAY, {"inserted": 3})}, at_us=3)

    stopped = works.companies(name)[0]
    assert (stopped.state, stopped.told, stopped.change) == ("PENDING", {"inserted": 3}, None)

    works.attempt(name, ["l1"], at_us=4)
    works.tell_changes(name, {"l1": (FRIDAY, {"inserted": 3, "corrected": 1})}, at_us=5)
    works.written(name, ["l1"], at_us=6)
    ended = works.companies(name)[0]
    assert (ended.state, ended.told, ended.attempts) == ("UPDATED", None, 2)
    assert ended.change == {"inserted": 3, "corrected": 1}


def test_an_operation_of_one_name_is_over_one_list_and_session(works: ListWork) -> None:
    name = upkeep(works)
    works.attempt(name, ["l1"], at_us=2)
    upkeep(works, at_us=9)
    begun = works.one(name)
    assert begun is not None and begun.created_us == 1
    assert states(works, name)["l1"] == ("PENDING", 1)

    with pytest.raises(ValueError, match="different immutable input"):
        upkeep(works, session="2026-08-03")
    with pytest.raises(ValueError, match="different work scope"):
        upkeep(works, companies=LISTED[:2])


def test_what_another_operation_updated_for_the_session_is_carried_on(works: ListWork) -> None:
    first = upkeep(works)
    changes = {one: (FRIDAY, {"of": one}) for one in ("l1", "l2")}
    works.tell_changes(first, changes, at_us=2)
    works.written(first, ["l1", "l2"], at_us=3)
    second = upkeep(works, "u2")

    assert works.carry(first, second, excluded=("l2",), at_us=4) == ("l1",)
    assert works.carry(first, second, excluded=("l2",), at_us=5) == ()
    assert [one.change for one in works.companies(second)] == [{"of": "l1"}, None, None]
    assert works.carry("never", second, excluded=(), at_us=6) == ()
    with pytest.raises(ValueError, match="different immutable inputs"):
        works.carry(first, upkeep(works, "u3", session="2026-08-03"), excluded=(), at_us=6)


def test_a_wait_that_passed_grants_a_failed_company_one_attempt(works: ListWork) -> None:
    """Held until the attempt begins, and spent by it."""
    name = upkeep(works)
    works.attempt(name, ["l1"], at_us=2)
    works.move(name, [Moved("l1", "FAILED", "data.x")], at_us=3)
    works.go(name, "COMPLETED", at_us=3)
    rules = {"maximum_attempts": 1, "never": (), "grants": {"l1": ("receipt", 3)}}
    assert works.try_again(name, **rules, at_us=4) == ("l1",)
    went, held = works.one(name), works.companies(name)[0]
    assert went is not None and went.lifecycle == "RUNNING"
    assert (held.state, held.grant_receipt_hash, held.grant_used_us) == ("PENDING", "receipt", None)
    works.attempt(name, ["l1"], at_us=5)
    works.move(name, [Moved("l1", "FAILED", "data.x")], at_us=6)
    assert works.companies(name)[0].grant_used_us == 5
    assert works.try_again(name, **rules, at_us=7) == ()


def test_a_source_that_asks_for_a_wait_is_asked_again_at_its_hour(works: ListWork) -> None:
    name = upkeep(works)
    wait = PutOff("w1", "data.limit", 20, 4, 2, "h", "p", 10, None)
    works.put_off(name, wait)
    works.put_off(name, wait)
    assert works.waits(name) == [wait]
    waiting = works.one(name)
    assert waiting is not None and waiting.lifecycle == "DEFERRED"
    with pytest.raises(ValueError, match="different content"):
        works.put_off(name, wait._replace(retry_us=30))
    with pytest.raises(ValueError, match="not due"):
        works.end_wait(name, "w1", at_us=19)
    with pytest.raises(KeyError, match="w2"):
        works.end_wait(name, "w2", at_us=20)

    assert works.end_wait(name, "w1", at_us=20) == wait
    assert works.waits(name)[0].ended_us == 20
    with pytest.raises(ValueError, match="already resolved"):
        works.end_wait(name, "w1", at_us=21)


def test_the_newest_taking_in_of_a_market_is_found_with_its_candidate(works: ListWork) -> None:
    def taking_in(name: str, market: str, companies, at_us: int) -> None:
        works.begin(
            name,
            "taking_in",
            manifest_id=f"{market}:acquisition:{name}",
            manifest_revision="r",
            as_of_session=FRIDAY,
            history_start="2016-01-04",
            listed=len(LISTED),
            companies=companies,
            candidate=("hash", {"asked": name}),
            at_us=at_us,
        )

    whole = [(one, symbol, "XNYS") for one, symbol, _ in LISTED]
    taking_in("t1", "us", whole, 1)
    taking_in("t2", "us", whole[:1], 2)
    taking_in("t3", "us-small", whole, 3)

    def newest(*lifecycles: str, whole: bool = False) -> str | None:
        found = works.newest("us", lifecycles, whole=whole)
        return None if found is None else found.work_id

    assert newest("RUNNING", "DEFERRED") == "t2"
    assert newest("RUNNING", "DEFERRED", whole=True) == "t1"
    assert works.candidate("t1") == {"asked": "t1"}
    assert newest("COMPLETED") is None
    works.take_in("t1", quality_hash="q", manifest_id="m1", manifest_revision="r1", at_us=9)
    assert newest("COMPLETED") == "t1"
    taken = works.one("t1")
    assert taken is not None and (taken.quality_hash, taken.taken_manifest_id) == ("q", "m1")


def test_a_frozen_input_is_told_of_an_operation_as_it_stood(works: ListWork) -> None:
    """One that ended after the input was frozen still ran then, and one begun since is not
    there."""
    for name, at_us in (("taken", 1), ("since", 9)):
        works.begin(
            name,
            "taking_in",
            manifest_id="us:acquisition:1",
            manifest_revision="r",
            as_of_session=FRIDAY,
            listed=len(LISTED),
            companies=LISTED,
            at_us=at_us,
            history_start="2016-01-04",
            candidate=(name, {"name": name}),
        )
    works.go("taken", "COMPLETED", at_us=5)

    def stood(at_us: int) -> list[str | None]:
        then = ListWork("w", at_us)
        found = [then.newest("us", (state,)) for state in ("RUNNING", "COMPLETED")]
        return [None if one is None else one.work_id for one in found]

    assert stood(4) == ["taken", None]
    assert stood(6) == [None, "taken"]
    newest = works.newest("us", ("RUNNING",))
    assert newest is not None and newest.work_id == "since"
