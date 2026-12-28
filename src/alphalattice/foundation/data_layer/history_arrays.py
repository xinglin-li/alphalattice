"""Keep and read arrays through the Host's array door."""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping
from pathlib import Path
from typing import Any

from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.data_layer.array_uses import (
    LetGo,
    bodies_let_go,
    by_use,
    ended_since,
    held_for,
    let_go,
    name_earlier,
    release,
    unnamed,
)
from alphalattice.foundation.data_layer.history_runtime import (
    _array_reader,
    _held_log,
    held,
    kept_file_workspace,
)
from alphalattice.foundation.data_layer.log import HostLog
from alphalattice.foundation.data_layer.root import (
    data_root,
)


def keep_array(
    columns: Mapping[str, Any] | None = None,
    *,
    use: str,
    packed: bytes | memoryview | None = None,
    durable: bool = True,
    require_workspace: bool = False,
) -> str:
    """Keep one array through the door (`arrays`) for one use (`array_uses.USES`) and return the
    digest a document cites: in a Host, on its log and held by its workspace; in another process,
    on the log it holds (`held`), held by none. `durable=False` leaves its profile in the log's
    batch for the caller to commit (`flush`) before it writes anything citing the digest."""
    import alphalattice.foundation.data_layer.arrays as arrays  # lazy: numpy, BLAKE3 and Parquet

    with _held_log() as found:
        current = found
    log, workspace, root = current if current is not None else (held(), None, data_root())
    if require_workspace and workspace is None:
        raise DataError(
            "Open the workspace before citing an array held at the data root.",
            code="data_layer.array_workspace_required",
        )
    if packed is not None:
        return arrays.keep_packed(root, log, packed, use=use, workspace=workspace, durable=durable)
    assert columns is not None
    return arrays.keep(root, log, columns, use=use, workspace=workspace, durable=durable)


def read_array(content_digest: str, *, packed: bool = False) -> Any:
    """The array a digest names, checked against its profile and proved: its flat columns, or its
    C-order bytes with `packed`; from any process."""
    import alphalattice.foundation.data_layer.arrays as arrays  # lazy: numpy, BLAKE3 and Parquet

    with _array_reader() as (root, read):
        return (arrays.read_packed if packed else arrays.read_columns)(root, read, content_digest)


def array_profile(content_digest: str) -> dict[str, Any] | None:
    """The profile of the array a digest names (its kind, shape and dtypes, its artifact_id and
    body state); None when the door holds none."""
    import alphalattice.foundation.data_layer.arrays as arrays  # lazy: numpy, BLAKE3 and Parquet

    with _array_reader() as (_root, read):
        return arrays.profile(read, content_digest)


def array_let_go(content_digest: str) -> bool:
    """Whether the body a digest names was let go by the store."""
    known = array_profile(content_digest)
    return known is not None and known["body_state"] == "collected"


def arrays_by_use() -> list[dict[str, Any]]:
    """The data root's arrays by what they are kept for (`array_uses.by_use`)."""
    with _array_reader() as (_root, read):
        return by_use(read)


def let_go_arrays(folder: Path) -> list[LetGo]:
    """The bodies the workspace at `folder` held that were let go (`array_uses.bodies_let_go`)."""
    workspace = kept_file_workspace(folder)
    with _array_reader() as (_root, read):
        return [] if workspace is None else bodies_let_go(read, workspace)


def unnamed_arrays() -> list[str]:
    """The digests of the open workspace's arrays whose use neither a write nor the log tells: a
    document citing one does."""
    log, workspace = _open_workspace()
    if log is None or workspace is None:
        return []
    return [digest for digest, (_, use) in unnamed(log.read, workspace).items() if use is None]


def name_earlier_arrays(cited: Mapping[str, str]) -> int:
    """Name what the open workspace's arrays of an earlier version are kept for, once
    (`array_uses.name_earlier`); how many were named."""
    log, workspace = _open_workspace()
    return 0 if log is None or workspace is None else name_earlier(log, workspace, cited)


def arrays_held_for(use: str) -> list[str]:
    """The digests of the arrays the open workspace holds for one work (`array_uses.held_for`)."""
    log, workspace = _open_workspace()
    return [] if log is None or workspace is None else [*held_for(log.read, workspace, use)]


def work_ended_since(use: str, tasks: Collection[str]) -> bool:
    """Whether one of `tasks` ended after an array the open workspace holds for one work was named
    (`array_uses.ended_since`)."""
    log, workspace = _open_workspace()
    if log is None or workspace is None or not tasks:
        return False
    return ended_since(log.read, workspace, use, tasks)


def hold_array(content_digest: str) -> bool:
    """Take the open workspace's reference to an array before reading it for one work; False where
    its body was let go, so its reader makes it again."""
    import alphalattice.foundation.data_layer.arrays as arrays  # lazy: numpy, BLAKE3 and Parquet

    log, workspace = _open_workspace()
    if log is None:
        return not array_let_go(content_digest)
    with log.unit():
        known = arrays.profile(log.read, content_digest)
        if known is not None and known["body_state"] == "collected":
            return False
        if known is not None:
            arrays._hold(log, known["artifact_id"], workspace)
    return True


def release_arrays(use: str, digests: Collection[str], reason: str) -> int:
    """End the open workspace's reference to arrays whose work has ended (`array_uses.release`)."""
    log, workspace = _open_workspace()
    if log is None or workspace is None or not digests:
        return 0
    return release(log, workspace, use, digests, reason)


def _open_workspace() -> tuple[HostLog | None, str | None]:
    with _held_log() as found:
        return (None, None) if found is None else found[:2]


def array_body_path(content_digest: str) -> Path:
    """The array owner's body path for a sealed-source cache; read through the door."""
    import alphalattice.foundation.data_layer.arrays as arrays  # lazy: numpy, BLAKE3 and Parquet

    with _array_reader() as (root, read):
        known = arrays.profile(read, content_digest)
        if known is not None and known["body_state"] == "collected":
            raise let_go(read, known["artifact_id"], content_digest)
        if known is None or known["body_state"] != "present":
            raise DataError(f"no array is named {content_digest}", code="data_layer.array_missing")
        arrays.in_place(root, read, known["artifact_id"], content_digest)
        return root / "blobs" / known["artifact_id"]


def array_held_by(content_hash: str, workspace: str | None) -> bool:
    """Whether an array is present and, when named, held by this workspace."""
    import alphalattice.foundation.data_layer.arrays as arrays  # lazy: numpy, BLAKE3 and Parquet

    with _array_reader() as (_root, read):
        profile = arrays.profile(read, content_hash)
        if profile is None or profile["body_state"] != "present":
            return False
        return workspace is None or bool(
            read(
                "SELECT 1 FROM live_ref WHERE artifact_id = ? AND root_kind = 'workspace'"
                " AND root_id = ?",
                (profile["artifact_id"], workspace),
            )
        )


def arrays_lacking(digests: Iterable[str]) -> list[str]:
    """The digests the door holds no array for, in one read of the log."""
    import alphalattice.foundation.data_layer.arrays as arrays  # lazy: numpy, BLAKE3 and Parquet

    with _array_reader() as (_root, read):
        return [digest for digest in digests if arrays.profile(read, digest) is None]
