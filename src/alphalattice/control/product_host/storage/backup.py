"""A workspace's held state, backed up outside it and restored onto a new directory (ST).

The held set is what the storage map says nothing else rebuilds. The market store's revision
journals, universe history, provider attempts, audit receipts and admission table, and the
workspace's Tasks, are exported table by table as Parquet. Larger market tables with dates
are held in monthly objects, each named by the generation. The workspace's prices stand in the
machine's catalog and are held as they were known, by the month each became known
(`world_backup`). The export reads market tables
through the owner's shared database instance and reads Tasks from the machine's log in the
0.2.7 Task Control format. Restore writes that format for the workspace's first open to move
onto its log. The Evidence and CRO records, the research programs and evidence, the Host's cases
and records and the manifest are copied as they are; the research inputs and the installed
authority packages are listed by digest only, the first being the size of the store and the
second rebuilt by its installation; but each file the workspace's manifest names, and each that
one names, is held wherever it stands (`named_files`), since the workspace opens with them.
Everything else (the Feature values, the Panels, the
outcomes, the index, the model copy, the projections) is rebuilt from these.

A generation is a manifest of digests over a content-addressed store outside the workspace,
`%LOCALAPPDATA%/AlphaLattice/backups/<workspace_id>` unless `ALPHALATTICE_BACKUP_ROOT` names
another root; the newest seven are kept unless the request keeps another count (an execution
parameter), and an object no kept generation names is removed. A restore writes one generation
onto a new directory: the copied files where they were, the Task Control store created by its
owner and filled from its tables, the market store filled from its own, and the prices under
`held-state/world` for the first Host to open the workspace, which writes them to its machine's
catalog; the listed entries are named, not written. A generation without prices leaves the market
store empty and its tables as Parquet under `held-state/market`. The store of the companies that
were asked about and no list holds is kept and filled the same way, under names of its own
(`asked`, `asked-world`). The kept tables strategies were judged on wait there too, under
`held-state/strategy-tables`, for that Host to name them on its log (`carried_tables`).
"""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import tempfile
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import ExitStack, closing, contextmanager, nullcontext, suppress
from datetime import UTC, datetime
from functools import lru_cache
from itertools import chain, pairwise
from pathlib import Path, PureWindowsPath
from stat import S_ISDIR
from time import monotonic
from typing import Any, BinaryIO, Final, Literal, NamedTuple, Self, cast

import duckdb
import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
from pydantic import BaseModel, ConfigDict, Field, model_validator

from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.domain_contracts.domain.errors import (
    WorkspaceConflictError,
    WorkspaceSecurityError,
)
from alphalattice.capabilities.domain_contracts.host_stop import checkpoint, stop_requested
from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.capabilities.domain_contracts.persistence import replace_durably
from alphalattice.capabilities.domain_contracts.project_layout import (
    WorkspaceDataRootRefusal,
    held_questions_of,
    recorded_data_root,
    resolve_workspace_data_root,
)
from alphalattice.capabilities.domain_contracts.sealing import (
    scoped_payload_digest,
    seal_payload_digest,
)
from alphalattice.capabilities.domain_contracts.spans import span
from alphalattice.capabilities.knowledge import model_store
from alphalattice.control.product_host.composition.research_workspace import (
    ResearchWorkspaceError,
    read_research_workspace_manifest,
)
from alphalattice.control.product_host.composition.retrieval_pack_setup import pack_command
from alphalattice.control.product_host.storage.named_files import (
    Named,
    is_what_it_is_called,
    leads_out,
    named_files,
    unproved,
)
from alphalattice.control.product_host.storage.named_files import place as place_of
from alphalattice.control.task_control.registry import TASK_CONTROL_DATABASE_FILENAME
from alphalattice.control.task_control.upgrade import (
    create_0_2_7_store,
    logged_tasks,
    stored_tasks,
    task_rows,
)
from alphalattice.control.workspace_runtime.content_store import staging_directory
from alphalattice.control.workspace_runtime.database import (
    ASKED_NAMES_DATABASE_FILENAME,
    WorkspaceDatabase,
    hold_workspace_database,
    open_workspace_database,
)
from alphalattice.control.workspace_runtime.lock import LOCK_SUFFIX, WorkspaceLock
from alphalattice.control.workspace_runtime.mutation_gate import WorkspaceMutationGate, gate_subject
from alphalattice.control.workspace_runtime.paths import is_link_like, resolve_confined
from alphalattice.control.workspace_runtime.storage.readiness import restored_without_panel
from alphalattice.evidence.alternative_evidence.runtime.execution import below_normal_thread
from alphalattice.evidence.alternative_evidence.storage.world import (
    carry_originals,
    originals_bytes,
)
from alphalattice.foundation.data_layer import (
    arrays,
    carried_record,
    carried_tables,
    history,
    kept_files,
)
from alphalattice.foundation.data_layer.array_uses import LetGo
from alphalattice.foundation.data_layer.backup import GENERATIONS_KEPT as MACHINE_KEPT
from alphalattice.foundation.data_layer.backup import UPGRADE, generations_made, keep_generations
from alphalattice.foundation.data_layer.governance import REMOVED_GRACE as REMOVED_GRACE
from alphalattice.foundation.data_layer.governance import kept_bytes
from alphalattice.foundation.data_layer.log import HostLog
from alphalattice.foundation.data_layer.root import link_body, sql_path, sync_body
from alphalattice.foundation.data_layer.store_move import left
from alphalattice.foundation.data_layer.upgrade import workspace_files
from alphalattice.foundation.feature_engine.runtime.strategy_days import LIST
from alphalattice.foundation.feature_engine.storage import carried_values
from alphalattice.foundation.market_data_ops.storage import market_snapshots, world_backup
from alphalattice.foundation.market_data_ops.storage import world as market_world
from alphalattice.foundation.market_data_ops.storage.duckdb import (
    create_market_profile,
    declare_market_store,
    market_format,
)
from alphalattice.interface.local_application.cli_contract import (
    command_prefix,
    for_one_shell,
    join,
    refusal_words,
    shell,
)
from alphalattice.interface.local_application.failure_codes import public_failure
from alphalattice.investment.risk_research.experiments.development_artifacts import (
    carry_risk_covariance,
)
from alphalattice.kernel import storage
from alphalattice.kernel.clock import utc_now
from alphalattice.kernel.config import backup_root
from alphalattice.kernel.door import DECISIONS_DATABASE
from alphalattice.kernel.execution import ExecutionStopped, stop_reason
from alphalattice.kernel.files import (
    DURABLE_REPLACE_DELAYS,
    ReplaceBlocked,
    fsync_directory,
    path_spelling,
    rename_folder,
    resolved_path,
)
from alphalattice.kernel.identity import (
    BLAKE3_PATTERN,
    BLAKE3_TAG,
    blake3_digest,
    blake3_filename,
    blake3_from_filename,
    blake3_hex,
    integrity_blake3,
    record_sealed,
    tagged_blake3,
)

MARKET_DATABASE: Final = "market-data.duckdb"
PRICED: Final = {
    "market": (MARKET_DATABASE, "world"),
    "asked": (ASKED_NAMES_DATABASE_FILENAME, "asked-world"),
}
"""The two stores that hold prices, the lists' and that of the companies asked about, as a backup's
entries name them: each with its file, and with the name its prices' own entries stand under."""
PRICES_OF: Final = {rows: store for store, (_, rows) in PRICED.items()} | {
    "members-world": "members"
}
"""The stores of prices by that name, and those of the companies that have left a list, which stand
in no store of the workspace."""
RECORD: Final = "record"
"""The workspace's record on the log, as a backup's entries name it."""
TASK_CONTROL_DATABASE: Final = Path("runtime") / TASK_CONTROL_DATABASE_FILENAME
MARKET_TABLES: Final[tuple[str, ...]] = (
    # The revision journals.
    "bar_revision",
    "corporate_action_revision",
    # The universe history.
    "universe_manifest",
    "universe_manifest_listing",
    "universe_bootstrap",
    "universe_membership_event",
    # The workspace's names of its companies, and what it wrote that world has not published.
    "market_profile",
    "listing",
    "market_catalog_anchor",
    "market_delta",
    "provider_symbol_mapping",
    "raw_daily_bar_current",
    "corporate_action_current",
    "provider_adjusted_close_current",
    "workspace_readiness",
)
"""The market store's held tables, as the storage registry names them. Its prices stand in the
machine's catalog, and a generation holds them beside these (`world_backup`)."""
MOVED_TABLES: Final = (
    "data_quality",
    "sector_classification_current",
    "sector_classification_revision",
    "sector_reference_receipt",
    "sector_reference_progress",
    "sector_reference_staging",
    "provider_adjusted_series_revision",
    "raw_bar_rebase",
    "current_universe_quality_admission",
    "market_reference_current",
    "workspace_maintenance_cycle",
    "workspace_maintenance_event",
    "action_audit_chain_receipt",
    "data_remediation_failure_receipt",
    "workspace_data_update_receipt",
    "listing_quarantine",
    "feature_input_admission",
    "feature_input_agent_case",
    "feature_input_delegation",
    "feature_input_provider_deferred",
    "feature_input_candidate_binding",
    "feature_materialization_receipt",
    "panel_materialization_receipt",
    "current_universe_onboarding",
    "current_universe_onboarding_listing",
    "current_universe_maintenance",
    "current_universe_maintenance_listing",
    "current_universe_hydration_deferred",
    "manifest_transition",
    "feature_universe_rebuild_requirement",
    "universe_waiting_list",
    "universe_source_observation",
    "provider_attempt",
    "action_audit_receipt",
    "remediation_execution",
    "onboarding_raw_stage",
    "onboarding_action_stage",
)
"""Those an earlier product held there and this one keeps in the machine's catalog or its log: a
store that was not brought over yet has them still, and no other lacks them."""
MARKET_ROWS: Final = (*MARKET_TABLES, *MOVED_TABLES)
MARKET_TIME_COLUMNS: Final = {
    "bar_revision": "session_date",
    "corporate_action_revision": "effective_date",
    "provider_adjusted_series_revision": "scope_end",
    "raw_bar_rebase": "ex_date",
    "universe_manifest": "as_of_date",
    "universe_bootstrap": "t0_session",
    "universe_membership_event": "effective_session",
    "universe_source_observation": "observed_at",
    "provider_attempt": "observed_at",
    "current_universe_hydration_deferred": "created_at",
    "action_audit_receipt": "requested_as_of",
    "remediation_execution": "executed_at",
    "action_audit_chain_receipt": "covered_through_session",
    "data_remediation_failure_receipt": "observed_at",
    "workspace_data_update_receipt": "published_at",
    "workspace_maintenance_cycle": "created_at",
    "workspace_maintenance_event": "recorded_at",
    "current_universe_quality_admission": "evaluated_at",
    "feature_materialization_receipt": "observed_at",
    "panel_materialization_receipt": "observed_at",
}
"""Partition market rows by their own calendar date. Manifest listings have no date."""
WHOLE_TABLE_ROWS: Final = 512
"""Keep small tables in one object, avoiding a file per month for small journals."""
TASK_CONTROL_TABLES: Final[tuple[str, ...]] = (
    "workspace_task",
    "workspace_task_command",
    "workspace_task_event",
    "workspace_task_execution",
    "workspace_task_projection",
    "workspace_task_stage_receipt",
    "workspace_task_work_item",
)
"""The Task Control store's tables, as the storage registry names them."""
OWN_FILES: Final[tuple[str, ...]] = ("strategies", "models", "artifacts/strategy-judge")
"""What a person or their agent wrote here and nothing can make again: the strategies' and models'
files, the exact bytes each check kept, and the scorecards they were judged with."""
COPIED: Final[tuple[str, ...]] = (
    "research-workspace.json",
    *OWN_FILES,
    "runtime/artifacts/alternative-evidence",
    "research-experiments",
    "artifacts/product-host",
    "runtime/artifacts/product-host",
    "runtime/feature-trials",
    "runtime/artifacts/data-update-plans",
    "runtime/artifacts/data-change-executions",
    "runtime/artifacts/data-valuation-receipts",
    "runtime/artifacts/index",
    "runtime/artifacts/portfolio-strategy-lab",
)
"""The records copied as they are: the manifest, the workspace's own strategies and models with
their scorecards (`OWN_FILES`), the Evidence and CRO records, the research
programs and evidence, the Host's records (goals, Portfolio research runs), the feature trials,
the data changes' plans, executions, valuation receipts and their committed index, and the
Portfolio ledger's records, whose descriptors rebuild the Portfolio results the backup carries."""
LISTED: Final[tuple[str, ...]] = (
    "research-inputs",
    "authority",
    "evidence-cro-authority",
    "post-observed-strategy-authority",
    "heterogeneous-current-closure",
    "iw184-quarterly-5y-ensemble",
)
"""Listed by digest only: the research inputs and the installed authority packages, the
retained retrieval model's copy among them (the storage inventory's AUTHORITY and
RETRIEVAL_MODEL roots)."""
BYTE_ADDRESSED: Final[frozenset[tuple[str, ...]]] = frozenset(
    {
        ("alpha-research", "current", "frozen-observation-arrays"),
        ("alpha-research", "current", "lifecycle-arrays"),
    }
)
"""The Alpha development store's packed arrays among the copied records: it names each by the
BLAKE3 of its bytes (`AlphaDevelopmentArtifactStore._publish_packed_bytes`) and its loaders
re-hash it on every read. A backup that already holds that object records the file by its name
without reading it again; one it does not hold yet is read and stored as any other file."""
_PASSING: Final = frozenset({"__pycache__", ".judging"})
"""Folders of a moment, in no backup: what Python compiled, and the answers of a judgement that has
not ended, which the next start asks for again."""
OWN_FILES_HELD: Final = (
    "The workspace's own strategies and models are in this backup, where they stood, with the"
    " results they were judged with."
)
NO_OWN_FILES_HELD: Final = (
    "This backup was made before a backup held the workspace's own strategies and models: copy the"
    " folders strategies and models from the old workspace, where you still have it."
)
"""What a restore says of them, by whether the generation was made to hold them."""
PRICES_HELD: Final = (
    "The prices of the workspace's lists are in this backup, each as it was known on its day; they"
    " are read from the workspace's first start on. Prepare the workspace once: it fetches no"
    " price it has; then update it."
)
NO_PRICES_HELD: Final = (
    "This backup holds no list's prices: preparing the workspace fetches them again, and what was"
    " known of them on an earlier day is not in it."
)
"""What a restore says of the lists' prices, by whether the generation holds them."""
ASKED_HELD: Final = (
    "The prices of the companies that were asked about and no list holds are in this backup, each"
    " as it was known on its day; a question about them is answered from the first start on."
)
NO_ASKED_HELD: Final = (
    "This backup holds no prices of a company that no list holds: ask about one again and they are"
    " fetched."
)
"""What a restore says of the companies that were asked about, by the same."""
MEMBERS_HELD: Final = (
    "The prices of the companies that have left a list are in this backup, each as it was known on"
    " its day."
)
NO_MEMBERS_HELD: Final = (
    "This backup holds no prices of a company that has left a list: they are fetched again when a"
    " strategy is judged on that list."
)
"""What a restore says of the companies that have left a list, by the same."""
FACTORS_HELD: Final = (
    "The factor values the workspace reads are in this backup as they were worked out, so what was"
    " judged on them is judged on the same values from the first start on."
)
NO_FACTORS_HELD: Final = (
    "This backup holds no factor values: preparing the workspace works them out again from its"
    " prices."
)
"""What a restore says of the factor values, by the same."""
RECORD_HELD: Final = (
    "The whole research record is in this backup: every question, idea and try, what each came to,"
    " what was learned, what you said of it, and each day the positions ran forward, on its own"
    " day."
)
NO_RECORD_HELD: Final = (
    "This backup holds no research record: the results stand in their files, and the count of what"
    " was tried begins again."
)
"""What a restore says of the record, by the same."""
TABLES_HELD: Final = (
    "The kept tables your strategies were judged on are in this backup with their rows, but for"
    " those in left_out. LET_GO: the rows were gone when it was made. PAST_THE_BOUND: the tables"
    " take more than 512 MB together. DAMAGED: the rows are not what they were kept as. Ask each of"
    " these a question by its name and its steps make the rows again. NO_STRATEGY: no strategy"
    " names the table, and a backup does not hold it."
)
"""What a restore and the list of backups say of the tables strategies stand on."""
FILES_MISSING: Final = (
    "The workspace does not open yet: its manifest, or a file the manifest names, is not in this"
    " backup or is not what it should be. Copy each file or folder in missing_files from the same"
    " path in the old workspace into the restored one, then start it."
)
"""What a restore says of a workspace that lacks a file its own manifest names."""
MODELS_MISSING: Final = (
    "This computer has no retrieval models yet, and this workspace starts with them: run the"
    " command once, with a network, then start the workspace."
)
"""What a restore says on a computer that lacks what every review searches with."""
GENERATIONS_KEPT: Final = 7
"""How many generations a backup keeps unless a request keeps another count."""
PRUNED: Final = "workspace.backups_pruned"
"""The receipt of a deleted workspace's pruned backups: how many generations and bytes went, and
the backup root they went from; a retry resumes only that root."""
_PRUNED_SPEC: Final = {
    "work": False,
    "subject": "workspace",
    "required": ["generations", "bytes", "root"],
    "text": "none",
    "durable": True,
}
_HEX: Final = frozenset("0123456789abcdef")


class WorkspaceBackupError(ValueError):
    """A backup or a restore refused, its code naming why."""


_HELD_TASKS: Final = "task-control/workspace_task"
"""A generation's entry for the Tasks themselves, one row each."""


class BackupEntry(BaseModel):  # type: ignore[misc]
    """One held file, table, calendar-month part, or listed item."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    kind: Literal["FILE", "TABLE", "TABLE_PART", "LISTED"]
    path: str = Field(description="The workspace-relative path; for a table, `<store>/<table>`.")
    digest: str = Field(pattern=BLAKE3_PATTERN, description="Tagged BLAKE3 of the stored bytes.")
    size: int = Field(ge=0, description="The stored bytes; a listed entry's bytes on disk.")
    rows: int | None = Field(default=None, ge=0, description="A table's rows.")
    month: str | None = Field(
        default=None, pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$", exclude_if=lambda value: value is None
    )


class BackupGeneration(BaseModel):  # type: ignore[misc]
    """One backup: the held set's digests at one time, sealed by its own hash."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    kind: Literal["WorkspaceBackupGeneration"] = "WorkspaceBackupGeneration"
    workspace_id: str = Field(min_length=1)
    workspace_path: str = Field(
        min_length=1,
        description="The directory backed up: a copy of a workspace keeps its identity, and its "
        "generations are kept and restored apart from the original's.",
    )
    created_at: datetime
    reason: Literal["DATA_UPDATE", "REQUEST"]
    entries: tuple[BackupEntry, ...]
    absent: tuple[str, ...] = Field(
        description="Held items this workspace does not hold: a table or a path."
    )
    market_format: str | None = Field(
        default=None,
        description="The market store's format mark when backed up; none in a generation "
        "written before the mark was kept, and absent from its sealed body.",
    )
    monthly_tables: dict[str, int] | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description="Total rows of each table represented by its monthly entries.",
    )
    let_go: tuple[LetGo, ...] | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description="The arrays this generation names and cannot hold; none when every body stood.",
    )
    prices: world_backup.Prices | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description="The prices the generation holds; none in one written before a backup held "
        "them, or of a workspace that has published none.",
    )
    asked: world_backup.Prices | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description="The prices it holds of the companies that were asked about and no list holds; "
        "none in one written before a backup held them, or where none was asked about.",
    )
    members: world_backup.Prices | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description="The prices it holds of the companies that have left a list; none in one "
        "written before a backup held them, or where none was ever priced.",
    )
    record: carried_record.Record | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description="What it holds of the workspace's record on the log; none in one written "
        "before a backup held it, or where nothing was tried.",
    )
    strategy_tables: carried_tables.Held | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description="What it holds of the kept tables the workspace's strategies name; none in one "
        "written before a backup held them, or where no strategy names a table.",
    )
    factors: carried_values.Held | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description="The factor rows the workspace reads that it holds; none in one written before "
        "a backup held them, or where no build wrote any.",
    )
    generation_hash: str = Field(pattern=BLAKE3_PATTERN)

    @classmethod
    def seal(cls, **values: Any) -> Self:
        """Seal a generation by the hash of everything else it holds.

        Args:
            **values: Every field but `generation_hash`.

        Returns:
            The sealed generation.
        """
        draft = cls.model_construct(**{"market_format": None, **values}, generation_hash="0" * 64)
        sealed = seal_payload_digest("generation_hash", draft._body(), digest=canonical_hash)
        return cls(**values, generation_hash=sealed)

    def _body(self) -> dict[str, Any]:
        """What the hash seals: every field but the hash, and no market format a generation
        written before it was kept does not hold, so such a generation verifies as written."""
        unsealed = {"generation_hash"} | (
            {"market_format"} if self.market_format is None else set()
        )
        return dict(self.model_dump(mode="json", exclude=unsealed))

    @model_validator(mode="after")  # type: ignore[untyped-decorator]
    def _sealed(self) -> Self:
        # Proved once in a stage: the payload its seal just hashed, or read again, hashes nothing.
        expected = self.generation_hash
        if (
            scoped_payload_digest(self._body(), "generation_hash", expected, digest=canonical_hash)
            != expected
        ):
            raise WorkspaceBackupError("workspace_backup.generation_invalid")
        self._check_monthly_tables()
        return self

    def priced(self) -> dict[str, world_backup.Prices | None]:
        """What it holds of the prices of each store."""
        return {"market": self.prices, "asked": self.asked, "members": self.members}

    def _check_monthly_tables(self) -> None:
        expected = self.monthly_tables or {}
        whole = set(self.absent)
        observed: dict[str, int] = {}
        months: set[tuple[str, str]] = set()
        for entry in self.entries:
            # A backup is a folder a person may be handed: none of its names leaves the target.
            named = PureWindowsPath(entry.path)
            if named.anchor or ".." in named.parts:
                raise WorkspaceBackupError("workspace_backup.generation_invalid")
            if entry.kind != "TABLE_PART":
                if entry.month is not None:
                    raise WorkspaceBackupError("workspace_backup.generation_invalid")
                if entry.kind == "TABLE":
                    whole.add(entry.path)
                    store, _, table = entry.path.partition("/")
                    if (store in PRICES_OF and table not in world_backup.WHOLE) or (
                        self.priced().get(store) is not None and table not in MARKET_ROWS
                    ):
                        raise WorkspaceBackupError("workspace_backup.generation_invalid")
                continue
            if entry.month is None or not entry.rows or (entry.path, entry.month) in months:
                raise WorkspaceBackupError("workspace_backup.generation_invalid")
            store, _, table = entry.path.partition("/")
            dated = (
                MARKET_TIME_COLUMNS
                if store in PRICED
                else (*world_backup.DATED, *world_backup.ENDED)
                if store in PRICES_OF
                else (carried_record.TABLE,)
                if store == RECORD and self.record is not None
                else ()
            )
            if table not in dated:
                raise WorkspaceBackupError("workspace_backup.generation_invalid")
            months.add((entry.path, entry.month))
            observed[entry.path] = observed.get(entry.path, 0) + entry.rows
        if observed != expected or whole.intersection(observed):
            raise WorkspaceBackupError("workspace_backup.generation_invalid")


def default_backup_root(workspace_id: str) -> Path:
    """The workspace's backup root: `ALPHALATTICE_BACKUP_ROOT`, else the application data.

    Args:
        workspace_id: The workspace's identity, a directory of the root.

    Returns:
        `<root>/<workspace_id>`.
    """
    if workspace_id in ("", ".") or any(part in workspace_id for part in ("/", "\\", "..")):
        raise WorkspaceBackupError("workspace_backup.workspace_id_invalid")
    return backup_root() / workspace_id


type Stored = dict[tuple[str, object], tuple[str, int]]
"""Each carried file a waiting backup has stored, by its path and the key its bytes follow from
(`PlaceCarried`): its object. A backup that yields to a writer goes on from these."""

_KEPT_INDEX: Final = (arrays.CARRIED / kept_files.CARRIED).as_posix()
"""Where a generation lists the workspace's kept files, each by its name and its body's digest."""

type _ReadKind = Literal["source", "object"]


def _unreadable(kind: _ReadKind) -> WorkspaceBackupError:
    """Name the file class whose read failed."""
    return WorkspaceBackupError(
        "workspace_backup.source_unreadable"
        if kind == "source"
        else "workspace_backup.object_unreadable"
    )


def _read_block(stream: BinaryIO, kind: _ReadKind) -> bytes:
    """Read one block without exposing source paths in the refusal."""
    try:
        return stream.read(1 << 20)
    except OSError as error:
        raise _unreadable(kind) from error


def _copy_file(source: Path, destination: Path, *, kind: _ReadKind = "source") -> str:
    """Copy a file and answer the digest of the bytes written, taken as each block is.

    Source reads are classified; destination open and write failures keep their own cause.
    """
    digest = integrity_blake3()
    with ExitStack() as stack:
        try:
            reader = stack.enter_context(open(source, "rb"))
        except OSError as error:
            raise _unreadable(kind) from error
        with destination.open("wb") as writer:
            for block in iter(lambda: _read_block(reader, kind), b""):
                writer.write(block)
                digest.update(block)
    return tagged_blake3(digest)


def _digest_file(
    path: Path, *, kind: _ReadKind = "source", retained: bytearray | None = None
) -> str:
    digest = integrity_blake3()
    try:
        with path.open("rb") as handle:
            for block in iter(lambda: _read_block(handle, kind), b""):
                digest.update(block)
                if retained is not None:
                    retained.extend(block)
    except OSError as error:
        raise _unreadable(kind) from error
    return tagged_blake3(digest)


def folder_bytes(folder: Path) -> int:
    """What every file under a folder takes; a link is measured itself."""
    return sum(path.lstat().st_size for path in workspace_files(folder))


def _files(root: Path, *, links: bool = False) -> Iterator[Path]:
    """The files under a folder in one order; with `links`, also each link that is no file. No
    link to a folder is entered."""
    if root.is_file():
        if root.suffix != LOCK_SUFFIX:
            yield root
        return
    candidates: list[Path] = []
    for folder, directories, names in root.walk():
        candidates.extend(folder / name for name in names)
        for name in tuple(directories):
            path = folder / name
            with suppress(FileNotFoundError):
                if is_link_like(path):
                    directories.remove(name)
                    if links:
                        candidates.append(path)
    for path in sorted(candidates):
        passing = not _PASSING.isdisjoint(path.relative_to(root).parts)
        if path.suffix == LOCK_SUFFIX or passing:
            continue
        if (links and is_link_like(path)) or path.is_file():
            yield path


def _record_held(record: carried_record.Record | None) -> dict[str, Any]:
    """What a restore says of the record, and how many of each thing it brings."""
    if record is None:
        return {"record": NO_RECORD_HELD}
    return {"record": RECORD_HELD, "record_holds": record["holds"]}


def _tables_said(held: carried_tables.Held | None) -> dict[str, Any] | None:
    """What a backup says of the kept tables strategies stand on: how many it holds the rows of,
    and each it does not, by name, with why."""
    return None if held is None else {**held, "detail": TABLES_HELD}


def _made_to_hold_own(chosen: BackupGeneration) -> bool:
    """Whether the backup was made by a product that keeps `OWN_FILES`: it holds some of them,
    names one it did not take, or says of each that the workspace had none."""
    if set(OWN_FILES) <= set(chosen.absent):
        return True
    folders = tuple(f"{own}/" for own in OWN_FILES)
    files = (entry.path for entry in chosen.entries if entry.kind == "FILE")
    return any(path.startswith(folders) for path in (*files, *chosen.absent))


def _retrieval_models(target: Path) -> dict[str, object]:
    """What a restored workspace with an installed review needs once of a computer that has no
    retrieval models; nothing where they are."""
    try:
        if read_research_workspace_manifest(target).evidence_review is None:
            return {}
    except (ResearchWorkspaceError, OSError, ValueError):
        return {}  # one that cannot be read is told by its own start
    store = model_store.default_store_root()
    packs = model_store.RETRIEVAL_STORE_PACKS
    if all(model_store.pack_directory(store, pack).is_dir() for pack in packs):
        return {}
    command = join(pack_command("--install", model_store.RETRIEVAL_STORE, "--network"), shell())
    return {"retrieval_models": {"detail": MODELS_MISSING, "command": command}}


class _Objects:
    """The content-addressed store under one backup root."""

    def __init__(self, root: Path) -> None:
        self.root = root / "objects"
        self.proves = False
        """Whether an object held already is read before a backup rests on it: an upgrade's is the
        way back, so one that was damaged is written again."""

    def path(self, digest: str) -> Path:
        return self.root / blake3_hex(digest)[:2] / blake3_filename(digest)

    def held(self, source: Path) -> tuple[str, int] | None:
        """A byte-addressed file's object this store already holds, found by its name alone."""
        digest = blake3_from_filename(source.stem)
        if (
            source.suffix != ".bin"
            or source.parent.parts[-3:] not in BYTE_ADDRESSED
            or digest is None
        ):
            return None
        size = source.stat().st_size
        return (digest, size) if self.whole(digest, size) else None

    def whole(self, digest: str, size: int) -> bool:
        """Whether the store holds this object at its size, or `proves` it; one a power cut left
        short is not held, so the next backup writes it again."""
        target = self.path(digest)
        if not target.is_file() or target.stat().st_size != size:
            return False
        return not self.proves or _digest_file(target, kind="object") == digest

    def put_file(self, source: Path, *, exported: bool = False) -> tuple[str, int]:
        """Store a file's bytes under their digest, once. A file the backup `exported` into its
        own staging folder, under no other name, is moved in: nothing else writes it, so the
        bytes hashed are the bytes kept, with no copy and no second read."""
        digest = _digest_file(source)
        target = self.path(digest)
        if not self.whole(digest, source.stat().st_size):
            target.parent.mkdir(parents=True, exist_ok=True)
            if exported and source.stat().st_nlink == 1:
                replace_durably(source, target)
                return digest, target.stat().st_size
            staged = target.with_suffix(".partial")
            if _copy_file(source, staged) != digest:
                staged.unlink()
                raise WorkspaceBackupError("workspace_backup.object_changed_while_copied")
            replace_durably(staged, target)
        return digest, target.stat().st_size

    def put_part(self, staging: Path, body: memoryview) -> tuple[str, int]:
        """Write only a part whose encoded bytes the object store does not hold."""
        digest, size = _part_identity(staging, body)
        target = self.path(digest)
        if not self.whole(digest, size):
            target.parent.mkdir(parents=True, exist_ok=True)
            staging.write_bytes(body)
            replace_durably(staging, target)
            record_sealed(target, digest)
        return digest, size

    def put_body(self, body: memoryview) -> tuple[str, int]:
        """Store bytes already read, under their digest, once."""
        return self.put_part(self.path(blake3_digest(body)).with_suffix(".partial"), body)


def _refuse_made_here(target: Path) -> None:
    """Refuse a backup one of whose files stands, by whatever spelling, where a restore makes its
    own: any store, what a store keeps beside itself under its name, and the held state."""
    stores = (*(file for file, _ in PRICED.values()), TASK_CONTROL_DATABASE)
    for made in (target / store for store in stores):
        beside = made.parent.iterdir() if made.parent.is_dir() else ()
        ends = [one.name[len(made.name) :] for one in beside]
        if any(os.path.lexists(f"{made}{end}") for end in ("", *ends)):
            raise WorkspaceBackupError("workspace_backup.generation_invalid")
    if os.path.lexists(target / "held-state"):
        raise WorkspaceBackupError("workspace_backup.generation_invalid")


def _restore_market_store(target: Path, chosen: BackupGeneration) -> list[str]:
    """Write the restored workspace's market store as this product makes one, with its format mark.
    A generation that holds the prices fills it: the kept rows, and the version index over the rows
    the first Host to open the workspace admits. One without them leaves its tables Parquet under
    `held-state/market`, whatever format it records; one of a workspace that no list was chosen for
    has none of its tables, and makes no store. An older product's own store is not this one;
    its upgrade stays as strict as ever. Returns the kept columns no table here has."""
    left_out: list[str] = []
    if any(entry.path.startswith("market/") for entry in chosen.entries):
        database = target / MARKET_DATABASE
        with closing(open_workspace_database(database, read_only=False)) as connection:
            if chosen.prices is not None:
                left_out += _fill_market_store(connection, target, "market")
            else:
                create_market_profile(connection)
                _lay_moved(connection, target, "market")
    asked, _ = PRICED["asked"]
    if chosen.asked is not None or _held_moved(target, "asked"):
        with closing(open_workspace_database(target / asked, read_only=False)) as connection:
            if chosen.asked is not None:
                left_out += _fill_market_store(connection, target, "asked")
            else:
                create_market_profile(connection)
                _lay_moved(connection, target, "asked")
    return left_out


def _held_moved(target: Path, store: str) -> dict[str, Path]:
    """The tables that moved to the data root which a backup holds of a store, from before."""
    held = {name: target / "held-state" / store / f"{name}.parquet" for name in MOVED_TABLES}
    return {name: rows for name, rows in held.items() if rows.is_file()}


def _lay_moved(connection: Any, target: Path, store: str) -> None:
    """Lay those tables down as they were, for the upgrade that brings them over."""
    if held := _held_moved(target, store):
        connection.execute(
            ";".join(_insert_rows(table, rows, anew=True) for table, rows in held.items())
        )


def _fill_market_store(connection: Any, target: Path, store: str) -> list[str]:
    """Fill a restored store of prices, each table made by its owner: the kept tables with their
    rows, by the names of their columns, and the others empty, to be worked out again; then the
    version index, and one journal row for each profile and list, by which the workspace publishes
    its lists in its own log. Returns the kept columns no table here has, which stay out."""
    held = target / "held-state" / store
    kept = {table: held / f"{table}.parquet" for table in MARKET_TABLES}
    kept = {table: source for table, source in kept.items() if source.is_file()}
    with storage.transaction(connection):
        declare_market_store(connection)
        _lay_moved(connection, target, store)
        files = ", ".join(f"'{sql_path(source)}'" for source in kept.values())
        found = connection.sql(
            "SELECT f.table_name, f.name, c.column_name IS NOT NULL AS here FROM (SELECT"
            f" parse_filename(file_name, true) AS table_name, name FROM parquet_schema([{files}])"
            " WHERE type IS NOT NULL) f LEFT JOIN (SELECT table_name, column_name FROM"
            " duckdb_columns() WHERE database_name = current_database() AND schema_name = 'main') c"
            " ON c.table_name = f.table_name AND c.column_name = f.name ORDER BY ALL"
        ).to_arrow_table()
        columns: dict[str, list[str]] = {table: [] for table in kept}
        left_out = []
        for table, name, here in zip(
            *(column.to_numpy(zero_copy_only=False) for column in found.columns), strict=True
        ):
            if here:
                columns[table].append(name)
            else:
                left_out.append(f"{table}.{name}")
        connection.execute(
            ";\n".join(_insert_rows(table, kept[table], names) for table, names in columns.items())
        )
        restored_without_panel(connection)  # no backup keeps a Panel
        world_backup.select_again(connection, target / world_backup.FOLDERS[PRICED[store][0]])
    return left_out


def _insert_rows(
    table: str, source: Path, columns: Iterable[str] = (), *, anew: bool = False
) -> str:
    """The statement that gives a restored table the rows a backup keeps of it in `source`: all
    their columns, or those named; `anew` makes the table by them."""
    rows = source.as_posix().replace("'", "''")
    chosen = ", ".join(f'"{name}"' for name in columns) or "*"
    into = f'CREATE TABLE "{table}" AS' if anew else f'INSERT INTO "{table}" BY NAME'
    return f"{into} SELECT {chosen} FROM read_parquet('{rows}')"


def _existing_tables(database: Path, connection: duckdb.DuckDBPyConnection) -> set[str]:
    """Read the store's own table names on the held connection, with its database path for the
    work census; the lake may be attached beside it, with tables of the same names."""
    names = connection.sql(
        "SELECT table_name FROM information_schema.tables WHERE table_type = 'BASE TABLE'"
        " AND table_catalog = current_database()"
    ).to_arrow_table()["table_name"]
    return {str(name) for name in names.to_numpy(zero_copy_only=False)}


def _read_table(database: Path, table: str) -> pa.Table:
    """Read the held table once, in the stable order used by whole exports."""
    with closing(open_workspace_database(database, read_only=True)) as connection:
        # The name comes from the held set's own list, never from a request.
        named = f'"{table}"'
        if table in market_snapshots.OVERLAYS:  # what world has not published, never its prices
            named = market_snapshots.pending_table(database, table)
        try:
            return connection.sql(f"SELECT * FROM {named} ORDER BY ALL").to_arrow_table()
        except duckdb.Error:
            return connection.sql(f"SELECT * FROM {named}").to_arrow_table()


def _month_parts(arrow: pa.Table, column: str | None) -> Iterator[tuple[str | None, pa.Table]]:
    """Group the stable table by month without revisiting its database."""
    if column is None or arrow.num_rows <= WHOLE_TABLE_ROWS or column not in arrow.column_names:
        yield None, arrow
        return
    dates = arrow[column]
    if dates.null_count or not (pa.types.is_date(dates.type) or pa.types.is_timestamp(dates.type)):
        yield None, arrow
        return
    months = pc.add(pc.multiply(pc.year(dates), 100), pc.month(dates)).to_numpy(
        zero_copy_only=False
    )
    ordered = bool(np.all(months[1:] >= months[:-1]))
    order = None if ordered else np.argsort(months, kind="stable")
    arranged = months if order is None else months[order]
    cuts: list[int] = (np.flatnonzero(arranged[1:] != arranged[:-1]) + 1).tolist()
    for start, end in pairwise([0, *cuts, arrow.num_rows]):
        year, month = divmod(int(arranged[start]), 100)
        rows = arrow.slice(start, end - start) if order is None else arrow.take(order[start:end])
        yield f"{year:04d}-{month:02d}", rows


def _export_table(
    arrow: pa.Table, target: Path | pa.BufferOutputStream, *, month_column: str | None = None
) -> None:
    pq.write_table(
        arrow,
        target,
        compression="zstd" if month_column is None else "snappy",
        use_dictionary=True if month_column is None else [month_column],
        write_statistics=False,
    )


def _encode_month(arrow: pa.Table, column: str) -> memoryview:
    """Encode a month without creating a file on a content-addressed hit."""
    sink = pa.BufferOutputStream()
    _export_table(arrow, sink, month_column=column)
    return memoryview(sink.getvalue())


def _part_identity(_staging: Path, body: memoryview) -> tuple[str, int]:
    return blake3_digest(body), body.nbytes


class _Captured(NamedTuple):
    """What one capture found: the held set, and what a generation says of its market store."""

    entries: list[BackupEntry]
    absent: list[str]
    monthly_tables: dict[str, int]
    market_format: str | None
    prices: dict[str, world_backup.Prices]
    """What it kept of the prices of each store that has any."""
    record: carried_record.Record | None
    strategy_tables: carried_tables.Held | None
    factors: carried_values.Held | None


def _for_good(path: Path) -> bool:
    """Whether a generation's file is marked as one an upgrade rested on."""
    return path.name.startswith(UPGRADE)


class WorkspaceBackups:
    """Back up one workspace's held state, and restore a generation onto a new directory."""

    def __init__(
        self,
        workspace: Path,
        *,
        workspace_id: str,
        root: Path | None = None,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        """Bind a workspace to its backup root.

        Args:
            workspace: The workspace directory.
            workspace_id: Its identity, the root's directory.
            root: The backup root, else `default_backup_root(workspace_id)`.
            clock: The time a generation is stamped with.

        Raises:
            WorkspaceBackupError: The root lies inside the workspace.
        """
        self.workspace = workspace.resolve()
        self.workspace_id = workspace_id
        self.root = (root or default_backup_root(workspace_id)).resolve()
        if self.root.is_relative_to(self.workspace):
            raise WorkspaceBackupError("workspace_backup.root_inside_workspace")
        self.clock = clock
        self.objects = _Objects(self.root)
        self.pruning_failure: str | None = None  # why the last backup could not prune older ones
        self.pruning_words: dict[str, Any] = {}  # that reason in words

    def bytes_at_most(self, log: HostLog) -> int:
        """What a new generation may write to this root: the workspace's folder, and what the data
        root keeps of it: its results, the tables its strategies were judged on, its filings'
        originals, its prices, and its record and Tasks, which are less than the log they are read
        from.

        Args:
            log: The data root's log.

        Returns:
            The bytes, counted from sizes and rows without reading a body.

        Raises:
            OSError: A folder of the workspace does not read.
        """
        mine = self.workspace_id
        held: int = kept_bytes(log, mine) + carried_tables.bytes_at_most(log, mine)
        held += carried_values.bytes_at_most(mine)
        machine = history.data_root() / "machine"
        written = (machine / "log.sqlite", machine / "log.sqlite-wal")
        held += sum(path.stat().st_size for path in written if path.is_file())
        for file, _ in PRICED.values():
            if (database := self.workspace / file).is_file():
                with closing(open_workspace_database(database, read_only=True)) as reader:
                    held += world_backup.bytes_at_most(reader, mine)
        return folder_bytes(self.workspace) + originals_bytes(self.workspace) + held

    def create(
        self,
        *,
        reason: Literal["DATA_UPDATE", "REQUEST"],
        generations_kept: int = GENERATIONS_KEPT,
        stop: Callable[[], bool] = lambda: False,
        stored: Stored | None = None,
    ) -> BackupGeneration:
        """Back up the held set as one generation, then keep the newest `generations_kept`.

        Args:
            reason: What asked for it: a data update, or a request.
            generations_kept: How many generations to keep, at least one.
            stop: Asked between tables and before each file; True leaves without a generation.
            stored: The carried files an earlier try of this backup stored, and this one adds to.

        Returns:
            The new generation.

        Raises:
            WorkspaceBackupError: The count is below one, the root cannot be written, or a file
                changed while copied.
        """
        if generations_kept < 1:
            raise WorkspaceBackupError("workspace_backup.generations_kept_invalid")
        self._writable_root()
        stored = {} if stored is None else stored
        _BEING_WRITTEN[self.workspace] = {"reason": reason, "since": utc_now().isoformat()}
        try:
            return self._created(reason, generations_kept, stop, stored)
        finally:
            _BEING_WRITTEN.pop(self.workspace, None)

    def _created(
        self,
        reason: Literal["DATA_UPDATE", "REQUEST"],
        generations_kept: int,
        stop: Callable[[], bool],
        stored: Stored,
    ) -> BackupGeneration:
        captured = self._capture(
            lambda path, exported: (
                self.objects.held(path) or self.objects.put_file(path, exported=exported)
            ),
            stop,
            stored,
            read_part=self.objects.put_part,
            read_body=self.objects.put_body,
            read_market_format=True,
        )
        generation = BackupGeneration.seal(
            workspace_id=self.workspace_id,
            workspace_path=str(self.workspace),
            created_at=self.clock(),
            reason=reason,
            entries=tuple(captured.entries),
            absent=tuple(captured.absent),
            monthly_tables=captured.monthly_tables or None,
            market_format=captured.market_format,
            **{
                {"market": "prices"}.get(store, store): kept
                for store, kept in captured.prices.items()
            },
            record=captured.record,
            strategy_tables=captured.strategy_tables,
            factors=captured.factors,
            let_go=tuple(history.let_go_arrays(self.workspace)) or None,
        )
        self._publish(generation)
        try:  # the generation stands, whatever becomes of the older ones
            self._keep(generations_kept)
        except (OSError, ValueError) as error:
            self.note_pruning_failure(error)
        return generation

    def keep_for_good(self, generation: BackupGeneration) -> bool:
        """Mark a generation an upgrade rests on, in its file's name as the machine's is, so that
        no later one removes it.

        Args:
            generation: The verified generation, kept here.

        Returns:
            Whether it is marked; its file may refuse the new name, and it stands as it was then.
        """
        kept, marked = generation.generation_hash, False
        with suppress(OSError):
            for path in (self.root / "generations").glob(f"*-{blake3_hex(kept)[:16]}.json"):
                if kept in path.read_text(encoding="utf-8"):
                    if not _for_good(path):
                        replace_durably(path, path.with_name(UPGRADE + path.name))
                    marked = True
        return marked

    def _publish(self, generation: BackupGeneration, *, for_good: bool = False) -> Path:
        generations = self.root / "generations"
        generations.mkdir(parents=True, exist_ok=True)
        stamp = generation.created_at.strftime("%Y%m%dT%H%M%S%fZ")
        name = f"{stamp}-{blake3_hex(generation.generation_hash)[:16]}.json"
        path: Path = generations / (UPGRADE * for_good + name)
        staged = path.with_suffix(".partial")
        staged.write_text(generation.model_dump_json(indent=1), encoding="utf-8")
        replace_durably(staged, path)
        return path

    def naming(self, inside: str, digests: Iterable[str]) -> int:
        """How many of this directory's generations hold a kept file under `inside`, or a body of
        `digests`."""
        gone = set(digests)
        return sum(self._holding(one, inside, gone) is not None for one in self.generations())

    def forget(self, inside: str, digests: Iterable[str]) -> int:
        """Take the kept files under `inside`, and the bodies of `digests`, out of each generation
        of this directory that holds them: it is sealed again without them, at its own time, and
        restores as before. A stop between leaves the old one beside the new, and the next pass
        finishes. Returns how many were sealed again.

        Args:
            inside: The folder of the workspace's kept files that is forgotten.
            digests: The bodies its files have or had, and nothing else holds.

        Raises:
            WorkspaceBackupError: A generation cannot be read, so nobody can say what it holds.
        """
        gone, sealed = set(digests), 0
        for path, generation in self._all():
            if not self._of_this_folder(generation):
                continue
            without = self._without(generation, inside, gone)
            if without is not None:
                self._publish(without, for_good=_for_good(path))
                path.unlink()
                sealed += 1
        if sealed:
            self._keep(max(1, len(self.generations())))
        return sealed

    def _holding(
        self, generation: BackupGeneration, inside: str, digests: set[str]
    ) -> tuple[list[list[str]] | None, set[str]] | None:
        """The generation's index of kept files without those under `inside`, None where it names
        none of them, and the entries of their bodies; None when it holds neither."""
        folder = f"{inside.rstrip('/')}/"
        index = _KEPT_INDEX
        entries = {entry.path: entry for entry in generation.entries if entry.kind == "FILE"}
        named = []
        if index in entries:
            named = json.loads(self._verified_object(entries[index]).read_bytes())
        left = [[name, digest] for name, digest in named if not name.startswith(folder)]
        gone = digests | {digest for name, digest in named if name.startswith(folder)}
        gone -= {digest for _, digest in left}
        bodies = {(arrays.CARRIED / f"{blake3_filename(one)}.bin").as_posix() for one in gone}
        bodies &= entries.keys()
        if left == named and not bodies:
            return None
        return None if left == named else left, bodies

    def _without(
        self, generation: BackupGeneration, inside: str, digests: set[str]
    ) -> BackupGeneration | None:
        """The generation as it would be had the files been forgotten; None when it holds none."""
        found = self._holding(generation, inside, digests)
        if found is None:
            return None
        left, bodies = found
        kept = [entry for entry in generation.entries if entry.path not in bodies]
        if left is not None:
            with staging_directory(self.root, ".forget-") as staging:
                body = memoryview(json.dumps(left, separators=(",", ":")).encode())
                digest, size = self.objects.put_part(Path(staging) / kept_files.CARRIED, body)
            kept = [
                entry.model_copy(update={"digest": digest, "size": size})
                if entry.path == _KEPT_INDEX
                else entry
                for entry in kept
            ]
        values = {name: getattr(generation, name) for name in type(generation).model_fields}
        del values["generation_hash"]
        return BackupGeneration.seal(**values | {"entries": tuple(kept)})

    def note_pruning_failure(self, error: BaseException) -> None:
        """Keep why older backups could not be pruned, the first of a request's reasons."""
        if self.pruning_failure is None:
            code = public_failure(error, "workspace_backup.pruning_failed")
            self.pruning_failure = code.split(":")[0]
            self.pruning_words = refusal_words(self.pruning_failure)
            if not self.pruning_words and isinstance(error, DataError):
                self.pruning_words = {"detail": str(error)}  # the machine's owner names the file

    def _capture(
        self,
        read_file: Callable[[Path, bool], tuple[str, int]],
        stop: Callable[[], bool],
        stored: Stored,
        *,
        read_part: Callable[[Path, memoryview], tuple[str, int]] | None,
        read_body: Callable[[memoryview], tuple[str, int]],
        read_market_format: bool = False,
    ) -> _Captured:
        """Enumerate the same held set for publication and first-upgrade verification;
        `read_file` is told whether a file is one this capture exported into its staging.
        `stored` holds the carried files already read, which are not carried again. What the move
        to the data root left for the release before it is not of the held set: the data root has
        those rows, and restored they would be asked to move once more."""
        entries: list[BackupEntry] = []
        absent: list[str] = []
        monthly_tables: dict[str, int] = {}
        market_store_format = None
        carried: dict[str, tuple[str, int]] = {}

        def ask() -> None:
            """Before each file is staged or read, so a stop waits for one."""
            if stop():
                raise _Stopped

        def between(files: Iterable[Path]) -> Iterator[Path]:
            """Ask before each file, which a loop over staged ones stages as it is taken."""
            ask()
            for path in files:
                yield path
                ask()

        def place(target: Path, key: object, write: Callable[[], None]) -> None:
            """Read each carried file as soon as it is staged."""
            ask()
            name = target.relative_to(staging).as_posix()
            found = stored.get((name, key))
            if found is None or not self.objects.path(found[0]).is_file():
                write()
                found = stored[name, key] = read_file(target, True)
                target.unlink(missing_ok=True)
            carried[name] = found

        def list_carried() -> None:
            for name in sorted(carried):
                digest, size = carried[name]
                entries.append(BackupEntry(kind="FILE", path=name, digest=digest, size=size))
            carried.clear()

        stays = left(self.workspace)
        whole = tuple(name for name in stays if name.endswith("/"))
        ask()  # as it begins, so who gives way by turns knows how long its first file took
        with staging_directory(self.root, ".export-") as staging_name:
            staging = Path(staging_name)
            # A 0.2.7 store not yet moved onto the log is still its Tasks' authority: it is
            # exported as it is; otherwise the log holds them.
            legacy = self.workspace / TASK_CONTROL_DATABASE
            unmoved = legacy if legacy.is_file() else None
            # The record is read before the Tasks, so no try in it names a Task admitted since.
            said = carried_record.read(history.data_root(), self.workspace_id)
            tasks = {} if unmoved is not None else task_rows(legacy)

            def keep(path: str, month: str | None, rows: pa.Table, body: memoryview) -> None:
                """List one table's rows, or its rows of a month, as the object of their bytes."""
                ask()
                exported = staging / f"{path.rpartition('/')[2]}.parquet"
                digest, size = (read_part or _part_identity)(exported, body)
                if month is not None:
                    monthly_tables[path] = monthly_tables.get(path, 0) + rows.num_rows
                entries.append(
                    BackupEntry(
                        kind="TABLE" if month is None else "TABLE_PART",
                        path=path,
                        digest=digest,
                        size=size,
                        rows=rows.num_rows,
                        month=month,
                    )
                )

            asked = self.workspace / PRICED["asked"][0]
            for store, database, tables in (
                ("market", self.workspace / MARKET_DATABASE, MARKET_ROWS),
                *((("asked", asked, MARKET_ROWS),) if asked.is_file() else ()),
                ("task-control", unmoved, TASK_CONTROL_TABLES),
            ):
                with hold_workspace_database(database) if database is not None else nullcontext():
                    present = set(tables) if database is None else set()
                    universe_tables = {}
                    if database is not None and database.is_file():
                        with closing(open_workspace_database(database, read_only=True)) as reader:
                            present = _existing_tables(database, reader)
                            if store in PRICED:
                                if read_market_format and store == "market":
                                    market_store_format = market_format(reader)
                                if present.issuperset(market_world.UNIVERSE_STAGE_TABLES):
                                    universe_tables = market_world.universe_archive_tables(
                                        database, reader
                                    )
                    for table in tables:
                        ask()
                        if store in PRICED and table in stays:
                            continue
                        if table not in present:
                            if table not in MOVED_TABLES:
                                absent.append(f"{store}/{table}")
                            continue
                        if database is None:
                            arrow = pa.Table.from_pylist(tasks[table])
                        elif table in universe_tables:
                            arrow = universe_tables.pop(table)
                        else:
                            arrow = _read_table(database, table)
                        column = (
                            MARKET_TIME_COLUMNS.get(table)
                            if read_part is not None and store in PRICED
                            else None
                        )
                        table_path = f"{store}/{table}"
                        for month, rows in _month_parts(arrow, column):
                            exported = staging / f"{table}.parquet"
                            if month is None:
                                _export_table(rows, exported)
                                digest, size = read_file(exported, True)
                            else:
                                ask()
                                assert read_part is not None and column is not None
                                digest, size = read_part(exported, _encode_month(rows, column))
                                monthly_tables[table_path] = arrow.num_rows
                            entries.append(
                                BackupEntry(
                                    kind="TABLE" if month is None else "TABLE_PART",
                                    path=table_path,
                                    digest=digest,
                                    size=size,
                                    rows=rows.num_rows,
                                    month=month,
                                )
                            )
            prices = {
                store: kept
                for store in PRICES_OF.values()
                if (kept := self._capture_prices(store, keep))
            }
            ask()
            record = None
            if said is not None:
                record, months = said
                for month, rows in months:
                    body = world_backup.encode(rows)
                    keep(f"{RECORD}/{carried_record.TABLE}", month, rows, body)
            strategy_tables = self._capture_strategy_tables(staging, ask, read_file, entries)
            factors = self._capture_factors(staging, ask, read_file, entries)
            # The lanes the machine holds for the workspace go as a copy carries them: a restore
            # writes them back there, and the Host that opens it moves them onto its log.
            history.carry_arrays(self.workspace, staging, place=place)
            list_carried()
            # Carry the results and Evidence the machine alone keeps.
            history.carry_results(self.workspace, staging, place=place)
            list_carried()
            ask()
            snapshots = history.carry_knowledge_snapshots(self.workspace, staging)
            for path in chain(snapshots, carry_originals(self.workspace, staging, ask=ask)):
                digest, size = read_file(path, True)
                relative = path.relative_to(staging).as_posix()
                entries.append(BackupEntry(kind="FILE", path=relative, digest=digest, size=size))
            for path in between(
                carry_risk_covariance(
                    self.workspace / "research-experiments", staging / "research-experiments"
                )
            ):
                digest, size = read_file(path, True)
                relative = path.relative_to(staging).as_posix()
                entries.append(BackupEntry(kind="FILE", path=relative, digest=digest, size=size))
        held: set[str] = set()
        named_as = {one.path: one for one in named_files(self.workspace)}

        @lru_cache(maxsize=4096)
        def way_out(path: Path) -> Path | None:
            """The first folder or file on a path that leads out of the workspace."""
            if path == self.workspace:
                return None
            return way_out(path.parent) or (path if leads_out(self.workspace, path) else None)

        def take(path: Path, named: Named | None = None) -> None:
            """The one way a file of the workspace reaches the store, whichever pass meets it. One
            that has another name too is read once: the bytes proved are the bytes kept."""
            relative = path.relative_to(self.workspace).as_posix()
            if (outward := way_out(path)) is not None:
                absent.append(outward.relative_to(self.workspace).as_posix())
                return
            if relative in held or relative.startswith(whole):
                return
            if not path.is_file():  # a link to a folder, or one whose target is gone
                if is_link_like(path):
                    absent.append(relative)
                return
            named = named or named_as.get(relative)
            if named is not None and place_of(self.workspace, relative) is None:
                absent.append(relative)
                return
            if path.stat().st_nlink == 1:
                digest, size = read_file(path, False)
            else:
                body = bytearray()
                captured = _digest_file(path, retained=body)
                if not is_what_it_is_called(relative, body, captured, named):
                    absent.append(relative)
                    return
                digest, size = read_body(memoryview(body))
            entries.append(BackupEntry(kind="FILE", path=relative, digest=digest, size=size))
            held.add(relative)

        decisions = self.workspace / DECISIONS_DATABASE
        if decisions.exists():
            ask()
            # In rollback journal mode, the SQLite read transaction keeps the main file
            # stable through hashing and copying. A pending writer cannot commit over it.
            try:
                with (
                    closing(
                        sqlite3.connect(decisions.as_uri() + "?mode=ro", uri=True, timeout=1)
                    ) as reader,
                    storage.transaction(reader, begin="BEGIN"),
                ):
                    reader.execute("SELECT id FROM decision LIMIT 1").fetchone()
                    if reader.execute("PRAGMA journal_mode").fetchone() != ("delete",):
                        raise _unreadable("source")
                    take(decisions)
            except sqlite3.Error as error:
                raise _unreadable("source") from error
        for relative in COPIED:
            ask()
            source = self.workspace / relative
            if not source.exists() or (relative in OWN_FILES and not any(_files(source))):
                absent.append(relative)
                continue
            for path in between(_files(source, links=True)):
                take(path)
        for named in named_as.values():
            at = place_of(self.workspace, named.path)
            if at is None or not at.exists():
                absent.append(named.path)
                continue
            # A folder is a frozen model's authority, or the retrieval models, which are listed.
            for path in between(_files(at) if at.is_file() or named.authority else ()):
                take(path, named)
        for relative in LISTED:
            source = self.workspace / relative
            if not source.exists():
                absent.append(relative)
                continue
            entries.extend(self._listed(source, between, held, absent))
        absent = list(dict.fromkeys(absent))  # both passes may meet a file neither takes
        return _Captured(
            *(entries, absent, monthly_tables, market_store_format, prices, record),
            strategy_tables,
            factors,
        )

    def _capture_factors(
        self,
        staging: Path,
        ask: Callable[[], None],
        read_file: Callable[[Path, bool], tuple[str, int]],
        entries: list[BackupEntry],
    ) -> carried_values.Held | None:
        """List the factor rows the workspace reads, a file a build. A file that another
        generation here holds whole is listed as it stands, and neither read nor written again."""
        inside = f"{carried_values.STORE}/"
        kept = {
            entry.path: entry
            for generation in self.generation_collection()[0]
            for entry in generation.entries
            if entry.path.startswith(inside) and self.objects.whole(entry.digest, entry.size)
        }
        held = carried_values.Held(builds=0, rows=0)
        files = carried_values.read(self.workspace_id, lambda name: inside + name in kept)
        for name, count, rows in files:
            ask()
            entry = kept.get(inside + name)
            if rows is not None:
                written = staging / name
                arrays.write_parquet_file(written, rows, carried_values.distinct(rows))
                digest, size = read_file(written, True)
                entry = BackupEntry(kind="FILE", path=inside + name, digest=digest, size=size)
            assert entry is not None
            entries.append(entry)
            held["builds"] += 1
            held["rows"] += count
        return held if held["builds"] else None

    def _capture_strategy_tables(
        self,
        staging: Path,
        ask: Callable[[], None],
        read_file: Callable[[Path, bool], tuple[str, int]],
        entries: list[BackupEntry],
    ) -> carried_tables.Held | None:
        """List the kept tables the workspace's strategies name, the rows of each once, straight
        from where they lie; one whose bytes are not what they were kept as is left out."""
        universe = market_world.universe_name(self.workspace_id, LIST)
        found = carried_tables.standing(self.workspace_id, universe)
        if found is None:
            return None
        ask()
        index = staging / carried_tables.INDEX
        index.write_bytes(found.written())
        read = {carried_tables.INDEX: read_file(index, True)}
        lacking = []
        for digest, body in found.bodies.items():
            ask()
            size = body.stat().st_size
            kept = (digest, size) if self.objects.whole(digest, size) else read_file(body, False)
            if kept[0] == digest:
                read[carried_tables.body_name(digest)] = kept
            else:
                lacking.append(digest)
        entries.extend(
            BackupEntry(
                kind="FILE", path=f"{carried_tables.STORE}/{name}", digest=digest, size=size
            )
            for name, (digest, size) in sorted(read.items())
        )
        return found.said(lacking)

    def _capture_prices(
        self, store: str, keep: Callable[[str, str | None, pa.Table, memoryview], None]
    ) -> world_backup.Prices | None:
        """Keep one store's prices, a part at a time; what a generation says of them. After the
        store's own tables: what a publish took from them since stands in the selection."""
        members = store not in PRICED
        file, named = PRICED["market" if members else store]
        database = self.workspace / file
        if not database.is_file():
            return None
        with closing(open_workspace_database(database, read_only=True)) as reader:
            read = world_backup.read_members if members else world_backup.read
            if (found := read(reader, self.workspace_id)) is None:
                return None
            prices, parts = found
            rows = "members-world" if members else named
            for part in parts:
                body = world_backup.encode(part.rows)
                keep(f"{rows}/{world_backup.name(part)}", part.month, part.rows, body)
            return prices

    def _writable_root(self) -> None:
        """Make the root and show it takes a file before anything is exported into it.

        A root this Host cannot create or write -- an application-data directory a sandbox
        denies -- is refused by name, its way on a root named by `ALPHALATTICE_BACKUP_ROOT`.

        Raises:
            WorkspaceBackupError: `workspace_backup.root_unwritable`.
        """
        try:
            self.root.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryFile(dir=self.root, prefix=".write-probe-"):
                pass
        except OSError as error:
            raise WorkspaceBackupError("workspace_backup.root_unwritable") from error

    def _listed(
        self,
        source: Path,
        between: Callable[[Iterable[Path]], Iterator[Path]],
        held: set[str],
        absent: list[str],
    ) -> Iterator[BackupEntry]:
        """A listed directory's entries by digest: a content-addressed child by its name. Its
        files are taken through `between`, which asks for a stop before each. One all of whose
        files the backup has `held` is not listed. Links are named among the `absent`."""
        if is_link_like(source):
            absent.append(source.relative_to(self.workspace).as_posix())
            return
        for child in sorted(source.iterdir()):
            if not child.exists() or is_link_like(child):
                absent.append(child.relative_to(self.workspace).as_posix())
                continue
            paths: list[Path] = []
            for path in between(_files(child, links=True)):
                if is_link_like(path):
                    absent.append(path.relative_to(self.workspace).as_posix())
                else:
                    paths.append(path)
            if paths and held.issuperset(
                path.relative_to(self.workspace).as_posix() for path in paths
            ):
                continue
            named = blake3_from_filename(child.name) if child.is_dir() else None
            size, digest = 0, integrity_blake3()
            for path in between(paths):
                size += path.stat().st_size
                if named is None:
                    digest.update(path.relative_to(child).as_posix().encode("utf-8") + b"\0")
                    digest.update(_digest_file(path).encode("ascii"))
            yield BackupEntry(
                kind="LISTED",
                path=child.relative_to(self.workspace).as_posix(),
                digest=named or tagged_blake3(digest),
                size=size,
            )

    def _of_this_folder(self, generation: BackupGeneration) -> bool:
        """Whether a generation was taken of this workspace's folder, or of the place where it held
        its project's questions before its first work moved it here."""
        taken = Path(generation.workspace_path)
        return taken == self.workspace or held_questions_of(taken, self.workspace)

    def generations(self) -> tuple[BackupGeneration, ...]:
        """This workspace directory's kept generations, the newest first.

        Returns:
            The generations the root keeps for this directory.
        """
        return tuple(value for _, value in self._all() if self._of_this_folder(value))

    def generation_collection(
        self,
    ) -> tuple[tuple[BackupGeneration, ...], tuple[dict[str, str], ...]]:
        """Read the backup-list collection without hiding one unreadable record.

        This partial scan is only for the person-facing backup listing. Restore without an exact
        selector continues to use the strict `_all` path, so an unreadable generation cannot be
        treated as absent when choosing the newest; pruning keeps every object while one stands.

        Returns:
            This workspace directory's readable generations newest first, and one refusal per
            unreadable file. For conventionally named files the hash field is only the 16-hex
            filename prefix, not a verified generation hash.
        """
        folder = self.root / "generations"
        paths: list[Path] = []
        try:
            for path in folder.iterdir():
                if path.name.endswith(".json"):
                    paths.append(path)
        except FileNotFoundError:
            if not paths:
                return (), ()
            # The directory changed during enumeration; keep observed rows and name the unknown
            # remainder rather than presenting a complete listing.
            paths.append(Path("generations"))
        except OSError:
            # The directory itself may have more unreadable children than have been enumerated.
            # Keep any rows already read and name the collection boundary's unknown remainder.
            paths.append(Path("generations"))
        readable: list[BackupGeneration] = []
        refusals: list[dict[str, str]] = []
        for path in sorted(paths):
            if path == Path("generations"):
                refusals.append(self._generation_file_refusal(path.name))
                continue
            try:
                value = self._read_if_kept(path)
            except WorkspaceBackupError as error:
                refusals.append(
                    {
                        "status": "REFUSED",
                        "failure_code": public_failure(
                            error, "workspace_backup.generation_unreadable"
                        ),
                        "generation_file": path.name,
                    }
                )
                continue
            except (OSError, ValueError, TypeError):
                refusals.append(self._generation_file_refusal(path.name))
                continue
            if value is not None and self._of_this_folder(value):
                readable.append(value)
        return (
            tuple(sorted(readable, key=lambda value: value.created_at, reverse=True)),
            tuple(refusals),
        )

    def _read_if_kept(self, path: Path) -> BackupGeneration | None:
        """A listed generation; None once a backup that ends meanwhile has pruned it."""
        try:
            return self._read_generation(path)
        except FileNotFoundError:
            return None

    @staticmethod
    def _generation_file_refusal(name: str) -> dict[str, str]:
        """Name one unverified backup-root file without claiming its sealed contents."""
        row = {
            "status": "REFUSED",
            "failure_code": "workspace_backup.generation_unreadable",
            "generation_file": name,
        }
        stem = Path(name).stem
        suffix = stem.rsplit("-", 1)[-1]
        if len(suffix) == 16 and all(character in "0123456789abcdef" for character in suffix):
            row["generation_hash"] = BLAKE3_TAG + suffix
        return row

    @staticmethod
    def _read_generation(path: Path, *, earlier_selector: str | None = None) -> BackupGeneration:
        payload = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(payload, dict) and payload.get("kind") == "WorkspaceBackupGeneration":
            seal = payload.get("generation_hash")
            if (
                isinstance(seal, str)
                and len(seal) == 64
                and set(seal) <= _HEX
                and (earlier_selector is None or seal == earlier_selector)
            ):
                raise WorkspaceBackupError("workspace_backup.generation_before_blake3")
        if earlier_selector is not None:
            # An earlier selector only identifies a refusal from the matching earlier header.
            raise WorkspaceBackupError("workspace_backup.generation_not_found")
        return cast(BackupGeneration, BackupGeneration.model_validate(payload))

    def _all(self) -> list[tuple[Path, BackupGeneration]]:
        folder = self.root / "generations"
        if not folder.is_dir():
            return []
        found = [(path, self._read_generation(path)) for path in folder.glob("*.json")]
        return sorted(found, key=lambda pair: pair[1].created_at, reverse=True)

    def _keep(self, generations_kept: int) -> None:
        """Prune this folder's generations past the newest `generations_kept`, then every object no
        generation names. One an upgrade rested on (`keep_for_good`) is neither pruned nor counted.
        One that cannot be read may name any object, so while it stands the objects all stay;
        `generation_collection` lists it with its reason."""
        readable, unread = [], False
        for path in (self.root / "generations").iterdir():  # glob would hide a folder unread
            if path.suffix != ".json":
                continue
            try:
                readable.append((path, self._read_generation(path)))
            except (OSError, ValueError, TypeError):
                unread = True
        # Only this directory's generations are pruned: a copy never evicts the original's.
        mine = [
            pair for pair in readable if self._of_this_folder(pair[1]) and not _for_good(pair[0])
        ]
        mine.sort(key=lambda pair: pair[1].created_at, reverse=True)
        pruned = {path for path, _ in mine[generations_kept:]}
        for path in pruned:
            path.unlink()
        if unread:
            return
        named = {
            blake3_filename(entry.digest)
            for path, generation in readable
            if path not in pruned
            for entry in generation.entries
            if entry.kind != "LISTED"
        }
        for path in list(self.objects.root.rglob("*")) if self.objects.root.is_dir() else []:
            if path.is_file() and path.name not in named:
                path.unlink()

    def _generation(self, generation_hash: str | None) -> BackupGeneration:
        """The kept generation a hash names, whole or by its beginning.

        `backup list` shows each hash's beginning, so a restore takes it as shown: the one
        kept generation it begins, an exact hash first; two that share it are refused by name.
        """
        if generation_hash is None:
            kept = self.generations()
            if not kept:
                raise WorkspaceBackupError("workspace_backup.generation_not_found")
            return kept[0]
        folder = self.root / "generations"
        try:
            paths = sorted(folder.glob("*.json"))
        except OSError as error:
            raise WorkspaceBackupError("workspace_backup.generation_not_found") from error
        prefix = generation_hash.removeprefix(BLAKE3_TAG)
        earlier = prefix == generation_hash
        if (
            not (len(prefix) == 64 if earlier else 1 <= len(prefix) <= 64)
            or not set(prefix) <= _HEX
        ):
            raise WorkspaceBackupError("workspace_backup.generation_not_found")
        requested_prefix = prefix[:16]
        candidates = []
        for path in paths:
            suffix = path.stem.rsplit("-", 1)[-1]
            if (
                len(suffix) == 16
                and all(character in "0123456789abcdef" for character in suffix)
                and suffix.startswith(requested_prefix)
            ):
                candidates.append(path)
        found: list[BackupGeneration] = []
        unreadable = False
        earlier_format: WorkspaceBackupError | None = None
        for path in candidates:
            try:
                value = self._read_generation(
                    path, earlier_selector=generation_hash if earlier else None
                )
            except WorkspaceBackupError as error:
                if str(error) == "workspace_backup.generation_before_blake3":
                    earlier_format = error
                continue
            except (OSError, ValueError, TypeError):
                unreadable = True
                continue
            # A full hash names its body wherever it was taken; a prefix stays this folder's,
            # since copies of one workspace share its id.
            if value.generation_hash == generation_hash or (
                self._of_this_folder(value) and value.generation_hash.startswith(generation_hash)
            ):
                found.append(value)
        exact = [value for value in found if value.generation_hash == generation_hash]
        if exact:
            # A full validated content hash selects this exact body even if an unrelated damaged
            # file shares the truncated filename prefix.
            return exact[0]
        if earlier_format is not None:
            raise earlier_format
        if earlier:
            raise WorkspaceBackupError("workspace_backup.generation_not_found")
        if unreadable:
            # A short selector cannot be proven unique while a matching filename is unreadable.
            raise WorkspaceBackupError("workspace_backup.generation_unreadable")
        if len(found) > 1:
            raise WorkspaceBackupError("workspace_backup.generation_ambiguous")
        if not found:
            raise WorkspaceBackupError("workspace_backup.generation_not_found")
        return found[0]

    def verify(
        self, *, generation_hash: str | None = None, current: bool = False
    ) -> BackupGeneration:
        """Verify sealed bytes; first-upgrade admission also compares the current held set.

        Current verification exports only temporary table snapshots. It publishes no generation,
        stores no object and prunes nothing; historical restore verification stays unchanged. The
        newest that reads is compared: it holds what stands now, whatever lies unread beside it.
        """
        if current and generation_hash is None:
            if not (readable := self.generation_collection()[0]):
                raise WorkspaceBackupError("workspace_backup.generation_not_found")
            chosen = readable[0]
        else:
            chosen = self._generation(generation_hash)
        if chosen.workspace_id != self.workspace_id:
            raise WorkspaceBackupError("workspace_backup.generation_invalid")
        for entry in chosen.entries:
            if entry.kind != "LISTED":
                self._verified_object(entry)
        if current:
            found = self._capture(
                lambda path, _exported: (_digest_file(path), path.stat().st_size),
                lambda: False,
                {},
                read_part=_part_identity if chosen.monthly_tables is not None else None,
                read_body=lambda body: (blake3_digest(body), body.nbytes),
            )
            if (
                chosen.entries != tuple(found.entries)
                or chosen.absent != tuple(found.absent)
                or (chosen.monthly_tables or {}) != found.monthly_tables
            ):
                raise WorkspaceBackupError("workspace_backup.generation_invalid")
        return chosen

    def _verified_object(self, entry: BackupEntry, *, retained: bytearray | None = None) -> Path:
        """Prove the backup object, retaining the proved bytes when a restore needs them."""
        source = self.objects.path(entry.digest)
        if (
            not source.is_file()
            or _digest_file(source, kind="object", retained=retained) != entry.digest
        ):
            raise WorkspaceBackupError("workspace_backup.object_invalid")
        return source

    def restore(self, target: Path, *, generation_hash: str | None = None) -> dict[str, object]:
        """Write one generation onto a new directory.

        Args:
            target: A directory that does not exist yet, or is empty.
            generation_hash: The generation to restore, whole or by the beginning `backup
                list` shows; the newest when absent.

        Returns:
            What was written and what is only listed.

        Raises:
            WorkspaceBackupError: No such generation, a beginning two generations share, the
                target holds files or lies in the backup root, or an object's bytes changed.
        """
        target = target.resolve()
        if target.is_relative_to(self.root) or target == self.workspace:
            raise WorkspaceBackupError("workspace_backup.restore_target_invalid")
        if target.is_mount():  # a volume's own root is replaced by no rename
            raise WorkspaceBackupError("workspace_backup.restore_target_is_volume")
        if _occupied(target) and not _beside(target).exists():
            raise WorkspaceBackupError("workspace_backup.restore_target_not_empty")
        with _restoring(target) as built:  # what a stopped restore left beside it is gone now
            if _occupied(target):  # read under the lock: another restore may just have ended
                raise WorkspaceBackupError("workspace_backup.restore_target_not_empty")
            chosen = self._generation(generation_hash)
            # A whole hash selects a generation from any folder: it must be this workspace's.
            if chosen.workspace_id != self.workspace_id:
                raise WorkspaceBackupError("workspace_backup.generation_invalid")
            answer = self._restore_generation(built, chosen)
            _flush(built)
            _publish_folder(built, target)
        return answer | {"target": str(target)}

    def _restore_monthly_tables(self, chosen: BackupGeneration, held: Path) -> set[str]:
        """Write each monthly table's parts back as the one table they were; their names."""
        groups: dict[str, list[BackupEntry]] = {}
        for entry in chosen.entries:
            if entry.kind == "TABLE_PART" and entry.path.partition("/")[0] in PRICED:
                groups.setdefault(entry.path, []).append(entry)
        for path, entries in groups.items():
            store, _, table = path.partition("/")
            column = MARKET_TIME_COLUMNS[table]
            try:
                parts = [self._read_month_part(entry, column) for entry in entries]
                combined = pa.concat_tables(parts)
                if combined.num_rows != (chosen.monthly_tables or {})[path]:
                    raise WorkspaceBackupError("workspace_backup.generation_invalid")
                if len(parts) > 1:
                    combined = combined.sort_by(
                        [(name, "ascending") for name in combined.column_names]
                    )
            except (pa.ArrowException, KeyError) as error:
                raise WorkspaceBackupError("workspace_backup.object_invalid") from error
            (held / store).mkdir(parents=True, exist_ok=True)
            _export_table(combined, held / store / f"{table}.parquet")
        return set(groups)

    def _read_month_part(self, entry: BackupEntry, column: str) -> pa.Table:
        body = bytearray()
        self._verified_object(entry, retained=body)
        table = arrays.parquet_table(memoryview(body))
        dates = table[column]
        if len(body) != entry.size or table.num_rows != entry.rows or dates.null_count:
            raise WorkspaceBackupError("workspace_backup.object_invalid")
        ends = pc.min_max(dates).as_py()
        if any(
            not hasattr(value, "year") or f"{value.year:04d}-{value.month:02d}" != entry.month
            for value in ends.values()
        ):
            raise WorkspaceBackupError("workspace_backup.object_invalid")
        return table

    def _restore_generation(self, target: Path, chosen: BackupGeneration) -> dict[str, object]:
        """Write the generation whole into the empty folder `target`, each body proved there."""
        for prices in chosen.priced().values():
            if prices is not None:
                world_backup.known_form(prices["format"])
        if chosen.record is not None:
            carried_record.known_form(chosen.record["format"])
        files = [entry for entry in chosen.entries if entry.kind == "FILE"]
        named = [one for one in files if one.path.startswith(f"{carried_tables.STORE}/")]
        factors = [one for one in files if one.path.startswith(f"{carried_values.STORE}/")]
        for entry in files:
            if entry not in named and entry not in factors:
                self._restore_file(entry, target / entry.path)
        _refuse_made_here(target)
        held = target / "held-state"
        held.mkdir()
        for entry in factors:
            self._restore_file(entry, resolve_confined(held, entry.path))
        strategy_tables = self._restore_strategy_tables(target, chosen, named)
        held_tables = self._restore_monthly_tables(chosen, held)
        tables = len(held_tables)
        task_control: list[BackupEntry] = []
        for entry in chosen.entries:
            if entry.path.partition("/")[0] in {*PRICES_OF, RECORD} and entry.kind in {
                "TABLE",
                "TABLE_PART",
            }:
                month = "" if entry.month is None else f"/{entry.month}"
                written = resolve_confined(held, f"{entry.path}{month}.parquet")
                written.parent.mkdir(parents=True, exist_ok=True)
                self._restore_body(written, entry)
                continue
            if entry.kind != "TABLE":
                continue
            held_tables.add(entry.path)
            store, table = entry.path.split("/", 1)
            if store == "task-control":
                self._verified_object(entry)  # its rows are read from the backup itself
                task_control.append(entry)
            else:
                written = held / store / f"{table}.parquet"
                written.parent.mkdir(parents=True, exist_ok=True)
                self._restore_body(written, entry)
            tables += 1
        if task_control:
            self._restore_task_control(target, task_control)
        self._refuse_other_content(target, chosen)
        left_out = _restore_market_store(target, chosen)
        record = target / carried_record.FOLDER
        lone = [] if chosen.record is None else carried_record.without_cause(record)
        (held / "generation.json").write_text(chosen.model_dump_json(indent=1), encoding="utf-8")
        listed = {entry.path for entry in chosen.entries if entry.kind == "LISTED"}
        # A file of a listed folder is told as the folder: what a lacking one names is not known.
        missing = sorted(
            {
                next((one for one in listed if path.startswith(f"{one}/")), path)
                for path in unproved(
                    target, apart=listed | {model_store.WORKSPACE_RETRIEVAL_DIRECTORY}
                )
            }
        )
        return {
            "status": "RESTORED_WITH_FILES_MISSING" if missing else "RESTORED",
            **({"detail": FILES_MISSING, "missing_files": missing} if missing else {}),
            **_retrieval_models(target),
            "generation_hash": chosen.generation_hash,
            "created_at": chosen.created_at.isoformat(),
            "files": len(files),
            "tables": tables,
            "absent": sorted(
                set(chosen.absent)
                | {
                    f"{store}/{table}"
                    for store, names in (
                        ("market", MARKET_TABLES),
                        ("task-control", TASK_CONTROL_TABLES),
                    )
                    for table in names
                    if f"{store}/{table}" not in held_tables
                }
            ),
            "listed": [
                entry.model_dump(mode="json") for entry in chosen.entries if entry.kind == "LISTED"
            ],
            "own_files": OWN_FILES_HELD if _made_to_hold_own(chosen) else NO_OWN_FILES_HELD,
            "prices": NO_PRICES_HELD if chosen.prices is None else PRICES_HELD,
            "asked_prices": NO_ASKED_HELD if chosen.asked is None else ASKED_HELD,
            "past_members": NO_MEMBERS_HELD if chosen.members is None else MEMBERS_HELD,
            "factors": NO_FACTORS_HELD if chosen.factors is None else FACTORS_HELD,
            **_record_held(chosen.record),
            "strategy_tables": _tables_said(strategy_tables),
            **({"events_without_their_cause": lone} if lone else {}),
            **({"columns_left_out": left_out} if left_out else {}),
            "limitations": [
                "HELD_STATE_ONLY_THE_REST_IS_REBUILT",
                "MARKET_TABLES_AS_PARQUET_FOR_THE_MARKET_STORE_REBUILD"
                if chosen.prices is None
                else "PRICES_ARE_READ_FROM_THE_FIRST_START_ON",
                "LISTED_ENTRIES_ARE_RECAPTURED_OR_REINSTALLED",
            ],
        }

    def _restore_strategy_tables(
        self, target: Path, chosen: BackupGeneration, entries: list[BackupEntry]
    ) -> carried_tables.Held | None:
        """Write the kept tables strategies stand on for the first Host to name (`admit`); what is
        held of them. Rows that are not what they were stored as are left out by name, and the
        rest goes on."""
        if chosen.strategy_tables is None:
            return None
        folder = target / carried_tables.FOLDER
        folder.mkdir(parents=True)
        lacking = set()
        for entry in entries:
            written = resolve_confined(folder, PureWindowsPath(entry.path).name)
            try:
                self._restore_body(written, entry)
            except WorkspaceBackupError:
                if written.name == carried_tables.INDEX:
                    raise
                written.unlink(missing_ok=True)
                lacking.add(entry.digest)
        return carried_tables.without(folder, chosen.strategy_tables, lacking)

    def _refuse_other_content(self, target: Path, chosen: BackupGeneration) -> None:
        """Refuse the restore while the folder is not published yet, when the data root it opens
        on holds one of the generation's prices or events with another content. A root that cannot
        be named or read refuses at the workspace's first start, before any of them is written."""
        held = [store for store, prices in chosen.priced().items() if prices is not None]
        if not held and chosen.record is None:
            return
        try:
            opens_in, _ = resolve_workspace_data_root(recorded_data_root(target))
        except (WorkspaceDataRootRefusal, OSError):
            return
        for store in held:
            folder = (
                world_backup.FOLDERS[PRICED[store][0]] if store in PRICED else world_backup.MEMBERS
            )
            world_backup.refuse_unfit(target / folder, opens_in)
        if chosen.record is not None:
            carried_record.refuse_unfit(target / carried_record.FOLDER, opens_in)

    def _restore_file(self, entry: BackupEntry, target: Path) -> None:
        """Restore a saved body. Reuse a live Alpha name only after proving the linked bytes."""
        # Imported at use: the Alpha store reaches the adapter families, never loaded at start.
        from alphalattice.investment.alpha_research.experiments import (  # lazy: adapters
            development_artifacts,
        )

        relative = Path(entry.path)
        live = self.workspace / relative
        try:
            share = (
                development_artifacts.AlphaDevelopmentArtifactStore.is_shared_lifecycle_json(
                    relative
                )
                and live.is_file()
                and resolved_path(live) == path_spelling(live)
            )
        except OSError:
            share = False
        if not share:
            target.parent.mkdir(parents=True, exist_ok=True)
            self._restore_body(target, entry)
            return
        expected = bytearray()
        self._verified_object(entry, retained=expected)
        if link_body(
            live,
            target,
            equal_to=memoryview(expected),
            equal_to_digest=entry.digest,
            reuse_only=True,
        ):
            return
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(expected)

    def _restore_body(self, target: Path, entry: BackupEntry) -> None:
        """Copy one object, and prove it by the bytes written."""
        source = self.objects.path(entry.digest)
        if not source.is_file():
            raise WorkspaceBackupError("workspace_backup.object_invalid")
        if _copy_file(source, target, kind="object") != entry.digest:
            raise WorkspaceBackupError("workspace_backup.object_invalid")

    def _restore_task_control(self, target: Path, entries: list[BackupEntry]) -> None:
        """Write the Tasks back as a 0.2.7 Task Control store, each table filled by name; the
        restored workspace's first open moves them onto the log its process holds.

        Every Task of the generation is written, whatever a log holds today: the folder may open
        on another data root, or on another computer. A Task the opening root's log holds already
        is left out there, by that open, from its own rows (`task_control.upgrade`)."""
        database = target / TASK_CONTROL_DATABASE
        create_0_2_7_store(database)
        connection = open_workspace_database(database, read_only=False)
        try:
            for entry in entries:
                table = entry.path.split("/", 1)[1]
                if table not in TASK_CONTROL_TABLES:
                    raise WorkspaceBackupError("workspace_backup.table_not_held")
                if not entry.rows:
                    continue  # an empty table's file names no columns to insert by
                connection.execute(_insert_rows(table, self.objects.path(entry.digest)))
        finally:
            connection.close()


def lost_generation(workspace: Path, workspace_id: str) -> str | None:
    """The generation to restore again, where a restore left this folder without Tasks of it that
    the log it would open on lacks too; None where no Task is lost.

    A restore of 0.3.1 or earlier left out each Task the log of its day held, so its folder opens
    beside that log alone; the same generation restored again has them all."""
    kept = json.loads((workspace / "held-state" / "generation.json").read_text(encoding="utf-8"))
    held = sum(one.get("rows") or 0 for one in kept["entries"] if one["path"] == _HELD_TASKS)
    tries = carried_record.tasks_of_tries(workspace / carried_record.FOLDER)
    here = stored_tasks(workspace)
    if len(here) < held or tries - here:
        here |= set(logged_tasks(workspace_id))
    return str(kept["generation_hash"]) if len(here) < held or tries - here else None


def _occupied(target: Path) -> bool:
    return target.exists() and any(target.iterdir())


def _beside(target: Path) -> Path:
    """Where a restore onto `target` is built: a folder next to it, so on its volume, that holds no
    workspace's own files at its top and so reads as none."""
    return target.with_name(f".{target.name}.restoring")


@contextmanager
def _restoring(target: Path) -> Iterator[Path]:
    """The empty folder a restore onto `target` fills before it is renamed there. Its own folder
    beside the target holds a lock, which one restore at a time takes, and a mark that names the
    target, written before anything else; what a stopped restore left is removed by that mark, and
    a folder without it is no restore's and is left alone. What it built, then its mark, go while
    it still holds the lock, whose own file goes last."""
    beside = _beside(target)
    lock, mark = beside / f"restore{LOCK_SUFFIX}", beside / "restore.json"
    named = json.dumps({"kind": "WorkspaceRestore", "target": str(target)})
    beside.mkdir(parents=True, exist_ok=True)
    found = {path.name for path in beside.iterdir()}
    if found and lock.name not in found:
        raise WorkspaceBackupError("workspace_backup.restore_leftover_unknown")
    ours = False
    try:
        with ExitStack() as holding:
            owner = WorkspaceLock(lock)
            try:
                holding.enter_context(owner)
            except WorkspaceConflictError as error:
                raise WorkspaceBackupError("workspace_backup.restore_running") from error
            if not owner.stands():  # the restore that held it was just ending
                raise WorkspaceBackupError("workspace_backup.restore_running")
            others = {path.name for path in beside.iterdir()} - {lock.name, "restore.partial"}
            if others and (not mark.is_file() or mark.read_text(encoding="utf-8") != named):
                raise WorkspaceBackupError("workspace_backup.restore_leftover_unknown")
            ours = True
            holding.callback(_clear_restore, beside, lock, mark)
            staged = mark.with_suffix(".partial")
            staged.write_text(named, encoding="utf-8")
            replace_durably(staged, mark)
            built = beside / "workspace"
            if built.exists():
                shutil.rmtree(built)
            built.mkdir()
            yield built
    finally:  # Windows removes no open file, so there the lock's goes once it is closed
        if ours and os.name == "nt":
            _remove_lock(beside, lock)


def _clear_restore(beside: Path, lock: Path, mark: Path) -> None:
    """Under a restore's lock, remove what it built, then the mark by which the next one would;
    a file that will not go keeps the mark, and so the folder."""
    built = beside / "workspace"
    shutil.rmtree(built, ignore_errors=True)
    if built.exists():
        return
    with suppress(OSError):
        mark.with_suffix(".partial").unlink(missing_ok=True)
        mark.unlink(missing_ok=True)
    if os.name != "nt":
        _remove_lock(beside, lock)


def _remove_lock(beside: Path, lock: Path) -> None:
    """Remove a restore's lock and folder once nothing else is there. Windows refuses to remove
    a lock file another restore has opened since, and the folder is then that one's."""
    with suppress(OSError):
        if [path.name for path in beside.iterdir()] == [lock.name]:
            lock.unlink()
            beside.rmdir()


def _flush(folder: Path) -> None:
    """Make every file a restore wrote, and its name, durable. A body it linked is already."""
    for directory, _, names in folder.walk(top_down=False):
        for name in names:
            path = directory / name
            if path.stat().st_nlink == 1:
                sync_body(path)
        fsync_directory(directory)


def _publish_folder(built: Path, target: Path) -> None:
    """Give the built folder its target's name, over the empty folder that may stand there."""
    empty = target.is_dir()
    try:
        rename_folder(built, target, delays=DURABLE_REPLACE_DELAYS)
    except ReplaceBlocked as error:
        if empty:
            target.mkdir(exist_ok=True)
        raise WorkspaceBackupError("workspace_backup.restore_blocked") from error


ATTEMPT: Final = Path("runtime") / "backup" / "last-automatic-attempt.json"
"""The last automatic backup's outcome, kept in the workspace, where a backup root it could
not write would not hold it."""

_BEING_WRITTEN: Final[dict[Path, dict[str, str]]] = {}
"""The backup this process writes now of each workspace: what asked for it, and since when."""


def restore_from_root(
    workspace: Path,
    target: Path,
    *,
    workspace_id: str | None = None,
    generation_hash: str | None = None,
    root: Path | None = None,
) -> dict[str, object]:
    """Restore a generation from the backup root alone, with no Host.

    The workspace may be lost or unservable, as a restored one usually is: its identity is
    ``workspace_id`` when given, else its manifest's, and the generations restored from are the
    ones recorded for its directory.

    Args:
        workspace: The directory the backup was made of; it need not exist any more.
        target: A directory that does not exist yet, or is empty.
        workspace_id: The workspace's identity, when its manifest cannot be read.
        generation_hash: The generation to restore; the newest when absent.
        root: The backup root, else `default_backup_root(workspace_id)`.

    Returns:
        What was written and what is only listed.

    Raises:
        WorkspaceBackupError: No identity was given and the manifest cannot be read, or as
            `WorkspaceBackups.restore` raises.
    """
    if workspace_id is None:
        try:
            workspace_id = read_research_workspace_manifest(workspace).workspace_id
        except (ResearchWorkspaceError, OSError, ValueError) as error:
            raise WorkspaceBackupError("workspace_backup.workspace_id_required") from error
    return WorkspaceBackups(workspace, workspace_id=workspace_id, root=root).restore(
        target, generation_hash=generation_hash
    )


def root_bytes(root: Path) -> int:
    """The bytes a backup root holds: its generations and the objects they name. A file that a
    backup being written moves or prunes meanwhile counts nothing."""
    held = 0
    for path in _files(root) if root.is_dir() else ():
        with suppress(FileNotFoundError):
            held += path.stat().st_size
    return held


def keep_machine_backups(backups: WorkspaceBackups) -> None:
    """Hold the machine's data-root backups to their bound, as each new one does. The generation
    `backups` has just made stands whatever becomes of them: a failure is named beside it, unless
    its own older ones could not be pruned either, which is named first."""
    try:
        keep_generations(default_backup_root("machine"))
    except (DataError, OSError, ValueError) as error:
        backups.note_pruning_failure(error)


def machine_backups() -> dict[str, Any]:
    """The machine's data-root backups, which an upgrade makes: their root, bytes and kept
    generations, newest first; each new one keeps the newest MACHINE_KEPT."""
    root = default_backup_root("machine")
    return {
        "backup_root": str(root),
        "bytes": root_bytes(root),
        "kept": MACHINE_KEPT,
        "generations": [
            {
                "generation": path.name,
                "created_at": datetime.fromtimestamp(made, UTC).isoformat(),
            }
            for path, made in generations_made(root)
        ],
    }


def missing_workspaces() -> list[dict[str, Any]]:
    """The missing workspaces the person may let go (`history.missing_workspaces`), each with the
    bytes its backups hold (`_backup_bytes`). One whose every result another workspace holds too is
    among them, though its deletion releases none; one with no result and no backup has nothing to
    let go."""
    rows = history.missing_workspaces()
    found = [row | {"backup_bytes": _backup_bytes(row["workspace_id"])} for row in rows]
    return [row for row in found if row["results"] or row["backup_bytes"] != 0]


def delete_missing(offered: dict[str, Any], plan_hash: str) -> bool:
    """Record a missing workspace deleted on the person's yes to what they were `offered`, a row of
    `missing_workspaces`. False when its backups are no longer as they were told, as on a drive
    that was away and is back, or when the log or the folder says otherwise
    (`history.delete_missing`)."""
    workspace_id = offered["workspace_id"]
    waits = any(row["workspace_id"] == workspace_id for row in history.missing_workspaces())
    if waits and _backup_bytes(workspace_id) != offered["backup_bytes"]:
        return False
    recorded: bool = history.delete_missing(offered, plan_hash)
    return recorded


def _backup_bytes(workspace_id: str) -> int | None:
    """The bytes a workspace's backups hold, 0 without any. None when they cannot be read now: the
    backup root is on a drive that is away, or it or a folder in it refuses the read."""

    try:
        base = backup_root()
        if workspace_id not in os.listdir(base):
            return 0
        try:
            root: Path = resolve_confined(base, workspace_id, reject_existing_hardlink=False)
        except (WorkspaceSecurityError, ValueError):
            return 0  # a link at its place, which a removal never follows
        if not S_ISDIR(root.stat().st_mode):
            return 0
        held: int = sum(
            path.lstat().st_size
            for path in workspace_files(root)
            if not path.name.endswith(LOCK_SUFFIX)
        )
        return held
    except OSError:
        return None


def collect_removed_backups() -> list[str]:
    """The backup owner's collection, in the Host's idle time: each workspace whose last folder
    is gone is recorded missing, and one whose folder is back within REMOVED_GRACE active
    (`history.mark_missing`); then the backups of every workspace a person had deleted go. A
    missing one keeps them. Each try is admitted in the log unit that re-reads the workspace's
    status and folder, before any file goes; a first try records its `workspace.backups_pruned`
    receipt there, durably, with the generations and bytes it removes and the backup root they
    are in. A removal that fails stops the collection; a later one resumes each root under that
    root's own receipt from the same deletion, and a root without one is a removal of its own.
    Only workspaces this data root's log knows are read, each as one confined folder of the
    backup root: a backup folder of another data root's workspace, or a file at a backup path, is
    never touched.

    Returns:
        The workspaces whose backups went.
    """
    history.mark_missing()
    pruned = []
    for workspace_id, receipts in history.deleted_workspaces(PRUNED):
        root = _removal_root(workspace_id)
        if root is None or not root.is_dir():
            continue  # an id that names no folder of the backup root, or nothing left to remove
        receipt = next((each for each in receipts if each.get("root") == str(root)), None)
        resumed = receipt is not None  # this removal's receipt for this root keeps its counts
        if receipt is None:  # a first try at this root
            files = list(_files(root))
            generations = sum(1 for path in files if path.parent.name == "generations")
            size = sum(f.stat().st_size for f in files)
            receipt = {"generations": generations, "bytes": size, "root": str(root)}
            history.define(
                "event_type", PRUNED, "A removed workspace's backups went.", _PRUNED_SPEC
            )
        if not history.admit_removal(workspace_id, PRUNED, receipt, resumed=resumed):
            continue  # opened again, or its folder is back: at this try, as at the first
        try:
            shutil.rmtree(root)
        except OSError:
            break  # the collection stops; the next one finishes this admitted removal
        pruned.append(workspace_id)
    return pruned


def _removal_root(workspace_id: str) -> Path | None:
    """A workspace's backup root as one confined child of the backup root, through the
    workspace path authority (no `.`, `..`, separator or link); None for an id that names none."""
    if len(Path(workspace_id).parts) != 1:
        return None
    try:
        root: Path = resolve_confined(backup_root(), workspace_id, reject_existing_hardlink=False)
    except (WorkspaceSecurityError, ValueError, OSError):
        return None
    return root


def record_backup_failure(
    workspace: Path, error: BaseException | None, *, at: datetime, pruning: str | None = None
) -> None:
    """Record the last automatic backup's outcome in the workspace.

    A refusal leaves standing whether an update passed the backup over; a backup made clears it.

    Args:
        workspace: The workspace directory.
        error: What refused the backup; None when it was made.
        at: When it was attempted.
        pruning: Why a backup that was made could not prune the older ones, if so.
    """
    code = None if error is None else str(getattr(error, "failure_code", "") or error)
    _record_attempt(
        workspace,
        "BACKED_UP" if error is None else "FAILED",
        None if code is None else code.split(":")[0][:200],
        at,
        pruning,
        passed_over=error is not None and _passed_over(last_automatic_attempt(workspace) or {}),
    )


def defer_automatic_backup(workspace: Path, *, at: datetime) -> None:
    """Record that a data update's backup waits for the Host's idle time.

    The update publishes without it; `take_automatic_backup` takes it once no Task runs or may
    start now (a deferred Task, or one queued behind a held place, writes nothing until its own
    command runs), in this Host or the next. The next update does not wait for it. One that this
    update has passed over is marked so in the same write, until a whole one is made: where a Host
    is stopped while it copies each time, the first stage of the update after takes it
    (`settle_automatic_backup`). An earlier failure stands beside it as `earlier`, at its own time.

    Args:
        workspace: The workspace directory.
        at: When the update deferred it.
    """
    last = last_automatic_attempt(workspace) or {"status": "BACKED_UP"}
    owed, earlier = last.get("status") != "BACKED_UP", last.get("earlier")
    if last.get("status") == "FAILED":
        earlier = {name: last.get(name) for name in ("failure_code", "at")}
    _record_attempt(workspace, "PENDING", None, at, passed_over=owed, earlier=earlier)


def take_automatic_backup(
    workspace: Path,
    *,
    clock: Callable[[], datetime],
    gate: WorkspaceMutationGate,
    tasks_waiting: Callable[[], bool],
    stop: Callable[[], bool],
    stored: Stored | None = None,
) -> bool:
    """Take a waiting automatic backup in the Host's idle time, at below-normal priority, after
    the collection of removed workspaces' backups (`collect_removed_backups`).

    It checks for Tasks before idle work and again under the writer gate. New Task admissions
    need the same gate, so the copy checkpoints can yield to its waiters or to Host shutdown.
    The copy is consistent by the gate alone: every write is whole under it.

    Args:
        workspace: The workspace directory.
        clock: The time the generation and its outcome are stamped with.
        gate: The workspace's mutation gate.
        tasks_waiting: Whether a Task runs or may start now; its end is the next take.
        stop: Whether the Host is stopping.
        stored: The carried files this backup stored before it yielded, kept by the Host until
            the backup finishes, fails or is stopped.

    Returns:
        Whether the backup still waits only for another writer that held or awaited the gate:
        that writer's release of the gate is its next take (`WorkspaceMutationGate.after_release`).
    """

    def should_stop() -> bool:
        return gate.has_waiters() or stop()

    def pending() -> bool:
        return (last_automatic_attempt(workspace) or {}).get("status") == "PENDING"

    try:
        if stop() or tasks_waiting():
            return False
        if gate.has_waiters():
            return True
        with below_normal_thread(), gate_subject("WORKSPACE_BACKUP"):
            collect_removed_backups()
            if not pending():
                return False
            outcome = _take(
                workspace,
                clock=clock,
                gate=gate,
                stop=should_stop,
                wait_seconds=1.0,
                tasks_waiting=tasks_waiting,
                due=frozenset({"PENDING"}),
                stored=stored,
            )
        return outcome is _YIELDED and not stop()
    finally:
        if stored and (stop() or not pending()):
            stored.clear()


def settle_automatic_backup(
    workspace: Path, *, clock: Callable[[], datetime], gate: WorkspaceMutationGate
) -> str | None:
    """Take the last update's backup in an update, where it had failed or an update before this
    one has passed it over.

    One that waits for the first time is left to the Host's idle time: no update waits for a copy
    that nothing has refused. One passed over is due whether its record says so or, as an earlier
    release's, says nothing of it; where it fails here the update goes on, and the record keeps
    why. The copy gives way between files to each who waits for the gate, then goes on with what
    it stored: the update waits for its end. Each turn reads the tables again before its first new
    file, so it gives way only once it has copied for as long as that took: however many ask, the
    whole costs about twice what it costs when nobody does.

    Args:
        workspace: The workspace directory.
        clock: The time the generation and its outcome are stamped with.
        gate: The workspace's mutation gate.

    Returns:
        The failure code a backup that had failed still ends with; None when it succeeded, none
        was due, or it was one passed over.

    Raises:
        HostStopping: The Host stops; the backup is left at its next file and still owed.
        ExecutionStopped: The update is cancelled; the backup is left as at a stop.
    """
    last = last_automatic_attempt(workspace) or {}
    waits = last.get("status") == "PENDING"
    if not (last.get("status") == "FAILED" or (waits and _passed_over(last))):
        return None
    stored: Stored = {}
    before = 0
    began: float | None = None
    first: float | None = None  # when this turn's first new file was stored

    def gives_way() -> bool:
        nonlocal began, first
        if stop_requested() or stop_reason() is not None:
            return True
        now = monotonic()
        began = now if began is None else began
        if first is None and len(stored) > before:
            first = now
        return first is not None and now - first >= first - began and gate.has_waiters()

    def turn() -> str | None:
        nonlocal before, began, first
        before, began, first = len(stored), None, None
        return _take(
            workspace,
            clock=clock,
            gate=gate,
            stop=gives_way,
            wait_seconds=30.0,
            due=frozenset({str(last.get("status"))}),
            stored=stored,
        )

    outcome = turn()
    while outcome is _YIELDED:  # each turn stores more, so it ends with the last file
        if (reason := stop_reason()) is not None:
            raise ExecutionStopped(reason)
        checkpoint()
        gate.let_in(1.0)  # who waited takes the free gate before this asks for it again
        outcome = turn()
    return None if waits else outcome


def _passed_over(last: Mapping[str, object]) -> bool:
    """Whether a whole update has gone by a backup that is not made; so is one whose record does
    not say, as 0.3.3.1 left it."""
    return last.get("passed_over") is not False


class _Stopped(Exception):
    """The backup was left waiting: a Task waits, the Host closes, or the gate stays busy."""


_YIELDED = "workspace_backup.yielded"
"""`_take`'s answer when another writer held or awaited the gate: the backup still waits."""


def _take(
    workspace: Path,
    *,
    clock: Callable[[], datetime],
    gate: WorkspaceMutationGate,
    stop: Callable[[], bool],
    wait_seconds: float,
    due: frozenset[str],
    tasks_waiting: Callable[[], bool] | None = None,
    stored: Stored | None = None,
) -> str | None:
    """Copy under the gate, once the attempt read again under it is still `due`, and record its
    outcome under the same hold: an idle take and an update's settle never both copy, and neither
    reads an attempt PENDING that the other has copied. None when it was taken or nothing was due,
    `_YIELDED` when a writer held or awaited the gate, else the failure code it recorded."""
    try:
        with gate.try_hold(timeout_seconds=wait_seconds):
            try:
                with (
                    WorkspaceDatabase(workspace).retain(read_only=False),
                    span("copy", "held_state_backup"),
                ):
                    if (last_automatic_attempt(workspace) or {}).get("status") not in due:
                        return None
                    if tasks_waiting is not None and tasks_waiting():
                        return None
                    backups = WorkspaceBackups(
                        workspace,
                        workspace_id=read_research_workspace_manifest(workspace).workspace_id,
                        clock=clock,
                    )
                    backups.create(reason="DATA_UPDATE", stop=stop, stored=stored)
            except (_Stopped, TimeoutError):
                raise
            except Exception as error:
                record_backup_failure(workspace, error, at=clock())
                return str((last_automatic_attempt(workspace) or {}).get("failure_code"))
            record_backup_failure(workspace, None, at=clock(), pruning=backups.pruning_failure)
            return None
    except (_Stopped, TimeoutError):
        return _YIELDED


def _record_attempt(
    workspace: Path,
    status: str,
    code: str | None,
    at: datetime,
    pruning: str | None = None,
    *,
    passed_over: bool = False,
    earlier: object = None,
) -> None:
    path = workspace / ATTEMPT
    path.parent.mkdir(parents=True, exist_ok=True)
    payload: dict[str, object] = {"status": status, "failure_code": code, "at": at.isoformat()}
    if status != "BACKED_UP":
        payload["passed_over"] = passed_over
    if earlier:
        payload["earlier"] = earlier
    if pruning is not None:
        payload["pruning_failure_code"] = pruning
    staged = path.with_suffix(".partial")
    staged.write_text(json.dumps(payload, sort_keys=True), encoding="utf-8")
    replace_durably(staged, path)


def last_automatic_attempt(workspace: Path) -> dict[str, object] | None:
    """The last automatic backup's recorded outcome, if one was attempted.

    Args:
        workspace: The workspace directory.

    Returns:
        Its status, failure code and time, why older generations were not pruned, if so, and
        of one not made whether a whole update passed it over; None when none was attempted.
    """
    path = workspace / ATTEMPT
    if not path.is_file():
        return None
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(value, dict):
            return value
    except (OSError, ValueError):
        pass
    # What that attempt came to is unknown, so it reads as failed: the next update takes one.
    written = datetime.fromtimestamp(path.stat().st_mtime, UTC)
    code = "workspace_backup.attempt_unreadable"
    return {"status": "FAILED", "failure_code": code, "at": written.isoformat()}


def _way_back(backups: WorkspaceBackups, newest: BackupGeneration) -> dict[str, Any]:
    """The command that restores the newest generation, which needs no workspace that opens."""
    given = ("--workspace-id", backups.workspace_id, "--root", str(backups.root))
    parts = [*command_prefix(), "backup", "restore", "--dir", "<new directory>", *given]
    said = {"restore_command": join([*parts, "--generation", newest.generation_hash], shell())}
    return said | for_one_shell(said)


def backup_answer(backups: WorkspaceBackups, generation: BackupGeneration | None) -> dict[str, Any]:
    """The answer a backup request gives: the root and every kept generation, briefly.

    Args:
        backups: The workspace's backups.
        generation: The generation this request made, if it made one.

    Returns:
        The answer.
    """
    writing = _BEING_WRITTEN.get(backups.workspace)
    automatic = last_automatic_attempt(backups.workspace)
    if automatic is not None and automatic.get("failure_code"):
        # The automatic backup's refusal reads in words, with its way on, as a request's does.
        automatic = {**automatic, **refusal_words(str(automatic["failure_code"]))}
    elif automatic is not None and isinstance(earlier := automatic.get("earlier"), dict):
        words = refusal_words(str(earlier.get("failure_code")))
        automatic = {**automatic, "earlier": {**earlier, **words}}
    readable_generations, refusals = backups.generation_collection()
    body = {
        "status": "BACKED_UP" if generation is not None else "READ",
        "backup_root": str(backups.root),
        "bytes": root_bytes(backups.root),
        "last_automatic_attempt": automatic,
        "generation_hash": None if generation is None else generation.generation_hash,
        "generations": [
            {
                "generation_hash": value.generation_hash,
                "created_at": value.created_at.isoformat(),
                "reason": value.reason,
                "files": sum(entry.kind == "FILE" for entry in value.entries),
                "tables": len(
                    {entry.path for entry in value.entries if entry.kind in {"TABLE", "TABLE_PART"}}
                ),
                "listed": sum(entry.kind == "LISTED" for entry in value.entries),
                "absent": list(value.absent),
                "let_go": dict(Counter(body.use for body in value.let_go or ())),
                "record_holds": None if value.record is None else value.record["holds"],
                "strategy_tables": _tables_said(value.strategy_tables),
            }
            for value in readable_generations
        ],
        **(_way_back(backups, readable_generations[0]) if readable_generations else {}),
        "machine_backups": machine_backups(),
    }
    if writing is not None and generation is None:
        body["being_written"] = writing
    if backups.pruning_failure is not None:  # beside the generation it was made with
        code = backups.pruning_failure
        body["pruning"] = {"status": "FAILED", "failure_code": code, **backups.pruning_words}
    if refusals:
        body["refusals"] = [
            {
                **row,
                "detail": (
                    f"Backup-root record {row['generation_file']} could not be verified; its "
                    "sealed identity, workspace association and suitability for restore are "
                    "unknown. Read `workspace show` and `backup list`. If a listed verified "
                    "generation is appropriate, restore that full hash with `alphalattice backup "
                    "restore --dir <new directory> --generation <verified generation hash> "
                    "--workspace-id <workspace id> --root <backup root>`. Do not select this "
                    "unverified file by its filename prefix."
                ),
                "next_requests": {
                    "workspace": {"operation": "WORKSPACE_SHOW"},
                    "backups": {"operation": "WORKSPACE_BACKUPS"},
                },
            }
            if row["failure_code"] == "workspace_backup.generation_unreadable"
            else {**row, **refusal_words(row["failure_code"])}
            for row in refusals
        ]
    return body


__all__ = [
    "COPIED",
    "GENERATIONS_KEPT",
    "LISTED",
    "MARKET_ROWS",
    "MARKET_TABLES",
    "PRUNED",
    "REMOVED_GRACE",
    "TASK_CONTROL_TABLES",
    "BackupEntry",
    "BackupGeneration",
    "WorkspaceBackupError",
    "WorkspaceBackups",
    "backup_answer",
    "collect_removed_backups",
    "default_backup_root",
    "defer_automatic_backup",
    "delete_missing",
    "keep_machine_backups",
    "last_automatic_attempt",
    "missing_workspaces",
    "record_backup_failure",
    "root_bytes",
    "settle_automatic_backup",
    "take_automatic_backup",
]
