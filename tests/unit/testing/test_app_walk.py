"""The walk that shows whether an agent app does what its file says, with no model."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from alphalattice.kernel.config import AGENT_APPS
from alphalattice.protocols.plugin_contract.agent_host import HostProfile
from devtools.testing.app_walk import HELPER, LONG, ROLE, SHELL, STREAMS, Walk

APP = HostProfile.model_validate_json((AGENT_APPS / "claude-code.json").read_bytes())
TEST_SOURCE = "src/devtools/testing/app_walk.py"
BARE = "<pack assignment>"
GUIDE = "The last line of the guide, read to its end."
CARD = "The last line of the card, read to its end."
TOOLS = {
    "Bash": {"command": {"type": "string"}, "timeout": {"type": "integer"}},
    "Agent": {key: {} for key in ("subagent_type", "description", "prompt", "run_in_background")},
}


def _request(tools: list[str], model: str, *said: str, **ran: str) -> dict[str, Any]:
    """What an app sends for one turn: what was said, and each call's printed answer."""
    told = [{"role": "user", "content": words} for words in said]
    told += [{"role": "tool", "tool_call_id": c, "content": [{"text": t}]} for c, t in ran.items()]
    needs = {"Bash": ["timeout"], "Agent": []}
    schemas = {name: {"properties": TOOLS[name], "required": needs[name]} for name in tools}
    functions = [{"function": {"name": name, "parameters": schemas[name]}} for name in tools]
    return {"model": model, "messages": told, "tools": functions}


@pytest.mark.proves("testing.an_app_is_walked_without_a_model")
@pytest.mark.parametrize(
    ("part", "session", "helper", "end", "differs", "its_end"),
    [
        (BARE, "s-1", (["Bash"], "haiku"), "turn", [], "it started the agent's next turn"),
        (BARE, "s-1", (["Bash"], "a-haiku-5"), "notice", [], "it started the agent's next turn"),
        (
            BARE,
            "",
            ([], "haiku"),
            "mark",
            ["session_variable", "helper_shell"],
            "the command went on",
        ),
        (
            f'"Do: {BARE}"',
            "s-1",
            (["Bash"], "x"),
            "none",
            ["role_model"],
            "the command was stopped",
        ),
    ],
    ids=[
        "as-its-file-says",
        "an-end-told-without-its-output",
        "no-session-and-no-shell-for-a-helper",
        "another-model-and-a-stop",
    ],
)
def test_a_walk_names_where_an_app_differs_from_its_file(
    tmp_path: Path,
    part: str,
    session: str,
    helper: tuple[list[str], str],
    end: str,
    differs: list[str],
    its_end: str,
) -> None:
    """The script has the app run a command, start a helper by the file's own call and outlive a
    long command; the report names each field that differs and what the long command's end did."""
    card = f"---\nmodel: haiku\n---\n{CARD}"
    for name, text in {APP.guide: GUIDE, APP.skill: "", f"{APP.roles}/{ROLE}.md": card}.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text, encoding="utf-8")
    call = str(APP.start_member).replace(BARE, part)
    another = Walk(APP, tmp_path, 1)  # an interrupted walk of the same folder left its mark
    another.mark.touch()
    walk = Walk(APP.model_copy(update={"start_member": call}), tmp_path, 1)

    def lead(*said: str, **ran: str) -> dict[str, Any]:
        return walk.reply(_request(["Bash", "Agent"], "the-persons", *said, **ran))

    first = lead(f"{GUIDE} Skills: alphalattice-research")
    assert "|$CLAUDE_CODE_SESSION_ID|" in first["arguments"]["command"]
    assert (first["id"], first["call"], first["arguments"]["timeout"]) == (SHELL, "Bash", 30)
    ran = {SHELL: f"WALK||:CLAUDE_CODE_SESSION_ID|{session}|"}
    started = lead(**ran)
    assert (started["id"], started["call"]) == (HELPER, "Agent")
    assert started["arguments"]["subagent_type"] == ROLE
    walk.reply(_request(helper[0] or ["Agent"], helper[1], CARD, started["arguments"]["prompt"]))
    ran |= {HELPER: "started"}
    assert lead(**ran)["id"] == LONG
    ran |= {LONG: "still running"}
    assert lead(**ran) == {"say": "done"}
    if end == "turn":
        lead("The command ended: WALK-ENDED", **ran)
    if end in {"mark", "notice"}:
        walk.mark.touch()
    if end == "notice":
        lead("A background command completed", **ran)

    report = walk.report()
    assert report["differs"] == differs
    silent = report["where_the_file_is_silent"]
    assert silent["a_long_command"] == "after 0 of 1 seconds: still running"
    assert silent["its_end"].startswith(its_end)
    assert not walk.mark.exists() and another.mark.exists()


def _by_messages(ran: dict[str, str]) -> dict[str, Any]:
    results = [{"type": "tool_result", "tool_use_id": c, "content": t} for c, t in ran.items()]
    schema = {"properties": TOOLS["Bash"], "required": ["command"]}
    told = [{"role": "user", "content": GUIDE}, {"role": "user", "content": results}]
    tools = [{"name": "Bash", "input_schema": schema}, {"type": "web", "name": "Search"}]
    return {"model": "m", "messages": told if ran else told[:1], "tools": tools}


def _by_responses(ran: dict[str, str]) -> dict[str, Any]:
    said = {"type": "message", "role": "user", "content": [{"type": "input_text", "text": GUIDE}]}
    ends = [{"type": "function_call_output", "call_id": c, "output": t} for c, t in ran.items()]
    schema = {"properties": {"cmd": {"type": "string"}}}
    exec_ = {"type": "function", "name": "exec", "parameters": schema}
    told = {"type": "additional_tools", "role": "developer"}
    told["tools"] = [{"type": "namespace", "name": "shells", "tools": [exec_]}]
    return {"model": "m", "input": [told, said, *ends], "tools": [{"type": "web_search"}]}


@pytest.mark.proves("testing.an_app_is_walked_without_a_model")
@pytest.mark.parametrize(
    ("form", "asked", "call"),
    [
        ("/messages", _by_messages, lambda e: json.loads(e[2]["delta"]["partial_json"])["command"]),
        ("/responses", _by_responses, lambda e: json.loads(e[1]["item"]["arguments"])["cmd"]),
    ],
    ids=["messages", "responses"],
)
def test_an_app_that_speaks_another_form_is_walked_the_same(
    tmp_path: Path, form: str, asked: Any, call: Any
) -> None:
    """The guide and a command's printed answer are read, and a call and a last word are said, in
    Anthropic's Messages and OpenAI's Responses as in Chat Completions."""
    (tmp_path / APP.guide).write_text(GUIDE, encoding="utf-8")
    walk = Walk(APP.model_copy(update={"start_member": None}), tmp_path, 1)
    read, answers = STREAMS[form]

    def turn(**ran: str) -> list[dict[str, Any]]:
        return list(answers(walk.reply(read(asked(ran))), asked(ran)))

    first = turn()
    assert "CLAUDE_CODE_SESSION_ID" in call(first)
    assert ("shells" in json.dumps(first)) is (form == "/responses")
    printed = {SHELL: "WALK||:CLAUDE_CODE_SESSION_ID|s-1|"}
    assert "sleep 1" in call(turn(**printed))
    last = turn(**printed, **{LONG: "WALK-ENDED"})
    assert "done" in json.dumps(last) and last[-1]["type"].endswith(("stop", "completed"))
    assert walk.report()["differs"] == ["skill"]
