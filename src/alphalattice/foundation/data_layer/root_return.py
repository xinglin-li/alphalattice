"""The way back to an earlier release: the data root as its backup from before the move has it.

An upgrade leaves each workspace's own tables where the earlier release had them, so only the data
root goes back. It returns to its own path, where every workspace of it looks; the one that stands
there is set aside whole under a name beside it, and nothing of it is removed.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from alphalattice.foundation.data_layer.backup import (
    before_the_move,
    goes_on,
    last_event,
    restore_data_root,
)
from alphalattice.kernel.clock import utc_now
from alphalattice.kernel.files import ReplaceBlocked
from alphalattice.kernel.storage import host_lease_held

SET_ASIDE = "set-aside.json"
"""What the folder set aside says of itself: when and for which backup it was, and whose yes."""


class RootReturnError(ValueError):
    """A data root's return refused, its code naming why."""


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
    very backup, put it in the data root's place.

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
        RootReturnError: There is no such backup, it is another data root's, the yes is missing or
            to another, the data root's own log does not read, or a program still holds the root.
        DataError: The backup does not verify, as `restore_data_root` raises.
    """
    root = root.resolve()
    log = root / "machine/log.sqlite"
    try:
        generation = before_the_move(repository, root) if named is None else named
    except sqlite3.Error as error:
        raise RootReturnError("data_root_return.failed") from error
    if generation is None:
        raise RootReturnError("data_root_return.no_backup")
    generation = generation.resolve()
    if log.is_file() and not goes_on(log, generation):
        raise RootReturnError("data_root_return.other_root")
    if confirm is not None and confirm != generation.name:
        raise RootReturnError("data_root_return.other_backup")
    seq, at = last_event(generation / "machine/log.sqlite")
    since = last_event(log)[0] - seq if log.is_file() else 0
    told = {
        "data_root": str(root),
        "backup": str(generation),
        "backup_until": (datetime.fromtimestamp(0, UTC) + timedelta(microseconds=at)).isoformat(
            timespec="seconds"
        ),
        "entries_since": since,
    }
    if confirm is None:
        return {
            "status": "DATA_ROOT_RETURN_PLANNED",
            **told,
            "confirm": generation.name,
            "next_action": "ASK_THE_PERSON_ONCE",
        }
    if not ((said or "").strip() and (asked or "").strip()):
        raise RootReturnError("data_root_return.person_required")
    stop()
    if host_lease_held(root):
        raise RootReturnError("data_root_return.still_running")
    now = utc_now()
    aside = root.with_name(f"{root.name}-set-aside-{now:%Y%m%dT%H%M%SZ}") if root.exists() else None
    try:
        restore_data_root(generation, root, aside=aside)
    except ReplaceBlocked as error:
        raise RootReturnError("data_root_return.held") from error
    if aside is not None:
        words = {"at": now.isoformat(), "backup": str(generation), "asked": asked, "said": said}
        text = json.dumps(words, indent=1, ensure_ascii=False)
        (aside / SET_ASIDE).write_text(text, encoding="utf-8")
    return {
        "status": "DATA_ROOT_RETURNED",
        **told,
        "set_aside": None if aside is None else str(aside),
    }


__all__ = ["RootReturnError", "return_data_root"]
