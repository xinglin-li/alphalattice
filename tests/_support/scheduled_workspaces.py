"""Workspace declarations that a person's automatic Daily is set over, in memory."""

from __future__ import annotations

from typing import Any

from alphalattice.control.data_platform.maintenance.contracts import WorkspaceDataUpdateBinding
from alphalattice.control.product_host.composition.research_workspace import (
    ResearchStrategyInstallation,
    ResearchWorkspaceArtifact,
    ResearchWorkspaceDecisionUpdate,
    ResearchWorkspaceManifest,
    ResearchWorkspaceScoreInput,
)
from tests._support.identity_fixtures import fixture_digest

BOOK, DRAFTED = "BALANCED_G2_G6_EQUAL_CAPITAL", "RESEARCH_" + "A" * 32


def artifact(name: str) -> ResearchWorkspaceArtifact:
    return ResearchWorkspaceArtifact(
        artifact_key="LIFECYCLE_RESEARCH_STRATEGY_AUTHORITY", relative_path=f"artifacts/{name}.json"
    )


def drafted(status: str, strategy: str = DRAFTED) -> ResearchStrategyInstallation:
    return ResearchStrategyInstallation(
        strategy_id=strategy, artifact=artifact(strategy), status=status
    )


def data(catalog: str) -> WorkspaceDataUpdateBinding:
    names = ("profile_file_hash", "data_policy_hash", "feature_catalog_hash")
    return WorkspaceDataUpdateBinding.seal(
        **{name: fixture_digest([name, catalog]) for name in names}
    )


def score(package: str, component: str) -> ResearchWorkspaceScoreInput:
    return ResearchWorkspaceScoreInput(
        strategy_package_id=package,
        strategy_package_hash=fixture_digest(package),
        component_id=component,
        authority_relative_path=f"artifacts/{component}.json",
        authority_hash=fixture_digest(component),
        source_kind="WORKSPACE_DATA_FEATURE",
    )


def book(package: str, checkpoint: str) -> ResearchWorkspaceDecisionUpdate:
    return ResearchWorkspaceDecisionUpdate(
        strategy_package_id=package,
        strategy_package_hash=fixture_digest(package),
        checkpoint_hash=fixture_digest(checkpoint),
    )


def workspace(**changes: Any) -> ResearchWorkspaceManifest:
    """A workspace whose installed book runs forward, with what a case changes."""
    held = {
        "strategy_artifacts": (artifact("books"),),
        "data_update": data("shipped"),
        "score_inputs": (score(BOOK, "G2"),),
        "decision_updates": (book(BOOK, "first"),),
    }
    return ResearchWorkspaceManifest.create(
        workspace_id="scheduled",
        default_strategy_package_id=None,
        default_score_source_mode=None,
        strategy_installation="NON_DEFAULT_RESEARCH",
        **{**held, **changes},
    )


ONE = workspace()
BOTH_ROWS = {
    "score_inputs": (score(BOOK, "G2"), score(DRAFTED, "G9")),
    "decision_updates": (book(BOOK, "first"), book(DRAFTED, "second")),
}
BOTH = workspace(research_strategies=(drafted("ACTIVE"),), **BOTH_ROWS)
INSTALLED = workspace(research_strategies=(drafted("INSTALLED"),))
OTHER_RETIRED = workspace(research_strategies=(drafted("RETIRED"),))
RETIRED = workspace(score_inputs=None, decision_updates=None)
