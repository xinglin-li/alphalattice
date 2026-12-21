"""Timing partitions and bounded summaries of recorded question facts."""

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass
from heapq import heappop, heappush
from itertools import chain, pairwise
from typing import Any, Literal

from alphalattice.capabilities.domain_contracts import telemetry_names as telemetry

MAXIMUM_QUESTION_ROWS = 20_000
MAXIMUM_QUESTION_INPUT_BYTES = 8 * 1024 * 1024
MAXIMUM_DIGEST_BYTES = 12_288
DIGEST_VERSION = 1
UNATTRIBUTED = "unattributed"

type QuestionKind = Literal["FIRST_USE", "GOAL", "DAILY", "REVIEW"]
type QuestionOutcome = Literal["OPEN", "COMPLETE", "FAILED", "CANCELLED"]


@dataclass(frozen=True, slots=True)
class QuestionScope:
    """A Host question owner's anchors, admitted Task IDs and closed result."""

    kind: QuestionKind
    question_id: str
    opening_id: str | None
    terminal_id: str | None
    outcome: QuestionOutcome
    task_ids: tuple[str, ...] = ()
    goal_id: str | None = None
    lead_session: str | None = None
    result: ResultChecks | None = None
    advice_coverage_complete: bool = False
    result_ref: TerminalResultRef | None = None
    recovery_offers: tuple[ObservedRecovery, ...] = ()
    locator: Literal["goal", "road", "task"] | None = None
    lead_vendor: str | None = None


@dataclass(frozen=True, slots=True)
class TerminalResultRef:
    """An existing owner's immutable result ID or seal, tied to the terminal answer."""

    kind: Literal["goal", "update", "review"]
    reference: str

    def __post_init__(self) -> None:
        """Keep the owner's exact reference within the mandatory envelope."""
        if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}", self.reference) is None:
            raise ValueError("observation.question_scope_invalid")


@dataclass(frozen=True, slots=True)
class ObservedRecovery:
    """An actual recovery offer and its attributed request, when the owner can attest both."""

    refusal_id: str
    operation: str
    selector: tuple[str, str] | None = None
    attempt_id: str | None = None


@dataclass(frozen=True, slots=True)
class ResultChecks:
    """The result owner's aggregate checks, already held at the terminal anchor."""

    published: bool | None = None
    report: bool | None = None
    cited: int | None = None
    uncited: int | None = None
    unresolved_citations: int | None = None


type Interval = tuple[float, float, str]


@dataclass(frozen=True, slots=True)
class CauseCall:
    """One observed call and the admitted cause it counts toward."""

    cause: str
    seconds: float
    evidence: Any


def exclusive_intervals(
    start: float, end: float, marks: Iterable[float], owner: Callable[[float], str]
) -> list[Interval]:
    """Lay successive, exclusive owner intervals across the closed span."""
    edges = sorted({start, end, *(mark for mark in marks if start < mark < end)})
    intervals: list[Interval] = []
    for a, b in pairwise(edges):
        who = owner((a + b) / 2)
        if intervals and intervals[-1][2] == who:
            intervals[-1] = (intervals[-1][0], b, who)
        else:
            intervals.append((a, b, who))
    return intervals


def cause_totals(
    calls: Iterable[CauseCall], labels: Iterable[str] = ()
) -> dict[str, dict[str, Any]]:
    """Count observed calls and seconds by their admitted cause."""
    grouped: dict[str, list[CauseCall]] = {label: [] for label in labels}
    for call in calls:
        grouped.setdefault(call.cause, []).append(call)
    return {
        label: {
            "observed_calls": len(rows),
            "observed_seconds": round(sum(row.seconds for row in rows)),
            "calls": [row.evidence for row in rows],
        }
        for label, rows in grouped.items()
        if rows
    }


def _bounded_rows(rows: Iterable[dict[str, Any]], limit: int, *, quantity: str) -> dict[str, Any]:
    ordered = sorted(rows, key=lambda row: (-(row[quantity] or 0), row["key"]))
    omitted = ordered[limit:]
    summary = {
        "rows": ordered[:limit],
        "omitted_count": len(omitted),
        "omitted_sum": round(sum(row[quantity] or 0 for row in omitted), 6),
    }
    if quantity == "count" and any("seconds" in row for row in ordered):
        summary["omitted_seconds"] = round(sum(row.get("seconds") or 0 for row in omitted), 6)
    return summary


def _encode(value: Mapping[str, Any]) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def bounded_digest(
    mandatory: dict[str, Any],
    sections: Sequence[tuple[str, Iterable[dict[str, Any]], int, str]],
) -> bytes:
    """Encode compact UTF-8 and trim optional rows while retaining their totals."""
    projected = {
        name: _bounded_rows(rows, limit, quantity=quantity)
        for name, rows, limit, quantity in sections
    }
    reference_fields = ("evidence", "attempt", "recovery_result")
    question = mandatory.get("question", {})
    anchors = {question.get("opening"), question.get("terminal")} - {None}
    kept = set(anchors)
    for group in projected.values():
        for row in group["rows"]:
            for field in reference_fields:
                ref = row.get(field)
                if ref is None or ref in kept:
                    continue
                if len(kept) < 32:
                    kept.add(ref)
                else:
                    row[field] = None
    digest = mandatory | projected
    encoded = _encode(digest)
    while len(encoded) > MAXIMUM_DIGEST_BYTES:
        available = [
            (name, quantity) for name, _, _, quantity in sections if projected[name]["rows"]
        ]
        if not available:
            raise ValueError("observation.question_digest_too_large")
        name, quantity = available[-1]
        group = projected[name]
        row = group["rows"].pop()
        group["omitted_count"] += 1
        group["omitted_sum"] = round(group["omitted_sum"] + (row[quantity] or 0), 6)
        if "omitted_seconds" in group:
            group["omitted_seconds"] = round(
                group["omitted_seconds"] + (row.get("seconds") or 0), 6
            )
        encoded = _encode(digest)
    return encoded


@dataclass(frozen=True, slots=True)
class LedgerFact:
    """A typed scalar projection of one kept event, without its text."""

    ordinal: int
    evidence: str
    kind: str
    phase: str | None
    at: int
    began: int | None
    subject: str | None
    fields: dict[str, Any]


@dataclass(frozen=True, slots=True)
class QuestionRows:
    """The anchored question window and the bounded facts inspected within it."""

    started: int
    ended: int
    epoch: str
    facts: tuple[LedgerFact, ...]
    truncated: bool
    input_bytes: int = 0
    opening_id: str | None = None
    terminal_id: str | None = None


def collect_question_rows(rows: Iterable[Sequence[Any]]) -> QuestionRows:
    """Hold at most the admitted number and bytes of typed rows from one cursor."""
    source = iter(rows)
    first = next(source, None)
    if first is None:
        raise ValueError("observation.question_scope_invalid")
    started, ended, epoch = first[:3]
    facts: list[LedgerFact] = []
    byte_count = 0
    truncated = False
    for row in chain((first,), source):
        if row[3] is None:
            continue
        body = row[3:11]
        size = len(_encode({"row": list(body)}))
        if len(facts) == MAXIMUM_QUESTION_ROWS or byte_count + size > MAXIMUM_QUESTION_INPUT_BYTES:
            truncated = True
            break
        byte_count += size
        ordinal, evidence, kind, phase, at, began, subject, fields = body
        facts.append(
            LedgerFact(ordinal, evidence, kind, phase, at, began, subject, json.loads(fields))
        )
    return QuestionRows(started, ended, epoch, tuple(facts), truncated, byte_count, *first[11:13])


def _symbol(value: object, default: str = "unclassified") -> str:
    if isinstance(value, str) and re.fullmatch(r"[A-Za-z][A-Za-z0-9_.-]{0,63}", value):
        return value
    return default


def _seconds(us: float) -> float:
    return round(us / 1_000_000, 6)


@dataclass(frozen=True, slots=True, order=True)
class TimedFact:
    """One measured work interval and the observation that times it."""

    start: int
    end: int
    priority: int
    label: str
    evidence: str


def _task_intervals(facts: Sequence[LedgerFact]) -> list[TimedFact]:
    """Pair the start and end recorded by Task Control within the held question."""
    stages: list[TimedFact] = []
    starts: dict[str, int] = {}
    for fact in facts:
        fields = fact.fields
        if fact.kind == telemetry.EVENT_TASK_TRANSITION and fact.subject:
            state = fields.get("task_state")
            if state == "RUNNING":
                starts[fact.subject] = fact.at
            elif state in (
                "SUCCEEDED",
                "CANCELLED",
                "BLOCKED",
                "DEFERRED",
                "RECOVERY_REQUIRED",
                "RELEASED",
            ):
                began = starts.pop(fact.subject, None)
                if began is not None and began < fact.at:
                    label = "task:" + _symbol(fields.get("task_kind"))
                    stages.append(TimedFact(began, fact.at, 0, label, fact.evidence))
    return stages


def _lead(fact: LedgerFact, scope: QuestionScope) -> bool:
    return scope.lead_session is not None and (
        fact.fields.get("session") == scope.lead_session
        and (scope.lead_vendor is None or fact.fields.get("vendor") == scope.lead_vendor)
    )


def _timed(
    facts: Sequence[LedgerFact], scope: QuestionScope
) -> tuple[list[TimedFact], list[TimedFact], list[dict[str, Any]]]:
    """Keep measured work, lead intervals and requests still in flight at the watermark."""
    stages = _task_intervals(facts)
    active: list[TimedFact] = []
    unfinished: dict[str, dict[str, Any]] = {}
    for fact in facts:
        fields = fact.fields
        lead = _lead(fact, scope)
        if fact.began is None:
            if fact.kind == telemetry.SPAN_PRODUCT_OPERATION and fields.get("unfinished"):
                key = "host:" + _symbol(fields.get("operation"))
                row = unfinished.setdefault(
                    key,
                    {
                        "key": key,
                        "seconds": None,
                        "state": "IN_FLIGHT",
                        "count": 0,
                        "evidence": fact.evidence,
                    },
                )
                row["count"] += 1
            continue
        if fact.kind == telemetry.SPAN_CLI_CALL:
            command = fields.get("command")
            if not isinstance(command, str) or not re.fullmatch(
                r"[a-z][a-z-]{0,32}( [a-z][a-z-]{0,32}){0,2}", command
            ):
                command = UNATTRIBUTED
            label = ("wait:" if command.endswith(" wait") else "cli:") + command
            span = TimedFact(fact.began, fact.at, 0, label, fact.evidence)
            if label.startswith("wait:"):
                stages.append(span)
            if fields.get("actor") == "agent" and lead:
                active.append(span)
        elif fact.kind == telemetry.SPAN_PRODUCT_OPERATION:
            operation = _symbol(fields.get("operation"))
            wait = operation.endswith("_WAIT") or operation.startswith("WAIT_")
            label = ("wait:" if wait else "host:") + operation
            span = TimedFact(fact.began, fact.at, 0, label, fact.evidence)
            stages.append(span)
            if fields.get("caller") in ("INSTALLED_AGENT", "EXTERNAL_AUTOMATION") and lead:
                active.append(span)
        elif (
            fact.kind == telemetry.EVENT_AGENT_ACTIVITY
            and fields.get("event_kind") == "NATIVE_AGENT_USAGE"
            and lead
        ):
            active.append(TimedFact(fact.began, fact.at, 1, "lead:model", fact.evidence))
    return stages, active, list(unfinished.values())


def _path(rows: QuestionRows, spans: Sequence[TimedFact]) -> list[dict[str, Any]]:
    ordered = sorted(spans)
    seen = iter(enumerate(ordered))
    upcoming = next(seen, None)
    active: list[tuple[int, int, int, int, str]] = []

    def winner(at: float) -> str:
        nonlocal upcoming
        while upcoming is not None and upcoming[1].start <= at:
            order, span = upcoming
            heappush(active, (span.priority, -span.start, order, span.end, span.evidence))
            upcoming = next(seen, None)
        while active and active[0][3] <= at:
            heappop(active)
        return active[0][4] if active else UNATTRIBUTED

    labels = {span.evidence: span.label for span in ordered}
    seconds: Counter[str] = Counter()
    evidence: dict[str, str] = {}
    marks = (mark for span in ordered for mark in (span.start, span.end))
    for start, end, ref in exclusive_intervals(rows.started, rows.ended, marks, winner):
        owner = labels.get(ref, UNATTRIBUTED)
        seconds[owner] += int(end - start)
        if ref in labels:
            evidence.setdefault(owner, ref)
    return [
        {"key": owner, "seconds": _seconds(us), "evidence": evidence.get(owner)}
        for owner, us in seconds.items()
    ]


def _target(fields: Mapping[str, Any]) -> tuple[str, str] | None:
    for name in ("task", "result", "goal", "road"):
        if isinstance(value := fields.get(name), str) and value:
            return name, value
    return None


def _recovery(
    refusal: LedgerFact,
    offered: ObservedRecovery | None,
    by_id: Mapping[str, LedgerFact],
    ended: Mapping[str, LedgerFact],
    *,
    complete: bool,
) -> tuple[str | None, str, str | None, str | None]:
    if offered is None:
        return None, "UNOBSERVED", None, None
    operation = _symbol(offered.operation, "")
    selector = offered.selector
    attempt = by_id.get(offered.attempt_id) if offered.attempt_id is not None else None
    if (
        operation
        and attempt is not None
        and attempt.kind == telemetry.SPAN_PRODUCT_OPERATION
        and attempt.phase == "started"
        and attempt.ordinal > refusal.ordinal
        and attempt.fields.get("operation") == operation
        and (selector is None or attempt.fields.get(selector[0]) == selector[1])
    ):
        result = ended.get(attempt.fields.get("span", ""))
        return operation, "TAKEN", attempt.evidence, result.evidence if result else None
    state = "NOT_TAKEN" if complete and offered.attempt_id is None else "UNOBSERVED"
    return operation or None, state, None, None


def _operations(
    scope: QuestionScope, facts: Sequence[LedgerFact], *, complete: bool
) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]], Counter[str], Counter[str]]:
    calls: list[CauseCall] = []
    refusals: dict[str, dict[str, Any]] = {}
    repeats: Counter[str] = Counter()
    actors: Counter[str] = Counter()
    frontier: dict[tuple[str, tuple[str, str]], str] = {}
    offered = {offer.refusal_id: offer for offer in scope.recovery_offers}
    by_id = {fact.evidence: fact for fact in facts} if offered else {}
    ended = {
        span: fact
        for fact in facts
        if offered
        and fact.kind == telemetry.SPAN_PRODUCT_OPERATION
        and fact.phase != "started"
        and isinstance(span := fact.fields.get("span"), str)
    }
    for fact in facts:
        if fact.kind != telemetry.SPAN_PRODUCT_OPERATION or fact.phase == "started":
            continue
        fields = fact.fields
        operation = _symbol(fields.get("operation"))
        actor = (
            "person"
            if fields.get("caller") == "HUMAN"
            else (
                "lead"
                if fields.get("caller") in ("INSTALLED_AGENT", "EXTERNAL_AUTOMATION")
                and _lead(fact, scope)
                else "specialist"
                if fields.get("role")
                else UNATTRIBUTED
            )
        )
        actors[actor] += 1
        cause = UNATTRIBUTED
        if str(fields.get("status")).startswith("REFUSED") or fact.phase == "failed":
            cause = "refusal"
            code = _symbol(fields.get("failure"), "unnamed")
            next_action = _symbol(fields.get("next_action"), "")
            next_operation, taken, attempt, recovery_result = _recovery(
                fact, offered.get(fact.evidence), by_id, ended, complete=complete
            )
            key = "|".join((code, next_action, next_operation or "", taken))
            group = refusals.setdefault(
                key,
                {
                    "key": key,
                    "count": 0,
                    "code": code,
                    "action": next_action or None,
                    "operation": next_operation or None,
                    "advice": taken,
                    "attempt": attempt,
                    "recovery_result": recovery_result,
                    "evidence": fact.evidence,
                },
            )
            group["count"] += 1
        elif (
            operation in ("STATUS", "REPORT", "GOAL_SHOW", "ROAD_SHOW")
            and (selector := _target(fields)) is not None
            and isinstance(marker := fields.get("frontier"), str)
            and isinstance(names := fields.get("fields"), list)
            and set(names) <= {"task_id", "result_hash", "goal_id"}
        ):
            key_pair = operation, selector
            cause = "read"
            if frontier.get(key_pair) == marker:
                repeats[operation] += 1
                cause = "unchanged_read"
            frontier[key_pair] = marker
        elif operation.endswith("_WAIT") or operation.startswith("WAIT_"):
            cause = "wait"
        elapsed = 0 if fact.began is None else max(0, fact.at - fact.began)
        calls.append(CauseCall(cause, elapsed / 1_000_000, fact.evidence))
    return cause_totals(calls), refusals, repeats, actors


_TOKEN_FIELDS = ("input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens")


def _usage(facts: Sequence[LedgerFact]) -> list[dict[str, Any]]:
    series: dict[tuple[str, ...], list[LedgerFact]] = {}
    for fact in facts:
        if fact.fields.get("event_kind") != "NATIVE_AGENT_USAGE":
            continue
        identity = tuple(
            _usage_reference(fact.fields.get(key))
            for key in ("vendor", "session", "native_agent", "model")
        )
        if all(identity):
            series.setdefault(identity, []).append(fact)
    readings = []
    for (vendor, session, agent, model), samples in series.items():
        deltas = {}
        for name in _TOKEN_FIELDS:
            counts = [count for item in samples if type(count := item.fields.get(name)) is int]
            if (
                len(counts) == len(samples) > 1
                and counts[0] >= 0
                and all(a <= b for a, b in pairwise(counts))
            ):
                deltas[name] = counts[-1] - counts[0]
        readings.append(
            {
                "key": "|".join((vendor, session, agent, model)),
                "vendor": vendor,
                "session": session,
                "agent": agent,
                "model": model,
                "samples": len(samples),
                "basis": "OBSERVED_DELTA" if deltas else "UNAVAILABLE",
                "evidence": samples[-1].evidence,
                **deltas,
            }
        )
    return readings


def _usage_reference(value: object) -> str:
    if isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:/-]{0,127}", value):
        return value
    return ""


def project_question(scope: QuestionScope, rows: QuestionRows) -> bytes:
    """Project a kept question without granting any authority to its evidence."""
    facts = rows.facts
    if not facts:
        if rows.truncated:
            raise ValueError("observation.question_trace_incomplete")
        raise ValueError("observation.question_trace_unavailable")
    coverage_complete = not rows.truncated and not any(
        fact.fields.get("in_text") for fact in rows.facts
    )
    stages, spans, unfinished = _timed(facts, scope)
    critical = _path(rows, spans)
    causes, refusals, repeats, actors = _operations(
        scope, facts, complete=coverage_complete and scope.advice_coverage_complete
    )
    work: Counter[str] = Counter()
    references: dict[str, str] = {}
    for span in stages:
        work[span.label] += max(0, min(rows.ended, span.end) - max(rows.started, span.start))
        references.setdefault(span.label, span.evidence)
    cause_rows = [
        {
            "key": name,
            "count": row["observed_calls"],
            "seconds": row["observed_seconds"],
            "evidence": row["calls"][0],
        }
        for name, row in causes.items()
    ]
    stage_rows = [
        {"key": name, "seconds": _seconds(total), "evidence": references[name]}
        for name, total in work.items()
    ]
    waits = [row for row in critical if row["key"].startswith("wait:")]
    usage = _usage(facts) if coverage_complete else []
    result = asdict(scope.result or ResultChecks())
    mandatory = {
        "version": DIGEST_VERSION,
        "question": {
            "kind": scope.kind,
            "id": scope.question_id,
            "outcome": scope.outcome,
            "opening": rows.opening_id or scope.opening_id,
            "terminal": rows.terminal_id or scope.terminal_id,
            "result_ref": asdict(scope.result_ref) if scope.result_ref is not None else None,
            "epoch": rows.epoch,
        },
        "coverage": {
            "scoped_facts": len(facts),
            "inspected_facts": len(rows.facts),
            "typed_input_bytes": rows.input_bytes,
            "limited": rows.truncated,
            "ledger_window_complete": coverage_complete,
            "unlinked_work": "UNOBSERVED",
            "result_finding_counts": result["cited"] is not None and result["uncited"] is not None,
            "advice_complete": coverage_complete and scope.advice_coverage_complete,
        },
        "wall_seconds": _seconds(rows.ended - rows.started),
        "wall_minutes": round((rows.ended - rows.started) / 60_000_000, 6),
        ("calls" if coverage_complete else "observed_calls"): {
            "host": sum(actors.values()),
            "cli": sum(
                row.kind == telemetry.SPAN_CLI_CALL and row.began is not None for row in facts
            ),
            **actors,
        },
        "usage": {
            "basis": "OBSERVED_DELTA"
            if any(row["basis"] == "OBSERVED_DELTA" for row in usage)
            else "UNAVAILABLE",
            "aggregation": "NOT_COMBINED",
        },
        "result": result
        | {"evidence": (rows.terminal_id or scope.terminal_id) if scope.result else None},
    }
    return bounded_digest(
        mandatory,
        (
            ("stages", chain(stage_rows, unfinished), 16, "seconds"),
            ("critical_path", critical, 16, "seconds"),
            ("causes" if coverage_complete else "observed_causes", cause_rows, 12, "count"),
            (
                "repeats" if coverage_complete else "observed_repeats",
                ({"key": name, "count": value} for name, value in repeats.items()),
                8,
                "count",
            ),
            ("refusals", refusals.values(), 8, "count"),
            ("waits", waits, 8, "seconds"),
            ("usage_series", usage, 8, "samples"),
        ),
    )
