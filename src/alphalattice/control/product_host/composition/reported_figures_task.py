"""What the companies of the workspace's list have reported, read behind the person's own work.

The first Task reads each company whole, from the SEC's two files of it. After each session that
closes another reads the companies' lists of filings again, and the large file of figures only for
one that has reported since. It is read under the person's yes to filings, on a budget of its own,
and goes on from the company it stood at whatever stops it.
"""

from __future__ import annotations

from collections.abc import Collection
from contextlib import closing
from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING, Any, Final, NamedTuple, Protocol

from alphalattice.capabilities.data.errors import DataError
from alphalattice.control.data_platform.readiness import latest_settled_us_session
from alphalattice.control.product_host.composition import behind_task
from alphalattice.control.product_host.composition.company_reports import (
    BUDGET_SPENT,
    CLOSED,
    Company,
    named_source,
    numbers,
    points_reader,
    registry_of,
)
from alphalattice.control.product_host.composition.task_kinds import REPORTED_FIGURES_TASK_KIND
from alphalattice.control.task_control.contracts import (
    TaskInputEnvelope,
    TaskLifecycle,
    TaskRecord,
)
from alphalattice.evidence.alternative_evidence.runtime.company_figures import bind_shares, keep_up
from alphalattice.evidence.alternative_evidence.sources.admission import (
    files_permitted,
    workspace_files_transport,
)
from alphalattice.foundation.market_data_ops.storage.duckdb import (
    MarketDataRepository,
    market_store,
)
from alphalattice.foundation.market_data_ops.storage.listing_ids import world_listing
from alphalattice.interface.local_application.failure_codes import public_failure

if TYPE_CHECKING:
    from alphalattice.kernel.execution import Timers

    from .evidence_review_application import EvidenceReviewApplication

GAVE_WAY: Final = "reported_figures.gave_way"
NOT_PERMITTED: Final = "reported_figures.not_permitted"
NO_ANSWER: Final = "reported_figures.sec_did_not_answer"
STOPPED: Final = "reported_figures.stopped"
_REQUESTS: Final = 2_000
"""The most one run sends the SEC: 500 companies read whole take some 1,700."""
_BYTES: Final = 4_000_000_000
"""The most one run reads, unpacked: 500 companies whole are some 2 GB, a tenth of it sent."""
_LOOK: Final = timedelta(hours=6)
"""How long after a list is up to date the Host looks whether another session has closed."""


class _Host(behind_task.BehindHost, Protocol):
    @property
    def review(self) -> EvidenceReviewApplication | None: ...


class _Read(NamedTuple):
    """What the last reading of a company came to, for as long as this Host runs: one that starts
    reads each company again, and finds again what cannot be read."""

    through: date
    """The session it was read after."""
    shares: frozenset[str]
    """The listings it was read for."""
    unreadable: frozenset[str]
    """Those of them that came to nothing."""


class ReportedFiguresCommand(behind_task.BehindCommand[_Host]):
    """Read what the list's companies have reported since on a Task worker."""

    command_kind = task_kind = REPORTED_FIGURES_TASK_KIND
    replans = behind_task.replans(REPORTED_FIGURES_TASK_KIND)
    declared = behind_task.Declared(
        schema="reported-figures",
        stage="reports",
        goal="READ_WHAT_THE_COMPANIES_REPORTED",
        deliverable="DatedCompanyFigures",
        summary="Read what the list's companies have reported to the SEC.",
        gave_way=GAVE_WAY,
        not_permitted=NOT_PERMITTED,
        stopped=STOPPED,
    )

    def __init__(self, host: _Host) -> None:
        """Bind the Host whose list, permission and store the Task reads."""
        super().__init__(host)
        self._read: dict[str, _Read] = {}
        self.stands: tuple[int, int] | None = None
        """How many companies the run in hand has read, and of how many; None between runs."""

    def through(self) -> date:
        """The session the reports are read after: the last that has closed and settled."""
        return latest_settled_us_session(self.clock())

    def asked(self) -> TaskInputEnvelope:
        """The session the reports are read after."""
        return TaskInputEnvelope.create(
            task_kind=REPORTED_FIGURES_TASK_KIND,
            input_schema_id=self.declared.schema,
            payload={"through": self.through().isoformat()},
        )

    def paused(self, task: TaskRecord) -> bool:
        """Also where the SEC did not answer."""
        silent = task.lifecycle is TaskLifecycle.BLOCKED and task.failure_code == NO_ANSWER
        return silent or super().paused(task)

    def followed(self, task: TaskRecord) -> bool:
        """Also one that stopped after an earlier session, or was left there by an error nobody
        foresaw: the next session's reads what is owed."""
        failed = task.lifecycle is TaskLifecycle.RECOVERY_REQUIRED
        stopped = failed or (task.lifecycle is TaskLifecycle.BLOCKED and not self.paused(task))
        return super().followed(task) or (stopped and self.behind(task))

    def behind(self, task: TaskRecord) -> bool:
        """Whether a session has closed since the one a Task read after."""
        return date.fromisoformat(str(task.input.payload["through"])) < self.through()

    def permitted(self) -> bool:
        """Whether the SEC may be read: the person's yes to filings and the network both stand."""
        return files_permitted(self.session.workspace, self.clock())

    def companies(self) -> list[Company]:
        """The list's companies whose prices are held, each with its share and that one's first
        day."""
        market = market_store(MarketDataRepository(self.session.workspace))
        if market is None:  # no list was prepared here
            return []
        if (source := market.source_admission_manifest(market_profile_id=_LISTS)) is None:
            return []
        ids = {one.symbol: str(one.listing_id) for one in source.listings}
        days = market.raw_bar_sessions_by_listing([*ids.values()])
        return [
            Company(symbol, world_listing(listing), days[listing][0])
            for symbol, listing in ids.items()
            if days[listing]
        ]

    def _read_after(self, cik: str, through: date) -> _Read:
        """What a company's reading after a session came to; of no listing yet where none was."""
        read = self._read.get(cik)
        if read is None or read.through != through:
            return _Read(through, frozenset(), frozenset())
        return read

    def read(self) -> dict[str, Any]:
        """Bring each company up to the last session that closed, one that has nothing here yet
        before one that has. A share that joined the list since its company was read is bound to
        what is held."""
        workspace, through = self.session.workspace, self.through()
        review = self.host.review
        try:
            transport = workspace_files_transport(
                workspace, clock=self.clock, maximum_requests=_REQUESTS, maximum_bytes=_BYTES
            )
        except ValueError as error:
            raise behind_task.Paused(NOT_PERMITTED) from error
        if (port := named_source()) is None:
            raise ValueError(STOPPED)
        points = points_reader(workspace)
        with closing(transport):
            try:
                registry = registry_of(
                    workspace, None if review is None else review.registry, transport, self.clock()
                )
                groups, unknown = _by_number(self.companies(), registry)
                listed = {
                    cik: {one.listing_id: one.since for one in group}
                    for cik, group in groups.items()
                }
                for cik in sorted(groups, key=lambda one: one in self._read):
                    read, shares = self._read_after(cik, through), listed[cik]
                    owed = {one: day for one, day in shares.items() if one not in read.shares}
                    if not owed:
                        continue
                    done = sum(
                        listed[one].keys() <= self._read_after(one, through).shares
                        for one in groups
                    )
                    self.stands = done, len(groups)
                    if reason := self.against():
                        raise behind_task.Paused(reason)
                    self.still()
                    lost = frozenset[str]()
                    try:
                        if not read.shares:
                            keep_up(port, transport, points, shares, cik)
                        elif not bind_shares(port, owed, cik, at=self.clock()):
                            lost = frozenset(owed)
                    except (DataError, ValueError) as error:  # the first is a RuntimeError too
                        code = public_failure(error, STOPPED)
                        if code == CLOSED:
                            raise behind_task.Paused(NOT_PERMITTED) from error
                        if code in BUDGET_SPENT:
                            raise behind_task.Paused(NO_ANSWER) from error
                        lost = frozenset(owed)
                    self._read[cik] = _Read(
                        through, read.shares | owed.keys(), read.unreadable | lost
                    )
            except RuntimeError as error:  # the client's own tries are spent
                raise behind_task.Paused(NO_ANSWER) from error
        self.stands = None
        return {
            "through": through.isoformat(),
            "companies": len(groups),
            "unreadable": [
                one.symbol
                for cik, group in groups.items()
                for one in group
                if one.listing_id in self._read[cik].unreadable
            ],
            "not_filers": unknown,
        }


_LISTS: Final = "us-current-index-research"


def _by_number(
    companies: Collection[Company], registry: Any
) -> tuple[dict[str, list[Company]], list[str]]:
    """The companies by the SEC's number of each, a company's shares together; and the symbols the
    SEC's file does not have."""
    ciks = numbers(registry)
    groups: dict[str, list[Company]] = {}
    unknown = []
    for one in companies:
        if one.symbol in ciks:
            groups.setdefault(ciks[one.symbol], []).append(one)
        else:
            unknown.append(one.symbol)
    return groups, unknown


class ReportedFigures(behind_task.Behind[ReportedFiguresCommand]):
    """Takes the reading of the list's reports on whenever the Host has nothing else to do."""

    replans = ReportedFiguresCommand.replans

    def __init__(self, host: _Host, timers: Timers) -> None:
        """Bind the Host; nothing is read before its first idle moment."""
        super().__init__(ReportedFiguresCommand(host), timers, name="reported-figures")

    def go_on(self, task: TaskRecord | None) -> None:
        """Begin, take up what waits, or follow a Task whose session is no longer the last. The
        person's stop of one ends it."""
        command = self.command
        if not command.permitted():
            return  # the person's yes ends in an idle moment
        if task is not None and task.lifecycle is TaskLifecycle.CANCELLED:
            self._ended = True
        elif task is not None and command.paused(task):
            self.take_up(task)
        elif task is None or (command.followed(task) and command.behind(task)):
            if command.companies():
                self._dispatcher.submit(command)
        elif command.followed(task):
            now: datetime = self._dispatcher.clock()
            self._wake.set_next_due(now + _LOOK)


__all__ = ["ReportedFigures", "ReportedFiguresCommand"]
