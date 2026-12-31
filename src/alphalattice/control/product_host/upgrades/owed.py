"""An upgrade a Host start owes before it serves: what every one of them shares.

Its plan is shown and acknowledged by its hash, its backups are written and verified, and its
progress is read back from the log. What is upgraded, and how, is each upgrade's own: the first
start's families (`composition.first_start`) and a store's move (`store_move`).
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from datetime import datetime
from functools import partial
from pathlib import Path
from typing import Any, Literal

from alphalattice.capabilities.data.errors import DataError
from alphalattice.control.product_host.composition import first_start_plan as _planning
from alphalattice.control.product_host.composition.application_session import (
    verify_upgrade_backups,
)
from alphalattice.control.product_host.composition.research_workspace import named_workspace_id
from alphalattice.control.product_host.storage.backup import WorkspaceBackups
from alphalattice.foundation.data_layer.backup import backup_data_root
from alphalattice.foundation.data_layer.log import HostLog
from alphalattice.foundation.data_layer.upgrade import PROGRESS
from alphalattice.kernel.clock import utc_now

State = Literal["PENDING", "RUNNING", "ENDED", "FAILED", "COMPLETED"]
"""`ENDED` is a run that ended by name, which waits for its acknowledgement again."""


class OwedUpgrade:
    """An upgrade a Host start owes before it composes: its acknowledged plan and its progress."""

    def __init__(self, root: Path, log: HostLog, workspace: Path) -> None:
        """Start with nothing owed."""
        self.root, self.log, self.workspace = root.resolve(), log, workspace.resolve()
        self.failure: str | None = None
        self.plan: _planning.Plan | None = None
        self.state: State = "PENDING"

    @property
    def reads_again(self) -> bool:
        """Whether the acknowledgement of a refused plan reads its cause again."""
        return False

    def run(self) -> None:
        """Run the acknowledged plan; a refusal is kept for the progress."""
        raise NotImplementedError

    def _told(self) -> dict[str, object]:
        """What this upgrade's progress says beside what every one does."""
        return {}

    def admit(self, plan_hash: object) -> None:
        """Take the acknowledgement of the plan shown; running it is the caller's next step."""
        if self.state not in {"PENDING", "ENDED"} or self.plan is None:
            raise DataError(
                "The upgrade is already acknowledged; read its progress on /api/upgrade.",
                code="upgrade.acknowledged",
            )
        if plan_hash != self.plan.plan_hash:
            raise DataError(
                "The upgrade plan named is not the one shown now; read /api/upgrade again and "
                "acknowledge the plan it shows.",
                code="upgrade.plan_changed",
            )
        if self.plan.refusal is not None:
            raise DataError(self.plan.refusal, code="upgrade.backup_space")
        self.state = "RUNNING"

    def _backups(
        self, clocks: Mapping[Path, Callable[[], datetime]]
    ) -> Callable[..., dict[str, Any]]:
        """Each named backup, written when the plan has none yet and stamped by its own workspace's
        clock; the machine's last, so the generation holds the head the run starts from."""
        assert self.plan is not None
        kept: list[WorkspaceBackups] = []
        machine: dict[str, Any] = {}
        for row in self.plan.backups:
            if row["kind"] == "machine":
                machine = row
                continue
            workspace = Path(row["workspace"])
            backups = WorkspaceBackups(
                workspace,
                workspace_id=str(named_workspace_id(workspace)),
                root=Path(row["repository"]),
                clock=clocks.get(workspace, utc_now),
            )
            if row["generation"] is None:
                backups.create(reason="REQUEST")
            kept.append(backups)
        self.log.flush()  # the generation holds every event the run starts from
        generation = (
            Path(machine["generation"])
            if machine["generation"] is not None
            else backup_data_root(self.root, Path(machine["repository"]))
        )
        return partial(
            verify_upgrade_backups, machine_generation=generation, workspace_backups=tuple(kept)
        )

    def view(self) -> dict[str, object]:
        """The plan and progress /api/upgrade answers, in the upgrade overview's form: the
        acknowledgement it offers carries the plan hash as its `upgrade_set_hash`."""
        assert self.plan is not None
        done, failed, upgrade_seconds = [], None, None
        for (attrs,) in self.log.read(
            "SELECT attrs FROM event WHERE type = ? AND subject_id = ? ORDER BY seq",
            (PROGRESS, self.plan.subject),
        ):
            event = json.loads(attrs)
            if event["kind"] == "family_done":
                done.append(event["family"])
            elif event["kind"] == "family_failed":
                failed = event["family"]
            elif event["kind"] == "completed":
                upgrade_seconds = event.get("upgrade_seconds")
        pending = self.state in {"PENDING", "ENDED"}
        return {
            "status": "UPGRADE_OVERVIEW",
            "installed": {"set_hash": self.plan.plan_hash, "identities": {}},
            "acknowledged": None,
            "moved": [],
            "show": pending,
            "counts": {},
            "studies": [],
            "reviews": [],
            "tasks": [],
            "first_start": {
                "state": self.state,
                "subject": self.plan.subject,
                "workspaces": [str(path) for path in self.plan.workspaces],
                "families": list(self.plan.families),
                "families_done": done,
                "family_failed": failed,
                "upgrade_seconds": upgrade_seconds,
                "backups": list(self.plan.backups),
                "refusal": self.failure or self.plan.refusal,
                **self._told(),
            },
            "next_requests": (
                {
                    "acknowledge": {
                        "operation": "UPGRADE_ACKNOWLEDGE",
                        "upgrade_set_hash": self.plan.plan_hash,
                    }
                }
                if pending and (self.plan.refusal is None or self.reads_again)
                else {}
            ),
        }
