"""A real use's report from its kept files: its minutes, stages, idle time, cost and defects.

A caller reads the sessions' usage and calls `report`, then `write`. Inputs, all kept by the
run:
- the lead session's transcript (Claude Code JSONL), and each role's usage readings: the lead's
  and its subagents';
- the Host's Tasks of the span, one per line: "start_utc_iso<TAB>release_utc_iso<TAB>kind";
- the machine sampler's rows (local `t`, `cpu`, `mem_used_gb`, `sum_rss_mb`), when kept;
- the scenario's words, one file per scripted person turn, when given.

Writes report.json and README.md:
- minutes from the first person message to the end of turn K, the turn that delivers the
  committee's report;
- each second of the span in one stage bucket (`split`), AlphaLattice's share (the Host
  works, the agent may too) and each side's idle minutes;
- model calls, and tokens and cost by role and model at the named list prices (`PRICES`). A
  spawned subagent with no reading is counted as not kept, never estimated;
- defects: refusals, stalls with their spans, interventions;
- the machine's load over the span.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from alphalattice.kernel.files import DURABLE_REPLACE_DELAYS, replace_with_retry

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
}
"""US dollars per million tokens, the Claude API's list prices (the claude-api skill's model
table, cached 2026-11-03). A cache write is priced by its recorded duration: the 5-minute TTL at
1.25x of input, the 1-hour TTL at 2x; Haiku 5.5's cache read is the 0.1x rule. A prompt over 100K
tokens is priced as written there for Haiku 5.5 (`LONG_PROMPT`)."""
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
    )
}
PRICE_SOURCE = "Claude API list prices, claude-api model table cached 2026-11-03"

# verb(): the product command a shell command runs, by its first two words
VALUED = {
    "--data-root",
    "--workspace",
    "--goal",
    "--lang",
    "--view",
    "--output",
    "--dir",
    "--cro-dir",
    "--package",
    "--update",
    "--key",
    "--date",
    "--mode",
    "--bundles",
    "--port",
    "--book",
    "--strategy",
}
WAITERS = {"activity wait", "committee wait"}
"""Product waiters: the Host does no work while they block."""


def verb(command: str) -> str | None:
    """The product command's first two words, or None when the command runs no AlphaLattice CLI."""
    for name in re.findall(r"(\w+)=[\"']?[^\"'\s]*alphalattice(?:\.exe)?[\"']?", command, re.I):
        command = re.sub(r"[\"']?\$\{?" + name + r"\}?[\"']?", "alphalattice", command)
    m = re.search(r"alphalattice(?:\.exe)?\"?'?\s+(-.*|[a-z].*)", command, re.I)
    if not m:
        return None
    words, skip = [], False
    for w in re.split(r"\s+", m.group(1)):
        if skip:
            skip = False
            continue
        if w in VALUED:
            skip = True
            continue
        if w and not w.startswith(("-", "'", '"', "V:", "C:", "./", "01a", "$", "workspaces/")):
            words.append(w)
    return " ".join(words[:2]) or None


def _t(value: str) -> float:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()


def _iso(seconds: float) -> str:
    return datetime.fromtimestamp(seconds, UTC).replace(tzinfo=None).isoformat() + "Z"


def _hms(seconds: float) -> str:
    return datetime.fromtimestamp(seconds, UTC).strftime("%H:%M:%S")


def _rows(transcript: Path) -> list[dict[str, Any]]:
    rows = [json.loads(line) for line in transcript.open(encoding="utf-8") if line.strip()]
    return sorted((r for r in rows if "timestamp" in r), key=lambda r: r["timestamp"])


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
    rows: list[dict[str, Any]], tasks: list[tuple[float, float, str]], end: float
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
    refusals: list[list[Any]] = []
    spawned = 0
    for r in rows:
        ts = _t(r["timestamp"])
        typ = r.get("type")
        if typ == "api-request":
            req_start = ts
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
            if msg.get("stop_reason") == "refusal":
                refusals.append([_hms(ts), "model", "refusal"])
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
                    label = verb(cmd) if name in ("Bash", "PowerShell") else None
                    prod = bool(label) and label not in WAITERS
                    code = re.search(r'"failure_code":\s*"([^"]+)"', text or "")
                    if label and re.search(r'"status":\s*"REFUSED"', text or ""):
                        refusals.append([_hms(ts), "product", label, code[1] if code else ""])
                    elif prod and part.get("is_error"):
                        said = (text or "").strip().splitlines()
                        refusals.append(
                            [_hms(ts), "command", label, said[-1][:160] if said else ""]
                        )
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
        running = [k for a, b, k in tasks if a <= x < b]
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
        "refusals": refusals,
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


def session_of(transcript: Path) -> str | None:
    """The lead session's id, from its transcript's first record that names one."""
    return next((r["sessionId"] for r in _rows(transcript) if r.get("sessionId")), None)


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
        "subagent_transcripts": len(readings) - 1,
        "unpriced_models": sorted(unpriced),
        "incomplete_usage_records": incomplete,
    }


def load(samples: Path, start: float, end: float) -> dict[str, Any] | None:
    """The machine over the span, from the sampler's rows (their `t` is this machine's local
    time of day)."""
    rows = [json.loads(line) for line in samples.open(encoding="utf-8") if line.strip()]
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
        "journey_rss_peak_mb": max(r.get("sum_rss_mb", 0) for r in inside),
    }


def report(
    *,
    transcript: Path,
    tasks: Path,
    report_turn: int,
    end: str | None = None,
    samples: Path | None = None,
    words: Path | None = None,
    readings: Sequence[tuple[str, Any]] = (),
) -> dict[str, Any]:
    """The real use's report.json from its kept files and each role's usage reading, the lead's
    first."""
    rows = _rows(transcript)
    task_rows = []
    for line in tasks.open(encoding="utf-8"):
        if line.strip():
            a, b, kind = line.rstrip("\n").split("\t")
            task_rows.append((_t(a), _t(b), kind))
    ends = [
        _t(r["timestamp"])
        for r in rows
        if r.get("type") == "assistant"
        and (r.get("message") or {}).get("stop_reason") == "end_turn"
    ]
    stop = _t(end) if end else max(ends)
    stages = split(rows, task_rows, stop)
    quad = stages["host_agent_quadrants_s"]
    start = _t(stages["start"])
    turns = stages["turns"]
    if not 1 <= report_turn <= len(turns):
        raise ValueError(f"real_use_report.report_turn_absent: turn {report_turn} of {len(turns)}")
    begun = _t(turns[report_turn - 1][0])
    after = _t(turns[report_turn][0]) if report_turn < len(turns) else float("inf")
    if not any(begun < e < after and e <= stop for e in ends):
        raise ValueError(
            f"real_use_report.report_turn_unfinished: turn {report_turn} has no observed end"
            f" before {stages['end']}; the run stopped before its answer"
        )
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
    return {
        "span": {"start": stages["start"], "end": stages["end"], "turns": turns},
        "minutes_to_report": round((_t(turns[report_turn - 1][1]) - start) / 60, 1),
        "wall_minutes": round(stages["wall_s"] / 60, 1),
        "alphalattice_minutes": round((quad["host_only"] + quad["host_and_agent"]) / 60, 1),
        "agent_only_minutes": round(quad["agent_only"] / 60, 1),
        "idle_minutes": {
            "host": round((quad["agent_only"] + quad["neither"]) / 60, 1),
            "agent": round((quad["host_only"] + quad["neither"]) / 60, 1),
        },
        "stage_minutes": {k: round(v / 60, 2) for k, v in stages["buckets_s"].items()},
        "model_calls": stages["model_calls"],
        "cost": {
            **cost(readings, start, stop),
            "subagents_spawned": stages["subagents_spawned"],
        },
        "defects": {
            "refusals": stages["refusals"],
            "stalls": stages["stalls"],
            "interventions": interventions,
        },
        "load": load(samples, start, stop) if samples is not None else None,
        "split": stages,
    }


def readme(result: dict[str, Any]) -> str:
    """The report in words, for the person reading the run."""
    r, cost_row, defects = result, result["cost"], result["defects"]
    span, idle, load_row = r["span"], r["idle_minutes"], r["load"]
    unpriced = cost_row["unpriced_models"]
    kept = f"{cost_row['subagent_transcripts']} of {cost_row['subagents_spawned']}"
    interventions = defects["interventions"]
    lines = [
        "# Real use report",
        "",
        f"- Minutes to the committee's report: **{r['minutes_to_report']}**"
        f" (span {span['start']} to {span['end']}, {r['wall_minutes']} min).",
        f"- AlphaLattice's share: **{r['alphalattice_minutes']} min**;"
        f" the agent alone: {r['agent_only_minutes']} min.",
        f"- Idle: the Host {idle['host']} min, the agent {idle['agent']} min.",
        f"- Model calls: {r['model_calls']}. Cost: ${cost_row['usd_total']}"
        f" at {cost_row['price_source']} ({kept} subagent transcripts kept"
        + (f"; unpriced: {', '.join(unpriced)}" if unpriced else "")
        + ").",
        f"- Defects: {len(defects['refusals'])} refused or failed product commands,"
        f" {len(defects['stalls'])} stalls"
        + ("" if interventions is None else f", {len(interventions)} interventions")
        + ".",
    ]
    if load_row:
        lines.append(
            f"- Machine: CPU {load_row['cpu_mean_pct']}% mean, {load_row['cpu_peak_pct']}% peak;"
            f" the journey's memory peak {load_row['journey_rss_peak_mb']} MB."
        )
    lines += ["", "| Stage | Minutes |", "|---|---|"]
    lines += [f"| {k} | {v} |" for k, v in r["stage_minutes"].items()]
    return "\n".join(lines) + "\n"


def write(out: Path, result: dict[str, Any]) -> Path:
    """Write report.json and README.md into `out`; return report.json's path. A link, junction or
    hard link already at either name is refused by name; each file is written new and renamed
    into place, so no alias can redirect a write outside `out`."""
    out.mkdir(parents=True, exist_ok=True)
    texts = {"report.json": json.dumps(result, indent=1), "README.md": readme(result)}
    for name in texts:
        path = out / name
        if path.is_symlink() or path.is_junction() or (path.exists() and path.stat().st_nlink > 1):
            raise ValueError(f"real_use_report.output_aliased: {path} is a link; remove it")
    for name, text in texts.items():
        staged = out / f".{name}.{os.getpid()}.part"
        with staged.open("xb") as handle:  # new: an existing name, a link included, is refused
            handle.write(text.encode("utf-8"))
        replace_with_retry(staged, out / name, delays=DURABLE_REPLACE_DELAYS)
    return out / "report.json"
