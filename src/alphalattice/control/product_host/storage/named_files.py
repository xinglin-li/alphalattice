"""The files a workspace's manifest names, and those each of them names in turn: what stands in
their places when the workspace opens.

They are followed from the manifest itself, by the one name every contract gives a file's place, a
field ending in `relative_path`. No list of folders is kept here, so what a later manifest names is
found the day it is named."""

from __future__ import annotations

import json
from collections.abc import Collection, Iterator
from pathlib import Path
from typing import Any, Final, NamedTuple

from alphalattice.capabilities.domain_contracts.domain.errors import WorkspaceSecurityError
from alphalattice.capabilities.domain_contracts.project_layout import (
    RESEARCH_WORKSPACE_MANIFEST_NAME,
)
from alphalattice.control.workspace_runtime.paths import resolve_confined
from alphalattice.control.workspace_runtime.verified_facts import verified_file_digest

PLACE: Final = "relative_path"
"""How the name of a field that holds a file's place in the workspace ends."""


class Named(NamedTuple):
    """A place the manifest names, or a file it names does."""

    path: str
    digest: str | None
    """The file's digest, where the one that names it gives one."""
    opened: bool
    """Whether a start opens it: a retired strategy's file is no longer installed."""


def named_files(workspace: Path) -> Iterator[Named]:
    """Each place once, from the manifest down; a file that is not there names nothing more."""
    seen: set[str] = set()
    todo = [Named(RESEARCH_WORKSPACE_MANIFEST_NAME, None, opened=True)]
    while todo:
        by = todo.pop()
        for one in _in(_read(place(workspace, by.path)), opened=by.opened):
            if one.path not in seen:
                seen.add(one.path)
                todo.append(one)
                yield one


def unproved(workspace: Path, *, apart: Collection[str] = ()) -> list[str]:
    """The files a start opens that do not stand in the workspace as they are named, by place;
    those `apart` are told of elsewhere."""
    return sorted(
        one.path
        for one in named_files(workspace)
        if one.opened and one.path not in apart and not _stands(workspace, one)
    )


def place(workspace: Path, named: str) -> Path | None:
    """Where a name stands; None for one that leads out of the workspace."""
    try:
        return resolve_confined(workspace, named, reject_existing_hardlink=False)
    except (WorkspaceSecurityError, ValueError):
        return None


def _stands(workspace: Path, one: Named) -> bool:
    path = place(workspace, one.path)
    if path is None or one.digest is None:
        return path is not None and path.exists()
    return path.is_file() and verified_file_digest(path) == one.digest


def _read(path: Path | None) -> Any:
    """What a file says, if it is a document at all."""
    if path is None or path.suffix != ".json" or not path.is_file():
        return None
    try:
        return json.loads(path.read_bytes())
    except ValueError:  # a damaged one names nothing more, and its own digest tells
        return None


def _in(said: Any, *, opened: bool) -> Iterator[Named]:
    if isinstance(said, list):
        for one in said:
            yield from _in(one, opened=opened)
    if isinstance(said, dict):
        opened = opened and said.get("status") != "RETIRED"
        for name, value in said.items():
            if isinstance(value, str) and name.endswith(PLACE):
                yield Named(value, said.get("file_digest"), opened)
            else:
                yield from _in(value, opened=opened)
