"""Which strategy files went to work, as the Tasks that started them say."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Any, Final, cast

from alphalattice.control.product_host.composition.task_kinds import STRATEGY_ACTIVATION_TASK_KIND

if TYPE_CHECKING:
    from alphalattice.control.task_control.contracts import TaskRecord
    from alphalattice.control.task_control.registry import TaskControlRegistry

SEALS: Final = "activate"
"""The stage of a start that seals its book."""


@dataclass(frozen=True, slots=True)
class StartedFile:
    """A strategy file that went to work."""

    runs_as: str
    """The strategy its days are kept under."""
    trial: str
    """The try its bytes were judged under."""
    name: str
    """What it calls itself."""
    at: datetime


def started_files(
    registry: TaskControlRegistry, records: Sequence[TaskRecord]
) -> dict[str, StartedFile]:
    """Each strategy file whose start was sealed, by the strategy it runs as: the newest start among
    `records` that opened a book, since one that goes on keeps the book it had. A start under way,
    refused or cut before its seal is none."""
    found: dict[str, StartedFile] = {}
    for task in sorted(records, key=lambda task: task.admitted_at):
        if task.task_kind != STRATEGY_ACTIVATION_TASK_KIND:
            continue
        deployment = cast("dict[str, Any]", task.input.payload.get("deployment") or {})
        terms = deployment.get("terms") or {}
        if (file := terms.get("file")) is None or terms["record"] == "GOES_ON":
            continue
        if any(
            one.stage_id == SEALS and one.status == "VERIFIED"
            for one in registry.stage_receipts(task.task_id)
        ):
            runs_as = file["runs_as"]
            found[runs_as] = StartedFile(runs_as, file["trial"], file["title"], task.admitted_at)
    return found


__all__ = ["SEALS", "StartedFile", "started_files"]
