"""Bounded, root-based retention planning for large desktop artifacts."""

from __future__ import annotations

import json
import os
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any, NamedTuple

from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.capabilities.domain_contracts.persistence import replace_with_retry
from alphalattice.control.workspace_runtime.verified_facts import verified_file_digest
from alphalattice.foundation.data_layer.panel_storage import (
    LegacyPanelCleanupFile,
    legacy_panel_cleanup_file,
)
from alphalattice.kernel.files import unlink_with_retry
from alphalattice.kernel.identity import (
    blake3_filename,
    blake3_from_filename,
    is_blake3,
    read_sealed,
    record_sealed,
)

if TYPE_CHECKING:
    from alphalattice.control.product_host.storage.contracts import StorageEvictionPlan


def require_available_input(workspace: Path, relative: str) -> None:
    """Distinguish authorised eviction from an unexplained missing input."""
    root = workspace / "artifacts/storage-governance"
    for path in (root / "input-cleanup-started").glob("*.json"):
        named = blake3_from_filename(path.stem)
        plan = None if named is None else _sealed_plan(path, named)
        if plan is None:
            raise StorageRetentionError(
                "storage.retention_root_mismatch", "Invalid cleanup admission."
            )
        if relative in plan.payload["targets"]:
            complete = root / "input-cleanup-completed" / path.name
            if complete.is_file() and complete.read_bytes() == path.read_bytes():
                raise StorageRetentionError(
                    "research_experiment.input_evicted_by_retention",
                    "Large input was released by an approved cleanup; metadata is retained.",
                )
            raise StorageRetentionError(
                "storage.cleanup_recovery_required",
                "Resume the admitted cleanup before using this input.",
            )


def restored_from_backup(workspace: Path) -> bool:
    """Whether a backup's restore made this workspace, which leaves its generation there."""
    return (workspace / "held-state" / "generation.json").is_file()


def file_content_hash(path: Path) -> str:
    """The file's BLAKE3 through the trust record used by the cleanup proof."""
    digest: str = verified_file_digest(path)
    return digest


class InputPlan(NamedTuple):
    """A published input plan, read once for a whole confirmation."""

    plan_hash: str
    body: bytes
    payload: dict[str, Any]


def _sealed_plan(path: Path, plan_hash: str) -> InputPlan | None:
    """A governance record named by its payload's canonical hash, read through its seal; None
    when the file holds another payload."""
    return read_sealed(
        path,
        plan_hash,
        lambda body: InputPlan(plan_hash, body, json.loads(body)),
        lambda plan: canonical_hash(plan.payload) == plan_hash,
    )


def input_cleanup_state(
    workspace: Path, *, panel_retirement: str | None = None
) -> tuple[tuple[str, ...], bool]:
    """Read pending plans and whether the named sealed update's cleanup finished."""
    root = workspace / "artifacts/storage-governance"
    pending = []
    settled = False
    for path in sorted((root / "input-cleanup-started").glob("*.json")):
        identity = blake3_from_filename(path.stem)
        plan = None if identity is None else _sealed_plan(path, identity)
        if identity is None or plan is None:
            raise StorageRetentionError(
                "storage.retention_root_mismatch", "Cleanup intent changed."
            )
        completed = root / "input-cleanup-completed" / path.name
        if not completed.exists():
            pending.append(identity)
        elif completed.read_bytes() != plan.body:
            raise StorageRetentionError(
                "storage.retention_root_mismatch", "Cleanup receipt changed."
            )
        elif (
            panel_retirement is not None
            and plan.payload.get("panel_retirement") == panel_retirement
        ):
            settled = True
    return tuple(pending), settled


def pending_input_cleanups(workspace: Path) -> tuple[str, ...]:
    return input_cleanup_state(workspace)[0]


def require_no_pending_cleanup(workspace: Path) -> None:
    if pending_input_cleanups(workspace):
        raise StorageRetentionError(
            "storage.cleanup_recovery_required", "Resume approved cleanup before new mutation."
        )


class StorageRetentionError(RuntimeError):
    """Carry a named public storage retention refusal with explicit detail."""

    def __init__(self, failure_code: str, detail: str) -> None:
        """Retain the explicit storage retention failure code and message.

        Args:
            failure_code: Named owner-supplied public failure code.
            detail: Explicit refusal explanation.
        """
        super().__init__(detail)
        self.failure_code = failure_code


class BoundedStorageRetentionOwner:
    """Resolve current/rollback roots and freeze exact unrooted file candidates."""

    def __init__(self, workspace: Path) -> None:
        """Resolve confined artifact and storage governance roots for one explicit workspace.

        Args:
            workspace: Caller-owned admitted workspace root.
        """
        self.workspace = workspace.resolve()
        self.artifact_root = self.workspace / "artifacts"
        self.governance_root = self.artifact_root / "storage-governance"

    def apply(self, plan: StorageEvictionPlan) -> int:
        """Apply a supplied retention plan to existing confined targets and record availability.

        Args:
            plan: Explicit admitted retention plan.

        Returns:
            Number of existing files removed.

        Raises:
            StorageRetentionError: A resolved eviction target escapes the workspace.
        """
        deleted = 0
        for relative in plan.evict_paths:
            target = (self.workspace / relative).resolve()
            try:
                target.relative_to(self.workspace)
            except ValueError as exc:
                raise StorageRetentionError(
                    "storage.retention_root_mismatch", "Eviction target escaped the workspace."
                ) from exc
            if target.is_file():
                unlink_with_retry(target)
                deleted += 1
        self.publish_availability(plan)
        return deleted

    def input_plan(self, plan_hash: str) -> InputPlan:
        """A published input plan, its payload proved by its identity."""
        if not is_blake3(plan_hash):
            raise StorageRetentionError("storage.plan_invalid", "Invalid plan identity.")
        path = self.governance_root / "input-plans" / f"{blake3_filename(plan_hash)}.json"
        plan = _sealed_plan(path, plan_hash)
        if plan is None:
            raise StorageRetentionError(
                "storage.cleanup_plan_stale", "Plan bytes changed; preview again."
            )
        return plan

    def publish_input_plan(self, values: dict[str, object]) -> str:
        """Publish an explicit exact input cleanup declaration by canonical identity.

        Args:
            values: Owner-resolved cleanup fields and reference/target bindings.

        Returns:
            Canonical retained input-plan identity.
        """
        identity = canonical_hash(values)
        self._publish("input-plans", identity, values)
        return str(identity)

    def apply_input_plan(
        self,
        plan: InputPlan,
        *,
        references_hash: str,
        eligible_targets: dict[str, str],
        reconcile_panels: Callable[[], None] | None = None,
        still_eligible: Callable[[], Mapping[str, str]] | None = None,
    ) -> int:
        """Journal authorised intent before unlink; recovery repeats this exact plan.

        Complete Panel cleanup after the caller's availability projection succeeds. Once every
        target is read, `still_eligible` is asked what may go now, and one that is named by then
        ends the plan before a file is let go.

        A target the journalled plan already released is not asked to be
        eligible again: it is gone, and the resume releases only what remains.
        A started plan resumes even when the references changed since it was
        journalled (a reference field retired, say): its intent is admitted, and
        each target it still holds must be eligible under the current roots.
        """
        plan_hash, body, payload = plan
        name = f"{blake3_filename(plan_hash)}.json"
        started = self.governance_root / "input-cleanup-started" / name
        if payload["references_hash"] != references_hash and not started.is_file():
            raise StorageRetentionError(
                "storage.cleanup_plan_stale", "Storage references changed; preview again."
            )
        completed = self.governance_root / "input-cleanup-completed" / name
        panel_files = {}
        for relative, digest in payload["targets"].items():
            try:
                panel_file = legacy_panel_cleanup_file(self.workspace, relative)
            except ValueError as error:
                raise StorageRetentionError(
                    "storage.retention_root_mismatch", "Cleanup target is outside input storage."
                ) from error
            if panel_file is not None:
                panel_files[relative] = panel_file
            target = panel_file or self.workspace / relative
            released = started.exists() and not target.exists()
            if eligible_targets.get(relative) != digest and not released:
                raise StorageRetentionError(
                    "storage.cleanup_target_protected",
                    "A target is not eligible under current roots.",
                )
        if completed.is_file():
            if completed.read_bytes() != body:
                raise StorageRetentionError(
                    "storage.retention_root_mismatch", "Cleanup receipt differs."
                )
            return 0
        targets: list[Path | LegacyPanelCleanupFile] = []
        for relative, expected in payload["targets"].items():
            target = panel_files.get(relative) or (self.workspace / relative).resolve()
            if started.exists() and not target.exists():
                continue  # this admitted cleanup already released the file
            if isinstance(target, Path):
                allowed = (
                    relative.startswith(
                        "artifacts/data-operations/execution-outcomes/development/chunks/"
                    )
                    and relative.endswith(".parquet")
                ) or (
                    relative.startswith(
                        (
                            "artifacts/alpha-research/current/workspace-observation-history/",
                            "artifacts/data-operations/execution-outcomes/local-qa-preparation/",
                        )
                    )
                    and relative.endswith((".parquet", ".json"))
                )
                if (
                    not target.is_relative_to(self.workspace)
                    or not allowed
                    or target.relative_to(self.workspace).as_posix() != relative
                ):
                    raise StorageRetentionError(
                        "storage.retention_root_mismatch",
                        "Cleanup target is outside input storage.",
                    )
            if not target.exists():
                raise StorageRetentionError(
                    "storage.cleanup_plan_stale", "Input disappeared before cleanup admission."
                )
            digest = (
                target.digest()
                if isinstance(target, LegacyPanelCleanupFile)
                else file_content_hash(target)
            )
            if digest != expected:
                raise StorageRetentionError("storage.cleanup_plan_stale", "Input bytes changed.")
            targets.append(target)
        if still_eligible is not None and targets:
            now = still_eligible()
            if any(
                now.get(relative) != digest
                for relative, digest in payload["targets"].items()
                if (panel_files.get(relative) or self.workspace / relative).exists()
            ):
                raise StorageRetentionError(
                    "storage.cleanup_target_protected",
                    "A target is not eligible under current roots.",
                )
        self._publish("input-cleanup-started", plan_hash, payload)
        deleted = 0
        for target in targets:
            if not target.exists():
                continue
            if isinstance(target, LegacyPanelCleanupFile):
                target.unlink()
            else:
                unlink_with_retry(target)
            deleted += 1
        self._publish_availability(tuple(payload["targets"]), plan_hash)
        if reconcile_panels is not None and panel_files:
            reconcile_panels()
        self._publish("input-cleanup-completed", plan_hash, payload)
        return deleted

    def publish_availability(self, plan: StorageEvictionPlan) -> str:
        """Publish physical availability records for an exact eviction plan.

        Args:
            plan: Explicit retention plan whose paths are recorded.

        Returns:
            Retained availability publication identity.
        """
        return self._publish_availability(plan.evict_paths, plan.plan_hash)

    def _publish_availability(self, paths: tuple[str, ...], plan_hash: str) -> str:
        from .contracts import PhysicalAvailability  # lazy: an eviction

        entries = [
            {
                "relative_path": relative,
                "availability": PhysicalAvailability.EVICTED_BY_RETENTION.value,
                "eviction_plan_hash": plan_hash,
            }
            for relative in paths
        ]
        identity = {
            "kind": "StoragePhysicalAvailabilityIndex",
            "eviction_plan_hash": plan_hash,
            "entries": entries,
        }
        index_hash = str(canonical_hash(identity))
        self._publish("availability", index_hash, {**identity, "index_hash": index_hash})
        return index_hash

    def _publish(self, category: str, identity: str, payload: dict[str, object]) -> None:
        target = self.governance_root / category / f"{blake3_filename(identity)}.json"
        content = json.dumps(
            payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")
        target.parent.mkdir(parents=True, exist_ok=True)
        staged = target.with_name(f".{target.name}.{os.getpid()}.tmp")
        if target.exists() and target.read_bytes() != content:
            raise StorageRetentionError(
                "storage.retention_root_mismatch", "Storage governance identity was reused."
            )
        if not target.exists():
            staged.write_bytes(content)
            replace_with_retry(staged, target)
            record_sealed(target, identity)
        staged.unlink(missing_ok=True)


_DECLARED_ARTIFACT_REFERENCES = {
    "availability_closure_hash",
    "base_closure_hash",
    "chunk_hash",
    "recipe_hash",
    "row_receipt_assignment_hash",
    "sector_map_hash",
}


def _artifact_references(value: object) -> set[str]:
    """Return only declared artifact edges, never arbitrary provenance hashes."""
    found: set[str] = set()
    if isinstance(value, list):
        for item in value:
            found.update(_artifact_references(item))
    elif isinstance(value, dict):
        descriptor_hash = value.get("content_hash") if "uri" in value else None
        if isinstance(descriptor_hash, str) and is_blake3(descriptor_hash):
            found.add(descriptor_hash)
        for key, item in value.items():
            if key in _DECLARED_ARTIFACT_REFERENCES:
                candidate = str(item)
                if is_blake3(candidate):
                    found.add(candidate)
            if isinstance(item, (dict, list)):
                found.update(_artifact_references(item))
    return found


__all__ = ["BoundedStorageRetentionOwner", "StorageRetentionError"]
