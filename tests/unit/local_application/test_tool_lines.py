"""Each next step an answer offers, turned into the call that takes it."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest

from alphalattice.interface.local_application import mcp_stdio, tool_lines
from alphalattice.interface.local_application.cli_contract import command, refusal_words
from alphalattice.interface.local_application.tool_lines import Door, as_call, turned

TEST_SOURCE = "src/alphalattice/interface/local_application/tool_lines.py"
LINE = "alphalattice --workspace /w "
READ = as_call(LINE + "goal show 0c1f", Door())
"""One line read as the module loads: the installed commands' tables are the product's own files,
which a case of this layer opens none of."""


def _sent(call: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """The command and the fields a call stands for, whichever tool takes it."""
    tool, arguments = call["mcp_tool"]["name"], dict(call["mcp_tool"]["arguments"])
    if tool in ("read", "run"):
        return arguments["command"], arguments.get("fields", {})
    if tool == "wait_task":
        said = arguments.get("step")
        if said is None:
            return "activity wait", {"task_id": arguments["task_id"]}
        by_step = {step: field for field, step in tool_lines.SEVERAL[said["command"]].items()}
        return said["command"], {by_step[key]: v for key, v in said.items() if key != "command"}
    named = {name for name in tool_lines.names() if name.split()[-1] == tool}
    named |= {
        name for name in tool_lines.names() if name.replace("-", "_").replace(" ", "_") == tool
    }
    return named.pop(), arguments


@pytest.mark.proves("local_application.a_next_step_is_the_call_that_takes_it")
@pytest.mark.parametrize(
    ("line", "why"),
    [
        ("study show --from kept.json", "from_answer"),
        ("goal show 0c1f --data-root /other", "data_root"),
        ("study review --task 0c1f --choices said.yaml", "choices"),
        ("answer show --file kept.json --section goal", "saved_answer"),
        ("committee submit --role CRO --file said.yaml", "primary_file"),
        ("bundle submit --dir r --file answer.json", "primary_file"),
        ("serve", "serve"),
        ("goal show 0c1f --no-such-option 3", None),
        ("--goal 0c1f --no-such-option 3 task list", None),
        ("goal show 0c1f 0c2f", None),
        ("study show --task", None),
        ("no-such command", None),
    ],
)
def test_a_line_no_call_can_take_stays_a_line(line: str, why: str | None) -> None:
    """One that says what only a line can, by the closed list, or that its command refuses."""
    answer = {"next_command": LINE + line}
    assert turned(answer, Door()) == answer
    assert why is None or why in {**tool_lines.STAYS, **tool_lines.TERMINAL}


@pytest.mark.proves("local_application.a_next_step_is_the_call_that_takes_it")
def test_each_answer_the_person_may_give_is_a_call() -> None:
    """Beside the question, whose words stay whole; the person's part is theirs to say."""
    argv = ["alphalattice", "--workspace", "/w"]
    said = ["--person-said", "<their words>"]

    def answers(choice: str) -> list[str]:
        return [*argv, "decision", "answer", "--decision", "d1", "--answer", choice, *said]

    reads = [*argv, "analyst-reads", "set", "--mode", "IN_SESSION", "--bundles", "9", *said]
    question = {
        "kind": "network.daily_updates",
        "prompt": {"title": "May it?"},
        "relay": [[answers("approve")], [answers("decline")]],
        "yes_but": {"you_read_the_filings_yourself": reads},
    }
    told = turned({"first_use": {"ask_now": [question], "asked": 1}}, Door())
    calls = told["first_use"].pop("next_requests")
    assert told["first_use"] == {
        "ask_now": [{key: question[key] for key in ("kind", "prompt")}],
        "asked": 1,
    }
    assert [_sent(call) for call in calls.values()] == [
        ("decision answer", {"decision_id": "d1", "decision_answer": "approve"}),
        ("decision answer", {"decision_id": "d1", "decision_answer": "decline"}),
        ("analyst-reads set", {"analyst_reads_mode": "IN_SESSION", "analyst_reads_bundles": 9}),
    ]
    assert [*calls] == ["relay_yes", "relay_no", "relay_yes_but_you_read_the_filings_yourself"]
    assert {str(call["to_give"]) for call in calls.values()} == {
        "{'person_confirmation': 'the person, in their own words'}"
    }


@pytest.mark.proves("local_application.a_next_step_is_the_call_that_takes_it")
@pytest.mark.parametrize("held", ["ask_now", "if_answered_here"])
def test_a_printed_question_comes_with_the_calls_that_relay_its_answer(held: str) -> None:
    """The print has its words alone, so the calls are made from the whole answer, and what else
    the print leaves out is read by the resource this server gives, never by a file."""
    said = ["--person-said", "<their words>"]
    answers = [
        ["alphalattice", "decision", "answer", "--decision", "d1", "--answer", one, *said]
        for one in ("approve", "decline")
    ]
    question = {"kind": "k", "prompt": "May it?", "relay": [[line] for line in answers]}
    printed = {
        "status": "OK",
        "ask_now": [{"kind": "k", "prompt": "May it?"}],
        "next_command": "alphalattice goal show 0c1f",
        "omitted_sections": ["first_use.ask_now.0.relay", "first_use.road"],
        "summary_detail": "answer show --file",
    }
    whole = json.dumps({"first_use": {held: [question]}}).encode()
    reply = mcp_stdio._OwnerReply(printed, b"", "key", whole)
    content = mcp_stdio._with_replies(turned(printed, Door()), reply)
    before = "" if held == "ask_now" else "if_answered_here_"
    assert [*content["next_requests"]] == ["next", f"{before}relay_yes", f"{before}relay_no"]
    assert content["omitted_sections"] == ["first_use.road"]
    assert "resource_uri" in content["summary_detail"]


@pytest.mark.proves("local_application.a_next_step_is_the_call_that_takes_it")
def test_a_step_an_open_first_use_covers_goes_on_as_a_wait() -> None:
    """The app asks the person nothing more for it: its goal holds the words its line repeats, and
    the call says how long it waits. Where no first use covers it, it is a `run`."""
    line = LINE + "first-use prepare --sentence 'Positions.' --date 2026-08-12 --list large "
    line += "--dir /r --goal 0c1f"
    call = as_call(line, Door())
    assert call is not None
    assert (call["mcp_tool"]["name"], call["mcp_tool"]["arguments"]["step"]) == (
        "wait_task",
        {"command": "first-use prepare", "goal": "0c1f", "dir": "/r"},  # the goal its line names
    )
    assert as_call(line.replace("'Positions.'", "'<sentence>'"), Door()) == call
    uncovered = as_call(line.replace("'Positions.'", "'<sentence>'"), Door(unasked=False))
    assert uncovered is not None
    assert (uncovered["mcp_tool"]["name"], uncovered["to_give"]) == (
        "run",
        {"objective": "you: sentence"},
    )


@pytest.mark.proves("local_application.a_next_step_is_the_call_that_takes_it")
@pytest.mark.parametrize(
    ("line", "sent"),
    [
        pytest.param(
            "task list --limit 5",
            {"command": "task list", "fields": {"history_limit": 5}},
            id="a-number",
        ),
        pytest.param(
            "goal open --file '{\"a\": 1}' --wait --max-wait 300",
            {
                "command": "goal open",
                "fields": {"goal_declaration": {"a": 1}, "wait": True, "max_wait": 300},
                "deadline_seconds": tool_lines.WAIT_SECONDS,
            },
            id="a-document-and-a-wait",
        ),
        pytest.param(
            "network set --enabled false",
            {"command": "network set", "fields": {"network_enabled": False}},
            id="yes-or-no",
        ),
        pytest.param(
            "--goal=0c1f --view full task list",
            {"command": "task list", "fields": {"goal": "0c1f", "view": "full"}},
            id="what-stands-before-the-command",
        ),
        pytest.param(
            "committee show --update 0c1f --role PM --key k --section 'a b'",
            {
                "command": "committee show",
                "fields": {
                    "update_task_id": "0c1f",
                    "committee_role": "PM",
                    "committee_key": "k",
                    "section": "a b",
                },
            },
            id="words",
        ),
    ],
)
def test_a_lines_values_are_what_its_request_has(line: str, sent: dict[str, Any]) -> None:
    """Numbers, yes or no and documents as such."""
    call = as_call("alphalattice " + line, Door())
    assert call is not None
    assert call["mcp_tool"]["arguments"] == sent


@pytest.mark.proves("local_application.a_next_step_is_the_call_that_takes_it")
@pytest.mark.parametrize(
    "line",
    [
        pytest.param("activity wait --task 0c1f", id="a-tasks-wait"),
        pytest.param("committee wait --update 0c1f --role PM --key k", id="a-members-wait"),
        pytest.param("--goal 0c1f review continue --dir /r", id="a-first-uses-step"),
        pytest.param("road run --road-id 0c1f", id="a-command-that-follows"),
    ],
)
def test_a_wait_keeps_the_bound_its_line_has(line: str) -> None:
    """A shorter one is the call's, where the tool's deadline is the wait itself or beside it; one
    longer than an app gives a call is that call, for as long as it is given."""

    def bounds(said: str) -> tuple[float, float] | None:
        call = as_call(f"alphalattice {line}{said}", Door())
        if call is None:
            return None
        arguments = call["mcp_tool"]["arguments"]
        asked = arguments.get("fields", {}).get("max_wait", arguments["deadline_seconds"])
        return asked, arguments["deadline_seconds"]

    most = tool_lines.WAIT_SECONDS
    assert bounds("") == (most, most)
    assert bounds(" --max-wait 60") in ((60, 60), (60, most))
    assert bounds(f" --max-wait {most}") == (most, most)
    assert bounds(" --max-wait 3000") in ((most, most), (3000, most))


@pytest.mark.proves("local_application.a_next_step_is_the_call_that_takes_it")
@pytest.mark.parametrize("bound", [True, False])
def test_a_wait_names_its_workspace_where_no_binding_keeps_it(bound: bool) -> None:
    """An unbound call falls back on a workspace that may be another when its wait goes on, so the
    wait says which; a read beside it goes where the next call does."""
    here = Path("/work")
    line = f"alphalattice --workspace {here.as_posix()} "
    door = Door(here, here, bound=bound)
    wait = as_call(f"{line}activity wait --task 1f0c", door)
    read = as_call(f"{line}task show 1f0c", door)
    assert wait is not None and read is not None
    named = wait["mcp_tool"]["arguments"].get("workspace")
    assert named == (None if bound else str(here))
    assert "workspace" not in read["mcp_tool"]["arguments"]


@pytest.mark.proves("local_application.a_next_step_is_the_call_that_takes_it")
def test_a_reviews_question_is_relayed_by_one_call() -> None:
    """Its line and its request say the same step: the line's call stands, with what to choose."""
    line = "analyst-reads set --mode '<SUBAGENTS or IN_SESSION>' --bundles 3 "
    line += "--person-said '<their words>' --asked 'Who reads?' --question-code review.reads"
    relay = {
        "operation": "ANALYST_READS_SET",
        "analyst_reads_bundles": 3,
        "analyst_reads_mode": None,
        "person_confirmation": {"question": "Who reads?", "words": None},
    }
    asked = {"ask_now": ["How.", "Who reads?", LINE + line], "next_requests": {"relay": relay}}
    told = turned({"checkpoint": asked}, Door())["checkpoint"]
    assert told["ask_now"] == ["How.", "Who reads?"]
    assert [*told["next_requests"]] == ["relay"]
    assert told["next_requests"]["relay"]["to_give"] == {
        "analyst_reads_mode": "you: SUBAGENTS or IN_SESSION",
        "person_confirmation": "the person, in their own words",
    }
    alone = turned({"next_requests": {"relay": relay}}, Door())["next_requests"]["relay"]
    assert alone["to_give"] == {
        "analyst_reads_mode": "you",
        "person_confirmation.words": "the person, in their own words",
    }
    assert _sent(alone)[1]["person_confirmation"] == {"question": "Who reads?"}
    codes = (
        "workspace_data_update.human_confirmation_required",
        "workspace_preparation.human_confirmation_required",
        "research_input.human_confirmation_required",
        "feature_extension.human_confirmation_required",
        "feature_input.human_confirmation_required",
    )
    for code in codes:
        detail = refusal_words(code)["detail"]
        assert "--asked" in detail and "--person-said" in detail, code
    assert not refusal_words(codes[0]).get("next_requests")


@pytest.mark.proves("local_application.a_next_step_is_the_call_that_takes_it")
def test_a_step_is_one_call_in_the_place_of_its_line() -> None:
    """Said once, whatever form it came in, for the workspace it named, with who fills a gap."""
    answer = {
        "next_command": LINE + "goal show 0c1f --output kept.json",
        "next_commands": {"goal": LINE + "goal show 0c1f", "start": "alphalattice serve"},
        "next_requests": {"tasks": {"operation": "TASKS"}, "own": {"operation": "NO_SUCH"}},
        "next_templates": {"say": {"command": LINE + "network set --enabled '<true or false>'"}},
        "data": {"next_requests": {"tasks": {"operation": "TASKS"}}, "kept": 1},
    }
    here = Path("/w")
    told = turned(answer, Door(acting=here, default=here))
    calls = told["next_requests"]
    assert [calls[name]["mcp_tool"]["name"] for name in ("next", "tasks", "say")] == [
        *("goal_show", "read", "run")
    ]
    assert calls["next"]["mcp_tool"]["arguments"] == {"goal_id": "0c1f"}
    assert calls["say"]["to_give"] == {"network_enabled": "you: true or false"}
    assert calls["own"] == {"operation": "NO_SUCH"}  # no command sends it
    assert (told["next_command"], told["next_commands"]) == (None, {"start": "alphalattice serve"})
    assert told["data"] == {"next_requests": None, "kept": 1}  # the same step stands once
    again = turned({"next_requests": {"a": {"operation": "TASKS"}, "next": calls["next"]}}, Door())
    assert [*again["next_requests"]] == ["next", "a"]
    beside = {"next_commands": {"a": LINE + "task list"}, "next_requests": {"next": calls["next"]}}
    assert [*turned(beside, Door())["next_requests"]] == ["next", "a"]  # wherever each was said
    both_names = {"next_requests": {"goal": calls["next"], "next": calls["next"]}}
    assert [*turned(both_names, Door())["next_requests"]] == ["next"]
    whole = str(UUID(int=1))
    said = {"next_commands": {"goal": LINE + f"goal show {whole[:12]}"}}
    said["next_requests"] = {"goal": {"operation": "GOAL_SHOW", "goal_id": whole}}
    both = turned(said, Door(acting=here, default=here))["next_requests"]
    assert [*both] == ["goal"]  # one step, its id short and whole
    said["next_requests"] = {"goal": {"operation": "GOAL_SHOW", "goal_id": "0c2f"}}
    assert len(turned(said, Door(acting=here, default=here))["next_requests"]) == 2
    elsewhere = turned(answer, Door(acting=here, default=Path("/other")))["next_requests"]
    assert elsewhere["next"]["mcp_tool"]["arguments"]["workspace"] == str(here)

    plan = "blake3:" + "1" * 64
    confirm = {
        "operation": "DATA_CHANGE_CONFIRM",
        "update_plan_hash": plan,
        "person_confirmation": {"question": None, "words": None},
    }
    later = {**confirm, "later_index_changes": True}
    raw = {"confirm": confirm, "confirm_and_later": later}
    for templates, choices in (
        (raw, {"person_confirmation.question", "person_confirmation.words"}),
        (
            {name: {"command": command(value)} for name, value in raw.items()},
            {"person_confirmation", "person_asked"},
        ),
    ):
        result = mcp_stdio._tool_result(
            mcp_stdio._OwnerReply(
                {
                    "status": "CONFIRMATION_REQUIRED",
                    "next_templates": templates,
                    "next_requests": {"tasks": {"operation": "TASKS"}},
                }
            ),
            None,
            name="run",
        )
        pending = result.structured_content
        assert pending is not None and set(pending["next_requests"]) == {"tasks"}
        assert set(pending["next_templates"]) == {"confirm", "confirm_and_later"}
        for name, call in pending["next_templates"].items():
            sending, fields = _sent(call)
            assert sending == "data-update confirm" and fields["update_plan_hash"] == plan
            assert fields.get("later_index_changes") is (
                True if name == "confirm_and_later" else None
            )
            assert set(call["to_give"]) == choices


@pytest.mark.proves("local_application.a_next_step_is_the_call_that_takes_it")
@pytest.mark.parametrize(
    ("lines", "kept"),
    [
        pytest.param(("task show 1", "task show 10"), 2, id="an-id-that-begins-as-another"),
        pytest.param(
            ("direction keep --said 'Fewer names.'", "direction keep --said 'Fewer names. Now.'"),
            2,
            id="words-that-begin-as-others",
        ),
        pytest.param(("--goal 0c1f task list", "--goal 0c2f task list"), 2, id="two-goals"),
        pytest.param(
            ("--workspace /a task list", "--workspace /b task list"), 2, id="two-workspaces"
        ),
        pytest.param(
            ("review continue --dir /r", "--goal 0c1f review continue --dir /r"),
            1,
            id="one-names-its-goal",
        ),
        pytest.param(
            ("--goal 0c1f review continue --dir /r", "--goal 0c2f review continue --dir /r"),
            2,
            id="a-step-of-two-goals",
        ),
    ],
)
def test_two_offers_are_one_step_only_where_they_go_to_one_place(
    lines: tuple[str, str], kept: int
) -> None:
    """The workspace, the goal and every word are part of the step; the goal one of them names
    stays with it."""
    offers = {
        key: {"step": "alphalattice " + line}
        for key, line in zip(("next_commands", "next_templates"), lines, strict=True)
    }
    calls = turned(offers, Door())["next_requests"]
    assert len(calls) == kept
    goals = {word for line in lines for word in line.split() if word.startswith("0c")}
    assert {goal for goal in goals if goal in json.dumps(calls)} == goals


@pytest.mark.proves("local_application.a_next_step_is_the_call_that_takes_it")
def test_a_request_keeps_the_goal_its_answers_call_named() -> None:
    """Whether the answer had room for the line, which says it, or for the request alone."""
    member = {"committee_role": "PM", "committee_key": "k1", "update_task_id": "0c1f"}
    request = {"operation": "COMMITTEE_READ", **member}
    line = command(request, prefix=("alphalattice", "--goal", "0c2f"), quoting="posix")
    door = Door(goal="0c2f")
    said, alone = (
        turned({"next_requests": {"floor": offer}}, door)["next_requests"]["floor"]
        for offer in (line, request)
    )
    assert _sent(said) == _sent(alone) == ("committee show", {**member, "goal": "0c2f"})
    own = {"operation": "GOAL_SHOW", "goal_id": "0c1f"}  # it names the goal it is about
    shown = turned({"next_requests": {"goal": own}}, door)["next_requests"]["goal"]
    assert _sent(shown) == ("goal show", {"goal_id": "0c1f"})
    over = {"failure_code": "goal.closed_open_a_follow_up", "next_requests": {"floor": request}}
    assert _sent(turned(over, door)["next_requests"]["floor"]) == ("committee show", member)


@pytest.mark.proves("local_application.a_next_step_is_the_call_that_takes_it")
def test_every_step_is_a_call_wherever_it_stands() -> None:
    """One in a part of the answer is turned there; the work a workspace holds open is offered at
    the top too, since a returning agent reads its workspace first."""
    stop = {"operation": "STRATEGY_DEACTIVATE", "strategy_package_id": "A"}
    plan = {"operation": "RESEARCH_UPDATE_PLAN", "strategy_package_id": "A"}
    intents = [
        {"flow": "FIRST_USE", "next_command": LINE + "goal show 0c1f"},
        {"flow": "RUN_FORWARD", "next_requests": {"update": plan}},
        {"flow": "RUN_FORWARD", "next_requests": {"update": {**plan, "strategy_package_id": "B"}}},
    ]
    part = {"rows": [{"activation": {"next_requests": {"stop": stop}, "status": "ACTIVE"}}]}
    here = Path("/w")
    told = turned({"intents": intents, "part": part}, Door(acting=here, default=here))
    calls = told["next_requests"]
    assert [*calls] == ["first_use", "run_forward_update", "run_forward_update_2"]
    assert [_sent(call)[0] for call in calls.values()] == [
        "goal show",
        *["research-update plan"] * 2,
    ]
    assert all(intent.get("next_requests") is None for intent in told["intents"])
    inner = told["part"]["rows"][0]["activation"]["next_requests"]["stop"]
    assert _sent(inner) == ("strategy deactivate", {"strategy_package_id": "A"})
    reason = "\u6362\u624b\u8d85\u8fc7\u7ea6\u5b9a\u4e0a\u9650"
    stopped = as_call(LINE + f'strategy deactivate A --reason "{reason}"', Door())
    assert stopped is not None
    assert _sent(stopped) == (
        "strategy deactivate",
        {"strategy_package_id": "A", "change_reason": reason},
    )


@pytest.mark.proves("local_application.a_next_step_is_the_call_that_takes_it")
def test_a_document_its_owner_began_names_what_is_left_to_write() -> None:
    """The same as a request with its nulls and as the line that prints it."""
    begun = {"kind": "RULING", "outcome": "REJECT", "reply_to": "M5", "text": None}
    member = {"committee_role": "PM", "committee_key": "k1", "update_task_id": "0c1f"}
    request = {"operation": "COMMITTEE_SUBMIT", **member, "committee_message": begun}
    line = command(request, prefix=("alphalattice", "--workspace", "/w"), quoting="posix")
    assert line is not None
    kept = {key: value for key, value in begun.items() if value is not None}
    here = Path("/w")
    for offer in (request, line, {"command": line, "choose": ["committee_message.text"]}):
        call = turned({"next_requests": {"rule": offer}}, Door(here, here))["next_requests"]["rule"]
        assert call["mcp_tool"]["name"] == "committee_submit"
        assert call["mcp_tool"]["arguments"] == {**member, "committee_message": kept}
        assert call["to_give"] == {"committee_message.text": "you"}
    judged = {"outcome": None, "criteria": [{"criterion_id": "a", "answer": None, "note": ""}]}
    submit = {"operation": "GOAL_SUBMIT", "goal_id": "0c1f", "goal_submission": judged}
    told = turned({"next_requests": {"complete": submit}}, Door(here, here))["next_requests"]
    assert told["complete"]["to_give"] == {
        "goal_submission.outcome": "you",
        "goal_submission.criteria.0.answer": "you",
    }
    either = line.replace('"REJECT"', '"<ADOPT|REJECT>"')
    asked = turned({"next_command": either}, Door(here, here))["next_requests"]["next"]
    assert asked["to_give"] == {
        "committee_message.outcome": "you: ADOPT|REJECT",
        "committee_message.text": "you",
    }


@pytest.mark.proves("local_application.a_next_step_is_the_call_that_takes_it")
def test_a_long_answer_keeps_the_calls_it_goes_on_by_first() -> None:
    """As many as the room holds and one at least, the rest counted. Where no step is owed the
    calls are a choice, held by name and not by which its command goes on by."""
    ways = {f"way_{n}": {"operation": "X" * 50} for n in reversed(range(9))}
    offered = {"next_requests": {**ways, "next": {"operation": "Y"}}}
    owed = {"next_action": "WAIT_FOR_TASK"}
    told = tool_lines.fitted({**owed, **offered}, ("way_7",), 200)
    assert list(told["next_requests"])[:2] == ["next", "way_7"]
    assert told["next_left"] == {"count": 10 - len(told["next_requests"])}
    assert len(tool_lines.fitted({"next_requests": ways}, (), 1)["next_requests"]) == 1
    all_fit = tool_lines.fitted({**owed, "next_requests": ways}, ("way_7",), 9_000)
    assert next(iter(all_fit["next_requests"])) == "way_7" and "next_left" not in all_fit
    choice = tool_lines.fitted(offered, ("way_7",), 200)
    assert list(choice["next_requests"])[:2] == ["next", "way_0"] and choice["next_left"]
    runs = {"task_id": "a-task", "status": "RUNNING", "next_requests": {**ways, "wait": {}}}
    assert [*tool_lines.fitted(runs, ("way_7",), 1)["next_requests"]] == ["wait"], "its Task runs"
