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
from dataclasses import dataclass, replace
from functools import cached_property
from typing import TYPE_CHECKING
from uuid import UUID

from alphalattice.evidence.alternative_evidence.analysis.contracts import (
    AlternativeEvidenceAnalystBrief,
    AlternativeEvidenceAnalystBriefReceipt,
    AlternativeEvidenceRetrievalAccessReceipt,
    CROAlternativeEvidencePackage,
)
from alphalattice.evidence.alternative_evidence.contracts import AlternativeEvidenceSnapshot
from alphalattice.evidence.alternative_evidence.documents.contracts import (
    AlternativeEvidenceDocumentSet,
)
from alphalattice.evidence.alternative_evidence.publication.artifacts import (
    AlternativeEvidenceArtifactStore,
)
from alphalattice.evidence.alternative_evidence.publication.contracts import (
    AlternativeEvidenceAnalysisPublication,
)

if TYPE_CHECKING:
    from alphalattice.control.product_host.composition.evidence_review_application import (
        EvidenceReviewApplication,
    )
    from alphalattice.evidence.alternative_evidence.publication.analysis import (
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


@dataclass(frozen=True)
class PublishedRecords:
    """The records an analysis was published with, each loaded and checked when first asked for."""

    store: AlternativeEvidenceArtifactStore
    publication: AlternativeEvidenceAnalysisPublication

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
        application: The Host's review application; None where it runs none.
        read_update: The Host's read of an update as it was published.
    """

    selector: BookSelector
    application: EvidenceReviewApplication | None
    read_update: Callable[[UUID, str], dict[str, object]]

    @cached_property
    def update(self) -> dict[str, object]:
        """The update's publication, checkpoint and chain, with its committee's standing."""
        task, name = self.selector.update_task_id, self.selector.update_publication_hash
        assert task is not None and name is not None
        return self.read_update(task, name)

    @cached_property
    def book(self) -> SealedBook:
        """The positions a review was written on, from the same read of the update."""
        assert self.application is not None
        own = (self.selector.update_task_id, self.selector.update_publication_hash)

        def read(task: UUID, name: str) -> dict[str, object]:
            return self.update if (task, name) == own else self.read_update(task, name)

        inputs = replace(self.application.inputs(), read_update=read)
        return self.application._open_book(inputs, self.selector)

    def analyses(self, view: PortfolioReviewView) -> tuple[PublishedAnalysis, ...]:
        """Each analysis a published review rests on, in the review's own order."""
        assert self.application is not None
        store = self.application._require_evidence_publications().store
        found = (
            store.load("analysis-publications", name, AlternativeEvidenceAnalysisPublication)
            for name in view.dossier.evidence_publication_hashes
        )
        return tuple(PublishedAnalysis(value, PublishedRecords(store, value)) for value in found)
