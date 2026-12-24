"""A summary read keeps whole what fits within its bound and names each part it leaves out."""

from __future__ import annotations

import argparse
import json
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest

from alphalattice.interface.local_application import client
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
    FIRST_USE_LAUNCH,
    FIRST_USE_ON_HOME,
    first_use_analyst_question,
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
    # A bounded read draws within 12,000 bytes what its next move reads: the update's schedule
    # and its positions' basis; a first use's date and session binding, its road by --section.
    # Mid-size parts and a first use's steps and setup are what crowded them out before.
    mid = {f"part_{i:02d}": {f"k{j}": "v" * 30 for j in range(12)} for i in range(6)}
    date = {"entry_session": "2026-12-09", "information_available_at": "2026-12-08T23:00:00Z"}
    first = {
        "status": "PREPARED",
        "next_command": "alphalattice road run --road ROAD",
        "session_binding": {"status": "BOUND", "session": "claude-code:s"},
        "first_use": {
            "date": date,
            "steps": ["s" * 40] * 6,
            "setup": {"agent": "x" * 900},
            "road": [{"step": i, "words": "w" * 300} for i in range(16)],
        },
        "listing_activity": {"rows": [{"listing": i, "state": "s" * 120} for i in range(40)]},
    }
    readback = {**data, **mid}
    printing = client._PRINT.set(client._PrintAllowance(client.BOUNDED_READ_BYTES))
    try:
        budget = answer_budget()
        update = [_summary({"status": "PROPOSAL_PUBLISHED", "data": readback})]
        update.append(compact_display(readback, budget=budget))
        use = [_summary({"status": "PREPARED", "data": first})]
        use.append(compact_display(first, budget=budget))
    finally:
        client._PRINT.reset(printing)
    assert budget == client.BOUNDED_READ_BYTES
    for printed in (*update, *use):
        assert len(json.dumps(printed).encode()) <= client.BOUNDED_READ_BYTES
    for printed in update:
        assert {k: printed["data"].get(k) for k in ("schedule", "review_selector")} == {
            k: data[k] for k in ("schedule", "review_selector")
        }
        assert "history" in printed["omitted_sections"]
    for printed in use:
        assert printed["data"].get("first_use", {}).get("date") == date
        assert printed["data"].get("session_binding") == first["session_binding"]
        assert "first_use.road" in printed["omitted_sections"]
        assert answer_part(first, "first_use.road")["value"] == first["first_use"]["road"]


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
def test_book_controls_update_readback_and_first_use_prepare_are_the_bounded_reads() -> None:
    """requirement: strategy-book controls, research-update show and first-use prepare print
    within 12,000 bytes; road run, whose checkpoint is the step itself, and task show keep
    the whole print bound."""

    def parsed(noun: str, verb: str) -> argparse.Namespace:
        return argparse.Namespace(command_words=(noun, verb))  # as the CLI hands every run

    bounded = (("strategy-book", "controls"), ("research-update", "show"), ("first-use", "prepare"))
    whole = (("road", "run"), ("task", "show"), ("strategy", "controls"))

    bound = client.BOUNDED_READ_BYTES
    assert [client.read_bound(parsed(*words)) for words in bounded] == [bound] * 3
    assert [client.read_bound(parsed(*words)) for words in whole] == [PRINTED_BYTES] * 3
    assert client.BOUNDED_READ_BYTES == 12_000 < PRINTED_BYTES


@pytest.mark.proves("local_application.a_summary_names_each_part_it_leaves_out")
@pytest.mark.parametrize(
    "case",
    [
        "answer",
        "ask-now",
        "ask-now-compact",
        "preview-overflow",
        "malformed-update",
        "total-room",
        "opening-codex",
        "opening-claude-code",
    ],
)
def test_a_bounded_first_use_keeps_how_its_next_command_runs_whole(case: str, capsys) -> None:
    """regression: a first use's compact answer cut its launch words (how the next command runs
    and waits) to an omission when little of its print was left; they show whole at any budget."""
    if case in {"ask-now", "ask-now-compact"}:
        _assert_first_use_relays_lead(compact=case == "ask-now-compact")
        return
    if case.startswith("opening-"):
        _assert_opening_questions_print_whole(case.removeprefix("opening-"), capsys)
        return
    if case != "answer":
        _assert_first_use_print_allowance(case, capsys)
        return

    body: dict[str, Any] = {
        "status": "ALREADY_PREPARED",
        "next_action": "READ_THE_STRATEGY_BOOK_CONTROLS",
        "next_command": "alphalattice strategy-book controls --package PACKAGE",
        "next_command_launch": FIRST_USE_LAUNCH,
        "first_use": {
            "road": [{"step": i, "words": "w" * 300} for i in range(16)],
            "setup": {"a": "s" * 900},
        },
        "listing_activity": {
            "counts": {"c": 1},
            "rows": [{"listing": i, "state": "s" * 120} for i in range(40)],
        },
        **{f"part_{i:02d}": {"value": "v" * 60, "more": {"x": "y" * 40}} for i in range(40)},
    }

    for budget in (2_000, 4_000, 8_000, 12_000):  # from a print nearly spent up to the bound
        shown = compact_display(body, budget=budget)

        assert shown["data"]["next_command_launch"] == FIRST_USE_LAUNCH, budget
        assert shown["omitted_sections"], budget


def _assert_first_use_relays_lead(*, compact: bool) -> None:
    selector = str(UUID(int=1))
    relay = [[["alphalattice", "analyst-reads", "set", "--question-id", selector]]]
    question = "Who reads?"
    if compact:
        question += (
            " Choose who reads the Analyst bundles and confirm the standing for the next Daily."
        ) * 16
    asks = [{"relay": relay, "kind": "review.analyst_reads", "prompt": {"question": question}}]
    data = {
        "checkpoint": {"detail": "long checkpoint " * 1_000},
        "next_command": "alphalattice first-use prepare",
        "first_use": {
            "road": ["later path " * 1_000],
            "person_questions": [{"detail": "repeated explanation " * 600}],
            "ask_now": asks,
        },
    }
    if compact:
        budget = 2_000
        assert len(json.dumps(data).encode()) > 10 * budget
        shown = compact_display(data, budget=budget)
        printed = shown["data"]["first_use"]["ask_now"]
        assert printed == asks and all(next(iter(item)) == "relay" for item in printed)
        assert len(json.dumps(shown).encode()) <= budget
        assert "first_use.road" in shown["omitted_sections"]
        return

    token = client._PRINT.set(client._PrintAllowance(client.BOUNDED_READ_BYTES, first_use=True))
    try:
        shown = _summary({"status": "PERSON_DECISION", "output_file": "answer.json", "data": data})
    finally:
        client._PRINT.reset(token)

    assert next(iter(shown)) == "data"
    assert next(iter(shown["data"])) == "first_use"
    assert next(iter(shown["data"]["first_use"])) == "ask_now"
    assert shown["data"]["first_use"]["ask_now"] == asks
    assert selector in json.dumps(shown).split('"output_file"', 1)[0]
    assert shown["full_answer"] == {"file": "answer.json"}
    assert any(section.startswith("checkpoint") for section in shown["omitted_sections"])


def _assert_first_use_print_allowance(case, capsys):
    """Use in-memory events and the live step owner to check the reserved progress room."""
    allowance = client._PrintAllowance(client.BOUNDED_READ_BYTES, first_use=True)
    token = client._PRINT.set(allowance)
    sent = []

    def request(document, *, timeout):
        sent.append(document)
        return {"status": "REFUSED", "failure_code": "local_client.request_invalid"}

    chain = client._Chain(
        SimpleNamespace(request=request),
        "first_use",
        client._deadline(None),
        receipt=lambda *_: None,
    )
    reference = str(UUID(int=1))
    oversized = "\u96ea" * 6_000
    try:
        if case == "preview-overflow":
            small_prompt = {
                "prompt": "Use these inputs?",
                "prompt_zh": "\u4f7f\u7528\u8fd9\u4e9b\u8f93\u5165\u5417\uff1f",
            }
            client._write_progress(
                {"flow": "first_use", "step": "ask_now", "ask_now": [small_prompt]}
            )
            chain.progress("prepared", "WORKSPACE_PREPARE_PLAN", None)
            for part in ("universe", "market"):
                client._write_progress({"preview": {part: "p" * 16_000}})
            client._write_progress({"ask_now": [oversized]})
            chain.progress("activate", "STRATEGY_ACTIVATE_RUN", reference)
        elif case == "malformed-update":
            for task in (oversized, reference):
                chain.send("update", {"operation": "STATUS", "task_id": task})
        else:
            chain.progress("update", "STATUS", reference)
            whole_steps = client._PROGRESS_ROOM // allowance.spent
            for _ in range(whole_steps - 1):
                chain.progress("update", "STATUS", reference)
            with pytest.raises(
                client.LocalResearchClientError, match=r"^local_client\.first_use_progress_full$"
            ):
                chain.progress("update", "STATUS", reference)
        remaining = client.answer_budget()
    finally:
        client._PRINT.reset(token)

    summary = allowance.summary()
    raw = capsys.readouterr().err
    lines = list(map(json.loads, raw.splitlines()))
    if case == "preview-overflow":
        assert [line.get("step") for line in lines if "step" in line] == [
            "ask_now",
            "prepared",
            "activate",
        ], "A step disappeared when previews filled the detail room"
    assert len(raw.encode()) + (len(summary) + 1 if summary else 0) + remaining <= PRINTED_BYTES
    assert remaining >= 6 * 1024
    if case == "preview-overflow":
        ask, prepared, activate = lines
        assert ask["ask_now"] == [small_prompt]
        assert (prepared["step"], activate["step"], activate["task_id"]) == (
            "prepared",
            "activate",
            reference,
        )
        assert json.loads(summary) == {
            "progress": "WITHHELD",
            "withheld": {"preview": 2, "prompt": 1},
        }
    elif case == "malformed-update":
        assert [row["task_id"] for row in lines] == [None, reference]
        assert [row["task_id"] for row in sent] == [oversized, reference]
        assert all(row["step"] == "update" and row["operation"] == "STATUS" for row in lines)
    else:
        assert summary is None and len(lines) == whole_steps
        assert all(row["step"] == "update" and row["operation"] == "STATUS" for row in lines)


def _assert_opening_questions_print_whole(vendor, capsys):
    """The real three questions print for both hosts at the longest workspace path, whatever
    stood before them, and what follows still leaves the answer its bound."""
    codes = ["network.daily_updates", "review.analyst_reads", "committee.daily"]
    identity = str(UUID(int=1))
    questions = [{**person_question(code), "question_id": identity} for code in codes]
    workspace = "D:\\" + "a folder\\" * 28  # 255 characters
    prefix = ("alphalattice", "--workspace", workspace, "--goal", identity)
    asks = first_use_asks(prefix, (), questions, vendor=vendor)
    allowance = client._PrintAllowance(client.BOUNDED_READ_BYTES, first_use=True)
    token = client._PRINT.set(allowance)
    try:
        client._write_progress({"preview": "p" * 4_000})
        client._write_progress(client._opening_questions("first_use", asks, vendor))
        for _ in range(100):
            client._write_progress({"task_id": identity, "state": ["RUNNING", 1, 5]})
        remaining = client.answer_budget()
    finally:
        client._PRINT.reset(token)
    line = capsys.readouterr().err.splitlines()[1]
    printed = json.loads(line)
    assert [ask["kind"] for ask in printed["ask_now"]] == codes
    asked = printed["ask_now"]
    if vendor == "claude-code":
        # regression (12-23): it shows the first and last 5,000 characters of a command that exits
        # 3; the relays came first, and an agent read the saved answer to find the questions.
        assert line.index('"relays_are"') < 4_800
        asked = [{**ask, "relay": printed["relays"][ask["kind"]]} for ask in asked]
    assert asked == asks["ask_now"] and "prompt" not in allowance.withheld
    assert remaining == client.BOUNDED_READ_BYTES
    opening = {**first_use_analyst_question(), "question_id": identity}
    (read,) = first_use_asks(prefix, (), [opening], vendor=vendor)["person_questions"]
    assert (read == opening) is (vendor == "codex")
    assert ("analyst_reads_estimated_minutes" in read) is (vendor == "codex")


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
    allowance = client._PrintAllowance(first_use=True)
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
    for the reading choice offers Home's wait, or the prompt again once the page is closed."""
    codes = ["network.daily_updates", "review.analyst_reads", "committee.daily"]
    asked = [{**person_question(code), "question_id": str(UUID(int=1))} for code in codes]
    shown = first_use_asks(("alphalattice",), (), [{**q, "on_the_page": True} for q in asked])
    closed = first_use_asks(("alphalattice",), (), asked)
    assert shown["ask_now"] == [] and shown["if_answered_here"] == closed["ask_now"]
    assert shown["before_first_use"][1] == FIRST_USE_ON_HOME
    assert "if_answered_here" not in closed
    assert closed["before_first_use"][1] == FIRST_USE_ASK_NOW[0]
    opening = {"person_questions": [{**asked[1], "on_the_page": True}]}
    assert client._shown_question(opening, "GOAL_OPEN") is None
    for on_home in (True, False):
        answer = {"person_questions": [{"question_id": "sized", "on_the_page": on_home}]}
        first_use = dict(shown)
        client._held_first_use_analyst(answer, first_use, asked[1])
        waits = client._shown_question(answer, None)
        assert waits == (asked[1]["question_id"] if on_home else None)
        assert [ask["kind"] for ask in first_use["ask_now"]] == ([] if on_home else codes[1:2])
