"""A Task's kept workers start only within the room the Host's tree leaves under its ceiling."""

from __future__ import annotations

from types import SimpleNamespace
from uuid import UUID

import pytest

from alphalattice.control.observation_runtime.telemetry.process_metrics import ProcessCapacityError
from alphalattice.control.product_host.composition import application_session as session
from alphalattice.evidence.alternative_evidence.runtime import execution
from alphalattice.kernel.execution.spawn import TreeMemory

TEST_SOURCE = "src/alphalattice/control/product_host/composition/application_session.py"


@pytest.fixture
def admitted(monkeypatch):
    """The Host's admission of up to eight kept workers at held bytes, an unread or incomplete
    reading, or None for no budget."""

    def at(held: int | str | None):
        monkeypatch.setattr(
            session, "current_resource_lease", lambda: SimpleNamespace(holder="study")
        )
        monkeypatch.setattr(session, "cpu_width", lambda: 16)
        monkeypatch.setattr(session, "worker_processes", lambda _cores, inline_if_full=False: 8)
        tree = SimpleNamespace(budget_bytes=None if held is None else 10_000_000_000)
        monkeypatch.setattr(session.spawn, "tree_memory", lambda _kind: tree)
        missed = [{"pid": 1, "name": "python.exe", "kind": None}] if held == "incomplete" else []
        reading = None if held == "unread" else {"private_bytes": 4_000_000_000, "unread": missed}
        if isinstance(held, int):
            reading = {"private_bytes": held, "unread": []}
        monkeypatch.setattr(session, "memory_reading", lambda: reading)
        return session._admit_kept_workers()

    return at


@pytest.mark.parametrize(
    ("held", "outcome"),
    [
        pytest.param(7_626_080_256, 3, id="the-journey-host"),
        pytest.param(None, 8, id="no-budget"),
        pytest.param(8_300_000_000, "spawn.kept_workers_unfittable", id="room-for-one"),
        pytest.param("unread", "spawn.kept_workers_unread", id="reading-unread"),
        pytest.param("incomplete", "spawn.kept_workers_unread", id="reading-incomplete"),
    ],
)
@pytest.mark.proves("product_host.kept_workers_fit_the_host_tree")
def test_kept_workers_start_within_the_room_the_host_tree_leaves(admitted, held, outcome):
    """requirement: kept workers start within the room beside the held bytes, else by name none."""
    if isinstance(outcome, str):
        with pytest.raises(ProcessCapacityError, match=outcome):
            admitted(held)
    else:
        admission = admitted(held)
        assert admission is not None and admission.width == outcome


@pytest.mark.proves("product_host.kept_workers_fit_the_host_tree")
def test_a_study_reserves_the_width_its_workers_start_with(admitted):
    """requirement: a study reserves its admitted workers at the registered bytes of each."""
    width, each = admitted(7_626_080_256).width, session.spawn.kept_worker_bytes()
    assert session._width_beside((7_626_080_256, 10_000_000_000), 8) == width == 3
    assert session.tree_reservation(session.RESEARCH_EXPERIMENT_TASK_KIND, width) == 3 * each
    assert session.tree_reservation(session.RESEARCH_EXPERIMENT_TASK_KIND, "unread") == 0
    assert session.tree_reservation("workspace_preparation", width) == 0


@pytest.mark.parametrize(
    ("granted", "held", "width"),
    [
        pytest.param(3, 7_626_080_256, 3, id="its-own-workers-count-once"),
        pytest.param(8, 9_500_000_000, 6, id="the-room-went-since-its-grant"),
    ],
)
@pytest.mark.proves("product_host.kept_workers_fit_the_host_tree")
def test_workers_start_within_the_grant_and_the_room_read_now(
    admitted, monkeypatch, granted, held, width
):
    """requirement: a Task's workers start within its granted width and the room read now."""
    monkeypatch.setitem(session._KEPT_WIDTHS, "study", granted)
    assert admitted(held).width == width


@pytest.mark.proves("product_host.kept_workers_fit_the_host_tree")
def test_the_host_binds_its_one_reading_to_the_ledger_its_tasks_reserve_in(monkeypatch):
    """requirement: a Task's lease and a buffer charge the serving tree's ledger by the one
    meter's private bytes, and an incomplete reading admits neither, by its reason."""
    memory, leases = TreeMemory("host", 10, "observe"), execution.TaskCpuLeases()
    reading = {"private_bytes": 4, "unread": []}
    monkeypatch.setattr(session, "TASK_LEASES", leases)
    monkeypatch.setattr(session, "memory_reading", lambda: reading)
    monkeypatch.setattr(session.spawn, "host_tree_memory", lambda: memory)
    for install in ("install_kept_worker_admission", "install_memory_check"):
        monkeypatch.setattr(session, install, lambda _check: None)
    session.install_task_worker_admission()
    policy = execution.CpuBudget(), execution.machine_load(sample_busy=False)
    with leases.lease(UUID(int=1), 1, policy=policy, reserve=3):
        assert memory.reserve(4).outcome == "refused"
    assert memory.reserve(6).outcome == "admitted"
    reading["unread"].append({"pid": 1})
    assert memory.reserve(1).why == "the Host's tree read is incomplete: 1 processes unread"
