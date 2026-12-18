"""Versioned values exchanged by Evidence admission and a guarded source."""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, Field, PositiveInt

from alphalattice.capabilities.domain_contracts.domain.base import Blake3Identity, DomainModel


class SourceReadBinding(DomainModel):
    """The admitted scope of one source read, including its input generation."""

    source_id: str
    source_version: str
    workspace: str
    invocation_id: UUID
    task_id: str
    unit_id: str | None
    request_hash: Blake3Identity
    book_scope: Blake3Identity
    ordered_entity_ids: tuple[str, ...] = Field(min_length=1)
    registry_version: Blake3Identity
    input_generation: Blake3Identity


class EvidenceSourceRequest(DomainModel):
    """Evidence policy fields an admitted source can use to select material."""

    binding: SourceReadBinding
    evidence_classes: tuple[str, ...] = Field(min_length=1)
    cutoff: AwareDatetime
    deadline: AwareDatetime
    event_window_days: PositiveInt
    issuer_budget: PositiveInt
    unit_capacity: PositiveInt
    read_revisions: dict[str, tuple[str, ...]]


class SourceMaterialProof(DomainModel):
    """The verification owner's record for the exact held material and lease."""

    form: Literal["evidence-source-material"] = "evidence-source-material"
    owner: Literal["workspace_runtime.verified_facts"] = "workspace_runtime.verified_facts"
    kind: Literal["sealed_manifest"] = "sealed_manifest"
    stable_key: str
    identity: Blake3Identity
    version: Blake3Identity
    binding: SourceReadBinding


class RecordedMaterialDocument(DomainModel):
    """An admitted library entry and its held body's reference under the read's proof."""

    sequence: PositiveInt
    entity_id: str
    evidence_class: str
    document_type: str
    revision: str
    source_name: str
    source_right: str
    available_at: datetime
    proof_reference: str


class SourceMaterial(DomainModel):
    """Only the admitted unit's metadata, retaining original library positions."""

    proof: SourceMaterialProof
    documents: tuple[RecordedMaterialDocument, ...]


class EvidenceSourceRead(DomainModel):
    """The typed parameters to the guarded callable."""

    request: EvidenceSourceRequest
    material: SourceMaterial


class DeferredSourceDocument(DomainModel):
    """One known resource the source left unread and the applicable bound."""

    document: RecordedMaterialDocument
    reason: Literal["issuer_budget", "unit_capacity"]


class EvidenceSourceResult(DomainModel):
    """Source projections in library and deferral order, for Host validation."""

    binding: SourceReadBinding
    selected: tuple[RecordedMaterialDocument, ...]
    deferred: tuple[DeferredSourceDocument, ...]
    absent: tuple[str, ...]
    refusal: Literal["unit_capacity_below_baselines"] | None = None


class EvidenceSourceReview(DomainModel):
    """Ordered, separately scoped reads sharing one guarded source invocation."""

    reads: tuple[EvidenceSourceRead, ...] = Field(min_length=1)


class EvidenceSourceReviewResult(DomainModel):
    """The ordered reply to a review, with one independent result for each read."""

    results: tuple[EvidenceSourceResult, ...] = Field(min_length=1)
