"""A command as a call of the server's, and a call as its command.

The server's `read` and `run` take a command by its name and its fields. They run that command's own
line in this process, as the calling session, so what it sends, refuses and answers is the line's.
Every answer the server gives then has its next steps turned into calls (`turned`), read back from
the lines that print them by the command's own parser: nothing is sent and no store is opened.
"""

from __future__ import annotations

import argparse
import io
import json
import re
import shlex
from collections.abc import Callable, Collection, Mapping
from contextlib import suppress
from functools import partial
from pathlib import Path
from typing import Any, Final, NamedTuple

from alphalattice.interface.local_application import cli_contract, cli_invocation, command_forms
from alphalattice.interface.local_application.answer_heads import ASKS, at, leaves_open
from alphalattice.interface.local_application.cli_contract import (
    CONTROL_OPERATIONS,
    as_given,
    choices,
    command_table,
    join,
    model_judgment_fields,
    refusal_code,
    task_runs,
    tool_name,
    worded,
)
from alphalattice.interface.local_application.cli_invocation import WAIT_SECONDS as WAIT_SECONDS
from alphalattice.interface.local_application.cli_profile import (
    RETIRED_BUNDLE_ROLES,
    RETIRED_COMMANDS,
    RETIRED_MODEL_JUDGE,
    RETIRED_SELECTORS,
    LocalCommand,
    registered_commands,
)
from alphalattice.interface.local_application.command_forms import WITHHELD, Field
from alphalattice.interface.local_application.goals import whole_answers
from alphalattice.interface.local_application.portfolio_research_fields import judge_file_name
from alphalattice.interface.local_application.request_offers import STAND_IN, split
from alphalattice.interface.local_application.thin_cli import WORKSPACE_OPTION
from alphalattice.kernel.files import path_spelling, resolved_path

SERVER: Final = "alphalattice"
CALL_INVALID: Final = "local_client.call_invalid"
CALL_BY_RUN: Final = "local_client.call_by_run"
TERMINAL_ONLY: Final = "local_client.terminal_only"
TERMINAL: Final[Mapping[str, str]] = {
    "serve": "it holds its terminal; `serve_workspace` starts the Host where the app has it",
    "demo": "it holds its terminal",
    "demo show": "it holds its terminal",
    "backup restore": "it runs with the Host stopped",
    "plugin library": "it installs packages",
    "problem report": "it writes its file where the line says",
    "script run": "it runs a file of yours in its own shell",
    "tryout run": "it opens an example folder of its own",
}
"""The commands only a terminal can run, each with why."""
SETUP: Final[Mapping[str, str]] = {
    "doctor": "doctor",
    "setup": "configure",
    "install": "install-tool",
}
"""What an agent asks of the machine's own set-up, by the step of the module that has it: no
command here, and no call's, since it writes the settings this server was started by."""
_THE_CALLS_OWN: Final = {"goal": "goal", "max_wait": ""}
"""What each step says of the goal its line names, and by the call's own deadline."""
SEVERAL: Final[Mapping[str, Mapping[str, str]]] = {
    "first-use prepare": {
        "strategy_package_id": "package",
        "bundle_root": "dir",
        **dict.fromkeys(("objective", "target_date", "first_use_list", "new_research"), ""),
        **_THE_CALLS_OWN,
    },
    "strategy-book review": {
        "strategy_package_id": "package",
        "bundle_root": "dir",
        **_THE_CALLS_OWN,
    },
    "review continue": {
        "strategy_package_id": "package",
        "bundle_root": "dir",
        **_THE_CALLS_OWN,
    },
    "committee wait": {
        "update_task_id": "update",
        "committee_role": "role",
        "committee_key": "key",
        "committee_seen": "seen",
        **_THE_CALLS_OWN,
    },
}
"""The commands that send several requests, which a call waits on as `wait_task`'s step: what each
step says of the command's fields, by its name there; empty for one its goal holds already."""
_WAITS: Final = "committee wait"
"""The one of them that is a wait alone, whoever makes it."""
ANSWERS_AT: Final = "alphalattice://answers/"
"""Where this server keeps each long answer whole, for a call to read a part of."""
STAYS: Final[Mapping[str, str]] = {
    "data_root": "it opens another data root than this server's",
    "from_answer": "it reads the request from an answer kept in a file",
    "choices": "it reads the choices from a file",
    "saved_answer": "it reads an answer kept in a file; a call names one by its `resource_uri`",
    "primary_file": "it reads a file by its path; a call gives the document whole, as "
    "`bundle_submit` and `committee_submit` take an answer",
}
"""What a printed line may say that no call can, each with why: such a line stays a line, as one
of a `TERMINAL` command does, and no other line of a command's does. One that saves its answer
with `--output` is the same call without it: the server keeps each long answer whole."""
_SKETCH: Final = re.compile(r"<\w+: (\{.*\}) with ([\w, ]+)>", re.DOTALL)
"""A document a line begins for its reader: what its owner wrote, and the fields left to write."""
FILE_PATH: Final = "file"
"""What a line calls the path it reads a document from: a call's is read where its caller opened
the folder it stands in."""
RELAYED: Final = frozenset({"person_confirmation", "person_said", "asked"})
_READ_BY_ITS_OWN: Final = RELAYED | {"objective"}
"""The words that a command with no operation reads as an operation's fields are read."""
_AUTHORED: Final = re.compile(r"(?:.*[\\/])?(strategies|models)[\\/]([\w-]+)\.py")
"""A strategy's or a model's file by its path, whose name alone its command takes."""
_SYMBOLS: Final = re.compile(r"[A-Z0-9.^=-]{1,12}(?: *, *[A-Z0-9.^=-]{1,12})+")
_LINE_AT: Final = re.compile(r"<(?:their|your) words|person_confirmation")
_ABOUT_THE_QUESTION: Final = {
    "person_confirmation.question": "you: the one-line question as you asked it",
    "person_confirmation.question_code": "you: the code of the question you asked",
}
"""What the agent says of the question it asked the person, beside their own words."""
_PIPED: Final = re.compile(r"^& \{ \$OutputEncoding = .*?; '((?:[^']|'')*)' \| .*request --file -")


def command_of(name: str) -> argparse.ArgumentParser | None:
    """A command's own parser, by its words; None for a name that is no command."""
    parser = command_forms.grammar().parser(frozenset({name.partition(" ")[0]}))
    return command_forms.parser_of(parser, name)


def fields_of(name: str) -> dict[str, Field]:
    """What the command\'s parser declares."""
    return command_forms.fields_of(name, command_of(name))


def named_command(words: str) -> str | None:
    """The most specific catalogued command at the start of the call."""
    parts = words.split()
    known = names()
    return next(
        (
            name
            for count in range(min(len(parts), 2), 0, -1)
            if (name := " ".join(parts[:count])) in known
        ),
        None,
    )


def local_row(name: str) -> LocalCommand | None:
    """The row of a command that composes its own requests; None for one that sends one."""
    noun, _, verb = name.partition(" ")
    return registered_commands().local.get((noun, verb))


def effect_of(name: str) -> str:
    """What a command leaves behind, as the registry says it of each of its operations."""
    table = command_table()
    if operations := table["commands"].get(name):
        kinds = {
            "adds" if op in table["adds"] else "reads" if op in table["reads"] else "changes"
            for op in operations
        }
        return next(kind for kind in ("changes", "adds", "reads") if kind in kinds)
    row = local_row(name)
    return "reads" if name == "search docs" else "changes" if row is None else str(row.effect)


def keeps(name: str, given: Mapping[str, Any]) -> bool:
    """Whether a command as given leaves more behind than the program's own count of looks: what
    the registry calls a change, or an addition under a name the person gives it."""
    effect = effect_of(name)
    return effect == "changes" or (effect == "adds" and given.get("save_as") is not None)


ASKING: Final = frozenset(
    {
        "cpu-budget set",
        "data fetch",
        "data take",
        "decision answer",
        "evidence quote",
        "evidence search",
        "evidence-consent set",
        "host stop",
        "network set",
        "problem report",
        "strategy check",
        "task cancel",
        "usage-reading set",
        "workbench open",
    }
)
"""The commands that change something for a question or the program alone, and begin no work."""


def works(name: str, given: Mapping[str, Any]) -> bool:
    """Whether a command begins or goes on with a project's own work: it keeps something, and not
    for a question alone."""
    return keeps(name, given) and name not in ASKING


def persons_own(name: str) -> bool:
    """Whether a command does what the person alone decides: the registry says so of one of its
    operations, or its own row asks them."""
    table, row = command_table(), local_row(name)
    decided = any(op in table["person_only"] for op in table["commands"].get(name, ()))
    return decided or (row is not None and row.asks)


_OF_ONE_THAT_STANDS: Final = frozenset({"backup restore", "host stop", "recovery run", "serve"})
"""The commands that are for a workspace or a Host that is there already, or that make one."""


def finds_its_folder(name: str) -> bool:
    """Whether a command that names no workspace goes to the one that stands where it was called,
    and opens a project's first where none stands. What the person alone decides asks which one is
    meant, as does a command nobody knows and one that means a workspace already there."""
    return name in names() and not persons_own(name) and name not in _OF_ONE_THAT_STANDS


def asked(arguments: Mapping[str, Any]) -> tuple[str, dict[str, Any]]:
    """The command a call names, by its words alone, and the fields it gives. A command asked for
    its help, or for its schema in the same breath, is the one that shows it."""
    words = " ".join(str(arguments["command"]).split()).removeprefix("alphalattice ")
    given = {**(arguments.get("fields") or {})}
    if words.endswith((" --help", " -h")):
        words = f"schema show {words.rpartition(' ')[0]}"
    if words.startswith("schema show ") and not {"command", "operation_name"} & given.keys():
        given["operation_name"] = words.removeprefix("schema show ")
        words = "schema show"
    return words, given


def hands_a_table(arguments: Mapping[str, Any]) -> bool:
    """Whether a call hands `strategy check` a table that is there: a question, which keeps nothing
    of the caller's and needs no workspace before it."""
    if "command" not in arguments:
        return False
    words, given = asked(arguments)
    named = [one for one in given.values() if isinstance(one, str) and one.lower().endswith(".csv")]
    return words == "strategy check" and any(_file_named(one, [Path.cwd()]) for one in named)


def _file_named(value: str, roots: Collection[Path]) -> Path | None:
    """The file a call names, from the folders its caller opened; None where it names none, as a
    document of one line does."""
    with suppress(OSError, ValueError):
        paths = [(root / value).resolve() for root in roots]
        return next((path for path in paths if path.is_file()), None)
    return None


def settled(name: str, given: Mapping[str, Any], roots: Collection[Path] = ()) -> dict[str, Any]:
    """The fields by their own names, where what was given has one reading: a field by the name its
    option has, the one field still needed under a name of the same meaning, a document's parts
    without it, and a value in another writing of itself. A person's yes is never read into one.
    A path is its document's where it names a file from the `roots` (`documents_read`)."""
    given = cli_contract.reconcile_sql(cli_contract.SQL_COMMANDS.get(name), dict(given))
    if name == "strategy judge":
        given = judge_file_name(given)
    own = fields_of(name)
    by_option = {
        one.option[2:].replace("-", "_"): field for field, one in own.items() if one.option
    }
    if name == "schema show" and "operation_name" not in given:
        by_option["command"] = "operation_name"

    document = by_option.get(FILE_PATH)
    a_path = document is not None and own[document].document  # else the option names a value

    def own_name(key: str, value: Any) -> str:
        if a_path and key == FILE_PATH and isinstance(value, str):
            return key if _file_named(value, roots) is None else str(document)
        said = key.replace("-", "_")
        return said if said in own else by_option.get(said, key)

    fields = {own_name(key, value): value for key, value in given.items()}
    if FILE_PATH in fields:  # a path that names no file here, which stays one
        return fields
    by_place = [key for key, one in own.items() if not one.option]
    needed = command_forms.required_of(name, own) or by_place  # its one thing may be left out
    missing = [key for key in needed if key not in fields]
    unknown = [key for key in fields if key not in own and key not in RELAYED]
    if len(missing) == 1 and unknown:
        (wanted,) = missing
        if own[wanted].document and len(unknown) == len(fields) and len(fields) > 1:
            fields = {wanted: {**fields}}
        elif len(unknown) == 1 and _means(name, unknown[0], fields[unknown[0]], wanted, own):
            fields[wanted] = fields.pop(unknown[0])
    return {
        key: _written_so(own[key], value, judgment=key == "strategy_file") if key in own else value
        for key, value in fields.items()
    }


def _means(name: str, said: str, value: Any, wanted: str, own: Mapping[str, Field]) -> bool:
    """Whether a field that is not the command's is the one it still needs, by another name."""
    if own[wanted].document:
        return isinstance(value, Mapping)
    if isinstance(value, Mapping):
        return False
    if own[wanted].option or wanted not in command_forms.required_of(name, own):
        return _words_of(said) <= _words_of(f"{wanted} {own[wanted].words}")
    noun = name.partition(" ")[0]
    beside = (fields_of(one) for one in names() if one.partition(" ")[0] == noun and one != name)
    alone = {key for fields in beside for key, one in fields.items() if not one.option}
    return said in alone or _words_of(said) <= _words_of(f"{wanted} {own[wanted].words}")


def _words_of(text: str) -> set[str]:
    return {word.rstrip("s") for word in re.findall(r"[a-z]+", text.lower().replace("_", " "))}


def _written_so(field: Field, value: Any, *, judgment: bool = False) -> Any:
    """A value in the writing its field takes: a file by its name, a list given as one text."""
    if isinstance(value, list):
        return [_written_so(field, one, judgment=judgment) for one in value]
    if not isinstance(value, str):
        return value
    if field.switch and value.lower() in ("true", "false"):
        return value.lower() == "true"
    if named := _AUTHORED.fullmatch(value):
        return f"{named[1]}/{named[2]}.py" if judgment else named[2]
    if (field.many or field.repeated) and _SYMBOLS.fullmatch(value):
        return [one.strip() for one in value.split(",")]
    return value


def only_terminal(name: str, fields: Mapping[str, Any]) -> str | None:
    """Why no call may do this, or None: the command holds a terminal, or a field names a file of
    the caller's. A wait longer than an app gives a call ends with the call, which has started its
    work and answers with its Task and the wait that goes on."""
    if name in TERMINAL:
        return TERMINAL[name]
    own = command_of(name)
    kept = {
        one.lstrip("-").replace("-", "_")
        for action in (own._actions if own else ())
        if action.dest in WITHHELD
        for one in (action.dest, *action.option_strings)
    }
    if held := sorted(kept & fields.keys()):
        return f"{', '.join(held)} is the command line's own"
    if not str(fields.get("saved_answer", ANSWERS_AT)).startswith(ANSWERS_AT):
        return STAYS["saved_answer"]
    return None


def wait_asked(fields: Mapping[str, Any]) -> float | None:
    """The seconds a line or a call asks to wait, as a number or its text; None where it asks for
    none, or says no number, which the line refuses."""
    said = fields.get("max_wait")
    with suppress(ValueError):
        return float(said) if isinstance(said, int | float | str) else None
    return None


def stops(name: str) -> bool:
    """Whether a command stops or cancels work, so that it waits behind none."""
    return not CONTROL_OPERATIONS.isdisjoint(command_table()["commands"].get(name, ()))


def unknown_fields(name: str, fields: Mapping[str, Any]) -> list[str]:
    """The fields the command does not take."""
    return sorted(fields.keys() - fields_of(name).keys() - {"person_confirmation"})


def waits(name: str, fields: Mapping[str, Any]) -> bool:
    """Whether the line would go on waiting past one call, so that a call says how long."""
    row = local_row(name)
    follows = (row is not None and bool(row.agent)) or name in ("activity wait", "road run")
    return "max_wait" in fields_of(name) and (follows or fields.get("wait") is True)


def line_of(name: str, fields: Mapping[str, Any], scratch: Path | None) -> list[str]:
    """The line a call stands for. A document of text, or an answer kept whole, goes by a file in
    `scratch`, or for a line the person is to type, by a place to fill."""
    own = fields_of(name)
    after: list[str] = []
    last: list[str] = []
    printed = scratch is None and bool(command_table()["commands"].get(name))

    def spelled(given: str, text: str) -> str:
        """A text as a line that is typed gives it; a call's stands as it came (`Call.typed`)."""
        named = printed or (scratch is None and given in _READ_BY_ITS_OWN)
        return as_given(text) if named else text

    for given, value in fields.items():
        if value is None:
            continue
        if given == "person_confirmation" and isinstance(value, Mapping):
            if printed and "words" in value and value["words"] is None:
                value = {**value, "words": "<their words>"}
            after += _relayed(value, spelled)
            continue
        one = own.get(given) or Field(f"--{given.replace('_', '-')}")
        if one.switch:
            after += [one.option] if value is True else []
        elif given == "saved_answer" and isinstance(value, Mapping) and scratch is not None:
            path = scratch / "answer.json"
            path.write_text(_text(value), encoding="utf-8")
            after += [one.option, str(path)]
        elif one.document and isinstance(value, str):
            if scratch is None:
                after += [one.option, f"<a file that holds the {given}>"]
                continue
            path = scratch / f"{given}.yaml"
            path.write_text(value, encoding="utf-8")
            after += [one.option, str(path)]
        elif isinstance(value, list | tuple) and one.repeated:
            after += [f"{one.option}={_text(each)}" for each in value]
        elif isinstance(value, list | tuple) and one.many:
            texts = [_text(each) for each in value]
            after += [one.option, *texts] if one.option else []
            last += [] if one.option else texts
        elif one.option:
            after.append(f"{one.option}={spelled(given, _text(value))}")
        else:
            last.append(spelled(given, _text(value)))
    ends = ["--", *last] if any(one.startswith("-") for one in last) else last
    return [*name.split(), *after, *ends]


def _text(value: object) -> str:
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


def _relayed(confirmation: Mapping[str, Any], spelled: Callable[[str, str], str]) -> list[str]:
    """A person's yes as the line relays it: their words, and the question they answered."""
    told = {
        "--person-said": confirmation.get("words"),
        "--asked": confirmation.get("shown") or confirmation.get("question"),
        "--question-code": confirmation.get("question_code"),
        "--question-id": confirmation.get("question_id"),
        "--repeat": confirmation.get("nonce"),
    }
    said = {option: str(one) for option, one in told.items() if one is not None}
    return [f"{option}={spelled('person_said', one)}" for option, one in said.items()]


def run_line(
    line: list[str],
    environment: Mapping[str, str],
    run: Callable[[list[str]], int],
    *,
    deadline: float | None,
    arrived: float,
) -> tuple[dict[str, Any], bytes | None]:
    """Run a line in this process as the session `environment` names, and give what it printed and
    its whole answer, as `--output` would have saved it. Its lines are quoted for one shell
    whichever the machine has, since they are read back here. It ends within its call's `deadline`,
    counted from when that `arrived`."""
    out, err, whole = io.StringIO(), io.StringIO(), list[bytes]()
    named = {**environment, "ALPHALATTICE_SHELL": "posix"}
    call = cli_invocation.Call(Path.cwd(), named, out, err, whole=whole, typed=True)
    scope = cli_invocation.CLI_CALL.set(call.within(deadline, arrived))
    try:
        with suppress(SystemExit):  # a line refused as unreadable has printed its answer
            run(line)
    finally:
        cli_invocation.CLI_CALL.reset(scope)
    printed = out.getvalue()
    try:
        answer = json.loads(printed)
    except ValueError:  # a command that prints plain lines
        answer = {"status": "PRINTED", "lines": printed.splitlines()}
    return answer, whole[0] if whole else None


# ---- the next steps of an answer ----


_OFFERS: Final = frozenset(
    {
        *("next_command", "continuation", "next_commands", "next_templates", "next_requests"),
        *("ask_now", "if_answered_here"),
    }
)
"""The parts of an answer that say its next steps, each turned where it stands."""


_JUDGED: Final = frozenset({"person_confirmation", "goal_submission"})
"""The documents whose every null is for their sender to write: a yes, and a goal's judgment."""
_ANY_COMMAND: Final = ("read", "run")
"""The tools that take any command by its words."""
GOES_WHERE_NAMED: Final = frozenset({*_ANY_COMMAND, "wait_task"})
"""The tools whose call goes to the workspace it names. `resolve_data_issue` takes a person's grant,
so it names one only to say again which workspace the connection's own gave way to."""
_GOES_ON: Final = ("next", "continue", "again")
"""The names an answer's own next step has."""


class Door(NamedTuple):
    """Where an answer came from, and where a call that names no workspace goes."""

    acting: Path | None = None
    default: Path | None = None
    unasked: bool = True
    """Whether a command of several requests goes on as the step an open first use covers; else as
    a `run`, which the app asks the person about."""
    goal: str | None = None
    """The goal the answered call named: a printed line says it again, and a bare request cannot."""
    bound: bool = True
    """Whether the session is bound to `default`; else it is what an unbound call falls back on,
    which may be another by the time a wait goes on."""

    def named(self, said: str | None, *, waits: bool = False) -> dict[str, str]:
        """The workspace a call names: the line's own, or this answer's, where a call without one
        would go elsewhere, or where it `waits` on and no binding keeps it there."""
        at = self.acting if said is None else Path(said)
        falls = self.default if self.bound or not waits else None
        if at is None or (falls and resolved_path(at) == resolved_path(falls)):
            return {}
        return {"workspace": str(at)}


def turned(answer: Mapping[str, Any], door: Door) -> dict[str, Any]:
    """The answer with each next step a call can take in `next_requests`, as that call, in place of
    the line or request that said it. A step no call can take stays as it was. A template still
    awaiting the person's words keeps its place. Open work is offered beside its list."""
    told = {**answer}
    if told.get("failure_code") == TERMINAL_ONLY:
        return told  # its line is the way on
    if told.get("failure_code") == "goal.closed_open_a_follow_up":
        door = door._replace(goal=None)  # as the command prints it: the way on is not that goal's
    calls: dict[str, Any] = {}

    def hold(name: str, call: dict[str, Any]) -> None:
        if call in calls.values():
            return
        if _same_step(call, said := calls.get(name)):
            assert said is not None
            # The one that says its goal; else a tool of its own, where one of the two has it.
            if not _goal_of(said) and (_goal_of(call) or said["mcp_tool"]["name"] in _ANY_COMMAND):
                calls[name] = call
            return
        calls[name if said is None else f"{name}_{len(calls)}"] = call

    def moved(name: str, offer: Any) -> bool:
        call = _offered(offer, door)
        if call is not None:
            hold(name, call)
        return call is not None

    bare: list[dict[str, Any]] = []  # what a yes sends, which is refused without their words
    if isinstance(put := told.get("person_questions"), list):
        told["person_questions"] = [_answered(one, door, bare) for one in put]
    for key in ("next_commands", "next_requests"):
        if bare and isinstance(ways := told.get(key), Mapping):
            told[key] = {
                name: way for name, way in ways.items() if _offered(way, door) not in bare
            } or None
    for key, name in (("next_command", "next"), ("continuation", "continue")):
        if key in told and moved(name, told[key]):
            told[key] = None
    for key, before in (("ask_now", ""), ("if_answered_here", "if_answered_here_")):
        if isinstance(asks := told.get(key), list):
            told[key] = [
                one if isinstance(one, str) else _asked(one, moved, before)
                for one in asks
                if not (isinstance(one, str) and moved("relay", one))
            ]
    for key in ("next_commands", "next_templates", "next_requests"):
        ways = told.get(key)
        if isinstance(ways, list):
            told[key] = [one for one in ways if not moved("next", one)] or None
        elif isinstance(ways, Mapping):
            order = sorted(
                ways, key=lambda name: name not in _GOES_ON
            )  # its next one keeps its name
            kept = {}
            for name in order:
                if name == "relay" and name in calls:
                    continue
                call = _offered(ways[name], door)
                if call is None:
                    kept[name] = ways[name]
                elif key == "next_templates" and any(
                    field == "person_confirmation" or field.startswith("person_confirmation.")
                    for field in (call.get("to_give") or ())
                ):
                    kept[name] = call
                else:
                    hold(name, call)
            told[key] = kept or None
    open_work = told.get("intents")
    for intent in open_work if isinstance(open_work, list) else ():
        if not isinstance(intent, Mapping):
            continue
        flow = str(intent.get("flow")).lower()
        for name, way in (turned(intent, door).get("next_requests") or {}).items():
            if "mcp_tool" in way:
                hold(flow if name == "next" else f"{flow}_{name}", way)
    for key, value in told.items():
        if key not in _OFFERS:
            told[key] = _within(value, door, calls)
    if calls:
        told.pop("their_words", None)  # what a shell does to a line, which a call never meets
        first = {name: calls[name] for name in _GOES_ON if name in calls}  # what it goes on by
        told["next_requests"] = {**first, **calls, **(told.get("next_requests") or {})}
    return told


def _within(value: Any, door: Door, above: Mapping[str, Any]) -> Any:
    """A part of an answer with its own next steps as calls, less those that stand above it."""
    if isinstance(value, list):
        return [_within(one, door, above) for one in value]
    if not isinstance(value, Mapping):
        return value
    part = turned(value, door)
    if isinstance(ways := part.get("next_requests"), Mapping):
        left = {name: way for name, way in ways.items() if way not in above.values()}
        part["next_requests"] = left or None
    return part


def _goal_of(offer: Mapping[str, Any]) -> str | None:
    """The goal an offered call names; None where it goes to its session's own."""
    given = offer["mcp_tool"]["arguments"]
    goal: str | None
    if "document" in given:
        goal = given["document"].get("goal_id")
    else:
        goal = (given.get("fields") or given.get("step") or given).get("goal")
    return goal


def _same_step(call: Mapping[str, Any], said: Mapping[str, Any] | None) -> bool:
    """Whether two offers of one name are one step, its line and its request: the same command of
    the same workspace with the same fields, an id as the compact view shortens it among them. A
    goal only one of them names is that step's; two goals are two steps."""
    from alphalattice.interface.local_application.client import (  # lazy: a line's own client
        one_reference,
    )

    def told(offer: Mapping[str, Any]) -> tuple[str, dict[str, Any]]:
        name, given = offer["mcp_tool"]["name"], offer["mcp_tool"]["arguments"]
        if name in _ANY_COMMAND and "command" in given:
            at = {"workspace": given["workspace"]} if "workspace" in given else {}
            name, given = tool_name(given["command"]), {**given.get("fields", {}), **at}
        if "step" in given:
            given = {**given, **given["step"], "step": None}
        return name, {key: value for key, value in given.items() if key != "goal"}

    def alike(one: Any, other: Any, key: str = "") -> bool:
        if isinstance(one, Mapping) and isinstance(other, Mapping):
            return one.keys() == other.keys() and all(alike(one[k], other[k], k) for k in one)
        if isinstance(one, list) and isinstance(other, list):
            return len(one) == len(other) and all(map(partial(alike, key=key), one, other))
        return bool(one == other) or one_reference(key, one, other)

    if said is None:
        return False
    (one, fields), (other, held) = told(call), told(said)
    goals = _goal_of(call), _goal_of(said)
    return one == other and alike(fields, held) and (None in goals or alike(*goals, "goal_id"))


def unprinted(whole: Mapping[str, Any], door: Door, printed: bool) -> dict[str, Any]:
    """The calls a command's whole answer holds and its print does not: those that relay each
    answer the person may give, whose question it prints in its words alone, and every other where
    the print offers none."""
    ways = {} if printed else turned(whole, door).get("next_requests") or {}
    for path in (*ASKS, "first_use.if_answered_here"):
        if asks := at(whole, path):
            told = turned({path.rpartition(".")[2]: asks}, door)
            return {**ways, **(told.get("next_requests") or {})}
    return ways


def documents_read(
    name: str, fields: Mapping[str, Any], roots: list[Path]
) -> tuple[dict[str, Any], str | None]:
    """The fields of a call whose document is named by a file, with what that file holds; and the
    file's name where it stands in none of the `roots`, which this server does not read. A caller
    has a file in the folder it opened, and a line would have read it there.

    Raises:
        LocalResearchClientError: The file is larger than a request may be, or is no text.
    """
    own, found = fields_of(name), {**fields}
    for field, value in fields.items():
        one = own.get(field)
        if one is None or not one.document or not isinstance(value, str) or "\n" in value:
            continue
        if (file := _file_named(value, roots)) is not None:
            if not any(path_spelling(file).is_relative_to(resolved_path(each)) for each in roots):
                return found, value
            from .client import _text  # lazy: a file-valued field, as a line reads it

            found[field] = _text(file).removeprefix("\ufeff")
    return found, None


def asked_again(
    name: str,
    fields: Mapping[str, Any],
    answer: dict[str, Any],
    read: Callable[[dict[str, str]], dict[str, Any]],
) -> dict[str, Any]:
    """A refusal of a person's yes with the question it answers, whose answers are whole calls
    (`_answered`), and the fields of this call that are not as offered. `read` gives
    the whole answer of `decision list`. A decision with no question of ours gets the same call
    again, with a place for the question and for the person's words."""
    code, operations = refusal_code(answer) or "", command_table()["commands"].get(name, ())
    sent = _confirmed(fields)
    if answer.get("person_questions"):
        return answer
    if code.endswith("human_confirmation_required") and len(operations) == 1:
        own = {key: value for key, value in fields.items() if key in fields_of(name)}
        request = {"operation": operations[0], **own}
        return {**answer, "person_questions": [{"words": None, "request": request}]}
    if not sent and name != "decision answer":
        return answer
    listed = read({}).get("decisions") or ()
    given = [str(sent.get("question_id") or ""), str(fields.get("decision_id") or "")]
    ids = [str(row["decision_id"]) for row in listed if row.get("kind") == "PERSON_QUESTION"]
    meant = [one for one in ids if any(each and one.startswith(each) for each in given)] or ids
    questions = [
        question
        for one in meant
        for question in read({"decision_id": one}).get("person_questions") or ()
        if name == "decision answer"
        or any(
            each["operation"] in operations
            for requests in whole_answers(question).values()
            for each in requests
        )
    ]
    if not questions:
        return answer
    differs = _not_as_offered({**fields, "person_confirmation": sent}, operations, questions)
    told = str(worded("person_confirmation.as_offered"))
    return {
        **answer,
        **({"not_as_offered": differs} if differs else {}),
        "detail": f"{answer.get('detail') or ''} {told}".strip(),
        "person_questions": questions,
    }


def _confirmed(fields: Mapping[str, Any]) -> dict[str, Any]:
    """The person's yes a call carries, whether as its document or by a line's own names."""
    said = fields.get("person_confirmation")
    if isinstance(said, Mapping):
        return {**said}
    names = {"question": "person_asked", "question_code": "person_question_code"}
    by_name = {key: fields.get(names.get(key, key)) for key in (*names, "question_id")}
    told = {"words": said, **by_name}
    return {key: value for key, value in told.items() if value is not None}


def _not_as_offered(
    sent: Mapping[str, Any], operations: Collection[str], questions: list[dict[str, Any]]
) -> list[str]:
    """The fields of a refused call that differ from the offered request nearest to it."""

    def differs(offered: Mapping[str, Any]) -> list[str]:
        relay, given = offered["person_confirmation"], sent["person_confirmation"]
        return [
            *(
                key
                for key, value in offered.items()
                if key not in ("operation", "person_confirmation") and sent.get(key) != value
            ),
            *(
                f"person_confirmation.{key}"
                for key, value in relay.items()
                if value is not None and given.get(key) != value
            ),
        ]

    offers = [
        differs(each)
        for question in questions
        for requests in whole_answers(question).values()
        for each in requests
        if each["operation"] in operations
    ]
    return min(offers, key=len, default=[])


def _answered(question: Any, door: Door, bare: list[dict[str, Any]]) -> Any:
    """A question for the person with each answer they may give as the calls that relay it, whole
    but for their own words, in place of the directions for a line's flags; as it stands where
    this server knows no answer to it. `bare` takes each of those calls without its words."""
    if not isinstance(question, Mapping) or not (answers := whole_answers(question)):
        return question
    ways = {name: [call_of(each, door) for each in sent] for name, sent in answers.items()}
    if any(None in calls for calls in ways.values()):
        return question
    for sent in answers.values():
        for each in sent:
            alone = {key: value for key, value in each.items() if key != "person_confirmation"}
            if (call := call_of(alone, door)) is not None:
                bare.append(call)
    page = (
        [str(worded("person_question.on_the_page")).format(question_id=question["question_id"])]
        if question.get("on_the_page")
        else []
    )
    left = ("way_on", "request", "catalog_hash")
    return {
        **{key: value for key, value in question.items() if key not in left},
        "how": " ".join([*page, str(worded("person_question.by_a_call"))]),
        **ways,
    }


def _asked(
    question: Mapping[str, Any], moved: Callable[[str, Any], bool], before: str
) -> dict[str, Any]:
    """What the person is asked, less the lines that relay each answer they may give: each is a
    call named by that answer."""
    yes, no, but = "relay_yes", "relay_no", question.get("yes_but") or {}
    relays = question.get("relay") or ()
    lines = [
        *((name, line) for name, each in zip((yes, no), relays, strict=False) for line in each),
        *((f"{yes}_but_{name}", line) for name, line in but.items()),
    ]
    stay = [line for name, line in lines if not moved(before + name, join(line, "posix"))]
    if stay:
        return {**question}
    return {key: value for key, value in question.items() if key not in ("relay", "yes_but")}


def _offered(offer: Any, door: Door) -> dict[str, Any] | None:
    if isinstance(offer, str):
        return as_call(offer, door)
    if not isinstance(offer, Mapping):
        return None
    request = offer.get("request")
    if isinstance(line := offer.get("command"), str):
        call = as_call(line, door)
        if call is None and isinstance(request, Mapping):
            call = call_of(request, door)
    else:
        call = call_of(request if isinstance(request, Mapping) else offer, door)
    beside = {k: v for k, v in offer.items() if k in ("detail", "about", "when", "condition")}
    return None if call is None else {**beside, **call}


def fitted(answer: Mapping[str, Any], leads: tuple[str, ...], room: int) -> dict[str, Any]:
    """The answer with as many of its calls as `room` holds, and at least one; the others are
    counted. The wait of a Task that runs is held first, then a step it names as its own and the
    person's reply, then those its command goes on by, or, where what may follow is a choice
    (`leaves_open`), each by its name."""
    ways = answer.get("next_requests")
    if not isinstance(ways, Mapping):
        return {**answer}
    choice = leaves_open(answer, answer)
    waits = ("wait",) if task_runs({**answer}) else ()
    first = (*waits, *_GOES_ON, "relay_yes", "relay_no", *(() if choice else leads))
    order = {name: place for place, name in enumerate(first)}
    kept: dict[str, Any] = {}
    for name in sorted(ways, key=lambda one: (order.get(one, len(order)), one if choice else "")):
        if not kept or len(json.dumps({**kept, name: ways[name]})) <= room:
            kept[name] = ways[name]
    left = len(ways) - len(kept)
    return {**answer, "next_requests": kept, **({"next_left": {"count": left}} if left else {})}


def as_call(line: str, door: Door) -> dict[str, Any] | None:
    """A printed line as the call that does the same; None for one only a terminal can run, one
    that names a file, and any other text."""
    if piped := _PIPED.match(line):
        with suppress(ValueError):
            return call_of(json.loads(piped[1].replace("''", "'")), door)
        return None
    parts = split(line, "posix") or split(line, "powershell")
    if parts is None:
        with suppress(ValueError):
            parts = shlex.split(line)
    nouns = {name.partition(" ")[0] for name in names() | RETIRED_COMMANDS.keys()}
    start = next((i for i, part in enumerate(parts or ()) if part in nouns), None)
    if parts is None or start is None:
        return None
    before, after = parts[:start], parts[start:]
    pair = " ".join(after[:2])
    old = pair if pair in RETIRED_COMMANDS else after[0]
    if old in RETIRED_SELECTORS:
        translated = retired_selector_line(old, before, after[2:])
        if translated is None:
            return None
        successor, selected_fields, _ = translated
        return _call(successor, selected_fields, door)
    if replacement := RETIRED_COMMANDS.get(old):
        if replacement.startswith("tool:"):
            return None  # embedded legacy requests were read above; files belong to the caller
        after = [*replacement.split(), *after[len(old.split()) :]]
    if old == "goal schema":
        after.insert(2, "goal")
    name = next((one for one in (" ".join(after[:2]), after[0]) if one in names()), "")
    if not name or name in TERMINAL:
        return None
    fields = _read_back(name, [*_options(before), *after])
    if fields is None:
        return None
    if role := RETIRED_BUNDLE_ROLES.get(old):
        fields["agent_role"] = role
        fields.setdefault("bundle_directory", None)
    wait = wait_asked(fields)
    return _call(name, fields, door) if wait is None or wait > 0 else None


def names() -> set[str]:
    """Every command by its words."""
    local = {" ".join(words) for words in registered_commands().local}
    return {*command_table()["commands"], *local, *TERMINAL, "search docs"}


def _options(before: list[str]) -> list[str]:
    """What a line says before its command, from its first option on that any command takes: the
    program, and what its own launcher is told, is not read."""
    known = {WORKSPACE_OPTION, "--goal", "--view", "--request-timeout", "--lang", "--data-root"}
    return before[
        next((i for i, part in enumerate(before) if part.partition("=")[0] in known), len(before)) :
    ]


def _read_back(name: str, line: list[str]) -> dict[str, Any] | None:
    """The fields of what a line says to its command, as that command's own parser reads it; None
    where it does not take the line, or the line reads a file."""
    given = command_forms.grammar().read_line(line)
    if given is None or (STAYS.keys() - {"primary_file"}) & given.keys():
        return None
    own = fields_of(name)
    found = {key: value for key, value in given.items() if key in own}
    if (document := given.get("primary_file")) is not None:
        documents = [key for key, one in own.items() if one.document]
        try:
            told = _begun(document)
            if told is None:
                told = document if STAND_IN.fullmatch(document) else json.loads(document)
        except ValueError:
            return None
        kinds = command_table()["types"]
        kind = "object" if isinstance(told, dict) else "array"
        found[next((key for key in documents if kind in kinds.get(key, ())), documents[0])] = told
    return found


def _begun(document: str) -> dict[str, Any] | None:
    """A document its owner began, with what is left to write in it as a place to fill."""
    if (sketch := _SKETCH.fullmatch(document)) is None:
        return None
    return {**json.loads(sketch[1]), **{name: f"<{name}>" for name in sketch[2].split(", ")}}


def retired_selector_line(
    old: str, before: list[str], arguments: list[str]
) -> tuple[str, dict[str, Any], list[str]] | None:
    """Read a retired selector with the surviving command's reader, keeping the line's scope."""
    if old == "operation list":
        remaining, selection = _retired_operation_options(arguments)
        name, chosen = operation_list_replacement(selection)
        argv = [*_options(before), *line_of(name, chosen, None), *remaining]
    else:
        name = RETIRED_COMMANDS[old]
        argv = [*_options(before), *name.split(), *arguments]
    fields = _read_back(name, argv)
    if fields is None:
        return None
    if old == RETIRED_MODEL_JUDGE:
        fields = model_judgment_fields(fields)
        argv = line_of(name, fields, None)
    return name, fields, argv


def _retired_operation_options(arguments: list[str]) -> tuple[list[str], dict[str, str]]:
    """Read the legacy operation list selectors, leaving the common options as printed."""
    parser = argparse.ArgumentParser(add_help=False, allow_abbrev=False, exit_on_error=False)
    parser.add_argument("--schema-operation")
    parser.add_argument("--package", dest="strategy_package_id")
    try:
        selected, remaining = parser.parse_known_args(arguments)
    except argparse.ArgumentError:
        return arguments, {}
    return remaining, {key: value for key, value in vars(selected).items() if value is not None}


def operation_list_replacement(request: Mapping[str, Any]) -> tuple[str, dict[str, Any]]:
    """The named read for the selection an old operation list made."""
    scope = {key: request[key] for key in command_forms.COMMON_FIELDS if key in request}
    if selected := request.get("schema_operation"):
        return "schema show", {**scope, "operation_name": [selected]}
    if selected := request.get("operation_name"):
        return "schema show", {**scope, "operation_name": selected}
    if package := request.get("strategy_package_id") or request.get("package"):
        return "strategy-book controls", {**scope, "strategy_package_id": package}
    return "schema show", scope


def call_of(request: Mapping[str, Any], door: Door) -> dict[str, Any] | None:
    """A request the owner offers as the call that sends it; None for one no command has."""
    if "mcp_tool" in request:
        return _placed(request, door)
    operation = request.get("operation")
    if operation == "GOAL_SCHEMA":
        return _call("schema show", {"operation_name": ["goal"]}, door)
    if operation == "OPERATION_LIST":
        name, fields = operation_list_replacement(request)
        return _call(name, fields, door)
    named = {op: name for name, ops in command_table()["commands"].items() for op in ops}
    if operation not in named:
        if operation not in command_table()["internal"]:
            return None
        return {
            "mcp_tool": {
                "server": SERVER,
                "name": "run",
                "arguments": {"document": dict(request), **door.named(None)},
            }
        }
    fields = cli_contract.reconcile_sql(
        operation, {key: value for key, value in request.items() if key != "operation"}
    )
    if operation == "STRATEGY_JUDGE" and fields.get("file_kind") == "model":
        fields = model_judgment_fields(fields)
    if door.goal and "goal_id" not in fields and not named[str(operation)].startswith("goal "):
        fields["goal"] = door.goal
    for name, _, inner in (left.partition(".") for left in choices(dict(request))):
        if name == "person_confirmation":
            continue  # its words are the person's; its line binds the rest
        fields[name] = {**fields[name], inner: f"<{inner}>"} if inner else None
    if not fields.keys() <= {*fields_of(named[str(operation)]), "person_confirmation"}:
        return None  # a field only the request itself holds
    return _call(named[str(operation)], fields, door)


def _placed(offer: Mapping[str, Any], door: Door) -> dict[str, Any]:
    """A call an owner made itself, naming its workspace where one without it goes elsewhere."""
    tool = offer["mcp_tool"]
    if tool["name"] not in GOES_WHERE_NAMED:
        return {**offer}
    given = {**tool["arguments"]}
    given |= door.named(given.pop("workspace", None), waits=tool["name"] == "wait_task")
    return {**offer, "mcp_tool": {**tool, "arguments": given}}


def call_named(name: str, fields: Mapping[str, Any]) -> dict[str, Any]:
    """The call for a command and its fields, one of them None where it is still to give."""
    return _call(name, fields, Door())


def _call(name: str, given: Mapping[str, Any], door: Door) -> dict[str, Any]:
    """The call for a command and its fields. A place left to fill is no value: it is named beside
    the call, with who gives it."""
    fields: dict[str, Any] = {}
    to_give: dict[str, str] = {}
    for key, value in given.items():
        if value is None or (isinstance(value, str) and STAND_IN.fullmatch(value)):
            to_give[key] = _who_gives(key, value)
        elif isinstance(value, Mapping):
            fields[key], left = _unwritten(value, key, nulls=key in _JUDGED)
            to_give |= left
        else:
            fields[key] = value
    table = command_table()
    of = fields.pop("workspace", None)
    workspace, waits_at = door.named(of), door.named(of, waits=True)
    asked = {field.partition(".")[0] for field in to_give}
    own_tool = None if workspace else _listed(name, {*fields, *asked}, table)
    said = SEVERAL.get(name)
    # What a step leaves unsaid, a place to fill too, is its goal's: the line must name that goal.
    unsaid = {key for key in given if said and said.get(key) == ""} - {"max_wait"}
    goes_on = to_give.keys() <= unsaid and (not unsaid or "goal" in fields)
    # The wait its line asks for is `wait_task`'s own, for as long as an app gives a call.
    bound = min(wait_asked(fields) or WAIT_SECONDS, WAIT_SECONDS)
    if said and goes_on and fields.keys() <= said.keys() and (door.unasked or name == _WAITS):
        to_give = {}
        step = {said[field]: str(value) for field, value in fields.items() if said[field]}
        tool = "wait_task"
        said_so = {"command": name, **step}
        arguments = {"step": said_so, "deadline_seconds": bound, **waits_at}
    elif (
        name == "activity wait" and "task_id" in fields and fields.keys() <= {"task_id", "max_wait"}
    ):
        tool = "wait_task"
        arguments = {"task_id": fields["task_id"], "deadline_seconds": bound, **waits_at}
    elif own_tool:
        tool, arguments = own_tool, {**fields}
    else:
        tool = "read" if effect_of(name) == "reads" else "run"
        # A call says how long it may take by its deadline, which the command's wait keeps within.
        long = (said is not None and tool == "run") or "max_wait" in fields or waits(name, fields)
        arguments = {"command": name, **({"fields": fields} if fields else {}), **workspace}
        if long:
            arguments["deadline_seconds"] = WAIT_SECONDS
    call: dict[str, Any] = {"mcp_tool": {"server": SERVER, "name": tool, "arguments": arguments}}
    return {**call, **({"to_give": to_give} if to_give else {})}


def _unwritten(value: Any, place: str, *, nulls: bool) -> tuple[Any, dict[str, str]]:
    """A document less the places left to write in it, and who writes each, by its path."""
    left: dict[str, str] = {}
    if not isinstance(value, Mapping | list):
        return value, left
    parts = value.items() if isinstance(value, Mapping) else enumerate(value)
    kept: dict[Any, Any] = {}
    for key, part in parts:
        path = f"{place}.{key}"
        if (part is None and nulls) or (isinstance(part, str) and STAND_IN.fullmatch(part)):
            left[path] = _who_gives(path, part)
            if isinstance(value, list):
                kept[key] = None  # the places after it keep their numbers
            continue
        kept[key], inner = _unwritten(part, path, nulls=nulls)
        left |= inner
    return (kept if isinstance(value, Mapping) else [*kept.values()]), left


def _who_gives(field: str, place: str | None) -> str:
    """Who fills a place left in a call, and with what where the line says it."""
    if field in _ABOUT_THE_QUESTION:
        return _ABOUT_THE_QUESTION[field]
    if field.startswith("person_") or _LINE_AT.search(str(place)):
        return "the person, in their own words"
    said = (place or "")[1:-1]
    return f"you: {said}" if said not in ("", field.rpartition(".")[2]) else "you"


def _listed(name: str, fields: set[str], table: Mapping[str, Any]) -> str | None:
    """The tool of its own a command has in every app's list, where it takes these fields."""
    operations = table["commands"].get(name, ())
    return next(
        (
            tool_name(name)
            for op in table["listed"]
            if op in operations and fields <= {*table["fields"][op]["allowed"]}
        ),
        None,
    )
