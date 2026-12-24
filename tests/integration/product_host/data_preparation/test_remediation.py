"""Who settles a data case the workspace's rule left: the agent, or the person on a holding."""

from pathlib import Path
from uuid import UUID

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
        authority = goals.delegation(goal, "DATA_ISSUE_CONFIRM", "EXTERNAL_AUTOMATION")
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
