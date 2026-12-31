"""Online machine-root backups and verified restoration through the data-layer owners.

Generations hold index, log and catalog snapshots in that order. A catalog can be newer than
its log: restore verifies the saved log head, then uses StorePort's ordinary startup repair.
The repository's shared files/ pool keeps admitted immutable data and blobs once, linked where
its volume allows: nothing rewrites a body in place, so a link holds the bytes a copy would.
Transport, staging, process locks, keychains and installed extensions are not backup inputs.
"""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
import sys
import uuid
from collections.abc import Callable, Iterable, Iterator
from contextlib import ExitStack, closing, contextmanager, suppress
from functools import partial
from pathlib import Path
from typing import Any, Final

import alphalattice.foundation.data_layer.kept_files as kept_files
from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.domain_contracts import spawn
from alphalattice.capabilities.domain_contracts.domain.errors import WorkspaceConflictError
from alphalattice.capabilities.domain_contracts.environment import duckdb_thread_config
from alphalattice.control.workspace_runtime.lock import WorkspaceLock
from alphalattice.foundation.data_layer.array_uses import bodies_let_go
from alphalattice.foundation.data_layer.chain import CHAIN_VERSION, LINKS, fold_segments
from alphalattice.foundation.data_layer.governance import COPYING
from alphalattice.foundation.data_layer.history_runtime import host_duckdb
from alphalattice.foundation.data_layer.log import HostLog, define_in, verify_whole
from alphalattice.foundation.data_layer.root import (
    DATA_ROOT_RESTORED,
    FOLDERS,
    UNMOVED,
    bound_reads,
    catalog,
    catalog_matches,
    copy_body,
    duckdb_session,
    enable_catalog_wal,
    link_body,
    load_extensions,
    make_body_directory,
    publish_body,
    schema_number,
    sql_path,
    sqlite_read_only_uri,
    sync_body,
)
from alphalattice.foundation.data_layer.root import (
    backup_refusal as _refuse,
)
from alphalattice.foundation.data_layer.root import (
    catalog_archive_sources as catalog_archive_sources,
)
from alphalattice.foundation.data_layer.root import (
    catalog_files as catalog_files,
)
from alphalattice.foundation.data_layer.root import (
    catalog_paths as _catalog_paths,
)
from alphalattice.foundation.data_layer.root import (
    catalog_table_files as catalog_table_files,
)
from alphalattice.foundation.data_layer.root import (
    checked_backup_path as _real,
)
from alphalattice.foundation.data_layer.root import (
    portable_body_handle as _handle,
)
from alphalattice.foundation.data_layer.store import StorePort
from alphalattice.foundation.data_layer.upgrade import PROGRESS
from alphalattice.foundation.data_layer.world_tables import WORLD
from alphalattice.kernel import storage
from alphalattice.kernel.clock import utc_now
from alphalattice.kernel.identity import FileDigestTrust, is_blake3
from alphalattice.kernel.storage import host_lease_path

DATABASES: Final = ("log.sqlite", "catalog.sqlite")
MANIFEST_VERSION: Final = 4
READ_VERSIONS: Final = (3, MANIFEST_VERSION)
"""A generation of version 3 names no array body that was let go before it was taken."""
GENERATIONS_KEPT: Final = 7
"""How many generations a machine repository keeps, newest first, as a workspace's backups do:
each new one removes the oldest past it, then every pooled body no kept generation names."""
REPOSITORY_LOCK: Final = "repository.lock"
"""The repository's one writer across processes: every data root's Host may share the machine's
default repository, so a generation's pool writes and publication, and each prune, hold it."""

READS: Final = frozenset(
    {
        "agent.activity",
        "agent.turn",
        "artifact.verified",
        "backup.made",
        "chain.checkpointed",
        "cli.call",
        "clock.correlated",
        "data_root.restored",
        "definition.registered",
        "gen_ai.retrieval",
        "goal.session_bound",
        "host.request",
        "registry.seeded",
        "request.refused",
        "search_memory",
        "tool.call",
        "upgrade.input_facts",
        "workspace.opened",
    }
)
"""The events of a release that was started, asked and read, and wrote nothing a workspace rests
on. Any other event after an upgrade is a write, one that a later release adds included."""
SWEEP: Final = "study_verification_sweep"
"""The one Task a Host begins by itself: it reads the kept studies again and says if one moved."""


def _valid_digest(value: Any) -> bool:
    """Whether a machine backup records a tagged BLAKE3 digest."""
    return isinstance(value, str) and is_blake3(value)


def _file_digest(path: Path) -> str:
    """Stream one immutable file once at this boundary; never load a large body into memory."""
    return FileDigestTrust.fresh_digest(_real(path))


def read_manifest(generation: Path) -> dict[str, Any]:
    """Read a portable generation; malformed paths or a missing saved head refuse by name."""
    path = _real(generation.resolve() / "manifest.json")
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(value, dict) and value.get("version") == 2:
            raise _refuse(
                "schema_mismatch",
                f"{path} uses an earlier backup format. Restore it with the original release.",
            )
        head, files = value["head"], value["files"]
        valid_head = (
            type(head["seq"]) is int
            and head["seq"] >= 0
            and type(head["chain_version"]) is int
            and head["chain_version"] in LINKS
            and isinstance(head["head"], str)
            and (head["head"] == "" if head["seq"] == 0 else is_blake3(head["head"]))
        )
        paths = [entry["path"] for entry in files]
        valid_files = all(
            _handle(entry["path"])
            and type(entry["size"]) is int
            and entry["size"] >= 0
            and _valid_digest(entry["digest"])
            and (
                entry.get("kind") is None
                or (entry.get("kind") == "array" and entry["path"].startswith("blobs/"))
            )
            for entry in files
        ) and len(set(paths)) == len(paths)
        if (
            type(value["version"]) is not int
            or value["version"] not in READ_VERSIONS
            or value["databases"] != list(DATABASES)
            or not valid_head
            or not valid_files
            or not all(
                _valid_digest(body["digest"]) and isinstance(body["use"], str)
                for body in (value["let_go"] if value["version"] == MANIFEST_VERSION else ())
            )
        ):
            raise ValueError("format, saved head or file set")
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise _refuse(
            "backup_manifest_invalid",
            f"machine backup manifest {path} is invalid; use a complete generation",
        ) from error
    return value


def _verify_file(path: Path, entry: dict[str, Any], read: Any = None) -> None:
    """Verify an immutable body by the recorded owner's rule."""
    if _real(path).stat().st_size != entry["size"]:
        raise _refuse(
            "backup_file_changed", f"{path} differs from its sealed bytes; use an intact generation"
        )
    if entry.get("kind") == "array":
        if read is None:
            raise _refuse(
                "backup_manifest_invalid",
                "array backup lacks its saved owner; use a complete generation",
            )
        import alphalattice.foundation.data_layer.arrays as arrays  # lazy: array bodies only

        arrays.verify(
            path.parent.parent, read, entry["digest"], Path(entry["path"]).name, body=path
        )
    elif _file_digest(path) != entry["digest"]:
        raise _refuse(
            "backup_file_changed", f"{path} differs from its sealed bytes; use an intact generation"
        )


def copy_files(
    root: Path,
    pool: Path,
    files: list[dict[str, Any]],
    *,
    read: Any = None,
    link: bool = False,
    sources: dict[str, Path] | None = None,
) -> tuple[str, ...]:
    """Hold only new immutable files and verify every reused or new body against its owner. A
    backup's pool `link`s each where it can (`link_body`); a restore writes independent copies, so
    nothing done to a restored root reaches the generation that recovers it. A body of the pool
    that was damaged is taken from the root again. A handle `sources`
    names is read there (a body a workspace's door holds, `_owners`), every other under `root`."""
    copied = []
    for entry in files:
        handle, kind = entry["path"], entry.get("kind")
        valid = (
            _handle(handle)
            and _valid_digest(entry["digest"])
            and (kind is None or (kind == "array" and handle.startswith("blobs/")))
        )
        if not valid:
            raise _refuse(
                "backup_manifest_invalid", f"machine backup manifest handle {handle!r} is invalid"
            )
        source, target = _real((sources or {}).get(handle) or root / handle), _real(pool / handle)
        if target.exists():
            try:
                _verify_file(target, entry, read)
                continue
            except DataError:
                if not link:
                    raise  # else the pool's own was damaged, and the root's takes its place
        place = link_body if link else copy_body
        place(source, target, verify=partial(_verify_file, entry=entry, read=read))
        copied.append(handle)
    return tuple(copied)


_SNAPSHOT_APART: Final = """
import sqlite3, sys
from contextlib import closing
source, target = sys.argv[1:]
with closing(sqlite3.connect(source, uri=True)) as src, closing(sqlite3.connect(target)) as dst:
    src.backup(dst, pages=128)
    print(dst.execute("PRAGMA journal_mode = DELETE").fetchone()[0])
"""


def _snapshot_apart(source: Path, target: Path) -> None:
    """Copy the live catalog from a process of its own. This process may hold it through
    DuckDB's SQLite: on POSIX a second library's open here truncates the WAL index the engine
    maps and its close drops the engine's locks, where another process's open respects them."""
    paths = [sqlite_read_only_uri(_real(source)), str(_real(target))]
    copied = spawn.run(
        [sys.executable, "-I", "-c", _SNAPSHOT_APART, *paths],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        encoding="utf-8",
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if copied.returncode or copied.stdout.split() != ["delete"]:
        raise sqlite3.OperationalError(f"{source}: {copied.stderr.strip()}")


def _snapshot(source: Path, target: Path) -> None:
    """Copy one committed SQLite state."""
    with (
        closing(sqlite3.connect(sqlite_read_only_uri(_real(source)), uri=True)) as src,
        closing(sqlite3.connect(_real(target))) as dst,
    ):
        src.backup(dst, pages=128)


def _snapshot_catalog(source: Path, target: Path) -> None:
    """Copy a published catalog as one self-contained file."""
    _snapshot(source, target)
    with closing(sqlite3.connect(_real(target))) as copied:
        mode = copied.execute("PRAGMA journal_mode = DELETE").fetchone()
        if mode != ("delete",):
            raise _refuse("backup_unreadable", f"could not finalize catalog snapshot {target}")


def _head(path: Path) -> dict[str, Any]:
    """Verify the entire copied chain and return its actual head and final sequence."""
    with closing(sqlite3.connect(sqlite_read_only_uri(_real(path)), uri=True)) as con:
        con.row_factory = sqlite3.Row
        stored = con.execute(
            "SELECT seq, head, chain_version FROM chain_head WHERE id = 1"
        ).fetchone()
        last = con.execute("SELECT coalesce(max(seq), 0) FROM event").fetchone()[0]
        try:
            valid = verify_whole(con) and (stored[0] if stored else 0) == last
        except KeyError:
            valid = False
        if not valid:
            raise _refuse(
                "backup_chain_broken",
                f"{path} does not verify its whole chain; use an untampered backup",
            )
        return dict(
            zip(
                ("seq", "head", "chain_version"),
                tuple(stored) if stored else (0, "", CHAIN_VERSION),
                strict=True,
            )
        )


def _consistent(machine: Path) -> None:
    """A copied log must never name a snapshot newer than its copied catalog's newest: the
    catalog would be behind the log. A snapshot older than those the catalog keeps, expired by
    StorePort.maintain under the snapshot rule, is not missing."""
    with closing(sqlite3.connect(sqlite_read_only_uri(machine / "log.sqlite"), uri=True)) as con:
        con.execute(
            "ATTACH DATABASE ? AS catalog", (sqlite_read_only_uri(machine / "catalog.sqlite"),)
        )
        absent = con.execute(
            "SELECT a.catalog_snapshot FROM admission a WHERE a.catalog_snapshot >"
            " (SELECT max(snapshot_id) FROM catalog.ducklake_snapshot) LIMIT 1"
        ).fetchone()
        if absent:
            raise _refuse(
                "backup_catalog_behind_log",
                f"{machine} lacks catalog snapshot {absent[0]} named by its log; "
                "take a new ordered backup",
            )


def _walk(folder: Path):
    """Read admitted files; refuse an unreadable folder or aliased child."""
    for parent, directories, files in folder.walk(on_error=_unreadable):
        _real(parent)
        for name in directories:
            _real(parent / name)
        for name in files:
            yield _real(parent / name)


def _unreadable(error: OSError) -> None:
    """Name a source folder which could not be enumerated."""
    raise _refuse(
        "backup_unreadable",
        f"{error.filename} cannot be read; restore access and take a new backup",
    ) from error


def _owners(
    machine: Path, data: Path, owner: Any = None, doors: dict[str, tuple[str, str]] | None = None
) -> dict[str, str | dict[str, str] | None]:
    """The copied catalog's file/body references and copied log's retained blob proofs. Each
    present body a workspace's door holds (data_layer.inputs.DOOR) is no root's own: it goes to
    `doors`, by its handle, with its workspace's folder and its digest."""
    import duckdb  # lazy: the optional data extra reads catalog Evidence body references

    found: dict[str, str | dict[str, str] | None] = dict.fromkeys(
        _catalog_paths(machine / "catalog.sqlite")
    )
    with closing(
        sqlite3.connect(sqlite_read_only_uri(_real(machine / "log.sqlite")), uri=True)
    ) as con:
        profiles = con.execute(
            "SELECT a.artifact_id,a.content_digest,a.body_state,d.name,w.folder,"
            "json_extract(a.shape,'$.place') FROM artifact a "
            "LEFT JOIN definition_name d ON d.definition_id=a.type_id AND d.family='artifact_type' "
            "LEFT JOIN workspace w ON w.workspace_id=json_extract(a.shape,'$.place') "
            "WHERE a.storage='blob'"
        ).fetchall()
    for name, digest, state, kind, folder, place in profiles:
        if place is not None:
            if doors is not None and state == "present" and folder:
                doors["blobs/" + name] = (folder, digest)
        elif state == "present":
            found["blobs/" + name] = (
                {"kind": "array", "digest": digest} if kind == "array" else digest
            )
    collected = {name for name, _, state, *_ in profiles if state == "collected"}
    catalog = sql_path(_real(machine / "catalog.sqlite"))
    location = sql_path(_real(data)) + "/"
    alias = f"backup_{uuid.uuid4().hex}"
    try:
        with closing(
            storage.cursor(owner)
            if owner is not None
            else storage.connect(
                storage.MEMORY,
                config={
                    "autoinstall_known_extensions": False,
                    "autoload_known_extensions": False,
                    **duckdb_thread_config(),
                },
            )
        ) as lake:
            if owner is None:
                load_extensions(lake)
                bound_reads(lake)
            lake.execute(
                f"ATTACH 'ducklake:sqlite:{catalog}' AS {alias} "
                f"(READ_ONLY, DATA_PATH '{location}', OVERRIDE_DATA_PATH true)"
            ).complete()
            try:
                held = catalog_matches(lake, name=alias)
                bodies = " UNION ".join(
                    f"SELECT {column} FROM {alias}.world.{table.name} WHERE {column} IS NOT NULL"
                    for table in WORLD.values()
                    for column in table.bodies
                    if column in held.get(table.name, {})
                )
                for (name,) in lake.execute(bodies).fetchall():
                    if name not in collected:
                        found.setdefault("blobs/" + name, None)
            finally:
                if owner is not None:
                    lake.execute(f"DETACH {alias}").complete()
    except duckdb.Error as error:
        raise _refuse(
            "backup_unreadable", f"{machine} cannot read its body owners; use an intact backup"
        ) from error
    if any(
        not _handle(path)
        or (
            not _valid_digest(digest.get("digest"))
            if isinstance(digest, dict)
            else digest is not None and not _valid_digest(digest)
        )
        for path, digest in found.items()
    ):
        raise _refuse(
            "backup_manifest_invalid",
            f"{machine} has an unsafe path or unreadable owner digest; repair its owner",
        )
    return found


def _files(root: Path, machine: Path, owner: Any) -> tuple[list[dict[str, Any]], dict[str, Path]]:
    """Seal the owners' required files, the admitted blob store and each body a workspace's door
    holds while its folder does, without changing identities; with where each door body lies."""
    from alphalattice.foundation.data_layer.inputs import DOOR  # lazy: BLAKE3

    doors: dict[str, tuple[str, str]] = {}
    owners: dict[str, Any] = _owners(machine, root / "data", owner, doors)
    housed = {h: Path(folder) / DOOR / h for h, (folder, _digest) in doors.items()}
    housed = {handle: path for handle, path in housed.items() if path.is_file()}
    owners |= {handle: doors[handle][1] for handle in housed}
    handles = set(owners) | {path.relative_to(root).as_posix() for path in _walk(root / "blobs")}
    files = []
    for handle in sorted(handles):
        owner, path = owners.get(handle), housed.get(handle) or root / handle
        proof = owner if isinstance(owner, dict) else {"digest": owner or _file_digest(path)}
        files.append({"path": handle, "size": _real(path).stat().st_size, **proof})
    return files, housed


def backup_data_root(
    root: Path, repository: Path, *, written: Callable[[int], None] | None = None
) -> Path:
    """Snapshot index, log, catalog and admitted files; return the published generation. No
    collection removes a body the snapshot names while it copies (governance.COPYING)."""
    with COPYING, ExitStack() as writer:
        root, repository = root.resolve(), repository.resolve()
        if repository.is_relative_to(root):
            raise _refuse(
                "backup_overlaps_root",
                f"{repository} is inside {root}; choose an external backup repository",
            )
        owner = host_duckdb(root)
        catalog(root, owner=owner)  # a backup is a use of the catalog
        generations, pool = repository / "generations", repository / "files"
        name = uuid.uuid4().hex
        partial, generation = generations / ("." + name + ".partial"), generations / name
        try:
            writer.enter_context(WorkspaceLock(_real(repository / REPOSITORY_LOCK)))
        except WorkspaceConflictError as error:
            raise _refuse(
                "backup_repository_busy",
                f"another Host is writing machine backups to {repository}; retry once it ends",
            ) from error
        try:
            make_body_directory(_real(generations))
            for folder in ("data", "blobs"):
                make_body_directory(_real(pool / folder))
            make_body_directory(partial / "machine")
            snapshot_bytes = 0
            for database in DATABASES:
                saved = partial / "machine" / database
                copy = _snapshot_apart if database == "catalog.sqlite" else _snapshot
                copy(root / "machine" / database, saved)
                if os.name != "nt":
                    sync_body(saved)
                if written is not None:
                    snapshot_bytes += saved.stat().st_size
                    written(snapshot_bytes)
            head = _head(partial / "machine/log.sqlite")
            _consistent(partial / "machine")
            files, sources = _files(root, partial / "machine", owner)
            with closing(
                sqlite3.connect(sqlite_read_only_uri(partial / "machine/log.sqlite"), uri=True)
            ) as saved_log:

                def read(sql: str, args: tuple[Any, ...]) -> list[Any]:
                    return saved_log.execute(sql, args).fetchall()

                copied = copy_files(root, pool, files, read=read, link=True, sources=sources)
                let_go = [
                    {"digest": body.digest, "use": body.use, "size": body.size_bytes}
                    for body in bodies_let_go(read)
                ]
                first = read("SELECT event_id FROM event ORDER BY seq LIMIT 1", ())
            manifest = dict(
                version=MANIFEST_VERSION,
                databases=list(DATABASES),
                head=head,
                created_at=utc_now().isoformat(),
                of={"root": str(root), "began": first[0][0] if first else None},
                copied_files=list(copied),
                files=files,
                let_go=let_go,
            )
            (partial / "manifest.json").write_text(
                json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
            )
            publish_body(partial, generation, manifest="manifest.json")
            with suppress(OSError):  # the generation stands; the next prune removes the rest
                _prune(repository, GENERATIONS_KEPT)
            return generation
        except (OSError, sqlite3.Error) as error:
            raise _refuse(
                "backup_unreadable",
                f"machine backup of {root} could not copy {error}; restore access and retry",
            ) from error
        finally:
            if partial.exists():
                shutil.rmtree(partial)


def machine_generations(repository: Path) -> list[Path]:
    """The repository's published generations, newest first (a partial is `.<name>`)."""
    generations = repository / "generations"
    named = (
        [p for p in generations.iterdir() if p.is_dir() and not p.name.startswith(".")]
        if generations.is_dir()
        else []
    )
    return sorted(named, key=lambda path: path.stat().st_mtime, reverse=True)


def before_the_move(repository: Path, root: Path) -> Path | None:
    """The newest backup an upgrade of this data root began with while no workspace of it had moved
    its own tables here, by the root's own log: the one way back to a release that refuses the root
    since. None where none is left, as for a root that never was an earlier release's, and where the
    root itself is gone."""
    log = root.resolve() / "machine/log.sqlite"
    if not log.is_file():
        return None
    begun = "SELECT attrs ->> '$.backups.machine.generation' AS one FROM event WHERE type = ?"
    begun += " AND attrs ->> '$.kind' = 'started' ORDER BY seq DESC"
    begun = f"SELECT json_group_array(one) FROM ({begun}) WHERE one IS NOT NULL"
    with closing(sqlite3.connect(sqlite_read_only_uri(_real(log)), uri=True)) as told:
        ((paths,),) = told.execute(begun, (PROGRESS,))
    named = [Path(one).name.partition(".")[0] for one in json.loads(paths)]
    # One rewritten since goes by the next of its names (`_successor`).
    held = {one.name.partition(".")[0]: one for one in machine_generations(repository)}
    for one in named:
        if one in held and _unmoved(held[one], required=True):
            return held[one]
    return None


def written_since(log: Path, tail: int) -> int | None:
    """When the release that upgraded this data root first wrote (`first_write`), by the events of
    its log past `tail`."""
    asked = (
        "SELECT type, subject_id, attrs ->> '$.kind', attrs ->> '$.type', occurred_us FROM event"
        " WHERE seq > ? OR (type = 'task.requested' AND attrs ->> '$.type' = ?) ORDER BY seq"
    )
    with closing(sqlite3.connect(sqlite_read_only_uri(_real(log)), uri=True)) as reader:
        return first_write(reader.execute(asked, (tail, SWEEP)))


def first_write(
    events: Iterable[tuple[str, str | None, str | None, str | None, int]],
) -> int | None:
    """The time of the first write after an upgrade was begun; None while the release has only
    been started, asked and read, or where none was begun. What an upgrade itself writes, from
    its start to its end, is the move of what was there.

    Args:
        events: Each event's type, subject, `kind` and `type`, and its time, in order.
    """
    begun, running, sweeps = False, set[str | None](), set[str | None]()
    for name, subject, kind, task, at in events:
        if name == PROGRESS:
            begun |= kind == "started"
            (running.discard if kind in {"completed", "ended"} else running.add)(subject)
        elif name == "task.requested" and task == SWEEP:
            sweeps.add(subject)
        elif begun and not running and name not in READS and subject not in sweeps:
            return int(at)
    return None


def _unmoved(generation: Path, *, required: bool = False) -> bool:
    """Whether a generation is of a data root the releases before the move open."""
    log = _real(generation / "machine/log.sqlite")
    if not required:
        return log.is_file() and schema_number(log) == UNMOVED
    try:
        number = schema_number(log)
    except OSError as error:
        raise _refuse(
            "backup_unreadable", f"could not read the saved log in {generation}"
        ) from error
    if number is None:
        raise _refuse("backup_unreadable", f"could not read the saved log in {generation}")
    return number == UNMOVED


def return_backup_tail(generation: Path, log: Path | None) -> tuple[int, int] | None:
    """Read the saved tail. When the prior root stands, require that same event in its log."""
    saved = sqlite_read_only_uri(_real(generation / "machine/log.sqlite"))
    try:
        with closing(sqlite3.connect(saved, uri=True)) as reader:
            newest = "SELECT seq, event_id, occurred_us FROM event ORDER BY seq DESC LIMIT 1"
            tail = next(reader.execute(newest), None)
    except (OSError, sqlite3.Error) as error:
        raise _refuse(
            "backup_unreadable", f"could not read the saved log in {generation}"
        ) from error
    if tail is None:
        if log is None:
            return 0, 0
        raise _refuse("backup_unreadable", f"the saved log in {generation} has no lineage event")
    seq, event, occurred = tail
    if log is not None:
        with closing(sqlite3.connect(sqlite_read_only_uri(_real(log)), uri=True)) as reader:
            same = reader.execute("SELECT event_id FROM event WHERE seq = ?", (seq,))
            if next(same, None) != (event,):
                return None
    return int(seq), int(occurred)


def _kept_of(named: list[Path], kept: int) -> list[Path]:
    """The newest `kept`, and past them the last of each data root from before the move: without it
    nothing leads back to the release before. One of these that does not read refuses by name, as a
    kept one does, since it may be that one."""
    held = named[:kept]
    whose: list[Any] = []
    for one in named:
        if _unmoved(one) and (of := read_manifest(one).get("of")) not in whose:
            whose.append(of)
            held += [] if one in held else [one]
    return held


def keep_generations(repository: Path, kept: int = GENERATIONS_KEPT) -> list[Path]:
    """Keep the newest `kept` generations, with the last from before the move (`_kept_of`), and
    remove the rest, then each pooled body no kept generation names; return the kept ones, newest
    first. Each path it opens, reads or removes is
    admitted first (`_prune`). It holds the repository's lock, and a repository another Host is
    writing is left for the next one. A removal that fails is raised."""
    repository = repository.resolve()
    if not (repository / "generations").is_dir():
        return []
    try:
        with COPYING, WorkspaceLock(_real(repository / REPOSITORY_LOCK)):
            _prune(repository, kept)
    except WorkspaceConflictError:
        pass  # another Host is writing it: its own prune follows
    return _kept_of(machine_generations(repository), kept)


def _prune(repository: Path, kept: int) -> None:
    """Under the repository's lock: each generation not kept (`_kept_of`), then each pooled file no
    kept one names. Every path it reads or removes is admitted first, as the writer admits it
    (`_real`, `_walk`): the generations folder before it is listed, each generation and all it
    holds, each kept manifest and the pool. An aliased or unreadable one, or a kept manifest that
    cannot be read, refuses by name with nothing removed; a removal that fails is raised there,
    keeping the rest for the next one."""
    root = _real(repository)
    _real(root / "generations")
    named = [_real(path) for path in machine_generations(root)]
    held = _kept_of(named, kept)
    gone = [old for old in named if old not in held]
    for old in gone:
        list(_walk(old))
    handles = {e["path"] for path in held for e in read_manifest(path)["files"]}
    pool = _real(root / "files")
    unnamed = [
        path
        for path in (_walk(pool) if pool.is_dir() else ())
        if path.relative_to(pool).as_posix() not in handles
    ]
    for old in gone:
        shutil.rmtree(old)
    for path in unnamed:
        path.unlink()


def generations_naming(repository: Path, workspace_id: str, inside: str) -> list[Path]:
    """The generations that hold a workspace's kept files under `inside` or a body only they had."""
    return [
        path
        for path in machine_generations(repository.resolve())
        if any(_alone(path, workspace_id, inside))
    ]


def _alone(generation: Path, workspace_id: str, inside: str) -> kept_files.Alone:
    with generation_reads(generation) as (_pool, read):
        return kept_files.alone(read, workspace_id, inside)


def forget_in_generations(repository: Path, workspace_id: str, inside: str) -> int:
    """Take a workspace's kept files under `inside` out of every generation that holds them, which
    is then what a backup taken after they were forgotten holds: its log says so by the events any
    release reads, so it restores as before. Each is written beside the old one, with its age and
    the next of its names (`<name>.1`), and then takes its place; one that a stop left beside its
    successor goes first at the next pass. Returns how many held them.

    Raises:
        DataError: `data_layer.backup_repository_busy` while another Host writes there, or what
            keeps a generation from being read; those already rewritten stay so.
    """
    repository = repository.resolve()
    if not (repository / "generations").is_dir():
        return 0
    try:
        with WorkspaceLock(_real(repository / REPOSITORY_LOCK)):
            for path in machine_generations(repository):
                if _successor(path).exists():
                    shutil.rmtree(path)
            found = generations_naming(repository, workspace_id, inside)
            for generation in found:
                _rewrite_without(generation, workspace_id, inside)
            _prune(repository, GENERATIONS_KEPT)
            return len(found)
    except WorkspaceConflictError as error:
        raise _refuse(
            "backup_repository_busy",
            f"another Host is writing machine backups to {repository}; retry once it ends",
        ) from error
    except (OSError, sqlite3.Error) as error:
        raise _refuse(
            "backup_unreadable",
            f"a machine backup in {repository} could not be rewritten: {error}; restore access "
            "and retry",
        ) from error


def _successor(generation: Path) -> Path:
    """What stands for a generation once files were taken out of it."""
    name, _, number = generation.name.partition(".")
    return generation.with_name(f"{name}.{int(number or 0) + 1}")


def _rewrite_without(generation: Path, workspace_id: str, inside: str) -> None:
    """Its catalog stays as it was, and its log's copy forgets. That copy's whole chain is proved
    before it takes the old one's place, since nothing else may read it before a restore."""
    manifest, age = read_manifest(generation), generation.stat()
    target = _successor(generation)
    partial = generation.with_name(f".{uuid.uuid4().hex}.partial")
    try:
        make_body_directory(partial / "machine")
        catalog_file, log_file = (f"machine/{one}" for one in ("catalog.sqlite", "log.sqlite"))
        link_body(_real(generation / catalog_file), _real(partial / catalog_file))
        _snapshot(generation / log_file, partial / log_file)
        with HostLog.open(partial) as log:
            gone = {f"blobs/{one}" for one in kept_files.forget(log, workspace_id, inside)}
            [head] = log.read("SELECT seq, head, chain_version FROM chain_head WHERE id = 1")
            with log.reading() as saved:
                if not verify_whole(saved):
                    raise _refuse(
                        "backup_chain_broken",
                        f"{generation} does not verify its whole chain; use an untampered backup",
                    )
        host_lease_path(partial).unlink(missing_ok=True)
        files = [entry for entry in manifest["files"] if entry["path"] not in gone]
        copied = [handle for handle in manifest["copied_files"] if handle not in gone]
        told = manifest | {"head": dict(head), "files": files, "copied_files": copied}
        sync_body(partial / log_file)
        (partial / "manifest.json").write_text(json.dumps(told, indent=2) + "\n", encoding="utf-8")
        os.utime(partial, ns=(age.st_atime_ns, age.st_mtime_ns))  # its place among the others
        publish_body(partial, target, manifest="manifest.json")
        shutil.rmtree(generation)
    finally:
        if partial.exists():
            shutil.rmtree(partial)


def relocate_catalog(catalog: Path, data: Path) -> None:
    """Relocate the restored catalog's global data path, and its files scheduled for deletion
    with it: DuckLake records those absolute, so one under the old data path is re-rooted as a
    path relative to the data path, and one outside it, a folder the catalog was moved from
    before, is dropped. A relocated root's cleanup then never deletes outside its own folder."""
    with closing(sqlite3.connect(catalog, isolation_level=None)) as con, storage.transaction(con):
        old = con.execute(
            "SELECT max(value), count(*) FROM ducklake_metadata"
            " WHERE key = 'data_path' AND scope IS NULL"
        ).fetchone()
        if old is None or old[1] != 1 or not isinstance(old[0], str):
            raise _refuse(
                "backup_catalog_invalid",
                f"{catalog} lacks one global data path; use an intact backup",
            )
        prefix = old[0].replace("\\", "/").rstrip("/") + "/"
        posix = r"replace(path, '\', '/')"  # SQLite reads a backslash in a string as itself
        under = f"substr({posix}, 1, length(?1)) = ?1"
        con.execute(
            "UPDATE ducklake_files_scheduled_for_deletion"
            f" SET path = substr({posix}, length(?1) + 1), path_is_relative = true"
            f" WHERE NOT path_is_relative AND {under}",
            (prefix,),
        )
        con.execute(
            f"DELETE FROM ducklake_files_scheduled_for_deletion WHERE NOT path_is_relative"
            f" AND NOT ({under})",
            (prefix,),
        )
        con.execute(
            "UPDATE ducklake_metadata SET value = ? WHERE key = 'data_path' AND scope IS NULL",
            (data.as_posix() + "/",),
        )


def _verified_manifest(
    generation: Path, owner: Any = None, doors: dict[str, tuple[str, str]] | None = None
) -> dict[str, Any]:
    """The saved chain and owner-derived file set, shared by verification and restoration; the
    bodies workspaces' doors hold go to `doors` (`_owners`)."""
    generation = generation.resolve()
    manifest = read_manifest(generation)
    try:
        if _head(generation / "machine/log.sqlite") != manifest["head"]:
            raise _refuse(
                "backup_chain_broken",
                f"{generation} does not match its saved chain head; use an untampered backup",
            )
        _consistent(generation / "machine")
        pool = generation.parent.parent / "files"
        owners = _owners(generation / "machine", pool / "data", owner, doors)
        listed = {entry["path"]: entry for entry in manifest["files"]}
        if missing := owners.keys() - listed.keys():
            raise _refuse(
                "backup_manifest_invalid",
                f"{generation} omits required file {min(missing)}; use a complete generation",
            )
        if any(
            (listed[path].get("kind") != "array" or listed[path]["digest"] != digest["digest"])
            if isinstance(digest, dict)
            else (
                listed[path].get("kind") is not None
                or (digest is not None and digest != listed[path]["digest"])
            )
            for path, digest in owners.items()
        ):
            raise _refuse(
                "backup_file_changed",
                f"{generation} differs from its owner's digest; use an intact generation",
            )
        if any(
            entry.get("kind") == "array" and not isinstance(owners.get(path), dict)
            for path, entry in listed.items()
        ):
            raise _refuse(
                "backup_manifest_invalid",
                f"{generation} names an unowned array; use a complete generation",
            )
    except (OSError, sqlite3.Error) as error:
        raise _refuse(
            "backup_unreadable",
            f"{generation / 'machine'} cannot be verified; use an intact backup",
        ) from error
    return manifest


def verify_data_root(
    generation: Path,
    *,
    source: Path | None = None,
    pre_upgrade_head: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Verify the chain, complete file set and sealed bytes without restoring or writing.

    First admission requires the source's current head. Resume may retain a prefix only when
    it is the exact pre-upgrade head already recorded by the upgrade's progress owner.
    """
    generation = generation.resolve()
    manifest = _verified_manifest(generation, None if source is None else host_duckdb(source))
    try:
        pool = generation.parent.parent / "files"
        with closing(
            sqlite3.connect(
                sqlite_read_only_uri(_real(generation / "machine/log.sqlite")), uri=True
            )
        ) as saved_log:
            for entry in manifest["files"]:
                _verify_file(
                    pool / entry["path"],
                    entry,
                    lambda sql, args: saved_log.execute(sql, args).fetchall(),
                )
        if source is not None:
            saved = manifest["head"]
            if pre_upgrade_head is not None and saved != pre_upgrade_head:
                raise _refuse(
                    "backup_chain_broken",
                    f"{generation} differs from the recorded pre-upgrade head; "
                    "supply the recorded backup generation before resuming",
                )
            path = _real(source.resolve() / "machine/log.sqlite")
            with closing(sqlite3.connect(sqlite_read_only_uri(path), uri=True)) as con:
                con.row_factory = sqlite3.Row
                events = con.execute(
                    "SELECT * FROM event WHERE seq <= ? ORDER BY seq", (saved["seq"],)
                )
                bounds = con.execute(
                    "SELECT seq, chain_version FROM chain_checkpoint WHERE seq <= ? ORDER BY seq",
                    (saved["seq"],),
                ).fetchall()
                head = fold_segments(
                    events, [(row[0], row[1]) for row in bounds], saved["chain_version"]
                )
                last = con.execute(
                    "SELECT max(seq) FROM event WHERE seq <= ?", (saved["seq"],)
                ).fetchone()[0]
                if not saved["seq"] or last != saved["seq"] or head != saved["head"]:
                    raise _refuse(
                        "backup_chain_broken",
                        f"{generation} is not a backup of {source}; "
                        "choose that root's verified backup",
                    )
                if (
                    pre_upgrade_head is None
                    and con.execute("SELECT max(seq) FROM event").fetchone()[0] != saved["seq"]
                ):
                    raise _refuse(
                        "backup_chain_broken",
                        f"{generation} is not the current pre-upgrade head of {source}; "
                        "create a fresh backup before starting the upgrade",
                    )
    except (OSError, sqlite3.Error) as error:
        raise _refuse(
            "backup_unreadable",
            f"{generation / 'machine'} cannot be verified; use an intact backup",
        ) from error
    return manifest


@contextmanager
def generation_reads(generation: Path) -> Iterator[tuple[Path, Any]]:
    """A generation as a restore reads it, in place: its pooled files, laid out as a data root's
    `data/` and `blobs/`, and a read of its saved log. Verify the generation first."""
    saved = sqlite_read_only_uri(_real(generation.resolve() / "machine/log.sqlite"))
    with closing(sqlite3.connect(saved, uri=True)) as log:

        def read(sql: str, args: tuple[Any, ...] = ()) -> list[Any]:
            return log.execute(sql, args).fetchall()

        yield generation.resolve().parent.parent / "files", read


def last_event(log: Path) -> tuple[int, int]:
    """A log's last event, by its place and when it happened in microseconds; zeros where it has
    none."""
    with closing(sqlite3.connect(sqlite_read_only_uri(_real(log)), uri=True)) as reader:
        held = "SELECT seq, occurred_us FROM event ORDER BY seq DESC LIMIT 1"
        return next(reader.execute(held), (0, 0))


def record_data_root_restored(log: HostLog, backup_cutoff_us: int) -> None:
    """Record the gap after this backup while the restored live root is still staged."""
    with log.unit() as con:
        define_in(
            log,
            con,
            "event_type",
            DATA_ROOT_RESTORED,
            "The machine's data root returned to the recording cutoff of a backup.",
            {
                "work": False,
                "subject": None,
                "required": ["backup_cutoff_us"],
                "text": "none",
                "durable": True,
            },
            workspace=None,
        )
        log.record(DATA_ROOT_RESTORED, attrs={"backup_cutoff_us": backup_cutoff_us}, durable=True)


def restore_data_root(generation: Path, target: Path) -> Path:
    """Verify a generation, restore into a fresh root and run the existing owed-event repair.

    Raises:
        DataError: The generation does not verify, or the target stands.
    """
    target = Path(os.path.abspath(target))
    if os.path.lexists(target):
        raise _refuse("restore_target_exists", f"{target} exists; restore into a fresh root")
    partial = staging_beside(target)
    with staged_data_root(generation, target, partial):
        if os.path.lexists(target):
            raise _refuse("restore_target_exists", f"{target} exists; restore into a fresh root")
        os.rename(partial, target)
    return target


def staging_beside(target: Path) -> Path:
    """A new name beside a data root for one that is restored to take its place."""
    return target.with_name(f".{target.name}.{uuid.uuid4().hex}.restore")


@contextmanager
def staged_data_root(
    generation: Path, target: Path, partial: Path, *, live: bool = False
) -> Iterator[tuple[int, int]]:
    """A generation, verified and restored whole at `partial`, ready to be renamed to `target`;
    what is still at `partial` at the end is removed. Yield the copied log's tail before repair or
    recording the return boundary. A failure inside is told as the restore's.

    Raises:
        DataError: The generation does not verify, or could not be copied.
    """
    import duckdb  # lazy: only restore opens the optional data extra's DuckDB reader

    generation = generation.resolve()
    doors: dict[str, tuple[str, str]] = {}  # each stays at its door
    manifest = _verified_manifest(generation, doors=doors)
    pool = generation.parent.parent / "files"
    ready = False
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        partial.mkdir()
        for folder in FOLDERS:
            (partial / folder).mkdir()
        for database in DATABASES:
            copy = _snapshot_catalog if database == "catalog.sqlite" else _snapshot
            copy(generation / "machine" / database, partial / "machine" / database)
        backup_tail = last_event(partial / "machine/log.sqlite")
        with closing(
            sqlite3.connect(
                sqlite_read_only_uri(_real(generation / "machine/log.sqlite")), uri=True
            )
        ) as saved_log:

            def read_owner(sql: str, args: tuple[object, ...]) -> list[Any]:
                return saved_log.execute(sql, args).fetchall()

            for entry in manifest["files"]:
                if entry["path"] in doors:
                    _verify_file(pool / entry["path"], entry, read_owner)
            copy_files(
                pool,
                partial,
                [entry for entry in manifest["files"] if entry["path"] not in doors],
                read=read_owner,
            )
        relocate_catalog(partial / "machine/catalog.sqlite", partial / "data")
        enable_catalog_wal(partial)
        with HostLog.open(partial) as log:
            owner = duckdb_session(partial)
            if owner is None:
                raise _refuse("backup_unreadable", "restore needs the installed DuckLake extension")
            with closing(owner), closing(StorePort.open(partial, log, owner=owner)):
                pass
            if live:
                record_data_root_restored(log, backup_tail[1])
        relocate_catalog(partial / "machine/catalog.sqlite", target / "data")
        ready = True
        yield backup_tail
    except (OSError, sqlite3.Error, duckdb.Error) as error:
        if ready:
            raise
        raise _refuse(
            "backup_unreadable",
            f"machine restore from {generation} could not copy {error}; use an intact backup",
        ) from error
    finally:
        if partial.exists():
            shutil.rmtree(partial)
