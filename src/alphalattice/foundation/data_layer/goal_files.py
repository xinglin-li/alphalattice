"""The goals of a workspace as releases before 0.3.4 kept them: a folder with a file for each thing.

The upgrade reads it once and brings it to the log. Until then the few reads that look into a
workspace no Host of this release has opened find its goals here, and so do those of a kept run.
Nothing writes it.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any, Final, NamedTuple, Self

from alphalattice.foundation.data_layer.goal_record import Revision
from alphalattice.kernel.identity import blake3_filename, blake3_from_filename

FOLDER: Final = Path("product-host") / "goals"
"""Its place below a workspace's artifacts."""


def _named(folder: Path) -> list[Path]:
    """The JSON files of a folder by name; none of one that is not there. A folder that cannot be
    read is refused, never taken for an empty one."""
    found = folder.iterdir() if folder.is_dir() else ()
    return sorted(path for path in found if path.suffix == ".json")


class GoalFile(NamedTuple):
    """One file of the folder: what it is named by, and its bytes as text."""

    name: str
    text: str


class GoalFolder:
    """One workspace's folder, read as it stands."""

    def __init__(self, root: Path) -> None:
        """Read the folder at `root`."""
        self.root = root

    @classmethod
    def standing(cls, artifacts: Path) -> Self | None:
        """The folder of a workspace that still has one."""
        root = artifacts / FOLDER
        return cls(root) if root.is_dir() else None

    def files(self, *below: str) -> Iterator[GoalFile]:
        """The files of one kind by name; none where the folder never had one."""
        for path in _named(self.root.joinpath(*below)):
            name = blake3_from_filename(path.stem) or path.stem
            yield GoalFile(name, path.read_bytes().decode())

    def folders(self, kind: str) -> tuple[str, ...]:
        """The folders of one kind, by name."""
        folder = self.root / kind
        return tuple(sorted(p.name for p in folder.iterdir())) if folder.is_dir() else ()

    def goals(self) -> tuple[str, ...]:
        """Every goal, by its id."""
        return tuple(path.stem for path in _named(self.root / "heads"))

    def head(self, goal_id: str) -> Revision | None:
        """A goal's last revision."""
        path = self.root / "heads" / f"{goal_id}.json"
        if not path.is_file():
            return None
        try:
            goal_hash = json.loads(path.read_bytes())["goal_hash"]
        except (KeyError, TypeError, ValueError) as error:
            raise ValueError("goal.head_invalid") from error
        return self.revision(goal_hash)

    def revision(self, goal_hash: str) -> Revision | None:
        """The revision of this hash."""
        path = self.root / "revisions" / f"{blake3_filename(goal_hash)}.json"
        if not path.is_file():
            return None
        text = path.read_bytes().decode()
        try:
            said = json.loads(text)
            return Revision(said["goal_id"], goal_hash, said["workspace_id"], text)
        except (KeyError, TypeError, ValueError) as error:
            raise ValueError("goal.head_invalid") from error

    def entries(self, ledger: str) -> list[Any]:
        """What was recorded under a goal or a Task, oldest first."""
        return [json.loads(one.text) for one in self.files("attribution", ledger)]


__all__ = ["FOLDER", "GoalFile", "GoalFolder"]
