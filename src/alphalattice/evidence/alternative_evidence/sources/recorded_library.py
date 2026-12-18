"""The recorded library's bounded projection used by packing and acquisition."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

BASELINE_TYPES = ("10-K", "10-K/A", "10-Q", "10-Q/A")
"""Recorded document types kept first when an issuer's material exceeds its
capacity: the newest of each, then the rest newest first."""

RECORDED_SELECTION_RULES_ID = "alternative-evidence.recorded-source-selection.v2"
"""v2 (2026-09-22): an issuer's selection is its own -- the cutoff-valid
documents of the requested classes, the newest of each baseline type first
and the rest newest first, as many as the policy's per-issuer budget
admits -- decided before the unit is packed and independent of how many
issuers share the unit. The admitted document set's capacity is then a
bound on the unit as a whole: a unit whose selections exceed it defers
non-baseline documents, round-robin from the issuer holding the most,
oldest first, each named with the reason, and a unit whose baselines alone
exceed it is refused by name. v1 divided the capacity by the issuer count
(`24 // issuers`), so adding an issuer to a batch removed another issuer's
documents from its selection."""


class LibraryDocument(Protocol):
    """Document metadata that determines its position in the library projection."""

    @property
    def entity_id(self) -> str:
        """The issuer this resource belongs to."""
        ...

    @property
    def evidence_class(self) -> str:
        """The source class used by the request's filter."""
        ...

    @property
    def available_at(self) -> datetime:
        """The cutoff at which the resource became admissible."""
        ...

    @property
    def revision(self) -> str:
        """The filing revision used by the prior-read filter."""
        ...

    @property
    def document_type(self) -> str:
        """The filing form used by baseline selection."""
        ...


def select_library_documents[T: LibraryDocument](
    *,
    entity_id: str,
    documents: tuple[tuple[int, T], ...],
    evidence_as_of: datetime,
    evidence_classes: frozenset[str],
    capacity: int,
    read: frozenset[str] = frozenset(),
) -> tuple[
    tuple[tuple[int, T], ...],
    tuple[tuple[int, T], ...],
]:
    """Select one issuer's cutoff-valid recorded documents.

    One issuer's own selection from the recorded library at a cutoff:
    `(selected, deferred beyond the policy budget)`, each with the
    library sequence numbers, the newest of each baseline type first and
    the rest newest first. Independent of any other issuer: what the
    packer counts and what the acquisition takes are the same list. A
    document an earlier analysis read (`read`, by revision) is passed
    over, as live acquisition passes over a filing read earlier.
    """
    items = [
        (sequence, document)
        for sequence, document in documents
        if document.entity_id == entity_id
        and document.evidence_class in evidence_classes
        and document.available_at <= evidence_as_of
        and document.revision not in read
    ]
    if len(items) <= capacity:
        return tuple(items), ()
    newest = sorted(items, key=lambda item: (item[1].available_at, item[0]), reverse=True)
    chosen: list[tuple[int, T]] = []
    for document_type in BASELINE_TYPES:
        for item in newest:
            if item[1].document_type == document_type and item not in chosen:
                chosen.append(item)
                break
    chosen = chosen[:capacity]
    for item in newest:
        if len(chosen) >= capacity:
            break
        if item not in chosen:
            chosen.append(item)
    deferred = tuple(item for item in newest if item not in chosen)
    return tuple(sorted(chosen, key=lambda item: item[0])), deferred


@dataclass(frozen=True, slots=True)
class RecordedUnitSelection[T: LibraryDocument]:
    """One unit's selection and its deferrals in display order."""

    selected: tuple[tuple[int, T], ...]
    issuer_deferred: tuple[T, ...]
    unit_deferred: tuple[T, ...]


class RecordedUnitCapacityError(ValueError):
    """A unit's baseline documents alone exceed the admitted set."""


def select_recorded_unit[T: LibraryDocument](
    *,
    entities: tuple[str, ...],
    documents: tuple[tuple[int, T], ...],
    evidence_as_of: datetime,
    evidence_classes: frozenset[str],
    issuer_budget: int,
    unit_capacity: int,
    read_revisions: Mapping[str, tuple[str, ...]],
) -> RecordedUnitSelection[T]:
    """Project the library at one cutoff, retaining its original order and unit limits."""
    chosen: dict[str, list[tuple[int, T]]] = {}
    issuer_deferred: list[T] = []
    for entity in entities:
        selected, overflow = select_library_documents(
            entity_id=entity,
            documents=documents,
            evidence_as_of=evidence_as_of,
            evidence_classes=evidence_classes,
            capacity=min(issuer_budget, unit_capacity),
            read=frozenset(read_revisions.get(entity, ())),
        )
        chosen[entity] = list(selected)
        issuer_deferred.extend(document for _, document in overflow)
    unit_deferred: dict[str, list[T]] = {}
    remaining = sum(map(len, chosen.values()))
    while remaining > unit_capacity:
        choices = {
            entity: [item for item in items if item[1].document_type not in BASELINE_TYPES]
            for entity, items in chosen.items()
        }
        entity = max(choices, key=lambda entity: (len(choices[entity]), entity))
        if not choices[entity]:
            raise RecordedUnitCapacityError("alternative_evidence.unit_capacity_below_baselines")
        oldest = min(choices[entity], key=lambda item: (item[1].available_at, item[0]))
        chosen[entity].remove(oldest)
        unit_deferred.setdefault(entity, []).append(oldest[1])
        remaining -= 1
    selected_all = sorted(
        (item for items in chosen.values() for item in items), key=lambda item: item[0]
    )
    return RecordedUnitSelection(
        selected=tuple(selected_all),
        issuer_deferred=tuple(issuer_deferred),
        unit_deferred=tuple(document for group in unit_deferred.values() for document in group),
    )


def describe_recorded_deferrals(
    *,
    issuer_budget: int,
    unit_capacity: int,
    issuer_count: int,
    issuer_deferred: tuple[LibraryDocument, ...],
    unit_deferred: tuple[LibraryDocument, ...],
) -> tuple[str, ...]:
    """Name deferred documents and the bound that applied, in the received order."""

    def by_issuer(documents: tuple[LibraryDocument, ...]) -> dict[str, list[str]]:
        result: dict[str, list[str]] = {}
        for document in documents:
            result.setdefault(document.entity_id, []).append(
                f"{document.document_type} {document.revision}"
            )
        return result

    return tuple(
        f"{entity}: {len(items)} recorded document(s) deferred beyond the policy "
        f"budget of {issuer_budget} documents per issuer: {', '.join(items)}."
        for entity, items in by_issuer(issuer_deferred).items()
    ) + tuple(
        f"{entity}: {len(items)} recorded document(s) deferred beyond the admitted document "
        f"set's capacity of {unit_capacity} for this unit of "
        f"{issuer_count} issuers (pack fewer issuers per unit): {', '.join(items)}."
        for entity, items in by_issuer(unit_deferred).items()
    )
