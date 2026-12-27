"""What a workspace has verified once, recorded so that no later read computes it again.

- A **year fact** vouches for one calendar year of a market-store table's rows. It sits in the
  store (`verified_year_fact`) and answers only under the store's seal epoch
  (`WorkspaceDatabase.seal_epoch`) and the reader's basis (the rule or view it was made under).
  The rows' writers forget or renew the years they touch in their own transactions, so only an
  edit none of them made could leave a fact stale, and the epoch ends every fact then.
- A **file's digest** is the hashing owner's trust record (`FileDigestTrust`): taken once,
  by its writer after the bytes are on disk and renamed into place or by a read whose stamp
  held and was settled, and trusted until the file's stamp (identity, size, modification and
  change time) changes. A stamp inside the racy tick is hashed again. Under a workspace whose
  writer lease this process holds, the record is kept across processes in
  `runtime/file-trust.jsonl`, keyed by the path under the workspace; elsewhere it lives for
  the process. ``ALPHALATTICE_FILE_TRUST=0`` turns trust off: every read hashes. Inside
  ``full_content_proof()`` (an entry, an export, the scrub: LAWS.md EV2) every sealed file is
  proved from its bytes. Deliberately restoring timestamps is outside the accidental-change
  model.
- A **file fact** binds a value derived from a file's bytes to its kind and the file's
  BLAKE3 digest. xxh3 indexes the complete canonical key; a hit compares that key. It is kept
  beside the digests in `runtime/verified-files.jsonl`, or for the process.
- A **stored body** is proved against its recorded digest and size from the bytes held by the
  read. Its proof is counted for the current stage and is never kept for a later read.
- A **rendering** (a table view) is sealed when its reader renders it from a proved body: by
  the body's digest, its other inputs and the rendered text, for the process only. A later
  check of the same text under the same inputs reads the seal instead of rendering again.

A missing fact only costs the full computation: the records are rebuildable caches, and a
store that predates the year-fact table holds none until its first writer creates it.
"""

from __future__ import annotations

import errno
import json
import os
import re
import zlib
from collections import deque
from collections.abc import Buffer, Callable, Iterable, Iterator, Mapping, MutableMapping, Sequence
from contextlib import ExitStack, contextmanager, suppress
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock
from typing import BinaryIO, Final, Literal, TextIO, cast
from uuid import uuid4

import duckdb

from alphalattice.capabilities.domain_contracts.bounded_memo import (
    FULL_PROOF,
    BoundedMemo,
    open_stage_digests,
)
from alphalattice.capabilities.domain_contracts.domain.errors import (
    WorkspaceConflictError,
    WorkspaceSecurityError,
)
from alphalattice.capabilities.domain_contracts.environment import file_trust
from alphalattice.capabilities.domain_contracts.persistence import (
    replace_durably,
    replace_with_retry,
)
from alphalattice.capabilities.domain_contracts.sealing import proved_file_model_seal
from alphalattice.capabilities.domain_contracts.spans import span
from alphalattice.control.workspace_runtime.database import table_columns
from alphalattice.control.workspace_runtime.paths import resolve_confined
from alphalattice.kernel import storage
from alphalattice.kernel.clock import wall_time, wall_time_ns
from alphalattice.kernel.config import data_root
from alphalattice.kernel.identity import (
    RACY_SECONDS,
    FileDigestTrust,
    PublishedProof,
    Sealed,
    SealingOutput,
    SealRead,
    Stamp,
    TrustEntry,
    bind_sealed,
    blake3_from_hex,
    blake3_hex,
    change_xxh3_128_hex,
    handle_stamp,
    integrity_blake3,
    integrity_blake3_path,
    is_blake3,
    seal_bytes,
    tagged_blake3,
    whole_digest,
)

FILE_FACTS = Path("runtime") / "verified-files.jsonl"
FILE_TRUST = Path("runtime") / "file-trust.jsonl"
FILE_TRUST_SCRUB = Path("runtime") / "file-trust-scrub.json"
WORLD_OBJECT: Final = b"alphalattice-source-object world 1\n"
"""A locator for a raw, BLAKE3-addressed body held by the World store."""
SOURCE_OBJECT_ZLIB: Final = b"alphalattice-source-object zlib 1\n"
"""One zlib stream whose declared size and digest describe its decoded body."""
_WORLD_DIGEST = re.compile(rb"[0-9a-f]{64}")
_SCRUB_STARTED = '"scrub-start-v1"'
_SCRUB_CHECKED = '"scrub-checked-v1"'
_SCRUB_DISCARDED = '"scrub-discard-v1"'
_CONTENT_KIND = "\x00content-v2:"
_FULL_PROOF = FULL_PROOF
"""Open inside ``full_content_proof()``: what a proof has shown, shared by its reads."""
_FILE_OBSERVATIONS: ContextVar[BoundedMemo[str, Stamp] | None] = ContextVar(
    "verified_file_observations", default=None
)
_PUBLISHED_BODIES: ContextVar[BoundedMemo[object, PublishedProof] | None] = ContextVar(
    "verified_published_bodies", default=None
)

type _BodyKey = tuple[object, ...]


@dataclass(frozen=True, slots=True)
class _BodyProof:
    stored: bytes | None
    body: bytes
    physical_digest: str | None = None


type _BodyEntry = _BodyProof | _BodyKey
_BODY_PROOFS: ContextVar[BoundedMemo[_BodyKey, _BodyEntry] | None] = ContextVar(
    "verified_body_proofs", default=None
)
_BODY_PROOF_BYTES = 40 * 1024 * 1024
"""Room for one maximum admitted Evidence body, 20,000,000 bytes, and its legacy encoded stream."""
_MODEL_BYTES = 64 * 1024 * 1024
"""The run's validated models, by their files' bytes: a model is about the size of its JSON."""
_VERIFIED_MODELS: ContextVar[BoundedMemo[tuple[object, ...], object] | None] = ContextVar(
    "verified_models", default=None
)


def _model_memo() -> BoundedMemo[tuple[object, ...], object]:
    return BoundedMemo(
        byte_capacity=_MODEL_BYTES, retained_size_estimate=lambda key, _: cast(Stamp, key[1])[2]
    )


def _body_proof_size(key: _BodyKey, value: _BodyEntry) -> int:
    if not isinstance(value, _BodyProof):
        return 0  # An alias retains its key, not the proved bytes.
    stored, body = value.stored, value.body
    return len(body) + (len(stored) if stored is not None and stored is not body else 0)


def _kept_body(
    proofs: BoundedMemo[_BodyKey, _BodyEntry], key: _BodyKey
) -> tuple[_BodyKey, _BodyProof] | None:
    held = proofs.get(key)
    if isinstance(held, tuple):
        key = held
        held = proofs.get(key)
    return (key, held) if isinstance(held, _BodyProof) else None


_Key = tuple[str, str]
_Entry = tuple[tuple[int, int, int], str]
_LOCK = Lock()
_Publish = Callable[[Callable[[], None]], bool]
_KEPT: dict[Path, BoundedMemo[_Key, _Entry]] = {}
"""Per workspace whose writer lease this process holds: its file facts by path and kind."""
_PROCESS: BoundedMemo[_Key, _Entry] = BoundedMemo()
"""File facts outside a kept workspace, by absolute path and kind, for this process."""
_TRUSTED: dict[Path, BoundedMemo[str, TrustEntry]] = {}
"""Per kept workspace: each file's trusted digest by its path under the workspace."""
_TRUSTED_PROCESS: BoundedMemo[str, TrustEntry] = BoundedMemo()
"""Trusted digests outside a kept workspace, by absolute path, for this process."""
_TRUST_LINES: dict[Path, int] = {}
"""Per kept workspace: the lines its trust journal holds, so its idle job compacts it in time."""
_TRUST_STALE: set[Path] = set()
"""Kept workspaces whose trust journal may name a file the workspace no longer holds: each one
loaded, and each whose scrub skipped a file. The idle job decides which files remain."""
_PACK_TRUST: ContextVar[tuple[Path, frozenset[str], dict[str, TrustEntry]] | None] = ContextVar(
    "pinned_pack_trust", default=None
)


class _TrustJournal:
    """The trust record's store: a kept workspace's map and journal, else the process map."""

    def __init__(self) -> None:
        """Serialize durable writes separately from the in-memory trust lookup."""
        self._writer = Lock()
        self._pending: dict[tuple[Path, str], TrustEntry] = {}

    def place(self, path: Path) -> tuple[MutableMapping[str, TrustEntry], str]:
        absolute = Path(os.path.abspath(path))
        pack = _PACK_TRUST.get()
        if pack is not None and absolute.is_relative_to(pack[0]):
            directory, names, entries = pack
            key = absolute.relative_to(directory).as_posix()
            if key in names:
                return entries, key
        _keep_data_root(absolute)
        with _LOCK:
            for root, entries in _TRUSTED.items():
                if absolute.is_relative_to(root):
                    return entries, absolute.relative_to(root).as_posix()
            return _TRUSTED_PROCESS, str(absolute)

    def kept(self, path: Path, key: str, entry: TrustEntry) -> None:
        absolute = Path(os.path.abspath(path))
        pack = _PACK_TRUST.get()
        if pack is not None and absolute.is_relative_to(pack[0]):
            return
        with _LOCK:
            root = next((root for root in _TRUSTED if absolute.is_relative_to(root)), None)
            if root is None or _TRUSTED[root].get(key) != entry:
                return
            self._pending[root, key] = entry
            acquired = self._writer.acquire(blocking=False)
        if acquired:
            self._flush()

    def mark_scrub(self, workspace: Path, marker: str, publish: _Publish) -> bool:
        """Seal the scan's journal boundary before hashing or advancing its cadence."""

        def publish_marker(append: Callable[[], None]) -> bool:
            def write() -> None:
                if not self._writer.acquire(blocking=False):
                    raise BlockingIOError(errno.EBUSY, os.strerror(errno.EBUSY))
                try:
                    append()
                finally:
                    self._writer.release()

            return publish(write)

        # Only kept() drains queued facts. The marker's bytes are published before
        # fsync, so foreground writers can persist their own facts during the sync.
        if not _append(workspace / FILE_TRUST, "\n" + marker + "\n", publish=publish_marker):
            return False
        _counted(Path(os.path.abspath(workspace)), 2)
        return True

    def _flush(self) -> None:
        # Write one batch. New arrivals stay queued for the next journal advance.
        try:
            with _LOCK:
                pending = {
                    (root, key): entry
                    for (root, key), entry in self._pending.items()
                    if (kept := _TRUSTED.get(root)) is not None and kept.get(key) == entry
                }
                self._pending.clear()
            for (root, key), entry in pending.items():
                if _append(root / FILE_TRUST, _trust_line((key, entry))):
                    _counted(root, 1)
        finally:
            self._writer.release()

    def compact(self, workspace: Path, publish: _Publish) -> bool:
        """Rewrite a due trust journal to its held files' entries, as its next load reads them.

        The journal is read from its own bytes, with no lock and outside admission; its markers
        apply as at a load, so a sealed discard holds. The probes and the staged file are made
        there too. Only the replace, the compaction's one visible write, goes through `publish`
        (the Host's idle boundary), and only while the journal is the one read: a fact appended
        since leaves it for the next idle run. False when it yields."""
        root = Path(os.path.abspath(workspace))
        if not _compaction_due(root):
            return True
        journal = root / FILE_TRUST
        try:
            with journal.open("rb") as stream:
                size = os.fstat(stream.fileno()).st_size
                lines = stream.read(size).decode("utf-8", errors="replace").splitlines()
        except FileNotFoundError:
            size, lines = -1, []
        durable = _entries(lines, _trust_entry, trust_journal=True)
        items = cast(list[tuple[str, TrustEntry]], list(durable.items())[-_PROCESS.capacity :])
        held, dropped = [], []
        for item in items:
            (held if _held(root, item[0]) else dropped).append(item)
        bound = 2 * min(len(items), _PROCESS.capacity) + 1024
        if not dropped and len(items) == len(durable) and len(lines) <= bound:
            with _LOCK:
                _TRUST_STALE.discard(root)  # every file it names is held: nothing to rewrite
            return True
        staged = journal.with_name(f"{journal.name}.{os.getpid()}.partial")
        replaced = False

        def replace() -> None:
            nonlocal replaced
            if not self._writer.acquire(blocking=False):
                return
            try:
                if _size(journal) == size:
                    replace_with_retry(staged, journal)
                    replaced = True
                    with _LOCK:  # under the writer, before a later append is counted
                        _TRUST_LINES[root] = len(held)
                        _TRUST_STALE.discard(root)
                        kept = _TRUSTED.get(root)
                        for key, entry in dropped:  # the memo forgets them as the journal did
                            if kept is not None and kept.get(key) == entry:
                                del kept[key]
            finally:
                self._writer.release()

        try:  # a failed write raises to the idle job's bounded retry; the journal stays due
            with staged.open("w", encoding="utf-8") as stream:
                stream.write("".join(map(_trust_line, held)))
                stream.flush()
                os.fsync(stream.fileno())
            publish(replace)
        finally:
            staged.unlink(missing_ok=True)
        return replaced


def _counted(root: Path, lines: int) -> None:
    with _LOCK:
        if root in _TRUST_LINES:
            _TRUST_LINES[root] += lines


def _compaction_due(root: Path) -> bool:
    """Whether a kept workspace's trust journal may name a removed file or outgrew its bound."""
    with _LOCK:
        kept = _TRUSTED.get(root)
        if kept is None:
            return False
        bound = 2 * min(len(kept), kept.capacity) + 1024
        return root in _TRUST_STALE or _TRUST_LINES.get(root, 0) > bound


def _held(root: Path, key: str) -> bool:
    """Whether the workspace still holds a trusted file, read as the scrub reads it: an entry
    the confined resolver refuses, or an unreachable one, is dropped from this rebuildable cache."""
    try:
        return resolve_confined(root, key).is_file()
    except (OSError, WorkspaceSecurityError):
        return False


def _size(path: Path) -> int:
    try:
        return path.stat().st_size
    except FileNotFoundError:
        return -1


_TRUST_JOURNAL = _TrustJournal()
_DIGEST_TRUST = FileDigestTrust(
    store=_TRUST_JOURNAL,
    lock=_LOCK,
    span=span,
    time_ns=lambda: wall_time_ns(),
    trusting=file_trust,
    observations=_FILE_OBSERVATIONS.get,
    published=_PUBLISHED_BODIES.get,
)


def _seal_read(path: Path, digest: str, handle: BinaryIO) -> SealRead:
    """Read the file seal through its owner unless LAWS.md EV2 requires full byte proof."""
    if full_proof():
        return False, None, False
    return _DIGEST_TRUST.seal_read(path, digest, handle)


# The data layer's writers record their parts' digests here, and its readers ask it.
@contextmanager
def _keep_pack_proofs(directory: Path, names: frozenset[str]) -> Iterator[None]:
    """Keep one bound file-trust snapshot beside, and outside, the installed pack."""
    if full_proof() or not file_trust():
        yield
        return
    journal = directory.with_name(f".{directory.name}.file-trust.jsonl")
    limit = sum(len(json.dumps(name)) + 256 for name in names)
    retained: dict[str, TrustEntry] = {}
    with suppress(OSError, UnicodeError), journal.open("rb") as handle:
        wire = handle.read(limit + 1)
        if len(wire) <= limit:
            decoded = _entries(wire.decode("utf-8").splitlines(), _trust_entry, trust_journal=True)
            retained = {
                key: entry
                for key, entry in decoded.items()
                if isinstance(key, str) and isinstance(entry, TrustEntry) and key in names
            }
    entries = dict(retained)
    token = _PACK_TRUST.set((directory, names, entries))
    try:
        yield
    finally:
        _PACK_TRUST.reset(token)
    if entries != retained:
        _publish_pack_proofs(journal, entries)


def _publish_pack_proofs(journal: Path, entries: dict[str, TrustEntry]) -> None:
    """Atomically replace a rebuildable, bounded pack proof snapshot."""
    staged = None
    try:
        with NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="\n", dir=journal.parent, delete=False
        ) as handle:
            staged = Path(handle.name)
            handle.writelines(map(_trust_line, sorted(entries.items())))
        replace_durably(staged, journal)
    except (OSError, WorkspaceConflictError):
        pass  # A later reader can prove the pinned bytes again.
    finally:
        if staged is not None:
            with suppress(OSError):
                staged.unlink(missing_ok=True)


bind_sealed(_DIGEST_TRUST.sealed, _seal_read, _keep_pack_proofs)
_DATA_ROOTS: set[Path] = set()


def _keep_data_root(absolute: Path) -> None:
    """The data root's sealed parts keep their trust across processes, as a kept workspace's
    files do: its record is loaded at the first lookup or record beneath it, in every process
    that seals or reads a part there (the Host and its Task workers append to one journal)."""
    root = Path(os.path.abspath(data_root()))
    if root in _DATA_ROOTS or not absolute.is_relative_to(root):
        return
    with _LOCK:
        if root in _DATA_ROOTS or root in _TRUSTED:
            return
        _DATA_ROOTS.add(root)
    keep_file_facts(root, shared=True)


def held_digest(
    path: Path,
    *,
    holding: Callable[[str], bool] | None = None,
    whole_file: bool = False,
    handle: BinaryIO | None = None,
    observed: Stamp | None = None,
) -> str | None:
    """The digest the trust record holds for `path` while its stamp holds and is settled, of
    either the digest of its raw bytes or its writer's artifact identity. Never a hash.
    A recorded digest that `holding` refuses answers None before the file is stamped.
    A caller asking for the digest of the whole file accepts only a raw proof.
    `handle` is the file the caller holds open; `observed`, the stamp already read for this
    check."""
    if full_proof():
        return None
    return _DIGEST_TRUST.held(
        path, holding=holding, whole_file=whole_file, handle=handle, observed=observed
    )


def carry_sealed_file_digest(path: Path, digest: str | None) -> None:
    """Pass an admitted immutable file's raw proof to its stage's internal readers."""
    stage = open_stage_digests()
    if stage is not None:
        key = _sealed_file_slot(path)
        if digest is None:
            stage.pop(key, None)
        elif not full_proof() and file_trust():
            stage[key] = (path, digest)


def _sealed_file_slot(path: Path) -> tuple[object, ...]:
    return ("sealed-file-digest", os.path.normcase(os.path.abspath(path)))


def stage_sealed_file_fact(path: Path, kind: str) -> str | None:
    """Read an immutable input's fact under its raw seal, once per stage observation.

    Without a usable seal, all reads in this stage use the existing unsealed path.
    A fresh input admission discards that observation and can carry its new proof.
    """
    stage = open_stage_digests() if file_trust() and not full_proof() else None
    key = _sealed_file_slot(path)
    held = stage.get(key) if stage is not None else None
    if held is None:
        digest = held_digest(path, whole_file=True)
        if stage is not None:
            stage[key] = (path, digest or "")
    else:
        digest = held[1]
    return file_fact(path, kind, _content=digest) if digest else None


def named_digest(path: Path, observed: os.stat_result) -> str | None:
    """The digest the trust record names for the file `observed` saw, of either tag, without
    opening it; for binding a file fact, which a reader trusts only through `held_digest`."""
    return _DIGEST_TRUST.named(path, observed)


def ensure_year_fact_schema(connection: duckdb.DuckDBPyConnection) -> None:
    """Create the store's year-fact table; its schema owners call this beside their own."""
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS verified_year_fact (
            kind VARCHAR NOT NULL, scope VARCHAR NOT NULL, year INTEGER NOT NULL,
            basis VARCHAR NOT NULL, epoch VARCHAR NOT NULL, value VARCHAR NOT NULL,
            PRIMARY KEY (kind, scope, year)
        )
        """
    )


def _year_facts_held(connection: duckdb.DuckDBPyConnection) -> bool:
    # Asked of the catalog, never by a failed read: a failed statement ends the caller's
    # transaction. The file's schema is read once until a writer changes it (`table_columns`).
    return bool(table_columns(connection, "verified_year_fact"))


def year_facts(
    connection: duckdb.DuckDBPyConnection,
    *,
    kind: str,
    scope: str,
    basis: str,
    epoch: str,
    years: Iterable[int],
) -> dict[int, str]:
    """The recorded values of `scope`'s years that still vouch under `basis` and `epoch`."""
    return year_facts_by_scope(
        connection, kind=kind, basis=basis, epoch=epoch, wanted={scope: years}
    )[scope]


def year_facts_by_scope(
    connection: duckdb.DuckDBPyConnection,
    *,
    kind: str,
    basis: str,
    epoch: str,
    wanted: Mapping[str, Iterable[int]],
) -> dict[str, dict[int, str]]:
    """`year_facts` of many scopes, each its own years, in one read."""
    years = {scope: sorted(set(each)) for scope, each in wanted.items()}
    found: dict[str, dict[int, str]] = {scope: {} for scope in years}
    scopes = [scope for scope, each in years.items() if each]
    if not scopes or not _year_facts_held(connection):
        return found
    for scope, year, value in connection.execute(
        "SELECT scope, year, value FROM verified_year_fact WHERE kind = ? AND basis = ? "
        "AND epoch = ? AND list_contains(?::VARCHAR[], scope)",
        [kind, basis, epoch, scopes],
    ).fetchall():
        if int(year) in years[str(scope)]:
            found[str(scope)][int(year)] = str(value)
    return found


def record_year_facts(
    connection: duckdb.DuckDBPyConnection,
    *,
    kind: str,
    scope: str,
    basis: str,
    epoch: str,
    values: Mapping[int, str],
) -> None:
    """Record `scope`'s year values, verified now, in the caller's transaction."""
    record_year_facts_by_scope(
        connection, kind=kind, basis=basis, epoch=epoch, values={scope: values}
    )


def record_year_facts_by_scope(
    connection: duckdb.DuckDBPyConnection,
    *,
    kind: str,
    basis: str,
    epoch: str,
    values: Mapping[str, Mapping[int, str]],
) -> None:
    """`record_year_facts` of many scopes in one statement."""
    rows = [
        (scope, int(year), value)
        for scope, each in values.items()
        for year, value in {int(year): value for year, value in each.items()}.items()
    ]
    if rows:
        if not _year_facts_held(connection):
            ensure_year_fact_schema(connection)
        # One statement for every year: a row-by-row executemany costs a statement per year.
        scopes, years, kept = map(list, zip(*rows, strict=True))
        connection.execute(
            "INSERT OR REPLACE INTO verified_year_fact"
            " SELECT ?, unnest(?::VARCHAR[]), unnest(?::INTEGER[]), ?, ?, unnest(?::VARCHAR[])",
            [kind, scopes, years, basis, epoch, kept],
        )


def forget_year_facts(
    connection: duckdb.DuckDBPyConnection,
    kind: str,
    *,
    years: Iterable[int] | None = None,
    pairs: Iterable[tuple[str, int]] | None = None,
) -> None:
    """End the facts a write touches, in the writer's transaction.

    `years` ends those years of every scope, `pairs` those (scope, year) blocks, and neither
    ends every fact of the kind.
    """
    if not _year_facts_held(connection):
        return
    if years is None and pairs is None:
        connection.execute("DELETE FROM verified_year_fact WHERE kind = ?", [kind])
    if years is not None and (wanted := sorted(set(years))):
        connection.execute(
            "DELETE FROM verified_year_fact WHERE kind = ? AND list_contains(?::INTEGER[], year)",
            [kind, wanted],
        )
    if pairs is not None and (blocks := sorted(set(pairs))):
        scopes, block_years = map(list, zip(*blocks, strict=True))
        connection.execute(
            "DELETE FROM verified_year_fact AS fact USING (SELECT unnest(?::VARCHAR[]) AS scope,"
            " unnest(?::INTEGER[]) AS year) AS block"
            " WHERE fact.kind = ? AND fact.scope = block.scope AND fact.year = block.year",
            [scopes, block_years, kind],
        )


def configure_file_facts(*, capacity: int | None = None) -> None:
    """Bound retained RAM facts, preserving active writer leases and the persistent journals."""
    global _PROCESS, _TRUSTED_PROCESS
    with _LOCK:
        for kept in (_KEPT, _TRUSTED):
            for root, previous in list(kept.items()):
                retained = BoundedMemo(capacity=capacity, owner_lifetime=True)
                retained.update(previous)
                kept[root] = retained
        facts = BoundedMemo[_Key, _Entry](capacity=capacity, owner_lifetime=True)
        facts.update(_PROCESS)
        trusted = BoundedMemo[str, TrustEntry](capacity=capacity, owner_lifetime=True)
        trusted.update(_TRUSTED_PROCESS)
        _PROCESS, _TRUSTED_PROCESS = facts, trusted


def keep_file_facts(workspace: Path, *, shared: bool = False) -> None:
    """Keep file digests and facts for `workspace` across processes; its writer lease's holder
    calls this, once per process. A `shared` root's journals, which other processes append to
    while this one reads them (the data root's), are read here and never rewritten."""
    root = Path(os.path.abspath(workspace))
    facts, _ = _journal(root / FILE_FACTS, _fact_entry, _line, rewrite=not shared)
    # The lease's load probes no file: the idle job decides which of the journal's files remain.
    trusted, lines = _journal(root / FILE_TRUST, _trust_entry, _trust_line, rewrite=False)
    with _LOCK:
        for kept, entries in ((_KEPT, facts), (_TRUSTED, trusted)):
            retained = BoundedMemo(capacity=_PROCESS.capacity, owner_lifetime=True)
            retained.update(entries)
            kept[root] = retained
        _TRUST_LINES[root] = lines
        _TRUST_STALE.add(root)


def release_file_facts(workspace: Path) -> None:
    """Stop keeping `workspace`'s file digests and facts in this process (its lease closed)."""
    root = Path(os.path.abspath(workspace))
    with _LOCK:
        _KEPT.pop(root, None)
        _TRUSTED.pop(root, None)
        _TRUST_LINES.pop(root, None)
        _TRUST_STALE.discard(root)


def _journal(
    path: Path,
    entry: Callable[[list[object]], tuple[object, object]],
    line: Callable[[tuple[object, object]], str],
    *,
    rewrite: bool = True,
) -> tuple[dict[object, object], int]:
    """A journal's latest entry per key and the lines it holds. Without `rewrite` (the trust
    journal) nothing is rewritten here: its idle job compacts it."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        lines = []
    entries = _entries(lines, entry, trust_journal=path.name == FILE_TRUST.name)
    if not rewrite:
        return entries, len(lines)
    # A changing file must not leave an unbounded series of keys in the journal.
    capacity = _PROCESS.capacity
    if len(lines) > 2 * min(len(entries), capacity) + 1024:
        # An entry is checked at use; dropping older ones only costs a future miss.
        entries = dict(list(entries.items())[-capacity:])
        staged = path.with_name(f"{path.name}.{os.getpid()}.partial")
        try:
            staged.write_text("".join(map(line, entries.items())), encoding="utf-8")
            replace_with_retry(staged, path)
        except OSError:
            staged.unlink(missing_ok=True)
    return entries, len(lines)


def _entries(
    lines: list[str], entry: Callable[[list[object]], tuple[object, object]], *, trust_journal: bool
) -> dict[object, object]:
    """A journal's latest entry per key; in the trust journal, as its scrub markers leave it."""
    entries: dict[object, object] = {}
    incomplete = False
    for text in lines:
        if trust_journal and text == _SCRUB_STARTED:
            if incomplete:
                entries.clear()  # an earlier process did not seal its scan
            incomplete = True
            continue
        if trust_journal and text in {_SCRUB_CHECKED, _SCRUB_DISCARDED}:
            if text == _SCRUB_DISCARDED:
                entries.clear()
            incomplete = False
            continue
        try:
            key, value = entry(json.loads(text))
        except (ValueError, TypeError):
            continue  # a damaged or older line costs that file one full digest
        entries.pop(key, None)
        entries[key] = value
    if incomplete:
        entries.clear()
    return entries


def _fact_entry(row: list[object]) -> tuple[_Key, _Entry]:
    path, kind, size, mtime, ino, value = row
    if not str(kind).startswith(_CONTENT_KIND):
        raise ValueError("a reusable file fact must bind its BLAKE3 digest")
    return (str(path), str(kind)), ((int(size), int(mtime), int(ino)), str(value))


def _trust_entry(row: list[object]) -> tuple[str, TrustEntry]:
    path, dev, ino, size, mtime, changed, digest, whole_file, *additional = row
    if not isinstance(digest, str) or not is_blake3(digest) or not isinstance(whole_file, bool):
        raise ValueError("a trust row must name a BLAKE3 digest and the bytes it covers")
    seal = None
    if additional:
        (fields,) = additional
        if (
            not whole_file
            or not isinstance(fields, list)
            or len(fields) != 2
            or not all(isinstance(value, str) for value in fields)
        ):
            raise ValueError("a model seal belongs to a whole-file proof")
        seal = cast(tuple[str, str], tuple(fields))
    stamp = (int(dev), int(ino), int(size), int(mtime), int(changed))
    return str(path), TrustEntry(stamp, digest, whole_file, seal)


def _append(journal: Path, line: str, *, publish: _Publish | None = None) -> bool:
    """Append a fact, or publish a durable scrub marker and sync it outside admission."""
    try:
        with ExitStack() as opened:
            log: TextIO | None = None

            def append() -> None:
                nonlocal log
                journal.parent.mkdir(parents=True, exist_ok=True)
                log = opened.enter_context(journal.open("a", encoding="utf-8"))
                log.write(line)
                if publish is not None:
                    log.flush()

            if publish is None:
                append()
            elif not publish(append):
                return False
            else:
                assert log is not None
                os.fsync(log.fileno())
    except OSError:
        if publish is not None:
            raise
        # Rebuildable facts stay in this process if the journal cannot take them.
        return False
    return True


def _content_kind(kind: str, digest: str) -> str:
    canonical = json.dumps([kind, digest], ensure_ascii=False, separators=(",", ":"))
    return _CONTENT_KIND + change_xxh3_128_hex(canonical.encode("utf-8")) + ":" + canonical


def _content_shared(kind: str) -> bool:
    """A kind whose value follows from the file's bytes alone, so any path holding them shares it:
    the columns' digests, and a sealed market index's logical content."""
    return kind in {"columns", "market-index-content-v1"} or kind.startswith("columns-v2:")


@dataclass(frozen=True, slots=True)
class VerifiedRun:
    """What a run's Tasks share of the center's proofs (1125-L-9, 1129-L-18): settled file
    observations, published bodies' proofs and validated models (``run_model``), each keyed by
    the file's identity and stamp, so a file whose identity, size or times moved, or whose stamp
    is unsettled, is proved again; a published body or model is never rewritten in place, so
    its stamp need not have settled. Body proofs, keyed by the bytes object a phase holds, stay
    with the phase."""

    observations: BoundedMemo[str, Stamp] = field(default_factory=BoundedMemo)
    published: BoundedMemo[object, PublishedProof] = field(default_factory=BoundedMemo)
    models: BoundedMemo[tuple[object, ...], object] = field(default_factory=_model_memo)

    def close(self) -> None:
        """Return the run's observations and published proofs when the session that owns the run
        lends or ends its writer. Its validated models stay, within their bound, until the run is
        dropped: each answer is keyed by its file's identity and stamp, observed again at each
        answer, so a lend's next writer, which places a file by rename, never meets a kept one."""
        self.published.close()
        self.observations.close()


@contextmanager
def verified_file_scope(
    *, fresh: bool = False, run: VerifiedRun | None = None, models_of: VerifiedRun | None = None
) -> Iterator[None]:
    """Keep settled file observations for one served request or Task phase; inside a `run`, its
    observations and published bodies' proofs are the run's, shared by its Tasks. A served
    request of a session passes the session's run as `models_of`: it shares the run's validated
    models (``run_model``) with the session's Tasks, and keeps its own observations."""
    if not fresh and _FILE_OBSERVATIONS.get() is not None:
        yield
        return
    observations = BoundedMemo[str, Stamp]() if run is None else run.observations
    published = BoundedMemo[object, PublishedProof]() if run is None else run.published
    owner = run or models_of
    models = _model_memo() if owner is None else owner.models
    bodies: BoundedMemo[_BodyKey, _BodyEntry] = BoundedMemo(
        capacity=64, byte_capacity=_BODY_PROOF_BYTES, retained_size_estimate=_body_proof_size
    )
    token = _FILE_OBSERVATIONS.set(observations)
    published_token = _PUBLISHED_BODIES.set(published)
    body_token = _BODY_PROOFS.set(bodies)
    model_token = _VERIFIED_MODELS.set(models)
    try:
        yield
    finally:
        _VERIFIED_MODELS.reset(model_token)
        _BODY_PROOFS.reset(body_token)
        _PUBLISHED_BODIES.reset(published_token)
        _FILE_OBSERVATIONS.reset(token)
        bodies.close()
        if owner is None:
            models.close()
        if run is None:
            published.close()
            observations.close()


def run_model[T](
    path: Path, key: tuple[object, ...], load: Callable[[], T], *, shared: Callable[[T], bool]
) -> T:
    """The model ``load`` validates from the file at ``path``, once per file version in this run
    or request. The file owner names the version: the file for its lifetime (``identity``: a
    reused inode is another file) and its native change stamp (``version``: a rewrite in place
    moves the change clock, even when the modification time is put back), whichever spelling of
    its path a caller holds. A file whose version the owner cannot name, or that moved during
    the load, is never kept, and a value ``shared`` refuses (one a caller could change) is never
    kept: each caller loads its own. Full proof, or trust switched off, loads every time."""
    models = _VERIFIED_MODELS.get()
    if models is None or full_proof() or not file_trust():
        return load()
    entry = _model_version(path)
    if entry is None:
        return load()  # the reader verifies a version the owner cannot name
    entry += key
    held = models.get(entry)
    if held is not None:
        return cast(T, held)
    value = load()
    if shared(value) and _model_version(path) == entry[:2]:
        models[entry] = value
    return value


def _model_version(path: Path) -> tuple[object, Stamp] | None:
    """The file now at ``path`` and its change stamp, as the file owner names them, or None."""
    identity = FileDigestTrust.identity(path)
    _, stamp = FileDigestTrust.version(path)
    return None if identity is None or stamp is None else (identity, stamp)


@contextmanager
def full_content_proof() -> Iterator[None]:
    """Prove every sealed file read inside from its bytes, answering nothing kept before.

    The edges open it (LAWS.md EV2): an export, a publication, a stage's check of what it just
    wrote, and the scrub. What it proves is shared inside it, so each sealed value is proved once
    per proof; a nested proof joins the outer one. Kept values stay kept for ordinary reads.
    """
    if _FULL_PROOF.get() is not None:
        yield
        return
    proof: BoundedMemo[tuple[object, ...], object] = BoundedMemo()
    token = _FULL_PROOF.set(proof)
    try:
        yield
    finally:
        _FULL_PROOF.reset(token)
        proof.close()


def full_proof() -> bool:
    """Whether a read proves its sealed bytes now: inside ``full_content_proof()``."""
    return _FULL_PROOF.get() is not None


def sealed_file_holds(path: Path, digest: str) -> bool:
    """Whether `path` holds the bytes named by this BLAKE3 file digest.

    An ordinary read takes the digest its writer recorded, or an earlier read proved, while the
    file's stamp holds and is settled, and hashes the file otherwise; inside
    ``full_content_proof()`` the bytes are always hashed. False for a missing, unreadable or
    different file.
    """
    if not is_blake3(digest):
        return False
    try:
        if full_proof():
            with span("hash", "full_proof"), storage.outside(path):
                return integrity_blake3_path(path) == digest
        return _verified(path) == digest
    except OSError:
        return False


def record_sealed_file(
    path: Path,
    sealed: Sealed,
    *,
    published: bool = False,
    whole_file: bool = True,
    durable: bool = True,
    observed_stamp: Stamp | None = None,
) -> str:
    """Record what the writer sealed on its private file once it has been durably renamed.
    A writer that just checked the destination's stamp passes that observation here.
    In the publication scope, a format seal must match the exact stamp of the open descriptor."""
    return _DIGEST_TRUST.written(
        path,
        sealed,
        published=published,
        whole_file=whole_file,
        durable=durable,
        observed_stamp=observed_stamp,
    )


def published_body(path: Path, digest: str | None = None, *, stamp: Stamp | None = None) -> None:
    """Name the file now at `path`, placed or named again by the data layer's publish or link path
    (whose law forbids an in-place rewrite), a published body for this file scope: its first proof
    answers every later read of it while its size and modification time hold, with no hash. A
    caller that just proved it passes that `digest` with the `stamp` it was read under: no open."""
    _DIGEST_TRUST.published_body(path, digest, stamp=stamp)


def write_sealed_file(
    path: Path,
    body: Buffer | Callable[[BinaryIO], object],
    *,
    digest: str | None = None,
    model_seal: tuple[type, str, str] | None = None,
    published: bool = False,
    durable: bool = True,
) -> str:
    """Write `path` through a private sibling that hashes each byte as it is written (bytes in
    hand, or a writer given the stream), publish it durably and record its digest, with the
    verified model seal (model, field, identity) it contains when given: one hash, no read. A
    writer that already hashed its bytes in hand names their `digest`, and they are not hashed
    again. A `published` body (one its owner never rewrites in place) answers later reads in this
    scope with that digest, even inside the racy tick (``published_body``).
    A compatibility publisher with atomic placement uses `durable=False`: its file proof
    stays with this process, and neither the stage nor its seal is forced to disk here."""
    staged = path.with_name(f".{path.name}.{uuid4().hex}.partial")
    kind = None if model_seal is None else (_model_seal_kind(*model_seal[:2]), model_seal[2])
    try:
        if callable(body):
            with SealingOutput(staged) as output:
                body(cast(BinaryIO, output))
                sealed = output.seal()
        else:
            sealed = seal_bytes(staged, body, digest)
        if durable:
            replace_durably(staged, path)
            return _DIGEST_TRUST.written(path, sealed, model_seal=kind, published=published)
        replace_with_retry(staged, path)
        return _DIGEST_TRUST.written(
            path, sealed, model_seal=kind, published=published, durable=False
        )
    except BaseException:
        staged.unlink(missing_ok=True)
        raise


class FileTrustScrub:
    """Re-prove a kept workspace's trust records one file at a time."""

    def __init__(
        self, workspace: Path, *, clock: Callable[[], datetime], period: timedelta
    ) -> None:
        """Restore the workspace's completed cadence and start with no in-flight scan."""
        self.workspace = Path(os.path.abspath(workspace))
        self.clock, self.period = clock, period
        now = clock()
        self.next_due = now
        try:
            receipt = resolve_confined(self.workspace, FILE_TRUST_SCRUB.as_posix())
            finished = datetime.fromisoformat(json.loads(receipt.read_bytes())["finished_at"])
            if finished.tzinfo is not None and finished <= now:
                self.next_due = finished + period
        except (OSError, ValueError, KeyError, TypeError, WorkspaceSecurityError):
            pass  # absent or unreadable cadence evidence makes a scrub due
        self._remaining: deque[str] | None = None
        self._journal_open = False
        self._checked = self._skipped = self._mismatches = 0
        self._first_mismatch: str | None = None

    def run(
        self,
        available: Callable[[], bool],
        *,
        publish: _Publish | None = None,
    ) -> bool:
        """Perform a due scrub, returning False if it yields to foreground work."""

        def write(action: Callable[[], None]) -> bool:
            if publish is not None:
                return publish(action)
            if not available():
                return False
            action()
            return True

        if not file_trust() or self.clock() < self.next_due:
            return True
        if not available():
            return False
        if self._remaining is None:
            with _LOCK:
                remaining = deque(_TRUSTED.get(self.workspace, ()))
            if not _TRUST_JOURNAL.mark_scrub(self.workspace, _SCRUB_STARTED, write):
                return False
            self._journal_open = True
            self._remaining = remaining
            self._checked = self._skipped = self._mismatches = 0
            self._first_mismatch = None
        while self._remaining:
            if not available():
                return False
            relative = self._remaining.popleft()
            try:
                result = _DIGEST_TRUST.scrub(resolve_confined(self.workspace, relative))
            except (OSError, WorkspaceSecurityError):
                result = None
            if result is None:
                self._skipped += 1
                with _LOCK:
                    _TRUST_STALE.add(self.workspace)  # its idle compaction decides if it remains
                continue
            self._checked += 1
            if not result:
                self._mismatches += 1
                if self._first_mismatch is None:
                    self._first_mismatch = relative
        return self._finish(write)

    def _finish(self, publish: _Publish) -> bool:
        if self._journal_open:
            # A detected mismatch makes the old durable cache unusable on restart.
            marker = _SCRUB_DISCARDED if self._mismatches else _SCRUB_CHECKED
            if not _TRUST_JOURNAL.mark_scrub(self.workspace, marker, publish):
                return False
            self._journal_open = False
        # The trust journal compacts only here, in the scheduled cycle, after its seal (an open
        # scan keeps its opening record) and before the receipt: a yield leaves the cycle due.
        if not _TRUST_JOURNAL.compact(self.workspace, publish):
            return False
        finished = self.clock()
        receipt = {
            "finished_at": finished.isoformat(),
            "checked": self._checked,
            "skipped": self._skipped,
            "mismatches": self._mismatches,
            "first_mismatch": self._first_mismatch,
        }
        target = resolve_confined(self.workspace, FILE_TRUST_SCRUB.as_posix())
        staged = resolve_confined(
            self.workspace, FILE_TRUST_SCRUB.with_suffix(".partial").as_posix()
        )
        payload = json.dumps(receipt, separators=(",", ":")) + "\n"

        def replace() -> None:
            target.parent.mkdir(parents=True, exist_ok=True)
            staged.write_text(payload, encoding="utf-8")
            replace_with_retry(staged, target)

        if not publish(replace):
            return False
        self._remaining = None
        self.next_due = finished + self.period
        return True


def file_fact(path: Path, kind: str, *, _content: str | None = None) -> str | None:
    """The value proved for this exact file content, or None when absent or unreadable; for
    ``digest``, the trusted digest of the file's raw bytes."""
    try:
        digest = (
            _content
            if _content is not None
            else (
                _DIGEST_TRUST.held(path, whole_file=True) if kind == "digest" else _verified(path)
            )
        )
    except OSError:
        return None
    if digest is None or kind == "digest":
        return digest
    entries, key = _place(path, _content_kind(kind, digest), shared=_content_shared(kind))
    with _LOCK:
        held = entries.get(key)
    return held[1] if held is not None else None


def record_file_fact(
    path: Path,
    kind: str,
    value: str,
    *,
    written: bool = False,
    stat: os.stat_result | None = None,
    _content: str | None = None,
) -> None:
    """Remember a value derived from `path`'s bytes: verified by a reader, or `written` by its
    writer. `stat` is the file's stat before the value was derived; a changed file keeps none."""
    stat = stat if stat is not None else os.stat(path)
    if not written and wall_time() - stat.st_mtime <= RACY_SECONDS:
        return
    digest = _content if _content is not None else _verified(path)
    entry = ((stat.st_size, stat.st_mtime_ns, stat.st_ino), value)
    try:
        now = os.stat(path)
    except OSError:
        return
    if (now.st_size, now.st_mtime_ns, now.st_ino) != entry[0]:
        return
    entries, key = _place(path, _content_kind(kind, digest), shared=_content_shared(kind))
    with _LOCK:
        if entries.get(key) == entry:
            return
        entries[key] = entry
        root = next((root for root, held in _KEPT.items() if held is entries), None)
        if root is not None:
            _append(root / FILE_FACTS, _line((key, entry)))


def files_fact(files: Sequence[tuple[Path, Stamp]], kind: str) -> str | None:
    """The value proved for these files' exact bytes together, as `file_fact` keeps one file's,
    keyed by each file's trusted digest at the version given. None under full proof, or when a
    file is unreadable or another version now."""
    held = _version_digests(files)
    if held is None:
        return None
    digests, _ = held
    return file_fact(files[0][0], _files_kind(kind, digests), _content=digests[0])


def record_files_fact(files: Sequence[tuple[Path, Stamp]], kind: str, value: str) -> None:
    """Remember a value a reader proved from these files' bytes together, at the versions it
    proved: kept across processes beside their digests, and never when any file moved since."""
    held = _version_digests(files)
    if held is not None and all(file_proof_observation(path)[1] == stamp for path, stamp in files):
        digests, first = held
        record_file_fact(
            files[0][0], _files_kind(kind, digests), value, stat=first, _content=digests[0]
        )


def _version_digests(
    files: Sequence[tuple[Path, Stamp]],
) -> tuple[tuple[str, ...], os.stat_result] | None:
    """Each file's trusted digest, read off one open of it and bound to the version given: the
    trust record answers it for the stamp it observed, and that open's stamp is the version both
    before and after the read. With the first file's stat off that open; None under full proof
    or on any other version."""
    if not files or full_proof():
        return None
    digests, first = [], None
    try:
        for path, stamp in files:
            with storage.outside(path), path.open("rb") as handle:
                if file_proof_observation(path, handle=handle)[1] != stamp:
                    return None
                digest, bound = _DIGEST_TRUST.verified(path, handle)
                if not bound or file_proof_observation(path, handle=handle)[1] != stamp:
                    return None  # a write moves the change time: the bytes read were another's
                digests.append(digest)
                first = first or os.fstat(handle.fileno())
    except OSError:
        return None
    return tuple(digests), cast(os.stat_result, first)


def _files_kind(kind: str, digests: tuple[str, ...]) -> str:
    """`kind` bound to every file's digest after the first, which keys the fact itself."""
    return json.dumps([kind, *digests[1:]], ensure_ascii=False, separators=(",", ":"))


def _model_seal_kind(model: type, field: str) -> str:
    return f"model-seal-v1:{model.__module__}:{model.__qualname__}:{field}"


@contextmanager
def verified_model_file_seal(
    path: Path, model: type, field: str, identity: str, content: str
) -> Iterator[bool]:
    """Give a validator the recorded seal for these exact file bytes."""
    if full_proof() or _DIGEST_TRUST.model_seal(path, content) != (
        _model_seal_kind(model, field),
        identity,
    ):
        yield False
        return
    with proved_file_model_seal(model, field, identity):
        yield True


def record_model_file_seal(
    path: Path, model: type, field: str, identity: str, content: str
) -> None:
    """Record the model seal its caller validated against these exact bytes."""
    if not full_proof():
        _DIGEST_TRUST.record_model_seal(path, content, (_model_seal_kind(model, field), identity))


def verified_file_digest(
    path: Path,
    *,
    handle: BinaryIO | None = None,
    kept: list[bytes] | None = None,
    mapped: Buffer | None = None,
) -> str:
    """The file's BLAKE3 through the trust record, read off `handle` when the caller holds the
    file open; a hash taken of it reads its content into `kept` when given, or hashes `mapped`,
    the caller's read-only mapping of `handle`'s file, which it then decodes with no copy. A
    writer records its own digest as it writes (``write_sealed_file``). Inside
    ``full_content_proof()`` a read hashes the bytes, answering nothing kept before."""
    if full_proof():
        with span("hash", "full_proof"):
            if handle is None:
                with storage.outside(path):
                    return integrity_blake3_path(path)
            return whole_digest(handle, kept, mapped=mapped)
    if handle is None:
        return _verified(path)
    return _DIGEST_TRUST.verified(path, handle, kept=kept, mapped=mapped)[0]


@contextmanager
def _body_proof_span() -> Iterator[None]:
    """Keep counting failures on either side of the proof out of the read."""
    measurement = None
    with suppress(Exception):
        candidate = span("verify", "body_digest")
        candidate.__enter__()
        measurement = candidate
    try:
        yield
    finally:
        if measurement is not None:
            with suppress(Exception):
                measurement.__exit__(None, None, None)


def world_body_key(locator: bytes) -> str | None:
    """Resolve a well-formed locator to its body key."""
    if not locator.startswith(WORLD_OBJECT):
        return None
    match = _WORLD_DIGEST.fullmatch(locator, len(WORLD_OBJECT))
    return None if match is None else match[0].decode("ascii")


def verified_body(
    stored: bytes,
    digest: str | None,
    *,
    form: Literal["raw", "world", "zlib"],
    size: int | None = None,
    read_world: Callable[[str], bytes] | None = None,
    tagged: bool = True,
) -> bytes | None:
    """Prove the caller's stored bytes once and return the verified body, or None on mismatch.

    A World locator supplies its own hex digest and resolves through the caller's reader. A
    zlib source expands within its recorded size. Other digests are tagged unless the World
    catalog supplies bare hex. Within a read scope, proofs keep the exact immutable object
    so an address reused by a different byte object cannot inherit its proof.
    """
    if form == "world":
        key = world_body_key(stored)
        if read_world is None or key is None:
            return None
        stored = read_world(key)
        if digest is not None and (not is_blake3(digest) or blake3_hex(digest) != key):
            return None
        digest, tagged, form = key, False, "raw"

    if form != "raw" and form != "zlib":
        raise ValueError(f"verification.body_form_unknown: {form}")
    if digest is None:
        return None
    try:
        expected = digest if tagged else blake3_from_hex(digest)
    except ValueError:
        return None
    if form == "raw" and size is not None and len(stored) != size:
        return None

    proofs = None if full_proof() else _BODY_PROOFS.get()
    supplied = stored
    proof_key = ("bytes", id(supplied), expected, size if form == "zlib" else None, form)
    if proofs is not None and (held := _kept_body(proofs, proof_key)) is not None:
        proof = held[1]
        pinned = proof.body if form == "raw" else proof.stored
        if pinned is supplied:
            return proof.body

    if form == "zlib":
        if size is None or size < 0 or not stored.startswith(SOURCE_OBJECT_ZLIB):
            return None
        expander = zlib.decompressobj()
        try:
            stored = expander.decompress(memoryview(stored)[len(SOURCE_OBJECT_ZLIB) :], size + 1)
        except zlib.error:
            return None
        if not expander.eof or expander.unused_data or len(stored) != size:
            return None

    with _body_proof_span():
        hashed = integrity_blake3(stored)
    if tagged_blake3(hashed) != expected:
        return None
    if proofs is not None:
        proofs[proof_key] = _BodyProof(supplied, stored)
        proofs[("body", id(stored))] = proof_key
        if form == "zlib":
            proofs[("bytes", id(stored), expected, None, "raw")] = proof_key
    return stored


def raw_body_matches(stored: Buffer, digest: str) -> bool:
    """Verify the bytes a writer holds, including an encoder's buffer view."""
    if isinstance(stored, bytes):
        return verified_body(stored, digest, form="raw") is not None
    with _body_proof_span():
        return tagged_blake3(integrity_blake3(stored)) == digest


def verified_body_file[T: bytes | None](
    path: Path,
    identity: tuple[object, ...],
    decode: Callable[[bytes], T],
) -> T:
    """Open a sealed body through this scope, using the current native file stamp.

    The caller binds the expected digest and decoder form in identity. Open the caller's
    path before looking up its native identity and stamp. A new file or write changes the
    stamp, so another read proves the new bytes before it can be kept.
    """
    proofs = None if full_proof() else _BODY_PROOFS.get()
    if proofs is None:
        return decode(path.read_bytes())
    with path.open("rb") as handle:
        stamp = _DIGEST_TRUST.reuse_stamp(handle)
        key = ("file", stamp, *identity)
        if stamp is not None and (held := _kept_body(proofs, key)) is not None:
            return cast(T, held[1].body)
        with span("verify", "native_body_file"):
            body = decode(handle.read())
        if body is not None and stamp is not None and stamp == _DIGEST_TRUST.reuse_stamp(handle):
            owner = _kept_body(proofs, ("body", id(body)))
            proofs[key] = (
                owner[0] if owner is not None and owner[1].body is body else _BodyProof(None, body)
            )
        return body


_RENDERINGS: BoundedMemo[tuple[str, ...], bool] = BoundedMemo(capacity=4096, owner_lifetime=True)
"""Renderings this process proved from a verified body, each keyed by its kind, the body's
digest, every other input and the rendered text itself; nothing outlives the process."""


def rendering_proved(kind: str, digest: str, inputs: tuple[str, ...], rendering: str) -> bool:
    """Whether this process proved `rendering` from the body `digest` names under exactly
    `inputs`; never inside ``full_content_proof()``."""
    return not full_proof() and (kind, digest, *inputs, rendering) in _RENDERINGS


def record_rendering(kind: str, digest: str, inputs: tuple[str, ...], rendering: str) -> None:
    """Seal, for this process, a rendering its caller proved from the verified body `digest`
    names; nothing is sealed inside ``full_content_proof()``."""
    if not full_proof():
        _RENDERINGS[(kind, digest, *inputs, rendering)] = True


def file_read_stamp(handle: BinaryIO) -> Stamp:
    """Observe an open file around a read, including a file whose stamp has not settled."""
    return handle_stamp(handle)


def file_value_reuse_stamp(handle: BinaryIO) -> Stamp | None:
    """The held file version for a value proof, available only outside full proof."""
    return None if full_proof() else _DIGEST_TRUST.reuse_stamp(handle)


def file_proof_version(path: Path) -> tuple[bool, Stamp | None]:
    """Distinguish an absent source from a present source that cannot support a proof key.

    Full proof still reads the bytes. Its caller may keep the completed check at a version
    eligible on both sides of the read.
    """
    return _DIGEST_TRUST.reuse_version(path)


def file_proof_observation(
    path: Path, *, handle: BinaryIO | None = None, named: tuple[bool, Stamp | None] | None = None
) -> tuple[bool, Stamp | None, bool]:
    """Read the proof owner's stamp and settlement decision without reading bytes."""
    return _DIGEST_TRUST.proof_observation(path, handle=handle, named=named)


def verified_bytes(path: Path) -> tuple[bytes, str]:
    """A file's bytes and its BLAKE3 through the trust record, both off one open, so the digest
    answered is that of the bytes returned while the file's stamp holds. A miss, and full proof,
    hash the very bytes returned: the file is read once."""
    proofs = None if full_proof() else _BODY_PROOFS.get()
    kept: list[bytes] = []
    with storage.outside(path), path.open("rb") as handle:
        stamp = _DIGEST_TRUST.reuse_stamp(handle) if proofs is not None else None
        key = ("verified-file-bytes", stamp)
        if proofs is not None and stamp is not None and (held := _kept_body(proofs, key)):
            digest = held[1].physical_digest
            if digest is not None:
                return held[1].body, digest
        with span("verify", "native_body_file"):
            digest = verified_file_digest(path, handle=handle, kept=kept)
        if not kept:
            handle.seek(0)
            kept.append(handle.read())
        body = kept[-1]
        if proofs is not None and stamp is not None and stamp == _DIGEST_TRUST.reuse_stamp(handle):
            proofs[key] = _BodyProof(None, body, digest)
        return body, digest


@dataclass(frozen=True, slots=True)
class VerifiedSourceManifest[T]:
    """A read's verified file identity and the precise value decoded from those bytes."""

    value: T
    stable_key: str
    identity: str
    version: str


class SourceManifestIdentityMismatch(ValueError):
    """A held source manifest's byte or contract identity disagreed with its binding."""

    def __init__(self, *, file_identity: bool) -> None:
        """Name whether the observed bytes or the decoded generation mismatched."""
        self.file_identity = file_identity
        key = "source_file_identity" if file_identity else "source_generation"
        super().__init__(f"verification.{key}_mismatch")


def verified_source_manifest[T](
    path: Path,
    *,
    stable_key: str,
    identity: str,
    version: str,
    decode: Callable[[bytes], T],
    version_of: Callable[[T], str],
) -> VerifiedSourceManifest[T]:
    """Read one bound source manifest, comparing its file and contract identities."""
    body, observed = verified_bytes(path)
    if observed != identity:
        raise SourceManifestIdentityMismatch(file_identity=True)
    value = decode(body)
    if version_of(value) != version:
        raise SourceManifestIdentityMismatch(file_identity=False)
    return VerifiedSourceManifest(value, stable_key, observed, version)


def _verified(path: Path) -> str:
    """The trust record's digest of `path`, its bytes read outside the engine
    (`storage.outside`): a workspace database instance that would refuse the read is let go."""
    with storage.outside(path):
        return _DIGEST_TRUST.verified(path)[0]


def _place(
    path: Path, kind: str, *, shared: bool = False
) -> tuple[BoundedMemo[_Key, _Entry], _Key]:
    absolute = Path(os.path.abspath(path))
    _keep_data_root(absolute)
    with _LOCK:
        for root, entries in _KEPT.items():
            if absolute.is_relative_to(root):
                return entries, ("" if shared else absolute.relative_to(root).as_posix(), kind)
    return _PROCESS, ("" if shared else str(absolute), kind)


def _line(item: tuple[_Key, _Entry]) -> str:
    (path, kind), (stamp, value) = item
    return json.dumps([path, kind, *stamp, value], separators=(",", ":")) + "\n"


def _trust_line(item: tuple[str, TrustEntry]) -> str:
    path, entry = item
    fields = [path, *entry.stamp, entry.digest, entry.whole_file]
    if entry.model_seal is not None:
        fields.append(entry.model_seal)
    return json.dumps(fields, separators=(",", ":")) + "\n"
