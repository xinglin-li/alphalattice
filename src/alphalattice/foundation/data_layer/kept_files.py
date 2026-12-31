"""A workspace's named files kept on the log: each file's bytes in the array door, its name in a
`file.kept` event.

A store of files that moves here keeps every file byte for byte, under its name relative to the
workspace's folder: the body is the array door's packed array of those bytes (`arrays.keep_packed`,
held by the workspace, so storage governance keeps it as it keeps any array), and one `file.kept`
event per change names it. The event's subject is `<workspace_id>:<name>`; its newest event is the
file, and one whose digest is null is a removal. A store reads and writes its files through here
once its upgrade family has moved them; the files it wrote before stay where they are.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Collection, Mapping
from pathlib import Path
from typing import Any, Final, NamedTuple

import alphalattice.foundation.data_layer.arrays as arrays
from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.data_layer.array_uses import DOCUMENT
from alphalattice.foundation.data_layer.chain import canonical
from alphalattice.foundation.data_layer.log import HostLog

EVENT: Final = "file.kept"
SPEC: Final = {
    "work": False,
    "subject": "kept_file",
    "required": ["name", "digest"],
    "text": "none",
    "durable": True,
}
"""A kept file's change: its name and the digest of its new bytes, null when it is removed."""

type Read = Callable[[str, tuple[Any, ...]], list[Any]]


def subject(workspace_id: str, name: str) -> str:
    """The event subject of `workspace_id`'s file `name`."""
    return f"{workspace_id}:{name}"


def digest_of(read: Read, workspace_id: str, name: str) -> str | None:
    """The digest of the file's newest bytes, or None when it is not kept or was removed."""
    rows = read(
        "SELECT attrs FROM event WHERE type = ? AND subject_id = ? ORDER BY seq DESC LIMIT 1",
        (EVENT, subject(workspace_id, name)),
    )
    return json.loads(rows[0][0])["digest"] if rows else None


def read(root: Path, query: Read, workspace_id: str, name: str) -> bytes | None:
    """The file's bytes, proved against their digest by the door, or None when it is not kept: a
    kept file is a small document its reader decodes, and JSON decodes only bytes."""
    digest = digest_of(query, workspace_id, name)
    if digest is None:
        return None
    return arrays.read_packed(root, query, digest, packed_only=True).tobytes()


def document(root: Path, query: Read, digest: str) -> bytes | None:
    """The document its own digest names, proved, or None when the log never kept it: one that was
    let go is refused by what it was (`array_uses.let_go`)."""
    if arrays.profile(query, digest) is None:
        return None
    return arrays.read_packed(root, query, digest, packed_only=True).tobytes()


def names(query: Read, workspace_id: str, folder: str, *, by_write: bool = False) -> list[str]:
    """The names of the kept files directly in `folder`: sorted, or `by_write`, the one written
    last at the end."""
    inside = f"{folder.rstrip('/')}/"
    found = [
        name.removeprefix(inside)
        for name in _newest(query, workspace_id, inside)
        if "/" not in name.removeprefix(inside)
    ]
    return found if by_write else sorted(found)


def held(query: Read, workspace_id: str) -> dict[str, str]:
    """Every kept file of the workspace, by name: the digest of its newest bytes, in the order of
    their newest writes."""
    return _newest(query, workspace_id, "")


def bodies(
    root: Path, query: Read, workspace_id: str, folder: str
) -> tuple[tuple[str, str, str], ...]:
    """Each file kept under `folder`, however deep: its name, the digest of its newest bytes and
    the artifact that holds them, for a process that reads them where they lie."""
    found = []
    for name, digest in _newest(query, workspace_id, f"{folder}/").items():
        known = arrays.profile(query, digest)
        if known is not None and arrays.in_place(root, query, known["artifact_id"], digest):
            found.append((name, digest, str(known["artifact_id"])))
    return tuple(found)


def known(query: Read, workspace_id: str) -> set[str]:
    """The names the log has any event for under the workspace, removed ones included."""
    prefix = subject(workspace_id, "")
    rows = query(
        "SELECT DISTINCT subject_id FROM event WHERE type = ? AND subject_id >= ?"
        " AND subject_id < ?",
        (EVENT, prefix, prefix + "￿"),
    )
    return {str(row[0]).removeprefix(prefix) for row in rows}


def _newest(query: Read, workspace_id: str, inside: str) -> dict[str, str]:
    """The workspace's kept files whose names start with `inside`: each one's newest digest, in
    the order of their newest writes."""
    prefix = subject(workspace_id, "")
    newest: dict[str, str | None] = {}
    for found, attrs in query(
        "SELECT subject_id, attrs FROM event WHERE type = ? AND subject_id >= ?"
        " AND subject_id < ? ORDER BY seq",
        (EVENT, prefix + inside, prefix + inside + "\uffff"),
    ):
        name = str(found).removeprefix(prefix)
        newest.pop(name, None)  # a later write moves it to the end
        newest[name] = json.loads(attrs)["digest"]
    return {name: digest for name, digest in newest.items() if digest is not None}


def keep(
    root: Path,
    log: HostLog,
    workspace_id: str,
    name: str,
    data: bytes | memoryview,
    *,
    durable: bool = True,
    rewrite: bool = False,
    also: Collection[str] = (),
) -> str:
    """Keep `data` as the file `name`, and under each name in `also`: its body once per digest and
    the events that name it in one unit of the log, no event where a name's newest already is these
    bytes. Returns the digest. Not `durable`, the caller flushes; `rewrite` records the events even
    then, so this write is the file's newest (a move that keeps a store's write order)."""

    def named(digest: str) -> None:
        for one in (name, *also):
            index(log, workspace_id, one, digest, rewrite=rewrite)

    kept: str = arrays.keep_packed(
        root, log, data, use=DOCUMENT, workspace=workspace_id, durable=durable, named=named
    )
    return kept


def adopt(log: HostLog, workspace_id: str, names: Collection[str], digest: str) -> None:
    """Give a body the log keeps already, which nobody may hold yet, these names in the workspace,
    which holds it from then on. The caller's unit makes them one."""
    known = arrays.profile(log.read, digest)
    if known is None or known["body_state"] != "present":
        raise DataError(f"the document {digest} is not kept", code="data_layer.kept_file_missing")
    arrays._hold(log, known["artifact_id"], workspace_id)
    for name in names:
        index(log, workspace_id, name, digest)


def keep_set(
    root: Path, log: HostLog, workspace_id: str, files: Mapping[str, bytes | memoryview]
) -> None:
    """Keep several files as one change: every body first, then all their names in one unit of the
    log, so a reader finds each of them or none."""
    digests = {
        name: arrays.keep_packed(root, log, data, use=DOCUMENT, workspace=workspace_id)
        for name, data in files.items()
    }
    with log.unit():
        for name, digest in digests.items():
            index(log, workspace_id, name, digest)


def index(
    log: HostLog, workspace_id: str, name: str, digest: str, *, rewrite: bool = False
) -> None:
    """Name the kept body `digest` as the file `name`, unless its newest event already does and
    this is no `rewrite`."""
    if rewrite or digest_of(log.read, workspace_id, name) != digest:
        _register(log)
        log.record(
            EVENT,
            ("kept_file", subject(workspace_id, name)),
            {"name": name, "digest": digest},
            workspace=workspace_id,
            node="host",
        )


CARRIED: Final = "kept-files.json"
"""A copy's carried index of its kept files, beside the arrays it carries (`arrays.CARRIED`): a
list of `[name, digest]` in the order of their newest writes."""


def remove(log: HostLog, workspace_id: str, name: str) -> None:
    """Remove the file `name`; its earlier bodies stay the array door's, as every array does."""
    if digest_of(log.read, workspace_id, name) is not None:
        _register(log)
        log.record(
            EVENT,
            ("kept_file", subject(workspace_id, name)),
            {"name": name, "digest": None},
            workspace=workspace_id,
            node="host",
        )


class Alone(NamedTuple):
    """What a folder of kept files holds that nothing else does."""

    names: tuple[str, ...]
    """The files kept there now."""
    bodies: dict[str, tuple[str, int]]
    """Each stored body one of its files has or had, and nothing outside the folder holds: its
    digest and its bytes, by artifact."""


def alone(query: Read, workspace_id: str, inside: str) -> Alone:
    """What forgetting the workspace's kept files under `inside` would take. A workspace holds a
    kept file's body while one of its files still is that body, so one that forgot the file since
    holds it no more; every other root holds as `live_ref` says."""
    prefix = subject(workspace_id, "")
    folder = f"{inside.rstrip('/')}/"
    newest: dict[str, str | None] = {}
    had: dict[str, None] = {}
    for found, attrs in query(
        "SELECT subject_id, attrs FROM event WHERE type = ? AND subject_id >= ?"
        " AND subject_id < ? ORDER BY seq",
        (EVENT, prefix + folder, prefix + folder + "\uffff"),
    ):
        digest = json.loads(attrs)["digest"]
        newest[str(found).removeprefix(prefix)] = digest
        if digest is not None:
            had[digest] = None
    standing: dict[str, set[str]] = {}

    def holds(root: str, digest: str) -> bool:
        if root not in standing:
            files = held(query, root).items()
            standing[root] = {
                one for name, one in files if root != workspace_id or not name.startswith(folder)
            }
        return digest in standing[root] or not _named(query, root, digest)

    bodies = {}
    for digest in had:
        for artifact, size in query(
            "SELECT artifact_id, size_bytes FROM artifact WHERE content_digest = ?"
            " AND body_state = 'present' AND json_extract(shape, '$.kind') = ?",
            (digest, arrays.PACKED),
        ):
            roots = query(
                "SELECT root_kind, root_id FROM live_ref WHERE artifact_id = ?", (artifact,)
            )
            if not any(kind != "workspace" or holds(str(root), digest) for kind, root in roots):
                bodies[str(artifact)] = digest, int(size)
    return Alone(tuple(name for name, one in newest.items() if one is not None), bodies)


def _named(query: Read, workspace_id: str, digest: str) -> bool:
    """Whether one of the workspace's kept files ever was this body: a hold on one that never was
    is another owner's."""
    prefix = subject(workspace_id, "")
    return bool(
        query(
            "SELECT 1 FROM event WHERE type = ? AND subject_id >= ? AND subject_id < ?"
            " AND json_extract(attrs, '$.digest') = ? LIMIT 1",
            (EVENT, prefix, prefix + "\uffff", digest),
        )
    )


def forget(log: HostLog, workspace_id: str, inside: str) -> tuple[str, ...]:
    """Remove every kept file under `inside` and collect what `alone` finds, in one unit, each
    body queued for its deletion. Returns the bodies' artifacts; a second time finds none."""
    with log.unit():
        found = alone(log.read, workspace_id, inside)
        for name in found.names:
            remove(log, workspace_id, name)
        log.record_set(
            [("artifact.collected", ("artifact", one), {}, None) for one in found.bodies]
        )
        log.queue_deletions([(f"blobs/{one}", "blob") for one in found.bodies], "forgotten")
    log.flush()
    return tuple(found.bodies)


def _register(log: HostLog) -> None:
    """Admit the event type through definition.registered, as the upgrade's progress is: the
    upgrade keeps files before the Host records."""
    if log.read(
        "SELECT 1 FROM definition WHERE family = 'event_type' AND name = ? AND version = 1",
        (EVENT,),
    ):
        return
    definition = {"family": "event_type", "name": EVENT, "version": 1}
    text = {**definition, "status": "standard", "spec": SPEC, "text": "A workspace's file changed."}
    log.record(
        "definition.registered",
        ("definition", f"event_type/{EVENT}"),
        definition,
        text=canonical(text).decode(),
        node="host",
    )
