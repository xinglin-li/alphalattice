"""The evidence-review road, version 1: a book's report, its Evidence, and the Analysts' briefs.

The road runs the review's own steps (`review_subject`, `review_preparation`, `review_prepared`,
the steps `strategy-book review` runs in the CLI) on the Host, through a chain that issues each
request to the Host's operations in process. A step's running Task holds the walk on that Task's
events; the walk then asks again, and each owner answers from its finished work. The road ends
at the person's question about who reads (PERSON_DECISION), at the Analysts' briefs (JUDGEMENT),
or at prepared Evidence with nothing to read (ENDED).
"""

from __future__ import annotations

import argparse
import math
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, cast

from pydantic import ValidationError

from alphalattice.control.product_host.composition.roads import (
    WAITING,
    RoadSpec,
    RoadStep,
    RoadWalk,
)
from alphalattice.interface.local_application.cli_contract import (
    WAIT_EXITS,
    outcome_of,
    task_state,
)
from alphalattice.interface.local_application.client import (
    ReviewPreparation,
    ReviewSubject,
    _Chain,
    review_preparation,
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
from alphalattice.interface.local_application.review_evidence import review_prepared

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
            body = self.operations.execute(request, caller=self.caller)
        self.steps.append(
            {"step": step, "sent": document.get("operation"), "outcome": outcome_of(body)}
        )
        return body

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
) -> _HostChain:
    workspace = operations.workspace_session.workspace
    return _HostChain(
        client=cast("LocalResearchClient", _HostClient(workspace)),
        name="evidence_review",
        deadline=math.inf,
        operations=operations,
        caller=caller,
    )


def _arguments(inputs: Mapping[str, Any]) -> argparse.Namespace:
    return argparse.Namespace(
        update_task_id=None,
        evidence_as_of=inputs.get("evidence_as_of"),
        preparation_binding_hash=inputs.get("preparation_binding_hash"),
    )


def _root(walk: RoadWalk) -> Path:
    named = Path(str(walk.inputs["bundle_directory"]))
    return named if named.is_absolute() else walk.chain.client.workspace / named


def _refused(error: LocalResearchClientError) -> dict[str, Any]:
    return {"status": "REFUSED", "failure_code": str(error).partition(":")[0], "detail": str(error)}


def _book(walk: RoadWalk) -> dict[str, Any] | None:
    found = review_subject(walk.chain, _arguments(walk.inputs), walk.inputs["strategy_package_id"])
    if isinstance(found, dict):
        return found
    walk.state["found"] = found
    return None


def _preparation(walk: RoadWalk) -> dict[str, Any] | None:
    found: ReviewSubject = walk.state["found"]
    try:
        ready = review_preparation(walk.chain, _arguments(walk.inputs), found)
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
            update=None,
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
)
"""What a checkpoint keeps of the review's own answer: its kind's words and the Task it names."""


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
    if isinstance(stop := final.get("evidence_review"), dict):
        refs["stopped_at"] = stop.get("stopped_at")
    return refs


EVIDENCE_REVIEW = RoadSpec(
    name="evidence-review",
    version=1,
    inputs=(
        "strategy_package_id",
        "bundle_directory",
        "evidence_as_of",
        "preparation_binding_hash",
    ),
    required=("strategy_package_id", "bundle_directory"),
    steps=(
        RoadStep("book", "task", ("CONTROLS", "RUN", "RESULTS", "REPORT"), _book),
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
    ),
    way_on={
        "task_control.queue_full": "WAIT_FOR_A_PLACE",
        "alternative_evidence.preparation_superseded": "WALK_AGAIN",
    },
    walk=_chain,
    refs=_refs,
)
"""The review's preparation as a road; the CRO and publication join it in its next version."""
