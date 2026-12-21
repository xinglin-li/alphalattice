"""Dispatch held SEC observations through the Host's guarded Evidence registry."""

from __future__ import annotations

import json
from collections.abc import Collection
from typing import TYPE_CHECKING
from uuid import UUID

from pydantic import TypeAdapter, ValidationError

from alphalattice.evidence.alternative_evidence.sources.sec_observations import (
    SEC_SOURCE_ID,
    SecObservationBatch,
    SecOutcome,
)
from alphalattice.protocols.plugin_contract import CatalogRead

if TYPE_CHECKING:
    from .registry import PluginRegistry

_OUTCOME: TypeAdapter[SecOutcome] = TypeAdapter(SecOutcome)


def read_sec_observations(
    plugins: PluginRegistry,
    batch: SecObservationBatch,
    invocation_id: UUID,
) -> tuple[SecOutcome | ValueError, ...]:
    """Verify the receipt and validate each typed outcome in its own read's slot."""
    snapshot = batch.reads[0].request.binding.registry_version

    def catalog(inputs: Collection[str], at: str | None) -> CatalogRead:
        if inputs or at not in (None, snapshot):
            raise ValueError("alternative_evidence.source_catalog_unbound")
        return CatalogRead(snapshot_id=snapshot, input_versions={})

    output, _receipt = plugins.run_evidence_source(
        SEC_SOURCE_ID,
        batch.model_dump(mode="json"),
        catalog=catalog,
        invocation_id=invocation_id,
    )
    rows = output.get("results") if isinstance(output, dict) else None
    if not isinstance(rows, list) or len(rows) != len(batch.reads):
        raise ValueError("alternative_evidence.source_outcomes_incomplete")
    outcomes: list[SecOutcome | ValueError] = []
    for row in rows:
        try:
            outcomes.append(_OUTCOME.validate_json(json.dumps(row)))
        except ValidationError:
            outcomes.append(ValueError("alternative_evidence.source_selection_invalid"))
    return tuple(outcomes)
