"""Typed reads of official SEC material held under Evidence admission."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import Field, JsonValue

from alphalattice.capabilities.domain_contracts.domain.base import DomainModel
from alphalattice.protocols.plugin_contract.evidence_source import EvidenceSourceRequest

from ..contracts import SecCompanyFactPoint
from .contracts import SecFilingSelectionDraft

SEC_SOURCE_ID = "evidence.sec_edgar"
SEC_SOURCE_VERSION = "sec-edgar-observations-v1"


class SecObservationProof(DomainModel):
    """Reference to one response from the Host's admitted official transport.

    The read binds this reference to its invocation, scope and material.
    Submissions and Companyfacts responses have no independent stored seal.
    """

    form: Literal["sec-official-observation-v1"] = "sec-official-observation-v1"
    owner: Literal["sec_official_transport"] = "sec_official_transport"
    reference: str
    resource: str
    retrieved_at: datetime
    content_bytes: int = Field(gt=0)


class _SecObservation(DomainModel):
    request: EvidenceSourceRequest
    proof: SecObservationProof
    entity_id: str = Field(min_length=1, max_length=32)
    cik: str = Field(pattern=r"^[0-9]{10}$")
    payload: dict[str, JsonValue]


class SecSubmissionsRead(_SecObservation):
    """Observe an issuer's official submissions at the request cutoff."""

    kind: Literal["submissions"] = "submissions"
    accessions: tuple[str, ...] | None = None
    former_ciks: tuple[str, ...] = Field(default=(), exclude_if=lambda value: value == ())
    """The earlier numbers whose lists are joined to that of `cik` in the payload."""


class SecCompanyfactsRead(_SecObservation):
    """Observe the official mutable Companyfacts response at its retrieval time."""

    kind: Literal["companyfacts"] = "companyfacts"


SecObservation = Annotated[SecSubmissionsRead | SecCompanyfactsRead, Field(discriminator="kind")]


class SecObservationBatch(DomainModel):
    """Ordered, independently scoped observations for one phase."""

    reads: tuple[SecObservation, ...] = Field(min_length=1)


class _SecOutcome(DomainModel):
    proof_reference: str


class SecFilingOutcome(_SecOutcome):
    """A typed plan draft based on the admitted submissions response."""

    kind: Literal["filings"] = "filings"
    plan: SecFilingSelectionDraft


class SecCompanyfactsOutcome(_SecOutcome):
    """Compact fact points based on the admitted Companyfacts response."""

    kind: Literal["companyfacts"] = "companyfacts"
    facts: tuple[SecCompanyFactPoint, ...] = Field(max_length=5)


class SecRefusal(_SecOutcome):
    """A material observation that cannot be interpreted."""

    kind: Literal["refused"] = "refused"
    reason: str = Field(min_length=1, max_length=240)


SecOutcome = Annotated[
    SecFilingOutcome | SecCompanyfactsOutcome | SecRefusal, Field(discriminator="kind")
]


class SecReadResults(DomainModel):
    """One independently bound outcome per observation, in request order."""

    results: tuple[SecOutcome, ...] = Field(min_length=1)
