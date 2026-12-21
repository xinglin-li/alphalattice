"""A recorded SEC transport for Evidence fixtures: two issuers, one filing, no network."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from alphalattice.evidence.alternative_evidence.contracts import seal_contract
from alphalattice.evidence.alternative_evidence.runtime.coverage import UNIT_LIMIT
from alphalattice.evidence.alternative_evidence.sources.contracts import SecFilingSelectionPlan
from alphalattice.evidence.alternative_evidence.sources.sec_edgar import SecOfficialResponse
from alphalattice.evidence.alternative_evidence.sources.sec_observations import (
    SecObservationBatch,
    SecOutcome,
)
from alphalattice.evidence.alternative_evidence.sources.sec_plugin import interpret
from alphalattice.evidence.alternative_evidence.sources.sec_selection import (
    plan_sec_filing_selection,
)

NOW = datetime(2026, 8, 12, 14, 0, tzinfo=UTC)


def fixture_sec_read(batch: SecObservationBatch, invocation_id: UUID) -> tuple[SecOutcome, ...]:
    """Use the source's pure interpretation in tests of Host transport and storage."""
    return tuple(interpret(observation, invocation_id) for observation in batch.reads)


def unit_bounded_sec_read(
    batch: SecObservationBatch, invocation_id: UUID
) -> tuple[SecOutcome, ...]:
    """As the guarded child reads: a batch past one unit's issuers exceeds its memory lease
    (`task_control.plugin_lease_memory`, a whole book's indexes measured 12-18) and is refused."""
    if len(batch.reads) > UNIT_LIMIT:
        raise ValueError("task_control.plugin_lease_memory")
    return fixture_sec_read(batch, invocation_id)


def fixture_sec_plan(*args: Any, **kwargs: Any) -> SecFilingSelectionPlan:
    """Seal a plan from the inventory owned by a selection or storage fixture."""
    draft = plan_sec_filing_selection(*args, **kwargs)
    return seal_contract(SecFilingSelectionPlan, "plan_hash", **dict(draft))


class SecFixtureTransport:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def get(self, url: str, *, maximum_bytes: int) -> SecOfficialResponse:
        self.calls.append(url)
        if url.endswith("company_tickers.json"):
            content = json.dumps(
                {
                    "0": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple Inc."},
                    "1": {"cik_str": 789019, "ticker": "MSFT", "title": "Microsoft"},
                }
            ).encode()
        elif "/submissions/" in url:
            content = json.dumps(
                {
                    "filings": {
                        "recent": {
                            "accessionNumber": ["0000320193-26-000001"],
                            "filingDate": ["2026-08-01"],
                            "acceptanceDateTime": ["2026-08-01T12:00:00Z"],
                            "form": ["8-K"],
                            "primaryDocument": ["issuer-8k.htm"],
                        }
                    }
                }
            ).encode()
        elif "/companyfacts/" in url:
            content = json.dumps({"facts": {"us-gaap": {}}}).encode()
        else:
            content = b"<html><body>Official filing says revenue declined.</body></html>"
        return SecOfficialResponse(
            status_code=200,
            content_type="application/json" if content.startswith(b"{") else "text/html",
            content=content[:maximum_bytes],
            retrieved_at=NOW,
        )
