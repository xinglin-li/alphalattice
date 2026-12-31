"""The folder a workspace's goals stood in before 0.3.4, written as those releases wrote it, and
its move to the log."""

from __future__ import annotations

import json
import shutil
from collections.abc import Mapping
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

from alphalattice.control.product_host.publication.goals import GoalStore
from alphalattice.control.product_host.upgrades import goals_move
from alphalattice.foundation.data_layer.goal_files import FOLDER, GoalFolder
from alphalattice.foundation.data_layer.history_runtime import held
from alphalattice.foundation.data_layer.root import data_root
from alphalattice.foundation.data_layer.store_move import Moving
from alphalattice.interface.local_application.goals import Goal
from alphalattice.kernel.identity import blake3_filename


class OldGoals:
    """One workspace's folder and the files each thing was one of."""

    def __init__(self, artifacts: Path) -> None:
        """Begin the folder below a workspace's artifacts."""
        self.root = artifacts / FOLDER

    @property
    def folder(self) -> GoalFolder:
        """What reads it."""
        return GoalFolder(self.root)

    def _write(self, said: object, *place: str) -> None:
        path = self.root.joinpath(*place[:-1], f"{place[-1]}.json")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(json.dumps(said, sort_keys=True).encode())

    def revise(self, goal: Goal) -> Goal:
        """A goal's next revision, by its own bytes, and its head."""
        body = json.dumps(goal.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
        path = self.root / "revisions" / f"{blake3_filename(goal.goal_hash)}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body.encode())
        self._write({"goal_hash": goal.goal_hash}, "heads", str(goal.goal_id))
        return goal

    def declare(self, key: str, goal_id: object) -> None:
        """The index of a goal by what it was declared to be, and by whom."""
        self._write({"goal_id": str(goal_id)}, "declarations", "v1", blake3_filename(key))

    def bind(self, vendor: str, session: str, goal_id: object) -> None:
        """The goal a session last took."""
        self._write({"goal_id": str(goal_id)}, "sessions", vendor, session)

    def enter(self, ledger: object, *entries: Mapping[str, object]) -> None:
        """What was asked, done and said under a goal, or under a Task no goal owns, in order."""
        for place, entry in enumerate(entries):
            self._write(entry, "attribution", str(ledger), f"{place:08d}")

    def file(self, key: str, said: Mapping[str, object]) -> None:
        """What an outside receipt was answered."""
        self._write(said, "events", blake3_filename(key))

    def place(self, task: object, said: Mapping[str, object]) -> None:
        """An update's committee or a review's thread: its goal, its seed, how it is reached."""
        self._write(said, "committees", str(task))

    def relay(self, key: str, said: Mapping[str, object]) -> None:
        """A person's yes an agent passed on, used once."""
        self._write(said, "relays", blake3_filename(key))


def moving(workspace: Path, workspace_id: str = "w", *, tried: bool = False) -> Moving:
    """The move of this workspace's folder, its files read and proved against their events."""
    port = SimpleNamespace(log=held(), root=data_root(), in_block=tried)
    folder = workspace / "moved"
    folder.mkdir(exist_ok=True)
    move = Moving(workspace_id, folder, lambda: port, lambda: nullcontext(None), None, workspace)
    family = goals_move.moved_family()
    family.carry(move)
    for was, now in family.proof(move):
        assert was == now
    return move


def on_the_log(workspace: Path, workspace_id: str = "w") -> GoalStore:
    """The workspace's goals once the folder is on the log and gone."""
    goals_move.moved_family().take(moving(workspace, workspace_id))
    held().flush()
    shutil.rmtree(workspace / goals_move.HOME)
    return GoalStore(workspace / "artifacts", workspace_id)
