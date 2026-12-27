"""The years behind a first use on the Nasdaq-100: their prices come in by themselves, and then the
example it began with is judged.

A first use reads one year. While the person reads their first portfolio one Task reads the older
prices of the list's members, a company at a time, under the permission that first use has: prices
alone, for its own hours. It gives its place up to whatever else waits, and goes on at the Host's
next idle moment, after a restart or once the source answers again, from the company it stood at.
The person's word against the network or a stop of the Task ends it.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, timedelta
from functools import partial
from threading import Lock
from typing import TYPE_CHECKING, Any, Final, Protocol
from uuid import UUID

from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.domain_contracts.environment import offline
from alphalattice.control.product_host.composition import strategy_documents
from alphalattice.control.product_host.composition.strategy_documents import CATEGORY
from alphalattice.control.product_host.composition.strategy_judge_task import example_has_years
from alphalattice.control.product_host.composition.task_kinds import (
    STRATEGY_JUDGE_TASK_KIND,
    YEARS_BEHIND_TASK_KIND,
)
from alphalattice.control.product_host.maintenance.signals import (
    MaintenanceBackgroundHost,
    MaintenanceWakeController,
)
from alphalattice.control.task_control.contracts import (
    ResearchGoal,
    ResearchPlan,
    TaskEvidence,
    TaskInputEnvelope,
    TaskLifecycle,
    TaskRecord,
    TaskReplan,
    WorkItemDefinition,
)
from alphalattice.control.task_control.runner import StageDisposition, StageExecutionResult
from alphalattice.control.task_control.strategy_authoring import example
from alphalattice.control.workspace_runtime.content_store import full_content_proof
from alphalattice.control.workspace_runtime.network_access import persons_setting
from alphalattice.foundation.data_layer.history_file_results import file_result, newest_try
from alphalattice.foundation.data_layer.history_file_tries import ledger
from alphalattice.foundation.feature_engine.runtime.dated_days import (
    MEMBERS_KNOWN,
    REFERENCE_NOT_IN,
)
from alphalattice.foundation.feature_engine.runtime.strategy_days import (
    closed_sessions,
    sessions_held,
    workspace_manifest,
)
from alphalattice.foundation.market_data_ops.runtime.filing_prices import FilingPrices
from alphalattice.foundation.market_data_ops.sources.filings import (
    NASDAQ_100_LIST,
    shipped_fund_filings,
)
from alphalattice.foundation.market_data_ops.sources.providers import ProviderFetchError
from alphalattice.foundation.market_data_ops.storage import world_reads
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
from alphalattice.foundation.market_data_ops.storage.filing_lists import FilingLists
from alphalattice.interface.local_application.dispatcher import CommandAdmission
from alphalattice.interface.local_application.failure_codes import public_failure
from alphalattice.interface.local_application.goals import FIRST_USE_HOURS, NASDAQ_100
from alphalattice.investment.portfolio_strategy_lab.application.dated_trial import YEARS_NOT_IN
from alphalattice.kernel.execution import ExecutionStopped, stop_reason
from alphalattice.kernel.identity import canonical_json, identity_blake3, tagged_blake3

if TYPE_CHECKING:
    from alphalattice.control.task_control.contracts import (
        TaskExecution,
        TaskExecutionCompatibility,
    )
    from alphalattice.foundation.market_data_ops.sources.providers import (
        HistoricalHydrationProvider,
        HydrationEvidence,
    )
    from alphalattice.interface.local_application.dispatcher import LocalBackgroundDispatcher
    from alphalattice.kernel.execution import Timers

    from .application_session import WorkspaceApplicationSession
    from .goals import GoalApplication
    from .research_workspace import ResearchWorkspaceManifest
    from .strategy_judge_task import StrategyJudgeCommand

_STAGE: Final = "prices"
_VERIFIER: Final = f"{YEARS_BEHIND_TASK_KIND}.{_STAGE}"
_WORKFLOW_ID = tagged_blake3(identity_blake3(canonical_json([_STAGE]).encode()))
_VERIFIER_ID = tagged_blake3(identity_blake3(canonical_json([_VERIFIER]).encode()))
_REFERENCE: Final = "SPY"
_BEFORE: Final = timedelta(days=400)
"""How far before the first known members the market reference is read: the year they rank by."""
GAVE_WAY: Final = "years_behind.gave_way"
NOT_PERMITTED: Final = "years_behind.not_permitted"
UNSETTLED: Final = "years_behind.split_not_settled"
_AGAIN: Final = timedelta(minutes=15)
"""How long a source that did not answer, or a split its daily has not settled, is left alone."""


def paused(task: TaskRecord) -> bool:
    """Whether the Task waits to be taken up again: it made way, the source did not answer, or
    its permission had ended; any other stop is its end."""
    code = str(task.failure_code)
    waits = code in (GAVE_WAY, NOT_PERMITTED, UNSETTLED, REFERENCE_NOT_IN) or code.startswith(
        "data."
    )
    return task.lifecycle is TaskLifecycle.BLOCKED and waits


class _Host(Protocol):
    @property
    def workspace_session(self) -> WorkspaceApplicationSession: ...
    @property
    def dispatcher(self) -> LocalBackgroundDispatcher: ...
    @property
    def goals(self) -> GoalApplication: ...
    @property
    def judge_task(self) -> StrategyJudgeCommand: ...
    @property
    def current_manifest(self) -> ResearchWorkspaceManifest: ...
    @property
    def market_source(self) -> HistoricalHydrationProvider: ...


class _Paused(Exception):
    """The next company is not asked for now, for the `reason` named."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class _Asked:
    """The workspace's market source, asked for one company more only while `against` names
    nothing."""

    def __init__(
        self, source: HistoricalHydrationProvider, against: Callable[[], str | None]
    ) -> None:
        self.name, self._source, self._against = source.name, source, against

    def fetch_hydration(
        self, *, listing_id: str, provider_symbol: str, start: date, end: date
    ) -> HydrationEvidence:
        if reason := self._against():
            raise _Paused(reason)
        return self._source.fetch_hydration(
            listing_id=listing_id, provider_symbol=provider_symbol, start=start, end=end
        )


class YearsBehindCommand:
    """Read the older prices of the Nasdaq-100's members on a Task worker."""

    command_kind = task_kind = YEARS_BEHIND_TASK_KIND
    replans = (TaskReplan(task_kind=YEARS_BEHIND_TASK_KIND, admitting="RECOVER"),)

    def __init__(self, host: _Host) -> None:
        """Bind the Host whose workspace, permission and market source the Task reads."""
        self.host, self.session = host, host.workspace_session
        self.clock = host.dispatcher.clock

    def admit(self) -> CommandAdmission:
        """Admit the workspace's Task of the years behind, or take up the one that waits. One
        that has ended well is followed by another, for what a split has moved since."""
        registry = self.session.task_control_registry
        found = self.task()
        if found is not None and found.lifecycle is not TaskLifecycle.SUCCEEDED:
            if not paused(found):
                return CommandAdmission(found.task_id, found.lifecycle.value, joined=True)
            owed = registry.mark_recovery_required(
                task_id=found.task_id,
                failure_code=str(found.failure_code),
                observed_at=self.clock(),
                allow_blocked=True,
                expected_task_hash=found.record_hash,
            )
            return CommandAdmission.reopened(found, owed)
        envelope = TaskInputEnvelope.create(
            task_kind=YEARS_BEHIND_TASK_KIND,
            input_schema_id="years-behind",
            payload={"list": NASDAQ_100_LIST, "from": MEMBERS_KNOWN.isoformat()},
        )
        goal = ResearchGoal.create(
            goal_kind="READ_THE_YEARS_BEHIND",
            input_hash=envelope.input_hash,
            deliverable_kind="DatedMemberPrices",
            summary="Read the older prices of the Nasdaq-100's members of each date.",
        )
        plan = ResearchPlan.create(
            goal_hash=goal.goal_hash,
            workflow_definition_hash=_WORKFLOW_ID,
            verifier_catalog_hash=_VERIFIER_ID,
            work_items=(
                WorkItemDefinition.create(
                    stage_id=_STAGE, dependency_ids=(), verifier_id=_VERIFIER
                ),
            ),
        )
        record = registry.admit(
            input_envelope=envelope, goal=goal, plan=plan, observed_at=self.clock()
        ).record
        return CommandAdmission(task_id=record.task_id, lifecycle=record.lifecycle.value)

    def task(self) -> TaskRecord | None:
        """The workspace's newest Task of the years behind, once one was admitted."""
        registry = self.session.task_control_registry
        if not registry.has_tasks(YEARS_BEHIND_TASK_KIND):
            return None
        return [t for t in registry.tasks() if t.task_kind == YEARS_BEHIND_TASK_KIND][-1]

    def execute(self, task_id: UUID, *, expected_task_hash: str | None = None) -> None:
        """Dispatch or take up the Task through the workspace's runner."""
        task = self.session.task_control_registry.task(task_id)
        self.session.execute_admitted(task, self, self.clock, expected_task_hash)

    def compatibility(self, task: TaskRecord) -> TaskExecutionCompatibility:
        """Bind the Task to the one thing it does."""
        return self.session.workflow_compatibility(
            task, contract=_VERIFIER_ID, workflow=_WORKFLOW_ID
        )

    def execute_stage(
        self, *, task: TaskRecord, execution: TaskExecution, work_item: WorkItemDefinition
    ) -> StageExecutionResult:
        """Read company after company; what was read stays, whatever stops it. A pause ends the
        run, since a deferred Task would hold its place against the very work it makes way for."""
        try:
            covered = self._read()
        except _Paused as pause:
            return StageExecutionResult(StageDisposition.BLOCKED, failure_code=pause.reason)
        except ProviderFetchError as error:
            return StageExecutionResult(StageDisposition.BLOCKED, failure_code=error.code)
        except (DataError, OSError, ValueError) as error:
            code = public_failure(error, "years_behind.stopped")
            return StageExecutionResult(StageDisposition.BLOCKED, failure_code=code)
        digest = strategy_documents.publish(self.session.workspace, covered)
        return StageExecutionResult(
            StageDisposition.READY,
            evidence=(
                TaskEvidence(
                    evidence_kind=_VERIFIER,
                    reference=f"playpen://{CATEGORY}/{digest}",
                    content_hash=digest,
                ),
            ),
        )

    def _read(self) -> dict[str, Any]:
        workspace, now = self.session.workspace, self.clock()
        store = MarketDataRepository(workspace)
        lists = FilingLists(store.path)
        for filing in shipped_fund_filings(NASDAQ_100_LIST):
            lists.admit(NASDAQ_100_LIST, filing)
        manifest = workspace_manifest(store)
        begins, through = sessions_held(workspace)
        served = closed_sessions(through, now.date(), known_us=world_reads.cutoff(now))[-1]
        source = _Asked(self.host.market_source, self._against)
        prices = FilingPrices(store.path, manifest, source, still=self._still)
        reference = prices.acquire_reference(
            _REFERENCE, NASDAQ_100_LIST, MEMBERS_KNOWN - _BEFORE, begins, observed_at=now
        )
        covered = prices.acquire(
            NASDAQ_100_LIST, MEMBERS_KNOWN, through, provider_through=served, observed_at=now
        )
        if reference is None:
            raise _Paused(REFERENCE_NOT_IN)
        if covered["owed"]:  # a split its source does not tell yet
            raise _Paused(UNSETTLED)
        return covered

    def _against(self) -> str | None:
        """Why the next company is not asked for now, if anything is against it."""
        if not self.permitted():
            return NOT_PERMITTED
        return GAVE_WAY if self.others_wait() else None

    def _still(self) -> None:
        """Keep nothing more once the Task was stopped or its permission has ended."""
        if reason := stop_reason():
            raise ExecutionStopped(reason)
        if not self.permitted():
            raise _Paused(NOT_PERMITTED)

    def others_wait(self) -> bool:
        """Whether other work stands in the queue."""
        return bool(self.session.task_control_registry.turn_stamp()[-1])

    def permitted(self) -> bool:
        """Whether its prices may be asked for: under the person's own yes to the network, else in
        the first use's own hours. Their word against the network stands over both."""
        now = self.clock()
        if offline():
            return False
        if (own := persons_setting(self.session.workspace, now)) is not None:
            return own[0]
        first = self.host.goals.store.first_use()
        return (
            first is not None
            and first.state != "ABANDONED"
            and now < first.intent_registered_at + timedelta(hours=FIRST_USE_HOURS)
        )

    def verify_stage(
        self, *, evidence: tuple[TaskEvidence, ...], **_stage: object
    ) -> tuple[TaskEvidence, ...]:
        """Read back what the years came to before the Task names it."""
        (item,) = evidence
        with full_content_proof():
            strategy_documents.read(self.session.workspace, item.content_hash)
        return evidence


class YearsBehind:
    """Takes the years behind a first use on, and the example's judgement after them, whenever
    the Host has nothing else to do."""

    replans = YearsBehindCommand.replans

    def __init__(self, host: _Host, timers: Timers) -> None:
        """Bind the Host; nothing is read before its first idle moment."""
        self._host, self.command = host, YearsBehindCommand(host)
        self._starting = Lock()
        self._wake = MaintenanceWakeController()
        self._worker = MaintenanceBackgroundHost(
            wake=self._wake,
            run_once=partial(host.dispatcher.admit_idle, self._go_on),
            clock=host.dispatcher.clock,
            timers=timers,
            name="years-behind",
        )
        self._begun = self._ended = False

    def idle(self) -> None:
        """Go on now, unless a source that did not answer is being left alone: the Host is idle,
        or has just started."""
        with self._starting:
            if self._ended:
                return
            if not self._begun:
                self._worker.start()
                self._begun = True
        self._wake.arm_if_disarmed(self._host.dispatcher.clock())

    def close(self, timeout: float | None) -> bool:
        """Stop; whether the worker has ended within `timeout`."""
        with self._starting:
            self._begun = self._ended = True  # none starts once the Host stops
        return self._worker.close(timeout=timeout)

    def keeps_host(self) -> bool:
        """Whether the Host stays up for it: unfinished, and still permitted."""
        task = self.command.task()
        return (
            task is not None
            and (paused(task) or task.lifecycle is TaskLifecycle.RECOVERY_REQUIRED)
            and self.command.permitted()
        )

    def _go_on(self) -> None:
        self._wake.set_next_due(None)
        task = self.command.task()
        if task is None:
            if self._begins():
                self._host.dispatcher.submit(self.command)
        elif paused(task):
            self._take_up(task)
        elif task.lifecycle is TaskLifecycle.SUCCEEDED:
            self._ended = self._judged(task)
        elif task.lifecycle in (TaskLifecycle.CANCELLED, TaskLifecycle.BLOCKED):
            self._ended = True

    def _take_up(self, task: TaskRecord) -> None:
        """Go on with the Task at once where it gave way, and where a source is left alone, then."""
        if not self.command.permitted() or self.command.others_wait():
            return  # a yes and a waiting Task each end in an idle moment; a Task taken up again
            # goes before the queue
        now = self._host.dispatcher.clock()
        due = now if task.failure_code in (GAVE_WAY, NOT_PERMITTED) else task.updated_at + _AGAIN
        if due > now:
            self._wake.set_next_due(due)
        else:
            self._host.dispatcher.submit(self.command)

    def _begins(self) -> bool:
        """Whether a first use on the Nasdaq-100 has its first portfolio, and years to be judged.
        Without a permission its Task begins too, and says that it waits for one."""
        session, first = self._host.workspace_session, self._host.goals.store.first_use()
        return (
            first is not None
            and first.declaration.first_use_list == NASDAQ_100
            and bool(self._host.current_manifest.decision_updates)
            and example_has_years(session.workspace)
        )

    def _judged(self, read: TaskRecord) -> bool:
        """Whether the example has its judgement on the years `read`, which is asked for here. One
        that found a company moved by a split since sends the years back to be read, and is asked
        for again after them; any other that stopped says why, and is the person's to ask for."""
        log, held = ledger()
        file = example()
        trial = newest_try(log, held, file.hash)
        if trial is None or file_result(log, trial) is not None:
            return True
        tasks = self._host.workspace_session.task_control_registry.tasks()  # as they were admitted
        judges = [
            (place, task)
            for place, task in enumerate(tasks)
            if task.task_kind == STRATEGY_JUDGE_TASK_KIND and task.input.payload["trial"] == trial
        ]
        place, judge = judges[-1] if judges else (-1, None)
        if judge is not None and judge.failure_code not in (YEARS_NOT_IN, REFERENCE_NOT_IN):
            return judge.lifecycle in (TaskLifecycle.BLOCKED, TaskLifecycle.CANCELLED)
        if place > tasks.index(read):
            self._host.dispatcher.submit(self.command)
        else:
            self._host.dispatcher.submit(self._host.judge_task.for_try(trial, file))
        return False


__all__ = ["YearsBehind", "YearsBehindCommand"]
