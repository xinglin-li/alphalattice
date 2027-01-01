"""The list of tools every app is given, and what each says it gives.

integration: both are made of the declaration files the product installs.
"""

from __future__ import annotations

import json
import time
from contextlib import AbstractContextManager
from pathlib import Path
from typing import Any

import pytest

from alphalattice.interface.local_application import (
    answer_heads,
    cli,
    command_cards,
    mcp_stdio,
    search_docs,
    tool_lines,
)
from alphalattice.interface.local_application.answers import ANSWERS
from alphalattice.interface.local_application.cli import main, read_line
from alphalattice.interface.local_application.cli_contract import command_table
from alphalattice.interface.local_application.portfolio_research import validate_request_document

TEST_SOURCE = "src/alphalattice/interface/local_application/tool_forms.py"


def _made(schema: dict[str, Any], held: dict[str, Any], long: int) -> Any:
    """A value of a schema's own first form, its texts `long` characters."""
    if "$ref" in schema:
        return _made(held[schema["$ref"].rpartition("/")[2]], held, long)
    if "anyOf" in schema:
        return _made(schema["anyOf"][0], held, long)
    if "const" in schema or "enum" in schema:
        return schema.get("const", schema.get("enum", [None])[0])
    kind = schema.get("type")
    if kind == "object" or "properties" in schema:
        inside = schema.get("properties", {}).items()
        return {name: _made(one, held, long) for name, one in inside}
    if kind == "array":
        return [_made(schema.get("items", {}), held, long)] * 2
    return {"integer": 1, "number": 0.5, "boolean": True, "string": "x" * long}.get(kind, "x")


@pytest.mark.proves("local_application.an_app_is_given_a_few_tools_that_say_what_they_give")
def test_the_list_is_short_and_each_tool_says_when_to_use_it() -> None:
    """At most fifteen, under 16,000 characters, the same for every app."""
    tools = mcp_stdio.tool_list()
    assert len(tools) == len(mcp_stdio.LISTED) == 15
    assert sum(len(json.dumps(tool.model_dump())) for tool in tools) < 16_000
    for tool in tools:
        first = tool.description.partition(". ")[0]
        assert first.startswith("Use ") and len(first) <= 120, tool.name
        assert tool.output_schema["required"] == ["status"], tool.name
        assert "additionalProperties" not in json.dumps(tool.output_schema), tool.name
    named = [tool.name for tool in tools]
    assert [tool.name for tool in mcp_stdio.tools_for("claude-code")] == named
    book_words = {
        "ANALYZE_LOOK": "`book` (your latest research positions)",
        "ANALYZE_COMPARE": "`book` (the strategy in use)",
        "ANALYZE_RELATE": "`book` (the strategy in use)",
        "ANALYZE_FORETELL": "`book` (the strategy in use)",
    }
    assert book_words.keys() <= {mcp_stdio.TOOLS[name][0] for name in named}
    for tool in tools:
        if words := book_words.get(mcp_stdio.TOOLS[tool.name][0]):
            assert words in tool.input_schema["properties"]["names"]["description"]


@pytest.mark.proves("local_application.an_app_is_given_a_few_tools_that_say_what_they_give")
@pytest.mark.parametrize("name", mcp_stdio.LISTED, ids=str)
def test_each_form_of_an_answer_is_one_its_tool_says(
    name: str, tmp_path, caplog: pytest.LogCaptureFixture
) -> None:
    """Whole, with its empty fields, bounded and refused: none breaks the schema, since the app
    raises where one does and the answer is lost to its agent."""
    model = ANSWERS.get(mcp_stdio.TOOLS[name][0])
    schema = model.model_json_schema() if model else {"properties": {"status": {"type": "string"}}}
    head = mcp_stdio._head(name, {"operation": mcp_stdio.TOOLS[name][0]})
    resources = mcp_stdio._Resources(tmp_path)
    check = mcp_stdio._GIVES[name]
    whole = _made(schema, schema.get("$defs", {}), 3)
    may_lack = {
        key
        for key, one in schema["properties"].items()
        if {"type": "null"} in one.get("anyOf", ()) or one.get("default", "") is None
    }
    empty = {key: None if key in may_lack else one for key, one in whole.items()}
    long = {**_made(schema, schema.get("$defs", {}), 4_000), "note": "x" * 9_000}
    for body in (
        whole,
        empty,
        long,
        {"status": "REFUSED", "failure_code": tool_lines.CALL_INVALID},
    ):
        for raw in (None, b""):  # composed here, or the owner's own
            reply = mcp_stdio._OwnerReply({**body}, raw, "key")
            told = mcp_stdio._tool_result(reply, resources, head, name=name)
            assert check.is_valid(told.structured_content), told.structured_content
            assert told.is_error is ("failure_code" in body and body["failure_code"] is not None)
            assert None not in told.structured_content.values()
    assert "mcp_answer_breaks_its_schema" not in caplog.text


@pytest.mark.proves("local_application.an_app_is_given_a_few_tools_that_say_what_they_give")
def test_an_answer_that_breaks_its_schema_goes_out_small_and_is_logged(
    tmp_path, caplog: pytest.LogCaptureFixture
) -> None:
    """Never as an error of the call: the way on is still there."""
    body = {"status": "OK", "subjects": "one", "next_requests": {"again": {"operation": "NO"}}}
    reply = mcp_stdio._OwnerReply(body, b"", "key")
    told = mcp_stdio._tool_result(reply, mcp_stdio._Resources(tmp_path), name="look")
    assert told.structured_content == {"status": "OK", "next_requests": body["next_requests"]}
    assert told.is_error is False and "mcp_answer_breaks_its_schema: look" in caplog.text


def _named(line: str) -> dict[str, Any]:
    """The one command the search tells of for a command's own line."""
    ((one,),) = [found["commands"] for found in search_docs.answer(line, cli.needs)["found"]]
    return dict(one)


@pytest.mark.proves("local_application.an_app_is_given_a_few_tools_that_say_what_they_give")
def test_a_commands_own_words_give_its_fields_and_one_call(tmp_path: Path) -> None:
    """What it takes, who decides it and the call that sends it, for every command there is."""
    told = _named("alphalattice network set")
    assert (told["changes"], told["decides"]) == (True, "the person")
    assert "network_enabled" in told["needs"]
    assert "network.daily_updates" in told["needs"]["person_confirmation"]["question_code"]
    # Off is the person's own word: its example asks for no question's code.
    example = told["example"]["run"]["fields"]
    assert example == {
        "network_enabled": False,
        "person_confirmation": {"words": command_cards.THEIR_WORDS},
    }
    for name in tool_lines.names():
        one = _named(name)
        assert one["command"] == f"alphalattice {name}" and one["does"], name
        assert one["changes"] is (tool_lines.effect_of(name) != "reads"), name
        assert one.get("only_in_a_terminal") == tool_lines.TERMINAL.get(name), name
    assert answer_heads.HEADS  # the facts a headed answer's schema names
    for host in ("codex", "claude-code"):
        _answers_before_a_workspace_opens(host, tmp_path)


def _answers_before_a_workspace_opens(host: str, tmp_path: Path) -> None:
    def no_workspace(_path: Path) -> AbstractContextManager[None]:
        pytest.fail("A command form must read only the shipped catalogue")

    resources = mcp_stdio._Resources(tmp_path)

    def run(arguments: list[str]) -> int:
        def no_serve(*args: Any, **kwargs: Any) -> int:
            pytest.fail("A command form must leave the Host stopped")

        return main(arguments, serve=no_serve)

    def ask(kind: str, command: str, fields: dict[str, Any]) -> dict[str, Any]:
        reply = mcp_stdio._command_call(
            kind,
            {"command": command, "fields": fields},
            None,
            no_workspace,
            line=run,
            thread=None,
            served=None,
            arrived=time.monotonic(),
            host=host,
        )
        result = mcp_stdio._tool_result(reply, resources, name=kind)
        assert len(result.content[0].text.encode()) <= mcp_stdio._SUMMARY_BYTES
        assert result.structured_content is not None
        return result.structured_content

    for kind in ("read", "run"):
        wrong = ask(kind, "experience record", {"notes": "a path is not a document"})
        assert wrong["failure_code"] == tool_lines.CALL_INVALID
        assert not (wrong.get("next_requests") or {}).get("search_docs")
        assert wrong["fields"][0] == "notes" and "set_right" not in wrong
        example = wrong["card"]["example"]["run"]["fields"]
        assert wrong["card"]["needs"].keys() == {"review_note", "review_subject", "review_verdict"}
        judged = {**example, "review_verdict": "success"}  # the place, filled as it says
        assert "success" in example["review_verdict"]
        validate_request_document({**judged, "operation": "EXPERIENCE_RECORD"})
    assert ask("read", "find my imaginary command", {})["next_requests"]["search_docs"]
    for command, fields in (
        ("schema show", {"command": "experience record"}),
        ("schema show experience record", {}),
        ("schema show", {"operation_name": "experience record"}),
    ):
        answer = ask("read", command, fields)
        assert answer.get("operation") == "SCHEMA", (command, fields, answer)
        assert answer["data"]["operation"] == "EXPERIENCE_RECORD"


@pytest.mark.proves("local_application.an_app_is_given_a_few_tools_that_say_what_they_give")
def test_what_a_lookup_says_relays_the_persons_answer_is_what_its_command_takes() -> None:
    """For each decision that is the person's, what its card says relays their answer is a line that
    its own parser reads with their words and the question they answered."""
    table = command_table()
    decided = [
        name
        for name, operations in table["commands"].items()
        if not {*table["person_only"]}.isdisjoint(operations)
    ]
    assert len(decided) > 15
    for name in decided:
        told = _named(name)
        assert told["decides"] == "the person", name
        relayed = dict.fromkeys(told["needs"]["person_confirmation"], "said")
        assert "words" in relayed and relayed.keys() & {"question", "question_code"}, name
        fields = {**dict.fromkeys(told["needs"]), "person_confirmation": relayed}
        assert not tool_lines.unknown_fields(name, fields), name
        read = read_line(tool_lines.line_of(name, {"person_confirmation": relayed}, None))
        if read is None:  # the rest of the line is not optional to its parser
            continue
        assert read["person_confirmation"] == "said", name
