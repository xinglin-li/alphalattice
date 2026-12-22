"""One failed turn of a long-lived loop is counted, logged once and tried again after a pause."""

import logging

import pytest

from alphalattice.kernel.execution import CANCELLED, ExecutionStopped, Loop, failing_loops, loops

TEST_SOURCE = "src/alphalattice/kernel/execution/loops.py"


@pytest.mark.proves("execution.a_loop_outlives_a_failed_turn")
def test_a_failed_turn_is_counted_and_logged_once_and_waits_a_pause_that_doubles(
    monkeypatch,
) -> None:
    """The pause doubles to ten minutes and one good turn ends it; a stop is no failure."""
    now, pauses, logged = [0.0], [], []
    log, said = logging.getLogger(loops.__name__), logging.Handler()
    monkeypatch.setattr(said, "handle", logged.append)
    monkeypatch.setattr(log, "propagate", False)
    monkeypatch.setattr(log, "handlers", [said])
    loop = Loop("qa-loop", clock=lambda: now[0])
    for turn in range(7):
        assert any(row["loop"] == "qa-loop" for row in failing_loops()) is (turn >= 3)
        with loop:
            raise OSError("no room")
        pauses.append(loop.left())
    assert pauses == [30, 60, 120, 240, 480, 600, 600]
    assert {"loop": "qa-loop", "failures": 7, "cause": "OSError: no room"} in failing_loops()
    assert len(logged) == 1  # one cause, one line
    now[0] += 600
    assert loop.left() == 0
    with loop:
        pass
    assert (loop.failures, loop.cause, loop.left()) == (0, None, 0.0)
    with loop:
        raise ExecutionStopped(CANCELLED)
    ended = Loop("qa-ended", stopped=lambda: True)
    with ended:
        raise OSError("closed under it")
    assert loop.failures == ended.failures == 0 and len(logged) == 1
    with pytest.raises(KeyboardInterrupt), loop:
        raise KeyboardInterrupt
