"""One process-scoped writer session for a local AlphaLattice workspace."""

from __future__ import annotations

import faulthandler
import logging
import platform
import sys
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager, nullcontext
from dataclasses import dataclass, field
from datetime import datetime
from functools import partial
from pathlib import Path
from threading import Lock
from typing import Any, BinaryIO, Final
from uuid import uuid4

from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.domain_contracts import spawn
from alphalattice.capabilities.domain_contracts.environment import recorded_environment
from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.capabilities.domain_contracts.project_layout import installation
from alphalattice.control.observation_runtime.telemetry.process_metrics import (
    ProcessCapacityError,
    busy_logical_processors,
    resident_memory_pressure,
    worker_processes,
)
from alphalattice.control.product_host.composition.research_workspace import named_workspace_id
from alphalattice.control.product_host.composition.resource_estimates import gate_for
from alphalattice.control.product_host.composition.task_kinds import RESEARCH_EXPERIMENT_TASK_KIND
from alphalattice.control.product_host.storage.backup import WorkspaceBackups
from alphalattice.control.product_host.storage.inventory import storage_capacity_scope
from alphalattice.control.task_control.child import (
    child_calls,
    install_memory_check,
    warm_child_workers,
)
from alphalattice.control.task_control.contracts import (
    TaskExecutionCompatibility,
    TaskLifecycle,
    TaskRecord,
)
from alphalattice.control.task_control.ledger import SubmittingAgent
from alphalattice.control.task_control.queue import read_queue_setting, running_places
from alphalattice.control.task_control.registry import (
    DuckDbTaskControlRegistry,
    resolve_task_control_database,
)
from alphalattice.control.task_control.runner import TaskControlRunner, TaskDomainAdapter
from alphalattice.control.task_control.scratch import own_task_scratch, reclaim_task_scratch
from alphalattice.control.workspace_runtime.database import (
    ASKED_NAMES_DATABASE_FILENAME,
    WORKSPACE_MARKET_DATA_DATABASE_FILENAME,
    market_projection_owner,
    release_idle_workspace_databases,
    retain_workspace_database,
)
from alphalattice.control.workspace_runtime.mutation_gate import WorkspaceMutationGate
from alphalattice.control.workspace_runtime.network_access import (
    network_access,
    workspace_permits,
)
from alphalattice.control.workspace_runtime.reader_threads import (
    apply_reader_threads,
    clear_reader_threads,
    release_unused_reader_memory,
)
from alphalattice.control.workspace_runtime.verified_facts import VerifiedRun
from alphalattice.control.workspace_runtime.writer_lease import WorkspaceWriterLease
from alphalattice.evidence.alternative_evidence.runtime.execution import (
    TASK_LEASES,
    CpuBudgetStore,
    LeaseRank,
    TaskReaderExecution,
    below_normal_thread,
    machine_load,
    memory_reading,
    platform_identity,
    process_priority,
)
from alphalattice.evidence.alternative_evidence.storage import world as evidence_world
from alphalattice.foundation.data_layer import carried_record, carried_tables, history
from alphalattice.foundation.data_layer.backup import verify_data_root
from alphalattice.foundation.data_layer.history import open_history
from alphalattice.foundation.data_layer.history_carried_results import CarriedCheck
from alphalattice.foundation.data_layer.history_runtime import start_log_reader
from alphalattice.foundation.data_layer.history_startup import recover_open_reviews
from alphalattice.foundation.data_layer.history_surfaces import (
    ALPHA_CANDIDATE_SCORE,
    ALPHA_SECTOR_EMA,
    ALPHA_SELECTED_SCORE,
)
from alphalattice.foundation.data_layer.upgrade import UpgradeRunner
from alphalattice.foundation.feature_engine.storage import carried_values
from alphalattice.foundation.market_data_ops.storage import market_snapshots, world, world_backup
from alphalattice.interface.local_application.cli_contract import REQUEST_PROVENANCE
from alphalattice.interface.local_application.thin_cli import (
    ABORT_INSTANCE_PREFIX,
    host_abort_path,
    host_end_receipt,
)
from alphalattice.kernel.clock import utc_now
from alphalattice.kernel.execution import KeptWorkerAdmission, install_kept_worker_admission
from alphalattice.kernel.resources import (
    budget_cores,
    cpu_width,
    current_allowed_logical_processors,
    current_resource_lease,
    task_resource_lifetime,
    worker_width,
    workspace_cpu_ceiling,
)

PORTFOLIO_PUBLIC_RUNTIME_FILENAME = "portfolio-public-task-checkpoints.sqlite"

_DAILY_ADVANCEMENT = "portfolio_public_watermark_advancement"
"""The Daily's Task, whose data stage builds the new sessions' Features in the Task's worker,
and to whose lease a running Task gives way (`TaskCpuLeases`)."""

_MODEL_TRAINING = "model_training_input_preparation"
"""The Task that warms the strategy's training workers at its resource entry."""


def lease_rank(task: TaskRecord) -> LeaseRank:
    """The Daily's Task is `daily` in the Host's lease, so a running Task gives way to it."""
    return "daily" if task.task_kind == _DAILY_ADVANCEMENT else "ordinary"


_TASK_READER_POLICY = Lock()


_LOG = logging.getLogger(__name__)


_KEPT_WIDTHS: dict[object, int | str] = {}
"""Each running Task's kept-worker width, taken at its grant from the reading the grant decides
on (`TASK_LEASES.lease`'s reserve), or why the Host's tree could not be read then: its lease
reserves it and its workers start within it, so the ledger and the workers count one figure."""


def _width_beside(tree: tuple[int, int] | str | None, capacity: int) -> int | str:
    """How many of `capacity` kept workers the Host's tree has room for beside what this
    reading of the one meter holds (`spawn.kept_worker_room`), all of them while no budget is
    configured; else why the tree could not be read whole."""
    if isinstance(tree, str):
        return tree
    return capacity if tree is None else min(capacity, spawn.kept_worker_room(tree[0]))


def _admit_kept_workers(minimum: int = 2) -> KeptWorkerAdmission | None:
    lease = current_resource_lease()
    if lease is None:
        return None
    capacity = worker_processes(cpu_width(), inline_if_full=minimum == 1)
    if capacity == 0:
        return None
    granted = _KEPT_WIDTHS.get(lease.holder)
    tree = _host_tree()  # read again now: the grant's room may have gone since
    if isinstance(granted, int) and isinstance(tree, tuple):
        # Its own kept workers already count within the width it was granted.
        tree = (max(0, tree[0] - granted * spawn.kept_worker_bytes()), tree[1])
    fresh = _width_beside(tree, capacity)
    admitted = fresh if granted is None else granted
    for figure in (admitted, fresh):
        if isinstance(figure, str):
            _LOG.warning("spawn.kept_workers_unread: %s", figure)
            raise ProcessCapacityError("spawn.kept_workers_unread")
    assert isinstance(admitted, int) and isinstance(fresh, int)
    fit = min(capacity, admitted, fresh)
    width = worker_width(fit) if fit else 0  # worker_width reads 0 as no request
    if width < minimum <= worker_width(capacity):  # the cores admit them; the tree's room does not
        _LOG.warning("spawn.kept_workers_unfittable: admitted=%s minimum=%s", admitted, minimum)
        raise ProcessCapacityError("spawn.kept_workers_unfittable")
    return KeptWorkerAdmission(width, child_calls) if width >= minimum else None


def install_task_worker_admission() -> None:
    """Expose admitted Task workers to reusable owners through the execution port, and bind the
    memory meter that keeps or retires spare ones and keeps the Tasks admitted within the Host
    tree's budget."""
    install_kept_worker_admission(_admit_kept_workers)
    install_memory_check(resident_memory_pressure)
    if (memory := spawn.host_tree_memory()) is not None:
        memory.read_bytes = _held_bytes  # the one reading its Tasks and buffers share
    TASK_LEASES.bind_tree_memory(spawn.host_tree_memory)


def _held_bytes() -> int | str | None:
    """What the Host's tree holds, as the one meter reads it, or why that sum is incomplete;
    None when it could not be read."""
    reading = memory_reading()
    if reading is None:
        return None
    if reading["unread"]:  # its sum omits what those live processes hold
        return f"the Host's tree read is incomplete: {len(reading['unread'])} processes unread"
    return int(reading["private_bytes"])


def _apply_task_reader_policy() -> int:
    """Apply the remaining Tasks' grant or release the idle workspace readers."""
    with _TASK_READER_POLICY:
        widest = TASK_LEASES.widest()
        if widest is None:
            clear_reader_threads()
            release_idle_workspace_databases()
            return 1  # No Task remains to use the DuckDB grant.
        threads: int = apply_reader_threads(widest)
        return threads


def tree_reservation(task_kind: str, admitted: int | str) -> int:
    """What a Task of this kind reserves of the Host tree's budget while it runs
    (`TASK_LEASES.bind_tree_memory`): a research experiment its admitted kept workers at one
    worker's registered bytes, none when its tree could not be read (its workers then refuse
    by that reason); another kind reserves none, and what it holds counts as the meter reads it."""
    if task_kind != RESEARCH_EXPERIMENT_TASK_KIND or isinstance(admitted, str):
        return 0
    return admitted * spawn.kept_worker_bytes()


def _host_tree() -> spawn.TreeReading:
    """What the Host's tree holds, as the one meter reads it, and its budget; None while no
    budget is configured; else why the budget or the reading could not be read, which stops
    the admission it decides and is never taken for an absent budget."""
    try:
        budget = spawn.tree_memory("host").budget_bytes
    except (OSError, LookupError, ValueError) as error:
        return f"the Host's tree budget could not be read ({error})"
    return spawn.held_within(budget, _held_bytes)


def _reserve_refusal() -> str | None:
    """Why the machine admits no Task beside the ones running: available memory below the OS
    reserve; else None. An ordinary Task's room in the Host's tree is the lease's
    (`TASK_LEASES.bind_tree_memory`)."""
    return "available memory is below the OS reserve" if resident_memory_pressure() else None


def _memory_refusal() -> str | None:
    """Why memory admits the Daily's Task beside the ones running, or None: available memory
    must stay above the OS reserve, and the Host's tree must keep room within its budget for
    what a study beside the running ones adds: the kept workers this one reading has room for
    (`_width_beside`)."""
    if (refused := _reserve_refusal()) is not None:
        return refused
    tree = _host_tree()
    if tree is None or isinstance(tree, str):
        return tree
    held, budget = tree
    study = _width_beside(tree, worker_processes(cpu_width()))
    assert isinstance(study, int)  # a readable tree
    if held + study * spawn.kept_worker_bytes() > budget:
        return f"the Host's tree holds {held} of its {budget} bytes"
    return None


def _finish_task_readers() -> None:
    """Return free Arrow allocations after the Task's grant and idle readers have ended."""
    _apply_task_reader_policy()
    release_unused_reader_memory()


def verify_upgrade_backups(
    root: Path,
    workspaces: tuple[Path, ...],
    recorded: dict[str, Any] | None = None,
    *,
    machine_generation: Path,
    workspace_backups: tuple[WorkspaceBackups, ...],
) -> dict[str, Any]:
    """The production seam verifies the exact pre-upgrade roots without publishing backups, and
    marks each workspace's generation as one to keep for good; a mark that is refused is said, and
    stops nothing.

    The Host binds generation/repositories with functools.partial. Missing, mismatched or
    damaged backups refuse through their existing owners before any family step begins.
    """
    machine = recorded["machine"] if recorded is not None else None
    if machine is not None and machine["generation"] != str(machine_generation.resolve()):
        raise DataError(
            "The machine generation differs from the recorded pre-upgrade backup; "
            "supply that generation before resuming.",
            code="upgrade.refused",
        )
    manifest = verify_data_root(
        machine_generation,
        source=root,
        pre_upgrade_head=machine["head"] if machine is not None else None,
    )
    backups = {value.workspace: value for value in workspace_backups}
    if set(backups) != {path.resolve() for path in workspaces}:
        raise DataError(
            "A verified backup for every upgrade workspace is required; include each workspace.",
            code="upgrade.refused",
        )
    saved = (
        {row["workspace"]: row for row in recorded["workspaces"]} if recorded is not None else {}
    )
    generations = []
    for path, value in sorted(backups.items()):
        prior = saved.get(str(path)) if recorded is not None else None
        if recorded is not None and (
            prior is None
            or prior["root"] != str(value.root)
            or prior["workspace_id"] != value.workspace_id
        ):
            raise DataError(
                "The workspace backup authority differs from its recorded pre-upgrade "
                "generation; use that backup repository before resuming.",
                code="upgrade.refused",
            )
        chosen = (
            value.verify(generation_hash=prior["generation"])
            if prior is not None
            else value.verify(current=True)
        )
        generations.append(
            dict(
                kept_for_good=value.keep_for_good(chosen),
                workspace=str(path),
                workspace_id=value.workspace_id,
                root=str(value.root),
                generation=chosen.generation_hash,
            )
        )
    return dict(
        machine=dict(generation=str(machine_generation.resolve()), head=manifest["head"]),
        workspaces=generations,
    )


def _reads_provider_series(workspace: Path) -> bool:
    """Whether this workspace's features read the provider's own adjusted closes."""
    from ..research_authoring.feature_activations import (  # lazy: a new selection asks
        workspace_feature_catalog,
    )

    return workspace_feature_catalog(workspace).reads_provider_series


def carried_result_checks() -> dict[str, CarriedCheck]:
    """Each result type a copy carries, with its owner's proof that a carried body is the one its
    digest names; a Host's history runs it before admitting the body (`open_history`)."""

    def execution_outcome(workspace: Path, digest: str, profile: Any, table: Any) -> None:

        # Only a carried outcome needs its numerical artifact reader.
        from ....foundation.causal_outcomes.execution.artifacts import (  # lazy: on use
            carried_chunk_check,
        )

        carried_chunk_check(workspace, digest, profile, table)

    def portfolio_benchmark(workspace: Path, digest: str, profile: Any, table: Any) -> None:

        # Only a copied benchmark needs the portfolio-input reader.
        from ....capabilities.portfolio_inputs.benchmark import (  # lazy: on use
            carried_benchmark_check,
        )

        carried_benchmark_check(workspace, digest, profile, table)

    def portfolio_execution_series(workspace: Path, digest: str, profile: Any, table: Any) -> None:

        from ....investment.portfolio_strategy_lab.publication import (  # lazy: copied row
            portfolio_ledger,
        )

        portfolio_ledger.carried_series_check(workspace, digest, profile, table)

    def portfolio_report_holding(workspace: Path, digest: str, profile: Any, table: Any) -> None:

        from ....investment.portfolio_strategy_lab.publication import (  # lazy: copied row
            portfolio_ledger,
        )

        portfolio_ledger.carried_holding_check(workspace, digest, profile, table)

    def risk_return(workspace: Path, digest: str, profile: Any, table: Any) -> None:

        from ....investment.risk_research.surfaces import returns  # lazy: a copied chunk

        returns.carried_chunk_check(workspace, digest, profile, table)

    def tradability(workspace: Path, digest: str, profile: Any, table: Any) -> None:

        from ....capabilities.portfolio_inputs.tradability import surface  # lazy: a copied chunk

        surface.carried_chunk_check(workspace, digest, profile, table)

    def session_mark(workspace: Path, digest: str, profile: Any, table: Any) -> None:

        from ....foundation.market_data_ops.publication import session_marks  # lazy: copied

        session_marks.carried_chunk_check(workspace, digest, profile, table)

    def current_alpha_score(_workspace: Path, digest: str, profile: Any, table: Any) -> None:
        from ....capabilities.domain_contracts import arrow_identity  # lazy: carried Alpha scores

        content = arrow_identity.canonical_hash_with_rows(
            {"identity": profile["identity"], "schema": str(table.schema.remove_metadata())},
            key="rows",
            table=table,
        )
        if content != digest:
            raise ValueError("current Alpha score content changed")

    def sector_ema(_workspace: Path, digest: str, _profile: Any, table: Any) -> None:
        from ....investment.sector_research.models import legacy_excess_ema  # lazy: carried EMA

        if legacy_excess_ema.sector_ema_table_content_hash(table) != digest:
            raise ValueError("alpha_research.sector_ema_surface_readback_mismatch")

    return {
        "execution_outcome": execution_outcome,
        "risk_return": risk_return,
        "tradability_decision": tradability,
        "tradability_execution": tradability,
        "session_mark": session_mark,
        "portfolio_benchmark": portfolio_benchmark,
        "portfolio_execution_series": portfolio_execution_series,
        "portfolio_report_holding": portfolio_report_holding,
        ALPHA_CANDIDATE_SCORE: current_alpha_score,
        ALPHA_SELECTED_SCORE: current_alpha_score,
        ALPHA_SECTOR_EMA: sector_ema,
    }


_RESTORED: Final = (
    carried_record.FOLDER,
    *world_backup.FOLDERS.values(),
    world_backup.MEMBERS,
    carried_tables.FOLDER,
    carried_values.FOLDER,
)
"""The folders a restore leaves in a workspace, for the first Host that opens it."""


def _publish_market_writes(root: Path, workspace_id: str) -> None:
    """Publish committed writes left by an earlier Task or written outside the Host."""
    for store in (WORKSPACE_MARKET_DATA_DATABASE_FILENAME, ASKED_NAMES_DATABASE_FILENAME):
        world.publish_pending(root / store, workspace_id)


def _open_records(
    root: Path,
    gate: WorkspaceMutationGate,
    workspace_id: str | None,
    *,
    before_upgrade: bool = False,
) -> DuckDbTaskControlRegistry:
    """Open Tasks and admit the restored records around them under the caller's lease.

    Before planning an upgrade, take in the market rows the backup carried. Ordinary pending
    market writes wait until the serving session opens, after planning has read the file bytes.
    """
    if workspace_id is not None:
        # A restored workspace's prices come first, then its record with its Tasks, as their
        # registry opens; the record is refused before any of it is written.
        carried_record.refuse_unfit(root / carried_record.FOLDER, history.data_root())
        world_backup.admit(root, workspace_id)
    registry = DuckDbTaskControlRegistry(
        resolve_task_control_database(root),
        gate=gate,
        submitted_by=_submitting_agent,
        workspace_id=workspace_id,
    )
    if workspace_id is not None:
        if not before_upgrade:
            _publish_market_writes(root, workspace_id)
        # after the prices, or each table would read as older than its own market
        carried_tables.admit(root, workspace_id)
        carried_values.admit(root, workspace_id)
        runtime = root / "runtime"
        evidence_world.admit(runtime / "artifacts", runtime / "evidence-knowledge", workspace_id)
    return registry


@dataclass
class WorkspaceApplicationSession:
    """The one lease, gate, Task registry, and the runners' runtime file."""

    @dataclass(frozen=True, slots=True)
    class RestoredOpening:
        """The records and writer authority opened before a restored Host checks its upgrade."""

        writer_lease: WorkspaceWriterLease
        mutation_gate: WorkspaceMutationGate
        task_control_registry: DuckDbTaskControlRegistry
        workspace_id: str | None

    workspace: Path
    writer_lease: WorkspaceWriterLease
    mutation_gate: WorkspaceMutationGate
    task_control_registry: DuckDbTaskControlRegistry
    runtime_path: Path
    processor: str
    scratch_epoch: str
    scratch_cleanup: dict[str, object]
    host_instance: str | None = None
    _abort_recording: tuple[Path, BinaryIO] | None = field(default=None, init=False, repr=False)
    verified_run: VerifiedRun = field(default_factory=VerifiedRun, init=False, repr=False)
    """The center's proofs this session's Tasks share while their files' identity and stamp hold."""

    @staticmethod
    def open_history(
        workspace_id: str,
        workspace: Path,
        clock: Callable[[], datetime],
        *,
        defer_review_recovery: bool = False,
    ) -> None:
        """Open Host history with the workspace's network control at the export boundary: a
        loopback receiver asks the workspace's control alone, any other its whole network access."""
        open_history(
            workspace_id,
            workspace.name,
            workspace,
            can_export=lambda loopback: (
                workspace_permits(workspace, clock())
                if loopback
                else network_access(workspace, now=clock()).allowed
            ),
            carried_checks=carried_result_checks(),
            defer_review_recovery=defer_review_recovery,
            provider_series=partial(_reads_provider_series, workspace),
            duckdb_threads=workspace_cpu_ceiling(
                CpuBudgetStore(workspace / "runtime").read().cpu_budget
            ),
        )

    @staticmethod
    def complete_history_opening() -> None:
        """Recover saved reviews before a fully admitted Host serves requests."""
        recover_open_reviews()

    def execute_admitted(
        self,
        task: TaskRecord,
        adapter: TaskDomainAdapter,
        clock: Callable[[], datetime],
        expected_task_hash: str | None = None,
        *,
        warm_workers: Callable[[TaskRecord], bool | None] | None = None,
    ) -> TaskRecord | None:
        """Run or recover one admitted Task. A worker decision of None waits for the next stage."""
        if task.lifecycle not in {TaskLifecycle.QUEUED, TaskLifecycle.RECOVERY_REQUIRED}:
            return None
        gate = gate_for(self.workspace)
        start: Callable[[], None] | None = None

        @contextmanager
        def resources(record: TaskRecord) -> Iterator[None]:
            nonlocal start
            with self.task_resources(record, clock) as start:
                yield

        def work_boundary() -> None:
            # No item in flight: the Task may give its cores to the Daily's Task and wait for
            # them; the runner then reads its cancel, time limit and the Host's stop.
            if TASK_LEASES.yield_at_work_item(admits=lambda: _memory_refusal() is None):
                _apply_task_reader_policy()

        def stage_gate(record: TaskRecord) -> str | None:
            nonlocal start
            refused = gate.stage_refusal(record)
            if refused is None and TASK_LEASES.widen_at_work_item():
                _apply_task_reader_policy()
            if refused is None and start is not None:
                # The runner has claimed the Task and owns child-start recovery here.
                decision = True if warm_workers is None else warm_workers(record)
                if decision is not None:
                    # Preparation can warm later from the same Task's worker scope.
                    launch, start = start, None
                    if decision:
                        launch()
            return refused

        runner = TaskControlRunner(
            registry=self.task_control_registry,
            adapters={adapter.task_kind: adapter},
            runtime_path=str(self.runtime_path),
            clock=clock,
            task_scope=resources,
            stage_gate=stage_gate,
            work_boundary=work_boundary,
            stage_scope=storage_capacity_scope,
            verified_run=self.verified_run,
        )
        try:
            if task.lifecycle is TaskLifecycle.RECOVERY_REQUIRED:
                return runner.recover(task.task_id, expected_task_hash=expected_task_hash)
            return runner.run_next(
                expected_task_id=task.task_id, expected_task_hash=expected_task_hash
            )
        finally:
            runner.close()

    @contextmanager
    def task_resources(
        self, task: TaskRecord, clock: Callable[[], datetime]
    ) -> Iterator[Callable[[], None] | None]:
        """The CPU budget's cores this Task holds while it runs: its reads' threads and the work
        items it runs at once.

        A Task that may run beside others takes its share of the Host's polite CPU grant over
        the running places. `TASK_LEASES` admits its share when it fits and records that grant.
        The count controls resource admission. Each kernel uses its own sealed thread count.
        What it ran with is recorded beside it in the workspace's execution log; the reads give
        the same bytes at any count, and a Task's work items answer in their
        order whatever the width (`_WorkPool`).
        """

        store = CpuBudgetStore(self.workspace / "runtime")
        budget = store.read()
        places, _why = running_places(read_queue_setting(self.workspace / "runtime"))
        stamp = self.task_control_registry.turn_stamp()
        others = sum(held != str(task.task_id) for held in stamp[: stamp.index("|")])
        # It joins the Tasks running only when it may take a place beside them; one that may
        # not runs after them, with the whole grant.
        joining = others > 0 and self.task_control_registry.may_start(task.task_id)
        # The Daily's Task keeps its own memory admission; an ordinary one's tree is the lease's.
        refusal = _memory_refusal if lease_rank(task) == "daily" else _reserve_refusal
        refused = refusal() if places > 1 and joining else None
        shares = (
            places > 1
            and refused is None
            and (joining or self.task_control_registry.overlapping(task))
        )
        preparation = task.task_kind == "workspace_preparation"
        automatic = budget.cpu_budget == "auto"
        machine = machine_load(sample_busy=automatic)  # every Task leaves the foreground room
        cores, _ = budget_cores(budget, machine, polite=True)
        processor_ids = current_allowed_logical_processors() if preparation and automatic else ()
        workers = cores
        if processor_ids:
            workers, _ = budget_cores(
                budget, machine.model_copy(update={"busy_processors": None}), polite=True
            )

        def live_width() -> int:
            if not processor_ids:
                return workers
            busy = busy_logical_processors(0.0, processor_ids=processor_ids)
            load = machine.model_copy(update={"busy_processors": busy})
            available, _ = budget_cores(budget, load, polite=True)
            return min(workers, available)

        if shares:
            cores = workers = machine.processors
        # Taken at the grant, before any worker starts: what the lease reserves and the
        # workers use, from the reading the grant decides on and the cores it grants.
        kept = task.task_kind in (RESEARCH_EXPERIMENT_TASK_KIND, _MODEL_TRAINING)
        granted_width: list[int | str] = [0]

        def reserve(tree: spawn.TreeReading, granted_cores: int) -> int:
            granted_width[0] = _width_beside(tree, worker_processes(granted_cores))
            return tree_reservation(task.task_kind, granted_width[0])

        with (
            ExitStack() as after_release,
            own_task_scratch(self.workspace, task.task_id, self.scratch_epoch),
            TASK_LEASES.lease(
                task.task_id,
                cores,
                places if shares else 1,
                workers=workers,
                alone=refused is not None,
                live_workers=bool(processor_ids) and not shares,
                policy=(budget, machine),
                rank=lease_rank(task),
                # The Daily's Task keeps its own memory admission (`_memory_refusal`).
                reserve=reserve if lease_rank(task) != "daily" else 0,
            ) as beside,
            ExitStack() as after_task_resources,
            below_normal_thread() if shares or beside else nullcontext(False) as lowered,
            task_resource_lifetime(
                strict=installation() == "checkout",
                parallel_width=live_width if preparation else None,
            ),
        ):
            admitted = granted_width[0]
            if kept:
                _KEPT_WIDTHS[task.task_id] = admitted
                after_release.callback(_KEPT_WIDTHS.pop, task.task_id, None)
            # The Task's Market reads hold under the identity they were admitted with; its
            # release names that identity, since the lease may end before the release runs.
            reader = market_projection_owner()
            assert reader is not None
            after_task_resources.callback(market_snapshots.release_selection_reads, reader)
            grant = current_resource_lease()
            assert grant is not None
            admitted_budget, admitted_machine, reason = TASK_LEASES.admitted_policy
            if shares:
                reason += f"; its share of {beside + 1 if beside else places} running places"
            elif cores < TASK_LEASES.capacity:
                reason += f"; its reader request is {cores} cores"
            if refused is not None:
                reason += f"; after the Tasks running, as memory admits none beside them: {refused}"
            if (waited := TASK_LEASES.memory_wait(task.task_id)) is not None:
                reason += f"; after a release, as {waited}"
            if processor_ids:
                reason += (
                    f"; independent units share up to {grant.amounts.workers} cores as load changes"
                )
            cores = grant.amounts.cpu
            # Last, once the Task has released everything: what the Host's tree still holds.
            after_release.callback(
                lambda: store.record_memory(
                    "task_release", memory_reading(), at=clock(), task_id=task.task_id
                )
            )
            after_release.callback(_finish_task_readers)
            reader_threads = _apply_task_reader_policy()
            store.record(
                TaskReaderExecution(
                    task_id=task.task_id,
                    task_kind=task.task_kind,
                    cpu_budget=admitted_budget.cpu_budget,
                    cores=cores,
                    reader_threads=reader_threads,
                    reason=reason,
                    machine=admitted_machine,
                    started_at=clock(),
                    platform=platform_identity(processor=self.processor),
                    running_beside=beside,
                    cpu_ceiling=TASK_LEASES.capacity,
                    # A Task beside another runs below normal, whatever the process runs at.
                    priority=f"{process_priority()}{', thread below_normal' if lowered else ''}",
                )
            )
            start_log_reader()
            # Preparation starts workers after claim so their imports overlap source reads.
            # The Daily starts its own worker there and adds its other workers as needed.
            training = task.task_kind == _MODEL_TRAINING
            if training:
                # A tree with no room warms none; the Task's own admission refuses by name.
                fit = admitted if isinstance(admitted, int) and admitted >= 2 else 0
                warm = worker_width(fit) if fit else 0
            elif task.task_kind == "workspace_preparation":
                warm = worker_processes(cores)
            else:
                warm = int(task.task_kind == _DAILY_ADVANCEMENT)
            module = (
                "alphalattice.control.product_host.composition.strategy_score_inputs"
                if training
                else "alphalattice.foundation.feature_engine.runtime.service"
            )
            with warm_child_workers(warm, modules=(module, "pandas")) as start_workers:
                yield start_workers if warm else None

    def execution_identity(self, implementation_hash: str) -> str:
        """Bind a Task's recovery to its owner's numerical implementation, and to nothing else.

        The dispatch that drives an admitted Task (this file, Task Control's runner and
        registry) decides no number: a recovery re-verifies its stage prefix from the
        evidence, and the owner's implementation hash moves when the numbers could. The
        dispatch's own bytes were in this identity until dispatch left the identity closure,
        so every edit here refused the recovery of every waiting Task.
        """
        return str(canonical_hash({"implementation": implementation_hash}))

    def workflow_compatibility(
        self, task: TaskRecord, *, contract: str, workflow: str
    ) -> TaskExecutionCompatibility:
        """What a recovery must still match, for a Task whose policy is its own workflow."""
        return TaskExecutionCompatibility.create(
            task_contract_hash=contract,
            workflow_definition_hash=task.plan.workflow_definition_hash,
            input_schema_id=task.input.input_schema_id,
            domain_policy_hash=workflow,
            framework_identity_hash=self.execution_identity(workflow),
        )

    @staticmethod
    def take_in_restored(workspace: Path) -> WorkspaceApplicationSession.RestoredOpening | None:
        """Take in a restore before asking which upgrade is owed. The caller takes the lease
        and records together, so a start with no upgrade can serve from this opening."""
        root = workspace.resolve()
        if not any((root / folder).is_dir() for folder in _RESTORED):
            return None
        lease = WorkspaceWriterLease.acquire(root)
        try:
            gate = WorkspaceMutationGate()
            workspace_id = named_workspace_id(root)
            registry = _open_records(root, gate, workspace_id, before_upgrade=True)
            return WorkspaceApplicationSession.RestoredOpening(lease, gate, registry, workspace_id)
        except BaseException:
            lease.close()
            raise

    @classmethod
    def acquire(
        cls,
        workspace: Path,
        upgrade: UpgradeRunner | None = None,
        *,
        host_instance: str | None = None,
        restored: WorkspaceApplicationSession.RestoredOpening | None = None,
    ) -> WorkspaceApplicationSession:
        """Acquire one writer lease and reconcile/rebuild durable task state under that authority.

        Args:
            workspace: Caller-owned workspace root.
            upgrade: The first 0.2.8 start's machine-log runner, before any task or serving
                application is constructed. Its caller holds the machine writer for the Host's
                lifetime. No real family is registered by this mechanism card.
            restored: The lease and records already opened for this workspace's restored start.

        Returns:
            Session with retained writer lease, mutation gate, task registry and public runtime
            path.

        Raises:
            Exception: Registry/session construction fails; the acquired lease is closed before
                refusal propagates.
        """
        install_task_worker_admission()
        # Resolve the process's platform facts before requests reach the Task runner.
        # CPython caches these values; keep the original processor string in each receipt.
        if sys.platform == "win32":
            recorded_environment()
        processor = platform.processor() or platform.machine()
        root = workspace.resolve()
        runtime = root / "runtime"
        lease = WorkspaceWriterLease.acquire(root) if restored is None else restored.writer_lease
        try:
            if upgrade is not None:
                if root not in {path.resolve() for path in upgrade.workspaces}:
                    raise DataError(
                        "This workspace is outside the upgrade's backed-up workspace set; "
                        "include its verified backup before starting the Host.",
                        code="upgrade.refused",
                    )
                upgrade.run()
            if restored is None:
                gate = WorkspaceMutationGate()
                registry = _open_records(root, gate, named_workspace_id(root))
            else:
                gate, registry = restored.mutation_gate, restored.task_control_registry
                if restored.workspace_id is not None:
                    _publish_market_writes(root, restored.workspace_id)
            _reconcile_host_stop(root, registry)
            scratch_epoch = str(uuid4())
            session = cls(
                workspace=root,
                writer_lease=lease,
                mutation_gate=gate,
                task_control_registry=registry,
                runtime_path=runtime / PORTFOLIO_PUBLIC_RUNTIME_FILENAME,
                processor=processor,
                scratch_epoch=scratch_epoch,
                scratch_cleanup=reclaim_task_scratch(root, scratch_epoch),
                host_instance=host_instance,
            )
            session._record_native_abort()
            return session
        except BaseException:
            lease.close()
            raise

    @contextmanager
    def reads(
        self,
        *,
        timeout_seconds: float | None = None,
        task_log: bool = True,
        proves_market_bytes: bool = True,
    ) -> Iterator[bool]:
        """One read boundary for a projection that joins several read operations.

        Every operation inside opens the workspace's stores exactly as it
        does on its own and receives a cursor of an instance this boundary
        holds, instead of a fresh engine instance per open (the session
        context is twenty-four opens, half of its time). Three holds, taken
        in the order the writers take them, so that no writer can wait for
        this boundary's instance while holding a lock the boundary needs
        next: the mutation gate first (a gated writer of the market store
        queues here, before it asks the engine for the instance), then the
        Task registry's read scope (its connection lock, then one read-only
        connection; a control-only writer queues at that lock), then the
        market store retained read-only when it exists (an unprepared
        workspace has none yet). A data-only projection sets `task_log=False`
        so a long history read leaves the operational heartbeat writer free.
        A projection that reads through DuckDB alone can use the Host's
        guarded cursor without releasing its writable instance.
        A write inside is refused by the owners'
        own rules, never upgraded; a writer that arrives afterward waits for
        the boundary. A writer already holding the gate is different: with
        a timeout, yield False without retaining either store. The caller can
        read independent metadata and explicitly defer mutable Data discovery.
        True means the batched read boundary was acquired.
        """
        with ExitStack() as holds:
            if timeout_seconds is None:
                holds.enter_context(self.mutation_gate.hold())
            else:
                try:
                    holds.enter_context(
                        self.mutation_gate.try_hold(timeout_seconds=timeout_seconds)
                    )
                except TimeoutError:
                    yield False
                    return
            if task_log:
                holds.enter_context(self.task_control_registry.read_scope())
            market = self.workspace / WORKSPACE_MARKET_DATA_DATABASE_FILENAME
            if market.is_file():
                holds.enter_context(
                    retain_workspace_database(
                        market, read_only=True, proves_bytes=proves_market_bytes
                    )
                )
            yield True

    def _record_native_abort(self) -> None:
        """Arm the real Host's fatal handler while this session owns the workspace writer."""
        if spawn.held_memory() is None:
            return
        path = host_abort_path(self.workspace)
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            trace = path.open("xb", buffering=0)
        except FileExistsError:
            # The old writer may have gone without recording a recognized fatal error.
            path = host_abort_path(self.workspace)
            path.unlink()
            trace = path.open("xb", buffering=0)
        try:
            if self.host_instance is not None:
                trace.write(ABORT_INSTANCE_PREFIX + self.host_instance.encode() + b"\n")
            faulthandler.enable(file=trace, all_threads=False, c_stack=False)
        except BaseException:
            trace.close()
            raise
        self._abort_recording = (path, trace)

    def close(self) -> None:
        """Release the fatal handler's file and the retained workspace writer lease."""
        try:
            if self._abort_recording is not None:
                path, trace = self._abort_recording
                self._abort_recording = None
                faulthandler.disable()
                trace.close()
                path.unlink(missing_ok=True)
        finally:
            self.verified_run.close()
            self.writer_lease.close()

    def reopen_writer(self) -> None:
        """Restore the workspace's OS writer and reconcile Task state before admission."""
        if self.writer_lease.held:
            return
        self.writer_lease.reopen(self.workspace)
        try:
            _reconcile_host_stop(self.workspace, self.task_control_registry)
            self._record_native_abort()
        except BaseException:
            self.close()
            raise

    def __enter__(self) -> WorkspaceApplicationSession:
        """Enter the already acquired session context.

        Returns:
            This session without acquiring another lease.
        """
        return self

    def __exit__(self, *_: object) -> None:
        """Release the retained writer lease when the session context ends.

        Args:
            _: Context exception metadata; unused by cleanup.
        """
        self.close()


__all__ = ["PORTFOLIO_PUBLIC_RUNTIME_FILENAME", "WorkspaceApplicationSession"]


TERMINAL_READINESS = frozenset(
    {"RESEARCH_READY", "BLOCKED", "SOURCE_VERIFICATION_BLOCKED", "MANIFEST_UPDATE_PENDING"}
)
"""Workspace readiness a Task leaves as it stands: verified research inputs, or a refusal whose
code names the person's next step (a retired Panel's update, a source check, a membership
consent). A stop or kill after it changes nothing."""
RESUMED_READINESS = frozenset({"FEATURE_BUILDING", "ONBOARDING_IN_PROGRESS"})
"""Workspace readiness a Task enters in one stage and moves on from in a later one. Its recovery
is the Task's own: a stop leaves it owed a recovery (the runner's stop, never a block), a kill
is settled so by `_reconcile_host_stop` under the acquired writer before any admission, and the
Task's rerun, or the next plan's, takes it up from the stage it stopped in. It never returns
to RESEARCH_READY unverified."""


def _reconcile_host_stop(root: Path, registry: DuckDbTaskControlRegistry) -> None:
    """Use the last Host's recorded cause when the exclusive writer proves it has gone: a Task
    it left running is owed a recovery under that cause, which settles each readiness it had
    entered (`RESUMED_READINESS`)."""
    ended, tree, receipt = host_end_receipt(root)
    registry.reconcile_after_writer_acquisition(
        observed_at=utc_now(), interrupted_by=ended or "TASK_WRITER_INTERRUPTED", ended_tree=tree
    )
    if receipt is not None:
        receipt.unlink(missing_ok=True)


def _submitting_agent() -> SubmittingAgent | None:
    """The agent session of the request being admitted, as the Host's boundary read it, and the
    goal it works for: a request by hand names a goal and no session."""
    provenance = REQUEST_PROVENANCE.get()
    if provenance is None or not (provenance.vendor or provenance.session or provenance.goal_id):
        return None
    return SubmittingAgent(
        vendor=provenance.vendor, session=provenance.session, goal_id=provenance.goal_id
    )
