"""A real use's report from its kept files: its minutes, stages, idle time, cost and defects.

A caller reads the sessions' usage and calls `report`, then `write`. Inputs, all kept by the
run:
- the lead session's transcript (Claude Code JSONL), and each role's usage readings: the lead's
  and its subagents';
- the Host's Tasks of the span, one per line: "start_utc_iso<TAB>release_utc_iso<TAB>kind", then
  "<TAB>task_id" when kept;
- the machine sampler's rows, the kept turn samples and the Host's memory-limit logs;
- the scenario's words, one file per scripted person turn, when given;
- the day's review, committee and goal transitions from the Host's committed log.

Writes report.json and README.md:
- the first missing transition or, once the committee's report or the Daily close is proved,
  minutes from the first person message to the report;
- each second of the span in one stage bucket (`split`), AlphaLattice's share (the Host
  works, the agent may too) and each side's idle minutes;
- the span laid on the lead's own thread (`critical_path`): what the lead waited on in each
  interval, each owner's seconds summing to the wall, and the three largest levers outside the
  lead's model calls with the work behind each;
- agent surface measures and calls by cause from the same thread, with estimated removals
  beside observed counts. From the checkout with PYTHONPATH=src, run the read-only command
  python -m devtools.evaluation.real_use_report --transcript FILE --tasks TASKS_TSV.
  Pass --workspace instead of --tasks when the original workspace holds the Task ledger.
- model calls, and tokens and cost by role and model at the named list prices (`PRICES`). A
  spawned subagent with no reading is counted as not kept, never estimated;
- defects: every stumble of the lead and its specialists with its step and whether that step can
  be forked (`stumbles`), each answer sent as the person's, stalls with their spans,
  interventions and observed Host exits and restarts;
- the machine's load, the Host tree's and processes' memory peaks, and the release comparison;
- the storage after the day, when given (agreement 1201-L-6): each pinned root's bytes and every
  file or relation held in two places, declared or undeclared, as the day's storage audit
  reads them.
"""

from __future__ import annotations

import argparse
import json
import os
import re
from bisect import bisect_right
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from itertools import chain
from pathlib import Path
from typing import Any

from alphalattice.kernel.files import DURABLE_REPLACE_DELAYS, replace_with_retry
from devtools.evaluation.critical_path import (
    WAITERS,
    Lead,
    _hms,
    _rollouts,
    _shell_text,
    _t,
    claude_lead,
    codex_lead,
    kept_children,
    kept_records,
    verb,
)
from devtools.evaluation.critical_path import lines as path_lines
from devtools.evaluation.critical_path import path as lead_path
from devtools.evaluation.fork_points import StepRefused, fork_point
from devtools.evaluation.host_resource import host_tree_members
from devtools.evaluation.journey_calls import journey_calls
from devtools.evaluation.journey_calls import lines as journey_call_lines
from devtools.evaluation.stumbles import Step, claude_steps, codex_steps, judge, relayed, stumbles

PRICES: dict[str, dict[str, float]] = {
    "claude-haiku-5-5": {
        "input": 0.10,
        "output": 0.50,
        "cache_read": 0.01,
        "cache_write": 0.125,
        "cache_write_1h": 0.20,
    },
    "claude-opus-5-5": {
        "input": 4.00,
        "output": 20.00,
        "cache_read": 0.20,
        "cache_write": 5.00,
        "cache_write_1h": 8.00,
    },
    "gpt-6-luna": {
        "input": 0.10,
        "output": 0.50,
        "cache_read": 0.01,
        "cache_write": 0.125,
        "cache_write_1h": 0.125,
    },
}
"""US dollars per million tokens, the Claude API's list prices (the claude-api skill's model
table, cached 2026-11-03). A cache write is priced by its recorded duration: the 5-minute TTL at
1.25x of input, the 1-hour TTL at 2x; Haiku 5.5's cache read is the 0.1x rule. A prompt over 100K
tokens is priced as written there for Haiku 5.5 (`LONG_PROMPT`). GPT-6 Luna is at OpenAI's API list
price (its pricing page as reviewed 2026-11-05), whose one cache write is the 30-minute one; a
prompt over 272K tokens is priced at its long-prompt rates."""
LONG_PROMPT = {
    "claude-haiku-5-5": (
        100_000,
        {
            "input": 0.50,
            "output": 2.50,
            "cache_read": 0.05,
            "cache_write": 0.625,
            "cache_write_1h": 1.00,
        },
    ),
    "gpt-6-luna": (
        272_000,
        {
            "input": 0.20,
            "output": 0.75,
            "cache_read": 0.02,
            "cache_write": 0.25,
            "cache_write_1h": 0.25,
        },
    ),
}
PRICE_SOURCE = (
    "Claude API list prices, claude-api model table cached 2026-11-03; GPT-6 Luna at OpenAI's"
    " API list price, its pricing page as reviewed 2026-11-05"
)


def _iso(seconds: float) -> str:
    return datetime.fromtimestamp(seconds, UTC).replace(tzinfo=None).isoformat() + "Z"


def _read(
    transcript: Path,
) -> tuple[list[dict[str, Any]], Lead, dict[str, list[dict[str, Any]]]]:
    """The transcript read once for its report, with a Codex rollout's kept children: the
    split's rows, the lead's own thread and the run's stumbles and relayed answers, a kept
    specialist's from its own records; nothing else builds the thread."""
    records = kept_records(transcript)
    if records[0].get("type") == "session_meta":  # a Codex rollout
        children = kept_children(transcript.parent, _threads(records))
        spans = {thread: (child.first, child.last) for thread, child in children.items()}
        rows = _ordered(codex_rows(records, spans))
        steps = [*codex_steps(records, "lead")]
        for child in children.values():
            steps += codex_steps(child.records, child.role)
        return rows, codex_lead(records, children), _calls(steps, rows, {})
    rows = _ordered(records)
    session = next((str(r["sessionId"]) for r in records if r.get("sessionId")), transcript.stem)
    steps, sessions = [*claude_steps(rows, "lead", session)], {session: records}
    for path, role in _claude_specialists(transcript.parent / session / "subagents"):
        sessions[path.stem] = kept_records(path)
        steps += claude_steps(_ordered(sessions[path.stem]), role, path.stem)
    durations = [
        record["duration_api_ms"]
        for record in records
        if record.get("type") == "result"
        and type(record.get("duration_api_ms")) is int
        and record["duration_api_ms"] >= 0
    ]
    boundaries = [
        record | {"timestamp": record["written_at"]}
        for record in records
        if record.get("type") == "result"
        and not record.get("timestamp")
        and isinstance(record.get("written_at"), str)
        and isinstance(record.get("result_index"), int)
    ]
    lead = claude_lead(
        _ordered([*rows, *boundaries]),
        api_seconds=durations[-1] / 1000 if durations else None,
        stream=bool(boundaries),
    )
    return rows, lead, _calls(steps, rows, sessions)


def _calls(
    steps: Iterable[Step],
    rows: list[dict[str, Any]],
    sessions: Mapping[str, list[dict[str, Any]]],
) -> dict[str, list[dict[str, Any]]]:
    """The run's one stumble list and its relayed answers. `call` and `row` say where a stumble
    is recorded; `fork` is the row Claude Code's step fork can start from, or its own refusal: it
    takes a lead session's steps only. A Codex step is forked by its `call` (`codex_step`), whose
    own rules this field does not read."""
    judged, people = judge(steps), _person(rows)
    found = stumbles(judged, people)
    for row in found:
        try:
            fork_point(sessions.get(row["session"], []), row["session"], row["row"])
            row["fork"] = {"at": row["row"]}
        except StepRefused as error:
            row["fork"] = {"refused": str(error).partition(":")[0]}
    return {"refusals": found, "relayed": relayed(judged, people)}


def _claude_specialists(folder: Path) -> list[tuple[Path, str]]:
    """The subagent transcripts Claude Code keeps beside its lead's, each with its type."""
    try:
        kept = sorted(folder.iterdir())
    except FileNotFoundError:  # the lead started none
        return []
    found = []
    for path in (p for p in kept if p.match("agent-*.jsonl")):
        about = path.with_suffix(".meta.json")
        kind = kept_records(about)[0].get("agentType") if about.is_file() else None
        found.append((path, str(kind or "subagent")))
    return found


def _ordered(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted((r for r in rows if r.get("timestamp")), key=lambda r: r["timestamp"])


def _stamp(milliseconds: int) -> str:
    moment = datetime.fromtimestamp(milliseconds / 1000, UTC)
    return moment.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _text(content: Any) -> str:
    """The text of a Codex item's content parts."""
    parts = content if isinstance(content, list) else []
    return "".join(str(p.get("text", "")) for p in parts if isinstance(p, dict))


def _threads(rows: list[dict[str, Any]]) -> list[str]:
    """The child threads a Codex rollout's `SubAgentActivity` items name, in order."""
    found = [
        str(item["agent_thread_id"])
        for r in rows
        if r.get("type") == "event_msg"
        and (payload := r.get("payload") or {}).get("type") == "item_completed"
        and (item := payload.get("item") or {}).get("type") == "SubAgentActivity"
        and item.get("agent_thread_id")
    ]
    return list(dict.fromkeys(found))


def codex_rows(
    records: list[dict[str, Any]], spans: dict[str, tuple[str, str]] | None = None
) -> list[dict[str, Any]]:
    """A Codex rollout as the rows `split` reads, in Claude Code's shapes:
    - a person message where a turn the person started (its trigger not the Host's `queue`) gives
      its first `UserMessage`;
    - each model response, from the record before it to its first `token_usage_record`, once per
      `response_id` (a later count of it moves no time);
    - each `CommandExecution` a `Shell` call over its own start and end, its output its result;
    - the end of a turn the person started at its own `task_complete`, with its last message to
      the person, as a `turn-end` row (an assistant row would continue the response before it);
      a Host wake's turn ends nothing, its responses and commands still counted;
    - each child thread a background subagent over its own rollout's span (`spans`), or from its
      first to its last `SubAgentActivity` where its rollout is not kept;
    - the session's end at its last record, so a wake after the person's last turn is measured."""
    rows: list[dict[str, Any]] = []
    asked, person, boundary = False, False, None
    responses: set[str] = set()
    activity: dict[str, list[str]] = {}
    for r in records:
        at, payload = r.get("timestamp"), r.get("payload") or {}
        kind = (r.get("type"), payload.get("type") if isinstance(payload, dict) else None)
        if kind == ("event_msg", "task_started"):
            asked = (payload.get("turn_attribution") or {}).get("turn_trigger") != "queue"
            person, boundary = asked, at
        elif kind == ("event_msg", "item_completed"):
            item = payload.get("item") or {}
            if item.get("type") == "UserMessage" and asked:
                rows.append(
                    {"type": "queue-operation", "operation": "enqueue", "timestamp": boundary}
                    | {"content": _text(item.get("content"))}
                )
                asked = False
            elif item.get("type") == "CommandExecution":
                start, end = _stamp(payload["started_at_ms"]), _stamp(payload["completed_at_ms"])
                call = {"type": "tool_use", "id": item["id"], "name": "Shell"}
                call["input"] = {"command": _shell_text(item.get("command"))}
                result = {"type": "tool_result", "tool_use_id": item["id"]}
                result |= {"content": str(item.get("aggregated_output") or "")}
                result["is_error"] = item.get("exit_code") not in (0, None)
                rows.append(
                    {"type": "assistant", "timestamp": start, "message": {"content": [call]}}
                )
                rows.append({"type": "user", "timestamp": end, "message": {"content": [result]}})
                boundary = end
            elif item.get("type") == "SubAgentActivity" and item.get("agent_thread_id"):
                activity.setdefault(str(item["agent_thread_id"]), []).append(at)
        elif kind == ("token_usage_record", None):
            if str(payload.get("response_id")) in responses:  # a later count: no new call
                continue
            responses.add(str(payload.get("response_id")))
            rows.append({"type": "api-request", "timestamp": boundary or at})
            rows.append({"type": "assistant", "timestamp": at, "message": {"content": []}})
            boundary = at
        elif kind == ("event_msg", "task_complete") and person:
            said = {"type": "text", "text": str(payload.get("last_agent_message") or "")}
            message = {"stop_reason": "end_turn", "content": [said]}
            rows.append({"type": "turn-end", "timestamp": at, "message": message})
    for thread in dict.fromkeys([*activity, *(spans or {})]):
        first, last = (spans or {}).get(thread) or (min(activity[thread]), max(activity[thread]))
        tid = thread.replace("-", "")
        spawn = {"type": "tool_use", "id": f"spawn-{tid}", "name": "Agent"}
        spawn["input"] = {"run_in_background": True}
        took = {"type": "tool_result", "tool_use_id": f"spawn-{tid}", "content": f"agentId: {tid}"}
        rows.append({"type": "assistant", "timestamp": first, "message": {"content": [spawn]}})
        rows.append({"type": "user", "timestamp": first, "message": {"content": [took]}})
        ended = f"<task-notification><task-id>{tid}</task-id></task-notification>"
        rows.append({"type": "user", "timestamp": last, "content": ended})
    stamps = [r["timestamp"] for r in records if r.get("timestamp")]
    return [*rows, {"type": "session-end", "timestamp": max(stamps)}] if stamps else rows


def _person(rows: list[dict[str, Any]]) -> list[tuple[float, str]]:
    """Each person message: when it was queued, and its words."""
    return [
        (_t(r["timestamp"]), str(r.get("content", "")))
        for r in rows
        if r.get("type") == "queue-operation"
        and r.get("operation") == "enqueue"
        and "<task-" not in str(r.get("content", ""))
    ]


def split(
    rows: list[dict[str, Any]], tasks: Sequence[tuple[Any, ...]], end: float
) -> dict[str, Any]:
    """Each second from the first person message to `end` in exactly one bucket, by precedence:
    task:<kind> (a Host Task runs; the overlap with agent work is counted apart), cli:<verb> (a
    product command in flight, no Task, waiters excluded), agent:model, agent:tool <name>,
    subagents, wait (inside a turn, nobody works), person (between turns)."""
    person = [at for at, _ in _person(rows)]
    start = person[0]
    model: list[tuple[float, float]] = []
    fg_product: list[tuple[float, float, str]] = []
    fg_other: list[tuple[float, float, str]] = []
    subagent: list[tuple[float, float, str]] = []
    background_product: list[tuple[float, float, str]] = []
    uses: dict[str, tuple[float, str, str, bool]] = {}
    bg_ids: dict[str, tuple[float, str, bool]] = {}
    req_start = None
    turn_ends: list[float] = []
    spawned = 0
    for r in rows:
        ts = _t(r["timestamp"])
        typ = r.get("type")
        if typ == "api-request":
            req_start = ts
            continue
        if typ == "turn-end":  # a Codex turn's own end, apart from any model call
            turn_ends.append(ts)
            continue
        msg = r.get("message") or {}
        content = msg.get("content") if isinstance(msg.get("content"), list) else []
        if typ == "assistant":
            if req_start is not None:
                model.append((req_start, ts))
                req_start = None
            elif model:
                model[-1] = (model[-1][0], ts)
            if msg.get("stop_reason") == "end_turn":
                turn_ends.append(ts)
            for part in content:
                if part.get("type") == "tool_use":
                    inp = part.get("input") or {}
                    name = part.get("name")
                    cmd = inp.get("command", "") if isinstance(inp, dict) else ""
                    bg = bool(inp.get("run_in_background")) if isinstance(inp, dict) else False
                    uses[part["id"]] = (ts, name, cmd, bg)
                    if name in ("Agent", "Task"):
                        spawned += 1
        elif typ == "user":
            for part in content:
                if part.get("type") == "tool_result" and part.get("tool_use_id") in uses:
                    started, name, cmd, bg = uses.pop(part["tool_use_id"])
                    text = (
                        part.get("content")
                        if isinstance(part.get("content"), str)
                        else json.dumps(part.get("content"))
                    )
                    label = verb(cmd) if name in ("Bash", "PowerShell", "Shell") else None
                    prod = bool(label) and label not in WAITERS
                    label = label or name
                    m = re.search(r"(?:background with ID|agentId): (\w+)", text or "")
                    if bg or (name in ("Agent", "Task") and "async" in (text or "").lower()):
                        if m:
                            bg_ids[m.group(1)] = (started, label, prod)
                        continue
                    (fg_product if prod else fg_other).append((started, ts, label))
        raw = json.dumps(r)
        if "task-notification" in raw:
            for tid in re.findall(r"<task-id>(\w+)</task-id>", raw):
                if tid in bg_ids:
                    s, label, prod = bg_ids.pop(tid)
                    (background_product if prod else subagent).append((s, ts, label))

    def covering(intervals, x):
        return next(
            (iv[2] if len(iv) > 2 else True for iv in intervals if iv[0] <= x < iv[1]), None
        )

    bounds = [*person, float("inf")]
    turns = []
    for i, p in enumerate(person):
        ends = [e for e in turn_ends if p < e < bounds[i + 1]]
        turns.append((p, max(ends) if ends else bounds[i + 1]))
    buckets: dict[str, int] = {}
    overlap: dict[str, int] = {}
    waits: list[float] = []
    quad = {"host_and_agent": 0, "host_only": 0, "agent_only": 0, "neither": 0}
    x = start
    while x < end:
        running = [task[2] for task in tasks if task[0] <= x < task[1]]  # (start, end, kind, ...)
        lead = covering(model, x) or covering(fg_other, x)
        in_turn = covering(turns, x)
        if running:
            key = "task:" + running[0]
            busy = lead or covering(subagent, x)
            overlap[key] = overlap.get(key, 0) + (1 if busy else 0)
        elif covering(fg_product, x) or covering(background_product, x):
            key = "cli:" + str(covering(fg_product, x) or covering(background_product, x))
        elif covering(model, x):
            key = "agent:model"
        elif lead:
            key = "agent:tool " + str(covering(fg_other, x))
        elif covering(subagent, x):
            key = "subagents"
        elif in_turn:
            key = "wait"
            waits.append(x)
        else:
            key = "person"
        host = bool(running) or bool(covering(fg_product, x) or covering(background_product, x))
        agent = bool(lead) or bool(covering(subagent, x))
        quad[
            ("host_and_agent" if agent else "host_only")
            if host
            else ("agent_only" if agent else "neither")
        ] += 1
        buckets[key] = buckets.get(key, 0) + 1
        x += 1
    stalls, run = [], None
    for w in waits:
        if run and w == run[1] + 1:
            run[1] = w
        else:
            if run:
                stalls.append(run)
            run = [w, w]
    if run:
        stalls.append(run)
    return {
        "start": _iso(start),
        "end": _iso(end),
        "wall_s": round(end - start),
        "turns": [[_iso(a), _iso(min(b, end))] for a, b in turns],
        "buckets_s": dict(sorted(buckets.items(), key=lambda kv: -kv[1])),
        "task_seconds_with_agent_busy": overlap,
        "host_agent_quadrants_s": quad,
        "model_calls": len(model),
        "model_s_total": round(sum(b - a for a, b in model if a < end)),
        "subagent_s_total": round(sum(min(b, end) - a for a, b, _ in subagent if a < end)),
        "foreground_product_s": round(sum(min(b, end) - a for a, b, _ in fg_product if a < end)),
        "background_unmatched": len(bg_ids),
        "stalls": [[_hms(a), round(b - a + 1)] for a, b in stalls if b - a + 1 >= 15],
        "subagents_spawned": spawned,
    }


def _price(model: str, response: Any) -> float | None:
    rates = PRICES.get(model)
    if rates is None:
        return None
    prompt = response.input_tokens + response.cache_read_tokens + response.cache_write_tokens
    if model in LONG_PROMPT and prompt > LONG_PROMPT[model][0]:
        rates = LONG_PROMPT[model][1]
    hour = min(getattr(response, "cache_write_1h_tokens", 0), response.cache_write_tokens)
    return (
        response.input_tokens * rates["input"]
        + response.output_tokens * rates["output"]
        + response.cache_read_tokens * rates["cache_read"]
        + (response.cache_write_tokens - hour) * rates["cache_write"]
        + hour * rates["cache_write_1h"]
    ) / 1_000_000


def child_rollouts(transcript: Path) -> list[tuple[Path, str]] | None:
    """A Codex lead rollout's child threads kept beside it, each with the role its spawn names;
    None when `transcript` is not a Codex rollout."""
    rows = [json.loads(line) for line in transcript.open(encoding="utf-8") if line.strip()]
    if not rows or rows[0].get("type") != "session_meta":
        return None
    children = []
    for thread in _threads(rows):
        for path in _rollouts(transcript.parent, thread)[:1]:
            with path.open(encoding="utf-8") as stream:
                source = (json.loads(stream.readline()).get("payload") or {}).get("source") or {}
            spawn = (source.get("subagent") or {}).get("thread_spawn") or {}
            children.append((path, str(spawn.get("agent_role") or "subagent")))
    return children


def session_of(transcript: Path) -> str | None:
    """The lead session's id, from its transcript's first record that names one: its metadata
    alone, read up to that record; the lead's timeline is built once, by `report`."""
    with transcript.open(encoding="utf-8") as stream:
        for line in stream:
            if line.strip() and (session := json.loads(line).get("sessionId")):
                return str(session)
    return None


def cost(readings: Sequence[tuple[str, Any]], start: float, end: float) -> dict[str, Any]:
    """Tokens and dollars by role and model inside the span, from each role's usage reading (its
    `responses` and `incomplete` count). Unpriced models are named, never estimated."""
    roles: dict[str, dict[str, Any]] = {}
    unpriced: set[str] = set()
    incomplete = 0
    for role, usage in readings:
        incomplete += usage.incomplete
        for response in usage.responses:
            if response.at is not None and not start <= _t(response.at) <= end:
                continue
            row = roles.setdefault(role, {}).setdefault(
                response.model,
                {
                    "responses": 0,
                    "input_tokens": 0,
                    "cache_read_tokens": 0,
                    "cache_write_tokens": 0,
                    "output_tokens": 0,
                    "usd": 0.0,
                },
            )
            row["responses"] += 1
            for key in ("input_tokens", "cache_read_tokens", "cache_write_tokens", "output_tokens"):
                row[key] += getattr(response, key)
            dollars = _price(response.model, response)
            if dollars is None:
                unpriced.add(response.model)
            else:
                row["usd"] += dollars
    for models in roles.values():
        for row in models.values():
            row["usd"] = round(row["usd"], 4)
    return {
        "prices_usd_per_mtok": PRICES,
        "price_source": PRICE_SOURCE,
        "by_role": roles,
        "usd_total": round(sum(r["usd"] for m in roles.values() for r in m.values()), 4),
        "subagent_transcripts": max(0, len(readings) - 1),
        "unpriced_models": sorted(unpriced),
        "incomplete_usage_records": incomplete,
    }


def load(rows: list[dict[str, Any]], start: float, end: float) -> dict[str, Any] | None:
    """The machine over the span, from the sampler's local times of day."""
    a = datetime.fromtimestamp(start).strftime("%H:%M:%S")
    b = datetime.fromtimestamp(end).strftime("%H:%M:%S")
    inside = [
        r
        for r in rows
        if r.get("cpu") is not None
        and (a <= r["t"] <= b if a <= b else (r["t"] >= a or r["t"] <= b))
    ]
    if not inside:
        return None
    return {
        "samples": len(inside),
        "cpu_mean_pct": round(sum(r["cpu"] for r in inside) / len(inside), 1),
        "cpu_peak_pct": max(r["cpu"] for r in inside),
        "idle_processors_mean": round(
            sum(r.get("idle_processors", 0) for r in inside) / len(inside), 1
        ),
        "memory_used_peak_gb": max(r.get("mem_used_gb", 0) for r in inside),
        "processors": max((r["processors"] for r in inside if "processors" in r), default=None),
        "granted_processors": min(
            (r["granted_processors"] for r in inside if r.get("granted_processors")), default=None
        ),
        "journey_rss_peak_mb": max(r.get("sum_rss_mb", 0) for r in inside),
    }


_REVIEW_SUBJECT = ("update_task_id", "update_publication_hash", "review_publication_hash")


def journey_completion(
    rows: Sequence[dict[str, Any]] | None, start: float, stop: float, *, daily: bool
) -> tuple[str | None, float | None, tuple[str, ...] | None]:
    """Read a dated review and its own terminal transition in ledger order; a day whose journey
    no one log holds (None) is incomplete by that, not by a review it could not read."""
    if rows is None:
        return "one journey ledger admitted", None, None
    published: dict[tuple[str, str], tuple[str, ...]] = {}
    convened: set[tuple[str, str, str]] = set()
    reviewed_goals: dict[tuple[str, str], tuple[str, ...]] = {}
    reviews: set[str] = set()  # the review Task's publications
    roads: set[str] = set()  # the publications a road's end names
    for row in rows:
        at = _t(row["at"])
        if not start <= at <= stop:
            continue
        workspace, operation, status = row["workspace"], row["operation"], row["status"]
        subject = row["subject"]
        selection = tuple(subject.get(key, "") for key in _REVIEW_SUBJECT)
        if operation == "task.transition":
            reviews.add(selection[2])
            continue
        if operation == "road.ended":
            roads.add(selection[2])
        goal = subject.get("goal_id")
        if not goal:
            continue
        key = workspace, goal
        if (operation, status) == ("road.ended", "REVIEW_PUBLISHED") and all(selection):
            published[key] = selection
        elif key not in published:
            continue
        elif (operation, status) == ("ROAD_RUN", "ENDED"):
            reviewed_goals[key] = published[key]
        elif reviewed_goals.get(key) != published[key]:
            continue
        elif daily and (operation, status) == ("GOAL_SUBMIT", "COMPLETE"):
            return None, at, published[key]
        elif (operation, status) == ("COMMITTEE_OPEN", "COMMITTEE_OPEN"):
            if selection[0] == published[key][0]:
                convened.add((workspace, goal, selection[0]))
        elif (
            not daily
            and (operation, status) == ("EXPERIMENT_DELIVERY_EXPORT", "RESEARCH_DELIVERY_EXPORTED")
            and (workspace, goal, selection[0]) in convened
            and selection == published[key]
            and subject.get("export_hash")
            and row.get("closed_committee") is True
        ):
            return None, at, selection
    if not published:
        if reviews - roads:
            return "review published outside a road", None, None
        return "dated Evidence and CRO review published", None, None
    if not reviewed_goals:
        return "dated review completion read", None, None
    if daily:
        return "Daily goal closed", None, None
    if not convened:
        return "committee convened", None, None
    return "committee report delivered", None, None


def host_changes(
    samples: list[dict[str, Any]], start: float, stop: float
) -> list[dict[str, Any]] | None:
    """Name a lost Host instance and whether a successor was observed during the journey."""
    observed = [
        row
        for row in samples
        if row.get("host_instances") is not None
        and row.get("at")
        and start <= _t(row["at"]) <= stop
    ]
    if not observed:
        return None
    previous = set()
    changes: list[dict[str, Any]] = []
    for row in observed:
        current = {tuple(instance) for instance in row["host_instances"]}
        for instance in sorted(previous - current):
            changes.append({"event": "Host exit", "at": row["at"], "previous": instance})
        if (
            current
            and current.isdisjoint(previous)
            and changes
            and changes[-1]["event"] == "Host exit"
        ):
            changes[-1].update(event="Host restart", successor=min(current))
        previous = current
    return changes


_MEMORY_LIMIT = re.compile(
    r"^spawn\.tree_memory_limit: kind=(\S+) budget_bytes=(\d+) peak_bytes=(\d+) mode=enforce$"
)
_LAST_RELEASE_RESIDENT = {"release": "0.2.12", "journey_rss_peak_mb": 5033}
"""The 0.2.12 first-use baseline measured whole-journey resident memory in MiB."""


def _memory_inputs(stage: Path) -> tuple[list[Path], list[Path]]:
    """The day's turns and the run's Host logs, including a Host launched on an earlier day."""
    real_use = stage.parent
    shared = real_use.parent / "journey" / "leg" / "child-temp"
    with os.scandir(real_use) as entries:
        days = sorted(Path(entry.path) for entry in entries if entry.is_dir(follow_symlinks=False))
    turns = [
        path
        for path in sorted(stage.iterdir())
        if path.name.startswith("turn-") and path.name.endswith("-memory.json")
    ]
    return turns, [real_use / "child-temp", shared, *(day / "child-temp" for day in days)]


def _host_log_paths(folder: Path) -> list[Path] | None:
    """An absent runner folder kept no logs. Any other failure to enumerate it is a refusal."""
    if folder.resolve() != folder.absolute():
        raise ValueError(f"real_use_report.host_logs_aliased: {folder}")
    try:
        paths = sorted(folder.iterdir())
    except FileNotFoundError:
        return None
    return [p for p in paths if p.name.startswith("alphalattice-host-") and p.suffix == ".log"]


def _memory_kills(
    folders: Sequence[Path], start: float, stop: float
) -> list[dict[str, Any]] | None:
    kept = [paths for folder in folders if (paths := _host_log_paths(folder)) is not None]
    if not kept:
        return None
    kills = []
    for path in chain.from_iterable(kept):
        if path.resolve() != path.absolute():
            raise ValueError(f"real_use_report.host_logs_aliased: {path}")
        # The Host prints no time on the limit line. Its stopped log's write time
        # places the event in the day, with that basis recorded beside the receipt.
        ended = path.stat().st_mtime
        if not start <= ended <= stop:
            continue
        with path.open(encoding="utf-8", errors="replace") as log:
            for line in log:
                if match := _MEMORY_LIMIT.fullmatch(line.strip()):
                    kind, budget, peak = match.groups()
                    kills.append(
                        {
                            "failure_code": "spawn.tree_memory_limit",
                            "kind": kind,
                            "peak_bytes": int(peak),
                            "budget_bytes": int(budget),
                            "at": _iso(ended),
                            "time_basis": "log_mtime",
                            "log": path.name,
                        }
                    )
    return sorted(kills, key=lambda row: row["at"])


def _legacy_host_rows(
    samples: Sequence[dict[str, Any]], paths: Sequence[Path], start: float, stop: float
) -> Iterable[tuple[str, list[dict[str, Any]]]]:
    """Recover old turn snapshots only where machine samples bracket the same Host identities."""
    anchors = sorted(
        (_t(row["at"]), {tuple(pair) for pair in row["host_instances"]})
        for row in samples
        if row.get("at") and row.get("host_instances") is not None
    )
    ticks = [at for at, _ in anchors]
    for path in paths:
        for row in json.loads(path.read_bytes()):
            stamp = row["at"]
            at = _t(stamp)
            if not start <= at <= stop:
                continue
            kept = row["processes"]
            if row.get("host_tree_observed") and row.get("host_tree_complete"):
                yield stamp, [p for p in kept if p["pid"] in row["host_tree_members"]]
                continue
            index = bisect_right(ticks, at)
            if not 0 < index < len(anchors):
                continue
            roots = dict(anchors[index - 1][1] & anchors[index][1])
            if not roots or not roots.keys() <= {p["pid"] for p in kept}:
                continue
            members = host_tree_members(kept, roots)
            yield (
                stamp,
                [
                    {
                        **p,
                        "birth": roots.get(p["pid"]),
                        "kind": "host" if p["pid"] in roots else p.get("kind") or "child",
                    }
                    for p in kept
                    if p["pid"] in members
                ],
            )


def _peak(previous: int | None, value: int | None) -> int | None:
    return previous if value is None else value if previous is None else max(previous, value)


def _bytes(value: Any) -> int | None:
    return value if type(value) is int and value >= 0 else None


def _resident_comparison(
    release: Mapping[str, Any] | None,
    host_resident: int | None,
    journey_resident: int | None,
) -> dict[str, Any] | None:
    if release is None:
        return None
    old_tree = _bytes(release.get("host_tree_peak_resident_bytes"))
    prior, current, metric = (
        (old_tree, host_resident, "host_tree_resident")
        if old_tree is not None
        else (
            _bytes(release.get("journey_rss_peak_mb")),
            journey_resident,
            "journey_rss",
        )
    )
    if metric == "journey_rss":
        prior = None if prior is None else prior * 2**20
        current = None if current is None else current * 2**20
    return {
        "release": release["release"],
        "metric": metric,
        "previous_bytes": prior,
        "current_bytes": current,
        "delta_bytes": None if prior is None or current is None else current - prior,
    }


def _host_memory(
    samples: list[dict[str, Any]],
    process_samples: Sequence[Path],
    host_logs: Sequence[Path],
    release_resident: Mapping[str, Any] | None,
    load_row: Mapping[str, Any] | None,
    start: float,
    stop: float,
) -> dict[str, Any]:
    """Peak each process separately and compare only paired tree readings."""
    current_rows = [
        (row["at"], row["host_processes"])
        for row in samples
        if row.get("host_processes") and start <= _t(row["at"]) <= stop
    ]
    rows = current_rows or _legacy_host_rows(samples, process_samples, start, stop)
    processes: dict[tuple[int, float | None], dict[str, Any]] = {}
    commit_peak = resident_peak = resident_at_commit_peak = commit_peak_at = None
    for stamp, tree in rows:
        if not tree:
            continue
        resident = [_bytes(p.get("rss")) for p in tree]
        commit = [_bytes(p.get("private")) for p in tree]
        for p, rss, private in zip(tree, resident, commit, strict=True):
            key = p["pid"], p.get("birth")
            row = processes.setdefault(
                key,
                {
                    "pid": key[0],
                    "birth": key[1],
                    "parent": p.get("parent"),
                    "kind": p.get("kind") or "child",
                    "peak_resident_bytes": None,
                    "peak_private_commit_bytes": None,
                },
            )
            row["peak_resident_bytes"] = _peak(row["peak_resident_bytes"], rss)
            row["peak_private_commit_bytes"] = _peak(row["peak_private_commit_bytes"], private)
        rss_total = None if None in resident else sum(v for v in resident if v is not None)
        resident_peak = _peak(resident_peak, rss_total)
        if None not in commit:
            total = sum(v for v in commit if v is not None)
            if commit_peak is None or total > commit_peak:
                commit_peak, resident_at_commit_peak, commit_peak_at = total, rss_total, stamp
    return {
        "source": ("sampler" if current_rows else "kept_turn_samples") if processes else None,
        "unmeasured_samples": [
            {"at": row["at"], "reason": row["host_memory_unmeasured"]}
            for row in samples
            if row.get("host_memory_unmeasured") and start <= _t(row["at"]) <= stop
        ],
        "peak_private_commit_bytes": commit_peak,
        "peak_resident_bytes": resident_peak,
        "commit_peak_at": commit_peak_at,
        "resident_at_commit_peak_bytes": resident_at_commit_peak,
        "commit_to_resident_at_commit_peak": (
            None
            if commit_peak is None or not resident_at_commit_peak
            else round(commit_peak / resident_at_commit_peak, 3)
        ),
        "processes": sorted(processes.values(), key=lambda row: (row["pid"], row["birth"] or 0)),
        "kills": _memory_kills(host_logs, start, stop),
        "last_release_resident": _resident_comparison(
            release_resident,
            resident_peak,
            None if load_row is None else load_row["journey_rss_peak_mb"],
        ),
    }


@dataclass(frozen=True)
class SeededReview:
    """The paid leg's start and the exact publication read before grading."""

    started_at: str
    published_at: str | None
    selection: dict[str, str] | None
    graded: bool

    def outcome(self, stop: float) -> dict[str, Any]:
        started = _t(self.started_at)
        published = _t(self.published_at) if self.published_at else None
        missing, minutes, completed = None, None, None
        if (
            published is None
            or not self.selection
            or not all(self.selection.get(field) for field in _REVIEW_SUBJECT)
            or not started <= published <= stop
        ):
            missing = "seeded review publication proved within the leg"
        elif not self.graded:
            missing = "seeded review graded"
        else:
            completed = self.selection
            minutes = round((published - started) / 60, 1)
        return {
            "journey_status": "INCOMPLETE" if missing else "COMPLETE",
            "first_missing_transition": missing,
            "completed_review": completed,
            "minutes_to_report": minutes,
        }


def task_lines(spaces: Iterable[Path], start: str, end: str) -> list[str]:
    """Each Host Task started in [start, end), as the report reads it: started, released, kind
    and id, tab-separated. A Task runs from its last start to its release, or to `end` when not
    yet released; a Task started again (its Host restarted) keeps a line for each earlier start
    that ends where it began, since no record observes when that attempt stopped."""
    lines = []
    for space in spaces:
        execution = space / "runtime" / "execution"
        released = {}
        memory = execution / "memory.jsonl"
        for line in memory.open(encoding="utf-8") if memory.is_file() else ():
            if line.strip():
                row = json.loads(line)
                released[row["task_id"]] = row["at"]
        starts: dict[str, list[dict[str, Any]]] = {}
        for line in (execution / "tasks.jsonl").open(encoding="utf-8"):
            if line.strip():
                task = json.loads(line)
                if start <= task["started_at"] < end:
                    starts.setdefault(task["task_id"], []).append(task)
        for task_id, began in starts.items():
            began.sort(key=lambda task: task["started_at"])
            for task in began:
                last = task is began[-1]
                release = released.get(task_id, end) if last else task["started_at"]
                lines.append(f"{task['started_at']}\t{release}\t{task['task_kind']}\t{task_id}")
    return sorted(lines)


def _task_lines(lines: Iterable[str]) -> list[tuple[float, float, str, str | None]]:
    spans = []
    for line in lines:
        if line.strip():
            a, b, kind, *task = line.rstrip("\n").split("\t")
            spans.append((_t(a), _t(b), kind, task[0] if task else None))
    return spans


def _task_rows(tasks: Path | None) -> list[tuple[float, float, str, str | None]]:
    if tasks is None:
        return []
    try:
        with tasks.open(encoding="utf-8") as stream:
            return _task_lines(stream)
    except (OSError, ValueError) as error:
        raise ValueError(f"real_use_report.ledger_unreadable: {tasks}: {error}") from error


def observe_run(
    transcript: Path | None,
    *,
    tasks: Path | None = None,
    workspace: Path | None = None,
    host: str | None = None,
) -> dict[str, Any]:
    """Project the retained transcript and Task ledger without writing into the run."""
    if transcript is None:
        return {"unmeasured": f"{host or 'Host'} has no kept transcript."}
    rows, lead, calls = _read(transcript)
    if host is not None and host != lead.host:
        raise ValueError(
            f"real_use_report.host_mismatch: {transcript} is {lead.host}, expected {host}"
        )
    if workspace is None:
        return journey_calls(lead, _task_rows(tasks), calls["refusals"])
    try:
        if not rows:
            raise ValueError("the transcript has no timestamped rows")
        spans = _task_lines(task_lines((workspace,), rows[0]["timestamp"], rows[-1]["timestamp"]))
    except (OSError, ValueError) as error:
        raise ValueError(f"real_use_report.ledger_unreadable: {workspace}: {error}") from error
    return journey_calls(lead, spans, calls["refusals"])


def report(
    *,
    transcript: Path | None,
    tasks: Path | None,
    report_turn: int,
    end: str | None = None,
    samples: Path | None = None,
    words: Path | None = None,
    readings: Sequence[tuple[str, Any]] = (),
    storage: dict[str, Any] | None = None,
    records: Sequence[dict[str, Any]] | None = (),
    daily: bool = False,
    process_samples: Sequence[Path] | None = None,
    host_logs: Path | None = None,
    release_resident: Mapping[str, Any] | None = None,
    seeded: SeededReview | None = None,
) -> dict[str, Any]:
    """The real use's report.json from its kept files and each role's usage reading, the lead's
    first; `storage`, the day's storage audit, is carried as read, or None when not audited."""
    if transcript is None:
        if seeded is None or end is None:
            raise ValueError("the lead session transcript is required")
        stop = _t(end)
        return seeded.outcome(stop) | {
            "usage_unmeasured": "The lead transcript was not retained in this leg",
            "agent_observations": {
                "unmeasured": "The lead transcript was not retained in this leg."
            },
            "cost": cost((), _t(seeded.started_at), stop)
            | {"usd_total": None, "subagents_spawned": None, "incomplete_usage_records": 1},
        }
    rows, lead, calls = _read(transcript)
    task_rows = _task_rows(tasks)
    ended = [
        r
        for r in rows
        if r.get("type") in ("assistant", "turn-end")
        and (r.get("message") or {}).get("stop_reason") == "end_turn"
    ]
    ends = [_t(r["timestamp"]) for r in ended]
    session = [_t(r["timestamp"]) for r in rows if r.get("type") == "session-end"]
    if report_turn < 1:
        raise ValueError(f"The report turn must be positive, got {report_turn}")
    if not _person(rows):
        raise ValueError("The real-use transcript contains no person turn")
    stop = _t(end) if end else max([*ends, *session], default=_t(rows[-1]["timestamp"]))
    stages = split(rows, task_rows, stop)
    quad = stages["host_agent_quadrants_s"]
    start = _t(stages["start"])
    turns = stages["turns"]
    begun = _t(turns[report_turn - 1][0]) if report_turn <= len(turns) else float("inf")
    after = _t(turns[report_turn][0]) if report_turn < len(turns) else float("inf")
    said = [  # each closing message's text blocks, whole
        "\n\n".join(
            str(part.get("text", ""))
            for part in r["message"].get("content") or []
            if isinstance(part, dict) and part.get("type") == "text"
        )
        for r in ended
        if begun < _t(r["timestamp"]) < after and _t(r["timestamp"]) <= stop
    ]
    scripted = (
        {p.read_text(encoding="utf-8").strip() for p in words.iterdir() if p.is_file()}
        if words is not None
        else None
    )
    interventions = (
        [_hms(at) for at, text in _person(rows) if text.strip() not in scripted]
        if scripted is not None
        else None
    )
    sample_rows = (
        [json.loads(line) for line in samples.open(encoding="utf-8") if line.strip()]
        if samples is not None
        else []
    )
    cost_start = start
    if seeded is not None:
        cost_start = _t(seeded.started_at)
        outcome = seeded.outcome(stop)
    else:
        missing, completed_at, selection = journey_completion(records, start, stop, daily=daily)
        minutes = None
        if completed_at is not None:
            report_end = max((e for e in ends if begun < e < after and e <= stop), default=0)
            if completed_at > report_end:
                report_end = next(
                    (e for e in sorted(ends) if completed_at <= e <= stop), completed_at
                )
            minutes = round((report_end - start) / 60, 1)
        outcome = {
            "journey_status": "INCOMPLETE" if missing else "COMPLETE",
            "first_missing_transition": missing,
            "completed_review": dict(zip(_REVIEW_SUBJECT, selection, strict=True))
            if selection
            else None,
            "minutes_to_report": minutes,
        }
    log_folders: tuple[Path, ...] = () if host_logs is None else (host_logs,)
    if (
        tasks is not None
        and tasks.parent.parent.name == "real-use"
        and tasks.parent.parent.parent.name == "leg"
    ):
        kept_turns, kept_logs = _memory_inputs(tasks.parent)
        if process_samples is None:
            process_samples = kept_turns
        if host_logs is None:
            log_folders = tuple(kept_logs)
    load_row = load(sample_rows, start, stop)
    return {
        "span": {"start": stages["start"], "end": stages["end"], "turns": turns},
        **outcome,
        "wall_minutes": round(stages["wall_s"] / 60, 1),
        "alphalattice_minutes": round((quad["host_only"] + quad["host_and_agent"]) / 60, 1),
        "agent_only_minutes": round(quad["agent_only"] / 60, 1),
        "idle_minutes": {
            "host": round((quad["agent_only"] + quad["neither"]) / 60, 1),
            "agent": round((quad["host_only"] + quad["neither"]) / 60, 1),
        },
        "stage_minutes": {k: round(v / 60, 2) for k, v in stages["buckets_s"].items()},
        "model_calls": stages["model_calls"],
        "agent_observations": journey_calls(lead, task_rows, calls["refusals"]),
        "final_report": said[-1] if said else None,
        "cost": {
            **cost(readings, cost_start, stop),
            "subagents_spawned": stages["subagents_spawned"],
        },
        "defects": {
            **calls,
            "stalls": stages["stalls"],
            "interventions": interventions,
            "host_changes": host_changes(sample_rows, start, stop),
        },
        "load": load_row,
        "host_memory": _host_memory(
            sample_rows,
            process_samples or (),
            log_folders,
            _LAST_RELEASE_RESIDENT if release_resident is None else release_resident,
            load_row,
            start,
            stop,
        ),
        "storage": storage,
        "split": stages,
        "critical_path": lead_path(lead, task_rows, start, stop),
    }


def _mb(size: int) -> str:
    return f"{size / 2**20:,.1f} MB"


def _memory_lines(memory: Mapping[str, Any]) -> list[str]:
    def size(value: int | None) -> str:
        return "unmeasured" if value is None else f"{value / 2**20:,.1f} MiB"

    ratio = memory["commit_to_resident_at_commit_peak"]
    ratio_text = "unmeasured" if ratio is None else f"{ratio:.3f}x"
    comparison = memory["last_release_resident"]
    lines = [
        f"- The Host tree's peak private commit was {size(memory['peak_private_commit_bytes'])}"
        f" and peak resident was {size(memory['peak_resident_bytes'])}."
        f" Commit-to-resident at the commit peak was {ratio_text}."
    ]
    if comparison is not None:
        label = "Host tree" if comparison["metric"] == "host_tree_resident" else "whole journey"
        delta = comparison["delta_bytes"]
        lines.append(
            f"- Resident comparison with {comparison['release']} ({label}) was"
            f" {size(comparison['current_bytes'])} versus {size(comparison['previous_bytes'])}"
            + (f" ({delta / 2**20:+,.1f} MiB)." if delta is not None else ".")
        )
    else:
        lines.append("- The last release resident comparison is unavailable.")
    if memory["kills"] is None:
        lines.append("- Host memory kill evidence was not kept.")
    else:
        lines.append(f"- Recorded memory kills **{len(memory['kills'])}**.")
        lines.extend(
            f"  - {kill['failure_code']} ({kill['kind']}) at {kill['at']}"
            f" with peak {kill['peak_bytes']:,} bytes and budget {kill['budget_bytes']:,} bytes."
            for kill in memory["kills"]
        )
    if memory["processes"]:
        lines += [
            "",
            "| Host tree process | PID | Private commit peak | Resident peak |",
            "|---|---:|---:|---:|",
        ]
        lines.extend(
            f"| {p['kind']} | {p['pid']} | {size(p['peak_private_commit_bytes'])}"
            f" | {size(p['peak_resident_bytes'])} |"
            for p in memory["processes"]
        )
    return lines


def storage_lines(audit: dict[str, Any] | None) -> list[str]:
    """The storage audit in words, beside the stage table: each root's bytes and files, and what
    it holds twice, undeclared first, and each file it could not read; a report with no audit, or
    an audit that stopped, says so."""
    if audit is None:
        return ["", "Storage: not audited for this report."]
    if "stopped" in audit:
        return ["", f"Storage: the audit stopped: {audit['stopped']}"]
    copies = audit["copies"]
    rows = audit["roots"].items()
    lines = [
        "",
        "| Root | Bytes (allocated) | Files |",
        "|---|---|---|",
    ]  # report.json keeps its basis
    lines += [f"| {name} | {_mb(row['bytes'])} | {row['files']} |" for name, row in rows]
    held = copies["relations"]  # one entry per workspace and the data root holding its copies
    undeclared = [entry for entry in held if not entry["declared"]]
    lines += [
        "",
        f"Copies: {len(copies['undeclared'])} undeclared ({_mb(copies['undeclared_bytes'])}),"
        f" {len(copies['declared'])} declared ({_mb(copies['declared_bytes'])});"
        f" market relations held twice: {sum(len(entry['relations']) for entry in held)}"
        f" ({sum(len(entry['relations']) for entry in undeclared)} undeclared).",
    ]
    lines += [
        f"- Undeclared: {', '.join(row['files'])} ({_mb(row['bytes'])})"
        for row in copies["undeclared"]
    ]
    lines += [
        f"- Undeclared relations in {entry['workspace']} against {entry['data_root']}:"
        f" {', '.join(entry['relations'])}"
        for entry in undeclared
    ]
    lines += [  # held by another process when the day ended: its bytes counted, never digested
        f"- Unmeasured (unreadable): {row['path']} ({_mb(row['bytes'])}): {row['error']}"
        for row in audit["unmeasured"]["unreadable"]
    ]
    return lines


def readme(result: dict[str, Any]) -> str:
    """The report in words, for the person reading the run."""
    r = result
    headline = (
        f"- Journey **INCOMPLETE**. First missing transition: {r['first_missing_transition']}."
        if r["journey_status"] == "INCOMPLETE"
        else f"- Journey **COMPLETE**. Minutes to the report: **{r['minutes_to_report']}**."
    )
    if reason := r.get("usage_unmeasured"):
        lines = ["# Real use report", "", headline, f"- Usage unmeasured. {reason}."]
        lines += journey_call_lines(r.get("agent_observations", {"unmeasured": reason}))
        return "\n".join(lines) + "\n"
    cost_row, defects = r["cost"], r["defects"]
    span, idle, load_row = r["span"], r["idle_minutes"], r["load"]
    unpriced = cost_row["unpriced_models"]
    kept = f"{cost_row['subagent_transcripts']} of {cost_row['subagents_spawned']}"
    interventions = defects["interventions"]
    lines = [
        "# Real use report",
        "",
        headline,
        f"- Span {span['start']} to {span['end']}, {r['wall_minutes']} min.",
        f"- AlphaLattice's share: **{r['alphalattice_minutes']} min**;"
        f" the agent alone: {r['agent_only_minutes']} min.",
        f"- Idle: the Host {idle['host']} min, the agent {idle['agent']} min.",
        f"- Model calls: {r['model_calls']}. Cost: ${cost_row['usd_total']}"
        f" at {cost_row['price_source']} ({kept} subagent transcripts kept"
        + (f"; unpriced: {', '.join(unpriced)}" if unpriced else "")
        + ").",
        f"- Defects: {len(defects['refusals'])} refused, failed or unread calls,"
        f" {len(defects['stalls'])} stalls"
        + ("" if interventions is None else f", {len(interventions)} interventions")
        + ".",
    ]
    if (events := defects["host_changes"]) is None:
        lines.append("- Host lifecycle evidence was not kept.")
    else:
        lines.append(f"- Host exits and restarts: {len(events)}.")
        lines.extend(
            f"  - {event['event']} at {event['at']} (previous PID {event['previous'][0]})."
            for event in events
        )
    if load_row:
        lines.append(
            f"- Machine: CPU {load_row['cpu_mean_pct']}% mean, {load_row['cpu_peak_pct']}% peak;"
            + (
                ""
                if load_row.get("granted_processors") is None
                else f" the run was granted {load_row['granted_processors']}"
                f" of {load_row['processors']} processors;"
            )
            + f" the journey's memory peak {load_row['journey_rss_peak_mb']} MB."
        )
    if memory := r.get("host_memory"):
        if "unmeasured_samples" in memory and (gaps := memory["unmeasured_samples"]):
            lines.append(
                f"- Host memory was unmeasured on {len(gaps)} sampler ticks."
                f" The first reason was {gaps[0]['reason']}."
            )
        lines += _memory_lines(memory)
    lines += ["", "| Stage | Minutes |", "|---|---|"]
    lines += [f"| {k} | {v} |" for k, v in r["stage_minutes"].items()]
    if "critical_path" in r:  # a report written before the path was read has none
        lines += path_lines(r["critical_path"])
    if "agent_observations" in r:
        lines += journey_call_lines(r["agent_observations"])
    lines += storage_lines(r.get("storage"))
    return "\n".join(lines) + "\n"


def write(out: Path, result: dict[str, Any]) -> Path:
    """Write report.json and README.md into `out` (`write_files`); return report.json's path."""
    texts = {"report.json": json.dumps(result, indent=1), "README.md": readme(result)}
    return write_files(out, texts) / "report.json"


def write_files(out: Path, texts: dict[str, str]) -> Path:
    """Write each named text into `out`; return `out`. A link, junction or hard link already at
    a name is refused by name; each file is written new and renamed into place, so no alias can
    redirect a write outside `out`."""
    out.mkdir(parents=True, exist_ok=True)
    for name in texts:
        path = out / name
        if path.is_symlink() or path.is_junction() or (path.exists() and path.stat().st_nlink > 1):
            raise ValueError(f"real_use_report.output_aliased: {path} is a link; remove it")
    for name, text in texts.items():
        staged = out / f".{name}.{os.getpid()}.part"
        with staged.open("xb") as handle:  # new: an existing name, a link included, is refused
            handle.write(text.encode("utf-8"))
        replace_with_retry(staged, out / name, delays=DURABLE_REPLACE_DELAYS)
    return out


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Read agent calls and causes from a kept real use."
    )
    parser.add_argument("--transcript", type=Path, help="kept Codex rollout or Claude Code JSONL")
    parser.add_argument(
        "--host", choices=("codex", "claude-code"), help="host when no transcript was kept"
    )
    ledger = parser.add_mutually_exclusive_group()
    ledger.add_argument("--tasks", type=Path, help="the run's Task ledger projection (tasks.tsv)")
    ledger.add_argument(
        "--workspace", type=Path, help="the recorded workspace that holds the Task ledger"
    )
    parser.add_argument(
        "--json", action="store_true", help="emit the table and call identities as JSON"
    )
    args = parser.parse_args()
    try:
        result = observe_run(
            args.transcript, tasks=args.tasks, workspace=args.workspace, host=args.host
        )
    except ValueError as error:
        parser.exit(2, f"{error}\n")
    print(
        json.dumps(result, indent=2)
        if args.json
        else "\n".join(journey_call_lines(result)).lstrip()
    )


if __name__ == "__main__":
    main()
