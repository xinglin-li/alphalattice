"""The agent bundles: each role's bundle, what it binds, and the refusals of a stale one.

The Analyst's bundle is one prepared packet's (its Task and unit), the CRO's the selected
book's current dossier; the Host keeps the directory beside the exact submission an
answer completes, so no file carries a hash. Split from the review application by
surface (card C, 2026-09-25): it reads the application; the application never reads it.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import fields, replace
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, cast, get_args
from uuid import UUID

from pydantic import ValidationError

from alphalattice.capabilities.domain_contracts.project_layout import (
    bundle_workspace_location,
    tool_command,
)
from alphalattice.control.workspace_runtime.content_store import replace_shared_file
from alphalattice.evidence.alternative_evidence.analysis.contracts import ANALYST_ANSWER_TEXT_FIELDS
from alphalattice.evidence.alternative_evidence.analysis.read_model import earlier_findings
from alphalattice.evidence.alternative_evidence.analysis.submissions import (
    MAXIMUM_ANSWER_FINDINGS,
    MAXIMUM_ISSUER_FINDINGS,
)
from alphalattice.evidence.alternative_evidence.analysis.views import render_analyst_bundle
from alphalattice.evidence.alternative_evidence.contracts import AlternativeEvidenceRequest
from alphalattice.evidence.alternative_evidence.publication.artifacts import (
    AlternativeEvidencePublicationError,
)
from alphalattice.evidence.alternative_evidence.publication.contracts import (
    AlternativeEvidenceAnalysisPublication,
)
from alphalattice.interface.local_application.cli_contract import (
    REQUEST_PROVENANCE,
    join,
    refusal_words,
    shell,
    worded,
)
from alphalattice.interface.local_application.dispatcher import LocalBackgroundDispatcher
from alphalattice.interface.local_application.goals import FIRST_USE_ANALYST_BUNDLES
from alphalattice.interface.local_application.questions import (
    ANALYST_READS_QUESTION,
    AnalystReadLimit,
    analyst_subagent_minutes,
    offered_question,
    person_question,
)
from alphalattice.interface.local_application.questions import (
    ANALYST_SESSION_BYTES as ANALYST_SESSION_BYTES,
)
from alphalattice.kernel.config import one_agent
from alphalattice.kernel.files import path_spelling, resolved_path
from alphalattice.kernel.identity import BLAKE3_TAG, is_blake3
from alphalattice.oversight.chief_risk_officer.decision.book_evidence import (
    BookSelector,
    PortfolioEvidenceReviewError,
    SealedBook,
)
from alphalattice.oversight.chief_risk_officer.decision.views import (
    EarlierReview,
    render_review_bundle,
)
from alphalattice.protocols.actor_execution.answers import (
    MAXIMUM_ANSWER_COUNT,
    SPECIALIST_REFERENCE_CHARACTERS,
    SPECIALIST_REFERENCE_COUNT,
    AgentAnswerRecord,
    AnswerVerdict,
    answer_slot,
)
from alphalattice.protocols.actor_execution.bundles import (
    ANALYST_NOTES_SEPARATOR,
    ANALYST_PROMPT_LIMIT,
    BUNDLE_INDEX,
    PACKING_RULE,
    AgentBundle,
    AgentBundleRecord,
    AgentRole,
    AnalystAnswerLimits,
    BundleBlock,
    BundleRoute,
    BundleSection,
    analyst_brief_tokens,
    analyst_prompt_estimate,
    bundle_directory_key,
    bundle_slot,
    compose_bundle,
    pack_sections,
    relocated_agent_bundle,
    reopened_bundle_places,
    split_analyst_bundle,
)

from .evidence_review_application import (
    ANSWER_CATEGORY,
    BUNDLE_CATEGORY,
    ReviewOutcome,
    agent_answer_result,
)
from .evidence_tryout import TryoutSelector, fit_tryout_bundle
from .plain_refusals import refused
from .roads import ROAD_STEP

if TYPE_CHECKING:
    from alphalattice.evidence.alternative_evidence.analysis.packet import AlternativeEvidencePacket

    from .evidence_review_application import EvidenceReviewApplication

TASK_PROCEDURES: dict[str, str] = {
    "ANALYST": "skills/alternative-evidence/governed-evidence-analysis/SKILL.md",
    "CRO": "skills/chief-risk-officer/review-portfolio-evidence/SKILL.md",
}
"""What each role's bundle opens with: the role's task procedure, the one text every
agent that answers the role reads."""


ANSWER_FIELDS: dict[str, str] = {"ANALYST": "analysis_answer", "CRO": "review_answer"}
"""Which submission field an answer to each role's bundle completes."""

STALE_BUNDLE_CODES = frozenset(
    {
        "alternative_evidence.external_analysis_binding_changed",
        "alternative_evidence.prepared_book_scope_mismatch",
        "chief_risk_officer.external_review_binding_changed",
    }
)
"""A bundle whose binding no longer holds: the evidence or the book moved on."""

_BUNDLE_REFUSALS = {
    "agent_bundle.not_prepared": (
        "This directory is not a bundle this workspace prepared. Nothing was submitted; "
        "tell your lead."
    ),
    "agent_bundle.preparation_stale": (
        "The evidence or the book changed after this bundle was prepared, so it no longer "
        "matches what the Host holds. Nothing was submitted; tell your lead, who prepares "
        "a new bundle."
    ),
    "agent_bundle.analyst_task_required": (
        "An Analyst's bundle is one prepared packet's, so it takes the preparation's `task_id` "
        "beside the book, and a coverage run's `evidence_unit_id`, as the preparation's "
        "`packet_<unit>` request writes them. Nothing was prepared."
    ),
    "agent_bundle.analyst_unit_required": (
        "This preparation is a coverage run, whose packets are one unit's each: give the "
        "`evidence_unit_id` of a unit named after the colon, as its `packet_<unit>` request "
        "writes it. Nothing was prepared."
    ),
    "agent_bundle.answer_settled": (
        "This bundle's corrections ran out: the Host kept the acceptable part of the last "
        "answer they allowed and reads no other. Nothing was submitted; return your receipt to "
        "your lead (the same answer sent again reads it)."
    ),
    "agent_bundle.seal_bound_exceeded": (
        "The answer is within its format, but the review it would seal exceeds a bound of the "
        "record at the places named under 'bounds', so nothing was submitted. This is the "
        "Host's limit, not the answer's: tell your lead, who reports it with these bounds."
    ),
    "agent_bundle.specialist_task_required": (
        "This specialist's bundle takes the exact assigned Task's `task_id`. Nothing was "
        "prepared; give that Task id to your lead."
    ),
    "agent_bundle.reference_bound_exceeded": (
        "This Task holds more references than one specialist bundle can carry. Nothing was "
        "prepared; tell your lead to select a smaller assigned Task."
    ),
    "agent_bundle.specialist_task_changed": (
        "The assigned Task changed after this bundle was prepared. Nothing was submitted; "
        "tell your lead to prepare a new bundle for the Task's current record."
    ),
}

_BOUND_ERRORS = frozenset({"too_long", "string_too_long"})


def bundle_book(submission: Mapping[str, Any]) -> dict[str, Any]:
    """The book a bundle's submission names, by its selector's fields."""
    names = {item.name for item in fields(BookSelector)}
    return {
        name: value for name, value in submission.items() if name in names and value is not None
    }


def bundle_refused(
    host: Any, error: Exception, bundle: Any, thread: Any, request: Any, caller: str
) -> dict[str, object]:
    """A bound answer its owner refused: settled, or stale with its way on.

    A stale bundle is refused in its member's words, or for the lead with the date's committee
    where its review stands published (`committee.lead_way`). Any other error is raised.
    """
    from alphalattice.control.product_host.composition.committee import lead_way

    code = str(error)
    if code == "agent_bundle.answer_settled":
        return agent_bundle_refusal(code, role=bundle.role)
    if code not in STALE_BUNDLE_CODES:
        raise error
    refused = agent_bundle_refusal("agent_bundle.preparation_stale")
    book = bundle_book(bundle.submission)
    return lead_way(host, book, _lead(thread, request), caller, refused)


def bundle_answered(
    host: Any, bundle: Any, body: Mapping[str, object], thread: Any, request: Any, caller: str
) -> dict[str, object]:
    """The Host's verdict on a bundle's answer, a refusal to the lead with its way on."""
    from alphalattice.control.product_host.composition.committee import lead_way

    book = bundle_book(bundle.submission)  # none for a stage role's bundle
    answered = agent_answer_result(bundle.role, body, book)
    return lead_way(host, book, _lead(thread, request), caller, answered)


def _lead(thread: Any, request: Any) -> bool:
    """Whether a request is the lead's: keyless on a member's thread, its receipt read."""
    return thread is not None and request.committee_key is None


def agent_bundle_refusal(
    code: str,
    *,
    role: AgentRole | None = None,
    bounds: Sequence[Mapping[str, object]] = (),
) -> dict[str, object]:
    """A submission to a bundle refused before any answer was read, its role when known."""
    way: dict[str, object]
    message = _BUNDLE_REFUSALS.get(code.partition(":")[0])
    if message is None:
        wording = refusal_words(code)
        message, way = wording["detail"], {"next_action": wording["next_action"]}
    elif code == "agent_bundle.seal_bound_exceeded":
        way = {"bounds": [dict(value) for value in bounds], "next_action": "TELL_YOUR_LEAD"}
    elif code == "agent_bundle.answer_settled":
        way = {
            "next_action": "RETURN_THE_RECEIPT_TO_YOUR_LEAD",
            "detail": worded("evidence_review.receipt.continue_review"),
        }
    elif code.partition(":")[0] in PACKET_SELECTOR_CODES:
        way = {"next_action": "GIVE_THE_PACKETS_TASK_AND_UNIT"}
    else:
        way = {"next_action": "TELL_YOUR_LEAD"}
    return {
        "status": "REFUSED",
        **({} if role is None else {"agent_role": role}),
        "failure_code": code,
        "message": message,
        **way,
    }


PACKET_SELECTOR_CODES = frozenset(
    {"agent_bundle.analyst_task_required", "agent_bundle.analyst_unit_required"}
)
"""An Analyst bundle's request that lacks its packet's Task or unit, answered with its words."""


def sealed_bounds_exceeded(error: ValidationError) -> tuple[dict[str, object], ...]:
    """Name each bound a record to be sealed exceeds.

    Each place gives its path, how many it holds and how many the record allows; an error
    of any other kind stays the owner's refusal.

    Args:
        error: The validation error raised while the record was sealed.

    Returns:
        One mapping per exceeded bound, or an empty tuple for any other error.
    """
    found: list[dict[str, object]] = []
    for item in error.errors():
        location = tuple(item.get("loc", ()))
        if not location or item.get("type") not in _BOUND_ERRORS:
            return ()
        context = item.get("ctx") or {}
        value = item.get("input")
        count = context.get("actual_length", len(value) if isinstance(value, str) else None)
        found.append(
            {
                "field": ".".join(str(part) for part in location),
                "count": count,
                "at_most": context.get("max_length"),
            }
        )
    return tuple(found)


ANSWER_FILE: Final = (
    'Write one JSON answer: {"text": "your interpretation", "references": []}.',
    "Text is nonempty and at most 4000 characters; references are at most 64 exact strings "
    "listed in the material. The product checks format, size and binding, never scientific "
    "quality. You may add `read` with the listed files read whole.",
    "Write the final structured answer only to the nominated answer file. Return `written` to "
    "your lead; the lead submits it. Never submit the answer yourself.",
)
"""A specialist bundle's final action, unless a committee floor gives its route instead."""


def data_issue_view(task_id: UUID, kind: str, failure: object, issues: Mapping[str, Any]) -> str:
    """One Task's bounded current data catalog, or its honest unavailable reason."""
    continuations = issues.get("continuations", [])
    own = [c for c in continuations if isinstance(c, dict) and c.get("task_id") == str(task_id)]
    current = kind == "workspace_preparation" and failure == "data.truth_review_required"
    if current and len(own) == len(continuations) == 1:
        grants = [
            d for d in issues.get("delegations", []) if d.get("preparation_task_id") == str(task_id)
        ]
        shown = {
            **{
                key: issues.get(key)
                for key in (
                    "status",
                    "issues",
                    "case_count",
                    "case_index",
                    "escalated_by_rule",
                    "delegated_by",
                    "next_cursor",
                    "claim_limit",
                )
            },
            "continuations": own,
            "delegations": grants,
            "next_requests": {
                key: request
                for key, request in issues.get("next_requests", {}).items()
                if request.get("task_id", str(task_id)) == str(task_id)
                and request.get("data_issue_grant_hash")
                in {None, *(d["grant_hash"] for d in grants)}
            },
        }
    else:
        shown = {
            "status": "UNAVAILABLE",
            "reason": "No current issue catalog belongs to this Task.",
        }
    return json.dumps({"task_id": str(task_id), **shown}, ensure_ascii=False, default=str, indent=2)


def _analyst_issuer_answer_limits(
    packet: AlternativeEvidencePacket,
) -> dict[str, AnalystAnswerLimits]:
    """Allocate the unit's capacity before splitting so every partition fits the unit."""
    issuers = packet.request.ordered_entity_ids
    counts = Counter(span.entity_id for span in packet.spans)
    weights = {issuer: max(1, counts[issuer]) for issuer in issuers}
    total_weight = sum(weights.values())
    minimum = min(MAXIMUM_ISSUER_FINDINGS, MAXIMUM_ANSWER_FINDINGS // len(issuers))
    findings = MAXIMUM_ANSWER_FINDINGS - minimum * len(issuers)
    # At most one nonempty note per issuer, with a separator between successive notes.
    notes = ANALYST_ANSWER_TEXT_FIELDS["notes"] - len(ANALYST_NOTES_SEPARATOR) * (len(issuers) - 1)

    def apportioned(capacity: int, start: int, stop: int) -> int:
        half = total_weight // 2
        return (capacity * stop + half) // total_weight - (capacity * start + half) // total_weight

    used = 0
    limits = {}
    for issuer, weight in weights.items():
        end = used + weight
        limits[issuer] = AnalystAnswerLimits(
            minimum + apportioned(findings, used, end), apportioned(notes, used, end)
        )
        used = end
    return limits


class EvidenceReviewBundles:
    """Every agent bundle the section hands out, over the application it serves."""

    def __init__(
        self,
        app: EvidenceReviewApplication,
        *,
        binding: tuple[str, AgentBundleRecord] | None = None,
    ) -> None:
        """Bind bounded evidence deliveries to the retained review application.

        Args:
            app: Deterministic evidence review application owner.
        """
        self.app = app
        self._binding = binding

    def settled_analyst_part(self, bundle: AgentBundleRecord) -> AgentAnswerRecord | None:
        """Read the settled answer for this part from the existing answer store."""
        for record in self.filed_answers(bundle):
            if record.verdict is not AnswerVerdict.CORRECT:
                return record
        return None

    def filed_answers(self, bundle: AgentBundleRecord) -> Iterator[AgentAnswerRecord]:
        """Each answer filed to a bundle, in its order."""
        key = self.app.review_answer_key(bundle)
        for number in range(1, MAXIMUM_ANSWER_COUNT + 1):
            reference = answer_slot(key, number)
            if not self.app.artifacts.exists(ANSWER_CATEGORY, reference):
                return
            yield self.app.artifacts.load(ANSWER_CATEGORY, reference, AgentAnswerRecord)

    def prepare_agent_bundle(
        self,
        *,
        role: AgentRole,
        selector: BookSelector | TryoutSelector | None,
        directory: str,
        task_id: UUID | None = None,
        unit_id: str | None = None,
        dispatcher: LocalBackgroundDispatcher | None = None,
        view: list[str] | None = None,
        route: tuple[str | BundleRoute, ...] | None = None,
        part_route: Callable[[str], tuple[str | BundleRoute, ...]] | None = None,
        issue_view: Callable[[], dict[str, object]] | None = None,
        trial_publication_hash: str | None = None,
    ) -> dict[str, object] | ReviewOutcome:
        """Prepare one exact role-specific agent bundle and retained submission association.

        One bundle for one agent role, rendered by the view the installed
        agent reads, and what it binds kept here.

        The Analyst's is one prepared packet's (its Task and unit); the CRO's
        the selected book's current dossier. The caller writes the files to
        `directory`; the Host keeps that directory beside the exact submission
        an answer completes, so no file carries a hash and the answer needs
        none. One directory holds one bundle. A role's view of a date's positions
        (`view`) makes its specialist bundle, the CRO's on the committee included.
        """
        if role not in get_args(AgentRole.__value__):
            raise PortfolioEvidenceReviewError("agent_bundle.role_unknown")
        if not Path(directory).is_absolute():
            raise PortfolioEvidenceReviewError("agent_bundle.directory_not_absolute")
        if isinstance(selector, TryoutSelector) and role == "ANALYST":
            if task_id is None:
                raise PortfolioEvidenceReviewError("agent_bundle.analyst_task_required")
            packet, context, scope = self.app.tryout_packet(
                selector, task_id=task_id, unit_id=unit_id
            )
            procedure = (self.app.playpen_root / TASK_PROCEDURES[role]).read_text(encoding="utf-8")
            bundle, documents, cap = fit_tryout_bundle(
                packet,
                scope,
                task_procedure=procedure,
                instructions=route or (),
            )
            submission = self.app._analysis_submission(
                selector,
                task_id=task_id,
                unit_id=unit_id,
                context_hash=str(context["analysis_context_hash"]),
            )
            return self.store_bundle(
                role=role,
                directory=directory,
                bundle=bundle,
                submission=submission,
                analyst_documents=tuple(sorted(documents)),
                analyst_document_limit=cap,
            ) | {"coverage": scope.coverage(cap)}
        if isinstance(selector, TryoutSelector):
            raise PortfolioEvidenceReviewError("tryout.no_book")
        if role not in TASK_PROCEDURES or view is not None:
            return self.prepare_specialist_bundle(
                role=role,
                directory=directory,
                task_id=task_id,
                view=view,
                route=route,
                issue_view=issue_view,
                trial_publication_hash=trial_publication_hash,
            )
        chosen = self.app._review_selector(selector)
        if isinstance(chosen, ReviewOutcome):
            return chosen
        procedure = (self.app.playpen_root / TASK_PROCEDURES[role]).read_text(encoding="utf-8")
        if role == "ANALYST":
            if task_id is None:
                raise PortfolioEvidenceReviewError("agent_bundle.analyst_task_required")
            adapter = self.app.evidence_task_adapter
            run = (
                None
                if adapter is None or unit_id is not None
                else adapter.run_of(self.app.session.task_control_registry.task(task_id))
            )
            if run is not None:
                # Every book is a run: its packet is one unit's, named by the
                # unit the preparation's own packet requests carry.
                raise PortfolioEvidenceReviewError(
                    "agent_bundle.analyst_unit_required:"
                    + ",".join(unit.unit_id for unit in run.units)
                )
            packet, context, *_ = self.app._book_packet(chosen, task_id=task_id, unit_id=unit_id)
            earlier = self._earlier_findings(packet.request)
            bundle = render_analyst_bundle(
                packet,
                task_procedure=procedure,
                earlier=earlier,
                instructions=route or (),
            )
            submission = self.app._analysis_submission(
                chosen,
                task_id=task_id,
                unit_id=unit_id,
                context_hash=str(context["analysis_context_hash"]),
            )
            held = self.agent_bundle(directory) if part_route is not None else None
            oversized = analyst_prompt_estimate(bundle) > ANALYST_PROMPT_LIMIT
            # A briefed preparation's packet is answered in parts too: a part's answer is held,
            # never admitted, and the road files it only once the carry it counted on holds.
            if part_route is not None and (
                (held is not None and held.analyst_parts)
                or (held is None and (oversized or self.app.briefed_preparation(task_id)))
            ):
                issuers = packet.request.ordered_entity_ids
                if {span.entity_id for span in packet.spans}.difference(issuers):
                    raise ValueError("agent_bundle.analyst_split_scope_changed")
                issuer_limits = _analyst_issuer_answer_limits(packet)

                def limits(scope: tuple[str, ...]) -> AnalystAnswerLimits:
                    return AnalystAnswerLimits(
                        findings=sum(issuer_limits[issuer].findings for issuer in scope),
                        notes=sum(issuer_limits[issuer].notes for issuer in scope),
                    )

                def folder(number: int) -> str:
                    return str(Path(directory) / f"part-{number:02}")

                def render(scope: tuple[str, ...], number: int) -> AgentBundle:
                    return render_analyst_bundle(
                        packet,
                        task_procedure=procedure,
                        earlier=earlier,
                        instructions=part_route(folder(number)),
                        issuers=scope,
                        limits=limits(scope),
                    )

                # A written split stands by its own parts, whatever the brief measures today.
                sealed = [
                    part.analyst_issuers
                    for number in range(1, len(() if held is None else held.analyst_parts) + 1)
                    if (part := self.agent_bundle(folder(number))) is not None
                ]
                if held is not None and len(sealed) == len(held.analyst_parts):
                    parts = tuple((own, render(own, n)) for n, own in enumerate(sealed, 1))
                elif oversized:
                    parts = split_analyst_bundle(issuers, render)
                else:
                    parts = ((issuers, render(issuers, 1)),)  # one part: held, as every part is
                directories = tuple(folder(i) for i in range(1, len(parts) + 1))
                self.store_bundle(
                    role=role,
                    directory=directory,
                    bundle=bundle,
                    submission=submission,
                    analyst_parts=tuple(map(bundle_directory_key, directories)),
                )
                briefs = [
                    self.store_bundle(
                        role=role,
                        directory=path,
                        bundle=brief,
                        submission=submission,
                        analyst_issuers=scope,
                        analyst_limits=limits(scope),
                    )
                    for path, (scope, brief) in zip(directories, parts, strict=True)
                ]
                return {
                    "status": "AGENT_BUNDLE_READY",
                    "parts": briefs,
                    "next_requests": {
                        f"submit_part_{number:02}": cast(
                            "dict[str, object]", brief["next_requests"]
                        )["submit"]
                        for number, brief in enumerate(briefs, 1)
                    },
                }
        else:
            # The dossier as read now, and that time sealed with the bundle: its answer
            # meets this dossier, never one read on a later clock.
            read_at = self._read_at(directory, chosen)
            resolved = self.app.resolve_book(chosen)
            dossier = self.app._resolve_review_dossier(chosen, read_at=read_at, resolved=resolved)
            if isinstance(dossier, ReviewOutcome):
                return dossier
            carried = (
                None
                if dispatcher is None
                else self.app._carry_forward(dossier, scope=resolved.scope, dispatcher=dispatcher)
            )
            if carried is not None:
                # Nothing the CRO read has changed: its review carries forward, and there is
                # nothing to answer; the book it read and its Task go with it, as a
                # submitted answer's do.
                return replace(
                    carried,
                    disposition="REVIEW_CARRIED_FORWARD",
                    review_selector=chosen.request_fields(),
                    next_requests={
                        **dict(carried.next_requests or {}),
                        **(
                            {"task": {"operation": "STATUS", "task_id": str(carried.task_id)}}
                            if carried.task_id is not None
                            else {}
                        ),
                        "book": {"operation": "EVIDENCE_CRO", **chosen.request_fields()},
                    },
                )
            if (outside := self.app.road_refusal(dossier)) is not None:
                return outside
            subject = dossier.update_subject
            installed = None
            if subject:
                from alphalattice.interface.local_application.labels import (  # lazy: title
                    label,
                )

                installed = label(subject.strategy_package_id)
            bundle = render_review_bundle(
                dossier,
                task_procedure=procedure,
                last_review=self._last_review(resolved.book),
                strategy_title=installed.title if installed else None,
                instructions=route or (),
                carried_issues=self.app.carried_issue_reads(
                    dossier, book=resolved.book, scope=resolved.scope
                ),
            )
            submission = self.app._review_submission(dossier, read_at=read_at)
        return self.store_bundle(
            role=role, directory=directory, bundle=bundle, submission=submission
        )

    def prepare_specialist_bundle(
        self,
        *,
        role: AgentRole,
        directory: str,
        task_id: UUID | None,
        view: list[str] | None = None,
        route: tuple[str | BundleRoute, ...] | None = None,
        issue_view: Callable[[], dict[str, object]] | None = None,
        trial_publication_hash: str | None = None,
    ) -> dict[str, object]:
        """Prepare one interpretation from exact retained Task metadata and references.

        When the Task published a date's positions, the role's view of them comes with it; on a
        committee floor its `route` is the one final action, in place of the answer file.
        """
        if task_id is None:
            raise PortfolioEvidenceReviewError("agent_bundle.specialist_task_required")
        registry = self.app.session.task_control_registry
        task = registry.task(task_id)
        if role == "DATA" and issue_view is not None:
            view = [
                *(view or []),
                "Current data issue readback for this Task",
                *data_issue_view(
                    task_id, task.task_kind, task.failure_code, issue_view()
                ).splitlines(),
            ]
        projection = registry.safe_projection(task_id)
        references = [str(task_id), task.record_hash, task.input.input_hash]
        artifacts = projection.artifact_refs
        if trial_publication_hash is not None:
            artifacts = (trial_publication_hash,)
        for reference in artifacts:
            references.append(reference)
            _, tag, payload = reference.rpartition(BLAKE3_TAG)
            digest = tag + payload
            if is_blake3(digest):
                references.append(digest)
        allowed = tuple(dict.fromkeys(references))
        if len(allowed) > SPECIALIST_REFERENCE_COUNT or any(
            len(reference) > SPECIALIST_REFERENCE_CHARACTERS for reference in allowed
        ):
            raise PortfolioEvidenceReviewError("agent_bundle.reference_bound_exceeded")
        materials = pack_sections(
            (
                BundleSection(
                    key=str(task_id),
                    heading="The exact assigned Task record",
                    blocks=(
                        BundleBlock(
                            lines=(
                                f"Task id: {task_id}",
                                f"Task kind: {task.task_kind}",
                                "Goal: Review the five-minute trial's ranked holdings."
                                if trial_publication_hash is not None
                                else f"Goal: {projection.goal_summary}",
                                f"Lifecycle: {projection.lifecycle}",
                                f"Verified stages: {projection.verified_stage_count}",
                                f"Total stages: {projection.total_stage_count}",
                                "Exact references allowed in the answer:",
                                *(f"- {reference}" for reference in allowed),
                            ),
                        ),
                    ),
                ),
                *(
                    ()
                    if view is None
                    else (
                        BundleSection(
                            key="data" if role == "DATA" else "positions",
                            heading="The Task's data and issues"
                            if role == "DATA"
                            else "The date's positions as this role reads them",
                            blocks=(BundleBlock(lines=tuple(view)),),
                        ),
                    )
                ),
            ),
            stem="task",
        )
        bundle = compose_bundle(
            (
                f"# {role} specialist interpretation",
                "",
                "Read the task metadata and exact references below. This bundle does "
                "not contain numerical diagnostics unless explicitly shown in its material; "
                "name absent evidence in your answer.",
                "",
                *(ANSWER_FILE if route is None else route),
                "Keep the loaded role card's stage and network permissions: product CLI reads "
                "in ANALYZE/REVIEW, and only authorized EXECUTE outputs in its assigned out "
                "directory. This final action does not authorize other writes.",
            ),
            materials,
        )
        return self.store_bundle(
            role=role,
            directory=directory,
            bundle=bundle,
            submission={
                "task_id": str(task_id),
                "task_record_hash": task.record_hash,
            },
            allowed_references=allowed,
        )

    def _read_at(self, directory: str, chosen: BookSelector) -> datetime:
        """Continue the held CRO reading only for its own role, operation and selected book."""
        held = self.agent_bundle(directory)
        if (
            held is not None
            and held.role == "CRO"
            and held.submission.get("operation") == "CRO_REVIEW_SUBMIT"
            and all(held.submission.get(k) == v for k, v in chosen.request_fields().items())
        ):
            return datetime.fromisoformat(held.submission["review_read_at"])
        return self.app.clock()

    def store_bundle(
        self,
        *,
        role: AgentRole,
        directory: str,
        bundle: AgentBundle,
        submission: dict[str, str],
        allowed_references: tuple[str, ...] = (),
        analyst_parts: tuple[str, ...] = (),
        analyst_issuers: tuple[str, ...] = (),
        analyst_limits: AnalystAnswerLimits | None = None,
        analyst_documents: tuple[str, ...] | None = None,
        analyst_document_limit: int | None = None,
    ) -> dict[str, object]:
        """Keep every role's existing write-once bundle association and public read contract."""
        held = self.agent_bundle(directory)
        origin = bundle_workspace_location(Path(directory))
        if (
            origin is not None
            and resolved_path(origin) != resolved_path(self.app.workspace)
            and held is None
        ) or (
            held is not None
            and held.bundle_directory != bundle_directory_key(directory)
            and self.app.artifacts.exists(BUNDLE_CATEGORY, bundle_slot(directory))
        ):
            raise PortfolioEvidenceReviewError("agent_bundle.directory_holds_another_bundle")
        key = bundle_directory_key(directory) if held is None else held.bundle_directory
        if held is not None and held.analyst_parts:
            analyst_parts = tuple(self.sealed_directory(part) for part in analyst_parts)
        record = AgentBundleRecord(
            role=role,
            bundle_directory=key,
            submission=submission,
            files=tuple(name for name, _text in bundle.files),
            allowed_references=allowed_references,
            analyst_parts=analyst_parts,
            analyst_issuers=analyst_issuers,
            analyst_limits=analyst_limits,
            analyst_documents=analyst_documents,
            analyst_document_limit=analyst_document_limit,
            record_hash=bundle_slot(key) if held is None else held.record_hash,
        )
        try:
            self.app.artifacts.publish(BUNDLE_CATEGORY, record.record_hash, record)
        except AlternativeEvidencePublicationError as error:
            if str(error) != "alternative_evidence.artifact_identity_reused":
                raise
            raise PortfolioEvidenceReviewError(
                "agent_bundle.directory_holds_another_bundle"
            ) from error
        return {
            "status": "AGENT_BUNDLE_READY",
            "agent_role": role,
            "bundle_directory": directory,
            # What a lead's assignment names, so the answer is credited to whom it assigned:
            # a key any message carries, where the directory may be too long for one.
            "bundle_reference": record.record_hash,
            **({"task_id": submission["task_id"]} if "task_id" in submission else {}),
            "index": BUNDLE_INDEX,
            **({} if bundle.read_through is None else {"read_through": bundle.read_through}),
            "files": [{"name": name, "text": text} for name, text in bundle.files],
            # An Analyst brief's size, so the road packs the briefs into the fewest Analysts.
            **({"analyst_tokens": analyst_brief_tokens(bundle)} if role == "ANALYST" else {}),
            **(
                {
                    "previous_indexes": [
                        {"digest": digest, "read_through": read_through}
                        for digest, read_through in bundle.previous_indexes
                    ]
                }
                if bundle.previous_indexes
                else {}
            ),
            "packing_rule": PACKING_RULE,
            # Its submit, the directory bound and the answer the one thing left.
            "next_requests": {
                "submit": {
                    "operation": "AGENT_ANSWER_SUBMIT",
                    "bundle_directory": directory,
                    "agent_answer": None,
                }
            },
        }

    def _last_review(self, book: SealedBook) -> EarlierReview | None:
        """The book's last review, as it reads back and under which CRO policy (OP10):
        the reviewer weighs an earlier policy's review as that policy's. Only the newest day
        holding a review of the book is read, so a day's reads do not grow with the days the
        workspace holds (Z2); older reviews stay readable by their exports."""

        view = self.app.published_review_for_book(book)
        if view is None:
            return None
        return EarlierReview(
            published_on=view.publication.published_at.date(),
            evidence_as_of=view.dossier.evidence_as_of.date(),
            under_installed_policy=view.under_installed_policy,
        )

    def _earlier_findings(self, request: AlternativeEvidenceRequest) -> tuple[tuple[str, str], ...]:
        """One line per finding an earlier reading made in a filing this request
        passes over, by issuer: what the Analyst is told was read before."""

        service = self.app.evidence_publications
        issues = self.app.review_publications.open_issues(
            frozenset(request.ordered_entity_ids), as_of=request.evidence_as_of
        )
        opened = tuple(
            (
                entity,
                f"{entity} (open issue from {state.raised_on.isoformat()}, last assessed "
                f"{state.assessed_on.isoformat()}): {state.issue.causal_channel} Say whether a "
                "new filing here changes or resolves it.",
            )
            for state in issues
            for entity in state.issue.affected_entities
            if entity in request.ordered_entity_ids
        )
        if service is None or not request.read_filings:
            return opened
        now = self.app.clock()
        grouped: dict[str, set[tuple[str, str]]] = {}
        for value in request.read_filings:
            grouped.setdefault(cast(str, value.publication_hash), set()).add(
                (value.entity_id, value.accession)
            )
        readings = []
        for publication_hash in sorted(grouped):
            record = self.app.artifacts.load(
                "analysis-publications", publication_hash, AlternativeEvidenceAnalysisPublication
            )
            if service.standing(record, now=now) is not None:
                view = service.replay(publication_hash, now=now)
                readings.append((view, frozenset(grouped[publication_hash])))
        return (*opened, *earlier_findings(tuple(readings)))

    def agent_bundle(self, directory: str) -> AgentBundleRecord | None:
        """Resolve the write-once binding for both preparing and answering one bundle."""
        if self._binding is not None and bundle_directory_key(directory) == self._binding[0]:
            return self._binding[1]
        path = Path(directory)
        origin = bundle_workspace_location(path)
        if origin is not None and resolved_path(origin) != resolved_path(self.app.workspace):
            return relocated_agent_bundle(path, self.app.workspace, self._slot, origin=origin)
        slot = bundle_slot(directory)
        if self.app.artifacts.exists(BUNDLE_CATEGORY, slot):
            return self._slot(slot)
        return None

    def _slot(self, slot: str) -> AgentBundleRecord:
        return self.app.artifacts.load(BUNDLE_CATEGORY, slot, AgentBundleRecord)

    def sealed_directory(self, directory: str) -> str:
        """The name the binding sealed, or the supplied name when there is no binding."""
        held = self.agent_bundle(directory)
        if held is None or held.bundle_directory == bundle_directory_key(directory):
            return directory
        return held.bundle_directory

    def binds_reopened(self, directory: Path, origin: Path) -> bool:
        """Prove a collection member against the same origin and an exact sealed binding."""
        return bundle_workspace_location(directory) == origin and (
            relocated_agent_bundle(directory, self.app.workspace, self._slot, origin=origin)
            is not None
        )

    def bundle_by_reference(self, reference: str) -> AgentBundleRecord | None:
        """Read the exact sealed record named by an owned checkpoint."""
        try:
            return self._slot(reference)
        except FileNotFoundError:
            return None

    def reopened_directory(
        self,
        directory: str,
        reference: str | None = None,
        *,
        origins: Callable[[], tuple[Path, ...]] | None = None,
    ) -> str:
        """Place a road's old bundle only where the new workspace holds its sealed record."""
        path, workspace = Path(directory), self.app.workspace.resolve()
        if not path.is_absolute() or resolved_path(path).is_relative_to(path_spelling(workspace)):
            return directory
        try:
            record = self._slot(bundle_slot(directory) if reference is None else reference)
        except FileNotFoundError:
            return directory
        if record.bundle_directory != bundle_directory_key(directory) or record.role not in {
            "ANALYST",
            "CRO",
        }:
            return directory
        places = []
        for candidate in reopened_bundle_places(workspace, record.bundle_directory):
            place = candidate.resolve()
            if workspace not in place.parents or not place.is_dir():
                continue
            origin = bundle_workspace_location(place)
            if (
                origin is not None
                and bundle_directory_key(str(origin / place.relative_to(workspace)))
                == record.bundle_directory
            ):
                places.append(place)
        if not places and origins is not None:
            for origin in origins():
                if path.is_relative_to(origin):
                    place = (workspace / path.relative_to(origin)).resolve()
                    if (
                        workspace in place.parents
                        and place.is_dir()
                        and bundle_workspace_location(place) is None
                    ):
                        places.append(place)
        return str(places[0]) if len(places) == 1 else directory


ANALYST_READS_PATH: Final = Path("runtime") / "review-analyst-reads.json"
"""The person's answer and the Analyst offer it covers."""
ANALYST_READS_MODES: Final = ("SUBAGENTS", "IN_SESSION")
ANALYST_READS_WORDS: Final = {
    "SUBAGENTS": "Each pack of whole bundles goes to a fresh Analyst in its shipped role, with "
    "at most three active at once.",
    "IN_SESSION": "The lead session reads each Analyst bundle itself, one after another.",
    "UNANSWERED": "Never answered: a review that hands out more than one bundle asks the person.",
}
ANALYST_READS_ASK_HOW: Final = (
    "If the person has yet to answer, ask them once in these words. Before starting Analysts, "
    "run the command after the question with their choice as `--mode` and their words verbatim "
    "in place of `<their words>`. Then read the bundles as they chose:"
)
"""How a review asks: its bundles wait for the person's answer."""
_COMMAND: Final = tool_command()  # as a member's allowlist names it


def analyst_reading_record(workspace: Path) -> dict[str, Any] | None:
    """Read the person's answer and the limits recorded when it was given."""
    try:
        record = json.loads((workspace / ANALYST_READS_PATH).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(record, dict) or (record.get("schema"), record.get("version")) != (
        "review-analyst-reads",
        1,
    ):
        return None
    mode, count = record.get("mode"), record.get("answered_for")
    if mode not in ANALYST_READS_MODES or type(count) is not int or count < 1:
        return None
    return record


def _analyst_question(
    bundles: int,
    bundle_bytes: int | None,
    modes: tuple[str, ...],
    *,
    review: str,
    changes: tuple[str, ...],
) -> dict[str, Any]:
    question = person_question(ANALYST_READS_QUESTION)
    choices = {mode: question["choices"][mode] for mode in modes}
    bound = f"{ANALYST_SESSION_BYTES:,}"
    parallel = None
    if bundle_bytes is None:
        size, size_zh = "size unmeasured", "大小未测量"
        estimates = ""
        estimates_zh = ""
    else:
        size, size_zh = f"{bundle_bytes:,} bytes", f"{bundle_bytes:,} 字节"
        parallel = analyst_subagent_minutes(bundle_bytes)
        serial = max(2, (bundle_bytes + 109_999) // 110_000)
        estimates = (
            f"Subagents take about {parallel} minutes. "
            f"In-session reads take about {serial} minutes."
        )
        estimates_zh = f"子代理约需 {parallel} 分钟。本会话逐份阅读约需 {serial} 分钟。"
        for mode, minutes in (("SUBAGENTS", parallel), ("IN_SESSION", serial)):
            if mode in choices:
                choices[mode]["en"] += f" About {minutes} minutes."
                choices[mode]["zh-CN"] += f" 约 {minutes} 分钟。"
    offer = (
        "Which offered reading method should I use?"
        if "IN_SESSION" in modes
        else "May I start the Analyst subagents?"
    )
    offer_zh = "你希望用哪种方式阅读?" if "IN_SESSION" in modes else "可以启动分析师子代理吗?"
    methods = f"In-session reading is offered when the total fits {bound} bytes. {estimates}"
    methods_zh = f"总大小在 {bound} 字节以内才提供本会话阅读。{estimates_zh}"
    if modes == ("IN_SESSION",):  # an app that starts no helpers
        about = "" if bundle_bytes is None else f", in about {serial} minutes"
        about_zh = "" if bundle_bytes is None else f", 约需 {serial} 分钟"
        methods = f"I read them myself, one after another{about}."
        methods_zh = f"我会自己逐份阅读{about_zh}。"
        offer, offer_zh = "May I start?", "可以开始吗?"
    reason = {
        "review": ("This is a different review. ", "这是另一项审核。"),
        "reading method": (
            "You approved reading by helpers, which this app does not start. ",
            "你先前同意由助手阅读, 而此应用无法启动助手。",
        ),
        "bundle count": ("The bundle count exceeds the prior limit. ", "材料数量超出先前上限。"),
        "estimated reading time": (
            "The estimated reading time is outside the prior limit. ",
            "估算阅读时间超出先前的同意范围。",
        ),
    }
    return (
        question
        | {
            "analyst_review": review,
            "analyst_reads_bundles": bundles,
            "analyst_reads_estimated_minutes": parallel,
            "analyst_reads_standing": True,  # its words say the answer stands within its limits
            **({"analyst_reads_changes": list(changes)} if changes else {}),
            "words": (
                "".join(reason[change][0] for change in changes)
                + f"This review has {bundles} Analyst bundles ({size}). "
                f"{methods} Your answer also stands for later reviews in this workspace within "
                f"these limits. {offer}"
            ),
            "words_zh": "".join(reason[change][1] for change in changes)
            + f"本次审核有 {bundles} 份分析师材料。{size_zh}。"
            f"{methods_zh}你的答复也适用于此工作区之后在这些上限内的审核。{offer_zh}",
            "choices": choices,
        }
    )


def analyst_reads_offer(
    question: dict[str, Any], *, on_the_page: bool = False
) -> dict[str, object]:
    """Present the exact queued question and its one existing route for the person's answer.
    With `on_the_page` the open Workbench shows it, and the answer sends the person there."""
    how = ANALYST_READS_ASK_HOW
    choices = list(question["choices"])
    offered = f"<{' or '.join(choices)}>" if choices[1:] else choices[0]
    bundles = question["analyst_reads_bundles"]
    relay = [
        *_COMMAND,
        "analyst-reads",
        "set",
        "--mode",
        offered,
        "--bundles",
        str(bundles),
        "--person-said",
        "<their words>",
        "--asked",
        question["words"],
        "--question-code",
        ANALYST_READS_QUESTION,
    ]
    if question_id := question.get("question_id"):
        relay.extend(("--question-id", question_id))
        question = offered_question(question, question_id, on_the_page=on_the_page)
        if on_the_page:
            how = str(worded("person_question.on_the_page")).format(question_id=question_id)
    return {
        "ask_now": [how, question["words"], join(relay, shell())],
        "person_questions": [question],
    }


def analyst_reads_answer(
    workspace: Path,
    bundles: int | None = None,
    *,
    bundle_bytes: int | None = None,
    bundle_directory: str | None = None,
    first_use: str | None = None,
    require_choice: bool = False,
) -> dict[str, object]:
    """The setting as `analyst-reads show` and its set read it, asking when a review needs it.

    Args:
        workspace: The workspace root.
        bundles: The Analyst bundles a review hands out now, when a review reads it.
        bundle_directory: The prepared collection the question is offered for.
        first_use: The first-use goal whose activation recorded this review road.
        require_choice: Ask even for a single small bundle.

    Returns:
        Its standing, the count it covers and the request that turns it; with more than one
        bundle and no answer covering them, `ask_now` and the coded question.
    """
    step = ROAD_STEP.get()
    latest = analyst_reading_record(workspace)
    provenance = REQUEST_PROVENANCE.get()
    review = (
        f"road:{step.road_id}"
        if step
        else f"bundles:{bundle_slot(bundle_directory)}"
        if bundle_directory
        else ""
    )
    record = (
        analyst_consent_for(latest, review, f"first-use:{first_use}" if first_use else "")
        if bundles is not None
        else latest
    )
    kept = (record["mode"], record["answered_for"]) if record else None
    road_choice = step.analyst_reads if bundles is not None and step else None
    if road_choice and road_choice[0] == "IN_SESSION":
        kept = road_choice
    mode, count = kept or ("UNANSWERED", None)
    answer: dict[str, object] = {
        "status": "ANALYST_READS",
        "analyst_reads": mode,
        "answered_for": count,
        "detail": ANALYST_READS_WORDS[mode],
        "next_requests": {
            "set": {
                "operation": "ANALYST_READS_SET",
                "analyst_reads_mode": ANALYST_READS_MODES[mode == "SUBAGENTS"],
                "analyst_reads_bundles": count,
            }
        }
        if kept
        else {},
    }
    if bundles is None:
        return answer
    if record and analyst_answer_stands(record):
        answer["standing_choice"] = analyst_standing_words(record)
    alone = provenance is not None and one_agent(provenance.vendor)  # it has nobody else to ask
    fits = alone or (bundle_bytes is not None and bundle_bytes <= ANALYST_SESSION_BYTES)
    modes = ("IN_SESSION",) if alone else ANALYST_READS_MODES if fits else ("SUBAGENTS",)
    scoped = (road_choice is not None and kept == road_choice) or (
        record is not None
        and analyst_answer_scoped(record, review, f"first-use:{first_use}" if first_use else "")
    )  # the road's own choice, a standing answer, or one issued for this review
    if mode == "IN_SESSION" and scoped and fits and (count or 0) >= bundles:
        return answer
    changes: tuple[str, ...] = ()
    if record and mode == "IN_SESSION" and not scoped:
        changes = ("review",)  # an in-session answer for another review covers none here
    elif record and record["mode"] == "SUBAGENTS":
        offered = AnalystReadLimit(
            review,
            bundles,
            None if bundle_bytes is None else analyst_subagent_minutes(bundle_bytes),
        )
        # an app that starts no helpers cannot read as the person approved, so it asks for its way
        changes = ("reading method",) if alone else analyst_consent_changes(record, offered)
        if not changes:
            return answer
    if (
        not changes
        and not (require_choice or first_use)
        and bundles == 1
        and (fits or bundle_bytes is None)
    ):
        return answer
    if (
        scoped
        and kept == ("IN_SESSION", FIRST_USE_ANALYST_BUNDLES)
        and bundles <= FIRST_USE_ANALYST_BUNDLES
    ):
        # The opening offers a standing choice for the whole review, with this size limit.
        # A sized offer for fewer bundles only stands while its method remains available.
        return {
            "status": "REFUSED",
            "failure_code": "agent_bundle.analyst_prompt_too_large",
            "next_action": "REPORT_ANALYST_READING_LIMIT",
            "next_requests": {"reading": {"operation": "ANALYST_READS"}},
            "detail": (
                "These Analyst bundles exceed the "
                f"{ANALYST_SESSION_BYTES:,}-byte in-session limit. "
                "Read the saved choice and tell the person why the review stopped. "
                "Leave the prepared bundles for them. If they request a smaller review, "
                "start that review with the same reading choice."
            ),
        }
    if step and not (provenance and provenance.goal_id and provenance.session):
        return refused("person_confirmation.session_required")
    question = _analyst_question(bundles, bundle_bytes, modes, review=review, changes=changes)
    if bundle_directory is not None:
        question["bundle_directory"] = bundle_directory
    return answer | ({"person_questions": [question]} if step else analyst_reads_offer(question))


def standing_reads(
    workspace: Path, mode: str | None, bundles: int | None
) -> dict[str, object] | None:
    """The setting's answer where the person's latest choice is already ``mode`` for this many
    bundles; None where it differs."""
    record = analyst_reading_record(workspace)
    if record is None or record["mode"] != mode or record["answered_for"] < (bundles or 1):
        return None
    return {**analyst_reads_answer(workspace), "next_requests": {}}


def analyst_answer_stands(record: dict[str, Any]) -> bool:
    """An answer that stands for the workspace: one given to a question that said so, or the
    person's own setting, which names no review."""
    return record.get("standing") is True or not record.get("review")


def analyst_answer_scoped(record: dict[str, Any], *reviews: str) -> bool:
    """Whether an answer applies to one of these reviews: it stands for the workspace, or the
    question it answered was issued for one of them."""
    return analyst_answer_stands(record) or record.get("review") in {r for r in reviews if r}


def analyst_answer_for(record: dict[str, Any], review: str) -> dict[str, Any] | None:
    """Find the person's answer for one review in the existing answer file."""
    answers = record.get("review_answers", {})
    return answers.get(review) or (record if record.get("review") == review else None)


def analyst_consent_for(latest: dict[str, Any] | None, *reviews: str) -> dict[str, Any] | None:
    """The answer a review reads: the workspace's latest when it stands for the workspace, else
    one of these reviews' own answers, else the latest, read in its own review."""
    if latest is None or analyst_answer_stands(latest):
        return latest
    own = (analyst_answer_for(latest, review) for review in reviews if review)
    return next((answer for answer in own if answer), latest)


def analyst_consent_changes(record: dict[str, Any], offered: AnalystReadLimit) -> tuple[str, ...]:
    """Compare a prepared offer to the limits in the person's answer.

    An answer given to a question that said it stands for the workspace covers any review within
    its bundle count and measured reading time; any other answer covers only its own review.
    """
    scope = str(record.get("review") or "")
    if not scope:
        return ("estimated reading time",) if offered.minutes is not None else ("review",)
    if record.get("standing") is not True and scope != offered.review:
        return ("review",)
    minutes = record.get("estimated_minutes")
    bound = AnalystReadLimit(
        scope, record["answered_for"], minutes if type(minutes) is int else None
    )
    return bound.exceeded_by(offered)


def analyst_question_covered(workspace: Path, question: dict[str, Any], goal: str = "") -> bool:
    """Whether the person's answer already covers a queued Analyst question's offer; an answer
    to the first use of its `goal` covers that goal's reviews."""
    review = str(question.get("analyst_review") or "")
    scopes = (review, f"first-use:{goal}" if goal else "")
    record = analyst_consent_for(analyst_reading_record(workspace), *scopes)
    if not record or not review:
        return False
    if record["mode"] == "IN_SESSION":
        fits = "IN_SESSION" in question.get("choices", {})
        enough = record["answered_for"] >= question["analyst_reads_bundles"]
        return fits and enough and analyst_answer_scoped(record, *scopes)
    helpers = "SUBAGENTS" in question.get("choices", ANALYST_READS_MODES)
    return helpers and not analyst_consent_changes(record, AnalystReadLimit.from_question(question))


def analyst_standing_words(record: dict[str, Any]) -> str:
    """The person's standing Analyst-read choice as a review reads it back. The opening's answer
    names no ceiling, as its question named none; the record keeps both limits."""
    scope = str(record.get("review") or "")
    given = (
        "in first use"
        if scope.startswith("first-use:")
        else "for an earlier review"
        if scope
        else "as the workspace setting"
    )
    minutes = record.get("estimated_minutes")
    limit = f"up to {record['answered_for']} bundles" + (
        f" and {minutes} estimated minutes" if type(minutes) is int else ""
    )
    if scope.startswith("first-use:"):
        limit = "this workspace's reviews, and a far larger one asks again"
    reader = {"SUBAGENTS": "fresh Analyst subagents", "IN_SESSION": "the lead session"}
    return f"The person's standing choice, given {given}: {reader[record['mode']]} read {limit}."


def _remember_analyst_answer(
    workspace: Path, latest: dict[str, Any], answer: dict[str, Any]
) -> None:
    scope = answer.get("review")
    if scope:
        saved = {key: value for key, value in answer.items() if key != "review_answers"}
        answers = {**latest.get("review_answers", {}), scope: saved}
        latest = latest | {"review_answers": answers}
    _write_analyst_reading(workspace, latest)


def _write_analyst_reading(workspace: Path, record: dict[str, Any]) -> None:
    path = workspace / ANALYST_READS_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    staged = path.with_suffix(".json.tmp")
    staged.write_text(json.dumps(record), encoding="utf-8")
    replace_shared_file(staged, path)


def set_analyst_reads(
    workspace: Path,
    *,
    mode: str,
    bundles: int,
    relayed_by: str | None,
    issued: AnalystReadLimit | None = None,
) -> dict[str, object]:
    """Atomically write the person's answer for this many bundles, then read it back.

    Args:
        workspace: The workspace root.
        mode: `SUBAGENTS` or `IN_SESSION`.
        bundles: The bundle count the person answered for; a review with more asks again.
        relayed_by: The agent session that relayed the person's words, if one did.
        issued: The limits in the question that the Host matched to those words. A grant that
            `yields` leaves a choice kept for the workspace or for its own first use.

    Returns:
        The setting's answer.
    """
    latest = analyst_reading_record(workspace)
    if issued and issued.yields and mode == "SUBAGENTS":
        kept = analyst_consent_for(latest, issued.review)
        if kept and analyst_answer_scoped(kept, issued.review):
            return {**analyst_reads_answer(workspace), "next_requests": {}}
    record = {
        "schema": "review-analyst-reads",
        "version": 1,
        "mode": mode,
        "answered_for": issued.bundles if issued else bundles,
        "relayed_by": relayed_by,
    }
    if issued:
        record |= {"review": issued.review, "estimated_minutes": issued.minutes}
        if issued.standing:
            record["standing"] = True
    history = (latest or {}).get("review_answers", {})
    _remember_analyst_answer(workspace, {**record, "review_answers": history}, record)
    # The person's answer, set: its reading back offers no switch back as a next step.
    return {**analyst_reads_answer(workspace), "next_requests": {}}
