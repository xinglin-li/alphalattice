"""The CPU budget, Task places, model and feature extensions, client operations and events."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from contextlib import nullcontext
from typing import (
    Any,
    Literal,
    cast,
)

from pydantic import ValidationError

from alphalattice.capabilities.data.errors import DataError
from alphalattice.control.product_host.composition.data_question import without_a_list
from alphalattice.control.product_host.composition.plain_refusals import (
    SELECTOR_CODES,
    explain,
    refused,
)
from alphalattice.control.product_host.composition.portfolio_operations_core import (
    _PortfolioOperationsCore,
    _request_fields,
)
from alphalattice.control.product_host.composition.research_review_outcome import (
    _review_outcome_body as _review_outcome_body,
)
from alphalattice.control.product_host.composition.research_workspace import (
    ResearchWorkspaceError,
    read_research_workspace_manifest,
    update_research_workspace_manifest,
)
from alphalattice.control.product_host.composition.task_supervision import (
    register_wake,
)
from alphalattice.control.product_host.publication.goals import first_use_review_road
from alphalattice.control.task_control.contracts import (
    TaskLifecycle,
)
from alphalattice.control.task_control.queue import (
    read_queue_setting,
    running_places,
    waiting_places,
    write_queue_setting,
)
from alphalattice.control.task_control.registry import (
    TaskQueueHeadAuthorityError,
)
from alphalattice.evidence.alternative_evidence.runtime.execution import (
    MAXIMUM_CPU_BUDGET,
    PREPARATIONS,
    CpuBudgetStore,
    budget_cores,
    machine_load,
    plan_execution,
)
from alphalattice.evidence.alternative_evidence.storage.inventory import EvidenceStorageBinding
from alphalattice.interface.local_application.activity import (
    ActivityReadQuery,
    ExternalActivityEventDocument,
    OperationObserver,
)
from alphalattice.interface.local_application.cli_contract import (
    REQUEST_PROVENANCE,
    RequestProvenance,
    operation_schema,
    wake_vendor,
)
from alphalattice.interface.local_application.failure_codes import (
    located_failure,
    public_failure,
    safe_failure_code,
)
from alphalattice.interface.local_application.goals import (
    GoalAcceptedAnswerReceipt,
    is_first_use,
)
from alphalattice.interface.local_application.native_bridge import (
    set_usage_reading,
    usage_reading_answer,
)
from alphalattice.interface.local_application.operations import OPERATIONS, PERSON_ONLY
from alphalattice.interface.local_application.portfolio_request_fields.contracts import (
    PortfolioResearchOperation,
)
from alphalattice.interface.local_application.portfolio_research import (
    OperationCaller,
    PortfolioResearchOperationRequest,
    full_request_document,
    request_document_schema,
)
from alphalattice.interface.local_application.questions import (
    ANALYST_READS_QUESTION,
)
from alphalattice.kernel.door import question_key
from alphalattice.kernel.resources import open_file_limit
from alphalattice.protocols.actor_execution.bundles import bundle_slot


class PortfolioOperationsSettings(_PortfolioOperationsCore):
    """The CPU budget, Task places, model and feature extensions, client operations and events."""

    __slots__ = ()

    def cpu_budget(self) -> dict[str, object]:
        """Read the declared CPU budget, observed machine and current preparation capacity.

        The budget as set, the machine as found (processors, load, memory, book preparations
        running), what the budget gives a book now and the last preparation's receipt: what an
        operator or agent reads to choose a budget. An execution setting (`cpu-budget show` and
        `set`): how fast, never what (F1). The book preparations running are this process's,
        counted on the workspace's Task registry without opening the Evidence review.
        """
        store = CpuBudgetStore(self.workspace_session.workspace / "runtime")
        budget = store.read()
        machine = machine_load(
            preparations_running=PREPARATIONS.running_on(
                self.workspace_session.task_control_registry
            )
        )
        now = plan_execution(
            budget,
            machine,
            units=MAXIMUM_CPU_BUDGET,
            task_id=None,
            planned_at=self.dispatcher.clock(),
        )
        last = store.last()
        cores, reason = budget_cores(budget, machine)
        last_task, last_fits = store.last_task(), store.last_model_fits()
        queue = read_queue_setting(self.workspace_session.workspace / "runtime")
        places, places_reason = waiting_places(queue)
        running, running_reason = running_places(queue)
        tasks = self.workspace_session.task_control_registry.tasks()
        return {
            "status": "CPU_BUDGET",
            **budget.model_dump(mode="json", exclude={"schema_version"}),
            "task_queue": {
                **queue.model_dump(mode="json", exclude={"schema_version"}),
                "places": places,
                "reason": places_reason,
                "waiting_now": sum(task.lifecycle is TaskLifecycle.QUEUED for task in tasks),
                "running_places": running,
                "running_reason": running_reason,
            },
            "machine": {**machine.model_dump(mode="json"), "open_file_limit": open_file_limit()},
            "a_book_now": {
                "cores": now.cores,
                "units_at_once_at_most": now.units_at_once,
                "threads_first_unit": now.threads_first_unit,
                "threads_per_session": now.threads_per_session,
                "reason": now.reason,
            },
            "a_task_now": {"cores": cores, "reason": reason},
            "last_preparation": None if last is None else last.model_dump(mode="json"),
            "last_task": None if last_task is None else last_task.model_dump(mode="json"),
            "last_model_fits": None if last_fits is None else last_fits.model_dump(mode="json"),
            "guidance": (
                "auto takes the processors not in use when a preparation or a Task starts. "
                "Before a heavy Task the agent keeps auto unless the machine is busy with other "
                "work or small; then it sets a number of cores itself, without asking, and says "
                "in one line what it set and how to change it. A budget changes how "
                "fast work runs, never what it computes: a book's "
                "model sessions prove the retrieval canary when they load, a Task's DuckDB and "
                "Arrow reads give the same values at any count, and an Alpha study's LightGBM "
                "fits prove their canary at the count they run on. The agent never changes a "
                "study's model, window or bounds to save time. tasks_waiting sets how many "
                "Tasks may wait behind the running one (auto: one place per four processors); a "
                "request past the last place is refused before its planning work, and a Task "
                "waiting for its recovery holds no running place. tasks_running sets how many "
                "Risk and Factor studies and Evidence installs run at once (auto: two from eight "
                "processors); they share the budget's cores and compute the same results."
            ),
        }

    def set_cpu_budget(
        self, value: object, *, chosen_by: Literal["HUMAN", "EXTERNAL_AUTOMATION"]
    ) -> dict[str, object]:
        """Set the CPU budget used when the next preparation is planned.

        Set the workspace's CPU budget: `auto` or a whole number of cores. The next
        preparation plans with it; one running keeps its plan.
        """
        try:
            CpuBudgetStore(self.workspace_session.workspace / "runtime").write(
                value, chosen_by=chosen_by, chosen_at=self.dispatcher.clock()
            )
        except ValueError as error:
            return {
                "status": "REFUSED",
                **located_failure(error, "execution.cpu_budget_invalid"),
                "next_action": "SET_AUTO_OR_A_WHOLE_NUMBER_OF_CORES",
            }
        return self.cpu_budget()

    def set_task_places(
        self,
        value: object,
        *,
        chosen_by: Literal["HUMAN", "EXTERNAL_AUTOMATION"],
        field: Literal["tasks_waiting", "tasks_running"] = "tasks_waiting",
    ) -> dict[str, object]:
        """Set how many Tasks may wait, or run at once: `auto` or a whole number.

        The next admission or start counts with it; the Tasks already waiting or running keep
        their places.
        """
        try:
            write_queue_setting(
                self.workspace_session.workspace / "runtime",
                value,
                chosen_by=chosen_by,
                chosen_at=self.dispatcher.clock(),
                field=field,
            )
        except ValueError as error:
            return {
                "status": "REFUSED",
                **located_failure(error, f"task_control.{field}_invalid"),
                "next_action": "SET_AUTO_OR_A_WHOLE_NUMBER_OF_TASKS",
            }
        if field == "tasks_running":
            self.dispatcher.start()
            self.dispatcher.drive_waiting()
        return self.cpu_budget()

    def _model_operation(
        self, request: PortfolioResearchOperationRequest, caller: OperationCaller
    ) -> dict[str, object]:
        """The Alpha models this workspace admits beyond the installed ones (EX).

        Anyone reads the review packets; a person activates or deactivates a model, as a
        person sets network access.
        """

        # Only this operation needs model extensions.
        from ..research_authoring.model_extensions import (  # lazy: on use
            ModelExtensions,
        )

        models = ModelExtensions(
            self.workspace_session.workspace,
            self.dispatcher.clock,
            contracts=self.model_contracts,
        )
        try:
            if request.operation == "MODEL_EXTENSIONS":
                return models.review()
            if caller != "HUMAN":
                return refused("model_extension.human_confirmation_required")
            assert request.model_id is not None
            if request.operation == "MODEL_ACTIVATE":
                return models.activate(request.model_id)
            return models.deactivate(request.model_id)
        except (ValueError, OSError) as error:
            failure = located_failure(error, "model_extension.refused")
            return {
                "status": "REFUSED",
                **failure,
                **explain(str(failure["failure_code"])),
            }

    def _feature_extension_operation(
        self, request: PortfolioResearchOperationRequest, caller: OperationCaller
    ) -> dict[str, object]:
        """The formula factors this workspace's daily catalog admits (EX).

        Anyone reads a review packet; a person activates or deactivates a factor, as a person
        activates a model.
        """
        from ..research_authoring.feature_extensions import (  # lazy: numpy, for an extension only
            FeatureExtensions,
        )

        features = FeatureExtensions(
            self.workspace_session.workspace,
            self.dispatcher.clock,
            trials=self.trials,
            goals=self.goals.store,
            rebind=self._rebind_feature_catalog,
        )
        try:
            if request.operation == "FEATURE_EXTENSIONS":
                return features.listing(page=request.extensions_page)
            assert request.feature_factor_id is not None
            if request.operation == "FEATURE_REVIEW":
                assert request.feature_plan_hash is not None
                return features.review(request.feature_plan_hash, request.feature_factor_id)
            if caller != "HUMAN":
                return refused("feature_extension.human_confirmation_required")
            if request.operation == "FEATURE_ACTIVATE":
                assert request.feature_plan_hash is not None
                return features.activate(request.feature_plan_hash, request.feature_factor_id)
            return features.deactivate(request.feature_factor_id)
        except (ValueError, OSError) as error:
            failure = located_failure(error, "feature_extension.refused")
            return {
                "status": "REFUSED",
                **failure,
                **explain(str(failure["failure_code"])),
            }

    def _rebind_feature_catalog(self) -> None:
        """The workspace's data update binds the catalog its activations make (EX).

        The next update finds its active Panel under another catalog the workspace made and
        rebuilds it under this one; a workspace with no data update has nothing to rebind.
        """

        workspace = self.workspace_session.workspace
        from ..maintenance.data_update import (  # lazy: Feature catalog changed
            installed_data_update_binding,
        )

        binding = installed_data_update_binding(workspace)
        _, updated = update_research_workspace_manifest(
            workspace,
            lambda current: (
                current
                if current.data_update is None or current.data_update == binding
                else current.with_bindings(data_update=binding)
            ),
            gate=self.workspace_session.mutation_gate,
        )
        self._hold(updated)

    def _selector_refusal(
        self, code: str, request: PortfolioResearchOperationRequest
    ) -> dict[str, object] | None:
        """Word a book-selector refusal with its corrected fields or published receipt."""
        base, _sep, subject = code.partition(":")
        if base == "product_host.evidence_review_experiment_selector_invalid" and subject:
            return refused(code, book=_request_fields(request, *subject.split(",")))
        if base == "product_host.evidence_review_study_selector_not_a_study":
            receipt = request.experiment_receipt_hash
            book: dict[str, str] | None = None
            if receipt is not None and self.review is not None:
                from ....oversight.chief_risk_officer.decision import (  # lazy: receipt selector
                    book_evidence,
                )

                try:
                    self.review.resolve_book(book_evidence.BookSelector(result_hash=receipt))
                except (ValueError, KeyError):
                    book = None
                else:
                    study = ("experiment_task_id", "experiment_receipt_hash", "portfolio_session")
                    book = {**_request_fields(request, *study), "result_hash": receipt}
            return refused(code, book=book, task_id=str(request.experiment_task_id), kind=subject)
        if base in SELECTOR_CODES:
            if base == "product_host.evidence_review_update_selector_invalid" and (
                request.update_task_id is not None
            ):
                return refused(code, task_id=str(request.update_task_id))
            return refused(code)
        return None

    def _backup_operation(
        self, request: PortfolioResearchOperationRequest, *, make: bool = True
    ) -> dict[str, object]:
        """Back up the held state outside the workspace, or read what is kept.

        `WORKSPACE_BACKUPS` reads the root and the kept generations and makes none, so the
        Storage page can show them before a person chooses "back up now". It waits for no backup
        that is being written: it names it.
        """

        # Backup readers need the backup store, which is unnecessary for Host startup.
        from ..storage.backup import (  # lazy: on use
            GENERATIONS_KEPT,
            WorkspaceBackupError,
            WorkspaceBackups,
            backup_answer,
            keep_machine_backups,
        )

        workspace = self.workspace_session.workspace
        with self._backup_lock if make else nullcontext():
            try:
                backups = WorkspaceBackups(
                    workspace,
                    workspace_id=read_research_workspace_manifest(workspace).workspace_id,
                    clock=self.dispatcher.clock,
                )
                generation = (
                    backups.create(
                        reason="REQUEST",
                        generations_kept=request.backup_generations_kept or GENERATIONS_KEPT,
                    )
                    if make
                    else None
                )
                if make:  # the machine's backups are held to their bound too, where a person sees
                    keep_machine_backups(backups)
            except (WorkspaceBackupError, ResearchWorkspaceError, DataError, OSError) as error:
                return {"status": "REFUSED", **located_failure(error, "workspace_backup.refused")}
            return backup_answer(backups, generation)

    def _host_stop(self) -> dict[str, object]:
        """Ask the serving process owner to stop, or name its absence."""
        if (stop := self.stop_host) is None:
            return refused("local_web.host_stop_unavailable", for_stop=True)
        return stop()

    def _client_operation(
        self, request: PortfolioResearchOperationRequest, *, caller: OperationCaller
    ) -> dict[str, object] | None:
        """Answer client, activity and capacity operations; otherwise None (OP1)."""

        operation = request.operation
        if operation in {"WORKSPACE_SHOW", "OPERATION_LIST"}:
            return self.client_session(request, caller=caller)
        answered = {"CPU_BUDGET_SHOW": self.cpu_budget, "HOST_STOP": self._host_stop}
        if (answer := answered.get(operation)) is not None:
            return answer()
        if operation == "USAGE_READING":
            return usage_reading_answer(self.workspace_session.workspace)
        if operation == "USAGE_READING_SET":
            # The person's privacy choice: an Agent sets it only on the person's relayed yes.
            if caller != "HUMAN":
                return refused("native_bridge.usage_reading_human_only")
            assert request.usage_reading_enabled is not None
            return set_usage_reading(
                self.workspace_session.workspace, enabled=request.usage_reading_enabled
            )
        if operation in {"ANALYST_READS", "ANALYST_READS_SET"}:
            from . import evidence_review_bundles  # lazy: analyst read settings

            if operation == "ANALYST_READS":
                from .roads import ROAD_STEP  # lazy: the Host's prepared review

                provenance = REQUEST_PROVENANCE.get()
                goal = (
                    self.goals.attributed_goal(provenance)
                    if request.analyst_reads_bundles is not None or request.bundle_directory
                    else None
                )
                first_use = (
                    goal if goal is not None and is_first_use(goal.declaration.kind) else None
                )
                step = ROAD_STEP.get()
                owned_road = (
                    first_use
                    and step
                    and first_use_review_road(self.goals.store.attributed(first_use.goal_id))
                    == step.road_id
                )
                reading = evidence_review_bundles.analyst_reads_answer(
                    self.workspace_session.workspace,
                    request.analyst_reads_bundles,
                    bundle_bytes=request.analyst_reads_bytes,
                    bundle_directory=request.bundle_directory,
                    first_use=str(first_use.goal_id) if first_use and owned_road else None,
                    require_choice=first_use is not None,
                )
                if goal and reading.get("person_questions"):
                    reading["attributed_goal_id"] = str(goal.goal_id)
                if (
                    request.analyst_reads_bundles is None
                    and request.bundle_directory is not None
                    and provenance
                    and provenance.session
                ):
                    scope = f"bundles:{bundle_slot(request.bundle_directory)}"
                    pending = self.goals.store.decisions.pending_question(
                        question_key(
                            ANALYST_READS_QUESTION,
                            str(goal.goal_id) if goal else "",
                            provenance.session,
                            road=scope,
                        ),
                        operation,
                    )
                    workspace = self.workspace_session.workspace
                    if pending is not None and not (
                        evidence_review_bundles.analyst_question_covered(workspace, pending[1])
                    ):  # a queued offer the person's standing answer now covers asks nothing
                        qid, question = pending
                        reading["pending_analyst_reads"] = (
                            evidence_review_bundles.analyst_reads_offer(
                                {**question, "question_id": qid}, on_the_page=self.page_open()
                            )
                        )
                return reading
            # The person's answer, relayed: an Agent sets it only with their words.
            if caller != "HUMAN":
                return refused("evidence_review.analyst_reads_human_only")
            assert request.analyst_reads_mode and request.analyst_reads_bundles
            provenance = REQUEST_PROVENANCE.get()
            relayed = provenance is not None and provenance.relayed
            return evidence_review_bundles.set_analyst_reads(
                self.workspace_session.workspace,
                mode=request.analyst_reads_mode,
                bundles=request.analyst_reads_bundles,
                relayed_by=f"{provenance.vendor}:{provenance.session}"
                if relayed and provenance
                else None,
                issued=provenance.analyst_read_limit if provenance else None,
            )
        if operation == "SESSION_USAGE_READ":
            # Optional reading: a missing reader or a failed read never refuses research.
            if self.read_native_usage is None:
                return {"status": "UNAVAILABLE", "reason": "native_bridge.lead_usage_read_failed"}
            return self.read_native_usage()
        if operation in {"WORKSPACE_BACKUP", "WORKSPACE_BACKUPS"}:
            return self._backup_operation(request, make=operation == "WORKSPACE_BACKUP")
        if operation == "CPU_BUDGET_SET":
            chosen_by: Literal["HUMAN", "EXTERNAL_AUTOMATION"] = (
                "HUMAN" if caller == "HUMAN" else "EXTERNAL_AUTOMATION"
            )
            # One setting a request: the budget, or the Tasks that wait or run at once.
            given = [request.cpu_budget, request.tasks_waiting, request.tasks_running]
            if sum(value is not None for value in given) != 1:
                return refused("execution.cpu_budget_invalid")
            if request.tasks_waiting is not None:
                return self.set_task_places(request.tasks_waiting, chosen_by=chosen_by)
            if request.tasks_running is not None:
                return self.set_task_places(
                    request.tasks_running, chosen_by=chosen_by, field="tasks_running"
                )
            return self.set_cpu_budget(request.cpu_budget, chosen_by=chosen_by)
        if operation == "WAKE_REGISTER":
            # The Task's journal holds the wake after the client's turn ends.
            assert request.task_id is not None
            assert request.wake_thread is not None and request.wake_read is not None
            try:
                vendor = wake_vendor(REQUEST_PROVENANCE.get(), request.wake_thread)
            except ValueError:
                return refused("local_client.codex_queue_unavailable")
            return register_wake(
                self.workspace_session.task_control_registry,
                (request.task_id, request.wake_thread, request.wake_read),
                observed_at=self.dispatcher.clock(),
                observer=self.observer,
                codex_path=request.wake_codex_path,
                vendor=vendor,
                awaited_request=request.awaited_request,
            )
        if operation not in {"ACTIVITY_LIST", "ACTIVITY_RECENT", "EVENT_DECLARE"}:
            return None
        observer = self.observer
        if observer is None:
            return refused("activity.storage_unavailable")
        if operation == "EVENT_DECLARE":
            return self.declare_event(observer, request.event)
        try:
            if operation == "ACTIVITY_RECENT":
                return observer.recent(limit=20 if request.limit is None else request.limit)
            read = ActivityReadQuery.from_request(request.after, request.limit, request.watch or ())
            return observer.read(read)
        except TaskQueueHeadAuthorityError as error:
            return self.task_queue_authority_refusal(error)
        except ValueError as error:
            return refused(public_failure(error, "activity.read_refused"))

    def client_session(
        self, request: PortfolioResearchOperationRequest, *, caller: OperationCaller
    ) -> dict[str, object]:
        """Read the workspace, all operations or one operation's form."""
        from . import committee  # lazy: this operation reads the committee

        if request.operation == "OPERATION_LIST":
            contracts: dict[str, dict[str, object]] = {}
            selected = request.schema_operation
            for operation in (selected,) if selected else OPERATIONS:
                required, allowed = PortfolioResearchOperationRequest.field_contract(
                    cast(PortfolioResearchOperation, operation)
                )
                contracts[operation] = {"required": sorted(required), "allowed": sorted(allowed)}
                if operation in PERSON_ONLY:
                    contracts[operation]["person_only"] = True
            if selected:
                return {
                    "operation_fields": contracts,
                    "operation_schema": {
                        **operation_schema(
                            request_document_schema(allowed),
                            ["operation", *sorted(allowed)],
                            operation=selected,
                            required=required,
                        ),
                        "type": "object",
                        "additionalProperties": False,
                        "required": ["operation", *sorted(required)],
                    },
                }
            schema = full_request_document().model_json_schema()
        body = self.session_projection(
            session_token="",
            include_context=request.operation == "WORKSPACE_SHOW",
            caller=caller,
        )
        body.pop("session_token", None)
        body["caller"] = caller
        body["permission_notes"] = [
            "Contracts describe requests, not grants; inspect owner readiness before work.",
            (
                "Data decisions accept an exact local Human grant for EXTERNAL_AUTOMATION; "
                "other Human confirmations take the person's own yes."
            ),
            "External automation cannot change background update settings.",
            (
                "Each operation marked person_only is the person's decision: ask them in one "
                "line and, on a clear yes, send it with their words; without them it is refused."
            ),
            (
                "Each operation marked first_use is the person's too, and the agent running the "
                "workspace's first-use goal, opened from the person's sentence, completes it for "
                "the person while that goal is open and within its hours."
            ),
        ]
        if request.operation == "WORKSPACE_SHOW":
            # By its flow's name: which one is worth more is the reader's to say.
            body["intents"] = sorted(self._intents(), key=lambda way: str(way.get("flow", "")))
            body["committee_daily"] = committee.daily_answer(self.workspace_session.workspace)
            context = cast(dict[str, Any], body.get("research_context") or {})
            if (context.get("preparation") or {}).get("status") == "INITIALIZATION_REQUIRED":
                body["without_a_list"] = without_a_list(self.workspace_session.workspace)
            return body
        body.update(operation_schema=schema, operation_fields=contracts)
        if request.strategy_package_id is not None:
            body["package_controls"] = self._execute(
                PortfolioResearchOperationRequest(
                    operation="CONTROLS", strategy_package_id=request.strategy_package_id
                ),
                caller=caller,
                agent_execution=None,
            )
        return body

    def declare_event(
        self,
        observer: OperationObserver,
        event: dict[str, Any] | None,
        *,
        accepted_receipt: GoalAcceptedAnswerReceipt | None = None,
    ) -> dict[str, object]:
        """Record one event a client declares about its own work (`event declare`).

        Team's record and the goal's timeline are one record (GR2, OP13): the event keeps
        the goal its session holds, and an admitted one joins that goal's record.
        """
        from . import committee  # lazy: this operation reads the committee

        try:
            document = ExternalActivityEventDocument.model_validate(event)
        except ValidationError as error:
            return {
                "status": "REFUSED",
                **located_failure(error, "activity.event_invalid"),
                "next_action": "READ_ACTIVITY_EVENT_CONTRACT",
            }
        if document.subject.get("input_channel") in committee.CHANNELS:
            # Only the committee's own floor files on its channel (`_file_floor`).
            return refused("activity.event_channel_reserved")
        with self.workspace_session.mutation_gate.hold(), self.goals.store.deciding():
            return self._file_declared_event(observer, document, accepted_receipt=accepted_receipt)

    def file_usage(
        self,
        documents: Sequence[dict[str, Any]],
        provenance: RequestProvenance | None,
        *,
        stands: Callable[[], bool],
    ) -> list[dict[str, object]]:
        """File a Session's readings of its usage as one unit, under the goal `provenance` names:
        the writer is held once for them, and whether their Session's binding and goal are still
        those they were read under is asked once (`stands`)."""
        observer = self.observer
        if observer is None:
            return [refused("activity.storage_unavailable")] * len(documents)
        # In one unit, no goal taken meanwhile changes what an event falls to.
        with self.workspace_session.mutation_gate.hold(), self.goals.store.deciding():
            if not stands():
                return [refused("native_bridge.event_scope_invalid")] * len(documents)
            token = REQUEST_PROVENANCE.set(provenance)
            try:
                return [self.declare_event(observer, document) for document in documents]
            finally:
                REQUEST_PROVENANCE.reset(token)

    def _file_declared_event(
        self,
        observer: OperationObserver,
        document: ExternalActivityEventDocument,
        *,
        accepted_receipt: GoalAcceptedAnswerReceipt | None,
    ) -> dict[str, object]:
        """File and attribute one admitted event while the existing owner locks are held."""
        try:
            filed, goal, session = self.goals.file_event(
                document, REQUEST_PROVENANCE.get(), accepted_receipt=accepted_receipt
            )
        except ValueError as error:
            return {
                "status": "REFUSED",
                "failure_code": safe_failure_code(str(error)) or "goal.event_not_filed",
                "next_action": "NAME_AN_OPEN_GOAL_OR_NONE",
            }
        answer = observer.admit_external_event(filed)
        if goal is None or answer.get("status") not in {"APPENDED", "REUSED_EXACT"}:
            return answer
        if answer["status"] == "REUSED_EXACT":
            original = next(
                (
                    entry
                    for entry in self.goals.store.attributed(goal.goal_id)
                    if entry.get("observation_id") == answer["observation_id"]
                ),
                None,
            )
            if original is not None:
                return {**answer, "goal_id": str(goal.goal_id)}
        # The ledger can have appended before a failed Goal attribution. A verified
        # exact retry repairs that missing projection once, without another event.
        return {
            **answer,
            **self.goals.record_event(goal, filed, str(answer["observation_id"]), session),
        }

    def _evidence_storage_binding(self) -> EvidenceStorageBinding | None:
        """The evidence store's roots and its owner's own evict/rebuild, for storage.

        The roots follow the Host's composition of the evidence runtime; the
        index owner's actions are bound only when a runtime is admitted, so
        without one the bytes are still accounted and nothing is released.
        """

        adapter = None if self.review is None else self.review.evidence_task_adapter
        if adapter is None:
            workspace = self.workspace_session.workspace
            knowledge_root = workspace / "runtime" / "evidence-knowledge"
            artifact_root = workspace / "runtime" / "artifacts" / "alternative-evidence"
            if not knowledge_root.is_dir() and not artifact_root.is_dir():
                return None
            return EvidenceStorageBinding(
                knowledge_root=knowledge_root, artifact_root=artifact_root
            )
        runtime = adapter.runtime
        return EvidenceStorageBinding(
            knowledge_root=runtime.retrieval.workspace.root, artifact_root=runtime.artifacts.root
        )
