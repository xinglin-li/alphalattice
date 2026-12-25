"""Task Control adapter for the strategy activation and its first dated update."""

from __future__ import annotations

import json
from dataclasses import asdict
from datetime import datetime
from functools import partial
from typing import TYPE_CHECKING, Any, Protocol, cast
from uuid import UUID

from alphalattice.capabilities.domain_contracts.host_stop import HostStopping, stop_requested
from alphalattice.capabilities.domain_contracts.source_identity import source_role_acquisition
from alphalattice.control.product_host.composition.research_read_scopes import (
    verified_study_evidence,
)
from alphalattice.control.product_host.composition.research_update_automation import (
    _Host,
    first_update,
)
from alphalattice.control.product_host.composition.task_kinds import STRATEGY_ACTIVATION_TASK_KIND
from alphalattice.control.task_control.contracts import (
    ResearchGoal,
    ResearchPlan,
    TaskEvidence,
    TaskExecution,
    TaskExecutionCompatibility,
    TaskInputEnvelope,
    TaskRecord,
    TaskReplan,
    WorkItemDefinition,
)
from alphalattice.control.task_control.runner import (
    MEMORY_ALLOCATION_REFUSED,
    StageDisposition,
    StageExecutionResult,
)
from alphalattice.control.workspace_runtime.content_store import (
    ContentAddressedStore,
    full_content_proof,
    verified_model_read_scope,
)
from alphalattice.control.workspace_runtime.mutation_gate import gate_subject
from alphalattice.interface.local_application.cli_contract import (
    REQUEST_PROVENANCE,
    RequestProvenance,
)
from alphalattice.interface.local_application.dispatcher import CommandAdmission
from alphalattice.interface.local_application.failure_codes import (
    located_failure,
    owner_failure_code,
)
from alphalattice.investment.alpha_research.scores.model_renewal import (
    verified_lifecycle_admissions,
)
from alphalattice.kernel.identity import canonical_json, identity_blake3, tagged_blake3
from alphalattice.kernel.resources import ResourceLeftOpen

if TYPE_CHECKING:
    from .strategy_activation import StrategyActivation


_STAGES = ("activate", "first_update")
_CATEGORY = "strategy-activation"
_VERIFIERS = tuple(f"{STRATEGY_ACTIVATION_TASK_KIND}.{stage}" for stage in _STAGES)
_WORKFLOW_ID = tagged_blake3(identity_blake3(canonical_json(_STAGES).encode()))
_VERIFIER_ID = tagged_blake3(identity_blake3(canonical_json(_VERIFIERS).encode()))
_CONTRACT_ID = tagged_blake3(
    identity_blake3(canonical_json({STRATEGY_ACTIVATION_TASK_KIND: 1}).encode())
)


class _ActivationHost(_Host, Protocol):
    """The activation and dated-update owners composed by the Host."""

    @property
    def activations(self) -> StrategyActivation | None: ...


class StrategyActivationCommand:
    """Admit a reviewed book by identity and run its ordered activation on a Task worker."""

    command_kind = task_kind = STRATEGY_ACTIVATION_TASK_KIND
    replans = (TaskReplan(task_kind=STRATEGY_ACTIVATION_TASK_KIND, admitting="STRATEGY_ACTIVATE"),)

    def __init__(
        self,
        host: _ActivationHost,
        book_task_id: UUID | None = None,
        bundle_directory: str | None = None,
        provenance: RequestProvenance | None = None,
        deployment: dict[str, object] | None = None,
    ) -> None:
        """Bind the workspace owner and any request that is ready to admit."""
        self.host = host
        self.book_task_id = book_task_id
        self.bundle_directory = bundle_directory
        self.provenance = provenance
        self.deployment = deployment
        self.session = host.workspace_session
        self.clock = host.dispatcher.clock

    def for_book(
        self,
        book_task_id: UUID,
        bundle_directory: str | None,
        provenance: RequestProvenance | None,
        deployment: dict[str, object] | None = None,
    ) -> StrategyActivationCommand:
        """Bind the admitted book, the checked request that names it and what it takes over."""
        return StrategyActivationCommand(
            self.host, book_task_id, bundle_directory, provenance, deployment
        )

    def admit(self) -> CommandAdmission:
        """Keep only the authorized request's identity and inputs on the serving path."""
        assert self.book_task_id is not None
        now = self.clock()
        envelope = TaskInputEnvelope.create(
            task_kind=STRATEGY_ACTIVATION_TASK_KIND,
            input_schema_id=_CATEGORY,
            payload={
                "book_task_id": str(self.book_task_id),
                "bundle_directory": self.bundle_directory,
                "provenance": None if self.provenance is None else asdict(self.provenance),
                **({} if self.deployment is None else {"deployment": self.deployment}),
            },
        )
        goal = ResearchGoal.create(
            goal_kind="ACTIVATE_RESEARCH_STRATEGY",
            input_hash=envelope.input_hash,
            deliverable_kind="StrategyActivationResult",
            summary="Activate the reviewed strategy book and admit its first dated update.",
        )
        plan = ResearchPlan.create(
            goal_hash=goal.goal_hash,
            workflow_definition_hash=_WORKFLOW_ID,
            verifier_catalog_hash=_VERIFIER_ID,
            work_items=tuple(
                WorkItemDefinition.create(
                    stage_id=stage, dependency_ids=_STAGES[:i], verifier_id=_VERIFIERS[i]
                )
                for i, stage in enumerate(_STAGES)
            ),
        )
        admission = self.session.task_control_registry.admit(
            input_envelope=envelope, goal=goal, plan=plan, observed_at=now
        )
        record = admission.record
        return CommandAdmission(
            task_id=record.task_id,
            lifecycle=record.lifecycle.value,
            joined=admission.duplicate_active,
        )

    def execute(self, task_id: UUID, *, expected_task_hash: str | None = None) -> None:
        """Dispatch or recover the Task through the workspace's existing runner."""
        task = self.session.task_control_registry.task(task_id)
        # The source-check workers share this proof in their own contexts. The command
        # owns and closes it outside the stage's Task-resource scope.
        with full_content_proof():
            self.session.execute_admitted(task, self, self.clock, expected_task_hash)

    def compatibility(self, task: TaskRecord) -> TaskExecutionCompatibility:
        """Retain the workflow and its result contract across worker recovery."""
        return self.session.workflow_compatibility(
            task, contract=_CONTRACT_ID, workflow=_WORKFLOW_ID
        )

    def execute_stage(
        self, *, task: TaskRecord, execution: TaskExecution, work_item: WorkItemDefinition
    ) -> StageExecutionResult:
        """Publish the checkpoint before preparing its dated update and review offer."""
        payload = task.input.payload
        given = payload["provenance"]
        provenance = RequestProvenance(**given) if isinstance(given, dict) else None
        scope = REQUEST_PROVENANCE.set(provenance)
        stage = work_item.stage_id
        try:
            with gate_subject("STRATEGY_ACTIVATE", task.task_id):
                if stage == "activate":
                    answer = self._activate(
                        UUID(str(payload["book_task_id"])),
                        cast("dict[str, Any] | None", payload.get("deployment")),
                    )
                else:
                    assert stage == "first_update"
                    answer = self.readback(task.task_id, "activate")
                    folder = payload.get("bundle_directory")
                    named = {**answer, "bundle_directory": folder} if folder else answer
                    answer.update(first_update(self.host, named, provenance))
                if answer.get("status") == "REFUSED":
                    return StageExecutionResult(
                        StageDisposition.BLOCKED, failure_code=str(answer["failure_code"])
                    )
                store = self._store()
                document = json.dumps(answer, sort_keys=True, allow_nan=False).encode()
                digest = store.publish_document(
                    category=_CATEGORY, payload=document, extension="json"
                )
                return StageExecutionResult(
                    StageDisposition.READY,
                    evidence=(
                        TaskEvidence(
                            evidence_kind=work_item.verifier_id,
                            reference=f"playpen://{_CATEGORY}/{digest}",
                            content_hash=digest,
                        ),
                    ),
                )
        except MemoryError:
            return StageExecutionResult(
                StageDisposition.BLOCKED, failure_code=MEMORY_ALLOCATION_REFUSED
            )
        except Exception as error:
            if isinstance(error, HostStopping) and stop_requested():
                raise
            if isinstance(error, ResourceLeftOpen) and owner_failure_code(error) in {
                None,
                ResourceLeftOpen.failure_class,
            }:
                raise
            if owner_failure_code(error) is None and not isinstance(
                error, (ValueError, OSError, KeyError)
            ):
                raise
            failure = located_failure(error, "strategy_activation.refused")
            return StageExecutionResult(
                StageDisposition.BLOCKED, failure_code=str(failure["failure_code"])
            )
        finally:
            REQUEST_PROVENANCE.reset(scope)

    def _activate(self, book_task_id: UUID, deployment: dict[str, Any] | None) -> dict[str, object]:
        activations = self.host.activations
        if activations is None:
            raise ValueError("strategy_activation.research_strategy_required")
        with (
            source_role_acquisition(fresh=True),
            verified_model_read_scope(),
            verified_lifecycle_admissions(),
            verified_study_evidence(),
        ):
            back = activations.continues(book_task_id)
            if deployment is None:
                return (
                    activations.activate(book_task_id)
                    if back is None
                    else activations.resume(back[0])
                )
            from .strategy_deploy import takeover  # lazy: only a swap checks its terms

            done = activations.started(
                str(deployment["terms"]["strategy"]),
                datetime.fromisoformat(deployment["approved_at"]),
            )
            if done is not None:
                return done
            agreed = partial(takeover, cast(Any, self.host), deployment)
            return (
                activations.activate(book_task_id, agreed)
                if back is None
                else activations.resume(back[0], agreed)
            )

    def _store(self) -> ContentAddressedStore:
        return ContentAddressedStore(
            self.session.workspace / "artifacts", uri_prefix="playpen://strategy-activation"
        )

    def _read(self, digest: str) -> dict[str, Any]:
        with full_content_proof():
            body = self._store().load_document(
                category=_CATEGORY, content_hash=digest, extension="json"
            )
        answer = json.loads(body)
        if not isinstance(answer, dict):
            raise ValueError("strategy_activation.result_unreadable")
        return answer

    def verify_stage(
        self,
        *,
        evidence: tuple[TaskEvidence, ...],
        **_stage: object,
    ) -> tuple[TaskEvidence, ...]:
        """Verify the sealed result before exposing its retained evidence."""
        (item,) = evidence
        self._read(item.content_hash)
        return evidence

    def readback(self, task_id: UUID, stage: str = "first_update") -> dict[str, Any]:
        """Read a verified stage's answer by its Task receipt."""
        registry = self.session.task_control_registry
        for receipt in reversed(registry.stage_receipts(task_id)):
            if receipt.stage_id == stage and receipt.status == "VERIFIED":
                (item,) = receipt.evidence
                return self._read(item.content_hash)
        raise ValueError("strategy_activation.result_unreadable")
