"""The evidence-review road: a book's report or a date's published positions (`update_task_id`),
its Evidence, the Analysts' briefs, the CRO's and the publication.

The road runs the review's own steps (`review_subject`, `review_preparation`, `review_prepared`,
the steps the first use's review runs in the CLI, and `review_continue`) on the Host, through a
chain that issues each request to the Host's operations in process; `strategy-book review` and
`review continue` run this road. A step's running Task holds the walk on that Task's events; the
walk then asks again, and each owner answers from its finished work. The road answers at the
person's question about who reads (PERSON_DECISION), at the Analysts' and the CRO's briefs
(JUDGEMENT), and ends at the published review or at prepared Evidence with nothing to read
(ENDED).
"""

from __future__ import annotations

import argparse
import math
import os
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, cast

from pydantic import ValidationError

from alphalattice.control.product_host.composition.roads import (
    FILING,
    WAITING,
    RoadSpec,
    RoadStep,
    RoadWalk,
    folder_answer,
)
from alphalattice.interface.local_application.cli_contract import (
    REQUEST_PROVENANCE,
    WAIT_EXITS,
    RequestProvenance,
    outcome_of,
    task_state,
)
from alphalattice.interface.local_application.client import (
    ReviewPreparation,
    ReviewSubject,
    _Chain,
    delegated_preparation,
    review_continue,
    review_subject,
)
from alphalattice.interface.local_application.failure_codes import (
    LocalResearchClientError,
    located_failure,
)
from alphalattice.interface.local_application.portfolio_research import (
    OperationCaller,
    validate_request_document,
)
from alphalattice.interface.local_application.review_evidence import (
    analyst_shares,
    review_prepared,
)

if TYPE_CHECKING:
    from alphalattice.interface.local_application.client import LocalResearchClient


@dataclass(frozen=True, slots=True)
class _HostClient:
    """What the review's chain reads of its client on the Host: the workspace a printed
    command names, and no goal."""

    workspace: Path
    goal: None = None


@dataclass
class _HostChain(_Chain):
    """The review's chain, its requests sent to the Host's operations in process."""

    operations: Any = None
    caller: OperationCaller = "EXTERNAL_AUTOMATION"
    submitters: Mapping[str, Mapping[str, str]] = field(default_factory=dict)
    """Each filed answer's submitting Session, by folder: a filing names its submitter alone."""
    requester: Mapping[str, str] = field(default_factory=dict)
    """The road's requester, by reference: every other request is issued as theirs."""

    def send(self, step: str, document: dict[str, Any]) -> dict[str, Any]:
        """Issue one step's request as the road's approver; a document the Host's contract
        refuses is answered as the HTTP door answers it."""
        try:
            request = validate_request_document(document).to_operation_request()
        except ValidationError as error:
            body: dict[str, Any] = {
                "status": "REFUSED",
                **located_failure(error, "local_client.request_invalid", request=document),
            }
        else:
            with self._as_sender(document):
                body = self.operations.execute(request, caller=self.caller)
        self.steps.append(
            {"step": step, "sent": document.get("operation"), "outcome": outcome_of(body)}
        )
        return body

    @contextmanager
    def _as_sender(self, document: Mapping[str, Any]) -> Iterator[None]:
        """A road's filing of an answer runs under the Session that submitted it, never the
        Session that ran the road; every other request runs under the road's requester, as the
        requester's own request would (a bundle's prepare opens its thread for that Session and
        goal). A road no Session approved issues them as they are."""
        if FILING.get() and document.get("operation") == "AGENT_ANSWER_SUBMIT":
            folder = os.path.normcase(os.path.abspath(str(document.get("bundle_directory"))))
            sent = self.submitters.get(folder) or {}
        else:
            sent = self.requester
        provenance = (
            RequestProvenance(
                vendor=sent.get("agent_vendor"),
                session=sent.get("agent_session"),
                goal_id=sent.get("goal_id"),
            )
            if sent
            else None
        )
        token = REQUEST_PROVENANCE.set(provenance)
        try:
            yield
        finally:
            REQUEST_PROVENANCE.reset(token)

    def followed(self, step: str, body: dict[str, Any]) -> dict[str, Any] | None:
        """The admitted Task's end, read once; a live Task stops the walk there (`WAITING`)."""
        if outcome_of(body) != "PENDING":
            return None if outcome_of(body) == "OK" else self.stop(step, body)
        task = body.get("task_id")
        if not task or task_state(body) in WAIT_EXITS:
            return self.stop(step, body)
        status = self.send(step + "_task", {"operation": "STATUS", "task_id": str(task)})
        if outcome_of(status) == "PENDING" and task_state(status) not in WAIT_EXITS:
            return {"status": WAITING, "waiting_task_id": str(task)}
        self.followed_answer = status
        return None if outcome_of(status) == "OK" else self.stop(step, status)


def _chain(
    operations: Any,
    inputs: Mapping[str, Any],
    caller: OperationCaller,
    requester: Mapping[str, str],
) -> _HostChain:
    workspace = operations.workspace_session.workspace
    return _HostChain(
        client=cast("LocalResearchClient", _HostClient(workspace)),
        name="evidence_review",
        deadline=math.inf,
        operations=operations,
        caller=caller,
        requester=requester,
    )


def _arguments(inputs: Mapping[str, Any]) -> argparse.Namespace:
    return argparse.Namespace(
        update_task_id=inputs.get("update_task_id"),
        evidence_as_of=inputs.get("evidence_as_of"),
        preparation_binding_hash=inputs.get("preparation_binding_hash"),
    )


def _root(walk: RoadWalk) -> Path:
    named = Path(str(walk.inputs["bundle_directory"]))
    return named if named.is_absolute() else walk.chain.client.workspace / named


def _cro_root(walk: RoadWalk) -> Path:
    """The CRO's folder: the one named, else beside the Analysts' collection."""
    named = walk.late("cro_directory")  # taken now: a folder given after this is refused
    if named:
        path = Path(str(named))
        return path if path.is_absolute() else walk.chain.client.workspace / path
    root = _root(walk)
    return root.parent / f"{root.name}-cro"


def _received(walk: RoadWalk, folders: list[str]) -> dict[Path, dict[str, Any]] | None:
    """Each folder's answer as it holds it now, read once, when every one is the answer the
    road received for it; None until then: an answer rewritten after it was sent waits for its
    own send. These exact answers are the ones the road files."""
    answers: dict[Path, dict[str, Any]] = {}
    for folder in folders:
        digest = walk.inbox.get(os.path.normcase(os.path.abspath(folder)))
        if digest is None or (now := folder_answer(folder)) is None or now[1] != digest:
            return None
        answers[Path(folder)] = now[0]
    return answers


def _continued(
    walk: RoadWalk, root: Path, cro_root: Path | None, answers: dict[Path, dict[str, Any]]
) -> dict[str, Any]:
    """The review's own continuation over the answers the road checked, filed as the road's
    (FILING), each under its own submitting Session."""
    token = FILING.set(True)
    walk.chain.submitters = walk.submitters
    try:
        return review_continue(
            walk.chain,
            root,
            package=walk.inputs["strategy_package_id"],
            cro_root=cro_root,
            answers=answers,
        )
    except LocalResearchClientError as error:
        return _refused(error)
    finally:
        FILING.reset(token)


def _analyses(walk: RoadWalk) -> dict[str, Any]:
    """Once each Analyst's answer is in, file them in order and follow them to the CRO's
    bundle; until then the road holds at the Analysts' briefs."""
    bundles = walk.held.get("analyst_bundles") or []
    folders = [str(bundle["bundle_directory"]) for bundle in bundles]
    if not folders or (answers := _received(walk, folders)) is None:
        return {"status": WAITING}
    final = _continued(walk, _root(walk), _cro_root(walk), answers)
    if final.get("status") == "REVIEW_ANSWERS_NEED_CORRECTION":  # held here for the resends
        final["analyst_bundles"] = bundles
    if "book" not in final and walk.held.get("book"):  # the publication reads its review
        final["book"] = dict(walk.held["book"])
    return final


def _publication(walk: RoadWalk) -> dict[str, Any]:
    """Once the CRO's answer is in, file it and publish the review."""
    cro = walk.held.get("cro_bundle") or {}
    folder = cro.get("bundle_directory")
    if not folder or (answers := _received(walk, [str(folder)])) is None:
        return {"status": WAITING}
    final = _continued(walk, Path(str(folder)), None, answers)
    if final.get("status") == "REVIEW_ANSWERS_NEED_CORRECTION":  # held here for the resend
        final["cro_bundle"] = cro
        final["book"] = walk.held.get("book")
    elif final.get("status") == "REVIEW_PUBLISHED":
        final["publication"] = _published(walk, str(folder), final.get("receipts") or [])
    return final


def _subject(walk: RoadWalk) -> dict[str, str]:
    """The reviewed subject's selector: its book's result, or its date's update Task."""
    book = walk.held.get("book") or {}
    if book.get("result_hash"):
        return {"result_hash": str(book["result_hash"])}
    update = walk.inputs.get("update_task_id")
    return {"update_task_id": str(update)} if update else {}


def _published(walk: RoadWalk, folder: str, receipts: list[dict[str, Any]]) -> dict[str, Any]:
    """The review the CRO's filed answer published, by the hash its owners name: the answer's
    receipt, or its publication Task's read-back; its state read by that exact hash and its
    subject's selector, which it keeps, never by the subject alone, whose newest review may
    since be another."""
    named = os.path.normcase(os.path.abspath(folder))
    receipt = next(
        (
            one
            for one in receipts
            if os.path.normcase(os.path.abspath(str(one.get("bundle_directory")))) == named
        ),
        {},
    )
    published = receipt.get("review_publication_hash")
    if published is None and receipt.get("task_id"):
        task = walk.chain.send(
            "publication_task", {"operation": "STATUS", "task_id": receipt["task_id"]}
        )
        published = (task.get("artifact") or {}).get("artifact_hash")
    subject = _subject(walk)
    if not published or not subject:
        return {}
    view = walk.chain.send(
        "publication_read",
        {"operation": "EVIDENCE_CRO", **subject, "review_publication_hash": published},
    )
    return {
        "review_publication_hash": published,
        "subject": subject,
        **({"state": view["state"]} if "state" in view else {}),
    }


def _refused(error: LocalResearchClientError) -> dict[str, Any]:
    return {"status": "REFUSED", "failure_code": str(error).partition(":")[0], "detail": str(error)}


def _evidence(walk: RoadWalk) -> dict[str, Any] | None:
    """The Evidence install the Host admitted for the first use at its book run (`evidence_install`,
    a Task id), waited on while it runs; the road starts no install, child or download of its
    own. A road given none, or whose install has ended, goes on at once: the preparation reads
    what it left, and refuses with its offer when Evidence is still not installed."""
    install = walk.late("evidence_install")
    if not install:
        return None
    status = walk.chain.send("evidence_install", {"operation": "STATUS", "task_id": str(install)})
    if outcome_of(status) == "PENDING" and task_state(status) not in WAIT_EXITS:
        return {"status": WAITING, "waiting_task_id": str(install)}
    return None


def _book(walk: RoadWalk) -> dict[str, Any] | None:
    """The reviewed subject; a date's update still running holds the road on its Task, so the
    review reads the positions only once their publication is committed."""
    if update := walk.inputs.get("update_task_id"):
        status = walk.chain.send("update_task", {"operation": "STATUS", "task_id": str(update)})
        if outcome_of(status) == "PENDING" and task_state(status) not in WAIT_EXITS:
            return {"status": WAITING, "waiting_task_id": str(update)}
    found = review_subject(walk.chain, _arguments(walk.inputs), walk.inputs["strategy_package_id"])
    if isinstance(found, dict):
        return found
    walk.state["found"] = found
    return None


def _preparation(walk: RoadWalk) -> dict[str, Any] | None:
    found: ReviewSubject = walk.state["found"]
    try:
        ready = delegated_preparation(walk.chain, _arguments(walk.inputs), found, packs=False)
    except LocalResearchClientError as error:
        return _refused(error)
    if isinstance(ready, dict):
        return ready
    walk.state["ready"] = ready
    return None


def _briefs(walk: RoadWalk) -> dict[str, Any]:
    found: ReviewSubject = walk.state["found"]
    ready: ReviewPreparation = walk.state["ready"]
    try:
        return review_prepared(
            walk.chain,
            root=_root(walk),
            readback=found.readback,
            package=walk.inputs["strategy_package_id"],
            update=found.update,
            subject=found.subject,
            preview=ready.preview,
            current=ready.current,
            prepared=ready.prepared,
            resuming=ready.resuming,
        )
    except LocalResearchClientError as error:
        return _refused(error)


_KEPT: Final = (
    "status",
    "next_action",
    "failure_code",
    "detail",
    "ask_now",
    "person_questions",
    "analyst_reads",
    "task_id",
    "lifecycle",
    "next_requests",
)
"""What a checkpoint keeps of the review's own answer: its kind's words, the Task it names and
the requests it offers next (a published review's committee or activation)."""


def _correction(correction: Mapping[str, Any]) -> dict[str, Any]:
    """What the specialist corrects: its folder and role, the owner's problems as the owner
    named them (it bounds them, at 256) and the rounds the owner still reads."""
    problems = [
        dict(problem)
        for problem in correction.get("problems") or []
        if isinstance(problem, Mapping)
    ]
    kept = {
        key: correction.get(key)
        for key in ("bundle_directory", "agent_role", "rounds_left")
        if correction.get(key) is not None
    }
    return {**kept, "problems": problems}


def _refs(final: Mapping[str, Any]) -> dict[str, Any]:
    """References to what the review's owners recorded, never their outputs: the book's run
    and result, the Evidence preparation as its owner names it (the review's Evidence view
    names it `prepared_task_id`, a preparation answer `task_id` and its binding), each Analyst
    bundle's folder and answer file, and the step a stop was at."""
    refs: dict[str, Any] = {key: final[key] for key in _KEPT if key in final}
    if isinstance(book := final.get("book") or final.get("positions"), dict):
        refs["book"] = {key: book[key] for key in ("task_id", "result_hash") if key in book}
    if isinstance(evidence := final.get("evidence"), dict):
        refs["evidence"] = {
            key: evidence[key]
            for key in (
                "task_id",
                "prepared_task_id",
                "evidence_as_of",
                "preparation_binding_hash",
                "status",
            )
            if key in evidence
        }
    if bundles := final.get("analyst_bundles"):
        refs["analyst_bundles"] = [
            {key: bundle.get(key) for key in ("unit", "bundle_directory", "answer_file")}
            for bundle in bundles
        ]
        refs["answer_folders"] = [str(b.get("bundle_directory")) for b in bundles]
        refs["analyst_shares"] = analyst_shares(refs["answer_folders"])
    if isinstance(cro := final.get("cro_bundle"), dict):
        refs["cro_bundle"] = {
            key: cro[key]
            for key in ("bundle_directory", "answer_file", "bundle_reference")
            if key in cro
        }
        refs["answer_folders"] = [str(cro.get("bundle_directory"))]
    if receipts := final.get("receipts"):
        refs["receipts"] = list(receipts)
    if corrections := final.get("corrections"):
        refs["corrections"] = [_correction(c) for c in corrections]
    if isinstance(published := final.get("publication"), dict) and published:
        refs["publication"] = published
    if isinstance(stop := final.get("evidence_review"), dict):
        refs["stopped_at"] = stop.get("stopped_at")
    return refs


EVIDENCE_REVIEW = RoadSpec(
    name="evidence-review",
    version=2,
    inputs=(
        "strategy_package_id",
        "bundle_directory",
        "update_task_id",
        "evidence_as_of",
        "preparation_binding_hash",
        "cro_directory",
        "evidence_install",
    ),
    required=("strategy_package_id", "bundle_directory"),
    steps=(
        RoadStep("evidence", "task", ("STATUS",), _evidence),
        RoadStep(
            "book",
            "task",
            ("STATUS", "RESEARCH_UPDATE_READBACK", "CONTROLS", "RUN", "RESULTS", "REPORT"),
            _book,
            after=("evidence",),
        ),
        RoadStep(
            "preparation",
            "task",
            ("EVIDENCE_PREVIEW", "EVIDENCE_PREPARE", "STATUS"),
            _preparation,
            after=("book",),
        ),
        RoadStep(
            "briefs",
            "judgement",
            ("AGENT_BUNDLE_PREPARE", "ANALYST_READS"),
            _briefs,
            after=("preparation",),
        ),
        RoadStep(
            "analyses",
            "answers",
            (
                "AGENT_ANSWER_SUBMIT",
                "STATUS",
                "EVIDENCE",
                "EVIDENCE_DOSSIER",
                "AGENT_BUNDLE_PREPARE",
            ),
            _analyses,
            after=("briefs",),
        ),
        RoadStep(
            "publication",
            "answers",
            ("AGENT_ANSWER_SUBMIT", "STATUS", "EVIDENCE", "CONTROLS", "EVIDENCE_CRO"),
            _publication,
            after=("analyses",),
        ),
    ),
    way_on={
        "task_control.queue_full": "WAIT_FOR_A_PLACE",
        "agent_bundle.admission_busy": "WAIT_FOR_THE_GATE",
        "alternative_evidence.preparation_superseded": "WALK_AGAIN",
    },
    walk=_chain,
    refs=_refs,
    late={"cro_directory": "analyses", "evidence_install": "evidence"},
    owed={  # an install blocked for want of network: the person's allowance, read for its way
        "evidence_review.workspace_network_not_allowed": {
            "network": {"operation": "NETWORK_ACCESS"}
        }
    },
)
"""The review as a road: its preparation, the Analysts' answers, the CRO's and the publication."""
