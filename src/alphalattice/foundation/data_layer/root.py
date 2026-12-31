"""The 0.2.8 data root: its folders and its event log holding the seed registry and the knowledge
store.

machine/log.sqlite      the event log and every table projected from it (schema/log.sql), with
                        the seed registry and the knowledge store's sources, chunks and embeddings
machine/private.sqlite  what no read shows and no backup carries (`private_store`), made at its
                        first use
machine/catalog.sqlite  the DuckLake catalog (schema/catalog.sql), made at its first use by the
                        store (`catalog`), using the installed extension wheels when the data
                        extra is present; nothing is ever fetched
data, blobs, staging    DuckLake's Parquet files, content-addressed blobs, compute staging

The Host records the seed lineages' minted IDs in `registry.seeded`, the first event of a new
root and the event each seed row names as its registration. Older roots keep the IDs already
held in the name table.
"""

from __future__ import annotations

import importlib.util
import json
import mmap
import os
import re
import shutil
import sqlite3
import traceback
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import ExitStack, closing, contextmanager, nullcontext, suppress
from dataclasses import dataclass
from functools import partial
from importlib import resources
from pathlib import Path, PurePath, PurePosixPath, PureWindowsPath
from stat import S_IMODE, S_ISREG, S_IWUSR
from typing import Any, BinaryIO, Final, Literal, Protocol, cast
from uuid import uuid4

from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.domain_contracts.persistence import (
    fsync_directory,
    replace_durably,
    replace_with_retry,
    write_new,
)
from alphalattice.capabilities.domain_contracts.project_layout import installation
from alphalattice.kernel import storage
from alphalattice.kernel.config import DATA_ROOT_ENV as DATA_ROOT_ENV
from alphalattice.kernel.config import data_root as data_root
from alphalattice.kernel.identity import FileDigestTrust, Sealed, SealingOutput, seal_file
from alphalattice.kernel.resources import cpu_width
from alphalattice.markets import MARKETS, market

SCHEMA_VERSION: Final = 18
"""`PRAGMA user_version` of the databases this code creates. A change to any schema file, or to how
world derives the rows a root holds, takes the next number, so a root an earlier build made is
refused by name."""
UNMOVED: Final = 17
"""The number of a root no workspace of which has moved its own tables here: this code reads it as
its own, and the releases before the move read no other: they would find a moved workspace empty."""
_SQLITE_HEADER_BYTES: Final = 100
FOLDERS: Final = ("machine", "data", "blobs", "staging", "extensions")
DATA_ROOT_RESTORED: Final = "data_root.restored"
"""A live root was returned to an earlier backup and its recording coverage has a gap."""
CATALOG_DEFERRED: Final = "catalog: deferred (ducklake extension absent)"
SPEC_FIELDS: Final = {
    "event_types": ("event_type", ("work", "subject", "required", "text", "durable")),
    "metrics": ("metric", ("unit", "direction", "params")),
    "artifact_types": ("artifact_type", ("storage", "table", "measures", "keep")),
    "tags": ("tag", ("values",)),
    "world_tables": ("world_table", ()),
}
"""Each seed list's definition family and the fields its rows keep as their spec."""
LAKE_THREAD_CEILING: Final = 8
"""The lake's small statements pay more in fan-out past eight than their scans gain."""
COMPARE_BLOCK_BYTES: Final = 1_048_576
"""How much of a held file `link_body` reads at a time to compare it with the expected bytes."""
READ_AHEAD: Final = 0
"""Scan jobs an instance opened over the lake reads ahead of decoding: none. DuckDB's default is
bounded only by memory, and each queued job holds its Parquet file open. The lake's files are many
and small (each admission writes one for each year its rows fall in), so a scan held one for each
file, past macOS's default of 256 per process. With none, a scan holds about one file per thread,
and over local files it is faster: on a 1,100-file catalog, every row in 0.14 s against 0.38 s."""


@dataclass(frozen=True)
class DataRoot:
    """What one call made now."""

    path: Path
    created: tuple[str, ...]


def schema_text(name: str) -> str:
    """One DDL file of the package: log.sql, catalog.sql, views.sql or market.sql."""
    return resources.files(__package__).joinpath("schema", name).read_text(encoding="utf-8")


def seed_rows(
    owner: str = "kernel", seq: int = 1, *, historical_count: int | None = None
) -> list[tuple]:
    """Every seed definition as a row, (family, name, version, then definition_version's columns
    after its version), registered by the event at `seq`. A seed row is version 1 unless it names
    its version and its relation to the version before it. A v1 seed announcement's row count
    distinguishes the registry before and after event types were added."""
    text = resources.files(__package__).joinpath("seed_registry.json").read_text(encoding="utf-8")
    seed = json.loads(text)
    out = [("family", name, {}, {}, words) for name, words in seed["families"].items()]
    for key, (family, fields) in SPEC_FIELDS.items():
        out += [
            (family, row["name"], row, {field: row[field] for field in fields}, row["description"])
            for row in seed[key]
            if historical_count is None or row.get("first_seed_count", 0) <= historical_count
        ]
    tail = (None, None, owner, seq, seq, None)  # code_ref, golden, owner, two seqs, reason
    return [
        (
            *(family, name, row.get("version", 1), "standard", row.get("relation"), None),
            *(json.dumps(spec, sort_keys=True), words, *tail),
        )
        for family, name, row, spec, words in out
    ]


def statements(text: str) -> list[str]:
    """A DDL file's statements without its comments (no literal in them holds `--` or `;`)."""
    bare = "\n".join(line.split("--", 1)[0] for line in text.splitlines())
    return [part.strip() for part in bare.split(";") if part.strip()]


def add_later_tables(connection: sqlite3.Connection) -> None:
    """Give a log an earlier release made the tables of `project.LATER_TABLES` it lacks, each whole
    with its indexes and guards as log.sql makes them, all in one transaction."""
    from alphalattice.foundation.data_layer.project import LATER_TABLES  # lazy: as `build_log`

    lacking = connection.execute(
        "SELECT json_group_array(value) FROM json_each(?) WHERE value NOT IN"
        " (SELECT name FROM sqlite_schema WHERE type = 'table')",
        (json.dumps(LATER_TABLES),),
    ).fetchone()[0]
    if lacking == "[]":
        return
    with closing(sqlite3.connect(":memory:")) as new:
        new.executescript(schema_text("log.sql"))
        made = new.execute(
            "SELECT group_concat(sql, ';\n') FROM (SELECT sql FROM sqlite_schema WHERE sql IS NOT"
            " NULL AND tbl_name IN (SELECT value FROM json_each(?)) ORDER BY rowid)",
            (lacking,),
        ).fetchone()[0]
    connection.executescript(f"BEGIN IMMEDIATE;\n{made};\nCOMMIT;")


def build_log(
    connection: sqlite3.Connection,
    *,
    seed_ids: Mapping[tuple[str, str], str] | None = None,
    seed_version: int = 2,
) -> None:
    """Build the log's seed registry, minting ids for a new root and retaining them on replay."""
    from alphalattice.foundation.data_layer.project import register, uuid7  # lazy: a new log

    connection.executescript(schema_text("log.sql"))
    with connection:
        for family, name, version, *fields in seed_rows():
            if family == "event_type" and name == "registry.seeded" and version > seed_version:
                continue
            if seed_ids is not None and (family, name) not in seed_ids:
                continue
            identity = None
            if version == 1:
                identity = uuid7() if seed_ids is None else seed_ids[family, name]
            register(connection, family, name, version, *fields, identity=identity)


def world_table_ids(connection: Any, *, attached: bool = False) -> dict[str, str]:
    """Resolve world tables from SQLite or from a reader's already attached log."""
    schema = "log." if attached else ""
    return dict(
        _rows(
            connection,
            f"SELECT name, definition_id FROM {schema}definition_name WHERE family = 'world_table'",
        )
    )


@dataclass(frozen=True)
class WorldCatalog:
    """The world views' default catalog, or a workspace's bound catalog and registered IDs."""

    name: str = "lake"
    table_ids: Mapping[str, str] | None = None

    def table_id(self, table: str) -> str:
        """Bind a recorded world table ID or use the installed view macro."""
        if self.table_ids is None:
            return f"world_table_id('{table}')"
        identity = self.table_ids.get(table)
        return "NULL" if identity is None else "'" + identity.replace("'", "''") + "'"


def view_statements(table_ids: Mapping[str, str]) -> Iterator[str]:
    """Bind stored ids as constants so the catalog filters its table before the anti-join."""
    if table_ids:
        choices = " ".join(
            f"""WHEN '{name.replace("'", "''")}' THEN '{identity.replace("'", "''")}'"""
            for name, identity in table_ids.items()
        )
        yield f"CREATE OR REPLACE MACRO world_table_id(table_name) AS CASE table_name {choices} END"
    yield from statements(schema_text("views.sql"))


def market_statements() -> Iterator[str]:
    """The market's views in a person's words, for a session that holds the log and the catalog,
    over what the files of `alphalattice.markets` say of each exchange."""
    rows = []
    for mic, one in MARKETS.items():
        source = one.sources.get("yfinance")
        basis = f"'{source.prices}'" if source is not None else "NULL"
        rows.append(
            f"('{mic}', '{one.id}', '{one.zone.key}', {one is market(None)},"
            f" {one.quote_scale}, '{one.reach}', '{one.day_ends}', {basis})"
        )
    declared = ", ".join(rows)
    yield (
        "CREATE VIEW declared_market AS SELECT * FROM"
        f" (VALUES {declared}) declared(mic, market, zone, of_the_unnamed,"
        " quote_scale, reach, day_ends, price_basis)"
    )
    yield from statements(schema_text("market.sql"))


def schema_number(path: Path) -> int | None:
    """The user version a database's header holds; None where the file has no such header."""
    with path.open("rb") as stream:
        header = stream.read(_SQLITE_HEADER_BYTES)  # sqlite.org/fileformat.html#user_version_number
    if len(header) != _SQLITE_HEADER_BYTES or not header.startswith(b"SQLite format 3\0"):
        return None
    return int.from_bytes(header[60:64], "big", signed=True)


def require_log_schema(
    path: Path, connection: sqlite3.Connection | None = None, *, before_writer: bool = False
) -> None:
    """Refuse another log format before a writable open or attachment.

    The user version is committed in the main database before the log is published, and changes
    once, when the first workspace of a root made before the move moves (`mark_moved`). Refuse an
    older header without letting SQLite create WAL sidecars in that root.
    When a writer is about to open, a current header is enough for that first check. The
    writer must check its live SQLite version before publishing or writing on its connection.
    A header whose version is unreadable still needs a read-only check before a writable open.
    """
    found = schema_number(path)
    if before_writer and found in (UNMOVED, SCHEMA_VERSION):
        return
    if found in (None, UNMOVED, SCHEMA_VERSION):
        if connection is None:
            uri = sqlite_read_only_uri(path.absolute())
            with closing(sqlite3.connect(uri, uri=True)) as reader:
                found = reader.execute("PRAGMA user_version").fetchone()[0]
        else:
            found = connection.execute("PRAGMA user_version").fetchone()[0]
    if found not in (UNMOVED, SCHEMA_VERSION):
        raise DataError(
            f"{path} is schema version {found}{_moved_by(path, found)}. This product reads versions"
            f" {UNMOVED} and {SCHEMA_VERSION}. Open it with the original release, or start a fresh"
            " data root to use this version.",
            code="data_layer.schema_mismatch",
        )


def mark_moved(connection: sqlite3.Connection) -> None:
    """Give a root the number the releases before the move refuse, inside the open transaction that
    records its first workspace's switch, so neither stands without the other."""
    (number,) = next(connection.execute("PRAGMA user_version"))
    if number == UNMOVED:
        connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")


def _moved_by(path: Path, found: int) -> str:
    """The release that moved a root this one is too old for, and the newest backup made before it
    that an earlier release opens, as its log tells them; nothing where it does not."""
    if found < SCHEMA_VERSION:
        return ""
    try:
        uri = sqlite_read_only_uri(path.absolute())
        if not path.with_name(path.name + "-wal").exists():
            uri += "&immutable=1"  # no process has it open: no file is made beside it
        with closing(sqlite3.connect(uri, uri=True)) as reader:
            rows = reader.execute(
                "SELECT s.attrs ->> '$.release', b.attrs ->> '$.backups.machine.generation'"
                " FROM event s JOIN event b ON b.subject_id = s.subject_id AND b.type = s.type"
                " AND b.attrs ->> '$.kind' = 'started' WHERE s.type = 'upgrade.progress'"
                " AND s.attrs ->> '$.kind' = 'switched' ORDER BY s.seq DESC, b.seq DESC"
            )
            # Each later workspace's move began with a backup too, of a root that had moved already.
            for release, backup in rows:
                with suppress(OSError, TypeError):
                    before = schema_number(Path(backup) / "machine/log.sqlite")
                    if before is not None and before < found:
                        was = f"whose backup from before it is at {backup}"
                        return f", moved by AlphaLattice {release}, {was}"
    except sqlite3.Error:
        return ""
    return ""


def last_opened_folder(root: Path, workspace_id: str) -> str | None:
    """The folder this data root's log last saw a workspace open in; None where it names none.

    Only the log's row is read, with no file made beside it: a log no process has open is read as
    it stands.

    Raises:
        sqlite3.Error: The log cannot say.
    """
    log = root / "machine" / "log.sqlite"
    if not log.is_file():
        return None
    uri = sqlite_read_only_uri(log.absolute())
    if not log.with_name(log.name + "-wal").exists():
        uri += "&immutable=1"
    with closing(sqlite3.connect(uri, uri=True)) as reader:
        row = reader.execute(
            "SELECT folder FROM workspace WHERE workspace_id = ?", (workspace_id,)
        ).fetchone()
    return None if row is None else cast(str | None, row[0])


def make_body_directory(path: Path) -> None:
    """Create a body folder and sync its new entries on POSIX, or remove them on refusal."""
    if os.name == "nt":
        path.mkdir(parents=True, exist_ok=True)
        return
    if path.is_dir():
        return
    missing = [path]
    for parent in path.parents:
        if parent.is_dir():
            break
        missing.append(parent)
    created = []
    try:
        for directory in reversed(missing):
            try:
                directory.mkdir()
            except FileExistsError:
                if not directory.is_dir():
                    raise
            else:
                created.append(directory)
        for directory in missing:
            fsync_directory(directory.parent)
    except BaseException:
        for directory in reversed(created):
            directory.rmdir()
        raise


def sync_body(body: Path) -> None:
    """Make a closed staged body and its directory entry durable before it is named."""
    with body.open("r+b", buffering=0) as handle:
        os.fsync(handle.fileno())
    fsync_directory(body.parent)


class PlaceCarried(Protocol):
    """How a copy's loops place each file they carry; a backup is asked here before every one."""

    def __call__(self, target: Path, key: object, write: Callable[[], None], /) -> None:
        """Place `target` by `write`; its bytes follow from `key`."""


def write_carried(target: Path, key: object, write: Callable[[], None]) -> None:
    """Place every carried file, as a workspace copy does (`PlaceCarried`)."""
    write()


def publish_body(
    staged: Path,
    target: Path,
    *,
    sealed: Sealed | None = None,
    whole_file: bool = True,
    manifest: str | None = None,
    synced: bool = False,
) -> None:
    """Publish a staged body or generation. A log writer syncs before it records the body. A body
    its writer hashed as it wrote it (`sealed`: ``SealingOutput``, ``seal_bytes``) is recorded
    under that digest once named, so no read hashes it again. A byte-equal copy or link can
    carry the same proof under the staged file's stamp. A published body is never rewritten in
    place, so its first proof answers later reads in that file scope."""
    from alphalattice.control.workspace_runtime.verified_facts import (  # lazy: a write
        published_body,
        record_sealed_file,
    )

    if not synced:
        sync_body(staged if manifest is None else staged / manifest)
    if manifest is None:
        replace_with_retry(staged, target)
    else:
        os.rename(staged, target)
    fsync_directory(target.parent)
    if sealed is not None:
        record_sealed_file(target, sealed, published=True, whole_file=whole_file)
    elif manifest is None:
        published_body(target)


def stage_body_copy(
    source: Path, staged: Path, *, verify: Callable[[Path], None] | None = None
) -> None:
    """Copy to a durable stage, verifying the copied bytes when the body owner supplies a seal."""
    try:
        shutil.copyfile(source, staged)
        if verify is not None:
            verify(staged)
        sync_body(staged)
    except BaseException:
        staged.unlink(missing_ok=True)
        raise


def stage_sealed_copy(source: Path, staged: Path, *, preserve_metadata: bool = False) -> Sealed:
    """Copy to a private stage and seal its bytes, including after metadata is placed."""
    try:
        if preserve_metadata:
            from alphalattice.control.workspace_runtime.verified_facts import (  # lazy: a write
                record_sealed_file,
            )

            shutil.copy2(source, staged)
            mode = S_IMODE(staged.stat().st_mode)
            with ExitStack() as opened:
                handle = None
                if not mode & S_IWUSR:
                    # A flush needs a writable handle, even when the copy must stay read-only.
                    staged.chmod(mode | S_IWUSR)
                    try:
                        handle = opened.enter_context(staged.open("r+b"))
                    finally:
                        staged.chmod(mode)
                sealed = seal_file(staged, handle=handle)
            fsync_directory(staged.parent)
            stamp = FileDigestTrust.stamp(staged)
            if stamp != sealed.stamp:
                raise OSError(f"{staged} changed after its bytes were sealed")
            record_sealed_file(staged, sealed, durable=False, observed_stamp=stamp)
            return sealed
        with source.open("rb") as reader, SealingOutput(staged) as writer:
            buffer = memoryview(bytearray(COMPARE_BLOCK_BYTES))
            while size := reader.readinto(buffer):
                writer.write(buffer[:size])
            sealed = writer.seal()
        sync_body(staged)
        return sealed
    except BaseException:
        staged.unlink(missing_ok=True)
        raise


def copy_body(
    source: Path,
    target: Path,
    *,
    verify: Callable[[Path], None] | None = None,
    equal_to_digest: str | None = None,
) -> None:
    """Publish a durable independent copy, carrying its byte proof when the caller names it."""
    make_body_directory(target.parent)
    staged = target.with_name(f".{target.name}.{uuid4().hex}.partial")
    try:
        if equal_to_digest is None:
            stage_body_copy(source, staged, verify=verify)
            sealed = None
        else:
            sealed = stage_sealed_copy(source, staged)
            if sealed.digest != equal_to_digest:
                raise DataError(
                    f"Invalid kept body {equal_to_digest}", code="data_layer.input_invalid"
                )
            if verify is not None:
                verify(staged)
        publish_body(staged, target, sealed=sealed, synced=True)
    except BaseException:
        staged.unlink(missing_ok=True)
        raise


class MappedBody:
    """One sealed body mapped read-only from one open file, for one read (`mapped_body`).

    The OS reads the body once into the page cache: the center proves the mapping (`view`, passed
    as ``verified_file_digest``'s `mapped`) and Parquet decodes the same mapping (`read`,
    `batches`), so no copy of the file is read into memory first; the decode still allocates its
    columns. The mapping is the file's own (`handle`), so a path replaced meanwhile never lends it
    other bytes. Every decode runs on the calling thread, with no read-ahead: a thread of Arrow's
    pools drops its task after the read returns, so a pooled decode could still hold the mapping
    when the read ends, where Windows refuses to delete or replace a mapped file. A scan is read
    from this body's own Parquet reader on the calling thread, with no dataset scanner, whose I/O
    work could outlive the read; this body closes each scan when the read ends, so a scan its
    caller still holds, finished or not, holds no view of the mapping past it."""

    __slots__ = ("_buffer", "_handle", "_map", "_parquet", "_scans")

    def __init__(self, handle: BinaryIO) -> None:
        """Map the open file `handle` names, or an empty view of an empty file."""
        import pyarrow as pa  # lazy: only a body read needs Arrow

        self._handle = handle
        size = os.fstat(handle.fileno()).st_size
        self._map = mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) if size else None
        self._buffer: Any = pa.py_buffer(self._map if self._map is not None else b"")
        self._parquet: Any = None
        self._scans: list[Any] = []

    @property
    def handle(self) -> BinaryIO:
        """The open file mapped, for its stamps and seals."""
        return self._handle

    def view(self) -> Any:
        """The whole body as one zero-copy Arrow buffer over the mapping."""
        return self._buffer

    def parquet(self) -> Any:
        """The body's Parquet reader over the mapping, opened once, for its schema and footer."""
        if self._parquet is None:
            import pyarrow as pa  # lazy: only a body read needs Arrow
            import pyarrow.parquet as pq  # lazy: the body format

            self._parquet = pq.ParquetFile(pa.BufferReader(self._buffer), pre_buffer=False)
        return self._parquet

    def read(self, columns: list[str] | None = None) -> Any:
        """The body's table, or its `columns`, decoded on this thread."""
        return self.parquet().read(columns=columns, use_threads=False)

    def batches(
        self,
        columns: list[str] | None = None,
        *,
        filter: Any = None,
        filter_columns: Sequence[str] = (),
        batch_size: int,
    ) -> Iterator[Any]:
        """The body's `columns` in order, `batch_size` rows at a time, read from this body's
        Parquet reader on this thread and filtered batch by batch by `filter` (an Arrow
        expression over `filter_columns`). The row groups read are only those the footer's
        column statistics leave possible under `filter` (``ParquetFileFragment.subset``, a
        footer read only). This body closes the scan when the read ends; a scan read again after
        it is refused by name (`data_layer.scan_released`)."""
        groups = None if filter is None else self._possible_groups(filter)
        named = None if columns is None else list(dict.fromkeys([*columns, *filter_columns]))
        source = self.parquet().iter_batches(
            batch_size=batch_size, row_groups=groups, columns=named, use_threads=False
        )
        self._scans.append(source)
        return self._scanned(source, filter, columns)

    def _possible_groups(self, predicate: Any) -> list[int]:
        """The row groups whose footer statistics may satisfy `predicate`, in file order."""
        import pyarrow as pa  # lazy: only a body read needs Arrow
        import pyarrow.dataset as ds  # lazy: only a filtered scan prunes its row groups

        fragment = ds.ParquetFileFormat().make_fragment(pa.BufferReader(self._buffer))
        try:
            return [group.id for group in fragment.subset(predicate).row_groups]
        finally:
            del fragment  # a footer read: nothing of it outlives the choice

    def _scanned(self, source: Iterator[Any], predicate: Any, columns: list[str] | None) -> Any:
        """The batches of one scan's `source`, each read only while this body is mapped: the
        release closes the source and drops the mapping, after which a read is refused."""
        while self._buffer is not None:
            batch = next(source, None)
            if batch is None:
                return
            if predicate is not None:
                batch = batch.filter(predicate)
            yield batch if columns is None else batch.select(columns)
        raise ValueError("data_layer.scan_released")

    def _release(self) -> None:
        """Drop this body's views and unmap it. Nothing else may hold one when its read ends: each
        scan's source is closed first, which ends the scan a caller may still hold, then the
        Parquet reader."""
        for source in self._scans:
            source.close()
        self._scans.clear()
        if self._parquet is not None:
            self._parquet.close()
        self._parquet = self._buffer = None
        mapped, self._map = self._map, None
        if mapped is not None:
            mapped.close()


@contextmanager
def mapped_body(source: Path | BinaryIO) -> Iterator[MappedBody]:
    """Map a body for one read and unmap it when the read ends, on every path, before anything
    that deletes, replaces or retains the file can touch it. `source` is the body's path, or the
    file the caller already holds open for its stamps (``seal_read``), which stays open after.
    A failing read's traceback, and those of the errors it was raised from, keep their frames'
    names, not their values: a finished frame's reader would otherwise hold the mapping for as
    long as the error is held."""
    opened = source.open("rb") if isinstance(source, Path) else nullcontext(source)
    with opened as handle:
        body = MappedBody(handle)
        try:
            yield body
        except BaseException as error:
            _clear_frames(error)
            raise
        finally:
            body._release()


def _clear_frames(error: BaseException) -> None:
    """Drop the values of each finished frame `error` and the errors it chains were raised in."""
    seen: set[int] = set()
    chain: list[BaseException | None] = [error]
    while chain:
        link = chain.pop()
        if link is None or id(link) in seen:
            continue
        seen.add(id(link))
        traceback.clear_frames(link.__traceback__)
        chain += (link.__cause__, link.__context__)


def link_body(
    source: Path,
    target: Path,
    *,
    verify: Callable[[Path], None] | None = None,
    equal_to: bytes | memoryview | None = None,
    equal_to_digest: str | None = None,
    reuse_only: bool = False,
) -> bool:
    """Name a published body again: a link verified and synced before it is named, where the
    volume allows and the body's durable write-open succeeds, else `copy_body`. Nothing rewrites a
    published body in place, so a link holds its bytes. A link shares its body's permissions, so
    the write-open is the body's own, taken before any link: any refusal of it (a read-only
    attribute, an ACL that withholds writes, a read-only mount) leaves no link, which Windows could
    not remove from a read-only body without changing the body, and the body is copied with its
    permissions kept. A link must name the regular file the open handle holds. Verification,
    sync and publication errors keep their cause. With `equal_to`, the bytes are compared block by
    block, and the function returns True only when it publishes an exact match.
    ``equal_to_digest`` carries the digest of those expected bytes into the publication of the
    verified staged name, whether linked or copied. With ``reuse_only``, an unavailable link
    or an unreadable staged body is a miss. The caller already has the proved bytes to write
    instead. Creating and publishing at the destination keep their own failures."""
    if reuse_only and equal_to_digest is None:
        raise ValueError("optional reuse requires the expected body seal")
    if equal_to_digest is not None and equal_to is None:
        raise ValueError("a carried seal requires the expected bytes")
    if equal_to is not None and equal_to_digest is None and not _holds(source, equal_to):
        return False
    from alphalattice.control.workspace_runtime.verified_facts import (  # lazy: a write
        published_body,
    )

    make_body_directory(target.parent)
    staged = target.with_name(f".{target.name}.{uuid4().hex}.partial")
    try:
        with ExitStack() as stack:
            written: BinaryIO | None
            try:
                written = stack.enter_context(source.open("r+b", buffering=0))
            except OSError:  # a permission, an ACL, or a read-only mount
                written = None
            if written is not None:
                published_body(source)
                try:
                    os.link(source, staged)
                    entry = staged.lstat()
                    if not S_ISREG(entry.st_mode) or not os.path.samestat(
                        entry, os.fstat(written.fileno())
                    ):
                        written = None
                except OSError:  # the volume or a vanished entry refused the link
                    written = None
            if written is None:
                if reuse_only:
                    return False
                staged.unlink(missing_ok=True)
                stage_body_copy(source, staged, verify=verify)
            else:
                published_body(staged)
                if verify is not None:
                    verify(staged)
            sealed = None
            if equal_to_digest is not None and equal_to is not None:
                try:
                    with staged.open("rb") as handle:
                        stamp = FileDigestTrust.stamp(staged, handle=handle)
                        if not _equal_bytes(handle, equal_to):
                            return False
                        if FileDigestTrust.stamp(staged, handle=handle) != stamp:
                            return False
                        if (
                            reuse_only
                            and written is not None
                            and FileDigestTrust.stamp(source, handle=written) != stamp
                        ):
                            return False  # the link syscall reached a replacement source
                        sealed = Sealed(equal_to_digest, stamp)
                except OSError:
                    if not reuse_only:
                        raise
                    return False
            if written is not None:
                os.fsync(written.fileno())
                fsync_directory(staged.parent)
            publish_body(staged, target, sealed=sealed, synced=True)
    finally:
        staged.unlink(missing_ok=True)
    return True


def _holds(path: Path, expected: bytes | memoryview) -> bool:
    """Whether a file's bytes are exactly `expected`, read in bounded blocks."""
    with path.open("rb") as stream:
        return _equal_bytes(stream, expected)


def _equal_bytes(stream: BinaryIO, expected: bytes | memoryview) -> bool:
    view, offset = memoryview(expected).cast("B"), 0
    if os.fstat(stream.fileno()).st_size != len(view):
        return False
    for block in iter(lambda: stream.read(COMPARE_BLOCK_BYTES), b""):
        if block != view[offset : offset + len(block)]:
            return False
        offset += len(block)
    return offset == len(view)


def _database(path: Path, build, *, before_writer: bool) -> bool:
    """Whether the log was made now, built whole before it stands in place. Of two that make it at
    once the first one's stands, and the other finds it."""
    if path.exists():
        require_log_schema(path, before_writer=before_writer)
        return False
    partial = path.with_name(f".{path.name}.{os.getpid()}.partial")
    partial.unlink(missing_ok=True)
    with closing(sqlite3.connect(partial, isolation_level=None)) as connection:
        build(connection)
        connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
    made = _first_in_place(partial, path)
    if not made:
        require_log_schema(path, before_writer=before_writer)
    return made


def _first_in_place(partial: Path, path: Path) -> bool:
    """Whether a file made aside took the name of `path`: never over one that another start has
    just put there."""
    sync_body(partial)
    try:
        os.link(partial, path)
    except FileExistsError:
        partial.unlink()
        return False
    except OSError:  # a volume without links, where a rename would go over the first one's
        return _one_at_a_time(partial, path)
    partial.unlink()
    fsync_directory(path.parent)
    return True


def _one_at_a_time(partial: Path, path: Path) -> bool:
    """`_first_in_place` where no link can be made: a start looks and publishes under a hold, and
    one that finds another at it is refused by name."""
    making = path.with_name(f".{path.name}.making")
    with making.open("a+b", buffering=0) as hold:
        try:
            storage.lock_byte(hold)
        except OSError as error:
            partial.unlink()
            raise DataError(
                "another Host is making this data root now and is its only writer; ask again once "
                "it has started",
                code="data_layer.host_running",
            ) from error
        if made := not path.exists():
            publish_body(partial, path, synced=True)
        else:
            partial.unlink()
    with suppress(PermissionError):  # Windows: another start has it open, and finds the log
        making.unlink(missing_ok=True)
    return made


EXTENSION_REPAIR: Final = {
    "checkout": "Restore the locked data dependencies with uv sync --locked --extra data.",
    "uvx": "Run your uvx launch again with --reinstall after uvx, which rebuilds its environment.",
    "wheel": "Reinstall this release as you installed it, with uv tool install --reinstall and "
    "its runtime requirements and overrides.",
}
"""A data extension's repair by installation (`project_layout.installation`): only a checkout
has the locked environment `uv sync` restores."""


def load_extensions(connection) -> None:
    """Load engine-matched binaries from the installed wheels, never INSTALL or a repository."""
    import duckdb  # lazy: data is optional; log creation works without DuckDB

    from alphalattice.capabilities.domain_contracts.environment import (  # lazy: a lake
        ducklake_extensions,
    )

    for name, quoted in ducklake_extensions():
        try:
            connection.execute(f"LOAD '{quoted}'").complete()
        except duckdb.Error as error:
            repair = EXTENSION_REPAIR[installation()]
            raise DataError(
                f"The installed {name} extension could not load. {repair}",
                code="data_layer.extension_unavailable",
            ) from error


def bound_reads(connection: Any) -> None:
    """An instance opened over the lake reads ahead no scan job (READ_AHEAD), so a scan holds
    about one Parquet file open per thread, however many files the lake has. The setting is the
    instance's: its opener sets it, and a workspace's own instance, which the lake is only
    attached to, keeps DuckDB's default, under which its native tables read faster."""
    connection.execute(f"SET read_ahead_depth = {READ_AHEAD}").complete()


def sql_path(path: PurePath) -> str:
    """`path` for a DuckDB string literal: forward slashes, each quote doubled, and a Windows
    extended-length path (`//?/D:/...`, `//?/UNC/server/...` as forward slashes give them) in its
    ordinary spelling, which DuckDB can open and derive its WAL's name from."""
    return _without_extended_prefix(path.as_posix()).replace("'", "''")


@contextmanager
def attached_output(connection: Any, destination: Path, *, name: str) -> Iterator[None]:
    """Write a new portable database through the existing writer's instance."""
    alias = '"' + name.replace('"', '""') + '"'
    connection.execute(f"ATTACH '{sql_path(destination)}' AS {alias}").complete()
    try:
        yield
    finally:
        connection.execute(f"DETACH {alias}").complete()


def _without_extended_prefix(text: str) -> str:
    if text.startswith("//?/UNC/"):
        return "//" + text[len("//?/UNC/") :]
    return text.removeprefix("//?/")


def sqlite_read_only_uri(path: PurePath) -> str:
    """Build a SQLite file URI without treating a Windows path prefix as its authority."""
    if isinstance(path, PureWindowsPath):
        path = PureWindowsPath(_without_extended_prefix(path.as_posix()))
    return path.as_uri() + "?mode=ro"


def backup_refusal(code: str, message: str) -> DataError:
    """A named data-layer refusal, without any copied content in its diagnostic."""
    return DataError(message, code=f"data_layer.{code}")


def checked_backup_path(path: Path) -> Path:
    """Refuse a file or directory redirected away from its admitted path."""
    if path.resolve() != path.absolute():
        raise backup_refusal(
            "backup_path_aliased", f"{path} is aliased; use its admitted real path"
        )
    return path


def portable_body_handle(value: Any) -> bool:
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


OWED_EVENTS_VERSION: Final = 2
"""The version of an admission commit's info: the list of events it owes, one per admission. An
info written before it is one envelope, which reads as a list of one (`owed_events`)."""


def owed_events(info: str) -> list[dict[str, Any]]:
    """The envelopes an admission snapshot's commit info carries: each `admission.committed` in its
    admissions' order, then its producer's own (`StorePort.owe`). Refused by name: a version this
    Host does not read."""
    carried = json.loads(info)
    if "event_id" in carried:  # one envelope, as a commit before OWED_EVENTS_VERSION wrote it
        return [carried]
    if carried.get("version") != OWED_EVENTS_VERSION:
        raise DataError(
            f"an admission snapshot's commit info has version {carried.get('version')}, which"
            " this Host does not read; open the data root with the release that wrote it",
            code="data_layer.owed_events_version",
        )
    return list(carried["events"])


_FILE_PARTS: Final = "s.path,s.path_is_relative,t.path,t.path_is_relative,f.path,f.path_is_relative"
_REFERENCED: Final = (
    " FROM {m}ducklake_{table} f "
    "LEFT JOIN {m}ducklake_table t ON t.table_id=f.table_id "
    "AND t.begin_snapshot<=f.begin_snapshot "
    "AND (t.end_snapshot IS NULL OR t.end_snapshot>f.begin_snapshot) "
    "LEFT JOIN {m}ducklake_schema s ON s.schema_id=t.schema_id "
    "AND s.begin_snapshot<=f.begin_snapshot "
    "AND (s.end_snapshot IS NULL OR s.end_snapshot>f.begin_snapshot)"
)


_METADATA_LAKE: Final = "__ducklake_metadata_lake.main."
"""Where a DuckDB connection that attached the catalog as `lake` reads its metadata tables: through
the engine's own SQLite library (`_metadata`)."""


def _metadata(con: Any) -> str:
    """The metadata tables' prefix for `con`: none on the catalog's own SQLite connection."""
    return "" if isinstance(con, sqlite3.Connection) else _METADATA_LAKE


def _rows(con: Any, sql: str, params: Sequence[object] = ()) -> Iterable[tuple[Any, ...]]:
    """`sql`'s rows on either SQLite library: the catalog's own cursor, or DuckDB's whole result,
    finished before the connection's next statement."""
    if isinstance(con, sqlite3.Connection):
        return con.execute(sql, params)
    return con.execute(sql, params).fetchall()


def _first(con: Any, sql: str) -> tuple[Any, ...] | None:
    """`sql`'s first row, its statement finished on either library."""
    if isinstance(con, sqlite3.Connection):  # a SQLite cursor leaves no unfinished result
        return next(con.execute(sql), None)
    return storage.first(con.execute(sql))


def _among(con: Any, values: Sequence[object]) -> tuple[str, object]:
    """A list membership subquery for `con`, with the one parameter it binds."""
    if isinstance(con, sqlite3.Connection):
        return "(SELECT value FROM json_each(?))", json.dumps(list(values))
    return "(SELECT unnest(?))", list(values)


def _catalog_data_path(con: Any, catalog: Path) -> PurePosixPath:
    (value,) = cast(
        tuple[Any, ...],
        _first(
            con,
            "SELECT CASE WHEN count(*) = 1 THEN min(value) END FROM "
            + _metadata(con)
            + "ducklake_metadata WHERE key='data_path' AND scope IS NULL",
        ),
    )
    if not isinstance(value, str):
        raise backup_refusal(
            "backup_catalog_invalid", f"{catalog} lacks one data path; use an intact backup"
        )
    return PurePosixPath(value.replace("\\", "/"))


def catalog_table_files(catalog: Path) -> dict[str, tuple[str, ...]]:
    """Name retained files by their registering table."""
    with closing(
        sqlite3.connect(sqlite_read_only_uri(checked_backup_path(catalog)), uri=True)
    ) as con:
        return _catalog_table_files(con, catalog)


def catalog_archive_sources(
    catalog: Path, tables: tuple[str, ...], *, native: Any = None
) -> tuple[tuple[tuple[int, ...], ...], dict[str, tuple[str, ...]]] | None:
    """Bind archive artifacts to the files of their committed admissions, read on a cursor of
    `native` where this process holds the catalog through DuckDB (`catalog_part_sources`)."""
    sources = _catalog_archive_sources(catalog, tables, native=native)
    if sources is None:
        return None
    bindings, parts = sources
    return bindings, {artifact: paths for artifact, (paths, _) in parts.items()}


CatalogPartSources = tuple[tuple[str, tuple[str, ...], int], ...]


def catalog_part_sources(
    catalog: Path,
    table: str,
    snapshot: int,
    *,
    native: Any = None,
) -> CatalogPartSources:
    """Read complete single-artifact admissions and their extents at the held snapshot: on a
    cursor of `native`, a DuckDB connection with the catalog attached as `lake`, else on a SQLite
    connection of its own.

    A process that holds the catalog through DuckDB reads it through `native`. On POSIX a second
    SQLite library's open sees none of this process's locks, so it truncates the WAL index the
    engine has mapped (the engine's next read is a SIGBUS), and its close drops the engine's
    locks. On any system a cursor of its own waits for no other thread, so a caller may hold the
    log while a commit that owes it an event holds the writer."""
    sources = _catalog_archive_sources(catalog, (table,), snapshot=snapshot, native=native)
    if sources is None:
        return ()
    _, parts = sources
    return tuple((artifact, paths, extent) for artifact, (paths, extent) in sorted(parts.items()))


def _catalog_archive_sources(
    catalog: Path,
    tables: tuple[str, ...],
    *,
    snapshot: int | None = None,
    native: Any = None,
) -> tuple[tuple[tuple[int, ...], ...], dict[str, tuple[tuple[str, ...], int]]] | None:
    """Find the current committed archive, or one held version of single-artifact parts."""
    part_table = tables[0].removeprefix("results.") if snapshot is not None else None
    # On POSIX, the other SQLite library can close its last handle between DuckLake commits.
    # A native reader retained across those commits can stay on its old snapshot.
    connection = (
        closing(storage.cursor(native))
        if native is not None
        else closing(sqlite3.connect(sqlite_read_only_uri(checked_backup_path(catalog)), uri=True))
    )
    with connection as con, storage.transaction(con, begin="BEGIN"):
        m = _metadata(con)
        if snapshot is not None:
            current = _first(con, f"SELECT max(snapshot_id) FROM {m}ducklake_snapshot")
            if current != (snapshot,):
                return None
        named, listed = _among(con, tables)
        bindings = tuple(
            _rows(
                con,
                "SELECT s.schema_id, t.table_id, t.begin_snapshot"
                f" FROM {m}ducklake_table t JOIN {m}ducklake_schema s USING (schema_id)"
                " WHERE t.end_snapshot IS NULL AND s.end_snapshot IS NULL"
                f" AND s.schema_name || '.' || t.table_name IN {named}"
                " ORDER BY s.schema_name, t.table_name",
                (listed,),
            )
        )
        if len(bindings) != len(tables) or any(
            _catalog_file_rows(con, catalog, "delete_file", tables)
        ):
            return None
        named, listed = _among(con, [table_id for _, table_id, _ in bindings])
        inlined = _rows(
            con,
            f"SELECT DISTINCT table_name FROM {m}ducklake_inlined_data_tables"
            f" WHERE table_id IN {named}",
            (listed,),
        )
        for (name,) in inlined:
            if not isinstance(name, str) or not name or "\0" in name:
                raise backup_refusal(
                    "backup_catalog_invalid", f"{catalog} has an invalid inline table"
                )
            quoted = name.replace('"', '""')
            # A registration may name an empty table even when DuckLake inlining is disabled.
            if _first(con, f'SELECT 1 FROM {m or "main."}"{quoted}" LIMIT 1') is not None:
                return None
        paths: dict[int, set[str]] = {}
        counts: dict[int, Counter[str]] = {}
        for name, snapshot, count, path in _catalog_file_rows(con, catalog, "data_file", tables):
            paths.setdefault(snapshot, set()).add(path)
            counts.setdefault(snapshot, Counter())[name.removeprefix("results.")] += count
        named, listed = _among(con, list(paths))
        rows = _rows(
            con,
            f"SELECT snapshot_id, commit_extra_info FROM {m}ducklake_snapshot_changes"
            " WHERE commit_message = 'admission' AND commit_extra_info IS NOT NULL"
            f" AND snapshot_id IN {named}",
            (listed,),
        )
        by_artifact: dict[str, set[str]] = {}
        extents: Counter[str] = Counter()
        observed: set[int] = set()
        for at, info in rows:
            admitted: Counter[str] = Counter()
            for event in owed_events(info):
                attrs = json.loads(event["attrs"])
                written = attrs.get("tables", {})
                if counts[at].keys().isdisjoint(written):
                    continue
                if part_table is not None:
                    written = {part_table: written[part_table]}
                if event["type"] != "admission.committed" or written.keys() != counts[at].keys():
                    return None
                artifacts = attrs.get("artifact_ids")
                if not artifacts or (part_table is not None and len(artifacts) != 1):
                    return None
                admitted.update(written)
                for artifact_id in artifacts:
                    if part_table is not None and artifact_id in by_artifact:
                        return None
                    by_artifact.setdefault(artifact_id, set()).update(paths[at])
                    if part_table is not None:
                        extents[artifact_id] += written[part_table]
            if admitted != counts[at] or len(admitted) != len(tables):
                return None
            observed.add(at)
        if observed != paths.keys():
            return None
    return bindings, {
        artifact: (tuple(sorted(files)), extents[artifact])
        for artifact, files in by_artifact.items()
    }


def _catalog_table_files(
    con: sqlite3.Connection, catalog: Path, active_tables: tuple[str, ...] = ()
) -> dict[str, tuple[str, ...]]:
    tables: dict[str, set[str]] = {}
    for kind in ("data_file", "delete_file"):
        for name, _, _, path in _catalog_file_rows(con, catalog, kind, active_tables):
            tables.setdefault(path, set()).add(name)
    return {path: tuple(sorted(names)) for path, names in sorted(tables.items())}


def _catalog_file_rows(
    con: Any, catalog: Path, kind: str, active_tables: tuple[str, ...]
) -> Iterator[tuple[str, int, int, str]]:
    """Read the catalog's physical file paths and the snapshots that admitted them."""
    base = _catalog_data_path(con, catalog)
    named, listed = _among(con, active_tables)
    selected = (
        f" WHERE f.end_snapshot IS NULL AND s.schema_name || '.' || t.table_name IN {named}"
        if active_tables
        else ""
    )
    count = "f.record_count" if kind == "data_file" else "f.delete_count"
    rows = _rows(
        con,
        f"SELECT s.schema_name,t.table_name,f.begin_snapshot,{count},"
        + _FILE_PARTS
        + _REFERENCED.format(table=kind, m=_metadata(con))
        + selected,
        (listed,) if active_tables else (),
    )
    for schema, table, snapshot, records, *parts in rows:
        found: set[str] = set()
        if refused := catalog_files((tuple(parts),), base, catalog, found):
            raise backup_refusal(*refused)
        (path,) = found
        yield f"{schema}.{table}", snapshot, records, path


def catalog_paths(catalog: Path) -> set[str]:
    """Resolve the copied catalog's paths at each file's creation snapshot, including history.

    A refusal is raised only once the connection and its cursors are closed, so it leaves no
    open handle on the copied catalog (Windows cannot remove an open file). A file scheduled for
    deletion outside the data path belongs to the folder the catalog was moved from; it is not
    one of this root's files and is never followed (``relocate_catalog`` re-roots them)."""
    found: set[str] = set()
    with closing(
        sqlite3.connect(sqlite_read_only_uri(checked_backup_path(catalog)), uri=True)
    ) as con:
        base = _catalog_data_path(con, catalog)
        files = "SELECT " + _FILE_PARTS + _REFERENCED.replace("{m}", "")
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
        raise backup_refusal(*refused)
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
        if not portable_body_handle(named):
            return ("backup_manifest_invalid", f"{catalog} references unsafe file {named}")
        found.add(named)
    return None


def configure_read_cache(connection: Any) -> None:
    """Keep Parquet metadata in DuckDB and reuse the OS cache for local file data."""
    connection.execute("SET parquet_metadata_cache = true").complete()


def lake_thread_config(threads: int | None = None) -> dict[str, int]:
    """Size both of a new lake instance's pools within its execution and Host limits."""
    width = cpu_width(min(threads or LAKE_THREAD_CEILING, LAKE_THREAD_CEILING))
    return {"threads": width, "async_threads": width}


def duckdb_session(
    root: Path,
    *,
    threads: int | None = None,
    memory_bytes: int | None = None,
    owner_lifetime: bool = False,
) -> Any | None:
    """An in-memory DuckDB session with the SQLite scanner and DuckLake loaded from their installed
    wheels, every download off; None without the data extra. The caller closes it."""
    try:
        import duckdb  # noqa: F401  # lazy: DuckDB is the optional data extra; without it the session defers
    except ImportError:
        return None
    connection = storage.connect(
        storage.MEMORY,
        owner_lifetime=owner_lifetime,
        config={
            "extension_directory": str(root / "extensions"),
            "autoinstall_known_extensions": False,
            "autoload_known_extensions": False,
            **lake_thread_config(threads),
            **({} if memory_bytes is None else {"memory_limit": f"{memory_bytes}B"}),
        },
    )
    try:
        load_extensions(connection)
        bound_reads(connection)
    except ModuleNotFoundError:
        connection.close()
        return None
    except BaseException:
        connection.close()
        raise
    return connection


def enable_catalog_wal(root: Path, *, connection: sqlite3.Connection | None = None) -> None:
    """Set WAL before any DuckLake attachment, using the writer's handle if supplied."""
    path = root / "machine" / "catalog.sqlite"
    with (
        closing(sqlite3.connect(path))
        if connection is None
        else nullcontext(connection) as connection
    ):
        if connection.execute("PRAGMA journal_mode = WAL").fetchone() != ("wal",):
            raise DataError(
                f"the local catalog at {path} could not enable WAL",
                code="data_layer.history_unavailable",
            )


def hold_catalog(root: Path, *, initialize: bool = False) -> sqlite3.Connection | None:
    """An idle connection that keeps the writable catalog open between its writer's transactions,
    on Windows; None elsewhere. Close it after the writer.

    DuckDB's SQLite extension opens the catalog for each transaction and closes it after, and the
    last connection to close a WAL database checkpoints it: on Windows three more FlushFileBuffers
    after each commit's own. Held open, holding no transaction, it leaves the checkpoint to SQLite's
    automatic one and to its own close; each commit is synced as before. Only Windows, where locks
    belong to a handle: on POSIX one process's locks never conflict, so it would not keep a close
    from being the last, and a second SQLite library closing a descriptor drops the other's locks.
    """
    if os.name != "nt":
        return None
    path = root / "machine" / "catalog.sqlite"
    # The port's close may run on another thread than its open; the connection is never used.
    held = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
    try:
        if initialize:
            enable_catalog_wal(root, connection=held)
        held.execute("SELECT count(*) FROM sqlite_master").fetchone()  # opens the WAL index
    except BaseException:
        held.close()
        raise
    return held


def attach_catalog(
    connection: Any,
    root: Path,
    *,
    name: Literal["lake", "read_lake"] = "lake",
    read_only: bool = False,
) -> None:
    """Attach the catalog at its own root with the extensions already loaded."""
    catalog_path = sql_path(root / "machine" / "catalog.sqlite")
    data = sql_path(root / "data")
    mode = "READ_ONLY" if read_only else "DATA_INLINING_ROW_LIMIT 1000"
    try:
        connection.execute(
            f"ATTACH 'ducklake:sqlite:{catalog_path}' AS {name} (DATA_PATH '{data}/', {mode})"
        ).complete()
    except Exception as error:
        from duckdb import Error  # lazy: only a DuckLake error can name the stored path

        if not isinstance(error, Error):
            raise
        _, mismatch, recorded = str(error).partition(
            'does not match existing data path in the catalog "'
        )
        if not mismatch:
            raise
        original_data, _, _ = recorded.rpartition('".')
        raise DataError(
            f"The data root at {root} has a catalog bound to {original_data}. "
            f"Point {DATA_ROOT_ENV} at the original root or restore a machine backup here.",
            code="data_layer.root_moved",
        ) from error


def open_writer_catalog(
    root: Path, owner: Any, *, wal_held: bool = False
) -> sqlite3.Connection | None:
    """Attach the writer's catalog and return its held WAL connection on Windows."""
    if wal_held:
        attach_catalog(owner, root)
        return None
    kept: list[sqlite3.Connection] = []
    if not catalog(root, owner=owner, keep_attached=True, kept_wal=kept):
        attach_catalog(owner, root)
        return hold_catalog(root)
    return kept[0] if kept else None


def catalog(
    root: Path,
    *,
    owner: Any = None,
    keep_attached: bool = False,
    kept_wal: list[sqlite3.Connection] | None = None,
) -> bool | None:
    """Create the catalog when absent and hand its initializing WAL handle to its writer."""
    if importlib.util.find_spec("duckdb") is None:
        return None
    path = root / "machine" / "catalog.sqlite"
    if path.exists():
        return False
    connection = duckdb_session(root) if owner is None else storage.cursor(owner)
    if connection is None:
        return None
    with ExitStack() as wal:
        attached = created = False
        try:
            held = hold_catalog(root, initialize=True) if kept_wal is not None else None
            if held is None:
                enable_catalog_wal(root)
            else:
                wal.callback(held.close)
            attach_catalog(connection, root)
            attached = True
            connection.execute("USE lake").complete()
            # Three commits, each in file order: every schema, then every table, then every option
            # call. A table in its schema's commit stores the absolute data path. A backup or a
            # copy then reads the first root's files. A later commit keeps the path relative.
            written = statements(schema_text("catalog.sql"))
            runs: dict[str, list[str]] = {"CREATE SCHEMA": [], "": [], "CALL ": []}
            for statement in written:
                kind = next(
                    (kind for kind in runs if kind and statement.upper().startswith(kind)), ""
                )
                runs[kind].append(statement)
            for run in runs.values():
                with storage.transaction(connection):
                    for statement in run:
                        connection.execute(statement).complete()
            created = True
        finally:
            connection.close()
            if owner is not None and attached and not (keep_attached and created):
                with closing(storage.cursor(owner)) as detach:
                    detach.execute("DETACH lake").complete()
        if held is not None and kept_wal is not None:
            kept_wal.append(held)
            wal.pop_all()  # the writer now holds the connection through its own close
        return True


def require_catalog_attachment(root: Path, identity: tuple[object, ...] | None) -> None:
    """Refuse when the attached catalog no longer owns this root's catalog file."""
    if identity != FileDigestTrust.identity(root / "machine" / "catalog.sqlite"):
        raise DataError(
            f"The attached catalog at {root} was replaced", code="data_layer.history_unavailable"
        )


def catalog_matches(lake: Any, *, name: str = "lake") -> dict[str, dict[str, tuple[str, bool]]]:
    """Refuse catalog tables whose columns differ from catalog.sql; each world table's columns
    otherwise, by its name: their type and whether every row has them.

    Tables a later step adds (a feature set's) are not catalog.sql's and are not compared here;
    a declared table's are compared where it is bound (`world_tables.views`).
    """
    declared = {
        f"{schema}.{table}": re.findall(r"^  (\w+) ", body, re.M)
        for schema, table, body in re.findall(
            r"^CREATE TABLE (\w+)\.(\w+) \((.*?)^\);", schema_text("catalog.sql"), re.M | re.S
        )
    }
    held: dict[str, list[str]] = {}
    world: dict[str, dict[str, tuple[str, bool]]] = {}
    for schema, table, column, kind, nullable in lake.execute(
        "SELECT schema_name, table_name, column_name, data_type, is_nullable FROM duckdb_columns()"
        " WHERE database_name = ? ORDER BY schema_name, table_name, column_index",
        (name,),
    ).fetchall():
        held.setdefault(f"{schema}.{table}", []).append(column)
        if schema == "world":
            world.setdefault(table, {})[column] = (kind, not nullable)
    moved = sorted(name for name, columns in declared.items() if held.get(name) != columns)
    if moved:
        raise DataError(
            f"the data root's catalog was made by another catalog schema ({', '.join(moved)}"
            " differ). To use this version, start a fresh data root.",
            code="data_layer.schema_mismatch",
        )
    return world


def local_identity(root: Path) -> str:
    """What names this data root and no other: made here, once, and in no backup of it, so a root
    restored at its path has another. Asked for by the process that holds the root's log."""
    path = root / "machine" / "identity"
    if not path.is_file():
        made = path.with_name(f"identity.{uuid4().hex}")
        write_new(made, uuid4().hex.encode("ascii"))
        replace_durably(made, path)
    return path.read_text(encoding="ascii")


def refuse_return(path: Path, *, alone: bool = False, settle: bool = False) -> None:
    """Refuse a data root that changes places with its backup now, or was left away from its place
    by a return that was cut: another made there meanwhile would hide it."""
    why = storage.settle_return(path) if settle else storage.returning(path, alone=alone)
    if why is not None:
        said = {
            storage.RUNNING: "is being put back to a backup now; ask again when that has ended",
            storage.CUT: "was being put back to a backup and that was cut before it had its place"
            " again; `alphalattice backup restore --data-root-backup` goes on with it",
        }
        raise DataError(f"the data root {path} {said[why]}", code=why)


@contextmanager
def _making(path: Path) -> Iterator[None]:
    """Make what a data root lacks while no return of it runs: its lock is held meanwhile. A
    folder no lock can be made beside is one no return can move either."""
    lock, held = storage.return_lock(path.resolve()), None
    with suppress(OSError):  # still another's: `_database` tells whose log stands
        held = storage.hold_soon(lock, MAKING_DELAYS, meanwhile=partial(refuse_return, path))
    try:
        refuse_return(path, alone=held is not None)
        yield
    finally:
        if held is not None:
            storage.drop(held, lock)


MAKING_DELAYS: Final = (0.02,) * 250
"""How long a start waits for another that makes the same data root."""


def create_data_root(path: Path, *, before_log_writer: bool = False) -> DataRoot:
    """Make the data root at `path`, or find it whole; running it again changes nothing.

    On the Host startup path, the writer reads the live schema before publishing the log.
    A root that stands is only looked at, and none is made while one is put back to a backup
    (`refuse_return`).
    """
    log = path / "machine/log.sqlite"
    if log.is_file() and all((path / folder).is_dir() for folder in FOLDERS):
        refuse_return(path)
        require_log_schema(log, before_writer=before_log_writer)
        return DataRoot(path=path, created=())
    with _making(path):
        return _create_data_root(path, before_log_writer=before_log_writer)


def _create_data_root(path: Path, *, before_log_writer: bool) -> DataRoot:
    created = []
    machine = path / "machine"
    if not machine.is_dir():
        make_body_directory(machine)
        created.append("machine")
    made_log = _database(machine / "log.sqlite", build_log, before_writer=before_log_writer)
    for folder in FOLDERS[1:]:
        directory = path / folder
        if not directory.is_dir():
            make_body_directory(directory)
            created.append(folder)
    if made_log:
        local_identity(path)
        created.append("machine/log.sqlite")
    return DataRoot(path=path, created=tuple(created))
