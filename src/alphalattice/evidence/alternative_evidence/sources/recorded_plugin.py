"""Select from the admitted recorded library in the guarded source child."""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any, cast

from alphalattice.evidence.alternative_evidence.sources.recorded_library import (
    RECORDED_SELECTION_RULES_ID,
    RecordedUnitCapacityError,
    select_recorded_unit,
)
from alphalattice.protocols.plugin_contract import ExecutionContext
from alphalattice.protocols.plugin_contract.evidence_source import (
    DeferredSourceDocument,
    EvidenceSourceRead,
    EvidenceSourceResult,
    EvidenceSourceReview,
    EvidenceSourceReviewResult,
)


def read(params: Mapping[str, Any], context: ExecutionContext) -> dict[str, Any]:
    """Project the held library for each review unit, in its request order."""
    supplied = EvidenceSourceReview.model_validate_json(json.dumps(params))
    result = EvidenceSourceReviewResult(
        results=tuple(_read_unit(item, context) for item in supplied.reads)
    )
    return cast(dict[str, Any], result.model_dump(mode="json"))


def _read_unit(supplied: EvidenceSourceRead, context: ExecutionContext) -> EvidenceSourceResult:
    request, material = supplied.request, supplied.material
    scope = request.binding
    if (
        scope.invocation_id != context.invocation_id
        or scope != material.proof.binding
        or scope.source_id != "evidence.recorded"
        or scope.source_version != RECORDED_SELECTION_RULES_ID
    ):
        raise ValueError("alternative_evidence.source_material_unbound")
    try:
        projection = select_recorded_unit(
            entities=scope.ordered_entity_ids,
            documents=tuple((document.sequence, document) for document in material.documents),
            evidence_as_of=request.cutoff,
            evidence_classes=frozenset(request.evidence_classes),
            issuer_budget=request.issuer_budget,
            unit_capacity=request.unit_capacity,
            read_revisions=request.read_revisions,
        )
    except RecordedUnitCapacityError:
        result = EvidenceSourceResult(
            binding=scope,
            selected=(),
            deferred=(),
            absent=(),
            refusal="unit_capacity_below_baselines",
        )
    else:
        selected = tuple(document for _, document in projection.selected)
        deferred = (
            *(
                DeferredSourceDocument(document=item, reason="issuer_budget")
                for item in projection.issuer_deferred
            ),
            *(
                DeferredSourceDocument(document=item, reason="unit_capacity")
                for item in projection.unit_deferred
            ),
        )
        present = {item.entity_id for item in selected}
        present.update(item.document.entity_id for item in deferred)
        result = EvidenceSourceResult(
            binding=scope,
            selected=selected,
            deferred=deferred,
            absent=tuple(entity for entity in scope.ordered_entity_ids if entity not in present),
        )
    return result
