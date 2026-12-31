"""`strategy judge` of several versions: a set named in one request, judged by one Task.

The Task's first step checks each version and enters the set whole (`enter_set`), before any price
is read for one of them; each later step judges one version by the judge that judges a file alone,
under the bar of the whole set. A version its file stops ends as a file's try does, and the next
one goes on; only this computer's or the data's own fault stops the Task, and the same command
goes on where it stopped. An ended Task's versions that never began count no more.

The table is read from the record each time it is asked for, in the order the versions were named.
"""

from __future__ import annotations

import shutil
from collections.abc import Collection, Mapping, Sequence
from contextlib import suppress
from dataclasses import replace
from datetime import UTC, datetime
from math import prod
from threading import Lock
from typing import TYPE_CHECKING, Any, Final
from uuid import UUID

from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.domain_contracts.domain.errors import WorkspaceSecurityError
from alphalattice.capabilities.domain_contracts.host_stop import checkpoint
from alphalattice.control.product_host.composition.plain_refusals import (
    NO_LIST_YET,
    no_list_yet,
    refused,
)
from alphalattice.control.product_host.composition.strategy_judge_task import (
    Declared,
    StrategyJudgeCommand,
    checked_entry,
    file_refused,
    judge_of,
    lists_stand,
    lists_unsettled,
    missing_judgment_entry,
    moved_since,
    predecessor_of,
    search_for,
    sent_to_its_task,
    standing_try,
    still_asked,
)
from alphalattice.control.product_host.composition.strategy_scorecards import (
    kept_file,
    kept_line,
    version_names,
)
from alphalattice.control.product_host.composition.task_kinds import STRATEGY_SET_TASK_KIND
from alphalattice.control.product_host.scripts import runs
from alphalattice.control.product_host.strategies import kept_tables
from alphalattice.control.task_control import strategy_versions as versions
from alphalattice.control.task_control.authored_file import (
    identity,
    keep_named,
    kept,
    refusal_words,
)
from alphalattice.control.task_control.contracts import (
    ResearchGoal,
    ResearchPlan,
    TaskInputEnvelope,
    TaskLifecycle,
    TaskRecord,
    TaskReplan,
    TaskSafeProjection,
    WorkItemDefinition,
)
from alphalattice.control.task_control.file_exam import passed, source_of
from alphalattice.control.task_control.file_list import read_list
from alphalattice.control.task_control.strategy_authoring import came_from, examined
from alphalattice.control.task_control.strategy_child import MACHINES
from alphalattice.control.task_control.strategy_file import STRATEGY, StrategyFile
from alphalattice.control.task_control.strategy_guard import StrategyRefused
from alphalattice.control.workspace_runtime.paths import make_confined_parents, resolve_confined
from alphalattice.foundation.data_layer import history, scripts
from alphalattice.foundation.data_layer.history_file_results import newest_try
from alphalattice.foundation.data_layer.history_file_sets import (
    MOST,
    SetVersion,
    StandingSet,
    Version,
    VersionRan,
    end_set,
    ends_by,
    enter_set,
    key_of,
    newest_set,
    ran,
    read_set,
    say_with,
    sets_of,
)
from alphalattice.foundation.data_layer.history_file_tries import (
    Considered,
    SearchEntry,
    VersionKey,
    entry_of,
    join,
    ledger,
    still_stands,
    version_key,
    versions_held,
)
from alphalattice.foundation.data_layer.log import uuid7
from alphalattice.foundation.feature_engine.catalog.contracts import FeatureCatalog
from alphalattice.foundation.feature_engine.runtime.strategy_days import sessions_held
from alphalattice.foundation.market_data_ops.storage import world_reads
from alphalattice.interface.local_application.cli_contract import REQUEST_PROVENANCE, worded
from alphalattice.interface.local_application.failure_codes import public_failure
from alphalattice.interface.local_application.strategy_lines import line_named, value_said
from alphalattice.interface.local_application.strategy_set_report import came_to, notes
from alphalattice.investment.portfolio_strategy_lab.application import strategy_trial
from alphalattice.investment.portfolio_strategy_lab.reporting.strategy_lead import Word
from alphalattice.kernel.clock import utc_now
from alphalattice.markets import Market

if TYPE_CHECKING:
    from alphalattice.control.product_host.composition.operation_route_families import (
        WorkspaceOperationCall,
    )

_HOST: Final = ("host", "host")
_ENTER: Final = "enter"
_NAMED: Final = f"{STRATEGY.folder}/.named"
"""Where the bytes of a set wait for its first step, by their hash and under its own id: what runs
is what was named, whatever becomes of the files meanwhile."""
_ENDED: Final = frozenset({TaskLifecycle.SUCCEEDED, TaskLifecycle.CANCELLED})
_LONGEST_LABEL: Final = 60
_ASKING: Final = Lock()
"""One request at a time finds whether its set stands and sends it."""


_ITS_OWN: Final = {
    "strategy_judge.history_too_short": "learn from fewer sessions",
    "strategy_judge.learns_without_sectors": "work from factors, ranks and returns",
    "strategy_judge.list_not_held": "name a list this workspace holds",
    "strategy_judge.list_too_short": "name a longer list",
    "strategy_judge.list_not_prepared": "name companies whose prices are here, or judge it in a"
    " workspace whose own list has them",
    "strategy_judge.list_without_industries": "name a shorter list",
}
"""What to change in a file whose learning or whose list asks more than this workspace holds, by
its refusal: its own, so that the other versions go on."""


class StrategySetCommand(StrategyJudgeCommand):
    """Judge a set of versions on a Task worker, one after another."""

    command_kind = task_kind = STRATEGY_SET_TASK_KIND
    replans = (TaskReplan(task_kind=STRATEGY_SET_TASK_KIND, admitting="STRATEGY_JUDGE"),)
    declared = Declared(
        "judge",
        "strategy-set",
        "JUDGE_A_SET_OF_VERSIONS",
        lambda _: "ComparedVersions",
        lambda _: "Judge every version of a set against the bar the whole set has to pass.",
        "strategy_judge.stopped",
    )

    def of(self, asked: Mapping[str, Any]) -> StrategySetCommand:
        """Bind a set as it was asked for."""
        return type(self)(self.host, asked)

    def _work(self) -> tuple[TaskInputEnvelope, ResearchGoal, ResearchPlan]:
        """One step that enters the set, and one for each version."""
        assert self.entered is not None
        envelope, goal, plan = super()._work()
        enter = WorkItemDefinition.create(
            stage_id=_ENTER, dependency_ids=(), verifier_id=self._verifier
        )
        judged = (
            WorkItemDefinition.create(
                stage_id=f"version_{at:02d}", dependency_ids=(_ENTER,), verifier_id=self._verifier
            )
            for at in range(1, len(self.entered["versions"]) + 1)
        )
        return (
            envelope,
            goal,
            ResearchPlan.create(
                goal_hash=plan.goal_hash,
                workflow_definition_hash=plan.workflow_definition_hash,
                verifier_catalog_hash=plan.verifier_catalog_hash,
                work_items=(enter, *judged),
            ),
        )

    def execute(self, task_id: UUID, *, expected_task_hash: str | None = None) -> None:
        """Run or recover the Task, and end the set where it was cancelled."""
        super().execute(task_id, expected_task_hash=expected_task_hash)
        self.cancelled(self.session.task_control_registry.task(task_id))

    def cancelled(self, task: TaskRecord) -> None:
        """End the set of a Task that was cancelled; nothing for any other."""
        if task.lifecycle is TaskLifecycle.CANCELLED:
            set_id = str(task.input.payload["set"])
            # the request that cancelled it and the Task it stopped both come here, at once
            kept_bytes = resolve_confined(self.session.workspace, _NAMED) / set_id
            shutil.rmtree(kept_bytes, ignore_errors=True)
            end_set(*ledger(), set_id, actor=_HOST)

    def _came_to(self, payload: Mapping[str, Any], stage: str) -> str:
        """The set as it was entered, or a version's scorecard, by its document's name."""
        if stage == _ENTER:
            return self._enter(payload)
        held = read_set(*ledger(), str(payload["set"]))
        assert held is not None  # the first step entered it
        one = held.versions[int(stage.rpartition("_")[2]) - 1]
        if one.trial is None:
            return self._publish({"set": held.set_id, "file": one.file, "refused": one.refused})
        return self._judge(judge_of({}), one.trial, one.file, of_set=held.set_id)

    def _waiting(self, set_id: str) -> Any:
        """The folder that keeps the bytes of a set until it is entered."""
        place = f"{_NAMED}/{set_id}/any"
        return make_confined_parents(self.session.workspace, place).parent

    def _enter(self, asked: Mapping[str, Any]) -> str:
        """Check each version, then enter all of them in one write."""
        log, held = ledger()
        set_id = str(asked["set"])
        folder = self._waiting(set_id)
        if read_set(log, held, set_id) is None:
            now_us = world_reads.cutoff(utc_now())
            named: list[Version] = []
            search = None
            if asked["over"] is not None:  # the ones past the number are entered with the reason
                limit, reason = asked["over"]
                own = {one["file"] for one in asked["versions"]}
                others = {key for key in self.waiting(asked["goal"]) if key[0] not in own}
                places = limit - len(others - versions_held(log, asked["goal"]))
                search = SearchEntry(places, reason)
            for one in asked["versions"]:
                checkpoint()  # a check is a few seconds, and a set may be ended between two
                first = all(before.entry is None for before in named)
                named.append(self._checked(asked, one, folder, now_us, search, first=first))
            spans = [one.entry.window["valid_to"] for one in named if one.entry is not None]
            words = {name: asked[name] for name in ("goal", "label", "idea", "chance")}
            enter_set(
                *(log, held, set_id, named),
                **words,
                valid_to=max(spans, default=utc_now().date().isoformat()),
                scripts=_said_with(asked),
                actor=(asked["by"][0], asked["by"][1]),
            )
        shutil.rmtree(folder)
        return self._publish(
            {"set": set_id, "versions": [one["file"] for one in asked["versions"]]}
        )

    def _checked(
        self,
        asked: Mapping[str, Any],
        one: Mapping[str, Any],
        folder: Any,
        now_us: int,
        search: SearchEntry | None,
        *,
        first: bool,
    ) -> Version:
        """A version with its entry, or with why its check refused it.

        Raises:
            StrategyRefused: This computer cannot run a check now.
        """
        workspace = self.session.workspace
        named = {"name": one["name"], "file": one["file"], "varies": one["varies"]}
        if one["refused"] is not None:
            return Version(**named, entry=None, refused=one["refused"])
        log, held = ledger()
        try:
            file = kept(folder, one["file"], STRATEGY)
            if file.tables or kept_file(workspace, file.hash, STRATEGY) is None:
                passed(workspace, STRATEGY, file, examined(workspace, _factors(), _rows_now))
            entered = (asked["idea"], one["label"][:_LONGEST_LABEL], asked["chance"])
            standing = standing_try(workspace, file, now_us)
            entry = checked_entry(
                workspace, file, entered, asked["goal"], now_us, standing=standing
            )
        except StrategyRefused as error:
            if error.code in MACHINES:
                raise
            said = refusal_words(error, STRATEGY.shown(one["name"]), STRATEGY)
            return Version(**named, entry=None, refused=said)
        except DataError as error:
            change = _ITS_OWN.get(error.failure.code)
            if change is None:
                raise
            words = {"what": error.failure.message, "change": change}
            return Version(**named, entry=None, refused={"code": error.failure.code} | words)
        source = came_from(file)
        weighed = asked["considered"] if first else None
        entry = replace(
            entry,
            parent=asked["changed_from"]
            or (None if source is None else newest_try(log, held, source)),
            change=one["change"],
            considered=None if weighed is None else tuple(Considered(*idea) for idea in weighed),
            model=asked["model"],
            search=search,
            file_name=one["name"] if asked["named"] else None,
        )
        return Version(**named, entry=entry, source=source)

    def _last_judged(self, of: Market | None, now_us: int) -> str | None:
        """The last session a file on a list of this market that does not learn is judged through
        here, as its entry says; None where the place has no price of that market."""
        workspace = self.session.workspace
        with suppress(DataError):
            span = strategy_trial.judged_span(workspace, None, now_us=now_us, of=of)
            return str(span.last.isoformat())
        with suppress(DataError):  # too few prices to judge any
            return str(sessions_held(workspace, of=of)[1].isoformat())
        return None

    def _tasks(self) -> list[TaskRecord]:
        """The Tasks of sets, the last admitted first."""
        held = self.session.task_control_registry.tasks()
        return [task for task in reversed(held) if task.task_kind == self.task_kind]

    def last(self, key: str) -> TaskRecord | None:
        """The last Task of a set of these versions while it goes on or stands stopped; None where
        it was judged whole or ended, and where there is none."""
        named = (task for task in self._tasks() if task.input.payload["key"] == key)
        task = next(named, None)
        return None if task is None or task.lifecycle in _ENDED else task

    def asked(self, call: WorkspaceOperationCall[Any], names: Sequence[str]) -> dict[str, Any]:
        """Answer a request that names several versions (`route`)."""
        return route(call, names)

    def waiting(self, goal: str) -> set[VersionKey]:
        """The versions of a goal's sets that were sent and are not entered yet: each holds its
        place in the number of versions the goal declared."""
        return {
            version_key(one["file"], one["rows"])
            for task in self._tasks()
            if task.lifecycle not in _ENDED and task.input.payload["goal"] == goal
            if read_set(*ledger(), str(task.input.payload["set"])) is None
            for one in task.input.payload["versions"]
            if one["rows"] is not None
        }

    def judging(self) -> dict[str, UUID]:
        """The files of the sets that go on now, each with its Task."""
        return {
            str(one["file"]): task.task_id
            for task in reversed(self._tasks())
            if task.lifecycle not in _ENDED | {TaskLifecycle.BLOCKED}
            for one in task.input.payload["versions"]
        }

    def send(self, asked: Mapping[str, Any]) -> dict[str, Any]:
        """Send a set to its Task."""
        return sent_to_its_task(self.host.dispatcher, self.of(asked), set=str(asked["set"]))

    def set_status(
        self, task: TaskRecord, projection: TaskSafeProjection, goals: Any
    ) -> dict[str, Any]:
        """What the Task's own state adds: the table so far, and why it stopped where it did."""
        found = read_set(*ledger(), str(task.input.payload["set"]))
        body = {} if found is None else {"versions": self.table(found)}
        goal, tries = goals.attributed_goal(REQUEST_PROVENANCE.get()), found.tries if found else ()
        if tries and projection.lifecycle is TaskLifecycle.SUCCEEDED:
            return body | still_asked(goals.store, self.session.workspace, tries[-1], goal)
        if tries:
            body |= search_for(goals.store, goal, tries[-1])
        if projection.lifecycle is TaskLifecycle.BLOCKED and projection.latest_failure_code:
            return body | refused(projection.latest_failure_code)
        return body

    def tables(self, goal: str | None, set_id: str | None = None) -> list[dict[str, Any]]:
        """The tables of a goal's sets, the last named first; or of the one set of this id."""
        if set_id is None:
            held = sets_of(*ledger(), goal)
        else:
            held = [one for one in (read_set(*ledger(), set_id),) if one is not None]
        stood = ran(ledger()[0], held) if held else {}
        return [self._table(one, stood[one.set_id]) for one in held]

    def table(self, held: StandingSet) -> dict[str, Any]:
        """A set as it stands."""
        return self._table(held, ran(ledger()[0], [held])[held.set_id])

    def _table(self, held: StandingSet, tries: Mapping[str, VersionRan]) -> dict[str, Any]:
        """A sentence of what came of a set, then its versions in the order they were named."""
        # The log says a try runs until it has a result, so the Tasks say which of them do.
        at_work = self.judging() if any(one.result is None for one in tries.values()) else {}
        rows = [
            self._row(at, one, held, tries.get(one.trial or ""), at_work)
            for at, one in enumerate(held.versions, 1)
        ]
        labels = [
            stood.label if (stood := tries.get(x.trial or "")) else None for x in held.versions
        ]
        called = [
            (label or _varied(one.varies) or one.name, one.file)
            for label, one in zip(labels, held.versions, strict=True)
        ]
        titles = version_names(self.session.workspace, called, lambda: [None] * len(called))
        for row, title in zip(rows, titles, strict=True):
            row["title"] = title
        lists = {one["varies"].get(versions.LIST_LINE) for one in rows} - {None}
        if len(lists) < 2:  # they all run on one list, which is no part of what sets them apart
            for one in rows:
                one["varies"].pop(versions.LIST_LINE, None)
        of = [one for one in rows if one["state"] != "refused"]
        came = [one for one in of if one["state"] in {"judged", "failed", "unread"}]
        better = [one for one in came if one.get("word") == Word.BETTER.value]
        said = {
            "set": held.set_id,
            "label": held.label,
            "idea": held.idea,
            "chance": held.chance,
            "of": len(of),
            "done": len(came),
            "passed": len(better),
        }
        ends_at = None
        if len(came) < len(of) and held.ended is None:
            goes_on = at_work.keys() & {one.file for one in held.versions}
            last = ends_by(held.set_id, tries, utc_now().timestamp() * 1e6) if goes_on else None
            said["ends_at"] = ends_at = None if last is None else _moment(last)
        return said | {
            "in_words": came_to(
                *(rows, came, better, ends_at, held.ended, held.sealed), one_list=len(lists) < 2
            ),
            "notes": notes(rows, held.scripts),
            **({"scripts": [dict(one) for one in held.scripts]} if held.scripts else {}),
            "lines": {line: line_named(line) for one in rows for line in one["varies"]},
            "rows": rows,
        }

    def _row(
        self,
        number: int,
        one: SetVersion,
        held: StandingSet,
        stood: VersionRan | None,
        at_work: Collection[str],
    ) -> dict[str, Any]:
        """One version: what it varies, where it stands and what it came to."""
        said: dict[str, Any] = {
            "number": number,
            "name": one.name,
            "varies": dict(one.varies),
            "said": {line: value_said(line, value) for line, value in one.varies.items()},
            "trial": one.trial,
        }
        if stood is None:
            return said | {"state": "refused", "failed": one.refused}
        if stood.files_then is not None:
            said["files_counted"] = stood.files_then
        if stood.files_first is not None:
            said["files_counted_first"] = stood.files_first
        if stood.began_us is not None and stood.of_set != held.set_id:
            said["judged_before"] = True
        if stood.result is None:
            return said | {"state": self._open_state(one, held, stood, at_work)}
        assert stood.files_then is not None  # it ran
        try:
            line = kept_line(self.session.workspace, stood.result.scorecard)
        except (ValueError, LookupError, OSError) as error:
            code = public_failure(error, "strategy_judge.scorecard_unreadable")
            return said | {"state": "unread", "why": code}
        read = judge_of(line).read_try(
            line, stood.result, files_then=stood.files_then, files_now=stood.files_now
        )
        said |= {name: read[name] for name in ("word", "word_today")}
        if "failed" in read:
            return said | {"state": "failed", "failed": read["failed"]}
        book, at = line["strategy"], line.get("read_from")
        return said | {
            "state": "judged",
            "lead": read["lead"],
            **({"t": read["t"], "mark": read["mark"]} if "t" in read else {}),
            "deepest_fall": book["deepest_fall"],
            "costs_a_year": book.get("costs_a_year"),
            "cash": book.get("cash"),
            "from": read["from"],
            "to": read["to"],
            # A scorecard of an early release does not say when its prices were read.
            **(
                {"prices": {"known_at": _moment(at["known_us"]), "content": at["market"]}}
                if at
                else {}
            ),
        }

    def _open_state(
        self, one: SetVersion, held: StandingSet, stood: VersionRan, at_work: Collection[str]
    ) -> str:
        """Where a version with no result stands: it runs while a Task is there to judge it."""
        if held.ended is not None:
            return "never_ran" if stood.began_us is None else "cut_short"
        if stood.state == "running" and (
            one.file in at_work or self.host.judge_task.under_way(str(one.trial), one.file)
        ):
            return "running"
        return "waiting"


def _factors() -> list[str]:
    return [one.factor_id for one in FeatureCatalog.load().factors]


def _rows_now(file: StrategyFile) -> dict[str, str]:
    """What the rows of each kept table a file names hash to now, on the Host's own log."""
    log, held = ledger()
    bound = kept_tables.bind(log.read, history.data_root(), held, file)
    return {name: one.content for name, one in bound.items()}


def _rows_held(file: StrategyFile | None) -> dict[str, str] | None:
    """`_rows_now`, none where its check will refuse what it names; None where the bytes named hold
    no strategy, so that they are never a version of a search."""
    if file is None:
        return None
    try:
        return _rows_now(file) if file.tables else {}
    except (StrategyRefused, DataError):
        return {}


def _moment(at_us: float) -> str:
    return datetime.fromtimestamp(at_us / 1e6, UTC).isoformat(timespec="seconds")


def route(call: WorkspaceOperationCall[Any], names: Sequence[str]) -> dict[str, Any]:
    """Judge several versions named in one request, by their files or by the lines
    of one: the set that stands of them is answered with its table or its Task, and any other is
    sent."""
    request, operations = call.request, call.operations
    workspace = operations.workspace_session.workspace
    if request.file_kind is not None:
        return refused("strategy_set.strategies_only")
    if request.strategy_claim is not None:
        return refused("strategy_judge.claim_of_one_file")
    shown = STRATEGY.shown(names[0])
    try:
        if request.strategy_vary is None:
            made = _files(workspace, names)
        elif len(names) > 1:
            return refused("strategy_set.one_file_varies")
        else:
            base = STRATEGY.read(source_of(workspace, STRATEGY, names[0]))
            choices = versions.choices(base, versions.asked(request.strategy_vary))
            if (of := prod(map(len, choices.values()))) > MOST:
                return _too_many(of)
            made = versions.written(base, names[0], choices)
        named = {identity(one.source): one for one in reversed(made)}  # the first of a twice named
        order = dict.fromkeys(identity(one.source) for one in made)
        if len(order) > MOST:
            return _too_many(len(order))
        log, held = ledger()
        provenance = REQUEST_PROVENANCE.get()
        goal = operations.goals.attributed_goal(provenance)
        goal_id = None if goal is None else str(goal.goal_id)
        command: StrategySetCommand = operations.set_task
        key = key_of(goal_id, order)
        with _ASKING:
            stands = newest_set(log, held, key)
            works = runs.work_of(operations)
            said = runs.said(operations, request, key)
            actor = ("agent", provenance.vendor) if provenance and provenance.vendor else _HOST
            tries = {} if stands is None else ran(log, [stands])[stands.set_id]
            files = {file: _strategy_in(named[file].source) for file in order}
            moved = None
            if stands is not None and all(one.ended_us is not None for one in tries.values()):
                judged = ((one.trial, files.get(one.file)) for one in stands.versions)
                of_each = {trial: file for trial, file in judged if trial and file is not None}
                moved = moved_since(workspace, of_each, world_reads.cutoff(utc_now()))
            if stands is not None and moved is None and _answers_for(command, stands, tries):
                again = _record(stands, said, goal_id, actor)
                return runs.warned(_went_on(operations, stands, tries, goal), again)
            sent = command.last(key)
            stopped = sent is not None and sent.lifecycle is TaskLifecycle.BLOCKED
            left = stopped and stands is not None and sent.input.payload["set"] == stands.set_id
            if sent is not None and not left:
                asked = sent.input.payload
                its, number = (log, held, str(asked["set"])), _said_with(asked)
                if said is not None and say_with(*its, said, number, actor=actor):
                    again = [_waits(said)]
                else:  # it is entered, and goes on
                    again = _record(read_set(*its), said, goal_id, actor)
                return runs.warned(command.send(asked), again)
            entered = (request.strategy_idea, request.strategy_label, request.strategy_chance)
            if None in entered:
                return missing_judgment_entry(entered) | (moved or {})
            if said is None and scripts.unsaid(log.read, held, *works):
                return refused("strategy_judge.script_tries_needed")
            parent, unknown = request.changed_from, None
            if parent is not None:
                parent, unknown = predecessor_of(call, parent, next(iter(order)), made[0].name)
            if unknown is not None:
                return unknown
            read = [one for one in files.values() if one is not None]
            if (unsettled := lists_unsettled(call, read)) is not None:
                return unsettled
            rows = {file: _rows_held(one) for file, one in files.items()}
            plan, over = None if goal is None else goal.declaration.search, None
            if goal_id is not None and plan is not None:
                held_there = versions_held(log, goal_id) | command.waiting(goal_id)
                left = max(0, plan.versions - len(held_there))
                new = {version_key(file, held) for file, held in rows.items() if held is not None}
                new -= held_there
                if len(new) > left:
                    if request.search_overrun_reason is None:
                        slots = {"limit": plan.versions, "left": left, "new": len(new)}
                        said = worded("strategy_set.search_left", slots=slots)
                        return refused("strategy_judge.search_overrun_reason_required") | {
                            "versions_left": left,
                            "detail": said,
                        }
                    over = [plan.versions, request.search_overrun_reason]
            _keep_all(
                command,
                workspace,
                set_id := uuid7(),
                [x for x in named.values() if x.refused is None],
            )
            if stands is not None:  # one that stopped on a list that has other names by now
                end_set(log, held, stands.set_id, actor=actor)
            weighed = request.strategy_considered
            sent_now = command.send(
                {
                    "set": set_id,
                    "key": key,
                    "goal": goal_id,
                    **dict(zip(("idea", "label", "chance"), entered, strict=True)),
                    "considered": None if weighed is None else [[o.idea, o.why] for o in weighed],
                    "scripts": None if said is None else [*said],
                    "changed_from": parent,
                    "over": over,
                    "named": goal is not None and goal.declaration.kind == "RESEARCH",
                    "model": operations.goals.session_model(provenance),
                    "by": list(actor),
                    "versions": [
                        {
                            "name": named[file].name,
                            "label": _label(named[file], request.strategy_vary),
                            "file": file,
                            "rows": rows[file],
                            "varies": dict(named[file].varies),
                            "change": named[file].change,
                            "refused": _refusal_of(named[file]),
                        }
                        for file in order
                    ],
                }
            )
            return runs.warned(sent_now, [] if said is None else [_waits(said)])
    except StrategyRefused as error:
        return file_refused(error, shown)
    except DataError as error:
        code = public_failure(error, "strategy_judge.refused")
        if code == NO_LIST_YET:
            return no_list_yet(workspace)
        return refused(code) | {"detail": error.failure.message}


def _record(
    stands: StandingSet | None, said: scripts.Said | None, goal: str | None, actor: tuple[str, str]
) -> list[dict[str, str]]:
    """Count the number said with a set that is entered, beside the try of its first version, and
    say what it came to: the set's own table keeps the one it was entered with."""
    if said is None or stands is None:
        return []
    if not stands.tries:
        return [runs.warning("strategy_set.count_none", said)] if said.tried else []
    spoken = join(*ledger(), stands.tries[0], goal, compared=said, actor=actor)
    if spoken is not None and spoken.counts:
        return [runs.warning("strategy_set.count_added", said)]
    return runs.taken(said, spoken)


def _said_with(asked: Mapping[str, Any]) -> scripts.Said | None:
    """What was said of scripts with the set a Task was sent, whichever version sent it."""
    kept = asked["scripts"]
    return None if kept is None else scripts.Said.stored(kept, asked["key"])


def _waits(said: scripts.Said) -> dict[str, str]:
    return runs.warning("strategy_set.count_waits", said)


def _label(one: versions.Written, vary: Sequence[str] | None) -> str:
    """What a version is called among the tries: by the lines the request varies, or by the name
    its author gave its file."""
    return _varied(one.varies) if vary else one.name


def _varied(varies: Mapping[str, str]) -> str:
    return ", ".join(f"{line} {value}" for line, value in varies.items())


def _files(workspace: Any, names: Sequence[str]) -> list[versions.Written]:
    """The files a request names, with the lines that set them apart and what each changed from
    the one it was copied from. One that is no strategy is named by its bytes: its check says so."""
    sources = [source_of(workspace, STRATEGY, name) for name in names]
    files = [_strategy_in(source) for source in sources]
    apart = iter(versions.apart([file for file in files if file is not None]))
    made = []
    for name, source, file in zip(names, sources, files, strict=True):
        before = None if file is None else kept_file(workspace, came_from(file), STRATEGY)
        change = None if before is None or file is None else versions.changed(before, file)
        varies = {} if file is None else next(apart)
        made.append(versions.Written(name, source, varies, change))
    return made


def _strategy_in(source: bytes) -> StrategyFile | None:
    """The strategy these bytes hold; None where its check will say why they hold none."""
    try:
        return STRATEGY.read(source)
    except StrategyRefused:
        return None


def _refusal_of(one: versions.Written) -> dict[str, str] | None:
    """Why no file can hold a version, as its row says it; None for one that is written."""
    if one.refused is None:
        return None
    error = StrategyRefused(versions.VALUE_INVALID, one.refused)
    said: dict[str, str] = refusal_words(error, STRATEGY.shown(one.name), STRATEGY)
    return said


def _too_many(of: int) -> dict[str, Any]:
    slots = {"of": of, "most": MOST}
    detail = worded("strategy_set.too_many_of", slots=slots)
    return refused("strategy_set.too_many") | {"detail": detail}


def _keep_all(command: StrategySetCommand, workspace: Any, set_id: str, made: Any) -> None:
    """Write each version that is no file yet, and keep the bytes of all for the Task.

    Raises:
        StrategyRefused: `strategy_set.file_exists`: a file of that name says something else.
    """
    for one in made:
        try:
            path = make_confined_parents(workspace, STRATEGY.shown(one.name))
            if path.exists() and path.read_bytes() != one.source:
                words = f"{STRATEGY.shown(one.name)} is there and says something else"
                raise StrategyRefused("strategy_set.file_exists", words)
        except (OSError, WorkspaceSecurityError) as error:
            raise StrategyRefused(STRATEGY.absent, f"{one.name} cannot be written") from error
    for one in made:
        keep_named(command._waiting(set_id), one.source)
        path = resolve_confined(workspace, STRATEGY.shown(one.name))
        if not path.exists():
            path.write_bytes(one.source)


def _answers_for(
    command: StrategySetCommand, stands: StandingSet, tries: Mapping[str, VersionRan]
) -> bool:
    """Whether a set answers for the same versions asked for now: not once it was ended, nor once
    all of it was judged and the prices of one version's own market are a month further than it
    was judged to, nor while a list one of them names comes to other names than were entered. A
    set no version of which was entered answers for a month, where the files alone are at fault."""
    if stands.ended is not None:
        return False
    now = utc_now()
    if not stands.tries:
        asked_on, today = stands.valid_to, now.date().isoformat()
        return still_stands("completed", asked_on, today) and not any(
            map(_may_clear, stands.versions)
        )
    log, _ = ledger()
    now_us, entered = world_reads.cutoff(now), [entry_of(log, trial) for trial in stands.tries]
    if all(one.ended_us is not None for one in tries.values()):
        through: dict[str | None, str | None] = {}
        for one in entered:
            of = None if (named := read_list(one.universe)) is None else named.venue
            market = None if of is None else of.id
            if market not in through:
                through[market] = command._last_judged(of, now_us)
            # where that market has no price here now, the list itself is asked about next
            if not still_stands("completed", one.last, through[market] or one.last):
                return False
    return lists_stand(command.session.workspace, stands.tries, now_us)


def _may_clear(one: SetVersion) -> bool:
    """Whether what a version was refused for may be otherwise by now, its file the same: a list,
    prices or a kept table it asks for."""
    code = "" if one.refused is None else one.refused["code"]
    return code in _ITS_OWN or code.startswith("strategy.table_")


def _went_on(
    operations: Any, stands: StandingSet, tries: Mapping[str, VersionRan], goal: Any
) -> dict[str, Any]:
    """A standing set's table; with the Task that goes on where some of it has not run."""
    command: StrategySetCommand = operations.set_task
    table = command._table(stands, tries)
    if table["done"] == table["of"]:
        workspace = operations.workspace_session.workspace
        store = operations.goals.store
        asked = still_asked(store, workspace, stands.tries[-1], goal) if stands.tries else {}
        return {"status": "JUDGED", "set": stands.set_id, "versions": table} | asked
    task = command.last(stands.key)
    payload = task.input.payload if task is not None else _asked_again(stands)
    said = search_for(operations.goals.store, goal, stands.tries[-1]) if stands.tries else {}
    return command.send(payload) | {"versions": table} | said


def _asked_again(stands: StandingSet) -> dict[str, Any]:
    """The input of a Task that goes on with an entered set: its first step finds it there."""
    return {
        "set": stands.set_id,
        "key": stands.key,
        "goal": stands.goal,
        **{name: getattr(stands, name) for name in ("idea", "label", "chance")},
        "considered": None,
        "scripts": None,
        "changed_from": None,
        "over": None,
        "named": False,
        "model": None,
        "by": list(_HOST),
        "versions": [
            {
                "name": one.name,
                "file": one.file,
                "rows": {},
                "varies": dict(one.varies),
                "change": None,
                "refused": None,
            }
            for one in stands.versions
        ],
    }


__all__ = ["StrategySetCommand", "route"]
