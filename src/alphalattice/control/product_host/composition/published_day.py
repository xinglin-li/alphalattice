"""A day as a page opens it: from its published files, each checked against its own digest.

Nothing those files rest on is proved again here (LAWS.md EV2). The stages of an update and the
lineage of an analysis are proved where the day is exported, replayed or read back exactly, and in
the Analyst's and the CRO's own reads. A page shows no number that only such a stage holds.

A filing is quoted from the review's sealed package, whose digest is checked in this opening: that
is a page's whole proof of a quote. The filing itself is proved at the export and the exact
readback.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from functools import cached_property
from typing import TYPE_CHECKING
from uuid import UUID

from alphalattice.evidence.alternative_evidence.analysis.contracts import (
    AlternativeEvidenceAnalystBrief,
    AlternativeEvidenceAnalystBriefReceipt,
    AlternativeEvidenceRetrievalAccessReceipt,
    CROAlternativeEvidencePackage,
)
from alphalattice.evidence.alternative_evidence.contracts import (
    AlternativeEvidenceRequest,
    AlternativeEvidenceSnapshot,
    SecIssuerRegistrySnapshot,
)
from alphalattice.evidence.alternative_evidence.documents.contracts import (
    AlternativeEvidenceDocumentSet,
)
from alphalattice.evidence.alternative_evidence.publication.artifacts import (
    AlternativeEvidenceArtifactStore,
    AlternativeEvidencePublicationError,
)
from alphalattice.evidence.alternative_evidence.publication.contracts import (
    AlternativeEvidenceAnalysisPublication,
)

if TYPE_CHECKING:
    from alphalattice.evidence.alternative_evidence.publication.analysis import (
        AlternativeEvidenceAnalysisPublicationService,
        AlternativeEvidenceAnalysisPublicationView,
    )
    from alphalattice.oversight.chief_risk_officer.decision.book_evidence import (
        BookSelector,
        SealedBook,
    )
    from alphalattice.oversight.chief_risk_officer.publication.portfolio_review import (
        PortfolioReviewView,
    )

    type ReadAnalysis = PublishedAnalysis | AlternativeEvidenceAnalysisPublicationView
    """An analysis a delivery is written from: a page's records, or an export's proved lineage."""

type ReadUpdate = Callable[[UUID, str], dict[str, object]]


@dataclass(frozen=True)
class PublishedRecords:
    """The records an analysis was published with, each loaded and checked when first asked for."""

    store: AlternativeEvidenceArtifactStore
    publication: AlternativeEvidenceAnalysisPublication

    @cached_property
    def request(self) -> AlternativeEvidenceRequest:
        """What was asked, and the moment it was asked as of."""
        name = self.publication.request_hash
        return self.store.load("requests", name, AlternativeEvidenceRequest)

    @cached_property
    def snapshot(self) -> AlternativeEvidenceSnapshot:
        """The filings it acquired, and those it could not."""
        name = self.publication.source_snapshot_hash
        return self.store.load("snapshots", name, AlternativeEvidenceSnapshot)

    @cached_property
    def document_set(self) -> AlternativeEvidenceDocumentSet:
        """The documents it read, and those it refused."""
        name = self.publication.document_set_hash
        return self.store.load("document-sets", name, AlternativeEvidenceDocumentSet)

    @cached_property
    def access_receipt(self) -> AlternativeEvidenceRetrievalAccessReceipt:
        """Which passages its Analyst was given."""
        name = self.publication.access_receipt_hash
        return self.store.load(
            "retrieval-access-receipts", name, AlternativeEvidenceRetrievalAccessReceipt
        )

    @cached_property
    def analyst_receipt(self) -> AlternativeEvidenceAnalystBriefReceipt:
        """What of the Analyst's answer was accepted, and what was left out."""
        name = self.publication.analyst_brief_receipt_hash
        return self.store.load(
            "analyst-brief-receipts", name, AlternativeEvidenceAnalystBriefReceipt
        )

    @cached_property
    def brief(self) -> AlternativeEvidenceAnalystBrief:
        """The Analyst's findings."""
        name = self.publication.analyst_brief_hash
        return self.store.load("analyst-briefs", name, AlternativeEvidenceAnalystBrief)

    @cached_property
    def cro_package(self) -> CROAlternativeEvidencePackage:
        """The findings and the passages the review was given."""
        name = self.publication.cro_package_hash
        return self.store.load("cro-packages", name, CROAlternativeEvidencePackage)

    def load_every(self) -> None:
        """Hold every record the analysis was published with against its own digest, the two no
        page prints among them: the issuers known and the passages searched."""
        self.store.load("registries", self.publication.registry_hash, SecIssuerRegistrySnapshot)
        self.store.load_retrieval_generation(self.publication.retrieval_generation_hash)
        _ = (self.request, self.snapshot, self.document_set, self.access_receipt)
        _ = (self.analyst_receipt, self.brief, self.cro_package)


@dataclass(frozen=True)
class PublishedAnalysis:
    """An analysis by the records it was published with; an export proves its whole lineage."""

    publication: AlternativeEvidenceAnalysisPublication
    lineage: PublishedRecords


@dataclass(frozen=True)
class PublishedDay:
    """One day's update, its book and its review's analyses, for a page.

    Attributes:
        selector: The day's positions, as a review names them.
        read_update: The Host's read of an update as it was published.
        open_book: The review's book reader; None when the Host has no review.
        evidence_publications: The review's publication reader; None when it has no review.
        every_record: Whether each analysis is read with every record it was published with, as
            the day's report and the review's lists are; else a page reads those it shows.
    """

    selector: BookSelector
    read_update: ReadUpdate
    open_book: Callable[[BookSelector, ReadUpdate], SealedBook] | None
    evidence_publications: Callable[[], AlternativeEvidenceAnalysisPublicationService] | None
    every_record: bool = False

    @cached_property
    def update(self) -> dict[str, object]:
        """The update's publication, checkpoint and chain, with its committee's standing."""
        task, name = self.selector.update_task_id, self.selector.update_publication_hash
        assert task is not None and name is not None
        return self.read_update(task, name)

    @cached_property
    def book(self) -> SealedBook:
        """The positions a review was written on, from the same read of the update."""
        assert self.open_book is not None
        own = (self.selector.update_task_id, self.selector.update_publication_hash)

        def read(task: UUID, name: str) -> dict[str, object]:
            return self.update if (task, name) == own else self.read_update(task, name)

        return self.open_book(self.selector, read)

    def analyses(self, view: PortfolioReviewView) -> tuple[PublishedAnalysis, ...]:
        """Each analysis a published review rests on, in the review's own order.

        Raises:
            AlternativeEvidencePublicationError: Every record is read, and one is not itself or no
                contract this Host knows admits its analysis, as its export refuses too.
        """
        assert self.evidence_publications is not None
        publications = self.evidence_publications()
        store = publications.store
        found = (
            store.load("analysis-publications", name, AlternativeEvidenceAnalysisPublication)
            for name in view.dossier.evidence_publication_hashes
        )
        read = tuple(PublishedAnalysis(value, PublishedRecords(store, value)) for value in found)
        if self.every_record:
            for analysis in read:
                if publications.binding_contract(analysis.publication) is None:
                    raise AlternativeEvidencePublicationError(
                        "alternative_evidence.analysis_publication_authority_mismatch"
                    )
                analysis.lineage.load_every()
        return read
