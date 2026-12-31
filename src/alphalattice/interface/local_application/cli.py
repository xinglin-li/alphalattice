"""``alphalattice <object> <action>``: every command by name (LAWS OP2; the CLI's grammar).

One grammar for every operation the Host serves, declared in the operation registry
(``GRAMMAR``): each command's object, action, purpose and positional instance, and each field's
flag (a selector names its object: ``--task``, ``--plan``). A command reads at most one document,
by ``--file <path>``; the other fields are read as the request document's schema types them (a
number, a flag, a list as JSON or ``@path``). The command becomes one request document and runs
through the research client, so the answer, its envelope, its exit code and ``--output`` are
the same as every other command's. ``--wait`` follows the Task or trial the answer names;
``--list-next`` shows the next requests as the commands that send them, a page at a time
(``--next-from``); ``--from`` starts the
command from a saved answer (a draft's plan, the answer's next request for this operation, or
its Task), the fields given and ``--choices`` filling it.

The registry is read from the table it writes, ``operations.json``, with the standard library:
a command costs a process start, not the product's models (K1). Only ``schema show``, which
answers without a Host, imports the request document and the typed answers.

Beside the operations, the client's own commands (``CLIENT_COMMANDS``), which it answers
itself: one operation's schema (``schema show``: its fields, their JSON schema, its answer's
schema, each field's meaning with it, and a commented YAML template to fill) and the
waiter (``activity wait``) and ``serve``. A named operation can read its next request
from a saved answer with ``--from``, and ``--choices`` fills what it leaves open. The
workspace, the operations, the activity feed, a declared event and the CPU budget are
operations like any other.

The entry point is ``scripts/run_alphalattice.py`` (it composes the Host, which nothing under
``src`` may import); an installed ``alphalattice`` command points there at packaging.
"""

from __future__ import annotations

import argparse
import difflib
import functools
import json
import re
import sys
import textwrap
import time
from collections.abc import Callable, Mapping, Sequence
from contextlib import suppress
from contextvars import ContextVar
from dataclasses import dataclass
from dataclasses import field as dataclass_field
from functools import partial
from itertools import pairwise
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, Literal, cast

from alphalattice.capabilities.domain_contracts.project_layout import (
    BUNDLE_WORKSPACE as BUNDLE_WORKSPACE,
)
from alphalattice.capabilities.domain_contracts.project_layout import (
    DATA_ROOT_OPTION,
    RESEARCH_WORKSPACE_MANIFEST_NAME,
    DataRootInvalid,
    WorkspaceDataRootRefusal,
    absolute_data_root,
    bundle_workspace_location,
    project_asked_in,
)
from alphalattice.interface.local_application import (
    answer_heads,
    call_span,
    cli_contract,
    cli_invocation,
)
from alphalattice.interface.local_application.cli_contract import (
    ANSWER_LANGUAGE,
    BOUND_WORKSPACE,
    EXIT_CODES,
    FLAG_KEPT,
    GIVEN_AGAIN,
    LINE_AGAIN,
    PERSON_WORDS,
    READ_HERE,
    READ_VIEW,
    REFUSAL_SAID,
    SAID_BY_THEM,
    SAID_FIELDS,
    SESSION_LAUNCHES,
    SURFACE_USE,
    WORKBENCH_OFFER,
    WORKSPACE_FROM,
    ClientRefusal,
    Outcome,
    WorkspaceSource,
    add_residency_options,
    agent_session,
    agent_surface_manifest,
    answer_json,
    client_refusal,
    command_table,
    count_launch,
    declaration_operations,
    entry,
    envelope,
    flag,
    host_checked,
    join,
    offered_requests,
    operation_field_words,
    operation_schema,
    outcome_of,
    printed_json,
    printed_size,
    reads_stdin,
    refusal_words,
    schema_families,
    shell,
    terminal_serve_command,
    with_stdin,
    worded,
)
from alphalattice.interface.local_application.cli_contract import command as request_command
from alphalattice.interface.local_application.cli_invocation import cli_print as print
from alphalattice.interface.local_application.cli_invocation import command_prefix
from alphalattice.interface.local_application.cli_profile import (
    LOCAL_COMMANDS,
    RETIRED_BUNDLE_ROLES,
    RETIRED_COMMANDS,
    RETIRED_SELECTORS,
    ROOT_COMMANDS,
    RULE_OPTIONS,
    SENTENCE_CHARACTERS,
    STRATEGY_FILE_ARGUMENTS,
    LocalCommand,
    composing,
    first_line,
    note_loaded,
    option_conditions,
    registered_commands,
    rule_asked,
    selected_command,
)
from alphalattice.interface.local_application.command_forms import command_parsers, declare_grammar
from alphalattice.interface.local_application.failure_codes import (
    DOCUMENT_REFUSALS,
    LocalResearchClientError,
    OccupiedHost,
    WorkspaceAbsence,
    host_contact_detail,
    host_contact_error,
    owner_failure_code,
    public_failure,
    safe_failure_code,
    unforeseen_refusal,
)
from alphalattice.interface.local_application.host_lookup import (
    failure_with_hosts,
    first_place,
    may_open,
    moved_from,
    standing_workspaces,
    workspace_absence_recovery,
    workspaces_here,
)
from alphalattice.interface.local_application.read_views import summary_display
from alphalattice.interface.local_application.request_offers import STAND_IN
from alphalattice.interface.local_application.thin_cli import (
    CONTACT_TIMEOUT,
    DEFAULT_HTTP_WAIT_SECONDS,
    OPENING,
    WORKSPACE_OPTION,
    DeliveryLost,
    HostContact,
    HostStartOutcome,
    Opening,
    opens_example,
    start_host,
    workspace_absent,
)
from alphalattice.kernel.config import TERMINAL_REVIEW_APP, agent_app
from alphalattice.kernel.files import resolved_path

if TYPE_CHECKING:
    from alphalattice.interface.local_application import client

# The inventory and its conformance checks consume these views of the registrations.
CLIENT_COMMANDS: Final = {row.words: row.purpose for row in LOCAL_COMMANDS}
OFFLINE_COMMANDS: Final = frozenset(row.words for row in LOCAL_COMMANDS if row.offline)


def _commands() -> dict[tuple[str, str], tuple[str, ...]]:
    return registered_commands().operations


def _fields(operation: str) -> tuple[frozenset[str], frozenset[str]]:
    contract = command_table()["fields"][operation]
    return frozenset(contract["required"]), frozenset(contract["allowed"])


def _types(field: str) -> set[str]:
    return set(command_table()["types"].get(field, ()))


def _value(field: str, text: str) -> object:
    """Parse a flag value according to the request schema.

        ``@path`` reads a file: as text for a text field, as a YAML or JSON list for a list field
    , as a YAML or JSON mapping otherwise. ``@@`` stands for a literal ``@``. In a tool's call
        neither does: its texts are values, and its documents are read by `documents_read`.
    """
    if cli_invocation.typed():
        return _parsed(field, text)
    kinds = _types(field)
    if text.startswith("@@"):
        text = text[1:]
    elif text.startswith("@"):
        from alphalattice.interface.local_application import client  # lazy: file-valued flag

        note_loaded(client.__name__)

        path = Path(text[1:])
        if kinds == {"string"}:
            held = client._text(path)
            return held.removesuffix("\n") if field in SAID_BY_THEM else held
        if "array" in kinds and "object" not in kinds:
            return client._listed(path)
        return client._document(path)
    return _parsed(field, text)


def _parsed(field: str, text: str) -> object:
    """A value as it was typed, of the type its field has; a boolean is ``true`` or ``false`` and
    nothing else."""
    kinds = _types(field)
    if "object" in kinds or "array" in kinds:
        try:
            return json.loads(text)
        except ValueError as error:
            failure = LocalResearchClientError("local_client.document_unreadable")
            failure.document_location = {
                "field": field,
                "column": getattr(error, "colno", 1),
                "expected": "JSON as the shell hands it on, or @<file> with the document in it",
            }
            raise failure from error
    if "integer" in kinds:
        try:
            return int(text)
        except ValueError as error:
            raise LocalResearchClientError("local_client.request_invalid") from error
    if "number" in kinds:
        try:
            return float(text)
        except ValueError as error:
            raise LocalResearchClientError("local_client.request_invalid") from error
    if "boolean" in kinds:
        if text.lower() not in {"true", "false"}:
            raise LocalResearchClientError("local_client.boolean_invalid")
        return text.lower() == "true"
    return text


def _as_said(text: str | None) -> str | None:
    """A person's words, or the question put to them, as the line gives them or the text file it
    names (`@path`): a shell replaces what it reads in a sentence, and never what is in a file."""
    return None if text is None else str(_value("person_sentence", text))


def _names(field: str, given: list[str]) -> str | list[str]:
    """What a line gave one by one: a single name as itself, where a field takes that too."""
    return given[0] if len(given) == 1 and "string" in _types(field) else given


_VERSION_HELP = "Run alphalattice --version or -V to show the installed version."


_PARSER_LINE: ContextVar[tuple[argparse.ArgumentParser, list[str], bool] | None] = ContextVar(
    "parser_line", default=None
)


@dataclass(slots=True)
class _ParsedCall:
    command: str = "unknown"
    fields: set[str] = dataclass_field(default_factory=set)
    as_written: bool = False
    """Whether a path, and a place a printed line leaves to fill, stay the text they are."""


_PARSED_CALL: ContextVar[_ParsedCall | None] = ContextVar("parsed_call", default=None)


class _Help(argparse.HelpFormatter):
    """A list of commands that says of each what one gets by it, then its flags."""

    def _get_help_string(self, action: argparse.Action) -> str | None:
        said = super()._get_help_string(action)
        if said is None or not isinstance(action, argparse._SubParsersAction._ChoicesPseudoAction):
            return said
        name = f"{self._prog.removeprefix('alphalattice ')} {action.dest}"
        if not (line := first_line(name, ANSWER_LANGUAGE.get()).replace("%", "%%")):
            return said
        return f"{line} {said.removeprefix(_purpose_of(name)).lstrip('. ')}"


_PLAIN: Final = str.maketrans({"\u2014": "-", "\u2019": "'"})
"""English help in ASCII: a pipe on Windows may be read in a code page that has neither."""


class _Parser(argparse.ArgumentParser):
    """Report parsing failures as INVALID_INPUT with exit status 1.

    Argparse's own exit status 2 would look like an owner's refusal.
    """

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **{"formatter_class": _Help, **kwargs})

    def format_help(self) -> str:
        name, language = self.prog.removeprefix("alphalattice "), ANSWER_LANGUAGE.get()
        rendered = super().format_help()
        if " " not in name or not self.prog.startswith("alphalattice "):
            return rendered
        if line := first_line(name, language):
            rendered = f"{textwrap.fill(line, 79)}\n\n{rendered}"
        conditions = [
            f"{', '.join(flags)} — {words}"
            for flags, words in option_conditions(name, command_table(), language).items()
        ]
        from alphalattice.interface.local_application.command_cards import (  # lazy: help alone
            help_lines,
        )

        guide = help_lines(name, language)
        page = "\n".join((rendered, *conditions, *guide, "")) if conditions or guide else rendered
        return page.translate(_PLAIN) if language == "en" else page

    def parse_args(self, args: Any = None, namespace: Any = None) -> Any:
        if (line := _PARSER_LINE.get()) is not None and line[2]:
            return super().parse_args(args, namespace)
        token = _PARSER_LINE.set((self, list(sys.argv[1:] if args is None else args), False))
        try:
            return super().parse_args(args, namespace)
        finally:
            _PARSER_LINE.reset(token)

    def parse_known_args(self, args: Any = None, namespace: Any = None) -> Any:
        if _PARSER_LINE.get() is not None:
            return super().parse_known_args(args, namespace)
        token = _PARSER_LINE.set((self, list(sys.argv[1:] if args is None else args), False))
        try:
            return super().parse_known_args(args, namespace)
        finally:
            _PARSER_LINE.reset(token)

    def _get_values(self, action: argparse.Action, arg_strings: list[str]) -> Any:
        observed = _PARSED_CALL.get()
        if (
            observed is not None
            and not isinstance(action, argparse._SubParsersAction)
            and action.dest != argparse.SUPPRESS
            and (action.option_strings or arg_strings)
        ):
            observed.fields.add(action.dest)
            stays = action.type is Path or any(STAND_IN.fullmatch(one) for one in arg_strings)
            if observed.as_written and arg_strings and stays:
                return arg_strings if action.nargs in ("*", "+") else arg_strings[0]
        value = super()._get_values(action, arg_strings)
        if observed is not None and isinstance(action, argparse._SubParsersAction):
            observed.command = action.choices[value[0]].prog.removeprefix("alphalattice ")
        return value

    def _print_message(self, message: str, file: Any = None) -> None:
        output = cli_invocation.stream(file, error=True)
        if output is cli_invocation.stream():
            cli_invocation.utf8_answer_output()  # a page of help is written as an answer is
        if message and (code := output.encoding):
            message = message.encode(code, "backslashreplace").decode(code)
        super()._print_message(message, output)

    def error(self, message: str) -> Any:
        if (line := _PARSER_LINE.get()) is not None and line[2]:
            raise ValueError(message)
        self.print_usage(sys.stderr)  # noqa: TID251  # argparse usage
        if line is not None and not line[1] and self.prog == "alphalattice":
            self._print_message(_VERSION_HELP + "\n", sys.stderr)  # noqa: TID251
        print(f"{self.prog}: error: {message}", file=sys.stderr)  # noqa: TID251  # CLI stderr
        fields = _ours(self, message)
        if (observed := _PARSED_CALL.get()) is not None:
            if message.startswith("unrecognized arguments:"):
                observed.fields.add("unknown")
            elif message.startswith("argument "):
                for name in fields:
                    if (action := self._option_string_actions.get(name)) is not None:
                        observed.fields.add(action.dest)
        code = "local_client.usage_invalid"
        refusal = client_refusal(code)
        # The correction returns the caller's line to the caller. The log keeps option names.
        observation = _PARSED_CALL.set(None)
        try:
            repair = _repair(self, message)
        finally:
            _PARSED_CALL.reset(observation)
        name = self.prog.removeprefix("alphalattice ")
        retired = repair.pop("retired", None)
        if retired == "request" and line is not None:
            self.exit(_retired_request(line[1]))
        form = _refused_form(
            retired or (observed.command if observed is not None else name),
            repair.pop("retired_fields", None),
        )
        detail = (
            str(worded("local_client.bundle_preparation_after_retirement"))
            if retired in RETIRED_BUNDLE_ROLES
            else refusal.detail
        )
        # What the parser found, its usage and the help that answers it, in the envelope where
        # an agent reads (the review's F5); stderr keeps argparse's own lines.
        print(
            answer_json(
                envelope(
                    operation=None,
                    outcome=refusal.outcome,
                    body=None,
                    elapsed_seconds=0.0,
                    status="REFUSED",
                    failure_code=code,
                    detail=_form_detail(detail, form),
                    next_action=refusal.next_action,
                    next_requests=repair.pop("next_requests", form.pop("next_requests", None)),
                    next_commands={
                        "correct": join(repair["corrected_command"], shell(), native=True)
                    }
                    if "corrected_command" in repair
                    else {"help": repair.get("help", f"{self.prog} --help")},
                    usage_error={
                        "observed": message,
                        "usage": " ".join(self.format_usage().split()),
                        "help": f"{self.prog} --help",
                        **repair,
                    },
                    **form,
                ),
            )
        )
        if (said := REFUSAL_SAID.get()) is not None:  # the envelope gave its code alone
            said[:] = [f"{code}:{','.join(fields)}"]
        raise SystemExit(EXIT_CODES[refusal.outcome])


def read_line(words: Sequence[str]) -> dict[str, Any] | None:
    """What a printed line says to its command, as the parser that runs it reads it: each field by
    its own name and of its request's type, a path and a place left to fill as they are written.
    None for a line the command does not take, or that reads a file. Nothing runs or is printed."""
    if {"-h", "--help"} & set(words):
        return None
    parser, line = command_parser(_named(words)), floor_numbers(words)
    observed = _ParsedCall(as_written=True)
    said, held = _PARSED_CALL.set(observed), _PARSER_LINE.set((parser, line, True))
    try:
        read = vars(parser.parse_args(line))
        given = {name: read[name] for name in read if name in observed.fields}
        operation = next(iter(read.get("operations", ())), None)
        fields = _line_sql(operation, read, given)
        return {name: _written(name, value) for name, value in fields.items()}
    except (ValueError, SystemExit):  # `LocalResearchClientError` is a ValueError
        return None
    finally:
        _PARSER_LINE.reset(held)
        _PARSED_CALL.reset(said)


def _line_sql(
    operation: object, namespace: dict[str, Any], fields: dict[str, Any]
) -> dict[str, Any]:
    """Give the shared SQL reader the CLI's old flags and positional form."""
    if operation not in cli_contract.SQL_COMMANDS.values():
        return fields
    kept = {key: value for key, value in fields.items() if not key.startswith("_sql_")}
    aliases = [
        (key, namespace["_sql_alias_" + key])
        for key in cli_contract.SQL_ALIASES
        if namespace.get("_sql_alias_" + key) is not None
    ]
    if (positional := namespace.get("_sql_positional")) is not None:
        aliases.append(("statement", positional))
    return cli_contract.reconcile_sql(operation, kept, aliases)


def _written(field: str, value: Any) -> Any:
    """A value the parser read, of the type the request has it in."""
    if isinstance(value, float) and value.is_integer():
        return int(value)
    # The person's relayed words and a document are text here; their own owners read them.
    if not isinstance(value, str) or field == "primary_file" or STAND_IN.fullmatch(value):
        return value
    if value.startswith("@") and not value.startswith("@@"):
        raise ValueError(field)  # it names a file
    value = value.removeprefix("@")
    if field == "person_confirmation":
        return value
    return _parsed(field, value)


def _ours(parser: argparse.ArgumentParser, message: str) -> list[str]:
    """The flags and arguments a parser's error is about, by the names we declare; `unknown` for
    any other word, which is the caller's own. No value it was given is read."""
    if message.startswith("argument "):  # argparse names the declared argument, then its fault
        return [message.removeprefix("argument ").partition(": ")[0].split("/")[-1]]
    if message.startswith("the following arguments are required: "):
        return message.partition(": ")[2].split(", ")
    line = _PARSER_LINE.get()
    root = parser if line is None else line[0]
    declared = {
        flag(name) for operation in command_table()["fields"] for name in _fields(operation)[1]
    }
    for known in (parser, root, *command_parsers(root)):
        declared.update(known._option_string_actions)
    named = [word.partition("=")[0].rstrip(",:") for word in message.split()]
    if message.startswith("unrecognized arguments: "):
        named = named[2:3]
    return [name for name in named if name in declared] or ["unknown"]


class _SchemaParser(_Parser):
    """A capability's schema options: refused in the CLI's envelope, pointing to their own help;
    the command line's corrections (`_repair`) read the command's parser, never this one."""

    def parse_args(self, args: Any = None, namespace: Any = None) -> Any:
        return argparse.ArgumentParser.parse_args(self, args, namespace)

    def parse_known_args(self, args: Any = None, namespace: Any = None) -> Any:
        return argparse.ArgumentParser.parse_known_args(self, args, namespace)


_SUMMARY_NEEDS_OUTPUT: ContextVar[tuple[str, list[str]] | None] = ContextVar(
    "summary_needs_output", default=None
)
"""The parser error a summary of stdin input raises and the line that repairs it: the same line,
its input sent again, naming an unused file for the answer."""


def _repair(parser: argparse.ArgumentParser, message: str) -> dict[str, Any]:
    """The repair a parser's error names, where one is certain (the review's F5)."""
    help_line = f"{parser.prog} --help"
    if (needs := _SUMMARY_NEEDS_OUTPUT.get()) is not None and message == needs[0]:
        return {
            "repair": worded("read.summary_output_for_stdin"),
            "corrected_command": needs[1],
            "help": help_line,
        }
    if (state := _PARSER_LINE.get()) is not None:
        root, arguments, _ = state
        token = _PARSER_LINE.set((root, arguments, True))
        try:
            if "unrecognized arguments: " in message:
                parsed, unknown = root.parse_known_args(arguments)
                bad = unknown[0]
                wrong = bad.partition("=")[0]
                name = " ".join(
                    (root.prog, parsed.noun, getattr(parsed, "verb", None) or "")
                ).rstrip()
                owner = next(child for child in command_parsers(root) if child.prog == name)
                help_line = f"{owner.prog} --help"
                choices = owner._option_string_actions
            elif "invalid choice: " in message:
                wrong = message.split("invalid choice: ", 1)[1].split(" (choose from", 1)[0]
                wrong = wrong.strip("'\"")
                bad = wrong
                retired = " ".join((*parser.prog.split()[1:], wrong))
                if parser is root:
                    retired = next(
                        (
                            f"{noun} {verb}"
                            for noun, verb in pairwise(arguments)
                            if noun == wrong and f"{noun} {verb}" in RETIRED_COMMANDS
                        ),
                        retired,
                    )
                if retired in RETIRED_SELECTORS:
                    from alphalattice.interface.local_application import (  # lazy: old line
                        tool_lines,
                    )

                    start = next(
                        i for i, pair in enumerate(pairwise(arguments)) if " ".join(pair) == retired
                    )
                    read = tool_lines.retired_selector_line(
                        retired, arguments[:start], arguments[start + 2 :]
                    )
                    if read is not None:
                        successor, fields, corrected = read
                        return {
                            "retired": retired,
                            "retired_fields": fields,
                            "corrected_command": [root.prog, *corrected],
                            "help": f"{root.prog} {successor} --help",
                        }
                if replacement := RETIRED_COMMANDS.get(retired):
                    if replacement.startswith("tool:"):
                        return {"retired": retired}
                    return {"retired": retired, "help": f"{root.prog} {replacement} --help"}
                choices = next(
                    action.choices
                    for action in parser._actions
                    if isinstance(action, argparse._SubParsersAction)
                )
            else:
                raise ValueError(message)
            nearest = difflib.get_close_matches(wrong, choices, n=2, cutoff=0.75)
            if (
                len(nearest) != 1
                or nearest[0] in {"-h", "--help"}
                or {"-", "@-", "-h", "--help"}
                & (set(arguments) | {arg.partition("=")[2] for arg in arguments})
            ):
                raise ValueError
            corrected = list(arguments)
            corrected[corrected.index(bad)] = nearest[0] + bad[len(wrong) :]
            repaired = command_parser(_named(corrected))
            args = repaired.parse_args(corrected)
            if not hasattr(args, "operations"):
                raise ValueError("cli.not_an_operation_command")
            else:
                request = _line_document(repaired, args)()

            from .portfolio_research import (  # lazy: validate the repaired declaration
                validate_request_document,
            )

            note_loaded("alphalattice.interface.local_application.portfolio_research")

            validate_request_document(request)
            return {
                "repair": worded(
                    f"Replace {wrong} with {nearest[0]} and send the corrected request."
                ),
                "corrected_command": [*command_prefix(), *corrected],
                "help": help_line,
                "next_requests": {"correct": request},
            }
        except (ValueError, OSError, StopIteration, LocalResearchClientError):
            pass
        finally:
            _PARSER_LINE.reset(token)
    if "--workspace" in message:
        return {
            "repair": "Name the workspace's folder once on the line: alphalattice --workspace "
            "<dir> <object> <action> ...",
            "help": help_line,
        }
    if "unrecognized arguments" in message:
        return {
            "repair": "Read the action's flags in its help; a flag is not the field's name.",
            "help": help_line,
        }
    return {"help": help_line}


def _sentence(said: str) -> str:
    """A sentence `search_docs` can search: something said, within a recall query's own length."""
    if not 0 < len(said.strip()) <= SENTENCE_CHARACTERS:
        raise argparse.ArgumentTypeError(f"say it in 1 to {SENTENCE_CHARACTERS} characters")
    return said


def _answers(child: argparse.ArgumentParser, *, declaration: bool = False) -> None:
    """How a command's answer is kept and followed, the same for every request."""
    child.add_argument(
        "--output", type=Path, help="Save the owner's full answer, in --format; --from reads it."
    )
    child.add_argument(
        "--format",
        choices=("json", "yaml", "html"),
        default="json",
        help="How --output writes the answer: json or yaml whole, html as its report.",
    )
    if declaration:
        child.add_argument(
            "--save-declaration",
            dest="declaration",
            type=Path,
            help="Write the answer's editable declaration to this file, to edit and plan.",
        )
    child.add_argument("--wait", action="store_true", help="Follow a Task or trial to its end.")
    child.add_argument(
        "--max-wait",
        type=float,
        help="The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the "
        "hour. A wait that reaches its cap ends and the work continues.",
    )


def _saved_read_arguments(child: argparse.ArgumentParser) -> None:
    """A saved-answer read selects a file and exactly one reading view."""
    child.add_argument(
        "--file",
        dest="saved_answer",
        type=Path,
        required=True,
        help="A full owner answer saved by --output, as JSON or YAML (at most 4 MiB).",
    )
    reading = child.add_mutually_exclusive_group()
    reading.add_argument(
        "--section",
        metavar="PATH",
        help="Read one saved part by its dotted path, list index or slice, with its unit.",
    )
    reading.add_argument(
        "--list-sections",
        action="store_true",
        help="List the saved answer's root paths.",
    )
    child.add_argument("--format", choices=("json", "yaml"), default="json")
    child.description = (child.description or "") + (
        " Both views print the selected reading whole. --output saves the full snapshot "
        "reading, including the original answer; saved next requests are never sent."
    )


def _section(child: argparse.ArgumentParser, *, wanted: bool = True) -> None:
    """The reread a compact answer's envelope offers, for every command that prints one."""
    if not wanted:
        return
    child.add_argument(
        "--section",
        metavar="PATH",
        help="Print one part of the answer by its dotted path (result.evidence_report), a "
        "list's items from the fourth as items.3: (omitted_sections names each part the "
        "compact view left out); --output still saves it whole.",
    )


NEW_RESEARCH_HELP = (
    "Only on the person's yes to separate new research: serve or open a first use even where "
    "the project's first use is complete (its daily road is offered otherwise)."
)
"""The one way past a completed first use's daily road, for `serve` and `first-use prepare`."""
USE_THIS_COPY_HELP = (
    "Only on the person's yes: work in this copied folder from now on, in place of the "
    "workspace it was copied from."
)
"""The one way past a copied folder's refusal: the Host it starts records the folder as the
workspace's own."""


def _serve_options(start: argparse.ArgumentParser) -> None:
    """`serve`'s own options: how the Host runs, and the person's yes to separate research."""
    start.add_argument("--stop-on-stdin", action="store_true")
    start.add_argument("--detach", action="store_true")
    add_residency_options(start)
    start.add_argument("--no-browser", action="store_true")
    start.add_argument("--new-research", action="store_true", help=NEW_RESEARCH_HELP)
    start.add_argument("--use-this-copy", action="store_true", help=USE_THIS_COPY_HELP)
    start.add_argument("--port", type=int, default=0)


def _first_use_options(child: argparse.ArgumentParser) -> None:
    """`first-use prepare`'s own options: the person's sentence and date, and their yes."""
    child.add_argument(
        "--sentence",
        dest="objective",
        required=True,
        help="The person's exact sentence, never translated or reworded: the first use's "
        "objective, whose language their report is in. The same sentence and date again reuse "
        "its goal.",
    )
    child.add_argument(
        "--date",
        dest="target_date",
        required=True,
        help="The date the sentence names for the positions (YYYY-MM-DD), as you read it; "
        "they are entered on the first session on or after it, decided at the close before.",
    )
    child.add_argument(
        "--list",
        dest="first_use_list",
        choices=("nasdaq-100", "large"),
        help="Name it only where the person does: a new first use starts on the Nasdaq-100, with "
        "a strategy file they can read. `large` is for who asks for the S&P 500, the large list "
        "or the trained models. One taken up again keeps its own list.",
    )
    child.add_argument("--new-research", action="store_true", help=NEW_RESEARCH_HELP)
    child.add_argument(
        "--dir",
        dest="bundle_root",
        type=Path,
        help="A new/empty folder, or this review's own output: the review of the date's positions "
        "is prepared into it, one Analyst bundle per subfolder, after the whole road runs. Without "
        "it the road continues and prepares the review in output/first-use/review.",
    )
    child.add_argument(
        "--package",
        dest="strategy_package_id",
        help="The installed package the road books and activates, as its wake's rerun names it; "
        "with several installed and none named, the road takes the first the build lists.",
    )
    child.add_argument(
        "--update",
        dest="update_task_id",
        help="The date's update Task the activation admitted: go on from its end.",
    )
    for field in ("evidence_as_of", "preparation_binding_hash"):
        child.add_argument(flag(field), dest=field, help=command_table()["descriptions"][field])


def _client_command(child: argparse.ArgumentParser, row: LocalCommand) -> None:
    noun, verb = row.words
    child.add_argument(
        "--output",
        type=Path,
        required=(noun, verb) == ("problem", "report"),
        help="Save the full answer.",
    )
    if (noun, verb) == ("answer", "show"):
        _saved_read_arguments(child)
    elif (noun, verb) == ("workbench", "open"):
        child.add_argument("record", help="A work, try, Task or strategy, by its ID or name.")
        child.add_argument("--company", help="The ticker of a company the strategy holds.")
    elif (noun, verb) in {("storage", "reclaim"), ("source", "forget")}:
        if noun == "source":
            child.add_argument("source_name", metavar="NAME", help="The source, by its name.")
        child.add_argument(
            "--confirm",
            dest="storage_reclaim_confirmation",
            metavar="PLAN_HASH",
            help="Apply this exact plan if it still matches. Use only with the person's approval.",
        )
        child.add_argument("--person-said", help="With --confirm, the person's own approval.")
        child.add_argument("--asked", help="With --confirm, the question as asked to the person.")
    elif noun == "script":
        child.add_argument("script_file", type=Path, metavar="FILE", help="The Python file.")
        child.add_argument(
            "script_arguments",
            nargs=argparse.REMAINDER,
            metavar="ARGS",
            help="What the file reads as its own arguments.",
        )
    elif noun == "problem":
        child.add_argument(
            "--sentence", help="Safe template: Report the <OPERATION> problem to the developers."
        )
        child.add_argument(
            "--expected-route",
            nargs="+",
            default=[],
            metavar="OPERATION",
            help="Expected registered operation names; omitted means untriaged.",
        )
    elif noun == "schema":
        selector = child.add_mutually_exclusive_group()
        selector.add_argument(
            "operation_name",
            nargs="*",
            metavar="COMMAND",
            help="A command (`study plan`), an operation (`EXPERIMENT_PLAN`), or `goal`. "
            "Omit it for the map of all operations.",
        )
        selector.add_argument(
            "--family",
            dest="schema_family",
            type=str.upper,
            choices=schema_families(),
            metavar="FAMILY",
            help="Read the required and allowed fields of one operation family.",
        )
        child.add_argument(
            "--section",
            metavar="PATH",
            help="Read part of the schema by a dotted path, such as schemas.submission.",
        )
        child.add_argument(
            "--save-declaration",
            dest="declaration",
            type=Path,
            help="With `goal`, write the starter declaration to this file.",
        )
    elif (noun, verb) == ("activity", "wait"):
        child.add_argument("--task", dest="task_id", help="The Task to wait for.")
        child.add_argument(
            "--goal", dest="wait_goal_id", help="The goal whose next Task end to wait for."
        )
        child.add_argument(
            "--max-wait",
            type=float,
            help="The only timer, in seconds, at most an hour (3600); omitted, it is the hour.",
        )
        child.add_argument(
            "--notify",
            choices=("codex-queue",),
            help="With --task: register the Task's wake with the Host for this Codex thread "
            "(CODEX_THREAD_ID) and return at once; the Host queues one line when the Task ends, "
            "needs a decision or is deferred.",
        )
        child.add_argument(
            "--each-stage",
            action="store_true",
            help="With --task: also return as the Task verifies each stage (STAGE_VERIFIED), a "
            "coverage run's unit among them.",
        )
    elif (noun, verb) == ("committee", "wait"):
        child.add_argument(
            "--update", dest="update_task_id", required=True, help="The date's update Task."
        )
        child.add_argument(
            "--role",
            dest="committee_role",
            required=True,
            help="The member this wait is for: PM, ALPHA, RISK or CRO.",
        )
        child.add_argument(
            "--key",
            dest="committee_key",
            required=True,
            help="That member's key: a specialist's is in its bundle, the PM's in the open's "
            "answer.",
        )
        child.add_argument(
            "--seen",
            dest="committee_seen",
            type=int,
            default=0,
            help="The last floor message seen, as the floor names it or its number (M7 or 7).",
        )
    elif (noun, verb) == ("decision", "wait"):
        child.add_argument(
            "--decision", dest="decision_id", required=True, help="The question's ID."
        )
    elif (noun, verb) == ("tryout", "run"):
        child.add_argument("--sentence", dest="objective", help="The person's trial request.")
    elif (noun, verb) == ("first-use", "prepare"):
        _first_use_options(child)
    elif (noun, verb) == ("strategy-book", "review"):
        child.add_argument(
            "--package",
            dest="strategy_package_id",
            required=True,
            help="The installed strategy package whose book is reviewed.",
        )
        child.add_argument(
            "--dir",
            dest="bundle_root",
            type=Path,
            required=True,
            help="A new/empty folder or this review's own output, one subfolder per unit.",
        )
        child.add_argument(
            "--cro-dir",
            dest="cro_root",
            type=Path,
            help=(
                "The CRO's bundle folder, new/empty, chosen now: the road writes the CRO's bundle "
                "there once the Analysts' answers are in, else beside --dir's folder."
            ),
        )
        child.add_argument(
            "--update",
            dest="update_task_id",
            help="Review this update Task's published positions, bound by their publication, "
            "in place of the strategy's whole-support book.",
        )
        for field in ("evidence_as_of", "preparation_binding_hash"):
            child.add_argument(flag(field), dest=field, help=command_table()["descriptions"][field])
    elif (noun, verb) == ("strategy", "build"):
        child.add_argument(
            "--study",
            dest="study_task_ids",
            action="append",
            metavar="TASK",
            help="The continuation's, written by the build's own wake rerun, not a choice to "
            "make: a study Task the build started before the wake, whose outcome the rerun reads.",
        )
    elif (noun, verb) == ("review", "continue"):
        child.add_argument(
            "--dir",
            dest="bundle_root",
            type=Path,
            required=True,
            help="A bundle folder with its answer.json, or a folder of such bundles.",
        )
        child.add_argument(
            "--cro-dir",
            dest="cro_root",
            type=Path,
            help=(
                "A new/empty folder, or one an earlier CRO bundle holds: this one then goes in a "
                "folder inside it. A review road took its CRO folder at its start "
                "(strategy-book review --cro-dir); it refuses another."
            ),
        )
        child.add_argument(
            "--package",
            dest="strategy_package_id",
            help="After the CRO's answer: the installed strategy whose activation offer to read.",
        )
    elif (noun, verb) == ("model", "scaffold"):
        given = child.add_mutually_exclusive_group(required=True)
        given.add_argument("--file", dest="declaration", help="The model's YAML declaration.")
        given.add_argument(
            "--save-declaration",
            dest="model_declaration_out",
            type=Path,
            help="Write a declaration to edit, from the contract and an installed model's; "
            "scaffold nothing.",
        )
    elif (noun, verb) in {("model", "new"), ("model", "check")}:
        child.add_argument(
            "model_id",
            metavar="NAME",
            help="The model: its file's name in the workspace's models/, without .py"
            + (", or an installed model's id." if verb == "check" else "."),
        )
        if verb == "new":
            child.add_argument(
                "--like",
                dest="start",
                choices=("tuned-ranker",),
                help="Start with a ridge ranker that tunes on purged folds of its training days.",
            )
    elif (noun, verb) == ("model", "show"):
        child.add_argument("--trial", required=True, help="The judged model's trial id.")
    elif noun == "plugin" and verb in {"new", "library", "record", "verify"}:
        child.add_argument(
            "plugin_name",
            metavar="NAME",
            help="The plugin: its folder under the workspace's plugins/.",
        )
        if verb == "new":
            child.add_argument(
                "--kind",
                choices=("factor", "data"),
                default="factor",
                help="What it is: a value for each name and day (factor), or a source of prices "
                "or figures that asks its own addresses (data).",
            )
        elif verb == "library":
            child.add_argument(
                "--confirm",
                dest="library_plan",
                metavar="PLAN",
                help="Install this exact plan. Use only with the person's approval.",
            )
            child.add_argument("--person-said", help="With --confirm, the person's own approval.")
            child.add_argument(
                "--asked", help="With --confirm, the question as asked to the person."
            )
    elif (arguments := STRATEGY_FILE_ARGUMENTS.get((noun, verb))) is not None:
        # A check of nothing named says what each kind of strategy needs.
        seen: dict[str, Any] = {"nargs": "?"} if verb == "check" else {}
        child.add_argument("plugin_name", metavar="NAME", help=arguments["<name>"], **seen)
        if verb == "check":
            child.add_argument("--file", metavar="FILE", help=arguments["--file"])
            child.add_argument("--beside", metavar="SYMBOL", help=arguments["--beside"])
            child.add_argument("--pool", metavar="COLUMN", help=arguments["--pool"])
            child.add_argument("--cash", type=float, metavar="PERCENT", help=arguments["--cash"])
            child.add_argument(
                "--as", choices=("share", "percent", "worth"), help=arguments["--as"]
            )
            child.add_argument("--tries", type=int, metavar="N", help=arguments["--tries"])
            child.add_argument("--kept", metavar="COLUMN", help=arguments["--kept"])
        if "--like" in arguments:
            child.add_argument("--like", dest="start", metavar="FILE", help=arguments["--like"])
            for option, how in RULE_OPTIONS.items():
                child.add_argument(option, help=arguments[option], **how)
    elif (noun, verb) == ("model", "sandbox"):
        child.add_argument("model_id", metavar="ID", help="The model, as its declaration names it.")
        child.add_argument(
            "--file",
            dest="study",
            help="An Alpha study declaration to run, with this model in place of the one it names; "
            "when omitted, the workspace's latest completed Alpha study that names a model.",
        )
        child.add_argument("--keep", action="store_true", help="Keep the copy for inspection.")
    elif (noun, verb) == ("session", "bind"):
        child.add_argument(
            "--usage",
            choices=("read", "off"),
            default="read",
            help="off: neither receive nor read native telemetry for this Session's usage.",
        )
    elif (noun, verb) == ("session", "exporters"):
        child.add_argument(
            "--configure-claude",
            action="store_true",
            help="Only on the person's yes: merge the exporter environment into the project's "
            ".claude/settings.local.json. Without this flag, print both agents' settings only.",
        )
    elif (noun, verb) == ("backup", "restore"):
        child.add_argument(
            "--dir",
            dest="restore_directory",
            required=True,
            help="A new or empty directory the held state is restored onto.",
        )
        child.add_argument(
            "--generation",
            dest="backup_generation",
            help="The generation to restore, by its hash; the newest when omitted.",
        )
        child.add_argument(
            "--workspace-id",
            help="The workspace's identity, when its manifest cannot be read.",
        )
        child.add_argument(
            "--root",
            dest="backup_root",
            type=Path,
            help="The backup root, when not ALPHALATTICE_BACKUP_ROOT or the default.",
        )
    if row.agent and row.follows:
        child.add_argument(
            "--max-wait",
            type=float,
            help="The only timer, in seconds, at most an hour (3600); omitted, it is the hour.",
        )
        child.add_argument(
            "--notify",
            choices=("codex-queue",),
            help="At the first running Task, register its wake with the Host for this Codex "
            "thread (CODEX_THREAD_ID) and return; the wake names this command to run again, "
            "which reuses each finished step.",
        )


SCHEMA_OPERATIONS: Final = frozenset({("PLUGIN_INVOKE",)})
"""Commands whose options, after their own, come from the input schema of what they run."""


def _schema_line(arguments: Sequence[str]) -> bool:
    """Whether the line names a command whose options come from a capability's schema."""
    return any(
        noun in arguments and verb in arguments
        for (noun, verb), operations in _commands().items()
        if operations in SCHEMA_OPERATIONS
    )


def _schema_params(args: argparse.Namespace) -> None:
    """Fold the options a capability's input schema gives (`capability_options`) into
    `--params`, after the Host's listing names the schema; `--help` shows them."""
    options, name = args.schema_options, args.capability
    if name is None or not options:
        return
    from alphalattice.interface.local_application import client  # lazy: read capability schema

    note_loaded(client.__name__)

    listed = client.attached(Path(args.workspace), timeout=args.request_timeout).request(
        {"operation": "PLUGIN_LIST"}
    )
    rows = listed.get("capabilities", ())
    schema = next((row["input_schema"] for row in rows if row["capability"] == name), None)
    if schema is None:  # the Host refuses the capability by name
        return
    from alphalattice.interface.local_application.capability_options import (  # lazy: one command
        capability_parser,
    )

    note_loaded("alphalattice.interface.local_application.capability_options")

    parsed = capability_parser(name, schema, _SchemaParser).parse_args(options)
    given = {k: v for k, v in vars(parsed).items() if v is not None}
    base = _value("params", args.params) if args.params is not None else {}
    if not isinstance(base, dict):
        raise LocalResearchClientError("local_client.document_unreadable")
    args.params = json.dumps({**base, **given})


def _named(arguments: Sequence[str]) -> frozenset[str]:
    """The operation nouns a command line names, for which alone the parser builds flags: one
    parser serves every line naming them (the seam check reads two thousand lines)."""
    return frozenset(arguments) & {noun for noun, _verb in _commands()}


def _shown(positional: str) -> str:
    """How a command's usage writes what it is asked about: one instance, or several names."""
    return f"<{positional}>..." if "array" in _types(positional) else "<id>"


def _operation_fields(
    operations: tuple[str, ...], table: dict[str, Any]
) -> tuple[set[str], str | None, list[str], list[str], str]:
    """Read an operation's field contract and render its usage in declared order, without the
    fields a command's words say."""
    allowed = sorted(set().union(*(_fields(op)[1] for op in operations)) - SAID_FIELDS)
    required = set.intersection(*(set(_fields(op)[0]) for op in operations))
    positional = next(
        (table["positional"][op] for op in operations if op in table["positional"]), None
    )
    documents = [name for name in table["primary"] if name in allowed]
    others = [name for name in allowed if name not in {positional, "status_section", *documents}]
    line = " ".join(
        [
            *([_shown(positional)] if positional else []),
            *(["--file <path>"] if set(documents) & required else []),
            *(flag(name) for name in sorted(required & set(others))),
            *(["[--file <path>]"] if documents and not set(documents) & required else []),
            *(
                [f"[{' '.join(flag(name) for name in sorted(set(others) - required))}]"]
                if set(others) - required
                else []
            ),
        ]
    )
    return required, positional, documents, others, line


@functools.cache
def command_parser(
    named: frozenset[str] | None = None, *, retired_request: bool = False
) -> _Parser:
    """Build the command-line parser for the selected nouns.

    With ``named``, only the operations named by the command line receive flags;
    building all operations dominates the cost of a call.
    """
    parser = _Parser(
        prog="alphalattice",
        description="Every AlphaLattice operation by name:\n"
        "  alphalattice [global options] <object> <action> [<id>] [--flag ...]\n\n" + _VERSION_HELP,
        epilog=_epilog(),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    _global_options(parser, anywhere=False)
    nouns = parser.add_subparsers(
        dest="noun", required=True, metavar="<object>", help="One of the objects below."
    )
    start = nouns.add_parser("serve", description=ROOT_COMMANDS["serve"])
    _serve_options(start)
    example = nouns.add_parser("demo", description=ROOT_COMMANDS["demo"])
    example.add_argument("--port", type=int, default=0, help="The port; the system picks one.")
    example.add_argument("--no-browser", action="store_true", help="Print the link alone.")
    shown = "Its research as a model of a good one, to read before a first research; no evidence."
    example.add_subparsers(dest="verb", metavar="show").add_parser(
        "show", help=shown, description=shown
    )
    if retired_request:
        whole = nouns.add_parser("request", add_help=False)
        whole.add_argument("--file", type=Path)
        whole.add_argument("--from", dest="from_response", type=Path)
        whole.add_argument("--action")
        whole.add_argument("--choices", type=Path)
        _answers(whole, declaration=True)
    by_noun: dict[str, argparse._SubParsersAction[Any]] = {}
    by_noun["search"] = nouns.add_parser("search", description=_NOUN_WORDS).add_subparsers(
        dest="verb", required=True
    )
    said = ROOT_COMMANDS["search docs"]
    asked = by_noun["search"].add_parser("docs", help=said, description=said)
    asked.add_argument(
        "sentence", type=_sentence, help="What you want to do or to know, in your own words."
    )
    profile = registered_commands()
    for (noun, verb), row in profile.local.items():
        if noun not in by_noun:
            by_noun[noun] = nouns.add_parser(noun, description=_NOUN_WORDS).add_subparsers(
                dest="verb", required=True
            )
        child = by_noun[noun].add_parser(verb, help=row.purpose, description=row.purpose)
        child.set_defaults(client_command=row.words, local_registration=row)
        _client_command(child, row)
        head = answer_heads.HEADS.get((noun, verb))  # what a head leaves out is read by --section
        _section(child, wanted=verb == "wait" or (head is not None and not head.kept_by))
    table = command_table()
    for (noun, verb), operations in sorted(profile.operations.items()):
        if noun not in by_noun:
            by_noun[noun] = nouns.add_parser(noun, description=_NOUN_WORDS).add_subparsers(
                dest="verb", required=True
            )
        if named is not None and noun not in named:
            continue
        purpose = " Or: ".join(dict.fromkeys(table["purposes"][op] for op in operations))
        person = any(op in table["person_only"] for op in operations)
        required, positional, documents, others, line = _operation_fields(operations, table)
        # One line per action, what it does then its contract: help shows each use (F3).
        child = by_noun[noun].add_parser(
            verb,
            help=f"{purpose}{' (the person decides it)' if person else ''}  {line}".strip(),
            description=f"{purpose.rstrip('.')}{_person_words(operations, table)}"
            if person
            else purpose,
            add_help=operations not in SCHEMA_OPERATIONS,  # its help reads its schema too
        )
        child.set_defaults(operations=operations)
        if positional:
            many = "array" in _types(positional)
            child.add_argument(
                positional,
                nargs="*" if many else "?",
                # one its released flag may give too leaves the flag's word where it stands
                default=argparse.SUPPRESS if operations in FLAG_KEPT else None,
                metavar="NAME" if many else "ID",
                help=_field_help(positional, required, operations[0]),
            )
        if positional and operations in FLAG_KEPT:
            child.add_argument(*_flags(noun, positional), dest=positional, help=argparse.SUPPRESS)
        if documents:
            child.add_argument(
                "--file",
                dest="primary_file",
                metavar="PATH",
                help=" ".join(
                    part
                    for part in (
                        "required unless --from supplies it;" if set(documents) & required else "",
                        _field_help(documents[0], set()) or "The command's document",
                        "(YAML or JSON; `-` reads stdin).",
                    )
                    if part
                ),
            )
        for name in others:
            # A read's yes-or-no option given alone is the yes; a setting is always said whole.
            asks = _types(name) == {"boolean"} and set(operations) <= set(table["reads"])
            alone: dict[str, Any] = {"nargs": "?", "const": "true"} if asks else {}
            if name in GIVEN_AGAIN:
                alone = {"action": "append"}
            child.add_argument(
                *_flags(noun, name), dest=name, help=_field_help(name, required), **alone
            )
        if "sql" in others:
            child.add_argument("_sql_positional", nargs="?", help=argparse.SUPPRESS)
            for name in cli_contract.SQL_ALIASES:
                child.add_argument(
                    "--" + name.replace("_", "-"),
                    dest="_sql_alias_" + name,
                    help=argparse.SUPPRESS,
                )
        if (noun, verb) == ("strategy", "show"):
            child.add_argument(
                "--trial", help="Read the fit settings for a judged strategy's trial."
            )
        if operations == ("ROAD_RUN",):
            child.add_argument(
                "--notify",
                choices=("codex-queue",),
                help="Register the road's wake with the Host for this Codex thread "
                "(CODEX_THREAD_ID) and return at once; the Host queues one line when the road "
                "reaches its next checkpoint.",
            )
        if "person_confirmation" in others:
            _person_confirmation_options(child)
        child.add_argument(
            "--from",
            dest="from_answer",
            type=Path,
            help="Start from a saved answer (- is stdin): a draft's plan, the answer's next "
            "request for this operation, or its Task; the fields given fill it.",
        )
        child.add_argument(
            "--choices",
            type=Path,
            help="With --from: a YAML or JSON file of the open choices the next request leaves.",
        )
        _answers(child, declaration=bool(set(operations) & declaration_operations()))
        child.add_argument(
            "--list-next",
            action="store_true",
            help="Show the next requests as commands, each listed item's too, as the "
            "answer's data in its one envelope; compact, a page at a time (next_left names the "
            "next page's --next-from).",
        )
        child.add_argument(
            "--next-from",
            type=int,
            default=0,
            metavar="N",
            help="With --list-next: list from the Nth entry, commands then templates.",
        )
        _section(child)
    # Every command reads the global options after its action too, as GNU reads options
    # anywhere on the line: AX14's agent put --view full after the action.
    for command in command_parsers(parser):
        _global_options(command, anywhere=True)
    return parser


def _person_confirmation_options(child: argparse.ArgumentParser) -> None:
    """Declare the existing person relay's question, repeat nonce and optional catalog code."""
    child.add_argument(
        "--question-code",
        dest="person_question_code",
        metavar="CODE",
        help="With --person-said: the registered question's code; the Host takes its words.",
    )
    child.add_argument(
        "--asked",
        dest="person_asked",
        metavar="QUESTION",
        help="With --person-said: the one-line question you asked the person, as asked; "
        "with --question-code, the words you showed them, kept beside its registered words.",
    )
    child.add_argument(
        "--question-id",
        help="With --person-said: the id of the question the Host offered (a road's, or a "
        "registered question's).",
    )
    child.add_argument(
        "--repeat",
        dest="person_repeat",
        metavar="NONCE",
        help="With --person-said: the person's next yes to a decision already made, by "
        "the nonce its refusal named.",
    )


def _data_root(value: str) -> Path:
    """A `--data-root` the parser reads: the entry has applied every valid one, so this refuses
    one that names no absolute folder rather than take it as the current directory."""
    try:
        return Path(absolute_data_root(value, DATA_ROOT_OPTION))
    except DataRootInvalid as error:
        raise argparse.ArgumentTypeError(str(error)) from error


def refuse_usage(message: str) -> int:
    """Refuse a command line the entry's data-root pre-parser found unusable, before any command
    runs, as the parser refuses a usage error; returns its exit code."""
    try:
        command_parser(frozenset()).error(message)
    except SystemExit as stopped:
        return int(stopped.code or 0)
    return 0


def _global_options(parser: argparse.ArgumentParser, *, anywhere: bool) -> None:
    """The options that set the context a command works in, declared once.

    The root reads them before the object; ``anywhere`` adds them to one command, read after
    its action and left out of its help, so a value given there wins and an absent one keeps
    the root's. A command's own option of the same name keeps its own meaning
    (`activity wait --goal`).
    """
    own = {name for action in parser._actions for name in action.option_strings}
    later: dict[str, Any] = (
        {"default": argparse.SUPPRESS, "help": argparse.SUPPRESS} if anywhere else {}
    )

    def add(name: str, **spec: Any) -> None:
        if name not in own:
            parser.add_argument(name, **{**spec, **later})

    add(
        "--workspace",
        type=Path,
        help="The workspace's folder; left out, the one this agent session is bound to "
        "(`session bind`).",
    )
    add(
        "--data-root",
        type=_data_root,
        help="The data root's folder for this command and the Host it starts; left out, "
        "ALPHALATTICE_DATA_ROOT, else the application data folder.",
    )
    add(
        "--view",
        choices=("compact", "full", "summary"),
        help=worded("cli.read.view"),
    )
    add("--request-timeout", type=float, default=DEFAULT_HTTP_WAIT_SECONDS)
    add(
        "--goal",
        help="The goal ID on a goal command, or the goal this request works for "
        "where no agent session has taken one.",
    )
    add(
        "--lang",
        choices=("en", "zh"),
        default="en",
        help="The language of an answer's detail; codes and next actions stay English.",
    )


def _own_needs(command: argparse.ArgumentParser, declared: str) -> list[str]:
    """What a client's own command needs: as its parser requires it, and as it is `declared`."""

    def written(action: argparse.Action) -> str:
        if action.option_strings:
            return action.option_strings[-1]
        return f"<{str(action.metavar or action.dest).lower()}>"

    either = [one for one in command._mutually_exclusive_groups if one.required]
    return [written(one) for one in command._actions if one.required] + [
        *(" or ".join(written(one) for one in group._group_actions) for group in either),
        *([declared] if declared else []),
    ]


def _operation_needs(operations: tuple[str, ...]) -> list[str]:
    """What every way to ask one of `operations` needs, then the inputs that tell the ways apart,
    `a or b`, unless one way asks nothing more."""
    table = command_table()

    def written(operation: str, name: str) -> str:
        if name == table["positional"].get(operation):
            return _shown(name)
        return "--file" if name in table["primary"] else flag(name)

    ways = [
        {written(one, name): None for name in (*sorted(_fields(one)[0] - SAID_FIELDS), *group)}
        for one in operations
        for group in table["alternatives"].get(one, [()])
    ]
    every = [name for name in ways[0] if all(name in way for way in ways)]
    apart = dict.fromkeys(" ".join(name for name in way if name not in every) for way in ways)
    return every if "" in apart else [*every, " or ".join(apart)]


def needs() -> dict[str, list[str]]:
    """What each command cannot run without, as its line writes it, by the command's words."""
    profile = registered_commands()
    nouns = {noun for noun, _verb in profile.local} | {
        name.partition(" ")[0] for name in ROOT_COMMANDS
    }
    declared = {" ".join(words): row.needs for words, row in profile.local.items()}
    own = {
        (name := one.prog.removeprefix("alphalattice ")): _own_needs(one, declared.get(name, ""))
        for one in command_parsers(command_parser(frozenset(nouns)))
    }
    asked = {" ".join(words): _operation_needs(one) for words, one in profile.operations.items()}
    return own | asked


def _epilog() -> str:
    """The top-level help after its options: the common path, then every object grouped in the
    research's order with what it is, as the registry declares them (Git's help)."""
    table = command_table()
    shown, fields = table["positional"], table["fields"]
    path = ", ".join(
        command
        + (
            " <id>"
            if any(shown.get(op) in fields[op]["required"] for op in table["commands"][command])
            else ""
        )
        for command in table["common_path"]
    )
    groups = "\n".join(
        f"  {group}:\n" + "\n".join(f"    {noun:<18}{purpose}" for noun, purpose in nouns)
        for group, nouns in table["help_groups"]
    )
    closing = (
        "Every answer is one JSON envelope naming its context; exit by outcome: 0 OK, "
        "1 INVALID_INPUT, 2 REFUSED, 3 PENDING, 4 NO_HOST, 5 NO_ANSWER. `alphalattice <object> "
        "--help` lists "
        "its actions and what each does; `<object> <action> --help` its flags. --wait follows a "
        "run's Task; a command reads its one document by --file <path>, - for stdin."
    )
    return (
        textwrap.fill(f"The common path: {path}.", 79)
        + f"\n\nObjects, in the research's order:\n{groups}\n\n"
        + textwrap.fill(closing, 79)
    )


_NOUN_WORDS: Final = (
    "Each action says what it does, then its positional <id>, its required flags and its "
    "optional ones in brackets. Every action also takes --from (a saved answer), --choices, "
    "--output, --section, --list-next and --wait. An action whose answer supplies an editable "
    "declaration also takes --save-declaration, as its help shows; `schema show <command>` "
    "prints a request's whole schema."
)


def _field_help(
    name: str, required: set[str] | frozenset[str], operation: str | None = None
) -> str | None:
    """A field's meaning and limits from its contract (SC3), for its flag's help."""
    table = command_table()
    kinds = _types(name)
    parts = [
        "required unless --from supplies it;" if name in required else "",
        operation_field_words(name, table["descriptions"].get(name, ""), operation),
        f"({table['limits'][name]})" if name in table["limits"] else "",
        "A list: JSON, or @<file>."
        if "array" in kinds
        and "object" not in kinds
        and name not in table["positional"].values()
        and name not in GIVEN_AGAIN
        else "",
    ]
    return " ".join(part for part in parts if part) or None


def _client_fields(parser: argparse.ArgumentParser, args: argparse.Namespace) -> dict[str, Any]:
    """The client's own waiter or agent verb, in the fields the research client's `run`
    reads."""
    if args.client_command == ("tryout", "run"):
        return {"command": "tryout", "objective": _as_said(args.objective)}
    if args.client_command in {("storage", "reclaim"), ("source", "forget")}:
        plan = args.storage_reclaim_confirmation
        args.asked, args.person_said = _as_said(args.asked), _as_said(args.person_said)
        if plan is None and (args.asked is not None or args.person_said is not None):
            parser.error("--asked and --person-said require --confirm")
        if plan is not None and not (
            (args.asked or "").strip() and (args.person_said or "").strip()
        ):
            parser.error("--confirm requires --asked and --person-said")
        return {
            "command": "storage-reclaim",
            "source_name": getattr(args, "source_name", None),
            "storage_reclaim_confirmation": (plan, args.asked, args.person_said) if plan else None,
        }
    row: LocalCommand = args.local_registration
    if row.agent:
        fields = [field for _flag, field in row.fields]
        fields += ["max_wait", "notify"] if row.follows else []
        given = {field: getattr(args, field) for field in fields}
        if "objective" in given:  # the first use's sentence
            given["objective"] = _as_said(given["objective"])
        return {"command": row.agent, **given}
    return {
        "command": "activity-wait",
        "task_id": args.task_id,
        "goal_id": args.wait_goal_id,
        "each_stage": args.each_stage,
        "max_wait": args.max_wait,
        "notify": args.notify,
    }


def schema(operation: str) -> dict[str, Any]:
    """One operation as a caller writes it, answered without a Host.

    It is read from the registry and the request document's own schema, and nothing here is a
    second copy of either.
    """
    from alphalattice.interface.local_application.answers import ANSWERS  # lazy: schema read
    from alphalattice.interface.local_application.portfolio_research import (  # lazy: schema read
        full_request_document,
    )

    note_loaded(
        "alphalattice.interface.local_application.answers",
        "alphalattice.interface.local_application.portfolio_research",
    )

    required, allowed = _fields(operation)
    command = next((name for name, ops in _commands().items() if operation in ops), None)
    request = operation_schema(
        full_request_document().model_json_schema(),
        ["operation", *sorted(allowed)],
        operation=operation,
        required=required,
    )
    request = {
        "type": "object",
        "additionalProperties": False,
        **request,
    }
    shown = command_table()["positional"].get(operation)
    quoting = shell()
    invocation = (
        join(["alphalattice", *command, *([_shown(shown)] if shown else [])], quoting)
        if command
        else None
    )
    answer = ANSWERS.get(operation)
    written = _WRITTEN_BY.get(operation)
    lines = [
        f"# {operation}: {invocation}"
        if invocation
        else f"# {operation}: sent by a composed client flow",
        *([f"# Its declaration is written elsewhere: {written}."] if written else []),
        f"operation: {operation}",
    ]
    for name in sorted(allowed):
        kinds = " or ".join(sorted(_types(name))) or "a value"
        if name in required:
            lines.append(f"{name}:  # required; {kinds}")
        else:
            lines.append(f"# {name}:  # optional; {kinds}")
    return {
        "operation": operation,
        **({"command": invocation} if invocation else {}),
        "required": sorted(required),
        "allowed": sorted(allowed),
        **request,
        "answer_schema": None if answer is None else answer.model_json_schema(),
        **({"written_by": written} if written else {}),
        **(
            {"declaration_sections": _declaration_sections()}
            if operation == "EXPERIMENT_PLAN"
            else {}
        ),
        **({"answer_parts": parts} if (parts := _answer_parts(operation)) else {}),
        "template": "\n".join(lines) + "\n",
    }


def _answer_parts(operation: str) -> dict[str, Any] | None:
    """The nested parts an answer carries for each study kind, outlined from their owners' models.

    A Factor study's readback holds its receipt and its deterministic result, each an owner's
    model; an agent asks for one of their parts with ``--section`` instead of reading the whole
    answer again (an AX0 run read it whole seven times).

    Args:
        operation: The operation whose answer is described.

    Returns:
        Each study kind's parts, or None for an operation without them.
    """
    if operation != "EXPERIMENT_READBACK":
        return None
    from alphalattice.foundation.factor_research.experiments.authoring import (  # lazy: readback
        FACTOR_EXPERIMENT_KIND,
    )
    from alphalattice.foundation.factor_research.experiments.development_evidence import (
        FactorDevelopmentReceipt,
    )
    from alphalattice.foundation.factor_research.programs.program import (
        FactorResearchDeterministicEvidence,
    )
    from alphalattice.interface.local_application.answers import outline  # lazy: readback schema

    note_loaded(
        "alphalattice.foundation.factor_research.experiments.authoring",
        "alphalattice.foundation.factor_research.experiments.development_evidence",
        "alphalattice.foundation.factor_research.programs.program",
        "alphalattice.interface.local_application.answers",
    )

    return {
        FACTOR_EXPERIMENT_KIND: {
            "receipt": outline(FactorDevelopmentReceipt),
            "result": outline(FactorResearchDeterministicEvidence),
        }
    }


def _declaration_sections() -> dict[str, Any]:
    """Each Desk's section of an experiment declaration, by its contract (SC3)."""
    from alphalattice.foundation.factor_research.experiments.authoring import (  # lazy: schema read
        FactorSection,
    )
    from alphalattice.investment.alpha_research.experiments.authoring import (
        AlphaDevelopmentSection,
    )
    from alphalattice.investment.alpha_research.experiments.lifecycle_authoring import (
        AlphaLifecycleSection,
    )
    from alphalattice.investment.portfolio_strategy_lab.application import (  # lazy: schema
        availability,
    )
    from alphalattice.investment.portfolio_strategy_lab.application.research_experiment import (
        PortfolioExperimentSpec,
    )
    from alphalattice.investment.risk_research.experiments.compiler import RiskSection

    note_loaded(
        "alphalattice.foundation.factor_research.experiments.authoring",
        "alphalattice.investment.alpha_research.experiments.authoring",
        "alphalattice.investment.alpha_research.experiments.lifecycle_authoring",
        availability.__name__,
        "alphalattice.investment.portfolio_strategy_lab.application.research_experiment",
        "alphalattice.investment.risk_research.experiments.compiler",
    )

    return {
        "alpha": AlphaDevelopmentSection.model_json_schema(),
        "alpha (MODEL_LIFECYCLE_REPLAY)": AlphaLifecycleSection.model_json_schema(),
        "factor": FactorSection.model_json_schema(),
        # The declaration's schema, and what the catalog holds that a study may not declare
        # yet, with why.
        "portfolio": {
            **PortfolioExperimentSpec.model_json_schema(),
            "not_available": list(availability.NOT_AVAILABLE),
        },
        "risk": RiskSection.model_json_schema(),
    }


_PERSON_ONLY_WORDS = (
    ": the person decides it: ask them in one line and, on a clear yes, send it with "
    "--person-said and --asked; without their yes, a client's or an Agent's request is refused."
)


def _person_words(operations: tuple[str, ...], table: dict[str, Any]) -> str:
    """Who completes a person's step: the person, or for a first-use step also the agent the
    person's first-use goal delegates it to."""
    if set(operations) & set(table["first_use"]):
        return (
            ": the person decides it, or the agent running this workspace's first-use goal, "
            "opened from the person's sentence, for that goal's hours; otherwise ask the person "
            "in one line and, on a clear yes, send it with --person-said and --asked."
        )
    return _PERSON_ONLY_WORDS


_WRITTEN_BY = {
    "EXPERIMENT_PLAN": (
        "`study controls` writes a new study's declaration and `study draft` a "
        "continuation's (`foundation draft` and `book draft` a study built on another's). "
        "Give the answer to the study command's plan action with `--from`"
    ),
    "RESEARCH_STRATEGY_PLAN": (
        "`strategy controls` names the completed parents and the declaration's schema"
    ),
    "FEATURE_CATALOG_PLAN": "`feature controls` gives a feature declaration's controls",
    "GOAL_OPEN": "`schema show goal` gives the goal declaration's schema",
    "GOAL_REVISE": "`schema show goal` gives the goal declaration's schema",
    "GOAL_SUBMIT": "`schema show goal` gives the completion document's schema",
}
"""The operations whose declaration a command writes, where the template alone holds none
(the `EXPERIMENT_PLAN` template held only its operation, which the Host refuses)."""


def _restore(
    args: argparse.Namespace,
    started: float,
    restore: Callable[..., dict[str, Any]] | None,
) -> int:
    """Restore a backup generation with no Host: the workspace it names may be lost."""
    answer: dict[str, Any] | None = None
    code = "local_client.restore_unavailable"
    if restore is not None:
        try:
            answer = restore(
                args.workspace,
                Path(args.restore_directory),
                workspace_id=args.workspace_id,
                generation_hash=args.backup_generation,
                root=args.backup_root,
            )
        except (ValueError, OSError) as error:
            code = public_failure(error, "workspace_backup.restore_failed")
    elapsed = time.perf_counter() - started
    if answer is not None:
        print(
            answer_json(
                envelope(
                    operation="WORKSPACE_RESTORE",
                    outcome="OK",
                    body=answer,
                    elapsed_seconds=elapsed,
                    **_saved(args, answer),
                ),
            )
        )
        return 0
    refusal = client_refusal(code)
    refused_body = {
        "status": "REFUSED",
        "failure_code": code,
        "detail": refusal.detail,
        "next_action": refusal.next_action,
    }
    print(
        answer_json(
            envelope(
                operation="WORKSPACE_RESTORE",
                outcome=refusal.outcome,
                body=None,
                elapsed_seconds=elapsed,
                status="REFUSED",
                failure_code=code,
                detail=refusal.detail,
                next_action=refusal.next_action,
                **_saved(args, refused_body),
            ),
        )
    )
    return EXIT_CODES[refusal.outcome]


def _saved(args: argparse.Namespace, body: dict[str, Any]) -> dict[str, Any]:
    """Save the exact owner answer; only a saved refusal permits replacement on retry."""
    output = getattr(args, "output", None)
    if output is None:
        return {}
    from alphalattice.interface.local_application import client  # lazy: save selected output

    note_loaded(client.__name__)

    try:
        replace = client.output_replacement(output)
        client._save_output(output, body, getattr(args, "format", "json"), replace=replace)
    except LocalResearchClientError as error:
        code = public_failure(error, "local_client.output_write_refused")
        refusal = client_refusal(code)
        return {
            "local_failure": {
                "failure_code": code,
                "detail": refusal.detail,
                "next_action": refusal.next_action,
            }
        }
    return client.output_fields(output, replaced=replace)


def _sandbox(
    args: argparse.Namespace,
    started: float,
    sandbox: Callable[..., dict[str, Any]] | None,
) -> int:
    """`model sandbox`, with no Host: the workspace is copied at rest (EX)."""
    answer: dict[str, Any] | None = None
    code = "local_client.sandbox_unavailable"
    if sandbox is not None:
        try:
            answer = sandbox(
                args.workspace,
                args.model_id,
                study=Path(str(args.study).removeprefix("@")) if args.study else None,
                keep=bool(args.keep),
            )
        except (ValueError, OSError) as error:
            code = public_failure(error, "model_sandbox.failed")
    elapsed = time.perf_counter() - started
    if answer is not None:
        print(
            answer_json(
                envelope(
                    operation="MODEL_SANDBOX",
                    outcome="OK",
                    body=answer,
                    elapsed_seconds=elapsed,
                    **_saved(args, answer),
                ),
            )
        )
        return 0
    refusal = client_refusal(code)
    refused_body = {
        "status": "REFUSED",
        "failure_code": code,
        "detail": refusal.detail,
        "next_action": refusal.next_action,
    }
    print(
        answer_json(
            envelope(
                operation="MODEL_SANDBOX",
                outcome=refusal.outcome,
                body=None,
                elapsed_seconds=elapsed,
                status="REFUSED",
                failure_code=code,
                detail=refusal.detail,
                next_action=refusal.next_action,
                **_saved(args, refused_body),
            ),
        )
    )
    return EXIT_CODES[refusal.outcome]


def _model_refused(
    args: argparse.Namespace,
    operation: str,
    started: float,
    code: str,
    *,
    refusal: ClientRefusal | None = None,
) -> int:
    """Keep model-command refusals identical on stdout and in saved answers."""
    refusal = refusal or client_refusal(code)
    refused_body = {
        "status": "REFUSED",
        "failure_code": code,
        "detail": refusal.detail,
        "next_action": refusal.next_action,
    }
    print(
        answer_json(
            envelope(
                operation=operation,
                outcome=refusal.outcome,
                body=None,
                elapsed_seconds=time.perf_counter() - started,
                status="REFUSED",
                failure_code=code,
                detail=refusal.detail,
                next_action=refusal.next_action,
                **_saved(args, refused_body),
            ),
        )
    )
    return EXIT_CODES[refusal.outcome]


def _model(args: argparse.Namespace, started: float) -> int:
    """`model scaffold` and `model check`, with no Host: a model's files are the checkout's (EX).

    A contract that fails is refused by its first failing check's code, with every finding in the
    answer; a refusal says the way on (OP12).
    """
    scaffold = args.client_command == ("model", "scaffold")
    operation = "MODEL_SCAFFOLD" if scaffold else "MODEL_CHECK"
    written = getattr(args, "model_declaration_out", None)
    if scaffold and written is not None:
        # The first step of a model of one's own: a declaration to edit.
        from alphalattice.capabilities.alpha_modeling.model_scaffold import declaration_template
        from alphalattice.interface.local_application import client  # lazy: model command output

        note_loaded(client.__name__, "alphalattice.capabilities.alpha_modeling.model_scaffold")

        try:
            client._write_new(written, declaration_template().encode("utf-8"))
        except LocalResearchClientError as error:
            code = public_failure(error, "local_client.output_write_refused")
            return _model_refused(args, operation, started, code)
        body = {
            "status": "DECLARATION_WRITTEN",
            "declaration_file": str(written.resolve()),
        }
        again = [*command_prefix(), "model", "scaffold", "--file", str(written)]
        print(
            answer_json(
                envelope(
                    operation=operation,
                    outcome="OK",
                    body=body,
                    elapsed_seconds=time.perf_counter() - started,
                    next_commands={"scaffold": join(again, shell())},
                    **_saved(args, body),
                ),
            )
        )
        return EXIT_CODES["OK"]
    try:
        if scaffold:
            from alphalattice.capabilities.alpha_modeling.model_scaffold import scaffold_model

            note_loaded("alphalattice.capabilities.alpha_modeling.model_scaffold")

            answer = scaffold_model(Path(str(args.declaration).removeprefix("@")))
        else:
            from alphalattice.capabilities.alpha_modeling.model_contract import check_model

            note_loaded("alphalattice.capabilities.alpha_modeling.model_contract")

            answer = check_model(args.model_id)
    except (ValueError, OSError) as error:
        code = public_failure(error, "model_extension.refused")
        if scaffold and code == "model_declaration.invalid":
            code += _declaration_fields(Path(str(args.declaration)))
        return _model_refused(args, operation, started, code)
    failed = next((row["code"] for row in answer.get("findings", ()) if row["code"]), None)
    check = [*command_prefix(), "model", "check", str(answer["model_id"])]
    offers = {"next_commands": {"check": join(check, shell())}} if scaffold else None
    return _checked(args, operation, started, answer, failed, offers=offers)


def _checked(
    args: argparse.Namespace,
    operation: str,
    started: float,
    answer: dict[str, Any],
    failed: str | None,
    detail: str | None = None,
    *,
    offers: Mapping[str, Any] | None = None,
) -> int:
    """Print a check's answer: OK, with the commands that may follow, or refused by its first
    failing check's code, in the words given or else the code's own."""
    found = client_refusal(failed) if failed else None
    outcome: Outcome = found.outcome if found else "OK"
    extra: dict[str, Any] = {"next_action": found.next_action} if found else {}
    print(
        answer_json(
            envelope(
                operation=operation,
                outcome=outcome,
                body=answer,
                elapsed_seconds=time.perf_counter() - started,
                failure_code=failed,
                detail=(detail or found.detail) if found else None,
                **extra,
                **(offers or {}),
                **_saved(args, answer),
            ),
        )
    )
    return EXIT_CODES[outcome]


def _plugin(
    args: argparse.Namespace,
    started: float,
    plugin: Callable[..., dict[str, Any]] | None,
    common: Mapping[str, Any],
) -> int:
    """`plugin new`, `library`, `record` and `verify`, and `new` and `check` of a strategy or a
    model, with no Host: the workspace's own code. A check that fails is refused by its first
    fault's code, with what is wrong and what to change. A check of returns by day is a question
    the Host answers, sent as any other."""
    noun, verb = args.client_command
    operation = f"{noun}_{verb}".upper()
    if plugin is None:
        return _model_refused(args, operation, started, "local_client.plugin_unavailable")
    try:
        chosen: dict[str, Any] = {}
        if verb == "new":
            if noun == "model":
                chosen = {"start": args.start} if args.start is not None else {}
            elif noun == "strategy":
                chosen = {"start": args.start, "rule": rule_asked(args)}
            else:
                chosen = {"kind": args.kind}
        elif verb == "record":  # its addresses, before the first is asked
            chosen = {"say": partial(print, file=sys.stderr, flush=True)}  # noqa: TID251
        elif verb == "library":
            chosen = {
                "confirm": args.library_plan,
                "said": _as_said(args.person_said),
                "asked": _as_said(args.asked),
            }
        name = args.model_id if noun == "model" else args.plugin_name
        if (noun, verb) == ("strategy", "check") and (handed := _a_file(name)) is not None:
            name = str(handed)
        answer = plugin(Path(args.workspace), (noun, verb), name, **chosen)
        question = answer.get("question")
        said = ("beside", "pool", "cash", "as", "tries", "kept")
        options = {k: getattr(args, k, None) for k in said}
        asked = {k: v for k, v in options.items() if v is not None}
        if asked and question is None:
            raise ValueError("strategy_check.only_of_returns")
    except (ValueError, OSError) as error:
        code = public_failure(error, "plugin_new.refused")
        if code.startswith("research_workspace.") and (manifest_words := refusal_words(code)):
            return _model_refused(
                args,
                operation,
                started,
                code,
                refusal=ClientRefusal(
                    "REFUSED", manifest_words["next_action"], manifest_words["detail"]
                ),
            )
        return _model_refused(args, operation, started, code)
    if question is not None:
        question["steps"][0] |= asked
        return _put_to_the_host(question, common, f"{noun} {verb}")
    failed = answer.get("failed") or {}
    if not failed:
        offers = _may_follow(args, noun, name, str(answer["status"]))
        return _checked(args, operation, started, answer, None, offers=offers)
    if answer.get("next_action") == "SERVE_A_RESEARCH_WORKSPACE":
        serve = join(terminal_serve_command(Path(args.workspace)), shell())
        failed["change"] += (
            f" Then run `{serve}` and retry the {noun} command. "
            "If this project has completed first use in another workspace, "
            "add `--new-research` only if you intend to start separate research."
        )
    words = f"{failed['what']}; {failed['change']}"
    return _checked(args, operation, started, answer, failed["code"], words)


def _a_file(name: str | None) -> Path | None:
    """The place of a file that a line names: a table, there or not, or any other that is there."""
    path = cli_invocation.cwd() / Path(name or "").expanduser()
    table = path.suffix.lower() == ".csv"
    return path if table or (path.suffix and path.is_file()) else None


def _handed_a_file(args: argparse.Namespace) -> Path | None:
    """The file that `strategy check` was handed, by its place or as its `--file`; None for any
    other line."""
    if getattr(args, "client_command", None) != ("strategy", "check"):
        return None
    if args.file is not None:
        if args.plugin_name not in (None, args.file):
            raise LocalResearchClientError("strategy_check.one_file")
        args.plugin_name, args.file = args.file, None
    return _a_file(args.plugin_name)


def _put_to_the_host(document: dict[str, Any], common: Mapping[str, Any], command: str) -> int:
    """Send one question a local command came to, and print its answer as a request's own."""
    from alphalattice.interface.local_application import client  # lazy: dispatch through the client

    note_loaded(client.__name__)
    left = ("file", "primary_file", "from_response", "action", "max_wait", "declaration")
    request = argparse.Namespace(
        **common,
        **dict.fromkeys(left),
        command="request",
        operation=document["operation"],
        format="json",
        wait=False,
        list_next=False,
        next_from=0,
    )
    return client.run(
        request, document_override=document, document_form=partial(_refused_form, command)
    )


def _may_follow(args: argparse.Namespace, noun: str, name: str, status: str) -> dict[str, Any]:
    """The commands that may follow a file or plugin of one's own, by what was done with it, each
    with what it gives."""
    from alphalattice.interface.local_application.what_follows import (  # lazy: a file was written
        laid_out,
    )

    prefix = entry(args.workspace)
    verbs = {
        ("strategy", "WRITTEN"): ("check",),
        ("model", "WRITTEN"): ("check",),
        # A source is verified against its recording, so its one step is to record it.
        ("plugin", "WRITTEN"): ("record" if getattr(args, "kind", "") == "data" else "verify",),
        ("plugin", "LIBRARY_INSTALLED"): ("record",),
        ("plugin", "RECORDED"): ("verify",),
    }.get((noun, status), ())
    offers: dict[str, Any] = {}
    if verbs:
        offers["next_commands"] = {v: join([*prefix, noun, v, name], shell()) for v in verbs}
    if noun != "plugin" and status == "PASSED":
        given = ("strategy_idea", "strategy_label", "strategy_chance")
        request: dict[str, object] = {"operation": "STRATEGY_JUDGE", "strategy_file": [name]}
        request |= {field: f"<{field}>" for field in given}
        request |= {"file_kind": "model"} if noun == "model" else {}
        line = request_command(request, prefix=prefix)
        offers["next_templates"] = {"judge": {"command": line, "choose": [*given]}}
    return laid_out(offers, room=None, measure=printed_size, language=ANSWER_LANGUAGE.get())


def _checks_its_own_model(args: argparse.Namespace) -> bool:
    """Whether `model check` names a file of the workspace's models/, not an installed model."""
    return (
        getattr(args, "client_command", None) == ("model", "check")
        and args.workspace is not None
        and (Path(args.workspace) / "models" / f"{args.model_id}.py").is_file()
    )


def _declaration_fields(path: Path) -> str:
    """The fields a refused model declaration misses or gets wrong, after the code's colon.

    Read here, in the CLI, so the declaration's module, which number-deciding closures hold,
    keeps its bytes.
    """

    import yaml  # type: ignore[import-untyped]  # lazy: only model declarations read this YAML
    from pydantic import ValidationError  # lazy: only model declarations raise it here

    from alphalattice.capabilities.alpha_modeling.declaration import AlphaModelDeclaration

    note_loaded(yaml.__name__, "pydantic", "alphalattice.capabilities.alpha_modeling.declaration")

    try:
        AlphaModelDeclaration.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
    except ValidationError as error:
        fields = sorted({str(item["loc"][0]) for item in error.errors() if item.get("loc")})
        return ":" + ",".join(fields) if fields else ""
    except (OSError, yaml.YAMLError):
        return ""
    return ""


def _demo(args: argparse.Namespace, started: float, *, line: Sequence[str]) -> int:
    """Open the example, or print its research; it reads no workspace and asks no Host."""
    from alphalattice.interface.local_application import (  # lazy: the example alone
        example_host,
        example_pack,
    )

    note_loaded(example_host.__name__)
    try:
        if args.verb is None:
            return example_host.open_example(args.port, browser=not args.no_browser)
        shown = example_pack.example_research(example_pack.read_example(), ANSWER_LANGUAGE.get())
        body = {"status": "EXAMPLE_RESEARCH", "detail": worded("example.research"), **shown}
        elapsed = time.perf_counter() - started
        print(
            answer_json(
                envelope(operation="DEMO_SHOW", outcome="OK", body=body, elapsed_seconds=elapsed)
            )
        )
        return EXIT_CODES["OK"]
    except ValueError as error:
        return _refused(str(error), started, line=line)


def _offline(args: argparse.Namespace, started: float) -> int:
    table = command_table()
    known = sorted(table["fields"])
    # A command's words name its operations, each a branch of its schema.
    named = " ".join(" ".join(args.operation_name).split()).removeprefix("alphalattice ")
    if args.declaration is not None and named != "goal":
        return _refused("local_client.declaration_unavailable", started)
    commands = table["commands"]
    args.operation_name = commands[named][0] if named in commands else named
    from alphalattice.interface.local_application.command_cards import (  # lazy: a schema read
        command_card,
    )

    card = command_card(named, whole=True, language=ANSWER_LANGUAGE.get())
    if named and named != "goal" and card is None and args.operation_name not in known:
        # The registry's nearest names, where argparse answered only READ_HELP.
        refusal = client_refusal("local_client.operation_unknown")
        print(
            answer_json(
                envelope(
                    operation="SCHEMA",
                    outcome=refusal.outcome,
                    body=None,
                    elapsed_seconds=time.perf_counter() - started,
                    status="REFUSED",
                    failure_code="local_client.operation_unknown",
                    detail=worded("local_client.operation_unknown"),
                    next_action=refusal.next_action,
                    nearest_operations=difflib.get_close_matches(
                        args.operation_name, known, n=3, cutoff=0.5
                    ),
                ),
            )
        )
        return EXIT_CODES[refusal.outcome]
    body = {} if card is None else {"card": card}
    if named == "goal":
        from alphalattice.interface.local_application.goals import goal_schema  # lazy: Goal form

        note_loaded("alphalattice.interface.local_application.goals")
        body = goal_schema()
    elif not named:
        family = args.schema_family
        person_only = set(table["person_only"])
        body = {
            "operation_fields": {
                op: {**fields, **({"person_only": True} if op in person_only else {})}
                for op, fields in table["fields"].items()
                if family is None or op.partition("_")[0] == family
            }
        }
        if family is not None:
            body["family"] = family
        else:
            from alphalattice.interface.local_application.portfolio_research import (  # lazy: form
                full_request_document,
            )

            note_loaded("alphalattice.interface.local_application.portfolio_research")
            body["operation_schema"] = full_request_document().model_json_schema()
    elif named in commands:
        body |= command_schema(named)
    elif card is None:
        body = schema(args.operation_name)
    shown = body
    if args.section is not None:
        from alphalattice.interface.local_application import client  # lazy: read a schema part

        note_loaded(client.__name__)
        try:
            shown = client.answer_part(body, args.section)
        except LocalResearchClientError as error:
            return _refused(error, started)
    saved: dict[str, Any] = {}
    if args.output is not None or args.declaration is not None:
        from alphalattice.interface.local_application import client  # lazy: write schema answer

        note_loaded(client.__name__)

        # The file is written as any answer's is, and never over one.
        try:
            if args.output is not None:
                client._write_new(args.output, json.dumps(body, sort_keys=True).encode("utf-8"))
                saved["output_file"] = str(args.output.resolve())
            if args.declaration is not None:
                client._save_declaration(args.declaration, body)
                saved["declaration_file"] = str(args.declaration.resolve())
        except LocalResearchClientError as error:
            code = public_failure(error, "local_client.output_write_refused")
            refusal = client_refusal(code)
            saved["local_failure"] = {
                "failure_code": code,
                "detail": refusal.detail,
                "next_action": refusal.next_action,
            }
    print(
        answer_json(
            envelope(
                operation="SCHEMA",
                outcome="OK",
                body=shown,
                elapsed_seconds=time.perf_counter() - started,
                **saved,
            ),
        )
    )
    return 0


def execute_forwarded(call: cli_invocation.ForwardedCli) -> dict[str, object]:
    """Run the forwarded command in the serving process."""

    def refuse_serve(_arguments: list[str]) -> int:
        raise ValueError("the Host does not serve its own launcher through CLI_INVOKE")

    return cli_invocation.invoke(
        call.document,
        call.workspace,
        lambda argv: main(argv, serve=refuse_serve),
        bound_workspace,
        workspace_purpose=call.workspace_purpose,
    )


def main(
    argv: list[str] | None = None,
    *,
    serve: Callable[[list[str]], int],
    restore: Callable[..., dict[str, Any]] | None = None,
    sandbox: Callable[..., dict[str, Any]] | None = None,
    plugin: Callable[..., dict[str, Any]] | None = None,
    bind_data_root: Callable[..., Path | None] | None = None,
    open_tryout_workspace: Callable[[Path, Path | None], Path] | None = None,
    original_line: Sequence[str] | None = None,
) -> int:
    """Run one command line and print its envelope; the invocation is one span, ended at the
    Host its requests reached with its exit code (`_command_line` runs the line)."""
    scope = call_span.CALL.set(None)
    workbench, words = WORKBENCH_OFFER.set({}), PERSON_WORDS.set({})
    opening = OPENING.set(None)
    here = READ_HERE.set(None)
    said: list[str] = []
    refusal = REFUSAL_SAID.set(said)
    code = 1  # what Python exits with when the line raises
    try:
        with composing(__name__):
            code = _command_line(
                argv,
                serve=serve,
                restore=restore,
                sandbox=sandbox,
                plugin=plugin,
                bind_data_root=bind_data_root,
                open_tryout_workspace=open_tryout_workspace,
                original_line=original_line,
            )
        return code
    except SystemExit as stopped:  # a refusal raised as the process's exit carries its code
        code = stopped.code if isinstance(stopped.code, int) else code
        raise
    finally:
        why = None
        if said and code not in {EXIT_CODES["OK"], EXIT_CODES["PENDING"]}:
            why = safe_failure_code(said[0]) or safe_failure_code(said[0].partition(":")[0])
        reached = code != EXIT_CODES["NO_HOST"]
        if why is not None and reached and call_span.unplaced():
            _place_refused(sys.argv[1:] if argv is None else argv)
        call_span.end(cli_invocation.environment(), code, reached=reached, why=why)
        call_span.CALL.reset(scope)
        REFUSAL_SAID.reset(refusal)
        WORKBENCH_OFFER.reset(workbench)
        PERSON_WORDS.reset(words)
        OPENING.reset(opening)
        READ_HERE.reset(here)


_HELPERS: Final = frozenset({"bundle submit", "committee submit", "session bind", "session unbind"})
"""What a helper sends for its lead, whose answer nobody else reads. It names its lead's session, so
only the command tells the two apart."""
_NO_CALL: Final = frozenset({"demo", "serve"})
"""The words that call no Host: the Host itself, and the example, which has none."""


def _command_line(
    argv: list[str] | None,
    *,
    serve: Callable[[list[str]], int],
    restore: Callable[..., dict[str, Any]] | None,
    sandbox: Callable[..., dict[str, Any]] | None,
    plugin: Callable[..., dict[str, Any]] | None,
    bind_data_root: Callable[..., Path | None] | None,
    open_tryout_workspace: Callable[[Path, Path | None], Path] | None,
    original_line: Sequence[str] | None,
) -> int:
    """Run one command line and print its envelope.

    Args:
        argv: The command line without the program name; the process's own when omitted.
        serve: Starts the Local Web Host for ``serve``; the entry point composes it.
        restore: Restores a backup generation for ``backup restore``, with no Host;
            the entry point composes it.
        sandbox: Tries a model on a copy for ``model sandbox``, with no Host; the entry
            point composes it.
        plugin: Writes or verifies a workspace plugin for ``plugin new`` and ``plugin
            verify``, with no Host; the entry point composes it.
        original_line: The invocation before the entry applied and removed its data-root option.

    Returns:
        The exit code of the answer's outcome.
    """
    started = time.perf_counter()
    arguments = sys.argv[1:] if argv is None else argv
    replay = arguments if original_line is None else original_line
    # Counted before the arguments are read, so a help launch counts too; the example's is nobody's.
    launches = SESSION_LAUNCHES.set(None if opens_example(arguments) else count_launch())
    # Read before the line parses, so the parser's own refusal reads in it too.
    reading = READ_VIEW.set(("compact", (), summary_display))
    language = ANSWER_LANGUAGE.set(_line_context(arguments))
    output = cli_invocation.ANSWER_USES_UTF8.set(functools.cache(cli_invocation.utf8_answer_output))
    surface_token = SURFACE_USE.set(())
    line_token = LINE_AGAIN.set(lambda: None)
    try:
        parser = command_parser(_named(arguments))
        observed = _ParsedCall()
        capture = _PARSED_CALL.set(observed)
        try:
            if _schema_line(arguments):  # its options past its own are its capability's
                args, extra = parser.parse_known_args(floor_numbers(arguments))
                if extra and getattr(args, "operations", None) not in SCHEMA_OPERATIONS:
                    args = parser.parse_args(floor_numbers(arguments))  # refuses unknown options
            else:
                args, extra = parser.parse_args(floor_numbers(arguments)), []
        except SystemExit as stopped:
            if (
                stopped.code
                and observed.command.partition(" ")[0] not in _NO_CALL
                and observed.command != "schema show"
            ):
                _begin_call(observed.command, observed.fields)
            raise
        finally:
            _PARSED_CALL.reset(capture)
        if extra:
            observed.fields.add("unknown")
        args.schema_options = extra
        form = " ".join(filter(None, (args.noun, getattr(args, "verb", ""))))
        if form in _HELPERS or form.endswith(" wait") or getattr(args, "wait", False):
            PERSON_WORDS.set(None)
        selected_command(form)
        if (
            getattr(args, "operations", None) in SCHEMA_OPERATIONS
            and args.capability is None
            and {"-h", "--help"} & set(args.schema_options)
        ):  # no capability yet: the command's own help
            next(c for c in command_parsers(parser) if c.prog.endswith(" plugin run")).print_help()
            return 0
        args.command_line = tuple(arguments)
        args.replay_line = tuple(replay)
        LINE_AGAIN.set(partial(_again, args, replay))
        source = _summary_source(parser, args)  # may settle the view a summary reads as
        READ_VIEW.set((args.view or "compact", source, summary_display))
        tags = tuple(f"option:{form}/{a.split('=')[0]}" for a in arguments if a.startswith("-"))
        SURFACE_USE.set((f"command:{form}", *tags))
        named = cli_invocation.workspace(getattr(args, "workspace", None))
        catalogue_only = form == "schema show" and named is None
        if args.noun not in _NO_CALL and not catalogue_only:
            _begin_call(form, observed.fields, args)
        selected = getattr(args, "client_command", None)
        recovering_backup = selected == ("backup", "restore")
        if named is not None and (selected == ("answer", "show") or selected in WORKSPACE_FREE):
            try:
                _workspace(named)
            except LocalResearchClientError as error:
                return _refused(error, started, line=replay)
        if selected == ("answer", "show"):
            return _saved_answer(args, started)
        local: LocalCommand | None = getattr(args, "local_registration", None)
        if (
            local
            and args.output is not None
            and (local.offline or local.words == ("session", "bind"))
        ):
            from alphalattice.interface.local_application import client  # lazy: check named output

            note_loaded(client.__name__)

            try:
                client.output_replacement(
                    args.output, line=args.command_line, stdin=reads_stdin(args)
                )
            except LocalResearchClientError as error:
                return _refused(error, started, line=arguments)
        if catalogue_only:
            return _offline(args, started)
        if selected in WORKSPACE_FREE:
            return _unbind(args, started)
        if args.noun == "demo":
            return _demo(args, started, line=arguments)
        if form == "search docs":
            return _search_docs(args, named, started, bind_data_root)
        # Read anywhere on the line; left out, it is the session's binding's.
        try:
            handed, works = _handed_a_file(args), False
            directory = _routing_bundle(parser, args)
            routed = args.routed_document
            operations = (
                (routed.get("operation"),)
                if isinstance(routed, dict)
                else getattr(args, "operations", ())
            )
            args.answer_bundle = directory if "AGENT_ANSWER_SUBMIT" in operations else None
            chosen_by: WorkspaceSource
            if selected == ("tryout", "run"):
                if open_tryout_workspace is None:
                    raise LocalResearchClientError("local_client.service_not_running")
                args.workspace = open_tryout_workspace(cli_invocation.cwd(), named)
                bound, chosen_by = None, "TRYOUT"
            else:
                asks = (
                    args.noun == "analyze"
                    or (args.noun, getattr(args, "verb", "")) in ASKS
                    or handed is not None
                )
                if handed is not None and not handed.is_file():  # no folder is opened for nothing
                    gone = client_refusal("table.file_missing")
                    gone = gone._replace(detail=gone.detail.replace("`asked`", f"`{handed}`"))
                    return _model_refused(
                        args, "STRATEGY_CHECK", started, "table.file_missing", refusal=gone
                    )
                opens = named is not None and asks and may_open(named)
                try:
                    _one_meant(named)
                    args.workspace, bound, chosen_by = _workspace(
                        named,
                        directory,
                        args.request_timeout,
                        creates_workspace=(
                            opens
                            or recovering_backup
                            or args.noun == "serve"
                            or selected == ("first-use", "prepare")
                        ),
                        defer_bundle_check=selected == ("review", "continue")
                        or "AGENT_ANSWER_SUBMIT" in operations,
                        review_bundle="AGENT_BUNDLE_PREPARE" in operations,
                    )
                except LocalResearchClientError as error:
                    here, opens, works = _here(error, form, args)
                    args.workspace, bound, chosen_by = here, None, "FOLDER"
                    READ_HERE.set(args.workspace)
                if opens:
                    OPENING.set(Opening(Path(args.workspace).resolve()))
        except LocalResearchClientError as error:
            if error.workspace_absence is not None:
                stdin = None
                if reads_stdin(args):
                    from alphalattice.interface.local_application import client  # lazy: read input

                    stdin = client.consumed_stdin()
                return _refused(error, started, line=replay, stdin=stdin)
            return _refused(error, started, line=arguments)
        if args.workspace is not None:
            # The offline restore owner reads its own backup root and can recover a lost manifest.
            if (
                bind_data_root is not None
                and not recovering_backup
                and selected != ("tryout", "run")
            ):
                reads = local is not None and local.offline
                taken = getattr(args, "use_this_copy", False)
                original = bind_data_root(
                    Path(args.workspace),
                    selected == ("first-use", "prepare"),
                    copy="read" if reads else "take" if taken else "refuse",
                )
                if reads and original is not None:
                    _note_a_copy(Path(args.workspace), original)
            # A line that keeps something and has no Host of its own finds the workspace standing,
            # which a Host's first start makes; any other starts one where it sends something.
            opening = OPENING.get() if works and selected is not None else None
            if opening and start_host(opening.workspace) is HostStartOutcome.REFUSED:
                cannot_start = LocalResearchClientError("local_client.service_not_running")
                return _refused(cannot_start, started, line=arguments, workspace=opening.workspace)
            call_span.at(Path(args.workspace))  # where the call's span ends
        bound_token = BOUND_WORKSPACE.set(bound)
        args.bound_workspace = bound
        chosen_token = WORKSPACE_FROM.set(chosen_by)
        try:
            return _command(
                parser,
                args,
                started,
                serve=serve,
                restore=restore,
                sandbox=sandbox,
                plugin=plugin,
            )
        except LocalResearchClientError as error:
            workspace = Path(args.workspace) if args.workspace is not None else None
            return _refused(error, started, line=arguments, workspace=workspace)
        finally:
            WORKSPACE_FROM.reset(chosen_token)
            BOUND_WORKSPACE.reset(bound_token)
    finally:
        READ_VIEW.reset(reading)
        SURFACE_USE.reset(surface_token)
        LINE_AGAIN.reset(line_token)
        cli_invocation.ANSWER_USES_UTF8.reset(output)
        ANSWER_LANGUAGE.reset(language)
        SESSION_LAUNCHES.reset(launches)


def bundle_workspace(directory: Path | None) -> Path | None:
    """Read a bundle's location, never its authority; legacy bundles keep their route."""

    if directory is None:
        return None
    try:
        return bundle_workspace_location(directory)
    except (OSError, UnicodeError, ValueError) as error:
        raise LocalResearchClientError("local_client.bundle_workspace_invalid") from error


def _routing_bundle(parser: _Parser, args: argparse.Namespace) -> Path | None:
    """Read a named request once before an inherited binding can misroute its bundle."""
    args.routed_document = args.routed_response = None
    submit = "AGENT_ANSWER_SUBMIT" in getattr(args, "operations", ())
    if submit and (directory := getattr(args, "bundle_directory", None)) is not None:
        return Path(directory)
    try:
        if submit and args.from_answer is not None:
            from alphalattice.interface.local_application import (  # lazy: saved submit routing
                client,
            )

            args.routed_response = client._response_document(args.from_answer)
            template = client.continued(
                "AGENT_ANSWER_SUBMIT",
                args.routed_response,
                {},
                _fields("AGENT_ANSWER_SUBMIT")[1],
                require_choices=False,
            )
            if not isinstance(template.get("bundle_directory"), str):
                raise client._missing_next_choices(("bundle_directory",))
            return Path(template["bundle_directory"])
        elif any("bundle_directory" in _fields(op)[1] for op in getattr(args, "operations", ())):
            args.routed_document = _line_document(parser, args)()
    except LocalResearchClientError as error:
        args.routed_document = error  # Keep no-Host precedence without rereading the input.
    document = args.routed_document if isinstance(args.routed_document, dict) else {}
    value = (
        document.get("bundle_directory")
        or getattr(args, "bundle_directory", None)
        or getattr(args, "bundle_root", None)
    )
    if isinstance(value, (str, Path)):
        return Path(value)
    operation = document.get("operation")
    source = getattr(args, "primary_file", None) or getattr(args, "file", None)
    if (
        (operation == "COMMITTEE_SUBMIT" or "COMMITTEE_SUBMIT" in getattr(args, "operations", ()))
        and source
        and str(source) != "-"
    ):
        return Path(source).parent
    return None


def _workspace(
    named: Path | None,
    directory: Path | None = None,
    timeout: float = DEFAULT_HTTP_WAIT_SECONDS,
    *,
    creates_workspace: bool = False,
    defer_bundle_check: bool = False,
    review_bundle: bool = False,
) -> tuple[Path, Path | None, Literal["OPTION", "BINDING", "BUNDLE"]]:
    """The workspace a command works in, the one its agent session is bound to, and which chose
    it.

    Named on the line, it overrides the binding when it matches any named bundle. A bundle
    locator is location only; a mismatched target offers caller-owned binding recovery.
    Otherwise the default is the nearest
    binding up from the working directory, when it names this session or this session is one of
    its own specialists (`NativeResearchBinding.serves`). Any other session, or none, is refused
    in words, never given another workspace.

    Args:
        named: The workspace the line names, if it names one.

    Returns:
        The workspace, its binding (or None), and ``OPTION``, ``BINDING`` or ``BUNDLE``.

    Raises:
        LocalResearchClientError: For a workspace left out, ``local_client.workspace_unbound``
            where no binding gives this session one, ``local_client.workspace_binding_unverified``
            with the reason where a binding could not be read or is another project's, or
            ``local_client.workspace_bound_to_another_session``.
    """

    session = agent_session(cli_invocation.environment())
    found = None
    bound: Path | None = None
    unverified: str | None = None
    if session is not None:
        # Only an agent session reads a binding; a call's imports are its cost (W12).
        from alphalattice.interface.local_application.native_bridge import (
            NativeBridgeError,
            NativeResearchBinding,
        )

        note_loaded("alphalattice.interface.local_application.native_bridge")

        try:
            found = NativeResearchBinding.find(cli_invocation.cwd(), session=session)
        except NativeBridgeError as unread:
            unverified = str(unread)
        except OSError:
            unverified = "native_bridge.binding_unreadable"
        if found is not None and found[1].serves(session):
            bound = found[1].workspace.resolve()
    if named is not None and (moved := moved_from(named)) is not None:
        named = moved
    if named is not None and not creates_workspace and workspace_absent(named):
        project = found[0] if found is not None and bound is not None else None
        error = LocalResearchClientError("local_client.workspace_absent")
        error.workspace_absence = WorkspaceAbsence(named, bound, project)
        raise error
    intended = bundle_workspace(directory)
    selected = named if named is not None else bound
    if (
        intended is not None
        and selected is not None
        and resolved_path(intended) != resolved_path(selected)
    ):
        assert directory is not None
        reopened_place = resolved_path(selected) in resolved_path(directory).parents
        if (defer_bundle_check and reopened_place) or (
            review_bundle and _owns_reopened_bundle(directory, selected, intended)
        ):
            return selected, bound, "OPTION" if named is not None else "BINDING"
        raise _binding_mismatch(
            selected,
            intended,
            bound=bound,
            own=found is not None and session is not None and found[1].session_id == session[1],
            timeout=timeout,
        )
    if named is not None:
        return named, bound, "OPTION"
    if intended is not None:
        return intended, bound, "BUNDLE"
    if bound is not None:
        return bound, bound, "BINDING"
    if found is not None:
        raise LocalResearchClientError("local_client.workspace_bound_to_another_session")
    if unverified is not None:
        raise LocalResearchClientError(f"local_client.workspace_binding_unverified:{unverified}")
    raise LocalResearchClientError("local_client.workspace_unbound")


def _here(
    error: LocalResearchClientError, form: str, args: argparse.Namespace
) -> tuple[Path, bool, bool]:
    """The workspace that a line which names none means, whether it is still to be opened, and
    whether the line works there (`tool_lines.works`) or only asks: the one that stands where it
    was typed, else the project's first, which is another for work than for a question
    (`first_place`). A line that finds none by itself (`tool_lines.finds_its_folder`), one that
    could mean several and one typed behind a link are refused with what stands there; a binding
    that is another's or cannot be verified keeps its own refusal."""
    if error.workspaces_here or str(error) != "local_client.workspace_unbound":
        raise error
    from alphalattice.interface.local_application import tool_lines  # lazy: a line naming none

    note_loaded(tool_lines.__name__)
    standing, linked = workspaces_here(cli_invocation.typed_folder())
    works = tool_lines.works(form, vars(args))
    if works:  # work begins in the project's own, and never where it was only asked
        standing = [one for one in standing if project_asked_in(one) is None]
    finds = tool_lines.finds_its_folder(form)
    if finds and len(standing) == 1 and not linked:
        return standing[0], False, works
    if finds and not standing and (first := first_place(works=works)) is not None:
        return first, not (first / RESEARCH_WORKSPACE_MANIFEST_NAME).is_file(), works
    error.workspaces_here, error.reached_by_link = standing, linked and finds
    raise error


def _one_meant(named: Path | None) -> None:
    """Refuse a folder that is no workspace and holds several, with what stands in it; one that
    holds a single one names that one before a line comes here (`entry.meant_workspace`)."""
    if named is None or not named.is_dir() or (named / RESEARCH_WORKSPACE_MANIFEST_NAME).is_file():
        return
    if len(standing := standing_workspaces(named)) > 1:
        error = LocalResearchClientError("local_client.workspace_unbound")
        error.workspaces_here = standing
        raise error


def _owns_reopened_bundle(directory: Path, selected: Path, origin: Path) -> bool:
    """Check a reopened preparation's slot in the selected workspace."""
    from alphalattice.interface.local_application import client  # lazy: review routing

    note_loaded(client.__name__)
    with suppress(OSError, ValueError, LocalResearchClientError):
        return client._bundle_binding(selected, directory, origin=origin) is not None
    return False


def bound_workspace() -> Path | None:
    """The workspace this command's agent session is bound to, as a line that names none reads
    it (`_workspace`); None when the line would be refused."""

    try:
        return _workspace(None)[0].resolve()
    except LocalResearchClientError:
        return None


def _binding_mismatch(
    selected: Path,
    intended: Path,
    *,
    bound: Path | None,
    own: bool,
    timeout: float,
    serving: client.LocalResearchClient | None = None,
) -> LocalResearchClientError:
    """Diagnose both Hosts; recovery changes only this caller's binding."""
    from alphalattice.interface.local_application import client  # lazy: read workspace context

    note_loaded(client.__name__)

    hosts = {}
    for name, workspace in (("selected", selected), ("requested", intended)):
        try:
            transport = (
                serving
                if name == "requested" and serving is not None
                else client.LocalResearchClient(workspace, timeout=timeout)
            )
            if transport is not serving:
                transport.request(
                    {"operation": "OPERATION_LIST", "schema_operation": "WORKSPACE_SHOW"}
                )
            hosts[name] = {"status": "SERVING", "url": transport.connection.url}
        except LocalResearchClientError as unavailable:
            hosts[name] = {
                "status": "UNAVAILABLE",
                "failure_code": public_failure(unavailable, "local_client.connection_unreadable"),
            }
    error = LocalResearchClientError("local_client.workspace_context_mismatch")
    error.binding_context = {
        "bound_workspace": str(bound) if bound else None,
        "selected_workspace": str(selected.resolve()),
        "requested_workspace": str(intended.resolve()),
        "hosts": hosts,
    }
    prefix = entry(intended)
    commands = [(*prefix, "session", "bind")]
    if own:
        commands.insert(0, (*prefix, "session", "unbind"))
    error.next_commands = [join(list(parts), shell()) for parts in commands]
    return error


def _saved_answer(args: argparse.Namespace, started: float) -> int:
    """Read a historical file without selecting a workspace or contacting a Host.

    The existing answer-part owner selects the display; the full snapshot is saved
    through the same format and refusal-retry owner as a live answer.
    """
    from alphalattice.interface.local_application import client  # lazy: read saved response

    note_loaded(client.__name__)

    try:
        replace = client.output_replacement(
            args.output, line=args.command_line, stdin=reads_stdin(args)
        )
        body = client.saved_answer(
            args.saved_answer, section=args.section, list_sections=args.list_sections
        )
        full = {"snapshot": body["snapshot"], "answer": body["answer"]}
        saved: dict[str, Any] = {}
        if args.output is not None:
            client._save_output(args.output, full, args.format, replace=replace)
            saved = client.output_fields(args.output, replaced=replace)
        display = (
            {key: value for key, value in body.items() if key != "answer"}
            if args.section is not None or args.list_sections
            else body
        )
        result = envelope(
            operation="SAVED_ANSWER_SHOW",
            outcome="OK",
            body=display,
            status="READ_SAVED_SNAPSHOT",
            elapsed_seconds=time.perf_counter() - started,
            **saved,
        )
        exit_code = 0
    except LocalResearchClientError as error:
        code = public_failure(error, "local_client.saved_answer_invalid")
        # Word the owner's family even when its unsafe path suffix is withheld publicly.
        refusal = client_refusal(str(error))
        diagnostics = {
            name: value
            for name in ("document_size", "document_location", "sections", "next_commands")
            if (value := getattr(error, name, None)) is not None
        }
        result = envelope(
            operation="SAVED_ANSWER_SHOW",
            outcome=refusal.outcome,
            body=None,
            status="REFUSED",
            elapsed_seconds=time.perf_counter() - started,
            failure_code=code,
            detail=refusal.detail,
            next_action=refusal.next_action,
            **diagnostics,
        )
        exit_code = EXIT_CODES[refusal.outcome]
    print(client.saved_section_json(result))
    return exit_code


def _retry_workspace(line: Sequence[str], workspace: Path, stdin: str | None) -> str:
    """Change the workspace option and retain every other argument of the caller's line."""
    corrected = list(line)
    for index, argument in enumerate(line):
        option, equal, _ = argument.partition("=")
        if option == "--":
            break
        if option.startswith("--") and WORKSPACE_OPTION.startswith(option):
            if equal:
                corrected[index] = f"{option}={workspace}"
            else:
                corrected[index + 1] = str(workspace)
    return _same_line(corrected, stdin)


def _again(args: argparse.Namespace, line: Sequence[str]) -> str | None:
    """The caller's own line with the input it was given; None when that input is too long."""
    if not reads_stdin(args):
        return _same_line(line, None)
    from alphalattice.interface.local_application import client  # lazy: read input

    client._stdin()
    stdin = client.consumed_stdin()
    return None if stdin is None else _same_line(line, stdin)


def _same_line(line: Sequence[str], stdin: str | None) -> str:
    """One line of the caller's as its shell sends it, with its input attached."""
    argv = [*command_prefix(), *line]
    quoting = shell()
    if stdin is not None:
        return with_stdin(argv, stdin, quoting)
    return join(argv, quoting, native=True)


def _purpose_of(name: str) -> str:
    """What a command does, as its operations or its own registration declare it."""
    table, (noun, _, verb) = command_table(), name.partition(" ")
    if operations := table["commands"].get(name):
        return " Or: ".join(dict.fromkeys(table["purposes"][op] for op in operations))
    row = registered_commands().local.get((noun, verb))
    return row.purpose if row else ""


def _own_parser(parser: _Parser, args: argparse.Namespace) -> _Parser:
    """The parser of the command a line named, which tells a fault found after the parse with its
    own usage and card."""
    prog = f"{parser.prog} {args.noun} {getattr(args, 'verb', '')}".strip()
    own = next((one for one in command_parsers(parser) if one.prog == prog), parser)
    return cast(_Parser, own)


def _refused_form(name: str | None, given: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """What a line or a document whose form is refused is told of its command."""
    if not name or name == "alphalattice":
        return {}
    from alphalattice.interface.local_application.command_cards import (  # lazy: a refused form
        refused_form,
    )

    return refused_form(name, given)


def _form_detail(detail: str, form: Mapping[str, Any]) -> str:
    if not form:
        return detail
    return f"{detail} {worded('local_client.call_form.detail')}"


def _retired_request(arguments: Sequence[str]) -> int:
    """Read a retired file call to give its replacement, without contacting a Host."""
    from alphalattice.interface.local_application import client, tool_lines  # lazy: old file

    started = time.perf_counter()
    parser = command_parser(frozenset(), retired_request=True)
    reading = _PARSER_LINE.set((parser, list(arguments), True))
    document = None
    try:
        try:
            args = parser.parse_args(list(arguments))
        except ValueError:
            args = None
        if args is not None:
            args.primary_file = args.file if args.from_response is not None else None
            args.file = args.choices if args.from_response is not None else args.file
            document = client._next_request(args)
    except LocalResearchClientError as error:
        return _refused(error, started)
    finally:
        _PARSER_LINE.reset(reading)
    workspace = getattr(args, "workspace", None)
    prefix = command_prefix() if workspace is None else entry(workspace, full=True)
    line = None
    call = None
    if args is not None and document and isinstance(document.get("operation"), str):
        operation = document["operation"]
        prefix += tuple(
            part
            for flag, value in (
                ("--goal", args.goal),
                ("--view", args.view),
                ("--lang", None if args.lang == "en" else args.lang),
                (
                    "--request-timeout",
                    None
                    if args.request_timeout == DEFAULT_HTTP_WAIT_SECONDS
                    else args.request_timeout,
                ),
            )
            if value is not None
            for part in (flag, str(value))
        )
        options = tuple(
            part
            for flag, value in (
                ("--output", args.output),
                ("--format", None if args.format == "json" else args.format),
                (
                    "--save-declaration",
                    args.declaration if operation in declaration_operations() else None,
                ),
                ("--max-wait", args.max_wait),
            )
            if value is not None
            for part in (flag, str(value))
        )
        line = request_command(
            document,
            prefix=prefix,
            printed_options=(*options, *(("--wait",) if args.wait else ())),
            include_text=True,
        )
        call = tool_lines.call_of(document, tool_lines.Door(workspace, goal=args.goal))
    if not (line or call):
        call = tool_lines.call_named("schema show", {})
    refusal = client_refusal("local_client.usage_invalid")
    print(
        answer_json(
            envelope(
                operation=None,
                outcome=refusal.outcome,
                body=None,
                elapsed_seconds=time.perf_counter() - started,
                status="REFUSED",
                failure_code="local_client.usage_invalid",
                detail=worded("local_client.request_retired"),
                next_commands={"replacement": line} if line else None,
                next_requests={"replacement": call} if call else None,
            )
        )
    )
    return EXIT_CODES[refusal.outcome]


def _refused(
    error: str | LocalResearchClientError,
    started: float,
    line: Sequence[str] = (),
    workspace: Path | None = None,
    *,
    stdin: str | None = None,
) -> int:
    """A refusal the client raised before sending anything, in the one envelope.

    A line that named no workspace is shown again with one named, the exact next command; a
    no-Host one names the workspace it checked (`host_checked`).
    """
    code = str(error)
    refusal = client_refusal(code)
    context = getattr(error, "binding_context", None)
    holder: OccupiedHost = (
        error.occupied_host or {} if isinstance(error, LocalResearchClientError) else {}
    )
    detail = host_contact_detail(holder, refusal.detail)
    recovery: dict[str, Any] = {}
    commands = getattr(error, "next_commands", None)
    if isinstance(error, LocalResearchClientError) and error.workspace_absence is not None:
        detail, intended = workspace_absence_recovery(error.workspace_absence, detail)
        if intended is not None:
            commands = [_retry_workspace(line, intended, stdin)]
    elif workspace is not None and code == "local_client.service_not_running":
        refusal, recovery = failure_with_hosts(code, {}, None, 0, False, workspace)
        detail = refusal.detail
    elif workspace is not None and code == CONTACT_TIMEOUT:
        if again := LINE_AGAIN.get()():
            recovery["next_command"] = again
    elif workspace is not None and refusal.outcome == "NO_HOST":
        detail = host_checked(detail, workspace)
    standing = getattr(error, "workspaces_here", None)
    if line and standing is not None:
        by_link = getattr(error, "reached_by_link", False)
        said, commands = _what_stands(standing, line, by_link=by_link)
        in_session = agent_session(cli_invocation.environment()) is not None
        detail = f"{detail} {said}" if in_session else said
    if context:
        detail += " " + str(
            worded("Selected workspace: {subject}; requested workspace: {subject}.")
        )
        detail = detail.replace("{subject}", context["selected_workspace"], 1).replace(
            "{subject}", context["requested_workspace"], 1
        )
    observed = _PARSED_CALL.get()
    form = (
        _refused_form(observed.command if observed is not None else None)
        if code in DOCUMENT_REFUSALS
        else {}
    )
    print(
        answer_json(
            envelope(
                operation=None,
                outcome=refusal.outcome,
                body=None,
                elapsed_seconds=time.perf_counter() - started,
                status="REFUSED",
                failure_code=code,
                detail=_form_detail(detail, form),
                next_action=refusal.next_action,
                next_commands=recovery.pop("next_commands", commands),
                **recovery,
                **holder,
                **form,
                **(
                    {"document_location": location}
                    if (location := getattr(error, "document_location", None)) is not None
                    else {}
                ),
                **(
                    {"binding_context": context}
                    if context and isinstance(error, LocalResearchClientError)
                    else {}
                ),
            ),
        )
    )
    return EXIT_CODES[refusal.outcome]


def _what_stands(
    standing: Sequence[Path], line: Sequence[str], *, by_link: bool
) -> tuple[str, dict[str, str] | None]:
    """What a line that named no workspace is told of its folder, and the same line for each
    workspace that stands there; where none does, what makes one."""
    asked: list[str] = []
    for item in line:  # without the folder it named, which is none of them
        if asked[-1:] == [WORKSPACE_OPTION]:
            asked.pop()
        elif not item.startswith(f"{WORKSPACE_OPTION}="):
            asked.append(item)

    def named(workspace: Path | str) -> str:
        words = [*command_prefix(), WORKSPACE_OPTION, str(workspace), *asked]
        return join(words, shell(), native=True)

    if not standing:
        makes = join([*command_prefix(), "serve"], shell())
        here = cli_invocation.cwd().resolve()
        said = str(worded("cli.none_stands_here")).format(folder=here, serve=makes)
        again = str(worded("This line with its workspace named: {subject}."))
        return f"{said} {again.replace('{subject}', f'`{named("<dir>")}`')}", None
    if len(standing) == 1:
        (one,) = standing
        why = "cli.one_behind_a_link" if by_link else "cli.one_stands_here"
        said = str(worded(why)).format(workspace=one, line=named(one))
    else:
        listed = ", ".join(map(str, standing))
        said = str(worded("cli.several_stand_here")).format(workspaces=listed)
    return said, {one.name: named(one) for one in standing}


def refuse_host_contact(
    arguments: list[str], contact: HostContact, workspace: Path | None = None
) -> int:
    """Use the CLI refusal wording with the workspace selected before thin dispatch."""
    language = ANSWER_LANGUAGE.set(_line_context(arguments))
    # Its input, where it has one, was handed to the Host and is not held here.
    again = LINE_AGAIN.set(lambda: None if "-" in arguments else _same_line(arguments, None))
    try:
        return _refused(
            host_contact_error(contact), time.perf_counter(), line=arguments, workspace=workspace
        )
    finally:
        LINE_AGAIN.reset(again)
        ANSWER_LANGUAGE.reset(language)


def delivery_lost(arguments: list[str], error: DeliveryLost) -> int:
    """Report an uncertain Host outcome without executing the command again."""
    language = ANSWER_LANGUAGE.set(_line_context(arguments))
    try:
        started = time.perf_counter()
        code = str(error)
        refusal, facts = failure_with_hosts(
            code, {}, error.__cause__, error.timeout, False, error.workspace
        )
        if refusal.outcome == "NO_ANSWER":  # each relayed line can go again: a read, or a value set
            del facts["next_requests"]
            facts["next_command"] = join([*command_prefix(), *arguments], shell(), native=True)
        print(
            answer_json(
                envelope(
                    operation=None,
                    outcome=refusal.outcome,
                    body=None,
                    elapsed_seconds=time.perf_counter() - started,
                    status="REFUSED",
                    failure_code=code,
                    detail=refusal.detail,
                    next_action=refusal.next_action,
                    next_requests=facts.pop("next_requests", None),
                    **facts,
                )
            )
        )
        return EXIT_CODES[refusal.outcome]
    finally:
        ANSWER_LANGUAGE.reset(language)


def _note_a_copy(workspace: Path, original: Path) -> None:
    """Say on standard error that a command reads a copied folder, which opens no Host."""
    said = str(worded("cli.workspace_is_a_copy")).format(copy=workspace, original=original)
    print(said, file=cli_invocation.stream(error=True))


def workspace_data_root_refusal(error: WorkspaceDataRootRefusal) -> dict[str, object]:
    """Render the recorded root and its recovery in the current answer language."""
    words = refusal_words(error.failure_code)
    detail = error.detail or str(worded(words["detail"]))
    body: dict[str, object] = {
        "status": "REFUSED",
        "failure_code": error.failure_code,
        "next_action": error.next_action or words["next_action"],
        "detail": detail,
    }
    if error.recorded is not None:
        body["recorded_data_root"] = error.recorded
        body["detail"] = detail.format(
            root=error.recorded, option=f"{DATA_ROOT_OPTION} <absolute-folder>"
        )
    if error.offered_data_root is not None:
        body["offered_data_root"] = error.offered_data_root
    if error.copied is not None:
        copy, original = error.copied
        body["detail"] = detail.format(copy=copy, original=original)
        here = [*entry(copy, full=True), "serve", "--no-browser", "--detach", "--use-this-copy"]
        body["next_commands"] = {
            "original": join([*entry(original, full=True), "workspace", "show"], shell()),
            "use_this_copy": join(here, shell()),
        }
    return body


def refuse_workspace_data_root(arguments: list[str], error: WorkspaceDataRootRefusal) -> int:
    """Report the root refusal in the language selected for either CLI entry."""
    reading = READ_VIEW.set(READ_VIEW.get())
    language = ANSWER_LANGUAGE.set(_line_context(arguments))
    try:
        if error.failure_code == "tryout.not_first_use":
            return _refused(error.failure_code, time.perf_counter(), line=arguments)
        print(printed_json(workspace_data_root_refusal(error)))
        return 2
    finally:
        ANSWER_LANGUAGE.reset(language)
        READ_VIEW.reset(reading)


def refuse_unforeseen(arguments: list[str], error: Exception) -> int:
    """Report a failure that no owner foresaw, in the line's own language."""
    language = ANSWER_LANGUAGE.set(_line_context(arguments))
    try:
        print(printed_json(unforeseen_refusal(error)))
        return 2
    finally:
        ANSWER_LANGUAGE.reset(language)


WORKSPACE_FREE: Final = frozenset({("session", "unbind")})
"""The client's commands that work in no workspace: a binding is removed from its project, and the
person's own shell, which names none, may remove it."""
ASKS: Final = frozenset(("data", one) for one in ("ask", "fetch", "show", "take"))
"""With `analyze`, the commands that a new folder answers: a question needs no list prepared."""


def _exporters(args: argparse.Namespace, started: float) -> int:
    """Print both native exporters; the explicit person-consent flag writes Claude's only."""
    from alphalattice.interface.local_application import client  # lazy: read the served Host
    from alphalattice.interface.local_application.native_bridge import (  # lazy: exporters only
        NativeBridgeError,
        session_project,
    )
    from alphalattice.interface.local_application.native_setup import (  # lazy: exporters only
        agent_exporters,
    )

    note_loaded(
        client.__name__,
        "alphalattice.interface.local_application.native_bridge",
        "alphalattice.interface.local_application.native_setup",
    )

    try:
        connection = client.LocalResearchConnection.read(args.workspace)
        project = (
            session_project(args.workspace, TERMINAL_REVIEW_APP)
            if args.configure_claude
            else args.workspace
        )
        answer = agent_exporters(project, connection, configure_claude=args.configure_claude)
    except LocalResearchClientError as error:
        return _refused(error, started)
    except (NativeBridgeError, OSError, ValueError) as error:
        code = (
            str(error)
            if isinstance(error, NativeBridgeError)
            else "native_bridge.configuration_path_invalid"
        )
        return _refused(code, started)
    print(
        answer_json(
            envelope(
                operation="AGENT_EXPORTERS",
                outcome="OK",
                body=answer,
                elapsed_seconds=time.perf_counter() - started,
                **_saved(args, answer),
            )
        )
    )
    return 0


def _unbind(args: argparse.Namespace, started: float) -> int:
    """Remove this project's binding (`session unbind`): the bound session's own, or the
    person's from their own shell; never another project's."""
    from alphalattice.interface.local_application.native_bridge import (
        NativeBridgeError,
        autobind_root,
        session_project,
    )
    from alphalattice.interface.local_application.native_setup import unbind_session

    note_loaded(
        "alphalattice.interface.local_application.native_bridge",
        "alphalattice.interface.local_application.native_setup",
    )

    session = agent_session(cli_invocation.environment())
    host, session_id = (None, None) if session is None else session
    named = getattr(args, "workspace", None)
    try:
        try:
            answer = unbind_session(
                session_project(cli_invocation.cwd(), host), session_id=session_id, host=host
            )
        except NativeBridgeError:
            if named is None or session is None:
                raise
            answer = {"status": "NOT_BOUND"}
        if answer.get("status") == "NOT_BOUND" and named is not None and session is not None:
            # A sandboxed agent's binding the Host kept in the workspace's own folder.
            answer = unbind_session(autobind_root(Path(named)), session_id=session_id, host=host)
    except NativeBridgeError as error:
        return _refused(f"local_client.session_unbind_refused:{error}", started)
    except OSError as error:
        code = f"native_bridge.files_unavailable:{type(error).__name__}"
        return _refused(f"local_client.session_unbind_refused:{code}", started)
    print(
        answer_json(
            envelope(
                operation="SESSION_UNBIND",
                outcome="OK",
                body=answer,
                elapsed_seconds=time.perf_counter() - started,
                **_saved(args, answer),
            ),
        )
    )
    return 0


_LONGEST_SECONDS: Final = 99_999.999
"""The longest a line's elapsed time prints, some 28 hours: the room its measure keeps for it."""


def _search_docs(
    args: argparse.Namespace,
    named: Path | None,
    started: float,
    bind_data_root: Callable[..., Path | None] | None,
) -> int:
    """Answer a sentence from what the product declares (`search_docs`). A workspace the line or its
    session names adds its own lessons; none, or one that cannot be read, takes nothing away."""
    from alphalattice.interface.local_application import search_docs  # lazy: one command

    note_loaded(search_docs.__name__)

    workspace = None
    with suppress(LocalResearchClientError, WorkspaceDataRootRefusal):
        chosen, _bound, _chosen = _workspace(named)
        if bind_data_root is not None:
            bind_data_root(chosen, False, copy="read")
        workspace = chosen

    def printed(body: dict[str, Any], seconds: float = _LONGEST_SECONDS) -> str:
        return answer_json(
            envelope(operation=None, outcome="OK", body=body, elapsed_seconds=seconds)
        )

    body = search_docs.answer(
        args.sentence,
        needs,
        workspace=workspace,
        sent=lambda body: len(f"{printed(body)}\r\n".encode()),  # the longest end of a line
    )
    print(printed(body, time.perf_counter() - started))
    return 0


def _problem(args: argparse.Namespace, started: float) -> int:
    """Write a local report from existing observations; never send it."""
    from alphalattice.interface.local_application.native_bridge import NativeBridgeError
    from alphalattice.interface.local_application.native_setup import problem_report

    note_loaded(
        "alphalattice.interface.local_application.native_bridge",
        "alphalattice.interface.local_application.native_setup",
    )

    try:
        body = problem_report(
            args.workspace,
            project=cli_invocation.cwd(),
            sentence=args.sentence,
            expected_route=args.expected_route,
        )
    except NativeBridgeError as error:
        return _refused(str(error), started)
    print(
        answer_json(
            envelope(
                operation="PROBLEM_REPORT",
                outcome="OK",
                body=body,
                elapsed_seconds=time.perf_counter() - started,
                **_saved(args, body),
            )
        )
    )
    return 0


def _bind(args: argparse.Namespace, started: float) -> int:
    """Bind this agent session to the workspace named (`session bind`): the binding the
    bridge reads and every later command of the session, or of its own specialists,
    finds from any folder of its project."""
    from alphalattice.interface.local_application import client  # lazy: bind through the Host
    from alphalattice.interface.local_application.native_bridge import (  # lazy: its own bridge
        NativeBridgeError,
        session_project,
    )
    from alphalattice.interface.local_application.native_setup import files_unavailable

    note_loaded(
        client.__name__,
        "alphalattice.interface.local_application.native_bridge",
        "alphalattice.interface.local_application.native_setup",
    )

    # This door now belongs to the served Host. Check its connection before
    # inspecting session/project declarations, like every other Host command.
    try:
        transport = client.attached(Path(args.workspace), timeout=args.request_timeout)
    except LocalResearchClientError as error:
        return _refused(error, started, workspace=Path(args.workspace))
    session = agent_session(cli_invocation.environment())
    if session is None:
        return _refused("local_client.session_unnamed", started)
    host, _session_id = session
    try:
        try:
            project = session_project(cli_invocation.cwd(), host)
        except NativeBridgeError as error:
            if (
                not agent_app(host).behavior.workspace_binding
                or str(error) != "native_bridge.project_declaration_missing"
            ):
                raise
            # Its sandbox protects `.codex`: the Host keeps this bind, and its usage choice, in
            # the workspace's own folder, where its first research request would bind it.
            project = cli_invocation.cwd()
        bound = transport.bind_native_session(project, usage=args.usage)
    except NativeBridgeError as error:
        return _refused(f"local_client.session_bind_refused:{error}", started)
    except LocalResearchClientError as error:
        return _refused(str(error), started, workspace=Path(args.workspace))
    except OSError as error:
        bound = files_unavailable(
            error, project=cli_invocation.cwd(), workspace=Path(args.workspace)
        )
    outcome: Outcome = "REFUSED" if bound.get("status") == "REFUSED" else "OK"
    if outcome == "REFUSED":
        code = str(bound.get("failure_code", "native_bridge.binding_invalid"))
        previous = args.bound_workspace
        if (
            code == "native_bridge.existing_configuration_differs"
            and previous is not None
            and previous != Path(args.workspace).resolve()
        ):
            return _refused(
                _binding_mismatch(
                    previous,
                    Path(args.workspace),
                    bound=previous,
                    own=True,
                    timeout=args.request_timeout,
                    serving=transport,
                ),
                started,
            )
        bound = {
            **bound,
            "failure_code": "local_client.session_bind_refused:" + code,
            "detail": bound.get("detail")
            or client_refusal("local_client.session_bind_refused:" + code).detail,
        }
    answer = bound
    print(
        answer_json(
            envelope(
                operation="SESSION_BIND",
                outcome=outcome,
                body=answer,
                elapsed_seconds=time.perf_counter() - started,
                **_saved(args, answer),
            ),
        )
    )
    return EXIT_CODES[outcome]


_LINE_LANGUAGE = argparse.ArgumentParser(add_help=False, exit_on_error=False)
_LINE_LANGUAGE.add_argument("--lang", nargs="?", default="en")
_LINE_LANGUAGE.add_argument("--view")


_LINE_WORKSPACE = argparse.ArgumentParser(add_help=False, exit_on_error=False, allow_abbrev=False)
_LINE_WORKSPACE.add_argument(WORKSPACE_OPTION, type=Path)


def call_option_fields(command: str) -> frozenset[str]:
    """The existing parser's field names, including local options, for a call's history."""
    parser = command_parser(frozenset({command.partition(" ")[0]}))
    own = next(
        (child for child in command_parsers(parser) if child.prog == f"{parser.prog} {command}"),
        parser,
    )
    return frozenset(
        action.dest
        for level in (parser, own)
        for action in level._actions
        if not isinstance(action, argparse._SubParsersAction)
        and action.dest != argparse.SUPPRESS
        and not action.dest.startswith("_sql_")
    )


def _begin_call(command: str, given: set[str], args: argparse.Namespace | None = None) -> None:
    """Observe the fields the parser consumed, with values only for a parsed command."""
    if command in cli_contract.SQL_COMMANDS:
        given = {"sql" if field.startswith("_sql_") else field for field in given}
    supplied: dict[str, Any] = dict.fromkeys(given)
    if args is not None:
        kinds, _selects = call_span.input_kinds(command)
        for field in given & kinds.keys():
            read = getattr(args, field, None)
            if isinstance(read, str) and not read.startswith("@"):
                with suppress(LocalResearchClientError, ValueError, OverflowError):
                    supplied[field] = _value(field, read)
            elif isinstance(read, (bool, int, float, list)):
                supplied[field] = read
    call_span.begin(
        cli_invocation.environment(),
        command,
        inputs=call_span.project_inputs(command, supplied, fields=given),
        terminal=cli_invocation.from_terminal(),
    )


def _place_refused(arguments: Sequence[str]) -> None:
    """Give a call refused before its workspace was settled the one its line names or its session
    is bound to, whose Host hears its end; with neither, it ends nowhere."""
    with suppress(argparse.ArgumentError, LocalResearchClientError, OSError, ValueError):
        named = _LINE_WORKSPACE.parse_known_args(list(arguments))[0].workspace
        call_span.at(_workspace(cli_invocation.workspace(named))[0])


def _line_context(arguments: Sequence[str]) -> Literal["en", "zh"]:
    """Set the read view and return the language before the main parser can refuse.

    Args:
        arguments: The command line without the program name.

    Returns:
        The language named; English for a line naming none, or a value the parser refuses.
    """
    try:
        known, _rest = _LINE_LANGUAGE.parse_known_args(list(arguments))
    except argparse.ArgumentError:
        return "en"
    READ_VIEW.set((known.view or "compact", (), summary_display))
    return "zh" if known.lang == "zh" else "en"


_FLOOR_NAME: Final = re.compile(r"[Mm]\d+")
"""A committee floor message's name: M and its number."""
FLAG_ALIASES: Final[dict[tuple[str, str], tuple[str, ...]]] = {
    ("research-update", "task_id"): ("--update",),
    ("road", "road_decision"): ("--decision",),
}
"""Flags agents name for a field: a research update's Task is the update, as the committee's
verbs call it."""


def _flags(noun: str, name: str) -> tuple[str, ...]:
    """A field's flag and the names agents give it on this object's commands."""
    return (flag(name), *FLAG_ALIASES.get((noun, name), ()))


def floor_numbers(arguments: Sequence[str]) -> list[str]:
    """`--seen M7`, a floor message as the floor names it, read as its number (`--seen 7`), and
    an empty one, from a member that has seen none yet, as 0."""

    def number(name: str) -> str:
        return name[1:] if _FLOOR_NAME.fullmatch(name) else name or "0"

    out = list(arguments)
    for at, word in enumerate(out):
        if word == "--seen" and at + 1 < len(out):
            out[at + 1] = number(out[at + 1])
        elif word.startswith("--seen="):
            out[at] = "--seen=" + number(word[7:])
    return out


def _summary_source(parser: _Parser, args: argparse.Namespace) -> tuple[str, ...]:
    if args.view != "summary" or args.noun == "serve":
        return ()
    operations = getattr(args, "operations", ())
    local = " ".join(getattr(args, "client_command", ()))
    forms = agent_surface_manifest()["read_views"]["summary"]["local_reads"]
    pure = local in forms or (bool(operations) and set(operations) <= set(command_table()["reads"]))
    stdin = any(
        str(getattr(args, field, None)) == "-"
        for field in (
            "file",
            "primary_file",
            "saved_answer",
            "from_answer",
            "from_response",
            "choices",
        )
    )
    dispatch = operations == ("ANALYST_READS_SET",)
    if getattr(args, "output", None) is None and not (pure or stdin or dispatch):
        args.view = None  # other changes print their answer when nothing larger is saved
        return ()
    if getattr(args, "output", None) is None and stdin:
        READ_VIEW.set(("summary", (), summary_display))
        saved = cli_invocation.unused_answer()
        needs = str(worded("read.summary_only")).format(pointer="--output PATH")
        line = [*command_prefix(), *args.command_line, "--output", str(saved)]
        _SUMMARY_NEEDS_OUTPUT.set((needs, line))
        parser.error(needs)
    return (*command_prefix(), *args.command_line) if pure and not stdin else ()


def _command(
    parser: _Parser,
    args: argparse.Namespace,
    started: float,
    *,
    serve: Callable[[list[str]], int],
    restore: Callable[..., dict[str, Any]] | None,
    sandbox: Callable[..., dict[str, Any]] | None,
    plugin: Callable[..., dict[str, Any]] | None = None,
) -> int:
    """Run one parsed command line and print its envelope (`main`'s body, in its language)."""
    if args.noun == "serve":
        return serve(
            [
                "--workspace",
                str(args.workspace),
                "--port",
                str(args.port),
                *(
                    "--" + switch.replace("_", "-")
                    for switch in (
                        "no_browser",
                        "stop_on_stdin",
                        "detach",
                        "resident",
                        "no_resident",
                        "new_research",
                        "use_this_copy",
                    )
                    if getattr(args, switch)
                ),
                # the launcher prints in this line's language, in any process it runs in
                "--lang",
                ANSWER_LANGUAGE.get(),
            ]
        )
    common = {
        "workspace": args.workspace,
        "view": args.view,
        "request_timeout": args.request_timeout,
        "goal": args.goal,
        "output": args.output,
        "section": getattr(args, "section", None),
        "command_line": args.command_line,
        "command_words": (args.noun, getattr(args, "verb", None)),  # its print's bound
        "replay_line": args.replay_line,
        "answer_bundle": getattr(args, "answer_bundle", None),
    }
    if getattr(args, "client_command", None) == ("backup", "restore"):
        return _restore(args, started, restore)
    if getattr(args, "client_command", None) == ("model", "sandbox"):
        return _sandbox(args, started, sandbox)
    if getattr(args, "client_command", None) in {
        *(("plugin", one) for one in ("new", "library", "record", "verify")),
        *(("strategy", "new"), ("strategy", "check"), ("model", "new")),
    } or _checks_its_own_model(args):
        return _plugin(args, started, plugin, common)
    if getattr(args, "client_command", None) == ("session", "bind"):
        return _bind(args, started)
    if getattr(args, "client_command", None) == ("script", "run"):
        from alphalattice.interface.local_application import script_run  # lazy: its child's owner

        note_loaded(script_run.__name__)
        return script_run.run(
            args.script_file, args.script_arguments, Path(args.workspace), args.request_timeout
        )
    if getattr(args, "client_command", None) == ("session", "exporters"):
        return _exporters(args, started)
    if getattr(args, "client_command", None) == ("problem", "report"):
        return _problem(args, started)
    if getattr(args, "client_command", None) in {("model", "scaffold"), ("model", "check")}:
        return _model(args, started)
    if (local := getattr(args, "local_registration", None)) and local.offline:
        return _offline(args, started)
    from alphalattice.interface.local_application import client  # lazy: dispatch through the client

    note_loaded(client.__name__)

    if args.noun in ("strategy", "model") and args.verb == "show" and getattr(args, "trial", None):
        if getattr(args, "task_id", None) or getattr(args, "from_answer", None):
            parser.error("--trial reads one judged try. Give the preparation Task separately.")
        transport = client.LocalResearchClient(Path(args.workspace), timeout=args.request_timeout)
        answer = transport.trial_tuning(args.trial)
        operation = f"{args.noun.upper()}_SHOW"
        if answer.get("status") != "TRY" or answer.get("kind") != args.noun:
            return _model_refused(
                args, operation, started, answer.get("failure_code", "experience.trial_unknown")
            )
        return _checked(args, operation, started, answer, None)

    if args.noun == "workbench":  # none of the three is kept: neither its answer nor a span of it
        transport = client.LocalResearchClient(Path(args.workspace), timeout=args.request_timeout)
        if args.verb == "open":
            answer = transport.workbench_open(args.record, args.company)
        else:
            answer = (
                transport.workbench_link() if args.verb == "link" else transport.workbench_show()
            )
        outcome = outcome_of(answer)
        print(
            answer_json(
                envelope(
                    operation=f"WORKBENCH_{args.verb.upper()}",
                    outcome=outcome,
                    body=answer,
                    context=client._context(
                        transport.workspace,
                        transport.goal,
                        answer,
                        purpose=transport.workspace_purpose,
                    ),
                    elapsed_seconds=time.perf_counter() - started,
                    **_saved(args, answer),
                )
            )
        )
        return EXIT_CODES[outcome]
    if hasattr(args, "client_command"):
        invocation = argparse.Namespace(**common, format="json", **_client_fields(parser, args))
        if invocation.command == "first-use":
            from alphalattice.interface.local_application.native_setup import (  # lazy: first use
                agent_setup,
            )

            invocation.agent_setup = agent_setup
        # A step composes its requests, whose fields are none the caller wrote.
        name = f"{args.noun} {getattr(args, 'verb', '')}".strip()
        return client.run(invocation, document_form=lambda _composed: _refused_form(name))
    if getattr(args, "operations", None) in SCHEMA_OPERATIONS:
        _schema_params(args)
    request = argparse.Namespace(
        **common,
        command="request",
        operation=_operation(parser, args),
        file=None,
        primary_file=None,
        from_response=None,
        action=None,
        format=args.format,
        wait=args.wait,
        max_wait=args.max_wait,
        list_next=getattr(args, "list_next", False),
        next_from=getattr(args, "next_from", 0),
        declaration=getattr(args, "declaration", None),
    )

    observation: dict[str, Any] | None = None

    def before(document: dict[str, Any]) -> None:
        nonlocal observation
        observation = _read_lead(document, workspace=args.workspace, goal=args.goal)

    def after(document: dict[str, Any], answer: dict[str, Any]) -> dict[str, Any] | None:
        return (
            _read_lead(
                document, workspace=args.workspace, goal=args.goal, after=True, answer=answer
            )
            or observation
        )

    routed = args.routed_document
    if isinstance(routed, LocalResearchClientError):

        def delayed() -> dict[str, Any]:
            raise args.routed_document

        routed = delayed
    return client.run(
        request,
        document_override=routed or _line_document(parser, args),
        document_form=partial(_refused_form, f"{args.noun} {getattr(args, 'verb', '')}".strip()),
        before_send=before,
        after_send=after,
    )


def request_of(argv: Sequence[str]) -> dict[str, Any]:
    """The request an operation's command line sends, read as the CLI reads it, never sent.

    The printed command's inverse: a next command run as printed sends the request it came
    from, which the seam checks hold for every offered request.

    Args:
        argv: The command line without its program, an operation's command.

    Returns:
        The request document.

    Raises:
        ValueError: `cli.not_an_operation_command` for a client command or `request`.
    """
    arguments = list(argv)
    parser = command_parser(_named(arguments))
    args = parser.parse_args(arguments)
    if args.noun == "serve" or hasattr(args, "client_command"):
        raise ValueError("cli.not_an_operation_command")
    return _line_document(parser, args)()


def _whole_request(
    operation: str, field: str, value: object, fields: dict[str, Any]
) -> tuple[dict[str, Any], object]:
    """The line's fields and its document; a file holding the whole request for this operation
    (`goal show --save-declaration`) gives its document and its other fields, each one the line
    also gives saying the same.

    Args:
        operation: The line's operation.
        field: The document field the file fills.
        value: The file's document.
        fields: The fields the line gives.

    Returns:
        The fields and the document to send.

    Raises:
        LocalResearchClientError: `local_client.field_given_twice:<fields>` for a contradiction.
    """

    if not (isinstance(value, dict) and value.get("operation") == operation and field in value):
        return fields, value
    whole = {k: v for k, v in value.items() if k != "operation"}
    twice = sorted(k for k in set(whole) & set(fields) if str(whole[k]) != str(fields[k]))
    if twice:
        raise LocalResearchClientError("local_client.field_given_twice:" + ",".join(twice))
    return {**whole, **fields}, whole[field]


def _line_document(parser: _Parser, args: argparse.Namespace) -> Callable[[], dict[str, Any]]:
    """The request an operation's parsed command line sends, read when the Host is found."""
    parser = _own_parser(parser, args)
    operation = _operation(parser, args)
    required, allowed = _fields(operation)
    documents = [name for name in command_table()["primary"] if name in allowed]
    given = {
        name: getattr(args, name)
        for name in sorted(allowed)
        if getattr(args, name, None) not in (None, [])  # a list of names left out is no list
    }
    if (
        operation == "STATUS"
        and (getattr(args, "section", None) or "").partition(".")[0] == "storage"
    ):
        given["status_section"] = "storage"
    given = _line_sql(operation, vars(args), given)
    shown = command_table()["positional"].get(operation)
    if shown == "goal_id" and args.goal is not None:
        given.setdefault("goal_id", args.goal)
        if str(given["goal_id"]) != str(args.goal):  # never one goal kept over the other
            raise LocalResearchClientError("local_client.field_given_twice:goal_id")
    missing = sorted(
        _shown(name) if name == shown else "--file" if name in documents else flag(name)
        for name in required
        if name not in given and not (name in documents and args.primary_file is not None)
    )
    if args.choices is not None and args.from_answer is None:
        parser.error("--choices fills the next request a saved answer offers: give --from")
    if missing and args.from_answer is None:
        parser.error("the following arguments are required: " + ", ".join(missing))
    # The person's yes, asked in one line, relayed whole and bound to the request sent.
    said = _as_said(given.pop("person_confirmation", None))
    asked = _as_said(getattr(args, "person_asked", None))
    repeat = getattr(args, "person_repeat", None)
    question_code = getattr(args, "person_question_code", None)
    question_id = getattr(args, "question_id", None)
    if operation == "DECISION_ANSWER" and said is not None and asked is None:
        question_id = given.get("decision_id")  # the question it answers, whose words the Host has
    if question_id is not None and said is None:
        parser.error("--question-id requires --person-said")
    typed = asked  # beside a registered code, the words the agent says it showed the person
    # Turning the network off is the person's own word, which answers nothing: none is asked for.
    off = operation == "NETWORK_ACCESS_SET" and given.get("network_enabled") == "false"
    if (question_id is None or question_code is not None) and not (
        off and said is not None and question_code is None
    ):
        asked = _relayed_asked(parser, operation, said, asked, question_code, repeat)
    shown = typed if question_code is not None and (typed != asked or question_id) else None

    def document() -> dict[str, Any]:
        if (
            getattr(args, "declaration", None) is not None
            and operation not in declaration_operations()
        ):
            # A shared command's execution readback is not its authored preview/catalog.
            raise LocalResearchClientError(
                "local_client.operation_has_no_editable_declaration:" + operation
            )
        stdin = [args.from_answer, args.choices, getattr(args, "primary_file", None)]
        if sum(value == "-" or value == Path("-") for value in [*stdin, *given.values()]) > 1:
            raise LocalResearchClientError("local_client.document_multiple_stdin_sources")
        fields = {
            name: _names(name, text) if isinstance(text, list) else _value(name, text)
            for name, text in given.items()
        }
        if documents and args.primary_file is not None:
            from alphalattice.interface.local_application import client  # lazy: read document file

            note_loaded(client.__name__)

            field, value = client.document_field(documents, args.primary_file)
            fields, value = _whole_request(operation, field, value, fields)
            fields[field] = value
        if args.choices is not None:
            from alphalattice.interface.local_application import client  # lazy: read choices file

            note_loaded(client.__name__)

            # The choices fill the offered request's open root fields; a field given twice, by
            # a flag, --file and --choices, is refused by name, never one silently kept.
            chosen = cli_contract.reconcile_sql(operation, client._document(args.choices))
            twice = sorted(set(chosen) & set(fields))
            if twice:
                raise LocalResearchClientError("local_client.field_given_twice:" + ",".join(twice))
            fields = {**chosen, **fields}
        if args.from_answer is None:
            line = {"operation": operation, **fields}
        else:
            from alphalattice.interface.local_application import client  # lazy: saved answer

            note_loaded(client.__name__)

            response = getattr(args, "routed_response", None)
            if response is None:
                response = client._response_document(args.from_answer)
            line = client.continued(
                operation, response, fields, allowed, require_choices=said is None
            )
        if said is None:
            return line
        from alphalattice.interface.local_application.portfolio_research import (  # lazy: consent
            decision_hash,
        )

        note_loaded("alphalattice.interface.local_application.portfolio_research")
        from alphalattice.interface.local_application import client  # lazy: bind the relay

        note_loaded(client.__name__)
        if args.workspace is not None:
            client.whole_references(line, Path(args.workspace))

        confirmation = {
            "question": asked,
            "words": said,
            **({"question_code": question_code} if question_code is not None else {}),
            **({"question_id": question_id} if question_id is not None else {}),
            **({"shown": shown} if shown else {}),
            **({"nonce": repeat} if repeat else {}),
        }
        request = client._request_fields(line, {"person_confirmation": confirmation})
        if args.from_answer is not None:
            # A relay added to an offer with no confirmation may legitimately omit the question
            # text when the person answered a known question ID.
            offered = request if "person_confirmation" in line else line
            client._chosen(offered, cli_binding=True)
        return client._request_fields(
            request, {"person_confirmation": {"decision_hash": decision_hash(request)}}
        )

    return document


def _relayed_asked(
    parser: argparse.ArgumentParser,
    operation: str,
    said: object,
    asked: str | None,
    question_code: str | None,
    repeat: str | None,
) -> str | None:
    """The relay's question: a registered code's own words, never retyped; a paraphrase refused."""

    if (repeat or question_code or asked) and said is None:
        parser.error("--person-said and --asked go together: the person's words, your question")
    if said is not None and asked is None and question_code is None:
        parser.error("--person-said needs its question: --question-code, or --asked as asked")
    if said is None or question_code is None:
        return asked
    from alphalattice.interface.local_application.questions import (  # lazy: relay question codes
        relayed_question,
    )

    note_loaded("alphalattice.interface.local_application.questions")

    try:
        return relayed_question(operation, question_code, asked)[0]
    except ValueError as error:  # relayed_question raises only its owner's codes
        code = str(error).removeprefix("person_confirmation.")
        raise LocalResearchClientError(f"person_confirmation.{code}") from error


_LOCATORS: Final = {
    "task_id": ("task_id", "publication_task_id"),
    "experiment_plan_hash": ("plan_hash",),
    "feature_plan_hash": ("plan_hash",),
}
"""Where a saved answer names the instance a selector selects (its Task, its plan)."""


def _operation(parser: _Parser, args: argparse.Namespace) -> str:
    """The command's operation, by the grammar's dispatch rule.

    A command with two operations (`study show`, `feature show`) tells them apart by their
    selectors, which exclude each other: the one whose selector is given; with none and a saved
    answer (`--from`), the one the answer offers as a next request, when it offers exactly one,
    or else the one whose instance the answer names (its Task, its plan); otherwise a usage
    error naming both ways.
    """
    parser = _own_parser(parser, args)
    operations: tuple[str, ...] = args.operations
    if len(operations) == 1:
        return operations[0]
    ways = _ways(operations)
    selected = [
        op
        for op in operations
        if all(getattr(args, name, None) is not None for name in _fields(op)[0])
    ]
    if len(selected) > 1:
        parser.error(f"give {ways}, not both")
    if len(selected) == 1:
        return selected[0]
    if args.from_answer is not None:
        from alphalattice.interface.local_application import client  # lazy: read saved selector

        note_loaded(client.__name__)

        answer = client._response_document(args.from_answer)
        offered = {str(request.get("operation")) for request in offered_requests(answer).values()}
        found = [op for op in operations if op in offered]
        if len(found) == 1:
            return found[0]
        # Else the answer's own locators, as a continuation reads them: its Task or its plan.
        located = [
            op
            for op in operations
            if any(answer.get(key) for name in _fields(op)[0] for key in _LOCATORS.get(name, ()))
        ]
        if not found and len(located) == 1:
            return located[0]
    parser.error(f"name what to show: {ways}")
    raise AssertionError("unreachable")


def _ways(operations: tuple[str, ...] | list[str]) -> str:
    """How a two-operation command's branches are told apart: each one's selectors."""
    shown = command_table()["positional"]
    return " or ".join(
        _shown(shown[op])
        if shown.get(op) in _fields(op)[0]
        else " ".join(flag(name) for name in sorted(_fields(op)[0]))
        for op in operations
    )


def command_schema(command: str) -> dict[str, Any]:
    """A command's request as its owners read it.

    Its operation's schema; for a command with two operations, each one a branch of ``oneOf``,
    told apart by its selectors. The branches' definitions are the request document's own, so
    they are kept once, at the top, where each branch's ``$ref`` finds them.

    Args:
        command: The command's words (``study show``).

    Returns:
        What `schema show` prints for it.
    """
    operations = command_table()["commands"][command]
    if len(operations) == 1:
        return schema(operations[0])
    branches = [schema(op) for op in operations]
    definitions: dict[str, Any] = {}
    for branch in branches:
        definitions.update(branch.pop("$defs"))
    return {
        "command": join(["alphalattice", *command.split()], shell()),
        "operations": list(operations),
        "dispatch": (
            f"Give {_ways(operations)}, never both; with neither, a saved answer (--from) "
            "decides: the one it offers as a next request, or else the one whose instance it "
            "names (its Task, its plan)."
        ),
        "$defs": definitions,
        "oneOf": branches,
    }


DECLARATION_CLIENT_COMMANDS: Final = {
    "model scaffold": "This client command writes its model starter declaration directly; "
    "it is not a Host operation.",
}
"""Client commands that write an editable declaration outside the operation registry."""


LEAD_READING_OPERATIONS: Final = frozenset({"GOAL_TAKE", "GOAL_SUBMIT", "AGENT_ANSWER_SUBMIT"})
"""Read the lead after its Goal is taken, before that Goal or an answer is submitted.
The Host files the reading under the admitted parent Session and its exact active Goal."""


def _read_lead(
    document: dict[str, Any],
    *,
    workspace: Path | None = None,
    goal: str | None = None,
    after: bool = False,
    answer: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Return Claude Code's optional usage observation without changing the research outcome.

    Args:
        document: The exact request the client sends.
        workspace: The request's resolved workspace, independent of a native binding.
        goal: The request's explicit Goal selector, when named.
        after: The post-exchange callback; take establishes its Goal before usage is filed.
        answer: The post-exchange owner answer, when available.
    """
    operation = document.get("operation")
    if operation not in LEAD_READING_OPERATIONS or (operation == "GOAL_TAKE") != after:
        return None
    if after and (answer is None or answer.get("status") != "GOAL_TAKEN"):
        return None
    from alphalattice.interface.local_application import client  # lazy: contact the owning Host

    note_loaded(client.__name__)

    try:
        named_goal = answer.get("goal_id") if after and answer is not None else goal
        if named_goal is None and operation == "GOAL_SUBMIT":
            named_goal = document.get("goal_id")
        receipts = client.lead_readings(
            cli_invocation.cwd(), cli_invocation.environment(), workspace=workspace, goal=named_goal
        )
    except Exception as error:
        receipts = [
            {
                "status": "UNAVAILABLE",
                "reason": owner_failure_code(error) or "native_bridge.lead_usage_read_failed",
            }
        ]
    session = agent_session(cli_invocation.environment())
    app = agent_app(session[0] if session else None)
    for receipt in receipts:
        if receipt.get("status") in {"DELIVERED", "SKIPPED"}:
            continue
        code = safe_failure_code(receipt.get("reason"))
        if app.behavior.usage_notice_form == "answer" and code is None:
            code = safe_failure_code(receipt.get("failure_code"))
        reason = code or "native_bridge.lead_usage_read_failed"
        if (
            app.behavior.skip_unobserved_goal_usage
            and operation == "GOAL_SUBMIT"
            and reason == "native_bridge.lead_usage_not_observed"
        ):
            continue
        words = refusal_words(reason) or refusal_words("native_bridge.lead_usage_read_failed")
        observation = {
            "native_observation": {
                "status": receipt.get("status", "UNAVAILABLE"),
                "phase": "LEAD_USAGE",
                "operation": operation,
                "reason": reason,
                **words,
            }
        }
        if app.behavior.usage_notice_form == "answer":
            return observation
        print(json.dumps(observation), file=sys.stderr)  # noqa: TID251
    return None


declare_grammar(command_parser, read_line)

__all__ = ["CLIENT_COMMANDS", "OFFLINE_COMMANDS", "main", "schema"]
