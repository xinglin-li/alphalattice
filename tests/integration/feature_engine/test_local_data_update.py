"""Existing-workspace update through real Data/Feature owners, offline."""

from __future__ import annotations

import json
import shutil
from dataclasses import asdict
from datetime import date, datetime, timedelta
from functools import partial
from itertools import count
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

import pytest

from alphalattice.control.data_platform.index_changes import renames_said
from alphalattice.control.data_platform.readiness import (
    WorkspaceConsentAction,
    WorkspaceReadinessConsent,
)
from alphalattice.control.product_host.composition.local_web_session import LocalPortfolioWebSession
from alphalattice.control.product_host.composition.research_workspace import (
    ResearchWorkspaceManifest,
    named_workspace_id,
)
from alphalattice.control.product_host.maintenance.data_update import (
    WorkspaceDataUpdateApplication,
    bind_existing_data_workspace,
)
from alphalattice.control.workspace_runtime.content_store import full_content_proof
from alphalattice.foundation.data_layer.history import workspace_on_log
from alphalattice.foundation.market_data_ops.sources.membership import WITHDRAWN
from alphalattice.foundation.market_data_ops.sources.providers import ProviderFetchError
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
from alphalattice.interface.local_application.cli_contract import (
    ANSWER_LANGUAGE,
    envelope,
    task_runs,
)
from alphalattice.interface.local_application.portfolio_research import (
    PortfolioResearchRequestDocument as PortfolioResearchAgentRequest,
)
from tests._support import development_universe, sector_tables
from tests._support.history_fixtures import workspace_recorded
from tests._support.identity_fixtures import fixture_digest
from tests.portfolio_strategy_lab.host_requests import _json
from tests.portfolio_strategy_lab.local_web_support import (
    InstalledAgent,
    _resolved,
    _Resolver,
    admit_market_fixture,
)
from tests.pytest_environment import admitted
from tests.researcher_methodology_surface.real_workspace import (
    HISTORY_START,
    SYMBOLS,
    _bootstrap,
    _listed_as,
)
from tests.researcher_methodology_surface.session_workspace import (
    copy_workspace,
    restore_seed,
    session_workspace,
)
from tests.workspace_maintenance import data_update_support
from tests.workspace_maintenance.data_update_support import _provider
from tests.workspace_maintenance.local_data_provider import (
    NOW,
    recording_provider,
)

ROOT = Path(__file__).resolve().parents[3]
SHORT_HISTORY_FROM = (HISTORY_START + timedelta(days=183)).isoformat()
"""A candidate whose bars start here holds less than the walk's two-year standard floor."""
FULL_HISTORY = 400
"""More sessions than any daily tail reads (the widest lookback is 274), fewer than the walk's two
years: a computation over this many is the listing's whole history."""


@pytest.fixture(scope="session")
def entrant_seed(tmp_path_factory):
    members = tuple(item.symbol for item in development_universe.MAINTENANCE_LISTINGS)
    return data_update_support.prepared_update_seed(tmp_path_factory, "entrant", members)


@pytest.fixture(scope="session")
def current_member_seed(qualified_seed, tmp_path_factory):
    """Advance the approved roster once; keep its real failed source check due for retry."""

    def build(root):
        copy_workspace(qualified_seed, root)
        binding = bind_existing_data_workspace(root)
        admit_market_fixture(root, binding.workspace_id)

        def unavailable_source(**_):
            raise RuntimeError("fixture candidate source unavailable")

        with LocalPortfolioWebSession(
            workspace=root,
            workspace_manifest=binding,
            resolver=_Resolver(_resolved()),
            data_provider=_provider(),
            data_source_loader=unavailable_source,
            clock=lambda: NOW,
        ) as live:
            plan = _json(live, "/api/data-update/plan", method="POST", payload={})
            assert plan["status"] == "PLANNED" and plan["change"] is None, plan
            run = _json(
                live,
                "/api/data-update/run",
                method="POST",
                payload={"update_plan_hash": plan["plan_hash"]},
            )
            live.dispatcher.drain_for_tests(timeout=300)
            status = _json(live, "/api/status?task_id=" + run["task_id"])
            assert status["lifecycle"] == "SUCCEEDED", status
            inputs = _json(live, "/api/data-update")["inputs"]
            assert inputs["panel_through"] == NOW.date().isoformat()
            assert inputs["source_disclosure"] == "LAST_KNOWN_MEMBERSHIP_AFTER_SOURCE_FAILURE"
            assert inputs["sources_checked_at"] == plan["inputs"]["sources_checked_at"]
            assert datetime.fromisoformat(inputs["sources_checked_at"]).date() < NOW.date()
            assert inputs["source_check_failed_at"] == NOW.replace(tzinfo=None).isoformat()
        return {}

    return session_workspace(tmp_path_factory, "maintenance_current_member", build)[0]


@pytest.mark.parametrize("target_current", [True, False])
def test_recovery_lookup_validates_current_binding_only_for_the_selected_plan(target_current):

    from alphalattice.control.data_platform.maintenance.contracts import WorkspaceDataUpdatePlan
    from alphalattice.control.product_host.storage.plan_previews import PreviewRegistry

    owner = object.__new__(WorkspaceDataUpdateApplication)
    owner._previews = PreviewRegistry(
        model=WorkspaceDataUpdatePlan, clock=lambda: NOW, hash_field="content_hash"
    )
    prior = SimpleNamespace(content_hash="a" * 64, current=False)
    selected = SimpleNamespace(content_hash="b" * 64, current=target_current)
    tasks = [SimpleNamespace(task_kind=owner.task_kind, plan=p) for p in (prior, selected)]
    owner.session = SimpleNamespace(task_control_registry=SimpleNamespace(tasks=lambda: tasks))
    checked = []

    def require(plan):
        checked.append(plan.content_hash)
        if not plan.current:
            raise ValueError("workspace_data_update.task_binding_mismatch")

    def parse(task, *, require_current=True):
        # The real parser validates intrinsic identity even for historical Tasks;
        # its optional current binding check belongs only to the selected target.
        if require_current:
            require(task.plan)
        return task.plan

    owner._plan_of = parse
    owner._require_plan = require
    if target_current:
        assert owner.prepare(selected.content_hash) is selected
    else:
        with pytest.raises(ValueError, match="task_binding_mismatch"):
            owner.prepare(selected.content_hash)
    assert checked == [selected.content_hash]


def test_data_change_scope_never_turns_into_an_arbitrary_audit_grant():
    from alphalattice.control.data_platform.maintenance.contracts import WorkspaceDataChange

    change = WorkspaceDataChange.seal(
        action="FULL_HISTORY_AUDIT", full_history_listing_ids=("one",)
    )
    assert change.full_history_listing_ids == ("one",)
    for values in (
        {"action": "UNIVERSE"},
        {"action": "FULL_HISTORY_AUDIT", "full_history_listing_ids": ()},
        {
            "action": "FULL_HISTORY_AUDIT",
            "full_history_listing_ids": ("one",),
            "additions": ("OTHER",),
        },
        {
            "action": "UNIVERSE",
            "transition_id": "a",
            "candidate_document_hash": "b",
            "additions": ("X",),
            "removals": ("X",),
        },
    ):
        with pytest.raises(ValueError):
            WorkspaceDataChange.seal(**values)


def test_data_change_confirmation_is_human_only_before_any_io():
    """requirement: a stock-list change's confirmation by any caller but the person is refused
    once its plan is read, before any session, Task or write."""

    owner = object.__new__(WorkspaceDataUpdateApplication)
    universe = SimpleNamespace(change=SimpleNamespace(action="UNIVERSE"))
    owner.changes = SimpleNamespace(load_plan=lambda _plan_hash: universe)  # type: ignore[assignment]
    for caller in ("INSTALLED_AGENT", "SERVICE_AUTOMATION"):
        with pytest.raises(ValueError, match="human_confirmation_required"):
            owner.confirm("a" * 64, caller=caller)


def test_verified_universe_proposal_requires_human_and_binds_book_head(qualified, tmp_path):
    workspace = tmp_path / "workspace"
    shutil.copytree(qualified, workspace)
    manifest = bind_existing_data_workspace(workspace)
    admit_market_fixture(workspace, manifest.workspace_id)
    provider = _provider()
    # The company that joins is the one that leaves, under a new ticker.
    bootstrap = _listed_as(_bootstrap((*SYMBOLS[1:], "NEW")), "NEW", SYMBOLS[0], "NASDAQ100")
    change_time = NOW + timedelta(days=7)
    with LocalPortfolioWebSession(
        workspace=workspace,
        workspace_manifest=manifest,
        resolver=_Resolver(_resolved()),
        data_provider=provider,
        data_source_loader=lambda **_: bootstrap,
        clock=lambda: change_time,
    ) as service:
        owner = service.operations.data_update
        market = MarketDataRepository(workspace)
        gate = owner._readiness(market)
        assert (
            gate.refresh_sources_if_due(observed_at=change_time).status.value
            == "MANIFEST_UPDATE_PENDING"
        )
        heads = {"a" * 64: ("b" * 64, ())}
        owner.portfolio_obligations = lambda: heads
        plan = _json(service, "/api/data-update/plan", method="POST", payload={})
        assert plan["status"] == "CONFIRMATION_REQUIRED"
        assert not plan.get("next_requests")
        assert plan["next_templates"]["confirm"] == {
            "operation": "DATA_CHANGE_CONFIRM",
            "update_plan_hash": plan["plan_hash"],
            "person_confirmation": {"question": None, "words": None},
        }
        assert plan["change"]["additions"] == ["NEW"]
        assert plan["change"]["removals"] == [SYMBOLS[0]]
        assert plan["change"]["renamed"] == [[SYMBOLS[0], "NEW"]]
        assert plan["renamed"] == list(renames_said([(SYMBOLS[0], "NEW")]))
        for language, moved in (
            ("en", f"Left: {SYMBOLS[0]}. Joined: NEW. Shall I use the new list?"),
            ("zh", f"退出\uff1a{SYMBOLS[0]}。新增\uff1aNEW。是否采用新名单\uff1f"),
        ):
            held = ANSWER_LANGUAGE.set(language)
            printed = envelope(
                operation="DATA_UPDATE_PLAN", outcome="OK", body=plan, elapsed_seconds=0
            )
            ANSWER_LANGUAGE.reset(held)
            assert moved in printed["detail"] and "`confirm`" in printed["detail"]
        assert provider.calls == []
        before = len(service.session.task_control_registry.tasks())
        agent = InstalledAgent(service.operations)
        refused = json.loads(
            agent.invoke(
                PortfolioResearchAgentRequest(
                    operation="DATA_CHANGE_CONFIRM", update_plan_hash=plan["plan_hash"]
                )
            )
        )
        assert refused == {"refused": "workspace_data_update.human_confirmation_required"}
        assert len(service.session.task_control_registry.tasks()) == before
        heads["a" * 64] = ("c" * 64, ())
        with pytest.raises(ValueError, match="proposal_stale"):
            owner.confirm(plan["plan_hash"], caller="HUMAN")
        heads["a" * 64] = ("b" * 64, ())
        approved = _json(
            service,
            "/api/data-update/confirm",
            method="POST",
            payload={"update_plan_hash": plan["plan_hash"]},
        )
        repeated = _json(
            service,
            "/api/data-update/confirm",
            method="POST",
            payload={"update_plan_hash": plan["plan_hash"]},
        )
        assert approved == repeated and approved["lifecycle"] == "QUEUED"
        # Nothing starts it but its own run: that is the step it owes, and no wait stands there.
        assert approved["next_action"] == "RESUME_APPROVED_WORK" and not task_runs(approved)
        assert len(service.session.task_control_registry.tasks()) == before + 1
        assert provider.calls == []
        stored = owner.changes.content.artifact_path(
            category="data-update-plans", content_hash=plan["plan_hash"]
        )
        original = stored.read_bytes()
        stored.write_text(original.decode().replace('"UNIVERSE"', '"OTHER"'))
        # The changed plan is refused where it is proved: in full proof (LAWS.md EV2).
        with full_content_proof(), pytest.raises(ValueError):
            owner.confirm(plan["plan_hash"], caller="HUMAN")
        stored.write_bytes(original)
        # The approved change starts its onboarding and the Host ends under it, unsettled.
        registry = service.session.task_control_registry
        task = registry.task(UUID(approved["task_id"]))
        gate.start_approved_onboarding(
            WorkspaceReadinessConsent(
                consent_id=uuid5(NAMESPACE_URL, plan["plan_hash"]),
                market_profile_id="us-current-index-research",
                action=WorkspaceConsentAction.REFRESH_MANIFEST,
                approved_at=task.admitted_at,
            )
        )
        registry.start_next(
            compatibility=owner.compatibility(task),
            worker_instance_id=uuid4(),
            observed_at=change_time,
            expected_task_id=task.task_id,
        )
    _next_start_names_the_onboarding_owner(workspace, manifest, change_time, task.task_id)


def _next_start_names_the_onboarding_owner(
    workspace: Path, manifest: ResearchWorkspaceManifest, now: datetime, task_id: UUID
) -> None:
    """At the next Host start the onboarding's owner is owed a recovery; the data plan and the
    Daily, asked first, name it to wait on before any package, book or input read."""
    from alphalattice.control.product_host.composition.application_session import (
        WorkspaceApplicationSession,
    )
    from alphalattice.control.product_host.composition.decision_advancement import (
        DecisionAdvancementApplication,
    )
    from alphalattice.control.task_control.contracts import TaskLifecycle

    with WorkspaceApplicationSession.acquire(workspace) as session:
        assert session.task_control_registry.task(task_id).lifecycle is (
            TaskLifecycle.RECOVERY_REQUIRED
        )
        stored = MarketDataRepository(workspace).readiness.load("us-current-index-research")
        assert stored is not None and stored.status == "ONBOARDING_IN_PROGRESS"
        data = WorkspaceDataUpdateApplication(session=session, manifest=manifest, clock=lambda: now)
        unread = SimpleNamespace(scoring=SimpleNamespace())  # a book read here fails the case
        daily = DecisionAdvancementApplication(
            SimpleNamespace(calibration=unread, session=session, clock=lambda: now), data
        )
        wait = {"operation": "STATUS", "task_id": str(task_id), "wait_seconds": 20}
        for answer, code in (
            (data.plan(fresh=True), "workspace_data_update.existing_owner_action_required"),
            (daily.plan("any-installed-package"), "research_update.workspace_transition_required"),
        ):
            assert (answer["failure_code"], answer["blocking_task_id"]) == (code, str(task_id))
            assert answer["next_requests"]["wait"] == wait


@pytest.mark.parametrize("repair_source", [True, False])
def test_a_partial_membership_update_reopens_its_exact_approved_task(
    qualified, tmp_path, repair_source
):
    """A terminal source stop preserves approval and verified work across a real restart."""

    from alphalattice.control.data_platform.readiness import build_workspace_readiness
    from alphalattice.control.task_control.contracts import TaskLifecycle
    from alphalattice.foundation.feature_engine.storage.repositories import PanelStateRepository

    workspace = tmp_path / "partial-membership"
    shutil.copytree(qualified, workspace)
    binding = bind_existing_data_workspace(workspace)
    admit_market_fixture(workspace, binding.workspace_id)
    market = MarketDataRepository(workspace)
    prior = market.load_universe_manifest(
        market.readiness.load("us-current-index-research").active_manifest_id
    )
    source = _bootstrap((*SYMBOLS[1:], "NEW"))
    changed_at = NOW + timedelta(days=1)
    provider = recording_provider(symbols=(*SYMBOLS, "NEW"), now=changed_at)
    provider.sectors["NEW"] = "Sector-0"
    fetch = provider.fetch_daily
    corrupt = True
    rejected_row_count = None

    def source_response(symbols, **kwargs):
        nonlocal rejected_row_count
        rows = fetch(symbols, **kwargs)
        active = market.readiness.load("us-current-index-research")
        if corrupt and active.active_manifest_revision != prior.revision_sha256:
            for symbol in symbols:
                # An invalid action stays an integrity refusal even for a removed member;
                # the missing-tail disposition of its price rows grants no other binding.
                if symbol == SYMBOLS[0] and rows[symbol]:
                    rows[symbol][0]["split_ratio"] = -1
                    rejected_row_count = len(rows[symbol])
        return rows

    provider.fetch_daily = source_response
    settings = dict(
        workspace=workspace,
        workspace_manifest=binding,
        resolver=_Resolver(_resolved()),
        data_provider=provider,
        data_source_loader=lambda **_: source,
        clock=lambda: changed_at,
    )
    with LocalPortfolioWebSession(**settings) as live:
        build_workspace_readiness(
            market,
            profile_path=ROOT / "config/market-profiles/us-current-index-research.yaml",
            provider=provider,
            source_loader=lambda **_: source,
        ).refresh_sources_if_due(observed_at=changed_at)
        plan = _json(live, "/api/data-update/plan", method="POST", payload={})
        assert plan["status"] == "CONFIRMATION_REQUIRED"
        approved = _json(
            live,
            "/api/data-update/confirm",
            method="POST",
            payload={"update_plan_hash": plan["plan_hash"]},
        )
        task_id = UUID(approved["task_id"])
        _json(
            live,
            "/api/data-update/run",
            method="POST",
            payload={"update_plan_hash": plan["plan_hash"]},
        )
        live.dispatcher.drain_for_tests(timeout=300)
        stopped = _json(live, "/api/status?task_id=" + str(task_id))
        assert stopped["lifecycle"] == "BLOCKED", stopped
        assert stopped["latest_failure_code"] == "data.sanitizer.corrupted_payload"
        assert stopped["failure_cause"]["unit"] == SYMBOLS[0]
        assert stopped["failure_cause"]["exception_type"] == "CorruptedPayload"
        assert rejected_row_count is not None
        assert stopped["failure_cause"]["row_count"] == rejected_row_count
        assert stopped["failure_cause"]["sanitizer_code"] == "INVALID_ACTION"
        assert (
            live.operations.data_update.readback(task_id)["failure_cause"]
            == stopped["failure_cause"]
        )
        registry = live.session.task_control_registry
        original = registry.task(task_id)
        verified = registry.work_items(task_id)[0]
        assert verified.lifecycle.value == "VERIFIED" and verified.attempt_count == 1
        journal = market.manifest_transition(plan["change"]["transition_id"])
        assert journal.lifecycle == "ACTIVATED" and journal.approved_at is not None
        panel = PanelStateRepository(
            market.database, market_data=market
        ).feature_panel_snapshot_for_active("us-current-index-research")
        assert panel["manifest_revision"] == journal.prior_manifest_revision
        assert journal.next_manifest_revision != journal.prior_manifest_revision
        assert live.operations.data_update.readback(task_id)["receipt"] is None
        events = market.membership_events("us-current-index-research")

    corrupt = not repair_source
    # Reopening later lets the source use its remaining attempt in a new observation.
    changed_at += timedelta(seconds=1)
    with LocalPortfolioWebSession(**settings) as live:
        agent = InstalledAgent(live.operations)
        recovery = json.loads(
            agent.invoke(PortfolioResearchAgentRequest(operation="TASK_RECOVERY", task_id=task_id))
        )
        assert recovery["health"]["status"] == "TERMINAL_BLOCKED"
        assert recovery["stop"]["recoverable"] is False
        replan = recovery["next_requests"]["replan"]
        assert replan["recovery_task_id"] == str(task_id)
        fetched = len(provider.calls)
        stale = json.loads(
            agent.invoke(
                PortfolioResearchAgentRequest(
                    **{**replan, "recovery_task_hash": fixture_digest("unknown recovery task")}
                )
            )
        )
        assert stale["failure_code"] == "local_application.confirmation_stale"
        assert len(provider.calls) == fetched
        assert live.session.task_control_registry.task(task_id) == original
        # Hostile drift in synthetic source authority cannot become a continuation grant.
        # Use its public writer; the unchanged active Manifest and Panel do not excuse a
        # different candidate document from the one the person approved.
        readiness = market.readiness.load("us-current-index-research")
        saved_state = asdict(readiness)
        saved_state["observed_at"] = saved_state.pop("updated_at")
        drifted = {**saved_state["active_candidate_manifest_document"], "unapproved": True}
        market.readiness.save(**{**saved_state, "active_candidate_manifest_document": drifted})
        try:
            refused = json.loads(agent.invoke(PortfolioResearchAgentRequest(**replan)))
            assert refused["failure_code"] == "workspace_data_update.transition_not_verified"
            assert len(provider.calls) == fetched
            assert live.session.task_control_registry.task(task_id) == original
            assert live.session.task_control_registry.work_items(task_id)[0] == verified
            assert live.operations.data_update.readback(task_id)["receipt"] is None
        finally:
            market.readiness.save(**saved_state)
        assert market.readiness.load("us-current-index-research") == readiness
        preview = json.loads(agent.invoke(PortfolioResearchAgentRequest(**replan)))
        assert preview["status"] == "PLANNED"
        assert preview["plan_hash"] == plan["plan_hash"]
        assert preview["change"] == plan["change"]
        assert preview["target_session"] == plan["target_session"]
        assert preview["next_requests"]["run"]["operation"] == "DATA_UPDATE_RUN"
        run = json.loads(
            agent.invoke(PortfolioResearchAgentRequest(**preview["next_requests"]["run"]))
        )
        assert run["task_id"] == str(task_id)
        live.dispatcher.drain_for_tests(timeout=300)
        registry = live.session.task_control_registry
        final = registry.task(task_id)
        assert final.input == original.input and final.admitted_at == original.admitted_at
        assert registry.work_items(task_id)[0] == verified
        assert registry.work_items(task_id)[1].attempt_count == 2
        assert market.manifest_transition(journal.transition_id) == journal
        assert len([t for t in registry.tasks() if t.task_kind == final.task_kind]) == 1
        final_events = market.membership_events("us-current-index-research")
        assert all(event in final_events for event in events)
        assert len({(e.listing_id, e.kind) for e in final_events}) == len(final_events)
        if repair_source:
            assert final.lifecycle is TaskLifecycle.SUCCEEDED, final.failure_code
            assert live.operations.data_update.readback(task_id)["receipt"] is not None
        else:
            assert final.lifecycle is TaskLifecycle.BLOCKED
            assert final.failure_code == "data.sanitizer.corrupted_payload"
            assert final_events == events
            assert live.operations.data_update.readback(task_id)["receipt"] is None


@pytest.mark.private_data  # it updates its copy's market data
@pytest.mark.parametrize(
    "candidate_features_available",
    ["recoverable_range", "recoverable_sector", "recoverable_history"],
)
def test_new_source_member_is_feature_qualified_before_entry_and_its_history_stays_out(
    entrant_seed, tmp_path, monkeypatch, candidate_features_available
):
    """Control: New source member is feature qualified before entry and its history stays out."""
    from alphalattice.control.task_control.child import ChildCalls
    from alphalattice.foundation.feature_engine.storage.repositories import PanelStateRepository
    from alphalattice.foundation.market_data_ops.sources.manifest import (
        build_current_index_acquisition_manifest,
    )

    workspace = tmp_path / "new-member"
    copy_workspace(entrant_seed, workspace)
    binding = bind_existing_data_workspace(workspace)
    source_members = (
        *development_universe.MAINTENANCE_LISTINGS,
        development_universe.Listing("NEW", "SP500", "Technology"),
    )
    candidate = development_universe.bootstrap(listings=source_members)
    tomorrow = NOW + timedelta(days=1)
    clock_now = NOW
    provider = development_universe.DevelopmentProvider(
        clock=lambda: clock_now,
        sessions=development_universe.calendar_sessions(end=development_universe.THROUGH),
        listings=source_members,
    )
    entrant = build_current_index_acquisition_manifest(
        ROOT / "config/market-profiles/us-current-index-research.yaml", candidate
    ).listing_for_symbol("NEW")
    assert entrant is not None
    if candidate_features_available == "recoverable_history":
        fetch = provider.fetch_daily

        def short_history(symbols, **kwargs):
            result = fetch(symbols, **kwargs)
            if "NEW" in result and clock_now == NOW:
                result["NEW"] = tuple(
                    row for row in result["NEW"] if row["session_date"] >= SHORT_HISTORY_FROM
                )
            return result

        monkeypatch.setattr(provider, "fetch_daily", short_history)
    elif candidate_features_available == "recoverable_sector":
        from alphalattice.foundation.market_data_ops.sources.providers import ProviderFetchError

        sector_fetch = provider.fetch_current_sector

        def missing_sector(*, provider_symbol):
            if provider_symbol == "NEW" and clock_now == NOW:
                raise ProviderFetchError(
                    "sector.missing_current_sector", "not observed yet", retryable=False
                )
            return sector_fetch(provider_symbol=provider_symbol)

        monkeypatch.setattr(provider, "fetch_current_sector", missing_sector)
    else:
        fetch = provider.fetch_daily
        flat_session = tuple(day for day in provider.sessions if day <= NOW.date())[-21]

        def with_zero_volume(symbols, **kwargs):
            result = fetch(symbols, **kwargs)
            if "NEW" in result:
                result["NEW"] = tuple(
                    {**row, "open": row["close"], "high": row["close"], "low": row["close"]}
                    if date.fromisoformat(row["session_date"]) == flat_session
                    else row
                    for row in result["NEW"]
                )
            return result

        monkeypatch.setattr(provider, "fetch_daily", with_zero_volume)
    market = MarketDataRepository(workspace)
    held_manifest = market.current_quality_filtered_research_manifest(
        market_profile_id="us-current-index-research"
    )
    incumbents = {item.listing_id for item in held_manifest.listings}
    calls = []
    made = ChildCalls.make

    # A listing's Feature computation and the sessions handed to its Host worker.
    def counted(self, arguments, **shipped):
        if "projected_bars" in arguments:
            calls.append(
                (
                    arguments["listing_id"],
                    market.membership_events("us-current-index-research"),
                    len(arguments["projected_bars"]),
                )
            )
        return made(self, arguments, **shipped)

    monkeypatch.setattr(ChildCalls, "make", counted)
    with LocalPortfolioWebSession(
        workspace=workspace,
        workspace_manifest=binding,
        resolver=_Resolver(_resolved()),
        data_provider=provider,
        data_source_loader=lambda **_: candidate,
        clock=lambda: clock_now,
    ) as live:
        live.operations.data_update._readiness(market).refresh_sources_if_due(observed_at=NOW)
        plan = _json(live, "/api/data-update/plan", method="POST", payload={})
        assert plan["status"] == "CONFIRMATION_REQUIRED" and plan["change"]["additions"] == ["NEW"]
        assert not market.membership_events("us-current-index-research")
        queued = _json(
            live,
            "/api/data-update/confirm",
            method="POST",
            payload={"update_plan_hash": plan["plan_hash"]},
        )
        _, status = data_update_support.run_update_to_status(
            live, {"update_plan_hash": plan["plan_hash"]}, task_id=queued["task_id"]
        )
        assert status["lifecycle"] == "SUCCEEDED", json.dumps(status.get("failure_cause", status))
        current = market.current_quality_filtered_research_manifest(
            market_profile_id="us-current-index-research"
        )
        assert {item.listing_id for item in current.listings} == incumbents
        assert not market.membership_events("us-current-index-research")
        deferred = _json(live, f"/api/data-update?task_id={queued['task_id']}")["cycle"][
            "change_set"
        ]
        assert (deferred["membership_additions"], deferred["membership_removals"]) == (0, 0)
        own_calls = [item for item in calls if item[0] == entrant.listing_id]
        if candidate_features_available == "recoverable_history":
            assert own_calls == []
        else:
            assert len(own_calls) == 1 and not own_calls[0][1] and own_calls[0][2] > FULL_HISTORY
        snapshot = PanelStateRepository(
            market.database, market_data=market
        ).feature_panel_snapshot_for_active("us-current-index-research")
        from alphalattice.control.workspace_runtime.artifacts import ArtifactResolver

        payload = ArtifactResolver(workspace / "artifacts").load_feature_panel_manifest(
            str(snapshot["manifest_uri"])
        )
        assert payload["safe_summary"]["membership"]["as_of_member_count"] == len(incumbents)
        assert payload["active_listing_count"] == len(incumbents)
        repeated = _json(
            live,
            "/api/data-update/run",
            method="POST",
            payload={"update_plan_hash": plan["plan_hash"]},
        )
        assert repeated["status"] == "REUSED_EXACT" and repeated["task_id"] is None
        clock_now = tomorrow
        prices_before = len(provider.calls)
        recheck = _json(live, "/api/data-update/plan", method="POST", payload={})
        assert recheck["status"] == "PLANNED", recheck
        scope_key = (
            "candidate_data_recheck"
            if candidate_features_available == "recoverable_history"
            else "candidate_recheck"
        )
        assert recheck[scope_key]["listing_ids"] == [entrant.listing_id]
        _, result = data_update_support.run_update_to_status(
            live, {"update_plan_hash": recheck["plan_hash"]}
        )
        assert result["lifecycle"] == "SUCCEEDED", result
        events = market.membership_events("us-current-index-research")
        assert [(event.listing_id, event.kind) for event in events] == [
            (entrant.listing_id, "ENTRY")
        ]
        assert events[0].effective_session > tomorrow.date()
        accepted = _json(live, f"/api/data-update?task_id={result['task_id']}")["cycle"][
            "change_set"
        ]
        assert (accepted["membership_additions"], accepted["membership_removals"]) == (1, 0)
        daily_calls = [
            (symbol, start)
            for kind, symbol, start, _ in provider.calls[prices_before:]
            if kind == "daily"
        ]
        assert all(start > HISTORY_START for _, start in daily_calls)
        if candidate_features_available == "recoverable_history":
            assert all(symbol == "NEW" for symbol, start in daily_calls if start < date(2026, 1, 1))
            raw_scope = market.latest_current_universe_onboarding_disclosure(
                market_profile_id="us-current-index-research"
            )
            assert raw_scope["candidate_listing_count"] == 1
            assert raw_scope["state_counts"] == {"FEATURE_READY": 1}
        assert sum(item[0] == entrant.listing_id and item[2] > FULL_HISTORY for item in calls) == 1
        assert not [
            q
            for q in PanelStateRepository(
                market.database, market_data=market
            ).active_listing_quarantines(
                current.revision_sha256,
                include_profile_history=True,
                qualification_domain=(
                    "SECTOR_REFERENCE"
                    if candidate_features_available == "recoverable_sector"
                    else "BASE_FEATURES"
                ),
            )
            if q.listing_id == entrant.listing_id
        ]
        # The already-approved entrant joins on its effective day, without
        # another membership confirmation or another whole-history backfill.
        clock_now = tomorrow + timedelta(days=1)
        next_plan = _json(live, "/api/data-update/plan", method="POST", payload={})
        assert next_plan["status"] != "CONFIRMATION_REQUIRED", next_plan
        _, next_status = data_update_support.run_update_to_status(
            live, {"update_plan_hash": next_plan["plan_hash"]}
        )
        assert next_status["lifecycle"] == "SUCCEEDED", next_status.get(
            "latest_failure_code", next_status
        )
        current_changes = _json(live, "/api/data-update")["cycle"]["change_set"]
        assert current_changes["membership_additions"] == 0
        historical = _json(live, f"/api/data-update?task_id={result['task_id']}")["cycle"][
            "change_set"
        ]
        assert historical == accepted
        next_snapshot = PanelStateRepository(
            market.database, market_data=market
        ).feature_panel_snapshot_for_active("us-current-index-research")
        next_payload = ArtifactResolver(workspace / "artifacts").load_feature_panel_manifest(
            str(next_snapshot["manifest_uri"])
        )
        assert (
            next_payload["safe_summary"]["membership"]["as_of_member_count"] == len(incumbents) + 1
        )
        assert next_payload["chunks"][:-1] == payload["chunks"][:-1]
        assert market.membership_events("us-current-index-research") == events
        # Only one preparation consumed the entrant's full history.
        assert sum(item[0] == entrant.listing_id and item[2] > FULL_HISTORY for item in calls) == 1


@pytest.mark.private_data  # it updates its copy's market data
@pytest.mark.proves("product_host.a_stopped_update_holding_the_list_offers_its_cancel")
@pytest.mark.parametrize(
    "holds", ["", "a-list", "an-entry"], ids=["holds-no-list", "holds-the-list", "holds-an-entry"]
)
def test_a_stopped_update_that_holds_the_stock_list_offers_its_cancel(
    entrant_seed, tmp_path, monkeypatch, holds
):
    """A stopped update whose recheck moved the stock list is named by the next day's plan with its
    read and its cancel; the cancel sent as printed, the new day is planned, and lets in anew a
    stock the recheck had let in. One that moved no list is neither named nor cancelled."""
    workspace = tmp_path / "stopped-recheck"
    copy_workspace(entrant_seed, workspace)
    binding = bind_existing_data_workspace(workspace)
    admit_market_fixture(workspace, binding.workspace_id)
    members = development_universe.MAINTENANCE_LISTINGS
    if holds:  # its zero-volume days set it aside again every day; without them it is let in
        set_aside = ("NEW", "SP500", "Technology", ("zero-volume",) * (holds == "a-list"))
        members = (*members, development_universe.Listing(*set_aside))
    days = [NOW]
    provider = development_universe.DevelopmentProvider(
        clock=lambda: days[-1],
        sessions=development_universe.calendar_sessions(end=development_universe.THROUGH),
        listings=members,
    )
    bars, second_day = provider.bars_for, NOW + timedelta(days=1)

    def jumped(symbol):  # an unexplained move on the second day stops its update for a review
        newest = max(day for day in provider.sessions if day <= second_day.date())
        moved = symbol == members[0].symbol and days[-1] > NOW
        return [
            row.rescaled(2.0) if moved and row.session == newest else row for row in bars(symbol)
        ]

    monkeypatch.setattr(provider, "bars_for", jumped)
    sector = provider.fetch_current_sector

    def sector_since(*, provider_symbol):  # NEW's Sector arrives on the second day
        if (holds, provider_symbol, days[-1]) == ("an-entry", "NEW", NOW):
            raise ProviderFetchError("sector.missing_current_sector", "not yet", retryable=False)
        return sector(provider_symbol=provider_symbol)

    monkeypatch.setattr(provider, "fetch_current_sector", sector_since)
    market = MarketDataRepository(workspace)

    def changes():
        return [
            (item.kind, item.authority == WITHDRAWN)
            for item in market.membership_events("us-current-index-research")
        ]

    with LocalPortfolioWebSession(
        workspace=workspace,
        workspace_manifest=binding,
        resolver=_Resolver(_resolved()),
        data_provider=provider,
        data_source_loader=lambda **_: development_universe.bootstrap(listings=members),
        clock=lambda: days[-1],
    ) as live:
        app = live.operations.data_update

        def plan():
            return _json(live, "/api/data-update/plan", method="POST", payload={})

        def run(planned):
            request = {"update_plan_hash": planned["plan_hash"]}
            if planned["status"] == "CONFIRMATION_REQUIRED":
                _json(live, "/api/data-update/confirm", method="POST", payload=request)
            return data_update_support.run_update_to_status(live, request)[1]

        if holds:
            readiness = app._readiness(MarketDataRepository(workspace))
            readiness.refresh_sources_if_due(observed_at=NOW)
            assert run(plan())["lifecycle"] == "SUCCEEDED"
        days.append(second_day)
        stopped = run(plan())
        assert stopped["latest_failure_code"] == "data.truth_review_required", stopped
        assert changes() == [("ENTRY", False)] * (holds == "an-entry")
        said = {one for work in app._registry().membership_work() for one in work.events}
        written = market.membership_events("us-current-index-research")
        assert said == {item.event_hash for item in written}  # its own record, before the journal
        days.append(second_day + timedelta(days=1))
        offered, days_own = plan(), app.plan(fresh=True)  # a day's positions plan its own stage
        if holds:
            read = {"operation": "STATUS", "task_id": stopped["task_id"]}
            for answer in (offered, days_own):
                assert (answer["failure_code"], answer["blocking_task_id"]) == (
                    "workspace_data_update.existing_owner_action_required",
                    stopped["task_id"],
                )
                assert answer["next_requests"]["read"] == read
            cancel = offered["next_requests"]["cancel"]
            assert cancel.pop("operation") == "CANCEL"
            _json(live, "/api/cancel", method="POST", payload=cancel)
            offered, days_own = plan(), app.plan(fresh=True)
        assert (offered["status"], days_own["status"]) == ("PLANNED", "PLANNED"), offered
        assert "blocking_task_id" not in offered
        state = _json(live, "/api/status?task_id=" + stopped["task_id"])["lifecycle"]
        assert state == ("CANCELLED" if holds else "BLOCKED")
        if holds == "an-entry":
            assert changes() == [("ENTRY", False), ("EXIT", True)]
            monkeypatch.setattr(provider, "bars_for", bars)
            assert run(offered)["lifecycle"] == "SUCCEEDED"
            assert changes() == [("ENTRY", False), ("EXIT", True), ("ENTRY", False)]
            listed = market.current_quality_filtered_research_manifest(
                market_profile_id="us-current-index-research"
            )
            assert listed.listing_for_symbol("NEW") is not None


def test_a_stale_member_on_the_entrant_recheck_day_is_governed_before_any_feature_work(
    qualified, tmp_path, monkeypatch
):
    """A member that fails on a day with an entrant's recheck is judged over the members alone,
    before any Feature work: the entrant waits outside, and setting the member aside is offered."""

    from alphalattice.control.task_control.child import ChildCalls
    from alphalattice.foundation.feature_engine.storage.repositories import PanelStateRepository
    from alphalattice.foundation.market_data_ops.sources.manifest import (
        build_current_index_acquisition_manifest,
    )
    from alphalattice.foundation.market_data_ops.sources.providers import ProviderFetchError

    workspace = tmp_path / "entrant-stale-member"
    shutil.copytree(qualified, workspace)
    binding = bind_existing_data_workspace(workspace)
    admit_market_fixture(workspace, binding.workspace_id)
    symbols = (*SYMBOLS, "NEW")
    candidate = _bootstrap(symbols)
    tomorrow = NOW + timedelta(days=1)
    clock_now = NOW
    provider = recording_provider(symbols=symbols, now=tomorrow + timedelta(days=1))
    provider.sectors["NEW"] = "Sector-0"
    entrant = build_current_index_acquisition_manifest(
        ROOT / "config/market-profiles/us-current-index-research.yaml", candidate
    ).listing_for_symbol("NEW")
    assert entrant is not None
    sector_fetch = provider.fetch_current_sector

    def missing_sector(*, provider_symbol):
        if provider_symbol == "NEW" and clock_now == NOW:
            raise ProviderFetchError(
                "sector.missing_current_sector", "not observed yet", retryable=False
            )
        return sector_fetch(provider_symbol=provider_symbol)

    monkeypatch.setattr(provider, "fetch_current_sector", missing_sector)
    stale_symbol = SYMBOLS[1]
    stale = {"on": False}
    fetch = provider.fetch_daily

    def stale_member(symbols, **kwargs):
        result = fetch(symbols, **kwargs)
        if stale["on"] and stale_symbol in result:
            result[stale_symbol] = [
                row for row in result[stale_symbol] if row["session_date"] <= NOW.date().isoformat()
            ]
        return result

    monkeypatch.setattr(provider, "fetch_daily", stale_member)
    market = MarketDataRepository(workspace)
    panel_state = PanelStateRepository(market.database, market_data=market)
    built: list[str] = []
    made = ChildCalls.make

    # A listing's Feature computation, as the build hands it to a Host worker (W10).
    def counted(self, arguments, **shipped):
        if "projected_bars" in arguments:
            built.append(arguments["listing_id"])
        return made(self, arguments, **shipped)

    monkeypatch.setattr(ChildCalls, "make", counted)
    with LocalPortfolioWebSession(
        workspace=workspace,
        workspace_manifest=binding,
        resolver=_Resolver(_resolved()),
        data_provider=provider,
        data_source_loader=lambda **_: candidate,
        clock=lambda: clock_now,
    ) as live:
        live.operations.data_update._readiness(market).refresh_sources_if_due(observed_at=NOW)
        plan = _json(live, "/api/data-update/plan", method="POST", payload={})
        assert plan["status"] == "CONFIRMATION_REQUIRED" and plan["change"]["additions"] == ["NEW"]
        _json(
            live,
            "/api/data-update/confirm",
            method="POST",
            payload={"update_plan_hash": plan["plan_hash"]},
        )
        started = _json(
            live,
            "/api/data-update/run",
            method="POST",
            payload={"update_plan_hash": plan["plan_hash"]},
        )
        live.dispatcher.drain_for_tests(timeout=300)
        status = _json(live, "/api/status?task_id=" + started["task_id"])
        assert status["lifecycle"] == "SUCCEEDED", status.get("latest_failure_code", status)
        day_one = panel_state.feature_panel_snapshot_for_active("us-current-index-research")
        assert day_one is not None
        prior = market.current_quality_filtered_research_manifest(
            market_profile_id="us-current-index-research"
        )
        assert prior.listing_for_symbol("NEW") is None
        stale_listing = prior.listing_for_symbol(stale_symbol)
        assert stale_listing is not None
        built_day_one = len(built)

        # Day two: the entrant's recheck rides on the parent; one member is stale.
        clock_now = tomorrow
        stale["on"] = True
        recheck = _json(live, "/api/data-update/plan", method="POST", payload={})
        assert recheck["status"] == "PLANNED", recheck
        assert recheck["candidate_recheck"]["listing_ids"] == [entrant.listing_id]
        request = {"update_plan_hash": recheck["plan_hash"]}
        rerun = _json(live, "/api/data-update/run", method="POST", payload=request)
        live.dispatcher.drain_for_tests(timeout=300)
        status = _json(live, "/api/status?task_id=" + rerun["task_id"])
        assert status["lifecycle"] == "BLOCKED", status.get("worker_failure") or status
        assert status["latest_failure_code"] == "data.truth_review_required", (
            status["latest_failure_code"],
            f"feature units built before the stop: {len(built) - built_day_one}",
        )
        assert len(built) == built_day_one, "Feature work started before the data decision"
        issues = _json(live, "/api/workspace/data-issues")
        (issue,) = [item for item in issues["issues"] if item["status"] == "AWAITING_CHOICE"]
        case = issue["case"]
        # Every case named in a line beside the whole page, and the pending view offered
        # first; one page holds them all, so none follows.
        assert issues["case_count"] == len(issues["case_index"]) == len(issues["issues"])
        assert issues["case_index"][0]["case_token"] == case["case_token"]
        assert issues["next_requests"]["pending"] == {"operation": "PENDING_DECISIONS"}
        assert "next_page" not in issues["next_requests"]
        assert case["listing_ids"] == [stale_listing.listing_id]
        assert case["failure_code"] == "data.maintenance_stale_payload"
        assert issue["subjects"] == {stale_listing.listing_id: stale_symbol}
        offered = {option["option_id"] for option in case["options"]}
        assert {"bounded_full_history_retry", "wait_for_provider_recovery"} <= offered
        assert {"recoverable_quarantine", "exclude_from_next_manifest"} <= offered
        assert set(issue["confirmable_option_ids"]) == {
            "wait_for_provider_recovery",
            "recoverable_quarantine",
            "exclude_from_next_manifest",
        }
        (continuation,) = issues["continuations"]
        assert continuation["task_id"] == rerun["task_id"]
        assert continuation["failure_reason"]["code"] == "data.truth_review_required"
        # The sealed input is still day one's Panel.
        readback = _json(live, "/api/data-update")
        assert readback["inputs"]["panel_through"] == NOW.date().isoformat()
        assert (
            panel_state.feature_panel_snapshot_for_active("us-current-index-research")[
                "manifest_uri"
            ]
            == day_one["manifest_uri"]
        )
        # The Human chooses to wait; the same Task continues and defers with
        # its retry time, still without Feature work or a new Panel.
        option = next(v for v in case["options"] if v["option_id"] == "wait_for_provider_recovery")
        decision = _json(
            live,
            "/api/workspace/data-issues/confirm",
            method="POST",
            payload={
                "data_issue_case_token": case["case_token"],
                "data_issue_evidence_hash": case["evidence_hash"],
                "data_issue_option_id": option["option_id"],
                "data_issue_option_hash": option["option_hash"],
            },
        )
        assert decision["status"] == "CONFIRMED_PENDING_REVALIDATION"
        resumed = _json(live, "/api/data-update/run", method="POST", payload=request)
        assert resumed["task_id"] == rerun["task_id"], resumed
        live.dispatcher.drain_for_tests(timeout=300)
        status = _json(live, "/api/status?task_id=" + rerun["task_id"])
        assert status["lifecycle"] == "DEFERRED", status
        assert status["latest_failure_code"] == "data.remediation_wait", status
        waiting = _json(live, "/api/data-update")
        assert waiting["retry_after_at"] is not None
        # the deferred update says why, that the published inputs stand, and which
        # request resumes it: the same plan again once its time has passed.
        assert waiting["next_requests"]["resume"] == {
            "operation": "DATA_UPDATE_RUN",
            "update_plan_hash": recheck["plan_hash"],
        }
        assert "inputs are unchanged" in waiting["detail"], waiting["detail"]
        retry_after = datetime.fromisoformat(waiting["retry_after_at"])
        assert retry_after > tomorrow
        assert waiting["inputs"]["panel_through"] == NOW.date().isoformat()
        assert len(built) == built_day_one
        assert market.membership_events("us-current-index-research") == ()
        waiting_issue = _json(live, "/api/workspace/data-issues")["issues"][0]
        assert waiting_issue["status"] == "WAITING_FOR_RETRY"
        # Not due yet: the Task is not resumed early.
        early = _json(live, "/api/data-update/run", method="POST", payload=request)
        assert early["status"] == "REFUSED_INVALID_COMMAND", early
        assert early["failure_code"] == "workspace_data_update.retry_not_due"
        assert "`retry_after_at`" in early["detail"], early

        # The Provider recovers; at the retry time the same Task resumes,
        # refreshes only the stale member and builds; the entrant is asked again the next day.
        stale["on"] = False
        clock_now = retry_after + timedelta(minutes=1)
        fetches_before = len(provider.calls)
        again = _json(live, "/api/data-update/run", method="POST", payload=request)
        assert again["task_id"] == rerun["task_id"]
        live.dispatcher.drain_for_tests(timeout=300)
        status = _json(live, "/api/status?task_id=" + rerun["task_id"])
        assert status["lifecycle"] == "SUCCEEDED", (
            status.get("worker_failure"),
            status.get("lifecycle"),
            status.get("latest_failure_code"),
            _json(live, "/api/workspace/data-issues")["issues"],
        )
        member_fetches = [
            symbols_fetched
            for symbols_fetched, _start, _end in provider.calls[fetches_before:]
            if set(symbols_fetched) & set(SYMBOLS)
        ]
        # Persisted progress is reused: only the stale member is refreshed
        # (its bars and its adjusted-close audit), no other member.
        assert member_fetches and all(item == (stale_symbol,) for item in member_fetches), (
            member_fetches
        )
        assert len(built) > built_day_one
        assert market.membership_events("us-current-index-research") == ()
        (outside,) = panel_state.active_listing_quarantines(
            prior.revision_sha256, include_profile_history=True
        )
        assert outside.listing_id == entrant.listing_id
        assert outside.recheck_after_at.date() > tomorrow.date()
        published = panel_state.feature_panel_snapshot_for_active("us-current-index-research")
        assert published["manifest_uri"] != day_one["manifest_uri"]
        assert _json(live, "/api/data-update")["inputs"]["panel_through"] == (
            tomorrow.date().isoformat()
        )
        assert _json(live, "/api/workspace/data-issues")["issues"] == []


@pytest.mark.parametrize(
    ("interrupted", "raw_admits", "audit"),
    [
        (False, False, False),
        (True, False, False),
        (True, True, False),
        pytest.param(False, True, True, id="a-members-price-was-restated"),
    ],
)
def test_due_raw_and_feature_rechecks_are_both_planned_and_executed(
    qualified, tmp_path, monkeypatch, raw_admits, interrupted, audit
):
    """The Host retains recheck progress through an interruption or a member's audit."""

    from alphalattice.control.data_platform.maintenance.coordinator import (
        WorkspaceMaintenanceCoordinator,
    )
    from alphalattice.foundation.market_data_ops.sources.manifest import (
        build_current_index_acquisition_manifest,
    )
    from alphalattice.foundation.market_data_ops.sources.providers import ProviderFetchError

    workspace = tmp_path / "two-rechecks"
    shutil.copytree(qualified, workspace)
    binding = bind_existing_data_workspace(workspace)
    admit_market_fixture(workspace, binding.workspace_id)
    symbols = (*SYMBOLS, "NEWH", "NEWS")
    candidate = _bootstrap(symbols)
    tomorrow = NOW + timedelta(days=4 if audit else 1)
    clock_now = NOW
    provider = recording_provider(symbols=symbols, now=tomorrow + timedelta(days=1))
    provider.sectors["NEWH"] = "Sector-0"
    provider.sectors["NEWS"] = "Sector-1"
    acquisition = build_current_index_acquisition_manifest(
        ROOT / "config/market-profiles/us-current-index-research.yaml", candidate
    )
    short = acquisition.listing_for_symbol("NEWH")
    sectorless = acquisition.listing_for_symbol("NEWS")
    assert short is not None and sectorless is not None
    fetch = provider.fetch_daily
    audited = SYMBOLS[1]
    restated = (tomorrow.date() - timedelta(days=46)).isoformat()

    def short_history(symbols, **kwargs):
        result = fetch(symbols, **kwargs)
        if "NEWH" in result and (clock_now == NOW or not raw_admits):
            result["NEWH"] = tuple(
                row for row in result["NEWH"] if row["session_date"] >= SHORT_HISTORY_FROM
            )
        if audit and clock_now == tomorrow:
            for row in result.get(audited, ()):
                if row["session_date"] == restated:  # a restated price; volume alone is a revision
                    row["open"] = row["high"] if row["open"] != row["high"] else row["low"]
        return result

    monkeypatch.setattr(provider, "fetch_daily", short_history)
    sector_fetch = provider.fetch_current_sector

    def missing_sector(*, provider_symbol):
        if provider_symbol == "NEWS" and clock_now == NOW:
            raise ProviderFetchError(
                "sector.missing_current_sector", "not observed yet", retryable=False
            )
        return sector_fetch(provider_symbol=provider_symbol)

    monkeypatch.setattr(provider, "fetch_current_sector", missing_sector)
    market = MarketDataRepository(workspace)

    def session():
        return LocalPortfolioWebSession(
            workspace=workspace,
            workspace_manifest=binding,
            resolver=_Resolver(_resolved()),
            data_provider=provider,
            data_source_loader=lambda **_: candidate,
            clock=lambda: clock_now,
        )

    with session() as live:
        live.operations.data_update._readiness(market).refresh_sources_if_due(observed_at=NOW)
        plan = _json(live, "/api/data-update/plan", method="POST", payload={})
        assert plan["status"] == "CONFIRMATION_REQUIRED"
        assert plan["change"]["additions"] == ["NEWH", "NEWS"]
        _json(
            live,
            "/api/data-update/confirm",
            method="POST",
            payload={"update_plan_hash": plan["plan_hash"]},
        )
        started = _json(
            live,
            "/api/data-update/run",
            method="POST",
            payload={"update_plan_hash": plan["plan_hash"]},
        )
        live.dispatcher.drain_for_tests(timeout=300)
        status = _json(live, "/api/status?task_id=" + started["task_id"])
        assert status["lifecycle"] == "SUCCEEDED", status.get("latest_failure_code", status)
        current = market.current_quality_filtered_research_manifest(
            market_profile_id="us-current-index-research"
        )
        assert current.listing_for_symbol("NEWH") is None
        assert current.listing_for_symbol("NEWS") is None
        assert market.membership_events("us-current-index-research") == ()

        # The next day both rechecks are due, and the plan says so.
        clock_now = tomorrow
        recheck = _json(live, "/api/data-update/plan", method="POST", payload={})
        assert recheck["status"] == "PLANNED", recheck
        assert recheck["candidate_data_recheck"]["listing_ids"] == [short.listing_id]
        assert recheck["candidate_recheck"] is not None, recheck
        assert recheck["candidate_recheck"]["listing_ids"] == [sectorless.listing_id]
        planned_parent = recheck["candidate_recheck"]["parent_manifest_revision"]
        parent = market.source_admission_manifest(market_profile_id="us-current-index-research")
        assert planned_parent == parent.revision_sha256 != current.revision_sha256
        assert parent.listing_for_symbol("NEWS") is not None
        prices_before = len(provider.calls)
        bound: list[str] = []
        if interrupted:
            # The process dies once the rechecks are resolved and the working
            # manifest is bound, before the first cycle's own work.
            run_cycle = WorkspaceMaintenanceCoordinator._run_cycle

            def crash_once(self, cycle, request, now, **kwargs):
                if not bound:
                    bound.append(self.manifest.revision_sha256)
                    raise RuntimeError("simulated process death after the rechecks")
                return run_cycle(self, cycle, request, now, **kwargs)

            monkeypatch.setattr(WorkspaceMaintenanceCoordinator, "_run_cycle", crash_once)
        rerun = _json(
            live,
            "/api/data-update/run",
            method="POST",
            payload={"update_plan_hash": recheck["plan_hash"]},
        )
        live.dispatcher.drain_for_tests(timeout=300)
        result = _json(live, "/api/status?task_id=" + rerun["task_id"])
        if audit:  # the member's whole history was read in the same run, and nobody asked
            (whole,) = {  # its bars and its adjusted closes, one window
                item[1:]
                for item in provider.calls[prices_before:]
                if item[0] == (audited,) and (item[2] - item[1]).days > FULL_HISTORY
            }
            assert whole[1] == tomorrow.date()
        if interrupted:
            assert result["lifecycle"] == "RECOVERY_REQUIRED", result
            assert result["latest_failure_code"] == "TASK_EXECUTION_INTERRUPTED"
            # The parent was bound as the working manifest before the death:
            # the planned one when the raw retry admitted nothing, the merged
            # one when it admitted the short candidate.
            assert bound and bound[0] != current.revision_sha256
            assert (bound[0] == planned_parent) is not raw_admits
    if interrupted:
        # A restart resumes the same Task; the rechecks are re-resolved from
        # the stored request, not from any memory the dead process held.
        with session() as revived:
            assert [str(item) for item in revived.resumed_task_ids] == [rerun["task_id"]]
            revived.dispatcher.drain_for_tests(timeout=300)
            result = _json(revived, "/api/status?task_id=" + rerun["task_id"])
    assert result["lifecycle"] == "SUCCEEDED", result.get("latest_failure_code", result)
    current = market.current_quality_filtered_research_manifest(
        market_profile_id="us-current-index-research"
    )
    events = market.membership_events("us-current-index-research")
    entered = sorted(event.listing_id for event in events)
    assert all(event.kind == "ENTRY" for event in events)
    assert all(event.effective_session > tomorrow.date() for event in events)
    # The quarantined name was re-diagnosed and admitted whatever the raw
    # retry did; the short candidate joins only when its history arrived.
    assert current.listing_for_symbol("NEWS") is not None
    assert (current.listing_for_symbol("NEWH") is not None) == raw_admits
    assert entered == sorted([sectorless.listing_id, *([short.listing_id] if raw_admits else [])])
    raw_scope = market.latest_current_universe_onboarding_disclosure(
        market_profile_id="us-current-index-research"
    )
    assert raw_scope["candidate_listing_count"] == 1
    assert raw_scope["state_counts"] == (
        {"FEATURE_READY": 1} if raw_admits else {"QUALITY_INELIGIBLE": 1}
    )
    # Nothing before the ten-year window was fetched for anyone.
    if not audit:  # An explicitly confirmed full audit is the exception.
        assert all(start > HISTORY_START for _, start, _ in provider.calls[prices_before:])


def test_a_sectorless_candidates_recheck_fetches_it_alone_and_builds_once(
    qualified, tmp_path, monkeypatch
):
    """A sectorless candidate's recheck fetches that candidate alone and builds once."""

    from alphalattice.foundation.feature_engine.runtime.service import FeatureFoundationService
    from alphalattice.foundation.feature_engine.storage.repositories import (
        FeatureStateRepository,
    )
    from alphalattice.foundation.market_data_ops.sources.manifest import (
        build_current_index_acquisition_manifest,
    )
    from alphalattice.foundation.market_data_ops.sources.providers import ProviderFetchError

    workspace = tmp_path / "sectorless-recheck"
    shutil.copytree(qualified, workspace)
    binding = bind_existing_data_workspace(workspace)
    admit_market_fixture(workspace, binding.workspace_id)
    symbols = (*SYMBOLS, "NEWS")
    candidate = _bootstrap(symbols)
    tomorrow = NOW + timedelta(days=1)
    clock_now = NOW
    provider = recording_provider(symbols=symbols, now=tomorrow + timedelta(days=1))
    acquisition = build_current_index_acquisition_manifest(
        ROOT / "config/market-profiles/us-current-index-research.yaml", candidate
    )
    sectorless = acquisition.listing_for_symbol("NEWS")
    assert sectorless is not None
    sector_fetch = provider.fetch_current_sector
    sector_calls: list[str] = []

    def missing_sector(*, provider_symbol):
        sector_calls.append(provider_symbol)
        if provider_symbol == "NEWS":
            raise ProviderFetchError(
                "sector.missing_current_sector", "not observed yet", retryable=False
            )
        return sector_fetch(provider_symbol=provider_symbol)

    monkeypatch.setattr(provider, "fetch_current_sector", missing_sector)
    builds: list[str] = []
    build = FeatureFoundationService.build

    def counted_build(self, request, **kwargs):
        builds.append(self.manifest.revision_sha256)
        return build(self, request, **kwargs)

    monkeypatch.setattr(FeatureFoundationService, "build", counted_build)
    market = MarketDataRepository(workspace)
    feature = FeatureStateRepository(market.database, market_data=market)

    def session():
        return LocalPortfolioWebSession(
            workspace=workspace,
            workspace_manifest=binding,
            resolver=_Resolver(_resolved()),
            data_provider=provider,
            data_source_loader=lambda **_: candidate,
            clock=lambda: clock_now,
        )

    with session() as live:
        live.operations.data_update._readiness(market).refresh_sources_if_due(observed_at=NOW)
        plan = _json(live, "/api/data-update/plan", method="POST", payload={})
        assert plan["change"]["additions"] == ["NEWS"]
        _json(
            live,
            "/api/data-update/confirm",
            method="POST",
            payload={"update_plan_hash": plan["plan_hash"]},
        )
        started = _json(
            live,
            "/api/data-update/run",
            method="POST",
            payload={"update_plan_hash": plan["plan_hash"]},
        )
        live.dispatcher.drain_for_tests(timeout=300)
        status = _json(live, "/api/status?task_id=" + started["task_id"])
        assert status["lifecycle"] == "SUCCEEDED", status.get("latest_failure_code", status)
        members = market.current_quality_filtered_research_manifest(
            market_profile_id="us-current-index-research"
        )
        assert members.listing_for_symbol("NEWS") is None
        reference = feature.bindable_sector_evidence(members)
        assert reference is not None

        # The next day the recheck is due, and NEWS still has no Sector.
        clock_now = tomorrow
        recheck = _json(live, "/api/data-update/plan", method="POST", payload={})
        assert recheck["status"] == "PLANNED", recheck
        assert recheck["candidate_recheck"]["listing_ids"] == [sectorless.listing_id]
        sector_calls.clear()
        builds.clear()
        rerun = _json(
            live,
            "/api/data-update/run",
            method="POST",
            payload={"update_plan_hash": recheck["plan_hash"]},
        )
        live.dispatcher.drain_for_tests(timeout=300)
        result = _json(live, "/api/status?task_id=" + rerun["task_id"])
        assert result["lifecycle"] == "SUCCEEDED", result.get("latest_failure_code", result)
        assert sector_calls == ["NEWS"]
        assert builds == [members.revision_sha256]
        current = market.current_quality_filtered_research_manifest(
            market_profile_id="us-current-index-research"
        )
        assert current.revision_sha256 == members.revision_sha256
        assert feature.bindable_sector_evidence(current) == reference
        assert market.membership_events("us-current-index-research") == ()
        # The quarantine stands, so the day after the recheck is due again.
        clock_now = tomorrow + timedelta(days=1)
        again = _json(live, "/api/data-update/plan", method="POST", payload={})
        assert again["candidate_recheck"]["listing_ids"] == [sectorless.listing_id]


@pytest.mark.private_data  # it updates its copy's market data
@pytest.mark.parametrize("exclusion", ["volume", "range", "sector"])
def test_an_excluded_new_candidate_keeps_every_current_member_and_its_audit(
    current_member_seed, tmp_path, exclusion
):
    """behaviour: a never-admitted candidate is excluded without retiring any current member."""
    from alphalattice.control.data_platform.readiness import WorkspaceReadinessGate
    from alphalattice.foundation.feature_engine.storage.repositories import (
        FeatureStateRepository,
        PanelStateRepository,
    )
    from alphalattice.foundation.market_data_ops.sources.providers import ProviderFetchError
    from tests.workspace_maintenance.local_data_provider import RecordingProvider

    restore_seed(current_member_seed)  # its market rows live in the machine it was built on
    workspace = admitted(copy_workspace(current_member_seed, tmp_path / "excluded-candidate"))
    workspace_on_log(workspace, workspace.name, named_workspace_id(workspace))
    binding = bind_existing_data_workspace(workspace)
    admit_market_fixture(workspace, binding.workspace_id)
    market = MarketDataRepository(workspace)
    previous = market.current_quality_filtered_research_manifest(
        market_profile_id="us-current-index-research"
    )
    retained_ids = tuple(listing.listing_id for listing in previous.listings)
    history = market.raw_bar_tables(dict.fromkeys(retained_ids), through=NOW.date())
    anchors = market.latest_action_audit_receipts(retained_ids, provider="yfinance")
    rolling = market.latest_action_audit_receipts(
        retained_ids, provider="yfinance", requested_as_of=NOW.date()
    )
    assert len(history) == len(anchors) == len(rolling) == len(SYMBOLS)
    assert all(len(bars) > FULL_HISTORY for bars in history.values())
    observed_at = NOW + timedelta(minutes=6)
    symbols = (*SYMBOLS, "NEW")
    template = recording_provider(symbols=symbols, now=observed_at)
    flat_session = template.sessions[-21]

    class CandidateProvider(RecordingProvider):
        def fetch_daily(self, symbols, **kwargs):
            rows = super().fetch_daily(symbols, **kwargs)
            if "NEW" in rows and exclusion in {"volume", "range"}:
                rows["NEW"] = tuple(
                    {**row, "volume": 0}
                    if exclusion == "volume"
                    else {**row, "open": row["close"], "high": row["close"], "low": row["close"]}
                    if date.fromisoformat(row["session_date"]) == flat_session
                    else row
                    for row in rows["NEW"]
                )
            return rows

        def fetch_current_sector(self, *, provider_symbol):
            if provider_symbol == "NEW" and exclusion == "sector":
                raise ProviderFetchError(
                    "sector.missing_current_sector", "not observed yet", retryable=False
                )
            return super().fetch_current_sector(provider_symbol=provider_symbol)

    provider = CandidateProvider(symbols, template.sessions)
    provider.sectors["NEW"] = "Sector-0"
    candidate = _bootstrap(symbols)
    WorkspaceReadinessGate(
        market_data=market,
        feature_state=FeatureStateRepository(market.database, market_data=market),
        panel_state=PanelStateRepository(market.database, market_data=market),
        profile_path=ROOT / "config/market-profiles/us-current-index-research.yaml",
        provider=provider,
        source_loader=lambda **_: candidate,
    ).refresh_sources_if_due(observed_at=observed_at)
    with LocalPortfolioWebSession(
        workspace=workspace,
        workspace_manifest=binding,
        resolver=_Resolver(_resolved()),
        data_provider=provider,
        data_source_loader=lambda **_: candidate,
        clock=lambda: observed_at,
    ) as live:
        plan = _json(live, "/api/data-update/plan", method="POST", payload={})
        assert plan["status"] == "CONFIRMATION_REQUIRED" and plan["change"]["additions"] == ["NEW"]
        request = {"update_plan_hash": plan["plan_hash"]}
        confirmed = _json(live, "/api/data-update/confirm", method="POST", payload=request)
        started = _json(live, "/api/data-update/run", method="POST", payload=request)
        assert started["task_id"] == confirmed["task_id"]
        live.dispatcher.drain_for_tests(timeout=300)
        status = _json(live, "/api/status?task_id=" + started["task_id"])
        assert status["lifecycle"] == "SUCCEEDED", status
    current = market.current_quality_filtered_research_manifest(
        market_profile_id="us-current-index-research"
    )
    assert {listing.symbol for listing in current.listings} == set(SYMBOLS)
    assert current.listing_for_symbol("NEW") is None
    assert market.membership_events("us-current-index-research") == ()
    for listing_id, bars in history.items():
        assert market.raw_bar_tables({listing_id: None}, through=NOW.date())[listing_id].equals(
            bars
        )
        for receipt in (anchors[listing_id], rolling[listing_id]):
            assert (
                market.verified_action_audit_receipt(
                    current,
                    receipt_hash=receipt.receipt_hash,
                    listing_id=listing_id,
                    provider=provider.name,
                    requested_as_of=receipt.requested_as_of,
                    now=observed_at,
                    allow_historical=True,
                )
                == receipt
            )


@pytest.mark.private_data  # it updates its copy's market data
def test_a_removed_historical_member_still_receives_its_owed_pre_exit_tail(
    qualified_seed, tmp_path
):
    """Candidate projection never discards a real member's last owed session, and while a book
    holds the one that left, its price is proved as of when it came: after the plan, on a clock
    that moves."""
    from alphalattice.control.data_platform.readiness import WorkspaceReadinessGate
    from alphalattice.control.workspace_runtime.artifacts import ArtifactResolver
    from alphalattice.control.workspace_runtime.mutation_gate import WorkspaceMutationGate
    from alphalattice.foundation.data_layer.panel_storage import open_panel_manifest_part
    from alphalattice.foundation.feature_engine.producers.reference_data import SectorRefreshStager
    from alphalattice.foundation.feature_engine.publication.sector_map_activation import (
        SectorRevisionMapActivationCoordinator,
    )
    from alphalattice.foundation.feature_engine.storage.repositories import (
        FeatureStateRepository,
        PanelStateRepository,
    )

    workspace = copy_workspace(qualified_seed, tmp_path / "owed-exit-tail")
    binding = bind_existing_data_workspace(workspace)
    admit_market_fixture(workspace, binding.workspace_id)
    market = MarketDataRepository(workspace)
    previous = market.current_quality_filtered_research_manifest(
        market_profile_id="us-current-index-research"
    )
    removed = previous.listing_for_symbol(SYMBOLS[0])
    assert removed is not None
    assert market.raw_bar_sessions(removed.listing_id)[-1] < NOW.date()
    candidate = _bootstrap(SYMBOLS[1:])
    provider = recording_provider(symbols=SYMBOLS, sector_size=len(SYMBOLS))
    panels = PanelStateRepository(market.database, market_data=market)
    features = FeatureStateRepository(market.database, market_data=market)
    mutation_gate = WorkspaceMutationGate()
    # Observe this fixture's single sector through its normal source and
    # activation owners, so removing a name leaves the five-member floor intact.
    from alphalattice.capabilities.domain_contracts.identity import canonical_hash

    with workspace_recorded(binding.workspace_id, workspace):  # as its Host holds it
        sector_tables.bring(market.path, binding.workspace_id)
        stager = SectorRefreshStager(
            manifest=previous,
            provider=provider,
            artifact_root=workspace / "staging" / "sector-reference",
            staging_id=canonical_hash("owed-exit-tail-sector"),
            activation_coordinator=SectorRevisionMapActivationCoordinator(
                store=features,
                mutation_gate=mutation_gate,
            ),
        )
        assert stager.acquire(observed_at=NOW).status == "completed"
        assert (
            stager.commit(store=features, mutation_gate=mutation_gate, observed_at=NOW).status
            == "completed"
        )
        sector = features.current_sector_state(previous)
        assert sector is not None and sector.sector_distribution == {"Sector-0": len(SYMBOLS)}
        WorkspaceReadinessGate(
            market_data=market,
            feature_state=features,
            panel_state=panels,
            profile_path=ROOT / "config/market-profiles/us-current-index-research.yaml",
            provider=provider,
            source_loader=lambda **_: candidate,
        ).refresh_sources_if_due(observed_at=NOW)
    seconds = count(1)
    with LocalPortfolioWebSession(
        workspace=workspace,
        workspace_manifest=binding,
        resolver=_Resolver(_resolved()),
        data_provider=provider,
        data_source_loader=lambda **_: candidate,
        clock=lambda: NOW + timedelta(seconds=next(seconds)),
    ) as live:
        held = {"a" * 64: ("b" * 64, (removed.listing_id,))}
        live.operations.data_update.portfolio_obligations = lambda: held
        plan = _json(live, "/api/data-update/plan", method="POST", payload={})
        assert plan["status"] == "CONFIRMATION_REQUIRED"
        assert plan["change"]["removals"] == [removed.symbol]
        request = {"update_plan_hash": plan["plan_hash"]}
        confirmed = _json(live, "/api/data-update/confirm", method="POST", payload=request)
        started = _json(live, "/api/data-update/run", method="POST", payload=request)
        assert started["task_id"] == confirmed["task_id"]
        live.dispatcher.drain_for_tests(timeout=300)
        status = _json(live, "/api/status?task_id=" + started["task_id"])
        assert status["lifecycle"] == "SUCCEEDED", status
        receipt = live.operations.data_update.readback(UUID(started["task_id"]))["receipt"]
        assert len(receipt["valuation_receipt_hashes"]) == 1
    events = market.membership_events("us-current-index-research")
    assert [(event.listing_id, event.kind) for event in events] == [(removed.listing_id, "EXIT")]
    assert events[0].effective_session > NOW.date()
    assert market.raw_bar_sessions(removed.listing_id)[-1] == NOW.date()
    current = market.current_quality_filtered_research_manifest(
        market_profile_id="us-current-index-research"
    )
    assert current.listing_for_symbol(removed.symbol) is None
    assert removed.listing_id in market.research_listing_sources(current)
    snapshot = panels.feature_panel_snapshot_for_active("us-current-index-research")
    assert snapshot is not None
    resolver = ArtifactResolver(workspace / "artifacts")
    payload = resolver.load_feature_panel_manifest(str(snapshot["manifest_uri"]))
    rows = []
    for chunk in payload["chunks"]:
        part = open_panel_manifest_part(resolver, chunk)
        rows.extend(part.rows(["listing_id", "session_date"]).to_pylist())
    assert any(
        row["listing_id"] == removed.listing_id and row["session_date"] == NOW.date()
        for row in rows
    )


@pytest.mark.private_data  # its readiness gate opens the copy's market data for writing
def test_an_unknown_accumulated_listing_is_still_refused(current_member_seed, tmp_path):
    """behaviour: a saved request proves no authority for an unknown source name."""
    from alphalattice.capabilities.domain_contracts.identity import canonical_hash
    from alphalattice.control.data_platform.maintenance.contracts import (
        ListingMarketDataChange,
        MaintenancePhase,
        MaintenanceStatus,
        MaintenanceTrigger,
        MarketDataChangeSet,
        WorkspaceMaintenanceRequest,
    )
    from alphalattice.control.data_platform.readiness import WorkspaceReadinessGate
    from alphalattice.control.product_host.composition.workspace import WorkspaceRuntime

    restore_seed(current_member_seed)  # its market rows live in the machine it was built on
    workspace = admitted(copy_workspace(current_member_seed, tmp_path / "unknown-source"))
    workspace_on_log(workspace, workspace.name, named_workspace_id(workspace))
    binding = bind_existing_data_workspace(workspace).data_update
    assert binding is not None
    market = MarketDataRepository(workspace)
    manifest = market.current_quality_filtered_research_manifest(
        market_profile_id="us-current-index-research"
    )
    observed_at = NOW + timedelta(minutes=6)
    provider = _provider()
    runtime = WorkspaceRuntime.create(
        workspace=workspace,
        manifest=manifest,
        provider=provider,
        artifact_root=workspace / "artifacts",
        max_live_symbols=1000,
    )
    try:
        gate = WorkspaceReadinessGate(
            market_data=runtime.market_data,
            feature_state=runtime.feature_state,
            panel_state=runtime.panel_state,
            profile_path=ROOT / "config/market-profiles/us-current-index-research.yaml",
            provider=provider,
            source_loader=lambda **_: _bootstrap(SYMBOLS),
        )
        request = WorkspaceMaintenanceRequest.create(
            market_profile_id=binding.market_profile_id,
            target_market_session=NOW.date(),
            knowledge_cutoff_at=None,
            requested_at=observed_at,
            trigger=MaintenanceTrigger.USER_REQUEST,
            membership_revision=manifest.revision_sha256,
            data_policy_hash=binding.data_policy_hash,
            feature_policy_hash=canonical_hash(
                {"catalog": binding.feature_catalog_hash, "invalidation": "domain-topology"}
            ),
        )
        receipt_hash = fixture_digest("market change receipt")
        change = MarketDataChangeSet(
            listing_changes=(
                ListingMarketDataChange(
                    "unknown-listing",
                    raw_correction_start=NOW.date(),
                    raw_correction_sessions=(NOW.date(),),
                    source_receipt_hashes=(receipt_hash,),
                ),
            ),
            receipt_hashes=(receipt_hash,),
        )
        cycle = runtime.maintenance_registry.admit(request, observed_at=observed_at)
        runtime.maintenance_registry.update(
            cycle.cycle_id,
            phase=MaintenancePhase.FEATURE,
            status=MaintenanceStatus.RUNNING,
            change_set=change,
            observed_at=observed_at,
        )
        with pytest.raises(
            ValueError, match="feature invalidation listing is outside the calculation axis"
        ):
            runtime.maintenance_coordinator(readiness_gate=gate).run(
                request, observed_at=observed_at
            )
        kept = runtime.maintenance_registry.cycle(cycle.cycle_id).market_data_change_set
        assert kept is not None and "unknown-listing" in {
            item.listing_id for item in kept.listing_changes
        }
        assert receipt_hash in kept.receipt_hashes
    finally:
        runtime.close()


def test_the_data_stage_opens_the_market_store_once(qualified, tmp_path):
    """One injected root serves all five consumers while both write stages open no instance of
    the store: the Host's storage session opened it once before them."""
    from alphalattice.foundation.market_data_ops.sources import providers

    workspace = copy_workspace(qualified, tmp_path / "daily")
    binding = bind_existing_data_workspace(workspace)
    admit_market_fixture(workspace, binding.workspace_id)
    provider = _provider()

    cache = workspace / "yfinance-cache"
    with (
        patch.object(type(provider), "__bool__", return_value=False, create=True),
        patch.object(providers, "YFinanceMarketDataProvider", return_value=provider) as build,
        data_update_support.data_update_session(workspace, binding, provider=None) as live,
    ):
        assert (owner := live.operations.data_update).provider is provider
        post = partial(_json, live, method="POST")
        plan = post("/api/data-update/plan", payload={})
        assert plan["status"] == "PLANNED" and plan["change"] is None, plan
        run = post("/api/data-update/run", payload={"update_plan_hash": plan["plan_hash"]})
        live.dispatcher.drain_for_tests(timeout=300)
        status = _json(live, "/api/status?task_id=" + run["task_id"])
        assert status["lifecycle"] == "SUCCEEDED", status
        assert _json(live, "/api/data-update")["inputs"]["panel_through"] == NOW.date().isoformat()
        assert owner.reusable(owner.prepare(plan["plan_hash"])) is not None
        assert providers.market_provider(workspace, "", provider) is provider
        assert build.called and all(c.args == (cache,) for c in build.call_args_list)
    expected = {"maintain_data_feature": 0, "publish_update_receipt": 0}
    assert {
        stage["stage_id"]: sum(
            row["count"]
            for phase in stage["phases"]
            if phase["phase"] == "execute"
            for row in phase["spans"]
            if (row["category"], row["detail"]) == ("read", "duckdb_instance_open")
        )
        for stage in status["timing"]["stages"]
        if stage["stage_id"] in expected
    } == expected
