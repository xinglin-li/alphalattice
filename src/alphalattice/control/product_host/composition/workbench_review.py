"""Which published review the Workbench's review pages show, and what the Host reads for them."""

from __future__ import annotations

import dataclasses
from collections.abc import Iterable, Iterator, Mapping
from datetime import datetime
from typing import TYPE_CHECKING, Any, Final, cast
from uuid import UUID

from alphalattice.control.product_host.composition import committee
from alphalattice.control.product_host.composition.evidence_review_delivery import (
    require_review_of_book,
)
from alphalattice.control.product_host.composition.local_web_query import _optional, language_of
from alphalattice.control.product_host.composition.research_delivery import (
    company_names,
    filing_address,
)
from alphalattice.evidence.alternative_evidence.analysis.contracts import (
    CROAlternativeEvidencePackage,
)
from alphalattice.evidence.alternative_evidence.contracts import AlternativeEvidenceSnapshot
from alphalattice.evidence.alternative_evidence.documents.contracts import (
    AlternativeEvidenceDocumentSet,
    DocumentRejectionCode,
)
from alphalattice.evidence.alternative_evidence.publication.contracts import (
    AlternativeEvidenceAnalysisPublication,
)
from alphalattice.interface.local_application.person_report import Language
from alphalattice.interface.local_application.review_page import (
    Filing,
    ReviewReading,
    review_page,
    verdict_words,
)
from alphalattice.interface.local_application.web import LocalWebError
from alphalattice.investment.portfolio_strategy_lab.application.contracts import (
    HELD_WEIGHT_EPSILON,
)
from alphalattice.oversight.chief_risk_officer.decision.book_evidence import (
    BookSelector,
    holding_weights,
    qualify_span_handle,
)

if TYPE_CHECKING:
    from alphalattice.control.product_host.composition.committee import Floor
    from alphalattice.control.product_host.composition.evidence_review_application import (
        EvidenceReviewApplication,
    )
    from alphalattice.control.product_host.composition.portfolio_research_operations import (
        PortfolioResearchOperations,
    )
    from alphalattice.oversight.chief_risk_officer.decision.book_evidence import SealedBook
    from alphalattice.oversight.chief_risk_officer.publication.portfolio_review import (
        PortfolioReviewView,
    )

_NOT_ADMITTED: Final = frozenset(
    {
        DocumentRejectionCode.SOURCE_IDENTITY_INVALID,
        DocumentRejectionCode.CUTOFF_VIOLATION,
        DocumentRejectionCode.RIGHTS_UNAVAILABLE,
    }
)
"""The refusals of a filing that was read and may not stand behind this review."""


def read_workbench_review(
    operations: PortfolioResearchOperations, query: Mapping[str, list[str]]
) -> dict[str, object]:
    """The review pages' one read: the review named, its book's newest, or the latest day's."""
    fields = [field.name for field in dataclasses.fields(BookSelector)]
    if set(query) - {"review_publication_hash", "language", *fields}:
        raise LocalWebError("workbench.query_field_unknown")
    book = {name: value for name in fields if (value := _optional(query, name)) is not None}
    tasks = {name: UUID(value) for name, value in book.items() if name.endswith("_task_id")}
    selector = BookSelector(**(book | tasks)) if book else None
    named = _optional(query, "review_publication_hash")
    return workbench_review(operations, selector, named, language_of(query))


def workbench_review(
    operations: PortfolioResearchOperations,
    selector: BookSelector | None,
    publication_hash: str | None,
    language: Language,
) -> dict[str, object]:
    """What the review's two pages show: the review named, the newest of the book named, or with
    neither the review of the latest holding day.

    Args:
        operations: The Host's operations: its review application, goals, History and clock.
        selector: The book whose review is asked for.
        publication_hash: The exact review asked for.
        language: The language of the page's own words; an author's stay as written.

    Returns:
        The review's value (`review_page`) with its book, its publication and what has passed; or
        NOT_REVIEWED when no published review answers.

    Raises:
        PortfolioEvidenceReviewError: The review named is of another book than the one named.
    """
    application = operations.review
    with operations.dispatcher.serving_request():
        named = publication_hash or _newest(operations, selector)
        if named is None or application is None:
            asked = None if selector is None else selector.request_fields()
            return {"status": "NOT_REVIEWED", "selector": asked}
        now = operations.dispatcher.clock()
        view = application.review_publications.read(named)
        chosen = application._selector_for_dossier(view.dossier)
        if selector is not None and selector != chosen:  # it may name the book as frozen since
            asked_book = application._open_book(application.inputs(), selector)
            require_review_of_book(view.publication, asked_book)
        floor = _floor(operations, view)
        said = () if floor is None else tuple(str(m["id"]) for m in floor.messages)
        # its members' words are not read while a committee is open, nor is a verdict it owes
        decided = None if floor is None else committee.verdict(floor, now)
        key = ("review", named, said, decided is None)
        held = operations.todays.get(key)
        if held is None:

            def compose() -> dict[str, object]:
                book = application._open_book(application.inputs(), chosen)
                positions = book.update_positions
                closed = None if floor is None or decided is None else (floor, decided)
                names = company_names(operations.workspace_session.workspace)
                review = {
                    "publication": view.publication.model_dump(mode="json"),
                    "dossier": view.dossier.model_dump(mode="json"),
                    "recommendation": view.recommendation.model_dump(mode="json"),
                    "receipt": view.receipt.model_dump(mode="json"),
                }
                return {
                    "opens": None if positions is None else positions.schedule.entry_open_at,
                    "shown": review_page(
                        review, review_reading(application, view, book, closed, names)
                    ),
                }

            held = operations.readbacks.read(key, compose)
            operations.todays[key] = held
        shown = cast(dict[str, Any], held["shown"])
        opens = cast(datetime | None, held["opens"])
        return {
            "status": "REVIEW",
            "selector": chosen.request_fields(),
            "publication": named,
            "committee": None
            if floor is None
            else {
                "update_task_id": floor.opened["update_task_id"],
                "native_session_id": floor.opened["session"][1],
                "open": decided is None,
            },
            "entry_passed": opens is not None and opens <= now,
            "expired": view.recommendation.evidence_expires_at < now,
            **shown,
            "verdict": verdict_words(shown["verdict"], language),
        }


def _floor(operations: PortfolioResearchOperations, view: PortfolioReviewView) -> Floor | None:
    """The committee that sat on this review's exact positions, if one did."""
    subject = view.dossier.update_subject
    if subject is None:
        return None
    task, named = str(subject.update_task_id), subject.update_publication_hash
    return committee.published_floor(operations.goals.store, task, named)


def _newest(operations: PortfolioResearchOperations, selector: BookSelector | None) -> str | None:
    """The newest review of a book, or with none named the review of the latest holding day, as
    History lists them, the newest first."""
    listed = cast(
        list[dict[str, Any]], operations._research_history().listing(limit=None)["entries"]
    )
    reviews = [entry for entry in listed if entry["kind"] == "CRO_REVIEW"]
    if selector is not None:
        asked = selector.request_fields()
        reviews = [entry for entry in reviews if entry["book"] == asked]
    days = {
        entry["book"]["update_publication_hash"]: str(entry["positions_session"])
        for entry in listed
        if entry["kind"] == "CONTINUOUS_UPDATE" and entry["final_delivery"]
    }

    def day(entry: dict[str, Any]) -> str:
        return days.get((entry["book"] or {}).get("update_publication_hash"), "")

    newest = max(reviews, key=day, default=None)
    return None if newest is None else str(newest["review_publication_hash"])


def review_reading(
    application: EvidenceReviewApplication,
    view: PortfolioReviewView,
    book: SealedBook,
    closed: tuple[Floor, Mapping[str, Any]] | None,
    names: Mapping[str, str],
) -> ReviewReading:
    """What the review's own records, its book and its closed committee with what it decided say,
    as the pages' value takes it."""
    authority = application.inputs().listing_authority
    tickers = {} if authority is None else authority.ticker_by_listing
    return ReviewReading(
        weights={
            tickers.get(listing, listing): weight
            for listing, weight in holding_weights(book).items()
            if weight > HELD_WEIGHT_EPSILON
        },
        companies=names,
        filings=_filings(_sources(application, view.dossier.evidence_publication_hashes)),
        lines={
            issue: str(line["text"])
            for issue, line in application.risk_lines(view, whole=True).items()
        },
        stances={} if closed is None else committee.stances_on_holdings(closed[0]),
        outcome=None if closed is None else str(closed[1]["outcome"]),
    )


type _Source = tuple[
    str, AlternativeEvidenceSnapshot, AlternativeEvidenceDocumentSet, CROAlternativeEvidencePackage
]


def _sources(application: EvidenceReviewApplication, hashes: Iterable[str]) -> Iterator[_Source]:
    """Each analysis behind the review: its acquisition, its documents and its quoted passages.

    Each record proves its own identity as it loads; the analysis's whole lineage is proved where
    the review is published, exported or used again, never for a page.
    """
    store = application._require_evidence_publications().store
    for name in hashes:
        analysis = store.load("analysis-publications", name, AlternativeEvidenceAnalysisPublication)
        yield (
            name,
            store.load("snapshots", analysis.source_snapshot_hash, AlternativeEvidenceSnapshot),
            store.load("document-sets", analysis.document_set_hash, AlternativeEvidenceDocumentSet),
            store.load("cro-packages", analysis.cro_package_hash, CROAlternativeEvidencePackage),
        )


def _filings(sources: Iterable[_Source]) -> dict[str, list[Filing]]:
    """Each company's filings, the newest first: those the review read with the passages it quotes
    from them, then those it could not read and none of its analyses did."""
    read: dict[tuple[str, str], Filing] = {}
    unread: dict[tuple[str, str], Filing] = {}
    passages: dict[tuple[str, str], dict[str, str]] = {}
    address: dict[str, str] = {}
    for name, snapshot, documents, package in sources:
        acquired = () if snapshot.acquisition is None else snapshot.acquisition.documents
        address |= {filing.accession: filing_address(filing) for filing in acquired}
        for document in documents.documents:
            key = (document.entity_id, document.revision_label)
            filed = document.published_at.date().isoformat()
            read[key] = Filing(
                document.revision_label,
                document.document_type,
                filed,
                missing=document.missing_passages,
            )
        for span in package.verified_spans:
            handle = qualify_span_handle(span.span_handle, publication_hash=name)
            passages.setdefault((span.entity_id, span.revision_label), {})[handle] = span.excerpt
        cited = {c.semantic_handle.removeprefix("CIT-"): c for c in snapshot.citations}
        for refused in documents.rejections:
            source = cited.get(refused.semantic_handle.removeprefix("DOC-"))
            if source is None:
                continue
            unread[(refused.entity_id, source.revision)] = Filing(
                source.revision,
                source.document_type,
                None if source.published_at is None else source.published_at.date().isoformat(),
                unread=_refusal(refused.code),
            )
        for filing in acquired:
            if filing.outcome in {"DEFERRED", "FAILED"}:
                why = "size" if filing.outcome == "DEFERRED" else "fetched"
                missed = Filing(filing.accession, filing.form, unread=why)
                unread.setdefault((filing.entity_id, filing.accession), missed)
    found: dict[str, list[Filing]] = {}
    for key, filing in {**unread, **read}.items():
        entity, accession = key
        quoted = tuple(passages.get(key, {}).items())
        found.setdefault(entity, []).append(
            dataclasses.replace(filing, address=address.get(accession), passages=quoted)
        )
    for filings in found.values():
        filings.sort(key=lambda filing: (filing.filed or "", filing.accession), reverse=True)
    return dict(sorted(found.items()))


def _refusal(code: DocumentRejectionCode) -> str:
    """Why a filing was refused after it was fetched, as the page's words name it."""
    if code == DocumentRejectionCode.SIZE_LIMIT_EXCEEDED:
        return "size"
    return "admitted" if code in _NOT_ADMITTED else "text"
