"""The strategy-judge operation and its Task: a file entered, judged, and its scorecard read.

A request reads the checked file by its name, enters it on the ledger and answers with the
standing scorecard of the same bytes, or with the Task that judges them. The Task judges only
under the running try the ledger's `start` gives it, so a request, a recovered Task and any later
road all need an entry. A stop leaves the try open and its answers kept; what the file itself did
wrong ends the try, with a scorecard that says it.

A model's file is judged by the same request, under the same ledger: which of the two a name is
follows from the folder its file is in. What differs stands in `_JUDGES`.
"""

from __future__ import annotations

import shutil
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from itertools import count
from operator import attrgetter, itemgetter
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, ClassVar, Final, Literal, NamedTuple, Protocol, Self
from uuid import UUID

from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.domain_contracts.domain.errors import WorkspaceSecurityError
from alphalattice.capabilities.domain_contracts.environment import package_versions
from alphalattice.control.product_host.composition import strategy_documents
from alphalattice.control.product_host.composition.data_question import (
    bring_written,
    names_told,
)
from alphalattice.control.product_host.composition.local_web_query import named
from alphalattice.control.product_host.composition.plain_refusals import (
    NO_LIST_YET,
    no_list_yet,
    refused,
)
from alphalattice.control.product_host.composition.research_workspace import (
    read_research_workspace_manifest,
)
from alphalattice.control.product_host.composition.result_standing import holdout_reading
from alphalattice.control.product_host.composition.strategy_documents import CATEGORY
from alphalattice.control.product_host.composition.strategy_scorecards import (
    beside_its_question,
    file_called,
    kept_file,
    kept_line,
    rule_said,
    search_reading,
    version_names,
)
from alphalattice.control.product_host.composition.task_kinds import STRATEGY_JUDGE_TASK_KIND
from alphalattice.control.product_host.limits.owner_limits import limits_now
from alphalattice.control.product_host.publication.goals import (
    opened_by_host,
)
from alphalattice.control.product_host.research_authoring import earlier_strategy_tries
from alphalattice.control.product_host.research_authoring.feature_activations import (
    workspace_feature_catalog,
)
from alphalattice.control.product_host.scripts import runs
from alphalattice.control.product_host.verdicts.index_days import index_beside_judged
from alphalattice.control.task_control.authored_file import (
    AuthoredFile,
    Kind,
    identity,
    kept,
    refusal_words,
)
from alphalattice.control.task_control.contracts import (
    ResearchGoal,
    ResearchPlan,
    StageFailureCause,
    TaskEvidence,
    TaskInputEnvelope,
    TaskLifecycle,
    TaskRecord,
    TaskReplan,
    TaskSafeProjection,
    WorkItemDefinition,
)
from alphalattice.control.task_control.file_exam import source_of
from alphalattice.control.task_control.file_list import FORMS, Form, read_list
from alphalattice.control.task_control.model_file import MODEL, ModelFile
from alphalattice.control.task_control.runner import (
    MEMORY_ALLOCATION_REFUSED,
    StageDisposition,
    StageExecutionResult,
)
from alphalattice.control.task_control.strategy_authoring import EXAMPLE, came_from
from alphalattice.control.task_control.strategy_child import ENDED, MACHINES, SLOW
from alphalattice.control.task_control.strategy_file import (
    STRATEGY,
    StrategyFile,
    require_past_days,
)
from alphalattice.control.task_control.strategy_guard import MEMORY, StrategyRefused
from alphalattice.control.task_control.strategy_learning import TOO_LARGE
from alphalattice.control.workspace_runtime.content_store import (
    full_content_proof,
)
from alphalattice.control.workspace_runtime.paths import make_confined_parents, resolve_confined
from alphalattice.foundation.data_layer import experiences, history, scripts
from alphalattice.foundation.data_layer.history_entries import studies as finished_studies
from alphalattice.foundation.data_layer.history_file_research import (
    Research,
    ResearchTry,
    files_of,
    parent_result,
    research,
    researched,
)
from alphalattice.foundation.data_layer.history_file_results import (
    FileResult,
    ScoresResult,
    StandingResult,
    StrategySource,
    file_result,
    first_entered,
    judged_earlier,
    newest_try,
    open_year,
    prior_source,
    record_failure,
    record_result,
    record_year,
    strategy_entries,
    strategy_sources,
    year_opened,
    year_seen,
    year_shown,
)
from alphalattice.foundation.data_layer.history_file_tries import (
    Claim,
    Considered,
    FileEntry,
    FileFault,
    RunningTry,
    SearchEntry,
    VersionKey,
    enter,
    entry_of,
    is_version_of,
    join,
    ledger,
    open_tries,
    said_in_scripts,
    start,
    tries_told,
    versions_held,
    versions_shown,
)
from alphalattice.foundation.data_layer.history_work_facts import work_facts
from alphalattice.foundation.data_layer.tables import looks
from alphalattice.foundation.feature_engine.runtime.dated_days import (
    MEMBERS_KNOWN,
    REFERENCE_NOT_IN,
)
from alphalattice.foundation.feature_engine.runtime.file_lists import NOT_HELD
from alphalattice.foundation.feature_engine.runtime.strategy_day_export import (
    open_until,
    was_exported,
)
from alphalattice.foundation.feature_engine.runtime.strategy_days import (
    LIST,
    closed_sessions,
    lived_days,
    sessions_held,
)
from alphalattice.foundation.market_data_ops.storage import world_reads
from alphalattice.interface.local_application import goal_history
from alphalattice.interface.local_application.cli_contract import REQUEST_PROVENANCE, entry, worded
from alphalattice.interface.local_application.dispatcher import CommandAdmission
from alphalattice.interface.local_application.failure_codes import public_failure
from alphalattice.interface.local_application.message_catalog import catalog_words, filled
from alphalattice.interface.local_application.portfolio_research_fields import (
    STRATEGY_JUDGE_ENTRY_FIELDS,
)
from alphalattice.interface.local_application.record_report import short, spoken, work_name
from alphalattice.interface.local_application.request_offers import join as command_line
from alphalattice.interface.local_application.request_offers import shell
from alphalattice.interface.local_application.strategy_page import strategy_name
from alphalattice.interface.local_application.strategy_page import worded as catalog_word
from alphalattice.interface.local_application.web import LocalWebError
from alphalattice.investment.portfolio_strategy_lab.application import model_trial, strategy_trial
from alphalattice.investment.portfolio_strategy_lab.application.dated_trial import YEARS_NOT_IN
from alphalattice.investment.portfolio_strategy_lab.application.files_before import (
    Earlier,
    LedDays,
    before_it,
    led_days,
)
from alphalattice.investment.portfolio_strategy_lab.application.list_trial import (
    entered_list,
    still_the_same,
)
from alphalattice.investment.portfolio_strategy_lab.application.strategy_book import LastBook
from alphalattice.investment.portfolio_strategy_lab.application.strategy_fits import Learned
from alphalattice.investment.portfolio_strategy_lab.reporting import (
    model_scorecard,
    strategy_scorecard,
)
from alphalattice.investment.portfolio_strategy_lab.reporting.beside_a_word import Since
from alphalattice.investment.portfolio_strategy_lab.reporting.strategy_lead import Word
from alphalattice.investment.portfolio_strategy_lab.reporting.study_tries import (
    measured,
    read_studies,
)
from alphalattice.investment.portfolio_strategy_lab.reporting.under_limits import (
    limits_met,
    limits_words,
)
from alphalattice.investment.risk_research.experiments.contracts import RISK_RETURN_PREPARATION_KIND
from alphalattice.kernel.clock import own_day, utc_now
from alphalattice.kernel.identity import (
    blake3_filename,
    canonical_json,
    identity_blake3,
    tagged_blake3,
)
from alphalattice.kernel.telemetry import resolved_input
from alphalattice.markets import market

if TYPE_CHECKING:
    from alphalattice.control.product_host.publication.goals import GoalStore
    from alphalattice.control.task_control.contracts import (
        TaskExecution,
        TaskExecutionCompatibility,
    )
    from alphalattice.foundation.data_layer.history_file_tries import TableRead
    from alphalattice.foundation.data_layer.log import HostLog
    from alphalattice.interface.local_application.goals import Goal

    from .application_session import WorkspaceApplicationSession
    from .goals import GoalApplication
    from .operation_route_families import WorkspaceOperationCall

KEPT_IN: Final = ".judging"
"""Where an open try keeps its answers, in its file's folder by its id, until it ends."""
_HOST: Final = ("host", "host")
EXAMPLE_IDEA: Final = (
    "The companies of the Nasdaq-100 that rose most over the last year, its last month left out,"
    " go on rising for a while."
)
EXAMPLE_CHANCE: Final = 0.4
"""The example's idea, and how likely we think it is to lead its own list over the years it is
judged on."""
COMPARED: Final = 5
"""The most tries one comparison holds."""
_FAULTS: Final = {
    SLOW: FileFault.OVER_TIME,
    MEMORY: FileFault.OVER_MEMORY,
    TOO_LARGE: FileFault.OVER_MEMORY,
}


class Judge(NamedTuple):
    """How one kind of file is judged and its scorecard read."""

    kind: Kind[Any]
    version: int
    costs: dict[str, int]
    """What a trade costs; a model holds nothing."""
    judge: Callable[..., dict[str, Any]]
    result: Callable[[dict[str, Any], str], FileResult | ScoresResult]
    read_scorecard: Callable[..., dict[str, Any]]
    read_try: Callable[..., dict[str, Any]]
    stands_beside: Callable[[Mapping[str, Any], Since], dict[str, Any]]
    deliverable: str
    summary: str

    @property
    def contract(self) -> str:
        """What a recovery is bound to: the judge that began the try."""
        said = canonical_json({STRATEGY_JUDGE_TASK_KIND: self.version} | self.named)
        return tagged_blake3(identity_blake3(said.encode()))

    @property
    def named(self) -> dict[str, str]:
        """How a request or a scorecard says its kind: a strategy's says none."""
        return {} if self.kind is STRATEGY else {"kind": self.kind.noun}


_JUDGES: Final = {
    judge.kind.noun: judge
    for judge in (
        Judge(
            STRATEGY,
            strategy_trial.JUDGE,
            {"bps_per_side": strategy_trial.COST_BPS_PER_SIDE},
            strategy_trial.judge_try,
            strategy_trial.file_result,
            strategy_scorecard.read_scorecard,
            strategy_scorecard.read_try,
            strategy_scorecard.stands_beside,
            "StrategyScorecard",
            "Judge a strategy's file over the past beside holding its own list.",
        ),
        Judge(
            MODEL,
            model_trial.JUDGE,
            {},
            model_trial.judge_model,
            model_trial.model_result,
            model_scorecard.read_scorecard,
            model_scorecard.read_try,
            model_scorecard.stands_beside,
            "ModelScorecard",
            "Judge a model's file by how its scores ranked the returns that followed.",
        ),
    )
}


def judge_of(said: Mapping[str, Any]) -> Judge:
    """The judge of what a request, a Task's input or a scorecard is of."""
    return _JUDGES[said.get("kind", STRATEGY.noun)]


class _Host(Protocol):
    @property
    def workspace_session(self) -> WorkspaceApplicationSession: ...
    @property
    def dispatcher(self) -> Any: ...


class _Sets(Protocol):
    """The owner of the sets of versions, which stands on this module."""

    def judging(self) -> dict[str, UUID]: ...
    def waiting(self, goal: str, /) -> set[VersionKey]: ...
    def asked(
        self, call: WorkspaceOperationCall[Any], names: Sequence[str], /
    ) -> dict[str, Any]: ...


class _Years(Protocol):
    """The owner of the years behind a first use."""

    def way_on(self) -> dict[str, Any]:
        """What a judgement that lacks them is told."""
        ...


class _Operations(_Host, Protocol):
    """What the route reads of the Host's operations, which bind this module's owner."""

    @property
    def judge_task(self) -> StrategyJudgeCommand: ...
    @property
    def set_task(self) -> _Sets: ...
    @property
    def years_behind(self) -> _Years: ...
    @property
    def goals(self) -> GoalApplication: ...


class Declared(NamedTuple):
    """What a kind of Task over one try is, the same for each of them."""

    stage: str
    input: str
    goal: str
    deliverable: Callable[[Judge], str]
    summary: Callable[[Judge], str]
    stopped: str
    """The code of a stop no other names."""

    def ids(self, kind: str) -> tuple[str, str, str]:
        """Its verifier's name, and its verifier and its workflow by their hashes."""
        verifier = f"{kind}.{self.stage}"
        by_hash = (
            tagged_blake3(identity_blake3(canonical_json([name]).encode()))
            for name in (verifier, self.stage)
        )
        return (verifier, *by_hash)


class StrategyJudgeCommand:
    """Judge one entered file on a Task worker."""

    command_kind = task_kind = STRATEGY_JUDGE_TASK_KIND
    replans = (TaskReplan(task_kind=STRATEGY_JUDGE_TASK_KIND, admitting="STRATEGY_JUDGE"),)
    declared = Declared(
        "judge",
        "strategy-judge",
        "JUDGE_STRATEGY_FILE",
        attrgetter("deliverable"),
        attrgetter("summary"),
        "strategy_judge.stopped",
    )
    waits_for_years: ClassVar[frozenset[str]] = frozenset({YEARS_NOT_IN, REFERENCE_NOT_IN})
    """The stops that prices of the list's earlier years end."""

    def __init__(self, host: _Host, entered: Mapping[str, str] | None = None) -> None:
        """Bind the workspace, and the try and file a request entered."""
        self.host, self.entered = host, entered
        self.session = host.workspace_session
        self.clock = host.dispatcher.clock
        self._verifier, self._verifier_id, self._workflow_id = self.declared.ids(self.task_kind)

    def for_try(self, trial: str, file: AuthoredFile) -> Self:
        """Bind an entered try and its file."""
        named = _JUDGES[file.kind.noun].named
        return type(self)(self.host, {"trial": trial, "file": file.hash, **named})

    def under_way(self, trial: str, file: str) -> UUID | None:
        """The Task that judges this try now; None where none does, as for one that stopped."""
        for judge in _JUDGES.values():
            own = StrategyJudgeCommand(self.host, {"trial": trial, "file": file, **judge.named})
            envelope, _, plan = own._work()
            found = self.session.task_control_registry.duplicate_admission(
                input_envelope=envelope, plan=plan
            )
            if found is not None:
                return found.record.task_id
        return None

    def _work(self) -> tuple[TaskInputEnvelope, ResearchGoal, ResearchPlan]:
        """What the entered try's Task is: its input, what it is for and its one step."""
        assert self.entered is not None
        judge, declared = judge_of(self.entered), self.declared
        envelope = TaskInputEnvelope.create(
            task_kind=self.task_kind, input_schema_id=declared.input, payload=dict(self.entered)
        )
        goal = ResearchGoal.create(
            goal_kind=declared.goal,
            input_hash=envelope.input_hash,
            deliverable_kind=declared.deliverable(judge),
            summary=declared.summary(judge),
        )
        plan = ResearchPlan.create(
            goal_hash=goal.goal_hash,
            workflow_definition_hash=self._workflow_id,
            verifier_catalog_hash=self._verifier_id,
            work_items=(
                WorkItemDefinition.create(
                    stage_id=declared.stage, dependency_ids=(), verifier_id=self._verifier
                ),
            ),
        )
        return envelope, goal, plan

    def admit(self) -> CommandAdmission:
        """Admit the entered try; one already admitted joins its Task."""
        envelope, goal, plan = self._work()
        admission = self.session.task_control_registry.admit(
            input_envelope=envelope, goal=goal, plan=plan, observed_at=self.clock()
        )
        record = admission.record
        return CommandAdmission(
            task_id=record.task_id,
            lifecycle=record.lifecycle.value,
            joined=admission.duplicate_active,
        )

    def execute(self, task_id: UUID, *, expected_task_hash: str | None = None) -> None:
        """Dispatch or recover the Task through the workspace's runner."""
        task = self.session.task_control_registry.task(task_id)
        self.session.execute_admitted(task, self, self.clock, expected_task_hash)

    def compatibility(self, task: TaskRecord) -> TaskExecutionCompatibility:
        """Bind a recovery to the judge that began the try."""
        return self.session.workflow_compatibility(
            task, contract=judge_of(task.input.payload).contract, workflow=self._workflow_id
        )

    def execute_stage(
        self, *, task: TaskRecord, execution: TaskExecution, work_item: WorkItemDefinition
    ) -> StageExecutionResult:
        """Judge the try and keep its scorecard; a stop leaves both open."""
        try:
            digest = self._came_to(task.input.payload, work_item.stage_id)
        except MemoryError:
            return StageExecutionResult(
                StageDisposition.BLOCKED, failure_code=MEMORY_ALLOCATION_REFUSED
            )
        except (DataError, StrategyRefused, OSError) as error:
            if not isinstance(error, StrategyRefused):
                code = public_failure(error, self.declared.stopped)
                return StageExecutionResult(StageDisposition.BLOCKED, failure_code=code)
            seen = None
            if error.code == ENDED:  # said by the Host alone; any other may hold the file's words
                seen = StageFailureCause(exception_type=type(error).__name__, detail=error.detail)
            return StageExecutionResult(
                StageDisposition.BLOCKED, failure_code=error.code, failure_cause=seen
            )
        return StageExecutionResult(
            StageDisposition.READY,
            evidence=(
                TaskEvidence(
                    evidence_kind=self._verifier,
                    reference=f"playpen://{CATEGORY}/{digest}",
                    content_hash=digest,
                ),
            ),
        )

    def _came_to(self, payload: Mapping[str, Any], _stage: str) -> str:
        """What a step of the Task came to, by the name of the document that keeps it."""
        return self._judge(judge_of(payload), str(payload["trial"]), str(payload["file"]))

    def _judge(self, judge: Judge, trial: str, file: str, *, of_set: str | None = None) -> str:
        """Run the try to its end, as a version `of_set` where a set sent it, and answer with its
        scorecard's digest."""
        workspace, kind = self.session.workspace, judge.kind
        log, held = ledger()
        if (ended := file_result(log, trial)) is not None:  # stopped after it was kept
            return ended.scorecard
        checked = kept(resolve_confined(workspace, kind.checked), file, kind)
        entered = entry_of(log, trial)
        started: list[RunningTry] = []

        def begin() -> RunningTry:
            now = start(
                *(log, held, trial, file),
                judge=judge.version,
                costs=judge.costs,
                of_set=of_set,
                actor=_HOST,
            )
            started.append(now)
            return now

        held_rows = entered.params.get("tables", {})
        folder = make_confined_parents(workspace, f"{kind.folder}/{KEPT_IN}/{trial}/any").parent
        try:
            tables = tables_of(workspace, checked, held_rows)
            selected = read_list(checked.universe)
            scorecard = judge.judge(
                workspace,
                workspace_feature_catalog(
                    workspace, of=None if selected is None else selected.venue
                ),
                checked,
                entered,
                begin,
                folder,
                now_us=world_reads.cutoff(utc_now()),
                lived=lived_days(history.read_forward_record()),
                keep=self._publish,
                **tables,
            )
            opened: dict[str, LedDays | None] = {}
            if kind is STRATEGY:
                self._before(log, trial, scorecard, opened)  # here, so the log waits for no file
            with log.unit():  # of two judged at once, the later is set against the earlier
                if kind is STRATEGY:
                    scorecard = scorecard | self._before(log, trial, scorecard, opened)
                digest = self._publish(scorecard)
                record_result(log, held, trial, judge.result(scorecard, digest), actor=_HOST)
                if held_rows and _passed(judge, scorecard, file_result(log, trial)):
                    _tables().keep_for_good(held_rows)
        except (DataError, StrategyRefused) as error:
            if entry_of(log, trial).state == "registered":  # refused before a day of it was asked
                shutil.rmtree(folder)  # the next request reads the prices of its own day
                raise
            if isinstance(error, DataError) or error.code in MACHINES:
                raise
            if not started:
                raise
            digest = self._publish(_did_not_run(judge, checked, started[-1], error))
            fault = _FAULTS.get(error.code, FileFault.REFUSED_ANSWER)
            record_failure(log, held, trial, fault, digest, kind=kind.noun, actor=_HOST)
        shutil.rmtree(folder)
        return digest

    def _before(
        self, log: HostLog, trial: str, scorecard: dict[str, Any], opened: dict[str, LedDays | None]
    ) -> dict[str, Any]:
        """What the file adds to those the log has judged on its list by now, each scorecard read
        once into `opened`."""
        own = led_days(scorecard)
        assert own is not None  # a file that ran was judged on its days

        def days(kept: str) -> LedDays | None:
            try:
                return led_days(strategy_documents.read(self.session.workspace, kept))
            except (ValueError, LookupError, OSError):  # a copy may lack what was judged elsewhere
                return None

        earlier = []
        for one in judged_earlier(log, trial):
            assert one.scorecard is not None  # it has its verdict
            if one.scorecard not in opened:
                opened[one.scorecard] = days(one.scorecard)
            name = one.label or short(one.trial)
            earlier.append(Earlier(one.trial, name, opened[one.scorecard]))
        return {"before_it": before_it(own, earlier)}

    def open_the_year(
        self, trial: str, scorecard: str, list_revision: str
    ) -> tuple[str, dict[str, Any]]:
        """Take a judged try's run on through the prices kept from it, to the last session the
        workspace holds. Only the person's yes to putting it to work calls for it; the opening is
        marked before the first of those days, and a stopped run goes on from its kept answers.
        One that has ended there for the same version of its list is read back as it ended: no
        day of it is asked again. A yes on another version runs through them anew.

        Args:
            trial: The try, which has ended.
            scorecard: Its scorecard's digest.
            list_revision: The version of its list the yes was given on, which its document
                carries: the opening is that list's.

        Returns:
            The digest of the document that keeps it, and that document: `later_facts`, where the
            days were read from, as the scorecard says it, and what a file that learns had
            learned by the last of them, as its running book names it (`Learnt`).

        Raises:
            ValueError: `portfolio_update.file_run_ended_earlier`, when no holding has ended since.
            DataError: A day can no longer be read as it was known, or the list cannot be held.
            StrategyRefused: What the file did wrong, with the day it did it on.
        """
        workspace = self.session.workspace
        log, held = ledger()
        of = read_list(entry_of(log, trial).universe)
        through = sessions_held(workspace, of=None if of is None else of.venue)[1]
        listed = blake3_filename(list_revision).rpartition("-")[2][:12]
        folder = make_confined_parents(
            workspace, f"{STRATEGY.folder}/{KEPT_IN}/{trial}/{listed}/any"
        ).parent
        if (digest := year_shown(log, trial, through, list_revision)) is not None:
            document = self.later_days(digest)  # it had ended before this start
        else:
            document = self._opened(trial, scorecard, list_revision, through, folder)
            digest = self._publish(document)
            record_year(
                *(log, held, trial),
                through=through,
                list_revision=list_revision,
                document=digest,
                actor=_HOST,
            )
        shutil.rmtree(folder.parent)
        return digest, document

    def _opened(
        self, trial: str, scorecard: str, list_revision: str, through: date, folder: Path
    ) -> dict[str, Any]:
        """Run a try through the prices kept from it: what they came to, as it is kept."""
        from .strategy_file_daily import LEARNT, keep_learned  # lazy: only a start's own run

        workspace = self.session.workspace
        judged = strategy_documents.read(workspace, scorecard)
        last = LastBook.read(judged["last_book"])
        log, held = ledger()
        now_us = world_reads.cutoff(utc_now())
        lived = lived_days(history.read_forward_record())
        entered = entry_of(log, trial)
        of = read_list(entered.universe)
        catalog = workspace_feature_catalog(workspace, of=None if of is None else of.venue)
        if of is not None:
            strategy_trial.require_later_list(
                workspace, catalog, of, last, now_us=now_us, lived=lived
            )
        strategy = kept(resolve_confined(workspace, STRATEGY.checked), judged["file"], STRATEGY)
        tables = (
            _tables().of_the_day(self.host, strategy, trial, through, now_us)
            if strategy.tables
            else None
        )
        open_year(log, held, trial, after=last.session, through=through, actor=_HOST)
        before = judged.get("learned")
        gone = strategy_trial.go_on_to_now(
            workspace,
            catalog,
            strategy,
            last,
            folder,
            now_us=now_us,
            lived=lived,
            entered=entered,
            learned=None
            if before is None
            else Learned.read(strategy_documents.read(workspace, before["in_use"])),
            tables=tables,
        )
        if gone is None:
            raise ValueError("portfolio_update.file_run_ended_earlier")
        later, read_from = gone
        document = {"file": judged["file"], "trial": trial, "list_revision": list_revision}
        document |= {"read_from": read_from} | strategy_trial.later_facts(later)
        if later.learned is not None:
            learnt = keep_learned(workspace, later.learned)
            document["learned"] = LEARNT.dump_python(learnt, mode="json")
        return document

    def later_days(self, digest: str) -> dict[str, Any]:
        """The document `open_the_year` kept, by its digest."""
        return strategy_documents.read(self.session.workspace, digest)

    def _publish(self, document: dict[str, Any]) -> str:
        return strategy_documents.publish(self.session.workspace, document)

    def verify_stage(
        self, *, evidence: tuple[TaskEvidence, ...], **_stage: object
    ) -> tuple[TaskEvidence, ...]:
        """Read the scorecard back before the Task names it."""
        (item,) = evidence
        with full_content_proof():
            strategy_documents.read(self.session.workspace, item.content_hash)
        return evidence

    def instead_of_a_study(self) -> dict[str, str]:
        """The commands that write and check a strategy's file under the next free name: where a
        list is too small for a study, holding what a rule puts first beside the list answers."""
        workspace = self.session.workspace
        names = (f"question-{number}" for number in count(1))
        name = next(one for one in names if not (workspace / STRATEGY.shown(one)).exists())
        ways = {"new": (name, "--like", EXAMPLE), "check": (name,)}
        return {
            verb: command_line([*entry(workspace), "strategy", verb, *more], shell())
            for verb, more in ways.items()
        }

    def holdout_query_cutoff(self, days: tuple[date, date]) -> date | None:
        """The export rule's last open date, if this query could reach the kept year."""
        through = sessions_held(self.session.workspace)[1]
        cutoff = open_until(through)
        return cutoff if days[0] <= through and cutoff < days[1] else None

    def answer(
        self, trial: str, standing: StandingResult, *, language: Literal["en", "zh"] | None = None
    ) -> dict[str, Any]:
        """The scorecard of a try that has ended, as it reads today."""
        scorecard = strategy_documents.read(self.session.workspace, standing.scorecard)
        span = scorecard["span"]
        of = read_list(entry_of(ledger()[0], trial).universe) if "venue" in scorecard else None
        shut = strategy_scorecard.KeptShut(
            through=sessions_held(self.session.workspace, of=None if of is None else of.venue)[1],
            exported=was_exported(
                date.fromisoformat(span["first"]), date.fromisoformat(span["last"])
            ),
            opened=year_opened(ledger()[0], trial),
            seen=year_seen(ledger()[0], trial),
        )
        judge = judge_of(scorecard)
        if "before_it" in scorecard:
            scorecard |= {"before_it": _as_judged(self.session.workspace, scorecard["before_it"])}
        if "rule" in scorecard:
            scorecard["rule"] |= {"in_words": rule_said(scorecard["rule"])}
        if (
            judge.kind is STRATEGY
            and standing.lead is not None
            and (index := index_beside_judged(self.session.workspace, scorecard))
        ):
            scorecard |= {"sp500": strategy_scorecard.index_figures(scorecard["daily"], index)}
        since = days_since(
            scorecard["file"],
            (scorecard.get("claim") or {}).get("public"),
            venue=scorecard.get("venue"),
        )
        locale = "zh-CN" if (language or spoken()) == "zh" else "en"
        read = judge.read_scorecard(scorecard, standing, shut, since, say=_scorecard_words(locale))
        if kept_year := read.get("kept_shut"):
            first = date.fromisoformat(span["prices_through"]) + timedelta(days=1)
            _, workspace = ledger()
            days = (first, shut.through) if first <= shut.through else None
            reading = holdout_reading(workspace, days)
            kept_year.update(
                reading=reading["status"],
                **{key: reading[key] for key in ("day", "record_id") if key in reading},
            )
            read["in_words"][-1:-1] = [reading["words"][locale]]
        if judge.kind is STRATEGY and (
            warning := _cash_warning(self.session.workspace, trial, scorecard)
        ):
            read["warnings"] = [*read.get("warnings", ()), warning]
        if judge.kind is STRATEGY and (limits := limits_now()) is not None:
            met = limits_met(scorecard, limits)
            read |= {"limits_met": met} if met else {}
            read["in_words"][-1:-1] = limits_words(met)  # its last says what was not used
        if (tried := said_in_scripts(ledger()[0], trial)) is not None:
            read["files_tried"]["in_scripts_as_agent_said"] = tried
            if tried:
                slots = {"tried": f"{tried:,}"}
                said = filled("strategy_judge.said_in_scripts", slots, locale=locale)
                read["in_words"] = [*read["in_words"], said]
        elif judge.kind is STRATEGY and standing.lead is not None:
            read["in_words"][-1:-1] = [filled("strategy_judge.one_try_here", {}, locale=locale)]
        return {"status": "JUDGED", "trial": trial} | read

    def told(self, trial: str, standing: StandingResult) -> dict[str, Any]:
        """The scorecard as who asked for the judgement is told it now: with what can be done with
        the file here, in the place of the strategies at work or beside them."""
        read = self.answer(trial, standing)
        workspace = self.session.workspace
        scorecard = strategy_documents.read(workspace, standing.scorecard)
        rows = [
            row
            for row in read_research_workspace_manifest(workspace).decision_updates or ()
            if row.closes_after is None
        ]
        if (
            judge_of(scorecard).kind is not STRATEGY
            or not rows
            or scorecard["file"] in {row.strategy_package_hash for row in rows}
            or (name := file_called(workspace, scorecard["file"])) is None
        ):
            return read
        locale = "zh-CN" if spoken() == "zh" else "en"
        running = [strategy_name(row.strategy_package_id, spoken()) for row in rows]
        named = ("、" if locale == "zh-CN" else ", ").join(running)
        slots = {"running": named, "name": name}
        said = filled("strategy_judge.beside_what_runs", slots, locale=locale)
        return read | {"in_words": [*read["in_words"], said]}

    def status(
        self, task: TaskRecord, projection: TaskSafeProjection, goals: GoalApplication
    ) -> dict[str, Any]:
        """What a judging Task's own state adds: its scorecard and what its question still asks, or
        why it stopped and that the same command goes on."""
        trial = str(task.input.payload["trial"])
        if projection.lifecycle is TaskLifecycle.SUCCEEDED:
            standing = file_result(ledger()[0], trial)
            assert standing is not None  # the Task's one stage ends with it
            goal = goals.attributed_goal(REQUEST_PROVENANCE.get())
            asked = still_asked(goals.store, self.session.workspace, trial, goal)
            read = self.told(trial, standing)
            return {"scorecard": read} | beside_its_question(
                self.session.workspace, trial, read, goal, asked
            )
        if projection.lifecycle is TaskLifecycle.BLOCKED and projection.latest_failure_code:
            return refused(projection.latest_failure_code)
        return {}


def _tables() -> Any:
    from alphalattice.control.product_host.strategies import (  # lazy: a file that names tables
        kept_tables,
    )

    return kept_tables


def tables_of(workspace: Path, file: AuthoredFile, held: Mapping[str, str]) -> dict[str, Any]:
    """What a judge is given besides: the tables its try is entered on, by what the rows `held`
    hash to; nothing without one."""
    return {"tables": _tables().of_a_try(workspace, file, held)} if held else {}


def _passed(judge: Judge, scorecard: Mapping[str, Any], standing: StandingResult | None) -> bool:
    assert standing is not None  # its result was just kept
    files = {"files_then": standing.files_then, "files_now": standing.files_now}
    return bool(judge.read_try(scorecard, standing, **files)["word"] == Word.BETTER.value)


def _cash_warning(
    workspace: Path, trial: str, scorecard: Mapping[str, Any]
) -> dict[str, str] | None:
    """Read the cash share of this try and, when held, of the exact try it changed."""
    cash = scorecard.get("strategy", {}).get("cash")
    sessions = scorecard["span"].get("sessions")
    if cash is None or cash <= 0.1 or not sessions:
        return None
    code = "strategy_judge.cash_held"
    log, held = ledger()
    before = None
    if (parent := parent_result(log, held, trial)) is not None and parent.lead is not None:
        try:
            previous = kept_line(workspace, parent.scorecard)
        except (ValueError, LookupError, OSError):
            pass  # A copied workspace may hold this result without its predecessor.
        else:
            before = previous.get("strategy", {}).get("cash")
    slots = {"cash": f"{cash:.1%}", "sessions": sessions}
    if before is None:
        detail = str(worded(code, slots=slots))
    else:
        detail = str(
            worded("strategy_judge.cash_beside", slots=slots | {"before": f"{before:.1%}"})
        )
        if cash != before:
            detail += " " + str(worded("strategy_judge.cash_effect"))
    return {"code": code, "detail": detail}


def _as_judged(workspace: Path, before: Mapping[str, Any]) -> dict[str, Any]:
    """What a file adds to those before it, with which of those it names was `better` itself when
    it was judged: that word never changes, and is read from what each kept. Those that were
    entered under one label go by the name each file gives itself, the ones left out among them."""
    log, held = ledger()
    shown, left_out = before["shown_by"], before.get("left_out_files", [])
    told = [*shown, *left_out]
    names = version_names(
        workspace,
        [(one["name"], files_of(log, held, one["trial"])[0]) for one in told],
        lambda: [None] * len(told),
    )

    def better(trial: str) -> bool:
        result = file_result(log, trial)
        assert result is not None  # it was judged before this one
        try:
            line = kept_line(workspace, result.scorecard)
        except (ValueError, LookupError, OSError):
            return False
        read = strategy_scorecard.read_try(
            line,
            result,
            files_then=result.files_then,
            files_now=result.files_from_backup or result.files_now,
        )
        return bool(read["word"] == Word.BETTER.value)

    named = [
        one | {"name": name, "better": better(one["trial"])}
        for one, name in zip(shown, names[: len(shown)], strict=True)
    ]
    if left_out:
        renamed = zip(left_out, names[len(shown) :], strict=True)
        before = {**before, "left_out_files": [one | {"name": name} for one, name in renamed]}
    return {**before, "shown_by": named}


def _did_not_run(
    judge: Judge, file: AuthoredFile, trial: RunningTry, error: StrategyRefused
) -> dict[str, Any]:
    """The scorecard of a try its own file stopped: what was wrong, and what to change."""
    return judge.named | {
        "file": file.hash,
        "judge": judge.version,
        "span": {"first": trial.first.isoformat(), "last": trial.last.isoformat()},
        "failed": refusal_words(error, f"{file.name}'s file", file.kind),
    }


def route(call: WorkspaceOperationCall[_Operations]) -> dict[str, Any]:
    """Enter a checked file and judge it, or answer with what the same bytes came to; the try is
    one of the open goal's the request works for, however many researches asked it."""
    request, operations = call.request, call.operations
    if request.another_comparison and request.tried_in_scripts is None:
        return refused("strategy_judge.comparison_number_needed")
    named = request.strategy_file
    names = [named] if isinstance(named, str) else list(named)
    if request.strategy_vary is not None or len(names) > 1:
        return operations.set_task.asked(call, names)
    workspace, name = operations.workspace_session.workspace, names[0]
    try:
        selected = _judgment_source(workspace, name, request.file_kind)
    except (OSError, WorkspaceSecurityError):
        return file_refused(StrategyRefused(STRATEGY.absent, "the file is unreadable"), name)
    if isinstance(selected, dict):
        return selected
    kind, name = selected
    shown = kind.shown(name)
    try:
        file = checked_file(workspace, name, kind)
        resolved_input("strategy_file", name, name)
        log, held = ledger()
        provenance = REQUEST_PROVENANCE.get()
        actor = ("agent", provenance.vendor) if provenance and provenance.vendor else _HOST
        open_goal = operations.goals.attributed_goal(provenance)
        goal = None if open_goal is None else str(open_goal.goal_id)
        said = runs.said(operations, request, file.hash)
        plan = None if open_goal is None else open_goal.declaration.search
        file_name = (
            name if open_goal is not None and open_goal.declaration.kind == "RESEARCH" else None
        )
        search = None
        if plan is not None and goal is not None:  # what a set waits to enter has its place
            waits = {key for key in operations.set_task.waiting(goal) if key[0] != file.hash}
            places = plan.versions - len(waits - versions_held(log, goal))
            search = SearchEntry(places, request.search_overrun_reason)
        idea, label, chance = (getattr(request, field) for field in STRATEGY_JUDGE_ENTRY_FIELDS)
        entered = (idea, label, chance)
        claim, untrue = claim_of(request, file)
        if untrue is not None:
            return untrue
        of = read_list(file.universe)
        # The store may not have been told its index lists yet, or be told of newer ones only once
        # another writer is done: until then no list of it is settled.
        if (unsettled := lists_unsettled(call, [file])) is not None:
            return unsettled
        now_us = world_reads.cutoff(utc_now())  # after what a name written by hand has brought
        trial = None
        if of is not None or None in entered:  # an entry on the own list finds its own try
            trial = standing_try(workspace, file, now_us)
        if None in entered:
            if trial is None or any(part is not None for part in entered):
                return missing_judgment_entry(entered)
            if moved := moved_since(workspace, {trial: file}, now_us):
                return missing_judgment_entry(entered) | moved
            spoken = join(
                log,
                held,
                trial,
                goal,
                actor=actor,
                compared=said,
                file_name=file_name,
                search=search,
                told=None if claim is None else (file.hash, claim.tried),
            )
            went_on = _went_on(operations, file, trial, file_result(log, trial), open_goal)
            went_on |= _told_late(log, trial, file.hash, claim, went_on)
            return runs.warned(went_on, runs.taken(said, spoken))
        entry = checked_entry(workspace, file, entered, goal, now_us, standing=trial)
        before, unknown = request.changed_from, None
        if kind is STRATEGY and before:
            before, unknown = predecessor_of(call, before, file.hash, name)
        if unknown is not None:
            return unknown
        weighed = request.strategy_considered
        if said is None and scripts.unsaid(log.read, held, *runs.work_of(operations)):
            return refused("strategy_judge.script_tries_needed")
        entry = replace(
            entry,
            scripts=said,
            parent=before or _source_of(log, held, file),
            change=request.strategy_change,
            considered=None
            if weighed is None
            else tuple(Considered(one.idea, one.why) for one in weighed),
            model=operations.goals.session_model(provenance),
            search=search,
            file_name=file_name,
            claim=claim,
        )
        made = enter(log, held, entry, actor=actor)
        standing = file_result(log, made.trial_id)
        answer = _went_on(operations, file, made.trial_id, standing, open_goal)
        answer |= _told_late(log, made.trial_id, file.hash, claim, answer)
        answer = runs.warned(answer, runs.taken(said, made.spoken))
        if standing is not None:
            return answer
        if kind is STRATEGY:
            with (
                log.reading() as con,
                strategy_entries(con, held, file.universe, before_trial=made.trial_id) as earlier,
            ):
                if parent := prior_source(con, held, made.trial_id):
                    answer["changed_from"] = {"trial": parent[0], "entered_at": _moment(parent[1])}
                answer["tried_before"] = earlier_strategy_tries.tried_before(earlier)
        return answer | _not_given(entry)
    except (StrategyRefused, strategy_trial.ModelReadAhead) as error:
        return file_refused(error, shown, kind)
    except DataError as error:
        code = public_failure(error, "strategy_judge.refused")
        if code in _SAID_WHOLE:
            return refused(code) | {"detail": worded(code)}
        if code == NO_LIST_YET:
            return no_list_yet(workspace)
        if code in operations.judge_task.waits_for_years:  # its own list reads them to be entered
            return refused(code) | operations.years_behind.way_on()
        return refused(code) | {"detail": error.failure.message}


_SAID_WHOLE: Final = {
    "strategy_judge.search_overrun_reason_required",
    "strategy_days.factors_not_built",
}
"""The refusals whose own words say what to do next, where an error's say only what was found."""


def claim_of(
    request: Any, file: AuthoredFile
) -> tuple[Claim | None, None] | tuple[None, dict[str, Any]]:
    """What a request says a strategy's publisher said of it, as an entry keeps it; else the
    refusal of what cannot be so."""
    if (said := request.strategy_claim) is None:
        return None, None
    if not isinstance(file, StrategyFile):
        return None, refused("strategy_judge.claim_of_one_file")
    if said.first is not None and said.last is not None and said.first >= said.last:
        return None, refused("strategy_judge.claim_days_turned")
    if said.public is not None:
        log, _ = ledger()
        known = utc_now().date()
        if newest_try(log, ledger()[1], file.hash) is not None:
            known = first_entered(log, file.hash).date()
        if said.public > known:
            return None, refused("strategy_judge.claim_public_late")
    told = (said.public, said.first, said.last)
    public, first, last = (None if day is None else day.isoformat() for day in told)
    costs = None if said.costs is None else round(said.costs, 1)
    return Claim(said.source.strip(), public, said.yearly, costs, first, last, said.tried), None


def _claim_part(name: str, kept: str | float | None, told: str | float) -> str:
    """One part in which what is told of a strategy now is not what its scorecard keeps."""
    slots = {"field": name, "told": told if isinstance(told, str) else f"{told:g}"}
    if kept is None:
        return str(worded("strategy_judge.claim_part_new", slots=slots))
    slots["kept"] = kept if isinstance(kept, str) else f"{kept:g}"
    return str(worded("strategy_judge.claim_part", slots=slots))


def _told_late(
    log: HostLog, trial: str, file: str, claim: Claim | None, answer: Mapping[str, Any]
) -> dict[str, Any]:
    """The warning beside a try that stands without the claim its request tells, or with another:
    a scorecard is written once, and what was entered with it never changes. The versions the
    maker is said to have tried are the one part that counts at once, by the most ever told."""
    if claim is None or (kept := entry_of(log, trial).claim) == claim:
        return {}
    said = claim._asdict().items()
    was = {} if kept is None else kept._asdict()
    apart = {  # where it was seen is a name for it, and what is not said again stands
        name: told for name, told in said if name != "source" and told not in {None, was.get(name)}
    }
    code = "strategy_judge.claim_told_late"
    slots: dict[str, object] = {}
    if kept is not None:
        if not apart:
            return {}
        code = "strategy_judge.claim_told_otherwise"
        slots["parts"] = str(worded("report.strategy.claim_joint")).join(
            _claim_part(name, was[name], told) for name, told in apart.items()
        )
    detail = str(worded(code, slots=slots))
    if "tried" in apart and (most := max(was.get("tried") or 1, tries_told(log, file))) > 1:
        detail += " " + str(
            worded("strategy_judge.claim_tries_counted", slots={"tried": f"{most:,}"})
        )
    return {"warnings": [*answer.get("warnings", ()), {"code": code, "detail": detail}]}


def _judgment_source(
    workspace: Path, name: str, file_kind: str | None
) -> tuple[Kind[Any], str] | dict[str, Any]:
    """Resolve one filename before admitting a try. Older typed requests can still bind its kind."""
    if file_kind is not None:
        return judge_of({"kind": file_kind}).kind, name
    folder, _, leaf = name.replace("\\", "/").partition("/")
    if leaf and "/" not in leaf:
        if folder == MODEL.folder:
            return MODEL, leaf.removesuffix(".py")
        if folder == STRATEGY.folder:
            return STRATEGY, leaf.removesuffix(".py")
    if leaf:
        return STRATEGY, name  # the existing path reader names an invalid strategy path

    model, strategy = MODEL.shown(name), STRATEGY.shown(name)
    try:
        resolve_confined(workspace, model).stat()
    except FileNotFoundError:
        return STRATEGY, name
    try:
        resolve_confined(workspace, strategy).stat()
    except FileNotFoundError:
        return MODEL, name
    return refused("strategy_judge.file_ambiguous") | {"files": [strategy, model]}


def predecessor_of(
    call: WorkspaceOperationCall[_Operations], asked: str, file: str, name: str
) -> tuple[str, None] | tuple[None, dict[str, Any]]:
    """The try a request says `file` was changed from, named by its id or by its file; else the
    refusal that offers those nearest to what it named."""
    log, held = ledger()
    sources = strategy_sources(log, held)
    workspace = call.operations.workspace_session.workspace
    try:
        found = earlier_strategy_tries.predecessor(workspace, sources, asked, file, name)
    except earlier_strategy_tries.EarlierTryRefused as error:
        return None, _predecessor_refusal(call, log, held, sources, file, error)
    return found.trial, None


def lists_unsettled(
    call: WorkspaceOperationCall[_Operations], files: Iterable[AuthoredFile]
) -> dict[str, Any] | None:
    """The refusal of files of which one names an index while this store waits to be told of its
    newest index lists, or by hand a name whose prices could not be brought; None once they are
    settled."""
    named = [of for file in files if (of := read_list(file.universe)) is not None]
    written = tuple(dict.fromkeys(name for of in named if of.venue is None for name in of.names))
    if (lacks := bring_written(written, call.operations, call.caller)) is not None:
        return lacks
    if not any(of.form is Form.INDEX for of in named):
        return None
    unsettled = names_told(call.operations)
    if unsettled is None:
        return None
    return refused("strategy_judge.list_not_settled") | {"detail": unsettled}


def standing_try(workspace: Path, file: AuthoredFile, now_us: int) -> str | None:
    """The try a file goes on with, as an entry of it would (`_going_on`); else the newest that has
    ended, while the list it names still comes to what was entered: never an open one that an entry
    would not go on with."""
    if (trial := _going_on(workspace, file, now_us)) is not None:
        return trial
    trial = newest_try(*ledger(), file.hash, ended=True)
    if trial is None or read_list(file.universe) is None:
        return trial
    model = isinstance(file, ModelFile)
    return trial if lists_stand(workspace, [trial], now_us, model=model) else None


def _going_on(workspace: Path, file: AuthoredFile, now_us: int) -> str | None:
    """The newest open try of a file whose tables still hold the rows it was entered on, and whose
    list still comes to the same: what its name alone finds, and its name with an idea."""
    judge = _JUDGES[file.kind.noun]
    run = {"file": file.hash, "judge": judge.version, "costs": judge.costs}
    model, reads = isinstance(file, ModelFile), _reads(file)
    fits = (
        trial
        for trial, rows in open_tries(*ledger(), run)
        if not (reads and _tables().replaced(file, rows))
        and lists_stand(workspace, [trial], now_us, model=model)
    )
    return next(fits, None)


def moved_since(
    workspace: Path, tries: Mapping[str, AuthoredFile], now_us: int
) -> dict[str, Any] | None:
    """Of `tries` with the file of each, the first that was judged on other rows than its tables
    hold now, or from another day than a judgement of its file would begin on now, as its answer
    says it with the read of its verdict. None where each still stands: an open one goes on, and one
    whose file can be entered on no day now has no other verdict to wait for."""
    log, _ = ledger()
    begins: dict[object, date | None] = {}
    for trial, file in tries.items():
        entered = entry_of(log, trial)
        if entered.state in {"registered", "running"}:
            continue
        read = {"operation": "RECORD_SHOW", "record_id": trial}
        rows = entered.params.get("tables", {})
        if _reads(file) and (table := _tables().replaced(file, rows)) is not None:
            slots = {"file": file.name, "table": table}
            return {
                "detail": worded("strategy_judge.other_rows", slots=slots),
                "next_requests": {"earlier_verdict": read},
            }
        alike = (
            file.learns,
            file.universe,
            getattr(file, "ahead", 0),
            file.hash if _reads(file) else "",
        )
        if alike not in begins:
            begins[alike] = _begins_now(workspace, file, now_us)
        if (now := begins[alike]) is not None and now.isoformat() != entered.first:
            slots = {"file": file.name, "judged_from": entered.first, "first": now.isoformat()}
            return {
                "detail": worded("strategy_judge.another_first_day", slots=slots),
                "next_requests": {"earlier_verdict": read},
            }
    return None


def _reads(file: AuthoredFile) -> bool:
    return bool(getattr(file, "tables", None))


def _begins_now(workspace: Path, file: AuthoredFile, now_us: int) -> date | None:
    """The first day a judgement of the file would be entered on now; None where none would be."""
    try:
        return _span_now(workspace, file, _bound(workspace, file), now_us).first
    except (DataError, StrategyRefused, strategy_trial.ModelReadAhead):
        return None


def lists_stand(
    workspace: Path, trials: Iterable[str], now_us: int, *, model: bool = False
) -> bool:
    """Whether the list each of these tries was entered on still comes to the same names; each
    list is worked out once."""
    log, _ = ledger()
    entered = [entry_of(log, trial) for trial in trials]
    apart = {
        (one.universe, one.first, one.last, one.spec.get("members")): one
        for one in entered
        if read_list(one.universe) is not None
    }
    if not apart:
        return True
    lived, catalog = lived_days(history.read_forward_record()), workspace_feature_catalog(workspace)
    return all(
        still_the_same(workspace, catalog, one, now_us=now_us, lived=lived, model=model)
        for one in apart.values()
    )


def _predecessor_refusal(
    call: WorkspaceOperationCall[_Operations],
    log: HostLog,
    held: str,
    sources: Sequence[StrategySource],
    own_file: str,
    error: earlier_strategy_tries.EarlierTryRefused,
) -> dict[str, Any]:
    """Offer a retry with a known predecessor ID when the requested one could not be resolved."""
    code = public_failure(error, "strategy_judge.refused")
    answer = refused(code)
    if error.detail:
        answer["detail"] = error.detail
    if code != "strategy_judge.changed_from_unknown":
        return answer
    request = call.request
    workspace = call.operations.workspace_session.workspace
    nearest = earlier_strategy_tries.nearest(
        workspace, sources, str(request.changed_from), own_file
    )
    if not nearest:
        return answer
    ids = [source.trial for _, source in nearest]
    with log.reading() as con, strategy_entries(con, held, trials=ids) as entries:
        outcomes = {one.trial: earlier_strategy_tries.outcome(one) for one in entries}
    answer["nearest_tries"] = [
        {
            "name": label,
            "trial": source.trial,
            "entered_at": _moment(source.entered_us),
            "outcome": outcomes.get(source.trial, "unavailable"),
        }
        for label, source in nearest
    ]
    considered = request.strategy_considered
    offered = {
        "operation": "STRATEGY_JUDGE",
        "strategy_file": request.strategy_file,
        "strategy_vary": request.strategy_vary,
        "strategy_idea": request.strategy_idea,
        "strategy_label": request.strategy_label,
        "strategy_chance": request.strategy_chance,
        "changed_from": ids[0],
        "strategy_change": request.strategy_change,
        "strategy_considered": None
        if considered is None
        else [{"idea": one.idea, "why": one.why} for one in considered],
        "strategy_claim": None
        if request.strategy_claim is None
        else request.strategy_claim.model_dump(mode="json", exclude_none=True),
        "tried_in_scripts": request.tried_in_scripts,
        "another_comparison": request.another_comparison,
    }
    answer["next_requests"] = {
        "judge": {key: value for key, value in offered.items() if value is not None},
    }
    return answer


def days_since(file: str, public: str | None = None, *, venue: str | None = None) -> Since:
    """The sessions that have closed, by the exchange, since the day a strategy was made `public`,
    or a try of these bytes was first entered: the first record of them. A file's own date is none,
    since a copy can carry any."""
    now, of = utc_now(), None if venue is None else market(venue)
    if public:
        written = its_day = date.fromisoformat(public)
    else:
        entered = first_entered(ledger()[0], file)
        written, its_day = own_day(entered), entered.astimezone(market(venue).zone).date()
    after = its_day + timedelta(days=1)
    today = now.date() if of is None else now.astimezone(of.zone).date()
    closed = closed_sessions(after, max(after, today), known_us=world_reads.cutoff(now), of=of)
    return Since(written, len(closed), public is not None, its_day)


def _went_on(
    operations: _Operations,
    file: AuthoredFile,
    trial: str,
    standing: StandingResult | None,
    goal: Goal | None,
) -> dict[str, Any]:
    """The scorecard of a try that has ended, or the Task that judges an open one."""
    command = operations.judge_task.for_try(trial, file)
    if standing is not None:
        workspace = operations.workspace_session.workspace
        asked, read = (
            still_asked(operations.goals.store, workspace, trial, goal),
            command.told(trial, standing),
        )
        return read | beside_its_question(workspace, trial, read, goal, asked)
    return sent_to_its_task(operations.dispatcher, command, trial=trial) | search_for(
        operations.goals.store, goal, trial
    )


def sent_to_its_task(
    dispatcher: Any, command: StrategyJudgeCommand, **about: str
) -> dict[str, Any]:
    """Send a command, and answer with its Task `about` what it was given and the read that
    follows it."""
    sent = dispatcher.submit(command)
    if sent.task_id is None:
        return dict(sent.answer())
    task_id = str(sent.task_id)
    return {
        "status": sent.disposition,
        **about,
        "task_id": task_id,
        "lifecycle": sent.lifecycle,
        "next_requests": {"status": {"operation": "STATUS", "task_id": task_id}},
    }


def _source_of(log: HostLog, workspace: str, file: AuthoredFile) -> str | None:
    """The try of the file these bytes were copied from, where that one was judged."""
    source = came_from(file)
    return None if source is None else newest_try(log, workspace, source)


def search_for(store: GoalStore, goal: Goal | None, trial: str) -> dict[str, Any]:
    """A judge answer's search account, including the reason recorded with this version."""
    if goal is None or goal.declaration.search is None:
        return {}
    log, workspace = ledger()
    tries = research(log, workspace, str(goal.goal_id)).tries
    tried = next((one for one in tries if one.trial_id == trial), None)
    if tried is None:
        return {}
    search = search_reading(log, store, goal, tries)
    assert search is not None
    said = search.account() | search.version(tried)
    words = [
        str(worded("strategy_judge.search_remaining")).format(
            left=said["versions_left"], limit=said["versions"]
        ),
    ]
    if first := said.get("first_limit"):
        words.append(str(worded("strategy_judge.search_first_limit")).format(limit=first))
    if owed := said["owed"]:
        words.append(str(worded("strategy_judge.search_owed")).format(names=", ".join(owed)))
    if over := said["over_limit"]:
        words.append(str(worded("strategy_judge.search_over_limit")).format(count=over))
    if tried.search_overrun_reason is not None:
        words.append(
            str(worded("strategy_judge.search_over_limit_reason")).format(
                reason=tried.search_overrun_reason
            )
        )
    return {"search": said | {"detail": " ".join(words)}}


def still_asked(store: GoalStore, workspace: Path, trial: str, goal: Goal | None) -> dict[str, Any]:
    """What the open question a version is one of asks of its agent next, wherever that agent reads
    the version: how many the question has beside what the person asked, in their own words, and
    the commands that end it. An agent that reads no guide has only this."""
    if goal is None or goal.state == "COMPLETE" or goal.declaration.kind != "RESEARCH":
        return {}
    goal_id = str(goal.goal_id)
    log, _ = ledger()
    if not is_version_of(log, goal_id, trial):
        return {}
    shown = len(versions_shown(log, goal_id))
    own = store.session_work(goal) is None
    asked = goal_history.sentence(goal) or (goal.declaration.objective if own else None)
    told = (
        ""
        if asked is None
        else str(worded("strategy_judge.question_asked")).format(asked=asked) + " "
    )
    end = str(workspace / "output" / goal_id / f"ending-{short(trial)}.yaml")
    show = ["--view", "summary", "goal", "show", goal_id, "--save-declaration", end]
    submit = ["goal", "submit", goal_id, "--revision", goal.goal_hash, "--file", end]
    return {
        "detail": str(worded("strategy_judge.next_version")).format(count=shown, asked=told),
        "next_commands": {
            "close": command_line([*entry(workspace), *show], shell()),
            "send": command_line([*entry(workspace), *submit], shell()),
        },
    } | search_for(store, goal, trial)


def file_refused(
    error: StrategyRefused | strategy_trial.ModelReadAhead,
    shown: str,
    kind: Kind[Any] = STRATEGY,
) -> dict[str, Any]:
    """A file's own refusal as an answer: what is wrong with it and what to change."""
    if isinstance(error, strategy_trial.ModelReadAhead):
        facts = {
            "knowledge_ends": error.cutoff.isoformat(),
            "judged_through": error.through.isoformat(),
            "missing_days": error.missing,
            "retry_on": error.retry_on.isoformat(),
        }
        return (
            refused(error.code)
            | facts
            | {"detail": catalog_word(error.code, spoken()).format(**facts)}
        )
    words = refusal_words(error, shown, kind)
    return refused(error.code) | {"detail": f"{words['what']}; {words['change']}"}


def checked_file[F: AuthoredFile](workspace: Path, name: str, kind: Kind[F]) -> F:
    """The file as its check last passed it; one edited since is refused."""
    file = kind.read(source_of(workspace, kind, name))
    return kept(resolve_confined(workspace, kind.checked), file.hash, kind)


def example_has_years(workspace: Path) -> bool:
    """Whether the years its list's members are known for, to the workspace's last price, are
    enough to judge the example a first use starts with."""
    return _example_span(sessions_held(workspace)[1], world_reads.cutoff(utc_now())) is not None


def _example_span(through: date, now_us: int) -> strategy_trial.JudgedSpan | None:
    try:
        return strategy_trial.span_between(MEMBERS_KNOWN, through, now_us=now_us)
    except DataError as error:
        if error.failure.code != "strategy_judge.history_too_short":
            raise
        return None


def enter_example(workspace: Path, strategy: StrategyFile) -> str:
    """The try of the example a first use starts with, entered before its first day over the
    window its list's known members will give, or over all of it where that is too few years; the
    idea and its chance are ours, and ship with it. The same bytes are one try, however often they
    are entered, and no goal's: a first use asks no question of research."""
    log, held = ledger()
    now_us = world_reads.cutoff(utc_now())
    through = sessions_held(workspace)[1]
    span = _example_span(through, now_us)
    if span is None:  # only the judge asks for the years: a first use of that date goes on
        span = strategy_trial.span_of(min(MEMBERS_KNOWN, through), through)
    entry = _entry((EXAMPLE_IDEA, strategy.name, EXAMPLE_CHANCE), strategy, span, now_us, None)
    return str(enter(log, held, entry, actor=_HOST).trial_id)


def missing_judgment_entry(
    entered: tuple[str | None, str | None, float | None],
) -> dict[str, Any]:
    """Name the fields still needed for a new entry without supplying their values."""
    missing = [
        name
        for name, value in zip(STRATEGY_JUDGE_ENTRY_FIELDS, entered, strict=True)
        if value is None
    ]
    detail = " ".join(str(worded(f"strategy_judge.missing_{name}")) for name in missing)
    return {
        **refused("strategy_judge.entry_needed"),
        "fields": [[name] for name in missing],
        "detail": detail,
    }


def checked_entry(
    workspace: Path,
    file: AuthoredFile,
    words: tuple[str, str, float],
    goal: str | None,
    now_us: int,
    *,
    standing: str | None = None,
) -> FileEntry:
    """What is written before a checked file's first day, over the span this workspace can judge it
    on, the rows its check bound and the list it names; its idea, label and chance are `words`, and
    `standing` is the try whose list still comes to the same (`standing_try`). A try of the file
    that is still open goes on over its own days, though none it would have now can be judged.

    Raises:
        StrategyRefused: What it asks that no past day has, or a table that moved since.
        DataError: `strategy_judge.history_too_short`, a table it names cannot be read, or its
            list is not held here (`entered_list`) or has no factor values yet
            (`strategy_trial.require_first_day`).
    """
    of, model = read_list(file.universe), isinstance(file, ModelFile)
    if of is None and file.universe != LIST:
        words_of_it = f"the file names the list {file.universe}, which is of no form: write {FORMS}"
        raise DataError(words_of_it, code=NOT_HELD)
    if isinstance(file, StrategyFile):
        require_past_days(file)
    if of is not None and of.venue is not None and model:
        raise DataError("A Hong Kong list is held by strategy files.", code=NOT_HELD)
    tables = _bound(workspace, file)
    if (trial := _going_on(workspace, file, now_us)) is not None:
        entered = entry_of(ledger()[0], trial)
        days = (date.fromisoformat(day) for day in (entered.first, entered.last))
        span = strategy_trial.span_of(*days, of=None if of is None else of.venue)
        entry = _entry(words, file, span, now_us, goal, entered.spec)
        return replace(entry, tables=tables, same_list=trial)
    span = _span_now(workspace, file, tables, now_us)
    catalog = workspace_feature_catalog(workspace, of=None if of is None else of.venue)
    asked: dict[str, Any] = {"now_us": now_us, "lived": lived_days(history.read_forward_record())}
    of_list = {}
    if of is None:
        strategy_trial.require_first_day(workspace, catalog, span, **asked)
    else:
        of_list = entered_list(workspace, catalog, of, span.first, span.last, **asked, model=model)
    entry = _entry(words, file, span, now_us, goal, of_list)
    return replace(entry, tables=tables, same_list=standing)


def _bound(workspace: Path, file: AuthoredFile) -> Mapping[str, TableRead]:
    """The rows its check bound of each table a file names; none where it names none.

    Raises:
        StrategyRefused: A table that moved since its check, or was let go.
    """
    bound: dict[str, TableRead] = _tables().entered(workspace, file) if _reads(file) else {}
    return bound


def _span_now(
    workspace: Path, file: AuthoredFile, tables: Mapping[str, TableRead], now_us: int
) -> strategy_trial.JudgedSpan:
    """The span this workspace can judge a file on now, over these rows of the tables it names.

    Raises:
        DataError: As `strategy_trial.judged_span`, or a table it names cannot be read.
        StrategyRefused: A table that starts too late.
    """
    rows = tables_of(workspace, file, {name: one.content for name, one in tables.items()})
    of = read_list(file.universe)
    return strategy_trial.judged_span(
        workspace,
        file.learns,
        now_us=now_us,
        ahead=file.ahead if isinstance(file, ModelFile) else 0,
        of=None if of is None else of.venue,
        **rows,
    )


def _entry(
    words: tuple[str, str, float],
    file: AuthoredFile,
    span: strategy_trial.JudgedSpan,
    now_us: int,
    goal: str | None,
    of_list: Mapping[str, str] = MappingProxyType({}),
) -> FileEntry:
    """What is written before the file's first day."""
    ((_, version),) = package_versions(("alphalattice",))
    judge = _JUDGES[file.kind.noun]
    return FileEntry(
        file=file.hash,
        kind=file.kind.noun,
        judge=judge.version,
        costs=judge.costs,
        window={
            "cutoff_us": now_us,
            "universe": file.universe,
            "valid_from": span.first.isoformat(),
            "valid_to": span.last.isoformat(),
            **({"spec": dict(of_list)} if of_list else {}),
        },
        closes_us=span.closes_us,
        idea=words[0],
        label=words[1],
        chance=words[2],
        product_version=version,
        goal=goal,
    )


_NOT_GIVEN: Final = {
    "--change": "strategy_judge.change_not_given",
    "--considered": "strategy_judge.considered_not_given",
}
"""The message that says how each option is given with the next version."""
_AN_IDEA: Final = '[{"idea": "<idea>", "why": "<why not>"}]'
"""How an idea that was weighed and not run is written."""


def _not_given(entry: FileEntry) -> dict[str, Any]:
    """What the request left unsaid that only its agent knows, by the option that says it, and
    that option in a sentence. The file is judged all the same."""
    unsaid = {
        "--change": entry.parent is not None and entry.change is None,
        "--considered": entry.considered is None,
    }
    named = [option for option, missing in unsaid.items() if missing]
    said = " ".join(str(worded(_NOT_GIVEN[option])).format(form=_AN_IDEA) for option in named)
    return {"not_given": named, "detail": said} if named else {}


def reproduce(call: WorkspaceOperationCall[Any]) -> dict[str, Any]:
    """Send a kept verdict to the Task that works it out again."""
    sent: dict[str, Any] = call.operations.reproduce_task.send(str(call.request.strategy_trial))
    return sent


def read_research(call: WorkspaceOperationCall[_Operations]) -> dict[str, Any]:
    """A goal's research from its question to its last try, or the workspace's loose tries for no
    goal, as known at the request's known time; refused by name for a goal not held then. A try
    being judged now names its Task (`judged_by`)."""
    request, operations = call.request, call.operations
    known = request.experience_known_at
    known_us = None if known is None else round(datetime.fromisoformat(known).timestamp() * 1e6)
    goal = None if request.goal_id is None else str(request.goal_id)
    try:
        found = _one_research(
            operations.workspace_session.workspace,
            goal,
            operations.goals.store,
            versions_shown(ledger()[0], goal, known_us=known_us),
            known_us,
        )
    except DataError as error:  # the read's own code, or the history unavailable
        return refused(public_failure(error, "experience.history_unavailable"))
    in_sets = None
    for one in found["tries"] if known is None else ():
        if "file" in one and one["state"] in {"registered", "running"}:
            in_sets = operations.set_task.judging() if in_sets is None else in_sets
            task = in_sets.get(one["file"]) or operations.judge_task.under_way(
                one["trial"], one["file"]
            )
            one |= {} if task is None else {"judged_by": str(task)}
    return found | {"known_at": known}


def read_researches(workspace: Path, store: GoalStore) -> dict[str, object]:
    """Every research of the workspace as a row of its record, the one asked last first: what it
    asked, how many tries it made and how many pass today, the one that stands farthest above
    nothing, and the newest note saved on it. Its loose tries are one row."""
    rows = []
    try:
        log, held = ledger()
        for goal in researched(log, held):
            shown = versions_shown(log, goal)
            found = _one_research(workspace, goal, store, shown)
            if found["tries"] or found["to_test"]:
                rows.append(_row(found, shown))
    except DataError as error:
        return refused(public_failure(error, "experience.history_unavailable"))
    return {"status": "RESEARCHES", "researches": rows}


def _row(found: Mapping[str, Any], shown: Collection[str]) -> dict[str, Any]:
    """A research as one row of the workspace's record; `shown` are its versions that showed a
    result (`versions_shown`)."""
    tries = found["tries"]
    strategies = [one for one in tries if one["trial"] in shown and one.get("kind") != MODEL.noun]
    measured = [one | one.get("measure", {}) for one in tries]
    best = max(
        (one for one in measured if one.get("t") is not None), key=itemgetter("t"), default=None
    )
    shown = (
        "goal_id",
        "title",
        "question",
        "began_at",
        "tried",
        "passed",
        "passed_today",
        "lesson",
    )
    told = (
        "number",
        "trial",
        "from",
        "to",
        "lead",
        "t",
        "mark_today",
        "deepest_fall",
        "word_today",
    )
    search = found.get("search")
    return {
        **{name: found[name] for name in shown},
        **({} if search is None else {"search": search}),
        "asked_at": max((one["asked_at"] for one in tries), default=found["began_at"]),
        "to_test": len(found["to_test"]),
        "strategy_tests": len(strategies),
        "strategy_tests_passed_today": sum(
            one.get("word_today") == Word.BETTER.value for one in strategies
        ),
        "best": None
        if best is None or (search is not None and search["owed"])
        else {name: best[name] for name in told if name in best},
        "tries": [
            {name: one.get(name) for name in ("number", "trial", "state", "word_today")}
            | ({"version_kind": one["version_kind"]} if "version_kind" in one else {})
            for one in tries
        ],
    }


def _one_research(
    workspace: Path,
    goal: str | None,
    store: GoalStore | None,
    shown: Collection[str],
    known_us: int | None = None,
) -> dict[str, Any]:
    """The research of a goal under its question as declared, or the loose tries for no goal;
    as known at an earlier moment, under the question it was opened with.

    The studies a goal of another kind ran, a first use's training among them, put a strategy to
    use: only those run for a stated idea are its research, and its own note is no lesson."""
    log, held = ledger()
    found = research(log, held, goal, known_us=known_us, apart={RISK_RETURN_PREPARATION_KIND})
    revision = None
    if store is not None and goal is not None:
        try:
            revision = store.head(UUID(goal))
            if revision is not None and known_us is not None:
                revision = store.at(revision, known_us)
        except (ValueError, OSError):
            revision = None  # A bad seal leaves the logged question available.
    declared = None if revision is None else revision.declaration
    search = (
        None
        if store is None or revision is None
        else search_reading(log, store, revision, found.tries)
    )
    asked = declared is None or declared.kind == "RESEARCH"
    title, question = (
        (found.title, found.objective)
        if declared is None or known_us is not None
        else (declared.title, declared.objective)
    )
    ran = [one for one in found.studies if asked or one.question is not None]
    moments = {one.trial_id: one.asked_us for one in ran}
    names = version_names(
        workspace,
        [(one.label, one.file) for one in found.tries],
        lambda: _changes(log, held, str(goal), found),
    )
    lines = [
        *(
            (
                one.asked_us,
                _research_try(workspace, one, found.files_now)
                | {"name": name}
                | ({} if search is None else search.version(one))
                | _looked_before(log, held, goal, one.asked_us),
            )
            for one, name in zip(found.tries, names, strict=True)
        ),
        *(
            (at, line | {"asked_at": _moment(at)})
            for line in read_studies(ran)
            for at in (moments[line["trial"]],)
        ),
    ]
    tries = [
        {"number": number} | line
        for number, (_, line) in enumerate(sorted(lines, key=lambda one: one[0]), 1)
    ]
    if opened_by_host(title):  # nobody's question
        files = [(one.get("name"), one.get("idea")) for one in tries if "file" in one]
        studied = ((one.study, one.horizon) for one in finished_studies(log, str(goal)))
        title, question = work_name(files, studied, spoken()), None
    return {
        "goal_id": goal,
        "title": title,
        "question": question,
        "began_at": None if found.began_us is None else _moment(found.began_us),
        "tried": sum("file" not in one or one["trial"] in shown for one in tries),
        "measured": measured(tries),
        "passed": sum(one.get("word") == Word.BETTER.value for one in tries),
        "passed_today": sum(one.get("word_today") == Word.BETTER.value for one in tries),
        "files_tried_in_all": found.files_now,
        **({"search": search.account()} if search is not None else {}),
        "lesson": _lesson(
            experiences.recorded(log, workspace=held, cutoff_us=known_us)[0],
            {goal if asked else None, *_ids(found)},
        ),
        "tries": tries,
        "to_test": [
            {"idea": one.text, "stated_at": _moment(one.stated_us)} for one in found.to_test
        ],
    }


def _scorecard_words(locale: str | None = None) -> Callable[..., str]:
    selected = locale or ("zh-CN" if spoken() == "zh" else "en")

    def say(key: str, **slots: object) -> str:
        if sector := slots.get("industry"):
            row = catalog_words().get(f"workbench.sector.{str(sector).lower().replace(' ', '_')}")
            slots["industry"] = sector if row is None else row[selected]
        return filled(f"report.strategy.{key}", slots, locale=selected)

    return say


def read_opened_try(query: Mapping[str, list[str]], workspace: Path) -> dict[str, object]:
    """The judged file's try the query names (`trial`), opened: what stands beside its word, of a
    strategy its book and its list's on the same days, what its file says of itself beside the one
    it was changed from, and whether that file is `at_work`; refused by name for a try with no such
    result."""
    trial = named(query, "trial")
    try:
        log, held = ledger()
        file, parent = files_of(log, held, trial)
        scorecard = None if file is None else _scorecard_of(workspace, log, trial)
        if file is None or scorecard is None:
            return refused("experience.trial_unknown")
        judge = judge_of(scorecard)
        if query.get("view") == ["tuning"]:
            return {
                "status": "TRY",
                "trial": trial,
                "kind": judge.kind.noun,
                **strategy_scorecard.tuning_readback(scorecard, _scorecard_words()),
            }
        beside = judge.stands_beside(scorecard, days_since(file, venue=scorecard.get("venue")))
    except DataError as error:
        return refused(public_failure(error, "experience.history_unavailable"))
    if judge.kind is not STRATEGY:
        return {"status": "TRY", "trial": trial} | beside
    standing = file_result(log, trial)
    assert standing is not None  # its scorecard was read
    return {
        "status": "TRY",
        "trial": trial,
        **beside,
        **strategy_scorecard.read_books(scorecard),
        **(
            {"before_it": _as_judged(workspace, scorecard["before_it"])}
            if "before_it" in scorecard
            else {}
        ),
        "direction": strategy_scorecard.direction_of(scorecard, standing, _scorecard_words()),
        **{part: scorecard[part] for part in ("claim", "tables") if part in scorecard},
        **({"judged_on": on["line"]} if (on := scorecard.get("judged_on")) else {}),
        **({"rule": rule_said(scorecard["rule"])} if "rule" in scorecard else {}),
        "says": _told(workspace, file),
        "said_before": _told(workspace, parent),
        "at_work": file in _at_work(workspace),
    }


def read_compared(trials: Sequence[str], workspace: Path) -> dict[str, object]:
    """Two to five judged files' tries on the days they share, in the order named; refused by name
    when one of them has no such result. One whose scorecard cannot be read is left out and named
    (`lost`) while two others stand."""
    few(trials, "trial")
    held: dict[str, dict[str, Any]] = {}
    lost: list[dict[str, Any]] = []
    for trial in trials:
        try:
            scorecard = _judged(workspace, trial)
        except DataError as error:
            return refused(public_failure(error, "experience.history_unavailable"))
        except (ValueError, LookupError, OSError) as error:
            code, why = _unread(error)
            lost.append({"trial": trial, "failure_code": code, "detail": why})
            continue
        if scorecard is None or judge_of(scorecard).kind is not STRATEGY:
            return refused("experience.trial_unknown")  # a model holds no book
        held[trial] = scorecard
    if len(held) < 2:
        return {"status": "REFUSED"} | lost[0]
    beside = strategy_scorecard.read_beside(list(held.values()))
    named = zip(held, beside["tries"], strict=False)
    tries = [{"trial": trial} | one for trial, one in named]
    return {"status": "COMPARED"} | beside | {"tries": tries, "lost": lost}


def few(keys: Sequence[str], named: str) -> None:
    """Refuses a comparison of fewer than two, of more than one picture holds, or of one twice."""
    if len(set(keys)) != len(keys) or not 2 <= len(keys) <= COMPARED:
        raise LocalWebError(f"local_web.query_parameter_invalid:{named}")


def _judged(workspace: Path, trial: str) -> dict[str, Any] | None:
    """The scorecard of a file's try of this workspace that ran over its span; None for any
    other."""
    log, held = ledger()
    file, _ = files_of(log, held, trial)
    return None if file is None else _scorecard_of(workspace, log, trial)


def _scorecard_of(workspace: Path, log: HostLog, trial: str) -> dict[str, Any] | None:
    """The scorecard of a file's try, once its file has run over its span."""
    result = file_result(log, trial)
    if result is None or result.lead is None:
        return None
    return strategy_documents.read(workspace, result.scorecard)


def strategy_files(workspace: Path) -> tuple[str, ...]:
    """The workspace's strategy files, by the names a judge takes."""
    folder = workspace / STRATEGY.folder
    held = folder.iterdir() if folder.is_dir() else ()
    return tuple(sorted(one.stem for one in held if one.suffix == ".py"))


def judged_file(workspace: Path, name: str) -> dict[str, Any] | None:
    """The scorecard of a strategy file as it stands now; None where these very bytes have no
    verdict here, as when it was changed since."""
    log, held = ledger()
    trial = newest_try(log, held, identity(source_of(workspace, STRATEGY, name)))
    return None if trial is None else _scorecard_of(workspace, log, trial)


def _at_work(workspace: Path) -> set[str]:
    """The bytes of each strategy file that runs forward now."""
    rows = read_research_workspace_manifest(workspace).decision_updates or ()
    return {r.strategy_package_hash for r in rows if r.runs is not None and r.closes_after is None}


def _told(workspace: Path, file: str | None) -> dict[str, Any] | None:
    """How a file names itself, in how many parts it trades and the most one name may be; None
    where the workspace no longer keeps its checked bytes."""
    if (one := kept_file(workspace, file, STRATEGY)) is None:
        return None
    return {"name": one.name, "parts": one.parts, "largest_name": one.largest_name}


def _ids(found: Research) -> Iterable[str | None]:
    """What a note on this research may review: a try, or the Task that ran it."""
    yield from (one.trial_id for one in found.tries)
    for study in found.studies:
        yield from (study.trial_id, study.task_id)


def _lesson(saved: Iterable[Mapping[str, Any]], reviewed: set[str | None]) -> dict[str, Any] | None:
    """The newest note saved on one of the `reviewed`, in its author's words: its first lesson,
    else its conclusion."""
    of = [one for one in saved if one["subject"]["id"] in reviewed]
    if not of:
        return None
    newest = max(of, key=lambda one: one["recorded_at"])
    first = next(iter(newest["lessons"]), newest["conclusion"])
    return {
        "line": first if isinstance(first, str) else first["lesson"],
        "saved_at": newest["recorded_at"],
        "experience": newest["experience_id"],
    }


def _changes(log: HostLog, workspace: str, goal: str, found: Research) -> list[str | None]:
    """What each try of a research said it changed from the one before; None where nobody did."""
    asked = [one.trial_id for one in found.tries]
    facts = work_facts(log, workspace, goal, steps=goal, tries=asked).tries
    return [None if (one := facts.get(trial)) is None else one.change for trial in asked]


def _research_try(workspace: Path, one: ResearchTry, files_now: int) -> dict[str, Any]:
    """A try as a line of its research. The history may know one whose scorecard this workspace does
    not hold, as one judged after this copy of it was made, or cannot read: its line says which,
    without a word or a figure, and the other lines stand."""
    said: dict[str, Any] = {
        "trial": one.trial_id,
        "file": one.file,
        "label": one.label,
        "idea": one.idea,
        "changed_from": one.parent,
        "asked_at": _moment(one.asked_us),
        "tried_before": one.joined,
        "state": one.state,
        "number_in_all": one.files_then,
    }
    if one.model_file:
        said["kind"] = MODEL.noun
    if one.result is None:
        return said
    assert one.files_then is not None  # an ended try with a scorecard had started
    try:
        scorecard = kept_line(workspace, one.result.scorecard)
        read = judge_of(scorecard).read_try
        now = one.files_from_backup or max(one.files_then, files_now)
        return said | read(scorecard, one.result, files_then=one.files_then, files_now=now)
    except (ValueError, LookupError, OSError) as error:
        code, why = _unread(error)
        missing = code.startswith("content_store.artifact_missing")
        return said | {"state": "unreadable" if missing else "damaged", "why": why}


def _looked_before(log: HostLog, workspace: str, goal: str | None, at_us: int) -> dict[str, str]:
    """A sentence on the looks at returns ahead a goal took before a file was asked about, where it
    took any. The file's own bar counts files, not these."""
    count = 0 if goal is None else looks(log.read, workspace, goal, before_us=at_us)
    said = worded("table.looked_before")
    return {"looked_before": str(said).format(count=count)} if count else {}


def _unread(error: ValueError | LookupError | OSError) -> tuple[str, str]:
    """The code and the words of a scorecard that was not read: missing and wrong are two things."""
    code = public_failure(error, "strategy_judge.scorecard_unreadable")
    missing = code.startswith("content_store.artifact_missing")
    return code, worded(
        "strategy_judge.scorecard_elsewhere" if missing else "strategy_judge.scorecard_unreadable"
    )


def _moment(at_us: int) -> str:
    return datetime.fromtimestamp(at_us / 1e6, UTC).isoformat()


__all__ = [
    "StrategyJudgeCommand",
    "checked_entry",
    "checked_file",
    "days_since",
    "few",
    "file_refused",
    "lists_stand",
    "lists_unsettled",
    "moved_since",
    "predecessor_of",
    "read_compared",
    "read_opened_try",
    "read_research",
    "read_researches",
    "reproduce",
    "route",
    "search_for",
    "sent_to_its_task",
    "standing_try",
    "still_asked",
    "tables_of",
]
