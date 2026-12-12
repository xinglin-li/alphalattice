"""A Task start reads the processor load the Host keeps, a completed window, without waiting."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from typing import Any, cast

import pytest

from alphalattice.control.observation_runtime.telemetry import process_metrics
from alphalattice.evidence.alternative_evidence.runtime import execution
from tests._support.module_view import module_view

TEST_SOURCE = "src/alphalattice/control/observation_runtime/telemetry/process_metrics.py"


class Times:
    """One processor's cumulative times, shaped as psutil's reading on Windows."""

    _fields = ("user", "system", "idle")

    def __init__(self, user: float, system: float, idle: float) -> None:
        self.user, self.system, self.idle = user, system, idle


class _Timer:
    """The kernel timer's job: armed with a due time, fired by the test in its place."""

    def __init__(self, fire: Callable[[], None]) -> None:
        self._fire = fire
        self.armings: list[datetime | None] = []
        self.fired = 0

    def fire(self) -> None:
        self.fired += 1
        self._fire()

    def arm(self, at: datetime | None) -> None:
        self.armings.append(at)


class _Timers:
    """The kernel's `Timers`, declaring one job the test fires itself."""

    def job(self, name: str, clock: Callable[[], datetime], fire: Callable[[], None]) -> _Timer:
        self.timer = _Timer(fire)
        return self.timer


class _Machine:
    """Four processors whose times advance as the test runs them; each blocking read is recorded
    by its window and reports the last load run."""

    def __init__(self) -> None:
        self.now = 100.0
        self.times = [Times(0.0, 0.0, 0.0) for _ in range(4)]
        self.load = (0.0, 0.0, 0.0, 0.0)
        self.blocking: list[float] = []
        self.timers = _Timers()

    def run(self, seconds: float, load: tuple[float, ...], *, fire: bool = True) -> None:
        """Run each processor this busy for these seconds, one window at a time, the timer
        firing at each window's end while it is armed."""
        self.load = load
        for _ in range(round(seconds / 0.25)):
            self.now += 0.25
            for times, busy in zip(self.times, load, strict=True):
                times.user += 0.25 * busy
                times.idle += 0.25 * (1 - busy)
            if fire and self.armed():
                self.timers.timer.fire()

    def armed(self) -> bool:
        armings = self.timers.timer.armings
        return bool(armings) and len(armings) > self.timers.timer.fired

    def clock(self) -> float:
        return self.now

    def cpu_times(self, *, percpu: bool) -> list[Times]:
        assert percpu
        return [Times(times.user, times.system, times.idle) for times in self.times]

    def cpu_percent(self, *, interval: float | None, percpu: bool) -> list[float]:
        assert percpu
        if interval:
            self.blocking.append(interval)
        return [busy * 100 for busy in self.load]


IDLE = (0.0, 0.0, 0.0, 0.0)
MIXED = (1.0, 0.0, 0.5, 0.5)


@pytest.fixture
def machine(monkeypatch: pytest.MonkeyPatch) -> _Machine:
    """A fresh kept sampler over the fake machine, on a timer the test fires."""
    machine = _Machine()
    monkeypatch.setattr(
        process_metrics,
        "psutil",
        module_view(
            process_metrics.psutil, cpu_times=machine.cpu_times, cpu_percent=machine.cpu_percent
        ),
    )
    sampler = process_metrics.BusySampler(timers=cast(Any, machine.timers), clock=machine.clock)
    monkeypatch.setattr(process_metrics, "BUSY_SAMPLER", sampler)
    return machine


@pytest.mark.proves("observation_runtime.a_task_start_reads_the_kept_load_without_waiting")
def test_a_cold_auto_task_reads_the_load_just_before_its_admission_at_once(machine, monkeypatch):
    """The first Auto Task a Host admits after ten idle minutes reads the processors filled the
    window before as busy, with no blocking sample, on the Host's own timer alone."""
    capacity = process_metrics.RuntimeMachineCapacity.model_construct(
        allowed_logical_processor_ids=(0, 1, 2, 3),
        total_memory_bytes=8 << 30,
        available_memory_bytes=4 << 30,
    )
    monkeypatch.setattr(execution, "runtime_machine_capacity", lambda: capacity)
    built, machine.timers = machine.timers.timer, _Timers()
    process_metrics.BUSY_SAMPLER.prime(cast(Any, machine.timers))
    machine.run(600.0, IDLE)
    machine.run(0.25, (1.0, 1.0, 1.0, 1.0))
    machine.now += 0.1  # within the window after the reading
    load = execution.machine_load(sample_busy=True)
    assert (load.busy_processors, machine.blocking, built.armings) == (4.0, [], [])


@pytest.mark.proves("observation_runtime.a_task_start_reads_the_kept_load_without_waiting")
def test_a_task_started_beside_a_running_one_reads_the_kept_window(machine):
    """While a running Task holds the sampler, the timer's last window answers another Task's
    start, which never samples, and so never waits, itself."""
    with process_metrics.BUSY_SAMPLER.held():
        machine.run(0.5, MIXED)
        machine.now += 0.1
        busy = process_metrics.busy_logical_processors(processor_ids=(0, 1, 2, 3))
    assert (busy, machine.blocking) == (2.0, [])


@pytest.mark.proves("observation_runtime.a_task_start_reads_the_kept_load_without_waiting")
def test_a_process_that_never_took_a_reading_samples_its_own_window(machine):
    """A process whose Host took no reading, a CLI's, samples one window of its own, as every
    load read did before the sampler."""
    machine.load = MIXED
    busy = process_metrics.busy_logical_processors(processor_ids=(0, 1, 2, 3))
    assert (busy, machine.blocking) == (2.0, [0.25])


@pytest.mark.proves("observation_runtime.a_task_start_reads_the_kept_load_without_waiting")
def test_outside_a_host_a_reading_older_than_two_windows_is_never_answered(machine):
    """Outside a Host the timer stops at the first reading after the last lease; a Task start
    long after samples its own window, never the span since that reading."""
    with process_metrics.BUSY_SAMPLER.held():
        machine.run(0.25, IDLE)
    machine.run(0.25, IDLE)
    armings = len(machine.timers.timer.armings)
    machine.run(600.0, MIXED)
    busy = process_metrics.busy_logical_processors(processor_ids=(0, 1, 2, 3))
    assert (busy, machine.blocking, len(machine.timers.timer.armings)) == (2.0, [0.25], armings)
