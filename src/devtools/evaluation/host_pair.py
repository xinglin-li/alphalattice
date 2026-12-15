"""Two real uses side by side, blind: their readings in one table and both final reports to the
person in full, each labelled only A or B.

A run is a native leg's run folder: `leg/leg.json` names its host and real-use scenario, and
each day keeps `leg/real-use/<day>/` with its `session.json` (the date) and `report/report.json`
(`real_use_report`, the report turn's final message included): a Claude Code day's, written at
its end, or a Codex day's, by `native_leg real-use --day`. A Claude Code day's final report is
its report turn's own complete `result` (`turn-<n>-stdout.jsonl`) while that stream is kept, and
a Codex day's is its rollout's final message, from the report. A day or a reading not kept reads
as not kept, never estimated, and a cost kept only as a floor (`cost.usd_floor`) reads as at
least that much.

The page is `comparison.md`. Which run is A is drawn at random and written only to
`comparison-key.json`, read after grading. The page names no model or host: readings are summed
by role, the agent's tool stages are one stage, and a host's or model's name in a report is
replaced by `[agent]` (the key counts each run's replacements). Both names are kinds a run's
close keeps.
"""

from __future__ import annotations

import json
import re
import secrets
from collections.abc import Callable
from pathlib import Path
from typing import Any

from devtools.evaluation.real_use import rows, scenario
from devtools.evaluation.real_use_report import write_files

LABELS = ("A", "B")
HOST_WORDS = re.compile(
    r"\b(?:claude(?:\s+code)?|anthropic|haiku|opus|sonnet|codex|openai|chatgpt|gpt-[\w.-]+|luna)\b",
    re.IGNORECASE,
)
"""What names a host or its model in a report to the person."""


def final_report(stream: list[dict[str, Any]]) -> str | None:
    """The last `result` a kept Claude Code turn gave the person; None when it gave none."""
    said = [str(row["result"]) for row in stream if row.get("type") == "result"]
    return said[-1] if said else None


Scenario = Callable[[str], dict[str, Any]]


def days(run: Path, named_by: Scenario = scenario) -> list[dict[str, Any]]:
    """Each day of a run's scenario: its name, date, report and final report to the person."""
    leg = json.loads((run / "leg" / "leg.json").read_text(encoding="utf-8"))
    named = named_by(leg["real_use"]["scenario"])
    found = []
    for day in named["days"]:
        stage = run / "leg" / "real-use" / day["day"]
        session = stage / "session.json"
        kept = stage / "report" / "report.json"
        report = json.loads(kept.read_bytes()) if kept.is_file() else None
        said = None
        if leg.get("host") != "codex":  # Claude Code's own complete result, while it is kept
            said = final_report(rows(stage / f"turn-{day['report_turn']}-stdout.jsonl"))
        if said is None:
            said = (report or {}).get("final_report")
        found.append(
            {
                "day": day["day"],
                "date": json.loads(session.read_bytes()).get("date") if session.is_file() else None,
                "report": report,
                "final_report": said,
            }
        )
    return found


def redact(text: str) -> tuple[str, int]:
    """A report with each host's or model's name replaced by `[agent]`, and how many were."""
    return HOST_WORDS.subn("[agent]", text)


def readings(report: dict[str, Any] | None) -> dict[str, str]:
    """A day's readings as the table shows them, summed by role so no model is named; a reading
    the run did not keep reads "not kept"."""
    if report is None:
        return {}
    cost, defects, idle = report["cost"], report["defects"], report["idle_minutes"] or {}

    def dollars(value: float) -> str:  # a floor is never shown as a measured cost
        return f"at least {value}" if cost.get("usd_floor") else str(value)

    rows = {
        "Journey": report.get("journey_status"),
        "First missing transition": report.get("first_missing_transition"),
        "Minutes to the report": report["minutes_to_report"],
        "AlphaLattice's minutes": report["alphalattice_minutes"],
        "The agent alone, minutes": report["agent_only_minutes"],
        "Idle, the Host's minutes": idle.get("host"),
        "Idle, the agent's minutes": idle.get("agent"),
        "Model calls": report["model_calls"],
        "Cost, US dollars": dollars(cost["usd_total"]),
    }
    for role, models in cost["by_role"].items():
        tokens = {
            key: sum(row[key] for row in models.values())
            for key in ("input_tokens", "cache_read_tokens", "cache_write_tokens", "output_tokens")
        }
        rows[f"{role}: dollars"] = dollars(round(sum(row["usd"] for row in models.values()), 4))
        rows[f"{role}: tokens in, cached, written, out"] = ", ".join(
            f"{value:,}" for value in tokens.values()
        )
    kept = f"{cost['subagent_transcripts']} of {cost['subagents_spawned']}"
    rows["Subagent transcripts kept"] = kept
    rows["Unpriced models"] = len(cost["unpriced_models"])
    refused = defects["refusals"]
    rows["Refused or failed product commands"] = None if refused is None else len(refused)
    for name, key in (("Stalls", "stalls"), ("Interventions", "interventions")):
        rows[name] = None if defects[key] is None else len(defects[key])
    stages: dict[str, float] = {}
    for stage, minutes in report["stage_minutes"].items():  # a tool's name tells the host
        name = "agent:tool" if stage.startswith("agent:tool ") else stage
        stages[name] = round(stages.get(name, 0) + minutes, 2)
    rows |= {f"Stage {stage}, minutes": minutes for stage, minutes in stages.items()}
    return {name: "not kept" if value is None else str(value) for name, value in rows.items()}


def _cell(text: str) -> str:
    """A table cell's text: one line, its bars escaped."""
    return text.replace("\\", "\\\\").replace("|", "\\|").replace("\n", " ")


def page(labelled: dict[str, list[dict[str, Any]]]) -> tuple[str, dict[str, int]]:
    """The page's Markdown, and each label's count of replaced host names: one table of every
    day's readings, then each day's final reports in full, each quoted under its label."""
    names = list(dict.fromkeys(day["day"] for runs in labelled.values() for day in runs))
    by = {label: {day["day"]: day for day in runs} for label, runs in labelled.items()}
    columns = [(label, name) for name in names for label in LABELS]
    read = {
        column: readings((by[column[0]].get(column[1]) or {}).get("report")) for column in columns
    }
    found = list(dict.fromkeys(row for values in read.values() for row in values))
    stages = [row for row in found if row.startswith("Stage ")]
    roles = [row for row in found if ":" in row and row not in stages]  # either run's, together
    rest = [row for row in found if row not in roles and row not in stages]
    cost = rest.index("Cost, US dollars") + 1 if "Cost, US dollars" in rest else len(rest)
    rows = rest[:cost] + roles + rest[cost:] + stages
    dates = {
        column: str((by[column[0]].get(column[1]) or {}).get("date") or "not kept")
        for column in columns
    }
    lines = [
        "# Two real uses, A and B",
        "",
        "Which host ran A or B is in comparison-key.json, read after grading. A host's or "
        "model's name in a report reads [agent].",
        "",
        "| Reading | " + " | ".join(f"{label}, {name}" for label, name in columns) + " |",
        "|---" * (len(columns) + 1) + "|",
        "| Date | " + " | ".join(_cell(dates[c]) for c in columns) + " |",
    ]
    lines += [
        f"| {_cell(row)} | "
        + " | ".join(_cell(read[c].get(row, "not kept")) for c in columns)
        + " |"
        for row in rows
    ]
    replaced = dict.fromkeys(LABELS, 0)
    for name in names:
        for label in LABELS:
            text = (by[label].get(name) or {}).get("final_report")
            lines += ["", f"## {name}: {label}'s final report to the person", ""]
            if text is None:
                lines.append("not kept")
                continue
            shown, count = redact(text)
            replaced[label] += count
            lines += [f"> {line}" if line else ">" for line in shown.splitlines()]
    return "\n".join(lines) + "\n", replaced


def render(
    runs: tuple[Path, Path],
    out: Path,
    draw: Callable[[int], int] = secrets.randbelow,
    named_by: Scenario = scenario,
) -> Path:
    """Write `comparison.md` and `comparison-key.json` for two runs into `out`; return the
    page's path. A link at either name is refused (`real_use_report.write`'s rule)."""
    first = draw(2)
    order = (runs[first], runs[1 - first])
    labelled = {label: days(run, named_by) for label, run in zip(LABELS, order, strict=True)}
    document, replaced = page(labelled)
    key = {
        label: {
            "run": str(run),
            "host": json.loads((run / "leg" / "leg.json").read_bytes()).get("host"),
            "host_words_replaced": replaced[label],
        }
        for label, run in zip(LABELS, order, strict=True)
    }
    return (
        write_files(
            out, {"comparison.md": document, "comparison-key.json": json.dumps(key, indent=1)}
        )
        / "comparison.md"
    )
