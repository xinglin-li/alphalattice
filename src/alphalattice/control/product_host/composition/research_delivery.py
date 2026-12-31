"""Reference-selected research delivery; existing owners verify every constituent."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Callable, Collection, Mapping, Sequence, Set
from dataclasses import replace
from datetime import date, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, cast
from uuid import UUID

from pydantic_core import to_jsonable_python

from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.control.product_host.publication.goals import GoalStore
from alphalattice.control.product_host.research_authoring.comparison import (
    compare_experiment_reports,
)
from alphalattice.control.product_host.research_authoring.risk_reports import RiskReportLinks
from alphalattice.evidence.alternative_evidence.analysis.submissions import MAXIMUM_ISSUER_FINDINGS
from alphalattice.evidence.alternative_evidence.contracts import (
    AlternativeEvidenceDocumentAcquisition,
)
from alphalattice.evidence.alternative_evidence.publication.artifacts import (
    AlternativeEvidenceArtifactStore,
)
from alphalattice.evidence.alternative_evidence.runtime.reuse import SealedSelections
from alphalattice.interface.local_application.cli_contract import (
    BROWSER_LANGUAGE,
    REQUEST_LANGUAGE,
    worded,
)
from alphalattice.interface.local_application.evidence_cro import ending_weight_percentages
from alphalattice.interface.local_application.experiment_report import render_research_delivery
from alphalattice.interface.local_application.failure_codes import located_failure
from alphalattice.interface.local_application.message_catalog import catalog_words, language_of
from alphalattice.interface.local_application.person_report import (
    Language,
    Question,
    Reading,
    page_language,
)
from alphalattice.interface.local_application.portfolio_research import (
    PortfolioResearchOperationRequest,
)
from alphalattice.interface.local_application.strategy_page import strategy_name
from alphalattice.investment.portfolio_strategy_lab.policies.post_observed_authority import (
    FAST_REBOUND_COMPONENT_ID,
    TREND_CANDIDATE_COMPONENT_ID,
)
from alphalattice.investment.portfolio_strategy_lab.reporting.static import format_book_weight
from alphalattice.oversight.chief_risk_officer.decision.book_evidence import (
    BookSelector,
    qualify_finding_handle,
)
from alphalattice.oversight.chief_risk_officer.decision.review_standing import review_lapsed
from alphalattice.protocols.actor_execution.answers import AnswerProblem
from alphalattice.protocols.research_authoring.contracts import AuthoringError

from .committee import Floor, other_objections, ruled_messages
from .company_name_display import page_companies, position_names
from .evidence_review_application import EvidenceReviewApplication
from .evidence_review_delivery import EvidenceReviewDelivery
from .research_experiments import ResearchExperimentApplication
from .strategy_activation import position_basis

if TYPE_CHECKING:
    from alphalattice.investment.portfolio_strategy_lab.application.strategy_package import (
        FrozenStrategyPackage,
    )

    from .published_day import PublishedDay, ReadAnalysis


def export_research_delivery(
    *,
    workspace: Path,
    request: PortfolioResearchOperationRequest,
    experiments: ResearchExperimentApplication,
    review: EvidenceReviewApplication | None,
    caller: str,
) -> dict[str, object]:
    """Read-only composition: no implicit latest choice, publication, fit or Task."""
    if (
        request.task_id is None
        or request.portfolio_session is None
        or request.experiment_receipt_hash is None
    ):
        raise AuthoringError("research_delivery.subject_required")
    selector = BookSelector(
        experiment_task_id=request.task_id,
        experiment_receipt_hash=request.experiment_receipt_hash,
        portfolio_session=request.portfolio_session,
    )
    # Share only already verified values during this one export. The existing
    # review owner still asks for its reads in its original refusal-first order.
    opened: dict[tuple[UUID, str | None], dict[str, Any]] = {}

    def read(task_id: UUID, session: str | None = None) -> dict[str, Any]:
        if task_id == request.task_id and session is None:
            session = request.portfolio_session
        key = task_id, session
        if key not in opened:
            opened[key] = experiments.readback(task_id, session)
        return opened[key]

    review_export: dict[str, Any] | None = None
    if request.review_publication_hash is not None:
        if review is None:
            raise AuthoringError("research_delivery.review_runtime_unavailable")
        review_export = EvidenceReviewDelivery(replace(review, read_experiment=read)).export_review(
            selector, request.review_publication_hash
        )
        portfolio = cast(dict[str, Any], review_export["portfolio"])
    else:
        portfolio = read(request.task_id, request.portfolio_session)
    if portfolio.get("status") != "EXPERIMENT_PUBLISHED" or not portfolio.get("portfolio_source"):
        raise AuthoringError("research_delivery.completed_portfolio_required")
    if (
        portfolio["task_id"] != str(request.task_id)
        or portfolio["receipt"]["receipt_hash"] != request.experiment_receipt_hash
        or portfolio["position"]["session"] != request.portfolio_session
    ):
        raise AuthoringError("research_delivery.portfolio_subject_mismatch")

    source = portfolio["portfolio_source"]
    alpha = read(UUID(source["alpha_task_id"]))
    if (
        alpha.get("status") != "EXPERIMENT_PUBLISHED"
        or alpha["receipt"]["receipt_hash"] != source["alpha_receipt_hash"]
        or alpha["program"]["program_hash"] != source["alpha_program_hash"]
        or alpha["input_binding_hash"] != source["input_binding_hash"]
        or not any(
            v["candidate_id"] == source["candidate_id"] for v in alpha["result"]["candidates"]
        )
    ):
        raise AuthoringError("research_delivery.alpha_source_mismatch")
    alpha_source = alpha["alpha_source"]
    factor = read(UUID(alpha_source["factor_task_id"]))
    if (
        factor.get("status") != "EXPERIMENT_PUBLISHED"
        or factor["receipt"]["receipt_hash"] != alpha_source["factor_receipt_hash"]
        or factor["input_binding_hash"] != alpha_source["factor_binding"]["binding_hash"]
    ):
        raise AuthoringError("research_delivery.factor_source_mismatch")
    sections: dict[str, dict[str, Any]] = {
        "portfolio": {"status": "PRESENT", "value": portfolio},
        "alpha": {"status": "PRESENT", "value": alpha},
        "factor": {"status": "PRESENT", "value": factor},
        "foundation": {
            "status": "NOT_PUBLISHED",
            "detail": "No Foundation admission named by this Alpha source.",
        },
        "comparison": {"status": "NOT_SELECTED"},
        "risk": {
            "status": "NOT_SELECTED",
            "detail": "No linked Risk report selected; this is not zero risk.",
        },
        "evidence_cro": {
            "status": "NOT_SELECTED",
            "detail": "No review selected; this is not clearance.",
        },
    }
    foundation_hash = alpha_source.get("foundation_admission_hash")
    if foundation_hash is not None:
        foundation = experiments.operate(
            PortfolioResearchOperationRequest(
                operation="EXPERIMENT_FOUNDATION_READBACK",
                foundation_admission_hash=foundation_hash,
            ),
            caller=caller,
        )
        admission = cast(dict[str, Any], foundation["admission"])
        if (
            admission["factor_task_id"] != str(alpha_source["factor_task_id"])
            or admission["curation_receipt_hash"] != alpha_source["curation_receipt_hash"]
        ):
            raise AuthoringError("research_delivery.foundation_source_mismatch")
        sections["foundation"] = {"status": "PRESENT", "value": foundation}
    if request.left_task_id is not None and request.right_task_id is not None:
        if request.task_id not in {request.left_task_id, request.right_task_id}:
            raise AuthoringError("research_delivery.comparison_subject_mismatch")
        try:
            if request.left_task_id == request.right_task_id:
                raise AuthoringError("portfolio_research.comparison_requires_two_results")
            left = (
                portfolio
                if request.left_task_id == request.task_id
                else read(request.left_task_id, request.portfolio_session)
            )
            right = (
                portfolio
                if request.right_task_id == request.task_id
                else read(request.right_task_id, request.portfolio_session)
            )
            compared = compare_experiment_reports(left, right)
            sections["comparison"] = {"status": "PRESENT", "value": compared}
        except ValueError as error:
            if str(error) not in {
                "portfolio_research.comparison_requires_two_results",
                "portfolio_research.comparison_completed_books_required",
                "portfolio_research.comparison_input_or_support_mismatch",
                "portfolio_research.session_outside_report",
            }:
                raise
            sections["comparison"] = {
                "status": "INCOMPATIBLE",
                **located_failure(error, "research_delivery.comparison_incompatible"),
                "left_task_id": str(request.left_task_id),
                "right_task_id": str(request.right_task_id),
            }
    if request.risk_report_hash is not None:
        linked = RiskReportLinks(experiments.session.workspace, read).read_link(
            request.task_id, request.risk_report_hash
        )
        sections["risk"] = {
            "status": "PRESENT",
            "value": {key: value for key, value in linked.items() if key != "portfolio"},
            "selected_session_covered": request.portfolio_session
            in cast(dict[str, Any], linked["risk"])["risk_surface"]["formation_sessions"],
        }
    if review_export is not None:
        # The review's stated expiry: a carried reading's is its window's, and a
        # book read as several units has no one publication to read it from (Z1).
        reviewed = review_export["review"]
        sections["evidence_cro"] = {
            "status": "EXPIRED"
            if _lapsed(reviewed, reviewed["recommendation"])
            else "HISTORICAL_REVIEW",
            "value": {
                k: v
                for k, v in review_export.items()
                if k not in {"kind", "portfolio", "html", "export_hash"}
            },
            "source_kind": review_export["kind"],
            "source_export_hash": review_export["export_hash"],
        }
    _, allowed = request.field_contract(request.operation)
    selection = to_jsonable_python(
        {
            "operation": request.operation,
            **{
                name: getattr(request, name)
                for name in sorted(allowed)
                if getattr(request, name) is not None
            },
        }
    )
    snapshot: dict[str, object] = {
        "kind": "ResearchDeliveryExport",
        "status": "RESEARCH_DELIVERY_EXPORTED",
        "selection": selection,
        "input": {
            "research_input_id": portfolio["research_input_id"],
            "input_binding_hash": portfolio["input_binding_hash"],
            "panel_snapshot_hash": source["panel_snapshot_hash"],
            "outcome_snapshot_hash": source["outcome_snapshot_hash"],
            "universe_revision": source["universe_revision"],
        },
        "question": request.delivery_question,
        "question_status": "PROVIDED_FOR_THIS_DELIVERY_NOT_ORIGINAL_EXPERIMENT_INTENT"
        if request.delivery_question
        else "NOT_RECORDED",
        "sections": sections,
        "summary": {
            "portfolio_task_id": str(request.task_id),
            "portfolio_receipt_hash": request.experiment_receipt_hash,
            "portfolio_session": request.portfolio_session,
            "section_status": {name: value["status"] for name, value in sections.items()},
            "portfolio_result": portfolio["result"],
            "comparison_tasks": None
            if request.left_task_id is None
            else {
                "left": str(request.left_task_id),
                "right": str(request.right_task_id),
            },
            "risk_reference": None
            if sections["risk"]["status"] != "PRESENT"
            else {
                "selected_session_covered": sections["risk"]["selected_session_covered"],
                **(
                    {"report_window": sections["risk"]["value"]["link"]["report_window"]}
                    if sections["risk"]["value"]["link"].get("report_window")
                    else {}
                ),
                **{
                    key: sections["risk"]["value"]["link"][key]
                    for key in (
                        "link_hash",
                        "risk_formation_count",
                        "portfolio_formation_count",
                        "claim",
                    )
                },
            },
            "review": None
            if review_export is None
            else {
                "publication_hash": review_export["review"]["publication"]["publication_hash"],
                "route": review_export["review"]["recommendation"]["route"],
                "completeness": review_export["review"]["recommendation"]["review_state"],
                "coverage": review_export["review"]["dossier"]["coverage"],
            },
        },
        "commentary": [v.model_dump(mode="json") for v in request.delivery_commentary or ()],
        "commentary_provenance": {
            "submitted_by": caller,
            "attribution": "CALLER_SUPPLIED_NOT_VERIFIED_HOST_IDENTITIES",
        },
        "next_requests": {"reopen": selection},
        "claim": (
            "Verified historical research with separately attributed commentary. "
            "No winner, current advice, scientific approval or trade authority. "
            "Optional missing sections are not zero risk."
        ),
    }
    rendered = render_research_delivery(snapshot, workspace=workspace)
    body = {**snapshot, "html": rendered}
    return {**body, "export_hash": str(canonical_hash(body))}


EXITS_NAMED: Final = 10
"""How many exited positions a dated delivery's digest names; its count names them all."""


def _digest(readback: dict[str, Any], context: dict[str, Any] | None) -> dict[str, object]:
    """A dated delivery's digest, as the lead tells the person: the positions' summary (basis,
    count, held weight, top holdings), the exits, the entry and holding-end sessions, and the
    committee's verdict with its notes. Read from what the export carries, never recomputed."""
    positions = readback.get("summary") or {}
    schedule = readback.get("schedule") or {}
    exits = [row["name"] for row in readback.get("exit_rows") or ()]
    sessions = ("entry_session", "holding_end_session")
    verdict = (context or {}).get("verdict") or {}
    return {
        **positions,
        "exits_count": len(exits),
        "exits": exits[:EXITS_NAMED],
        **{key: schedule[key] for key in sessions if key in schedule},
        **(
            {"committee_verdict": {"outcome": verdict.get("outcome"), "notes": verdict.get("text")}}
            if verdict
            else {}
        ),
    }


def _review_coverage_digest(review_export: dict[str, Any] | None) -> dict[str, object]:
    """Name the exact selected review's read and accounted shares in the person's digest."""
    if review_export is None:
        return {}
    coverage = review_export["review"]["dossier"]["coverage"]
    reviewed, accounted = ending_weight_percentages(
        coverage["reviewed_ending_weight_coverage"],
        coverage.get("nothing_filed_ending_weight_coverage"),
        coverage.get("unreached_ending_weight_coverage"),
        percent=format_book_weight,
    )
    if accounted is None:
        return {}  # Older reviews name scope without a proved split.
    words = catalog_words()
    return {
        "review_coverage": {
            "reviewed_ending_weight": {
                "label": words["research_delivery.filings_reviewed"]["en"],
                "value": reviewed,
            },
            "accounted_ending_weight": {
                "label": words["research_delivery.read_or_checked"]["en"],
                "value": accounted,
            },
        }
    }


def score_names(package: FrozenStrategyPackage | None) -> dict[str, str]:
    """Each of a strategy's scores as the pages name it, by the alias a committee calls it: its
    components in their plan's order. A strategy's only score needs no name; one of several
    without is left out."""
    known = {TREND_CANDIDATE_COMPONENT_ID: "trend", FAST_REBOUND_COMPONENT_ID: "rebound"}
    parts = () if package is None else tuple(part.component_id for part in package.component_plan)
    alone = len(parts) == 1
    names = {f"C{n}": known.get(part, "") for n, part in enumerate(parts, 1)}
    return {alias: name for alias, name in names.items() if name or alone}


def committee_reading(floor: Floor | None) -> dict[str, Any]:
    """What the page needs of the committee beside its commentary (`Reading`): what each question
    asks about, the ruling that answers each message, and the objections no suggestion words.

    A ruling stays with the message it answers. A stance another member's challenge settled says
    what became of its point; any other says nothing, and so stands unanswered.
    """
    if floor is None:
        return {}
    held = {row["alias"]: row["name"] for row in floor.opened["holdings"]}
    answered = {m["reply_to"] for m in floor.messages if m["kind"] == "PERSON_ANSWER"}
    theirs = {m["reply_to"] for m in floor.messages if m["id"] in answered}
    rulings = {
        message: "ANSWERED" if message in theirs else outcome
        for message, outcome in ruled_messages(floor).items()
    }
    return {
        "questions": {
            p["alias"]: Question(p["kind"], tuple(held[t] for t in p["targets"] if t in held))
            for p in floor.opened["tension_points"]
        },
        "rulings": rulings,
        "objections": [
            {**item, "point_ruling": rulings[item["settled_by"]]} if "settled_by" in item else item
            for item in other_objections(floor)
        ],
    }


def filing_address(filing: AlternativeEvidenceDocumentAcquisition) -> str:
    """A filing's official address, from the CIK and document its acquisition recorded."""
    accession = filing.accession.replace("-", "")
    return (
        f"https://www.sec.gov/Archives/edgar/data/{int(filing.cik)}/{accession}/"
        f"{filing.document_name}"
    )


def _filing_addresses(
    analyses: Sequence[ReadAnalysis],
) -> dict[str, str]:
    """Each filing's official address by its accession, as the review's own acquisitions record
    its CIK and document; a filing no acquisition names has none."""
    return {
        filing.accession: filing_address(filing)
        for analysis in analyses
        if (acquired := analysis.lineage.snapshot.acquisition) is not None
        for filing in acquired.documents
    }


def _capped_finding_counts(
    dropped: Sequence[AnswerProblem], *, entity_ids: Set[str]
) -> dict[str, int]:
    """Recover the issuer cap counts from the names retained in a sealed analyst receipt."""
    counts = {}
    for problem in dropped:
        match = re.fullmatch(
            rf"([^:]+): (\d+) finding\(s\) past the {MAXIMUM_ISSUER_FINDINGS} an "
            r"issuer the Host reads \(item\(s\) ([0-9, ]+)\)\.",
            problem.text,
        )
        if problem.item is None and match and match[1] in entity_ids:
            count = int(match[2])
            if count == len(match[3].split(", ")):
                counts[match[1]] = count
    return counts


def _issuer_evidence(
    analyses: Sequence[ReadAnalysis],
    children: Sequence[Mapping[str, Any]],
    artifacts: AlternativeEvidenceArtifactStore,
) -> tuple[dict[str, float], dict[str, int], dict[str, str]]:
    """Project delivered text for each unit's issuers and provenance for its earlier findings."""
    selected = {child["analysis_publication_hash"]: child for child in children}
    sizes: dict[str, dict[str, int]] = defaultdict(dict)
    ranges: dict[str, list[tuple[int, int]]] = defaultdict(list)
    omitted: dict[str, int] = defaultdict(int)
    carried: dict[str, str] = {}
    unrecorded: set[str] = set()
    for analysis in analyses:
        lineage = analysis.lineage
        publication_hash = analysis.publication.publication_hash
        child = selected.get(publication_hash)
        documents = lineage.document_set.documents
        names = (
            {document.entity_id for document in documents}
            if child is None
            else set(child["ordered_entity_ids"])
        )
        if child is not None and child.get("read_as_of"):
            carried.update(
                (
                    qualify_finding_handle(
                        finding.finding_handle, publication_hash=publication_hash
                    ),
                    child["unit_id"],
                )
                for finding in lineage.brief.findings
            )
        if names:
            # Exact readback uses the receipt's committed span set without a selection lookup.
            receipt = lineage.access_receipt
            spans = SealedSelections(
                artifacts,
                selection_policy_hash=analysis.publication.analysis_policy_hash,
                program_hash=receipt.query_program_hash,
            ).spans_of(receipt)
            if spans is None:
                unrecorded.update(names)
            else:
                for document in documents:
                    if document.entity_id in names:
                        sizes[document.entity_id][document.semantic_handle] = (
                            document.character_count
                        )
                for span in spans:
                    if span.entity_id in names and span.table_view is None:
                        ranges[span.document_handle].append(
                            (span.character_start, span.character_end)
                        )
        for issuer, count in _capped_finding_counts(
            lineage.analyst_receipt.dropped, entity_ids=names
        ).items():
            omitted[issuer] += count
    measured = {}
    for issuer, document_sizes in sizes.items():
        if issuer in unrecorded:
            continue
        covered = 0
        for handle, size in document_sizes.items():
            end = 0
            for start, stop in sorted(ranges[handle]):
                covered += max(0, min(size, stop) - max(start, end))
                end = max(end, stop)
        measured[issuer] = covered / sum(document_sizes.values())
    return measured, dict(omitted), carried


def _lapsed(review: Mapping[str, Any], read: Mapping[str, Any]) -> bool:
    """Whether what an exported review `read`, all of it or one earlier reading, had run out when
    the review was published (`review_lapsed`)."""
    return review_lapsed(
        published_at=datetime.fromisoformat(review["publication"]["published_at"]),
        evidence_expires_at=datetime.fromisoformat(read["evidence_expires_at"]),
    )


def _reading(
    readback: Mapping[str, Any],
    review: EvidenceReviewApplication | None,
    review_export: dict[str, Any] | None,
    analyses: Sequence[ReadAnalysis],
    floor: Floor | None,
    companies: Mapping[str, str],
    scores: Mapping[str, str],
    before: Mapping[str, str],
    carried: Collection[str],
) -> Reading:
    """What a date's page is read with, beside its language: the recorded company names, the
    shares before, the committee's questions and rulings, each cited filing's address, and
    whether its entry is past or its review had lapsed when it was published."""
    opened = datetime.fromisoformat(readback["schedule"]["entry_open_at"])
    late = position_basis("CONDITIONAL_ESTIMATE", opened, opened)  # its words once the entry opens
    reading = Reading(
        companies=companies,
        scores=scores,
        before=before,
        carried=carried,
        open_passed=any(row["basis"] == late for row in readback.get("position_rows") or ()),
        filings=_filing_addresses(analyses),
        **committee_reading(floor),
    )
    if review is None or review_export is None:
        return reading
    current = review_export["review"]
    children = current["dossier"].get("evidence_children", ())
    passage_share, findings_left_out, carried_findings = _issuer_evidence(
        analyses, children, review.artifacts
    )
    return replace(
        reading,
        passage_share=passage_share,
        findings_left_out=findings_left_out,
        carried_findings=carried_findings,
        expired=_lapsed(current, current["recommendation"]),
        expired_children=frozenset(
            child["unit_id"]
            for child in children
            if child.get("read_as_of") and _lapsed(current, child)
        ),
    )


def _formed(readback: Mapping[str, Any]) -> dict[str, Any]:
    """The session a date's positions were formed on, and what they sold and hold."""
    return {
        "session": date.fromisoformat(readback["schedule"]["formation_session"]),
        "sold": {row["name"] for row in readback.get("exit_rows") or ()},
        "held": {row["name"] for row in readback.get("position_rows") or ()},
    }


def export_update_delivery(*, workspace: Path, **parts: Any) -> dict[str, object]:
    """A date's published positions as the delivery: what `update_delivery` composes, drawn whole
    as its page, framed by the workspace's purpose, and bound by its hash. The page as the
    Workbench's viewer reads it stands beside them (`presentation`) where it is another: our own
    words in the viewer's language with the companies as it names them, and every author's as they
    were written."""
    snapshot, reading = update_delivery(**parts)
    body = {**snapshot, "html": render_research_delivery(snapshot, reading, workspace=workspace)}
    answer = {**body, "export_hash": str(canonical_hash(body))}
    shown = _shown(reading, parts)
    if shown != reading:
        page = render_research_delivery(snapshot, shown, workspace=workspace)
        rows = position_names(parts["readback"])
        companies = {
            row["listing_id"]: shown.companies.get(row["name"], row["name"]) for row in rows
        }
        answer["presentation"] = {"html": page, "companies": companies}
    return answer


def delivery_page(*, workspace: Path, reader: Language | None = None, **parts: Any) -> str:
    """The page an export of the same date gives its reader, alone."""
    snapshot, reading = update_delivery(**parts)
    return render_research_delivery(snapshot, _shown(reading, parts, reader), workspace=workspace)


def _shown(reading: Reading, parts: Mapping[str, Any], reader: Language | None = None) -> Reading:
    """A reading as its `reader` reads it, the Workbench's viewer where none is named, each company
    by its name in that language."""
    language = reader or BROWSER_LANGUAGE.get() or reading.language
    rows = [*position_names(parts["readback"]), *reading.put_off]
    names = page_companies(rows, parts["review"], reading.companies, language)
    called = parts.get("strategy") or _package_name(parts["readback"], language)
    return replace(reading, companies=names, language=language, strategy=called)


def _index(
    readback: Mapping[str, Any],
    read: Callable[[date, Collection[str]], list[dict[str, Any]]],
) -> list[dict[str, Any]]:
    """The index's own changes that concern that day, with what the day sold for them."""
    exits = {str(row["name"]) for row in readback.get("exit_rows") or ()}
    return read(date.fromisoformat(str(readback["schedule"]["formation_session"])), exits)


def update_delivery(
    *,
    request: PortfolioResearchOperationRequest,
    readback: dict[str, Any],
    review: EvidenceReviewApplication | None,
    committee: list[dict[str, str]] | None,
    data_decisions: dict[str, Any] | None = None,
    read_data_decisions: Callable[..., dict[str, Any] | None] | None = None,
    read_left_out: Callable[..., list[dict[str, Any]]] | None = None,
    read_index: Callable[[date, Collection[str]], list[dict[str, Any]]] | None = None,
    goal_store: GoalStore | None = None,
    floor: Floor | None = None,
    companies: Mapping[str, str] | None = None,
    scores: Mapping[str, str] | None = None,
    before: Mapping[str, str] | None = None,
    carried: Collection[str] = (),
    put_off: Sequence[Mapping[str, Any]] = (),
    read_update: Callable[[UUID, str], dict[str, object]] | None = None,
    day: PublishedDay | None = None,
    strategy: str | None = None,
) -> tuple[dict[str, object], Reading]:
    """A date's published positions, and what its page is read with.

    Its publication, the exact review it names and, once the committee closed, its floor as the
    commentary, which the Host accepted; beside them, the companies a data fault kept from being
    chosen, and in its record the data issues the Host's rule decided.
    Its page speaks the person's language (`GoalStore.persons_words`), else the one most of its
    short lines are written in, else the command's, and names each holding by its recorded name
    (`companies`) beside its share before (`before`), and each score by its own (`scores`), with
    the companies the entry before could not buy (`put_off`); its strategy is called by the name
    its file gives it (`strategy`), or by its package's. A page gives the `day` it opened,
    whose review is read as it was published; an export gives none, and its review and analyses are
    proved whole.
    """
    goal_id: object = (readback.get("committee_context") or {}).get("goal_id")
    # The day's own ledger, where the person's schedule ran it: read once, for its decisions and
    # its notices.
    asked = cast(UUID, request.update_task_id)
    ledger = () if goal_store is None else goal_store.attributed(asked)
    if read_data_decisions is not None:
        records: dict[str, tuple[dict[str, object], ...]] = {}
        if floor is None:
            assert goal_store is not None
            owner = goal_store.listing(
                limit=1, cursor=None, task_id=request.update_task_id, records=records
            ).get("current_goal")
            goal_id = cast(dict[str, object], owner or {}).get("goal_id")
            entries = records.get(str(goal_id), ())
        else:
            entries = floor.rules
        ruled = GoalStore.ruled(str(request.update_task_id), (*entries, *ledger))
        data_decisions = read_data_decisions(**ruled._asdict()) if any(ruled) else None
    publication = readback.get("publication")
    if not isinstance(publication, dict) or request.update_publication_hash not in (
        publication["content_hash"],
        publication.get("publication_hash"),
    ):
        raise AuthoringError("research_delivery.update_subject_mismatch")
    subject = {  # bound by either name, exported under the one its reviews name it by
        "update_task_id": str(request.update_task_id),
        "update_publication_hash": publication.get("publication_hash")
        or publication["content_hash"],
        "position_basis": request.position_basis,
    }
    context = readback.get("committee_context")
    if (
        request.position_basis is None
        or readback.get("review_selector") != subject
        or (context and context.get("review_selector") != subject)
    ):
        raise AuthoringError("research_delivery.update_subject_mismatch")
    # As that day's admission recorded them, so no later setting moves the seal.
    notices = GoalStore.schedule_notices(ledger, str(publication["observed_through"]))
    selection: dict[str, object] = {
        "operation": "EXPERIMENT_DELIVERY_EXPORT",
        **subject,
    }
    review_export: dict[str, Any] | None = None
    analyses: Sequence[ReadAnalysis] = ()
    if request.review_publication_hash is not None:
        if review is None:
            raise AuthoringError("research_delivery.review_runtime_unavailable")
        delivery = EvidenceReviewDelivery(review)
        if day is not None:
            review_export, _published, analyses = delivery.published_read_view(
                day, request.review_publication_hash
            )
        else:
            review_export, _view, analyses = delivery.verified_read_view(
                BookSelector(
                    update_task_id=request.update_task_id,
                    update_publication_hash=str(subject["update_publication_hash"]),
                    position_basis=request.position_basis,
                ),
                request.review_publication_hash,
                read_update=read_update,
            )
        selection["review_publication_hash"] = request.review_publication_hash
    evidence: dict[str, Any] = {"status": "PRESENT" if review_export else "NOT_SELECTED"}
    if review_export:
        evidence["value"] = review_export
    left_out = [] if read_left_out is None else read_left_out(names=companies, **_formed(readback))
    index = [] if read_index is None else _index(readback, read_index)
    snapshot: dict[str, object] = {
        "kind": "ResearchDeliveryExport",
        "status": "RESEARCH_DELIVERY_EXPORTED",
        "selection": selection,
        "input": {"strategy_package_id": readback.get("strategy_package_id"), **selection},
        "question": request.delivery_question,
        "question_status": "PROVIDED_FOR_THIS_DELIVERY_NOT_ORIGINAL_EXPERIMENT_INTENT"
        if request.delivery_question
        else "NOT_RECORDED",
        "sections": {
            "positions": {
                "status": "PRESENT",
                "value": {
                    "html": readback.get("html"),
                    "basis": request.position_basis,
                    **{
                        k: readback[k]
                        for k in (
                            "position_rows",
                            "exit_rows",
                            "provisional_data",
                            "schedule",
                            "date_risk",
                        )
                        if k in readback
                    },
                },
            },
            "evidence_cro": evidence,
        },
        "summary": {
            "section_status": {"positions": "PRESENT", "evidence_cro": evidence["status"]},
            **_digest(readback, context),
            **_review_coverage_digest(review_export),
        },
        "commentary": committee or [],
        **({"committee_context": context} if context else {}),
        **({"left_out": left_out} if left_out else {}),
        **({"index_changes": index} if index else {}),
        **({"data_decisions": data_decisions} if data_decisions else {}),
        **(
            {
                "schedule_notices": {
                    name: {"words": str(worded(f"report.{name}")).format(**slots), **slots}
                    for name, slots in notices.items()
                }
            }
            if notices
            else {}
        ),
        "commentary_provenance": {"submitted_by": "HOST", "attribution": "COMMITTEE_FLOOR"},
        "next_requests": {"reopen": selection},
        "claim": (
            "Research positions for a date, with the committee's attributed commentary. No "
            "orders, current advice, scientific approval or trade authority."
        ),
    }
    said = None
    if goal_store is not None:
        said = goal_store.persons_words(None if goal_id is None else UUID(str(goal_id)))
    closed = floor if committee is not None else None  # an open floor disputes nothing yet
    reading = _reading(
        readback,
        review,
        review_export,
        analyses,
        closed,
        companies or {},
        scores or {},
        before or {},
        carried,
    )
    language = (
        language_of(said)
        if said
        else page_language(snapshot, reading.objections, REQUEST_LANGUAGE.get())
    )
    called = strategy or _package_name(readback, language)
    return snapshot, replace(reading, language=language, put_off=put_off, strategy=called)


def _package_name(readback: Mapping[str, Any], language: Language) -> str:
    package = readback.get("strategy_package_id")
    return strategy_name(str(package), language) if package else ""
