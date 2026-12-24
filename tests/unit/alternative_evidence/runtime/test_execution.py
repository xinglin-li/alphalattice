import logging
import os
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from queue import Queue
from threading import Event, Lock, Thread, current_thread
from types import SimpleNamespace
from uuid import UUID

import psutil
import pytest

from alphalattice.evidence.alternative_evidence.runtime import execution
from alphalattice.kernel.execution.spawn import TreeMemory
from alphalattice.kernel.telemetry import meter

TEST_SOURCE = "src/alphalattice/evidence/alternative_evidence/runtime/execution.py"


@pytest.mark.proves("alternative_evidence.a_later_unit_wait_ends_at_its_bound")
def test_a_later_unit_never_waits_without_end_on_the_first(monkeypatch):
    """A later unit's wait for the book's first unit fails by name when the first unit is still
    pending at the deadline, ends at once, unsettled, on a Task that ended or failed, and reads
    again on the Task's event rather than on a poll."""
    subject = ("task", "first-unit")
    monkeypatch.setattr(execution, "checkpoint", lambda: None)
    monkeypatch.setattr(execution, "FIRST_UNIT_WAIT_SECONDS", 0.05)
    with pytest.raises(RuntimeError, match=r"^alternative_evidence\.first_unit_wait_expired$"):
        execution.first_unit_settled(lambda: "PENDING", subject)
    assert execution.first_unit_settled(lambda: None, subject) is False
    monkeypatch.setattr(execution, "FIRST_UNIT_WAIT_SECONDS", 60.0)
    reads = []

    def state():  # the first unit's stage row lands just after the first read
        reads.append(time.monotonic())
        if len(reads) == 1:
            execution.EVENTS.publish(subject)
            return "PENDING"
        return "PREPARED"

    assert execution.first_unit_settled(state, subject) is True
    assert reads[1] - reads[0] < 0.5  # read again on the event, inside the old 0.5 s poll


@pytest.mark.proves("resources.task_grants_obey_the_budget")
@pytest.mark.parametrize(
    "case",
    [
        "grant",
        "over-budget",
        "release",
        "process-exit",
        "share-four-cores",
        "dedicated-numerical-worker",
    ],
)
def test_resource_leases_keep_one_budget_and_reclaim_the_exact_holder(monkeypatch, case) -> None:
    """Only the Resources owner grants capacity, and a completed holder returns its whole grant."""
    from alphalattice.kernel.resources import (
        ResourceAmounts,
        ResourceLeases,
        ResourceRefused,
        carry_resource_lease,
        cpu_width,
        current_resource_lease,
        use_resource_lease,
        worker_width,
    )

    budget = ResourceAmounts(
        cpu=4, memory_bytes=1024, workers=4, disk_bytes=512, connections=4, network=2, spend=6
    )
    request = ResourceAmounts(
        cpu=2, memory_bytes=512, workers=2, disk_bytes=256, connections=2, network=1, spend=3
    )
    leases = ResourceLeases(budget)
    first = leases.grant("first", request)
    assert first.amounts == request and leases.available == request
    if case == "grant":
        return
    if case == "over-budget":
        with pytest.raises(ResourceRefused, match=r"^resources.capacity_exceeded:spend$"):
            leases.grant("too-expensive", ResourceAmounts(cpu=1, spend=4))
        assert leases.available == request
        return
    if case == "dedicated-numerical-worker":
        from alphalattice.kernel.config import Config, using
        from alphalattice.kernel.resources import (
            NATIVE_THREAD_VARIABLES,
            SINGLE_THREAD_NUMERICAL_WIDTH,
            native_worker_thread_settings,
        )

        with using(Config({})), use_resource_lease(first):
            for requested, admitted in ((4, 2), (SINGLE_THREAD_NUMERICAL_WIDTH, 1)):
                assert native_worker_thread_settings(cpu_width(requested)) == dict.fromkeys(
                    NATIVE_THREAD_VARIABLES, str(admitted)
                )
        # A wide worker's BLAS pools are capped (each OpenBLAS thread commits its own buffer);
        # OpenMP, LightGBM's pool, keeps the full width.
        assert native_worker_thread_settings(24) == {
            "OPENBLAS_NUM_THREADS": "8",
            "OMP_NUM_THREADS": "24",
            "MKL_NUM_THREADS": "8",
        }
        return
    if case == "share-four-cores":
        from alphalattice.kernel import resources
        from alphalattice.kernel.config import Config, current, using
        from alphalattice.kernel.resources import ResourceLease

        second = leases.grant("second", request)
        assert first.amounts.cpu + second.amounts.cpu == 4
        with using(Config({})), use_resource_lease(second):
            assert worker_width(4) == cpu_width(4) == 2
            assert worker_width(1) == cpu_width(1) == 1
            read = carry_resource_lease(current_resource_lease)
        monkeypatch.setattr(resources, "openmp_search", lambda _: None)  # a Mac's own setting
        for name in resources.NATIVE_THREAD_VARIABLES:
            monkeypatch.setenv(name, "9")
        larger = ResourceLease("later", ResourceAmounts(cpu=8))
        for inlet, expected, later in (
            ({}, ("2", "2", "2"), 8),
            (
                {"OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "3", "MKL_NUM_THREADS": "9"},
                ("1", "2", "2"),
                3,
            ),
        ):
            with using(Config(inlet)):
                with use_resource_lease(second):
                    resources.bound_native_threads(4)
                actual = tuple(os.environ[name] for name in resources.NATIVE_THREAD_VARIABLES)
                assert actual == expected
                assert current().child_environment() == inlet
                with use_resource_lease(larger):
                    assert cpu_width() == later
        assert read() is second
        assert current_resource_lease() is None
        with pytest.raises(ResourceRefused, match=r"^resources.capacity_exceeded:cpu$"):
            leases.grant("third", ResourceAmounts(cpu=1))
        assert leases.available == ResourceAmounts()
        return
    if case == "process-exit":
        leases.process_exited(first)
        assert leases.available == budget
        replacement = leases.grant("first", request)
        leases.process_exited(first)  # a late exit cannot reclaim a replacement holder
        assert leases.available == request
        leases.release(replacement)
    else:
        leases.release(first)
        leases.release(first)
    assert leases.available == budget


@pytest.mark.proves("resources.arrow_returns_what_it_frees")
@pytest.mark.parametrize(
    ("operator", "pool"),
    [({}, "system"), ({"ARROW_DEFAULT_MEMORY_POOL": "mimalloc"}, "mimalloc")],
    ids=("by-default", "the-operator-chose"),
)
def test_arrow_allocates_from_the_system_unless_the_operator_chose(monkeypatch, operator, pool):
    """A process's start names Arrow's allocator before Arrow loads: the system's, which returns
    what Arrow frees, unless the operator named one; the bundled pool keeps freed pages, about
    1.2 GiB of a strategy build's Host."""
    from alphalattice.kernel import resources
    from alphalattice.kernel.config import Config, using

    monkeypatch.delenv("ARROW_DEFAULT_MEMORY_POOL", raising=False)
    with using(Config(operator)):
        resources.bound_native_threads(1)
    assert os.environ["ARROW_DEFAULT_MEMORY_POOL"] == pool


@pytest.mark.proves("alternative_evidence.task_cpu_leases_wait_within_budget")
@pytest.mark.parametrize(
    ("places", "joining"),
    [(1, False), (2, False), (3, False), (3, True)],
    ids=["over-capacity", "two-places", "three-places", "two-of-three-places"],
)
def test_a_lease_that_would_pass_the_budget_waits_for_cores(monkeypatch, places, joining) -> None:
    """One Host grants fair shares, returns cores in order, and widens between work items."""
    from contextlib import ExitStack

    from alphalattice.evidence.alternative_evidence.runtime.execution import (
        CpuBudget,
        MachineLoad,
        TaskCpuLeases,
    )
    from alphalattice.kernel.resources import (
        task_resource_lifetime,
        task_resource_owner,
        use_resource_lease,
    )

    capacity = 12
    leases = TaskCpuLeases()
    quiet = MachineLoad(
        processors=16,
        busy_processors=0,
        total_memory_bytes=0,
        available_memory_bytes=0,
        preparations_running=0,
    )
    budget = CpuBudget()
    busy = quiet.model_copy(update={"busy_processors": 12})
    request = capacity + 1
    if places == 1:
        queued, debits = [Event(), Event()], []
        wait_for = leases._turn.wait_for
        grant = leases._leases.grant

        def mark_wait(predicate):
            for event in queued:
                if not event.is_set():
                    event.set()
                    break
            return wait_for(predicate)

        def wait_for_share(task):
            with leases.lease(task, request, 2, policy=(budget, busy)):
                pass

        def debit(task, amount):
            admitted = grant(task, amount)
            debits.append((task, admitted.amounts.cpu))
            return admitted

        waiters = [Thread(target=wait_for_share, args=(UUID(int=i),)) for i in (2, 3)]
        with leases.lease(UUID(int=1), request, policy=(budget, quiet)):
            assert leases.current() == capacity
            monkeypatch.setattr(leases._turn, "wait_for", mark_wait)
            monkeypatch.setattr(leases._leases, "grant", debit)
            for waiter, event in zip(waiters, queued, strict=True):
                waiter.start()
                assert event.wait(5)
            assert debits == []
        for waiter in waiters:
            waiter.join(5)
            assert not waiter.is_alive()
        assert debits == [(UUID(int=2), capacity // 2), (UUID(int=3), capacity // 2)]
    elif joining:
        with (
            leases.lease(UUID(int=1), request, places, policy=(budget, quiet)),
            leases.lease(UUID(int=2), request, places, policy=(budget, busy)) as beside,
        ):
            assert beside == 1
            assert leases.current() == capacity // 2
    else:
        share = capacity // places
        with ExitStack() as survivors:
            for i in range(1, places):
                policy = (budget, quiet if i == 1 else busy)
                beside = survivors.enter_context(
                    leases.lease(UUID(int=i), request if i == 1 else share, places, policy=policy)
                )
                assert beside == i - 1 and leases.current() == share
            previous = leases._leases.held(UUID(int=1))
            assert previous is not None
            with leases.lease(UUID(int=places), request, places, policy=(budget, busy)) as beside:
                assert beside == places - 1 and leases.current() == share
                assert leases._leases.available.cpu == 0
                assert not leases.widen_at_work_item()
            with use_resource_lease(previous), task_resource_lifetime(strict=True):
                assert leases.widen_at_work_item()
                assert leases.current() == capacity // (places - 1)
                assert previous.amounts.cpu == share and task_resource_owner() is previous
    assert leases.holders() == () and leases._leases.available.cpu == capacity
    with leases.lease(UUID(int=4), request, policy=(budget, busy)):
        assert leases.current() == leases.capacity == 2


@pytest.mark.proves("alternative_evidence.task_cpu_leases_wait_within_budget")
@pytest.mark.parametrize("processors", [1, 4, 16])
def test_a_grant_leaves_the_declared_processor_headroom_free(processors) -> None:
    """requirement: the width a grant gives, its live workers' included, never reaches into
    the processor the capacity request keeps for the person's foreground; one processor still
    runs the Task at one worker."""
    from alphalattice.evidence.alternative_evidence.runtime.execution import (
        CpuBudget,
        MachineLoad,
        TaskCpuLeases,
    )
    from alphalattice.kernel.resources import current_resource_lease

    machine = MachineLoad(
        processors=processors,
        busy_processors=None,
        total_memory_bytes=0,
        available_memory_bytes=0,
        preparations_running=0,
    )
    policy = (CpuBudget(cpu_budget=processors), machine)  # a set budget: no room of its own
    leases = TaskCpuLeases()
    with leases.lease(
        UUID(int=1), processors, policy=policy, workers=processors, live_workers=True
    ):
        lease = current_resource_lease()
        assert lease is not None
        granted = lease.amounts
    width = max(1, processors - 1)
    assert (granted.cpu, granted.workers) == (width, width)


@pytest.mark.proves("alternative_evidence.memory_boundaries_are_kept_in_order")
def test_each_memory_boundary_is_kept_and_read_back_in_order(monkeypatch, tmp_path) -> None:
    """Each boundary keeps the reading taken at its moment, oldest first; a refused write is
    logged and the work goes on."""
    released = {"private_bytes": 30, "kinds": {"host": 20}, "unlabelled": [], "unread": []}
    idle = {
        "private_bytes": 9,
        "kinds": {},
        "unlabelled": [{"pid": 7, "name": "conhost.exe", "private_bytes": 9}],
        "unread": [{"pid": 8, "name": "python", "kind": "kept_worker"}],
    }
    store = execution.CpuBudgetStore(tmp_path)
    at = datetime(2026, 12, 3, tzinfo=UTC)
    task = UUID(int=1)
    store.record_memory("task_release", released, at=at, task_id=task)
    store.record_memory("idle_suspension", idle, at=at)
    log = tmp_path / execution.EXECUTION_DIRECTORY / execution.MEMORY_FILE
    kept = [
        execution.MemoryBoundary.model_validate_json(line) for line in log.read_bytes().splitlines()
    ]
    assert [(row.boundary, row.task_id, row.private_bytes) for row in kept] == [
        ("task_release", task, 30),
        ("idle_suspension", None, 9),
    ]
    assert kept[1].unlabelled[0].name == "conhost.exe" and kept[1].unread[0].kind == "kept_worker"

    def refused(*_args: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(execution.CpuBudgetStore, "record", refused)
    store.record_memory("deep_retirement", released, at=at)  # refused, logged, never raised
    assert len(log.read_bytes().splitlines()) == 2


_ROOT = os.getpid()
# Each form: the Host's children as {pid: (start, private bytes, live, psutil's start)} (None: not
# read; the Host started at 1), and what each idle record keeps: (unlabelled, unread).
_FORMS = {
    "unreadable-live-descendant": (
        {11: (5, None, True, 5), 12: (None, 40, True, 5)},
        ([], [(11, "p11", None), (12, "p12", None)]),
    ),
    "unreadable-start-equal-or-unknown": (
        {11: (None, None, True, 1), 12: (None, None, True, None)},
        ([], [(11, "p11", None), (12, "p12", None)]),
    ),
    "exited-descendant": ({13: (5, None, False, 5)}, ([], [])),
    "reused-pid": ({14: (0, 70, True, 0)}, ([], [])),
    "reused-pid-unreadable": ({14: (None, None, True, 0)}, ([], [])),
    "read-failure-in-transition": (None, None),
    "light-then-deep": ({16: (5, 50, True, 5)}, ([(16, "p16", 50)], [])),
}


@pytest.mark.proves("alternative_evidence.memory_boundaries_are_kept_in_order")
@pytest.mark.parametrize("form", list(_FORMS), ids=list(_FORMS))
def test_each_idle_transition_keeps_its_own_reading(monkeypatch, tmp_path, caplog, form) -> None:
    """Each idle transition's record holds the time and tree read inside it, naming an unread live
    member and omitting a gone one, a reused pid or a failed reading."""
    children, kept = _FORMS[form]
    transition, locked = Lock(), []

    def created(pid: int) -> float:
        if (start := 1 if pid == _ROOT else (children or {})[pid][3]) is None:
            raise psutil.AccessDenied(pid)
        return start

    class Processes:
        Error = psutil.Error

        @staticmethod
        def _ppid_map() -> dict[int, int]:
            locked.append(transition.locked())
            if children is None:  # psutil's Linux snapshot denied a stat, then the system refused
                raise psutil.AccessDenied(_ROOT) if len(locked) == 1 else OSError("refused")
            return {_ROOT: 0, **dict.fromkeys(children, _ROOT), 15: 14}

        @staticmethod
        def Process(pid: int) -> SimpleNamespace:
            return SimpleNamespace(name=lambda: f"p{pid}", create_time=lambda: created(pid))

        @staticmethod
        def pid_exists(pid: int) -> bool:
            return pid == _ROOT or (children or {})[pid][2]

    tree = {_ROOT: (1, 900), 15: (6, 30), **{pid: row[:2] for pid, row in (children or {}).items()}}
    monkeypatch.setattr(execution, "psutil", Processes)
    monkeypatch.setattr(meter, "process_start", lambda pid: tree[pid][0])
    monkeypatch.setattr(meter, "private_bytes", lambda pid=None: tree[pid or _ROOT][1])
    minute = [0]
    samples = execution.MemorySamples(
        lambda: datetime(2026, 12, 3, tzinfo=UTC) + timedelta(minutes=minute[0])
    )
    log = tmp_path / execution.EXECUTION_DIRECTORY / execution.MEMORY_FILE
    with caplog.at_level(logging.WARNING, logger=execution.__name__):
        for minute[0], boundary in ((2, "idle_suspension"), (30, "deep_retirement")):
            with transition:  # the dispatcher's lock, held through each transition
                samples.take(boundary)
        minute[0] = 45  # admission is open again before the records are appended
        assert not log.exists() and locked == [True, True]
        samples.keep(execution.CpuBudgetStore(tmp_path))
    if kept is None:
        assert not log.exists()
        assert caplog.text.count("the memory reading was omitted") == 2
        return
    rows = [
        execution.MemoryBoundary.model_validate_json(row) for row in log.read_bytes().splitlines()
    ]
    unlabelled = [(row.pid, row.name, row.private_bytes) for row in rows[0].unlabelled]
    unread = [(row.pid, row.name, row.kind) for row in rows[0].unread]
    assert [(row.boundary, row.at.minute) for row in rows] == [
        ("idle_suspension", 2),
        ("deep_retirement", 30),
    ]
    assert rows[0].kinds == {} and (unlabelled, unread) == (
        [(_ROOT, f"p{_ROOT}", 900), *kept[0]],
        kept[1],
    )
    assert rows[1].model_dump(exclude={"boundary", "at"}) == rows[0].model_dump(
        exclude={"boundary", "at"}
    )


def _quiet_host() -> tuple:
    """The default budget on a quiet 16-processor Host: a 12-core grant."""
    from alphalattice.evidence.alternative_evidence.runtime.execution import CpuBudget, MachineLoad

    quiet = MachineLoad(
        processors=16,
        busy_processors=0,
        total_memory_bytes=0,
        available_memory_bytes=0,
        preparations_running=0,
    )
    return CpuBudget(), quiet


def _tree(held: list, leases=None) -> TreeMemory:
    """A Host tree of 10 bytes that reads as holding `held`'s one entry, bound to `leases`."""
    memory = TreeMemory("host", 10, "observe")
    memory.read_bytes = lambda: held[0]
    if leases is not None:
        leases.bind_tree_memory(lambda: memory)
    return memory


def _waits(monkeypatch, leases) -> Queue:
    """Each wait in the lease's line, by the waiting thread's name, as it begins."""
    begun: Queue = Queue()
    wait_for = leases._turn.wait_for

    def mark(predicate):
        begun.put(current_thread().name)
        return wait_for(predicate)

    monkeypatch.setattr(leases._turn, "wait_for", mark)
    return begun


@pytest.mark.proves("alternative_evidence.the_dailys_task_waits_at_most_one_stage_for_cores")
@pytest.mark.parametrize(
    ("rule", "yields"),
    [
        ("a shared daily waiter", True),
        ("a daily waiter refused for memory", False),
        ("memory refused at the holder's boundary", False),
        ("a daily waiter never admitted to share", False),
        ("a daily holder", False),
        ("a holder admitted alone", False),
        ("a stopping host", False),
    ],
)
def test_a_holder_yields_only_to_a_daily_waiter_admitted_beside_it(
    monkeypatch, rule: str, yields: bool
) -> None:
    """An ordinary holder gives its cores back at a work boundary only to the Daily's Task
    admitted to share them; a memory refusal at admission or reread at the boundary, a Daily
    holder, a holder alone and a stopping Host each keep the holder running until its end."""
    from alphalattice.capabilities.domain_contracts.host_stop import host_stop_scope
    from alphalattice.evidence.alternative_evidence.runtime.execution import TaskCpuLeases
    from alphalattice.kernel.resources import current_resource_lease, use_resource_lease

    budget, quiet = _quiet_host()
    leases = TaskCpuLeases()
    begun = _waits(monkeypatch, leases)
    holder_rank = "daily" if rule == "a daily holder" else "ordinary"
    waiter = {
        "places": 1 if rule == "a daily waiter never admitted to share" else 2,
        "alone": rule == "a daily waiter refused for memory",
    }
    order: list[str] = []

    def daily() -> None:
        with leases.lease(UUID(int=2), 13, policy=(budget, quiet), rank="daily", **waiter):
            order.append("daily")

    run = Thread(target=daily, name="daily")
    with leases.lease(
        UUID(int=1),
        13,
        policy=(budget, quiet),
        rank=holder_rank,
        alone=rule == "a holder admitted alone",
    ):
        assert begun.get(timeout=5) == "MainThread"  # the holder took the whole grant
        run.start()
        assert begun.get(timeout=5) == "daily"
        answers: list[bool] = []
        holder = current_resource_lease()

        def at_boundary() -> None:  # the holder's own context, on a thread a deadlock cannot hold
            with use_resource_lease(holder), host_stop_scope(lambda: rule == "a stopping host"):
                answers.append(
                    leases.yield_at_work_item(
                        admits=lambda: rule != "memory refused at the holder's boundary"
                    )
                )

        boundary = Thread(target=at_boundary, daemon=True)
        boundary.start()
        boundary.join(5)
        assert not boundary.is_alive(), "the holder never came back from its work boundary"
        yielded = answers[0]
        order.append("holder's next stage")
    run.join(5)
    assert not run.is_alive()
    assert yielded is yields
    assert order == (
        ["daily", "holder's next stage"] if yields else ["holder's next stage", "daily"]
    )


@pytest.mark.proves("alternative_evidence.task_leases_reserve_the_host_tree_budget")
@pytest.mark.parametrize(
    ("held", "rank", "together"),
    [(6, "ordinary", False), (None, "ordinary", False), (2, "ordinary", True), (6, "daily", True)],
    ids=[
        "estimates over the budget",
        "an unread tree",
        "estimates within it",
        "the daily's own admission",
    ],
)
def test_a_task_whose_estimate_does_not_fit_waits_for_a_release(
    monkeypatch, held: int | None, rank: str, together: bool
) -> None:
    """Two Tasks whose reservations together pass the tree's budget run one after the other,
    though cores are free and the first has not grown yet; within the budget they run together,
    and the Daily's Task keeps its own memory admission."""
    from alphalattice.evidence.alternative_evidence.runtime.execution import TaskCpuLeases

    budget, quiet = _quiet_host()
    leases = TaskCpuLeases()
    unread = "the Host's tree could not be read against its 10 bytes"
    _tree([held], leases)
    begun = _waits(monkeypatch, leases)
    first, second = UUID(int=1), UUID(int=2)
    order: list[str] = []
    waits: list[str | None] = []

    def join() -> None:
        with leases.lease(second, 6, 2, policy=(budget, quiet), rank=rank, reserve=3):
            waits.append(leases.memory_wait(second))
            order.append("second starts")

    run = Thread(target=join, name="second")
    with leases.lease(first, 6, 2, policy=(budget, quiet), reserve=3):
        assert begun.get(timeout=5) == "MainThread"
        run.start()
        assert begun.get(timeout=5) == "second"
        if together:
            run.join(5)
        assert run.is_alive() is not together  # a waiter held for memory never passes its wait
        order.append("first ends")
    run.join(5)
    assert not run.is_alive()
    assert order == (
        ["second starts", "first ends"] if together else ["first ends", "second starts"]
    )
    held_for = (
        unread
        if held is None
        else "the Host's tree may reach 12 of its 10 bytes beside 1 admitted Task(s)"
    )
    assert waits == [None if together else held_for]


@pytest.mark.proves("alternative_evidence.task_leases_reserve_the_host_tree_budget")
def test_a_waiter_reserves_from_the_tree_its_grant_reads(monkeypatch) -> None:
    """A Task's reservation is taken from the reading its grant decides on, never one taken
    before its wait: the held bytes that rise while it waits narrow what it reserves."""
    from alphalattice.evidence.alternative_evidence.runtime.execution import TaskCpuLeases

    budget, quiet = _quiet_host()
    leases, held = TaskCpuLeases(), [4]
    _tree(held, leases)
    begun = _waits(monkeypatch, leases)
    seen: list[tuple[object, int]] = []

    def room(reading, cores: int) -> int:  # what is left under 8 of the 10 bytes
        seen.append((reading, cores))
        return max(0, 8 - reading[0])

    def join() -> None:
        with leases.lease(UUID(int=2), 6, 2, policy=(budget, quiet), reserve=room):
            seen.append(("granted", 0))

    run = Thread(target=join, name="second")
    with leases.lease(UUID(int=1), 6, 2, policy=(budget, quiet), reserve=3):
        assert begun.get(timeout=5) == "MainThread"
        run.start()
        assert begun.get(timeout=5) == "second"
        held[0] = 6  # the tree grows while the second waits
    run.join(5)
    assert not run.is_alive()
    assert seen[0][0] == (4, 10) and seen[-2][0] == (6, 10) and seen[-1] == ("granted", 0)
    assert leases.memory_wait(UUID(int=2)) is None  # released with its lease


@pytest.mark.proves("alternative_evidence.task_leases_reserve_the_host_tree_budget")
@pytest.mark.parametrize("used", [False, True], ids=["not used yet", "used"])
@pytest.mark.parametrize("first", ["buffer", "study"])
def test_a_buffer_and_a_study_are_each_charged_once_in_one_ledger(
    monkeypatch, first: str, used: bool
) -> None:
    """The tree holds 2 of its 10 bytes, a buffer takes 5 and a study 3: whichever comes second
    fits exactly, one byte more does not, and the first counts once, used or not. A buffer alone
    never holds back a first study, a refused one answers at once, and a release wakes a waiter."""
    from alphalattice.evidence.alternative_evidence.runtime.execution import TaskCpuLeases

    leases, held = TaskCpuLeases(), [2]
    memory, refused, started, wait = _tree(held, leases), Queue(), [], leases._turn.wait
    # A Condition waits only once its predicate has refused the waiter.
    monkeypatch.setattr(
        leases._turn, "wait", lambda left=None: refused.put(current_thread().name) or wait(left)
    )

    def study(task: int, reserve: int):
        return leases.lease(UUID(int=task), 4, 3, policy=_quiet_host(), reserve=reserve)

    def join() -> None:
        with study(2, 4):
            started.append(leases.memory_wait(UUID(int=2)))

    if first == "study":
        with study(1, 3):
            held[0] += 3 * used
            with ThreadPoolExecutor(1) as pool, leases._turn:  # it never waits for the line
                assert pool.submit(memory.reserve, 6).result(5).outcome == "refused"
            assert memory.reserve(5).outcome == "admitted"
        return
    buffer = memory.reserve(5)
    held[0] += 5 * used
    with study(1, 9):  # a first study starts past the budget, with only a buffer beside it
        pass
    with study(1, 0), study(3, 3):
        assert leases.memory_wait(UUID(int=3)) is None
    run = Thread(target=join, name="second")
    with study(1, 0):
        run.start()
        assert refused.get(timeout=5) == "second" and started == []
        held[0] = 2
        buffer.release()  # its bytes come back: the waiting study fits
        run.join(5)
        assert started == ["the Host's tree may reach 11 of its 10 bytes beside 1 admitted Task(s)"]


@pytest.mark.proves("alternative_evidence.task_leases_reserve_the_host_tree_budget")
def test_the_ledger_takes_a_new_base_only_once_it_is_empty() -> None:
    """What the tree held at the first reservation stands until the last of the group is released,
    and an incomplete reading admits nothing, by its own reason."""
    held: list = [6]
    memory = _tree(held)
    earlier, later = memory.reserve(1), memory.reserve(1)
    held[0] = 2
    earlier.release()
    assert memory.reserve(4).outcome == "refused"  # 6 held at the first, 1 reserved, 4 more
    last = memory.reserve(3)
    assert last.outcome == "admitted"
    later.release()
    last.release()
    assert memory.reserve(8).outcome == "admitted"  # a new group starts from the 2 held now
    held[0] = "2 processes unread"
    assert memory.reserve(1).why == held[0]


@pytest.mark.proves("alternative_evidence.the_dailys_task_waits_at_most_one_stage_for_cores")
def test_a_waiter_that_must_run_alone_waits_for_a_parked_task_to_end(monkeypatch) -> None:
    """A Task parked behind the Daily's Task still counts as running: a later waiter refused
    for memory waits until the parked Task has resumed and ended, never only for the active
    grants to empty."""
    from alphalattice.evidence.alternative_evidence.runtime.execution import TaskCpuLeases

    budget, quiet = _quiet_host()
    leases = TaskCpuLeases()
    begun = _waits(monkeypatch, leases)
    parked, sibling, daily, solo = (UUID(int=n) for n in range(1, 5))
    order: list[str] = []
    gates = {name: Event() for name in ("sibling ends", "daily ends", "parked ends")}
    daily_waits, resumed, daily_holds = Event(), Event(), Event()

    def hold(task: UUID, name: str, **kwargs) -> None:
        with leases.lease(task, 13, 2, policy=(budget, quiet), **kwargs):
            order.append(f"{name} runs")
            if name == "daily":
                daily_holds.set()
            if name == "parked":
                assert daily_waits.wait(5)
                order.append(f"parked yields: {leases.yield_at_work_item()}")
                order.append(f"parked resumes beside {len(leases._leases) - 1}")
                resumed.set()
            if (gate := gates.get(f"{name} ends")) is not None:
                assert gate.wait(5)

    runs = {
        "sibling": Thread(target=hold, args=(sibling, "sibling"), name="sibling"),
        "parked": Thread(target=hold, args=(parked, "parked"), name="parked"),
    }
    runs["sibling"].start()
    assert begun.get(timeout=5) == "sibling"
    runs["parked"].start()
    assert begun.get(timeout=5) == "parked"  # the two share the whole grant
    runs["daily"] = Thread(
        target=hold, args=(daily, "daily"), kwargs={"rank": "daily"}, name="daily"
    )
    runs["daily"].start()
    assert begun.get(timeout=5) == "daily"
    daily_waits.set()
    assert begun.get(timeout=5) == "parked"  # it gave way and waits behind the Daily
    # A waiter's begun signal shows only that it began to wait: the Daily, woken by the yield,
    # holds the parked Task's cores before the solo waiter arrives and holders() is read.
    assert daily_holds.wait(5)
    runs["solo"] = Thread(
        target=hold, args=(solo, "solo"), kwargs={"rank": "daily", "alone": True}, name="solo"
    )
    runs["solo"].start()
    assert begun.get(timeout=5) == "solo"
    assert leases.holders() == (sibling, parked, daily)  # parked, it still counts as running
    gates["daily ends"].set()
    runs["daily"].join(5)
    assert resumed.wait(5)  # back on the Daily's cores, beside its sibling
    gates["sibling ends"].set()
    runs["sibling"].join(5)
    gates["parked ends"].set()
    for run in runs.values():
        run.join(5)
        assert not run.is_alive()
    # The Daily runs on the parked Task's cores; the parked Task resumes once the Daily ends, and
    # the waiter that must run alone, queued behind it, starts only after every admitted Task.
    assert order == [
        "sibling runs",
        "parked runs",
        "daily runs",
        "parked yields: True",
        "parked resumes beside 1",
        "solo runs",
    ]
