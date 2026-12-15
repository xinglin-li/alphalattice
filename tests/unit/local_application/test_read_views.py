"""A summary read keeps whole what fits within its bound and names each part it leaves out."""

from __future__ import annotations

import json
from typing import Any

import pytest

from alphalattice.interface.local_application.cli_contract import READ_VIEW, answer_json
from alphalattice.interface.local_application.client import COMPACT_ANSWER_BYTES, answer_part
from alphalattice.interface.local_application.read_views import summary_display

TEST_SOURCE = "src/alphalattice/interface/local_application/read_views.py"


def _summary(answer: dict[str, Any]) -> dict[str, Any]:
    reading = READ_VIEW.set(("summary", ("--view", "summary", "research-update", "show"), None))
    try:
        return summary_display(answer, default=str)
    finally:
        READ_VIEW.reset(reading)


def _row(name: str) -> dict[str, str]:
    return {"name": name, "weight": "1.00%", "change": "+1.00", "basis": "Close estimate"}


@pytest.mark.proves("local_application.a_summary_names_each_part_it_leaves_out")
def test_a_summary_keeps_a_readbacks_rows_and_the_most_parts_and_names_the_rest() -> None:
    """requirement: a positions readback's summary keeps its position and exit tables and its
    small parts whole ahead of its large ones, within 32 KiB, and names each part it leaves out
    as a --section path; a whole answer names none."""
    data = {
        "status": "PROPOSAL_PUBLISHED",
        "summary": {"positions_count": 180, "top_holdings": [_row("TOP")]},
        "history": [{"session": f"s{i}", "text": "h" * 200} for i in range(400)],
        "html": "<p>" + "m" * 20_000 + "</p>",
        "realized_performance": {"series": "r" * 14_500},
        "review_standing": {"status": "PARTIAL", "detail": "d" * 2_500},
        "schedule": {"entry_session": "2026-12-10"},
        "update": {"target_session": "2026-12-09"},
        "position_rows": [_row(f"L{i:03d}") for i in range(180)],
        "exit_rows": [_row("GONE")],
    }

    shown = _summary({"status": "PROPOSAL_PUBLISHED", "data": data})

    assert len(json.dumps(shown).encode()) <= COMPACT_ANSWER_BYTES
    kept = ("position_rows", "exit_rows", "review_standing", "schedule", "update", "summary")
    assert {key: shown["data"][key] for key in kept} == {key: data[key] for key in kept}
    # The rows outweigh realized performance, yet they lead: one of the two fits.
    assert shown["omitted_sections"] == ["history", "html", "realized_performance"]
    for part in shown["omitted_sections"]:
        assert answer_part(data, part)["value"] == data[part]
    assert shown["message_id"] == "read.summary"
    assert "omitted_sections" in shown["summary_detail"]
    whole = _summary({"status": "OK", "data": {"status": "PLANNED", "update_plan_hash": "h"}})
    assert whole["omitted_sections"] == [] and whole["data"]["update_plan_hash"] == "h"
    # A saved answer's part (`answer show --section`) names what it leaves out by the paths
    # --section reads: the 12-14 Luna lead was told `value`, and `report.value` was refused.
    report = {"html": "m" * 40_000, "yaml": "kind: REPORT", "gaps": []}
    reading = {"snapshot": {"file": "f.json"}, "section": "report", "value": report}
    part = _summary({"status": "READ_SAVED_SNAPSHOT", "data": reading})
    assert part["omitted_sections"] == ["report.html", "report.yaml", "report.gaps"]
    for name in part["omitted_sections"]:
        assert answer_part({"report": report}, name)["value"] == report[name.split(".")[1]]


@pytest.mark.proves("local_application.a_summary_names_each_part_it_leaves_out")
def test_naming_what_a_summary_leaves_out_never_costs_the_rows_it_kept() -> None:
    """requirement: when many parts are left out, their names take the room of the smallest
    parts the summary would keep, never the readback's position table, within 32 KiB."""
    data: dict[str, Any] = {
        "summary": {"positions_count": 180},
        "position_rows": [_row(f"L{i:03d}") for i in range(180)],
        **{f"note_{i:02d}": "n" * 240 for i in range(70)},
        # More names than their eighth of the bound holds: the rest are counted.
        **{
            f"every_rebalance_reason_for_session_{i:02d}_" + "r" * 60: "x" * 33_000
            for i in range(60)
        },
    }

    shown = _summary({"status": "PROPOSAL_PUBLISHED", "data": data})

    assert len(json.dumps(shown).encode()) <= COMPACT_ANSWER_BYTES
    assert shown["data"]["position_rows"] == data["position_rows"]
    left = [key for key in data if key not in shown["data"]]
    assert any(key.startswith("note_") for key in left)
    named = shown["omitted_sections"]
    assert named == left[: len(named)] and len(named) + shown["omitted_left"] == len(left)
    # Its words name the indicator of what remains, not only its list of names.
    assert "omitted_left" in shown["summary_detail"]


@pytest.mark.proves("local_application.a_summary_leads_with_the_road_decision")
@pytest.mark.parametrize(
    ("operation", "status", "action", "offer"),
    [
        ("first-use", "ALREADY_PREPARED", "BUILD_THE_STRATEGY", "next_command"),
        ("first-use", "ALREADY_PREPARED", "RUN_THE_FIRST_USE_ROAD", "next_command"),
        ("first-use", "BLOCKED", "RESOLVE_DATA_ISSUES", "next_commands"),
        ("ROAD_PROPOSE", "ROAD_PROPOSED", None, "next_commands"),
        ("ROAD_RUN", "PERSON_DECISION", "ASK_THE_PERSON_ONCE", "next_templates"),
        ("ROAD_RUN", "JUDGEMENT", "DISPATCH_ANALYSTS", "next_commands"),
        ("ROAD_RUN", "JUDGEMENT", "READ_EACH_BUNDLE_HERE", "next_commands"),
        ("ROAD_RUN", "JUDGEMENT", "DISPATCH_CRO", "next_commands"),
        ("ROAD_RUN", "STILL_RUNNING", None, "next_commands"),
        ("ROAD_RUN", "REFUSED", None, "next_commands"),
        ("ROAD_RUN", "ENDED", None, None),
        ("ROAD_CANCEL", "ROAD_CANCELLED", None, None),
    ],
)
def test_each_road_summary_leads_with_its_decision(
    operation: str, status: str, action: str | None, offer: str | None
) -> None:
    data = {"detail": "d" * 8000, "status": status, "next_action": action, "rest": "x" * 45_000}
    command = "alphalattice --workspace workspace road run --road-id example"
    answer: dict[str, Any] = {
        "operation": operation,
        "status": status,
        "next_action": action,
        "data": data,
    }
    if offer == "next_command":
        data[offer] = command
    elif offer == "next_commands":
        answer[offer] = {"run": command}
    elif offer == "next_templates":
        answer[offer] = {
            "relay": {"command": command + ' --decision "<choice>"', "choose": ["decision"]}
        }
    reading = READ_VIEW.set(("summary", ("--view", "summary", operation), summary_display))
    try:
        raw = answer_json(answer)
    finally:
        READ_VIEW.reset(reading)

    shown = json.loads(raw)
    assert list(shown)[:2] == ["status", "next_action"]
    assert (shown["status"], shown["next_action"]) == (status, action)
    prefix = raw.encode("utf-8")[:2048]
    assert json.dumps(status).encode() in prefix
    if action is not None:
        assert json.dumps(action).encode() in prefix
    if offer is not None:
        assert command.encode() in prefix
        assert raw.index(command) < raw.index('"summary_detail"')
        assert (shown["data"] if offer == "next_command" else shown)[offer] == (
            data if offer == "next_command" else answer
        )[offer]
    assert len(raw) < 30_000 and shown["omitted_sections"] == ["rest"]
