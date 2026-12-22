"""One failed turn of a long-lived loop is counted, logged once and tried again after a pause."""

import logging
from typing import Any, cast

import pytest

from alphalattice.kernel.execution import CANCELLED, ExecutionStopped, Loop, failing_loops, loops

TEST_SOURCE = "src/alphalattice/kernel/execution/loops.py"


@pytest.mark.proves("execution.a_loop_outlives_a_failed_turn")
def test_a_failed_turn_is_counted_and_logged_once_and_waits_a_pause_that_doubles(
    monkeypatch,
) -> None:
    """The pause doubles to ten minutes and one good turn ends it; a stop is no failure. What the
    error says, a private path here, is named nowhere: its class and its owner's code are."""
    now, pauses, logged = [0.0], list[float](), list[logging.LogRecord]()
    log, said = logging.getLogger(loops.__name__), logging.Handler()
    monkeypatch.setattr(said, "handle", logged.append)
    monkeypatch.setattr(log, "propagate", False)
    monkeypatch.setattr(log, "handlers", [said])
    loop = Loop("qa-loop", clock=lambda: now[0])
    for turn in range(7):
        assert any(row["loop"] == "qa-loop" for row in failing_loops()) is (turn >= 3)
        with loop:
            error = OSError(2, "no room", "C:/private/book.csv")
            cast(Any, error).failure_code = "storage.no_room"
            raise error
        pauses.append(loop.left())
    assert pauses == [30, 60, 120, 240, 480, 600, 600]
    (row,) = (row for row in failing_loops() if row["loop"] == "qa-loop")
    assert row == {
        "loop": "qa-loop",
        "failures": 7,
        "failure_type": "FileNotFoundError",
        "failure_code": "storage.no_room",
    }
    (line,) = (record.getMessage() for record in logged)  # one cause, one line
    assert "FileNotFoundError storage.no_room at " + __name__ in line and "private" not in line
    assert logged[0].exc_info is None
    now[0] += 600
    assert loop.left() == 0
    with loop:
        pass
    assert (loop.failures, loop.cause, loop.left(), loop.owed) == (0, None, 0.0, False)
    with loop:
        raise ExecutionStopped(CANCELLED)
    assert loop.owed and loop.left() == 30  # its work is still to do
    ended = Loop("qa-ended", stopped=lambda: True)
    with ended:
        raise OSError("closed under it")
    assert loop.failures == ended.failures == 0 and len(logged) == 1
    with pytest.raises(KeyboardInterrupt), loop:
        raise KeyboardInterrupt
