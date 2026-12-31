"""A date's sealed publication as the Committee reads it, for tests that open a floor."""

from __future__ import annotations

from dataclasses import asdict
from datetime import datetime
from typing import Any

from alphalattice.control.product_host.strategies.strategy_sources import made_from
from alphalattice.interface.local_application.labels import Label
from alphalattice.investment.portfolio_strategy_lab.application.decision_updates import (
    advance_decision_state,
)
from tests.portfolio_strategy_lab.synthetic_numerical import (
    HASH,
    build_numerical,
    prepared_for,
    snapshot_for,
)


def committee_readback(task: str, published_at: datetime) -> dict[str, Any]:
    """The update `task`'s readback over a synthetic book of 60 listings, published then."""
    listings = tuple(f"c-{i:03d}" for i in range(60))
    n = build_numerical(listing_ids=listings)
    value = advance_decision_state(
        checkpoint=n.checkpoint,
        previous=None,
        prepared=prepared_for(n, n.first),
        observed=snapshot_for(n, n.first),
        plan_hash=HASH,
        published_at=published_at,
    )
    return {
        "task_id": task,
        "strategy_package_id": n.checkpoint.package.strategy_id,
        "source_authority_hash": made_from(n.checkpoint),
        "labels": asdict(
            Label(
                kind="strategy",
                id=n.checkpoint.package.strategy_id,
                title="Synthetic test book",
                summary="Synthetic committee presentation fixture.",
                title_zh="合成测试组合",
                summary_zh="委员会展示使用的合成测试样例。",
            )
        ),
        "publication": value.model_dump(mode="json"),
        "history": [],
        "listing_labels": {listing: f"N{i}" for i, listing in enumerate(listings)},
        "review_selector": {
            "update_task_id": task,
            "update_publication_hash": value.review_name,
            "position_basis": "CONDITIONAL_ESTIMATE",
        },
        "html": "<html><body><h1>Positions</h1></body></html>",
    }
