"""The upgrade that ends a workspace's own market store: its tables move to the data root's.

It is a run of its own, after the first start of 0.2.8 owes nothing, for one workspace, under a
subject that names this data root by an identity no backup holds and by which folder it is, and the
workspace's folder: a run another data root recorded is history and is never taken up, also in the
log of one restored in its place, and one begun in the folder this one is a copy of ends by name.
Before anything is written the plan opens
the store, counts every table and reads each once, and works out the room each drive needs and
about how long it takes; what it cannot move it refuses there, by name, and a store from before
0.2.8 for good. The acknowledgement is recorded before the first backup, so a run that was cut goes
on by itself at the next start; one that ended by name waits for an acknowledgement again, which is
of a new plan with new backups where one it made is gone. A run stands on its own folder in
the workspace, which no backup holds either: without it the workspace is planned anew. The store
stays the one in use until the switch (`data_layer.store_move`), and after it nothing of it is
removed: what the run carried stays where the earlier release left it, for that release alone.

So the way back is one thing: the data root's own backup from before the first workspace moved.
Restored to its path, the earlier release finds the root and each workspace as it left them.
"""

from __future__ import annotations

import json
import shutil
import socket
from collections import Counter
from collections.abc import Iterable, Iterator, Mapping
from contextlib import closing, contextmanager, suppress
from dataclasses import dataclass, replace
from functools import partial
from importlib import import_module, resources
from pathlib import Path
from time import perf_counter
from typing import Any, Final, Literal

import duckdb

from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.domain_contracts.environment import package_versions
from alphalattice.control.product_host.composition import first_start_plan as _planning
from alphalattice.control.product_host.composition.application_session import (
    verify_upgrade_backups,
)
from alphalattice.control.product_host.composition.first_start import (
    FirstStart,
)
from alphalattice.control.product_host.composition.research_workspace import named_workspace_id
from alphalattice.control.product_host.storage.backup import (
    WorkspaceBackupError,
    WorkspaceBackups,
)
from alphalattice.control.product_host.upgrades.owed import OwedUpgrade
from alphalattice.control.workspace_runtime.database import (
    ASKED_NAMES_DATABASE_FILENAME,
    WorkspaceDatabase,
)
from alphalattice.control.workspace_runtime.named_files import holds_documents
from alphalattice.control.workspace_runtime.storage.capacity import FREE_FLOOR_BYTES
from alphalattice.control.workspace_runtime.writer_lease import WorkspaceWriterLease
from alphalattice.foundation.data_layer import history
from alphalattice.foundation.data_layer.backup import (
    before_the_move,
    last_event,
    read_manifest,
    written_since,
)
from alphalattice.foundation.data_layer.chain import canonical, digest
from alphalattice.foundation.data_layer.log import HostLog, uuid7
from alphalattice.foundation.data_layer.root import UNMOVED, local_identity, schema_number
from alphalattice.foundation.data_layer.store import StorePort
from alphalattice.foundation.data_layer.store_move import (
    FOLDER,
    LEFT,
    MovedFamily,
    Moving,
    documents,
    families,
    leave,
    left,
    switch,
)
from alphalattice.foundation.data_layer.upgrade import PROGRESS, UpgradeEnded, UpgradeRunner
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
from alphalattice.foundation.market_data_ops.storage.market_snapshots import pending_table
from alphalattice.foundation.market_data_ops.storage.world_upgrade import (
    BEFORE_THE_LAKE,
    earlier_form,
)
from alphalattice.interface.local_application.message_catalog import filled
from alphalattice.kernel import storage

TARGET: Final = "0.3.4"


@dataclass(frozen=True)
class Declared:
    """A family as its file declares it, read without loading its owner."""

    name: str
    factory: str
    tables: tuple[str, ...]
    bytes_per_row: int
    """What one row takes in the lake, with its share of the log."""
    seconds_per_million_rows: float

    def open(self) -> MovedFamily:
        """The family's owner."""
        module, _, name = self.factory.partition(":")
        family: MovedFamily = getattr(import_module(module), name)()
        assert (family.name, family.tables) == (self.name, self.tables)
        return family


@dataclass(frozen=True)
class Road:
    """What the installed version declares of the move."""

    families: tuple[Declared, ...]
    known: frozenset[str]
    """Every table an earlier release made in a workspace's market store, and every folder of
    documents in the workspace."""
    written_before: frozenset[str]
    """The tables whose last row was written before the first release of `known`. Each stands empty
    in a store this move reads."""
    backup_bytes_per_second: Mapping[str, int]
    """By whose backup it is: the data root's copies files, a workspace's writes most anew."""
    measured_on: str


def _declared() -> Road:
    folder = resources.files(__package__).joinpath("store_move_families")
    rows = {one.name: json.loads(one.read_text(encoding="utf-8")) for one in folder.iterdir()}
    road = rows.pop("road.json")
    return Road(
        tuple(
            Declared(**{**row, "tables": tuple(row["tables"])}) for _, row in sorted(rows.items())
        ),
        frozenset(name for names in (*road["tables"].values(), road["folders"]) for name in names),
        frozenset(road["written_before"]),
        road["backup_bytes_per_second"],
        road["measured_on"],
    )


ROAD: Final = _declared()


def owed(root: Path, log: HostLog, workspace: Path) -> OwedUpgrade | None:
    """The upgrade this workspace's Host owes before it serves, the first start's first."""
    first = FirstStart(root, log, workspace)
    if first.plan is not None:
        return first
    move = StoreMove(root, log, workspace)
    return move if move.plan is not None else None


class StoreMove(OwedUpgrade):
    """One workspace's move: its plan, run and progress, in the first start's form."""

    @property
    def reads_again(self) -> bool:
        """What a plan refuses may be mended, but for a store of before the lake."""
        return self.plan is None or self.plan.refusal != BEFORE_THE_LAKE

    def __init__(self, root: Path, log: HostLog, workspace: Path) -> None:
        """Read what this workspace owes: a run that was cut, one that ended, a new plan, or
        none."""
        super().__init__(root, log, workspace)
        self._id = named_workspace_id(self.workspace)
        self._market = MarketDataRepository(self.workspace)
        asked = WorkspaceDatabase(self.workspace, filename=ASKED_NAMES_DATABASE_FILENAME)
        self._asked = MarketDataRepository(asked)
        self._rows: dict[str, int] = {}
        self._landed: int | None = None
        """The lake's commit of this run, though the run was cut before it said so."""
        stores = (self._market.path, self._asked.path)
        if self._id is None or not (any(one.is_file() for one in stores) or self._folders()):
            return
        whose = self._whose()
        self._subjects = f"{whose}{_folder_of(self.root)}/"
        subject, records = self._last(whose)
        runner = UpgradeRunner(self.root, log, (), (), lambda *_: {}, records=records)
        if runner.accepted is None or runner.complete or not self._folder(subject).is_dir():
            self.plan = self._planned(self._new_subject())
            return
        if not subject.startswith(self._subjects):  # begun in the folder this one is a copy of
            self.plan = self._planned(self._new_subject())
            if self.plan is not None:
                copied: str | None = COPIED
                self.failure, self.state = copied, "ENDED"
            return
        damaged = runner.ended == DAMAGED
        before = runner.started is not None and not runner.switched
        if before and (damaged or self._written_since(runner)):
            self.plan = self._planned(self._new_subject())
            if self.plan is not None:
                self.failure, self.state = DAMAGED if damaged else WRITTEN_SINCE, "ENDED"
            return
        if runner.started is not None:
            self.plan = _planning.recorded(subject, runner.started)
            if runner.ended is not None:  # what is left to move, for the page that asks again
                if not _stand(runner.started["backups"]):
                    self.plan = self._planned(self._new_subject())
                    if self.plan is None:
                        return
                else:
                    with suppress(duckdb.Error, OSError):
                        self._read(self._tables())
        else:  # its backups were still being made
            self.plan = self._planned(subject)
            if self.plan is None or self.plan.plan_hash != runner.accepted:
                self.plan = self.plan and replace(self.plan, subject=self._new_subject())
                return
        self.failure = runner.ended or self.plan.refusal
        self.failure_code = runner.ended_code
        self.state = "RUNNING" if self.failure is None else "ENDED"

    def _written_since(self, runner: UpgradeRunner) -> bool:
        """Whether a run cut before its switch no longer rests on what stands: the earlier release
        still opened this data root, and worked in it after the run's backup, or the workspace has
        other tables to move. What any start writes of itself (`_OF_A_START`) is no work. A backup
        that is gone is said by its own name later."""
        assert runner.started is not None
        try:
            backed_up = read_manifest(Path(runner.started["backups"]["machine"]["generation"]))
        except (DataError, OSError):
            return False
        kinds = ", ".join("?" * len(_OF_A_START))
        since = f"SELECT 1 FROM event WHERE seq > ? AND type NOT IN ({kinds}) LIMIT 1"
        if self.log.read(since, (backed_up["head"]["seq"], *_OF_A_START)):
            return True
        standing = self._tables()
        owed = [one.name for one in ROAD.families if standing & set(one.tables)]
        return owed != runner.started["families"]

    def _new_subject(self) -> str:
        return f"{self._subjects}{uuid7()}"

    def _folder(self, subject: str) -> Path:
        """A run's own folder in the workspace."""
        return self.workspace / FOLDER / subject.rpartition("/")[2]

    def _whose(self) -> str:
        """The scope of this workspace's runs in the data root of this identity, whichever folder
        each was begun in. A root restored from a backup has the log of another, and none of its
        runs."""
        place = canonical([local_identity(self.root), str(self.workspace)]).decode()
        return f"{TARGET}/{place}/"

    def _last(self, prefix: str) -> tuple[str, list[dict[str, Any]]]:
        """The newest run of this workspace here, and its progress."""
        rows = self.log.read(
            "SELECT subject_id, attrs FROM event WHERE type = ? AND subject_id >= ?"
            " AND subject_id < ? ORDER BY seq",
            (PROGRESS, prefix, f"{prefix}\uffff"),
        )
        last = max((one for one, _ in rows), key=lambda one: one.rpartition("/")[2], default="")
        return last, [json.loads(attrs) for subject, attrs in rows if subject == last]

    # -- the plan ---------------------------------------------------------

    def _planned(self, subject: str) -> _planning.Plan | None:
        """What a new run does; None where the store has nothing to move."""
        moved = {name for family in ROAD.families for name in family.tables}
        refusal, standing = None, frozenset[str]()
        try:
            standing = self._tables()
            refusal = earlier_form(self._market)
            if refusal is None and not standing & moved:
                return None
            if refusal == BEFORE_THE_LAKE:
                return _planning.Plan(subject, (self.workspace,), (), (), refusal)
            refusal = refusal or self._read(standing)
        except (duckdb.Error, OSError) as error:
            refusal = _unreadable(f"its list of tables ({type(error).__name__})")
        names = tuple(one.name for one in ROAD.families if standing & set(one.tables))
        backups = (
            _planning._machine_backup(self.root, 0),
            _planning._workspace_backup(self.workspace, 0, self.log),
        )
        plan = _planning.Plan(subject, (self.workspace,), names, backups, refusal)
        return plan if refusal else replace(plan, refusal=self._short(plan))

    def _tables(self) -> frozenset[str]:
        """The tables of either store, and the folders of documents, but for those a move into this
        data root left where they lie."""
        standing = _tables_of(self._market) | _tables_of(self._asked)
        return (standing | self._folders()) - left(self.workspace, self.log.read)

    def _folders(self) -> frozenset[str]:
        """The folders of documents that stand; one that goes whole, though it is empty."""
        names = (name for one in ROAD.families for name in one.tables if "/" in name)
        return frozenset(
            name
            for name in names
            if holds_documents(folder := self.workspace / name)
            or (name.endswith("/") and folder.is_dir())
        )

    def _read(self, standing: frozenset[str]) -> str | None:
        """Count every table and read each once; why the store cannot move, if it cannot."""
        self._rows.clear()
        folders = {name for name in standing if "/" in name}
        try:
            for name in folders:
                self._rows[name] = sum(1 for _ in documents(self.workspace, name))
        except (OSError, ValueError) as error:
            return _unreadable(str(error))
        standing -= folders
        market, asked = _counted(self._market), _counted(self._asked)
        if damaged := [one for one in (market, asked) if isinstance(one, str)]:
            return _unreadable(damaged[0])
        assert isinstance(market, dict) and isinstance(asked, dict)
        self._rows.update({n: market.get(n, 0) + asked.get(n, 0) for n in standing})
        if early := sorted(name for name in standing & ROAD.written_before if self._rows[name]):
            return (
                f"The store of the workspace {self.workspace} is older than this upgrade reads: it"
                f" holds rows in {', '.join(early)}, which 0.2.13 and later never wrote. Nothing"
                " was changed. Open the workspace with the release that wrote it, or start a new"
                " folder with this one."
            )
        if unknown := sorted(name for name in standing - ROAD.known if self._rows[name]):
            return (
                f"This workspace's store holds rows in {', '.join(unknown)}, which no earlier"
                " release made, so this version cannot say where they belong. Nothing was changed:"
                " open the workspace with the release that wrote them."
            )
        return None

    def _writes(self, done: frozenset[str] = frozenset()) -> int:
        """The bytes of the rows of the families not yet done."""
        return sum(
            self._rows.get(name, 0) * family.bytes_per_row
            for family in ROAD.families
            if family.name not in done
            for name in family.tables
        )

    def _room(self, plan: _planning.Plan, done: frozenset[str]) -> list[dict[str, Any]]:
        """What each drive has to take, and what is free on it."""
        # The lake takes every family at the switch; the workspace already holds those done.
        landed = frozenset(() if self._landed is None else plan.families)
        written = [(self.root, self._writes(landed)), (self.workspace, self._writes(done))]
        written += [(Path(row["repository"]), row.get("bytes", 0)) for row in plan.backups]
        drives: dict[int, dict[str, Any]] = {}
        for path, size in written:
            while not path.exists():
                path = path.parent
            device = path.stat().st_dev
            while path.parent != path and path.parent.stat().st_dev == device:
                path = path.parent
            drive = drives.setdefault(
                device,
                {
                    "drive": path.drive or str(path),
                    "needed": 0,
                    "free": shutil.disk_usage(path).free,
                },
            )
            drive["needed"] += size
        return list(drives.values())

    def _short(self, plan: _planning.Plan, done: frozenset[str] = frozenset()) -> str | None:
        """Which drive has too little room, with both numbers; None where all have enough."""
        short = [
            f"{one['drive']} has {one['free'] >> 20:,} MiB free and needs"
            f" {(one['needed'] + FREE_FLOOR_BYTES) >> 20:,} MiB"
            for one in self._room(plan, done)
            if one["needed"] and one["free"] - one["needed"] < FREE_FLOOR_BYTES
        ]
        if not short:
            return None
        return (
            f"There is too little room for this upgrade: {'; '.join(short)}, of which"
            f" {FREE_FLOOR_BYTES >> 20:,} MiB stay free. The workspace's store stands as it was."
            " Free the space, then acknowledge the plan again; until then the release that wrote it"
            " opens it."
        )

    def _told(self) -> dict[str, object]:
        assert self.plan is not None
        moved = sum(
            self._rows.get(name, 0) * one.seconds_per_million_rows / 1e6
            for one in ROAD.families
            for name in one.tables
        )
        backup = sum(
            row.get("bytes", 0) / ROAD.backup_bytes_per_second[row["kind"]]
            for row in self.plan.backups
        )
        return {
            "seconds": round(moved + backup, 1),
            "measured_on": ROAD.measured_on,
            "afterwards": self._afterwards(),
            "return_command": "backup restore --data-root-backup",
            "room": self._room(self.plan, frozenset()),
        }

    def _afterwards(self) -> dict[str, str] | None:
        """Which releases open this data root once a workspace of it has moved, what stays, and the
        way back, in both languages. None of a store that is refused for good, which moves
        nothing."""
        assert self.plan is not None
        machine = next((row for row in self.plan.backups if row["kind"] == "machine"), None)
        if machine is None:
            return None
        ((_, release),) = package_versions(("alphalattice",))
        kept = machine["generation"]
        way = "backup" if kept else "written"
        if schema_number(self.root / "machine/log.sqlite") != UNMOVED:
            kept = before_the_move(Path(machine["repository"]), self.root)
            way = "none" if kept is None else "backup"
            if kept is not None and written_since(
                self.root / "machine/log.sqlite", last_event(kept / "machine/log.sqlite")[0]
            ):
                way = "passed"
        slots = {"release": release, "backup": str(kept or machine["repository"])}
        return {
            locale: ("" if locale == "zh-CN" else " ").join(
                (
                    filled("upgrade.store_move.opens", slots, locale=locale),
                    filled(f"upgrade.store_move.back_{way}", slots, locale=locale),
                )
            )
            for locale in _LOCALES
        }

    def admit(self, plan_hash: object) -> None:
        """Take the acknowledgement; a plan that was refused is read again first, and one that
        ended by name goes on."""
        plan = self.plan
        if plan is not None and plan.refusal and self.state != "RUNNING" and self.reads_again:
            self.plan = self._planned(plan.subject) or plan
        super().admit(plan_hash)

    def run(self) -> None:
        """Back up, move every family, switch, and record what stays of the old store, under the
        workspace's writer lease."""
        assert self.plan is not None and self.state == "RUNNING"
        began = perf_counter()
        plan, run_folder = self.plan, self._folder(self.plan.subject)
        try:
            lease = WorkspaceWriterLease.acquire(self.workspace)
            try:
                assert lease.clock is not None
                clocks = {self.workspace: lease.clock}
                run_folder.mkdir(parents=True, exist_ok=True)
                sources = tuple(partial(_reading, one) for one in (self._market, self._asked))
                asked = sources[1] if self._asked.path.is_file() else None
                whose = str(self._id)
                moving = Moving(whose, run_folder, _port, sources[0], asked, self.workspace)
                moved = tuple(
                    self._once(one.open()) for one in ROAD.families if one.name in plan.families
                )

                def ready(
                    root: Path, workspaces: tuple[Path, ...], recorded: dict[str, Any] | None
                ) -> dict[str, Any]:
                    """The run's backups, once what is left to move reads and has its room."""
                    if recorded is None:
                        self._machine_anew()
                    if not runner.taken:
                        self._landed = _port().committed_for(plan.subject)
                        if (why := self._read(self._tables())) is not None:
                            raise UpgradeEnded(why, code="upgrade.refused")
                        if (short := self._short(self.plan, runner.done)) is not None:
                            raise UpgradeEnded(short, code="upgrade.backup_space")
                    if recorded is not None:
                        if not _stand(recorded):  # this run ends, and a new one is planned
                            self.plan = self._planned(self._new_subject()) or self.plan
                            raise UpgradeEnded(
                                _gone(
                                    [
                                        recorded["machine"]["generation"],
                                        *(row["root"] for row in recorded["workspaces"]),
                                    ]
                                ),
                                code="upgrade.refused",
                            )
                        return recorded
                    try:
                        made: dict[str, Any] = self._backups(clocks)(root, workspaces, None)
                    except (DataError, WorkspaceBackupError, OSError) as error:
                        if (gone := self._offered_and_gone()) is None:
                            raise
                        self.plan = self._planned(plan.subject) or self.plan
                        raise UpgradeEnded(gone, code="upgrade.refused") from error
                    return made

                taking = switch(moved, moving, self.settle)

                def take(runner: UpgradeRunner) -> Mapping[str, object]:
                    """Take them, or say of the commit of this run that stands."""
                    said = taking.take(runner)
                    return said if self._landed is None else {**said, "snapshot": self._landed}

                def proved(runner: UpgradeRunner) -> None:
                    """The last thing before the marker the earlier releases refuse: what the new
                    home would take, then the way back, each backup read whole."""
                    taking.ready(runner)
                    assert runner.started is not None
                    try:
                        self._way_back(runner.started["backups"])
                    except (DataError, WorkspaceBackupError, OSError) as error:
                        self.plan = self._planned(self._new_subject()) or self.plan
                        raise UpgradeEnded(DAMAGED, code="upgrade.refused") from error

                runner = UpgradeRunner(
                    self.root,
                    self.log,
                    (self.workspace,),
                    families(moved, moving),
                    ready,
                    subject=plan.subject,
                    switch=taking._replace(ready=proved, take=take),
                    acknowledged=plan.plan_hash,
                )
                runner.run(began=began)
            finally:
                lease.close()
        except Exception as error:
            self.record_failure(error)
            raise
        self.state = "COMPLETED"

    def _way_back(self, recorded: dict[str, Any]) -> None:
        """Verify the backups the run began with by their own owners, every body read: raise where
        one would not give back what it holds."""
        kept = tuple(
            WorkspaceBackups(
                Path(row["workspace"]), workspace_id=row["workspace_id"], root=Path(row["root"])
            )
            for row in recorded["workspaces"]
        )
        verify_upgrade_backups(
            self.root,
            (self.workspace,),
            recorded,
            machine_generation=Path(recorded["machine"]["generation"]),
            workspace_backups=kept,
        )

    def _once(self, family: MovedFamily) -> MovedFamily:
        """The family, asking the lake for no row a commit of this run holds: one commit takes all
        that is admitted in a block, so once it stands a block admits nothing more."""

        def take(moving: Moving) -> None:
            if self._landed is None or not _port().in_block:
                family.take(moving)

        return family._replace(take=take)

    def _offered_and_gone(self) -> str | None:
        """That the generation of this workspace the plan offered to rest on is there no more, or
        holds something else than the workspace does; None where the plan named none, or it is."""
        assert self.plan is not None
        for row in self.plan.backups:
            if row["kind"] == "workspace" and row["generation"] is not None:
                backups = WorkspaceBackups(
                    Path(row["workspace"]), workspace_id=str(self._id), root=Path(row["repository"])
                )
                try:
                    backups.verify(generation_hash=row["generation"], current=True)
                except (WorkspaceBackupError, OSError):
                    return _gone([row["repository"]])
        return None

    def settle(self, tables: tuple[str, ...]) -> dict[str, object]:
        """Leave the moved tables and folders where they lie and record them in the run's folder,
        which keeps nothing else; the folders of runs that never ended go."""
        assert self.plan is not None
        (listed, size), (asked, more) = _held(self._market, tables), _held(self._asked, tables)
        rows, size = Counter(listed), size + more
        rows.update(asked)  # an empty table stays too, and is named
        for name in (one for one in tables if "/" in one):
            bodies = [len(body) for _, body in documents(self.workspace, name)]
            if bodies or (name.endswith("/") and (self.workspace / name).is_dir()):
                rows[name] = len(bodies)
                size += sum(bodies)
        own = self._folder(self.plan.subject)
        own.mkdir(parents=True, exist_ok=True)
        leave(own, self.plan.subject, rows, size)
        for path in own.iterdir():
            if path.name != LEFT:
                path.unlink()
        for run in own.parent.iterdir():
            if not (run / LEFT).is_file():
                shutil.rmtree(run)
        return {"left": {"tables": len(rows), "rows": rows.total(), "bytes": size}}


def _stand(recorded: Mapping[str, Any]) -> bool:
    """Whether the generations a run recorded stand, by their own manifests."""
    machine = recorded["machine"]
    try:
        whole = read_manifest(Path(machine["generation"]))["head"] == machine["head"]
        for row in recorded["workspaces"]:
            backups = WorkspaceBackups(
                Path(row["workspace"]), workspace_id=row["workspace_id"], root=Path(row["root"])
            )
            whole &= any(one.generation_hash == row["generation"] for one in backups.generations())
    except (DataError, WorkspaceBackupError, OSError):
        return False
    return bool(whole)


COPIED: Final = (
    "This data root is a copy of the one an upgrade was begun in, or has another path, drive or"
    " computer than it had then. What was begun there is not taken up here, and no backup it names"
    " is opened. The workspace's own store still holds what is left to move. Acknowledge the plan"
    " to make backups of what stands here and begin."
)


_OF_A_START: Final = (
    "upgrade.input_facts",
    PROGRESS,
    "workspace.opened",
    "workspace.status_changed",
)
"""What a start records before it has done any work: which workspace it opened, and what it owes."""
_LOCALES: Final[tuple[Literal["en", "zh-CN"], ...]] = ("en", "zh-CN")
WRITTEN_SINCE: Final = (
    "Something was written here after this upgrade made its backup and before it switched, so"
    " that backup no longer holds all that stands. The workspace's own store holds it. Acknowledge"
    " the plan to make a new backup and begin again."
)


DAMAGED: Final = (
    "A backup this upgrade rests on does not read whole any more, so there would be no way back."
    " Nothing was switched: the earlier release still opens this data root and this workspace, and"
    " their own store still holds what is left to move. Acknowledge the plan to make new backups"
    " and begin again."
)


def _folder_of(root: Path) -> str:
    """Which folder this is, and where: a digest of the computer's name, its path, and the volume
    and the number the file system gave it. A copy has another number, wherever it stands; a folder
    renamed has another path, and a disk opened under another computer another name."""
    here = root.resolve()
    told = here.stat()
    return digest(canonical([socket.gethostname(), str(here), told.st_dev, told.st_ino]))


def _gone(places: Iterable[object]) -> str:
    """That a backup the run rests on is not there."""
    return (
        "A backup this upgrade rests on is no longer where it was written:"
        f" {', '.join(map(str, places))}. The workspace's own store still holds what is left to"
        " move. Acknowledge the plan to make new backups and begin again."
    )


@contextmanager
def _reading(store: MarketDataRepository) -> Iterator[Any]:
    """A store of the workspace, read only and as it stands; one with no table where it has none,
    as the lists' of a workspace that only ever asked a question. That one is its own: the process's
    in-memory instance holds what others put there."""
    if not store.path.is_file():
        with closing(storage.connect(storage.MEMORY)) as nothing:
            yield nothing
        return
    with store.database.read_transaction(bind_relations=False) as connection:
        yield connection


def _tables_of(store: MarketDataRepository) -> frozenset[str]:
    """The names of a store's own tables; none where the workspace has no such store."""
    with _reading(store) as connection:
        (names,) = storage.first(
            connection.execute(
                "SELECT list(table_name) FROM duckdb_tables()"
                " WHERE database_name = current_database() AND schema_name = 'main'"
            )
        )
    return frozenset(names or ())


def _held(store: MarketDataRepository, tables: Iterable[str]) -> tuple[dict[str, int], int]:
    """How many rows each of these tables holds in a store that has it, and the bytes they take
    together in its file."""
    names = sorted(_tables_of(store).intersection(tables))
    if not names:
        return {}, 0
    # A name anywhere in the statement would attach the lake, so each table goes by its place.
    counts = ", ".join(f"(SELECT count(*) FROM {pending_table(store.path, one)})" for one in names)
    blocks = " UNION ".join(
        "SELECT unnest([block_id] || additional_block_ids) AS one"
        f" FROM pragma_storage_info('{name}')"
        for name in names
    )
    with _reading(store) as connection:
        rows = storage.first(connection.execute(f"SELECT {counts}"))
        (size,) = storage.first(
            connection.execute(
                "SELECT count(*) FILTER (one >= 0) * (SELECT block_size"
                " FROM pragma_database_size() WHERE database_name = current_database())"
                f" FROM ({blocks})"
            )
        )
    return dict(zip(names, map(int, rows), strict=True)), int(size)


def _counted(store: MarketDataRepository) -> dict[str, int] | str:
    """How many rows each of a store's own tables holds, every one of them read; or the table that
    does not read, by name."""
    names = sorted(_tables_of(store))
    try:
        return _count(store, names)
    except duckdb.Error as error:
        return f"{_damaged(store, names)} in {store.path.name} ({type(error).__name__})"


def _damaged(store: MarketDataRepository, names: list[str]) -> str:
    """Which of these tables does not read, found by halves."""
    if len(names) == 1:
        return names[0]
    half = names[: len(names) // 2]
    try:
        _count(store, half)
    except duckdb.Error:
        return _damaged(store, half)
    return _damaged(store, names[len(half) :])


def _count(store: MarketDataRepository, names: list[str]) -> dict[str, int]:
    # A name anywhere in the statement would attach the lake, so each table goes by its place.
    # Every value of every row passes the hash, so a damaged block is met here.
    each = " UNION ALL ".join(
        f"SELECT {at} AS place, count(*) AS held, bit_xor(hash(t)) AS seen"
        f" FROM {pending_table(store.path, name)} t"
        for at, name in enumerate(names)
    )
    if not each:
        return {}
    with _reading(store) as connection:
        counts, _ = storage.first(
            connection.execute(f"SELECT map(list(place), list(held)), bit_xor(seen) FROM ({each})")
        )
    return {names[at]: count for at, count in counts.items()}


def _port() -> StorePort:
    port = history.store()
    if port is None:
        raise DataError(
            "The data root's store does not open here; install the product with its data extra.",
            code="upgrade.refused",
        )
    return port


def _unreadable(what: str) -> str:
    return (
        f"This workspace's store does not read: {what}. Nothing was changed. Restore the workspace"
        " from a backup, or open it with the release that wrote it."
    )


__all__ = ["ROAD", "TARGET", "StoreMove", "owed"]
