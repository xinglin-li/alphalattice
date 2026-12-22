"""The research update chooses which session runs next for an activated book (LS1; OW12).

A provider's deferral, an audit stop and a plan each wait and resume as themselves.
Offline: the update reaches only sessions the workspace's data covers, through a held provider.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest

from alphalattice.control.data_platform.maintenance.registry import (
    DuckDbWorkspaceMaintenanceRegistry,
)
from alphalattice.control.product_host.composition.local_web_session import (
    LocalPortfolioWebSession,
)
from alphalattice.foundation.market_data_ops.sources.providers import (
    ProviderFetchError,
    SectorObservation,
)
from alphalattice.interface.local_application.cli import main
from alphalattice.investment.portfolio_strategy_lab.application.advancement_task import (
    ADVANCEMENT_TASK_KIND,
)
from tests._support.alternative_evidence_desk_fixtures import (
    review_on_the_store as review_on_the_store,
)
from tests.portfolio_strategy_lab.activated_copy import (
    PACKAGE,
    forward_copy,
    lifecycle_settled,
    provider_stopped,
)
from tests.portfolio_strategy_lab.host_requests import (
    _json,
    with_lifecycle,
)
from tests.workspace_maintenance.local_data_provider import HeldDataProvider


@pytest.mark.proves("data_platform.a_deferred_update_resumes_once_due_on_its_own_universe")
@pytest.mark.parametrize("writer", ["own", "another", "later", "old-build"])
def test_an_update_the_provider_defers_waits_with_it_and_resumes_once_due(
    tmp_path: Path,
    book_under_review: Path,
    working_membership_provider,
    monkeypatch,
    capsys,
    writer: str,
) -> None:
    """An update the provider defers resumes once due on every universe its own data stage binds,
    deferred twice or left stopped by an earlier build, and refuses another writer's bind.
    Long (2 to 4 min each): a copy of the real research installation, activated, deferred."""

    clock = [datetime(2026, 9, 11, 23, 5, tzinfo=UTC)]
    provider = working_membership_provider(book_under_review)
    with forward_copy(
        tmp_path,
        monkeypatch,
        capsys,
        workspace=book_under_review,
        provider=provider,
        clock=lambda: clock[0],
    ) as (live, cli, attempts):
        # Activation admits this same update; let that attempt reach its provider stop.
        provider_stopped(live)
        registry = live.session.task_control_registry
        plan, deferred_at = tmp_path / "plan.json", tmp_path / "deferred.json"
        code, planned = cli(
            "research-update", "plan", "--package", PACKAGE, "--through", "2026-09-11",
            "--output", str(plan),
        )  # fmt: skip
        assert code == 0, planned
        task = planned["data"]["in_flight"]["task_id"]
        code, deferred = cli(
            "research-update", "show", "--task", task, "--output", str(deferred_at)
        )
        # It waits with the provider: deferred, with its data stage's retry time, its read
        # saying so and offering the resume bound to its own plan.
        retry = deferred["data"].get("retry_after_at")
        seen = with_lifecycle(deferred, registry, task)
        assert deferred["task_id"] == task
        assert registry.task(UUID(task)).lifecycle.value == "DEFERRED", seen
        assert (code, deferred["data"]["status"]) == (3, "DEFERRED"), seen
        assert retry is not None, seen
        run = {
            "operation": "RESEARCH_UPDATE_RUN",
            "update_plan_hash": planned["data"]["update_plan_hash"],
        }
        assert deferred["data"]["next_requests"]["resume"] == run
        asked, held = len(provider.calls), registry.task(UUID(task)).record_hash
        # A rerun before its time is refused with that time, and asks nothing of the provider.
        code, early = cli("research-update", "run", "--from", str(plan))
        assert (code, early["failure_code"]) == (2, "workspace_data_update.retry_not_due"), early
        assert early["data"]["retry_after_at"] == retry, early
        assert early["next_requests"] == {"run": run}, early  # the same run, once that time comes
        assert len(provider.calls) == asked
        assert registry.task(UUID(task)).record_hash == held
        binds = DuckDbWorkspaceMaintenanceRegistry(
            live.workspace / "market-data.duckdb", gate=live.session.mutation_gate
        )
        own, second = binds.working_binds()[-1], tmp_path / "second.json"
        input_plan = registry.task(UUID(task)).input.payload["plan"]["data_plan"]["request"]
        assert own.owner_task == task, {
            "candidate_recheck": input_plan.get("candidate_recheck") is not None,
            "candidate_data_recheck": input_plan.get("candidate_data_recheck") is not None,
            "authority": own.authority,
            "provider_calls": provider.calls[:8],
        }

        sectors = provider.fetch_current_sector

        def limited(*, provider_symbol: str) -> SectorObservation:
            provider.calls.append(("sector", provider_symbol, date.min, date.min))
            raise ProviderFetchError("data.rate_limited", "Too many requests", retryable=True)

        def due(saved: Path, answer: Path) -> dict[str, Any]:
            """The offered resume, sent an hour past its retry time, the provider answering all
            but the candidate's Sector: the data stage excludes it, a further bind of its own."""
            provider.unavailable, provider.fetch_current_sector = False, sectors
            provider.sectors.pop("DVS", None)
            at = json.loads(saved.read_text(encoding="utf-8"))["retry_after_at"]
            clock[0] = datetime.fromisoformat(at) + timedelta(hours=1)
            return cli(
                "request", "--from", str(saved), "--action", "resume", "--wait",
                "--output", str(answer),
            )[1]  # fmt: skip

        def bound() -> list[str]:
            return [b.authority for b in binds.working_binds() if b.owner_task == task]

        if writer == "old-build":
            # An earlier build recorded only the move it resumed on, never its data stage's next.
            moves = live.operations.research_updates.index
            commit, plan_hash = moves.commit, planned["data"]["update_plan_hash"]

            def first_only(kind: Any, key: str, value: Any) -> Any:
                named = kind.index != "decision-own-moves" or key == plan_hash
                return commit(kind, key, value) if named else value.content_hash

            with monkeypatch.context() as old:
                old.setattr(moves, "commit", first_only)
                due(deferred_at, second)
            stopped = registry.task(UUID(task))
            assert stopped.lifecycle.value == "RECOVERY_REQUIRED", with_lifecycle(
                {}, registry, task
            )
            assert bound()[1:] == ["sector_partial_exclusion"], bound()
            # Its answer offers a replan; the replan is that update, and its run takes it up.
            read_at, replanned_at = tmp_path / "read.json", tmp_path / "replanned.json"
            _, read = cli("task", "show", task, "--output", str(read_at))
            assert read["data"]["next_requests"]["replan"]["recovery_task_id"] == task, read
            code, replanned = cli(
                "request", "--from", str(read_at), "--action", "replan",
                "--output", str(replanned_at),
            )  # fmt: skip
            assert (code, replanned["data"]["status"]) == (0, "PLANNED"), replanned
            code, ran = cli("research-update", "run", "--from", str(replanned_at))
            assert (code, ran["data"]["status"]) == (3, "ADMITTED"), ran  # admitted, not ended
            # Read at the Task's end: a wait would wake on the stop's own incident, still open.
            assert (ran["data"]["task_id"], lifecycle_settled(live, task, 600.0)) == (
                task,
                "SUCCEEDED",
            ), with_lifecycle(ran, registry, task)
            return

        def bind_another() -> None:
            binds.owned_by("another-task").record_working_manifest(
                own.cycle_id, manifest_revision=own.manifest_revision,
                authority=own.authority, observed_at=clock[0],
            )  # fmt: skip

        if writer == "another":
            bind_another()
        # Once the time has passed, the resume takes up the same Task from the stage it deferred
        # in and asks the provider again, whose day is still not final, or, once the day is, whose
        # Sector reads are rate limited: it defers again.
        if writer == "own":
            provider.unavailable, provider.fetch_current_sector = False, limited
        clock[0] = datetime.fromisoformat(retry) + timedelta(minutes=1)
        code, resumed = cli(
            "request", "--from", str(deferred_at), "--action", "resume", "--wait",
            "--output", str(second),
        )  # fmt: skip
        seen = with_lifecycle(resumed, registry, task)
        if writer == "another":
            assert resumed["failure_code"] == "research_update.binding_changed", seen
            assert len(provider.calls) == asked, seen
            return
        moved = resumed["data"]["admission"]["resumed_on_own_move"]
        assert moved["plan_hash"] == planned["data"]["update_plan_hash"], seen
        assert (moved["cycle_id"], moved["owner_task"]) == (own.cycle_id, task), seen
        assert resumed["data"]["admission"]["task_id"] == task, seen
        assert (code, resumed["data"]["task_id"]) == (3, task), (
            registry.task(UUID(task)).failure_code,
            seen,
        )
        assert resumed["data"]["lifecycle"] == "DEFERRED", seen
        assert len(provider.calls) > asked
        assert attempts(task) == {"verify_request": 1, "update_inputs": 2}
        if writer == "later":
            # Its own move is recorded; another Task's bind after it still refuses the next resume.
            bind_another()
            asked, again_at = len(provider.calls), resumed["data"]["retry_after_at"]
            clock[0] = datetime.fromisoformat(again_at) + timedelta(hours=1)
            code, again = cli("request", "--from", str(second), "--action", "resume")
            assert (code, again["failure_code"]) == (2, "research_update.binding_changed"), again
            assert len(provider.calls) == asked
            return
        # Deferred a second time, it completes its data stage on its own further bind and
        # publishes as the same Task.
        published = due(second, tmp_path / "third.json")
        seen = with_lifecycle(published, registry, task)
        assert published["data"]["lifecycle"] == "SUCCEEDED", seen
        assert bound()[1:] == ["sector_partial_exclusion"], seen
        assert published["data"]["task_id"] == task, seen


@pytest.mark.proves("data_platform.a_research_updates_audit_stop_resumes_by_its_own_run")
def test_an_update_stopped_for_its_audit_resumes_as_itself_once_the_audit_is_confirmed(
    tmp_path: Path, book_under_review: Path, working_membership_provider, monkeypatch, capsys
) -> None:
    """An update whose data stage bound its own universe and then stopped for a full-history audit
    resumes, once the agent confirms the audit the data update proposes, as the same Task on that
    universe. Long (about 2.5 min): a copy of the real research installation, activated."""

    clock = [datetime(2026, 9, 11, 23, 5, tzinfo=UTC)]
    provider = working_membership_provider(book_under_review)
    provider.unavailable = False
    provider.restate_held_price("SAA")
    with forward_copy(
        tmp_path,
        monkeypatch,
        capsys,
        workspace=book_under_review,
        provider=provider,
        clock=lambda: clock[0],
    ) as (live, cli, attempts):
        # Activation admits the update; its data stage binds the candidate retry's universe, then
        # the restated bar stops it for the audit.
        provider_stopped(live)
        registry = live.session.task_control_registry
        (stopped,) = [t for t in registry.tasks() if t.task_kind == ADVANCEMENT_TASK_KIND]
        task = str(stopped.task_id)
        audit_code = "data.full_history_audit_approval_required"
        assert (stopped.lifecycle.value, stopped.failure_code) == ("BLOCKED", audit_code), stopped
        own = live.operations.data_update._registry().working_binds()[-1]
        assert (own.owner_task, own.authority) == (task, "candidate_preparation"), own
        # The data update's plan finds that stop and proposes its audit; the agent confirms it.
        planned_at, confirmed_at, resumed_at = (tmp_path / f"{n}.json" for n in "pcr")
        _, planned = cli("data-update", "plan", "--output", str(planned_at))
        assert planned["data"]["change"]["action"] == "FULL_HISTORY_AUDIT", planned
        _, confirmed = cli(
            "request", "--from", str(planned_at), "--action", "confirm",
            "--output", str(confirmed_at),
        )  # fmt: skip
        assert confirmed["data"]["status"] == "APPROVED", confirmed
        assert confirmed["data"]["task_id"] == task, confirmed
        plan_hash = stopped.input.payload["plan"]["content_hash"]
        assert confirmed["data"]["next_requests"]["resume"] == {
            "operation": "RESEARCH_UPDATE_RUN",
            "update_plan_hash": plan_hash,
        }, confirmed
        # The offered run resumes the same Task on the universe its own stage bound, and its data
        # stage runs again with the audit admitted.
        _, resumed = cli(
            "request", "--from", str(confirmed_at), "--action", "resume", "--wait",
            "--output", str(resumed_at),
        )  # fmt: skip
        seen = with_lifecycle(resumed, registry, task)
        assert resumed.get("failure_code") != "research_update.binding_changed", seen
        moved = resumed["data"]["admission"]["resumed_on_own_move"]
        assert (moved["plan_hash"], moved["cycle_id"], moved["owner_task"]) == (
            plan_hash,
            own.cycle_id,
            task,
        ), seen
        assert resumed["data"]["admission"]["task_id"] == task, seen
        assert attempts(task)["update_inputs"] == 2, seen
        assert registry.task(UUID(task)).failure_code != audit_code, seen
        updates = [t.task_id for t in registry.tasks() if t.task_kind == ADVANCEMENT_TASK_KIND]
        assert updates == [UUID(task)], seen


def _held_data(provider: list[HeldDataProvider]) -> Callable[[Path], HeldDataProvider]:
    """The copy's own bars through Monday 2026-09-14, refused until a test says the provider's
    bars are final."""

    def build(workspace: Path) -> HeldDataProvider:
        provider.append(HeldDataProvider(workspace, through=date(2026, 9, 14)))
        provider[0].unavailable = True
        # A recorded signal that the day's bars are not final yet: the provider asks to wait.
        provider[0].unavailable_code = "data.daily_bar_not_final"
        return provider[0]

    return build


def _until(
    found: Callable[[], object],
    what: str,
    live: LocalPortfolioWebSession,
    automation: Callable[[], object] | None = None,
) -> Any:
    """What `found` returns once it is something, read every second within half an hour; else
    every Task the Host holds, with its worker's failure where its command raised one, and the
    automation's own read when given, so a red names whether its cycle ran, refused or waits."""
    end = time.monotonic() + 1800.0
    while time.monotonic() < end:
        if value := found():
            return value
        time.sleep(1)
    tasks = [
        (str(t.task_id), t.task_kind, t.lifecycle.value, t.failure_code)
        + ((failure,) if (failure := live.dispatcher.failure(t.task_id)) else ())
        for t in live.session.task_control_registry.tasks()
        if t.task_kind != "study_verification_sweep"
    ]
    shown = ""
    if automation is not None:
        try:
            shown = "\nautomation show: " + json.dumps(automation(), indent=1, default=str)
        except Exception as error:  # the Tasks above still name the red
            shown = f"\nautomation show failed: {type(error).__name__}: {error}"
    raise AssertionError(f"{what}: {json.dumps(tasks, indent=1)}{shown}")


@pytest.mark.proves(
    "product_host.the_daily_automation_resumes_a_deferral_then_plans_the_next_session"
)
def test_the_daily_update_resumes_its_deferral_then_goes_on_to_the_next_session(
    tmp_path: Path, book_under_review: Path, monkeypatch, capsys
) -> None:
    """the real Host's daily automation resumes Friday's deferral at its retry time,
    publishes Friday once the provider's bars are final, and plans Monday on that publication.
    Nothing queues behind the deferral. Offline: the provider serves the copy's own bars."""

    clock = [datetime(2026, 9, 11, 22, tzinfo=UTC)]  # Friday's bars are due
    held: list[HeldDataProvider] = []
    with forward_copy(
        tmp_path,
        monkeypatch,
        capsys,
        workspace=book_under_review,
        provider_from=_held_data(held),
        clock=lambda: clock[0],
    ) as (live, cli, attempts):
        provider, registry = held[0], live.session.task_control_registry
        automation = live.operations.automation
        assert automation is not None

        def updates() -> list[Any]:
            return [t for t in registry.tasks() if t.task_kind == ADVANCEMENT_TASK_KIND]

        def daily() -> dict[str, Any]:
            return cli("automation", "show")[1]["data"]

        def armed(at: str) -> bool:
            # A failed cycle ends the wait with the automation's read, never a timeout.
            read = daily()
            assert read["failure_code"] is None, json.dumps(read, indent=1, default=str)
            return bool(read["next_due_at"] == at)

        def wake(at: datetime) -> None:
            # The scheduler's own timer firing at `at`: it signals only work due by then.
            clock[0] = at
            assert automation.wake.signal_due_work(at), json.dumps(daily(), default=str)

        on = _json(
            live,
            "/api/research-update/automation",
            method="POST",
            payload={"automation_enabled": True, "automation_package_ids": [PACKAGE]},
        )
        assert on["status"] == "ENABLED_SERVICE_LIFETIME", on
        friday = _until(
            lambda: next((t for t in updates() if t.lifecycle.value == "DEFERRED"), None),
            "Friday's update deferred",
            live,
            daily,
        )
        _, read = cli("research-update", "show", "--task", str(friday.task_id))
        retry, seen = (
            read["data"]["retry_after_at"],
            with_lifecycle(read, registry, str(friday.task_id)),
        )
        assert (read["data"]["status"], retry is not None) == ("DEFERRED", True), seen
        # The automation wakes at the deferral's retry time, not at Monday's session, and nothing
        # queues behind the deferral, the Host's own sweep among them.
        _until(lambda: armed(retry), "armed at the retry time", live, daily)
        assert [t.task_kind for t in registry.tasks() if t.lifecycle.value == "QUEUED"] == []
        # By its retry time the provider's bars are final: the automation resumes the same Task
        # from the stage it deferred in, and it publishes Friday.
        provider.unavailable = False
        wake(datetime.fromisoformat(retry) + timedelta(minutes=1))
        _until(
            lambda: registry.task(friday.task_id).lifecycle.value == "SUCCEEDED",
            "Friday published",
            live,
            daily,
        )
        assert attempts(str(friday.task_id))["update_inputs"] == 2
        # Monday's bars are ready: its cycle plans Monday from Friday's publication, with no
        # person acting. Monday's positions published are (c)'s to read.
        _, published = cli("research-update", "show", "--task", str(friday.task_id))
        friday_publication = published["data"]["publication"]["content_hash"]
        _until(lambda: armed("2026-09-14T22:00:00+00:00"), "armed at Monday", live, daily)
        wake(datetime(2026, 9, 14, 22, tzinfo=UTC))
        monday = _until(
            lambda: next((t for t in updates() if t.task_id != friday.task_id), None),
            "Monday planned",
            live,
            daily,
        )
        planned = monday.input.payload["plan"]
        assert (planned["target"], planned["parent_hash"]) == (
            "2026-09-14",
            friday_publication,
        ), planned
        assert len(updates()) == 2, [(t.task_id, t.lifecycle.value) for t in updates()]
        assert daily()["status"] == "ENABLED_SERVICE_LIFETIME"
        # The person turns the daily update off: nothing reads Monday's update as the Host stops.
        _json(
            live,
            "/api/research-update/automation",
            method="POST",
            payload={"automation_enabled": False, "automation_package_ids": []},
        )
        cli("task", "cancel", str(monday.task_id))


@pytest.mark.proves("product_host.a_plan_answers_a_waiting_update_and_a_cancel_leaves_a_way_on")
def test_a_plan_answers_the_update_that_waits_and_a_cancelled_one_leaves_a_way_on(
    tmp_path: Path, book_under_review: Path, working_membership_provider, monkeypatch, capsys
) -> None:
    """A plan answers the update that waits, and a cancelled one leaves a way on, never a stranded
    workspace. Long (about 3 min): a real installation's deferral, cancel and data update."""

    clock = [datetime(2026, 9, 14, 23, tzinfo=UTC)]
    provider = working_membership_provider(book_under_review)
    with forward_copy(
        tmp_path,
        monkeypatch,
        capsys,
        workspace=book_under_review,
        provider=provider,
        clock=lambda: clock[0],
    ) as (live, cli, _attempts):
        # Activation admits this same update; let that attempt reach its provider stop.
        provider_stopped(live)
        registry = live.session.task_control_registry
        plan = tmp_path / "plan.json"
        # Activation admitted Monday's update, the latest settled close: its plan, run, waits.
        code, planned = cli("research-update", "plan", "--package", PACKAGE, "--output", str(plan))
        assert code == 0, planned
        task = planned["data"]["in_flight"]["task_id"]
        # A Daily's first read, in the bounded default view, names the book that runs forward,
        # and the update with no package named answers that book's same update.
        shell = ["--workspace", str(live.workspace), "workspace", "show"]
        assert main(shell, serve=lambda _: 99) == 0
        shown = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
        assert shown["data"]["runs_forward"] == [
            {"strategy_package_id": PACKAGE, "status": "ACTIVE"}
        ], shown.get("omitted_sections")
        code, unnamed = cli("research-update", "plan")
        assert code == 0, unnamed
        assert unnamed["data"]["update_plan_hash"] == planned["data"]["update_plan_hash"]
        code, deferred = cli("research-update", "show", "--task", task)
        retry = deferred["data"].get("retry_after_at")
        seen = with_lifecycle(deferred, registry, task)
        assert deferred["task_id"] == task
        assert registry.task(UUID(task)).lifecycle.value == "DEFERRED", seen
        assert (code, deferred["data"]["status"], retry is not None) == (3, "DEFERRED", True), seen
        # A plan of the strategy for another session answers the update that waits.
        later = tmp_path / "later.json"
        code, again = cli(
            "research-update", "plan", "--package", PACKAGE, "--through", "2026-09-11",
            "--output", str(later),
        )  # fmt: skip
        assert code == 0, again
        assert again["data"]["update_plan_hash"] == planned["data"]["update_plan_hash"], again
        assert again["data"]["target_session"] == "2026-09-14", again
        code, early = cli("research-update", "run", "--from", str(later))
        assert (code, early["failure_code"]) == (2, "workspace_data_update.retry_not_due"), early
        assert early["data"]["retry_after_at"] == retry, early
        updates = [t.task_id for t in registry.tasks() if t.task_kind == ADVANCEMENT_TASK_KIND]
        assert updates == [UUID(task)], updates
        # A study verification asked for meanwhile waits for the running place, owned: the
        # Supervisor's pass finds nothing parked.
        code, sweep = cli("study", "verify-all")
        verifying = sweep["data"]["task_id"]
        assert registry.task(UUID(verifying)).lifecycle.value == "QUEUED", sweep
        live.operations.supervisor.supervise_once()
        code, waiting = cli("task", "show", verifying)
        seen = with_lifecycle(waiting, registry, verifying)
        assert waiting["data"]["lifecycle"] == "QUEUED", seen
        assert not waiting["data"].get("incident"), seen
        # The person cancels the deferral: the verification it held back runs. Its data stage had
        # bound its candidate list: the cancel returns it to its Panel's own and says so.
        code, cancelled = cli("task", "cancel", task)
        assert registry.task(UUID(task)).lifecycle.value == "CANCELLED", cancelled
        assert "restored_membership" in cancelled["data"], {
            "status": cancelled["data"].get("status"),
            "authorities": [
                (bind.authority, bind.owner_task == task)
                for bind in live.operations.data_update._registry().working_binds()
            ],
            "provider_calls": provider.calls[:8],
        }
        assert cancelled["data"]["restored_membership"]["owner_task"] == task, cancelled
        _until(
            lambda: registry.task(UUID(verifying)).lifecycle.value == "SUCCEEDED",
            "the verification ran",
            live,
        )
        # The next plan plans, restoring nothing twice; the data update settles what was left.
        code, replanned = cli("research-update", "plan", "--package", PACKAGE)
        seen = with_lifecycle(replanned, registry, None)
        assert code == 0 and "restored_membership" not in replanned["data"], seen
        data_plan = tmp_path / "data-plan.json"
        code, planned_data = cli("data-update", "plan", "--output", str(data_plan))
        assert code == 0 and planned_data["data"]["status"] == "PLANNED", planned_data
        code, waits = cli("data-update", "run", "--from", str(data_plan), "--wait")
        data_task, data_retry = waits["data"]["task_id"], waits["data"]["retry_after_at"]
        seen = with_lifecycle(waits, registry, data_task)
        assert (code, waits["data"]["lifecycle"]) == (3, "DEFERRED"), seen
        # The data door's next plan answers the data update that waits.
        resumed_plan = tmp_path / "data-again.json"
        code, again = cli("data-update", "plan", "--output", str(resumed_plan))
        assert again["data"]["plan_hash"] == planned_data["data"]["plan_hash"], again
        # When the bars are final, one member's unexplained move still needs a data decision.
        provider.leave_unexplained_move("SAA", date(2026, 9, 14))
        provider.unavailable = False
        clock[0] = datetime.fromisoformat(data_retry) + timedelta(minutes=1)
        code, settled = cli("data-update", "run", "--from", str(resumed_plan), "--wait")
        seen = with_lifecycle(settled, registry, data_task)
        assert settled["data"]["task_id"] == data_task, seen
        assert (code, settled["failure_code"]) == (2, "data.truth_review_required"), seen
        assert settled["next_requests"]["issues"] == {"operation": "DATA_ISSUES"}, seen
