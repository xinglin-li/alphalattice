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
import uuid
from collections import Counter
from collections.abc import Iterable, Iterator
from contextlib import ExitStack, closing, contextmanager, suppress
from functools import partial
from pathlib import Path, PurePosixPath
from typing import Any, Final

from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.domain_contracts.domain.errors import WorkspaceConflictError
from alphalattice.capabilities.domain_contracts.environment import duckdb_thread_config
from alphalattice.control.workspace_runtime.lock import WorkspaceLock
from alphalattice.foundation.data_layer.chain import CHAIN_VERSION, LINKS, fold_segments
from alphalattice.foundation.data_layer.governance import COPYING
from alphalattice.foundation.data_layer.history_runtime import host_duckdb
from alphalattice.foundation.data_layer.log import HostLog, verify_whole
from alphalattice.foundation.data_layer.root import (
    FOLDERS,
    bound_reads,
    catalog,
    copy_body,
    duckdb_session,
    enable_catalog_wal,
    link_body,
    load_extensions,
    make_body_directory,
    publish_body,
    sql_path,
    sqlite_read_only_uri,
    sync_body,
)
from alphalattice.foundation.data_layer.store import StorePort, owed_events
from alphalattice.kernel import storage
from alphalattice.kernel.clock import utc_now
from alphalattice.kernel.identity import FileDigestTrust, is_blake3

DATABASES: Final = ("log.sqlite", "catalog.sqlite")
MANIFEST_VERSION: Final = 3
GENERATIONS_KEPT: Final = 7
"""How many generations a machine repository keeps, newest first, as a workspace's backups do:
each new one removes the oldest past it, then every pooled body no kept generation names."""
REPOSITORY_LOCK: Final = "repository.lock"
"""The repository's one writer across processes: every data root's Host may share the machine's
default repository, so a generation's pool writes and publication, and each prune, hold it."""


def _valid_digest(value: Any) -> bool:
    """Whether a machine backup records a tagged BLAKE3 digest."""
    return isinstance(value, str) and is_blake3(value)


def _file_digest(path: Path) -> str:
    """Stream one immutable file once at this boundary; never load a large body into memory."""
    return FileDigestTrust.fresh_digest(_real(path))


def _refuse(code: str, message: str) -> DataError:
    """A named data-layer refusal, without any copied content in its diagnostic."""
    return DataError(message, code=f"data_layer.{code}")


def _real(path: Path) -> Path:
    """Refuse a file or directory redirected away from its admitted path."""
    if path.resolve() != path.absolute():
        raise _refuse("backup_path_aliased", f"{path} is aliased; use its admitted real path")
    return path


def _handle(value: Any) -> bool:
    """Whether a portable manifest handle names only admitted data or blob storage."""
    if not isinstance(value, str) or "\\" in value or ":" in value or "\0" in value:
        return False
    parts = PurePosixPath(value).parts
    return bool(
        len(parts) > 1
        and parts[0] in {"data", "blobs"}
        and ".." not in parts
        and PurePosixPath(value).as_posix() == value
    )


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
            or value["version"] != MANIFEST_VERSION
            or value["databases"] != list(DATABASES)
            or not valid_head
            or not valid_files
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
    nothing done to a restored root reaches the generation that recovers it. A handle `sources`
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
            _verify_file(target, entry, read)
            continue
        place = link_body if link else copy_body
        place(source, target, verify=partial(_verify_file, entry=entry, read=read))
        copied.append(handle)
    return tuple(copied)


def _snapshot(source: Path, target: Path) -> None:
    """Copy one committed SQLite state. A published catalog is one self-contained file."""
    with (
        closing(sqlite3.connect(sqlite_read_only_uri(_real(source)), uri=True)) as src,
        closing(sqlite3.connect(_real(target))) as dst,
    ):
        src.backup(dst, pages=128)
        if target.name == "catalog.sqlite":
            mode = dst.execute("PRAGMA journal_mode = DELETE").fetchone()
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


_FILE_PARTS: Final = "s.path,s.path_is_relative,t.path,t.path_is_relative,f.path,f.path_is_relative"
_REFERENCED: Final = (
    " FROM ducklake_{table} f "
    "LEFT JOIN ducklake_table t ON t.table_id=f.table_id "
    "AND t.begin_snapshot<=f.begin_snapshot "
    "AND (t.end_snapshot IS NULL OR t.end_snapshot>f.begin_snapshot) "
    "LEFT JOIN ducklake_schema s ON s.schema_id=t.schema_id "
    "AND s.begin_snapshot<=f.begin_snapshot "
    "AND (s.end_snapshot IS NULL OR s.end_snapshot>f.begin_snapshot)"
)


def _catalog_data_path(con: sqlite3.Connection, catalog: Path) -> PurePosixPath:
    bases = con.execute(
        "SELECT value FROM ducklake_metadata WHERE key='data_path' AND scope IS NULL"
    ).fetchall()
    if len(bases) != 1 or not isinstance(bases[0][0], str):
        raise _refuse(
            "backup_catalog_invalid", f"{catalog} lacks one data path; use an intact backup"
        )
    return PurePosixPath(bases[0][0].replace("\\", "/"))


def catalog_table_files(catalog: Path) -> dict[str, tuple[str, ...]]:
    """Name retained files by their registering table."""
    with closing(sqlite3.connect(sqlite_read_only_uri(_real(catalog)), uri=True)) as con:
        return _catalog_table_files(con, catalog)


def catalog_archive_sources(
    catalog: Path, tables: tuple[str, ...]
) -> tuple[tuple[tuple[int, ...], ...], dict[str, tuple[str, ...]]] | None:
    """Bind archive artifacts to the files of their committed admissions."""
    with (
        closing(sqlite3.connect(sqlite_read_only_uri(_real(catalog)), uri=True)) as con,
        storage.transaction(con, begin="BEGIN"),
    ):
        bindings = tuple(
            con.execute(
                "SELECT s.schema_id, t.table_id, t.begin_snapshot"
                " FROM ducklake_table t JOIN ducklake_schema s USING (schema_id)"
                " WHERE t.end_snapshot IS NULL AND s.end_snapshot IS NULL"
                " AND s.schema_name || '.' || t.table_name IN (SELECT value FROM json_each(?))"
                " ORDER BY s.schema_name, t.table_name",
                (json.dumps(tables),),
            )
        )
        if len(bindings) != len(tables) or any(
            _catalog_file_rows(con, catalog, "delete_file", tables)
        ):
            return None
        inlined = con.execute(
            "SELECT DISTINCT table_name FROM ducklake_inlined_data_tables"
            " WHERE table_id IN (SELECT value FROM json_each(?))",
            (json.dumps([table_id for _, table_id, _ in bindings]),),
        )
        for (name,) in inlined:
            if not isinstance(name, str) or not name or "\0" in name:
                raise _refuse("backup_catalog_invalid", f"{catalog} has an invalid inline table")
            quoted = name.replace('"', '""')
            # A registration may name an empty table even when DuckLake inlining is disabled.
            if con.execute(f'SELECT 1 FROM main."{quoted}" LIMIT 1').fetchmany(1):
                return None
        paths: dict[int, set[str]] = {}
        counts: dict[int, Counter[str]] = {}
        for name, snapshot, count, path in _catalog_file_rows(con, catalog, "data_file", tables):
            paths.setdefault(snapshot, set()).add(path)
            counts.setdefault(snapshot, Counter())[name.removeprefix("results.")] += count
        rows = con.execute(
            "SELECT snapshot_id, commit_extra_info FROM ducklake_snapshot_changes"
            " WHERE commit_message = 'admission' AND commit_extra_info IS NOT NULL"
            " AND snapshot_id IN (SELECT value FROM json_each(?))",
            (json.dumps(list(paths)),),
        )
        by_artifact: dict[str, set[str]] = {}
        observed: set[int] = set()
        for snapshot, info in rows:
            admitted: Counter[str] = Counter()
            for event in owed_events(info):
                attrs = json.loads(event["attrs"])
                written = attrs.get("tables", {})
                if counts[snapshot].keys().isdisjoint(written):
                    continue
                # The archive writer admits both coordinate tables with the same artifact IDs.
                if (
                    event["type"] != "admission.committed"
                    or written.keys() != counts[snapshot].keys()
                ):
                    return None
                artifacts = attrs.get("artifact_ids")
                if not artifacts:
                    return None
                admitted.update(written)
                for artifact_id in artifacts:
                    by_artifact.setdefault(artifact_id, set()).update(paths[snapshot])
            if admitted != counts[snapshot] or len(admitted) != len(tables):
                return None
            observed.add(snapshot)
        if observed != paths.keys():
            return None
    return bindings, {artifact: tuple(sorted(files)) for artifact, files in by_artifact.items()}


def _catalog_table_files(
    con: sqlite3.Connection, catalog: Path, active_tables: tuple[str, ...] = ()
) -> dict[str, tuple[str, ...]]:
    tables: dict[str, set[str]] = {}
    for kind in ("data_file", "delete_file"):
        for name, _, _, path in _catalog_file_rows(con, catalog, kind, active_tables):
            tables.setdefault(path, set()).add(name)
    return {path: tuple(sorted(names)) for path, names in sorted(tables.items())}


def _catalog_file_rows(
    con: sqlite3.Connection, catalog: Path, kind: str, active_tables: tuple[str, ...]
) -> Iterator[tuple[str, int, int, str]]:
    """Read the catalog's physical file paths and the snapshots that admitted them."""
    base = _catalog_data_path(con, catalog)
    selected = (
        " WHERE f.end_snapshot IS NULL AND s.schema_name || '.' || t.table_name IN"
        " (SELECT value FROM json_each(?))"
        if active_tables
        else ""
    )
    count = "f.record_count" if kind == "data_file" else "f.delete_count"
    rows = con.execute(
        f"SELECT s.schema_name,t.table_name,f.begin_snapshot,{count},"
        + _FILE_PARTS
        + _REFERENCED.format(table=kind)
        + selected,
        (json.dumps(active_tables),) if active_tables else (),
    )
    for schema, table, snapshot, records, *parts in rows:
        found: set[str] = set()
        if refused := catalog_files((tuple(parts),), base, catalog, found):
            raise _refuse(*refused)
        (path,) = found
        yield f"{schema}.{table}", snapshot, records, path


def _catalog_paths(catalog: Path) -> set[str]:
    """Resolve the copied catalog's paths at each file's creation snapshot, including history.

    A refusal is raised only once the connection and its cursors are closed, so it leaves no
    open handle on the copied catalog (Windows cannot remove an open file). A file scheduled for
    deletion outside the data path belongs to the folder the catalog was moved from; it is not
    one of this root's files and is never followed (``relocate_catalog`` re-roots them)."""
    found: set[str] = set()
    with closing(sqlite3.connect(sqlite_read_only_uri(_real(catalog)), uri=True)) as con:
        base = _catalog_data_path(con, catalog)
        files = "SELECT " + _FILE_PARTS + _REFERENCED
        refused = catalog_files(
            con.execute(files.format(table="data_file")), base, catalog, found
        ) or catalog_files(con.execute(files.format(table="delete_file")), base, catalog, found)
        scheduled = con.execute(  # the same parts as a file's, each empty one relative
            "SELECT '',true,'',true,path,path_is_relative"
            " FROM ducklake_files_scheduled_for_deletion"
        )
        refused = refused or catalog_files(scheduled, base, catalog, found, outside=False)
        del scheduled  # no cursor outlives the connection, so a refusal holds no handle
    if refused is not None:
        raise _refuse(*refused)
    return found


def catalog_files(
    rows: Iterable[tuple[Any, ...]],
    base: PurePosixPath,
    catalog: Path,
    found: set[str],
    *,
    outside: bool = True,
) -> tuple[str, str] | None:
    """Add each catalog row's file, resolved from its (path, is relative) parts under the data
    path `base`, to `found` as its backup handle; return the first refusal's code and text
    instead. A row outside `base` is refused, or passed over when `outside` is False."""
    for row in rows:
        if any(value is None for value in row):
            return (
                "backup_catalog_invalid",
                f"{catalog} cannot resolve every referenced file; use an intact backup",
            )
        path = base
        for value, relative in zip(row[::2], row[1::2], strict=True):
            part = PurePosixPath(value.replace("\\", "/"))
            path = path / part if relative else part
        if not path.is_relative_to(base):
            if outside:
                return ("backup_path_aliased", f"{catalog} references {path} outside its data root")
            continue
        named = "data/" + path.relative_to(base).as_posix()
        if not _handle(named):
            return ("backup_manifest_invalid", f"{catalog} references unsafe file {named}")
        found.add(named)
    return None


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
                for (name,) in lake.execute(
                    f"SELECT DISTINCT doc_digest FROM {alias}.world.evidence_doc"
                ).fetchall():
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


def backup_data_root(root: Path, repository: Path) -> Path:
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
            for database in DATABASES:
                saved = partial / "machine" / database
                _snapshot(root / "machine" / database, saved)
                if os.name != "nt":
                    sync_body(saved)
            head = _head(partial / "machine/log.sqlite")
            _consistent(partial / "machine")
            files, sources = _files(root, partial / "machine", owner)
            with closing(
                sqlite3.connect(sqlite_read_only_uri(partial / "machine/log.sqlite"), uri=True)
            ) as saved_log:
                copied = copy_files(
                    root,
                    pool,
                    files,
                    read=lambda sql, args: saved_log.execute(sql, args).fetchall(),
                    link=True,
                    sources=sources,
                )
            manifest = dict(
                version=MANIFEST_VERSION,
                databases=list(DATABASES),
                head=head,
                created_at=utc_now().isoformat(),
                copied_files=list(copied),
                files=files,
            )
            (partial / "manifest.json").write_text(
                json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
            )
            publish_body(partial, generation, manifest="manifest.json")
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


def keep_generations(repository: Path, kept: int = GENERATIONS_KEPT) -> list[Path]:
    """Keep the newest `kept` generations and remove the rest, then each pooled body no kept
    generation names; return the kept ones, newest first. Each path it opens, reads or removes is
    admitted first (`_prune`). It holds the repository's lock, and a repository another Host is
    writing is left for the next one."""
    repository = repository.resolve()
    if not (repository / "generations").is_dir():
        return []
    try:
        with COPYING, WorkspaceLock(_real(repository / REPOSITORY_LOCK)):
            _prune(repository, kept)
    except WorkspaceConflictError:
        pass  # another Host is writing it: its own prune follows
    return machine_generations(repository)[:kept]


def _prune(repository: Path, kept: int) -> None:
    """Under the repository's lock: past `kept`, each generation, then each pooled file no kept
    one names. Every path it reads or removes is admitted first, as the writer admits it (`_real`,
    `_walk`): the generations folder before it is listed, each generation and all it holds, each
    kept manifest and the pool. An aliased or unreadable one, or a kept manifest that cannot be
    read, refuses by name with nothing removed; a removal that fails stops there, keeping the
    rest for the next one."""
    root = _real(repository)
    _real(root / "generations")
    named = [_real(path) for path in machine_generations(root)]
    for old in named[kept:]:
        list(_walk(old))
    handles = {e["path"] for path in named[:kept] for e in read_manifest(path)["files"]}
    pool = _real(root / "files")
    unnamed = [
        path
        for path in (_walk(pool) if pool.is_dir() else ())
        if path.relative_to(pool).as_posix() not in handles
    ]
    with suppress(OSError):
        for old in named[kept:]:
            shutil.rmtree(old)
        for path in unnamed:
            path.unlink()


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


def restore_data_root(generation: Path, target: Path) -> Path:
    """Verify a generation, restore into a fresh root and run the existing owed-event repair."""
    import duckdb  # lazy: only restore opens the optional data extra's DuckDB reader

    generation, target = generation.resolve(), Path(os.path.abspath(target))
    if os.path.lexists(target):
        raise _refuse("restore_target_exists", f"{target} exists; restore into a fresh root")
    doors: dict[str, tuple[str, str]] = {}  # each stays at its door
    manifest = _verified_manifest(generation, doors=doors)
    pool = generation.parent.parent / "files"
    partial = target.with_name(f".{target.name}.{uuid.uuid4().hex}.restore")
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        partial.mkdir()
        for folder in FOLDERS:
            (partial / folder).mkdir()
        for database in DATABASES:
            _snapshot(generation / "machine" / database, partial / "machine" / database)
        with closing(
            sqlite3.connect(
                sqlite_read_only_uri(_real(generation / "machine/log.sqlite")), uri=True
            )
        ) as saved_log:
            copy_files(
                pool,
                partial,
                [entry for entry in manifest["files"] if entry["path"] not in doors],
                read=lambda sql, args: saved_log.execute(sql, args).fetchall(),
            )
        relocate_catalog(partial / "machine/catalog.sqlite", partial / "data")
        enable_catalog_wal(partial)
        with HostLog.open(partial) as log:
            owner = duckdb_session(partial)
            if owner is None:
                raise _refuse("backup_unreadable", "restore needs the installed DuckLake extension")
            with closing(owner), closing(StorePort.open(partial, log, owner=owner)):
                pass
        relocate_catalog(partial / "machine/catalog.sqlite", target / "data")
        if os.path.lexists(target):
            raise _refuse("restore_target_exists", f"{target} exists; restore into a fresh root")
        os.rename(partial, target)
        return target
    except (OSError, sqlite3.Error, duckdb.Error) as error:
        raise _refuse(
            "backup_unreadable",
            f"machine restore from {generation} could not copy {error}; use an intact backup",
        ) from error
    finally:
        if partial.exists():
            shutil.rmtree(partial)
