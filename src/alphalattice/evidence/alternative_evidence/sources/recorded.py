"""Recorded official evidence with explicit rights and availability time."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.capabilities.domain_contracts.sealing import seal_payload_digest

from ..contracts import (
    ADMITTED_DOCUMENT_CAPACITY,
    AlternativeEvidenceCitation,
    AlternativeEvidenceClass,
    AlternativeEvidenceReadFiling,
    AlternativeEvidenceRequest,
    BriefedBy,
    seal_contract,
)
from ..runtime.coverage import LogicalSourceCounts
from .contracts import AcquiredEvidenceDocument, PublishedPrecision
from .recorded_library import select_library_documents


class RecordedEvidenceDocument(BaseModel):  # type: ignore[misc]
    """A user-imported official document; text never crosses the Host boundary."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    entity_id: str = Field(min_length=1, max_length=32)
    source_name: Literal["ISSUER_RECORDED"] = "ISSUER_RECORDED"
    source_right: Literal["USER_PROVIDED_FOR_LOCAL_RESEARCH"]
    evidence_class: AlternativeEvidenceClass
    document_type: str = Field(min_length=1, max_length=40)
    revision: str = Field(min_length=1, max_length=120)
    published_at: datetime | None = None
    captured_at: datetime
    available_at: datetime
    text: str = Field(min_length=1)
    immutable_source: bool
    limitations: tuple[str, ...] = ()
    # The original's time, kept beside the import's: acceptance is when the
    # official source accepted the filing, capture is when this system
    # obtained it, and availability for an offline import is never earlier
    # than its capture. Each is absent from the identity when unknown, so
    # bundles installed before these were recorded keep their hashes.
    accepted_at: datetime | None = Field(default=None, exclude_if=lambda value: value is None)
    published_precision: PublishedPrecision | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    report_period_end: date | None = Field(default=None, exclude_if=lambda value: value is None)

    @model_validator(mode="after")  # type: ignore[untyped-decorator]
    def validate_document(self) -> Self:
        """Validate recorded source clocks and their availability order."""
        for value in (self.captured_at, self.available_at, self.published_at, self.accepted_at):
            if value is not None and (value.tzinfo is None or value.utcoffset() is None):
                raise ValueError("alternative_evidence.recorded_clock_invalid")
        if self.available_at < self.captured_at:
            raise ValueError("alternative_evidence.recorded_availability_invalid")
        if self.accepted_at is not None and self.available_at < self.accepted_at:
            raise ValueError("alternative_evidence.recorded_acceptance_after_availability")
        if self.published_precision is not None and self.published_at is None:
            raise ValueError("alternative_evidence.recorded_precision_without_publication")
        return self


@dataclass(frozen=True, slots=True)
class RecordedAcquisitionScope:
    """The admitted work that owns a recorded library read."""

    task_id: str
    unit_id: str | None
    book_scope: str
    review_units: Callable[[], tuple[tuple[str, AlternativeEvidenceRequest], ...]] | None = None
    """The pending requests in the review's sealed order, read once on dispatch."""


RecordedSelection = tuple[tuple[tuple[int, RecordedEvidenceDocument], ...], tuple[str, ...]]


def count_recorded_library(
    *,
    entities: tuple[str, ...],
    documents: tuple[RecordedEvidenceDocument, ...],
    evidence_as_of: datetime,
    evidence_classes: frozenset[AlternativeEvidenceClass],
    policy_budget: int,
    read_by: Callable[[str], dict[str, str | BriefedBy]],
    carry: bool = True,
) -> LogicalSourceCounts:
    """Each issuer's documents left to read at a cutoff.

    The library's cutoff-valid documents a current analysis did not read (`read_by`, revision
    to publication, or to the request briefing it). An issuer whose every document one read
    is carried, its readings named, as live acquisition carries an issuer with no new filing;
    a library says nothing of what was filed, so no issuer is named as filing nothing.
    Without `carry` -- the view of a scope no run sealed -- nothing is passed over, so an
    analysis still finds its unit, as live mode packs such a view from its plans.
    """
    counts: dict[str, int] = {}
    basis: dict[str, str] = {}
    carried: set[str] = set()
    read_filings: list[AlternativeEvidenceReadFiling] = []
    indexed = tuple(enumerate(documents, start=1))
    for entity in entities:
        readings = read_by(entity) if carry else {}
        selected, deferred = select_library_documents(
            entity_id=entity,
            documents=indexed,
            evidence_as_of=evidence_as_of,
            evidence_classes=evidence_classes,
            capacity=min(policy_budget, ADMITTED_DOCUMENT_CAPACITY),
            read=frozenset(readings),
        )
        earlier = sorted({d.revision for d in documents if d.entity_id == entity} & {*readings})
        read_filings += [
            AlternativeEvidenceReadFiling.of(entity, revision, readings[revision])
            for revision in earlier
        ]
        counts[entity] = len(selected)
        if earlier and not selected:
            carried.add(entity)
        basis[entity] = (
            f"recorded library: {len(selected)} cutoff-valid document(s) selected"
            + (f", {len(earlier)} read earlier" if earlier else "")
            + (f", {len(deferred)} beyond the policy budget" if deferred else "")
        )
    return LogicalSourceCounts(
        counts=counts,
        basis=basis,
        carried=frozenset(carried),
        read_filings=tuple(read_filings),
    )


def materialize_recorded_documents(
    selected: tuple[tuple[int, RecordedEvidenceDocument], ...],
) -> tuple[AcquiredEvidenceDocument, ...]:
    """Materialize the selected recorded documents with stable handles."""
    resolved: list[AcquiredEvidenceDocument] = []
    for sequence, document in selected:
        content = document.text.encode("utf-8")
        resolved.append(
            AcquiredEvidenceDocument(
                semantic_handle=f"DOC-{document.entity_id}-{sequence:03d}",
                entity_id=document.entity_id,
                source_name=document.source_name,
                source_right=document.source_right,
                evidence_class=document.evidence_class,
                document_type=document.document_type,
                revision=document.revision,
                title=f"{document.entity_id} {document.document_type}",
                published_at=document.published_at,
                published_precision=document.published_precision,
                accepted_at=document.accepted_at,
                available_at=document.available_at,
                report_period_end=document.report_period_end,
                media_type="text/markdown",
                content=content,
                immutable_source=document.immutable_source,
                limitations=document.limitations,
                source_content_hash=seal_payload_digest(
                    "source_content_hash",
                    {
                        "source_name": document.source_name,
                        "revision": document.revision,
                        "media_type": "text/markdown",
                        "content_hex": content.hex(),
                    },
                    digest=canonical_hash,
                ),
            )
        )
    return tuple(resolved)


def cite_recorded_documents(
    acquired: tuple[AcquiredEvidenceDocument, ...],
) -> tuple[AlternativeEvidenceCitation, ...]:
    """Seal citations for the selected recorded documents."""
    citations: list[AlternativeEvidenceCitation] = []
    for sequence, source in enumerate(acquired, 1):
        excerpt = _compact_excerpt(source.content.decode("utf-8"))
        citations.append(
            seal_contract(
                AlternativeEvidenceCitation,
                "citation_hash",
                semantic_handle=f"CIT-{source.entity_id}-{sequence:03d}",
                entity_id=source.entity_id,
                source_name=source.source_name,
                source_right=source.source_right,
                evidence_class=source.evidence_class,
                document_type=source.document_type,
                revision=source.revision,
                published_at=source.published_at,
                accepted_at=source.accepted_at,
                available_at=source.available_at,
                excerpt=excerpt,
                limitations=source.limitations,
                immutable_source=source.immutable_source,
                source_content_hash=source.source_content_hash,
            )
        )
    return tuple(citations)


def _compact_excerpt(text: str) -> str:
    compact = re.sub(r"\s+", " ", text).strip()
    if not compact:
        raise ValueError("alternative_evidence.recorded_text_empty")
    return compact[:1600]
