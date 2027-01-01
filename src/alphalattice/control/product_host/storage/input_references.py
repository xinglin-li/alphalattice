"""Project real research-input references into the existing retention owner."""

from __future__ import annotations

import json
import shutil
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any

from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.capabilities.knowledge import model_store
from alphalattice.capabilities.knowledge.hybrid_contracts import RECIPE_MINILM_CPU
from alphalattice.control.data_platform.maintenance.registry import (
    DuckDbWorkspaceMaintenanceRegistry,
)
from alphalattice.control.product_host.composition.application_session import (
    WorkspaceApplicationSession,
)
from alphalattice.control.product_host.composition.research_workspace import (
    ResearchWorkspaceError,
    ResearchWorkspaceManifest,
    read_research_workspace_manifest,
)
from alphalattice.control.product_host.composition.strategy_scoring import (
    workspace_observation_history_scope,
)
from alphalattice.control.product_host.research_authoring.factor_inputs import (
    confined,
    factor_input_paths,
    read_factor_bundle,
)
from alphalattice.control.product_host.storage.backup import (
    WorkspaceBackupError,
    WorkspaceBackups,
    default_backup_root,
    delete_missing,
    missing_workspaces,
)
from alphalattice.control.product_host.storage.inventory import (
    MANAGED_ROOTS,
    RECOVERY_HEADROOM_BYTES,
    managed_file_inventory,
    require_storage_capacity,
    unique_managed_bytes,
    workspace_storage_capacity,
)
from alphalattice.control.product_host.storage.retention import (
    BoundedStorageRetentionOwner,
    InputPlan,
    StorageRetentionError,
    input_cleanup_state,
    pending_input_cleanups,
    require_no_pending_cleanup,
)
from alphalattice.control.task_control.contracts import TaskRecord
from alphalattice.control.task_control.registry import ENDED_TASKS
from alphalattice.control.workspace_runtime.artifacts import ArtifactResolver
from alphalattice.control.workspace_runtime.storage.capacity import StorageCapStore
from alphalattice.control.workspace_runtime.verified_facts import verified_bytes
from alphalattice.evidence.alternative_evidence.storage.inventory import (
    EvidenceStorageBinding,
    EvidenceStorageInventory,
)
from alphalattice.foundation.causal_outcomes.execution.artifacts import (
    local_qa_preparation_retention_inventory,
)
from alphalattice.foundation.data_layer import history
from alphalattice.foundation.data_layer.backup import forget_in_generations, generations_naming
from alphalattice.foundation.data_layer.governance import folder_present
from alphalattice.foundation.data_layer.panel_storage import (
    legacy_panel_retirement_targets,
    panel_manifest_hashes,
)
from alphalattice.foundation.data_layer.source_tables import FOLDER as SOURCE_ROWS
from alphalattice.foundation.feature_engine.storage.repositories import PanelStateRepository
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
from alphalattice.foundation.research_foundation.runtime.delta import VerifiedPreResearchHead
from alphalattice.investment.alpha_research.publication.artifacts import AlphaCurrentArtifactStore
from alphalattice.kernel.clock import utc_now
from alphalattice.kernel.identity import blake3_filename, blake3_from_filename


def _strings(value: object) -> set[str]:
    if isinstance(value, str):
        return {value}
    if isinstance(value, dict):
        return set().union(*(_strings(v) for v in value.values())) if value else set()
    if isinstance(value, (list, tuple)):
        return set().union(*(_strings(v) for v in value)) if value else set()
    return set()


def bytes_by_root(files: tuple[tuple[str, int, str], ...]) -> dict[str, dict[str, int]]:
    """Count physical and logical bytes by managed role from one exact inventory.

    Physical (each filesystem object once) and logical (each reference) bytes and the
    file count under every managed role, from one inventory walk. An object shared by two
    roots is counted physically under the first root that names it, so the roles sum to
    the managed total; a role's roots are summed.
    """

    seen: set[str] = set()
    values: dict[str, dict[str, int]] = {}
    for prefix, role in MANAGED_ROOTS:
        held = [v for v in files if v[0] == prefix or v[0].startswith(prefix + "/")]
        physical = 0
        for _name, size, identity in held:
            if identity in seen:
                continue
            seen.add(identity)
            physical += size
        value = values.setdefault(role, {"physical_bytes": 0, "logical_bytes": 0, "files": 0})
        value["physical_bytes"] += physical
        value["logical_bytes"] += sum(v[1] for v in held)
        value["files"] += len(held)
    return values


def _display_bytes(value: int) -> str:
    for unit, size in (("GiB", 1024**3), ("MiB", 1024**2), ("KiB", 1024)):
        if value >= size:
            return f"{value / size:,.2f} {unit} ({value:,} bytes)"
    return f"{value:,} bytes"


def _files_and_bytes(found: dict[str, Any]) -> tuple[int, int]:
    """How many files a source brought here, its recorded sample among them, and their bytes."""
    sample = found["recording"]
    if sample is None:
        return found["files"], sum(found["bodies"].values())
    return found["files"] + 1, sum(found["bodies"].values()) + sample["bytes"]


def _forget_question(plan_hash: str, told: dict[str, Any]) -> str:
    """What the person is asked about a plan that forgets a source, worded from the plan and marked
    as its own: two plans never share it, even where they count and measure the same."""
    files, size = _files_and_bytes(told)
    library = (
        f"The library installed for it goes too, {_display_bytes(told['library_bytes'])}: no "
        "other source uses it, and I would ask you before installing it again. "
    )
    return (
        f"May I delete for good every row the data source {told['source']} brought, the sample it "
        f"recorded among them: {files} files, {_display_bytes(size)}, and their copies in "
        f"{told['backups']} backups? The backups stay, without these rows. "
        + (library if told["libraries"] else "")
        + "What was worked out from the rows stays, and so do the source's own declaration and "
        f"code. A yes is good for this offer alone ({plan_hash[-12:]})."
    )


@contextmanager
def _backup_words() -> Iterator[None]:
    """A backup that cannot be read or written stops a forgetting by name: nobody could say that
    the rows are gone from it."""
    try:
        yield
    except (WorkspaceBackupError, DataError, OSError, ValueError) as error:
        raise StorageRetentionError(
            "storage.source_backup_unreadable",
            f"A backup could not be read or written ({error}), so the source's rows may still be "
            "in it. What this workspace holds was not deleted; the same plan can be confirmed "
            "again once the backup's folder is there and can be written.",
        ) from error


def _shared_bytes() -> int | None:
    """What the prices and records every workspace of this machine reads take on disk; None where
    their folder cannot be read."""
    from alphalattice.control.workspace_runtime.storage.footprint import (  # lazy: storage reads
        allocated_bytes,
    )

    try:
        taken: int = allocated_bytes(history.data_root())
    except OSError:
        return None
    return taken


class ResearchInputStorage:
    """An application projection; policy and deletion remain with retention.

    A workspace's evidence store is reported beside its inputs, its bytes by kind and its
    unreferenced source objects; none of it is a cleanup target.
    """

    def __init__(
        self,
        session: WorkspaceApplicationSession,
        *,
        evidence: EvidenceStorageBinding | None = None,
        clock: Callable[[], datetime] | None = None,
    ):
        """Wire bounded retention, exact evidence storage and observed-time ownership.

        Wire bounded retention ownership, exact optional evidence storage and observed-time source.

        Args:
            session: Retained workspace writer/task session.
            evidence: Optional exact evidence storage binding.
            clock: Optional explicit observed-time source.
        """
        self.session = session
        self.workspace = session.workspace
        self.owner = BoundedStorageRetentionOwner(self.workspace)
        self.evidence = evidence
        self.clock = clock or (utc_now)
        self._capacity_sampled = False

    def _all_pins(self) -> dict[str, int]:
        path = self.owner.governance_root / "input-pins.json"
        if not path.exists():
            return {}
        data = json.loads(path.read_text(encoding="utf-8"))
        receipt = (
            self.owner.governance_root
            / "input-pin-receipts"
            / f"{blake3_filename(data['receipt_hash'])}.json"
        )
        if (
            json.loads(receipt.read_text(encoding="utf-8")) != data["pins"]
            or canonical_hash(data["pins"]) != data["receipt_hash"]
        ):
            raise StorageRetentionError(
                "storage.retention_root_mismatch", "Input pin receipt is invalid."
            )
        return dict(data["pins"])

    def named_identities(self, manifest: ResearchWorkspaceManifest) -> set[str]:
        """Every identity the workspace's manifest or a person's input pin names."""
        return _strings(manifest.model_dump(mode="json")) | set(self._all_pins())

    def _holding_tasks(self) -> Iterator[TaskRecord]:
        """Read the complete Task authority and yield those that still hold storage."""
        for task in self.session.task_control_registry.tasks():
            if task.lifecycle not in ENDED_TASKS:
                yield task

    def _references(self) -> dict[str, Any]:
        """Every fact a cleanup plan depends on, whose hash stales a plan when one changes. The
        research inputs are not among them: they are kept once on the data root behind the
        door (kernel.data_layer.inputs), held while a binding names them, outside this plan."""
        manifest = read_research_workspace_manifest(self.workspace)
        tasks = [
            (str(task.task_id), task.input.input_hash, task.lifecycle.value)
            for task in self._holding_tasks()
        ]
        evidence: dict[str, Any] = {
            "manifest": manifest.manifest_hash,
            "tasks": tasks,
            "source": self._source_references(busy=bool(tasks)),
        }
        preparation = self._preparation_references(manifest, busy=bool(tasks))
        evidence["source"]["targets"].update(preparation["targets"])
        evidence["source"]["preparation"] = preparation
        return evidence

    def _preparation_references(
        self, manifest: ResearchWorkspaceManifest, *, busy: bool
    ) -> dict[str, Any]:
        """Project owner-verified preparation roots into the governed cleanup.

        Scientific observation/score/report files stay outside these narrow
        namespaces. Current, previous and explicitly referenced preparation
        heads keep their parts. An unfinished Task protects all candidates,
        including parts whose marker has not yet been committed.
        """

        artifacts = self.workspace / "artifacts"
        store = AlphaCurrentArtifactStore(artifacts)
        scopes = tuple(
            sorted(
                workspace_observation_history_scope(binding)
                for binding in manifest.score_inputs or ()
                if binding.source_kind == "WORKSPACE_DATA_FEATURE"
            )
        )
        alpha = store.workspace_observation_history_retention(active_scope_hashes=scopes)
        causal = local_qa_preparation_retention_inventory(artifacts)
        causal_heads = {
            digest
            for p in (
                artifacts / "data-operations/execution-outcomes/local-qa-preparation/heads"
            ).glob("*.json")
            if (digest := blake3_from_filename(p.stem)) is not None
        }
        known = set(alpha.head_hashes) | causal_heads
        # Preserve explicit head references if a retained manifest or pin names
        # one. The scientific current products do not need their input cache.
        references = self.named_identities(manifest)
        heads = tuple(sorted(known & references))
        if heads:
            alpha = store.workspace_observation_history_retention(
                active_scope_hashes=scopes,
                referenced_heads=tuple(h for h in heads if h in alpha.head_hashes),
            )
            causal = local_qa_preparation_retention_inventory(
                artifacts,
                referenced_heads=tuple(h for h in heads if h in causal_heads),
            )
        retained = (
            *((f.path, f.digest, f.bytes) for f in alpha.roots),
            *(
                (artifacts / f.relative_path, f.file_hash, f.byte_count)
                for f in causal.protected_files
            ),
        )
        candidates = (
            *((f.path, f.digest) for f in alpha.targets),
            *((artifacts / f.relative_path, f.file_hash) for f in causal.candidate_files),
        )
        return {
            "roots": tuple(
                sorted(
                    (path.relative_to(self.workspace).as_posix(), digest, size)
                    for path, digest, size in retained
                )
            ),
            "heads": heads,
            "active_scopes": scopes,
            "busy": busy,
            "targets": {}
            if busy
            else {
                path.relative_to(self.workspace).as_posix(): digest for path, digest in candidates
            },
        }

    def _source_references(self, *, busy: bool, superseded_only: bool = False) -> dict[str, Any]:
        """Release classified completed snapshots, never raw history or recovery patches.

        The current receipt and active Panel name the sealed successor. Source-only settlement
        considers only its predecessor's chunks. The explicit cleanup may also take unrooted
        chunks outside that generation.
        """

        artifacts = self.workspace / "artifacts"
        resolver = ArtifactResolver(artifacts)
        panel_hashes = panel_manifest_hashes(resolver)
        if not panel_hashes:
            return {"targets": {}, "roots": []}
        protected_panels: set[str] = set()
        protected_outcomes: set[str] = set()
        market = MarketDataRepository(self.workspace)
        panels = PanelStateRepository(market.database, market_data=market)
        active = panels.feature_panel_snapshot_for_active("us-current-index-research")
        if active is None:
            if busy:
                return {"targets": {}, "roots": sorted(panel_hashes), "status": "PREPARING"}
            raise ValueError("storage.current_panel_root_unavailable")
        current = str(active["snapshot_hash"])
        protected_panels.add(current)
        protected_panels.update(
            str(row["snapshot_hash"])
            for row in panels.feature_panel_snapshot_lifecycles()
            if row["lifecycle"] == "ACTIVE"
        )
        receipt = DuckDbWorkspaceMaintenanceRegistry.read_data_update_receipt(market.path)
        superseded = (
            receipt.before.panel_hash
            if receipt is not None and receipt.after.panel_hash == current
            else None
        )
        if superseded_only and (superseded is None or superseded == current):
            return {"targets": {}, "roots": sorted(protected_panels)}
        if superseded is None:
            # Without a current update receipt no generation is known to precede this one.
            protected_panels.update(panel_hashes)
        # Formal Foundation/PM history is retained: this task grants no retirement of it.
        heads = []
        for path in sorted((artifacts / "pre-research-revisions/heads").glob("*.json")):
            head = VerifiedPreResearchHead.model_validate_json(path.read_bytes())
            if head.head_hash != blake3_from_filename(path.stem):
                raise ValueError("storage.retention_root_mismatch")
            protected_panels.add(head.panel_snapshot_hash)
            protected_outcomes.add(head.causal_execution_outcome_snapshot_hash)
            heads.append(head.head_hash)
        if busy:
            protected_panels.update(panel_hashes)
        targets = legacy_panel_retirement_targets(
            resolver,
            active=current,
            protected=protected_panels,
            superseded=(
                superseded
                if superseded in panel_hashes and superseded not in protected_panels
                else None
            ),
            superseded_only=superseded_only,
            busy=busy,
        )
        return {
            "targets": dict(sorted(targets.items())),
            "roots": sorted(protected_panels),
            "foundation_heads": heads,
            "outcome_roots": sorted(protected_outcomes),
            "data_receipt": receipt.content_hash if receipt else None,
        }

    @staticmethod
    def panel_retirement_candidate(workspace: Path) -> str | None:
        """Observe a sealed update without taking any action on its predecessor."""
        path = MarketDataRepository(workspace).path
        if not path.is_file():
            return None
        receipt = DuckDbWorkspaceMaintenanceRegistry.read_data_update_receipt(path)
        if receipt is None or receipt.before.panel_hash == receipt.after.panel_hash:
            return None
        return receipt.content_hash

    def settle_panel_retirement(self, candidate: str) -> int:
        """Settle the observed update under the Host's exclusive idle writer turn."""
        if next(self._holding_tasks(), None) is not None:
            return 0
        pending, settled = input_cleanup_state(self.workspace, panel_retirement=candidate)
        if settled:
            return 0
        source = self._source_references(busy=False, superseded_only=True)
        if source.get("data_receipt") != candidate:
            return 0
        targets = source["targets"]

        def now() -> dict[str, str]:
            found: dict[str, str] = self._source_references(busy=False, superseded_only=True)[
                "targets"
            ]
            return found

        if pending:
            for plan_hash in pending:
                plan = self.owner.input_plan(plan_hash)
                if plan.payload.get("panel_retirement") == candidate:
                    return self._apply_sources(
                        plan, references=source, targets=targets, still_eligible=now
                    )
            return 0  # The current admission belongs to its manual owner.
        if not targets:
            return 0
        return self._apply_sources(None, references=source, targets=targets, still_eligible=now)

    def _apply_sources(
        self,
        approved: InputPlan | None,
        *,
        references: dict[str, Any],
        targets: dict[str, str],
        still_eligible: Callable[[], dict[str, str]],
    ) -> int:
        """Apply the `approved` plan; without one, publish the settlement of the update the
        references name."""
        from ....foundation.feature_engine.panels.retention_residue import (  # lazy: a residue
            PanelRetentionResidueOwner,
        )

        def reconcile() -> None:
            PanelRetentionResidueOwner(
                workspace=self.workspace,
                resolver=ArtifactResolver(self.workspace / "artifacts"),
            ).reconcile_physical_availability()

        references_hash = canonical_hash(references)
        if approved is None:
            settlement = self.owner.publish_input_plan(
                {
                    "references_hash": references_hash,
                    "targets": targets,
                    "panel_retirement": references["data_receipt"],
                }
            )
            approved = self.owner.input_plan(settlement)
        return self.owner.apply_input_plan(
            approved,
            references_hash=references_hash,
            eligible_targets=targets,
            reconcile_panels=reconcile,
            still_eligible=still_eligible,
        )

    def readback(self) -> dict[str, Any]:
        """Read exact input/evidence roots, physical/logical bytes and pending cleanup state.

        Returns:
            Input availability, protected evidence indexes, what the shared data takes beside the
            workspace, budget/capacity/free disk and recovery-required cleanup facts; no cleanup
            is applied.
        """

        files = managed_file_inventory(self.workspace)
        used = unique_managed_bytes(files)
        capacity = StorageCapStore(self.workspace).capacity(measured_data_bytes=used)
        pending = pending_input_cleanups(self.workspace)
        free = shutil.disk_usage(self.workspace).free
        inventory = (
            None
            if self.evidence is None
            else EvidenceStorageInventory(workspace=self.workspace, binding=self.evidence)
        )
        return {
            "status": "RECOVERY_REQUIRED" if pending else "AVAILABLE",
            "inputs": [],  # deprecated in 0.2.8: inputs are kept on the data root
            "evidence": None
            if inventory is None
            else {**inventory.summary(), "unreferenced": inventory.unreferenced()},
            "managed_bytes": used,
            "shared_bytes": _shared_bytes(),
            "logical_bytes": sum(v[1] for v in files),
            "by_root": bytes_by_root(files),
            "kept_arrays": history.arrays_by_use(),
            "free_disk_bytes": free,
            "capacity_status": (
                "CAP_EXCEEDED"
                if used > capacity.cap_bytes
                else "CLEANUP_RECOMMENDED"
                if used >= int(capacity.cap_bytes * 0.9)
                else "WITHIN_BUDGET"
            ),
            "display": {
                "managed": _display_bytes(used),
                "free": _display_bytes(free),
                "logical": _display_bytes(sum(v[1] for v in files)),
                "cap": _display_bytes(capacity.cap_bytes),
            },
            "budget": {**self._input_scope(), **capacity.model_dump(mode="json")},
            "references_hash": "",  # deprecated in 0.3.0: a cleanup plan reads and names its own
            "pending_cleanup": pending,
            "missing_workspaces": [
                row for row in missing_workspaces() if not folder_present(row["last_folder"])
            ],
        }

    def _input_scope(self) -> dict[str, int]:
        """Keep the current input owner's listing/session facts separate from execution capacity:
        each input the workspace makes current, and its newest published version, read through
        the door."""
        from ..research_authoring.input_revisions import ResearchInputRevisions  # lazy: revisions
        from .contracts import storage_input_estimate  # lazy: not at start

        manifest = read_research_workspace_manifest(self.workspace)
        revisions = ResearchInputRevisions(self.session)
        verified = revisions.publications() if manifest.experiment_inputs else ()
        current = set()
        for item in manifest.experiment_inputs or ():
            current.add(item.binding_hash)
            lineage = revisions._lineage_from_verified(item, verified)
            if lineage:
                current.add(lineage[-1].binding_hash)
        estimates = []
        for binding_hash in sorted(current):
            bundle = read_factor_bundle(self.workspace, binding_hash, verify=False)
            artifacts = factor_input_paths(self.workspace, binding_hash)[1]
            resolver = ArtifactResolver(artifacts)
            panel = json.loads(resolver.panel_manifest_bytes(bundle.panel_snapshot_hash))
            estimates.append(
                storage_input_estimate(
                    active_listing_count=int(panel["active_listing_count"]),
                    research_session_count=len(bundle.sessions),
                )
            )
        return max(estimates, key=lambda row: row["estimated_core_bytes"], default={})

    def cap_readback(self) -> dict[str, Any]:
        """Read operator capacity without opening a research input or changing any record."""

        capacity = workspace_storage_capacity(self.workspace)
        return {
            "status": "AVAILABLE",
            "capacity": capacity.model_dump(mode="json"),
            "shared_bytes": _shared_bytes(),
            "recovery_headroom_bytes": RECOVERY_HEADROOM_BYTES,
            "display": {
                "cap": _display_bytes(capacity.cap_bytes),
                "automatic": _display_bytes(capacity.automatic_cap_bytes),
                "managed": _display_bytes(capacity.measured_data_bytes),
                "free": _display_bytes(capacity.free_disk_bytes),
            },
            "next_requests": {
                "set": {"operation": "STORAGE_CAP_SET", "storage_cap_bytes": None},
            },
        }

    def set_cap(self, value: str, *, caller: object) -> dict[str, Any]:
        """Set execution capacity under mutation ownership; preserve every retained object."""
        try:
            self.session.mutation_gate.run(
                StorageCapStore(self.workspace).write,
                value,
                chosen_by=str(caller),
                chosen_at=self.clock(),
            )
        except ValueError:
            return {"status": "REFUSED", "failure_code": "storage.cap_setting_invalid"}
        return {**self.cap_readback(), "status": "CONFIGURED"}

    def capacity_cap_bytes(self) -> int:
        """Resolve the same current operator setting for every write and observation retention."""
        # A new workspace session samples its own retained data even when this process
        # previously opened the same path. Later observation appends reuse the sample
        # refreshed by managed admissions and readbacks, without a whole-tree walk.

        capacity = workspace_storage_capacity(self.workspace, last_sample=self._capacity_sampled)
        self._capacity_sampled = True
        return int(capacity.cap_bytes)

    def admit_evidence_bytes(self, additional_bytes: int) -> None:
        """Admit an evidence write against the workspace budget it shares.

        The same owner and the same rule as every other managed write: the
        unique physical bytes already held plus what this write adds must fit
        under the cap, and the disk must keep its recovery headroom. A refusal
        names the budget (`storage.managed_capacity_exceeded`) and the next
        steps are the ones the storage readback already offers: a cleanup
        plan or a pin review. Nothing is evicted on the write's behalf.
        """

        require_storage_capacity(
            self.workspace,
            additional_bytes=max(0, int(additional_bytes)),
        )

    def preflight_evidence_bytes(self, additional_bytes: int) -> None:
        """Check estimated evidence growth before any write is admitted."""
        require_storage_capacity(
            self.workspace, additional_bytes=max(0, int(additional_bytes)), charge=False
        )

    def plan(self) -> dict[str, Any]:
        """Publish an exact human-confirmation cleanup plan under mutation ownership.

        Current/rollback, user-pinned and in-flight inputs are retained. Raw history, base Features,
        reports, decisions and recovery patches stay governed by their owners; replay requires
        retained inputs. Each missing workspace has a plan and a question of its own, so a yes to
        this workspace's old files never lets another workspace go.

        Returns:
            Sealed references/targets, rooted retention, reclaimable bytes, explicit
            vector-cleanup refusals, and each missing workspace with its own confirmation.
        """
        # A workspace whose folder is back is not asked about. Its folder, and the backups of one
        # still away, may be on a share that takes seconds to answer: both are read before the gate.
        history.mark_missing(long_missing=True)
        missing = missing_workspaces()
        with self.session.mutation_gate.hold():
            require_no_pending_cleanup(self.workspace)
            values = self._cleanup_values()
            identity = self.owner.publish_input_plan(values)
            empty = not values["targets"] and not values.get("relinks")
            return {
                "status": "NOTHING_TO_CLEAN" if empty else "CONFIRMATION_REQUIRED",
                "plan_hash": identity,
                **values,
                "next_requests": {}
                if empty
                else {"confirm": {"operation": "STORAGE_CONFIRM", "storage_plan_hash": identity}},
                "ask_now": ""  # nothing to delete or relink, so nothing to ask
                if empty
                else (
                    "May I apply this exact storage cleanup plan, deleting its listed targets "
                    "and applying its listed model relinks?"
                ),
                "missing_workspaces": [self._removal(found) for found in missing],
                "refusals": [],
                "limitations": [
                    "CLASSIFIED_INPUT_AND_PANEL_OUTCOME_SNAPSHOTS_ONLY",
                    "RAW_HISTORY_BASE_FEATURES_AND_RECOVERY_PATCHES_RETAINED",
                    "PANEL_GENERATIONS_PAST_THE_PREVIOUS_AND_UNPUBLISHED_CHUNKS_RELEASED",
                    "REPORTS_AND_DECISIONS_RETAINED",
                    "REPLAY_REQUIRES_RETAINED_INPUTS",
                    "A_RETAINED_RETRIEVAL_MODEL_COPY_LINKS_TO_THE_MODEL_STORE_IT_MATCHES",
                ],
            }

    def _removal(self, found: dict[str, Any]) -> dict[str, Any]:
        """One missing workspace's own plan: what it holds, and the person's question."""
        backups = (
            "its backups, which cannot be read now and would go once they can"
            if found["backup_bytes"] is None
            else f"{_display_bytes(found['backup_bytes'])} of backups"
        )
        identity = self.owner.publish_input_plan({"missing_workspace": found})
        return {
            **found,
            "plan_hash": identity,
            "next_requests": {
                "confirm": {"operation": "STORAGE_CONFIRM", "storage_plan_hash": identity}
            },
            "ask_now": (
                f"The folder of workspace {found['name']} has been missing since "
                f"{found['missing_since'][:10]}; it was last at "
                f"{found['last_folder'] or 'a folder another workspace holds now'}. May I "
                "delete that workspace for good, with "
                f"{_display_bytes(found['results_bytes'])} of results only it holds and "
                f"{backups}? Without your yes it all "
                "stays, and its folder opened again or a restored backup brings it back."
            ),
        }

    def plan_forgetting(self, source: str) -> dict[str, Any]:
        """What forgetting a data source would delete, with the person's own question: every row it
        brought to this workspace, here and in the backups of it and of the machine, the sample
        `plugin record` kept beside it, which no backup holds, and the library installed for it
        where no other source uses it. The question is this plan's alone (`_forget_question`).

        Args:
            source: The source's name, whether or not it still stands in the workspace.
        """
        from alphalattice.control.task_control import (  # lazy: what a source was read by
            library_environment,
        )
        from alphalattice.control.workspace_runtime.storage.footprint import (  # lazy: a plan
            allocated_bytes,
        )

        with self.session.mutation_gate.hold():
            require_no_pending_cleanup(self.workspace)
            found = self._brought_by(source)
            backups = self._backups_holding(found)
            libraries = library_environment.used_alone(self.workspace, source)
            library_bytes = sum(allocated_bytes(one.folder) for one in libraries)
            files, rows_bytes = _files_and_bytes(found)
            forgotten = {
                **found,
                "backups": backups,
                "libraries": [one.folder.name for one in libraries],
                "library_bytes": library_bytes,
            }
            identity = self.owner.publish_input_plan({"forgotten_source": forgotten})
            told = {
                "plan_hash": identity,
                "source": source,
                "files": files,
                "reclaimable_bytes": rows_bytes + library_bytes,
                "backups": backups,
                "library_bytes": library_bytes,
                "references_hash": identity,  # what it brought is what the plan itself holds
                "targets": {},  # its rows are kept on the data root, none in the workspace's folder
                "bindings": [],
                "retained_bytes": unique_managed_bytes(managed_file_inventory(self.workspace)),
                "refusals": [],
                "limitations": [
                    "WHAT_WAS_WORKED_OUT_STAYS",
                    "THE_SOURCES_OWN_CODE_STAYS",
                ],
            }
            if not files and not found["bodies"] and not backups and not libraries:
                return {"status": "NOTHING_TO_CLEAN", **told, "next_requests": {}, "ask_now": ""}
        return {
            "status": "CONFIRMATION_REQUIRED",
            **told,
            "next_requests": {
                "confirm": {
                    "operation": "STORAGE_CONFIRM",
                    "storage_plan_hash": identity,
                    "source_name": source,
                }
            },
            "ask_now": _forget_question(identity, forgotten),
        }

    def _brought_by(self, source: str) -> dict[str, Any]:
        from alphalattice.control.task_control.source_authoring import (  # lazy: a source's files
            recording_of,
        )

        held, inside = history.kept_file_workspace(self.workspace), f"{SOURCE_ROWS}/{source}"
        files, bodies = (0, {}) if held is None else history.workspace_files_alone(held, inside)
        recording, sample = recording_of(self.workspace, source), None
        if recording.is_file():
            body, digest = verified_bytes(recording)
            sample = {"digest": digest, "bytes": len(body)}
        return {
            "source": source,
            "kept_under": held,
            "inside": inside,
            "files": files,
            "bodies": bodies,
            "recording": sample,
        }

    def _workspace_backups(self) -> WorkspaceBackups:
        manifest = read_research_workspace_manifest(self.workspace)
        return WorkspaceBackups(self.workspace, workspace_id=manifest.workspace_id)

    def _backups_holding(self, found: dict[str, Any]) -> int:
        """How many backups, the workspace's and the machine's, hold a row the source brought."""
        inside, held = found["inside"], found["kept_under"]
        with _backup_words():
            own: int = self._workspace_backups().naming(inside, found["bodies"])
            machine = default_backup_root("machine")
            return own + (0 if held is None else len(generations_naming(machine, held, inside)))

    def _forget(self, plan_hash: str, told: dict[str, Any]) -> dict[str, object]:
        """Delete what the person was told of, the backups first and the workspace's own rows
        last: a stop between leaves less than this plan tells and nothing beside it, and
        confirming it again finishes. One already applied answers the same."""
        from alphalattice.control.task_control import (  # lazy: what a source was read by
            library_environment,
        )
        from alphalattice.control.task_control.source_authoring import (  # lazy: its files
            recording_of,
        )

        source, inside = told["source"], told["inside"]
        with self.session.mutation_gate.hold():
            found = self._brought_by(source)
            if any(left and left != told[name] for name, left in found.items()):
                raise StorageRetentionError(
                    "storage.cleanup_plan_stale",
                    "The source has brought other rows since the person was asked; nothing was "
                    "deleted.",
                )
            held = told["kept_under"]
            with _backup_words():
                backups = self._workspace_backups().forget(inside, told["bodies"])
                if held is not None:
                    backups += forget_in_generations(default_backup_root("machine"), held, inside)
            if found["recording"] is not None:
                recording_of(self.workspace, source).unlink()
            waiting = 0 if held is None else history.forget_workspace_files(held, inside)
            whole = library_environment.leave(self.workspace, source, told["libraries"])
        return {
            "status": "COMPLETED",
            "deleted_paths": found["files"] + (found["recording"] is not None),
            "plan_hash": plan_hash,
            "source": source,
            "backups": backups,
            **({"waiting_bodies": waiting} if waiting else {}),
            **({} if whole else {"library_in_use": True}),
        }

    def status(self) -> dict[str, object]:
        """Measure the data root and estimate the current plan without publishing it."""
        from alphalattice.control.workspace_runtime.storage.footprint import (  # lazy: status
            allocated_by_category,
            allocated_bytes,
        )

        unavailable: dict[str, str] = {}
        try:
            categories = allocated_by_category(history.data_root())
        except OSError:
            categories = None
            unavailable["bytes_by_category"] = "storage.footprint_unreadable"
        try:  # read only: the person's outputs are never cleaned up
            outputs = allocated_bytes(self.workspace / "output")
        except OSError:
            outputs = None
            unavailable["output_bytes"] = "storage.footprint_unreadable"
        try:
            reclaimable = self._cleanup_values()["reclaimable_bytes"]
        except (OSError, ValueError, StorageRetentionError):
            reclaimable = None
            unavailable["reclaimable_bytes"] = "storage.cleanup_estimate_unavailable"
        return {
            "bytes_by_category": categories,
            "reclaimable_bytes": reclaimable,
            "output_bytes": outputs,
            "scratch_cleanup": self.session.scratch_cleanup,
            **({"unavailable": unavailable} if unavailable else {}),
        }

    def _cleanup_values(self) -> dict[str, object]:

        evidence = self._references()
        files = managed_file_inventory(self.workspace)
        targets = {
            path: digest
            for path, digest in evidence["source"]["targets"].items()
            if confined(self.workspace, path).is_file()
        }
        retained = tuple(row for row in files if row[0] not in targets)
        relinks = self._model_relinks()
        retained_bytes = unique_managed_bytes(retained) - sum(relinks.values())
        return {
            "references_hash": canonical_hash(evidence),
            "targets": dict(sorted(targets.items())),
            "bindings": [],  # deprecated in 0.2.8: no input is a cleanup target
            "retained_bytes": retained_bytes,
            "reclaimable_bytes": unique_managed_bytes(files) - retained_bytes,
            **({"relinks": relinks} if relinks else {}),
        }

    def _model_relinks(self) -> dict[str, int]:
        """The retained retrieval recipe's own model copy, when the machine's store holds its
        verified packs: offered to be linked to them, never deleted. Its bytes, which
        the capability hash binds, stay what sealed indexes read."""
        from ..composition.evidence_review_workspace import (  # lazy: not at start
            EvidenceReviewWorkspaceManifest,
        )

        try:
            binding = read_research_workspace_manifest(self.workspace).evidence_review
        except ResearchWorkspaceError:
            return {}
        if binding is None:
            return {}
        payload, digest = verified_bytes(confined(self.workspace, binding.relative_path))
        if digest != binding.file_digest:
            return {}
        manifest = EvidenceReviewWorkspaceManifest.model_validate_json(payload)
        root = confined(self.workspace, manifest.semantic_model_relative_path)
        if manifest.retrieval_recipe != RECIPE_MINILM_CPU:
            return {}
        held = model_store.retained_copy_bytes(root)
        if not held:
            return {}
        statuses = model_store.recipe_pack_statuses(
            model_store.default_store_root(), RECIPE_MINILM_CPU
        )
        if any(status.status != model_store.PACK_INSTALLED for status in statuses):
            return {}
        return {manifest.semantic_model_relative_path: held}

    def confirm(
        self,
        plan_hash: str,
        *,
        caller: str,
        source_name: str | None = None,
        question: str | None = None,
    ) -> dict[str, object]:
        """Require human confirmation and current references before applying the exact cleanup plan.

        Panel physical availability is reconciled after eviction. The model store proves
        retained-copy bytes before relinking and owns interrupted-swap recovery. A missing
        workspace's plan records it deleted; the collectors then remove what only it held.

        Args:
            plan_hash: Exact retained cleanup plan.
            caller: Explicit caller required to be HUMAN.
            source_name: The data source the person said may be forgotten, for a plan that does.
            question: What they were asked; a plan that forgets a source is good for its own alone.

        Returns:
            Completed cleanup path/count metadata and any exact retained-model relinks.

        Raises:
            ValueError: Caller is not human or exact reference/target admission differs.
            StorageRetentionError: Retained model packs cannot be verified/relinked; the same plan
                remains confirmable after repair.
        """

        if caller != "HUMAN":
            raise ValueError("storage.human_confirmation_required")
        plan = self.owner.input_plan(plan_hash)
        told = plan.payload.get("forgotten_source")
        if source_name != (told and told["source"]) or (
            told and question != _forget_question(plan_hash, told)
        ):  # before any plan is applied: a yes about a source is good for its own plan alone
            raise StorageRetentionError(
                "storage.cleanup_plan_stale",
                "The person was asked about another source, or in the words of another plan; "
                "nothing was deleted.",
            )
        if told:
            return self._forget(plan_hash, told)
        if "missing_workspace" in plan.payload:  # another workspace's: nothing here changes
            return self._delete_missing(plan_hash, plan.payload["missing_workspace"])
        with self.session.mutation_gate.hold():
            evidence = self._references()
            deleted = self._apply_sources(
                plan,
                references=evidence,
                targets=evidence["source"]["targets"],
                still_eligible=lambda: self._references()["source"]["targets"],
            )
            # The confirmed plan's relinks, through the model's owner: it proves the copy holds
            # the packs' bytes before it swaps, and finishes an interrupted swap.
            relinked: dict[str, int] = {}
            for relative in plan.payload.get("relinks") or {}:
                try:
                    relinked[relative] = model_store.relink_retained_copy(
                        model_store.default_store_root(), confined(self.workspace, relative)
                    )
                except model_store.ModelStoreError as error:
                    raise StorageRetentionError(
                        str(error).split(":")[0],
                        "The retrieval model's copy was not linked; the plan can be confirmed "
                        "again once the store's packs are verified and no reader holds the copy.",
                    ) from error
        return {
            "status": "COMPLETED",
            "deleted_paths": deleted,
            "plan_hash": plan_hash,
            **({"relinked": relinked} if relinked else {}),
        }

    def _delete_missing(self, plan_hash: str, missing: dict[str, Any]) -> dict[str, object]:
        """Record the plan's missing workspace deleted, unless its folder is back or unreadable or
        it holds other than the person was told, in its results or its backups."""
        if not delete_missing(missing, plan_hash):
            raise StorageRetentionError(
                "storage.cleanup_plan_stale",
                "The workspace's folder is back or cannot be read, or what its deletion would "
                "release changed; nothing was deleted.",
            )
        return {
            "status": "COMPLETED",
            "deleted_paths": 0,
            "plan_hash": plan_hash,
            "deleted_workspace": missing["workspace_id"],
        }

    def rebuild_evidence_index(self, index_id: str, *, caller: str) -> dict[str, object]:
        """Deprecated in 0.2.8, removed in 0.3.0: the Host's retrieval store keeps no
        per-generation evidence index, so there is none to rebuild; it refuses as it has since.

        Raises:
            ValueError: `storage.evidence_rebuild_caller_not_admitted` for a service, else
                `storage.evidence_runtime_not_admitted`.
        """
        del index_id
        if caller == "SERVICE_AUTOMATION":
            raise ValueError("storage.evidence_rebuild_caller_not_admitted")
        raise ValueError("storage.evidence_runtime_not_admitted")

    def pin(self, binding_hash: str, *, pinned: bool, caller: str) -> dict[str, object]:
        """Require human approval; nothing is pinned any more.

        A research input needs no pin: it is kept on the data root while a binding names it. The
        Host's retrieval store keeps no per-generation evidence index to pin.

        Args:
            binding_hash: The identity the person named.
            pinned: Whether to retain this explicit storage root.
            caller: Explicit caller required to be HUMAN.

        Returns:
            Never: every pin is refused by name.

        Raises:
            ValueError: Caller is not human, cleanup is pending, the identity is a kept research
                input (`storage.input_pin_retired`), or nothing it names can be pinned.
        """
        del pinned
        if caller != "HUMAN":
            raise ValueError("storage.human_confirmation_required")
        with self.session.mutation_gate.hold():
            require_no_pending_cleanup(self.workspace)
            if history.research_input_kept(binding_hash):
                raise ValueError("storage.input_pin_retired")
            raise ValueError("storage.input_pin_unavailable")
