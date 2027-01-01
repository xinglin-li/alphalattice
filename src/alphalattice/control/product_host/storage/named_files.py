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

from alphalattice.capabilities.domain_contracts.domain.errors import (
    DomainValidationError,
    WorkspaceSecurityError,
)
from alphalattice.capabilities.domain_contracts.domain.serialization import strict_json_loads
from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.capabilities.domain_contracts.project_layout import (
    RESEARCH_WORKSPACE_MANIFEST_NAME,
)
from alphalattice.capabilities.domain_contracts.sealing import scoped_payload_digest
from alphalattice.control.product_host.composition.research_workspace import (
    read_research_workspace_manifest,
)
from alphalattice.control.workspace_runtime.paths import is_link_like, resolve_confined
from alphalattice.control.workspace_runtime.verified_facts import verified_file_digest
from alphalattice.kernel.files import resolved_path
from alphalattice.kernel.identity import blake3_from_filename

PLACE: Final = "relative_path"
"""How the name of a field that holds a file's place in the workspace ends."""
AUTHORITY: Final = "authority_relative_path"
"""The field that names a model's authority, beside its `authority_hash`."""


class Named(NamedTuple):
    """A place the manifest names, or a file it names does."""

    path: str
    digest: str | None
    """The file's digest, where the one that names it gives one."""
    authority: str | None
    """The identity a model's authority is named with, which its own reader judges."""
    opened: bool
    """Whether a start opens it: a retired strategy's file is no longer installed."""


def named_files(workspace: Path) -> Iterator[Named]:
    """Each name once, from the manifest down; a file that is not there names nothing more."""
    seen: set[Named] = set()
    todo = [Named(RESEARCH_WORKSPACE_MANIFEST_NAME, None, None, opened=True)]
    while todo:
        by = todo.pop()
        for one in _in(_read(place(workspace, by.path)), opened=by.opened):
            if one not in seen:
                seen.add(one)
                todo.append(one)
                yield one


def unproved(workspace: Path, *, apart: Collection[str] = ()) -> list[str]:
    """The files a start opens that do not stand in the workspace as they are named, by place: the
    manifest alone where its own reader does not accept it, since only then it names any other.
    Those `apart`, which nothing they are named with can judge, are told of elsewhere."""
    try:
        read_research_workspace_manifest(workspace)
    except (ValueError, OSError):
        return [RESEARCH_WORKSPACE_MANIFEST_NAME]
    return sorted(
        {
            one.path
            for one in named_files(workspace)
            if one.opened
            and (one.digest or one.authority or one.path not in apart)
            and not _stands(workspace, one)
        }
    )


def is_what_it_is_called(
    path: str, body: bytes | bytearray, digest: str, named: Named | None
) -> bool:
    """Whether the bytes captured of a file, with their digest, have the identity its name gives,
    and that what names it gives. One with another name too may be changed from there, so of those
    a backup takes only such a body: the product's own stores share it and never rewrite it. A
    record is called by the hash of what it says beside that hash, and says each thing once; any
    other body is called by its bytes'."""
    called = blake3_from_filename(Path(path).stem)
    if called is None or (
        named is not None
        and (named.digest not in {None, digest} or named.authority not in {None, called})
    ):
        return False
    if digest == called:
        return True
    try:
        said = strict_json_loads(bytes(body))
    except DomainValidationError:
        return False
    return isinstance(said, dict) and any(
        value == called
        and called
        == scoped_payload_digest(
            {one: rest for one, rest in said.items() if one != name},
            name,
            called,
            digest=canonical_hash,
        )
        for name, value in said.items()
    )


def leads_out(workspace: Path, path: Path) -> bool:
    """Whether a path is itself a link, or a Windows junction, to somewhere outside."""
    return is_link_like(path) and not resolved_path(path).is_relative_to(resolved_path(workspace))


def place(workspace: Path, named: str) -> Path | None:
    """Where a name stands; None for one that leads out of the workspace, by its path or as a
    file with another name elsewhere, unless it is an Alpha body the stores share."""
    try:
        return resolve_confined(workspace, named)
    except (WorkspaceSecurityError, ValueError):
        pass
    from alphalattice.investment.alpha_research.experiments import (  # lazy: adapters
        development_artifacts,
    )

    if not development_artifacts.AlphaDevelopmentArtifactStore.is_shared_lifecycle_json(
        Path(named)
    ):
        return None
    try:
        return resolve_confined(workspace, named, reject_existing_hardlink=False)
    except (WorkspaceSecurityError, ValueError):
        return None


def _stands(workspace: Path, one: Named) -> bool:
    path = place(workspace, one.path)
    if path is None or not path.exists():
        return False
    if one.authority is not None:
        return _accepted(path, one.authority)
    return one.digest is None or (path.is_file() and verified_file_digest(path) == one.digest)


def _accepted(path: Path, authority: str) -> bool:
    """Whether the reader a score has of its model's authority takes this one: the renewing one,
    or the frozen one of a folder that holds no other."""
    from alphalattice.investment.alpha_research.scores import (  # lazy: adapters
        frozen_inference,
        model_renewal,
    )

    renewing = path.is_file() or (path / "model-lifecycle-admission.json").exists()
    try:
        if renewing:
            model_renewal.read_lifecycle_admission(path, expected_hash=authority)
        else:
            frozen_inference.admit_frozen_inference(path, expected_hash=authority)
    except (ValueError, OSError):
        return False
    return True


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
                authority = said.get("authority_hash") if name == AUTHORITY else None
                yield Named(value, said.get("file_digest"), authority, opened)
            else:
                yield from _in(value, opened=opened)
