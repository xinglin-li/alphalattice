"""A summary read keeps whole what fits within its bound and names each part it leaves out."""

from __future__ import annotations

import argparse
import json
from typing import Any
from uuid import UUID

import pytest

from alphalattice.interface.local_application import client
from alphalattice.interface.local_application.answer_heads import HEADS, PRINT_BYTES
from alphalattice.interface.local_application.cli_contract import READ_VIEW, answer_json
from alphalattice.interface.local_application.client import (
    COMPACT_ANSWER_BYTES,
    PRINTED_BYTES,
    answer_budget,
    answer_part,
    compact_display,
)
from alphalattice.interface.local_application.goals import (
    FIRST_USE_ASK_NOW,
    FIRST_USE_ON_HOME,
    first_use_asks,
)
from alphalattice.interface.local_application.questions import person_question
from alphalattice.interface.local_application.read_views import summary_display
from alphalattice.interface.local_application.request_offers import join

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
    """requirement: a readback's summary keeps its tables, and a bounded read what its next move
    reads, whole within its bound (32 KiB, or 12,000 bytes), naming each part it leaves out."""
    data = {
        "status": "PROPOSAL_PUBLISHED",
        "summary": {"positions_count": 180, "top_holdings": [_row("TOP")]},
        "history": [{"session": f"s{i}", "text": "h" * 200} for i in range(400)],
        "html": "<p>" + "m" * 20_000 + "</p>",
        "realized_performance": {"series": "r" * 14_500},
        "review_standing": {"status": "PARTIAL", "detail": "d" * 2_500},
        "schedule": {"entry_session": "2026-12-10"},
        "review_selector": {"position_basis": "CONDITIONAL_ESTIMATE"},
        "update": {"target_session": "2026-12-09"},
        "position_rows": [_row(f"L{i:03d}") for i in range(180)],
        "exit_rows": [_row("GONE")],
    }

    shown = _summary({"status": "PROPOSAL_PUBLISHED", "data": data})

    assert len(json.dumps(shown).encode()) <= COMPACT_ANSWER_BYTES
    kept = ("position_rows", "exit_rows", "review_standing", "schedule", "update", "summary")
    kept += ("review_selector",)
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
    # A bounded read draws within 12,000 bytes what its next move reads, as the schedule and the
    # positions' basis are here, though mid-size parts would crowd them out.
    mid = {f"part_{i:02d}": {f"k{j}": "v" * 30 for j in range(12)} for i in range(6)}
    readback = {**data, **mid}
    printing = client._PRINT.set(client._PrintAllowance(client.BOUNDED_READ_BYTES))
    try:
        budget = answer_budget()
        update = [_summary({"status": "PROPOSAL_PUBLISHED", "data": readback})]
        update.append(compact_display(readback, budget=budget))
    finally:
        client._PRINT.reset(printing)
    assert budget == client.BOUNDED_READ_BYTES
    for printed in update:
        assert len(json.dumps(printed).encode()) <= client.BOUNDED_READ_BYTES
        assert {k: printed["data"].get(k) for k in ("schedule", "review_selector")} == {
            k: data[k] for k in ("schedule", "review_selector")
        }
        assert "history" in printed["omitted_sections"]


@pytest.mark.proves("local_application.a_summary_names_each_part_it_leaves_out")
@pytest.mark.parametrize("section", ["", "data"], ids=["answer", "part"])
@pytest.mark.parametrize("kib", [2, 4, 8, 32])
def test_a_step_inside_a_long_part_is_whole_or_named_as_left_out(kib: int, section: str) -> None:
    """A step without its tool's name or one of its fields is one no agent can take: it is drawn
    whole, or its path says where it is read whole."""
    fields = {f"field_{i:02d}": "v" * 60 for i in range(9)}
    tool = {"mcp_tool": {"server": "alphalattice", "name": "run", "arguments": {"fields": fields}}}
    ways = {"run": tool, "read": {"operation": "GOAL_SHOW", **fields}}
    goal = {"said": "s" * 200, "steps": {"next_requests": ways}}
    body = {"status": "GOALS", "goals": [goal] * 8, **{f"note_{i}": "n" * 150 for i in range(12)}}

    shown = compact_display(body, budget=kib * 1024, section=section)

    assert len(json.dumps(shown).encode()) <= kib * 1024
    goals, whole = shown["data"].get("goals", []), 0
    drawn_goals = goals.get("preview", []) if isinstance(goals, dict) else goals
    for number, drawn_goal in enumerate(drawn_goals):
        steps = drawn_goal.get("steps", {}).get("next_requests", {})
        for name in ways.keys() & steps.keys():
            whole += steps[name] == ways[name]
            path = f"goals.{number}.steps.next_requests.{name}"
            named = (f"{section}.{path}" if section else path) in shown["omitted_sections"]
            assert named or steps[name] == ways[name]
            assert not named or steps[name].keys() == {"_omitted", "item_count"}
    assert whole or kib < 8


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


@pytest.mark.proves("local_application.a_summary_names_each_part_it_leaves_out")
def test_an_answer_acted_on_prints_as_its_head_and_the_books_controls_are_bounded() -> None:
    """requirement: a command of the heads prints within their bound in every view but the whole
    one, strategy-book controls within 12,000 bytes, and any other within the whole print's."""

    def parsed(noun: str, verb: str, **chosen: Any) -> argparse.Namespace:
        return argparse.Namespace(command_words=(noun, verb), **chosen)  # as the CLI hands a run

    controls = parsed("strategy-book", "controls")
    whole = [parsed("strategy", "controls"), parsed("road", "run", view="full")]
    whole.append(parsed("goal", "show", section="gaps"))

    for words in HEADS:
        assert client.read_bound(parsed(*words)) == PRINT_BYTES
        assert client.read_bound(parsed(*words, view="compact")) == PRINT_BYTES
    assert client.read_bound(controls) == client.BOUNDED_READ_BYTES == 12_000 < PRINTED_BYTES
    assert [client.read_bound(args) for args in whole] == [PRINTED_BYTES] * 3


@pytest.mark.proves("local_application.a_summary_names_each_part_it_leaves_out")
@pytest.mark.parametrize("quoting", ["posix", "powershell"])
def test_an_offered_line_prints_whole_or_leaves_what_does_not_fit(
    monkeypatch: pytest.MonkeyPatch, quoting: str
) -> None:
    """The line stays while the print holds it. Once the progress has taken its room, a first
    use's keeps every other control and leaves its sentence out, and another command's is left to
    `--section`; an answer the line alone does not carry past the bound keeps it."""
    monkeypatch.setenv("ALPHALATTICE_SHELL", quoting)
    sentence = 'What does "today" hold?\n' + "\u4e66" * 2300
    words = ["alphalattice", "first-use", "prepare", "--sentence"]
    line = join([*words, sentence, "--date", "2026-10-02"], quoting, native=True)
    first_use = argparse.Namespace(command="first-use", objective=sentence)
    other = argparse.Namespace(command="task")
    answer = {"failure_code": "local_client.delivery_lost", "next_command": line}
    allowance = client._PrintAllowance()
    token = client._PRINT.set(allowance)
    try:
        assert client._within_print(answer, first_use) == answer
        allowance.spent = 20_000
        held = client._within_print(answer, first_use)
        left = client._within_print(answer, other)
        crowded = {**answer, "next_command": "alphalattice status", "data": "d" * 20_000}
        assert client._within_print(crowded, other) == crowded
    finally:
        client._PRINT.reset(token)

    template = held.pop("next_templates")["first_use"]
    assert held == {"failure_code": answer["failure_code"]}
    assert "--date" in template and "2026-10-02" in template
    assert '"<sentence>"' in template and "\u4e66" not in template
    assert left == held | {"omitted_sections": ["next_command"]}


@pytest.mark.proves("local_application.an_open_workbench_asks_the_opening")
def test_an_open_workbench_asks_the_opening_and_the_agent_only_points_there():
    """The first use's prompts stay for an answer given in the conversation. A review that waits
    for the opening's answer offers Home's wait, or the prompt again once the page is closed."""
    codes = ["network.daily_updates"]
    asked = [{**person_question(code), "question_id": str(UUID(int=1))} for code in codes]
    shown = first_use_asks(("alphalattice",), (), [{**q, "on_the_page": True} for q in asked])
    closed = first_use_asks(("alphalattice",), (), asked)
    assert shown["ask_now"] == [] and shown["if_answered_here"] == closed["ask_now"]
    assert shown["before_first_use"][1] == FIRST_USE_ON_HOME
    assert "if_answered_here" not in closed
    assert closed["before_first_use"][1] == FIRST_USE_ASK_NOW[0]
    opening = {"person_questions": [{**asked[0], "on_the_page": True}]}
    assert client._shown_question(opening, "GOAL_OPEN") is None
    for on_home in (True, False):
        answer = {"person_questions": [{"question_id": "sized", "on_the_page": on_home}]}
        first_use = dict(shown)
        client._held_first_use_analyst(answer, first_use, asked[0])
        waits = client._shown_question(answer, None)
        assert waits == (asked[0]["question_id"] if on_home else None)
        assert [ask["kind"] for ask in first_use["ask_now"]] == ([] if on_home else codes)


@pytest.mark.proves("local_application.a_table_leaves_out_rows_never_columns")
@pytest.mark.parametrize(
    ("count", "note", "whole"),
    [
        pytest.param(2, "", True, id="few-rows"),
        pytest.param(1000, "", False, id="many-rows"),
        pytest.param(2, "n" * 2_000, True, id="a-long-text"),
    ],
)
def test_a_table_shows_every_column_of_its_first_rows(count: int, note: str, whole: bool) -> None:
    """A SELECT's answer shows each column's name once and every column of its first rows; what is
    left out is rows, by their number, and a long text is named in its place."""
    columns = [f"column_{place}" for place in range(12)]
    rows = [[f"A{at}", *[at + 0.25] * 10, note] for at in range(count)]
    shown = compact_display({"columns": columns, "rows": rows, "truncated": False})
    left, table = shown["omitted_sections"], shown["data"]["rows"]
    first = table if whole else table["preview"]
    assert shown["data"]["columns"] == columns
    assert [row[:11] for row in first] == [row[:11] for row in rows[: len(first)]]
    if note:
        assert first[0][11] == {"_omitted": "text", "utf8_bytes": len(note)}
        assert left == ["rows.0.11", "rows.1.11"]
    elif whole:
        assert first == rows and not left
    else:
        assert table["item_count"] == count and left == [f"rows.{len(first)}:"]
        assert len(first) > 20 and len(json.dumps(shown)) < 8_000
