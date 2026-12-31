"""A stock-list change that stops part-way resumes through its own cycle."""

from __future__ import annotations

import json
import os
from collections.abc import Sequence
from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest

from alphalattice.capabilities.domain_contracts.project_layout import resolve_playpen_root
from alphalattice.control.data_platform.maintenance.contracts import WorkspaceMaintenanceRequest
from alphalattice.control.data_platform.maintenance.orphaned_bind import (
    restore_orphaned_membership,
    stopped_holder,
)
from alphalattice.control.data_platform.maintenance.registry import (
    DuckDbWorkspaceMaintenanceRegistry,
)
from alphalattice.control.data_platform.readiness import build_workspace_readiness
from alphalattice.control.product_host.composition.local_web_session import LocalPortfolioWebSession
from alphalattice.control.product_host.composition.research_workspace import (
    ResearchWorkspaceManifest,
)
from alphalattice.control.product_host.maintenance.data_update import bind_existing_data_workspace
from alphalattice.control.workspace_runtime.storage.readiness import WorkspaceReadinessRepository
from alphalattice.foundation.data_layer.history_runtime import held
from alphalattice.foundation.feature_engine.contracts import (
    FeatureBuildOutcome,
    FeatureBuildRequest,
    FeatureBuildStatus,
)
from alphalattice.foundation.feature_engine.inputs.contracts import (
    ListingQuarantine,
    QualificationDomain,
)
from alphalattice.foundation.feature_engine.runtime.service import FeatureFoundationService
from alphalattice.foundation.feature_engine.storage.repositories import PanelStateRepository
from alphalattice.foundation.market_data_ops.sources.membership import (
    MembershipEvent,
    journal_members,
    membership_effective_session,
    membership_events_for_transition,
)
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
from alphalattice.interface.local_application.portfolio_research import (
    PortfolioResearchRequestDocument as Request,
)
from devtools.evaluation.golden_workspaces import refuse_writers
from tests._support.identity_fixtures import fixture_digest
from tests.portfolio_strategy_lab.host_requests import _json
from tests.portfolio_strategy_lab.local_web_support import (
    InstalledAgent,
    _resolved,
    _Resolver,
    admit_market_fixture,
)
from tests.researcher_methodology_surface.real_workspace import SYMBOLS
from tests.researcher_methodology_surface.session_workspace import (
    LINKED_SEEDS,
    copy_workspace,
    on_seed_machine,
    restore_seed,
    session_workspace,
)
from tests.workspace_maintenance.data_update_support import one_sector_seed
from tests.workspace_maintenance.local_data_provider import (
    NOW,
    recording_provider,
    unchanged_membership_source,
)
from tests.workspace_maintenance.registries import registry_of

# Each case writes its own database, while the immutable Parquet seed is shared.
pytestmark = pytest.mark.private_data

ROOT = resolve_playpen_root(Path(__file__))
PROFILE = "us-current-index-research"
MEMBERS = SYMBOLS[:7]
"""One Sector of seven: after a leaver and a sectorless joiner it keeps the five-member floor."""
CHANGED_AT = NOW + timedelta(days=1)
_REQUEST = ("market_profile_id", "target_market_session", "knowledge_cutoff_at", "trigger")
_REQUEST += ("data_policy_hash", "feature_policy_hash")
_READINESS = ("market_profile_id", "status", "active_membership_fingerprint", "failure_code")
_READINESS += ("active_candidate_manifest_document", "pending_membership_fingerprint")
_READINESS += ("pending_candidate_manifest_document", "last_checked_at", "last_changed_at")


def _host(workspace: Path, binding, provider, source) -> LocalPortfolioWebSession:  # type: ignore[no-untyped-def]
    return LocalPortfolioWebSession(
        workspace=workspace,
        workspace_manifest=binding,
        resolver=_Resolver(_resolved()),
        data_provider=provider,
        data_source_loader=source,
        clock=lambda: CHANGED_AT,
    )


def _agent(live: LocalPortfolioWebSession, document: dict) -> dict:  # type: ignore[type-arg]
    return json.loads(InstalledAgent(live.operations).invoke(Request(**document)))


def _killed(*_args: object, **_named: object) -> None:
    raise KeyboardInterrupt


def _registry(live: LocalPortfolioWebSession) -> DuckDbWorkspaceMaintenanceRegistry:
    return registry_of(live.workspace / "market-data.duckdb")


def _change_source(market: MarketDataRepository, prior, restated: date):  # type: ignore[no-untyped-def]
    """The change's provider and stock-list source: a restated bar on the audited member, and once
    the membership moved, a leaver whose last bar breaks its range and a member a session short."""
    leaver, audited = prior.listing_for_symbol(MEMBERS[0]), prior.listing_for_symbol(MEMBERS[1])
    short = prior.listing_for_symbol(MEMBERS[2])
    provider = recording_provider(symbols=(*MEMBERS, "NEW"), sector_size=7, now=CHANGED_AT)
    del provider.sectors["NEW"]
    fetch = provider.fetch_daily

    def source_rows(asked, **kwargs):  # type: ignore[no-untyped-def]
        rows = fetch(asked, **kwargs)
        for row in rows.get(audited.symbol, ()):
            if date.fromisoformat(str(row["session_date"])) == restated:
                row["volume"] += 1
        moved = market.readiness.load(PROFILE).active_manifest_revision != prior.revision_sha256
        if moved and rows.get(leaver.symbol):
            last = rows[leaver.symbol][-1]
            last["open"] = last["low"] - 0.0288
        if moved and rows.get(short.symbol):
            rows[short.symbol] = rows[short.symbol][:-1]  # the source stops a session short
        return rows

    provider.fetch_daily = source_rows  # type: ignore[method-assign]
    return provider, unchanged_membership_source(tuple(sorted((MEMBERS[1], *MEMBERS[3:], "NEW"))))


def _stop_change(tmp_path_factory, workspace: Path) -> dict[str, object]:  # type: ignore[no-untyped-def]
    """Run the change through a real Host until it stops on the coverage floor; its ids and
    every step's answer, for the workers that copy this workspace."""
    copy_workspace(one_sector_seed(tmp_path_factory, "transition", MEMBERS), workspace)
    binding = bind_existing_data_workspace(workspace)
    market = MarketDataRepository(workspace)
    prior = market.current_quality_filtered_research_manifest(market_profile_id=PROFILE)
    sessions = market.raw_bar_sessions(prior.listing_for_symbol(MEMBERS[1]).listing_id)
    # A restated bar inside the rolling audit's reach has the update read the whole history.
    restated = next(
        session
        for session in sessions
        if sessions[-1] - timedelta(days=45) <= session < CHANGED_AT.date() - timedelta(days=45)
    )
    provider, source = _change_source(market, prior, restated)
    build_workspace_readiness(
        market,
        profile_path=ROOT / "config/market-profiles/us-current-index-research.yaml",
        provider=provider,
        source_loader=source,
    ).refresh_sources_if_due(observed_at=CHANGED_AT)
    admit_market_fixture(workspace, binding.workspace_id)
    seen: dict[str, object] = {}
    with _host(workspace, binding, provider, source) as live:
        plan = _json(live, "/api/data-update/plan", method="POST", payload={})
        confirm = {"update_plan_hash": plan["plan_hash"]}
        task_id = _json(live, "/api/data-update/confirm", method="POST", payload=confirm)["task_id"]
        _json(live, "/api/data-update/run", method="POST", payload=confirm)
        live.dispatcher.drain_for_tests(timeout=300)
        seen["stop"] = _json(live, f"/api/status?task_id={task_id}")
        seen["readback"] = _agent(live, {"operation": "DATA_UPDATE_READBACK", "task_id": task_id})
        cycle = _registry(live).latest_cycle(PROFILE).cycle_id  # type: ignore[union-attr]
        seen["working"] = _registry(live).working_manifest(cycle)
    return dict(
        binding=binding.model_dump(
            mode="json"
        ),  # bound before the change; the moved Panel refuses a new bind
        task_id=task_id,
        cycle_id=cycle,
        transition_id=plan["change"]["transition_id"],
        prior=prior.revision_sha256,
        restated=restated.isoformat(),
        active=market.readiness.load(PROFILE).active_manifest_revision,
        seen=seen,
    )


@pytest.fixture(scope="module")
def stopped_change_seed(tmp_path_factory, golden_cache) -> SimpleNamespace:  # type: ignore[no-untyped-def]
    """A stock-list change with two short-tailed leavers, a sectorless joiner and a restated bar,
    stopped on the Panel's coverage floor after its cycle made its own Sector-reduced membership
    active, with every step's answer kept. The Host run (about 40 s) happens once per session
    across workers; each worker gets its own copy, the same binding, provider and source."""

    from devtools.evaluation.golden_workspaces import golden_inputs
    from tests.researcher_methodology_surface.real_workspace import (
        _environment_digest,
        builder_inputs,
    )

    snapshot = golden_inputs(  # this module's own closure, never the whole tests tree
        ROOT,
        builder_inputs(
            ROOT,
            ("tests/integration/product_host/test_membership_change_recovery.py",),
            ("src", "config", "pyproject.toml", "uv.lock"),
        ),
    )
    if snapshot is None:
        raise RuntimeError("session workspace golden controller is unavailable")
    environment = _environment_digest()

    def build(workspace):  # type: ignore[no-untyped-def]
        metadata = _stop_change(tmp_path_factory, workspace)
        if _environment_digest() != environment:
            raise RuntimeError("session workspace environment changed during build")
        return metadata

    seed, built = session_workspace(
        tmp_path_factory,
        "membership_stopped_change",
        build,
        inputs={"environment": environment, "members": MEMBERS},
        persistent=snapshot,
    )
    for path in seed.rglob("*.parquet"):
        refuse_writers(str(path))
    LINKED_SEEDS.add(seed)
    workspace = seed
    market = MarketDataRepository(workspace)
    with on_seed_machine(seed):  # its market rows live in the machine it was built on
        prior = market.load_universe_manifest_revision(str(built["prior"]))
        journal = market.manifest_transition(str(built["transition_id"]))
    provider, source = _change_source(market, prior, date.fromisoformat(str(built["restated"])))
    return SimpleNamespace(
        workspace=workspace,
        binding=ResearchWorkspaceManifest.model_validate(built["binding"]),
        provider=provider,
        source=source,
        task_id=built["task_id"],
        cycle_id=built["cycle_id"],
        journal=journal,
        prior=prior,
        active=built["active"],
        seen=built["seen"],
    )


@pytest.fixture
def stopped_change(stopped_change_seed: SimpleNamespace) -> SimpleNamespace:
    """Restore the admitted market catalog to the test's private machine before reopening."""
    restore_seed(stopped_change_seed.workspace)
    return stopped_change_seed


def test_a_stopped_membership_change_resumes_through_the_membership_its_cycle_made(
    stopped_change, tmp_path, monkeypatch
):
    """regression (a stopped stock-list change): a change stopped after its cycle made a derived
    membership active resumes through its own cycle's record across a Host restart, as the same
    Task."""
    seen = stopped_change.seen
    task_id, journal = stopped_change.task_id, stopped_change.journal
    stop = seen["stop"]
    assert stop["latest_failure_code"] == "feature.panel_coverage_not_ready", stop
    # The floor is missed by the leavers' disclosed tails: AAA's rejected last row and CCC's
    # source that stopped short, which admitted nothing and no longer stops the update.
    tails = seen["readback"]["removed_member_tails"]
    assert sorted((t["symbol"], t["sanitizer_code"]) for t in tails) == [
        (MEMBERS[0], "INVALID_OHLC"),
        (MEMBERS[2], "STALE_PAYLOAD"),
    ], tails
    assert all(t["missing_sessions"] for t in tails), tails
    # The half-switched state: the cycle's own Sector-reduced membership is active, the
    # journal still names its root, and the cycle's record names the active one.
    assert stopped_change.active != journal.next_manifest_revision
    assert seen["working"] == stopped_change.active

    # The first stop was a real build's; the resumed one answers the same, computing nothing twice.
    asked: list[str] = []

    def stops_again(
        _self: FeatureFoundationService, request: FeatureBuildRequest, **_named: object
    ) -> FeatureBuildOutcome:
        asked.append(request.manifest_revision)
        stopped = FeatureBuildStatus.BLOCKED
        code = "feature.panel_coverage_not_ready"
        return FeatureBuildOutcome(stopped, request.request_hash, None, {}, failure_code=code)

    monkeypatch.setattr(FeatureFoundationService, "build", stops_again)
    workspace = copy_workspace(stopped_change.workspace, tmp_path / "workspace", link_parquet=True)
    with _host(
        workspace, stopped_change.binding, stopped_change.provider, stopped_change.source
    ) as live:
        again = _agent(live, {"operation": "DATA_UPDATE_PLAN"})
        assert again["status"] == "PLANNED" and again["change"]["action"] == "UNIVERSE", again
        assert _agent(live, again["next_requests"]["run"])["task_id"] == task_id
        live.dispatcher.drain_for_tests(timeout=300)
        resumed = _json(live, f"/api/status?task_id={task_id}")
        tasks = live.session.task_control_registry.tasks()
    # The same Task ran the same cycle, on the membership it had made, to the same coverage floor.
    assert set(asked) == {stopped_change.active}
    assert resumed["latest_failure_code"] == "feature.panel_coverage_not_ready", resumed
    assert [t.task_id for t in tasks if t.task_kind == "workspace_data_update"] == [UUID(task_id)]


def test_a_working_membership_names_the_task_whose_cycle_bound_it(stopped_change, tmp_path):
    """A cycle's working membership names the Task whose stage bound it; another writer's bind of
    the same membership on that cycle is recorded after it, never folded into the first."""
    workspace = copy_workspace(stopped_change.workspace, tmp_path / "workspace", link_parquet=True)
    # Its record and its Panels are what a copy is given anew.
    found = stopped_change.workspace.rglob("*.parquet")
    sample = next(
        one for one in found if "held-state" not in one.parts and "record" not in one.parts
    )
    assert os.path.samefile(sample, workspace / sample.relative_to(stopped_change.workspace))
    assert not os.path.samefile(
        stopped_change.workspace / "market-data.duckdb", workspace / "market-data.duckdb"
    )
    with _host(
        workspace, stopped_change.binding, stopped_change.provider, stopped_change.source
    ) as live:
        registry = _registry(live)
        own = registry.working_binds(stopped_change.cycle_id)[-1]
        registry.owned_by("another-task").record_working_manifest(
            stopped_change.cycle_id,
            manifest_revision=own.manifest_revision,
            authority="tamper",
            observed_at=CHANGED_AT,
        )
        binds = [b for b in registry.working_binds() if b.cycle_id == stopped_change.cycle_id]
    assert own.manifest_revision == stopped_change.active
    assert own.owner_task == stopped_change.task_id
    assert [b.owner_task for b in binds[-2:]] == [stopped_change.task_id, "another-task"]


@pytest.mark.proves("product_host.a_stopped_update_holds_the_list_until_its_panel")
def test_an_updates_own_answer_names_the_company_it_left_out(stopped_change, tmp_path):
    """Its readback and its Task's status say which company it left out and why, with the read of
    the choice. Asked as the update ends, when its new list may still be on its way to the store,
    the readback says that one was left out all the same and keeps its other facts."""
    at_once = stopped_change.seen["readback"]
    workspace = copy_workspace(stopped_change.workspace, tmp_path / "workspace", link_parquet=True)
    with _host(
        workspace, stopped_change.binding, stopped_change.provider, stopped_change.source
    ) as live:
        asked = {"operation": "DATA_UPDATE_READBACK", "task_id": stopped_change.task_id}
        told = _agent(live, asked)
        ended = _agent(live, asked | {"operation": "STATUS"})

    (said,) = told["left_out"]
    assert ended["left_out"] == [said]
    assert (said["done"], said["symbols"]) == ("LEFT_OUT_BY_UPDATE", ["NEW"])
    assert said["words"] == "Left out by this update because the sector is not known: NEW."
    assert told["next_requests"]["issues"] == {"operation": "DATA_ISSUES"}
    assert at_once["status"] == told["status"], at_once
    assert [one["done"] for one in at_once["left_out"]] == ["LEFT_OUT_BY_UPDATE"]


@pytest.mark.proves("product_host.a_stopped_update_holds_the_list_until_its_panel")
@pytest.mark.parametrize("owner", ["CANCELLED", "BLOCKED", "DEFERRED", "UNPROVED", "AMBIGUOUS"])
def test_a_cancelled_tasks_orphaned_candidate_list_returns_to_its_panels_own(
    stopped_change, tmp_path, monkeypatch, owner
):
    """A candidate list a cancelled Task's cycle left active returns to its Panel's own, once, with
    the exit and the entry recorded for it, as 0.3.0 left them, also after a try stopped halfway; a
    live owner's stays, and a plan refuses an owner nothing proves while a cancel skips it."""
    workspace = copy_workspace(stopped_change.workspace, tmp_path / "workspace", link_parquet=True)
    task = SimpleNamespace(lifecycle=SimpleNamespace(value=owner))
    tasks, later = SimpleNamespace(task=lambda _task_id: task), CHANGED_AT + timedelta(hours=1)
    with _host(
        workspace, stopped_change.binding, stopped_change.provider, stopped_change.source
    ) as live:
        registry, market = _registry(live), MarketDataRepository(workspace)
        assert restore_orphaned_membership(registry, market, tasks, CHANGED_AT) == {}
        held, record = (
            registry.cycle(stopped_change.cycle_id).request,
            market.readiness.load(PROFILE),
        )
        panel = registry.working_binds()[1].manifest_revision  # the Panel's own, before the change
        candidate = registry.working_binds()[0].manifest_revision  # bound, never journaled
        cycle = registry.admit(
            WorkspaceMaintenanceRequest.create(
                **{k: getattr(held, k) for k in _REQUEST},
                membership_revision=panel,
                requested_at=later,
            ),
            observed_at=later,
        ).cycle_id
        unnamed = owner == "UNPROVED"  # recorded as 0.2.3 recorded it, naming no Task
        writers = [registry if unnamed else registry.owned_by(str(stopped_change.task_id))]
        if owner == "AMBIGUOUS":  # a second Task named on the same cycle
            writers.append(registry.owned_by(str(uuid4())))
        for writer in writers:
            writer.record_working_manifest(
                cycle,
                manifest_revision=candidate,
                authority="candidate_preparation",
                observed_at=later,
            )
        market.readiness.save(
            **{k: getattr(record, k) for k in _READINESS},
            active_manifest_id=market.load_universe_manifest_revision(candidate).manifest_id,
            active_manifest_revision=candidate,
            observed_at=later,
        )
        entrant, others = _an_entrant(market, (panel, candidate, stopped_change.active))
        # A published update had let the entrant in under the very same list, and another took it
        # out again: a cancel leaves both as they are.
        for step, (following, revision) in enumerate(
            (((*others, entrant), candidate), (others, panel)), start=2
        ):
            _journal(market, following, revision, CHANGED_AT - timedelta(minutes=step))
        bootstrap, earlier = market.universe_bootstrap(PROFILE), market.membership_events(PROFILE)
        members, qualified = journal_members(bootstrap, earlier), fixture_digest("qualification")
        own, foreign = _set_aside(market, panel, entrant, later)
        _let_in(market, own, foreign, qualified, later)
        _journal(market, (*members[1:], entrant), candidate, later, reference=qualified)
        if owner in {"UNPROVED", "AMBIGUOUS"}:  # the data door's plan proves no owner
            with pytest.raises(ValueError, match=f"membership_owner_unproved:{cycle}"):
                live.operations.data_update.plan()
        # the next plan offers a stopped Task's cancel, and only one that would give the list back
        assert stopped_holder(registry, market, tasks) is (task if owner == "BLOCKED" else None)
        # A plain plan finds the stopped Task while a rerun resumes it and it holds the list.
        holds = live.operations.data_update.holds_list
        stored = live.session.task_control_registry.task(UUID(stopped_change.task_id))
        stopped = stored.model_copy(update={"failure_code": "data.truth_review_required"})
        assert holds(stopped) is (owner not in {"UNPROVED", "AMBIGUOUS"}) and not holds(stored)
        if owner == "CANCELLED":
            with monkeypatch.context() as dying:
                dying.setattr(WorkspaceReadinessRepository, "save", _killed)
                with pytest.raises(KeyboardInterrupt):
                    restore_orphaned_membership(registry, market, tasks, later)
            assert market.readiness.load(PROFILE).active_manifest_revision == candidate
        restored = restore_orphaned_membership(registry, market, tasks, later)
        assert holds(stopped) is (owner in {"BLOCKED", "DEFERRED"})
        again = restore_orphaned_membership(registry, market, tasks, later)
        active = market.readiness.load(PROFILE)
        events = market.membership_events(PROFILE)[len(earlier) :]
        standing = {item.quarantine_hash for item in _standing(market, panel, entrant)}
    # Only what the entry itself had ended is set aside again, by its identity.
    assert standing == ({own} if owner == "CANCELLED" else set()) and foreign != own
    kinds = ["EXIT", "ENTRY"] + ["EXIT", "ENTRY"] * (owner == "CANCELLED")
    assert [event.kind for event in events] == kinds
    listed = members if owner == "CANCELLED" else tuple(sorted((*members[1:], entrant)))
    assert journal_members(bootstrap, (*earlier, *events)) == listed
    expected = (panel, "RESEARCH_READY") if owner == "CANCELLED" else (candidate, record.status)
    assert (active.active_manifest_revision, active.status) == expected
    assert bool(restored) is (owner == "CANCELLED") and again == {}, restored
    if restored:
        moved = restored["restored_membership"]
        assert (moved["cycle_id"], moved["from_revision"]) == (cycle, candidate), moved


def _an_entrant(
    market: MarketDataRepository, revisions: Sequence[str]
) -> tuple[str, tuple[str, ...]]:
    """A listing that no journal member is, and the members."""
    members = journal_members(market.universe_bootstrap(PROFILE), market.membership_events(PROFILE))
    known = {
        item.listing_id
        for revision in revisions
        for item in market.load_universe_manifest_revision(revision).listings
    }
    return min(known - set(members)), members


def _changes(
    market: MarketDataRepository,
    following: Sequence[str],
    revision: str,
    at: datetime,
    reference: str = fixture_digest("a list"),
) -> tuple[MembershipEvent, ...]:
    """The journal's events from its members to `following`."""
    events = market.membership_events(PROFILE)
    return membership_events_for_transition(
        market_profile_id=PROFILE,
        current_listing_ids=journal_members(market.universe_bootstrap(PROFILE), events),
        next_listing_ids=tuple(following),
        effective_session=membership_effective_session(
            observed_at=at, decided_at=at, not_before=at.date()
        ),
        observed_at=at,
        decided_at=at,
        authority="qualified_source_membership",
        reference_hash=reference,
        manifest_revision=revision,
        first_sequence=len(events) + 1,
    )


def _journal(
    market: MarketDataRepository,
    following: Sequence[str],
    revision: str,
    at: datetime,
    **named: str,
) -> None:
    market.append_membership_events(_changes(market, following, revision, at, **named))


def _panel(market: MarketDataRepository) -> PanelStateRepository:
    return PanelStateRepository(market.database, market_data=market)


def _standing(market: MarketDataRepository, revision: str, listing: str) -> list[ListingQuarantine]:
    held = _panel(market).active_listing_quarantines(revision, include_profile_history=True)
    return [item for item in held if item.listing_id == listing]


def _set_aside(
    market: MarketDataRepository, revision: str, entrant: str, at: datetime
) -> tuple[str, str]:
    """The entrant set aside for want of a base feature and for its prices: both identities."""
    own, foreign = (
        ListingQuarantine.create(
            listing_id=entrant,
            reason_codes=(reason,),
            evidence_hash=fixture_digest(reason),
            execution_receipt_hash=fixture_digest((reason, "receipt")),
            recheck_after_at=at + timedelta(days=1),
        )
        for reason in ("BASE_FEATURE_UNAVAILABLE:x:y", "PRICE_JUMP")
    )
    for item in (own, foreign):
        _panel(market).record_listing_quarantines(
            candidate_manifest_revision=revision,
            quarantines=(item,),
            observed_at=at - timedelta(minutes=1),
        )
    return own.quarantine_hash, foreign.quarantine_hash


def _let_in(
    market: MarketDataRepository, own: str, foreign: str, qualified: str, at: datetime
) -> None:
    """At one instant the first ends by the update's own qualification, the second by another's."""
    clear = _panel(market).clear_listing_quarantine
    ends: tuple[tuple[str, str, QualificationDomain], ...] = (
        (own, qualified, "BASE_FEATURES"),
        (foreign, fixture_digest("another qualification"), "MARKET_DATA"),
    )
    for item, receipt, domain in ends:
        assert clear(
            quarantine_hash=item,
            qualification_receipt_hash=receipt,
            cleared_at=at,
            qualification_domain=domain,
        )


@pytest.mark.proves("product_host.a_stopped_update_holds_the_list_until_its_panel")
@pytest.mark.parametrize("stop", ["before-the-journal", "before-the-bind", "begun-by-0.3.0"])
def test_a_stop_between_an_entry_and_its_bind_is_finished_by_the_cancel(
    stopped_change, tmp_path, stop
):
    """A cycle killed after it let an entrant in and before the list was active is offered its
    cancel, which leaves the list and the entrant as they were; a second cancel finds nothing."""
    workspace = copy_workspace(stopped_change.workspace, tmp_path / "workspace", link_parquet=True)
    task = SimpleNamespace(lifecycle=SimpleNamespace(value="BLOCKED"))
    tasks, later = SimpleNamespace(task=lambda _task_id: task), CHANGED_AT + timedelta(hours=1)
    with _host(
        workspace, stopped_change.binding, stopped_change.provider, stopped_change.source
    ) as live:
        registry, market = _registry(live), MarketDataRepository(workspace)
        held, record = (
            registry.cycle(stopped_change.cycle_id).request,
            market.readiness.load(PROFILE),
        )
        panel, candidate = (registry.working_binds()[n].manifest_revision for n in (1, 0))
        market.readiness.save(
            **{k: getattr(record, k) for k in _READINESS},
            active_manifest_id=market.load_universe_manifest_revision(panel).manifest_id,
            active_manifest_revision=panel,
            observed_at=later,
        )
        cycle = registry.admit(
            WorkspaceMaintenanceRequest.create(
                **{k: getattr(held, k) for k in _REQUEST},
                membership_revision=panel,
                requested_at=later,
            ),
            observed_at=later,
        ).cycle_id
        entrant, members = _an_entrant(market, (panel, candidate, stopped_change.active))
        earlier, qualified = market.membership_events(PROFILE), fixture_digest("qualification")
        says = registry.owned_by(str(stopped_change.task_id)).record_membership_work
        named = dict(manifest_revision=candidate, observed_at=later)
        unsaid = stop == "begun-by-0.3.0"
        own, foreign = _set_aside(market, panel, entrant, later)
        if not unsaid:
            says(cycle, **named, listings=[entrant], quarantines=[own])
        assert stopped_holder(registry, market, tasks) is None  # it has changed nothing yet
        _let_in(market, own, foreign, qualified, later)
        if stop != "before-the-journal":
            change = _changes(market, (*members[1:], entrant), candidate, later, qualified)
            if not unsaid:
                says(cycle, **named, events=[item.event_hash for item in change])
            market.append_membership_events(change)
        if unsaid:  # that release bound and said nothing; this one resumed it, and says its own
            registry.owned_by(str(stopped_change.task_id)).record_working_manifest(
                cycle, **named, authority="qualified_source_membership"
            )
            named["observed_at"] = later + timedelta(minutes=5)
            says(cycle, **named, listings=[entrant], quarantines=[])
        assert stopped_holder(registry, market, tasks) is task
        task.lifecycle.value = "CANCELLED"
        restored = restore_orphaned_membership(registry, market, tasks, later)
        assert restore_orphaned_membership(registry, market, tasks, later) == {}
        events = market.membership_events(PROFILE)
        assert restored["restored_membership"]["restored_revision"] == panel
        assert journal_members(market.universe_bootstrap(PROFILE), events) == members
        assert len(events) - len(earlier) == (0 if stop == "before-the-journal" else 4)
        assert [item.quarantine_hash for item in _standing(market, panel, entrant)] == [own]
        assert market.readiness.load(PROFILE).active_manifest_revision == panel


def test_a_cycle_record_naming_another_membership_is_refused_by_name(stopped_change, tmp_path):
    """tamper: recovery accepts exactly the membership the stopped change's own cycle made
    active. A cycle record naming any other is refused by name, and nothing runs."""
    workspace = copy_workspace(stopped_change.workspace, tmp_path / "workspace", link_parquet=True)
    with _host(
        workspace, stopped_change.binding, stopped_change.provider, stopped_change.source
    ) as live:
        _registry(live).record_working_manifest(
            stopped_change.cycle_id,
            manifest_revision=stopped_change.prior.revision_sha256,
            authority="tamper",
            observed_at=CHANGED_AT,
        )
        calls = len(stopped_change.provider.calls)
        refused = _agent(live, {"operation": "DATA_UPDATE_PLAN"})
        task = live.session.task_control_registry.task(UUID(stopped_change.task_id))
    assert refused["failure_code"] == "workspace_data_update.transition_not_verified", refused
    assert len(stopped_change.provider.calls) == calls
    assert task.lifecycle.value == "BLOCKED"


def test_a_change_stopped_before_the_cycle_record_is_adopted_through_its_admission(
    stopped_change, tmp_path, monkeypatch
):
    """compatibility (retire in 0.2): a change stopped part-way by 0.1.3, which kept no cycle
    record, resumes as the same Task, its membership adopted only when the run has verified it
    through the gateway's admission."""
    workspace = copy_workspace(stopped_change.workspace, tmp_path / "workspace", link_parquet=True)
    # A 0.1.3 cycle wrote no working-membership record: asked by this name, the log holds none.
    since = "workspace_maintenance.working_manifest.since"
    monkeypatch.setattr(DuckDbWorkspaceMaintenanceRegistry, "WORKING_MANIFEST_EVENT", since)
    with _host(
        workspace, stopped_change.binding, stopped_change.provider, stopped_change.source
    ) as live:
        again = _agent(live, {"operation": "DATA_UPDATE_PLAN"})
        assert again["status"] == "PLANNED", again
        # Planning reads; only the run records the adoption, once it has verified.
        assert _registry(live).working_manifest(stopped_change.cycle_id) is None
        assert _agent(live, again["next_requests"]["run"])["task_id"] == stopped_change.task_id
        live.dispatcher.drain_for_tests(timeout=300)
        resumed = _json(live, f"/api/status?task_id={stopped_change.task_id}")
        assert _registry(live).working_manifest(stopped_change.cycle_id) == stopped_change.active
        kept = held().read(
            "SELECT text FROM event JOIN event_text USING (seq) WHERE type = 'maintenance.noted'"
            " AND subject_id = ? AND json_extract(attrs, '$.kind') = ? ORDER BY seq",
            (stopped_change.cycle_id, since),
        )
    assert resumed["latest_failure_code"] == "feature.panel_coverage_not_ready", resumed
    adopted = [json.loads(details) for (details,) in kept]
    assert [(row["manifest_revision"], row["authority"][:8]) for row in adopted] == [
        (stopped_change.active, "adopted:")
    ]
