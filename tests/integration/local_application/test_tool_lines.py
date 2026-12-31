"""A printed line and the call that does the same: each read back as the other, and each asked of
one served Host.

integration: the installed commands' own parser and tables say what each takes, and both ways reach
the same live Host through the command line's own entry.
"""

from __future__ import annotations

import io
import json
from collections.abc import Iterator
from contextlib import nullcontext, suppress
from functools import partial
from pathlib import Path
from time import monotonic
from typing import Any
from uuid import uuid4

import pytest

from alphalattice.control.product_host.composition.entry import run_line
from alphalattice.interface.local_application import cli, client, mcp_stdio, tool_lines
from alphalattice.interface.local_application.cli import command_parser
from alphalattice.interface.local_application.cli_contract import command_table, join, worded
from alphalattice.interface.local_application.cli_invocation import command_prefix
from alphalattice.interface.local_application.cli_profile import RULE_OPTIONS
from alphalattice.interface.local_application.thin_cli import WORKSPACE_OPTION
from alphalattice.interface.local_application.tool_lines import Door, as_call

TEST_SOURCE = "src/alphalattice/interface/local_application/tool_lines.py"
_ANYWHERE = {"workspace", "view", "request_timeout", "goal", "list_next", "next_from", "notify"}
"""What any command takes, for where it goes or how its line prints."""
_SECONDS = {"max_wait", "port", "tries", "cash"}
"""The options that are a number of the command line's own, and no request's."""
LINE = "alphalattice --workspace /w "


def _given(name: str) -> dict[str, Any]:
    """A value for each field of a command, of the type its request has it in."""
    kinds = command_table()["types"]
    plain: dict[str, Any] = {"integer": 7, "number": 7, "boolean": False, "array": ["a"]}
    plain["object"] = {"a": [1, "it's"]}
    found: dict[str, Any] = {}
    rule = RULE_OPTIONS if name == "strategy new" else {}  # read by its own line, in no request
    numbers = {option[2:]: said["type"](1) for option, said in rule.items() if "type" in said}
    for field, one in tool_lines.fields_of(name).items():
        if field in _ANYWHERE:
            continue
        if name == "schema show" and field in {"schema_family", "section"}:
            continue  # these selectors are tested with their own valid names
        if field in numbers:
            found[field] = numbers[field]
        elif one.document:
            if not any(tool_lines.fields_of(name)[key].document for key in found):
                found[field] = {"a": [1, "it's"]} if "object" in kinds.get(field, ()) else ["a"]
        elif one.switch:
            found[field] = True
        elif one.many or one.repeated:
            found[field] = ["a b", "c"]
        else:
            held = () if field == "person_confirmation" else kinds.get(field, ())  # words here
            kind = next((kind for kind in plain if kind in held), "")
            told = one.choices[0] if one.choices else f"it's {field}"
            found[field] = 7 if field in _SECONDS else plain.get(kind, told)
    return found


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


@pytest.mark.proves("local_application.a_call_is_its_commands_line")
@pytest.mark.parametrize("quoting", ["posix", "powershell"])
def test_the_line_of_every_command_is_read_back_as_its_call(quoting: str) -> None:
    """With every field it takes; what only a terminal runs stays a line."""
    for name in sorted(tool_lines.names()):
        given = _given(name)
        printed = join(["alphalattice", *tool_lines.line_of(name, given, None)], quoting)
        call = as_call(printed, Door())
        if name in tool_lines.TERMINAL or name == "answer show":  # a file by its path
            assert call is None, name
        else:
            assert call is not None, printed
            tool, sent = call["mcp_tool"]["name"], call["mcp_tool"]["arguments"]
            if tool == "wait_task":  # its deadline is the wait its line asks for
                assert sent["deadline_seconds"] == given.pop("max_wait"), printed
            assert _sent(call) == (name, given), printed
            wrong = [
                one.message
                for one in mcp_stdio._VALIDATORS[tool].iter_errors(sent)
                if one.validator in ("type", "additionalProperties")
            ]
            assert not wrong, printed


@pytest.mark.proves("local_application.a_call_is_its_commands_line")
def test_reading_a_line_back_leaves_the_commands_parser_as_it_was(monkeypatch, tmp_path) -> None:
    """The process has one parser of each command, and this server runs its lines by it."""
    parser = command_parser(frozenset({"goal"}))
    before = vars(parser.parse_args(["goal", "show", "x"]))
    assert as_call(LINE + "goal show 0c1f --revision ab", Door()) is not None
    assert vars(parser.parse_args(["goal", "show", "x"])) == before
    _offline_schema_readbacks(monkeypatch, tmp_path)


def _offline_schema_readbacks(monkeypatch, tmp_path) -> None:
    """A bounded schema answer can be followed without binding a workspace or saving a resource."""
    monkeypatch.setenv("ALPHALATTICE_SHELL", "posix")
    no_workspace = lambda _: pytest.fail("schema show read a workspace")
    monkeypatch.chdir(tmp_path)
    resources = mcp_stdio._Resources(tmp_path)

    offline_line = partial(cli.main, serve=no_workspace)

    def read(**fields: Any) -> dict[str, Any]:
        reply = mcp_stdio._command_call(
            "read",
            {"command": "schema show", "fields": fields},
            None,
            no_workspace,
            line=offline_line,
            thread=None,
            served=None,
            arrived=monotonic(),
        )
        result = mcp_stdio._tool_result(reply, resources, name="read")
        assert result.structured_content is not None and not result.is_error
        return result.structured_content

    def terminal(data: dict[str, Any]) -> dict[str, Any]:
        args = data["terminal_command"]
        prefix = list(command_prefix())
        assert args[: len(prefix)] == prefix
        readback, _ = tool_lines.run_line(
            args[len(prefix) :],
            {},
            offline_line,
            deadline=None,
            arrived=monotonic(),
        )
        return readback["data"]

    index = read(view="full")
    fields = command_table()["fields"]
    assert index["data"]["operations"] == sorted(fields)
    assert index["data"]["families"] == sorted({name.partition("_")[0] for name in fields})
    full = index["next_requests"]["full"]
    assert join(full["terminal_command"], "posix", native=True) in index["summary_detail"]
    assert set(terminal(full)["operation_fields"]) == set(fields)
    activity = read(schema_family="activity")
    assert set(activity["data"]["operation_fields"]) == {
        n for n in fields if n.startswith("ACTIVITY_")
    }
    status = read(operation_name=["STATUS"])
    assert status["data"]["operation"] == "STATUS"
    goal = read(operation_name=["goal"], view="full")
    limits = (index, activity, status, goal)
    assert any(part.startswith("schemas.") for part in goal["omitted_sections"])
    for answer in limits:
        assert len(json.dumps(answer, ensure_ascii=False).encode()) <= mcp_stdio._SUMMARY_BYTES
        assert "resource_uri" not in answer
        if not (left := answer.get("omitted_sections")):
            continue
        ways = answer["next_requests"]
        complete = terminal(ways["full"])
        expected = {key: value for key, value in complete.items() if key != "schemas"}
        expected.update(
            {f"schemas.{key}": value for key, value in complete.get("schemas", {}).items()}
        )
        visible = set(answer["data"]) | {
            f"schemas.{key}" for key in answer["data"].get("schemas", {})
        }
        assert set(left) == expected.keys() - visible
        for name in left:
            way = ways[name]
            part = (
                read(**way["mcp_tool"]["arguments"]["fields"])["data"]
                if "mcp_tool" in way
                else terminal(way)
            )
            assert part == {"section": name, "value": expected[name]}
    declaration = read(operation_name=["goal"], section="schemas.declaration")
    assert declaration["data"]["value"]["title"] == "GoalDeclaration"


_ONE_AT_A_TIME = frozenset({"host stop", "backup run", "study verify-all", "workbench link"})
"""It ends the Host these stand on, starts a Task a second asking would find, or gives a link that
opens once."""
_ITS_OWN = frozenset(
    {
        *("request_id", "timing", "session_launches", "activity_cursor", "read_cost"),
        *("resource_estimate", "a_book_now", "a_task_now", "machine", "free_disk_bytes"),
        *("capacity", "budget", "display", "plan_hash", "retained_bytes", "shared_bytes"),
    }
)
"""What each asking has of its own: its number, how long it took, what was asked before it, and
the processors, memory and disk this machine had free at that moment."""


def _alike(value: Any) -> Any:
    """An answer without what each asking has of its own, at any depth. A line that does not parse
    has no fields, so only a call is told which of its own is at fault."""
    if isinstance(value, dict):
        unparsed = value.get("failure_code") == "local_client.usage_invalid"
        its_own = _ITS_OWN | ({"fields", "set_right"} if unparsed else set())
        return {key: _alike(one) for key, one in value.items() if key not in its_own}
    return [_alike(one) for one in value] if isinstance(value, list) else value


def _differs(one: Any, other: Any, at: str = "") -> Iterator[str]:
    """Where two answers differ, by path."""
    if isinstance(one, dict) and isinstance(other, dict):
        for key in sorted({*one, *other}):
            yield from _differs(one.get(key), other.get(key), f"{at}.{key}")
    elif one != other:
        yield f"{at}: {str(one)[:80]} | {str(other)[:80]}"


def _by_call(live: Any, name: str, fields: dict[str, Any], tool: str | None = None) -> Any:
    named = tool or ("read" if tool_lines.effect_of(name) == "reads" else "run")
    arguments = {"command": name, "fields": fields, "deadline_seconds": 40}
    return mcp_stdio._command_call(
        named,
        arguments,
        live.workspace,
        lambda _: nullcontext(),
        line=run_line,
        thread=None,
        served=None,
        arrived=monotonic(),
    ).answer


def _by_line(live: Any, line: list[str], monkeypatch: pytest.MonkeyPatch) -> Any:
    printed = io.StringIO()
    with monkeypatch.context() as patched:
        patched.setenv("ALPHALATTICE_SHELL", "posix")
        patched.setattr("sys.stdout", printed)
        with suppress(SystemExit):
            run_line([WORKSPACE_OPTION, str(live.workspace), *line])
    return json.loads(printed.getvalue())


_PARTS = 4
"""How many cases share the commands, each with its own Host, so that they run side by side."""


@pytest.mark.proves("local_application.a_call_is_its_commands_line")
@pytest.mark.parametrize("part", range(_PARTS), ids=lambda part: f"part-{part + 1}")
def test_every_command_answers_a_call_as_it_answers_its_line(part: int, live, monkeypatch) -> None:
    """Each command there is, asked with nothing: what it reads, or what it refuses and why. Each
    prints whole, since where a bounded print cuts moves with the digits of its own timing."""
    apart = {}
    asked = sorted(tool_lines.names() - tool_lines.TERMINAL.keys() - _ONE_AT_A_TIME)
    for name in asked[part::_PARTS]:
        waits = ["--max-wait=32"] if tool_lines.waits(name, {}) else []
        scope = ["--family", "ACTIVITY"] if name == "schema show" else []
        line = _alike(_by_line(live, [*name.split(), "--view=full", *scope, *waits], monkeypatch))
        asks = {"view": "full", **({"max_wait": 32} if waits else {})}
        if scope:
            asks["schema_family"] = "ACTIVITY"
        if (call := _alike(_by_call(live, name, asks))) != line:
            apart[name] = [*_differs(call, line)]
    assert not apart, "\n".join(f"{name}: {one}" for name, one in apart.items())


@pytest.mark.proves("local_application.a_call_is_its_commands_line")
def test_a_call_is_given_and_refused_what_its_line_is(live, monkeypatch, tmp_path: Path) -> None:
    """A document, a person's own decision and their relayed words go the line's own way."""
    goal = {
        "title": "Positions",
        "objective": "Positions for a date.",
        "kind": "RESEARCH",
        "criteria": [{"criterion_id": "positions", "text": "The positions stand."}],
    }
    held = tmp_path / "goal.json"
    held.write_text(json.dumps(goal), encoding="utf-8")
    opened = _by_call(live, "goal open", {"goal_declaration": goal})
    typed = _by_line(live, ["goal", "open", "--file", str(held)], monkeypatch)
    # The Host reads the line's document as the one the call gave, and opens no second goal.
    assert (opened["status"], typed["status"]) == ("GOAL_SAVED", "REUSED_EXACT")
    assert opened["data"]["goal_id"] == typed["data"]["goal_id"]
    said = {"words": "yes, go on", "question_code": "network.daily_updates"}
    for name, fields, line in (
        ("network set", {"network_enabled": "true"}, ["--enabled", "true"]),
        (
            "network set",
            {"network_enabled": "true", "person_confirmation": said},
            [
                *("--enabled", "true", "--person-said", said["words"]),
                *("--question-code", said["question_code"]),
            ],
        ),
        ("decision answer", {}, []),
    ):
        call = _alike(_by_call(live, name, fields))
        assert call == _alike(_by_line(live, [*name.split(), *line], monkeypatch)), name
        assert call["failure_code"], call  # the line refuses it, so the call is refused as well


@pytest.mark.proves("local_application.a_call_is_its_commands_line")
@pytest.mark.parametrize(
    ("said", "deadline", "waited", "asked"),
    [
        pytest.param("500", 40, 32, 36, id="text-past-the-deadline"),
        pytest.param(500, 40, 32, 36, id="a-number-past-it"),
        pytest.param(3600, 60, 48, 54, id="longer-than-an-app-gives-a-call"),
        pytest.param("5", 40, 5, 36, id="less-than-the-deadline"),
        pytest.param(None, 30, 24, 27, id="nothing-said"),
        pytest.param("500", None, 45, 120, id="no-deadline"),
        pytest.param(None, None, 45, 120, id="neither"),
    ],
)
@pytest.mark.parametrize("own", [None, "500"], ids=["its-usual-time", "a-time-of-its-own"])
def test_what_a_call_does_ends_within_its_deadline(
    live, monkeypatch, said, deadline, waited, asked, own
) -> None:
    """Its wait and each request it sends, with the time either asks for or its usual one. The
    line is as its caller said it, so no step after it is cut to this call's time."""
    waits, requests, ran = [], [], []
    connect = client.loopback_connection

    def connected(port: int | None, timeout: float, deadline: float) -> Any:
        requests.append(timeout)
        return connect(port, timeout, deadline)

    def line(typed: list[str]) -> int:
        ran.append(typed)
        waits.append(client._deadline(None if said is None else float(said)) - monotonic())
        return run_line(typed)

    monkeypatch.setattr(client, "loopback_connection", connected)
    fields = {"task_id": str(uuid4()), "wait": True}
    fields |= {} if said is None else {"max_wait": said}
    fields |= {} if own is None else {"request_timeout": own}
    call = {"command": "task show", "fields": fields}
    call |= {} if deadline is None else {"deadline_seconds": deadline}
    mcp_stdio._command_call(
        "read",
        call,
        live.workspace,
        lambda _: nullcontext(),
        line=line,
        thread=None,
        served=None,
        arrived=monotonic(),
    )
    given = [word for word in ran[0] if word.startswith(("--max-wait", "--request-timeout"))]
    told = {"--max-wait": said, "--request-timeout": own}
    assert sorted(given) == [f"{flag}={value}" for flag, value in told.items() if value]
    assert waited / 2 < waits[0] <= waited
    most = float(own) if own and deadline is None else asked
    assert requests and all(most / 2 < seconds <= most for seconds in requests)


@pytest.mark.proves("local_application.a_call_is_its_commands_line")
def test_what_no_call_may_do_is_refused_with_the_way_on(live) -> None:
    """A terminal's work with its line, a change asked of `read` with the call of `run`, a command
    there is none of with the call that finds it, and a field there is none of with the form."""
    for name, fields, way in (
        ("serve", {}, " serve"),
        ("study show", {"output": "kept.json"}, " --output=kept.json"),
        ("doctor", {}, "native_setup doctor"),
    ):
        refused = _by_call(live, name, fields)
        assert refused["failure_code"] == tool_lines.TERMINAL_ONLY, refused
        assert way in refused["next_command"]
        assert tool_lines.turned(refused, tool_lines.Door()) == refused  # the line stays a line
    for name, fields in (
        ("network set", {"network_enabled": "true"}),
        ("workbench open", {"record": "R-1"}),  # it moves the page the person has open
        ("workbench link", {}),
    ):
        changed = _by_call(live, name, fields, "read")
        call = changed["next_requests"]["run"]["mcp_tool"]
        assert (changed["failure_code"], call["name"]) == (tool_lines.CALL_BY_RUN, "run"), name
    lost, wrong = (
        _by_call(live, *one) for one in (("study shew", {}), ("study show", {"nope": 1}))
    )
    assert lost["failure_code"] == wrong["failure_code"] == tool_lines.CALL_INVALID, (lost, wrong)
    asked = lost["next_requests"]["search_docs"]["mcp_tool"]["arguments"]
    assert asked == {"sentence": "study shew"}
    assert "study show" in lost["commands"] and lost["commands"].keys() >= {"study run"}, lost
    assert (wrong["card"]["command"], wrong["fields"][0]) == ("study show", "nope"), wrong
    other = str(live.workspace / "named workspace")
    for old, tool, fields, replacement, selected in (
        (
            "operation list",
            "read",
            {"package": "beta"},
            "strategy-book controls",
            {
                "strategy_package_id": "beta",
            },
        ),
        (
            "model judge",
            "run",
            {"strategy_file": "beta"},
            "strategy judge",
            {
                "strategy_file": "models/beta.py",
            },
        ),
    ):
        reply = mcp_stdio._command_answer(
            tool,
            {"command": old, "workspace": other, "fields": fields},
            live.workspace,
            lambda _: pytest.fail("the retirement refusal contacted the workspace"),
            line=lambda _: pytest.fail("the retirement refusal ran a command"),
            thread=None,
            served=None,
            arrived=monotonic(),
        )
        result = mcp_stdio._tool_result(reply, mcp_stdio._Resources(live.workspace), name=tool)
        answer = result.structured_content
        expected = tool_lines.call_named(replacement, {**selected, "workspace": other})
        assert result.is_error and answer["next_requests"]["replacement"] == expected
        mcp = expected["mcp_tool"]
        mcp_stdio.tool_request(mcp["name"], mcp["arguments"])
    for old, role in (("evidence refresh", "ANALYST"), ("review request", "CRO")):
        retired = _by_call(live, old, {}, "run")
        assert retired["failure_code"] == tool_lines.CALL_INVALID
        assert retired["detail"] == worded("local_client.bundle_preparation_after_retirement")
        assert retired["card"]["example"]["run"]["fields"]["agent_role"] == role
    public = {"operation": "STATUS", "task_id": str(uuid4())}
    internal = {"operation": "EVIDENCE_REFRESH", "update_task_id": str(uuid4())}
    for document in ({}, public, internal):
        arguments = {"command": "request", "fields": {"document": document}}
        mcp_stdio.tool_request("run", arguments)
        reply = mcp_stdio._command_answer(
            "run",
            arguments,
            live.workspace,
            lambda _: pytest.fail("retired request contacted its workspace"),
            line=lambda _: pytest.fail("retired request ran a command"),
            thread=None,
            served=None,
            arrived=monotonic(),
        )
        result = mcp_stdio._tool_result(reply, mcp_stdio._Resources(live.workspace), name="run")
        answer = result.structured_content
        assert result.is_error and answer["failure_code"] == tool_lines.CALL_INVALID
        assert answer["detail"] == worded("local_client.request_retired")
        offer = answer["next_requests"]["replacement"]["mcp_tool"]
        tool, arguments = offer["name"], offer["arguments"]
        mcp_stdio.tool_request(tool, arguments)
        if document is internal:
            assert (tool, arguments) == ("run", {"document": internal})
        elif document is public:
            assert _sent({"mcp_tool": offer}) == ("task show", {"task_id": public["task_id"]})
        else:
            assert tool_lines.asked(arguments) == ("schema show", {})


@pytest.mark.proves("local_application.a_call_is_its_commands_line")
@pytest.mark.parametrize(("length", "seen"), [(200, "7"), (30_000, "5")], ids=["whole", "cut"])
def test_a_members_next_wait_starts_before_what_its_answer_could_not_show(
    tmp_path: Path, length: int, seen: str
) -> None:
    """The floor's own cursor where each message addressed to it stands whole; else before the
    first that does not, so the next wait gives it again."""
    member = {"update_task_id": "0c1f", "committee_role": "PM", "committee_key": "k"}
    said = [
        {"id": f"M{n}", "role": "CRO", "kind": "REPLY", "text": "r" * size}
        for n, size in ((5, 20), (6, length), (7, 20))
    ]
    wait = "alphalattice committee wait --update 0c1f --role PM --key k --seen 7"
    body = {
        "status": "COMMITTEE_FLOOR",
        "seen": 7,
        "for_you": ["M5", "M6", "M7"],
        "messages": said,
        "next_commands": {"wait": wait},
    }
    sent = {"operation": "COMMITTEE_SUBMIT", **member, "committee_seen": 4}
    reply = mcp_stdio._OwnerReply(body, b"", "key", sent=sent)
    head = mcp_stdio._head("committee_submit", sent)
    resources = mcp_stdio._Resources(tmp_path)
    told = mcp_stdio._tool_result(reply, resources, head, name="committee_submit")
    call = told.structured_content["next_requests"]["wait"]["mcp_tool"]
    assert (call["name"], call["arguments"]["step"]["seen"]) == ("wait_task", seen)
    assert ("r" * length in json.dumps(told.structured_content)) is (seen == "7")
