"""Everything done in a workspace, in one list, and one of it whole by its id.

The log says which entries there are, in what order, how each ended and what was tried and learnt
(`history_entries`), and the list opens no artifact, so it says of a day only that its words stand
in its report. One entry whole is read from its own record too: a goal's revision, a day's
delivery's first screen, a loose file's scorecard. Every word is read where it stands and nothing
is worked out for an agent: what was not written is null, and an entry whose record cannot be read
keeps its row, its id and the reason.
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from contextlib import suppress
from datetime import date, datetime, timedelta
from difflib import unified_diff
from typing import TYPE_CHECKING, Any, Final, Protocol, cast
from uuid import UUID

from alphalattice.capabilities.data import market_days
from alphalattice.capabilities.domain_contracts.domain.errors import WorkspaceSecurityError
from alphalattice.capabilities.validation.chance import TOGETHER, bar
from alphalattice.control.product_host.composition.local_web_query import (
    OwnDays,
    _optional,
    days_of,
    moment,
    named,
)
from alphalattice.control.product_host.composition.plain_refusals import refused
from alphalattice.control.product_host.composition.strategy_scorecards import (
    SearchReading,
    goal_search,
    kept_line,
    version_names,
)
from alphalattice.control.product_host.composition.task_kinds import PORTFOLIO_UPDATE_TASK_KIND
from alphalattice.control.product_host.composition.work_process import process_of, scripts_of
from alphalattice.control.product_host.goals.standing import (
    delivered,
    is_listed,
    of_the_host,
    stands,
    why_of,
    works_held,
)
from alphalattice.control.product_host.publication.goals import (
    opened_by_host,
)
from alphalattice.control.task_control.authored_file import Kind, kept
from alphalattice.control.task_control.file_list import OWN_LIST
from alphalattice.control.task_control.model_file import MODEL
from alphalattice.control.task_control.strategy_file import STRATEGY, StrategyRefused
from alphalattice.control.workspace_runtime.paths import resolve_confined
from alphalattice.foundation.data_layer import lessons
from alphalattice.foundation.data_layer.directions import answers
from alphalattice.foundation.data_layer.history_entries import (
    KINDS,
    Entry,
    EntryKind,
    EntryPage,
    EntryStudy,
    EntryTask,
    EntryTry,
    done,
    entries,
    factor_works,
    idea_of,
    read_on,
    studies,
    title_of,
)
from alphalattice.foundation.data_layer.history_file_research import research
from alphalattice.foundation.data_layer.history_file_results import file_result
from alphalattice.foundation.data_layer.history_runtime import opened_log
from alphalattice.foundation.data_layer.history_work_facts import TryFacts, WorkFacts, work_facts
from alphalattice.foundation.data_layer.work_words import Judged, standing
from alphalattice.foundation.market_data_ops.storage.listing_markets import own_market
from alphalattice.interface.local_application.failure_codes import public_failure
from alphalattice.interface.local_application.goals import is_first_use
from alphalattice.interface.local_application.record_report import (
    SHORT,
    STAYS,
    FileCame,
    asked_said,
    came_said,
    entry_language,
    entry_word,
    factors_asked,
    files_said,
    go_on_said,
    short,
    spoken,
    step_names,
    step_word,
    untold_in,
    why_said,
    work_name,
)
from alphalattice.interface.local_application.review_page import verdict_words
from alphalattice.interface.local_application.strategy_lines import change_said
from alphalattice.interface.local_application.strategy_page import strategy_name
from alphalattice.interface.local_application.web import (
    LocalWebError,
)
from alphalattice.investment.portfolio_strategy_lab.reporting.strategy_lead import (
    Adds,
    Lead,
    Word,
    word,
)
from alphalattice.investment.portfolio_strategy_lab.reporting.strategy_scorecard import (
    adds_of,
    on_todays_members,
)

if TYPE_CHECKING:
    from pathlib import Path

    from alphalattice.control.product_host.publication.goals import GoalStore
    from alphalattice.foundation.data_layer.history_file_results import StandingResult
    from alphalattice.foundation.data_layer.log import HostLog
    from alphalattice.interface.local_application.factor_page import FactorCame
    from alphalattice.interface.local_application.goals import (
        Goal,
        GoalReference,
        GoalSubmission,
    )
    from alphalattice.interface.local_application.person_report import Language
    from alphalattice.interface.local_application.portfolio_research import OperationCaller
    from alphalattice.interface.local_application.process_page import ProcessPage

    from .operation_route_families import WorkspaceOperationCall

PAGE: Final = 50
"""How many entries a page holds unless fewer are asked for, and at most."""
UNREADABLE: Final = "research_history.entry_unreadable"
STATES: Final = ("running", "open", "finished", "stopped", "dropped")
"""How an entry of the list can stand, as the log tells it. One opened by its id can be `unreadable`
too: its own record is read only then."""
_GOAL_ENDS: Final = {"OPEN": None, "COMPLETE": "done", "ABANDONED": "dropped"}
WORDS: Final = {
    Word.BETTER: "passed",
    Word.UNTOLD: "untold",
    Word.REPEATS: "repeats",
    Word.WORSE: "failed",
    Word.LUCK: "failed",
    Word.TOO_SHORT: "short",
    Word.DID_NOT_RUN: "none",
    None: "none",
}
"""A result's word as the list files it: the lead passed its bar, stood above it on a list that
cannot tell or by what earlier files had shown, did not, or tells nothing."""
_DONE_KINDS: Final = ("day", "research", "backtest", "factor", "model")
_DAYS_SHOWN: Final = 366
_COUNTED: Final = 10
"""The most goals one read counts the steps of."""
"""The most days one read counts over."""
_LEFT: Final = {
    Word.BETTER: "passed",
    Word.UNTOLD: "untold",
    Word.REPEATS: "repeats",
    Word.WORSE: "worse",
    Word.LUCK: "luck",
    Word.TOO_SHORT: "short",
}
"""The sentence of why a try was left, by its word."""
_REPORTS: Final = frozenset({"RESEARCH_UPDATE_READBACK", "EVIDENCE_CRO_EXPORT", "COMMITTEE_READ"})
"""The reads among a goal's evidence that are a day's; every other is a study."""
_WORD_ORDER: Final = ("passed", "untold", "repeats", "failed", "short", "none")
_OF_A_FILING: Final = ("form", "filed", "address", "accession")
_OF_A_TRY: Final = ("word", "trial", "change")
"""What a try's line among the evidence carries of its own."""


class _Goals(Protocol):
    @property
    def clock(self) -> Callable[[], datetime]: ...
    @property
    def store(self) -> GoalStore: ...
    @property
    def read(self) -> Callable[[Any, str], dict[str, Any]]: ...
    def record(self, goal: Goal) -> dict[str, Any]: ...
    def exported(
        self, goal: Goal, caller: str, *, entry: dict[str, Any] | None = None
    ) -> dict[str, Any]: ...


class _Judged(Protocol):
    def answer(
        self, trial: str, standing: StandingResult, /, *, language: Language
    ) -> dict[str, Any]: ...


class _Sets(Protocol):
    def tables(self, goal: str | None, set_id: str | None = None, /) -> list[dict[str, Any]]: ...


class _Experiments(Protocol):
    def readback(self, task_id: UUID, /) -> dict[str, Any]: ...


class _Host(Protocol):
    @property
    def goals(self) -> _Goals: ...
    @property
    def experiments(self) -> _Experiments: ...
    @property
    def judge_task(self) -> _Judged: ...
    @property
    def set_task(self) -> _Sets: ...
    @property
    def workspace_session(self) -> Any: ...
    def tasks(self) -> dict[str, object]: ...
    def pending_decisions(self, *, caller: OperationCaller) -> dict[str, object]: ...
    def review_page(self, publication: str, language: Language) -> dict[str, Any]: ...
    def today(
        self,
        day: str | None,
        language: Language,
        book: str | None = None,
        update: str | None = None,
    ) -> dict[str, object]: ...


def route(call: WorkspaceOperationCall[_Host]) -> dict[str, object]:
    """Serve the list, or the entry of an id."""
    request = call.request
    if request.operation == "RECORD_SHOW":
        assert request.record_id is not None
        return show(call.operations, request.record_id, export=bool(request.record_export))
    return listing(
        call.operations,
        kind=cast("EntryKind | None", request.record_kind),
        state=request.record_state,
        words=request.record_words,
        cursor=request.history_cursor,
        limit=request.history_limit or PAGE,
        stopped_for=call.caller if request.record_state == "stopped" else None,
    )


_ASKED: Final = frozenset(
    {"kind", "state", "words", "cursor", "id", "day", "tz", "done", "member", "version"}
)
"""What the page may ask of the list."""


def read_workbench_record(host: _Host, query: Mapping[str, list[str]]) -> dict[str, object]:
    """The page's read: a page of the list, or one entry by its id, each as the commands answer it
    with what its row needs beside (`_faced`); or how many works stand each way (`states`)."""
    if set(query) == {"states"}:
        return _states(host)
    if set(query) - _ASKED:
        raise LocalWebError("workbench.query_field_unknown")
    days = days_of(query)
    if (last := _optional(query, "done")) is not None:
        if not (last.isdecimal() and 0 < int(last) <= _DAYS_SHOWN):
            raise LocalWebError("local_web.query_parameter_invalid:done")
        return _done_by_day(host, int(last), days)
    asked = {name: _optional(query, name) for name in ("kind", "state", "words", "cursor")}
    if (work := _optional(query, "id")) is not None:
        entry = show(host, work, faced=True)
        steps = _steps_known(host, entry)
        if steps is None:
            return entry
        return entry | {
            "process": steps.count(),
            "paused_seconds": steps.paused_seconds(),
            "later": [one["said"] for one in steps.later()],
        }
    for name, known in (("kind", KINDS), ("state", STATES)):
        if asked[name] is not None and asked[name] not in known:
            raise LocalWebError(f"local_web.query_parameter_invalid:{name}")
    return listing(
        host,
        kind=cast("EntryKind | None", asked["kind"]),
        state=asked["state"],
        words=asked["words"],
        cursor=asked["cursor"],
        faced=True,
        done_on=days,
        under=_under(query),
    )


def _under(query: Mapping[str, list[str]]) -> dict[str, set[int]] | None:
    """The works of the member asked for by their ids, each with the versions it had; of one version
    alone where that is named."""
    from ....interface.local_application.project_team import project_team  # lazy: on use
    from .committee import reads_bundles  # lazy: on use

    member, version = _optional(query, "member"), _optional(query, "version")
    if member is None or (opened := opened_log()) is None:
        return None
    if version is not None and not version.isdecimal():
        raise LocalWebError("local_web.query_parameter_invalid:version")
    team = project_team(*opened)
    if (one := team.member(member)) is None:
        return {}
    works = team.works(one, reads_bundles(one.key))
    return {work: at for work, at in works.items() if version is None or int(version) in at}


def read_workbench_process(host: _Host, query: Mapping[str, list[str]]) -> dict[str, object]:
    """The page's read of how a goal's work was done: every step it took, a long text of it cut,
    or one step whole by its key (`step`); or of several goals (`of`) how many each took, how many
    were lost and how long it paused."""
    if set(query) - {"goal_id", "step"} and set(query) != {"of"}:
        raise LocalWebError("workbench.query_field_unknown")
    if works := query.get("of"):
        if len(works) > _COUNTED:
            raise LocalWebError("local_web.query_parameter_invalid:of")
        taken = {work: steps_of(host, work) for work in works}
        counts = {work: None if one is None else one.tally() for work, one in taken.items()}
        return {"status": "PROCESS_COUNTS", "works": counts}
    entry = show(host, named(query, "goal_id"), faced=True)
    steps = _steps_taken(host, entry)
    if steps is None:
        return entry if "refusal" in entry else {"status": "NO_PROCESS", "id": entry.get("id")}
    if (key := _optional(query, "step")) is None:
        return steps.answer()
    if (step := steps.whole(key)) is None:
        raise LocalWebError("local_web.query_parameter_invalid:step")
    return {"status": "PROCESS_STEP", "id": entry["id"], "step": step}


def steps_of(host: _Host, work: str) -> ProcessPage | None:
    """The steps of a goal; None for one whose record cannot be read."""
    return _steps_known(host, show(host, work, faced=True))


def _steps_taken(host: _Host, entry: Mapping[str, Any]) -> ProcessPage | None:
    """The steps of the entry shown; None for one that is no goal's or whose record is lost."""
    if entry.get("source") != "goal" or entry["state"] == "unreadable":
        return None
    goal = host.goals.store.head(UUID(entry["id"]))
    return None if goal is None else process_of(host, goal, entry, spoken())


def _steps_known(host: _Host, entry: Mapping[str, Any]) -> ProcessPage | None:
    """The steps of an entry where they are one part of an answer: None too where its records cannot
    be read, so that the entry, or the others asked for with it, stands without them."""
    try:
        return _steps_taken(host, entry)
    except (ValueError, LookupError, OSError) as error:
        public_failure(error, UNREADABLE)  # its incident is in the log
        return None


def word_said(one: Judged) -> dict[str, Any]:
    """The person's word on a work, as an answer says it."""
    return {
        "id": one.id,
        "word": one.word,
        "said": one.said,
        "said_at": moment(one.said_us),
        "stage": one.stage,
        "redone_by": one.redone_by,
    }


def _states(host: _Host) -> dict[str, object]:
    """How many of the works the list holds stand each way."""
    opened = opened_log()
    if opened is None:
        return refused("experience.history_unavailable")
    log, workspace = opened
    held = works_held(log, workspace, told=False).entries
    stood = Counter(stands(one)[0] for one in held)
    return {"status": "STATES", "states": {state: stood[state] for state in STATES}}


def _done_by_day(host: _Host, last: int, days: OwnDays) -> dict[str, object]:
    """How much came to a result of its own on each of the reader's last days, by kind; from the
    first such day on where that is later."""
    opened = opened_log()
    if opened is None:
        return refused("experience.history_unavailable")
    ended: dict[date, dict[str, set[str]]] = {}
    for one in done(*opened, is_listed):
        ended.setdefault(days.of(one.at_us), {}).setdefault(one.kind, set()).add(one.own)
    today = host.goals.clock().astimezone(days.zone).date()
    first = max(min(ended, default=today), today - timedelta(days=last - 1))
    shown = [first + timedelta(days=n) for n in range((today - first).days + 1)]
    return {
        "status": "DONE",
        "days": [
            {
                "date": day.isoformat(),
                "counts": {kind: len(ended.get(day, {}).get(kind, ())) for kind in _DONE_KINDS},
            }
            for day in shown
        ],
    }


def listing(
    host: _Host,
    *,
    kind: EntryKind | None = None,
    state: str | None = None,
    words: str | None = None,
    cursor: str | None = None,
    limit: int = PAGE,
    faced: bool = False,
    done_on: OwnDays | None = None,
    under: Mapping[str, int | None] | None = None,
    stopped_for: OperationCaller | None = None,
) -> dict[str, object]:
    """A page of this workspace's entries, the last moved first.

    Args:
        host: The Host's operations, for the session and the workspace asked of.
        kind: Only this kind.
        state: Only those that stand so.
        words: Only those whose id, title, question, conclusion or lesson holds every word.
        cursor: The `next` of the page before.
        limit: How many rows at most.
        faced: Whether each row is for the Workbench's page (`_faced`).
        done_on: The reader's days; where they name one, only what has something done on it.
        under: Only these works, each with the version of a member it ran under.
        stopped_for: The caller asking for the stopped and quiet-open inventory.

    Returns:
        The rows, how many of each kind the workspace holds, or the day asked for, whatever else
        was asked, how many the filter found and where the next page goes on; refused by name while
        no history is open, and for a cursor this read never gave.
    """
    opened = opened_log()
    if opened is None:
        return refused("experience.history_unavailable")
    after = None
    if cursor is not None and (after := _position(cursor)) is None:
        return refused("record.cursor_unknown")
    log, workspace = opened
    folder = host.workspace_session.workspace
    on = None if done_on is None else done_on.asked
    sifted = bool(state or (words and words.split()) or on is not None or under is not None)
    page = entries(
        log,
        holds=is_listed,
        workspace=workspace,
        kind=kind if on is None else None,
        after=None if sifted else after,
        limit=None if sifted else limit + 1,
    )
    page, language = _measured(page, folder), spoken()
    rows = [
        (
            one,
            _row(one, page, language) | _by_itself(host, log, one, page, language),
        )
        for one in page.entries
    ]
    total, counts = page.total, dict(page.counts)
    if done_on is not None and on is not None:
        stood = {one.work for one in done(log, workspace, is_listed) if done_on.of(one.at_us) == on}
        rows = [found for found in rows if found[0].subject in stood]
        counts = {name: sum(one.kind == name for one, _ in rows) for name in KINDS}
        rows = [found for found in rows if kind in (None, found[0].kind)]
    if sifted:
        rows = [
            found
            for found in rows
            if _asked_for(found[1], state, words, include_quiet=stopped_for is not None)
        ]
        if under is not None:
            rows = [
                (one, row | {"versions": sorted(under[one.subject])})
                for one, row in rows
                if one.subject in under
            ]
        total = len(rows)
    stopped = (
        _stopped_summary(host, stopped_for, rows, page.files_now)
        if stopped_for is not None
        else None
    )
    if sifted and after is not None:
        rows = [found for found in rows if (found[0].moved_seq, found[0].opened_seq) < after]
    shown = rows[:limit]
    return {
        "status": "RECORD",
        "total": total,
        "counts": counts,
        "next": _cursor(shown[-1][0]) if len(rows) > limit else None,
        "entries": _faced(host, shown, page) if faced else [row for _, row in shown],
        **({"stopped_summary": stopped} if stopped is not None else {}),
    }


def _stopped_summary(
    host: _Host,
    caller: OperationCaller,
    rows: Sequence[tuple[Entry, dict[str, Any]]],
    files: int,
) -> dict[str, object]:
    """Counts from their own workspace readers, and from the matching records before pagination."""
    tasks = host.tasks()
    decisions = host.pending_decisions(caller=caller)
    active = tasks.get("tasks")
    pending = decisions.get("decisions")
    without_verdict = {
        attempt.trial
        for entry, _ in rows
        for attempt in entry.tries
        if _try_word(attempt, files) is None
    }
    return {
        "queued_tasks": (
            sum(task.get("lifecycle") == "QUEUED" for task in active)
            if isinstance(active, list) and not tasks.get("refusals")
            else None
        ),
        "pending_decisions": (
            len(pending) if isinstance(pending, list) and not decisions.get("refusals") else None
        ),
        "tries_without_verdict": len(without_verdict),
        "reasons_unrecorded": sum(row["reason"] is None for _, row in rows),
        "read_with": {
            "queued_tasks": "task list",
            "pending_decisions": "decision list",
            "tries_without_verdict": "record show <id>",
        },
    }


def named_here(page: EntryPage, work: str, workspace: str) -> Entry | dict[str, object]:
    """The one entry of `page` that `work` names in this workspace, by its id or the id's last
    `SHORT` characters; else the refusal that says why there is not one."""
    if len(work) < SHORT or not page.entries:
        return refused("record.id_unknown")
    here = [one for one in page.entries if one.workspace == workspace]
    if not here:
        return refused("record.in_another_workspace")
    if len(here) > 1:
        whole = {
            one.subject: {"operation": "RECORD_SHOW", "record_id": one.subject} for one in here
        }
        return refused("record.id_ambiguous") | {"next_requests": whole}
    return here[0]


def works_of(host: _Host, log: HostLog, workspace: str) -> EntryPage:
    """Every work the list holds, with what the scorecards of its tries say (`_measured`)."""
    return _measured(works_held(log, workspace), host.workspace_session.workspace)


def every_work(host: _Host, log: HostLog, workspace: str) -> EntryPage:
    """Every work of a workspace, those included that the list leaves out (`is_listed`)."""
    return _measured(entries(log, workspace=workspace), host.workspace_session.workspace)


def work_elsewhere(log: HostLog, work: str) -> Entry | None:
    """A work by its whole id in whichever workspace of the store holds it, None for none."""
    return next((one for one in entries(log, work=work).entries if one.subject == work), None)


def faced_rows(
    host: _Host, log: HostLog, page: EntryPage, chosen: Sequence[Entry]
) -> list[dict[str, Any]]:
    """The rows of some works of a page, each as the Workbench's list holds it."""
    language = spoken()
    rows = [
        (
            one,
            _row(one, page, language) | _by_itself(host, log, one, page, language),
        )
        for one in chosen
    ]
    return _faced(host, rows, page)


def listed_title(host: _Host, log: HostLog, page: EntryPage, entry: Entry) -> str | None:
    """The name alone that the list has for a work, of a page read without its words: only the
    words that this name is made of are read."""
    if not of_the_host(entry):
        return _title(entry, page) or title_of(log, entry)
    if entry.day is not None:
        return _title(entry._replace(title=None), page)
    if len({one.label for one in entry.tries if one.label}) > 1:
        first, *others = entry.tries  # several files are named by the idea of the first
        idea = idea_of(log, entry.subject, first.trial)
        entry = entry._replace(tries=(first._replace(idea=idea), *others))
    return _done_in(host, log, entry, spoken())[0]


def show(host: _Host, work: str, *, export: bool = False, faced: bool = False) -> dict[str, object]:
    """The entry of an id whole: its row, who asked it and did it, what it rests on, what was
    weighed and not done, what it taught, what comes next and which of it was taken up, and where
    it stopped with the command that goes on. Its report leaves out what stays with the person.

    Args:
        host: The Host's operations, which hold each kind's own record.
        work: The entry's id, or its last `SHORT` characters.
        export: Whether to compose its report too, as one page (`html`).
        faced: Whether it is for the Workbench's page (`_faced`), which says a day and a file by
            their own figures and reads neither's report.
    """
    opened = opened_log()
    if opened is None:
        return refused("experience.history_unavailable")
    log, workspace = opened
    page = _measured(entries(log, work=work.lower()), host.workspace_session.workspace)
    entry = named_here(page, work, workspace)
    if not isinstance(entry, Entry):
        return entry
    goal, lost = recorded(host.goals.store, entry)
    if goal is not None:
        entry = _as_recorded(entry, goal)
    language = spoken()
    if export and entry.source != "file":
        language = entry_language(_row(entry, page, language))
    row = _row(entry, page, language) | _by_itself(host, log, entry, page, language) | lost
    search = None if goal is None else goal_search(host.goals.store, goal)
    row |= _search_entry(goal, row, search, language)
    owed = row.get("search", {}).get("owed")
    if faced:
        (row,) = _faced(host, [(entry, row)], page)
    began = None if goal is None else host.goals.store.session_work(goal)
    body = row | _rest(
        log, entry, goal, row, page, language, began, host.workspace_session.workspace
    )
    if faced:
        told = [one["line"] for one in body["taught"]] if teaching(log, (entry,)) else []
        told = lessons.for_a_person(log, told) if told else []
        body["taught"] = [one for one in body["taught"] if one["line"] in told]
    body |= _about(log, entry, goal, body["rests_on"], host)
    if entry.source in {"goal", "set"}:
        of_a_goal = entry.source == "goal"
        asked = (entry.subject, None) if of_a_goal else (None, entry.subject)
        body["sets"] = host.set_task.tables(*asked)
    body |= (
        {"best": None}
        if owed
        else _weighed(entry, page, body["tries_list"], host.workspace_session.workspace, language)
    )
    if goal is not None and not (faced or export) and (ran := scripts_of(host, goal)):
        body["scripts"] = ran
    if goal is not None:
        body["judged"] = next(map(word_said, standing(log, workspace, [entry.subject])), None)
        reviews = [ref.request.get("review_publication_hash") for ref in goal.references]
        for review in dict.fromkeys(filter(None, reviews)):
            body["rests_on"] += _filings(host, str(review), language)
    record, document = "", None
    read = None if faced else {"day": _day, "file": _file}.get(entry.source)
    if read is not None and row["state"] in {"finished", "stopped"}:
        try:
            said, record, document = read(host, log, body, language, export)
            body |= said
        except (ValueError, LookupError, OSError) as error:
            code, why = why_of(public_failure(error, UNREADABLE))
            body |= {"state": "unreadable", "reason_code": code, "reason": why}
    if export:
        body = {name: value for name, value in body.items() if name not in STAYS}
    answer: dict[str, object] = {"status": "RECORD_ENTRY", **body}
    if not export:
        return answer
    if goal is not None:  # its own page, drawn once, with this entry
        document = str(host.goals.exported(goal, "HUMAN", entry=body)["html"])
    return answer | {"html": document or _framed(host, body, record)}


def entry_title(work: str) -> tuple[str, str] | None:
    """The one entry of this workspace with that id, or the end of it: its id and its title."""
    if len(work) < SHORT or (opened := opened_log()) is None:
        return None
    log, workspace = opened
    page = entries(log, work=work.lower())
    here = [one for one in page.entries if one.workspace == workspace]
    if len(here) != 1:
        return None
    return here[0].subject, _title(here[0], page) or here[0].subject


def goal_entry(
    goal: Goal,
    workspace: Path,
    search: SearchReading | None = None,
    session_work: str | None = None,
) -> dict[str, Any]:
    """The entry of a goal's revision, for the page the goal is exported as from its `workspace`,
    also where the log does not hold the goal; `session_work` as `GoalStore` says it."""
    opened = opened_log()
    log = None if opened is None else opened[0]
    page = EntryPage((), {}, 0, 0, {}, {}) if log is None else entries(log, work=str(goal.goal_id))
    page = _measured(page, workspace)
    if page.entries:
        (entry,) = page.entries
    else:
        asked = round(goal.intent_registered_at.timestamp() * 1e6)
        moved = round(goal.recorded_at.timestamp() * 1e6)
        first = is_first_use(goal.declaration.kind)
        entry = Entry(
            "goal", "day" if first else "research", str(goal.goal_id), goal.workspace_id, None,
            None, None, 0, asked, None, None, None, None, moved, 0, None, None, None, first, None,
            (),
        )  # fmt: skip
        log = None
    entry = _as_recorded(entry, goal)
    language = entry_language(_row(entry, page, "en"))
    row = _row(entry, page, language)
    row |= _search_entry(goal, row, search, language)
    body = row | _rest(log, entry, goal, row, page, language, session_work)
    return {name: value for name, value in body.items() if name not in STAYS}


def _search_entry(
    goal: Goal | None, row: Mapping[str, Any], search: SearchReading | None, language: Language
) -> dict[str, Any]:
    """The exact file a goal's conclusion rests on and the declared versions still owed."""
    if goal is None or search is None:
        return {}
    said = {"search": search.account()}
    if goal.submission is None or goal.submission.rests_on is None:
        return said
    found = search.conclusion(str(goal.submission.rests_on), language)
    if "sentence" in found:
        said["conclusion"] = " ".join(filter(None, (row.get("conclusion"), found["sentence"])))
    return said


def _measured(page: EntryPage, workspace: Path) -> EntryPage:
    """The page with what the log does not keep of a try, read from its scorecard: the days of one
    judged before the log had them, and of one that leads as a better one would, whether it was
    judged on today's members and what it added to the files before it. One whose scorecard cannot
    be read stays without: it has no word for want of its days, and is never called better."""

    def known(one: EntryTry) -> EntryTry:
        leads = one._replace(todays_members=False)
        if one.sessions is not None and _try_word(leads, page.files_now) is not Word.BETTER:
            return one
        if (line := _line(workspace, one)) is None or "failed" in line:
            return one
        return one._replace(
            sessions=int(line["span"]["sessions"]),
            todays_members=on_todays_members(line),
            adds=adds_of(line),
        )

    held = (one._replace(tries=tuple(map(known, one.tries))) for one in page.entries)
    return page._replace(entries=tuple(held))


def _framed(host: _Host, body: dict[str, Any], record: str) -> str:
    from alphalattice.interface.local_application.experiment_report import (  # lazy: an export
        render_entry,
    )

    return render_entry(body, record, workspace=host.workspace_session.workspace)


def _exported(host: _Host, document: dict[str, Any]) -> dict[str, Any]:
    """An export as its own owner makes it, checked against what it rests on."""
    from alphalattice.interface.local_application.portfolio_research import (  # lazy: an export
        validate_request_document,
    )

    request = validate_request_document(document).to_operation_request()
    return host.goals.read(request, "HUMAN")


def _filings(host: _Host, review: str, language: Language) -> list[dict[str, Any]]:
    """The filings a published review quotes, each with its page at the SEC, its form and when it
    was filed; one line of why, for a review that cannot be read."""
    try:
        shown = host.review_page(review, language)
    except (ValueError, LookupError, OSError) as error:
        code, why = why_of(public_failure(error, UNREADABLE))
        return [_basis("filing", None, why, code=code)]
    known = {row["entity"]: row["name"] or row["ticker"] for row in shown.get("holdings", ())}
    return [
        _basis(
            "filing",
            known.get(company, company),
            " · ".join(filter(None, (filing["form"], filing["filed"]))),
            **{key: filing[key] for key in _OF_A_FILING},
        )
        for company, filings in shown.get("filings", {}).items()
        for filing in filings
        if filing["passages"]
    ]


def _day(
    host: _Host, _log: HostLog, entry: Mapping[str, Any], language: Language, export: bool
) -> tuple[dict[str, Any], str, str | None]:
    """What a day's delivery says first: the answer, its figures and what the reader is told; and,
    for an export, its own whole report."""
    shown: dict[str, Any] = host.today(None, language, update=entry["id"])
    if shown["status"] != "TODAY":
        return {}, "", None
    verdict, counts = shown["verdict"], shown["counts"]
    review = shown["reviewed"]["publication"] if shown["review"] == "DELIVERED" else None
    figures = {
        **{key: counts[key] for key in ("held", "opened", "exited") if key in counts},
        "top": shown["top"]["now"],
    }
    said = {
        **({} if verdict is None else {"conclusion": verdict["words"]}),
        "conclusion_in_report": verdict is None and entry["conclusion"] is None,
        "found": shown["notices"],
        "rests_on": [
            _basis("figure", entry_word(f"figure.{key}", language), str(value))
            for key, value in figures.items()
        ]
        + ([] if review is None else _filings(host, review, language)),
    }
    if not export:
        return said, "", None
    named = {} if review is None else {"review_publication_hash": review}
    selected = {"operation": "EXPERIMENT_DELIVERY_EXPORT", **shown["selector"], **named}
    body = _exported(host, selected)
    return said, "", str(body.get("presentation", {}).get("html") or body["html"])


def _file(
    host: _Host, log: HostLog, entry: Mapping[str, Any], language: Language, export: bool
) -> tuple[dict[str, Any], str, str | None]:
    """What a loose file's scorecard says, what a person asks first said first, and that its list
    cannot tell in the report's language; for one its own fault stopped, what was wrong and what
    to change."""
    from alphalattice.interface.local_application.experiment_report import (  # lazy: an export
        record_facts,
    )

    standing = file_result(log, entry["id"])
    if standing is None:  # stopped by its Task, not by its own fault
        return {}, "", None
    scorecard = host.judge_task.answer(entry["id"], standing, language=language)
    lines = [untold_in(line, language) for line in scorecard["in_words"]]
    scorecard, failed = scorecard | {"in_words": lines}, scorecard.get("failed")
    # Its verdict, what it earned, and why the verdict stands.
    said: dict[str, Any] = {"conclusion": " ".join(lines[:3]), "found": lines[3:]}
    if failed is not None:
        said |= {"reason": failed["what"]}
        said["stopped"] = entry["stopped"] | {"why": failed["what"], "go_on": failed["change"]}
    return said, record_facts(scorecard) if export else "", None


def _position(cursor: str) -> tuple[int, int] | None:
    """The row a cursor names; None for one this read never gave."""
    moved, _, opened = cursor.partition("-")
    return (int(moved), int(opened)) if moved.isdecimal() and opened.isdecimal() else None


def _cursor(entry: Entry) -> str:
    return f"{entry.moved_seq}-{entry.opened_seq}"


def recorded(store: GoalStore, entry: Entry) -> tuple[Goal | None, dict[str, Any]]:
    """A goal's current revision, or how its row says that it cannot be read."""
    if entry.source != "goal":
        return None, {}
    try:
        if (goal := store.head(UUID(entry.subject))) is not None:
            return goal, {}
        code = "goal.head_invalid"
    except (ValueError, OSError) as error:
        code = public_failure(error, UNREADABLE)
    known, why = why_of(code)
    return None, {"state": "unreadable", "reason_code": known, "reason": why}


def _as_recorded(entry: Entry, goal: Goal) -> Entry:
    """The entry with the words and the end of this revision of its goal."""
    came, done = goal.submission, goal.completion
    ended = goal.recorded_at if done is None else done.checked_at
    return entry._replace(
        title=goal.declaration.title,
        asked=goal.declaration.objective,
        state=_GOAL_ENDS[goal.state],
        ended_us=None if goal.state == "OPEN" else round(ended.timestamp() * 1e6),
        outcome=None if came is None else came.outcome,
        came=goal.change_reason if came is None else came.summary,
    )


def _row(entry: Entry, page: EntryPage, language: Language) -> dict[str, Any]:
    """One entry as the list says it."""
    standing, code, reason = stands(entry)
    judged = [_try_word(one, page.files_now) for one in entry.tries]
    came = [WORDS[one] for one in judged]
    ended = None if entry.ended_us is None else moment(entry.ended_us)
    concluded = _conclusion(entry, judged, page, language)
    return {
        "id": entry.subject,
        "kind": entry.kind,
        "title": _title(entry, page),
        "asked": entry.asked,
        "conclusion": concluded,
        "conclusion_in_report": entry.source == "day" and concluded is None and ended is not None,
        "outcome": entry.outcome,
        "lesson": next(iter(_lessons(entry)), None),
        "state": standing,
        "reason": reason,
        "reason_code": code,
        "word": _first_of(came),
        "tries": len(came),
        "passed": came.count("passed"),
        "opened_at": moment(entry.opened_us),
        "moved_at": moment(entry.moved_us),
        "finished_at": ended,
    }


def _first_of(came: Sequence[str]) -> str:
    """The one word of several tests: the first of theirs in the order they lead in."""
    return next((one for one in _WORD_ORDER if one in came), "none")


def _moment_of(log: HostLog, until: int | None) -> float:
    """When a place in the log was written, past every moment where none is named."""
    held = "SELECT recorded_us FROM event WHERE seq <= ? ORDER BY seq DESC LIMIT 1"
    return math.inf if until is None else next((one[0] for one in log.read(held, (until,))), 0)


def teaching(log: HostLog, works: Iterable[Entry], until: int | None = None) -> frozenset[str]:
    """Those of these works whose lessons are for the person who reads them, by what each had done
    at a place in the log, else by now. A first use teaches its agent the commands, and so does
    session work the Host opened by itself that tested no file and no factor: how a command wants
    its fields is no finding of a research. A lesson of any other work that is about a command says
    so itself (`lessons.for_a_person`)."""
    asked = [one for one in works if not one.first_use]
    session = [one for one in asked if of_the_host(one)]
    by = _moment_of(log, until) if session else 0
    tested = {one.subject for one in session if any(x.asked_us <= by for x in one.tries)}
    tested |= factor_works(log, until) if len(tested) < len(session) else set()
    return frozenset(one.subject for one in asked if not of_the_host(one) or one.subject in tested)


def _by_itself(
    host: _Host, log: HostLog, entry: Entry, page: EntryPage, language: Language
) -> dict[str, Any]:
    """What the row of a work the Host opened by itself for a session says in place of its goal's
    words, nothing for any other: a day as itself, whose report has its answer; else what was done
    by the idea or the names of its files and by its studies, what its tests were asked and what
    each came to, with the lesson a review of its files recorded. What its agent closed it with is
    the agent's own and stands on the goal's record alone."""
    if not of_the_host(entry):
        return {}
    said: dict[str, Any] = dict.fromkeys(("asked", "conclusion", "outcome", "lesson"))
    if entry.day is not None:
        named = _title(entry._replace(title=None), page)
        return said | {"title": named, "conclusion_in_report": delivered(entry.day)}
    said["title"], asked = _done_in(host, log, entry, language)
    if entry.tries:
        idea = (entry.tries[0].idea or "").strip()
        said["asked"] = None if idea.rstrip(".\u3002") == said["title"] else idea or None
        came = [_came(one, page.files_now) for one in entry.tries]
        said["conclusion"] = files_said(came, language)
        return said | {"lesson": next(iter(_lessons(entry)), None)}
    if asked:
        said["asked"] = ("\uff1b" if language == "zh" else "; ").join(asked)
        said["conclusion"] = came_said(asked.values(), language)
        came = [one.state for one in asked.values()]
        said |= {"word": _first_of(came), "passed": came.count("passed")}
        said["lesson"] = next(iter(_lessons(entry)), None)
    return said


def _done_in(
    host: _Host, log: HostLog, entry: Entry, language: Language
) -> tuple[str | None, dict[str, FactorCame]]:
    """What a work that nobody asked by a question is called, by what was done in it, and what each
    of its factor tests came to, by what it was asked."""
    ran = studies(log, entry.subject)
    files = [(one.label, one.idea) for one in entry.tries]
    screens = [] if files else [one.task_id for one in ran if one.study.startswith("factor.")]
    tests = [_tested(host, task) for task in screens]
    studied = ((one.study, one.horizon) for one in ran)
    named = work_name(files, studied, language, factors_asked(tests, language))
    return named, {asked_said(one, language): one for one in tests if one is not None}


def _came(one: EntryTry, files: int) -> FileCame:
    """What a file's test came to now that `files` were tried, by the word its result has."""
    judged = _try_word(one, files)
    tells = one.error is not None and judged not in {None, Word.TOO_SHORT, Word.DID_NOT_RUN}
    needed = None
    if tells and one.sessions and one.error:
        held_to = _files_of(one, files)
        needed = bar(held_to, one.sessions, together=one.together or TOGETHER) * one.error
    name, ranks = one.label or short(one.trial), one.together is not None
    return FileCame(name, WORDS[judged], one.lead, one.error, needed, ranks)


def screened(host: _Host, log: HostLog, entry: Entry) -> FactorCame | None:
    """What the one factor study of a work that tried no file came to; None where it has none, or
    several."""
    held = () if entry.tries else studies(log, entry.subject)
    tasks = [one.task_id for one in held if one.study.startswith("factor.")]
    return _tested(host, tasks[0]) if len(tasks) == 1 else None


def _tested(host: _Host, task: str) -> FactorCame | None:
    """What a finished factor study was asked and came to; None where its results cannot be read,
    whose incident is in the log."""
    from .research_experiment_projection import factor_came  # lazy: a session's own test

    try:
        return factor_came(host.workspace_session.workspace, task, host.experiments.readback)
    except (ValueError, LookupError, OSError) as error:
        public_failure(error, UNREADABLE)
        return None


def _faced(
    host: _Host, shown: Sequence[tuple[Entry, dict[str, Any]]], page: EntryPage
) -> list[dict[str, Any]]:
    """Rows with what a page needs of them and an agent has no use for: where each is from, what
    names one that nobody gave a title, the finished update whose own report it opens, what its
    best try came to (`_led`) and, in a person's words, why it stopped."""
    language, faced = spoken(), []
    activations = getattr(host, "activations", None)
    names = (
        activations.own_names()
        if activations is not None
        and any(
            (entry.day and entry.day.package) or entry.source == "strategy_stop"
            for entry, _ in shown
        )
        else {}
    )
    for entry, row in shown:
        day = entry.day
        package = day.package if day is not None else None
        session = _positions_day(day, page)
        named = (names.get(package) or strategy_name(package, language)) if package else None
        if package and named != package:
            row = row | {"title": " · ".join(filter(None, (named, session)))}
        elif entry.source == "strategy_stop" and entry.title in names:
            row = row | {"title": _title(entry._replace(title=names[entry.title]), page)}
        errors = _errors_above(entry, page)
        owed = row.get("search", {}).get("owed")
        best = None if owed else max(errors, key=errors.__getitem__, default=None)
        faced.append(
            row
            | {
                "source": entry.source,
                # A set stands here whole from its first run: how many of its tries have a verdict.
                "tries_judged": sum(
                    _try_word(one, page.files_now) is not None for one in entry.tries
                ),
                **_led(next((one for one in entry.tries if one.trial == best), None)),
                "strategy": named,
                "session": session,
                "first_use": entry.first_use,
                "session_work": of_the_host(entry),
                "update": day.task_id if day is not None and delivered(day) else None,
                "why": why_said(row, entry.source, language),
            }
        )
    return faced


def _title(entry: Entry, page: EntryPage) -> str | None:
    """A day by its own names, its strategy and its session, whoever's goal it ran under, as a page
    names it; any other entry, and one whose update is not known yet, as it was titled."""
    if entry.source == "strategy_stop":
        label = entry_word("strategy_stopped", spoken())
        return f"{label} · {entry.title}" if entry.title else label
    if entry.day is None:
        return entry.title
    package = entry.day.package and strategy_name(entry.day.package, spoken())
    return " · ".join(filter(None, (package, _positions_day(entry.day, page)))) or entry.title


def _positions_day(day: EntryTask | None, page: EntryPage) -> str | None:
    """The day an update's positions are for, whether it finished or stopped: the session after the
    one whose prices it read. The log holds it once positions are published; the calendar, which
    takes a second to load, is asked for the others alone."""
    if day is None or day.session is None:
        return None
    if (opens_us := page.opens.get(day.session)) is not None:
        return moment(opens_us)[:10]
    return market_days.session_after(
        own_market(OWN_LIST), date.fromisoformat(day.session)
    ).isoformat()


def _conclusion(
    entry: Entry, judged: Sequence[Word | None], page: EntryPage, language: Language
) -> str | None:
    """What the entry came to in the words that stand for it: a submission's summary, a day's
    verdict, else what its review concluded, else a file's own word. A day no review was published
    of was not reviewed, once a later one has come to its verdict."""
    if entry.source == "strategy_stop" and entry.by_agent and entry.came:
        return entry_word("reason_by_agent", language, reason=entry.came)
    if entry.source == "strategy_stop" or (entry.source == "goal" and entry.state == "done"):
        return entry.came
    if entry.word is not None:
        return verdict_words(entry.word, language)["words"]
    if entry.note is not None:
        return str(entry.note["conclusion"])
    session = entry.task.session if entry.source == "day" and entry.task else None
    later = any(day > (session or day) for day, concluded in page.reviews.items() if concluded)
    if later and entry.state == "completed" and session not in page.reviews:
        return entry_word("not_reviewed", language)
    if entry.source == "set" and any(judged):
        return files_said([_came(one, page.files_now) for one in entry.tries], language)
    return str(judged[0]) if entry.source == "file" and judged and judged[0] else None


def _lessons(entry: Entry) -> list[str]:
    """What its current review says was learnt, each lesson in its own words."""
    held: Iterable[Any] = () if entry.note is None else entry.note["lessons"]
    return [str(one["lesson"] if isinstance(one, dict) else one) for one in held]


def _taught(entry: Entry, came: GoalSubmission | None, language: Language) -> list[str]:
    """Its lessons, else why its end said that there was nothing new."""
    said = _lessons(entry)
    if said or came is None or came.taught is None or came.taught.nothing_new is None:
        return said
    return [entry_word("nothing_new", language, why=came.taught.nothing_new)]


def _files_of(one: EntryTry, files: int) -> int:
    """How many files a try's bar counts now that `files` were tried: a restored one's stays as
    it was. The versions its own maker is said to have tried are counted beside them, as its
    scorecard counts them."""
    return (one.files_from_backup or max(files, one.held_to or 0)) + one.told - 1


def _try_word(one: EntryTry, files: int) -> Word | None:
    """What a try's result means now that `files` were tried; None until it has ended, and where
    nothing says how many days it was judged on: a missing number is no verdict."""
    if one.lead is None:
        return Word.DID_NOT_RUN if one.state == "failed" else None
    if one.sessions is None:
        return None
    return word(
        Lead(one.lead, one.error),
        _files_of(one, files),
        one.sessions,
        adds=None if one.adds is None else Adds(*one.adds),
        todays_members=one.todays_members,
        together=one.together or TOGETHER,
    )


def _rest(
    log: HostLog | None,
    entry: Entry,
    goal: Goal | None,
    row: Mapping[str, Any],
    page: EntryPage,
    language: Language,
    session_work: str | None,
    workspace: Path | None = None,
) -> dict[str, Any]:
    """What stands behind an entry's row: who asked it and did it, its evidence, what it weighed
    and left undone, what it taught, what comes next and each try by its own name, with what was
    changed in its file where the `workspace` that keeps the files is given."""
    own = goal is not None and opened_by_host(goal.declaration.title)
    came = None if goal is None or own else goal.submission
    facts = None if log is None else _facts(log, entry)
    tried = _tries(entry, page, language, {} if facts is None else facts.tries, workspace)
    held = () if log is None or entry.source != "goal" else studies(log, entry.subject)
    cited = [
        _evidence(ref, held)
        for ref in (() if goal is None else goal.references)
        if ref.request["operation"] != "EXPERIENCE_RESEARCH"  # its tries, each on its own line
    ]
    noted = None if entry.noted_us is None else moment(entry.noted_us)
    return {
        "rests_on": [
            _basis("try", one["name"], one["value"], **{k: one[k] for k in _OF_A_TRY})
            for one in tried
        ]
        + _studied(held, cited, language)
        + cited,
        "not_done": [] if goal is None or came is None else _undone(goal, came),
        "considered": _considered(entry, came, facts),
        "found": [] if came is None else [one.text for one in came.findings],
        "taught": [{"line": line, "saved_at": noted} for line in _taught(entry, came, language)],
        "next": [] if came is None else list(came.follow_ups),
        "steps": [] if came is None else _steps(entry, came, facts),
        "took_up": None if facts is None else facts.step,
        "stopped": _stopped(entry, row, language),
        "sentence": None if facts is None else facts.sentence,
        "directions": [
            {"id": one.id, "said": one.said, "followed": one.followed, "why": one.why}
            for one in (() if log is None or goal is None else answers(log, entry.subject))
        ],
        "opened_by": _opened_by(goal, facts, session_work),
        "opened_in_workbench_at": None
        if facts is None or facts.opened_us is None
        else moment(facts.opened_us),
        "by": _by(goal, facts),
        "tries_list": tried,
        "next_requests": _onward(entry),
    }


def _about(
    log: HostLog,
    entry: Entry,
    goal: Goal | None,
    rests_on: Sequence[Mapping[str, Any]],
    host: _Host,
) -> dict[str, Any]:
    """What it was asked on: its lists, the days its files were judged on and its studies read,
    the agents' conversations it was done in, and the ideas it wrote and has not tried."""
    kept: Mapping[str, Any] = {} if goal is None else host.goals.record(goal)
    steps = kept.get("message_count", 0)
    ideas = () if goal is None else research(log, entry.workspace, entry.subject).to_test
    folder = host.workspace_session.workspace
    lines = [found for one in entry.tries if (found := _line(folder, one)) is not None]
    spans = [(one["span"]["first"], one["span"]["last"]) for one in lines if "failed" not in one]
    studied = [str(one["task_id"]) for one in rests_on if one.get("task_id")]
    lists = read_on(log, [one.trial for one in entry.tries], studied)
    if entry.day is None:  # a day has its own session, and what its models read is not its span
        spans += [(first, last) for _, first, last in lists if first and last]
    return {
        "lists": [name for name, _, _ in lists],
        "span": {"from": min(spans)[0], "to": max(last for _, last in spans)} if spans else None,
        "sessions": [
            {"host": one["vendor"], "session": one["session_id"]}
            for one in kept.get("sessions", ())
        ],
        "conversation": None
        if goal is None or not steps
        else {
            "steps": steps,
            "request": {"operation": "GOAL_NARRATIVE", "goal_hash": goal.goal_hash},
        },
        "to_test": [{"idea": one.text, "stated_at": moment(one.stated_us)} for one in ideas],
    }


def _line(workspace: Path, one: EntryTry) -> dict[str, Any] | None:
    """What a try's scorecard says of it; None for one that has not ended, and for one whose
    scorecard this folder does not hold."""
    try:
        return None if one.scorecard is None else kept_line(workspace, one.scorecard)
    except (ValueError, LookupError, OSError):
        return None


def _errors_above(entry: Entry, page: EntryPage) -> dict[str, float]:
    """How many errors the lead of each try stands above its list, of those judged long enough to
    tell: the most of them is the best."""
    return {
        one.trial: one.lead / one.error
        for one in entry.tries
        if one.lead is not None
        and one.error
        and _try_word(one, page.files_now) not in {None, Word.TOO_SHORT}
    }


def _weighed(
    entry: Entry,
    page: EntryPage,
    tried: Sequence[Mapping[str, Any]],
    workspace: Path,
    language: Language,
) -> dict[str, Any]:
    """The try whose lead stands the most errors above its list, of those judged long enough to
    tell, and beside each other one why it was left, by the files tried until today."""
    words = {one.trial: _try_word(one, page.files_now) for one in entry.tries}
    stands = _errors_above(entry, page)
    best = max(stands, key=stands.__getitem__, default=None)

    def left(one: EntryTry) -> str | None:
        found = words[one.trial]
        if one.trial == best or (found is None and one.lead is None):
            return None  # the best, and one still open or stopped by a person
        if found is Word.DID_NOT_RUN:
            if (line := _line(workspace, one)) is None:
                return entry_word("left.stopped", language)
            return entry_word("left.failed", language, what=line["failed"]["what"])
        if found is None:
            return entry_word("left.elsewhere", language)
        said = {
            "days": one.sessions,
            "points": f"{100 * abs(one.lead or 0):.1f}",
            "ic": f"{one.lead or 0:.3f}",
            "t": f"{stands.get(one.trial, 0):.2f}",
            "best": f"{stands[best]:.2f}" if best else "",
        }
        if one.together is not None and (one.lead or 0) <= 0 and found is not Word.TOO_SHORT:
            wrong = "ranked_wrong" if found is Word.WORSE else "ranked_nothing"
            return entry_word(f"left.{wrong}", language, **said)
        if found is Word.LUCK:
            if (one.lead or 0) <= 0:
                return entry_word("left.behind", language, **said)
            together = one.together or TOGETHER
            held_to = _files_of(one, page.files_now)
            said["mark"] = f"{bar(held_to, one.sessions or 0, together=together):.2f}"
        return entry_word(f"left.{_LEFT[found]}", language, **said)

    why = {one.trial: left(one) for one in entry.tries}
    return {"best": best, "tries_list": [one | {"left": why[one["trial"]]} for one in tried]}


def _basis(kind: str, name: str | None, value: str | None = None, **more: Any) -> dict[str, Any]:
    """One thing an entry rests on; its word is a try's alone."""
    return {"kind": kind, "name": name, "value": value, "word": None, **more}


def _facts(log: HostLog, entry: Entry) -> WorkFacts:
    asked = [one.trial for one in entry.tries]
    return work_facts(log, entry.workspace, entry.subject, steps=short(entry.subject), tries=asked)


def _steps(
    entry: Entry, came: GoalSubmission, facts: WorkFacts | None
) -> list[dict[str, str | None]]:
    """Each next step under its own name, and the later work that took it up; None is open."""
    names = step_names(entry.subject, len(came.follow_ups))
    taken: Mapping[str, str] = {} if facts is None else facts.steps
    return [
        {"name": name, "text": text, "taken_up_by": taken.get(name)}
        for name, text in zip(names, came.follow_ups, strict=True)
    ]


def _considered(
    entry: Entry, came: GoalSubmission | None, facts: WorkFacts | None
) -> list[dict[str, str]] | None:
    """What was weighed and not run, each with why; None where nobody said, an empty list where
    nothing was."""
    if entry.source == "file":
        own = None if facts is None else facts.tries.get(entry.subject)
        return None if own is None else own.considered
    if came is None or came.considered is None:
        return None
    return [{"idea": one.idea, "why": one.why} for one in came.considered]


def _opened_by(goal: Goal | None, facts: WorkFacts | None, session_work: str | None) -> str | None:
    """Whose act a goal's opening was: the person's, an agent's, or the Host's own at a session's
    first request; None for what is no goal."""
    if goal is None or facts is None:
        return None
    return facts.began_by if session_work is None else "host"


def _change(one: TryFacts | None, workspace: Path | None) -> dict[str, Any]:
    """What a try's file changed from its parent: what was said of it, and the lines that differ,
    worked out from the two files as their checks kept them; None where one is no longer kept."""
    said = {
        "parent": None if one is None else one.parent,
        "change": None if one is None or one.change is None else change_said(one.change),
        "difference": None,
    }
    if one is None or one.parent_file is None or workspace is None:
        return said
    try:
        before, after = (_lines_of(workspace, file) for file in (one.parent_file, one.file))
    except (OSError, ValueError, StrategyRefused, WorkspaceSecurityError):
        return said
    lines = unified_diff(before, after, n=0, lineterm="")
    return said | {"difference": [line for line in lines if not line.startswith(("---", "+++"))]}


def _lines_of(workspace: Path, file: str) -> list[str]:
    """A tried file's lines, from the folder of its kind that kept its checked bytes: the log names
    a file by its bytes alone."""
    with suppress(StrategyRefused):
        return _kept_lines(workspace, file, STRATEGY)
    return _kept_lines(workspace, file, MODEL)


def _kept_lines(workspace: Path, file: str, kind: Kind[Any]) -> list[str]:
    source: bytes = kept(resolve_confined(workspace, kind.checked), file, kind).source
    return source.decode().splitlines()


def _led(one: EntryTry | None) -> dict[str, float | None]:
    """What a try came to: a strategy's `lead` over its list a year, or a model's `ranking`, its
    mean IC. The two are never one figure."""
    came, ranks = (None, False) if one is None else (one.lead, one.together is not None)
    return {"lead": None if ranks else came, "ranking": came if ranks else None}


def _tries(
    entry: Entry,
    page: EntryPage,
    language: Language,
    facts: Mapping[str, TryFacts],
    workspace: Path | None,
) -> list[dict[str, Any]]:
    """Each file tried for it, in the order it was asked."""
    names = [one.label for one in entry.tries]
    if workspace is not None:
        held = [
            found and found.file for found in map(facts.get, (one.trial for one in entry.tries))
        ]
        names = version_names(
            workspace,
            list(zip(names, held, strict=True)),
            lambda: [_change(facts.get(one.trial), None)["change"] for one in entry.tries],
        )
    return [
        {
            "trial": one.trial,
            "name": name,
            "value": None
            if one.lead is None
            else entry_word("lead", language, points=f"{100 * one.lead:+.1f}")
            if one.together is None
            else entry_word("ranking", language, ic=f"{one.lead:.3f}"),
            **_led(one),
            "word": WORDS[_try_word(one, page.files_now)],
            "asked_at": moment(one.asked_us),
            **_change(facts.get(one.trial), workspace),
        }
        for one, name in zip(entry.tries, names, strict=True)
    ]


def _studied(
    held: Sequence[EntryStudy], cited: Sequence[Mapping[str, Any]], language: Language
) -> list[dict[str, Any]]:
    """The studies a goal finished (`held`) and does not cite itself, each with the read that opens
    it."""
    named = {str(one.get("task_id")) for one in cited}
    return [
        _basis(
            "study",
            step_word(one.study, language),
            method=one.study,
            task_id=one.task_id,
            request={
                "operation": "STATUS" if one.study == "portfolio" else "EXPERIMENT_READBACK",
                "task_id": one.task_id,
            },
        )
        for one in held
        if one.task_id not in named
    ]


def _evidence(ref: GoalReference, held: Sequence[EntryStudy]) -> dict[str, Any]:
    """A read the goal holds as its evidence, a study's with what it studied, and the request that
    opens it."""
    kind = "report" if ref.request["operation"] in _REPORTS else "study"
    if (task := ref.request.get("task_id")) is None:
        return _basis(kind, ref.label, request=ref.request)
    method = next((one.study for one in held if one.task_id == str(task)), None)
    return _basis(kind, ref.label, method=method, task_id=task, request=ref.request)


def _undone(goal: Goal, came: GoalSubmission) -> list[str]:
    """What it says stayed open: each condition not met or not judged, and each problem."""
    conditions = {one.criterion_id: one.text for one in goal.declaration.criteria}
    unmet = [
        one.note or conditions[one.criterion_id] for one in came.criteria if one.answer != "MET"
    ]
    return unmet + [one.text for one in came.problems]


def _stopped(entry: Entry, row: Mapping[str, Any], language: Language) -> dict[str, Any] | None:
    """Where an entry stopped, was left or dropped or cannot be read, why, what a person says to
    have it go on, and the request that does; None for one under way or finished."""
    if row["state"] in {"running", "finished"}:
        return None
    step = entry.task.kind if entry.task else "strategy_judge" if entry.source == "file" else None
    onward = _onward(entry)
    name = row["title"] or entry_word(f"kind.{entry.kind}", language)
    if row["state"] == "stopped" and entry.task is not None:
        onward["on"] = {"operation": "TASK_RECOVERY", "task_id": entry.task.task_id}
    return {
        "where": None if step is None else step_word(step, language),
        "step": step,
        "code": row["reason_code"],
        "why": row["reason"],
        "go_on": go_on_said(row["reason_code"], name, entry.subject, language),
        "request": next(onward[one] for one in ("on", "goal", "status", "tries") if one in onward),
    }


def _by(goal: Goal | None, facts: WorkFacts | None) -> dict[str, str | None] | None:
    """The program whose session did it and the model that session reported, None for one that
    reported none; None for a work whose record names no program."""
    done = None if goal is None else goal.completion
    named = done.sessions[-1].vendor if done is not None and done.sessions else None
    host = named if facts is None else facts.host or named
    return None if host is None else {"host": host, "model": facts and facts.model}


def done_by(host: _Host, log: HostLog, entry: Entry) -> dict[str, str | None] | None:
    """The program whose session did a work, as the work's own page says it (`_by`)."""
    return _by(recorded(host.goals.store, entry)[0], _facts(log, entry))


def _onward(entry: Entry) -> dict[str, dict[str, Any]]:
    """The reads that open the entry's own record, and the one that writes its report."""
    report = {"operation": "RECORD_SHOW", "record_id": entry.subject, "record_export": True}
    onward: dict[str, dict[str, Any]] = {"report": report} if entry.opened_seq else {}
    if entry.source == "goal":
        about = {"goal_id": entry.subject}
        onward["goal"] = {"operation": "GOAL_SHOW", **about}
        if entry.tries:
            onward["research"] = {"operation": "EXPERIENCE_RESEARCH", **about}
    elif entry.source == "day":
        task = {"task_id": entry.subject}
        onward["status"] = {"operation": "STATUS", **task}
        of_a_book = entry.task is not None and entry.task.kind == PORTFOLIO_UPDATE_TASK_KIND
        read = "PORTFOLIO_UPDATE_READBACK" if of_a_book else "RESEARCH_UPDATE_READBACK"
        onward["positions"] = {"operation": read, **task}
    elif entry.source == "set" and entry.task is not None:
        onward["status"] = {"operation": "STATUS", "task_id": entry.task.task_id}
        onward["tries"] = {"operation": "EXPERIENCE_RESEARCH"}
    else:
        onward["tries"] = {"operation": "EXPERIENCE_RESEARCH"}
    return onward


def _asked_for(
    row: Mapping[str, Any], state: str | None, words: str | None, *, include_quiet: bool = False
) -> bool:
    """Whether a row stands as asked for and holds every word."""
    if (
        state is not None
        and row["state"] != state
        and not (include_quiet and state == "stopped" and row["state"] == "open")
    ):
        return False
    said = " ".join(
        str(row[name] or "") for name in ("id", "title", "asked", "conclusion", "lesson")
    ).casefold()
    return all(one in said for one in (words or "").casefold().split())


__all__ = ["PAGE", "STATES", "entry_title", "goal_entry", "listing", "read_workbench_process"]
__all__ += [
    "faced_rows",
    "listed_title",
    "named_here",
    "read_workbench_record",
    "recorded",
    "route",
    "screened",
    "show",
    "word_said",
    "works_of",
]
