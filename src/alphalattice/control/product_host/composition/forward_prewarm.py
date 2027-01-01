"""What a Host makes ready while nobody waits for it: what a first page would be the first to load,
and the latest active book after an update. Each step gives way to a request being answered."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta
from threading import Event
from typing import TYPE_CHECKING, Final
from uuid import UUID

from alphalattice.control.product_host.composition.task_kinds import (
    PORTFOLIO_UPDATE_TASK_KIND,
    STRATEGY_JUDGE_TASK_KIND,
    STRATEGY_SET_TASK_KIND,
)
from alphalattice.control.product_host.maintenance.signals import (
    MaintenanceBackgroundHost,
    MaintenanceWakeController,
)
from alphalattice.control.task_control.contracts import TaskLifecycle
from alphalattice.control.task_control.file_list import OWN_LIST
from alphalattice.control.workspace_runtime.content_store import verified_model_read_scope
from alphalattice.foundation.market_data_ops.storage.listing_markets import own_market
from alphalattice.investment.portfolio_strategy_lab.application.advancement_task import (
    ADVANCEMENT_TASK_KIND,
)
from alphalattice.kernel.execution import TIMERS, Timers

if TYPE_CHECKING:
    from alphalattice.control.product_host.composition.portfolio_research_operations import (
        PortfolioResearchOperations,
    )
    from alphalattice.control.product_host.composition.research_workspace import (
        ResearchWorkspaceDecisionUpdate,
    )
    from alphalattice.interface.local_application.dispatcher import LocalBackgroundDispatcher


def _load_calendar(_operations: PortfolioResearchOperations) -> None:
    from alphalattice.capabilities.data.calendar import exchange_calendar  # lazy: pandas' calendars

    exchange_calendar(own_market(OWN_LIST).calendar)


def _load_strategies(_operations: PortfolioResearchOperations) -> None:
    from . import strategy_board  # noqa: F401  # lazy: it brings the schemas' validator


def _load_pages(_operations: PortfolioResearchOperations) -> None:
    from . import committee, workbench_data, workbench_models  # noqa: F401  # lazy: a page's own


def _load_successors(_operations: PortfolioResearchOperations) -> None:
    from alphalattice.capabilities.domain_contracts.identity_successors import (  # lazy: 325 files
        effective_moves,
    )

    effective_moves()


def _load_statistics(operations: PortfolioResearchOperations) -> None:
    """What a strategy's file is judged by takes a second to load: only where one was."""
    has = operations.workspace_session.task_control_registry.has_tasks
    if has(STRATEGY_JUDGE_TASK_KIND) or has(STRATEGY_SET_TASK_KIND):
        import scipy.special  # noqa: F401  # lazy: a second to load


FIRST_LOADS: Final = (
    _load_calendar,
    _load_strategies,
    _load_pages,
    _load_successors,
    _load_statistics,
)
"""What a first page would be the first to load, in the order most pages need it."""
_GIVES_WAY: Final = timedelta(seconds=1)
"""How long what is made ready ahead stands back from a request, before it looks again."""


class PortfolioForwardPrewarm:
    """One coalescing background reader for the latest active book in this Host. It first loads
    what a page would be the first to need, and gives way to a request that is being answered."""

    def __init__(
        self,
        operations: PortfolioResearchOperations,
        read_book: Callable[..., object],
        timers: Timers = TIMERS,
    ) -> None:
        """Retain existing read owners without creating a Task or publication.

        Args:
            operations: This Host's admitted operation owners.
            read_book: The read a page makes of one saved book.
            timers: The Host's one timer.
        """
        self.operations = operations
        self._read_book = read_book
        self._wake = MaintenanceWakeController()
        self._stopping = Event()
        self._started = False
        self._asked = Event()
        self._ended: list[UUID] = []
        """The dated updates that ended and whose tools' answers are not yet kept."""
        self._loads = list(FIRST_LOADS)
        self._later = timers.job(
            "forward-prewarm", lambda: operations.dispatcher.clock(), self._wake.event.set
        )
        self._host = MaintenanceBackgroundHost(wake=self._wake, run_once=self._turn)

    def attach(self, dispatcher: LocalBackgroundDispatcher) -> None:
        """Preserve command-return observations and add a non-blocking update wake.

        Args:
            dispatcher: The Host dispatcher whose activity observer is already attached.
        """
        observed = dispatcher.on_command_returned

        def command_returned(kind: str, task_id: UUID, failure: str | None) -> None:
            try:
                if observed is not None:
                    observed(kind, task_id, failure)
            finally:
                if failure is None and not self._stopping.is_set():
                    self._wake_after_update(kind, task_id)

        dispatcher.on_command_returned = command_returned

    def _wake_after_update(self, kind: str, task_id: UUID) -> None:
        from ..maintenance.data_update import (  # lazy: successful data or Portfolio update
            DATA_UPDATE_TASK_KIND,
        )

        if kind not in {DATA_UPDATE_TASK_KIND, ADVANCEMENT_TASK_KIND, PORTFOLIO_UPDATE_TASK_KIND}:
            return
        # Only terminal success warms new data, since a returned worker may have stopped.
        try:
            task = self.operations.workspace_session.task_control_registry.task(task_id)
        except Exception:
            return
        if task is not None and task.lifecycle is TaskLifecycle.SUCCEEDED:
            if kind == ADVANCEMENT_TASK_KIND:
                self._ended.append(task_id)
            self.wake()

    def start(self) -> None:
        """Start the serial reader, with no read queued: its first read follows a completed
        eligible update or a day first shown, so none competes with the Host's first answer."""
        self._host.start()
        self._started = True
        self._wake.event.set()  # the first loads alone

    def wake(self) -> None:
        """Coalesce another read request without doing any read in the caller."""
        if not self._stopping.is_set():
            self._asked.set()
            self._wake.event.set()

    def _turn(self) -> None:
        """Load what is still to be loaded, then read the book once one asked for it: each step
        only while no request is answered, whose processor it would take."""
        dispatcher = self.operations.dispatcher
        while (self._loads or self._asked.is_set()) and not self._stopping.is_set():
            if dispatcher.serving():
                self._later.arm(dispatcher.clock() + _GIVES_WAY)
                return
            if self._loads:
                self._loads.pop(0)(self.operations)
            else:
                self._asked.clear()
                dispatcher.observe_while_awake(self._read_once)

    def close(self, *, timeout: float | None = None) -> bool:
        """Stop accepting work and join before this Host releases its read resources.

        Args:
            timeout: Bounded join allowance, or None to wait for the current read.

        Returns:
            Whether no background read remains live.
        """
        self._stopping.set()
        if not self._started:
            return True
        quiet = self._host.close(timeout=0.0 if timeout is None else timeout)
        if timeout is None and not quiet:
            self._host.wait_stopped()
            return True
        return quiet

    @property
    def last_error_code(self) -> str | None:
        """Return the existing maintenance owner's bounded read failure code."""
        return self._host.last_error_code

    @verified_model_read_scope()
    def _read_once(self) -> None:
        if self._stopping.is_set():
            return
        manifests = self.operations.manifests
        assert manifests is not None
        bindings = manifests.current.decision_updates
        if not bindings:
            return
        from alphalattice.investment.alpha_research.scores.model_renewal import (  # lazy: on use
            verified_lifecycle_admissions,
        )

        with verified_lifecycle_admissions():
            self._read_bound_book(bindings)
            self._keep_ended_days()

    def _keep_ended_days(self) -> None:
        from . import tool_calls  # lazy: only once an update has ended

        while self._ended and not self._stopping.is_set():
            tool_calls.keep_day(self.operations, self._ended.pop(0))

    def _read_bound_book(self, bindings: tuple[ResearchWorkspaceDecisionUpdate, ...]) -> None:
        activations = self.operations.activations
        if activations is None:
            return
        candidates: list[tuple[datetime, str, UUID]] = []
        for binding in bindings:
            state = activations.summary(binding.strategy_package_id)
            if state.get("status") != "ACTIVE":
                continue
            book = state.get("book_task_id")
            activated = state.get("activated_at")
            if not isinstance(book, str) or not isinstance(activated, str):
                continue
            task_id = UUID(book)
            when = datetime.fromisoformat(activated)
            if when.tzinfo is None:
                continue
            candidates.append((when, binding.strategy_package_id, task_id))
        if candidates and not self._stopping.is_set():
            # One exact book per cycle bounds retained work. A wake during this
            # read requests at most one following cycle on the same serial worker.
            task_id = max(candidates, key=lambda row: (row[0], row[1], str(row[2])))[2]
            from .company_days import ready_companies  # lazy: a book's ledgers, on use

            # the companies first: Home asks for them as it opens, and joins this read of them
            ready_companies(self.operations, str(task_id))
            if not self._stopping.is_set():
                self._read_book(
                    self.operations,
                    {"task_id": [str(task_id)], "performance": ["latest"]},
                    caller="SERVICE_AUTOMATION",
                )
