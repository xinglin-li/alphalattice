"""One file of each kind a Daily, a review or a committee writes beyond the market data and its
stores, at the path its writer uses, so a kind with no footprint rule is named as unclaimed."""

from __future__ import annotations

from pathlib import Path

from alphalattice.control.guanyin.tasks.supervision import INCIDENTS_DIRECTORY
from alphalattice.control.product_host.composition.committee import DAILY_PATH
from alphalattice.control.product_host.composition.evidence_authority_setup import INSTALL_OUTPUTS
from alphalattice.control.product_host.composition.evidence_review_bundles import (
    ANALYST_READS_PATH,
)
from alphalattice.control.product_host.composition.research_experiments import PREVIEWS_DIRECTORY
from alphalattice.control.product_host.composition.task_kinds import VERIFICATION_LEDGER_DIRECTORY
from alphalattice.control.workspace_runtime.network_access import CONTROL_PATH
from alphalattice.evidence.alternative_evidence.sources.admission import CONSENT
from alphalattice.foundation.data_layer.private_store import FILE as PRIVATE_FILE
from alphalattice.investment.portfolio_strategy_lab.publication.portfolio_ledger import (
    PUBLIC_NAMESPACE,
)

ARTIFACTS = Path("runtime") / "artifacts"
KINDS: tuple[tuple[str, str, str], ...] = (
    ("data-root", "data/derived/factor_cov/ducklake-0.parquet", "stores"),
    ("data-root", f"machine/{PRIVATE_FILE}", "log"),
    (
        "workspace",
        f"{ARTIFACTS.as_posix()}/alternative-evidence/snapshots/0.json",
        "workspace files",
    ),
    (
        "workspace",
        f"{ARTIFACTS.as_posix()}/portfolio-strategy-lab/advancement/decision-programs/0.json",
        "workspace files",
    ),
    (
        "workspace",
        f"{ARTIFACTS.as_posix()}/portfolio-strategy-lab/{PUBLIC_NAMESPACE}/lanes/0.parquet",
        "workspace files",
    ),
    (
        "workspace",
        f"{ARTIFACTS.as_posix()}/product-host/portfolio-research/index/0.json",
        "workspace files",
    ),
    *(
        ("workspace", f"{ARTIFACTS.as_posix()}/{folder}/0.json", "workspace files")
        for folder in (
            "data-update-plans",
            "data-change-executions",
            "data-valuation-receipts",
            "index/data-change-executions",
            "index/data-valuation-receipts",
        )
    ),
    ("workspace", (INCIDENTS_DIRECTORY / "0.json").as_posix(), "workspace files"),
    ("workspace", DAILY_PATH.as_posix(), "workspace files"),
    ("workspace", (INSTALL_OUTPUTS / "0.json").as_posix(), "workspace files"),
    ("workspace", "runtime/evidence-knowledge/.system/workspace.lock", "retrieval"),
    ("workspace", CONSENT.as_posix(), "workspace files"),
    ("workspace", f"runtime/{PREVIEWS_DIRECTORY}/0.json", "scratch"),
    ("workspace", CONTROL_PATH.as_posix(), "workspace files"),
    ("workspace", ANALYST_READS_PATH.as_posix(), "workspace files"),
    ("workspace", f"runtime/{VERIFICATION_LEDGER_DIRECTORY}/0-recorded.json", "workspace files"),
    ("workspace", "yfinance-cache/cookies.db", "caches"),
    ("workspace", "authority/evidence-cro/0/evidence-review-authority.json", "workspace files"),
    ("workspace", "output/committee/floor.json", "workspace files"),
)
"""(scope, path, footprint category): each kind's path as its writer names it, from the writer's
own constant where it has one."""


def write_kinds(root: Path, workspace: Path) -> None:
    """One small file of each kind under the data root and one workspace, for a census to judge."""
    for scope, relative, _category in KINDS:
        path = (root if scope == "data-root" else workspace) / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"footprint kind\n")
