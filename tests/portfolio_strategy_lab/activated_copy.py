"""Serve the current product's prepared strategy book through an offline activation journey."""

from __future__ import annotations

import gc
import json
import socket
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest

from alphalattice.capabilities.alpha_modeling.runtime.service import AlphaModelRuntimeService
from alphalattice.capabilities.domain_contracts.waits import wait_until
from alphalattice.control.product_host.composition.local_web_session import (
    LocalPortfolioWebSession,
)
from alphalattice.control.task_control.contracts import TaskRecord
from alphalattice.foundation.market_data_ops.sources.providers import MarketDataProvider
from alphalattice.interface.local_application.cli import main
from alphalattice.interface.local_application.portfolio_research import (
    PortfolioResearchOperationRequest,
)
from alphalattice.investment.portfolio_strategy_lab.application.advancement_task import (
    ADVANCEMENT_TASK_KIND,
)
from alphalattice.kernel.execution.events import EVENTS
from devtools.evaluation.golden_workspaces import remove_tree
from tests.portfolio_strategy_lab.host_requests import _activation_result
from tests.portfolio_strategy_lab.local_web_support import _json

PACKAGE = "RETURN_G6_MU_ONLY"
"""The installed Rebound Return Book."""


def end_preparation_goal(live: LocalPortfolioWebSession) -> None:
    """End the builder's dated first-use delegation before exercising a person's forward path."""
    first = live.operations.goals.first_use()
    if first is None or first.state != "OPEN":
        return
    answer = _json(
        live,
        "/api/goals/abandon",
        method="POST",
        payload={"goal_id": str(first.goal_id), "change_reason": "Prepared the test book"},
    )
    assert answer["state"] == "ABANDONED", answer


@contextmanager
def forward_copy(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    *,
    workspace: Path,
    provider: MarketDataProvider | None = None,
    provider_from: Callable[[Path], MarketDataProvider] | None = None,
    clock: Callable[[], datetime],
) -> Iterator[
    tuple[
        LocalPortfolioWebSession,
        Callable[..., tuple[int, dict]],
        Callable[[str], dict[str, int]],
    ]
]:
    """A copy of the research installation, its strategy activated by a person, offline: the
        provider's yfinance module absent, the membership source refusing, no socket off the machine
        and no model fitted. Yields the Host, the real CLI on it and a Task's attempts by stage
    . `provider_from` builds the provider from the copy before the Host opens it."""

    # The provider's yfinance module is absent: every fetch refuses, `data.provider_unavailable`.
    monkeypatch.setitem(sys.modules, "yfinance", None)
    connect = socket.socket.connect

    def loopback(self: socket.socket, address: Any) -> None:
        host = address[0] if isinstance(address, tuple) else address
        assert host in {"127.0.0.1", "localhost", "::1"}, f"the test reached {address}"
        connect(self, address)

    monkeypatch.setattr(socket.socket, "connect", loopback)

    def no_fit(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("a forward update's resume fits no model")

    monkeypatch.setattr(AlphaModelRuntimeService, "fit", no_fit)
    backup_root = tmp_path / "backups"
    monkeypatch.setenv("ALPHALATTICE_BACKUP_ROOT", str(backup_root))
    (workspace / "runtime/local-research-connection.json").unlink(missing_ok=True)
    if provider_from is not None:
        provider = provider_from(workspace)
    live = LocalPortfolioWebSession.from_workspace(workspace, clock=clock)
    live.data_provider = provider
    live.data_source_loader = no_membership_source
    live.start()
    try:
        end_preparation_goal(live)
        registry = live.session.task_control_registry
        offered = live.operations.execute(
            PortfolioResearchOperationRequest(operation="CONTROLS", strategy_package_id=PACKAGE)
        )["activation"]
        activated = _activation_result(live, offered["next_requests"]["activate"]["task_id"])
        assert activated["status"] == "ACTIVATED", activated

        def cli(*argv: str) -> tuple[int, dict]:
            code = main(
                ["--workspace", str(workspace), "--view", "full", *argv], serve=lambda _: 99
            )
            return code, json.loads(capsys.readouterr().out.strip().splitlines()[-1])

        def attempts(task: str) -> dict[str, int]:
            _record, items = registry.task_with_work_items(UUID(task))
            return {item.stage_id: item.attempt_count for item in items if item.attempt_count}

        yield live, cli, attempts
    finally:
        live.stop()
        gc.collect()
        assert not (left := remove_tree(workspace, tmp_path)), left
        if backup_root.exists():
            assert not (left := remove_tree(backup_root, tmp_path)), left


def no_membership_source(**_kwargs: object) -> object:
    raise ConnectionError("an offline test reads no membership source")


def lifecycle_settled(
    session: LocalPortfolioWebSession, task_id: str, timeout: float = 1800.0
) -> str:
    registry = session.session.task_control_registry

    def ended(_left: float) -> str | None:
        state = str(registry.task(UUID(task_id)).lifecycle.value)
        return state if state in {"SUCCEEDED", "BLOCKED", "CANCELLED"} else None

    return wait_until(ended, timeout=timeout, what=f"Task {task_id} settles")


SETTLE_SECONDS = 360
"""The bound of every wait on a Task reaching its provider stop or its end, sized for a full
run's load (1217-T1-1)."""


def provider_stopped(live) -> TaskRecord:
    """Activation's update attempt, once it stands at its provider stop (1217-T1-1): its Task, read
    by its identity, has left QUEUED and RUNNING and its command no longer runs. It waits on the
    dispatcher's event for that Task alone, published when its command returns, within
    SETTLE_SECONDS; no other work holds it and no tick rescans the registry."""
    registry = live.session.task_control_registry
    (attempt,) = [t.task_id for t in registry.tasks() if t.task_kind == ADVANCEMENT_TASK_KIND]
    deadline = time.monotonic() + SETTLE_SECONDS
    with EVENTS.subscribed(("task", str(attempt))) as returned:  # before the read it is about
        heard = 0
        while (task := registry.task(attempt)).lifecycle.value in {"QUEUED", "RUNNING"} or (
            live.dispatcher.command_running(attempt)
        ):
            left = deadline - time.monotonic()
            heard = returned.wait(heard, timeout=max(left, 0.001), what=f"update attempt {attempt}")
        return task
