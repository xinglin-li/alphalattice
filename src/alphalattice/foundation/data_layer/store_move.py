"""A workspace's tables brought to the data root's own, a family of them at a time.

A family reads the workspace's store, which stays untouched and in use, and writes what it carries
into the move's folder, where nobody reads it. It is proved there against the store, by count and
digest. When every family is proved the lake and the log are asked for all of them and give them
back; then one record in the log makes them the ones in use (`upgrade.Switch`). The families of
the lake are taken in one catalog snapshot, and after it those that are events of the log in one
unit. Until that record neither holds any of them.
From it on the run owes them all: a start that finds it without the record that they are taken
takes them again, and what is there already is known by its keys. A stop goes on at its family.

The tables they came from stay where they lie, as the earlier release left them, so a data root
restored from before the move has its workspace whole. A record of the run in the workspace names
them (`leave`), and nothing reads them while the data root's log has that run (`left`).
"""

from __future__ import annotations

import json
from collections.abc import Callable, Generator, Iterable, Iterator, Mapping, Sequence
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import TYPE_CHECKING, Any, Final, NamedTuple, cast

import pyarrow as pa
from pyarrow import parquet

from alphalattice.capabilities.data.errors import DataError
from alphalattice.control.workspace_runtime.content_store import replace_shared_file
from alphalattice.control.workspace_runtime.paths import is_link_like
from alphalattice.foundation.data_layer.arrays import write_parquet_file
from alphalattice.foundation.data_layer.history_runtime import log_reader
from alphalattice.foundation.data_layer.upgrade import (
    PROGRESS,
    Family,
    Switch,
    UpgradeEnded,
    UpgradeRunner,
)
from alphalattice.kernel import storage

if TYPE_CHECKING:
    from alphalattice.foundation.data_layer.store import StorePort

FOLDER: Final = Path("runtime") / "store-move"
"""Where a run's rows lie in the workspace until they are taken, by the run's id, and where its
record of what it left stays. No backup holds it."""
LEFT: Final = "left.json"
"""A run's record of what it left, in its folder."""

type Digest = tuple[int, str]
"""How many rows, and what they come to together in any order."""


@dataclass(frozen=True)
class Moving:
    """What a family has at hand: the workspace it moves, the folder its rows lie in until they
    are taken, and the store it reads them from."""

    workspace_id: str
    folder: Path
    port: Callable[[], StorePort]
    source: Callable[[], AbstractContextManager[Any]]
    """The workspace's store of its lists, read only and as it stands."""
    asked: Callable[[], AbstractContextManager[Any]] | None = None
    """Its store of the companies asked about, which has the same tables; None where none was."""
    home: Path = Path()
    """The workspace's own folder, for what it keeps there in files."""

    def keep(self, table: str, rows: pa.Table) -> None:
        """Lay down what the lake's `table` is to take, in place of what an earlier try left."""
        write_parquet_file(self.folder / f"{table}.parquet", rows)

    def kept(self, table: str) -> pa.Table:
        """What was laid down for it."""
        return parquet.read_table(self.folder / f"{table}.parquet")


class MovedFamily(NamedTuple):
    """Tables that move together, or folders of documents."""

    name: str
    tables: tuple[str, ...]
    """The workspace's tables it carries over, which nothing reads once the new home is in use. One
    with a slash is a folder of the workspace, by its path there, and its rows are `documents`; one
    that ends in a slash goes whole, with every folder in it."""
    carry: Callable[[Moving], None]
    """Write their rows into the folder. Made again from the start after a stop."""
    proof: Callable[[Moving], Iterable[tuple[Digest, Digest]]]
    """What each table's rows come to in the store, and in the folder. A generator may return what
    the run's record says of them under the family's name, counted of the rows it proves."""
    take: Callable[[Moving], None]
    """Admit the folder's rows to the lake, or tell the log of them; those it holds already add
    nothing. A ValueError says which it does not take."""
    on_log: bool = False
    """Whether they become events of the log, which are told once the lake has committed."""


def documents(home: Path, folder: str) -> Iterator[tuple[Path, bytes]]:
    """The JSON documents that lie directly in a folder of a workspace, by name, with their bytes;
    where its name ends in a slash, those of every folder in it too. One that is a link is refused
    by name, since its bytes are not the workspace's, and so is one that does not read."""
    where = home / folder
    within = sorted(where.iterdir()) if where.is_dir() else []
    inside = [p for p in within if p.suffix == ".json"]
    deeper = [p for p in within if p.is_dir()] if folder.endswith("/") else []
    for path in (where, *inside, *deeper) if inside or deeper else ():
        if is_link_like(path):
            raise ValueError(f"{path.relative_to(home).as_posix()} is a link")
        if path in deeper:
            yield from documents(home, f"{path.relative_to(home).as_posix()}/")
        elif path != where:
            body = path.read_bytes()
            try:
                json.loads(body)
            except ValueError as error:
                name = path.relative_to(home).as_posix()
                raise ValueError(f"{name} is no JSON document") from error
            yield path, body


@contextmanager
def beside(**tables: pa.Table) -> Iterator[Any]:
    """A session outside every store that holds these tables by name, to compare them in."""
    with storage.memory() as session:
        for name, rows in tables.items():
            session.register(name, rows)
        yield session


def digest(connection: Any, rows: str) -> Digest:
    """What the rows of a query come to: equal for the same rows in any order."""
    count, total = storage.first(
        connection.execute(f"SELECT count(*), sum(hash(t)::HUGEINT)::VARCHAR FROM ({rows}) t")
    )
    return int(count), str(total)


def leave(folder: Path, run: str, rows: Mapping[str, int], size: int) -> None:
    """Record in a run's folder, whole or not at all, the tables and folders it carried and left
    where they lie, with the rows of each and the bytes they take together."""
    said = {"run": run, "left": dict(sorted(rows.items())), "bytes": size}
    with NamedTemporaryFile("w", encoding="utf-8", dir=folder, delete=False) as staged:
        json.dump(said, staged, indent=1)
    replace_shared_file(Path(staged.name), folder / LEFT)


def left(
    home: Path, read: Callable[[str, tuple[Any, ...]], Sequence[Any]] | None = None
) -> frozenset[str]:
    """The tables and folders of a workspace whose rows a move took to the data root, and which
    stay only for the release before it. `read` asks that root's log, else the one in use: a run
    it does not have as taken left nothing there, as where the root was restored from before the
    move. The earlier release writes those tables again, and they are the next upgrade's to
    carry."""
    folder = home / FOLDER
    found: set[str] = set()
    for run in folder.iterdir() if folder.is_dir() else ():
        if not (run / LEFT).is_file():
            continue
        if read is None:
            with log_reader() as (_, held):
                return left(home, held)
        said = json.loads((run / LEFT).read_text(encoding="utf-8"))
        taken = "SELECT 1 FROM event WHERE type = ? AND subject_id = ? AND attrs ->> '$.kind' = ?"
        if read(taken, (PROGRESS, said["run"], "taken")):
            found.update(said["left"])
    return frozenset(found)


def families(moved: Iterable[MovedFamily], moving: Moving) -> tuple[Family, ...]:
    """The moved families as the upgrade's own, on one workspace."""

    def made(family: MovedFamily) -> Family:
        def step(_runner: UpgradeRunner) -> None:
            moving.folder.mkdir(parents=True, exist_ok=True)
            family.carry(moving)

        def verify(_runner: UpgradeRunner) -> bool:
            return all(old == new for old, new in family.proof(moving))

        return Family(family.name, step, verify)

    return tuple(map(made, moved))


def proved(family: MovedFamily, moving: Moving) -> Mapping[str, object] | None:
    """What the proof says of the rows laid down; None where they do not read, or are not the
    store's."""
    said: list[Mapping[str, object] | None] = []

    def pairs() -> Iterator[tuple[Digest, Digest]]:
        told = cast("Generator[tuple[Digest, Digest], None, Any]", family.proof(moving))
        said.append((yield from told))  # one that is no generator says nothing

    try:
        if any(old != new for old, new in pairs()):
            return None
    except (OSError, ValueError):  # a file cut short, or gone
        return None
    return said[0] or {}


def switch(
    moved: Iterable[MovedFamily],
    moving: Moving,
    settle: Callable[[tuple[str, ...]], Mapping[str, object]],
) -> Switch:
    """Take the lake's families in one snapshot and then the log's in one unit, each whole or not
    at all; then have `settle` record the tables they came from, which stay."""
    kept = sorted(moved, key=lambda one: one.on_log)

    def lie_whole() -> dict[str, object]:
        """Prove every family's rows before the first is taken, and give what the proofs say of
        them. What a stop left torn is laid down again, from the store, which stands until all are
        taken."""
        told: dict[str, object] = {}
        for family in kept:
            if (said := proved(family, moving)) is None:
                family.carry(moving)
                if (said := proved(family, moving)) is None:
                    raise DataError(
                        f"The rows of {family.name} differ from the workspace's store, which stands"
                        " as it was.",
                        code="upgrade.refused",
                    )
            if said:
                told[family.name] = said
        return told

    def ready(_runner: UpgradeRunner) -> None:
        lie_whole()
        try:
            with moving.port().admitting(keep=False):
                for family in kept:
                    family.take(moving)
        except ValueError as error:
            raise UpgradeEnded(
                f"The data root does not take this workspace's rows ({error}). Nothing was"
                " changed: the workspace's store is still the one in use, and the release that"
                " wrote it opens it.",
                code="upgrade.refused",
            ) from error

    def take(runner: UpgradeRunner) -> Mapping[str, object]:
        """Take them in a commit that names this run: a later start knows it by that."""
        told = lie_whole()  # before the lake's writer is held: a family may write bodies here
        port = moving.port()
        with port.committing_for(runner.subject), port.admitting(whole=True):
            for family in kept:
                if not family.on_log:
                    family.take(moving)
        with port.log.unit(durable=True):
            for family in kept:
                if family.on_log:
                    family.take(moving)
        return {"snapshot": port.newest_snapshot()} | told

    return Switch(
        ready,
        take,
        lambda _: settle(tuple(name for one in kept for name in one.tables)),
    )


__all__ = [
    "FOLDER",
    "LEFT",
    "Digest",
    "MovedFamily",
    "Moving",
    "beside",
    "digest",
    "documents",
    "families",
    "leave",
    "left",
    "proved",
    "switch",
]
