"""Whether a folder was made for one task and goes when that task is deleted.

Orca, Claude Code and Codex each give a task a folder of its own, a linked Git worktree or a folder
Orca marks. Prices stand in the data root, but a workspace's record, reports and strategy files
stand in its folder and would go with it.
"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path
from typing import Final

from alphalattice.interface.local_application.message_catalog import catalog_words

_ORCAS_MARK: Final = ".orca-task-folder.json"
"""The file Orca keeps in a plain folder it made for a task."""


def goes_with_its_task(folder: Path) -> dict[str, str] | None:
    """One sentence for the person, by language, where `folder` stands in a linked Git worktree or
    a folder Orca made for a task: what would go with it, and a lasting folder to use instead. None
    for any other folder. It may not exist yet."""
    at = folder.resolve()
    if (lasting := lasting_folder((at, *at.parents))) is None:
        return None
    words = catalog_words()["native_setup.folder_goes_with_its_task"]
    return {language: text.format(folder=lasting) for language, text in words.items()}


def lasting_folder(places: Iterable[Path]) -> Path | None:
    """What to use instead where one of `places`, a folder and those above it, was made for a task:
    the repository's own checkout, or a folder in the person's home where Git names none."""
    own = Path.home() / "alphalattice"
    for at in places:
        if (at / _ORCAS_MARK).is_file():
            return own
        if (pointer := at / ".git").is_file():  # a checkout of its own has a folder there
            git = at / pointer.read_text("utf-8", "replace").removeprefix("gitdir:").strip()
            if (shared := git / "commondir").is_file():  # a submodule's has none
                common = (git / shared.read_text("utf-8").strip()).resolve()
                return common.parent if common.name == ".git" else own
    return None


__all__ = ["goes_with_its_task", "lasting_folder"]
