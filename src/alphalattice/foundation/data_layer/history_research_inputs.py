"""Keep and carry the research-input bindings a workspace holds."""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import replace
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any

from alphalattice.control.workspace_runtime.paths import resolve_confined
from alphalattice.foundation.data_layer.history_carried_results import carry_panel_parts
from alphalattice.foundation.data_layer.history_runtime import (
    _held_log,
    _once,
    _open,
    _query,
    held,
    holding,
    log_reader,
    open_first,
    workspace_folder_key,
)
from alphalattice.foundation.data_layer.log import read_committed_log
from alphalattice.foundation.data_layer.root import (
    data_root,
)
from alphalattice.kernel.identity import Sealed, blake3_filename

if TYPE_CHECKING:
    from alphalattice.foundation.data_layer.inputs import FrozenInput, InputPath


def research_input_root(binding_hash: str, workspace: Path) -> InputPath:
    """The `research-inputs/` folder the door reads a binding from for `workspace`: its kept view
    on this data root (data_layer.inputs). A binding this root does not keep is refused by name:
    no read falls back to another store. A workspace the log does not know shares the view `-`,
    as it has no selection; either reads the door its folder carries where its own does not keep
    the binding."""
    import alphalattice.foundation.data_layer.inputs as inputs  # lazy: BLAKE3

    with log_reader() as (root, read):
        holder = _workspace_id(read, workspace) or "-"
        return inputs.view(root, read, binding_hash, holder, door=workspace / inputs.DOOR)


def research_input_source(binding_hash: str, workspace: Path) -> InputPath:
    """Open the source workspace of the exact kept research input."""
    from alphalattice.foundation.data_layer.inputs import InputPath  # lazy: BLAKE3

    root = research_input_root(binding_hash, workspace)
    place = resolve_confined(root, f"{blake3_filename(binding_hash)}/source")
    return InputPath.of(place, root.frozen)


def frozen_input(binding_hash: str, holder: Path) -> FrozenInput:
    """A research input as its kept documents say it is, for a reader who has only its place's
    name: `holder` is the folder above its `research-inputs/`, a workspace's own or the one a view
    of it stands in, on the data root or behind the door that view was made through."""
    import alphalattice.foundation.data_layer.inputs as inputs  # lazy: BLAKE3

    with log_reader() as (root, read):
        if holder.parent.name == inputs.VIEWS.parts[0]:
            store = holder.parent.parent
            door = store if store.name == inputs.DOOR.name else None
            return inputs.frozen(root, read, binding_hash, holder.name, door=door)
        known = _workspace_id(read, holder)
        found = inputs.frozen(root, read, binding_hash, known, door=holder / inputs.DOOR)
        return found if found.home is not None else replace(found, home=holder)


def research_input_kept(binding_hash: str, workspace: Path | None = None) -> bool:
    """Whether this data root keeps the binding where `workspace` reads it (data_layer.inputs):
    its own door, for a workspace on another volume that keeps it there, else the data root."""
    import alphalattice.foundation.data_layer.inputs as inputs  # lazy: BLAKE3

    with log_reader() as (root, read):
        holder = _workspace_id(read, workspace) if workspace is not None else None
        door = workspace / inputs.DOOR if workspace is not None else None
        return inputs.kept(root, read, binding_hash, holder, door=door)


def research_input_manifest_held(binding_hash: str, payload: bytes) -> bool:
    """Whether the bytes are the binding document kept by the input door."""
    import alphalattice.foundation.data_layer.inputs as inputs  # lazy: BLAKE3

    with log_reader() as (root, read):
        return inputs.manifest_held(root, read, binding_hash, payload)


def keep_research_input(
    binding_hash: str,
    files: Iterable[tuple[str, Path]],
    *,
    sealed_files: Mapping[Path, Sealed] | None = None,
    documents: Collection[str] = (),
) -> None:
    """Keep a bound input's files at their paths under `research-inputs/`, and those `documents`
    names by their digests alone, through the Host's log (data_layer.inputs.keep_binding), held
    by the Host's workspace."""
    import alphalattice.foundation.data_layer.inputs as inputs  # lazy: BLAKE3

    open_first()
    with _once:
        with _held_log() as found:
            current = found
        log, workspace, root = current if current is not None else (held(), None, data_root())
        inputs.keep_binding(
            root,
            log,
            binding_hash,
            files,
            workspace=workspace,
            legacy_panel_path=partial(_legacy_panel_path, root, log.read),
            sealed_files=sealed_files,
            documents=documents,
        )


def hold_research_input(binding_hash: str) -> None:
    """The Host's workspace's hold on a binding this root already keeps (data_layer.inputs), once,
    so a second workspace that binds it keeps it too; nothing while no workspace is open."""
    import alphalattice.foundation.data_layer.inputs as inputs  # lazy: BLAKE3

    with _once:
        with _held_log() as found:
            current = found
        if current is None or current[1] is None:
            return
        log, workspace, root = current
        inputs.hold(
            root,
            log,
            binding_hash,
            workspace,
            legacy_panel_path=partial(_legacy_panel_path, root, log.read),
        )
        log.flush()


def carry_research_inputs(workspace: Path, copy: Path, *, root: Path | None = None) -> int:
    """Carry the workspace's bindings and the Panel bodies they name from the supplied Data root.

    The target Host admits the parts before the bindings that hold them. Returns the number of
    bindings carried.
    """
    import alphalattice.foundation.data_layer.inputs as inputs  # lazy: BLAKE3

    where = data_root() if root is None else root

    def carried(read: Callable[..., Any]) -> tuple[int, tuple[str, ...]]:
        holder = _workspace_id(read, workspace)
        if holder is None:
            return 0, ()
        artifacts = inputs.carried_panel_artifacts(read, holder)
        count = inputs.carry(
            read,
            where,
            holder,
            copy,
            legacy_panel_path=partial(_legacy_panel_path, where, read),
        )
        return count, artifacts

    log = holding()
    if log is not None and Path(_open["root"]) == Path(where):
        count, artifacts = carried(log.read)
    elif (where / "machine" / "log.sqlite").is_file():
        with read_committed_log(where) as con:
            count, artifacts = carried(_query(con))
    else:
        return 0
    carry_panel_parts(where, workspace, copy, artifacts)
    return count


def _legacy_panel_path(
    root: Path,
    read: Callable[..., Any],
    binding: str,
    source: str,
    proof: tuple[str, str, str, None],
) -> Path:
    """Resolve the verified body when a binding first holds it or carries it."""
    import alphalattice.foundation.data_layer.panel_storage as panels  # lazy: legacy Panel proof

    return panels.open_legacy_input_part(root, read, binding, source, proof).path


def _workspace_id(read: Callable[..., Any], workspace: Path) -> str | None:
    """The active workspace the log records at `workspace`'s folder: a Windows extended spelling
    (as a bind's file I/O names it) is read as the ordinary one the log records."""
    rows = read(
        "SELECT workspace_id FROM workspace WHERE folder = ? AND status = 'active'",
        (workspace_folder_key(workspace),),
    )
    return str(rows[0][0]) if rows else None
