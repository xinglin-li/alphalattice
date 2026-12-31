"""AlphaLattice's commands as functions, for a file run by `alphalattice script run FILE`.

    from alphalattice import script

    script.analyze_compare(["JPM", "BAC"], since="2022-01-03")
    prices = script.data_take(names=["JPM", "BAC"], first_day="2022-01-03")

A command's words joined by underscores are its name and its options are its arguments; `help()`
of one says each. No function is written here: each is made at its first use from the command line's
own table, so a command added there is here. What is here answers at once and writes nothing beside
your file; the name of any other command says why it is typed. An answer is the command's JSON as a
dict; `data_ask` and `data_take` give a pandas table of every row, with what was said of it in
`table.attrs`. A refusal raises `Refused`. Each call is a step of the work with the run above it,
from any thread or child process of the file.
"""

from __future__ import annotations

import itertools
import keyword
import re
from collections.abc import Callable, Mapping
from datetime import date
from inspect import Parameter, Signature
from pathlib import Path
from typing import Any, Final

from alphalattice.interface.local_application import call_span, cli_invocation
from alphalattice.interface.local_application.cli_contract import (
    EXIT_CODES,
    SCRIPT_WORKSPACE,
    client_refusal,
    command_table,
    flag,
    outcome_of,
    refusal_code,
    refusal_words,
    worded,
)
from alphalattice.interface.local_application.cli_profile import LOCAL_COMMANDS, ROOT_COMMANDS
from alphalattice.interface.local_application.cli_refused import refused
from alphalattice.script.tables import NUMBERS
from alphalattice.script.tables import table as made_table

MOST_CALLS: Final = 1_000
"""How many calls one process makes: each is kept as a step of the work."""
_ALSO: Final = frozenset({"DATA_FETCH", "DATA_TAKE"})
"""What is no read of the table's and still answers at once with nothing written beside the file."""
_TABLES: Final = frozenset({"DATA_ASK", "DATA_TAKE"})
_PREVIEW: Final = frozenset(
    {"columns", "types", "rows", "truncated", "summary", "total_rows", "shown_rows", "whole_table"}
)
"""What an answer says of its first rows alone, which a script given every row has no use for."""
_calls = itertools.count(1)


class Refused(Exception):
    """A command's refusal: its `code`, what it says (`words`) and what to do (`next_step`); the
    whole answer is `answer`."""

    def __init__(self, code: str, answer: Mapping[str, Any] | None = None) -> None:
        """Read a refused answer, or a refusal of this module's own by its code."""
        self.code, self.answer = code, dict(answer or {})
        words = {k: worded(v) for k, v in refusal_words(code).items()} | {
            k: v for k, v in self.answer.items() if v
        }
        # which field a request got wrong stands in its message alone
        self.words = str(self.answer.get("message") or words.get("detail") or "")
        ways = [*(self.answer.get("next_commands") or ())]
        self.next_step = str(ways[0] if ways else words.get("next_action") or "")
        super().__init__(f"{code}: {self.words} Next: {self.next_step}")


class NoFunction(Refused, AttributeError):
    """A name that is no function here; `hasattr` answers False for it."""


def __getattr__(name: str) -> Callable[..., Any]:
    """The function of a command's name."""
    if name.startswith("__"):
        raise AttributeError(name)
    table = command_table()
    if (command := _commands(table).get(name)) is None:
        raise NoFunction("script.command_unknown")
    operations = tuple(table["commands"].get(command, ()))
    if not operations or not set(operations) <= {*table["reads"], *_ALSO}:
        asked = set(operations) & set(table["person_only"])
        raise NoFunction("script.person_decides" if asked else "script.command_is_typed")
    made = _function(name, command, operations, table)
    globals()[name] = made
    return made


def __dir__() -> list[str]:
    """Every name that is a function here."""
    table = command_table()
    can = {*table["reads"], *_ALSO}
    return sorted(
        one for one, said in _commands(table).items() if {*table["commands"].get(said, "-")} <= can
    )


def _commands(table: Mapping[str, Any]) -> dict[str, str]:
    local = (" ".join(one.words) for one in LOCAL_COMMANDS)
    every = (*table["commands"], *local, *ROOT_COMMANDS)
    return {re.sub(r"[ -]", "_", one): one for one in every}


def _argument(field: str) -> str:
    name = flag(field).removeprefix("--").replace("-", "_")
    return f"{name}_" if keyword.iskeyword(name) else name


def _function(
    name: str, command: str, operations: tuple[str, ...], table: Mapping[str, Any]
) -> Callable[..., Any]:
    """A command as a function: its own words, its fields as arguments, and first the one it names
    by its place, or its SELECT."""
    allowed = sorted({one for op in operations for one in table["fields"][op]["allowed"]})
    placed = {**table["recorded_selects"], **table["positional"]}
    first = next((placed[op] for op in operations if op in placed), None)
    fields = {_argument(one): one for one in allowed if one not in {first, "table_format"}}
    if first is not None:
        fields = {first: first, **fields}
    types = {one: table["types"].get(one) for one in allowed}
    signature = Signature(
        [
            Parameter(
                one,
                Parameter.POSITIONAL_OR_KEYWORD if fields[one] == first else Parameter.KEYWORD_ONLY,
                default=None,
            )
            for one in fields
        ]
    )

    def call(*args: Any, **named: Any) -> Any:
        try:
            bound = signature.bind(*args, **named).arguments
        except TypeError as error:
            told = f"{name}: {error}. It takes {', '.join(fields) or 'nothing'}."
            raise Refused("script.argument_unknown", {"message": told}) from error
        given = {fields[one]: _sent(types[fields[one]], value) for one, value in bound.items()}
        given = {one: value for one, value in given.items() if value is not None}
        chosen = [op for op in operations if {*given} <= {*table["fields"][op]["allowed"]}]
        whole = [op for op in chosen if {*table["fields"][op]["required"]} <= {*given}]
        operation = (whole or chosen or operations)[0]
        return _answer(command, operation, given)

    purpose = str(table["purposes"].get(operations[0], "")) if operations else ""
    lines = [
        f"    {one}: {_first(table['descriptions'].get(of, ''))}" for one, of in fields.items()
    ]
    said = [NUMBERS, ""] if _TABLES & {*operations} else []
    call.__name__ = call.__qualname__ = name
    call.__doc__ = "\n".join([f"`alphalattice {command}`: {purpose}", "", *said, "Args:", *lines])
    vars(call)["__signature__"] = signature
    return call


def _first(text: str) -> str:
    """A description's first sentence: `alphalattice <command> --help` gives it whole."""
    return re.split(r"(?<=[.;]) ", text, maxsplit=1)[0]


def _sent(takes: Any, value: Any) -> Any:
    """An argument as a request holds it: a day in its own form, any run of values as a list, and
    names as one text where the command takes them so."""
    if isinstance(value, date):
        return value.isoformat()[:10]
    if hasattr(value, "tolist"):  # numpy's and pandas' own
        value = value.tolist()
    if isinstance(value, (tuple, set, frozenset)):
        value = [*value]
    if isinstance(value, list) and takes == ["string"]:
        return ",".join(map(str, value))
    return [value] if takes == ["array"] and isinstance(value, str) else value


def _answer(command: str, operation: str, given: dict[str, Any]) -> Any:
    if next(_calls) > MOST_CALLS:
        raise Refused("script.calls_spent")
    workspace = cli_invocation.environment().get(SCRIPT_WORKSPACE)
    if workspace is None:
        raise Refused("script.no_run")
    document = {"operation": operation, **given}
    if operation == "DATA_TAKE":
        document["table_format"] = "parquet"
    answer = _exchange(command, document, given, Path(workspace))
    if operation not in _TABLES:
        return answer
    if whole := answer.get("whole_table"):  # the Host saved every row: the script is given them
        said = {one: value for one, value in answer.items() if one not in _PREVIEW}
        return made_table({**said, "file": whole["path"]})
    if answer.pop("truncated", False):
        raise Refused("script.table_cut", {**answer, "message": _cut(answer)})
    return made_table(answer)


def _cut(answer: Mapping[str, Any]) -> str:
    """How many rows an answer had, why no file holds them, and how to ask for less."""
    issue = answer.get("file_issue") or {}
    why = "" if "row_limit" in issue or not issue else refusal_words(issue["code"])["detail"]
    said = (answer.get("summary"), worded(why), worded(refusal_words("script.table_cut")["detail"]))
    return " ".join(str(one) for one in said if one)


def _exchange(
    command: str, document: dict[str, Any], given: Mapping[str, Any], workspace: Path
) -> dict[str, Any]:
    """Send one request as one invocation of its command. Its span stands in this call's own
    environment and context alone, so what other threads and children call never joins it."""
    from alphalattice.interface.local_application import client  # lazy: only a call needs it

    own = dict(cli_invocation.environment())
    call = cli_invocation.Call(
        Path.cwd(), own, cli_invocation.stream(), cli_invocation.stream(error=True)
    )
    called, span = cli_invocation.CLI_CALL.set(call), call_span.CALL.set(None)
    code, reached, why = EXIT_CODES["INVALID_INPUT"], True, None
    try:
        call_span.begin(
            own, command, inputs=call_span.project_inputs(command, given, fields={*given})
        )
        call_span.at(workspace)
        try:
            answer = client.LocalResearchClient(workspace).request(document)
        except client.LocalResearchClientError as error:
            why = str(error)
            refusal = client_refusal(why)
            code, reached = EXIT_CODES[refusal.outcome], refusal.outcome != "NO_HOST"
            said = {"detail": worded(refusal.detail), "next_action": refusal.next_action}
            raise Refused(why, said) from error
        code = EXIT_CODES[outcome_of(answer)]
        if refused(answer):
            why = refusal_code(answer) or "script.refused"
            raise Refused(why, answer)
        return answer
    finally:
        call_span.end(own, code, reached=reached, why=why)
        call_span.CALL.reset(span)
        cli_invocation.CLI_CALL.reset(called)


__all__ = ["MOST_CALLS", "NoFunction", "Refused"]
