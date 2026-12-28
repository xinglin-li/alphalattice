"""The exact update a review reads, verified once while it is sealed."""

from __future__ import annotations

from collections.abc import Callable, Hashable
from functools import partial
from typing import TYPE_CHECKING, Any, cast
from uuid import UUID

from alphalattice.control.product_host.composition.task_kinds import (
    DECISION_ADVANCEMENT_SCHEMA,
    PORTFOLIO_UPDATE_TASK_KIND,
)
from alphalattice.control.task_control.contracts import TaskLifecycle, TaskRecord

if TYPE_CHECKING:
    from alphalattice.control.product_host.composition.committee import Floor
    from alphalattice.control.product_host.composition.decision_advancement import (
        DecisionAdvancementApplication,
    )
    from alphalattice.control.product_host.composition.portfolio_updates import (
        PortfolioUpdateApplication,
    )


def sealed_update_key(registry: Any, task_id: UUID) -> Hashable | None:
    """Name the exact completed Task evidence a verified readback of the update holds for: the
    Task, its record hash and each stage's evidence hashes; None while it is not SUCCEEDED."""
    task = registry.task(task_id)
    if task.lifecycle is not TaskLifecycle.SUCCEEDED:
        return None
    stages = tuple(
        (item.stage_id, item.lifecycle, tuple(v.content_hash for v in item.evidence))
        for item in registry.work_items(task_id)
    )
    return task_id, task.record_hash, stages


def sealed_readback(
    operations: Any,
    task_id: UUID,
    publication_hash: str | None,
    read: Callable[[str | None], dict[str, object]],
    final: Callable[[], tuple[str, ...]],
) -> dict[str, object]:
    """An update's readback by its owner's `read`; each publication of a SUCCEEDED update is
    verified once per Host for every reader (`VerifiedReadbacks.book`), matched by the
    publication it holds (`final` names the final one from the Task record); any other read
    afresh."""
    key = sealed_update_key(operations.workspace_session.task_control_registry, task_id)
    if key is None:
        return read(publication_hash)
    return cast(dict[str, object], operations.readbacks.book(key, publication_hash, read, final))


def _as_published(operations: Any, task: TaskRecord, name: str) -> dict[str, object] | None:
    """A finished update by the publication it issued under `name`, or the one it followed; None
    when it issued no such one.

    The publication, its checkpoint and its chain are each checked against their own digests as
    they load. The stages it was computed through are not proved here (LAWS.md EV2), so nothing
    that only a stage holds is said. Nothing is held: the next opening checks the files again, and
    within one `PublishedDay` carries the update.
    """
    updates, plan = operations.updates, cast(dict[str, Any], task.input.payload["plan"])
    chain = updates.history(plan["checkpoint_hash"])
    at = next((i for i, value in enumerate(chain) if value.names(name)), None)
    if at is None:
        return None
    value = chain[at]
    issued = (
        operations.research_updates.produced(task.task_id, value.content_hash)
        if task.input.input_schema_id == DECISION_ADVANCEMENT_SCHEMA
        else value.content_hash in updates.final_names(task.task_id)
    )
    if not issued and value.content_hash != plan.get("parent_hash"):
        return None
    checkpoint = updates.store.load_running_book(
        value.input_checkpoint_hash or value.checkpoint_hash
    )
    body = updates.publication_body(checkpoint, value, chain[: at + 1], task_id=task.task_id)
    return cast(dict[str, object], body)


def read_review_update(
    operations: Any,
    task_id: UUID,
    publication_hash: str | None,
    *,
    readback: dict[str, object] | None = None,
    floor: Callable[[str, str], Floor | None] | None = None,
    proved: bool = True,
) -> dict[str, object]:
    """Read the exact review origin, reusing a matching result verified in this request.

    A sealed (SUCCEEDED) update is verified once per Host for every reader (`sealed_readback`):
    each Analyst submit, bundle, the CRO, the committee and the review's own reads read it.

    Args:
        operations: The Host's operations owner: its updates, Task registry, goals and clock.
        task_id: The update's Task.
        publication_hash: The exact publication the review reads; None for the update's newest.
        readback: A readback this request already verified, reused when it matches.
        floor: The caller's one read of a publication's floor by its Task and name; the goals'
            store when None.
        proved: Whether the update's stages are proved, once per Host. A page's read proves none
            of a finished update's, and is never held for a reader that needs the proof.

    Returns:
        The update's readback with the committee context its published floor carries.

    Raises:
        ValueError: The Task is not an update, its reader is not configured, or a displayed
            parent's origin is not exactly one producer.
    """
    assert operations.updates is not None
    task = operations.workspace_session.task_control_registry.task(task_id)
    reader: DecisionAdvancementApplication | PortfolioUpdateApplication
    if task.input.input_schema_id == DECISION_ADVANCEMENT_SCHEMA:
        if operations.research_updates is None:
            raise ValueError("product_host.evidence_review_update_not_configured")
        reader = operations.research_updates
    elif task.task_kind == PORTFOLIO_UPDATE_TASK_KIND:
        reader = operations.updates
    else:
        raise ValueError("product_host.evidence_review_update_task_mismatch")
    publication = None if readback is None else readback.get("publication")
    shown = None
    if publication_hash is not None and not proved and task.lifecycle is TaskLifecycle.SUCCEEDED:
        shown = _as_published(operations, task, publication_hash)
    if (
        readback is not None
        and readback.get("task_id") == str(task_id)
        and isinstance(publication, dict)
        and publication_hash
        in (publication.get("content_hash"), publication.get("publication_hash"))
    ):
        body = dict(readback)
    elif shown is not None:
        body = shown
    else:  # its owner's whole read, which refuses by name what the Task did not issue
        body = sealed_readback(
            operations,
            task_id,
            publication_hash,
            lambda name: reader.readback(task_id, publication_hash=name),
            lambda: reader.final_names(task_id),
        )
    plan = cast(dict[str, object], task.input.payload["plan"])
    from alphalattice.investment.portfolio_strategy_lab.application import (  # lazy: review read
        decision_updates,
    )

    value = decision_updates.PortfolioUpdatePublication.model_validate(body["publication"])
    if value.content_hash == plan.get("parent_hash"):
        producers = [operations.updates.publication_task(value)]
        if operations.research_updates is not None:
            producers.append(operations.research_updates.publication_task(value.content_hash))
        found = [v for v in producers if v is not None]
        if len(found) != 1:
            raise ValueError("product_host.evidence_review_publication_origin_unavailable")
        # A displayed parent keeps its original review identity and exact reuse.
        return read_review_update(
            operations, found[0], value.review_name, floor=floor, proved=proved
        )
    from alphalattice.control.product_host.composition import committee  # lazy: review reads

    # Bound above by either name: downstream it is the name its reviews and floor use.
    read = floor or partial(committee.published_floor, operations.goals.store)
    committee.contextualize(
        body, read(str(task_id), value.review_name), operations.dispatcher.clock()
    )
    days = body.get("update")
    if publication_hash is None and isinstance(days, dict) and days.get("replaced"):
        body["review_selector"] = {
            "update_task_id": str(task_id),
            "update_publication_hash": value.review_name,
            "position_basis": (
                "CONDITIONAL_ESTIMATE"
                if value.pending_proposal is not None
                else "OBSERVED_RESEARCH_ENTRY"
            ),
        }
    return body
