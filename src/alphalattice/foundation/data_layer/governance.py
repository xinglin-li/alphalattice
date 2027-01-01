"""Storage governance on the log: the four authorities over what the data root keeps, in one place.

- **Live references** (`live_ref`): what holds an artifact's body, written only by the projection
  (project.py) from its root's own events. Today: the workspace that keeps it (`artifact.held`,
  or an artifact produced `held`: arrays and execution outcomes), released when a person has the
  workspace deleted (`delete_missing`), never by a missing folder, or once the work a body was
  made for has ended (`artifact.released`, array_uses.release); a person's pin. The book,
  kept-trial and publication roots are declared and projected; their emitters land with the rows
  that first put their
  objects on the log (a book's holdings with row 8a, a trial's keep with row 9a, a publication
  when its outputs go on the log); a Task holds nothing its workspace does not.
- **Pins**: a `pin` root, held by `artifact.pinned` and let go by `artifact.unpinned`, both
  durable and naming the pin (`pin_id`).
- **Retention windows**: UNHELD here, the age after which a body no live reference holds is
  collected (log.sql's rule); the catalog's KEEP_SNAPSHOTS and SETTLE_FILES (store.py).
- **Deletion and forgetting**: one collector, `StorePort.collect`, over every family in the data
  root: derived partitions no workspace roots, and artifact bodies no live reference holds past
  UNHELD (`unheld`). It records `artifact.collected` and queues the body in one log unit, and
  removes the body after, so a crash over-retains, never under-retains; the Host's start removes
  what the queue still names (store.remove_bodies). Forgetting is `record.forgotten`, which
  removes one event's text and never a text the log rebuilds from (project.MACHINE_TEXT).
- **Backup**: data_layer.backup copies the data root holding `COPYING`, which every collection
  holds too, so no body its snapshot names goes during the copy; a generation then holds its
  own copy of every body it names.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from stat import S_ISDIR
from typing import TYPE_CHECKING, Any, Final

from alphalattice.foundation.data_layer import private_store
from alphalattice.foundation.data_layer.project import UNCONFIRMED_DELETION

if TYPE_CHECKING:
    from alphalattice.foundation.data_layer.log import HostLog

UNHELD: Final = timedelta(days=7)
"""How long a body no live reference holds is kept after its production, or after the end of its
last reference where that is later: log.sql's rule, so a result a caller has not yet rooted
survives its producer's next steps, and one just let go its last reader."""
JUDGED: Final = timedelta(days=30)
"""How long a try's own hold on the tables it was judged on outlasts its verdict."""
TABLE: Final = "block_table"
"""The type of a table an agent's blocks made (data_layer.tables)."""
SCRIPT: Final = "script_text"
"""The type of a script's text and of what it printed (data_layer.scripts)."""
TABLES_CAP_BYTES: Final = 2_000_000_000
"""What all such tables that no pin holds may take together."""
REMOVED_GRACE: Final = timedelta(days=30)
"""How long a workspace is missing before the person is asked whether it may go. Until they say
so it keeps its live references and backups, however long its folder is away."""
COPYING: Final = threading.RLock()
"""Held by a backup while it copies the data root and by every collection: a collection waits
for the copy, and a copy for the collection. The Host is the one process that writes its data
root (the log's lock), so a lock in it is enough."""
BODY_HANDLES: Final = {"blob": ("blobs", "blob"), "table": ("results", "rows")}
"""Where a collected body outside the log waits in the deletion queue until it is gone, by the
artifact's storage: its handle's folder and the queue's kind. An inline body goes with its
`artifact.collected`."""

type Read = Callable[[str, tuple[Any, ...]], list[Any]]


def record_workspace_status(log: HostLog, workspace_id: str, status: str, **confirmed: str) -> None:
    """Record a workspace's folder lifecycle on its own event stream; a deletion names the plan
    the person confirmed (`plan_hash`)."""
    log.record(
        "workspace.status_changed",
        ("workspace", workspace_id),
        {"status": status, **confirmed},
        workspace=workspace_id,
    )


def folder_present(folder: str | None) -> bool | None:
    """Whether the recorded path names a directory, or None if its presence is unknown."""
    if folder is None:
        return False
    try:
        return S_ISDIR(Path(folder).stat().st_mode)
    except (FileNotFoundError, NotADirectoryError):
        return False
    except OSError:
        return None


def withdraw_deletions(log: HostLog) -> None:
    """Withdraw each deletion no person confirmed, before a collection reads what is held: the
    workspace stands missing since its folder went, holding again every body still kept
    (project._withdraw_deletion). It reads the log alone, so a start never waits for a folder."""
    with log.unit():
        for (workspace_id,) in log.read(
            f"SELECT w.workspace_id FROM workspace w WHERE {UNCONFIRMED_DELETION}"
            " ORDER BY w.workspace_id"
        ):
            record_workspace_status(log, workspace_id, "missing")


def reconcile_workspaces(log: HostLog, *, long_missing: bool = False) -> list[str]:
    """Reconcile folder presence and return the IDs first marked missing. An absent folder is only
    ever missing. The folders are read before the log's unit, since one on a share that is away
    answers only after seconds; a workspace that moved meanwhile waits for the next read. One
    missing past REMOVED_GRACE is read only where the person looks at storage (`long_missing`):
    the Host's start and idle time never wait again for a share that is gone for good."""
    withdraw_deletions(log)
    since = 0 if long_missing else log.clock() - REMOVED_GRACE // timedelta(microseconds=1)
    standing = (
        "SELECT w.workspace_id, w.folder, w.status FROM workspace w"
        " JOIN event e ON e.seq = w.status_seq WHERE w.status IN ('active', 'archived')"
        " OR w.status = 'missing' AND e.recorded_us >= ? ORDER BY w.workspace_id",
        (since,),
    )
    seen = [(row, folder_present(row[1])) for row in log.read(*standing)]
    gone: list[str] = []
    with log.unit():
        unmoved = set(log.read(*standing))
        for row, present in seen:
            workspace_id, _, status = row
            if present is None or row not in unmoved or present == (status != "missing"):
                continue
            record_workspace_status(log, workspace_id, "active" if present else "missing")
            if not present:
                gone.append(workspace_id)
    return gone


def missing_workspaces(log: HostLog) -> list[dict[str, Any]]:
    """The workspaces recorded missing for longer than REMOVED_GRACE, longest first: each one's id,
    name, when it went missing, last folder, how many results it holds, and the bytes of those no
    other root holds, which its deletion would release. The log alone is read: whether a folder is
    back is the caller's to settle, and `delete_missing` reads it after the person said yes."""
    before = log.clock() - REMOVED_GRACE // timedelta(microseconds=1)
    rows = log.read(
        "SELECT w.workspace_id, w.name, e.recorded_us, w.folder,"
        " (SELECT count(*) FROM live_ref r"
        " WHERE r.root_kind = 'workspace' AND r.root_id = w.workspace_id),"
        " (SELECT coalesce(sum(a.size_bytes), 0) FROM live_ref r JOIN artifact a"
        " ON a.artifact_id = r.artifact_id WHERE r.root_kind = 'workspace'"
        " AND r.root_id = w.workspace_id AND NOT EXISTS"
        " (SELECT 1 FROM live_ref o WHERE o.artifact_id = r.artifact_id"
        " AND (o.root_kind, o.root_id) <> (r.root_kind, r.root_id)))"
        " FROM workspace w JOIN event e ON e.seq = w.status_seq"
        " WHERE w.status = 'missing' AND e.recorded_us < ? ORDER BY e.recorded_us, w.workspace_id",
        (before,),
    )
    return [
        {
            "workspace_id": workspace_id,
            "name": name,
            "missing_since": _instant(since),
            "last_folder": folder,
            "results": results,
            "results_bytes": released,
        }
        for workspace_id, name, since, folder, results, released in rows
    ]


def kept_bytes(log: HostLog, workspace_id: str) -> int:
    """The bytes of the results a workspace holds here outside its folder, those another holds too
    among them: what a backup of it carries beside the folder's own."""
    ((held,),) = log.read(
        "SELECT coalesce(sum(size_bytes), 0) FROM artifact WHERE body_state = 'present'"
        " AND artifact_id IN (SELECT artifact_id FROM live_ref"
        " WHERE root_kind = 'workspace' AND root_id = ?)",
        (workspace_id,),
    )
    return int(held)


def delete_missing(log: HostLog, offered: dict[str, Any], plan_hash: str) -> bool:
    """Record a missing workspace deleted on the person's word, durably, before anything of it is
    collected. False when it is no longer what the person was `offered` (a row of
    `missing_workspaces`): found since, missing since another day, or holding other results, as
    when the last other holder of a shared one went; or when its folder is not confirmed absent.
    A deletion this plan already recorded stands."""
    workspace_id = offered["workspace_id"]
    with log.unit():
        if not log.read(
            "SELECT 1 FROM workspace w JOIN event e ON e.seq = w.status_seq"
            " WHERE w.workspace_id = ? AND w.status = 'deleted'"
            " AND json_extract(e.attrs, '$.plan_hash') = ?",
            (workspace_id, plan_hash),
        ):
            stands = any(offered.items() >= row.items() for row in missing_workspaces(log))
            if not stands or folder_present(offered["last_folder"]) is not False:
                return False
            record_workspace_status(log, workspace_id, "deleted", plan_hash=plan_hash)
    log.flush()
    private_store.forget(log._root, workspace_id)
    return True


def _instant(recorded_us: int) -> str:
    """A log time in ISO 8601, exact to its microsecond."""
    return (datetime.fromtimestamp(0, UTC) + timedelta(microseconds=recorded_us)).isoformat()


def unheld(read: Read, before_us: int) -> list[tuple[str, str]]:
    """The artifacts with a stored body that no live reference holds, none produced or restored
    since `before_us`, and none whose work or pin ended since: (artifact_id, storage), those the
    collector removes. A deleted workspace's go at once: only the person's yes deletes one."""
    rows = read(
        "SELECT a.artifact_id, a.storage FROM artifact a JOIN event e ON e.seq = a.produced_seq"
        " WHERE a.body_state = 'present' AND a.storage <> 'none' AND e.recorded_us < ?"
        " AND NOT EXISTS (SELECT 1 FROM live_ref r WHERE r.artifact_id = a.artifact_id)"
        " AND NOT EXISTS (SELECT 1 FROM event r WHERE"
        " r.type IN ('artifact.restored', 'artifact.released', 'artifact.unpinned')"
        " AND r.subject_id = a.artifact_id AND r.recorded_us >= ?)"
        " ORDER BY a.produced_seq",
        (before_us, before_us),
    )
    return [(str(row[0]), str(row[1])) for row in rows]


def let_go_judged(log: HostLog, before_us: int) -> None:
    """End every try's own hold on the tables it was judged on, once it ended before a moment. What
    passed or was put to work is held for good besides (`pin`)."""
    held_by = (
        "SELECT r.artifact_id, r.root_id, s.workspace_id FROM live_ref r"
        " JOIN trial t ON t.trial_id = r.root_id"
        " JOIN selection s ON s.selection_id = t.selection_id"
        " JOIN event e ON e.seq = t.ended_seq WHERE r.root_kind = 'pin' AND e.recorded_us < ?"
    )
    with log.unit():
        log.record_set(
            [
                ("artifact.unpinned", ("artifact", artifact), {"pin_id": trial}, workspace)
                for artifact, trial, workspace in log.read(held_by, (before_us,))
            ]
        )


def past_their_cap(read: Read) -> list[tuple[str, str]]:
    """The tables an agent's blocks made that no live reference holds and that stand beyond
    `TABLES_CAP_BYTES` of newer ones: (artifact_id, storage), the oldest first."""
    rows = read(
        "SELECT artifact_id, storage FROM (SELECT a.artifact_id, a.storage, a.produced_seq,"
        " sum(a.size_bytes) OVER (ORDER BY a.produced_seq DESC) AS upto FROM artifact a"
        " WHERE a.body_state = 'present' AND a.type_id = (SELECT definition_id FROM"
        " definition_name WHERE family = 'artifact_type' AND name = ?) AND NOT EXISTS"
        " (SELECT 1 FROM live_ref r WHERE r.artifact_id = a.artifact_id)) WHERE upto > ?"
        " ORDER BY produced_seq",
        (TABLE, TABLES_CAP_BYTES),
    )
    return [(str(row[0]), str(row[1])) for row in rows]


__all__ = [
    "BODY_HANDLES",
    "COPYING",
    "REMOVED_GRACE",
    "SCRIPT",
    "TABLE",
    "TABLES_CAP_BYTES",
    "UNHELD",
    "delete_missing",
    "folder_present",
    "kept_bytes",
    "missing_workspaces",
    "reconcile_workspaces",
    "record_workspace_status",
    "unheld",
    "withdraw_deletions",
]
