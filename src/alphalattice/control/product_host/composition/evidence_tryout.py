"""The five-minute trial's Evidence scope and one Analyst brief."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import UUID

from alphalattice.evidence.alternative_evidence.analysis.views import render_analyst_bundle
from alphalattice.evidence.alternative_evidence.runtime.coverage import (
    UNIT_LIMIT,
    seal_coverage_run,
)
from alphalattice.evidence.alternative_evidence.runtime.task_adapter import coverage_unit
from alphalattice.interface.local_application.message_catalog import catalog_words
from alphalattice.interface.local_application.questions import ANALYST_SESSION_BYTES
from alphalattice.interface.local_application.review_evidence import review_bundle_request
from alphalattice.kernel.identity import BLAKE3_PATTERN
from alphalattice.oversight.chief_risk_officer.decision.book_evidence import (
    PortfolioEvidenceReviewError,
    project_unit_obligation,
)
from alphalattice.oversight.chief_risk_officer.portfolio_evidence.coverage.issuer_mapping import (
    resolve_portfolio_issuer_mapping,
)
from alphalattice.protocols.actor_execution.bundles import (
    ANALYST_PROMPT_LIMIT,
    analyst_prompt_estimate,
)

if TYPE_CHECKING:
    from alphalattice.evidence.alternative_evidence.analysis.packet import AlternativeEvidencePacket
    from alphalattice.evidence.alternative_evidence.contracts import SecIssuerRegistrySnapshot
    from alphalattice.evidence.alternative_evidence.runtime.coverage import (
        AlternativeEvidenceCoverageRun,
    )
    from alphalattice.evidence.alternative_evidence.runtime.policy import AdmittedEvidencePolicy
    from alphalattice.protocols.actor_execution.bundles import AgentBundle, BundleRoute


_DOCUMENTS_PER_ISSUER = 3


@dataclass(frozen=True, slots=True)
class TryoutSelector:
    """The exact illustrative ranking, in place of a research book selector."""

    tryout_ranking_hash: str

    def __post_init__(self) -> None:
        """Require the ranking owner's immutable artifact key."""
        if re.fullmatch(BLAKE3_PATTERN, self.tryout_ranking_hash) is None:
            raise PortfolioEvidenceReviewError("tryout.ranking_unreadable")

    def request_fields(self) -> dict[str, str]:
        """The subject in a filled Host request."""
        return {"tryout_ranking_hash": self.tryout_ranking_hash}

    def analyst_directory(self, workspace: Path, task_id: UUID) -> Path:
        """The directory bound to this trial preparation."""
        return workspace / "output" / "tryout" / str(task_id) / "analyst"

    def analyst_request(self, workspace: Path, task_id: UUID) -> dict[str, Any]:
        """Fill the shared Analyst request for this trial's prepared unit."""
        return review_bundle_request(
            "ANALYST",
            {**self.request_fields(), "task_id": str(task_id), "evidence_unit_id": "u01"},
        ) | {"bundle_directory": str(self.analyst_directory(workspace, task_id))}


@dataclass(frozen=True, slots=True)
class ReviewedHolding:
    """One ranked holding the trial sent to Evidence."""

    listing_id: str
    label: str
    weight: float


@dataclass(frozen=True, slots=True)
class TryoutEvidenceScope:
    """Selected issuer ids and the holdings the review leaves outside its scope."""

    goal_id: UUID
    formation_date: date
    entities: tuple[str, ...]
    included: tuple[ReviewedHolding, ...]
    omitted: tuple[str, ...]
    documents_per_issuer: int = _DOCUMENTS_PER_ISSUER
    unranked: tuple[str, ...] = ()

    def coverage(self, documents_per_issuer: int | None = None) -> str:
        """Name the holdings outside the review, the listings with too few prices to rank and any
        cut in what it reads."""
        if documents_per_issuer is None:
            documents_per_issuer = self.documents_per_issuer
        text = (
            f"Review scope: {len(self.included)} holdings. Not reviewed: {', '.join(self.omitted)}."
        )
        if self.unranked:
            text = f"{text} Too few prices to rank: {', '.join(self.unranked)}."
        if documents_per_issuer < _DOCUMENTS_PER_ISSUER:
            return f"{text} Cut to {documents_per_issuer} documents per issuer."
        return f"{text} Up to {_DOCUMENTS_PER_ISSUER} documents per issuer."

    def read(self) -> str:
        """The prices and filings the trial read, and what closes with it, as its report says
        once. Which of them it downloaded is no part of a ranking or a review, so it is not said."""
        return catalog_words()["tryout.read"]["en"].format(
            stocks=len(self.included) + len(self.omitted),
            reviewed=len(self.included),
        )


def tryout_scope(
    ranking: Any,
    *,
    registry: SecIssuerRegistrySnapshot,
    tickers: Mapping[str, str],
    admitted_document_limit: int,
) -> TryoutEvidenceScope:
    """Select the highest weights first and resolve only those holdings to issuers."""
    selected = ranking.reviewed
    mapping = resolve_portfolio_issuer_mapping(
        registry=registry,
        listings=tuple((row.listing_id, tickers.get(row.listing_id), True) for row in selected),
    )
    entities = tuple(
        dict.fromkeys(
            resolution.entity_id
            for resolution in mapping.resolutions
            if resolution.entity_id is not None
        )
    )
    if len(selected) != UNIT_LIMIT or any(row.entity_id is None for row in mapping.resolutions):
        raise PortfolioEvidenceReviewError("tryout.review_holdings_unmapped")
    included = tuple(
        ReviewedHolding(row.listing_id, tickers.get(row.listing_id, row.listing_id), row.weight)
        for row in selected
    )
    omitted = tuple(
        tickers.get(row.listing_id, row.listing_id) for row in ranking.by_weight[UNIT_LIMIT:]
    )
    return TryoutEvidenceScope(
        UUID(str(ranking.goal_id)),
        ranking.formation_date,
        entities,
        included,
        omitted,
        min(_DOCUMENTS_PER_ISSUER, admitted_document_limit),
        ranking.unranked,
    )


def tryout_coverage_run(
    selector: TryoutSelector,
    scope: TryoutEvidenceScope,
    *,
    policy: AdmittedEvidencePolicy,
    resource_binding_hash: str,
    evidence_as_of: datetime,
) -> AlternativeEvidenceCoverageRun:
    """Seal one normal preparation unit, without previous analyses or plans."""
    reduced = replace(
        policy,
        source_policy=policy.source_policy.model_copy(
            update={"maximum_documents_per_issuer": _DOCUMENTS_PER_ISSUER},
        ),
    )
    request = reduced.request(ordered_entity_ids=scope.entities, evidence_as_of=evidence_as_of)
    obligation = project_unit_obligation(
        ordered_entity_ids=scope.entities,
        evidence_as_of=evidence_as_of,
        approved_source_families=policy.approved_source_families,
    )
    unit = coverage_unit(
        unit_id="u01",
        ordered_entity_ids=scope.entities,
        request=request,
        obligation=obligation,
        resource_binding_hash=resource_binding_hash,
        network_consent=policy.network_consent,
        admit_live_official=policy.admit_live_official,
        admit_model_review=False,
    )
    return seal_coverage_run(
        scope_hash=selector.tryout_ranking_hash,
        evidence_as_of=evidence_as_of,
        unit_limit=UNIT_LIMIT,
        resource_binding_hash=resource_binding_hash,
        network_consent=policy.network_consent,
        admit_live_official=policy.admit_live_official,
        admit_model_review=False,
        units=(unit,),
    )


def fit_tryout_bundle(
    packet: AlternativeEvidencePacket,
    scope: TryoutEvidenceScope,
    *,
    task_procedure: str,
    instructions: Sequence[str | BundleRoute],
) -> tuple[AgentBundle, frozenset[str], int]:
    """Retain the largest permitted prefix of each issuer's filings that fits one bundle."""
    by_issuer: dict[str, list[str]] = defaultdict(list)
    for document in packet.document_set.documents:
        by_issuer[document.entity_id].append(document.semantic_handle)
    for cap in range(scope.documents_per_issuer, 0, -1):
        documents = frozenset(handle for held in by_issuer.values() for handle in held[:cap])
        bundle = render_analyst_bundle(
            packet,
            task_procedure=task_procedure,
            instructions=(scope.coverage(cap), *instructions),
            document_handles=documents,
        )
        if (
            sum(len(body.encode("utf-8")) for _, body in bundle.files) <= ANALYST_SESSION_BYTES
            and analyst_prompt_estimate(bundle) <= ANALYST_PROMPT_LIMIT
        ):
            return bundle, documents, cap
    raise PortfolioEvidenceReviewError("tryout.review_too_large")
