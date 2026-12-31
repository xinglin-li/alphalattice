"""Task Control adapter for the strategy activation and its first dated update."""

from __future__ import annotations

import json
from collections import defaultdict, deque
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
from alphalattice.control.product_host.strategies.started import SEALS
from alphalattice.control.task_control.contracts import (
    ResearchGoal,
    ResearchPlan,
    TaskEvidence,
    TaskExecution,
    TaskExecutionCompatibility,
    TaskInputEnvelope,
    TaskLifecycle,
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
from alphalattice.interface.local_application.questions import runs_as
from alphalattice.investment.alpha_research.scores.model_renewal import (
    verified_lifecycle_admissions,
)
from alphalattice.kernel.identity import canonical_json, identity_blake3, tagged_blake3
from alphalattice.kernel.resources import ResourceLeftOpen

if TYPE_CHECKING:
    from .strategy_activation import StrategyActivation


_STAGES = (SEALS, "first_update")
_CATEGORY = "strategy-activation"
_VERIFIERS = tuple(f"{STRATEGY_ACTIVATION_TASK_KIND}.{stage}" for stage in _STAGES)
_WORKFLOW_ID = tagged_blake3(identity_blake3(canonical_json(_STAGES).encode()))
_VERIFIER_ID = tagged_blake3(identity_blake3(canonical_json(_VERIFIERS).encode()))
_CONTRACT_ID = tagged_blake3(
    identity_blake3(canonical_json({STRATEGY_ACTIVATION_TASK_KIND: 1}).encode())
)


def _same_first_use_activation(old: dict[str, Any], new: dict[str, Any]) -> bool:
    """A renewed first-use request can change session and time while keeping the same terms."""
    old_sender, new_sender = old.get("provenance"), new["provenance"]
    if not isinstance(old_sender, dict) or any(
        old_sender.get(key) != new_sender[key] for key in ("goal_id", "delegation")
    ):
        return False
    if any(old.get(key) != new[key] for key in ("book_task_id", "bundle_directory")):
        return False
    previous, proposed = old.get("deployment"), new.get("deployment")
    if not isinstance(previous, dict) or not isinstance(proposed, dict):
        return previous is None and proposed is None
    return {k: v for k, v in previous.items() if k != "approved_at"} == {
        k: v for k, v in proposed.items() if k != "approved_at"
    }


class _ActivationHost(_Host, Protocol):
    """The activation and dated-update owners composed by the Host."""

    @property
    def activations(self) -> StrategyActivation | None: ...

    def seal_promise(self, package_id: str) -> None: ...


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
        book_task_id: UUID | None,
        bundle_directory: str | None,
        provenance: RequestProvenance | None,
        deployment: dict[str, object] | None = None,
    ) -> StrategyActivationCommand:
        """Bind the admitted book, the checked request that names it and what it takes over; a
        file's deployment names its judged try and no book."""
        return StrategyActivationCommand(
            self.host, book_task_id, bundle_directory, provenance, deployment
        )

    def admit(self) -> CommandAdmission:
        """Keep only the authorized request's identity and inputs on the serving path."""
        assert self.book_task_id is not None or self.deployment is not None
        now = self.clock()
        envelope = TaskInputEnvelope.create(
            task_kind=STRATEGY_ACTIVATION_TASK_KIND,
            input_schema_id=_CATEGORY,
            payload={
                "book_task_id": None if self.book_task_id is None else str(self.book_task_id),
                "bundle_directory": self.bundle_directory,
                "provenance": None if self.provenance is None else asdict(self.provenance),
                **({} if self.deployment is None else {"deployment": self.deployment}),
            },
        )
        goal = ResearchGoal.create(
            goal_kind="ACTIVATE_RESEARCH_STRATEGY",
            input_hash=envelope.input_hash,
            deliverable_kind="StrategyActivationResult",
            summary="Activate the reviewed strategy book and admit its first dated update."
            if self.deployment is None
            else "Start the strategy file and admit its first dated update.",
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
        stopped, request = self._blocked_first_use(envelope)
        admission = self.session.task_control_registry.admit(
            input_envelope=envelope,
            goal=goal,
            plan=plan,
            observed_at=now,
            continues=stopped,
            admission_request=request,
        )
        record = admission.record
        return CommandAdmission(
            task_id=record.task_id,
            lifecycle=record.lifecycle.value,
            joined=admission.duplicate_active,
        )

    def _blocked_first_use(
        self, envelope: TaskInputEnvelope
    ) -> tuple[tuple[TaskRecord, ...], dict[str, Any] | None]:
        """Link the same first use's held-file stop to its new, independently admitted Task."""
        given = self.provenance
        if given is None or given.goal_id is None or given.delegation is None:
            return (), None
        registry = self.session.task_control_registry
        matching = {
            task.task_id: task
            for task in registry.tasks()
            if task.task_kind == self.task_kind
            and _same_first_use_activation(task.input.payload, envelope.payload)
        }
        stopped = [
            task
            for task in matching.values()
            if task.lifecycle is TaskLifecycle.BLOCKED
            and task.failure_code == "catalog.replace_blocked"
        ]
        if not stopped:
            return (), None
        earlier: dict[UUID, list[UUID]] = defaultdict(list)
        for link in registry.recovery_links():
            source = matching.get(link.source_task_id)
            child = link.successor_task_id
            if (
                source is not None
                and link.source_record_hash == source.record_hash
                and child is not None
                and child in matching
            ):
                earlier[child].append(source.task_id)
        # A live or successful successor covers every exact stop that reaches it.
        # A stop or an interrupted writer can still leave the earlier stop owed a continuation.
        covered = {
            key
            for key, task in matching.items()
            if task.lifecycle
            not in {TaskLifecycle.BLOCKED, TaskLifecycle.CANCELLED, TaskLifecycle.RECOVERY_REQUIRED}
        }
        queue = deque(covered)
        while queue:
            for key in earlier.get(queue.popleft(), ()):
                if key not in covered:
                    covered.add(key)
                    queue.append(key)
        unlinked = tuple(task for task in stopped if task.task_id not in covered)
        request: dict[str, Any]
        if self.deployment is None:
            request = {"operation": "STRATEGY_ACTIVATE_RUN", "task_id": str(self.book_task_id)}
        else:
            request = {
                "operation": "STRATEGY_DEPLOY",
                "strategy_name": cast("dict[str, Any]", self.deployment["terms"])["strategy"],
            }
        if self.bundle_directory is not None:
            request["bundle_directory"] = self.bundle_directory
        return unlinked, request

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
                    book = payload["book_task_id"]
                    answer = self._activate(
                        None if book is None else UUID(str(book)),
                        cast("dict[str, Any] | None", payload.get("deployment")),
                    )
                    if answer.get("status") == "ACTIVATED":
                        self.host.seal_promise(str(answer["strategy_package_id"]))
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

    def _activate(
        self, book_task_id: UUID | None, deployment: dict[str, Any] | None
    ) -> dict[str, object]:
        activations = self.host.activations
        if activations is None:
            raise ValueError("strategy_activation.research_strategy_required")
        with (
            source_role_acquisition(fresh=True),
            verified_model_read_scope(),
            verified_lifecycle_admissions(),
            verified_study_evidence(),
        ):
            if deployment is None:
                assert book_task_id is not None
                back = activations.continues(book_task_id)
                return (
                    activations.activate(book_task_id)
                    if back is None
                    else activations.resume(back[0])
                )
            from .strategy_deploy import takeover  # lazy: only a swap checks its terms

            terms = deployment["terms"]
            done = activations.started(
                runs_as(terms),
                datetime.fromisoformat(deployment["approved_at"]),
            )
            if done is not None:
                if (terms.get("file") or {}).get("year") is None:
                    return done
                from .strategy_file_start import told_again  # lazy: a file's own

                return done | told_again(cast(Any, self.host), str(done["strategy_package_id"]))
            agreed = partial(takeover, cast(Any, self.host), deployment)
            if book_task_id is None:
                from .strategy_file_start import (  # lazy: a file's own
                    named_file,
                    start_example,
                    start_file,
                )

                revision = str(terms["file"]["list_revision"])
                if deployment.get("delegation") is not None:
                    return start_example(cast(Any, self.host), agreed, revision)
                file = named_file(cast(Any, self.host), str(terms["strategy"]))
                if file is None:  # it was taken away since
                    raise ValueError("strategy_deploy.terms_changed")
                return start_file(cast(Any, self.host), file, agreed, revision)
            back = activations.continues(book_task_id)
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
