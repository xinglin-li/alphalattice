"""One keyed agent answer and its bounded Analyst admission."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from contextlib import contextmanager, nullcontext
from functools import partial
from pathlib import Path
from time import monotonic
from typing import Any, Final, cast

from pydantic import ValidationError

from alphalattice.capabilities.domain_contracts.project_layout import bundle_workspace_location
from alphalattice.control.product_host.composition import committee
from alphalattice.control.product_host.composition.answer_turns import (
    ANALYST_PART_ANSWERS,
    ANSWER_FILING,
    ANSWER_PLACING,
    CURRENT_OPERATION,
    SUBMISSION_DEADLINE,
    SUBMISSION_WAIT_SECONDS,
    AnswerFileUnsent,
    AnswerTurnBusy,
    bundle_turn,
    name_gate_holder,
)
from alphalattice.control.product_host.composition.committee_answer import (
    answer_replay,
    legacy_acceptance,
    unfinished_answer,
)
from alphalattice.control.product_host.composition.evidence_review_application import (
    ANSWER_CATEGORY,
    ReviewOutcome,
    _answer_correction,
    agent_answer_result,
)
from alphalattice.control.product_host.composition.evidence_review_bundles import (
    ANSWER_FIELDS,
    EvidenceReviewBundles,
    agent_bundle_refusal,
    bundle_answered,
    bundle_book,
    bundle_refused,
    sealed_bounds_exceeded,
)
from alphalattice.control.product_host.composition.plain_refusals import (
    STALE_PACKET,
    stale_packet_refusal,
)
from alphalattice.control.product_host.composition.roads import (
    FILING,
    declared_sender,
    folder_answer,
)
from alphalattice.control.workspace_runtime.mutation_gate import GateBusy, current_deadline
from alphalattice.control.workspace_runtime.verified_facts import write_sealed_file
from alphalattice.evidence.alternative_evidence.analysis.packet import span_aliases
from alphalattice.evidence.alternative_evidence.analysis.submissions import screen_analyst_answer
from alphalattice.interface.local_application.cli_contract import worded
from alphalattice.interface.local_application.failure_codes import bind_request_failure
from alphalattice.interface.local_application.message_catalog import filled
from alphalattice.interface.local_application.portfolio_research import (
    PortfolioResearchOperationRequest,
    validate_request_document,
)
from alphalattice.kernel.files import resolved_path
from alphalattice.oversight.chief_risk_officer.decision.book_evidence import (
    BookSelector,
    PortfolioEvidenceReviewError,
)
from alphalattice.protocols.actor_execution.answers import (
    AgentAnswerRecord,
    AnswerVerdict,
    answer_digest,
    answer_view,
)
from alphalattice.protocols.actor_execution.bundles import answer_read

ANSWER_FILE_UNSENT: Final = "agent_bundle.answer_file_unsent"
"""The folder of an answer handed to the server's tool holds another nobody has sent."""


def answer_deadline() -> float:
    """Bound every gate wait of a keyed answer, including its first bind."""
    return monotonic() + float(SUBMISSION_WAIT_SECONDS)


def submit_agent_answer(
    self: Any,
    request: Any,
    caller: Any,
    selector_of: Callable[[PortfolioResearchOperationRequest], BookSelector | None],
) -> dict[str, object]:
    """Authenticate a bundle, serialize its retry and return its first filed result."""
    # The request's own deadline, set where it entered the Host, bounds this answer too.
    started = current_deadline() or monotonic() + SUBMISSION_WAIT_SECONDS
    deadline = started if request.committee_key is not None else None
    scope = SUBMISSION_DEADLINE.set(deadline)
    bundle = None
    try:
        # The bundle's own submission and answer.
        assert request.bundle_directory is not None
        directory = Path(request.bundle_directory)
        origin = bundle_workspace_location(directory)
        if origin is not None and resolved_path(origin) != resolved_path(self.review.workspace):
            bundle = self.roads.prepared_bundle(request.bundle_directory)
        if bundle is None:
            bundle = EvidenceReviewBundles(self.review).agent_bundle(request.bundle_directory)
        if bundle is None:
            missing: dict[str, object] = agent_bundle_refusal("agent_bundle.not_prepared")
            return missing
        if (
            not FILING.get()
            and bundle.role in {"ANALYST", "CRO"}
            and self.roads.answer_received_elsewhere(bundle)
        ):
            return agent_bundle_refusal("agent_bundle.answer_settled", role=bundle.role)
        if bundle.analyst_parts:
            if not FILING.get() or len(ANALYST_PART_ANSWERS.get()) != len(bundle.analyst_parts):
                return agent_bundle_refusal("agent_bundle.analyst_parts_invalid", role=bundle.role)
        elif (
            not bundle.analyst_issuers
            and (received := _road_received(self, request, bundle)) is not None
        ):
            return received
        with bundle_turn(self.review, bundle.record_hash, deadline):
            # Files it names as read whole are its word, kept as provenance (OP11).
            answer, read = answer_read(request.agent_answer or {})
            agent_run = self._agent_run()
            store, who = self.goals.store, (bundle.role, bundle.record_hash, answer)
            if isinstance(thread := committee.admit(store, who, request.committee_key), dict):
                return thread
            # Its own member, admitted on its thread, in a bundle whose route is the server's
            # tool: the one answer the Host writes. An answer file nobody sent is settled first.
            folder, digest = Path(request.bundle_directory), answer_digest(answer)
            handed = (
                request.committee_key is not None
                and isinstance(thread, committee.Floor)
                and thread.route == committee.BY_TOOL
            )
            if handed and not _folder_takes(thread, folder, digest):
                return agent_bundle_refusal(ANSWER_FILE_UNSENT, role=bundle.role)
            taken = partial(_road_takes_accepted, self, request, bundle, thread, digest, handed)
            if request.committee_key is not None and isinstance(thread, committee.Floor):
                replay = answer_replay(thread, who)
                if replay is not None:
                    reference, response = replay
                    record = self.review.artifacts.load(
                        ANSWER_CATEGORY, reference, AgentAnswerRecord
                    )
                    if (
                        record.answer_digest != answer_digest(answer)
                        or response.get("status") != record.verdict.value
                    ):
                        raise ValueError("agent_bundle.answer_replay_inconsistent")
                    retained: dict[str, object] = response
                    return taken(retained)
                legacy = legacy_acceptance(thread, who)
                if legacy is not None:
                    reference, task_id = legacy
                    record = self.review.artifacts.load(
                        ANSWER_CATEGORY, reference, AgentAnswerRecord
                    )
                    if record.answer_digest != answer_digest(
                        answer
                    ) or record.verdict.value not in {
                        "ACCEPTED",
                        "DONE",
                    }:
                        raise ValueError("agent_bundle.answer_replay_inconsistent")
                    # Old ACCEPTANCE rows never stored the admission-time state.
                    # Keep their receipt and ask the Task owner for its state now.
                    replayed = agent_answer_result(
                        bundle.role,
                        {
                            "disposition": "ADMITTED",
                            "task_id": task_id,
                            "answer": answer_view(record),
                        },
                        bundle_book(bundle.submission),
                    )
                    replayed["bundle_reference"] = bundle.record_hash
                    replayed["task_lifecycle"] = "UNKNOWN"
                    replayed["message"] = str(replayed["message"]) + (
                        " The original Task state was not recorded; "
                        "read the Task for its current state."
                    )
                    committee.answered(
                        store,
                        thread,
                        who,
                        replayed,
                        self.dispatcher.clock(),
                        self._file_floor,
                    )
                    retained = replayed
                    return taken(retained)
            placed = _placed_first(self, request, who, thread) if handed else nullcontext()
            if bundle.analyst_issuers:
                with placed:
                    return _submit_analyst_part(
                        *(self, request, bundle, answer, read, agent_run, store, who, thread),
                        selector_of,
                        handed,
                    )
            if request.committee_key is not None and isinstance(thread, committee.Floor):
                recovered = _cut_short(self, request, caller, bundle, answer, store, who, thread)
                if recovered is not None:
                    return taken(recovered)
            with placed, _named_first(self, request, store, who, thread):
                performed = _perform_answer(
                    self, request, caller, bundle, answer, read, agent_run, store, who, thread
                )
                return taken(cast(dict[str, object], performed))
    except AnswerFileUnsent:
        assert bundle is not None  # raised only for a bundle's own answer
        return agent_bundle_refusal(ANSWER_FILE_UNSENT, role=bundle.role)
    except (AnswerTurnBusy, GateBusy) as busy:
        if isinstance(busy, GateBusy):
            name_gate_holder(busy.holder)
        return {
            "status": "REFUSED",
            "answer_status": "REFUSED",
            **({} if bundle is None else {"agent_role": bundle.role}),
            "failure_code": "agent_bundle.admission_busy",
            "message": filled("agent_bundle.admission_busy_message", {}, locale="en"),
            "next_action": "RETRY_THE_SAME_ANSWER",
        }
    finally:
        SUBMISSION_DEADLINE.reset(scope)


def _submit_analyst_part(
    self: Any,
    request: Any,
    bundle: Any,
    answer: Any,
    read: Any,
    agent_run: Any,
    store: Any,
    who: Any,
    thread: Any,
    selector_of: Callable[[PortfolioResearchOperationRequest], BookSelector | None],
    handed: bool,
) -> dict[str, object]:
    """Check a member's scoped answer and receive it without publishing unit analysis."""
    folder = str(request.bundle_directory)
    digest = answer_digest(answer)
    held = self.roads.holding(folder)
    unavailable = "agent_bundle.analyst_part_not_held"
    record = EvidenceReviewBundles(self.review).settled_analyst_part(bundle)
    if record is not None and record.answer_digest != digest:
        return agent_bundle_refusal(unavailable, role=bundle.role)

    member = request.committee_key is not None and isinstance(thread, committee.Floor)
    if record is None:
        holds = member or ((now := folder_answer(folder)) is not None and now[1] == digest)
        if held is None or not holds:
            return agent_bundle_refusal(unavailable, role=bundle.role)
        bound = validate_request_document(
            {**bundle.submission, ANSWER_FIELDS[bundle.role]: answer}
        ).to_operation_request()
        selector = selector_of(bound)
        assert selector is not None and bound.task_id is not None
        packet, context, *_ = self.review._book_packet(
            selector, task_id=bound.task_id, unit_id=bound.evidence_unit_id
        )
        if context["analysis_context_hash"] != bound.analysis_context_hash:
            return agent_bundle_refusal("agent_bundle.preparation_stale", role=bundle.role)
        limits = bundle.analyst_limits
        assert limits is not None
        screened = screen_analyst_answer(
            answer,
            entity_ids=bundle.analyst_issuers,
            aliases=span_aliases(packet.spans, packet.request.ordered_entity_ids),
            limits=limits,
        )
        record = self.review._next_answer(
            bundle.record_hash, answer, screened, read_files=read, agent_run=agent_run
        )
        self.review._file_answer(record)
    if record.verdict is AnswerVerdict.CORRECT:
        corrected = agent_answer_result(
            bundle.role, _answer_correction("alternative_evidence.answer_problems", record)
        )
        committee.answered(
            store,
            thread,
            who,
            corrected,
            self.dispatcher.clock(),
            self._file_floor,
            correction_reference=record.record_hash,
        )
        return corrected

    if handed:
        _keep_answer(thread, request, digest)
    if held is not None:
        if member:
            _place_accepted(request, digest)
        sender = declared_sender()
        if record.agent_run is not None:
            sender.update(
                agent_vendor=record.agent_run.host, agent_session=record.agent_run.session_id
            )
        if not self.roads.receive(*held, folder, digest, sender, accepted=True):
            return agent_bundle_refusal(unavailable, role=bundle.role)
    if record.verdict is AnswerVerdict.DONE:
        return {
            **agent_bundle_refusal("agent_bundle.analyst_part_corrections_spent", role=bundle.role),
            "bundle_reference": bundle.record_hash,
        }
    result = agent_answer_result(
        bundle.role, {"disposition": "ADMITTED", "answer": answer_view(record)}
    )
    result["bundle_reference"] = bundle.record_hash
    result["message"] = (
        "The review received this part. It will file the analysis after every part is checked. "
        "Return your receipt to your lead."
    )
    committee.answered(store, thread, who, result, self.dispatcher.clock(), self._file_floor)
    return result


def _road_takes_accepted(
    self: Any,
    request: Any,
    bundle: Any,
    thread: Any,
    digest: str,
    handed: bool,
    result: dict[str, object],
) -> dict[str, object]:
    """A keyed answer its thread accepted, kept in the inbox of the road holding its folder as
    it is accepted: the road files it with the others, moving on at the last one with no step
    of its lead's, and that keyless filing of an accepted answer reads its receipt. One `handed`
    to the server's tool is written to its folder first. A member that keeps its own file and sent
    other words with its key has the accepted ones there while the road awaits them: the road files
    what the folder holds, and with the key ended nobody could send them again."""
    folder, accepted = str(request.bundle_directory), result.get("status") in {"ACCEPTED", "DONE"}
    if handed and accepted:
        _keep_answer(thread, request, digest)
    if (
        request.committee_key is not None
        and accepted
        and (held := self.roads.holding(folder)) is not None
    ):
        if isinstance(thread, committee.Floor):
            _place_accepted(request, digest)
        self.roads.receive(*held, folder, digest, declared_sender(), accepted=True)
    return result


def _folder_takes(thread: Any, folder: Path, digest: str) -> bool:
    """Whether a member's folder holds this answer or has room for it: it holds none, or one the
    member's thread already has. An answer file nobody has sent is never written over."""
    now = folder_answer(str(folder))
    if now is None:
        return not (folder / "answer.json").exists()
    return now[1] == digest or any(m.get("answer_digest") == now[1] for m in thread.messages)


def _keep_answer(thread: Any, request: Any, digest: str) -> bool:
    """Write a member's answer to its bundle's folder, where the road reads every answer; whether
    this call wrote it. A file put there meanwhile is kept, and the answer refused for it."""
    folder = Path(request.bundle_directory)
    if not _folder_takes(thread, folder, digest):
        raise AnswerFileUnsent
    if (now := folder_answer(str(folder))) is not None and now[1] == digest:
        return False
    _write_answer(request)
    return True


def _place_accepted(request: Any, digest: str) -> None:
    """An admitted member's accepted answer, put where its road reads it unless it stands there."""
    if (now := folder_answer(str(request.bundle_directory))) is None or now[1] != digest:
        _write_answer(request)


def _write_answer(request: Any) -> None:
    """The request's answer as its bundle's answer file."""
    body = json.dumps(request.agent_answer, ensure_ascii=False, indent=2) + "\n"
    write_sealed_file(Path(request.bundle_directory) / "answer.json", body.encode("utf-8"))


@contextmanager
def _placed_first(self: Any, request: Any, who: Any, thread: Any) -> Iterator[None]:
    """While an answer handed to the Host is judged, its file takes its place before the answer is
    filed, counted or admitted: one refused for its file settles nothing. Where the answer is then
    not filed, the folder is as it was: the member's earlier answer, or none."""
    path, digest = Path(request.bundle_directory) / "answer.json", answer_digest(who[2])
    wrote: list[tuple[bool, bytes | None]] = []

    def place() -> None:
        if not wrote:  # its own judgment, never one the road makes next
            before = path.read_bytes() if path.is_file() else None
            wrote.append((_keep_answer(thread, request, digest), before))

    placing = ANSWER_PLACING.set(place)
    try:
        yield
    finally:
        ANSWER_PLACING.reset(placing)
        # A correction is named on its thread before its record is filed.
        named = any(m.get("answer_digest") == digest for m in thread.messages)
        pending = unfinished_answer(thread, who)
        filed = named and (
            pending is None or self.review.artifacts.exists(ANSWER_CATEGORY, pending[1])
        )
        if wrote and wrote[0][0] and not filed:
            now, before = folder_answer(str(request.bundle_directory)), wrote[0][1]
            if now is None or now[1] != digest:
                pass  # no longer what this wrote
            elif before is None:
                path.unlink(missing_ok=True)
            else:
                write_sealed_file(path, before)


def _road_received(self: Any, request: Any, bundle: Any) -> dict[str, object] | None:
    """An answer to a road's brief, kept in its inbox and ACCEPTED at once; None for any other.

    The road files it under the workspace's gate on its own thread, in the order answers came,
    so a sub-agent never meets that gate. Validated first as the filing will be; an answer that
    does not hold its shape takes today's path, which names what is wrong. A bundle with its own
    committee thread is its member's: the road takes only the answer that thread accepted, resent
    keyless as its receipt read; any other answer is the thread's to refuse."""
    if FILING.get() or request.committee_key is not None:
        return None
    folder = str(request.bundle_directory)
    if (held := self.roads.holding(folder)) is None:
        return None
    answer, _read = answer_read(request.agent_answer or {})
    store = self.goals.store
    if committee.threaded(store, bundle) and not isinstance(
        committee.admit(store, (bundle.role, bundle.record_hash, answer), None), committee.Floor
    ):
        return None
    if bundle.role in ANSWER_FIELDS:
        try:
            validate_request_document({**bundle.submission, ANSWER_FIELDS[bundle.role]: answer})
        except ValidationError:
            return None
    submitter = declared_sender()
    road_id, checkpoint = held
    if not self.roads.receive(road_id, checkpoint, folder, answer_digest(answer), submitter):
        return None
    return {
        "status": "ACCEPTED",
        "answer_status": "ACCEPTED",
        "agent_role": bundle.role,
        "next_action": "RETURN_THE_RECEIPT_TO_YOUR_LEAD",
        "detail": worded("evidence_review.receipt.road_received"),
        "next_requests": {"run": {"operation": "ROAD_RUN", "road_id": road_id}},
        "message": (
            "The review road received this answer and files it itself; tell your lead it is "
            "sent. Nothing more to send."
        ),
    }


def _cut_short(
    self: Any,
    request: Any,
    caller: Any,
    bundle: Any,
    answer: Any,
    store: Any,
    who: Any,
    thread: Any,
) -> dict[str, object] | None:
    """A keyed correction whose record was filed and its thread cut short, completed now.

    Its unfinished intent names the record; recovered only when that record exists with this
    answer's digest and verdict CORRECT, never counted twice. Otherwise None: evaluate it.
    """
    pending = unfinished_answer(thread, who)
    if pending is None or not self.review.artifacts.exists(ANSWER_CATEGORY, pending[1]):
        return None
    record = self.review.artifacts.load(ANSWER_CATEGORY, pending[1], AgentAnswerRecord)
    if record.answer_digest != answer_digest(answer) or record.verdict.value != "CORRECT":
        return None
    filed = {"status": "CORRECT", "task_id": None, "answer": answer_view(record)}
    return cast(
        dict[str, object],
        _answered(self, request, caller, bundle, filed, record.agent_run, store, who, thread),
    )


def _perform_answer(
    self: Any,
    request: Any,
    caller: Any,
    bundle: Any,
    answer: Any,
    read: Any,
    agent_run: Any,
    store: Any,
    who: Any,
    thread: Any,
) -> Any:
    """File an admissible answer and its own thread outcome."""
    if bundle.role not in ANSWER_FIELDS:
        try:
            with self.workspace_session.mutation_gate.hold():
                generic_body = self.review.submit_specialist_answer(
                    bundle=bundle,
                    answer=answer,
                    read_files=read,
                    agent_run=agent_run,
                )
                accepted_receipt = self._observe(
                    lambda: self.capture_accepted_answer_context(bundle, generic_body)
                )
        except PortfolioEvidenceReviewError as error:
            if str(error) not in {
                "agent_bundle.specialist_task_changed",
                "agent_bundle.answer_settled",
            }:
                raise
            return agent_bundle_refusal(str(error), role=bundle.role)
        body: dict[str, object] | None = self.observe_accepted_answer(
            generic_body, bundle, accepted_receipt=accepted_receipt
        )
    else:
        submission = {**bundle.submission, ANSWER_FIELDS[bundle.role]: answer}
        try:
            bound = validate_request_document(submission).to_operation_request()
        except ValidationError as error:
            bind_request_failure(error, submission)
            raise
        try:
            body = self._review_operation(
                bound,
                caller=caller,
                read_files=read,
                agent_run=agent_run,
                accepted_bundle=bundle,
            )
        except ValidationError as error:
            # A record past its sealed bounds: named by place, count and bound.
            over = sealed_bounds_exceeded(error)
            if not over:
                raise
            return agent_bundle_refusal(
                "agent_bundle.seal_bound_exceeded", role=bundle.role, bounds=over
            )
        except PortfolioEvidenceReviewError as error:
            if str(error) == "agent_bundle.analyst_parts_invalid":
                return agent_bundle_refusal(str(error), role=bundle.role)
            return bundle_refused(self, error, bundle, thread, request, caller)
        except ValueError as error:
            # A packet whose authority an install replaced is refused by what moved.
            if not str(error).startswith(STALE_PACKET):
                raise
            return stale_packet_refusal(
                str(error),
                role=bundle.role,
                book=bundle_book(bundle.submission),
                unit_id=bundle.submission.get("evidence_unit_id"),
            )
    assert body is not None
    return _answered(self, request, caller, bundle, body, agent_run, store, who, thread)


@contextmanager
def _named_first(self: Any, request: Any, store: Any, who: Any, thread: Any) -> Iterator[None]:
    """While a keyed answer is evaluated, its correction is named on its thread before filing."""
    keyed = request.committee_key is not None and isinstance(thread, committee.Floor)
    intent = ANSWER_FILING.set(partial(_name_intent, self, store, thread, who) if keyed else None)
    try:
        yield
    finally:
        ANSWER_FILING.reset(intent)


def _name_intent(self: Any, store: Any, thread: Any, who: Any, record: AgentAnswerRecord) -> None:
    """Name the record a keyed correction will be on its thread, before it is filed."""
    committee.answer_intent(store, thread, who, record.record_hash, self.dispatcher.clock())


def _answered(
    self: Any,
    request: Any,
    caller: Any,
    bundle: Any,
    body: Any,
    agent_run: Any,
    store: Any,
    who: Any,
    thread: Any,
) -> Any:
    """The Host's verdict on an answer's outcome, filed on its thread with its record."""
    answered = bundle_answered(self, bundle, body, thread, request, caller)
    if (
        isinstance(thread, committee.Floor)
        and request.committee_key is not None
        and body.get("failure_code") == "agent_bundle.admission_busy"
        and isinstance(body.get("waited_seconds"), (int, float))
    ):
        # Only the keyed, admitted review member may report this Goal's terminal stall.
        answered.update(
            status="REFUSED_REVIEW_STALLED",
            next_action="REPORT_REVIEW_STALLED",
            message_id="agent_bundle.review_stalled_message",
            message=worded("agent_bundle.review_stalled_message"),
            blocker={
                "kind": "WORKSPACE_MUTATION_GATE",
                "holder": body.get("stall_holder", "UNMEASURED"),
            },
            waited_seconds=body["waited_seconds"],
            next_requests={
                "activity": {"operation": "ACTIVITY_RECENT"},
                "tasks": {"operation": "TASKS"},
            },
        )
    if answered["status"] in {"ACCEPTED", "DONE"}:
        answered["bundle_reference"] = bundle.record_hash
    if agent_run is not None and answered["status"] not in {"ACCEPTED", "DONE"}:
        answered["recorded_agent"] = agent_run.model_dump(mode="json")
    if "conversation" in body:
        answered["conversation"] = body["conversation"]
    answer_payload = body.get("answer")
    correction_reference = (
        answer_payload.get("answer_reference")
        if answered["status"] == "CORRECT" and isinstance(answer_payload, dict)
        else None
    )
    committee.answered(
        store,
        thread,
        who,
        answered,
        self.dispatcher.clock(),
        self._file_floor,
        correction_reference=correction_reference,
    )
    return answered


def submit_evidence_analysis(
    self: Any,
    request: Any,
    selector: Any,
    caller: Any,
    read_files: Any,
    agent_run: Any,
    accepted_bundle: Any,
    body_of: Any,
) -> dict[str, object]:
    """Bound only filing and Task admission, and record the held interval."""
    assert request.task_id is not None
    assert request.analysis_context_hash is not None
    assert request.analysis_answer is not None
    accepted_receipt = None
    deadline = SUBMISSION_DEADLINE.get() or (monotonic() + SUBMISSION_WAIT_SECONDS)

    def admit_analysis(
        action: Callable[[], ReviewOutcome | dict[str, object]],
    ) -> dict[str, object]:
        nonlocal accepted_receipt
        # The standard local client waits 120 seconds. Reserve 30 seconds for
        # screening, observation and the return; a no-effect busy refusal is
        # retryable like queue-full, and never becomes a filed outcome.
        started_wait = monotonic()
        remaining = deadline - started_wait
        if remaining <= 0:
            raise AnswerTurnBusy  # no gate attempt: its holder and wait are not proved
        entered = False
        if remaining > 0:
            try:
                with self.workspace_session.mutation_gate.try_hold(timeout_seconds=remaining):
                    entered = True
                    hold_started = monotonic()
                    try:
                        analysis = body_of(action())
                        accepted_receipt = self._observe(
                            lambda: self.capture_accepted_answer_context(accepted_bundle, analysis)
                        )
                        return cast(dict[str, object], analysis)
                    finally:
                        current = CURRENT_OPERATION.get()
                        if current is not None:
                            current.subject["analyst_admission_gate_hold_us"] = int(
                                (monotonic() - hold_started) * 1_000_000
                            )
            except TimeoutError:
                if entered:
                    raise
        waited = max(0.0, monotonic() - started_wait)
        holder = self.workspace_session.mutation_gate.holder()
        name_gate_holder(holder)
        # The gate's own record names the holder; an unnamed holder stays unmeasured, never guessed.
        named = str((holder or {}).get("operation") or "UNMEASURED")
        current = CURRENT_OPERATION.get()
        if current is not None:
            current.subject.update(
                review_stall_blocker="WORKSPACE_MUTATION_GATE",
                review_stall_holder=named,
                review_stall_wait_us=int(waited * 1_000_000),
            )
        return {
            "status": "REFUSED",
            "failure_code": "agent_bundle.admission_busy",
            "waited_seconds": waited,
            "stall_holder": named,
            "detail": filled("agent_bundle.admission_busy_message", {}, locale="en"),
        }

    analysis_body = body_of(
        self.review.submit_analysis(
            dispatcher=self.dispatcher,
            selector=selector,
            task_id=request.task_id,
            context_hash=request.analysis_context_hash,
            answer=request.analysis_answer,
            caller=caller,
            unit_id=request.evidence_unit_id,
            document_handles=(
                None
                if accepted_bundle is None or accepted_bundle.analyst_documents is None
                else frozenset(accepted_bundle.analyst_documents)
            ),
            document_limit=None
            if accepted_bundle is None
            else accepted_bundle.analyst_document_limit,
            read_files=read_files,
            agent_run=agent_run,
            admit=admit_analysis if accepted_bundle is not None else None,
        )
    )
    return cast(
        dict[str, object],
        self.observe_accepted_answer(
            analysis_body, accepted_bundle, accepted_receipt=accepted_receipt
        ),
    )
