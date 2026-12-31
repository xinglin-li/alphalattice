"""The production route: one sealed book, refreshed evidence, one review.

Open the selected sealed book with its admitted listing and issuer authority,
derive and refresh Evidence, reopen a current publication, then compile the
dossier. Resolve exact CRO reuse before creating actors; otherwise admit its
three-stage Task. All Tasks use the existing dispatcher and retained authority.
"""

from __future__ import annotations

import logging
import math
import re
import threading
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager, nullcontext, suppress
from contextvars import ContextVar
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, datetime, timedelta
from functools import cache, partial
from pathlib import Path
from typing import Any, Final, Literal, Self, cast
from uuid import UUID

from pydantic import Field, TypeAdapter, ValidationError, model_validator

from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.capabilities.domain_contracts.sealing import validate_hash_compatible
from alphalattice.capabilities.domain_contracts.spans import span
from alphalattice.control.product_host.composition.answer_turns import (
    ANSWER_FILING,
    ANSWER_PLACING,
)
from alphalattice.control.product_host.composition.application_session import (
    WorkspaceApplicationSession,
)
from alphalattice.control.product_host.composition.evidence_review_resume import (
    CURRENT_WITHIN,
    answered_units,
    current_answers,
    preparation_in_flight,
    preview_binding,
    preview_units,
    resumable_preparation,
    resume_offers,
    resumed,
    review_run,
    same_preparation,
    unanswered,
    units_short_of_sources,
)
from alphalattice.control.product_host.composition.evidence_source_ways import (
    ISSUERS_SHORT,
    PACKAGE_RULE,
    SOURCE_MISSING,
    adapter_absent,
    documents_absent,
    evidence_setup,
    found_quiet,
    install_offer,
    install_stop,
    prerequisites_missing,
    quiet_install,
    short_source_action,
    source_ways,
    stopped_quiet,
)
from alphalattice.control.product_host.composition.evidence_source_ways import (
    offered_installs as source_offered_installs,
)
from alphalattice.control.product_host.composition.evidence_tryout import (
    TryoutEvidenceScope,
    TryoutSelector,
    tryout_coverage_run,
    tryout_scope,
)
from alphalattice.control.product_host.composition.plain_refusals import refused
from alphalattice.control.product_host.composition.task_kinds import (
    EVIDENCE_REVIEW_RUNTIME_FILE,
)
from alphalattice.control.product_host.storage.inventory import storage_capacity_scope
from alphalattice.control.task_control.contracts import (
    ResearchGoal,
    ResearchPlan,
    TaskInputEnvelope,
    TaskLifecycle,
    TaskRecord,
    TaskReplan,
    TaskSafeProjection,
    failure_code_from,
)
from alphalattice.control.task_control.registry import TaskNotFoundError
from alphalattice.control.task_control.runner import TaskControlRunner
from alphalattice.control.workspace_runtime.network_access import NetworkAccess, network_access
from alphalattice.evidence.alternative_evidence.analysis.contracts import (
    AlternativeEvidenceResearchObligation,
    AlternativeEvidenceRetrievalAccessReceipt,
)
from alphalattice.evidence.alternative_evidence.analysis.disclosures import (
    compare_typed_disclosures,
)
from alphalattice.evidence.alternative_evidence.analysis.packet import (
    AlternativeEvidencePacket,
    reading_remainders,
    routed_pending_work,
)
from alphalattice.evidence.alternative_evidence.analysis.submissions import (
    left_out_words,
)
from alphalattice.evidence.alternative_evidence.contracts import (
    ADMITTED_DOCUMENT_CAPACITY,
    AlternativeEvidenceAdmission,
    AlternativeEvidenceContract,
    AlternativeEvidenceMode,
    AlternativeEvidenceReadFiling,
    AlternativeEvidenceRequest,
    SecIssuerRegistrySnapshot,
    matter_selection_retired,
    seal_contract,
)
from alphalattice.evidence.alternative_evidence.publication.analysis import (
    AlternativeEvidenceAnalysisPublicationService,
    AlternativeEvidenceAnalysisPublicationView,
)
from alphalattice.evidence.alternative_evidence.publication.artifacts import (
    AlternativeEvidenceArtifactStore,
    verified_evidence_records,
)
from alphalattice.evidence.alternative_evidence.publication.contracts import (
    AlternativeEvidenceAnalysisPublication,
)
from alphalattice.evidence.alternative_evidence.runtime.coverage import (
    COVERAGE_RUN_PURPOSE,
    UNIT_LIMIT,
    AlternativeEvidenceCoverageRun,
    LogicalSourceCounts,
    coverage_intent_hash,
    coverage_unit_ids,
    coverage_units,
)
from alphalattice.evidence.alternative_evidence.runtime.policy import (
    RETIRED_SELECTION_EXPLANATION,
    AdmittedEvidencePolicy,
)
from alphalattice.evidence.alternative_evidence.runtime.reuse import (
    ANALYSIS_PUBLICATION_CATEGORY,
    BriefedReadings,
    RecordDays,
    analysis_records,
    analysis_records_newest_first,
    briefed_filed,
    briefed_hold,
)
from alphalattice.evidence.alternative_evidence.runtime.task_adapter import (
    INPUT_SCHEMA_ID as EVIDENCE_INPUT_SCHEMA_ID,
)
from alphalattice.evidence.alternative_evidence.runtime.task_adapter import (
    AlternativeEvidenceDocumentTaskAdapter,
    EvidenceContinuation,
    SubmittedEvidenceAnalysis,
    alternative_evidence_document_task_contract,
    coverage_run_task_contract,
)
from alphalattice.evidence.alternative_evidence.sources.admission import (
    OfficialSourceAdmission,
    acquisition_scope,
    evidence_source_consent,
    official_source_state,
)
from alphalattice.evidence.alternative_evidence.sources.sec_edgar import SecEdgarSource
from alphalattice.interface.local_application.cli_contract import (
    refusal_words,
    task_exit_words,
    worded,
)
from alphalattice.interface.local_application.dispatcher import (
    CommandAdmission,
    CommandSubmission,
    LocalBackgroundDispatcher,
)
from alphalattice.interface.local_application.evidence_cro import (
    AMBIGUOUS_EXPLANATION,
    REFRESH_EXPLANATION,
    EvidenceCroBook,
    EvidenceSelectionLabel,
    book_projection,
    largest_holdings,
)
from alphalattice.interface.local_application.failure_codes import public_failure
from alphalattice.interface.local_application.report_lines import short_line
from alphalattice.investment.portfolio_strategy_lab.application.advancement_task import (
    ADVANCEMENT_TASK_KIND,
)
from alphalattice.investment.portfolio_strategy_lab.application.finalization import (
    ValidatedPortfolioHandoff,
)
from alphalattice.investment.portfolio_strategy_lab.application.strategy_package import (
    FrozenStrategyPackage,
)
from alphalattice.investment.portfolio_strategy_lab.publication.finalization_ledger import (
    PortfolioFinalizationStore,
)
from alphalattice.investment.portfolio_strategy_lab.publication.portfolio_ledger import (
    PortfolioLedgerStore,
)
from alphalattice.kernel.clock import utc_now
from alphalattice.kernel.config import AGENT_HOSTS
from alphalattice.kernel.identity import BLAKE3_PATTERN
from alphalattice.oversight.chief_risk_officer.decision.book_evidence import (
    BookSelector,
    CarriedReading,
    PortfolioEvidenceReviewError,
    PortfolioEvidenceReviewInputs,
    SealedBook,
    assessment_schema_hash,
    book_listing_count,
    carried_reading_admitted,
    compile_portfolio_coverage_dossier,
    compile_portfolio_review_dossier,
    compile_portfolio_scope,
    finding_dispositions,
    open_sealed_book,
    portfolio_review_key_payload,
    project_coverage_run,
    project_unit_obligation,
    review_book_key,
    typed_disclosure_records,
)
from alphalattice.oversight.chief_risk_officer.decision.portfolio_review import (
    OpenIssueState,
    PortfolioReviewAnswer,
    PortfolioReviewDossier,
    PortfolioReviewPublication,
    PortfolioReviewReceipt,
    finding_aliases,
    open_issue_aliases,
    review_basis,
)
from alphalattice.oversight.chief_risk_officer.decision.submissions import (
    CROHostPolicyBinding,
    accepted_review_answer,
    build_portfolio_review_policy_binding,
    screen_review_answer,
    seal_portfolio_review,
)
from alphalattice.oversight.chief_risk_officer.decision.views import (
    CarriedIssueRead,
    dossier_book_date,
)
from alphalattice.oversight.chief_risk_officer.portfolio_evidence.contracts import (
    AdmittedEvidenceSelection,
    AdmittedListingTickerAuthority,
    PortfolioExperimentReviewSubject,
    PortfolioExposureProjection,
    PortfolioIssuerScope,
    PortfolioUpdateReviewSubject,
    book_key,
    seal_portfolio_evidence_contract,
)
from alphalattice.oversight.chief_risk_officer.portfolio_evidence.coverage.selections import (
    SELECTIONS_CATEGORY,
    recorded_selections,
)
from alphalattice.oversight.chief_risk_officer.publication.portfolio_review import (
    PortfolioReviewPublicationService,
    PortfolioReviewView,
)
from alphalattice.oversight.chief_risk_officer.runtime.portfolio_review_task import (
    INPUT_SCHEMA_ID as CRO_INPUT_SCHEMA_ID,
)
from alphalattice.oversight.chief_risk_officer.runtime.portfolio_review_task import (
    CarriedPortfolioReviewActor,
    PortfolioReviewActor,
    PortfolioReviewTaskAdapter,
    PortfolioReviewTaskResources,
    SubmittedPortfolioReviewActor,
    portfolio_review_task_contract,
    record_reviewed_book,
)
from alphalattice.protocols.actor_execution import ActorKind
from alphalattice.protocols.actor_execution.answers import (
    AgentAnswerRecord,
    AgentRun,
    AnswerProblem,
    AnswerVerdict,
    ScreenedAnswer,
    answer_digest,
    answer_slot,
    answer_verdict,
    answer_view,
    screen_specialist_answer,
    take_risk_lines,
)
from alphalattice.protocols.actor_execution.bundles import BUNDLE_CATEGORY as BUNDLE_CATEGORY
from alphalattice.protocols.actor_execution.bundles import AgentBundleRecord

EVIDENCE_REFRESH_COMMAND = "alternative_evidence.scoped_refresh"
CRO_REVIEW_COMMAND = "chief_risk_officer.portfolio_review"


_SEC_CONSENT_REQUIRED = "evidence_review.explicit_sec_network_consent_required"
_CONSENT_TO_GIVE = frozenset({_SEC_CONSENT_REQUIRED, "evidence_review.network_disabled"})
"""Admission refusals the source ways already state: the consent to give, the network to open."""


_INSTALLED_AUTHORITY = (
    "artifacts",
    "evidence_publications",
    "review_publications",
    "registry",
    "listing_authority",
    "handoff",
    "evidence_task_adapter",
    "evidence_policy",
    "recorded_policy",
    "review_actor",
    "model_authority_admitted",
    "selected_analysis_publication_hash",
    "official_source",
)
"""What an installed package gives the review (`adopt`); its runtime state is its own."""


DOSSIER_STANDINGS = frozenset({"REFUSED_EVIDENCE_CUTOFFS_DIFFER", "REFUSED_DOSSIER_INVALID"})
"""A dossier the book's current analyses cannot make: a refusal at every read on the review
route, and at the book's readback its standing, never a failed read."""


CARRIED_LISTINGS: ContextVar[frozenset[str] | None] = ContextVar("carried_listings", default=None)
"""The listings an earlier pass of this review read, while its later pass prepares: set by the
first use's road at its date (`evidence_road`); an issuer then reuses its reads only as
`_source_counts` allows."""


def _stamp(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _cutoffs_differ(
    chosen: BookSelector,
    children: list[
        tuple[
            str, AlternativeEvidenceResearchObligation, AlternativeEvidenceAnalysisPublicationView
        ]
    ],
    carried: tuple[CarriedReading, ...],
) -> ReviewOutcome | None:
    """The refusal of units read at different cutoffs, said before the dossier refuses.

    A dossier reads as of its children's earliest cutoff, and every citation must be available
    by then: late evidence is never admitted as early. Units prepared at different cutoffs -- two
    recorded packages installed one after the other, each for its own unit -- can cite sources
    that became available after the earliest, and then cannot be reviewed together. Said with
    the cutoff, the units at it, how many citations of which units post-date it and the earliest
    of their dates, and the way on: one preparation at one cutoff (official acquisition).

    Args:
        chosen: The book.
        children: Each unit's id, obligation and current analysis.
        carried: The earlier readings the review carries, each at its own cutoff.

    Returns:
        The refusal; None when every unit's citations stand at or before the earliest cutoff.
    """
    cutoffs = {unit: evidence.lineage.request.evidence_as_of for unit, _q, evidence in children}
    cutoffs |= {f"c{index:02d}": value.as_of for index, value in enumerate(carried, start=1)}
    if not cutoffs:
        return None
    cutoff = min(cutoffs.values())
    late = {
        unit: [
            span.available_at
            for span in evidence.lineage.cro_package.verified_spans
            if span.available_at > cutoff
        ]
        for unit, _obligation, evidence in children
    }
    late = {unit: dates for unit, dates in late.items() if dates}
    if not late:
        return None
    count = sum(len(dates) for dates in late.values())
    earliest = min(date for dates in late.values() for date in dates)
    at_cutoff = sorted(unit for unit, value in cutoffs.items() if value == cutoff)
    citations = "citation" if count == 1 else "citations"
    units = "unit" if len(late) == 1 else "units"
    return ReviewOutcome(
        disposition="REFUSED_EVIDENCE_CUTOFFS_DIFFER",
        failure_code=(
            f"chief_risk_officer.dossier_cutoff_invalid:{count} {citations} of {len(late)} "
            f"{units} after the cutoff {_stamp(cutoff)}, the earliest {_stamp(earliest)}"
        ),
        detail=(
            "This book's current analyses were prepared at different cutoffs, and a review reads "
            f"the book as of one, the earliest, {_stamp(cutoff)} ({', '.join(at_cutoff)}): "
            f"{count} {citations} of {', '.join(sorted(late))} became available after it, the "
            f"earliest at {_stamp(earliest)}. Late evidence is never admitted as early, so these "
            "analyses cannot be reviewed together. Official SEC acquisition, with the person's "
            "consent, prepares every unit at one cutoff (the preview's `source_ways`). "
            + PACKAGE_RULE
        ),
        next_requests={"preview": {"operation": "EVIDENCE_PREVIEW", **chosen.request_fields()}},
    )


def _dossier_refused(chosen: BookSelector, error: ValidationError) -> ReviewOutcome:
    """Any other refusal of the dossier's own model, said with its code and a way on.

    The checks of the dossier's consistency -- its children, entities, citations, issues,
    authority -- are the CRO record's; a refusal of one is not the evidence's fault, and a read
    that meets it answers in words rather than failing.
    """
    code = failure_code_from(error)
    return ReviewOutcome(
        disposition="REFUSED_DOSSIER_INVALID",
        failure_code=f"product_host.evidence_review_dossier_refused:{code}",
        detail=(
            f"The review's dossier did not hold together (`{code}`), a check of its own record "
            "rather than of the evidence, so nothing was read for review. Read the book's Evidence "
            "and prepare it again if a unit changed; if the same code returns, report it."
        ),
        next_requests={"book": {"operation": "EVIDENCE_CRO", **chosen.request_fields()}},
    )


class EvidenceSelectionAmbiguous(PortfolioEvidenceReviewError):
    """Two different current publications answer one obligation. Refused, not resolved."""


@dataclass(frozen=True, slots=True)
class ResolvedBookScope:
    """The deterministic half: no Task, no clock, no model."""

    book: SealedBook
    projection: PortfolioExposureProjection
    scope: PortfolioIssuerScope


@dataclass(frozen=True, slots=True)
class ResolvedEvidenceQuestion:
    """One unit's question: the obligation names the unit's issuers and cutoff."""

    resolved: ResolvedBookScope
    obligation: AlternativeEvidenceResearchObligation


_LOG = logging.getLogger(__name__)
_REFUSAL_CODE = re.compile(r"[a-z][a-z0-9_]*(?:\.[a-z0-9_]+)+")
"""A product refusal code (`alternative_evidence.sec_response_too_large`): it holds no source
text, so an unread issuer's warning may name it."""


def _unread_reason(reason: str) -> str:
    """An inventory failure (`<class>: <message>`) as the warning may name it: the exception's
    class, and its message only when that is a product refusal code. A message that may carry
    what a source sent (a header, a body, a path) is never logged."""
    kind, _, message = reason.partition(": ")
    kind = kind if kind.isidentifier() else "unreadable"
    return f"{kind}: {message}" if _REFUSAL_CODE.fullmatch(message) else kind


def _log_unread_inventory(unread: Mapping[str, str], issuers: int) -> None:
    """Name, in the Host log, every issuer whose filing index could not be read, grouped by its
    projected reason (`_unread_reason`, cut to the detail's length): names and reasons only."""
    by_reason: dict[str, list[str]] = {}
    for issuer, reason in sorted(unread.items()):
        by_reason.setdefault(_unread_reason(reason)[:500], []).append(issuer)
    groups = "; ".join(
        f"{reason} ({len(names)}): {', '.join(names)}"
        for reason, names in sorted(by_reason.items())
    )
    _LOG.warning(
        "evidence.inventory_unread: %d of %d issuers' filing indexes not read: %s",
        len(unread),
        issuers,
        groups,
    )


@dataclass(frozen=True, slots=True)
class ResolvedCoverage:
    """The book's whole obligation at one cutoff: its units, sealed as one run.

    Every book is a run (since 2026-09-23). A book that fits one unit is a run
    of one unit whose request, obligation and intent are exactly those a
    single preparation of the same book carried, so a single preparation's
    completion is that unit's completion.
    """

    resolved: ResolvedBookScope
    run: AlternativeEvidenceCoverageRun
    prepare_only: bool
    answered: frozenset[str] = frozenset()


_QuestionRecord = tuple[ResolvedEvidenceQuestion, AlternativeEvidenceAnalysisPublication]


@dataclass(frozen=True, slots=True)
class _CurrentEvidenceSelection:
    disposition: str
    question: ResolvedEvidenceQuestion | None = None
    evidence: AlternativeEvidenceAnalysisPublicationView | None = None
    """The current analysis, or on EXPIRED / SUPERSEDED the newest such one so the
    state can say which analysis it is and why it is not current."""


_NO_BOOK_NAMED = (
    "No book is named, and this workspace has no default one (a handoff or a latest Portfolio "
    "result). A book is named by "
    "`experiment_task_id` with `experiment_receipt_hash` and `portfolio_session`, by "
    "`update_task_id`, by `handoff_hash` or by `result_hash`; a preparation's `packet_<unit>` "
    "request names the whole selector, its `task_id` and `evidence_unit_id`. "
    "The `history` request lists the workspace's books."
)
_DOCUMENTS_PAGE = 50
"""Retained documents a page of `EVIDENCE_DOCUMENTS` lists (A6): the Local Web's table page."""


@dataclass(frozen=True, slots=True)
class _PreparedAnalystWork:
    task: TaskRecord
    units: tuple[str, ...]

    @property
    def detail(self) -> str:
        return (
            "Prepared Evidence units "
            + ", ".join(self.units)
            + " still await an accepted Analyst answer."
        )


def _of_two_days(key: str, asked: str, newest: str) -> str:
    """The words on a book that a later day of its own update replaced, by both entry days."""
    return cast(str, worded(f"evidence_review.{key}")).format(asked=asked, newest=newest)


def say_which_day_was_reviewed(
    days: Mapping[str, Any], name: str | None, body: dict[str, object]
) -> dict[str, object]:
    """Name the reviewed entry beside the positions of a day it replaced."""
    asked = next(
        (
            day["entry_session"]
            for day in days.get("replaced", ())
            if day["review_selector"]["update_publication_hash"] == name
        ),
        None,
    )
    if asked is None:
        return body
    words = _of_two_days("day_was_replaced", asked, days["entry_session"])
    return {
        **body,
        "detail": " ".join(filter(None, (words, cast("str | None", body.get("detail"))))),
    }


@dataclass(frozen=True, slots=True)
class ReviewOutcome:
    """What asking for a refresh or a review produced, without waiting for any of it."""

    disposition: str
    detail: str
    task_id: UUID | None = None
    lifecycle: str | None = None
    review: PortfolioReviewView | None = None
    evidence_as_of: datetime | None = None
    """The cutoff the preparation answers as of -- the original one on a reuse."""
    failure_code: str | None = None
    next_requests: dict[str, dict[str, Any]] | None = None
    evidence_unit_id: str | None = None
    """The coverage unit a submitted answer was for, when it was for one."""
    answer: dict[str, object] | None = None
    """The admitted answer's verdict, number, accepted and dropped items."""
    review_selector: dict[str, str] | None = None
    """The book whose review was carried forward."""
    network_access: dict[str, object] | None = None
    """The effective network owner's reading when source acquisition was refused."""
    source_network_access: dict[str, object] | None = None
    """The launch reading that composed this Host's source transport."""
    source_ways: dict[str, object] | None = None
    """The existing source recovery, including replacement of an idle denied Host."""

    @property
    def reused(self) -> bool:
        """Whether this outcome reused exact retained evidence."""
        return self.disposition == "REUSED_EXACT"


ANSWER_CATEGORY = "agent-answers"
REPLACED_DAY: Final = "alternative_evidence.preparation_of_a_replaced_day"
"""A preparation made for a book that a later day of its own update replaced, given to a review."""


def agent_answer_result(
    role: str, body: Mapping[str, object], book: Mapping[str, object] | None = None
) -> dict[str, object]:
    """Project the specialist answer verdict, corrections and accepted receipt.

    What the specialist that submitted reads: the verdict in plain words,
    the problems to correct or the items dropped, and -- once the Host has
    accepted or finished with the answer -- the receipt it returns to its lead,
    which is all the lead receives, with the exact accepted record reference.
    """
    from .evidence_analysis_submit import answer_refusal_action  # lazy: not at start

    answer = body.get("answer")
    if body.get("status") == "CORRECT" and isinstance(answer, dict):
        return {
            "status": "CORRECT",
            "answer_status": "CORRECT",
            "agent_role": role,
            **(
                {"recorded_agent": answer["recorded_agent"]}
                if isinstance(answer.get("recorded_agent"), dict)
                else {}
            ),
            "message": answer["message"],
            "problems": answer["problems"],
            "accepted_items": answer["accepted_items"],
            "answer_number": answer["number"],
            "rounds_left": answer["rounds_left"],
            "next_action": "CORRECT_THE_NAMED_ITEMS_AND_SUBMIT_AGAIN",
        }
    disposition = str(body.get("disposition", ""))
    if isinstance(answer, dict) and disposition in {"ADMITTED", "REUSED_EXACT"}:
        verdict = str(answer["verdict"])
        dropped = list(cast(list[object], answer.get("dropped", [])))
        accepted = len(cast(list[object], answer["accepted_items"]))
        task = body.get("task_id") or body.get("publication_task_id")
        lifecycle = body.get("lifecycle")
        lead = (
            "The Host accepted your answer. "
            if verdict == "ACCEPTED"
            else f"The Host kept the {accepted} acceptable item(s) of your answer and dropped "
            f"{len(dropped)}, listed under 'dropped'; no more answers are read for this bundle. "
        )
        task_clause = (
            task_exit_words(task, lifecycle) if task and isinstance(lifecycle, str) else ""
        )
        said, left = left_out_words(answer)
        message = lead + said + task_clause + "Stop here and return the receipt to your lead."
        return {
            "status": verdict,
            "answer_status": verdict,
            "agent_role": role,
            **(
                {"recorded_agent": answer["recorded_agent"]}
                if isinstance(answer.get("recorded_agent"), dict)
                else {}
            ),
            **(
                {"answer_reference": answer["answer_reference"]}
                if isinstance(answer.get("answer_reference"), str)
                else {}
            ),
            **({"task_id": body["task_id"]} if isinstance(body.get("task_id"), str) else {}),
            # The Task the answer started, its state beside the verdict: a wait follows it to its
            # end, not the verdict's (OP18).
            **(
                {"task_lifecycle": body["lifecycle"]}
                if isinstance(body.get("lifecycle"), str)
                else {}
            ),
            "message": message,
            **({"dropped": dropped} if dropped else {}),
            # The book it answered for, a fact its Task's work changes nothing of.
            **({"review_selector": book} if book else {}),
            "receipt": {
                "agent_role": role,
                "verdict": verdict,
                **(
                    {"answer_reference": answer["answer_reference"]}
                    if isinstance(answer.get("answer_reference"), str)
                    else {}
                ),
                "task_id": task,
                # The review this answer published, by its owner's hash, once it exists.
                **(
                    {"review_publication_hash": body["review_publication_hash"]}
                    if isinstance(body.get("review_publication_hash"), str)
                    else {}
                ),
                "accepted_items": accepted,
                "dropped_items": len(dropped),
                **left,
            },
            "next_action": "RETURN_THE_RECEIPT_TO_YOUR_LEAD",
            "detail": worded(
                "evidence_review.receipt.follow_task"
                if task
                else "evidence_review.receipt.read_book"
                if book
                else "evidence_review.receipt.continue_review"
            ),
            # For the lead: the Task the answer started and the book it answered for, so the
            # work goes on from this answer and no earlier one is looked for.
            **(
                {
                    "next_requests": {
                        **({"task": {"operation": "STATUS", "task_id": task}} if task else {}),
                        **({"book": {"operation": "EVIDENCE_CRO", **book}} if book else {}),
                    }
                }
                if task or book
                else {}
            ),
        }
    return {
        "status": "REFUSED",
        "answer_status": "REFUSED",
        "agent_role": role,
        "failure_code": body.get("failure_code") or disposition or "agent_bundle.not_admitted",
        "message": str(
            body.get("detail") or "The Host admitted nothing for this answer; tell your lead."
        ),
        "next_action": answer_refusal_action(body),
    }


def _bundle_key(binding: dict[str, object] | str) -> str:
    """The key a bundle's answers are filed under."""
    return binding if isinstance(binding, str) else str(canonical_hash(binding))


def _review_binding(dossier_hash: str, policy_hash: str, schema_hash: str) -> dict[str, object]:
    """What a reviewer's answer answers, as its records are keyed."""
    return {
        "role": "chief_risk_officer.reviewer",
        "dossier_hash": dossier_hash,
        "policy_hash": policy_hash,
        "schema_hash": schema_hash,
    }


def _answer_correction(code: str, record: AgentAnswerRecord) -> dict[str, object]:
    """An answer returned for correction: nothing admitted, every problem by
    item in plain words, the items already acceptable, the corrections left."""

    return {
        "status": "CORRECT",
        "failure_code": code,
        "task_id": None,
        "answer": answer_view(record),
        "next_action": "CORRECT_THE_NAMED_ITEMS_AND_SUBMIT_AGAIN",
    }


def _submitted(submission: CommandSubmission) -> ReviewOutcome:
    return ReviewOutcome(
        disposition=submission.disposition,
        failure_code="task_control.queue_full"
        if submission.disposition == "REFUSED_QUEUE_FULL"
        else None,
        detail=submission.refusal_detail or "One Task was admitted.",
        task_id=submission.task_id,
        lifecycle=submission.lifecycle,
    )


@dataclass
class AlternativeEvidenceRefreshCommand:
    """One scoped Alternative Evidence Task, as the generic dispatcher sees it.

    A book's coverage run, which carries every unit's request itself; or one
    unit's own Task -- its submitted analysis or its continuation -- by its
    request, obligation and admission. The Host admits no single preparation
    of a whole book since coverage runs were introduced; one admitted before
    recovers as it was admitted.
    """

    application: EvidenceReviewApplication
    obligation: AlternativeEvidenceResearchObligation | None = None
    request: AlternativeEvidenceRequest | None = None
    admission: AlternativeEvidenceAdmission | None = None
    prepare_only: bool = False
    submitted_analysis: SubmittedEvidenceAnalysis | None = None
    continuation: EvidenceContinuation | None = None
    run: AlternativeEvidenceCoverageRun | None = None
    subject: BookSelector | TryoutSelector | None = None
    subject_book: SealedBook | None = None
    subject_tryout: TryoutEvidenceScope | None = None
    subject_explicit: bool = True
    _task_id: UUID | None = field(default=None, init=False, repr=False)
    _admission_contract: tuple[TaskInputEnvelope, ResearchGoal, ResearchPlan] | None = field(
        default=None, init=False, repr=False
    )

    @property
    def command_kind(self) -> str:
        """Read the installed evidence refresh command identity.

        Returns:
            Exact command-kind declaration.
        """
        return EVIDENCE_REFRESH_COMMAND

    def admit(self) -> CommandAdmission:
        """Admit the prepared evidence refresh contract through durable task ownership.

        Returns:
            Task identity/lifecycle and retained admitted task ID.

        Raises:
            PortfolioEvidenceReviewError: Required adapter, contract or prepared review is absent.
        """

        envelope, goal, plan = self.contract()
        now = self.application.clock()
        admission = self.application.session.task_control_registry.admit(
            input_envelope=envelope,
            goal=goal,
            plan=plan,
            observed_at=now,
            same_work=(
                None
                if self.run is None
                else same_preparation(self.run, prepare_only=self.prepare_only)
            ),
            # A fresh request supersedes the same preparation owed its recovery: Task Control
            # cancels it as it admits this one, and the new run carries what still reads.
            supersede_owed=self.run is not None,
        )
        record = admission.record
        if self.subject is not None:
            self.application.record_task_admission(
                record.task_id,
                self.subject,
                now=now,
                explicit=self.subject_explicit,
                book=self.subject_book,
                tryout=self.subject_tryout,
            )
        self._task_id = record.task_id
        return CommandAdmission(
            task_id=record.task_id,
            lifecycle=record.lifecycle.value,
            joined=admission.duplicate_active and self.run is not None,  # another request won
        )

    def contract(self) -> tuple[TaskInputEnvelope, ResearchGoal, ResearchPlan]:
        """Compile exact coverage-run or document-refresh task input and resource authority.

        Returns:
            Task envelope, goal and workflow selected by the prepared request/continuation.

        Raises:
            PortfolioEvidenceReviewError: Adapter or required request/obligation/admission fields
                are absent.
        """
        # A submitted Analyst answer compiles this before entering the mutation gate.
        # Its caller rechecks the Task and immutable authority identities under that gate.
        if self._admission_contract is not None:
            return self._admission_contract
        adapter = self.application.evidence_task_adapter
        if adapter is None:
            raise PortfolioEvidenceReviewError("product_host.evidence_task_adapter_absent")
        limit = None if self.subject_tryout is None else self.subject_tryout.documents_per_issuer
        if self.run is not None:
            return coverage_run_task_contract(
                run=self.run,
                prepare_only=self.prepare_only,
                tryout_goal_id=None if self.subject_tryout is None else self.subject_tryout.goal_id,
                tryout_document_limit=limit,
            )
        if self.request is None or self.obligation is None or self.admission is None:
            raise PortfolioEvidenceReviewError("product_host.evidence_refresh_command_incomplete")
        return alternative_evidence_document_task_contract(
            request=self.request,
            admission=self.admission,
            obligation=self.obligation,
            resource_binding_hash=(
                adapter.resources.preparation_binding_hash
                if self.prepare_only
                or self.submitted_analysis is not None
                or self.continuation is not None
                else adapter.resources.binding_hash
            ),
            prepare_only=self.prepare_only,
            submitted_analysis=self.submitted_analysis,
            continuation=self.continuation,
            tryout_document_limit=limit,
        )

    def execute(self, task_id: UUID, *, expected_task_hash: str | None = None) -> None:
        """Drive the admitted evidence refresh task under its retained application owner.

        Args:
            task_id: Exact admitted task.
            expected_task_hash: Optional optimistic task identity.
        """
        self.application.drive_evidence_task(task_id=task_id, expected_task_hash=expected_task_hash)

    @classmethod
    def recover(
        cls, *, application: EvidenceReviewApplication, task: TaskRecord
    ) -> AlternativeEvidenceRefreshCommand:
        """Rebuild this command from the Task input that was actually admitted."""
        payload = task.input.payload
        if payload.get("purpose") == COVERAGE_RUN_PURPOSE:
            adapter = application.evidence_task_adapter
            if adapter is None:
                raise PortfolioEvidenceReviewError("product_host.evidence_task_adapter_absent")
            # The run by the hash the Task names; whether this workspace's
            # package still binds it is the adapter's to refuse when it runs.
            run = adapter.run_of(task)
            if run is None:
                raise PortfolioEvidenceReviewError("product_host.evidence_coverage_run_unreadable")
            command = cls(
                application=application,
                run=run,
                prepare_only=bool(payload.get("prepare_only", True)),
            )
            if payload.get("tryout_goal_id") is not None:
                command._admission_contract = (task.input, task.goal, task.plan)
            return command
        command = cls(
            application=application,
            obligation=AlternativeEvidenceResearchObligation.model_validate(payload["obligation"]),
            request=AlternativeEvidenceRequest.model_validate(payload["request"]),
            admission=AlternativeEvidenceAdmission.model_validate(payload["admission"]),
            prepare_only=payload.get("purpose") == "PREPARE_PACKET",
            submitted_analysis=(
                SubmittedEvidenceAnalysis.model_validate(payload["submitted_analysis"])
                if payload.get("purpose") == "SUBMITTED_ANALYSIS"
                else None
            ),
            continuation=(
                EvidenceContinuation.model_validate(payload["continuation"])
                if payload.get("purpose") == "CONTINUE_READING"
                else None
            ),
        )
        if payload.get("tryout_document_limit") is not None:
            command._admission_contract = (task.input, task.goal, task.plan)
        return command


@dataclass
class PortfolioReviewCommand:
    """One three-stage CRO review, admitted against an already-published dossier."""

    application: EvidenceReviewApplication
    dossier: PortfolioReviewDossier | None = None
    actor: PortfolioReviewActor | None = None
    contract: tuple[TaskInputEnvelope, ResearchGoal, ResearchPlan] | None = None
    _task_id: UUID | None = field(default=None, init=False, repr=False)

    @property
    def command_kind(self) -> str:
        """Read the installed CRO review command identity.

        Returns:
            Exact command-kind declaration.
        """
        return CRO_REVIEW_COMMAND

    def admit(self) -> CommandAdmission:
        """Admit the prepared CRO review contract through durable task ownership.

        Returns:
            Task identity/lifecycle and retained admitted task ID.

        Raises:
            PortfolioEvidenceReviewError: Required adapter, contract or prepared review is absent.
        """
        if self.dossier is None or self.actor is None or self.contract is None:
            raise PortfolioEvidenceReviewError("chief_risk_officer.review_not_prepared")
        envelope, goal, plan = self.contract
        record = self.application.session.task_control_registry.admit(
            input_envelope=envelope,
            goal=goal,
            plan=plan,
            observed_at=self.application.clock(),
        ).record
        self._task_id = record.task_id
        return CommandAdmission(task_id=record.task_id, lifecycle=record.lifecycle.value)

    def execute(self, task_id: UUID, *, expected_task_hash: str | None = None) -> None:
        """Drive the admitted CRO review task under its retained application owner.

        Args:
            task_id: Exact admitted task.
            expected_task_hash: Optional optimistic task identity.
        """
        actor = self.actor or self.application.recover_review_actor(
            self.application.session.task_control_registry.task(task_id)
        )
        self.application.drive_review_task(
            actor=actor, task_id=task_id, expected_task_hash=expected_task_hash
        )


_CHECKS_ITEM = "checks:"
"""The delivery item of one issuer's reported checks in a dossier read."""


class EvidenceTaskContext(AlternativeEvidenceContract):
    """The admission's display facts, captured from its verified book."""

    name: str | None = None
    name_zh: str | None = None
    date: str | None = Field(default=None, pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
    policy: dict[str, object] | None = None


class EvidenceTaskAdmission(AlternativeEvidenceContract):
    """The book admitted onto reusable issuer work, outside its computation identity."""

    task_id: UUID
    admitted_at: datetime
    selector: dict[str, str]
    selection: Literal["EXPLICIT", "DEFAULT"]
    context: EvidenceTaskContext | None = None
    tryout: TryoutEvidenceScope | None = Field(default=None, exclude_if=lambda value: value is None)
    admission_hash: str = Field(pattern=BLAKE3_PATTERN)

    @model_validator(mode="after")  # type: ignore[untyped-decorator]
    def validate_admission(self) -> Self:

        if self.tryout is None:
            if self.selector.keys() - BookSelector.__dataclass_fields__.keys():
                raise ValueError("alternative_evidence.artifact_tampered")
            TypeAdapter(BookSelector).validate_python(self.selector)
        else:
            TryoutSelector(**self.selector)
        if self.admitted_at.tzinfo is None:
            raise ValueError("alternative_evidence.artifact_tampered")
        validate_hash_compatible(
            self, "admission_hash", code="alternative_evidence.artifact_tampered"
        )
        return self


@dataclass
class EvidenceReviewApplication:
    """The Product Host owner for the whole cross-Desk route."""

    def replan_request(self, task: TaskRecord) -> dict[str, object]:
        """Ask for the book selector the evidence-only Task does not retain."""

        return refused("evidence_review.replan_book_selection_required")

    def record_task_admission(
        self,
        task_id: UUID,
        selector: BookSelector | TryoutSelector,
        *,
        now: datetime,
        explicit: bool,
        book: SealedBook | None = None,
        tryout: TryoutEvidenceScope | None = None,
    ) -> None:
        """Keep each admission's book beside the reusable Evidence computation."""
        record = seal_contract(
            EvidenceTaskAdmission,
            "admission_hash",
            task_id=task_id,
            admitted_at=now,
            selector=selector.request_fields(),
            selection="EXPLICIT" if explicit else "DEFAULT",
            context=None if book is None else self.book_context(book),
            tryout=tryout,
        )
        self.session.task_control_registry.record_admission_subject(
            task_id, record.model_dump(mode="json"), observed_at=now
        )

    def book_context(self, book: SealedBook) -> EvidenceTaskContext:
        """Name the already verified book without opening it again on a progress read."""
        from alphalattice.interface.local_application.labels import (  # lazy: installed names
            title,
        )

        package_id: str | None
        shown: str | None
        if book.update_subject is not None:
            package_id, shown = (
                book.update_subject.strategy_package_id,
                book.update_subject.entry_session,
            )
        elif book.report is not None and self.ledger is not None:
            program = self.ledger.load_program(book.report.program_hash)
            package = self.installed_packages().get(program.strategy_package_hash or "")
            package_id = None if package is None else package.strategy_id
            shown = book.report.window_end_book.formation_session.isoformat()
        else:
            package_id = None
            shown = (
                None
                if book.experiment_subject is None
                else book.experiment_subject.portfolio_session.isoformat()
            )
        return EvidenceTaskContext(
            name=None if package_id is None else title(package_id),
            name_zh=None if package_id is None else title(package_id, chinese=True),
            date=shown,
            policy=book.policy,
        )

    def asked_for(self, task: TaskRecord) -> list[BookSelector]:
        """The books this Task was asked for, each once, in the order they asked: those its
        admissions keep, or the one its dossier is of. No receipt of its work is read."""
        if task.task_kind == AlternativeEvidenceDocumentTaskAdapter.task_kind:
            kept = self.session.task_control_registry.admission_subjects(task.task_id)
            records = [EvidenceTaskAdmission.model_validate(document) for document in kept]
            asked = [
                TypeAdapter(BookSelector).validate_python(record.selector)
                for record in records
                if record.tryout is None
            ]
            return [*dict.fromkeys(asked)]
        if task.task_kind == CRO_REVIEW_COMMAND and (of := task.input.payload.get("dossier_hash")):
            dossier = self.artifacts.load("cro-review-dossiers", str(of), PortfolioReviewDossier)
            return [self._selector_for_dossier(dossier)]
        return []

    def task_subject(self, task: TaskRecord) -> dict[str, object]:
        """Read admitted books and independent grouping from this Task's owner."""

        scope: dict[str, object] = {}
        context: dict[str, object] = {}
        subjects: list[dict[str, object]] = []
        contexts: dict[str, EvidenceTaskContext] = {}
        if task.task_kind == AlternativeEvidenceDocumentTaskAdapter.task_kind:
            for document in self.session.task_control_registry.admission_subjects(task.task_id):
                record = EvidenceTaskAdmission.model_validate(document)
                if record.tryout is not None:
                    requests = {}
                    if task.lifecycle is TaskLifecycle.SUCCEEDED:
                        if task.input.payload.get("submitted_analysis"):
                            requests["committee"] = {
                                "operation": "COMMITTEE_OPEN",
                                "update_task_id": str(task.task_id),
                            }
                        else:
                            selector = TryoutSelector(record.selector["tryout_ranking_hash"])
                            requests["analyst_bundle"] = selector.analyst_request(
                                self.workspace, task.task_id
                            )
                    return {
                        "goal_summary": "Review the five-minute trial's ranked holdings.",
                        "coverage": record.tryout.coverage(),
                        "next_requests": requests,
                    }
                if record.context is not None:
                    contexts[canonical_hash(record.selector)] = record.context
                subjects.append(
                    {
                        "operation": "EVIDENCE_CRO",
                        **record.selector,
                        "admitted_at": record.admitted_at.isoformat(),
                        "selection": record.selection,
                    }
                )
            adapter = self.evidence_task_adapter
            run = adapter.run_of(task) if adapter else None
            if run is not None and adapter is not None:
                context["evidence_as_of"] = run.evidence_as_of.isoformat()
                scope = {
                    "run_hash": run.run_hash,
                    "units_total": len(run.units),
                    "issuers_total": len(run.covered_entity_ids),
                    "issuers_nothing_filed": len(run.nothing_filed),
                    "issuers_unread": len(run.unread_alone),
                    "issuers_carried": len(run.carried),
                    "evidence_as_of": run.evidence_as_of.isoformat(),
                    "packing_rules_id": run.packing_rules_id,
                    "failed_unit_ids": [
                        unit
                        for unit, state in adapter.unit_states(task).items()
                        if state["failure_code"] is not None
                    ],
                }
            elif task.input.payload.get("request"):
                request = AlternativeEvidenceRequest.model_validate(task.input.payload["request"])
                context["evidence_as_of"] = request.evidence_as_of.isoformat()
        elif task.task_kind == CRO_REVIEW_COMMAND:
            if dossier_hash := task.input.payload.get("dossier_hash"):
                dossier = self.artifacts.load(
                    "cro-review-dossiers", str(dossier_hash), PortfolioReviewDossier
                )
                selector = self._selector_for_dossier(dossier)
                subjects.append(
                    {
                        "operation": "EVIDENCE_CRO",
                        **selector.request_fields(),
                        "admitted_at": task.admitted_at.isoformat(),
                    }
                )
                context["evidence_as_of"] = dossier.evidence_as_of.isoformat()
                if dossier.update_subject is not None:
                    from alphalattice.interface.local_application.labels import (  # lazy: title
                        title,
                    )

                    package_id = dossier.update_subject.strategy_package_id
                    context.update(
                        name=title(package_id),
                        name_zh=title(package_id, chinese=True),
                        date=dossier.update_subject.entry_session,
                    )
        else:
            return {}
        unique = {}
        for item in subjects:
            fields = {
                key: value for key, value in item.items() if key not in {"admitted_at", "selection"}
            }
            unique[canonical_hash(fields)] = fields
        body: dict[str, object] = {"subjects": subjects}
        if len(unique) == 1:
            subject = next(iter(unique.values()))
            body["next_requests"] = {"subject": subject}
            key = canonical_hash({k: v for k, v in subject.items() if k != "operation"})
            if captured := contexts.get(key):
                context.update(captured.model_dump(mode="json", exclude_none=True))
        elif not subjects:
            body["subject_refusal"] = refused("evidence_review.replan_book_selection_required")
        if scope:
            body["current_scope"] = scope
        if context:
            body["subject_context"] = context
        return body

    replans = (
        TaskReplan(
            task_kind=AlternativeEvidenceDocumentTaskAdapter.task_kind,
            preview="EVIDENCE_PREVIEW",
            admitting="EVIDENCE_PREPARE",
        ),
        TaskReplan(task_kind=CRO_REVIEW_COMMAND, admitting="CRO_REVIEW"),
    )
    """The re-plans of the Task kinds this route admits, which the recovery view offers
: the CRO review has no confirmation-free preview."""

    workspace_id: str
    workspace: Path
    session: WorkspaceApplicationSession
    ledger: PortfolioLedgerStore | None
    artifacts: AlternativeEvidenceArtifactStore
    evidence_publications: AlternativeEvidenceAnalysisPublicationService | None
    review_publications: PortfolioReviewPublicationService
    playpen_root: Path
    latest_result_hash: Callable[[], str | None]
    """The workspace's most recent completed result, the default book to review."""

    finalization: PortfolioFinalizationStore | None = None
    registry: SecIssuerRegistrySnapshot | None = None
    listing_authority: AdmittedListingTickerAuthority | None = None
    handoff: ValidatedPortfolioHandoff | None = None
    evidence_task_adapter: AlternativeEvidenceDocumentTaskAdapter | None = None
    evidence_policy: AdmittedEvidencePolicy = field(default_factory=AdmittedEvidencePolicy)
    model_authority_admitted: bool = True
    """False when no Provider credential is admitted to this process.

    Book/evidence readback still works. Automatic analyst/reviewer work refuses
    before admission; a separately validated external assessment uses its own
    explicit submission entry, not an installed-model identity.
    """
    review_actor: PortfolioReviewActor | None = None
    selected_analysis_publication_hash: str | None = None
    response_schema_hash: str = "0" * 64
    typed_user_authority: str = "local product reviewer"
    portfolio_report_link: str = "/report"
    clock: Callable[[], datetime] = utc_now
    runtime_path: Path | None = None
    read_update: Callable[[UUID, str | None], dict[str, object]] | None = None
    installed_temporal_statements: Callable[..., tuple[str, ...]] | None = None
    read_experiment: Callable[[UUID, str], dict[str, object]] | None = None
    installed_packages: Callable[[], Mapping[str, FrozenStrategyPackage]] = dict
    campaign_summary: Callable[[], dict[str, object]] | None = None
    network_access: NetworkAccess | None = None
    """The official source's admission reading; runtime data, never a run binding."""
    official_source: Callable[[], OfficialSourceAdmission] | None = None
    """The Host's runtime admission of the official SEC source (`refresh_source`); None keeps
    the source it was given (`use_source`)."""
    recorded_policy: AdmittedEvidencePolicy | None = None
    """The installed package's policy, which a live admission widens to the official source."""
    _source_state: object = field(default=None, init=False, repr=False)
    _source_admission: OfficialSourceAdmission | None = field(default=None, init=False, repr=False)
    _source_failure: str | None = field(default=None, init=False, repr=False)
    _source_turn: threading.Lock = field(default_factory=threading.Lock, init=False, repr=False)
    """Held by a running Evidence Task and by a re-admission, so neither closes the other's
    source."""
    network_delegation: Callable[[str], str | None] = lambda _caller: None
    """Validated authority supplied by the goal owner; never inferred from source consent."""
    install_delegation: Callable[[str, str], str | None] = lambda _setup, _caller: None
    """The delegation an offered install's setup is admitted under now for this caller, by the
    install's own admission (its owner supplies it); None where that install would be refused."""
    update_held: Callable[[str], bool] = lambda _task: False
    active_review_book: Callable[[str], tuple[str, str] | None] = lambda _result: None
    open_review_road: Callable[[str, str | None, str | None], str | None] = (
        lambda _package, _update, _book: None
    )
    """Whether an open review road holds this update Task now, read fresh from the Host's road
    ledger (its owner supplies it); unsupplied, no road holds one, so its review is refused."""
    _unit_obligation_cache: dict[
        tuple[str, datetime],
        dict[tuple[str, ...], tuple[str, AlternativeEvidenceResearchObligation]],
    ] = field(default_factory=dict, init=False, repr=False)
    """Sealed unit obligations by (scope, cutoff): the same words every time."""
    _sealed_export: tuple[str, datetime, dict[str, object]] | None = field(
        default=None, init=False, repr=False
    )
    """The export citation pages slice: `EvidenceReviewDelivery`'s, the last it sealed."""
    _sealed_export_lock: threading.Lock = field(
        default_factory=threading.Lock, init=False, repr=False
    )
    _answer_turns: dict[str, threading.Lock] = field(default_factory=dict, init=False, repr=False)
    """One lock a binding: its answers are numbered and filed one at a time."""
    _bundle_turns: dict[str, threading.Lock] = field(default_factory=dict, init=False, repr=False)
    """One lock a bundle: its submissions are taken one at a time (`answer_turns.bundle_turn`)."""
    _answer_turns_lock: threading.Lock = field(
        default_factory=threading.Lock, init=False, repr=False
    )

    def use_source(self, admission: OfficialSourceAdmission) -> None:
        """Put the Evidence adapter and policy on the admitted source's branch."""
        with self._source_turn:
            self._use_source(admission)

    def _use_source(self, admission: OfficialSourceAdmission | None) -> None:
        from .evidence_review_workspace import on_official_source  # lazy: not at start

        adapter = self.evidence_task_adapter
        if adapter is None or self.recorded_policy is None:
            return
        # Policy/resources bind one source turn; a mixed read is refused at execution.
        adapter.resources, self.evidence_policy = (
            (replace(adapter.resources, live_source=None, campaign=None), self.recorded_policy)
            if admission is None
            else on_official_source(adapter.resources, self.recorded_policy, admission)
        )
        self.network_access = None if admission is None else admission.network_access
        ledger = None if admission is None else admission.campaign_ledger
        self.campaign_summary = None if ledger is None else ledger.summary

    def refresh_source(self) -> bool:
        """Admit the official SEC source again when what it depends on changed; no restart.

        It depends on the workspace's consent, its network control and the product's contact.
        While an Evidence Task runs it keeps its source and this answers False: a preparation
        then refuses by name rather than run on the old one, and the next read re-admits.
        """
        if self.official_source is None:
            return True
        state = official_source_state(self.workspace, now=self.clock())
        if state == self._source_state:
            return True
        if not self._source_turn.acquire(blocking=False):
            return False
        try:
            # Release previous campaign ownership before admitting the next source.
            self.close_source(held=True)
            try:
                admission = self.official_source()
            except (ValueError, OSError, RuntimeError) as error:
                # Keep the package; say the refusal and retry on the next read.
                self._use_source(None)
                self._source_failure = public_failure(
                    error, "evidence_review.source_admission_failed"
                )
                return True
            self._use_source(admission)
            self._source_state, self._source_admission = state, admission
            self._source_failure = None
        finally:
            self._source_turn.release()
        return True

    def _source_pending(self) -> ReviewOutcome:
        code = "evidence_review.source_admission_waits_for_evidence_task"
        return ReviewOutcome(
            disposition="REFUSED_SOURCE_ADMISSION_PENDING",
            detail=str(refusal_words(code)["detail"]),
            failure_code=code,
        )

    @contextmanager
    def lent_source(self) -> Iterator[SecEdgarSource]:
        """Lend the admitted official source to one reader, whose requests spend its campaign.

        No Evidence Task runs meanwhile, and one that runs already refuses the reader by name.
        """
        waits = "evidence_review.source_admission_waits_for_evidence_task"
        if not self.refresh_source() or not self._source_turn.acquire(blocking=False):
            raise PortfolioEvidenceReviewError(waits)
        try:
            admission = self._source_admission
            source = None if admission is None else admission.source
            if source is None or admission is None or admission.refusal_code is not None:
                raise PortfolioEvidenceReviewError("evidence_search.source_not_open")
            ledger = admission.campaign_ledger
            with nullcontext() if ledger is None else ledger.holding():
                yield source
        finally:
            self._source_turn.release()

    def source_refusal(self) -> str | None:
        """Why the official source is not admitted, when it is not the consent still to give."""
        if self._source_failure is not None:
            return self._source_failure
        admission = self._source_admission
        refusal = None if admission is None else admission.refusal_code
        return None if refusal in _CONSENT_TO_GIVE else refusal

    def _awaiting_sec_consent(self) -> bool:
        admission = self._source_admission
        return admission is not None and admission.refusal_code == _SEC_CONSENT_REQUIRED

    def adopt(self, installed: EvidenceReviewApplication) -> None:
        """Take a package just installed in place, so every holder of this review reads it.

        Under the source turn, so no Evidence Task runs on the package it replaces meanwhile;
        one dictionary update swaps every field at once, so no reader sees a mix of the two.
        """
        with self._source_turn:
            self.close_source(held=True)
            vars(self).update(
                {name: getattr(installed, name) for name in _INSTALLED_AUTHORITY},
                _unit_obligation_cache={},
                _sealed_export=None,
            )
        self.refresh_source()

    def close_source(self, *, held: bool = False) -> None:
        """Close the source `refresh_source` admitted, with its campaign's ownership."""
        if not held:
            with self._source_turn:
                self.close_source(held=True)
            return
        admission, self._source_admission, self._source_state = self._source_admission, None, None
        if admission is not None and admission.source is not None:
            ledger = admission.campaign_ledger
            if ledger is None:
                admission.source.close()
            else:  # in the campaign's turn: an acquisition still spending keeps both until it ends
                ledger.released_after(admission.source.close)

    def __post_init__(self) -> None:
        # Each review keeps its day as it is published, so a book's review is
        # chosen from the records of their days (Z2).
        """Register dated CRO publication notes with the installed evidence runtime."""
        if self.evidence_task_adapter is not None:
            self.review_publications.noted = self.evidence_task_adapter.runtime.days_of(
                "cro-review-publications", "published_at"
            ).note

    # Deterministic readers.

    @property
    def has_evidence_authority(self) -> bool:
        """A registry and a listing authority. Without them no issuer can be named."""
        return self.registry is not None and self.listing_authority is not None

    def inputs(self) -> PortfolioEvidenceReviewInputs:
        """Project retained deterministic evidence/review readback owners.

        Returns:
            PortfolioEvidenceReviewInputs over exact ledger, registry, listing, report/handoff and
            temporal statement owners.
        """
        return PortfolioEvidenceReviewInputs(
            ledger=self.ledger,
            finalization=self.finalization,
            registry=self.registry,
            listing_authority=self.listing_authority,
            portfolio_report_link=self.portfolio_report_link,
            handoff=self.handoff,
            read_update=self.read_update,
            read_experiment=self.read_experiment,
            installed_temporal_statements=self.installed_temporal_statements,
        )

    def default_selector(self, selector: BookSelector | None = None) -> BookSelector | None:
        """The book to review when none was named: a given handoff, else the latest result."""
        if selector is not None and (
            selector.result_hash is not None
            or selector.handoff_hash is not None
            or selector.update_task_id is not None
            or selector.experiment_task_id is not None
        ):
            return selector
        if self.handoff is not None:
            return BookSelector(handoff_hash=self.handoff.handoff_hash)
        latest = self.latest_result_hash()
        if latest is None:
            return None
        return BookSelector(result_hash=latest)

    def resolve_book(
        self, selector: BookSelector, *, book: SealedBook | None = None
    ) -> ResolvedBookScope:
        """Open the book, or take the one a page opened, and derive the issuer scope without
        inventing a cutoff."""
        inputs = self.inputs()
        book = self._open_book(inputs, selector) if book is None else book
        projection, scope = compile_portfolio_scope(inputs, book)
        return ResolvedBookScope(book=book, projection=projection, scope=scope)

    def _open_book(
        self, inputs: PortfolioEvidenceReviewInputs, selector: BookSelector
    ) -> SealedBook:
        """The book a request's selector names, its Task refused by the selector's code.

        A study's selector that names a Task of another kind -- an installed strategy's public
        development replay, say, whose book is its result -- is refused by that kind, and a
        study's or an update's Task the workspace does not hold by the selector's own code.
        """
        try:
            return open_sealed_book(inputs, selector)
        except TaskNotFoundError as error:
            if selector.experiment_task_id is not None:
                code = "product_host.evidence_review_experiment_not_published"
            elif selector.update_task_id is not None:
                code = "product_host.evidence_review_update_task_mismatch"
            else:
                raise
            raise PortfolioEvidenceReviewError(code) from error
        except ValueError as error:
            if selector.experiment_task_id is None or not str(error).endswith(
                "research_experiment.task_kind_mismatch"
            ):
                raise
            kind = self.session.task_control_registry.task(selector.experiment_task_id).task_kind
            raise PortfolioEvidenceReviewError(
                f"product_host.evidence_review_study_selector_not_a_study:{kind}"
            ) from error

    def resolve_coverage(
        self,
        selector: BookSelector,
        *,
        evidence_as_of: datetime,
        prepare_only: bool = True,
        read_inventory: bool = False,
        resume: bool = False,
    ) -> ResolvedCoverage:
        """Open the book and seal every unit it is owed at this cutoff.

        `read_inventory` is the preparation's: each holding's filing index is
        read once at the cutoff before packing (a preview, read on every page,
        packs from what is already known and requests nothing).
        """

        adapter = self.evidence_task_adapter
        if adapter is None:
            raise PortfolioEvidenceReviewError("product_host.evidence_task_adapter_absent")
        with span("verify", "review_book"):
            resolved = self.resolve_book(selector)
        if resume and (kept := resumed(self, resolved.scope)):
            return ResolvedCoverage(resolved, kept[0], prepare_only, kept[1])
        policy = (
            replace(self.evidence_policy, admit_model_review=False)
            if prepare_only
            else self.evidence_policy
        )
        binding = adapter.run_binding_hash(prepare_only=prepare_only)
        # The run this scope sealed at this cutoff under the same package and permissions is the
        # coverage at this cutoff: a captured intent resolves to it after its own acquisition, or a
        # later delta, has moved the counts a fresh packing would read.
        for task in self._run_tasks(resolved.scope, evidence_as_of=evidence_as_of):
            sealed = adapter.run_of(task)
            if (
                sealed is not None
                and sealed.scope_hash == resolved.scope.scope_hash
                and sealed.evidence_as_of == evidence_as_of
                and self._briefed_hold(sealed)
                and sealed.resource_binding_hash == binding
                and (
                    sealed.network_consent,
                    sealed.admit_live_official,
                    sealed.admit_model_review,
                )
                == (policy.network_consent, policy.admit_live_official, policy.admit_model_review)
                and all(self.evidence_policy.matches(unit.request) for unit in sealed.units)
                and not (read_inventory and sealed.unread is None and sealed.admit_live_official)
            ):
                return ResolvedCoverage(resolved, sealed, prepare_only)
        ciks = self._issuer_ciks()
        if (
            read_inventory
            and policy.mode is not AlternativeEvidenceMode.RECORDED
            and policy.network_consent
        ):
            refusal = self._source_acquisition_refusal()
            if refusal is not None:
                assert refusal.failure_code is not None
                raise PortfolioEvidenceReviewError(refusal.failure_code)
            unread = adapter.read_inventory(
                entities=resolved.scope.ordered_entity_ids,
                evidence_as_of=evidence_as_of,
                request_for=lambda entities: self.evidence_policy.request(
                    ordered_entity_ids=entities, evidence_as_of=evidence_as_of, ciks=ciks
                ),
                earlier={
                    datetime.fromisoformat(str(task.input.payload["evidence_as_of"]))
                    for task in self._run_tasks(None)
                },
            )
            if unread:
                _log_unread_inventory(unread, len(resolved.scope.ordered_entity_ids))
        self._unit_obligation_cache.clear()  # a fresh run outdates any view's units
        with span("compute", "coverage"):
            counted = self._source_counts(resolved.scope, evidence_as_of=evidence_as_of)
        run = project_coverage_run(
            scope=resolved.scope,
            evidence_as_of=evidence_as_of,
            approved_source_families=self.evidence_policy.approved_source_families,
            request_for=lambda entities, as_of, read: self.evidence_policy.request(
                ordered_entity_ids=entities, evidence_as_of=as_of, read_filings=read, ciks=ciks
            ),
            resource_binding_hash=binding,
            network_consent=policy.network_consent,
            admit_live_official=policy.admit_live_official,
            admit_model_review=policy.admit_model_review,
            counted=counted,
        )
        return ResolvedCoverage(resolved, run, prepare_only)

    def prepare_tryout(
        self,
        selector: TryoutSelector,
        *,
        dispatcher: LocalBackgroundDispatcher,
        read_ranking: Callable[[str], Any],
        goal_id: UUID,
        workspace_id: str,
        caller: str,
    ) -> ReviewOutcome:
        """Admit a trial's one unit from its exact retained ranking, one request at a time."""
        with self._answer_turn({"tryout_goal_id": str(goal_id)}):
            return self._prepare_tryout(
                selector, dispatcher, read_ranking, goal_id, workspace_id, caller
            )

    def _prepare_tryout(
        self,
        selector: TryoutSelector,
        dispatcher: LocalBackgroundDispatcher,
        read_ranking: Callable[[str], Any],
        goal_id: UUID,
        workspace_id: str,
        caller: str,
    ) -> ReviewOutcome:
        ranking = read_ranking(selector.tryout_ranking_hash)
        if (
            ranking.artifact_hash != selector.tryout_ranking_hash
            or str(ranking.workspace_id) != str(workspace_id)
            or str(ranking.goal_id) != str(goal_id)
        ):
            raise PortfolioEvidenceReviewError("tryout.ranking_unreadable")
        tasks = self.session.task_control_registry
        for task in tasks.tasks():
            payload = task.input.payload
            if (
                task.task_kind != AlternativeEvidenceDocumentTaskAdapter.task_kind
                or payload.get("purpose") != COVERAGE_RUN_PURPOSE
                or payload.get("prepare_only") is not True
            ):
                continue
            held_goal = payload.get("tryout_goal_id")
            if held_goal is None:
                # Earlier trial Tasks recorded their Goal in the sealed admission alone.
                held_goal = next(
                    (
                        str(record.tryout.goal_id)
                        for row in tasks.admission_subjects(task.task_id)
                        if (record := EvidenceTaskAdmission.model_validate(row)).tryout is not None
                    ),
                    None,
                )
            if held_goal == str(goal_id):
                return ReviewOutcome(
                    disposition="REUSED_IN_FLIGHT"
                    if task.lifecycle in {TaskLifecycle.QUEUED, TaskLifecycle.RUNNING}
                    else "REUSED_EXACT",
                    detail="This five-minute trial already has its Evidence preparation.",
                    task_id=task.task_id,
                    lifecycle=task.lifecycle.value,
                    evidence_as_of=datetime.fromisoformat(str(payload["evidence_as_of"])),
                )
        if not self.refresh_source():
            return self._source_pending()
        adapter = self.evidence_task_adapter
        registry, listing = self.registry, self.listing_authority
        if adapter is None or registry is None or listing is None:
            if self._awaiting_sec_consent():
                ways = source_ways(self.workspace, entities=None, book=None, now=self.clock())
                return ReviewOutcome(
                    disposition="REFUSED_SOURCE_CONSENT_REQUIRED",
                    failure_code=_SEC_CONSENT_REQUIRED,
                    detail=str(cast(dict[str, object], ways["official"])["before"]),
                    source_ways=ways,
                )
            code = "product_host.evidence_task_adapter_absent"
            return ReviewOutcome(
                disposition=SOURCE_MISSING,
                detail=str(refusal_words(code)["detail"]),
                failure_code=code,
                next_requests=cast(
                    dict[str, dict[str, str]],
                    install_offer(self.workspace, None, authored=False),
                ),
            )
        now = self.clock()
        if (
            refusal := self._source_acquisition_refusal(evidence_as_of=now, caller=caller)
        ) is not None:
            return refusal
        if matter_selection_retired(self.evidence_policy.matter_selection):
            raise PortfolioEvidenceReviewError(
                "alternative_evidence.matter_selection_policy_retired"
            )
        binding = adapter.run_binding_hash(prepare_only=True)
        scope = tryout_scope(
            ranking,
            registry=registry,
            tickers=listing.ticker_by_listing,
            admitted_document_limit=self.evidence_policy.source_policy.maximum_documents_per_issuer,
        )
        run = tryout_coverage_run(
            selector,
            scope,
            policy=self.evidence_policy,
            resource_binding_hash=binding,
            evidence_as_of=now,
        )
        if (source := adapter.resources.live_source) is not None:
            scope = replace(
                scope,
                documents_per_issuer=min(
                    scope.documents_per_issuer,
                    source.documents_per_issuer(run.units[0].request),
                ),
            )
        if self._awaiting_sec_consent():
            consent = self._recorded_sources_refusal(
                run,
                None,
                {"operation": "EVIDENCE_PREPARE", **selector.request_fields()},
                caller,
            )
            if consent is not None:
                return consent
        adapter.admit_run(run)
        submitted = dispatcher.submit(
            AlternativeEvidenceRefreshCommand(
                application=self,
                run=run,
                prepare_only=True,
                subject=selector,
                subject_tryout=scope,
            )
        )
        return replace(_submitted(submitted), evidence_as_of=run.evidence_as_of)

    def tryout_task_scope(self, task_id: UUID, selector: TryoutSelector) -> TryoutEvidenceScope:
        """Read the scope the Host carried with this trial's Evidence Task."""
        records = self.session.task_control_registry.admission_subjects(task_id)
        for record in records:
            if record.get("selector") == selector.request_fields():
                scope = EvidenceTaskAdmission.model_validate(record).tryout
                if scope is not None:
                    return scope
        raise PortfolioEvidenceReviewError("tryout.ranking_unreadable")

    def tryout_packet(
        self, selector: TryoutSelector, *, task_id: UUID, unit_id: str | None
    ) -> tuple[AlternativeEvidencePacket, dict[str, object], TryoutEvidenceScope]:
        """Verify the only prepared unit and keep its established citation aliases."""
        if unit_id != "u01":
            raise PortfolioEvidenceReviewError("agent_bundle.analyst_unit_required:u01")
        scope = self.tryout_task_scope(task_id, selector)
        adapter = self.evidence_task_adapter
        if adapter is None:
            raise PortfolioEvidenceReviewError("product_host.evidence_task_adapter_absent")
        packet, context = adapter.analysis_context(task_id, now=self.clock(), unit_id=unit_id)
        if packet.request.ordered_entity_ids != scope.entities:
            raise PortfolioEvidenceReviewError("alternative_evidence.prepared_book_scope_mismatch")
        return packet, context, scope

    def tryout_committee_material(
        self,
        task_id: UUID,
    ) -> tuple[dict[str, Any], dict[str, Any]] | None:
        """Read the trial's exact published Analyst answer for its committee."""
        adapter = self.evidence_task_adapter
        if adapter is None:
            return None
        task = self.session.task_control_registry.task(task_id)
        if (
            task.task_kind != adapter.task_kind
            or task.lifecycle is not TaskLifecycle.SUCCEEDED
            or not task.input.payload.get("submitted_analysis")
        ):
            return None
        records = self.session.task_control_registry.admission_subjects(task_id)
        for document in records:
            record = EvidenceTaskAdmission.model_validate(document)
            if (scope := record.tryout) is not None:
                break
        else:
            return None
        analysis = adapter.published_analysis(task_id, now=self.clock())
        if analysis.lineage.request.ordered_entity_ids != scope.entities:
            raise PortfolioEvidenceReviewError("tryout.ranking_unreadable")
        return (
            {
                "task_id": str(task_id),
                "review_selector": record.selector,
                "goal_id": str(scope.goal_id),
                "formation_date": scope.formation_date.isoformat(),
                "holdings": [asdict(row) for row in scope.included],
            },
            {
                "analysis_publication_hash": analysis.publication.publication_hash,
                "coverage": scope.coverage(),
                "read": scope.read(),
                "findings": [
                    finding.model_dump(mode="json") for finding in analysis.lineage.brief.findings
                ],
            },
        )

    def _source_acquisition_refusal(
        self, *, evidence_as_of: datetime | None = None, caller: str = "HUMAN"
    ) -> ReviewOutcome | None:
        """Project the admitted source's network hold using its owner's words.

        Delegation changes the offered control action; both effective permissions still hold.
        """

        if self.network_access is None:
            return None
        now = self.clock()
        current = network_access(self.workspace, now=now)
        if self.network_access.allowed and current.allowed:
            return None

        words = refused("evidence_review.workspace_network_not_allowed")
        delegation = self.network_delegation(caller)
        ways = source_ways(
            self.workspace,
            entities=None,
            book=None,
            for_refusal=True,
            delegation=delegation,
            now=now,
        )
        official = cast(dict[str, object], ways["official"])
        return ReviewOutcome(
            disposition="REFUSED_NETWORK_ACCESS",
            detail=str(official["before"]),
            failure_code=words["failure_code"],
            evidence_as_of=evidence_as_of,
            network_access=current.body(for_refusal=True, delegation=delegation),
            source_network_access=self.network_access.body(for_refusal=True, delegation=delegation),
            source_ways=ways,
            next_requests={"network": {"operation": "NETWORK_ACCESS"}},
        )

    def _source_counts(
        self, scope: PortfolioIssuerScope, *, evidence_as_of: datetime, carry: bool = True
    ) -> LogicalSourceCounts:
        """Each issuer's logical source count at the cutoff, with its basis, the issuers that
        filed nothing and, with `carry`, those whose every filing was read earlier. No
        inventory request, no acquisition. Under a review's earlier pass (`CARRIED_LISTINGS`), an
        issuer reuses its reads only when every listing it is held by was held then and every
        filing it holds was read; any other reads all again."""

        adapter = self.evidence_task_adapter
        if adapter is None:
            raise PortfolioEvidenceReviewError("product_host.evidence_task_adapter_absent")
        policy = self.evidence_policy
        return adapter.logical_source_counts(
            entities=scope.ordered_entity_ids,
            evidence_as_of=evidence_as_of,
            mode=policy.mode,
            evidence_classes=policy.evidence_classes,
            policy_budget=policy.source_policy.maximum_documents_per_issuer,
            window_days=policy.source_policy.sec_recent_8k_days,
            carry=carry,
            carry_only=None
            if (held := CARRIED_LISTINGS.get()) is None
            else frozenset(
                issuer.entity_id
                for issuer in scope.selected_issuers
                if set(issuer.listing_ids) <= held
            ),
        )

    def _units(
        self, scope: PortfolioIssuerScope, *, evidence_as_of: datetime | None = None
    ) -> tuple[tuple[str, ...], ...]:
        """The scope's units in execution order; none for a scope naming no
        issuer. At a cutoff, the units of the run this scope sealed at that
        cutoff when one exists -- the packing a preparation seals is the
        packing at its cutoff, whatever the sealed plans say afterwards --
        else the packing from each issuer's logical source count at that
        cutoff; without a cutoff -- a view of what the book holds -- the units
        of the newest coverage Task that covers the scope, else the packing
        at the present clock."""

        if not scope.selected_issuers:
            return ()
        adapter = self.evidence_task_adapter
        if adapter is None:
            # No source owner to count from: the issuer limit alone, as a
            # view before the package is admitted.
            return coverage_units(scope.ordered_entity_ids, priority_rank=scope.priority_rank)
        sealed = self._sealed_run(scope, evidence_as_of=evidence_as_of)
        if sealed is not None:
            # A run's own acquisition seals plans at its cutoff, and the count read "at or before
            # the cutoff" would then move under the run: its units are re-derived from the run it
            # sealed, never from the plans it left (seen on the book journey: the packet of a
            # nine-unit run refused as another book's unit once its own plans packed the same cutoff
            # into eight).
            return tuple(unit.ordered_entity_ids for unit in sealed.units)
        if evidence_as_of is None:
            evidence_as_of = self.clock()
        counted = self._source_counts(scope, evidence_as_of=evidence_as_of, carry=False)
        return coverage_units(
            scope.ordered_entity_ids,
            priority_rank=scope.priority_rank,
            source_counts=counted.counts,
            weight_rank={issuer.entity_id: issuer.weight_rank for issuer in scope.selected_issuers},
            unpacked=counted.unpacked,
        )

    def _unit_obligations(
        self, scope: PortfolioIssuerScope, *, evidence_as_of: datetime
    ) -> dict[tuple[str, ...], tuple[str, AlternativeEvidenceResearchObligation]]:
        """One (unit id, obligation) per unit of this scope at this cutoff, keyed by
        the unit's issuers, in execution order. A book that fits one unit has one."""

        if not scope.selected_issuers:
            return {}
        key = (scope.scope_hash, evidence_as_of)
        cached = self._unit_obligation_cache.get(key)
        if cached is None:
            units = self._units(scope, evidence_as_of=evidence_as_of)
            ids = coverage_unit_ids(units)
            cached = {
                entities: (
                    ids[entities],
                    project_unit_obligation(
                        ordered_entity_ids=entities,
                        evidence_as_of=evidence_as_of,
                        approved_source_families=self.evidence_policy.approved_source_families,
                    ),
                )
                for entities in units
            }
            self._unit_obligation_cache[key] = cached
        return cached

    # Evidence.

    def _publication_question(
        self, *, resolved: ResolvedBookScope, publication: AlternativeEvidenceAnalysisPublication
    ) -> ResolvedEvidenceQuestion | None:
        """Rebuild a publication's question against the scope held now."""

        request = self.artifacts.load(
            "requests", publication.request_hash, AlternativeEvidenceRequest
        )
        if not self.evidence_policy.matches(request):
            return None
        unit = self._unit_obligations(resolved.scope, evidence_as_of=request.evidence_as_of).get(
            tuple(request.ordered_entity_ids)
        )
        if unit is None or publication.obligation_hash != unit[1].obligation_hash:
            return None
        return ResolvedEvidenceQuestion(resolved=resolved, obligation=unit[1])

    def eligible_evidence(
        self, resolved: ResolvedBookScope
    ) -> tuple[tuple[ResolvedEvidenceQuestion, AlternativeEvidenceAnalysisPublicationView], ...]:
        """Every current analysis that answers this book's scope, newest first.

        What a person is choosing between. Expired analyses are left out because
        selecting one could not produce a review anyway.
        """

        service = self.evidence_publications
        if service is None:
            return ()
        now = self.clock()
        found: list[_QuestionRecord] = []
        for publication in analysis_records(
            self.artifacts, self._publication_days(), now - CURRENT_WITHIN
        ):
            if service.standing(publication, now=now) != "CURRENT":
                continue
            question = self._publication_question(resolved=resolved, publication=publication)
            if question is not None:
                found.append((question, publication))
        found.sort(key=lambda value: value[1].published_at, reverse=True)
        return tuple(
            (question, service.replay(publication.publication_hash, now=now))
            for question, publication in found
        )

    def select_evidence(
        self,
        *,
        selector: BookSelector,
        analysis_publication_hash: str,
        chosen_by: str = "HUMAN",
    ) -> tuple[AdmittedEvidenceSelection, SealedBook]:
        """Record which analysis this book's review is to be read against.

        Refuses anything that could not produce a truthful review: a publication
        this scope's question does not match, or one that is no longer current.
        The record is appended, never overwritten, so the previous answer and
        both publications remain readable. Returns the record and the verified book
        it was recorded for, whose subject names the strategy a date's review road runs.
        """

        resolved = self.resolve_book(selector)
        eligible = {
            view.publication.publication_hash: (question, view)
            for question, view in self.eligible_evidence(resolved)
        }
        chosen = eligible.get(analysis_publication_hash)
        if chosen is None:
            raise PortfolioEvidenceReviewError(
                "product_host.evidence_selection_not_eligible:" + analysis_publication_hash[:12]
            )
        if chosen_by not in {"HUMAN", "INSTALLED_AGENT", "EXTERNAL_AUTOMATION"}:
            raise PortfolioEvidenceReviewError("product_host.evidence_selection_actor_invalid")
        question, _view = chosen
        selection = seal_portfolio_evidence_contract(
            AdmittedEvidenceSelection,
            "selection_hash",
            issuer_scope_hash=resolved.scope.scope_hash,
            analysis_publication_hash=analysis_publication_hash,
            evidence_as_of=question.obligation.evidence_as_of,
            chosen_at=self.clock(),
            chosen_by=chosen_by,
        )
        self.artifacts.publish(SELECTIONS_CATEGORY, selection.selection_hash, selection)
        return selection, resolved.book

    def _select_unit_evidence(
        self, resolved: ResolvedBookScope
    ) -> dict[tuple[str, ...], _CurrentEvidenceSelection]:
        """Select explicit/unique current evidence for every unit, without
        re-deriving any cutoff.

        Keyed by the unit's issuers, in execution order. Each unit is answered
        by the rule one request always had: the explicitly selected
        publication where it answers this unit; else the one current
        publication; two current publications are refused, not resolved,
        unless the newest recorded selection among this unit's publications
        names one of them; else the newest publication that is not current,
        so the state can say which analysis it is and why; else nothing.
        """

        units = self._units(resolved.scope)
        service = self.evidence_publications
        if service is None:
            return {entities: _CurrentEvidenceSelection(disposition="ABSENT") for entities in units}
        now = self.clock()
        current: dict[tuple[str, ...], list[_QuestionRecord]] = {entities: [] for entities in units}
        stale: dict[tuple[str, ...], _QuestionRecord] = {}
        answers: dict[tuple[str, ...], _CurrentEvidenceSelection] = {}
        if self.selected_analysis_publication_hash is not None:
            view = service.replay(self.selected_analysis_publication_hash, now=now)
            question = self._publication_question(resolved=resolved, publication=view.publication)
            if question is None:
                raise PortfolioEvidenceReviewError(
                    "product_host.evidence_review_selected_publication_off_scope"
                )
            answers[question.obligation.ordered_entity_ids] = _CurrentEvidenceSelection(
                disposition=str(view.current_eligibility), question=question, evidence=view
            )
        # Chosen from the records, newest first: every current analysis is asked its question, one
        # that is not current only while a unit has no answer yet (X2) -- a question reads its
        # request and its day's run. Only a record of the last TTL can be current; an older one is
        # read only while a unit still waits, day by day (Z2).
        records = sorted(
            analysis_records(self.artifacts, self._publication_days(), now - CURRENT_WITHIN),
            key=lambda value: value.published_at,
            reverse=True,
        )
        by_hash = {value.publication_hash: value for value in records}
        eligibility = {
            value.publication_hash: service.standing(value, now=now) for value in records
        }
        asked: dict[str, tuple[str, ...] | None] = {}
        questions: dict[str, ResolvedEvidenceQuestion] = {}

        def unit_of(publication_hash: str) -> tuple[str, ...] | None:
            if publication_hash not in asked:
                question = self._publication_question(
                    resolved=resolved, publication=by_hash[publication_hash]
                )
                asked[publication_hash] = None
                if question is not None and question.obligation.ordered_entity_ids in current:
                    questions[publication_hash] = question
                    asked[publication_hash] = question.obligation.ordered_entity_ids
            return asked[publication_hash]

        for publication in records:
            key = (
                unit_of(publication.publication_hash)
                if eligibility[publication.publication_hash] == "CURRENT"
                else None
            )
            if key is not None and key not in answers:
                current[key].append((questions[publication.publication_hash], publication))
        waiting = {key for key in units if key not in answers and not current[key]}
        for publication in analysis_records_newest_first(
            self.artifacts, self._publication_days(), by_hash, waiting=waiting
        ):
            eligibility.setdefault(
                publication.publication_hash, service.standing(publication, now=now)
            )
            if not waiting:
                break
            # Published under an authority this workspace has rotated past, or
            # current and already counted.
            if eligibility[publication.publication_hash] in {None, "CURRENT"}:
                continue
            key = unit_of(publication.publication_hash)
            if key in waiting:
                # The newest analysis that is not current, whatever the reason: its eligibility says
                # whether it expired or was sealed under a superseded contract.
                stale[key] = (questions[publication.publication_hash], publication)
                waiting.discard(key)
        recorded = recorded_selections(self.artifacts, resolved.scope.scope_hash)
        for key in units:
            if key in answers:
                continue
            candidates = current[key]
            if len(candidates) > 1:
                # A person may already have answered this for the unit. That answer is read here
                # rather than at composition, so it survives a restart: the newest record among this
                # unit's publications, and it must name one that is current.
                named = next(
                    (
                        value.analysis_publication_hash
                        for value in recorded
                        if value.analysis_publication_hash in by_hash
                        and unit_of(value.analysis_publication_hash) == key
                    ),
                    None,
                )
                chosen = [
                    value
                    for value in candidates
                    if named is not None and value[1].publication_hash == named
                ]
                if len(chosen) != 1:
                    raise EvidenceSelectionAmbiguous(
                        "product_host.evidence_review_evidence_ambiguous:"
                        + ",".join(sorted(value.publication_hash[:12] for _, value in candidates))
                    )
                candidates = chosen
            answer = candidates[0] if candidates else stale.get(key)
            if answer is None:
                answers[key] = _CurrentEvidenceSelection(disposition="ABSENT")
                continue
            view = service.replay(answer[1].publication_hash, now=now)
            answers[key] = _CurrentEvidenceSelection(
                disposition=str(view.current_eligibility), question=answer[0], evidence=view
            )
        return {key: answers[key] for key in units}

    def current_evidence(
        self, *, question: ResolvedEvidenceQuestion
    ) -> AlternativeEvidenceAnalysisPublicationView | None:
        """The one current publication answering this exact obligation, or nothing."""

        now = self.clock()
        matches = current_answers(self, {question.obligation.obligation_hash}, now=now)
        if len(matches) > 1:
            raise EvidenceSelectionAmbiguous(
                "product_host.evidence_review_evidence_ambiguous:"
                + ",".join(sorted(value.publication_hash[:12] for value in matches))
            )
        service = self.evidence_publications
        return service.replay(matches[0].publication_hash, now=now) if service and matches else None

    def _obligation_matches_scope(
        self,
        *,
        obligation: AlternativeEvidenceResearchObligation,
        request: AlternativeEvidenceRequest,
        scope: PortfolioIssuerScope,
    ) -> bool:
        if request.evidence_as_of != obligation.evidence_as_of or not (
            self.evidence_policy.matches(request)
        ):
            return False
        unit = self._unit_obligations(scope, evidence_as_of=obligation.evidence_as_of).get(
            tuple(request.ordered_entity_ids)
        )
        return unit is not None and unit[1].obligation_hash == obligation.obligation_hash

    def _run_covers_scope(self, task: TaskRecord, scope: PortfolioIssuerScope) -> bool:
        """Whether a coverage Task's run is the work this scope is owed: the same
        issuers under the admitted policy, whatever the book's weights were --
        except that a run of one unit asks its question in the book's priority
        order, so another order is another question."""

        adapter = self.evidence_task_adapter
        if adapter is None:
            return False
        run = adapter.run_of(task)
        if run is None:
            return False
        # The holdings with nothing new to read are the run's too, named beside its units rather
        # than packed into them.
        packed = tuple(entity for entity in scope.ordered_entity_ids if entity not in run.unpacked)
        return (
            run.covered_entity_ids == set(scope.ordered_entity_ids)
            and bool(run.units)
            and (len(run.units) > 1 or tuple(run.units[0].ordered_entity_ids) == packed)
            and self.evidence_policy.matches(run.units[0].request)
        )

    def _run_tasks(
        self, scope: PortfolioIssuerScope | None, *, evidence_as_of: datetime | None = None
    ) -> Iterator[TaskRecord]:
        """Every coverage Task of this scope's issuers, or of any book without
        one -- at this cutoff, when one is named -- newest first, whatever
        became of it. Each run is read
        as the caller reaches it, and a Task at another cutoff is passed over
        by the cutoff its input names, so a caller reads the runs it wants,
        not one a day (X2)."""

        adapter = self.evidence_task_adapter
        if adapter is None:
            return
        tasks = sorted(
            (
                task
                for task in self.session.task_control_registry.tasks()
                if task.task_kind == adapter.task_kind
                and task.input.payload.get("purpose") == COVERAGE_RUN_PURPOSE
                and (
                    evidence_as_of is None
                    or datetime.fromisoformat(str(task.input.payload["evidence_as_of"]))
                    == evidence_as_of
                )
            ),
            key=lambda task: (task.updated_at, str(task.task_id)),
            reverse=True,
        )
        yield from (task for task in tasks if scope is None or self._run_covers_scope(task, scope))

    def active_evidence_refresh(self, *, scope: PortfolioIssuerScope) -> TaskSafeProjection | None:
        """The Alternative Evidence Task this scope is currently owed, if any.

        Read from Task Control's own safe projection -- the same one the
        dispatcher reports -- rather than from a flag this application keeps.
        `RECOVERY_REQUIRED` counts as in progress because the work is still owed.
        """
        latest = self._active_refresh_task(scope=scope)
        if latest is None:
            return None
        return self.session.task_control_registry.safe_projection(latest.task_id)

    def _active_refresh_task(self, *, scope: PortfolioIssuerScope) -> TaskRecord | None:
        """The newest Alternative Evidence Task still owed for this scope's
        issuers under the admitted policy, from Task Control's records."""

        active = {TaskLifecycle.QUEUED, TaskLifecycle.RUNNING, TaskLifecycle.RECOVERY_REQUIRED}
        registry = self.session.task_control_registry
        owed = []
        for task in registry.tasks():
            if (
                task.task_kind != AlternativeEvidenceDocumentTaskAdapter.task_kind
                or task.lifecycle not in active
            ):
                continue
            if task.input.payload.get("purpose") == COVERAGE_RUN_PURPOSE:
                if self._run_covers_scope(task, scope):
                    owed.append(task)
                continue
            raw_obligation = task.input.payload.get("obligation")
            raw_request = task.input.payload.get("request")
            if raw_obligation is None or raw_request is None:
                continue
            if self._obligation_matches_scope(
                obligation=AlternativeEvidenceResearchObligation.model_validate(raw_obligation),
                request=AlternativeEvidenceRequest.model_validate(raw_request),
                scope=scope,
            ):
                owed.append(task)
        if not owed:
            return None
        return max(owed, key=lambda task: (task.updated_at, str(task.task_id)))

    def evidence_selection_label(
        self, *, obligation_hash: str, publication_hash: str
    ) -> EvidenceSelectionLabel:
        """How the analysis behind this review came to be the one. Derived from the store.

        A sibling answer to the same obligation sealed under an authority this
        workspace has rotated past is not a candidate: it is excluded, as the
        section's other readers exclude it, so one orphaned publication never
        closes the section over a current one. The reviewed publication itself
        still refuses by name when it is the orphan.
        """

        service = self._require_evidence_publications()
        now = self.clock()
        current = []
        records = {
            value.publication_hash: value
            for value in analysis_records(
                self.artifacts, self._publication_days(), now - CURRENT_WITHIN
            )
        }
        if publication_hash not in records:
            # The reviewed analysis is read whatever its day: it refuses by
            # name when it is the orphan.
            with suppress(FileNotFoundError):
                records[publication_hash] = self.artifacts.load(
                    "analysis-publications",
                    publication_hash,
                    AlternativeEvidenceAnalysisPublication,
                )
        for publication in records.values():
            if publication.obligation_hash != obligation_hash:
                continue
            request = self.artifacts.load(
                "requests", publication.request_hash, AlternativeEvidenceRequest
            )
            if not self.evidence_policy.matches(request):
                continue
            if publication.publication_hash == publication_hash:
                # The reviewed analysis is replayed, and refuses by name when
                # it is the orphan; a sibling counts by its record.
                if service.replay(publication_hash, now=now).is_current:
                    current.append(publication)
            elif service.standing(publication, now=now) == "CURRENT":
                current.append(publication)
        chosen = next(
            (value for value in current if value.publication_hash == publication_hash), None
        )
        if chosen is None:
            raise PortfolioEvidenceReviewError("product_host.evidence_review_selection_not_current")
        if len(current) == 1:
            return "UNIQUE_CURRENT"
        if any(value.published_at > chosen.published_at for value in current):
            return "EXPLICIT_OLDER_CURRENT_SELECTION"
        return "EXPLICIT_CURRENT_SELECTION"

    def offered_installs(self) -> list[list[str]]:
        """Every exact install this book offers under the person's daily consent."""
        from .evidence_review_workspace import EVIDENCE_INSTALL_TASK_KIND  # lazy: not at start

        book = self.default_selector(None)
        quiet = [
            task.input.payload["arguments"]
            for task in self.session.task_control_registry.tasks()
            if task.task_kind == EVIDENCE_INSTALL_TASK_KIND
            and stopped_quiet(self.workspace, task.task_id, task.failure_code)
        ]
        return source_offered_installs(self.workspace, self.opened(book), book, quiet)

    def _delegated_install(self, answer: dict[str, object], caller: str) -> dict[str, object]:
        """The answer, with the caller's first-use delegation named beside its offered install
        only where the Host would admit that exact install under it now (`install_delegation`):
        never past the person's stop or their consent, and never once the goal no longer
        delegates. The road downloads packs on that name."""
        offered = cast(dict[str, Any], answer.get("next_requests") or {}).get("install")
        if not isinstance(offered, dict):
            return answer
        delegation = self.install_delegation(str(offered["evidence_setup"]), caller)
        return answer if delegation is None else {**answer, "delegation": delegation}

    def next_install(self, way: dict[str, Any], task_id: UUID, code: str) -> dict[str, Any]:
        """A stopped install's way on: its counts, what each issuer it named came to, and the next
        issuers where every index answered and none names a report to read."""
        if not code.startswith(ISSUERS_SHORT):
            return way
        if stop := install_stop(self.workspace, task_id):
            code = stop["failure_code"]
            way = {**way, **refusal_words(code), "issuer_coverage": stop["issuer_coverage"]}
        if not found_quiet(code):
            return way
        book, task = self.default_selector(None), self.session.task_control_registry.task(task_id)
        return quiet_install(way, self.workspace, self.opened(book), book, task.input)

    def opened(self, book: BookSelector | None) -> SealedBook | None:
        """The book as sealed, or None where none is named or it cannot be opened yet."""
        with suppress(PortfolioEvidenceReviewError, TaskNotFoundError):
            return None if book is None else self._open_book(self.inputs(), book)
        return None

    def _resumable_preparation(
        self, selector: BookSelector, scope: PortfolioIssuerScope, *, now: datetime
    ) -> tuple[TaskRecord, AlternativeEvidenceCoverageRun] | None:

        return resumable_preparation(
            self,
            scope,
            now=now,
            matches=lambda subject: (
                EvidenceTaskAdmission.model_validate(subject).selector == selector.request_fields()
            ),
        )

    def review_offer(
        self,
        selector: BookSelector | None,
        *,
        book: SealedBook | None = None,
        read_newest: Callable[[UUID], dict[str, object]] | None = None,
    ) -> dict[str, dict[str, Any]]:
        """Read the one way onto an available review road for this sealed subject."""
        chosen = self.default_selector(selector)
        if chosen is None or not self.has_evidence_authority:
            return {}
        if chosen.update_task_id is None and chosen.result_hash is None:
            return {}
        update, book_task = None, None
        if chosen.update_task_id is not None:
            book = book if book is not None else self.opened(chosen)
            subject = None if book is None else book.update_subject
            if (
                subject is None
                or subject.update_task_id != chosen.update_task_id
                or subject.position_basis != chosen.position_basis
            ):
                return {}
            task = self.session.task_control_registry.task(subject.update_task_id)
            if task.task_kind != ADVANCEMENT_TASK_KIND:
                return {}
            newest = (read_newest or self._newest_book)(subject.update_task_id)
            raw = newest.get("publication")
            if not isinstance(raw, dict) or newest.get("publication_is_previous") is not False:
                return {}
            # Both the exact book read and the road derive basis from this publication.
            if (
                raw.get("publication_hash") or raw.get("content_hash")
            ) != subject.update_publication_hash:
                return {}
            package, update = subject.strategy_package_id, str(subject.update_task_id)
        else:
            assert chosen.result_hash is not None
            active = self.active_review_book(chosen.result_hash)
            if active is None:
                return {}
            package, book_task = active
            book = book if book is not None else self.opened(chosen)
        if book is None:
            return {}
        days = self._review_days(None)
        if any(
            self._book_publications(book, group) for group in ((None,) if days is None else days)
        ):
            return {}
        if (road_id := self.open_review_road(package, update, book_task)) is not None:
            return {"review": {"operation": "ROAD_RUN", "road_id": road_id}}
        from .research_experiment_plan import review_road_start  # lazy: the road's input shape

        return {"review": review_road_start(update, package, book_task_id=book_task)}

    def preview_evidence(
        self, selector: BookSelector | None = None, *, caller: str = "HUMAN", name_day: bool = True
    ) -> dict[str, object]:
        """Explain source preparation independently of optional managed inference."""
        from .retrieval_recipe import retrieval_recipe_view  # lazy: not at start

        read_newest = cache(self._newest_book)

        def said(body: dict[str, object]) -> dict[str, object]:
            return (
                self.said_of_its_day(selector, body, read_newest=read_newest) if name_day else body
            )

        self.refresh_source()
        chosen = self._review_selector(selector)
        if isinstance(chosen, ReviewOutcome):
            book = self.default_selector(selector)
            opened = self.opened(book) if chosen.disposition == SOURCE_MISSING else None
            missing = prerequisites_missing(
                self.workspace,
                chosen.disposition,
                chosen.detail,
                next_requests=chosen.next_requests,
                book=book,
                opened=opened,
                listings=None if opened is None else book_listing_count(opened),
                scope=self._acquisition_scope,
            )
            return said(self._delegated_install(missing, caller))
        adapter = self.evidence_task_adapter
        if adapter is None or self.evidence_publications is None:
            sealed = self.opened(chosen)
            absent = adapter_absent(self.workspace, chosen, sealed)
            offered = cast(dict[str, object], absent.get("next_requests") or {})
            absent["next_requests"] = {
                **offered,
                **self.review_offer(chosen, book=sealed, read_newest=read_newest),
            }
            return said(self._delegated_install(absent, caller))
        if matter_selection_retired(self.evidence_policy.matter_selection):
            return said(
                {
                    "status": "EVIDENCE_PREREQUISITES_MISSING",
                    "failure_code": "alternative_evidence.matter_selection_policy_retired",
                    "explanation": RETIRED_SELECTION_EXPLANATION,
                    "next_action": "REINSTALL_THE_AUTHORITY_UNDER_THE_INTEGRATED_SELECTION",
                    "next_requests": {"workspace": {"operation": "WORKSPACE_SHOW"}},
                    "setup": evidence_setup(self.workspace, rebind=True),
                    "matter_selection": self.evidence_policy.matter_selection_view(),
                    "claim": "No Task, acquisition or model work performed.",
                }
            )
        now = self.clock()
        coverage = self.resolve_coverage(chosen, evidence_as_of=now, prepare_only=True, resume=True)
        resolved, run = coverage.resolved, coverage.run
        scope = resolved.scope
        resources = adapter.resources
        recorded = tuple(
            value
            for value in resources.recorded_documents
            if value.entity_id in scope.ordered_entity_ids
        )
        # Fix this cutoff so later submission is the same preparation; packing reads filing indices.
        request = self.evidence_policy.run_request(run)
        selector_fields = chosen.request_fields()
        next_requests: dict[str, dict[str, str]] = {}
        resumable = self._resumable_preparation(chosen, scope, now=now)
        if resumable is not None:
            next_requests["resume"] = {"operation": "STATUS", "task_id": str(resumable[0].task_id)}
        prepared_task_id: str | None = None
        intent = coverage_intent_hash(run, policy=request)
        units_body, units_prepared = preview_units(
            adapter, run, selector_fields, next_requests, now=now
        )
        next_requests.update(resume_offers(self, chosen, resumable))
        completed = adapter.completed_run(run, now=now)
        if completed is not None:
            prepared_task_id = str(completed.task_id)
        binding = preview_binding(run, scope)
        inventory = adapter.source_inventory(
            run, recorded, mode=self.evidence_policy.mode, ciks=self._issuer_ciks()
        )
        floor = resources.minimum_entity_coverage
        short = units_short_of_sources(inventory, self.evidence_policy.mode, floor=floor)
        # Offered if a unit can prepare or all holdings carry, else its ways are the
        # person's; live reads the index.
        source_ready = (
            len(short) < len(run.units) + len(run.carried) * (not run.units)
            if self.evidence_policy.mode is AlternativeEvidenceMode.RECORDED
            else resources.live_source is not None
        )
        coverage_body: dict[str, object] = {
            "unit_limit": run.unit_limit,
            "unit_count": len(run.units),
            "units_prepared": units_prepared,
            "units": units_body,
            "units_short_of_sources": short,
            **self._packing_view(run, scope),
        }
        ways: dict[str, object] = {}
        if short:
            awaiting_consent = self._awaiting_sec_consent()
            if awaiting_consent:
                source_ready = False
                next_requests["network"] = {"operation": "NETWORK_ACCESS"}
            ways = {
                # Said before any run, not learnt from a failed coverage.
                "source_limit": (
                    "This Host reads only the documents the workspace holds (RECORDED), and a "
                    "unit is prepared only when enough of its issuers hold one for the installed "
                    f"floor of {floor:.0%}: {len(short)} of {len(run.units)} units fall short and "
                    "would fail with the codes `coverage.units_short_of_sources` names, beside "
                    "the issuers without a source. Official SEC acquisition, the person's "
                    "decision, reads every holding's filing index at one cutoff; a package "
                    "covers at most one unit (`source_ways`)."
                ),
                "source_ways": source_ways(
                    self.workspace,
                    entities=run.units[0].ordered_entity_ids if len(run.units) == 1 else None,
                    book=chosen,
                    refusal=self.source_refusal(),
                    delegation=self.network_delegation(caller),
                    now=self.clock(),
                ),
                "acquisition_scope": self._acquisition_scope(len(scope.ordered_entity_ids)),
            }
            if not source_ready:
                # The book cannot be reviewed under these sources: said, with its ways on.
                ways |= {
                    "failure_code": _SEC_CONSENT_REQUIRED
                    if awaiting_consent
                    else "alternative_evidence.book_sources_short",
                    "next_action": short_source_action(ways, self.network_delegation(caller)),
                }
        network_refusal = self._source_acquisition_refusal(
            evidence_as_of=run.evidence_as_of, caller=caller
        )
        if network_refusal is not None:
            reusable = (
                completed is not None
                or self._refresh_in_flight(scope, prepare_only=True) is not None
            )
            if not reusable:
                source_ready = False
                ways |= {
                    "failure_code": network_refusal.failure_code,
                    "detail": network_refusal.detail,
                    "network_access": network_refusal.network_access,
                    "source_network_access": network_refusal.source_network_access,
                    "source_ways": network_refusal.source_ways,
                }
                next_requests.update(network_refusal.next_requests or {})
        if source_ready:
            next_requests["prepare"] = {
                "operation": "EVIDENCE_PREPARE",
                **selector_fields,
                "evidence_as_of": run.evidence_as_of.isoformat(),
                "preparation_binding_hash": intent,
            }
        units_word = "unit" if len(run.units) == 1 else "units"
        body: dict[str, object] = {
            "status": "EVIDENCE_PREPARATION_READY"
            if source_ready
            else "EVIDENCE_PREREQUISITES_MISSING",
            "book": asdict(self._book_projection(resolved)),
            "scope": scope.model_dump(mode="json"),
            "coverage": coverage_body,
            "source_mode": self.evidence_policy.mode.value,
            "approved_source_families": list(self.evidence_policy.approved_source_families),
            "recorded_candidate_count": len(recorded),
            "source_inventory": inventory,
            **ways,
            "source_candidates": [
                {
                    "entity_id": value.entity_id,
                    "revision": value.revision,
                    "available_at": value.available_at.isoformat(),
                    "document_type": value.document_type,
                }
                for value in recorded
            ],
            "source_work": "RECORDED_LOCAL_READ"
            if self.evidence_policy.mode is AlternativeEvidenceMode.RECORDED
            else "EXPLICITLY_ADMITTED_OFFICIAL_ACQUISITION",
            "matter_selection": self.evidence_policy.matter_selection_view(),
            "managed_model_required": False,
            "retrieval": retrieval_recipe_view(adapter.runtime.retrieval.index_spec),
            "work_estimate": (
                f"One Task of {len(run.units)} bounded source/canonicalization/retrieval "
                f"{units_word} of at most {run.unit_limit} issuers, in priority order; "
                "no analyst or CRO inference. Candidate count is not accepted document "
                "count; time and size estimates are unavailable. The matter selection "
                "reads under one per-session allowance and leaves its pending scope "
                "explicit; see matter_selection."
            ),
            "evidence_as_of": run.evidence_as_of.isoformat(),
            "acquisition_deadline": request.acquisition_deadline.isoformat(),
            "preparation_binding_hash": intent,
            "preparation_binding": binding,
            "prepared_task_id": prepared_task_id,
            **(
                {
                    "resumable_preparation": {
                        "task_id": str(resumable[0].task_id),
                        "evidence_as_of": resumable[1].evidence_as_of.isoformat(),
                        "preparation_binding_hash": coverage_intent_hash(
                            resumable[1], policy=self.evidence_policy.run_request(resumable[1])
                        ),
                    }
                }
                if resumable is not None
                else {}
            ),
            # A one-unit book's check is the book's; a wider book's are per unit (`coverage.units`).
            "source_check": units_body[0]["source_check"] if len(units_body) == 1 else None,
            "admission": self._admission_view(),
            "campaign": self._campaign_view(),
            "reuse": adapter.reuse_view(
                [
                    (str(unit["prepared_task_id"]), cast("str | None", unit["prepared_unit_id"]))
                    for unit in units_body
                    if unit["prepared_task_id"] is not None
                ]
            ),
            "next_requests": {
                **unanswered(next_requests, coverage.answered),
                **self.review_offer(chosen, book=resolved.book, read_newest=read_newest),
            },
            "claim": (
                "Preview performs no acquisition and grants no source/network permission. "
                "Preparation revalidates current authority and dates at submission; the "
                "captured intent is reused while its packet reads, and a request without "
                "it prepares as of the moment it is submitted."
            ),
        }
        return said(body)

    def _acquisition_scope(self, issuers: int) -> dict[str, object]:
        """What official acquisition of a book's issuers takes under the workspace's consent."""
        return acquisition_scope(
            issuers, evidence_source_consent(self.workspace), issuers_per_unit=UNIT_LIMIT
        )

    def _packing_view(
        self, run: AlternativeEvidenceCoverageRun, scope: PortfolioIssuerScope
    ) -> dict[str, object]:
        """How the run's units were packed: each issuer's logical source count
        and its basis, the rule, and the capacity every unit's selections were
        packed under -- so a reader sees that an issuer's filings were decided
        by its own policy, never by how many issuers share its unit."""

        basis = self._source_counts(scope, evidence_as_of=run.evidence_as_of).basis
        return {
            "packing": {
                "rules_id": run.packing_rules_id,
                "document_capacity_per_unit": ADMITTED_DOCUMENT_CAPACITY,
                "issuer_limit_per_unit": run.unit_limit,
                "source_counts": dict(run.source_counts),
                "source_count_basis": basis,
                "nothing_filed": list(run.nothing_filed),
                **({"unread": {o.entity_id: o.told for o in run.unread}} if run.unread else {}),
                "carried": list(run.carried),
                # Evidence carries by issuer; a reader of the carry checks it by listing.
                "issuer_listings": {
                    issuer.entity_id: list(issuer.listing_ids) for issuer in scope.selected_issuers
                },
                "read_earlier": len(run.read_filings),
                "rule": (
                    "An issuer's recent filings are selected under its own policy budget "
                    "before the units are packed; the units are packed heaviest holding first "
                    "under the issuer limit and the admitted document set, and a holding whose "
                    "filing index holds nothing in the window is named, not packed. A filing an "
                    "earlier analysis read is not read again while it stays in the window: its "
                    "findings carry, and a holding with nothing new is carried, not packed. A "
                    "unit whose selections still exceed the set defers filings by name at "
                    "acquisition."
                ),
            }
        }

    def refresh_evidence(
        self,
        *,
        dispatcher: LocalBackgroundDispatcher,
        selector: BookSelector | None = None,
        evidence_as_of: datetime | None = None,
        prepare_only: bool = False,
        preparation_binding_hash: str | None = None,
        caller: str = "HUMAN",
    ) -> ReviewOutcome:
        """`Refresh evidence`, all the way through: book, scope, request, Task.

        A preparation names its cutoff. Given none, the cutoff is the moment of submission and the
        request is new. Given the cutoff and binding a preview handed out, the request is that
        captured intent: a completed preparation for it is reused while its packet still reads,
        whatever the clock says now; a binding that no longer describes this workspace (scope,
        source package, policy or permission moved) is refused by the part that moved.
        """
        if not self.refresh_source():
            return self._source_pending()
        chosen = self.default_selector(selector)
        if chosen is None:
            return ReviewOutcome(
                disposition="REFUSED_NO_BOOK_TO_REVIEW",
                detail="This workspace holds no sealed book to review yet.",
            )
        if not self.has_evidence_authority:
            return ReviewOutcome(
                disposition="REFUSED_NO_ADMITTED_EVIDENCE_AUTHORITY",
                detail="No issuer registry and listing authority are admitted for this workspace.",
            )
        if not prepare_only and not self.model_authority_admitted:
            return ReviewOutcome(
                disposition="REFUSED_MODEL_AUTHORITY_NOT_ADMITTED",
                failure_code="evidence_review.model_authority_not_admitted",
                detail=cast(str, worded("evidence_review.model_authority_analyst.detail")),
                next_requests=self.review_offer(chosen)
                or {"evidence_state": {"operation": "EVIDENCE_CRO", **chosen.request_fields()}},
            )
        if self.evidence_task_adapter is None or self.evidence_publications is None:
            return ReviewOutcome(
                disposition="REFUSED_NO_ADMITTED_EVIDENCE_RUNTIME",
                detail=(
                    "This workspace has no admitted evidence runtime, so a refresh has "
                    "nothing to acquire with."
                ),
            )
        if matter_selection_retired(self.evidence_policy.matter_selection):
            return ReviewOutcome(
                disposition="REFUSED_MATTER_SELECTION_RETIRED",
                detail=RETIRED_SELECTION_EXPLANATION,
                failure_code="alternative_evidence.matter_selection_policy_retired",
            )
        now = self.clock()
        scope = self.resolve_book(chosen).scope
        if (
            evidence_as_of is None
            or next(self._run_tasks(scope, evidence_as_of=evidence_as_of), None) is None
        ) and self._refresh_in_flight(scope, prepare_only=prepare_only):
            # Before the index is read again; a captured intent still has to hold.
            if preparation_binding_hash is not None:
                held = self.resolve_coverage(
                    chosen, evidence_as_of=evidence_as_of or now, prepare_only=prepare_only
                ).run
                if preparation_binding_hash != coverage_intent_hash(
                    held, policy=self.evidence_policy.run_request(held)
                ):
                    return self._run_binding_refusal(
                        preparation_binding_hash,
                        chosen,
                        run=held,
                        preview={"operation": "EVIDENCE_PREVIEW", **chosen.request_fields()},
                    )
            joined = self._join_in_flight(
                scope, prepare_only=prepare_only, selector=chosen, explicit=selector is not None
            )
            if joined is not None:
                return joined
        try:
            coverage = self.resolve_coverage(
                chosen,
                evidence_as_of=evidence_as_of or now,
                prepare_only=prepare_only,
                read_inventory=True,
            )
        except PortfolioEvidenceReviewError as error:
            refusal = self._source_acquisition_refusal(
                evidence_as_of=evidence_as_of or now, caller=caller
            )
            if refusal is None or str(error) != refusal.failure_code:
                raise
            return refusal
        preview = {
            "operation": "EVIDENCE_PREVIEW",
            **chosen.request_fields(),
        }
        with span("write", "admission"):
            return self._refresh_coverage(
                dispatcher=dispatcher,
                coverage=coverage,
                preparation_binding_hash=preparation_binding_hash,
                preview=preview,
                now=now,
                selector=chosen,
                caller=caller,
                explicit=selector is not None,
            )

    def _refresh_in_flight(
        self, scope: PortfolioIssuerScope, *, prepare_only: bool
    ) -> ReviewOutcome | None:
        """The book's preparation in flight (`preparation_in_flight`), as a request's answer."""

        held = preparation_in_flight(self, scope, prepare_only=prepare_only)
        return None if held is None else self._joined(*held)

    def _joined(self, active: TaskRecord, run: AlternativeEvidenceCoverageRun) -> ReviewOutcome:
        projection = self.session.task_control_registry.safe_projection(active.task_id)
        return ReviewOutcome(
            disposition="REUSED_IN_FLIGHT",
            detail=(
                "This book's preparation is already "
                f"{projection.lifecycle.value.lower().replace('_', ' ')}; this request "
                "joins it instead of acquiring the same sources twice."
            ),
            task_id=active.task_id,
            lifecycle=projection.lifecycle.value,
            evidence_as_of=run.evidence_as_of,
        )

    def _join_in_flight(
        self,
        scope: PortfolioIssuerScope,
        *,
        prepare_only: bool,
        selector: BookSelector,
        explicit: bool,
    ) -> ReviewOutcome | None:
        """Join the preparation in flight, recording this book as a subject of its Task."""
        joined = self._refresh_in_flight(scope, prepare_only=prepare_only)
        if joined is not None and joined.task_id is not None:
            self.record_task_admission(
                joined.task_id,
                selector,
                now=self.clock(),
                explicit=explicit,
                book=self.resolve_book(selector).book,
            )
        return joined

    def _refresh_coverage(
        self,
        *,
        dispatcher: LocalBackgroundDispatcher,
        coverage: ResolvedCoverage,
        preparation_binding_hash: str | None,
        preview: dict[str, str],
        now: datetime,
        selector: BookSelector,
        explicit: bool,
        caller: str = "HUMAN",
    ) -> ReviewOutcome:
        """Admit a book's run, or reuse its completion.

        The captured intent is what a person approved (`coverage_intent_hash`:
        the book, the cutoff, the policy, the package and the permissions) --
        what a preview hands out and a later submission names; the packing is
        the Host's, from the filing index read at this cutoff. A run whose every unit completed
        and still reads is reused whole; a run some of whose units failed or
        expired is admitted again, and the adapter carries every unit that
        did complete -- in any run, or in a single preparation admitted
        before coverage runs were introduced -- into it instead of preparing it
        twice.
        """

        adapter = self.evidence_task_adapter
        assert adapter is not None
        run = coverage.run
        if (
            (coverage.prepare_only or not run.units)
            and preparation_binding_hash is not None
            and preparation_binding_hash
            != (coverage_intent_hash(run, policy=self.evidence_policy.run_request(run)))
        ):
            return self._run_binding_refusal(
                preparation_binding_hash, selector, run=run, preview=preview
            )
        if not run.units:
            # Nothing is left to read: every holding's filings in the window were read earlier, or
            # it filed nothing. The run is sealed where every run is -- the review reads it -- and
            # nothing executes; the last review carries forward when nothing it read has changed.
            adapter.admit_run(run)
            return self._nothing_new(run, selector=selector, dispatcher=dispatcher)
        deadline = run.units[0].request.acquisition_deadline
        if coverage.prepare_only:
            completed = adapter.completed_run(run, now=now)
            if completed is not None:
                self.record_task_admission(
                    completed.task_id,
                    selector,
                    now=now,
                    explicit=explicit,
                    book=coverage.resolved.book,
                )
                return ReviewOutcome(
                    disposition="REUSED_EXACT",
                    detail=f"This preparation of {len(run.units)} units is already complete; "
                    f"every packet reads as of {run.evidence_as_of.isoformat()}.",
                    task_id=completed.task_id,
                    lifecycle=completed.lifecycle.value,
                    evidence_as_of=run.evidence_as_of,
                )
            if adapter.run_expired(run, now=now):
                return ReviewOutcome(
                    disposition="REFUSED_PREPARATION_EXPIRED",
                    detail="This preparation completed but its packets have expired; preview "
                    "again to prepare as of a new cutoff.",
                    evidence_as_of=run.evidence_as_of,
                    failure_code="alternative_evidence.brief_source_stale",
                    next_requests={"preview": preview},
                )
            if now > deadline:
                return ReviewOutcome(
                    disposition="REFUSED_ACQUISITION_WINDOW_CLOSED",
                    detail="This intent was never prepared and its acquisition window has "
                    "closed; preview again to prepare as of a new cutoff.",
                    evidence_as_of=run.evidence_as_of,
                    failure_code="alternative_evidence.acquisition_deadline_exceeded",
                    next_requests={"preview": preview},
                )
        in_flight = self._join_in_flight(
            coverage.resolved.scope,
            prepare_only=coverage.prepare_only,
            selector=selector,
            explicit=explicit,
        )
        if in_flight is not None:
            return in_flight
        network_refusal = self._source_acquisition_refusal(
            evidence_as_of=run.evidence_as_of, caller=caller
        )
        if network_refusal is not None:
            return network_refusal
        if (
            coverage.prepare_only
            and self._awaiting_sec_consent()
            and (consent_refusal := self._recorded_sources_refusal(run, selector, preview, caller))
        ):
            return consent_refusal
        adapter.admit_run(run)
        command = AlternativeEvidenceRefreshCommand(
            application=self,
            run=run,
            prepare_only=coverage.prepare_only,
            subject=selector,
            subject_explicit=explicit,
            subject_book=coverage.resolved.book,
        )
        submission = dispatcher.submit(command)
        if submission.disposition == "JOINED":
            assert submission.task_id is not None
            task = self.session.task_control_registry.task(submission.task_id)
            held = adapter.run_of(task)
            assert held is not None
            return self._joined(task, held)
        return replace(_submitted(submission), evidence_as_of=run.evidence_as_of)

    def _recorded_sources_refusal(
        self,
        run: AlternativeEvidenceCoverageRun,
        selector: BookSelector | None,
        preview: dict[str, str],
        caller: str,
    ) -> ReviewOutcome | None:
        """Refuse an unconsented preparation when its recorded sources cannot cover a unit."""
        adapter = self.evidence_task_adapter
        assert adapter is not None
        mode = self.evidence_policy.mode
        inventory = adapter.source_inventory(
            run, adapter.resources.recorded_documents, mode=mode, ciks=self._issuer_ciks()
        )
        if not units_short_of_sources(
            inventory, mode, floor=adapter.resources.minimum_entity_coverage
        ):
            return None
        ways = source_ways(
            self.workspace,
            entities=run.units[0].ordered_entity_ids if len(run.units) == 1 else None,
            book=selector,
            delegation=self.network_delegation(caller),
            now=self.clock(),
        )
        return ReviewOutcome(
            disposition="REFUSED_SOURCE_CONSENT_REQUIRED",
            detail=str(cast(dict[str, object], ways["official"])["before"]),
            failure_code=_SEC_CONSENT_REQUIRED,
            evidence_as_of=run.evidence_as_of,
            source_ways=ways,
            next_requests={"preview": preview},
        )

    def continue_evidence(
        self,
        *,
        dispatcher: LocalBackgroundDispatcher,
        selector: BookSelector | None,
        task_id: UUID,
        unit_id: str | None,
        continuation_of: str,
        continuation_spans: str,
        session_limit: int,
        window_limit: int,
    ) -> ReviewOutcome:
        """Admit one exact bounded source-reading continuation for a prepared packet.

        `Continue reading`: one more bounded matter-reading session over a
        prepared packet of this book, admitted as its own Task under the
        packet's request, obligation and admission -- source reading only,
        no search, no typed extraction, no model.

        The packet is named by the receipt and span set it sealed: a stale or
        unrelated receipt is refused, as is a packet with nothing pending, a
        chain whose declared cumulative limits are exhausted or differ from
        the ones it was continued under, and an expired packet. The same
        continuation asked twice is the completed Task, not a second session:
        the input is the identity. A delivery part of a packet is never this
        request.
        """

        if not self.refresh_source():
            return self._source_pending()
        chosen = self._review_selector(selector)
        if isinstance(chosen, ReviewOutcome):
            return chosen
        adapter = self.evidence_task_adapter
        if adapter is None:
            raise PortfolioEvidenceReviewError("product_host.evidence_task_adapter_absent")
        now = self.clock()
        task = self.session.task_control_registry.task(task_id)
        authority = adapter.unit_authority(task, unit_id)
        request = authority.request
        resolved = self.resolve_book(chosen)
        units = self._unit_obligations(resolved.scope, evidence_as_of=request.evidence_as_of)
        expected = units.get(tuple(request.ordered_entity_ids))
        if expected is None or authority.obligation != expected[1]:
            raise PortfolioEvidenceReviewError("alternative_evidence.prepared_book_scope_mismatch")
        try:
            _cutoff, expires_at = adapter.preparation_window(task, unit_id)
        except ValueError as error:
            if str(error) != "alternative_evidence.preparation_superseded":
                raise
            # Prepared under an acquisition, canonicalization, retrieval or allocation contract this
            # workspace has since superseded: what it read stays readable as history, but no current
            # plan continues it.
            return ReviewOutcome(
                disposition="REFUSED_PREPARATION_SUPERSEDED",
                detail="This packet was prepared under a contract this workspace has since "
                "superseded; what it read stays readable by its handles, but its reading "
                "plan is not continued. Preview and prepare again under the current contract.",
                evidence_as_of=request.evidence_as_of,
                failure_code="alternative_evidence.preparation_superseded",
            )
        if matter_selection_retired(request.matter_selection):
            return ReviewOutcome(
                disposition="REFUSED_MATTER_SELECTION_RETIRED",
                detail=RETIRED_SELECTION_EXPLANATION,
                evidence_as_of=request.evidence_as_of,
                failure_code="alternative_evidence.matter_selection_policy_retired",
            )
        if now > expires_at:
            return ReviewOutcome(
                disposition="REFUSED_PREPARATION_EXPIRED",
                detail="This packet has expired; more of its source cannot be read under "
                "its cutoff. Preview again to prepare as of a new cutoff.",
                evidence_as_of=request.evidence_as_of,
                failure_code="alternative_evidence.brief_source_stale",
            )
        receipt_hash, span_set_hash = adapter.prepared_receipt_identity(task_id, unit_id=unit_id)
        if (receipt_hash, span_set_hash) != (continuation_of, continuation_spans):
            return ReviewOutcome(
                disposition="REFUSED_CONTINUATION_PRIOR_MISMATCH",
                detail="The named receipt and span set are not the ones this packet sealed; "
                "a continuation names the packet's own continuation_request.",
                evidence_as_of=request.evidence_as_of,
                failure_code="alternative_evidence.litigation_continuation_prior_mismatch",
            )
        receipt = adapter.runtime.artifacts.load(
            "retrieval-access-receipts", receipt_hash, AlternativeEvidenceRetrievalAccessReceipt
        )
        matters = receipt.litigation_matters
        if matters is None or (
            matters.pending_windows == 0 and not any(routed_pending_work(receipt).values())
        ):
            return ReviewOutcome(
                disposition="REFUSED_CONTINUATION_NOTHING_PENDING",
                detail="This packet's reading plan has no pending window, no sealed "
                "candidate and no table page left; there is nothing to continue.",
                evidence_as_of=request.evidence_as_of,
                failure_code="alternative_evidence.litigation_continuation_nothing_pending",
            )
        if matters.historical_reference_needs:
            return ReviewOutcome(
                disposition="REFUSED_CONTINUATION_PRIOR_INCOMPATIBLE",
                detail="This packet's matter record was sealed before references carried "
                "a target state; what it delivered reads under its own contract, but no "
                "current plan continues it. Preview and prepare again.",
                evidence_as_of=request.evidence_as_of,
                failure_code="alternative_evidence.litigation_continuation_prior_incompatible",
            )
        if matters.plan_hash is None:
            return ReviewOutcome(
                disposition="REFUSED_CONTINUATION_PLAN_UNIDENTIFIED",
                detail="This packet was sealed before reading plans carried an identity, so "
                "what it read cannot be proved against today's plan; preview and prepare "
                "again to read its scope under an identified plan.",
                evidence_as_of=request.evidence_as_of,
                failure_code="alternative_evidence.litigation_plan_changed",
            )
        cumulative = (
            matters.plan_offset + matters.read_windows
            if matters.cumulative_read_windows is None
            else matters.cumulative_read_windows
        )
        if matters.session_index > 1 and (matters.session_limit, matters.window_limit) != (
            session_limit,
            window_limit,
        ):
            return ReviewOutcome(
                disposition="REFUSED_CONTINUATION_LIMITS_CHANGED",
                detail=f"This chain was continued under {matters.session_limit} sessions and "
                f"{matters.window_limit} windows; a continuation under other limits is another "
                "request, not this chain's.",
                evidence_as_of=request.evidence_as_of,
                failure_code="alternative_evidence.litigation_continuation_limits_changed",
            )
        if matters.session_index + 1 > session_limit or cumulative >= window_limit:
            # An exhausted allowance is not a read plan: every channel the
            # plan still owes is named, and what no session could read too.
            channels = routed_pending_work(receipt)
            remainders = reading_remainders(receipt)
            return ReviewOutcome(
                disposition="REFUSED_CONTINUATION_BUDGET_EXHAUSTED",
                detail=f"The declared allowance ({session_limit} sessions, {window_limit} "
                f"windows) is used up after {matters.session_index} session(s) and "
                f"{cumulative} windows; {matters.pending_windows} "
                f"window(s) / {matters.pending_source_bytes} source bytes, "
                f"{channels['candidates']} sealed candidate(s), "
                f"{channels['partial_table_pages']} table(s) delivered in part and "
                f"{channels['tables_not_dealt']} table(s) not dealt remain pending and unread"
                + (
                    "; beyond the plan: "
                    + ", ".join(f"{value} {name}" for name, value in remainders.items())
                    if remainders
                    else ""
                )
                + ".",
                evidence_as_of=request.evidence_as_of,
                failure_code="alternative_evidence.litigation_continuation_budget_exhausted",
            )
        command = AlternativeEvidenceRefreshCommand(
            application=self,
            obligation=authority.obligation,
            request=request,
            admission=authority.admission,
            subject=chosen,
            subject_explicit=selector is not None,
            subject_book=resolved.book,
            continuation=EvidenceContinuation(
                prepared_task_id=task_id,
                prepared_unit_id=unit_id,
                continuation_of=continuation_of,
                continuation_spans=continuation_spans,
                session_limit=session_limit,
                window_limit=window_limit,
            ),
        )
        envelope, _goal, plan = command.contract()
        completed = self._completed_task(envelope.input_hash, plan.plan_hash)
        if completed is not None:
            self.record_task_admission(
                completed.task_id,
                chosen,
                now=self.clock(),
                explicit=selector is not None,
                book=resolved.book,
            )
            return ReviewOutcome(
                disposition="REUSED_EXACT",
                detail="This continuation already completed; its packet is the successor of "
                "the named receipt.",
                task_id=completed.task_id,
                lifecycle=completed.lifecycle.value,
                evidence_as_of=request.evidence_as_of,
            )
        submitted = _submitted(dispatcher.submit(command))
        return replace(submitted, evidence_as_of=request.evidence_as_of)

    def packet_requests(
        self, selector: BookSelector | None, *, task_id: UUID
    ) -> dict[str, dict[str, str]]:
        """Read the exact packet requests answered by a preparation task or its coverage units.

        The packet request(s) a preparation Task answers: one for a single
        preparation, one per unit for a coverage run that no current analysis answers yet.
        """

        chosen = self.default_selector(selector)
        if chosen is None:
            return {}
        fields = chosen.request_fields()
        adapter = self.evidence_task_adapter
        task = self.session.task_control_registry.task(task_id)
        if adapter is not None and task.task_kind != adapter.task_kind:
            # A review carried forward is no preparation: it has no packet.
            return {}
        run = None if adapter is None else adapter.run_of(task)
        if run is None:
            packet = {"operation": "EVIDENCE_PACKET", **fields, "task_id": str(task_id)}
            return {"packet": packet}
        answered = answered_units(self, run)
        return {
            f"packet_{unit.unit_id}": {
                "operation": "EVIDENCE_PACKET",
                **fields,
                "task_id": str(task_id),
                "evidence_unit_id": unit.unit_id,
            }
            for unit in run.units
            if unit.unit_id not in answered
        }

    def said_of_its_day(
        self,
        selector: BookSelector | None,
        body: dict[str, object],
        *,
        read_newest: Callable[[UUID], dict[str, object]] | None = None,
    ) -> dict[str, object]:
        """Name the later day that replaced this book beside its own readbacks."""
        if selector is None or selector.update_task_id is None:
            return body
        newest = (read_newest or self._newest_book)(selector.update_task_id)
        said = cast(dict[str, Any], newest.get("update") or {})
        shown = say_which_day_was_reviewed(said, selector.update_publication_hash, body)
        if shown is not body or not said.get("replaced"):
            return shown
        # Its sealed content's name opens it as well.
        opened = self.opened(selector)
        subject = None if opened is None else opened.update_subject
        named = None if subject is None else subject.update_publication_hash
        return say_which_day_was_reviewed(said, named, body)

    def _newest_book(self, update_task_id: UUID) -> dict[str, object]:
        """The update as its owner reads back its newest book, the one a review reads."""
        assert self.read_update is not None
        return self.read_update(update_task_id, None)

    def _run_binding_refusal(
        self,
        claimed: str,
        selector: BookSelector,
        *,
        run: AlternativeEvidenceCoverageRun,
        preview: dict[str, str],
    ) -> ReviewOutcome:
        """Name what moved between the captured run and this workspace now, or, where the run was
        captured for a book that this one replaced in its update, that day and this one."""

        adapter = self.evidence_task_adapter
        assert adapter is not None
        task = selector.update_task_id
        newest = {} if task is None else self._newest_book(task)
        said = cast(dict[str, Any], newest.get("update") or {})
        for day in said.get("replaced", ()):
            named = day["review_selector"]
            earlier = BookSelector(**named | {"update_task_id": UUID(named["update_task_id"])})
            held = self.resolve_coverage(earlier, evidence_as_of=run.evidence_as_of).run
            if claimed == coverage_intent_hash(held, policy=self.evidence_policy.run_request(held)):
                return ReviewOutcome(
                    disposition="REFUSED_PREPARATION_OF_A_REPLACED_DAY",
                    detail=_of_two_days(
                        "prepared_for_a_replaced_day", day["entry_session"], said["entry_session"]
                    ),
                    evidence_as_of=run.evidence_as_of,
                    failure_code=REPLACED_DAY,
                    next_requests=self._replacement_review_offer(newest) or {"preview": preview},
                )
        moved = adapter.binding_changes(claimed, run, policy=self.evidence_policy)
        detail = (
            "The captured preparation binding no longer describes this workspace"
            + (": " + ", ".join(moved) + " moved" if moved else "")
            + "; preview again."
        )
        return ReviewOutcome(
            disposition="REFUSED_PREPARATION_BINDING_CHANGED",
            detail=detail,
            evidence_as_of=run.evidence_as_of,
            failure_code="alternative_evidence.preparation_binding_changed",
            next_requests={"preview": preview},
        )

    def _replacement_review_offer(self, newest: dict[str, object]) -> dict[str, dict[str, Any]]:
        """Offer the road for the exact replacement under the usual current-book rules."""
        selector = newest.get("review_selector")
        if not isinstance(selector, dict) or newest.get("publication_is_previous") is not False:
            return {}
        chosen = BookSelector(
            **(selector | {"update_task_id": UUID(str(selector["update_task_id"]))})
        )
        try:
            book = self._open_book(
                replace(self.inputs(), read_update=lambda _task, _name: newest), chosen
            )
        except (PortfolioEvidenceReviewError, TaskNotFoundError):
            return {}
        return self.review_offer(chosen, book=book, read_newest=lambda _: newest)

    def _completed_task(self, input_hash: str, plan_hash: str) -> TaskRecord | None:
        """The SUCCEEDED Task admitted for exactly this input and plan, if any."""

        for task in self.session.task_control_registry.tasks():
            if (
                task.lifecycle is TaskLifecycle.SUCCEEDED
                and task.input.input_hash == input_hash
                and task.plan.plan_hash == plan_hash
            ):
                return task
        return None

    def review_answer_key(self, bundle: AgentBundleRecord) -> str:
        """The kept answer slots for this review bundle."""
        submitted = bundle.submission
        if bundle.role == "ANALYST" and not bundle.analyst_issuers:
            from .evidence_analysis_submit import analyst_answer_binding  # lazy: read

            return _bundle_key(
                analyst_answer_binding(
                    submitted["task_id"],
                    submitted.get("evidence_unit_id"),
                    submitted["analysis_context_hash"],
                )
            )
        if bundle.role == "CRO":
            return _bundle_key(
                _review_binding(
                    submitted["review_dossier_hash"],
                    submitted["review_policy_hash"],
                    submitted["review_schema_hash"],
                )
            )
        return bundle.record_hash

    def submit_analysis(
        self,
        *,
        dispatcher: LocalBackgroundDispatcher,
        selector: BookSelector | TryoutSelector | None,
        task_id: UUID,
        context_hash: str,
        answer: object,
        caller: str,
        unit_id: str | None = None,
        read_files: tuple[str, ...] | None = None,
        agent_run: AgentRun | None = None,
        document_handles: frozenset[str] | None = None,
        document_limit: int | None = None,
        admit: Callable[
            [Callable[[], ReviewOutcome | dict[str, object]]], ReviewOutcome | dict[str, object]
        ]
        | None = None,
    ) -> ReviewOutcome | dict[str, object]:
        """Screen and bind one explicit Analyst answer to its exact prepared packet.

        Admit one answer to one prepared packet: screened item by item,
        refused with every problem in plain words, or its findings bound.
        """
        from .evidence_analysis_submit import submit_analyst_analysis  # lazy: not at start

        return cast(
            ReviewOutcome | dict[str, object],
            submit_analyst_analysis(
                self,
                dispatcher,
                selector,
                task_id,
                context_hash,
                answer,
                caller,
                unit_id,
                read_files,
                agent_run,
                admit,
                ReviewOutcome,
                AlternativeEvidenceRefreshCommand,
                _answer_correction,
                _submitted,
                document_handles=document_handles,
                document_limit=document_limit,
            ),
        )

    def drive_evidence_task(
        self, *, task_id: UUID | None = None, expected_task_hash: str | None = None
    ) -> None:
        """Require an installed evidence adapter and drive its exact admitted task.

        Args:
            task_id: Optional exact task selected by the retained runner.
            expected_task_hash: Optional optimistic task identity.

        Raises:
            PortfolioEvidenceReviewError: Evidence task adapter is absent.
        """
        with self._source_turn:
            adapter = self.evidence_task_adapter
            if adapter is None:
                raise PortfolioEvidenceReviewError("product_host.evidence_review_adapter_absent")
            self._run(adapter, task_id=task_id, expected_task_hash=expected_task_hash)

    # ----------------------------------------------------------------- review

    def review_task_contract(
        self, *, dossier: PortfolioReviewDossier, actor: PortfolioReviewActor
    ) -> tuple[TaskInputEnvelope, ResearchGoal, ResearchPlan]:
        """Compile exact dossier/actor review keys into durable task contracts.

        Args:
            dossier: Exact prepared review dossier.
            actor: Explicit review actor with bound process/response authority.

        Returns:
            Task envelope, goal and plan from the deterministic review contract owner.
        """
        return portfolio_review_task_contract(
            review_key_payload=self.review_key_payload(dossier=dossier, actor=actor)
        )

    def review_key_payload(
        self, *, dossier: PortfolioReviewDossier, actor: PortfolioReviewActor
    ) -> dict[str, object]:
        """Bind dossier, decision policy, actor authority and explicit prepared answer semantics.

        Args:
            dossier: Exact prepared review dossier.
            actor: Review actor with retained process identity.

        Returns:
            Exact review key payload including carried/durable submission fields when declared.

        Raises:
            PortfolioEvidenceReviewError: A durable submission lacks a concrete prepared
                PortfolioReviewAnswer.
        """
        prepared = getattr(actor, "answer", None)
        submission_hash = None
        kind = getattr(actor, "actor_kind", None)
        if prepared is not None and kind is not None and kind is not ActorKind.INSTALLED_AGENT:
            submission_hash = str(canonical_hash(prepared.model_dump(mode="json")))
        payload = portfolio_review_key_payload(
            dossier=dossier,
            decision_policy_hash=self._decision_policy().binding_hash,
            typed_user_authority=self.typed_user_authority,
            actor_kind=str(getattr(actor, "actor_kind", "INSTALLED_AGENT")),
            actor_id=str(getattr(actor, "actor_id", "installed-agent")),
            process_binding_hash=actor.process_binding_hash,
            response_schema_hash=self.response_schema_hash,
            submission_hash=submission_hash,
        )
        if isinstance(actor, CarriedPortfolioReviewActor):
            payload["carried_from"] = actor.receipt.receipt_hash
        if getattr(actor, "durable_submission", False):
            if not isinstance(prepared, PortfolioReviewAnswer):
                raise PortfolioEvidenceReviewError("chief_risk_officer.prepared_submission_invalid")
            payload["prepared_answer"] = prepared.model_dump(mode="json")
            dropped = tuple(getattr(actor, "dropped", ()))
            if dropped:
                payload["prepared_dropped"] = [value.model_dump(mode="json") for value in dropped]
        return payload

    def recover_review_actor(self, task: TaskRecord) -> PortfolioReviewActor:
        """Resolve each queued review's own typed answer, never the last queued actor."""
        payload = task.input.payload
        if "carried_from" in payload:
            receipt = self.artifacts.load(
                "cro-review-receipts", str(payload["carried_from"]), PortfolioReviewReceipt
            )
            return CarriedPortfolioReviewActor(
                receipt,
                self.artifacts.load(
                    "cro-review-dossiers", receipt.dossier_hash, PortfolioReviewDossier
                ),
            )
        if "prepared_submission" in payload:
            # Queued before the answer format and never executed: its whole
            # assessment is no longer admitted; the reviewer answers again.
            raise PortfolioEvidenceReviewError("chief_risk_officer.submission_format_retired")
        if "prepared_answer" in payload:
            kind = ActorKind(str(payload["actor_kind"]))
            if kind not in {ActorKind.HUMAN, ActorKind.EXTERNAL_AUTOMATION}:
                raise PortfolioEvidenceReviewError("chief_risk_officer.submitted_actor_invalid")
            answer = PortfolioReviewAnswer.model_validate(payload["prepared_answer"])
            if canonical_hash(answer.model_dump(mode="json")) != payload.get("submission_hash"):
                raise PortfolioEvidenceReviewError(
                    "chief_risk_officer.submission_identity_mismatch"
                )
            return SubmittedPortfolioReviewActor(
                answer=answer,
                dropped=tuple(
                    AnswerProblem.model_validate(value)
                    for value in cast(list[object], payload.get("prepared_dropped", []))
                ),
                actor_kind=kind,
                actor_id=str(payload["actor_id"]),
                durable_submission=True,
            )
        if self.review_actor is None:
            raise PortfolioEvidenceReviewError("chief_risk_officer.review_actor_unavailable")
        return self.review_actor

    def _review_selector(self, selector: BookSelector | None) -> BookSelector | ReviewOutcome:
        chosen = self.default_selector(selector)
        if chosen is None:
            return ReviewOutcome(
                disposition="REFUSED_NO_BOOK_TO_REVIEW",
                # What names a book, where a request that named a Task or a unit alone read
                # as an empty workspace; an experiment's book is no default, and the
                # history read is the way to one.
                detail=_NO_BOOK_NAMED,
                next_requests={"history": {"operation": "RESEARCH_HISTORY"}},
            )
        if not self.has_evidence_authority:
            return ReviewOutcome(
                disposition="REFUSED_NO_ADMITTED_EVIDENCE_AUTHORITY",
                detail="No issuer registry and listing authority are admitted for this workspace.",
            )
        return chosen

    def review(
        self,
        *,
        dispatcher: LocalBackgroundDispatcher,
        selector: BookSelector | None = None,
        actor: PortfolioReviewActor | None = None,
        evidence_as_of: datetime | None = None,
    ) -> ReviewOutcome:
        """Resolve reuse first, then admit one Task. Never the other way round."""
        chosen = self._review_selector(selector)
        if isinstance(chosen, ReviewOutcome):
            return chosen
        if not self.model_authority_admitted and actor is None:
            return ReviewOutcome(
                disposition="REFUSED_MODEL_AUTHORITY_NOT_ADMITTED",
                failure_code="evidence_review.model_authority_not_admitted",
                detail=cast(str, worded("evidence_review.model_authority_cro.detail")),
                next_requests=self.review_offer(chosen)
                or {"evidence_state": {"operation": "EVIDENCE_CRO", **chosen.request_fields()}},
            )
        reviewer = actor or self.review_actor
        if reviewer is None:
            return ReviewOutcome(
                disposition="REFUSED_NO_ADMITTED_REVIEW_ACTOR",
                detail=(
                    "No typed actor authority is admitted for this workspace, so there is "
                    "nobody this review could be attributed to."
                ),
            )
        resolved = self.resolve_book(chosen)
        dossier = self._resolve_review_dossier(
            chosen, evidence_as_of=evidence_as_of, resolved=resolved
        )
        if isinstance(dossier, ReviewOutcome):
            return dossier
        carried = self._carry_forward(dossier, scope=resolved.scope, dispatcher=dispatcher)
        if carried is not None:
            return carried
        if (outside := self.road_refusal(dossier)) is not None:
            return outside
        return self._submit_review(dossier, reviewer, dispatcher)

    def road_refusal(self, dossier: PortfolioReviewDossier) -> ReviewOutcome | None:
        """An update's review publishes only while an open review road holds the update.

        The road ledger is read fresh: with no road on the update, or after its road ended, the
        review is refused by name before anything is written, its one next step the road's start
        on the update. A study book, a carried-forward review and a road's own work pass.
        """
        subject = dossier.update_subject
        if subject is None:
            return None
        task = str(subject.update_task_id)
        if self.update_held(task):
            return None
        code = "evidence_cro.review_needs_its_road"
        return ReviewOutcome(
            disposition="REFUSED_REVIEW_NEEDS_ITS_ROAD",
            failure_code=code,
            detail=str(refusal_words(code)["detail"]),
            next_requests=self.review_offer(self._selector_for_dossier(dossier)),
        )

    def _carry_forward(
        self,
        dossier: PortfolioReviewDossier,
        *,
        scope: PortfolioIssuerScope,
        dispatcher: LocalBackgroundDispatcher,
    ) -> ReviewOutcome | None:
        """The last fresh review of this dossier's basis, carried forward as of
        its cutoff with no model call, or nothing: the holdings, their
        bands, the findings and the open issues are what the CRO last assessed,
        so its assessment stands and is routed again on this dossier. A holding that
        filed only what is not read here is told with the day its own review stands as of."""

        basis = review_basis(dossier, decision_policy_hash=self._decision_policy().binding_hash)
        prior = self.review_publications.find_for_basis(basis, open_issues=dossier.open_issues)
        if (
            prior is None
            or prior.receipt.answer is None
            or prior.dossier.dossier_hash == dossier.dossier_hash
        ):
            return None
        outcome = self._submit_review(
            dossier, CarriedPortfolioReviewActor(prior.receipt, prior.dossier), dispatcher
        )
        day = prior.dossier.evidence_as_of.date().isoformat()
        run = self._sealed_run(scope, evidence_as_of=dossier.evidence_as_of)
        reviewed = {issuer.entity_id for issuer in prior.dossier.issuers}
        told = [
            str(
                worded(
                    "evidence_review.unread_since_review"
                    if one.entity_id in reviewed
                    else "evidence_review.unread_never_reviewed",
                    slots={"name": one.entity_id, "reports": one.told, "day": day},
                )
            )
            for one in (() if run is None else run.unread or ())
        ]
        carried = (
            f"Nothing the CRO read has changed since its review as of {day}: that review carries "
            f"forward as of {dossier.evidence_as_of.date().isoformat()}, with no model call."
        )
        return replace(outcome, detail=" ".join((carried, *told, outcome.detail)))

    def _nothing_new(
        self,
        run: AlternativeEvidenceCoverageRun,
        *,
        selector: BookSelector,
        dispatcher: LocalBackgroundDispatcher,
    ) -> ReviewOutcome:
        """What a day with nothing to read yields: the words, and the last
        review carried forward when nothing it read has changed."""

        window = self.evidence_policy.run_request(run).source_policy.sec_recent_8k_days
        alone = len(run.unread_alone)
        if run.carried or run.unread:
            outcome = ReviewOutcome(
                disposition="NOTHING_NEW",
                detail=(
                    f"No holding filed a new annual, quarterly or current report that is read here "
                    f"in the last {window} days: {len(run.carried)} keep what was read in their "
                    f"filings earlier, {len(run.nothing_filed)} filed no report"
                    + (f" and {alone} filed only reports that are not read here" if alone else "")
                    + ". Nothing is prepared, and the review "
                    + ("of the others " if alone else "")
                    + f"reads as of {run.evidence_as_of.date().isoformat()}."
                ),
                evidence_as_of=run.evidence_as_of,
            )
        else:
            outcome = ReviewOutcome(
                disposition="NOTHING_FILED",
                detail=(
                    "No holding filed an annual, quarterly or current report with the SEC in the "
                    f"last {window} days, so there is nothing to prepare. Having nothing to read "
                    "is not a finding of no risk."
                ),
                evidence_as_of=run.evidence_as_of,
            )
        named = "".join(f" {one.entity_id}: {one.told}." for one in run.unread or ())
        resolved = self.resolve_book(selector)
        dossier = self._resolve_review_dossier(
            selector, evidence_as_of=run.evidence_as_of, resolved=resolved
        )
        if isinstance(dossier, ReviewOutcome):
            return replace(outcome, detail=outcome.detail + named)
        carried = self._carry_forward(dossier, scope=resolved.scope, dispatcher=dispatcher)
        if carried is None:
            return replace(
                outcome,
                detail=outcome.detail
                + named
                + " What the CRO last read has changed, so the CRO reads the book again.",
            )
        return replace(
            outcome,
            detail=outcome.detail + " " + carried.detail,
            task_id=carried.task_id,
            lifecycle=carried.lifecycle,
            review=carried.review,
        )

    def _resolve_review_dossier(
        self,
        chosen: BookSelector,
        *,
        evidence_as_of: datetime | None = None,
        read_at: datetime | None = None,
        resolved: ResolvedBookScope | None = None,
    ) -> PortfolioReviewDossier | ReviewOutcome:
        """Read the dossier at the same cutoff its delivery and submission bind."""
        dossier, _cutoff, _awaiting = self._review_dossier_read(
            chosen,
            evidence_as_of=evidence_as_of,
            read_at=read_at,
            resolved=resolved,
            for_review=True,
        )
        return dossier

    def _review_dossier_read(
        self,
        chosen: BookSelector,
        *,
        evidence_as_of: datetime | None = None,
        read_at: datetime | None = None,
        resolved: ResolvedBookScope | None = None,
        for_review: bool = False,
    ) -> tuple[
        PortfolioReviewDossier | ReviewOutcome, datetime | None, _PreparedAnalystWork | None
    ]:
        """The book's review dossier. With no run and no current analysis its cutoff is the
        time it is read: ``read_at``, the time a bundle or a first part sealed, so every later
        read of that review resolves the same dossier; the clock only for a first read.
        """
        if resolved is None:
            resolved = self.resolve_book(chosen)
        active = self.active_evidence_refresh(scope=resolved.scope)
        if active is not None:
            return (
                ReviewOutcome(
                    disposition="EVIDENCE_REFRESH_IN_PROGRESS",
                    detail=REFRESH_EXPLANATION,
                    task_id=active.task_id,
                    lifecycle=str(active.lifecycle.value),
                ),
                None,
                None,
            )
        try:
            selections = self._select_evidence_for_review(resolved, evidence_as_of=evidence_as_of)
        except EvidenceSelectionAmbiguous:
            return (
                ReviewOutcome(
                    disposition="REFUSED_EVIDENCE_SELECTION_AMBIGUOUS", detail=AMBIGUOUS_EXPLANATION
                ),
                None,
                None,
            )
        current = [
            (unit_id, value)
            for unit_id, value in selections.items()
            if value.disposition == "CURRENT" and value.evidence is not None
        ]
        run = self._sealed_run(resolved.scope, evidence_as_of=evidence_as_of)
        # The day the review reads as of: the run's cutoff, else the one asked
        # for, else the newest analysis read, else the time the review is read.
        cutoff = (
            run.evidence_as_of
            if run is not None
            else evidence_as_of
            or max(
                (
                    value.evidence.lineage.request.evidence_as_of
                    for _unit, value in current
                    if value.evidence is not None
                ),
                default=read_at or self.clock(),
            )
        )
        awaiting = self._prepared_without_answers(resolved.scope, run, selections)
        issues = self.review_publications.open_issues(
            frozenset(resolved.scope.ordered_entity_ids), as_of=cutoff
        )
        carried, lost = self._carried_readings(
            resolved.scope,
            run,
            issues=issues,
            exclude=frozenset(
                value.evidence.publication.publication_hash
                for _unit, value in current
                if value.evidence is not None
            ),
            as_of=cutoff,
        )
        if not current and not carried:
            # Nothing to read anywhere in the book: the newest analysis that is
            # not current says why, as one request always did.
            dispositions = {value.disposition for value in selections.values()}
            if "EXPIRED" in dispositions:
                return (
                    ReviewOutcome(
                        disposition="REFUSED_ALTERNATIVE_EVIDENCE_EXPIRED",
                        detail=(
                            "The matching Alternative Evidence analysis expired. "
                            "Refresh evidence before asking for a current review."
                        ),
                    ),
                    cutoff,
                    awaiting,
                )
            if "SUPERSEDED" in dispositions:
                return (
                    ReviewOutcome(
                        disposition="REFUSED_ALTERNATIVE_EVIDENCE_SUPERSEDED",
                        detail=(
                            "The matching Alternative Evidence analysis was sealed under a "
                            "superseded retrieval contract. It stays readable by its handle; "
                            "prepare evidence again before asking for a current review."
                        ),
                    ),
                    cutoff,
                    awaiting,
                )
            return (
                ReviewOutcome(
                    disposition="REFUSED_AWAITING_ALTERNATIVE_EVIDENCE",
                    detail=awaiting.detail
                    if awaiting is not None
                    else "No current Alternative Evidence analysis answers this issuer scope.",
                ),
                cutoff,
                awaiting,
            )
        if awaiting is not None and for_review:
            return (
                ReviewOutcome(
                    disposition="REFUSED_AWAITING_ALTERNATIVE_EVIDENCE",
                    detail=awaiting.detail,
                ),
                cutoff,
                awaiting,
            )
        nothing_filed: tuple[str, ...] = ()
        beside: dict[str, str] = {}
        if run is not None:
            unknown = self._before_count(run, resolved.book)
            nothing_filed = tuple(entity for entity in run.nothing_filed if entity not in unknown)
            # Of no unit: what they filed is on forms with no reading here, or is not known.
            lost += tuple(("", (one.entity_id,), one.told) for one in run.unread_alone)
            lost += tuple(
                ("", (entity,), unknown[entity])
                for entity in run.nothing_filed
                if entity in unknown
            )
            beside = {one.entity_id: one.told for one in run.unread_beside}
            beside |= {e: told for e, told in unknown.items() if e not in run.nothing_filed}
        if len(selections) == 1 and not nothing_filed and not carried and not lost and not issues:
            _unit_id, selected = current[0]
            assert selected.question is not None and selected.evidence is not None
            try:
                return (
                    compile_portfolio_review_dossier(
                        inputs=self.inputs(),
                        book=resolved.book,
                        projection=resolved.projection,
                        scope=resolved.scope,
                        obligation=selected.question.obligation,
                        evidence=selected.evidence,
                        beside=beside,
                    ),
                    cutoff,
                    awaiting,
                )
            except ValidationError as error:
                return (_dossier_refused(chosen, error), cutoff, awaiting)
        # A book wider than one unit: every unit with a current analysis is read exactly; every unit
        # without one is named, with its reason, and stays in the coverage denominator. Complete and
        # partial are told apart by the coverage the dossier reports, never by rounding.
        children = []
        unreviewed = []
        for unit_id, value in selections.items():
            if value.disposition == "CURRENT" and value.evidence is not None:
                assert value.question is not None
                children.append((unit_id, value.question.obligation, value.evidence))
                continue
            entities = self._unit_entities(resolved.scope, unit_id)
            if value.disposition == "EXPIRED" and value.evidence is not None:
                reason = (
                    f"its analysis expired at {value.evidence.publication.expires_at.isoformat()}"
                )
            elif value.disposition == "SUPERSEDED":
                reason = "its analysis was sealed under a superseded retrieval contract"
            else:
                reason = "no current analysis answers it"
            unreviewed.append((unit_id, entities, reason))
        mixed = _cutoffs_differ(chosen, children, carried)
        if mixed is not None:
            return (mixed, cutoff, awaiting)
        try:
            return (
                compile_portfolio_coverage_dossier(
                    inputs=self.inputs(),
                    book=resolved.book,
                    projection=resolved.projection,
                    scope=resolved.scope,
                    children=tuple(children),
                    unreviewed=(*unreviewed, *lost),
                    beside=beside,
                    nothing_filed=nothing_filed,
                    carried=carried,
                    open_issues=issues,
                ),
                cutoff,
                awaiting,
            )
        except ValidationError as error:
            return (_dossier_refused(chosen, error), cutoff, awaiting)

    def _before_count(
        self, run: AlternativeEvidenceCoverageRun, book: SealedBook
    ) -> dict[str, str]:
        """What a run of an earlier version leaves unknown of its holdings (`indexes_before_count`).
        A review already published of that day stands as it was sealed."""
        adapter = self.evidence_task_adapter
        if adapter is None or run.unread is not None or not run.admit_live_official:
            return {}
        published = self.published_review_for_book(book)
        if published is not None and published.dossier.evidence_as_of == run.evidence_as_of:
            return {}
        policy = self.evidence_policy.run_request(run).source_policy
        return adapter.indexes_before_count(
            run,
            window_days=policy.sec_recent_8k_days,
            policy_budget=policy.maximum_documents_per_issuer,
        )

    def _prepared_without_answers(
        self,
        scope: PortfolioIssuerScope,
        run: AlternativeEvidenceCoverageRun | None,
        selections: dict[str, _CurrentEvidenceSelection],
    ) -> _PreparedAnalystWork | None:
        """Read the unfinished Analyst work from this preparation's receipts."""
        adapter = self.evidence_task_adapter
        if adapter is None or run is None:
            return None
        answered = {
            value.evidence.publication.obligation_hash
            for value in selections.values()
            if value.disposition == "CURRENT" and value.evidence is not None
        }
        missing = tuple(
            unit.unit_id for unit in run.units if unit.obligation.obligation_hash not in answered
        )
        if not missing:
            return None
        for task in self._run_tasks(scope, evidence_as_of=run.evidence_as_of):
            if task.input.payload.get("run_hash") == run.run_hash:
                states = adapter.unit_states(task)
                units = tuple(
                    unit_id for unit_id in missing if states[unit_id]["state"] == "PREPARED"
                )
                return _PreparedAnalystWork(task, units) if units else None
        return None

    def _sealed_run(
        self, scope: PortfolioIssuerScope, *, evidence_as_of: datetime | None
    ) -> AlternativeEvidenceCoverageRun | None:
        """The run this scope sealed at this cutoff -- without one, `review_run`'s -- which
        `_units` and the review both read: a coverage Task's run, or a run with nothing left to
        read, sealed and never a Task. The latter is the newest only by a later cutoff, or where
        it alone counted the reports on forms with no reading here."""

        adapter = self.evidence_task_adapter
        if adapter is None:
            return None
        found = None
        for task in self._run_tasks(scope, evidence_as_of=evidence_as_of):
            run = adapter.run_of(task)
            if (
                run is not None
                and run.scope_hash == scope.scope_hash
                and (evidence_as_of is None or run.evidence_as_of == evidence_as_of)
                and self._briefed_hold(run)
            ):
                found = run
                break
        for run in adapter.carried_runs(scope.scope_hash):
            if (
                evidence_as_of is not None and run.evidence_as_of != evidence_as_of
            ) or not self._briefed_hold(run):
                continue
            if found is None or (run.evidence_as_of, run.unread is not None) > (
                found.evidence_as_of,
                found.unread is not None,
            ):
                found = run
            break
        if evidence_as_of is None and found is not None:
            return review_run(self, scope, found)
        return found

    def briefed_preparation(self, task_id: UUID) -> bool:
        """Whether a preparation's run counts on a briefed read: its answers wait on its carry."""
        adapter = self.evidence_task_adapter
        if adapter is None:
            return False
        run = adapter.run_of(self.session.task_control_registry.task(task_id))
        return run is not None and any(value.briefed_by for value in run.read_filings)

    def unfiled_briefs(self, subject: Mapping[str, str]) -> frozenset[str]:
        """The packet requests whose analyses the review of this book or date still waits on: the
        briefed filings of the run it reads that no analysis has filed since (`_filed_reads`)."""
        update = subject.get("update_task_id")
        selector = BookSelector(  # a road reviews a book by its result, or a date by its update
            result_hash=subject.get("result_hash"),
            update_task_id=None if update is None else UUID(update),
            update_publication_hash=subject.get("update_publication_hash"),
            position_basis=subject.get("position_basis"),
        )
        run = self._sealed_run(self.resolve_book(selector).scope, evidence_as_of=None)
        if run is None:
            return frozenset()
        return frozenset(value.briefed_by for value in self._briefed_filed(run) if value.briefed_by)

    def briefed_by(self, task_id: str) -> BriefedReadings | None:
        """What the analyses of a preparation's packets will read once they are filed, for a
        preparation made before they are (`BRIEFED`); None for no such preparation, or one whose
        packets do not read now: the date is then read after the book's answers, as before."""
        adapter = self.evidence_task_adapter
        try:
            task = self.session.task_control_registry.task(UUID(task_id))
            return None if adapter is None else adapter.briefed_readings(task, now=self.clock())
        except (ValueError, TaskNotFoundError):
            return None

    def _filed_reads(
        self, run: AlternativeEvidenceCoverageRun
    ) -> tuple[AlternativeEvidenceReadFiling, ...]:
        """The run's read filings, each briefed one named by the analysis filed for it since --
        the first that read it at or before the cutoff; refused by name while one is unfiled, so
        a review never reads a carry whose analysis is not there."""
        filed = self._briefed_filed(run)
        if any(value.briefed_by for value in filed):
            raise PortfolioEvidenceReviewError("alternative_evidence.briefed_reading_unfiled")
        return filed

    def _briefed_filed(
        self, run: AlternativeEvidenceCoverageRun
    ) -> tuple[AlternativeEvidenceReadFiling, ...]:
        """The run's read filings, each briefed one named by the analysis filed for it since."""
        adapter = self.evidence_task_adapter
        if adapter is None or not any(value.briefed_by for value in run.read_filings):
            return tuple(run.read_filings)
        return briefed_filed(
            run.read_filings,
            adapter.runtime.sealed_readings,
            evidence_as_of=run.evidence_as_of,
            window_days=self.evidence_policy.run_request(run).source_policy.sec_recent_8k_days,
        )

    def _briefed_hold(self, run: AlternativeEvidenceCoverageRun) -> bool:
        """Whether a run is still its cutoff's coverage: one naming briefed filings is while
        they carry what they carried (`briefed_hold`); else the cutoff is packed afresh from
        what was filed, and its Analysts read again."""
        adapter = self.evidence_task_adapter
        if adapter is None or not any(value.briefed_by for value in run.read_filings):
            return True
        return briefed_hold(
            run.read_filings,
            adapter.runtime.sealed_readings,
            evidence_as_of=run.evidence_as_of,
            window_days=self.evidence_policy.run_request(run).source_policy.sec_recent_8k_days,
        )

    def _carried_readings(
        self,
        scope: PortfolioIssuerScope,
        run: AlternativeEvidenceCoverageRun | None,
        *,
        issues: tuple[OpenIssueState, ...] = (),
        exclude: frozenset[str] = frozenset(),
        as_of: datetime | None = None,
    ) -> tuple[tuple[CarriedReading, ...], tuple[tuple[str, tuple[str, ...], str], ...]]:
        """The earlier analyses a review at the run's cutoff reads: those whose
        filings in the window the run names as read -- each with the filings it
        carries and the carried holdings it answers for (each held by its latest
        reading) -- and those an open issue of the register rests on, with the
        findings it cites, whatever their filing's age or the contract they were
        sealed under (`carried_reading_admitted`); never an analysis
        the review reads as one of its units (`exclude`). With them, the carried
        holdings whose reading no longer reads under the current contract."""

        service = self.evidence_publications
        if service is None or (not issues and (run is None or not run.read_filings)):
            return (), ()
        now = self.clock()
        read = () if run is None else self._filed_reads(run)
        filings: dict[str, set[tuple[str, str]]] = {}
        for value in read:
            filings.setdefault(cast(str, value.publication_hash), set()).add(
                (value.entity_id, value.accession)
            )
        rests_on: dict[str, set[str]] = {}
        for state in issues:
            for publication_hash, finding_handle, _found in state.findings:
                rests_on.setdefault(publication_hash, set()).add(finding_handle)
        views = {}
        for publication_hash in sorted({*filings, *rests_on} - exclude):
            record = self.artifacts.load(
                "analysis-publications", publication_hash, AlternativeEvidenceAnalysisPublication
            )
            if carried_reading_admitted(
                service.standing(record, now=now),
                open_issue_only=publication_hash not in filings,
            ):
                views[publication_hash] = service.replay(publication_hash, now=now)
        owner: dict[str, str] = {}
        carried = () if run is None else run.carried
        for entity in carried:
            held = [
                (
                    views[value.publication_hash].lineage.request.evidence_as_of,
                    value.publication_hash,
                )
                for value in read
                if value.entity_id == entity
                and value.publication_hash in views
                and value.publication_hash in filings
            ]
            if held:
                owner[entity] = max(held)[1]
        lost = tuple(entity for entity in carried if entity not in owner)
        cutoff = run.evidence_as_of if run is not None else as_of or now
        policy = self.evidence_policy.run_request(run) if run is not None else None
        window = timedelta(
            days=(
                self.evidence_policy.source_policy if policy is None else policy.source_policy
            ).sec_recent_8k_days
        )

        def leaves_window(publication_hash: str) -> datetime:
            """The day the earliest filing a reading carries leaves the window
            (Z1); the window from the cutoff for one carried only for an open
            issue, which does not age out with its filing."""

            held = filings.get(publication_hash, set())
            return min(
                (
                    (value.accepted_at or value.available_at) + window
                    for value in views[publication_hash].lineage.document_set.documents
                    if (value.entity_id, value.revision_label) in held
                ),
                default=cutoff + window,
            )

        readings = tuple(
            CarriedReading(
                evidence=views[publication_hash],
                filings=frozenset(filings.get(publication_hash, ())),
                entities=tuple(
                    entity
                    for entity in scope.ordered_entity_ids
                    if owner.get(entity) == publication_hash
                ),
                as_of=cutoff,
                expires_at=leaves_window(publication_hash),
                issue_findings=frozenset(rests_on.get(publication_hash, ())),
            )
            for publication_hash in sorted(
                views, key=lambda value: (views[value].lineage.request.evidence_as_of, value)
            )
        )
        unreviewed = (
            ()
            if not lost
            else (
                (
                    "carried",
                    lost,
                    "its earlier reading is sealed under a superseded contract and reads no "
                    "longer; prepare evidence again",
                ),
            )
        )
        return readings, unreviewed

    def _unit_entities(self, scope: PortfolioIssuerScope, unit_id: str) -> tuple[str, ...]:
        units = self._units(scope)
        ids = coverage_unit_ids(units)
        for entities in units:
            if ids[entities] == unit_id:
                return entities
        raise PortfolioEvidenceReviewError("product_host.evidence_review_unit_unknown:" + unit_id)

    def _select_evidence_for_review(
        self, resolved: ResolvedBookScope, *, evidence_as_of: datetime | None
    ) -> dict[str, _CurrentEvidenceSelection]:
        """Each unit's evidence for the review, by unit id in execution order.

        Given no cutoff, the explicit/unique current analysis each unit has;
        given one, the one current analysis answering each unit's exact
        obligation at that cutoff, or nothing.
        """

        if evidence_as_of is None:
            by_entities = self._select_unit_evidence(resolved)
            ids = coverage_unit_ids(tuple(by_entities))
            return {ids[entities]: value for entities, value in by_entities.items()}
        selections: dict[str, _CurrentEvidenceSelection] = {}
        for entities, (unit_id, obligation) in self._unit_obligations(
            resolved.scope, evidence_as_of=evidence_as_of
        ).items():
            del entities
            question = ResolvedEvidenceQuestion(resolved=resolved, obligation=obligation)
            evidence = self.current_evidence(question=question)
            selections[unit_id] = _CurrentEvidenceSelection(
                disposition="CURRENT" if evidence is not None else "ABSENT",
                question=question if evidence is not None else None,
                evidence=evidence,
            )
        return selections

    def bound_assessment(
        self,
        selector: BookSelector | None,
        *,
        dossier_hash: str,
        policy_hash: str,
        schema_hash: str,
        read_at: datetime | None,
    ) -> tuple[PortfolioReviewDossier, CROHostPolicyBinding] | ReviewOutcome:
        """Read the dossier a CRO bundle binds and refuse changed evidence or rules."""
        chosen = self._review_selector(selector)
        if isinstance(chosen, ReviewOutcome):
            return chosen
        dossier = self._resolve_review_dossier(chosen, read_at=read_at)
        if isinstance(dossier, ReviewOutcome):
            return dossier
        policy = self._decision_policy()
        if (
            dossier.dossier_hash != dossier_hash
            or policy.binding_hash != policy_hash
            or assessment_schema_hash(dossier) != schema_hash
        ):
            raise PortfolioEvidenceReviewError("chief_risk_officer.external_review_binding_changed")
        return dossier, policy

    def submit_assessment(
        self,
        *,
        dispatcher: LocalBackgroundDispatcher,
        selector: BookSelector | None,
        dossier_hash: str,
        policy_hash: str,
        schema_hash: str,
        answer: object,
        caller: str,
        read_files: tuple[str, ...] | None = None,
        agent_run: AgentRun | None = None,
        read_at: datetime | None = None,
    ) -> ReviewOutcome | dict[str, object]:
        """Screen and bind one explicit CRO answer to its exact dossier read time.

        Admit one review answer: screened risk by risk, refused with every
        problem in plain words, or its risks bound and routed by the Task. ``read_at`` is
        when its dossier was read, so the answer meets that dossier.
        """
        if caller not in {"HUMAN", "EXTERNAL_AUTOMATION"}:
            raise PortfolioEvidenceReviewError(
                "chief_risk_officer.external_submission_entry_required"
            )
        bound = self.bound_assessment(
            selector,
            dossier_hash=dossier_hash,
            policy_hash=policy_hash,
            schema_hash=schema_hash,
            read_at=read_at,
        )
        if isinstance(bound, ReviewOutcome):
            return bound
        dossier, policy = bound
        judged, lines = take_risk_lines(answer)
        screened = screen_review_answer(judged, dossier=dossier)
        binding = _review_binding(dossier_hash, policy_hash, schema_hash)
        with self.session.mutation_gate.hold():  # one answer at a time, counted and filed
            # Before the answer's first write: outside the update's road, none.
            if (outside := self.road_refusal(dossier)) is not None:
                return outside
            record = self._next_answer(
                binding,
                answer,
                screened,
                read_files=read_files,
                agent_run=agent_run,
            )
            if record.verdict is AnswerVerdict.CORRECT:
                self._file_answer(record)
                return _answer_correction("chief_risk_officer.answer_problems", record)
            accepted = accepted_review_answer(screened)
            actor = SubmittedPortfolioReviewActor(
                answer=accepted,
                dropped=screened.problems if record.verdict is AnswerVerdict.DONE else (),
                actor_kind=ActorKind(caller),
                actor_id="local-research-external"
                if caller == "EXTERNAL_AUTOMATION"
                else "local-web-human",
                durable_submission=True,
            )
            # Reuse the actual sealer for the before-admission checks. Its value is
            # not filed here; the existing Task seals/publishes after its own checks.
            receipt, _ = seal_portfolio_review(
                dossier=dossier,
                answer=accepted,
                evidence_is_current=True,
                decision_policy=policy,
                playpen_root=self.playpen_root,
                actor_kind=actor.actor_kind,
                actor_id=actor.actor_id,
                dropped=actor.dropped,
            )
            # An accepted risk becomes the issue of its place among the accepted ones.
            said = {
                f"ISSUE-{place:03d}": lines[number]
                for place, (number, _) in enumerate(screened.items, start=1)
                if number in lines
            }
            # An answer already filed keeps the lines it was first admitted with.
            if said and not self.artifacts.exists(ANSWER_CATEGORY, record.record_hash):
                written = {"risk_lines": said, "risk_lines_of": receipt.receipt_hash}
                record = record.model_copy(update=written)
            outcome = self._submit_review(
                dossier, actor, dispatcher, expected_policy_hash=policy_hash
            )
            newly_filed = False
            if outcome.disposition == "ADMITTED":
                newly_filed = self._file_answer(record)
            delivery = (
                self.accepted_answer_delivery(
                    record,
                    accepted.model_dump(mode="json"),
                    task_id=outcome.task_id,
                    newly_filed=newly_filed,
                    input_hash=(
                        outcome.review.publication.review_key
                        if outcome.review is not None
                        else None
                    ),
                )
                if outcome.disposition in {"ADMITTED", "REUSED_EXACT"}
                else None
            )
            return replace(
                outcome,
                answer=answer_view(
                    record, delivery, record_filed=outcome.disposition == "ADMITTED"
                ),
            )

    def risk_lines(
        self, view: PortfolioReviewView, *, whole: bool = False
    ) -> dict[str, dict[str, object]]:
        """The short lines the reviewer wrote with this review's answer, as the person reads them,
        by issue, each cut to the bound a report keeps unless asked for `whole`; none for a review
        whose answer wrote none. A review carried forward reads those of the one review its Task
        names as carried. The lines are optional, so one that cannot be read is left out and the
        review reads without it."""
        receipt, dossier, key = view.receipt, view.dossier, view.publication.review_key
        try:
            if receipt.carried_forward:
                tasks = self.session.task_control_registry.tasks()
                task = next((task for task in tasks if task.input.input_hash == key), None)
                actor = None if task is None else self.recover_review_actor(task)
                if not isinstance(actor, CarriedPortfolioReviewActor):
                    return {}
                receipt, dossier = actor.receipt, actor.dossier
            bundle = _bundle_key(
                _review_binding(
                    receipt.dossier_hash,
                    receipt.decision_policy_hash,
                    assessment_schema_hash(dossier),
                )
            )
            number = 1
            while self.artifacts.exists(ANSWER_CATEGORY, answer_slot(bundle, number)):
                record = self.artifacts.load(
                    ANSWER_CATEGORY, answer_slot(bundle, number), AgentAnswerRecord
                )
                if record.risk_lines_of == receipt.receipt_hash:
                    named = {*finding_aliases(dossier), *open_issue_aliases(dossier)}
                    return {
                        k: {"text": line} if whole else short_line(line, named)
                        for k, line in record.risk_lines.items()
                    }
                number += 1
        except (OSError, ValueError):
            return {}
        return {}

    def submit_specialist_answer(
        self,
        *,
        bundle: AgentBundleRecord,
        answer: object,
        read_files: tuple[str, ...] | None = None,
        agent_run: AgentRun | None = None,
    ) -> dict[str, object]:
        """Seal one interpretation's shape and exact references without judging its science."""
        task_id = UUID(bundle.submission["task_id"])
        task = self.session.task_control_registry.task(task_id)
        binding: dict[str, object] = {
            "bundle_reference": bundle.record_hash,
            "role": bundle.role,
            "task_id": str(task_id),
            "task_record_hash": bundle.submission["task_record_hash"],
        }
        screened = screen_specialist_answer(answer, allowed_references=bundle.allowed_references)
        with self.session.mutation_gate.hold():  # one answer at a time, counted and filed
            record = self._next_answer(
                binding, answer, screened, read_files=read_files, agent_run=agent_run
            )
            filed = self.filed_answer(record)
            if filed is None and task.record_hash != bundle.submission["task_record_hash"]:
                raise PortfolioEvidenceReviewError("agent_bundle.specialist_task_changed")
            if record.verdict is AnswerVerdict.CORRECT:
                self._file_answer(record)
                return _answer_correction("actor_execution.specialist_answer_problems", record)
            newly_filed = False
            if filed is not None:
                record = filed
            else:
                accepted = screened.items[0][1] if screened.items else None
                record = AgentAnswerRecord.model_validate(
                    {
                        **record.model_dump(mode="json"),
                        "accepted_text": accepted.text if accepted is not None else None,
                        "accepted_references": accepted.references if accepted is not None else (),
                        "accepted_at": self.clock(),
                    }
                )
                newly_filed = self._file_answer(record)
            contribution: dict[str, object] = {
                "text": record.accepted_text,
                "references": list(record.accepted_references),
            }
            return {
                "disposition": "ADMITTED" if newly_filed else "REUSED_EXACT",
                "task_id": str(task_id),
                "lifecycle": str(task.lifecycle),
                "answer": answer_view(
                    record,
                    self.accepted_answer_delivery(
                        record, contribution, task_id=task_id, newly_filed=newly_filed
                    ),
                ),
            }

    def filed_answer(self, record: AgentAnswerRecord) -> AgentAnswerRecord | None:
        """Read the first filed terminal record for this exact answer digest and binding."""
        for number in range(1, record.number + 1):
            slot = answer_slot(record.bundle_key, number)
            if not self.artifacts.exists(ANSWER_CATEGORY, slot):
                break
            candidate = self.artifacts.load(ANSWER_CATEGORY, slot, AgentAnswerRecord)
            if candidate.answer_digest == record.answer_digest and candidate.verdict in {
                AnswerVerdict.ACCEPTED,
                AnswerVerdict.DONE,
            }:
                return candidate
        return None

    @verified_evidence_records()
    def read_accepted_answer(self, subject: Mapping[str, object]) -> dict[str, object]:
        """Read a sealed accepted contribution bound to one observed native answer.

        It opens one accepted event's answer, bundle and Task: a hook's, or a review thread's the
        Host accepted. Typed answers recover their screened input; generic ones match their digest.
        """
        metadata = {
            key: subject.get(key)
            for key in (
                "native_host",
                "native_session_id",
                "native_agent_id",
                "role",
                "submitted_by",
                "answer_reference",
                "bundle_reference",
            )
        }
        metadata["task_id"] = subject.get("reference")
        unavailable = {
            **metadata,
            "status": "UNAVAILABLE",
            "reason": "activity.accepted_answer_unavailable",
        }
        mismatch = {**unavailable, "reason": "activity.accepted_answer_binding_mismatch"}
        try:
            answer = self.artifacts.load(
                ANSWER_CATEGORY, str(subject.get("answer_reference")), AgentAnswerRecord
            )
            bundle = self.artifacts.load(
                BUNDLE_CATEGORY, str(subject.get("bundle_reference")), AgentBundleRecord
            )
            run = answer.agent_run
            if answer.verdict not in {AnswerVerdict.ACCEPTED, AnswerVerdict.DONE} or run is None:
                return unavailable
            if subject.get("authorship_basis") == "HOST_ACCEPTED":
                return self._read_accepted_contribution(
                    answer, bundle, subject.get("reference"), metadata
                )
            if run.basis != "HOOK" or run.agent_id is None or run.role is None:
                return unavailable
            if (
                subject.get("authorship_basis") != "HOOK"
                or subject.get("native_host") != run.host
                or subject.get("native_session_id") != run.session_id
                or subject.get("native_agent_id") != run.agent_id
                or subject.get("role") != run.role
                or subject.get("submitted_by") != run.session_id
            ):
                return mismatch
            return self._read_accepted_contribution(
                answer, bundle, subject.get("reference"), metadata
            )
        except (OSError, ValueError, TaskNotFoundError):
            return unavailable

    @verified_evidence_records()
    def read_product_accepted_answer(
        self, subject: Mapping[str, object], *, verdict: str
    ) -> dict[str, object]:
        """Read a sealed answer selected by an owner operation-return observation.

        Workspace activity verifies the row's source and authority first. The request's Session
        and Goal stay apart from the answer's stored attribution, never reconstructed.
        """
        metadata = {
            key: subject.get(key)
            for key in (
                "agent_role",
                "agent_vendor",
                "agent_session",
                "goal_id",
                "answer_reference",
                "bundle_reference",
                "task_id",
            )
        }
        metadata["record_kind"] = "PRODUCT_OPERATION"
        unavailable = {
            **metadata,
            "status": "UNAVAILABLE",
            "reason": "activity.accepted_answer_unavailable",
        }
        mismatch = {**unavailable, "reason": "activity.accepted_answer_binding_mismatch"}
        try:
            answer = self.artifacts.load(
                ANSWER_CATEGORY, str(subject.get("answer_reference")), AgentAnswerRecord
            )
            bundle = self.artifacts.load(
                BUNDLE_CATEGORY, str(subject.get("bundle_reference")), AgentBundleRecord
            )
            if answer.verdict not in {AnswerVerdict.ACCEPTED, AnswerVerdict.DONE}:
                return unavailable
            if answer.verdict.value != verdict or subject.get("agent_role") != bundle.role:
                return mismatch
            goal = subject.get("goal_id")
            if goal is not None and str(UUID(str(goal))) != goal:
                return mismatch
            vendor, session = subject.get("agent_vendor"), subject.get("agent_session")
            if (vendor is None) != (session is None) or (
                vendor is not None
                and (
                    vendor not in AGENT_HOSTS
                    or not isinstance(session, str)
                    or not 1 <= len(session) <= 128
                )
            ):
                return mismatch
            read = self._read_accepted_contribution(
                answer, bundle, subject.get("task_id"), metadata
            )
            if read.get("status") == "AVAILABLE":
                read["recorded_agent"] = (
                    None if answer.agent_run is None else answer.agent_run.model_dump(mode="json")
                )
            return read
        except (OSError, ValueError, TaskNotFoundError):
            return unavailable

    def _read_accepted_contribution(
        self,
        answer: AgentAnswerRecord,
        bundle: AgentBundleRecord,
        task_reference: object,
        metadata: Mapping[str, object],
    ) -> dict[str, object]:
        """Reopen the exact Task and sealed contribution for either selected receipt."""
        unavailable = {
            **metadata,
            "status": "UNAVAILABLE",
            "reason": "activity.accepted_answer_unavailable",
        }
        mismatch = {**unavailable, "reason": "activity.accepted_answer_binding_mismatch"}
        try:
            task_id = UUID(str(task_reference))
            task = self.session.task_control_registry.task(task_id)
            if str(task.task_id) != task_reference:
                return mismatch
            submission = bundle.submission
            contribution: dict[str, object]
            if "operation" not in submission:
                if submission.get("task_id") != str(task_id) or not submission.get(
                    "task_record_hash"
                ):
                    return mismatch
                binding: dict[str, object] = {
                    "bundle_reference": bundle.record_hash,
                    "role": bundle.role,
                    "task_id": str(task_id),
                    "task_record_hash": submission["task_record_hash"],
                }
                if answer.accepted_text is None:
                    return unavailable
                contribution = {
                    "text": answer.accepted_text,
                    "references": list(answer.accepted_references),
                }
                digests = {answer_digest(contribution)}
                if not answer.accepted_references:
                    digests.add(answer_digest({"text": answer.accepted_text}))
                if (
                    answer.answer_digest not in digests
                    or answer.accepted_items != (1,)
                    or any(
                        value not in bundle.allowed_references
                        for value in answer.accepted_references
                    )
                ):
                    return mismatch
            elif (
                task.input.task_kind == AlternativeEvidenceDocumentTaskAdapter.task_kind
                and task.input.input_schema_id == EVIDENCE_INPUT_SCHEMA_ID
                and task.input.payload.get("purpose") == "SUBMITTED_ANALYSIS"
            ):
                if (
                    not {"request", "admission", "obligation", "submitted_analysis"}
                    <= task.input.payload.keys()
                ):
                    return unavailable
                command = AlternativeEvidenceRefreshCommand.recover(application=self, task=task)
                submitted = command.submitted_analysis
                adapter = self.evidence_task_adapter
                if submitted is None or submitted.answer is None or adapter is None:
                    return unavailable
                _, context = adapter.analysis_context(
                    submitted.prepared_task_id,
                    now=task.admitted_at,
                    unit_id=submitted.prepared_unit_id,
                )
                context_hash = context.get("analysis_context_hash")
                if not isinstance(context_hash, str):
                    return unavailable
                if (
                    submission.get("operation") != "EVIDENCE_ANALYSIS_SUBMIT"
                    or submission.get("task_id") != str(submitted.prepared_task_id)
                    or submission.get("evidence_unit_id") != submitted.prepared_unit_id
                    or submission.get("analysis_context_hash") != context_hash
                    or submitted.packet_hash != context.get("packet_hash")
                    or submitted.analysis_policy_hash != context.get("analysis_policy_hash")
                    or submitted.decision_policy_hash != context.get("decision_policy_hash")
                ):
                    return mismatch
                binding = {
                    "role": "alternative_evidence.analyst",
                    "task_id": str(submitted.prepared_task_id),
                    "unit_id": submitted.prepared_unit_id,
                    "analysis_context_hash": context_hash,
                }
                contribution = submitted.answer.model_dump(mode="json")
            elif (
                task.input.task_kind == CRO_REVIEW_COMMAND
                and task.input.input_schema_id == CRO_INPUT_SCHEMA_ID
                and "prepared_answer" in task.input.payload
            ):
                if (
                    not {
                        "actor_kind",
                        "actor_id",
                        "dossier_hash",
                        "decision_policy_hash",
                        "submission_hash",
                    }
                    <= task.input.payload.keys()
                ):
                    return unavailable
                actor = self.recover_review_actor(task)
                if not isinstance(actor, SubmittedPortfolioReviewActor):
                    return unavailable
                dossier = self.artifacts.load(
                    "cro-review-dossiers",
                    str(task.input.payload["dossier_hash"]),
                    PortfolioReviewDossier,
                )
                schema_hash = assessment_schema_hash(dossier)
                if (
                    submission.get("operation") != "CRO_REVIEW_SUBMIT"
                    or submission.get("review_dossier_hash") != dossier.dossier_hash
                    or submission.get("review_policy_hash")
                    != task.input.payload["decision_policy_hash"]
                    or submission.get("review_schema_hash") != schema_hash
                ):
                    return mismatch
                binding = {
                    "role": "chief_risk_officer.reviewer",
                    "dossier_hash": dossier.dossier_hash,
                    "policy_hash": task.input.payload["decision_policy_hash"],
                    "schema_hash": schema_hash,
                }
                contribution = actor.answer.model_dump(mode="json")
            else:
                return unavailable
            if str(canonical_hash(binding)) != answer.bundle_key:
                return mismatch
            return {
                **metadata,
                "status": "AVAILABLE",
                "verdict": answer.verdict.value,
                "answer_digest": answer.answer_digest,
                "contribution": contribution,
            }
        except (OSError, ValueError, TaskNotFoundError):
            return unavailable

    def accepted_answer_delivery(
        self,
        record: AgentAnswerRecord,
        contribution: Mapping[str, object],
        *,
        task_id: UUID | None = None,
        input_hash: str | None = None,
        newly_filed: bool = False,
    ) -> dict[str, object] | None:
        """Project optional Team metadata without undoing scientific acceptance.

        The scientific admission and answer filing have already succeeded. A failure
        reading their conversation metadata is returned as observation unavailability.
        """
        try:
            return self._accepted_answer_delivery(
                record,
                contribution,
                task_id=task_id,
                input_hash=input_hash,
                newly_filed=newly_filed,
            )
        except Exception:
            return {"status": "UNAVAILABLE", "reason": "native_bridge.accepted_answer_not_recorded"}

    def _accepted_answer_delivery(
        self,
        record: AgentAnswerRecord,
        contribution: Mapping[str, object],
        *,
        task_id: UUID | None,
        input_hash: str | None,
        newly_filed: bool,
    ) -> dict[str, object] | None:
        """Resolve the generic filed answer and exact admitted Task for observation.

        Exact retries use the first filed acceptable answer with this digest, including
        its original author. An unfiled answer and a correction confer no credit. The
        contribution comes only from the screened accepted part, so dropped items never appear.
        A publication reused without a filed accepted answer supplies no author. A
        retry may repair a missed observation, retaining the original filed authorship.
        """
        filed = self.filed_answer(record)
        if filed is None:
            return None
        if task_id is None:
            tasks = [
                task
                for task in self.session.task_control_registry.tasks()
                if input_hash is not None and task.input.input_hash == input_hash
            ]
            if len(tasks) != 1:
                return {
                    "status": "UNAVAILABLE",
                    "reason": "native_bridge.accepted_answer_not_recorded",
                }
            task_id = tasks[0].task_id
        return {
            "answer_record": filed.model_dump(mode="json"),
            "contribution": dict(contribution),
            "task_id": str(task_id),
            "first_submission": newly_filed and filed.record_hash == record.record_hash,
        }

    def _book_packet(
        self, chosen: BookSelector, *, task_id: UUID, unit_id: str | None
    ) -> tuple[
        AlternativeEvidencePacket,
        dict[str, object],
        ResolvedBookScope,
        dict[tuple[str, ...], tuple[str, AlternativeEvidenceResearchObligation]],
        tuple[str, AlternativeEvidenceResearchObligation],
    ]:
        """One prepared packet that is one of this book's units at its own
        cutoff -- the same issuers, the same question -- or a named refusal."""

        adapter = self.evidence_task_adapter
        if adapter is None:
            raise PortfolioEvidenceReviewError("product_host.evidence_task_adapter_absent")
        packet, context = adapter.analysis_context(task_id, now=self.clock(), unit_id=unit_id)
        resolved = self.resolve_book(chosen)
        units = self._unit_obligations(resolved.scope, evidence_as_of=packet.request.evidence_as_of)
        expected = units.get(tuple(packet.request.ordered_entity_ids))
        if expected is None or packet.obligation != expected[1]:
            raise PortfolioEvidenceReviewError("alternative_evidence.prepared_book_scope_mismatch")
        return packet, context, resolved, units, expected

    def _analysis_submission(
        self,
        chosen: BookSelector | TryoutSelector,
        *,
        task_id: UUID,
        unit_id: str | None,
        context_hash: str,
    ) -> dict[str, str]:
        """The operation document an answer to this packet completes."""

        selector_fields = chosen.request_fields()
        return {
            "operation": "EVIDENCE_ANALYSIS_SUBMIT",
            **selector_fields,
            "task_id": str(task_id),
            **({} if unit_id is None else {"evidence_unit_id": unit_id}),
            "analysis_context_hash": context_hash,
        }

    def _review_submission(
        self, dossier: PortfolioReviewDossier, *, read_at: datetime
    ) -> dict[str, str]:
        """The operation document an answer to this dossier, read at ``read_at``, completes."""

        return {
            "operation": "CRO_REVIEW_SUBMIT",
            **self._selector_for_dossier(dossier).request_fields(),
            "review_dossier_hash": dossier.dossier_hash,
            "review_policy_hash": self._decision_policy().binding_hash,
            "review_schema_hash": assessment_schema_hash(dossier),
            "review_read_at": read_at.isoformat(),
        }

    def _next_answer(
        self,
        binding: dict[str, object] | str,
        raw: object,
        screened: ScreenedAnswer[Any],
        *,
        read_files: tuple[str, ...] | None = None,
        agent_run: AgentRun | None = None,
    ) -> AgentAnswerRecord:
        """Count one answer against its bundle: its verdict follows the
        corrections already filed for the same binding, so the count survives
        a restart. Nothing is filed here -- a correction is filed at once, an
        acceptable answer only when a Task admits it, so a refused request or
        an exact reuse never spends one of the bundle's answers. A bundle whose
        corrections ran out (DONE) reads no other answer: the same one again is
        its own record, whose receipt the exact reuse returns. An accepted
        answer closes nothing: another is a review of its own."""

        bundle_key = _bundle_key(binding)
        digest = answer_digest(raw)
        number, corrections = 1, 0
        while self.artifacts.exists(ANSWER_CATEGORY, answer_slot(bundle_key, number)):
            filed = self.artifacts.load(
                ANSWER_CATEGORY, answer_slot(bundle_key, number), AgentAnswerRecord
            )
            if filed.verdict is AnswerVerdict.DONE:
                if filed.answer_digest != digest:
                    raise PortfolioEvidenceReviewError("agent_bundle.answer_settled")
                return filed
            corrections = filed.corrections_used
            number += 1
        verdict = answer_verdict(clean=screened.clean, corrections_used=corrections)
        record = AgentAnswerRecord(
            bundle_key=bundle_key,
            number=number,
            verdict=verdict,
            corrections_used=corrections + (1 if verdict is AnswerVerdict.CORRECT else 0),
            problems=screened.problems[:256],
            accepted_items=screened.accepted_numbers[:256],
            answer_digest=digest,
            read_files=read_files,
            agent_run=agent_run,
            record_hash=answer_slot(bundle_key, number),
        )
        if place := ANSWER_PLACING.get():
            place()
        return record

    @contextmanager
    def _answer_turn(self, binding: dict[str, object]) -> Iterator[None]:
        """Hold one binding's turn: its next answer is counted, admitted and filed before another
        is counted, so two answers sent at once are numbered one and two, each kept."""
        key = _bundle_key(binding)
        with self._answer_turns_lock:
            turn = self._answer_turns.setdefault(key, threading.Lock())
        with turn:
            yield

    def _file_answer(self, record: AgentAnswerRecord) -> bool:
        """File one answer in its slot. The same record again is the one filed -- a DONE answer
        sent again, however old its record -- and another in a slot already taken is
        refused, never skipped."""
        if not self.artifacts.exists(ANSWER_CATEGORY, record.record_hash):
            if record.verdict is AnswerVerdict.CORRECT and (intent := ANSWER_FILING.get()):
                intent(record)  # named on its thread before it exists
            self.artifacts.publish(ANSWER_CATEGORY, record.record_hash, record)
            return True
        filed = self.artifacts.load(ANSWER_CATEGORY, record.record_hash, AgentAnswerRecord)
        if filed != record:
            raise PortfolioEvidenceReviewError("agent_bundle.answer_slot_taken")
        return False

    def _submit_review(
        self,
        dossier: PortfolioReviewDossier,
        reviewer: PortfolioReviewActor,
        dispatcher: LocalBackgroundDispatcher,
        *,
        expected_policy_hash: str | None = None,
    ) -> ReviewOutcome:
        contract = self.review_task_contract(dossier=dossier, actor=reviewer)
        envelope, _goal, _plan = contract
        if (
            expected_policy_hash is not None
            and envelope.payload["decision_policy_hash"] != expected_policy_hash
        ):
            raise PortfolioEvidenceReviewError("chief_risk_officer.external_review_binding_changed")
        self.artifacts.publish("cro-review-dossiers", dossier.dossier_hash, dossier)
        existing = self.review_publications.find_for_review_key(envelope.input_hash)
        if existing is not None:
            record_reviewed_book(existing.publication)
            return ReviewOutcome(
                disposition="REUSED_EXACT",
                detail="This exact review was already published.",
                review=existing,
            )
        command = PortfolioReviewCommand(
            application=self, dossier=dossier, actor=reviewer, contract=contract
        )
        return _submitted(dispatcher.submit(command))

    def drive_review_task(
        self,
        *,
        actor: PortfolioReviewActor,
        task_id: UUID | None = None,
        expected_task_hash: str | None = None,
    ) -> None:
        """Drive the admitted review using the explicitly bound actor adapter.

        Args:
            actor: Explicit review actor.
            task_id: Optional exact admitted task.
            expected_task_hash: Optional optimistic task identity.
        """
        self._run(
            self._review_adapter(actor), task_id=task_id, expected_task_hash=expected_task_hash
        )

    def published_review_for_book(
        self,
        book: SealedBook,
        *,
        analysis_publication_hash: str | None = None,
        result_hash: str | None = None,
        use_selected_analysis: bool = True,
    ) -> PortfolioReviewView | None:
        """Read the newest published recommendation for this exact book.

        The published recommendation this workspace holds for this exact book,
        if any: the newest, chosen from the publication records and read once
        -- a book reviewed every day holds a review a day.

        `use_selected_analysis=False` reads the book's latest published review independently
        of a currently selected Evidence analysis, as an activation decision requires.
        `result_hash` binds that read to the exact installed result the book Task published.
        """
        wanted = (
            self.selected_analysis_publication_hash if use_selected_analysis else None,
            analysis_publication_hash,
        )
        # The newest day holding a review of the book holds its newest review:
        # older records are not read (Z2).
        days = self._review_days(None)
        for group in (None,) if days is None else days:
            publications = [
                value
                for value in self._book_publications(book, group)
                if all(
                    named is None or value.analysis_publication_hash == named for named in wanted
                )
                and (result_hash is None or value.result_hash == result_hash)
            ]
            if publications:
                newest = max(
                    publications, key=lambda value: (value.published_at, value.publication_hash)
                )
                return self.review_publications.read(newest.publication_hash)
        return None

    def published_review_named(
        self, task_id: UUID, names: Sequence[str]
    ) -> PortfolioReviewPublication | None:
        """The newest review record of one update's publication, by the names its Task gives it:
        read from the records alone, with no book opened and nothing proved."""
        days = self._review_days(None)
        for group in (None,) if days is None else days:
            found = [
                value
                for value in self._review_records(group)
                if (subject := value.update_subject) is not None
                and subject.update_task_id == task_id
                and subject.update_publication_hash in names
            ]
            if found:
                return max(found, key=lambda value: (value.published_at, value.publication_hash))
        return None

    def _review_records(
        self, identities: tuple[str, ...] | None = None
    ) -> tuple[PortfolioReviewPublication, ...]:
        """Every review's publication record, or the named ones."""
        store = self.review_publications.store
        if identities is None:
            return tuple(store.values("cro-review-publications", PortfolioReviewPublication))
        return tuple(
            store.load("cro-review-publications", identity, PortfolioReviewPublication)
            for identity in identities
        )

    def _review_days(self, since: datetime | None) -> tuple[tuple[str, ...], ...] | None:
        """The review publication records published since a moment, one group
        a day, newest first; None without the runtime that keeps the days."""

        adapter = self.evidence_task_adapter
        if adapter is None:
            return None
        return adapter.runtime.days_of("cro-review-publications", "published_at").by_day(since)

    def _book_publications(
        self, book: SealedBook, identities: tuple[str, ...] | None = None
    ) -> tuple[PortfolioReviewPublication, ...]:
        """The publication record of every review of this exact book -- among
        the named records, when named."""

        wanted = book_key(
            book.report_hash, book.update_subject, book.experiment_subject, book.authority
        )
        return tuple(
            publication
            for publication in self._review_records(identities)
            if review_book_key(publication) == wanted
        )

    def _published_reviews_for_book(
        self, book: SealedBook, *, since: datetime | None = None
    ) -> tuple[PortfolioReviewView, ...]:
        """Every published recommendation this workspace holds for this exact
        book -- since a moment, when the caller asks about analyses no earlier
        review could have read."""

        days = None if since is None else self._review_days(since)
        return tuple(
            self.review_publications.read(publication.publication_hash)
            for publication in self._book_publications(
                book, None if days is None else tuple(i for group in days for i in group)
            )
            if since is None or publication.published_at >= since
        )

    def review_changes(
        self, publication_hash: str, prior_publication_hash: str
    ) -> dict[str, object]:
        """Compare exact published review facts and report incomparable subjects explicitly.

        What changed between two published reviews, as facts a reader can trace: findings new,
        changed, no longer found or unchanged (matched on issuer set, topic and the analyst's own
        words, never by handle, which is per publication), dispositions that moved, coverage and
        issuer position changes, and the sources each side stood on. Unavailable, with the reason,
        when the two reviews are not comparable (another book, another subject). Never a judgment: a
        finding that is no longer found is reported as that, not as resolved.
        """
        current = self.review_publications.read(publication_hash)
        prior = self.review_publications.read(prior_publication_hash)
        head, base = current.dossier, prior.dossier
        subject = (
            head.book_authority,
            head.update_subject,
            head.experiment_subject,
            head.registry_hash,
        )
        prior_subject = (
            base.book_authority,
            base.update_subject,
            base.experiment_subject,
            base.registry_hash,
        )
        if subject != prior_subject:
            return {
                "status": "REVIEWS_NOT_COMPARABLE",
                "reason": "the two reviews are of different books or subjects",
                "current_publication_hash": publication_hash,
                "prior_publication_hash": prior_publication_hash,
            }
        # The prior must come first: by publication, then -- for two reviews
        # published in the same instant -- by the evidence cutoff each read.
        if (prior.publication.published_at, base.evidence_as_of) > (
            current.publication.published_at,
            head.evidence_as_of,
        ):
            return {
                "status": "REVIEWS_NOT_COMPARABLE",
                "reason": (
                    "the prior review was published after the current one"
                    if prior.publication.published_at > current.publication.published_at
                    else "the prior review reads evidence as of a later cutoff than the current one"
                ),
                "current_publication_hash": publication_hash,
                "prior_publication_hash": prior_publication_hash,
            }

        def key(finding: Any) -> tuple[str, str, str]:
            return (
                ",".join(sorted(finding.affected_entities)),
                str(finding.topic),
                " ".join(finding.summary.split()),
            )

        def loose_key(finding: Any) -> tuple[str, str]:
            return (",".join(sorted(finding.affected_entities)), str(finding.topic))

        base_by_key = {key(f): f for f in base.findings}
        head_dispositions, base_dispositions = (
            finding_dispositions(current),
            finding_dispositions(prior),
        )
        unchanged: list[dict[str, object]] = []
        changed: list[dict[str, object]] = []
        new: list[dict[str, object]] = []
        gone: list[dict[str, object]] = []
        base_loose: dict[tuple[str, str], list[Any]] = {}
        for finding in base.findings:
            base_loose.setdefault(loose_key(finding), []).append(finding)
        matched_base: set[str] = set()
        for finding in head.findings:
            exact = base_by_key.get(key(finding))
            if exact is not None:
                matched_base.add(exact.finding_handle)
                now_disposition = head_dispositions.get(finding.finding_handle)
                then_disposition = base_dispositions.get(exact.finding_handle)
                unchanged.append(
                    {
                        "finding_handle": finding.finding_handle,
                        "prior_finding_handle": exact.finding_handle,
                        "affected_entities": list(finding.affected_entities),
                        "topic": str(finding.topic),
                        "summary": finding.summary,
                        "disposition": now_disposition,
                        "prior_disposition": then_disposition,
                        "disposition_moved": now_disposition != then_disposition,
                    }
                )
                continue
            candidates = [
                f
                for f in base_loose.get(loose_key(finding), ())
                if f.finding_handle not in matched_base
            ]
            if candidates:
                previous = candidates[0]
                matched_base.add(previous.finding_handle)
                changed.append(
                    {
                        "finding_handle": finding.finding_handle,
                        "prior_finding_handle": previous.finding_handle,
                        "affected_entities": list(finding.affected_entities),
                        "topic": str(finding.topic),
                        "summary": finding.summary,
                        "prior_summary": previous.summary,
                        "lifecycle": str(finding.lifecycle),
                        "prior_lifecycle": str(previous.lifecycle),
                        "disposition": head_dispositions.get(finding.finding_handle),
                        "prior_disposition": base_dispositions.get(previous.finding_handle),
                    }
                )
                continue
            new.append(
                {
                    "finding_handle": finding.finding_handle,
                    "affected_entities": list(finding.affected_entities),
                    "topic": str(finding.topic),
                    "summary": finding.summary,
                    "disposition": head_dispositions.get(finding.finding_handle),
                }
            )
        for finding in base.findings:
            if finding.finding_handle not in matched_base:
                gone.append(
                    {
                        "prior_finding_handle": finding.finding_handle,
                        "affected_entities": list(finding.affected_entities),
                        "topic": str(finding.topic),
                        "summary": finding.summary,
                        "prior_disposition": base_dispositions.get(finding.finding_handle),
                        "meaning": "no longer among the current findings; not thereby resolved",
                    }
                )
        head_issuers = {i.entity_id: i for i in head.issuers}
        base_issuers = {i.entity_id: i for i in base.issuers}
        positions = []
        for entity in sorted(set(head_issuers) | set(base_issuers)):
            now, before = head_issuers.get(entity), base_issuers.get(entity)
            if now is None or before is None:
                positions.append(
                    {
                        "entity_id": entity,
                        "change": "ENTERED_SCOPE" if before is None else "LEFT_SCOPE",
                        "ending_weight": None if now is None else now.ending_weight,
                        "prior_ending_weight": None if before is None else before.ending_weight,
                    }
                )
            elif (
                now.ending_weight != before.ending_weight
                or now.transition != before.transition
                or now.review_state != before.review_state
            ):
                positions.append(
                    {
                        "entity_id": entity,
                        "change": "CHANGED",
                        "ending_weight": now.ending_weight,
                        "prior_ending_weight": before.ending_weight,
                        "transition": now.transition,
                        "prior_transition": before.transition,
                        "review_state": now.review_state,
                        "prior_review_state": before.review_state,
                    }
                )
        coverage = {
            name: {
                "current": getattr(head.coverage, name),
                "prior": getattr(base.coverage, name),
            }
            for name in (
                "reviewed_ending_weight_coverage",
                "reviewed_absolute_change_coverage",
                "mapping_coverage",
                "selected_issuer_coverage",
            )
            if getattr(head.coverage, name) != getattr(base.coverage, name)
        }
        typed_changes = self._typed_disclosure_changes(head, base)
        return {
            "status": "REVIEW_CHANGES",
            "current_publication_hash": publication_hash,
            "prior_publication_hash": prior_publication_hash,
            "current_published_at": current.publication.published_at.isoformat(),
            "prior_published_at": prior.publication.published_at.isoformat(),
            "current_evidence_as_of": head.evidence_as_of.isoformat(),
            "prior_evidence_as_of": base.evidence_as_of.isoformat(),
            "route": {
                "current": str(current.recommendation.route),
                "prior": str(prior.recommendation.route),
            },
            "review_state": {
                "current": str(current.recommendation.review_state),
                "prior": str(prior.recommendation.review_state),
            },
            "findings": {
                "new": new,
                "changed": changed,
                "no_longer_found": gone,
                "unchanged": unchanged,
            },
            "dispositions_moved": [e for e in unchanged if e["disposition_moved"]],
            "coverage_changes": coverage,
            "position_changes": positions,
            "typed_disclosure_changes": typed_changes,
            "sources": {
                "current_publications": list(head.evidence_publication_hashes),
                "prior_publications": list(base.evidence_publication_hashes),
            },
            "claim": (
                "Matched on issuers, topic and the analyst's words; a finding no longer found "
                "is reported as absent, never as resolved; nothing here re-judges either review."
            ),
        }

    def _typed_disclosure_changes(
        self, head: PortfolioReviewDossier, base: PortfolioReviewDossier
    ) -> dict[str, object]:
        """The typed disclosure families of two reviews compared as facts:
        each (issuer, family, form, item) scope's movement between the prior
        review's evidence and the current one's, under the rules each ran.
        Unavailable, with the reason, when either side's evidence did not run
        the families or cannot be replayed."""

        service = self._require_evidence_publications()
        now = self.clock()

        replay = partial(service.replay, now=now)
        current, current_rules = typed_disclosure_records(head, replay)
        prior, prior_rules = typed_disclosure_records(base, replay)
        if current_rules is None or prior_rules is None:
            return {
                "status": "TYPED_DISCLOSURES_NOT_COMPARABLE",
                "reason": "the typed disclosure families did not run for "
                + (
                    "either review"
                    if current_rules is None and prior_rules is None
                    else "one review"
                ),
            }
        changes = compare_typed_disclosures(
            current=tuple(current),
            prior=tuple(prior),
            current_rules=current_rules,
            prior_rules=prior_rules,
        )
        return {
            "status": "TYPED_DISCLOSURE_CHANGES",
            "current_rules": {"rules_id": current_rules[0], "definitions_hash": current_rules[1]},
            "prior_rules": {"rules_id": prior_rules[0], "definitions_hash": prior_rules[1]},
            "changes": [
                {
                    "scope": value.key,
                    "kind": value.kind,
                    "detail": value.detail,
                    "current_observation_id": value.current_observation_id,
                    "prior_observation_id": value.prior_observation_id,
                    "current_state": value.current_state,
                    "prior_state": value.prior_state,
                    "changed_fields": list(value.changed_fields),
                }
                for value in changes
            ],
            "claim": (
                "Compared per issuer, family, form and item under the rules each side ran, "
                "assertion by assertion on the parsed fields (quantity, terms, persons, "
                "qualifiers), not on event labels alone; a scope no longer observed is "
                "reported as that, never as resolved; a change under different rules or from "
                "the same source bytes is named as such; a re-reported period changes what it "
                "states, it does not create a new event."
            ),
        }

    # ------------------------------------------------------------ projection

    def _admission_view(self) -> dict[str, object]:
        """The bounds every preparation of this host runs under, as admitted:
        the documents per issuer (the workspace's consent, for official
        acquisition), the per-document cap and the acquisition window a
        request carries from its cutoff. Stated before any request; never
        raised after a refusal."""

        policy = self.evidence_policy.source_policy
        refusal = self.source_refusal()
        return {
            "maximum_documents_per_issuer": policy.maximum_documents_per_issuer,
            "maximum_document_bytes": policy.maximum_document_bytes,
            "acquisition_window_seconds": self.evidence_policy.acquisition_window_seconds,
            **({} if refusal is None else {"source_refusal": refusal}),
        }

    def _campaign_view(self) -> dict[str, object] | None:
        """The durable campaign the live source spends, read from its ledger
        at this moment -- what is consumed, what remains and what is still
        reserved -- never the admission's snapshot. None when no campaign
        was named or the host prepares from a recorded package."""

        return None if self.campaign_summary is None else self.campaign_summary()

    def _book_projection(self, resolved: ResolvedBookScope | SealedBook) -> EvidenceCroBook:
        mapped = resolved if isinstance(resolved, ResolvedBookScope) else None
        book = resolved.book if isinstance(resolved, ResolvedBookScope) else resolved
        return book_projection(
            authority=book.authority,
            result_hash=book.result_hash,
            formation_session=None if mapped is None else mapped.projection.formation_session,
            held_count=None if mapped is None else mapped.projection.held_count,
            update_subject=None
            if book.update_subject is None
            else book.update_subject.model_dump(mode="json"),
            experiment_subject=None
            if book.experiment_subject is None
            else book.experiment_subject.model_dump(mode="json"),
            committee_context=book.committee_context,
            holdings=None
            if mapped is None
            else largest_holdings(
                {p.listing_id: p.ending_weight for p in mapped.projection.positions},
                {p.listing_id: p.ticker for p in mapped.projection.positions},
            ),
        )

    # Publication and document readers.

    def _publication_days(self) -> RecordDays | None:
        """The analysis publications' dated index, where the Evidence runtime keeps one."""

        adapter = self.evidence_task_adapter
        return (
            None if adapter is None else adapter.runtime.record_days[ANALYSIS_PUBLICATION_CATEGORY]
        )

    def documents(self, *, page: int | None = None) -> dict[str, object]:
        """The workspace's retained SEC documents, newest accepted first, a page at a time (A6).

        Every registered issuer's committed references through the local sources' own reader,
        one per accession, as the references state them (their bodies verified at use, as
        every reader of them verifies). Nothing is fetched, and no book is needed.

        Args:
            page: The page, from 1; the first when None.

        Returns:
            The page's documents, the page and the page count, the total, and the next page's
            request while one remains.

        Raises:
            PortfolioEvidenceReviewError: `alternative_evidence.documents_page_out_of_range`
                for a page past the last.
        """
        adapter = self.evidence_task_adapter
        if adapter is None:
            return documents_absent(self.default_selector(None))
        sources = adapter.runtime.local_sources
        rows = [
            {
                "entity_id": reference.entity_id,
                "cik": reference.source_cik,
                "document_type": reference.document_type,
                "revision": reference.revision,
                "title": reference.title,
                "accepted_at": None
                if reference.accepted_at is None
                else reference.accepted_at.isoformat(),
                "available_at": reference.available_at.isoformat(),
                "report_period_end": None
                if reference.report_period_end is None
                else reference.report_period_end.isoformat(),
                "content_bytes": reference.content_bytes,
                "retrieved_at": None
                if reference.retrieved_at is None
                else reference.retrieved_at.isoformat(),
            }
            for entity, cik in sorted(self._issuer_ciks().items())
            for reference in sources.holdings(entity_id=entity, cik=cik)
        ]
        rows.sort(
            key=lambda row: (str(row["accepted_at"] or ""), str(row["revision"])), reverse=True
        )
        page_count = max(1, math.ceil(len(rows) / _DOCUMENTS_PAGE))
        number = 1 if page is None else page
        if not 1 <= number <= page_count:
            raise PortfolioEvidenceReviewError(
                f"alternative_evidence.documents_page_out_of_range:{number} of {page_count}"
            )
        refused_documents: list[dict[str, object]] = []
        for category, identity, failure_code in sources.damaged_artifacts:
            words = refusal_words(f"{failure_code}:{identity}")
            refused_documents.append(
                {
                    "status": "REFUSED",
                    "artifact_kind": category,
                    "artifact_hash": identity,
                    "failure_code": failure_code,
                    "detail": words.get("detail")
                    or (
                        f"The retained Evidence commitment {identity} ({category}) could not be "
                        f"read ({failure_code}). Its record is refused; other readable "
                        "commitments remain listed. Inspect stored files and workspace backups "
                        "before relying on this commitment."
                    ),
                    "next_action": words.get("next_action"),
                    "next_requests": {
                        "documents": {
                            "operation": "EVIDENCE_DOCUMENTS",
                            "documents_page": number,
                        },
                        "storage": {"operation": "STORAGE_READBACK"},
                        "workspace": {"operation": "WORKSPACE_SHOW"},
                        "backups": {"operation": "WORKSPACE_BACKUPS"},
                    },
                }
            )
        answer: dict[str, object] = {
            "status": "EVIDENCE_DOCUMENTS",
            "documents": rows[(number - 1) * _DOCUMENTS_PAGE : number * _DOCUMENTS_PAGE],
            "page": number,
            "page_count": page_count,
            "total": len(rows),
            "retained_bytes": sum(int(str(row["content_bytes"])) for row in rows),
            "next_requests": {}
            if number == page_count
            else {"next": {"operation": "EVIDENCE_DOCUMENTS", "documents_page": number + 1}},
            "claim": (
                "What this workspace holds, from its sealed references; nothing was fetched, "
                "and no source's freshness is claimed."
            ),
        }
        if refused_documents:
            answer["refused_documents"] = refused_documents
        return answer

    def _issuer_ciks(self) -> dict[str, str]:
        """Each registered issuer's CIK by its entity id; none without a registry."""
        registry = self.registry
        return (
            {} if registry is None else {value.entity_id: value.cik for value in registry.entries}
        )

    def _require_evidence_publications(self) -> AlternativeEvidenceAnalysisPublicationService:
        if self.evidence_publications is None:
            raise PortfolioEvidenceReviewError("product_host.evidence_review_service_absent")
        return self.evidence_publications

    def _decision_policy(self) -> CROHostPolicyBinding:
        return build_portfolio_review_policy_binding(self.playpen_root)

    def _review_adapter(self, actor: PortfolioReviewActor) -> PortfolioReviewTaskAdapter:
        return PortfolioReviewTaskAdapter(
            registry=self.session.task_control_registry,
            artifacts=self.artifacts,
            resources=PortfolioReviewTaskResources(
                actor=actor,
                decision_policy=self._decision_policy(),
                playpen_root=self.playpen_root,
                publications=self.review_publications,
                evidence_publications=self._require_evidence_publications(),
                response_schema_hash=self.response_schema_hash,
                typed_user_authority=self.typed_user_authority,
                actor_kind=str(getattr(actor, "actor_kind", "INSTALLED_AGENT")),
                actor_id=str(getattr(actor, "actor_id", "installed-agent")),
                clock=self.clock,
                verify_update_subject=self._verify_update_subject,
                verify_experiment_subject=self._verify_experiment_subject,
                verify_external_review_context=self._verify_external_review_context,
                update_held=lambda task: self.update_held(task),
            ),
        )

    def _verify_experiment_subject(self, subject: PortfolioExperimentReviewSubject) -> None:
        book = open_sealed_book(
            self.inputs(),
            BookSelector(
                experiment_task_id=subject.experiment_task_id,
                experiment_receipt_hash=subject.experiment_receipt_hash,
                portfolio_session=subject.portfolio_session.isoformat(),
            ),
        )
        if book.experiment_subject != subject:
            raise PortfolioEvidenceReviewError(
                "product_host.evidence_review_experiment_subject_mismatch"
            )

    def carried_issue_reads(
        self,
        dossier: PortfolioReviewDossier,
        *,
        book: SealedBook,
        scope: PortfolioIssuerScope | None,
    ) -> tuple[CarriedIssueRead, ...]:
        """Read issue context beside a book its caller already opened."""
        current_day = dossier_book_date(dossier)
        if current_day is None and book.report is not None:
            current_day = book.report.window_end_book.formation_session.isoformat()
        report_dates: dict[str, str] = (
            {book.report_hash: current_day}
            if book.report_hash is not None and current_day is not None
            else {}
        )

        def report_book_date(value: PortfolioReviewDossier) -> str | None:
            digest = value.report_hash
            if digest is None:
                return None
            if digest not in report_dates:
                book = self._open_book(self.inputs(), self._selector_for_dossier(value))
                if book.report is None or book.report_hash != digest:
                    raise PortfolioEvidenceReviewError(
                        "product_host.evidence_review_report_mismatch"
                    )
                report_dates[digest] = book.report.window_end_book.formation_session.isoformat()
            return report_dates[digest]

        return self.review_publications.carried_issue_reads(
            dossier, scope=scope, current_book_date=current_day, report_book_date=report_book_date
        )

    @staticmethod
    def _selector_for_dossier(dossier: PortfolioReviewDossier) -> BookSelector:
        if dossier.experiment_subject is not None:
            subject = dossier.experiment_subject
            selector = BookSelector(
                experiment_task_id=subject.experiment_task_id,
                experiment_receipt_hash=subject.experiment_receipt_hash,
                portfolio_session=subject.portfolio_session.isoformat(),
            )
        elif dossier.update_subject is not None:
            update = dossier.update_subject
            selector = BookSelector(
                update_task_id=update.update_task_id,
                update_publication_hash=update.update_publication_hash,
                position_basis=update.position_basis,
            )
        else:
            selector = BookSelector(
                handoff_hash=dossier.handoff_hash,
                result_hash=None if dossier.handoff_hash else dossier.result_hash,
            )
        return selector

    def _verify_external_review_context(
        self, dossier: PortfolioReviewDossier, book: SealedBook | None
    ) -> None:
        resolved = None
        if book is not None:
            projection, scope = compile_portfolio_scope(self.inputs(), book)
            resolved = ResolvedBookScope(book=book, projection=projection, scope=scope)
        current = self._resolve_review_dossier(
            self._selector_for_dossier(dossier),
            read_at=dossier.evidence_as_of,
            resolved=resolved,
        )
        if (
            not isinstance(current, PortfolioReviewDossier)
            or current.dossier_hash != dossier.dossier_hash
        ):
            raise PortfolioEvidenceReviewError("chief_risk_officer.external_review_context_changed")

    def _verify_update_subject(self, subject: PortfolioUpdateReviewSubject) -> SealedBook:
        book = open_sealed_book(
            self.inputs(),
            BookSelector(
                update_task_id=subject.update_task_id,
                update_publication_hash=subject.update_publication_hash,
                position_basis=subject.position_basis,
            ),
        )
        if book.update_subject != subject:
            raise PortfolioEvidenceReviewError(
                "product_host.evidence_review_update_subject_mismatch"
            )
        return book

    def _run(
        self,
        adapter: object,
        *,
        task_id: UUID | None = None,
        expected_task_hash: str | None = None,
    ) -> None:
        """Run the named Task; only legacy callers without an id ask for the queue."""

        runner = TaskControlRunner(
            registry=self.session.task_control_registry,
            adapters={adapter.task_kind: adapter},  # type: ignore[attr-defined]
            runtime_path=str(self.runner_runtime_path()),
            clock=self.clock,
            task_scope=lambda task: self.session.task_resources(task, self.clock),
            verified_run=self.session.verified_run,  # the session's Tasks share its proofs
            stage_scope=storage_capacity_scope,
        )
        try:
            if task_id is None:
                runner.run_next()
            else:
                task = self.session.task_control_registry.task(task_id)
                if task.lifecycle is TaskLifecycle.RECOVERY_REQUIRED:
                    runner.recover(task_id, expected_task_hash=expected_task_hash)
                elif task.lifecycle is TaskLifecycle.QUEUED:
                    runner.run_next(expected_task_id=task_id, expected_task_hash=expected_task_hash)
        finally:
            runner.close()

    def recovery_commands(self, *, owed_only: bool = True) -> dict[str, object]:
        """Build recorded recovery commands; admission needs complete Task authority.

        Read-only compatibility views inspect readable peers without admitting a command.
        Actual recovery keeps the default complete-or-refused scan.
        """
        commands: dict[str, object] = {}
        registry = self.session.task_control_registry
        tasks = registry.tasks() if owed_only else registry.record_collection().records
        for task in tasks:
            if task.lifecycle not in {TaskLifecycle.RECOVERY_REQUIRED, TaskLifecycle.QUEUED}:
                continue
            kind = task.task_kind
            if (
                kind == AlternativeEvidenceDocumentTaskAdapter.task_kind
                and self.evidence_task_adapter is not None
            ):
                commands[kind] = AlternativeEvidenceRefreshCommand.recover(
                    application=self, task=task
                )
            elif kind == PortfolioReviewTaskAdapter.task_kind and (
                self.review_actor is not None
                or {"prepared_answer", "prepared_submission"} & set(task.input.payload)
            ):
                commands[kind] = PortfolioReviewCommand(application=self)
        return commands

    def runner_runtime_path(self) -> Path:
        """Name this application's operational runner heartbeat sidecar.

        The runtime file whose name names this application's runners' operational
        heartbeat sidecar, for read-only liveness readers.
        """
        if self.runtime_path is not None:
            return self.runtime_path
        return self.workspace / "runtime" / EVIDENCE_REVIEW_RUNTIME_FILE


__all__ = [
    "CRO_REVIEW_COMMAND",
    "EVIDENCE_REFRESH_COMMAND",
    "AlternativeEvidenceRefreshCommand",
    "EvidenceReviewApplication",
    "EvidenceSelectionAmbiguous",
    "PortfolioReviewCommand",
    "ResolvedBookScope",
    "ResolvedCoverage",
    "ResolvedEvidenceQuestion",
    "ReviewOutcome",
]
