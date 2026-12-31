"""A person's automatic Daily goes on until they or its own strategies change."""

from __future__ import annotations

import json
from collections.abc import Callable
from contextlib import nullcontext, suppress
from datetime import UTC, date, datetime, timedelta
from functools import partial
from pathlib import Path
from threading import Thread
from types import SimpleNamespace
from typing import Any, Literal, cast, get_args
from uuid import UUID

import pytest

from alphalattice.control.data_platform.data_decision_rule import (
    ESCALATE,
    QUARANTINE,
    DataDecisionRule,
    rule_actor_id,
)
from alphalattice.control.data_platform.index_changes import IndexOwes
from alphalattice.control.product_host.composition import (
    data_operations,
    portfolio_operations_results,
)
from alphalattice.control.product_host.composition import research_update_automation as daily
from alphalattice.control.product_host.composition.decision_advancement import (
    PLAN_FIELDS,
    STAGES,
    DecisionAdvancementApplication,
)
from alphalattice.control.product_host.composition.goals import GoalApplication
from alphalattice.control.product_host.composition.plain_refusals import refused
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
    ResearchWorkspaceScoreInput,
    ResearchWorkspaceTakeover,
    publish_research_workspace_manifest,
)
from alphalattice.control.product_host.composition.task_kinds import DECISION_ADVANCEMENT_SCHEMA
from alphalattice.control.product_host.data_preparation.remediation import (
    WorkspaceDataIssueApplication,
    stopped_days,
)
from alphalattice.control.task_control.contracts import TaskLifecycle
from alphalattice.control.workspace_runtime.content_store import (
    CommittedIndex,
    ContentAddressedStore,
)
from alphalattice.foundation.feature_engine.storage.repositories import PanelStateRepository
from alphalattice.foundation.market_data_ops.storage import world_reads
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
from alphalattice.interface.local_application.cli_contract import refusal_words
from alphalattice.interface.local_application.goals import (
    DAILY_NETWORK_ASK,
    DAILY_NETWORK_ASKS,
    INDEX_CHANGE_ASKS,
)
from alphalattice.interface.local_application.portfolio_request_fields.contracts import (
    PortfolioResearchOperation,
)
from alphalattice.interface.local_application.portfolio_research import (
    PortfolioResearchOperationRequest as Request,
)
from alphalattice.interface.local_application.portfolio_research import decision_hash
from alphalattice.kernel.identity import canonical_hash
from alphalattice.markets import market
from alphalattice.protocols.actor_execution import ActorKind
from tests._support.goal_stores import goal_store
from tests._support.identity_fixtures import fixture_digest
from tests._support.portfolio_book_fixtures import advancement_plan_at_venue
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
from tests.feature_engine.panel_workspace import fixture_manifest
from tests.portfolio_strategy_lab.host_requests import _json
from tests.workspace_maintenance.registries import market_on_log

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
        self.ledger = goal_store(root / "goals", "scheduled")
        self.now = datetime(2026, 9, 9, 22, 30, tzinfo=UTC)
        self.asked: list[tuple[str, str | None]] = []
        self.answer: Callable[[str], dict[str, object]] = lambda _: {"status": "NOTHING_DUE"}
        self.published: list[UUID] = []
        self.closing: tuple[str, ...] = ()
        self.owes: IndexOwes = ""

    def host(self, manifest: ResearchWorkspaceManifest) -> ResearchUpdateAutomation:
        def execute(request: Any) -> dict[str, object]:
            self.asked.append((request.operation, request.strategy_package_id))
            return self.answer(request.operation)

        return ResearchUpdateAutomation(
            closing=lambda: self.closing,
            index=self.index,
            manifest=manifest,
            ledger=self.ledger,
            installed_package_ids=(BOOK, DRAFTED),
            clock=lambda: self.now,
            execute=execute,
            published=lambda _: reversed(self.published),
            index_owes=lambda: self.owes,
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


def _saved_by_0_2_15_2(
    hosts: _Hosts,
    manifest: ResearchWorkspaceManifest,
    *,
    on: bool,
    chosen_by: str = "INSTALLED_AGENT",
) -> None:
    """The settings entry as that release wrote it: sealed over the whole manifest's hash."""
    payload: dict[str, object] = {
        "workspace_manifest_hash": manifest.manifest_hash,
        "previous_hash": None,
        "enabled": on,
        "package_ids": [BOOK] if on else [],
        "capital_usd_by_package": {BOOK: 2_500_000.0},
        "chosen_by": chosen_by,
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


@pytest.mark.parametrize(
    "ended", ["SUCCEEDED", "CANCELLED", "BY_ITS_OWN_PLAN", "BY_ANOTHER", "BY_ONE_STOPPED_SHORT"]
)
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
            owner: dict[str, object] = {"replaces_task_id": str(open_day)}  # planned anew
            if ended != "BY_ITS_OWN_PLAN":
                owner = {"in_flight": {"task_id": str(open_day), "lifecycle": state[0]}}
            plan = {"update_plan_hash": "a" * 64, "target_session": target}
            return {"status": "PLANNED", **plan, **(owner if is_open else {})}
        if operation == RUN:
            ran.append(target)
            return {"status": "REUSED_EXACT", "task_id": None}
        if state[0].startswith("BY_"):  # another update did its day, or was run in its place
            led = {"operation": "STATUS", "task_id": str(UUID(int=9))}
            stands = "CANCELLED" if state[0] == "BY_ITS_OWN_PLAN" else "RECOVERY_REQUIRED"
            state[0] = "DEFERRED" if "SHORT" in state[0] else "SUCCEEDED"  # how that one reads
            return {"status": stands, "next_requests": {"successor": led}}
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
        day = SimpleNamespace(task_kind="portfolio.update")
        dispatcher = SimpleNamespace(request_cancel=lambda *_, **__: True, status=lambda _: day)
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
    if "SHORT" in ended:  # a link is no published day: the strategy's own plan still holds it
        assert ran == [] and BOOK in running.held_by_earlier_days()
        return
    assert (ran, running.held_by_earlier_days()) == (["2026-09-11"], {})


@pytest.mark.proves("product_host.each_strategy_keeps_its_own_last_refusal")
def test_each_strategys_refused_day_is_told_until_it_runs(tmp_path: Path) -> None:
    """A second strategy's day covers no refusal of the first; a new Host knows none yet."""
    hosts, moved = _Hosts(tmp_path), "research_update.binding_changed"
    turns: dict[str | None, dict[str, object]] = {BOOK: refused(moved)}
    running = hosts.host(BOTH)
    running.execute = lambda asked: turns.get(asked.strategy_package_id, {"status": "NOTHING_DUE"})
    running.configure(enabled=True, package_ids=(BOOK, DRAFTED), chosen_by="HUMAN")
    hosts.next_day(running)
    outcome = {**refusal_words(moved), **turns[BOOK]}
    told = {BOOK: {"observed_at": hosts.now.isoformat(), "outcome": outcome}}
    assert running.readback()["refused_days"] == told and outcome["detail"]
    tries: Any = running.readback()["last_attempts"]
    assert {name: one["outcome"]["status"] for name, one in tries.items()} == {
        **{BOOK: "REFUSED", DRAFTED: "NOTHING_DUE"}
    }
    assert hosts.host(BOTH).refused_days() == {}
    turns.clear()
    running.command_completed()  # the work under way ended: the day is asked again
    running._cycle()
    assert running.refused_days() == {}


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


@pytest.mark.parametrize("refused_at", [PLAN, RUN], ids=("plan", "run"))
@pytest.mark.parametrize(
    "code",
    [
        "strategy_score.workspace_inputs_not_ready",
        "research_update.source_changed_before_admission",
        "research_update.parent_advanced",
        "catalog.replace_blocked",
    ],
)
def test_a_day_refused_once_is_asked_again_in_its_own_session(
    tmp_path: Path, refused_at: str, code: str
) -> None:
    """Whatever refuses a strategy's day, the next idle asks for it again and it runs."""
    hosts, refusals = _Hosts(tmp_path), [code]
    running = hosts.host(ONE)

    def answer(operation: str) -> dict[str, object]:
        if operation == refused_at and refusals:  # a run is refused as its admission says it
            status = "REFUSED" if operation == PLAN else "REFUSED_INVALID_COMMAND"
            return {"status": status, "failure_code": refusals.pop()}
        if operation == PLAN:
            return {"status": "PLANNED", "update_plan_hash": "a" * 64}
        return {"status": "REUSED_EXACT", "task_id": None}

    hosts.answer = answer
    running.configure(enabled=True, package_ids=(BOOK,), chosen_by="HUMAN")
    running._cycle()
    running.command_completed()
    for _ in range(3):
        running._cycle()
    before = [PLAN] if refused_at == PLAN else [PLAN, RUN]
    assert [operation for operation, _ in hosts.asked] == [*before, PLAN, RUN]


def _planned_then(answers: dict[str, object], operation: str) -> dict[str, object]:
    """A day that is planned and run, but for the plan's own answers in `answers`."""
    if operation == PLAN:
        return {"status": "PLANNED", "update_plan_hash": "a" * 64, **answers}
    return {"status": "REUSED_EXACT", "task_id": None}


def _run_then(ended: dict[str, object], operation: str) -> dict[str, object]:
    """A day that is planned and admitted, and whose Task then reads as `ended`."""
    if operation == PLAN:
        return {"status": "PLANNED", "update_plan_hash": "a" * 64}
    if operation == RUN:
        return {"status": "REUSED_IN_FLIGHT", "task_id": str(UUID(int=7))}
    return ended


HELD = {"status": "REFUSED", "failure_code": "catalog.replace_blocked"}


def test_a_refused_day_no_idle_follows_is_asked_again_after_a_pause_and_not_without_end(
    tmp_path: Path,
) -> None:
    """A file held for a moment ends with no Task: a pause asks again, six times a session, an
    idle however often, and the next session begins afresh."""
    hosts = _Hosts(tmp_path)
    running = hosts.host(ONE)
    hosts.answer = partial(_planned_then, HELD)
    running.configure(enabled=True, package_ids=(BOOK,), chosen_by="HUMAN")
    counted = []
    for minutes in (0, 9, 1, *(10,) * 7):
        hosts.now += timedelta(minutes=minutes)
        for _ in range(3):  # no turn beyond the one that is due
            running._cycle()
        counted.append(len(hosts.asked))
    assert counted == [1, 1, 2, 3, 4, 5, 6, 7, 7, 7]
    running.command_completed()
    for _ in range(3):
        running._cycle()
    assert len(hosts.asked) == 8
    assert hosts.next_day(running) == [BOOK]
    hosts.answer = partial(_planned_then, {})
    hosts.now += timedelta(minutes=10)
    running._cycle()
    assert [operation for operation, _ in hosts.asked] == [PLAN, PLAN, RUN]


def test_an_idle_a_plan_ran_through_asks_a_refused_day_again_at_once(tmp_path: Path) -> None:
    """The Task it would wait for ended while it was planned: no later idle tells of it."""
    hosts = _Hosts(tmp_path)
    running = hosts.host(ONE)

    def answer(operation: str) -> dict[str, object]:
        if len(hosts.asked) == 1:
            running.command_completed()
            return dict(HELD)
        return _planned_then({}, operation)

    hosts.answer = answer
    running.configure(enabled=True, package_ids=(BOOK,), chosen_by="HUMAN")
    running._cycle()
    assert running.readback()["next_due_at"] == hosts.now.isoformat()
    running._cycle()
    assert [operation for operation, _ in hosts.asked] == [PLAN, PLAN, RUN]


@pytest.mark.parametrize("raised_at", [PLAN, RUN], ids=("plan", "run"))
def test_a_day_whose_operation_raises_is_owed_as_a_refused_one(
    tmp_path: Path, raised_at: str
) -> None:
    """The next idle, or a pause, asks for it again: the worker's backoff alone would not."""
    hosts, faults = _Hosts(tmp_path), [OSError("held")]
    running = hosts.host(ONE)

    def answer(operation: str) -> dict[str, object]:
        if operation == raised_at and faults:
            raise faults.pop()
        return _planned_then({}, operation)

    hosts.answer = answer
    running.configure(enabled=True, package_ids=(BOOK,), chosen_by="HUMAN")
    with pytest.raises(OSError, match="held"):
        running._cycle()
    assert running.readback()["next_due_at"] == (hosts.now + timedelta(minutes=10)).isoformat()
    running.command_completed()
    running._cycle()
    before = [PLAN] if raised_at == PLAN else [PLAN, RUN]
    assert [operation for operation, _ in hosts.asked] == [*before, PLAN, RUN]


ENDS = {code: ("BLOCKED", code, 7) for code in sorted(daily.OVERTAKEN)} | {
    "a-persons-cancellation": ("CANCELLED", "workspace_data_update.stale_plan", 1),
    "a-held-price": ("BLOCKED", "workspace_data_update.price_review_required", 1),
    "a-changed-list": ("BLOCKED", daily._MEMBERSHIP_CHANGED, 1),
    "a-missing-consent": ("BLOCKED", "network.consent_required", 1),
    "a-recovery": ("RECOVERY_REQUIRED", "execution.memory_insufficient", 1),
}


@pytest.mark.parametrize(("status", "code", "planned"), ENDS.values(), ids=ENDS)
def test_a_day_other_work_overtook_is_planned_again_and_any_other_stop_stays(
    tmp_path: Path, status: str, code: str, planned: int
) -> None:
    """The data moved after its plan, so the day runs on a new one, six times a session at most;
    a stop that a new plan does not end is left to its own words."""
    hosts = _Hosts(tmp_path)
    running = hosts.host(ONE)
    hosts.answer = partial(_run_then, {"status": status, "failure_code": code})
    running.configure(enabled=True, package_ids=(BOOK,), chosen_by="HUMAN")
    running._cycle()
    for _ in range(9):  # its Task ends, and the worker comes to rest
        running.command_completed()
        running._cycle()
    assert [operation for operation, _ in hosts.asked].count(PLAN) == planned


def test_a_day_refused_and_then_overtaken_is_asked_again_six_times_in_all(tmp_path: Path) -> None:
    """One bound a session, however the day was held up."""
    hosts = _Hosts(tmp_path)
    running = hosts.host(ONE)
    hosts.answer = partial(_planned_then, HELD)
    running.configure(enabled=True, package_ids=(BOOK,), chosen_by="HUMAN")
    running._cycle()
    for _ in range(3):  # refused, with no idle: three of the six pauses
        hosts.now += timedelta(minutes=10)
        running._cycle()
    stop = {"status": "BLOCKED", "failure_code": "workspace_data_update.stale_plan"}
    hosts.answer = partial(_run_then, stop)
    for _ in range(9):
        hosts.now += timedelta(minutes=10)
        running.command_completed()
        running._cycle()
    assert [operation for operation, _ in hosts.asked].count(PLAN) == 7


def test_every_stop_worded_as_overtaken_is_planned_again() -> None:
    """A new code that tells a person to plan again is one the schedule plans again itself."""
    table = Path(daily.__file__).parents[3] / "interface/local_application/refusal_words.json"
    words = json.loads(table.read_text(encoding="utf-8"))
    said = "workspace_data.moved_after_the_plan"
    assert {code for code, row in words.items() if row.get("message_id") == said} == (
        daily.OVERTAKEN
    )


@pytest.mark.parametrize("taken_off", [False, True], ids=("beside-it", "taken-off-meanwhile"))
def test_a_strategy_whose_plan_always_raises_holds_no_other_and_returns_only_while_chosen(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, taken_off: bool
) -> None:
    """Its neighbour's day goes on, and one the person took off meanwhile is not asked again."""
    running, asked = _Hosts(tmp_path).host(BOTH), []
    broken, other = sorted((BOOK, DRAFTED))

    def execute(request: Any) -> dict[str, object]:
        if request.operation == PLAN:
            asked.append(request.strategy_package_id)
            if request.strategy_package_id == broken:
                if taken_off:
                    running.configure(enabled=True, package_ids=(other,), chosen_by="HUMAN")
                raise OSError("broken")
        return _planned_then({}, request.operation)

    monkeypatch.setattr(running, "execute", execute)
    running.configure(enabled=True, package_ids=(BOOK, DRAFTED), chosen_by="HUMAN")
    with pytest.raises(OSError, match="broken"):
        running._cycle()
    running._cycle()
    assert asked == [broken, other]
    if taken_off:
        running.command_completed()
        running._cycle()
        assert asked == [broken, other]


SAID_YES = datetime(2026, 9, 9, 21, tzinfo=UTC)


def _swapped(schedule: str | None) -> ResearchWorkspaceManifest:
    """The one write of a swap: the drafted strategy runs in the installed book's place, which
    stays bound until what it decided has settled."""
    closing = book(BOOK, "first").model_copy(update={"closes_after": date(2026, 9, 8)})
    row = book(DRAFTED, "second").model_copy(
        update={
            "takeover": ResearchWorkspaceTakeover(
                replaced=(BOOK,),
                closes_after=date(2026, 9, 8),
                schedule=schedule,
                approved_at=SAID_YES,
            )
        }
    )
    return workspace(
        research_strategies=(drafted("ACTIVE"),),
        score_inputs=(score(DRAFTED, "G9"),),
        decision_updates=(closing, row),
    )


@pytest.mark.proves("product_host.one_yes_moves_the_schedule_with_the_strategy")
@pytest.mark.parametrize(
    ("since", "runs"),
    [
        pytest.param(lambda host: None, ((DRAFTED,), True), id="as-agreed"),
        pytest.param(
            lambda host: host.configure(enabled=False, package_ids=(), chosen_by="HUMAN"),
            ((), False),
            id="turned-off-since",
        ),
        pytest.param(
            lambda host: host.configure(
                enabled=True, package_ids=(BOOK, DRAFTED), chosen_by="HUMAN"
            ),
            ((BOOK, DRAFTED), True),
            id="chosen-again-since",
        ),
    ],
)
@pytest.mark.parametrize("stopped", [False, True], ids=("the-same-host", "stopped-between"))
def test_the_schedule_goes_on_with_the_strategy_that_took_it_over(
    tmp_path: Path,
    since: Callable[[ResearchUpdateAutomation], object],
    runs: tuple[tuple[str, ...], bool],
    stopped: bool,
) -> None:
    """The swap is one write and the schedule another: a Host stopped between them moves it at
    its next start, once, and never over a choice the person made since."""
    hosts = _Hosts(tmp_path)
    running = hosts.host(BOTH)
    running.configure(enabled=True, package_ids=(BOOK,), chosen_by="HUMAN")
    agreed = running.settings()
    assert agreed is not None
    since(running)
    after = _swapped(agreed.content_hash)
    if stopped:
        assert hosts.next_start(after)[1] is (runs == ((DRAFTED,), True))
        running = hosts.host(after)
    else:
        running.manifest = after
        running.follow()
    settings = running.settings()
    assert settings is not None
    assert (settings.package_ids, settings.enabled) == runs
    moved = settings.package_ids == (DRAFTED,)
    assert (running.standing(DRAFTED) is not None) is moved
    if moved:
        assert settings.approval is not None and settings.approval.recorded_at == SAID_YES
        hosts.closing = (BOOK,)  # its last day settles after the new one's, until it is done
        assert hosts.next_day(running) == [DRAFTED, BOOK]
        hosts.closing = ()
        assert hosts.next_day(running) == [DRAFTED]
    running.follow()  # asked again, it moves nothing more
    assert running.settings() == settings


@pytest.mark.proves("product_host.one_yes_moves_the_schedule_with_the_strategy")
def test_a_swap_beside_another_keeps_the_one_that_stays_on_the_schedule(tmp_path: Path) -> None:
    hosts = _Hosts(tmp_path)
    two = {
        "score_inputs": (score(BOOK, "G2"), score("other", "G5")),
        "decision_updates": (book(BOOK, "first"), book("other", "third")),
    }
    running = hosts.host(workspace(research_strategies=(drafted("ACTIVE"),), **two))
    running.installed = (BOOK, "other")
    running.configure(enabled=True, package_ids=(BOOK, "other"), chosen_by="HUMAN")
    agreed = running.settings()
    assert agreed is not None
    swapped = _swapped(agreed.content_hash)
    running.manifest = swapped.with_bindings(
        score_inputs=(*(swapped.score_inputs or ()), score("other", "G5")),
        decision_updates=(*(swapped.decision_updates or ()), book("other", "third")),
    )
    running.follow()
    settings = running.settings()
    assert settings is not None and settings.package_ids == tuple(sorted(("other", DRAFTED)))


@pytest.mark.parametrize("stopped", [False, True], ids=("the-same-host", "stopped-between"))
@pytest.mark.parametrize("moved", [False, True], ids=("nothing-else", "the-data-moved-too"))
def test_a_stop_takes_its_own_strategy_off_the_schedule_and_nothing_of_anothers(
    tmp_path: Path, moved: bool, stopped: bool
) -> None:
    """The other's day goes on under the yes it was given. What else moved still waits for one."""
    hosts = _Hosts(tmp_path)
    running = hosts.host(BOTH)
    running.configure(enabled=True, package_ids=(BOOK, DRAFTED), chosen_by="HUMAN")
    agreed = running.settings()
    assert agreed is not None and hosts.next_day(running) == [BOOK, DRAFTED]
    installed = {"research_strategies": (drafted("INSTALLED"),)}
    after = workspace(**installed, **({"data_update": data("another-catalog")} if moved else {}))
    if stopped:
        hosts.next_start(after)
        running = hosts.host(after)
    else:
        running.manifest = after
        running.follow()
    settings, read = running.settings(), running.readback()
    assert settings is not None and settings.approval == agreed.approval
    assert (settings.package_ids, settings.enabled) == ((BOOK,), True)
    if moved:
        assert read["changed"] == [{"strategy_package_id": None, "rows": ["data_update"]}]
        return
    assert read["status"] == "ENABLED_SERVICE_LIFETIME"
    assert DRAFTED not in cast("dict[str, object]", read["last_attempts"])
    assert hosts.next_day(running) == [BOOK]


@pytest.mark.proves("product_host.one_yes_moves_the_schedule_with_the_strategy")
def test_a_swap_with_the_schedule_off_leaves_it_off(tmp_path: Path) -> None:
    hosts = _Hosts(tmp_path)
    assert hosts.next_start(_swapped(None)) == ("DISABLED", False)
    assert hosts.host(_swapped(None)).settings() is None


DECIDES = pytest.mark.proves("product_host.a_scheduled_day_settles_what_its_rule_knows")
"""The person's setting is the scheduled day's own authority for the data rule."""
DAY, OTHER_DAY = UUID(int=8), UUID(int=9)
DAILY = "portfolio_public_watermark_advancement"


def _scheduled_day(
    tmp_path: Path, chosen_by: Literal["HUMAN", "INSTALLED_AGENT"] = "HUMAN"
) -> tuple[_Hosts, ResearchUpdateAutomation, GoalApplication]:
    """A schedule on for one strategy that has run its day, and the goals that read it."""
    hosts = _Hosts(tmp_path)
    automation = hosts.host(BOTH)
    goals = GoalApplication(
        hosts.ledger,
        lambda: hosts.now,
        lambda *_: {},
        lambda _: hosts.now,
        {day: (DAILY, "RUNNING", None) for day in (DAY, OTHER_DAY)}.get,
        workspace=tmp_path,
        schedule=lambda: automation,
    )
    publish_research_workspace_manifest(tmp_path, ResearchWorkspaceManifest.research_only("day"))
    hosts.answer = lambda _: {"status": "ADMITTED", "task_id": str(DAY)}
    automation.configure(enabled=True, package_ids=(BOOK,), chosen_by=chosen_by)
    settings = automation.settings()
    assert settings is not None
    automation._run(BOOK, {"update_plan_hash": "a" * 64}, settings)
    return hosts, automation, goals


def _admitted(day: UUID, _operation: str) -> dict[str, object]:
    return {"status": "ADMITTED", "task_id": str(day)}


def _opened_goal(goals: GoalApplication, title: str = "The day") -> UUID:
    """An agent's open goal, as a session keeps its work under."""
    declaration = {
        "title": title,
        "objective": "Run the day",
        "kind": "RESEARCH",
        "criteria": [{"criterion_id": "done", "text": "The day is published"}],
    }
    opened = goals.operate(
        Request(operation="GOAL_OPEN", goal_declaration=declaration, change_reason="Daily use"),
        "EXTERNAL_AUTOMATION",
    )
    return UUID(str(opened["goal_id"]))


def _approves(decide: Any, listing: str) -> bool:
    """Whether the rule records a listing's full-history audit now."""
    return bool(decide.audit({listing: listing}))


@DECIDES
@pytest.mark.parametrize(
    ("change", "stands"),
    [
        pytest.param(lambda day: None, True, id="nothing"),
        pytest.param(lambda day: day.set_capital(BOOK, 2_500_000.0), True, id="its-capital"),
        pytest.param(
            lambda day: day.configure(enabled=True, package_ids=(BOOK, DRAFTED), chosen_by="HUMAN"),
            True,
            id="another-strategy-added",
        ),
        pytest.param(
            lambda day: day.configure(enabled=False, package_ids=(), chosen_by="HUMAN"),
            False,
            id="turned-off",
        ),
        pytest.param(
            lambda day: day.configure(enabled=True, package_ids=(DRAFTED,), chosen_by="HUMAN"),
            False,
            id="its-strategy-dropped",
        ),
        pytest.param(
            lambda day: setattr(day, "manifest", RETIRED), False, id="its-own-strategy-changed"
        ),
    ],
)
def test_the_rule_decides_a_scheduled_day_while_the_persons_setting_stands(
    tmp_path: Path, change: Callable[[ResearchUpdateAutomation], object], stands: bool
) -> None:
    """A change in the middle of the day ends or keeps what comes after it, never what came
    before: that stays in the day's own ledger."""
    _hosts, automation, goals = _scheduled_day(tmp_path)
    decide = goals.data_rule(DAY)
    assert _approves(decide, "L1")
    change(automation)
    assert _approves(decide, "L2") is stands
    kept = goals.store.attributed(DAY)
    assert [e["listing_ids"] for e in kept if e.get("decided_by") == "RULE"] == [["L1"]] + [
        ["L2"]
    ] * stands
    assert {e["authority"] for e in kept} == {"daily-schedule"}
    # A day the schedule did not run is decided in its own record, whatever the setting.
    assert _approves(goals.data_rule(OTHER_DAY), "L3")
    assert goals.store.attributed(OTHER_DAY)[-1]["authority"] == "workspace-rule-task"


def _turned_off(automation: ResearchUpdateAutomation) -> None:
    automation.configure(enabled=False, package_ids=(), chosen_by="HUMAN")


def _case_decision(goals: GoalApplication, monkeypatch: pytest.MonkeyPatch, reads: Any) -> str:
    """The rule's option for one case, whose stored cases are read as `reads` runs."""
    monkeypatch.setattr(
        PanelStateRepository, "feature_input_case_documents", lambda *_: (reads(), ())[1]
    )
    monkeypatch.setattr(PanelStateRepository, "active_listing_quarantines", lambda *_, **__: ())
    monkeypatch.setattr(PanelStateRepository, "feature_input_decisions", lambda *_: ())
    monkeypatch.setattr(DataDecisionRule, "ruling", lambda *_: (QUARANTINE, "DECIDED_BY_RULE"))
    monkeypatch.setattr(
        DataDecisionRule, "submission", lambda _rule, _case, option, *_, **__: option
    )
    case = SimpleNamespace(case_token="case", listing_ids=("L1",), manifest_revision="m")
    decide: Any = goals.data_rule(DAY)
    return str(decide(case, [SimpleNamespace(listing_id="L1")], object(), None))


@DECIDES
@pytest.mark.parametrize("kind", ["a-case", "an-audit"])
def test_a_schedule_turned_off_while_its_day_reads_decides_nothing_after(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    """The person's switch has returned before the entry is written, so none is."""
    _hosts, automation, goals = _scheduled_day(tmp_path)
    if kind == "a-case":
        chose = _case_decision(goals, monkeypatch, lambda: _turned_off(automation))
        assert chose == ESCALATE
    else:
        decide, read = goals.data_rule(DAY), goals.store.attributed
        monkeypatch.setattr(
            goals.store, "attributed", lambda goal: (read(goal), _turned_off(automation))[0]
        )
        assert not _approves(decide, "L1")
        monkeypatch.undo()
    assert not [e for e in goals.store.attributed(DAY) if e.get("decided_by") == "RULE"]


@DECIDES
@pytest.mark.parametrize("ends", ["the-schedule", "the-goal"])
def test_ending_the_authority_waits_for_the_decision_being_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ends: str
) -> None:
    """A schedule turned off, or a Goal closed, during the write returns only after it."""
    _hosts, automation, goals = _scheduled_day(tmp_path)
    end: Callable[[], object] = partial(_turned_off, automation)
    if ends == "the-goal":
        goal = _opened_goal(goals)
        goals.store.attribute(goal, {"task_id": str(DAY), "operation": RUN})
        left = Request(operation="GOAL_ABANDON", goal_id=goal, change_reason="Left")
        end = partial(goals.operate, left, "EXTERNAL_AUTOMATION")
    decide, write, seen = goals.data_rule(DAY), goals.store.attribute, list[Any]()
    ended = Thread(target=lambda: (end(), seen.append("ended")))

    def writing(ledger: UUID, entry: Any) -> None:
        if entry.get("decided_by") == "RULE":
            ended.start()
            ended.join(0.3)
            seen.append(entry["listing_ids"])
        write(ledger, entry)

    monkeypatch.setattr(goals.store, "attribute", writing)
    assert _approves(decide, "L1")
    ended.join(20)
    assert seen == [["L1"], "ended"]


@DECIDES
def test_a_decision_never_waits_for_the_schedules_own_cycle(tmp_path: Path) -> None:
    """A cycle admits a day under its lock and may wait there for the deciding day's writer."""
    _hosts, automation, goals = _scheduled_day(tmp_path)
    decide = goals.data_rule(DAY)
    deciding = Thread(target=_approves, args=(decide, "L1"), daemon=True)
    with automation._lock:
        deciding.start()
        deciding.join(20)
        assert not deciding.is_alive()


@DECIDES
def test_no_schedule_a_person_did_not_turn_on_decides(tmp_path: Path) -> None:
    _hosts, _automation, goals = _scheduled_day(tmp_path, chosen_by="INSTALLED_AGENT")
    assert not _approves(goals.data_rule(DAY), "L1")


@DECIDES
def test_an_open_goal_comes_first_and_the_schedule_repeats_none_of_its_record(
    tmp_path: Path,
) -> None:
    _hosts, _automation, goals = _scheduled_day(tmp_path)
    goal = _opened_goal(goals)
    goals.store.attribute(goal, {"task_id": str(DAY), "operation": RUN})
    assert _approves(goals.data_rule(DAY), "L1")
    kept = [e["authority"] for e in goals.store.attributed(goal) if "authority" in e]
    assert kept == ["workspace-rule-goal"]
    goals.operate(
        Request(operation="GOAL_ABANDON", goal_id=goal, change_reason="Left to the schedule"),
        "EXTERNAL_AUTOMATION",
    )
    assert not _approves(goals.data_rule(DAY), "L1")
    assert _approves(goals.data_rule(DAY), "L3")


@DECIDES
def test_a_goal_that_takes_up_a_day_past_its_bound_keeps_it_past_it(tmp_path: Path) -> None:
    """The schedule's rule refused the day whole; the few left after a person's choices are not
    set aside for the goal that runs it again."""
    _hosts, _automation, goals = _scheduled_day(tmp_path)
    rule, passed = DataDecisionRule(), {"case_count": 12, "affected_listing_count": 14}
    refused = {"rule_hash": rule.rule_hash, "escalation_reason": "RULE_BOUND_EXCEEDED"}
    day = {"task_id": str(DAY), "population_count": 470}
    goals.store.attribute(DAY, {**refused, **passed, **day, "operation": "DATA_ISSUE_CONFIRM"})
    goal = _opened_goal(goals)
    goals.store.attribute(goal, {"task_id": str(DAY), "operation": RUN})
    owner = goals._rule_scope(DAY)
    assert owner is not None and owner.ledger == goal
    scope = rule.scope((), 470, owner.bounds())
    assert scope["capped"] and scope["case_count"] == 12  # its first count, not what is left


@DECIDES
def test_a_day_a_later_session_takes_up_is_still_decided_by_the_rule(tmp_path: Path) -> None:
    """Two sessions' open goals own the day: the first one's keeps deciding, then the other's, and
    neither repeats what the other recorded."""
    _hosts, _automation, goals = _scheduled_day(tmp_path)
    first, second = _opened_goal(goals), _opened_goal(goals, "The day, taken up again")
    for goal in (first, second):
        goals.store.attribute(goal, {"task_id": str(DAY), "operation": RUN})
    assert _approves(goals.data_rule(DAY), "L1")
    goals.operate(
        Request(operation="GOAL_ABANDON", goal_id=first, change_reason="Taken up again"),
        "EXTERNAL_AUTOMATION",
    )
    assert not _approves(goals.data_rule(DAY), "L1")
    assert _approves(goals.data_rule(DAY), "L2")
    decided = [
        [e["listing_ids"] for e in goals.store.attributed(goal) if "decided_by" in e]
        for goal in (first, second)
    ]
    assert decided == [[["L1"]], [["L2"]]]


@DECIDES
@pytest.mark.parametrize(
    ("spoiled", "verified"),
    [
        pytest.param({}, True, id="its-own-entry"),
        pytest.param({"case_token": "another"}, False, id="another-case"),
        pytest.param({"option_id": "another"}, False, id="another-option"),
        pytest.param({"settings_hash": "blake3:" + "0" * 64}, False, id="no-such-yes"),
        pytest.param({"recorded_at": "2026-09-09T00:00:00+00:00"}, False, id="before-the-yes"),
        pytest.param({"decided_by": "PERSON"}, False, id="not-the-rule"),
    ],
)
def test_a_decision_is_verified_by_its_one_entry_after_the_schedule_is_turned_off(
    tmp_path: Path, spoiled: dict[str, str], verified: bool
) -> None:
    hosts, automation, goals = _scheduled_day(tmp_path)
    rule, standing = DataDecisionRule().rule_hash, automation.standing(BOOK)
    assert standing is not None
    delegation = f"daily-schedule:{DAY}"
    entry = {
        "recorded_at": hosts.now.isoformat(),
        "operation": "DATA_ISSUE_CONFIRM",
        "decided_by": "RULE",
        "status": "DECIDED_BY_RULE",
        "task_id": str(DAY),
        "delegation": delegation,
        "authority": "daily-schedule",
        "case_token": "case",
        "option_id": "option",
        "rule_hash": rule,
        **standing,
    }
    goals.store.attribute(DAY, {**entry, **spoiled})
    automation.configure(enabled=False, package_ids=(), chosen_by="HUMAN")
    receipt: Any = SimpleNamespace(
        actor_submission=SimpleNamespace(
            actor_kind=ActorKind.HOST_FALLBACK, actor_id=rule_actor_id(rule)
        ),
        submission=SimpleNamespace(
            proposal=SimpleNamespace(
                case_token="case", option_id="option", rationale=f"{delegation}; rule:{rule}"
            )
        ),
    )
    assert goals.recorded_data_confirmation(receipt) is verified


@DECIDES
@pytest.mark.parametrize(
    ("upgraded_on", "chosen_by", "relayed", "kept"),
    [
        pytest.param(ONE, "HUMAN", {"words": "yes"}, {"words": "yes"}, id="relayed-by-an-agent"),
        pytest.param(BOTH, "HUMAN", None, None, id="by-the-pages-switch-and-stopped"),
        pytest.param(
            BOTH, "INSTALLED_AGENT", {"words": "yes"}, None, id="by-an-agent-alone-and-stopped"
        ),
    ],
)
def test_an_older_schedule_keeps_the_yes_it_was_given_and_its_first_day_says_so_once(
    tmp_path: Path,
    upgraded_on: ResearchWorkspaceManifest,
    chosen_by: str,
    relayed: dict[str, str] | None,
    kept: dict[str, str] | None,
) -> None:
    """The record holds what the person said then and nothing of ours, and no yes where only an
    agent turned it on; the first day it runs says what the rule may now settle."""
    hosts = _Hosts(tmp_path)
    _saved_by_0_2_15_2(hosts, ONE, on=True, chosen_by=chosen_by)
    goals = GoalApplication(
        hosts.ledger,
        lambda: hosts.now,
        lambda *_: {},
        lambda _: hosts.now,
        lambda _: None,
        workspace=tmp_path,
    )
    configure = "RESEARCH_UPDATE_AUTOMATION_CONFIGURE"
    asked = {"operation": configure, "automation_enabled": True, "automation_package_ids": [BOOK]}
    if relayed is not None:
        said = {**relayed, "decision_hash": decision_hash(asked)}
        goals.store.attribute(_opened_goal(goals), {"operation": configure, "relayed": said})
    stopped = upgraded_on is BOTH
    assert hosts.next_start(upgraded_on) == (ON, not stopped)
    automation = hosts.host(upgraded_on)
    settings = automation.settings()
    assert settings is not None
    by_person = chosen_by == "HUMAN"
    assert (settings.approval is not None) == by_person == (automation.standing(BOOK) is not None)
    if settings.approval is not None:
        assert (settings.approval.earlier_release, settings.approval.relayed) == (True, kept)
    rule = DataDecisionRule()
    told = {"cases": rule.max_cases, "share": f"{rule.max_population_share:.0%}"}
    owed = {"schedule_goes_on_again": {}} if stopped else {}
    owed |= {"schedule_decides": told} if by_person else {}
    hosts.published.append(UUID(int=7))  # a day an agent ran before the upgrade
    third = UUID(int=9)
    for session, day in (("2026-09-10", DAY), ("2026-09-11", OTHER_DAY), ("2026-09-14", third)):
        hosts.answer = partial(_admitted, day)
        automation._run(BOOK, {"update_plan_hash": "a" * 64, "target_session": session}, settings)
        hosts.published += [day] * (day != DAY)  # the first stopped, so no report has said it

    def says(day: UUID, session: str) -> dict[str, dict[str, object]]:
        return hosts.ledger.schedule_notices(hosts.ledger.attributed(day), session)

    assert [says(DAY, "2026-09-10"), says(OTHER_DAY, "2026-09-11")] == [owed, owed]
    assert says(third, "2026-09-14") == says(UUID(int=7), "2026-09-09") == {}
    assert says(OTHER_DAY, "2026-09-10") == {}  # another session its Task shows is not that day
    automation.configure(enabled=False, package_ids=(), chosen_by="HUMAN")
    automation.configure(enabled=True, package_ids=(BOOK,), chosen_by="HUMAN")
    now = automation.settings()
    assert now is not None and (now.approval, now.resumed_from) != (settings.approval, None)
    hosts.answer = partial(_admitted, DAY)  # the stopped day, taken up again under a new yes
    automation._run(BOOK, {"update_plan_hash": "a" * 64, "target_session": "2026-09-10"}, now)
    assert says(DAY, "2026-09-10") == owed
    automation.configure(enabled=False, package_ids=(), chosen_by="HUMAN")
    assert says(OTHER_DAY, "2026-09-11") == owed  # the seal of a published day never moves


CHANGED = "workspace_data_update.membership_changed_review_required"


@DECIDES
@pytest.mark.parametrize(
    ("set_aside_by", "own_plan", "stops", "runs"),
    [
        pytest.param("RULE", True, 1, [DAY, OTHER_DAY], id="its-rules-quarantine"),
        pytest.param("RULE", True, 2, [DAY, OTHER_DAY], id="a-second-stop-ends-the-day"),
        pytest.param("RULE", False, 1, [DAY], id="a-plan-that-differs-otherwise"),
        pytest.param("PERSON", True, 1, [DAY], id="a-persons-quarantine"),
    ],
)
def test_a_day_its_rule_stopped_by_a_quarantine_is_planned_once_more(
    tmp_path: Path, set_aside_by: str, own_plan: bool, stops: int, runs: list[UUID]
) -> None:
    """One more plan, only where it is the stopped day's own but for the rule's own quarantine."""
    hosts, days, ran = _Hosts(tmp_path), [DAY, OTHER_DAY], []
    asked: list[tuple[UUID, frozenset[str]]] = []
    automation = hosts.host(ONE)

    def continues(stopped: UUID, _plan: str, listings: Any) -> bool:
        asked.append((stopped, frozenset(listings)))
        return own_plan

    def answer(operation: str) -> dict[str, object]:
        if operation == PLAN:
            return {"status": "PLANNED", "update_plan_hash": "a" * 64}
        if operation == RUN:
            day = days[len(ran)]
            ran.append(day)
            quarantine = {"option_id": "recoverable_quarantine", "listing_ids": ["L1"]}
            hosts.ledger.attribute(day, {"decided_by": set_aside_by, **quarantine})
            return {"status": "ADMITTED", "task_id": str(day)}
        stopped = len(ran) <= stops
        return {"status": "BLOCKED", "failure_code": CHANGED} if stopped else {"status": "DONE"}

    automation._continues, hosts.answer = continues, answer
    automation.configure(enabled=True, package_ids=(BOOK,), chosen_by="HUMAN")
    for _ in range(5):
        automation._cycle()
    assert ran == runs
    assert asked == [(DAY, frozenset({"L1"}))] * (set_aside_by == "RULE")
    again = [e.get("continues") for e in hosts.ledger.attributed(OTHER_DAY) if "authority" in e]
    assert again == [str(DAY)] * (len(runs) - 1)


@DECIDES
@pytest.mark.parametrize(
    ("lifecycles", "said"),
    [
        pytest.param([("BLOCKED", DAY)], (12, 14), id="stopped-past-it"),
        pytest.param([("BLOCKED", OTHER_DAY)], None, id="stopped-within-it"),
        pytest.param([("BLOCKED", DAY), ("SUCCEEDED", OTHER_DAY)], None, id="a-later-day-done"),
        pytest.param([], None, id="a-data-only-workspace"),
    ],
)
def test_a_stopped_day_past_the_rules_bound_names_what_it_passed(
    tmp_path: Path, lifecycles: list[tuple[str, UUID]], said: tuple[int, int] | None
) -> None:
    """Data issues says it of a strategy's latest day only, by the counts its ledger kept."""
    if lifecycles:
        research = ResearchWorkspaceManifest.research_only("day")
        publish_research_workspace_manifest(tmp_path, research)
    store = goal_store(tmp_path / "artifacts", "day")
    passed = {"case_count": 12, "affected_listing_count": 14, "population_count": 470}
    rule = {"rule_hash": DataDecisionRule().rule_hash, "operation": "DATA_ISSUE_CONFIRM"}
    store.attribute(DAY, {**rule, **passed, "escalation_reason": "RULE_BOUND_EXCEEDED"})
    store.attribute(OTHER_DAY, {**rule, **passed, "escalation_reason": None})
    days: Any = [
        SimpleNamespace(
            task_id=day,
            lifecycle=TaskLifecycle(lifecycle),
            input=SimpleNamespace(
                input_schema_id=DECISION_ADVANCEMENT_SCHEMA, payload={"plan": {"package_id": BOOK}}
            ),
        )
        for lifecycle, day in lifecycles
    ]
    issues: Any = SimpleNamespace(
        session=SimpleNamespace(workspace=tmp_path), market=MarketDataRepository(tmp_path)
    )
    case: Any = SimpleNamespace(
        case_token="case", failure_code="data.unexplained_raw_move", listing_ids=("L1",)
    )
    universe: Any = SimpleNamespace(listings=range(470), revision_sha256="m")
    escalated = WorkspaceDataIssueApplication._escalation(
        issues, None, universe, (case,), set(), stopped_days(days)
    ).get("escalated_by_rule")
    counts = escalated and (escalated["case_count"], escalated["listing_count"])
    assert counts == said


@DECIDES
@pytest.mark.parametrize("first", ["HUMAN", "HOST_FALLBACK"])
def test_a_case_keeps_the_persons_choice_over_the_rules_until_one_takes_effect(
    tmp_path: Path, first: str
) -> None:
    """The person's stands whichever was saved first; once one is in effect another is refused."""
    market = market_on_log(tmp_path / "workspace")
    panel = PanelStateRepository(market.database, market_data=market)
    market.bootstrap(fixture_manifest())
    with world_reads.decisions(market.path).deciding() as decided:
        asked = {"manifest_revision": "m", "case_kind": "LISTING", "failure_code": "f"}
        decided.ask("c", asked | {"case_hash": "h"}, 0, "{}")
    person, rule = ({"actor_submission": {"actor_kind": k}} for k in ("HUMAN", "HOST_FALLBACK"))
    refusal = r"^feature_input\.resolution_conflict:receipt$"
    if first == "HUMAN":
        panel.record_feature_input_resolution("c", person)
        with pytest.raises(ValueError, match=refusal):
            panel.record_feature_input_resolution("c", rule)
    else:
        panel.record_feature_input_resolution("c", rule)
        panel.record_feature_input_resolution("c", person)
    replaced = {"prior_decisions": [{"receipt": rule}]} if first == "HOST_FALLBACK" else {}
    assert panel.feature_input_resolution("c") == {"receipt": person, **replaced}
    panel.record_feature_input_effect("c", {"status": "quarantine_ready"})
    with pytest.raises(ValueError, match=refusal):
        panel.record_feature_input_resolution("c", rule)


@pytest.mark.proves("product_host.a_finished_update_is_read_by_the_settings_it_ran_with")
@pytest.mark.parametrize("change", ["nothing", "another-strategys-start", "its-own-plan"])
def test_a_finished_update_stays_readable_once_another_strategy_starts(change: str) -> None:
    """The scores' settings hold every strategy's row, so a start or a stop moves them. The update
    is then read by those it ran with; one that is not the plan it names is refused as before."""
    held = {"fields": "before"}
    target = date(2026, 9, 10)
    owner = SimpleNamespace(
        updates=SimpleNamespace(manifest=SimpleNamespace(workspace_id="workspace")),
        _owner_fields=lambda fields: fixture_digest(f"{held['fields']} {sorted(fields)}"),
    )
    owner._bound_fields = partial(DecisionAdvancementApplication._bound_fields, owner)
    owner._score_plan = partial(DecisionAdvancementApplication._score_plan, owner)
    venue = market("XHKG")
    plan = advancement_plan_at_venue(
        venue,
        content_hash=fixture_digest("plan"),
        workspace_manifest_hash=owner._bound_fields(of=venue),
        target=target,
        score_requests=((0, target),),
        score_implementation_hash=fixture_digest("scoring"),
        score_bindings=(
            ResearchWorkspaceScoreInput(
                strategy_package_id="old",
                strategy_package_hash=fixture_digest("old"),
                authority_relative_path="authority.json",
                authority_hash=fixture_digest("authority"),
                source_kind="WORKSPACE_DATA_FEATURE",
            ),
        ),
    )
    ran = owner._score_plan(plan, target, "source", 0)
    owner._need = lambda *_: SimpleNamespace(
        products=("market", "features"), source_hash="source", known_us=None
    )
    owner._load = lambda category, *_: SimpleNamespace(through=target, plan_hash=plan.content_hash)
    owner._verify_feature_group = lambda steps, **_: (ran,)
    if change != "nothing":
        held["fields"] = "after"
    if change == "its-own-plan":
        ran = owner._score_plan(plan, date(2026, 9, 9), "source", 0)
        with pytest.raises(ValueError, match=r"^research_update\.features_binding_invalid$"):
            DecisionAdvancementApplication._verify_products(owner, plan, STAGES[2])
        return
    assert DecisionAdvancementApplication._verify_products(owner, plan, STAGES[2]) is None


INDEX = pytest.mark.proves("product_host.the_daily_update_takes_the_indexs_own_changes")
DATA_PLAN, DATA_RUN = "DATA_UPDATE_PLAN", "DATA_UPDATE_RUN"
READ_ONCE = {
    DATA_PLAN: {"status": "PLANNED", "plan_hash": "d" * 64},
    DATA_RUN: {"status": "ADMITTED", "task_id": str(OTHER_DAY)},
    PLAN: {"status": "PLANNED", "update_plan_hash": "a" * 64},
    RUN: {"status": "ADMITTED", "task_id": str(DAY)},
}
NONE_RUNS = workspace(decision_updates=())
MOVED = {"removals": ["NEB", "NTE"], "additions": []}
"""The schedule's strategy is installed, and none of the workspace's runs forward."""
CHANGE_FIRST = {"failure_code": daily.INDEX_CHANGE_FIRST, "plan_hash": "e" * 64}


@INDEX
@pytest.mark.parametrize(
    ("owes", "answers", "asked"),
    [
        pytest.param("", {}, [PLAN, RUN], id="nothing-waits"),
        pytest.param("READING", {}, [DATA_PLAN, DATA_RUN, PLAN, RUN], id="its-list-is-read-first"),
        pytest.param(
            "READING",
            {DATA_PLAN: {"status": "REFUSED"}},
            [DATA_PLAN, PLAN, RUN],
            id="no-list-to-read",
        ),
        pytest.param("", {PLAN: CHANGE_FIRST}, [PLAN, DATA_RUN, PLAN], id="its-change-is-due"),
    ],
)
def test_a_day_is_planned_on_the_list_its_data_update_leaves(
    tmp_path: Path, owes: IndexOwes, answers: dict[str, Any], asked: list[str]
) -> None:
    """What the index's list still owes that evening runs before the day, each once: a data update
    that settles nothing leaves the day to its own plan."""
    hosts = _Hosts(tmp_path)
    automation = hosts.host(ONE)
    hosts.owes, hosts.answer = (
        owes,
        lambda operation: (READ_ONCE | answers).get(operation, {"status": "DONE"}),
    )
    automation.configure(enabled=True, package_ids=(BOOK,), chosen_by="HUMAN")
    for _ in range(4):
        automation._cycle()
    assert [operation for operation, _ in hosts.asked if operation.endswith(("PLAN", "RUN"))] == (
        asked
    )


@INDEX
@pytest.mark.parametrize(
    ("ends", "refused", "asked"),
    [
        pytest.param("PUBLISHED", 0, 1, id="the-day-ended"),
        pytest.param("BLOCKED", 0, 0, id="the-day-stopped"),
        pytest.param("PUBLISHED", 1, 2, id="other-work-held-it-once"),
    ],
)
def test_a_list_whose_companies_stayed_is_published_once_the_day_has_ended(
    tmp_path: Path, ends: str, refused: int, asked: int
) -> None:
    """The day itself read it, and no company joined or left: the same evening publishes it, again
    at the next idle where other work held it, but never under a day that stopped and is still to
    be continued on what it was planned for."""
    hosts, holds = _Hosts(tmp_path), ["REFUSED_INVALID_COMMAND"] * refused
    automation = hosts.host(ONE)

    def answer(operation: str) -> dict[str, object]:
        if operation == RUN:
            hosts.owes = "PUBLICATION"
        if operation == DATA_RUN and holds:
            return {"status": holds.pop()}
        if operation == DATA_RUN:
            hosts.owes = ""
        return READ_ONCE.get(operation, {"status": ends})

    hosts.answer = answer
    automation.configure(enabled=True, package_ids=(BOOK,), chosen_by="HUMAN")
    for _ in range(2):  # its day, then what that day leaves
        automation._cycle()
    automation.command_completed()
    due = automation.readback()["next_due_at"]
    assert (due == hosts.now.isoformat()) is bool(refused)  # its idle wakes the schedule again
    automation._cycle()
    sent = [operation for operation, _ in hosts.asked if operation.endswith(("PLAN", "RUN"))]
    assert sent == [PLAN, RUN, *[DATA_PLAN, DATA_RUN] * asked]


@INDEX
def test_a_list_refused_at_every_pause_is_told_with_its_day_until_it_is_published(
    tmp_path: Path,
) -> None:
    """Nobody takes the list in use for the one the day read: the schedule's answer names the day
    and what refused it, and stops once an idle has let the list through."""
    hosts, held = _Hosts(tmp_path), {"status": "REFUSED", "failure_code": "other.work_unfinished"}
    automation, holds = hosts.host(ONE), [held]

    def answer(operation: str) -> dict[str, object]:
        if operation == RUN:
            hosts.owes = "PUBLICATION"
        if operation == DATA_RUN and holds:
            return held
        return READ_ONCE.get(operation, {"status": "PUBLISHED"})

    hosts.answer = answer
    automation.configure(enabled=True, package_ids=(BOOK,), chosen_by="HUMAN")
    for asked in range(8):  # its day, its first try and six pauses
        assert automation.refused_days() == {}, asked
        automation._cycle()
        hosts.now += timedelta(minutes=10)
    outcome: Any = automation.readback()["refused_days"][BOOK]["outcome"]
    assert outcome["failure_code"] == f"{daily.LIST_NOT_PUBLISHED}:2026-09-09"
    assert outcome["cause"] == "other.work_unfinished" and "2026-09-09" in outcome["detail"]
    holds.clear()
    automation.command_completed()
    automation._cycle()
    assert automation.refused_days() == {}


@INDEX
@pytest.mark.parametrize("first", ["refused", "raises"])
def test_an_index_update_that_did_not_start_is_asked_again_with_its_day(
    tmp_path: Path, first: str
) -> None:
    """What holds it for a moment leaves neither the change nor the day to the next session."""
    hosts, left = _Hosts(tmp_path), [first]
    automation = hosts.host(ONE)

    def answer(operation: str) -> dict[str, object]:
        if operation == DATA_RUN:
            if left and left.pop() == "raises":
                raise OSError("held")
            if len(hosts.asked) == 2:
                return {"status": "REFUSED_QUEUE_FULL"}
        if operation == PLAN and len(hosts.asked) < 4:
            return {"status": "REFUSED", **CHANGE_FIRST}
        return READ_ONCE.get(operation, {"status": "DONE"})

    hosts.answer = answer
    automation.configure(enabled=True, package_ids=(BOOK,), chosen_by="HUMAN")
    with pytest.raises(OSError, match="held") if first == "raises" else nullcontext():
        automation._cycle()
    automation.command_completed()
    for _ in range(3):
        automation._cycle()
    asked = [operation for operation, _ in hosts.asked if operation.endswith(("PLAN", "RUN"))]
    assert asked == [PLAN, DATA_RUN, PLAN, DATA_RUN, PLAN, RUN]


@INDEX
def test_a_day_is_planned_at_once_where_its_index_update_has_already_ended(tmp_path: Path) -> None:
    """Its Task ended before the day was put back behind it: no later idle tells of it."""
    hosts = _Hosts(tmp_path)
    automation = hosts.host(ONE)

    def answer(operation: str) -> dict[str, object]:
        if operation == DATA_RUN:
            automation.command_completed()
        return READ_ONCE.get(operation, {"status": "DONE"})

    hosts.owes, hosts.answer = "READING", answer
    automation.configure(enabled=True, package_ids=(BOOK,), chosen_by="HUMAN")
    automation._cycle()
    assert automation.readback()["next_due_at"] == hosts.now.isoformat()
    automation._cycle()
    assert [operation for operation, _ in hosts.asked] == [DATA_PLAN, DATA_RUN, PLAN, RUN]


def _admitted_to_the_host() -> set[str]:
    """Of every operation the product has, those the Host may ask of itself where this is called."""

    def may(operation: str) -> bool:
        with suppress(ValueError):  # the fence's own test holds the code it refuses by
            daily.require_service_operation(operation, "SERVICE_AUTOMATION")
            return True
        return False

    return {
        operation for operation in get_args(PortfolioResearchOperation.__value__) if may(operation)
    }


@INDEX
def test_only_the_schedules_own_step_for_its_list_adds_to_what_the_host_may_ask(
    tmp_path: Path,
) -> None:
    """Of every operation the product has, a data update alone is added, for the length of the
    schedule's own step; approving a change never is."""
    always, hosts, inside = _admitted_to_the_host(), _Hosts(tmp_path), {}
    automation = hosts.host(ONE)

    def answer(operation: str) -> dict[str, object]:
        inside.setdefault(operation, _admitted_to_the_host())
        return READ_ONCE.get(operation, {"status": "DONE"})

    hosts.owes, hosts.answer = "READING", answer
    automation.configure(enabled=True, package_ids=(BOOK,), chosen_by="HUMAN")
    for _ in range(4):
        automation._cycle()
    assert inside[DATA_PLAN] == inside[DATA_RUN] == always | {DATA_PLAN, DATA_RUN}
    assert inside[PLAN] == inside[RUN] == _admitted_to_the_host() == always


@INDEX
@pytest.mark.parametrize("ends", ["the-schedule-is-turned-off", "no-strategy-of-its-runs"])
def test_the_list_is_left_alone_once_no_schedule_runs_on_it(tmp_path: Path, ends: str) -> None:
    """The person's stop holds from the step after it, and a list no strategy of the schedule runs
    on is not the schedule's to read."""
    hosts = _Hosts(tmp_path)
    automation = hosts.host(ONE if ends == "the-schedule-is-turned-off" else NONE_RUNS)
    automation.configure(enabled=True, package_ids=(BOOK,), chosen_by="HUMAN")

    def answer(operation: str) -> dict[str, object]:
        if operation == DATA_PLAN:
            automation.configure(enabled=False, package_ids=(), chosen_by="HUMAN")
        return READ_ONCE.get(operation, {"status": "DONE"})

    hosts.owes, hosts.answer = "READING", answer
    for _ in range(4):
        automation._cycle()
    asked = [operation for operation, _ in hosts.asked]
    if ends == "the-schedule-is-turned-off":
        assert DATA_PLAN in asked and not {DATA_RUN, RUN} & set(asked)
    else:
        assert not {DATA_PLAN, DATA_RUN} & set(asked)


def _yes(question: str) -> dict[str, object]:
    return {"question": question, "words": "Yes.", "agent_vendor": "claude"}


@INDEX
def test_only_the_words_that_name_the_indexs_changes_cover_them(tmp_path: Path) -> None:
    """An earlier release's question said nothing of them, so its yes covers none; the person's
    later one does, through another choice of strategies and until the schedule is off."""
    hosts = _Hosts(tmp_path)
    automation = hosts.host(BOTH)
    on = {"enabled": True, "package_ids": (BOOK,), "chosen_by": "HUMAN"}
    assert automation.index_yes() is None and not automation.runs_on_the_list()
    for words in DAILY_NETWORK_ASKS - INDEX_CHANGE_ASKS:
        automation.configure(**on, relayed=_yes(words))
        assert automation.index_yes() is None and automation.runs_on_the_list()
    given = hosts.now
    automation.take_index_changes(_yes("Use the new list, and the later ones too?"))
    hosts.now += timedelta(days=1)
    automation.configure(**on | {"package_ids": (BOOK, DRAFTED)})
    kept = automation.index_yes()
    assert kept is not None and kept.given_at == given
    automation.configure(enabled=False, package_ids=(), chosen_by="HUMAN")
    assert automation.index_yes() is None
    automation.configure(**on, relayed=_yes(DAILY_NETWORK_ASK))
    covered = automation.index_yes()
    assert covered is not None and covered.given_at == hosts.now


@INDEX
@pytest.mark.parametrize("later", [None, True])
@pytest.mark.parametrize(
    ("workspace_of", "enabled", "asks_index", "offered_both"),
    [
        pytest.param(ONE, True, True, True, id="the-indexs-own-change"),
        pytest.param(ONE, False, True, False, id="no-daily-update-runs"),
        pytest.param(ONE, True, False, False, id="an-audit-or-another-confirmation"),
        pytest.param(NONE_RUNS, True, True, False, id="a-list-no-strategy-of-it-runs-on"),
    ],
)
def test_one_question_takes_this_change_or_the_later_ones_too(
    tmp_path: Path,
    workspace_of: Any,
    enabled: bool,
    asks_index: bool,
    offered_both: bool,
    later: bool | None,
) -> None:
    """The plan offers both answers on a change the index made to the list a daily update runs on;
    on anything else the second is refused before anything is approved."""
    hosts, confirmed = _Hosts(tmp_path), []
    automation = hosts.host(workspace_of)
    automation.configure(enabled=enabled, package_ids=(BOOK,) * enabled, chosen_by="HUMAN")

    def confirm(plan: str, *, caller: str) -> SimpleNamespace:
        confirmed.append((plan, caller))
        return SimpleNamespace(task_id=DAY, lifecycle="QUEUED")

    continuations = "next_templates" if asks_index else "next_requests"
    request: dict[str, object] = {"operation": "DATA_CHANGE_CONFIRM", "update_plan_hash": "f" * 64}
    if asks_index:
        request = {**request, "person_confirmation": {"question": None, "words": None}}
    host: Any = SimpleNamespace(
        automation=automation,
        data_update=SimpleNamespace(
            confirm=confirm,
            asks_index_change=lambda _: asks_index,
            plan=lambda **_: {continuations: {"confirm": request}, "change": MOVED},
        ),
        dispatcher=SimpleNamespace(clock=lambda: hosts.now),
        workspace_session=SimpleNamespace(
            task_control_registry=SimpleNamespace(
                task=lambda _: SimpleNamespace(task_kind=data_operations.DATA_UPDATE_TASK_KIND)
            )
        ),
    )
    offered = data_operations._data_update(host, Request(operation=DATA_PLAN), "HUMAN")
    asks: Any = offered[continuations]
    assert set(asks) == ({"confirm", "confirm_and_later"} if offered_both else {"confirm"})
    if offered_both:
        assert asks["confirm_and_later"] == asks["confirm"] | {"later_index_changes": True}
        said = cast(str, offered["detail"])
        assert all(one in said for one in (*MOVED["removals"], "none", "`confirm_and_later`"))
    answer = Request(
        operation="DATA_CHANGE_CONFIRM", update_plan_hash="f" * 64, later_index_changes=later
    )
    if later and not offered_both:
        with pytest.raises(ValueError, match="later_index_changes_not_offered"):
            data_operations._data_confirm(host, answer, "HUMAN")
        assert not confirmed
        return
    assert data_operations._data_confirm(host, answer, "HUMAN")["status"] == "APPROVED"
    assert confirmed == [("f" * 64, "HUMAN")]
    assert (automation.index_yes() is not None) == bool(later)
