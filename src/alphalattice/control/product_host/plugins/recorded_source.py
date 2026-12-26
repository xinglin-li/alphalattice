"""Bind one guarded recorded-source read to the Host's verified library."""

from __future__ import annotations

import json
from collections.abc import Collection
from pathlib import Path
from threading import RLock
from typing import TYPE_CHECKING, Protocol
from uuid import UUID, uuid4

from pydantic import ValidationError

from alphalattice.capabilities.domain_contracts.spans import span
from alphalattice.evidence.alternative_evidence.contracts import ADMITTED_DOCUMENT_CAPACITY
from alphalattice.evidence.alternative_evidence.sources.recorded_library import (
    RECORDED_SELECTION_RULES_ID,
    describe_recorded_deferrals,
    select_recorded_unit,
)
from alphalattice.kernel.resources import register_task_resource
from alphalattice.protocols.plugin_contract import CatalogRead
from alphalattice.protocols.plugin_contract.evidence_source import (
    EvidenceSourceRead,
    EvidenceSourceRequest,
    EvidenceSourceResult,
    EvidenceSourceReview,
    RecordedMaterialDocument,
    SourceMaterial,
    SourceMaterialProof,
    SourceReadBinding,
)

if TYPE_CHECKING:
    from alphalattice.control.product_host.plugins.registry import PluginRegistry
    from alphalattice.control.workspace_runtime.verified_facts import VerifiedSourceManifest
    from alphalattice.evidence.alternative_evidence.contracts import (
        AlternativeEvidenceRequest,
        SecIssuerRegistrySnapshot,
    )
    from alphalattice.evidence.alternative_evidence.sources.recorded import (
        RecordedAcquisitionScope,
        RecordedEvidenceDocument,
        RecordedSelection,
    )

_SOURCE_ID = "evidence.recorded"
SourceReadKey = tuple[str | None, str, str]


class RecordedLibrary(Protocol):
    """The admitted library value on the verification center's record."""

    @property
    def documents(self) -> tuple[RecordedEvidenceDocument, ...]:
        """The document values proved by this library's manifest."""
        ...


class RecordedSourceAdmission:
    """Own the source's ephemeral reply and grant access to the held library."""

    def __init__(
        self,
        workspace: Path,
        manifest: VerifiedSourceManifest[RecordedLibrary],
        plugins: PluginRegistry,
    ) -> None:
        """Hold the library the Host admitted and the replies scoped to its active reviews."""
        self._workspace = workspace
        self._manifest = manifest
        self._lock = RLock()
        self._plugins = plugins
        self._reviews: dict[str, dict[SourceReadKey, RecordedSelection | ValueError]] = {}

    def __call__(
        self,
        request: AlternativeEvidenceRequest,
        registry: SecIssuerRegistrySnapshot,
        documents: tuple[RecordedEvidenceDocument, ...],
        scope: RecordedAcquisitionScope | None,
    ) -> RecordedSelection:
        """Return one unit's independently checked result from the review's guarded reply."""
        if documents is not self._manifest.value.documents:
            raise ValueError("alternative_evidence.source_material_unbound")
        with self._lock:
            if scope is None or scope.review_units is None:
                units = ((None if scope is None else scope.unit_id, request),)
                replies = self._read_review(units, registry, documents, scope)
            else:
                replies = self._reviews.get(scope.task_id)
                if replies is None:
                    replies = self._read_review(scope.review_units(), registry, documents, scope)
                    self._reviews[scope.task_id] = replies
                    task_id = scope.task_id

                    def discard() -> None:  # no lock: a Task's end waits for no other's read
                        self._reviews.pop(task_id, None)

                    register_task_resource(
                        "recorded source reply", discard, settle_on_success=discard
                    )
            key = (
                None if scope is None else scope.unit_id,
                request.request_hash,
                registry.registry_hash,
            )
            result = replies.get(key)
        if result is None:
            raise ValueError("alternative_evidence.source_result_unbound")
        if isinstance(result, ValueError):
            raise result
        return result

    def _read_review(
        self,
        units: tuple[tuple[str | None, AlternativeEvidenceRequest], ...],
        registry: SecIssuerRegistrySnapshot,
        documents: tuple[RecordedEvidenceDocument, ...],
        scope: RecordedAcquisitionScope | None,
    ) -> dict[SourceReadKey, RecordedSelection | ValueError]:
        if not units:
            raise ValueError("alternative_evidence.source_result_unbound")
        invocation_id = uuid4()
        with span("materialize", "recorded_source_material"):
            invocation = EvidenceSourceReview(
                reads=tuple(
                    self._invocation(request, registry, documents, scope, unit, invocation_id)
                    for unit, request in units
                )
            )
        snapshot = self._manifest.version

        def catalog(inputs: Collection[str], at: str | None) -> CatalogRead:
            if inputs or at not in (None, snapshot):
                raise ValueError("alternative_evidence.source_catalog_unbound")
            return CatalogRead(snapshot_id=snapshot, input_versions={})

        keys = tuple(
            (unit, request.request_hash, registry.registry_hash) for unit, request in units
        )
        try:
            output, _receipt = self._plugins.run_evidence_source(
                _SOURCE_ID,
                invocation.model_dump(mode="json"),
                catalog=catalog,
                invocation_id=invocation_id,
            )
        except ValueError as refusal:
            return dict.fromkeys(keys, refusal)
        with span("verify", "recorded_source_reply"):
            results = output.get("results") if isinstance(output, dict) else None
            if not isinstance(results, list) or len(results) != len(keys):
                refusal = ValueError("alternative_evidence.source_outcomes_incomplete")
                return dict.fromkeys(keys, refusal)
            return {
                key: _unit_result(read, documents, result)
                for key, read, result in zip(keys, invocation.reads, results, strict=True)
            }

    def _invocation(
        self,
        request: AlternativeEvidenceRequest,
        registry: SecIssuerRegistrySnapshot,
        documents: tuple[RecordedEvidenceDocument, ...],
        scope: RecordedAcquisitionScope | None,
        unit_id: str | None,
        invocation_id: UUID,
    ) -> EvidenceSourceRead:
        binding = SourceReadBinding(
            source_id=_SOURCE_ID,
            source_version=RECORDED_SELECTION_RULES_ID,
            workspace=str(self._workspace),
            invocation_id=invocation_id,
            task_id=str(invocation_id) if scope is None else scope.task_id,
            unit_id=unit_id,
            request_hash=request.request_hash,
            book_scope=request.request_hash if scope is None else scope.book_scope,
            ordered_entity_ids=request.ordered_entity_ids,
            registry_version=registry.registry_hash,
            input_generation=self._manifest.version,
        )
        policy = request.source_policy
        classes = tuple(kind.value for kind in request.evidence_classes)
        prior_reads = {
            entity: request.read_accessions(entity) for entity in binding.ordered_entity_ids
        }
        material = tuple(
            RecordedMaterialDocument(
                sequence=sequence,
                entity_id=document.entity_id,
                evidence_class=document.evidence_class.value,
                document_type=document.document_type,
                revision=document.revision,
                source_name=document.source_name,
                source_right=document.source_right,
                available_at=document.available_at,
                proof_reference=f"{invocation_id}:{unit_id}:{sequence}",
            )
            for sequence, document in enumerate(documents, 1)
            if document.entity_id in prior_reads
            and document.available_at <= request.evidence_as_of
            and document.evidence_class.value in classes
            and document.revision not in prior_reads[document.entity_id]
        )
        return EvidenceSourceRead(
            request=EvidenceSourceRequest(
                binding=binding,
                evidence_classes=classes,
                cutoff=request.evidence_as_of,
                deadline=request.acquisition_deadline,
                event_window_days=policy.sec_recent_8k_days,
                issuer_budget=policy.maximum_documents_per_issuer,
                unit_capacity=ADMITTED_DOCUMENT_CAPACITY,
                read_revisions={
                    entity: tuple(sorted(accessions)) for entity, accessions in prior_reads.items()
                },
            ),
            material=SourceMaterial(
                proof=SourceMaterialProof(
                    stable_key=self._manifest.stable_key,
                    identity=self._manifest.identity,
                    version=self._manifest.version,
                    binding=binding,
                ),
                documents=material,
            ),
        )


def _unit_result(
    invocation: EvidenceSourceRead,
    documents: tuple[RecordedEvidenceDocument, ...],
    raw_result: object,
) -> RecordedSelection | ValueError:
    try:
        result = EvidenceSourceResult.model_validate_json(json.dumps(raw_result))
    except ValidationError:
        return ValueError("alternative_evidence.source_selection_invalid")
    try:
        return _accept(invocation, documents, result)
    except ValueError as refusal:
        return refusal


def _accept(
    invocation: EvidenceSourceRead,
    documents: tuple[RecordedEvidenceDocument, ...],
    result: EvidenceSourceResult,
) -> RecordedSelection:
    request = invocation.request
    if result.binding != request.binding:
        raise ValueError("alternative_evidence.source_result_unbound")
    if result.refusal is not None:
        raise ValueError(f"alternative_evidence.{result.refusal}")

    held = invocation.material.documents
    eligible = {item.proof_reference: item for item in held}
    offered = (*result.selected, *(item.document for item in result.deferred))
    for item in offered:
        if eligible.pop(item.proof_reference, None) != item:
            raise ValueError("alternative_evidence.source_material_unbound")
    present = {item.entity_id for item in offered}
    if eligible or result.absent != tuple(
        entity for entity in request.binding.ordered_entity_ids if entity not in present
    ):
        raise ValueError("alternative_evidence.source_outcomes_incomplete")

    expected = select_recorded_unit(
        entities=request.binding.ordered_entity_ids,
        documents=tuple((item.sequence, item) for item in held),
        evidence_as_of=request.cutoff,
        evidence_classes=frozenset(request.evidence_classes),
        issuer_budget=request.issuer_budget,
        unit_capacity=request.unit_capacity,
        read_revisions=request.read_revisions,
    )
    expected_deferrals = (
        *((item, "issuer_budget") for item in expected.issuer_deferred),
        *((item, "unit_capacity") for item in expected.unit_deferred),
    )
    if (
        result.selected != tuple(item for _, item in expected.selected)
        or tuple((item.document, item.reason) for item in result.deferred) != expected_deferrals
    ):
        raise ValueError("alternative_evidence.source_selection_invalid")
    deferrals = describe_recorded_deferrals(
        issuer_budget=min(request.issuer_budget, request.unit_capacity),
        unit_capacity=request.unit_capacity,
        issuer_count=len(request.binding.ordered_entity_ids),
        issuer_deferred=expected.issuer_deferred,
        unit_deferred=expected.unit_deferred,
    )
    selected = tuple((sequence, documents[sequence - 1]) for sequence, _ in expected.selected)
    return selected, deferrals
