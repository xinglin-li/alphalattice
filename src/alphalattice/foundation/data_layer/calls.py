"""How the calls of a workspace went, read from the log for the Workbench's two pages of counts.

A call is one command somebody ran: an invocation of the command line (`cli.call`), or a request an
agent's app sent with no command line between (`host.request` with its `agent_app`), whose refusal
is the `request.refused` of the same span. It counts once, on the day it began. One with no end on
record is unfinished, and so is one that queued a Task until that Task ends: it passed only where
the Task ended well. Four things are four counts and never one rate: a refusal that kept a rule, a
call whose fields were wrong, what the product itself failed at, and a call that passed after the
same command had been refused in the same work. Which refusal is which, its registered category
says.
"""

from __future__ import annotations

import json
from bisect import bisect_left
from collections import Counter
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from statistics import quantiles
from typing import TYPE_CHECKING, Any, Final, Literal, NamedTuple

from alphalattice.capabilities.domain_contracts import telemetry_names as telemetry
from alphalattice.foundation.data_layer.root import DATA_ROOT_RESTORED
from alphalattice.foundation.data_layer.sql_known import STATEMENT

if TYPE_CHECKING:
    from alphalattice.foundation.data_layer.log import HostLog

type By = Literal["agent", "person", "other"]
type Went = Literal["answered", "refused", "unanswered", "unfinished"]
type Refusal = Literal["rule", "fields", "fault", "unnamed"]
DATA_QUESTION_PAGE: Final = 128
"""The most old selectors considered where the newer read bounds cannot prove a read."""
PRICE_READ_OPERATIONS: Final = (
    "DATA_ASK",
    "DATA_TAKE",
    "EXPERIENCE_SQL",
    "ANALYZE_LOOK",
    "ANALYZE_COMPARE",
    "ANALYZE_FORETELL",
    "ANALYZE_GAP",
    "ANALYZE_RELATE",
    "ANALYZE_TABLE",
    "BOOK_RISK",
    "STRATEGY_DAYS",
)
"""The registered operations that can expose a day's prices or factor values."""
ENOUGH: Final = 20
"""The answered calls from which a middle is told."""
_TERMINAL: Final = "terminal"
_UNNAMED: Final = frozenset({None, _TERMINAL, "unknown"})
"""What the log writes for the app of a call no agent's app made."""
_KINDS: Final[Mapping[str, Refusal]] = {
    "INVALID_ARGUMENT": "fields",
    **dict.fromkeys(
        (
            "FAILED_PRECONDITION",
            "PERMISSION_DENIED",
            "NOT_FOUND",
            "ALREADY_EXISTS",
            "RESOURCE_EXHAUSTED",
        ),
        "rule",
    ),
    **dict.fromkeys(
        ("INTERNAL", "UNAVAILABLE", "ABORTED", "DEADLINE_EXCEEDED", "CANCELLED"), "fault"
    ),
}
"""A refusal by its registered category; one with no reason, or a reason without one, is unnamed."""
_BY_CALL: Final = f"INDEXED BY event_call WHERE type = '{telemetry.SPAN_CLI_CALL}'"
_BY_APP: Final = (
    f"INDEXED BY event_app_call WHERE type = '{telemetry.SPAN_HOST_REQUEST}'"
    f" AND json_extract(attrs, '$.{telemetry.AGENT_APP}') IS NOT NULL"
)
"""The two indexes of the calls alone, which the log makes where it is opened (`HostLog.open`): a
span of days is read by them, and no opening of a page reads the whole log."""
_ENDED: Final = "phase IN ('completed', 'failed', 'cancelled')"
_COLUMNS: Final = (
    "e.span_id, e.phase, e.actor_kind, e.actor_id, ifnull(e.started_us, e.occurred_us),"
    f" e.occurred_us, ifnull(json_extract(b.attrs, '$.{telemetry.GOAL_ID}'),"
    f" json_extract(e.attrs, '$.{telemetry.GOAL_ID}')), "
    + ", ".join(
        f"json_extract(e.attrs, '$.{field}')"
        for field in (
            telemetry.COMMAND,
            telemetry.AGENT_APP,
            telemetry.EXIT_CODE,
            telemetry.FAILURE_CODE,
        )
    )
)
"""The fields a count needs, taken one by one: a call may carry what it was asked with, which no
count reads."""
_ONCE: Final = (
    " LEFT JOIN event b ON b.span_id = e.span_id AND b.phase = 'started'"
    " WHERE e.workspace_id = ?1 AND e.occurred_us >= ?2"
    " AND ifnull(e.started_us, e.occurred_us) >= ?2 AND (e.phase <> 'started' OR NOT EXISTS"
    f" (SELECT 1 FROM event x WHERE x.span_id = e.span_id AND x.{_ENDED}))"
)
"""A call's end, or its start where it never ended; its start names its goal, and its end not."""
_STEP: Final = f" LEFT JOIN event h ON h.span_id = o.parent_span_id AND h.{_ENDED}"
"""The step an operation was part of: the call itself, or the request the call sent."""
_FOR: Final = (
    "SELECT o.parent_span_id, h.parent_span_id, g.goal_id FROM goal g"
    " CROSS JOIN event o INDEXED BY event_reflection_goal"
    f" ON json_extract(o.attrs, '$.subject.{telemetry.GOAL_ID}') = +g.goal_id{_STEP}"
    f" WHERE o.type = '{telemetry.SPAN_PRODUCT_OPERATION}' AND o.workspace_id = ?1"
    " AND g.workspace_id = ?1 AND o.occurred_us >= ?2 AND o.seq >= (SELECT min(seq) FROM ("
    f"SELECT min(seq) AS seq FROM event {_BY_CALL} AND workspace_id = ?1 AND occurred_us >= ?2"
    f" UNION ALL SELECT min(seq) FROM event {_BY_APP} AND workspace_id = ?1 AND occurred_us >= ?2))"
    " ORDER BY o.seq"
)
"""The goals the operations of a call were for, from the first call of the span on."""
_OF_THE_CALL: Final = (
    f" WHERE o.trace_id = e.trace_id AND o.type = '{telemetry.SPAN_PRODUCT_OPERATION}'"
    " AND e.span_id IN (o.parent_span_id, h.parent_span_id)"
)
_CAME: Final = (
    "(SELECT CASE WHEN k.ended_seq IS NULL THEN 'open' ELSE k.state END FROM event o"
    " JOIN task k ON k.task_id = json_extract(o.attrs, '$.task_id')"
    f" JOIN event a ON a.seq = k.requested_seq{_STEP}{_OF_THE_CALL}{{asked}}"
    " ORDER BY o.seq DESC LIMIT 1)"
)
"""What the Task came to that a call's own operations named last."""
_CALLED: Final = (
    f"SELECT {_COLUMNS}, NULL, CASE json_extract(e.attrs, '$.{telemetry.EXIT_CODE}') WHEN ?3"
    f" THEN ifnull({_CAME.format(asked='')}, 'open') END"
    f" FROM event e INDEXED BY event_call{_ONCE} AND e.type = '{telemetry.SPAN_CLI_CALL}'"
)
_SENT: Final = (
    f"SELECT {_COLUMNS}, (SELECT ifnull(json_extract(r.attrs, '$.{telemetry.FAILURE_CODE}'), '')"
    " FROM event r WHERE r.trace_id = e.trace_id AND r.span_id = e.span_id"
    f" AND r.type = '{telemetry.EVENT_REQUEST_REFUSED}' LIMIT 1),"
    f" {_CAME.format(asked=' AND a.occurred_us >= ifnull(e.started_us, e.occurred_us)')}"
    f" FROM event e INDEXED BY event_app_call{_ONCE} AND e.type = '{telemetry.SPAN_HOST_REQUEST}'"
    f" AND json_extract(e.attrs, '$.{telemetry.AGENT_APP}') IS NOT NULL"
)
"""A command says by its exit code that it queued a Task; of an app's request, the Task it asked for
itself does."""
_BEGAN: Final = "ifnull(e.started_us, e.occurred_us)"
"""When a call began: a long one that ends last was not the last one made. One that ends after the
moment asked of is known by the row of its start, which names what the call itself names."""
_NAMED: Final = (
    f"SELECT e.actor_id AS session, {_BEGAN} AS at,"
    f" ifnull(json_extract(e.attrs, '$.{telemetry.GOAL_ID}'),"
    f" (SELECT json_extract(o.attrs, '$.subject.{telemetry.GOAL_ID}') FROM event o{_STEP}"
    f"{_OF_THE_CALL} AND json_extract(o.attrs, '$.subject.{telemetry.GOAL_ID}') IS NOT NULL"
    " ORDER BY o.seq DESC LIMIT 1)) AS goal FROM event e INDEXED BY {calls}"
    " AND e.workspace_id = ?1 AND e.occurred_us < ?2 AND e.actor_kind = 'agent'"
    " AND e.actor_id IN (SELECT value FROM json_each(?3))"
)
_UNDER: Final = "SELECT session, goal FROM ({}) WHERE goal IS NOT NULL ORDER BY at".format(
    " UNION ALL ".join(
        _NAMED.format(calls=calls)
        for calls in (
            f"event_call WHERE e.type = '{telemetry.SPAN_CLI_CALL}'",
            f"event_app_call WHERE e.type = '{telemetry.SPAN_HOST_REQUEST}'"
            f" AND json_extract(e.attrs, '$.{telemetry.AGENT_APP}') IS NOT NULL",
        )
    )
)
"""The goals some sessions called for before a moment, by a command or straight from their app, in
the order the calls began."""
_MODEL: Final = "gen_ai.response.model"
_USED: Final = (
    "SELECT app, model, count(*), sum(taken), sum(given) FROM ("
    "SELECT json_extract(e.attrs, '$.subject.native_host') AS app,"
    f" json_extract(e.attrs, '$.\"{_MODEL}\"') AS model,"
    f" json_extract(e.attrs, '$.\"{telemetry.GEN_AI_USAGE_INPUT_TOKENS}\"') AS taken,"
    f" json_extract(e.attrs, '$.\"{telemetry.GEN_AI_USAGE_OUTPUT_TOKENS}\"') AS given,"
    " row_number() OVER (PARTITION BY json_extract(e.attrs, '$.subject.native_host'),"
    f" json_extract(e.attrs, '$.\"{telemetry.GEN_AI_CONVERSATION_ID}\"'),"
    f" json_extract(e.attrs, '$.\"{_MODEL}\"')"
    " ORDER BY e.seq DESC) AS newest"
    " FROM json_each(?2) g CROSS JOIN event e INDEXED BY event_usage"
    f" ON json_extract(e.attrs, '$.subject.{telemetry.GOAL_ID}') = g.value"
    f" WHERE e.type = '{telemetry.EVENT_AGENT_ACTIVITY}' AND e.workspace_id = ?1"
    f" AND json_extract(e.attrs, '$.{telemetry.EVENT_KIND}') = 'NATIVE_AGENT_USAGE'"
    f" AND json_extract(e.attrs, '$.\"{telemetry.GEN_AI_AGENT_ID}\"')"
    f" = json_extract(e.attrs, '$.\"{telemetry.GEN_AI_CONVERSATION_ID}\"')"
    ") WHERE newest = 1 GROUP BY app, model ORDER BY sum(taken) DESC"
)
"""The newest reading of each session by model; a session's own agent bears the session's id."""
_QUEUED: Final[Mapping[str, Went]] = {"completed": "answered", "open": "unfinished"}
"""How a call that queued a Task went, by what the Task came to; `unanswered` by any other end."""
_VERSIONS: Final = (
    "SELECT e.occurred_us, k.product_version FROM task k JOIN event e ON e.seq = k.requested_seq"
    " ORDER BY k.requested_seq"
)


class Call(NamedTuple):
    """One command somebody ran."""

    by: By
    command: str
    went: Went
    session: str | None
    goal: str | None
    """The goal its own record names; many name none."""
    span: str
    began_us: int
    ended_us: int | None
    """When it ended itself; the Task it queued may go on."""
    code: str | None
    """Why it was refused, where its answer said."""


class Used(NamedTuple):
    """What the sessions of one app used of one model, in tokens."""

    app: str | None
    model: str
    sessions: int
    input: int | None
    """What went in, what was read from a cache among it."""
    output: int | None


class Counted(NamedTuple):
    """How some calls went."""

    asked: int
    """Every call that has its result."""
    answered: int
    refused: int
    unanswered: int
    unfinished: int
    refusals: Mapping[Refusal, int]
    retried: int
    """The calls that passed after the same command had been refused in the same work."""
    middle: float | None
    """The seconds half of the answered took at most; None where too few were answered."""
    ninetieth: float | None
    last_us: int | None


class DataReading(NamedTuple):
    """A dated record of possible access, or the extent of a negative finding."""

    record: tuple[date, str] | None
    complete: bool = False


@dataclass(slots=True)
class PriceReads:
    """The inclusive bounds of the price and factor readers used by one answer."""

    days: tuple[date, date] | None = None


_PRICE_READS: ContextVar[PriceReads | None] = ContextVar("price_reads", default=None)


@contextmanager
def tracking_price_reads() -> Iterator[PriceReads]:
    """Collect one answer's read bounds for its existing Host request record."""
    reads = PriceReads()
    token = _PRICE_READS.set(reads)
    try:
        yield reads
    finally:
        _PRICE_READS.reset(token)


def record_price_read(days: tuple[date, date] | None) -> None:
    """Retain only the day bounds, with no query text, rows or identifiers."""
    reads = _PRICE_READS.get()
    if reads is None or days is None:
        return
    if reads.days is None:
        reads.days = days
        return
    reads.days = min(reads.days[0], days[0]), max(reads.days[1], days[1])


def read_price_days() -> tuple[date, date] | None:
    """Use the current answer's same bounds in its notice and in the record."""
    reads = _PRICE_READS.get()
    return None if reads is None else reads.days


_PRICE_REQUEST: Final = f"""
    FROM event h INDEXED BY event_price_request
    WHERE h.workspace_id = ?1 AND h.type = '{telemetry.SPAN_HOST_REQUEST}'
      AND h.phase = 'completed' AND h.occurred_us >= ?4
      AND json_extract(h.attrs, '$.{telemetry.OPERATION}') IN (SELECT value FROM json_each(?5))
      AND NOT EXISTS (
        SELECT 1 FROM event r INDEXED BY event_request_refusal_span
        WHERE r.trace_id = h.trace_id AND r.span_id = h.span_id
          AND r.workspace_id = h.workspace_id AND r.type = '{telemetry.EVENT_REQUEST_REFUSED}'
      )
"""
_PRICE_EVIDENCE: Final = f"""
    WITH spans AS (
        SELECT h.event_id, h.occurred_us {_PRICE_REQUEST}
          AND json_extract(h.attrs, '$.{telemetry.PRICE_READ_LAST}') >= ?2
          AND json_extract(h.attrs, '$.{telemetry.PRICE_READ_FIRST}') <= ?3
        ORDER BY h.occurred_us DESC LIMIT 1
    ), exports AS (
        SELECT event_id, occurred_us FROM event INDEXED BY event_price_export
        WHERE type = 'strategy_days.exported' AND subject_id = ?1 AND occurred_us >= ?4
          AND json_extract(attrs, '$.first') <= ?3 AND json_extract(attrs, '$.last') >= ?2
        ORDER BY occurred_us DESC LIMIT 1
    ), recorded AS (
        SELECT * FROM spans UNION ALL SELECT * FROM exports
        ORDER BY occurred_us DESC LIMIT 1
    ), older AS (
        SELECT h.event_id, h.occurred_us,
          coalesce(json_extract(h.attrs, '$.{telemetry.CALL_INPUTS}'), (
            SELECT json_extract(c.attrs, '$.{telemetry.CALL_INPUTS}')
            FROM event c INDEXED BY event_cli_completed_span
            WHERE c.trace_id = h.trace_id AND c.span_id = h.parent_span_id
              AND c.workspace_id = h.workspace_id
              AND c.type = '{telemetry.SPAN_CLI_CALL}' AND c.phase = 'completed'
            ORDER BY c.seq DESC LIMIT 1)) AS inputs
        {_PRICE_REQUEST}
          AND json_extract(h.attrs, '$.{telemetry.PRICE_READ_LAST}') IS NULL
          AND json_extract(h.attrs, '$.{telemetry.PRICE_READ_TRACKED}') IS NULL
          AND NOT EXISTS (SELECT 1 FROM recorded)
        ORDER BY h.occurred_us DESC LIMIT ?6
    ), last_return AS (
        SELECT seq, occurred_us, json_extract(attrs, '$.backup_cutoff_us') AS backup_cutoff
        FROM event INDEXED BY event_workspace_type
        WHERE workspace_id IS NULL AND type = '{DATA_ROOT_RESTORED}'
        ORDER BY seq DESC LIMIT 1
    ), coverage AS (
        SELECT 1 FROM event e INDEXED BY event_workspace_type
        WHERE e.workspace_id = ?1 AND e.type IN ('workspace.created', 'workspace.opened')
          AND json_extract(e.attrs, '$.{telemetry.PRICE_READ_TRACKED}') = '1'
          AND (e.type = 'workspace.created' OR e.occurred_us <= ?4)
          AND e.seq > coalesce((
            SELECT max(seq) FROM event INDEXED BY event_workspace_type
            WHERE workspace_id = ?1 AND type = 'record.brought'
          ), 0)
          AND NOT EXISTS (
            SELECT 1 FROM last_return
            WHERE seq >= e.seq AND max(occurred_us, backup_cutoff) > ?4
          )
        LIMIT 1
    )
    SELECT 'recorded', event_id, occurred_us, NULL FROM recorded
    UNION ALL SELECT 'older', event_id, occurred_us, inputs FROM older
    UNION ALL SELECT 'coverage', NULL, NULL, NULL FROM coverage
"""


def data_reading(log: HostLog, workspace: str, days: tuple[date, date]) -> DataReading:
    """Look up intersecting reads and recording coverage in one indexed log read."""
    from alphalattice.foundation.data_layer.sql_read import could_read_days  # lazy: old selectors

    first, last = days
    # An exchange's morning can be on the previous UTC date.
    earliest = max(first.toordinal() - 1, date.min.toordinal())
    since = (date.fromordinal(earliest) - date(1970, 1, 1)) // timedelta(microseconds=1)
    rows = log.read(
        _PRICE_EVIDENCE,
        (
            workspace,
            first.isoformat(),
            last.isoformat(),
            since,
            json.dumps(PRICE_READ_OPERATIONS),
            DATA_QUESTION_PAGE,
        ),
    )
    complete, older = False, 0
    for kind, record, occurred, inputs in rows:
        if kind == "coverage":
            complete = older == 0
            continue
        statement = _old_sql(inputs)
        if kind == "recorded" or (statement is not None and could_read_days(statement, *days)):
            at = datetime.fromtimestamp(occurred // 1_000_000, UTC).date()
            return DataReading((at, record))
        older += 1
    return DataReading(None, complete)


def _old_sql(inputs: str | None) -> str | None:
    """An old Host call can retain its own or its parent CLI's attributed SQL."""
    try:
        document = json.loads(inputs) if inputs is not None else None
    except ValueError:
        return None
    values = document.get("values") if isinstance(document, Mapping) else None
    if not isinstance(values, Mapping):
        return None
    sql = values.get("sql") or values.get("experience_statement")
    if isinstance(sql, str) and sql:
        return sql
    source = values.get("rows_from")
    return source if isinstance(source, str) and STATEMENT.match(source) else None


def study_holdout_start(log: HostLog, workspace: str, days: tuple[date, date]) -> date | None:
    """The first intersecting sealed day recorded by an admitted, completed study's plan."""
    rows = log.read(
        """SELECT json_extract(record_json, '$.input.payload.plan.execution_preview.sealed_holdout_days[0]')
        FROM task INDEXED BY task_study_holdout
        WHERE lifecycle = 'SUCCEEDED'
          AND json_type(record_json, '$.input.payload.plan.execution_preview.sealed_holdout_days') = 'array'
          AND json_extract(record_json, '$.input.payload.plan.workspace_id') = ?
          AND json_extract(record_json, '$.input.payload.plan.execution_preview.sealed_holdout_days[0]') <= ?
          AND json_extract(record_json, '$.input.payload.plan.execution_preview.sealed_holdout_days[1]') >= ?
        ORDER BY json_extract(record_json, '$.input.payload.plan.execution_preview.sealed_holdout_days[0]')
        LIMIT 1""",  # noqa: E501
        (workspace, days[1].isoformat(), days[0].isoformat()),
    )
    return None if not rows else date.fromisoformat(rows[0][0])


def read(
    log: HostLog,
    workspace: str,
    since_us: int,
    ends: Mapping[int, Went],
    queued: int,
) -> tuple[Call, ...]:
    """The calls of a workspace that began from a moment on.

    Args:
        log: The Host's log.
        workspace: The workspace's id.
        since_us: The first moment.
        ends: How each exit code of a command went.
        queued: The exit code of a command whose work goes on in a Task.

    Returns:
        Each call once, the first to end first, one without an end by when it began.
    """
    served: dict[str, str] = {}
    for step, call, goal in log.read(_FOR, (workspace, since_us)):
        served |= {step: goal, call: goal}
    found = []
    for asks, values in ((_CALLED, (workspace, since_us, queued)), (_SENT, (workspace, since_us))):
        for *row, goal, command, app, exits, code, why, came in log.read(asks, values):
            span, phase, *_ = row
            if phase == "started":
                went: Went = "unfinished"
            elif came is not None and why is None:
                went = _QUEUED.get(came, "unanswered")
            elif asks is _SENT:
                went = "answered" if why is None and phase == "completed" else "refused"
            else:
                went = ends.get(exits, "unanswered")
            found.append(_call(row, command, app, went, why or code, goal or served.get(span)))
    return tuple(sorted(found, key=lambda one: one.ended_us or one.began_us))


def _call(
    row: Sequence[Any],
    command: str,
    app: str | None,
    went: Went,
    code: str | None,
    goal: str | None,
) -> Call:
    span, phase, kind, actor, began, occurred = row
    by: By = "agent" if kind == "agent" or app not in _UNNAMED else "other"
    return Call(
        by="person" if by == "other" and app == _TERMINAL else by,
        command=str(command),
        went=went,
        session=actor if kind == "agent" else None,
        goal=goal,
        span=span,
        began_us=began,
        ended_us=None if phase == "started" else occurred,
        code=code if went == "refused" else None,
    )


def under(log: HostLog, workspace: str, at_us: int, sessions: Collection[str]) -> dict[str, str]:
    """The goal each of these sessions had last called for when a moment came, none for one that
    had named none."""
    if not sessions:
        return {}
    found = log.read(_UNDER, (workspace, at_us, json.dumps(sorted(sessions))))
    return {str(session): str(goal) for session, goal in found}


def used(log: HostLog, workspace: str, goals: Iterable[str]) -> tuple[Used, ...]:
    """What the sessions that worked for these goals used, by app and model, as their apps' own
    files say. A session counts once and whole, by its newest reading; its helpers are not added to
    it, for its own count may hold theirs."""
    asked = (workspace, json.dumps(sorted(goals)))
    return tuple(Used(*row) for row in log.read(_USED, asked))


class Versions:
    """The product's version a call was answered by, as the Tasks asked for around it say: each
    keeps the one it started under. Between two Tasks of two versions it is not known."""

    def __init__(self, log: HostLog, now: tuple[int, str]) -> None:
        """Read what each Task started under; `now` is this moment and this Host's own version."""
        marks = [*((int(at), str(version)) for at, version in log.read(_VERSIONS)), now]
        self._at = [at for at, _ in marks]
        self._said = [version for _, version in marks]

    def of(self, call: Call) -> str | None:
        """The version this call ended under; None where that is not known."""
        after = bisect_left(self._at, call.ended_us or call.began_us)
        around = {self._said[min(after, len(self._said) - 1)], self._said[max(after - 1, 0)]}
        return around.pop() if len(around) == 1 else None


def refusal(code: str | None, category: Callable[[str], str | None]) -> Refusal:
    """What a refusal was, by the registered `category` of its code alone."""
    return "unnamed" if code is None else _KINDS.get(category(code) or "", "unnamed")


def passed_after(calls: Iterable[Call], work: Callable[[Call], str | None]) -> dict[str, str]:
    """The calls that passed after the same command had been refused in the same work, or, of no
    work, in the same session: each once, however often it was refused before, with the refusal it
    came after last; both by their spans. One that began before a refusal came is no second try of
    it. `calls` in the order they ended."""
    waiting: dict[tuple[str, str], list[Call]] = {}
    found: dict[str, str] = {}
    for one in calls:
        if (place := work(one) or one.session) is None or one.ended_us is None:
            continue
        refused = waiting.setdefault((place, one.command), [])
        if one.went == "refused":
            refused.append(one)
        before = [was for was in refused if (was.ended_us or 0) <= one.began_us]
        if one.went == "answered" and before:
            found[one.span] = before[-1].span
            refused[:] = [was for was in refused if was not in before]
    return found


def count(
    calls: Iterable[Call], category: Callable[[str], str | None], after: Mapping[str, str]
) -> Counted:
    """How these calls went; `after` is what `passed_after` found."""
    found = tuple(calls)
    ended = [one for one in found if one.went != "unfinished"]
    answered = [one for one in ended if one.went == "answered"]
    refused = [one for one in ended if one.went == "refused"]
    kinds: Counter[Refusal] = Counter()
    for code, times in Counter(one.code for one in refused).items():
        kinds[refusal(code, category)] += times
    took = [(one.ended_us - one.began_us) / 1e6 for one in answered if one.ended_us is not None]
    middle, ninetieth = _shares(took) if len(took) >= ENOUGH else (None, None)
    return Counted(
        asked=len(ended),
        answered=len(answered),
        refused=len(refused),
        unanswered=len(ended) - len(answered) - len(refused),
        unfinished=len(found) - len(ended),
        refusals={kind: kinds[kind] for kind in ("rule", "fields", "fault", "unnamed")},
        retried=sum(one.span in after for one in answered),
        middle=middle,
        ninetieth=ninetieth,
        last_us=max((one.ended_us or one.began_us for one in found), default=None),
    )


def _shares(took: Sequence[float]) -> tuple[float, float]:
    """The middle and the ninetieth of a hundred, between two values where none stands there."""
    parts = quantiles(took, n=10, method="inclusive")
    return parts[4], parts[8]


__all__ = [
    "ENOUGH",
    "By",
    "Call",
    "Counted",
    "Refusal",
    "Versions",
    "Went",
    "count",
    "passed_after",
    "read",
    "refusal",
    "under",
    "used",
]
