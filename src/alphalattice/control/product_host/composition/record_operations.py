"""Everything done in a workspace, in one list, and one of it whole by its id.

The log says which entries there are, in what order, how each ended and what was tried and learnt
(`history_entries`), and the list opens no artifact, so it says of a day only that its words stand
in its report. One entry whole is read from its own record too: a goal's revision, a day's
delivery's first screen, a loose file's scorecard. Every word is read where it stands and nothing
is worked out for an agent: what was not written is null, and an entry whose record cannot be read
keeps its row, its id and the reason.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Final, Protocol, cast
from uuid import UUID

from alphalattice.control.product_host.composition.goal_ends import UNREADABLE
from alphalattice.control.product_host.composition.local_web_query import _optional
from alphalattice.control.product_host.composition.plain_refusals import refused
from alphalattice.control.product_host.composition.task_kinds import PORTFOLIO_UPDATE_TASK_KIND
from alphalattice.control.product_host.publication.goals import session_work_named
from alphalattice.foundation.data_layer.history_entries import (
    KINDS,
    Entry,
    EntryKind,
    EntryPage,
    EntryStudy,
    EntryTry,
    entries,
    studies,
    updates,
)
from alphalattice.foundation.data_layer.history_file_results import file_result
from alphalattice.foundation.data_layer.history_runtime import opened_log
from alphalattice.interface.local_application.cli_contract import (
    BROWSER_LANGUAGE,
    REQUEST_LANGUAGE,
    refusal_words,
    worded,
)
from alphalattice.interface.local_application.failure_codes import public_failure
from alphalattice.interface.local_application.record_report import (
    SHORT,
    entry_language,
    entry_word,
    short,
    step_word,
    why_said,
)
from alphalattice.interface.local_application.strategy_page import strategy_name
from alphalattice.interface.local_application.web import LocalWebError
from alphalattice.investment.portfolio_strategy_lab.reporting.strategy_lead import Lead, Word, word

if TYPE_CHECKING:
    from alphalattice.control.product_host.publication.goals import GoalStore
    from alphalattice.foundation.data_layer.history_file_results import StandingResult
    from alphalattice.foundation.data_layer.log import HostLog
    from alphalattice.interface.local_application.goals import (
        Goal,
        GoalReference,
        GoalSubmission,
    )
    from alphalattice.interface.local_application.person_report import Language

    from .operation_route_families import WorkspaceOperationCall

PAGE: Final = 50
"""How many entries a page holds unless fewer are asked for, and at most."""
STATES: Final = ("running", "reading", "finished", "stopped", "dropped", "unreadable")
_STANDING: Final = {
    "requested": "running",
    "registered": "running",
    "running": "running",
    "waiting": "running",
    "completed": "finished",
    "failed": "stopped",
    "cancelled": "dropped",
    "done": "finished",
    "dropped": "dropped",
}
"""How an entry stands, from its state on the log; a goal's is `done` or `dropped` at its end."""
_GOAL_ENDS: Final = {"OPEN": None, "COMPLETE": "done", "ABANDONED": "dropped"}
_HELD_UP: Final = frozenset({"BLOCKED", "RECOVERY_REQUIRED"})
"""A Task that goes on only by a command."""
_WORDS: Final = {
    Word.BETTER: "passed",
    Word.WORSE: "failed",
    Word.LUCK: "failed",
    Word.TOO_SHORT: "short",
    Word.DID_NOT_RUN: "none",
    None: "none",
}
"""A result's word as the list files it: the lead passed its bar, did not, or tells nothing."""
_REPORTS: Final = frozenset({"RESEARCH_UPDATE_READBACK", "EVIDENCE_CRO_EXPORT", "COMMITTEE_READ"})
"""The reads among a goal's evidence that are a day's; every other is a study."""
_WORD_ORDER: Final = ("passed", "failed", "short", "none")
_OF_A_FILING: Final = ("form", "filed", "address", "accession")
_OF_A_TRY: Final = ("word", "trial")
"""What a try's line among the evidence carries of its own."""


class _Goals(Protocol):
    @property
    def store(self) -> GoalStore: ...
    @property
    def read(self) -> Callable[[Any, str], dict[str, Any]]: ...
    def exported(
        self, goal: Goal, caller: str, *, entry: dict[str, Any] | None = None
    ) -> dict[str, Any]: ...


class _Ends(Protocol):
    def waits(self, goal_id: str) -> bool: ...
    def refused(self, goal_id: str) -> str | None: ...


class _Judged(Protocol):
    def answer(self, trial: str, standing: StandingResult, /) -> dict[str, Any]: ...


class _Host(Protocol):
    @property
    def goals(self) -> _Goals: ...
    @property
    def goal_ends(self) -> _Ends: ...
    @property
    def judge_task(self) -> _Judged: ...
    @property
    def workspace_session(self) -> Any: ...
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
    )


def read_workbench_record(host: _Host, query: Mapping[str, list[str]]) -> dict[str, object]:
    """The page's read: a page of the list, or one entry by its id, each as the commands answer it
    with what its row needs beside (`_faced`)."""
    if set(query) - {"kind", "state", "words", "cursor", "id"}:
        raise LocalWebError("workbench.query_field_unknown")
    asked = {name: _optional(query, name) for name in ("kind", "state", "words", "cursor")}
    if (work := _optional(query, "id")) is not None:
        return show(host, work, faced=True)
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
    )


def listing(
    host: _Host,
    *,
    kind: EntryKind | None = None,
    state: str | None = None,
    words: str | None = None,
    cursor: str | None = None,
    limit: int = PAGE,
    faced: bool = False,
) -> dict[str, object]:
    """A page of this workspace's entries, the last moved first.

    Args:
        host: The Host's operations: which goals' ends it is still reading.
        kind: Only this kind.
        state: Only those that stand so.
        words: Only those whose id, title, question, conclusion or lesson holds every word.
        cursor: The `next` of the page before.
        limit: How many rows at most.
        faced: Whether each row is for the Workbench's page (`_faced`).

    Returns:
        The rows, how many of each kind the workspace holds whatever was asked for, how many the
        filter found and where the next page goes on; refused by name while no history is open,
        and for a cursor this read never gave.
    """
    opened = opened_log()
    if opened is None:
        return refused("experience.history_unavailable")
    after = None
    if cursor is not None and (after := _position(cursor)) is None:
        return refused("record.cursor_unknown")
    log, workspace = opened
    sifted = state is not None or bool(words and words.split())
    page = entries(
        log,
        workspace=workspace,
        kind=kind,
        after=None if sifted else after,
        limit=None if sifted else limit + 1,
    )
    rows = [(one, _row(one, page, host.goal_ends)) for one in page.entries]
    total = page.total
    if sifted:
        rows = [found for found in rows if _asked_for(found[1], state, words)]
        total = len(rows)
        if after is not None:
            rows = [found for found in rows if (found[0].moved_seq, found[0].opened_seq) < after]
    shown = rows[:limit]
    return {
        "status": "RECORD",
        "total": total,
        "counts": dict(page.counts),
        "next": _cursor(shown[-1][0]) if len(rows) > limit else None,
        "entries": _faced(log, shown) if faced else [row for _, row in shown],
    }


def show(host: _Host, work: str, *, export: bool = False, faced: bool = False) -> dict[str, object]:
    """The entry of an id whole: its row, what it rests on, what was not done, what it taught,
    what comes next, and where it stopped with the command that goes on.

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
    page = entries(log, work=work.lower())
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
    (entry,) = here
    goal, lost = _recorded(host.goals.store, entry)
    if goal is not None:
        entry = _as_recorded(entry, goal)
    row = _row(entry, page) | lost
    if faced:
        (row,) = _faced(log, [(entry, row)])
    language = entry_language(row) if export else _spoken()
    body = row | _rest(log, entry, goal, row, page, language)
    if goal is not None:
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
            code, why = _why(public_failure(error, UNREADABLE))
            body |= {"state": "unreadable", "reason_code": code, "reason": why}
    answer: dict[str, object] = {"status": "RECORD_ENTRY", **body}
    if not export:
        return answer
    if goal is not None:  # its own page, drawn once, with this entry
        document = str(host.goals.exported(goal, "HUMAN", entry=body)["html"])
    return answer | {"html": document or _framed(host, body, record)}


def _spoken() -> Language:
    """The language of whoever asks: the page's, else the command's."""
    return BROWSER_LANGUAGE.get() or REQUEST_LANGUAGE.get()


def goal_entry(goal: Goal) -> dict[str, Any]:
    """The entry of a goal's revision, for the page the goal is exported as, also where
    the log does not hold the goal."""
    opened = opened_log()
    log = None if opened is None else opened[0]
    page = EntryPage((), {}, 0, 0) if log is None else entries(log, work=str(goal.goal_id))
    if page.entries:
        (entry,) = page.entries
    else:
        asked = round(goal.intent_registered_at.timestamp() * 1e6)
        moved = round(goal.recorded_at.timestamp() * 1e6)
        entry = Entry(
            "goal", "research", str(goal.goal_id), goal.workspace_id, None, None, None, 0,
            asked, None, None, None, moved, 0, None, None, None, (),
        )  # fmt: skip
        log = None
    entry = _as_recorded(entry, goal)
    row = _row(entry, page)
    return row | _rest(log, entry, goal, row, page, entry_language(row))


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
        code, why = _why(public_failure(error, UNREADABLE))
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
        "conclusion": None if verdict is None else verdict["words"],
        "conclusion_in_report": verdict is None,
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
    host: _Host, log: HostLog, entry: Mapping[str, Any], _language: Language, export: bool
) -> tuple[dict[str, Any], str, str | None]:
    """What a loose file's scorecard says, what a person asks first said first; for one its own
    fault stopped, what was wrong and what to change."""
    from alphalattice.interface.local_application.experiment_report import (  # lazy: an export
        record_facts,
    )

    standing = file_result(log, entry["id"])
    if standing is None:  # stopped by its Task, not by its own fault
        return {}, "", None
    scorecard = host.judge_task.answer(entry["id"], standing)
    lines, failed = scorecard["in_words"], scorecard.get("failed")
    said: dict[str, Any] = {"conclusion": " ".join(lines[:2]), "found": lines[2:]}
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


def _recorded(store: GoalStore, entry: Entry) -> tuple[Goal | None, dict[str, Any]]:
    """A goal's current revision, or how its row says that it cannot be read."""
    if entry.source != "goal":
        return None, {}
    try:
        if (goal := store.head(UUID(entry.subject))) is not None:
            return goal, {}
        code = "goal.head_invalid"
    except (ValueError, OSError) as error:
        code = public_failure(error, UNREADABLE)
    known, why = _why(code)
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


def _row(entry: Entry, page: EntryPage, ends: _Ends | None = None) -> dict[str, Any]:
    """One entry as the list says it."""
    standing, code, reason = _standing(entry, ends)
    judged = [_try_word(one, page.files_now) for one in entry.tries]
    came = [_WORDS[one] for one in judged]
    ended = None if entry.ended_us is None else _moment(entry.ended_us)
    return {
        "id": entry.subject,
        "kind": entry.kind,
        "title": _title(entry),
        "asked": entry.asked,
        "conclusion": _conclusion(entry, judged),
        "conclusion_in_report": entry.source == "day" and entry.note is None and ended is not None,
        "outcome": entry.outcome,
        "lesson": next(iter(_lessons(entry)), None),
        "state": standing,
        "reason": reason,
        "reason_code": code,
        "word": next((one for one in _WORD_ORDER if one in came), "none"),
        "tries": len(came),
        "passed": came.count("passed"),
        "opened_at": _moment(entry.opened_us),
        "moved_at": _moment(entry.moved_us),
        "finished_at": ended,
    }


def _of_a_day(entry: Entry) -> bool:
    """Whether its Task brought the strategies up to a date, whose report is that day's; a saved
    book's own update has none."""
    return entry.task is not None and entry.task.kind != PORTFOLIO_UPDATE_TASK_KIND


def _faced(log: HostLog, shown: Sequence[tuple[Entry, dict[str, Any]]]) -> list[dict[str, Any]]:
    """Rows with what a page needs of them and an agent has no use for: where each is from, what
    names one that nobody gave a title, the finished update whose own report it opens and, in a
    person's words, why it stopped."""
    language, faced = _spoken(), []
    goals = updates(log, [entry.subject for entry, _ in shown if entry.source == "goal"])
    for entry, row in shown:
        own = entry.task if entry.state == "completed" and _of_a_day(entry) else None
        first, finished = goals.get(entry.subject, (False, own))
        day = finished or (entry.task if entry.kind == "day" else None)
        named = None if day is None or day.package is None else strategy_name(day.package, language)
        faced.append(
            row
            | {
                "source": entry.source,
                "strategy": named,
                "session": None if day is None else day.session,
                "first_use": first,
                "session_work": session_work_named(entry.title) if entry.source == "goal" else None,
                "update": None if finished is None else finished.task_id,
                "why": why_said(row, entry.source, language),
            }
        )
    return faced


def _standing(entry: Entry, ends: _Ends | None) -> tuple[str, str | None, str | None]:
    """How an entry stands, and, where it stopped, was dropped or cannot be read, the code and the
    words of why. A goal whose own record this Host has not read yet is never said to have
    ended or to go on."""
    if entry.source == "goal" and entry.state is None and ends is not None:
        if (lost := ends.refused(entry.subject)) is not None:
            return "unreadable", *_why(lost)
        if ends.waits(entry.subject):
            return "reading", None, None
    standing = _STANDING[entry.state or "running"]
    if standing == "running" and entry.task and entry.task.lifecycle in _HELD_UP:
        standing = "stopped"
    if entry.source == "goal" and standing == "dropped":
        return standing, "goal.abandoned", entry.came
    if standing == "dropped":
        code = entry.task.failure_code if entry.task else None
        known = None if code is None else refusal_words(code).get("detail")
        return standing, code, str(known or worded("record.cancelled"))
    failed = entry.task.failure_code if standing == "stopped" and entry.task else None
    return standing, *_why(failed)


def _why(code: str | None) -> tuple[str | None, str | None]:
    """A code and the words it has; none where the record names none."""
    return code, None if code is None else str(refusal_words(code).get("detail") or code)


def _title(entry: Entry) -> str | None:
    """A day's own names, its strategy and its session; any other entry's title as it was given."""
    if entry.task is None or entry.source != "day":
        return entry.title
    package = entry.task.package and strategy_name(entry.task.package, _spoken())
    return " · ".join(filter(None, (package, entry.task.session))) or None


def _conclusion(entry: Entry, judged: Sequence[Word | None]) -> str | None:
    """What the entry came to in the words that stand for it: a submission's summary, else what
    its review concluded, else a file's own word."""
    if entry.source == "goal" and entry.state == "done":
        return entry.came
    if entry.note is not None:
        return str(entry.note["conclusion"])
    return str(judged[0]) if entry.source == "file" and judged and judged[0] else None


def _lessons(entry: Entry) -> list[str]:
    """What its current review says was learnt, each lesson in its own words."""
    held: Iterable[Any] = () if entry.note is None else entry.note["lessons"]
    return [str(one["lesson"] if isinstance(one, dict) else one) for one in held]


def _try_word(one: EntryTry, files: int) -> Word | None:
    """What a try's result means now that `files` were tried; None until it has ended."""
    if one.lead is None:
        return Word.DID_NOT_RUN if one.state == "failed" else None
    return word(Lead(one.lead, one.error), files, one.sessions)


def _rest(
    log: HostLog | None,
    entry: Entry,
    goal: Goal | None,
    row: Mapping[str, Any],
    page: EntryPage,
    language: Language,
) -> dict[str, Any]:
    """What stands behind an entry's row: its evidence, what it left undone, what it taught, what
    comes next, who did it and each try by its own name."""
    came = goal.submission if goal is not None else None
    tried = _tries(entry, page, language)
    held = () if log is None or entry.source != "goal" else studies(log, entry.subject)
    cited = [] if goal is None else [_evidence(ref, held) for ref in goal.references]
    noted = None if entry.noted_us is None else _moment(entry.noted_us)
    return {
        "rests_on": [
            _basis("try", one["name"], one["value"], **{k: one[k] for k in _OF_A_TRY})
            for one in tried
        ]
        + _studied(held, cited, language)
        + cited,
        "not_done": [] if goal is None or came is None else _undone(goal, came),
        "found": [] if came is None else [one.text for one in came.findings],
        "taught": [{"line": line, "saved_at": noted} for line in _lessons(entry)],
        "next": [] if came is None else list(came.follow_ups),
        "stopped": _stopped(entry, row, language),
        "by": _by(goal),
        "tries_list": tried,
        "next_requests": _onward(entry),
    }


def _basis(kind: str, name: str | None, value: str | None = None, **more: Any) -> dict[str, Any]:
    """One thing an entry rests on; its word is a try's alone."""
    return {"kind": kind, "name": name, "value": value, "word": None, **more}


def _tries(entry: Entry, page: EntryPage, language: Language) -> list[dict[str, Any]]:
    """Each file tried for it, in the order it was asked."""
    return [
        {
            "trial": one.trial,
            "name": one.label,
            "value": None
            if one.lead is None
            else entry_word("lead", language, points=f"{100 * one.lead:+.1f}"),
            "word": _WORDS[_try_word(one, page.files_now)],
            "asked_at": _moment(one.asked_us),
        }
        for one in entry.tries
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
    """Where an entry stopped, was dropped or cannot be read, why, what a person says to have it
    go on, and the request that does; None for one under way or finished."""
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
        "go_on": entry_word("go_on", language, name=name, id=short(entry.subject)),
        "request": next(onward[one] for one in ("on", "goal", "status", "tries") if one in onward),
    }


def _by(goal: Goal | None) -> dict[str, Any] | None:
    """Whose session did it, as the goal's completion names it; None where the record does not."""
    done = None if goal is None else goal.completion
    if done is None or not done.sessions:
        return None
    return {"host": done.sessions[-1].vendor, "model": None}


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
    else:
        onward["tries"] = {"operation": "EXPERIENCE_RESEARCH"}
    return onward


def _asked_for(row: Mapping[str, Any], state: str | None, words: str | None) -> bool:
    """Whether a row stands as asked for and holds every word."""
    if state is not None and row["state"] != state:
        return False
    said = " ".join(
        str(row[name] or "") for name in ("id", "title", "asked", "conclusion", "lesson")
    ).casefold()
    return all(one in said for one in (words or "").casefold().split())


def _moment(at_us: int) -> str:
    return datetime.fromtimestamp(at_us / 1e6, UTC).isoformat()


__all__ = ["PAGE", "STATES", "goal_entry", "listing", "read_workbench_record", "route", "show"]
