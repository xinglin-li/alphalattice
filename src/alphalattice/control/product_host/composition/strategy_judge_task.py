"""The strategy-judge operation and its Task: a file entered, judged, and its scorecard read.

A request reads the checked file by its name, enters it on the ledger and answers with the
standing scorecard of the same bytes, or with the Task that judges them. The Task judges only
under the running try the ledger's `start` gives it, so a request, a recovered Task and any later
road all need an entry. A stop leaves the try open and its answers kept; what the file itself did
wrong ends the try, with a scorecard that says it.
"""

from __future__ import annotations

import json
import shutil
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import replace
from datetime import UTC, date, datetime
from operator import itemgetter
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, Protocol
from uuid import UUID

from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.domain_contracts.domain.errors import WorkspaceSecurityError
from alphalattice.capabilities.domain_contracts.environment import package_versions
from alphalattice.control.product_host.composition.local_web_query import named
from alphalattice.control.product_host.composition.plain_refusals import refused
from alphalattice.control.product_host.composition.strategy_scorecards import (
    CATEGORY,
    checked_file,
    kept_line,
    kept_scorecard,
    scorecard_store,
    version_names,
)
from alphalattice.control.product_host.composition.task_kinds import STRATEGY_JUDGE_TASK_KIND
from alphalattice.control.product_host.publication.goals import opened_by_host
from alphalattice.control.product_host.research_authoring.feature_activations import (
    workspace_feature_catalog,
)
from alphalattice.control.task_control.contracts import (
    ResearchGoal,
    ResearchPlan,
    TaskEvidence,
    TaskInputEnvelope,
    TaskLifecycle,
    TaskRecord,
    TaskReplan,
    TaskSafeProjection,
    WorkItemDefinition,
)
from alphalattice.control.task_control.runner import (
    MEMORY_ALLOCATION_REFUSED,
    StageDisposition,
    StageExecutionResult,
)
from alphalattice.control.task_control.strategy_authoring import CHECKED, FOLDER
from alphalattice.control.task_control.strategy_child import NO_ROOM, SLOW, UNHELD
from alphalattice.control.task_control.strategy_file import (
    ABSENT,
    StrategyFile,
    kept,
    read_strategy,
    refusal_words,
    require_past_days,
)
from alphalattice.control.task_control.strategy_guard import MEMORY, StrategyRefused
from alphalattice.control.workspace_runtime.content_store import (
    full_content_proof,
)
from alphalattice.control.workspace_runtime.paths import make_confined_parents, resolve_confined
from alphalattice.foundation.data_layer import experiences, history
from alphalattice.foundation.data_layer.history_entries import studies as finished_studies
from alphalattice.foundation.data_layer.history_file_research import (
    Research,
    ResearchTry,
    files_of,
    research,
    researched,
)
from alphalattice.foundation.data_layer.history_file_results import (
    StandingResult,
    file_result,
    newest_try,
    record_failure,
    record_result,
)
from alphalattice.foundation.data_layer.history_file_tries import (
    Considered,
    FileEntry,
    FileFault,
    RunningTry,
    enter,
    join,
    ledger,
    start,
)
from alphalattice.foundation.feature_engine.runtime.strategy_day_export import was_exported
from alphalattice.foundation.feature_engine.runtime.strategy_days import (
    LIST,
    lived_days,
    sessions_held,
)
from alphalattice.foundation.market_data_ops.storage import world_reads
from alphalattice.interface.local_application.cli_contract import REQUEST_PROVENANCE, worded
from alphalattice.interface.local_application.dispatcher import CommandAdmission
from alphalattice.interface.local_application.failure_codes import public_failure
from alphalattice.interface.local_application.record_report import spoken, work_name
from alphalattice.interface.local_application.web import LocalWebError
from alphalattice.investment.portfolio_strategy_lab.application import strategy_trial
from alphalattice.investment.portfolio_strategy_lab.reporting.strategy_lead import Word
from alphalattice.investment.portfolio_strategy_lab.reporting.strategy_scorecard import (
    read_beside,
    read_books,
    read_scorecard,
    read_try,
)
from alphalattice.investment.portfolio_strategy_lab.reporting.study_tries import (
    measured,
    read_studies,
)
from alphalattice.investment.risk_research.experiments.contracts import RISK_RETURN_PREPARATION_KIND
from alphalattice.kernel.clock import utc_now
from alphalattice.kernel.identity import canonical_json, identity_blake3, tagged_blake3

if TYPE_CHECKING:
    from alphalattice.control.product_host.publication.goals import GoalStore
    from alphalattice.control.task_control.contracts import (
        TaskExecution,
        TaskExecutionCompatibility,
    )
    from alphalattice.interface.local_application.goals import GoalDeclaration

    from .application_session import WorkspaceApplicationSession
    from .goals import GoalApplication
    from .operation_route_families import WorkspaceOperationCall

_STAGE: Final = "judge"
_KEPT: Final = f"{FOLDER}/.judging"
"""Where an open try keeps its answers, by its id, until it ends."""
_HOST: Final = ("host", "host")
_VERIFIER: Final = f"{STRATEGY_JUDGE_TASK_KIND}.{_STAGE}"
_WORKFLOW_ID = tagged_blake3(identity_blake3(canonical_json([_STAGE]).encode()))
_VERIFIER_ID = tagged_blake3(identity_blake3(canonical_json([_VERIFIER]).encode()))
_CONTRACT_ID = tagged_blake3(
    identity_blake3(canonical_json({STRATEGY_JUDGE_TASK_KIND: strategy_trial.JUDGE}).encode())
)
_COSTS: Final = {"bps_per_side": strategy_trial.COST_BPS_PER_SIDE}
_MACHINES: Final = frozenset({NO_ROOM, UNHELD})
"""What a child is refused with for this computer's want, not its file's: the try stays open."""
COMPARED: Final = 5
"""The most tries one comparison holds."""
_FAULTS: Final = {SLOW: FileFault.OVER_TIME, MEMORY: FileFault.OVER_MEMORY}


class _Host(Protocol):
    @property
    def workspace_session(self) -> WorkspaceApplicationSession: ...
    @property
    def dispatcher(self) -> Any: ...


class _Operations(_Host, Protocol):
    """What the route reads of the Host's operations, which bind this module's owner."""

    @property
    def judge_task(self) -> StrategyJudgeCommand: ...
    @property
    def goals(self) -> GoalApplication: ...


class StrategyJudgeCommand:
    """Judge one entered file on a Task worker."""

    command_kind = task_kind = STRATEGY_JUDGE_TASK_KIND
    replans = (TaskReplan(task_kind=STRATEGY_JUDGE_TASK_KIND, admitting="STRATEGY_JUDGE"),)

    def __init__(self, host: _Host, entered: tuple[str, str] | None = None) -> None:
        """Bind the workspace, and the try and file a request entered."""
        self.host, self.entered = host, entered
        self.session = host.workspace_session
        self.clock = host.dispatcher.clock

    def for_try(self, trial: str, file: str) -> StrategyJudgeCommand:
        """Bind an entered try and its file."""
        return StrategyJudgeCommand(self.host, (trial, file))

    def admit(self) -> CommandAdmission:
        """Admit the entered try; one already admitted joins its Task."""
        assert self.entered is not None
        trial, file = self.entered
        envelope = TaskInputEnvelope.create(
            task_kind=STRATEGY_JUDGE_TASK_KIND,
            input_schema_id=CATEGORY,
            payload={"trial": trial, "file": file},
        )
        goal = ResearchGoal.create(
            goal_kind="JUDGE_STRATEGY_FILE",
            input_hash=envelope.input_hash,
            deliverable_kind="StrategyScorecard",
            summary="Judge a strategy's file over the past beside holding its own list.",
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
            task, contract=_CONTRACT_ID, workflow=_WORKFLOW_ID
        )

    def execute_stage(
        self, *, task: TaskRecord, execution: TaskExecution, work_item: WorkItemDefinition
    ) -> StageExecutionResult:
        """Judge the try and keep its scorecard; a stop leaves both open."""
        payload = task.input.payload
        try:
            digest = self._judge(str(payload["trial"]), str(payload["file"]))
        except MemoryError:
            return StageExecutionResult(
                StageDisposition.BLOCKED, failure_code=MEMORY_ALLOCATION_REFUSED
            )
        except (DataError, StrategyRefused, OSError) as error:
            code = (
                error.code
                if isinstance(error, StrategyRefused)
                else public_failure(error, "strategy_judge.stopped")
            )
            return StageExecutionResult(StageDisposition.BLOCKED, failure_code=code)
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

    def _judge(self, trial: str, file: str) -> str:
        """Run the try to its end and answer with its scorecard's digest."""
        workspace = self.session.workspace
        log, held = ledger()
        if (ended := file_result(log, trial)) is not None:  # stopped after it was kept
            return ended.scorecard
        strategy = kept(resolve_confined(workspace, CHECKED), file)
        running = start(
            log, held, trial, file, judge=strategy_trial.JUDGE, costs=_COSTS, actor=_HOST
        )
        folder = make_confined_parents(workspace, f"{_KEPT}/{trial}/any").parent
        try:
            scorecard = strategy_trial.judge_try(
                workspace,
                workspace_feature_catalog(workspace),
                strategy,
                running,
                folder,
                now_us=world_reads.cutoff(utc_now()),
                lived=lived_days(history.read_forward_record()),
            )
            digest = self._publish(scorecard)
            result = strategy_trial.file_result(scorecard, digest)
            record_result(log, held, trial, result, actor=_HOST)
        except StrategyRefused as error:
            if error.code in _MACHINES:
                raise
            digest = self._publish(_did_not_run(strategy, running, error))
            fault = _FAULTS.get(error.code, FileFault.REFUSED_ANSWER)
            record_failure(log, held, trial, fault, digest, actor=_HOST)
        shutil.rmtree(folder)
        return digest

    def _publish(self, scorecard: dict[str, Any]) -> str:
        document = json.dumps(scorecard, sort_keys=True, allow_nan=False).encode()
        return scorecard_store(self.session.workspace).publish_document(
            category=CATEGORY, payload=document, extension="json"
        )

    def verify_stage(
        self, *, evidence: tuple[TaskEvidence, ...], **_stage: object
    ) -> tuple[TaskEvidence, ...]:
        """Read the scorecard back before the Task names it."""
        (item,) = evidence
        with full_content_proof():
            kept_scorecard(self.session.workspace, item.content_hash)
        return evidence

    def answer(self, trial: str, standing: StandingResult) -> dict[str, Any]:
        """The scorecard of a try that has ended, as it reads today."""
        scorecard = kept_scorecard(self.session.workspace, standing.scorecard)
        span = scorecard["span"]
        return {"status": "JUDGED", "trial": trial} | read_scorecard(
            scorecard,
            standing,
            held_through=sessions_held(self.session.workspace)[1],
            exported=was_exported(
                date.fromisoformat(span["first"]), date.fromisoformat(span["last"])
            ),
        )

    def status(self, task: TaskRecord, projection: TaskSafeProjection) -> dict[str, Any]:
        """What a judging Task's own state adds: its scorecard, or why it stopped and that the
        same command goes on."""
        trial = str(task.input.payload["trial"])
        if projection.lifecycle is TaskLifecycle.SUCCEEDED:
            standing = file_result(ledger()[0], trial)
            assert standing is not None  # the Task's one stage ends with it
            return {"scorecard": self.answer(trial, standing)}
        if projection.lifecycle is TaskLifecycle.BLOCKED and projection.latest_failure_code:
            return refused(projection.latest_failure_code)
        return {}


def _did_not_run(
    strategy: StrategyFile, trial: RunningTry, error: StrategyRefused
) -> dict[str, Any]:
    """The scorecard of a try its own file stopped: what was wrong, and what to change."""
    return {
        "file": strategy.hash,
        "judge": strategy_trial.JUDGE,
        "span": {"first": trial.first.isoformat(), "last": trial.last.isoformat()},
        "failed": refusal_words(error, f"{strategy.name}'s file"),
    }


def route(call: WorkspaceOperationCall[_Operations]) -> dict[str, Any]:
    """Enter a checked file and judge it, or answer with what the same bytes came to; the try is
    one of the open goal's the request works for, however many researches asked it."""
    request, operations = call.request, call.operations
    workspace = operations.workspace_session.workspace
    name = str(request.strategy_file)
    shown = f"{FOLDER}/{name}.py"
    now_us = world_reads.cutoff(utc_now())
    try:
        strategy = _checked(workspace, shown)
        log, held = ledger()
        provenance = REQUEST_PROVENANCE.get()
        actor = ("agent", provenance.vendor) if provenance and provenance.vendor else _HOST
        open_goal = operations.goals.attributed_goal(provenance)
        goal = None if open_goal is None else str(open_goal.goal_id)
        entered = (request.strategy_idea, request.strategy_label, request.strategy_chance)
        if None in entered:
            trial = newest_try(log, held, strategy.hash)
            if trial is None or any(part is not None for part in entered):
                return refused("strategy_judge.entry_needed")
            join(log, held, trial, goal, actor=actor)
            return _went_on(operations, strategy, trial, file_result(log, trial))
        if strategy.universe != LIST:
            return refused("strategy_judge.list_not_held") | {
                "detail": f"{shown} names the list {strategy.universe}; this workspace holds"
                f" {LIST} alone."
            }
        require_past_days(strategy)
        span = strategy_trial.judged_span(workspace, now_us=now_us)
        entry = _entry(request, strategy, span, now_us, goal)
        entry = replace(entry, model=operations.goals.session_model(provenance))
        made = enter(log, held, entry, actor=actor)
        standing = file_result(log, made.trial_id)
        answer = _went_on(operations, strategy, made.trial_id, standing)
        return answer if standing is not None else answer | _not_given(entry)
    except StrategyRefused as error:
        words = refusal_words(error, shown)
        return refused(error.code) | {"detail": f"{words['what']}; {words['change']}"}
    except DataError as error:
        code = public_failure(error, "strategy_judge.refused")
        return refused(code) | {"detail": error.failure.message}


def _went_on(
    operations: _Operations,
    strategy: StrategyFile,
    trial: str,
    standing: StandingResult | None,
) -> dict[str, Any]:
    """The scorecard of a try that has ended, or the Task that judges an open one."""
    command = operations.judge_task.for_try(trial, strategy.hash)
    if standing is not None:
        return command.answer(trial, standing)
    sent = operations.dispatcher.submit(command)
    if sent.task_id is None:
        return dict(sent.answer())
    task_id = str(sent.task_id)
    return {
        "status": sent.disposition,
        "trial": trial,
        "task_id": task_id,
        "lifecycle": sent.lifecycle,
        "next_requests": {"status": {"operation": "STATUS", "task_id": task_id}},
    }


def _checked(workspace: Path, shown: str) -> StrategyFile:
    """The file as `strategy check` last passed it; one edited since is refused."""
    try:
        source = resolve_confined(workspace, shown).read_bytes()
    except (OSError, WorkspaceSecurityError) as error:
        raise StrategyRefused(ABSENT, "there is no such file in this workspace") from error
    return kept(resolve_confined(workspace, CHECKED), read_strategy(source).hash)


def _entry(
    request: Any,
    strategy: StrategyFile,
    span: strategy_trial.JudgedSpan,
    now_us: int,
    goal: str | None,
) -> FileEntry:
    """What is written before the file's first day."""
    ((_, version),) = package_versions(("alphalattice",))
    return FileEntry(
        file=strategy.hash,
        judge=strategy_trial.JUDGE,
        costs=_COSTS,
        window={
            "cutoff_us": now_us,
            "universe": strategy.universe,
            "valid_from": span.first.isoformat(),
            "valid_to": span.last.isoformat(),
        },
        closes_us=span.closes_us,
        idea=request.strategy_idea,
        label=request.strategy_label,
        chance=request.strategy_chance,
        product_version=version,
        parent=request.changed_from,
        goal=goal,
        change=request.strategy_change,
        considered=None
        if request.strategy_considered is None
        else tuple(Considered(one.idea, one.why) for one in request.strategy_considered),
    )


def _not_given(entry: FileEntry) -> dict[str, list[str]]:
    """What the request left unsaid that only its agent knows, by the option that says it. The
    file is judged all the same."""
    unsaid = {
        "--change": entry.parent is not None and entry.change is None,
        "--considered": entry.considered is None,
    }
    named = [option for option, missing in unsaid.items() if missing]
    return {"not_given": named} if named else {}


def read_research(call: WorkspaceOperationCall[_Operations]) -> dict[str, Any]:
    """A goal's research from its question to its last try, or the workspace's loose tries for no
    goal, as known at the request's known time; refused by name for a goal not held then."""
    request, operations = call.request, call.operations
    known = request.experience_known_at
    try:
        found = _one_research(
            operations.workspace_session.workspace,
            None if request.goal_id is None else str(request.goal_id),
            operations.goals.store.declaration_of(request.goal_id),
            None if known is None else round(datetime.fromisoformat(known).timestamp() * 1e6),
        )
    except DataError as error:  # the read's own code, or the history unavailable
        return refused(public_failure(error, "experience.history_unavailable"))
    return found | {"known_at": known}


def read_researches(workspace: Path, store: GoalStore) -> dict[str, object]:
    """Every research of the workspace as a row of its record, the one asked last first: what it
    asked, how many tries it made and how many pass today, the one that stands farthest above
    nothing, and the newest note saved on it. Its loose tries are one row."""
    rows = []
    try:
        log, held = ledger()
        for goal in researched(log, held):
            declared = store.declaration_of(None if goal is None else UUID(goal))
            found = _one_research(workspace, goal, declared)
            if found["tries"] or found["to_test"]:
                rows.append(_row(found))
    except DataError as error:
        return refused(public_failure(error, "experience.history_unavailable"))
    return {"status": "RESEARCHES", "researches": rows}


def _row(found: Mapping[str, Any]) -> dict[str, Any]:
    tries = found["tries"]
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
    return {
        **{name: found[name] for name in shown},
        "asked_at": max((one["asked_at"] for one in tries), default=found["began_at"]),
        "to_test": len(found["to_test"]),
        "best": None if best is None else {name: best[name] for name in told if name in best},
        "tries": [
            {name: one.get(name) for name in ("number", "trial", "state", "word_today")}
            for one in tries
        ],
    }


def _one_research(
    workspace: Path,
    goal: str | None,
    declared: GoalDeclaration | None,
    known_us: int | None = None,
) -> dict[str, Any]:
    """The research of a goal under its question as `declared` now, or the loose tries for no goal;
    as known at an earlier moment, under the question it was opened with.

    The studies a goal of another kind ran, a first use's training among them, put a strategy to
    use: only those run for a stated idea are its research, and its own note is no lesson."""
    log, held = ledger()
    found = research(log, held, goal, known_us=known_us, apart={RISK_RETURN_PREPARATION_KIND})
    asked = declared is None or declared.kind == "RESEARCH"
    title, question = (
        (found.title, found.objective)
        if declared is None or known_us is not None
        else (declared.title, declared.objective)
    )
    ran = [one for one in found.studies if asked or one.question is not None]
    moments = {one.trial_id: one.asked_us for one in ran}
    names = version_names(workspace, [(one.label, one.file) for one in found.tries])
    lines = [
        *(
            (one.asked_us, _research_try(workspace, one, found.files_now) | {"name": name})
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
        "tried": len(tries),
        "measured": measured(tries),
        "passed": sum(one.get("word") == Word.BETTER.value for one in tries),
        "passed_today": sum(one.get("word_today") == Word.BETTER.value for one in tries),
        "files_tried_in_all": found.files_now,
        "lesson": _lesson(
            experiences.recorded(log, workspace=held, cutoff_us=known_us)[0],
            {goal if asked else None, *_ids(found)},
        ),
        "tries": tries,
        "to_test": [
            {"idea": one.text, "stated_at": _moment(one.stated_us)} for one in found.to_test
        ],
    }


def read_opened_try(query: Mapping[str, list[str]], workspace: Path) -> dict[str, object]:
    """The judged file's try the query names (`trial`), opened: its book and its list's on the same
    days, and what its file says of itself beside the one it was changed from; refused by name for
    a try with no such result."""
    trial = named(query, "trial")
    try:
        file, parent = files_of(*ledger(), trial)
        (scorecard,) = _judged(workspace, [trial])
    except DataError as error:
        return refused(public_failure(error, "experience.history_unavailable"))
    if scorecard is None:
        return refused("experience.trial_unknown")
    return {
        "status": "TRY",
        "trial": trial,
        **read_books(scorecard),
        "says": _told(workspace, file),
        "said_before": _told(workspace, parent),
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
            (scorecard,) = _judged(workspace, [trial])
        except DataError as error:
            return refused(public_failure(error, "experience.history_unavailable"))
        except (ValueError, LookupError, OSError) as error:
            code, why = _unread(error)
            lost.append({"trial": trial, "failure_code": code, "detail": why})
            continue
        if scorecard is None:
            return refused("experience.trial_unknown")
        held[trial] = scorecard
    if len(held) < 2:
        return {"status": "REFUSED"} | lost[0]
    beside = read_beside(list(held.values()))
    named = zip(held, beside["tries"], strict=False)
    tries = [{"trial": trial} | one for trial, one in named]
    return {"status": "COMPARED"} | beside | {"tries": tries, "lost": lost}


def few(keys: Sequence[str], named: str) -> None:
    """Refuses a comparison of fewer than two, of more than one picture holds, or of one twice."""
    if len(set(keys)) != len(keys) or not 2 <= len(keys) <= COMPARED:
        raise LocalWebError(f"local_web.query_parameter_invalid:{named}")


def _judged(workspace: Path, trials: Sequence[str]) -> list[dict[str, Any] | None]:
    """The scorecard of each try whose file ran over its span; None for any other."""
    log, held = ledger()
    found: list[dict[str, Any] | None] = []
    for trial in trials:
        result = None if files_of(log, held, trial)[0] is None else file_result(log, trial)
        measured = result is not None and result.lead is not None
        found.append(kept_scorecard(workspace, result.scorecard) if result and measured else None)
    return found


def _told(workspace: Path, file: str | None) -> dict[str, Any] | None:
    """How a file names itself, in how many parts it trades and the most one name may be; None
    where the workspace no longer keeps its checked bytes."""
    if (one := checked_file(workspace, file)) is None:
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
    if one.result is None:
        return said
    assert one.files_then is not None  # an ended try with a scorecard had started
    try:
        scorecard = kept_line(workspace, one.result.scorecard)
        return said | read_try(
            scorecard, one.result, files_then=one.files_then, files_now=files_now
        )
    except (ValueError, LookupError, OSError) as error:
        code, why = _unread(error)
        missing = code.startswith("content_store.artifact_missing")
        return said | {"state": "unreadable" if missing else "damaged", "why": why}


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
    "few",
    "read_compared",
    "read_opened_try",
    "read_research",
    "read_researches",
    "route",
]
