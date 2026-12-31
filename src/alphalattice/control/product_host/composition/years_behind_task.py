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
from enum import StrEnum
from typing import TYPE_CHECKING, Any, Final, Protocol

from alphalattice.capabilities.domain_contracts.environment import offline
from alphalattice.control.data_platform.readiness import latest_settled_us_session
from alphalattice.control.product_host.composition.behind_task import (
    Behind,
    BehindCommand,
    BehindHost,
    Declared,
    Paused,
    replans,
)
from alphalattice.control.product_host.composition.first_use_road import first_use_again
from alphalattice.control.product_host.composition.strategy_judge_task import example_has_years
from alphalattice.control.product_host.composition.task_kinds import (
    STRATEGY_JUDGE_TASK_KIND,
    YEARS_BEHIND_TASK_KIND,
)
from alphalattice.control.task_control.contracts import (
    TaskInputEnvelope,
    TaskLifecycle,
    TaskRecord,
)
from alphalattice.control.task_control.strategy_authoring import example
from alphalattice.control.workspace_runtime.network_access import persons_setting
from alphalattice.foundation.data_layer.history_file_results import file_result, newest_try
from alphalattice.foundation.data_layer.history_file_tries import ledger
from alphalattice.foundation.feature_engine.producers.reference_data import SPY_REFERENCE_ID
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
from alphalattice.interface.local_application.cli_contract import (
    first_use_command,
    waits_for,
    worded,
)
from alphalattice.interface.local_application.goals import FIRST_USE_HOURS, NASDAQ_100

if TYPE_CHECKING:
    from alphalattice.foundation.market_data_ops.sources.providers import (
        HistoricalHydrationProvider,
        HydrationEvidence,
    )
    from alphalattice.kernel.execution import Timers

    from .goals import GoalApplication
    from .research_workspace import ResearchWorkspaceManifest
    from .strategy_judge_task import StrategyJudgeCommand

_REFERENCE: Final = SPY_REFERENCE_ID
_BEFORE: Final = timedelta(days=400)
"""How far before the first known members the market reference is read: the year they rank by."""
GAVE_WAY: Final = "years_behind.gave_way"
NOT_PERMITTED: Final = "years_behind.not_permitted"
UNSETTLED: Final = "years_behind.split_not_settled"
_GOES_ON: Final = frozenset(
    {
        TaskLifecycle.QUEUED,
        TaskLifecycle.RUNNING,
        TaskLifecycle.SUCCEEDED,
        TaskLifecycle.RECOVERY_REQUIRED,
    }
)
"""Where a Task brings the years in, has just brought them, or is taken up again."""


class Comes(StrEnum):
    """What brings the years behind into a workspace, as it stands."""

    READ = "read"
    """Its Task reads them, has just read them or is taken up again."""
    HELD = "held"
    """Its Task waits for the network the person has not allowed it."""
    BEGINS = "begins"
    """The Host begins that Task at its next idle moment, and says so where it lacks a yes."""
    FIRST_USE = "first_use"
    """A first use on the Nasdaq-100 is still to have its first portfolio."""
    NEVER = "never"
    """Nothing here: no such first use can come, or its Task was ended."""


_WAY_ON: Final = {
    Comes.READ: "WAIT_FOR_THAT_TASK_THEN_JUDGE_AGAIN",
    Comes.HELD: "READ_THE_NETWORK_ACCESS_THEN_JUDGE_AGAIN",
    Comes.BEGINS: "READ_THE_TASKS_THEN_JUDGE_AGAIN",
    Comes.FIRST_USE: "GO_ON_WITH_THE_FIRST_USE_THEN_JUDGE_AGAIN",
    Comes.NEVER: "TELL_THE_PERSON_WHAT_THIS_WORKSPACE_HOLDS",
}


class _Host(BehindHost, Protocol):
    @property
    def goals(self) -> GoalApplication: ...
    @property
    def judge_task(self) -> StrategyJudgeCommand: ...
    @property
    def current_manifest(self) -> ResearchWorkspaceManifest: ...
    @property
    def market_source(self) -> HistoricalHydrationProvider: ...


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
            raise Paused(reason)
        return self._source.fetch_hydration(
            listing_id=listing_id, provider_symbol=provider_symbol, start=start, end=end
        )


class YearsBehindCommand(BehindCommand[_Host]):
    """Read the older prices of the Nasdaq-100's members on a Task worker. One that has ended well
    is followed by another, for what a split has moved since."""

    command_kind = task_kind = YEARS_BEHIND_TASK_KIND
    replans = replans(YEARS_BEHIND_TASK_KIND)
    declared = Declared(
        schema="years-behind",
        stage="prices",
        goal="READ_THE_YEARS_BEHIND",
        deliverable="DatedMemberPrices",
        summary="Read the older prices of the Nasdaq-100's members of each date.",
        gave_way=GAVE_WAY,
        not_permitted=NOT_PERMITTED,
        stopped="years_behind.stopped",
    )

    def asked(self) -> TaskInputEnvelope:
        """The list, and the first day its members are known from."""
        return TaskInputEnvelope.create(
            task_kind=YEARS_BEHIND_TASK_KIND,
            input_schema_id=self.declared.schema,
            payload={"list": NASDAQ_100_LIST, "from": MEMBERS_KNOWN.isoformat()},
        )

    def paused(self, task: TaskRecord) -> bool:
        """Also where the source did not answer, the market reference is not in, or a split is not
        settled."""
        code = str(task.failure_code)
        own = task.lifecycle is TaskLifecycle.BLOCKED and (
            code in (UNSETTLED, REFERENCE_NOT_IN) or code.startswith("data.")
        )
        return own or super().paused(task)

    def followed(self, task: TaskRecord) -> bool:
        """Also one an error nobody foresaw left, once another session has closed since."""
        return super().followed(task) or (
            task.lifecycle is TaskLifecycle.RECOVERY_REQUIRED
            and latest_settled_us_session(task.updated_at) < latest_settled_us_session(self.clock())
        )

    def read(self) -> dict[str, Any]:
        """Read the list's reports as shipped, then each member's older prices."""
        try:
            return self._read()
        except ProviderFetchError as error:
            raise Paused(error.code) from error

    def _read(self) -> dict[str, Any]:
        workspace, now = self.session.workspace, self.clock()
        store = MarketDataRepository(workspace)
        lists = FilingLists(store.path)
        for filing in shipped_fund_filings(NASDAQ_100_LIST):
            lists.admit(NASDAQ_100_LIST, filing)
        manifest = workspace_manifest(store)
        begins, through = sessions_held(workspace)
        served = closed_sessions(through, now.date(), known_us=world_reads.cutoff(now))[-1]
        source = _Asked(self.host.market_source, self.against)
        prices = FilingPrices(store.path, manifest, source, still=self.still)
        reference = prices.acquire_reference(
            _REFERENCE, NASDAQ_100_LIST, MEMBERS_KNOWN - _BEFORE, begins, observed_at=now
        )
        covered = prices.acquire(
            NASDAQ_100_LIST, MEMBERS_KNOWN, through, provider_through=served, observed_at=now
        )
        if reference is None:
            raise Paused(REFERENCE_NOT_IN)
        if covered["owed"]:  # a split its source does not tell yet
            raise Paused(UNSETTLED)
        return covered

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


class YearsBehind(Behind[YearsBehindCommand]):
    """Takes the years behind a first use on, and the example's judgement after them, whenever
    the Host has nothing else to do."""

    replans = YearsBehindCommand.replans

    def __init__(self, host: _Host, timers: Timers) -> None:
        """Bind the Host; nothing is read before its first idle moment."""
        super().__init__(YearsBehindCommand(host), timers, name="years-behind")
        self._host = host

    def keeps_host(self) -> bool:
        """Whether the Host stays up for it: it waits to be taken up, and is still permitted. One
        an error left is another session's work, and no reason to stay up for."""
        task = self.command.task()
        return task is not None and self.command.paused(task) and self.command.permitted()

    def comes(self) -> Comes:
        """What brings the years in now: the one rule the Host begins by and a judgement that
        lacks them is told by."""
        task, goals = self.command.task(), self._host.goals
        if task is not None:
            waits = self.command.paused(task)
            if waits and not self.command.permitted():
                return Comes.HELD
            return Comes.READ if waits or task.lifecycle in _GOES_ON else Comes.NEVER
        first = goals.store.first_use()
        if first is None:  # none can be opened once the workspace was prepared without it
            return Comes.NEVER if goals.preparation_completed() else Comes.FIRST_USE
        if first.declaration.first_use_list != NASDAQ_100:
            return Comes.NEVER
        if self._host.current_manifest.decision_updates:
            workspace = self._host.workspace_session.workspace
            return Comes.BEGINS if example_has_years(workspace) else Comes.NEVER
        return Comes.FIRST_USE if first.state == "OPEN" else Comes.NEVER

    def way_on(self) -> dict[str, Any]:
        """What a judgement that stopped for want of these years is told: what brings them in
        (`comes`) with the call that goes on by it, and the same command after it; or that nothing
        will, from which day this workspace holds prices and where such a file can be judged."""
        comes, task = self.comes(), self.command.task()
        workspace = self._host.workspace_session.workspace
        first = self._host.goals.store.first_use()
        said: dict[str, str] = {}
        ways: dict[str, Any] = {"next_requests": {"tasks": {"operation": "TASKS"}}}
        if task is not None and comes in (Comes.READ, Comes.HELD):
            ways, said = waits_for(str(task.task_id)), {"task": str(task.task_id)}
            if comes is Comes.HELD:  # no wait ends before the person's yes
                read = ways["next_requests"]["read"]
                ways = {"next_requests": {"network": {"operation": "NETWORK_ACCESS"}, "read": read}}
        elif comes is Comes.FIRST_USE:
            begins = first_use_command(workspace, "<their exact sentence>", "<date>")
            line = begins if first is None else first_use_again(workspace, first)
            ways = ways | {"next_commands": {"first_use": line}}
        elif comes is Comes.NEVER:
            said = {"since": sessions_held(workspace)[0].isoformat()}
            said["judged_from"] = MEMBERS_KNOWN.isoformat()
            apart = workspace.with_name(f"{workspace.name}-nasdaq-100")
            line = first_use_command(apart, "<their exact sentence>", "<date>")
            shows = {"workspace": {"operation": "WORKSPACE_SHOW"}}
            ways = {"next_requests": shows, "next_commands": {"first_use_apart": line}}
        words = str(worded(f"strategy_judge.years.{comes}")).format(**said)
        return {"detail": words, "next_action": _WAY_ON[comes], **ways}

    def go_on(self, task: TaskRecord | None) -> None:
        """Begin, take up what waits, or follow one an error left; and have the example judged once
        the years are in."""
        if task is None:
            if self.comes() is Comes.BEGINS:
                self._host.dispatcher.submit(self.command)
        elif self.command.paused(task):
            self.take_up(task)
        elif task.lifecycle is TaskLifecycle.SUCCEEDED:
            self._ended = self._judged(task)
        elif task.lifecycle is TaskLifecycle.RECOVERY_REQUIRED:
            if self.command.followed(task) and self.command.permitted():
                self._host.dispatcher.submit(self.command)
        elif task.lifecycle in (TaskLifecycle.CANCELLED, TaskLifecycle.BLOCKED):
            self._ended = True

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
        if judge is not None and judge.failure_code not in self._host.judge_task.waits_for_years:
            return judge.lifecycle in (TaskLifecycle.BLOCKED, TaskLifecycle.CANCELLED)
        if place > tasks.index(read):
            self._host.dispatcher.submit(self.command)
        else:
            self._host.dispatcher.submit(self._host.judge_task.for_try(trial, file))
        return False


__all__ = ["YearsBehind", "YearsBehindCommand"]
