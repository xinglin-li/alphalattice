"""The way back to an earlier release: the data root as its backup from before the move has it.

An upgrade leaves each workspace's own tables where the earlier release had them, so only the data
root goes back. It returns to its own path, where every workspace of it looks; the one that stands
there is set aside whole under a name beside it, and nothing of it is removed.

A workspace's own files and the data root name each other's rows, and the return moves only the
root. So it is there until the later release first writes, and refused by name from then on
(`written_since`): a daily update kept in the workspace alone would leave it ahead of the root, and
the earlier release could not run that day again.

One return at a time has the root, from before its Host is stopped until the restored root stands:

- its lock beside the root, for which a start that makes a root waits;
- its record beside the root (`kernel.storage.returns`), which every start asks for first and by
  which it is refused. It names the backup, the folder set aside, the step and the person's words,
  and is written before anything moves;
- the root's own Host lease, which refuses the releases that know no record.

The same command takes up an interrupted return. It verifies a new staged copy on the saved
approval before moving any root that came in meanwhile. A failed preflight restores an absent
original without disturbing a root that has already taken its place.
"""

from __future__ import annotations

import errno
import os
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Final
from uuid import uuid4

from alphalattice.foundation.data_layer.backup import (
    before_the_move,
    last_event,
    return_backup_tail,
    staged_data_root,
    staging_beside,
    written_since,
)
from alphalattice.foundation.data_layer.log import await_workers
from alphalattice.foundation.data_layer.programs_using import programs_using
from alphalattice.foundation.data_layer.root import local_identity
from alphalattice.kernel.clock import utc_now
from alphalattice.kernel.files import ReplaceBlocked, rename_folder
from alphalattice.kernel.storage import (
    drop,
    hold_soon,
    hold_there,
    host_lease_path,
    read_return,
    return_lock,
    return_record,
    settle_return,
    what_stands,
    write_return,
)

LOG: Final = "machine/log.sqlite"


class RootReturnError(ValueError):
    """A data root's return refused, its code naming why."""

    def __init__(
        self,
        code: str,
        *,
        original: Path | None = None,
        in_use_by: tuple[str, ...] = (),
        written: dict[str, str] | None = None,
    ) -> None:
        """Keep the refusal code, the observed location of the prior root when it is known, the
        programs that use files of the folder that could not be moved, where that is told, and
        when the later release first wrote, with the backup that stays."""
        super().__init__(code)
        self.original = original
        self.in_use_by = in_use_by
        self.written = written


def return_data_root(
    root: Path,
    repository: Path,
    named: Path | None,
    *,
    confirm: str | None,
    said: str | None,
    asked: str | None,
    stop: Callable[[], None],
) -> dict[str, Any]:
    """`backup restore --data-root-backup`: say what goes back and, with the person's yes to that
    very backup, put it in the data root's place. One that was cut goes on, on the yes it had.

    Args:
        root: The data root, which need not stand any more.
        repository: This computer's backups of its data roots.
        named: The backup's folder; None for the newest from before the first move.
        confirm: The backup the person said yes to, by its name; None to be told of one.
        said: Their own words.
        asked: The question as it was put to them.
        stop: Stops the Host that serves this data root, if one does.

    Returns:
        `DATA_ROOT_RETURN_PLANNED` with what goes back and nothing changed, or
        `DATA_ROOT_RETURNED` with the folder the other one is in.

    Raises:
        RootReturnError: There is no such backup, it is another data root's, the later release has
            written since the upgrade, the yes is missing or to another, the data root's own log
            does not read, a program still holds the root, or another return of it runs.
        DataError: The backup does not verify, as `staged_data_root` raises.
    """
    root = root.resolve()
    if confirm is None and read_return(root) is None:
        return _plan(root, *_chosen(root, repository, named))
    with _alone(root):
        cut = read_return(root)
        stands = what_stands(root, cut) if cut is not None else None
        recovering = (
            cut if cut is not None and cut.get("aside") and stands in {"NONE", "OTHER"} else None
        )
        if cut is not None and recovering is None:
            settle_return(root, alone=True, keep_yes="told" in cut and stands != "NEW")
        if cut is not None and "told" in cut:
            backup = Path(cut["told"]["backup"])
            if confirm in {None, backup.name} and named in {None, backup}:
                if stands == "NEW" and _last(root) == tuple(cut["stands_at"]):
                    return _answer(root, cut)
                named = backup
                if confirm is None:
                    confirm, said, asked = backup.name, cut["said"], cut["asked"]
        original = root.with_name(recovering["aside"]) if recovering is not None else root
        try:
            generation, told = _chosen(root, repository, named, original=original)
            if confirm is None:
                return _plan(root, generation, told)
            if confirm != generation.name:
                raise RootReturnError("data_root_return.other_backup")
            if not ((said or "").strip() and (asked or "").strip()):
                raise RootReturnError("data_root_return.person_required")
        except (RuntimeError, ValueError, OSError, sqlite3.Error):
            if recovering is not None:
                _taken_up(root)
            raise
        words = {"asked": asked, "said": said}
        return _answer(root, _return(root, generation, told, words, stop, recovering=recovering))


def _chosen(
    root: Path, repository: Path, named: Path | None, *, original: Path | None = None
) -> tuple[Path, dict[str, Any]]:
    """The backup that goes back, and what the person is told of it."""
    original = original or root
    log = original / LOG
    try:
        generation = before_the_move(repository, original) if named is None else named
    except sqlite3.Error as error:
        raise RootReturnError("data_root_return.failed") from error
    if generation is None:
        raise RootReturnError("data_root_return.no_backup")
    generation = generation.resolve()
    live = log if log.is_file() else None
    try:
        tail = return_backup_tail(generation, live)
        live_seq = last_event(live)[0] if live is not None else 0
    except (OSError, sqlite3.Error) as error:
        raise RootReturnError("data_root_return.failed") from error
    if tail is None:
        raise RootReturnError("data_root_return.other_root")
    seq, at = tail
    if live is not None:
        _unwritten(live, seq, generation)
    return generation, {
        "data_root": str(root),
        "backup": str(generation),
        "backup_until": _told_time(at),
        "entries_since": live_seq - seq if live is not None else 0,
    }


def _told_time(micros: int) -> str:
    return (datetime.fromtimestamp(0, UTC) + timedelta(microseconds=micros)).isoformat(
        timespec="seconds"
    )


def _unwritten(log: Path, tail: int, generation: Path) -> None:
    """Refuse a return past the later release's first write, by its time and the kept backup."""
    try:
        first = written_since(log, tail)
    except sqlite3.Error as error:
        raise RootReturnError("data_root_return.failed") from error
    if first is not None:
        raise RootReturnError(
            "data_root_return.written_since",
            written={"since": _told_time(first), "backup": str(generation)},
        )


def _plan(root: Path, generation: Path, told: dict[str, Any]) -> dict[str, Any]:
    return {
        "status": "DATA_ROOT_RETURN_PLANNED",
        **told,
        "confirm": generation.name,
        "next_action": "ASK_THE_PERSON_ONCE",
    }


def _answer(root: Path, record: dict[str, Any]) -> dict[str, Any]:
    """What was done, and where its note is while the folder set aside could not be given it."""
    aside = record["aside"]
    kept = return_record(root)
    return {
        "status": "DATA_ROOT_RETURNED",
        **record["told"],
        "set_aside": None if aside is None else str(root.with_name(aside)),
        **({"note_kept_in": str(kept)} if kept.is_file() else {}),
    }


def _return(
    root: Path,
    generation: Path,
    told: dict[str, Any],
    words: dict[str, Any],
    stop: Callable[[], None],
    *,
    recovering: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Put the backup in the root's place, or leave the root in it and say why."""
    staged = staging_beside(root) if recovering is None else root.with_name(recovering["staged"])
    record: dict[str, Any] = {
        "at": utc_now().isoformat(),
        "told": told,
        **words,
        "aside": _aside(root).name if recovering is not None or root.exists() else None,
        "staged": staged.name,
        "step": "COPY",
        "identity": None,
    }
    prepared = False
    try:
        if recovering is None:
            write_return(root, record)
        else:
            settle_return(root, alone=True, keep_yes=True)
            # Keep the original aside until preflight succeeds, on the approval being used now.
            write_return(root, recovering | {"at": record["at"], "told": told, **words})
        with staged_data_root(generation, root, staged, live=True) as (backup_seq, _):
            identity = local_identity(staged)
            prepared = True
            if recovering is None:
                stop()
            else:
                if not _recover_root(root, recovering, stop):
                    raise RootReturnError("data_root_return.cut_held")
                write_return(root, record)
            with _owned(root) as let_go:
                await_workers(root)  # the stopped Host's, which write its files a moment longer
                was = _last(root)
                if root.exists():
                    told["entries_since"] = was[0] - backup_seq
                record |= {"step": "SWITCH", "identity": identity, "stands_at": _last(staged)}
                if _last(root) != was:
                    raise RootReturnError("data_root_return.still_running")
                if (root / LOG).is_file():  # what was written between the question and the stop
                    _unwritten(root / LOG, backup_seq, generation)
                _switch(root, record, let_go)
    except BaseException as error:
        pending = read_return(root)
        blocked = None
        try:
            if pending is not None and pending.get("staged") == staged.name:
                if pending.get("aside") == record["aside"]:
                    _taken_up(root, stop if prepared else None)
                elif recovering is not None and pending.get("aside") == recovering["aside"]:
                    _taken_up(root)
        except RootReturnError as recovery_error:
            blocked = recovery_error
        if (
            blocked is not None
            or what_stands(root, record) != "NEW"
            or not isinstance(error, Exception)
        ):
            old_aside = recovering.get("aside") if recovering is not None else None
            original = tuple(root.with_name(name) for name in (old_aside, record["aside"]) if name)
            _raise_named(error, original=(*original, root) if original else (), blocked=blocked)
    settle_return(root, alone=True)
    return record


def _switch(root: Path, record: dict[str, Any], let_go: Callable[[], None]) -> None:
    """The two renames, once the record tells of them. What stands after a failure is
    `_taken_up`'s to say and to mend."""
    moving = root
    try:
        write_return(root, record)
        let_go()
        if record["aside"] is not None:
            rename_folder(root, root.with_name(record["aside"]))
        moving = root.with_name(record["staged"])
        rename_folder(moving, root)
    except ReplaceBlocked as error:
        used = programs_using(moving)
        raise RootReturnError("data_root_return.held", in_use_by=used) from error
    except OSError as error:
        _raise_named(error)


def _raise_named(
    error: BaseException,
    *,
    original: tuple[Path, ...] = (),
    blocked: RootReturnError | None = None,
) -> None:
    """The failure by its own name: a disk that is full is said as such, wherever it was met."""
    met: BaseException | None = error
    while met is not None:
        told = isinstance(met, OSError) and met.errno in {errno.ENOSPC, errno.EDQUOT}
        if told or "disk is full" in str(met) or "No space left" in str(met):  # either engine's
            where = next((path for path in original if path.is_dir()), None)
            raise RootReturnError("data_root_return.no_room", original=where) from error
        met = met.__cause__
    if blocked is not None:
        raise blocked from error
    if isinstance(error, (OSError, sqlite3.Error)):
        raise RootReturnError("data_root_return.failed") from error
    raise error


def _taken_up(root: Path, stop: Callable[[], None] | None = None) -> dict[str, Any] | None:
    """Settle the interrupted return and give back its record. Without `stop`, a root that came in
    meanwhile keeps the place and the return stays cut: what refused it is what a person is told."""
    record = read_return(root)
    if record is None:
        return None
    if _recover_root(root, record, stop):
        settle_return(root, alone=True)
    elif stop is not None:
        raise RootReturnError("data_root_return.cut_held")
    return record


def _recover_root(root: Path, record: dict[str, Any], stop: Callable[[], None] | None) -> bool:
    """Put the original back. Only a verified preflight may displace an intervening root."""
    stands, aside = what_stands(root, record), record.get("aside")
    if stands in {"OLD", "NEW"} or not aside:
        return True
    moving = original = root.with_name(aside)
    try:
        if stands == "OTHER":
            if stop is None:
                return False
            stop()
            with _owned(root) as let_go:
                let_go()
                moving = root
                rename_folder(root, _aside(root))
                moving = original
        if root.exists() or not original.is_dir():
            return False
        rename_folder(original, root)
    except OSError as error:
        if stop is None and root.exists():
            return False
        used = programs_using(moving)
        raise RootReturnError("data_root_return.cut_held", in_use_by=used) from error
    return True


def _last(root: Path) -> tuple[int, int]:
    log = root / LOG
    return last_event(log) if log.is_file() else (0, 0)


def _aside(root: Path) -> Path:
    """A name beside the root that no folder ever had."""
    return root.with_name(f"{root.name}-set-aside-{utc_now():%Y%m%dT%H%M%SZ}-{uuid4().hex[:8]}")


LOCK_DELAYS: Final = (0.05,) * 40
"""How long another process may have a lock that it only looks at, or takes for a moment."""


@contextmanager
def _alone(root: Path) -> Iterator[None]:
    """The one return of this root on this computer."""
    lock = return_lock(root)
    try:
        held = hold_soon(lock, LOCK_DELAYS)
    except ReplaceBlocked as error:
        raise RootReturnError("data_root_return.going_on") from error
    try:
        yield
    finally:
        drop(held, lock)


@contextmanager
def _owned(root: Path) -> Iterator[Callable[[], None]]:
    """The root's Host lease, which no release opens the root without. Gives what lets it go just
    before the root is renamed on Windows, where an open file keeps its folder's name; elsewhere it
    goes along with the root."""
    held = None
    if (root / "machine").is_dir():
        try:
            held = hold_soon(host_lease_path(root), LOCK_DELAYS, take=hold_there)
        except ReplaceBlocked as error:
            raise RootReturnError("data_root_return.still_running") from error

    def let_go() -> None:
        if held is not None and os.name == "nt":
            held.close()

    try:
        yield let_go
    finally:
        if held is not None:
            held.close()


__all__ = ["RootReturnError", "return_data_root"]
