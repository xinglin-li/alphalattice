"""The lock recorder finds two locks taken in both orders without two threads having to meet."""

import threading
from itertools import pairwise

import pytest

from devtools.testing import lock_order
from devtools.testing.lock_order import (
    NESTED,
    ORDER,
    PRODUCT,
    NamedLock,
    NamedRLock,
    Orders,
    joined,
    locks_made,
    recorded_apart,
)

TEST_SOURCE = "src/devtools/testing/lock_order.py"


def take(*names: str) -> None:
    """Take the named locks one inside the other, pair by pair."""
    for outer, inner in pairwise(names):
        with NamedRLock(outer), NamedLock(inner):
            pass


def nested(*names: str) -> list[list[str]]:
    """The orders one thread leaves that takes the named locks one inside the other."""
    with recorded_apart() as orders:
        take(*names)
    return orders.rows()


@pytest.mark.proves("testing.locks_taken_both_ways_are_found_without_a_hang")
def test_locks_taken_both_ways_are_refused_by_both_places():
    """One thread that takes a circle of locks one after another is refused by each step."""
    first, second, third = (NamedLock(name) for name in ("first", "second", "third"))
    with recorded_apart() as orders:
        for outer, inner in ((first, second), (second, third), (third, first)):
            assert orders.take_refused() == []
            with outer, inner:
                pass
        (refused,) = orders.take_refused()
        with third, first:
            pass
        assert orders.take_refused() == []  # said once
    for held, wanted in (("third", "first"), ("first", "second"), ("second", "third")):
        assert f"holds {held} (taken in test_lock_order.py:" in refused
        assert f"and waits for {wanted} (in test_lock_order.py:" in refused


@pytest.mark.proves("testing.locks_taken_both_ways_are_found_without_a_hang")
def test_one_wait_against_the_stated_order_is_enough():
    """The stated order needs no second thread and no neighbour: any later lock held suffices."""
    with recorded_apart() as orders:
        with NamedLock(ORDER[0]), NamedLock(ORDER[-1]):
            pass
        assert orders.take_refused() == []
        with NamedLock(ORDER[-1]), NamedLock(ORDER[0]):
            pass
        assert len(orders.take_refused()) == 1
        memo, *_ = NESTED  # two of it nest; it is as bound to the order as any other lock
        with NamedLock(memo), NamedLock(memo):
            pass
        assert orders.take_refused() == []
        with NamedLock(memo), NamedLock(ORDER[2]):
            pass
        assert len(orders.take_refused()) == 1


@pytest.mark.proves("testing.locks_taken_both_ways_are_found_without_a_hang")
def test_only_a_wait_for_another_lock_is_an_order():
    """Taking a held lock again, trying without waiting and a Condition's own wait hold no order;
    the lock a Condition takes back when it wakes does."""
    with recorded_apart() as orders:
        own, other = NamedRLock("own"), NamedLock("other")
        with own, own:
            assert other.acquire(blocking=False)
            other.release()
        condition = threading.Condition(own)
        with condition:
            condition.wait_for(lambda: True)
            waker = threading.Timer(0, lambda: other.acquire() and other.release())
            waker.start()
            condition.wait(0.01)
            waker.join()
        assert orders.rows() == []
        with other, condition:
            condition.wait(0.01)
        assert [row[:2] for row in orders.rows()] == [["other", "own"]]


@pytest.mark.proves("testing.locks_taken_both_ways_are_found_without_a_hang")
def test_a_staged_order_hides_no_other_threads(monkeypatch):
    """While one thread stages an order apart, another's own wait still counts for the run."""
    monkeypatch.setattr(lock_order, "ORDERS", run := Orders())
    with recorded_apart() as staged:
        worker = threading.Thread(target=take, args=("host", "log"))
        worker.start()
        worker.join()
        take("log", "host")
    assert [row[:2] for row in run.rows()] == [["host", "log"]]
    assert [row[:2] for row in staged.rows()] == [["log", "host"]]


@pytest.mark.proves("testing.locks_taken_both_ways_are_found_without_a_hang")
def test_a_circle_two_processes_close_together_is_found():
    """Each process saw one way only; a circle one closed alone is in the whole run's too, as when
    a session's teardown closed it after the last test's check."""
    assert len(joined([nested("first", "second"), nested("second", "first")])) == 1
    assert joined([nested("first", "second"), nested("first", "second")]) == []
    assert len(joined([nested("first", "second", "first"), []])) == 1


@pytest.mark.proves("testing.locks_taken_both_ways_are_found_without_a_hang")
def test_a_lock_first_named_in_a_unit_test_reads_its_module(tmp_path, monkeypatch):
    """Naming a lock reads the module that makes it, though a unit test opens no project file; a
    maker imported under another name still makes one."""
    made = locks_made(PRODUCT / "foundation" / "data_layer" / "arrays.py")
    assert "foundation.data_layer.arrays._writing" in {name for _first, _last, name in made}
    (tmp_path / "gate.py").write_text("from threading import Lock as Mutex\n_gate = Mutex()\n")
    monkeypatch.setattr(lock_order, "PRODUCT", tmp_path)
    assert locks_made(tmp_path / "gate.py") == ((2, 2, "gate._gate"),)
