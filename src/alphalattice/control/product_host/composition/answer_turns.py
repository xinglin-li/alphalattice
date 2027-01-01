"""Operation observations and the deadline over a keyed answer turn."""

from __future__ import annotations

import threading
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from time import monotonic
from typing import Any, cast

from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.interface.local_application.activity import OperationSpan, refusal_code
from alphalattice.interface.local_application.cli_contract import error_projection, worded

# The client waits 120 seconds; leave 30 seconds for the response and other work.
SUBMISSION_WAIT_SECONDS = 90.0
ANSWER_FILING: ContextVar[Callable[[Any], None] | None] = ContextVar("answer_filing", default=None)
"""What a correction's filing records first, when its submitter set it: the answer's intent on its
own thread, so a filing cut short after its record is recovered on retry, never counted twice."""
ANSWER_PLACING: ContextVar[Callable[[], None] | None] = ContextVar("answer_placing", default=None)
"""What puts an answer handed to the Host in its bundle's folder, run once the answer is judged and
before it is filed, counted or admitted; it raises `AnswerFileUnsent` where it cannot."""
SUBMISSION_DEADLINE: ContextVar[float | None] = ContextVar(
    "answer_submission_deadline", default=None
)
ANALYST_PART_ANSWERS: ContextVar[tuple[str, ...]] = ContextVar("analyst_part_answers", default=())
"""The road's checked part records for the combined submission it is filing now."""


class AnswerFileUnsent(Exception):
    """The folder of an answer handed to the Host holds another nobody has sent."""


class AnswerTurnBusy(Exception):
    """The existing answer turn could not be acquired before the request's deadline."""


@contextmanager
def bounded_answer_turn(
    review: Any, binding: Mapping[str, object], deadline: float
) -> Iterator[None]:
    """Use the review owner's existing binding lock without waiting past this request."""
    key = str(canonical_hash(binding))
    with review._answer_turns_lock:
        turn = review._answer_turns.setdefault(key, threading.Lock())
    with _taken(turn, deadline):
        yield


@contextmanager
def bundle_turn(review: Any, bundle: str, deadline: float | None) -> Iterator[None]:
    """One submission of a bundle at a time, taken before its analysis's own answer turn."""
    with review._answer_turns_lock:
        turn = review._bundle_turns.setdefault(bundle, threading.Lock())
    with _taken(turn, deadline):
        yield


@contextmanager
def _taken(turn: threading.Lock, deadline: float | None) -> Iterator[None]:
    """Hold a turn, waited for until the request's deadline when it has one."""
    remaining = -1.0 if deadline is None else deadline - monotonic()
    if (deadline is not None and remaining <= 0) or not turn.acquire(timeout=remaining):
        raise AnswerTurnBusy
    try:
        yield
    finally:
        turn.release()


CURRENT_OPERATION: ContextVar[OperationSpan | None] = ContextVar(
    "host_current_operation", default=None
)


def name_gate_holder(holder: dict[str, object] | None) -> None:
    """Record on this operation the writer its busy answer waited behind."""
    current = CURRENT_OPERATION.get()
    if current is not None and holder is not None:
        current.subject["gate_holder_operation"] = holder["operation"]
        current.subject["gate_holder_task_id"] = holder["task_id"]
        current.subject["gate_holder_held_us"] = int(cast(float, holder["held_seconds"]) * 1e6)


def finish_observation(
    self: Any,
    observer: Any,
    span: Any,
    request: Any,
    body: Any,
    caller: Any,
    scope: Any,
) -> Any:
    """File the return and durable refusal count before leaving this operation's context."""
    recorded = None
    if observer is not None and span is not None:
        recorded = self._observe(lambda: observer.returned(span, body))
    if request.operation == "STRATEGY_DEACTIVATE" and body.get("status") == "DEACTIVATED":
        if recorded is None:
            body.pop("stop_reason", None)
            body.pop("stop_reason_by", None)
            body["stop_record_missing"] = True
            notice = worded("strategy_activation.stop_record_missing")
            body["detail"] = " ".join(part for part in (body.get("detail"), notice) if part)
        elif "stop_reason" in body or body.get("stop_reason_withheld"):
            body["stop_record_id"] = recorded
    refusal = refusal_code(body)
    if observer is not None and refusal is not None:
        self._observe(lambda: observer.refused(request.operation, refusal, caller=caller))
    CURRENT_OPERATION.reset(scope)
    # At this return boundary typed_failures has already scrubbed the Task codes.
    if request.operation == "STATUS":
        body.update(error_projection(body))
    elif request.operation == "TASK_RECOVERY" and isinstance(status := body.get("status"), dict):
        status.update(error_projection(status))
    return body
