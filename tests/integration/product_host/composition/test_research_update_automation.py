"""A person's automatic Daily goes on until they or its own strategies change."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest

from alphalattice.control.product_host.composition import portfolio_operations_results
from alphalattice.control.product_host.composition import research_update_automation as daily
from alphalattice.control.product_host.composition.decision_advancement import PLAN_FIELDS
from alphalattice.control.product_host.composition.portfolio_research_operations import (
    PortfolioResearchOperations,
)
from alphalattice.control.product_host.composition.research_update_automation import (
    ResearchUpdateAutomation,
    ResearchUpdateAutomationSettings,
)
from alphalattice.control.product_host.composition.research_workspace import (
    ResearchWorkspaceExperimentInput,
    ResearchWorkspaceManifest,
)
from alphalattice.control.workspace_runtime.content_store import (
    CommittedIndex,
    ContentAddressedStore,
)
from alphalattice.kernel.identity import canonical_hash
from tests._support.identity_fixtures import fixture_digest
from tests._support.scheduled_workspaces import (
    BOOK,
    BOTH,
    BOTH_ROWS,
    DRAFTED,
    INSTALLED,
    ONE,
    OTHER_RETIRED,
    RETIRED,
    artifact,
    book,
    data,
    drafted,
    score,
    workspace,
)
from tests.portfolio_strategy_lab.host_requests import _json

TEST_SOURCE = "src/alphalattice/control/product_host/composition/research_update_automation.py"
pytestmark = pytest.mark.proves("product_host.a_schedule_stops_only_for_its_own_strategies_change")

THIRD = "RESEARCH_" + "B" * 32
STUDIED = workspace(
    experiment_inputs=(
        ResearchWorkspaceExperimentInput(input_id="study", binding_hash=fixture_digest("s")),
    )
)
REBUILT = {"strategy_artifacts": (artifact("books-again"),)}
AGAIN = workspace(decision_updates=(book(BOOK, "again"),))
OTHER_DATA = workspace(data_update=data("with-a-persons-factor"))
DRAFTED_ALONE = {
    "strategy_artifacts": (),
    "score_inputs": (score(DRAFTED, "G9"),),
    "decision_updates": (book(DRAFTED, "second"),),
}
THREE_ROWS = {
    "score_inputs": (*BOTH_ROWS["score_inputs"], score(THIRD, "G4")),
    "decision_updates": (*BOTH_ROWS["decision_updates"], book(THIRD, "third")),
}
THREE = workspace(research_strategies=(drafted("ACTIVE"), drafted("ACTIVE", THIRD)), **THREE_ROWS)


@pytest.mark.parametrize(
    ("before", "named", "after", "changed"),
    [
        pytest.param(ONE, (BOOK,), INSTALLED, [], id="another-installed"),
        pytest.param(ONE, (BOOK,), BOTH, [], id="another-activated"),
        pytest.param(BOTH, (BOOK,), OTHER_RETIRED, [], id="another-retired"),
        pytest.param(ONE, (BOOK,), STUDIED, [], id="a-studys-inputs-published"),
        pytest.param(
            BOTH,
            (DRAFTED,),
            workspace(research_strategies=(drafted("ACTIVE"),), **BOTH_ROWS, **REBUILT),
            [],
            id="the-installed-books-rebuilt-beside-a-drafted-one",
        ),
        pytest.param(
            ONE,
            (BOOK,),
            workspace(**REBUILT),
            [(BOOK, ["installation"])],
            id="its-installed-books-rebuilt",
        ),
        pytest.param(
            ONE, (BOOK,), AGAIN, [(BOOK, ["decision_updates"])], id="activated-from-another-book"
        ),
        pytest.param(
            ONE,
            (BOOK,),
            workspace(score_inputs=(score(BOOK, "G2"), score(BOOK, "G6"))),
            [(BOOK, ["score_inputs"])],
            id="its-list-of-components-changed",
        ),
        pytest.param(
            ONE, (BOOK,), RETIRED, [(BOOK, ["score_inputs", "decision_updates"])], id="retired"
        ),
        pytest.param(
            BOTH,
            (BOOK, DRAFTED),
            INSTALLED,
            [(DRAFTED, ["score_inputs", "decision_updates", "installation"])],
            id="one-of-its-two-retired",
        ),
        pytest.param(
            ONE, (BOOK,), OTHER_DATA, [(None, ["data_update"])], id="the-data-it-reads-changed"
        ),
    ],
)
def test_a_schedule_stops_only_for_its_own_change_and_names_it(
    before: ResearchWorkspaceManifest,
    named: tuple[str, ...],
    after: ResearchWorkspaceManifest,
    changed: list[tuple[str | None, list[str]]],
) -> None:
    """Set over one declaration and read on the next, it stands, or names the rows that moved."""
    setting = ResearchUpdateAutomationSettings.create(
        rows=daily.daily_rows(before, named),
        previous_hash=None,
        enabled=True,
        package_ids=named,
        chosen_by="HUMAN",
    )
    moved = daily.what_moved(setting, after)
    assert [(entry["strategy_package_id"], entry["rows"]) for entry in moved] == changed


@pytest.mark.parametrize(
    ("sealed", "named", "now", "joined"),
    [
        pytest.param(ONE, (BOOK,), ONE, True, id="nothing-since"),
        pytest.param(ONE, (BOOK,), INSTALLED, True, id="another-installed"),
        pytest.param(ONE, (BOOK,), BOTH, True, id="another-installed-and-activated"),
        pytest.param(INSTALLED, (BOOK,), BOTH, True, id="another-activated"),
        pytest.param(ONE, (BOOK,), THREE, True, id="two-more-installed-and-activated"),
        pytest.param(BOTH, (BOOK, DRAFTED), THREE, True, id="a-third-beside-its-two"),
        pytest.param(BOTH, (BOOK,), OTHER_RETIRED, False, id="another-retired"),
        pytest.param(ONE, (BOOK,), STUDIED, False, id="a-studys-inputs-published"),
        pytest.param(ONE, (BOOK,), AGAIN, False, id="activated-from-another-book"),
        pytest.param(ONE, (BOOK,), OTHER_DATA, False, id="the-data-it-reads-changed"),
        pytest.param(ONE, (BOOK,), RETIRED, False, id="retired"),
        pytest.param(
            workspace(**DRAFTED_ALONE, research_strategies=(drafted("ACTIVE"),)),
            (DRAFTED,),
            workspace(
                strategy_artifacts=(),
                score_inputs=None,
                decision_updates=None,
                research_strategies=(drafted("RETIRED"),),
            ),
            False,
            id="the-only-strategy-retired",
        ),
    ],
)
def test_an_older_seal_stands_only_where_the_declaration_can_be_rebuilt(
    sealed: ResearchWorkspaceManifest,
    named: tuple[str, ...],
    now: ResearchWorkspaceManifest,
    joined: bool,
) -> None:
    """The whole declaration's hash proves its own rows stand only where others joined since."""
    assert daily.only_others_joined(sealed.manifest_hash, named, now) is joined


def test_every_field_the_dailys_plan_binds_is_sealed_or_names_no_strategy() -> None:
    """A field the Daily's plan comes to bind is sealed here or named as one no schedule reads."""
    rows = daily.daily_rows(BOTH, (BOOK,))
    assert set(PLAN_FIELDS) - {*rows[""], *rows[BOOK]} == {
        "default_score_source_mode",
        "default_strategy_package_id",
        "experiment_inputs",
        "strategy_installation",
    }


PLAN, RUN = "RESEARCH_UPDATE_PLAN", "RESEARCH_UPDATE_RUN"
ON, STOPPED = "ENABLED_SERVICE_LIFETIME", "SETTINGS_REAPPROVAL_REQUIRED"


class _Hosts:
    """The Hosts of one workspace in turn: its real settings index, a set clock, and what each
    Host's automation asked for."""

    def __init__(self, root: Path) -> None:
        self.index = CommittedIndex(root, ContentAddressedStore(root, uri_prefix="test://daily"))
        self.now = datetime(2026, 9, 9, 22, 30, tzinfo=UTC)
        self.asked: list[tuple[str, str | None]] = []
        self.answer: Callable[[str], dict[str, object]] = lambda _: {"status": "NOTHING_DUE"}

    def host(self, manifest: ResearchWorkspaceManifest) -> ResearchUpdateAutomation:
        def execute(request: Any) -> dict[str, object]:
            self.asked.append((request.operation, request.strategy_package_id))
            return self.answer(request.operation)

        return ResearchUpdateAutomation(
            index=self.index,
            manifest=manifest,
            installed_package_ids=(BOOK, DRAFTED),
            clock=lambda: self.now,
            execute=execute,
        )

    def next_day(self, automation: ResearchUpdateAutomation) -> list[str | None]:
        """The strategies the Host's own cycles plan once the next session's data is ready."""
        self.asked.clear()
        self.now += timedelta(days=1)
        for _ in range(3):
            automation._cycle()
        return [package for operation, package in self.asked if operation == PLAN]

    def next_start(self, manifest: ResearchWorkspaceManifest) -> tuple[str, bool]:
        """A new Host's own start: the schedule's status, and whether it asked for a plan."""
        self.asked.clear()
        automation = self.host(manifest)
        automation.start()
        try:
            automation._cycle()  # with the worker's own first cycle, whichever comes first
            return str(automation.readback()["status"]), bool(self.asked)
        finally:
            assert automation.close(timeout=None)


@pytest.mark.parametrize(
    ("changes", "status"),
    [
        pytest.param(
            {"research_strategies": (drafted("INSTALLED"),)},
            "ENABLED_SERVICE_LIFETIME",
            id="another-strategy-installed",
        ),
        pytest.param(
            {"data_update": data("another-catalog")},
            "SETTINGS_REAPPROVAL_REQUIRED",
            id="the-data-it-reads-changed",
        ),
    ],
)
def test_an_automatic_daily_outlives_another_strategys_installation(
    live, monkeypatch, changes, status
):
    """The running Host's schedule for one book, as it hands over the changed declaration."""
    operations = live.operations
    monkeypatch.setattr(operations.automation, "installed", (BOOK,))
    monkeypatch.setattr(operations.automation, "execute", lambda _: {"status": "NOTHING_DUE"})
    operations._hold(ONE)
    path = "/api/research-update/automation"
    on = {"automation_enabled": True, "automation_package_ids": [BOOK]}
    assert _json(live, path, method="POST", payload=on)["status"] == "ENABLED_SERVICE_LIFETIME"
    operations._hold(workspace(**changes))
    assert _json(live, path)["status"] == status


def _saved_by_0_2_15_2(hosts: _Hosts, manifest: ResearchWorkspaceManifest, *, on: bool) -> None:
    """The settings entry as that release wrote it: sealed over the whole manifest's hash."""
    payload: dict[str, object] = {
        "workspace_manifest_hash": manifest.manifest_hash,
        "previous_hash": None,
        "enabled": on,
        "package_ids": [BOOK] if on else [],
        "capital_usd_by_package": {BOOK: 2_500_000.0},
        "chosen_by": "INSTALLED_AGENT",
    }
    payload["content_hash"] = canonical_hash(payload)
    key = canonical_hash(["SETTINGS", None])
    entry = {"key": key, "identity": payload["content_hash"], "payload": payload}
    target = hosts.index.path("research-update-automation", key)
    target.parent.mkdir(parents=True)
    target.write_text(json.dumps(entry, sort_keys=True, separators=(",", ":")), encoding="utf-8")


@pytest.mark.parametrize(
    ("on", "saved_on", "upgraded_on", "later", "status", "asks_at_once"),
    [
        pytest.param(True, ONE, ONE, BOTH, ON, True, id="standing"),
        pytest.param(True, ONE, BOTH, ONE, ON, False, id="stopped-by-another-since-activated"),
        pytest.param(
            True, BOTH, OTHER_RETIRED, INSTALLED, STOPPED, False, id="moved-and-not-provable"
        ),
        pytest.param(False, ONE, BOTH, ONE, "DISABLED", False, id="switched-off"),
    ],
)
def test_an_earlier_releases_setting_is_kept_over_its_own_rows_or_stops_as_it_did(
    tmp_path: Path,
    on: bool,
    saved_on: ResearchWorkspaceManifest,
    upgraded_on: ResearchWorkspaceManifest,
    later: ResearchWorkspaceManifest,
    status: str,
    asks_at_once: bool,
) -> None:
    """The first Host after the upgrade keeps the person's choice over its own rows where they
    are proved to stand, and never touches one they switched off."""
    hosts = _Hosts(tmp_path)
    _saved_by_0_2_15_2(hosts, saved_on, on=on)
    assert hosts.next_start(upgraded_on) == (status, asks_at_once)
    kept = hosts.host(upgraded_on)
    held: Any = kept.readback()["settings"]  # the person's choice as they made it
    assert (held["enabled"], held["package_ids"]) == (on, [BOOK] if on else [])
    assert (held["chosen_by"], held["capital_usd_by_package"]) == (
        "INSTALLED_AGENT",
        {BOOK: 2_500_000},
    )
    # A strategy that joins or leaves later stops nothing it kept, and starts nothing else.
    assert hosts.next_start(later) == (status, asks_at_once)


def test_a_schedule_another_strategy_had_stopped_goes_on_from_the_next_session(
    tmp_path: Path,
) -> None:
    """It runs no missed session, however often the Host restarts."""
    hosts = _Hosts(tmp_path)
    _saved_by_0_2_15_2(hosts, ONE, on=True)
    assert [hosts.next_start(BOTH) for _ in range(2)] == [(ON, False)] * 2
    running = hosts.host(BOTH)
    running.start()
    try:
        assert hosts.next_day(running) == [BOOK]
    finally:
        assert running.close(timeout=None)


@pytest.mark.parametrize("ended", ["SUCCEEDED", "CANCELLED"])
def test_a_schedule_that_goes_on_again_never_runs_an_earlier_day_still_open(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ended: str
) -> None:
    """That day holds it back by name, on a new Host too; once it is finished or cancelled the
    newest due day runs, and none between."""
    hosts = _Hosts(tmp_path)
    _saved_by_0_2_15_2(hosts, ONE, on=True)
    open_day, state, ran = UUID(int=8), ["DEFERRED"], []

    def answer(operation: str) -> dict[str, object]:
        """As the plan's owner does, an undated plan answers an open day first."""
        is_open = state[0] == "DEFERRED"
        target = "2026-09-08" if is_open else hosts.now.date().isoformat()
        if operation == PLAN:
            owner = {"in_flight": {"task_id": str(open_day), "lifecycle": state[0]}}
            plan = {"update_plan_hash": "a" * 64, "target_session": target}
            return {"status": "PLANNED", **plan, **(owner if is_open else {})}
        if operation == RUN:
            ran.append(target)
            return {"status": "REUSED_EXACT", "task_id": None}
        return {"status": state[0], "update": {"target_session": "2026-09-08"}}

    hosts.answer = answer
    assert hosts.next_start(BOTH) == (ON, False)
    for _ in range(2):  # two sessions, each on a Host of its own
        running = hosts.host(BOTH)
        assert hosts.next_day(running) == [BOOK]
        assert ran == []
        held: Any = running.held_by_earlier_days()[BOOK]
        assert held["failure_code"] == "research_update.date_behind_update:2026-09-08"
        assert held["next_requests"]["task"] == {"operation": "STATUS", "task_id": str(open_day)}
    due = running.readback()["next_due_at"]
    state[0] = ended
    if ended == "CANCELLED":  # the person's cancellation, which no worker returns from
        monkeypatch.setattr(portfolio_operations_results, "task_status_body", lambda _: {})
        dispatcher = SimpleNamespace(request_cancel=lambda *_, **__: True, status=lambda _: None)
        host: Any = SimpleNamespace(
            dispatcher=dispatcher,
            data_update=None,
            _stopped_answer=lambda _: {},
            _automation=running,
        )
        PortfolioResearchOperations.cancel(host, open_day)
    else:
        running.command_completed()
    assert running.readback()["next_due_at"] == hosts.now.isoformat() != due
    for _ in range(3):
        running._cycle()
    assert (ran, running.held_by_earlier_days()) == (["2026-09-11"], {})


@pytest.mark.parametrize(
    ("moves_during", "after", "asked", "status"),
    [
        pytest.param(PLAN, BOTH, [PLAN, PLAN, RUN], "ENABLED_SERVICE_LIFETIME", id="plan"),
        pytest.param(RUN, BOTH, [PLAN, RUN, PLAN, RUN], "ENABLED_SERVICE_LIFETIME", id="run"),
        pytest.param(
            PLAN,
            RETIRED,
            [PLAN],
            "SETTINGS_REAPPROVAL_REQUIRED",
            id="its-own-retirement-during-plan",
        ),
    ],
)
def test_a_day_whose_manifest_moves_under_its_cycle_is_planned_again_at_once(
    tmp_path: Path,
    moves_during: str,
    after: ResearchWorkspaceManifest,
    asked: list[str],
    status: str,
) -> None:
    """Another strategy's activation costs the cycle a second plan, never the day; the named
    strategy's own change ends it before anything runs."""
    hosts = _Hosts(tmp_path)
    running = hosts.host(ONE)

    def answer(operation: str) -> dict[str, object]:
        if operation == moves_during and running.manifest is ONE:
            running.manifest = after
            if operation == RUN:
                return {"status": "REFUSED", "failure_code": "research_update.binding_changed"}
        if operation == PLAN:
            return {"status": "PLANNED", "update_plan_hash": "a" * 64}
        return {"status": "REUSED_EXACT", "task_id": None}

    hosts.answer = answer
    running.configure(enabled=True, package_ids=(BOOK,), chosen_by="HUMAN")
    for _ in range(3):
        running._cycle()
    assert [operation for operation, _ in hosts.asked] == asked
    assert running.readback()["status"] == status
