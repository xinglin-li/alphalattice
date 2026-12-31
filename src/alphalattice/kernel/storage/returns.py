"""What the return of a data root to a backup leaves beside the root while it runs.

The root changes places with its backup, so nothing in it can tell of that. A record and a lock
stand beside it from before the Host is stopped until the restored root has the root's name. Every
start asks them (`returning`) before it makes or opens a root there. `foundation.data_layer`'s
`root_return` runs the return and says what the record holds; a process that ends in between leaves
it behind, for the same command to go on with or, where a root stands, a start to clear up.
"""

from __future__ import annotations

import json
import shutil
from contextlib import suppress
from pathlib import Path
from typing import Any, Final, Literal
from uuid import uuid4

from alphalattice.kernel.files import ReplaceBlocked, replace_durably, retry_held

from .port import drop, hold, lease_held

RUNNING: Final = "data_layer.root_return_running"
CUT: Final = "data_layer.root_return_cut"
LOOKS: Final = (0.05,) * 10
"""When the lock is asked for again, since another start may have it for the moment of its look."""
SET_ASIDE: Final = "set-aside.json"
"""What the folder set aside says of itself: when and for which backup it was, and whose yes."""


def return_record(root: Path) -> Path:
    """The record of a return of this root, whose path is resolved."""
    return root.with_name(f".{root.name}.return.json")


def return_lock(root: Path) -> Path:
    """What a return holds from its record to its end, and a start while it makes a root."""
    return root.with_name(f".{root.name}.return.lock")


def read_return(root: Path) -> dict[str, Any] | None:
    """The record beside this root; None where there is none."""
    try:
        said = json.loads(return_record(root).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except ValueError:  # it is written whole or not at all: another hand was at it
        return {}
    return said if isinstance(said, dict) else {}


def what_stands(root: Path, record: dict[str, Any]) -> Literal["NONE", "NEW", "OLD", "OTHER"]:
    """What has the root's name: nothing, the restored root, the one that was to be set aside, or
    one that a release which knows no record made meanwhile."""
    if not root.is_dir():
        return "NONE"
    own, restored = root / "machine/identity", record.get("identity")
    if restored and own.is_file() and own.read_text(encoding="ascii") == restored:
        return "NEW"
    aside = record.get("aside")
    return "OTHER" if aside and root.with_name(aside).is_dir() else "OLD"


def returning(root: Path, *, alone: bool = False) -> str | None:
    """Why no start may make or open a root here now: a return of it runs (`RUNNING`), or one was
    cut while the root was away from its place (`CUT`); None otherwise. Who has the lock itself,
    and so is `alone`, has no return beside it."""
    root = root.resolve()
    if not return_record(root).is_file():
        return None

    def free() -> None:
        if lease_held(return_lock(root)):
            raise PermissionError(root)

    if not alone:
        try:
            retry_held(free, root, delays=LOOKS)
        except ReplaceBlocked:
            return RUNNING
    record = read_return(root)  # one that has just ended took its record with it
    return CUT if record is not None and what_stands(root, record) in {"NONE", "OTHER"} else None


def write_return(root: Path, record: dict[str, Any]) -> None:
    """Write the record whole, or leave the one that was, and durably."""
    _write(return_record(root), record)


def _write(path: Path, words: dict[str, Any]) -> None:
    made = path.with_name(f"{path.name}.{uuid4().hex}")
    try:
        made.write_text(json.dumps(words, indent=1, ensure_ascii=False), encoding="utf-8")
        replace_durably(made, path)
    finally:
        with suppress(OSError):
            made.unlink(missing_ok=True)


def settle_return(root: Path, *, alone: bool = False, keep_yes: bool = False) -> str | None:
    """End a return whose root stands, the restored one or the one it was: the folder set aside is
    given its note, what was copied and is not needed goes, and the record with it. The record
    stays while the note cannot be written or a retry needs its yes. The return already holds its
    lock. A Host starting with the root's lease takes the return lock without waiting before it
    reads or clears a record, and refuses a running return or a cut that left the root away."""
    if alone:
        return _settle(root, keep_yes=keep_yes)
    root = root.resolve()
    if not return_record(root).is_file():
        return None
    lock = return_lock(root)
    if (held := hold(lock)) is None:
        return RUNNING
    try:
        return _settle(root, for_start=True)
    finally:
        drop(held, lock)


def _settle(root: Path, *, for_start: bool = False, keep_yes: bool = False) -> str | None:
    record = read_return(root)
    if record is None:
        return None
    stands = what_stands(root, record)
    if for_start and stands in {"NONE", "OTHER"}:
        return CUT
    if record.get("aside") and stands == "NEW":
        note = root.with_name(record["aside"]) / SET_ASIDE
        words = {"backup": record["told"]["backup"]} | {
            name: record[name] for name in ("at", "asked", "said")
        }
        try:
            if note.parent.is_dir() and not note.is_file():
                _write(note, words)
        except OSError:
            return None
    _let_go(root, record, keep_record=keep_yes and stands != "NEW")
    return None


def _let_go(root: Path, record: dict[str, Any], *, keep_record: bool) -> None:
    if staged := record.get("staged"):
        shutil.rmtree(root.with_name(staged), ignore_errors=True)
    if not keep_record:
        with suppress(OSError):
            return_record(root).unlink(missing_ok=True)
