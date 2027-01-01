"""Service-lifetime consent and wake over the existing Portfolio operations.

It owns the Host's own update admissions: the daily automation the person enables, and the first
use's dated update, admitted in the activation's act or, when its date's information is not yet
available, held until then and run once.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping
from contextlib import contextmanager, suppress
from contextvars import ContextVar
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from functools import partial
from itertools import pairwise
from threading import Event, RLock
from typing import TYPE_CHECKING, Any, Final, Literal, Protocol, Self, cast
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, PositiveFloat, model_validator

from alphalattice.capabilities.causal_inputs.availability import information_available_at
from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.control.data_platform.data_decision_rule import DataDecisionRule, same_day
from alphalattice.control.data_platform.index_changes import IndexOwes, IndexYes
from alphalattice.control.data_platform.readiness import (
    latest_settled_us_session,
    us_exchange_session_day,
)
from alphalattice.control.product_host.composition.application_session import (
    WorkspaceApplicationSession,
)
from alphalattice.control.product_host.composition.goals import GoalApplication
from alphalattice.control.product_host.composition.plain_refusals import explain, refused
from alphalattice.control.product_host.composition.strategy_tasks import planned
from alphalattice.control.product_host.maintenance.signals import (
    MaintenanceBackgroundHost,
    MaintenanceWakeController,
)
from alphalattice.control.product_host.publication.goals import (
    RESUMES,
    SCHEDULE,
    GoalStore,
    first_use_review_road,
    sessions_of,
)
from alphalattice.control.workspace_runtime.content_store import CommittedIndex, CommittedKind
from alphalattice.control.workspace_runtime.network_access import network_access, standing_access
from alphalattice.foundation.causal_outcomes.execution.readers import planned_local_qa_schedule
from alphalattice.interface.local_application.cli_contract import (
    REQUEST_PROVENANCE,
    STOPPED_STATES,
    RequestProvenance,
    command,
    entry,
    refusal_words,
    worded,
)
from alphalattice.interface.local_application.dispatcher import LocalBackgroundDispatcher
from alphalattice.interface.local_application.failure_codes import located_failure
from alphalattice.interface.local_application.goals import (
    DAILY_NETWORK_ASKS,
    INDEX_CHANGE_ASKS,
    asks_who_reads,
    target_sessions,
    update_offers,
)
from alphalattice.interface.local_application.portfolio_research import (
    PortfolioResearchOperationRequest,
    decision_hash,
)
from alphalattice.investment.portfolio_strategy_lab.application.advancement_task import (
    ADVANCEMENT_TASK_KIND,
)
from alphalattice.kernel.config import agent_app
from alphalattice.kernel.execution import TIMERS, Timers
from alphalattice.protocols.actor_execution.bundles import moment_text

if TYPE_CHECKING:
    from alphalattice.control.product_host.composition.decision_advancement import (
        DecisionAdvancementApplication,
    )
    from alphalattice.control.product_host.composition.research_workspace import (
        ResearchWorkspaceManifest,
    )
    from alphalattice.control.product_host.composition.roads import Roads
    from alphalattice.interface.local_application.goals import Goal

_WORKSPACE_FIELDS = ("data_update", "data_decision_rule")
"""What every strategy's Daily reads of the workspace: the data update it runs and the rule its
scores rebase by. The other fields its plan binds (`decision_advancement.PLAN_FIELDS`) serve a
study or a book request that names no strategy."""
_STRATEGY_FIELDS = ("score_inputs", "calibration_inputs", "decision_updates")
"""The manifest's fields of rows a strategy's activation binds, each row naming its strategy."""


def daily_rows(
    manifest: ResearchWorkspaceManifest, package_ids: Iterable[str]
) -> dict[str, dict[str, Any]]:
    """The manifest rows the Daily of the named strategies rests on, by their values.

    A schedule is sealed over these, never over the whole manifest, so another strategy's
    installation, activation or retirement leaves it standing. They are values, never a digest,
    so a row that moved is named.

    Args:
        manifest: The manifest as it stands.
        package_ids: The strategies a schedule names.

    Returns:
        Each strategy's rows by their field, its installation among them, and the workspace's
        own under the empty name.
    """
    values = manifest.model_dump(
        mode="json",
        include={
            *_WORKSPACE_FIELDS,
            *_STRATEGY_FIELDS,
            "research_strategies",
            "strategy_artifacts",
        },
        exclude_none=True,
    )
    rows: dict[str, dict[str, Any]] = {"": {name: values.get(name) for name in _WORKSPACE_FIELDS}}
    for package in package_ids:
        rows[package] = {
            name: [v for v in values.get(name, ()) if v["strategy_package_id"] == package]
            for name in _STRATEGY_FIELDS
        }
        # A drafted strategy holds its own installation; the installed books share one.
        rows[package]["installation"] = [
            v for v in values.get("research_strategies", ()) if v["strategy_id"] == package
        ] or values["strategy_artifacts"]
    return rows


@dataclass(frozen=True)
class ScheduleApproval:
    """The person's yes to the schedule, as they gave it: what its days decide data issues under
    from the day they turn it on until they turn it off."""

    recorded_at: datetime
    relayed: dict[str, str] | None = None
    """The question and their words as an agent relayed them; a daily question answered on the
    page is kept alone. None where they used the page's own switch, or an earlier release kept
    none: the record never supplies words for them."""
    earlier_release: bool = False
    """Whether they gave it to a release before the schedule could decide a data issue."""

    @property
    def daily(self) -> bool:
        """Whether it is a first use's one yes, to keep the workspace up to date until they say
        stop."""
        return (self.relayed or {}).get("question") in DAILY_NETWORK_ASKS

    @property
    def covers_index_changes(self) -> bool:
        """Whether its question said that the days take the index's own changes."""
        return (self.relayed or {}).get("question") in INDEX_CHANGE_ASKS


_RELAYED = ("question", "shown", "words", "relayed_at", "agent_vendor", "agent_session")
"""What the record keeps of a relayed yes: what was asked and said, when and through whom."""


class ResearchUpdateAutomationSettings(BaseModel):  # type: ignore[misc]
    """Seal caller-selected installed update packages with their own rows and settings lineage."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    workspace_manifest_hash: str | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    """The whole manifest a setting of 0.2.16 or earlier was sealed over; none since."""
    rows: dict[str, dict[str, Any]] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    """The rows it is sealed over (`daily_rows`)."""
    approval: ScheduleApproval | None = Field(default=None, exclude_if=lambda value: value is None)
    """The person's yes while it is on; none once off, or where no person turned it on."""
    index_approval: ScheduleApproval | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    """Their later yes to the index's own changes, where the yes that turned it on was asked
    without them; it ends with the schedule."""
    resumed_from: date | None = Field(default=None, exclude_if=lambda value: value is None)
    """The first session of a schedule an earlier release had stopped for another strategy."""
    previous_hash: str | None
    enabled: bool
    package_ids: tuple[str, ...]
    capital_usd_by_package: dict[str, PositiveFloat] = Field(
        default_factory=dict, exclude_if=lambda value: not value
    )
    chosen_by: Literal["HUMAN", "INSTALLED_AGENT"]
    content_hash: str

    @property
    def for_the_index(self) -> ScheduleApproval | None:
        """The yes that covers the index's own changes: their later one, or the one that turned
        the schedule on where its question said so."""
        given = self.approval
        return self.index_approval or (given if given and given.covers_index_changes else None)

    @classmethod
    def create(cls, **values: object) -> Self:
        """Seal explicit research update automation settings.

        Args:
            values: Explicit model fields excluding the generated self identity.

        Returns:
            Validated model with canonical content_hash; construction grants no execution or
            publication authority.

        Raises:
            pydantic.ValidationError: Fields or declared consistency violate the concrete model.
        """
        payload = cls.model_construct(**values).model_dump(mode="json", exclude={"content_hash"})
        return cls(**payload, content_hash=canonical_hash(payload))

    @model_validator(mode="after")  # type: ignore[untyped-decorator]
    def identity(self) -> Self:
        """Require ordered unique selected packages, one seal and exact settings identity.

        Returns:
            This contract after its declared consistency checks.

        Raises:
            ValueError: Packages are unordered/duplicated, enabled selection is empty, both or
                neither seal is present, a yes outlives the schedule or content_hash differs.
        """
        if (
            self.package_ids != tuple(sorted(set(self.package_ids)))
            or (self.rows is None) == (self.workspace_manifest_hash is None)
            or (self.enabled and not self.package_ids)
            or (self.approval is not None and not self.enabled)
            or (self.index_approval is not None and not self.enabled)
            or self.content_hash
            != canonical_hash(self.model_dump(mode="json", exclude={"content_hash"}))
        ):
            raise ValueError("research_update.automation_settings_invalid")
        return self


def _ready_sessions(now: datetime) -> list[tuple[date, datetime]]:
    """The sessions within two weeks of now, each with the time its data may be asked for.

    Data readiness already applies this operational two-hour Yahoo finality delay; it schedules
    a check, not a data-availability claim.
    """
    day = us_exchange_session_day(now)
    return [
        (p.formation_session, information_available_at(p.formation_close_at))
        for p in planned_local_qa_schedule(day - timedelta(days=14), day + timedelta(days=14))
    ]


def what_moved(
    value: ResearchUpdateAutomationSettings, manifest: ResearchWorkspaceManifest
) -> list[dict[str, object]]:
    """What a setting is sealed over that has moved since, by strategy; it stands on none.

    A setting an earlier release saved holds the whole manifest's hash, which names no row.
    """
    if value.rows is None:
        whole = value.workspace_manifest_hash == manifest.manifest_hash
        return [] if whole else [{"strategy_package_id": None, "rows": ["manifest"]}]
    now = daily_rows(manifest, value.package_ids)
    return [
        {"strategy_package_id": package or None, "rows": moved}
        for package, held in value.rows.items()
        if (moved := [name for name, row in held.items() if row != now[package].get(name)])
    ]


def only_others_joined(
    sealed: str, package_ids: Iterable[str], manifest: ResearchWorkspaceManifest
) -> bool:
    """Whether the manifest an earlier release sealed by its hash is this one, before other
    strategies joined it.

    A strategy's installation and its activation each add their rows at the end of the manifest's
    lists. So the earlier manifest is this one without the last of them, and where one such has
    the sealed hash, the named strategies' rows and all else are as they were.

    Args:
        sealed: The earlier manifest's hash, all that a setting of 0.2.16 or earlier kept of it.
        package_ids: The strategies the setting names, which stay.
        manifest: The manifest as it stands.
    """
    fields = set(type(manifest).model_fields) - {"kind", "manifest_schema", "manifest_hash"}
    held = {name: getattr(manifest, name) for name in fields}
    active = [row.strategy_package_id for row in manifest.decision_updates or ()]
    drafted = manifest.research_strategies or ()
    for first in range(len(active), -1, -1):  # activated since: every one from this place on
        joined = set(active[first:])
        if joined & set(package_ids):
            break
        rows = {
            name: tuple(v for v in held[name] or () if v.strategy_package_id not in joined) or None
            for name in _STRATEGY_FIELDS
        }
        for kept in range(len(drafted), -1, -1):  # installed since: likewise
            if {v.strategy_id for v in drafted[kept:]} & {*active[:first], *package_ids}:
                break
            earlier = {**held, **rows, "research_strategies": drafted[:kept] or None}
            if type(manifest).create(**earlier).manifest_hash == sealed:
                return True
    return False


_AUTOMATION_SETTINGS = CommittedKind(
    "research-update-automation",
    "research-update-automation",
    ResearchUpdateAutomationSettings,
    "content_hash",
)


def _after(previous: str | None) -> str:
    """The key of the setting that follows this one; None before the first."""
    return str(canonical_hash(["SETTINGS", previous]))


_MOVING = frozenset({"QUEUED", "RUNNING", "RECOVERY_REQUIRED", "CANCEL_REQUESTED"})
"""An attended update still on its way, as its readback's status names it."""
_STOPPED = frozenset({"BLOCKED", "CANCELLED"})
"""An attended update that stopped: its words name the way on, never a new plan at once."""
SERVICE_OPERATIONS: Final = frozenset(
    {
        "RESEARCH_UPDATE_PLAN",
        "RESEARCH_UPDATE_RUN",
        "RESEARCH_UPDATE_READBACK",
        # The Host's Forward prewarm reads only retained results and updates.
        "REPORT",
        "EXPERIMENT_READBACK",
        "PORTFOLIO_UPDATE_READBACK",
        "PORTFOLIO_READBACK",
    }
)
"""What the Host may ask of itself with nobody there."""
LIST_OPERATIONS: Final = frozenset({"DATA_UPDATE_PLAN", "DATA_UPDATE_RUN"})
"""What it may ask beside them, only as the schedule's own step for the list its strategies run on
(`_settles_the_list`). A run admits an index's change under the person's standing yes alone; no
step here approves one."""
_LIST_STEP: ContextVar[bool] = ContextVar("schedule_list_step", default=False)
INDEX_CHANGE_FIRST: Final = "research_update.index_change_first"
"""A day refused until the data update that takes the index's own change has run."""
LIST_NOT_PUBLISHED: Final = "research_update.list_not_published"
"""The list a day read, its companies unchanged, that could not be published that evening."""
_PAUSES: Final = 6
"""How often in one session a refused day is asked again on a pause alone, an hour in all; a
worker that comes to rest asks again however often."""
_LIST: Final = ""
"""The list's own count of pauses (`_PAUSES`), beside the packages', which all have a name."""
_MEMBERSHIP_CHANGED = "workspace_data_update.membership_changed_review_required"
"""An update stopped since the stocks it was planned for changed under it: a new plan's to do."""
OVERTAKEN: Final = frozenset(
    {
        "workspace_data_update.stale_plan",
        "portfolio_calibration.stale_plan",
        "strategy_score.stale_plan",
        "portfolio_update.parent_advanced",
        "portfolio_update.source_changed_before_seal",
        "portfolio_update.market_snapshot_changed",
        "research_update.parent_advanced",
        "research_update.source_changed_before_readback",
        "research_update.source_changed_before_seal",
    }
)
"""An update stopped since other work moved the data after its plan, each worded so: the same day
planned again reads what moved."""


def _before(plan: Mapping[str, object], first: date | None) -> bool:
    """Whether a plan is of a day before the first one the schedule may run."""
    target = plan.get("target_session")
    return first is not None and target is not None and str(target) < first.isoformat()


def _refused(answer: Mapping[str, object]) -> bool:
    """Whether a plan or run was refused, by its owner or at the dispatcher's admission, which
    says how in the status itself (`REFUSED_INVALID_COMMAND`, `REFUSED_QUEUE_FULL`)."""
    return str(answer.get("status") or "").startswith("REFUSED")


class ResearchUpdateAutomation:
    """One wake callback, not a Task runtime or an external/background service.

    Settings use the existing write-once index. They grant scheduling only;
    operations retain source access, fit budgets, Task identity and publication.
    """

    def __init__(
        self,
        *,
        index: CommittedIndex,
        manifest: ResearchWorkspaceManifest,
        ledger: GoalStore,
        installed_package_ids: tuple[str, ...],
        clock: Callable[[], datetime],
        execute: Callable[[PortfolioResearchOperationRequest], dict[str, object]],
        continues: Callable[[UUID, str, Collection[str]], bool] = lambda *_: False,
        published: Callable[[str], Iterable[UUID]] = lambda _: (),
        closing: Callable[[], Iterable[str]] = tuple,
        index_owes: Callable[[], IndexOwes] = lambda: "",
        resume: Callable[[], None] | None = None,
        first_use: FirstUseYes | None = None,
        admit: Callable[[Callable[[], None]], None] | None = None,
        timers: Timers = TIMERS,
    ) -> None:
        """Wire committed settings and a bounded service-lifetime maintenance host.

        Args:
            index: Deterministic committed settings index.
            manifest: The admitted workspace declaration; the Host hands over each later one.
            ledger: The Goals' store, where each Task the schedule ran keeps its own record.
            installed_package_ids: Explicit installed strategy packages.
            clock: Explicit observed-time source.
            execute: Deterministic operation dispatch callback.
            continues: Whether a new plan is a stopped update's own again, but for these listings.
            published: A strategy's published days, newest first.
            closing: The replaced strategies whose last days are not all settled yet.
            index_owes: What a data update now settles of the index's own change, if anything.
            resume: At start, what holds the first use's dated update again when still owed.
            first_use: The person's yes to be kept up to date, and when their first use is over.
            admit: Reserve a held callback until its Task handoff completes.
            timers: The Host's timer, which wakes both workers at their due times.
        """
        self._authority = RLock()
        """Held for a change of what the schedule decides under, or for one decision's record;
        apart from `_lock`, under which a cycle waits for the writer a deciding day may hold."""
        self.index, self._manifest, self.ledger = index, manifest, ledger
        self._continues, self.published, self._closing_ones = continues, published, closing
        self._index_owes = index_owes
        self.installed = installed_package_ids
        self.clock, self.execute = clock, execute
        self.wake = MaintenanceWakeController()
        self.host = MaintenanceBackgroundHost(
            wake=self.wake,
            run_once=partial(admit, self._turn) if admit else self._turn,
            clock=clock,
            timers=timers,
        )
        # The first use's dated update: the same seam, one shot, never the daily schedule.
        self.held_wake = MaintenanceWakeController()
        self.held_host = MaintenanceBackgroundHost(
            wake=self.held_wake,
            run_once=partial(admit, self._run_held) if admit else self._run_held,
            clock=clock,
            timers=timers,
        )
        self._held: tuple[datetime, Callable[[], object]] | None = None
        self._held_running = False
        self.held_goal: UUID | None = None
        self._resume = resume
        self._first_use = first_use
        self._called, self._read = Event(), Event()
        """That the person's answer may have moved, and that a cycle has read it since."""
        self._again: datetime | None = None
        """When their answer is read again, while the first use it was given in is not over."""
        self._lock = RLock()
        self._started = False
        self._closing = False
        self._next_due: datetime | None = None
        self._last_attempt: dict[str, object] | None = None
        self._attempts: dict[str, dict[str, object]] = {}
        """Each strategy's own last attempt since the service started."""
        self._schedule_version = 0
        self._pending: list[str] = []  # Scheduling order only; Tasks remain durable elsewhere.
        self._round: date | None = None
        """The session whose data readiness last owed every package its cycle."""
        # Attendance: the update a package's cycle admitted or resumed, read once the Task
        # worker is idle; when a deferred or refused one is asked again; and the packages whose
        # day was refused, whatever refused it, cycled again once the worker is next idle.
        self._watched: dict[str, str] = {}
        self._retry: dict[str, datetime] = {}
        self._after: list[str] = []
        self._idles = 0
        """How often the worker came to rest, so that a rest a plan ran through is not missed."""
        self._pauses: Counter[str] = Counter()
        """How often each refused day was asked again on a pause alone, in this session."""
        self._set_aside: dict[str, str] = {}
        """Each package whose update stopped at a stock its rule set aside, by that Task."""
        self._lists: set[object] = set()
        """What was run to settle the index's list this session: each once."""
        self._unpublished = False
        """Whether a list whose companies stayed still waits to be published, its day ended."""
        self._list_answer: Mapping[str, object] = {}
        """What the last step that settled nothing of the index's list was answered."""
        self._list_held: dict[str, object] | None = None
        """The publication refused at each of its pauses, told until it is made."""
        self._earlier: dict[str, dict[str, object]] = {}
        """The strategies an earlier day still open holds back, each by its refused attempt."""
        self._refusals: dict[str, dict[str, object]] = {}
        """Each strategy's last refused attempt, until its day runs or the next session begins."""

    @property
    def manifest(self) -> ResearchWorkspaceManifest:
        """The admitted workspace declaration, whose rows the setting stands over."""
        return self._manifest

    @manifest.setter
    def manifest(self, value: ResearchWorkspaceManifest) -> None:
        with self._authority:
            self._manifest = value

    def settings(self) -> ResearchUpdateAutomationSettings | None:
        """Walk committed settings lineage to its exact latest admitted record.

        Returns:
            Latest settings or None without settings.

        Raises:
            ValueError: Parent lineage is broken or cyclic.
        """
        lineage = self._lineage()
        return lineage[-1] if lineage else None

    def _lineage(self) -> list[ResearchUpdateAutomationSettings]:
        """Every setting saved, oldest first."""
        lineage: list[ResearchUpdateAutomationSettings] = []
        seen: set[str] = set()
        parent = None
        while (value := self.index.open(_AUTOMATION_SETTINGS, _after(parent))) is not None:
            if value.previous_hash != parent or value.content_hash in seen:
                raise ValueError("research_update.automation_lineage_invalid")
            seen.add(value.content_hash)
            lineage.append(value)
            parent = value.content_hash
        return lineage

    def ran(self, task_id: UUID) -> str | None:
        """The strategy whose day the schedule ran under this Task; None for another's Task.

        A cycle holds the lock from its run to that run's record, so the Task's own worker, first
        to ask, waits here for the record.
        """
        with self._lock:
            return self.ledger.scheduled(self.ledger.attributed(task_id))

    def standing(self, package: str) -> dict[str, str] | None:
        """The setting a strategy's day decides under now, by its hash; None once the person
        turned it off, dropped the strategy or has to approve it again."""
        value = self.settings()
        if (
            value is None
            or value.approval is None
            or package not in value.package_ids
            or what_moved(value, self.manifest)
        ):
            return None
        return {"settings_hash": value.content_hash}

    @contextmanager
    def deciding(self, package: str) -> Iterator[dict[str, str] | None]:
        """`standing`, held while what it decides is recorded: a person who turns the schedule
        off waits for the entry being written, and nothing more is decided once that returns."""
        with self._authority:
            yield self.standing(package)

    def index_yes(self) -> IndexYes | None:
        """The person's yes that covers the index's own changes, while the schedule runs on it."""
        value = self.settings()
        if value is None or not value.enabled or what_moved(value, self.manifest):
            return None
        given = value.for_the_index
        return None if given is None else IndexYes(given.recorded_at, value.content_hash)

    def take_index_changes(self, relayed: Mapping[str, object] | None) -> None:
        """Keep the person's yes to the index's later changes, for as long as the schedule runs."""
        with self._lock:
            value = self.settings()
            if value is not None and value.enabled and value.for_the_index is None:
                self._commit(value, index_approval=_approval(self.clock(), relayed))

    def approvals(self) -> dict[str, tuple[tuple[str, ...], datetime]]:
        """Every setting that was the person's yes, by its hash: its strategies and its time."""
        return {
            value.content_hash: (value.package_ids, value.approval.recorded_at)
            for value in self._lineage()
            if value.approval is not None
        }

    def _owed(
        self, package: str, settings: ResearchUpdateAutomationSettings
    ) -> dict[str, dict[str, object]]:
        """What a day about to be admitted owes the person of the schedule, by message: that a
        stopped schedule goes on again, and, where the yes that turned it on was asked without
        it, what its days may settle. Each is owed until a day the schedule ran has been published.
        """
        owed: dict[str, dict[str, object]] = {}
        if settings.resumed_from is not None:
            owed["schedule_goes_on_again"] = {}
        rule = self.manifest.data_decision_rule or DataDecisionRule()
        yes = settings.approval
        untold = yes is not None and (yes.earlier_release or yes.daily)
        if untold and rule.max_cases and rule.max_population_share:
            owed["schedule_decides"] = {
                "cases": rule.max_cases,
                "share": f"{rule.max_population_share:.0%}",
            }
        said = owed and any(self.ran(day) == package for day in self.published(package))
        return {} if said else owed

    def held_by_earlier_days(self) -> dict[str, dict[str, object]]:
        """The refused attempt of each strategy whose schedule waits for an earlier open day.

        Returns:
            Each refusal by its strategy, naming the open day and its Task's own step; empty
            while the schedule is off or has to be approved again.
        """
        with self._lock:
            value = self.settings()
            if value is None or not value.enabled or what_moved(value, self.manifest):
                return {}
            return dict(self._earlier)

    def refused_days(self) -> dict[str, dict[str, object]]:
        """Each strategy whose day the schedule could not run, by its last attempt.

        Returns:
            When it was asked and the refusal it met, by strategy; empty while the schedule is off.
            A service started since has not asked yet, and learns it as it asks the day again.
            Where the day ran and the list it read could not be published, that refusal.
        """
        with self._lock:
            held, value = self._list_held, self.settings()
            packages = () if held is None or value is None else value.package_ids
            return {**{one: dict(held or {}) for one in packages}, **self._refusals}

    def readback(self) -> dict[str, object]:
        """Read scheduling status, admission, last attempt and maintenance failure.

        Returns:
            Disabled/enabled/reapproval/failure state, settings and next due time, with what
            moved where they ask for reapproval; source and fit authority remain ungranted.
        """
        with self._lock:
            value = self.settings()
            moved = what_moved(value, self.manifest) if value is not None and value.enabled else []
            return {
                "status": "DISABLED"
                if value is None or not value.enabled
                else (
                    "AUTOMATION_CHECK_FAILED"
                    if self.host.last_error_code is not None
                    else "ENABLED_SERVICE_LIFETIME"
                    if not moved
                    else "SETTINGS_REAPPROVAL_REQUIRED"
                ),
                **({"changed": moved} if moved else {}),
                "settings": None
                if value is None
                else value.model_dump(mode="json", exclude={"rows", "approval"}),
                "next_due_at": None
                if self._next_due is None or self.host.last_error_code is not None
                else self._next_due.isoformat(),
                "failure_code": self.host.last_error_code,
                "last_attempt_in_service": self._last_attempt,
                "last_attempts": dict(self._attempts),
                "refused_days": self.refused_days(),
                "source_or_fit_authority_granted": False,
                "detail": (
                    "Runs only while this Local Web service is running. Closing the browser "
                    "is safe; exiting the service stops scheduling. "
                    "Existing admitted Tasks may finish."
                ),
            }

    def configure(
        self,
        *,
        enabled: bool,
        package_ids: tuple[str, ...],
        chosen_by: Literal["HUMAN", "INSTALLED_AGENT"],
        relayed: Mapping[str, object] | None = None,
    ) -> dict[str, object]:
        """Commit an explicit installed-package selection and arm service-lifetime scheduling.

        Args:
            enabled: Whether scheduling is enabled.
            package_ids: Explicit selected installed packages.
            chosen_by: Declared human or installed-agent chooser.
            relayed: The person's yes as an agent relayed it; None from the page's own switch.

        Returns:
            Current scheduling readback after exact settings reuse or commit.

        Raises:
            ValueError: Service is closing or a selected package is not installed.
        """
        with self._lock:
            if self._closing:
                raise ValueError("research_update.service_closing")
            if not set(package_ids) <= set(self.installed):
                raise ValueError("research_update.automation_package_not_installed")
            old, chosen = self.settings(), tuple(sorted(set(package_ids)))
            rows, approval = daily_rows(self.manifest, chosen), None
            if enabled and chosen_by == "HUMAN":
                approval = _approval(self.clock(), relayed)
            if (
                old is None
                or (old.enabled, old.package_ids, old.rows) != (enabled, chosen, rows)
                or (old.approval is None) != (approval is None)
            ):
                self._commit(
                    old,
                    enabled=enabled,
                    package_ids=chosen,
                    chosen_by=chosen_by,
                    rows=rows,
                    approval=approval,
                    resumed_from=None,
                )
            elif self.host.last_error_code is None:
                return self.readback()
            self._arm(self.clock() if enabled else None)
            self._pending = list(chosen) if enabled else []
            self._attend_afresh()
            return self.readback()

    def set_capital(self, package: str, capital_usd: float) -> dict[str, object]:
        """Change one installed book's liquidity input without arming or reapproving a schedule."""
        with self._lock:
            if self._closing:
                raise ValueError("research_update.service_closing")
            if package not in self.installed:
                raise ValueError("research_update.automation_package_not_installed")
            old = self.settings()
            capitals = {} if old is None else dict(old.capital_usd_by_package)
            if capitals.get(package, 0.0) != capital_usd:
                if capital_usd:
                    capitals[package] = float(capital_usd)
                else:
                    del capitals[package]
                self._commit(old, chosen_by="HUMAN", capital_usd_by_package=capitals)
            return self.readback()

    def _commit(self, old: ResearchUpdateAutomationSettings | None, **changes: object) -> None:
        """Commit the setting that follows `old`: what it held, with these changes."""
        kept: dict[str, object] = (
            {"enabled": False, "package_ids": (), "rows": daily_rows(self.manifest, ())}
            if old is None
            else old.model_dump(exclude={"content_hash"})
        )
        if "rows" in changes:
            kept.pop("workspace_manifest_hash", None)
        previous = None if old is None else old.content_hash
        values = {**kept, **changes, "previous_hash": previous}
        if "approval" in changes:
            # A new yes to the schedule ends none to the index's own changes; its stop does.
            values["index_approval"] = old.for_the_index if old and values["enabled"] else None
        value = ResearchUpdateAutomationSettings.create(**values)
        with self._authority:
            self.index.commit(_AUTOMATION_SETTINGS, _after(previous), value)

    def _without_the_stopped(self, value: ResearchUpdateAutomationSettings) -> None:
        """Take the strategies the person has stopped off the schedule. The others go on under the
        yes they were given, over the very rows it was given on: one that moved still asks again.
        A schedule none is left on stays as it was, until another strategy takes it over."""
        bound = {row.strategy_package_id for row in self.manifest.decision_updates or ()}
        gone = {
            package
            for package, held in (value.rows or {}).items()
            if held.get("decision_updates") and package not in bound
        }
        stay = tuple(package for package in value.package_ids if package not in gone)
        if not gone or not stay:
            return
        kept = {
            package: held for package, held in (value.rows or {}).items() if package not in gone
        }
        self._commit(value, package_ids=stay, rows=kept)
        self._go_on(stay)

    def _go_on(self, packages: tuple[str, ...], begun: str | None = None) -> None:
        """Cycle a schedule that changed, with nothing said of a strategy that is off it or of an
        earlier account of the one that has `begun`."""
        self._attempts = {
            package: held
            for package, held in self._attempts.items()
            if package in packages and package != begun
        }
        self._pending = list(packages)
        self._attend_afresh()
        self._arm(self.clock())

    def follow(self) -> None:
        """Move the schedule as the person's own stop or start of a strategy does: off the one
        stopped, and to the one that took it over, as they said yes to.

        The manifest's row names the very setting their yes moved. It is moved once, only while
        that setting is still the newest: a later choice of theirs stands, and a second call, or
        a Host started again after a stop between the two writes, comes to the same end.
        """
        with self._lock:
            value = self.settings()
            rows = self.manifest.decision_updates or ()
            taken = next(
                (
                    (row.strategy_package_id, row.takeover)
                    for row in rows
                    if row.takeover is not None
                    and value is not None
                    and row.takeover.schedule == value.content_hash
                ),
                None,
            )
            if value is None or not value.enabled:
                return
            if taken is None:
                return self._without_the_stopped(value)
            package, takeover = taken
            runs = {row.strategy_package_id for row in rows if row.closes_after is None}
            packages = tuple(sorted((set(value.package_ids) & runs) | {package}))
            self._commit(
                value,
                package_ids=packages,
                chosen_by="HUMAN",
                rows=daily_rows(self.manifest, packages),
                approval=_approval(takeover.approved_at, takeover.relayed),
                resumed_from=None,
            )
            self._go_on(packages, package)

    def follow_soon(self) -> None:
        """Have the schedule read the person's answer again, at once and on its own thread.

        It takes no lock of the schedule's: who calls it may hold the goals' store, in which a
        cycle records its day under that lock.
        """
        self._read.clear()
        self._called.set()  # before the due time, which a cycle that arms meanwhile sets again
        self.wake.set_next_due(self.clock())
        self.wake.event.set()

    def answer_read(self, timeout: float) -> bool:
        """Whether a cycle has read the person's answer since it last changed, waited for."""
        return self._read.wait(timeout)

    def said_on(self) -> str | None:
        """The one line that ends a first use whose yes turned the schedule on; none until then."""
        if not self._read.wait(_SAID_SECONDS):
            return None
        body = self.readback()
        if body["status"] != "ENABLED_SERVICE_LIFETIME" or body["next_due_at"] is None:
            return None
        return str(worded("first_use.daily_update_on")).format(
            when=moment_text(str(body["next_due_at"]))
        )

    def _heed(self) -> None:
        """Do what the person answered their first use's one question.

        Their yes turns the schedule on for what runs, once their first use is over. It is taken
        once and under its own time: one that a setting already holds, or that is older than
        their last choice of the schedule, is not taken. Their stop turns off the schedule that
        stands on it. What cannot be read or written now is tried again; the cycle goes on.
        """
        self._called.clear()
        self._again = None
        if self._first_use is None:
            return
        try:
            yes = self._first_use.given()
            if yes is not None and self._untaken(yes):
                self._again = self._first_use.busy_until()
            with self._lock:
                self._daily_yes(self._first_use, None if self._again else yes)
        except (ValueError, OSError, KeyError):
            self._again = self.clock() + _LOOK_AGAIN

    def _daily_yes(self, first_use: FirstUseYes, yes: ScheduleApproval | None) -> None:
        """Turn the schedule on by a first use's daily yes, or off by their stop to it."""
        value = self.settings()
        given = value.approval if value is not None and value.enabled else None
        packages: tuple[str, ...] = ()
        if given is not None and given.daily and first_use.stopped():
            yes = None
        else:
            rows = self.manifest.decision_updates or ()
            runs = {row.strategy_package_id for row in rows if row.closes_after is None}
            packages = tuple(sorted(runs & set(self.installed)))
            if yes is None or not packages or self._closing or not self._untaken(yes):
                return
        self._commit(
            value,
            enabled=yes is not None,
            package_ids=packages,
            chosen_by="HUMAN",
            rows=daily_rows(self.manifest, packages),
            approval=yes,
            resumed_from=None,
        )
        self._pending = list(packages)
        self._attend_afresh()

    def _untaken(self, yes: ScheduleApproval) -> bool:
        """Whether no setting was made under the person's yes and it is newer than their last
        choice of the schedule. A capital they declared is no choice of it."""
        chosen = None
        for before, now in pairwise([None, *self._lineage()]):
            assert now is not None
            if now.approval is not None and now.approval.recorded_at == yes.recorded_at:
                return False
            if now.capital_usd_by_package == (before.capital_usd_by_package if before else {}):
                chosen = now
        return chosen is None or self._chosen_at(chosen) < yes.recorded_at

    def _chosen_at(self, value: ResearchUpdateAutomationSettings) -> datetime:
        """When a setting was chosen: its yes's own time, else when its record was written."""
        if value.approval is not None:
            return value.approval.recorded_at
        record = self.index.path(_AUTOMATION_SETTINGS.index, _after(value.previous_hash))
        return datetime.fromtimestamp(record.stat().st_mtime, UTC)

    def _attend_afresh(self) -> None:
        """Forget what earlier cycles attended.

        The next cycle reads each package's update from its durable Tasks again, its plan
        answering one that waits.
        """
        self._schedule_version += 1
        self._round = None
        self._watched.clear()
        self._retry.clear()
        self._after.clear()
        self._set_aside.clear()
        self._earlier.clear()
        self._refusals.clear()
        self._unpublished, self._list_held = False, None

    def _arm(self, value: datetime | None) -> None:
        self._next_due = value
        self.wake.set_next_due(min((at for at in (value, self._again) if at), default=None))
        if self._called.is_set():  # set since this cycle read the answer: due still, not lost
            self.wake.set_next_due(self.clock())
        self.wake.event.set()

    def start(self) -> None:
        """Start the maintenance host and catch up from admitted settings and durable tasks."""
        with self._lock:
            self.follow()  # a swap whose Host stopped before the schedule moved
            value, now = self.settings(), self.clock()
            if value is not None and value.enabled:
                changes: dict[str, object] = {}
                sealed, moved = value.workspace_manifest_hash, what_moved(value, self.manifest)
                if sealed and only_others_joined(sealed, value.package_ids, self.manifest):
                    # An earlier release's setting, whose own rows are as they were when it was
                    # saved: the person's choice is kept over those alone, before any of them
                    # moves. One that release had stopped takes the next session, never one it
                    # missed.
                    changes["rows"] = daily_rows(self.manifest, value.package_ids)
                    if moved:
                        changes["resumed_from"] = min(
                            s for s, at in _ready_sessions(now) if at > now
                        )
                if value.approval is None and (changes or not moved):
                    # Their yes to it, which from now on also lets the rule settle a day's issues.
                    changes |= {"approval": given} if (given := self._given_earlier(value)) else {}
                if changes:
                    self._commit(value, **changes)
                    value = self.settings()
            if value is not None and value.enabled and not what_moved(value, self.manifest):
                self._pending = list(value.package_ids)
                self._attend_afresh()
                self._arm(self.clock())  # Catch up from durable Tasks, not a remembered date.
            if self._first_use is not None:
                self.follow_soon()  # a yes or a stop whose Host stopped before it was followed
            self.host.start()
            self.held_host.start()
            self._started = True
        if self._resume is not None:
            self._resume()

    def _given_earlier(self, value: ResearchUpdateAutomationSettings) -> ScheduleApproval | None:
        """The person's yes to a setting an earlier release saved without it.

        Their words are a Goal's record of the one relay that turned this very setting on. Where
        the schedule was turned on more than once, no record says which yes was the last: none.
        """
        turned_on = [
            now
            for before, now in pairwise([None, *self._lineage()])
            if now is not None
            and now.enabled
            and (before is None or (before.enabled, before.package_ids) != (True, now.package_ids))
        ]
        if not turned_on or turned_on[-1].chosen_by != "HUMAN":
            return None
        decision = decision_hash(
            {
                "operation": "RESEARCH_UPDATE_AUTOMATION_CONFIGURE",
                "automation_enabled": True,
                "automation_package_ids": value.package_ids,
            }
        )
        said = [
            entry["relayed"]
            for goal_id in (self.ledger.goal_ids() if len(turned_on) == 1 else ())
            for entry in self.ledger.attributed(goal_id)
            if entry.get("operation") == "RESEARCH_UPDATE_AUTOMATION_CONFIGURE"
            and isinstance(entry.get("relayed"), Mapping)
            and cast("Mapping[str, object]", entry["relayed"]).get("decision_hash") == decision
        ]
        relayed = cast("Mapping[str, object] | None", said[-1] if said else None)
        return _approval(self.clock(), relayed, earlier_release=True)

    def close(self, *, timeout: float | None) -> bool:
        """Disarm scheduling and wait for the maintenance host within the declared bound.

        Args:
            timeout: Optional stop timeout; None waits for complete stop after the initial bounded
                wait.

        Returns:
            Whether the maintenance host stopped.
        """
        self._closing = True
        self._arm(None)
        self.held_wake.set_next_due(None)
        if not self._started:
            return True
        quiet = self.held_host.close(timeout=5.0 if timeout is None else timeout)
        quiet = self.host.close(timeout=5.0 if timeout is None else timeout) and quiet
        if not quiet and timeout is None:
            self.held_host.wait_stopped()
            self.host.wait_stopped()
            quiet = True
        return quiet

    def keeps_host(self, goals: GoalApplication) -> bool:
        """Retain only current held work or an admitted, armed automation wake."""
        with self._lock:
            pending, running, goal = self._held is not None, self._held_running, self.held_goal
            armed = self._next_due is not None
        if running:
            return True
        if pending:
            head = goals.store.head(goal) if goal is not None else None
            if goal is None or (head is not None and head.state == "OPEN"):
                return True
            self.hold(None, None, goal)
        value = self.settings()
        return (
            armed and value is not None and value.enabled and not what_moved(value, self.manifest)
        )

    @property
    def has_held_work(self) -> bool:
        """Whether a held update is pending or still admitting its Task.

        Returns:
            True through the callback-to-dispatcher handoff, under the owner lock.
        """
        with self._lock:
            return self._held is not None or self._held_running

    def hold(
        self, at: datetime | None, run: Callable[[], object] | None, goal: UUID | None = None
    ) -> None:
        """Hold the first use's dated update until its information is available; run it once.

        It carries out the person's own named request, so the daily automation's setting does not
        gate it, and it never arms the daily schedule.
        None disarms only that Goal's pending hold; a claimed callback stays owned.
        """
        with self._lock:
            if run is None and goal != self.held_goal:
                return
            self._held = (at, run) if at is not None and run is not None else None
            self.held_goal = goal
            self.held_wake.set_next_due(at if run is not None else None)
        self.held_wake.event.set()

    def _run_held(self) -> None:
        with self._lock:
            held, self._held = self._held, None
            if held is not None and (self._closing or held[0] > self.clock()):
                self._held, held = held, None
            self._held_running = held is not None
            # The wake's due time is the hold's own: one taken leaves none past due to spin on.
            self.held_wake.set_next_due(None if self._held is None else self._held[0])
        if held is not None:
            try:
                held[1]()
            except Exception:
                with self._lock:
                    if self._held is None and not self._closing:
                        # Kept and due, so the worker's backoff runs it again; never dropped.
                        self._held = held
                        self.held_wake.set_next_due(held[0])
                raise
            finally:
                with self._lock:
                    self._held_running = False
                if self._again is not None:
                    self.follow_soon()  # the first use's update no longer waits

    def command_completed(self) -> None:
        """Wake once the dispatcher's queue is idle.

        The remaining packages are cycled then, and the updates the automation attends: one it
        admitted or resumed is read then.
        """
        with self._lock:
            self._idles += 1
            # A refused package is owed this event, never a cycle due now: cycled at once, two
            # refused packages would alternate forever.
            self._pending += [p for p in self._after if p not in self._pending]
            self._after.clear()
            if (self._pending or self._watched or self._unpublished) and not self._closing:
                self._arm(self.clock())
            if self._again is not None and not self._closing:
                self.follow_soon()  # what its first use started may have ended

    def _turn(self) -> None:
        """One wake: what the person answered first, then the schedule's own cycle."""
        self._heed()
        try:
            self._cycle()
        finally:
            if not self._called.is_set():
                self._read.set()

    def _cycle(self) -> None:
        with self._lock:
            settings, manifest_hash = self.settings(), self.manifest.manifest_hash
            if (
                self._closing
                or settings is None
                or not settings.enabled
                or what_moved(settings, self.manifest)
            ):
                self._arm(None)
                return
            watched = dict(self._watched)
            schedule_version = self._schedule_version
        # The updates earlier cycles admitted or resumed, read now the worker is idle.
        reads = {
            package: self.execute(
                PortfolioResearchOperationRequest(
                    operation="RESEARCH_UPDATE_READBACK", task_id=UUID(task_id)
                )
            )
            for package, task_id in watched.items()
        }
        with self._lock:
            if self._closing or self._schedule_version != schedule_version:
                return
            now = self.clock()
            ready = _ready_sessions(now)
            latest = max((session for session, at in ready if at <= now), default=None)
            first = settings.resumed_from
            if first is not None and (latest is None or latest < first):
                self._arm(min(at for _, at in ready if at > now))
                return
            for package, read in reads.items():
                self._settle(package, watched[package], read, latest)
            # One led on to the Task in its place is read at once: that one may have ended too.
            led = any(self._watched.get(p, task) != task for p, task in watched.items())
            stops = _STOPPED | {"DEFERRED"}
            ended = bool(reads) and not self._watched
            ended = ended and stops.isdisjoint(str(read.get("status")) for read in reads.values())
            if latest is not None and latest != self._round:
                # A session's data is ready: every package is owed its cycle.
                self._round = latest
                self._set_aside.clear()  # its own plan, never the stopped day's again
                self._lists.clear()
                self._unpublished, self._list_held = False, None
                self._pauses.clear()
                self._refusals.clear()
                # What a replaced one still owes settles after them, on the data they brought.
                due = (*settings.package_ids, *self._closing_ones())
                self._pending += [p for p in due if p not in self._pending]
            # A deferred update is resumed once its retry time has passed, and a refused day is
            # asked again after its pause.
            owed = [
                p for p, at in sorted(self._retry.items(), key=lambda item: item[1]) if at <= now
            ]
            for package in owed:
                del self._retry[package]
            self._pending += [p for p in owed if p not in self._pending]
            due_at = min([min(at for _, at in ready if at > now), *self._retry.values()])
            self._arm(now if led else due_at)
            package, idles = self._pending.pop(0) if self._pending else "", self._idles
            self._after = [p for p in self._after if p != package]
            self._retry.pop(package, None)
        if not package:
            # The days have just ended well: a list whose companies stayed is published now.
            if (ended or self._unpublished) and self._index_owes() == "PUBLICATION":
                self._publishes_the_list(latest, schedule_version)
            return
        with self._kept(package, idles, schedule_version):
            if self._index_owes() and self._settles_the_list(latest, schedule_version):
                return self._next_on_its_list(package, idles)
            plan = self.execute(
                PortfolioResearchOperationRequest(
                    operation="RESEARCH_UPDATE_PLAN",
                    strategy_package_id=package,
                )
            )
            if plan.get("failure_code") == INDEX_CHANGE_FIRST and self._settles_the_list(
                plan.get("plan_hash"), schedule_version, plan
            ):
                return self._next_on_its_list(package, idles)
        with self._lock:
            # Disabling while PLAN is opening artifacts prevents admission.
            if self._closing or self._schedule_version != schedule_version:
                return
            result = plan
            self._earlier.pop(package, None)
            if _before(plan, first):
                # An earlier day still open answers for the strategy: it is the person's to finish
                # or cancel, never the schedule's to run. It is read at each idle until it ends. One
                # that only other work had moved is offered by its own plan, and waits as it does.
                waits = cast("dict[str, str]", plan.get("in_flight") or {})
                waits = waits or {"task_id": str(plan["replaces_task_id"])}
                result = {
                    **refused(f"research_update.date_behind_update:{plan['target_session']}"),
                    "next_requests": {
                        **_in_flight_task_step({"in_flight": waits}),
                        "plan": {
                            "operation": "RESEARCH_UPDATE_PLAN",
                            "strategy_package_id": package,
                        },
                    },
                }
                self._earlier[package] = result
                self._watched[package] = waits["task_id"]
            elif plan.get("status") == "PLANNED" and self.manifest.manifest_hash == manifest_hash:
                with self._kept(package, idles, schedule_version):
                    result = self._run(package, plan, settings)
            asked = {"observed_at": now.isoformat(), "outcome": result}
            self._last_attempt = {
                "strategy_package_id": package,
                "settings_hash": settings.content_hash,
                **asked,
            }
            self._attempts[package] = self._last_attempt
            self._refusals.pop(package, None)
            if _refused(result):
                words = refusal_words(str(result.get("failure_code")))
                self._refusals[package] = {**asked, "outcome": {**words, **result}}
            if result.get("task_id"):
                self._watched[package] = str(result["task_id"])
            elif self.manifest.manifest_hash != manifest_hash:
                # The manifest moved under this plan, as when another strategy is activated: the
                # package is owed a cycle on the one that stands, never the next session's.
                self._pending.insert(0, package)
            elif result.get("retry_after_at"):
                # Its deferred update, refused before its retry time, is resumed then.
                at = datetime.fromisoformat(str(result["retry_after_at"]))
                self._retry[package] = at
                if self._next_due is None or at < self._next_due:
                    self._arm(at)
            elif _refused(result) and package not in self._earlier:
                self._owe(package, idles)
            if self._pending and not result.get("task_id"):
                self._arm(self.clock())

    def _settles_the_list(
        self, once: object, version: int, plan: Mapping[str, object] | None = None
    ) -> bool:
        """Whether a data update now settles the index's list, so the day is planned on the list
        it leaves once the worker is idle: the reading a change waits for, or the change itself.

        Args:
            once: What it is run for, each run once a session: a stopped one leaves the day to its
                own plan, which names what stopped it; a refused one is asked again with the day.
            version: The schedule's as the cycle began; one the person changed since runs nothing.
            plan: The data update a refused day offered; a new one is planned without it.
        """
        if once in self._lists or not self.runs_on_the_list():
            return False
        step = _LIST_STEP.set(True)
        try:
            planned = plan or self.execute(
                PortfolioResearchOperationRequest(operation="DATA_UPDATE_PLAN")
            )
            with self._lock:
                if self._closing or self._schedule_version != version:
                    return False
            self._list_answer = planned
            if planned.get("plan_hash") is None:
                return False
            sent = self.execute(
                PortfolioResearchOperationRequest(
                    operation="DATA_UPDATE_RUN", update_plan_hash=str(planned["plan_hash"])
                )
            )
        finally:
            _LIST_STEP.reset(step)
        self._list_answer = sent
        if sent.get("task_id") is None:
            return False
        self._lists.add(once)
        return True

    def _publishes_the_list(self, latest: date | None, version: int) -> None:
        """Publish a list whose companies stayed. Where other work holds it, it is owed until that
        ends: asked again at the next idle, and after a pause as a refused day is (`_owe`)."""
        with self._lock:
            self._unpublished = True  # before it is asked: an idle meanwhile wakes the next cycle
        if self._settles_the_list(latest, version) or latest in self._lists:
            with self._lock:
                self._unpublished, self._list_held = False, None
            return
        with self._lock:
            if self._schedule_version != version or self._closing:
                return
            now = self.clock()
            if self._pauses[_LIST] < _PAUSES:
                self._pauses[_LIST] += 1
                at = now + _LOOK_AGAIN
                if self._next_due is None or at < self._next_due:
                    self._arm(at)
                return
            cause = self._list_answer.get("failure_code") or self._list_answer.get("status")
            code = f"{LIST_NOT_PUBLISHED}:{latest}"
            outcome = {**refusal_words(code), **refused(code), "cause": cause}
            self._list_held = {"observed_at": now.isoformat(), "outcome": outcome}

    def _next_on_its_list(self, package: str, idles: int) -> None:
        """The day is planned next, on the list its data update leaves: once that ends, or now
        where it ended before this was written (`idles`, as the day began)."""
        with self._lock:
            self._pending.insert(0, package)
            if self._idles != idles:
                self._arm(self.clock())

    def runs_on_the_list(self) -> bool:
        """Whether a strategy of the schedule runs on the list the workspace's data update keeps:
        a workspace keeps one, and the setting is sealed over the very update that keeps it."""
        value = self.settings()
        if value is None or not value.enabled or what_moved(value, self.manifest):
            return False
        rows = self.manifest.decision_updates or ()
        running = {row.strategy_package_id for row in rows if row.closes_after is None}
        return not running.isdisjoint(value.package_ids)

    @contextmanager
    def _kept(self, package: str, idles: int, schedule_version: int) -> Iterator[None]:
        """An operation that raises leaves the day owed as a refusal does, and the strategies
        behind it their turn after the worker's backoff; a schedule changed meanwhile owes only
        what it names itself."""
        try:
            yield
        except Exception:
            with self._lock:
                if self._schedule_version == schedule_version and not self._closing:
                    self._owe(package, idles)
                    if self._pending:
                        self._arm(self.clock())
            raise

    def _owe(self, package: str, idles: int) -> None:
        """A refused day is owed again, whatever refused it, never left to the next session.

        What refused it ends as a rule with the work under way, so it is asked at the next idle,
        or at once where that idle came while it was planned (`idles`, as the plan began). What
        no Task ends, as a file held for a moment, passes by itself: it is asked again after a
        pause too, a bounded number of times a session.
        """
        if self._idles != idles:
            self._pending.append(package)
            return
        self._after.append(package)
        if self._pauses[package] < _PAUSES:
            self._pauses[package] += 1
            at = self._retry[package] = self.clock() + _LOOK_AGAIN
            if self._next_due is None or at < self._next_due:
                self._arm(at)

    def _run(
        self,
        package: str,
        plan: Mapping[str, object],
        settings: ResearchUpdateAutomationSettings,
    ) -> dict[str, object]:
        """Run a strategy's planned day, recorded in its Task's ledger where the schedule runs it.

        A day planned again after its rule set a stock aside runs only where the plan is the
        stopped day's own but for that stock; else it stays stopped, as its own stop names.
        """
        digest = str(plan["update_plan_hash"])
        if (stopped := self._set_aside.get(package)) is not None:
            excluded = self.ledger.set_aside(self.ledger.attributed(UUID(stopped)))
            if not self._continues(UUID(stopped), digest, excluded):
                del self._set_aside[package]
                return {"status": "BLOCKED", "failure_code": _MEMBERSHIP_CHANGED}
        owed = self._owed(package, settings)
        result = self.execute(
            PortfolioResearchOperationRequest(
                operation="RESEARCH_UPDATE_RUN", update_plan_hash=digest
            )
        )
        if not _refused(result):  # a refused one is asked again, as the same day
            self._set_aside.pop(package, None)
        if result.get("status") == "ADMITTED":  # its own, or a stopped one it took up: not joined
            task, session = UUID(str(result["task_id"])), plan.get("target_session")
            again = self.ledger.schedule_admission(self.ledger.attributed(task), session)
            self.ledger.attribute(
                task,
                {
                    "recorded_at": self.clock().isoformat(),
                    "operation": "RESEARCH_UPDATE_RUN",
                    "status": "ADMITTED",
                    "task_id": str(result["task_id"]),
                    "authority": SCHEDULE,
                    "strategy_package_id": package,
                    "settings_hash": settings.content_hash,
                    "session": session,
                    **({"notices": owed} if owed and again is None else {}),
                    **({} if stopped is None else {"continues": stopped}),
                },
            )
        return result

    def _settle(
        self, package: str, task_id: str, read: dict[str, object], latest: date | None
    ) -> None:
        """Settle an update this automation admitted or resumed, read once the worker is idle.

        Still on its way or not readable, it is read again; deferred, it is resumed at its retry
        time; published short of the latest ready session, that session is planned at once;
        stopped, its words name the way on and the next ready session plans again. Stopped at a
        stock its own rule set aside, it is planned once more at once, and so is a day other work
        overtook, as often as a refused day is asked again on a pause: planned beside the update
        that moved the data, it is refused or overtaken once more inside that one bound, and an
        idle asks again however often. An earlier open day it only waited for has ended once it
        neither moves nor waits: the newest due session is planned at once. Where another update
        took its place that one is watched from here on: a day is done by what is published,
        never by a link.
        """
        ways = cast("dict[str, dict[str, str]]", read.get("next_requests") or {})
        if "successor" in ways and self._watched.get(package) == task_id:
            self._watched[package] = ways["successor"]["task_id"]
            return
        status = read.get("status")
        if status in _MOVING | {"REFUSED"} or self._watched.get(package) != task_id:
            return
        if package in self._earlier:
            if status != "DEFERRED":
                del self._watched[package], self._earlier[package]
                self._pending += [package] if package not in self._pending else []
            return
        del self._watched[package]
        if status == "DEFERRED":
            retry = read.get("retry_after_at")
            if retry is not None:
                self._retry[package] = datetime.fromisoformat(str(retry))
            return
        if status == "BLOCKED" and read.get("failure_code") == _MEMBERSHIP_CHANGED:
            entries = self.ledger.attributed(UUID(task_id))
            if self.ledger.set_aside(entries) and not any("continues" in e for e in entries):
                self._set_aside[package] = task_id
                self._pending += [package] if package not in self._pending else []
            return
        if status == "BLOCKED" and read.get("failure_code") in OVERTAKEN:
            if self._pauses[package] < _PAUSES and package not in self._pending:
                self._pauses[package] += 1
                self._pending.append(package)
            return
        update = read.get("update")
        target = update.get("target_session") if isinstance(update, dict) else None
        if (
            status not in _STOPPED
            and target is not None
            and latest is not None
            and date.fromisoformat(str(target)) < latest
            and package not in self._pending
        ):
            self._pending.append(package)


_LOOK_AGAIN: Final = timedelta(minutes=10)
"""When an answer that could not be followed yet is read again, if nothing wakes it before."""
_SAID_SECONDS: Final = 2.0
"""How long the answer that ends a first use waits for the schedule to have read the yes."""


class FirstUseYes:
    """What the schedule reads of the first use that asked the person to be kept up to date."""

    def __init__(self, host: _Host) -> None:
        """Read through the Host's operations; nothing is read before a call."""
        self._host = host

    def given(self) -> ScheduleApproval | None:
        """Their latest yes to that question while it stands: from the network's opening, which
        its record writes last, until they act on the network again. The question of 0.2.16 and
        earlier promised the network alone, so its yes is none."""
        for asked in self._host.goals.store.decisions.standing(("network.daily_updates",)):
            kept = asked.request
            if kept["choice"] != "approve" or not asks_who_reads(kept):
                return None
            relayed: dict[str, object] = {"question": kept["words"]}
            if kept["road"] == "conversation":
                relayed |= {"words": asked.said, "relayed_at": kept["answered_at"]}
                relayed |= {"agent_vendor": asked.vendor, "agent_session": asked.session}
            return _approval(datetime.fromisoformat(kept["answered_at"]), relayed)
        return None

    def stopped(self) -> bool:
        """Whether the network is not the person's own on: their stop, and never another yes to
        a network already on."""
        workspace, now = self._host.workspace_session.workspace, self._host.dispatcher.clock()
        return standing_access(workspace, enabled=True, now=now) is None

    def busy_until(self) -> datetime | None:
        """When to look again at a first use that is still at work; None once it is over: ended
        by any way, with its dated update and its review ended too."""
        host, goals = self._host, self._host.goals
        goal = goals.first_use()
        if goal is None:
            return None
        if goals.first_use_delegation(goal)["active"]:
            return goals.delegation_ends(goal)
        host.close_delegation(goal)
        road = first_use_review_road(goals.store.first_use_attributed(goal.goal_id))
        review = None if road is None else host.roads.ledger.read(road)
        automation, registry = host.automation, host.workspace_session.task_control_registry
        held = automation is not None and automation.has_held_work and goal.state == "OPEN"
        if (
            held
            or (review is not None and review.ended is None)
            or registry.pending_task_for_kind(ADVANCEMENT_TASK_KIND) is not None
        ):
            return host.dispatcher.clock() + _LOOK_AGAIN
        return None


def relayed_yes(
    request: PortfolioResearchOperationRequest, at: datetime
) -> dict[str, object] | None:
    """The person's yes a request relays, with the agent it came through; None for their own."""
    said, provenance = request.person_confirmation, REQUEST_PROVENANCE.get()
    if said is None or provenance is None:
        return None
    return {
        "question": said.question,
        "shown": said.shown,
        "words": said.words,
        "relayed_at": at.isoformat(),
        "agent_vendor": provenance.vendor,
        "agent_session": provenance.session,
    }


def _approval(
    at: datetime, relayed: Mapping[str, object] | None, *, earlier_release: bool = False
) -> ScheduleApproval:
    """A yes given now, or one an earlier release was given, with only what was said then."""
    return ScheduleApproval(
        recorded_at=at,
        relayed=None
        if relayed is None
        else {name: str(relayed[name]) for name in _RELAYED if relayed.get(name)},
        earlier_release=earlier_release,
    )


def planned_again(
    updates: DecisionAdvancementApplication,
    stopped: UUID,
    plan_hash: str,
    set_aside: Collection[str],
) -> bool:
    """Whether a new plan is a stopped day's own again, but for these listings.

    Args:
        updates: The dated updates' owner, which holds both sealed plans.
        stopped: The day that stopped as the membership it was planned for changed.
        plan_hash: The new plan.
        set_aside: The listings the rule quarantined under the stopped day.

    Returns:
        Whether the two sealed plans are one day (`same_day`).
    """
    task = updates.session.task_control_registry.task(stopped)
    old, new = updates.prepare(str(planned(task, "content_hash"))), updates.prepare(plan_hash)
    return same_day(old, new, updates.data.members, set_aside)


class _Host(Protocol):
    """What the first use's update reads and acts through: the Host's operations."""

    @property
    def goals(self) -> GoalApplication: ...

    @property
    def dispatcher(self) -> LocalBackgroundDispatcher: ...

    @property
    def workspace_session(self) -> WorkspaceApplicationSession: ...

    @property
    def automation(self) -> ResearchUpdateAutomation | None: ...

    @property
    def roads(self) -> Roads: ...

    def close_delegation(self, goal: Goal) -> None: ...

    def execute(
        self, request: PortfolioResearchOperationRequest, *, caller: Any = ...
    ) -> dict[str, object]: ...


def dated_plan(
    plan: Callable[[str, date | None], dict[str, object]],
    request: PortfolioResearchOperationRequest,
    now: datetime,
) -> dict[str, object]:
    """Plan an update and name the positions it yields by their trade date and as-of close.

    The market's form: positions are named by the session they are entered on, the trade date,
    and decided at the close before it, their as-of. A named date (`positions_date`) is planned
    through its as-of session, as the first use plans its date (`target_sessions`); with none the
    latest completed close is the as-of, and the next session is the date. A named date is never
    answered with another date's plan: an update still on its way for the book refuses it. With
    none, such an update for an earlier close answers, naming the latest close and its plan.
    """
    package = str(request.strategy_package_id)
    offer: dict[str, object] = {"operation": "RESEARCH_UPDATE_PLAN", "strategy_package_id": package}
    latest = {"update": {"operation": "RESEARCH_UPDATE_READBACK", "strategy_package_id": package}}
    named = _named_date(request, now, offer)
    if named is not None and "status" in named:
        return named
    through = request.observed_through if named is None else str(named["formation_session"])
    try:
        answer = plan(package, None if through is None else date.fromisoformat(through))
    except ValueError as error:
        code = str(error)
        if code == "research_update.target_before_publication":
            return {**refused(code), "next_requests": latest}
        if code in {
            "research_update.day_changing",
            "market_data_ops.universe_manifest_publish_pending",
        }:
            fields = {k: getattr(request, k) for k in ("observed_through", "positions_date")}
            same = {**offer, **{k: v for k, v in fields.items() if v is not None}}
            return {**refused(code), "next_requests": {"plan": same}}
        if named is None or code != "research_update.target_not_completed":
            raise
        timing: dict[str, object] = {
            k: named[k] for k in ("information_available_at", "reading") if k in named
        }
        dated = {**offer, "positions_date": request.positions_date}
        return {**refused(code), **timing, "next_requests": {"plan": dated}}
    target = answer.get("target_session")
    if named is not None and target is not None and target != through:
        return _behind(answer, str(target), str(through), offer, request, latest)
    later = answer.get("latest_session")
    if through is None and isinstance(target, str) and isinstance(later, str):
        answer = _with_later_plan(answer, package, later)
        next_requests = cast("dict[str, object]", answer["next_requests"])
        next_requests.update(_in_flight_task_step(answer))
        first = "Follow this one's Task to its end" if "in_flight" in answer else "Run this one"
        answer["detail"] = (
            f"This is the update for the {target} close, and it has not finished. The {later} "
            f"close comes after it. {first}, then send the plan for {later}."
        )
    found = named or _as_of(target)
    if found is None or answer.get("status") == "REFUSED":
        return answer
    entry, as_of = found["entry_session"], found["formation_session"]
    return {
        **answer,
        "positions_for": {
            "trade_date": entry,
            "as_of_session": as_of,
            "as_of_close_at": found["information_cutoff_at"],
            "reading": f"These are the {entry} positions: decided at the {as_of} close, entered "
            f"at the {entry} open.",
        },
    }


def _behind(
    answer: dict[str, object],
    target: str,
    through: str,
    offer: dict[str, object],
    request: PortfolioResearchOperationRequest,
    latest: Mapping[str, object],
) -> dict[str, object]:
    """Refuse a named date another update owns, with that update's Task's own way on.

    A date after the owner's close is planned once the owner ends; a date before it needs no
    new plan, since its positions stand in what the book publishes.
    """
    way = _in_flight_task_step(answer)
    if through < target:
        return {
            **refused(f"research_update.date_before_update:{target}"),
            "next_requests": {**latest, **way},
        }
    dated = {**offer, "positions_date": request.positions_date}
    return {
        **refused(f"research_update.date_behind_update:{target}"),
        "next_requests": {**way, "plan": dated},
    }


def _in_flight_task_step(answer: Mapping[str, object]) -> dict[str, object]:
    """Offer the active Task's status, or the recovery view of one that stopped."""
    owner = cast("dict[str, str]", answer.get("in_flight") or {})
    task_id = owner.get("task_id")
    moving = owner.get("lifecycle") not in STOPPED_STATES
    return (
        {}
        if task_id is None
        else {"task": {"operation": "STATUS" if moving else "TASK_RECOVERY", "task_id": task_id}}
    )


def _with_later_plan(answer: dict[str, object], package: str, latest: str) -> dict[str, object]:
    """Keep the current answer's offers beside the plan for the later settled session."""
    offered = cast("dict[str, object]", answer.get("next_requests") or {})
    return {
        **answer,
        "latest_session": latest,
        "next_requests": {
            **offered,
            "plan": {
                "operation": "RESEARCH_UPDATE_PLAN",
                "strategy_package_id": package,
                "observed_through": latest,
            },
        },
    }


def finished_update_way(read: dict[str, Any], now: datetime) -> dict[str, Any]:
    """Offer the latest settled session from the live read of an older publication."""
    update = read.get("update")
    package = read.get("strategy_package_id")
    target = update.get("target_session") if isinstance(update, dict) else None
    if not isinstance(target, str) or not isinstance(package, str):
        return read
    latest = latest_settled_us_session(now).isoformat()
    return _with_later_plan(read, package, latest) if target < latest else read


def _named_date(
    request: PortfolioResearchOperationRequest, now: datetime, offer: dict[str, object]
) -> dict[str, object] | None:
    """The sessions of the date a plan names, or its refusal with the plan for a lawful date."""
    if request.positions_date is None:
        return None
    if request.observed_through is not None:
        dated = {**offer, "positions_date": request.positions_date}
        return {**refused("research_update.date_and_through"), "next_requests": {"plan": dated}}
    try:
        named = date.fromisoformat(request.positions_date)
    except ValueError:
        return refused("research_update.date_invalid")
    reading = target_sessions(named, now, for_preparation=True, held=False)
    code = str(reading.get("failure_code") or "")
    if not code:
        return reading
    nearest = str(reading["nearest_date"])
    kind = code.removeprefix("first_use.")  # its date rule, worded for a plan
    return {
        **refused(f"research_update.{kind}:{nearest}"),
        "next_requests": {"plan": {**offer, "positions_date": nearest}},
    }


def _as_of(target: object) -> dict[str, object] | None:
    """The trade date an undated plan's as-of close yields, as `target_sessions` reads one."""
    if not isinstance(target, str):
        return None
    with suppress(ValueError, KeyError, LookupError, StopIteration):
        as_of = date.fromisoformat(target)
        schedule = planned_local_qa_schedule(as_of, as_of + timedelta(days=14))
        point = next(p for p in schedule if p.formation_session == as_of)
        return {
            "entry_session": point.entry_session.isoformat(),
            "formation_session": as_of.isoformat(),
            "information_cutoff_at": point.formation_close_at.isoformat(),
        }
    return None


def first_update(
    host: _Host,
    activated: dict[str, object],
    provenance: RequestProvenance | None,
    *,
    held: UUID | None = None,
) -> dict[str, object]:
    """The activated strategy's first update, admitted in the activation's own act.

    For the first use's own strategy (`first_use_serves`), the person's activation and its agent's
    alike plan the update for its named date while its goal delegates; for any other, and with none
    open, for the latest completed session. Its run is admitted at once, so neither waits on the
    other. The first use's is recorded under it, whose lead's goal wait sees
    it end, and the Host wakes a Codex lead's session when it does. A named date whose information
    is not yet available is held until it is (`ResearchUpdateAutomation.hold`) and then run once,
    recorded under the goal while it stays open (`held`); the delegation still ends on time. The
    first use's review road starts on the activated book first, admitted or held update alike,
    and is handed the update once it is admitted. A strategy file has no book to read before its
    first positions: its road starts on the update that makes them.
    """
    if held:
        first_use = host.goals.store.head(held)
        if getattr(first_use, "state", None) != "OPEN":
            return {}
    else:
        first_use = host.goals.first_use()
    live = None
    if first_use is not None and (held or host.goals.first_use_delegation(first_use)["active"]):
        from .first_use_road import first_use_serves  # lazy: a start beside an open first use

        under = None if provenance is None else provenance.goal_id
        if held or first_use_serves(host, first_use, activated, under):
            live = first_use
    named = None if live is None else live.declaration.target_date
    scope = (
        REQUEST_PROVENANCE.set(
            replace(provenance or RequestProvenance(), goal_id=str(live.goal_id))
        )
        if live is not None
        else None
    )
    run, dated, road, road_refused = None, None, None, None
    try:
        if live is not None and held:
            road = first_use_review_road(host.goals.store.attributed(live.goal_id))
        elif live is not None:
            road, road_refused = _road_or_why(host, activated, live.goal_id)
        dated = None if named is None else target_sessions(named, host.dispatcher.clock())
        plan = host.execute(
            PortfolioResearchOperationRequest(
                operation="RESEARCH_UPDATE_PLAN",
                strategy_package_id=str(activated["strategy_package_id"]),
                observed_through=None if dated is None else str(dated["formation_session"]),
            )
        )
        run = (
            host.execute(
                PortfolioResearchOperationRequest(
                    operation="RESEARCH_UPDATE_RUN",
                    update_plan_hash=str(plan["update_plan_hash"]),
                )
            )
            if plan.get("status") == "PLANNED"
            else None
        )
        admitted = None if run is None else run.get("task_id")
        if admitted and road is not None:
            road_refused = host.roads.given(road, {"update_task_id": str(admitted)})
        elif admitted and live is not None and not activated.get("book_task_id"):
            road, road_refused = _road_or_why(host, activated, live.goal_id, str(admitted))
    except (ValueError, OSError, KeyError) as error:
        # A date outside the calendar or an owner's refusal leaves the activation standing.
        failure = located_failure(error, "research_update.refused")
        plan = {"status": "REFUSED", **failure, **explain(str(failure["failure_code"]))}
    finally:
        if scope is not None:
            REQUEST_PROVENANCE.reset(scope)
    plan = _held_until(host, activated, provenance, plan, dated, live)
    task = None if run is None else run.get("task_id")
    if task and live is not None:
        _wake_codex(host, live.goal_id, str(task))
    offered = dict(cast(dict[str, object], activated.get("next_requests") or {}))
    offered |= update_offers(offered.pop("update", None), named, task)
    if road is not None:
        offered["review"] = {"operation": "ROAD_RUN", "road_id": road}
    kept: tuple[str, ...] = ("status", "target_session", "update_plan_hash", "failure_code")
    kept += ("detail", "next_action", "next_requests", "held_until", "reading", "positions_for")
    return {
        "update": {
            "plan": {key: plan[key] for key in kept if key in plan},
            **({"run": run} if run is not None else {}),
            **({"review_road": road_refused} if road_refused is not None else {}),
        },
        "next_requests": offered,
    }


def _held_until(
    host: _Host,
    activated: dict[str, object],
    provenance: RequestProvenance | None,
    plan: dict[str, Any],
    dated: dict[str, object] | None,
    live: Any,
) -> dict[str, Any]:
    """The plan, held when its named date's information is not yet available: the update runs
    once at that time, and the goal's ledger keeps the hold for a Host that starts again."""
    code = str(plan.get("failure_code") or "").partition(":")[0]
    if code != "research_update.target_not_completed" or dated is None or live is None:
        return plan
    at = datetime.fromisoformat(str(dated["information_available_at"]))
    if host.automation is None or at <= host.dispatcher.clock():
        return plan
    run = partial(first_update, host, activated, provenance, held=live.goal_id)
    host.automation.hold(at, run, live.goal_id)
    held = {"package": str(activated["strategy_package_id"]), "at": str(at)}
    if folder := activated.get("bundle_directory"):
        held["bundle_directory"] = str(folder)
    host.goals.store.attribute(live.goal_id, {"held_update": held})
    return {**plan, "held_until": at.isoformat(), "reading": dated.get("reading")}


def resume_first_use_review(host: _Host) -> dict[str, str] | None:
    """The review a resumed first use goes on with, by its package and folder: the one its ended
    delegation stopped, started again on the activated book in the same folder, under the new
    goal's own delegated network. It is handed the date's update already admitted; with none,
    that date is planned as at the activation (`first_update`). A step the stopped road is in
    the middle of finishes first, so the two never walk together.

    A session that may only read goes on with its open review the same way, resumed or not: its
    next step is then its answer's own.

    None where the first use was not activated, its review is published or the person stopped
    the network.
    """
    goals = host.goals
    goal = goals.first_use()
    if goal is None or not goals.first_use_delegation(goal)["active"]:
        return None
    earlier = first_use_review_road(goals.store.first_use_attributed(goal.goal_id))
    own = first_use_review_road(goals.store.attributed(goal.goal_id))
    state = None if earlier is None else host.roads.ledger.read(earlier)
    sent = REQUEST_PROVENANCE.get()
    if state is None or not (
        (sent is not None and sent.reads_only)
        or any(RESUMES in e for e in goals.store.attributed(goal.goal_id))
    ):
        return None
    activated = {key: state.inputs[key] for key in _ACTIVATED if key in state.inputs}
    if own is None and state.ended is None:
        host.roads.cancel(state.road_id)
        state = host.roads.ledger.read(state.road_id) or state
    if own is None and state.ended == "CANCELLED":
        requester = REQUEST_PROVENANCE.get() or RequestProvenance()
        token = REQUEST_PROVENANCE.set(replace(requester, goal_id=str(goal.goal_id)))
        try:
            host.execute(
                PortfolioResearchOperationRequest(
                    operation="NETWORK_ACCESS_SET", network_enabled=True
                ),
                caller="EXTERNAL_AUTOMATION",
            )
            if (update := state.inputs.get("update_task_id")) is None:
                first_update(host, dict(activated), REQUEST_PROVENANCE.get())
            else:
                road = _review_road(host, dict(activated), goal.goal_id, str(update))
                if road is not None and activated.get("book_task_id"):
                    host.roads.given(road, {"update_task_id": str(update)})
        finally:
            REQUEST_PROVENANCE.reset(token)
        own = first_use_review_road(goals.store.attributed(goal.goal_id))
    if own is None or own not in host.roads.ledger.unended():
        return None
    folder = host.workspace_session.workspace / str(activated["bundle_directory"])
    package = str(activated["strategy_package_id"])
    return {"strategy_package_id": package, "bundle_directory": str(folder)}


_ACTIVATED: Final = ("strategy_package_id", "book_task_id", "bundle_directory")
"""What a first use's review road was given at the activation."""


def _road_or_why(
    host: _Host, activated: dict[str, object], goal_id: UUID, update: str | None = None
) -> tuple[str | None, dict[str, Any] | None]:
    """`_review_road`, or why it was refused: the update stands, so that is said and not lost."""
    try:
        return _review_road(host, activated, goal_id, update), None
    except (ValueError, OSError, KeyError) as error:
        return None, located_failure(error, "road.refused")


def _review_road(
    host: _Host, activated: dict[str, object], goal_id: UUID, update: str | None = None
) -> str | None:
    """The first use's review road on the activated book, approved by the Host at the activation,
    before its update is admitted or while it is held, as the goal's requester and under its
    delegation, so neither the agent nor the person starts it. It prepares in the folder the
    activation named, else the first use's own. Its first step waits on the Evidence install the
    Host admitted at the book run's result (`first_use_evidence.install_at_book`), handed over as
    a late input; the book's Evidence and Analysts then run, and its date step holds until the
    Host hands it the admitted update (`Roads.given`) and that update's Task ends, so the review
    reads the date's positions only once their publication is committed. The goal's ledger names
    the road, which a first-use stop cancels. With the network not allowed (the person's own
    stop), none is approved: the review stays the agent's to start.

    A strategy file starts with no book, so its road reads the positions of its first `update`,
    and takes the Evidence they need by itself; with neither there is nothing to read yet.
    """
    from alphalattice.interface.local_application.client import (  # lazy: activation only
        first_use_review,
    )

    from .first_use_evidence import evidence_install_of  # lazy: activation only

    workspace = host.workspace_session.workspace
    if not network_access(workspace, now=host.dispatcher.clock()).allowed:
        return None
    folder = activated.get("bundle_directory")
    package = str(activated["strategy_package_id"])
    book = activated.get("book_task_id")
    if not book and update is None:
        return None
    document = first_use_review(
        package,
        None if folder is None else str(folder),
        book=str(book) if book else None,
        update=None if book else update,
    )
    install = evidence_install_of(host.goals.store.first_use_attributed(goal_id))
    # The road is the goal's session's (a held update's own request names none): its person
    # questions and bundles are that session's, as the agent's own approval would make them.
    sender = REQUEST_PROVENANCE.get() or RequestProvenance(goal_id=str(goal_id))
    if sender.session is None and (named := sessions_of(host.goals.store.attributed(goal_id))):
        sender = replace(sender, vendor=named[0]["vendor"], session=named[0]["session_id"])
    token = REQUEST_PROVENANCE.set(sender)
    try:
        answer = host.roads.run(
            road=document["road"],
            given={**document["road_inputs"], **({"evidence_install": install} if install else {})},
            road_id=None,
            decision=None,
            checkpoint=None,
            wake=None,
            wait_seconds=_APPROVE_SECONDS,
            caller="EXTERNAL_AUTOMATION",
        )
    finally:
        REQUEST_PROVENANCE.reset(token)
    road = answer.get("road_id")
    if road is None:
        raise ValueError(str(answer.get("failure_code") or "road.refused"))
    host.goals.store.attribute(goal_id, {"review_road": str(road)})
    return str(road)


_APPROVE_SECONDS: Final = 0.001
"""The approval's own wait: the road walks on the wake thread, so the activation never waits."""


def _wake_codex(host: _Host, goal_id: UUID, task: str) -> None:
    """Register the Codex lead's wake on the admitted update, as a goal's session holds it."""
    read = command(
        {"operation": "STATUS", "task_id": task}, prefix=entry(host.workspace_session.workspace, ())
    )
    for session in sessions_of(host.goals.store.attributed(goal_id)):
        # A wake not registered leaves the admitted update to its offered status read.
        with suppress(ValueError, OSError):
            if agent_app(session["vendor"]).supports_wake:
                host.workspace_session.task_control_registry.register_wake(
                    UUID(task),
                    session["session_id"],
                    str(read),
                    observed_at=host.dispatcher.clock(),
                )


def resume_held(host: _Host) -> None:
    """At Host start, hold the first use's dated update again while its goal is open.

    The goal's ledger names the held package; the update's own plan reuses what already ran, so
    holding it again never admits it twice.
    """
    first = host.goals.first_use()
    if first is None or first.state != "OPEN" or host.automation is None:
        return
    entries = host.goals.store.attributed(first.goal_id)
    held = [cast(dict[str, str], e["held_update"]) for e in entries if "held_update" in e]
    if held:
        activated: dict[str, object] = {"strategy_package_id": held[-1]["package"]}
        if folder := held[-1].get("bundle_directory"):
            activated["bundle_directory"] = folder
        at = max(datetime.fromisoformat(str(held[-1]["at"])), host.dispatcher.clock())
        run = partial(first_update, host, activated, None, held=first.goal_id)
        host.automation.hold(at, run, first.goal_id)


def require_service_operation(operation: str, caller: str) -> None:
    """Keep service automation within its existing admitted operation set."""
    if caller != "SERVICE_AUTOMATION" or operation in SERVICE_OPERATIONS:
        return
    if operation not in LIST_OPERATIONS or not _LIST_STEP.get():
        raise ValueError("research_update.automation_operation_not_admitted")
