"""The workspace's observations, read from the Host's log.

The Host writes each kept observation into its log as one event (`trace_record`): its payload as
the event's attributes and the record's own fields (its clocks, source and sequence, authority,
retention, Task, run, stage and correlation ids) as the `observation` attribute. The event's type
is its kind, the event's id its identity and its place in the log its ordinal; the store epoch is
the log's first event, which changes only when the data root is made again. An agent's event
carries its subject's session, agent, model and token counts under their OpenTelemetry GenAI names
(`agent_attributes`) and its summary as the event's text; `payload_of` inverts both.
"""

from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import AbstractContextManager
from datetime import UTC, datetime, timedelta
from itertools import chain
from typing import TYPE_CHECKING, Any, Final, Literal, NamedTuple, Protocol

from alphalattice.capabilities.domain_contracts import telemetry_names as telemetry
from alphalattice.kernel.config import AGENT_HOSTS

from .contracts import (
    ObservationReadCursor,
    ObservationReadItem,
    ObservationReadPage,
    ObservationRecord,
)

if TYPE_CHECKING:
    from .question_digest import QuestionRows, QuestionScope

MAXIMUM_READ_PAGE: Final = 500
"""The most observations one read returns."""
KINDS: Final = {
    telemetry.SPAN_PRODUCT_OPERATION: "ProductOperationObserved",
    telemetry.EVENT_AGENT_ACTIVITY: "ExternalActivityObserved",
    telemetry.EVENT_TASK_TRANSITION: "TaskControlTransition",
    telemetry.EVENT_ARTIFACT_VERIFIED: "ArtifactVerificationObserved",
    telemetry.EVENT_CLOCK_CORRELATED: "ClockCorrelationRecorded",
}
"""The event types an observation is written as, and the kind each is."""
TYPES: Final = tuple(KINDS)
TYPE_OF: Final = {kind: type_ for type_, kind in KINDS.items()}
OBSERVATION_ID: Final = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
"""An observation's id: the id of the log event that keeps it, issued by the Host and opaque; only
its shape is checked before it is looked up."""
GENAI_IDS: Final = ("native_session_id", "native_agent_id", "model")
GENAI: Final = {
    "native_session_id": telemetry.GEN_AI_CONVERSATION_ID,
    "native_agent_id": telemetry.GEN_AI_AGENT_ID,
    "model": "gen_ai.response.model",
    "input_tokens": "gen_ai.usage.input_tokens",
    "output_tokens": "gen_ai.usage.output_tokens",
    "cache_read_tokens": "gen_ai.usage.cache_read.input_tokens",
    "cache_write_tokens": "gen_ai.usage.cache_creation.input_tokens",
}
"""An agent event's subject fields with an OpenTelemetry GenAI name: the ids, then the counts."""
_CACHED: Final = ("cache_read_tokens", "cache_write_tokens")
INDEXED: Final = (
    "event_kind",
    "operation",
    "caller",
    "phase",
    "status",
    "stopped_strategies",
    "stop_reason_withheld",
    "stop_reason_by_agent",
    *(GENAI[key] for key in GENAI_IDS),
)
SUBJECT_INDEXED: Final = ("native_session_id", "agent_session", "agent_vendor", "role")
OBSERVATION_INDEXED: Final = (
    "source_kind",
    "authority",
    "run_id",
    "correlation_ids",
)
"""What the reads select an observation's event on: its attributes, its subject's and its
own fields', kept as attributes when the whole is the event's text (`observation.in_text`)."""
_OBSERVATIONS: Final = f"type IN ({', '.join(repr(name) for name in TYPES)}) AND workspace_id = ?"
_NATIVE_SESSION: Final = (
    f"COALESCE(json_extract(attrs, '$.\"{telemetry.GEN_AI_CONVERSATION_ID}\"'), "
    "json_extract(attrs, '$.subject.native_session_id'))"
)
"""The subject's native session: an agent's event names it under its GenAI name."""
_SESSION: Final = f"COALESCE({_NATIVE_SESSION}, json_extract(attrs, '$.subject.agent_session'))"
"""The Session an exchange or an agent's operation belongs to."""
_EVENT_KIND: Final = "json_extract(attrs, '$.event_kind')"
_SNAPSHOT_GROUP: Final = f"""{_EVENT_KIND}, json_extract(attrs, '$."{telemetry.GEN_AI_AGENT_ID}"'),
    CASE {_EVENT_KIND}
        WHEN 'NATIVE_AGENT_USAGE' THEN json_extract(attrs, '$."gen_ai.response.model"')
        ELSE json_extract(attrs, '$.subject.role') END"""
_SNAPSHOT_KINDS: Final = f"""({_EVENT_KIND} IN (
    'NATIVE_AGENT_USAGE', 'NATIVE_SUBAGENT_START_HOOK', 'NATIVE_SUBAGENT_STOP_HOOK')
    OR ({_EVENT_KIND} = 'NATIVE_COORDINATION_MESSAGE'
        AND json_extract(attrs, '$.subject.message_kind') = 'session_bound'))"""
_EPOCH: Final = datetime(1970, 1, 1, tzinfo=UTC)


_QUESTION_GOAL = """COALESCE(json_extract(e.attrs, '$.subject.goal_id'),
    json_extract(e.attrs, '$.goal_id'), json_extract(e.attrs, '$."alphalattice.goal_id"'))"""
_QUESTION_ROAD = "json_extract(e.attrs, '$.subject.road_id')"
_QUESTION_TASK = """CASE WHEN e.subject_kind = 'task' THEN e.subject_id ELSE
    COALESCE(json_extract(e.attrs, '$.task_id'),
        json_extract(e.attrs, '$.observation.task_id'), json_extract(e.attrs, '$.subject.task_id'))
    END"""
_QUESTION_KINDS = ", ".join(
    repr(kind)
    for kind in (
        telemetry.SPAN_PRODUCT_OPERATION,
        telemetry.SPAN_CLI_CALL,
        telemetry.EVENT_TASK_TRANSITION,
        telemetry.EVENT_AGENT_ACTIVITY,
    )
)

_CLOSED_ANCHOR = """
CASE ?9
    WHEN 'goal' THEN (SELECT event_id FROM event
        WHERE workspace_id = ?7 AND type = 'product.operation'
          AND json_extract(attrs, '$.subject.goal_id') = ?2
          AND json_extract(attrs, '$.subject.goal_hash') = ?10
          AND json_extract(attrs, '$.operation') IN ('GOAL_SUBMIT', 'GOAL_ABANDON')
          AND phase = 'completed' AND json_extract(attrs, '$.status') IN ('GOAL_SAVED', 'COMPLETE')
        ORDER BY seq LIMIT 1)
    WHEN 'road' THEN (SELECT event_id FROM event
        WHERE workspace_id = ?7 AND type = 'road.ended'
          AND subject_kind = 'road' AND subject_id = ?2 ORDER BY seq DESC LIMIT 1)
    WHEN 'task' THEN CASE ?11
        WHEN 'SUCCEEDED' THEN (SELECT event_id FROM event
            WHERE workspace_id = ?7 AND type = 'artifact.verified'
              AND subject_kind = 'artifact' AND subject_id = ?10
              AND json_extract(attrs, '$.observation.task_id') = ?2
              AND json_extract(attrs, '$.artifact_kind') = 'PortfolioReviewPublication'
              AND json_extract(attrs, '$.result_ref_hash') = ?10
              AND json_extract(attrs, '$.availability') = 'AVAILABLE'
            ORDER BY seq LIMIT 1)
        ELSE (SELECT event_id FROM event WHERE seq = (
            SELECT MIN(terminal_seq) FROM (
                SELECT (SELECT seq FROM event
                    WHERE workspace_id = ?7 AND type = 'task.transition'
                      AND subject_kind = 'task' AND subject_id = ?2
                      AND json_extract(attrs, '$.disposition') = 'COMMAND_RETURNED'
                      AND json_extract(attrs, '$.task_lifecycle') = 'CANCELLED'
                    ORDER BY seq LIMIT 1) AS terminal_seq
                UNION ALL
                SELECT (SELECT seq FROM event
                    WHERE workspace_id = ?7 AND type = 'product.operation'
                      AND json_extract(attrs, '$.task_id') = ?2
                      AND json_extract(attrs, '$.operation') = 'CANCEL'
                      AND phase = 'completed'
                      AND json_extract(attrs, '$.task_lifecycle') = 'CANCELLED'
                      AND json_extract(attrs, '$.status') IS NOT 'REFUSED'
                    ORDER BY seq LIMIT 1)
            )))
    END
END
"""
_OPEN_ANCHOR = """
CASE ?9
    WHEN 'goal' THEN (SELECT event_id FROM event
        WHERE workspace_id = ?7 AND type = 'product.operation'
          AND json_extract(attrs, '$.subject.goal_id') = ?2 ORDER BY seq LIMIT 1)
    WHEN 'road' THEN (SELECT event_id FROM event
        WHERE workspace_id = ?7 AND type = 'road.approved'
          AND subject_kind = 'road' AND subject_id = ?2 ORDER BY seq LIMIT 1)
    WHEN 'task' THEN (SELECT event_id FROM event
        WHERE workspace_id = ?7 AND type = 'product.operation'
          AND json_extract(attrs, '$.task_id') = ?2 ORDER BY seq LIMIT 1)
END
"""

_QUESTION_ROWS = f"""
WITH anchors AS (
    SELECT opened.workspace_id, opened.seq AS opening, closed.seq AS terminal,
           opened.event_id AS opening_id, closed.event_id AS terminal_id,
           opened.occurred_us AS start_us, closed.occurred_us AS end_us,
           (SELECT event_id FROM event ORDER BY seq LIMIT 1) AS epoch
    FROM event AS opened
    JOIN event AS closed ON closed.event_id = COALESCE(?5, ({_CLOSED_ANCHOR}))
        AND closed.workspace_id = opened.workspace_id
    WHERE opened.event_id = COALESCE(?6, ({_OPEN_ANCHOR})) AND opened.workspace_id = ?7
      AND closed.seq > opened.seq AND closed.occurred_us >= opened.occurred_us
      AND ?2 IN (opened.subject_id, json_extract(opened.attrs, '$.subject.goal_id'),
          json_extract(opened.attrs, '$.subject.road_id'),
          json_extract(opened.attrs, '$.task_id'), json_extract(opened.attrs, '$.subject.task_id'),
          json_extract(opened.attrs, '$.subject.update_task_id'))
      AND ?2 IN (closed.subject_id, json_extract(closed.attrs, '$.subject.goal_id'),
          json_extract(closed.attrs, '$.subject.road_id'),
          json_extract(closed.attrs, '$.task_id'),
          json_extract(closed.attrs, '$.observation.task_id'),
          json_extract(closed.attrs, '$.subject.task_id'),
          json_extract(closed.attrs, '$.subject.update_task_id'))
)
SELECT anchors.start_us, anchors.end_us, anchors.epoch,
       e.seq, e.event_id, e.type, e.phase, e.occurred_us, e.started_us, e.subject_id,
       json_object(
           'goal', {_QUESTION_GOAL},
           'task', {_QUESTION_TASK},
           'in_text', json_extract(e.attrs, '$.observation.in_text'),
           'operation', json_extract(e.attrs, '$.operation'),
           'command', json_extract(e.attrs, '$.command'),
           'actor', e.actor_kind,
           'caller', json_extract(e.attrs, '$.caller'),
           'span', e.span_id,
           'unfinished', e.phase = 'started' AND NOT EXISTS (
               SELECT 1 FROM event AS done WHERE done.span_id = e.span_id
                 AND done.phase IN ('completed', 'failed', 'cancelled')
                 AND done.seq <= anchors.terminal
           ),
           'role', COALESCE(json_extract(e.attrs, '$.subject.role'),
                            json_extract(e.attrs, '$.subject.agent_role')),
           'session', {_SESSION.replace("attrs", "e.attrs")},
           'vendor', COALESCE(json_extract(e.attrs, '$.subject.native_host'),
                              json_extract(e.attrs, '$.subject.agent_vendor')),
           'status', json_extract(e.attrs, '$.status'),
           'failure', json_extract(e.attrs, '$.failure_code'),
           'next_action', json_extract(e.attrs, '$.subject.next_action'),
           'road', {_QUESTION_ROAD},
           'result', json_extract(e.attrs, '$.subject.result_hash'),
           'fields', json_extract(e.attrs, '$.request_fields'),
           'frontier', COALESCE(json_extract(e.attrs, '$.projection_hash'),
                                json_extract(e.attrs, '$.subject.goal_hash'),
                                json_extract(e.attrs, '$.subject.publication_hash'),
                                json_extract(e.attrs, '$.subject.result_hash')),
           'task_kind', json_extract(e.attrs, '$.task_class'),
           'task_state', json_extract(e.attrs, '$.task_lifecycle'),
           'event_kind', json_extract(e.attrs, '$.event_kind'),
           'native_agent', json_extract(e.attrs, '$."gen_ai.agent.id"'),
           'model', json_extract(e.attrs, '$."gen_ai.response.model"'),
           'input_tokens', json_extract(e.attrs, '$."gen_ai.usage.input_tokens"')
               - COALESCE(json_extract(e.attrs, '$."gen_ai.usage.cache_read.input_tokens"'), 0)
               - COALESCE(json_extract(e.attrs, '$."gen_ai.usage.cache_creation.input_tokens"'), 0),
           'output_tokens', json_extract(e.attrs, '$."gen_ai.usage.output_tokens"'),
           'cache_read_tokens', json_extract(e.attrs, '$."gen_ai.usage.cache_read.input_tokens"'),
           'cache_write_tokens',
               json_extract(e.attrs, '$."gen_ai.usage.cache_creation.input_tokens"')
       ), anchors.opening_id, anchors.terminal_id
FROM anchors
LEFT JOIN event AS e INDEXED BY event_workspace
  ON e.workspace_id = anchors.workspace_id
 AND e.seq >= anchors.opening + (?9 IS NULL) AND e.seq <= anchors.terminal
 AND e.type IN ({_QUESTION_KINDS})
 AND (e.type NOT IN ('{telemetry.SPAN_PRODUCT_OPERATION}', '{telemetry.SPAN_CLI_CALL}')
      OR e.phase IS NOT NULL)
 AND (e.type <> '{telemetry.EVENT_AGENT_ACTIVITY}'
      OR json_extract(e.attrs, '$.event_kind') = 'NATIVE_AGENT_USAGE')
 AND (?3 IS NULL OR COALESCE({_QUESTION_GOAL}, ?3) = ?3)
 AND ((?1 <> 'DAILY' AND COALESCE(?9, '') <> 'road')
      OR COALESCE({_QUESTION_ROAD}, ?2) = ?2)
 AND (
     (?1 IN ('GOAL', 'FIRST_USE') AND {_QUESTION_GOAL} = ?2)
     OR ((?1 = 'DAILY' OR ?9 = 'road') AND {_QUESTION_ROAD} = ?2)
     OR (?1 = 'REVIEW' AND {_QUESTION_TASK} = ?2)
     OR {_QUESTION_TASK} IN (SELECT value FROM json_each(?4))
 )
ORDER BY e.seq
LIMIT ?8
"""
"""Project only attributed facts before counting the rows, without opening event text."""


class ObservationStorageError(RuntimeError):
    """Bounded, user-safe failure to read or keep the workspace's records."""

    def __init__(self, failure_code: str, detail: str) -> None:
        """Keep a stable failure code and bounded user-safe detail."""
        safe_detail = " ".join(str(detail).split())[:1000] or type(self).__name__
        super().__init__(safe_detail)
        self.failure_code = failure_code
        self.safe_detail = safe_detail


class LogReader(Protocol):
    """What the reads need of the Host's log: rows as the Host sees them, its open batch too."""

    def read(self, sql: str, args: tuple[Any, ...] = ()) -> list[sqlite3.Row]:
        """Rows of `sql` with `args`."""

    def read_pages(
        self, sql: str, args: tuple[Any, ...], *, page_size: int
    ) -> AbstractContextManager[Iterator[tuple[sqlite3.Row, ...]]]:
        """One bounded read cursor, in pages."""
        ...


def agent_attributes(payload: Mapping[str, Any]) -> dict[str, Any]:
    """An agent event's attributes, its summary aside: its subject's session, agent, model and
    token counts under their OpenTelemetry GenAI names, the counts as numbers and the input with
    its cached part (as GenAI counts it); the rest of its subject as it came."""
    attributes = {key: value for key, value in payload.items() if key not in ("summary", "subject")}
    subject = dict(payload.get("subject") or {})
    attributes |= {GENAI[key]: subject.pop(key) for key in GENAI_IDS if key in subject}
    counts = {key: int(subject.pop(key)) for key in GENAI if str(subject.get(key, "")).isdigit()}
    attributes |= {GENAI[key]: count for key, count in counts.items()}
    if "input_tokens" in counts:  # the uncached input, as the vendors' session files count it
        attributes[GENAI["input_tokens"]] += sum(counts.get(key, 0) for key in _CACHED)
    return attributes | ({"subject": subject} if subject else {})


def payload_of(event_type: str, attributes: Mapping[str, Any], text: str | None) -> dict[str, Any]:
    """The payload an observation's event was written from: `agent_attributes` inverted for an
    agent's event (its counts strings again, as the session files give them), whose summary is the
    text; any other event's attributes as they are. The `observation` attribute is set aside."""
    payload = {key: value for key, value in attributes.items() if key != "observation"}
    if event_type != telemetry.EVENT_AGENT_ACTIVITY:
        if (
            event_type == telemetry.SPAN_PRODUCT_OPERATION
            and "stopped_strategies" in payload
            and text
        ):
            payload["stop_reason"] = text
        return payload
    subject = dict(payload.pop("subject", None) or {})
    counts = {key: payload.pop(GENAI[key], None) for key in GENAI if key not in GENAI_IDS}
    subject |= {key: payload.pop(GENAI[key]) for key in GENAI_IDS if GENAI[key] in payload}
    counts = {key: value for key, value in counts.items() if value is not None}
    if "input_tokens" in counts:
        counts["input_tokens"] -= sum(counts.get(key, 0) for key in _CACHED)
    subject |= {key: str(value) for key, value in counts.items()}
    return payload | {"summary": text} | ({"subject": subject} if subject else {})


def agent_event(source_id: str, source_sequence: int) -> str:
    """The subject id of an agent's event: its producer's source and sequence, which a replay
    repeats."""
    return f"{source_id}#{source_sequence}"


class StrategyStop(NamedTuple):
    """The existing workspace event that stopped a strategy."""

    occurred_at: datetime
    record_id: str
    reason: str | None
    reason_withheld: bool = False
    by_agent: bool = False
    """Whether the reason is in the agent's own words, not in what the person said."""


class LogObservations:
    """The observation ledger's reads, answered from one workspace's events in the Host's log."""

    def __init__(self, log: LogReader, workspace_id: str) -> None:
        """Read `workspace_id`'s observations from `log`."""
        self._log, self._workspace = log, workspace_id
        self._epoch: str | None = None

    @property
    def store_epoch(self) -> str:
        """The log's identity, its first event's id: cursors are scoped to it."""
        if self._epoch is None:
            rows = self._rows("SELECT event_id FROM event ORDER BY seq LIMIT 1", ())
            self._epoch = str(rows[0][0]).replace("-", "") if rows else "0" * 32
        return self._epoch

    def head_ordinal(self) -> int:
        """The newest observation's place in the log, 0 when there is none."""
        rows = self._rows(f"SELECT COALESCE(MAX(seq), 0) FROM event WHERE {_OBSERVATIONS}")
        return int(rows[0][0])

    def question_digest(self, scope: QuestionScope) -> bytes:
        """Read one closed question's held facts and project its bounded reflection digest."""
        if scope.outcome == "OPEN":
            raise ValueError("observation.question_open")
        opening, terminal = scope.opening_id, scope.terminal_id
        if scope.locator is None and (opening is None or terminal is None):
            raise ValueError("observation.question_trace_unavailable")
        if any(
            OBSERVATION_ID.fullmatch(handle) is None
            for handle in (scope.question_id, opening, terminal)
            if handle is not None
        ):
            raise ValueError("observation.question_scope_invalid")

        from .question_digest import (  # lazy: closed question projection only
            MAXIMUM_QUESTION_ROWS,
            collect_question_rows,
            project_question,
        )

        def read() -> QuestionRows:
            with self._log.read_pages(
                _QUESTION_ROWS,
                (
                    scope.kind,
                    scope.question_id,
                    scope.question_id if scope.kind in ("GOAL", "FIRST_USE") else scope.goal_id,
                    json.dumps(scope.task_ids),
                    terminal,
                    opening,
                    self._workspace,
                    MAXIMUM_QUESTION_ROWS + 1,
                    scope.locator,
                    scope.result_ref.reference if scope.result_ref is not None else None,
                    "SUCCEEDED" if scope.outcome == "COMPLETE" else "CANCELLED",
                ),
                page_size=MAXIMUM_READ_PAGE,
            ) as pages:
                return collect_question_rows(chain.from_iterable(pages))

        try:
            rows = _guarded(read)
        except ValueError as error:
            if scope.locator is not None and str(error) == "observation.question_scope_invalid":
                raise ValueError("observation.question_trace_unavailable") from error
            raise
        return project_question(scope, rows)

    def observations_after(
        self, cursor: ObservationReadCursor | None, *, limit: int
    ) -> ObservationReadPage:
        """At most `limit` observations in log order after the cursor; no cursor reads the newest
        `limit`, and a cursor from another epoch or past the head is RESET with a fresh tail."""
        if not 1 <= limit <= MAXIMUM_READ_PAGE:
            raise ValueError("observation.read_limit_invalid")
        head = self.head_ordinal()
        if cursor is None or cursor.store_epoch != self.store_epoch or cursor.ordinal > head:
            disposition: Literal["TAIL", "RESET"] = "TAIL" if cursor is None else "RESET"
            rows = self._events(f"{_OBSERVATIONS} ORDER BY seq DESC LIMIT ?", (limit + 1,))
            return self._page(disposition, head, list(reversed(rows[:limit])), len(rows) > limit)
        rows = self._events(
            f"{_OBSERVATIONS} AND seq > ? ORDER BY seq LIMIT ?", (cursor.ordinal, limit + 1)
        )
        return self._page("CONTINUED", head, rows[:limit], len(rows) > limit)

    def observations_of_kind(
        self,
        schema_kind: str,
        *,
        limit: int,
        before: int | None = None,
        native_session_id: str | None = None,
        snapshots: bool = False,
        head_ordinal: int | None = None,
    ) -> ObservationReadPage:
        """A kind's, or a selected Session's, observations in log order, as the ledger read them:
        a Session's exchanges with its agent operations, or its latest usage, hooks and binding
        (`snapshots`), independently of `before`."""
        if not 1 <= limit <= MAXIMUM_READ_PAGE:
            raise ValueError("observation.read_limit_invalid")
        if (
            not schema_kind
            or (before is not None and before < 1)
            or (head_ordinal is not None and head_ordinal < 0)
        ):
            raise ValueError("observation.read_cursor_invalid")
        head = self.head_ordinal() if head_ordinal is None else head_ordinal
        where = f"{_OBSERVATIONS} AND type = ?"
        args: list[str | int] = [self._workspace, TYPE_OF.get(schema_kind, "")]
        session = schema_kind == "ExternalActivityObserved" and not snapshots
        if native_session_id is not None and session:
            # Operations belong to the Session span; its last message is not its endpoint.
            where = f"""{_OBSERVATIONS} AND {_SESSION} = ? AND (
                type = '{telemetry.EVENT_AGENT_ACTIVITY}'
                OR (type = '{telemetry.SPAN_PRODUCT_OPERATION}'
                    AND json_extract(attrs, '$.observation.source_kind') = 'PRODUCT_OPERATION'
                    AND json_extract(attrs, '$.observation.authority') = 'OPERATIONAL_ASSERTION'
                    AND json_extract(attrs, '$.subject.agent_vendor')
                        IN (SELECT value FROM json_each(?))))"""
            args = [self._workspace, native_session_id, json.dumps(list(AGENT_HOSTS))]
        elif native_session_id is not None:
            where += f" AND {_NATIVE_SESSION} = ?"
            args.append(native_session_id)
        if snapshots:
            where = f"""seq IN (SELECT MAX(seq) FROM event WHERE {where} AND seq <= ?
                AND {_SNAPSHOT_KINDS} GROUP BY {_SNAPSHOT_GROUP})"""
            args.append(head)
        else:
            where += " AND seq < ?"
            args.append(head + 1 if before is None else min(before, head + 1))
            if native_session_id is not None:
                where += f" AND {_EVENT_KIND} IS NOT 'NATIVE_AGENT_USAGE'"
        rows = self._events(f"{where} ORDER BY seq DESC LIMIT ?", (*args, limit + 1), scoped=False)
        return self._page("TAIL", head, list(reversed(rows[:limit])), len(rows) > limit)

    def strategy_stop(self, package: str, after: datetime | None = None) -> StrategyStop | None:
        """The latest stop, or the first since the caller's particular start."""
        order = "seq DESC" if after is None else "occurred_us, seq"
        rows = self._rows(
            f"""SELECT occurred_us, event_id,
                json_type(attrs, '$.stopped_strategies'),
                json_extract(attrs, '$.observation.in_text'),
                (SELECT text FROM event_text WHERE event_text.seq = event.seq),
                json_extract(attrs, '$.stop_reason_withheld'),
                json_extract(attrs, '$.stop_reason_by_agent')
            FROM event
            WHERE workspace_id = ? AND type = 'product.operation' AND phase = 'completed'
              AND occurred_us >= ?
              AND json_extract(attrs, '$.operation') = 'STRATEGY_DEACTIVATE'
              AND json_extract(attrs, '$.status') = 'DEACTIVATED'
              AND (
                  EXISTS (
                      SELECT 1 FROM json_each(event.attrs, '$.stopped_strategies') WHERE value = ?
                  ) OR (
                      json_type(attrs, '$.stopped_strategies') IS NULL AND (
                          json_extract(attrs, '$.subject.strategy_package_id') = ?
                          OR (
                              json_type(attrs, '$.request_fields') = 'array'
                              AND NOT EXISTS (
                                  SELECT 1 FROM json_each(event.attrs, '$.request_fields')
                                  WHERE value = 'strategy_package_id'
                              )
                          )
                      )
                  )
              )
            ORDER BY {order} LIMIT 1""",
            (
                self._workspace,
                0 if after is None else int(after.timestamp() * 1_000_000),
                package,
                package,
            ),
        )
        if not rows:
            return None
        occurred, record, current, in_text, text, withheld, by_agent = rows[0]
        reason = (json.loads(text)["text"] if in_text else text) if current else None
        at = datetime.fromtimestamp(occurred / 1_000_000, UTC)
        return StrategyStop(at, record, reason, bool(withheld), bool(by_agent))

    def strategy_stop_reasons(self, packages: Sequence[str]) -> dict[str, tuple[str, bool]]:
        """Project the reasons of the latest stops for the requested strategies in one read, each
        with whether it is in the agent's own words."""
        if not packages:
            return {}
        rows = self._rows(
            """WITH stops AS (
                SELECT p.value AS package, max(e.seq) AS seq
                FROM event e, json_each(e.attrs, '$.stopped_strategies') p
                WHERE e.workspace_id = ? AND e.type = 'product.operation' AND e.phase = 'completed'
                  AND json_extract(e.attrs, '$.operation') = 'STRATEGY_DEACTIVATE'
                  AND json_extract(e.attrs, '$.status') = 'DEACTIVATED'
                  AND p.value IN (SELECT value FROM json_each(?))
                GROUP BY p.value
            )
            SELECT stops.package, CASE WHEN json_extract(e.attrs, '$.observation.in_text')
                THEN json_extract(r.text, '$.text') ELSE r.text END,
                json_extract(e.attrs, '$.stop_reason_by_agent')
            FROM stops JOIN event e USING (seq) JOIN event_text r USING (seq)""",
            (self._workspace, json.dumps(packages)),
        )
        return {package: (said, bool(by)) for package, said, by in rows if said is not None}

    def read(self, observation_id: str) -> ObservationRecord:
        """One observation by its id, the id of the event that keeps it.

        Raises:
            ValueError: No observation has that id (`observation.tampered`, as the ledger said).
        """
        rows = self._events(f"{_OBSERVATIONS} AND event_id = ? LIMIT 1", (observation_id,))
        if not rows:
            raise ValueError("observation.tampered")
        return rows[0].record

    def replayed(self, source_id: str, source_sequence: int) -> ObservationRecord | None:
        """The agent's event already kept for this producer source and sequence, if any."""
        rows = self._events(
            f"workspace_id = ? AND type = '{telemetry.EVENT_AGENT_ACTIVITY}'"
            " AND subject_kind = 'agent_event' AND subject_id = ? LIMIT 1",
            (agent_event(source_id, source_sequence),),
        )
        return rows[0].record if rows else None

    def unique_correlated_observation(
        self, run_id: str, schema_kind: str, correlation_id: str
    ) -> ObservationRecord | None:
        """The one observation of a run and kind whose correlation ids hold `correlation_id`.

        Raises:
            ValueError: A selector is empty, or more than one observation matches.
        """
        if any(
            not isinstance(value, str) or not value
            for value in (run_id, schema_kind, correlation_id)
        ):
            raise ValueError("observation.correlation_selector_invalid")
        rows = self._events(
            f"""{_OBSERVATIONS} AND json_extract(attrs, '$.observation.run_id') = ? AND type = ?
            AND EXISTS (SELECT 1 FROM json_each(attrs, '$.observation.correlation_ids')
                WHERE type = 'text' AND value = ?) LIMIT 2""",
            (run_id, TYPE_OF.get(schema_kind, ""), correlation_id),
        )
        if len(rows) > 1:
            raise ValueError("observation.correlation_ambiguous")
        return rows[0].record if rows else None

    def calls(
        self, items: Sequence[ObservationReadItem]
    ) -> tuple[dict[str, str], dict[str, dict[str, object]]]:
        """Find each observation's nearest call in the same trace, by span ancestry.

        Every step reads one trace by its own index: the join runs from the spans to their events,
        and `+` keeps the workspace's index, which holds the whole log, out of the choice.
        """
        wanted = [
            (item.record.observation_id, item.trace_id, item.span_id)
            for item in items
            if item.trace_id and item.span_id
        ]
        attached: dict[str, str] = {}
        calls: dict[str, dict[str, object]] = {}
        for at in range(0, len(wanted), MAXIMUM_READ_PAGE):
            chunk = json.dumps(wanted[at : at + MAXIMUM_READ_PAGE])
            rows = self._rows(
                f"""WITH RECURSIVE ancestry(observation, trace, span, depth) AS (
                    SELECT json_extract(value, '$[0]'), json_extract(value, '$[1]'),
                           json_extract(value, '$[2]'), 0 FROM json_each(?)
                    UNION
                    SELECT a.observation, a.trace, e.parent_span_id, a.depth + 1
                    FROM ancestry a CROSS JOIN event e
                      ON +e.workspace_id = ? AND e.trace_id = a.trace AND e.span_id = a.span
                    WHERE a.depth < 24 AND e.parent_span_id IS NOT NULL
                      AND e.parent_span_id <> a.span
                )
                SELECT a.observation, a.trace, e.span_id, e.phase, e.started_us, e.occurred_us,
                       e.attrs
                FROM ancestry a CROSS JOIN event e
                  ON +e.workspace_id = ? AND e.trace_id = a.trace AND e.span_id = a.span
                WHERE e.type = '{telemetry.SPAN_CLI_CALL}' OR (
                    e.type = '{telemetry.SPAN_HOST_REQUEST}'
                    AND json_extract(e.attrs, '$.{telemetry.CALL_INPUTS}') IS NOT NULL
                )
                ORDER BY a.depth, e.seq""",
                (chunk, self._workspace, self._workspace),
            )
            for observation, trace, span, phase, started, occurred, attrs in rows:
                key = f"{trace}-{span}"
                if attached.setdefault(observation, key) != key:
                    continue
                values = json.loads(attrs)
                call = calls.setdefault(
                    key,
                    {
                        "span_id": span,
                        "command": values.get("command"),
                        "conversation": values.get(telemetry.GEN_AI_CONVERSATION_ID),
                        "unattributed": bool(values.get("unattributed")),
                        "started_at": _moment(occurred if phase == "started" else started),
                        "ended_at": None,
                    },
                )
                if phase != "started":
                    call |= {"ended_at": _moment(occurred), "exit_code": values.get("exit_code")}
                if app := values.get(telemetry.AGENT_APP):
                    call["app"] = app
                if isinstance(inputs := values.get(telemetry.CALL_INPUTS), str):
                    call["inputs"] = json.loads(inputs)
        return attached, calls

    def refusal_counts(self, *, since_day: str) -> tuple[dict[str, object], ...]:
        """The refusals on or after a day, one row a day, operation, code, caller kind and vendor,
        with its count and first and last moments, the most frequent first."""
        since = int(
            (datetime.fromisoformat(since_day).replace(tzinfo=UTC) - _EPOCH)
            / timedelta(microseconds=1)
        )
        fields = ("operation", "failure_code", "caller", "vendor")
        columns = ", ".join(f"json_extract(attrs, '$.{name}') AS {name}" for name in fields)
        rows = self._rows(
            f"""SELECT date(occurred_us / 1000000, 'unixepoch') AS day, {columns},
                COUNT(*) AS count, MIN(occurred_us), MAX(occurred_us) FROM event
            WHERE type = '{telemetry.EVENT_REQUEST_REFUSED}'
            AND workspace_id = ? AND occurred_us >= ?
            GROUP BY day, {", ".join(fields)}
            ORDER BY count DESC, day DESC, {", ".join(fields)} LIMIT ?""",
            (self._workspace, since, MAXIMUM_READ_PAGE),
        )
        return tuple(
            dict(zip(("day", *fields), row[:5], strict=True))
            | {"count": int(row[5]), "first_at": _moment(row[6]), "last_at": _moment(row[7])}
            for row in rows
        )

    def _events(
        self, where: str, args: tuple[Any, ...], *, scoped: bool = True
    ) -> list[ObservationReadItem]:
        text = "(SELECT text FROM event_text WHERE event_text.seq = event.seq)"
        columns = "seq, type, attrs, " + text + ", event_id, trace_id, span_id, parent_span_id"
        sql = f"SELECT {columns} FROM event WHERE {where}"
        rows = self._rows(sql, (self._workspace, *args) if scoped else args)
        return [_item(row) for row in rows]

    def _page(
        self,
        disposition: Literal["TAIL", "CONTINUED", "RESET"],
        head: int,
        items: list[ObservationReadItem],
        more: bool,
    ) -> ObservationReadPage:
        return ObservationReadPage(
            disposition=disposition,
            store_epoch=self.store_epoch,
            head_ordinal=head,
            items=tuple(items),
            more=more,
        )

    def _rows(self, sql: str, args: tuple[Any, ...] | None = None) -> list[sqlite3.Row]:
        return _guarded(lambda: self._log.read(sql, (self._workspace,) if args is None else args))


_OWN: Final = frozenset(ObservationRecord.model_fields) - {
    "kind",
    "schema_kind",
    "observation_id",
    "inline_safe_payload",
}
"""The record's own fields an event's `observation` attribute keeps. Any other key there is set
aside: the in-text marker, and the envelope's fields (its kind, version, sensitivity, hashes and
minted id) that rows written before the envelope retired still hold."""


def _item(row: sqlite3.Row) -> ObservationReadItem:
    """The observation one event row keeps: its kind the event's type, its id the event's, its own
    fields and its payload from the event's attributes and text."""
    attributes, text = json.loads(row[2]), row[3]
    if attributes["observation"].get("in_text"):
        whole = json.loads(text)
        attributes, text = whole["attributes"], whole["text"]
    own = {key: value for key, value in attributes["observation"].items() if key in _OWN}
    record = ObservationRecord.model_validate(
        own
        | {
            "schema_kind": KINDS[row[1]],
            "observation_id": row[4],
            "inline_safe_payload": payload_of(row[1], attributes, text),
        }
    )
    return ObservationReadItem(
        ordinal=int(row[0]), record=record, trace_id=row[5], span_id=row[6], parent_span_id=row[7]
    )


def _moment(us: int) -> str:
    return (_EPOCH + timedelta(microseconds=int(us))).isoformat()


def _guarded[Result](read: Callable[[], Result]) -> Result:
    try:
        return read()
    except sqlite3.Error as error:
        raise ObservationStorageError(
            "activity.storage_unavailable", type(error).__name__
        ) from error
