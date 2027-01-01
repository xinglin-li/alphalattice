"""Who settles a data case the workspace's rule left: the agent, or the person on a holding."""

from datetime import timedelta
from pathlib import Path
from uuid import UUID, uuid4

import pytest

from alphalattice.control.data_platform.contracts import DataRemediationExecutionReceipt
from alphalattice.control.product_host.composition.application_session import (
    WorkspaceApplicationSession,
)
from alphalattice.control.product_host.composition.research_workspace import (
    ResearchWorkspaceManifest,
    publish_research_workspace_manifest,
)
from alphalattice.control.product_host.data_preparation.remediation import (
    WorkspaceDataIssueApplication,
)
from alphalattice.foundation.feature_engine.inputs.gateway import (
    FeatureInputGateway,
    FeatureInputGovernanceService,
)
from alphalattice.foundation.feature_engine.storage.repositories import PanelStateRepository
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
from alphalattice.interface.local_application.cli_contract import (
    REQUEST_PROVENANCE,
    RequestProvenance,
)
from alphalattice.interface.local_application.goals import GoalSession
from alphalattice.interface.local_application.portfolio_research import (
    PortfolioResearchOperationRequest,
)
from alphalattice.protocols.actor_execution import ActorKind
from tests.feature_input_gateway.gateway_support import (
    NOW,
    RULE_WORKSPACE,
    _evidence,
    _manifest,
    _panel_impact,
    _sectors,
    _temporal,
    mark_building,
    rule_goals,
)

TEST_SOURCE = "src/alphalattice/control/product_host/data_preparation/remediation.py"


@pytest.mark.proves("product_host.an_agent_settles_no_case_on_a_holding")
def test_the_agent_settles_a_case_off_the_book_and_never_one_on_a_holding(tmp_path: Path) -> None:
    """With no option configured a case waits, on the agent first: under its open Goal it confirms
    one no book holds, and the record proves it. A company the book holds is the person's."""
    manifest = _manifest(40, market_profile_id="us-current-index-research")
    sectors = _sectors(manifest)
    rule_goals(tmp_path / "ws")  # one id for the folder, before anything is recorded under it
    with WorkspaceApplicationSession.acquire(tmp_path / "ws") as session:
        market = MarketDataRepository(session.workspace)
        panel = PanelStateRepository(market.database, market_data=market)
        cases = (
            FeatureInputGovernanceService(
                market, panel, session.mutation_gate, FeatureInputGateway()
            )
            .assess_and_record(
                candidate_manifest=manifest,
                evidence=_evidence(
                    manifest,
                    failed={0, 1},
                    failure_code="data.unexplained_raw_move",
                    extreme=True,
                ),
                sector_by_listing_id=sectors,
                temporal_boundary=_temporal(),
                panel_impact=_panel_impact(manifest, sectors),
                observed_at=NOW,
            )
            .agent_cases
        )
        mark_building(market, manifest, NOW)
        ours, other = cases
        publish_research_workspace_manifest(
            session.workspace, ResearchWorkspaceManifest.research_only(RULE_WORKSPACE)
        )
        goals = rule_goals(session.workspace)
        opened = goals.operate(
            PortfolioResearchOperationRequest(
                operation="GOAL_OPEN",
                goal_declaration={
                    "title": "Daily use",
                    "objective": "Keep the data current.",
                    "kind": "RESEARCH",
                    "criteria": [{"criterion_id": "data", "text": "Current data."}],
                },
                change_reason="Daily use.",
            ),
            "EXTERNAL_AUTOMATION",
        )
        goal = goals.store.head(UUID(str(opened["goal_id"])))
        lead = GoalSession(vendor="claude-code", session_id="daily-lead")
        goals.store.bind(lead, goal.goal_id)
        scope = REQUEST_PROVENANCE.set(RequestProvenance(vendor=lead.vendor, session="daily-lead"))
        try:
            authority = goals.delegation(goal, "DATA_ISSUE_CONFIRM", "EXTERNAL_AUTOMATION")
        finally:
            REQUEST_PROVENANCE.reset(scope)
        assert authority == f"data-choice-goal:{goal.goal_id}"
        assert goals.delegation(goal, "DATA_ISSUE_DELEGATE", "EXTERNAL_AUTOMATION") is None
        application = WorkspaceDataIssueApplication(
            session,
            lambda: NOW,
            recorded_data_confirmation=goals.recorded_data_confirmation,
            held_listings=lambda: ours.listing_ids,
        )
        batch = session.task_control_registry.record_collection()
        assert application.offered_choices(batch)["on_holdings"].keys() == {ours.case_token}

        def choice(case):
            option = next(o for o in case.options if o.option_id == "recoverable_quarantine")
            return {
                "case_token": case.case_token,
                "evidence_hash": case.evidence_hash,
                "option_id": option.option_id,
                "option_hash": option.option_hash,
            }

        asked = {
            case: application.preview(**choice(case), delegated_by=authority)["confirmation"]
            for case in cases
        }
        assert asked == {ours: "HUMAN", other: "AGENT"}
        scope = REQUEST_PROVENANCE.set(
            RequestProvenance(vendor="claude", session="daily-lead", delegation=authority)
        )
        try:
            with pytest.raises(ValueError, match="human_confirmation_required"):
                application.confirm(**choice(ours), caller="HUMAN")
            applied = application.confirm(**choice(other), caller="HUMAN")
        finally:
            REQUEST_PROVENANCE.reset(scope)
        assert applied["status"] == "CONFIRMED_PENDING_REVALIDATION"
        assert panel.feature_input_resolution(ours.case_token) is None
        resolution = panel.feature_input_resolution(other.case_token)
        receipt = DataRemediationExecutionReceipt.model_validate(resolution["receipt"])
        assert receipt.actor_submission.actor_kind is ActorKind.EXTERNAL_AUTOMATION
        assert not goals.recorded_data_confirmation(receipt)  # until the Goal's record holds it
        goals.store.attribute(
            goal.goal_id,
            {
                "recorded_at": NOW.isoformat(),
                "operation": "DATA_ISSUE_CONFIRM",
                "status": applied["status"],
                "case_token": other.case_token,
                "option_id": "recoverable_quarantine",
                "delegation": authority,
                "agent_vendor": "claude",
                "agent_session": "daily-lead",
            },
        )
        assert goals.recorded_data_confirmation(receipt)
        # The person's own yes decides the company they hold.
        assert (
            application.confirm(**choice(ours), caller="HUMAN")["status"]
            == "CONFIRMED_PENDING_REVALIDATION"
        )


@pytest.mark.proves("product_host.a_data_case_is_its_runs_own_goals_to_settle")
@pytest.mark.parametrize(
    ("goal_kind", "run", "sent_by"),
    [
        pytest.param("RESEARCH", "workspace_data_update", "DATA_UPDATE_RUN", id="update"),
        pytest.param(
            "FIRST_USE", "workspace_preparation", "WORKSPACE_PREPARE_CONFIRM", id="first_use"
        ),
    ],
)
def test_no_session_settles_a_case_another_open_goals_run_stopped_on(
    live, monkeypatch, goal_kind: str, run: str, sent_by: str
) -> None:
    """The Host opens a goal for a session's first request, and that goal decides nothing of
    another's run, nor does naming the other goal. Its own session decides, or one that took it."""
    operations = live.operations
    goals, issues = operations.goals, operations.data_issues
    manifest = _manifest(40, market_profile_id="us-current-index-research")
    sectors, now = _sectors(manifest), live.clock()
    first, second = (
        FeatureInputGovernanceService(
            issues.market, issues.panel, live.session.mutation_gate, FeatureInputGateway()
        )
        .assess_and_record(
            candidate_manifest=manifest,
            evidence=_evidence(
                manifest, failed={0, 1}, failure_code="data.unexplained_raw_move", extreme=True
            ),
            sector_by_listing_id=sectors,
            temporal_boundary=_temporal(),
            panel_impact=_panel_impact(manifest, sectors),
            observed_at=now,
        )
        .agent_cases
    )
    mark_building(issues.market, manifest, now)
    issues.held_listings = tuple

    def send(session: str, goal: str | None = None, **request):
        scope = REQUEST_PROVENANCE.set(
            RequestProvenance(vendor="claude-code", session=session, goal_id=goal)
        )
        try:
            return operations.execute(
                PortfolioResearchOperationRequest(**request), caller="EXTERNAL_AUTOMATION"
            )
        finally:
            REQUEST_PROVENANCE.reset(scope)

    def confirm(case, session: str, goal: str | None = None):
        option = next(o for o in case.options if o.option_id == "recoverable_quarantine")
        return send(
            session,
            goal,
            operation="DATA_ISSUE_CONFIRM",
            data_issue_case_token=case.case_token,
            data_issue_evidence_hash=case.evidence_hash,
            data_issue_option_id=option.option_id,
            data_issue_option_hash=option.option_hash,
        )

    declaration = {
        "title": "The run's own goal",
        "objective": "Keep the data current.",
        "kind": goal_kind,
        "criteria": [{"criterion_id": "data", "text": "Current data."}],
    }
    opened = send("owner", operation="GOAL_OPEN", goal_declaration=declaration)
    goal_id, task = str(opened["goal_id"]), uuid4()
    entry = {"recorded_at": now.isoformat(), "operation": sent_by, "task_id": str(task)}
    goals.store.attribute(UUID(goal_id), entry)
    stopped = (run, "BLOCKED", now, None, 1, "input", "data.truth_review_required")
    monkeypatch.setattr(goals, "task_facts", {task: stopped}.get)

    refused = "^feature_input.human_confirmation_required$"
    with pytest.raises(ValueError, match=refused):
        confirm(first, "stranger")
    stranger = goals.store.bound(GoalSession(vendor="claude-code", session_id="stranger"))
    assert stranger is not None and str(stranger.goal_id) != goal_id
    offers = send("stranger", operation="DATA_ISSUES")["next_requests"]
    assert offers and not any(name.startswith("confirm:") for name in offers)

    def listed(session: str) -> dict:
        decisions = send(session, operation="PENDING_DECISIONS")["decisions"]
        return next(d for d in decisions if d.get("case_token") == first.case_token)

    theirs, own = listed("stranger"), listed("owner")
    assert theirs["goal_ids"] == own["goal_ids"] == [goal_id]
    assert (theirs["waits_on"], own["waits_on"]) == ("AGENT", "AGENT")
    assert f"The agent of goal {goal_id}" in theirs["detail"]
    assert "This session may not" in theirs["detail"] and own["detail"] != theirs["detail"]
    if goal_kind == "FIRST_USE":  # past its hours nobody's agent settles it: the person is asked
        with monkeypatch.context() as ended:
            ended.setattr(goals, "clock", lambda: now + timedelta(days=2))
            assert listed("owner")["waits_on"] == "PERSON"
    if goal_kind == "RESEARCH":
        with pytest.raises(ValueError, match=refused):
            confirm(first, "stranger", goal_id)
    assert issues.panel.feature_input_resolution(first.case_token) is None

    assert confirm(first, "owner")["status"] == "CONFIRMED_PENDING_REVALIDATION"
    assert send("stranger", operation="GOAL_TAKE", goal_id=UUID(goal_id))["status"] == "GOAL_TAKEN"
    assert confirm(second, "stranger")["status"] == "CONFIRMED_PENDING_REVALIDATION"
