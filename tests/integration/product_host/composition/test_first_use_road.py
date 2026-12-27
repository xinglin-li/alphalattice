"""The strategies a first use serves, read from its record."""

from datetime import date
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest

from alphalattice.control.product_host.composition.first_use_road import (
    first_use_serves,
    first_use_strategies,
)
from alphalattice.control.product_host.composition.strategy_file_start import example_file
from alphalattice.control.product_host.composition.task_kinds import DECISION_ADVANCEMENT_SCHEMA
from alphalattice.interface.local_application.goals import NASDAQ_100

TEST_SOURCE = "src/alphalattice/control/product_host/composition/first_use_road.py"


@pytest.mark.proves("product_host.a_first_uses_date_is_its_own_strategys")
def test_a_first_uses_date_is_kept_for_the_strategy_it_serves() -> None:
    """Its record names that strategy; another its session updates keeps the latest session."""
    activation, own_day, later = (uuid4() for _ in range(3))

    def update(package: str, target: str) -> SimpleNamespace:
        payload = {"plan": {"package_id": package, "target": target}}
        given = SimpleNamespace(input_schema_id=DECISION_ADVANCEMENT_SCHEMA, payload=payload)
        return SimpleNamespace(input=given, task_kind="update")

    tasks = {own_day: update("BY_A_PERSON", "2026-08-11"), later: update("ANOTHER", "2026-08-12")}
    ran = [{"operation": "RESEARCH_UPDATE_RUN", "task_id": str(task)} for task in tasks]
    ran.append({"operation": "RESEARCH_UPDATE_RUN", "task_id": None})
    started = {"operation": "STRATEGY_ACTIVATE_RUN", "task_id": str(activation)}
    stopped = {"operation": "STRATEGY_ACTIVATE_RUN", "task_id": str(uuid4())}
    held = {"held_update": {"package": "HELD"}}

    def activated(task: UUID, _stage: str) -> dict[str, str]:
        if task != activation:
            raise ValueError("strategy_activation.result_unreadable")
        return {"strategy_package_id": "ITS_OWN"}

    for record, serves in (
        ([], set()),
        (ran, {"BY_A_PERSON"}),
        ([stopped, *ran], {"BY_A_PERSON"}),
        ([started, *ran], {"ITS_OWN"}),
        ([held, *ran], {"HELD"}),
    ):
        store = SimpleNamespace(first_use_attributed=lambda _goal, kept=record: kept)
        registry = SimpleNamespace(task=tasks.__getitem__)
        host = SimpleNamespace(
            goals=SimpleNamespace(store=store),
            activation_task=SimpleNamespace(readback=activated),
            workspace_session=SimpleNamespace(task_control_registry=registry),
        )
        declared = SimpleNamespace(target_date=date(2026, 8, 12), first_use_list=NASDAQ_100)
        goal = SimpleNamespace(goal_id=UUID(int=7), declaration=declared)
        assert first_use_strategies(host, goal) == serves, record
        for package in ("ITS_OWN", "HELD", "BY_A_PERSON", "ANOTHER"):
            started_now = {"strategy_package_id": package}
            assert first_use_serves(host, goal, started_now, None) is (package in serves), record
            assert first_use_serves(host, goal, started_now, str(goal.goal_id))
            assert not first_use_serves(host, goal, started_now | {"book_task_id": "a"}, "8") or (
                package in serves
            )
    # It serves none yet: the book it ran is its own, and the file it starts with.
    record[:] = [{"operation": "RUN", "task_id": "its book"}]
    for started_now, its_own in (
        ({"strategy_package_id": "P", "book_task_id": "its book"}, True),
        ({"strategy_package_id": "P", "book_task_id": "a person's book"}, False),
        ({"strategy_package_id": example_file().runs_as}, True),
        ({"strategy_package_id": "a person's file"}, False),
    ):
        assert first_use_serves(host, goal, started_now, None) is its_own, started_now
