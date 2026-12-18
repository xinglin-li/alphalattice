"""The one way to wait always ends: at its result, its deadline or its stop."""

import threading

import pytest

from alphalattice.capabilities.domain_contracts import waits

TEST_SOURCE = "src/alphalattice/capabilities/domain_contracts/waits.py"


@pytest.fixture
def paused(monkeypatch):
    """A clock that moves only by the pauses taken; a pause says whether the stop is set."""
    now, pauses = [0.0], []

    def pause(seconds, *, stop=None):
        pauses.append(seconds)
        now[0] += seconds
        return bool(stop and stop.is_set())

    monkeypatch.setattr(waits, "clock", lambda: now[0])
    monkeypatch.setattr(waits, "pause", pause)
    return pauses


@pytest.mark.proves("domain_contracts.a_wait_ends_by_its_deadline_or_its_stop")
def test_a_wait_returns_its_result_or_ends_by_name_at_its_deadline_or_stop(paused):
    """requirement: a wait hands each check the time left, backs off, and ends by name."""
    seen, results = [], iter([None, 0, "ready"])
    got = waits.wait_until(
        lambda left: seen.append(left) or next(results), timeout=5, what="ready", interval=0.1
    )
    # The time left is a sum of jittered floats: equal to the pauses, within rounding.
    assert got == "ready" and seen == pytest.approx([5, 5 - paused[0], 5 - paused[0] - paused[1]])
    assert 0.1 <= paused[0] <= 0.2 and 0.2 <= paused[1] <= 0.3  # the backoff doubles
    paused.clear()
    with pytest.raises(waits.WaitTimeout, match="the lane frees not reached within 10 s"):
        waits.wait_until(lambda left: False, timeout=10, what="the lane frees", max_interval=30)
    assert sum(paused) == pytest.approx(10)  # the last pause is cut to the time left
    stop, checks = threading.Event(), []
    with pytest.raises(waits.WaitStopped, match="the drain was stopped"):
        waits.wait_until(
            lambda left: checks.append(left) or stop.set(), timeout=60, what="the drain", stop=stop
        )
    assert len(checks) == 1


@pytest.mark.proves("domain_contracts.a_wait_ends_by_its_deadline_or_its_stop")
@pytest.mark.parametrize(
    "seconds",
    [float("inf"), float("nan"), 0, -1, 3601, None, True],
    ids=["inf", "nan", "zero", "negative", "over-ceiling", "none", "bool"],
)
def test_a_wait_without_a_finite_capped_bound_is_refused_before_it_starts(seconds):
    """requirement: an infinite, empty, negative, uncapped or non-number bound is refused."""
    with pytest.raises(ValueError, match=r"wait\.bound_invalid"):
        waits.wait_until(lambda left: True, timeout=seconds, what="x")
    with pytest.raises(ValueError, match=r"wait\.bound_invalid"):
        waits.pause(seconds)


@pytest.mark.proves("domain_contracts.a_wait_ends_by_its_deadline_or_its_stop")
def test_a_pause_lasts_its_bound_or_ends_at_once_at_a_set_stop(monkeypatch):
    """requirement: a pause sleeps its bounded length and says False; a set stop ends it at once
    and says True."""
    slept = []
    monkeypatch.setattr(waits.time, "sleep", slept.append)
    assert waits.pause(2.5) is False and slept == [2.5]
    stop = threading.Event()
    stop.set()
    assert waits.pause(30, stop=stop) is True and slept == [2.5]


class _Scripted:
    """A Condition each of whose waits lasts its slice on the test's clock, then moves the work."""

    def __init__(self, now: list[float], work: dict, moves: dict[int, dict]):
        self.now, self.work, self.moves, self.slices = now, work, moves, []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def wait_for(self, predicate, timeout):
        self.slices.append(timeout)
        self.now[0] += timeout
        self.work.update(self.moves.get(len(self.slices), {}))
        return predicate()


@pytest.mark.proves("domain_contracts.a_wait_on_moving_work_ends_only_once_it_stalls")
def test_a_wait_on_moving_work_outlasts_its_bound_and_ends_at_a_stall(monkeypatch):
    """regression: a test drain's bound was a fixed wall clock from its call, so a loaded
    machine's slow work failed it (a full run's activation case, 300 s against 120 s)."""
    now = [0.0]
    monkeypatch.setattr(waits, "clock", lambda: now[0])
    work = {"left": 1, "stage": 0}
    done, progress = lambda: not work["left"], lambda: work["stage"]
    # One attempt's stages land 10 s apart over 50 s, past its 12 s bound, read every 5 s.
    moving = _Scripted(now, work, {2 * n: {"stage": n} for n in range(1, 6)} | {10: {"left": 0}})
    assert waits.wait_while_moving(moving, done, progress, timeout=12, every=5) is True
    assert now[0] == 50 and moving.slices == [5] * 10
    work.update(left=1)
    stalled = _Scripted(now, work, {})  # no move: it ends at its bound, never past it
    assert waits.wait_while_moving(stalled, done, progress, timeout=12, every=5) is False
    assert stalled.slices == [5, 5, 2]

    def last_return_while_sampled():  # the last worker returns during the final read
        if len(finishing.slices) == 3:
            work.update(left=0)
        return work["stage"]

    work.update(left=1)
    finishing = _Scripted(now, work, {})
    sampled = last_return_while_sampled
    assert waits.wait_while_moving(finishing, done, sampled, timeout=12, every=5) is True
    assert finishing.slices == [5, 5, 2]
    with pytest.raises(ValueError, match=r"wait\.bound_invalid"):
        waits.wait_while_moving(stalled, done, progress, timeout=12, every=0)


@pytest.mark.proves("domain_contracts.a_wait_ends_by_its_deadline_or_its_stop")
@pytest.mark.parametrize(
    ("phase", "share"),
    [
        pytest.param(0, 0.0, id="phase-zero"),
        pytest.param(1_000_002, 1_000_002 / 1_000_003, id="phase-last"),
    ],
)
def test_a_pauses_jitter_stays_within_its_interval(monkeypatch, phase, share):
    """requirement: the spread two pollers take apart is a share of the interval, never more, so a
    pause is at most its delay plus one interval."""
    monkeypatch.setattr(waits.time, "monotonic_ns", lambda: 7 * 1_000_003 + phase)
    assert waits.jitter(0.5) == pytest.approx(0.5 * share) and 0 <= waits.jitter(0.5) < 0.5
