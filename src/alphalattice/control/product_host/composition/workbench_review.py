"""Which published review the Workbench's review pages show, and what the Host reads for them."""

from __future__ import annotations

import dataclasses
from collections.abc import Iterable, Mapping
from datetime import datetime
from functools import partial
from typing import TYPE_CHECKING, Any, Final, cast
from uuid import UUID

from alphalattice.control.product_host.composition import committee
from alphalattice.control.product_host.composition.company_name_display import (
    company_names,
    page_companies,
)
from alphalattice.control.product_host.composition.evidence_review_delivery import (
    EvidenceReviewDelivery,
    require_review_of_book,
)
from alphalattice.control.product_host.composition.local_web_query import (
    _optional,
    language_of,
    named,
)
from alphalattice.control.product_host.composition.research_delivery import filing_address
from alphalattice.control.product_host.composition.work_notes import DayWord
from alphalattice.evidence.alternative_evidence.documents.contracts import DocumentRejectionCode
from alphalattice.evidence.alternative_evidence.publication.artifacts import (
    verified_evidence_records,
)
from alphalattice.interface.local_application.person_report import Language, read_to_words
from alphalattice.interface.local_application.review_page import (
    Filing,
    ReviewReading,
    review_page,
    review_says,
    watched_companies,
)
from alphalattice.interface.local_application.web import LocalWebError
from alphalattice.investment.portfolio_strategy_lab.application.contracts import (
    HELD_WEIGHT_EPSILON,
)
from alphalattice.oversight.chief_risk_officer.decision.book_evidence import (
    BookSelector,
    PortfolioEvidenceReviewError,
    holding_weights,
    qualify_span_handle,
)
from alphalattice.oversight.chief_risk_officer.decision.review_standing import review_lapsed

if TYPE_CHECKING:
    from alphalattice.control.product_host.composition.committee import Floor
    from alphalattice.control.product_host.composition.evidence_review_application import (
        EvidenceReviewApplication,
    )
    from alphalattice.control.product_host.composition.portfolio_operations_core import (
        _PortfolioOperationsCore,
    )
    from alphalattice.control.product_host.composition.published_day import (
        PublishedDay,
        ReadAnalysis,
    )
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
    operations: _PortfolioOperationsCore, query: Mapping[str, list[str]]
) -> dict[str, object]:
    """The review pages' one read: the review named, its book's newest, or the latest day's."""
    selector = _book_asked(query, "language")
    review = _optional(query, "review_publication_hash")
    return workbench_review(operations, selector, review, language_of(query))


def read_published_review(
    operations: _PortfolioOperationsCore, query: Mapping[str, list[str]]
) -> dict[str, object]:
    """A published review as the review page's lists read it: what its export says of it, from the
    records it was published with, each held against its own digest."""
    selector, review = _book_asked(query), named(query, "review_publication_hash")
    application = operations.review
    if application is None:
        raise ValueError("product_host.evidence_review_not_configured")
    with operations.dispatcher.serving_request(), verified_evidence_records():
        book = application.default_selector(selector)
        if book is None:
            raise PortfolioEvidenceReviewError("product_host.evidence_review_book_unselected")
        day = operations._published_day(book, every_record=True)
        return EvidenceReviewDelivery(application).published_read_view(day, review)[0]


def _book_asked(query: Mapping[str, list[str]], *others: str) -> BookSelector | None:
    """The book an address names, which may name its review and the `others` beside it."""
    fields = [field.name for field in dataclasses.fields(BookSelector)]
    if set(query) - {"review_publication_hash", *others, *fields}:
        raise LocalWebError("workbench.query_field_unknown")
    book = {name: value for name in fields if (value := _optional(query, name)) is not None}
    tasks = {name: UUID(value) for name, value in book.items() if name.endswith("_task_id")}
    return BookSelector(**(book | tasks)) if book else None


def frame_language(query: Mapping[str, list[str]]) -> Language | None:
    """The reader's language as a frame's own address names it, since a frame sends no header."""
    return language_of(query) if "language" in query else None


def workbench_review(
    operations: _PortfolioOperationsCore,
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
            require_review_of_book(view.publication, operations._published_day(selector).book)
        floor = _floor(operations, view)
        said = () if floor is None else tuple(str(m["id"]) for m in floor.messages)
        # its members' words are not read while a committee is open, nor is a verdict it owes
        decided = None if floor is None else committee.verdict(floor, now)
        key = ("review", named, said, decided is None)
        held = operations.todays.get(key)
        if held is None:
            closed = None if floor is None or decided is None else (floor, decided)
            compose = partial(_composed, operations, application, view, chosen, closed)
            held = operations.todays[key] = operations.readbacks.read(key, compose)
        shown = cast(dict[str, Any], held["shown"])
        if language == "zh":
            shown = _named_in_chinese(shown, application)
        opens = cast(datetime | None, held["opens"])
        passed = opens is not None and opens <= now
        reviewed = view.recommendation
        expired = review_lapsed(
            published_at=view.publication.published_at,
            evidence_expires_at=reviewed.evidence_expires_at,
        )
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
            "entry_passed": passed,
            "expired": expired,
            "read_to": read_to_words(reviewed.evidence_as_of, language),
            **{key: value for key, value in shown.items() if key not in {"watch", "verdict"}},
            "companies": watched_companies(shown, language),
            "says": review_says(
                shown,
                language,
                decided=floor is None or decided is not None,
                stale=expired and not passed,
            ),
        }


def reviewed_day(operations: _PortfolioOperationsCore, review: str) -> DayWord | None:
    """The word a day came to, as its published `review` and the committee on it say; None for a
    review of a book that is no day's."""
    application = operations.review
    if application is None:
        return None
    with operations.dispatcher.serving_request():
        view = application.review_publications.read(review)
        if view.dossier.update_subject is None:
            return None
        task = str(view.dossier.update_subject.update_task_id)
        floor = _floor(operations, view)
        decided = None
        if floor is not None:
            decided = committee.verdict(floor, operations.dispatcher.clock())
            if decided is None:
                return DayWord(task, None, datetime.fromisoformat(floor.opened["closes_at"]))
        chosen = application._selector_for_dossier(view.dossier)
        closed = None if floor is None or decided is None else (floor, decided)
        shown = _composed(operations, application, view, chosen, closed)["shown"]
        return DayWord(task, cast(dict[str, Any], shown)["verdict"])


def _composed(
    operations: _PortfolioOperationsCore,
    application: EvidenceReviewApplication,
    view: PortfolioReviewView,
    chosen: BookSelector,
    closed: tuple[Floor, Mapping[str, Any]] | None,
) -> dict[str, object]:
    """The pages' value of a review, its committee `closed` if one sat, and when its book opens."""
    day = operations._published_day(chosen)
    positions = day.book.update_positions
    names = company_names(operations.workspace_session.workspace, application.registry)
    review = {
        "publication": view.publication.model_dump(mode="json"),
        "dossier": view.dossier.model_dump(mode="json"),
        "recommendation": view.recommendation.model_dump(mode="json"),
        "receipt": view.receipt.model_dump(mode="json"),
    }
    return {
        "opens": None if positions is None else positions.schedule.entry_open_at,
        "shown": review_page(review, review_reading(application, view, day, closed, names)),
    }


def _named_in_chinese(
    shown: dict[str, Any], application: EvidenceReviewApplication
) -> dict[str, Any]:
    """The pages' value with each company by the name a Chinese reader knows it by."""
    holdings, risks = shown["holdings"], shown["risks"]
    names = {row["ticker"]: row["name"] for row in holdings}
    names |= {t: n for risk in risks for t, n in zip(risk["tickers"], risk["names"], strict=True)}
    names |= {row["ticker"]: row["name"] for row in shown["watch"]}
    authority = application.listing_authority
    listed = {} if authority is None else authority.ticker_by_listing
    rows = [
        {"listing_id": one, "name": ticker} for one, ticker in listed.items() if ticker in names
    ]
    names = page_companies(rows, application, names, "zh")
    return {
        **shown,
        "watch": [{**row, "name": names[row["ticker"]]} for row in shown["watch"]],
        "holdings": [{**row, "name": names[row["ticker"]]} for row in holdings],
        "risks": [{**risk, "names": [names[t] for t in risk["tickers"]]} for risk in risks],
    }


def _floor(operations: _PortfolioOperationsCore, view: PortfolioReviewView) -> Floor | None:
    """The committee that sat on this review's exact positions, if one did."""
    subject = view.dossier.update_subject
    if subject is None:
        return None
    task, named = str(subject.update_task_id), subject.update_publication_hash
    return committee.published_floor(operations.goals.store, task, named)


def _newest(operations: _PortfolioOperationsCore, selector: BookSelector | None) -> str | None:
    """The newest review of a book, or with none named the review of the latest holding day, as
    History lists them, the newest first; with strategies at work, of the account of the one that
    has run longest of those with a day. A record that could have been the one asked for and cannot
    be read refuses by its own code."""
    from .research_history import (  # lazy: with the History it reads
        at_work,
        lost_to,
        refuse_unread,
    )

    records = operations._research_history()
    listing = records.listing(limit=None)
    listed = cast(list[dict[str, Any]], listing["entries"])
    reviews = [entry for entry in listed if entry["kind"] == "CRO_REVIEW"]
    if selector is not None:
        asked = selector.request_fields()
        reviews = [entry for entry in reviews if entry["book"] == asked]
    updates = [e for e in listed if e["kind"] == "CONTINUOUS_UPDATE" and e["final_delivery"]]
    if selector is None and (running := at_work(operations, records)):
        accounts = {
            package: [
                e
                for e in updates
                if e["strategy_package_id"] == package
                and records.checkpoint(e["checkpoint_hash"]).history_hash == book.history_hash
            ]
            for package, book in running.items()
        }
        told = next((one for one, own in accounts.items() if own), None)
        updates = [] if told is None else accounts[told]
        asked_of = running if told is None else {told: running[told]}
        at = {one: book.history_hash for one, book in asked_of.items()}
        listing = lost_to(listing, at, records.checkpoint)
        theirs = {e["book"]["update_publication_hash"] for e in updates}
        reviews = [
            one for one in reviews if (one["book"] or {}).get("update_publication_hash") in theirs
        ]
    days = {e["book"]["update_publication_hash"]: str(e["positions_session"]) for e in updates}

    def day(entry: dict[str, Any]) -> str:
        return days.get((entry["book"] or {}).get("update_publication_hash"), "")

    newest = max(reviews, key=day, default=None)
    if selector is None:  # a later update that cannot be read may hold the latest day
        last = max(updates, key=lambda e: str(e["positions_session"]), default=None)
        refuse_unread(listing, "update", after=last and str(last["recorded_at"]))
    known = {(entry["book"] or {}).get("update_publication_hash") for entry in reviews}
    if newest is None or (
        selector is None and any(d > day(newest) for book, d in days.items() if book not in known)
    ):
        refuse_unread(listing, "review")
    return None if newest is None else str(newest["review_publication_hash"])


def review_reading(
    application: EvidenceReviewApplication,
    view: PortfolioReviewView,
    day: PublishedDay,
    closed: tuple[Floor, Mapping[str, Any]] | None,
    names: Mapping[str, str],
) -> ReviewReading:
    """What the review's own records, its day and its closed committee with what it decided say,
    as the pages' value takes it."""
    authority = application.inputs().listing_authority
    tickers = {} if authority is None else authority.ticker_by_listing
    return ReviewReading(
        weights={
            tickers.get(listing, listing): weight
            for listing, weight in holding_weights(day.book).items()
            if weight > HELD_WEIGHT_EPSILON
        },
        companies=names,
        filings=_filings(day.analyses(view)),
        lines={
            issue: str(line["text"])
            for issue, line in application.risk_lines(view, whole=True).items()
        },
        stances={} if closed is None else committee.stances_on_holdings(closed[0]),
        turns={} if closed is None else committee.turns_on_holdings(closed[0]),
        outcome=None if closed is None else str(closed[1]["outcome"]),
    )


def _filings(analyses: Iterable[ReadAnalysis]) -> dict[str, list[Filing]]:
    """Each company's filings, the newest first: those the review read with the passages it quotes
    from them, then those it could not read and none of its analyses did."""
    read: dict[tuple[str, str], Filing] = {}
    unread: dict[tuple[str, str], Filing] = {}
    passages: dict[tuple[str, str], dict[str, str]] = {}
    address: dict[str, str] = {}
    for analysis in analyses:
        name, records = analysis.publication.publication_hash, analysis.lineage
        snapshot, documents = records.snapshot, records.document_set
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
        for span in records.cro_package.verified_spans:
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
