"""StorePort: the one door to the catalog and its files, the write order, and its one repair.

The data root's files, by who names them:
    staging/<admission_id>/  one admission's Parquet before its catalog commit
    staging/<admission_id>.lock  held by its producer from before the folder exists until its
                             commit returns; staging whose lock no one holds belongs to a write
                             that will never finish, and start collects it
    data/                    DuckLake's files, named by its catalog; any other file is collected
    blobs/<artifact_id>      an artifact's body, kept while a live_ref holds it
    blobs/.<artifact_id>.<pid>.staging  an array's body before its profile commits (`arrays`)

The write order (catalog.sql's header). `stage` mints the admission's id and writes its rows'
Parquet under staging. It needs no log, lock or catalog, so it runs beside the writer, in the
process that fetched the rows, and hands the writer only a commit request (`Staged`): in the
Host's process the rows' Python and Arrow work would hold the interpreter while an append waits.
`StorePort.commit` is the writer: one catalog snapshot conforms the rows to their table's types,
names each new version by an id the engine mints, inserts the rows, writes the supersession of
every world version they replace and carries in its commit info the whole envelope of the
`admission.committed` it owes, in a versioned list (`owed_events`): one envelope for a lone commit,
each admission's for a block of them (`StorePort.admitting`), which share one snapshot while each
keeps its own id, provider and lag rule, and after them the events its producer hands over
(`StorePort.owe`). Then `repair` appends each event, durably, and the staging
folders are deleted. `start` runs the same `repair`
when the Host opens, so the normal path and crash recovery are one path, and collects what no
snapshot or write owns. Every file leaves through `delete`: one another process holds open waits
in deletion_queue and is retried at each start, and nothing a live_ref holds is ever deleted.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import sqlite3
import threading
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from contextlib import AbstractContextManager, ExitStack, closing, contextmanager, nullcontext
from datetime import date, datetime, timedelta
from itertools import chain
from pathlib import Path
from typing import Any, Final, NamedTuple

import alphalattice.foundation.data_layer.governance as governance
from alphalattice.capabilities.data.errors import DataError
from alphalattice.control.workspace_runtime.storage.capacity import (
    FREE_FLOOR_BYTES,
    free_floor_shortfall,
)
from alphalattice.foundation.data_layer.chain import ENVELOPE, canonical
from alphalattice.foundation.data_layer.log import HostLog, define_in, envelope, uuid7
from alphalattice.foundation.data_layer.panel_catalog import (
    PanelAdmission,
    publish_panel_part,
    read_panel_part,
)
from alphalattice.foundation.data_layer.register_asked import quoted
from alphalattice.foundation.data_layer.result_receipts import (
    RESULT_RECEIPT_TABLES,
    RESULT_RECEIPT_VERSION,
    RESULT_RECEIPTS,
    RESULT_VALUE_ORDER,
    ResultExtent,
    ResultReceiptFrontier,
    read_result_receipts,
    write_result_receipts,
)
from alphalattice.foundation.data_layer.root import (
    OWED_EVENTS_VERSION,
    catalog_matches,
    configure_read_cache,
    open_writer_catalog,
    owed_events,
    schema_text,
    sql_path,
    statements,
    view_statements,
)
from alphalattice.foundation.data_layer.telemetry import usage
from alphalattice.foundation.data_layer.world_tables import (
    ADMISSION_RULES,
    MARKETS,
    WORLD,
    Declared,
    WorldTable,
    added,
    creation,
    current_rows,
    first_close,
    raised,
    registered,
    views,
)
from alphalattice.kernel import storage
from alphalattice.kernel.clock import utc_now
from alphalattice.kernel.config import AGENT_HOSTS
from alphalattice.kernel.config import current as process_config
from alphalattice.kernel.execution import interruptible
from alphalattice.kernel.identity import BLAKE3_TAG, FileDigestTrust
from alphalattice.protocols.plugin_contract import CatalogRead

KINDS: Final = {"staging": "staging", "blobs": "blob", "data": "file"}
"""The deletion queue's kind for each top folder a deleted file may live in."""


ADMITTED: Final = (
    "version_id",
    "known_at",
    "known_asof",
    "lag_rule",
    "lag_rule_version",
    "admission_id",
)
"""The columns StorePort writes on each world row at its admission; no writer sends them. A
legacy row names the lag rule and version its known_asof was derived by."""
SOURCE: Final = ("source_observed_at", "source_payload_digest")
"""The world columns that record how a source wrote a value, never the fact. A world table's
content is its every other catalog column (its key, its values and `retracted`): a staged row is
a new version only when its content differs from its key's newest version's."""
LINEAGES: Final = {
    "provider_id": "provider",
    "scheme_id": "sector_scheme",
    "universe_id": "universe",
}
"""The world columns that name a lineage, with its family: a row names a registered one."""
RESULTS_KEYS: Final = {rule["table"]: tuple(rule["key"]) for rule in ADMISSION_RULES["results"]}
"""The results tables StorePort admits, with their keys. A results row is an artifact's body,
written once: a key already in the catalog is refused. Its lineage is its artifact_id, not an
outside provider: its admission names no provider and lists the artifacts it holds."""
DERIVED_KEYS: Final = {rule["table"]: tuple(rule["key"]) for rule in ADMISSION_RULES["derived"]}
"""The derived caches StorePort admits, with their keys: a feature set's table by its prefix
(feature_table). A cache is rebuildable and no row references it, so its key may hold a digest;
its rows are written only by `StorePort.derive`, and the log's cache_entry says which are valid."""
DERIVED_ROW_GROUP: Final = 8192
"""The rows of one block of a derived table of listings by session: some sixteen days of 500 names,
so a day's read decodes one block; blocks a quarter as large read a whole history half as fast."""
DERIVED_PARTS: Final = {rule["table"]: rule["part"] for rule in ADMISSION_RULES["derived"]}
"""Each derived table's partition of a row, as cache_entry's `part` names it: a year, a month and
listing (a feature set's: a build's batch writes whole listings, and a day's append moves one
month of each), or an as-of date."""
SMALL_FILE: Final = 16_000_000
"""The bytes below which a file is one commit's, as `merge_derived` tells them."""
CHOICES: Final = "feature_choice"
"""The derived table of what each workspace reads of the tables of listings by session: for a
recipe, a listing and a session, the digest its newest build chose (`StorePort.choose`)."""
OWN_BITS: Final = "#"
"""Between a digest and a row's hash in the name of a restored row whose bits its new machine
lacks: another row stands there under the digest."""
CHANGES: Final = "__ducklake_metadata_lake.main.ducklake_snapshot_changes"
LAYOUT_CHANGES: Final = (
    "inline_flush",
    "flushed_inlined",
    "rewrite_delete",
    "merge_adjacent",
    "compacted_table",
)
"""The catalog's change kinds for maintenance that only moves a table's bytes (flushing inlined
rows, rewriting files past their delete threshold, merging and compacting files); they change no
data, so no version reads them. The deletes a rewrite applies were already changes when made."""
_CATALOG_METADATA: Final = "__ducklake_metadata_lake.main"
"""Each snapshot's commit message and info, read in the catalog database DuckLake attaches for
`lake` under its documented name (METADATA_CATALOG's default, `__ducklake_metadata_<name>`)."""
KEEP_SNAPSHOTS: Final = timedelta(days=7)
"""How long the catalog keeps a snapshot: the plan's snapshot rule (0.2.md, 0.2.8 decision 2)."""
SETTLE_FILES: Final = timedelta(days=3)
"""How long a file no kept snapshot names waits before it is deleted, so a read that listed it
before its snapshot expired still finds it: DuckLake's own guidance, a few days."""
IDLE_MAINTENANCE_AGE: Final = timedelta(days=1)
IDLE_MAINTENANCE_WRITES: Final = 16
"""Earlier of one wall day or sixteen catalog snapshots, checked at the Host's next idle turn."""
DERIVED_REWRITE: Final = 0.5
"""The share of a derived file's rows that must be dead before maintenance rewrites it: a
collected partition is the derived schema's normal churn, so its dead bytes never outgrow the live
ones. World and results keep DuckLake's own 0.95, since their rows are rarely deleted."""
FREQUENT_MERGE_BELOW: Final = 131_072  # 128 KiB, room for a Daily's small Parquet append
MERGE_BELOW: Final = 4_194_304  # 4 MiB, below the retained large world files
LARGE_MERGE_MIN_FILES: Final = 8  # promote the larger tier once a batch of eight has accrued
UNMERGED: Final = frozenset({("results", "panel_part")})
"""Tables whose files stay as their admissions wrote them: a Panel body is bound to its own files
and proved by their trusted digests (panel_catalog), which a merged file would end."""
REWRITE_BYTES_PER_PASS: Final = 33_554_432  # 32 MiB
"""Compressed input and delete-file bytes one idle pass admits for delete-threshold rewrites."""
OBSERVED: Final = SOURCE[0]
PUBLISHED: Final = "published_batch"
"""The name a published batch is registered under on the catalog session while it is judged."""
KNOWN: Final = "_known_us"
"""The column of a published batch (`StorePort.publish`) carrying each row's observed time, in
integer microseconds: when its writer observed it, which dates the row in place of the commit's
clock. Never written to the catalog."""
REWRITTEN: Final = "rewritten"
"""A row of a timed table whose source wrote its key's newest value again, later: world.rewritten
records the write against that version, which adds no version and moves its ordering time."""
DROPPED: Final = ("older", "equal_time")
"""Why a changed row did not win: its source wrote it before the newest version or at
the same time with another value. Its distinct observation is still retained."""
NEVER_CURRENT: Final = "TIMESTAMPTZ '-infinity'"
"""An explicit version has no interval in the canonical World view."""
METADATA: Final = "__ducklake_metadata_lake"
"""The DuckLake catalog's own tables, as the Host's session names them."""


class Staged(NamedTuple):
    """One admission's rows, written under staging, waiting for its commit."""

    admission_id: str
    table: str
    provider_id: str | None
    """A world admission's provider lineage, as the log registers it; None for a results one."""
    row_count: int
    lag: tuple[str, int] | None
    """A legacy batch's lag rule, by name and version; None for an observed one."""
    artifacts: tuple[str, ...] = ()
    """A results admission's artifact ids, its rows' lineage; empty for a world one."""
    value_schema: Any = None
    """For a single comparable result, the type projection its publisher compares."""


class StagedSet(NamedTuple):
    """Several results tables staged under one admission and one producer lock."""

    admission_id: str
    tables: tuple[Staged, ...]


class Derivation(NamedTuple):
    """One derived table's rows for `StorePort.derive_set`, each field as `derive` means it."""

    table: str
    rows: Any
    recipe_key: str
    parts: Any
    compute_ms: int


class Committed(NamedTuple):
    """What one commit did: its snapshot, None when it wrote nothing or joined a block of
    admissions (`StorePort.admitting`), whose end commits it; the rows it admitted; the
    changed rows of held keys it dropped, by DROPPED's reasons; and the later writes of held values
    it recorded (REWRITTEN)."""

    snapshot: int | None
    rows: int
    dropped: dict[str, int]
    rewritten: int


def expirable(
    snapshots: list[tuple[int, datetime, str | None]], held: set[str], now: datetime
) -> list[int]:
    """The snapshots maintenance may expire, of (id, time, an event its admissions owe or None),
    a snapshot listed once per event: those older than KEEP_SNAPSHOTS, never the newest, and none
    from the oldest snapshot owing an event the log does not hold (`held`) on, since the next
    start's repair reads its commit."""
    owed = min((s for s, _, event in snapshots if event and event not in held), default=None)
    newest = max((s for s, _, _ in snapshots), default=None)
    return sorted(
        {
            s
            for s, at, _ in snapshots
            if at < now - KEEP_SNAPSHOTS and s != newest and (owed is None or s < owed)
        }
    )


class Published(NamedTuple):
    """What a build's rows came to (`StorePort.choose`)."""

    written: int
    """Value rows no build of any workspace had written."""
    taken: int
    """Value rows that stood already; what stands is what is read, not what was worked out."""
    chosen: int
    """Choices that are new, or name another digest than before."""


class _TakenBack(Exception):
    """A block without `keep` ended well, and its unit of the log is rolled back all the same."""


class _Block:
    """The admissions one `StorePort.admitting` block has made: the events its snapshot owes, those
    its producer hands over after them (`StorePort.owe`), the staging folders its commit settles,
    the records naming its rows that its commit publishes (`StorePort.after_commit`), whether an
    admission's writes are under way, which a failure then rolls back with the whole block, the
    world lookups it holds read (`LOOKUPS`), and the temp tables it made for them, read again or
    not, which its commit drops. `keep` says whether it has a commit at all."""

    def __init__(self, *, keep: bool) -> None:
        self.keep = keep
        self.owed: list[dict[str, Any]] = []
        self.told: list[dict[str, Any]] = []
        self.result_tables: dict[str, Any] = {}
        self.result_files: dict[str, Any] = {}
        self.staging: list[str] = []
        self.published: list[Callable[[], None]] = []
        self.writing = False
        self.lookups: set[str] = set()
        self.made: set[str] = set()
        self.standing: set[str] = set()  # the declared tables made in its transaction


def fresh_rows(target: str, part: str, rows: str, digests: int) -> str:
    """The query of the rows in `rows` whose partition `target` does not hold under its digest
    yet, given the count of the parts' distinct digests. The digests are bound values, one `?`
    each: DuckLake prunes the table's files by their input_digest statistics for a list of values,
    and a join on the parts would read every file. No digest names nothing held."""
    named = ", ".join("?" * digests) or "NULL"
    held = f"SELECT DISTINCT recipe_key, {part} AS part, input_digest FROM {target}"
    held += f" WHERE input_digest IN ({named})"
    fresh = f"SELECT n.* FROM {rows} n WHERE NOT EXISTS (SELECT 1 FROM ({held})"
    fresh += " h WHERE h.recipe_key = n.recipe_key AND h.input_digest = n.input_digest"
    return fresh + f" AND h.part = {part})"


def _agent_telemetry_view() -> str:
    """The kept vendor and event names, projected through the declared counting conventions."""
    apps = tuple(AGENT_HOSTS.values())
    cached = _sql_names(app.host_id for app in apps if app.behavior.cached_input_in_total)
    inference = _sql_names(event for app in apps for event in app.behavior.usage_request_events)
    completed = _sql_names(event for app in apps for event in app.behavior.usage_completion_events)
    return (
        "CREATE VIEW agent_telemetry AS SELECT *,"
        f" CASE WHEN vendor IN ({cached}) THEN CASE WHEN input_tokens >="
        " coalesce(cache_read_tokens, 0) + coalesce(cache_write_tokens, 0)"
        " THEN input_tokens"
        " - coalesce(cache_read_tokens, 0) - coalesce(cache_write_tokens, 0) END"
        " ELSE input_tokens END AS uncached_input_tokens,"
        " conversation_id IS NULL AND session_id IS NULL AS unplaced"
        f", CASE WHEN name IN ({inference}) THEN 'gen_ai.client.inference'"
        f" WHEN name IN ({completed}) THEN 'gen_ai.agent.completed'"
        " ELSE name END AS event_name"
        " FROM lake.telemetry.event"
    )


def _sql_names(values: Iterable[str]) -> str:
    """A list of quoted declaration values; the empty set matches no stored name."""
    return ", ".join(f"'{quoted(value)}'" for value in sorted(set(values))) or "NULL"


class StorePort:
    """The Host's one writer of the catalog; open it with `StorePort.open`."""

    def __init__(self, root: Path, log: HostLog, lake: Any):
        """Hold the data root, its log and the Host's DuckDB session; `open` makes one."""
        self.root, self.log, self.lake = root, log, lake
        self.catalog_identity = FileDigestTrust.identity(root / "machine" / "catalog.sqlite")
        self.receipt_frontier = ResultReceiptFrontier()
        with log.reading() as con:
            self.known = registered(con)
        self._standing: set[str] = set()  # the declared tables this session made or found whole
        self.bound: Callable[[], None] = lambda: None
        """Told when a declared table was made or widened, after this process's sessions are bound
        to it; the Host has its reading processes open theirs again."""
        self._writer = threading.RLock()
        self.started: dict[str, list[str]] = {}
        self._repaired = 0  # every admission snapshot up to this one has its event in the log
        # What this session read of the catalog's world tables, read once: a table's columns
        # (`_declared`). This session is the catalog's one writer (a second Host is refused), so
        # they change only by its own work: its DDL clears the columns (`_feature_set`).
        self._columns: dict[tuple[str, tuple[str, ...]], dict[str, str]] = {}
        self._block: _Block | None = None  # the open `admitting` block, on the writer's thread
        self._run: str | None = None  # whose commits these are, while `committing_for` is open
        self._maintained: tuple[int, datetime] | None = None
        self._held_catalog: sqlite3.Connection | None = None  # kept open (`hold_catalog`)

    @classmethod
    def open(
        cls,
        root: Path,
        log: HostLog,
        *,
        owner: Any,
        owner_lifetime: bool = False,
        wal_held: bool = False,
        bound: Callable[[], None] = lambda: None,
    ) -> StorePort:
        """Attach the catalog and the reading surface's world macros, then run `start`, and make
        or widen what a stop or a newer file left to do, of which `bound` is told. The log
        is never attached: this process writes it through Python's sqlite3, and a second SQLite
        library closing its descriptor would release the writer's locks on the file."""
        lake = storage.cursor(owner, owner_lifetime=owner_lifetime)
        wal = None
        try:
            configure_read_cache(lake)
            wal = open_writer_catalog(root, lake, wal_held=wal_held)
            lake.execute("SET TimeZone = 'UTC'").complete()
            held = catalog_matches(lake)  # the writer's attachment, before using its views
            port = cls(root, log, lake)
            port.bound = bound
            ids = {name: at.identity for name, at in port.known.items()}
            with storage.transaction(lake):  # one snapshot, as in `reading`
                for sql in chain(view_statements(ids), views(port.known, held)):
                    if "log." not in sql:
                        lake.execute(sql).complete()
            port.started = start(root, log, lake)
            for table in WORLD.values():
                if table.declared is not None and table.name in port.known:
                    port._stand(table)()  # no other thread holds this port yet
            for sql in statements(schema_text("telemetry.sql")):
                lake.execute(sql).complete()
            lake.execute(_agent_telemetry_view()).complete()
            port._held_catalog = wal
        except BaseException as error:
            try:
                lake.close()
            except Exception as cleanup:
                error.add_note(f"Closing the failed lake session: {cleanup}")
            if wal is not None:
                try:
                    wal.close()
                except Exception as cleanup:
                    error.add_note(f"Closing the failed catalog connection: {cleanup}")
            raise
        return port

    def telemetry_batch(self, rows: list[dict[str, Any]]) -> int:
        """Commit one already sanitized native export under the catalog's existing writer.

        The whole HTTP batch is one snapshot. Only the decoder's fixed columns may enter;
        repeated delivery keeps the original rows. No raw payload is staged on disk.
        """
        if not rows:
            return 0
        import pyarrow as pa  # lazy: the Host's existing data extra

        with self._writer, storage.cursor(self.lake) as lake:
            received_us = self.log.clock()
            batch = pa.Table.from_pylist(
                [
                    row | {"received_us": received_us, "record_index": i}
                    for i, row in enumerate(rows)
                ]
            )
            lake.register("agent_batch", batch)
            try:
                with storage.transaction(lake):
                    (added,) = storage.first(
                        lake.execute(  # the insert's own count: the table is never counted
                            "INSERT INTO lake.telemetry.event BY NAME"
                            " SELECT DISTINCT b.* FROM agent_batch b WHERE NOT EXISTS"
                            " (SELECT 1 FROM lake.telemetry.event e WHERE e.event_id = b.event_id)"
                        )
                    )
                return int(added)
            finally:
                # The private cursor closes and rolls back any transaction left open.
                lake.unregister("agent_batch")

    def agent_telemetry(
        self, host: str, session: str, *, workspace_id: str
    ) -> list[dict[str, Any]]:
        """Read this workspace's exact vendor and conversation/session, in event order."""
        with self._writer, storage.cursor(self.lake) as lake:
            result = lake.execute(
                "SELECT * FROM agent_telemetry WHERE workspace_id = ? AND vendor = ?"
                " AND (conversation_id = ? OR session_id = ? OR parent_agent_id = ?)"
                " ORDER BY received_us, record_index",
                [workspace_id, host, session, session, session],
            )
            columns = [column[0] for column in result.description]
            return [dict(zip(columns, row, strict=True)) for row in result.fetchall()]

    def unplaced_telemetry(self, *, workspace_id: str) -> int:
        """Count only this workspace's observations without a conversation or session."""
        with self._writer, storage.cursor(self.lake) as lake:
            ((count,),) = lake.execute(
                "SELECT count(*) FROM agent_telemetry WHERE workspace_id = ? AND unplaced",
                [workspace_id],
            ).fetchall()
            return int(count)

    def trial_agent_usage(self, trial: str, *, workspace_id: str) -> dict[str, Any]:
        """The observed native sums a trial closes with, with no invented zero on absence."""
        with self._writer, storage.cursor(self.lake) as lake:
            result = lake.execute(
                "SELECT * FROM agent_telemetry WHERE workspace_id = ? AND trial_id = ?"
                " ORDER BY received_us, record_index",
                [workspace_id, trial],
            )
            columns = [column[0] for column in result.description]
            rows = [dict(zip(columns, row, strict=True)) for row in result.fetchall()]
        observed = usage(rows)
        if not observed["models"] or observed["incomplete"]:
            return {"status": "UNMEASURED", "incomplete": observed["incomplete"]}
        return {
            "status": "MEASURED",
            "model_seconds": observed["model_seconds"],
            **{
                field: sum(row[field] for row in observed["models"])
                for field in (
                    "responses",
                    "input_tokens",
                    "output_tokens",
                    "cache_read_tokens",
                    "cache_write_tokens",
                )
            },
        }

    @contextmanager
    def admitting(self, *, keep: bool = True, whole: bool = False) -> Iterator[None]:
        """Commit every admission the block makes in one catalog snapshot. Each keeps its own
        admission id, provider and lag rule, and is judged against the world the block's earlier
        admissions wrote; the snapshot's commit info carries their events in order, which
        `repair` appends. A commit inside the block returns no snapshot. The writer is held for
        the whole block, which a block inside it joins.

        An exception outside an admission's writes, a refusal by name included, commits the
        admissions made before it, as committing each alone would have, then is raised. One
        inside an admission's writes, which only the engine raises, or an interruption rolls the
        block back whole: none of its admissions is recorded, and its producer makes them again.

        With `whole` any exception rolls the block back: its admissions are all committed or none.

        Without `keep` nothing is committed however the block ends: it says whether these rows
        would be taken, and leaves the lake and the log as they were. What the block writes to the
        log is then one unit of it inside the lake's transaction, taken back first; the log's
        writer is held for the whole block.
        """
        with self._writer:
            if self._block is not None:
                assert keep, "a block inside another cannot take back what that one keeps"
                yield
                return
            block = _Block(keep=keep)
            self.lake.execute("BEGIN").complete()
            self._block = block  # published once its transaction is open
            try:
                with interruptible(self.lake.interrupt), nullcontext() if keep else self._tried():
                    yield
            except Exception as error:
                self._block = None
                if whole or not keep:
                    self._taken_back(block, error)
                elif block.writing:
                    self._rolled_back(error)
                else:
                    self._close_block(block)
                raise
            except BaseException as error:
                self._block = None
                self._rolled_back(error)
                raise
            self._block = None
            if keep:
                self._close_block(block)
            else:
                self._taken_back(block)

    @contextmanager
    def _tried(self) -> Iterator[None]:
        """Take back what is written to the log inside, and the ids of the tables it registered."""
        known = self.known
        try:
            with self.log.unit():
                yield
                raise _TakenBack
        except _TakenBack:
            pass
        finally:
            self.known = known

    def _taken_back(self, block: _Block, error: BaseException | None = None) -> None:
        """Roll a block back whole and delete what it staged."""
        self._rolled_back(error)
        for admission in block.staging:
            delete(self.root, self.log, f"staging/{admission}")

    def _close_block(self, block: _Block) -> None:
        """Commit a block's admissions as one snapshot carrying their events, its all-dropped
        judgments made after its first write among them; then append them, delete its staging
        and publish, in order, the records naming its rows."""
        run = self.lake.execute
        try:
            for name in sorted(block.made):
                run(LOOKUPS[name][3]).complete()
            if block.owed or block.told:
                info = _commit_info(
                    [*block.owed, *block.told], block.result_tables, block.result_files
                )
                if self._run is not None:
                    info["run"] = self._run
                run(
                    "CALL lake.set_commit_message('host', 'admission', extra_info => ?)",
                    (canonical(info).decode(),),
                ).complete()
        except BaseException as error:
            self._rolled_back(error)
            raise
        run("COMMIT").complete()  # outside the rollback: a failed COMMIT raises its own cause
        repair(self.log, self.lake, self._repaired, told=block.told)
        if block.told:  # with no row written no snapshot carries them, so the disk must
            self.log.flush()
        for admission in block.staging:
            delete(self.root, self.log, f"staging/{admission}")
        if block.owed:
            found = self.log.read(
                "SELECT catalog_snapshot FROM admission WHERE admission_id = ?",
                (block.owed[-1]["subject_id"],),
            )
            self._repaired = int(found[0][0])  # the repair closed every gap up to this commit
        for publish in block.published:
            publish()

    def newest_snapshot(self) -> int:
        """The catalog's newest snapshot, which holds every admission committed so far, by its own
        table: another number once a row is written."""
        with storage.cursor(self.lake) as lake:  # a caller's own: one connection serves one call
            found = lake.execute(
                f"SELECT max(snapshot_id) FROM {_CATALOG_METADATA}.ducklake_snapshot"
            )
            return int(storage.first(found)[0])

    @contextmanager
    def committing_for(self, run: str) -> Iterator[None]:
        """Name a run in every block's commit made inside, by which `committed_for` knows it."""
        with self._writer:
            self._run = run
            try:
                yield
            finally:
                self._run = None

    @property
    def in_block(self) -> bool:
        """Whether an `admitting` block is open."""
        return self._block is not None

    @property
    def rehearsing(self) -> bool:
        """Whether the current admissions and events will be rolled back."""
        return self._block is not None and not self._block.keep

    def committed_for(self, run: str) -> int | None:
        """The snapshot of the block's commit that a run's name stands in; None where the catalog
        holds none."""
        found = self.lake.execute(
            f"SELECT max(snapshot_id) FROM {CHANGES} WHERE commit_message = 'admission'"
            " AND contains(commit_extra_info, ?)"  # a commit without the name is not parsed
            " AND json_extract_string(commit_extra_info, '$.run') = ?",
            (run.rpartition("/")[2], run),
        )
        snapshot = storage.first(found)[0]
        return None if snapshot is None else int(snapshot)

    def after_commit(self, publish: Callable[[], None]) -> None:
        """Run `publish`, which records what names rows admitted so far, once they are committed:
        now, or when the block admitting them commits, in the order given. A block rolled back
        publishes none; its producer admits the rows again, and publishes then."""
        with self._writer:
            if self._block is None:
                publish()
            else:
                self._block.published.append(publish)

    def owe(self, event: dict[str, Any]) -> None:
        """Hand the open block an event of its producer's own (`envelope`, with no text): it is
        appended after the block's admissions, once, naming their snapshot, exactly when they
        commit, by the next start's repair where the process stops in between. One the log would
        refuse is refused here, since after the commit it could never be written."""
        with self._writer:
            assert self._block is not None, "an event is owed by the commit of an open block"
            with self._tried():
                self.log.append(_as_appended(event, 0))
            self._block.told.append(event)

    def result_receipts(
        self, requested: Mapping[str, Sequence[str]]
    ) -> dict[tuple[str, str], ResultExtent]:
        """Read committed extents while the writer's body state stays stable."""
        with self._writer:
            if self._block is not None:
                return {}
            return read_result_receipts(self.lake, self.root, requested, self.receipt_frontier)

    def catalog_read(
        self, tables: Collection[str], snapshot: int | str | None = None
    ) -> CatalogRead:
        """The catalog snapshot a run reads at, the latest when `snapshot` is None, with each of
        these tables' version at it, in one read of the catalog's own change record. `snapshot`
        is the snapshot's number or the id an earlier read named it by (`CatalogRead.snapshot_id`).

        A table's version is the last snapshot at or before the read one that changed its data
        or schema: its creation, an insert, a delete (a collection's too) or an alteration. A
        commit that writes nothing records no change, and maintenance that only moves bytes
        (LAYOUT_CHANGES) changes no data, so neither moves it; expiry keeps the change record,
        so it moves none either. When a change record between that snapshot and the read one is
        missing, so a later change cannot be ruled out, the version is the read snapshot itself:
        a lost reuse, never a wrong one. A table the catalog does not define at the snapshot, or
        a snapshot it does not keep, is refused by name.
        """
        schemas = {
            **dict.fromkeys(WORLD, "world"),
            **dict.fromkeys(RESULTS_KEYS, "results"),
            **{table: "derived" for table in tables if _family(table) in DERIVED_KEYS},
        }
        unknown = sorted(set(tables) - schemas.keys())
        if unknown:
            raise DataError(
                f"the catalog defines no table {', '.join(unknown)}; declare the tables read",
                code="data_layer.input_unversioned",
            )
        if isinstance(snapshot, str):
            number = snapshot.removeprefix("lake:")
            if number == snapshot or not number.isdigit():
                raise DataError(
                    f"the catalog names no snapshot {snapshot!r}; read at an id it returned",
                    code="data_layer.input_unversioned",
                )
            snapshot = int(number)
        wanted = json.dumps(sorted([schemas[table], table] for table in set(tables)))
        found = self.lake.execute(
            f"WITH bound AS (SELECT snapshot_id AS v FROM {_CATALOG_METADATA}.ducklake_snapshot"
            " WHERE snapshot_id = coalesce(CAST(? AS BIGINT),"
            f" (SELECT max(snapshot_id) FROM {_CATALOG_METADATA}.ducklake_snapshot))),"
            " wanted AS (SELECT w[1] AS schema_name, w[2] AS table_name"
            " FROM (SELECT unnest(CAST(? AS JSON)::VARCHAR[][]) AS w)),"
            " live AS (SELECT t.table_id, s.schema_name, t.table_name, t.begin_snapshot"
            f" FROM {_CATALOG_METADATA}.ducklake_table t"
            f" JOIN {_CATALOG_METADATA}.ducklake_schema s USING (schema_id) CROSS JOIN bound"
            " WHERE t.begin_snapshot <= v AND coalesce(t.end_snapshot > v, true)"
            " AND s.begin_snapshot <= v AND coalesce(s.end_snapshot > v, true)),"
            " recorded AS (SELECT c.snapshot_id, u.change"
            f" FROM {CHANGES} c CROSS JOIN bound,"
            " unnest(string_split(c.changes_made, ',')) AS u(change) WHERE c.snapshot_id <= v),"
            " touched AS (SELECT snapshot_id,"
            " TRY_CAST(split_part(change, ':', 2) AS BIGINT) AS table_id FROM recorded"
            " WHERE NOT list_contains(CAST(? AS VARCHAR[]), split_part(change, ':', 1))),"
            " last AS (SELECT b.v, coalesce(w.table_name, '') AS table_name,"
            " greatest(max(l.begin_snapshot), max(x.snapshot_id)) AS changed"
            " FROM bound b LEFT JOIN (wanted w JOIN live l"
            " ON l.schema_name = w.schema_name AND l.table_name = w.table_name) ON true"
            " LEFT JOIN touched x ON x.table_id = l.table_id GROUP BY b.v, w.table_name)"
            " SELECT v, table_name, CASE WHEN (SELECT count(DISTINCT r.snapshot_id)"
            " FROM recorded r WHERE r.snapshot_id > changed) = v - changed"
            " THEN changed ELSE v END AS version FROM last",
            [snapshot, wanted, list(LAYOUT_CHANGES)],
        ).fetchnumpy()
        at = int(found["v"][0]) if len(found["v"]) else snapshot
        versions = {
            str(table): int(version)
            for table, version in zip(found["table_name"], found["version"], strict=True)
            if table
        }
        if not len(found["v"]) or len(versions) != len(set(tables)):
            raise DataError(
                f"the catalog keeps no snapshot {at} holding {', '.join(sorted(tables))};"
                " read at a kept snapshot",
                code="data_layer.input_unversioned",
            )
        return CatalogRead(snapshot_id=f"lake:{at}", input_versions=versions)

    @contextmanager
    def writing(self) -> Iterator[Any]:
        """The store's own connection, this thread's alone until the block ends: for a writer's
        statements beside its admissions, which join the block. It serves one call at a time, so a
        read outside a writer takes a cursor of its own (`kernel.storage.cursor`)."""
        with self._writer:
            yield self.lake

    @contextmanager
    def writing_now(self) -> Iterator[Any]:
        """`writing` for one that does not wait: None in its place when another writer has it."""
        held = self._writer.acquire(blocking=False)
        try:
            yield self.lake if held else None
        finally:
            if held:
                self._writer.release()

    @contextmanager
    def hold_disjoint_catalog(self, since: int, input_schema: str) -> Iterator[int | None]:
        """Hold the writer through use of an unchanged schema's catalog inputs."""
        with self._writer:
            yield self._disjoint_catalog(since, input_schema)

    def _disjoint_catalog(self, since: int, input_schema: str) -> int | None:
        """Allow only known insertions outside the input schema as it stood at admission."""
        try:
            latest = storage.first(
                self.lake.execute(
                    f"SELECT max(snapshot_id) FROM {_CATALOG_METADATA}.ducklake_snapshot"
                )
            )[0]
            if not isinstance(latest, int) or latest < since:
                return None
            if latest == since:
                return latest
            changes = self.lake.execute(
                f"SELECT snapshot_id, changes_made FROM {CHANGES}"
                " WHERE snapshot_id > ? AND snapshot_id <= ? ORDER BY snapshot_id",
                [since, latest],
            ).fetchall()
            tables = self.lake.execute(
                "WITH boundary(snapshot) AS (VALUES (?))"
                f" SELECT t.table_id, s.schema_name FROM {_CATALOG_METADATA}.ducklake_table t"
                f" JOIN {_CATALOG_METADATA}.ducklake_schema s USING (schema_id)"
                " CROSS JOIN boundary"
                " WHERE t.begin_snapshot <= snapshot"
                " AND (t.end_snapshot IS NULL OR t.end_snapshot > snapshot)"
                " AND s.begin_snapshot <= snapshot"
                " AND (s.end_snapshot IS NULL OR s.end_snapshot > snapshot)",
                [since],
            ).fetchall()
        except Exception:  # unavailable catalog metadata leaves the ordinary publish due
            return None
        if len(changes) != latest - since or not any(
            schema == input_schema for _, schema in tables
        ):
            return None
        disjoint = {str(table) for table, schema in tables if schema != input_schema}
        for expected, (snapshot, description) in enumerate(changes, start=since + 1):
            if snapshot != expected or not isinstance(description, str):
                return None
            for change in description.split(","):
                kind, _, table = change.partition(":")
                if kind not in {"inserted_into_table", "inlined_insert"} or table not in disjoint:
                    return None
        return latest

    def _rolled_back(self, error: BaseException | None) -> None:
        """Roll back an open block; a ROLLBACK that fails is noted on the block's `error`, which
        stays the cause, and is raised where the block had none."""
        self._columns.clear()  # a derived table it widened is as it was
        try:
            self.lake.execute("ROLLBACK").complete()
        except Exception as failed:
            if error is None:
                raise
            error.add_note(f"its rollback also failed: {failed}")

    def market_id(self, mic: str, provider_id: str) -> str:
        """Resolve a recorded MIC binding, or register a new market under the Host's writer.

        Only a current version proves a binding. A historical name alone or several current
        bindings cannot identify a source's market; the source must supply a verified binding.
        No issue date is invented for an initial MIC whose start was not recorded.
        """
        import pyarrow as pa  # lazy: the optional data extra, only for market admission

        with self._writer:
            held = self.lake.execute(
                f"SELECT DISTINCT CAST(market_id AS VARCHAR) FROM {current_rows('market')}"
                " WHERE mic = ?",
                [mic],
            ).fetchall()
            if len(held) > 1:
                raise DataError(
                    f"MIC {mic} names several recorded markets; bind the source to its market id",
                    code="data_layer.market_mic_ambiguous",
                )
            if held:
                return str(held[0][0])
            if storage.first(
                self.lake.execute("SELECT 1 FROM lake.world.market WHERE mic = ? LIMIT 1", [mic])
            ):
                raise DataError(
                    f"MIC {mic} has no current binding; register its verified market binding",
                    code="data_layer.market_mic_ambiguous",
                )
            market_id = uuid7()
            with stage(
                self.root,
                "market",
                provider_id,
                pa.table({"market_id": [market_id], "mic": [mic]}),
            ) as staged:
                self.commit(staged)
            return market_id

    def commit(self, staged: Staged | StagedSet) -> Committed:
        """Commit one staged admission as one catalog snapshot, then its owed event. A world row
        already its key's newest version is not admitted again, so a repeated batch adds nothing
        and takes no snapshot. The event is durable, so it is on disk when this returns. Refused
        by name: a lag rule the log does not hold, legacy rows with no session to count from,
        results keys already admitted, and a provider, scheme or universe no lineage in the log
        registers."""
        with self._writer:
            tables = staged.tables if isinstance(staged, StagedSet) else (staged,)
            retained = False
            if isinstance(staged, StagedSet) or staged.table in RESULTS_KEYS:
                for table in tables:
                    self._registered(table, _staged_rows(self.root, table))
                count = self._catalog_results(staged, tables, self.log.clock())
                dropped, rewritten = {}, 0
            else:
                self.after_commit(self._stand(WORLD[staged.table]))
                source = _staged_rows(self.root, staged)
                columns = self._registered(staged, source)
                lag = None if staged.lag is None else self._lag(*staged.lag)
                count, dropped, rewritten, retained = self._catalog_commit(
                    staged, self.log.clock(), lag, source, columns
                )
            if self._block is not None:  # the block's one commit repairs and collects
                self._block.staging.append(staged.admission_id)
                return Committed(None, count, dropped, rewritten)
            return self._committed(
                staged, count, dropped, rewritten, staging=True, retained=retained
            )

    def publish_panel_part(
        self, rows: Any, *, content_hash: str, workspace: str | None
    ) -> PanelAdmission:
        """Admit one typed Panel part by its immutable semantic identity."""
        return publish_panel_part(self, rows, content_hash=content_hash, workspace=workspace)

    def read_panel_part(
        self,
        artifact_id: str,
        *,
        columns: Sequence[str] | None = None,
        start_session: date | None = None,
        end_session: date | None = None,
        sessions: Sequence[date] | None = None,
        listings: Sequence[str] | None = None,
    ) -> Any:
        """Open an ordered projection of the exact admitted Panel body."""
        return read_panel_part(
            self,
            artifact_id,
            columns=columns,
            start_session=start_session,
            end_session=end_session,
            sessions=sessions,
            listings=listings,
        )

    def publish_results(self, rows: Mapping[str, Any]) -> Committed:
        """Admit Arrow results together, with their rows already ordered at the SQL sink.

        Validate and order the Arrow tables before taking the writer. The result keys,
        owed event and recovery use the same transaction as a staged results set.
        """
        if not rows:
            raise TypeError("Publish a results set with a nonempty mapping of table names to rows.")
        admission = uuid7()
        tables = []
        prepared = {}
        for table, values in rows.items():
            data = _ordered_results(table, values)
            artifacts = _result_artifacts(data)
            tables.append(Staged(admission, table, None, data.num_rows, None, artifacts))
            prepared[table] = data
        batches = tuple(tables)
        staged = batches[0] if len(batches) == 1 else StagedSet(admission, batches)
        with self._writer, ExitStack() as registered:
            sources = {}
            for batch in batches:
                name = f"published_{batch.table}"
                self.lake.register(name, prepared[batch.table])
                registered.callback(self.lake.unregister, name)
                self._registered(batch, name)
                sources[batch.table] = name
            count = self._catalog_results(staged, batches, self.log.clock(), sources)
            if self._block is not None:
                return Committed(None, count, {}, 0)
            return self._committed(staged, count, {}, 0)

    def publish(
        self,
        table: str,
        provider_id: str,
        rows: Any,
        lag: tuple[str, int] | None = None,
        *,
        capture_versions: Callable[[Any], None] | None = None,
    ) -> Committed:
        """Commit a world batch held in memory, an Arrow table, as `commit` commits a staged one,
        with no staging file: its rows are judged once, against world as an open block
        (`admitting`) has written it, and written in that block's transaction, or in one snapshot
        of their own. A batch carrying KNOWN dates each row's change by its observed time, never by
        this commit's clock. A snapshot writer can receive the exact versions of the input rows
        after the catalog commits, including shared and nonwinning versions. Refused by name as
        `admissible` and `commit` refuse."""
        with self._writer, self._published_rows(table, provider_id, rows, lag is not None) as count:
            staged = Staged(uuid7(), table, provider_id, count, lag)
            self.after_commit(self._stand(WORLD[table]))
            columns = self._registered(staged, PUBLISHED)
            rule = None if lag is None else self._lag(*lag)
            count, dropped, rewritten, retained = self._catalog_commit(
                staged, self.log.clock(), rule, PUBLISHED, columns, capture_versions
            )
            if self._block is not None:  # the block's one commit repairs
                return Committed(None, count, dropped, rewritten)
            return self._committed(staged, count, dropped, rewritten, retained=retained)

    @contextmanager
    def _published_rows(
        self, table: str, provider_id: str, rows: Any, legacy: bool
    ) -> Iterator[int]:
        """Give the writer a relation it can scan repeatedly, taking a reader only once."""
        import pyarrow as pa  # lazy: optional data extra

        if isinstance(rows, pa.RecordBatchReader):
            key = _admission_key(table, provider_id, legacy)
            first = next(rows, None)
            second = next(rows, None)
            if second is not None:
                batches = _BatchAdmission(table, provider_id, rows, legacy, key=key)
                with self._published_batches(batches, batches.read((first, second))) as count:
                    yield count
                return
            rows = pa.Table.from_batches(() if first is None else (first,), schema=rows.schema)
        data = admissible(table, provider_id, rows, legacy=legacy)
        self.lake.register(PUBLISHED, data)
        try:
            yield data.num_rows
        finally:
            self.lake.unregister(PUBLISHED)

    @contextmanager
    def _published_batches(self, batches: _BatchAdmission, stream: Iterator[Any]) -> Iterator[int]:
        """Stage multiple batches in a private DuckDB table that can spill and be rescanned."""
        import pyarrow as pa  # lazy: optional data extra

        with pa.RecordBatchReader.from_batches(batches.schema, stream) as reader:
            source = "published_reader"
            self.lake.register(source, reader)
            try:
                self.lake.execute(
                    "CREATE TEMP TABLE published_batch AS SELECT * FROM published_reader"
                ).complete()
            except BaseException:
                if self._block is not None:
                    self._block.writing = True
                raise
            finally:
                self.lake.unregister(source)
        try:
            batches.checked_keys()
            yield batches.count
        except BaseException as error:
            try:
                self.lake.execute("DROP TABLE temp.published_batch").complete()
            except Exception as cleanup:
                error.add_note(f"Dropping the failed publication's rows: {cleanup}")
            raise
        else:
            self.lake.execute("DROP TABLE temp.published_batch").complete()

    def carry(self, source: Path, versions: Any) -> int:
        """Carry the world versions `versions` names, an Arrow table of world_table and
        version_id, from the catalog of the data root `source` into this one, each as it is, its
        version id and knowledge times included. A version this catalog lacks is retained as an
        observation that never wins, so this root's own current values stay as they are, and one
        it holds already is carried as nothing: a repeated carry adds no row. One snapshot per
        table, owing its admission event. Refused by name, with nothing carried: a version
        `source` does not hold (market_data_ops.catalog_selection_unavailable), and one this
        catalog holds with other content (data_layer.carried_version_conflict). The rows carried."""
        run = self.lake.execute
        with self._writer:
            run(
                f"ATTACH 'ducklake:sqlite:{sql_path(source / 'machine' / 'catalog.sqlite')}'"
                f" AS carried (DATA_PATH '{sql_path(source / 'data')}/', READ_ONLY)"
            ).complete()
            self.lake.register("carried_versions", versions)
            try:
                plans, held_here = [], {}
                for table in sorted(set(versions.column("world_table").to_pylist())):
                    columns = self._catalog_columns(f"lake.world.{table}", ("admission_id",))
                    rows = (
                        f"SELECT {', '.join(columns)} FROM carried.world.{table} WHERE version_id"
                        " IN (SELECT CAST(version_id AS UUID) FROM carried_versions"
                        f" WHERE world_table = '{table}')"
                    )
                    wanted, held = storage.first(
                        run(
                            "SELECT (SELECT count(DISTINCT version_id) FROM carried_versions"
                            f" WHERE world_table = ?), (SELECT count(*) FROM ({rows}))",
                            (table,),
                        )
                    )
                    if held != wanted:
                        raise DataError(
                            f"{source} holds {held} of the {wanted} {table} versions the selection"
                            " names; carry it from the data root it was published on",
                            code="market_data_ops.catalog_selection_unavailable",
                        )
                    held_here[table] = rows, columns
                    plans.append(
                        (
                            table,
                            f"SELECT c.*, NULL::VARCHAR AS admission_id FROM ({rows}) c ANTI JOIN"
                            f" lake.world.{table} h USING (version_id)",
                        )
                    )
                refuse_conflict(self.lake, held_here)
                return sum(self._carried(table, rows) for table, rows in plans)
            finally:
                self.lake.unregister("carried_versions")
                run("DETACH DATABASE IF EXISTS carried").complete()

    def carry_known(self, table: str, rows: str, superseded: str, rewritten: str) -> int:
        """Carry the versions of one world table kept outside a catalog (`world_backup`) into this
        one as they were known: each with its version id and its knowledge times. `rows` is a
        relation of the table's columns, `superseded` of the version ids that were, each with when
        and by which admission, and `rewritten` with when. An admission named there is in this log
        (`world_backup` tells it), so what this catalog held at a past moment is what the other
        one held then. A key of which a version the rows lack stood here is this catalog's own
        from the first moment one did: a carried version is what was known before that moment, and
        never current after. A version held already is not written again; one held as an
        observation that never stood takes the time the rows know it by, where this catalog knew
        no other. A carry cut short is finished by the next. One snapshot, owing its admission
        event. Refused by name, with nothing carried: a version this catalog holds with other
        content (data_layer.carried_version_conflict). Returns the versions written."""
        run, key = self.lake.execute, ", ".join(WORLD[table].key)
        noted = f"table_id = {self._id(table)}"
        never = f"ended = {NEVER_CURRENT} AND (until IS NULL OR until > known_asof)"
        with self._writer:
            try:
                run(f"CREATE OR REPLACE TEMP TABLE known AS {rows}").complete()
                columns = self._catalog_columns(f"lake.world.{table}", ("admission_id",))
                refuse_conflict(self.lake, {table: ("SELECT * FROM temp.known", columns)})
                run(
                    f"CREATE OR REPLACE TEMP TABLE known_here AS SELECT {key}, version_id,"
                    " known_asof, superseded_asof, admission_id,"
                    " superseded_asof IS NULL OR superseded_asof > known_asof AS stood"
                    f" FROM lake.world.{table} LEFT JOIN (SELECT version_id, superseded_asof"
                    f" FROM lake.world.superseded WHERE {noted}) USING (version_id)"
                    f" SEMI JOIN temp.known USING ({key})"
                ).complete()
                run(
                    f"CREATE OR REPLACE TEMP TABLE known_line AS SELECT k.version_id, k.known_asof,"
                    " o.since, h.version_id IS NULL AS fresh, h.stood, h.superseded_asof AS ended,"
                    " e.moment AS their_end, e.by_admission_id, o.since_by,"
                    " CASE WHEN o.since IS NULL THEN e.moment WHEN k.known_asof < o.since"
                    f" THEN least(e.moment, o.since) ELSE {NEVER_CURRENT} END AS until"
                    f" FROM temp.known k LEFT JOIN (SELECT {key}, min(known_asof) AS since,"
                    " arg_min(admission_id, known_asof) AS since_by FROM temp.known_here"
                    " WHERE stood GROUP BY ALL HAVING NOT bool_and("
                    f"version_id IN (SELECT version_id FROM temp.known))) o USING ({key})"
                    f" LEFT JOIN ({superseded}) e ON e.version_id = k.version_id"
                    " LEFT JOIN temp.known_here h ON h.version_id = k.version_id"
                ).complete()
                line = "FROM temp.known_line WHERE"
                return self._carried(
                    table,
                    "SELECT k.* REPLACE (CASE WHEN l.until IS DISTINCT FROM"
                    f" {NEVER_CURRENT} THEN k.admission_id END AS admission_id)"
                    " FROM temp.known k JOIN temp.known_line l USING (version_id) WHERE l.fresh",
                    ends="SELECT version_id, until, CASE until WHEN their_end THEN by_admission_id"
                    f" WHEN since THEN since_by END AS by_admission_id {line} until IS NOT NULL AND"
                    f" (fresh OR {never} OR stood AND ended IS NULL AND since IS NULL)",
                    again="SELECT version_id, moment FROM"
                    f" ({rewritten}) JOIN temp.known_line USING (version_id)"
                    " WHERE since IS NULL OR moment < since"
                    " EXCEPT SELECT version_id, source_observed_at FROM lake.world.rewritten"
                    f" WHERE {noted}",
                    stand=f"SELECT version_id {line} {never}",
                )
            finally:
                run("DROP TABLE IF EXISTS temp.known").complete()
                run("DROP TABLE IF EXISTS temp.known_here").complete()
                run("DROP TABLE IF EXISTS temp.known_line").complete()

    def _carried(
        self,
        table: str,
        rows: str,
        *,
        ends: str | None = None,
        again: str | None = None,
        stand: str = "SELECT NULL::UUID AS version_id WHERE false",
    ) -> int:
        """Write one table's carried versions in a snapshot owing its event: never current, or,
        with `ends` and `again`, ended and written again as those relations say. A row or an end
        that names no admission is this snapshot's own. The held versions
        that `stand` names stop being never current, and end where `ends` says."""
        run = self.lake.execute
        run(f"CREATE OR REPLACE TEMP TABLE carrying AS {rows}").complete()
        try:
            run(
                "CREATE OR REPLACE TEMP TABLE carrying_ends AS "
                + (
                    ends
                    or f"SELECT version_id, {NEVER_CURRENT} AS superseded_asof,"
                    " NULL::VARCHAR AS by_admission_id FROM temp.carrying"
                )
            ).complete()
            run(
                "CREATE OR REPLACE TEMP TABLE carrying_again AS "
                + (
                    again
                    or "SELECT NULL::UUID AS version_id, NULL::TIMESTAMPTZ AS moment WHERE false"
                )
            ).complete()
            run(f"CREATE OR REPLACE TEMP TABLE carrying_stand AS {stand}").complete()
            parts, count = self._parts(table, "SELECT * FROM temp.carrying")
            (ended, rewritten, standing) = storage.first(
                run(
                    "SELECT (SELECT count(*) FROM temp.carrying_ends),"
                    " (SELECT count(*) FROM temp.carrying_again),"
                    " (SELECT count(*) FROM temp.carrying_stand)"
                )
            )
            if not (count or ended or rewritten or standing):
                return 0
            staged = Staged(str(uuid7()), table, None, count, None)
            owed = self._owed(staged, self.log.clock(), parts, count, {}, int(rewritten))
            admission = staged.admission_id
            with storage.transaction(self.lake, begin="BEGIN"):
                info = {"version": OWED_EVENTS_VERSION, "events": [owed]}
                run(
                    "CALL lake.set_commit_message('host', 'admission', extra_info => ?)",
                    (canonical(info).decode(),),
                ).complete()
                run(
                    f"INSERT INTO lake.world.{table} BY NAME"
                    f" SELECT * REPLACE (coalesce(admission_id, '{admission}') AS admission_id)"
                    f" FROM temp.carrying ORDER BY {', '.join(WORLD[table].key)}"
                ).complete()
                if standing:
                    run(
                        "DELETE FROM lake.world.superseded WHERE table_id ="
                        f" {self._id(table)} AND superseded_asof = {NEVER_CURRENT}"
                        " AND version_id IN (SELECT version_id FROM temp.carrying_stand)"
                    ).complete()
                for target, source, by in (
                    (
                        "superseded",
                        "ends",
                        f"* REPLACE (coalesce(by_admission_id, '{admission}') AS by_admission_id)",
                    ),
                    ("rewritten", "again", f"*, '{admission}'"),
                ):
                    run(
                        f"INSERT INTO lake.world.{target} SELECT {self._id(table)}, {by}"
                        f" FROM temp.carrying_{source} ORDER BY ALL"
                    ).complete()
        finally:
            for made in ("", "_ends", "_again", "_stand"):
                run(f"DROP TABLE IF EXISTS temp.carrying{made}").complete()
        self._committed(staged, count, {}, 0, retained=True)
        return count

    def _committed(
        self,
        staged: Staged | StagedSet,
        count: int,
        dropped: dict[str, int],
        rewritten: int,
        *,
        staging: bool = False,
        retained: bool = False,
    ) -> Committed:
        """What a commit outside a block did, once its owed event is appended and its `staging`
        folder, if it had one, deleted."""
        repair(self.log, self.lake, self._repaired)
        if staging:
            delete(self.root, self.log, f"staging/{staged.admission_id}")
        if not count and not rewritten and not retained:
            return Committed(None, 0, dropped, 0)
        found = self.log.read(
            "SELECT catalog_snapshot FROM admission WHERE admission_id = ?",
            (staged.admission_id,),
        )
        self._repaired = int(found[0][0])  # the repair closed every gap up to this commit
        return Committed(self._repaired, count, dropped, rewritten)

    def derive(
        self,
        table: str,
        rows: Any,
        *,
        recipe_key: str,
        parts: Any,
        compute_ms: int,
        rooted_by: str | None = None,
    ) -> int:
        """Write derived partitions of `table`, computed by `recipe_key`, as one catalog snapshot,
        and record each valid in the log's cache_entry; the rows written. `parts` holds, as Arrow
        columns (part, input_digest), each partition the rows fill and the digest of what it was
        computed from: one partition, or a build's batch of them. A feature set's table is made,
        partitioned by year(session_date), and widened by a factor column, from the rows. A
        partition is written whole, so one already held under its digest is not written again:
        a repeated partition adds nothing, and workspaces whose partition has one digest share
        its rows. Refused by name: a table StorePort does not
        derive, and rows of another recipe, or of a partition or inputs `parts` does not name,
        which a cache entry would otherwise certify. `rooted_by` names the workspace whose reads
        take the partitions: they are rooted, and the root made durable, while the catalog's
        writer is still held, so no collection can see them unrooted."""
        derivation = Derivation(table, rows, recipe_key, parts, compute_ms)
        return self.derive_set((derivation,), rooted_by=rooted_by)[0]

    def derive_set(
        self, derivations: Sequence[Derivation], *, rooted_by: str | None = None
    ) -> list[int]:
        """`derive` for several derived tables in one catalog snapshot: each derivation checked
        and written as `derive` writes it, all of them in one transaction, their cache entries
        recorded and `rooted_by`'s roots made durable together; the rows written, in order. A
        commit costs a fixed part and a part per table and column written, so
        a stage writing several tables pays the fixed part once. Refused by name as `derive` is,
        before anything is written."""
        for derivation in derivations:
            if _family(derivation.table) not in DERIVED_KEYS:
                raise DataError(
                    f"{derivation.table} is not a derived table StorePort writes; it writes"
                    f" {', '.join(DERIVED_KEYS)}",
                    code="data_layer.derived_table_not_admitted",
                )
        run = self.lake.execute
        names = [(f"deriving_rows_{at}", f"deriving_parts_{at}") for at in range(len(derivations))]
        counts: list[int] = []
        filled: list[list[tuple[Any, ...]]] = []
        with self._writer:
            for (rows, parts), derivation in zip(names, derivations, strict=True):
                self.lake.register(rows, derivation.rows)
                self.lake.register(parts, derivation.parts)
            try:
                for (rows, parts), derivation in zip(names, derivations, strict=True):
                    self._named(derivation, rows, parts)
                for (rows, _), derivation in zip(names, derivations, strict=True):
                    if derivation.table.startswith("feature_set_"):
                        self.derived_table(derivation.table, rows)
                with storage.transaction(self.lake, begin="BEGIN") as held:
                    infos = []
                    for (rows, parts), derivation in zip(names, derivations, strict=True):
                        counts.append(self._derived(derivation, rows, parts))
                        if counts[-1]:
                            info = {"table": derivation.table, "recipe_key": derivation.recipe_key}
                            infos.append(
                                info | {"rows": counts[-1], "parts": len(derivation.parts)}
                            )
                    if infos:  # one table's commit says what it always said
                        info = infos[0] if len(infos) == 1 else {"tables": infos}
                        run(
                            "CALL lake.set_commit_message('host', 'derived', extra_info => ?)",
                            (canonical(info).decode(),),
                        ).complete()
                    else:
                        held.discard()  # nothing derived: nothing to commit
                for (rows, _), derivation in zip(names, derivations, strict=True):
                    part = DERIVED_PARTS[_family(derivation.table)]
                    filled.append(
                        run(
                            f"SELECT {part}, input_digest, count(*) FROM {rows} GROUP BY ALL"
                        ).fetchall()
                    )
            finally:
                for rows, parts in names:
                    self.lake.unregister(rows)
                    self.lake.unregister(parts)
            for derivation, held in zip(derivations, filled, strict=True):
                share = int(getattr(derivation.rows, "nbytes", 0)) / max(len(derivation.rows), 1)
                self.log.cached(
                    derivation.table,
                    derivation.recipe_key,
                    [(name, digest, n, round(share * n)) for name, digest, n in held],
                    compute_ms=derivation.compute_ms,
                )
            if rooted_by is not None:
                for derivation, held in zip(derivations, filled, strict=True):
                    roots = [(derivation.recipe_key, name, digest) for name, digest, _ in held]
                    self.log.rooted(rooted_by, derivation.table, roots)
                self.log.flush()
        return counts

    def _named(self, derivation: Derivation, rows: str, parts: str) -> None:
        """Refuse rows of another recipe, or of a partition or inputs the parts do not name."""
        part = DERIVED_PARTS[_family(derivation.table)]
        named = self.lake.execute(
            "SELECT count(*), count(*) FILTER (WHERE n.recipe_key = ? AND EXISTS (SELECT 1"
            f" FROM {parts} p WHERE p.part = {part} AND p.input_digest = n.input_digest))"
            f" FROM {rows} n",
            (derivation.recipe_key,),
        ).fetchall()[0]
        if named[0] != named[1]:
            raise DataError(
                f"{named[0] - named[1]} rows name another recipe, partition or inputs"
                " than those derived; derive each recipe's partitions as they name",
                code="data_layer.derived_rows_mixed",
            )

    def _derived(self, derivation: Derivation, rows: str, parts: str) -> int:
        """Insert, inside the caller's transaction, the rows of each partition the table does not
        hold under its digest yet; the rows written, as the insert counts them."""
        family = _family(derivation.table)
        target, part = f"lake.derived.{derivation.table}", DERIVED_PARTS[family]
        digests = derivation.parts.column("input_digest").unique().to_numpy(zero_copy_only=False)
        fresh = fresh_rows(target, part, rows, len(digests))
        order = ", ".join(DERIVED_KEYS[family])
        inserted = self.lake.execute(
            f"INSERT INTO {target} BY NAME {fresh} ORDER BY {order}", digests
        )
        return int(inserted.fetchall()[0][0])

    def choose(
        self,
        table: str,
        rows: Any,
        recipe: str,
        workspace: str,
        build: str | None,
        *,
        restored: bool = False,
    ) -> Published:
        """Write a build's rows of one recipe to a derived table of listings by session, and make
        them what `workspace` reads (`CHOICES`), inside the open block, a `whole` one, whose
        commit carries the build's event. A row whose digest stands for its listing and session
        is taken as it stands. A key whose choice names another digest is chosen anew, and the
        choice it had says which build replaced it. No cache entry and no root of the log is kept:
        the choices are the roots.

        `restored` rows come from a backup or an earlier release's store. Each may name its own
        `build`, and the build it was `replaced_by`, whose choice a frozen input reads. A key the
        workspace has a choice for keeps it, and a row whose hash is not the one standing under
        its digest goes by a name of its own beside it (OWN_BITS)."""
        values, choices = f"lake.derived.{table}", f"lake.derived.{CHOICES}"
        run, on = (
            self.lake.execute,
            "h.listing_id = a.listing_id AND h.session_date = a.session_date",
        )
        with self._writer:
            self.lake.register("arrived", rows)  # a failure's rollback drops it, as the tables
            named = "" if build is None else f", '{build}' AS build"
            if "replaced_by" not in rows.column_names:
                named += ", NULL::VARCHAR AS replaced_by"
            run(
                "CREATE OR REPLACE TEMP TABLE arriving AS SELECT ? AS recipe_key,"
                f" * REPLACE (listing_id::UUID AS listing_id){named} FROM arrived",
                (recipe,),
            ).complete()
            self.lake.unregister("arrived")
            self.derived_table(table, f"(SELECT a.* {_VALUES} FROM arriving a)")
            self.derived_table(CHOICES, f"({_chosen('arriving', workspace)})")
            if restored:
                here = "s.listing_id = a.listing_id AND s.session_date = a.session_date"
                run(
                    f"DELETE FROM arriving a WHERE EXISTS (SELECT 1 FROM {choices} s WHERE {here}"
                    " AND s.workspace_id = ? AND s.recipe_key = ? AND (s.build = a.build"
                    " OR a.replaced_by IS NULL AND s.replaced_by IS NULL))",
                    (workspace, recipe),
                ).complete()
                run(
                    f"UPDATE arriving a SET input_digest = a.input_digest || '{OWN_BITS}' ||"
                    f" a.row_hash FROM {values} s WHERE {here}"
                    " AND s.input_digest = a.input_digest AND s.row_hash <> a.row_hash"
                ).complete()
            # Read by session, the order the tables are kept in, never by a list of digests.
            (first, last, arrived) = storage.first(
                run("SELECT min(session_date), max(session_date), count(*) FROM arriving")
            )
            held = (
                " WHERE recipe_key = ? AND session_date BETWEEN ? AND ?"
                " AND listing_id IN (SELECT listing_id FROM arriving)"
            )
            # A price corrected and corrected back is chosen by two builds under one digest.
            once = " QUALIFY row_number() OVER (PARTITION BY a.listing_id, a.session_date,"
            once = f"{once} a.input_digest) = 1" if restored else ""
            (written,) = storage.first(
                run(
                    f"INSERT INTO {values} BY NAME SELECT a.* {_VALUES} FROM arriving a ANTI JOIN"
                    f" (SELECT * FROM {values}{held}) h"
                    f" ON {on} AND h.input_digest = a.input_digest{once}"
                    " ORDER BY a.session_date, a.listing_id",
                    (recipe, first, last),
                )
            )
            own = f"{held} AND workspace_id = ? AND replaced_by IS NULL"
            standing = f"(SELECT * FROM {choices}{own}{' AND false' if restored else ''})"
            run(
                "CREATE OR REPLACE TEMP TABLE moving AS SELECT a.recipe_key, a.listing_id,"
                " a.session_date, a.input_digest, a.build, a.replaced_by,"
                " h.input_digest IS NOT NULL AS replaces"
                f" FROM arriving a LEFT JOIN {standing} h ON {on}"
                " WHERE h.input_digest IS DISTINCT FROM a.input_digest",
                (recipe, first, last, workspace),
            ).complete()
            (moved, replaced) = storage.first(
                run("SELECT count(*), count(*) FILTER (replaces) FROM moving")
            )
            if replaced:
                run(
                    f"UPDATE {choices} SET replaced_by = ?{own} AND (listing_id, session_date)"
                    " IN (SELECT (listing_id, session_date) FROM moving WHERE replaces)",
                    (build, recipe, first, last, workspace),
                ).complete()
            run(
                f"INSERT INTO {choices} BY NAME {_chosen('moving', workspace)}"
                " ORDER BY session_date, listing_id"
            ).complete()
        return Published(written, arrived - written, moved)

    def chosen_names(self, table: str, column: str) -> list[str]:
        """What the rows the block's last `choose` named in this table hold in a column, once
        each: of those it took, what their own writer put there."""
        with self._writer:
            found = self.lake.execute(
                f"SELECT DISTINCT v.{column} FROM lake.derived.{table} v SEMI JOIN arriving a"
                " USING (recipe_key, listing_id, session_date, input_digest)"
            ).fetchnumpy()
        return sorted(map(str, found[column].tolist()))

    def taken_beside(self, table: str, most: int) -> tuple[Any, Any]:
        """Up to `most` rows of the newest sessions the block's last `choose` took as they stood
        though their hash is another: as they came, and as they stand, in one order."""
        key = "(recipe_key, listing_id, session_date, input_digest)"
        with self._writer:
            self.lake.execute(
                "CREATE OR REPLACE TEMP TABLE beside AS SELECT a.recipe_key, a.listing_id,"
                f" a.session_date, a.input_digest FROM arriving a JOIN lake.derived.{table} v"
                f" USING {key} WHERE v.row_hash <> a.row_hash"
                " ORDER BY a.session_date DESC, a.listing_id LIMIT ?",
                (most,),
            ).complete()
            kept = f"SEMI JOIN beside b USING {key} ORDER BY o.session_date DESC, o.listing_id"
            came = self.lake.sql(f"SELECT o.* {_VALUES} FROM arriving o {kept}").to_arrow_table()
            stands = self.lake.sql(f"FROM lake.derived.{table} o {kept}").to_arrow_table()
        return came, stands.select(came.column_names)

    def end_choices(
        self,
        workspace: str,
        kept: Sequence[str],
        by: str,
        *,
        listings: Sequence[str] | None = None,
    ) -> int:
        """End what `workspace` reads of every recipe but the `kept`, by the event `by` that the
        open block owes: the choices ended, whose values go as replaced ones do."""
        named = ", ".join(f"'{recipe}'" for recipe in kept)
        scope = " AND listing_id::VARCHAR IN (SELECT unnest(?))" if listings is not None else ""
        bind = (by, workspace) if listings is None else (by, workspace, list(listings))
        with self._writer:
            (ended,) = storage.first(
                self.lake.execute(
                    f"UPDATE lake.derived.{CHOICES} SET replaced_by = ? WHERE workspace_id = ?"
                    f" AND replaced_by IS NULL AND recipe_key NOT IN ({named}){scope}",
                    bind,
                )
            )
        return int(ended)

    def let_go_replaced(self, now: datetime) -> int:
        """Remove the choices that ended more than KEEP_SNAPSHOTS ago and those of a deleted
        workspace, then the values no choice names any more; the choices removed. One ended only
        by a build that a research input of its workspace does not read (`inputs.factors_unread`)
        stays while the workspace holds that input. An input nothing dates any more keeps all its
        workspace has. It is asked and removed in one commit under the writer, with no block open,
        so no build is choosing what goes."""
        import alphalattice.foundation.data_layer.inputs as inputs  # lazy: BLAKE3

        choices, run = f"lake.derived.{CHOICES}", self.lake.execute
        with self._writer:
            made = run(
                "SELECT 1 FROM duckdb_tables() WHERE database_name = 'lake' AND table_name = ?",
                (CHOICES,),
            )
            if self._block is not None or storage.first(made) is None:
                return 0
            named = run(
                f"SELECT DISTINCT unnest([build, replaced_by]) AS event FROM {choices}"
                " WHERE replaced_by IS NOT NULL"
            ).fetchnumpy()["event"]
            told = self.log.read(
                "SELECT event_id, occurred_us FROM event"
                " WHERE event_id IN (SELECT value FROM json_each(?))",
                (json.dumps([str(one) for one in named]),),
            )
            deleted = self.log.read("SELECT workspace_id FROM workspace WHERE status = 'deleted'")
            since = now - KEEP_SNAPSHOTS - datetime.fromtimestamp(0, now.tzinfo)
            before = since // timedelta(microseconds=1)
            if not deleted and all(at >= before for _, at in told):
                return 0
            held = inputs.moments(self.root, self.log.read)
            self.lake.register("told_events", _numbered("at_us", told))
            self.lake.register("frozen_inputs", _numbered("place", _placed(held)))
            self.lake.register(
                "unread_events",
                _numbered(
                    "place",
                    [
                        (event, place)
                        for place, (_, _, at) in enumerate(held)
                        if at is not None
                        for event in inputs.factors_unread(self.log.read, at)
                    ],
                ),
            )
            try:
                with storage.transaction(self.lake, begin="BEGIN") as held:
                    run(
                        "CREATE OR REPLACE TEMP TABLE leaving AS SELECT c.workspace_id, c.build,"
                        " c.recipe_key, c.listing_id, c.session_date, c.input_digest"
                        f" FROM {choices} c LEFT JOIN told_events e ON e.name = c.replaced_by"
                        " WHERE c.workspace_id IN (SELECT unnest(?::VARCHAR[])) OR e.at_us < ?"
                        " AND NOT EXISTS (SELECT 1 FROM frozen_inputs i"
                        " WHERE i.name = c.workspace_id AND (i.place IS NULL"
                        " OR (c.replaced_by, i.place) IN (SELECT (name, place) FROM unread_events)"
                        " AND (c.build, i.place) NOT IN (SELECT (name, place) FROM unread_events)"
                        "))",
                        ([str(one) for (one,) in deleted], before),
                    ).complete()
                    (count, parts) = storage.first(
                        run("SELECT count(*), list(DISTINCT recipe_key) FROM leaving")
                    )
                    if count:
                        key = ("recipe_key", "listing_id", "session_date", "input_digest")
                        value = " AND ".join(f"o.{name} = t.{name}" for name in key)
                        run(
                            f"DELETE FROM {choices} t WHERE EXISTS (SELECT 1 FROM leaving o WHERE"
                            f" {value} AND o.workspace_id = t.workspace_id AND o.build = t.build)"
                        ).complete()
                        unnamed = (
                            "DELETE FROM lake.derived.{} t WHERE EXISTS (SELECT 1 FROM leaving o"
                            f" WHERE {value}) AND NOT EXISTS (SELECT 1 FROM {choices} o"
                            f" WHERE {value})"
                        )
                        run(
                            ";".join(unnamed.format(feature_table(part)) for part in parts)
                        ).complete()
                        info = canonical({"table": CHOICES, "let_go": count}).decode()
                        run(
                            "CALL lake.set_commit_message('host', 'derived', extra_info => ?)",
                            (info,),
                        ).complete()
                    else:
                        held.discard()
            finally:
                self.lake.unregister("told_events")
                self.lake.unregister("frozen_inputs")
                self.lake.unregister("unread_events")
        return int(count)

    def collect(self, table: str | None = None) -> int:
        """Drop a derived table's partitions whose cache entries no workspace roots (the log's
        cache_root), as one catalog snapshot, and those entries: a cache holds no fact, so a
        partition no workspace reads goes; nothing outside the data root is touched. The rows
        dropped. With no table, every family: each derived
        table the log caches, then the artifact bodies no live reference holds (`collect_unheld`),
        each artifact counted once."""
        if table is None:
            cached = self.log.read("SELECT DISTINCT derived_table FROM cache_entry ORDER BY 1")
            found = sum(self.collect(str(row[0])) for row in cached)
            return found + len(self.collect_unheld())
        with governance.COPYING:
            return self._collect(table)

    def _collect(self, table: str) -> int:
        import pyarrow as pa  # lazy: the optional data extra, as DuckDB

        family = "feature_set_" if table.startswith("feature_set_") else table
        target, run = f"lake.derived.{table}", self.lake.execute
        with self._writer:
            held = run(
                "SELECT 1 FROM duckdb_tables() WHERE database_name = 'lake'"
                " AND schema_name = 'derived' AND table_name = ?",
                (table,),
            ).fetchall()
            if not held:
                return 0
            found = self.log.read(
                "SELECT recipe_key, part, input_digest FROM cache_entry e WHERE derived_table = ?"
                " AND NOT EXISTS (SELECT 1 FROM cache_root r WHERE r.derived_table ="
                " e.derived_table AND r.recipe_key = e.recipe_key AND r.part = e.part"
                " AND r.input_digest = e.input_digest)",
                (table,),
            )
            if not found:
                return 0
            parts = pa.table(
                {
                    name: pa.array([row[at] for row in found], pa.string())
                    for at, name in enumerate(("recipe_key", "part", "input_digest"))
                }
            )
            unrooted = (
                "EXISTS (SELECT 1 FROM collect_parts c WHERE c.recipe_key = t.recipe_key"
                f" AND c.input_digest = t.input_digest AND c.part = {DERIVED_PARTS[family]})"
            )
            self.lake.register("collect_parts", parts)
            try:
                count = run(f"SELECT count(*) FROM {target} t WHERE {unrooted}").fetchall()[0][0]
                if count:
                    with storage.transaction(self.lake, begin="BEGIN"):
                        info = canonical({"table": table, "collected": count}).decode()
                        run(
                            "CALL lake.set_commit_message('host', 'derived', extra_info => ?)",
                            (info,),
                        ).complete()
                        run(f"DELETE FROM {target} t WHERE {unrooted}").complete()
            finally:
                self.lake.unregister("collect_parts")
            self.log.collect_cached(table)
        return count

    def collect_unheld(self) -> list[str]:
        """`collect_unheld` under this StorePort's writer: the artifacts collected."""
        return collect_unheld(self.root, self.log, self.lake, self._writer)

    def derived_table(self, table: str, rows: str) -> None:
        """A derived table of listings by session, as catalog.sql declares a feature set's, made
        for its first rows and given a column for each one the rows bring that it does not hold
        yet, typed as the rows type it: a DOUBLE per factor, and the lineage the build stamps on
        each row. Every change is one catalog commit, or the open block's, so the table gains one
        schema version, never one per column: a read scans each schema version's inlined rows,
        and seventy versions cost a reader's first query seconds. It keeps its order through a
        merge, which without one only joins its files: a day's read then skips no part of a
        year."""
        run, target = self.lake.execute, f"lake.derived.{table}"
        made = run(
            "SELECT 1 FROM duckdb_tables() WHERE database_name = 'lake' AND schema_name = 'derived'"
            " AND table_name = ?",
            (table,),
        ).fetchall()
        held = set(self._catalog_columns(target)) if made else set()
        added = [
            (column, kind)
            for column, kind in run(
                f"SELECT column_name, column_type FROM (DESCRIBE SELECT * FROM {rows})"
            ).fetchall()
            if column not in held
        ]
        if made and not added:
            return
        self._columns.clear()  # this session's DDL
        joined = self._block is not None
        with nullcontext() if joined else storage.transaction(self.lake, begin="BEGIN"):
            if not made:
                run(
                    f"CREATE TABLE {target} (recipe_key VARCHAR NOT NULL,"
                    " input_digest VARCHAR NOT NULL, listing_id UUID NOT NULL,"
                    " session_date DATE NOT NULL)"
                ).complete()
                run(f"ALTER TABLE {target} SET PARTITIONED BY (year(session_date))").complete()
                run(f"ALTER TABLE {target} SET SORTED BY (session_date, listing_id)").complete()
                held = {"recipe_key", "input_digest", "listing_id", "session_date"}
            for column, kind in added:
                if column not in held:
                    run(f'ALTER TABLE {target} ADD COLUMN "{column}" {kind}').complete()
        if not made:  # a table's own setting waits for the commit that makes the table
            setting = f"'parquet_row_group_size', '{DERIVED_ROW_GROUP}'"
            whose = f"schema => 'derived', table_name => '{table}'"
            self.after_commit(lambda: run(f"CALL lake.set_option({setting}, {whose})").complete())

    def merge_derived(self, tables: Sequence[str], *, small: bool = False) -> bool:
        """Merge each derived table's files into its declared order (`derived_table`), after many
        commits that left one beside another: a read of one session then skips the rest of its
        year. Left to idle maintenance, and False, while a backup copies the files. `small`: only
        the files of single commits, while more are to come: every statement lists each file, so a
        long load that left them lying would pay for all of them at each of its commits."""
        if not governance.COPYING.acquire(blocking=False):
            return False
        try:
            with self._writer:
                merge = "CALL ducklake_merge_adjacent_files('lake', '{}', schema => 'derived'"
                merge += f", max_file_size => {SMALL_FILE})" if small else ")"
                self.lake.execute(";".join(map(merge.format, tables))).complete()
        finally:
            governance.COPYING.release()
        return True

    def maintain_idle(self, now: datetime | None = None) -> None:
        """Run the existing maintenance once per age or write interval at an idle opportunity."""
        now = now or utc_now()
        if not governance.COPYING.acquire(blocking=False):
            return  # leave a machine-wide backup alone
        try:
            if not self._writer.acquire(blocking=False):
                return
            try:
                if self._block is not None:
                    return
                run = self.lake.execute
                ((snapshot, oldest),) = run(
                    "SELECT max(snapshot_id), min(snapshot_time) FROM lake.snapshots()"
                ).fetchall()
                if snapshot is None:
                    return
                prior, checked = self._maintained or (0, oldest)
                if (
                    snapshot - prior < IDLE_MAINTENANCE_WRITES
                    and now - checked < IDLE_MAINTENANCE_AGE
                ):
                    return
                receipt = self.maintain(now)
                if skipped := receipt.get("oversized_rewrites"):
                    logging.getLogger(__name__).warning(
                        "Idle catalog maintenance skipped oversized rewrites %s",
                        json.dumps(skipped),
                    )
                ((latest,),) = run("SELECT max(snapshot_id) FROM lake.snapshots()").fetchall()
                self._maintained = latest, now
            finally:
                self._writer.release()
        finally:
            governance.COPYING.release()

    def maintain(self, now: datetime | None = None) -> dict[str, int | list[dict[str, str | int]]]:
        """Keep the catalog compact and its bytes bounded, in one writer hold: flush inlined
        rows, rewrite files past their delete threshold (DERIVED_REWRITE in the derived schema),
        merge adjacent files by size tier outside UNMERGED, expire the snapshots older than
        KEEP_SNAPSHOTS, and delete the files no kept snapshot names once they have waited
        SETTLE_FILES. Expiry
        never reaches the oldest snapshot whose owed event the log lacks, which the next start's
        repair reads; when the log cannot be read, nothing expires. A retained backup holds its
        own copy of every file (backup.py, its files pool); a running one that finds a listed file
        deleted is refused by name (backup_unreadable) and is run again. The snapshots expired and
        the files deleted, plus the paths and input sizes of individual rewrites over the cap."""
        now = now or utc_now()
        run = self.lake.execute
        receipt: dict[str, int | list[dict[str, str | int]]] = {"expired": 0, "deleted": 0}
        with self._writer:
            self.let_go_replaced(now)
            if oversized := self._compact():
                receipt["oversized_rewrites"] = oversized
            snapshots = [
                (snapshot, at, event["event_id"] if event else None)
                for snapshot, at, message, info in run(
                    "SELECT snapshot_id, snapshot_time, commit_message, commit_extra_info"
                    " FROM lake.snapshots()"
                ).fetchall()
                for event in (owed_events(info) if message == "admission" and info else [None])
            ]
            try:
                held = {
                    row[0]
                    for row in self.log.read(
                        "SELECT event_id FROM event WHERE event_id IN"
                        " (SELECT value FROM json_each(?))",
                        (json.dumps([event for _, _, event in snapshots if event]),),
                    )
                }
            except sqlite3.Error:  # an unreadable log keeps every snapshot
                return receipt
            expiring = expirable(snapshots, held, now)
            if expiring:
                run("CALL ducklake_expire_snapshots('lake', versions => ?)", (expiring,)).fetchall()
            # A file scheduled for deletion outside this root's data path belongs to the folder
            # a restore moved the catalog from; it is never followed (backup.relocate_catalog).
            posix = r"replace({}, '\', '/')"
            run(
                f"DELETE FROM {METADATA}.ducklake_files_scheduled_for_deletion"
                f" WHERE NOT path_is_relative AND NOT starts_with({posix.format('path')},"
                f" (SELECT {posix.format('value')} FROM {METADATA}.ducklake_metadata"
                "   WHERE key = 'data_path' AND scope IS NULL))"
            ).fetchall()
            deleted = run(
                "CALL ducklake_cleanup_old_files('lake', older_than => ?)", (now - SETTLE_FILES,)
            ).fetchall()
        receipt.update(expired=len(expiring), deleted=len(deleted))
        return receipt

    def _compact(self) -> list[dict[str, str | int]]:
        """Compact one table at a time under the instance's memory limit, which its opener set
        (`reader_threads.MEMORY_LIMIT`) and no compaction moves: the limit is the instance's,
        shared by every connection to it."""
        from alphalattice.control.workspace_runtime.reader_threads import (  # lazy: idle only
            MEMORY_LIMIT_BYTES,
        )

        run = self.lake.execute
        tables = run(
            "SELECT t.table_id, schema_name, table_name, file_count, delete_file_count,"
            f" EXISTS (SELECT 1 FROM {METADATA}.ducklake_inlined_data_tables i"
            f"         JOIN {METADATA}.ducklake_table_stats stats USING (table_id)"
            "         WHERE i.table_id = t.table_id AND stats.record_count > 0) AS inlined,"
            " t.file_size_bytes + t.delete_file_size_bytes AS table_bytes"
            " FROM ducklake_table_info('lake') t"
            f" JOIN {METADATA}.ducklake_schema s USING (schema_id)"
            " WHERE s.end_snapshot IS NULL AND (file_count > 1 OR delete_file_count > 0"
            "                                    OR inlined)"
            " ORDER BY t.table_id"
        ).fetchall()
        oversized: list[dict[str, str | int]] = []
        if not tables:
            return oversized
        costs = {table_id: size or 0 for table_id, _, _, _, deletes, _, size in tables if deletes}
        if any(not size for size in costs.values()) or sum(costs.values()) > REWRITE_BYTES_PER_PASS:
            # Whole-table sizes already bound small passes. Larger tables can still rewrite
            # when their subset with live delete files fits, using one columnar catalog read.
            candidates = run(
                "WITH deleted AS ("
                " SELECT data_file_id, sum(file_size_bytes) AS size_bytes"
                f" FROM {METADATA}.ducklake_delete_file WHERE end_snapshot IS NULL"
                " GROUP BY data_file_id"
                ") SELECT f.table_id, f.path,"
                " (f.file_size_bytes + d.size_bytes)::BIGINT AS size_bytes"
                f" FROM {METADATA}.ducklake_data_file f JOIN deleted d USING (data_file_id)"
                " WHERE f.end_snapshot IS NULL ORDER BY f.table_id, f.data_file_id"
            ).fetchnumpy()
            costs = {}
            for table_id, path, size in zip(
                candidates["table_id"], candidates["path"], candidates["size_bytes"], strict=True
            ):
                size = int(size)
                costs[table_id] = costs.get(table_id, 0) + size
                if size > REWRITE_BYTES_PER_PASS:
                    oversized.append({"path": path, "size_bytes": size})
        if any(0 < size <= REWRITE_BYTES_PER_PASS for size in costs.values()):
            run(
                "CALL lake.set_option('rewrite_delete_threshold', ?, schema => 'derived')",
                (DERIVED_REWRITE,),
            ).complete()
        (previous_target,) = storage.first(
            run("SELECT value FROM duckdb_settings() WHERE name = 'ducklake_target_file_size'")
        )
        try:
            # During compaction the merge target is measured in Parquet bytes. Decoding
            # and encoding need room for several times that amount in the working set.
            run("SET ducklake_target_file_size = ?", (f"{MEMORY_LIMIT_BYTES // 8}B",)).complete()
            remaining = REWRITE_BYTES_PER_PASS
            for table_id, schema, table, _, _, inlined, _ in tables:
                # A rewrite runs per table. Charge every live file with pending deletes
                # before the engine applies its own delete threshold, and before flushing.
                if 0 < (rewrite_bytes := costs.get(table_id, 0)) <= remaining:
                    run(
                        "CALL ducklake_rewrite_data_files('lake', ?, schema => ?)", (table, schema)
                    ).complete()
                    remaining -= rewrite_bytes
                if inlined:
                    run(
                        "CALL ducklake_flush_inlined_data("
                        "'lake', schema_name => ?, table_name => ?)",
                        (schema, table),
                    ).complete()
            self._merge_file_tiers(tables)
        finally:
            if previous_target is None:
                run("RESET ducklake_target_file_size").complete()
            else:
                run("SET ducklake_target_file_size = ?", (previous_target,)).complete()
        return oversized

    def _merge_file_tiers(
        self,
        tables: list[tuple[int, str, str, int, int, bool, int | None]],
    ) -> None:
        run = self.lake.execute
        by_table: dict[int, list[tuple[int, bool]]] = {}
        # A flush and a merge both keep row snapshots in partial files. The two
        # file-ID watermarks around a standalone flush identify its new files,
        # even though their begin_snapshot is the first row's original snapshot.
        candidates = run(
            "SELECT f.table_id, f.file_size_bytes, f.partial_max IS NOT NULL"
            " AND f.file_size_bytes < ? AND NOT EXISTS ("
            f" SELECT 1 FROM {CHANGES} c"
            f" JOIN {METADATA}.ducklake_snapshot committed USING (snapshot_id)"
            f" JOIN {METADATA}.ducklake_snapshot previous"
            " ON previous.snapshot_id = committed.snapshot_id - 1"
            " WHERE c.changes_made IN ('inline_flush:' || f.table_id,"
            " 'flushed_inlined:' || f.table_id)"
            " AND f.data_file_id >= previous.next_file_id"
            " AND f.data_file_id < committed.next_file_id) AS protected"
            f" FROM {METADATA}.ducklake_data_file f WHERE f.end_snapshot IS NULL"
            " AND f.file_size_bytes < ? AND NOT EXISTS ("
            f" SELECT 1 FROM {METADATA}.ducklake_delete_file d"
            " WHERE d.data_file_id = f.data_file_id AND d.end_snapshot IS NULL)",
            (FREQUENT_MERGE_BELOW, MERGE_BELOW),
        ).fetchnumpy()
        for table_id, size, protected in zip(
            candidates["table_id"],
            candidates["file_size_bytes"],
            candidates["protected"],
            strict=True,
        ):
            by_table.setdefault(int(table_id), []).append((int(size), bool(protected)))
        for table_id, schema, table, *_ in tables:
            files = by_table.get(table_id)
            if not files or len(files) < 2 or (schema, table) in UNMERGED:
                continue
            # The ceiling is exclusive. Keep prior outputs and partial files
            # whose allocation snapshot has expired out of the frequent tier.
            boundary = min(
                FREQUENT_MERGE_BELOW,
                min((size for size, protected in files if protected), default=MERGE_BELOW),
            )
            small = sum(size < boundary for size, _ in files)
            if len(files) - small >= LARGE_MERGE_MIN_FILES:
                lower, upper = boundary, MERGE_BELOW
            elif small >= 2:
                lower, upper = 0, boundary
            else:
                continue
            run(
                "CALL ducklake_merge_adjacent_files('lake', ?, schema => ?,"
                " min_file_size => ?, max_file_size => ?)",
                (table, schema, lower, upper),
            ).complete()

    def close(self) -> None:
        """Close the Host's DuckDB session once no call holds it; the log is the caller's. A call
        borrows the session under the writer outside the history's lock, so the close waits for
        it there: DuckDB refuses to close a session a call is using."""
        with self._writer:
            try:
                self.lake.close()
            finally:  # after the writer, failed or not: this close checkpoints the catalog
                if self._held_catalog is not None:
                    self._held_catalog.close()

    def _id(self, table: str) -> str:
        """A world table's lineage id as a statement writes it: by the session's macro for one of
        catalog.sql, and whole for a declared one, which a block may make after its session was
        bound."""
        declared = WORLD[table].declared is not None
        return f"'{self.known[table].identity}'" if declared else f"world_table_id('{table}')"

    def stand(self, table: str) -> None:
        """See that a declared table stands before versions of it are carried in (`carry_known`),
        as its first admission would."""
        with self._writer:
            self._stand(WORLD[table])()

    def _stand(self, table: WorldTable) -> Callable[[], None]:
        """See that a declared table stands in the catalog as its file says, once a session: its
        version registered, durably, before the table is made or widened, so that no row is ever
        without an id to be replaced under. What a stop between the two left is finished by the
        next admission or start. In a block the table is made in the block's own transaction, and
        a block rolled back leaves only the registration; one without `keep` not even that.

        Returns what is owed once that has committed: this process's sessions bound to the table.

        Refused by name when the file changed what the held table is (`world_tables.raised`,
        `added`)."""
        declared, block = table.declared, self._block
        if declared is None or table.name in self._standing:
            return lambda: None
        if block is not None and table.name in block.standing:
            return lambda: None
        name, before = table.name, self.known.get(table.name)
        shape = declared.shape(table.key)
        with self.log.unit(durable=block is None or block.keep) as con:
            versions = con.execute(
                "SELECT version, spec FROM definition WHERE family = 'world_table' AND name = ?"
                " ORDER BY version DESC LIMIT 1",
                (name,),
            ).fetchone()
            newest, spec = (0, None) if versions is None else (versions[0], json.loads(versions[1]))
            if spec is None or raised(table, spec):
                define_in(
                    self.log, con, "world_table", name, declared.line, shape,
                    workspace=None, version=newest + 1,
                )  # fmt: skip
            self.known = registered(con)
        held = catalog_matches(self.lake).get(name)
        run, target = self.lake.execute, f"lake.world.{name}"
        if held is None:
            changes = [creation(table)]
        else:
            lacking = added(table, held, self.known[name].version)
            changes = [f"ALTER TABLE {target} ADD COLUMN {c} {kind}" for c, kind in lacking.items()]
            if before is None:  # a catalog copied a moment after its log: its rows' id is new
                changes.append(
                    f"INSERT INTO lake.world.superseded SELECT {self._id(name)}, s.version_id,"
                    " s.superseded_asof, s.by_admission_id FROM lake.world.superseded s"
                    f" SEMI JOIN {target} t ON t.version_id = s.version_id"
                )
        self._columns.clear()  # this session's DDL
        if block is None:
            with storage.transaction(self.lake, begin="BEGIN") if changes else nullcontext():
                for change in changes:
                    run(change).complete()
        else:
            block.writing = True
            for change in changes:
                run(change).complete()
            block.writing = False
            block.standing.add(name)

        def stands() -> None:
            self._standing.add(name)
            if changes:
                self._bind()

        return stands

    def _bind(self) -> None:
        """Bind every world table, by the ids the log holds now, in each session this process
        reads the catalog through, the writer's and the Host's reader's, then tell `bound`."""
        held = catalog_matches(self.lake)
        ids = next(iter(view_statements({name: at.identity for name, at in self.known.items()})))
        with closing(storage.cursor(self.lake)) as session:
            (open_now,) = storage.first(
                session.execute("SELECT list(database_name) FROM duckdb_databases()")
            )
            bound = ";\n".join((ids, *views(self.known, held)))
            session.execute(
                ";\n".join(
                    f"USE {views_in};\n" + bound.replace("lake.", f"{catalog}.")
                    for views_in, catalog in (("memory", "lake"), ("read_views", "read_lake"))
                    if views_in in open_now and catalog in open_now
                )
            ).complete()
        self.bound()

    def _registered(self, staged: Staged, source: str) -> set[str]:
        """Read the staging relation's columns and refuse any unregistered lineage."""
        columns = {
            row[0] for row in self.lake.execute(f"DESCRIBE SELECT * FROM {source}").fetchall()
        }
        named = set() if staged.provider_id is None else {("provider", staged.provider_id)}
        declared = WORLD[staged.table].declared if staged.table in WORLD else None
        if declared is not None and staged.provider_id != self.log.require_lineage(
            "provider", declared.source
        ):
            raise DataError(
                f"{staged.table} is declared to come from {declared.source}; stage its rows with"
                " that provider's lineage",
                code="data_layer.admission_lineage_invalid",
            )
        staged_lineages = [
            (column, family)
            for column, family in LINEAGES.items()
            if column in columns and column != "provider_id"
        ]
        if staged_lineages:
            projection = ", ".join(f"list(DISTINCT {column})" for column, _ in staged_lineages)
            lists = storage.first(self.lake.execute(f"SELECT {projection} FROM {source}"))
            for (_, family), values in zip(staged_lineages, lists, strict=True):
                named.update((family, value) for value in values or ())
        if named:
            missing_lineage = self.log.read(
                """WITH requested AS (
                    SELECT key AS position, json_extract(value, '$[0]') AS family,
                           json_extract(value, '$[1]') AS definition_id
                    FROM json_each(?)
                )
                SELECT r.family, r.definition_id
                FROM requested r
                WHERE NOT EXISTS (
                    SELECT 1 FROM definition_lineage d
                    WHERE d.family = r.family AND d.definition_id = r.definition_id
                )
                ORDER BY r.position LIMIT 1""",
                (json.dumps(sorted(named)),),
            )
            if missing_lineage:
                family, value = missing_lineage[0]
                raise DataError(
                    f"no {family} lineage has the id {value}; register the {family}, then commit",
                    code="data_layer.lineage_unregistered",
                )
        if "market_id" in columns and staged.table != "market":
            missing = storage.first(
                self.lake.execute(
                    f"SELECT n.market_id FROM {source} n ANTI JOIN"
                    " lake.world.market m USING (market_id) LIMIT 1"
                )
            )
            if missing:
                raise DataError(
                    f"market {missing[0]} is not registered; admit its market record first",
                    code="data_layer.market_unregistered",
                )

        return columns

    def _lag(self, name: str, version: int) -> tuple[int, str]:
        """The registered lag_rule version's lag and what it counts from (`lag_rule`)."""
        found = self.log.read(
            "SELECT spec FROM definition WHERE family = 'lag_rule' AND name = ? AND version = ?",
            (name, version),
        )
        return lag_rule(json.loads(found[0][0]) if found else {}, name, version)

    def _catalog_commit(
        self,
        staged: Staged,
        known: int,
        lag: tuple[int, str] | None,
        source: str,
        source_columns: set[str],
        capture_versions: Callable[[Any], None] | None = None,
    ) -> tuple[int, dict[str, int], int, bool]:
        """One snapshot: the supersession of each world version the rows replace, then the rows and
        the later writes of held values, carrying the event it owes; the rows admitted, those
        withheld from the current view, the rewrites and whether it retained a distinct
        nonwinning observation. A batch with no new version or rewrite takes no snapshot. Its
        rows are read from `source`, a relation; a KNOWN column dates each one (`_known`)."""
        table, admission = staged.table, staged.admission_id
        key = WORLD[table].key
        same = " AND ".join(f"t.{k} = n.{k}" for k in key)
        columns = source_columns - {KNOWN}
        carried = KNOWN if KNOWN in source_columns else ""
        target = f"lake.world.{table}"
        run = self.lake.execute
        rule = None if staged.lag is None or lag is None else (*staged.lag, *lag)
        declared = WORLD[table].declared
        known_rows = (
            self._known(table, source, columns, known, rule, carried)
            if declared is None
            else self._declared_rows(WORLD[table], declared, source, columns, known)
        )
        run(f"CREATE OR REPLACE TEMP TABLE admitting AS {known_rows}").complete()
        dropped: dict[str, int] = {}
        try:
            fates = dict(run("SELECT fate, count(*) FROM temp.admitting GROUP BY ALL").fetchall())
            left_out = DROPPED if declared is None else (*DROPPED, *declared.words())
            dropped = {fate: int(count) for fate, count in fates.items() if fate in left_out}
            rewritten = int(fates.get(REWRITTEN, 0))
            excluded = ", ".join(("fate", "_held", *([carried] if carried else [])))
            rows = f"SELECT * EXCLUDE ({excluded}) FROM temp.admitting WHERE fate = 'admit'"
            parts, count = self._parts(table, rows) if "admit" in fates else ([], 0)
            if count or staged.lag is not None:
                self._in_order(table, target, same, staged.lag)
            retained = declared is None and bool(dropped)
            retained = retained and self._retain_observations(table, excluded)
            if not count and not rewritten and not retained:
                if dropped:
                    self._judged(staged, known, dropped)
            else:
                owed = self._owed(staged, known, parts, count, dropped, rewritten)
                self._write(admission, ((table, rows),), owed, retain=retained)
            if capture_versions is not None:
                versions = self._admitted_versions(table, dropped=bool(dropped))
                self.after_commit(lambda: capture_versions(versions))
        finally:
            run("DROP TABLE IF EXISTS temp.admitting").complete()
            if dropped:
                run("DROP TABLE IF EXISTS temp.retaining_observations").complete()
        return count, dropped, rewritten, retained

    def _admitted_versions(self, table: str, *, dropped: bool) -> Any:
        """Resolve winning, shared and retained bodies to immutable catalog version IDs."""
        # A symbol's key names no listing; its listing places the version in a workspace.
        named = (*WORLD[table].key, *(("listing_id",) if table == "provider_symbol" else ()))
        key = ", ".join(f"n.{name}" for name in named)
        older = "NULL"
        if dropped:
            values = self._catalog_columns(f"lake.world.{table}", ADMITTED)
            equal = " AND ".join(f"v.{name} IS NOT DISTINCT FROM n.{name}" for name in values)
            older = (
                f"(SELECT v.version_id FROM lake.world.{table} v WHERE {equal}"
                " ORDER BY v.known_asof, v.version_id LIMIT 1)"
            )
        selected = " WHERE NOT n._opening" if table == "provider_symbol" else ""
        return self.lake.sql(
            f"SELECT {key}, CASE WHEN n.fate = 'admit' THEN n.version_id"
            f" WHEN n.fate IN ('older', 'equal_time') THEN {older}"
            f" ELSE n._held END AS version_id FROM temp.admitting n{selected}"
            " ORDER BY ALL"
        ).to_arrow_table()

    def _retain_observations(self, table: str, excluded: str) -> bool:
        """Keep each distinct nonwinning observation exactly once, including its source stamp."""
        target = f"lake.world.{table}"
        values = self._catalog_columns(target, ADMITTED)
        equal = " AND ".join(f"v.{name} IS NOT DISTINCT FROM n.{name}" for name in values)
        run = self.lake.execute
        run(
            f"CREATE TEMP TABLE retaining_observations AS SELECT n.* EXCLUDE ({excluded}, _opening)"
            " FROM temp.admitting n WHERE n.fate IN ('older', 'equal_time')"
            f" AND NOT EXISTS (SELECT 1 FROM {target} v WHERE {equal})"
        ).complete()
        return storage.first(run("SELECT 1 FROM temp.retaining_observations LIMIT 1")) is not None

    def _catalog_results(
        self,
        staged: Staged | StagedSet,
        tables: tuple[Staged, ...],
        known: int,
        ordered_sources: Mapping[str, str] | None = None,
    ) -> int:
        """Write every nonempty table in one snapshot; `_write` checks the named results keys."""
        writes = []
        receipt_inputs = {}
        for batch in tables:
            if not batch.row_count:
                continue
            relation = (
                _staged_rows(self.root, batch)
                if ordered_sources is None
                else ordered_sources[batch.table]
            )
            writes.append((batch.table, f"SELECT * FROM {relation}"))
            if batch.table in RESULT_RECEIPT_TABLES:
                receipt_inputs[batch.table] = (relation, batch.value_schema)
        count = sum(batch.row_count for batch in tables)
        if count:
            owed = self._owed(staged, known, None, count, {}, 0)
            artifacts = (
                {batch.table: batch.artifacts for batch in tables}
                if ordered_sources is not None
                else None
            )
            self._write(
                staged.admission_id,
                writes,
                owed,
                ordered_artifacts=artifacts,
                receipt_inputs=receipt_inputs,
            )
        return count

    def _write(
        self,
        admission: str,
        writes: Collection[tuple[str, str]],
        owed: dict[str, Any],
        *,
        retain: bool = False,
        ordered_artifacts: Mapping[str, tuple[str, ...]] | None = None,
        receipt_inputs: Mapping[str, tuple[str, Any]] | None = None,
    ) -> None:
        """Put the owed event and every table's writes in the same catalog transaction. A results
        table's keys are checked inside it, so the checks and the writes read one catalog state."""
        block = self._block
        if block is not None:  # the block's transaction, which its end commits or rolls back
            block.writing = True
            self._statements(admission, writes, retain=retain, ordered_artifacts=ordered_artifacts)
            if receipt_inputs:
                write_result_receipts(
                    self.lake, self.root, receipt_inputs, block.result_tables, block.result_files
                )
            block.writing = False
            block.owed.append(owed)
            return
        run = self.lake.execute
        with storage.transaction(self.lake, begin="BEGIN"):
            tables: dict[str, Any] = {}
            files: dict[str, Any] = {}
            if receipt_inputs:
                self._statements(
                    admission, writes, retain=retain, ordered_artifacts=ordered_artifacts
                )
                write_result_receipts(self.lake, self.root, receipt_inputs, tables, files)
            info = _commit_info([owed], tables, files)
            run(
                "CALL lake.set_commit_message('host', 'admission', extra_info => ?)",
                (canonical(info).decode(),),
            ).complete()
            if not receipt_inputs:
                self._statements(
                    admission, writes, retain=retain, ordered_artifacts=ordered_artifacts
                )

    def _statements(
        self,
        admission: str,
        writes: Collection[tuple[str, str]],
        *,
        retain: bool,
        ordered_artifacts: Mapping[str, tuple[str, ...]] | None,
    ) -> None:
        """One admission's supersessions and inserts, in its writes' order, in the open
        transaction."""
        run = self.lake.execute
        for table, rows in writes:
            if table in WORLD:
                target = f"lake.world.{table}"
                self._supersede(table, rows, admission)
                rows = f"SELECT * EXCLUDE (_opening), '{admission}' AS admission_id FROM ({rows})"
            else:
                target = f"lake.results.{table}"
                same = " AND ".join(f"t.{k} = n.{k}" for k in RESULTS_KEYS[table])
                artifacts = () if ordered_artifacts is None else ordered_artifacts[table]
                if artifacts:
                    # Bound keys let DuckLake prune files before the exact key comparison.
                    names = ", ".join("?" * len(artifacts))
                    same = f"t.artifact_id IN ({names}) AND {same}"
                if storage.first(
                    run(f"SELECT 1 FROM {target} t, ({rows}) n WHERE {same} LIMIT 1", artifacts)
                ):
                    raise DataError(
                        f"{table} already holds rows of these keys; an artifact's rows are"
                        " admitted once",
                        code="data_layer.result_key_present",
                    )
            order = ", ".join(WORLD[table].key if table in WORLD else RESULTS_KEYS[table])
            ordering = "" if ordered_artifacts is not None else f" ORDER BY {order}"
            run(f"INSERT INTO {target} BY NAME {rows}{ordering}").complete()
            if self._block is not None:  # a lookup this table feeds is read again when next used
                self._block.lookups -= {name for name, held in LOOKUPS.items() if held[0] == table}
            if retain:
                run(
                    f"INSERT INTO {target} BY NAME SELECT *, '{admission}' AS admission_id"
                    f" FROM temp.retaining_observations ORDER BY {order}"
                ).complete()
                run(
                    f"INSERT INTO lake.world.superseded SELECT {self._id(table)},"
                    f" version_id, {NEVER_CURRENT}, '{admission}' FROM temp.retaining_observations"
                ).complete()

    def _supersede(self, table: str, rows: str, admission: str) -> None:
        """Record the world versions this batch replaces and later writes of held values. A version
        it replaces is its key's newest, which the judging joined as `_held` (`_known`): world
        holds one unreplaced version per key, and nothing replaced it since in this transaction."""
        run = self.lake.execute
        table_id, key = self._id(table), WORLD[table].key
        pair = " AND ".join(f"o.{k} = c.{k}" for k in key)
        run(  # once, by its earliest replacement: an interval's pair replaces it once
            f"INSERT INTO lake.world.superseded SELECT {table_id}, _held, min(known_asof),"
            f" '{admission}' FROM temp.admitting WHERE fate = 'admit' AND _held IS NOT NULL"
            " GROUP BY _held"
        ).complete()
        run(
            f"INSERT INTO lake.world.superseded SELECT {table_id}, o.version_id,"
            f" c.known_asof, '{admission}' FROM ({rows}) o, ({rows}) c"
            f" WHERE {pair} AND o._opening AND NOT c._opening"
        ).complete()
        if WORLD[table].timed:
            run(
                f"INSERT INTO lake.world.rewritten SELECT {table_id}, _held,"
                f" {OBSERVED}, '{admission}' FROM temp.admitting"
                f" WHERE fate = '{REWRITTEN}'"
            ).complete()

    def _in_order(self, table: str, target: str, same: str, lag: tuple[str, int] | None) -> None:
        """Refuse rows known before a version of their key already admitted: a key's versions
        are admitted in their known_asof order, so each supersedes the one before it. Refuse a
        legacy batch any of whose keys world holds under another lag rule or version: those
        rows' known_asof was derived by it, and an upgrade step re-derives them first."""
        moved = "0"
        if lag is not None:
            moved = (
                "count(*) FILTER (WHERE t.lag_rule_version IS NOT NULL AND (t.lag_rule"
                " IS DISTINCT FROM n.lag_rule OR t.lag_rule_version IS DISTINCT FROM"
                " n.lag_rule_version))"
            )
        counted = (
            "SELECT count(*) FILTER (WHERE n.fate = 'admit' AND n.known_asof < t.known_asof),"
            f" {moved} FROM {target} t, temp.admitting n WHERE {same}"
        )
        late, other = storage.first(self.lake.execute(counted))
        if late or other:
            # A version that never wins, retained or carried, orders nothing. Leaving it out
            # only lowers both counts, so the read of every held supersession, the read's
            # largest cost, is paid only when a count would refuse.
            late, other = storage.first(
                self.lake.execute(
                    f"{counted} AND NOT EXISTS (SELECT 1 FROM lake.world.superseded s"
                    f" WHERE s.table_id = {self._id(table)}"
                    f" AND s.superseded_asof = {NEVER_CURRENT} AND s.version_id = t.version_id)"
                )
            )
        if other:
            raise DataError(
                f"{other} {table} rows' keys are held under another lag rule or version than"
                f" {lag}; re-derive the held rows under it first, or admit under theirs",
                code="data_layer.lag_rule_version_moved",
            )
        if late:
            raise DataError(
                f"{late} {table} rows would be known before a version of their key already"
                " admitted; admit a key's versions in their known_asof order",
                code="data_layer.admission_out_of_order",
            )

    def _judged(self, staged: Staged, known: int, dropped: dict[str, int]) -> None:
        """Record an admission whose every changed row was dropped, with each drop's count, once:
        a retried commit of it finds its event. Its event names the snapshot it was judged against:
        the newest committed one, recorded now and durably, before its staging goes, or, judged
        against a block's own writes, the block's, whose commit carries the event in its order
        (`admitting`). A retry whose first attempt kept a nonwinning row finds that attempt's
        event once the catalog's owed events are repaired."""
        if self._block is None:
            repair(self.log, self.lake, self._repaired)
        if self.log.read(
            "SELECT 1 FROM event WHERE type = 'admission.committed' AND subject_id = ?",
            (staged.admission_id,),
        ):
            return
        owed = self._owed(staged, known, [], 0, dropped, 0)
        if self._block is not None and self._block.owed:
            self._block.owed.append(owed)
            return
        self.log.append(_as_appended(owed, self.newest_snapshot()), durable=True)

    def _known(
        self,
        table: str,
        source: str,
        columns: set[str],
        known: int,
        rule: tuple[str, int, int, str] | None,
        carry: str = "",
    ) -> str:
        """Every staged row (with its `carry` column, if named), conformed to its table's catalog
        types, with its version_id (a UUIDv7
        the engine mints), its known_at, its known_asof and its fate, as a query: `admit`, `same`
        (its content equals its key's newest version's, column by column, so however a writer
        stages one fact it is one version), `held_opening` (the open version of an interval world
        already holds), or a DROPPED reason. A row may carry `retracted` to withdraw its key's
        fact; a column it leaves out is null, and `retracted` false.

        `known` is the commit's clock, or, where `carry` is KNOWN, each row's own observed time,
        which then stands for it in every rule below. An observed row's times are both `known`.
        A session's recorded source observation takes
        precedence; a first version generated by a named, versioned calendar rule is reference
        data known before every cutoff, with no invented observation time. A later correction
        has its recorded observation time or this admission's clock.
        A legacy row, staged under a lag `rule` (its
        name, version, seconds and what they count from), names the rule and version; its known_at
        is empty and its known_asof is its publication time, or its lag after the close of its
        market's first session on or after its valid date, or after its valid date's start (UTC)
        under a rule that counts from it, the date its source recorded it observed as of, and no
        later than this admission; the market is the row's own listing's, known only while that
        listing has had one market.
        A row of a table no market closes for (a document) is known its lag after its
        own valid time, its availability. A legacy row of a key world already holds is a change
        observed now: known no earlier than its admission or the version it replaces, so no read
        before then sees it; but a legacy document over a legacy version (its known_at empty) is
        another 0.2.7 fact with its own availability, known then, never before the version it
        replaces. A legacy interval with an end, for a key world does not hold yet, is
        written as its two versions: the open one known from its start, the closing one from its
        end; a delisted provider mapping's opening state is ACTIVE. In a timed table, a held
        key is superseded only by a row its source wrote after the newest version's value was
        last written (its ordering time, `newest`), and a later write
        of that same value is REWRITTEN."""
        at = f"make_timestamptz({f'n.{carry}' if carry == KNOWN else known}::BIGINT)"
        key = WORLD[table].key
        declared = self._declared(table, columns)
        conformed = ", ".join(
            f"CAST({name} AS {kind}) AS {name}"
            if name in columns
            else f"{'false' if name == 'retracted' else 'NULL'}::{kind} AS {name}"
            for name, kind in declared.items()
        )
        carried = f", {carry}" if carry else ""
        rows = f"SELECT {conformed}{carried}, false AS _opening FROM {source}"
        interval = WORLD[table].valid if rule is not None else ()
        if len(interval) == 2 and interval[0] in columns:  # an interval's open version, beside
            end = interval[0]  # its closing one
            opening = f"NULL::{declared[end]} AS {end}, true AS _opening"
            if table == "provider_symbol" and "lifecycle_state" in columns:
                opening += (
                    ", CASE WHEN lifecycle_state = 'DELISTED' THEN 'ACTIVE'"
                    " ELSE lifecycle_state END AS lifecycle_state"
                )
            rows = (
                f"SELECT * FROM ({rows}) UNION ALL SELECT * REPLACE ({opening})"
                f" FROM ({rows}) WHERE {end} IS NOT NULL"
            )
        held = f" LEFT JOIN {newest(table)} p ON " + " AND ".join(f"p.{k} = n.{k}" for k in key)
        timed = WORLD[table].timed
        written = f"n.{OBSERVED}"
        value = " AND ".join(
            f"p.{name} IS NOT DISTINCT FROM n.{name}"
            for name in declared
            if name not in key and name not in SOURCE
        )
        fate = "CASE"
        if timed:
            fate += f" WHEN {value} AND {written} > p.ordered_at THEN '{REWRITTEN}'"
        fate += (
            f" WHEN {value} THEN 'same'"
            " WHEN n._opening AND p.version_id IS NOT NULL THEN 'held_opening'"
        )
        if timed:
            fate += (
                f" WHEN {written} < p.ordered_at THEN 'older'"
                f" WHEN {written} = p.ordered_at THEN 'equal_time'"
            )
        fate += " ELSE 'admit' END AS fate, p.version_id AS _held, uuidv7() AS version_id"
        if rule is None:
            if table == "session":
                observed = f"coalesce(n.source_observed_at, {at})"
                reference = (
                    "p.version_id IS NULL AND n.source_observed_at IS NULL"
                    " AND n.calendar_origin IS NOT NULL AND n.calendar_version IS NOT NULL"
                )
                return (
                    f"SELECT n.*, CASE WHEN {reference} THEN NULL::TIMESTAMPTZ ELSE {observed}"
                    f" END AS known_at, CASE WHEN {reference} THEN '-infinity'::TIMESTAMPTZ"
                    f" ELSE {observed} END AS known_asof, {fate} FROM ({rows}) n{held}"
                )
            return f"SELECT n.*, {at} AS known_at, {at} AS known_asof, {fate} FROM ({rows}) n{held}"
        valid = ", ".join(f"n.{c}" for c in WORLD[table].valid if c in columns)
        name, version, lag, start = rule
        quoted = name.replace("'", "''")
        named = f"'{quoted}' AS lag_rule, {version}::INTEGER AS lag_rule_version"
        if not WORLD[table].marketed:
            derived = f"coalesce({valid}) + to_seconds({lag})"
            asof = (  # over a legacy version, a 0.2.7 fact with its own availability as well
                f"CASE WHEN p.version_id IS NULL THEN {derived}"
                f" WHEN p.known_at IS NULL THEN greatest({derived}, p.known_asof)"
                f" ELSE greatest({derived}, {at}, p.known_asof) END"
            )
            return (
                f"SELECT n.*, NULL::TIMESTAMPTZ AS known_at, {asof} AS known_asof, {fate},"
                f" {named} FROM ({rows}) n{held}"
            )
        derived = f"a.close_utc + to_seconds({lag})"
        if start == "valid":  # observed by its admission at the latest, never at a future date
            derived = (
                f"least(make_timestamptz(epoch_us(CAST(coalesce({valid}) AS TIMESTAMP)))"
                f" + to_seconds({lag}), {at})"
            )
        if "published_at" in columns:
            derived = f"coalesce(n.published_at, {derived})"
        market, joined = "n.market_id", ""
        if table != "listing":
            market = "l.market_id"
            joined = f" LEFT JOIN {self._lookup('listing_market')} l ON l.listing_id = n.listing_id"
        asof = (
            f"CASE WHEN p.version_id IS NULL THEN {derived}"
            f" ELSE greatest({derived}, {at}, p.known_asof) END"
        )
        return (
            f"SELECT n.*, NULL::TIMESTAMPTZ AS known_at, {asof} AS known_asof, {fate},"
            f" {named} FROM ({rows}) n{joined} ASOF LEFT JOIN {self._lookup('session_current')} a"
            f" ON a.market_id = {market} AND coalesce({valid}) <= a.session_date{held}"
        )

    def _declared_rows(
        self, table: WorldTable, declared: Declared, source: str, columns: set[str], known: int
    ) -> str:
        """`_known` for a declared table, which may bring several values of a key at once: each
        row in its key's declared order, judged against the version before it, held or brought.

        A row its file's checks refuse has the check's word as its fate. One the held versions
        say already in its place is `same`, one older than the version held is `older`, and one
        as old with another value `equal_time`; none of these is written. The first version of a
        key, and each later one whose own day is later than its predecessor's, is known from that
        day and its lag. A value that changes with no later day of its own was not known before
        this admission, and is known from it."""
        name, order = table.name, declared.judged_by
        at = f"make_timestamptz({known}::BIGINT)"
        lag = f"to_seconds({declared.lag_seconds})"
        since, joined = f"CAST(b.{declared.known} AS TIMESTAMPTZ) + {lag}", ""
        if declared.market_close:
            markets, sessions = self._lookup("listing_market"), self._lookup("session_current")
            joined = first_close("b", f"b.{declared.known}", markets=markets, sessions=sessions)
            # where the listing has no market here yet, its admission is the moment it was known by
            since = f"coalesce(a.close_utc + {lag}, {at})"
        if self.known[name].version > declared.version:
            raise DataError(
                f"{name} was widened by a newer version of the product, which alone may add rows"
                " to it; its rows stay readable here. Admit them with that version",
                code="data_layer.table_of_newer_version",
            )
        kinds = self._declared(name, columns)
        conformed = ", ".join(
            f"CAST({column} AS {kind}) AS {column}"
            if column in columns
            else f"{'false' if column == 'retracted' else 'NULL'}::{kind} AS {column}"
            for column, kind in kinds.items()
        )
        refused = "".join(
            f" WHEN ({check}) IS NOT TRUE THEN '{word}'" for word, check in declared.words().items()
        )
        facts = [
            column
            for column in kinds
            if column not in table.key
            and (column == "retracted" or declared.columns[column].compared)
        ]
        said = ", ".join(facts)
        keys = ", ".join(table.key)
        same_key = " AND ".join(f"n.{column} = h.{column}" for column in table.key)
        current = newest(name, self._id(name))
        return f"""
            WITH brought AS (
                SELECT b.*, {since} AS _from
                FROM (SELECT *, row({said}) AS _said, CASE{refused} END AS _refused
                      FROM (SELECT {conformed} FROM {source})) b{joined}
            ), placed AS (
                SELECT n.*, h._said IS NOT DISTINCT FROM n._said AND h.version_id IS NOT NULL
                       AS _held_there
                FROM brought n ASOF LEFT JOIN (
                    SELECT {keys}, {order}, version_id, row({said}) AS _said
                    FROM lake.world.{name} SEMI JOIN brought USING ({keys})
                ) h ON {same_key} AND n.{order} >= h.{order}
            ), judged AS (
                SELECT n.*, h.version_id AS _newest, h.known_asof AS _since,
                       CASE WHEN n._refused IS NOT NULL THEN n._refused
                            WHEN h.version_id IS NULL OR n.{order} > h.{order} THEN 'admit'
                            WHEN n._held_there THEN 'same'
                            WHEN n.{order} = h.{order} THEN 'equal_time' ELSE 'older' END AS _fate,
                       row({", ".join(f"h.{column}" for column in facts)}) AS _newest_said
                FROM placed n LEFT JOIN {current} h ON {same_key}
            ), told AS (
                SELECT *, CASE WHEN _fate = 'admit' AND _said IS NOT DISTINCT FROM CASE
                    WHEN row_number() OVER line > 1 THEN lag(_said) OVER line
                    WHEN _newest IS NOT NULL THEN _newest_said END THEN 'same' ELSE _fate END
                    AS fate, uuidv7() AS version_id
                FROM judged WINDOW line AS (PARTITION BY {keys}, _fate ORDER BY {order})
            ), dated AS MATERIALIZED (
                SELECT *, _from > coalesce(greatest(_since, max(_from) OVER (
                    PARTITION BY {keys}, fate ORDER BY {order}
                    ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING
                )), '-infinity'::TIMESTAMPTZ) AS _later
                FROM told
            )
            SELECT {", ".join(kinds)}, version_id, {at} AS known_at,
                   CASE WHEN _from IS NULL THEN NULL WHEN bool_and(_later) OVER so_far THEN _from
                        ELSE greatest({at}, _since, max(_from) OVER so_far) END AS known_asof,
                   coalesce(lag(version_id) OVER line, _newest) AS _held, fate, false AS _opening
            FROM dated WINDOW line AS (PARTITION BY {keys}, fate ORDER BY {order}),
                 so_far AS (PARTITION BY {keys}, fate ORDER BY {order}
                            ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)
        """

    def _lookup(self, name: str) -> str:
        """A world lookup the legacy judging reads (`LOOKUPS`), as a relation: inside an admitting
        block, a temp table read once and again only after the block writes its source table;
        outside one, the query itself, since a lone admission reads it once anyway."""
        _, query, hold, _ = LOOKUPS[name]
        block = self._block
        if block is None:
            return f"({query})"
        if name not in block.lookups:
            self.lake.execute(hold + query).complete()
            block.lookups.add(name)
            block.made.add(name)
        return f"temp.{name}"

    def _catalog_columns(self, target: str, omit: tuple[str, ...] = ()) -> dict[str, str]:
        """The attached table's committed columns until the writer changes its catalog."""
        key = (target, omit)
        declared = self._columns.get(key)
        if declared is None:
            (described,) = storage.first(
                self.lake.execute(
                    f"SELECT map(list(column_name), list(column_type)) FROM (DESCRIBE {target})"
                )
            )
            declared = {name: kind for name, kind in described.items() if name not in omit}
            self._columns[key] = declared
        return declared

    def _declared(self, table: str, columns: set[str]) -> dict[str, str]:
        """Read a world table's content and SOURCE columns and refuse unknown input columns."""
        declared = self._catalog_columns(f"lake.world.{table}", ADMITTED)
        foreign = sorted(columns - set(declared))
        if foreign:
            raise DataError(
                f"{table} holds no column {', '.join(foreign)}; send only its own"
                f" ({', '.join(declared)})",
                code="data_layer.admission_column_foreign",
            )
        return declared

    def _parts(self, table: str, rows: str) -> tuple[list[dict[str, Any]], int]:
        """Each part the rows fall in, with the range of their known_asof there, and how many rows
        there are; refused by name when a row found no session to count its lag from."""
        column = WORLD[table].part
        part = f"CAST(year(CAST({column} AS DATE)) AS VARCHAR)" if column else "'all'"
        clock = "epoch_us(known_asof)"
        if table == "session":
            clock = (
                "CASE WHEN known_asof = '-infinity'::TIMESTAMPTZ THEN -9223372036854775808"
                " ELSE epoch_us(known_asof) END"
            )
        found = self.lake.execute(
            f"SELECT {part} AS part, min({clock}), max({clock}),"
            f" count(known_asof), count(*) FROM ({rows})"
            " GROUP BY ALL HAVING count(*) > 0 ORDER BY part"
        ).fetchall()
        count = sum(row[4] for row in found)
        unknown = count - sum(row[3] for row in found)
        if unknown:
            raise DataError(
                f"{unknown} {table} rows have no session close to count from: their listing"
                " is not in world.listing, or has had more than one market so its market then is"
                " unknown, or that market has no session on or after their valid date",
                code="data_layer.legacy_anchor_missing",
            )
        parts = [
            {"part": p, "min_known_asof_us": lo, "max_known_asof_us": hi} for p, lo, hi, *_ in found
        ]
        return parts, count

    def _owed(
        self,
        staged: Staged | StagedSet,
        known: int,
        parts: list[dict[str, Any]] | None,
        count: int,
        dropped: dict[str, int],
        rewritten: int,
    ) -> dict[str, Any]:
        """The `admission.committed` event the catalog commit carries, for the `count` rows it
        admits, those it `dropped` and the `rewritten` writes it records; a world admission that
        admits no row touches no part."""
        whole = [{"part": "all", "min_known_asof_us": known, "max_known_asof_us": known}]
        attrs: dict[str, Any] = {
            "row_count": count,
            "known_us": known,
            "parts": whole if parts is None else parts,
        }
        if isinstance(staged, StagedSet):
            attrs |= {
                "provider_id": None,
                "dataset": "results",
                "tables": {batch.table: batch.row_count for batch in staged.tables},
            }
            artifacts = sorted(
                {artifact for batch in staged.tables for artifact in batch.artifacts}
            )
        else:
            attrs |= {"provider_id": staged.provider_id, "dataset": staged.table}
            if staged.lag is not None:
                attrs |= {"lag_rule": staged.lag[0], "lag_rule_version": staged.lag[1]}
            artifacts = list(staged.artifacts)
        if artifacts:
            attrs["artifact_ids"] = artifacts
        if dropped:
            attrs["dropped"] = dropped
        if rewritten:
            attrs[REWRITTEN] = rewritten
        return dict(
            envelope(
                "admission.committed",
                ("admission", staged.admission_id),
                attrs,
                actor=("host", "store"),
                node="store",
                occurred_us=known,
            )
        )


def _commit_info(
    events: Sequence[dict[str, Any]],
    tables: Mapping[str, Any],
    files: Mapping[str, Any],
) -> dict[str, Any]:
    info: dict[str, Any] = {"version": OWED_EVENTS_VERSION, "events": events}
    if tables:
        info[RESULT_RECEIPTS] = {
            "version": RESULT_RECEIPT_VERSION,
            "tables": tables,
            "files": files,
        }
    return info


def _staged_rows(root: Path, staged: Staged) -> str:
    """The relation of a staged admission's rows: its Parquet file under staging."""
    parquet = root / "staging" / staged.admission_id / f"{staged.table}.parquet"
    return f"read_parquet('{sql_path(parquet)}')"


@contextmanager
def stage(
    root: Path,
    table: str | Mapping[str, Any],
    provider_id: str | None = None,
    rows: Any = None,
    *,
    lag: tuple[str, int] | None = None,
    floor_bytes: int = FREE_FLOOR_BYTES,
) -> Iterator[Staged | StagedSet]:
    """Write one admission's rows, an Arrow table or record batch reader, under staging as they
    came, in Arrow from the caller to the Parquet; the commit request it yields
    is all the writer needs. `provider_id` is a world table's provider lineage in the log, and None
    for a results table, whose rows' artifact_id is their lineage. A mapping of results table names
    to Arrow rows stages them together, with no provider or lag. Its producer holds
    the admission's lock until the block ends, so a Host that starts meanwhile leaves it: commit
    it inside the block. A legacy batch, rows 0.2.7 kept with no knowledge time, names its
    source's lag rule as `lag=(name, version)`. Refused by name below the free-space floor, and
    as `admissible` refuses.
    """
    short = free_floor_shortfall(root, floor_bytes)
    if short:
        raise DataError(
            f"the data root's disk is {short} bytes below its {floor_bytes}-byte free-space floor,"
            " kept for the log, its repair and cleanup; free space on that disk first",
            code="data_layer.below_free_floor",
        )
    admission = uuid7()  # first: the rows and the staging folder carry it
    if isinstance(table, str):
        sources = ((table, rows),)
    else:
        if not table or provider_id is not None or rows is not None or lag is not None:
            raise TypeError("Stage a results set with a nonempty mapping of table names to rows.")
        sources = tuple(table.items())
    import pyarrow as pa  # lazy: the optional data extra, as DuckDB
    import pyarrow.parquet as pq  # lazy: optional data extra

    prepared = [
        (
            name,
            _BatchAdmission(name, provider_id, source, lag is not None)
            if isinstance(source, pa.RecordBatchReader)
            else admissible(name, provider_id, source, legacy=lag is not None),
        )
        for name, source in sources
    ]

    lock = root / "staging" / f"{admission}.lock"
    held = storage.hold(lock)  # before the folder, so no start sees the folder unheld
    if held is None:
        raise DataError(
            "a starting Host collected this admission's staging before its producer held it;"
            " stage the rows again",
            code="data_layer.staging_taken",
        )
    try:
        folder = root / "staging" / admission
        folder.mkdir()
        try:
            tables = []
            for name, data in prepared:
                path = folder / f"{name}.parquet"
                if isinstance(data, _BatchAdmission):
                    # The writer checks and consumes all staged rows.
                    with pq.ParquetWriter(
                        path, data.schema, write_statistics=False, use_dictionary=list(data.key)
                    ) as writer:
                        for batch in data.read():
                            writer.write_batch(batch)
                    keys = data.checked_keys()
                    count = data.count
                else:
                    pq.write_table(data, path)
                    keys, count = data, data.num_rows
                artifacts = _result_artifacts(keys) if name in RESULTS_KEYS else ()
                value_schema = None
                if name in RESULT_VALUE_ORDER and len(artifacts) == 1:
                    value_schema = data.schema.remove(data.schema.get_field_index("artifact_id"))
                tables.append(
                    Staged(admission, name, provider_id, count, lag, artifacts, value_schema)
                )
        except BaseException as error:
            try:
                for name, _ in prepared:
                    (folder / f"{name}.parquet").unlink(missing_ok=True)
                folder.rmdir()
            except OSError as cleanup:
                error.add_note(f"Removing the partial staging folder {folder}: {cleanup}")
            raise
        yield tables[0] if len(tables) == 1 else StagedSet(admission, tuple(tables))
    finally:
        storage.drop(held, lock)


def _result_artifacts(rows: Any) -> tuple[str, ...]:
    return tuple(sorted(rows.column("artifact_id").unique().to_pylist()))


def lag_rule(spec: Mapping[str, Any], name: str, version: int) -> tuple[int, str]:
    """A lag_rule version's spec read: the lag it adds, in seconds, and what it counts from: a
    session's `close` (the default), or the start of the row's `valid` date (UTC); refused by name
    when it names neither or no whole lag of 0 or more."""
    seconds, start = spec.get("lag_seconds"), spec.get("from", "close")
    if type(seconds) is not int or seconds < 0 or start not in ("close", "valid"):
        raise DataError(
            f"lag_rule {name} v{version} is not registered with whole lag_seconds of 0 or"
            " more from a close or a valid date; register the rule, then commit the batch",
            code="data_layer.lag_rule_unknown",
        )
    return seconds, start


def refuse_conflict(lake: Any, carried: Mapping[str, tuple[str, Iterable[str]]]) -> None:
    """Refuse by name carried rows of world tables, each table's relation and columns, when the
    catalog of `lake` holds one of their versions with another value in a column."""
    if not carried:
        return
    differs = " UNION ALL ".join(
        f"SELECT '{table}' AS world_table FROM lake.world.{table} h JOIN ({rows}) c"
        " ON h.version_id = c.version_id WHERE NOT ("
        + " AND ".join(f"h.{name} IS NOT DISTINCT FROM c.{name}" for name in columns)
        + ")"
        for table, (rows, columns) in carried.items()
    )
    (found,) = storage.first(lake.execute(f"SELECT min(world_table) FROM ({differs})"))
    if found is not None:
        raise DataError(
            f"this catalog holds a carried {found} version with other content; nothing was carried",
            code="data_layer.carried_version_conflict",
        )


def newest(table: str, table_id: str | None = None) -> str:
    """Each key's newest version in a world table, every column, as a subquery, the table named by
    the session's macro or by its own quoted id. A timed table's
    also carries `ordered_at`: its value's last write by its source, the later of the version's own
    and each world.rewritten write of it, -infinity when there is none, so a row with a source time
    orders after a version without one."""
    table_id = table_id or f"world_table_id('{table}')"
    current = (
        f"SELECT x.* FROM lake.world.{table} x WHERE NOT EXISTS (SELECT 1 FROM"
        f" lake.world.superseded s WHERE s.table_id = {table_id}"
        " AND s.version_id = x.version_id)"
    )
    if not WORLD[table].timed:
        return f"({current})"
    return (
        f"(SELECT c.*, coalesce(greatest(c.{OBSERVED}, w.latest), '-infinity'::TIMESTAMPTZ)"
        f" AS ordered_at FROM ({current}) c LEFT JOIN (SELECT version_id, max({OBSERVED})"
        f" AS latest FROM lake.world.rewritten WHERE table_id = {table_id} GROUP BY ALL) w"
        " ON w.version_id = c.version_id)"
    )


def _numbered(what: str, rows: Sequence[tuple[Any, int | None]]) -> Any:
    """A `name` and a number a row."""
    import pyarrow as pa  # lazy: the optional data extra, as DuckDB

    names, numbers = zip(*rows, strict=True) if rows else ((), ())
    return pa.table({"name": pa.array(names, pa.string()), what: pa.array(numbers, pa.int64())})


def _placed(held: Sequence[tuple[str, str, int | None]]) -> list[tuple[str, int | None]]:
    """The workspace of each input with the input's place among them; none for one undated."""
    return [(whose, None if at is None else n) for n, (whose, _, at) in enumerate(held)]


_VALUES: Final = "EXCLUDE (build, replaced_by)"
"""Of an arriving row's columns, those of its value."""


def _chosen(rows: str, workspace: str) -> str:
    """The choices of `workspace` in `rows`, a relation of a recipe's keys, digests and builds."""
    return (
        f"SELECT '{workspace}' AS workspace_id, recipe_key, listing_id, session_date, input_digest,"
        f" build, replaced_by FROM {rows}"
    )


def feature_table(feature_set_id: str) -> str:
    """A feature set's table in `derived`, named by its lineage's id and never its name, so a
    renamed feature set keeps every cached partition: feature_set_ and the id's hex digits."""
    return "feature_set_" + feature_set_id.removeprefix(BLAKE3_TAG).replace("-", "")


def admissible(table: str, provider_id: str | None, rows: Any, *, legacy: bool = False) -> Any:
    """The rows as one Arrow table, each with its provider's lineage where its table keys one, so
    a renamed provider moves no version.

    Refused by name: a table StorePort does not admit, a legacy batch for a table with no valid
    date to count a lag from, a timed row with no source time (OBSERVED), which could not be
    ordered against a held value, and two rows of one key, since DuckLake keeps no keys.
    """
    key = _admission_key(table, provider_id, legacy)
    data = _admission_batch(table, provider_id, rows, key)
    _check_repeated(table, data, key, provider_id)
    return data


def _admission_key(table: str, provider_id: str | None, legacy: bool) -> tuple[str, ...]:
    world = WORLD.get(table)
    key = RESULTS_KEYS.get(table) if world is None else world.key
    if key is None:
        raise DataError(
            f"{table} is not a table StorePort admits; it admits"
            f" {', '.join([*WORLD, *RESULTS_KEYS])}",
            code="data_layer.world_table_not_admitted",
        )
    if (provider_id is None) is (world is not None):
        raise DataError(
            f"a {table} admission names a provider lineage for a world table and none for a results"
            " table, whose rows' artifact_id is their lineage; stage it with"
            f" {'its provider' if world is not None else 'no provider'}",
            code="data_layer.admission_lineage_invalid",
        )
    if legacy and (world is None or not world.valid):
        raise DataError(
            f"{table} rows have no valid date a lag rule counts from; admit them as observed",
            code="data_layer.legacy_table_unanchored",
        )
    return key


def _admission_batch(table: str, provider_id: str | None, data: Any, key: tuple[str, ...]) -> Any:
    import pyarrow as pa  # lazy: the optional data extra, as DuckDB

    if (
        table in WORLD
        and WORLD[table].timed
        and (OBSERVED not in data.column_names or data.column(OBSERVED).null_count)
    ):
        raise DataError(
            f"{table} rows need {OBSERVED}, the source's own last write of the value: without"
            " it a row could supersede a value its source wrote later; send it in every row",
            code="data_layer.admission_source_time_missing",
        )
    if "provider_id" in key:
        lineage = pa.repeat(pa.scalar(provider_id, pa.string()), data.num_rows)
        at = data.schema.get_field_index("provider_id")
        data = (
            data.set_column(at, "provider_id", lineage)
            if at >= 0
            else data.append_column("provider_id", lineage)
        )
    return data


def _varying_key(key: tuple[str, ...]) -> tuple[str, ...]:
    """The provider is set on every row to the admission's one lineage."""
    return key[1:] if key[0] == "provider_id" else key


def _check_repeated(table: str, data: Any, key: tuple[str, ...], provider_id: str | None) -> None:
    varying = _varying_key(key)
    if table in WORLD and (declared := WORLD[table].declared) is not None:
        # several versions of a key, in their order, unless the key says the order itself
        key = varying = tuple(dict.fromkeys((*key, declared.judged_by)))
    repeated = _repeated(data, varying)
    if repeated is not None:
        values = (provider_id, *repeated) if varying is not key else repeated
        raise DataError(
            f"{table} {dict(zip(key, values, strict=True))} appears twice in one admission;"
            " send one version of a key",
            code="data_layer.admission_key_repeated",
        )


def _ordered_results(table: str, rows: Any) -> Any:
    """Order Arrow rows by their registered keys using the keys' numeric ranks."""
    import numpy as np  # lazy: the optional data extra, as Arrow

    key = _admission_key(table, None, False)
    data = _admission_batch(table, None, rows, key)
    keys = data.select(list(key))
    if table in {"risk_covariance_cell", "risk_covariance_order"} and _ordered_risk_keys(keys):
        return data
    numbers = _number_keys(keys, ascending=True)
    order = np.argsort(numbers)
    sorted_numbers = numbers[order]
    if (sorted_numbers[1:] == sorted_numbers[:-1]).any():
        _check_repeated(table, data, key, None)  # names the first repeat in input order
    return data.take(order)


def _ordered_risk_keys(keys: Any) -> bool:
    """Prove strict key order using sorted dictionaries and native coordinate indices."""
    import numpy as np  # lazy: the optional data extra, as Arrow
    import pyarrow as pa  # lazy: the optional data extra, as DuckDB
    import pyarrow.compute as pc  # lazy: the optional data extra, as DuckDB

    if keys.num_rows <= 1:
        return False
    equal = np.ones(keys.num_rows - 1, dtype=np.bool_)
    for column in keys.columns:
        if column.num_chunks != 1 or column.null_count:
            return False
        values = column.chunk(0)
        if pa.types.is_dictionary(values.type):
            names = values.dictionary
            if not pa.types.is_string(names.type) or names.null_count:
                return False
            if len(names) > 1:
                increasing = pc.less(names.slice(0, len(names) - 1), names.slice(1))
                if not np.all(increasing.to_numpy(zero_copy_only=False)):
                    return False
            values = values.indices
        elif not pa.types.is_integer(values.type):
            return False
        rank = values.to_numpy()
        if np.any(equal & (rank[1:] < rank[:-1])):
            return False
        equal &= rank[1:] == rank[:-1]
    return not bool(equal.any())


class _BatchAdmission:
    """Stream payloads while retaining only the keys needed for whole-admission validation."""

    def __init__(
        self,
        table: str,
        provider_id: str | None,
        rows: Any,
        legacy: bool,
        *,
        key: tuple[str, ...] | None = None,
    ) -> None:
        self.table, self.provider_id, self.rows = table, provider_id, rows
        self.key = key if key is not None else _admission_key(table, provider_id, legacy)
        empty = _admission_batch(table, provider_id, rows.schema.empty_table(), self.key)
        self.schema = empty.schema
        self.keys = empty.select(_varying_key(self.key))
        self.batches: list[Any] = []
        self.count = 0
        self.error: BaseException | None = None

    def read(self, first: tuple[Any, ...] = ()) -> Iterator[Any]:
        # DuckDB would turn an exception crossing the Arrow C stream into an engine error,
        # aborting an open admission block. Let the scan finish and raise it before admitting.
        try:
            for batch in chain(first, self.rows):
                data = _admission_batch(self.table, self.provider_id, batch, self.key)
                self.batches.append(data.select(self.keys.column_names))
                self.count += data.num_rows
                yield data
        except GeneratorExit:
            raise
        except BaseException as error:
            self.error = error

    def checked_keys(self) -> Any:
        import pyarrow as pa  # lazy: optional data extra

        if self.error is not None:
            raise self.error
        keys = pa.Table.from_batches(self.batches, schema=self.keys.schema)
        self.batches.clear()
        _check_repeated(self.table, keys, self.key, self.provider_id)
        return keys


def _repeated(data: Any, key: tuple[str, ...]) -> tuple[Any, ...] | None:
    """The first key a later row repeats, in row order; None when every key is once."""
    import numpy as np  # lazy: the optional data extra, as Arrow

    keys = data.select(list(key))
    rows = _number_keys(keys)
    ordered = np.sort(rows)
    if not (ordered[1:] == ordered[:-1]).any():
        return None
    later = np.ones(keys.num_rows, dtype=bool)
    later[np.unique(rows, return_index=True)[1]] = False  # each key's first row
    first = keys.slice(int(np.argmax(later)), 1).to_pylist()[0]
    return tuple(first[name] for name in key)


def _number_keys(keys: Any, *, ascending: bool = False) -> Any:
    """Encode each key as one integer, optionally preserving its lexicographic order.

    Each column becomes its rows' positions among its distinct values. If the next column's
    radix would overflow int64, rank the prefix keys by their current integers first.
    """
    import numpy as np  # lazy: the optional data extra, as Arrow
    import pyarrow as pa  # lazy: the optional data extra, as DuckDB
    import pyarrow.compute as pc  # lazy: the optional data extra, as DuckDB

    rows, span = np.zeros(keys.num_rows, dtype=np.int64), 1
    for name in keys.column_names:
        column = keys.column(name)
        dictionary = pa.types.is_dictionary(column.type)
        distinct = pc.unique(column)
        if dictionary:
            distinct = distinct.dictionary_decode()
        if ascending:
            distinct = distinct.take(pc.sort_indices(distinct))
        if span * len(distinct) > np.iinfo(np.int64).max:
            rows = np.unique(rows, return_inverse=True)[1].astype(np.int64, copy=False)
            span = int(rows.max()) + 1
        rows *= len(distinct)
        # The integer lookup contains every distinct value, including null. Use its buffers
        # through DLPack so Arrow's NumPy conversion does not import pandas on a cold stage.
        if dictionary:
            # Rank each dictionary value once, then gather the integer ranks by row.
            chunks = (
                pc.take(
                    pc.index_in(values.dictionary, value_set=distinct, skip_nulls=False),
                    values.indices,
                )
                if not values.null_count
                else pc.index_in(values, value_set=distinct, skip_nulls=False)
                for values in column.iterchunks()
            )
        else:
            ordinals = pc.index_in(column, value_set=distinct, skip_nulls=False)
            chunks = ordinals.iterchunks() if isinstance(ordinals, pa.ChunkedArray) else (ordinals,)
        offset = 0
        for chunk in chunks:
            stop = offset + len(chunk)
            rows[offset:stop] += np.from_dlpack(chunk)
            offset = stop
        span *= len(distinct)
    return rows


def as_columns(rows: list[dict[str, Any]]) -> dict[str, list[Any]]:
    """The rows as columns: every column any row has, empty where a row lacks it. Arrow's own
    `from_pylist` takes its columns from the first row and would drop a later row's field."""
    names = dict.fromkeys(name for row in rows for name in row)
    return {name: [row.get(name) for row in rows] for name in names}


def _as_appended(owed: Mapping[str, Any], snapshot: int) -> dict[str, Any]:
    """An owed event as the log takes it: every field its writer made, and its snapshot named."""
    row = {column: owed[column] for column in ENVELOPE if column in owed and column != "seq"}
    attrs = json.loads(owed["attrs"]) | {"catalog_snapshot": snapshot}
    return row | {"attrs": canonical(attrs).decode()}


def repair(
    log: HostLog, lake: Any, after: int = 0, *, told: Sequence[dict[str, Any]] = ()
) -> list[str]:
    """Append each event a catalog snapshot after `after` carried and the log lacks; returns their
    ids. The start reads every snapshot; a commit only those after the last it closed, and then
    what its block was `told` (`StorePort.owe`), which no snapshot carries when it wrote no row.

    An owed event keeps every field its writer made, its id, version, workspace, actor, trace and
    time included; only its recording time is new, after the moment it carries, and its
    attributes name the snapshot. Running it again adds none. Only an admission's commit, or its
    block's (`StorePort.owe`), owes an event; a derived write's commit info only describes its rows.
    """
    carried = lake.execute(  # the changes table alone: lake.snapshots() lists every snapshot whole
        f"SELECT snapshot_id, commit_extra_info FROM {CHANGES}"
        " WHERE commit_message = 'admission' AND commit_extra_info IS NOT NULL"
        " AND snapshot_id > ? ORDER BY snapshot_id",
        (after,),
    ).fetchall()
    events = [(snapshot, owed) for snapshot, info in carried for owed in owed_events(info)]
    if told:
        newest = storage.first(lake.execute("SELECT max(snapshot_id) FROM lake.snapshots()"))
        events += [(int(newest[0]), owed) for owed in told]
    added = []
    for snapshot, owed in events:
        if log.read("SELECT 1 FROM event WHERE event_id = ?", (owed["event_id"],)):
            continue
        log.clock(at_least=json.loads(owed["attrs"]).get("known_us", 0))
        log.append(_as_appended(owed, snapshot))
        added.append(owed["event_id"])
    return added


def delete(root: Path, log: HostLog, handle: str) -> bool:
    """Delete the file or folder at `handle` (a path under the data root); True once it is gone.

    A body a live_ref holds is refused by name. One another process holds open goes to
    deletion_queue with its error, to be retried; False then. A research input's body a
    workspace's door holds (`inputs.housed_body`) is removed there, as the log names its place.
    """
    path, kind = _resolve(root, handle)
    if kind == "blob" and log.read("SELECT 1 FROM live_ref WHERE artifact_id = ?", (path.name,)):
        raise DataError(
            f"{handle} is held by a live reference and is never collected",
            code="data_layer.live_ref_held",
        )
    if kind == "blob":
        import alphalattice.foundation.data_layer.inputs as inputs  # lazy: BLAKE3

        path = inputs.housed_body(log.read, path.name) or path
    try:
        if path.is_dir():
            shutil.rmtree(path)
        else:
            path.unlink(missing_ok=True)
    except OSError as error:
        log.queue_deletion(handle, kind, f"{type(error).__name__}: {error.strerror or error}")
        return False
    log.dequeue_deletion(handle)
    return True


def start(root: Path, log: HostLog, lake: Any) -> dict[str, list[str]]:
    """The Host's start: repair the log from the catalog, then collect. Returns the events it
    repaired, by id, and what it collected and what still waits, by handle.

    It retries the deletion queue, collects the staging of every admission no producer holds,
    holding that admission's lock itself until its staging and lock are gone, so no producer can
    take it meanwhile, settles each array body a crash left staged under blobs/ (placed when its
    profile was committed, else collected; `arrays.settle`), and collects every file under data/
    the catalog does not name.
    """
    report: dict[str, list[str]] = {"repaired": repair(log, lake), "collected": [], "waiting": []}
    removed = remove_bodies(root, log, lake)  # what a collection queued before a crash
    report["collected"] += removed["collected"]
    report["waiting"] += removed["waiting"]
    queued = [row[0] for row in log.read("SELECT handle FROM deletion_queue ORDER BY handle")]
    staging, data = root / "staging", root / "data"
    admissions = {Path(handle).name for handle in queued if handle.startswith("staging/")}
    if staging.is_dir():
        admissions |= {child.name.removesuffix(".lock") for child in staging.iterdir()}
    for admission in sorted(admissions):
        lock, handle = staging / f"{admission}.lock", f"staging/{admission}"
        probe = storage.hold(lock)
        if probe is None:
            continue  # its producer is staging it or waiting for its commit
        try:
            if (staging / admission).exists() or handle in queued:
                report["collected" if delete(root, log, handle) else "waiting"].append(handle)
        finally:
            storage.drop(probe, lock)
    from alphalattice.foundation.data_layer.arrays import settle  # lazy: numpy and BLAKE3

    settled = settle(root, log.read, lambda handle: delete(root, log, handle))
    report["placed"] = settled["placed"]
    report["collected"] += settled["collected"]
    report["waiting"] += settled["waiting"]
    named = _named_files(lake)
    handles = [handle for handle in queued if not handle.startswith("staging/")]
    handles += sorted(
        f"data/{(folder / name).relative_to(data).as_posix()}"
        for folder, _, names in data.walk(on_error=_unreadable)
        for name in names
        if name not in named
    )
    for handle in dict.fromkeys(handles):
        report["collected" if delete(root, log, handle) else "waiting"].append(handle)
    log.flush()
    return report


def collect_unheld(
    root: Path, log: HostLog, lake: Any, writer: AbstractContextManager[Any]
) -> list[str]:
    """Collect each unheld artifact body older than the configured window, `governance.UNHELD`
    by default, holding `governance.COPYING` and then `writer`. Its
    `artifact.collected` and its body's place in the deletion queue are decided in one log unit,
    so no hold slips between the read and the event, and committed before the body goes, so a
    crash over-retains and the next start finishes it; an inline body goes with the event. An
    agent's tables go sooner where together they pass their cap. The artifacts collected."""
    with governance.COPYING, writer:
        governance.withdraw_deletions(log)
        days = process_config().settings.retention_days
        tick = timedelta(microseconds=1)
        age = governance.UNHELD // tick if days is None else days * (timedelta(days=1) // tick)
        before = max(0, log.clock() - age)
        governance.let_go_judged(log, max(0, log.clock() - governance.JUDGED // tick))
        with log.unit():
            found = governance.unheld(log.read, before)
            found += [one for one in governance.past_their_cap(log.read) if one not in found]
            log.record_set(
                [("artifact.collected", ("artifact", artifact), {}, None) for artifact, _ in found]
            )
            bodies = [
                (f"{folder}/{artifact}", kind)
                for artifact, storage in found
                if storage in governance.BODY_HANDLES
                for folder, kind in (governance.BODY_HANDLES[storage],)
            ]
            log.queue_deletions(bodies, "collected")
        log.flush()
        remove_bodies(root, log, lake)
        import alphalattice.foundation.data_layer.inputs as inputs  # lazy: BLAKE3

        inputs.drop_views(root, log.read)  # a view's links to a collected input's bytes
    return [artifact for artifact, _ in found]


def remove_bodies(root: Path, log: HostLog, lake: Any) -> dict[str, list[str]]:
    """Remove the bodies of collected artifacts the deletion queue names: each blob, and the
    rows of every `results/<artifact_id>` from each results table in one catalog commit. Run
    under the writer, or at the start before any; the handles removed, and those still held."""
    import pyarrow as pa  # lazy: the optional data extra, as DuckDB

    report: dict[str, list[str]] = {"collected": [], "waiting": []}
    with log.reading():  # an array can cancel a queued deletion before its body is replaced
        queued = log.read(
            "SELECT handle, kind FROM deletion_queue WHERE kind IN ('blob', 'rows') ORDER BY handle"
        )
        for handle in (str(row[0]) for row in queued if row[1] == "blob"):
            report["collected" if delete(root, log, handle) else "waiting"].append(handle)
    rows = [str(row[0]) for row in queued if row[1] == "rows"]
    if not rows:
        return report
    tables = lake.execute(
        "SELECT table_name FROM duckdb_tables() WHERE database_name = 'lake'"
        " AND schema_name = 'results' ORDER BY table_name"
    ).fetchall()
    ids = pa.table({"artifact_id": pa.array([Path(handle).name for handle in rows], pa.string())})
    lake.register("collected_ids", ids)
    try:
        with storage.transaction(lake, begin="BEGIN"):
            info = canonical({"collected": len(rows)}).decode()
            lake.execute(
                "CALL lake.set_commit_message('host', 'collect', extra_info => ?)", (info,)
            ).complete()
            for (name,) in tables:
                lake.execute(
                    f"DELETE FROM lake.results.{name} WHERE artifact_id IN"
                    " (SELECT artifact_id FROM collected_ids)"
                ).complete()
    finally:
        lake.unregister("collected_ids")
    for handle in rows:
        log.dequeue_deletion(handle)
    report["collected"] += rows
    return report


def _family(table: str) -> str:
    """A derived table's family in DERIVED_KEYS: a feature set's by its prefix."""
    return "feature_set_" if table.startswith("feature_set_") else table


LOOKUPS: Final = {
    "listing_market": (
        "listing",
        MARKETS,
        "CREATE OR REPLACE TEMP TABLE listing_market AS ",
        "DROP TABLE IF EXISTS temp.listing_market",
    ),
    "session_current": (
        "session",
        f"SELECT * FROM {current_rows('session')}",
        "CREATE OR REPLACE TEMP TABLE session_current AS ",
        "DROP TABLE IF EXISTS temp.session_current",
    ),
}
"""The world lookups that count a row's known_asof from a market's close, by name: the world table
whose writes change it, its query, and the statements that hold it in a temp table and drop it.
Every such judging of an admitting block reads the same ones, so the block holds each read
(`StorePort._lookup`)."""


def _named_files(lake: Any) -> frozenset[str]:
    """The name of every file the catalog names: data, deletes, and those DuckLake will clean up.
    DuckLake names each file by a fresh UUIDv7, so a name is unique under data/."""
    paths = " UNION ALL ".join(
        f"SELECT path FROM {METADATA}.ducklake_{table}"
        for table in ("data_file", "delete_file", "files_scheduled_for_deletion")
    )
    separator = "both_slash" if os.name == "nt" else "forward_slash"
    names = lake.execute(
        f"SELECT DISTINCT parse_filename(path, false, '{separator}') AS name FROM ({paths})"
    ).fetchnumpy()
    return frozenset(names["name"])


def _unreadable(error: OSError) -> None:
    """A folder under data/ that cannot be listed stops the start: read as empty, its unnamed
    files would stay unseen."""
    raise DataError(
        f"{error.filename} under the data root's data/ cannot be listed ({error.strerror});"
        " give the Host read access to it and start again",
        code="data_layer.data_folder_unreadable",
    ) from error


def _resolve(root: Path, handle: str) -> tuple[Path, str]:
    """The path a handle names and its deletion kind; refused unless it lies in a known folder."""
    parts = Path(handle).parts
    kind = KINDS.get(parts[0]) if len(parts) > 1 else None
    if kind is None or ".." in parts or Path(handle).is_absolute():
        raise DataError(
            f"{handle} names no file under staging/, data/ or blobs/",
            code="data_layer.handle_outside_root",
        )
    return root.joinpath(*parts), kind
