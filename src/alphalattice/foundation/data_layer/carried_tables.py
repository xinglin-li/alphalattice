"""The kept tables a workspace's strategies stand on, inside a backup, so a strategy made from one
is judged again and asked its next day on a computer that never saw the workspace.

A table is carried when a try names it: the rows it was judged on, by what they hash to. Its steps
come whatever became of its rows; the rows come once for each body, a strategy at work first and
then the newest, up to `MOST_BYTES` together. What is left out is named with why.

The first Host of a restored workspace names each table on its log through the door every kept
table goes by, held by the tries that held it. What that log already holds is left alone. A table
brings what the workspace's lists said when its rows were made, since that log has the lists from
its own first day on, and whose a row is follows from them.
"""

from __future__ import annotations

import json
import shutil
from collections.abc import Callable, Collection
from pathlib import Path
from typing import Any, Final, Literal, NamedTuple, TypedDict

from alphalattice.foundation.data_layer import tables
from alphalattice.foundation.data_layer.history_runtime import _array_reader, held
from alphalattice.foundation.data_layer.log import HostLog
from alphalattice.foundation.data_layer.root import data_root
from alphalattice.kernel.identity import blake3_filename

STORE: Final = "strategy-tables"
"""What a backup's entries of these tables stand under."""
FOLDER: Final = Path("held-state") / STORE
"""Where a restore leaves them for the Host that opens the workspace first (`admit`)."""
_ADMITTED: Final = FOLDER.with_name(FOLDER.name + "-admitted")
"""The same folder once the log has them, while it is being removed."""
INDEX: Final = "tables.json"
MOST_BYTES: Final = 512_000_000
"""What the rows of these tables may take together in one backup."""
type Why = Literal["LET_GO", "PAST_THE_BOUND", "NO_STRATEGY", "DAMAGED"]


class LeftOut(TypedDict):
    """A kept table whose rows a backup does not hold, and why."""

    name: str
    why: Why


class Held(TypedDict):
    """What a backup holds of the kept tables of a workspace whose strategies name some."""

    held: int
    """The tables whose rows it holds."""
    left_out: list[LeftOut]


class Standing(NamedTuple):
    """What a workspace's strategies stand on, as a backup writes it."""

    rows: list[dict[str, Any]]
    """Each table, in the order they were made."""
    bodies: dict[str, Path]
    """Where the rows of each lie, by the digest of their file."""
    others: list[str]
    """The names of the kept tables no strategy names."""

    def written(self) -> bytes:
        """The tables without their rows, for `admit`."""
        return json.dumps(self.rows, sort_keys=True, separators=(",", ":")).encode()

    def said(self, lacking: Collection[str]) -> Held:
        """What the backup says of them, once the bodies `lacking` were not as they were kept."""
        left = [
            LeftOut(name=one["name"], why=one["why"] or "DAMAGED")
            for one in self.rows
            if one["why"] is not None or one["digest"] in lacking
        ]
        left += [LeftOut(name=name, why="NO_STRATEGY") for name in self.others]
        return Held(held=len(self.rows) + len(self.others) - len(left), left_out=left)


_NAMED: Final = (
    "SELECT DISTINCT one.key, one.value FROM trial t"
    " JOIN selection s ON s.selection_id = t.selection_id"
    " JOIN recipe r ON r.recipe_key = t.recipe_key, json_each(r.params, '$.tables') one"
    " WHERE s.workspace_id = ? ORDER BY 1, 2"
)
_BODY: Final = (
    "SELECT a.content_digest, a.size_bytes, (SELECT max(e.seq) FROM event e"
    " WHERE e.type = 'table.made' AND json_extract(e.attrs, '$.artifact') = a.artifact_id)"
    " FROM artifact a WHERE a.artifact_id = ?"
)
_HOLDS: Final = (
    "SELECT r.root_id, EXISTS (SELECT 1 FROM trial t WHERE t.trial_id = r.root_id)"
    " FROM live_ref r WHERE r.artifact_id = ? AND r.root_kind = 'pin' ORDER BY 1"
)
_NAMES: Final = (
    "SELECT json_extract(attrs, '$.name') FROM event WHERE type = 'table.made'"
    " AND workspace_id = ? GROUP BY subject_id ORDER BY 1"
)


def standing(workspace_id: str, universe: str) -> Standing | None:
    """The tables the workspace's tries name, on the log of this process's data root, with what its
    list, the `universe`, said then; None where no try names one."""
    with _array_reader() as (root, read):
        found = [
            made
            for name, content in read(_NAMED, (workspace_id,))
            if (made := tables.found(read, root, workspace_id, str(name), content=str(content)))
        ]
        if not found:
            return None
        lie = [(_row(read, universe, made), made.body) for made in found]
        others = [str(name) for (name,) in read(_NAMES, (workspace_id,))]
    bodies: dict[str, Path] = {}
    room = MOST_BYTES
    for one, body in sorted(lie, key=lambda two: (not two[0]["for_good"], -two[0]["place"])):
        if body is None:
            one["why"] = "LET_GO"
        elif one["digest"] not in bodies and one["bytes"] > room:
            one["why"] = "PAST_THE_BOUND"
        elif one["digest"] not in bodies:
            bodies[one["digest"]] = body
            room -= one["bytes"]
    named = {made.name.casefold() for made in found}
    return Standing(
        sorted((one for one, _ in lie), key=lambda one: int(one["place"])),
        bodies,
        [name for name in others if name.casefold() not in named],
    )


def _row(read: Callable[..., Any], universe: str, made: tables.Made) -> dict[str, Any]:
    ((digest, size, place),) = read(_BODY, (made.artifact,))
    holds = [(str(root), bool(of_a_try)) for root, of_a_try in read(_HOLDS, (made.artifact,))]
    return {
        "name": made.name,
        "content": made.content,
        "through": made.through,
        "rows": made.rows,
        "steps": made.steps,
        "card": made.card,
        "blocks": made.blocks,
        "lists": made.lists or tables.lists_at(read, universe, made.named_us),
        "known_us": made.named_us,
        "market_advanced": made.market_advanced,
        "digest": digest,
        "bytes": size,
        "place": place,
        "tries": [root for root, of_a_try in holds if of_a_try],
        "for_good": any(not of_a_try for _, of_a_try in holds),
        "why": None,
    }


def admit(workspace: Path, workspace_id: str) -> None:
    """A Host's open: name on its log each table a restore left in the workspace's folder, once
    its record and prices stand there. An open cut short is finished by the next one."""
    if (done := workspace / _ADMITTED).is_dir():  # an open that ended before the folder was gone
        shutil.rmtree(done)
    if not (folder := workspace / FOLDER).is_dir():
        return
    log, root = held(), data_root()
    for one in json.loads((folder / INDEX).read_bytes()):
        if tables.found(log.read, root, workspace_id, one["name"], content=one["content"]) is None:
            tables.bring(log, root, workspace_id, one, folder / body_name(one["digest"]))
    folder.rename(done)
    shutil.rmtree(done)


def without(folder: Path, said: Held, lacking: Collection[str]) -> Held:
    """What a restore says of the tables it left in `folder`, once the rows of `lacking` were not
    what the backup had stored."""
    gone = [
        LeftOut(name=one["name"], why="DAMAGED")
        for one in json.loads((folder / INDEX).read_bytes())
        if one["why"] is None and one["digest"] in lacking
    ]
    return Held(held=said["held"] - len(gone), left_out=gone + said["left_out"])


def bytes_at_most(log: HostLog, workspace_id: str) -> int:
    """What the rows of a workspace's kept tables may take in a backup, before it is known which of
    them its strategies name."""
    ((held,),) = log.read(
        "SELECT coalesce(sum(size_bytes), 0) FROM artifact WHERE body_state = 'present'"
        " AND artifact_id IN (SELECT json_extract(attrs, '$.artifact') FROM event"
        " WHERE type = 'table.made' AND workspace_id = ?)",
        (workspace_id,),
    )
    return min(int(held), MOST_BYTES)


def body_name(digest: str) -> str:
    """The file a table's rows go by, by the digest of their bytes."""
    return f"{blake3_filename(digest)}.parquet"


__all__ = [
    "FOLDER",
    "INDEX",
    "STORE",
    "Held",
    "LeftOut",
    "admit",
    "body_name",
    "bytes_at_most",
    "standing",
    "without",
]
