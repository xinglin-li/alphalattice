"""How many Tasks may wait, and how many run at once: the Task queue's places (LAWS PA2).

An execution setting, the operator's: it paces work and decides no number, so it enters no
identity. A person sets it in the Local Web's settings and an agent by the CLI, beside the CPU
budget in the workspace's execution settings (`runtime/execution/`). The automatic waiting
limit gives one place per four inherited processors, with a minimum of three. The automatic
running limit is two Tasks on eight or more logical processors and one otherwise.
Task Control reads the settings at admission.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Literal, cast
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from alphalattice.capabilities.domain_contracts.persistence import replace_with_retry
from alphalattice.kernel.resources import inherited_posix_cpu_count, logical_cpu_count

if TYPE_CHECKING:
    from alphalattice.control.task_control.contracts import (
        ResearchPlan,
        TaskInputEnvelope,
        TaskRecord,
    )

QUEUE_SETTING_DIRECTORY = "execution"
"""Under the workspace's `runtime/`, with the CPU budget: a setting, not evidence."""
QUEUE_SETTING_FILE = "task-queue.json"
MAXIMUM_TASKS_WAITING = 64
PROCESSORS_PER_WAITING_PLACE = 4
"""`auto` gives one waiting place per four processors, at least `FIRST_DAY_TASKS_WAITING`: a
machine that drains a backlog faster holds a longer one for the same wait."""
FIRST_DAY_TASKS_WAITING = 3
"""The Tasks a first use or Daily the Host drives can have waiting at once, from the first day's
own submissions: the Evidence install at the book run's end (`first_use_evidence.install_at_book`),
the date's update (`research_update_automation.first_update`), and its review road's Evidence
preparation. `auto` holds them all on any machine; an explicit setting stays the operator's."""
MAXIMUM_TASKS_RUNNING = 8
PROCESSORS_FOR_TWO_RUNNING = 8
"""`auto` runs two Tasks at once from eight processors, else one. Only Tasks that may run
beside others share the places, within the CPU budget (`TaskCpuLeases`)."""

Chooser = Literal["DEFAULT", "HUMAN", "INSTALLED_AGENT", "EXTERNAL_AUTOMATION"]
TasksWaiting = Literal["auto"] | Annotated[int, Field(ge=1, le=MAXIMUM_TASKS_WAITING, strict=True)]
TasksRunning = Literal["auto"] | Annotated[int, Field(ge=1, le=MAXIMUM_TASKS_RUNNING, strict=True)]


class TaskQueueSetting(BaseModel):  # type: ignore[misc]
    """The operator's Task queue: how many Tasks may wait, and how many may run at once."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal[1] = 1
    tasks_waiting: TasksWaiting = "auto"
    tasks_running: TasksRunning = "auto"
    chosen_by: Chooser = "DEFAULT"
    chosen_at: datetime | None = None


def active_same_work(  # type: ignore[no-untyped-def]
    connection,
    workspace_id: str,
    verified: Callable[[str, str], TaskRecord],
    input_envelope: TaskInputEnvelope,
    plan: ResearchPlan,
    same_work: Callable[[TaskRecord], bool] | None,
) -> TaskRecord | None:
    """The unfinished Task of this workspace an admission would repeat, read inside its unit."""
    rows = connection.execute(
        """
        SELECT task_id, record_json FROM workspace_task
        WHERE workspace_id = ? AND input_hash = ? AND plan_hash = ?
          AND lifecycle NOT IN ('SUCCEEDED', 'BLOCKED', 'CANCELLED')
        ORDER BY admitted_us DESC
        """,
        [workspace_id, input_envelope.input_hash, plan.plan_hash],
    ).fetchall()
    if rows:
        return verified(str(rows[0][0]), rows[0][1])
    if same_work is None:
        return None
    rows = connection.execute(
        """
        SELECT task_id, record_json FROM workspace_task
        WHERE workspace_id = ? AND task_kind = ?
          AND lifecycle NOT IN ('SUCCEEDED', 'BLOCKED', 'CANCELLED')
        ORDER BY admitted_us DESC
        """,
        [workspace_id, input_envelope.task_kind],
    ).fetchall()
    active = (verified(str(row[0]), row[1]) for row in rows)
    return next((task for task in active if same_work(task)), None)


def queue_setting_path(runtime_root: Path) -> Path:
    """Where a workspace's `runtime/` keeps its Task queue setting."""
    return runtime_root / QUEUE_SETTING_DIRECTORY / QUEUE_SETTING_FILE


def read_queue_setting(runtime_root: Path) -> TaskQueueSetting:
    """The setting as chosen, `auto` before any choice; an unreadable file is refused by name."""
    path = queue_setting_path(runtime_root)
    if not path.is_file():
        return TaskQueueSetting()
    try:
        return cast(TaskQueueSetting, TaskQueueSetting.model_validate_json(path.read_bytes()))
    except (OSError, ValueError) as error:
        raise ValueError("task_control.queue_setting_unreadable") from error


def parse_tasks(value: object, field: str = "tasks_waiting") -> Literal["auto"] | int:
    """`auto` or a whole number of Tasks from 1; anything else refused by name."""
    if value == "auto":
        return "auto"
    if isinstance(value, str) and value.isdigit():
        value = int(value)
    most = MAXIMUM_TASKS_RUNNING if field == "tasks_running" else MAXIMUM_TASKS_WAITING
    if type(value) is not int or not 1 <= value <= most:
        raise ValueError(f"task_control.{field}_invalid")
    return value


def write_queue_setting(
    runtime_root: Path,
    value: object,
    *,
    chosen_by: Chooser,
    chosen_at: datetime,
    field: Literal["tasks_waiting", "tasks_running"] = "tasks_waiting",
) -> TaskQueueSetting:
    """Validate and atomically write one of the operator's Task queue settings."""
    setting: TaskQueueSetting = TaskQueueSetting.model_validate(
        {
            **read_queue_setting(runtime_root).model_dump(),
            field: parse_tasks(value, field),
            "chosen_by": chosen_by,
            "chosen_at": chosen_at,
        }
    )
    path = queue_setting_path(runtime_root)
    path.parent.mkdir(parents=True, exist_ok=True)
    staged = path.with_name(f"{path.name}.{uuid4().hex}.partial")
    staged.write_text(setting.model_dump_json(), encoding="utf-8")
    replace_with_retry(staged, path)
    return setting


def waiting_places(setting: TaskQueueSetting) -> tuple[int, str]:
    """How many Tasks may wait now, and why."""
    if setting.tasks_waiting != "auto":
        return setting.tasks_waiting, f"set to {setting.tasks_waiting}"
    processors = inherited_posix_cpu_count()
    places = max(FIRST_DAY_TASKS_WAITING, processors // PROCESSORS_PER_WAITING_PLACE)
    return places, (
        f"auto: one waiting place per {PROCESSORS_PER_WAITING_PLACE} of the {processors}"
        f" processors, at least the first day's {FIRST_DAY_TASKS_WAITING}"
    )


def running_places(setting: TaskQueueSetting) -> tuple[int, str]:
    """How many Tasks may run at once now, and why."""
    if setting.tasks_running != "auto":
        return setting.tasks_running, f"set to {setting.tasks_running}"
    processors = logical_cpu_count() or 1
    places = 2 if processors >= PROCESSORS_FOR_TWO_RUNNING else 1
    return places, f"auto: {places} at once on {processors} processors"
